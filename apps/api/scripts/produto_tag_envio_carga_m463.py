"""M-463 — carga única da Tag de envio dos produtos sem tag no código (pedido do dono, 04/12/2026).

Preenche só o que está vazio: a Tag de envio dos códigos de TAGS, o centro de custo Celular do z2826
e a Condição Salvado do z2827.us. Pula (e mostra) o código que não está no Estoque, que termina em
tag ou que é kit. Rodar de novo não muda nada.

SIMULA por padrão, sem poder gravar; com `--gravar` no fim, grava tudo ou nada. Rodar depois da
migration 0567 e do código novo:

    docker compose ... run --rm --no-deps api python -m scripts.produto_tag_envio_carga_m463

CÓPIA DE SEGURANÇA: `produto_regras_backup_m463_<AAAAMMDD>` guarda, por código, a linha de antes
(`antes`) e o que a carga gravou. Para DESFAZER (o que alguém trocou depois fica):

    BEGIN;
    UPDATE davinci.produto_regras r SET tag_envio_id = NULL
      FROM davinci.produto_regras_backup_m463_<AAAAMMDD> b
     WHERE b.sku_base = r.sku_base AND b.tag_envio_id = r.tag_envio_id;
    UPDATE davinci.produto_regras r SET centro_custo_id = NULL
      FROM davinci.produto_regras_backup_m463_<AAAAMMDD> b
     WHERE b.sku_base = r.sku_base AND b.centro_custo_id = r.centro_custo_id;
    DELETE FROM davinci.produto_regra_condicoes c
     USING davinci.produto_regras_backup_m463_<AAAAMMDD> b
     WHERE b.sku_base = c.sku_base AND b.condicao_id = c.condicao_id;
    COMMIT;
"""

# ruff: noqa: S608, T201 — o schema e a tabela da cópia são nomes fixos, não dado da pessoa

from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import date

from sqlalchemy import func, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as _db
from app.config import get_settings
from app.models import CentroCusto, Product, ProdutoRegra
from app.services import produto_condicao as pcond
from app.services import produto_tag_envio as ptag

TAGS: dict[str, list[str]] = {
    ".dv": "z2826 z2824 z2823 z2821 z2816 z0218 z0217 z2815 z2825 z2827.us".split(),
    ".cd": [
        *("z2817.mala", "z0375.mala"),
        *(f"zABS-{n:02}" for n in range(1, 8)),
        *(f"zPP-{n:02}" for n in range(1, 6)),
    ],
}
CENTRO_CELULAR = "z2826"
CONDICAO_SALVADO = "z2827.us"


async def _nome(session: AsyncSession, base: str) -> str | None:
    """O nome do produto, se o código está no Estoque (o excluído não conta)."""
    return await session.scalar(
        select(Product.name)
        .where(
            func.lower(func.btrim(Product.sku)) == base,
            or_(Product.situacao.is_(None), Product.situacao != "E"),
        )
        .limit(1)
    )


async def _gravar(
    session: AsyncSession, copia: str, codigo: str, tag: str | None, centro, condicao
) -> None:
    """Grava o que veio preenchido e guarda a cópia. O que alguém preencheu no meio fica."""
    base, regras = codigo.lower(), f"{get_settings().database_schema}.produto_regras"
    antes = await session.scalar(
        text(f"SELECT to_jsonb(r)::text FROM {regras} r WHERE sku_base = :b FOR UPDATE"),
        {"b": base},
    )
    if tag and not await ptag.gravar(session, codigo, tag, ator=None, so_vazio=True):
        tag = None
    if centro:
        vazio = (ProdutoRegra.sku_base == base) & ProdutoRegra.centro_custo_id.is_(None)
        r = await session.execute(update(ProdutoRegra).where(vazio).values(centro_custo_id=centro))
        centro = centro if r.rowcount else None
    if condicao and not (await pcond.marcar_condicao(session, codigo, "salvado", None)).gravou:
        condicao = None
    await session.execute(
        text(
            f"INSERT INTO {copia} SELECT sku_base, CAST(:antes AS jsonb), "
            "CASE WHEN :tag THEN tag_envio_id END, CAST(:centro AS uuid), CAST(:condicao AS uuid) "
            f"FROM {regras} WHERE sku_base = :b"
        ),
        {"b": base, "antes": antes, "tag": bool(tag), "centro": centro, "condicao": condicao},
    )


async def rodar(session: AsyncSession, *, gravar: bool = False, dia: date | None = None) -> int:
    """Mostra e, só com `gravar`, grava. Devolve quantos códigos mudam."""
    if not gravar:
        await session.execute(text("SET TRANSACTION READ ONLY"))
    print("GRAVANDO" if gravar else "SIMULAÇÃO (nada é gravado)")
    cadastros = await pcond.carregar_cadastros(session)
    salvado = cadastros.condicao_ids.get("salvado")
    centros = dict((await session.execute(select(CentroCusto.id, CentroCusto.nome))).tuples().all())
    celular = next((i for i, n in centros.items() if n == "Celular"), None)
    if not salvado or not celular or not set(TAGS) <= set(cadastros.tags):
        raise SystemExit(
            f"Nada foi feito: falta em Cadastros uma tag ({', '.join(TAGS)}), o centro de custo "
            "Celular ou a Condição Salvado."
        )
    copia = (
        f"{get_settings().database_schema}.produto_regras_backup_m463_{dia or date.today():%Y%m%d}"
    )
    if gravar:
        await session.execute(
            text(
                f"CREATE TABLE IF NOT EXISTS {copia} (sku_base text NOT NULL, antes jsonb, "
                "tag_envio_id uuid, centro_custo_id uuid, condicao_id uuid)"
            )
        )
    gravadas = await ptag.tags_gravadas(session)
    leitor = await pcond.carregar_leitor(session)
    mudam = 0
    for tag, codigo in ((t, c) for t, codigos in TAGS.items() for c in codigos):
        base = codigo.lower()
        nome = await _nome(session, base)
        if nome is None:
            print(f"  PULADO {codigo}: não está no Estoque")
            continue
        try:
            await ptag.conferir_codigo(session, codigo)
        except ptag.TagEnvioRecusadaError as e:
            print(f"  PULADO {codigo}: {e}")
            continue
        centro = await session.scalar(
            select(ProdutoRegra.centro_custo_id).where(ProdutoRegra.sku_base == base)
        )
        condicao = ", ".join(leitor.nomes(codigo))
        nova_tag = None if base in gravadas else tag
        novo_centro = celular if codigo == CENTRO_CELULAR and not centro else None
        nova_condicao = salvado if codigo == CONDICAO_SALVADO and not condicao else None
        print(
            f"  {codigo} | {nome} | centro gravado {centros.get(centro, '—')}"
            f"{' → Celular' if novo_centro else ''} | Condição {condicao or '—'}"
            f"{' → Salvado' if nova_condicao else ''} | "
            + (f"— → {tag}" if nova_tag else f"já tinha {gravadas[base]}")
        )
        if nova_tag or novo_centro or nova_condicao:
            mudam += 1
            if gravar:
                await _gravar(session, copia, codigo, nova_tag, novo_centro, nova_condicao)
    if gravar and mudam:
        await session.commit()
        print(f"Gravados: {mudam}. Cópia em {copia}")
    else:
        await session.rollback()
        print(f"Mudam: {mudam}." + (" Para gravar: --gravar" if mudam else ""))
    return mudam


async def _rodar(gravar: bool) -> None:
    async with _db.SessionLocal() as session:
        await rodar(session, gravar=gravar)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="M-463: a Tag de envio dos códigos sem tag.")
    p.add_argument("--gravar", action="store_true", help="grava (sem isto, só mostra)")
    asyncio.run(_rodar(p.parse_args(argv).gravar))
    return 0


if __name__ == "__main__":
    sys.exit(main())
