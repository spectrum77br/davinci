"""M-549 (06/12/2026), revisão: casos do pedido que os testes da queima de estoque não cobriam.

  * Item 7, o número que DIVIDE a linha com outro: a queima tira só ele (a linha protegida — preço
    fixado e cartão vermelho — fica ativa com o outro número, sem virar pendência) e, quando a peça
    volta, ele volta para a MESMA linha, com o preço fixado e o cartão.
  * Item 5 com a marca: o número desligado pela regra NÃO é religado enquanto as categorias
    divergem ou o Disponível é desconhecido (vai para as listas da rodada).
Dados FALSOS: a cena da M-526 com a carga gravada e a categoria Avulso
(tests/test_vendas_queima_m549).
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CentroCusto, ProdutoRegra, ProdutoRegraCondicao
from app.services import vendas_queima as queima
from app.services.pricing import linhas_do_cadastro as ldc
from tests import test_vendas_linhas_acerto_m526 as p2
from tests import test_vendas_linhas_carga_m526 as p1
from tests import test_vendas_queima_m549 as q

# As fixtures da M-526 e da cena da queima (as autouse — redis_falso e fila — precisam vir junto).
cena, carregada, redis_falso, fila, queima_cena = (
    q.cena,
    q.carregada,
    q.redis_falso,
    q.fila,
    q.queima_cena,
)

# O z2816: o mesmo nome, custo, cor, condição e categoria do z2815 → a mesma linha.
EXTRA = (
    *q.EXTRA,
    ("z2816.ci", "Uranyx Q15 6.128 - Preto", "simple", "active", "Celular", "300.00"),
)
PRODUTOS = p1._produtos(EXTRA)
SALDOS = [*q.SALDOS, q._s("z2816.ci", 1)]


async def test_numero_da_queima_sai_da_linha_que_divide_e_volta_para_a_mesma(
    db: AsyncSession, queima_cena
):
    celular = (
        await db.execute(select(CentroCusto.id).where(CentroCusto.nome == "Celular"))
    ).scalar_one()
    db.add(
        ProdutoRegra(
            sku_base="z2816",
            centro_custo_id=celular,
            categoria_venda_id=queima_cena.avulso,
            garantia_meses=3,
            cor_id=await p2._id_do_cadastro(db, "Preto"),
        )
    )
    db.add(ProdutoRegraCondicao(sku_base="z2816", condicao_id=await p2._id_do_cadastro(db, "Novo")))
    await db.commit()
    z2815 = queima_cena.linha["z2815"]
    fixados = await q._overrides(db, z2815)
    _, linhas = await p2._acertar(db, PRODUTOS)
    assert (linhas[z2815]["sku"], linhas[z2815]["is_active"]) == ("z2815,z2816", True)
    juntos = linhas[z2815]

    # z2815 0 + z2816 1: só o z2815 é desligado (cada número tem o seu Disponível).
    r = await queima.rodar(db, produtos=PRODUTOS, saldos=SALDOS)
    assert (r.desligados, r.religados) == (["z2815", "z2900"], [])
    ra, linhas = await p2._acertar(db, PRODUTOS)
    assert (linhas[z2815]["sku"], linhas[z2815]["is_active"]) == ("z2816", True), (
        "sai só o número da queima; a linha fica com o outro"
    )
    assert not [p for p in ra.pendencias if "z2815" in p or "z2816" in p], ra.pendencias
    assert await q._overrides(db, z2815) == fixados

    # Volta peça no z2815: religa e ele volta para a MESMA linha, como era.
    r = await queima.rodar(db, produtos=PRODUTOS, saldos=q._com(SALDOS, {"z2815.ci": 1}))
    assert r.religados == ["z2815"]
    _, linhas = await p2._acertar(db, PRODUTOS)
    assert linhas[z2815] == juntos
    assert await q._overrides(db, z2815) == fixados


def test_marcado_nao_religa_com_categoria_que_diverge_ou_disponivel_desconhecido():
    d = q._disp(q._s("z2880.ci", 2), q._s("z2880.sp", 0), q._s("z2881.ci", None))
    plano = queima.decidir(
        [
            # Desligado pela regra; depois um código foi para uma categoria que obedece.
            q._n("z2880", False, True, vendas=False, marcado=True),
            # Desligado pela regra; o ERP não sabe o saldo do código ("—").
            q._n("z2881", False, vendas=False, marcado=True),
        ],
        d,
    )
    assert plano.trocas == []
    assert plano.divergentes == ["z2880: categorias de venda que divergem (Avulso)"]
    assert plano.desconhecidos == ["z2881: Disponível desconhecido (z2881.ci —)"]


def test_linha_sem_numero_do_cadastro_nao_e_liberada():
    """`linhas_da_queima` só libera linha com algum número do cadastro: a que não tem nenhum (só
    códigos que o ERP não conhece) segue a regra de sempre."""
    plano = ldc.planejar(ldc.agrupar([]), [p1._l(20, "z9999", "Sem cadastro")], reativar=True)
    assert [m.acao for m in plano.mudancas] == [ldc.DESATIVAR]
    assert ldc.linhas_da_queima(plano, {"z9999"}) == set()
    assert UUID(int=20) not in ldc.linhas_da_queima(plano, {"z2815"})
