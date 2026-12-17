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

Só dados FALSOS.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.erp_local import store_sales_filtros as filtros
from app.models import BlingOrder, StoreInfo, UserRole
from app.routers import chamados as chamados_router
from app.routers import estoque, pedido_cortes, pedido_logistica, pedido_situacoes
from app.services import pedido_alteracoes as alteracoes_svc
from app.services import pedido_situacao_manual as manual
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


async def _na_cerca(db, quem, numeros, **kw):
    return await pedidos_consulta.numeros_na_cerca(db, quem, numeros, **kw)


async def test_numeros_na_cerca_solta_a_tag_e_segura_a_equipe(db, make_user, pedidos):
    thatcher = await _pessoa(db, make_user, EDITAR)
    esperado = ["400601", "400603", "400604"]  # a 400602 é de outra equipe
    sem_tag = {"sem_tag_de_quem_devolve": True}
    assert await _na_cerca(db, thatcher, pedidos, **sem_tag) == esperado
    assert await _na_cerca(db, thatcher, pedidos, para_devolucao=True, **sem_tag) == esperado
    # Sem a chave (o padrão: as rotas que mexem no estoque ou na expedição do armazém), a tag de
    # sempre também para ela.
    assert await _na_cerca(db, thatcher, pedidos) == ["400603"]
    # O Corte da barra conta os mesmos pedidos (a tag não corta, a equipe sim).
    tags, lojas_dela = await pedido_cortes._cerca(db, thatcher)
    assert tags is None and lojas_dela is not None and len(lojas_dela) == 1

    # Sem equipe de vendas: todas as lojas, como no resto do DaVinci.
    sem_equipe = await _pessoa(db, make_user, EDITAR, equipes=())
    assert await _na_cerca(db, sem_equipe, pedidos, **sem_tag) == pedidos

    # Só "ver": como antes, com ou sem a chave (a mala fica fora; na coluna Devolução, só o
    # Aguardando Devolução).
    ver = await _pessoa(db, make_user, VER)
    for kw in ({}, sem_tag):
        assert await _na_cerca(db, ver, pedidos, **kw) == ["400603"]
        assert await _na_cerca(db, ver, pedidos, para_devolucao=True, **kw) == [
            "400603",
            "400604",
        ]
    tags, _ = await pedido_cortes._cerca(db, ver)
    assert set(tags) == {"dv", "us"}
    # Sem a linha Devoluções: como antes.
    sem = await _pessoa(db, make_user, None)
    assert await _na_cerca(db, sem, pedidos, **sem_tag) == ["400603"]


async def test_os_paineis_do_pedido_abrem_a_mala_para_quem_faz_a_devolucao(
    client, db, make_user, auth_as, pedidos, monkeypatch
):
    """Os painéis que leem o pedido (o Alterar e as Situações) passam pela cerca sem a tag."""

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
        # A equipe continua cortando: o pedido de outra equipe é 404, como o inexistente.
        r = await client.get(f"/api/pedidos-venda/400602/{rota}")
        assert r.status_code == 404, (rota, r.text)
        assert r.json()["detail"]["code"] == "pedido_nao_encontrado"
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
    Devolução e Status/Envio da lista, a Manutenção) vão sem a tag para quem faz a devolução; a
    equipe segue cortando; quem só tem Devoluções "ver" fica como antes."""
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

    for devolucoes, esperado in ((EDITAR, ["400601", "400603", "400604"]), (VER, ["400603"])):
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
        # A coluna Monitorar (os urgentes, só leitura).
        monitorar = {"grupos": [{"chave": "teste", "numeros": pedidos, "pedidos": 4}]}
        grupos = (await pedido_logistica._para_a_consulta(db, quem, monitorar))["grupos"]
        assert grupos[0]["numeros"] == esperado and grupos[0]["pedidos"] == len(esperado)


async def test_o_alterar_grava_na_mala_e_a_situacao_segue_com_a_tag(
    client, db, make_user, auth_as, pedidos, monkeypatch
):
    """O Alterar/Incluir/Tirar é o passo da devolução (o produto enviado errado se troca no pedido
    antes de salvar a devolução): passa a cerca sem a tag. A troca de situação do pedido (que pode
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
        r = await client.post(f"/api/pedidos-venda/400601/{rota}", json=corpo, headers=cabecalho)
        assert r.status_code == 409 and r.json()["detail"]["code"] == "teste_passou_a_cerca", rota
        r = await client.post(f"/api/pedidos-venda/400602/{rota}", json=corpo, headers=cabecalho)
        assert r.status_code == 404, (rota, r.text)
    assert chamadas == [
        ("trocar_produto", "400601"),
        ("incluir_produto", "400601"),
        ("tirar_produto", "400601"),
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
    sem a tag (`pedido_logistica._marketplaces_na_cerca`); a equipe segue cortando."""
    pedidos_da_rota: list[list[str]] = []

    async def _por_pedidos(body, session, user):
        pedidos_da_rota.append(sorted(body.numeros))
        return {"pedidos": {n: {"estado": "aberto", "pedido_bling": None} for n in body.numeros}}

    monkeypatch.setattr(chamados_router, "chamados_por_pedidos", _por_pedidos)
    mkt = {n: f"2612{n}" for n in ("400601", "400602", "400603", "400604")}
    corpo = {"pedidos": [{"numero": "", "marketplace": m} for m in mkt.values()]}
    colunas = {"pedidos": {"ocultas": [], "sem_layout": False}}
    estoque_ver = {"controle_estoque": ESTOQUE}

    thatcher = await _pessoa(db, make_user, EDITAR, extra=estoque_ver)
    thatcher.colunas_grupo = colunas
    await db.commit()
    aceitos, do_sistema, livre = await pedido_logistica._marketplaces_na_cerca(
        db, thatcher, sorted(mkt.values())
    )
    assert aceitos == [mkt["400601"], mkt["400603"], mkt["400604"]]
    assert do_sistema == {"400601", "400603", "400604"} and livre is False
    auth_as(thatcher)
    r = await client.post("/api/pedidos-venda/chamados", json=corpo)
    assert r.status_code == 200, r.text
    assert set(r.json()["pedidos"]) == {mkt["400601"], mkt["400603"], mkt["400604"]}
    # Pelo número do sistema, a mesma cerca.
    r = await client.post(
        "/api/pedidos-venda/chamados",
        json={"pedidos": [{"numero": "400601"}, {"numero": "400602"}]},
    )
    assert r.status_code == 200 and set(r.json()["pedidos"]) == {"400601", mkt["400601"]}

    # Só "ver": a tag de sempre (só a 400603, da tag dv).
    ver = await _pessoa(db, make_user, VER, extra=estoque_ver)
    ver.colunas_grupo = colunas
    await db.commit()
    aceitos, _, _ = await pedido_logistica._marketplaces_na_cerca(db, ver, sorted(mkt.values()))
    assert aceitos == [mkt["400603"]]
    auth_as(ver)
    r = await client.post("/api/pedidos-venda/chamados", json=corpo)
    assert r.status_code == 200 and set(r.json()["pedidos"]) == {mkt["400603"]}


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
