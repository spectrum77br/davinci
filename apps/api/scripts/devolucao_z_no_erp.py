"""M-464 — leva ao ERP (Produtos 2) os códigos que a Devolução criou só no Bling desde 03/12/2026.

Entra o que falta no ERP para o saldo do Bling. Código sem tag e sem Tag de envio ganha
a do produto original da devolução (celular .dv; mala e eletro .cd); o que já termina em .mala fica
como está. Rodar de novo não duplica produto nem entrada.

SIMULA por padrão; grava só com `--gravar`:

    docker compose ... run --rm --no-deps api python -m scripts.devolucao_z_no_erp
    docker compose ... run --rm --no-deps api python -m scripts.devolucao_z_no_erp z2828 --gravar
"""

# ruff: noqa: T201

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Sequence

from sqlalchemy import func, select

from app.db import session_scope
from app.models import Devolution, Product
from app.services import devolucao_erp, produto_condicao, produto_tag_envio
from app.services.devolution_stock_return import departamento_e_tag

CODIGOS = "z2828 z2829 z2830 z2831 z2832 z2833.mala z2834.mala z2835.mala z2836.mala".split()
OBS = "Saldo da devolução que só estava no Bling"


async def rodar(codigos: Sequence[str] = CODIGOS, *, gravar: bool = False) -> None:
    print("GRAVANDO" if gravar else "SIMULAÇÃO (nada é gravado)")
    for codigo in (c.lower() for c in codigos):
        async with session_scope() as s:
            p = (
                await s.execute(
                    select(Product.name, (Product.stock + Product.reserved_stock).label("saldo"))
                    .where(func.lower(func.btrim(Product.sku)) == codigo)
                    .limit(1)
                )
            ).one_or_none()
            if p is None:
                print(f"  PULADO {codigo}: não está no Estoque do DaVinci")
                continue
            condicao = ", ".join((await produto_condicao.carregar_leitor(s)).nomes(codigo))
            tag = (await produto_tag_envio.tags_gravadas(s)).get(codigo)
            # M-1040 (17/12/2026): `troca_sku` saiu do banco; o original é o sku da linha.
            original = await s.scalar(
                select(Devolution.sku)
                .where(
                    func.lower(Devolution.estoque_mov_sku) == codigo,
                    Devolution.estoque_mov_action.like("product_created%"),
                )
                .limit(1)
            )
            nova_tag = None
            if not tag and "." not in codigo:
                nova_tag = (await departamento_e_tag(s, original or codigo))[1]
            if nova_tag and gravar:
                await produto_tag_envio.gravar(s, codigo, nova_tag, ator=None, so_vazio=True)
        print(
            f"  {codigo} | {p.name} | Tag de envio {tag or nova_tag or '—'} | "
            f"Condição {condicao or '—'} | saldo {max(p.saldo, 0)}"
        )
        if gravar:
            await devolucao_erp.entrada(codigo, p.saldo, OBS)
            no_erp = await devolucao_erp.existe(codigo)
            print("    " + ("no ERP" if no_erp else "o ERP não confirmou: o worker tenta de novo"))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="M-464: códigos da Devolução que faltam no ERP.")
    p.add_argument("codigos", nargs="*", help="padrão: os 9 criados desde 03/12")
    p.add_argument("--gravar", action="store_true", help="grava (sem isto, só mostra)")
    a = p.parse_args(argv)
    asyncio.run(rodar(a.codigos or CODIGOS, gravar=a.gravar))
    return 0


if __name__ == "__main__":
    sys.exit(main())
