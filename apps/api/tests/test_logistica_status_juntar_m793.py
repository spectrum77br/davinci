"""M-793 (Harry, 11/12/2026): as regras da aba Status se juntam sozinhas ao
gravar, a regra que contradiz outra não grava (409) e o botão "Juntar
repetidas" saiu. Ver app/services/logistica_status_juntar.py."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, datetime

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.testing import capture_logs

from app.models import Logistica, LogisticaStatus, User, UserRole, UserStatus
from app.schemas.logistica import LogisticaStatusOut
from app.services import logistica_status_juntar as juntar

CHAVE = "Pago | Pronto p/ envio | Aguardando NF"
PNG = b"\x89PNG\r\n\x1a\n" + b"imagem-do-teste" * 4


@pytest_asyncio.fixture
async def admin(db: AsyncSession) -> User:
    email = f"adm-{uuid.uuid4().hex[:6]}@davinci-test.com"
    u = User(open_id=f"email:{email}", email=email, role=UserRole.ADMIN, status=UserStatus.ACTIVE)
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


async def _total(db: AsyncSession) -> int:
    return (await db.execute(select(func.count()).select_from(LogisticaStatus))).scalar_one()


async def _cria(client: AsyncClient, **kw) -> dict:
    r = await client.post(
        "/api/logistica/status",
        json={"plataforma": "Mercado Livre", "status_plataforma": CHAVE, **kw},
    )
    assert r.status_code == 201, r.text
    return r.json()


def _linha(dia: int, **kw) -> LogisticaStatus:
    return LogisticaStatus(
        plataforma=kw.pop("plataforma", "Mercado Livre"),
        status_plataforma=kw.pop("status_plataforma", CHAVE),
        created_at=datetime(2026, 9, dia, tzinfo=UTC),
        **kw,
    )


@pytest.mark.asyncio
async def test_junta_ao_incluir_e_o_log_guarda_a_linha_apagada(
    client: AsyncClient, admin: User, db: AsyncSession, auth_as: Callable[[User | None], None]
):
    auth_as(admin)
    a = await _cria(client, status_atual=["Em aberto"], mensagem_bling="ok")
    with capture_logs() as logs:
        r = await _cria(client, status_atual=["Em andamento", "Entregue"], mensagem_bling="ok")
    assert r["id"] == a["id"]
    assert r["status_atual"] == "Em aberto; Em andamento; Entregue"
    assert r["avisos"] == [
        "Situações Em andamento, Entregue acrescentadas na regra existente "
        f"(Mercado Livre · {CHAVE})"
    ]
    (log,) = [x for x in logs if x["event"] == "logistica_status_juntada"]
    assert log["usuario"] == str(admin.id)
    assert log["origem"] == "incluir"
    assert log["manter"] == a["id"]
    assert log["status_atual_antes"] == "Em aberto"
    assert log["status_atual_depois"] == "Em aberto; Em andamento; Entregue"
    (apagada,) = log["apagadas"]
    assert apagada["id"] == r["removidas"][0]
    assert apagada["status_atual"] == "Em andamento; Entregue"
    # a linha inteira, no formato de antes (o da resposta, sem imagens e avisos)
    assert set(apagada) == (
        set(LogisticaStatusOut.model_fields) - {"anexos", "avisos", "removidas"}
    ) | {"escopo_threema"}
    assert await _total(db) == 1

    # Igual de novo, na mesma Situação: nada a acrescentar, fica só a existente.
    r = await _cria(client, status_atual=["Em aberto"], mensagem_bling="ok")
    assert r["id"] == a["id"]
    assert r["avisos"] == [f"Já havia regra igual (Mercado Livre · {CHAVE}): ficou só a existente."]
    assert await _total(db) == 1


@pytest.mark.asyncio
async def test_junta_ao_editar_a_caixinha(
    client: AsyncClient, admin: User, db: AsyncSession, auth_as: Callable[[User | None], None]
):
    auth_as(admin)
    a = await _cria(client, status_atual=["Em aberto"], abrir_chamado=True)
    b = await _cria(client, status_atual=["Em andamento"])
    assert b["id"] != a["id"] and await _total(db) == 2
    # Marcar o "Abrir chamado" em b a deixa igual a a: fica a (a mais antiga).
    r = await client.patch(f"/api/logistica/status/{b['id']}", json={"abrir_chamado": True})
    assert r.status_code == 200, r.text
    assert r.json()["id"] == a["id"]
    assert r.json()["status_atual"] == "Em aberto; Em andamento"
    assert r.json()["removidas"] == [b["id"]]
    assert r.json()["avisos"] == [
        f"Situação Em andamento acrescentada na regra existente (Mercado Livre · {CHAVE})"
    ]
    assert [x["id"] for x in (await client.get("/api/logistica/status")).json()] == [a["id"]]


@pytest.mark.asyncio
async def test_409_na_contradicao_e_nada_grava(
    client: AsyncClient, admin: User, db: AsyncSession, auth_as: Callable[[User | None], None]
):
    auth_as(admin)
    a = await _cria(client, status_atual=["Em aberto"], monitoramento=True)
    r = await client.post(
        "/api/logistica/status",
        json={"plataforma": "mercado livre ", "status_plataforma": CHAVE.upper(),
              "status_atual": ["Entregue", "Em aberto"], "abrir_chamado": True},
    )
    assert r.status_code == 409, r.text
    assert r.json()["detail"] == {
        "code": "logistica_status_contradiz",
        "message": (
            f"Já existe regra para Mercado Livre · {CHAVE} · Situação Em aberto que faz "
            "outra coisa. Ajuste a existente."
        ),
        "id": a["id"],
        "situacoes": ["Em aberto"],
    }
    assert await _total(db) == 1

    # Outra Situação (sem nada em comum): grava.
    b = await _cria(client, status_atual=["Entregue"], abrir_chamado=True)
    # Editar b para cobrir "Em aberto" também cria a contradição: 409, b fica como estava.
    r = await client.patch(
        f"/api/logistica/status/{b['id']}", json={"status_atual": ["Entregue", "Em aberto"]}
    )
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["id"] == a["id"]
    regras = {x["id"]: x for x in (await client.get("/api/logistica/status")).json()}
    assert regras[b["id"]]["status_atual"] == "Entregue"
    # Outra condição na Localização = outra chave: não contradiz.
    c = await _cria(client, status_atual=["Em aberto"], localizacao_contem="apreendido",
                    abrir_reembolso=True)
    assert c["removidas"] == [] and await _total(db) == 3


@pytest.mark.asyncio
async def test_patch_so_barra_quando_a_edicao_mexe_na_contradicao(
    client: AsyncClient, admin: User, db: AsyncSession, auth_as: Callable[[User | None], None]
):
    """Um par que JÁ estava em contradição (de antes da M-793): editar sem mudar
    chave, Situação nem ações passa; mudar as ações sem desfazer, não; tirar a
    Situação em comum, sim."""
    auth_as(admin)
    p1 = _linha(1, status_atual="Em aberto", monitoramento=True)
    p2 = _linha(2, status_atual="Em aberto; Entregue", abrir_chamado=True)
    db.add_all([p1, p2])
    await db.commit()

    r = await client.patch(
        f"/api/logistica/status/{p2.id}", json={"threema_recipients": "TSTX0001"}
    )
    assert r.status_code == 200, r.text  # o 👤 é ignorado: nada muda
    r = await client.patch(f"/api/logistica/status/{p2.id}", json={"abrir_chamado": True})
    assert r.status_code == 200, r.text  # mesmo valor
    r = await client.patch(f"/api/logistica/status/{p2.id}", json={"mensagem_bling": "oi"})
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["id"] == str(p1.id)
    r = await client.patch(f"/api/logistica/status/{p1.id}", json={"monitoramento": False})
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["id"] == str(p2.id)
    assert r.json()["detail"]["situacoes"] == ["Em aberto"]
    r = await client.patch(f"/api/logistica/status/{p2.id}", json={"status_atual": ["Entregue"]})
    assert r.status_code == 200, r.text
    assert r.json()["status_atual"] == "Entregue"


@pytest.mark.asyncio
async def test_regra_sem_situacao_nao_junta_nem_barra(
    client: AsyncClient, admin: User, db: AsyncSession, auth_as: Callable[[User | None], None]
):
    auth_as(admin)
    a = await _cria(client, monitoramento=True)
    b = await _cria(client, monitoramento=True)
    assert a["id"] != b["id"] and b["removidas"] == []
    c = await _cria(client, abrir_chamado=True)
    d = await _cria(client, status_atual=["Em aberto"], abrir_reembolso=True)
    assert c["removidas"] == [] and d["removidas"] == []
    assert await _total(db) == 4


@pytest.mark.asyncio
async def test_imagem_que_iguala_duas_regras_junta(
    client: AsyncClient, admin: User, db: AsyncSession, auth_as: Callable[[User | None], None]
):
    auth_as(admin)
    a = await _cria(client, status_atual=["Em aberto"], mensagem_chamado="veja a foto")
    r = await client.post(
        f"/api/logistica/status/{a['id']}/anexos", files={"file": ("a.png", PNG, "image/png")}
    )
    assert r.status_code == 201, r.text
    assert r.json()["status_id"] == a["id"] and r.json()["removidas"] == []
    # Sem a imagem, b faz outra coisa (em outra Situação): fica separada.
    b = await _cria(client, status_atual=["Em andamento"], mensagem_chamado="veja a foto")
    assert b["id"] != a["id"]
    # A mesma imagem em b: as duas ficam iguais e juntam (fica a, com a imagem).
    r = await client.post(
        f"/api/logistica/status/{b['id']}/anexos", files={"file": ("b.png", PNG, "image/png")}
    )
    assert r.status_code == 201, r.text
    assert r.json()["status_id"] == a["id"]
    assert r.json()["removidas"] == [b["id"]]
    assert r.json()["avisos"] == [
        f"Situação Em andamento acrescentada na regra existente (Mercado Livre · {CHAVE})"
    ]
    (regra,) = (await client.get("/api/logistica/status")).json()
    assert regra["id"] == a["id"] and regra["status_atual"] == "Em aberto; Em andamento"
    assert [x["id"] for x in regra["anexos"]] == [r.json()["id"]]

    # Tirar a imagem de a a deixa igual a c (sem imagem): juntam (fica a).
    c = await _cria(client, status_atual=["Cancelado"], mensagem_chamado="veja a foto")
    assert c["id"] != a["id"]
    r = await client.delete(f"/api/logistica/anexos/{regra['anexos'][0]['id']}")
    assert r.status_code == 204, r.text
    (regra,) = (await client.get("/api/logistica/status")).json()
    assert regra["id"] == a["id"]
    assert regra["status_atual"] == "Em aberto; Em andamento; Cancelado"
    assert regra["anexos"] == []


@pytest.mark.asyncio
async def test_juntar_nao_faz_a_mensagem_bling_ser_escrita_de_novo(
    client: AsyncClient, admin: User, db: AsyncSession, auth_as: Callable[[User | None], None]
):
    """Revisão da M-793: o pedido guarda o id da regra que escreveu a Mensagem
    Bling. Quando essa regra sai na junção, o pedido passa a apontar para a que
    ficou (a mensagem é a mesma) — senão o motor escreveria outra linha no Bling
    e o pedido voltaria ao painel."""
    auth_as(admin)
    velha = _linha(1, status_atual="Em aberto", mensagem_bling="x", monitoramento=True)
    nova = _linha(2, status_atual="Em andamento", mensagem_bling="x")
    outra = _linha(3, status_plataforma="Outra chave", status_atual="Em aberto", mensagem_bling="x")
    db.add_all([velha, nova, outra])
    await db.commit()
    ml = "Mercado Livre"
    escrito = Logistica(pedido_bling="793001", plataforma=ml, mensagem_bling_regra_id=nova.id)
    de_outra = Logistica(pedido_bling="793002", plataforma=ml, mensagem_bling_regra_id=outra.id)
    sem = Logistica(pedido_bling="793003", plataforma=ml)
    db.add_all([escrito, de_outra, sem])
    await db.commit()
    with capture_logs() as logs:
        r = await client.patch(f"/api/logistica/status/{velha.id}", json={"monitoramento": False})
    assert r.status_code == 200, r.text
    assert r.json()["id"] == str(velha.id) and r.json()["removidas"] == [str(nova.id)]
    (log,) = [x for x in logs if x["event"] == "logistica_status_juntada"]
    assert log["pedidos_mensagem_bling_reapontados"] == 1
    id_velha, id_outra = velha.id, outra.id
    db.expire_all()
    marcas = dict(
        (await db.execute(select(Logistica.pedido_bling, Logistica.mensagem_bling_regra_id))).all()
    )
    assert marcas == {"793001": id_velha, "793002": id_outra, "793003": None}


@pytest.mark.asyncio
async def test_limpeza_de_uma_vez_e_contagem_de_pares(db: AsyncSession):
    """O ajudante da limpeza (passo 4) usa estas funções: junta TODOS os grupos
    que o botão de antes juntaria e conta os pares em contradição."""
    g1 = _linha(1, status_atual="Em aberto", mensagem_bling="x")
    g2 = _linha(3, status_atual="Em andamento", mensagem_bling="x")
    g3 = _linha(2, status_atual="Entregue", mensagem_bling="x")
    p1 = _linha(4, status_plataforma="Y", status_atual="Em aberto", monitoramento=True)
    p2 = _linha(5, status_plataforma="y ", status_atual="Em aberto", abrir_chamado=True)
    cur1 = _linha(6, status_plataforma="Z", monitoramento=True)
    cur2 = _linha(7, status_plataforma="Z", monitoramento=True)
    db.add_all([g1, g2, g3, p1, p2, cur1, cur2])
    await db.commit()
    pedido = Logistica(pedido_bling="793010", plataforma="ML", mensagem_bling_regra_id=g3.id)
    db.add(pedido)
    await db.commit()

    pares = juntar.contar_pares_em_contradicao(await juntar.retrato(db))
    assert [(x.id, y.id, s) for x, y, s in pares] == [(p1.id, p2.id, ["Em aberto"])]

    with capture_logs() as logs:
        feitos = await juntar.juntar_todas(db, usuario="m793", origem="limpeza")
    await db.commit()
    assert [(g.manter.id, [r.id for r in g.apagar], antes) for g, antes in feitos] == [
        (g1.id, [g3.id, g2.id], "Em aberto")
    ]
    assert [x["origem"] for x in logs if x["event"] == "logistica_status_juntada"] == ["limpeza"]
    restantes = {r.id: r for r in (await db.execute(select(LogisticaStatus))).scalars()}
    assert set(restantes) == {g1.id, p1.id, p2.id, cur1.id, cur2.id}
    assert restantes[g1.id].status_atual == "Em aberto; Entregue; Em andamento"
    # A Mensagem Bling que g3 escreveu passa a contar como de g1 (não escreve de novo).
    id_g1 = g1.id
    db.expire_all()
    assert (
        await db.execute(
            select(Logistica.mensagem_bling_regra_id).where(Logistica.pedido_bling == "793010")
        )
    ).scalar_one() == id_g1
    # De novo: nada mais a juntar.
    assert await juntar.juntar_todas(db, usuario="m793", origem="limpeza") == []
