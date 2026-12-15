"""M-790 (Prévia 145, 11/12/2026): passar as contas da Contas › Pagar para Cadastros › Marketing ›
Insumos, menos as da company hero. SÓ PLANEJA aqui; quem grava é o roteiro (o helper
`_m790_pagar_para_insumos.py`, rodado por ~/nf-executor/dv_helper.sh), que simula por padrão e só
grava com --gravar, numa transação só, marcada como "Sistema" no Histórico.

O pedido do dono: "preciso tirar todos os itens do contas a pagar e passar para insumos, a única
coisa que não vai ser passada é o fornecedor 'company hero' que fica no financeiro". Ele deu o Tipo
de cada fornecedor (TIPO_DO_FORNECEDOR).

Regras (o texto da M-790):
- passa a conta de `financeiro_contas` com tipo 'pagar', origem 'fatura' ou vazia (lançada na
  tela) e Fornecedor diferente de "company hero" (sem diferenciar maiúscula);
- o insumo guarda o MESMO id da conta (como a carga fez: liga o Histórico e a tabela `faturas`);
  Nome = nome do Fornecedor; Obs = Observação (com as quebras de linha); Vencimento e Valor iguais
  (vazio continua vazio; zero e negativo passam); Tipo pelo Fornecedor, achado pelo nome em
  `marketing_tipos`;
- FICAM na Pagar (e entram no relatório, com o motivo): a company hero; a de origem 'reembolso'
  (nunca passa); a de Fornecedor fora da lista (lançada depois de 11/12);
- só depois de o insumo gravado a conta sai da Pagar (o roteiro faz tudo numa transação);
- os Fornecedores que ficarem sem conta continuam no cadastro Financeiro (nada aqui os toca).

Travas a mais (não estão no texto; servem para não perder dado — hoje nenhuma conta cai nelas, e a
simulação mostra se cair): fica na Pagar a conta parcelada ou de frequência (o insumo não tem a
Parcela), a que um reembolso aponta, a de Observação com mais de 2.000 caracteres (o limite da Obs)
e a cujo id já é de um insumo. Centro de custo e Emissão não passam (o insumo não tem): a conta com
um deles preenchido aparece com um AVISO na simulação, e o roteiro conta o aviso como diferença
(com aviso, o --gravar não grava). A gravação trava as contas e confere, antes de criar os insumos,
que nenhuma mudou desde a simulação (alguém editando a conta na tela): se mudou, para com erro e
nada fica gravado.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.financeiro_contas import FinanceiroAgente, FinanceiroConta
from app.models.marketing_insumos import OBS_MAX, MarketingInsumo, MarketingTipo
from app.models.reembolso import Reembolso

# A resposta do dono (Prévia 145): o Tipo de cada fornecedor, pelo nome em minúsculas.
TIPO_DO_FORNECEDOR: dict[str, str] = {
    "hostinguer": "Domínio",
    "canva": "IA",
    "capcut": "IA",
    "higgsfield": "IA",
    "adspower": "Servidor",
    "ip": "Servidor",
    "mega": "Servidor",
    "tuta": "Servidor",
    "vurtr": "Servidor",
}
FICA_NO_FINANCEIRO = "company hero"
ORIGENS_QUE_PASSAM = ("fatura",)  # e vazia (lançada na tela)
ORIGEM_REEMBOLSO = "reembolso"

# O Histórico: o evento do Sistema fica na tela Cadastros › Marketing › Insumos.
ROTA = "/api/marketing-insumos"

MOTIVO_COMPANY_HERO = "company hero (fica no Financeiro)"
MOTIVO_REEMBOLSO = "conta de reembolso (nunca passa)"
MOTIVO_FORA_DA_LISTA = "fornecedor fora da lista (lançada depois de 11/12)"
MOTIVO_SEM_FORNECEDOR = "conta sem Fornecedor"
MOTIVO_PARCELA = "parcelada ou de frequência (o insumo não tem a Parcela)"
MOTIVO_REEMBOLSO_APONTA = "um reembolso aponta para esta conta"
MOTIVO_OBS_LONGA = f"Observação com mais de {OBS_MAX:,} caracteres".replace(",", ".")
MOTIVO_PAGA = "a conta já foi paga"
MOTIVO_JA_E_INSUMO = "o id desta conta já é de um insumo"


def acao(n: int) -> str:
    """O texto do evento do Sistema no Histórico."""
    return f"Contas › Pagar → Insumos: {n} conta{'' if n == 1 else 's'}"


@dataclass
class Linha:
    conta_id: UUID
    fornecedor: str | None
    vencimento: date
    valor: Decimal | None
    observacao: str | None
    origem: str | None
    parcela_tipo: str
    tipo: str | None = None  # o nome do Tipo do insumo (quando passa)
    tipo_id: UUID | None = None
    motivo: str | None = None  # por que fica na Pagar (None = passa)
    avisos: list[str] = field(default_factory=list)

    @property
    def passa(self) -> bool:
        return self.motivo is None


@dataclass
class Plano:
    linhas: list[Linha]
    # O que já está no cadastro de Tipos (nome em minúsculas → (id, nome)).
    tipos: dict[str, tuple[UUID, str]]
    insumos_antes: int
    tipos_faltando: list[str] = field(default_factory=list)

    @property
    def passam(self) -> list[Linha]:
        return [x for x in self.linhas if x.passa]

    @property
    def ficam(self) -> list[Linha]:
        return [x for x in self.linhas if not x.passa]


def motivo_de_ficar(fornecedor: str | None, origem: str | None, parcela_tipo: str) -> str | None:
    """A regra do pedido (sem banco): None = passa."""
    if origem == ORIGEM_REEMBOLSO:
        return MOTIVO_REEMBOLSO
    if origem not in (None, "", *ORIGENS_QUE_PASSAM):
        return f"origem “{origem}” (só passam a 'fatura' e a lançada na tela)"
    nome = (fornecedor or "").strip().lower()
    if not nome:
        return MOTIVO_SEM_FORNECEDOR
    if nome == FICA_NO_FINANCEIRO:
        return MOTIVO_COMPANY_HERO
    if nome not in TIPO_DO_FORNECEDOR:
        return MOTIVO_FORA_DA_LISTA
    if parcela_tipo != "so_conta":
        return MOTIVO_PARCELA
    return None


def _avisos(c: FinanceiroConta) -> list[str]:
    avisos = []
    if c.centro_custo_id is not None:
        avisos.append("o Centro de custo não passa (o insumo não tem)")
    if c.emissao is not None:
        avisos.append("a Emissão não passa (o insumo não tem)")
    return avisos


def _como_esta(c: FinanceiroConta, fornecedor: str | None) -> tuple:
    """O que o insumo copia da conta (e as travas): para conferir que nada mudou desde o plano."""
    return (
        (fornecedor or "").strip().lower(),
        c.vencimento,
        c.valor,
        c.observacao,
        c.origem,
        c.parcela_tipo,
        c.tipo,
        tuple(_avisos(c)),
    )


async def planejar(session: AsyncSession) -> Plano:
    """Lê a Pagar, os Tipos e as travas; não grava nada."""
    tipos = {
        nome.lower(): (id_, nome)
        for id_, nome in (await session.execute(select(MarketingTipo.id, MarketingTipo.nome))).all()
    }
    insumos_antes = int(
        (await session.execute(select(func.count()).select_from(MarketingInsumo))).scalar_one()
    )
    contas = (
        await session.execute(
            select(FinanceiroConta, FinanceiroAgente.nome)
            .outerjoin(FinanceiroAgente, FinanceiroAgente.id == FinanceiroConta.agente_id)
            .where(FinanceiroConta.tipo == "pagar")
            .order_by(
                func.lower(FinanceiroAgente.nome), FinanceiroConta.vencimento, FinanceiroConta.id
            )
        )
    ).all()
    ids = [c.id for c, _ in contas]
    apontadas: set[UUID] = set()
    ja_insumo: set[UUID] = set()
    if ids:
        apontadas = set(
            (
                await session.scalars(select(Reembolso.conta_id).where(Reembolso.conta_id.in_(ids)))
            ).all()
        )
        ja_insumo = set(
            (
                await session.scalars(select(MarketingInsumo.id).where(MarketingInsumo.id.in_(ids)))
            ).all()
        )
    linhas: list[Linha] = []
    faltando: set[str] = set()
    for c, fornecedor in contas:
        x = Linha(
            conta_id=c.id,
            fornecedor=fornecedor,
            vencimento=c.vencimento,
            valor=c.valor,
            observacao=c.observacao,
            origem=c.origem,
            parcela_tipo=c.parcela_tipo,
        )
        # 15/12/2026: a conta paga é histórico do que saiu; não vira insumo a vencer.
        x.motivo = (
            MOTIVO_PAGA if c.pago_em else motivo_de_ficar(fornecedor, c.origem, c.parcela_tipo)
        )
        if x.passa:
            nome_tipo = TIPO_DO_FORNECEDOR[(fornecedor or "").strip().lower()]
            achado = tipos.get(nome_tipo.lower())
            if achado is None:
                faltando.add(nome_tipo)
                x.motivo = f"o Tipo “{nome_tipo}” não está no cadastro de Tipos"
            elif c.id in ja_insumo:
                x.motivo = MOTIVO_JA_E_INSUMO
            elif c.id in apontadas:
                x.motivo = MOTIVO_REEMBOLSO_APONTA
            elif c.observacao and len(c.observacao) > OBS_MAX:
                x.motivo = MOTIVO_OBS_LONGA
            else:
                x.tipo_id, x.tipo = achado
                x.avisos = _avisos(c)
        linhas.append(x)
    return Plano(
        linhas=linhas,
        tipos=tipos,
        insumos_antes=insumos_antes,
        tipos_faltando=sorted(faltando),
    )


class ContaMudouError(RuntimeError):
    """Uma conta do plano mudou (ou sumiu) entre a simulação e a gravação: nada é gravado."""


async def gravar(session: AsyncSession, plano: Plano) -> int:
    """Trava as contas que passam (FOR UPDATE) e confere que nenhuma mudou desde o plano; só então
    cria os insumos (o mesmo id da conta) e, depois de gravados, apaga as contas da Pagar.
    Sem commit: quem chama marca o Histórico antes e faz tudo numa transação só (com
    ContaMudouError, quem chama desfaz tudo)."""
    passam = plano.passam
    contas: list[FinanceiroConta] = []
    for x in passam:
        conta = await session.get(
            FinanceiroConta, x.conta_id, with_for_update=True, populate_existing=True
        )
        if conta is None:
            raise ContaMudouError(f"a conta {x.conta_id} sumiu da Pagar depois da simulação")
        if conta.pago_em is not None:
            raise ContaMudouError(f"a conta {x.conta_id} foi paga depois da simulação")
        fornecedor = (
            await session.scalar(
                select(FinanceiroAgente.nome).where(FinanceiroAgente.id == conta.agente_id)
            )
            if conta.agente_id is not None
            else None
        )
        antes = (
            (x.fornecedor or "").strip().lower(),
            x.vencimento,
            x.valor,
            x.observacao,
            x.origem,
            x.parcela_tipo,
            "pagar",
            tuple(x.avisos),
        )
        if _como_esta(conta, fornecedor) != antes:
            raise ContaMudouError(
                f"a conta {x.conta_id} ({x.fornecedor}) mudou depois da simulação; rode de novo"
            )
        contas.append(conta)
    if passam:
        apontada = await session.scalar(
            select(Reembolso.conta_id)
            .where(Reembolso.conta_id.in_([x.conta_id for x in passam]))
            .limit(1)
        )
        if apontada is not None:
            raise ContaMudouError(
                f"um reembolso passou a apontar para a conta {apontada}; rode de novo"
            )
    for x in passam:
        session.add(
            MarketingInsumo(
                id=x.conta_id,
                tipo_id=x.tipo_id,
                nome=(x.fornecedor or "").strip(),
                vencimento=x.vencimento,
                valor=x.valor,
                obs=x.observacao,
            )
        )
    await session.flush()
    for conta in contas:
        await session.delete(conta)
    await session.flush()
    return len(passam)
