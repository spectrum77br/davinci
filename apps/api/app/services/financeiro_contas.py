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

M-1101 (Financeiro passo 3, 18/12/2026): a conta ganha Empresa, Categoria, Nº do documento, Mês de
referência (`competencia`), Conta financeira prevista (`banco_id`) e o id da origem; a Situação e o
rótulo da origem saem daqui. As conferências da Empresa, da Categoria e da Conta financeira travam
a linha escolhida como a do Parceiro (FOR KEY SHARE: a exclusão ao mesmo tempo espera).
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

from app.models import Banco, Company, ImportLote
from app.models.centro_custo import CentroCusto
from app.models.financeiro_contas import (
    LADOS,
    FinanceiroAgente,
    FinanceiroCategoria,
    FinanceiroCategoriaGrupo,
    FinanceiroCategoriaTipo,
    FinanceiroConta,
)
from app.models.reembolso import Reembolso
from app.models.user import User
from app.schemas.financeiro_contas import PagamentoOut, Repeticao, VistoIn
from app.services.pedido_transicoes import chave_az

MESES = ("jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez")
# Quantas contas cada frequência lança (sempre 1 ano).
QUANTAS = {"semanal": 52, "quinzenal": 24, "mensal": 12, "semestral": 2, "anual": 1}
SEM_PARCELA = "—"
CENTAVO = Decimal("0.01")
BRT = ZoneInfo("America/Sao_Paulo")


def recusa(codigo: str, mensagem: str, status: int = 422) -> HTTPException:
    return HTTPException(status, detail={"code": codigo, "mensagem": mensagem})


def hoje() -> date:
    """O dia de hoje em Brasília (M-1101: a Situação, a bolinha e o dia do Pago usam este)."""
    return datetime.now(BRT).date()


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
    # M-1101: o Mês de referência da linha (dia 1). Parcelamento: o mesmo em todas; Frequência: o
    # mês do vencimento de cada linha.
    competencia: date | None = None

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


def mes_de(d: date) -> date:
    """O Mês de referência de um dia: o dia 1 do mês dele."""
    return d.replace(day=1)


def competencia_padrao(competencia: date | None, emissao: date | None, vencimento: date) -> date:
    """M-1101 (5): o Mês de referência digitado; vazio = o mês da emissão, sem ela o do
    vencimento. Sempre o dia 1."""
    return mes_de(competencia or emissao or vencimento)


def lancamentos(
    vencimento: date,
    valor: Decimal | None,
    repeticao: Repeticao | None,
    competencia: date | None = None,
) -> list[Lancamento]:
    """As contas que o Incluir lança (a prévia da janela é esta mesma lista). `competencia` = o
    Mês de referência (já com o padrão, `competencia_padrao`): a Só conta e o Parcelamento levam
    ele; a Frequência, o mês do vencimento de cada linha."""
    if repeticao is None or (repeticao.frequencia is None and repeticao.parcelamento is None):
        return [Lancamento(vencimento, valor, competencia=competencia)]
    if repeticao.frequencia:
        datas = _datas_da_frequencia(repeticao.frequencia, vencimento)
        return [
            Lancamento(d, valor, "frequencia", i + 1, len(datas), repeticao.frequencia, mes_de(d))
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
        Lancamento(
            somar_meses(vencimento, i), valores[i], "parcelamento", i + 1, n, None, competencia
        )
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


# ---------------------------------------------------------------- M-1101: Situação e origem

SITUACOES = ("em_aberto", "vencendo_hoje", "vencida", "paga")


def situacao(c: FinanceiroConta, dia: date) -> str:
    """M-1101 (6): 'paga' (com o Pago), 'vencida' (vencimento antes de `dia`), 'vencendo_hoje' (no
    dia) ou 'em_aberto'. A Receber nunca é 'paga' até o passo 4 (o banco não deixa Pago nela)."""
    if c.pago_em is not None:
        return "paga"
    if c.vencimento < dia:
        return "vencida"
    if c.vencimento == dia:
        return "vencendo_hoje"
    return "em_aberto"


# A origem gravada pelas junções → o texto da coluna Origem. Compras e DUIMP levam o nome do lote.
ORIGEM_ROTULO = {
    "reembolso": "Reembolso",
    "comissao": "Comissão",
    "conferencia": "Conferência",
    "devolucao": "Devolução",
    "manutencao": "Manutenção",
    "compras": "Compras",
    "duimp": "DUIMP",
}
ORIGEM_LOTES = ("compras", "duimp")
# A conta de lote lançada antes da M-1101 (M-753): origem 'importacao_lote:<id do lote>' = Compras.
ORIGEM_LOTE_ANTIGA = "importacao_lote:"


def origem_e_id(c: FinanceiroConta) -> tuple[str | None, UUID | None]:
    """(a origem como a M-1101 grava, o id dela): a antiga 'importacao_lote:<id>' vira
    ('compras', id do lote); o resto fica como está."""
    origem = c.origem
    if origem and origem.startswith(ORIGEM_LOTE_ANTIGA):
        try:
            return "compras", UUID(origem[len(ORIGEM_LOTE_ANTIGA) :])
        except ValueError:
            return "compras", None
    return origem, c.origem_id


def rotulo_da_origem(origem: str | None, nome_do_lote: str | None) -> str | None:
    """M-1101 (7): "Compras · EL06", "DUIMP · EL06", "Reembolso", "Comissão"…; a conta à mão e as
    copiadas das telas antigas (fatura, conta_a_receber) ficam sem (None)."""
    rotulo = ORIGEM_ROTULO.get(origem or "")
    if rotulo and origem in ORIGEM_LOTES and nome_do_lote:
        return f"{rotulo} · {nome_do_lote}"
    return rotulo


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


# M-1101 (4): as conferências dos campos novos, só quando o campo vem preenchido.
MSG_EMPRESA_INVALIDA = "Empresa não encontrada. Atualize e escolha de novo."
MSG_CATEGORIA_INVALIDA = "Categoria não encontrada. Atualize e escolha de novo."
MSG_CATEGORIA_INATIVA = "Esta categoria está inativa: escolha outra."
# M-1115 (19/12/2026): a categoria serve na aba (Pagar, Receber) em que o Tipo dela aparece
# (FinanceiroCategoriaTipo.aparece_em; LADOS diz os lados de cada um). A recusa diz os tipos ativos
# que servem, os só daquela aba antes e os das duas depois, cada parte em A–Z: com os três tipos da
# carga, "de despesa ou fora do resultado" e "de receita ou fora do resultado", como antes.
MSG_CATEGORIA_DO_TIPO = "Na conta a {lado}, escolha uma categoria de {tipos}."
MSG_CATEGORIA_SEM_TIPO = (
    "Na conta a {lado}, nenhum tipo de categoria aparece em {aba}: ajuste em Cadastros ›"
    " Financeiro."
)
MSG_BANCO_INVALIDO = "Conta financeira não encontrada. Atualize e escolha de novo."
MSG_BANCO_INATIVO = "Esta conta financeira está inativa: escolha outra."
MSG_BANCO_OUTRA_EMPRESA = "A conta financeira prevista tem que ser da empresa da conta."
# M-1102 (6): a conta incluída à mão pede Empresa e Categoria.
MSG_EMPRESA_OBRIGATORIA = "Escolha a empresa."
MSG_CATEGORIA_OBRIGATORIA = "Escolha a categoria."
# M-1120 (6): a conta a PAGAR incluída à mão também pede o Centro de custo (a Receber, não).
MSG_CENTRO_OBRIGATORIO = "Escolha o centro de custo."


async def conferir_empresa(session: AsyncSession, company_id: UUID | None) -> None:
    """A Empresa (Cadastros › Empresas) existe; travada como o cadastro (ver conferir_agente)."""
    if (
        company_id is not None
        and await session.get(Company, company_id, with_for_update=_TRAVA_LEVE) is None
    ):
        raise recusa("empresa_invalida", MSG_EMPRESA_INVALIDA)


async def mensagem_categoria_do_tipo(session: AsyncSession, lado: str) -> str:
    """A recusa da categoria de tipo que não aparece na aba `lado` ('pagar' | 'receber'): os tipos
    ATIVOS que aparecem nela, os só dela antes e os das duas abas depois, cada parte em A–Z."""
    tipos = (
        await session.execute(
            select(FinanceiroCategoriaTipo.nome, FinanceiroCategoriaTipo.aparece_em).where(
                FinanceiroCategoriaTipo.ativo.is_(True),
                FinanceiroCategoriaTipo.aparece_em.in_((lado, "ambos")),
            )
        )
    ).all()
    nomes = [
        n.lower() for n, _a in sorted(tipos, key=lambda t: (t[1] == "ambos", chave_az(t[0]), t[0]))
    ]
    if not nomes:
        aba = "Pagar" if lado == "pagar" else "Receber"
        return MSG_CATEGORIA_SEM_TIPO.format(lado=lado, aba=aba)
    texto = nomes[0] if len(nomes) == 1 else f"{', '.join(nomes[:-1])} ou {nomes[-1]}"
    return MSG_CATEGORIA_DO_TIPO.format(lado=lado, tipos=texto)


async def conferir_categoria(
    session: AsyncSession, tipo: str, categoria_id: UUID | None, *, exigir_ativa: bool
) -> None:
    """A Categoria (Cadastros › Financeiro › Categoria) existe e o Tipo dela aparece na aba (M-1115:
    o "Aparece em" do tipo; com os tipos da carga, a Pagar aceita despesa ou fora do resultado e a
    Receber, receita ou fora do resultado). A inativa só é recusada quando `exigir_ativa` (o Incluir
    e a prévia dele); o editar aceita. Travada como o cadastro; o tipo, com FOR SHARE: a mudança do
    "Aparece em" dele ao mesmo tempo espera (ou é esperada e vê esta conta)."""
    if categoria_id is None:
        return
    cat = await session.get(FinanceiroCategoria, categoria_id, with_for_update=_TRAVA_LEVE)
    if cat is None:
        raise recusa("categoria_invalida", MSG_CATEGORIA_INVALIDA)
    tipo_cat = await session.get(
        FinanceiroCategoriaTipo, cat.tipo_id, with_for_update={"read": True}
    )
    if tipo_cat is None or tipo not in LADOS[tipo_cat.aparece_em]:
        raise recusa("categoria_outro_tipo", await mensagem_categoria_do_tipo(session, tipo))
    if exigir_ativa and not cat.ativa:
        raise recusa("categoria_inativa", MSG_CATEGORIA_INATIVA)


async def conferir_banco(
    session: AsyncSession, banco_id: UUID | None, company_id: UUID | None, *, exigir_ativa: bool
) -> None:
    """A Conta financeira prevista (Cadastros › Banco): do tipo banco (como as listas de escolha,
    services/bancos.COM_BANCO), ativa (`exigir_ativa`: quando ela é escolhida agora) e da MESMA
    empresa da conta (sem empresa na conta, nenhuma serve). Travada como o cadastro. M-1118: o
    `tipo` é o `funciona_como` da categoria (o servidor o grava junto), então vale igual."""
    if banco_id is None:
        return
    banco = await session.get(Banco, banco_id, with_for_update=_TRAVA_LEVE)
    if banco is None or banco.tipo != "banco" or banco.banco is None:
        raise recusa("banco_invalido", MSG_BANCO_INVALIDO)
    if exigir_ativa and not banco.ativa:
        raise recusa("banco_inativo", MSG_BANCO_INATIVO)
    if banco.company_id is None or banco.company_id != company_id:
        raise recusa("banco_outra_empresa", MSG_BANCO_OUTRA_EMPRESA)


@dataclass
class Nomes:
    """Os nomes dos cadastros de uma lista de contas (uma leitura de cada)."""

    centros: dict[UUID, str]
    agentes: dict[UUID, str]
    empresas: dict[UUID, str]
    categorias: dict[UUID, str]
    bancos: dict[UUID, str]
    lotes: dict[UUID, str]


async def _nomes_de(session: AsyncSession, id_col, nome_col, ids: set) -> dict:
    ids = {i for i in ids if i is not None}
    if not ids:
        return {}
    return dict((await session.execute(select(id_col, nome_col).where(id_col.in_(ids)))).all())


async def categorias_com_grupo(session: AsyncSession, ids: set[UUID]) -> dict[UUID, str]:
    """{categoria: "Grupo › Nome"} (sem grupo, só o nome), uma leitura só."""
    if not ids:
        return {}
    # M-1115: o grupo é o cadastro do Grupo (antes, outra categoria); o texto é o mesmo.
    linhas = await session.execute(
        select(FinanceiroCategoria.id, FinanceiroCategoria.nome, FinanceiroCategoriaGrupo.nome)
        .outerjoin(
            FinanceiroCategoriaGrupo, FinanceiroCategoriaGrupo.id == FinanceiroCategoria.grupo_id
        )
        .where(FinanceiroCategoria.id.in_(ids))
    )
    return {i: f"{g} › {n}" if g else n for i, n, g in linhas.all()}


async def nomes_dos_cadastros(session: AsyncSession, contas: list[FinanceiroConta]) -> Nomes:
    """Os nomes do centro, do parceiro e (M-1101) da empresa (apelido), da categoria ("Grupo ›
    Nome"), da conta financeira e do lote de Compras/DUIMP de cada conta."""
    lotes = {i for c in contas if (o := origem_e_id(c))[0] in ORIGEM_LOTES and (i := o[1])}
    return Nomes(
        centros=await _nomes_de(
            session, CentroCusto.id, CentroCusto.nome, {c.centro_custo_id for c in contas}
        ),
        agentes=await _nomes_de(
            session, FinanceiroAgente.id, FinanceiroAgente.nome, {c.agente_id for c in contas}
        ),
        empresas=await _nomes_de(
            session, Company.id, Company.apelido, {c.company_id for c in contas}
        ),
        categorias=await categorias_com_grupo(
            session, {c.categoria_id for c in contas if c.categoria_id}
        ),
        bancos=await _nomes_de(session, Banco.id, Banco.nome, {c.banco_id for c in contas}),
        lotes=await _nomes_de(session, ImportLote.id, ImportLote.nome, lotes),
    )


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


# M-1120 (Prévia 204, 19/12/2026, dono: "Se o contas a pagar chegar no financeiro sem centro de
# custo e sem categoria, o sistema barra o pagamento até acusar a inserção desses itens"): a conta a
# PAGAR só se paga com Empresa, Categoria e Centro de custo, SEMPRE nesta ordem (a mesma da tela:
# lib/financeiroContas.ts, OBRIGATORIOS_PARA_PAGAR). A conta continua ENTRANDO sem eles (as telas de
# origem e o Editar não recusam); quem cobra é o Pago (e a baixa do passo 4, que vai substituí-lo,
# chama a mesma conferência). A Receber não muda.
OBRIGATORIOS_PARA_PAGAR = (
    ("company_id", "empresa"),
    ("categoria_id", "categoria"),
    ("centro_custo_id", "centro de custo"),
)


def faltam_para_pagar(conta: FinanceiroConta) -> list[str]:
    """Os nomes do que falta para pagar ("empresa", "categoria", "centro de custo"), na ordem."""
    return [nome for campo, nome in OBRIGATORIOS_PARA_PAGAR if getattr(conta, campo) is None]


def _em_lista(nomes: list[str]) -> str:
    """'a', 'a e b', 'a, b e c'."""
    return nomes[0] if len(nomes) == 1 else f"{', '.join(nomes[:-1])} e {nomes[-1]}"


def conferir_obrigatorios(conta: FinanceiroConta) -> None:
    """A recusa do Pago da conta sem Empresa, Categoria ou Centro de custo (só os que faltam):
    "Para pagar, preencha: empresa, categoria e centro de custo." Quem chama já travou a conta."""
    faltam = faltam_para_pagar(conta)
    if faltam:
        raise recusa("falta_obrigatorio", f"Para pagar, preencha: {_em_lista(faltam)}.")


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
    agora = hoje()
    if dia is None:
        return agora
    if not 2000 <= dia.year <= agora.year or dia > agora:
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


async def contas_da_categoria(session: AsyncSession, categoria_id: UUID) -> int:
    """M-1101 (11): em quantas contas a pagar/receber a categoria está (o excluir da categoria,
    M-1093, recusa a usada)."""
    return int(
        (
            await session.execute(
                select(func.count())
                .select_from(FinanceiroConta)
                .where(FinanceiroConta.categoria_id == categoria_id)
            )
        ).scalar_one()
        or 0
    )
