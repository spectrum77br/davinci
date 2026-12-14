"""Pedidos › Pedidos: a coluna Devolução (M-836, parte D) e as peças no painel "Situações do
pedido N" (M-837, parte E) — o lado do servidor.

D: a leitura da expedição diz `pode_iniciar` (quem abre a janela e pode mudar a situação) e, por
pedido, `devolucao_em` (quando a devolução por peça foi salva). E: o GET das situações devolve as
peças gravadas pela parte B com os destinos de cada uma; o POST grava UMA peça (ou as peças da
janela) pelo serviço da B; sair de Aguardando Devolução, ou levar o pedido com peças a uma situação
de peça, só pela janela. Usa a cena da parte B (os 4 pedidos reais do texto; Estoque e Bling de
mentira: nada sai para fora).
"""

# ruff: noqa: F811 — as fixtures da cena da parte B entram por import e voltam como parâmetro
from __future__ import annotations

import json

import pytest
import pytest_asyncio
from sqlalchemy import select, update

from app.models import BlingOrder, Devolution, PedidoTransicao, SituacaoBling
from app.services import devolucao_pecas as dp
from app.services import pedido_alteracoes
from app.services import pedido_situacao_manual as manual
from tests.test_devolucao_pecas_m834 import (  # noqa: F401 — as fixtures da cena da parte B
    AMAZON,
    ML_NAO_CHEGOU,
    SHOPEE,
    _chaves,
    _corpo_shopee,
    _get,
    _historico,
    _linhas,
    _login,
    _salvar,
    _situacao,
    cena,
    visao,
)

pytestmark = pytest.mark.asyncio
EXPEDICAO = "/api/pedidos-venda/expedicao"
SITUACOES = "/api/pedidos-venda/{n}/situacoes"
SITUACAO = "/api/pedidos-venda/{n}/situacao"

# Cadastros › Pedidos › Transições (as ativas que o exemplo usa; Perdimento → Manutenção fica fora).
TRANSICOES = [
    (dp.AGUARDANDO, dp.ENTREGUE),
    (dp.AGUARDANDO, dp.MANUTENCAO),
    (dp.AGUARDANDO, dp.PERDIMENTO),
    (dp.AGUARDANDO, dp.PROBLEMAS),
    (dp.AGUARDANDO, dp.RESOLVIDO),
    (dp.PERDIMENTO, dp.RESOLVIDO),
    (dp.PERDIMENTO, dp.PROBLEMAS),
    (dp.PERDIMENTO, dp.ENTREGUE),
    (dp.MANUTENCAO, dp.RESOLVIDO),
    (dp.RESOLVIDO, dp.PERDIMENTO),
]


@pytest_asyncio.fixture
async def quadro(db, cena, monkeypatch):
    for sid, nome in dp.NOMES.items():
        await db.merge(SituacaoBling(id=sid, nome=nome, ativo=True))
    await db.commit()
    for o, d in TRANSICOES:
        db.add(
            PedidoTransicao(
                origem_situacao_id=o,
                destino_situacao_id=d,
                estornar_contas=False,
                estornar_estoque=False,
                lancar_estoque=False,
                ativa=True,
            )
        )
    await db.commit()

    async def _sem_bling(*_a, **_k):
        raise AssertionError("o Bling não pode ser chamado")

    # O Mudar situação de sempre (pedido inteiro) chama o Bling: aqui ninguém pode chegar nele.
    monkeypatch.setattr(pedido_alteracoes, "_cliente_bling", _sem_bling)
    yield
    await db.execute(PedidoTransicao.__table__.delete())
    await db.commit()


async def _shopee_salvo(cena, client):
    numero = SHOPEE[0]
    chaves = _chaves((await _get(client, cena.harry, numero)).json())
    r = await _salvar(client, cena.harry, numero, _corpo_shopee(chaves, cena.ana_id))
    assert r.status_code == 200, r.text
    return numero


async def _painel(client, user, numero):
    _login(client, user)
    r = await client.get(SITUACOES.format(n=numero))
    assert r.status_code == 200, r.text
    return r.json()


async def _mudar(client, user, numero, corpo):
    _login(client, user)
    return await client.post(SITUACAO.format(n=numero), json=corpo)


def _peca(painel, codigo):
    return next(p for p in painel["pecas"] if p["codigo"] == codigo)


# ================================================================ D: a coluna Devolução


async def test_expedicao_diz_quem_inicia_e_a_data_da_devolucao_salva(cena, client):
    amazon = AMAZON[0]
    _login(client, cena.harry)
    r = await client.post(EXPEDICAO, json={"numeros": [SHOPEE[0], amazon]})
    assert r.status_code == 200, r.text
    # Antes de salvar: nenhum dado do pedido; o "Iniciar" vale para quem pode mudar a situação.
    assert r.json() == {"pedidos": {}, "pode_iniciar": True}
    numero = await _shopee_salvo(cena, client)
    _login(client, cena.harry)
    d = (await client.post(EXPEDICAO, json={"numeros": [numero, amazon]})).json()
    assert d["pode_iniciar"] is True
    assert set(d["pedidos"]) == {numero}
    assert d["pedidos"][numero]["devolucao_em"].startswith("20")
    # Quem tem o Pedidos inteiro mas não pode mudar a situação: a data, sem o botão.
    _login(client, cena.sem)
    d = (await client.post(EXPEDICAO, json={"numeros": [numero]})).json()
    assert d["pode_iniciar"] is False
    assert d["pedidos"][numero]["devolucao_em"].startswith("20")
    # Lista vazia também diz (a página sem pedido).
    _login(client, cena.sem)
    assert (await client.post(EXPEDICAO, json={"numeros": []})).json() == {
        "pedidos": {},
        "pode_iniciar": False,
    }


# ================================================================ E: o painel com as peças


async def test_painel_mostra_as_pecas_com_os_destinos_de_cada_uma(cena, quadro, client):
    numero = await _shopee_salvo(cena, client)
    p = await _painel(client, cena.harry, numero)
    assert p["situacao"]["id"] == dp.PERDIMENTO
    assert [(x["codigo"], x["situacao"]["nome"]) for x in p["pecas"]] == [
        ("dg060", "Manutenção"),
        ("a003", "Resolvido"),
        ("a004", "Perdimento"),
    ]
    # M-837, item 1: a peça que cobra mostra o chamado da parte C.
    assert _peca(p, "a004")["detalhe"] == "cobrado R$ 65,00 (custo) · chamado aberto"
    assert _peca(p, "a003")["detalhe"] == "+1 no .pi"  # não cobra: sem o chamado
    # A peça em Manutenção só sai pelo Finalizar: destinos travados, com a frase.
    dg060 = _peca(p, "dg060")
    assert dg060["motivo"] == "Finalize esta peça em Pedidos › Manutenção."
    assert [(d["id"], d["bloqueado"], d["motivo_bloqueio"]) for d in dg060["destinos"]] == [
        (dp.RESOLVIDO, True, "Finalize esta peça em Pedidos › Manutenção.")
    ]
    # A a004 (Perdimento): as transições ativas dela, só as da peça (Entregue é do pedido todo).
    assert sorted(d["id"] for d in _peca(p, "a004")["destinos"]) == sorted(
        [dp.RESOLVIDO, dp.PROBLEMAS]
    )
    assert all(not d.get("bloqueado") for d in _peca(p, "a004")["destinos"])
    # O pedido com peças não vai para Entregue pelo painel.
    entregue = next(d for d in p["destinos"] if d["id"] == dp.ENTREGUE)
    assert entregue["bloqueado"] is True and "Iniciar" in entregue["motivo_bloqueio"]
    # Quem não pode mudar a situação vê as peças, sem destinos.
    s = await _painel(client, cena.sem, numero)
    assert [x["codigo"] for x in s["pecas"]] == ["dg060", "a003", "a004"]
    assert all(x["destinos"] == [] for x in s["pecas"]) and s["pode_mudar"] is False


async def test_pedido_sem_pecas_fica_como_hoje(cena, quadro, client):
    p = await _painel(client, cena.harry, AMAZON[0])
    assert p["pecas"] == []
    assert sorted(d["id"] for d in p["destinos"]) == sorted(
        [dp.ENTREGUE, dp.MANUTENCAO, dp.PERDIMENTO, dp.PROBLEMAS, dp.RESOLVIDO]
    )
    assert all("bloqueado" not in d for d in p["destinos"])
    # Aguardando Devolução: a janela serve para ele (o painel abre ela).
    assert p["pela_janela"] is True


async def test_uma_peca_grava_pela_parte_b_e_o_pedido_vai_pela_pior(cena, quadro, client, db):
    numero = await _shopee_salvo(cena, client)
    a004 = _peca(await _painel(client, cena.harry, numero), "a004")
    # A janela da peça lê o GET da B do pedido JÁ salvo (v6): os armazéns da a004 vêm de lá.
    salva = next(
        x for x in (await _get(client, cena.harry, numero)).json()["pecas"] if x["codigo"] == "a004"
    )
    assert ".pi" in [a["armazem"] for a in salva["armazens"]], salva["armazens"]
    # O Relógio apareceu: a004 Perdimento → Resolvido no .pi (a janela manda o armazém).
    r = await _mudar(
        client,
        cena.harry,
        numero,
        {
            "de": dp.PERDIMENTO,
            "para": dp.RESOLVIDO,
            "observacao": "achado na caixa",
            "peca": a004["id"],
            "pecas": [{"peca": a004["id"], "armazem": ".pi"}],
        },
    )
    assert r.status_code == 200, r.text
    d = r.json()
    # O pedido passa a Manutenção (pela dg060); a lista acompanha pela situação da resposta.
    assert d["situacao"]["id"] == dp.MANUTENCAO
    assert _peca(d, "a004")["situacao"]["id"] == dp.RESOLVIDO
    assert _peca(d, "a004")["detalhe"] == "+1 no .pi"
    assert ("a004.pi", 1, f"Devolução pedido {numero}") in cena.erp.entradas
    assert await _situacao(db, numero) == str(dp.MANUTENCAO)
    hist = await _historico(db, numero)
    assert (hist[-1].de_id, hist[-1].para_id) == (dp.PERDIMENTO, dp.MANUTENCAO)
    assert hist[-1].observacao == "Devolução: a004 Resolvido · achado na caixa"
    assert d["trocas"][0]["observacao"] == "Devolução: a004 Resolvido · achado na caixa"


async def test_recusas_da_peca_nada_gravado(cena, quadro, client, db):
    numero = await _shopee_salvo(cena, client)
    p = await _painel(client, cena.harry, numero)
    dg060, a004 = _peca(p, "dg060"), _peca(p, "a004")
    antes = len(cena.erp.entradas)

    async def _recusa(user, corpo, status, code):
        r = await _mudar(client, user, numero, corpo)
        assert r.status_code == status, r.text
        assert r.json()["detail"]["code"] == code
        assert await _situacao(db, numero) == str(dp.PERDIMENTO)
        assert len(cena.erp.entradas) == antes

    # Peça em Manutenção só sai pelo Finalizar de Pedidos › Manutenção.
    await _recusa(
        cena.harry,
        {"de": dp.MANUTENCAO, "para": dp.RESOLVIDO, "peca": dg060["id"], "pecas": []},
        409,
        "em_manutencao",
    )
    # A tela mostrava outra situação da peça.
    await _recusa(
        cena.harry,
        {"de": dp.RESOLVIDO, "para": dp.PROBLEMAS, "peca": a004["id"]},
        409,
        "situacao_mudou",
    )
    # Fora das transições ativas (Perdimento → Manutenção não está no quadro).
    await _recusa(
        cena.harry,
        {"de": dp.PERDIMENTO, "para": dp.MANUTENCAO, "peca": a004["id"]},
        409,
        "destino_invalido",
    )
    # Entregue é do pedido todo.
    await _recusa(
        cena.harry,
        {"de": dp.PERDIMENTO, "para": dp.ENTREGUE, "peca": a004["id"]},
        409,
        "destino_invalido",
    )
    # Resolvido sem armazém: a regra da B (Falta).
    await _recusa(
        cena.harry,
        {"de": dp.PERDIMENTO, "para": dp.RESOLVIDO, "peca": a004["id"]},
        422,
        "falta",
    )
    # Quem não pode mudar a situação.
    await _recusa(
        cena.sem,
        {"de": dp.PERDIMENTO, "para": dp.PROBLEMAS, "peca": a004["id"]},
        403,
        "sem_permissao",
    )
    # Peça de outro pedido.
    await _recusa(
        cena.harry,
        {"de": dp.PERDIMENTO, "para": dp.PROBLEMAS, "peca": "nao-existe"},
        404,
        "peca_nao_encontrada",
    )


async def test_pecas_todas_pula_a_que_ja_esta_no_destino_e_recusa_manutencao(
    cena, quadro, client, db
):
    numero = await _shopee_salvo(cena, client)
    p = await _painel(client, cena.harry, numero)
    dg060, a003, a004 = _peca(p, "dg060"), _peca(p, "a003"), _peca(p, "a004")
    # Com a dg060 (Manutenção) junto: recusa, nada gravado.
    r = await _mudar(
        client,
        cena.harry,
        numero,
        {
            "de": dp.PERDIMENTO,
            "para": dp.RESOLVIDO,
            "pecas": [
                {"peca": dg060["id"], "armazem": ".pi"},
                {"peca": a004["id"], "armazem": ".pi"},
            ],
        },
    )
    assert r.status_code == 409 and r.json()["detail"]["code"] == "em_manutencao"
    # "Peça: todas" para Resolvido com a a003 (já Resolvido) e a a004: só a a004 grava; a a003
    # não ganha outra entrada.
    r = await _mudar(
        client,
        cena.harry,
        numero,
        {
            "de": dp.PERDIMENTO,
            "para": dp.RESOLVIDO,
            "pecas": [
                {"peca": a003["id"], "armazem": ".pi"},
                {"peca": a004["id"], "armazem": ".pi"},
            ],
        },
    )
    assert r.status_code == 200, r.text
    assert [e[0] for e in cena.erp.entradas].count("a003.pi") == 1
    assert ("a004.pi", 1, f"Devolução pedido {numero}") in cena.erp.entradas
    assert r.json()["situacao"]["id"] == dp.MANUTENCAO
    # De novo (2 cliques): o pedido já não está em Perdimento.
    r = await _mudar(
        client,
        cena.harry,
        numero,
        {
            "de": dp.PERDIMENTO,
            "para": dp.RESOLVIDO,
            "pecas": [{"peca": a004["id"], "armazem": ".pi"}],
        },
    )
    assert r.status_code == 409 and r.json()["detail"]["code"] == "situacao_mudou"


async def test_pecas_todas_e_tudo_ou_nada(cena, quadro, client, db):
    """Contrato v6: "todas" grava numa gravação só (gravar_pecas). O Estoque recusa a entrada da
    2ª peça: a 1ª Entrada é desfeita (Saída), nenhuma peça muda e o pedido fica como estava."""
    numero = ML_NAO_CHEGOU[0]
    previa = {x["codigo"]: x for x in (await _get(client, cena.harry, numero)).json()["pecas"]}
    r = await _salvar(
        client,
        cena.harry,
        numero,
        {
            "responsavel_id": str(cena.ana_id),
            "chegou": False,
            "o_que_aconteceu": dp.PROBLEMAS,
            "pecas": [],
        },
    )
    assert r.status_code == 200, r.text
    db.add(
        PedidoTransicao(
            origem_situacao_id=dp.PROBLEMAS,
            destino_situacao_id=dp.RESOLVIDO,
            estornar_contas=False,
            estornar_estoque=False,
            lancar_estoque=False,
            ativa=True,
        )
    )
    await db.commit()
    p = await _painel(client, cena.harry, numero)
    assert [x["codigo"] for x in p["pecas"]] == ["b113.16", "b113.20", "b113.24"]
    pecas = [
        {"peca": x["id"], "armazem": previa[x["codigo"]]["armazens"][0]["armazem"]}
        for x in p["pecas"]
    ]
    cena.erp.recusar_sku = "b113.20"
    r = await _mudar(
        client,
        cena.harry,
        numero,
        {"de": dp.PROBLEMAS, "para": dp.RESOLVIDO, "pecas": pecas},
    )
    cena.erp.recusar_sku = None
    assert r.status_code == 409, r.text
    # O que entrou foi desfeito: nada sobra no Estoque.
    entrou = [e[0] for e in cena.erp.entradas]
    saiu = [e[0] for e in cena.erp.saidas]
    assert entrou == saiu, (cena.erp.entradas, cena.erp.saidas)
    depois = await _painel(client, cena.harry, numero)
    assert {x["situacao"]["id"] for x in depois["pecas"]} == {dp.PROBLEMAS}
    assert await _situacao(db, numero) == str(dp.PROBLEMAS)
    # Sem a recusa: as 3 de uma vez, UMA linha no histórico.
    antes = len(await _historico(db, numero))
    r = await _mudar(
        client,
        cena.harry,
        numero,
        {"de": dp.PROBLEMAS, "para": dp.RESOLVIDO, "pecas": pecas},
    )
    assert r.status_code == 200, r.text
    assert {x["situacao"]["id"] for x in r.json()["pecas"]} == {dp.RESOLVIDO}
    assert len(await _historico(db, numero)) == antes + 1
    # Desfazer e salvar de novo: o Estoque termina certo (+1 em cada mala), nunca zerado.
    saldo = _saldo(cena.erp)
    assert len(saldo) == 3 and set(saldo.values()) == {1}, (cena.erp.entradas, cena.erp.saidas)


async def test_saida_de_aguardando_devolucao_so_pela_janela(cena, quadro, client, db):
    amazon = AMAZON[0]
    for para in (dp.ENTREGUE, dp.MANUTENCAO, dp.PERDIMENTO, dp.PROBLEMAS, dp.RESOLVIDO):
        r = await _mudar(client, cena.harry, amazon, {"de": dp.AGUARDANDO, "para": para})
        assert r.status_code == 409, r.text
        assert r.json()["detail"]["code"] == "use_a_janela"
    assert await db.scalar(
        select(BlingOrder.situacao).where(BlingOrder.numero == amazon).limit(1)
    ) == str(dp.AGUARDANDO)
    assert await _linhas(db, amazon) == []
    # O pedido com peças não muda pelo caminho de sempre (sem `peca`/`pecas`): só pelas peças.
    numero = await _shopee_salvo(cena, client)
    for para in (dp.RESOLVIDO, dp.ENTREGUE):
        r = await _mudar(client, cena.harry, numero, {"de": dp.PERDIMENTO, "para": para})
        assert r.status_code == 409 and r.json()["detail"]["code"] == "situacao_das_pecas"


async def test_janela_que_nao_serve_deixa_o_caminho_de_sempre(
    cena, quadro, client, db, monkeypatch
):
    """Pedido em Aguardando já lançado na tela Devolução antiga: a janela recusaria (termine por
    lá); o painel não abre a janela e o POST segue o caminho de sempre (aqui, de mentira)."""
    amazon = AMAZON[0]
    db.add(Devolution(pedido_bling=amazon, conta="Amazon", sku="b098.16", condicao_produto="Novo"))
    await db.commit()
    p = await _painel(client, cena.harry, amazon)
    assert p["pecas"] == [] and p["pela_janela"] is False
    chamadas = []

    async def _mudar_de_sempre(session, **k):
        chamadas.append((k["de"], k["para"]))

    monkeypatch.setattr(manual, "mudar", _mudar_de_sempre)
    r = await _mudar(client, cena.harry, amazon, {"de": dp.AGUARDANDO, "para": dp.ENTREGUE})
    assert r.status_code == 200, r.text
    assert chamadas == [(dp.AGUARDANDO, dp.ENTREGUE)]


async def test_pedido_com_pecas_so_muda_pelas_pecas(cena, quadro, client, db):
    """Destino que não é de peça (aqui Perdimento → Cancelado ativo): travado no GET e recusado no
    POST, e a situação das peças fica (o caminho de sempre voltaria o pedido para Aguardando,
    que é o que o Bling ainda diz)."""
    await db.merge(SituacaoBling(id=12, nome="Cancelado", ativo=True))
    await db.commit()
    db.add(
        PedidoTransicao(
            origem_situacao_id=dp.PERDIMENTO,
            destino_situacao_id=12,
            estornar_contas=False,
            estornar_estoque=False,
            lancar_estoque=False,
            ativa=True,
        )
    )
    await db.commit()
    numero = await _shopee_salvo(cena, client)
    p = await _painel(client, cena.harry, numero)
    cancelado = next(d for d in p["destinos"] if d["id"] == 12)
    assert cancelado["bloqueado"] is True
    assert cancelado["motivo_bloqueio"].startswith("A situação deste pedido vem das peças")
    r = await _mudar(client, cena.harry, numero, {"de": dp.PERDIMENTO, "para": 12})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "situacao_das_pecas"
    assert await _situacao(db, numero) == str(dp.PERDIMENTO)


async def test_numero_repetido_de_outro_ano_nao_pega_as_pecas(
    cena, quadro, client, db, monkeypatch
):
    """O número se repete entre anos: as peças gravadas são do pedido 7701; o espelho agora tem
    outro pedido (990001, Perdimento no Bling) com o mesmo número. O painel não mostra as peças
    do outro e o Mudar situação segue o caminho de sempre."""
    numero = await _shopee_salvo(cena, client)
    await db.execute(update(BlingOrder).where(BlingOrder.numero == numero).values(bling_id=990001))
    await db.commit()
    p = await _painel(client, cena.harry, numero)
    assert p["pecas"] == []
    assert all(not d.get("bloqueado") for d in p["destinos"])
    chamadas = []

    async def _mudar_de_sempre(session, **k):
        chamadas.append((k["de"], k["para"]))

    monkeypatch.setattr(manual, "mudar", _mudar_de_sempre)
    r = await _mudar(client, cena.harry, numero, {"de": dp.PERDIMENTO, "para": dp.PROBLEMAS})
    assert r.status_code == 200, r.text
    assert chamadas == [(dp.PERDIMENTO, dp.PROBLEMAS)]


async def test_entrada_em_duvida_o_reenvio_com_retomar_nao_poe_mais_um(
    cena, quadro, client, db, monkeypatch
):
    """Conferência no ar (14/12 01:35): o Estoque não responde nas 2 tentativas, mas a Entrada
    entrou. A recusa 503 devolve `retomar` (a chave e o código); o Salvar seguinte com ele usa a
    MESMA chave e o Estoque devolve o que já fez: +1 uma vez só."""
    import httpx

    from app.services import devolucao_erp

    numero = await _shopee_salvo(cena, client)
    a004 = _peca(await _painel(client, cena.harry, numero), "a004")
    erp, sem_resposta = cena.erp, {"n": 2}

    def _estoque(request):
        resposta = erp(request)  # o Estoque faz (ou devolve o que já fez)...
        if request.url.path.endswith("/estoque/entradas") and sem_resposta["n"] > 0:
            sem_resposta["n"] -= 1
            raise httpx.ReadTimeout("sem resposta", request=request)  # ...e a resposta não volta
        return resposta

    monkeypatch.setattr(devolucao_erp, "_TRANSPORTE_ERP", httpx.MockTransport(_estoque))
    corpo = {
        "de": dp.PERDIMENTO,
        "para": dp.RESOLVIDO,
        "peca": a004["id"],
        "pecas": [{"peca": a004["id"], "armazem": ".pi"}],
    }
    antes = len(erp.entradas)
    r = await _mudar(client, cena.harry, numero, corpo)
    assert r.status_code == 503, r.text
    det = r.json()["detail"]
    assert det["retomar"]["sku"] == "a004.pi"
    assert det["message"] == (
        "O Estoque não respondeu e pode ter entrado 1 em a004.pi. NÃO feche esta janela e NÃO "
        "tire nada à mão: salve de novo aqui (o que já entrou não entra de novo)."
    )
    assert len(erp.entradas) == antes + 1  # entrou, mas o DaVinci não gravou nada
    assert _peca(await _painel(client, cena.harry, numero), "a004")["situacao"]["id"] == (
        dp.PERDIMENTO
    )
    r = await _mudar(client, cena.harry, numero, {**corpo, "retomar": det["retomar"]})
    assert r.status_code == 200, r.text
    assert len(erp.entradas) == antes + 1  # o reenvio não lançou de novo
    assert _peca(r.json(), "a004")["situacao"]["id"] == dp.RESOLVIDO
    # O `retomar` só vale para a peça e o código dele: outro código = chave nova, como antes.
    k = det["retomar"]["chave"]
    assert dp._chave_retomada({"chave": k, "sku": "a004.pi"}, numero, k.split(":")[2], "a004.pi")
    assert dp._chave_retomada({"chave": k, "sku": "a004.pi"}, numero, "outra#1", "a004.pi") is None
    assert dp._chave_retomada({"chave": k, "sku": "a004.cd"}, numero, k.split(":")[2], "a004.cd")
    assert (
        dp._chave_retomada({"chave": k, "sku": "a004.pi"}, numero, k.split(":")[2], "a004.cd")
        is None
    )
    assert (
        dp._chave_retomada(
            {"chave": k + ":desfaz", "sku": "a004.pi"}, numero, k.split(":")[2], "a004.pi"
        )
        is None
    )
    # Chave longa demais (> 113: o Estoque corta em 120 e o `:desfaz` se perderia): chave nova.
    longa = f"devolucao-peca:{numero}:{'x' * 90}:0123456789ab"
    assert (
        dp._chave_retomada({"chave": longa, "sku": "a004.pi"}, numero, "x" * 90, "a004.pi") is None
    )


def _saldo(erp) -> dict[str, int]:
    """Entradas − Saídas por código no Estoque de mentira (só os que mexeram)."""
    out: dict[str, int] = {}
    for sku, qtd, _obs in erp.entradas:
        out[sku] = out.get(sku, 0) + qtd
    for sku, qtd, _obs in erp.saidas:
        out[sku] = out.get(sku, 0) - qtd
    return {k: v for k, v in out.items() if v}


async def test_recusa_antes_da_entrada_guarda_o_retomar(cena, quadro, client, db, monkeypatch):
    """Rodada 3 (conferência 14/12): dúvida → o Salvar seguinte é recusado ANTES de reenviar a
    Entrada (o Estoque fora na leitura; a própria rota recusa) → a recusa devolve o MESMO retomar
    → o Salvar seguinte termina com +1, não +2."""
    import httpx

    from app.services import devolucao_erp
    from app.services import pedido_manutencao as pm

    numero = await _shopee_salvo(cena, client)
    a004 = _peca(await _painel(client, cena.harry, numero), "a004")
    erp, sem_resposta = cena.erp, {"n": 2}

    def _estoque(request):
        resposta = erp(request)
        if request.url.path.endswith("/estoque/entradas") and sem_resposta["n"] > 0:
            sem_resposta["n"] -= 1
            raise httpx.ReadTimeout("sem resposta", request=request)
        return resposta

    monkeypatch.setattr(devolucao_erp, "_TRANSPORTE_ERP", httpx.MockTransport(_estoque))
    corpo = {
        "de": dp.PERDIMENTO,
        "para": dp.RESOLVIDO,
        "peca": a004["id"],
        "pecas": [{"peca": a004["id"], "armazem": ".pi"}],
    }
    antes = sum(1 for e in erp.entradas if e[0] == "a004.pi")
    r = await _mudar(client, cena.harry, numero, corpo)
    assert r.status_code == 503, r.text
    retomar = r.json()["detail"]["retomar"]
    # 2ª: o Estoque não responde à leitura (antes de qualquer Entrada) → o MESMO retomar volta.
    ler = pm.ler_estoque

    async def _fora():
        return None

    monkeypatch.setattr(pm, "ler_estoque", _fora)
    r = await _mudar(client, cena.harry, numero, {**corpo, "retomar": retomar})
    assert r.status_code == 503, r.text
    det = r.json()["detail"]
    assert det["retomar"] == retomar
    assert "A entrada de a004.pi fica guardada no Estoque: NÃO feche esta janela" in det["message"]
    monkeypatch.setattr(pm, "ler_estoque", ler)
    # 3ª: a própria rota recusa (observação longa) → o MESMO retomar volta também.
    r = await _mudar(
        client, cena.harry, numero, {**corpo, "retomar": retomar, "observacao": "x" * 1999}
    )
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["retomar"] == retomar
    # 4ª: com o retomar guardado, o Estoque devolve o que já fez: +1 uma vez só.
    r = await _mudar(client, cena.harry, numero, {**corpo, "retomar": retomar})
    assert r.status_code == 200, r.text
    assert sum(1 for e in erp.entradas if e[0] == "a004.pi") == antes + 1
    assert _saldo(erp).get("a004.pi") == 1


async def test_salvar_da_janela_recusado_antes_da_entrada_guarda_o_retomar(
    cena, client, db, monkeypatch
):
    """O mesmo no Salvar da janela (POST /devolucao, parte B): dúvida → Estoque fora na leitura →
    o mesmo retomar → +1 uma vez só."""
    from app.services import devolucao_erp
    from app.services import pedido_manutencao as pm
    from tests.test_devolucao_pecas_m834 import _sem_resposta_nas_entradas

    numero = SHOPEE[0]
    chaves = _chaves((await _get(client, cena.harry, numero)).json())
    monkeypatch.setattr(
        devolucao_erp, "_TRANSPORTE_ERP", _sem_resposta_nas_entradas(cena.erp, "a003.pi")
    )
    corpo = _corpo_shopee(chaves, cena.ana_id)
    r = await _salvar(client, cena.harry, numero, corpo, chave="duvida-r3")
    assert r.status_code == 503, r.text
    retomar = r.json()["detail"]["retomar"]
    ler = pm.ler_estoque

    async def _fora():
        return None

    monkeypatch.setattr(pm, "ler_estoque", _fora)
    r = await _salvar(client, cena.harry, numero, {**corpo, "retomar": retomar}, "duvida-r3")
    assert r.status_code == 503, r.text
    assert r.json()["detail"]["retomar"] == retomar
    monkeypatch.setattr(pm, "ler_estoque", ler)
    r = await _salvar(client, cena.harry, numero, {**corpo, "retomar": retomar}, "duvida-r3")
    assert r.status_code == 200, r.text
    assert _saldo(cena.erp).get("a003.pi") == 1


async def test_outra_peca_recusada_antes_guarda_o_retomar(cena, quadro, client, db, monkeypatch):
    """ "Todas": dúvida na b113.20; no reenvio o Estoque recusa a b113.16 (antes de chegar na
    .20) → a recusa traz o MESMO retomar → o reenvio termina +1 em cada."""
    import httpx

    from app.services import devolucao_erp

    numero = ML_NAO_CHEGOU[0]
    previa = {x["codigo"]: x for x in (await _get(client, cena.harry, numero)).json()["pecas"]}
    corpo_d = {
        "responsavel_id": str(cena.ana_id),
        "chegou": False,
        "o_que_aconteceu": dp.PROBLEMAS,
        "pecas": [],
    }
    assert (await _salvar(client, cena.harry, numero, corpo_d)).status_code == 200
    db.add(
        PedidoTransicao(
            origem_situacao_id=dp.PROBLEMAS,
            destino_situacao_id=dp.RESOLVIDO,
            estornar_contas=False,
            estornar_estoque=False,
            lancar_estoque=False,
            ativa=True,
        )
    )
    await db.commit()
    p = await _painel(client, cena.harry, numero)
    pecas = [
        {"peca": x["id"], "armazem": previa[x["codigo"]]["armazens"][0]["armazem"]}
        for x in p["pecas"]
    ]
    erp, sem_resposta = cena.erp, {"n": 0}

    def _estoque(request):
        resposta = erp(request)
        if request.url.path.endswith("/estoque/entradas"):
            sku = json.loads(request.content)["sku"]
            if sku.startswith("b113.20") and sem_resposta["n"] < 2:
                sem_resposta["n"] += 1
                raise httpx.ReadTimeout("sem resposta", request=request)
        return resposta

    monkeypatch.setattr(devolucao_erp, "_TRANSPORTE_ERP", httpx.MockTransport(_estoque))
    corpo = {"de": dp.PROBLEMAS, "para": dp.RESOLVIDO, "pecas": pecas}
    r = await _mudar(client, cena.harry, numero, corpo)
    assert r.status_code == 503, r.text
    retomar = r.json()["detail"]["retomar"]
    assert retomar["sku"].startswith("b113.20")
    # O Estoque recusa a .16 (a 1ª): a .20 nem vai ao Estoque → o MESMO retomar volta.
    erp.recusar_sku = next(e[0] for e in erp.entradas if e[0].startswith("b113.16"))
    r = await _mudar(client, cena.harry, numero, {**corpo, "retomar": retomar})
    erp.recusar_sku = None
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["retomar"] == retomar
    r = await _mudar(client, cena.harry, numero, {**corpo, "retomar": retomar})
    assert r.status_code == 200, r.text
    saldo = _saldo(erp)
    assert len(saldo) == 3 and set(saldo.values()) == {1}, (erp.entradas, erp.saidas)


async def _ml_em_problemas(cena, client, db):
    """ML com 3 malas em Problemas, com a transição para Resolvido; devolve (numero, corpo)."""
    numero = ML_NAO_CHEGOU[0]
    previa = {x["codigo"]: x for x in (await _get(client, cena.harry, numero)).json()["pecas"]}
    corpo_d = {
        "responsavel_id": str(cena.ana_id),
        "chegou": False,
        "o_que_aconteceu": dp.PROBLEMAS,
        "pecas": [],
    }
    assert (await _salvar(client, cena.harry, numero, corpo_d)).status_code == 200
    db.add(
        PedidoTransicao(
            origem_situacao_id=dp.PROBLEMAS,
            destino_situacao_id=dp.RESOLVIDO,
            estornar_contas=False,
            estornar_estoque=False,
            lancar_estoque=False,
            ativa=True,
        )
    )
    await db.commit()
    p = await _painel(client, cena.harry, numero)
    pecas = [
        {"peca": x["id"], "armazem": previa[x["codigo"]]["armazens"][0]["armazem"]}
        for x in p["pecas"]
    ]
    return numero, {"de": dp.PROBLEMAS, "para": dp.RESOLVIDO, "pecas": pecas}


def _sem_resposta(erp, prefixos: dict[str, int]):
    """O Estoque faz a Entrada, mas a resposta não volta: `prefixos` = quantas vezes por código."""
    import httpx

    falta = dict(prefixos)

    def _estoque(request):
        resposta = erp(request)
        if request.url.path.endswith("/estoque/entradas"):
            sku = json.loads(request.content)["sku"]
            for pre, n in falta.items():
                if sku.startswith(pre) and n > 0:
                    falta[pre] = n - 1
                    raise httpx.ReadTimeout("sem resposta", request=request)
        return resposta

    return httpx.MockTransport(_estoque)


async def test_retomada_passa_e_outra_recusada_a_retomada_nao_e_desfeita(
    cena, quadro, client, db, monkeypatch
):
    """Revisão da B (rodada 3): dúvida na .20 → o reenvio retoma a .20 (passa) e o Estoque recusa a
    .24 de vez → a .20 NÃO tem Saída e a recusa traz o MESMO retomar; a resposta se perde e a janela
    reenvia o mesmo → igual; depois salva → +1 em cada (nunca "replayed" num saldo 0)."""
    from app.services import devolucao_erp

    numero, corpo = await _ml_em_problemas(cena, client, db)
    erp = cena.erp
    monkeypatch.setattr(devolucao_erp, "_TRANSPORTE_ERP", _sem_resposta(erp, {"b113.20": 2}))
    r = await _mudar(client, cena.harry, numero, corpo)
    assert r.status_code == 503, r.text
    retomar = r.json()["detail"]["retomar"]
    s20 = retomar["sku"]
    erp.recusar_sku = s20.replace("b113.20", "b113.24")  # o mesmo armazém da prévia
    for _ in range(2):  # a 2ª = a resposta da 1ª se perdeu e a janela reenviou o mesmo
        r = await _mudar(client, cena.harry, numero, {**corpo, "retomar": retomar})
        assert r.status_code == 409, r.text
        assert r.json()["detail"]["retomar"] == retomar
        assert _saldo(erp).get(s20) == 1
        assert not [x for x in erp.saidas if x[0] == s20], "a chave retomada nunca tem Saída"
    erp.recusar_sku = None
    r = await _mudar(client, cena.harry, numero, {**corpo, "retomar": retomar})
    assert r.status_code == 200, r.text
    saldo = _saldo(erp)
    assert len(saldo) == 3 and set(saldo.values()) == {1}, (erp.entradas, erp.saidas)


async def test_a_chave_retomada_recusada_de_vez_morre(cena, quadro, client, db, monkeypatch):
    """O Estoque recusa de vez (4xx) a própria chave retomada: ela nunca entrou → a recusa vem
    SEM retomar (a janela limpa) e o próximo Salvar lança com chave nova, uma vez."""
    import httpx

    from app.services import devolucao_erp

    numero = await _shopee_salvo(cena, client)
    a004 = _peca(await _painel(client, cena.harry, numero), "a004")
    erp, falta = cena.erp, {"n": 2}

    def _estoque(request):
        if request.url.path.endswith("/estoque/entradas") and falta["n"] > 0:
            falta["n"] -= 1  # o Estoque não responde e NÃO lançou
            raise httpx.ReadTimeout("sem resposta", request=request)
        return erp(request)

    monkeypatch.setattr(devolucao_erp, "_TRANSPORTE_ERP", httpx.MockTransport(_estoque))
    corpo = {
        "de": dp.PERDIMENTO,
        "para": dp.RESOLVIDO,
        "peca": a004["id"],
        "pecas": [{"peca": a004["id"], "armazem": ".pi"}],
    }
    antes = _saldo(erp).get("a004.pi", 0)
    r = await _mudar(client, cena.harry, numero, corpo)
    assert r.status_code == 503, r.text
    retomar = r.json()["detail"]["retomar"]
    erp.recusar_sku = "a004.pi"
    r = await _mudar(client, cena.harry, numero, {**corpo, "retomar": retomar})
    erp.recusar_sku = None
    assert r.status_code == 409, r.text
    assert "retomar" not in r.json()["detail"]
    r = await _mudar(client, cena.harry, numero, corpo)
    assert r.status_code == 200, r.text
    assert _saldo(erp).get("a004.pi") == antes + 1


async def test_duas_duvidas_em_pecas_diferentes_a_retomada_e_desfeita(
    cena, quadro, client, db, monkeypatch
):
    """Dúvida na .20; no reenvio a .20 passa (retomada) e a .24 fica em dúvida: a recusa só leva UM
    retomar (o da .24), então a .20 é desfeita como as outras. Reenvio com o da .24: +1 em cada."""
    from app.services import devolucao_erp

    numero, corpo = await _ml_em_problemas(cena, client, db)
    erp = cena.erp
    monkeypatch.setattr(devolucao_erp, "_TRANSPORTE_ERP", _sem_resposta(erp, {"b113.20": 2}))
    r = await _mudar(client, cena.harry, numero, corpo)
    assert r.status_code == 503, r.text
    r20 = r.json()["detail"]["retomar"]
    monkeypatch.setattr(devolucao_erp, "_TRANSPORTE_ERP", _sem_resposta(erp, {"b113.24": 2}))
    r = await _mudar(client, cena.harry, numero, {**corpo, "retomar": r20})
    assert r.status_code == 503, r.text
    r24 = r.json()["detail"]["retomar"]
    assert r24["sku"].startswith("b113.24") and r24 != r20
    assert _saldo(erp).get(r20["sku"], 0) == 0, "a .20 foi desfeita: a recusa leva o da .24"
    monkeypatch.setattr(devolucao_erp, "_TRANSPORTE_ERP", _sem_resposta(erp, {}))
    r = await _mudar(client, cena.harry, numero, {**corpo, "retomar": r24})
    assert r.status_code == 200, r.text
    com_saldo = {k: v for k, v in _saldo(erp).items() if v}
    assert len(com_saldo) == 3 and set(com_saldo.values()) == {1}, (erp.entradas, erp.saidas)


async def test_salvou_e_a_resposta_se_perdeu_o_reenvio_nao_entra_em_laco(
    cena, quadro, client, db, monkeypatch
):
    """Rodada 3 (coordenadora): o reenvio com o retomar DEU CERTO e a resposta se perdeu; a janela
    manda de novo → a recusa "já mudou" vem SEM retomar e sem "salve de novo" (manda fechar e
    abrir o pedido). Na peça sozinha e em "todas". O Estoque fica com +1."""
    from app.services import devolucao_erp

    numero = await _shopee_salvo(cena, client)
    a004 = _peca(await _painel(client, cena.harry, numero), "a004")
    erp = cena.erp
    monkeypatch.setattr(devolucao_erp, "_TRANSPORTE_ERP", _sem_resposta(erp, {"a004": 2}))
    corpo = {
        "de": dp.PERDIMENTO,
        "para": dp.RESOLVIDO,
        "peca": a004["id"],
        "pecas": [{"peca": a004["id"], "armazem": ".pi"}],
    }
    r = await _mudar(client, cena.harry, numero, corpo)
    assert r.status_code == 503, r.text
    com = {**corpo, "retomar": r.json()["detail"]["retomar"]}
    assert (await _mudar(client, cena.harry, numero, com)).status_code == 200  # "se perdeu"
    r = await _mudar(client, cena.harry, numero, com)
    assert r.status_code == 409, r.text
    det = r.json()["detail"]
    assert det["code"] in dp.JA_MUDOU and "retomar" not in det
    assert "salve de novo" not in det["message"]
    assert "feche esta janela e abra o pedido de novo" in det["message"]
    assert _saldo(erp).get("a004.pi") == 1
    # "Todas" (ML, 3 malas): o mesmo.
    numero, corpo = await _ml_em_problemas(cena, client, db)
    monkeypatch.setattr(devolucao_erp, "_TRANSPORTE_ERP", _sem_resposta(erp, {"b113.20": 2}))
    r = await _mudar(client, cena.harry, numero, corpo)
    assert r.status_code == 503, r.text
    com = {**corpo, "retomar": r.json()["detail"]["retomar"]}
    assert (await _mudar(client, cena.harry, numero, com)).status_code == 200
    r = await _mudar(client, cena.harry, numero, com)
    assert r.status_code == 409, r.text
    det = r.json()["detail"]
    assert det["code"] in dp.JA_MUDOU and "retomar" not in det
    assert "salve de novo" not in det["message"]
    saldo = {k: v for k, v in _saldo(erp).items() if k.startswith("b113")}
    assert len(saldo) == 3 and set(saldo.values()) == {1}, (erp.entradas, erp.saidas)
    # Na parte B (`ja_no_estoque`, `pecas_mudaram`): o mesmo — sem retomar e sem "salve de novo".
    r = {"chave": "devolucao-peca:1:x:0123456789ab", "sku": "a004.pi"}
    for code in ("ja_no_estoque", "pecas_mudaram"):
        e = dp.PecaRecusada(409, code, "Já mudou.")
        dp._manter_retomar(e, r, [])
        assert e.duvida_chave is None and "salve de novo" not in e.message
        assert "abra o pedido de novo" in e.message
    e = dp.PecaRecusada(503, "estoque_fora", "Fora.")
    dp._manter_retomar(e, r, [])
    assert e.duvida_chave == r["chave"]


async def test_caso_misto_uma_entrou_outra_em_duvida_termina_certo(
    cena, quadro, client, db, monkeypatch
):
    """ "Todas" com 3 malas: a 1ª entra, a 2ª entra mas o Estoque não responde (dúvida). A 1ª é
    desfeita (Saída), a 2ª não (pode ter entrado). O reenvio com `retomar`: a 1ª ganha chave
    nova (+1 de novo), a 2ª repete a dela (o Estoque devolve o que já fez), a 3ª entra. Fim: +1
    em cada uma — nem zerada, nem em dobro."""
    import httpx

    from app.services import devolucao_erp

    numero = ML_NAO_CHEGOU[0]
    previa = {x["codigo"]: x for x in (await _get(client, cena.harry, numero)).json()["pecas"]}
    corpo_d = {
        "responsavel_id": str(cena.ana_id),
        "chegou": False,
        "o_que_aconteceu": dp.PROBLEMAS,
        "pecas": [],
    }
    assert (await _salvar(client, cena.harry, numero, corpo_d)).status_code == 200
    db.add(
        PedidoTransicao(
            origem_situacao_id=dp.PROBLEMAS,
            destino_situacao_id=dp.RESOLVIDO,
            estornar_contas=False,
            estornar_estoque=False,
            lancar_estoque=False,
            ativa=True,
        )
    )
    await db.commit()
    p = await _painel(client, cena.harry, numero)
    pecas = [
        {"peca": x["id"], "armazem": previa[x["codigo"]]["armazens"][0]["armazem"]}
        for x in p["pecas"]
    ]
    erp, sem_resposta = cena.erp, {"n": 0}

    def _estoque(request):
        resposta = erp(request)
        if request.url.path.endswith("/estoque/entradas"):
            sku = json.loads(request.content)["sku"]
            if sku.startswith("b113.20") and sem_resposta["n"] < 2:
                sem_resposta["n"] += 1
                raise httpx.ReadTimeout("sem resposta", request=request)
        return resposta

    monkeypatch.setattr(devolucao_erp, "_TRANSPORTE_ERP", httpx.MockTransport(_estoque))
    corpo = {"de": dp.PROBLEMAS, "para": dp.RESOLVIDO, "pecas": pecas}
    r = await _mudar(client, cena.harry, numero, corpo)
    assert r.status_code == 503, r.text
    retomar = r.json()["detail"]["retomar"]
    assert retomar["sku"].startswith("b113.20")
    # A 1ª (b113.16) foi desfeita; a 2ª, em dúvida, não: no Estoque só a 2ª ficou.
    assert list(_saldo(erp)) == [retomar["sku"]], (erp.entradas, erp.saidas)
    assert {x["situacao"]["id"] for x in (await _painel(client, cena.harry, numero))["pecas"]} == {
        dp.PROBLEMAS
    }
    r = await _mudar(client, cena.harry, numero, {**corpo, "retomar": retomar})
    assert r.status_code == 200, r.text
    assert {x["situacao"]["id"] for x in r.json()["pecas"]} == {dp.RESOLVIDO}
    saldo = _saldo(erp)
    assert len(saldo) == 3 and set(saldo.values()) == {1}, (erp.entradas, erp.saidas)


async def test_a_resposta_traz_o_chamado_e_o_erro_da_parte_c(cena, quadro, client, db, monkeypatch):
    """Costura com a C: o POST /situacao devolve o `chamado` do gancho; a C caindo não desfaz a
    peça e a resposta leva a frase dela (acao "erro") para o painel mostrar."""
    from app.services import chamados_cobranca as cc

    numero = await _shopee_salvo(cena, client)
    a004 = _peca(await _painel(client, cena.harry, numero), "a004")
    r = await _mudar(
        client, cena.harry, numero, {"de": dp.PERDIMENTO, "para": dp.PROBLEMAS, "peca": a004["id"]}
    )
    assert r.status_code == 200, r.text
    assert r.json()["chamado"]["acao"] in ("igual", "refeito"), r.json()["chamado"]

    async def _caiu(*_a, **_k):
        raise RuntimeError("a C caiu")

    monkeypatch.setattr(cc, "cobrar_devolucao", _caiu)
    db.add(
        PedidoTransicao(
            origem_situacao_id=dp.PROBLEMAS,
            destino_situacao_id=dp.PERDIMENTO,
            estornar_contas=False,
            estornar_estoque=False,
            lancar_estoque=False,
            ativa=True,
        )
    )
    await db.commit()
    r = await _mudar(
        client, cena.harry, numero, {"de": dp.PROBLEMAS, "para": dp.PERDIMENTO, "peca": a004["id"]}
    )
    assert r.status_code == 200, r.text
    assert r.json()["chamado"]["acao"] == "erro" and r.json()["chamado"]["texto"] == cc.FALHOU
    assert _peca(r.json(), "a004")["situacao"]["id"] == dp.PERDIMENTO  # a peça ficou gravada


async def test_resolver_do_painel_de_devolucoes_recusa_pedido_com_pecas(
    cena, quadro, client, db, monkeypatch
):
    """Conferência no ar da B (coordenadora, 14/12): a trava está em `mudar_situacao_manual`, mas
    nenhum teste passava pela rota. POST /api/devolucoes-painel/{pedido}/resolver com outra
    situação num pedido salvo pela B: 409 lancada_em_pedidos, o Bling não é chamado e nada muda."""
    from app.models import DevolucaoRastreio
    from app.routers import devolutions as antigo

    numero = await _shopee_salvo(cena, client)
    chamadas = []

    async def _bling(*a, **k):
        chamadas.append(("cliente", a, k))
        raise AssertionError("o Bling não pode ser chamado")

    async def _desvio(*a, **k):
        chamadas.append(("desvio", a, k))
        raise AssertionError("o Bling não pode ser chamado")

    monkeypatch.setattr(antigo, "_get_bling_client", _bling)
    monkeypatch.setattr(antigo, "mudar_situacao_com_desvio", _desvio)
    _login(client, cena.harry)
    r = await client.post(
        f"/api/devolucoes-painel/{numero}/resolver",
        json={"como_terminou": "Resolvido na mão", "situacao_id": dp.RESOLVIDO},
    )
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["code"] == "lancada_em_pedidos"
    assert chamadas == []
    assert await _situacao(db, numero) == str(dp.PERDIMENTO)
    rastreio = await db.get(DevolucaoRastreio, numero)
    assert rastreio is None or rastreio.resolvido_at is None  # não ficou resolvido


async def test_todas_confere_a_transicao_de_cada_peca_e_os_motivos(
    cena, quadro, client, db, monkeypatch
):
    numero = await _shopee_salvo(cena, client)
    p = await _painel(client, cena.harry, numero)
    a003, a004 = _peca(p, "a003"), _peca(p, "a004")
    # Pedido em Perdimento; "todas" para Problemas com a a003 (Resolvido → Problemas desligada).
    r = await _mudar(
        client,
        cena.harry,
        numero,
        {
            "de": dp.PERDIMENTO,
            "para": dp.PROBLEMAS,
            "pecas": [{"peca": a003["id"]}, {"peca": a004["id"]}],
        },
    )
    assert r.status_code == 409 and r.json()["detail"]["code"] == "destino_invalido"
    assert r.json()["detail"]["message"].startswith("a003: a troca Resolvido → Problemas")
    assert _peca(await _painel(client, cena.harry, numero), "a004")["situacao"]["id"] == (
        dp.PERDIMENTO
    )
    # Nota em emissão (o mesmo motivo do caminho de sempre): a peça também não muda.

    async def _nota(*_a, **_k):
        return ("nota_em_emissao", manual.TEXTOS["nota_em_emissao"])

    monkeypatch.setattr(manual, "_motivo", _nota)
    r = await _mudar(
        client,
        cena.harry,
        numero,
        {
            "de": dp.PERDIMENTO,
            "para": dp.PROBLEMAS,
            "peca": a004["id"],
            "pecas": [{"peca": a004["id"]}],
        },
    )
    assert r.status_code == 409 and r.json()["detail"]["code"] == "nota_em_emissao"
