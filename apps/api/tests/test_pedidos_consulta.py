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
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pytest

from app.config import get_settings
from app.erp_local import store_sales_filtros
from app.erp_local.api import create_app
from app.models import BlingOrder, NfEtiquetaArquivo, UserRole
from app.services import erp_acesso
from app.services import pedidos_consulta as svc

ROTA = "/api/pedidos-consulta/lista"
PI, MALAS, V2, V3 = "261130KQCTTCRB", "2000016301250687", "V2", "V3"
VER = {"erp_pedidos": {"view": True, "edit": False, "delete": False}}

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
