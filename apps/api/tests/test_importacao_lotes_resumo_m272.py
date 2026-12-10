"""M-272 (02/12/2026): Importação (servidor) — resumo dos lotes de Celular, Eletro e Mala numa rota
só (GET /api/importacao/lotes/resumo), com centro de custo, produtos, quantidade, saldo novo e
totais.

- Os 3 departamentos juntos, abertos e fechados, até o lote sem produto (zeros).
- Cada item com os campos do GET /lotes, com os mesmos nomes, formatos e contas (a mesma função,
  importacao_lote_contas.contas_do_lote; o saldo também, desde a M-270).
- Saldo só com realizado (vazio ou 0 → 0,00; negativo fica); total do saldo = soma dos saldos.
- Centro de custo: escolhido, herdado (linha da Tabela de Preços — dg053.ci — ou categoria do
  ERP), dois e nenhum; só dos produtos com quantidade; inativo e fora do Estoque contam igual.
- Ordem: centro A–Z, nome em ordem numérica sem maiúscula (AG299 antes de AG1000; ml25 antes de
  ML27); sem centro, por último.
- Mesmas consultas com 2 e com 20 lotes; uma chamada da lista(), sem escopo; nunca lê o conteúdo
  dos PDFs; nada é gravado; erro na leitura do centro não derruba o resumo.
- Só importacao.view; sem ela, recusa; "resumo" não é lido como id; GET /resumo igual.
Só dados FALSOS; nenhuma rede.
"""

# ruff: noqa: S608
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import event, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as _db
from app.models import (
    CentroCusto,
    ImportCotacaoParams,
    ImportLote,
    ImportLoteItem,
    ImportProduct,
    ImportResumo,
    PricingProduct,
    Product,
    ProductCategory,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    Segment,
    UserRole,
)
from app.models.produto_cadastro import CHAVE_TAG_ENVIO
from app.schemas.importacao import ImportLoteOut
from app.services import importacao_estoque as est
from app.services import importacao_lote_contas as contas
from app.services import produto_regras as pregras
from tests.conftest import TEST_SCHEMA

API = "/api/importacao"
TAGS = (".cd", ".ci", ".pi", ".ra", ".sa", ".sp")
VIEW = {"importacao": {"view": True}}
CAMPOS_DO_GET_LOTES = tuple(ImportLoteOut.model_fields)
EXTRAS = ("centros_custo", "produtos", "quantidade")


# ─── cena ──────────────────────────────────────────────────────────────────


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user):
    """Tags de envio, as três raízes com uma categoria de venda cada, os três centros de custo e
    duas categorias do ERP (Celular → centro Celular; Acessórios → nenhum)."""
    dono = await make_user(role=UserRole.ADMIN)
    leitor = await make_user(permissions=VIEW)
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    db.add(tag)
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tag.id, nome=t) for t in TAGS)
    raizes = {
        n: Segment(name=n, slug=n.lower(), sort_order=i)
        for i, n in enumerate(("Celular", "Eletro", "Mala"))
    }
    db.add_all(raizes.values())
    await db.flush()
    folhas = {
        n: Segment(name=f"Regular {n}", slug=f"regular-{n.lower()}", parent_id=r.id)
        for n, r in raizes.items()
    }
    db.add_all(folhas.values())
    centros = {n: CentroCusto(nome=n, segment_id=r.id, fixo=True) for n, r in raizes.items()}
    db.add_all(centros.values())
    db.add_all(
        [
            ProductCategory(bling_category_id=111, name="Celular"),
            ProductCategory(bling_category_id=333, name="Acessórios"),
        ]
    )
    await db.commit()
    # A margem herdada (produto_regras.margens_herdadas) lê esta tabela; vazia, vale o padrão.
    await db.execute(
        text(
            f'CREATE TABLE IF NOT EXISTS "{TEST_SCHEMA}".pricing_product_variant ('
            " pricing_product_id uuid NOT NULL, segment_id uuid, variant_norm text NOT NULL,"
            " vlen int NOT NULL)"
        )
    )
    await db.execute(text(f'DELETE FROM "{TEST_SCHEMA}".pricing_product_variant'))
    await db.commit()
    yield SimpleNamespace(db=db, dono=dono, leitor=leitor, folhas=folhas, centros=centros)
    await db.execute(text(f'DELETE FROM "{TEST_SCHEMA}".pricing_product_variant'))
    await db.commit()


def _produto(cena, sku: str, *, situacao="A", categoria: int | None = None) -> Product:
    return Product(
        user_id=cena.dono.id,
        sku=sku,
        name=f"Produto {sku}",
        situacao=situacao,
        formato="S",
        category=str(categoria) if categoria else None,
    )


def _linha(cena, codigos: str, departamento: str) -> PricingProduct:
    """Uma linha da Tabela de Preços na categoria de venda do departamento (o centro herdado)."""
    return PricingProduct(
        user_id=cena.dono.id,
        sku=codigos,
        name=f"Linha {codigos}",
        segment_id=cena.folhas[departamento].id,
    )


def _imp(categoria: str, sku: str, custo: str = "0", **kw) -> ImportProduct:
    return ImportProduct(categoria=categoria, sku=sku, custo_bling=Decimal(custo), **kw)


def _item(lote: ImportLote, prod: ImportProduct, qtd: int, **kw) -> ImportLoteItem:
    return ImportLoteItem(lote_id=lote.id, product_id=prod.id, quantidade=qtd, **kw)


async def _resumo(client: AsyncClient) -> dict:
    r = await client.get(f"{API}/lotes/resumo")
    assert r.status_code == 200, r.text
    return r.json()


class _Comandos:
    """Os comandos SQL mandados ao banco durante o bloco."""

    def __init__(self) -> None:
        self.sql: list[str] = []

    def __enter__(self):
        event.listen(_db.engine.sync_engine, "before_cursor_execute", self._guarda)
        return self

    def __exit__(self, *exc):
        event.remove(_db.engine.sync_engine, "before_cursor_execute", self._guarda)

    def _guarda(self, conn, cursor, statement, *args, **kwargs) -> None:
        self.sql.append(statement)


# ─── o exemplo do pedido ───────────────────────────────────────────────────


async def test_os_tres_departamentos_juntos_com_o_exemplo_do_pedido(client, auth_as, cena):
    """AG299: previsto 390.480,00, realizado 372.393,60, saldo 18.086,40, prazo vazio, 7 produtos,
    636, ["Celular"] (dg053.ci: escolhido vazio, herdado Celular pela linha). EL02: 392.000,00,
    384.286,53, 7.713,47, prazo 194, 2 e 800. EL04: realizado 0 → saldo 0,00 (era 1.034.000,00).
    ml25: saldo 0,00 (era 442.500,00), 22 e 10.280. Totais: saldo = soma dos saldos."""
    db = cena.db
    db.add_all(
        [
            _produto(cena, "dg053.ci"),
            _linha(cena, "dg052,dg053", "Celular"),
            _produto(cena, "uaf001m1.110"),
            ProdutoRegra(sku_base="uaf001m1.110", centro_custo_id=cena.centros["Eletro"].id),
            _produto(cena, "uaf002m1.110"),
            ProdutoRegra(sku_base="uaf002m1.110", centro_custo_id=cena.centros["Eletro"].id),
            _linha(cena, "b001", "Mala"),
        ]
    )
    ag299 = ImportLote(
        nome="AG299", categoria="celular", abertura=date(2026, 11, 1),
        previsto_manual=Decimal("390480.00"),
    )
    el02 = ImportLote(
        nome="EL02", categoria="eletro", abertura=date(2026, 5, 1),
        fechamento=date(2026, 11, 11),
        previsto_manual=Decimal("392000.00"), realizado=Decimal("384286.53"),
    )
    el04 = ImportLote(
        nome="EL04", categoria="eletro", abertura=date(2026, 10, 1),
        previsto_manual=Decimal("1034000.00"), realizado=Decimal("0"),
    )
    ml25 = ImportLote(nome="ml25", categoria="mala", abertura=date(2026, 9, 1))
    db.add_all([ag299, el02, el04, ml25])
    # AG299 sem Taxa/Frete: realizado = Σ quantidade × custo digitado.
    cel = [_imp("celular", "dg053.ci")] + [_imp("celular", f"dg05{n}.ci") for n in range(4, 10)]
    eletro = [_imp("eletro", "uaf001m1.110"), _imp("eletro", "uaf002m1.110")]
    # ml25: 20 × (460 × 43,00) + 460 × 44,00 + 620 × 43,00 = 442.500,00; 10.280 unidades.
    malas = [_imp("mala", f"b001.{n:02d}", "43.00") for n in range(1, 21)]
    malas += [_imp("mala", "b001.21", "44.00"), _imp("mala", "b001.22", "43.00")]
    db.add_all(cel + eletro + malas)
    await db.flush()
    db.add_all(
        [_item(ag299, cel[0], 96, custo_manual=Decimal("600.40"))]
        + [_item(ag299, p, 90, custo_manual=Decimal("580.00")) for p in cel[1:6]]
        + [_item(ag299, cel[6], 90, custo_manual=Decimal("597.28"))]
        + [_item(el02, eletro[0], 500), _item(el02, eletro[1], 300)]
        + [_item(ml25, p, 460) for p in malas[:21]]
        + [_item(ml25, malas[21], 620)]
    )
    await db.commit()
    auth_as(cena.leitor)

    corpo = await _resumo(client)
    por_nome = {x["nome"]: x for x in corpo["items"]}
    assert set(por_nome) == {"AG299", "EL02", "EL04", "ml25"}

    ag = por_nome["AG299"]
    assert (ag["categoria"], ag["previsto"], ag["realizado"], ag["saldo"]) == (
        "celular", "390480.00", "372393.60", "18086.40",
    )
    assert (ag["prazo"], ag["produtos"], ag["quantidade"], ag["centros_custo"]) == (
        None, 7, 636, ["Celular"],
    )
    el = por_nome["EL02"]
    assert (el["previsto"], el["realizado"], el["saldo"], el["prazo"]) == (
        "392000.00", "384286.53", "7713.47", 194,
    )
    assert (el["produtos"], el["quantidade"], el["centros_custo"]) == (2, 800, ["Eletro"])
    vazio = por_nome["EL04"]
    assert (vazio["previsto"], Decimal(vazio["realizado"]), vazio["saldo"]) == (
        "1034000.00", Decimal("0"), "0.00",
    )
    assert (vazio["produtos"], vazio["quantidade"], vazio["centros_custo"]) == (0, 0, [])
    ml = por_nome["ml25"]
    assert (ml["previsto"], Decimal(ml["realizado"]), ml["saldo"]) == (
        "442500.00", Decimal("0"), "0.00",
    )
    assert (ml["produtos"], ml["quantidade"], ml["centros_custo"]) == (22, 10280, ["Mala"])

    totais = corpo["totais"]
    assert totais == {
        "lotes": 4,
        "previsto": "2258980.00",
        "realizado": "756680.13",
        "saldo": "25799.87",  # 18.086,40 + 7.713,47 — não 2.258.980,00 − 756.680,13
        "quantidade": 636 + 800 + 10280,
    }


# ─── cada campo igual ao do GET /lotes ─────────────────────────────────────


async def test_cada_campo_igual_ao_do_get_lotes(client, auth_as, cena):
    """Os mesmos nomes, formatos e valores do GET /lotes de cada departamento (o saldo também:
    desde a M-270 os dois usam saldo_do_lote), em todos os casos de conta: Celular com Taxa e
    Frete (com e sem Adicional próprio — sem ele, o da aba Cotação), Celular sem Taxa (custo
    digitado), Mala com previsto calculado e selo do Bling, Eletro gravado, fechado, com PDF,
    DUIMP e pagamento."""
    db = cena.db
    db.add(ImportCotacaoParams(categoria="celular", adicional=Decimal("12.00")))
    p1 = _imp("celular", "dg087.ci", "600.00", valor_usd=Decimal("95.50"))
    p2 = _imp("celular", "dg101.pi", "350.10")
    m1 = _imp("mala", "b025.12", "80.15")
    m2 = _imp("mala", "b025.20", "99.99")
    e1 = _imp("eletro", "uaf001m1.110", "250.00")
    lotes = [
        ImportLote(
            nome="AG299", categoria="celular", abertura=date(2026, 11, 1),
            taxa=Decimal("5.2"), frete_pct=Decimal("0.16"), adicional=Decimal("10"),
            simulacao_pdf=b"%PDF-1.4 simulacao", di_numero="26BR0000000001-0",
        ),
        ImportLote(
            nome="AG300", categoria="celular", abertura=date(2026, 11, 5),
            taxa=Decimal("5.1"), frete_pct=Decimal("0.06"),  # sem Adicional: o da Cotação
        ),
        ImportLote(
            nome="i48", categoria="celular", abertura=date(2026, 7, 1),
            fechamento=date(2026, 8, 30),
        ),
        ImportLote(
            nome="ML27", categoria="mala", abertura=date(2026, 6, 1),
            fechamento=date(2026, 7, 15), realizado=Decimal("1234.56"),
            di_pdf=b"%PDF-1.4 di", di_numero="26BR0002129910-3",
            di_pagamento={"status": "ok", "parcelas": [{"n": 1, "valor": "100.00"}]},
        ),
        ImportLote(
            nome="EL02", categoria="eletro", abertura=date(2026, 5, 1),
            fechamento=date(2026, 11, 11), previsto_manual=Decimal("392000.00"),
            realizado=Decimal("384286.53"), transportadora="Fulano", obs="obs",
        ),
    ]
    db.add_all([p1, p2, m1, m2, e1, *lotes])
    await db.flush()
    ag299, ag300, i48, ml27, el02 = lotes
    db.add_all(
        [
            _item(ag299, p1, 3, valor_usd=Decimal("101.25")),
            _item(ag299, p2, 2),  # sem valor no item nem no produto: fora do realizado
            _item(ag300, p1, 4),  # usa o valor do produto
            _item(ag300, p2, 0, valor_usd=Decimal("50")),
            _item(i48, p1, 5, custo_manual=Decimal("612.34")),
            _item(i48, p2, 7, custo_manual=Decimal("101.01")),
            _item(ml27, m1, 40, bling_stock_status="sent"),
            _item(ml27, m2, 12, bling_stock_status="error"),
            _item(el02, e1, 800, bling_stock_status="sent"),  # M-679: Eletro também conta
        ]
    )
    await db.commit()
    auth_as(cena.leitor)

    resumo = {x["id"]: x for x in (await _resumo(client))["items"]}
    vistos = set()
    for categoria in ("celular", "eletro", "mala"):
        r = await client.get(f"{API}/lotes", params={"categoria": categoria})
        assert r.status_code == 200, r.text
        for lote in r.json():
            item = resumo[lote["id"]]
            assert set(item) == set(lote) | set(EXTRAS)
            assert {k: item[k] for k in lote} == lote, lote["nome"]
            vistos.add(lote["id"])
    assert vistos == set(resumo)
    assert set(CAMPOS_DO_GET_LOTES) | set(EXTRAS) == set(next(iter(resumo.values())))

    por_nome = {x["nome"]: x for x in resumo.values()}
    # AG300: 4 × (95,50 × 5,1 × 1,06 + 12,00) = 2.113,09 (Adicional da Cotação).
    assert por_nome["AG300"]["realizado"] == "2113.09"
    assert (por_nome["AG300"]["produtos"], por_nome["AG300"]["quantidade"]) == (1, 4)
    assert (por_nome["ML27"]["bling_stock_total"], por_nome["ML27"]["bling_stock_errors"]) == (2, 1)
    # M-679 (09/12/2026): a entrada no Estoque vale em todo departamento; o selo conta no Eletro.
    assert (por_nome["EL02"]["bling_stock_total"], por_nome["EL02"]["bling_stock_sent"]) == (1, 1)
    assert (por_nome["AG299"]["tem_simulacao_pdf"], por_nome["AG299"]["tem_di_pdf"]) == (
        True, False,
    )
    assert (por_nome["ML27"]["tem_simulacao_pdf"], por_nome["ML27"]["tem_di_pdf"]) == (
        False, True,
    )


# ─── saldo ─────────────────────────────────────────────────────────────────


async def test_saldo_sem_realizado_zero_cheio_e_negativo(client, auth_as, cena):
    db = cena.db
    p = _imp("celular", "dg087.ci", "100.00")
    lotes = [
        # Celular sem Taxa e sem custo digitado: realizado vazio (0) → saldo 0,00.
        ImportLote(nome="AG1", categoria="celular", abertura=date(2026, 1, 1)),
        ImportLote(
            nome="EL1", categoria="eletro", abertura=date(2026, 1, 1),
            previsto_manual=Decimal("1000.00"), realizado=Decimal("0"),
        ),
        ImportLote(
            nome="EL2", categoria="eletro", abertura=date(2026, 1, 1),
            previsto_manual=Decimal("1000.00"), realizado=Decimal("400.00"),
        ),
        ImportLote(
            nome="EL3", categoria="eletro", abertura=date(2026, 1, 1),
            previsto_manual=Decimal("400.00"), realizado=Decimal("500.00"),
        ),
    ]
    db.add_all([p, *lotes])
    await db.flush()
    db.add(_item(lotes[0], p, 10))
    await db.commit()
    auth_as(cena.leitor)

    corpo = await _resumo(client)
    saldos = {x["nome"]: (x["previsto"], x["saldo"]) for x in corpo["items"]}
    assert saldos == {
        "AG1": ("1000.00", "0.00"),
        "EL1": ("1000.00", "0.00"),
        "EL2": ("1000.00", "600.00"),
        "EL3": ("400.00", "-100.00"),
    }
    assert corpo["totais"]["saldo"] == "500.00"  # 0 + 0 + 600 − 100
    assert corpo["totais"]["previsto"] == "3400.00"
    assert corpo["totais"]["realizado"] == "900.00"


def test_contas_do_lote_e_saldo_numa_funcao_so():
    lote = ImportLote(
        nome="X", categoria="eletro", abertura=date(2026, 1, 1),
        fechamento=date(2026, 1, 31), previsto_manual=None, realizado=Decimal("0"),
    )
    item = contas.ItemDoLote(
        lote_id=None, sku="uaf001m1.110", quantidade=3, custo_bling=Decimal("10.50"),
        valor_usd=None, valor_usd_produto=None, custo_manual=None, bling_stock_status="sent",
    )
    r = contas.contas_do_lote(lote, [item])
    assert (r.previsto, r.realizado, r.saldo, r.prazo) == (
        Decimal("31.50"), Decimal("0"), contas.saldo_do_lote(Decimal("31.50"), Decimal("0")), 30,
    )
    # M-679: Eletro também conta (itens com quantidade > 0).
    assert r.saldo == Decimal("0.00") and (r.bling_stock_total, r.bling_stock_sent) == (1, 1)
    vazio = contas.contas_do_lote(lote, [])
    assert (vazio.previsto, vazio.saldo, vazio.prazo) == (Decimal("0"), Decimal("0.00"), 30)


# ─── centro de custo e ordem ───────────────────────────────────────────────


async def test_centro_escolhido_herdado_dois_e_nenhum_e_a_ordem(client, auth_as, cena):
    db = cena.db
    db.add_all(
        [
            # Herdado pela linha (escolhido vazio) — inativo conta igual.
            _produto(cena, "dg053.ci", situacao="I"),
            _linha(cena, "dg053", "Celular"),
            # Herdado pela categoria do ERP.
            _produto(cena, "x100.sp", categoria=111),
            # Escolhido Mala vence o herdado Celular.
            _produto(cena, "a077.ci", categoria=111),
            ProdutoRegra(sku_base="a077", centro_custo_id=cena.centros["Mala"].id),
            # Escolhido Eletro.
            _produto(cena, "uaf001m1.110"),
            ProdutoRegra(sku_base="uaf001m1.110", centro_custo_id=cena.centros["Eletro"].id),
            # Nenhum: categoria sem centro e sem linha.
            _produto(cena, "dg097.ci", categoria=333),
        ]
    )
    dg053 = _imp("celular", "dg053.ci")
    x100 = _imp("celular", "X100.SP ")  # maiúscula e espaço: o mesmo produto
    a077 = _imp("celular", "a077.ci")
    uaf = _imp("eletro", "uaf001m1.110")
    dg097 = _imp("celular", "dg097.ci")
    fora = _imp("celular", "zz999.cd")  # fora do Estoque: conta, sem centro
    nomes = ("AG1000", "AG299", "AG300", "ML27", "ml25", "EL02", "EL04", "SEM1", "ZERO1")
    lotes = {
        n: ImportLote(nome=n, categoria="celular", abertura=date(2026, 1, 1)) for n in nomes
    }
    db.add_all([dg053, x100, a077, uaf, dg097, fora, *lotes.values()])
    await db.flush()
    db.add_all(
        [
            _item(lotes["AG1000"], dg053, 1),
            _item(lotes["AG299"], x100, 2),
            _item(lotes["AG299"], dg053, 3),
            _item(lotes["AG299"], fora, 4),
            # Dois centros: Celular e Mala.
            _item(lotes["AG300"], dg053, 5),
            _item(lotes["AG300"], a077, 6),
            _item(lotes["ML27"], a077, 7),
            _item(lotes["ml25"], a077, 8),
            _item(lotes["ml25"], uaf, 0),  # sem quantidade: o centro dele não entra
            _item(lotes["EL02"], uaf, 9),
            # Nenhum centro: por último.
            _item(lotes["SEM1"], dg097, 10),
            _item(lotes["ZERO1"], fora, 11),
        ]
    )
    await db.commit()
    auth_as(cena.leitor)

    itens = (await _resumo(client))["items"]
    assert [(x["nome"], x["centros_custo"]) for x in itens] == [
        ("AG299", ["Celular"]),
        ("AG1000", ["Celular"]),
        ("AG300", ["Celular", "Mala"]),
        ("EL02", ["Eletro"]),
        ("ml25", ["Mala"]),
        ("ML27", ["Mala"]),
        ("EL04", []),
        ("SEM1", []),
        ("ZERO1", []),
    ]
    por_nome = {x["nome"]: x for x in itens}
    assert (por_nome["AG299"]["produtos"], por_nome["AG299"]["quantidade"]) == (3, 9)
    assert (por_nome["ml25"]["produtos"], por_nome["ml25"]["quantidade"]) == (1, 8)
    assert (por_nome["ZERO1"]["produtos"], por_nome["ZERO1"]["quantidade"]) == (1, 11)


def test_ordem_do_resumo_e_nomes_a_z():
    nomes = ["ML27", "AG1000", "ml25", "AG299", "ag300"]
    assert sorted(nomes, key=lambda n: contas.ordem_do_resumo(["Celular"], n)) == [
        "AG299", "ag300", "AG1000", "ml25", "ML27",
    ]
    assert contas.nomes_a_z(["Mala", None, "celular", " ", "Celular", "Mala", "Eletro"]) == [
        "celular", "Eletro", "Mala",
    ]
    assert contas.ordem_do_resumo([], "A1") > contas.ordem_do_resumo(["Mala"], "Z9")


# ─── consultas, PDFs e só leitura ──────────────────────────────────────────


async def _montar_lotes(cena, produtos: list[ImportProduct], inicio: int, n: int) -> None:
    db = cena.db
    lotes = [
        ImportLote(
            nome=f"L{inicio + i}", categoria=("celular", "eletro", "mala")[i % 3],
            abertura=date(2026, 1, 1), taxa=Decimal("5") if i % 3 == 0 else None,
            frete_pct=Decimal("0.1") if i % 3 == 0 else None,
            simulacao_pdf=b"%PDF-1.4 " + b"x" * 2048 if i % 2 else None,
        )
        for i in range(n)
    ]
    db.add_all(lotes)
    await db.flush()
    db.add_all(
        _item(lt, p, 1 + j, valor_usd=Decimal("10"))
        for lt in lotes
        for j, p in enumerate(produtos)
    )
    await db.commit()


async def test_mesmas_consultas_com_2_e_com_20_lotes_e_uma_lista(
    client, auth_as, cena, monkeypatch
):
    db = cena.db
    db.add_all(
        [
            _produto(cena, "dg053.ci"),
            _linha(cena, "dg053", "Celular"),
            _produto(cena, "b001.12"),
            _linha(cena, "b001", "Mala"),
        ]
    )
    produtos = [_imp("celular", "dg053.ci", "10.00"), _imp("mala", "b001.12", "20.00")]
    db.add_all(produtos)
    await db.commit()
    await _montar_lotes(cena, produtos, 0, 2)
    auth_as(cena.leitor)

    chamadas = []
    original = pregras.lista

    async def contando(session, itens, hoje, escopo_linhas=None):
        chamadas.append((sorted(i.sku for i in itens), escopo_linhas))
        return await original(session, itens, hoje, escopo_linhas)

    monkeypatch.setattr(pregras, "lista", contando)
    with _Comandos() as com2:
        corpo2 = await _resumo(client)
    assert len(corpo2["items"]) == 2
    # Uma chamada da lista(), com os códigos distintos e sem o escopo de quem abriu.
    assert chamadas == [(["b001.12", "dg053.ci"], None)]

    await _montar_lotes(cena, produtos, 2, 18)
    chamadas.clear()
    with _Comandos() as com20:
        corpo20 = await _resumo(client)
    assert len(corpo20["items"]) == 20
    assert len(chamadas) == 1
    assert len(com20.sql) == len(com2.sql)

    # Nunca lê o conteúdo dos PDFs: só se tem ou não tem.
    for sql in com20.sql:
        for coluna in ("simulacao_pdf", "di_pdf"):
            citada = len(re.findall(rf"import_lotes\.{coluna}\b", sql))
            assert citada == len(re.findall(rf"import_lotes\.{coluna} IS NOT NULL", sql)), sql
    assert sum(x["tem_simulacao_pdf"] for x in corpo20["items"]) == 10
    # Só leitura: nada é gravado.
    assert not [
        s for s in com20.sql
        if s.lstrip().split(None, 1)[0].upper() in {"INSERT", "UPDATE", "DELETE"}
    ]
    assert (await db.execute(select(func.count()).select_from(ImportProduct))).scalar_one() == 2


async def test_erro_ao_ler_o_centro_o_resumo_sai_sem_centro(client, auth_as, cena, monkeypatch):
    db = cena.db
    db.add_all([_produto(cena, "dg053.ci"), _linha(cena, "dg053", "Celular")])
    p = _imp("celular", "dg053.ci", "10.00")
    lote = ImportLote(
        nome="AG1", categoria="celular", abertura=date(2026, 1, 1),
        previsto_manual=Decimal("50.00"),
    )
    db.add_all([p, lote])
    await db.flush()
    db.add(_item(lote, p, 2, custo_manual=Decimal("20.00")))
    await db.commit()
    auth_as(cena.leitor)
    assert (await _resumo(client))["items"][0]["centros_custo"] == ["Celular"]

    async def quebra(session, skus):
        await session.execute(text("SELECT 1/0"))

    monkeypatch.setattr(est, "centros_de_custo", quebra)
    corpo = await _resumo(client)
    item = corpo["items"][0]
    assert item["centros_custo"] == []
    assert (item["realizado"], item["saldo"], item["produtos"], item["quantidade"]) == (
        "40.00", "10.00", 1, 2,
    )


# ─── permissão e rota ──────────────────────────────────────────────────────


async def test_so_importacao_view_e_sem_ela_recusa(client, auth_as, cena, make_user):
    auth_as(cena.leitor)
    vazio = await _resumo(client)
    assert vazio == {
        "items": [],
        "totais": {
            "lotes": 0, "previsto": "0.00", "realizado": "0.00", "saldo": "0.00",
            "quantidade": 0,
        },
    }
    sem = await make_user(permissions={"tabela_precos_produtos": {"view": True}})
    auth_as(sem)
    assert (await client.get(f"{API}/lotes/resumo")).status_code == 403


async def test_resumo_nao_e_id_e_get_resumo_igual(client, auth_as, cena):
    db = cena.db
    lote = ImportLote(nome="EL02", categoria="eletro", abertura=date(2026, 1, 1))
    db.add_all(
        [
            lote,
            ImportResumo(
                categoria="eletro", data=date(2026, 9, 1), lote_nome="EL01",
                saldo=Decimal("777.00"),
            ),
        ]
    )
    await db.commit()
    auth_as(cena.dono)
    assert [x["nome"] for x in (await _resumo(client))["items"]] == ["EL02"]
    # As linhas do Resumo (GET /resumo) não mudam.
    r = await client.get(f"{API}/resumo", params={"categoria": "eletro"})
    assert r.status_code == 200, r.text
    assert [x["lote_nome"] for x in r.json()["items"]] == ["EL01"]
    # As rotas /lotes/{id} continuam lendo o id.
    r = await client.get(f"{API}/lotes/{lote.id}/excel")
    assert r.status_code == 200, r.text
