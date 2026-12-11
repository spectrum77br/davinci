# ruff: noqa: F811 — a cena (fixture) vem de tests/test_importacao_estoque_m270.py
"""11/12/2026: o Custo da linha da Compras é o do Estoque › Produtos.

Pedido do Marco (com a tela): "ao mudar o custo de um produto na tabela de estoque, as cafeteiras
não atualizaram na tabela de compras, sendo que era para elas estarem coligadas entre si, e o mesmo
deve ir também para a tabela de vendas". A Vendas já seguia (o acerto da linha); a Compras guardava
o custo do Bling.

- O custo vem do cadastro do ERP (o CSV de produtos, a mesma leitura da M-615), pelo código exato
  da linha: muda no Estoque, a linha da Compras acompanha na próxima leitura (até 60 s), a MESMA
  linha (id e updated_at), como "Sistema" no Histórico.
- A linha que nasce já nasce com ele.
- Código que o cadastro não traz, custo vazio lá ou cadastro não lido: fica o custo da linha.
- O Bling não regrava mais o custo da Compras (o cron diário e o envio do produto).
Só dados FALSOS; nenhuma rede.
"""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.models import HistoricoAlteracao, HistoricoEvento
from app.services import importacao_estoque as est
from app.services import product_cost_sync, sync_orchestrator
from app.services.pricing import linhas_do_cadastro_leitura as leitura
from tests.test_importacao_estoque_m270 import (  # noqa: F401 — a cena é fixture
    TAGS,
    _compras,
    _contar,
    _gravadas,
    _listar,
    _produto,
    cena,
)


def _erp(*trios: tuple[str, str, str | None]) -> list[leitura.ProdutoErp]:
    """O cadastro do ERP como o CSV de produtos chega: (código, situação, custo)."""
    return [
        leitura.ProdutoErp(
            sku=sku,
            nome=f"Produto {sku}",
            tipo="simple",
            situacao=situacao,
            custo=Decimal(custo) if custo is not None else None,
        )
        for sku, situacao, custo in trios
    ]


class _Cadastro:
    """O cadastro do ERP que a vista lê (`situacoes_do_erp`); None = a leitura falhou."""

    def __init__(self) -> None:
        self.produtos: list[leitura.ProdutoErp] | None = None

    async def __call__(self) -> list[leitura.ProdutoErp] | None:
        return self.produtos


@pytest.fixture(autouse=True)
def cadastro(monkeypatch: pytest.MonkeyPatch) -> _Cadastro:
    c = _Cadastro()
    monkeypatch.setattr(est, "situacoes_do_erp", c)
    return c


def _cafeteiras(cena) -> list:
    """As duas cafeteiras da tela do Marco: Eletro pelo centro escolhido, 850,00 no Bling."""
    eletro = cena.centros["Eletro"].id
    return [
        _produto(cena, "ucm001m1.110", "cafeteira", custo=Decimal("850")),
        _compras("ucm001m1.110", centro_custo_id=eletro),
        _produto(cena, "ucm001m1.220", "cafeteira", custo=Decimal("850")),
        _compras("ucm001m1.220", centro_custo_id=eletro),
    ]


# ─── a tela ─────────────────────────────────────────────────────────────────


async def test_custo_mudado_no_estoque_chega_na_compras(client, auth_as, cena, cadastro):
    db = cena.db
    db.add_all(_cafeteiras(cena))
    await db.commit()
    auth_as(cena.leitor)

    # Sem o cadastro do ERP: as linhas nascem com o custo da cópia (o do Bling), como antes.
    eletro = await _listar(client, "eletro")
    assert {sku: Decimal(str(p["custo_bling"])) for sku, p in eletro.items()} == {
        "ucm001m1.110": Decimal("850.00"),
        "ucm001m1.220": Decimal("850.00"),
    }
    antes = await _gravadas(db)
    ids = {chave: p.id for chave, p in antes.items()}
    mexidas = {chave: p.updated_at for chave, p in antes.items()}
    assert (await db.execute(select(func.count()).select_from(HistoricoEvento))).scalar_one() == 1

    # O Custo mudou no Estoque › Produtos: 880,00 no 110 e 680,00 no 220.
    cadastro.produtos = _erp(
        ("ucm001m1.110", "active", "880"), ("UCM001M1.220 ", "active", "680.004")
    )
    est.limpar_cache()  # a próxima leitura (até 60 s depois)
    eletro = await _listar(client, "eletro")
    # Já na resposta da mesma leitura.
    assert Decimal(str(eletro["ucm001m1.110"]["custo_bling"])) == Decimal("880.00")
    assert Decimal(str(eletro["ucm001m1.220"]["custo_bling"])) == Decimal("680.00")
    depois = await _gravadas(db)
    assert {chave: p.custo_bling for chave, p in depois.items()} == {
        "eletro:ucm001m1.110": Decimal("880.00"),
        "eletro:ucm001m1.220": Decimal("680.00"),
    }
    # A MESMA linha, com o updated_at de antes (a DUIMP da base não muda de dona).
    assert {chave: p.id for chave, p in depois.items()} == ids
    assert {chave: p.updated_at for chave, p in depois.items()} == mexidas
    # No Histórico como "Sistema", com o custo de antes e o de depois.
    ev = (
        (await db.execute(select(HistoricoEvento).order_by(HistoricoEvento.criado_em.desc())))
        .scalars()
        .first()
    )
    assert (ev.ator_id, ev.ator_nome, ev.via) == (None, "Sistema", "sistema")
    assert ev.acao == "acertou o Custo de 2 linhas de Compras pelo do Estoque"
    mudancas = (
        (await db.execute(select(HistoricoAlteracao).where(HistoricoAlteracao.req_id == ev.req_id)))
        .scalars()
        .all()
    )
    assert sorted(
        (Decimal(str(x.antes["custo_bling"])), Decimal(str(x.depois["custo_bling"])))
        for x in mudancas
    ) == [(Decimal("850"), Decimal("680")), (Decimal("850"), Decimal("880"))]

    # Igual ao Estoque: a leitura seguinte (a lista ou a contagem) não grava nada.
    await _listar(client, "eletro")
    assert await _contar(client) == {"mala": 0, "eletro": 2, "celular": 0}
    assert (await db.execute(select(func.count()).select_from(HistoricoEvento))).scalar_one() == 2

    # Mudou de novo só o 220, e a contagem também acerta (uma linha).
    cadastro.produtos = _erp(("ucm001m1.110", "active", "880"), ("ucm001m1.220", "active", "700"))
    est.limpar_cache()
    await _contar(client)
    depois = await _gravadas(db)
    assert depois["eletro:ucm001m1.220"].custo_bling == Decimal("700.00")
    assert depois["eletro:ucm001m1.110"].custo_bling == Decimal("880.00")
    ev = (
        (await db.execute(select(HistoricoEvento).order_by(HistoricoEvento.criado_em.desc())))
        .scalars()
        .first()
    )
    assert ev.acao == "acertou o Custo de uma linha de Compras pelo do Estoque"


async def test_sem_o_custo_do_estoque_a_linha_fica_como_esta(client, auth_as, cena, cadastro):
    db = cena.db
    db.add_all(_cafeteiras(cena))
    await db.commit()
    auth_as(cena.leitor)
    await _listar(client, "eletro")  # nascem com 850,00
    eventos = select(func.count()).select_from(HistoricoEvento)
    assert (await db.execute(eventos)).scalar_one() == 1

    # O cadastro não traz o 110; o 220 está lá sem custo; e um excluído com custo não conta.
    cadastro.produtos = _erp(("ucm001m1.220", "active", None), ("ucm001m1.110", "deleted", "1"))
    est.limpar_cache()
    await _listar(client, "eletro")
    gravadas = await _gravadas(db)
    assert {p.custo_bling for p in gravadas.values()} == {Decimal("850.00")}

    # Cadastro com custo que não cabe na coluna (ou negativo): fica o da linha.
    cadastro.produtos = _erp(
        ("ucm001m1.110", "active", "100000000"), ("ucm001m1.220", "active", "-5")
    )
    est.limpar_cache()
    await _listar(client, "eletro")
    assert {p.custo_bling for p in (await _gravadas(db)).values()} == {Decimal("850.00")}

    # A leitura do cadastro falhou: tudo como estava.
    cadastro.produtos = None
    est.limpar_cache()
    await _listar(client, "eletro")
    assert {p.custo_bling for p in (await _gravadas(db)).values()} == {Decimal("850.00")}
    assert (await db.execute(eventos)).scalar_one() == 1  # nada foi gravado depois de nascer


async def test_linha_nasce_com_o_custo_do_estoque(client, auth_as, cena, cadastro):
    db = cena.db
    db.add_all(_cafeteiras(cena))
    await db.commit()
    # O Estoque já diz 880,00 no 110; o 220 o cadastro não traz (vale a cópia: 850,00).
    cadastro.produtos = _erp(("ucm001m1.110", "active", "880"))
    auth_as(cena.leitor)
    eletro = await _listar(client, "eletro")
    assert Decimal(str(eletro["ucm001m1.110"]["custo_bling"])) == Decimal("880.00")
    assert Decimal(str(eletro["ucm001m1.220"]["custo_bling"])) == Decimal("850.00")
    # Uma gravação só: nasceram já certas, sem acerto depois.
    ev = (await db.execute(select(HistoricoEvento))).scalar_one()
    assert ev.acao == "criou 2 linhas de Compras pelo Estoque"


# ─── as regras puras ─────────────────────────────────────────────────────────


def test_custos_do_erp():
    assert est.custos_do_erp(None) is None  # cadastro não lido
    assert est.custos_do_erp([]) == {}
    cad = _erp(
        (" DG052.CI ", "active", "100.5"),
        ("dg052.ci", "inactive", "999"),  # código repetido: vale o primeiro
        ("dg053.ci", "inactive", "0"),  # inativo conta; zero é custo
        ("dg054.ci", "deleted", "70"),  # excluído não conta
        ("dg055.ci", "", None),  # sem custo no cadastro
        ("", "active", "5"),
    )
    assert est.custos_do_erp(cad) == {"dg052.ci": Decimal("100.5"), "dg053.ci": Decimal("0")}


def _vista(custos: dict[str, Decimal] | None) -> est.VistaEstoque:
    return est.VistaEstoque(
        tags=list(TAGS),
        bases={},
        existentes=frozenset({"ucm001m1.110", "ucm001m1.220", "dg052.ci", "b001.12"}),
        fabricantes={},
        lida=True,
        custos_erp=custos,
    )


def _gravada(categoria: str, sku: str, custo: str | None) -> est.LinhaGravada:
    return est.LinhaGravada(
        id=uuid4(),
        categoria=categoria,
        sku=sku,
        custo_bling=Decimal(custo) if custo is not None else None,
    )


def test_plano_dos_custos():
    cafe_110 = _gravada("eletro", "ucm001m1.110", "850.00")
    cafe_220 = _gravada("eletro", " UCM001M1.220 ", "680.00")  # já igual (sem caixa e espaços)
    celular = _gravada("celular", "dg052.ci", "100.00")
    mala = _gravada("mala", "b001.12", "55.00")  # o cadastro não traz
    linhas = [cafe_110, cafe_220, celular, mala]
    custos = {
        "ucm001m1.110": Decimal("880"),
        "ucm001m1.220": Decimal("680"),
        "dg052.ci": Decimal("100.006"),  # centavos: 100,01
    }
    todas = ("celular", "eletro", "mala")

    plano = est.planejar(_vista(custos), linhas, todas)
    assert not plano.criar and not plano.trocar and not plano.vazio
    assert sorted((c.sku, c.de, c.para) for c in plano.custos) == [
        ("dg052.ci", Decimal("100.00"), Decimal("100.01")),
        ("ucm001m1.110", Decimal("850.00"), Decimal("880.00")),
    ]
    assert {c.id for c in plano.custos} == {cafe_110.id, celular.id}

    # Só o departamento que a tela pediu.
    so_eletro = est.planejar(_vista(custos), linhas, ("eletro",))
    assert [(c.sku, c.para) for c in so_eletro.custos] == [("ucm001m1.110", Decimal("880.00"))]

    # Cadastro do ERP não lido, ou sem os códigos: nada a acertar.
    assert est.planejar(_vista(None), linhas, todas).vazio
    assert est.planejar(_vista({}), linhas, todas).vazio

    # Tudo igual: nada.
    iguais = {"ucm001m1.110": Decimal("850"), "ucm001m1.220": Decimal("680.00")}
    assert est.planejar(_vista(iguais), linhas, todas).vazio


def test_acao_do_historico():
    assert est._acao(0, 0, 1) == "acertou o Custo de uma linha de Compras pelo do Estoque"
    assert est._acao(1, 0, 3) == (
        "criou a linha de Compras pelo Estoque e "
        "acertou o Custo de 3 linhas de Compras pelo do Estoque"
    )
    assert est._acao(2, 1) == (
        "criou 2 linhas de Compras pelo Estoque e "
        "trocou o código de uma linha de Compras pelo do Estoque"
    )


def test_o_bling_nao_regrava_mais_o_custo_da_compras():
    """O repasse do custo do Bling à Compras saiu dos dois lugares: senão a cada envio do produto
    (e uma vez por dia) o custo mudado no Estoque voltava ao do Bling."""
    assert not hasattr(product_cost_sync, "run_sync_import_bling_costs")
    assert not hasattr(sync_orchestrator, "ImportProduct")
