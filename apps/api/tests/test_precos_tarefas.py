"""Tabela de Preços › Tarefas e Resumo (M-218/M-221, 01/12/2026): rotas e regras.

Cenário (o EXEMPLO da M-218): Celular com as 5 contas Amazon atlas, kia, nexus, vortan e VR
(kia e vortan na equipe 1; atlas, nexus e VR na equipe 2), uma Shopee (mega, equipe 1), o par
Clássico/Premium do ML (forpaper, com a coluna de catálogo) e uma Amazon de loja arquivada;
Eletro com uma Amazon. Usuários com Threema pelas Equipes do bloco Contas (`sales_teams`, M-977):
heisenberg (admin) e londres na equipe 1, israel na 2, marrocos na 3; mais um ativo sem Threema e
um suspenso com Threema.
"""

from __future__ import annotations

import importlib.util
import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from httpx import AsyncClient
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Alert,
    AlertType,
    Base,
    PricingAccount,
    PricingPlatform,
    PricingTarefa,
    PricingTarefaCentro,
    PricingTarefaResumo,
    Segment,
    StoreInfo,
    User,
    UserRole,
    UserStatus,
)
from app.models.pricing import CANAL_CATALOGO
from app.services import precos_tarefas as svc
from app.services.alerts import emit_alert

VER = {"view": True, "edit": False, "delete": False}
TAREFA = "Corrigir os anúncios com pendência no DaVinci"


def _pessoa(
    nome: str,
    *,
    role: UserRole = UserRole.USER,
    status: UserStatus = UserStatus.ACTIVE,
    threema: str | None = None,
    comercial: int | None = None,
    vendas: list[int] | None = None,
    permissions: dict | None = None,
) -> User:
    """`comercial` (1, 2, 3): a equipe que recebe a Cobrança. Desde a M-977 (16/12/2026) é a das
    Equipes do bloco Contas (`sales_teams`: 101, 102, 103); sem `vendas`, vira o código dela."""
    tag = uuid.uuid4().hex[:6]
    if vendas is None and comercial is not None:
        vendas = [comercial + 100]
    return User(
        open_id=f"email:{nome.replace(' ', '')}-{tag}@davinci-test.com",
        email=f"{nome.replace(' ', '')}-{tag}@davinci-test.com",
        name=nome,
        role=role,
        status=status,
        threema=threema,
        sales_teams=vendas,
        permissions=permissions or {},
    )


@pytest_asyncio.fixture
async def cenario(db: AsyncSession) -> dict[str, Any]:
    perms_tela = {"tabela_precos": VER, "tabela_precos_tarefas": VER}
    admin = _pessoa("heisenberg", role=UserRole.ADMIN, threema="HEISEN01", comercial=1)
    londres = _pessoa(
        "londres", threema="LONDRE01", comercial=1, vendas=[101], permissions=perms_tela
    )
    israel = _pessoa(
        "israel", threema="ISRAEL01", comercial=2, vendas=[102], permissions=perms_tela
    )
    marrocos = _pessoa(
        "marrocos", threema="MARROC01", comercial=3, vendas=[103], permissions=perms_tela
    )
    # Sem Threema e sem equipe no bloco Contas (até a M-977 tinha a Equipe única 2).
    sem_threema = _pessoa("paris", permissions=perms_tela)
    suspenso = _pessoa("antigo", status=UserStatus.SUSPENDED, threema="ANTIGO01", comercial=1)
    so_tabela = _pessoa("so tabela", vendas=[101], permissions={"tabela_precos": VER})
    db.add_all([admin, londres, israel, marrocos, sem_threema, suspenso, so_tabela])
    await db.flush()

    celular = Segment(name="Celular", slug="celular", sort_order=0)
    eletro = Segment(name="Eletro", slug="eletro", sort_order=1)
    db.add_all([celular, eletro])
    await db.flush()
    folha = Segment(name="tipo 1", slug="cel-1", sort_order=0, parent_id=celular.id)
    db.add(folha)

    def loja(nome: str, plataforma: str, equipe: int | None, **kw) -> StoreInfo:
        return StoreInfo(
            user_id=admin.id, platform=plataforma, account_name=nome, sales_team=equipe, **kw
        )

    lojas = {
        "atlas": loja("atlas", "amazon", 102),
        "kia": loja("kia", "amazon", 101),
        "nexus": loja("nexus", "amazon", 102),
        "vortan": loja("vortan", "amazon", 101),
        "VR": loja("VR", "amazon", 102),
        "mega": loja("mega", "shopee", 101),
        "forpaper": loja("forpaper", "mercadolivre", 103),
        "velha": loja("velha", "amazon", 101, archived_at=datetime.now(UTC)),
        "eletro1": loja("eletro1", "amazon", 101),
    }
    db.add_all(lojas.values())
    await db.flush()

    def conta(nome: str, plataforma: PricingPlatform, seg: Segment, **kw) -> PricingAccount:
        return PricingAccount(
            user_id=admin.id,
            name=nome,
            platform=plataforma,
            segment_id=seg.id,
            commission=Decimal("0.14"),
            **kw,
        )

    contas = {
        nome: conta(nome, PricingPlatform.AMAZON, celular, store_info_id=lojas[nome].id)
        for nome in ("atlas", "kia", "nexus", "vortan", "VR", "velha")
    }
    contas["mega"] = conta("mega", PricingPlatform.SHOPEE, celular, store_info_id=lojas["mega"].id)
    par = uuid.uuid4()
    contas["forpaper"] = conta(
        "forpaper",
        PricingPlatform.ML,
        celular,
        store_info_id=lojas["forpaper"].id,
        listing_type="ml classico",
        par_id=par,
    )
    contas["forpaper_premium"] = conta(
        "forpaper",
        PricingPlatform.ML,
        celular,
        store_info_id=lojas["forpaper"].id,
        listing_type="ml premium",
        par_id=par,
    )
    contas["eletro1"] = conta(
        "eletro1", PricingPlatform.AMAZON, eletro, store_info_id=lojas["eletro1"].id
    )
    db.add_all(contas.values())
    await db.flush()
    contas["catalogo"] = PricingAccount(
        user_id=admin.id,
        name="forpaper",
        platform=PricingPlatform.ML,
        segment_id=celular.id,
        canal=CANAL_CATALOGO,
        conta_base_id=contas["forpaper"].id,
        listing_type="ml classico",
    )
    db.add(contas["catalogo"])
    await db.commit()
    return {
        "admin": admin,
        "londres": londres,
        "israel": israel,
        "marrocos": marrocos,
        "sem_threema": sem_threema,
        "suspenso": suspenso,
        "so_tabela": so_tabela,
        "celular": celular,
        "eletro": eletro,
        "lojas": lojas,
        "contas": contas,
    }


def _ids(c: dict, *nomes: str) -> list[str]:
    return [str(c["contas"][n].id) for n in nomes]


def _corpo(c: dict, **kw) -> dict:
    corpo = {
        "segment_id": str(c["celular"].id),
        "plataformas": ["amazon"],
        "conta_ids": _ids(c, "atlas", "kia", "nexus", "vortan", "VR"),
        "tarefa": TAREFA,
        "vezes_por_dia": 1,
        "fim_de_semana": False,
        "cobranca_tipo": "equipe",
    }
    corpo.update(kw)
    return corpo


async def _criar(client: AsyncClient, c: dict, **kw) -> dict:
    r = await client.post("/api/pricing/tarefas", json=_corpo(c, **kw))
    assert r.status_code == 201, r.text
    return r.json()


async def _quantas(db: AsyncSession) -> int:
    return (await db.execute(select(func.count()).select_from(PricingTarefa))).scalar_one()


# ------------------------------------------------------------------ Tarefas


@pytest.mark.asyncio
async def test_cria_o_exemplo_do_pedido_e_a_lista_devolve_as_equipes(
    client: AsyncClient, auth_as, cenario
):
    c = cenario
    auth_as(c["admin"])
    criada = await _criar(client, c)
    assert criada["plataformas"] == ["amazon"]
    assert [(x["nome"], x["plataforma"], x["equipe"]) for x in criada["contas"]] == [
        ("atlas", "amazon", "2"),
        ("kia", "amazon", "1"),
        ("nexus", "amazon", "2"),
        ("vortan", "amazon", "1"),
        ("VR", "amazon", "2"),
    ]
    assert criada["tarefa"] == TAREFA
    assert criada["vezes_por_dia"] == 1
    assert criada["fim_de_semana"] is False
    assert criada["cobranca_tipo"] == "equipe"
    assert criada["cobranca_usuario"] is None
    assert criada["ativo"] is True
    assert criada["criado_por_nome"] == "heisenberg"
    assert criada["ultimo_disparo_em"] is None
    assert criada["segment_id"] == str(c["celular"].id)
    # M-501: só o segment_id (a tela de antes) vale como lista de um.
    assert criada["segment_ids"] == [str(c["celular"].id)]

    r = await client.get("/api/pricing/tarefas", params={"segment_id": str(c["celular"].id)})
    assert r.status_code == 200
    assert [t["id"] for t in r.json()] == [criada["id"]]
    # Outro departamento: nada.
    r = await client.get("/api/pricing/tarefas", params={"segment_id": str(c["eletro"].id)})
    assert r.json() == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("mudanca", "frase"),
    [
        ({"conta_ids": "mega"}, "Conta fora das plataformas escolhidas."),
        ({"conta_ids": "eletro1"}, "Conta de outro centro de custo."),
        ({"conta_ids": "velha"}, "Conta arquivada."),
        ({"conta_ids": "catalogo"}, "Conta não encontrada."),
        ({"conta_ids": "inexistente"}, "Conta não encontrada."),
        ({"vezes_por_dia": 5}, "Vezes por dia: 1, 2, 3, 4, 6 ou 8."),
        ({"vezes_por_dia": None}, "Vezes por dia: 1, 2, 3, 4, 6 ou 8."),
        ({"cobranca_tipo": "telegram"}, "Cobrança inválida."),
        ({"cobranca_tipo": "usuario"}, "Escolha o usuário da cobrança."),
        (
            {"cobranca_tipo": "usuario", "cobranca_usuario_id": "sem_threema"},
            "O usuário da cobrança precisa estar ativo e com Threema.",
        ),
        (
            {"cobranca_tipo": "usuario", "cobranca_usuario_id": "suspenso"},
            "O usuário da cobrança precisa estar ativo e com Threema.",
        ),
        ({"tarefa": "   "}, "Descreva a tarefa."),
        ({"plataformas": ["amazon", "orkut"]}, "Plataforma inválida."),
        ({"segment_id": "folha"}, "Centro de custo inválido."),
    ],
)
async def test_recusas_da_m218_nao_gravam_nada(
    client: AsyncClient, auth_as, cenario, db: AsyncSession, mudanca, frase
):
    c = cenario
    auth_as(c["admin"])
    corpo = _corpo(c)
    for campo, valor in mudanca.items():
        if campo == "conta_ids":
            corpo["conta_ids"] = _ids(c, "kia") + (
                [str(uuid.uuid4())] if valor == "inexistente" else _ids(c, valor)
            )
        elif campo == "cobranca_usuario_id":
            corpo[campo] = str(c[valor].id)
        elif campo == "segment_id":
            folha = (
                await db.execute(select(Segment.id).where(Segment.slug == "cel-1"))
            ).scalar_one()
            corpo[campo] = str(folha)
        else:
            corpo[campo] = valor
    r = await client.post("/api/pricing/tarefas", json=corpo)
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == frase
    assert await _quantas(db) == 0


@pytest.mark.asyncio
async def test_cobranca_por_usuario_com_threema(client: AsyncClient, auth_as, cenario):
    c = cenario
    auth_as(c["admin"])
    criada = await _criar(
        client, c, cobranca_tipo="usuario", cobranca_usuario_id=str(c["israel"].id)
    )
    assert criada["cobranca_usuario"] == {"id": str(c["israel"].id), "nome": "israel"}
    # Trocar para "equipe" tira o usuário.
    r = await client.patch(f"/api/pricing/tarefas/{criada['id']}", json={"cobranca_tipo": "equipe"})
    assert r.status_code == 200, r.text
    assert r.json()["cobranca_tipo"] == "equipe"
    assert r.json()["cobranca_usuario"] is None
    # "plataforma" mandando um usuário junto: o usuário não fica.
    r = await client.patch(
        f"/api/pricing/tarefas/{criada['id']}",
        json={"cobranca_tipo": "plataforma", "cobranca_usuario_id": str(c["israel"].id)},
    )
    assert r.status_code == 200, r.text
    assert (r.json()["cobranca_tipo"], r.json()["cobranca_usuario"]) == ("plataforma", None)


@pytest.mark.asyncio
async def test_nao_admin_ve_tudo_mas_nao_cria_edita_nem_exclui(
    client: AsyncClient, auth_as, cenario
):
    c = cenario
    auth_as(c["admin"])
    criada = await _criar(client, c)

    # O administrador vê a tarefa inteira (sem a cerca de equipe da Contas).
    r = await client.get("/api/pricing/tarefas", params={"segment_id": str(c["celular"].id)})
    assert r.status_code == 200
    assert [x["nome"] for x in r.json()[0]["contas"]] == ["atlas", "kia", "nexus", "vortan", "VR"]
    # As opções: plataformas e contas (o "Todas (N)" das células), com os usuários e as equipes
    # da Cobrança (o menu é só dele).
    r = await client.get("/api/pricing/tarefas/opcoes", params={"segment_id": str(c["celular"].id)})
    assert r.status_code == 200, r.text
    assert [p["valor"] for p in r.json()["plataformas"]] == ["amazon", "mercadolivre", "shopee"]
    assert len(r.json()["contas"]) == 7
    assert r.json()["usuarios"] != [] and r.json()["equipes"] != []

    # M-823 (Eduardo 12/12/2026): o Gerente é só do administrador. londres (equipe 1, com o view
    # da Tabela e das Tarefas; até 12/12 lia a lista e as opções sem usuários nem equipes) e quem
    # vê a Tabela sem o view das Tarefas: 403 {"code": "admin_only"} na lista e nas opções; e
    # nenhum dos dois cria, edita ou exclui.
    for quem in (c["londres"], c["so_tabela"]):
        auth_as(quem)
        for caminho in ("/api/pricing/tarefas", "/api/pricing/tarefas/opcoes"):
            r = await client.get(caminho, params={"segment_id": str(c["celular"].id)})
            assert (r.status_code, r.json()["detail"]) == (403, {"code": "admin_only"})
        assert (await client.post("/api/pricing/tarefas", json=_corpo(c))).status_code == 403
        r = await client.patch(f"/api/pricing/tarefas/{criada['id']}", json={"tarefa": "outra"})
        assert r.status_code == 403
        assert (await client.delete(f"/api/pricing/tarefas/{criada['id']}")).status_code == 403


@pytest.mark.asyncio
async def test_departamento_pelo_slug_do_dept(client: AsyncClient, auth_as, cenario, resumo):
    """Quem vê a Tabela de Preços sem a permissão `segmentos` não tem o id da raiz
    (/api/segments recusa): as listas aceitam o `?dept=` da tela."""
    c = cenario
    auth_as(c["admin"])
    criada = await _criar(client, c)
    # M-823 (Eduardo 12/12/2026): o Gerente é só do administrador. O londres (sem `segmentos`)
    # não lê mais, nem pelo `?dept=` (até 12/12 lia); o administrador lê pelo slug.
    auth_as(c["londres"])
    for url in ("/api/pricing/tarefas", "/api/pricing/tarefas/opcoes", "/api/pricing/resumo"):
        r = await client.get(url, params={"dept": "celular"})
        assert (r.status_code, r.json()["detail"]) == (403, {"code": "admin_only"}), url
    auth_as(c["admin"])
    r = await client.get("/api/pricing/tarefas", params={"dept": "celular"})
    assert r.status_code == 200, r.text
    assert [t["id"] for t in r.json()] == [criada["id"]]
    assert (await client.get("/api/pricing/tarefas", params={"dept": "eletro"})).json() == []
    r = await client.get("/api/pricing/tarefas/opcoes", params={"dept": "celular"})
    assert r.status_code == 200 and len(r.json()["contas"]) == 7
    r = await client.get("/api/pricing/resumo", params={"dept": "celular"})
    assert [x["conta"] for x in r.json()["linhas"]] == [
        "atlas",
        "sem equipe",
        "vortan",
        "mega",
        "kia",
    ]
    # O segment_id vale antes do slug; slug que não é raiz: 400; nenhum dos dois: 422.
    r = await client.get(
        "/api/pricing/tarefas", params={"segment_id": str(c["eletro"].id), "dept": "celular"}
    )
    assert r.json() == []
    for url in ("/api/pricing/tarefas", "/api/pricing/tarefas/opcoes", "/api/pricing/resumo"):
        r = await client.get(url, params={"dept": "cel-1"})
        assert (r.status_code, r.json()["detail"]) == (400, {"code": "invalid_department"})
    for url in ("/api/pricing/tarefas/opcoes", "/api/pricing/resumo"):
        assert (await client.get(url)).status_code == 422
    # M-501: a lista sem nenhum dos dois devolve todas as tarefas (cada uma uma vez).
    r = await client.get("/api/pricing/tarefas")
    assert r.status_code == 200, r.text
    assert [t["id"] for t in r.json()] == [criada["id"]]


@pytest.mark.asyncio
async def test_tirar_plataforma_tira_as_contas_dela(
    client: AsyncClient, auth_as, cenario, db: AsyncSession
):
    c = cenario
    auth_as(c["admin"])
    criada = await _criar(
        client, c, plataformas=["shopee", "amazon"], conta_ids=_ids(c, "kia", "mega")
    )
    assert criada["plataformas"] == ["amazon", "shopee"]
    assert [x["nome"] for x in criada["contas"]] == ["kia", "mega"]

    r = await client.patch(f"/api/pricing/tarefas/{criada['id']}", json={"plataformas": ["amazon"]})
    assert r.status_code == 200, r.text
    assert r.json()["plataformas"] == ["amazon"]
    assert [x["nome"] for x in r.json()["contas"]] == ["kia"]
    guardada = await db.get(PricingTarefa, uuid.UUID(criada["id"]))
    await db.refresh(guardada)
    assert guardada.conta_ids == [c["contas"]["kia"].id]

    # Conta de plataforma que não está na tarefa: recusa e nada muda.
    r = await client.patch(
        f"/api/pricing/tarefas/{criada['id']}", json={"conta_ids": _ids(c, "kia", "mega")}
    )
    assert r.status_code == 422
    assert r.json()["detail"] == "Conta fora das plataformas escolhidas."
    # Plataformas e contas juntas numa gravação.
    r = await client.patch(
        f"/api/pricing/tarefas/{criada['id']}",
        json={"plataformas": ["amazon", "mercadolivre"], "conta_ids": _ids(c, "forpaper", "VR")},
    )
    assert r.status_code == 200, r.text
    assert [(x["plataforma"], x["nome"], x["equipe"]) for x in r.json()["contas"]] == [
        ("amazon", "VR", "2"),
        ("mercadolivre", "forpaper", "3"),
    ]


@pytest.mark.asyncio
async def test_editar_campo_a_campo_e_excluir(
    client: AsyncClient, auth_as, cenario, db: AsyncSession
):
    c = cenario
    auth_as(c["admin"])
    criada = await _criar(client, c)
    url = f"/api/pricing/tarefas/{criada['id']}"

    r = await client.patch(url, json={"vezes_por_dia": 6, "fim_de_semana": True})
    assert (r.json()["vezes_por_dia"], r.json()["fim_de_semana"]) == (6, True)
    r = await client.patch(url, json={"tarefa": "  Conferir os preços  "})
    assert r.json()["tarefa"] == "Conferir os preços"
    r = await client.patch(url, json={"vezes_por_dia": 5})
    assert r.status_code == 422
    r = await client.patch(url, json={"tarefa": ""})
    assert r.status_code == 422
    guardada = await db.get(PricingTarefa, uuid.UUID(criada["id"]))
    await db.refresh(guardada)
    assert (guardada.vezes_por_dia, guardada.tarefa) == (6, "Conferir os preços")

    # Excluir: 204; a linha do Resumo fica, sem a tarefa.
    db.add(
        PricingTarefaResumo(
            lote_id=uuid.uuid4(),
            tarefa_id=guardada.id,
            conta_id=c["contas"]["kia"].id,
            segment_id=c["celular"].id,
            plataforma="amazon",
            conta="kia",
            tarefa="Conferir os preços",
            equipes=[1],
            modo="equipe",
            resumo="Cobrança enviada à equipe 1 (heisenberg, londres)",
        )
    )
    await db.commit()
    assert (await client.delete(url)).status_code == 204
    assert (await client.delete(url)).status_code == 404
    assert (await client.patch(url, json={"tarefa": "x"})).status_code == 404
    db.expire_all()
    linha = (await db.execute(select(PricingTarefaResumo))).scalar_one()
    assert linha.tarefa_id is None and linha.conta == "kia"


@pytest.mark.asyncio
async def test_conta_arquivada_ou_excluida_depois_sai_da_lista(
    client: AsyncClient, auth_as, cenario, db: AsyncSession
):
    c = cenario
    auth_as(c["admin"])
    await _criar(client, c, conta_ids=_ids(c, "kia", "nexus", "vortan"))
    loja = await db.get(StoreInfo, c["lojas"]["kia"].id)
    loja.archived_at = datetime.now(UTC)
    await db.delete(await db.get(PricingAccount, c["contas"]["nexus"].id))
    await db.commit()
    r = await client.get("/api/pricing/tarefas", params={"segment_id": str(c["celular"].id)})
    assert [x["nome"] for x in r.json()[0]["contas"]] == ["vortan"]


@pytest.mark.asyncio
async def test_lista_em_ordem_de_plataforma_e_tarefa(client: AsyncClient, auth_as, cenario):
    c = cenario
    auth_as(c["admin"])
    await _criar(client, c, plataformas=["shopee"], conta_ids=_ids(c, "mega"), tarefa="b shopee")
    await _criar(client, c, tarefa="Zeta amazon")
    await _criar(client, c, tarefa="alfa amazon")
    await _criar(
        client,
        c,
        plataformas=["shopee", "amazon"],
        conta_ids=_ids(c, "mega", "kia"),
        tarefa="ambas",
    )
    r = await client.get("/api/pricing/tarefas", params={"segment_id": str(c["celular"].id)})
    assert [t["tarefa"] for t in r.json()] == ["alfa amazon", "Zeta amazon", "ambas", "b shopee"]


@pytest.mark.asyncio
async def test_opcoes_dos_menus(client: AsyncClient, auth_as, cenario):
    c = cenario
    auth_as(c["admin"])
    r = await client.get("/api/pricing/tarefas/opcoes", params={"segment_id": str(c["celular"].id)})
    assert r.status_code == 200, r.text
    corpo = r.json()
    # Só as plataformas com conta (não arquivada) no departamento, A–Z pelo rótulo.
    assert corpo["plataformas"] == [
        {"valor": "amazon", "rotulo": "Amazon"},
        {"valor": "mercadolivre", "rotulo": "ML"},
        {"valor": "shopee", "rotulo": "Shopee"},
    ]
    # Sem a arquivada, sem a coluna de catálogo e o par do ML numa conta só (a do Clássico).
    assert [(x["plataforma"], x["nome"], x["equipe"]) for x in corpo["contas"]] == [
        ("amazon", "atlas", "2"),
        ("amazon", "kia", "1"),
        ("amazon", "nexus", "2"),
        ("amazon", "vortan", "1"),
        ("amazon", "VR", "2"),
        ("mercadolivre", "forpaper", "3"),
        ("shopee", "mega", "1"),
    ]
    assert corpo["contas"][5]["id"] == str(c["contas"]["forpaper"].id)
    assert [u["nome"] for u in corpo["usuarios"]] == ["heisenberg", "israel", "londres", "marrocos"]
    assert corpo["equipes"] == [
        {"equipe": 1, "nome": "Equipe 1", "nomes": ["heisenberg", "londres"]},
        {"equipe": 2, "nome": "Equipe 2", "nomes": ["israel"]},
        {"equipe": 3, "nome": "Equipe 3", "nomes": ["marrocos"]},
    ]


@pytest.mark.asyncio
async def test_rodape_da_cobranca_com_o_nome_do_cadastro(
    client: AsyncClient, auth_as, cenario, db: AsyncSession
):
    """M-932: o Nome é o do cadastro, lido na hora; quem recebe, a ordem e o número não mudam."""
    c = cenario
    await db.execute(text("UPDATE equipes SET nome = 'Israel' WHERE id = 102"))
    await db.commit()
    auth_as(c["admin"])
    r = await client.get("/api/pricing/tarefas/opcoes", params={"segment_id": str(c["celular"].id)})
    assert r.status_code == 200, r.text
    assert r.json()["equipes"] == [
        {"equipe": 1, "nome": "Equipe 1", "nomes": ["heisenberg", "londres"]},
        {"equipe": 2, "nome": "Israel", "nomes": ["israel"]},
        {"equipe": 3, "nome": "Equipe 3", "nomes": ["marrocos"]},
    ]
    # M-977: código que não é equipe do cadastro (109, ou os soltos 201 e 10001) não recebe.
    fora = User(
        open_id="email:nove@davinci-test.com",
        email="nove@davinci-test.com",
        name="nove",
        sales_teams=[109, 201, 10001],
        threema="ABCD1234",
    )
    assert svc.equipes_da_cobranca([fora]) == []


@pytest.mark.asyncio
async def test_threema_invalido_nao_entra_na_cobranca(
    client: AsyncClient, auth_as, cenario, db: AsyncSession
):
    """A régua do disparo e de Cadastros › Envios Threema (`threema_id_valido`): quem tem o
    campo preenchido com um ID fora do formato não recebe, então o menu não oferece, o
    rodapé não cita e a rota recusa."""
    c = cenario
    marrocos = await db.get(User, c["marrocos"].id)
    marrocos.threema = "marrocos-3"  # preenchido, mas não é um ID do Threema
    await db.commit()
    auth_as(c["admin"])
    r = await client.get("/api/pricing/tarefas/opcoes", params={"segment_id": str(c["celular"].id)})
    assert [u["nome"] for u in r.json()["usuarios"]] == ["heisenberg", "israel", "londres"]
    assert [e["equipe"] for e in r.json()["equipes"]] == [1, 2]
    r = await client.post(
        "/api/pricing/tarefas",
        json=_corpo(c, cobranca_tipo="usuario", cobranca_usuario_id=str(c["marrocos"].id)),
    )
    assert r.status_code == 422
    assert r.json()["detail"] == "O usuário da cobrança precisa estar ativo e com Threema."


@pytest.mark.asyncio
async def test_conta_com_duas_equipes_sai_1_barra_2(db: AsyncSession, cenario):
    """A régua é a da coluna Equipe da Contas: loja de uma equipe + integração de outra."""
    c = cenario
    from app.models import Integration, IntegrationPlatform
    from app.security.cipher import encrypt_json

    integ = Integration(
        user_id=c["admin"].id,
        platform=IntegrationPlatform.AMAZON,
        name="kia",
        credentials=encrypt_json({"access_token": "x"}),
    )
    db.add(integ)
    await db.flush()
    loja2 = StoreInfo(
        user_id=c["admin"].id,
        platform="amazon",
        account_name="kia2",
        sales_team=102,
        integration_id=integ.id,
    )
    db.add(loja2)
    conta = await db.get(PricingAccount, c["contas"]["kia"].id)
    conta.integration_id = integ.id
    await db.commit()
    contas = {x.nome: x for x in await svc.contas_do_departamento(db, c["celular"].id)}
    assert contas["kia"].equipes == (1, 2)
    assert contas["kia"].equipe == "1 / 2"


# ------------------------------------------------------------------ Resumo


def _linha(c: dict, conta: str, equipes: list[int], quando: datetime, **kw) -> PricingTarefaResumo:
    campos: dict[str, Any] = {
        "lote_id": kw.pop("lote_id", uuid.uuid4()),
        "conta_id": c["contas"][conta].id if conta in c["contas"] else None,
        "segment_id": kw.pop("segment_id", c["celular"].id),
        "plataforma": kw.pop("plataforma", "amazon"),
        "conta": conta,
        "tarefa": TAREFA,
        "equipes": equipes,
        "executada_em": quando,
        "modo": "equipe",
        "resumo": "Cobrança enviada",
        "erro": kw.pop("erro", False),
    }
    campos.update(kw)
    return PricingTarefaResumo(**campos)


@pytest_asyncio.fixture
async def resumo(db: AsyncSession, cenario) -> dict[str, PricingTarefaResumo]:
    c = cenario
    t1 = datetime(2026, 12, 1, 16, 24, tzinfo=UTC)  # 13:24 de Brasília
    t0 = datetime(2026, 12, 1, 2, 0, tzinfo=UTC)  # 30/11 23:00 de Brasília
    lote = uuid.uuid4()
    linhas = {
        "vortan": _linha(c, "vortan", [1], t1, lote_id=lote, erro=True, erro_detalhe="falhou"),
        "atlas": _linha(c, "atlas", [2], t1, lote_id=lote, erro=True),
        "mega": _linha(c, "mega", [1, 2], t1, lote_id=lote, plataforma="shopee"),
        "sem": _linha(c, "sem equipe", [], t1, lote_id=lote),
        "antiga": _linha(c, "kia", [1], t0),
        "eletro": _linha(c, "eletro1", [1], t1, segment_id=c["eletro"].id),
    }
    db.add_all(linhas.values())
    await db.commit()
    return linhas


async def _resumo(client: AsyncClient, c: dict, **params) -> dict:
    r = await client.get(
        "/api/pricing/resumo", params={"segment_id": str(c["celular"].id), **params}
    )
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.asyncio
async def test_resumo_admin_ve_tudo_em_ordem(client: AsyncClient, auth_as, cenario, resumo):
    c = cenario
    auth_as(c["admin"])
    corpo = await _resumo(client, c)
    assert corpo["cortado"] is False
    # Mais novas primeiro; no mesmo disparo, plataforma e conta A–Z.
    assert [(x["plataforma"], x["conta"], x["equipe"]) for x in corpo["linhas"]] == [
        ("amazon", "atlas", "2"),
        ("amazon", "sem equipe", None),
        ("amazon", "vortan", "1"),
        ("shopee", "mega", "1 / 2"),
        ("amazon", "kia", "1"),
    ]
    # M-928: as mesmas equipes, uma a uma, com o Nome do cadastro.
    um, dois = {"numero": 1, "nome": "Equipe 1"}, {"numero": 2, "nome": "Equipe 2"}
    assert [(x["conta"], x["equipes"]) for x in corpo["linhas"]] == [
        ("atlas", [dois]),
        ("sem equipe", []),
        ("vortan", [um]),
        ("mega", [um, dois]),
        ("kia", [um]),
    ]
    vortan = corpo["linhas"][2]
    assert vortan["erro"] is True and vortan["erro_detalhe"] == "falhou"
    assert vortan["modo"] == "equipe" and vortan["tarefa"] == TAREFA
    assert vortan["melhoria"] is None and vortan["lote_id"] == str(resumo["vortan"].lote_id)
    assert vortan["executada_em"].startswith("2026-12-01T16:24:00")


@pytest.mark.asyncio
async def test_resumo_o_nome_da_equipe_e_o_do_cadastro_de_agora(
    client: AsyncClient, auth_as, cenario, resumo, db: AsyncSession, equipe_4
):
    """M-928: renomear vale na próxima leitura; a linha continua com os números da hora. Número
    fora do cadastro (equipe excluída) vai sem nome, nunca "Equipe 107" nem "Equipe 7"."""
    c = cenario
    auth_as(c["admin"])
    await db.execute(text("UPDATE equipes SET nome = 'Londres' WHERE id = 101"))
    velha = _linha(
        c, "velha", [7, 2, 7], datetime(2026, 12, 1, 16, 24, tzinfo=UTC), plataforma="temu"
    )
    nova = _linha(c, "nova", [4], datetime(2026, 12, 1, 16, 24, tzinfo=UTC), plataforma="temu")
    db.add_all([velha, nova])
    await db.commit()
    londres, dois = {"numero": 1, "nome": "Londres"}, {"numero": 2, "nome": "Equipe 2"}
    equipes = {x["conta"]: x["equipes"] for x in (await _resumo(client, c))["linhas"]}
    assert equipes["mega"] == [londres, dois]
    assert equipes["velha"] == [dois, {"numero": 7, "nome": None}]
    assert equipes["nova"] == [{"numero": 4, "nome": "Equipe 4"}]
    await db.refresh(resumo["mega"])
    assert resumo["mega"].equipes == [1, 2]
    # As duas rotas que devolvem a linha mandam o mesmo que o GET, lendo o cadastro sozinhas.
    await db.execute(text("UPDATE equipes SET nome = 'Norte' WHERE id = 102"))
    await db.commit()
    url = f"/api/pricing/resumo/{resumo['atlas'].id}"
    norte = [{"numero": 2, "nome": "Norte"}]
    r = await client.patch(f"{url}/melhoria-equipe", json={"melhoria_equipe": "Cobrar antes."})
    assert (r.status_code, r.json()["equipes"], r.json()["equipe"]) == (200, norte, "2")
    await db.execute(text("UPDATE equipes SET nome = 'Sul' WHERE id = 102"))
    await db.commit()
    r = await client.patch(f"{url}/melhoria", json={"melhoria": "Cobrar antes."})
    assert (r.status_code, r.json()["equipes"]) == (200, [{"numero": 2, "nome": "Sul"}])
    equipes = {x["conta"]: x["equipes"] for x in (await _resumo(client, c))["linhas"]}
    assert equipes["atlas"] == [{"numero": 2, "nome": "Sul"}]


async def _cerca(db: AsyncSession, c: dict, quem: User, *filtros) -> list[str]:
    """As contas das linhas do Celular que passam na cerca de equipe do Resumo de `quem`
    (`svc.equipes_que_ve` + `svc.clausula_resumo_visivel`, o mesmo WHERE da rota), na ordem do
    Resumo. M-823: só o administrador lê o Resumo pela rota (e vê tudo); a cerca continua no
    serviço."""
    equipes = await svc.equipes_que_ve(db, quem)
    rows = await db.execute(
        select(PricingTarefaResumo.conta)
        .where(
            PricingTarefaResumo.segment_id == c["celular"].id,
            svc.clausula_resumo_visivel(equipes),
            *filtros,
        )
        .order_by(*svc.ordem_do_resumo())
    )
    return list(rows.scalars())


@pytest.mark.asyncio
async def test_resumo_cerca_pela_equipe_gravada(
    client: AsyncClient, auth_as, cenario, resumo, db: AsyncSession
):
    c = cenario
    # M-823 (Eduardo 12/12/2026): o Gerente é só do administrador. Quem não é leva o 403 na rota
    # (até 12/12 cada um lia as linhas da sua equipe); o administrador lê as 5 linhas do Celular.
    sem_tabela = _pessoa("sem tabela", vendas=[101], permissions={"tabela_precos_tarefas": VER})
    db.add(sem_tabela)
    await db.commit()
    for quem in (c["londres"], c["israel"], c["sem_threema"], c["so_tabela"], sem_tabela):
        auth_as(quem)
        r = await client.get("/api/pricing/resumo", params={"segment_id": str(c["celular"].id)})
        assert (r.status_code, r.json()["detail"]) == (403, {"code": "admin_only"}), quem.name
    auth_as(c["admin"])
    assert len((await _resumo(client, c))["linhas"]) == 5

    # A cerca pela equipe GRAVADA continua no serviço (a régua da Contas).
    londres = await db.get(User, c["londres"].id)  # equipe 101 = 1
    assert await _cerca(db, c, londres) == ["vortan", "mega", "kia"]
    israel = await db.get(User, c["israel"].id)  # equipe 102 = 2
    assert await _cerca(db, c, israel) == ["atlas", "mega"]
    # Sem equipe (paris) vê tudo, como na Contas; o administrador também.
    assert len(await _cerca(db, c, await db.get(User, c["sem_threema"].id))) == 5
    assert await svc.equipes_que_ve(db, await db.get(User, c["admin"].id)) is None
    # "Ver todas as contas" da Tabela de Preços solta a cerca também aqui.
    israel.permissions = {**israel.permissions, "tabela_precos_todas_contas": VER}
    await db.commit()
    assert len(await _cerca(db, c, await db.get(User, c["israel"].id))) == 5


@pytest.mark.asyncio
async def test_resumo_filtro_de_data_em_dias_de_brasilia(
    client: AsyncClient, auth_as, cenario, resumo
):
    c = cenario
    auth_as(c["admin"])
    so_01 = await _resumo(client, c, de="2026-12-01", ate="2026-12-01")
    assert "kia" not in [x["conta"] for x in so_01["linhas"]]
    assert len(so_01["linhas"]) == 4
    so_30 = await _resumo(client, c, de="2026-11-30", ate="2026-11-30")
    assert [x["conta"] for x in so_30["linhas"]] == ["kia"]
    assert len((await _resumo(client, c, de="2026-11-30"))["linhas"]) == 5
    assert len((await _resumo(client, c, ate="2026-11-30"))["linhas"]) == 1
    r = await client.get(
        "/api/pricing/resumo",
        params={"segment_id": str(c["celular"].id), "de": "2026-12-02", "ate": "2026-12-01"},
    )
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_resumo_cortado_no_teto(client: AsyncClient, auth_as, cenario, resumo, monkeypatch):
    c = cenario
    auth_as(c["admin"])
    monkeypatch.setattr(svc, "TETO_RESUMO", 3)
    corpo = await _resumo(client, c)
    assert corpo["cortado"] is True
    assert len(corpo["linhas"]) == 3


@pytest.mark.asyncio
async def test_resumo_filtro_de_erro_antes_do_teto(
    client: AsyncClient, auth_as, cenario, resumo, monkeypatch, db: AsyncSession
):
    """A tela abre com Erro = Sim: o filtro vai ao servidor, antes do teto, para a linha com
    erro mais antiga não sumir atrás das linhas sem erro mais novas."""
    c = cenario
    auth_as(c["admin"])
    so_erro = await _resumo(client, c, erro="true")
    assert [x["conta"] for x in so_erro["linhas"]] == ["atlas", "vortan"]
    sem_erro = await _resumo(client, c, erro="false")
    assert [x["conta"] for x in sem_erro["linhas"]] == ["sem equipe", "mega", "kia"]
    # Com o teto em 2, as 2 mais novas sem filtro seriam atlas e "sem equipe"; com Erro = Sim
    # vêm as duas com erro.
    monkeypatch.setattr(svc, "TETO_RESUMO", 2)
    corpo = await _resumo(client, c, erro="true")
    assert ([x["conta"] for x in corpo["linhas"]], corpo["cortado"]) == (["atlas", "vortan"], False)
    # Junto com a cerca (no serviço): o londres (equipe 1) vê só a vortan. M-823 (Eduardo
    # 12/12/2026): o Gerente é só do administrador — pela rota ele leva o 403 (até 12/12 lia).
    londres = await db.get(User, c["londres"].id)
    assert await _cerca(db, c, londres, PricingTarefaResumo.erro.is_(True)) == ["vortan"]
    auth_as(londres)
    r = await client.get(
        "/api/pricing/resumo", params={"segment_id": str(c["celular"].id), "erro": "true"}
    )
    assert (r.status_code, r.json()["detail"]) == (403, {"code": "admin_only"})


@pytest.mark.asyncio
async def test_melhoria_so_em_linha_com_erro_e_tira_o_aviso_do_sino(
    client: AsyncClient, auth_as, cenario, resumo, db: AsyncSession
):
    c = cenario
    vortan, atlas = resumo["vortan"], resumo["atlas"]
    for linha in (vortan, atlas):
        await emit_alert(
            db,
            type=AlertType.TABELA_PRECOS_MELHORIA,
            title="Escreva a melhoria",
            escopo="adm",
            dedupe_key=svc.chave_aviso_melhoria(linha.id),
        )
    # O pessoal do londres (equipe 1) da vortan — de antes da M-823 — sai junto com o dos
    # administradores.
    await emit_alert(
        db,
        type=AlertType.TABELA_PRECOS_MELHORIA,
        title="Escreva a melhoria",
        escopo="pessoal",
        user_id=c["londres"].id,
        dedupe_key=svc.chave_aviso_melhoria(vortan.id),
    )
    await db.commit()

    # M-823 (Eduardo 12/12/2026): o Gerente é só do administrador. O londres, da equipe da linha,
    # não grava mais a melhoria (até 12/12 gravava): 403, e nada sai do sino.
    url = f"/api/pricing/resumo/{vortan.id}/melhoria"
    antes = sorted((await db.execute(select(Alert.dedupe_key))).scalars().all())
    auth_as(c["londres"])
    r = await client.patch(url, json={"melhoria": "x"})
    assert (r.status_code, r.json()["detail"]) == (403, {"code": "admin_only"})
    assert sorted((await db.execute(select(Alert.dedupe_key))).scalars().all()) == antes
    assert svc.chave_aviso_melhoria(vortan.id) in antes

    auth_as(c["admin"])
    r = await client.patch(url, json={"melhoria": "  Conferir o estoque antes  "})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["melhoria"] == "Conferir o estoque antes"
    assert corpo["melhoria_por_nome"] == "heisenberg"
    assert corpo["melhoria_em"] is not None
    chaves = (await db.execute(select(Alert.dedupe_key))).scalars().all()
    assert chaves == [svc.chave_aviso_melhoria(atlas.id)]  # só o da linha saiu

    # Edita a melhoria já escrita.
    r = await client.patch(url, json={"melhoria": "Outra"})
    assert (r.json()["melhoria"], r.json()["melhoria_por_nome"]) == ("Outra", "heisenberg")

    # Texto vazio e linha sem erro.
    assert (await client.patch(url, json={"melhoria": "   "})).status_code == 422
    r = await client.patch(
        f"/api/pricing/resumo/{resumo['mega'].id}/melhoria", json={"melhoria": "x"}
    )
    assert r.status_code == 422
    # A linha de outra equipe: M-823, o israel leva o 403 antes da cerca (até 12/12: 404, fora
    # da cerca).
    auth_as(c["israel"])
    r = await client.patch(url, json={"melhoria": "x"})
    assert (r.status_code, r.json()["detail"]) == (403, {"code": "admin_only"})
    vortan_id, admin_id = vortan.id, c["admin"].id
    db.expire_all()
    guardada = await db.get(PricingTarefaResumo, vortan_id)
    assert guardada.melhoria == "Outra"
    assert guardada.melhoria_por == admin_id


@pytest.mark.asyncio
async def test_apagar_resumo_antigo_leva_os_avisos(db: AsyncSession, cenario):
    c = cenario
    agora = datetime.now(UTC)
    velha = _linha(c, "kia", [1], agora - timedelta(days=181), erro=True)
    nova = _linha(c, "vortan", [1], agora - timedelta(days=10), erro=True)
    db.add_all([velha, nova])
    await db.flush()
    for linha in (velha, nova):
        a = await emit_alert(
            db,
            type=AlertType.TABELA_PRECOS_MELHORIA,
            title="Escreva a melhoria",
            escopo="adm",
            dedupe_key=svc.chave_aviso_melhoria(linha.id),
        )
        if linha is velha:
            await db.execute(
                text("UPDATE alerts SET created_at = :q WHERE id = :i"),
                {"q": agora - timedelta(days=181), "i": a.id},
            )
    await db.commit()
    assert await svc.apagar_resumo_antigo(db, agora=agora) == 1
    await db.commit()
    assert (await db.execute(select(PricingTarefaResumo.id))).scalars().all() == [nova.id]
    assert (await db.execute(select(Alert.dedupe_key))).scalars().all() == [
        svc.chave_aviso_melhoria(nova.id)
    ]


@pytest.mark.asyncio
async def test_limpeza_dos_60_dias_nao_tira_o_aviso_sem_melhoria(db: AsyncSession, cenario):
    """O `alerts_cleanup` (60 dias) leva os outros alertas velhos, mas não o "Escreva a
    melhoria": ele só sai quando a melhoria é escrita ou com a linha (180 dias)."""
    from app.worker import alerts_cleanup

    c = cenario
    velho = datetime.now(UTC) - timedelta(days=61)
    for tipo, chave in ((AlertType.TABELA_PRECOS_MELHORIA, "melhoria"), (AlertType.GENERIC, "x")):
        a = await emit_alert(db, type=tipo, title="t", escopo="adm", dedupe_key=chave)
        await db.execute(
            text("UPDATE alerts SET created_at = :q WHERE id = :i"), {"q": velho, "i": a.id}
        )
    await db.commit()
    assert c is not None
    await alerts_cleanup({})
    db.expire_all()
    assert (await db.execute(select(Alert.dedupe_key))).scalars().all() == ["melhoria"]


@pytest.mark.asyncio
async def test_linha_do_resumo_tira_a_foto_da_conta(db: AsyncSession, cenario):
    """O que o disparo usa para gravar: a foto da hora (plataforma, nome, equipes, texto)."""
    c = cenario
    tarefa = PricingTarefa(
        segment_id=c["celular"].id,
        plataformas=["amazon"],
        conta_ids=[c["contas"]["kia"].id, c["contas"]["velha"].id],
        tarefa=TAREFA,
        vezes_por_dia=1,
        cobranca_tipo="equipe",
    )
    db.add(tarefa)
    await db.commit()
    contas = svc.contas_da_tarefa(tarefa, await svc.contas_do_departamento(db, c["celular"].id))
    assert [x.nome for x in contas] == ["kia"]  # a arquivada fica de fora
    quando = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    linha = svc.linha_do_resumo(
        lote_id=uuid.uuid4(),
        tarefa=tarefa,
        conta=contas[0],
        executada_em=quando,
        resumo="Cobrança enviada à equipe 1 (heisenberg, londres)",
        erro=False,
    )
    db.add(linha)
    await db.commit()
    await db.refresh(linha)
    assert (linha.plataforma, linha.conta, linha.equipes, linha.modo) == (
        "amazon",
        "kia",
        [1],
        "equipe",
    )
    assert (linha.tarefa_id, linha.conta_id, linha.segment_id) == (
        tarefa.id,
        c["contas"]["kia"].id,
        c["celular"].id,
    )
    assert linha.erro is False and linha.executada_em == quando


# ------------------------------------------------------------------ Centros de custo (M-501)
#
# Pedido M-501 (05/12/2026): "Cada linha poderá ter mais de um centro de custo para selecionar
# plataforma e conta." A tarefa guarda os centros em `pricing_tarefa_centros`; contas,
# plataformas, cobrança e Resumo usam todos. O `segment_id` segue entrando e saindo (a tela de
# hoje). A cobrança e o Resumo do disparo ficam em `test_precos_tarefas_disparo.py`; a 0573, em
# `test_precos_tarefas_centros_migration.py`.


@pytest_asyncio.fixture
async def centros(db: AsyncSession, cenario) -> dict[str, Any]:
    """O cenário da M-218 com contas também no Eletro — a kia (Amazon) e a mega (Shopee) com a
    MESMA loja das do Celular (na produção a loja tem uma conta em cada centro: equipe 1), além
    da eletro1 — e o Mala com uma Amazon (mala1, sem loja)."""
    c = cenario
    mala = Segment(name="Mala", slug="mala", sort_order=2)
    db.add(mala)
    await db.flush()

    def conta(nome: str, plataforma: PricingPlatform, seg: Segment, loja=None) -> PricingAccount:
        return PricingAccount(
            user_id=c["admin"].id,
            name=nome,
            platform=plataforma,
            segment_id=seg.id,
            commission=Decimal("0.14"),
            store_info_id=loja.id if loja is not None else None,
        )

    novas = {
        "kia_e": conta("kia", PricingPlatform.AMAZON, c["eletro"], c["lojas"]["kia"]),
        "mega_e": conta("mega", PricingPlatform.SHOPEE, c["eletro"], c["lojas"]["mega"]),
        "mala1": conta("mala1", PricingPlatform.AMAZON, mala),
    }
    db.add_all(novas.values())
    await db.commit()
    c["contas"].update(novas)
    c["mala"] = mala
    return c


def _sid(c: dict, *nomes: str) -> list[str]:
    return [str(c[n].id) for n in nomes]


async def _centros_gravados(db: AsyncSession, tarefa_id: str) -> set[uuid.UUID]:
    # Sem expire_all: o cenário segue lendo os ids das contas (o SELECT já lê o gravado).
    await db.commit()
    return set(
        (
            await db.execute(
                select(PricingTarefaCentro.segment_id).where(
                    PricingTarefaCentro.tarefa_id == uuid.UUID(tarefa_id)
                )
            )
        ).scalars()
    )


@pytest.mark.asyncio
async def test_m501_cria_com_dois_centros_em_ordem_e_contas_dos_dois(
    client: AsyncClient, auth_as, centros, db: AsyncSession
):
    c = centros
    auth_as(c["admin"])
    # Pedidos fora de ordem: a lista volta A–Z pelo nome (Celular, Eletro).
    criada = await _criar(
        client,
        c,
        segment_id=None,
        segment_ids=_sid(c, "eletro", "celular"),
        plataformas=["shopee", "amazon"],
        conta_ids=_ids(c, "kia", "vortan", "kia_e", "eletro1", "mega_e"),
    )
    cel, ele = str(c["celular"].id), str(c["eletro"].id)
    assert criada["segment_ids"] == [cel, ele]
    assert criada["segment_id"] == cel  # o primeiro A–Z, só para compatibilidade
    # Plataforma e nome A–Z; a mesma conta da loja nos dois centros, uma de cada centro.
    assert [
        (x["plataforma"], x["nome"], x["segment_id"], x["equipe"]) for x in criada["contas"]
    ] == [
        ("amazon", "eletro1", ele, "1"),
        ("amazon", "kia", cel, "1"),
        ("amazon", "kia", ele, "1"),
        ("amazon", "vortan", cel, "1"),
        ("shopee", "mega", ele, "1"),
    ]
    guardada = await db.get(PricingTarefa, uuid.UUID(criada["id"]))
    await db.refresh(guardada)
    assert guardada.segment_id == c["celular"].id
    assert await _centros_gravados(db, criada["id"]) == {c["celular"].id, c["eletro"].id}

    # Os dois juntos: vale o segment_ids (o segment_id sozinho é só para a tela de antes).
    outra = await _criar(
        client, c, segment_id=str(c["mala"].id), segment_ids=_sid(c, "celular", "eletro")
    )
    assert outra["segment_ids"] == [cel, ele]
    # Repetido conta uma vez.
    repetida = await _criar(client, c, segment_ids=_sid(c, "celular", "celular"))
    assert repetida["segment_ids"] == [cel]
    assert await _centros_gravados(db, repetida["id"]) == {c["celular"].id}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("centros_pedidos", "contas", "frase"),
    [
        ([], ("kia",), "Escolha pelo menos um centro de custo."),
        (None, ("kia",), "Escolha pelo menos um centro de custo."),
        (("celular", "folha"), ("kia",), "Centro de custo inválido."),
        (("celular", "eletro"), ("kia", "mala1"), "Conta de outro centro de custo."),
        (("celular",), ("kia", "kia_e"), "Conta de outro centro de custo."),
        (("celular", "eletro"), ("kia", "velha"), "Conta arquivada."),
    ],
)
async def test_m501_recusas_dos_centros_nao_gravam_nada(
    client: AsyncClient, auth_as, centros, db: AsyncSession, centros_pedidos, contas, frase
):
    c = centros
    auth_as(c["admin"])
    folha = (await db.execute(select(Segment.id).where(Segment.slug == "cel-1"))).scalar_one()
    corpo = _corpo(c, segment_id=None, conta_ids=_ids(c, *contas))
    if centros_pedidos is not None:
        corpo["segment_ids"] = [
            str(folha) if n == "folha" else str(c[n].id) for n in centros_pedidos
        ]
    r = await client.post("/api/pricing/tarefas", json=corpo)
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == frase
    assert await _quantas(db) == 0
    assert (
        await db.execute(select(func.count()).select_from(PricingTarefaCentro))
    ).scalar_one() == 0


@pytest.mark.asyncio
async def test_m501_lista_sem_centro_uma_vez_so_e_com_centro_as_que_o_tem(
    client: AsyncClient, auth_as, centros, db: AsyncSession
):
    """(c) Sem `dept`, cada tarefa uma vez só; com `dept` (ou `segment_id`), as que têm aquele
    centro entre os seus."""
    c = centros
    auth_as(c["admin"])
    dupla = await _criar(
        client,
        c,
        segment_ids=_sid(c, "celular", "eletro"),
        conta_ids=_ids(c, "kia", "kia_e"),
        tarefa="dupla",
    )
    so_cel = await _criar(client, c, tarefa="so celular")  # a tela de hoje: só segment_id
    so_ele = await _criar(
        client, c, segment_id=str(c["eletro"].id), conta_ids=_ids(c, "eletro1"), tarefa="so eletro"
    )
    # Uma gravada direto no banco, sem linha em pricing_tarefa_centros (como o código de antes
    # gravaria depois da 0573): vale com o segment_id como centro único.
    antiga = PricingTarefa(
        segment_id=c["eletro"].id,
        plataformas=["amazon"],
        conta_ids=[c["contas"]["eletro1"].id],
        tarefa="antiga",
        vezes_por_dia=1,
        cobranca_tipo="equipe",
    )
    db.add(antiga)
    await db.commit()

    r = await client.get("/api/pricing/tarefas")
    assert r.status_code == 200, r.text
    ids = [t["id"] for t in r.json()]
    assert len(ids) == len(set(ids)) == 4
    assert set(ids) == {dupla["id"], so_cel["id"], so_ele["id"], str(antiga.id)}
    por_id = {t["id"]: t for t in r.json()}
    assert por_id[str(antiga.id)]["segment_ids"] == [str(c["eletro"].id)]
    assert [x["nome"] for x in por_id[str(antiga.id)]["contas"]] == ["eletro1"]
    assert [x["nome"] for x in por_id[dupla["id"]]["contas"]] == ["kia", "kia"]

    async def lista(**params) -> set[str]:
        r = await client.get("/api/pricing/tarefas", params=params)
        assert r.status_code == 200, r.text
        ids = [t["id"] for t in r.json()]
        assert len(ids) == len(set(ids))
        return set(ids)

    assert await lista(dept="celular") == {dupla["id"], so_cel["id"]}
    assert await lista(dept="eletro") == {dupla["id"], so_ele["id"], str(antiga.id)}
    assert await lista(segment_id=str(c["eletro"].id)) == await lista(dept="eletro")
    assert await lista(dept="mala") == set()
    # M-823 (Eduardo 12/12/2026): o Gerente é só do administrador. Quem só via (sem a cerca de
    # equipe) lia igual até 12/12; agora leva o 403.
    auth_as(c["londres"])
    r = await client.get("/api/pricing/tarefas")
    assert (r.status_code, r.json()["detail"]) == (403, {"code": "admin_only"})


@pytest_asyncio.fixture
async def trinta_e_trinta(db: AsyncSession) -> dict[str, Any]:
    """(b) A tarefa "ads" da prévia 97 com Celular e Eletro e as plataformas Amazon, ML, Shopee e
    TikTok: em 05/12/2026 eram 30 contas em cada centro (Amazon 5, ML 2, Shopee 16, TikTok 7).
    Aqui as mesmas contagens, com o que NÃO conta junto: a metade Premium do par do ML, a coluna
    de catálogo, uma Amazon de loja arquivada, uma Magalu (outra plataforma) em cada centro e
    duas Amazon no Mala."""
    admin = _pessoa("heisenberg", role=UserRole.ADMIN)
    so_ve = _pessoa(
        "so ve",
        vendas=[101],
        permissions={"tabela_precos": VER, "tabela_precos_tarefas": VER},
    )
    db.add_all([admin, so_ve])
    await db.flush()
    segs = {
        "celular": Segment(name="Celular", slug="celular", sort_order=0),
        "eletro": Segment(name="Eletro", slug="eletro", sort_order=1),
        "mala": Segment(name="Mala", slug="mala", sort_order=2),
    }
    db.add_all(segs.values())
    arquivada = StoreInfo(
        user_id=admin.id,
        platform="amazon",
        account_name="velha",
        sales_team=101,
        archived_at=datetime.now(UTC),
    )
    db.add(arquivada)
    await db.flush()

    def conta(nome: str, plataforma: str, seg: Segment, **kw) -> PricingAccount:
        return PricingAccount(
            user_id=admin.id,
            name=nome,
            platform=PricingPlatform(plataforma),
            segment_id=seg.id,
            commission=Decimal("0.14"),
            **kw,
        )

    contas: list[PricingAccount] = []
    bases: list[PricingAccount] = []
    for chave in ("celular", "eletro"):
        seg = segs[chave]
        for plataforma, n in (("amazon", 5), ("shopee", 16), ("tiktok", 7)):
            contas += [conta(f"{plataforma[:2]}{i}", plataforma, seg) for i in range(1, n + 1)]
        par = uuid.uuid4()
        m1 = conta("m1", "mercadolivre", seg, listing_type="ml classico", par_id=par)
        contas += [
            m1,
            conta("m1", "mercadolivre", seg, listing_type="ml premium", par_id=par),
            conta("m2", "mercadolivre", seg),
            conta("g1", "magalu", seg),
            conta("velha", "amazon", seg, store_info_id=arquivada.id),
        ]
        bases.append(m1)
    contas += [conta(f"x{i}", "amazon", segs["mala"]) for i in (1, 2)]
    db.add_all(contas)
    await db.flush()
    db.add_all(
        PricingAccount(
            user_id=admin.id,
            name="m1",
            platform=PricingPlatform.ML,
            segment_id=b.segment_id,
            canal=CANAL_CATALOGO,
            conta_base_id=b.id,
            listing_type="ml classico",
        )
        for b in bases
    )
    await db.commit()
    return {"admin": admin, "so_ve": so_ve, **segs}


ADS_PLATAFORMAS = ("amazon", "mercadolivre", "shopee", "tiktok")


@pytest.mark.asyncio
async def test_m501_ads_com_celular_e_eletro_oferece_60_contas_30_de_cada(
    client: AsyncClient, auth_as, trinta_e_trinta
):
    t = trinta_e_trinta
    cel, ele, mala = (str(t[n].id) for n in ("celular", "eletro", "mala"))
    auth_as(t["admin"])

    # Um centro: as opções de hoje (30 das 4 plataformas + a Magalu).
    r = await client.get("/api/pricing/tarefas/opcoes", params={"segment_id": cel})
    assert r.status_code == 200, r.text
    assert len(r.json()["contas"]) == 31
    # Os dois centros: a união (o "Todas (60)" da prévia).
    r = await client.get(
        "/api/pricing/tarefas/opcoes", params=[("segment_id", cel), ("segment_id", ele)]
    )
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert [p["valor"] for p in corpo["plataformas"]] == [
        "amazon",
        "magalu",
        "mercadolivre",
        "shopee",
        "tiktok",
    ]
    oferecidas = [x for x in corpo["contas"] if x["plataforma"] in ADS_PLATAFORMAS]
    assert len(oferecidas) == 60
    assert Counter(x["segment_id"] for x in oferecidas) == {cel: 30, ele: 30}
    assert Counter((x["segment_id"], x["plataforma"]) for x in oferecidas) == {
        (s, p): n
        for s in (cel, ele)
        for p, n in (("amazon", 5), ("mercadolivre", 2), ("shopee", 16), ("tiktok", 7))
    }
    assert len(corpo["contas"]) == 62
    assert mala not in {x["segment_id"] for x in corpo["contas"]}
    # As mesmas opções pelos slugs (`dept` repetido).
    r = await client.get(
        "/api/pricing/tarefas/opcoes", params=[("dept", "celular"), ("dept", "eletro")]
    )
    assert r.status_code == 200, r.text
    assert [x["id"] for x in r.json()["contas"]] == [x["id"] for x in corpo["contas"]]
    # M-823 (Eduardo 12/12/2026): o Gerente é só do administrador. Quem só vê (até 12/12 lia as
    # mesmas opções pelos slugs, sem usuários) leva o 403.
    auth_as(t["so_ve"])
    r = await client.get(
        "/api/pricing/tarefas/opcoes", params=[("dept", "celular"), ("dept", "eletro")]
    )
    assert (r.status_code, r.json()["detail"]) == (403, {"code": "admin_only"})

    # A tarefa "ads" com "Todas (60)": a lista devolve as 60 (30 de cada centro).
    auth_as(t["admin"])
    r = await client.post(
        "/api/pricing/tarefas",
        json={
            "segment_ids": [ele, cel],
            "plataformas": list(ADS_PLATAFORMAS),
            "conta_ids": [x["id"] for x in oferecidas],
            "tarefa": "ads",
            "vezes_por_dia": 1,
            "cobranca_tipo": "equipe",
        },
    )
    assert r.status_code == 201, r.text
    ads = r.json()
    assert ads["segment_ids"] == [cel, ele]
    assert len(ads["contas"]) == 60
    assert Counter(x["segment_id"] for x in ads["contas"]) == {cel: 30, ele: 30}
    for dept in ("celular", "eletro"):
        (lida,) = (await client.get("/api/pricing/tarefas", params={"dept": dept})).json()
        assert lida["id"] == ads["id"] and len(lida["contas"]) == 60


@pytest.mark.asyncio
async def test_m501_tirar_um_centro_tira_as_contas_dele(
    client: AsyncClient, auth_as, centros, db: AsyncSession
):
    """(d) Tirar o Celular tira as contas do Celular na mesma gravação."""
    c = centros
    auth_as(c["admin"])
    cel, ele = str(c["celular"].id), str(c["eletro"].id)
    criada = await _criar(
        client,
        c,
        segment_ids=[cel, ele],
        plataformas=["amazon", "shopee"],
        conta_ids=_ids(c, "kia", "vortan", "mega", "kia_e", "mega_e", "eletro1"),
    )
    assert len(criada["contas"]) == 6
    url = f"/api/pricing/tarefas/{criada['id']}"

    r = await client.patch(url, json={"segment_ids": [ele]})
    assert r.status_code == 200, r.text
    assert (r.json()["segment_ids"], r.json()["segment_id"]) == ([ele], ele)
    assert [(x["nome"], x["segment_id"]) for x in r.json()["contas"]] == [
        ("eletro1", ele),
        ("kia", ele),
        ("mega", ele),
    ]
    guardada = await db.get(PricingTarefa, uuid.UUID(criada["id"]))
    await db.refresh(guardada)
    assert guardada.conta_ids == [c["contas"][n].id for n in ("kia_e", "mega_e", "eletro1")]
    assert guardada.segment_id == c["eletro"].id
    assert await _centros_gravados(db, criada["id"]) == {c["eletro"].id}

    # Conta do centro que saiu: recusa e nada muda.
    r = await client.patch(url, json={"conta_ids": _ids(c, "kia", "kia_e")})
    assert (r.status_code, r.json()["detail"]) == (422, "Conta de outro centro de custo.")
    for corpo, frase in (
        ({"segment_ids": []}, "Escolha pelo menos um centro de custo."),
        ({"segment_ids": None}, "Escolha pelo menos um centro de custo."),
        ({"segment_id": None}, "Escolha pelo menos um centro de custo."),
        ({"segment_ids": [ele, str(uuid.uuid4())]}, "Centro de custo inválido."),
    ):
        r = await client.patch(url, json=corpo)
        assert (r.status_code, r.json()["detail"]) == (422, frase), corpo
    assert await _centros_gravados(db, criada["id"]) == {c["eletro"].id}

    # Centros e contas juntos, numa gravação.
    r = await client.patch(
        url, json={"segment_ids": [cel, ele], "conta_ids": _ids(c, "kia", "kia_e")}
    )
    assert r.status_code == 200, r.text
    assert [(x["nome"], x["segment_id"]) for x in r.json()["contas"]] == [
        ("kia", cel),
        ("kia", ele),
    ]
    # Editar outro campo não mexe nos centros.
    r = await client.patch(url, json={"tarefa": "Conferir os preços"})
    assert r.json()["segment_ids"] == [cel, ele]
    # Só o segment_id: vale como lista de um (o Eletro sai, a kia dele junto).
    r = await client.patch(url, json={"segment_id": cel})
    assert r.status_code == 200, r.text
    assert (r.json()["segment_ids"], [x["segment_id"] for x in r.json()["contas"]]) == (
        [cel],
        [cel],
    )
    assert await _centros_gravados(db, criada["id"]) == {c["celular"].id}

    # Centro e plataforma saindo juntos: as contas dos dois saem.
    await client.patch(
        url,
        json={
            "segment_ids": [cel, ele],
            "conta_ids": _ids(c, "kia", "mega", "kia_e", "mega_e"),
        },
    )
    r = await client.patch(url, json={"segment_ids": [cel], "plataformas": ["amazon"]})
    assert [(x["plataforma"], x["nome"], x["segment_id"]) for x in r.json()["contas"]] == [
        ("amazon", "kia", cel)
    ]
    guardada = await db.get(PricingTarefa, uuid.UUID(criada["id"]))
    await db.refresh(guardada)
    assert guardada.conta_ids == [c["contas"]["kia"].id]


_MIGRATION_0573 = (
    Path(__file__).resolve().parent.parent
    / "alembic"
    / "versions"
    / "0573_pricing_tarefa_centros.py"
)


async def _rodar_0573(db: AsyncSession, passo: str) -> None:
    """Roda o upgrade ou o downgrade da 0573 de verdade, nas tabelas do schema dos testes."""
    spec = importlib.util.spec_from_file_location("migration_0573_tarefas", _MIGRATION_0573)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.SCHEMA = Base.metadata.schema

    def _rodar(conn) -> None:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, passo)()

    await db.commit()
    conn = await db.connection()
    await conn.run_sync(_rodar)
    await db.commit()


@pytest.mark.asyncio
async def test_m501_desfazer_e_refazer_a_0573_volta_so_com_o_segment_id(
    client: AsyncClient, auth_as, centros, db: AsyncSession
):
    """Revisão da M-501 (05/12/2026): o DOWNGRADE da 0573 dizia que as contas dos outros
    centros voltavam ao subir a migration de novo. Não voltam: o upgrade só copia o
    segment_id. A tarefa de dois centros fica só com o primeiro A–Z; a conta do outro centro
    continua no conta_ids, fora da tela, até alguém marcar aquele centro de novo (aí ela volta
    sem precisar escolher de novo)."""
    c = centros
    auth_as(c["admin"])
    cel, ele = str(c["celular"].id), str(c["eletro"].id)
    criada = await _criar(client, c, segment_ids=[ele, cel], conta_ids=_ids(c, "kia", "eletro1"))
    assert criada["segment_ids"] == [cel, ele]
    assert [(x["nome"], x["segment_id"]) for x in criada["contas"]] == [
        ("eletro1", ele),
        ("kia", cel),
    ]

    tabela = f'"{Base.metadata.schema}".pricing_tarefa_centros'
    try:
        await _rodar_0573(db, "downgrade")
        await _rodar_0573(db, "upgrade")
    finally:
        # Se algo falhou no meio, a tabela volta para os outros testes.
        await db.rollback()
        if (await db.execute(text("SELECT to_regclass(:t)"), {"t": tabela})).scalar() is None:
            await _rodar_0573(db, "upgrade")

    assert await _centros_gravados(db, criada["id"]) == {c["celular"].id}
    (lida,) = (await client.get("/api/pricing/tarefas")).json()
    assert (lida["segment_ids"], lida["segment_id"]) == ([cel], cel)
    assert [x["nome"] for x in lida["contas"]] == ["kia"]
    guardada = await db.get(PricingTarefa, uuid.UUID(criada["id"]))
    await db.refresh(guardada)
    assert guardada.conta_ids == [c["contas"]["kia"].id, c["contas"]["eletro1"].id]

    # Marcar o Eletro de novo traz a eletro1 de volta (ela nunca saiu do conta_ids).
    r = await client.patch(f"/api/pricing/tarefas/{criada['id']}", json={"segment_ids": [cel, ele]})
    assert r.status_code == 200, r.text
    assert [(x["nome"], x["segment_id"]) for x in r.json()["contas"]] == [
        ("eletro1", ele),
        ("kia", cel),
    ]


@pytest.mark.asyncio
async def test_m501_a_tela_de_hoje_cria_lista_e_edita(
    client: AsyncClient, auth_as, centros, db: AsyncSession
):
    """(g) O que a tela de hoje (PrecosTarefas.vue) manda e lê: cria com o `segment_id`, lê por
    `?dept=` e `?segment_id=`, as opções de um departamento, e edita campo a campo sem mandar
    centro. A resposta segue com tudo o que ela lê (mais `segment_ids`)."""
    c = centros
    auth_as(c["admin"])
    corpo = {
        "segment_id": str(c["celular"].id),
        "plataformas": ["amazon"],
        "conta_ids": _ids(c, "kia", "vortan"),
        "tarefa": TAREFA,
        "vezes_por_dia": 1,
        "fim_de_semana": False,
        "cobranca_tipo": "equipe",
        "dia_da_semana": None,
    }
    r = await client.post("/api/pricing/tarefas", json=corpo)
    assert r.status_code == 201, r.text
    criada = r.json()
    antes = {
        "id",
        "segment_id",
        "plataformas",
        "contas",
        "tarefa",
        "vezes_por_dia",
        "fim_de_semana",
        "dia_da_semana",
        "cobranca_tipo",
        "cobranca_usuario",
        "ativo",
        "criado_em",
        "criado_por_nome",
        "ultimo_disparo_em",
    }
    assert antes <= set(criada)
    assert criada["segment_id"] == str(c["celular"].id)
    assert {"id", "nome", "plataforma", "equipe"} <= set(criada["contas"][0])

    for params in ({"dept": "celular"}, {"segment_id": str(c["celular"].id)}):
        r = await client.get("/api/pricing/tarefas", params=params)
        assert [t["id"] for t in r.json()] == [criada["id"]]
        r = await client.get("/api/pricing/tarefas/opcoes", params=params)
        assert r.status_code == 200 and len(r.json()["contas"]) == 7
    assert (await client.get("/api/pricing/tarefas", params={"dept": "eletro"})).json() == []

    url = f"/api/pricing/tarefas/{criada['id']}"
    for corpo in (
        {"plataformas": ["amazon", "shopee"]},
        {"conta_ids": _ids(c, "kia", "mega")},
        {"vezes_por_dia": 1, "dia_da_semana": 0},
        {"fim_de_semana": True},
        {"cobranca_tipo": "usuario", "cobranca_usuario_id": str(c["israel"].id)},
        {"tarefa": "Conferir os preços"},
    ):
        r = await client.patch(url, json=corpo)
        assert r.status_code == 200, (corpo, r.text)
        assert r.json()["segment_id"] == str(c["celular"].id)
        assert r.json()["segment_ids"] == [str(c["celular"].id)]
    assert [x["nome"] for x in r.json()["contas"]] == ["kia", "mega"]
    assert await _centros_gravados(db, criada["id"]) == {c["celular"].id}


@pytest.mark.asyncio
async def test_m501_linha_do_resumo_grava_o_centro_da_conta(db: AsyncSession, centros):
    """(f) A linha nova do Resumo vai para o centro da CONTA, não o da tarefa (o segment_id
    da tarefa é o Celular; a kia do Eletro vai para o Eletro)."""
    c = centros
    tarefa = PricingTarefa(
        segment_id=c["celular"].id,
        plataformas=["amazon"],
        conta_ids=[c["contas"]["kia"].id, c["contas"]["kia_e"].id],
        tarefa=TAREFA,
        vezes_por_dia=1,
        cobranca_tipo="equipe",
    )
    db.add(tarefa)
    await db.flush()
    db.add_all(
        PricingTarefaCentro(tarefa_id=tarefa.id, segment_id=s.id)
        for s in (c["celular"], c["eletro"])
    )
    await db.commit()
    assert await svc.centros_da_tarefa(db, tarefa) == [c["celular"].id, c["eletro"].id]
    todas = await svc.contas_dos_centros(db, [c["celular"].id, c["eletro"].id])
    contas = svc.contas_da_tarefa(tarefa, todas)
    assert [(x.nome, x.segment_id, x.centro) for x in contas] == [
        ("kia", c["celular"].id, "Celular"),
        ("kia", c["eletro"].id, "Eletro"),
    ]
    quando = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
    linhas = [
        svc.linha_do_resumo(
            lote_id=uuid.uuid4(),
            tarefa=tarefa,
            conta=x,
            executada_em=quando,
            resumo="Cobrança enviada",
            erro=False,
        )
        for x in contas
    ]
    assert [x.segment_id for x in linhas] == [c["celular"].id, c["eletro"].id]
    # Conta montada à mão (sem centro): fica o da tarefa.
    solta = svc.ContaDaTarefa(id=uuid.uuid4(), nome="solta", plataforma="amazon")
    sem = svc.linha_do_resumo(
        lote_id=uuid.uuid4(),
        tarefa=tarefa,
        conta=solta,
        executada_em=quando,
        resumo=None,
        erro=True,
    )
    assert sem.segment_id == c["celular"].id


def test_m977_a_cobranca_vai_pelas_equipes_do_bloco_contas():
    """M-977 (16/12/2026): a Equipe única saiu; a Cobrança "Equipe das contas" vai pelas Equipes do
    bloco Contas (`sales_teams`). Quem tem as três recebe a parte das três (cairo sa e thatcher na
    produção); sem equipe, ou só com código solto, não recebe; o código repetido não manda duas."""

    def gente(nome: str, codigos: list[int] | None) -> User:
        return User(open_id=f"email:{nome}@davinci-test.com", name=nome, sales_teams=codigos)

    tres = gente("cairo sa", [101, 102, 103])
    israel = gente("israel", [102])
    solto = gente("solto", [201, 10001])
    sem = gente("sem equipe", None)
    repetido = gente("repetido", [103, 103])
    por_equipe = svc.usuarios_por_equipe([tres, israel, solto, sem, repetido])
    assert {n: [u.name for u in lista] for n, lista in por_equipe.items()} == {
        1: ["cairo sa"],
        2: ["cairo sa", "israel"],
        3: ["cairo sa", "repetido"],
    }
    assert list(por_equipe) == [1, 2, 3]
