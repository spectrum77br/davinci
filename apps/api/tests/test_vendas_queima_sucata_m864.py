"""M-864 (14/12/2026, Prévia 153 parte C): a queima de estoque (M-549) continua valendo para a linha
SUCATA (Condição Salvado + Categoria de venda Avulso + nome terminando em " SUCATA"), como para
todo Avulso: sem peça no estoque ela sai da Vendas; voltou a peça, a MESMA linha volta.

A cena é a da M-549, com dados FALSOS: o z2815 vira Salvado e ganha SUCATA no fim do nome.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import PricingProduct, ProdutoCadastro, ProdutoCadastroTipo, ProdutoRegraCondicao
from app.models.produto_cadastro import CHAVE_CONDICAO
from app.services import vendas_queima as queima
from app.services.pricing.linha_sucata import linhas_sucata
from tests import test_vendas_linhas_acerto_m526 as p2
from tests import test_vendas_linhas_carga_m526 as p1
from tests import test_vendas_queima_m549 as q

# Só as fixtures: os testes de lá não rodam aqui.
cena, carregada, redis_falso, fila = q.cena, q.carregada, q.redis_falso, q.fila
queima_cena = q.queima_cena


async def _condicao_salvado(db: AsyncSession) -> UUID:
    achada = (
        await db.execute(select(ProdutoCadastro.id).where(ProdutoCadastro.nome == "Salvado"))
    ).scalar_one_or_none()
    if achada is not None:
        return achada
    tipo = (
        await db.execute(
            select(ProdutoCadastroTipo.id).where(ProdutoCadastroTipo.chave == CHAVE_CONDICAO)
        )
    ).scalar_one()
    nova = ProdutoCadastro(tipo_id=tipo, nome="Salvado")
    db.add(nova)
    await db.flush()
    return nova.id


async def _e_sucata(db: AsyncSession, linha_id: UUID) -> bool:
    linha = await db.get(PricingProduct, linha_id, populate_existing=True)
    return linha_id in await linhas_sucata(db, [linha])


async def test_queima_tira_e_devolve_a_linha_sucata(db: AsyncSession, queima_cena):
    z2815 = queima_cena.linha["z2815"]
    assert not await _e_sucata(db, z2815)
    await db.execute(
        update(ProdutoRegraCondicao)
        .where(ProdutoRegraCondicao.sku_base == "z2815")
        .values(condicao_id=await _condicao_salvado(db))
    )
    await db.commit()
    produtos = p1._produtos(
        tuple(
            (sku, "Uranyx Q15 6.128 SUCATA" if sku == "z2815.ci" else nome, *resto)
            for sku, nome, *resto in q.EXTRA
        )
    )
    _r, linhas = await p2._acertar(db, produtos)
    assert linhas[z2815]["is_active"] is True
    assert linhas[z2815]["name"].endswith(" SUCATA") and await _e_sucata(db, z2815)

    r = await queima.rodar(db, produtos=produtos, saldos=q.SALDOS)
    assert "z2815" in r.desligados, "Disponível 0"
    _r, linhas = await p2._acertar(db, produtos)
    assert linhas[z2815]["is_active"] is False

    r = await queima.rodar(db, produtos=produtos, saldos=q._com(q.SALDOS, {"z2815.ci": 1}))
    assert r.religados == ["z2815"]
    _r, linhas = await p2._acertar(db, produtos)
    assert linhas[z2815]["is_active"] is True and await _e_sucata(db, z2815)
