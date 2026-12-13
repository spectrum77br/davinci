"""M-814 item 4: MOSTRA as marcas "desfeito à mão" que prendem anúncios sem vínculo (13/12/2026).

    python -m scripts.m814_desfeitos_mostrar                # as marcas de chave sem vínculo
    python -m scripts.m814_desfeitos_mostrar --desde 2026-12-08 --ate 2026-12-10 --so-sistema
    python -m scripts.m814_desfeitos_mostrar --lista                # e uma linha por marca

SÓ LEITURA (transação READ ONLY): este roteiro NÃO apaga nada e não tem opção para apagar. Limpar
as marcas é escrita na produção e desfaz decisões (da pessoa ou da exclusão de produto, M-616):
espera o OK do Eduardo, com esta lista na mão. Sem a marca, a próxima leitura volta a vincular o
anúncio pelo código e o vínculo novo recebe o Estoque de venda do DaVinci.

Mostra: quantas marcas há em chave que hoje está SEM vínculo, por conta, por dia e por quem
desfez ("o sistema" = sem pessoa, como a exclusão de produto); com `--lista`, cada uma (conta,
anúncio, variação, código lido na loja, situação na loja, quando e quem).
"""

# ruff: noqa: T201, S608

from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import text

from app.config import get_settings
from app.db import session_scope

FUSO = ZoneInfo("America/Sao_Paulo")


def _dia(valor: str) -> date:
    return date.fromisoformat(valor)


def _consulta(sc: str) -> str:
    return (
        "SELECT i.name AS conta, d.platform::text AS plataforma, d.external_id, d.variation_id,"
        " d.desfeito_em, COALESCE(u.name, u.email) AS quem, lv.sku_loja, lv.status"
        f' FROM "{sc}".vinculo_desfeito d'
        f' JOIN "{sc}".integrations i ON i.id = d.integration_id'
        f' LEFT JOIN "{sc}".users u ON u.id = d.desfeito_por'
        f' LEFT JOIN "{sc}".listing_variations lv ON lv.integration_id = d.integration_id'
        " AND lv.external_id = d.external_id"
        " AND COALESCE(lv.variation_id, '') = COALESCE(d.variation_id, '')"
        " WHERE i.archived_at IS NULL"
        " AND (CAST(:desde AS timestamptz) IS NULL OR d.desfeito_em >= :desde)"
        " AND (CAST(:ate AS timestamptz) IS NULL OR d.desfeito_em < :ate)"
        " AND (NOT :so_sistema OR d.desfeito_por IS NULL)"
        f' AND NOT EXISTS (SELECT 1 FROM "{sc}".product_links pl'
        " WHERE pl.integration_id = d.integration_id AND pl.external_id = d.external_id"
        " AND COALESCE(pl.variation_id, '') = COALESCE(d.variation_id, ''))"
        " ORDER BY i.name, d.external_id, d.variation_id"
    )


async def mostrar(
    desde: date | None, ate: date | None, so_sistema: bool, lista: bool
) -> list[dict]:
    sc = get_settings().database_schema
    inicio = datetime.combine(desde, time.min, FUSO) if desde else None
    fim = datetime.combine(ate + timedelta(days=1), time.min, FUSO) if ate else None
    async with session_scope() as s:
        await s.execute(text("SET TRANSACTION READ ONLY"))
        linhas = [
            dict(r)
            for r in (
                await s.execute(
                    text(_consulta(sc)),
                    {"desde": inicio, "ate": fim, "so_sistema": so_sistema},
                )
            )
            .mappings()
            .all()
        ]
        await s.rollback()
    print(f"Marcas 'desfeito à mão' em anúncio SEM vínculo hoje: {len(linhas)}")
    print("(nada foi apagado; este roteiro só mostra)")
    for titulo, chave in (
        ("Por conta", lambda r: f"{r['conta']} · {r['plataforma']}"),
        ("Por dia", lambda r: r["desfeito_em"].astimezone(FUSO).date().isoformat()),
        ("Por quem", lambda r: r["quem"] or "o sistema"),
        ("Situação na loja", lambda r: r["status"] or "(não lido)"),
    ):
        print(f"\n{titulo}:")
        for nome, n in Counter(chave(r) for r in linhas).most_common():
            print(f"  {n:5d}  {nome}")
    if lista:
        print("\nconta\tplataforma\tanúncio\tvariação\tcódigo na loja\tsituação\tdesfeito em\tquem")
        for r in linhas:
            quando = r["desfeito_em"].astimezone(FUSO).strftime("%d/%m/%Y %H:%M")
            print(
                "\t".join(
                    str(x or "")
                    for x in (
                        r["conta"],
                        r["plataforma"],
                        r["external_id"],
                        r["variation_id"],
                        r["sku_loja"],
                        r["status"],
                        quando,
                        r["quem"] or "o sistema",
                    )
                )
            )
    return linhas


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--desde", type=_dia, help="primeiro dia (AAAA-MM-DD, hora de Brasília)")
    ap.add_argument("--ate", type=_dia, help="último dia, inclusive (AAAA-MM-DD)")
    ap.add_argument("--so-sistema", action="store_true", help="só as marcas sem pessoa")
    ap.add_argument("--lista", action="store_true", help="uma linha por marca")
    a = ap.parse_args()
    asyncio.run(mostrar(a.desde, a.ate, a.so_sistema, a.lista))


if __name__ == "__main__":
    main()
