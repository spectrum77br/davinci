# ruff: noqa: F811 — `erp` é a fixture importada de tests/test_pedidos_consulta.
"""17/12/2026 (Eduardo: "mas ela está fazendo devolução, ela tem que ver para poder fazer os
processos"; a regra de sempre: "se marcar que é para ver é para ver", "não pode ter uma trava").

A thatcher (Devoluções "editar" e o Pedidos dos grupos, equipes 101/102/103) buscou o nome de um
cliente na Pedidos e não achou nada, nem pelo número: ela tem só a tag de estoque `dv` e os pedidos
do cliente são de mala (`cd`). Para quem FAZ a devolução pelos grupos
(`pedidos_consulta.faz_devolucao`) a tag do estoque deixa de cortar os PEDIDOS
(`pedidos_consulta.tags_dos_pedidos`): a cerca da lista que vai ao ERP, a busca, os painéis que
leem o pedido, as colunas da lista, o Corte e o Alterar/Incluir/Tirar produto (o passo da devolução;
`numeros_na_cerca` com `sem_tag_de_quem_devolve`). A equipe de vendas continua cortando. Quem só
tem Devoluções "ver", o administrador e o ESTOQUE (routers/estoque.py: a tag de sempre) ficam como
estavam, e também as rotas do pedido que mexem no estoque ou na expedição do armazém: a troca de
situação (POST .../situacao) e o Melhor Envio (a etiqueta com a DANFE, a compra, o Imprimir).

17/12/2026, à tarde (Eduardo: "ela faz envio mas hoje quando ela clica em digitação aparece o de
todos, tem que aparecer dai so o do estoque dela, mas quando ela vai fazer devolução fica igual ta
agora aparecendo todos"): para ela a tag VOLTA a cortar nas situações do envio
(`pedidos_consulta.SITUACOES_DO_ENVIO`: Em aberto e Em digitação) e segue sem cortar nas outras (Em
andamento, Entregue, Aguardando Devolução...): a lista, a busca, as contas, o Corte, as colunas, os
painéis e o Alterar. Situação que o DaVinci não conhece corta pela tag (o lado seguro).

Só dados FALSOS.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException

from app.erp_local import store_sales_filtros as filtros
from app.models import BlingOrder, Logistica, SituacaoBling, StoreInfo, UserRole
from app.routers import chamados as chamados_router
from app.routers import estoque, pedido_cortes, pedido_logistica, pedido_situacoes
from app.services import erp_acesso, pedidos_consulta
from app.services import pedido_alteracoes as alteracoes_svc
from app.services import pedido_cortes as cortes_svc
from app.services import pedido_situacao_manual as manual
from tests.test_pedidos_consulta import (  # noqa: F401
    MALAS,
    PI,
    V2,
    V3,
    erp,
    exemplo,
    numeros,
    para_o_erp,
)

AGUARDANDO, EM_ABERTO, EM_DIGITACAO = "83957", "6", "21"
EM_ANDAMENTO, ENTREGUE = "15", "83953"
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
    """Os pedidos de mala (cd) e os da tag dv, das duas equipes, no envio e depois dele."""
    loja_101, loja_102 = lojas
    db.add_all(
        [
            _pedido("400601", loja_101, EM_ANDAMENTO),  # mala, da equipe dela, já saiu
            _pedido("400602", loja_102, EM_ANDAMENTO),  # mala, de outra equipe
            _pedido("400603", loja_101, codigo=DO_DV),  # da tag dela, Em aberto
            _pedido("400604", loja_101, AGUARDANDO),  # mala, Aguardando Devolução (o 312675)
            _pedido("400605", loja_101, EM_ABERTO),  # mala no envio: a tag corta
            _pedido("400606", loja_101, EM_DIGITACAO),  # mala no envio: a tag corta
            _pedido("400607", loja_101, ENTREGUE),  # mala entregue
            _pedido("400608", loja_101, EM_DIGITACAO, codigo=DO_DV),  # da tag dela, Em digitação
        ]
    )
    await db.commit()
    return [f"40060{i}" for i in range(1, 9)]


# Quem faz a devolução, da equipe 101: os da tag dela em qualquer situação e, fora do envio, os de
# mala da equipe; nunca a mala no envio (400605, 400606) nem a de outra equipe (400602).
DELA = ["400601", "400603", "400604", "400607", "400608"]
SO_A_TAG = ["400603", "400608"]  # a tag de sempre (dv)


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


def test_as_situacoes_do_envio():
    """Em aberto, Em digitação e o 83965 (o Em digitação antigo)."""
    assert pedidos_consulta.SITUACOES_DO_ENVIO == ("6", "21", "83965")


def _linha(situacao: int | None, codigo: str = MALA, equipe: str = "1") -> dict:
    return {
        "equipe": equipe,
        "bling_situation": situacao,
        "channel": "shopee",
        "bling_skus": [codigo],
        "skus": [codigo],
        "registros": (),
    }


async def test_a_cerca_da_lista_corta_pela_tag_so_no_envio(db, make_user):
    # Uma situação do catálogo do Bling que o código não conhece: vale como as outras.
    db.add(SituacaoBling(id=990001, nome="Situação de teste", ativo=True))
    await db.commit()
    thatcher = await _pessoa(db, make_user, EDITAR, equipes=(101, 102, 103))
    assert pedidos_consulta.faz_devolucao(thatcher) is True
    tags, fora_do_envio = await pedidos_consulta.tags_dos_pedidos(db, thatcher)
    assert set(tags) == {"dv", "us"}
    cerca = await pedidos_consulta.cerca(db, thatcher)
    assert cerca is not None
    assert set(cerca["tags"]) == {"dv", "us"}
    assert cerca["equipes"] == ["1", "2", "3"]
    assert cerca["situacoes"] is None
    livres = cerca["sem_tag_nas_situacoes"]
    assert livres == fora_do_envio == sorted(livres)
    # As do envio ficam com a tag; as de depois (e as outras conhecidas), sem.
    assert not set(livres) & {"6", "21", "83965"}
    for s in ("15", "83953", AGUARDANDO, "9", "12", "83955", "83956", "83960", "84677", "545902"):
        assert s in livres, s
    assert "990001" in livres
    assert cerca["z_centro"] == {}

    # O ERP (store_sales_filtros._fence/within): a mala no envio fica fora; depois dele, entra.
    cerca_erp = filtros._fence(cerca)
    for situacao in (6, 21, 83965):
        assert filtros.within(_linha(situacao), cerca_erp) is False, situacao
        assert filtros.within(_linha(situacao, DO_DV), cerca_erp) is True, situacao
    for situacao in (15, 83953, 83957, 9, 990001):
        assert filtros.within(_linha(situacao), cerca_erp) is True, situacao
    # A situação que ninguém conhece e a venda ainda sem pedido no sistema: a tag corta.
    assert filtros.within(_linha(999999), cerca_erp) is False
    assert filtros.within(_linha(None), cerca_erp) is False
    # A equipe corta em todas.
    assert filtros.within(_linha(15, equipe=""), cerca_erp) is False
    assert filtros.scoped_rows([_linha(6), _linha(15)], cerca_erp) == [_linha(15)]

    # Só "ver" (não faz a devolução): a tag de sempre e o Aguardando Devolução sem tag.
    ver = await _pessoa(db, make_user, VER, equipes=(101, 102, 103))
    assert await pedidos_consulta.tags_dos_pedidos(db, ver) == (["dv", "us"], [])
    cerca = await pedidos_consulta.cerca(db, ver)
    assert set(cerca["tags"]) == {"dv", "us"}
    assert cerca["sem_tag_nas_situacoes"] == [AGUARDANDO]
    assert filtros.within(_linha(15), filtros._fence(cerca)) is False


async def test_o_armazem_travado_que_devolve(db, make_user, monkeypatch):
    """Quem também é do armazém travado (lê só Em aberto, Em digitação e Em andamento): sem a tag
    só no Em andamento; as situações do armazém continuam cortando."""
    monkeypatch.setattr(erp_acesso, "situacoes_do_armazem", lambda user: (6, 21, 15))
    thatcher = await _pessoa(db, make_user, EDITAR)
    cerca = await pedidos_consulta.cerca(db, thatcher)
    assert cerca["situacoes"] == ["6", "21", "15"]
    assert cerca["sem_tag_nas_situacoes"] == ["15"]
    cerca_erp = filtros._fence(cerca)
    assert filtros.within(_linha(15), cerca_erp) is True
    assert filtros.within(_linha(21), cerca_erp) is False
    assert filtros.within(_linha(83957), cerca_erp) is False


async def _na_cerca(db, quem, numeros, **kw):
    return await pedidos_consulta.numeros_na_cerca(db, quem, numeros, **kw)


async def test_numeros_na_cerca_corta_a_tag_so_no_envio(db, make_user, pedidos):
    thatcher = await _pessoa(db, make_user, EDITAR)
    sem_tag = {"sem_tag_de_quem_devolve": True}
    assert await _na_cerca(db, thatcher, pedidos, **sem_tag) == DELA
    assert await _na_cerca(db, thatcher, pedidos, para_devolucao=True, **sem_tag) == DELA
    # A mala no envio, sozinha, também fica fora (o Alterar responde 404).
    assert await _na_cerca(db, thatcher, ["400605", "400606"], **sem_tag) == []
    # Sem a chave (o padrão: as rotas que mexem no estoque ou na expedição do armazém), a tag de
    # sempre também para ela.
    assert await _na_cerca(db, thatcher, pedidos) == SO_A_TAG
    # O Corte da barra: a tag e as situações em que ela não corta (nenhuma do envio).
    tags, lojas_dela, livres = await pedido_cortes._cerca(db, thatcher)
    assert set(tags) == {"dv", "us"} and lojas_dela is not None and len(lojas_dela) == 1
    assert EM_ANDAMENTO in livres and not livres & set(pedidos_consulta.SITUACOES_DO_ENVIO)

    # Sem equipe de vendas: todas as lojas, como no resto do DaVinci (a mala no envio segue fora).
    sem_equipe = await _pessoa(db, make_user, EDITAR, equipes=())
    assert await _na_cerca(db, sem_equipe, pedidos, **sem_tag) == sorted([*DELA, "400602"])

    # Só "ver": como antes, com ou sem a chave (a mala fica fora; na coluna Devolução, só o
    # Aguardando Devolução).
    ver = await _pessoa(db, make_user, VER)
    for kw in ({}, sem_tag):
        assert await _na_cerca(db, ver, pedidos, **kw) == SO_A_TAG
        assert await _na_cerca(db, ver, pedidos, para_devolucao=True, **kw) == [
            "400603",
            "400604",
            "400608",
        ]
    tags, _, livres = await pedido_cortes._cerca(db, ver)
    assert set(tags) == {"dv", "us"} and livres == frozenset()
    # Sem a linha Devoluções: como antes.
    sem = await _pessoa(db, make_user, None)
    assert await _na_cerca(db, sem, pedidos, **sem_tag) == SO_A_TAG


async def test_o_corte_conta_so_os_da_tag_dela(client, db, make_user, auth_as, pedidos):
    """O Corte (só Em aberto e Em digitação) conta, para ela, os mesmos pedidos da lista: só os da
    tag dela."""
    cortes_svc.esquecer()
    thatcher = await _pessoa(db, make_user, EDITAR)
    thatcher.colunas_grupo = {"pedidos": {"ocultas": [], "sem_layout": False}}
    await db.commit()
    auth_as(thatcher)
    r = await client.get("/api/pedidos-venda/cortes")
    cortes_svc.esquecer()
    assert r.status_code == 200, r.text
    corte = r.json()
    contados = [n for d in corte["dias"] for n in d["numeros"]] + corte["sem_corte"]["numeros"]
    assert sorted(contados) == SO_A_TAG


def test_o_corte_segue_a_situacao_sem_tag():
    """Se a lista das situações do envio mudar, o Corte acompanha: na situação sem tag, só a
    loja."""
    hoje = datetime(2026, 12, 17, tzinfo=UTC)
    mala = cortes_svc.Pedido(
        numero="400701", situacao="21", dia=None, itens=(("L1", frozenset({"cd"})),)
    )
    leitura = cortes_svc.Leitura(lido_em=hoje, hoje=hoje.date(), pedidos=(mala,))
    fora = cortes_svc.para_a_pessoa(leitura, ["dv"], {"L1"})
    assert fora["sem_corte"]["numeros"] == []
    dentro = cortes_svc.para_a_pessoa(leitura, ["dv"], {"L1"}, sem_tag={"21"})
    assert dentro["sem_corte"]["numeros"] == ["400701"]
    # A loja segue cortando.
    assert cortes_svc.para_a_pessoa(leitura, ["dv"], {"L2"}, sem_tag={"21"})["sem_corte"] == {
        "pedidos": 0,
        "numeros": [],
    }


async def test_os_paineis_do_pedido_abrem_a_mala_para_quem_faz_a_devolucao(
    client, db, make_user, auth_as, pedidos, monkeypatch
):
    """Os painéis que leem o pedido (o Alterar e as Situações) passam pela cerca sem a tag fora do
    envio; a mala no envio (Em aberto, Em digitação) é 404 para ela, como a de outra equipe."""

    async def _consultar(session, numero, **kw):
        return {"numero": numero, "alteracoes": []}

    async def _montar(session, numero, **kw):
        return {"numero": numero, "situacoes": [], "pode_mudar": kw["pode"], "motivo": None}

    monkeypatch.setattr(alteracoes_svc, "consultar", _consultar)
    monkeypatch.setattr(pedido_situacoes, "_montar", _montar)

    auth_as(await _pessoa(db, make_user, EDITAR))
    for rota in ("alteracoes", "situacoes"):
        r = await client.get(f"/api/pedidos-venda/400601/{rota}")
        assert r.status_code == 200, (rota, r.text)
        assert r.json()["numero"] == "400601"
        # A equipe continua cortando: o pedido de outra equipe é 404, como o inexistente; e a
        # tag, no envio.
        for fora in ("400602", "400605", "400606"):
            r = await client.get(f"/api/pedidos-venda/{fora}/{rota}")
            assert r.status_code == 404, (rota, fora, r.text)
            assert r.json()["detail"]["code"] == "pedido_nao_encontrado"
        r = await client.get(f"/api/pedidos-venda/400604/{rota}")
        assert r.status_code == 200, (rota, r.text)
    # As Situações da mala: ela vê, mas o Mudar situação vem fechado, com a frase; o da tag dela,
    # aberto como antes.
    r = await client.get("/api/pedidos-venda/400601/situacoes")
    assert r.json()["pode_mudar"] is False
    assert r.json()["motivo"] == pedido_situacoes._FORA_DA_TAG
    r = await client.get("/api/pedidos-venda/400603/situacoes")
    assert r.json()["pode_mudar"] is True and r.json()["motivo"] is None

    # Só "ver": a mala segue fora, como antes.
    auth_as(await _pessoa(db, make_user, VER))
    for rota in ("alteracoes", "situacoes"):
        assert (await client.get(f"/api/pedidos-venda/400601/{rota}")).status_code == 404
        assert (await client.get(f"/api/pedidos-venda/400603/{rota}")).status_code == 200


async def test_as_leituras_do_pedido_soltam_a_tag(
    client, db, make_user, auth_as, pedidos, monkeypatch
):
    """As rotas que só leem o pedido (o painel do resumo, a ficha do Atendimento, as colunas
    Devolução e Status/Envio da lista, a Manutenção) vão sem a tag fora do envio para quem faz a
    devolução; a equipe segue cortando; quem só tem Devoluções "ver" fica como antes."""
    from app.models import Devolution
    from app.routers import pedido_expedicao, pedido_manutencao
    from app.services.atendimento import ficha_pedido

    vistos: dict[str, list[str]] = {}

    async def _etiquetas(session, numeros):
        vistos["expedicao"] = sorted(numeros)
        return {}

    async def _casos(session, numeros):
        vistos["logistica"] = sorted(numeros)
        return {}

    async def _ler(rota, params):
        return {"bling_number": params["number"], "produtos": []}

    monkeypatch.setattr(pedido_expedicao, "_etiquetas", _etiquetas)
    monkeypatch.setattr(pedido_logistica, "_casos", _casos)
    monkeypatch.setattr(pedidos_consulta, "_ler", _ler)
    linhas = [Devolution(pedido_bling=n) for n in pedidos]
    perguntou_ao_erp: list[str] = []

    async def _lista_do_erp(session, user, numeros):
        # A lista no ERP de acordo com o DaVinci (deixa todos): quem corta é a cerca da célula.
        perguntou_ao_erp.append(user.email)
        return set(numeros)

    monkeypatch.setattr(pedidos_consulta, "numeros_da_lista_do_erp", _lista_do_erp)

    for devolucoes, esperado in ((EDITAR, DELA), (VER, SO_A_TAG)):
        quem = await _pessoa(db, make_user, devolucoes, extra={"controle_estoque": ESTOQUE})
        auth_as(quem)
        vistos.clear()
        r = await client.post("/api/pedidos-venda/expedicao", json={"numeros": pedidos})
        assert r.status_code == 200, r.text
        # A coluna Devolução: com "ver", o Aguardando Devolução da equipe também (como antes).
        com_devolucao = sorted({*esperado, "400604"})
        assert vistos["expedicao"] == com_devolucao, devolucoes
        r = await client.post("/api/pedidos-venda/logistica", json={"numeros": pedidos})
        assert r.status_code == 200, r.text
        assert vistos["logistica"] == esperado, devolucoes
        for numero in pedidos:
            r = await client.get(
                "/api/pedidos-consulta/resumo",
                params={"channel": "shopee", "store": "loja", "number": numero},
            )
            assert r.status_code == (200 if numero in esperado else 404), (numero, r.text)
            assert await ficha_pedido._pode_nos_produtos(db, quem, numero) is (numero in esperado)
        dentro = await pedido_manutencao._na_cerca(db, quem, linhas)
        assert [d.pedido_bling for d in dentro] == esperado, devolucoes
        # A coluna Monitorar (os urgentes, só leitura). 17/12/2026 (revisão da junção): a cerca de
        # quem devolve depende da situação, e a situação é a da lista dela (no ERP); quem só vê
        # não pergunta ao ERP.
        monitorar = {"grupos": [{"chave": "teste", "numeros": pedidos, "pedidos": 8}]}
        perguntou_ao_erp.clear()
        grupos = (await pedido_logistica._para_a_consulta(db, quem, monitorar))["grupos"]
        assert grupos[0]["numeros"] == esperado and grupos[0]["pedidos"] == len(esperado)
        assert perguntou_ao_erp == ([quem.email] if devolucoes is EDITAR else [])


async def test_o_alterar_grava_na_mala_e_a_situacao_segue_com_a_tag(
    client, db, make_user, auth_as, pedidos, monkeypatch
):
    """O Alterar/Incluir/Tirar é o passo da devolução (o produto enviado errado se troca no pedido
    antes de salvar a devolução): passa a cerca sem a tag fora do envio (o Aguardando Devolução, o
    Em andamento); na mala Em digitação, 404. A troca de situação do pedido (que pode
    Lançar/Estornar o estoque do armazém) segue com a tag: 404 na mala, como antes."""
    chamadas: list[tuple[str, str]] = []

    def _recusa(nome):
        async def _servico(session, *, numero, **kw):
            chamadas.append((nome, numero))
            raise alteracoes_svc.AlteracaoRecusada("teste_passou_a_cerca", "ok", status=409)

        return _servico

    for nome in ("trocar_produto", "incluir_produto", "tirar_produto"):
        monkeypatch.setattr(alteracoes_svc, nome, _recusa(nome))

    async def _centro(session, user, sku):
        return None

    from app.routers import pedido_alteracoes as alteracoes_router

    monkeypatch.setattr(alteracoes_router, "_exigir_centro", _centro)

    async def _mudar(session, *, numero, **kw):
        chamadas.append(("situacao", numero))
        raise manual.MudancaRecusada("destino_invalido")

    monkeypatch.setattr(manual, "mudar", _mudar)

    cabecalho = {"Idempotency-Key": "chave-da-tela-1712"}
    corpos = {
        "trocar-produto": {"sku_antes": MALA, "sku_depois": "dg054.cd"},
        "incluir-produto": {"sku": "dg054.cd"},
        "tirar-produto": {"sku": MALA},
    }
    auth_as(await _pessoa(db, make_user, EDITAR))
    for rota, corpo in corpos.items():
        for numero in ("400601", "400604"):
            r = await client.post(
                f"/api/pedidos-venda/{numero}/{rota}", json=corpo, headers=cabecalho
            )
            assert r.status_code == 409, (rota, numero, r.text)
            assert r.json()["detail"]["code"] == "teste_passou_a_cerca", (rota, numero)
        for numero in ("400602", "400605", "400606"):
            r = await client.post(
                f"/api/pedidos-venda/{numero}/{rota}", json=corpo, headers=cabecalho
            )
            assert r.status_code == 404, (rota, numero, r.text)
    assert chamadas == [
        ("trocar_produto", "400601"),
        ("trocar_produto", "400604"),
        ("incluir_produto", "400601"),
        ("incluir_produto", "400604"),
        ("tirar_produto", "400601"),
        ("tirar_produto", "400604"),
    ]

    chamadas.clear()
    situacao = {"de": 6, "para": 9}
    r = await client.post("/api/pedidos-venda/400601/situacao", json=situacao)
    assert r.status_code == 404, r.text
    assert r.json()["detail"]["code"] == "pedido_nao_encontrado"
    # O da tag dela passa a cerca (e chega ao serviço).
    r = await client.post("/api/pedidos-venda/400603/situacao", json=situacao)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "destino_invalido", r.text
    assert chamadas == [("situacao", "400603")]

    # Só "ver": o Alterar da mala segue 404, como antes.
    auth_as(await _pessoa(db, make_user, VER))
    r = await client.post(
        "/api/pedidos-venda/400601/trocar-produto", json=corpos["trocar-produto"], headers=cabecalho
    )
    assert r.status_code == 404, r.text


async def test_o_melhor_envio_segue_com_a_tag(client, db, make_user, auth_as, pedidos):
    """A etiqueta com a DANFE, a compra e o Imprimir do envio próprio são da expedição do armazém,
    como o Imprimir da lista (`pacotes_fora_da_cerca`): na mala, 404 também para quem faz a
    devolução; o pedido da tag dela passa a cerca (e para adiante, sem envio nem etiqueta)."""
    me = {"view": True, "edit": True, "delete": False}
    thatcher = await _pessoa(
        db,
        make_user,
        EDITAR,
        extra={"melhor_envio": me, "melhor_envio_comprar": {"view": True, "edit": True}},
    )
    assert pedidos_consulta.faz_devolucao(thatcher) is True
    auth_as(thatcher)
    base = "/api/pedidos-venda/melhor-envio"
    for metodo, rota, corpo in (
        ("GET", "400601", None),
        ("GET", "400601/etiqueta", None),
        ("POST", "400601/comprar", {"valor": "10.00"}),
        ("POST", "400601/imprimir", None),
    ):
        r = await client.request(metodo, f"{base}/{rota}", json=corpo)
        assert r.status_code == 404, (rota, r.text)
        assert r.json()["detail"]["code"] == "pedido_nao_encontrado", rota
    r = await client.get(f"{base}/400603/etiqueta")
    assert r.status_code == 404 and r.json()["detail"]["code"] == "nf_etiqueta_nao_encontrada"
    r = await client.post(f"{base}/400603/imprimir")
    assert r.status_code == 404 and r.json()["detail"]["code"] == "envio_nao_encontrado"


async def test_a_coluna_chamado_pelo_numero_da_plataforma(
    client, db, make_user, auth_as, pedidos, monkeypatch
):
    """A coluna Chamado da lista só lê: o pedido só com o nº da plataforma entra pela mesma cerca
    (`pedido_logistica._marketplaces_na_cerca`: a tag só no envio); a equipe segue cortando."""
    pedidos_da_rota: list[list[str]] = []

    async def _por_pedidos(body, session, user):
        pedidos_da_rota.append(sorted(body.numeros))
        return {"pedidos": {n: {"estado": "aberto", "pedido_bling": None} for n in body.numeros}}

    monkeypatch.setattr(chamados_router, "chamados_por_pedidos", _por_pedidos)
    mkt = {n: f"2612{n}" for n in pedidos}
    corpo = {"pedidos": [{"numero": "", "marketplace": m} for m in mkt.values()]}
    colunas = {"pedidos": {"ocultas": [], "sem_layout": False}}
    estoque_ver = {"controle_estoque": ESTOQUE}

    thatcher = await _pessoa(db, make_user, EDITAR, extra=estoque_ver)
    thatcher.colunas_grupo = colunas
    await db.commit()
    aceitos, do_sistema, livre = await pedido_logistica._marketplaces_na_cerca(
        db, thatcher, sorted(mkt.values())
    )
    assert aceitos == [mkt[n] for n in DELA]
    assert do_sistema == set(DELA) and livre is False
    auth_as(thatcher)
    r = await client.post("/api/pedidos-venda/chamados", json=corpo)
    assert r.status_code == 200, r.text
    assert set(r.json()["pedidos"]) == {mkt[n] for n in DELA}
    # Pelo número do sistema, a mesma cerca (a mala Em digitação fica fora).
    r = await client.post(
        "/api/pedidos-venda/chamados",
        json={"pedidos": [{"numero": n} for n in ("400601", "400602", "400606")]},
    )
    assert r.status_code == 200 and set(r.json()["pedidos"]) == {"400601", mkt["400601"]}

    # Só "ver": a tag de sempre (só as da tag dv).
    ver = await _pessoa(db, make_user, VER, extra=estoque_ver)
    ver.colunas_grupo = colunas
    await db.commit()
    aceitos, _, _ = await pedido_logistica._marketplaces_na_cerca(db, ver, sorted(mkt.values()))
    assert aceitos == [mkt[n] for n in SO_A_TAG]
    auth_as(ver)
    r = await client.post("/api/pedidos-venda/chamados", json=corpo)
    assert r.status_code == 200 and set(r.json()["pedidos"]) == {mkt[n] for n in SO_A_TAG}


async def test_o_administrador_e_quem_nao_tem_tag_como_antes(db, make_user, pedidos):
    admin = await make_user(role=UserRole.ADMIN, permissions={"devolucoes": EDITAR})
    admin.stock_tags = ["dv"]
    await db.commit()
    assert await pedidos_consulta.tags_dos_pedidos(db, admin) == (None, [])
    assert await pedidos_consulta.situacoes_fora_do_envio(db, admin) == []
    assert await pedidos_consulta.cerca(db, admin) is None
    assert await pedidos_consulta.numeros_na_cerca(db, admin, pedidos) == pedidos

    # Sem tag de estoque nenhuma: o 403 no_stock_tag de sempre (nem lê os pedidos dos grupos).
    sem_tag = await _pessoa(db, make_user, EDITAR, tags=())
    assert pedidos_consulta.faz_devolucao(sem_tag) is False
    with pytest.raises(HTTPException) as e:
        await pedidos_consulta.tags_dos_pedidos(db, sem_tag)
    assert e.value.status_code == 403 and e.value.detail == {"code": "no_stock_tag"}
    # O Corte responde vazio para ela, como antes (nunca o 403).
    assert await pedido_cortes._cerca(db, sem_tag) is None

    # O gerente de etiquetas segue sem a cerca da tag.
    gerente = await _pessoa(
        db, make_user, None, extra={"controle_estoque_pedidos_todas_tags": True}
    )
    assert await pedidos_consulta.tags_dos_pedidos(db, gerente) == (None, [])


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


# As vendas que o ERP do exemplo ganha aqui (a equipe 1 é a loja marquezini, a 2 a vortan): o nº
# da plataforma, o nº do pedido no sistema, a situação, o código e o comprador.
CLIENTE = "Cliente Inventado Mala"
VENDAS = {
    "DV_6": ("2000016301250701", "400701", "6", DO_DV, None),
    "DV_21": ("2000016301250702", "400702", "21", DO_DV, None),
    "DV_15": ("2000016301250703", "400703", "15", DO_DV, None),
    "DV_AGUARDANDO": ("2000016301250704", "400704", AGUARDANDO, DO_DV, None),
    "MALA_6": ("2000016301250705", "400705", "6", "b007.20", CLIENTE),
    "MALA_21": ("2000016301250706", "400706", "21", "b007.20", CLIENTE),
    "MALA_15": ("2000016301250707", "400707", "15", "b007.20", CLIENTE),
    "MALA_ENTREGUE": ("2000016301250708", "400708", ENTREGUE, "b007.20", None),
    "MALA_AGUARDANDO": ("2000016301250709", "400709", AGUARDANDO, "b007.20", None),
    "MALA_DESCONHECIDA": ("2000016301250710", "400710", "999001", "b007.20", None),
}
VENDA_DA_EQUIPE_2 = ("261130KQCTT711", "400711", "15", "b007.20")


@pytest.fixture
def erp_do_envio(erp):
    """O ERP de verdade do exemplo de test_pedidos_consulta, com as vendas da equipe 1 (marquezini)
    no envio e depois dele, e uma mala Em andamento da equipe 2 (vortan)."""
    e = exemplo
    for i, (externo, numero, situacao, codigo, cliente) in enumerate(VENDAS.values()):
        e.sale(
            erp,
            "ml",
            e.MARQUEZINI,
            externo,
            "paid",
            [(codigo, 1)],
            created=f"2026-12-0{1 + i % 9}T1{i % 10}:00:00+00:00",
        )
        e.mirror(erp, externo, numero, situacao)
        if cliente:
            e.buyer(erp, "ml", e.MARQUEZINI, externo, cliente, "01310100")
    externo, numero, situacao, codigo = VENDA_DA_EQUIPE_2
    e.sale(erp, "shopee", e.VORTAN, externo, "READY_TO_SHIP", [(codigo, 1)])
    e.mirror(erp, externo, numero, situacao)
    filtros.forget()
    return erp


def _externos(*nomes: str) -> set[str]:
    return {VENDAS[n][0] for n in nomes}


# O que ela (equipe 1, tag dv) vê: os dela em qualquer situação e, fora do envio, os de mala da
# equipe (com o 310854 do exemplo, Atendido). Nunca a mala Em aberto/Em digitação, nem a de
# situação que ninguém conhece (a tag corta), nem as de outra equipe.
VE_A_THATCHER = {
    MALAS,
    *_externos(
        "DV_6", "DV_21", "DV_15", "DV_AGUARDANDO", "MALA_15", "MALA_ENTREGUE", "MALA_AGUARDANDO"
    ),
}


async def test_a_lista_e_a_busca_cortam_a_tag_so_no_envio(
    client, db, make_user, auth_as, erp_do_envio
):
    """Com o ERP de verdade: a lista, a busca pelo nome e pelo número, o total, as contas e o menu
    Situação da pessoa que faz a devolução. Em aberto e Em digitação: só os da tag dela; nas outras
    situações, os da equipe."""
    thatcher = await _pessoa(db, make_user, EDITAR, equipes=(101,))
    auth_as(thatcher)
    r = await client.post(LISTA, json={})
    assert set(numeros(r)) == VE_A_THATCHER
    dados = r.json()
    assert dados["total"] == len(VE_A_THATCHER)
    assert sum(dados["contagens"]["previsao"].values()) == len(VE_A_THATCHER)
    # 18/12/2026 (a thatcher sem Em digitação no menu): o menu Situação traz as situações da lista
    # inteira, as mesmas do administrador (só nomes), não só as dos pedidos que ela vê agora.
    with erp_do_envio.connection() as banco:
        do_admin = filtros.lista(banco, {})["opcoes"]["situacoes"]
    assert dados["opcoes"]["situacoes"] == do_admin
    # Também a situação que ninguém conhece, só com o número (a mala nela segue fora: a tag corta).
    assert {s["id"] for s in do_admin} == {6, 21, 15, 83953, 83957, 9, 999001}
    # O filtro Situação "Em digitação": só a dela; "Em andamento": a dela e a mala.
    r = await client.post(LISTA, json={"situacoes": ["21"]})
    assert set(numeros(r)) == _externos("DV_21") and r.json()["total"] == 1
    r = await client.post(LISTA, json={"situacoes": ["6"]})
    assert set(numeros(r)) == _externos("DV_6")
    r = await client.post(LISTA, json={"situacoes": ["15"]})
    assert set(numeros(r)) == _externos("DV_15", "MALA_15")
    # O nome do cliente: só a venda que já saiu, não as no envio.
    r = await client.post(LISTA, json={"q": CLIENTE})
    assert set(numeros(r)) == _externos("MALA_15") and r.json()["total"] == 1
    # O número inteiro: a mala Em digitação não aparece; a em Aguardando Devolução, sim.
    for nome, acha in (("MALA_21", False), ("MALA_6", False), ("MALA_AGUARDANDO", True)):
        for busca in VENDAS[nome][:2]:
            r = await client.post(LISTA, json={"q": busca})
            esperado = _externos(nome) if acha else set()
            assert set(numeros(r)) == esperado, (nome, busca)
            assert r.json()["total"] == len(esperado)
    # A cerca que o navegador mandar continua não valendo.
    assert set(numeros(await client.post(LISTA, json={"cerca": None}))) == (VE_A_THATCHER)

    # Sem equipe de vendas: as lojas todas, com a mesma regra da tag (a mala Em andamento da
    # equipe 2 entra; o kit .pi Em aberto da equipe 2 e as vendas sem pedido no sistema, não).
    auth_as(await _pessoa(db, make_user, EDITAR, equipes=()))
    vistos = set(numeros(await client.post(LISTA, json={})))
    assert vistos == VE_A_THATCHER | {VENDA_DA_EQUIPE_2[0]}
    assert not vistos & {PI, V2, V3}

    # Só "ver": como antes (só os da tag dv e o Aguardando Devolução da equipe).
    auth_as(await _pessoa(db, make_user, VER, equipes=(101,)))
    assert set(numeros(await client.post(LISTA, json={}))) == _externos(
        "DV_6", "DV_21", "DV_15", "DV_AGUARDANDO", "MALA_AGUARDANDO"
    )
    assert numeros(await client.post(LISTA, json={"q": CLIENTE})) == []


async def test_a_busca_pelo_nome_acha_o_pedido_fora_da_tag(client, db, make_user, auth_as, erp):
    """O exemplo de test_pedidos_consulta (311299 da equipe 2, um kit .pi Em aberto, com o
    comprador; 310854 da equipe 1, malas, Atendido): o Atendido de outra tag aparece; o Em aberto
    de outra tag, não (nem pelo nome do comprador)."""
    thatcher = await _pessoa(db, make_user, EDITAR, equipes=(101, 102))
    auth_as(thatcher)
    assert numeros(await client.post(LISTA, json={})) == [MALAS]
    assert numeros(await client.post(LISTA, json={"q": "310854"})) == [MALAS]
    assert numeros(await client.post(LISTA, json={"q": "Comprador Inventado"})) == []
    assert numeros(await client.post(LISTA, json={"q": "311299"})) == []

    # Só a equipe 2: o 310854 (equipe 1) fica fora.
    auth_as(await _pessoa(db, make_user, EDITAR, equipes=(102,)))
    assert numeros(await client.post(LISTA, json={})) == []

    # Só "ver": como antes (nenhum dos dois é da tag dv nem está em Aguardando Devolução).
    auth_as(await _pessoa(db, make_user, VER, equipes=(101, 102)))
    assert numeros(await client.post(LISTA, json={})) == []
    assert numeros(await client.post(LISTA, json={"q": "Comprador Inventado"})) == []


URGENTES = "/api/pedidos-venda/logistica/urgentes"


def _correios(corpo: dict) -> list[str]:
    return {o["chave"]: o.get("numeros") for o in corpo["envio"]["opcoes"]}.get("correios") or []


async def test_os_urgentes_de_quem_devolve_seguem_a_situacao_da_lista_do_erp(
    client, db, make_user, auth_as, erp, lojas, para_o_erp, monkeypatch
):
    """17/12/2026 (revisão da junção com o 61774f063): para quem faz a devolução pelos grupos a
    cerca depende da situação (a tag corta só no envio), como a do armazém. O Monitorar e o Envio
    dela (os números vão ao navegador) seguem, então, a situação da LISTA dela (o espelho do ERP),
    não a de `bling_orders.situacao` do DaVinci: o 310854 (mala, equipe 1) Em digitação no ERP e
    já Em andamento no DaVinci não está na lista dela, e o número não vai ao navegador nem conta.
    Com os espelhos de acordo (Em andamento no ERP), vai. O ERP fora do ar: 503, nunca os números
    sem a cerca; quem só vê a devolução (a tag corta em todas) segue sem perguntar ao ERP."""
    loja_101, _ = lojas
    exemplo.mirror(erp, MALAS, "310854", EM_DIGITACAO)
    filtros.forget()
    db.add_all(
        [
            _pedido("310854", loja_101, EM_ANDAMENTO, numeroloja=MALAS),
            Logistica(
                pedido_bling="310854",
                pedido_marketplace=MALAS,
                plataforma="Shopee",
                conta="kfa",
                status_bling="Problemas",
                envio_tipo="90006 · Correios",
                envio_flex=False,
                meli_status={"order_status": "SHIPPED"},
            ),
        ]
    )
    await db.commit()
    pedido_logistica.esquecer_urgentes()

    thatcher = await _pessoa(db, make_user, EDITAR, equipes=(101,), tags=("dv", "us"))
    assert (await pedidos_consulta.tags_dos_pedidos(db, thatcher))[1]
    auth_as(thatcher)
    assert numeros(await client.post(LISTA, json={})) == []  # a lista dela não o mostra
    r = await client.get(URGENTES)
    assert r.status_code == 200, r.text
    assert "310854" not in _correios(r.json())
    assert all("310854" not in g["numeros"] for g in r.json()["grupos"])
    perguntas = [c for c in para_o_erp if "numeros_da_cerca" in c]
    assert perguntas and perguntas[-1]["numeros_da_cerca"] == ["310854"]

    # Os espelhos de acordo: a lista mostra a venda e o número vai.
    exemplo.mirror(erp, MALAS, "310854", EM_ANDAMENTO)
    filtros.forget()
    assert numeros(await client.post(LISTA, json={})) == [MALAS]
    assert _correios((await client.get(URGENTES)).json()) == ["310854"]

    # O ERP fora do ar: ela não recebe os números (503, como a lista e o armazém).
    def fora(_request):
        raise httpx.ConnectError("sem rede")

    monkeypatch.setattr(pedidos_consulta, "_TRANSPORTE_ERP", httpx.MockTransport(fora))
    r = await client.get(URGENTES)
    assert r.status_code == 503 and r.json()["detail"]["code"] == "pedidos_indisponiveis"
    # Só "ver" a devolução: a tag corta em todas as situações, a cerca é a da célula, sem o ERP.
    so_ve = await _pessoa(db, make_user, VER, equipes=(101,), tags=("dv", "us"))
    assert (await pedidos_consulta.tags_dos_pedidos(db, so_ve))[1] == []
    auth_as(so_ve)
    r = await client.get(URGENTES)
    assert r.status_code == 200, r.text
    assert _correios(r.json()) == []
