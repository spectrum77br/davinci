"""Pedidos › Devolução (M-867, Prévia 154 parte A, 14/12/2026): os pedidos da aba, o estado do
Financeiro de cada um e o lançamento de UMA conta a pagar com os pedidos marcados.

O PEDIDO de cada peça da `devolutions` é o `peca_bling_id` (a janela "Devolução do pedido"); na
linha antiga, sem ele, o do espelho com o número e a data mais nova que não passa do lançamento: o
número se repete entre anos, e a devolução de hoje não herda o pedido (nem o "Finalizado") de
outro. A chave é sempre o par (número, bling_id), como na tabela `devolucao_pedido_financeiro`.

A LISTA da aba: as peças lançadas desde 01/06/2026 (Brasília) dos pedidos que estão agora em
Resolvido, Manutenção ou Problemas. A situação é a do pedido no espelho (a pior das peças desde a
M-834); nada é recalculado pelas peças aqui.

O ESTADO do Financeiro, por pedido e nesta ordem (`estado`):
1. com conta                → "lancado";
2. finalizado sem conta     → "finalizado" (as devoluções até 30/11/2026: a linha da migration 0650
                              ou a data da 1ª peça, para a que a carga não viu);
3. Resolvido                → "pode";
4. Manutenção               → "pode" só com TODA peça da Manutenção (pedido_manutencao.na_lista) com
                              Finalizado (manutencao_financeiro.finalizado_em: a que voltou ao
                              técnico não conta); senão "espera_manutencao". A linha antiga
                              finalizada continua com a condição Manutenção, então não basta olhar
                              quem está com o técnico. Nenhuma peça na Manutenção (a situação foi
                              mudada à mão): espera também;
5. Problemas                → "pode" só com o chamado da devolução CONCLUÍDO (`resolvido`); sem
                              chamado, ou só "Encerrado" pela plataforma: "espera_chamado".

O LANÇAMENTO (`lancar`): é dinheiro, um pedido nunca entra em duas contas. As travas, na ordem do
contrato com a Manutenção (financeiro_lancar): a chave da tela, o pedido (`devolucao_pecas._lock`,
os números de A a Z), as linhas; só então lê tudo de novo e confere. A chave única da tabela é a
última defesa. Tudo ou nada, com um commit só.

M-1121 (19/12/2026): saiu a aba Regra de lançamento. A conta entra sem empresa, sem categoria e sem
centro de custo (a Contas › Pagar cobra os três antes do Pago, M-1120). O valor por pedido continua
na janela Financeiro da Devolução (financeiro_regras).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import structlog
from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import is_unique_violation
from app.models import BlingOrder, Chamado, Devolution, Store, User, UserRole
from app.models.devolucao_financeiro import DevolucaoPedidoFinanceiro
from app.models.financeiro_contas import FinanceiroConta
from app.services import (
    devolucao_pecas,
    erp_acesso,
    financeiro_lancar,
    financeiro_regras,
)
from app.services import pedido_manutencao as pm
from app.services.manutencao_financeiro import finalizado_em

logger = structlog.get_logger(__name__)

BRASILIA = ZoneInfo("America/Sao_Paulo")
# A aba mostra as devoluções lançadas a partir daqui.
DESDE = datetime(2026, 6, 1, tzinfo=BRASILIA)
# O pedido com a 1ª devolução antes daqui não é pago: "Finalizado" sem conta (o CORTE da 0650).
PAGA_DESDE = datetime(2026, 12, 1, tzinfo=BRASILIA)
RESOLVIDO, MANUTENCAO, PROBLEMAS = 545902, 84677, 83960
SITUACOES = {RESOLVIDO: "Resolvido", MANUTENCAO: "Manutenção", PROBLEMAS: "Problemas"}

LANCADO, FINALIZADO, PODE = "lancado", "finalizado", "pode"
ESPERA_MANUTENCAO, ESPERA_CHAMADO = "espera_manutencao", "espera_chamado"

TABELA = "devolucao"  # a chave da regra (financeiro_regras) e a origem da conta
MAX_PEDIDOS = 1000
OBSERVACAO_MAX = financeiro_lancar.OBSERVACAO_MAX

FORA = "fora_da_lista"
# O porquê de o pedido não poder ser lançado agora: código da recusa e a frase da tela.
MOTIVOS = {
    LANCADO: ("ja_lancado", "Pedido já lançado no Financeiro."),
    FINALIZADO: ("finalizado_sem_conta", "Pedido finalizado sem conta."),
    ESPERA_MANUTENCAO: (ESPERA_MANUTENCAO, "Paga depois de finalizar a manutenção."),
    ESPERA_CHAMADO: (ESPERA_CHAMADO, "Paga depois que o chamado for encerrado."),
    FORA: (FORA, "Este pedido não está mais na Devolução: atualize a lista."),
}

Chave = tuple[str, int]  # (número do pedido, bling_id)


def _txt(v: Any) -> str:
    return str(v or "").strip()


def em_brasilia(v: datetime | None) -> str | None:
    """A data e hora em Brasília, com o fuso escrito ("2026-12-12T19:16:00-03:00")."""
    if v is None:
        return None
    if v.tzinfo is None:
        v = v.replace(tzinfo=UTC)
    return v.astimezone(BRASILIA).isoformat(timespec="seconds")


@dataclass
class Pedido:
    numero: str
    bling_id: int
    situacao: int
    numeroloja: str | None = None
    data: datetime | None = None
    store_id: UUID | None = None
    loja: str | None = None
    # O nome do cliente (`nome_destinatario`, o Cliente da aba Pedidos): só para a busca da lista.
    cliente: str | None = None
    pecas: list[Devolution] = field(default_factory=list)  # todas, da mais velha para a mais nova
    financeiro: DevolucaoPedidoFinanceiro | None = None
    chamado_concluido: bool = False

    @property
    def chave(self) -> Chave:
        return (self.numero, self.bling_id)

    @property
    def na_lista(self) -> list[Devolution]:
        return [d for d in self.pecas if d.created_at >= DESDE]

    @property
    def pedido_marketplace(self) -> str | None:
        """O nº do marketplace: o que está nas peças (o mesmo do chamado); senão, o do pedido."""
        da_peca = next((m for d in self.pecas if (m := _txt(d.pedido_marketplace))), "")
        return da_peca or _txt(self.numeroloja) or None

    @property
    def nome(self) -> str:
        """Como a tela chama o pedido: o nº do marketplace; sem ele, o número do sistema."""
        return self.pedido_marketplace or self.numero


def manutencao_terminou(pecas: Iterable[Devolution]) -> bool:
    """Toda peça da Manutenção do pedido tem Finalizado (e há pelo menos uma)."""
    na_manutencao = [d for d in pecas if pm.na_lista(d)]
    return bool(na_manutencao) and all(finalizado_em(d) is not None for d in na_manutencao)


def estado(p: Pedido) -> str:
    """PURA. O estado do Financeiro do pedido (ver o começo do arquivo)."""
    if p.financeiro is not None:
        return LANCADO if p.financeiro.financeiro_conta_id is not None else FINALIZADO
    if p.pecas and min(d.created_at for d in p.pecas) < PAGA_DESDE:
        return FINALIZADO
    if p.situacao == MANUTENCAO:
        return PODE if manutencao_terminou(p.pecas) else ESPERA_MANUTENCAO
    if p.situacao == PROBLEMAS:
        return PODE if p.chamado_concluido else ESPERA_CHAMADO
    return PODE if p.situacao == RESOLVIDO else FORA


# ------------------------------------------------------------------ a leitura


def _bling_id_da_peca() -> Any:
    """O pedido da peça, em SQL (o mesmo da carga da migration 0650)."""
    do_espelho = (
        select(BlingOrder.bling_id)
        .where(
            BlingOrder.numero == func.btrim(Devolution.pedido_bling),
            BlingOrder.bling_id.is_not(None),
            BlingOrder.data <= Devolution.created_at,
        )
        .order_by(BlingOrder.data.desc(), BlingOrder.bling_id.desc())
        .limit(1)
        .correlate(Devolution)
        .scalar_subquery()
    )
    return func.coalesce(Devolution.peca_bling_id, do_espelho)


async def ler_pedidos(
    session: AsyncSession, *, numeros: Sequence[str] | None = None, com_financeiro: bool = True
) -> dict[Chave, Pedido]:
    """Os pedidos da aba (nas 3 situações, com peça desde 01/06/2026), cada um com TODAS as peças
    dele. Sempre o mesmo tanto de consultas, com 1 ou com 2 mil pedidos. `numeros`: só estes."""
    das_pecas = select(Devolution.id, _bling_id_da_peca().label("bling_id")).where(
        func.btrim(func.coalesce(Devolution.pedido_bling, "")) != ""
    )
    if numeros is not None:
        das_pecas = das_pecas.where(func.btrim(Devolution.pedido_bling).in_(sorted(set(numeros))))
    # MATERIALIZED: o pedido de cada peça é achado uma vez só (senão o banco refaz a busca).
    ligadas = das_pecas.cte("ligadas").prefix_with("MATERIALIZED")
    # O cabeçalho do pedido (repetido em cada item do espelho): a 1ª linha dele.
    cabecalho = (
        select(
            BlingOrder.bling_id,
            BlingOrder.situacao,
            BlingOrder.numeroloja,
            BlingOrder.data,
            BlingOrder.store_id,
            BlingOrder.loja,
            # O nome do cliente de QUALQUER linha do pedido (a 1ª pode ter ficado sem ele), como na
            # tela Devoluções (routers/devolutions: max(nome_destinatario)).
            func.max(BlingOrder.nome_destinatario)
            .over(partition_by=BlingOrder.bling_id)
            .label("nome_destinatario"),
        )
        .where(BlingOrder.bling_id.in_(select(ligadas.c.bling_id)))
        .distinct(BlingOrder.bling_id)
        .order_by(BlingOrder.bling_id, BlingOrder.item_index, BlingOrder.id)
        .cte("cabecalho")
        .prefix_with("MATERIALIZED")
    )
    linhas = (
        await session.execute(
            select(Devolution, cabecalho)
            .join(ligadas, ligadas.c.id == Devolution.id)
            .join(cabecalho, cabecalho.c.bling_id == ligadas.c.bling_id)
            .where(cabecalho.c.situacao.in_([str(s) for s in SITUACOES]))
            .order_by(Devolution.created_at, Devolution.id)
            # A recusa confere a linha de agora, não a que a sessão leu antes da trava.
            .execution_options(populate_existing=True)
        )
    ).all()
    out: dict[Chave, Pedido] = {}
    for linha in linhas:
        d: Devolution = linha[0]
        chave = (_txt(d.pedido_bling), int(linha.bling_id))
        p = out.get(chave)
        if p is None:
            p = out[chave] = Pedido(
                numero=chave[0],
                bling_id=chave[1],
                situacao=int(linha.situacao),
                numeroloja=linha.numeroloja,
                data=linha.data,
                store_id=linha.store_id,
                loja=linha.loja,
                cliente=linha.nome_destinatario,
            )
        p.pecas.append(d)
    out = {k: p for k, p in out.items() if p.na_lista}
    if com_financeiro:
        await _por_o_financeiro(session, out)
    return out


async def na_cerca(session: AsyncSession, user: User, pedidos: dict[Chave, Pedido]) -> set[Chave]:
    """Os pedidos que a pessoa vê: os das lojas da equipe dela (`BlingOrder.loja`), pelo `bling_id`:
    o número se repete entre anos, e o pedido de um ano não abre o de outro. Sem equipe, todos;
    equipe sem loja cadastrada, nenhum (nunca "tudo").

    17/12/2026 (Eduardo: "tem que ser igual de antigamente. ela precisa ver todos para fazer as
    devoluções corretamente"): a tag de estoque não corta esta lista. A cerca é só a da equipe, como
    na tela Devoluções (routers/devolutions._clausula_equipe: o pedido é da equipe pela loja), mas
    aqui pelo `bling_id` do pedido da peça (lá vale o número em qualquer ano, e a conta escrita na
    linha quando o pedido não está no espelho). Na M-959 a tag cortava: a thatcher, com só `dv` (a
    tag do estoque dela), via 45 das ~3.640 peças das equipes dela, e só 16 das que ela mesma
    lançou."""
    from app.routers.estoque import _lojas_da_equipe, _na_equipe

    if user.role == UserRole.ADMIN or erp_acesso.liberado(user) or not pedidos:
        return set(pedidos)
    lojas = await _lojas_da_equipe(session, user)
    if lojas is None:
        return set(pedidos)
    dentro = set(
        (
            await session.scalars(
                select(BlingOrder.bling_id)
                .where(
                    BlingOrder.bling_id.in_({b for _n, b in pedidos}),
                    _na_equipe(BlingOrder.loja, lojas),
                )
                .distinct()
            )
        ).all()
    )
    return {chave for chave in pedidos if chave[1] in dentro}


async def lojas_dos_pedidos(
    session: AsyncSession, pedidos: Iterable[Pedido]
) -> dict[Chave, tuple[Any, str | None]]:
    """{pedido: (marketplace, apelido)} da loja do pedido; sem ela, a de mesmo id no sistema de
    origem (como na Manutenção). Uma leitura das lojas para a lista toda."""
    lojas = (
        await session.execute(
            select(Store.id, Store.bling_store_id, Store.marketplace, Store.apelido_override)
        )
    ).all()
    por_id = {x.id: (x.marketplace, x.apelido_override) for x in lojas}
    por_codigo: dict[str, UUID] = {}
    for x in lojas:
        if x.bling_store_id is not None:
            por_codigo.setdefault(str(x.bling_store_id), x.id)
    return {
        p.chave: por_id.get(p.store_id or por_codigo.get(_txt(p.loja)), (None, None))
        for p in pedidos
    }


async def _por_o_financeiro(session: AsyncSession, pedidos: dict[Chave, Pedido]) -> None:
    """A linha do Financeiro de cada pedido e, nos que estão em Problemas, o chamado."""
    if not pedidos:
        return
    linhas = (
        await session.scalars(
            select(DevolucaoPedidoFinanceiro)
            .where(DevolucaoPedidoFinanceiro.bling_id.in_({p.bling_id for p in pedidos.values()}))
            .execution_options(populate_existing=True)
        )
    ).all()
    for f in linhas:
        p = pedidos.get((f.pedido_bling, int(f.bling_id)))
        if p is not None:
            p.financeiro = f
    problemas = [p for p in pedidos.values() if p.situacao == PROBLEMAS and p.financeiro is None]
    concluidos = await _chamados_concluidos(session, problemas)
    for p in problemas:
        p.chamado_concluido = p.chave in concluidos


async def _chamados_concluidos(session: AsyncSession, pedidos: list[Pedido]) -> set[Chave]:
    """Os pedidos cujo chamado da devolução está concluído (`resolvido`). É a escolha do
    `chamados_cobranca.chamado_do_pedido` (o mesmo filtro e a mesma preferência: o teste compara as
    duas), feita para todos os pedidos numa consulta."""
    if not pedidos:
        return set()
    mkts = {m for p in pedidos if (m := p.pedido_marketplace)}
    numeros = {p.numero for p in pedidos}
    conds = [Chamado.pedido_bling.in_(sorted(numeros))]
    if mkts:
        conds.append(Chamado.pedido_marketplace.in_(sorted(mkts)))
    chamados = (
        await session.execute(
            select(
                Chamado.pedido_marketplace,
                Chamado.pedido_bling,
                Chamado.resolvido,
                Chamado.cobranca,
            )
            .where(Chamado.origem == "devolucao", or_(*conds))
            .order_by(Chamado.created_at.desc())
        )
    ).all()
    out: set[Chave] = set()
    for p in pedidos:
        mkt = p.pedido_marketplace
        do_pedido = [
            c
            for c in chamados
            if ((mkt and c.pedido_marketplace == mkt) or c.pedido_bling == p.numero)
            # O chamado achado só pelo número que é de OUTRO nº do marketplace é de outro ano.
            and not (mkt and _txt(c.pedido_marketplace) not in ("", mkt))
        ]
        if do_pedido:
            escolhido = min(do_pedido, key=lambda c: (bool(c.resolvido), c.cobranca is None))
            if escolhido.resolvido:
                out.add(p.chave)
    return out


# ------------------------------------------------------------------ a prévia e o lançamento


def recusa(motivo: str, recusados: list[tuple[Chave, str]]) -> HTTPException:
    """409 com a frase do motivo, o 1º pedido recusado (pelo nome da tela) e a lista deles."""
    code, frase = MOTIVOS[motivo]
    if recusados:
        resto = len(recusados) - 1
        frase += f" Pedido {recusados[0][1]}" + (f" e mais {resto}." if resto else ".")
    return HTTPException(
        409,
        detail={
            "code": code,
            "message": frase,
            "pedidos": [{"numero": n, "bling_id": b} for (n, b), _nome in recusados],
        },
    )


def sem_repetir(pedidos: Iterable[Chave]) -> list[Chave]:
    """Os pedidos marcados, cada um uma vez, na ordem em que vieram."""
    chaves = list(dict.fromkeys((_txt(n), int(b)) for n, b in pedidos))
    if not chaves:
        raise financeiro_lancar.recusa(
            "sem_pedidos", "Marque os pedidos na coluna Financeiro.", 422
        )
    if len(chaves) > MAX_PEDIDOS:
        raise financeiro_lancar.recusa(
            "pedidos_demais", f"Marque até {MAX_PEDIDOS} pedidos por vez.", 422
        )
    return chaves


async def conferir(session: AsyncSession, chaves: list[Chave]) -> list[Pedido]:
    """Os pedidos marcados, na ordem, todos liberados AGORA; um que não pode recusa tudo (409)."""
    lidos = await ler_pedidos(session, numeros=[n for n, _b in chaves])
    recusados: dict[str, list[tuple[Chave, str]]] = {}
    for chave in chaves:
        p = lidos.get(chave)
        motivo = estado(p) if p is not None else FORA
        if motivo != PODE:
            recusados.setdefault(motivo, []).append((chave, p.nome if p else chave[0]))
    for motivo in MOTIVOS:
        if motivo in recusados:
            raise recusa(motivo, recusados[motivo])
    return [lidos[c] for c in chaves]


def descricao_do_pedido(nomes: Iterable[str | None]) -> str | None:
    """As descrições das peças numa linha: "Mala M · 5x Mala P" (sem repetir)."""
    vezes: dict[str, int] = {}
    for nome in nomes:
        if t := _txt(nome):
            vezes[t] = vezes.get(t, 0) + 1
    return " · ".join(f"{n}x {t}" if n > 1 else t for t, n in vezes.items()) or None


async def previa(session: AsyncSession, pedidos: Iterable[Chave]) -> dict[str, Any]:
    """As linhas da janela (uma por pedido) e o total, sem gravar nada."""
    from app.services.sku_tag_envio import tags_de_envio

    prontos = await conferir(session, sem_repetir(pedidos))
    regra = await financeiro_regras.ler(session, TABELA)
    estoque = await pm.ler_estoque()
    tags = await tags_de_envio(session)
    valor: Decimal = regra["valor_pedido"]
    return {
        "linhas": [
            {
                "numero": p.numero,
                "bling_id": p.bling_id,
                "pedido": p.nome,
                "pecas": len(p.pecas),
                "descricao": descricao_do_pedido(
                    pm.descricao_do_estoque(d.sku, estoque, tags) or d.produtos or d.sku
                    for d in p.pecas
                ),
                "data": em_brasilia(p.pecas[0].created_at),
                "valor": float(valor),
            }
            for p in prontos
        ],
        "total": float(valor * len(prontos)),
        "centro_custo": None,
        "regra": financeiro_regras.para_tela(regra),
    }


def observacao_da_conta(pedidos: Sequence[Pedido]) -> str:
    """ "Devolução · 2 pedidos · 2000…, 2611…", dentro do que cabe na conta: os que não couberem
    viram "e mais N"."""
    n = len(pedidos)
    texto = f"Devolução · {n} {'pedido' if n == 1 else 'pedidos'} · "
    cabe = OBSERVACAO_MAX - len(texto) - len(" e mais 1000")
    nomes: list[str] = []
    usado = 0
    for p in pedidos:
        usado += len(p.nome) + 2
        if usado > cabe:
            break
        nomes.append(p.nome)
    resto = n - len(nomes)
    return texto + ", ".join(nomes) + (f" e mais {resto}" if resto else "")


async def _resposta(session: AsyncSession, conta: FinanceiroConta) -> dict[str, Any]:
    """O 201 do lançar, lido do que ficou gravado (o reenvio da mesma chave dá o mesmo)."""
    em, total, n = (
        await session.execute(
            select(
                func.min(DevolucaoPedidoFinanceiro.lancado_em),
                func.sum(DevolucaoPedidoFinanceiro.valor),
                func.count(),
            ).where(DevolucaoPedidoFinanceiro.financeiro_conta_id == conta.id)
        )
    ).one()
    if not n:  # o reenvio chegou no instante em que a conta era excluída
        raise financeiro_lancar.recusa(
            "conta_excluida", "A conta deste lançamento foi excluída: atualize a lista."
        )
    return {
        "conta_id": str(conta.id),
        "lancado_em": em_brasilia(em),
        "total": float(total or 0),
        "linhas": int(n),
    }


async def lancar(
    session: AsyncSession,
    *,
    pedidos: Iterable[Chave],
    agente_id: UUID,
    vencimento: date,
    total: Decimal | None,
    user: User,
    chave: str,
) -> dict[str, Any]:
    """UMA conta a pagar com todos os pedidos (pedidos × valor por pedido). Faz o commit; recusa
    ou erro = quem chama dá rollback, nada gravado."""
    chaves = sem_repetir(pedidos)
    user_id = user.id
    assinatura = financeiro_lancar.assinatura(
        TABELA,
        {
            "pedidos": sorted([n, b] for n, b in chaves),
            "agente_id": str(agente_id),
            "vencimento": vencimento.isoformat(),
        },
    )
    ja = await financeiro_lancar.conta_da_chave(session, chave, assinatura)
    if ja is not None:
        return await _resposta(session, ja)
    numeros = sorted({n for n, _b in chaves})
    for numero in numeros:
        await devolucao_pecas._lock(session, numero)
    await session.execute(
        select(Devolution.id)
        .where(func.btrim(Devolution.pedido_bling).in_(numeros))
        .order_by(Devolution.id)
        .with_for_update()
    )
    prontos = await conferir(session, chaves)
    valor: Decimal = (await financeiro_regras.ler(session, TABELA))["valor_pedido"]
    soma = valor * len(prontos)
    financeiro_lancar.conferir_total(total, soma)
    # M-1107: pela porta única. M-1121: sem empresa, categoria e centro de custo (saiu a Regra de
    # lançamento; a Contas › Pagar cobra antes do Pago).
    (conta,) = await financeiro_lancar.criar_conta(
        session,
        tipo="pagar",
        agente_id=agente_id,
        parcelas=[(vencimento, soma)],
        observacao=observacao_da_conta(prontos),
        origem=TABELA,
        user_id=user_id,
        chave=chave,
        assinatura=assinatura,
    )
    agora = datetime.now(UTC)
    session.add_all(
        DevolucaoPedidoFinanceiro(
            pedido_bling=p.numero,
            bling_id=p.bling_id,
            financeiro_conta_id=conta.id,
            lancado_em=agora,
            lancado_por=user_id,
            valor=valor,
            pecas=len(p.pecas),
        )
        for p in prontos
    )
    try:
        await session.flush()
    except IntegrityError as e:
        if not is_unique_violation(e):
            raise
        # A chave única da tabela: um deles entrou por outro caminho, sem a trava. Sem dizer qual
        # (a sessão com erro não lê mais nada): a tela relê a lista e mostra.
        raise recusa(LANCADO, []) from e
    resposta = await _resposta(session, conta)
    await session.commit()
    logger.info(
        "devolucao_financeiro.lancado",
        conta=str(conta.id),
        pedidos=len(prontos),
        total=str(soma),
        user=str(user_id),
    )
    return resposta
