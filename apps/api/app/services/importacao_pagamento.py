"""Compras › Fechar lote: o Fornecedor e o pagamento (M-753, Prévia 143 aprovada pelo dono com
fotos, 11/12/2026).

O lote tem o Fornecedor (Cadastros › Financeiro › Fornecedor, M-726; a Transportadora é outra coisa
e continua texto livre). Ao fechar, o pagamento vai para:

- a Planilha de frete ('frete'): só no lote com Frete % (> 0); nada mais muda, o frete segue no
  Saldo a pagar da aba Frete. O Fornecedor é opcional (M-875, pedido do dono em 14/12/2026): sem
  um, o lote fecha e o Fornecedor que ele já tinha (do painel) fica como está;
- a Contas › Pagar ('contas'): obrigatório no lote sem Frete % (o fornecedor recebe ao finalizar a
  entrega). Pede o Fornecedor e o Valor realizado > 0 e lança, NA MESMA gravação do fechamento, a
  conta do Valor realizado: Fornecedor, centro de custo com o nome do departamento (Celular,
  Eletro, Mala), observação "Lote AG299", emissão = a data do fechamento e origem
  'importacao_lote:<id do lote>' (M-1107: origem 'compras' + origem_id = o id do lote).
  À vista: uma conta (Parcela "—"); parcelado: a regra da Contas (services/financeiro_contas
  .lancamentos, mensal, o Total dividido, os centavos na última). O lote sai da aba Frete
  (`pagamento_destino` = 'contas': não é cobrado duas vezes).

Não duplica: o lote que já tem conta (reaberto e fechado de novo) não lança outra e não muda o
destino; e o Fornecedor dele não muda mais (as contas são dele). Nada sai do DaVinci. O pagamento
da DUIMP (di-pagamento) é outro: até a M-1109 ia para o Bling; desde ela lança em Contas › Pagar
pela mesma porta, com a origem 'duimp' (`parcelas_da_duimp`, `previa_da_duimp`).

Lote fechado ANTES da M-753 (`pagamento_destino` vazio) e reaberto: ao reabrir ganha 'antes' e fecha
de novo como sempre fechou, sem pedir o pagamento e sem lançar conta (o pagamento dele já foi
tratado; pedir agora lançaria em dobro ou, sem Valor realizado, deixaria o lote preso aberto). Ele
continua na aba Frete como estava.

`conferir` é PURA: um problema = `RecusaError` 400 e nada é gravado (a rota chama antes de gravar).

M-1105 (Financeiro fase 3, 18/12/2026): o lote ganha a "Empresa compradora" (`company_id`, de
Cadastros › Empresas; opcional), gravada pelo PATCH do lote e travada como o Fornecedor: com as
contas do lote lançadas, não muda mais. A lista do campo (`empresas`) vem com a permissão da
Compras.

M-1107 (Financeiro passo 3, 18/12/2026): as contas do Fechar lote saem pela porta única
(services/financeiro_lancar.criar_conta) com a Empresa compradora do lote, a categoria da Regra de
lançamento e a origem 'compras' + o id do lote; `conta_lancada` procura pelo par. Cada parcela se
exclui sozinha em Financeiro › Contas; sem nenhuma, o lote volta a lançar e o Parceiro a mudar.

M-1108/M-1109 (18/12/2026): o pagamento da DUIMP (janela "Pagamento da DUIMP") lança SEMPRE em
Contas › Pagar pela mesma porta, no nome do parceiro escolhido na janela (a linha DUIMP da Regra de
lançamento só sugere): `parcelas_da_duimp` monta as parcelas, `previa_da_duimp` o que a janela
mostra e `lancar_duimp` lança (origem 'duimp' + o id do lote).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Company, ImportLote, ImportLoteItem
from app.models.centro_custo import CentroCusto
from app.models.financeiro_contas import FinanceiroAgente, FinanceiroConta
from app.schemas.financeiro_contas import PARCELAS_MAX, Parcelamento, Repeticao
from app.services import financeiro_contas as contas
from app.services import financeiro_juncoes, financeiro_lancar
from app.services.importacao_fechar import RecusaError

FRETE, CONTAS = "frete", "contas"
# O lote fechado antes da M-753 e reaberto (marcado ao reabrir): fecha sem pedir o pagamento.
ANTES = "antes"
# M-1107: as contas do lote saem com a origem 'compras' + origem_id = o id do lote.
ORIGEM = "compras"
ORIGEM_ANTIGA = "importacao_lote:"
CENTAVO = Decimal("0.01")
ZERO = Decimal("0")

MSG_SEM_REALIZADO = "Preencha o Valor realizado do lote antes de fechar."
# M-1099: Fornecedor e Cliente viraram o Parceiro (as recusas dizem "parceiro").
MSG_FORNECEDOR = "Escolha o parceiro do lote."
MSG_DESTINO = "O lote tem Frete %: escolha Planilha de frete ou Contas › Pagar."
MSG_SO_CONTAS = "O lote não tem Frete %: o pagamento vai para Contas › Pagar."
MSG_PARCELAS = f"Parcelas: de 1 a {PARCELAS_MAX}."
MSG_VENCIMENTO = "Informe o vencimento."
MSG_FORNECEDOR_LANCADO = (
    "As contas deste lote já foram lançadas na Contas › Pagar: o Parceiro não muda mais."
)
ROTULO_DEPARTAMENTO = {"celular": "Celular", "eletro": "Eletro", "mala": "Mala"}


@dataclass(frozen=True)
class Prazo:
    parcelas: int
    vencimento: date


@dataclass(frozen=True)
class Pagamento:
    """O Fornecedor é None só na Planilha de frete fechada sem um (M-875); na Contas, sempre vem."""

    fornecedor_id: UUID | None
    destino: str
    prazo: Prazo | None = None


def origem_do_lote(lote_id: UUID | str) -> str:
    """'importacao_lote:<id>': a marca das contas do lote ANTES da M-1107 (a migration 0704 troca
    por origem 'compras' + origem_id = o lote)."""
    return f"{ORIGEM_ANTIGA}{lote_id}"


def tem_frete(frete_pct: Any) -> bool:
    """O lote tem Frete % (> 0). Vazio ou 0: não tem."""
    try:
        return frete_pct is not None and Decimal(str(frete_pct)) > 0
    except ArithmeticError:
        return False


def observacao_do_lote(lote: ImportLote) -> str:
    """"Lote AG299" (o nome como está no lote, como a Entrada no Estoque)."""
    return f"Lote {lote.nome}"


def departamento(categoria: str | None) -> str:
    """O centro de custo do lote: o nome do departamento (Celular, Eletro ou Mala)."""
    texto = str(categoria or "").strip().lower()
    return ROTULO_DEPARTAMENTO.get(texto, texto.capitalize())


# --------------------------------------------------------------- conferir (pura)


def _uuid(valor: Any) -> UUID | None:
    try:
        return UUID(str(valor).strip()) if valor not in (None, "") else None
    except (ValueError, AttributeError):
        return None


def ler_fornecedor(valor: Any, *, obrigatorio: bool) -> UUID | None:
    """O fornecedor_id do pedido. Vazio ou ausente: None, se não for obrigatório. Preenchido e que
    não é um id: a recusa, nos dois casos."""
    vazio = valor is None or str(valor).strip() == ""
    fornecedor = _uuid(valor)
    if fornecedor is None and (obrigatorio or not vazio):
        raise RecusaError("fornecedor", MSG_FORNECEDOR)
    return fornecedor


def ler_prazo(bruto: Any) -> Prazo:
    if not isinstance(bruto, dict):
        raise RecusaError("prazo", "Escolha o prazo de pagamento.")
    parcelas = bruto.get("parcelas")
    if isinstance(parcelas, bool) or not isinstance(parcelas, int) or not (
        1 <= parcelas <= PARCELAS_MAX
    ):
        raise RecusaError("parcelas", MSG_PARCELAS)
    try:
        vencimento = date.fromisoformat(str(bruto.get("vencimento") or ""))
    except ValueError:
        raise RecusaError("vencimento", MSG_VENCIMENTO) from None
    return Prazo(parcelas, vencimento)


def conferir(bruto: Any, frete_pct: Any, realizado: Decimal) -> Pagamento:
    """O "pagamento" do POST /fechar, conferido: {fornecedor_id, destino, prazo: {parcelas,
    vencimento}}. Com Frete %, o destino é 'frete' ou 'contas'; sem, só 'contas' (vazio = 'contas').
    Em 'frete', o Fornecedor é opcional (M-875). Em 'contas', o Fornecedor, o Valor realizado > 0 e
    o prazo (1 a 120 parcelas, o vencimento)."""
    if not isinstance(bruto, dict):
        raise RecusaError("fornecedor", MSG_FORNECEDOR)
    destino = str(bruto.get("destino") or "").strip().lower()
    if tem_frete(frete_pct):
        if destino not in (FRETE, CONTAS):
            raise RecusaError("destino", MSG_DESTINO)
    elif destino in ("", CONTAS):
        destino = CONTAS
    else:
        raise RecusaError("destino", MSG_SO_CONTAS)
    fornecedor = ler_fornecedor(bruto.get("fornecedor_id"), obrigatorio=destino == CONTAS)
    if destino == FRETE:
        return Pagamento(fornecedor, FRETE)
    if Decimal(realizado or 0) <= 0:
        raise RecusaError("sem_realizado", MSG_SEM_REALIZADO)
    return Pagamento(fornecedor, CONTAS, ler_prazo(bruto.get("prazo")))


def lancamentos(realizado: Decimal, prazo: Prazo) -> list[contas.Lancamento]:
    """As contas do prazo, pela regra da Contas: 1 parcela = uma conta só (Parcela "—"); 2 ou mais
    = parcelamento mensal do Total (1/N…N/N, o mesmo dia mês a mês, os centavos na última)."""
    repeticao = (
        None
        if prazo.parcelas == 1
        else Repeticao(parcelamento=Parcelamento(parcelas=prazo.parcelas, valor_e="total"))
    )
    try:
        return contas.lancamentos(prazo.vencimento, Decimal(realizado), repeticao)
    except HTTPException as exc:
        detalhe = exc.detail if isinstance(exc.detail, dict) else {}
        raise RecusaError(
            str(detalhe.get("code") or "prazo"),
            str(detalhe.get("mensagem") or "Prazo de pagamento inválido."),
        ) from None


# --------------------------------------------------------------- leituras


async def conferir_fornecedor(session: AsyncSession, fornecedor_id: UUID) -> None:
    """O Parceiro existe no cadastro Financeiro (M-1099: qualquer um, mesmo inativo — basta
    existir), travado até gravar (a regra da Contas, conferir_agente). Senão, a recusa do Fechar
    (400, nada gravado)."""
    try:
        await contas.conferir_agente(session, "pagar", fornecedor_id)
    except HTTPException as exc:
        detalhe = exc.detail if isinstance(exc.detail, dict) else {}
        raise RecusaError("fornecedor", str(detalhe.get("mensagem") or MSG_FORNECEDOR)) from None


async def nome_do_fornecedor(session: AsyncSession, fornecedor_id: UUID | None) -> str | None:
    if fornecedor_id is None:
        return None
    return (
        await session.execute(
            select(FinanceiroAgente.nome).where(FinanceiroAgente.id == fornecedor_id)
        )
    ).scalar_one_or_none()


async def nomes_dos_fornecedores(session: AsyncSession, ids: set[UUID]) -> dict[UUID, str]:
    """Os nomes de vários de uma vez (uma leitura): a lista e o resumo dos lotes."""
    if not ids:
        return {}
    linhas = await session.execute(
        select(FinanceiroAgente.id, FinanceiroAgente.nome).where(FinanceiroAgente.id.in_(ids))
    )
    return dict(linhas.all())


MSG_EMPRESA_LANCADA = (
    "As contas deste lote já foram lançadas na Contas › Pagar: a Empresa compradora não muda mais."
)


async def conferir_empresa(session: AsyncSession, company_id: UUID) -> None:
    """M-1105: a Empresa compradora existe em Cadastros › Empresas, travada até gravar (a regra da
    Contas, conferir_empresa). Senão, a recusa do lote (400, nada gravado)."""
    try:
        await contas.conferir_empresa(session, company_id)
    except HTTPException as exc:
        detalhe = exc.detail if isinstance(exc.detail, dict) else {}
        raise RecusaError("empresa", str(detalhe.get("mensagem"))) from None


async def nomes_das_empresas(session: AsyncSession, ids: set[UUID]) -> dict[UUID, str]:
    """M-1105: o apelido de várias empresas de uma vez (nenhuma leitura sem ids)."""
    if not ids:
        return {}
    linhas = await session.execute(select(Company.id, Company.apelido).where(Company.id.in_(ids)))
    return dict(linhas.all())


async def empresas(session: AsyncSession) -> list[dict[str, str]]:
    """M-1105: Cadastros › Empresas, A–Z pelo apelido: só o id e o apelido (a lista do lote). Os
    dados da empresa continuam com a permissão `empresa`; quem edita o lote tem importacao."""
    linhas = await session.execute(
        select(Company.id, Company.apelido).order_by(func.lower(Company.apelido), Company.id)
    )
    return [{"id": str(i), "apelido": a} for i, a in linhas.all()]


async def fornecedores(session: AsyncSession) -> list[dict[str, str]]:
    """Cadastros › Financeiro › Parceiro, A–Z: só o id e o nome (a lista do lote). Os documentos e
    os dados de pagamento ficam no Financeiro. M-1099: sem papel e só os ATIVOS (o do lote que ficou
    inativo continua no lote: a tela o mostra pelo nome)."""
    linhas = await session.execute(
        select(FinanceiroAgente.id, FinanceiroAgente.nome)
        .where(FinanceiroAgente.ativo.is_(True))
        .order_by(func.lower(FinanceiroAgente.nome), FinanceiroAgente.id)
    )
    return [{"id": str(i), "nome": n} for i, n in linhas.all()]


def pede_pagamento(lote: ImportLote) -> bool:
    """Fechar pede o pagamento? Não no lote fechado antes da M-753 e reaberto ('antes')."""
    return lote.pagamento_destino != ANTES


def marcar_ao_reabrir(lote: ImportLote) -> None:
    """Reabrindo: o lote fechado antes da M-753 (sem destino) fica 'antes' (sem commit)."""
    if lote.pagamento_destino is None:
        lote.pagamento_destino = ANTES


async def conta_lancada(session: AsyncSession, lote_id: UUID) -> bool:
    """O lote já lançou as contas dele (fechado antes, reaberto). M-1107: pelo par origem 'compras'
    + origem_id = o lote (e, até a migration 0704 rodar, a origem antiga em texto)."""
    return bool(
        (
            await session.execute(
                select(func.count())
                .select_from(FinanceiroConta)
                .where(
                    or_(
                        and_(
                            FinanceiroConta.origem == ORIGEM, FinanceiroConta.origem_id == lote_id
                        ),
                        FinanceiroConta.origem == origem_do_lote(lote_id),
                    )
                )
            )
        ).scalar_one()
    )


async def centro_do_lote(session: AsyncSession, categoria: str | None) -> CentroCusto | None:
    """O centro de custo com o nome do departamento do lote (Celular, Eletro ou Mala)."""
    nome = departamento(categoria)
    return (
        await session.execute(
            select(CentroCusto).where(func.lower(CentroCusto.nome) == nome.lower()).limit(1)
        )
    ).scalar_one_or_none()


async def frete_do_lote(session: AsyncSession, lote: ImportLote) -> tuple[Decimal | None, Decimal]:
    """(frete, total) em US$, a mesma conta da aba Frete: os itens sem custo digitado e com valor,
    total = Σ valor_usd × quantidade e frete = Σ (valor_usd × quantidade × Frete %), cada linha ao
    centavo. Sem Frete %: frete None."""
    linhas = (
        await session.execute(
            select(ImportLoteItem.valor_usd, ImportLoteItem.quantidade).where(
                ImportLoteItem.lote_id == lote.id,
                ImportLoteItem.custo_manual.is_(None),
                ImportLoteItem.valor_usd.is_not(None),
            )
        )
    ).all()
    total = ZERO
    frete = ZERO
    pct = Decimal(lote.frete_pct) if lote.frete_pct is not None else None
    for valor, quantidade in linhas:
        linha = Decimal(valor) * Decimal(quantidade or 0)
        total += linha
        if pct is not None:
            frete += (linha * pct).quantize(CENTAVO)
    return (frete.quantize(CENTAVO) if pct is not None else None), total.quantize(CENTAVO)


async def previa(session: AsyncSession, lote: ImportLote, realizado: Decimal) -> dict[str, Any]:
    """O que a seção Pagamento da janela Fechar lote mostra (GET /lotes/{id}/fechar)."""
    frete, total = await frete_do_lote(session, lote)
    centro = await centro_do_lote(session, lote.categoria)
    return {
        "fornecedor_id": str(lote.fornecedor_id) if lote.fornecedor_id else None,
        "fornecedor": await nome_do_fornecedor(session, lote.fornecedor_id),
        "frete_pct": str(lote.frete_pct) if lote.frete_pct is not None else None,
        "tem_frete": tem_frete(lote.frete_pct),
        "transportadora": lote.transportadora,
        "realizado": str(Decimal(realizado or 0).quantize(CENTAVO)),
        "frete_usd": str(frete) if frete is not None else None,
        "total_usd": str(total),
        "centro_custo": centro.nome if centro is not None else departamento(lote.categoria),
        "observacao": observacao_do_lote(lote),
        "conta_lancada": await conta_lancada(session, lote.id),
        "pagamento_destino": lote.pagamento_destino,
    }


# --------------------------------------------------------------- gravar


@dataclass(frozen=True)
class Plano:
    """O pagamento conferido, pronto para gravar: as contas a lançar ('contas') e o centro."""

    pagamento: Pagamento
    lista: tuple[contas.Lancamento, ...] = ()
    centro_id: UUID | None = None


async def preparar(
    session: AsyncSession, lote: ImportLote, pagamento: Pagamento, realizado: Decimal
) -> Plano:
    """Confere no banco, ANTES de gravar qualquer coisa: o Fornecedor, quando veio um (do cadastro
    Financeiro, travado até gravar), o centro de custo do departamento e as contas do prazo. Um
    problema = RecusaError (nada gravado)."""
    if pagamento.fornecedor_id is not None:
        await conferir_fornecedor(session, pagamento.fornecedor_id)
    if pagamento.destino != CONTAS:
        return Plano(pagamento)
    assert pagamento.fornecedor_id is not None and pagamento.prazo is not None
    lista = lancamentos(realizado, pagamento.prazo)
    centro = await centro_do_lote(session, lote.categoria)
    if centro is None:
        raise RecusaError(
            "centro_custo",
            f"Cadastre o centro de custo {departamento(lote.categoria)} em Cadastros › "
            "Centro de custo.",
        )
    try:
        await contas.conferir_centro(session, centro.id)
    except HTTPException as exc:
        detalhe = exc.detail if isinstance(exc.detail, dict) else {}
        raise RecusaError(
            "centro_custo",
            str(detalhe.get("mensagem") or detalhe.get("message") or "Centro de custo inválido."),
        ) from None
    return Plano(pagamento, tuple(lista), centro.id)


async def gravar(
    session: AsyncSession, lote: ImportLote, plano: Plano, fechamento: date, user_id: UUID | None
) -> list[FinanceiroConta]:
    """O destino e, quando veio um, o Fornecedor no lote (M-875: sem um, o do lote fica como está)
    e, em 'contas', as contas a pagar (sem commit: a rota grava junto com o fechamento, numa
    transação só).

    M-1107: as contas saem pela porta única (financeiro_lancar.criar_conta) com a Empresa
    compradora do lote, a categoria da Regra de lançamento, o centro do lote, a emissão = o dia do
    fechamento e a origem 'compras' + o id do lote. Uma recusa da porta vira a do Fechar (400)."""
    novas: list[FinanceiroConta] = []
    if plano.lista:
        assert plano.pagamento.fornecedor_id is not None
        regra = await financeiro_juncoes.da_juncao(session, ORIGEM)
        try:
            novas = await financeiro_lancar.criar_conta(
                session,
                tipo="pagar",
                agente_id=plano.pagamento.fornecedor_id,
                parcelas=[(x.vencimento, x.valor) for x in plano.lista],
                parcela_tipo=plano.lista[0].parcela_tipo,
                observacao=observacao_do_lote(lote),
                origem=ORIGEM,
                origem_id=lote.id,
                emissao=fechamento,
                company_id=lote.company_id,
                categoria_id=regra.categoria_id,
                centro_custo_id=plano.centro_id,
                user_id=user_id,
            )
        except HTTPException as exc:
            detalhe = exc.detail if isinstance(exc.detail, dict) else {}
            raise RecusaError(
                str(detalhe.get("code") or "contas"),
                str(detalhe.get("message") or "Não foi possível lançar as contas."),
            ) from None
    if plano.pagamento.fornecedor_id is not None:
        lote.fornecedor_id = plano.pagamento.fornecedor_id
    lote.pagamento_destino = plano.pagamento.destino
    return novas


# --------------------------------------------------------------- M-1108/M-1109: a DUIMP

ORIGEM_DUIMP = "duimp"


def parcelas_da_duimp(
    valor_total: Decimal, n: int, periodo: str, primeiro: date
) -> list[tuple[date, Decimal]]:
    """[(vencimento, valor)] do pagamento da DUIMP: o total dividido como na Contas
    (financeiro_contas._dividir: em centavos, o que sobra na última); mensal = o mesmo dia mês a mês
    (no mês sem o dia, o último); semanal = o 1º vencimento + 7 dias por parcela."""
    valores = contas._dividir(Decimal(valor_total).quantize(CENTAVO), n)
    if periodo == "semanal":
        datas = [primeiro + timedelta(days=7 * i) for i in range(n)]
    else:
        datas = [contas.somar_meses(primeiro, i) for i in range(n)]
    return list(zip(datas, valores, strict=True))


def origem_da_duimp(lote: ImportLote) -> str:
    """O texto da coluna Origem das contas da DUIMP: "DUIMP · EL06"."""
    return f"{contas.ORIGEM_ROTULO[ORIGEM_DUIMP]} · {lote.nome}"


async def duimp_lancada(session: AsyncSession, lote_id: UUID) -> bool:
    """Já há conta da DUIMP deste lote (origem 'duimp' + origem_id = o lote)?"""
    return await financeiro_lancar.ja_lancado(session, ORIGEM_DUIMP, lote_id)


async def previa_da_duimp(session: AsyncSession, lote: ImportLote) -> dict[str, Any]:
    """O que a janela "Pagamento da DUIMP" mostra (M-1109): o parceiro sugerido (o da linha DUIMP
    da Regra de lançamento; vazio sem ele), a Empresa compradora do lote, a categoria da linha
    DUIMP, o centro do lote, o Nº do documento (o nome do lote) e a Origem. Só lê."""
    regra = await financeiro_juncoes.da_juncao(session, ORIGEM_DUIMP)
    centro = await centro_do_lote(session, lote.categoria)
    categorias = await contas.categorias_com_grupo(
        session, {regra.categoria_id} if regra.categoria_id else set()
    )
    empresas = await nomes_das_empresas(session, {lote.company_id} if lote.company_id else set())
    return {
        "parceiro_id": str(regra.parceiro_id) if regra.parceiro_id else None,
        "parceiro": await nome_do_fornecedor(session, regra.parceiro_id),
        "empresa": empresas.get(lote.company_id) if lote.company_id else None,
        "categoria": categorias.get(regra.categoria_id) if regra.categoria_id else None,
        "centro_custo": centro.nome if centro is not None else None,
        "numero_documento": lote.nome,
        "origem": origem_da_duimp(lote),
        "lancado": (lote.di_pagamento or {}).get("status") == "ok"
        or await duimp_lancada(session, lote.id),
    }


async def lancar_duimp(
    session: AsyncSession,
    lote: ImportLote,
    *,
    parceiro_id: UUID,
    valor_total: Decimal,
    parcelas: int,
    periodo: str,
    primeiro_vencimento: date,
    user_id: UUID | None,
) -> list[FinanceiroConta]:
    """As contas da DUIMP em Contas › Pagar, pela porta única (sem commit; o lote já vem travado
    e conferido pela rota): o parceiro escolhido (existe; inativo aceito), a Empresa compradora do
    lote (vazia sem ela), a categoria da linha DUIMP da Regra de lançamento, o centro do lote (vazio
    se não achar), o Nº do documento como no Bling ("EL06" numa só; "EL06/1", "EL06/2"…
    parcelado), a observação "DUIMP <nº> · lote <nome>", a emissão de hoje (Brasília), o Mês de
    referência = o mês da emissão e a origem 'duimp' + o id do lote."""
    regra = await financeiro_juncoes.da_juncao(session, ORIGEM_DUIMP)
    centro = await centro_do_lote(session, lote.categoria)
    return await financeiro_lancar.criar_conta(
        session,
        tipo="pagar",
        agente_id=parceiro_id,
        parcelas=parcelas_da_duimp(valor_total, parcelas, periodo, primeiro_vencimento),
        observacao=f"DUIMP {(lote.di_numero or '').strip()} · lote {lote.nome}",
        origem=ORIGEM_DUIMP,
        origem_id=lote.id,
        company_id=lote.company_id,
        categoria_id=regra.categoria_id,
        centro_custo_id=centro.id if centro is not None else None,
        numero_documento=lote.nome,
        user_id=user_id,
    )
