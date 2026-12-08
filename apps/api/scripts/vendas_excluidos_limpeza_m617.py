"""M-617 item 5 (07/12/2026): a limpeza única das linhas da tela Vendas que ficaram presas como
pendência "Linha sem produto do cadastro que NÃO desativo sozinho" porque TODOS os códigos delas
estão "deleted" no cadastro do ERP (excluídos na lixeira do Estoque › Produtos ou pela API).

É a rede de segurança da M-617 (a chave vendas_linhas_rede_produto_excluido) uma vez, só com o que
ela faz: desativa (is_active = false, nunca apaga), mesmo protegida, a linha cujos códigos estão
todos "deleted" (código que falta no CSV não conta), com o Histórico "desativada: produto
excluído na tabela de produtos (…)". Não mexe em Kit N nem em mais nada (o acerto de 5 min faz o
resto). NÃO é a carga da M-526 (--desativar-protegidas): aquela refaria o casamento sem as
junções da M-584.

    uv run python -m scripts.vendas_excluidos_limpeza_m617            # simula (banco só leitura)
    uv run python -m scripts.vendas_excluidos_limpeza_m617 --gravar   # grava, numa transação

Saída: as linhas que saem (departamento, id, Descrição, códigos, proteção) e as linhas ativas por
departamento antes → depois."""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections import Counter

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import app.db as _db
from app.services.pricing import linhas_do_cadastro as ldc
from app.services.pricing import linhas_do_cadastro_acerto as acerto
from app.services.pricing import linhas_do_cadastro_leitura as leitura
from scripts.vendas_linhas_carga_m526 import _engine_so_leitura


def _argumentos(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--gravar", action="store_true", help="grava (sem ela: só simula)")
    return p.parse_args(argv)


async def rodar(
    session: AsyncSession,
    produtos: list[leitura.ProdutoErp],
    *,
    gravar: bool,
    saida=print,
) -> acerto.ResultadoAcerto | None:
    """Simula (e, com `gravar`, grava). None = a carga da M-526 não está gravada (nada roda)."""
    if not await acerto.ligadas(session):
        saida("A carga da M-526 não está gravada: o acerto está desligado. Nada a fazer.")
        await session.rollback()
        return None
    lido = await acerto._ler_e_planejar(session, produtos, rede=True)
    so = acerto.so_da_exclusao(lido.plano)
    saem = [m for m in so.mudancas if m.acao == ldc.DESATIVAR]
    ativas = Counter(x.departamento for x in lido.linhas if x.ativa and x.departamento)
    depois = ativas - Counter(m.departamento for m in saem)
    saida(f"Linhas que saem: {len(saem)}")
    for m in sorted(saem, key=lambda m: (m.departamento, ldc.ordem_natural(m.linha.sku))):
        protecao = "; ".join(m.motivos) or "sem proteção"
        saida(f"  [{m.departamento}] {m.linha.id} “{m.linha.name}” [{m.linha.sku}] — {protecao}")
    saida("Linhas ativas por departamento (antes → depois):")
    for d in ldc.DEPARTAMENTOS:
        saida(f"  {d}: {ativas[d]} → {depois[d]}")
    if not gravar:
        await session.rollback()
        saida("SIMULAÇÃO: nada foi gravado.")
        return acerto.ResultadoAcerto(acerto.EM_DIA if not saem else "simulado")
    if not saem:
        await session.rollback()
        saida("Nada a gravar.")
        return acerto.ResultadoAcerto(acerto.EM_DIA)
    r = await acerto._travar_e_gravar(session, so, lido.linhas, lido.raiz_de, [])
    saida(f"Gravado: {r.situacao} {dict(r.feito)}")
    if r.situacao == acerto.ACERTADO:
        await acerto.pedir(session)
    return r


async def _rodar(args: argparse.Namespace) -> int:
    try:
        produtos = leitura.ler_produtos_csv(await leitura.buscar_produtos_do_erp())
    except leitura.CadastroErpError as e:
        print(str(e), file=sys.stderr)
        return 2
    if args.gravar:
        async with _db.SessionLocal() as session:
            r = await rodar(session, produtos, gravar=True)
        return 0 if r is not None and r.situacao in (acerto.ACERTADO, acerto.EM_DIA) else 3
    engine = _engine_so_leitura("m617", isolation_level="REPEATABLE READ")
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as session:
            await rodar(session, produtos, gravar=False)
    finally:
        await engine.dispose()
    return 0


def main(argv: list[str] | None = None) -> int:
    return asyncio.run(_rodar(_argumentos(argv)))


if __name__ == "__main__":
    sys.exit(main())
