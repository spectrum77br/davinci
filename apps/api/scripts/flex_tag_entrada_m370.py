"""M-370 item 2, comando de entrada: põe em uso a tag e a cidade do local de saída nas contas que o
robô do Flex move hoje. Roda uma vez, antes de FLEX_TAG_POR_CONTA=ativo; a decisão não muda.

CONFERE por padrão (a transação é só de leitura); só `--gravar` grava, tudo ou nada. Uma conta em
"—", em outra tag ou fora de Cadastros › Contas recusa tudo, a não ser citada em `--fora`: ela fica
sem tag em uso e, em "ativo", o robô não mexe nela. Rodar de novo não muda nada.

Uso (dentro do container da API):
    python -m scripts.flex_tag_entrada_m370
    python -m scripts.flex_tag_entrada_m370 --gravar
    python -m scripts.flex_tag_entrada_m370 --fora "Shopee vita" "ML kfa" --gravar
"""

# ruff: noqa: T201

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Callable, Collection

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as _db
from app.models import FlexConta, StoreInfoFlex
from app.services import flex_config, flex_local, flex_motor, flex_tag_conta, flex_tag_em_uso
from app.services.store_info_flex import ROTULOS, tabela_no_ar


async def rodar(
    session: AsyncSession,
    *,
    gravar: bool = False,
    fora: Collection[str] = (),
    saida: Callable[[str], None] = print,
) -> bool:
    """Mostra e, com `gravar`, põe em uso (um commit no fim). False = recusado, nada gravado."""
    local = await flex_local.carregar(forcar=True)
    if not gravar:
        await session.execute(text("SET TRANSACTION READ ONLY"))
    if not await tabela_no_ar(session):
        saida("A tabela store_info_flex não existe neste banco (migration 0557).")
        return False
    tag = f".{local.lote}"
    saida(f"M-370: {'GRAVANDO' if gravar else 'CONFERIR, nada é gravado'}")
    saida(f"Local de saída: {local.cidade} ({tag})")

    integracoes = await flex_motor.integracoes_permitidas(session, flex_config.contas())
    flex = (
        await session.execute(select(FlexConta).where(FlexConta.integration_id.in_(integracoes)))
    ).scalars()
    movidas = {
        c.integration_id: f"{ROTULOS[c.plataforma]} {(integracoes[c.integration_id].name or '')}"
        for c in flex
        if flex_motor.bloqueio_da_conta(c.plataforma, flex_motor.conta_flex_da_linha(c)) is None
    }
    contas = await flex_tag_conta._contas(session)
    ficam_fora = {" ".join(n.split()).casefold() for n in fora}
    recusas: list[str] = []
    entram: list[tuple[str, flex_tag_conta.ContaTag]] = []
    for iid, nome in sorted(movidas.items(), key=lambda par: par[1].casefold()):
        da_conta = [c for c in contas if c.integration_id == iid]
        problema = None
        if not da_conta:
            problema = "sem conta em Cadastros › Contas"
        for c in da_conta:
            if not flex_tag_em_uso.do_local(c, local):
                problema = f"{c.tag or '—'} ({c.cidade or 'sem Cidade'})"
        citada = nome.strip().casefold() in ficam_fora
        ficam_fora.discard(nome.strip().casefold())
        if citada and problema is None:
            recusas.append(f"{nome}: está na tag do local, não pode ficar de fora")
        elif citada:
            saida(f"  {nome}: fica sem tag em uso, {problema}")
        elif problema:
            recusas.append(f"{nome}: {problema}")
        else:
            entram += [(nome, c) for c in da_conta]
    recusas += [f"{nome}: o robô não move essa conta hoje" for nome in sorted(ficam_fora)]

    saida(f"\nEm uso {tag}: {len(entram)} de {len(movidas)} contas que o robô move hoje")
    for nome, _conta in entram:
        saida(f"  {nome}")
    linhas = {f.store_info_id: f for f in (await session.execute(select(StoreInfoFlex))).scalars()}
    outras = [
        c for c in contas if (f := linhas.get(c.store_id)) and f.tag_em_uso not in (None, tag)
    ]
    if outras:
        saida("\nJá em uso em outra tag (a chave não pode voltar com elas):")
        for c in outras:
            saida(f"  {ROTULOS[c.plataforma]} {c.conta}: {linhas[c.store_id].tag_em_uso}")
    if recusas or not entram:
        saida("\nRECUSADO, nada foi gravado:")
        for linha in recusas or ["o robô não move nenhuma conta"]:
            saida(f"  {linha}")
        await session.rollback()
        return False
    if not gravar:
        saida("\nPara gravar: --gravar")
        await session.rollback()
        return True
    novas = 0
    for _nome, c in entram:
        linha = linhas[c.store_id]
        if linha.tag_em_uso is None:
            await flex_tag_em_uso.por_em_uso(session, linha, c, local.cidade, refazer=False)
            novas += 1
    await session.commit()
    saida(f"\nGravado: {novas} contas.")
    return True


async def _rodar(args: argparse.Namespace) -> int:
    async with _db.SessionLocal() as session:
        return 0 if await rodar(session, gravar=args.gravar, fora=args.fora) else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="flex_tag_entrada_m370", description=__doc__.split("\n")[0])
    p.add_argument("--gravar", action="store_true", help="grava (sem ele, só mostra)")
    p.add_argument("--fora", nargs="+", default=[], metavar="CONTA", help='ex.: "Shopee vita"')
    return asyncio.run(_rodar(p.parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main())
