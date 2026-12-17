# ruff: noqa: F811 — `erp` é a fixture importada de tests/test_pedidos_consulta.
"""17/12/2026 (Eduardo: "mas ela está fazendo devolução, ela tem que ver para poder fazer os
processos"; a regra de sempre: "se marcar que é para ver é para ver", "não pode ter uma trava").

A thatcher (Devoluções "editar" e o Pedidos dos grupos, equipes 101/102/103) buscou o nome de um
cliente na Pedidos e não achou nada, nem pelo número: ela tem só a tag de estoque `dv` e os pedidos
do cliente são de mala (`cd`). Para quem FAZ a devolução pelos grupos
(`pedidos_consulta.faz_devolucao`) a tag do estoque deixa de cortar os PEDIDOS
(`pedidos_consulta.tags_dos_pedidos`): a cerca da lista que vai ao ERP, a busca, os painéis do
pedido (`numeros_na_cerca`) e o Corte. A equipe de vendas continua cortando. Quem só tem Devoluções
"ver", o administrador e o ESTOQUE (routers/estoque.py: a tag de sempre) ficam como estavam.

Só dados FALSOS.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.erp_local import store_sales_filtros as filtros
from app.models import BlingOrder, StoreInfo, UserRole
from app.routers import estoque, pedido_cortes, pedido_situacoes
from app.services import pedido_alteracoes as alteracoes_svc
from app.services import pedidos_consulta
from tests.test_pedidos_consulta import MALAS, PI, erp, numeros  # noqa: F401

AGUARDANDO, EM_ABERTO = "83957", "6"
EDITAR = {"view": True, "edit": True, "delete": False}
VER = {"view": True, "edit": False, "delete": False}
PEDIDOS = {"view": True, "edit": False, "delete": False}
ESTOQUE = {"view": True, "edit": False, "delete": False}
MALA, DO_DV = "dg053.cd", "dg053.dv"  # o código da mala (tag cd) e um da tag dela (dv)
LISTA = "/api/pedidos-consulta/lista"


def _bid(numero: str, extra: int = 0) -> int:
    return 26_000_000_000 + int(numero) * 10 + extra


def _pedido(
    numero: str, loja: str, situacao: str = EM_ABERTO, codigo: str = MALA, **kw
) -> BlingOrder:
    base = {
        "bling_id": _bid(numero),
        "numero": numero,
        "numeroloja": f"2612{numero}",
        "data": datetime(2026, 12, 10, 3, 0, tzinfo=UTC),
        "situacao": situacao,
        "item_index": 0,
        "loja": loja,
        "item_codigo": codigo,
    }
    return BlingOrder(**{**base, **kw})


@pytest.fixture
async def lojas(db, make_user):
    """Uma loja da equipe 101 e uma da 102."""
    sufixo = uuid4().hex[:8]
    loja_101, loja_102 = f"81{sufixo}", f"82{sufixo}"
    dono = await make_user(role=UserRole.USER, permissions={})
    db.add_all(
        [
            StoreInfo(
                user_id=dono.id,
                platform="shopee",
                account_name=f"loja-a-{sufixo}",
                sales_team=101,
                bling_store_id=loja_101,
            ),
            StoreInfo(
                user_id=dono.id,
                platform="shopee",
                account_name=f"loja-b-{sufixo}",
                sales_team=102,
                bling_store_id=loja_102,
            ),
        ]
    )
    await db.commit()
    return loja_101, loja_102


@pytest.fixture
async def pedidos(db, lojas):
    """Os pedidos de mala (cd) e um da tag dv, das duas equipes."""
    loja_101, loja_102 = lojas
    db.add_all(
        [
            _pedido("400601", loja_101),  # mala, da equipe dela
            _pedido("400602", loja_102),  # mala, de outra equipe
            _pedido("400603", loja_101, codigo=DO_DV),  # da tag dela
            _pedido("400604", loja_101, situacao=AGUARDANDO),  # mala, Aguardando Devolução
        ]
    )
    await db.commit()
    return ["400601", "400602", "400603", "400604"]


async def _pessoa(
    db, make_user, devolucoes: dict | None, *, equipes=(101,), tags=("dv",), extra=None
):
    permissoes: dict = {"erp_pedidos": PEDIDOS, **(extra or {})}
    if devolucoes is not None:
        permissoes["devolucoes"] = devolucoes
    u = await make_user(role=UserRole.USER, permissions=permissoes)
    u.stock_tags = list(tags)
    u.sales_teams = list(equipes)
    await db.commit()
    return u


async def test_a_cerca_da_lista_vai_sem_a_tag_e_com_a_equipe(db, make_user):
    thatcher = await _pessoa(db, make_user, EDITAR, equipes=(101, 102, 103))
    assert pedidos_consulta.faz_devolucao(thatcher) is True
    assert pedidos_consulta.tags_dos_pedidos(thatcher) is None
    cerca = await pedidos_consulta.cerca(db, thatcher)
    assert cerca is not None
    assert cerca["tags"] is None
    assert cerca["equipes"] == ["1", "2", "3"]
    assert cerca["situacoes"] is None
    # Sem a tag, as duas chaves que só valem junto com ela não vão.
    assert "sem_tag_nas_situacoes" not in cerca
    assert cerca["z_centro"] == {}

    # O ERP: `tags` None não corta pela tag; a equipe corta.
    cerca_erp = filtros._fence(cerca)
    linha = {
        "equipe": "1",
        "bling_situation": 6,
        "channel": "shopee",
        "bling_skus": [MALA],
        "skus": [MALA],
        "registros": (),
    }
    assert filtros.within(linha, cerca_erp) is True
    assert filtros.within({**linha, "equipe": ""}, cerca_erp) is False
    assert filtros.scoped_rows([linha], cerca_erp) == [linha]

    # Só "ver" (não faz a devolução): a tag de sempre e o Aguardando Devolução sem tag.
    ver = await _pessoa(db, make_user, VER, equipes=(101, 102, 103))
    assert set(pedidos_consulta.tags_dos_pedidos(ver)) == {"dv", "us"}
    cerca = await pedidos_consulta.cerca(db, ver)
    assert set(cerca["tags"]) == {"dv", "us"}
    assert cerca["sem_tag_nas_situacoes"] == [AGUARDANDO]
    assert filtros.within(linha, filtros._fence(cerca)) is False


async def test_numeros_na_cerca_solta_a_tag_e_segura_a_equipe(db, make_user, pedidos):
    thatcher = await _pessoa(db, make_user, EDITAR)
    esperado = ["400601", "400603", "400604"]  # a 400602 é de outra equipe
    assert await pedidos_consulta.numeros_na_cerca(db, thatcher, pedidos) == esperado
    assert (
        await pedidos_consulta.numeros_na_cerca(db, thatcher, pedidos, para_devolucao=True)
        == esperado
    )
    # O Corte da barra conta os mesmos pedidos (a tag não corta, a equipe sim).
    tags, lojas_dela = await pedido_cortes._cerca(db, thatcher)
    assert tags is None and lojas_dela is not None and len(lojas_dela) == 1

    # Sem equipe de vendas: todas as lojas, como no resto do DaVinci.
    sem_equipe = await _pessoa(db, make_user, EDITAR, equipes=())
    assert await pedidos_consulta.numeros_na_cerca(db, sem_equipe, pedidos) == pedidos

    # Só "ver": como antes (a mala fica fora; na coluna Devolução, só o Aguardando Devolução).
    ver = await _pessoa(db, make_user, VER)
    assert await pedidos_consulta.numeros_na_cerca(db, ver, pedidos) == ["400603"]
    assert await pedidos_consulta.numeros_na_cerca(db, ver, pedidos, para_devolucao=True) == [
        "400603",
        "400604",
    ]
    tags, _ = await pedido_cortes._cerca(db, ver)
    assert set(tags) == {"dv", "us"}
    # Sem a linha Devoluções: como antes.
    sem = await _pessoa(db, make_user, None)
    assert await pedidos_consulta.numeros_na_cerca(db, sem, pedidos) == ["400603"]


async def test_os_paineis_do_pedido_abrem_a_mala_para_quem_faz_a_devolucao(
    client, db, make_user, auth_as, pedidos, monkeypatch
):
    """O Alterar e as Situações (as rotas que mexem no pedido) passam pela mesma cerca."""

    async def _consultar(session, numero, **kw):
        return {"numero": numero, "alteracoes": []}

    async def _montar(session, numero, **kw):
        return {"numero": numero, "situacoes": []}

    monkeypatch.setattr(alteracoes_svc, "consultar", _consultar)
    monkeypatch.setattr(pedido_situacoes, "_montar", _montar)

    auth_as(await _pessoa(db, make_user, EDITAR))
    for rota in ("alteracoes", "situacoes"):
        r = await client.get(f"/api/pedidos-venda/400601/{rota}")
        assert r.status_code == 200, (rota, r.text)
        assert r.json()["numero"] == "400601"
        # A equipe continua cortando: o pedido de outra equipe é 404, como o inexistente.
        r = await client.get(f"/api/pedidos-venda/400602/{rota}")
        assert r.status_code == 404, (rota, r.text)
        assert r.json()["detail"]["code"] == "pedido_nao_encontrado"

    # Só "ver": a mala segue fora, como antes.
    auth_as(await _pessoa(db, make_user, VER))
    for rota in ("alteracoes", "situacoes"):
        assert (await client.get(f"/api/pedidos-venda/400601/{rota}")).status_code == 404
        assert (await client.get(f"/api/pedidos-venda/400603/{rota}")).status_code == 200


async def test_o_administrador_e_quem_nao_tem_tag_como_antes(db, make_user, pedidos):
    admin = await make_user(role=UserRole.ADMIN, permissions={"devolucoes": EDITAR})
    admin.stock_tags = ["dv"]
    await db.commit()
    assert pedidos_consulta.tags_dos_pedidos(admin) is None
    assert await pedidos_consulta.cerca(db, admin) is None
    assert await pedidos_consulta.numeros_na_cerca(db, admin, pedidos) == pedidos

    # Sem tag de estoque nenhuma: o 403 no_stock_tag de sempre (nem lê os pedidos dos grupos).
    sem_tag = await _pessoa(db, make_user, EDITAR, tags=())
    assert pedidos_consulta.faz_devolucao(sem_tag) is False
    with pytest.raises(HTTPException) as e:
        pedidos_consulta.tags_dos_pedidos(sem_tag)
    assert e.value.status_code == 403 and e.value.detail == {"code": "no_stock_tag"}
    # O Corte responde vazio para ela, como antes (nunca o 403).
    assert await pedido_cortes._cerca(db, sem_tag) is None

    # O gerente de etiquetas segue sem a cerca da tag.
    gerente = await _pessoa(
        db, make_user, None, extra={"controle_estoque_pedidos_todas_tags": True}
    )
    assert pedidos_consulta.tags_dos_pedidos(gerente) is None


async def test_o_estoque_segue_com_a_tag(client, db, make_user, auth_as, pedidos):
    """O Controle de Estoque (a etiqueta que o armazém imprime, a operação) não muda: a mala
    segue fora para ela, mesmo fazendo a devolução."""
    thatcher = await _pessoa(db, make_user, EDITAR, extra={"controle_estoque": ESTOQUE})
    assert pedidos_consulta.faz_devolucao(thatcher) is True
    assert set(estoque._tags_pedidos(thatcher, None)) == {"dv", "us"}
    assert await estoque._numeros_visiveis_operacao(db, thatcher, ["400601", "400603"]) == {
        "400603"
    }
    assert await estoque.pacotes_fora_da_cerca(db, thatcher, ["400601", "400603"]) == ["400601"]
    auth_as(thatcher)
    r = await client.get("/api/estoque/pedidos/400601/etiqueta")
    assert r.status_code == 403, r.text
    assert r.json()["detail"]["code"] == "pedido_de_outra_equipe"
    # O da tag dela passa a cerca (e para em "sem etiqueta").
    r = await client.get("/api/estoque/pedidos/400603/etiqueta")
    assert r.status_code == 404, r.text


async def test_a_lista_e_a_busca_pelo_nome_acham_o_pedido_fora_da_tag(
    client, db, make_user, auth_as, erp
):
    """Com o ERP de verdade (o exemplo de test_pedidos_consulta: 311299 da equipe 2, um kit .pi,
    com o comprador; 310854 da equipe 1, malas; os outros dois sem equipe)."""
    thatcher = await _pessoa(db, make_user, EDITAR, equipes=(101, 102))
    auth_as(thatcher)
    assert numeros(await client.post(LISTA, json={})) == [PI, MALAS]
    assert numeros(await client.post(LISTA, json={"q": "Comprador Inventado"})) == [PI]
    assert numeros(await client.post(LISTA, json={"q": "310854"})) == [MALAS]
    # A cerca que o navegador mandar continua não valendo.
    assert numeros(await client.post(LISTA, json={"cerca": None})) == [PI, MALAS]

    # Só a equipe 101: o pedido da equipe 2 fica fora, também na busca pelo nome.
    auth_as(await _pessoa(db, make_user, EDITAR, equipes=(101,)))
    assert numeros(await client.post(LISTA, json={})) == [MALAS]
    assert numeros(await client.post(LISTA, json={"q": "Comprador Inventado"})) == []

    # Só "ver": como antes (nenhum dos dois é da tag dv nem está em Aguardando Devolução).
    auth_as(await _pessoa(db, make_user, VER, equipes=(101, 102)))
    assert numeros(await client.post(LISTA, json={})) == []
    assert numeros(await client.post(LISTA, json={"q": "Comprador Inventado"})) == []
