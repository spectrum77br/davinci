"""M-790 (Prévia 145, 11/12/2026): Contas › Pagar → Cadastros › Marketing › Insumos. SÓ SIMULA
por padrão. Uma vez, pela equipe, depois do deploy das tabelas (M-788).

Passa para Insumos as contas da Pagar (origem 'fatura' ou lançada na tela), menos as da company
hero, com o MESMO id, o Nome do Fornecedor, a Observação como Obs, o Vencimento e o Valor iguais e o
Tipo pela resposta do dono (hostinguer = Domínio; canva, capcut, higgsfield = IA; adspower, IP,
mega, tuta, vurtr = Servidor). Só depois de o insumo gravado a conta sai da Pagar. As regras:
app/services/insumos_da_pagar.py.

Uso (no servidor, SEMPRE pelo helper, que copia e roda dentro do container):
  ~/nf-executor/dv_helper.sh _m790_pagar_para_insumos.py            # simula (antes/depois)
  ~/nf-executor/dv_helper.sh _m790_pagar_para_insumos.py --gravar   # grava

O --gravar SÓ grava se a simulação bater EXATAMENTE com o "RESULTADO ESPERADO" do pedido (ESPERADO_*
abaixo: 24 na Pagar; 18 passam; ficam as 6 da company hero). Qualquer diferença: não grava nada e
mostra o que difere. Grava numa transação só (se algo falhar, nada muda), marcada como "Sistema" no
Histórico (o insumo criado e a conta apagada, com o antes), com a ação "Contas › Pagar → Insumos:
N contas", na tela Cadastros › Marketing › Insumos.

NÃO rodar de novo scripts/financeiro_carga.py depois disto: --de-novo traria as contas de volta à
Pagar e --desfazer --gravar apagaria as 6 da company hero. A tabela antiga `faturas` fica como está.
"""

# ruff: noqa: T201

from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from datetime import date
from uuid import uuid4

from sqlalchemy import func, select

from app.db import session_scope
from app.historico import sistema as historico_sistema
from app.models.financeiro_contas import FinanceiroConta
from app.models.marketing_insumos import MarketingInsumo
from app.services import insumos_da_pagar as m790

# O RESULTADO ESPERADO do pedido (lido em GET /api/financeiro/contas/pagar em 11/12/2026):
# 24 contas na Pagar; passam 18 (fornecedor em minúsculas, Tipo); ficam as 6 da company hero
# (pelos vencimentos).
ESPERADO_TOTAL = 24
# O cadastro de Insumos ainda vazio: a passagem é a primeira coisa nele (um insumo lançado à mão
# antes viraria repetido).
ESPERADO_INSUMOS_ANTES = 0
ESPERADO_PASSAM: Counter[tuple[str, str]] = Counter(
    {
        ("hostinguer", "Domínio"): 10,
        ("canva", "IA"): 1,
        ("capcut", "IA"): 1,
        ("higgsfield", "IA"): 1,
        ("adspower", "Servidor"): 1,
        ("ip", "Servidor"): 1,
        ("mega", "Servidor"): 1,
        ("tuta", "Servidor"): 1,
        ("vurtr", "Servidor"): 1,
    }
)
ESPERADO_FICAM: Counter[tuple[str, date]] = Counter(
    {
        ("company hero", date(2027, 4, 28)): 1,
        ("company hero", date(2027, 5, 20)): 1,
        ("company hero", date(2027, 7, 5)): 2,
        ("company hero", date(2027, 10, 16)): 1,
        ("company hero", date(2027, 10, 20)): 1,
    }
)


def _valor(v) -> str:
    return "—" if v is None else f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _dia(d: date | None) -> str:
    return d.strftime("%d/%m/%Y") if d else "—"


def diferencas(
    plano: m790.Plano,
    total: int = ESPERADO_TOTAL,
    passam: Counter | None = None,
    ficam: Counter | None = None,
) -> list[str]:
    """O que a simulação tem de diferente do esperado (vazio = bate EXATAMENTE)."""
    passam = ESPERADO_PASSAM if passam is None else passam
    ficam = ESPERADO_FICAM if ficam is None else ficam
    dif: list[str] = []
    if len(plano.linhas) != total:
        dif.append(f"a Pagar tem {len(plano.linhas)} contas (esperado {total})")
    if plano.insumos_antes != ESPERADO_INSUMOS_ANTES:
        dif.append(
            f"já há {plano.insumos_antes} insumo(s) no cadastro (esperado {ESPERADO_INSUMOS_ANTES}:"
            " a passagem tem de ser a primeira coisa nele, senão pode repetir insumo)"
        )
    if plano.tipos_faltando:
        dif.append(f"Tipos que faltam no cadastro: {', '.join(plano.tipos_faltando)}")
    tem_passam = Counter(((x.fornecedor or "").strip().lower(), x.tipo) for x in plano.passam)
    if tem_passam != passam:
        sobra = tem_passam - passam
        falta = passam - tem_passam
        dif.append(
            f"as que passam não batem (a mais: {dict(sobra) or '—'}; a menos: {dict(falta) or '—'})"
        )
    hero = [x for x in plano.ficam if x.motivo == m790.MOTIVO_COMPANY_HERO]
    tem_ficam = Counter(((x.fornecedor or "").strip().lower(), x.vencimento) for x in hero)
    if tem_ficam != ficam:
        dif.append(
            f"as da company hero não batem (a mais: {dict(tem_ficam - ficam) or '—'};"
            f" a menos: {dict(ficam - tem_ficam) or '—'})"
        )
    outras = [x for x in plano.ficam if x.motivo != m790.MOTIVO_COMPANY_HERO]
    for x in outras:
        dif.append(
            f"fica por outro motivo: {x.fornecedor or '—'} {_dia(x.vencimento)} ({x.motivo})"
        )
    for x in plano.passam:
        for aviso in x.avisos:
            dif.append(f"aviso: {x.fornecedor} {_dia(x.vencimento)}: {aviso}")
    return dif


def mostrar(plano: m790.Plano) -> None:
    print("M-790 — Contas › Pagar → Cadastros › Marketing › Insumos")
    print(f"ANTES:  Pagar {len(plano.linhas)} conta(s) · Insumos {plano.insumos_antes}")
    print(
        f"DEPOIS: Pagar {len(plano.ficam)} conta(s) · "
        f"Insumos {plano.insumos_antes + len(plano.passam)}"
    )
    print(f"PASSAM ({len(plano.passam)}): Fornecedor · Vencimento · Valor → Tipo")
    for x in plano.passam:
        obs = (x.observacao or "—").replace("\n", " ⏎ ")
        print(
            f"  {x.fornecedor:<12} · {_dia(x.vencimento)} · {_valor(x.valor):>10} → {x.tipo:<8}"
            f" | id {x.conta_id} | Obs: {obs}"
        )
        for aviso in x.avisos:
            print(f"      AVISO: {aviso}")
    print(f"FICAM NA PAGAR ({len(plano.ficam)}): Fornecedor · Vencimento · Valor — motivo")
    for x in plano.ficam:
        quem = x.fornecedor or "—"
        print(f"  {quem:<12} · {_dia(x.vencimento)} · {_valor(x.valor):>10} — {x.motivo}")
    por_tipo = Counter(x.tipo for x in plano.passam)
    print(
        "TOTAIS: "
        + ", ".join(f"{t}: {n}" for t, n in sorted(por_tipo.items()))
        + f" | passam {len(plano.passam)}, ficam {len(plano.ficam)}"
    )


async def _rodar(
    gravar: bool,
    *,
    total: int = ESPERADO_TOTAL,
    passam: Counter | None = None,
    ficam: Counter | None = None,
) -> int:
    """0 = ok; 3 = não bate com o esperado (com --gravar, nada gravado)."""
    async with session_scope() as s:
        plano = await m790.planejar(s)
        mostrar(plano)
        dif = diferencas(plano, total, passam, ficam)
        if dif:
            print("NÃO BATE com o RESULTADO ESPERADO:")
            for d in dif:
                print(f"  - {d}")
        else:
            print("BATE EXATAMENTE com o RESULTADO ESPERADO.")
        if not gravar:
            print("SIMULAÇÃO: nada foi gravado. Para gravar: --gravar")
            await s.rollback()
            return 3 if dif else 0
        if dif:
            print("PARADO: não gravo nada (a simulação não bate com o esperado).")
            await s.rollback()
            return 3
        req = uuid4()
        await historico_sistema.marcar(s, req)
        try:
            n = await m790.gravar(s, plano)
        except m790.ContaMudouError as e:
            # Uma conta mudou entre a simulação e a gravação (alguém editando na tela).
            await s.rollback()
            print(f"PARADO: não gravo nada ({e}).")
            return 3
        acao = m790.acao(n)
        await historico_sistema.registrar(s, req, metodo="POST", rota=m790.ROTA, acao=acao)
        await historico_sistema.desmarcar(s)
    # Depois do commit (session_scope): a conferência numa leitura nova.
    async with session_scope() as s:
        pagar = (
            await s.execute(
                select(func.count())
                .select_from(FinanceiroConta)
                .where(FinanceiroConta.tipo == "pagar")
            )
        ).scalar_one()
        insumos = (await s.execute(select(func.count()).select_from(MarketingInsumo))).scalar_one()
    print(f"GRAVADO: {acao}. Agora: Pagar {pagar} conta(s) · Insumos {insumos}.")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument(
        "--gravar",
        action="store_true",
        help="grava (sem isto, só simula); só se a simulação bater com o esperado",
    )
    a = p.parse_args(argv)
    return asyncio.run(_rodar(a.gravar))


if __name__ == "__main__":
    raise SystemExit(main())
