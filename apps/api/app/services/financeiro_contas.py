"""M-727: as regras de Financeiro › Contas (abas Pagar e Receber; Prévia 137, 10/12/2026).

O pedido (letra por letra no que importa):
- "Repetição": caixas Frequência e Parcelamento, uma de cada vez. Sem marcar nenhuma = só uma
  conta, com Parcela "—".
- Parcelamento: nº de parcelas, intervalo (Mensal) e "O valor é" Total (divide nas parcelas; os
  centavos que sobram vão na última) ou De cada parcela. Cria uma conta por parcela, com a Parcela
  "1/12", "2/12" … "12/12".
- Frequência: Semanal, Quinzenal, Mensal, Semestral ou Anual. Lança SEMPRE 1 ano de contas (semanal
  52, quinzenal 24, mensal 12, semestral 2, anual 1). A Parcela mostra a posição: "Pagamento
  semanal · 1ª semana dez.26" (semana do mês pelo dia: 1–7 = 1ª, 8–14 = 2ª…), "Pagamento quinzenal
  · 1ª quinzena dez.26" (1–15 = 1ª), "Pagamento mensal · dez.26", "Pagamento semestral · jun.27",
  "Pagamento anual · jun.27". Na Receber: "Recebimento …".

As datas (a partir do 1º vencimento):
- mensal, semestral e o parcelamento: o mesmo dia, mês a mês (ou de 6 em 6); no mês sem aquele dia,
  o último dia do mês (31/01 → 28/02 → 31/03: conta sempre do 1º vencimento, não da anterior);
- semanal: de 7 em 7 dias;
- quinzenal: cada quinzena uma vez — o dia do 1º vencimento e 15 dias depois (01/12 e 16/12, 01/01 e
  16/01…; 20/12 e 05/01, 20/01 e 05/02…), sem passar da quinzena (no mês curto, o último dia).

O texto da Parcela sai SEMPRE do vencimento da linha (editar o vencimento muda o texto junto).
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import ROUND_DOWN, Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.centro_custo import CentroCusto
from app.models.financeiro_contas import FinanceiroAgente, FinanceiroConta
from app.models.reembolso import Reembolso
from app.models.user import User
from app.schemas.financeiro_contas import PagamentoOut, Repeticao, VistoIn

MESES = ("jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez")
# Quantas contas cada frequência lança (sempre 1 ano).
QUANTAS = {"semanal": 52, "quinzenal": 24, "mensal": 12, "semestral": 2, "anual": 1}
SEM_PARCELA = "—"
CENTAVO = Decimal("0.01")
BRT = ZoneInfo("America/Sao_Paulo")


def recusa(codigo: str, mensagem: str, status: int = 422) -> HTTPException:
    return HTTPException(status, detail={"code": codigo, "mensagem": mensagem})


def somar_meses(d: date, meses: int) -> date:
    """O mesmo dia `meses` depois; sem aquele dia no mês, o último dia do mês."""
    total = d.month - 1 + meses
    ano, mes = d.year + total // 12, total % 12 + 1
    return date(ano, mes, min(d.day, calendar.monthrange(ano, mes)[1]))


def mes_ano(d: date) -> str:
    """'dez.26'."""
    return f"{MESES[d.month - 1]}.{d.year % 100:02d}"


def rotulo_parcela(
    tipo: str,
    parcela_tipo: str,
    numero: int | None,
    total: int | None,
    frequencia: str | None,
    vencimento: date,
) -> str:
    """O texto da coluna Parcela."""
    if parcela_tipo == "parcelamento":
        return f"{numero}/{total}"
    if parcela_tipo != "frequencia" or not frequencia:
        return SEM_PARCELA
    palavra = "Pagamento" if tipo == "pagar" else "Recebimento"
    if frequencia == "semanal":
        posicao = f"{(vencimento.day - 1) // 7 + 1}ª semana {mes_ano(vencimento)}"
    elif frequencia == "quinzenal":
        posicao = f"{1 if vencimento.day <= 15 else 2}ª quinzena {mes_ano(vencimento)}"
    else:
        posicao = mes_ano(vencimento)
    return f"{palavra} {frequencia} · {posicao}"


@dataclass(frozen=True)
class Lancamento:
    vencimento: date
    valor: Decimal | None
    parcela_tipo: str = "so_conta"
    numero: int | None = None
    total: int | None = None
    frequencia: str | None = None

    def rotulo(self, tipo: str) -> str:
        return rotulo_parcela(
            tipo, self.parcela_tipo, self.numero, self.total, self.frequencia, self.vencimento
        )


def _quinzena(primeiro: date, i: int) -> date:
    """A i-ésima da quinzenal: cada quinzena uma vez. Dia 1–15: o dia e o dia + 15 no mesmo mês (no
    mês curto, o último dia). Dia 16–31: o dia e o dia − 15 no mês seguinte (até o dia 15)."""
    k, segunda = divmod(i, 2)
    base = somar_meses(primeiro, k)
    if not segunda:
        return base
    d = primeiro.day
    if d <= 15:
        return base.replace(day=min(d + 15, calendar.monthrange(base.year, base.month)[1]))
    return somar_meses(primeiro.replace(day=1), k + 1).replace(day=min(d - 15, 15))


def _datas_da_frequencia(frequencia: str, primeiro: date) -> list[date]:
    n = QUANTAS[frequencia]
    if frequencia == "semanal":
        return [primeiro + timedelta(days=7 * i) for i in range(n)]
    if frequencia == "quinzenal":
        return [_quinzena(primeiro, i) for i in range(n)]
    passo = {"mensal": 1, "semestral": 6, "anual": 12}[frequencia]
    return [somar_meses(primeiro, passo * i) for i in range(n)]


def _dividir(total: Decimal, n: int) -> list[Decimal]:
    """O Total em `n` parcelas iguais, em centavos; o que sobra vai na última."""
    cada = (total / n).quantize(CENTAVO, rounding=ROUND_DOWN)
    return [cada] * (n - 1) + [total - cada * (n - 1)]


def lancamentos(
    vencimento: date, valor: Decimal | None, repeticao: Repeticao | None
) -> list[Lancamento]:
    """As contas que o Incluir lança (a prévia da janela é esta mesma lista)."""
    if repeticao is None or (repeticao.frequencia is None and repeticao.parcelamento is None):
        return [Lancamento(vencimento, valor)]
    if repeticao.frequencia:
        datas = _datas_da_frequencia(repeticao.frequencia, vencimento)
        return [
            Lancamento(d, valor, "frequencia", i + 1, len(datas), repeticao.frequencia)
            for i, d in enumerate(datas)
        ]
    p = repeticao.parcelamento
    assert p is not None
    if valor is None:
        raise recusa("valor_obrigatorio", "Digite o valor para parcelar.")
    if valor <= 0:
        raise recusa("valor_positivo", "Para parcelar, o valor deve ser maior que zero.")
    n = p.parcelas
    valores = _dividir(valor, n) if p.valor_e == "total" else [valor] * n
    if any(v <= 0 for v in valores):
        raise recusa(
            "valor_pequeno", f"O valor não dá para dividir em {n} parcelas (menos de 1 centavo)."
        )
    return [
        Lancamento(somar_meses(vencimento, i), valores[i], "parcelamento", i + 1, n)
        for i in range(n)
    ]


def conferir_valor(tipo: str, valor: Decimal | None) -> None:
    """A Pagar aceita zero, negativo (crédito) e sem valor, como a Contas a pagar de antes (o
    Parcelamento, que divide o valor, pede maior que zero). A Receber pede o valor, maior que zero,
    como a Contas a receber de antes ("Valor (R$) *")."""
    if tipo != "receber":
        return
    if valor is None:
        raise recusa("valor_obrigatorio", "Digite o valor.")
    if valor <= 0:
        raise recusa("valor_positivo", "O valor deve ser maior que zero.")


def rotulo_da_conta(c: FinanceiroConta) -> str:
    return rotulo_parcela(
        c.tipo, c.parcela_tipo, c.parcela_numero, c.parcela_total, c.frequencia, c.vencimento
    )


# ---------------------------------------------------------------- os cadastros da conta


# SELECT … FOR KEY SHARE: segura a linha contra DELETE sem barrar quem só lê ou edita o nome.
_TRAVA_LEVE = {"read": True, "key_share": True}


MSG_AGENTE_INVALIDO = "Escolha um parceiro de Cadastros › Financeiro › Parceiro."


async def conferir_agente(
    session: AsyncSession, tipo: str, agente_id: UUID, *, exigir_ativo: bool = False
) -> None:
    """O Parceiro existe no cadastro Financeiro (M-1099: qualquer um, sem olhar o papel; `tipo`
    fica para quem chama). A linha fica travada (FOR KEY SHARE) até o fim da gravação: a exclusão
    do cadastro ao mesmo tempo espera e depois vê a conta (409 "em uso"), ou vem antes e aqui dá a
    recusa — nunca o erro 500 da chave.

    `exigir_ativo`: só no incluir/editar À MÃO em Contas › Pagar/Receber (a escolha da janela); as
    junções (financeiro_lancar, Compras) aceitam o inativo, que só precisa existir."""
    agente = await session.get(FinanceiroAgente, agente_id, with_for_update=_TRAVA_LEVE)
    if agente is None or (exigir_ativo and not agente.ativo):
        raise recusa("agente_invalido", MSG_AGENTE_INVALIDO)


async def conferir_centro(session: AsyncSession, centro_id: UUID | None) -> None:
    """O centro existe; travado como o cadastro (ver conferir_agente)."""
    if (
        centro_id is not None
        and await session.get(CentroCusto, centro_id, with_for_update=_TRAVA_LEVE) is None
    ):
        raise recusa(
            "centro_invalido", "Centro de custo não encontrado. Atualize e escolha de novo."
        )


async def nomes_dos_cadastros(
    session: AsyncSession, contas: list[FinanceiroConta]
) -> tuple[dict[UUID, str], dict[UUID, str]]:
    """(centro → nome, agente → nome) das contas (uma leitura de cada)."""
    centros_ids = {c.centro_custo_id for c in contas if c.centro_custo_id}
    agentes_ids = {c.agente_id for c in contas if c.agente_id}
    centros = (
        dict(
            (
                await session.execute(
                    select(CentroCusto.id, CentroCusto.nome).where(CentroCusto.id.in_(centros_ids))
                )
            ).all()
        )
        if centros_ids
        else {}
    )
    agentes = (
        dict(
            (
                await session.execute(
                    select(FinanceiroAgente.id, FinanceiroAgente.nome).where(
                        FinanceiroAgente.id.in_(agentes_ids)
                    )
                )
            ).all()
        )
        if agentes_ids
        else {}
    )
    return centros, agentes


# ------------------------------------------------------------- pagar: como, por quê e a baixa
# 15/12/2026 (Eduardo): "não está aparecendo o pix … depois que for feito o pix como damos baixa?"


async def como_pagar(
    session: AsyncSession, contas: list[FinanceiroConta]
) -> dict[UUID, PagamentoOut]:
    """agente → os dados de pagamento do cadastro (PIX ou transferência). Só os completos na forma
    escolhida: meia conta bancária não paga ninguém."""
    ids = {c.agente_id for c in contas if c.agente_id and c.tipo == "pagar"}
    if not ids:
        return {}
    agentes = await session.scalars(select(FinanceiroAgente).where(FinanceiroAgente.id.in_(ids)))
    saida: dict[UUID, PagamentoOut] = {}
    for a in agentes:
        if a.forma_pagamento == "pix" and a.chave_pix:
            saida[a.id] = PagamentoOut(forma="pix", chave_pix=a.chave_pix, documento=a.documento)
        elif a.forma_pagamento == "transferencia" and a.banco and a.agencia and a.conta:
            saida[a.id] = PagamentoOut(
                forma="transferencia",
                banco=a.banco,
                agencia=a.agencia,
                conta=a.conta,
                documento=a.documento,
            )
    return saida


async def motivos_dos_reembolsos(
    session: AsyncSession, contas: list[FinanceiroConta]
) -> dict[UUID, str]:
    """conta → o que a equipe escreveu nas Observações do reembolso que a gerou."""
    ids = {c.reembolso_id for c in contas if c.reembolso_id}
    if not ids:
        return {}
    linhas = await session.execute(
        select(Reembolso.conta_id, Reembolso.observacoes).where(
            Reembolso.id.in_(ids), Reembolso.conta_id.is_not(None)
        )
    )
    return {conta: obs.strip() for conta, obs in linhas if obs and obs.strip()}


async def quem_pagou(session: AsyncSession, contas: list[FinanceiroConta]) -> dict[UUID, str]:
    ids = {c.pago_por for c in contas if c.pago_por}
    if not ids:
        return {}
    return dict((await session.execute(select(User.id, User.name).where(User.id.in_(ids)))).all())


def conferir_aberta(conta: FinanceiroConta) -> None:
    """A conta paga não se mexe: editar mudaria o que foi pago, e excluir devolveria o reembolso (ou
    as peças, os pedidos) para entrar em outra conta."""
    if conta.pago_em is not None:
        raise recusa(
            "ja_paga",
            f"Esta conta já foi paga em {conta.pago_em:%d/%m/%Y}: desfaça o Pago antes.",
            409,
        )


async def conferir_por_pagar(session: AsyncSession, conta: FinanceiroConta) -> None:
    """O Pago de novo na mesma conta. Aqui a frase não manda desfazer: quem obedecesse apagaria a
    baixa certa de outra pessoa."""
    if conta.pago_em is None:
        return
    nome = (await quem_pagou(session, [conta])).get(conta.pago_por) if conta.pago_por else None
    por = f" por {nome}" if nome else ""
    raise recusa(
        "ja_paga",
        f"Esta conta já foi paga em {conta.pago_em:%d/%m/%Y}{por}. Não pague de novo.",
        409,
    )


async def conferir_visto(session: AsyncSession, conta: FinanceiroConta, visto: VistoIn) -> None:
    """O PIX é feito com o que a janela mostrava: se o valor, o Fornecedor ou o PIX mudou depois, a
    baixa gravaria outra coisa."""
    agora = (await como_pagar(session, [conta])).get(conta.agente_id) if conta.agente_id else None
    if (visto.valor, visto.agente_id, visto.pagamento) != (conta.valor, conta.agente_id, agora):
        raise recusa(
            "conta_mudou",
            "Esta conta mudou enquanto a janela estava aberta: confira o valor e o PIX.",
            409,
        )


def dia_do_pagamento(dia: date | None) -> date:
    """O dia da baixa: hoje quando não veio; nunca no futuro."""
    hoje = datetime.now(BRT).date()
    if dia is None:
        return hoje
    if not 2000 <= dia.year <= hoje.year or dia > hoje:
        raise recusa("pago_em_invalido", "O dia do pagamento não pode ser depois de hoje.")
    return dia


def nome_da_conta(agente: str | None, parcela: str, vencimento: date) -> str:
    """Como a tela chama a conta nas recusas da lixeira: "hostinguer · 3/12 · 18/12/2026"."""
    partes = [
        agente or SEM_PARCELA,
        parcela if parcela != SEM_PARCELA else "",
        vencimento.strftime("%d/%m/%Y"),
    ]
    return " · ".join(p for p in partes if p)


async def contas_do_agente(session: AsyncSession, agente_id: UUID) -> int:
    return int(
        (
            await session.execute(
                select(func.count())
                .select_from(FinanceiroConta)
                .where(FinanceiroConta.agente_id == agente_id)
            )
        ).scalar_one()
        or 0
    )


async def contas_do_centro(session: AsyncSession, centro_id: UUID) -> int:
    return int(
        (
            await session.execute(
                select(func.count())
                .select_from(FinanceiroConta)
                .where(FinanceiroConta.centro_custo_id == centro_id)
            )
        ).scalar_one()
        or 0
    )
