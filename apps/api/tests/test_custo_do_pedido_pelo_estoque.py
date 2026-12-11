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
        ("b030.12.24", "kit", "active", "170"),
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
