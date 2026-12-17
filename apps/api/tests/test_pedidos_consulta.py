"""09/12/2026 (Marco) — Operação › Pedidos para quem não é administrador (`erp_pedidos`, os grupos
de Cadastros › Usuários grupos): a lista lida pelo DaVinci dentro da cerca da pessoa (as tags de
estoque e as lojas da equipe dela, a mesma do Controle de Estoque › Pedidos) e sem os campos das
colunas que os grupos dela fecham (`routers/pedidos_consulta.py`).

O ERP é o de verdade (erp_local.api.create_app numa base SQLite temporária), ligado por
httpx.ASGITransport no lugar da rede interna, atrás do portão como na produção
(ERP_TRUST_PROXY=1). Os pedidos são os do exemplo de erp_local_tests/test_store_sales_lista.py:
311299 (vortan, equipe 2, kit .pi), 310854 (marquezini, equipe 1, malas), V2 (kfa, sem equipe,
mala) e V3 (kfa, um código sem tag). Nada sai daqui.
"""

from __future__ import annotations

import importlib.util
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pytest
from sqlalchemy import delete

from app.config import get_settings
from app.erp_local import bling_old_orders, store_sales_filtros
from app.erp_local.api import create_app
from app.models import (
    BlingOrder,
    CentroCusto,
    Chamado,
    Devolution,
    EstoquePedidoVideo,
    Logistica,
    NfEtiquetaArquivo,
    PricingProduct,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegraCondicao,
    Segment,
    StoreInfo,
    UserRole,
)
from app.models.produto_cadastro import CHAVE_CONDICAO
from app.models.reembolso import Reembolso
from app.routers import pedido_logistica
from app.services import erp_acesso, logistica_rules, reembolsos
from app.services import pedidos_consulta as svc

ROTA = "/api/pedidos-consulta/lista"
PI, MALAS, V2, V3 = "261130KQCTTCRB", "2000016301250687", "V2", "V3"
VER = {"erp_pedidos": {"view": True, "edit": False, "delete": False}}
# 17/12/2026: e o Reembolso "ver" (a coluna Reembolso da lista, pedido_reembolsos._da_equipe).
VER_REEMBOLSO = {**VER, "reembolso": {"view": True, "edit": False, "delete": False}}

_spec = importlib.util.spec_from_file_location(
    "exemplo_da_lista_do_erp",
    Path(__file__).resolve().parents[1] / "erp_local_tests" / "test_store_sales_lista.py",
)
exemplo = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(exemplo)


@pytest.fixture
def erp(tmp_path, monkeypatch):
    """O ERP de verdade com os quatro pedidos do exemplo, atrás do portão."""
    monkeypatch.setenv("ERP_ALLOWED_HOSTS", urlsplit(get_settings().erp_interno_url).hostname or "")
    monkeypatch.setenv("ERP_TRUST_PROXY", "1")
    app = create_app(tmp_path / "erp.sqlite3")
    base = app.state.erp
    base.command("seed", "demo.seed", {})
    e = exemplo
    e.catalog(base)
    e.account(base, "shopee", e.VORTAN, "vortan")
    e.account(base, "ml", e.MARQUEZINI, "marquezini")
    e.account(base, "shopee", e.SEM_EQUIPE, "kfa")
    e.reference(base, "teams", [{"id": e.VORTAN, "team": "2"}, {"id": e.MARQUEZINI, "team": "1"}])
    e.reference(base, "situations", [{"id": "6", "name": "Em aberto", "active": True}])
    e.sale(base, "shopee", e.VORTAN, PI, "READY_TO_SHIP", [("dg090.pi+a001.pi", 1)])
    e.mirror(base, PI, "311299", "6", [("dg090.pi+a001.pi", "1")])
    e.buyer(base, "shopee", e.VORTAN, PI, "Comprador Inventado", "01310100")
    e.sale(
        base, "ml", e.MARQUEZINI, MALAS, "paid", [("b115.16.20.24", 1), ("b112.16.20.24", 1)],
        created="2026-11-27T13:00:00+00:00",
    )
    e.mirror(base, MALAS, "310854", "9")
    e.sale(
        base, "shopee", e.SEM_EQUIPE, V2, "PROCESSED", [("b007.20", 2)],
        created="2026-11-30T01:30:00+00:00",
    )
    e.sale(
        base, "shopee", e.SEM_EQUIPE, V3, "CANCELLED", [("café-especial", 1)],
        created="2026-11-20T10:00:00+00:00",
    )
    store_sales_filtros.forget()
    monkeypatch.setattr(svc, "_TRANSPORTE_ERP", httpx.ASGITransport(app=app))
    yield base
    store_sales_filtros.forget()


@pytest.fixture
def pessoa_de(db, make_user):
    """Uma pessoa com as tags de estoque e as equipes de vendas pedidas."""
    async def _f(*, stock_tags=None, sales_teams=None, **kwargs):
        u = await make_user(**kwargs)
        u.stock_tags, u.sales_teams = stock_tags or [], sales_teams or []
        await db.commit()
        return u

    return _f


def numeros(r) -> list[str]:
    assert r.status_code == 200, r.text
    return [s["number"] for s in r.json()["items"]]


async def test_cada_pessoa_le_so_os_pedidos_da_sua_cerca(client, erp, pessoa_de, auth_as):
    # Estoque .pi: só o pedido com um código .pi; o total e a busca pelo número seguem a cerca.
    pi = await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["pi"])
    auth_as(pi)
    r = await client.post(ROTA, json={})
    assert numeros(r) == [PI] and r.json()["total"] == 1
    for busca in ("310854", MALAS, "V2"):
        r = await client.post(ROTA, json={"q": busca})
        assert numeros(r) == [] and r.json()["total"] == 0 and r.json()["fora_do_filtro"] == 0
    # O pedido dela em outra situação é achado pelo número inteiro, como para todo mundo.
    r = await client.post(ROTA, json={"situacoes": ["sem"], "q": "311299"})
    assert numeros(r) == [PI] and r.json()["fora_do_filtro"] == 1
    # A cerca que o navegador mandar não vale: é sempre a da pessoa.
    for falsa in ({"tags": ["mala"]}, {"tags": None, "equipes": None}, None, {}):
        assert numeros(await client.post(ROTA, json={"cerca": falsa})) == [PI]
    # Os filtros da tela seguem valendo dentro da cerca.
    assert numeros(await client.post(ROTA, json={"situacoes": [9]})) == []

    # Mala: os dois pedidos de mala, de qualquer loja (sem equipe de vendas).
    mala = await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["mala", "eletro"])
    auth_as(mala)
    assert numeros(await client.post(ROTA, json={})) == [V2, MALAS]

    # Mala da equipe 1 (Londres, 101): só o da loja da equipe; os menus, só com as contas dela.
    londres = await pessoa_de(
        role=UserRole.USER, permissions=VER, stock_tags=["mala"], sales_teams=[101]
    )
    auth_as(londres)
    r = await client.post(ROTA, json={})
    assert numeros(r) == [MALAS]
    opcoes = r.json()["opcoes"]
    assert [c["nome"] for c in opcoes["contas"]] == ["marquezini"] and opcoes["equipes"] == ["1"]
    assert numeros(await client.post(ROTA, json={"q": "V2"})) == []

    # Gerente de etiquetas (todas as tags no Pedidos, como no Controle de Estoque): tudo.
    gerente = await pessoa_de(
        role=UserRole.USER, permissions={**VER, "controle_estoque_pedidos_todas_tags": True}
    )
    auth_as(gerente)
    assert numeros(await client.post(ROTA, json={})) == [V2, PI, MALAS, V3]


async def test_quem_entra_e_o_que_o_me_diz(client, erp, pessoa_de, auth_as, monkeypatch):
    async def entra(u):
        auth_as(u)
        me = (await client.get("/api/auth/me")).json()
        porta = (await client.get("/api/erp-gate/authorize-tela")).status_code
        dados = (await client.get("/api/erp-gate/authorize")).status_code
        return me["erp_pedidos"], porta, dados, (await client.post(ROTA, json={})).status_code

    pessoa = await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["pi"])
    # A tela abre (o portão da página); os dados do ERP continuam fechados no Caddy.
    assert await entra(pessoa) == (True, 204, 403, 200)
    assert erp_acesso.nivel(pessoa) == "movimentacao"
    # Sem a permissão, sem tag de estoque ou inativa: nada.
    sem_permissao = await pessoa_de(role=UserRole.USER, permissions={}, stock_tags=["pi"])
    assert await entra(sem_permissao) == (False, 403, 403, 403)
    sem_tag = await pessoa_de(role=UserRole.USER, permissions=VER)
    assert await entra(sem_tag) == (False, 403, 403, 403)
    # 10/12/2026 (Eduardo, migração Controle de Estoque → Pedidos): quem tem Controle de Estoque
    # "ver" e tag de estoque entra no Pedidos de consulta, dentro da cerca das tags.
    so_ver_estoque = await pessoa_de(
        role=UserRole.USER, stock_tags=["pi"],
        permissions={"controle_estoque": {"view": True, "edit": True, "delete": True}},
    )
    assert (await entra(so_ver_estoque))[0::3] == (True, 200)
    # Administrador fora da lista do ERP: nada; o liberado lê tudo, sem cerca (para conferir).
    fora = await pessoa_de(role=UserRole.ADMIN, email="fora@davinci-test.com")
    assert (await entra(fora))[0::3] == (False, 403)
    harry = await pessoa_de(role=UserRole.ADMIN, email="harry@davinci-test.com")
    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({harry.email}))
    auth_as(harry)
    assert (await client.get("/api/auth/me")).json()["erp_pedidos"] is False
    assert numeros(await client.post(ROTA, json={})) == [V2, PI, MALAS, V3]
    assert await svc.cerca(None, harry) is None


async def test_as_colunas_que_o_grupo_fecha_saem_da_resposta(client, erp, db, pessoa_de, auth_as):
    pessoa = await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["pi"])
    auth_as(pessoa)
    (item,) = (await client.post(ROTA, json={})).json()["items"]
    assert item["itens"] and all("estoque" not in produto for produto in item["itens"])
    assert item["buyer"] == "Comprador Inventado" and item["cep"] == "01310-100"
    assert item["total"] not in (None, "")
    pessoa.colunas_grupo = {"pedidos": {"ocultas": ["cliente", "cep", "data"], "sem_layout": True}}
    await db.commit()
    (item,) = (await client.post(ROTA, json={})).json()["items"]
    assert item["buyer"] is None and item["cep"] is None
    assert item["total"] not in (None, "") and item["data"], "o que só some da tela continua vindo"
    assert (await client.get("/api/auth/me")).json()["colunas"] == {
        "pedidos": {"ocultas": ["data", "cliente", "cep"], "sem_layout": True}
    }
    pessoa.colunas_grupo = {"pedidos": {"ocultas": ["total"], "sem_layout": False}}
    await db.commit()
    (item,) = (await client.post(ROTA, json={})).json()["items"]
    assert item["total"] is None and item["buyer"] == "Comprador Inventado"

    misto = "PEDIDO-MISTO-PI"
    exemplo.sale(
        erp, "shopee", exemplo.VORTAN, misto, "READY_TO_SHIP",
        [("a001.pi", 1), ("b007.20", 1)],
    )
    store_sales_filtros.forget()
    r = await client.post(ROTA, json={"q": misto})
    assert numeros(r) == [misto]
    itens = r.json()["items"][0]["itens"]
    assert len(itens) == 2 and all("estoque" not in produto for produto in itens)


async def test_m908_o_filtro_total_sai_do_corpo_de_quem_tem_o_total_fechado(
    client, erp, db, pessoa_de, auth_as, para_o_erp
):
    """Por "maior que" daria para descobrir, pedido a pedido, o valor que o grupo não deixa ver."""
    corpo = {"total": {"op": "maior", "valor": "9999.00"}, "previsao": {"grupos": ["sem"]}}
    pessoa = await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["pi"])
    auth_as(pessoa)
    assert numeros(await client.post(ROTA, json=corpo)) == []  # o pedido dela é de 3.095,00
    assert para_o_erp[-1]["total"] == corpo["total"]
    pessoa.colunas_grupo = {"pedidos": {"ocultas": ["total"], "sem_layout": False}}
    await db.commit()
    for valor in ("9999.00", "1.00", "1.000,00"):  # nem a recusa do valor torto conta nada
        r = await client.post(ROTA, json={**corpo, "total": {"op": "maior", "valor": valor}})
        assert numeros(r) == [PI] and r.json()["items"][0]["total"] is None
        assert "total" not in para_o_erp[-1]
        assert para_o_erp[-1]["previsao"] == corpo["previsao"]
        # As contagens são só dos pedidos da cerca dela.
        assert r.json()["contagens"]["previsao"]["sem"] == 1
        assert sum(r.json()["contagens"]["previsao"].values()) == 1
    # Outra coluna fechada não tira o filtro.
    pessoa.colunas_grupo = {"pedidos": {"ocultas": ["cliente"], "sem_layout": False}}
    await db.commit()
    assert numeros(await client.post(ROTA, json=corpo)) == []


async def test_17_12_previsao_filtra_na_cerca_e_fechada_nao_filtra_nao_conta_nem_vem(
    client, erp, db, pessoa_de, auth_as, para_o_erp
):
    """17/12/2026 (Eduardo: "se marcar que e para ver e para ver", "não pode ter uma trava"): quem
    consulta filtra a Previsão de entrega como o administrador, dentro da cerca dela. Com a coluna
    fechada no grupo, o filtro e a contagem dela não seguem e o dado não vem: pelo filtro daria para
    descobrir, pedido a pedido, o que o grupo não deixa ver."""
    previsto = "PEDIDO-PREVISTO-PI"
    exemplo.sale(
        erp,
        "shopee",
        exemplo.VORTAN,
        previsto,
        "READY_TO_SHIP",
        [("a001.pi", 1)],
        deliver_by="2099-01-10T18:00:00+00:00",
    )
    # Fora da cerca .pi (mala): nunca entra na lista nem na contagem dela.
    exemplo.sale(
        erp,
        "shopee",
        exemplo.VORTAN,
        "PEDIDO-PREVISTO-MALA",
        "READY_TO_SHIP",
        [("b007.20", 1)],
        deliver_by="2099-01-10T18:00:00+00:00",
    )
    store_sales_filtros.forget()
    pessoa = await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["pi"])
    auth_as(pessoa)
    depois, sem = {"previsao": {"grupos": ["depois"]}}, {"previsao": {"grupos": ["sem"]}}
    r = await client.post(ROTA, json={})
    assert sorted(numeros(r)) == sorted([PI, previsto])
    assert r.json()["contagens"]["previsao"] == {
        "vencida": 0,
        "hoje": 0,
        "amanha": 0,
        "depois": 1,
        "sem": 1,
    }
    assert {s["number"]: s["previsao_entrega"] for s in r.json()["items"]} == {
        PI: "",
        previsto: "10/01/2099",
    }
    assert numeros(await client.post(ROTA, json=depois)) == [previsto]
    assert para_o_erp[-1]["previsao"] == depois["previsao"]
    assert numeros(await client.post(ROTA, json=sem)) == [PI]
    # Fechada no grupo: o corpo vai ao ERP sem o filtro; a lista é a mesma com qualquer escolha.
    pessoa.colunas_grupo = {"pedidos": {"ocultas": ["previsao_entrega"], "sem_layout": False}}
    await db.commit()
    for corpo in (
        depois,
        sem,
        {"previsao": {"grupos": []}},
        {"previsao": {"grupos": None, "de": "2099-01-10", "ate": "2099-01-10"}},
        {"previsao": "torto"},  # nem a recusa do filtro torto conta nada
    ):
        r = await client.post(ROTA, json=corpo)
        assert sorted(numeros(r)) == sorted([PI, previsto]), corpo
        assert "previsao" not in para_o_erp[-1]
        assert "previsao" not in r.json()["contagens"]
        assert [s["previsao_entrega"] for s in r.json()["items"]] == [None, None]
    # O Total aberto continua filtrando ao lado da Previsão fechada.
    r = await client.post(ROTA, json={**depois, "total": {"op": "maior", "valor": "9999.00"}})
    assert numeros(r) == [] and para_o_erp[-1]["total"] == {"op": "maior", "valor": "9999.00"}
    # O operador de estoque travado (sem Layout): a Previsão é coluna de trabalho (aberta, filtra e
    # conta); o Total a trava fecha (não filtra).
    estoque = await pessoa_de(
        role=UserRole.USER,
        stock_tags=["pi"],
        permissions={"controle_estoque": {"view": True, "edit": True, "delete": True}},
    )
    auth_as(estoque)
    r = await client.post(ROTA, json={**depois, "total": {"op": "maior", "valor": "9999.00"}})
    assert r.status_code == 200, r.text
    assert para_o_erp[-1]["previsao"] == depois["previsao"] and "total" not in para_o_erp[-1]
    assert "previsao" in r.json()["contagens"]


async def test_m909_o_sim_nao_e_o_status_seguem_para_o_erp_e_so_contam_na_cerca(
    client, db, erp, pessoa_de, auth_as, para_o_erp
):
    """Os números de fora da cerca não trazem nem contam nada. 17/12/2026: no Sim / Não a tela
    manda só a escolha; os números são os do servidor (os da tela são jogados fora). E os casos do
    Status na plataforma não são os do navegador, são os do servidor (aqui, nenhum caso na
    Logística: test_17_12_o_status_na_plataforma_…)."""
    pedido_logistica.esquecer_urgentes()
    db.add(Reembolso(valor=Decimal("-10.00"), origem="tela", pedido_interno="311299"))
    await db.commit()
    corpo = {
        "sim_nao": {"reembolso": {"numeros": ["310854", V2], "quer": "sim"}},
        "status_plataforma": {"casos": {"Pago": ["311299"], "Enviado": ["310854"]}, "fora": []},
    }
    auth_as(await pessoa_de(role=UserRole.USER, permissions=VER_REEMBOLSO, stock_tags=["pi"]))
    r = await client.post(ROTA, json=corpo)
    assert numeros(r) == [PI]
    assert para_o_erp[-1]["status_plataforma"] == {"casos": {}, "fora": []}
    assert para_o_erp[-1]["sim_nao"] == {"reembolso": {"numeros": ["311299"], "quer": "sim"}}
    assert r.json()["contagens"]["sim_nao"] == {"reembolso": {"sim": 1, "nao": 0}}
    assert "Pago" not in r.json()["contagens"]["status"]
    assert sum(r.json()["contagens"]["status"].values()) == 1
    r = await client.post(ROTA, json={"sim_nao": {"outra": {"numeros": [], "quer": "sim"}}})
    assert r.status_code == 422
    assert r.json()["detail"]["message"] == "Filtro inválido: sim_nao."


TIKTOK = {
    "return_type": "REFUND",
    "order_status": "DELIVERED",
    "return_status": "RETURN_OR_REFUND_REQUEST_PENDING",
}


async def test_17_12_o_status_na_plataforma_usa_os_casos_do_servidor_e_so_conta_na_cerca(
    client, erp, db, pessoa_de, auth_as, para_o_erp
):
    """17/12/2026 (Eduardo: "isso tem que se basear na configuração de grupo", "se marcar que e
    para ver e para ver", "não pode ter uma trava"): o Filtrar do Status na plataforma de quem
    consulta. A tela manda só os textos desmarcados (`fora`); os casos são os do servidor (os do
    navegador vão fora) e o ERP só conta e filtra na cerca da pessoa: o texto do pedido de fora da
    cerca não aparece. Com a coluna fechada no grupo: nem filtro nem contagem."""
    pedido_logistica.esquecer_urgentes()
    amazon = {"order_status": "Shipped"}
    db.add_all(
        [
            # O espelho dos dois no DaVinci: a cerca da célula Status (numeros_na_cerca) os lê.
            BlingOrder(bling_id=51, numero="311299", item_codigo="dg090.pi", item_index=0),
            BlingOrder(bling_id=52, numero="310854", item_codigo="b112.16.20.24", item_index=0),
            Logistica(
                pedido_bling="311299",
                pedido_marketplace=PI,
                plataforma="TikTok",
                meli_status=TIKTOK,
            ),
            Logistica(
                pedido_bling="310854",
                pedido_marketplace=MALAS,
                plataforma="Amazon",
                meli_status=amazon,
            ),
        ]
    )
    await db.commit()
    do_pi = logistica_rules.assinatura_para("TikTok", TIKTOK)
    da_mala = logistica_rules.assinatura_para("Amazon", amazon)
    assert do_pi and da_mala and do_pi != da_mala
    pessoa = await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["pi"])
    auth_as(pessoa)
    inventado = {"casos": {"Inventado": ["311299", "310854"]}, "fora": []}
    r = await client.post(ROTA, json={"status_plataforma": inventado})
    assert numeros(r) == [PI]
    # 17/12/2026 (revisão): e só os casos que a célula Status dela mostra (o da mala é de fora da
    # cerca dela): test_revisao_o_status_de_quem_consulta_segue_a_cerca_da_celula.
    assert para_o_erp[-1]["status_plataforma"] == {"casos": {do_pi: ["311299"]}, "fora": []}
    assert r.json()["contagens"]["status"] == {do_pi: 1}, "o da mala é de fora da cerca"
    # Desmarcar o texto do pedido dela tira o pedido; o texto que ela não tem não tira nada.
    r = await client.post(ROTA, json={"status_plataforma": {"casos": {}, "fora": [do_pi]}})
    assert numeros(r) == [] and r.json()["contagens"]["status"] == {do_pi: 1}
    r = await client.post(ROTA, json={"status_plataforma": {"casos": {}, "fora": [da_mala]}})
    assert numeros(r) == [PI]
    # Fora do formato, o ERP recusa como antes.
    r = await client.post(ROTA, json={"status_plataforma": "torto"})
    assert r.status_code == 422, r.text
    # Fechada no grupo: o corpo vai ao ERP sem o filtro e a resposta vem sem a contagem.
    pessoa.colunas_grupo = {"pedidos": {"ocultas": ["status"], "sem_layout": False}}
    await db.commit()
    for corpo in ({"casos": {}, "fora": [do_pi]}, inventado, "torto"):
        r = await client.post(ROTA, json={"status_plataforma": corpo})
        assert numeros(r) == [PI], corpo
        assert "status_plataforma" not in para_o_erp[-1]
        assert "status" not in r.json()["contagens"]
    pedido_logistica.esquecer_urgentes()


# ── 17/12/2026: o Filtrar do Sim / Não e do Chamado para quem só consulta ─────────────────────────
# Eduardo: "isso tem que se basear na configuração de grupo / porque eu marquei todos e mesmo assim
# nao apareceu", "se marcar que e para ver e para ver", "não pode ter uma trava". A tela manda só a
# escolha; o servidor lê os números da lista inteira (as fontes das células) e o ERP cerca antes de
# filtrar e de contar. No exemplo, a pessoa .pi vê só o PI (311299); o MALAS (310854) é de fora.
LINK = "https://mega.nz/file/exemplo#chave-de-teste"


@pytest.fixture
async def sem_videos(db):
    """O conftest não esvazia `estoque_pedido_video`, e o Filtrar lê a tabela inteira."""
    await db.execute(delete(EstoquePedidoVideo))
    await db.commit()


def _com_o_dado(coluna: str, numero: str):
    """Uma linha que dá ao pedido o dado da coluna, como a célula a lê (pedido_expedicao)."""
    if coluna == "video_envio":
        return EstoquePedidoVideo(pedido_bling=numero, link=LINK)
    if coluna == "video_devolucao":
        return Devolution(pedido_bling=numero, conta="Shopee Inova", link_abertura=LINK)
    return Devolution(pedido_bling=numero, conta="Shopee Inova", peca_situacao_id=84677)


async def test_as_constantes_do_sim_nao_sao_as_do_erp():
    assert svc.SIM_NAO == store_sales_filtros.SIM_NAO
    assert svc.QUER == store_sales_filtros.QUER


@pytest.mark.parametrize("coluna", ["video_envio", "video_devolucao", "devolucao"])
async def test_o_sim_nao_da_expedicao_le_os_numeros_no_servidor_e_conta_so_na_cerca(
    coluna, client, db, erp, pessoa_de, auth_as, para_o_erp, sem_videos
):
    db.add_all([_com_o_dado(coluna, "311299"), _com_o_dado(coluna, "310854")])
    await db.commit()
    pessoa = await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["pi"])
    auth_as(pessoa)
    # Os números que vierem do navegador não valem: os do servidor, sem cerca (o ERP cerca).
    r = await client.post(ROTA, json={"sim_nao": {coluna: {"quer": "sim", "numeros": ["999"]}}})
    assert numeros(r) == [PI]
    assert para_o_erp[-1]["sim_nao"] == {coluna: {"numeros": ["310854", "311299"], "quer": "sim"}}
    assert r.json()["contagens"]["sim_nao"] == {coluna: {"sim": 1, "nao": 0}}
    assert "310854" not in r.text and MALAS not in r.text
    # A caixa aberta só conta; "Não" e "nenhum" filtram dentro da cerca.
    r = await client.post(ROTA, json={"sim_nao": {coluna: {"quer": None}}})
    assert numeros(r) == [PI] and r.json()["contagens"]["sim_nao"] == {coluna: {"sim": 1, "nao": 0}}
    for quer in ("nao", "nenhum"):
        assert numeros(await client.post(ROTA, json={"sim_nao": {coluna: {"quer": quer}}})) == []
    for torto in ({coluna: {"quer": "talvez"}}, {coluna: "sim"}, {"outra": {"quer": "sim"}}, []):
        r = await client.post(ROTA, json={"sim_nao": torto})
        assert r.status_code == 422 and r.json()["detail"]["message"] == "Filtro inválido: sim_nao."
    # A coluna que o grupo fecha não filtra nem conta (o "Sim (n)" diria o que ela esconde).
    pessoa.colunas_grupo = {"pedidos": {"ocultas": [coluna], "sem_layout": False}}
    await db.commit()
    r = await client.post(ROTA, json={"sim_nao": {coluna: {"quer": "nao"}}})
    assert numeros(r) == [PI] and "sim_nao" not in para_o_erp[-1]
    assert "sim_nao" not in r.json()["contagens"]
    # Fechar OUTRA coluna não tira esta.
    pessoa.colunas_grupo = {"pedidos": {"ocultas": ["cliente"], "sem_layout": False}}
    await db.commit()
    assert numeros(await client.post(ROTA, json={"sim_nao": {coluna: {"quer": "nao"}}})) == []
    # O operador de estoque travado (o Layout dele não está liberado) não tem a coluna: nada vai.
    travado = await pessoa_de(
        role=UserRole.USER,
        permissions={"controle_estoque": {"view": True, "edit": True, "delete": True}},
        stock_tags=["pi"],
    )
    auth_as(travado)
    r = await client.post(ROTA, json={"sim_nao": {coluna: {"quer": "nao"}}})
    assert numeros(r) == [PI] and "sim_nao" not in para_o_erp[-1]


async def test_o_sim_nao_do_reembolso_segue_a_regua_da_celula_e_nao_sincroniza_na_lista(
    client, db, erp, pessoa_de, auth_as, para_o_erp, monkeypatch
):
    """O Reembolso: todo pedido com alguma linha (também com a soma zero), pelo número do
    sistema e pelo do marketplace, na cerca da equipe; só para quem tem a coluna (Reembolso "ver"
    nos grupos). A lista não chama o `em_dia` (que desfaz a transação quando a trava está
    ocupada); a célula da página continua chamando."""
    db.add_all(
        [
            Reembolso(valor=Decimal("0.00"), origem="tela", pedido_interno="311299"),
            Reembolso(valor=Decimal("-5.00"), origem="tela", pedido=MALAS),
        ]
    )
    await db.commit()
    chamadas: list[str] = []

    async def em_dia(_session, **_kw):
        chamadas.append("em_dia")

    monkeypatch.setattr(reembolsos, "em_dia", em_dia)
    pessoa = await pessoa_de(role=UserRole.USER, permissions=VER_REEMBOLSO, stock_tags=["pi"])
    auth_as(pessoa)
    corpo = {"sim_nao": {"reembolso": {"quer": "sim"}}}
    r = await client.post(ROTA, json=corpo)
    assert numeros(r) == [PI]
    assert para_o_erp[-1]["sim_nao"] == {"reembolso": {"numeros": [MALAS, "311299"], "quer": "sim"}}
    assert r.json()["contagens"]["sim_nao"] == {"reembolso": {"sim": 1, "nao": 0}}
    assert MALAS not in r.text and chamadas == []
    r = await client.post("/api/pedidos-venda/reembolso", json={"numeros": ["311299"]})
    assert r.status_code == 200 and chamadas == ["em_dia"], "a célula segue sincronizando"
    # Sem o Reembolso "ver" (a coluna não existe para ela) ou com a coluna fechada: nada vai.
    sem = await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["pi"])
    auth_as(sem)
    r = await client.post(ROTA, json={"sim_nao": {"reembolso": {"quer": "nao"}}})
    assert numeros(r) == [PI] and "sim_nao" not in para_o_erp[-1]
    auth_as(pessoa)
    pessoa.colunas_grupo = {"pedidos": {"ocultas": ["reembolso"], "sem_layout": False}}
    await db.commit()
    r = await client.post(ROTA, json={"sim_nao": {"reembolso": {"quer": "nao"}}})
    assert numeros(r) == [PI] and "sim_nao" not in para_o_erp[-1]
    # Junto com outra coluna aberta: só a fechada sai.
    r = await client.post(
        ROTA, json={"sim_nao": {"reembolso": {"quer": "nao"}, "devolucao": {"quer": None}}}
    )
    assert list(para_o_erp[-1]["sim_nao"]) == ["devolucao"]
    assert r.json()["contagens"]["sim_nao"] == {"devolucao": {"sim": 0, "nao": 1}}
    assert chamadas == ["em_dia"]


async def test_o_chamado_vai_ao_erp_com_os_numeros_do_servidor_e_so_com_a_coluna_aberta(
    client, db, erp, pessoa_de, auth_as, para_o_erp
):
    """O Chamado (a régua da tela inteira, pvChamadoFiltro): sem "Sem chamado", só os pedidos do
    estado marcado; com ele, todos menos os do estado desmarcado. Sem o Controle de Estoque "ver"
    também (17/12/2026: "não pode ter uma trava"); a coluna fechada pelo grupo tira o filtro."""
    dia = datetime(2026, 12, 9, tzinfo=UTC)
    db.add_all(
        [
            # O espelho no DaVinci: a cerca da célula Chamado (chamados_dos_pedidos) o lê.
            BlingOrder(
                bling_id=51, numero="311299", numeroloja=PI, item_codigo="dg090.pi", item_index=0
            ),
            BlingOrder(
                bling_id=52, numero="310854", numeroloja=MALAS, item_codigo="b112.16.20.24",
                item_index=0,
            ),
            Chamado(
                pedido_bling="311299",
                pedido_marketplace=PI,
                plataforma="shopee",
                conta="vortan",
                origem="devolucao",
                canal="manual",
                data=dia.date(),
            ),
            Chamado(
                pedido_bling="310854",
                plataforma="ml",
                conta="marquezini",
                origem="devolucao",
                canal="manual",
                data=dia.date(),
                resolvido=True,
                resolvido_at=dia,
            ),
        ]
    )
    await db.commit()
    pessoa = await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["pi"])
    auth_as(pessoa)

    async def lista(marcados):
        r = await client.post(ROTA, json={"chamado": {"marcados": marcados}})
        return numeros(r), para_o_erp[-1].get("chamado"), r.text

    itens, filtro, texto = await lista(["aberto"])
    assert itens == [PI] and filtro == {"incluir": [PI, "311299"], "excluir": None}
    # 17/12/2026 (revisão): o chamado do pedido de fora da cerca nem vai ao ERP (a célula não o
    # mostra a ela): test_revisao_o_chamado_de_quem_consulta_e_o_da_celula.
    itens, filtro, texto = await lista(["resolvido"])
    assert itens == [] and filtro == {"incluir": [], "excluir": None}
    assert "310854" not in texto, "o número de fora da cerca não sai do servidor"
    itens, filtro, _ = await lista(["resolvido", "sem"])
    assert itens == [] and filtro == {"incluir": None, "excluir": [PI, "311299"]}
    itens, filtro, _ = await lista(["aberto", "sem"])
    assert itens == [PI] and filtro == {"incluir": None, "excluir": []}
    itens, filtro, _ = await lista([])
    assert itens == [] and filtro == {"incluir": [], "excluir": None}
    itens, filtro, _ = await lista(["aberto", "resolvido", "sem"])
    assert itens == [PI] and filtro is None, "as três marcadas: sem filtro"
    for torto in (
        {"incluir": ["311299"]},
        {"marcados": ["aberto"], "excluir": []},
        {"marcados": ["talvez"]},
        {"marcados": "aberto"},
        ["aberto"],
    ):
        r = await client.post(ROTA, json={"chamado": torto})
        assert r.status_code == 422 and r.json()["detail"]["message"] == "Filtro inválido: chamado."
    # A coluna fechada pelo grupo (e a trava do operador de estoque): o filtro não vai.
    pessoa.colunas_grupo = {"pedidos": {"ocultas": ["chamado"], "sem_layout": False}}
    await db.commit()
    itens, filtro, _ = await lista(["resolvido"])
    assert itens == [PI] and filtro is None
    travado = await pessoa_de(
        role=UserRole.USER,
        permissions={"controle_estoque": {"view": True, "edit": True, "delete": True}},
        stock_tags=["pi"],
    )
    auth_as(travado)
    itens, filtro, _ = await lista(["resolvido"])
    assert itens == [PI] and filtro is None


# ── 17/12/2026 (revisão): o Filtrar do Status e do Chamado de quem consulta = a célula ──────────
# A regra do Eduardo (17/12/2026: "se marcar que é para ver é para ver", "não pode ter uma trava")
# e a cerca: o filtro só revela o que a célula do pedido mostraria à pessoa. A lista solta a tag no
# Aguardando Devolução para quem tem Devoluções "ver" (`sem_tag_nas_situacoes`), mas as células
# Status e Chamado leem a cerca com a tag (numeros_na_cerca sem `para_devolucao`): esse pedido
# aparece sem o caso e sem o chamado, e o filtro e a contagem também. Quem FAZ a devolução
# (Devoluções "editar") lê as colunas sem a tag (0427f0407): para ela vale o caso e o chamado.
AGUARDANDO = "83957"


@pytest.fixture
async def mala_aguardando_devolucao(erp, db):
    """O 310854 (malas, sem item .pi) em Aguardando Devolução no ERP e no espelho do DaVinci, com
    caso na Logística e chamado aberto; o 311299 (.pi) com caso; e o 313999, outro pedido (de
    mala) com o MESMO nº da plataforma do 311299 (pedido em dobro), com um chamado resolvido."""
    exemplo.mirror(erp, MALAS, "310854", AGUARDANDO)
    store_sales_filtros.forget()
    amazon = {"order_status": "Shipped"}
    dia = datetime(2026, 12, 9, tzinfo=UTC)
    db.add_all(
        [
            BlingOrder(
                bling_id=61, numero="311299", numeroloja=PI, item_codigo="dg090.pi",
                item_index=0, situacao="6",
            ),
            BlingOrder(
                bling_id=62, numero="310854", numeroloja=MALAS, item_codigo="b112.16.20.24",
                item_index=0, situacao=AGUARDANDO,
            ),
            BlingOrder(
                bling_id=63, numero="313999", numeroloja=PI, item_codigo="b007.20",
                item_index=0, situacao="12",
            ),
            Logistica(
                pedido_bling="311299", pedido_marketplace=PI, plataforma="TikTok",
                meli_status=TIKTOK,
            ),
            Logistica(
                pedido_bling="310854", pedido_marketplace=MALAS, plataforma="Amazon",
                meli_status=amazon,
            ),
            Chamado(
                pedido_bling="310854", plataforma="ml", conta="marquezini",
                origem="devolucao", canal="manual", data=dia.date(),
            ),
            Chamado(
                pedido_bling="313999", pedido_marketplace=PI, plataforma="shopee",
                conta="vortan", origem="devolucao", canal="manual", data=dia.date(),
                resolvido=True, resolvido_at=dia,
            ),
        ]
    )
    await db.commit()
    pedido_logistica.esquecer_urgentes()
    yield logistica_rules.assinatura_para("TikTok", TIKTOK), logistica_rules.assinatura_para(
        "Amazon", amazon
    )
    pedido_logistica.esquecer_urgentes()


VER_DEVOLUCAO = {**VER, "devolucoes": {"view": True, "edit": False, "delete": False}}
FAZ_DEVOLUCAO = {**VER, "devolucoes": {"view": True, "edit": True, "delete": False}}
NUMEROS_DO_EXEMPLO = {"numeros": ["311299", "310854"]}
PARES_DO_EXEMPLO = {
    "pedidos": [{"numero": "311299", "marketplace": PI}, {"numero": "310854", "marketplace": MALAS}]
}


async def _ve_a_devolucao(client, pessoa_de, auth_as):
    """A pessoa .pi com Devoluções "ver": a lista mostra a mala (a tag não corta o Aguardando
    Devolução); as células não dão a ela o caso nem o chamado da mala, nem o chamado do outro
    pedido com o mesmo nº da plataforma."""
    pessoa = await pessoa_de(role=UserRole.USER, permissions=VER_DEVOLUCAO, stock_tags=["pi"])
    auth_as(pessoa)
    assert svc.situacoes_sem_tag(pessoa) == [AGUARDANDO] and not svc.faz_devolucao(pessoa)
    assert numeros(await client.post(ROTA, json={})) == [PI, MALAS]
    status = await client.post("/api/pedidos-venda/logistica", json=NUMEROS_DO_EXEMPLO)
    assert set(status.json()["pedidos"]) == {"311299"}
    chamados = await client.post("/api/pedidos-venda/chamados", json=PARES_DO_EXEMPLO)
    assert chamados.json()["pedidos"] == {}


async def _faz_a_devolucao(client, pessoa_de, auth_as):
    """Quem FAZ a devolução (Devoluções "editar") lê as colunas sem a tag: a célula dá a ela o
    caso e o chamado da mala."""
    thatcher = await pessoa_de(role=UserRole.USER, permissions=FAZ_DEVOLUCAO, stock_tags=["pi"])
    auth_as(thatcher)
    assert svc.faz_devolucao(thatcher)
    status = await client.post("/api/pedidos-venda/logistica", json=NUMEROS_DO_EXEMPLO)
    assert set(status.json()["pedidos"]) == {"311299", "310854"}
    chamados = await client.post("/api/pedidos-venda/chamados", json=PARES_DO_EXEMPLO)
    assert chamados.json()["pedidos"]["310854"]["estado"] == "aberto"


async def test_revisao_o_status_de_quem_consulta_segue_a_cerca_da_celula(
    client, db, erp, pessoa_de, auth_as, para_o_erp, mala_aguardando_devolucao
):
    do_pi, da_mala = mala_aguardando_devolucao

    async def lista(corpo):
        r = await client.post(ROTA, json=corpo)
        return numeros(r), r.json()

    await _ve_a_devolucao(client, pessoa_de, auth_as)
    # O caso da mala não vai ao ERP; a mala conta (e filtra) pelo texto que a célula dela mostra
    # (o da conta), nunca pelo do caso.
    itens, corpo = await lista({"status_plataforma": {"casos": {}, "fora": []}})
    assert itens == [PI, MALAS]
    assert para_o_erp[-1]["status_plataforma"]["casos"] == {do_pi: ["311299"]}
    assert corpo["contagens"]["status"][do_pi] == 1 and da_mala not in corpo["contagens"]["status"]
    assert sum(corpo["contagens"]["status"].values()) == 2
    itens, _ = await lista({"status_plataforma": {"casos": {}, "fora": [da_mala]}})
    assert itens == [PI, MALAS], "desmarcar o texto que a célula não mostra não tira a mala"

    await _faz_a_devolucao(client, pessoa_de, auth_as)
    itens, corpo = await lista({"status_plataforma": {"casos": {}, "fora": [da_mala]}})
    assert MALAS not in itens and PI in itens
    assert corpo["contagens"]["status"][da_mala] == 1


async def test_revisao_o_chamado_de_quem_consulta_e_o_da_celula(
    client, db, erp, pessoa_de, auth_as, para_o_erp, mala_aguardando_devolucao
):
    """Nem o chamado aberto da mala (a célula não o mostra a quem só vê a devolução) nem o
    resolvido do pedido em dobro (o chamado é de um pedido de outra tag; a célula o tira mesmo com
    o nº da plataforma igual ao do 311299): para a célula os dois pedidos estão sem chamado."""

    async def lista(corpo):
        r = await client.post(ROTA, json=corpo)
        return numeros(r), r.json()

    await _ve_a_devolucao(client, pessoa_de, auth_as)
    for marcados, esperado in (
        (["aberto"], []),
        (["resolvido"], []),
        (["sem"], [PI, MALAS]),
        (["aberto", "sem"], [PI, MALAS]),
    ):
        itens, _ = await lista({"chamado": {"marcados": marcados}})
        assert itens == esperado, marcados
    filtro = para_o_erp[-1]["chamado"]
    assert not {"310854", "313999", MALAS, PI} & set(filtro["excluir"] or [])

    await _faz_a_devolucao(client, pessoa_de, auth_as)
    itens, _ = await lista({"chamado": {"marcados": ["aberto"]}})
    assert itens == [MALAS]


async def test_a_expedicao_nao_manda_o_dado_da_coluna_fechada_a_quem_so_consulta(
    client, db, pessoa_de, auth_as, sem_videos
):
    """17/12/2026: a célula também segue a coluna que o grupo fecha; o pedido que só tinha o dado
    dela nem vem."""
    db.add_all(
        [
            BlingOrder(bling_id=91, numero="311299", item_codigo="dg090.pi", item_index=0),
            _com_o_dado("video_envio", "311299"),
            _com_o_dado("video_devolucao", "311299"),
            _com_o_dado("devolucao", "311299"),
        ]
    )
    await db.commit()
    pessoa = await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["pi"])
    auth_as(pessoa)
    rota = "/api/pedidos-venda/expedicao"

    async def celula():
        r = await client.post(rota, json={"numeros": ["311299"]})
        assert r.status_code == 200, r.text
        return r.json()["pedidos"].get("311299")

    tudo = await celula()
    assert tudo["video_envio"]["link"] == LINK and tudo["video_devolucao"] == {"link": LINK}
    assert tudo["devolucao_em"]
    pessoa.colunas_grupo = {"pedidos": {"ocultas": ["video_envio"], "sem_layout": False}}
    await db.commit()
    assert {k: v for k, v in (await celula()).items() if k != "video_envio"} == {
        k: v for k, v in tudo.items() if k != "video_envio"
    }
    assert (await celula())["video_envio"] is None
    pessoa.colunas_grupo = {
        "pedidos": {"ocultas": ["video_envio", "video_devolucao", "devolucao"], "sem_layout": False}
    }
    await db.commit()
    assert await celula() is None


async def test_filtro_invalido_e_erp_fora(client, erp, pessoa_de, auth_as, monkeypatch):
    auth_as(await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["pi"]))
    r = await client.post(ROTA, json={"situacoes": ["aberto"]})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "filtro_invalido"
    assert r.json()["detail"]["message"] == "Filtro inválido: situacoes."

    def fora(_request):
        raise httpx.ConnectError("sem rede")

    for transporte in (
        httpx.MockTransport(fora),
        httpx.MockTransport(lambda _r: httpx.Response(500, json={"x": 1})),
        httpx.MockTransport(lambda _r: httpx.Response(200, json={"total": 0})),
        httpx.MockTransport(lambda _r: httpx.Response(200, text="<html>")),
    ):
        monkeypatch.setattr(svc, "_TRANSPORTE_ERP", transporte)
        r = await client.post(ROTA, json={})
        assert r.status_code == 503, r.text
        assert r.json()["detail"] == {"code": "pedidos_indisponiveis", "message": svc.ERP_FORA}


async def test_etiqueta_corte_e_videos_so_dos_pedidos_da_cerca(client, db, pessoa_de, auth_as):
    """POST /api/pedidos-venda/expedicao para quem só consulta: os números de fora da cerca dele
    saem da resposta como se não tivessem dado nenhum."""
    def pedido(bling_id, numero, codigo, loja=None):
        return BlingOrder(
            bling_id=bling_id, numero=numero, item_codigo=codigo, item_index=0, situacao="21",
            loja=loja,
        )

    def etiqueta(numero):
        return NfEtiquetaArquivo(
            pedido_bling=numero, filename="e.pdf", content_type="application/pdf", blob=b"%PDF"
        )

    db.add_all([
        pedido(31, "313401", "dg090.pi"), etiqueta("313401"),
        pedido(32, "313402", "b007.20"), etiqueta("313402"),
    ])
    await db.commit()
    rota, corpo = "/api/pedidos-venda/expedicao", {"numeros": ["313401", "313402", "999999"]}
    pi = await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["pi"])
    auth_as(pi)
    r = await client.post(rota, json=corpo)
    assert r.status_code == 200 and sorted(r.json()["pedidos"]) == ["313401"]
    assert await svc.numeros_na_cerca(db, pi, ["313401", "313402"]) == ["313401"]
    auth_as(await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["mala"]))
    assert sorted((await client.post(rota, json=corpo)).json()["pedidos"]) == ["313402"]
    gerente = await pessoa_de(
        role=UserRole.USER, permissions={**VER, "controle_estoque_pedidos_todas_tags": True}
    )
    auth_as(gerente)
    assert sorted((await client.post(rota, json=corpo)).json()["pedidos"]) == ["313401", "313402"]
    # Sem a permissão do Pedidos, a rota segue fechada.
    auth_as(await pessoa_de(role=UserRole.USER, permissions={}, stock_tags=["pi"]))
    r = await client.post(rota, json=corpo)
    assert r.status_code == 403 and r.json()["detail"] == {"code": "erp_sem_acesso"}


# ── 11/12/2026: o pedido para o painel de quem altera os produtos ────────────────────────────────
# Marco: "só admin e as equipes podem alterar, fazer essas coisas que botamos tudo em Produtos ...
# as 3 de vendas". As três equipes de venda abrem o painel do pedido (venda, produtos e
# alterações) lendo o resumo do ERP por aqui: sem o cliente, sem os totais e só na cerca delas.
RESUMO = "/api/pedidos-consulta/resumo"


async def test_o_resumo_para_quem_altera_sem_cliente_sem_totais_e_so_na_cerca(
    client, erp, db, pessoa_de, auth_as, monkeypatch
):
    e = exemplo
    dono = await pessoa_de(role=UserRole.ADMIN, email="harry@davinci-test.com")
    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({dono.email}))
    db.add_all([
        StoreInfo(
            user_id=dono.id, platform="ml", account_name="marquezini", bling_store_id="8811",
            sales_team=101,
        ),
        BlingOrder(
            bling_id=41, numero="310854", item_codigo="b115.16.20.24", item_index=0,
            situacao="9", loja="8811",
        ),
        BlingOrder(
            bling_id=41, numero="310854", item_codigo="b112.16.20.24", item_index=1,
            situacao="9", loja="8811",
        ),
    ])
    await db.commit()
    malas = {"channel": "ml", "store": e.MARQUEZINI, "number": MALAS}
    fora = {"code": "pedido_nao_encontrado", "message": "Pedido não encontrado."}

    londres = await pessoa_de(
        role=UserRole.USER, permissions=VER, stock_tags=["mala"], sales_teams=[101]
    )
    auth_as(londres)
    r = await client.get(RESUMO, params=malas)
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert set(corpo) == {*svc.CAMPOS_DO_RESUMO, "produtos"}
    assert (corpo["number"], corpo["bling_number"]) == (MALAS, "310854")
    assert corpo["store"] == "marquezini"
    assert [p["sku"] for p in corpo["produtos"]] == ["b115.16.20.24", "b112.16.20.24"]
    assert all(p["valor_total"] not in (None, "") for p in corpo["produtos"])
    # A coluna Total fechada pelo grupo: os valores das linhas também saem.
    londres.colunas_grupo = {"pedidos": {"ocultas": ["total"], "sem_layout": False}}
    await db.commit()
    corpo = (await client.get(RESUMO, params=malas)).json()
    assert [p["valor_total"] for p in corpo["produtos"]] == [None, None]
    assert [p["sku"] for p in corpo["produtos"]] == ["b115.16.20.24", "b112.16.20.24"]

    # Fora da cerca (outra equipe ou outra tag), venda sem pedido no sistema e venda que não
    # existe: a mesma resposta.
    israel = await pessoa_de(
        role=UserRole.USER, permissions=VER, stock_tags=["mala"], sales_teams=[102]
    )
    outra_tag = await pessoa_de(
        role=UserRole.USER, permissions=VER, stock_tags=["pi"], sales_teams=[101]
    )
    for pessoa in (israel, outra_tag):
        auth_as(pessoa)
        r = await client.get(RESUMO, params=malas)
        assert r.status_code == 404 and r.json()["detail"] == fora
    auth_as(israel)
    for onde in (
        {"channel": "shopee", "store": e.SEM_EQUIPE, "number": V2},
        {"channel": "ml", "store": e.MARQUEZINI, "number": "NAO-EXISTE"},
    ):
        r = await client.get(RESUMO, params=onde)
        assert r.status_code == 404 and r.json()["detail"] == fora

    # Quem lê os pedidos sem ser de equipe de venda (o pessoal do estoque) não abre o painel.
    auth_as(await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["mala"]))
    r = await client.get(RESUMO, params=malas)
    assert r.status_code == 403 and r.json()["detail"] == {"code": "erp_sem_acesso"}

    # O administrador com o Pedidos inteiro lê sem cerca; também sem o cliente e os totais.
    auth_as(dono)
    r = await client.get(RESUMO, params={"channel": "shopee", "store": e.SEM_EQUIPE, "number": V2})
    assert r.status_code == 200 and set(r.json()) == {*svc.CAMPOS_DO_RESUMO, "produtos"}

    # O ERP fora: nunca um pedido vazio no lugar.
    def sem_rede(_request):
        raise httpx.ConnectError("sem rede")

    for transporte in (
        httpx.MockTransport(sem_rede),
        httpx.MockTransport(lambda _r: httpx.Response(500, json={"x": 1})),
        httpx.MockTransport(lambda _r: httpx.Response(200, text="<html>")),
    ):
        monkeypatch.setattr(svc, "_TRANSPORTE_ERP", transporte)
        r = await client.get(RESUMO, params=malas)
        assert r.status_code == 503, r.text
        assert r.json()["detail"] == {"code": "pedidos_indisponiveis", "message": svc.ERP_FORA}


# ── 11/12/2026: a Data pelo DIA DO ENVIO ─────────────────────────────────────────────────────────
# Eduardo comparou o Controle de Estoque › Pedidos (51 pedidos enviados em 10/12) com esta lista
# (18): a tela antiga filtra pelo dia em que o pedido saiu (bling_orders.em_andamento_data) e esta,
# pelo dia da compra. Com `data_por: "envio"` o servidor troca o período pelos pedidos enviados
# nele (o filtro `enviados` do ERP, que roda depois da cerca). No exemplo, o 311299 (.pi, vortan)
# foi comprado em 29/11 e o 310854 (malas, marquezini), em 27/11.
ENVIADOS = "/api/pedidos-venda/enviados"
HOJE = date(2026, 12, 11)


def _enviado(bling_id, numero, dia, codigos=("x",), situacao="15"):
    """As linhas de um pedido (uma por item) com o dia do envio carimbado."""
    return [
        BlingOrder(
            bling_id=bling_id,
            numero=numero,
            item_codigo=codigo,
            item_index=i,
            situacao=situacao,
            em_andamento_data=dia,
        )
        for i, codigo in enumerate(codigos)
    ]


def _envio(de=None, ate=None, **mais):
    return {"data_por": "envio", "data_de": de, "data_ate": ate, **mais}


@pytest.fixture
def no_dia_11(monkeypatch):
    """O relógio do serviço parado em 11/12/2026 (os períodos sem De ou sem Até contam de hoje)."""
    monkeypatch.setattr(svc, "_hoje", lambda: HOJE)


@pytest.fixture
def para_o_erp(monkeypatch):
    """O que o serviço manda ao ERP a cada leitura (o corpo já com a cerca)."""
    mandados: list[dict] = []
    de_verdade = svc._postar

    async def espia(rota, corpo):
        mandados.append(corpo)
        return await de_verdade(rota, corpo)

    monkeypatch.setattr(svc, "_postar", espia)
    return mandados


@pytest.fixture
async def enviados_do_exemplo(db):
    db.add_all(
        [
            *_enviado(41, "311299", date(2026, 12, 10), ["dg090.pi", "a001.pi"]),
            *_enviado(42, "310854", date(2026, 12, 9), ["b115.16.20.24", "b112.16.20.24"]),
            *_enviado(43, "999999", date(2026, 12, 10)),  # o ERP não tem este pedido
        ]
    )
    await db.commit()


async def test_o_dia_do_envio_traz_os_pedidos_enviados_no_periodo_dentro_da_cerca(
    client, erp, pessoa_de, auth_as, enviados_do_exemplo, no_dia_11, para_o_erp
):
    gerente = await pessoa_de(
        role=UserRole.USER, permissions={**VER, "controle_estoque_pedidos_todas_tags": True}
    )
    auth_as(gerente)
    # Enviado em 10/12 e comprado em 29/11: prova que o período não é o da compra.
    r = await client.post(ROTA, json=_envio("2026-12-10", "2026-12-10"))
    assert numeros(r) == [PI] and r.json()["total"] == 1
    assert numeros(await client.post(ROTA, json={"data_de": "2026-12-10"})) == []
    # Ao ERP vão os números do período (um por pedido, em ordem), no lugar das datas.
    assert para_o_erp[0]["enviados"] == ["311299", "999999"]
    assert not {"data_por", "data_de", "data_ate"} & para_o_erp[0].keys()
    r = await client.post(ROTA, json=_envio("2026-12-09", "2026-12-10"))
    assert numeros(r) == [PI, MALAS] and r.json()["total"] == 2
    assert para_o_erp[-1]["enviados"] == ["310854", "311299", "999999"]
    r = await client.post(ROTA, json=_envio("2026-12-11", "2026-12-20"))
    assert numeros(r) == [] and r.json()["total"] == 0 and para_o_erp[-1]["enviados"] == []
    # Só De = sem teto; só Até = os 180 dias até ele (M-831; eram 92).
    assert numeros(await client.post(ROTA, json=_envio("2026-12-10"))) == [PI]
    assert numeros(await client.post(ROTA, json=_envio(None, "2026-12-09"))) == [MALAS]
    assert numeros(await client.post(ROTA, json=_envio("", "2026-12-09"))) == [MALAS]
    # Junto com os outros filtros da tela, e a página é cortada depois.
    corpo = _envio("2026-12-09", "2026-12-10", situacoes=[9])
    assert numeros(await client.post(ROTA, json=corpo)) == [MALAS]
    r = await client.post(ROTA, json=_envio("2026-12-09", "2026-12-10", offset=1, limit=1))
    assert numeros(r) == [MALAS] and r.json()["total"] == 2
    # A busca pelo número inteiro acha o pedido da pessoa enviado fora do período, e avisa.
    r = await client.post(ROTA, json=_envio("2026-12-10", "2026-12-10", q="310854"))
    assert numeros(r) == [MALAS] and r.json()["fora_do_filtro"] == 1
    # As opções dos menus não dependem do filtro.
    sem_filtro = (await client.post(ROTA, json={})).json()["opcoes"]
    assert (await client.post(ROTA, json=_envio("2026-12-11"))).json()["opcoes"] == sem_filtro

    # A pessoa .pi: só o dela, mesmo com os dois enviados no período; a busca não fura a cerca.
    pi = await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["pi"])
    auth_as(pi)
    r = await client.post(ROTA, json=_envio("2026-12-09", "2026-12-10"))
    assert numeros(r) == [PI] and r.json()["total"] == 1
    assert para_o_erp[-1]["cerca"]["tags"] and para_o_erp[-1]["enviados"][0] == "310854"
    assert numeros(await client.post(ROTA, json=_envio("2026-12-09", "2026-12-09"))) == []
    r = await client.post(ROTA, json=_envio("2026-12-10", "2026-12-10", q="310854"))
    assert numeros(r) == [] and r.json()["fora_do_filtro"] == 0
    # O que o navegador mandar em `enviados` e em `cerca` é jogado fora: valem os do servidor.
    for falso in (
        {"enviados": ["310854"]},
        {"enviados": []},
        {"enviados": "tudo"},
        {"cerca": {"tags": ["mala"]}},
        {"cerca": None, "enviados": ["310854", "311299"]},
    ):
        r = await client.post(ROTA, json=_envio("2026-12-09", "2026-12-10", **falso))
        assert numeros(r) == [PI], falso
        assert para_o_erp[-1]["enviados"] == ["310854", "311299", "999999"], falso
        assert numeros(await client.post(ROTA, json=falso)) == [PI], falso
        assert "enviados" not in para_o_erp[-1], falso
    # A equipe por cima da tag: mala da equipe 1 vê o dela; a da equipe 2 não vê nenhum.
    for equipe, esperado in ((101, [MALAS]), (102, [])):
        auth_as(
            await pessoa_de(
                role=UserRole.USER, permissions=VER, stock_tags=["mala"], sales_teams=[equipe]
            )
        )
        r = await client.post(ROTA, json=_envio("2026-12-09", "2026-12-10"))
        assert numeros(r) == esperado, equipe


async def test_o_dia_da_compra_continua_de_fabrica(
    client, erp, pessoa_de, auth_as, enviados_do_exemplo, para_o_erp, monkeypatch
):
    """Sem `data_por` (ou com "compra") nada muda: as datas seguem para o ERP como dia da compra e
    nenhuma leitura dos enviados é feita."""

    async def nunca(*_a, **_k):
        raise AssertionError("o dia da compra não lê os enviados")

    monkeypatch.setattr(svc, "numeros_enviados", nunca)
    gerente = await pessoa_de(
        role=UserRole.USER, permissions={**VER, "controle_estoque_pedidos_todas_tags": True}
    )
    auth_as(gerente)
    for datas in (
        {},
        {"data_de": "2026-11-29"},
        {"data_ate": "2026-11-27"},
        {"data_de": "2026-11-27", "data_ate": "2026-11-29"},
        {"data_de": "2026-12-10", "data_ate": "2026-12-10"},
    ):
        do_erp = exemplo.numbers(exemplo.lista(erp, datas))
        for corpo in (datas, {**datas, "data_por": "compra"}, {**datas, "data_por": None}):
            assert numeros(await client.post(ROTA, json=corpo)) == do_erp, corpo
            mandado = para_o_erp[-1]
            assert not {"data_por", "enviados"} & mandado.keys(), corpo
            assert {k: mandado.get(k) for k in ("data_de", "data_ate")} == {
                k: datas.get(k) for k in ("data_de", "data_ate")
            }, corpo
    assert exemplo.numbers(exemplo.lista(erp, {"data_de": "2026-11-29"})) == [V2, PI]
    # O dia do envio sem De nem Até não filtra nada (e também não lê os enviados).
    for corpo in (_envio(), _envio("", ""), {"data_por": "envio"}):
        assert numeros(await client.post(ROTA, json=corpo)) == [V2, PI, MALAS, V3], corpo
        assert not {"data_por", "enviados", "data_de", "data_ate"} & para_o_erp[-1].keys()


async def test_recusas_do_dia_do_envio(
    client, erp, db, pessoa_de, auth_as, no_dia_11, para_o_erp, monkeypatch
):
    assert svc.ENVIADOS_MAX == store_sales_filtros.MAX_ENVIADOS
    assert svc.ENVIO_JANELA_DIAS == bling_old_orders.DAYS == 180  # M-831 (eram 92)
    auth_as(await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["pi"]))

    async def recusa(corpo):
        antes = len(para_o_erp)
        r = await client.post(ROTA, json=corpo)
        assert r.status_code == 422, (corpo, r.text)
        assert r.json()["detail"]["code"] == "filtro_invalido", corpo
        assert len(para_o_erp) == antes, "a recusa vem antes de o ERP ser lido"
        return r.json()["detail"]["message"]

    # O dia que não existe: nunca é lido como o da compra.
    for por in ("entrega", "", "ENVIO", ["envio"], 1, True, {"envio": 1}):
        corpo = {"data_por": por, "data_de": "2026-12-10"}
        assert await recusa(corpo) == "Filtro inválido: data_por.", por
    # A data ruim: a mesma frase do ERP.
    assert await recusa(_envio("10/12/2026")) == "Filtro inválido: data_de."
    assert await recusa(_envio("2026-12-10", "2026-13-01")) == "Filtro inválido: data_ate."
    assert await recusa(_envio("2026-02-30", "ontem")) == "Filtro inválido: data_de."
    # O período: até 180 dias, contando os dois (com De só, conta até hoje; com Até só, é a janela).
    assert await recusa(_envio("2026-06-14", "2026-12-11")) == svc.ENVIO_PERIODO_GRANDE
    assert await recusa(_envio("2026-06-14")) == svc.ENVIO_PERIODO_GRANDE
    assert svc.ENVIO_PERIODO_GRANDE == "Dia do envio: escolha um período de até 180 dias."
    for corpo in (
        _envio("2026-06-15", "2026-12-11"),
        _envio("2026-06-15"),
        _envio("2026-09-10", "2026-12-11"),  # M-831: os 92 dias de antes (e um a mais) passam
        _envio(None, "2026-12-11"),
        _envio(None, "2020-01-01"),
        _envio("2026-12-11", "2026-12-01"),  # De depois de Até: nenhum pedido, como na compra
    ):
        r = await client.post(ROTA, json=corpo)
        assert r.status_code == 200 and r.json()["total"] == 0, (corpo, r.text)
    # Números demais para um filtro (o teto do ERP): a mesma frase, sem ler o ERP.
    db.add_all(
        [*_enviado(61, "313701", date(2026, 12, 10)), *_enviado(62, "313702", date(2026, 12, 10))]
    )
    await db.commit()
    monkeypatch.setattr(svc, "ENVIADOS_MAX", 2)
    assert numeros(await client.post(ROTA, json=_envio("2026-12-10"))) == []
    assert para_o_erp[-1]["enviados"] == ["313701", "313702"]
    monkeypatch.setattr(svc, "ENVIADOS_MAX", 1)
    assert await recusa(_envio("2026-12-10")) == svc.ENVIO_PERIODO_GRANDE
    monkeypatch.setattr(svc, "ENVIADOS_MAX", store_sales_filtros.MAX_ENVIADOS)
    # A recusa do ERP continua chegando com a frase dele; e o `data_por` nunca chega lá.
    r = await client.post(ROTA, json=_envio("2026-12-10", situacoes=["aberto"]))
    assert r.status_code == 422 and r.json()["detail"]["message"] == "Filtro inválido: situacoes."
    assert all("data_por" not in corpo for corpo in para_o_erp)


async def test_periodo_do_envio_sem_ate_nao_tem_teto_e_sem_de_vale_a_janela(db):
    # Sem Até = sem teto (a etiqueta de domingo é carimbada na segunda).
    assert svc.periodo_do_envio(date(2026, 12, 11), None, HOJE) == (date(2026, 12, 11), None)
    assert svc.periodo_do_envio(date(2026, 12, 9), HOJE, HOJE) == (date(2026, 12, 9), HOJE)
    # Sem De = a janela de 180 dias até o Até (o próprio dia conta; M-831, eram 92).
    assert svc.periodo_do_envio(None, HOJE, HOJE) == (date(2026, 6, 15), HOJE)
    assert (HOJE - date(2026, 6, 15)).days == svc.ENVIO_JANELA_DIAS - 1
    antigo = date(2020, 3, 1)
    assert svc.periodo_do_envio(None, antigo, HOJE) == (antigo - timedelta(days=179), antigo)
    # Sem nenhum dos dois (ninguém chama assim pela tela): a janela até hoje, sem teto.
    assert svc.periodo_do_envio(None, None, HOJE) == (date(2026, 6, 15), None)
    # O teto de dias conta até hoje quando não há Até.
    svc.periodo_do_envio(date(2026, 6, 15), None, HOJE)
    svc.periodo_do_envio(date(2026, 9, 10), HOJE, HOJE)  # mais de 92 dias: passa desde a M-831
    for de, ate in ((date(2026, 6, 14), None), (date(2026, 6, 14), HOJE), (date(2026, 1, 1), HOJE)):
        with pytest.raises(svc.FiltroInvalidoError, match="até 180 dias"):
            svc.periodo_do_envio(de, ate, HOJE)

    amanha = HOJE + timedelta(days=1)
    db.add_all(
        [
            *_enviado(51, "313501", HOJE, ["a", "b", "c"]),  # três itens: uma vez só
            *_enviado(52, "313502", amanha, situacao="21"),  # o domingo carimbado na segunda
            *_enviado(53, "313503", HOJE - timedelta(days=1), situacao="83953"),
            *_enviado(54, "313504", None, situacao="6"),  # sem dia do envio: nunca vem
            *_enviado(55, "313505", HOJE, situacao="12"),  # só a data conta, a situação não
            *_enviado(56, None, HOJE),  # linha sem número
            *_enviado(57, "  ", HOJE),
            *_enviado(58, " 313508 ", HOJE),
        ]
    )
    await db.commit()
    assert await svc.numeros_enviados(db, HOJE, None) == ["313501", "313502", "313505", "313508"]
    assert await svc.numeros_enviados(db, HOJE, HOJE) == ["313501", "313505", "313508"]
    assert await svc.numeros_enviados(db, amanha, None) == ["313502"]
    ate_ontem = await svc.numeros_enviados(db, *svc.periodo_do_envio(None, HOJE - timedelta(1)))
    assert ate_ontem == ["313503"]
    assert await svc.numeros_enviados(db, amanha + timedelta(days=1), None) == []
    assert await svc.numeros_enviados(db, amanha, HOJE) == []


async def test_a_rota_dos_enviados_e_so_do_administrador(
    client, db, pessoa_de, auth_as, enviados_do_exemplo, no_dia_11, monkeypatch
):
    harry = await pessoa_de(role=UserRole.ADMIN, email="harry@davinci-test.com")
    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({harry.email}))
    auth_as(harry)
    r = await client.post(ENVIADOS, json={"de": "2026-12-10", "ate": "2026-12-10"})
    assert r.status_code == 200, r.text
    assert r.json() == {"de": "2026-12-10", "ate": "2026-12-10", "numeros": ["311299", "999999"]}
    r = await client.post(ENVIADOS, json={"de": "2026-12-09", "ate": None})
    assert r.json() == {"de": "2026-12-09", "ate": None, "numeros": ["310854", "311299", "999999"]}
    r = await client.post(ENVIADOS, json={"de": None, "ate": "2026-12-09"})
    # M-831: sem De, os 180 dias até o Até (eram 92: 09/09 e 11/09).
    assert r.json() == {"de": "2026-06-13", "ate": "2026-12-09", "numeros": ["310854"]}
    assert (await client.post(ENVIADOS, json={})).json()["de"] == "2026-06-15"
    r = await client.post(ENVIADOS, json={"de": "2026-09-10", "ate": "2026-12-11"})
    assert r.status_code == 200, "mais de 92 dias passa desde a M-831"
    assert (await client.post(ENVIADOS, json={"de": "2026-12-11"})).json()["numeros"] == []
    # O período grande: a recusa com a frase que a tela mostra.
    for corpo in ({"de": "2026-06-14", "ate": "2026-12-11"}, {"de": "2026-01-01"}):
        r = await client.post(ENVIADOS, json=corpo)
        assert r.status_code == 422, corpo
        assert r.json()["detail"] == {
            "code": "filtro_invalido",
            "message": svc.ENVIO_PERIODO_GRANDE,
        }
    assert (await client.post(ENVIADOS, json={"de": "10/12/2026"})).status_code == 422
    # Só leitura: nada mudou no banco.
    assert await svc.numeros_enviados(db, date(2026, 12, 9), None) == ["310854", "311299", "999999"]
    # A resposta não passa pela cerca de ninguém: só o Pedidos inteiro (o administrador liberado).
    corpo = {"de": "2026-12-10", "ate": "2026-12-10"}
    estoque = {"controle_estoque": {"view": True, "edit": True, "delete": True}}
    for outro in (
        await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["pi"]),
        await pessoa_de(role=UserRole.USER, permissions=estoque, stock_tags=["pi"]),
        await pessoa_de(
            role=UserRole.USER, permissions={**VER, "controle_estoque_pedidos_todas_tags": True}
        ),
        await pessoa_de(role=UserRole.ADMIN, email="fora@davinci-test.com"),
    ):
        auth_as(outro)
        r = await client.post(ENVIADOS, json=corpo)
        assert r.status_code == 403 and r.json()["detail"] == {"code": "erp_sem_acesso"}


async def test_o_dia_do_envio_e_o_mesmo_dia_da_tela_antiga(
    client, db, pessoa_de, auth_as, monkeypatch
):
    """Paridade com Controle de Estoque › Pedidos (GET /api/estoque/pedidos, status "enviado"): com
    as mesmas linhas no banco, os pedidos Em andamento que a tela antiga mostra num período são os
    mesmos que o dia do envio traz. As diferenças, de propósito (o filtro novo é só a data; a
    situação fica com o filtro Situação e com a cerca):
    - Entregue, Resolvido e afins com data: "enviado" na antiga; na nova, vêm pelo dia do envio e
      aparecem conforme a Situação marcada (o armazém, travado nas três, não os vê);
    - Em digitação com data (a etiqueta do dia): "não enviado" na antiga; na nova, vem no dia;
    - Em aberto e etiqueta ainda sem data: a antiga os prende em HOJE; na nova não têm dia;
    - Cancelado que chegou a ter data: escondido na antiga; na nova, só com a Situação dele."""
    d9, d10, d11 = date(2026, 12, 9), date(2026, 12, 10), date(2026, 12, 11)
    em_andamento = {"313601": d10, "313602": d10, "313603": d9, "313604": d11}
    outros = {
        "313611": ("83953", d10),  # Entregue
        "313612": ("545902", d10),  # Resolvido
        "313613": ("21", d10),  # Em digitação: a etiqueta do dia
        "313614": ("12", d10),  # Cancelado depois de carimbado
        "313615": ("6", None),  # Em aberto: sem dia do envio
        "313616": ("21", None),  # etiqueta ainda sem data
    }
    linhas, bling_id = [], 600
    for numero, dia in em_andamento.items():
        bling_id += 1
        linhas += _enviado(bling_id, numero, dia, ["b007.20", "b007.24"])
    for numero, (situacao, dia) in outros.items():
        bling_id += 1
        linhas += _enviado(bling_id, numero, dia, ["b007.20"], situacao=situacao)
    db.add_all(linhas)
    await db.commit()
    harry = await pessoa_de(
        role=UserRole.ADMIN,
        email="harry@davinci-test.com",
        permissions={"controle_estoque": {"view": True, "edit": True, "delete": True}},
    )
    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({harry.email}))
    auth_as(harry)

    async def da_antiga(de, ate):
        r = await client.get(
            "/api/estoque/pedidos",
            params={
                "data_inicio": de.isoformat(),
                "data_fim": ate.isoformat(),
                "status": "enviado",
            },
        )
        assert r.status_code == 200, r.text
        return {linha["pedido_bling"] for linha in r.json()["data"]}

    async def da_nova(de, ate):
        r = await client.post(ENVIADOS, json={"de": de.isoformat(), "ate": ate.isoformat()})
        assert r.status_code == 200, r.text
        return set(r.json()["numeros"])

    for de, ate in ((d10, d10), (d9, d10), (d9, d11), (d11, d11), (d9, d9)):
        esperado = {n for n, dia in em_andamento.items() if de <= dia <= ate}
        antiga, nova = await da_antiga(de, ate), await da_nova(de, ate)
        assert antiga & em_andamento.keys() == nova & em_andamento.keys() == esperado, (de, ate)
    # As diferenças documentadas, no dia 10/12.
    antiga, nova = await da_antiga(d10, d10), await da_nova(d10, d10)
    assert antiga == {"313601", "313602", "313611", "313612"}
    assert nova == {"313601", "313602", "313611", "313612", "313613", "313614"}
    assert not {"313615", "313616"} & (antiga | nova)


# 16/12/2026 (Eduardo: "precisa ter todos corretamente"): a Categoria de venda, as Produtos
# condições e o Centro de custo de quem só consulta, com os mesmos valores da tela inteira
# (POST /api/produto-regras/lista com o que p2RulesItems manda).
async def _cadastro_davinci(db, make_user):
    """A linha b112 (Mala › Viagem), o centro Mala na raiz e as condições Novo e Avulso."""
    from sqlalchemy import text

    from tests.conftest import TEST_SCHEMA

    dono = await make_user(role=UserRole.ADMIN)
    mala = Segment(name="Mala", slug="mala", sort_order=0)
    tipo = ProdutoCadastroTipo(nome="Condição", chave=CHAVE_CONDICAO)
    db.add_all([mala, tipo])
    await db.flush()
    viagem = Segment(name="Viagem", slug="mala-viagem", sort_order=0, parent_id=mala.id)
    db.add_all([viagem, CentroCusto(nome="Mala", segment_id=mala.id, fixo=True)])
    await db.flush()
    linha = PricingProduct(user_id=dono.id, sku="b112", name="Mala Onda", segment_id=viagem.id)
    novo = ProdutoCadastro(tipo_id=tipo.id, nome="Novo")
    avulso = ProdutoCadastro(tipo_id=tipo.id, nome="Avulso")
    db.add_all([linha, novo, avulso])
    await db.flush()
    db.add_all(
        ProdutoRegraCondicao(sku_base="b112.16.20.24", condicao_id=c.id) for c in (novo, avulso)
    )
    await db.commit()
    await db.execute(
        text(
            f'CREATE TABLE IF NOT EXISTS "{TEST_SCHEMA}".pricing_product_variant ('
            " pricing_product_id uuid NOT NULL, segment_id uuid, variant_norm text NOT NULL,"
            " vlen int NOT NULL)"
        )
    )
    await db.commit()
    return dono, linha


async def test_regras_sao_as_da_tela_inteira_e_so_das_colunas_abertas(
    client, erp, pessoa_de, auth_as, db, make_user, monkeypatch
):
    dono, linha = await _cadastro_davinci(db, make_user)
    exemplo.reference(erp, "pricing", [{"id": str(linha.id), "sku": "b112", "is_active": True}])
    store_sales_filtros.forget()
    mala = await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["mala", "eletro"])
    auth_as(mala)
    r = await client.post(ROTA, json={})
    assert numeros(r) == [V2, MALAS] and "regras" not in r.json()  # sem o pedido da tela
    # A marca interna mandada pelo navegador não chega ao ERP.
    r = await client.post(ROTA, json={"regras_do_cadastro": True})
    assert "regras" not in r.json()
    assert all("regra" not in i for s in r.json()["items"] for i in s["itens"])
    r = await client.post(ROTA, json={"regras": True})
    regras = r.json()["regras"]
    assert set(regras) == {"b112.16.20.24", "b007.20"}  # b115.16.20.24 fora do cadastro: "—"
    assert regras["b112.16.20.24"] == {
        "categoria_venda": "Viagem",
        "condicao_nomes": ["Avulso", "Novo"],
        "centro_custo": "Mala",
    }
    assert all("regra" not in i for s in r.json()["items"] for i in s["itens"])
    # O mesmo que a tela inteira recebe (o que p2RulesItems manda para esses produtos).
    auth_as(dono)
    inteira = (
        await client.post(
            "/api/produto-regras/lista",
            json={
                "produtos": [
                    {"sku": "b112.16.20.24", "linha": str(linha.id), "categoria": "Mala Kit"},
                    {"sku": "b007.20"},
                ]
            },
        )
    ).json()["produtos"]
    for sku, d in inteira.items():
        centro = d["centro_custo"] if d["centro_custo"] is not None else d["centro_custo_herdado"]
        esperado = {
            "categoria_venda": d["categoria_venda"],
            "condicao_nomes": d["condicao_nomes"],
            "centro_custo": centro,
        }
        assert regras[sku] == esperado, sku
    # Coluna fechada pelo grupo: a chave não vem.
    auth_as(mala)
    mala.colunas_grupo = {"pedidos": {"ocultas": ["centro_custo"], "sem_layout": False}}
    await db.commit()
    r = await client.post(ROTA, json={"regras": True})
    sem_centro = r.json()["regras"].values()
    assert all(set(v) == {"categoria_venda", "condicao_nomes"} for v in sem_centro)
    # As três fechadas: nem o ERP é perguntado.
    corpos, real = [], svc._postar

    async def espia(rota, corpo):
        corpos.append(dict(corpo))
        return await real(rota, corpo)

    monkeypatch.setattr(svc, "_postar", espia)
    mala.colunas_grupo = {
        "pedidos": {"ocultas": list(svc.COLUNAS_DAS_REGRAS), "sem_layout": False}
    }
    await db.commit()
    r = await client.post(ROTA, json={"regras": True})
    assert "regras" not in r.json() and "regras_do_cadastro" not in corpos[-1]
    assert "regras" not in corpos[-1]


async def test_regras_nem_para_o_operador_travado_e_falha_vira_traco(
    client, erp, pessoa_de, auth_as, monkeypatch
):
    travado = await pessoa_de(
        role=UserRole.USER,
        permissions={"controle_estoque": {"view": True, "edit": True, "delete": True}},
        stock_tags=["mala"],
    )
    auth_as(travado)
    assert "regras" not in (await client.post(ROTA, json={"regras": True})).json()
    mala = await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["mala"])
    auth_as(mala)

    async def quebra(*a, **k):
        raise RuntimeError

    monkeypatch.setattr(svc.pregras, "lista", quebra)
    r = await client.post(ROTA, json={"regras": True})
    assert r.status_code == 200 and r.json()["regras"] is None and numeros(r)
    assert all("regra" not in i for s in r.json()["items"] for i in s["itens"])


# 17/12/2026 (Eduardo: "isso tem que se basear na configuração de grupo / porque eu marquei todos e
# mesmo assim nao apareceu", "se marcar que e para ver e para ver", "não pode ter uma trava"): o
# Filtrar da Descrição, do Código e das três colunas do produto para quem só consulta, sobre o
# catálogo dos produtos que aparecem nos pedidos da cerca (GET /api/pedidos-consulta/produtos).
PRODUTOS = "/api/pedidos-consulta/produtos"
CATALOGO_PI = {"dg090.pi+a001.pi", "dg090.pi", "a001.pi"}
CATALOGO_MALA = {"b112.16.20.24", "b112.16", "b112.20", "b112.24", "b007.20"}
CINCO = ["produtos", "sku", *svc.COLUNAS_DAS_REGRAS]


def _por_regra(regras: dict, catalogo, chave: str, marcadas: set[str]) -> list[str]:
    """pvSkusByRule da tela (pedidos2.js): os códigos do catálogo que passam no filtro (sem valor
    = "sem")."""
    saida = []
    for sku in catalogo:
        v = (regras.get(sku) or {}).get(chave)
        valores = [x for x in v if x] if isinstance(v, list) else [v] if v else []
        if any(x in marcadas for x in valores) if valores else "sem" in marcadas:
            saida.append(sku)
    return saida


async def _trios_e_regras_da_tela_inteira(client, erp, auth_as, dono, codigos) -> dict:
    """O que a tela inteira recebe de POST /api/produto-regras/lista para os códigos (com o par
    linha/categoria do ERP, o mesmo de p2RulesItems)."""
    from app.erp_local import stock_consult

    with erp.connection() as conn:
        trios = stock_consult.regras_dos_codigos(conn, sorted(codigos))
    auth_as(dono)
    produtos = [
        {
            k: v
            for k, v in (("sku", t["codigo"]), ("linha", t["linha"]), ("categoria", t["categoria"]))
            if v
        }
        for t in trios.values()
    ]
    inteira = (await client.post("/api/produto-regras/lista", json={"produtos": produtos})).json()
    return {
        sku: {
            "categoria_venda": d["categoria_venda"],
            "condicao_nomes": d["condicao_nomes"],
            "centro_custo": d["centro_custo"]
            if d["centro_custo"] is not None
            else d["centro_custo_herdado"],
        }
        for sku, d in inteira["produtos"].items()
    }


async def test_o_catalogo_dos_filtros_e_so_dos_pedidos_da_cerca_e_das_colunas_abertas(
    client, erp, pessoa_de, auth_as, db, make_user, monkeypatch
):
    dono, linha = await _cadastro_davinci(db, make_user)
    exemplo.reference(erp, "pricing", [{"id": str(linha.id), "sku": "b112", "is_active": True}])
    store_sales_filtros.forget()
    pi = await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["pi"])
    auth_as(pi)
    r = await client.get(PRODUTOS)
    assert r.status_code == 200, r.text
    assert {p["sku"]: p["name"] for p in r.json()["produtos"]} == {
        "a001.pi": "Fone Bluetooth A001",
        "dg090.pi": "Celular Doogee 90 128GB",
        "dg090.pi+a001.pi": "Kit Celular Doogee 90 com fone",
    }
    mala = await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["mala", "eletro"])
    auth_as(mala)
    r = await client.get(PRODUTOS)
    d = r.json()
    assert {p["sku"] for p in d["produtos"]} == CATALOGO_MALA  # nunca um .pi
    assert all(set(p) == {"sku", "name"} for p in d["produtos"])
    assert str(linha.id) not in r.text and "linha" not in r.text  # a Tabela de Preços não sai
    assert d["regras"]["b112.16.20.24"] == {
        "categoria_venda": "Viagem",
        "condicao_nomes": ["Avulso", "Novo"],
        "centro_custo": "Mala",
    }
    # Os mesmos valores da tela inteira, código a código.
    assert d["regras"] == await _trios_e_regras_da_tela_inteira(
        client, erp, auth_as, dono, CATALOGO_MALA
    )
    # Colunas fechadas pelo grupo: o nome vazio sem a Descrição; sem o valor da coluna fechada.
    auth_as(mala)
    mala.colunas_grupo = {"pedidos": {"ocultas": ["centro_custo", "produtos"], "sem_layout": False}}
    await db.commit()
    d = (await client.get(PRODUTOS)).json()
    assert {p["sku"] for p in d["produtos"]} == CATALOGO_MALA
    assert {p["name"] for p in d["produtos"]} == {""}
    assert d["regras"] and all(
        set(v) == {"categoria_venda", "condicao_nomes"} for v in d["regras"].values()
    )

    # Só a Descrição e o Código abertos: as regras nem são contadas.
    async def quebra(*a, **k):
        raise AssertionError("não devia contar as regras")

    monkeypatch.setattr(svc.pregras, "lista", quebra)
    mala.colunas_grupo = {"pedidos": {"ocultas": list(svc.COLUNAS_DAS_REGRAS), "sem_layout": False}}
    await db.commit()
    d = (await client.get(PRODUTOS)).json()
    assert d["regras"] == {} and {p["sku"] for p in d["produtos"]} == CATALOGO_MALA
    # As cinco fechadas: recusa, sem perguntar ao ERP.
    mala.colunas_grupo = {"pedidos": {"ocultas": CINCO, "sem_layout": False}}
    await db.commit()
    corpos = []

    async def espia(rota, corpo):
        corpos.append(corpo)
        raise AssertionError("não devia ler o ERP")

    monkeypatch.setattr(svc, "_postar", espia)
    r = await client.get(PRODUTOS)
    assert r.status_code == 403 and r.json()["detail"]["code"] == "coluna_fechada" and not corpos


async def test_o_catalogo_sem_tag_falha_das_regras_e_erp_fora(
    client, erp, pessoa_de, auth_as, monkeypatch
):
    # Sem tag de estoque (e sem ser o gerente de etiquetas) ou sem ler os pedidos: não entra.
    for pessoa in (
        await pessoa_de(role=UserRole.USER, permissions=VER),
        await pessoa_de(role=UserRole.USER, permissions={}, stock_tags=["pi"]),
    ):
        auth_as(pessoa)
        r = await client.get(PRODUTOS)
        assert r.status_code == 403 and r.json()["detail"]["code"] == "erp_sem_acesso"
    pi = await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["pi"])
    auth_as(pi)

    async def quebra(*a, **k):
        raise RuntimeError

    monkeypatch.setattr(svc.pregras, "lista", quebra)
    r = await client.get(PRODUTOS)
    assert r.status_code == 200 and r.json()["regras"] is None
    assert {p["sku"] for p in r.json()["produtos"]} == CATALOGO_PI  # a Descrição e o Código seguem
    # O ERP fora, o ERP antigo (sem a marca) e o catálogo que falhou lá: 503, nunca vazio.
    for transporte in (
        httpx.MockTransport(lambda _r: (_ for _ in ()).throw(httpx.ConnectError("sem rede"))),
        httpx.MockTransport(lambda _r: httpx.Response(200, json={"items": [], "total": 0})),
        httpx.MockTransport(
            lambda _r: httpx.Response(200, json={"items": [], "produtos_da_cerca": None})
        ),
    ):
        monkeypatch.setattr(svc, "_TRANSPORTE_ERP", transporte)
        r = await client.get(PRODUTOS)
        assert r.status_code == 503, r.text
        assert r.json()["detail"] == {"code": "pedidos_indisponiveis", "message": svc.ERP_FORA}


async def test_a_lista_so_leva_ao_erp_as_listas_de_codigos_das_colunas_abertas(
    client, erp, db, pessoa_de, auth_as, para_o_erp
):
    mala = await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["mala"])
    auth_as(mala)
    # A marca do catálogo vinda do navegador não chega ao ERP nem volta (traria a linha do produto).
    r = await client.post(ROTA, json={"produtos_da_cerca": True})
    assert numeros(r) == [V2, MALAS] and "produtos_da_cerca" not in r.json()
    assert "produtos_da_cerca" not in para_o_erp[-1]
    listas = {
        "produtos": ["b007.20"],
        "sku": ["b007.20", "b112.16.20.24"],
        "categoria_venda": ["b007.20"],
        "centro_custo": ["b007.20"],
        "condicoes": ["b007.20"],
        "qualquer": ["b112.16.20.24"],  # o ERP juntaria com E: chave de fora sai
    }
    r = await client.post(ROTA, json={"listas_skus": listas})
    assert numeros(r) == [V2]
    assert para_o_erp[-1]["listas_skus"] == {k: v for k, v in listas.items() if k != "qualquer"}
    # Coluna fechada: a lista dela sai do corpo (e o filtro com ela).
    mala.colunas_grupo = {
        "pedidos": {
            "ocultas": ["categoria_venda", "sku", "produtos_condicoes"],
            "sem_layout": False,
        }
    }
    await db.commit()
    r = await client.post(ROTA, json={"listas_skus": listas})
    assert para_o_erp[-1]["listas_skus"] == {"produtos": ["b007.20"], "centro_custo": ["b007.20"]}
    mala.colunas_grupo = {"pedidos": {"ocultas": ["produtos", "centro_custo"], "sem_layout": False}}
    await db.commit()
    r = await client.post(ROTA, json={"listas_skus": {"produtos": ["nada"], "centro_custo": []}})
    assert numeros(r) == [V2, MALAS] and "listas_skus" not in para_o_erp[-1]
    # O que não é lista de listas segue para o ERP recusar, como sempre.
    r = await client.post(ROTA, json={"listas_skus": ["b007.20"]})
    assert r.status_code == 422 and r.json()["detail"]["message"] == "Filtro inválido: listas_skus."


async def test_o_filtro_pelo_catalogo_da_cerca_da_o_mesmo_que_a_tela_inteira(
    client, erp, pessoa_de, auth_as, db, make_user
):
    """As listas que a tela monta (pvSkusByRule) sobre o catálogo da cerca trazem os mesmos pedidos
    que as da tela inteira, montadas sobre o cadastro inteiro, dentro da mesma cerca."""
    dono, linha = await _cadastro_davinci(db, make_user)
    exemplo.reference(erp, "pricing", [{"id": str(linha.id), "sku": "b112", "is_active": True}])
    store_sales_filtros.forget()
    mala = await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["mala", "pi"])
    auth_as(mala)
    d = (await client.get(PRODUTOS)).json()
    catalogo = [p["sku"] for p in d["produtos"]]
    assert set(catalogo) == CATALOGO_MALA | CATALOGO_PI
    inteiro = list(exemplo.CATALOG)
    regras_inteiras = await _trios_e_regras_da_tela_inteira(client, erp, auth_as, dono, inteiro)
    da_cerca = await svc.cerca(db, mala)
    escolhas = [
        ("categoria_venda", "categoria_venda", {"sem"}),
        ("categoria_venda", "categoria_venda", {"Viagem"}),
        ("condicoes", "condicao_nomes", {"Novo"}),
        ("condicoes", "condicao_nomes", {"sem"}),
        ("centro_custo", "centro_custo", {"Mala"}),
        ("centro_custo", "centro_custo", {"sem"}),
    ]
    for chave, campo, marcadas in escolhas:
        auth_as(mala)
        consulta = _por_regra(d["regras"], catalogo, campo, marcadas)
        r = await client.post(ROTA, json={"listas_skus": {chave: consulta}})
        tela_inteira = _por_regra(regras_inteiras, inteiro, campo, marcadas)
        with erp.connection() as conn:
            esperado = store_sales_filtros.lista(
                conn, {"cerca": da_cerca, "listas_skus": {chave: tela_inteira}}
            )
        assert numeros(r) == [s["number"] for s in esperado["items"]], (chave, marcadas)
