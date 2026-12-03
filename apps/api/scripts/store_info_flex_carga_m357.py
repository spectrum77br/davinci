"""M-357 item 10 — carga ÚNICA: a tag de envio do Flex das 14 contas do EXEMPLO (coluna Flex de
Cadastros › Contas). CONFERE por padrão (03/12/2026).

EXEMPLO (03/12/2026, a foto 8 da Prévia 84, aprovada pelo dono):
  .sp: ML atlas e fiore; Shopee atlas, atv, barbosa, fiore, mega, mini, victor mei e vita.
  .cd: ML forpaper, kfa, marquezini e poofy.
As outras contas ficam "—".

ACHA a conta pela plataforma e pelo nome, entre as ATIVAS (sem maiúsculas nem espaço sobrando; o
nome inteiro: "poofy" não é "poofy bp"). NÃO GRAVA e LISTA: a conta que não achar, a que achar
repetida e a tag fora do cadastro. A conta que já tem linha na tabela fica como está: escolhida na
tela, ou desmarcada ("—").

ORDEM: migration 0557 aplicada → código da M-357 no ar → "conferir" (o padrão: só mostra) →
"gravar" → "conferir" de novo: "A gravar: 0".

CONFERIR (o padrão): a conexão é aberta com `default_transaction_read_only=on` — o banco recusa
qualquer escrita, mesmo por engano.
GRAVAR (`--gravar` ou `gravar`): numa transação só (erro no meio: nada gravado). Rodar de novo não
muda nada (idempotente). O Histórico não mostra: não é pedido de pessoa. Nenhum robô lê a coluna.
DESFAZER: na própria tela (desmarcar), ou a linha da conta em `store_info_flex`.

Uso (dentro do container da API):
    docker compose ... exec -T api python -m scripts.store_info_flex_carga_m357
    docker compose ... exec -T api python -m scripts.store_info_flex_carga_m357 --gravar

  conferir | --conferir   só mostra (o padrão)
  gravar   | --gravar     grava
"""

# ruff: noqa: T201

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.db as _db
from app.config import get_settings
from app.models import ProdutoCadastro, ProdutoCadastroTipo, StoreInfo, StoreInfoFlex
from app.models.produto_cadastro import CHAVE_TAG_ENVIO
from app.services.store_info_flex import ROTULOS, plataforma_flex, tabela_no_ar

# (plataforma, tag) → as contas, como na foto.
EXEMPLO: dict[tuple[str, str], tuple[str, ...]] = {
    ("ml", ".sp"): ("atlas", "fiore"),
    ("ml", ".cd"): ("forpaper", "kfa", "marquezini", "poofy"),
    ("shopee", ".sp"): (
        "atlas",
        "atv",
        "barbosa",
        "fiore",
        "mega",
        "mini",
        "victor mei",
        "vita",
    ),
}


@dataclass
class Plano:
    gravar: list[tuple[str, str, UUID, UUID]] = field(default_factory=list)  # nome, tag, ids
    ja_tem: list[str] = field(default_factory=list)
    nao_grava: list[str] = field(default_factory=list)


def _chave(nome: str | None) -> str:
    return " ".join((nome or "").split()).casefold()


async def planejar(session: AsyncSession) -> Plano:
    """Só LEITURA: o que a carga faria com cada conta do EXEMPLO."""
    contas: dict[tuple[str | None, str], list[UUID]] = {}
    for conta_id, plataforma, nome in await session.execute(
        select(StoreInfo.id, StoreInfo.platform, StoreInfo.account_name).where(
            StoreInfo.archived_at.is_(None)
        )
    ):
        contas.setdefault((plataforma_flex(plataforma), _chave(nome)), []).append(conta_id)
    tags = {
        nome.lower(): tag_id
        for tag_id, nome in await session.execute(
            select(ProdutoCadastro.id, ProdutoCadastro.nome)
            .join(ProdutoCadastroTipo, ProdutoCadastroTipo.id == ProdutoCadastro.tipo_id)
            .where(ProdutoCadastroTipo.chave == CHAVE_TAG_ENVIO)
        )
    }
    nome_da_tag = {tag_id: nome for nome, tag_id in tags.items()}
    com_linha = dict(
        (await session.execute(select(StoreInfoFlex.store_info_id, StoreInfoFlex.flex_tag_id)))
        .tuples()
        .all()
    )
    plano = Plano()
    for (plataforma, tag), nomes in EXEMPLO.items():
        for nome in nomes:
            rotulo = f"{ROTULOS[plataforma]} {nome}"
            achadas = contas.get((plataforma, _chave(nome)), [])
            if len(achadas) != 1:
                motivo = f"{len(achadas)} contas com esse nome" if achadas else "conta não achada"
                plano.nao_grava.append(f"{rotulo} → {tag}: {motivo}")
            elif achadas[0] in com_linha:
                atual = nome_da_tag.get(com_linha[achadas[0]], "—")
                plano.ja_tem.append(f"{rotulo}: {atual} (o EXEMPLO diz {tag})")
            elif tag not in tags:
                plano.nao_grava.append(f"{rotulo} → {tag}: tag fora de Cadastros › Tag de envio")
            else:
                plano.gravar.append((rotulo, tag, achadas[0], tags[tag]))
    return plano


async def rodar(
    session: AsyncSession, *, gravar: bool, saida: Callable[[str], None] = print
) -> Plano | None:
    """Planeja, mostra e, só com `gravar`, grava (um commit no fim). None = sem a tabela."""
    if not await tabela_no_ar(session):
        saida("A tabela store_info_flex não existe neste banco (migration 0557). Nada foi feito.")
        return None
    plano = await planejar(session)
    saida(f"M-357 — Flex das contas: {'GRAVANDO' if gravar else 'CONFERIR, nada é gravado'}")
    saida(f"\nA gravar: {len(plano.gravar)}")
    for rotulo, tag, _conta, _tag in plano.gravar:
        saida(f"  {rotulo} → {tag}")
    saida(f"\nJá tem, fica como está: {len(plano.ja_tem)}")
    for linha in plano.ja_tem:
        saida(f"  {linha}")
    saida(f"\nNÃO gravo: {len(plano.nao_grava)}")
    for linha in plano.nao_grava:
        saida(f"  {linha}")
    if not gravar:
        await session.rollback()
        saida("\nPara gravar: --gravar")
        return plano
    gravadas = 0
    for _rotulo, _nome_tag, conta_id, tag_id in plano.gravar:
        # Escolhida na tela entre a leitura e agora: fica a da tela.
        r = await session.execute(
            pg_insert(StoreInfoFlex)
            .values(store_info_id=conta_id, flex_tag_id=tag_id)
            .on_conflict_do_nothing()
        )
        gravadas += r.rowcount
    await session.commit()
    saida(f"\nGravado: {gravadas} contas.")
    return plano


def _argumentos(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="store_info_flex_carga_m357",
        description="M-357: a tag do Flex das contas do EXEMPLO (confere por padrão).",
    )
    p.add_argument("modo", nargs="?", choices=("conferir", "gravar"), default=None)
    bandeira = p.add_mutually_exclusive_group()
    bandeira.add_argument("--conferir", action="store_true", help="só mostra (o padrão)")
    bandeira.add_argument("--gravar", action="store_true", help="grava")
    args = p.parse_args(argv)
    if (args.modo == "conferir" and args.gravar) or (args.modo == "gravar" and args.conferir):
        p.error("escolha um modo só: conferir ou gravar")
    args.gravar = args.gravar or args.modo == "gravar"
    return args


async def _rodar(args: argparse.Namespace) -> int:
    if args.gravar:
        async with _db.SessionLocal() as session:
            return 0 if await rodar(session, gravar=True) else 1
    s = get_settings()
    engine = create_async_engine(
        s.database_url,
        pool_size=1,
        max_overflow=0,
        connect_args={
            "server_settings": {
                "application_name": f"{s.app_name}-m357-conferir",
                "default_transaction_read_only": "on",
            }
        },
    )
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as session:
            return 0 if await rodar(session, gravar=False) else 1
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> int:
    return asyncio.run(_rodar(_argumentos(argv)))


if __name__ == "__main__":
    sys.exit(main())
