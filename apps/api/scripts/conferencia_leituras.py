"""Conferência, leituras do robô do Mac (M-435 a M-437, 04/12/2026): perfis e carga do passado.

    python -m scripts.conferencia_leituras contas              # mostra e desfaz
    python -m scripts.conferencia_leituras contas --gravar
    python -m scripts.conferencia_leituras carga amazon 2026-08-01 2026-11-30 [--refazer]

`contas`: o perfil do AdsPower de cada conta (os dos pedidos) e o cadastro das contas do TikTok.
Conta que não está na aba Contas da Tabela de Preços, ou sem cadastro na Conferência, só é avisada.
No TikTok mostra também o número da loja da integração: o robô só grava se a página for dessa loja.

`carga`: põe na fila uma leitura por conta e mês. Elas saem de noite, depois das diárias, mesmo com
a chave CONFERENCIA_LEITURAS vazia. Rodar de novo não repete o que já foi lido; `--refazer` repete.
Mês que não couber nos 15 min da leitura ("a leitura passou de 15 min"): pedir por quinzena, porque
a leitura nova recomeça do dia mais novo.
"""

# ruff: noqa: T201

from __future__ import annotations

import argparse
import asyncio
from datetime import UTC, date, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.db import session_scope
from app.deps.team_scope import _chave_da_conta
from app.routers.marketing_conferencia import _conta_nova, _ligacoes_de_contas
from app.services.conferencia_shopee import leituras
from app.services.conferencia_shopee.contas_tabela import contas_com_tabela

PERFIS = {
    "amazon": {
        "Atlas": "k1hnpma9",
        "KFA": "k1doch5a",
        "Kia": "k1dkfmrf",
        "Nexus": "k1dpc4gd",
        "Poofy": "k1dohvrf",
        "Vortan": "k1entp7v",
        "VR": "k1hnne7f",
    },
    "ml": {
        "Atlas": "k1hnne9i",
        "Fiore": "k1hnnea6",
        "Forpaper": "k15eloyd",
        "KFA": "k15envsx",
        "Marquezini": "k15eir6m",
        "Poofy": "k15ehxei",
    },
    "tiktok": {
        "Atv": "k1docw54",
        "Barbosa": "k1doawhd",
        "Eron": "k1dob6ck",
        "Injox": "k1dodnlm",
        "Inova": "k1dkfe65",
        "Jlas": "k1dkfg0l",
        "Mini": "k1do62dn",
        "Poofy": "k1dohvrh",
        "VR": "k1hnnefy",
    },
}


async def contas(session: AsyncSession) -> list[str]:
    """Grava os perfis (sem commit) e devolve uma linha por conta do que fez."""
    feito = []
    for plataforma, perfis in PERFIS.items():
        tabelas = {}
        for t in await contas_com_tabela(session, plataforma):
            tabelas[_chave_da_conta(plataforma, t.nome)] = t
            if t.conta is not None:
                tabelas.setdefault(_chave_da_conta(plataforma, t.conta.nome), t)
        for nome, perfil in perfis.items():
            tabela = tabelas.get(_chave_da_conta(plataforma, nome))
            conta = tabela.conta if tabela is not None else None
            if tabela is None:
                resultado = "FORA da aba Contas"
            elif conta is None and plataforma != "tiktok":
                resultado = "SEM cadastro na Conferência (marcar a caixinha)"
            elif conta is None:
                conta = _conta_nova(tabela)
                conta.ativo, conta.adspower_user_id = True, perfil
                for campo, valor in (await _ligacoes_de_contas(session, tabela)).items():
                    setattr(conta, campo, valor)
                session.add(conta)
                resultado = f"cadastrada, perfil {perfil}"
            elif conta.adspower_user_id == perfil:
                resultado = "já estava certa"
            else:
                resultado = f"perfil {conta.adspower_user_id or 'vazio'} → {perfil}"
                conta.adspower_user_id = perfil
            if plataforma == "tiktok" and tabela is not None:
                loja = await leituras.loja_da_conta(session, tabela)
                resultado += f", loja {loja or 'SEM RESPOSTA do TikTok'}"
            feito.append(f"{plataforma} · {nome}: {resultado}")
    await session.flush()
    return feito


def _argumentos(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="conferencia_leituras")
    modos = p.add_subparsers(dest="modo", required=True)
    modos.add_parser("contas").add_argument("--gravar", action="store_true")
    carga = modos.add_parser("carga")
    carga.add_argument("plataforma", choices=sorted(leituras.DIAS))
    carga.add_argument("de", type=date.fromisoformat)
    carga.add_argument("ate", type=date.fromisoformat)
    carga.add_argument("--refazer", action="store_true")
    return p.parse_args(argv)


async def rodar(argv: list[str] | None = None) -> None:
    args = _argumentos(argv)
    async with session_scope() as session:
        if args.modo == "carga":
            abertas = await leituras.abrir_carga(
                session, args.plataforma, args.de, args.ate, datetime.now(UTC), args.refazer
            )
            print(f"{abertas} leitura(s) na fila.")
            return
        print("\n".join(await contas(session)))
        if not args.gravar:
            await session.rollback()
        print("Gravado." if args.gravar else "Nada foi gravado. Para gravar: --gravar")


if __name__ == "__main__":
    asyncio.run(rodar())
