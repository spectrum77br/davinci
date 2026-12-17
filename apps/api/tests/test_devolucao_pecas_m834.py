"""M-834 (13/12/2026) — Devolução por peça no DaVinci (parte B de 8 da "Devolução vai para
Pedidos"): a prévia e o Salvar da janela (GET/POST /api/pedidos-venda/{numero}/devolucao), a
situação do pedido pela pior peça (espelho + histórico, sem Bling), a REGRA SEM TAG nas entradas
e na reabilitação, a peça de uma vez (parte E), o fim da Manutenção (parte F), e o robô antigo, o
sync e a tela antiga deixando o pedido em paz. Os 4 exemplos reais do texto são casos.

O Estoque (ERP) é de mentira (o CSV de produtos lido e a rota de Entrada/Disponível); o Bling não
é chamado nunca (ele explode se for). Só dados FALSOS.
"""

# ruff: noqa: S608
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import func, select, text

from app.config import get_settings
from app.models import (
    BlingOrder,
    Devolution,
    Product,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    User,
    UserRole,
)
from app.models.pedido_situacao import PedidoSituacaoHistorico
from app.models.produto_cadastro import CHAVE_TAG_ENVIO
from app.security.jwt import issue_session_token
from app.services import devolucao_erp, erp_acesso
from app.services import devolucao_pecas as dp
from app.services import devolution_stock_return as dsr
from app.services import manutencao_finalizar as mf
from app.services import pedido_manutencao as pm
from app.services.atendimento import troca

# O cadastro de Serviços de verdade (M-832, parte A), antes de a fixture trocar por um de mentira.
_SERVICOS_REAIS = pm.servicos_do_cadastro

pytestmark = pytest.mark.asyncio
_SCHEMA = get_settings().database_schema
AGORA = datetime.now(UTC)
TAGS = (".cd", ".ci", ".dv", ".pi", ".ra", ".sp")
ROTA = "/api/pedidos-venda/{n}/devolucao"

# Os 4 pedidos reais do texto (o número do Bling é inventado; o do marketplace é o real).
SHOPEE = ("910001", "2612041TSXF7J8", [("dg060+a003+a004", 1)])
AMAZON = ("910002", "702-9728815-7495414", [("b098.16", 1), ("b098.20", 1), ("b098.24", 1)])
EXCLUIDO = ("910003", "2610095ATEW2M4", [("dg078", 1)])
ML_NAO_CHEGOU = ("910004", "2000015873341921", [("b113.16.20.24", 1)])

CUSTOS = {
    "dg060": "850",
    "a003": "40",
    "a004": "65",
    "dg078": "700",
    "dg079": "700",
    "b098.16": "90",
    "b098.20": "120",
    "b098.24": "150",
    "b113.16": "58",
    "b113.20": "130",
    "b113.24": "170",
}
NOMES = {
    "dg060": "Uranyx C68 Plus 16.128",
    "a003": "Uranyx Fone bluetooth",
    "a004": "Uranyx Relógio",
    "dg078": "Uranyx C3 16.128 - Preto",
    "dg079": "Uranyx C3 16.128 - Azul",
}


class _Erp:
    """O Estoque de mentira: a Entrada (com a chave do envio: a mesma chave não lança 2×) e o
    Disponível por código."""

    def __init__(self) -> None:
        self.entradas: list[tuple[str, int, str]] = []
        self.saidas: list[tuple[str, int, str]] = []
        self.chaves: set[str] = set()
        self.recusar: str | None = None
        self.recusar_sku: str | None = None
        self.recusar_saida = False
        self.fora = False
        self.disponivel: dict[str, int] = {"dg060.pi": 3, "a003.pi": 5}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.fora:
            raise httpx.ConnectError("fora do ar", request=request)
        if request.url.path == "/api/erp-local/estoque/saidas" and request.method == "POST":
            if self.recusar_saida:
                return httpx.Response(409, json={"code": "saldo", "message": "sem saldo"})
            chave = request.headers["Idempotency-Key"]
            if chave in self.chaves:
                return httpx.Response(200, json={"replayed": True})
            self.chaves.add(chave)
            corpo = json.loads(request.content)
            self.saidas.append((corpo["sku"], corpo["quantidade"], corpo["observacao"]))
            return httpx.Response(200, json={"ok": True})
        if request.url.path == "/api/erp-local/estoque/entradas" and request.method == "POST":
            corpo = json.loads(request.content)
            if self.recusar or self.recusar_sku == corpo["sku"]:
                msg = self.recusar or f"O {corpo['sku']} está inativo: ative no cadastro."
                return httpx.Response(409, json={"code": "inativo", "message": msg})
            chave = request.headers["Idempotency-Key"]
            if chave in self.chaves:
                return httpx.Response(200, json={"replayed": True})
            self.chaves.add(chave)
            self.entradas.append((corpo["sku"], corpo["quantidade"], corpo["observacao"]))
            return httpx.Response(200, json={"ok": True})
        if request.url.path == "/api/erp-local/estoque/disponivel":
            sku = request.url.params["sku"]
            if sku not in self.disponivel:
                return httpx.Response(404, json={"code": "produto"})
            return httpx.Response(200, json={"disponivel": self.disponivel[sku]})
        return httpx.Response(404, json={"code": "rota"})


def _no_estoque(sku: str, *, ativo=True, excluido=False) -> pm.NoEstoque:
    return pm.NoEstoque(
        ativo=ativo,
        excluido=excluido,
        custo=Decimal(CUSTOS.get(sku.split(".")[0] if sku.startswith("dg") else sku, "10")),
        nome=NOMES.get(sku, f"Produto {sku}"),
        sku=sku,
    )


@pytest_asyncio.fixture
async def visao(db):
    await db.execute(
        text(
            f"""
            CREATE OR REPLACE VIEW "{_SCHEMA}".vw_devolucoes AS
            SELECT bo.data AS data, bo.numero::text AS pedido_bling,
                   bo.numeroloja::text AS pedido_marketplace,
                   'Shopee Atlas'::text AS loja_nome,
                   NULL::bigint AS bling_loja_id, bo.item_codigo::text AS sku,
                   bo.item_descricao::text AS produto, bo.item_quantidade::int AS quantidade,
                   bo.id AS bling_order_item_id, NULL::text AS nome_destinatario,
                   NULL::text AS cep_destino, NULL::text AS endereco_destino,
                   NULL::text AS numero_destino, NULL::text AS complemento_destino,
                   NULL::text AS bairro_destino, NULL::text AS cidade_destino,
                   NULL::text AS uf_destino
            FROM "{_SCHEMA}".bling_orders bo
            WHERE bo.situacao IN ('83957', '83960', '83961', '83966', '84677', '545902')
            """
        )
    )
    await db.commit()
    yield
    await db.execute(text(f'DROP VIEW IF EXISTS "{_SCHEMA}".vw_devolucoes'))
    await db.commit()


@pytest_asyncio.fixture
async def cena(db, make_user, visao, monkeypatch):
    harry = await make_user(role=UserRole.ADMIN, email=f"harry-{uuid4().hex[:6]}@davinci-test.com")
    ana = await make_user(role=UserRole.USER, email=f"ana-{uuid4().hex[:6]}@davinci-test.com")
    sem = await make_user(role=UserRole.ADMIN, email=f"sem-{uuid4().hex[:6]}@davinci-test.com")
    liberados = frozenset({harry.email, sem.email})
    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: liberados)
    monkeypatch.setattr(troca, "pode_escrever", lambda u: u is not None and u.email == harry.email)

    tipo = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    db.add(tipo)
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tipo.id, nome=t) for t in TAGS)
    for sku, custo in CUSTOS.items():
        db.add(
            Product(
                user_id=harry.id,
                sku=sku,
                name=NOMES.get(sku, f"Mala {sku}"),
                stock=0,
                min_stock=0,
                situacao="A",
                cost_price=float(custo),
            )
        )
    for bid, (numero, mkt, itens) in enumerate((SHOPEE, AMAZON, EXCLUIDO, ML_NAO_CHEGOU), start=1):
        for i, (sku, qtd) in enumerate(itens):
            db.add(
                BlingOrder(
                    id=uuid4(),
                    numero=numero,
                    numeroloja=mkt,
                    bling_id=7700 + bid,
                    situacao="83957",
                    data=AGORA - timedelta(days=10),
                    item_index=i,
                    item_codigo=sku,
                    item_descricao=f"Produto {sku}",
                    item_quantidade=qtd,
                )
            )
    await db.commit()

    erp = _Erp()
    monkeypatch.setattr(devolucao_erp, "_TRANSPORTE_ERP", httpx.MockTransport(erp))
    estoque = {k: _no_estoque(k) for k in CUSTOS}
    estoque["dg078"] = _no_estoque("dg078", ativo=False, excluido=True)
    estoque.pop("dg079")
    estoque["dg079.pi"] = _no_estoque("dg079.pi", ativo=False, excluido=True)
    # A série "b" vai até o b113: o produto que veio no lugar da b098.20 nasce b114.20.
    leituras = {"estoque": estoque}

    async def _ler():
        return leituras["estoque"]

    monkeypatch.setattr(pm, "ler_estoque", _ler)

    async def _servicos(_s):
        return [
            SimpleNamespace(nome="Limpeza", centro=None, valor_maximo=Decimal("40.00")),
            SimpleNamespace(nome="Troca de película", centro=None, valor_maximo=Decimal("20.00")),
        ]

    monkeypatch.setattr(pm, "servicos_do_cadastro", _servicos)
    reabilitados: list[str] = []

    async def _reabilitar(sku):
        reabilitados.append(sku)

    monkeypatch.setattr(mf, "reabilitar_no_erp", _reabilitar)
    criados: list[tuple[str, dict]] = []

    async def _criar(user, corpo, sku, chave):
        criados.append((sku, corpo))
        return sku

    monkeypatch.setattr(dp, "_criar_produto_veio", _criar)

    async def _sem_bling(*_a, **_k):
        raise AssertionError("o Bling não pode ser chamado")

    monkeypatch.setattr(dsr, "_get_bling_client", _sem_bling)
    yield SimpleNamespace(
        harry_id=harry.id,
        ana_id=ana.id,
        harry=SimpleNamespace(open_id=harry.open_id, role=harry.role),
        ana=SimpleNamespace(open_id=ana.open_id, role=ana.role),
        sem=SimpleNamespace(open_id=sem.open_id, role=sem.role),
        erp=erp,
        leituras=leituras,
        reabilitados=reabilitados,
        criados=criados,
    )
    await db.execute(text(f'DELETE FROM "{_SCHEMA}".devolutions'))
    await db.execute(text(f'DELETE FROM "{_SCHEMA}".bling_orders'))
    await db.execute(text(f'DELETE FROM "{_SCHEMA}".products'))
    await db.commit()


def _login(client, user):
    token, _, _ = issue_session_token(sub=user.open_id, role=user.role.value)
    client.cookies.set(get_settings().cookie_name, token)


async def _get(client, user, numero):
    _login(client, user)
    return await client.get(ROTA.format(n=numero))


async def _salvar(client, user, numero, corpo, chave="tela-m834-0001"):
    _login(client, user)
    return await client.post(
        ROTA.format(n=numero), json=corpo, headers={"Idempotency-Key": chave} if chave else {}
    )


async def _situacao(db, numero) -> str | None:
    return await db.scalar(select(BlingOrder.situacao).where(BlingOrder.numero == numero).limit(1))


async def _historico(db, numero) -> list[PedidoSituacaoHistorico]:
    return list(
        (
            await db.execute(
                select(PedidoSituacaoHistorico)
                .where(PedidoSituacaoHistorico.numero == numero)
                .order_by(PedidoSituacaoHistorico.id)
            )
        )
        .scalars()
        .all()
    )


async def _linhas(db, numero) -> list[Devolution]:
    return list(
        (
            await db.execute(
                select(Devolution)
                .where(Devolution.pedido_bling == numero)
                .order_by(Devolution.created_at, Devolution.sku)
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )


def _chaves(previa) -> dict[str, str]:
    return {p["codigo"]: p["chave"] for p in previa["pecas"]}


def _corpo_shopee(chaves, responsavel, **extra):
    return {
        "responsavel_id": str(responsavel),
        "chegou": True,
        "video": "https://drive.example/video-dg060",
        "pecas": [
            {
                "chave": chaves["dg060"],
                "situacao_id": dp.MANUTENCAO,
                "fabrica": False,
                "servicos": [
                    {"nome": "Limpeza", "valor": 30},
                    {"nome": "Troca de película", "valor": "15,00"},
                ],
            },
            {"chave": chaves["a003"], "situacao_id": dp.RESOLVIDO, "armazem": ".pi"},
            {"chave": chaves["a004"], "situacao_id": dp.PERDIMENTO, "fabrica": False},
        ],
        **extra,
    }


# ================================================================ contas puras


async def test_valor_absurdo_e_recusado_sem_erro_500():
    for v in ("1e400", "100000000", "NaN", "abc"):
        with pytest.raises(ValueError):
            dp.dinheiro(v)
    assert dp.dinheiro("99.999.999,99") == Decimal("99999999.99")


async def test_pior_situacao_e_valor_a_cobrar():
    assert dp.pior_situacao([dp.MANUTENCAO, dp.RESOLVIDO, dp.PERDIMENTO]) == dp.PERDIMENTO
    assert dp.pior_situacao([dp.RESOLVIDO, dp.PROBLEMAS, dp.PERDIMENTO]) == dp.PROBLEMAS
    assert dp.pior_situacao([dp.RESOLVIDO, dp.MANUTENCAO]) == dp.MANUTENCAO
    assert dp.pior_situacao([dp.RESOLVIDO, dp.RESOLVIDO]) == dp.RESOLVIDO
    assert dp.pior_situacao([dp.ENTREGUE] * 3) == dp.ENTREGUE
    assert dp.pior_situacao([dp.ENTREGUE, dp.RESOLVIDO]) == dp.RESOLVIDO
    assert dp.pior_situacao([]) is None
    servs = [{"nome": "Limpeza", "valor": 30}, {"nome": "Película", "valor": "15,00"}]
    assert dp.valor_a_cobrar(dp.MANUTENCAO, True, False, 850, servs) == Decimal("45.00")
    assert dp.valor_a_cobrar(dp.MANUTENCAO, True, True, 850, servs) == Decimal("0.00")
    assert dp.valor_a_cobrar(dp.PERDIMENTO, True, False, 65, None) == Decimal("65.00")
    assert dp.valor_a_cobrar(dp.PERDIMENTO, True, True, 65, None) == Decimal("0.00")
    assert dp.valor_a_cobrar(dp.RESOLVIDO, True, None, 40, None) == Decimal("0.00")
    assert dp.valor_a_cobrar(dp.PROBLEMAS, False, None, 58, None) == Decimal("58.00")
    assert dp.valor_a_cobrar(dp.ENTREGUE, False, None, 58, None) == Decimal("0.00")
    assert dp.proximo_da_serie("a003", ["a003", "a030", "dg999"], manter_tamanho=False) == "a031"
    assert dp.proximo_da_serie("b098.20", ["b099.20", "b098.16"], manter_tamanho=True) == "b100.20"
    assert dp.armazens_da_peca("dg060", "Celular", TAGS) == [".ci", ".pi", ".ra", ".sp"]
    assert dp.armazens_da_peca("b098.16", "Mala", TAGS) == [".cd"]
    assert dp.codigo_da_entrada("dg060", ".pi", "Celular") == "dg060.pi"
    assert dp.codigo_da_entrada("b098.16", ".cd", "Mala") == "b098.16"


# ================================================================ a prévia (D abre a janela)


async def test_previa_pecas_sem_tag_armazens_e_servicos(cena, client):
    r = await _get(client, cena.harry, SHOPEE[0])
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["pode_salvar"] is True and d["motivo"] is None and d["salva"] is False
    assert d["situacao"] == {"id": dp.AGUARDANDO, "nome": "Aguardando Devolução"}
    assert d["pedido_marketplace"] == "2612041TSXF7J8"
    assert d["eu"] == str(cena.harry_id) and d["devolucao_em"] is None
    assert d["compra"] is not None and "total" in d
    assert [p["codigo"] for p in d["pecas"]] == ["dg060", "a003", "a004"]
    dg060 = d["pecas"][0]
    assert dg060["custo"] == 850.0 and dg060["celular"] is True and dg060["estoque"] == "ativo"
    arms = {a["armazem"]: a["disponivel"] for a in dg060["armazens"]}
    assert set(arms) == {".ci", ".pi", ".ra", ".sp"}  # celular nunca .cd/.dv
    assert arms[".pi"] == 3 and arms[".ci"] == 0
    assert d["servicos"] == [
        {"nome": "Limpeza", "valor_maximo": 40.0},
        {"nome": "Troca de película", "valor_maximo": 20.0},
    ]
    assert {u["id"] for u in d["responsaveis"]} >= {str(cena.harry_id), str(cena.ana_id)}
    # Quem não pode mudar a situação vê, mas não salva.
    r = await _get(client, cena.sem, SHOPEE[0])
    assert r.status_code == 200 and r.json()["pode_salvar"] is False


# ================================================================ exemplo 1: Shopee, kit


async def test_shopee_kit_manutencao_resolvido_perdimento(cena, client, db):
    numero = SHOPEE[0]
    chaves = _chaves((await _get(client, cena.harry, numero)).json())
    r = await _salvar(client, cena.harry, numero, _corpo_shopee(chaves, cena.ana_id))
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["repetido"] is False and d["devolucao_em"]
    assert d["situacao"] == {"id": dp.PERDIMENTO, "nome": "Perdimento"}
    assert d["observacao"] == "Devolução: dg060 Manutenção · a003 Resolvido · a004 Perdimento"
    assert d["cobrar"]["total"] == 110.0
    assert {c["codigo"]: c["valor"] for c in d["cobrar"]["pecas"]} == {"dg060": 45.0, "a004": 65.0}
    # Estoque: só a003, +1 no MESMO código no .pi; nada da dg060 nem da a004.
    assert cena.erp.entradas == [("a003.pi", 1, f"Devolução pedido {numero}")]
    assert cena.reabilitados == []
    # Espelho e histórico (sem Bling).
    assert await _situacao(db, numero) == str(dp.PERDIMENTO)
    hist = await _historico(db, numero)
    assert [(h.de_id, h.para_id, h.observacao) for h in hist] == [
        (dp.AGUARDANDO, dp.PERDIMENTO, d["observacao"])
    ]
    assert hist[0].origem == "davinci" and hist[0].usuario_id == cena.harry_id
    linhas = {dp.codigo_da_linha(r_, TAGS): r_ for r_ in await _linhas(db, numero)}
    dg060, a003, a004 = linhas["dg060"], linhas["a003"], linhas["a004"]
    assert dg060.peca_situacao_id == dp.MANUTENCAO and dg060.peca_fabrica is False
    # M-862: o Salvar grava a entrada em Manutenção só na peça que foi para lá.
    assert dg060.manutencao_entrou_em is not None
    assert a003.manutencao_entrou_em is None and a004.manutencao_entrou_em is None
    assert dg060.custo_manutencao == 45.0 and dg060.servico == "Limpeza, Troca de película"
    assert dg060.peca_valor_cobrar == Decimal("45.00")
    assert dg060.condicao_produto is None and dg060.motivo_devolucao is None
    assert a003.peca_armazem == ".pi" and a003.peca_entrada_sku == "a003.pi"
    assert a004.peca_custo == Decimal("65.00") and a004.peca_valor_cobrar == Decimal("65.00")
    for x in (dg060, a003, a004):
        assert x.link_abertura == "https://drive.example/video-dg060"
        assert x.peca_responsavel_id == cena.ana_id and x.peca_chegou is True

    # 2 cliques = 1 gravação; outro envio depois = recusa.
    r2 = await _salvar(client, cena.harry, numero, _corpo_shopee(chaves, cena.ana_id))
    assert r2.status_code == 200 and r2.json()["repetido"] is True
    assert len(cena.erp.entradas) == 1 and len(await _linhas(db, numero)) == 3
    r3 = await _salvar(
        client, cena.harry, numero, _corpo_shopee(chaves, cena.ana_id), chave="outra"
    )
    assert r3.status_code == 409 and r3.json()["detail"]["code"] == "ja_salva"
    # A prévia agora mostra as peças gravadas.
    p = (await _get(client, cena.harry, numero)).json()
    assert p["salva"] is True and p["pode_salvar"] is False
    assert p["devolucao_em"] == d["devolucao_em"]
    # A coluna da Pedidos (D): só o pedido com peça gravada aparece.
    assert await dp.devolucao_em_dos_pedidos(db, [numero, AMAZON[0]]) == {numero: d["devolucao_em"]}
    assert p["pecas"][0]["situacao"] == {"id": dp.MANUTENCAO, "nome": "Manutenção"}
    assert "Limpeza R$ 30,00 + Troca de película R$ 15,00" in p["pecas"][0]["detalhe"]
    assert p["pecas"][1]["detalhe"] == "+1 no .pi"


# ================================================================ exemplo 2: Amazon, malas


async def test_amazon_malas_resolvido_cd_produto_que_veio_e_fabrica(cena, client, db):
    numero = AMAZON[0]
    previa = (await _get(client, cena.harry, numero)).json()
    chaves = _chaves(previa)
    assert [a["armazem"] for a in previa["pecas"][0]["armazens"]] == [".cd"]
    corpo = {
        "responsavel_id": str(cena.harry_id),
        "chegou": True,
        "video": "https://drive.example/amazon",
        "pecas": [
            {"chave": chaves["b098.16"], "situacao_id": dp.RESOLVIDO, "armazem": ".cd"},
            {
                "chave": chaves["b098.20"],
                "situacao_id": dp.PERDIMENTO,
                "fabrica": False,
                "produto_veio": {"armazem": ".cd", "name": "Mala PP 20 Verde", "sku": "x999"},
            },
            {
                "chave": chaves["b098.24"],
                "situacao_id": dp.MANUTENCAO,
                "fabrica": True,
                "servicos": [{"nome": "Limpeza", "valor": 20}],
            },
        ],
    }
    r = await _salvar(client, cena.harry, numero, corpo)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["situacao"]["id"] == dp.PERDIMENTO
    assert d["cobrar"]["total"] == 120.0  # b098.24 de fábrica: fora
    # O produto que veio nasce com o código seguinte da série (o sku do corpo não vale).
    assert cena.criados == [("b114.20", {"name": "Mala PP 20 Verde"})]
    assert cena.erp.entradas == [
        ("b098.16", 1, f"Devolução pedido {numero}"),
        ("b114.20", 1, f"Devolução pedido {numero}"),
    ]
    linhas = {r_.sku: r_ for r_ in await _linhas(db, numero)}
    assert linhas["b098.20"].peca_produto_veio == "b114.20"
    assert linhas["b098.24"].peca_valor_cobrar == Decimal("0.00")


async def test_celular_nunca_no_cd(cena, client, db):
    numero = SHOPEE[0]
    chaves = _chaves((await _get(client, cena.harry, numero)).json())
    corpo = _corpo_shopee(chaves, cena.ana_id)
    corpo["pecas"][1]["armazem"] = ".cd"
    r = await _salvar(client, cena.harry, numero, corpo)
    assert r.status_code == 422 and "nunca vai para .cd" in r.json()["detail"]["message"]
    assert cena.erp.entradas == [] and await _linhas(db, numero) == []


# ================================================================ exemplo 3: excluído volta


async def test_excluido_sem_tag_volta_ativo_com_vendas_sim(cena, client, db):
    numero = EXCLUIDO[0]
    previa = (await _get(client, cena.harry, numero)).json()
    peca = previa["pecas"][0]
    assert peca["estoque"] == "excluido"
    assert peca["aviso"].startswith("dg078 está excluído. Ao salvar ele volta ativo")
    corpo = {
        "responsavel_id": str(cena.harry_id),
        "chegou": True,
        "video": "https://drive.example/dg078",
        "pecas": [{"chave": peca["chave"], "situacao_id": dp.RESOLVIDO, "armazem": ".pi"}],
    }
    r = await _salvar(client, cena.harry, numero, corpo)
    assert r.status_code == 200, r.text
    assert r.json()["situacao"]["id"] == dp.RESOLVIDO
    assert cena.reabilitados == ["dg078"]
    assert cena.erp.entradas == [("dg078.pi", 1, f"Devolução pedido {numero}")]
    regra = await db.get(ProdutoRegra, "dg078", populate_existing=True)
    assert regra is not None and regra.vendas is True


async def test_registro_com_tag_parado_e_recusado(cena, client, db):
    """REGRA SEM TAG: só o código sem tag volta; o registro com tag parado é recusado."""
    numero = EXCLUIDO[0]
    await db.execute(
        text(f"UPDATE \"{_SCHEMA}\".bling_orders SET item_codigo='dg079' WHERE numero=:n"),
        {"n": numero},
    )
    await db.commit()
    peca = (await _get(client, cena.harry, numero)).json()["pecas"][0]
    assert peca["codigo"] == "dg079" and "tem tag no código" in peca["aviso"]
    corpo = {
        "responsavel_id": str(cena.harry_id),
        "chegou": True,
        "video": "https://drive.example/dg079",
        "pecas": [{"chave": peca["chave"], "situacao_id": dp.RESOLVIDO, "armazem": ".pi"}],
    }
    r = await _salvar(client, cena.harry, numero, corpo)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "codigo_com_tag"
    assert "dg079.pi" in r.json()["detail"]["message"]
    assert cena.reabilitados == [] and cena.erp.entradas == []
    assert await _linhas(db, numero) == [] and await _situacao(db, numero) == "83957"


# ================================================================ exemplo 4: ML, não chegou


async def test_ml_nao_chegou_problemas_cobra_o_custo(cena, client, db):
    numero = ML_NAO_CHEGOU[0]
    previa = (await _get(client, cena.harry, numero)).json()
    assert [p["codigo"] for p in previa["pecas"]] == ["b113.16", "b113.20", "b113.24"]
    corpo = {
        "responsavel_id": str(cena.ana_id),
        "chegou": False,
        "o_que_aconteceu": dp.PROBLEMAS,
        "pecas": [],
    }
    r = await _salvar(client, cena.harry, numero, corpo)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["situacao"]["id"] == dp.PROBLEMAS
    assert d["cobrar"]["total"] == 358.0
    assert sorted(c["valor"] for c in d["cobrar"]["pecas"]) == [58.0, 130.0, 170.0]
    assert cena.erp.entradas == [] and cena.reabilitados == []
    linhas = await _linhas(db, numero)
    assert {x.peca_situacao_id for x in linhas} == {dp.PROBLEMAS}
    assert all(x.peca_chegou is False and x.peca_fabrica is None for x in linhas)
    assert all(x.link_abertura is None for x in linhas)


async def test_nao_chegou_recusa_manutencao_e_resolvido(cena, client, db):
    numero = ML_NAO_CHEGOU[0]
    for sit in (dp.MANUTENCAO, dp.RESOLVIDO):
        corpo = {"responsavel_id": str(cena.ana_id), "chegou": False, "o_que_aconteceu": sit}
        r = await _salvar(client, cena.harry, numero, corpo)
        assert r.status_code == 422, r.text
        assert "só quando o pacote chegou" in r.json()["detail"]["message"]
    corpo = {"responsavel_id": str(cena.ana_id), "chegou": False, "o_que_aconteceu": dp.ENTREGUE}
    r = await _salvar(client, cena.harry, numero, corpo)
    assert r.status_code == 200 and r.json()["situacao"]["id"] == dp.ENTREGUE
    assert r.json()["cobrar"]["total"] == 0.0


# ================================================================ recusas: nada gravado


async def test_recusas_nada_gravado(cena, client, db):
    numero = SHOPEE[0]
    chaves = _chaves((await _get(client, cena.harry, numero)).json())
    # Valor acima do máximo do cadastro.
    corpo = _corpo_shopee(chaves, cena.ana_id)
    corpo["pecas"][0]["servicos"][0]["valor"] = 41
    r = await _salvar(client, cena.harry, numero, corpo)
    assert r.status_code == 422 and r.json()["detail"]["message"] == "Limpeza: máximo R$ 40,00"
    # Serviço fora do cadastro.
    corpo = _corpo_shopee(chaves, cena.ana_id)
    corpo["pecas"][0]["servicos"] = [{"nome": "Pintura", "valor": 10}]
    r = await _salvar(client, cena.harry, numero, corpo)
    assert r.status_code == 422
    # Vídeo que não é link (17/12/2026: sem vídeo pode); sem fábrica; peça faltando; sem chave;
    # sem permissão.
    r = await _salvar(client, cena.harry, numero, _corpo_shopee(chaves, cena.ana_id, video="v1"))
    assert r.status_code == 422 and "vídeo" in r.json()["detail"]["message"]
    corpo = _corpo_shopee(chaves, cena.ana_id)
    del corpo["pecas"][2]["fabrica"]
    assert (await _salvar(client, cena.harry, numero, corpo)).status_code == 422
    corpo = _corpo_shopee(chaves, cena.ana_id)
    corpo["pecas"].pop()
    r = await _salvar(client, cena.harry, numero, corpo)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "pecas_mudaram"
    r = await _salvar(client, cena.harry, numero, _corpo_shopee(chaves, cena.ana_id), chave=None)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "sem_chave"
    r = await _salvar(client, cena.sem, numero, _corpo_shopee(chaves, cena.ana_id))
    assert r.status_code == 403
    # Estoque fora: 503; Estoque recusa a entrada: 409.
    cena.leituras["estoque"] = None
    r = await _salvar(client, cena.harry, numero, _corpo_shopee(chaves, cena.ana_id))
    assert r.status_code == 503 and r.json()["detail"]["code"] == "estoque_fora"
    cena.leituras["estoque"] = {k: _no_estoque(k) for k in CUSTOS}
    cena.erp.recusar = "O a003 está inativo: ative no cadastro."
    r = await _salvar(client, cena.harry, numero, _corpo_shopee(chaves, cena.ana_id))
    assert r.status_code == 409 and r.json()["detail"]["code"] == "estoque_recusou"
    cena.erp.recusar = None
    cena.erp.fora = True
    r = await _salvar(client, cena.harry, numero, _corpo_shopee(chaves, cena.ana_id))
    assert r.status_code == 503
    assert await _linhas(db, numero) == []
    assert await _situacao(db, numero) == "83957"
    assert await _historico(db, numero) == []


async def test_chegou_sem_video_salva(cena, client, db):
    """17/12/2026 (Eduardo: "tire a obrigatoriedade do video devolução"): com o pacote chegou e
    sem vídeo, a devolução salva igual, sem link nas peças."""
    numero = SHOPEE[0]
    chaves = _chaves((await _get(client, cena.harry, numero)).json())
    # A tela manda null sem vídeo ("" vale o mesmo: services/devolucao_pecas._video).
    r = await _salvar(client, cena.harry, numero, _corpo_shopee(chaves, cena.ana_id, video=None))
    assert r.status_code == 200, r.text
    assert r.json()["situacao"] == {"id": dp.PERDIMENTO, "nome": "Perdimento"}
    linhas = await _linhas(db, numero)
    assert len(linhas) == 3
    assert all(x.link_abertura is None and x.peca_chegou is True for x in linhas)
    assert cena.erp.entradas == [("a003.pi", 1, f"Devolução pedido {numero}")]


async def test_so_em_aguardando_e_nao_mistura_com_a_tela_antiga(cena, client, db):
    numero = SHOPEE[0]
    chaves = _chaves((await _get(client, cena.harry, numero)).json())
    await db.execute(
        text(f"UPDATE \"{_SCHEMA}\".bling_orders SET situacao='545902' WHERE numero=:n"),
        {"n": numero},
    )
    await db.commit()
    r = await _salvar(client, cena.harry, numero, _corpo_shopee(chaves, cena.ana_id))
    assert r.status_code == 409 and r.json()["detail"]["code"] == "nao_aguardando"
    await db.execute(
        text(f"UPDATE \"{_SCHEMA}\".bling_orders SET situacao='83957' WHERE numero=:n"),
        {"n": numero},
    )
    db.add(
        Devolution(pedido_bling=numero, conta="Shopee Atlas", sku="dg060", condicao_produto="Novo")
    )
    await db.commit()
    r = await _salvar(client, cena.harry, numero, _corpo_shopee(chaves, cena.ana_id))
    assert r.status_code == 409 and r.json()["detail"]["code"] == "lancada_na_tela_antiga"


# ============================================================ E: uma peça; F: o fim da Manutenção


async def _shopee_salvo(cena, client):
    numero = SHOPEE[0]
    chaves = _chaves((await _get(client, cena.harry, numero)).json())
    r = await _salvar(client, cena.harry, numero, _corpo_shopee(chaves, cena.ana_id))
    assert r.status_code == 200, r.text
    return numero, {p["codigo"]: p for p in r.json()["pecas"]}


async def test_gravar_uma_peca_e_finalizar_a_manutencao(cena, client, db):
    numero, pecas = await _shopee_salvo(cena, client)
    # A peça em Manutenção só sai pela F.
    with pytest.raises(dp.PecaRecusada) as e:
        await dp.gravar_peca(
            db, numero, pecas["dg060"]["id"], situacao_id=dp.RESOLVIDO, armazem=".pi"
        )
    assert e.value.code == "em_manutencao"
    await db.rollback()
    # O Relógio apareceu: a004 Perdimento → Resolvido no .pi; o pedido passa a Manutenção.
    rec = await dp.gravar_peca(
        db,
        numero,
        pecas["a004"]["chave"],
        situacao_id=dp.RESOLVIDO,
        armazem=".pi",
        observacao="achado na caixa",
        usuario_id=cena.harry_id,
        usuario_nome="harry",
    )
    await db.commit()
    assert rec["para"] == dp.MANUTENCAO and rec["mudou"] is True
    assert rec["observacao"] == "Devolução: a004 Resolvido · achado na caixa"
    assert ("a004.pi", 1, f"Devolução pedido {numero}") in cena.erp.entradas
    assert await _situacao(db, numero) == str(dp.MANUTENCAO)
    a004 = next(x for x in await _linhas(db, numero) if x.sku == "a004")
    assert a004.peca_valor_cobrar == Decimal("0.00")
    # F finaliza a dg060: Resolvido; todas Resolvido → o pedido vai para Resolvido.
    dg060 = next(x for x in await _linhas(db, numero) if x.sku == "dg060")
    rec = await dp.finalizar_manutencao_da_peca(
        db, dg060.id, usuario_id=cena.harry_id, usuario_nome="harry"
    )
    await db.commit()
    assert rec["situacao"] == {"id": dp.RESOLVIDO, "nome": "Resolvido"}
    assert rec["observacao"] == "Devolução: dg060 Resolvido · manutenção finalizada"
    dg060 = next(x for x in await _linhas(db, numero) if x.sku == "dg060")
    assert dg060.peca_valor_cobrar == Decimal("45.00")  # o chamado segue cobrando os serviços
    hist = await _historico(db, numero)
    assert [h.para_id for h in hist] == [dp.PERDIMENTO, dp.MANUTENCAO, dp.RESOLVIDO]


async def test_finalizar_com_outra_peca_pior_segue_nela(cena, client, db):
    numero, _ = await _shopee_salvo(cena, client)
    dg060 = next(x for x in await _linhas(db, numero) if x.sku == "dg060")
    rec = await dp.finalizar_manutencao_da_peca(db, dg060.id)
    await db.commit()
    assert rec["para"] == dp.PERDIMENTO and rec["pior_peca"] == "a004"
    assert rec["mudou"] is False  # de = para: "só observação" no histórico
    hist = await _historico(db, numero)
    assert (hist[-1].de_id, hist[-1].para_id) == (dp.PERDIMENTO, dp.PERDIMENTO)


async def test_pecas_salvas_para_o_painel(cena, client, db):
    numero, _ = await _shopee_salvo(cena, client)
    pecas = await dp.pecas_salvas(db, numero)
    assert [(p["codigo"], p["situacao"]["nome"]) for p in pecas] == [
        ("dg060", "Manutenção"),
        ("a003", "Resolvido"),
        ("a004", "Perdimento"),
    ]
    assert pecas[2]["detalhe"] == "cobrado R$ 65,00 (custo)"
    assert await dp.pecas_salvas(db, AMAZON[0]) == []


# ============================================================ o robô antigo, o sync e a tela antiga


async def test_robo_antigo_pula_o_pedido(cena, client, db):
    numero, _ = await _shopee_salvo(cena, client)
    assert await dsr.apply_order_situacao(db, numero) is None  # e o Bling não foi chamado


async def test_sync_nao_troca_a_situacao_do_pedido_com_pecas(cena, client, db):
    from app.services import bling_orders

    numero, _ = await _shopee_salvo(cena, client)
    antes = len(await _historico(db, numero))
    raw = {
        "id": 7701,
        "numero": int(numero),  # o Bling manda inteiro
        "numeroLoja": SHOPEE[1],
        "data": "2026-12-03",
        "situacao": {"id": 83957},
        "itens": [{"codigo": "dg060+a003+a004", "quantidade": 1, "descricao": "kit"}],
    }
    await bling_orders.upsert_order(db, raw)
    await db.commit()
    assert await _situacao(db, numero) == str(dp.PERDIMENTO)
    assert len(await _historico(db, numero)) == antes  # sem "Fora do DaVinci"
    # Uma releitura que leu o espelho antes do Salvar e gravou depois (Aguardando): a próxima
    # releitura devolve a situação das peças, sem linha "Fora do DaVinci".
    await db.execute(
        text("UPDATE bling_orders SET situacao = '83957' WHERE numero = :n"), {"n": numero}
    )
    await db.commit()
    await bling_orders.upsert_order(db, raw)
    await db.commit()
    assert await _situacao(db, numero) == str(dp.PERDIMENTO)
    assert len(await _historico(db, numero)) == antes
    # Pedido sem peça: como hoje (a situação do Bling entra).
    raw2 = {
        **raw,
        "id": 7703,
        "numero": int(EXCLUIDO[0]),
        "numeroLoja": EXCLUIDO[1],
        "situacao": {"id": 545902},
        "itens": [{"codigo": "dg078", "quantidade": 1}],
    }
    await bling_orders.upsert_order(db, raw2)
    await db.commit()
    assert await _situacao(db, EXCLUIDO[0]) == "545902"


async def test_tela_antiga_nao_mexe_na_peca(cena, client, db):
    numero, pecas = await _shopee_salvo(cena, client)
    _login(client, cena.harry)
    r = await client.patch(f"/api/devolutions/{pecas['a003']['id']}", json={"observacao": "x"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "lancada_em_pedidos"
    r = await client.delete(f"/api/devolutions/{pecas['a003']['id']}")
    assert r.status_code == 409


async def test_manutencao_lista_a_peca_nova(cena, client, db):
    numero, pecas = await _shopee_salvo(cena, client)
    _login(client, cena.harry)
    r = await client.get("/api/pedidos-venda/manutencao")
    assert r.status_code == 200, r.text
    ids = {i["id"] for i in r.json()["itens"]}
    assert pecas["dg060"]["id"] in ids
    assert pecas["a003"]["id"] not in ids and pecas["a004"]["id"] not in ids
    total = await db.scalar(select(func.count()).select_from(Devolution))
    assert total == 3


# ================================================================ falha no meio: o Estoque desfaz


async def test_falha_depois_da_entrada_desfaz_no_estoque(cena, client, db, monkeypatch):
    from app.services import espelho_situacao

    numero = SHOPEE[0]
    chaves = _chaves((await _get(client, cena.harry, numero)).json())

    async def _nao_gravou(*_a, **_k):
        return False

    original = espelho_situacao.adiantar_situacao
    monkeypatch.setattr(espelho_situacao, "adiantar_situacao", _nao_gravou)
    r = await _salvar(client, cena.harry, numero, _corpo_shopee(chaves, cena.ana_id))
    assert r.status_code == 503 and r.json()["detail"]["code"] == "situacao_falhou"
    assert "Nada foi gravado" in r.json()["detail"]["message"]
    # a003 entrou e saiu (a Saída desfaz); nada no DaVinci.
    assert [x[0] for x in cena.erp.entradas] == ["a003.pi"]
    assert [x[0] for x in cena.erp.saidas] == ["a003.pi"]
    assert "desfeita" in cena.erp.saidas[0][2]
    assert await _linhas(db, numero) == [] and await _situacao(db, numero) == str(dp.AGUARDANDO)
    # Salvar de novo (o MESMO envio) lança de novo, uma vez: no fim, +1 só.
    monkeypatch.setattr(espelho_situacao, "adiantar_situacao", original)
    r = await _salvar(client, cena.harry, numero, _corpo_shopee(chaves, cena.ana_id))
    assert r.status_code == 200, r.text
    assert [x[0] for x in cena.erp.entradas] == ["a003.pi", "a003.pi"]
    assert len(cena.erp.saidas) == 1


async def test_saida_que_nao_desfaz_avisa_e_produto_criado_avisa(cena, client, db):
    numero = AMAZON[0]
    chaves = _chaves((await _get(client, cena.harry, numero)).json())
    corpo = {
        "responsavel_id": str(cena.harry_id),
        "chegou": True,
        "video": "https://drive.example/amazon",
        "pecas": [
            {"chave": chaves["b098.16"], "situacao_id": dp.RESOLVIDO, "armazem": ".cd"},
            {
                "chave": chaves["b098.20"],
                "situacao_id": dp.PERDIMENTO,
                "fabrica": False,
                "produto_veio": {"armazem": ".cd", "name": "Mala PP 20 Verde"},
            },
            {"chave": chaves["b098.24"], "situacao_id": dp.RESOLVIDO, "armazem": ".cd"},
        ],
    }
    # A entrada do produto que veio (a última) é recusada e a Saída de desfazer também.
    cena.erp.recusar_sku = "b114.20"
    cena.erp.recusar_saida = True
    r = await _salvar(client, cena.harry, numero, corpo)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "estoque_recusou"
    msg = r.json()["detail"]["message"]
    assert "ATENÇÃO: não deu para desfazer a entrada de b098.24, b098.16" in msg
    assert "O produto b114.20 já foi criado no Estoque" in msg
    assert await _linhas(db, numero) == []


async def test_gravar_peca_nao_entra_duas_vezes(cena, client, db):
    numero, pecas = await _shopee_salvo(cena, client)
    with pytest.raises(dp.PecaRecusada) as e:
        await dp.gravar_peca(
            db,
            numero,
            pecas["a003"]["id"],
            situacao_id=dp.RESOLVIDO,
            armazem=".sp",
            usuario_id=cena.harry_id,
            usuario_nome="harry",
        )
    assert e.value.code == "ja_no_estoque" and "a003.pi" in e.value.message
    await db.rollback()
    assert [x[0] for x in cena.erp.entradas] == ["a003.pi"]


async def test_previa_depois_de_salvo_em_perdimento_mostra_as_pecas(cena, client, db):
    # A vw_devolucoes de produção não lista Perdimento: a prévia vem das peças gravadas.
    numero, _ = await _shopee_salvo(cena, client)
    assert await _situacao(db, numero) == str(dp.PERDIMENTO)
    d = (await _get(client, cena.harry, numero)).json()
    assert [p["codigo"] for p in d["pecas"]] == ["dg060", "a003", "a004"]
    assert d["pedido_marketplace"] == SHOPEE[1] and d["conta"]
    assert d["pecas"][0]["celular"] is True and d["pecas"][2]["valor_cobrar"] == 65.0


async def test_erro_depois_do_commit_nao_desfaz_o_estoque(cena, client, db, monkeypatch):
    numero = SHOPEE[0]
    chaves = _chaves((await _get(client, cena.harry, numero)).json())
    harry = await db.get(User, cena.harry_id)

    async def _quebra(*_a, **_k):
        raise RuntimeError("caiu ao montar a resposta")

    monkeypatch.setattr(dp, "_resultado", _quebra)
    with pytest.raises(RuntimeError):
        await dp.salvar(
            db, numero, _corpo_shopee(chaves, cena.ana_id), chave="depois-do-commit", user=harry
        )
    # Gravado: a Entrada fica (nada de Saída) e as peças estão lá.
    assert [x[0] for x in cena.erp.entradas] == ["a003.pi"] and cena.erp.saidas == []
    assert len(await _linhas(db, numero)) == 3


async def test_numero_repetido_em_outro_pedido_nao_pega_a_situacao(cena, client, db):
    numero, _ = await _shopee_salvo(cena, client)
    assert {r.peca_bling_id for r in await _linhas(db, numero)} == {7701}
    assert await dp.situacao_pelas_pecas(db, int(numero), 7701) == dp.PERDIMENTO
    assert await dp.situacao_pelas_pecas(db, numero, 990001) is None  # outro pedido, mesmo nº
    assert await dp.situacao_pelas_pecas(db, numero) == dp.PERDIMENTO


# ================================================================ auditoria da coordenadora (23:30)


async def test_resolver_e_status_bling_recusam_pedido_com_peca(cena, client, db):
    from fastapi import HTTPException

    from app.routers import devolutions as antigo

    numero, _ = await _shopee_salvo(cena, client)
    harry = await db.get(User, cena.harry_id)
    # mudar_situacao_manual é o caminho do seletor Status Bling e do Resolver do painel novo.
    with pytest.raises(HTTPException) as e:
        await antigo.mudar_situacao_manual(db, harry, numero, dp.RESOLVIDO)
    assert e.value.status_code == 409 and e.value.detail["code"] == "lancada_em_pedidos"
    assert await _situacao(db, numero) == str(dp.PERDIMENTO)  # o Bling nem foi chamado


async def test_reabilitado_e_entrada_recusada_avisa_que_voltou_ativo(cena, client, db):
    numero = EXCLUIDO[0]
    peca = (await _get(client, cena.harry, numero)).json()["pecas"][0]
    cena.erp.recusar_sku = "dg078.pi"
    corpo = {
        "responsavel_id": str(cena.harry_id),
        "chegou": True,
        "video": "https://drive.example/dg078",
        "pecas": [{"chave": peca["chave"], "situacao_id": dp.RESOLVIDO, "armazem": ".pi"}],
    }
    r = await _salvar(client, cena.harry, numero, corpo)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "estoque_recusou"
    msg = r.json()["detail"]["message"]
    assert "O dg078 voltou ativo no Estoque" in msg and "Nada foi gravado" not in msg
    assert await _linhas(db, numero) == []


async def test_gravar_pecas_todas_tudo_ou_nada(cena, client, db):
    numero = ML_NAO_CHEGOU[0]
    corpo = {
        "responsavel_id": str(cena.ana_id),
        "chegou": False,
        "o_que_aconteceu": dp.PROBLEMAS,
        "pecas": [],
    }
    assert (await _salvar(client, cena.harry, numero, corpo)).status_code == 200
    d = (await _get(client, cena.harry, numero)).json()
    # O pedido salvo traz os armazéns (mala: só .cd) para o painel da E.
    assert [[a["armazem"] for a in p["armazens"]] for p in d["pecas"]] == [[".cd"]] * 3
    itens = [
        {"peca_id": p["id"], "situacao_id": dp.RESOLVIDO, "armazem": ".cd"} for p in d["pecas"]
    ]
    harry = await db.get(User, cena.harry_id)
    # A 3ª Entrada é recusada: as duas primeiras saem (Saída) e nada muda no DaVinci.
    cena.erp.recusar_sku = "b113.24"
    with pytest.raises(dp.PecaRecusada) as e:
        await dp.gravar_pecas(
            db,
            numero,
            itens,
            usuario_id=cena.harry_id,
            usuario_nome="harry",
            user=harry,
            confirmar=True,
        )
    assert e.value.code == "estoque_recusou" and "Nada foi gravado" in e.value.message
    assert [x[0] for x in cena.erp.entradas] == ["b113.16", "b113.20"]
    assert [x[0] for x in cena.erp.saidas] == ["b113.20", "b113.16"]
    assert {x.peca_situacao_id for x in await _linhas(db, numero)} == {dp.PROBLEMAS}
    # Sem recusa: as 3 numa gravação só, UMA linha no histórico.
    cena.erp.recusar_sku = None
    antes = len(await _historico(db, numero))
    rec = await dp.gravar_pecas(
        db,
        numero,
        itens,
        usuario_id=cena.harry_id,
        usuario_nome="harry",
        user=harry,
        confirmar=True,
    )
    assert rec["para"] == dp.RESOLVIDO and len(rec["pecas"]) == 3
    assert (
        rec["observacao"] == "Devolução: b113.16 Resolvido · b113.20 Resolvido · b113.24 Resolvido"
    )
    assert len(await _historico(db, numero)) == antes + 1
    assert {x.peca_situacao_id for x in await _linhas(db, numero)} == {dp.RESOLVIDO}


async def test_com_o_cadastro_de_servicos_real_da_parte_a(cena, client, db, monkeypatch):
    from app.models import PedidoServico

    db.add_all(
        [
            PedidoServico(nome="Limpeza", valor_maximo=Decimal("40.00")),
            PedidoServico(nome="Troca de película", valor_maximo=Decimal("20.00")),
        ]
    )
    await db.commit()
    try:
        monkeypatch.setattr(pm, "servicos_do_cadastro", _SERVICOS_REAIS)
        numero = SHOPEE[0]
        d = (await _get(client, cena.harry, numero)).json()
        assert d["servicos"] == [
            {"nome": "Limpeza", "valor_maximo": 40.0},
            {"nome": "Troca de película", "valor_maximo": 20.0},
        ]
        chaves = _chaves(d)
        corpo = _corpo_shopee(chaves, cena.ana_id)
        corpo["pecas"][0]["servicos"] = [{"nome": "limpeza", "valor": 41}]
        r = await _salvar(client, cena.harry, numero, corpo, chave="real-1")
        assert r.status_code == 422 and "Limpeza: máximo R$ 40,00" in r.json()["detail"]["message"]
        r = await _salvar(
            client, cena.harry, numero, _corpo_shopee(chaves, cena.ana_id), chave="real-2"
        )
        assert r.status_code == 200, r.text
        assert r.json()["cobrar"]["total"] == 110.0
    finally:
        # A fixture não limpa o cadastro de Serviços: sem isto, o teste seguinte vê os 2.
        await db.rollback()
        await db.execute(
            text(f'DELETE FROM "{_SCHEMA}".pedido_servicos WHERE nome IN (:a, :b)'),
            {"a": "Limpeza", "b": "Troca de película"},
        )
        await db.commit()


# ===================================== Entrada em dúvida: o reenvio com `retomar` (14/12)


def _sem_resposta_nas_entradas(erp, sku, vezes=2):
    """O Estoque faz a Entrada de `sku` (ou devolve o que já fez), mas a resposta não volta."""
    falta = {"n": vezes}

    def _estoque(request):
        resposta = erp(request)
        if (
            request.url.path.endswith("/estoque/entradas")
            and falta["n"] > 0
            and json.loads(request.content)["sku"] == sku
        ):
            falta["n"] -= 1
            raise httpx.ReadTimeout("sem resposta", request=request)
        return resposta

    return httpx.MockTransport(_estoque)


def _saldo(erp, sku):
    return sum(1 for e in erp.entradas if e[0] == sku) - sum(1 for s in erp.saidas if s[0] == sku)


async def test_salvar_com_entrada_em_duvida_o_reenvio_com_retomar_nao_poe_mais_um(
    cena, client, db, monkeypatch
):
    numero = SHOPEE[0]
    chaves = _chaves((await _get(client, cena.harry, numero)).json())
    monkeypatch.setattr(
        devolucao_erp, "_TRANSPORTE_ERP", _sem_resposta_nas_entradas(cena.erp, "a003.pi")
    )
    corpo = _corpo_shopee(chaves, cena.ana_id)
    r = await _salvar(client, cena.harry, numero, corpo, chave="duvida-1")
    assert r.status_code == 503, r.text
    det = r.json()["detail"]
    assert det["retomar"]["sku"] == "a003.pi"
    assert "NÃO feche esta janela" in det["message"] and "salve de novo aqui" in det["message"]
    assert _saldo(cena.erp, "a003.pi") == 1 and await _linhas(db, numero) == []
    # A mesma janela salva de novo (mesma Idempotency-Key) com o `retomar`: o Estoque devolve o
    # que já fez.
    r = await _salvar(client, cena.harry, numero, {**corpo, "retomar": det["retomar"]}, "duvida-1")
    assert r.status_code == 200, r.text
    assert _saldo(cena.erp, "a003.pi") == 1
    assert r.json()["situacao"]["id"] == dp.PERDIMENTO


async def test_gravar_pecas_misto_duvida_e_recusa_depois_de_retomar(cena, client, db, monkeypatch):
    numero = ML_NAO_CHEGOU[0]
    corpo = {
        "responsavel_id": str(cena.ana_id),
        "chegou": False,
        "o_que_aconteceu": dp.PROBLEMAS,
        "pecas": [],
    }
    assert (await _salvar(client, cena.harry, numero, corpo)).status_code == 200
    d = (await _get(client, cena.harry, numero)).json()
    itens = [
        {"peca_id": p["id"], "situacao_id": dp.RESOLVIDO, "armazem": ".cd"} for p in d["pecas"]
    ]
    erp = cena.erp
    monkeypatch.setattr(
        devolucao_erp, "_TRANSPORTE_ERP", _sem_resposta_nas_entradas(erp, "b113.20")
    )
    kw = {
        "usuario_id": cena.harry_id,
        "usuario_nome": "harry",
        "user": await db.get(User, cena.harry_id),
        "confirmar": True,
    }

    def saldos():
        return tuple(_saldo(erp, s) for s in ("b113.16", "b113.20", "b113.24"))

    # 1) .16 entra, .20 fica em dúvida (entrou): .16 é desfeita, .20 não (pode ter entrado).
    with pytest.raises(dp.PecaRecusada) as e:
        await dp.gravar_pecas(db, numero, itens, **kw)
    assert e.value.duvida == "b113.20" and saldos() == (0, 1, 0)
    retomar = {"chave": e.value.duvida_chave, "sku": e.value.duvida}
    # 2) Com o retomar: .20 devolve o que já fez; .24 recusada de vez → .16 desfeita; a .20 (a chave
    # retomada) NÃO é desfeita e a recusa traz o MESMO retomar (rodada 3, 14/12).
    erp.recusar_sku = "b113.24"
    with pytest.raises(dp.PecaRecusada) as e2:
        await dp.gravar_pecas(db, numero, itens, retomar=retomar, **kw)
    assert e2.value.duvida_chave == retomar["chave"] and saldos() == (0, 1, 0)
    assert not [x for x in erp.saidas if x[0] == "b113.20"], "a chave retomada nunca tem Saída"
    assert "NÃO feche esta janela" in e2.value.message and "+1 em b113.20" in e2.value.message
    # 2b) A resposta se perdeu: a janela reenvia o MESMO retomar e o Estoque recusa de novo → igual.
    with pytest.raises(dp.PecaRecusada) as e3:
        await dp.gravar_pecas(db, numero, itens, retomar=retomar, **kw)
    assert e3.value.duvida_chave == retomar["chave"] and saldos() == (0, 1, 0)
    # 3) Com o retomar e sem recusa: cada uma termina com 1 (a .20 devolve o que já fez).
    erp.recusar_sku = None
    await dp.gravar_pecas(db, numero, itens, retomar=retomar, **kw)
    assert saldos() == (1, 1, 1)
    assert {x.peca_situacao_id for x in await _linhas(db, numero)} == {dp.RESOLVIDO}


async def test_entrada_guardada_trava_o_destino_da_peca(cena, client, db, monkeypatch):
    """Com a Entrada da chave retomada guardada no Estoque, a peça só sai pelo MESMO código: trocar
    para Perdimento deixaria o +1 sobrando (venda errada). Recusa antes do Estoque; o retomar
    fica."""
    numero = ML_NAO_CHEGOU[0]
    corpo = {
        "responsavel_id": str(cena.ana_id),
        "chegou": False,
        "o_que_aconteceu": dp.PROBLEMAS,
        "pecas": [],
    }
    assert (await _salvar(client, cena.harry, numero, corpo)).status_code == 200
    d = (await _get(client, cena.harry, numero)).json()
    itens = [
        {"peca_id": p["id"], "situacao_id": dp.RESOLVIDO, "armazem": ".cd"} for p in d["pecas"]
    ]
    erp = cena.erp
    monkeypatch.setattr(
        devolucao_erp, "_TRANSPORTE_ERP", _sem_resposta_nas_entradas(erp, "b113.20")
    )
    kw = {
        "usuario_id": cena.harry_id,
        "usuario_nome": "harry",
        "user": await db.get(User, cena.harry_id),
        "confirmar": True,
    }
    with pytest.raises(dp.PecaRecusada) as e:
        await dp.gravar_pecas(db, numero, itens, **kw)
    retomar = {"chave": e.value.duvida_chave, "sku": e.value.duvida}
    erp.recusar_sku = "b113.24"
    with pytest.raises(dp.PecaRecusada):
        await dp.gravar_pecas(db, numero, itens, retomar=retomar, **kw)
    erp.recusar_sku = None
    perdimento = [dict(i) for i in itens]
    perdimento[1] = {"peca_id": itens[1]["peca_id"], "situacao_id": dp.PERDIMENTO}
    with pytest.raises(dp.PecaRecusada) as e3:
        await dp.gravar_pecas(db, numero, perdimento, retomar=retomar, **kw)
    assert e3.value.code == "entrada_guardada" and e3.value.duvida_chave == retomar["chave"]
    assert tuple(_saldo(erp, s) for s in ("b113.16", "b113.20", "b113.24")) == (0, 1, 0)
    await dp.gravar_pecas(db, numero, itens, retomar=retomar, **kw)
    assert tuple(_saldo(erp, s) for s in ("b113.16", "b113.20", "b113.24")) == (1, 1, 1)


async def test_salvar_com_entrada_em_duvida_nao_muda_para_nao_chegou(cena, client, db, monkeypatch):
    numero = SHOPEE[0]
    chaves = _chaves((await _get(client, cena.harry, numero)).json())
    monkeypatch.setattr(
        devolucao_erp, "_TRANSPORTE_ERP", _sem_resposta_nas_entradas(cena.erp, "a003.pi")
    )
    corpo = _corpo_shopee(chaves, cena.ana_id)
    r = await _salvar(client, cena.harry, numero, corpo, chave="trava-1")
    assert r.status_code == 503, r.text
    retomar = r.json()["detail"]["retomar"]
    nao_chegou = {
        "responsavel_id": str(cena.ana_id),
        "chegou": False,
        "o_que_aconteceu": dp.PERDIMENTO,
        "pecas": [],
        "retomar": retomar,
    }
    r = await _salvar(client, cena.harry, numero, nao_chegou, chave="trava-2")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "entrada_guardada"
    assert r.json()["detail"]["retomar"] == retomar
    assert await _linhas(db, numero) == []
    r = await _salvar(client, cena.harry, numero, {**corpo, "retomar": retomar}, chave="trava-1")
    assert r.status_code == 200, r.text
    assert _saldo(cena.erp, "a003.pi") == 1
