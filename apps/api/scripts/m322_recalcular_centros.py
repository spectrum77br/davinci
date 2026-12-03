"""M-322 item 8 — recalcula UMA vez o Custo total das contas dos 3 centros (Celular, Eletro, Mala)
com a marcação "Obedece a margem mínima" das categorias de venda. CONFERE por padrão (03/12/2026).

O PEDIDO: "Depois de publicar: recalcular_contas_da_raiz uma vez nos 3 centros; relatar quantas e
quais mudaram (em 03/12, 0 das 93 da aba Contas: salvado e avulso sem marg; se preenchidos antes,
mudam)". A migration 0552 cria a coluna e desmarca avulso e salvado, mas não recalcula nada: sem
este passo, o Custo total gravado de cada conta só acompanha a marcação na próxima vez que alguém
mexer na conta (Margem mínima, marg, comissão…) ou numa categoria do centro.

ORDEM: migration 0552 aplicada → código da M-322 publicado (este script usa o cálculo novo,
services/pricing/custo_total) → "conferir" (o padrão: calcula, mostra e desfaz) → "gravar" →
"conferir" de novo: "Mudaram o Custo total: 0".

O QUE FAZ, em cada centro (a raiz Celular, Eletro ou Mala de Cadastros › Segmentos, pelo nome,
sem diferenciar maiúscula nem espaço nas pontas): lê as contas de kit da aba Contas (o par do ML
conta uma vez), roda `recalcular_contas_da_raiz` — o MESMO recálculo de quando uma categoria é
criada, excluída, ativada, desativada ou marcada — e compara o Custo total de antes e de depois.
Só a conta com Margem mínima preenchida é recalculada (a outra fica como está). Nada mais muda:
Desconto, Afiliado, Ads, preço, Margem e Faturamento não são tocados.

MOSTRA: por centro, as categorias ativas que NÃO obedecem (esperado em 03/12: avulso e salvado em
cada um), quantas linhas e contas tem a aba Contas e quantas têm a Margem mínima; e a lista das
contas cujo Custo total muda, "antes → depois" ("vazio" = sem teto).

CONFERIR (o padrão): a conexão é aberta com `default_transaction_read_only=on` — o banco recusa
qualquer escrita, mesmo por engano — e o cálculo roda sem mandar nada ao banco (sem autoflush); no
fim, desfaz (rollback). Nada é gravado.

GRAVAR (`--gravar` ou `gravar`): trava a raiz de cada centro até o fim (quem mexer numa categoria
do centro ao mesmo tempo espera), recalcula os 3 centros e faz UM commit no fim (erro no meio:
nada gravado). O Histórico (Sistema › Histórico) não mostra: não é pedido de pessoa. Rodar de novo
não muda nada (idempotente).

Uso (dentro do container da API, DEPOIS de publicar o código da M-322):
    docker compose ... exec -T api python -m scripts.m322_recalcular_centros
    docker compose ... exec -T api python -m scripts.m322_recalcular_centros --gravar

  conferir | --conferir   calcula, mostra e desfaz (o padrão)
  gravar   | --gravar     grava
"""

# ruff: noqa: T201

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.db as _db
from app.config import get_settings
from app.models import PricingAccount, Segment
from app.services.categorias_venda import travar_centro
from app.services.pricing import custo_total

# Os 3 centros, na ordem de sempre (Celular, Eletro, Mala).
CENTROS = ("Celular", "Eletro", "Mala")


@dataclass
class Mudanca:
    centro: str
    conta: str
    antes: str
    depois: str


@dataclass
class Centro:
    nome: str
    achado: bool = True
    ativas: int = 0
    nao_obedecem: list[str] = field(default_factory=list)
    linhas: int = 0
    contas: int = 0
    com_margem_minima: int = 0
    mudaram: list[Mudanca] = field(default_factory=list)


def _valor(v: Decimal | None) -> str:
    return "vazio" if v is None else custo_total.pct_br(v)


def _valores(valores: Sequence[Decimal | None]) -> str:
    """O Custo total de uma conta; no par do ML, se as duas linhas diferem, "a / b"."""
    return " / ".join(dict.fromkeys(_valor(v) for v in valores))


def _rotulo(linhas: Sequence[PricingAccount]) -> str:
    primeira = linhas[0]
    plataforma = getattr(primeira.platform, "value", primeira.platform)
    if len(linhas) > 1:
        return f"{primeira.name} ({plataforma}, Clássico + Premium)"
    return f"{primeira.name} ({plataforma})"


async def raizes(session: AsyncSession) -> dict[str, Segment]:
    """{"Celular": raiz, …}: a raiz de cada centro pelo nome (sem maiúscula nem espaço nas pontas,
    como a carga da 0552)."""
    linhas = (
        await session.execute(
            select(Segment).where(
                Segment.parent_id.is_(None),
                func.lower(func.btrim(Segment.name)).in_([c.lower() for c in CENTROS]),
            )
        )
    ).scalars()
    por_nome = {s.name.strip().lower(): s for s in linhas}
    return {c: por_nome[c.lower()] for c in CENTROS if c.lower() in por_nome}


async def _nomes_que_nao_obedecem(session: AsyncSession, raiz_id) -> tuple[int, list[str]]:
    filhas = (
        await session.execute(
            select(Segment.name, Segment.obedece_margem_minima)
            .where(Segment.parent_id == raiz_id, Segment.active.is_(True))
            .order_by(Segment.sort_order, Segment.name)
        )
    ).all()
    return len(filhas), [nome for nome, obedece in filhas if not obedece]


async def calcular(session: AsyncSession, *, gravar: bool) -> list[Centro]:
    """Recalcula (sem commit) os 3 centros e devolve o que mudou em cada um. Com `gravar`, trava a
    raiz de cada centro antes de ler."""
    achadas = await raizes(session)
    saida: list[Centro] = []
    for nome in CENTROS:
        raiz = achadas.get(nome)
        if raiz is None:
            saida.append(Centro(nome=nome, achado=False))
            continue
        if gravar:
            await travar_centro(session, raiz.id)
        centro = Centro(nome=nome)
        centro.ativas, centro.nao_obedecem = await _nomes_que_nao_obedecem(session, raiz.id)
        grupos = await custo_total.contas_da_raiz(session, raiz.id)
        antes = [[linha.custo_total_pct for linha in linhas] for linhas in grupos]
        await custo_total.recalcular_contas_da_raiz(session, raiz.id)
        centro.contas = len(grupos)
        centro.linhas = sum(len(linhas) for linhas in grupos)
        for linhas, valores_antes in zip(grupos, antes, strict=True):
            if any(linha.margem_minima_pct is not None for linha in linhas):
                centro.com_margem_minima += 1
            valores_depois = [linha.custo_total_pct for linha in linhas]
            if valores_depois != valores_antes:
                centro.mudaram.append(
                    Mudanca(
                        centro=nome,
                        conta=_rotulo(linhas),
                        antes=_valores(valores_antes),
                        depois=_valores(valores_depois),
                    )
                )
        saida.append(centro)
    return saida


def imprimir(centros: Sequence[Centro], *, gravar: bool, saida: Callable[[str], None]) -> None:
    modo = "GRAVAR" if gravar else "CONFERIR (calcula e desfaz: nada é gravado)"
    saida(f"M-322 item 8 — Custo total recalculado nos 3 centros — {modo}")
    for c in centros:
        if not c.achado:
            saida(f"\n{c.nome}: raiz não encontrada em Cadastros › Segmentos (pulado)")
            continue
        nao = ", ".join(c.nao_obedecem) if c.nao_obedecem else "nenhuma"
        saida(f"\n{c.nome}: {c.ativas} categorias ativas; não obedecem à margem mínima: {nao}")
        saida(
            f"  {c.linhas} linhas na aba Contas ({c.contas} contas; o par do ML conta 1), "
            f"{c.com_margem_minima} com Margem mínima; mudaram: {len(c.mudaram)}"
        )
    mudaram = [m for c in centros for m in c.mudaram]
    linhas = sum(c.linhas for c in centros)
    contas = sum(c.contas for c in centros)
    saida(
        f"\nMudaram o Custo total: {len(mudaram)} de {contas} contas ({linhas} linhas na aba "
        "Contas)"
    )
    for m in mudaram:
        saida(f"  {m.centro} · {m.conta}: {m.antes} → {m.depois}")


def _engine_so_leitura():
    """A conexão do CONFERIR: o banco recusa qualquer escrita (default_transaction_read_only)."""
    s = get_settings()
    return create_async_engine(
        s.database_url,
        pool_size=1,
        max_overflow=0,
        connect_args={
            "server_settings": {
                "application_name": f"{s.app_name}-m322-conferir",
                "default_transaction_read_only": "on",
            }
        },
    )


async def rodar(
    session: AsyncSession, *, gravar: bool, saida: Callable[[str], None] = print
) -> list[Centro]:
    """Calcula, mostra e — só com `gravar` — faz o commit (um só, no fim; erro: nada gravado). No
    conferir, nada é mandado ao banco (sem autoflush) e tudo é desfeito no fim."""
    try:
        if gravar:
            centros = await calcular(session, gravar=True)
        else:
            with session.no_autoflush:
                centros = await calcular(session, gravar=False)
        imprimir(centros, gravar=gravar, saida=saida)
        if not gravar:
            await session.rollback()
            saida("\nCONFERIR — calculado e desfeito, nada foi gravado. Para gravar: --gravar")
            return centros
        await session.commit()
    except BaseException:
        await session.rollback()
        saida("\nERRO — nada foi gravado.")
        raise
    saida("\nGravado.")
    return centros


def _argumentos(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="m322_recalcular_centros",
        description="M-322 item 8: recalcula o Custo total das contas de Celular, Eletro e Mala "
        "(confere por padrão).",
    )
    p.add_argument(
        "modo",
        nargs="?",
        choices=("conferir", "gravar"),
        default=None,
        help="conferir (o padrão) ou gravar",
    )
    bandeira = p.add_mutually_exclusive_group()
    bandeira.add_argument("--conferir", action="store_true", help="calcula e desfaz (o padrão)")
    bandeira.add_argument("--gravar", action="store_true", help="grava")
    args = p.parse_args(argv)
    if (args.modo == "conferir" and args.gravar) or (args.modo == "gravar" and args.conferir):
        p.error("escolha um modo só: conferir ou gravar")
    args.gravar = args.gravar or args.modo == "gravar"
    return args


async def _rodar(args: argparse.Namespace) -> int:
    if args.gravar:
        async with _db.SessionLocal() as session:
            await rodar(session, gravar=True)
        return 0
    engine = _engine_so_leitura()
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as session:
            await rodar(session, gravar=False)
    finally:
        await engine.dispose()
    return 0


def main(argv: list[str] | None = None) -> int:
    return asyncio.run(_rodar(_argumentos(argv)))


if __name__ == "__main__":
    sys.exit(main())
