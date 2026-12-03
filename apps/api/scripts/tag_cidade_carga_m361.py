"""M-361 item 7 — carga única: a Cidade de duas Tags de envio, aprovada pelo dono em 03/12/2026 (.cd
Saltinho; .sp São Bernardo do Campo). As outras tags ficam vazias.

CONFERE por padrão, com a conexão só de leitura; `--gravar` grava. Tag que já tem Cidade fica como
está, e rodar de novo não muda nada. Rodar depois da migration 0556:

    docker compose ... run --rm --no-deps api python -m scripts.tag_cidade_carga_m361 [--gravar]
"""

# ruff: noqa: T201

from __future__ import annotations

import argparse
import asyncio
import sys

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as _db
from app.models import ProdutoCadastro, ProdutoCadastroTipo, ProdutoTagCidade
from app.models.produto_cadastro import CHAVE_TAG_ENVIO
from app.services import tag_cidade

CIDADES = {".cd": "Saltinho", ".sp": "São Bernardo do Campo"}


async def rodar(session: AsyncSession, *, gravar: bool = False) -> bool:
    """Mostra e, só com `gravar`, grava. False = sem a tabela (nada feito)."""
    if not gravar:
        await session.execute(text("SET TRANSACTION READ ONLY"))
    if not await tag_cidade.tabela_existe(session):
        print("A tabela produto_tag_cidades não existe (falta a migration 0556). Nada foi feito.")
        return False
    print("GRAVANDO" if gravar else "CONFERIR (nada é gravado)")
    ja_tem = await tag_cidade.cidades(session)
    gravadas = 0
    for nome, cidade in CIDADES.items():
        tag_id = await session.scalar(
            select(ProdutoCadastro.id)
            .join(ProdutoCadastroTipo, ProdutoCadastroTipo.id == ProdutoCadastro.tipo_id)
            .where(
                ProdutoCadastroTipo.chave == CHAVE_TAG_ENVIO,
                func.lower(ProdutoCadastro.nome) == nome,
            )
        )
        if tag_id is None:
            print(f"  {nome}: não está em Cadastros › Tag de envio, fica de fora")
        elif tag_id in ja_tem:
            print(f"  {nome}: já tem {ja_tem[tag_id]}, fica como está")
        else:
            print(f"  {nome} → {cidade}")
            if gravar:
                # Preenchida na tela entre a leitura e agora: fica a da tela.
                r = await session.execute(
                    insert(ProdutoTagCidade)
                    .values(produto_cadastro_id=tag_id, cidade=cidade)
                    .on_conflict_do_nothing()
                )
                gravadas += r.rowcount
    await session.commit()
    print(f"Gravadas: {gravadas}" if gravar else "Para gravar: --gravar")
    return True


async def _rodar(gravar: bool) -> int:
    async with _db.SessionLocal() as session:
        return 0 if await rodar(session, gravar=gravar) else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="A Cidade das tags .cd e .sp (confere por padrão).")
    p.add_argument("--gravar", action="store_true", help="grava (sem isto, só mostra)")
    return asyncio.run(_rodar(p.parse_args(argv).gravar))


if __name__ == "__main__":
    sys.exit(main())
