"""M-518 — carga inicial do interruptor Compras (pedido do dono, 05/12/2026).

"A princípio, pode marcar todos os produtos simples com a flag compras sim. Depois faça a
filtragem manualmente." Liga Compras (produto_regras.compras) em TODO número Simples — sem "+" e sem
código Composto —, de qualquer situação (ativo ou inativo; o excluído não conta), centro e
condição. Kit fica Não. Quem já está Sim fica. A leitura dos números é a de
scripts/produto_numeros_carga.py. Número com mais de uma Descrição: a carga para e lista (com
--pular-repetidos grava sem eles, que ficam como estão).

SIMULA por padrão, numa transação só de leitura: mostra a contagem por centro e formato (números e
códigos, ativos e inativos), os kits que ficam Não e o número com mais de uma Descrição (com ele a
carga não grava). Roda na produção antes da migration 0580 (sem gravar nada).

A lista do Produtos 2 vem do ERP, pela entrada (`--erp -`; sem ela, o cadastro do DaVinci, que em
06/12/2026 tinha 45 números Simples a menos):

    ERP="docker exec -w /app davinci-erp_worker-1 uv run --no-sync python -m \\
      app.erp_local.produtos_numeros_m518 --database /var/lib/davinci-erp/erp.sqlite3"
    API="docker compose -f docker-compose.yml -f docker-compose.prod.yml run --rm --no-deps -T api"
    $ERP | $API python -m scripts.produto_compras_carga_m518 --erp -            # simula
    $ERP | $API python -m scripts.produto_compras_carga_m518 --erp - --gravar   # grava
    $API python -m scripts.produto_compras_carga_m518 --desfazer                # desfaz

--gravar (depois da migration 0580 e do código novo): tudo ou nada. Antes de mudar, guarda a cópia
em `produto_regras_backup_m518_<AAAAMMDD>` (número, se a linha já existia e o Compras de antes) e
grava UM registro no Histórico por produto, com o motivo "Carga inicial Compras" ("Compras
(interruptor): Não → Sim"). Com uma cópia ainda não desfeita, não grava de novo (carga única).

--desfazer: volta EXATAMENTE o que a carga mudou, pela cópia mais nova (ou `--copia NOME`): o número
que ainda está Sim volta a Não (Histórico "Desfazer carga inicial Compras"); a linha que a carga
criou e que só tem os padrões sai. O número que alguém mexeu depois (já está Não) fica e é listado.
M-518, revisão (06/12/2026): também o que alguém desligou e religou depois (Sim → Não → Sim, pelo
Histórico, produto_numeros_carga.mexidos_no_historico): o Sim de agora é escolha da pessoa, fica e
é listado.
"""

# ruff: noqa: S608, T201 — o schema e a tabela da cópia são nomes fixos, não dado da pessoa

from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import date

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as _db
from scripts import produto_numeros_carga as pn

PREFIXO = "produto_regras_backup_m518_"
ACAO = "Carga inicial Compras"
ACAO_DESFAZER = "Desfazer carga inicial Compras"


async def rodar(
    session: AsyncSession,
    *,
    gravar: bool = False,
    dia: date | None = None,
    erp: list | None = None,
    pular_repetidos: bool = False,
) -> int:
    """Mostra e, só com `gravar`, grava. Devolve quantos números mudam."""
    if not gravar:
        await session.execute(text("SET TRANSACTION READ ONLY"))
    print("GRAVANDO" if gravar else "SIMULAÇÃO (nada é gravado)")
    leitura = await pn.carregar(session, erp)
    numeros = list(leitura.numeros.values())
    simples = [n for n in numeros if not n.kit]
    kits = [n for n in numeros if n.kit]
    pulados = {n.base for n in leitura.repetidos} if pular_repetidos else set()
    mudam = [n for n in simples if not n.valor("compras") and n.base not in pulados]
    pn.cabecalho(leitura)
    pn.contagem("COMPRAS = SIM (todos os Simples, de qualquer situação):", simples)
    pn.contagem('FICAM NÃO (kits: Composto ou com "+"):', kits)
    kit_ligado = [n.base for n in kits if n.valor("compras")]
    if kit_ligado:
        print(f"\n  Kit com Compras Sim (a carga não mexe): {', '.join(sorted(kit_ligado))}")
    print(
        f"\nJá estão Sim: {len(simples) - len(mudam)}. Mudam (Não → Sim): {len(mudam)}"
        f" ({sum(n.ativo for n in mudam)} ativos, {sum(not n.ativo for n in mudam)} inativos)."
    )
    repetidos = pn.mostrar_repetidos(leitura)
    if not gravar:
        await session.rollback()
        print("Para gravar: --gravar (depois da migration 0580)." if mudam else "Nada a gravar.")
        return len(mudam)
    if repetidos and not pular_repetidos:
        await session.rollback()
        raise SystemExit("Nada foi gravado: há número com mais de uma Descrição (lista acima).")
    if not await pn.tem_coluna(session, "compras"):
        await session.rollback()
        raise SystemExit("Nada foi gravado: rode antes a migration 0580 (coluna compras).")
    for anterior in await pn.copias(session, PREFIXO):
        pendente = await session.scalar(
            text(f"SELECT count(*) FROM {pn.tabela(anterior)} WHERE desfeito_em IS NULL")
        )
        if pendente:
            await session.rollback()
            raise SystemExit(
                f"Nada foi gravado: a carga já foi gravada ({anterior}, {pendente} números). "
                "Para gravar de novo, desfaça antes (--desfazer)."
            )
    copia = await pn.nome_livre(session, PREFIXO, dia or date.today())
    await session.execute(
        text(
            f"CREATE TABLE {pn.tabela(copia)} (sku_base text PRIMARY KEY,"
            " existia boolean NOT NULL, compras_antes boolean NOT NULL,"
            " gravado_em timestamptz NOT NULL DEFAULT now(), desfeito_em timestamptz)"
        )
    )
    for n in sorted(mudam, key=lambda n: n.base):
        criou = await pn.garantir_linha(session, n.base)
        await session.execute(
            text(
                f"INSERT INTO {pn.tabela(copia)} (sku_base, existia, compras_antes)"
                " VALUES (:b, :existia, false)"
            ),
            {"b": n.base, "existia": not criou},
        )
        await pn.no_historico(
            session,
            n.base,
            ACAO,
            f"UPDATE {pn.tabela('produto_regras')} SET compras = true WHERE sku_base = :b",
            {"b": n.base},
        )
    await session.commit()
    print(f"Gravados: {len(mudam)}. Cópia em {pn.schema()}.{copia}")
    return len(mudam)


async def desfazer(session: AsyncSession, *, copia: str | None = None) -> int:
    """Volta o que a carga mudou. Devolve quantos números voltaram."""
    nomes = await pn.copias(session, PREFIXO)
    copia = copia or (nomes[0] if nomes else None)
    if not copia or copia not in nomes:
        raise SystemExit(f"Nada foi desfeito: não achei a cópia {copia or PREFIXO + '<AAAAMMDD>'}.")
    linhas = (
        await session.execute(
            text(
                f"SELECT b.sku_base, b.existia, b.compras_antes, r.compras"
                f" FROM {pn.tabela(copia)} b"
                f" LEFT JOIN {pn.tabela('produto_regras')} r ON r.sku_base = b.sku_base"
                " WHERE b.desfeito_em IS NULL ORDER BY b.sku_base"
            )
        )
    ).all()
    # M-518, revisão (06/12/2026): quem mexeu no Compras depois da carga, mesmo voltando ao Sim.
    mexeu = await pn.mexidos_no_historico(session, copia, ("compras",), ACAO)
    voltaram, mexidos, apagadas = 0, [], 0
    for base, existia, antes, agora in linhas:
        if agora is True and base not in mexeu:
            await pn.no_historico(
                session,
                base,
                ACAO_DESFAZER,
                f"UPDATE {pn.tabela('produto_regras')} SET compras = :a WHERE sku_base = :b",
                {"a": antes, "b": base},
            )
            voltaram += 1
            if not existia and await pn.apagar_se_vazia(session, base):
                apagadas += 1
        else:
            mexidos.append(base)
        await session.execute(
            text(f"UPDATE {pn.tabela(copia)} SET desfeito_em = now() WHERE sku_base = :b"),
            {"b": base},
        )
    await session.commit()
    print(
        f"Desfeito pela cópia {copia}: {voltaram} números voltaram a Não ({apagadas} linhas que a"
        f" carga criou saíram)."
    )
    if mexidos:
        print(f"Mexidos depois da carga (ficaram como estão): {', '.join(mexidos)}")
    return voltaram


async def _rodar(a: argparse.Namespace) -> None:
    erp = pn.ler_erp(a.erp) if a.erp else None
    async with _db.SessionLocal() as session:
        if a.desfazer:
            await desfazer(session, copia=a.copia)
        else:
            await rodar(session, gravar=a.gravar, erp=erp, pular_repetidos=a.pular_repetidos)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="M-518: carga inicial do Compras (Simples = Sim).")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--gravar", action="store_true", help="grava (sem isto, só mostra)")
    g.add_argument("--desfazer", action="store_true", help="volta o que a carga mudou")
    p.add_argument("--copia", help="a tabela de cópia a desfazer (padrão: a mais nova)")
    p.add_argument(
        "--erp", help='a lista do Produtos 2 (app.erp_local.produtos_numeros_m518; "-" = a entrada)'
    )
    p.add_argument(
        "--pular-repetidos",
        action="store_true",
        help="grava sem os números com mais de uma Descrição (eles ficam como estão)",
    )
    asyncio.run(_rodar(p.parse_args(argv)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
