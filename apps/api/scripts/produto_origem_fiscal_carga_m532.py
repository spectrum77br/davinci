"""M-532 — carga inicial da Origem fiscal (pedido do dono, 06/12/2026, Prévia 104).

"Depois de criada, pode anexar todas as origens fiscais como 0 nacional, que é o item 0 da foto 1."
Grava a origem 0 (`produto_regras.origem_fiscal`, migration 0581) em TODOS os produtos: ativos e
inativos, Simples e Compostos, de qualquer centro e condição. A leitura dos números é a de
scripts/produto_numeros_carga.py (número = código sem a tag de envio; o kit tem o seu). Quem já tem
uma origem gravada (alguém escolheu, ou o código z da Devolução levou a do produto de onde saiu)
fica como está e é listado. As linhas de `produto_regras` fora da lista (número só com códigos
excluídos, ou que a lista não tem) e sem origem também recebem a 0: depois da carga, nenhuma linha
fica sem origem.

Com a carga GRAVADA (a linha `origem_fiscal_m532` em `produto_regras_cargas`, na mesma transação),
o produto que não tem a origem gravada (o novo, do Incluir ou do cadastro do ERP) é lido com a 0
(services/produto_origem_fiscal). A nota fiscal não lê nada disto.

SIMULA por padrão, numa transação só de leitura: mostra quantos números e códigos recebem a 0, por
situação (ativo e inativo) e formato. Roda na produção antes da migration 0581 (sem gravar nada).
Ao contrário das cargas de Compras e Vendas, número com mais de uma Descrição não para a carga (a
origem é a mesma para todos).

A lista do Produtos 2 vem do ERP, pela entrada (`--erp -`; sem ela, o cadastro do DaVinci):

    ERP="docker exec -w /app davinci-erp_worker-1 uv run --no-sync python -m \\
      app.erp_local.produtos_numeros_m518 --database /var/lib/davinci-erp/erp.sqlite3"
    API="docker compose -f docker-compose.yml -f docker-compose.prod.yml run --rm --no-deps -T api"
    $ERP | $API python -m scripts.produto_origem_fiscal_carga_m532 --erp -            # simula
    $ERP | $API python -m scripts.produto_origem_fiscal_carga_m532 --erp - --gravar   # grava
    $API python -m scripts.produto_origem_fiscal_carga_m532 --desfazer                # desfaz

--gravar (depois da migration 0581 e do código novo): tudo ou nada. Antes de mudar, guarda a cópia
em `produto_regras_backup_m532_<AAAAMMDD>` (número e se a linha já existia) e grava UM registro no
Histórico por produto, com o motivo "Carga inicial Origem fiscal" ("Origem fiscal: — → 0"). Carga já
gravada (a linha `origem_fiscal_m532`): não grava de novo.

--desfazer: volta EXATAMENTE o que a carga mudou, pela cópia da carga gravada (ou `--copia NOME`,
que precisa ser ela): a origem que ainda é a 0 da carga volta a vazia (Histórico "Desfazer carga
inicial Origem fiscal"); a linha que a carga criou e que só tem os padrões sai; a
`origem_fiscal_m532` sai (o produto sem origem volta a ser lido sem). O número que alguém mexeu
depois da carga (pelo Histórico, mesmo que tenha voltado à 0) fica e é listado.
"""

# ruff: noqa: S608, T201 — o schema e a tabela da cópia são nomes fixos, não dado da pessoa

from __future__ import annotations

import argparse
import asyncio
import sys
from collections import defaultdict
from collections.abc import Iterable
from datetime import date

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as _db
from scripts import produto_numeros_carga as pn

PREFIXO = "produto_regras_backup_m532_"
ACAO = "Carga inicial Origem fiscal"
ACAO_DESFAZER = "Desfazer carga inicial Origem fiscal"
# FIXOS: os mesmos de models/origem_fiscal (CARGA_ORIGEM_M532 e ORIGEM_PADRAO; o teste confere).
# Não importa o modelo: a simulação roda na produção antes da migration 0581.
CARGA = "origem_fiscal_m532"
ORIGEM = 0
COLUNA = "origem_fiscal"
ATIVO, INATIVO = "Ativo", "Inativo"


def situacao(n: pn.Numero) -> str:
    """O número é ativo se algum código dele é ativo (a regra das outras cargas)."""
    return ATIVO if n.ativo else INATIVO


def contagem(titulo: str, numeros: Iterable[pn.Numero]) -> dict[str, int]:
    """Por situação e formato: números e códigos. Devolve os números por situação."""
    tab: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0])
    for n in numeros:
        t = tab[(situacao(n), n.formato)]
        t[0] += 1
        t[1] += len(n.codigos)
    print(f"\n{titulo}")
    print(f"  {'Situação':<9} {'Formato':<34} {'Números':>8} {'Códigos':>8}")
    por: dict[str, int] = {ATIVO: 0, INATIVO: 0}
    for (sit, formato), t in sorted(tab.items(), key=lambda kv: (kv[0][0] != ATIVO, kv[0][1])):
        print(f"  {sit:<9} {formato:<34} {t[0]:>8} {t[1]:>8}")
        por[sit] += t[0]
    for sit in (ATIVO, INATIVO):
        cods = sum(t[1] for (s, _), t in tab.items() if s == sit)
        print(f"  {'Total ' + sit.lower():<44} {por[sit]:>8} {cods:>8}")
    print(f"  {'TOTAL':<44} {sum(por.values()):>8} {sum(t[1] for t in tab.values()):>8}")
    return por


async def _tem_tabela(session: AsyncSession, nome: str) -> bool:
    return bool(
        await session.scalar(text("SELECT to_regclass(:t) IS NOT NULL"), {"t": pn.tabela(nome)})
    )


async def _carga_gravada(session: AsyncSession) -> str | None:
    """A cópia da carga gravada (None = não gravada; antes da 0580, a tabela nem existe)."""
    if not await _tem_tabela(session, "produto_regras_cargas"):
        return None
    return await session.scalar(
        text(f"SELECT copia FROM {pn.tabela('produto_regras_cargas')} WHERE nome = :n"),
        {"n": CARGA},
    )


async def _fora_da_lista(session: AsyncSession, bases: set[str]) -> list[str]:
    """As linhas de produto_regras sem origem cujo número não está na lista (só excluídos, ou que
    a lista não tem). `to_jsonb`: roda antes da 0581 (a coluna ainda não existe = sem origem)."""
    linhas = await session.execute(
        text(
            f"SELECT sku_base FROM {pn.tabela('produto_regras')} r"
            f" WHERE to_jsonb(r) ->> '{COLUNA}' IS NULL ORDER BY sku_base"
        )
    )
    return [b for (b,) in linhas.all() if b not in bases]


async def rodar(
    session: AsyncSession,
    *,
    gravar: bool = False,
    dia: date | None = None,
    erp: list | None = None,
) -> int:
    """Mostra e, só com `gravar`, grava. Devolve quantos números recebem a 0."""
    if not gravar:
        await session.execute(text("SET TRANSACTION READ ONLY"))
    print("GRAVANDO" if gravar else "SIMULAÇÃO (nada é gravado)")
    leitura = await pn.carregar(session, erp)
    numeros = sorted(leitura.numeros.values(), key=lambda n: n.base)
    pn.cabecalho(leitura)
    mudam = [n for n in numeros if n.valor(COLUNA) is None]
    ja = [n for n in numeros if n.valor(COLUNA) is not None]
    contagem(f"ORIGEM FISCAL = {ORIGEM} (todos os produtos da lista, de qualquer situação):", mudam)
    if ja:
        por_valor: dict[str, list[str]] = defaultdict(list)
        for n in ja:
            por_valor[str(n.valor(COLUNA))].append(n.base)
        print(f"\nJá têm origem gravada (ficam como estão): {len(ja)} números.")
        for valor, bases in sorted(por_valor.items()):
            print(f"  origem {valor}: {len(bases)} — {', '.join(bases)}")
    else:
        print("\nJá têm origem gravada (ficam como estão): nenhum.")
    fora = await _fora_da_lista(session, set(leitura.numeros))
    print(
        f"Linhas do DaVinci fora da lista e sem origem (número só com códigos excluídos, ou que a"
        f" lista não tem; também recebem a {ORIGEM}): {len(fora)}"
        f"{' — ' + ', '.join(fora) if fora else ''}."
    )
    sem_linha = sum(1 for n in mudam if n.regra is None)
    total = len(mudam) + len(fora)
    print(
        f"\nRecebem a origem {ORIGEM}: {total} números ({len(mudam)} da lista, {len(fora)} fora"
        f" dela); {sem_linha} ainda sem linha no DaVinci (a carga cria)."
    )
    gravada = await _carga_gravada(session)
    if not gravar:
        await session.rollback()
        if gravada:
            print(f"A carga JÁ está gravada (cópia {gravada}): o --gravar recusa.")
        print("Para gravar: --gravar (depois da migration 0581 e do código novo).")
        return total
    if not await pn.tem_coluna(session, COLUNA) or not await _tem_tabela(
        session, "origens_fiscais"
    ):
        await session.rollback()
        raise SystemExit("Nada foi gravado: rode antes a migration 0581 (coluna origem_fiscal).")
    if gravada:
        await session.rollback()
        raise SystemExit(
            f"Nada foi gravado: a carga já está gravada (cópia {gravada}). Para gravar de novo,"
            " desfaça antes (--desfazer)."
        )
    copia = await pn.nome_livre(session, PREFIXO, dia or date.today())
    await session.execute(
        text(
            f"CREATE TABLE {pn.tabela(copia)} (sku_base text PRIMARY KEY, existia boolean NOT NULL,"
            " gravado_em timestamptz NOT NULL DEFAULT now(), desfeito_em timestamptz)"
        )
    )
    regras = pn.tabela("produto_regras")
    gravados = 0
    for base in [n.base for n in mudam] + fora:
        criou = await pn.garantir_linha(session, base)
        await pn.no_historico(
            session,
            base,
            ACAO,
            f"UPDATE {regras} SET {COLUNA} = :o WHERE sku_base = :b AND {COLUNA} IS NULL",
            {"b": base, "o": ORIGEM},
        )
        await session.execute(
            text(f"INSERT INTO {pn.tabela(copia)} (sku_base, existia) VALUES (:b, :e)"),
            {"b": base, "e": not criou},
        )
        gravados += 1
    await session.execute(
        text(f"INSERT INTO {pn.tabela('produto_regras_cargas')} (nome, copia) VALUES (:n, :c)"),
        {"n": CARGA, "c": copia},
    )
    await session.commit()
    por = defaultdict(int)
    for n in mudam:
        por[situacao(n)] += 1
    print(
        f"Gravados: {gravados} números com a origem {ORIGEM} ({por[ATIVO]} ativos, {por[INATIVO]}"
        f" inativos, {len(fora)} fora da lista). Cópia em {pn.schema()}.{copia}. O produto novo"
        f" passa a nascer com a {ORIGEM}."
    )
    return gravados


async def desfazer(session: AsyncSession, *, copia: str | None = None) -> int:
    """Volta o que a carga mudou e tira a `origem_fiscal_m532`. Devolve quantos números voltaram."""
    gravada = await _carga_gravada(session)
    nomes = await pn.copias(session, PREFIXO)
    copia = copia or gravada or (nomes[0] if nomes else None)
    if not copia or copia not in nomes:
        raise SystemExit(f"Nada foi desfeito: não achei a cópia {copia or PREFIXO + '<AAAAMMDD>'}.")
    if gravada and copia != gravada:
        # Como a M-525 (revisão): a marca é da carga gravada agora; desfazer outra cópia não
        # voltava nada e tirava a marca, deixando a carga de agora gravada para sempre.
        raise SystemExit(
            f"Nada foi desfeito: a carga gravada agora é a da cópia {gravada}. Desfaça essa antes"
            " (--desfazer, sem --copia)."
        )
    regras = pn.tabela("produto_regras")
    linhas = (
        await session.execute(
            text(
                f"SELECT b.sku_base, b.existia, r.{COLUNA}"
                f" FROM {pn.tabela(copia)} b LEFT JOIN {regras} r ON r.sku_base = b.sku_base"
                " WHERE b.desfeito_em IS NULL ORDER BY b.sku_base"
            )
        )
    ).all()
    # Quem mexeu depois da carga, mesmo voltando à 0 (0 → 1 → 0): a escolha é da pessoa.
    mexeu = await pn.mexidos_no_historico(session, copia, (COLUNA,), ACAO)
    voltaram, mexidos, apagadas = 0, [], 0
    for base, existia, agora in linhas:
        if agora == ORIGEM and COLUNA not in mexeu.get(base, set()):
            await pn.no_historico(
                session,
                base,
                ACAO_DESFAZER,
                f"UPDATE {regras} SET {COLUNA} = NULL WHERE sku_base = :b",
                {"b": base},
            )
            voltaram += 1
            if not existia and await pn.apagar_se_vazia(session, base):
                apagadas += 1
        elif agora is not None:
            mexidos.append(base)
        await session.execute(
            text(f"UPDATE {pn.tabela(copia)} SET desfeito_em = now() WHERE sku_base = :b"),
            {"b": base},
        )
    await session.execute(
        text(f"DELETE FROM {pn.tabela('produto_regras_cargas')} WHERE nome = :n"), {"n": CARGA}
    )
    await session.commit()
    print(
        f"Desfeito pela cópia {copia}: {voltaram} números voltaram a ficar sem origem ({apagadas}"
        " linhas que a carga criou saíram). O produto sem origem volta a ser lido sem."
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
            await rodar(session, gravar=a.gravar, erp=erp)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="M-532: carga inicial da Origem fiscal (todos com 0).")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--gravar", action="store_true", help="grava (sem isto, só mostra)")
    g.add_argument("--desfazer", action="store_true", help="volta o que a carga mudou")
    p.add_argument("--copia", help="a tabela de cópia a desfazer (padrão: a da carga gravada)")
    p.add_argument(
        "--erp", help='a lista do Produtos 2 (app.erp_local.produtos_numeros_m518; "-" = a entrada)'
    )
    asyncio.run(_rodar(p.parse_args(argv)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
