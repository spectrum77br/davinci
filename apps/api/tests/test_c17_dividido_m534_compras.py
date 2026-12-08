# ruff: noqa: F811, S608 — a cena (fixture) vem de tests/test_importacao_estoque_m270.py
"""M-534, revisão (06/12/2026): a tela Compras MUDA depois do --gravar.

A M-534 copia o Compras do 6.9 para o 6.52 (o pedido manda). A tela Compras (a Importação,
services/importacao_estoque.sincronizar_linhas, M-270/M-519) cria SOZINHA a linha de todo número
com Compras = Sim, Simples, ativo e do centro do departamento — e os 6.52 já estão na cópia do
Bling. A simulação tem de listar essas linhas (`prever_compras`), e a lista tem de ser a que
nasce de verdade quando alguém abre a tela depois do --gravar.

- dg106 (Compras Sim, centro herdado Celular pela categoria) → dg118.ci nasce (o .ci vence o .sp);
- dg107 (Compras Não) → dg116 não nasce;
- dg108 (Compras Sim, centro ESCOLHIDO Celular) → dg117.ci nasce, mesmo com a categoria do
  dg117.ci sem centro (o centro escolhido é copiado);
- as linhas do 6.9 não mudam; a previsão não grava nada;
- o --desfazer lista as linhas nascidas e não as apaga (com o Compras de volta a Não, saem).
Só dados FALSOS; nenhuma rede.
"""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.erp_local import c17_dividido_m534 as m
from app.models import ImportProduct, ProdutoRegra
from app.services import importacao_estoque as est
from tests.conftest import TEST_SCHEMA
from tests.test_importacao_estoque_m270 import (  # noqa: F401 — a cena é fixture
    _cadastro_do_erp_fora,  # M-615: sem ERP nos testes (fixture automática)
    _produto,
    cena,
)

CUSTO = Decimal("635")
CELULAR, ACESSORIOS = 111, 333
NOME_652 = 'Uranyx C17 6.52" 16.128 - '


def _c17(cena) -> list:
    return [
        # A cópia do Bling: os 6.9 (com linha na tela Compras) e os 6.52 (sem linha).
        _produto(cena, "dg106.ci", 'Uranyx C17 6.9" 16.128 - Azul', custo=CUSTO, categoria=CELULAR),
        _produto(
            cena, "dg107.ci", 'Uranyx C17 6.9" 16.128 - Laranja', custo=CUSTO, categoria=CELULAR
        ),
        _produto(
            cena, "dg108.ci", 'Uranyx C17 6.9" 16.128 - Prata', custo=CUSTO, categoria=CELULAR
        ),
        _produto(cena, "dg118.sp", NOME_652 + "Azul", custo=CUSTO, categoria=CELULAR),
        _produto(cena, "dg118.ci", NOME_652 + "Azul", custo=CUSTO, categoria=CELULAR),
        _produto(cena, "dg116.ci", NOME_652 + "Laranja", custo=CUSTO, categoria=CELULAR),
        # Categoria sem centro: só o centro escolhido no dg108 (copiado) faz a linha nascer.
        _produto(cena, "dg117.ci", NOME_652 + "Prata", custo=CUSTO, categoria=ACESSORIOS),
        ProdutoRegra(sku_base="dg106", compras=True),
        ProdutoRegra(sku_base="dg107", compras=False),
        ProdutoRegra(sku_base="dg108", compras=True, centro_custo_id=cena.centros["Celular"].id),
        ImportProduct(categoria="celular", sku="dg106.ci", modelo_bling="Uranyx C17 16.128 - Azul"),
        ImportProduct(
            categoria="celular", sku="dg108.ci", modelo_bling="Uranyx C17 16.128 - Prata"
        ),
    ]


async def _linhas(db: AsyncSession) -> list[tuple[str, str, str | None]]:
    await db.commit()
    return [
        tuple(r)
        for r in (
            await db.execute(
                select(
                    ImportProduct.categoria, ImportProduct.sku, ImportProduct.modelo_bling
                ).order_by(ImportProduct.sku)
            )
        ).all()
    ]


async def _prever(db: AsyncSession) -> dict:
    est.limpar_cache()
    dados = await m.ler_davinci(db)
    previsto = await m.prever_compras(db, dados)
    await db.rollback()
    return previsto


async def _abrir_a_tela(db: AsyncSession) -> None:
    """O que a tela Compras faz ao abrir: lê o Estoque e cria as linhas que faltam."""
    est.limpar_cache()
    vista = await est.vista_do_estoque(db)
    await est.sincronizar_linhas(db, vista, tuple(est.DEPARTAMENTOS))


async def _apagar_copias(db: AsyncSession) -> None:
    await db.rollback()
    for nome in (
        (
            await db.execute(
                text(
                    "SELECT table_name FROM information_schema.tables WHERE table_schema = :s"
                    " AND table_name LIKE 'produto_regras_backup_m534%'"
                ),
                {"s": TEST_SCHEMA},
            )
        )
        .scalars()
        .all()
    ):
        await db.execute(text(f'DROP TABLE IF EXISTS "{TEST_SCHEMA}".{nome}'))
    await db.commit()


async def test_simulacao_lista_as_linhas_que_nascem_e_sao_as_que_nascem_de_verdade(cena):
    db = cena.db
    db.add_all(_c17(cena))
    await db.commit()
    antes = await _linhas(db)
    try:
        # Hoje: abrir a tela não cria nada do C17 (os 6.52 estão com Compras = Não).
        await _abrir_a_tela(db)
        assert await _linhas(db) == antes

        previsto = await _prever(db)
        assert previsto["linhas"] == [["celular", "dg106.ci"], ["celular", "dg108.ci"]]
        assert previsto["nascem"] == [
            {
                "categoria": "celular",
                "sku": "dg117.ci",
                "nome": NOME_652 + "Prata",
                "custo": "635.00",
            },
            {
                "categoria": "celular",
                "sku": "dg118.ci",
                "nome": NOME_652 + "Azul",
                "custo": "635.00",
            },
        ]
        assert await _linhas(db) == antes  # a previsão não grava nada

        # O --gravar do DaVinci: depois dele, a previsão continua a mesma até alguém abrir.
        assert (await m.gravar_davinci(db))["estado"] == "gravado"
        assert (await _prever(db))["nascem"] == previsto["nascem"]
        await _abrir_a_tela(db)
        depois = await _linhas(db)
        nasceram = sorted(set(depois) - set(antes))
        assert nasceram == [(c["categoria"], c["sku"], c["nome"]) for c in previsto["nascem"]]
        assert [x for x in depois if x in antes] == antes  # as do 6.9 não mudam
        assert (await _prever(db))["nascem"] == []

        # --desfazer: lista as nascidas e não as apaga; com o Compras de volta a Não, saem.
        plano = await m.planejar_desfazer_davinci(db)
        await db.rollback()
        assert plano["compras"] == [["celular", "dg117.ci"], ["celular", "dg118.ci"]]
        assert (await m.desfazer_davinci(db))["estado"] == "desfeito"
        assert await _linhas(db) == depois
        est.limpar_cache()
        vista = await est.vista_do_estoque(db)
        await db.rollback()
        assert not vista.compras_da_linha("dg117.ci") and not vista.compras_da_linha("dg118.ci")
        assert vista.compras_da_linha("dg106.ci") and vista.compras_da_linha("dg108.ci")
    finally:
        await _apagar_copias(db)


async def test_previsao_com_erro_na_leitura_nao_para_a_simulacao(cena, monkeypatch):
    db = cena.db

    async def falha(_session):
        raise RuntimeError("leitura caiu")

    monkeypatch.setattr(m, "prever_compras", lambda s, d: falha(s))
    r = await m._prever_compras_seguro(db, {})
    assert r == {"erro": "RuntimeError: leitura caiu"}
    # A transação segue de pé (savepoint): a leitura do resto continua.
    assert (await db.execute(select(func.count()).select_from(ImportProduct))).scalar_one() == 0
    await db.rollback()
