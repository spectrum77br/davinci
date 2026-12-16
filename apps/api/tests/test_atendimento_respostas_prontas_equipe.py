"""Respostas prontas por equipe (03/11/2026).

O Eduardo: "separe por 3 equipes que separamos la mas as q ja tem la deixe pra
todos mas as novas que eles vao criar vai ter essa ideia de especifico por
equipe". Na fase de observação (`rota.SO_ADMIN`, como em produção):

- as que já existiam (a 0443 põe a coluna sem mexer nelas) são "para todos";
- quem é de equipe (londres [101], israel [102], marrocos [103]) vê as "para
  todos" + as da equipe dele, cria a da equipe dele e só mexe nas da equipe;
- o admin da lista vê todas, escolhe a equipe ou "para todos" e mexe em tudo;
  a "para todos" só ele muda ou apaga;
- quem não é de equipe (sem `sales_teams`, ou só com outro código, como o
  cairo [201]) só lê, como antes;
- cada equipe desativa uma "para todos" só para ela (05/11/2026): "se um
  desativar e outro nao nao afeta o outro". O `ativo` é o do admin, para todos.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import func, select, text

from app.config import get_settings
from app.models import (
    AtendimentoModelo,
    AtendimentoModeloDesativado,
    Integration,
    IntegrationPlatform,
    User,
    UserRole,
)
from app.models.pricing import StoreInfo
from app.routers import atendimento as rota
from app.security.cipher import encrypt_json
from app.services import equipes as equipes_svc
from app.services.atendimento import manual, respostas_prontas

URL = "/api/atendimento"
DONO = "dono-prontas@davinci-test.com"


@pytest.fixture(autouse=True)
def _fase_de_observacao(monkeypatch):
    monkeypatch.setattr(rota, "SO_ADMIN", True)
    monkeypatch.setattr(get_settings(), "atendimento_usuarios", DONO)


async def _pessoa(db, make_user, equipes: list[int] | None, **kw) -> User:
    # M-959: a Caixa do Atendimento pelo grupo.
    u = await make_user(**{"permissions": {"atendimento_caixa": {"view": True}}, **kw})
    u.sales_teams = equipes
    await db.commit()
    return u


@pytest.fixture
async def gente(db, make_user):
    return {
        "dono": await make_user(email=DONO, role=UserRole.ADMIN),
        "admin_fora": await make_user(role=UserRole.ADMIN),
        "londres": await _pessoa(db, make_user, [101]),
        "israel": await _pessoa(db, make_user, [102]),
        "sem_equipe": await _pessoa(db, make_user, None),
        "cairo": await _pessoa(db, make_user, [201, 10001]),
    }


@pytest.fixture
async def antiga(db) -> AtendimentoModelo:
    """Uma resposta de antes da 0443: sem equipe = para todos."""
    m = AtendimentoModelo(titulo="Obrigado", texto="Obrigado pela compra, {comprador}!")
    db.add(m)
    await db.commit()
    return m


async def _lista(client, auth_as, user) -> dict[str, dict]:
    auth_as(user)
    r = await client.get(f"{URL}/modelos")
    assert r.status_code == 200, r.text
    return {m["titulo"]: m for m in r.json()}


async def test_quem_e_de_equipe_cria_a_da_equipe_e_ve_todos_mais_a_dele(
    client, auth_as, gente, antiga
):
    auth_as(gente["londres"])
    r = await client.post(f"{URL}/modelos", json={"titulo": "Rastreio L", "texto": "Segue."})
    assert r.status_code == 201, r.text
    assert (r.json()["equipe"], r.json()["equipe_nome"], r.json()["pode_editar"]) == (
        101,
        "Equipe 1",
        True,
    )
    # Pedir "para todos" não vale para quem é de equipe: nasce com a dele.
    r = await client.post(
        f"{URL}/modelos", json={"titulo": "Prazo L", "texto": "2 dias.", "equipe": None}
    )
    assert r.json()["equipe"] == 101
    # Nem a de outra equipe; e o número tem de ser de uma equipe do atendimento.
    r = await client.post(f"{URL}/modelos", json={"titulo": "X", "texto": "x", "equipe": 102})
    assert (r.status_code, r.json()["detail"]["code"]) == (403, "resposta_de_outra_equipe")
    r = await client.post(f"{URL}/modelos", json={"titulo": "X", "texto": "x", "equipe": 201})
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "equipe_invalida")

    auth_as(gente["israel"])
    r = await client.post(f"{URL}/modelos", json={"titulo": "Rastreio I", "texto": "Ok."})
    assert r.json()["equipe"] == 102

    londres = await _lista(client, auth_as, gente["londres"])
    assert set(londres) == {"Obrigado", "Rastreio L", "Prazo L"}
    assert londres["Obrigado"]["equipe"] is None and londres["Obrigado"]["pode_editar"] is False
    assert londres["Rastreio L"]["pode_editar"] is True
    assert set(await _lista(client, auth_as, gente["israel"])) == {"Obrigado", "Rastreio I"}
    # Quem não é de equipe (ou só tem outro código) vê só as para todos.
    assert set(await _lista(client, auth_as, gente["sem_equipe"])) == {"Obrigado"}
    assert set(await _lista(client, auth_as, gente["cairo"])) == {"Obrigado"}
    # O admin vê todas; o da lista mexe em todas, o de fora só lê.
    dono = await _lista(client, auth_as, gente["dono"])
    assert set(dono) == {"Obrigado", "Rastreio L", "Prazo L", "Rastreio I"}
    assert all(m["pode_editar"] for m in dono.values())
    fora = await _lista(client, auth_as, gente["admin_fora"])
    assert set(fora) == set(dono) and not any(m["pode_editar"] for m in fora.values())


async def test_editar_e_apagar_so_a_propria_equipe_e_a_de_todos_so_o_admin(
    client, auth_as, gente, antiga
):
    auth_as(gente["londres"])
    minha = (await client.post(f"{URL}/modelos", json={"titulo": "L", "texto": "l"})).json()

    # A da outra equipe: nem existe para o israel.
    auth_as(gente["israel"])
    r = await client.patch(f"{URL}/modelos/{minha['id']}", json={"texto": "invadi"})
    assert (r.status_code, r.json()["detail"]["code"]) == (404, "modelo_nao_encontrado")
    r = await client.delete(f"{URL}/modelos/{minha['id']}")
    assert r.status_code == 404

    # A para todos: o londres vê, mas só o admin muda ou apaga.
    auth_as(gente["londres"])
    for r in (
        await client.patch(f"{URL}/modelos/{antiga.id}", json={"texto": "mudei"}),
        await client.patch(f"{URL}/modelos/{antiga.id}", json={"equipe": 101}),
        await client.delete(f"{URL}/modelos/{antiga.id}"),
    ):
        assert (r.status_code, r.json()["detail"]["code"]) == (403, "resposta_de_todos_so_admin")

    # A própria: edita, não passa para outra equipe nem para todos, apaga.
    r = await client.patch(f"{URL}/modelos/{minha['id']}", json={"texto": "novo", "ativo": False})
    assert (r.status_code, r.json()["texto"], r.json()["ativo"]) == (200, "novo", False)
    r = await client.patch(f"{URL}/modelos/{minha['id']}", json={"equipe": 102})
    assert (r.status_code, r.json()["detail"]["code"]) == (403, "resposta_de_outra_equipe")
    r = await client.patch(f"{URL}/modelos/{minha['id']}", json={"equipe": None})
    assert (r.status_code, r.json()["equipe"]) == (200, 101)
    assert (await client.delete(f"{URL}/modelos/{minha['id']}")).status_code == 204

    # Quem não é de equipe e o admin fora da lista: só leitura, como antes.
    for quem in ("sem_equipe", "cairo", "admin_fora"):
        auth_as(gente[quem])
        for r in (
            await client.post(f"{URL}/modelos", json={"titulo": "X", "texto": "x"}),
            await client.patch(f"{URL}/modelos/{antiga.id}", json={"texto": "x"}),
            await client.delete(f"{URL}/modelos/{antiga.id}"),
        ):
            assert (r.status_code, r.json()["detail"]["code"]) == (403, "atendimento_so_leitura")


async def test_o_admin_escolhe_a_equipe_ou_todos_e_mexe_em_qualquer_uma(
    client, auth_as, gente, antiga
):
    auth_as(gente["dono"])
    r = await client.post(f"{URL}/modelos", json={"titulo": "M", "texto": "m", "equipe": 103})
    marrocos = r.json()
    assert (r.status_code, marrocos["equipe"], marrocos["equipe_nome"]) == (201, 103, "Equipe 3")
    r = await client.post(f"{URL}/modelos", json={"titulo": "T", "texto": "t"})
    assert (r.status_code, r.json()["equipe"]) == (201, None)
    r = await client.post(f"{URL}/modelos", json={"titulo": "X", "texto": "x", "equipe": 7})
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "equipe_invalida")

    r = await client.patch(f"{URL}/modelos/{antiga.id}", json={"equipe": 102, "texto": "só I"})
    assert (r.json()["equipe"], r.json()["texto"]) == (102, "só I")
    r = await client.patch(f"{URL}/modelos/{antiga.id}", json={"equipe": None})
    assert r.json()["equipe"] is None
    assert (await client.delete(f"{URL}/modelos/{marrocos['id']}")).status_code == 204


async def test_as_equipes_do_formulario(client, auth_as, gente):
    async def equipes(quem):
        auth_as(gente[quem])
        r = await client.get(f"{URL}/modelos/equipes")
        assert r.status_code == 200, r.text
        return r.json()

    dono = await equipes("dono")
    assert dono["equipes"] == [
        {"numero": 101, "nome": "Equipe 1"},
        {"numero": 102, "nome": "Equipe 2"},
        {"numero": 103, "nome": "Equipe 3"},
    ]
    assert (dono["todas"], dono["minhas"]) == (True, [])
    assert ((await equipes("londres"))["todas"], (await equipes("londres"))["minhas"]) == (
        False,
        [101],
    )
    for quem in ("sem_equipe", "cairo", "admin_fora"):
        e = await equipes(quem)
        assert (e["todas"], e["minhas"]) == (False, []), quem


# ── A equipe é a do cadastro (M-925, 15/12/2026) ─────────────────────────────


def _esquece():
    """Ninguém leu o cadastro ainda neste processo: cada porta tem de ler sozinha."""
    equipes_svc._ultima = None
    equipes_svc._atualizar_mapas(equipes_svc.RESERVA_EQUIPES)


async def test_a_equipe_nova_do_cadastro_cria_edita_desativa_e_apaga(
    client, auth_as, db, make_user, gente, antiga, equipe_4
):
    quarta = await _pessoa(db, make_user, [equipe_4])
    auth_as(quarta)
    _esquece()  # a trava da caixa (`_so_admin`) roda antes da rota
    r = await client.post(f"{URL}/modelos", json={"titulo": "Q", "texto": "q"})
    assert r.status_code == 201, r.text
    dela = r.json()
    assert (dela["equipe"], dela["equipe_nome"], dela["pode_editar"]) == (104, "Equipe 4", True)
    _esquece()
    r = await client.patch(f"{URL}/modelos/{dela['id']}", json={"texto": "q2"})
    assert (r.status_code, r.json()["texto"]) == (200, "q2")
    _esquece()
    r = await _na_equipe(client, auth_as, quarta, antiga.id, ativo=False)
    assert (r.status_code, r.json()["desativada_equipes"]) == (200, ["Equipe 4"])
    _esquece()
    vistas = await _lista(client, auth_as, quarta)
    assert set(vistas) == {"Obrigado", "Q"} and vistas["Q"]["pode_editar"] is True
    # As outras equipes e quem tem só código solto não veem a dela; o admin vê.
    for quem in ("londres", "sem_equipe", "cairo"):
        assert set(await _lista(client, auth_as, gente[quem])) == {"Obrigado"}, quem
    assert (await _lista(client, auth_as, gente["dono"]))["Q"]["equipe_nome"] == "Equipe 4"
    # O admin escolhe a equipe nova; a que não está no cadastro continua recusada.
    auth_as(gente["dono"])
    _esquece()
    r = await client.post(f"{URL}/modelos", json={"titulo": "Q2", "texto": "q", "equipe": 104})
    assert (r.status_code, r.json()["equipe_nome"]) == (201, "Equipe 4")
    for fora in (7, 201, 105):
        r = await client.post(f"{URL}/modelos", json={"titulo": "X", "texto": "x", "equipe": fora})
        assert (r.status_code, r.json()["detail"]["code"]) == (422, "equipe_invalida"), fora
    # Quem só tem código solto continua só lendo.
    auth_as(gente["cairo"])
    r = await client.post(f"{URL}/modelos", json={"titulo": "X", "texto": "x"})
    assert r.status_code == 403, r.text
    auth_as(quarta)
    _esquece()
    assert (await client.delete(f"{URL}/modelos/{dela['id']}")).status_code == 204


async def test_as_equipes_vem_em_ordem_do_nome_com_o_numero_pelo_valor(
    client, auth_as, db, make_user, gente, antiga, equipe_4
):
    for codigo, nome in ((101, "Equipe 10"), (102, "equipe 2"), (103, "África")):
        await db.execute(
            text("UPDATE equipes SET nome = :nome WHERE id = :id"), {"id": codigo, "nome": nome}
        )
    await db.commit()
    _esquece()
    auth_as(gente["dono"])
    r = await client.get(f"{URL}/modelos/equipes")
    assert r.status_code == 200, r.text
    assert r.json()["equipes"] == [
        {"numero": 103, "nome": "África"},
        {"numero": 102, "nome": "equipe 2"},
        {"numero": 104, "nome": "Equipe 4"},
        {"numero": 101, "nome": "Equipe 10"},
    ]
    quarta = await _pessoa(db, make_user, [equipe_4, 201])
    auth_as(quarta)
    _esquece()
    assert (await client.get(f"{URL}/modelos/equipes")).json()["minhas"] == [104]
    marrocos = await _pessoa(db, make_user, [103])
    for quem in (gente["londres"], gente["israel"], quarta, marrocos):
        r = await _na_equipe(client, auth_as, quem, antiga.id, ativo=False)
        assert r.status_code == 200, r.text
    assert (await _lista(client, auth_as, gente["dono"]))["Obrigado"]["desativada_equipes"] == [
        "África",
        "equipe 2",
        "Equipe 4",
        "Equipe 10",
    ]


# ── Cada equipe desativa as padrão só para ela (05/11/2026) ──────────────────


async def _na_equipe(client, auth_as, user, modelo_id, *, ativo: bool):
    auth_as(user)
    return await client.put(f"{URL}/modelos/{modelo_id}/ativa-na-equipe", json={"ativo": ativo})


async def test_cada_equipe_desativa_a_padrao_so_para_ela(client, auth_as, gente, antiga):
    # Antes de alguém mexer: ativa para todos, e quem é de equipe pode desativar.
    m = (await _lista(client, auth_as, gente["londres"]))["Obrigado"]
    assert (m["ativo"], m["desativada_na_equipe"], m["pode_desativar"]) == (True, False, True)
    assert m["pode_editar"] is False

    r = await _na_equipe(client, auth_as, gente["londres"], antiga.id, ativo=False)
    assert r.status_code == 200, r.text
    assert (r.json()["ativo"], r.json()["desativada_na_equipe"]) == (True, True)
    assert r.json()["desativada_equipes"] == ["Equipe 1"]
    # Repetir não muda nada.
    r = await _na_equipe(client, auth_as, gente["londres"], antiga.id, ativo=False)
    assert (r.status_code, r.json()["desativada_na_equipe"]) == (200, True)

    # A outra equipe não é afetada e nem fica sabendo.
    israel = (await _lista(client, auth_as, gente["israel"]))["Obrigado"]
    assert (israel["ativo"], israel["desativada_na_equipe"]) == (True, False)
    assert israel["desativada_equipes"] == []
    # Quem não é de equipe e o admin continuam com a resposta ativa.
    sem = (await _lista(client, auth_as, gente["sem_equipe"]))["Obrigado"]
    assert (sem["ativo"], sem["desativada_na_equipe"], sem["pode_desativar"]) == (
        True,
        False,
        False,
    )
    dono = (await _lista(client, auth_as, gente["dono"]))["Obrigado"]
    assert (dono["ativo"], dono["desativada_na_equipe"]) == (True, False)
    assert dono["desativada_equipes"] == ["Equipe 1"]

    # A Israel desativa também: cada uma enxerga a própria; o admin, as duas.
    await _na_equipe(client, auth_as, gente["israel"], antiga.id, ativo=False)
    assert (await _lista(client, auth_as, gente["dono"]))["Obrigado"]["desativada_equipes"] == [
        "Equipe 1",
        "Equipe 2",
    ]
    londres = (await _lista(client, auth_as, gente["londres"]))["Obrigado"]
    assert londres["desativada_equipes"] == ["Equipe 1"]

    # A Londres reativa: a Israel continua com ela desativada.
    r = await _na_equipe(client, auth_as, gente["londres"], antiga.id, ativo=True)
    assert (r.json()["desativada_na_equipe"], r.json()["desativada_equipes"]) == (False, [])
    assert (await _lista(client, auth_as, gente["israel"]))["Obrigado"]["desativada_na_equipe"]


async def test_o_desativar_do_admin_vale_para_todos_e_editar_continua_so_dele(
    client, auth_as, gente, antiga
):
    # Quem é de equipe desativa, mas não muda o `ativo` nem o texto da padrão.
    auth_as(gente["londres"])
    r = await client.patch(f"{URL}/modelos/{antiga.id}", json={"ativo": False})
    assert (r.status_code, r.json()["detail"]["code"]) == (403, "resposta_de_todos_so_admin")

    auth_as(gente["dono"])
    r = await client.patch(f"{URL}/modelos/{antiga.id}", json={"ativo": False})
    assert (r.status_code, r.json()["ativo"]) == (200, False)
    for quem in ("londres", "israel"):
        m = (await _lista(client, auth_as, gente[quem]))["Obrigado"]
        assert (m["ativo"], m["pode_desativar"]) == (False, False), quem

    # O admin não é de equipe: o caminho dele é o `ativo`, para todos.
    r = await _na_equipe(client, auth_as, gente["dono"], antiga.id, ativo=False)
    assert (r.status_code, r.json()["detail"]["code"]) == (403, "so_quem_e_de_equipe")
    # Quem não é de equipe só lê.
    for quem in ("sem_equipe", "cairo", "admin_fora"):
        r = await _na_equipe(client, auth_as, gente[quem], antiga.id, ativo=False)
        assert (r.status_code, r.json()["detail"]["code"]) == (403, "atendimento_so_leitura"), quem


async def test_so_a_padrao_se_desativa_por_equipe(db, client, auth_as, gente, antiga):
    auth_as(gente["londres"])
    minha = (await client.post(f"{URL}/modelos", json={"titulo": "L", "texto": "l"})).json()
    assert minha["pode_desativar"] is False
    # A da própria equipe se desativa pelo PATCH de sempre (só ela usa).
    r = await _na_equipe(client, auth_as, gente["londres"], minha["id"], ativo=False)
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "so_resposta_de_todos")
    # A de outra equipe nem existe para quem é de fora.
    r = await _na_equipe(client, auth_as, gente["israel"], minha["id"], ativo=False)
    assert r.status_code == 404
    r = await _na_equipe(client, auth_as, gente["israel"], uuid4(), ativo=False)
    assert r.status_code == 404

    async def linhas() -> int:
        return await db.scalar(select(func.count()).select_from(AtendimentoModeloDesativado))

    # Virar resposta de uma equipe limpa a escolha das outras.
    await _na_equipe(client, auth_as, gente["israel"], antiga.id, ativo=False)
    assert await linhas() == 1
    auth_as(gente["dono"])
    r = await client.patch(f"{URL}/modelos/{antiga.id}", json={"equipe": 103})
    assert (r.status_code, r.json()["desativada_equipes"]) == (200, [])
    assert await linhas() == 0
    # Apagar a resposta leva as linhas dela.
    await client.patch(f"{URL}/modelos/{antiga.id}", json={"equipe": None})
    await _na_equipe(client, auth_as, gente["israel"], antiga.id, ativo=False)
    assert await linhas() == 1
    auth_as(gente["dono"])
    assert (await client.delete(f"{URL}/modelos/{antiga.id}")).status_code == 204
    assert await linhas() == 0


def test_a_trava_deixa_so_as_rotas_de_resposta_pronta_para_a_equipe():
    caminhos = {(m, r.path) for r in rota.router.routes for m in getattr(r, "methods", ())}
    assert rota.ROTAS_DA_EQUIPE <= caminhos
    assert {p for _, p in rota.ROTAS_DA_EQUIPE} == {
        f"{URL}/modelos",
        f"{URL}/modelos/{{modelo_id}}",
        f"{URL}/modelos/{{modelo_id}}/ativa-na-equipe",
    }


async def test_o_manual_base_so_mexe_nas_de_todos(db, antiga):
    db.add(AtendimentoModelo(titulo="Da equipe", texto="só L", equipe=101))
    await db.commit()
    exportado = await manual.exportar_manual(db)
    assert [r["titulo"] for r in exportado["respostas_prontas"]] == ["Obrigado"]


async def test_equipes_da_loja_pela_ficha(db, make_user):
    """A equipe da loja da conversa (a base do agente): o FK da ficha; sem ele,
    o par nome + plataforma da ponte do e-mail."""

    async def integracao(nome: str) -> Integration:
        i = Integration(
            user_id=dono.id,
            platform=IntegrationPlatform.SHOPEE,
            name=nome,
            credentials=encrypt_json({"access_token": "t"}),
        )
        db.add(i)
        await db.commit()
        return i

    dono = await make_user()
    kia, vortan = await integracao("kia"), await integracao("vortan")
    assert await respostas_prontas.equipes_da_loja(db, None) == set()
    assert await respostas_prontas.equipes_da_loja(db, kia.id) == set()
    db.add_all(
        [
            StoreInfo(
                user_id=dono.id,
                platform="shopee",
                account_name="kia",
                integration_id=kia.id,
                sales_team=102,
            ),
            StoreInfo(user_id=dono.id, platform="shopee", account_name="vortan", sales_team=103),
        ]
    )
    await db.commit()
    assert await respostas_prontas.equipes_da_loja(db, kia.id) == {102}
    assert await respostas_prontas.equipes_da_loja(db, vortan.id) == {103}


async def test_a_loja_da_equipe_nova_usa_as_respostas_dela(db, make_user, equipe_4):
    """M-925: o agente (`equipes_da_loja`) lê o cadastro; a conta sem equipe, nenhuma (o código
    solto, 201, o banco não deixa mais pôr numa conta: M-921)."""
    dono = await make_user()
    ids = []
    for nome, codigo in (("kia", equipe_4), ("vortan", None)):
        i = Integration(
            user_id=dono.id,
            platform=IntegrationPlatform.SHOPEE,
            name=nome,
            credentials=encrypt_json({"access_token": "t"}),
        )
        db.add(i)
        await db.flush()
        db.add(
            StoreInfo(
                user_id=dono.id,
                platform="shopee",
                account_name=nome,
                integration_id=i.id,
                sales_team=codigo,
            )
        )
        ids.append(i.id)
    await db.commit()
    _esquece()
    assert await respostas_prontas.equipes_da_loja(db, ids[0]) == {104}
    assert await respostas_prontas.equipes_da_loja(db, ids[1]) == set()


# ── A migration 0443: as que já existem ficam para todos ─────────────────────


async def test_migration_0443_poe_a_coluna_e_as_antigas_ficam_para_todos(db, monkeypatch):
    caminho = (
        Path(__file__).resolve().parents[1]
        / "alembic"
        / "versions"
        / "0443_atendimento_modelo_equipe.py"
    )
    spec = importlib.util.spec_from_file_location("m0443", caminho)
    mig = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mig)
    assert mig.revision == "0443_atendimento_modelo_equipe"
    assert mig.down_revision == "0442_pricing_conferencia"
    schema = "m0443_" + uuid4().hex[:12]
    monkeypatch.setattr(mig, "SCHEMA", schema)

    def rodar(passo):
        def _f(conn):
            ctx = MigrationContext.configure(conn)
            mig.op = Operations(ctx)
            passo()

        return _f

    engine = db.bind
    try:
        async with engine.begin() as conn:
            await conn.execute(text(f'CREATE SCHEMA "{schema}"'))
            await conn.execute(
                text(
                    f'CREATE TABLE "{schema}".atendimento_modelos '
                    "(id uuid PRIMARY KEY, titulo text NOT NULL, texto text NOT NULL)"
                )
            )
            for titulo in ("Obrigado", "Rastreio"):
                await conn.execute(
                    text(f'INSERT INTO "{schema}".atendimento_modelos VALUES (:id, :t, :t)'),  # noqa: S608
                    {"id": uuid4(), "t": titulo},
                )
            await conn.run_sync(rodar(mig.upgrade))
            linhas = (
                await conn.execute(
                    text(f'SELECT titulo, equipe FROM "{schema}".atendimento_modelos ORDER BY 1')  # noqa: S608
                )
            ).all()
            assert [tuple(x) for x in linhas] == [("Obrigado", None), ("Rastreio", None)]
            indices = (
                await conn.execute(
                    text("SELECT indexname FROM pg_indexes WHERE schemaname = :s"), {"s": schema}
                )
            ).scalars()
            assert mig.INDICE in set(indices)
            await conn.run_sync(rodar(mig.downgrade))
            colunas = (
                await conn.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_schema = :s AND table_name = 'atendimento_modelos'"
                    ),
                    {"s": schema},
                )
            ).scalars()
            assert "equipe" not in set(colunas)
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))


async def test_migration_0454_cria_a_tabela_e_nao_muda_nada(db, monkeypatch):
    caminho = (
        Path(__file__).resolve().parents[1]
        / "alembic"
        / "versions"
        / "0454_atendimento_modelo_desativado.py"
    )
    spec = importlib.util.spec_from_file_location("m0454", caminho)
    mig = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mig)
    assert mig.revision == "0454_atendimento_modelo_desativado"
    assert mig.down_revision == "0453_estoque_transferencias"
    schema = "m0454_" + uuid4().hex[:12]
    monkeypatch.setattr(mig, "SCHEMA", schema)

    def rodar(passo):
        def _f(conn):
            ctx = MigrationContext.configure(conn)
            mig.op = Operations(ctx)
            passo()

        return _f

    engine = db.bind
    existe = (
        "SELECT count(*) FROM information_schema.tables WHERE table_schema = :s AND table_name = :t"
    )
    try:
        async with engine.begin() as conn:
            await conn.execute(text(f'CREATE SCHEMA "{schema}"'))
            await conn.execute(text(f'CREATE TABLE "{schema}".users (id uuid PRIMARY KEY)'))
            await conn.execute(
                text(f'CREATE TABLE "{schema}".atendimento_modelos (id uuid PRIMARY KEY)')
            )
            await conn.run_sync(rodar(mig.upgrade))
            nome = {"s": schema, "t": "atendimento_modelos_desativados"}
            assert (await conn.execute(text(existe), nome)).scalar() == 1
            contar = f'SELECT count(*) FROM "{schema}".atendimento_modelos_desativados'  # noqa: S608
            assert (await conn.execute(text(contar))).scalar() == 0
            await conn.run_sync(rodar(mig.downgrade))
            assert (await conn.execute(text(existe), nome)).scalar() == 0
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
