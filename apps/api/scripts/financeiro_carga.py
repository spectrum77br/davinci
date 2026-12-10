"""Carga inicial do Financeiro (M-726 e M-727, Prévia 137). SÓ SIMULA por padrão.

Passo 1 (M-726): cria em Cadastros › Financeiro os Fornecedores pelos nomes curtos da coluna
Serviço da Contas a pagar e os Clientes pelo Pagador da Contas a receber. Só o nome: os outros
campos ficam vazios.
Passo 2 (M-727): copia as contas das duas telas antigas para Financeiro › Contas (Pagar e
Receber), com o mesmo id, Parcela "—", a Observação montada do Serviço e dos Detalhes. As tabelas
antigas ficam como estão.
Regras: app/services/financeiro_carga.py. Rodar de novo não cria nem copia nada repetido. Depois
que a carga já gravou, o cadastro apagado ou renomeado na tela não é recriado e a conta apagada na
tela não volta: aparecem como "pulado"/"pulada" na simulação (--de-novo recria/copia mesmo assim).

Uso (no servidor, depois do deploy e do OK do Eduardo):
  docker exec davinci-api-1 python -m scripts.financeiro_carga                       # simula
  docker exec davinci-api-1 python -m scripts.financeiro_carga --gravar              # grava
  docker exec davinci-api-1 python -m scripts.financeiro_carga --desfazer            # mostra o que
                                                                                     # sairia
  docker exec davinci-api-1 python -m scripts.financeiro_carga --desfazer --gravar   # apaga
  docker exec davinci-api-1 python -m scripts.financeiro_carga --de-novo [--gravar]  # recria/copia
                                                                                     # o pulado

O desfazer só apaga o que a carga criou e ninguém mexeu: as contas copiadas nunca editadas e os
cadastros sem uso, nunca editados, só com o nome. O que grava (ou apaga) entra no Histórico como
"Sistema", numa transação só.
"""

# ruff: noqa: T201

from __future__ import annotations

import argparse
import asyncio
from uuid import uuid4

from app.db import session_scope
from app.historico import sistema as historico_sistema
from app.services import financeiro_carga as carga

# O Histórico mostra "Financeiro › Contas" (a carga mexe nas duas abas e nos cadastros).
ROTA = carga.ROTA_CARGA


def _valor(v) -> str:
    return "—" if v is None else f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _mostrar(plano: carga.PlanoAgentes) -> None:
    print("PASSO 1 — cadastros (Cadastros › Financeiro)")
    for papel in ("fornecedor", "cliente"):
        nomes = [n for n in plano.nomes if n.papel == papel]
        criar = [n for n in nomes if not n.ja_existe and not n.pulado]
        pulados = sum(1 for n in nomes if n.pulado)
        print(
            f"{papel.capitalize()}: {len(criar)} a criar, {len(nomes) - len(criar) - pulados}"
            f" já existem, {pulados} pulado(s)"
        )
        for n in nomes:
            marca = "já existe" if n.ja_existe else ("pulado" if n.pulado else "CRIAR")
            extra = f" (grafias: {', '.join(n.grafias)})" if len(n.grafias) > 1 else ""
            veio = "; ".join(f"“{o}”" for o in n.origens)
            print(f"  {marca:<9} {n.nome:<20} {n.linhas} linha(s){extra} ← {veio}")
    if any(n.pulado for n in plano.nomes):
        print(
            "  pulado = a carga já gravou antes e o nome não está mais no cadastro (apagado ou"
            " renomeado na tela, ou tirado pelo desfazer): não recrio; --de-novo recria todos os"
            " que faltam."
        )
    if plano.vazios:
        print(f"Vazios (não criam nada): {len(plano.vazios)}")
        for v in plano.vazios:
            print(f"  {v}")


def _mostrar_contas(copias: list[carga.Copia]) -> None:
    print("PASSO 2 — contas (Financeiro › Contas), todas com Parcela “—”, Centro e Emissão “—”")
    for tipo in ("pagar", "receber"):
        lista = [c for c in copias if c.tipo == tipo]
        n = sum(1 for c in lista if c.copiar)
        print(f"{tipo.capitalize()}: {n} a copiar, {len(lista) - n} não")
        for c in lista:
            marca = (
                "já copiada"
                if c.ja_existe
                else "PROBLEMA"
                if c.problema
                else "pulada"
                if c.pulada
                else "COPIAR"
            )
            obs = (c.observacao or "—").replace("\n", " ⏎ ")
            print(
                f"  {marca:<10} {c.vencimento.strftime('%d/%m/%Y')} {_valor(c.valor):>12}"
                f"  {c.agente or '—':<14} | {obs}"
            )
            if c.problema:
                print(f"             {c.problema}")
            elif c.pulada:
                print(
                    "             a carga já gravou antes e esta conta não está mais na Contas"
                    " (apagada na tela ou pelo desfazer): não copio de novo; --de-novo copia."
                )
            if c.aviso and c.copiar:
                print(f"             ATENÇÃO: {c.aviso}")


def _mostrar_desfazer(plano: carga.PlanoDesfazer) -> None:
    print(f"Desfazer contas: {len(plano.contas_sair)} sairiam; {len(plano.contas_ficam)} ficam")
    for texto in plano.contas_sair:
        print(f"  SAI       {texto}")
    for texto, motivo in plano.contas_ficam:
        print(f"  fica      {texto} ({motivo})")
    print(f"Desfazer cadastros: {len(plano.sair)} sairiam; {len(plano.ficam)} ficam")
    for papel, nome in plano.sair:
        print(f"  SAI       {papel:<10} {nome}")
    for papel, nome, motivo in plano.ficam:
        print(f"  fica      {papel:<10} {nome} ({motivo})")


async def _rodar(gravar: bool, desfazer: bool, de_novo: bool) -> None:
    async with session_scope() as s:
        if desfazer:
            plano_d = await carga.planejar_desfazer(s)
            _mostrar_desfazer(plano_d)
        else:
            plano, copias = await carga.planejar(s, de_novo)
            _mostrar(plano)
            _mostrar_contas(copias)
        if not gravar:
            comando = (
                "--desfazer --gravar"
                if desfazer
                else ("--de-novo --gravar" if de_novo else "--gravar")
            )
            print(f"SIMULAÇÃO: nada foi gravado. Para gravar: {comando}")
            await s.rollback()
            return
        req = uuid4()
        await historico_sistema.marcar(s, req)
        if desfazer:
            contas, cadastros = await carga.desfazer(s, plano_d)
            acao = f"Carga do Financeiro desfeita: {contas} conta(s) e {cadastros} cadastro(s)"
        else:
            cadastros = await carga.gravar_agentes(s, plano)
            await s.flush()
            contas = await carga.gravar_contas(s, copias)
            # Este texto é a marca de "já rodou" (carga.carga_ja_rodou): não mudar o começo.
            acao = f"{carga.ACAO_CARGA}{cadastros} cadastro(s) e {contas} conta(s) criados"
        await historico_sistema.registrar(s, req, metodo="POST", rota=ROTA, acao=acao)
        await historico_sistema.desmarcar(s)
        print(f"GRAVADO: {acao}.")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--gravar", action="store_true", help="grava (sem isto, só simula)")
    p.add_argument(
        "--desfazer", action="store_true", help="apaga o que a carga criou e ninguém mexeu"
    )
    p.add_argument(
        "--de-novo",
        action="store_true",
        help="recria o cadastro e copia a conta que sumiram depois da carga (os pulados)",
    )
    a = p.parse_args()
    if a.de_novo and a.desfazer:
        p.error("--de-novo não vale com --desfazer")
    asyncio.run(_rodar(a.gravar, a.desfazer, a.de_novo))


if __name__ == "__main__":
    main()
