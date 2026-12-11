# ruff: noqa: F811 — a cena (fixture) vem de tests/test_importacao_estoque_m270.py
"""11/12/2026: o custo carimbado no pedido (Margem, Conciliação) segue o Custo do Estoque.

Marco: "já arruma em margem e conciliação então também, para quando atualizar, atualizar lá
também" e "tem que ver se vai bater com o Bling certinho os preços".

- simples: o Custo do cadastro do Estoque, pelo código;
- kit: a soma das peças pelo Custo de cada uma no Estoque (não o custo guardado no kit lá);
- o que o Estoque não resolve, ou cadastro não lido: o custo do Bling, como antes.
Só dados FALSOS; nenhuma rede.
"""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal

import pytest
from sqlalchemy import delete

from app.models.bling_kit_component import BlingKitComponent
from app.services import bling_orders, custo_do_estoque
from app.services.pricing import linhas_do_cadastro_leitura as leitura
from tests.test_importacao_estoque_m270 import _produto, cena  # noqa: F401 — a cena é fixture


def _erp(*linhas: tuple[str, str, str, str | None]) -> list[leitura.ProdutoErp]:
    """O cadastro do ERP como o CSV chega: (código, tipo, situação, custo)."""
    return [
        leitura.ProdutoErp(
            sku=sku,
            nome=f"Produto {sku}",
            tipo=tipo,
            situacao=situacao,
            custo=Decimal(custo) if custo is not None else None,
        )
        for sku, tipo, situacao, custo in linhas
    ]


class _Cadastro:
    def __init__(self) -> None:
        self.produtos: list[leitura.ProdutoErp] | None = None
        self.leituras = 0

    async def __call__(self) -> list[leitura.ProdutoErp] | None:
        self.leituras += 1
        return self.produtos


@pytest.fixture
def cadastro(monkeypatch: pytest.MonkeyPatch) -> _Cadastro:
    c = _Cadastro()
    monkeypatch.setattr(custo_do_estoque, "_ler_cadastro", c)
    custo_do_estoque.limpar_cache()
    return c


# ─── as regras puras ─────────────────────────────────────────────────────────


def test_simples_do_cadastro():
    assert custo_do_estoque.simples_do_cadastro(None) is None
    cad = _erp(
        (" UCM001M1.110 ", "simple", "active", "880"),
        ("ucm001m1.110", "simple", "active", "1"),  # repetido: vale o primeiro
        ("b022.12", "simple", "inactive", "36"),  # inativo conta
        ("a009.cd", "simple", "", "0"),  # zero é custo
        ("b022.12.24", "kit", "active", "181"),  # o custo guardado no kit não vale
        ("b099.12", "simple", "deleted", "50"),  # excluído não
        ("b098.12", "simple", "active", None),  # sem custo
        ("b097.12", "simple", "active", "-1"),
        ("frete", "service", "active", "5"),
    )
    assert custo_do_estoque.simples_do_cadastro(cad) == {
        "ucm001m1.110": Decimal("880"),
        "b022.12": Decimal("36"),
        "a009.cd": Decimal("0"),
    }


def test_custo_do_kit():
    simples = {"b022.12": Decimal("36"), "b022.24": Decimal("155"), "b022.8": Decimal("13")}
    um = Decimal(1)
    assert custo_do_estoque.custo_do_kit([("b022.12", um), ("B022.24 ", um)], simples) == Decimal(
        "191"
    )
    assert custo_do_estoque.custo_do_kit(
        [("b022.12", Decimal(2)), ("b022.8", um)], simples
    ) == Decimal("85")
    # Peça sem custo no Estoque, peça sem código, ou kit sem peça: fica o do Bling.
    assert custo_do_estoque.custo_do_kit([("b022.12", um), ("b022.20", um)], simples) is None
    assert custo_do_estoque.custo_do_kit([("b022.12", um), (None, um)], simples) is None
    assert custo_do_estoque.custo_do_kit([], simples) is None


# ─── com o banco ─────────────────────────────────────────────────────────────


async def _monta(cena) -> None:
    db = cena.db
    # A limpeza entre os testes não passa por esta tabela: tiro as linhas desta cena.
    await db.execute(
        delete(BlingKitComponent).where(
            BlingKitComponent.kit_bling_product_id.in_((9004, 9005, 9006))
        )
    )
    db.add_all(
        [
            _produto(cena, "ucm001m1.110", custo=Decimal("850"), bling_id=9001),
            _produto(cena, "b022.12", custo=Decimal("36"), bling_id=9002),
            _produto(cena, "b022.24", custo=Decimal("155"), bling_id=9003),
            _produto(cena, "b022.12.24", custo=Decimal("191"), bling_id=9004, formato="E"),
            _produto(cena, "b022", custo=Decimal("227"), bling_id=9005, formato="E"),
            _produto(cena, "b030.12.24", custo=Decimal("200"), bling_id=9006, formato="E"),
            _produto(cena, "b030.12", custo=Decimal("40"), bling_id=9007),
            _produto(cena, "zfora", custo=Decimal("7"), bling_id=9008),
            BlingKitComponent(kit_bling_product_id=9004, component_bling_product_id=9002),
            BlingKitComponent(kit_bling_product_id=9004, component_bling_product_id=9003),
            BlingKitComponent(
                kit_bling_product_id=9005, component_bling_product_id=9002, quantidade=Decimal(2)
            ),
            BlingKitComponent(kit_bling_product_id=9005, component_bling_product_id=9003),
            # b030.12.24: uma peça (b030.24, id 9999) não existe — fica o do Bling.
            BlingKitComponent(kit_bling_product_id=9006, component_bling_product_id=9007),
            BlingKitComponent(kit_bling_product_id=9006, component_bling_product_id=9999),
        ]
    )
    await db.commit()


_TODOS = {"ucm001m1.110", "b022.12", "b022.24", "b022.12.24", "b022", "b030.12.24", "zfora", "nada"}


async def test_carimbo_bate_com_o_bling_e_segue_o_estoque(cena, cadastro):
    await _monta(cena)
    db = cena.db

    # Cadastro não lido: o custo do Bling, como antes.
    do_bling = {
        "ucm001m1.110": 850.0,
        "b022.12": 36.0,
        "b022.24": 155.0,
        "b022.12.24": 191.0,
        "b022": 227.0,
        "b030.12.24": 200.0,
        "zfora": 7.0,
    }
    assert await bling_orders._cost_price_by_sku(db, set(_TODOS)) == do_bling
    assert await custo_do_estoque.custos_dos_codigos(db, _TODOS) == {}

    # O Estoque com os mesmos custos do Bling (o kit com o custo guardado velho, 181): o
    # carimbo é igual ao de antes em tudo.
    cadastro.produtos = _erp(
        ("ucm001m1.110", "simple", "active", "850"),
        ("b022.12", "simple", "active", "36"),
        ("b022.24", "simple", "active", "155"),
        ("b022.12.24", "kit", "active", "181"),
        ("b022", "kit", "active", "999"),
        ("b030.12", "simple", "active", "40"),
        ("b030.12.24", "kit", "active", "200"),
    )
    custo_do_estoque.limpar_cache()
    assert await bling_orders._cost_price_by_sku(db, set(_TODOS)) == do_bling

    # Mudou no Estoque: a cafeteira e uma peça da mala. O simples, o kit e o conjunto acompanham.
    cadastro.produtos = _erp(
        ("ucm001m1.110", "simple", "active", "880"),
        ("b022.12", "simple", "active", "40.5"),
        ("b022.24", "simple", "active", "155"),
        ("b022.12.24", "kit", "active", "181"),
        ("b030.12", "simple", "active", "40"),
    )
    custo_do_estoque.limpar_cache()
    assert await bling_orders._cost_price_by_sku(db, set(_TODOS)) == {
        "ucm001m1.110": 880.0,
        "b022.12": 40.5,
        "b022.24": 155.0,
        "b022.12.24": 195.5,
        "b022": 236.0,  # 2 × 40,50 + 155
        "b030.12.24": 200.0,  # peça sem cadastro: o do Bling
        "zfora": 7.0,  # o Estoque não traz: o do Bling
    }
    assert await custo_do_estoque.custos_dos_codigos(db, {"b022.12.24", "nada", ""}) == {
        "b022.12.24": Decimal("195.5")
    }


async def test_o_cadastro_e_lido_uma_vez_e_a_falha_nao_quebra(cena, cadastro, monkeypatch):
    await _monta(cena)
    db = cena.db
    cadastro.produtos = _erp(("ucm001m1.110", "simple", "active", "880"))
    for _ in range(3):
        assert await custo_do_estoque.custos_dos_codigos(db, {"ucm001m1.110"}) == {
            "ucm001m1.110": Decimal("880")
        }
    assert cadastro.leituras == 1  # a validade de 5 minutos

    # A leitura quebrou: nada do Estoque, o pedido entra com o custo do Bling.
    async def quebra():
        raise RuntimeError("erp fora")

    monkeypatch.setattr(custo_do_estoque, "custos_dos_simples", quebra)
    assert await custo_do_estoque.custos_dos_codigos(db, {"ucm001m1.110"}) == {}
    assert await bling_orders._cost_price_by_sku(db, {"ucm001m1.110"}) == {"ucm001m1.110": 850.0}


# ─── o código sem o armazém (11/12/2026, à tarde) ────────────────────────────────────────────────
# Marco trouxe 19 pedidos em que o Bling avisa "Produto não cadastrado" (dg113+a001, sem .pi):
# desde 10/12 o anúncio manda só o número. Esses pedidos entravam sem custo.

_TAGS = (".cd", ".ci", ".pi", ".ra", ".sa", ".sp")


def test_todos_do_cadastro_e_por_numero():
    assert custo_do_estoque.todos_do_cadastro(None) == {}
    cad = _erp(
        ("dg113.pi", "simple", "active", "1050"),
        ("DG113.SP ", "simple", "active", "1050"),
        ("dg113.pi+a001.pi", "kit", "active", "1054.5"),  # o kit entra (soma das peças no ERP)
        ("a001", "simple", "active", "4.5"),
        ("b025.12", "simple", "active", "36"),  # ".12" não é armazém: fica inteiro
        ("dg200.pi", "simple", "active", "900"),
        ("dg200.sp", "simple", "active", "950"),  # custos diferentes: o número fica de fora
        ("dg200.cd", "simple", "active", "900"),
        ("dg300.pi", "simple", "deleted", "10"),
        ("dg301.pi", "simple", "active", None),
        ("frete", "service", "active", "5"),
    )
    todos = custo_do_estoque.todos_do_cadastro(cad)
    assert todos["dg113.pi+a001.pi"] == Decimal("1054.5")
    assert set(todos) == {
        "dg113.pi",
        "dg113.sp",
        "dg113.pi+a001.pi",
        "a001",
        "b025.12",
        "dg200.pi",
        "dg200.sp",
        "dg200.cd",
    }
    assert custo_do_estoque.por_numero(todos, _TAGS) == {
        "dg113": Decimal("1050"),
        "dg113+a001": Decimal("1054.5"),
        "a001": Decimal("4.5"),
        "b025.12": Decimal("36"),
    }
    # Sem as tags de Cadastros, o número é o código inteiro.
    assert "dg113" not in custo_do_estoque.por_numero(todos, ())


async def test_pedido_com_o_codigo_sem_armazem_ganha_o_custo_do_estoque(cena, cadastro):
    await _monta(cena)
    db = cena.db
    cadastro.produtos = _erp(
        ("dg113.pi", "simple", "active", "1050"),
        ("dg113.sp", "simple", "active", "1050"),
        ("a001.pi", "simple", "active", "4.5"),
        ("dg113.pi+a001.pi", "kit", "active", "1054.5"),
        ("dg200.pi", "simple", "active", "900"),
        ("dg200.sp", "simple", "active", "950"),
        ("b022.12", "simple", "active", "36"),
        ("b030.12", "simple", "active", "40"),
        ("b030.12.24", "kit", "active", "170"),
    )
    codigos = {"dg113", "DG113+A001", "dg113.ra", "dg200", "b022.12", "b030.12.24", "nada"}
    # O Bling não conhece dg113 nem dg113+a001: antes ficavam sem custo.
    assert await bling_orders._cost_price_by_sku(db, set(codigos)) == {
        "dg113": 1050.0,
        "DG113+A001": 1054.5,
        "dg113.ra": 1050.0,  # outro armazém do mesmo número
        "b022.12": 36.0,  # o código exato continua valendo primeiro
        # dg200: os armazéns divergem no Estoque — fica sem resolver
        "b030.12.24": 170.0,  # a composição do Bling não fecha: o custo do kit no Estoque
    }


async def test_a_rodada_preenche_o_pedido_que_entrou_sem_custo(cena, cadastro):
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import select

    from app.models import BlingOrder
    from app.services import product_cost_sync

    await _monta(cena)
    db = cena.db
    agora = datetime.now(UTC)

    def item(n: int, codigo: str, custo: float | None, criado: datetime) -> BlingOrder:
        return BlingOrder(
            numero=str(990000 + n),
            situacao="15",
            item_codigo=codigo,
            item_descricao="x",
            item_quantidade=1,
            preco_custo=custo,
            created_at=criado,
        )

    db.add_all(
        [
            item(1, "dg113+a001", None, agora),
            item(2, "dg113", None, agora),
            item(3, "dg113", 999.0, agora),  # já tem custo: não é tocado
            item(4, "xx1", None, agora),  # ninguém conhece: continua sem
            item(5, "dg113", None, agora - timedelta(days=90)),  # fora da janela
            item(6, "zfora", None, agora),  # o Bling conhece: a regra antiga preenche
        ]
    )
    await db.commit()
    cadastro.produtos = _erp(
        ("dg113.pi", "simple", "active", "1050"),
        ("a001.pi", "simple", "active", "4.5"),
        ("dg113.pi+a001.pi", "kit", "active", "1054.5"),
    )
    custo_do_estoque.limpar_cache()

    assert await product_cost_sync.run_restamp_order_costs(db) == {"updated": 1, "pelo_estoque": 2}
    linhas = dict(
        (
            await db.execute(
                select(BlingOrder.numero, BlingOrder.preco_custo).where(
                    BlingOrder.numero.in_([str(990000 + n) for n in range(1, 7)])
                )
            )
        ).all()
    )
    assert linhas == {
        "990001": 1054.5,
        "990002": 1050.0,
        "990003": 999.0,
        "990004": None,
        "990005": None,
        "990006": 7.0,
    }
    # De novo: nada a fazer.
    assert await product_cost_sync.run_restamp_order_costs(db) == {"updated": 0, "pelo_estoque": 0}


# ─── o nome do produto pelo Estoque (11/12/2026: a coluna Produto da Margem) ────────────────


def test_nomes_do_cadastro_e_por_numero():
    assert custo_do_estoque.nomes_do_cadastro(None) == {}
    cad = _erp(
        ("DG113 ", "simple", "active", None),  # sem custo: o nome vale do mesmo jeito
        ("dg200.pi", "simple", "active", "900"),
        ("dg200.sp", "simple", "active", "950"),
        ("dg300", "simple", "deleted", "10"),
    )
    # os dois armazéns com o mesmo nome: o número resolve
    cad[2] = replace(cad[2], nome="Produto dg200.pi")
    nomes = custo_do_estoque.nomes_do_cadastro(cad)
    assert nomes == {
        "dg113": "Produto DG113",  # sem as pontas
        "dg200.pi": "Produto dg200.pi",
        "dg200.sp": "Produto dg200.pi",
    }
    assert custo_do_estoque.nomes_por_numero(nomes, _TAGS) == {
        "dg113": "Produto DG113",  # sem as pontas
        "dg200": "Produto dg200.pi",
    }
    cad[2] = replace(cad[2], nome="Outro nome")  # nomes diferentes no mesmo número: de fora
    por_numero = custo_do_estoque.nomes_por_numero(custo_do_estoque.nomes_do_cadastro(cad), _TAGS)
    assert "dg200" not in por_numero


async def test_nome_do_produto_pelo_estoque(cena, cadastro):
    await _monta(cena)
    db = cena.db
    cadastro.produtos = _erp(
        ("dg113", "simple", "active", "1050"),
        ("dg113+a001", "kit", "active", "1054.5"),
        ("b022.12", "simple", "active", "36"),
    )
    codigos = {"dg113.pi", "DG113.SP+A001.SP", "b022.12", "nada", ""}
    assert await custo_do_estoque.nomes_dos_codigos(db, codigos) == {
        "dg113.pi": "Produto dg113",  # o item do pedido traz o armazém; o Estoque, só o número
        "DG113.SP+A001.SP": "Produto dg113+a001",
        "b022.12": "Produto b022.12",
    }
    # Estoque fora do ar: nada resolvido, a tela fica com o nome do pedido.
    cadastro.produtos = None
    custo_do_estoque.limpar_cache()
    assert await custo_do_estoque.nomes_dos_codigos(db, codigos) == {}
