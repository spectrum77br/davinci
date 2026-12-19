"""M-955 (15/12/2026, Prévia 168): a Comissão das equipes, mês a mês.

Comissão = % da equipe (Cadastros › Venda › Equipe) × o Faturamento dela no mês. O faturamento e a
margem são os da aba Faturamento por construção: a conta chama a MESMA `list_faturamento` da tela,
com o mesmo período, e soma as lojas de cada equipe como o Total da aba.

Estorno do mês M: dos pedidos que formaram o faturamento de M-3 no dia em que ele foi lançado
(congelados em `comissao_pagamento_pedidos`), o total dos que hoje não contam mais como faturamento
(cancelado, devolvido, excluído…) × o % daquele lançamento. Só existe se M-3 foi lançado.

Mês lançado = linha de `comissao_pagamentos` COM conta: os números são os da foto. Excluir a conta
em Financeiro › Contas deixa a linha sem conta: o mês volta a ser calculado e o estorno fica livre.

`lancar`: uma conta a pagar por equipe, para o Fornecedor dela, tudo ou nada. Ordem das travas (a de
`services/financeiro_lancar`): a chave da tela, as equipes na ordem do id, conferir, gravar; quem
chama faz o commit.

M-1107 (Financeiro passo 3, 18/12/2026): a conta sai pela porta única (financeiro_lancar
.criar_conta) com a Empresa pagadora da equipe, a categoria e o centro da Regra de lançamento, o Mês
de referência = o mês da comissão (sugestão: a equipe ajusta em Financeiro › Contas) e a origem
'comissao' + o id da foto do mês (`comissao_pagamentos`).

M-1121 (19/12/2026): saiu a Regra de lançamento; a conta entra sem categoria e sem centro de custo
(a Contas › Pagar cobra os dois antes do Pago, M-1120), com a Empresa pagadora da equipe."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import Row, delete, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import BlingOrder, StoreInfo, User
from app.models.comissao import ComissaoPagamento, ComissaoPagamentoPedido, ComissaoPendencias
from app.models.equipe import Equipe
from app.models.financeiro_contas import FinanceiroAgente
from app.services import financeiro_lancar
from app.services.equipes import chave_da_equipe
from app.services.faturamento_pedidos import SITUACOES_FATURAVEIS, filtros_faturaveis
from app.services.pedido_manutencao import brl
from app.services.pedido_transicoes import nome_situacao, nomes_das_situacoes

TABELA = ORIGEM = "comissao"
MESES_DO_ESTORNO = 3
ZERO = Decimal("0.00")
CENTAVO = Decimal("0.01")
MESES = ("jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez")


def centavos(v: Decimal | float) -> Decimal:
    """Duas casas, o meio centavo para cima (o `round` do banco na aba Faturamento)."""
    return Decimal(str(v)).quantize(CENTAVO, rounding=ROUND_HALF_UP)


# ------------------------------------------------------------------------------------ os meses
def ler_mes(texto: str) -> date:
    """O "2026-12" da tela → 01/12/2026 (a rota já conferiu o formato)."""
    ano, mes = texto.split("-")
    return date(int(ano), int(mes), 1)


def mes_mais(mes: date, passo: int) -> date:
    n = mes.year * 12 + mes.month - 1 + passo
    return date(n // 12, n % 12 + 1, 1)


def texto_do_mes(mes: date) -> str:
    return f"{mes:%Y-%m}"


def mes_curto(mes: date) -> str:
    """01/12/2026 → "dez/26" (a Observação da conta)."""
    return f"{MESES[mes.month - 1]}/{mes:%y}"


def mes_atual() -> date:
    return financeiro_lancar.hoje().replace(day=1)


def periodo(mes: date) -> tuple[datetime, datetime]:
    """O mês como a aba Faturamento o pede: do dia 1 ao dia 1 do mês seguinte, sem fuso."""
    fim = mes_mais(mes, 1)
    return datetime(mes.year, mes.month, 1), datetime(fim.year, fim.month, 1)


# --------------------------------------------------------------------------- o mês de cada equipe
@dataclass
class Soma:
    """As lojas de uma equipe no mês, como a aba Faturamento as mostra."""

    faturamento: Decimal = ZERO
    pedidos: int = 0
    sobrou: Decimal = ZERO
    ads: Decimal = ZERO
    custo: Decimal = ZERO

    @property
    def margem(self) -> Decimal | None:
        return (self.sobrou - self.ads) / self.custo if self.custo > 0 else None


async def somas_das_equipes(session: AsyncSession, admin: User, mes: date) -> dict[int, Soma]:
    from app.routers.faturamento import list_faturamento  # tardio: o router importa serviços

    inicio, fim = periodo(mes)
    aba = await list_faturamento(
        session=session, user=admin, start=inicio, end=fim, team=None, department=None
    )
    somas: dict[int, Soma] = defaultdict(Soma)
    for loja in aba.itens:
        if loja.equipe is None:
            continue
        s = somas[loja.equipe]
        s.faturamento += centavos(loja.faturamento)
        s.pedidos += loja.pedidos
        # O Total da aba (FaturamentoPainel.vue): fora a conta com o mês antes do início da
        # Conciliação dela e a sem pedido (com o Ads dela).
        m = loja.margem
        if m is None or m.antes_do_inicio or m.pedidos == 0:
            continue
        s.sobrou += centavos(m.sobrou)
        s.ads += centavos(m.ads)
        s.custo += centavos(m.custo)
    return somas


# -------------------------------------------------------------------------------------- estorno
def _lancados(mes: date, equipes: Iterable[int]) -> Any:
    """Os pagamentos do mês que valem: os que ainda têm a conta."""
    return select(ComissaoPagamento).where(
        ComissaoPagamento.competencia == mes,
        ComissaoPagamento.equipe_id.in_(list(equipes)),
        ComissaoPagamento.financeiro_conta_id.is_not(None),
    )


async def lancados(
    session: AsyncSession, mes: date, equipes: Iterable[int]
) -> dict[int, ComissaoPagamento]:
    consulta = _lancados(mes, equipes).execution_options(populate_existing=True)
    return {p.equipe_id: p for p in await session.scalars(consulta)}


async def pedidos_congelados(session: AsyncSession, *filtros: Any, so_caidos: bool) -> list[Row]:
    """Os pedidos guardados no lançamento, com a situação de HOJE. `so_caidos`: só os que não
    contam mais no faturamento (nenhuma linha do pedido em situação que conta, ou o pedido não está
    mais no sistema)."""
    p, b = ComissaoPagamentoPedido, BlingOrder
    hoje = (
        select(
            b.bling_id.label("bling_id"),
            func.max(b.situacao).label("situacao"),
            func.max(b.aguardando_devolucao_data).label("aguardando_devolucao_data"),
            func.bool_or(b.situacao.in_(SITUACOES_FATURAVEIS)).label("conta"),
        )
        .where(b.bling_id.in_(select(p.bling_id).where(*filtros)))
        .group_by(b.bling_id)
        .subquery()
    )
    consulta = (
        select(
            p.id,
            p.pagamento_id,
            p.loja,
            p.numero,
            p.total,
            hoje.c.situacao,
            hoje.c.aguardando_devolucao_data,
        )
        .outerjoin(hoje, hoje.c.bling_id == p.bling_id)
        .where(*filtros)
        .order_by(p.id)
    )
    if so_caidos:
        consulta = consulta.where(
            p.bling_id.is_not(None), func.coalesce(hoje.c.conta, False).is_(False)
        )
    return list((await session.execute(consulta)).all())


@dataclass
class Estorno:
    """O que desconta de uma equipe: `de` = o pagamento de 3 meses antes; `ids` = os pedidos dele
    que caíram."""

    valor: Decimal = ZERO
    de: ComissaoPagamento | None = None
    ids: list[int] = field(default_factory=list)


async def estornos(session: AsyncSession, mes: date, equipes: Iterable[int]) -> dict[int, Estorno]:
    pagos = await lancados(session, mes_mais(mes, -MESES_DO_ESTORNO), equipes)
    if not pagos:
        return {}
    caidos: dict[UUID, list[Row]] = defaultdict(list)
    for r in await pedidos_congelados(
        session,
        ComissaoPagamentoPedido.pagamento_id.in_([p.id for p in pagos.values()]),
        so_caidos=True,
    ):
        caidos[r.pagamento_id].append(r)
    return {
        equipe: Estorno(
            valor=centavos(sum((r.total for r in caidos[p.id]), ZERO) * p.pct / 100),
            de=p,
            ids=[r.id for r in caidos[p.id]],
        )
        for equipe, p in pagos.items()
    }


async def itens_do_estorno(
    session: AsyncSession, equipe_id: int, mes: date
) -> list[dict[str, Any]]:
    """A lista da janela do Estorno. Mês lançado: os pedidos que o lançamento descontou; senão, os
    que cairiam hoje. A situação é sempre a de agora."""
    p = ComissaoPagamentoPedido
    pago = (await lancados(session, mes, [equipe_id])).get(equipe_id)
    if pago is not None:
        linhas = await pedidos_congelados(session, p.estornado_no_id == pago.id, so_caidos=False)
    else:
        origem = (await lancados(session, mes_mais(mes, -MESES_DO_ESTORNO), [equipe_id])).get(
            equipe_id
        )
        if origem is None:
            return []
        linhas = await pedidos_congelados(session, p.pagamento_id == origem.id, so_caidos=True)
    nomes = await nomes_das_situacoes(session)
    contas = dict(
        (
            await session.execute(
                select(
                    StoreInfo.id, func.coalesce(StoreInfo.account_name, StoreInfo.platform)
                ).where(StoreInfo.id.in_({r.loja for r in linhas}))
            )
        ).all()
    )
    itens = [
        {
            "numero": r.numero,
            "loja": contas.get(r.loja),
            "total": float(r.total),
            "situacao": _nome_da_situacao(nomes, r.situacao),
            "aguardando_devolucao_data": r.aguardando_devolucao_data,
        }
        for r in linhas
    ]
    return sorted(itens, key=lambda i: ((i["loja"] or "").lower(), i["numero"] or ""))


def _nome_da_situacao(nomes: dict[int, str], situacao: str | None) -> str | None:
    if situacao is None or not situacao.isdigit():
        return situacao
    return nome_situacao(nomes, int(situacao))


# --------------------------------------------------------------------------------------- a lista
@dataclass
class Linha:
    equipe: Equipe
    soma: Soma
    margem: Decimal | None
    pct: Decimal | None
    comissao: Decimal | None
    estorno: Estorno
    pago: ComissaoPagamento | None = None

    @property
    def a_pagar(self) -> Decimal | None:
        return None if self.comissao is None else self.comissao - self.estorno.valor


def _da_foto(e: Equipe, p: ComissaoPagamento) -> Linha:
    return Linha(
        equipe=e,
        soma=Soma(p.faturamento, p.pedidos, p.sobrou, p.ads, p.custo),
        margem=p.margem,
        pct=p.pct,
        comissao=p.comissao,
        estorno=Estorno(p.estorno),
        pago=p,
    )


async def calcular(
    session: AsyncSession, admin: User, mes: date, equipes: list[Equipe]
) -> list[Linha]:
    """Uma linha por equipe, na ordem recebida: a lançada vem da foto; a outra é contada agora."""
    pagos = await lancados(session, mes, [e.id for e in equipes])
    abertas = [e.id for e in equipes if e.id not in pagos]
    somas = await somas_das_equipes(session, admin, mes) if abertas else {}
    descontos = await estornos(session, mes, abertas) if abertas else {}
    linhas = []
    for e in equipes:
        if e.id in pagos:
            linhas.append(_da_foto(e, pagos[e.id]))
            continue
        soma, pct = somas.get(e.id) or Soma(), e.comissao_pct
        linhas.append(
            Linha(
                equipe=e,
                soma=soma,
                margem=soma.margem,
                pct=pct,
                comissao=None if pct is None else centavos(soma.faturamento * pct / 100),
                estorno=descontos.get(e.id) or Estorno(),
            )
        )
    return linhas


async def pendencias_do_mes(session: AsyncSession, mes: date) -> dict[int, int]:
    """A última contagem do mês de cada equipe. Mês que ainda não fechou (a tela conta agora) e mês
    sem foto: vazio."""
    if mes >= mes_atual():
        return {}
    f = ComissaoPendencias
    linhas = await session.execute(
        select(f.equipe_id, f.total).where(f.dia >= mes, f.dia < mes_mais(mes, 1)).order_by(f.dia)
    )
    return dict(linhas.all())  # em ordem de dia: a última de cada equipe fica


async def listar(session: AsyncSession, admin: User, mes: date) -> list[dict[str, Any]]:
    """As linhas do GET /api/comissao, A–Z pelo Nome."""
    equipes = sorted(await session.scalars(select(Equipe)), key=lambda e: chave_da_equipe(e.nome))
    linhas = await calcular(session, admin, mes, equipes)
    pendencias = await pendencias_do_mes(session, mes)
    agentes = {e.fornecedor_id for e in equipes if e.fornecedor_id}
    nomes = dict(
        (
            await session.execute(
                select(FinanceiroAgente.id, FinanceiroAgente.nome).where(
                    FinanceiroAgente.id.in_(agentes)
                )
            )
        ).all()
    )
    mes_do_estorno = texto_do_mes(mes_mais(mes, -MESES_DO_ESTORNO))
    return [
        {
            "equipe_id": x.equipe.id,
            "numero": x.equipe.numero,
            "nome": x.equipe.nome,
            "fornecedor": (
                {"id": str(x.equipe.fornecedor_id), "nome": nomes.get(x.equipe.fornecedor_id)}
                if x.equipe.fornecedor_id
                else None
            ),
            "faturamento": float(x.soma.faturamento),
            "pedidos": x.soma.pedidos,
            "margem": None if x.margem is None else float(x.margem),
            "pendencias": pendencias.get(x.equipe.id),
            "pct": None if x.pct is None else float(x.pct),
            "comissao": None if x.comissao is None else float(x.comissao),
            "estorno": float(x.estorno.valor),
            "estorno_mes": mes_do_estorno,
            "a_pagar": None if x.a_pagar is None else float(x.a_pagar),
            "pago": (
                {
                    "em": x.pago.lancado_em.astimezone(financeiro_lancar.BRASILIA)
                    .date()
                    .isoformat(),
                    "conta_id": str(x.pago.financeiro_conta_id),
                }
                if x.pago
                else None
            ),
        }
        for x in linhas
    ]


# --------------------------------------------------------------------------------------- lançar
def recusa(code: str, message: str, status: int = 409, equipe: int | None = None) -> HTTPException:
    detalhe: dict[str, Any] = {"code": code, "message": message}
    if equipe is not None:
        detalhe["equipe_id"] = equipe
    return HTTPException(status, detail=detalhe)


def _mudou(nome: str, agora: Decimal, equipe: int) -> HTTPException:
    return recusa(
        "valor_mudou",
        f"O valor da {nome} mudou enquanto a janela estava aberta (agora: R$ {brl(agora)})."
        " Atualize a tela, confira e lance de novo.",
        equipe=equipe,
    )


def _conferir(x: Linha, mes: date, visto: Decimal) -> Decimal:
    """O valor a lançar, ou a recusa."""
    e = x.equipe
    if x.pago is not None:
        raise recusa(
            "ja_lancado", f"A comissão de {mes_curto(mes)} da {e.nome} já foi lançada.", equipe=e.id
        )
    if x.a_pagar is None:
        raise recusa(
            "sem_comissao",
            f"Preencha a Comissão (%) da equipe em Cadastros › Venda › Equipe ({e.nome}).",
            422,
            e.id,
        )
    if e.fornecedor_id is None:
        raise recusa(
            "sem_fornecedor",
            f"Escolha o Fornecedor da equipe em Cadastros › Venda › Equipe ({e.nome}).",
            422,
            e.id,
        )
    if x.a_pagar != visto:
        raise _mudou(e.nome, x.a_pagar, e.id)
    if not x.a_pagar:
        raise recusa("sem_valor", f"A {e.nome} não tem valor para lançar no mês.", 422, e.id)
    return x.a_pagar


async def _pedidos_do_mes(
    session: AsyncSession, mes: date, equipes: Iterable[int]
) -> dict[int, list[Row]]:
    """Os pedidos que formam o faturamento de cada equipe: a mesma consulta da aba (um por pedido e
    loja, com o maior total)."""
    b, s = BlingOrder, StoreInfo
    linhas = await session.execute(
        select(
            s.sales_team,
            s.id.label("loja"),
            b.bling_id,
            func.max(b.numero).label("numero"),
            func.coalesce(func.max(b.total), 0).label("total"),
        )
        .join(s, s.bling_store_id == b.loja)
        .where(*filtros_faturaveis(*periodo(mes)), s.sales_team.in_(list(equipes)))
        .group_by(s.sales_team, s.id, b.bling_id)
        .order_by(s.id, b.bling_id)
    )
    saida: dict[int, list[Row]] = defaultdict(list)
    for r in linhas.all():
        saida[r.sales_team].append(r)
    return saida


def _soma_dos_pedidos(pedidos: list[Row]) -> Decimal:
    """Como a aba: a soma de cada loja arredondada, e as lojas somadas."""
    por_loja: dict[UUID, Decimal] = defaultdict(Decimal)
    for r in pedidos:
        por_loja[r.loja] += r.total
    return sum((centavos(v) for v in por_loja.values()), ZERO)


async def _conferir_loja_de_outra_equipe(
    session: AsyncSession, e: Equipe, mes: date, pedidos: list[Row]
) -> None:
    """A loja que trocou de equipe leva os pedidos junto: o que já entrou na comissão deste mês de
    outra equipe não é pago de novo."""
    p, c = ComissaoPagamentoPedido, ComissaoPagamento
    dela = {(r.loja, r.bling_id) for r in pedidos}
    if not dela:
        return
    ja = await session.execute(
        select(p.loja, p.bling_id, Equipe.nome, StoreInfo.account_name)
        .join(c, c.id == p.pagamento_id)
        .join(Equipe, Equipe.id == c.equipe_id)
        .outerjoin(StoreInfo, StoreInfo.id == p.loja)
        .where(
            c.competencia == mes,
            c.equipe_id != e.id,
            c.financeiro_conta_id.is_not(None),
            p.loja.in_({loja for loja, _ in dela}),
        )
        .order_by(StoreInfo.account_name, p.bling_id)
    )
    for loja, bling_id, outra, conta in ja.all():
        if (loja, bling_id) in dela:
            raise recusa(
                "loja_de_outra_equipe",
                f"As vendas de {mes_curto(mes)} da conta {conta} já entraram na comissão da"
                f" {outra}. Para lançar com a {e.nome}, exclua primeiro a conta da {outra} em"
                " Financeiro › Contas.",
                equipe=e.id,
            )


async def _conferir_estorno_de_depois(session: AsyncSession, p: ComissaoPagamento) -> None:
    """Relançar um mês cujo estorno já foi descontado 3 meses depois cobraria a equipe duas vezes:
    os pedidos que caíram já saíram do faturamento de agora."""
    depois = await session.scalar(
        select(ComissaoPagamento).where(
            ComissaoPagamento.estorno_de_id == p.id,
            ComissaoPagamento.financeiro_conta_id.is_not(None),
            ComissaoPagamento.estorno > 0,
        )
    )
    if depois is not None:
        raise recusa(
            "estorno_ja_descontado",
            f"O estorno de {mes_curto(p.competencia)} já foi descontado em"
            f" {mes_curto(depois.competencia)}: exclua primeiro a conta de"
            f" {mes_curto(depois.competencia)} em Financeiro › Contas.",
            equipe=p.equipe_id,
        )


async def _gravar_foto(
    session: AsyncSession, x: Linha, mes: date, pedidos: list[Row], user_id: UUID
) -> ComissaoPagamento:
    foto = await session.scalar(
        select(ComissaoPagamento)
        .where(ComissaoPagamento.equipe_id == x.equipe.id, ComissaoPagamento.competencia == mes)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    p = ComissaoPagamentoPedido
    if foto is None:
        foto = ComissaoPagamento(id=uuid4(), equipe_id=x.equipe.id, competencia=mes)
        session.add(foto)
    else:
        # A conta deste mês foi excluída: a linha é aproveitada com os números de agora.
        await _conferir_estorno_de_depois(session, foto)
        await session.execute(delete(p).where(p.pagamento_id == foto.id))
        await session.execute(
            update(p).where(p.estornado_no_id == foto.id).values(estornado_no_id=None)
        )
    foto.faturamento, foto.pedidos = x.soma.faturamento, x.soma.pedidos
    foto.sobrou, foto.ads, foto.custo = x.soma.sobrou, x.soma.ads, x.soma.custo
    foto.margem, foto.pct, foto.comissao = x.margem, x.pct, x.comissao
    foto.estorno, foto.valor = x.estorno.valor, x.a_pagar
    foto.estorno_de_id = x.estorno.de.id if x.estorno.de else None
    foto.lancado_em, foto.lancado_por = datetime.now(financeiro_lancar.BRASILIA), user_id
    await session.flush()
    if pedidos:
        await session.execute(
            insert(p),
            [
                {
                    "pagamento_id": foto.id,
                    "loja": r.loja,
                    "bling_id": r.bling_id,
                    "numero": r.numero,
                    "total": centavos(r.total),
                }
                for r in pedidos
            ],
        )
    if x.estorno.ids:
        await session.execute(
            update(p).where(p.id.in_(x.estorno.ids)).values(estornado_no_id=foto.id)
        )
    return foto


def _observacao(x: Linha, mes: date) -> str:
    """Ex.: "Comissão dez/26 · Equipe 1 · faturamento R$ 1.000,00 · estorno set/26 − R$ 10,00"."""
    partes = [
        f"Comissão {mes_curto(mes)}",
        x.equipe.nome,
        f"faturamento R$ {brl(x.soma.faturamento)}",
    ]
    if x.estorno.valor:
        origem = mes_curto(mes_mais(mes, -MESES_DO_ESTORNO))
        partes.append(f"estorno {origem} − R$ {brl(x.estorno.valor)}")
    return " · ".join(partes)


async def lancar(
    session: AsyncSession,
    admin: User,
    *,
    mes: date,
    vistos: dict[int, Decimal],
    vencimento: date,
    chave: str,
    assinatura: str,
) -> list[dict[str, Any]]:
    """Uma conta a pagar por equipe de `vistos` ({equipe: o A pagar que a tela mostrou}). Qualquer
    recusa = nada gravado. A repetição do mesmo envio devolve as contas dele."""
    cadastro = set(await session.scalars(select(Equipe.id)))
    ja = {}
    for id_ in sorted(cadastro | set(vistos)):
        conta = await financeiro_lancar.conta_da_chave(session, f"{chave}:{id_}", assinatura)
        if conta is not None:
            ja[id_] = conta
    if ja:
        return [
            {"equipe_id": i, "conta_id": str(c.id), "valor": float(c.valor or 0)}
            for i, c in ja.items()
        ]
    if mes > mes_atual():
        raise recusa("mes_futuro", "Este mês ainda não começou.", 422)
    # NO KEY UPDATE: segura o % e o Fornecedor até o fim e põe dois lançamentos em fila.
    equipes = {
        e.id: e
        for e in await session.scalars(
            select(Equipe)
            .where(Equipe.id.in_(vistos))
            .order_by(Equipe.id)
            .with_for_update(key_share=True)
            .execution_options(populate_existing=True)
        )
    }
    for id_ in vistos:
        if id_ not in equipes:
            raise recusa("equipe_nao_encontrada", "Equipe não encontrada.", 404, id_)
    linhas = await calcular(session, admin, mes, [equipes[i] for i in vistos])
    valores = {x.equipe.id: _conferir(x, mes, vistos[x.equipe.id]) for x in linhas}
    pedidos = await _pedidos_do_mes(session, mes, vistos)
    contas = []
    for x in linhas:
        e, dela = x.equipe, pedidos.get(x.equipe.id, [])
        # Um pedido mudou entre a conta e a lista: a foto tem de ser a do valor lançado.
        if (_soma_dos_pedidos(dela), len(dela)) != (x.soma.faturamento, x.soma.pedidos):
            raise _mudou(e.nome, valores[e.id], e.id)
        await _conferir_loja_de_outra_equipe(session, e, mes, dela)
        foto = await _gravar_foto(session, x, mes, dela, admin.id)
        # M-1107: a Empresa pagadora da equipe, o Mês de referência = o mês da comissão e a origem
        # = a foto do mês. M-1121: sem categoria e sem centro de custo (saiu a Regra de lançamento).
        (conta,) = await financeiro_lancar.criar_conta(
            session,
            tipo="pagar",
            agente_id=e.fornecedor_id,
            parcelas=[(vencimento, valores[e.id])],
            observacao=_observacao(x, mes),
            origem=ORIGEM,
            origem_id=foto.id,
            company_id=e.company_id,
            competencia=mes,
            user_id=admin.id,
            chave=f"{chave}:{e.id}",
            assinatura=assinatura,
        )
        foto.financeiro_conta_id = conta.id
        contas.append({"equipe_id": e.id, "conta_id": str(conta.id), "valor": float(valores[e.id])})
    await session.flush()
    return contas
