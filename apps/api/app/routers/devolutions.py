import re
from datetime import UTC, date, datetime, time, timedelta
from io import BytesIO
from typing import Annotated, Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

import httpx
import structlog
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import Response, StreamingResponse
from openpyxl import Workbook
from sqlalchemy import Text, and_, cast, desc, false, func, null, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.deps.auth import require_permission
from app.deps.team_scope import TeamScope, clausula_conta, conta_no_escopo, resolve_team_scope
from app.models import (
    BlingOrder,
    Chamado,
    ChamadoMensagem,
    DevolucaoAnexo,
    DevolucaoRastreio,
    Devolution,
    EstoquePedidoVideo,
    Product,
    Refund,
    SituacaoBling,
    User,
    UserRole,
)
from app.schemas.devolutions import (
    AcompanhamentoItemOut,
    AcompanhamentoOut,
    AcompanhamentoRastreioOut,
    AcompanhamentoRastreioPatch,
    AcompanhamentoVideoOut,
    AcompanhamentoVideoSolicitarIn,
    BlingStockResultOut,
    DevolucaoAnexoOut,
    DevolutionCreate,
    DevolutionLookupOut,
    DevolutionOut,
    DevolutionPage,
    DevolutionPatch,
    DevolutionProductOut,
    EstoqueJaEntrouIn,
    EstoqueTentarDeNovoIn,
    SituacaoBlingOut,
    SituacaoBlingPatch,
    SituacaoBlingResult,
    SituacoesBlingOut,
    SkuSuffixesOut,
    SkuSuffixVariant,
    StockCorrectionIn,
)
from app.services import (
    chamados_devolucao,
    devolucao_erp,
    devolucao_exclusao,
    devolucao_mensagem_comprador,
    devolucao_prazo_acompanhamento,
    devolucao_produto_novo,
    espelho_situacao,
    produto_condicao,
)
from app.services import devolucao_painel as painel_contas
from app.services.devolution_delete import (
    EstoqueConferindoError,
    EstornoFalhouError,
    EstornoSemConfirmacaoError,
    FinalizadaNaManutencaoError,
    LancadaNoFinanceiroError,
    como_finalizou,
    excluir_lancamento,
    finalizada_na_manutencao,
    lancada_no_financeiro,
)
from app.services.devolution_stock_return import (
    _STOCK_TRIGGER_CONDICOES,
    _SUFFIX_TAGS,
    ACAO_FALTAM_CAMPOS,
    CONFERIR_JANELA,
    ERRO_BLING_FORA,
    ESTOQUE_CONFERINDO,
    ESTOQUE_FALHOU,
    ESTOQUE_PENDENTES,
    ESTOQUE_SEM_CONFIRMACAO,
    MSG_BLING_FORA,
    BlingSemRespostaError,
    _get_bling_client,
    _local_bling_product_id,
    _obs,
    _order_situacao_target,
    _pendente_do_backfill,
    _sku_base,
    _sku_tag,
    apply_order_situacao,
    codigo_criado,
    cria_codigo_sem_escolha,
    estorno_pendente,
    limpar_status_estoque,
    marcar_estorno_incerto,
    mudar_situacao_com_desvio,
    previa_codigo_novo,
    registrar_estorno_conferido,
    registrar_ja_entrou,
    registrar_resultado_estoque,
    return_product_to_bling_stock,
    reverse_stock_movement,
    sku_e_condicao_efetivos,
    status_estoque,
)
from app.services.excluir_varios import MOTIVO_FALHA, LoteIn, motivo_de, responder_lote
from app.services.link_mega import erro_link_mega
from app.services.margem_audit import record_margem_audit
from app.services.quem_fez import nome_do_usuario
from app.services.sku_tags import sql_clause_for_tag, z_do_centro

logger = structlog.get_logger()
router = APIRouter(prefix="/api/devolutions", tags=["devolutions"])

# Sucata (10/09) segue o padrão do Extraviado: reembolso automático com
# prejuízo = custo do produto, link de abertura obrigatório, não mexe no
# estoque e patcha a situação do pedido já no add — só que pra PERDIMENTO
# (83956), não pra Extraviado (services/devolution_stock_return).
_REFUND_CONDICOES = devolucao_exclusao.REFUND_CONDICOES
# Condições cujo reembolso automático é DESFEITO quando a linha sai delas (o
# produto apareceu / voltou inteiro). Manutenção fica de fora: o refund dela
# acompanha o custo do reparo, que continua valendo depois do conserto.
_REFUND_REVERSIVEIS = {"Extraviado", "Sucata"}
# Campos que decidem a entrada no estoque — travados enquanto o Bling confere.
_CAMPOS_DO_ESTOQUE = (
    "condicao_produto",
    "devolver_estoque",
    "estoque_destino_sku",
    "estoque_nova_tag",
    "estoque_novo_campos",  # M-596: as respostas da janela "Criar novo"
    "estoque_suffix",
    "troca_condicao",
    "manutencao_destino",
    "quantidade",
    "sku",
)
# O que define o nome e a Condição do código que a devolução cria.
_PECA_E_CONDICAO = (
    "sku",
    "condicao_produto",
    "troca_condicao",
    "manutencao_destino",
)
_ESTOQUE_STATUS_TEXTO = {
    "ok": "Entrou",
    "falhou": "NÃO entrou",
    "conferindo": "Conferindo",
    "sem_confirmacao": "Não confirmada",
}
_MSG_SEM_CONFIRMACAO = (
    "A entrada deste item no Bling não foi confirmada. Confira o extrato do SKU "
    "e use \"Já entrou\" ou \"Tentar de novo\" na linha antes de mudar o estoque."
)
_MSG_CONFERINDO = (
    "O DaVinci ainda está conferindo no Bling se a entrada deste item entrou "
    "(até 10 min). Espere a conferência antes de mudar o estoque desta linha."
)
# M-695 (10/12/2026): o lançamento finalizado pela janela "Finalizar manutenção" do Pedidos.
_MSG_MANUTENCAO_FINALIZADA = (
    "Este lançamento foi finalizado na subaba Manutenção do Pedidos: a condição, o destino e a "
    "entrada no estoque não mudam mais por aqui. Atualize a tela."
)
SAO_PAULO = ZoneInfo("America/Sao_Paulo")
# M-1040 (17/12/2026, aprovado pelo dono): o SKU não se troca mais na devolução (o envio tem
# vídeos). A condição "Trocado" não se lança mais; as linhas antigas ficam como estão.
_MSG_TROCA_ACABOU = "A troca de código na devolução acabou."


def _recusar_trocado(condicao: str | None) -> None:
    """422 para condição NOVA "Trocado" (lançamento, correção de estoque e PATCH que muda a
    condição para ela)."""
    if (condicao or "").strip() == "Trocado":
        raise HTTPException(
            422, detail={"code": "troca_encerrada", "message": _MSG_TROCA_ACABOU}
        )


def _custo_e_tecnico_preenchidos(row: Devolution) -> bool:
    """Custo de manutenção (> 0) E técnico preenchidos → a devolução vai direto
    pro reembolso (Eduardo 03/09: "quando for preenchido custo e tecnico ja vai
    direto para reebolso"). Só LIGA o checkbox — nunca desliga."""
    return bool(row.custo_manutencao) and bool((row.tecnico or "").strip())


def _maybe_create_refund(session: AsyncSession, row: Devolution, condicao: str) -> None:
    prejuizo = (
        row.custo_produto or 0
        if condicao in ("Extraviado", "Sucata")
        else row.custo_manutencao or 0
    )
    refund = Refund(
        data=row.data,
        pedido_bling=row.pedido_bling,
        pedido_marketplace=row.pedido_marketplace,
        conta=row.conta,
        tipo=condicao,
        prejuizo=prejuizo,
        reembolso=0,
    )
    session.add(refund)
    logger.info("refund_auto_created", pedido_bling=row.pedido_bling, tipo=condicao)


async def _desfazer_refund_auto(
    session: AsyncSession, row: Devolution, condicao_anterior: str, actor_id: UUID
) -> str | None:
    """Ao SAIR de Extraviado/Sucata (Eduardo 15/09, caso 293843: lançado
    Extraviado, o pacote chegou e virou Novo) o reembolso automático daquela
    condição — prejuízo = custo do produto — perde o sentido: apaga se ninguém
    mexeu nele (reembolso 0, não conferido); se mexeram, mantém e avisa no
    sino pra revisar. A regra é a MESMA da exclusão do lançamento
    (services/devolucao_exclusao, caso 300978). Devolve "apagado" | "mantido" |
    None (não achou). NÃO commita."""
    r = await devolucao_exclusao.desfazer_refund_auto(
        session, row, condicao_anterior, actor_id, exclusao=False
    )
    return r["acao"] if r is not None else None


async def _sync_manutencao_to_refund(
    session: AsyncSession, row: Devolution, delta: float
) -> None:
    """Aplica a variação do custo_manutencao da devolução no `reembolso` do refund de
    Manutenção correspondente — mesmo pedido + conta. O custo de manutenção é sempre
    um DÉBITO: entra negativo no reembolso (custo 30 -> reembolso -= 30), somando ao
    valor já existente (ex.: -10 + (-30) = -40). Trabalha por delta (`novo - anterior`),
    então reedições do custo só movem o reembolso pela diferença (não contam duas vezes).
    """
    if not delta:
        return
    conds = [
        Refund.tipo == "Manutenção",
        func.btrim(Refund.conta) == (row.conta or "").strip(),
    ]
    if row.pedido_bling:
        conds.append(Refund.pedido_bling == row.pedido_bling)
    elif row.pedido_marketplace:
        conds.append(Refund.pedido_marketplace == row.pedido_marketplace)
    else:
        return  # sem pedido não há como casar o refund
    # O refund DESTA linha (26/10, caso 300978): kit com duas linhas em
    # Manutenção levava o delta de uma para o refund da outra (o mais recente
    # do pedido) e, na exclusão, nenhum batia mais com o seu custo. Casa pelo
    # vínculo exato / custo de ANTES da mudança; sem achar (refund à mão ou
    # antigo), cai no mais recente do pedido, como sempre.
    achado = await devolucao_exclusao.achar_refund_auto(
        session, row, "Manutenção", custo=float(row.custo_manutencao or 0) - delta
    )
    refund = achado.refund if achado.duvida is None else None
    if refund is None:
        refund = (
            (
                await session.execute(
                    select(Refund).where(*conds).order_by(desc(Refund.created_at))
                )
            )
            .scalars()
            .first()
        )
    if refund is None:
        return
    refund.reembolso = (refund.reembolso or 0) - delta
    refund.reembolso_at = datetime.now(UTC)  # "Reembolso em" na tela de Reembolso
    logger.info(
        "refund_reembolso_synced",
        refund_id=str(refund.id),
        delta=delta,
        reembolso=refund.reembolso,
    )


settings = get_settings()
SCHEMA = settings.database_schema


def _search_clause(search: str):
    q = f"%{search}%"
    return or_(
        Devolution.pedido_bling.ilike(q),
        Devolution.pedido_marketplace.ilike(q),
        Devolution.conta.ilike(q),
        Devolution.sku.ilike(q),
        Devolution.tag.ilike(q),
        Devolution.produtos.ilike(q),
        Devolution.condicao_produto.ilike(q),
        Devolution.motivo_devolucao.ilike(q),
        Devolution.tecnico.ilike(q),
        Devolution.observacao.ilike(q),
    )


def _build_where(
    search: str | None,
    reembolso: bool | None,
    tag: str | None,
    data_inicio: date | None,
    data_fim: date | None,
    condicao: str | None,
    manutencao: bool | None = None,
    prazo_dias: int | None = None,
    prazo_vencido: bool | None = None,
    tag_destino: str | None = None,
) -> list:
    where = []
    if search and search.strip():
        where.append(_search_clause(search.strip()))
    if reembolso is not None:
        where.append(Devolution.reembolso.is_(reembolso))
    if manutencao:
        where.append(Devolution.manutencao.is_(True))
    if tag and tag.strip() and tag.strip().lower() != "all":
        where.append(Devolution.tag == tag.strip().lower().lstrip("."))
    # Tag destino (Vinicius 13/10): `tag` é a do SKU vendido; o item pode voltar
    # ao estoque em outra (saiu .sp, entrou .sa). Destino = tag do SKU em que o
    # Bling recebeu a entrada (`estoque_mov_sku`), pela regra do Controle de
    # Estoque. Estornado não conta — o item saiu de novo do estoque.
    if tag_destino and tag_destino.strip() and tag_destino.strip().lower() != "all":
        where.append(Devolution.estoque_mov_sku.is_not(None))
        where.append(Devolution.estoque_mov_revertido_at.is_(None))
        where.append(
            sql_clause_for_tag(
                Devolution.estoque_mov_sku, tag_destino.strip().lower().lstrip(".")
            )
        )
    if condicao and condicao.strip() and condicao.strip().lower() != "all":
        where.append(Devolution.condicao_produto == condicao.strip())
    # Prazo de manutenção (só linhas com prazo setado = condição Manutenção):
    #   prazo_vencido → só as JÁ vencidas (prazo no passado);
    #   prazo_dias    → vencendo em até N dias (7/15/30), incluindo as vencidas.
    if prazo_vencido:
        where.append(Devolution.prazo.is_not(None))
        where.append(Devolution.prazo < datetime.now(UTC))
    elif prazo_dias is not None and prazo_dias > 0:
        limite = datetime.now(UTC) + timedelta(days=prazo_dias)
        where.append(Devolution.prazo.is_not(None))
        where.append(Devolution.prazo <= limite)
    # "Data de devolução" = quando o registro entrou no sistema (created_at).
    # Período inclusivo: [data_inicio 00:00, data_fim 23:59:59] no fuso de SP.
    if data_inicio is not None:
        start = datetime.combine(data_inicio, time.min, tzinfo=SAO_PAULO)
        where.append(Devolution.created_at >= start.astimezone(UTC))
    if data_fim is not None:
        end = datetime.combine(data_fim, time.min, tzinfo=SAO_PAULO) + timedelta(days=1)
        where.append(Devolution.created_at < end.astimezone(UTC))
    return where


# ── Equipe de vendas (Eduardo, 30/10/2026) ──────────────────────────────
# Três equipes — 101 Londres, 102 Israel, 103 Marrocos — e quem é de uma
# equipe só enxerga as devoluções das lojas dela, em tudo da tela: abas
# Lançamentos, Acompanhamento e Fraude, cards, exportação e a busca do pedido
# para lançar. Mexer (salvar, excluir, estoque, anexo, vídeo, situação) no que
# é de outra equipe: 403 `pedido_de_outra_equipe`, o código do Controle de
# Estoque. Admin e quem não tem equipe: nada muda. A tag de estoque não entra
# aqui; equipe sem loja cadastrada não vê nada (nunca "tudo").
#
# A LINHA de devolução é da equipe pelo pedido (`bling_orders.loja` do número
# entre as lojas da equipe) OU pela conta escrita nela — o apelido da loja
# que a busca do pedido copia ("Shopee ATV", "ML Jlas 2", "TikTok Mini") — na
# régua plataforma + nome de `team_scope.clausula_conta`, a mesma da Logística
# e do Reembolso ("Shopee Inova" é da Marrocos, "ML Inova" da Israel). O
# PEDIDO do Bling (Acompanhamento/Fraude, busca do pedido, atualizar
# clientes) é da equipe pela loja, como no Controle de Estoque.

# `devolutions` não tem coluna de plataforma: ela vem na frente da conta
# ("Shopee ATV") ou não vem, e `clausula_conta` cobre os dois casos.
_SEM_PLATAFORMA = cast(null(), Text)


def _erro_outra_equipe(pedido: str | None = None, message: str | None = None) -> HTTPException:
    """403 de quem mexe no que é de loja de outra equipe, com a frase pronta
    para a tela (ela mostra `message`). Por id de linha, o número do pedido
    não volta: quem não vê a linha não fica sabendo de que pedido ela é."""
    detail: dict = {"code": "pedido_de_outra_equipe"}
    if pedido:
        detail["pedidos"] = [pedido]
    detail["message"] = message or (
        f"O pedido {pedido} é de uma loja de outra equipe de vendas."
        if pedido
        else "Esta devolução é de uma loja de outra equipe de vendas."
    )
    return HTTPException(403, detail=detail)


def _erro_conta_fora_da_equipe(conta: str | None, pedido: str | None = None) -> HTTPException:
    return _erro_outra_equipe(
        pedido,
        f"A conta {(conta or '').strip() or '(vazia)'} não é de uma loja da sua equipe "
        "de vendas.",
    )


def _lojas_da_equipe(scope: TeamScope) -> set[str] | None:
    """Lojas do Bling (`BlingOrder.loja`) que a pessoa enxerga. None = sem
    cerca; vazio = equipe sem loja cadastrada (não vê pedido nenhum)."""
    return None if scope.unrestricted else set(scope.bling_store_ids)


def _cerca_loja(coluna, lojas: set[str] | None):
    """WHERE da cerca de equipe numa coluna de loja; None = sem cerca."""
    if lojas is None:
        return None
    if not lojas:
        return false()
    return coluna.in_(sorted(lojas))


def _clausula_equipe(scope: TeamScope):
    """WHERE da equipe numa consulta de `Devolution` (lista, cards,
    exportação, linha única); None = irrestrito. Sem chave = zera."""
    if scope.unrestricted:
        return None
    ors = []
    if scope.bling_store_ids:
        # EXISTS correlacionado (índice do número), não IN (todos os números
        # das lojas da equipe): o espelho tem anos de pedidos, a tabela de
        # devoluções é pequena.
        ors.append(
            select(BlingOrder.id)
            .where(
                BlingOrder.numero == Devolution.pedido_bling,
                BlingOrder.loja.in_(sorted(scope.bling_store_ids)),
            )
            .correlate(Devolution)
            .exists()
        )
    pela_conta = clausula_conta(scope, _SEM_PLATAFORMA, Devolution.conta)
    if pela_conta is not None:
        # A conta só decide quando o pedido não está no espelho: lá manda a
        # loja (a régua do lançamento), senão uma conta trocada na linha a
        # levaria para outra equipe.
        no_espelho = (
            select(BlingOrder.id)
            .where(BlingOrder.numero == Devolution.pedido_bling, BlingOrder.loja.isnot(None))
            .correlate(Devolution)
            .exists()
        )
        ors.append(and_(pela_conta, ~no_espelho))
    return or_(*ors) if ors else false()


async def _exigir_devolucao_da_equipe(
    session: AsyncSession, scope: TeamScope, devolution_id: UUID
) -> None:
    """403 se a linha não é da equipe. Roda a MESMA cláusula da lista no
    banco: o que a pessoa vê é o que ela mexe, e nada além. Vem antes de
    qualquer outra trava (409 de estoque etc.), que contaria como a linha está."""
    clausula = _clausula_equipe(scope)
    if clausula is None:
        return
    da_equipe = (
        await session.execute(
            select(Devolution.id).where(Devolution.id == devolution_id, clausula)
        )
    ).first()
    if da_equipe is None:
        raise _erro_outra_equipe()


async def _lojas_do_pedido(session: AsyncSession, pedido: str) -> set[str]:
    """Lojas do Bling dos itens do pedido no espelho (vazio = fora dele)."""
    lojas = (
        await session.execute(
            select(BlingOrder.loja).where(BlingOrder.numero == pedido).distinct()
        )
    ).scalars()
    return {loja for loja in lojas if loja}


async def _pedido_da_equipe(session: AsyncSession, scope: TeamScope, pedido: str) -> bool:
    """O pedido é da equipe: no espelho do Bling, algum item dele é de loja
    da equipe; fora do espelho, há devolução dele lançada na conta da equipe
    (a régua da aba Lançamentos, de onde também se muda a situação)."""
    if scope.unrestricted:
        return True
    lojas_do_pedido = await _lojas_do_pedido(session, pedido)
    if lojas_do_pedido:
        return bool(lojas_do_pedido & scope.bling_store_ids)
    pela_conta = clausula_conta(scope, _SEM_PLATAFORMA, Devolution.conta)
    if pela_conta is None:
        return False
    lancada = (
        await session.execute(
            select(Devolution.id).where(Devolution.pedido_bling == pedido, pela_conta).limit(1)
        )
    ).first()
    return lancada is not None


async def _exigir_pedido_da_equipe(session: AsyncSession, scope: TeamScope, pedido: str) -> None:
    """403 `pedido_de_outra_equipe` (com o pedido) se ele não é da equipe.
    Pedido que nem está no espelho, sem devolução da equipe, também barra:
    não dá pra provar que é dela. Roda antes do 404, pra não contar o que
    existe em outra equipe."""
    if not await _pedido_da_equipe(session, scope, pedido):
        raise _erro_outra_equipe(pedido)


async def _exigir_lancamento_da_equipe(
    session: AsyncSession, scope: TeamScope, pedido: str | None, conta: str | None
) -> None:
    """Lançar devolução de pedido de outra equipe (ou levar uma linha para
    ele, trocando pedido/conta): 403. Pedido no espelho do Bling: manda a
    loja dele — a conta digitada não basta, senão bastaria escrever a conta
    da própria equipe. Pedido fora do espelho, ou sem pedido: manda a conta,
    na régua da lista (a linha nasce visível para quem a lançou)."""
    if scope.unrestricted:
        return
    pedido = (pedido or "").strip()
    if pedido:
        lojas_do_pedido = await _lojas_do_pedido(session, pedido)
        if lojas_do_pedido:
            if lojas_do_pedido & scope.bling_store_ids:
                return
            raise _erro_outra_equipe(pedido)
    if not conta_no_escopo(scope, None, conta):
        raise _erro_conta_fora_da_equipe(conta, pedido or None)


def _cliente_scalar_subquery():
    """Nome do cliente mora em bling_orders (nome_destinatario), não em
    devolutions — subquery correlacionada pelo número do pedido (grão de
    bling_orders é ITEM: MAX colapsa e ignora NULLs)."""
    return (
        select(func.max(BlingOrder.nome_destinatario))
        .where(BlingOrder.numero == Devolution.pedido_bling)
        .correlate(Devolution)
        .scalar_subquery()
    )


async def _situacoes_por_pedido(
    session: AsyncSession, numeros: set[str | None]
) -> dict[str, tuple[int | None, str | None]]:
    """Situação ATUAL de cada pedido no espelho bling_orders (`numero` se repete
    entre anos: vale o pedido mais recente) + nome do catálogo — coluna
    "Status Bling" da aba Lançamentos. {numero: (id, nome)}."""
    alvo = sorted({(n or "").strip() for n in numeros if (n or "").strip()})
    if not alvo:
        return {}
    rows = (
        await session.execute(
            select(BlingOrder.numero, BlingOrder.situacao, BlingOrder.data)
            .where(BlingOrder.numero.in_(alvo))
            .order_by(BlingOrder.numero, BlingOrder.data.desc().nullslast())
        )
    ).all()
    por_pedido: dict[str, str | None] = {}
    for numero, situacao, _data in rows:
        por_pedido.setdefault(numero, situacao)  # primeiro = mais recente
    ids = {int(v) for v in por_pedido.values() if v and str(v).isdigit()}
    nomes: dict[int, str] = {}
    if ids:
        nomes = {
            int(i): n
            for i, n in (
                await session.execute(
                    select(SituacaoBling.id, SituacaoBling.nome).where(SituacaoBling.id.in_(ids))
                )
            ).all()
        }
    out: dict[str, tuple[int | None, str | None]] = {}
    for numero, situacao in por_pedido.items():
        sid = int(situacao) if situacao and str(situacao).isdigit() else None
        out[numero] = (sid, nomes.get(sid) if sid is not None else None)
    return out


def _aplica_situacao(out: DevolutionOut, sit: tuple[int | None, str | None] | None) -> None:
    if sit is not None:
        out.situacao_bling_id, out.situacao_bling_nome = sit


async def _chamados_por_pedido(
    session: AsyncSession, numeros: set[str | None]
) -> dict[str, Chamado]:
    """Chamado MAIS RECENTE de cada pedido Bling (qualquer origem) — alimenta a
    coluna "Chamado" da lista/exportação. Uma query em lote pra página toda."""
    limpos = {n.strip() for n in numeros if n and n.strip()}
    if not limpos:
        return {}
    rows = (
        (
            await session.execute(
                select(Chamado)
                .where(Chamado.pedido_bling.in_(list(limpos)))
                .order_by(Chamado.pedido_bling, desc(Chamado.created_at))
            )
        )
        .scalars()
        .all()
    )
    out: dict[str, Chamado] = {}
    for ch in rows:
        out.setdefault(ch.pedido_bling, ch)
    return out


async def _aberturas_por_chamado(
    session: AsyncSession, chamados: dict[str, Chamado]
) -> dict[UUID, ChamadoMensagem]:
    """Mensagem `abertura` (chamado automático no ML) mais recente de cada
    chamado da página — alimenta o status "ML" da coluna Chamado."""
    ids = [ch.id for ch in chamados.values()]
    if not ids:
        return {}
    rows = (
        (
            await session.execute(
                select(ChamadoMensagem)
                .where(
                    ChamadoMensagem.chamado_id.in_(ids),
                    ChamadoMensagem.tipo == chamados_devolucao.TIPO_ABERTURA,
                )
                .order_by(ChamadoMensagem.chamado_id, desc(ChamadoMensagem.created_at))
            )
        )
        .scalars()
        .all()
    )
    out: dict[UUID, ChamadoMensagem] = {}
    for m in rows:
        out.setdefault(m.chamado_id, m)
    return out


async def _anexos_por_devolucao(
    session: AsyncSession, ids: list[UUID]
) -> dict[UUID, list[DevolucaoAnexoOut]]:
    """Metadados dos anexos (sem o blob) das linhas da página."""
    if not ids:
        return {}
    rows = (
        await session.execute(
            select(
                DevolucaoAnexo.id,
                DevolucaoAnexo.devolution_id,
                DevolucaoAnexo.filename,
                DevolucaoAnexo.content_type,
                DevolucaoAnexo.size_bytes,
                DevolucaoAnexo.ml_file_name,
                DevolucaoAnexo.created_at,
            )
            .where(DevolucaoAnexo.devolution_id.in_(ids))
            .order_by(DevolucaoAnexo.created_at)
        )
    ).all()
    out: dict[UUID, list[DevolucaoAnexoOut]] = {}
    for r in rows:
        out.setdefault(r.devolution_id, []).append(
            DevolucaoAnexoOut(
                id=r.id,
                filename=r.filename,
                content_type=r.content_type,
                size_bytes=r.size_bytes,
                ml_file_name=r.ml_file_name,
                created_at=r.created_at,
            )
        )
    return out


def _aplica_chamado(
    out: DevolutionOut, ch: Chamado | None, abertura: ChamadoMensagem | None = None
) -> DevolutionOut:
    if ch is None:
        return out
    out.tem_chamado = True
    out.chamado_numero = ch.chamado
    out.chamado_resolvido = ch.resolvido
    out.chamado_plataforma = chamados_devolucao.plataforma_de(ch.plataforma)
    if abertura is not None:
        out.chamado_ml_status = abertura.status
        # `enviada` esconde erro de tentativas antigas — exceto a marca de
        # "retirar a contestação no painel" (chamado encerrado pelo motivo).
        mostra_erro = (
            abertura.status != "enviada"
            or abertura.erro == chamados_devolucao.ERRO_RETIRAR_CONTESTACAO
        )
        out.chamado_ml_erro = abertura.erro if mostra_erro else None
        out.chamado_enviada_at = abertura.enviada_at if abertura.status == "enviada" else None
    return out


def _aplica_senha(out: DevolutionOut, linha) -> None:
    """Estado da mensagem ao comprador (pedido da senha) na linha da tela."""
    if linha is None:
        return
    out.senha_status = linha.status
    out.senha_enviada_at = linha.enviada_at
    out.senha_erro = linha.erro


async def _completar_out(
    session: AsyncSession, row: Devolution, out: DevolutionOut
) -> DevolutionOut:
    """Chamado (+ status da abertura no ML) e anexos de UMA linha — pras
    respostas de create/patch/anexo, que o front usa pra trocar a linha."""
    chamados = await _chamados_por_pedido(session, {row.pedido_bling})
    ch = chamados.get((row.pedido_bling or "").strip())
    if ch is None:
        ch = await chamados_devolucao.chamados_svc.chamado_da_devolucao(session, row)
        if ch is not None:
            chamados = {ch.pedido_bling or "": ch}
    aberturas = await _aberturas_por_chamado(session, chamados) if ch is not None else {}
    _aplica_chamado(out, ch, aberturas.get(ch.id) if ch is not None else None)
    out.anexos = (await _anexos_por_devolucao(session, [row.id])).get(row.id, [])
    _aplica_situacao(
        out, (await _situacoes_por_pedido(session, {row.pedido_bling})).get((row.pedido_bling or "").strip())
    )
    _aplica_senha(
        out,
        (await devolucao_mensagem_comprador.por_pedidos(session, {row.pedido_bling})).get(
            ((row.pedido_bling or "").strip(), row.conta or "")
        ),
    )
    return out


async def _chamado_devolucao_apos_commit(
    session: AsyncSession, row: Devolution
) -> None:
    """Motivo que pede chamado → registra na aba e, se for ML, dispara a
    abertura (worker; inline sem fila). Motivo "Bloqueado" na Shopee → também
    a mensagem ao comprador pedindo a senha (22/09). Chamado por
    create/patch/anexo DEPOIS do commit da linha."""
    ch = await chamados_devolucao.garantir_chamado(session, row)
    # A mensagem ao comprador é independente do chamado: `garantir_chamado`
    # devolve None em vários casos legítimos (abertura já enviada, plataforma
    # sem API) e a senha continua tendo que ser pedida.
    msg_comprador = await devolucao_mensagem_comprador.garantir(session, row)
    # Commita SEMPRE: o registro na aba vale pra qualquer plataforma, mesmo
    # quando não há disparo pro ML (Shopee/TikTok ficam canal manual).
    await session.commit()
    await session.refresh(row)
    if ch is not None:
        await chamados_devolucao.agendar_disparo(session, ch, row)
    await devolucao_mensagem_comprador.agendar(session, msg_comprador)


@router.get("", response_model=DevolutionPage)
async def list_devolutions(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("devolucoes", "view"))],
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    search: str | None = Query(None),
    reembolso: bool | None = Query(None),
    tag: str | None = Query(None),
    data_inicio: date | None = Query(None),
    data_fim: date | None = Query(None),
    condicao: str | None = Query(None),
    manutencao: bool | None = Query(None),
    prazo_dias: int | None = Query(None, ge=1, le=365),
    prazo_vencido: bool | None = Query(None),
    tag_destino: str | None = Query(None),
) -> DevolutionPage:
    where = _build_where(
        search, reembolso, tag, data_inicio, data_fim, condicao, manutencao,
        prazo_dias, prazo_vencido, tag_destino,
    )
    # Equipe de vendas: a lista E os cards (mesmo `where`) só com a equipe.
    equipe = _clausula_equipe(await resolve_team_scope(session, user))
    if equipe is not None:
        where.append(equipe)

    stmt = (
        select(Devolution, _cliente_scalar_subquery().label("cliente"))
        .where(*where)
        .order_by(desc(Devolution.data).nulls_last(), desc(Devolution.created_at))
        .limit(limit)
        .offset(offset)
    )
    # Contadores dos cards, sempre com os MESMOS filtros da listagem. O grão da
    # tabela é ITEM (uma linha por SKU do pedido), então `total` conta linhas e
    # `total_pedidos` conta pedidos distintos — linha sem número de pedido
    # conta como 1 pedido próprio. Idem para o par de reembolso.
    pedido_norm = func.nullif(func.btrim(Devolution.pedido_bling), "")
    sem_pedido = pedido_norm.is_(None)
    reembolsada = Devolution.reembolso.is_(True)
    count_stmt = (
        select(
            func.count().label("total"),
            (func.count(pedido_norm.distinct()) + func.count().filter(sem_pedido)).label(
                "total_pedidos"
            ),
            func.count().filter(reembolsada).label("reembolso_itens"),
            (
                func.count(pedido_norm.distinct()).filter(reembolsada)
                + func.count().filter(sem_pedido, reembolsada)
            ).label("reembolso_pedidos"),
        )
        .select_from(Devolution)
        .where(*where)
    )

    rows = (await session.execute(stmt)).all()
    totais = (await session.execute(count_stmt)).one()

    chamados = await _chamados_por_pedido(session, {dev.pedido_bling for dev, _ in rows})
    aberturas = await _aberturas_por_chamado(session, chamados)
    anexos = await _anexos_por_devolucao(session, [dev.id for dev, _ in rows])
    situacoes = await _situacoes_por_pedido(session, {dev.pedido_bling for dev, _ in rows})
    senhas = await devolucao_mensagem_comprador.por_pedidos(
        session, {dev.pedido_bling for dev, _ in rows}
    )
    items: list[DevolutionOut] = []
    for dev, cliente in rows:
        out = DevolutionOut.model_validate(dev)
        out.cliente = cliente
        ch = chamados.get((dev.pedido_bling or "").strip())
        _aplica_chamado(out, ch, aberturas.get(ch.id) if ch is not None else None)
        out.anexos = anexos.get(dev.id, [])
        _aplica_situacao(out, situacoes.get((dev.pedido_bling or "").strip()))
        _aplica_senha(out, senhas.get(((dev.pedido_bling or "").strip(), dev.conta or "")))
        items.append(out)

    return DevolutionPage(
        items=items,
        total=int(totais.total or 0),
        total_pedidos=int(totais.total_pedidos or 0),
        reembolso_itens=int(totais.reembolso_itens or 0),
        reembolso_pedidos=int(totais.reembolso_pedidos or 0),
        limit=limit,
        offset=offset,
    )


_SITUACAO_AGUARDANDO_DEVOLUCAO = "83957"

# "Data da última movimentação" AUTOMÁTICA (Eduardo 03/09: "a data da ult
# movimentação não está aparecendo"): o carimbo mais recente do
# `logistica.status_datas` (uma data por campo do status da plataforma — ver
# services/logistica_datas). Alias `l` = a linha da Logística no LATERAL.
_LOGISTICA_ULTIMA_MOVIMENTACAO_SQL = (
    "(SELECT MAX((e.v ->> 'em')::timestamptz) "
    "FROM jsonb_each(COALESCE(l.status_datas, '{}'::jsonb)) AS e(k, v))"
)


_FONTE_PLATAFORMA = {
    "tiktok": "tiktok", "shopee": "shopee", "ml": "mercado livre", "amazon": "amazon",
}

# Dia do backfill da migration 0236: TODOS os pedidos que já estavam em 83957
# ganharam esta data (Eduardo 03/09: "em devolução desde todas as datas estão
# iguais"). Entrada carimbada em outro dia é de verdade (sync viu a transição).
_BACKFILL_0236 = date(2026, 9, 2)


def _data_entrada(
    *,
    entrada_bling: date | None,
    entrada_manual: date | None,
    devolucao_criada_em: datetime | None,
    plataforma: str | None,
    meli_status: dict | None,
    status_datas: dict | None,
) -> tuple[date | None, bool]:
    """"Em devolução desde" efetivo + se é ESTIMADO, em ordem: digitado na mão
    > dia em que o cliente abriu a devolução no marketplace > entrada em 83957
    carimbada de verdade pelo sync > carimbo do sinal de retorno na Logística
    (pacote voltando — logistica_rules.data_entrada_devolucao_estimada; este e
    o próximo são estimativas) > a data do backfill (último recurso). Caso
    287144: entrou em 19/08 pela Viena no Bling, que não expõe o histórico
    pela API → o operador digita."""
    from app.services import logistica_rules  # tardio: evita ciclo router↔services
    from app.services.devolucao_returns import iso_to_dt

    if entrada_manual:
        return entrada_manual, False
    if devolucao_criada_em:
        return devolucao_criada_em.astimezone(SAO_PAULO).date(), False
    if entrada_bling and entrada_bling != _BACKFILL_0236:
        return entrada_bling, False
    est = logistica_rules.data_entrada_devolucao_estimada(plataforma, meli_status, status_datas)
    dt = iso_to_dt(est) if est else None
    if dt:
        return dt.astimezone(SAO_PAULO).date(), True
    return entrada_bling, entrada_bling is not None


# Status da devolução (devolucao_rastreio.devolucao_status_auto) que já
# significam "o pacote chegou aqui" — o outro caminho da mesma pergunta, pra
# quando o sinal veio da returns API e não do envio da Logística. TikTok fica de
# fora: caso concluído é reembolso pago, não pacote recebido (301193, 05/11).
_STATUS_AUTO_CHEGOU = {
    "ml": {"DELIVERED"},
    "amazon": {"DELIVERED"},  # relatório de devoluções (02/10)
}
# `return_type` em que NÃO vem pacote (TikTok REFUND; Shopee needs_logistics
# = false e mediação do ML sem devolução também gravam "REFUND"): o caso fecha
# com o dinheiro devolvido e o produto com o cliente — "Chegou em" não se
# aplica, e o pedido vai pro painel Fraude.
_TIPO_AUTO_SEM_PACOTE = {"REFUND"}


def _devolucao_no_galpao(fonte_auto: str | None, destino_auto: str | None) -> bool:
    """Perna atual da devolução do ML indo pro GALPÃO do ML (revisão em
    Cajamar): "entregue" nessa perna não é o pacote na loja. Só o ML separa
    (TikTok/Shopee ficam com destino None → False)."""
    from app.services import logistica_rules  # tardio: evita ciclo router↔services

    return (fonte_auto or "").strip().lower() == "ml" and logistica_rules.devolucao_no_galpao(
        {logistica_rules.RETURN_DESTINO_KEY: destino_auto or ""}
    )


_FILAS = ("acompanhamento", "fraude")


def _pode_mover_painel(user: User) -> bool:
    """Mudar o painel (Devoluções ↔ Fraude, ou soltar pra regra) é de admin ou
    de quem tem `devolucoes_mover` (edit) — Cairo, 10/11/2026: a equipe ficava
    passando o mesmo pedido de um painel pro outro. Editar o resto da linha
    segue com `devolucoes` (edit)."""
    if user.role == UserRole.ADMIN:
        return True
    return bool(((user.permissions or {}).get("devolucoes_mover") or {}).get("edit"))


def _fila(fila_manual: str | None, devolucao_tipo_auto: str | None) -> tuple[str, bool]:
    """Painel do pedido na tela Devoluções (Vinicius 17/09): "Acompanhamento"
    = volta pacote (uma pessoa cuida do que foi/vai ser devolvido); "Fraude" =
    só dinheiro — cliente alega que chegou vazio, pede reembolso sem devolver,
    mediação. Regra: tipo do caso sem pacote → fraude; senão acompanhamento.
    Quem moveu na mão (botão da tela) fixa o painel e a regra não mexe mais.
    Devolve (painel, foi_movido_na_mao)."""
    manual = (fila_manual or "").strip().lower()
    if manual in _FILAS:
        return manual, True
    if (devolucao_tipo_auto or "").strip().upper() in _TIPO_AUTO_SEM_PACOTE:
        return "fraude", False
    return "acompanhamento", False


def _tipo_do_painel(
    tipo_auto: str | None, fonte_auto: str | None, lg_meli_status: dict | None
) -> str | None:
    """Tipo do caso que decide o painel (`_fila`). Manda o do sync do retorno
    (`devolucao_rastreio`), que também corrige o tipo quando o pacote volta
    pela ida (303572 → None de propósito). Enquanto o sync ainda não leu o
    pedido (`fonte_auto` vazio — ele roda às :10/:40), vale o tipo que a
    varredura de pós-venda gravou na linha da Logística junto com o status do
    caso (Shopee e TikTok; ML/Amazon não gravam): o pedido entra em Aguardando
    Devolução por causa desse mesmo sinal, então o tipo já está lá. Sem isso o
    só reembolso entrava em Acompanhamento e ficava até a próxima rodada
    (307271, 13/11/2026)."""
    if (fonte_auto or "").strip():
        return tipo_auto
    if not isinstance(lg_meli_status, dict):
        return None
    return str(lg_meli_status.get("return_type") or "").strip() or None


def _chegou_em(
    *,
    plataforma: str | None,
    meli_status: dict | None,
    status_datas: dict | None,
    devolucao_status_auto: str | None,
    fonte_auto: str | None,
    devolucao_atualizada_em: datetime | None,
    pacote_entregue_em: datetime | None = None,
    devolucao_tipo_auto: str | None = None,
    devolucao_destino_auto: str | None = None,
) -> date | None:
    """Coluna "Chegou em" (Eduardo 10/09, escolha dele: manter "Em devolução
    desde" no INÍCIO e mostrar a chegada ao lado): dia em que o marketplace
    confirmou que o pacote de volta chegou no vendedor. None enquanto ele não
    confirmar — a coluna fica vazia em vez de mentir.

    A Shopee informa sim, mas só no DETALHE da devolução
    (`reverse_logistics_status = LOGISTICS_DELIVERY_DONE`): o sync grava esse
    instante em `pacote_entregue_em` e ele manda aqui, por ser a fonte mais
    direta (Eduardo, 10/09, pedido 291516).

    TikTok (05/11, pedido 301193): só `pacote_entregue_em`, que vem do rastreio
    da volta. O caso concluído não prova chegada: a plataforma aprova sozinha e
    paga o cliente com o pacote ainda em trânsito. Rastreio que não é dos
    Correios não tem quem carimbe, e a coluna fica vazia.

    ML com revisão (Vinicius 19/09, 2000014922944893 e mais 3): a perna atual
    vai pro GALPÃO do ML (`devolucao_destino_auto = warehouse`) — "entregue"
    ali, venha do status, do 17track ou dos Correios, é Cajamar. Nenhum dos
    caminhos abaixo carimba enquanto o destino for o galpão; a chegada de
    verdade vem na perna seguinte (seller_address)."""
    from app.services import logistica_rules  # tardio: evita ciclo router↔services
    from app.services.devolucao_returns import iso_to_dt

    no_galpao = _devolucao_no_galpao(fonte_auto, devolucao_destino_auto)
    if pacote_entregue_em is not None and not no_galpao:
        return pacote_entregue_em.astimezone(SAO_PAULO).date()
    # Caso SÓ reembolso (0285): não vem pacote, então nenhum dos dois caminhos
    # abaixo pode carimbar chegada — nem a Logística (linha antiga, gravada
    # antes do tipo existir, ainda diz só "COMPLETE") nem o sync do retorno.
    if (devolucao_tipo_auto or "").strip().upper() in _TIPO_AUTO_SEM_PACOTE:
        return None
    ms = dict(meli_status or {})
    destino = (devolucao_destino_auto or "").strip().lower()
    if (fonte_auto or "").strip().lower() == "ml" and destino:
        # A Logística pode estar VELHA (linha escondida não é re-enriquecida:
        # sem a chave do destino e ainda com o `delivered` da perna do galpão
        # mesmo depois de o ML abrir a perna da loja). O sync do retorno lê a
        # mesma perna, mais fresca — status e destino dele mandam aqui.
        ms["return_status"] = (devolucao_status_auto or "").strip() or ms.get("return_status", "")
        ms[logistica_rules.RETURN_DESTINO_KEY] = destino
    iso = logistica_rules.data_retorno_concluido(plataforma, ms, status_datas)
    dt = iso_to_dt(iso) if iso else None
    if dt is None and devolucao_atualizada_em is not None and not no_galpao:
        chave = (fonte_auto or "").strip().lower()
        atual = (devolucao_status_auto or "").strip().upper()
        if atual and atual in _STATUS_AUTO_CHEGOU.get(chave, set()):
            dt = devolucao_atualizada_em
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(SAO_PAULO).date()


def _ultima_movimentacao(
    *,
    localizacao_manual: str | None,
    localizacao_manual_data: datetime | None,
    ultima_movimentacao_logistica: datetime | None,
    localizacao_auto_data: datetime | None,
    devolucao_atualizada_em: datetime | None,
) -> datetime | None:
    """"Data últ. movimentação" = o carimbo MAIS RECENTE entre TODAS as fontes
    que mexem no pacote de volta (Eduardo 10/09: "isso sempre tem que estar
    atualizado"): o último evento do 17track do retorno, a última mudança do
    CASO de devolução no marketplace (devolucao_atualizada_em — a Shopee/TikTok
    mexem no caso sem mexer no status da entrega) e o carimbo do status da
    entrega na Logística. Localização MANUAL continua mandando: quem digitou
    fixou o que viu, e a data é a dele."""
    if localizacao_manual:
        return localizacao_manual_data
    candidatos = [
        d
        for d in (
            ultima_movimentacao_logistica,
            localizacao_auto_data,
            devolucao_atualizada_em,
        )
        if d is not None
    ]
    if not candidatos:
        return None
    return max(d if d.tzinfo else d.replace(tzinfo=UTC) for d in candidatos)


def _prazo_resposta(
    fonte_auto: str | None, acao_auto: str | None, prazo_acao_auto: datetime | None
) -> tuple[datetime | None, str | None]:
    """Coluna "Prazo p/ responder" (Vinicius 16/09): o prazo que o marketplace
    deu pra loja agir neste caso e a ação em PT. Sem prazo → (None, None):
    ação sem prazo não vira coluna (não há o que vencer)."""
    from app.services import logistica_rules  # tardio: evita ciclo router↔services

    if prazo_acao_auto is None:
        return None, None
    return prazo_acao_auto, logistica_rules.acao_plataforma_pt(fonte_auto, acao_auto)


def _com_status_da_devolucao(
    d: dict,
    *,
    localizacao_manual: str | None,
    lg_plataforma: str | None,
    lg_meli_status: dict | None,
    status_auto: str | None = None,
    fonte_auto: str | None = None,
    localizacao_auto: str | None = None,
    pacote_entregue_em: datetime | None = None,
    tipo_auto: str | None = None,
    destino_auto: str | None = None,
) -> dict:
    """Devolução VIVA → `localizacao` vira o status da devolução (+ o último
    evento do pacote de volta, quando o 17track já mandou) e a entrega original
    vai pra `entrega_localizacao` (Eduardo 03/09: "tem mais um monte de pedido
    entregue e só vem em acompanhamentos"). Fontes, em ordem: o status gravado
    pelo sync do retorno (`devolucao_rastreio.devolucao_status_auto`), senão o
    `return_status` da Logística. Localização MANUAL continua mandando; sem
    devolução viva, nada muda."""
    from app.services import logistica_rules  # tardio: evita ciclo router↔services

    d.setdefault("entrega_localizacao", None)
    if localizacao_manual:
        return d
    dev = None
    if status_auto and fonte_auto:
        # `tipo_auto` separa devolução de SÓ reembolso no TikTok (0285);
        # `destino_auto` separa galpão do ML de loja (0296).
        dev = logistica_rules.devolucao_status_pt(
            _FONTE_PLATAFORMA.get(fonte_auto, fonte_auto),
            {
                "return_status": status_auto,
                "return_type": tipo_auto or "",
                logistica_rules.RETURN_DESTINO_KEY: destino_auto or "",
            },
        )
    if dev is None:
        dev = logistica_rules.devolucao_status_pt(lg_plataforma, lg_meli_status or {})
    if dev:
        d["entrega_localizacao"] = d.get("localizacao")
        # O pacote de volta CHEGOU: isso vale mais que o status do caso, que
        # segue "em processamento" por dias depois da entrega. Carimbo da
        # perna do galpão do ML não conta (é Cajamar, não a loja).
        no_galpao = _devolucao_no_galpao(fonte_auto, destino_auto)
        if pacote_entregue_em is not None and not localizacao_auto and not no_galpao:
            d["localizacao"] = f"Pacote entregue ao vendedor · {dev}"
        else:
            d["localizacao"] = f"{dev} · {localizacao_auto}" if localizacao_auto else dev
    return d


# ── Painel novo (16/11/2026) ────────────────────────────────────────────
# Mesma leitura da aba Acompanhamento, mas a lista é "quem já caiu em
# Aguardando Devolução e ainda não foi RESOLVIDO" (botão Resolver), em
# qualquer situação do Bling — a view vw_devolucoes só cobre 6 situações, por
# isso a fonte aqui é o bling_orders direto, com as mesmas colunas.
_PAINEL_FONTE_SQL = f"""(
    SELECT bo2.id AS bling_order_item_id, bo2.numero AS pedido_bling,
           bo2.numeroloja AS pedido_marketplace, bo2.data, bo2.situacao,
           sb2.nome AS situacao_nome, bo2.loja AS bling_loja_id,
           s2.apelido_override AS loja_nome, s2.marketplace::text AS plataforma_bling,
           bo2.item_codigo AS sku, bo2.item_descricao AS produto,
           bo2.item_quantidade AS quantidade, bo2.nome_destinatario,
           bo2.cidade_destino, bo2.uf_destino
    FROM "{SCHEMA}".bling_orders bo2
    LEFT JOIN "{SCHEMA}".situacao_bling sb2 ON sb2.id::text = bo2.situacao
    LEFT JOIN "{SCHEMA}".stores s2 ON s2.id = COALESCE(
        bo2.store_id,
        (SELECT s3.id FROM "{SCHEMA}".stores s3
          WHERE s3.bling_store_id::text = bo2.loja LIMIT 1)
    )
    WHERE {{filtro}}
)"""  # noqa: S608
# Quem entra na lista: já caiu em Aguardando Devolução, ou está em Manutenção,
# ou tem lançamento (16/11/2026: o histórico de antes do painel aparece em
# Resolvidas — a 0485 marcou como resolvido quem nunca entrou na lista — e a
# "nova devolução" de um pedido fora da lista fica aberta até o Resolver).
_PAINEL_FILTRO_LISTA = (
    f"bo2.aguardando_devolucao_data IS NOT NULL "
    f"OR bo2.situacao IN ('{_SITUACAO_AGUARDANDO_DEVOLUCAO}', '84677') "
    # IN (subconsulta sem correlação): o banco monta a lista de pedidos com
    # lançamento UMA vez (hash). O EXISTS correlacionado dentro do OR varria os
    # lançamentos pra cada linha do bling_orders e travou a lista (16/11).
    f'OR bo2.numero IN (SELECT btrim(dx.pedido_bling) FROM "{SCHEMA}".devolutions dx '
    "WHERE dx.pedido_bling IS NOT NULL)"
)  # noqa: S608
# Busca de UM pedido no histórico (nº do Bling ou da plataforma): qualquer
# situação, aberto ou resolvido — pra achar a devolução antiga que o chamado
# aponta ou lançar um pedido que ainda não caiu em Aguardando Devolução.
_PAINEL_FILTRO_PEDIDO = "bo2.numero = :pedido OR bo2.numeroloja = :pedido"
# Aberto = nunca resolvido, ou resolvido ANTES da entrada atual em devolução
# (o pedido voltou pra Aguardando Devolução: é uma devolução nova).
_PAINEL_ABERTO_SQL = (
    "(r.resolvido_at IS NULL OR (bo.aguardando_devolucao_data IS NOT NULL AND "
    "(r.resolvido_at AT TIME ZONE 'America/Sao_Paulo')::date < bo.aguardando_devolucao_data))"
)
# Marca da largada (migrations 0483/0484/0485): histórico de antes do painel
# novo. Desde 16/11 aparece em "Resolvidas" (a tela escreve "feito antes de
# mudar o painel"); fica fora só do resumo por mês.
PAINEL_LARGADA = "antes do painel novo"
# O histórico antigo (0485): pedido lançado antes do painel que nunca entrou na
# lista. Marca própria pra não mexer na virada do resumo (a data dele é a do
# último lançamento, de maio a novembro).
PAINEL_LARGADA_HISTORICO = "antes do painel novo (histórico)"
PAINEL_MARCAS = (PAINEL_LARGADA, PAINEL_LARGADA_HISTORICO)
_PAINEL_EXTRAS_SQL = f"""
                    {_PAINEL_ABERTO_SQL}        AS aberto,
                    v.situacao                  AS situacao_bling_id,
                    v.situacao_nome             AS situacao_bling_nome,
                    r.resolvido_at,
                    r.resolvido_como,
                    r.abrir_chamado,
                    ures.name                   AS resolvido_por_nome,"""


async def acompanhamento_rows(
    session: AsyncSession,
    *,
    lojas: set[str] | None = None,
    painel: Literal["abertas", "resolvidas", "todas", "pedido"] | None = None,
    resolvidas_desde: date | None = None,
    pedido: str | None = None,
) -> list[dict]:
    """Linhas da aba Acompanhamento: TODOS os pedidos hoje em 'Aguardando
    Devolução' (83957) no Bling — uma linha por item, com nome do cliente, dia
    em que entrou na situação e rastreio/última localização.

    Rastreio/localização são AUTOMÁTICOS: vêm do painel Logística (mesma linha
    do pedido, onde o time já preenche/acompanha o pacote) e a edição manual da
    aba (devolucao_rastreio) SOBRESCREVE o automático quando preenchida —
    Eduardo 03/09: "nao esta puxando o rastreio, isso tem que ser automatico".
    `localizacao_data` é a última movimentação vista (ver
    _ultima_movimentacao). Compartilhada com o botão Informar.

    `lojas` = cerca da equipe de vendas pela loja do Bling (30/10/2026): None
    = todas (o Informar e quem não tem equipe); vazio = nenhuma linha."""
    if lojas is not None and not lojas:
        return []
    hoje = datetime.now(SAO_PAULO).date()
    # `painel` (16/11/2026): a lista do painel novo — ver _PAINEL_FONTE_SQL.
    # None = a aba Acompanhamento de sempre (SQL idêntico ao de antes).
    fonte = f'"{SCHEMA}".vw_devolucoes'
    extras = ""
    juncao_extra = ""
    teto = 2000
    ordem = "ASC NULLS FIRST"
    if painel is None:
        params: dict = {"situacao": _SITUACAO_AGUARDANDO_DEVOLUCAO}
        onde = "v.situacao = :situacao"
    else:
        params = {}
        fonte = _PAINEL_FONTE_SQL.format(
            filtro=_PAINEL_FILTRO_PEDIDO if painel == "pedido" else _PAINEL_FILTRO_LISTA
        )
        extras = _PAINEL_EXTRAS_SQL
        juncao_extra = f'LEFT JOIN "{SCHEMA}".users ures ON ures.id = r.resolvido_por'
        teto = 4000
        # Se um dia bater no teto, corta as mais ANTIGAS, não as novas.
        ordem = "DESC NULLS LAST"
        if painel == "pedido":
            params["pedido"] = (pedido or "").strip()
            onde = "TRUE"
        elif painel == "abertas":
            onde = _PAINEL_ABERTO_SQL
        elif painel == "resolvidas":
            params["desde"] = resolvidas_desde or (hoje - timedelta(days=60))
            onde = f"NOT {_PAINEL_ABERTO_SQL} AND r.resolvido_at >= :desde"
        else:
            params["desde"] = resolvidas_desde or (hoje - timedelta(days=60))
            onde = f"({_PAINEL_ABERTO_SQL} OR r.resolvido_at >= :desde)"
    filtro_loja = ""
    if lojas is not None:
        filtro_loja = "AND v.bling_loja_id::text = ANY(:lojas)"
        params["lojas"] = sorted(lojas)
    rows = (
        await session.execute(
            text(
                f"""
                SELECT
                    v.pedido_bling::text        AS pedido_bling,
                    v.pedido_marketplace::text  AS pedido_marketplace,
                    v.data,{extras}
                    -- "Em devolução desde" (decidido em _data_entrada): manual >
                    -- devolução aberta no marketplace > carimbo do sinal na
                    -- Logística > entrada em 83957 no Bling (a 0236 carimbou
                    -- 02/09 em todo mundo — Eduardo 03/09).
                    bo.aguardando_devolucao_data AS entrada_bling,
                    r.entrada_manual,
                    r.devolucao_criada_em,
                    lg.lg_status_datas,
                    r.rastreio_auto,
                    r.transportadora_auto,
                    r.localizacao_auto,
                    r.localizacao_auto_data,
                    r.devolucao_status_auto,
                    r.devolucao_tipo_auto,
                    r.devolucao_destino_auto,
                    r.acao_auto,
                    r.prazo_acao_auto,
                    r.pacote_entregue_em,
                    r.fonte_auto,
                    r.observacao,
                    r.reembolso_auto        AS reembolso,
                    r.reembolso_valor_auto  AS reembolso_valor,
                    r.reembolso_em_auto     AS reembolso_em,
                    r.reembolso_detalhe_auto AS reembolso_detalhe,
                    r.fila_manual,
                    -- Vídeo da expedição (17/09): estado + quem pediu/respondeu.
                    r.video_link,
                    r.video_solicitado_em,
                    r.video_enviado_em,
                    r.video_sem_motivo,
                    r.video_refazer_motivo,
                    uvs.name                    AS video_solicitado_por,
                    uve.name                    AS video_enviado_por,
                    v.plataforma_bling          AS plataforma,
                    COALESCE(NULLIF(btrim(v.loja_nome), ''),
                             'Loja ' || v.bling_loja_id, 'Sem loja') AS loja,
                    v.nome_destinatario         AS cliente,
                    v.cidade_destino            AS cidade,
                    v.uf_destino                AS uf,
                    v.sku,
                    v.produto,
                    v.quantidade::int           AS quantidade,
                    -- Rastreio: manual > código do PACOTE DE VOLTA (sync do
                    -- retorno) > rastreio da entrega original (Logística).
                    COALESCE(NULLIF(btrim(r.rastreio), ''), r.rastreio_auto, lg.rastreio)
                        AS rastreio,
                    COALESCE(NULLIF(btrim(r.localizacao), ''), lg.localizacao)
                        AS localizacao,
                    -- Data da última movimentação (decidida em
                    -- _ultima_movimentacao): a do manual quando a localização é
                    -- manual; senão a MAIS RECENTE entre o carimbo da Logística
                    -- (status_datas), o evento do 17track do retorno e a última
                    -- mudança do caso de devolução no marketplace.
                    r.localizacao_data          AS localizacao_data_manual,
                    lg.ultima_movimentacao      AS lg_ultima_movimentacao,
                    r.devolucao_atualizada_em,
                    -- Auxiliares do pós-processamento (status da devolução
                    -- viva no lugar da entrega — _com_status_da_devolucao):
                    NULLIF(btrim(r.localizacao), '') AS localizacao_manual,
                    lg.lg_plataforma,
                    lg.lg_meli_status,
                    EXISTS (
                        SELECT 1 FROM "{SCHEMA}".devolutions d
                        WHERE d.pedido_bling = v.pedido_bling::text
                    ) AS lancada
                FROM {fonte} v
                JOIN "{SCHEMA}".bling_orders bo ON bo.id = v.bling_order_item_id
                LEFT JOIN "{SCHEMA}".devolucao_rastreio r
                       ON r.pedido_bling = v.pedido_bling::text
                {juncao_extra}
                LEFT JOIN "{SCHEMA}".users uvs ON uvs.id = r.video_solicitado_por
                LEFT JOIN "{SCHEMA}".users uve ON uve.id = r.video_enviado_por
                LEFT JOIN LATERAL (
                    SELECT NULLIF(btrim(l.rastreio), '')    AS rastreio,
                           NULLIF(btrim(l.localizacao), '') AS localizacao,
                           {_LOGISTICA_ULTIMA_MOVIMENTACAO_SQL} AS ultima_movimentacao,
                           l.plataforma                     AS lg_plataforma,
                           l.meli_status                    AS lg_meli_status,
                           l.status_datas                   AS lg_status_datas
                    FROM "{SCHEMA}".logistica l
                    WHERE l.pedido_bling = v.pedido_bling::text
                      AND (NULLIF(btrim(l.rastreio), '') IS NOT NULL
                           OR NULLIF(btrim(l.localizacao), '') IS NOT NULL)
                    ORDER BY l.updated_at DESC NULLS LAST
                    LIMIT 1
                ) lg ON TRUE
                WHERE {onde}
                  {filtro_loja}
                ORDER BY bo.aguardando_devolucao_data {ordem},
                         v.pedido_bling, v.sku
                LIMIT {teto}
                """  # noqa: S608
            ),
            params,
        )
    ).mappings().all()
    from app.services import logistica_rules  # tardio: evita ciclo router↔services

    out: list[dict] = []
    for r in rows:
        d = dict(r)
        lg_plataforma = d.pop("lg_plataforma", None)
        lg_meli_status = d.pop("lg_meli_status", None)
        lg_status_datas = d.pop("lg_status_datas", None)
        d["ida_situacao"] = logistica_rules.situacao_da_ida(lg_plataforma, lg_meli_status)
        status_auto = d.pop("devolucao_status_auto", None)
        tipo_auto = d.pop("devolucao_tipo_auto", None)
        destino_auto = d.pop("devolucao_destino_auto", None)
        fonte_auto = d.pop("fonte_auto", None)
        d["fila"], d["fila_manual"] = _fila(
            d.pop("fila_manual", None), _tipo_do_painel(tipo_auto, fonte_auto, lg_meli_status)
        )
        d["video_status"] = _video_status(
            link=d.get("video_link"),
            solicitado_em=d.get("video_solicitado_em"),
            enviado_em=d.get("video_enviado_em"),
            sem_motivo=d.get("video_sem_motivo"),
        )
        devolucao_atualizada_em = d.pop("devolucao_atualizada_em", None)
        d["prazo_resposta"], d["acao_resposta"] = _prazo_resposta(
            fonte_auto, d.pop("acao_auto", None), d.pop("prazo_acao_auto", None)
        )
        d["aguardando_devolucao_data"], d["aguardando_devolucao_data_estimada"] = _data_entrada(
            entrada_bling=d.pop("entrada_bling", None),
            entrada_manual=d.pop("entrada_manual", None),
            devolucao_criada_em=d.pop("devolucao_criada_em", None),
            plataforma=lg_plataforma,
            meli_status=lg_meli_status,
            status_datas=lg_status_datas,
        )
        localizacao_manual = d.pop("localizacao_manual", None)
        d["localizacao_data"] = _ultima_movimentacao(
            localizacao_manual=localizacao_manual,
            localizacao_manual_data=d.pop("localizacao_data_manual", None),
            ultima_movimentacao_logistica=d.pop("lg_ultima_movimentacao", None),
            localizacao_auto_data=d.get("localizacao_auto_data"),
            devolucao_atualizada_em=devolucao_atualizada_em,
        )
        pacote_entregue_em = d.pop("pacote_entregue_em", None)
        d["devolucao_chegou_em"] = _chegou_em(
            plataforma=lg_plataforma,
            meli_status=lg_meli_status,
            status_datas=lg_status_datas,
            devolucao_status_auto=status_auto,
            fonte_auto=fonte_auto,
            devolucao_atualizada_em=devolucao_atualizada_em,
            pacote_entregue_em=pacote_entregue_em,
            devolucao_tipo_auto=tipo_auto,
            devolucao_destino_auto=destino_auto,
        )
        linha = _com_status_da_devolucao(
            d,
            localizacao_manual=localizacao_manual,
            lg_plataforma=lg_plataforma,
            lg_meli_status=lg_meli_status,
            status_auto=status_auto,
            fonte_auto=fonte_auto,
            localizacao_auto=d.pop("localizacao_auto", None),
            pacote_entregue_em=pacote_entregue_em,
            tipo_auto=tipo_auto,
            destino_auto=destino_auto,
        )
        linha.update(_prazos_da_linha(linha, lg_meli_status, hoje))
        out.append(linha)
        d.pop("localizacao_auto_data", None)
    return out


def _prazos_da_linha(linha: dict, meli_status: dict | None, hoje: date) -> dict:
    """Prazo de 45 dias e "Amazon: cancelar devolução" (12/11/2026,
    services/devolucao_prazo_acompanhamento) — a mesma conta no GET e no PATCH."""
    return devolucao_prazo_acompanhamento.avaliar(
        fila=linha.get("fila"),
        plataforma=linha.get("plataforma"),
        entrada=linha.get("aguardando_devolucao_data"),
        hoje=hoje,
        observacao=linha.get("observacao"),
        localizacao=" ".join(
            x for x in (linha.get("localizacao"), linha.get("entrega_localizacao")) if x
        ),
        lancada=bool(linha.get("lancada")),
        chegou_em=linha.get("devolucao_chegou_em"),
        reembolso=linha.get("reembolso"),
        meli_status=meli_status,
    )


# ── Vídeo da expedição (Vinicius 17/09) ─────────────────────────────────
# Quem acompanha a devolução pede o vídeo do pedido; a equipe do SKU (mesma
# cerca de tag da aba Pedidos) responde no Controle de Estoque
# (routers/estoque.py: /videos-pendentes). Aqui: solicitar / pedir de novo
# (apagou o link, com motivo) / cancelar.


def _video_status(
    *,
    link: str | None,
    solicitado_em: datetime | None,
    enviado_em: datetime | None,
    sem_motivo: str | None,
) -> str:
    """Pendente = solicitado e ainda sem resposta. Respondido = link
    ('enviado') ou "não tenho o vídeo" ('sem_video'). Senão, nunca pedido."""
    if solicitado_em is not None and enviado_em is None:
        return "pendente"
    if link:
        return "enviado"
    if enviado_em is not None and sem_motivo:
        return "sem_video"
    return "nao_solicitado"


async def _video_out(session: AsyncSession, row: DevolucaoRastreio) -> AcompanhamentoVideoOut:
    ids = {i for i in (row.video_solicitado_por, row.video_enviado_por) if i}
    nomes: dict[UUID, str | None] = {}
    if ids:
        nomes = dict(
            (await session.execute(select(User.id, User.name).where(User.id.in_(ids)))).all()
        )
    return AcompanhamentoVideoOut(
        pedido_bling=row.pedido_bling,
        video_status=_video_status(
            link=row.video_link,
            solicitado_em=row.video_solicitado_em,
            enviado_em=row.video_enviado_em,
            sem_motivo=row.video_sem_motivo,
        ),
        video_link=row.video_link,
        video_solicitado_em=row.video_solicitado_em,
        video_solicitado_por=nomes.get(row.video_solicitado_por) if row.video_solicitado_por else None,
        video_enviado_em=row.video_enviado_em,
        video_enviado_por=nomes.get(row.video_enviado_por) if row.video_enviado_por else None,
        video_sem_motivo=row.video_sem_motivo,
        video_refazer_motivo=row.video_refazer_motivo,
    )


async def _rastreio_do_pedido(session: AsyncSession, pedido_bling: str) -> DevolucaoRastreio:
    """Linha de devolucao_rastreio do pedido (cria se não existe). 404 se o
    pedido não está no espelho do Bling — mesma checagem do PATCH."""
    exists = (
        await session.execute(
            select(func.count()).select_from(BlingOrder).where(BlingOrder.numero == pedido_bling)
        )
    ).scalar_one()
    if not exists:
        raise HTTPException(404, detail={"code": "pedido_not_found"})
    row = await session.get(DevolucaoRastreio, pedido_bling)
    if row is None:
        row = DevolucaoRastreio(pedido_bling=pedido_bling)
        session.add(row)
    return row


@router.post(
    "/acompanhamento/{pedido_bling}/video/solicitar",
    response_model=AcompanhamentoVideoOut,
)
async def solicitar_video(
    pedido_bling: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("devolucoes", "edit"))],
    body: AcompanhamentoVideoSolicitarIn | None = None,
) -> AcompanhamentoVideoOut:
    """Pede (ou pede DE NOVO) o vídeo da expedição do pedido. A partir daqui a
    equipe do SKU vê o pedido de vídeo na aba Pedidos do Controle de Estoque e
    cola o link (ou responde "não tenho o vídeo"); nada tranca. Chamado com o link já
    preenchido = "apaguei, refaz": o link some e `motivo` vai pra equipe."""
    pedido_bling = pedido_bling.strip()
    await _exigir_pedido_da_equipe(session, await resolve_team_scope(session, user), pedido_bling)
    row = await _rastreio_do_pedido(session, pedido_bling)
    motivo = ((body.motivo if body else None) or "").strip() or None
    tinha_resposta = row.video_enviado_em is not None
    row.video_solicitado_em = datetime.now(UTC)
    row.video_solicitado_por = user.id
    row.video_enviado_em = None
    row.video_enviado_por = None
    row.video_link = None
    row.video_sem_motivo = None
    row.video_refazer_motivo = motivo if tinha_resposta else None
    row.updated_by = user.id
    await session.commit()
    await session.refresh(row)
    logger.info(
        "devolucao_video_solicitado",
        pedido_bling=pedido_bling,
        refazer=tinha_resposta,
        motivo=motivo,
        user_id=str(user.id),
    )
    return await _video_out(session, row)


@router.delete("/acompanhamento/{pedido_bling}/video", response_model=AcompanhamentoVideoOut)
async def cancelar_video(
    pedido_bling: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("devolucoes", "edit"))],
) -> AcompanhamentoVideoOut:
    """Cancela a solicitação (pedido por engano): a equipe destrava e a coluna
    volta a "solicitar". Apaga também link/motivo já respondidos."""
    pedido_bling = pedido_bling.strip()
    await _exigir_pedido_da_equipe(session, await resolve_team_scope(session, user), pedido_bling)
    row = await session.get(DevolucaoRastreio, pedido_bling)
    if row is None:
        raise HTTPException(404, detail={"code": "pedido_not_found"})
    row.video_solicitado_em = None
    row.video_solicitado_por = None
    row.video_enviado_em = None
    row.video_enviado_por = None
    row.video_link = None
    row.video_sem_motivo = None
    row.video_refazer_motivo = None
    row.updated_by = user.id
    await session.commit()
    await session.refresh(row)
    logger.info("devolucao_video_cancelado", pedido_bling=pedido_bling, user_id=str(user.id))
    return await _video_out(session, row)


@router.get("/acompanhamento", response_model=AcompanhamentoOut)
async def list_acompanhamento(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("devolucoes", "view"))],
) -> AcompanhamentoOut:
    """Aba Acompanhamento (ver acompanhamento_rows). A lista volta inteira
    (teto de segurança de 2000 linhas); busca e filtros são do front, como na
    aba Pedidos do Controle de Estoque. As abas Acompanhamento e Fraude (e os
    contadores delas) saem desta lista: quem tem equipe só recebe os pedidos
    das lojas da equipe."""
    lojas = _lojas_da_equipe(await resolve_team_scope(session, user))
    rows = await acompanhamento_rows(session, lojas=lojas)

    hoje_sp = datetime.now(SAO_PAULO).date()
    items: list[AcompanhamentoItemOut] = []
    for r in rows:
        d = dict(r)
        entrada = d.get("aguardando_devolucao_data")
        d["dias_em_devolucao"] = (hoje_sp - entrada).days if entrada else None
        items.append(AcompanhamentoItemOut.model_validate(d))
    total_pedidos = len({i.pedido_bling for i in items if i.pedido_bling})
    return AcompanhamentoOut(items=items, total_pedidos=total_pedidos)


@router.patch("/acompanhamento/{pedido_bling}", response_model=AcompanhamentoRastreioOut)
async def patch_acompanhamento_rastreio(
    pedido_bling: str,
    body: AcompanhamentoRastreioPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("devolucoes", "edit"))],
) -> AcompanhamentoRastreioOut:
    """Salva rastreio/última localização/observação de um pedido em devolução
    (edição inline da aba Acompanhamento). `localizacao_data` é carimbada
    sozinha quando a localização MUDA — é a data da última movimentação vista."""
    pedido_bling = pedido_bling.strip()
    await _exigir_pedido_da_equipe(session, await resolve_team_scope(session, user), pedido_bling)
    exists = (
        await session.execute(
            select(func.count()).select_from(BlingOrder).where(BlingOrder.numero == pedido_bling)
        )
    ).scalar_one()
    if not exists:
        raise HTTPException(404, detail={"code": "pedido_not_found"})

    data = body.model_dump(exclude_unset=True)
    if data.get("fila") and not _pode_mover_painel(user):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            detail={
                "code": "mover_painel_sem_permissao",
                "message": (
                    "Só o admin ou quem tem a permissão \"mover entre Acompanhamento "
                    "e Fraude\" muda o painel do pedido"
                ),
            },
        )

    row = await session.get(DevolucaoRastreio, pedido_bling)
    if row is None:
        row = DevolucaoRastreio(pedido_bling=pedido_bling)
        session.add(row)

    if "rastreio" in data:
        row.rastreio = (data["rastreio"] or "").strip() or None
    if "localizacao" in data:
        nova = (data["localizacao"] or "").strip() or None
        if nova != row.localizacao:
            row.localizacao = nova
            row.localizacao_data = datetime.now(UTC) if nova else None
    if "em_devolucao_desde" in data:
        # null explícito limpa (volta ao automático); omitido não mexe.
        row.entrada_manual = data["em_devolucao_desde"]
    if "observacao" in data:
        # Recado livre pra quem acompanha (10/09): "" limpa; omitido não mexe.
        row.observacao = (data["observacao"] or "").strip() or None
    if data.get("fila"):
        # Mover entre os painéis (17/09): fixa a escolha; a regra automática
        # (tipo do caso) não mexe mais neste pedido. "regra" (10/11) desfaz:
        # o pedido volta pro painel que a plataforma indica.
        nova = None if data["fila"] == "regra" else data["fila"]
        if nova != row.fila_manual:
            logger.info(
                "devolucao_painel_mudado",
                pedido_bling=pedido_bling,
                de=row.fila_manual or "regra",
                para=nova or "regra",
                user_id=str(user.id),
            )
            row.fila_manual = nova
            row.fila_manual_at = datetime.now(UTC) if nova else None
    row.updated_by = user.id
    await session.commit()
    await session.refresh(row)
    logger.info(
        "devolucao_rastreio_saved",
        pedido_bling=pedido_bling,
        rastreio=row.rastreio,
        localizacao=row.localizacao,
        entrada_manual=str(row.entrada_manual) if row.entrada_manual else None,
    )
    entrada_bling = (
        await session.execute(
            select(BlingOrder.aguardando_devolucao_data)
            .where(BlingOrder.numero == pedido_bling)
            .order_by(BlingOrder.aguardando_devolucao_data.desc().nulls_last())
            .limit(1)
        )
    ).scalar_one_or_none()
    # Resposta = valores EFETIVOS (manual → senão o automático da Logística),
    # a MESMA regra do GET — o front espelha a resposta na linha, então sem o
    # fallback aqui editar um campo apagaria da tela o automático do outro
    # (e limpar o manual deve REVELAR o automático de novo, não sumir).
    lg = (
        (
            await session.execute(
                text(
                    f"""
                SELECT NULLIF(btrim(l.rastreio), '')    AS rastreio,
                       NULLIF(btrim(l.localizacao), '') AS localizacao,
                       {_LOGISTICA_ULTIMA_MOVIMENTACAO_SQL} AS ultima_movimentacao,
                       l.plataforma                     AS lg_plataforma,
                       l.meli_status                    AS lg_meli_status,
                       l.status_datas                   AS lg_status_datas
                FROM "{SCHEMA}".logistica l
                WHERE l.pedido_bling = :pedido
                  AND (NULLIF(btrim(l.rastreio), '') IS NOT NULL
                       OR NULLIF(btrim(l.localizacao), '') IS NOT NULL)
                ORDER BY l.updated_at DESC NULLS LAST
                LIMIT 1
                """  # noqa: S608
                ),
                {"pedido": pedido_bling},
            )
        )
        .mappings()
        .first()
    )
    # Mesma regra do GET: manual manda; senão o automático da Logística — data
    # da última movimentação e, com devolução viva, o status da devolução no
    # lugar da entrega (_com_status_da_devolucao); "Em devolução desde" pela
    # mesma escada do GET (_data_entrada) + dias.
    entrada, estimada = _data_entrada(
        entrada_bling=entrada_bling,
        entrada_manual=row.entrada_manual,
        devolucao_criada_em=row.devolucao_criada_em,
        plataforma=lg["lg_plataforma"] if lg else None,
        meli_status=lg["lg_meli_status"] if lg else None,
        status_datas=lg["lg_status_datas"] if lg else None,
    )
    hoje_sp = datetime.now(SAO_PAULO).date()
    fila, fila_manual = _fila(
        row.fila_manual,
        _tipo_do_painel(
            row.devolucao_tipo_auto, row.fonte_auto, lg["lg_meli_status"] if lg else None
        ),
    )
    lancada = (
        await session.execute(
            select(func.count())
            .select_from(Devolution)
            .where(Devolution.pedido_bling == pedido_bling)
        )
    ).scalar_one() > 0
    d = _com_status_da_devolucao(
        {
            "pedido_bling": row.pedido_bling,
            "lancada": lancada,
            "observacao": row.observacao,
            "rastreio": row.rastreio or row.rastreio_auto or (lg["rastreio"] if lg else None),
            "localizacao": row.localizacao or (lg["localizacao"] if lg else None),
            "localizacao_data": _ultima_movimentacao(
                localizacao_manual=row.localizacao,
                localizacao_manual_data=row.localizacao_data,
                ultima_movimentacao_logistica=lg["ultima_movimentacao"] if lg else None,
                localizacao_auto_data=row.localizacao_auto_data,
                devolucao_atualizada_em=row.devolucao_atualizada_em,
            ),
            "aguardando_devolucao_data": entrada,
            "aguardando_devolucao_data_estimada": estimada,
            "dias_em_devolucao": (hoje_sp - entrada).days if entrada else None,
            "prazo_resposta": _prazo_resposta(row.fonte_auto, row.acao_auto, row.prazo_acao_auto)[0],
            "acao_resposta": _prazo_resposta(row.fonte_auto, row.acao_auto, row.prazo_acao_auto)[1],
            "reembolso": row.reembolso_auto,
            "reembolso_valor": row.reembolso_valor_auto,
            "reembolso_em": row.reembolso_em_auto,
            "reembolso_detalhe": row.reembolso_detalhe_auto,
            "fila": fila,
            "fila_manual": fila_manual,
            "devolucao_chegou_em": _chegou_em(
                plataforma=lg["lg_plataforma"] if lg else None,
                meli_status=lg["lg_meli_status"] if lg else None,
                status_datas=lg["lg_status_datas"] if lg else None,
                devolucao_status_auto=row.devolucao_status_auto,
                fonte_auto=row.fonte_auto,
                devolucao_atualizada_em=row.devolucao_atualizada_em,
                pacote_entregue_em=row.pacote_entregue_em,
                devolucao_tipo_auto=row.devolucao_tipo_auto,
                devolucao_destino_auto=row.devolucao_destino_auto,
            ),
        },
        localizacao_manual=row.localizacao,
        lg_plataforma=lg["lg_plataforma"] if lg else None,
        lg_meli_status=lg["lg_meli_status"] if lg else None,
        status_auto=row.devolucao_status_auto,
        fonte_auto=row.fonte_auto,
        localizacao_auto=row.localizacao_auto,
        pacote_entregue_em=row.pacote_entregue_em,
        tipo_auto=row.devolucao_tipo_auto,
        destino_auto=row.devolucao_destino_auto,
    )
    # Prazo de 45 dias / Amazon: a observação nova pode mudar o prazo na hora.
    d["plataforma"] = (lg["lg_plataforma"] if lg else None) or None
    d.update(_prazos_da_linha(d, lg["lg_meli_status"] if lg else None, hoje_sp))
    d.pop("plataforma", None)
    d.pop("lancada", None)
    return AcompanhamentoRastreioOut(**d)


def _fmt_dt_sp(dt: datetime | None) -> str:
    """Datetime → 'dd/mm/aaaa HH:MM' no fuso de São Paulo (vazio se None)."""
    if dt is None:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(SAO_PAULO).strftime("%d/%m/%Y %H:%M")


_EXPORT_COLUMNS: list[tuple[str, str]] = [
    ("Data", "data"),
    ("Data Devolução", "created_at"),
    ("Pedido Bling", "pedido_bling"),
    ("Pedido Marketplace", "pedido_marketplace"),
    ("Conta", "conta"),
    ("Cliente", "cliente"),
    ("SKU", "sku"),
    ("Tag", "tag"),
    ("Produtos", "produtos"),
    ("Custo produto", "custo_produto"),
    ("Condição", "condicao_produto"),
    # Link envio entrou na exportação em 22/09: é por aqui que a operação
    # enxerga as linhas antigas com TEXTO no campo (de antes da trava de
    # formato) pra limpar — filtrar a coluna pelo que não começa com "http".
    ("Link envio", "link_envio"),
    ("Link abertura", "link_abertura"),
    ("Reembolso", "reembolso"),
    ("Motivo", "motivo_devolucao"),
    ("Prazo contestação", "prazo_contestacao"),
    ("Chamado", "chamado_info"),  # virtual: chamado mais recente do pedido
    ("Custo manutenção", "custo_manutencao"),
    ("Técnico", "tecnico"),
    ("Qtd", "quantidade"),
    ("Devolver estoque", "devolver_estoque"),
    ("SKU novo", "estoque_mov_sku"),
    ("Tag destino", "tag_destino"),  # virtual: tag do "SKU novo" (vazio se estornado)
    ("Passou manutenção", "manutencao"),
    ("Data devolvido estoque", "data_devolvido_estoque"),
    # virtual (0421): a data é do PEDIDO; aqui o que o Bling confirmou.
    ("Entrada no Bling", "estoque_status_texto"),
    ("Prazo", "prazo"),
    ("Observação", "observacao"),
]


@router.get("/situacoes-bling", response_model=SituacoesBlingOut)
async def situacoes_bling(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("devolucoes", "view"))],
) -> SituacoesBlingOut:
    """Situações ATIVAS do Bling (catálogo local) pro seletor "Status Bling" da
    aba Lançamentos — as mesmas que a aba Status da Logística oferece."""
    rows = (
        await session.execute(
            select(SituacaoBling.id, SituacaoBling.nome)
            .where(SituacaoBling.ativo.is_(True))
            .order_by(SituacaoBling.nome)
        )
    ).all()
    return SituacoesBlingOut(items=[SituacaoBlingOut(id=int(i), nome=n) for i, n in rows])


async def mudar_situacao_manual(
    session: AsyncSession,
    user: User,
    pedido: str,
    alvo: int,
    *,
    origem: str = "devolucoes_manual",
) -> tuple[str, bool, int, str | None]:
    """Muda a situação do pedido no Bling na mão (seletor Status Bling e o
    Resolver do painel novo): confere a situação, aplica com o desvio por
    "Aguardando Devolução" quando o Bling recusa o caminho direto, adianta o
    espelho local e grava a auditoria. NÃO faz commit — quem chama fecha a
    transação. Devolve (nome da situação, foi por desvio, bling_id, situação
    antiga)."""
    # M-834: pedido com peça lançada em Pedidos › Pedidos tem a situação das peças, só no DaVinci
    # (vale para o seletor Status Bling e para o Resolver do painel novo).
    from app.services.devolucao_pecas import tem_pecas

    _recusar_peca_do_pedidos(tem=await tem_pecas(session, pedido))
    sit = (
        await session.execute(
            select(SituacaoBling.nome, SituacaoBling.ativo).where(SituacaoBling.id == alvo)
        )
    ).first()
    if sit is None or not sit.ativo:
        raise HTTPException(422, detail={"code": "situacao_desconhecida"})
    order_row = (
        await session.execute(
            select(BlingOrder.bling_id, BlingOrder.situacao)
            .where(BlingOrder.numero == pedido, BlingOrder.bling_id.is_not(None))
            .order_by(BlingOrder.data.desc().nullslast())
            .limit(1)
        )
    ).first()
    if order_row is None:
        raise HTTPException(404, detail={"code": "pedido_not_found"})
    bling_id = int(order_row.bling_id)
    situacao_antiga = order_row.situacao
    client = await _get_bling_client(session)
    if client is None:
        raise HTTPException(503, detail={"code": "bling_sem_integracao"})

    # Regra do desvio em services/devolution_stock_return — a mesma da volta
    # da situação ao excluir o lançamento (caso 300978).
    try:
        via_desvio = await mudar_situacao_com_desvio(client, bling_id, alvo, situacao_antiga)
    except httpx.HTTPStatusError as exc:
        raise HTTPException(
            400,
            detail={
                "code": "bling_recusou_situacao",
                "message": (exc.response.text or str(exc))[:300],
            },
        ) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(
            502, detail={"code": "bling_indisponivel", "message": str(exc)[:200]}
        ) from exc

    # Espelho local na hora: as abas Acompanhamento/Fraude leem daqui. Com as
    # datas de transição que o sync carimbaria (entrada em Aguardando
    # Devolução) — o webhook que chega depois já vê a situação nova.
    await espelho_situacao.adiantar_situacao(session, bling_id, alvo)
    await record_margem_audit(
        session,
        acao="situacao",
        pedido_bling=pedido,
        bling_id=bling_id,
        valor_antigo=situacao_antiga,
        valor_novo=alvo,
        origem=origem,
        mudado_por=user.id,
    )
    return sit.nome, via_desvio, bling_id, situacao_antiga


# M-834 (13/12/2026): a peça lançada pela janela "Devolução do pedido N" do Pedidos
# (services/devolucao_pecas) não muda por esta tela: nem o lançamento, nem a situação no Bling.
MSG_PECA_DO_PEDIDOS = (
    "Esta devolução foi lançada em Pedidos › Pedidos (por peça): mude por lá."
)


def _recusar_peca_do_pedidos(row: Devolution | None = None, *, tem: bool = False) -> None:
    if tem or (row is not None and getattr(row, "peca_situacao_id", None) is not None):
        raise HTTPException(
            409, detail={"code": "lancada_em_pedidos", "message": MSG_PECA_DO_PEDIDOS}
        )


@router.post("/pedido/{pedido_bling}/situacao-bling", response_model=SituacaoBlingResult)
async def alterar_situacao_bling(
    pedido_bling: str,
    body: SituacaoBlingPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("devolucoes", "edit"))],
) -> SituacaoBlingResult:
    """Muda a situação do pedido no Bling NA MÃO, pela aba Lançamentos
    (Vinicius 17/09): o lançamento sozinho só mexe na situação em Extraviado /
    Sucata / Manutenção / Novo-Usado-Trocado; "Não devolvido" e afins deixavam
    o pedido em Aguardando Devolução — e por isso ele não saía da aba Fraude
    (292022). Mesmo PATCH de situação da aba Status da Logística.

    Se o Bling recusar a transição direta (caminhos de mão única), tenta o
    desvio por "Aguardando Devolução" e depois o alvo; se nem assim, devolve
    o motivo do Bling. Atualiza o espelho local na hora (o pedido some das
    abas Acompanhamento/Fraude sem esperar a sincronização) e grava na
    auditoria quem mudou."""
    pedido = pedido_bling.strip()
    await _exigir_pedido_da_equipe(session, await resolve_team_scope(session, user), pedido)
    alvo = int(body.situacao_id)
    nome, via_desvio, bling_id, situacao_antiga = await mudar_situacao_manual(
        session, user, pedido, alvo
    )
    await session.commit()
    logger.info(
        "devolucao_situacao_bling_manual",
        pedido_bling=pedido, bling_id=bling_id, de=situacao_antiga, para=alvo,
        via_desvio=via_desvio, user_id=str(user.id),
    )
    return SituacaoBlingResult(
        pedido_bling=pedido, situacao_id=alvo, situacao_nome=nome, via_desvio=via_desvio
    )


@router.get("/export.xlsx")
async def export_devolutions(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("devolucoes", "view"))],
    search: str | None = Query(None),
    reembolso: bool | None = Query(None),
    tag: str | None = Query(None),
    data_inicio: date | None = Query(None),
    data_fim: date | None = Query(None),
    condicao: str | None = Query(None),
    manutencao: bool | None = Query(None),
    prazo_dias: int | None = Query(None, ge=1, le=365),
    prazo_vencido: bool | None = Query(None),
    tag_destino: str | None = Query(None),
) -> StreamingResponse:
    """Exporta as devoluções (com os mesmos filtros da lista) em XLSX."""
    where = _build_where(
        search, reembolso, tag, data_inicio, data_fim, condicao, manutencao,
        prazo_dias, prazo_vencido, tag_destino,
    )
    equipe = _clausula_equipe(await resolve_team_scope(session, user))
    if equipe is not None:
        where.append(equipe)
    rows = (
        await session.execute(
            select(Devolution, _cliente_scalar_subquery().label("cliente"))
            .where(*where)
            .order_by(desc(Devolution.data).nulls_last(), desc(Devolution.created_at))
        )
    ).all()

    wb = Workbook()
    ws = wb.active
    ws.title = "Devoluções"
    ws.append([label for label, _ in _EXPORT_COLUMNS])

    chamados = await _chamados_por_pedido(session, {r.pedido_bling for r, _ in rows})
    do_centro = await z_do_centro(session)
    for r, cliente in rows:
        ch = chamados.get((r.pedido_bling or "").strip())
        line = []
        for _, field in _EXPORT_COLUMNS:
            value = cliente if field == "cliente" else getattr(r, field, None)
            if field == "chamado_info":
                # Nº do chamado quando a plataforma já deu um; senão Sim/Não.
                if ch is None:
                    line.append("Não")
                else:
                    valor = (ch.chamado or "").strip() or "Sim"
                    line.append(f"{valor} (resolvido)" if ch.resolvido else valor)
            elif field in (
                "data",
                "created_at",
                "data_devolvido_estoque",
                "prazo",
                "prazo_contestacao",
            ):
                line.append(_fmt_dt_sp(value))
            elif field in ("reembolso", "devolver_estoque", "manutencao"):
                line.append("Sim" if value else "Não")
            elif field == "estoque_mov_sku":
                # SKU em que o item voltou ao estoque Bling; marca estornos.
                if value and r.estoque_mov_revertido_at is not None:
                    line.append(f"{value} (estornado)")
                else:
                    line.append(value or "")
            elif field == "estoque_status_texto":
                st = status_estoque(r)
                texto = _ESTOQUE_STATUS_TEXTO.get(st or "", "")
                if st in (ESTOQUE_FALHOU, ESTOQUE_SEM_CONFIRMACAO) and r.estoque_erro:
                    texto = f"{texto} — {r.estoque_erro}"
                line.append(texto)
            elif field == "tag_destino":
                # Mesma regra do filtro "tag destino" (_build_where).
                if r.estoque_mov_revertido_at is None:
                    line.append(_sku_tag(r.estoque_mov_sku, do_centro) or "")
                else:
                    line.append("")
            else:
                line.append(value if value is not None else "")
        ws.append(line)

    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    stamp = datetime.now(SAO_PAULO).strftime("%Y%m%d_%H%M")
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="devolucoes_{stamp}.xlsx"'},
    )


@router.get("/order-lookup", response_model=list[DevolutionLookupOut])
async def lookup_devolution_order(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("devolucoes", "view"))],
    pedido: str = Query(..., min_length=1),
) -> list[DevolutionLookupOut]:
    pedido = pedido.strip()
    if not pedido:
        raise HTTPException(422, detail={"code": "pedido_required"})

    # Equipe de vendas: a busca só traz pedido das lojas da equipe (o
    # lançamento de pedido de outra equipe é recusado no POST); equipe sem
    # loja cadastrada não acha nada.
    lojas = _lojas_da_equipe(await resolve_team_scope(session, user))
    if lojas is not None and not lojas:
        return []
    expanded = await pecas_do_pedido(session, pedido, lojas=lojas)
    # Situação atual no Bling (seletor "Status Bling" já no lançamento).
    situacoes = await _situacoes_por_pedido(session, {r.get("pedido_bling") for r in expanded})
    for r in expanded:
        sid, nome = situacoes.get((r.get("pedido_bling") or "").strip(), (None, None))
        r["situacao_bling_id"], r["situacao_bling_nome"] = sid, nome

    return [DevolutionLookupOut.model_validate({k: v for k, v in r.items() if not k.startswith("_")}) for r in expanded]


async def pecas_do_pedido(
    session: AsyncSession,
    pedido: str,
    *,
    lojas: set[str] | None = None,
    exato: bool = False,
) -> list[dict]:
    """As peças (unidades, com kit aberto em componentes) dos pedidos que a
    busca acha, com `ja_devolvido` marcado nas que já têm lançamento. É a
    conta da janela de lançamento ("falta lançar"). `exato` = só o nº do
    Bling, sem CEP/plataforma/nome (o "resolve sozinho" do painel novo usa).
    Só enxerga pedido nas situações da `vw_devolucoes`."""
    q_like = f"%{pedido}%"
    # Termo só de dígitos é nº de pedido/CEP: não buscar dentro do nome do
    # destinatário, pois nicknames de marketplace embutem datas/números que
    # casariam por substring e trariam pedidos de outros clientes.
    name_clause = "" if pedido.isdigit() else "OR v.nome_destinatario ILIKE :q_like"
    busca = (
        "v.pedido_bling::text = :pedido"
        if exato
        else f"""v.pedido_bling::text = :pedido
                        OR v.pedido_marketplace::text = :pedido
                        OR v.cep_destino ILIKE :q_like
                        {name_clause}"""
    )
    params: dict = {"pedido": pedido, "q_like": q_like}
    loja_clause = ""
    if lojas is not None:
        loja_clause = "AND v.bling_loja_id::text = ANY(:lojas)"
        params["lojas"] = sorted(lojas)
    rows = (
        await session.execute(
            text(
                f"""
                SELECT t.* FROM (
                    SELECT
                        v.data,
                        v.pedido_bling::text AS pedido_bling,
                        v.pedido_marketplace::text AS pedido_marketplace,
                        COALESCE(NULLIF(btrim(v.loja_nome), ''), 'Loja ' || v.bling_loja_id, 'Sem loja') AS conta,
                        v.sku,
                        v.produto AS produtos,
                        1 AS quantidade,
                        COALESCE(bo.preco_custo::numeric, 0)::double precision AS custo_produto,
                        v.nome_destinatario,
                        v.cep_destino,
                        v.endereco_destino,
                        v.numero_destino,
                        v.complemento_destino,
                        v.bairro_destino,
                        v.cidade_destino,
                        v.uf_destino,
                        gs.unit_num AS _unit_num,
                        -- Limita por nº de PEDIDOS (proteção p/ buscas fuzzy por
                        -- CEP/nome), nunca por unidade: um pedido grande precisa
                        -- voltar com todas as unidades.
                        DENSE_RANK() OVER (
                            ORDER BY v.data DESC NULLS LAST, v.pedido_bling
                        ) AS _pedido_rank
                    FROM "{SCHEMA}".vw_devolucoes v
                    LEFT JOIN "{SCHEMA}".bling_orders bo ON bo.id = v.bling_order_item_id
                    CROSS JOIN generate_series(1, GREATEST(1, COALESCE(v.quantidade::int, 1))) gs(unit_num)
                    WHERE (
                        {busca}
                    )
                    {loja_clause}
                ) t
                WHERE t._pedido_rank <= 50
                ORDER BY t.data DESC NULLS LAST, t.pedido_bling, t.sku, t._unit_num
                """  # noqa: S608
            ),
            params,
        )
    ).mappings().all()

    exploded_kits = await _split_kit_composition(session, [dict(r) for r in rows])
    expanded = _split_mala_sizes(_split_compound_skus(exploded_kits))

    part_skus = sorted({
        s for r in expanded
        if (s := (r["sku"] or "").strip().lower())
    })
    base_skus = sorted({
        base for sku in part_skus
        if (base := _sku_base(sku).strip().lower()) and base != sku
    })
    products: dict[str, dict] = {}
    base_products: dict[str, dict] = {}
    if part_skus:
        prod_rows = (
            await session.execute(
                text(
                    f"""
                    SELECT DISTINCT ON (lower(btrim(sku)))
                        lower(btrim(sku)) AS k,
                        name,
                        cost_price::double precision AS cost_price
                    FROM "{SCHEMA}".products
                    WHERE lower(btrim(sku)) = ANY(:keys)
                    ORDER BY lower(btrim(sku)), situacao = 'A' DESC NULLS LAST,
                             updated_at DESC NULLS LAST
                    """  # noqa: S608
                ),
                {"keys": part_skus},
            )
        ).mappings().all()
        products = {p["k"]: dict(p) for p in prod_rows}
    if base_skus:
        base_rows = (
            await session.execute(
                text(
                    f"""
                    SELECT DISTINCT ON (lower(split_part(btrim(sku), '.', 1)))
                        lower(split_part(btrim(sku), '.', 1)) AS k,
                        name
                    FROM "{SCHEMA}".products
                    WHERE lower(split_part(btrim(sku), '.', 1)) = ANY(:keys)
                      AND btrim(sku) NOT LIKE '%+%'
                      AND (formato IS NULL OR formato <> 'E')
                    ORDER BY
                        lower(split_part(btrim(sku), '.', 1)),
                        situacao = 'A' DESC NULLS LAST,
                        (name ILIKE '%USADO%' OR name ILIKE '%AVULSO%') ASC,
                        sku
                    """  # noqa: S608
                ),
                {"keys": base_skus},
            )
        ).mappings().all()
        base_products = {p["k"]: dict(p) for p in base_rows}

    for r in expanded:
        sku_key = (r["sku"] or "").strip().lower()
        prod = products.get(sku_key)
        if prod:
            r["produtos"] = prod["name"]
            # Custo do catálogo é autoritativo p/ componentes de kit/split; p/ SKU
            # simples ele só preenche quando o pedido não trouxe custo (preco_custo
            # nulo/0 — ex.: pedidos de Manutenção criados sem custo no Bling).
            if prod["cost_price"] is not None and (
                r.get("_compound") or not r.get("custo_produto")
            ):
                r["custo_produto"] = prod["cost_price"]
        elif fallback := base_products.get(_sku_base(sku_key).strip().lower()):
            r["produtos"] = fallback["name"]

    # Marca itens que JÁ têm devolução lançada (por pedido+sku) para o front
    # esmaecer. Antes o "já feito" olhava só a página carregada da tabela, então
    # um item devolvido cedo (empurrado pra fora da página) reaparecia como
    # disponível — ex.: acessórios de um kit lançados antes do item principal.
    # Conta por UNIDADE, não por SKU (302146, 05/11): kit com 3 malas b056.24,
    # uma linha excluída para relançar como Usado — com o "já feito" por
    # pedido+sku as 3 ficavam esmaecidas e a excluída não voltava.
    pedidos = sorted({p for r in expanded if (p := (r.get("pedido_bling") or "").strip())})
    lancadas: dict[tuple[str, str], list[float | None]] = {}
    if pedidos:
        dev_rows = (
            await session.execute(
                text(
                    f"""
                    SELECT pedido_bling::text AS pedido_bling,
                           COALESCE(sku, '') AS sku,
                           custo_produto::double precision AS custo,
                           GREATEST(1, COALESCE(quantidade, 1)) AS qtd
                    FROM "{SCHEMA}".devolutions
                    WHERE pedido_bling::text = ANY(:pedidos)
                    """  # noqa: S608
                ),
                {"pedidos": pedidos},
            )
        ).mappings().all()
        for d in dev_rows:
            # SKU limpo do mesmo jeito que o das linhas (strip do Python tira
            # TAB/NBSP; o btrim do banco não).
            chave = ((d["pedido_bling"] or "").strip(), d["sku"].strip().lower())
            lancadas.setdefault(chave, []).extend([d["custo"]] * int(d["qtd"]))
    _marcar_unidades_lancadas(expanded, lancadas)
    return expanded


def _marcar_unidades_lancadas(
    rows: list[dict], lancadas: dict[tuple[str, str], list[float | None]]
) -> None:
    """Marca `ja_devolvido` em N unidades de cada pedido+sku, N = unidades já
    lançadas. Primeiro as de custo igual ao da linha lançada (no kit + avulsa
    do 302146 o custo é o que separa as unidades: a que sobra é a excluída),
    depois as restantes na ordem."""
    por_chave: dict[tuple[str, str], list[dict]] = {}
    for r in rows:
        r["ja_devolvido"] = False
        chave = ((r.get("pedido_bling") or "").strip(), (r.get("sku") or "").strip().lower())
        por_chave.setdefault(chave, []).append(r)
    for chave, unidades in por_chave.items():
        custos = list(lancadas.get(chave, []))
        if not custos:
            continue
        sem_custo = 0
        for custo in custos:
            par = None
            if custo is not None:
                par = next(
                    (
                        u for u in unidades
                        if not u["ja_devolvido"]
                        and u.get("custo_produto") is not None
                        and abs(float(u["custo_produto"]) - custo) < 0.005
                    ),
                    None,
                )
            if par is None:
                sem_custo += 1
            else:
                par["ja_devolvido"] = True
        for u in unidades:
            if sem_custo <= 0:
                break
            if not u["ja_devolvido"]:
                u["ja_devolvido"] = True
                sem_custo -= 1


async def _kit_components_for_skus(
    session: AsyncSession, skus: set[str]
) -> dict[str, list[dict]]:
    """Mapeia SKU de kit (lower/trim) → lista de componentes a partir do cache
    `bling_kit_components`. Cada componente: {sku, name, cost, qty}. Casado pelo
    `bling_product_id` do kit e do componente na tabela `products`."""
    if not skus:
        return {}
    rows = (
        await session.execute(
            text(
                f"""
                SELECT
                    lower(btrim(kp.sku)) AS kit_sku,
                    cp.sku               AS comp_sku,
                    cp.name              AS comp_name,
                    cp.cost_price        AS comp_cost,
                    kc.quantidade        AS qty,
                    kc.component_bling_product_id AS comp_bid
                FROM "{SCHEMA}".bling_kit_components kc
                JOIN "{SCHEMA}".products kp ON kp.bling_product_id = kc.kit_bling_product_id
                JOIN "{SCHEMA}".products cp ON cp.bling_product_id = kc.component_bling_product_id
                WHERE lower(btrim(kp.sku)) = ANY(:skus)
                ORDER BY kit_sku, cp.sku
                """  # noqa: S608
            ),
            {"skus": sorted(skus)},
        )
    ).mappings().all()
    out: dict[str, list[dict]] = {}
    for r in rows:
        out.setdefault(r["kit_sku"], []).append({
            "sku": r["comp_sku"],
            "name": r["comp_name"],
            "cost": r["comp_cost"],
            "qty": r["qty"],
            "bid": r["comp_bid"],
        })
    return out


_TAMANHO_INICIAL_RE = re.compile(r"^([0-9]+)")


def _tamanhos_sem_peca(kit_sku: str, comps: list[dict]) -> list[str]:
    """Kit de mala cujo SKU diz os tamanhos (`b027.12.24` = 12 + 24) e cuja
    composição ATUAL no Bling perdeu um deles. Acontece quando a peça é
    excluída no Bling depois da venda: o Bling tira a peça da estrutura do kit
    e o cache `bling_kit_components` fica só com o resto (308307, 25/11/2026:
    a b027.24, excluída em 18/11, sumiu do kit b027.12.24 e a devolução só
    mostrava a mala 12; 16 de 719 kits de mala estavam assim).

    Devolve os SKUs `base.tamanho` que faltam, um por unidade, na ordem do
    SKU. O tamanho casa pelas peças da MESMA base (`b027.24us` vale como 24).
    SKU que não é de mala com tamanhos → nada.

    Só acrescenta quando a composição tem MENOS peças (de qualquer base,
    somando a quantidade) do que tamanhos no SKU, e o buraco é exatamente o
    número de tamanhos sem par. Peça RENOMEADA no Bling continua na
    composição com outro SKU (revisão de 25/11: a b028.24 virou
    `z002800.mala`, mesmo id, nos 4 kits b028.*.24) e não vira peça a mais;
    conta que não fecha é ambígua e fica como estava."""
    partes = (kit_sku or "").strip().lower().split(".")
    if not (
        len(partes) >= 3
        and _MALA_BASE_RE.match(partes[0])
        and all(_MALA_SIZE_RE.match(p) for p in partes[1:])
    ):
        return []
    base = partes[0]
    tem: dict[str, int] = {}
    for c in comps:
        cp = (c.get("sku") or "").strip().lower().split(".")
        m = _TAMANHO_INICIAL_RE.match(cp[1]) if len(cp) >= 2 and cp[0] == base else None
        if m:
            tem[m.group(1)] = tem.get(m.group(1), 0) + max(1, int(c.get("qty") or 1))
    faltam: list[str] = []
    for t in partes[1:]:
        if tem.get(t, 0) > 0:
            tem[t] -= 1
        else:
            faltam.append(f"{base}.{t}")
    pecas = sum(max(1, int(c.get("qty") or 1)) for c in comps)
    buraco = (len(partes) - 1) - pecas
    if buraco <= 0 or len(faltam) != buraco:
        return []
    return faltam


async def _faltam_no_catalogo(
    session: AsyncSession, faltam: list[str], comps: list[dict]
) -> list[str]:
    """Das peças que faltam, só as que existem no catálogo `products` (em
    qualquer situação, inclusive excluída 'E') com id do Bling FORA da
    composição de hoje. Peça que nunca foi cadastrada ou que é a mesma de um
    componente (renomeada) não entra: sem ela no catálogo não há nome, custo
    nem produto para a entrada no estoque."""
    if not faltam:
        return []
    ids_do_kit = {int(c["bid"]) for c in comps if c.get("bid") is not None}
    rows = (
        await session.execute(
            text(
                f"""
                SELECT lower(btrim(sku)) AS k, bling_product_id AS bid
                FROM "{SCHEMA}".products
                WHERE lower(btrim(sku)) = ANY(:keys)
                """  # noqa: S608
            ),
            {"keys": sorted(set(faltam))},
        )
    ).mappings().all()
    ids_por_sku: dict[str, set[int | None]] = {}
    for p in rows:
        ids_por_sku.setdefault(p["k"], set()).add(
            int(p["bid"]) if p["bid"] is not None else None
        )
    return [s for s in faltam if s in ids_por_sku and not (ids_por_sku[s] & ids_do_kit)]


async def _split_kit_composition(
    session: AsyncSession, rows: list[dict]
) -> list[dict]:
    """Explode linhas cujo SKU é um kit composto (formato='E') nos componentes
    individuais, usando o cache `bling_kit_components`. Uma linha-unidade por
    componente × quantidade (ex.: `b011` → b011.8, b011.12, b011.12, b011.18,
    b011.20, b011.24). Faz loop pra resolver kits aninhados (componente que é
    ele mesmo um kit); kits ausentes do cache caem nos splitters de string.

    A composição de um SKU base (ex.: `b011`) ou nomeado (`b011.kit5`) não está
    na string — vive na estrutura do Bling — então esse passo roda ANTES dos
    splitters por string, que ficam no-op sobre os componentes simples."""
    work = list(rows)
    for _ in range(5):  # teto de profundidade p/ kits aninhados
        skus = {
            s for r in work
            if (s := (r.get("sku") or "").strip().lower())
        }
        comp_map = await _kit_components_for_skus(session, skus)
        if not comp_map:
            break
        out: list[dict] = []
        changed = False
        for r in work:
            comps = comp_map.get((r.get("sku") or "").strip().lower())
            if not comps:
                out.append(r)
                continue
            changed = True
            base_cost = r.get("custo_produto") or 0.0
            for c in comps:
                cost = float(c["cost"]) if c["cost"] is not None else base_cost
                for _u in range(max(1, int(c["qty"] or 1))):
                    out.append({
                        **r,
                        "sku": c["sku"],
                        "produtos": c["name"] or r.get("produtos"),
                        "custo_produto": cost,
                        "quantidade": 1,
                        "_compound": True,
                    })
            # Peça que o SKU do kit diz ter e a composição de HOJE perdeu
            # (excluída no Bling depois da venda): volta como unidade própria.
            faltam = await _faltam_no_catalogo(
                session, _tamanhos_sem_peca(r.get("sku") or "", comps), comps
            )
            if faltam:
                logger.info(
                    "devolucao_kit_peca_fora_da_composicao",
                    pedido_bling=r.get("pedido_bling"), kit=r.get("sku"), faltam=faltam,
                )
                # Custo: o do catálogo entra depois (linha `_compound`); este é
                # só o fallback: o custo do kit menos o das peças presentes
                # (308307: 167 − 41 = 126); sem todos os custos, divide pelos
                # tamanhos, igual ao `_split_mala_sizes`.
                tamanhos = len((r.get("sku") or "").strip().split(".")) - 1
                custos = [
                    float(c["cost"]) * max(1, int(c["qty"] or 1))
                    for c in comps if c["cost"] is not None
                ]
                resto = base_cost - sum(custos) if len(custos) == len(comps) else 0.0
                if base_cost and resto > 0:
                    fallback = resto / len(faltam)
                elif base_cost and tamanhos > 0:
                    fallback = base_cost / tamanhos
                else:
                    fallback = base_cost
                for sku_falta in faltam:
                    out.append({
                        **r,
                        "sku": sku_falta,
                        "produtos": r.get("produtos"),
                        "custo_produto": fallback,
                        "quantidade": 1,
                        "_compound": True,
                    })
        work = out
        if not changed:
            break
    return work


def _split_compound_skus(rows: list[dict]) -> list[dict]:
    """Expand rows whose SKU is a '+'-joined kit into one row per component SKU.

    Component name/cost are resolved later from the products table; the split
    cost here is only a fallback for components missing from the catalog.
    """
    out: list[dict] = []
    for row in rows:
        sku = (row.get("sku") or "").strip()
        if "+" in sku:
            parts = [p.strip() for p in sku.split("+") if p.strip()]
            if len(parts) > 1:
                base_cost = row.get("custo_produto") or 0.0
                split_cost = base_cost / len(parts) if base_cost else base_cost
                for part in parts:
                    out.append({**row, "sku": part, "custo_produto": split_cost, "_compound": True})
                continue
        out.append(row)
    return out


_MALA_BASE_RE = re.compile(r"^b[0-9]", re.IGNORECASE)
_MALA_SIZE_RE = re.compile(r"^[0-9]+$")


def _split_mala_sizes(rows: list[dict]) -> list[dict]:
    """Mala com vários tamanhos no SKU é, na verdade, várias malas distintas.

    `b004.12.18` = base `b004` + tamanhos `12` e `18` → duas malas separadas
    `b004.12` e `b004.18`, uma linha por tamanho. Só dispara quando a base é
    de mala (`b` + dígito) e TODOS os segmentos após a base são numéricos
    (tamanho) — assim sufixos regionais (`.sp`, `.us`…) nunca são divididos.
    Nome/custo de cada tamanho são resolvidos depois na tabela products; o
    custo dividido aqui é só fallback.
    """
    out: list[dict] = []
    for row in rows:
        sku = (row.get("sku") or "").strip()
        parts = sku.split(".")
        if (
            len(parts) >= 3
            and _MALA_BASE_RE.match(parts[0])
            and all(_MALA_SIZE_RE.match(p) for p in parts[1:])
        ):
            base = parts[0]
            sizes = parts[1:]
            base_cost = row.get("custo_produto") or 0.0
            split_cost = base_cost / len(sizes) if base_cost else base_cost
            for size in sizes:
                out.append({**row, "sku": f"{base}.{size}", "custo_produto": split_cost, "_compound": True})
            continue
        out.append(row)
    return out


@router.get("/product-search", response_model=list[DevolutionProductOut])
async def search_products(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("devolucoes", "view"))],
    q: str = Query(..., min_length=1),
    limit: int = Query(20, ge=1, le=50),
) -> list[DevolutionProductOut]:
    """Busca produtos por SKU/nome para o modal de troca (Modal 1).
    Só ativos (NULL=desconhecido passa); ordenado por SKU. Apenas produtos
    SIMPLES — kits/compostos (formato='E' ou SKU com '+') não voltam ao estoque
    como unidade, então ficam de fora da busca."""
    q = q.strip()
    if not q:
        return []
    like = f"%{q}%"
    rows = (
        await session.execute(
            select(
                Product.sku, Product.name, Product.cost_price,
                Product.saldo_virtual_total, Product.stock,
            )
            .where(or_(Product.sku.ilike(like), Product.name.ilike(like)))
            .where(or_(Product.situacao == "A", Product.situacao.is_(None)))
            # Só simples: exclui composto explícito (formato='E') e SKUs '+'
            # com flag de simples errada (NULL=desconhecido passa).
            .where(or_(Product.formato.is_(None), Product.formato != "E"))
            .where(Product.sku.notlike("%+%"))
            .order_by(Product.sku)
            .limit(limit)
        )
    ).all()
    return [
        DevolutionProductOut(
            sku=r.sku,
            name=r.name,
            cost_price=float(r.cost_price) if r.cost_price is not None else None,
            # `stock` (webhook) já é o saldoVirtualTotal; `saldo_virtual_total`
            # (refresh explícito) é NULL nos avulsos z criados na devolução —
            # cai no stock pra não exibir "—".
            saldo_virtual_total=(
                r.saldo_virtual_total if r.saldo_virtual_total is not None else r.stock
            ),
        )
        for r in rows
    ]


def _respostas_do_novo(bruto: Any) -> dict[str, Any] | None:
    """07/12/2026 (M-596): as respostas da janela "Criar novo" (o `campos` da confirmação), limpas;
    nenhuma = None. A que não serve: 422 {code, message, campo}."""
    try:
        limpas = devolucao_produto_novo.limpar_respostas(bruto)
    except devolucao_produto_novo.RespostaInvalidaError as e:
        raise HTTPException(422, detail=e.detail()) from None
    return limpas or None


async def _exigir_campos_do_novo(session: AsyncSession, row: Devolution) -> None:
    """07/12/2026 (M-596): a pessoa confirmou "Criar novo" (`estoque_nova_tag`) e o código ainda
    não existe: faltando algum dos 11 campos obrigatórios, 422 {code "falta_preencher", message
    "Falta preencher: Cor, NCM. Nada foi criado.", faltam} ANTES de gravar ou criar qualquer coisa
    (só leitura). O Usado sem escolha (sem a janela) não passa aqui: sem os campos, nada é criado e
    a linha fica "falhou" com o mesmo aviso (services/devolution_stock_return).

    07/12/2026 (M-596, revisão): menos quando há uma entrada anterior a estornar antes (PATCH que
    troca a condição, Tentar de novo): a linha sem escolha (o Usado sem o ".us" no Bling, o sufixo
    do modal antigo sem o código) que vai criar um z também é conferida aqui. Antes o estorno saía
    no Bling e só depois a criação era recusada: a unidade ficava fora do estoque."""
    codigo: str | None = None
    if row.estoque_nova_tag:
        codigo = codigo_criado(row)
        if (row.estoque_destino_sku or "").strip() and codigo is None:
            return  # voltar num produto que já existe
        if (
            codigo is not None
            and codigo == (row.estoque_mov_sku or "").strip()
            and row.estoque_mov_bling_id is not None
        ):
            # 07/12/2026 (M-596, acabamento): a entrada anterior foi nesse código e é (ou já foi)
            # estornada antes de lançar: quem lança cria OUTRO código (_create_z_product).
            codigo = None
        if codigo is not None and await _codigo_ja_criado(session, codigo):
            return  # o código já foi criado: a nova tentativa só lança nele
    elif estorno_pendente(row):
        # 07/12/2026 (M-596, revisão): o Bling sem responder à consulta do ".us" (ou do sufixo) é
        # erro temporário, como o ERP fora: 503 antes de estornar ou gravar qualquer coisa. Antes
        # valia "vai criar" e a pessoa via "Falta preencher: Cor" sem faltar nada de verdade.
        try:
            cria = await cria_codigo_sem_escolha(session, row)
        except BlingSemRespostaError:
            raise HTTPException(
                503, detail={"code": ERRO_BLING_FORA, "message": MSG_BLING_FORA}
            ) from None
        if not cria:
            return
    else:
        return
    efetivos = sku_e_condicao_efetivos(row)
    if efetivos is None:
        return
    sku, condicao = efetivos
    try:
        ficha = await devolucao_produto_novo.montar(
            session,
            sku,
            condicao == "Usado",
            custo_linha=row.custo_produto,
            respostas=row.estoque_novo_campos,
            codigo=codigo,
            produtos_linha=row.produtos,
        )
    except devolucao_produto_novo.RespostaInvalidaError as e:
        raise HTTPException(422, detail=e.detail()) from None
    if ficha.erp_fora:
        # 07/12/2026 (M-596, acabamento): erro temporário, não "Falta preencher: NCM".
        raise HTTPException(
            503,
            detail={
                "code": devolucao_produto_novo.ERRO_ERP_FORA,
                "message": devolucao_produto_novo.MSG_ERP_FORA,
            },
        )
    if ficha.faltam:
        raise HTTPException(422, detail=ficha.erro())


async def _codigo_ja_criado(session: AsyncSession, codigo: str) -> bool:
    """07/12/2026 (M-596, acabamento): o código z que a devolução reservou já existe? Em
    `products` ou, sem ele lá (a linha local não nasceu), no Bling — como `_create_z_product`, que
    então só lança. O Bling sem responder: não se sabe, e os campos são conferidos.

    07/12/2026 (M-596, revisão): o Bling com sessão própria (`cliente_bling_a_parte`): a
    renovação do token no meio dava commit na sessão da requisição e gravava a condição/devolver
    estoque nova antes de ela decidir (um 422 depois deixava a linha lançada sem a entrada)."""
    if await _local_bling_product_id(session, codigo):
        return True
    from app.services import devolution_stock_return as dsr

    try:
        async with dsr.cliente_bling_a_parte() as client:
            return client is not None and await dsr._id_no_bling(client, codigo) is not None
    except Exception as exc:  # noqa: BLE001
        logger.warning("devolucao_codigo_reservado_sem_bling", sku=codigo, error=str(exc))
        return False


@router.get("/sku-suffixes", response_model=SkuSuffixesOut)
async def sku_suffixes(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("devolucoes", "view"))],
    sku: str = Query(..., min_length=1),
    condicao: str = Query("Novo"),
    custo: float | None = Query(None),
    produtos: str | None = Query(None),
) -> SkuSuffixesOut:
    """Para a janela de devolver ao estoque: dado um SKU, diz quais estoques dele já
    existem em products (a base e cada `base.<suffix>`; Usado só entra no `.us` e em
    produto salvado) e, em `novo`, o código que "Criar novo" criaria. M-596: com os 11
    campos obrigatórios, os que faltam e as listas da janela (`custo` = o da linha;
    `produtos` = o texto "produtos" da linha, o Nome sem o do original — M-596, acabamento)."""
    base = _sku_base(sku.strip())
    candidates = {base: "", **{f"{base}.{s}": s for s in _SUFFIX_TAGS}}
    rows = (
        await session.execute(
            select(Product.sku, Product.name)
            .where(func.lower(Product.sku).in_([k.lower() for k in candidates]))
            # Inativo/Excluído não pode receber entrada de estoque; NULL=desconhecido passa.
            .where(or_(Product.situacao == "A", Product.situacao.is_(None)))
        )
    ).all()
    leitor = await produto_condicao.carregar_leitor(session, candidates)
    found = {
        r.sku.lower(): r.name
        for r in rows
        if condicao != "Usado"
        or r.sku.lower().endswith(".us")
        or leitor.eh_salvado(r.sku, r.name)
    }
    variants = [
        SkuSuffixVariant(
            suffix=suffix,
            sku=full_sku,
            name=found.get(full_sku.lower()),
            exists=full_sku.lower() in found,
        )
        for full_sku, suffix in candidates.items()
    ]
    return SkuSuffixesOut(
        base=base,
        allowed_suffixes=list(_SUFFIX_TAGS),
        variants=variants,
        novo=await previa_codigo_novo(
            session, sku.strip(), condicao, custo=custo, produtos=produtos
        ),
    )


@router.post("/stock-correction", response_model=BlingStockResultOut)
async def stock_correction(
    body: StockCorrectionIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("devolucoes", "edit"))],
) -> BlingStockResultOut:
    """Correção manual de estoque: adiciona unidades de um SKU ao estoque Bling
    reaproveitando a MESMA lógica de devolução (Novo/Usado → bin existente ou
    código novo), porém SEM gravar registro de devolução nem alterar
    a situação de nenhum pedido."""
    condicao = body.condicao_produto
    _recusar_trocado(condicao)
    if condicao not in _STOCK_TRIGGER_CONDICOES:
        raise HTTPException(
            422,
            detail={
                "code": "condicao_invalida",
                "message": f"Condição {condicao!r} não dispara estoque",
            },
        )
    # Linha transiente (NÃO adicionada à sessão): só carrega os campos que
    # return_product_to_bling_stock lê. Nada é persistido.
    row = Devolution(
        conta="Correção de Estoque",
        sku=body.sku,
        produtos=body.produtos,
        custo_produto=body.custo_produto,
        condicao_produto=condicao,
        quantidade=body.quantidade or 1,
        troca_condicao=body.troca_condicao,
        estoque_suffix=body.estoque_suffix,
        estoque_destino_sku=body.estoque_destino_sku,
        estoque_nova_tag=body.estoque_nova_tag,
        estoque_novo_campos=_respostas_do_novo(body.estoque_novo_campos),
        manutencao_destino=body.manutencao_destino,
    )
    # M-596: "Criar novo" sem os campos obrigatórios: nada é criado nem lançado.
    await _exigir_campos_do_novo(session, row)
    sr = await return_product_to_bling_stock(session, row, obs_override=body.observacao)
    if sr is None:
        raise HTTPException(
            422,
            detail={"code": "no_stock_action", "message": "Nenhuma ação de estoque para essa condição"},
        )
    if sr.get("action") == ACAO_FALTAM_CAMPOS:
        # M-596: o Usado sem escolha ia criar um código sem os campos: recusa, sem criar nada e
        # sem mexer no estoque, com o mesmo aviso.
        raise HTTPException(
            422,
            detail={
                "code": "falta_preencher",
                "message": sr.get("message"),
                "faltam": sr.get("faltam") or [],
            },
        )
    if sr.get("produto_criado") and not sr.get("incerto"):
        sr = {
            **sr,
            "message": (
                f"{sr.get('message', '').split(' O produto ')[0]} O produto {sr.get('sku')} foi "
                "criado sem estoque: na próxima correção escolha \"Voltar num produto "
                f"existente\" → {sr.get('sku')} (não crie outro z)."
            ),
        }
    if sr.get("incerto"):
        # Aqui não há linha para o worker conferir (revisão de 15/10): quem
        # confere é a pessoa, no extrato, antes de repetir. O ERP acerta depois.
        # 07/12/2026 (M-596, revisão): no código que acabou de ser criado, a entrada do ERP já
        # ficou guardada com a Categoria dele (`erp_guardado`); guardar outra sem ela, não.
        if not sr.get("erp_guardado"):
            await devolucao_erp.entrada(
                sr.get("sku"),
                row.quantidade,
                body.observacao or _obs(row),
                espera=CONFERIR_JANELA.total_seconds(),
            )
        sr = {
            **sr,
            "action": "unconfirmed_correcao",
            "message": (
                "O Bling respondeu com erro depois de receber — a entrada pode ter "
                f"acontecido. Confira o extrato do SKU {sr.get('sku') or body.sku} "
                "antes de lançar de novo."
            ),
        }
    logger.info(
        "stock_correction_done",
        sku=body.sku, condicao=condicao, qty=body.quantidade,
        action=sr.get("action"), ok=sr.get("ok"),
    )
    return BlingStockResultOut(**sr)


@router.post("", response_model=DevolutionOut, status_code=status.HTTP_201_CREATED)
async def create_devolution(
    body: DevolutionCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("devolucoes", "edit"))],
) -> DevolutionOut:
    # Equipe de vendas: pedido de loja de outra equipe não se lança (antes de
    # qualquer trava ou efeito — estoque, reembolso, situação, chamado).
    await _exigir_lancamento_da_equipe(
        session, await resolve_team_scope(session, user), body.pedido_bling, body.conta
    )
    from app.services.devolucao_pecas import tem_pecas

    _recusar_peca_do_pedidos(tem=await tem_pecas(session, body.pedido_bling))
    _recusar_trocado(body.condicao_produto)
    # Estoque no ADD: Novo/Usado sempre processam (automático). Manutenção
    # só processa se o operador ligou o toggle no rascunho (já decidiu Novo/Usado/
    # Sucata no modal). Extraviado e Sucata (condição) nunca devolvem estoque.
    devolver_no_add = bool(body.devolver_estoque) and body.condicao_produto in (
        "Novo",
        "Usado",
        "Manutenção",
    )
    row = Devolution(
        data=body.data,
        pedido_bling=body.pedido_bling,
        pedido_marketplace=body.pedido_marketplace,
        conta=body.conta,
        sku=body.sku,
        produtos=body.produtos,
        custo_produto=body.custo_produto,
        condicao_produto=body.condicao_produto,
        link_abertura=body.link_abertura,
        reembolso=body.reembolso,
        motivo_devolucao=body.motivo_devolucao,
        link_envio=body.link_envio,
        custo_manutencao=body.custo_manutencao,
        tecnico=body.tecnico,
        devolver_estoque=devolver_no_add,
        observacao=body.observacao,
        troca_condicao=body.troca_condicao,
        estoque_suffix=body.estoque_suffix,
        quantidade=body.quantidade or 1,
        estoque_destino_sku=body.estoque_destino_sku,
        estoque_nova_tag=body.estoque_nova_tag,
        estoque_novo_campos=_respostas_do_novo(body.estoque_novo_campos),
        manutencao_destino=body.manutencao_destino,
        tag=_sku_tag(body.sku, await z_do_centro(session)),
        data_devolvido_estoque=datetime.now(UTC) if devolver_no_add else None,
    )
    if _custo_e_tecnico_preenchidos(row):
        row.reembolso = True
    await _exigir_video_fraude(session, row)
    _exigir_link_envio(row)
    await _exigir_link_envio_mega(session, row, anterior=None)
    # M-596: vai lançar com "Criar novo" e falta campo obrigatório: 422, nada é gravado.
    if body.condicao_produto in ("Novo", "Usado") or (
        body.condicao_produto == "Manutenção" and devolver_no_add
    ):
        await _exigir_campos_do_novo(session, row)
    session.add(row)
    if body.condicao_produto in _REFUND_CONDICOES:
        _maybe_create_refund(session, row, body.condicao_produto)
    await session.commit()
    await session.refresh(row)
    # Custo de manutenção informado no ADD entra como débito (negativo) no reembolso
    # do refund recém-criado.
    if body.condicao_produto == "Manutenção" and (row.custo_manutencao or 0):
        await _sync_manutencao_to_refund(session, row, row.custo_manutencao or 0)
        await session.commit()
        await session.refresh(row)
    # Prazo (30 dias da inserção) só para Manutenção.
    if body.condicao_produto == "Manutenção" and row.prazo is None:
        row.prazo = row.created_at + timedelta(days=30)
        await session.commit()
        await session.refresh(row)
    # Motivo que pede chamado já no lançamento → registra o chamado sozinho e,
    # se for ML, abre no Mercado Livre (services/chamados_devolucao; dedupe por
    # pedido lá dentro).
    await _chamado_devolucao_apos_commit(session, row)
    logger.info("devolution_created", id=str(row.id), pedido_bling=row.pedido_bling)
    out = DevolutionOut.model_validate(row)

    # Gatilho no ADD: Novo/Usado processam estoque sempre. Manutenção só
    # quando o toggle veio ligado (devolver_no_add). Extraviado/Sucata não mexem no estoque.
    condicao = body.condicao_produto
    should_stock = condicao in ("Novo", "Usado") or (
        condicao == "Manutenção" and devolver_no_add
    )
    if should_stock:
        changed = False
        if not row.devolver_estoque:
            row.devolver_estoque = True
            changed = True
        if row.data_devolvido_estoque is None:
            row.data_devolvido_estoque = datetime.now(UTC)
            changed = True
        # Manutenção que volta ao estoque já passou em manutenção (inclui Sucata).
        if condicao == "Manutenção" and not row.manutencao:
            row.manutencao = True
            changed = True
        if changed:
            await session.commit()
            await session.refresh(row)
            out = DevolutionOut.model_validate(row)
    if should_stock:
        inicio = datetime.now(UTC)
        sr = await return_product_to_bling_stock(session, row)
        # Resultado na linha (0421): ok + movimento p/ estorno, falhou com o
        # motivo, ou conferindo quando o Bling respondeu erro depois de receber.
        registrar_resultado_estoque(row, sr, inicio=inicio)
        await session.commit()
        await session.refresh(row)
        out = DevolutionOut.model_validate(row)
        if sr is not None:
            out.bling_stock_result = BlingStockResultOut(**sr)
    # Situação do pedido: Extraviado, Sucata e Manutenção patcham já no add;
    # Novo/Usado quando processam o estoque.
    if (condicao in ("Extraviado", "Sucata", "Manutenção") or should_stock) and row.pedido_bling:
        await apply_order_situacao(session, row.pedido_bling, actor_id=user.id)
        await session.commit()  # persiste a linha de auditoria de situação
    return await _completar_out(session, row, out)


@router.patch("/{devolution_id}", response_model=DevolutionOut)
async def patch_devolution(
    devolution_id: UUID,
    body: DevolutionPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("devolucoes", "edit"))],
) -> DevolutionOut:
    # FOR UPDATE: um "Tentar de novo" (ou outro save) da mesma linha espera —
    # senão os dois lançavam a entrada (revisão de 15/10).
    row = (
        await session.execute(
            select(Devolution).where(Devolution.id == devolution_id).with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(404, detail={"code": "devolution_not_found"})
    escopo = await resolve_team_scope(session, user)
    await _exigir_devolucao_da_equipe(session, escopo, row.id)
    _recusar_peca_do_pedidos(row)

    data = body.model_dump(exclude_unset=True)
    if data.get("conta") is None and "conta" in data:
        raise HTTPException(422, detail={"code": "conta_required"})
    # M-1040: só a condição que MUDA para Trocado; a linha antiga Trocado segue editável.
    if "condicao_produto" in data and data["condicao_produto"] != row.condicao_produto:
        _recusar_trocado(data["condicao_produto"])
    if "estoque_novo_campos" in data:  # M-596
        data["estoque_novo_campos"] = _respostas_do_novo(data["estoque_novo_campos"])
    # Trocar o pedido ou a conta não pode levar a linha para outra equipe (a
    # tela não manda nenhum dos dois; só a API). Pedido novo: a regra do
    # lançamento. Conta nova: de loja da equipe — escrita à mão, ela passaria
    # a mostrar a linha para a equipe dona daquela conta.
    novo_pedido = data["pedido_bling"] if "pedido_bling" in data else row.pedido_bling
    nova_conta = data["conta"] if "conta" in data else row.conta
    if novo_pedido != row.pedido_bling:
        await _exigir_lancamento_da_equipe(session, escopo, novo_pedido, nova_conta)
    if nova_conta != row.conta and not conta_no_escopo(escopo, None, nova_conta):
        raise _erro_conta_fora_da_equipe(nova_conta)
    # Entrada sendo conferida no Bling (respondeu erro depois de receber):
    # mexer no que define o estoque agora lançaria de novo ou deixaria a
    # entrada sem dono — espera a conferência (até 10 min).
    mexe_no_estoque = any(
        k in data and data[k] != getattr(row, k) for k in _CAMPOS_DO_ESTOQUE
    )
    # M-695: finalizado pela subaba Manutenção do Pedidos, o destino e a entrada são de lá:
    # trocar a condição, o destino (manutencao_destino) ou o "devolver estoque" estornaria e
    # relançaria. Técnico, Valor, observação e o resto seguem; a entrada que falhou, pelo Tentar
    # de novo.
    if row.manutencao_finalizada_em is not None and mexe_no_estoque:
        raise HTTPException(
            409,
            detail={"code": "manutencao_finalizada", "message": _MSG_MANUTENCAO_FINALIZADA},
        )
    if row.estoque_status == ESTOQUE_CONFERINDO and mexe_no_estoque:
        raise HTTPException(409, detail={"code": "estoque_conferindo", "message": _MSG_CONFERINDO})
    # "Sem confirmação": a entrada PODE estar no Bling. Mudar condição/toggle/
    # destino relançaria (ou largaria a entrada sem registro) — primeiro a
    # pessoa diz o que viu no extrato: "Já entrou" ou "Tentar de novo".
    if status_estoque(row) == ESTOQUE_SEM_CONFIRMACAO and mexe_no_estoque:
        raise HTTPException(
            409, detail={"code": "estoque_sem_confirmacao", "message": _MSG_SEM_CONFIRMACAO}
        )
    prev_status_estoque = status_estoque(row)
    # Linha com a entrada recusada (o worker pode ter criado o z000N e passado
    # a lançar nele): um save comum vindo de uma tela velha não pode desfazer o
    # destino. Destino só muda junto com condição/toggle (revisão de 21/10).
    if row.estoque_status == ESTOQUE_FALHOU and not (
        ("condicao_produto" in data and data["condicao_produto"] != row.condicao_produto)
        or ("devolver_estoque" in data and data["devolver_estoque"] != row.devolver_estoque)
    ):
        for k in (
            "estoque_destino_sku",
            "estoque_nova_tag",
            "estoque_suffix",
            "estoque_novo_campos",
        ):
            data.pop(k, None)

    # "Criar novo" outra vez, com a mesma peça e condição: usa o código que esta
    # devolução já criou e que ficou sem a entrada, em vez de criar outro.
    if (
        codigo_criado(row)
        and data.get("estoque_nova_tag")
        and not data.get("estoque_destino_sku")
        and all(data.get(k, getattr(row, k)) == getattr(row, k) for k in _PECA_E_CONDICAO)
    ):
        data.pop("estoque_destino_sku", None)
    # M-596: outro destino, outra peça ou outra condição sem respostas novas: as da janela
    # anterior (que eram daquele produto novo) não valem mais.
    if "estoque_novo_campos" not in data and any(
        k in data and data[k] != getattr(row, k)
        for k in ("estoque_nova_tag", "estoque_destino_sku", *_PECA_E_CONDICAO)
    ):
        data["estoque_novo_campos"] = None

    prev_condicao = row.condicao_produto
    prev_motivo = row.motivo_devolucao
    prev_devolver_estoque = row.devolver_estoque
    prev_custo_manutencao = row.custo_manutencao
    prev_link_envio = row.link_envio
    for key, value in data.items():
        setattr(row, key, value)
    if "sku" in data:
        row.tag = _sku_tag(row.sku, await z_do_centro(session))
    # M-596: vai lançar com "Criar novo" e falta campo obrigatório: 422 antes de gravar qualquer
    # coisa (a mesma condição do "conferindo" abaixo).
    if (
        row.condicao_produto in _STOCK_TRIGGER_CONDICOES
        and row.devolver_estoque
        and (row.condicao_produto != prev_condicao or not prev_devolver_estoque)
    ):
        await _exigir_campos_do_novo(session, row)
    # Não pede mais entrada (condição sem estoque ou toggle desligado): o
    # resultado da tentativa anterior ("NÃO entrou") deixa de valer.
    # Estorno que pode ter saído fica até alguém conferir ("Estorno já saiu" ou
    # "Tentar de novo") — um save qualquer não pode apagar a dúvida (rev. 3).
    if (
        not (row.condicao_produto in _STOCK_TRIGGER_CONDICOES and row.devolver_estoque)
        and row.estoque_status is not None
        and not (row.estoque_status == ESTOQUE_SEM_CONFIRMACAO and estorno_pendente(row))
    ):
        limpar_status_estoque(row)
    if {"motivo_devolucao", "link_envio", "sku"} & set(data):
        await _exigir_video_fraude(session, row)
        _exigir_link_envio(row)
        await _exigir_link_envio_mega(session, row, anterior=prev_link_envio)

    new_condicao = row.condicao_produto
    # Ao SAIR de Manutenção: custo de manutenção é obrigatório (registra o reparo)
    # e o pedido passa a constar como "passou em manutenção".
    if prev_condicao == "Manutenção" and new_condicao != "Manutenção":
        if not row.custo_manutencao:
            raise HTTPException(
                422,
                detail={
                    "code": "custo_manutencao_required",
                    "message": "Custo de manutenção obrigatório ao sair de Manutenção",
                },
            )
        row.manutencao = True

    if new_condicao in _REFUND_CONDICOES and new_condicao != prev_condicao:
        _maybe_create_refund(session, row, new_condicao)
    # Saiu de Extraviado/Sucata (o produto apareceu — Eduardo 15/09, caso
    # 293843): o reembolso automático daquela condição perde o sentido.
    if prev_condicao in _REFUND_REVERSIVEIS and new_condicao != prev_condicao:
        desfeito = await _desfazer_refund_auto(session, row, prev_condicao, user.id)
        if desfeito == "apagado":
            row.reembolso = False

    # Carimba a data quando o toggle "devolver estoque" passa a TRUE.
    if row.devolver_estoque and (not prev_devolver_estoque or row.data_devolvido_estoque is None):
        row.data_devolvido_estoque = datetime.now(UTC)

    # Prazo (30 dias da inserção) só para Manutenção; limpa se sair de Manutenção.
    if new_condicao == "Manutenção":
        if row.prazo is None:
            row.prazo = row.created_at + timedelta(days=30)
    elif row.prazo is not None:
        row.prazo = None

    # Custo de manutenção + técnico preenchidos → liga o "Reembolso" sozinho.
    # Só quando um dos dois foi tocado NESTE request (desmarcar na mão continua
    # possível: um PATCH que não mexe neles não religa o checkbox).
    if (
        ("custo_manutencao" in data or "tecnico" in data)
        and not row.reembolso
        and _custo_e_tecnico_preenchidos(row)
    ):
        row.reembolso = True

    # Vai lançar no Bling neste request: a linha já sai daqui "conferindo" —
    # outro save ou o Tentar de novo recebem 409 até o resultado ser gravado;
    # se o processo cair no meio, a conferência vira sem_confirmacao em 10 min.
    if (
        row.condicao_produto in _STOCK_TRIGGER_CONDICOES
        and row.devolver_estoque
        and (row.condicao_produto != prev_condicao or not prev_devolver_estoque)
    ):
        row.estoque_status = ESTOQUE_CONFERINDO
        row.estoque_erro = None
        row.estoque_conferir_bling_id = None
        row.estoque_conferir_sku = None
        row.estoque_conferir_action = None
        row.estoque_tentativa_at = datetime.now(UTC)
        row.estoque_auto_tentativas = 0  # entrada nova: 5 tentativas sozinho de novo

    await session.commit()
    await session.refresh(row)

    # Só na TRANSIÇÃO do motivo (o front manda o motivo em todo save).
    motivo_anterior_pedia = (
        (prev_motivo or "").strip().lower() in chamados_devolucao.chamados_svc.MOTIVOS_ABREM_CHAMADO
    )
    motivo_mudou = "motivo_devolucao" in data and (
        (prev_motivo or "").strip().lower() != (row.motivo_devolucao or "").strip().lower()
    )
    autor_chamado = f"Devoluções ({nome_do_usuario(user)})"
    troca_motivo: str | None = None
    # De um motivo que abre chamado pra OUTRO que abre (Vinicius 21/09: "Não
    # recebido" → o pacote chegou danificado → "Danificado"): o chamado antigo
    # não pode ficar contando a história velha. O helper decide, pelo estado da
    # contestação, entre atualizar o mesmo chamado, encerrar + abrir outro ou
    # avisar que a plataforma já está com a contestação antiga.
    if (
        motivo_mudou
        and motivo_anterior_pedia
        and chamados_devolucao.chamados_svc.motivo_pede_chamado(row)
    ):
        troca_motivo = await chamados_devolucao.trocar_motivo_chamado(
            session, row, motivo_anterior=prev_motivo, autor_nome=autor_chamado
        )
        if troca_motivo is not None:
            await session.commit()
            await session.refresh(row)

    # Motivo trocado pra um que pede chamado (ou link do vídeo informado) →
    # registra o chamado sozinho e abre no ML (dedupe por pedido dentro do
    # helper — repetir o PATCH não duplica). Depois da substituição acima, é o
    # chamado NOVO (o mais recente do pedido) que ganha a abertura.
    if "motivo_devolucao" in data or "link_envio" in data:
        await _chamado_devolucao_apos_commit(session, row)
    # Motivo limpo ou trocado por um que NÃO abre chamado → encerra o chamado
    # da devolução (Eduardo 15/09: "hoje o sistema verifica o motivo para
    # abrir; encerrar do mesmo jeito"). Caso 293843: o pacote chegou depois.
    # Antes pedia chamado, agora não.
    if (
        motivo_mudou
        and motivo_anterior_pedia
        and not chamados_devolucao.chamados_svc.motivo_pede_chamado(row)
    ):
        desfecho = await chamados_devolucao.encerrar_chamado_por_motivo(
            session,
            row,
            motivo_anterior=prev_motivo,
            autor_nome=autor_chamado,
        )
        if desfecho is not None:
            troca_motivo = desfecho
            await session.commit()
            await session.refresh(row)

    # Variação do custo de manutenção é refletida como débito no reembolso do refund
    # de Manutenção (subtrai a diferença, preservando o que já estava lá).
    delta_custo = (row.custo_manutencao or 0) - (prev_custo_manutencao or 0)
    if delta_custo:
        await _sync_manutencao_to_refund(session, row, delta_custo)
        await session.commit()
        await session.refresh(row)

    condicao_changed = new_condicao != prev_condicao
    toggle_turned_on = row.devolver_estoque and not prev_devolver_estoque
    toggle_turned_off = prev_devolver_estoque and not row.devolver_estoque
    should_stock = (
        new_condicao in _STOCK_TRIGGER_CONDICOES
        and row.devolver_estoque
        and (condicao_changed or toggle_turned_on)
    )

    final_sr: dict | None = None
    has_pending_mov = (
        row.estoque_mov_bling_id is not None and row.estoque_mov_revertido_at is None
    )
    # Estorna a entrada anterior quando o operador desliga "devolver estoque" OU
    # quando vamos relançar por mudança de condição/destino — evita estoque
    # duplicado e tira de venda o item que, p.ex., entrou Usado e virou Sucata.
    estorno_falhou = False
    if has_pending_mov and (toggle_turned_off or should_stock):
        rev = await reverse_stock_movement(session, row)
        if rev is not None and rev.get("action") == "reverse_incerto":
            # Pode ter saído: ninguém estorna de novo sem conferir o extrato.
            marcar_estorno_incerto(row, rev)
        await session.commit()
        await session.refresh(row)
        if toggle_turned_off:
            final_sr = rev
        estorno_falhou = bool(rev is not None and not rev.get("ok"))

    if should_stock and estorno_falhou:
        # O estorno da entrada anterior não saiu (ou não se sabe): lançar no
        # destino novo deixaria a unidade em dois lugares e apagaria o registro
        # da antiga (revisão de 15/10). O Tentar de novo estorna e lança.
        if new_condicao == "Manutenção" and not row.manutencao:
            row.manutencao = True
        if row.estoque_status != ESTOQUE_SEM_CONFIRMACAO:
            row.estoque_status = ESTOQUE_FALHOU
            row.estoque_erro = (
                f"O estorno da entrada anterior ({row.estoque_mov_sku}) não saiu no Bling; "
                "nada foi lançado no destino novo."
            )
            row.estoque_tentativa_at = datetime.now(UTC)
        await session.commit()
        await session.refresh(row)
        final_sr = rev
    elif should_stock:
        # Manutenção que volta ao estoque já passou em manutenção (inclui Sucata).
        if new_condicao == "Manutenção" and not row.manutencao:
            row.manutencao = True
        inicio = datetime.now(UTC)
        sr = await return_product_to_bling_stock(session, row)
        registrar_resultado_estoque(row, sr, inicio=inicio)
        # Sem ação de estoque (ex.: Sucata) também persiste o flag de manutenção.
        await session.commit()
        await session.refresh(row)
        if sr is not None:
            recorded = bool(sr.get("ok") and sr.get("bling_product_id"))
            if recorded or final_sr is None:
                final_sr = sr

    # Extraviado, Sucata e Manutenção patcham a situação já na mudança de
    # condição (sem depender do toggle) — Manutenção precisa refletir no Bling
    # na hora. Se a API recusar a transição direta, apply_order_situacao desvia
    # por Aguardando Devolução; se nem o desvio passar, alerta o operador.
    extraviado_now = new_condicao in ("Extraviado", "Sucata") and condicao_changed
    manutencao_now = new_condicao == "Manutenção" and condicao_changed
    # Saiu de uma entrada pendente (toggle desligado, condição sem estoque): a
    # situação do pedido tem que ser recalculada — ela estava travada nisso.
    pendencia_saiu = (
        prev_status_estoque in (ESTOQUE_FALHOU, ESTOQUE_SEM_CONFIRMACAO)
        and row.estoque_status is None
    )
    if (extraviado_now or manutencao_now or should_stock or pendencia_saiu) and row.pedido_bling:
        await apply_order_situacao(session, row.pedido_bling, actor_id=user.id)
        await session.commit()  # persiste a linha de auditoria de situação

    out = DevolutionOut.model_validate(row)
    if final_sr is not None:
        out.bling_stock_result = BlingStockResultOut(**final_sr)
    out.chamado_troca_motivo = troca_motivo
    return await _completar_out(session, row, out)


@router.post("/{devolution_id}/estoque/tentar-de-novo", response_model=DevolutionOut)
async def tentar_estoque_de_novo(
    devolution_id: UUID,
    body: EstoqueTentarDeNovoIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("devolucoes", "edit"))],
) -> DevolutionOut:
    """Botão "Tentar de novo" da linha cuja entrada no Bling não foi confirmada
    (caso 300588, 15/10: o Bling recusou e a data ficou como se tivesse
    entrado). Lança a MESMA entrada (destino/condição já gravados na linha; se
    um z000N foi criado na tentativa anterior, nele).

    `sem_confirmacao` (o Bling respondeu erro e a entrada não apareceu, ou
    linha antiga sem registro) exige `confirmo_conferi_no_bling`: se ela tiver
    entrado, lançar de novo dobra o estoque. Se a linha ainda tem uma entrada
    ANTERIOR sem estorno (o estorno falhou numa troca de condição), estorna
    primeiro. Antes de chamar o Bling a linha vai para "conferindo" (commit):
    um 2º clique recebe 409 e, se o processo cair no meio, a conferência do
    worker vira sem_confirmacao em 10 min."""
    row = (
        await session.execute(
            select(Devolution).where(Devolution.id == devolution_id).with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(404, detail={"code": "devolution_not_found"})
    await _exigir_devolucao_da_equipe(session, await resolve_team_scope(session, user), row.id)
    if (row.estoque_conferir_action or "") == "manutencao_davinci":
        # M-838: o z da Manutenção é criado e entra só no DaVinci; esta entrada (que lança no
        # Bling) não refaz: o Tentar de novo fica na janela do Finalizar.
        raise HTTPException(
            409,
            detail={
                "code": "manutencao_davinci",
                "message": "Use o Tentar de novo do Finalizar em Pedidos › Manutenção.",
            },
        )
    st = status_estoque(row)
    if st == ESTOQUE_CONFERINDO:
        raise HTTPException(409, detail={"code": "estoque_conferindo", "message": _MSG_CONFERINDO})
    quer_entrada = bool(row.devolver_estoque) and row.condicao_produto in _STOCK_TRIGGER_CONDICOES
    tem_estorno = estorno_pendente(row)
    if not (st in (ESTOQUE_FALHOU, ESTOQUE_SEM_CONFIRMACAO) and (quer_entrada or tem_estorno)):
        raise HTTPException(
            409,
            detail={
                "code": "estoque_nao_pendente",
                "message": "Esta linha não tem entrada pendente no Bling.",
            },
        )
    if st == ESTOQUE_SEM_CONFIRMACAO and not body.confirmo_conferi_no_bling:
        raise HTTPException(
            422,
            detail={
                "code": "estoque_conferir_extrato",
                "message": (
                    "Confira no extrato do Bling que a entrada não existe antes de "
                    "lançar de novo."
                ),
            },
        )
    # M-596: respostas novas da janela para o código que ainda não foi criado; faltando campo,
    # 422 e nada muda (nem a linha).
    if body.estoque_novo_campos is not None:
        row.estoque_novo_campos = _respostas_do_novo(body.estoque_novo_campos)
    # 07/12/2026 (M-596, acabamento): também com o estorno pendente — conferir ANTES de estornar
    # (antes o estorno saía no Bling e só depois a criação era recusada).
    if quer_entrada:
        await _exigir_campos_do_novo(session, row)
    inicio = datetime.now(UTC)
    row.estoque_status = ESTOQUE_CONFERINDO
    row.estoque_erro = None
    row.estoque_conferir_bling_id = None
    row.estoque_conferir_sku = None
    row.estoque_conferir_action = None
    row.estoque_tentativa_at = inicio
    # Tentativa feita pela pessoa: o worker volta a ter 5 tentativas sozinho.
    row.estoque_auto_tentativas = 0
    if row.data_devolvido_estoque is None and quer_entrada:
        row.data_devolvido_estoque = inicio
    await session.commit()
    await session.refresh(row)

    sr: dict | None
    if tem_estorno:
        # Entrada anterior ainda no estoque (o estorno falhou numa troca de
        # condição/destino, ou não se sabia se saiu): estorna primeiro.
        rev = await reverse_stock_movement(session, row)
        if rev is not None and rev.get("action") == "reverse_incerto":
            marcar_estorno_incerto(row, rev)
            sr = rev
        elif rev is not None and not rev.get("ok"):
            row.estoque_status = ESTOQUE_FALHOU
            row.estoque_erro = (
                f"O estorno da entrada anterior ({row.estoque_mov_sku}) não saiu no Bling; "
                "nada foi lançado no destino novo."
            )
            sr = rev
        elif quer_entrada:
            await session.commit()
            await session.refresh(row)
            inicio = datetime.now(UTC)
            sr = await return_product_to_bling_stock(session, row)
            registrar_resultado_estoque(row, sr, inicio=inicio)
        else:
            limpar_status_estoque(row)
            sr = rev
    else:
        sr = await return_product_to_bling_stock(session, row)
        registrar_resultado_estoque(row, sr, inicio=inicio)
    await session.commit()
    await session.refresh(row)
    logger.info(
        "devolution_stock_tentar_de_novo",
        id=str(row.id), pedido_bling=row.pedido_bling, status=row.estoque_status,
    )
    if row.pedido_bling:
        await apply_order_situacao(session, row.pedido_bling, actor_id=user.id)
        await session.commit()
    out = DevolutionOut.model_validate(row)
    if sr is not None:
        out.bling_stock_result = BlingStockResultOut(**sr)
    return await _completar_out(session, row, out)


@router.post("/{devolution_id}/estoque/ja-entrou", response_model=DevolutionOut)
async def estoque_ja_entrou(
    devolution_id: UUID,
    body: EstoqueJaEntrouIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("devolucoes", "edit"))],
) -> DevolutionOut:
    """"Já entrou (conferi no Bling)": a linha está "sem confirmação" e a pessoa
    viu no extrato do Bling a entrada da linha (`estoque_obs`). Registra o movimento
    (SKU informado, resolvido pela tabela local de produtos — nada é lançado no
    Bling), a linha fica ok e o estorno ao excluir volta a funcionar. Revisão
    de 15/10: sem isto a linha ficava presa e o pedido nunca resolvia."""
    row = (
        await session.execute(
            select(Devolution).where(Devolution.id == devolution_id).with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(404, detail={"code": "devolution_not_found"})
    await _exigir_devolucao_da_equipe(session, await resolve_team_scope(session, user), row.id)
    if status_estoque(row) != ESTOQUE_SEM_CONFIRMACAO:
        raise HTTPException(
            409,
            detail={
                "code": "estoque_nao_sem_confirmacao",
                "message": "Só a entrada \"não confirmada\" pode ser marcada como já entrou.",
            },
        )
    if estorno_pendente(row):
        # O que não se sabia era o ESTORNO: a pessoa viu a saída no extrato.
        da_exclusao = registrar_estorno_conferido(row)
        await session.commit()
        await session.refresh(row)
        await devolucao_erp.saida(
            row.estoque_mov_sku, row.estoque_mov_qty or 1, _obs(row, "Estorno devolução")
        )
        logger.info(
            "devolution_stock_estorno_conferido", id=str(row.id), pedido_bling=row.pedido_bling
        )
        # Estorno de uma EXCLUSÃO: a linha vai embora — não mexe no pedido.
        if row.pedido_bling and not da_exclusao:
            await apply_order_situacao(session, row.pedido_bling, actor_id=user.id)
            await session.commit()
        return await _completar_out(session, row, DevolutionOut.model_validate(row))
    sku = (body.sku or "").strip()
    if not sku:
        raise HTTPException(
            422, detail={"code": "estoque_sku_obrigatorio", "message": "Informe o SKU."}
        )
    pid = await _local_bling_product_id(session, sku)
    if pid is None:
        raise HTTPException(
            422,
            detail={
                "code": "estoque_sku_desconhecido",
                "message": f"O SKU {sku} não está no cadastro de produtos do DaVinci.",
            },
        )
    # A entrada que o DaVinci mandou foi em outro produto: confirma de propósito
    # (lançamento à mão em outro SKU) — senão um estorno futuro sai do lugar errado.
    if (
        row.estoque_conferir_bling_id
        and int(row.estoque_conferir_bling_id) != int(pid)
        and not body.confirmo_outro_sku
    ):
        raise HTTPException(
            409,
            detail={
                "code": "estoque_sku_diferente",
                "message": (
                    f"A entrada que o DaVinci mandou foi em {row.estoque_conferir_sku}. "
                    f"Confirma que ela está em {sku}?"
                ),
            },
        )
    registrar_ja_entrou(row, pid=pid, sku=sku)
    await session.commit()
    await session.refresh(row)
    await devolucao_erp.entrada(row.estoque_mov_sku, row.estoque_mov_qty, _obs(row))
    logger.info(
        "devolution_stock_ja_entrou",
        id=str(row.id), pedido_bling=row.pedido_bling, sku=sku, bling_product_id=pid,
    )
    if row.pedido_bling:
        await apply_order_situacao(session, row.pedido_bling, actor_id=user.id)
        await session.commit()
    return await _completar_out(session, row, DevolutionOut.model_validate(row))


@router.post("/{devolution_id}/senha/pedir-de-novo", response_model=DevolutionOut)
async def pedir_senha_de_novo(
    devolution_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("devolucoes", "edit"))],
) -> DevolutionOut:
    """↻ na linha "Senha: não saiu" (14/10/2026, 294738): o pedido de senha ao
    comprador desistiu (3 tentativas) e a pessoa já resolveu a causa (loja
    logada no AdsPower, perfil trocado). Volta a linha pra fila; na TikTok a
    tarefa do robô nasce na hora, na Shopee vai pelo job de envio."""
    row = (
        await session.execute(select(Devolution).where(Devolution.id == devolution_id))
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(404, detail={"code": "devolution_not_found"})
    await _exigir_devolucao_da_equipe(session, await resolve_team_scope(session, user), row.id)
    try:
        linha = await devolucao_mensagem_comprador.pedir_de_novo(
            session, row, quem=nome_do_usuario(user)
        )
    except devolucao_mensagem_comprador.NaoDaPraPedirDeNovo as e:
        raise HTTPException(409, detail={"code": e.codigo}) from e
    await session.commit()
    if linha.plataforma == devolucao_mensagem_comprador.PLAT_TIKTOK:
        # Só põe a tarefa na fila do robô (nada de rede): inline, sem esperar o
        # job — o executor pergunta a cada 15 s.
        await devolucao_mensagem_comprador.enviar(session, linha)
        await session.commit()
    else:
        await devolucao_mensagem_comprador.agendar(session, linha)
    await session.refresh(row)
    return await _completar_out(session, row, DevolutionOut.model_validate(row))


async def _exigir_video_fraude(session: AsyncSession, row: Devolution) -> None:
    """Trava (Vinicius 18/09): pedido na aba **Fraude** (caso de só reembolso — o
    lançamento é o que responde a TikTok, com o vídeo) só lança com o vídeo da
    expedição. O link da coluna Vídeo entra sozinho no "Link envio"; sem vídeo e
    sem link colado, não lança ("não adianta responder sem as informações
    corretas"). Só pros motivos que abrem chamado — Item Incorreto não responde."""
    if not chamados_devolucao.chamados_svc.motivo_pede_chamado(row):
        return
    pb = (row.pedido_bling or "").strip()
    if not pb:
        return
    rast = await session.get(DevolucaoRastreio, pb)
    if rast is None or _fila(rast.fila_manual, rast.devolucao_tipo_auto)[0] != "fraude":
        return
    if (row.link_envio or "").strip():
        return
    if (rast.video_link or "").strip():
        row.link_envio = rast.video_link.strip()
        return
    raise HTTPException(
        422,
        detail={
            "code": "video_obrigatorio",
            "message": (
                "Vídeo obrigatório: pedido na aba Fraude — anexe o vídeo pela coluna "
                "Vídeo (ou cole o link no Link envio) antes de lançar"
            ),
        },
    )


def _exigir_link_envio(row: Devolution) -> None:
    """Trava (Eduardo 04/09): mala e eletro com motivo que abre chamado
    precisam do "Link de envio" (prova da expedição — o que Shopee/TikTok
    pedem pra contestar pacote vazio/item errado). "Não recebido" fica de fora
    (Vinicius 21/09 — regra em chamados_devolucao.link_envio_obrigatorio); e o
    link, quando vem, já chegou validado como URL http(s) pelo schema."""
    if chamados_devolucao.link_envio_obrigatorio(row) and not (row.link_envio or "").strip():
        raise HTTPException(
            422,
            detail={
                "code": "link_envio_obrigatorio",
                "message": "Link de envio obrigatório: mala/eletro com motivo que abre chamado",
            },
        )


async def _exigir_link_envio_mega(
    session: AsyncSession, row: Devolution, *, anterior: str | None
) -> None:
    """Vinicius 23/09: o vídeo da expedição mora na MEGA — Link envio NOVO só
    entra se for link da MEGA com a chave (services/link_mega). Continua valendo
    o link que o sistema já tem pra esse pedido: o que já estava na linha, o da
    coluna Vídeo (resposta ao pedido de vídeo) e o do botão Vídeo do Controle de
    Estoque — pedido embalado antes da troca tem o vídeo no Google Drive, e é
    esse link que o lançamento preenche sozinho."""
    link = (row.link_envio or "").strip()
    if not link or link == (anterior or "").strip():
        return
    erro = erro_link_mega(link)
    if erro is None:
        return
    pb = (row.pedido_bling or "").strip()
    if pb:
        rast = await session.get(DevolucaoRastreio, pb)
        estoque = await session.get(EstoquePedidoVideo, pb)
        conhecidos = {
            (rast.video_link or "").strip() if rast else "",
            (estoque.link or "").strip() if estoque else "",
        }
        if link in conhecidos:
            return
    raise HTTPException(422, detail={"code": erro[0], "message": f"Link envio: {erro[1]}"})


# ------------------------------------------------------------ anexos (fotos/vídeo)

# Foto vai pro ML como evidência do chamado de devolução (JPG/PNG/PDF; acima de
# 5 MB é reduzida antes de subir). Vídeo só fica guardado na linha — a API do
# ML não aceita vídeo.
_ANEXO_TIPOS_FOTO = {"image/jpeg", "image/png", "application/pdf"}
_ANEXO_TIPOS_VIDEO = {"video/mp4", "video/quicktime", "video/webm"}
_ANEXO_MAX_FOTO = 15 * 1024 * 1024
_ANEXO_MAX_VIDEO = 80 * 1024 * 1024


@router.post(
    "/{devolution_id}/anexos",
    response_model=DevolutionOut,
    status_code=status.HTTP_201_CREATED,
)
async def upload_anexo(
    devolution_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("devolucoes", "edit"))],
    file: Annotated[UploadFile, File(...)],
) -> DevolutionOut:
    """Anexa foto/vídeo à linha da devolução. Se o motivo pede chamado e a
    conta é ML, (re)dispara a abertura automática — é assim que um chamado
    "aguardando foto" (Danificado / produto diferente) sai."""
    row = (
        await session.execute(select(Devolution).where(Devolution.id == devolution_id))
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(404, detail={"code": "devolution_not_found"})
    await _exigir_devolucao_da_equipe(session, await resolve_team_scope(session, user), row.id)
    ctype = (file.content_type or "").lower()
    if ctype not in _ANEXO_TIPOS_FOTO | _ANEXO_TIPOS_VIDEO:
        raise HTTPException(400, detail={"code": "devolucao_anexo_tipo_invalido"})
    raw = await file.read()
    if not raw:
        raise HTTPException(400, detail={"code": "devolucao_anexo_vazio"})
    limite = _ANEXO_MAX_VIDEO if ctype in _ANEXO_TIPOS_VIDEO else _ANEXO_MAX_FOTO
    if len(raw) > limite:
        raise HTTPException(413, detail={"code": "devolucao_anexo_muito_grande"})
    session.add(
        DevolucaoAnexo(
            devolution_id=row.id,
            filename=(file.filename or "anexo").strip() or "anexo",
            content_type=ctype,
            size_bytes=len(raw),
            blob=raw,
            created_by=user.id,
        )
    )
    await session.commit()
    await session.refresh(row)
    await _chamado_devolucao_apos_commit(session, row)
    logger.info(
        "devolucao_anexo_upload", devolution_id=str(row.id), content_type=ctype, bytes=len(raw)
    )
    return await _completar_out(session, row, DevolutionOut.model_validate(row))


@router.get("/anexos/{anexo_id}")
async def get_anexo(
    anexo_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("devolucoes", "view"))],
) -> Response:
    a = await session.get(DevolucaoAnexo, anexo_id)
    if a is None:
        raise HTTPException(404, detail={"code": "devolucao_anexo_not_found"})
    await _exigir_devolucao_da_equipe(
        session, await resolve_team_scope(session, user), a.devolution_id
    )
    return Response(
        content=a.blob,
        media_type=a.content_type,
        headers={"Content-Disposition": f'inline; filename="{a.filename}"'},
    )


@router.delete("/anexos/{anexo_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_anexo(
    anexo_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("devolucoes", "edit"))],
) -> Response:
    a = await session.get(DevolucaoAnexo, anexo_id)
    if a is None:
        raise HTTPException(404, detail={"code": "devolucao_anexo_not_found"})
    await _exigir_devolucao_da_equipe(
        session, await resolve_team_scope(session, user), a.devolution_id
    )
    await session.delete(a)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/backfill-addresses", status_code=status.HTTP_200_OK)
async def backfill_addresses(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("devolucoes", "edit"))],
    limit: int = Query(50, ge=1, le=200),
) -> dict:
    """Re-fetch delivery addresses from Bling for devolution orders that have
    NULL nome_destinatario. Calls GET /pedidos/vendas/{bling_id} individually.
    Returns counts of processed / updated / failed records.
    """
    from app.services.bling_orders import _melhor_nome_destinatario
    from app.services.devolution_stock_return import _get_bling_client

    _SITUACOES = ("83957", "83960", "83961", "83966", "84677", "545902")

    # Find orders that need backfill. nome ILIKE 'amazon%' pega pedidos
    # gravados antes do fix do nome genérico (transporte.contato.nome era a
    # CONTA "Amazon DBA"/"Amazon KFA", não o cliente) — o botão "atualizar
    # clientes" da aba re-busca e conserta esses também.
    stmt = select(BlingOrder.id, BlingOrder.bling_id, BlingOrder.numero).where(
        BlingOrder.situacao.in_(_SITUACOES),
        or_(
            BlingOrder.nome_destinatario.is_(None),
            BlingOrder.nome_destinatario.ilike("amazon%"),
        ),
        BlingOrder.bling_id.is_not(None),
    )
    # Equipe de vendas: quem tem equipe só atualiza (e só conta) os pedidos
    # das lojas dela; equipe sem loja cadastrada não mexe em nada.
    cerca = _cerca_loja(BlingOrder.loja, _lojas_da_equipe(await resolve_team_scope(session, user)))
    if cerca is not None:
        stmt = stmt.where(cerca)
    rows = (await session.execute(stmt.order_by(desc(BlingOrder.data)).limit(limit))).all()

    if not rows:
        return {"processed": 0, "updated": 0, "failed": 0, "message": "Nenhum pedido sem endereço encontrado"}

    client = await _get_bling_client(session)
    if client is None:
        raise HTTPException(503, detail={"code": "no_bling_integration"})

    processed = updated = failed = 0

    for row_id, bling_id, numero in rows:
        processed += 1
        try:
            raw = await client.get_order(bling_id)
            if not raw:
                failed += 1
                continue

            # Extract address using same logic as bling_orders.py
            transporte = raw.get("transporte") or {}
            transporte = transporte if isinstance(transporte, dict) else {}
            t_contato = transporte.get("contato") or {}
            t_contato = t_contato if isinstance(t_contato, dict) else {}
            t_endereco = transporte.get("enderecoEntrega") or {}
            t_endereco = t_endereco if isinstance(t_endereco, dict) else {}
            # v3 traz o endereço (e o nome real do cliente na Amazon) em
            # transporte.etiqueta — mesma cadeia do parse principal.
            t_etiqueta = transporte.get("etiqueta") or {}
            t_etiqueta = t_etiqueta if isinstance(t_etiqueta, dict) else {}
            buyer = raw.get("contato") or {}
            buyer = buyer if isinstance(buyer, dict) else {}
            buyer_end = buyer.get("endereco") or {}
            buyer_end = buyer_end if isinstance(buyer_end, dict) else {}

            def _v(
                tp_f: str,
                buyer_f: str | None = None,
                *,
                _en: dict = t_endereco,
                _et: dict = t_etiqueta,
                _ben: dict = buyer_end,
            ) -> str | None:
                # defaults amarram os dicts DESTA iteração (closure em loop).
                return (
                    _en.get(tp_f)
                    or _et.get(tp_f)
                    or _ben.get(buyer_f or tp_f)
                    or None
                )

            values: dict = {}
            nome = _melhor_nome_destinatario(
                t_contato.get("nome"), t_etiqueta.get("nome"), buyer.get("nome")
            )
            if nome:
                values["nome_destinatario"] = nome
            for col, tp_f in [
                ("cep_destino", "cep"),
                ("endereco_destino", "endereco"),
                ("numero_destino", "numero"),
                ("complemento_destino", "complemento"),
                ("bairro_destino", "bairro"),
                ("cidade_destino", "municipio"),
                ("uf_destino", "uf"),
            ]:
                val = _v(tp_f)
                if val:
                    values[col] = val

            if values:
                await session.execute(
                    update(BlingOrder).where(BlingOrder.id == row_id).values(**values)
                )
                updated += 1
                logger.info("devolution_address_backfill_ok", numero=numero, fields=list(values))
            else:
                logger.info("devolution_address_backfill_no_data", numero=numero)

        except Exception as exc:  # noqa: BLE001
            failed += 1
            logger.warning("devolution_address_backfill_error", numero=numero, error=str(exc))

    await session.commit()
    logger.info("devolution_address_backfill_done", processed=processed, updated=updated, failed=failed)
    return {
        "processed": processed,
        "updated": updated,
        "failed": failed,
        "message": f"{updated} de {processed} pedidos atualizados com endereço",
    }


@router.delete("/{devolution_id}")
async def delete_devolution(
    devolution_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("devolucoes", "delete"))],
) -> dict:
    """Exclui o lançamento, estornando no Bling o estoque que ele devolveu (a
    regra vive em services/devolution_delete — a lixeira do chamado usa a
    mesma). Se o Bling recusar o estorno, NÃO exclui (502).

    Desfaz também o que o DaVinci fez sozinho por causa da linha (caso 300978,
    26/10 — services/devolucao_exclusao): o prejuízo automático dela; a situação
    do pedido (volta para a de antes da devolução quando não sobra linha, senão
    recalcula); e o chamado automático (apaga quando não sobra linha que peça
    chamado, senão reaponta a origem). O que alguém mexeu fica e vira aviso.
    Depois da exclusão nada estoura: falha aqui vira aviso na resposta.

    O miolo é `_remover_um_lancamento`: a lixeira da lista (M-566, POST
    /remover-lancamentos) chama o MESMO, peça por peça."""
    return await _remover_um_lancamento(session, devolution_id, user=user)


async def _remover_um_lancamento(
    session: AsyncSession,
    devolution_id: UUID,
    *,
    user: User,
    scope: TeamScope | None = None,
) -> dict:
    """O remover de UM lançamento de hoje (a lixeira): trava a linha, confere a
    equipe, estorna o estoque devolvido e exclui (services/devolution_delete), e
    depois desfaz a situação do pedido e o chamado automático. Usado pelo DELETE e
    pela lixeira da lista (M-566), sem atalho: as mesmas travas, na mesma ordem.
    `populate_existing`: na lista a linha já foi lida antes (a conferência); com a
    trava, vale o estado de agora, como no DELETE."""
    row = (
        await session.execute(
            select(Devolution)
            .where(Devolution.id == devolution_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(404, detail={"code": "devolution_not_found"})
    if scope is None:
        scope = await resolve_team_scope(session, user)
    await _exigir_devolucao_da_equipe(session, scope, row.id)
    _recusar_peca_do_pedidos(row)
    pedido = (row.pedido_bling or "").strip() or None
    segurava = status_estoque(row) in ESTOQUE_PENDENTES
    # Situação que as linhas pediam ANTES (com a que sai): só recalcula se a
    # linha excluída mudava a conta.
    alvo_antes: int | None = None
    if pedido:
        antes = await devolucao_exclusao.linhas_do_pedido(session, pedido)
        alvo_antes = _order_situacao_target(devolucao_exclusao.linhas_que_contam(antes))
    try:
        res = await excluir_lancamento(session, row, actor_id=user.id)
    except EstoqueConferindoError as e:
        raise HTTPException(
            409, detail={"code": "estoque_conferindo", "message": _MSG_CONFERINDO}
        ) from e
    except FinalizadaNaManutencaoError as e:
        raise HTTPException(
            409, detail={"code": "finalizada_na_manutencao", "message": e.message}
        ) from e
    except LancadaNoFinanceiroError as e:
        raise HTTPException(
            409, detail={"code": "lancada_no_financeiro", "message": e.message}
        ) from e
    except EstornoSemConfirmacaoError as e:
        raise HTTPException(
            409, detail={"code": "estoque_estorno_sem_confirmacao", "message": e.message}
        ) from e
    except EstornoFalhouError as e:
        raise HTTPException(
            502, detail={"code": "estoque_estorno_falhou", "message": e.message}
        ) from e

    prejuizos = res.pop("prejuizos", None) or []
    out = {**res, **devolucao_exclusao.resumo_prejuizos(prejuizos)}
    # Dois passos, cada um com o seu commit e o seu aviso: o que um já gravou
    # (a situação voltou no Bling) nunca some da resposta por erro do outro.
    try:
        out.update(
            await _desfazer_situacao_apos_exclusao(
                session, pedido=pedido, segurava=segurava, alvo_antes=alvo_antes, user=user
            )
        )
    except Exception as exc:  # noqa: BLE001 — a linha já saiu; nunca 500 aqui
        await session.rollback()
        logger.exception("devolution_delete_situacao_falhou", pedido_bling=pedido)
        out["situacao_aviso"] = (
            "O lançamento foi excluído, mas não consegui conferir a situação do pedido "
            f"({str(exc)[:120]}). Confira o pedido no Bling."
        )
    try:
        out.update(
            await _desfazer_chamado_apos_exclusao(
                session, pedido=pedido, dev_id=devolution_id, user=user
            )
        )
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        logger.exception("devolution_delete_chamado_falhou", pedido_bling=pedido)
        out["chamado_aviso"] = (
            f"O chamado automático não foi conferido ({str(exc)[:120]}). Confira na aba "
            "Chamados."
        )
    return out


def _resposta_da_volta(sit: dict, *, linhas_ficaram: bool = False) -> dict:
    """Campos da resposta para o resultado de devolucao_exclusao.reverter_situacao.
    `linhas_ficaram` = há linhas que ficaram, mas elas não definem a situação (a
    que saiu definia)."""
    st = sit["status"]
    if st == "revertida":
        return {
            "situacao_revertida": {
                "de": sit["de"], "para": sit["para"], "nome": sit["nome"],
                "nome_de": sit.get("nome_de"),
            }
        }
    if st == "falhou":
        return {
            "situacao_aviso": (
                f"A situação do pedido NÃO voltou no Bling (devia voltar para "
                f"{sit['nome']}): {sit.get('erro')}. Mude na mão no Bling."
            ),
            "situacao_devia_ser": {"para": sit["para"], "nome": sit["nome"]},
        }
    if st == "mudada_depois":
        atual = sit.get("nome_atual")
        return {
            "situacao_aviso": (
                "A situação do pedido não foi mexida: alguém mudou depois do lançamento"
                + (f" (está em {atual})" if atual else "")
                + "."
            )
        }
    atual = sit.get("atual")
    # Só avisa quando o pedido está PARADO numa situação que só o fluxo põe
    # (Problemas/Perdimento/Manutenção) — o que o espelho mostra, não o alvo
    # das linhas: o Bling pode ter recusado a ida e o pedido nem saiu de
    # Aguardando Devolução (revisão de 26/10).
    parado_no_fluxo = bool(
        atual and atual.isdigit() and int(atual) in devolucao_exclusao.SITUACOES_DO_FLUXO
    )
    if linhas_ficaram and st in ("sem_historico", "ja_estava"):
        if not parado_no_fluxo:
            return {}
        return {
            "situacao_aviso": (
                f"As linhas que ficaram não definem a situação do pedido: ela continua em "
                f"{sit.get('nome_atual') or atual} — mude na mão se precisar."
            )
        }
    if st == "sem_historico" and parado_no_fluxo:
        # Linha de antes da trilha de situação (01/06) ou sem situação no espelho
        # ao lançar: não há de onde voltar — mas o pedido parado em Problemas
        # some do Acompanhamento, então avisa.
        return {
            "situacao_aviso": (
                "Não achei de onde o pedido veio (sem histórico da mudança): ele continua "
                f"em {sit.get('nome_atual') or atual}. Mude na mão no Bling se precisar."
            )
        }
    return {}


async def _desfazer_situacao_apos_exclusao(
    session: AsyncSession,
    *,
    pedido: str | None,
    segurava: bool,
    alvo_antes: int | None,
    user: User,
) -> dict:
    """Situação do pedido depois que a linha saiu (commit próprio — a exclusão
    já está gravada). Campos novos e opcionais da resposta do DELETE:
    situacao_revertida {de, para, nome} | situacao_recalculada {para, nome} |
    situacao_aviso (+ situacao_devia_ser)."""
    if not pedido:
        return {}
    out: dict = {}
    # Estado do banco (populate_existing): as irmãs lidas antes da exclusão
    # podem ter mudado no meio (outra pessoa, worker).
    restantes = await devolucao_exclusao.linhas_do_pedido(session, pedido)
    contam = devolucao_exclusao.linhas_que_contam(restantes)
    if not contam:
        recalcular = segurava
        if not any(_pendente_do_backfill(r) for r in restantes):
            # Nenhuma linha decide mais a situação: volta para a de antes.
            sit = await devolucao_exclusao.reverter_situacao(session, pedido, actor_id=user.id)
            await devolucao_exclusao.tirar_da_fila_de_situacao(pedido)
            out.update(_resposta_da_volta(sit))
            recalcular = segurava and sit["status"] == "sem_historico"
        # Sobrou linha antiga do backfill (0421): ela "não trava nem destrava" —
        # o pedido não reabre (revisão de 15/10, caso 292022); fica como antes.
        if recalcular:
            # Pedido que só tinha a entrada pendente, sem mudança do fluxo
            # para desfazer: recalcula como antes (revisão de 15/10).
            r = await apply_order_situacao(session, pedido, actor_id=user.id)
            if r is not None and not r.get("ok"):
                out.setdefault(
                    "situacao_aviso",
                    f"O Bling não aceitou a situação do pedido: {r.get('message') or ''}".strip(),
                )
    else:
        alvo_depois = _order_situacao_target(contam)
        if segurava or alvo_depois != alvo_antes:
            if alvo_depois is None and alvo_antes is not None:
                # A linha excluída é que definia a situação e as que ficaram não
                # definem (ex.: item ainda sem condição): volta como se não
                # sobrasse linha — senão o pedido fica em Problemas, fora do
                # Acompanhamento.
                sit = await devolucao_exclusao.reverter_situacao(
                    session, pedido, actor_id=user.id
                )
                await devolucao_exclusao.tirar_da_fila_de_situacao(pedido)
                out.update(_resposta_da_volta(sit, linhas_ficaram=True))
            elif alvo_depois is not None:
                # apply_order_situacao grava o espelho quando o Bling muda (a
                # aba Acompanhamento recarrega e já vê a situação nova).
                r = await apply_order_situacao(session, pedido, actor_id=user.id)
                nome = await devolucao_exclusao.nome_situacao(session, alvo_depois)
                if r is not None and not r.get("ok"):
                    out["situacao_aviso"] = (
                        f"A situação do pedido devia ir para {nome}, mas o Bling não "
                        f"aceitou: {r.get('message') or ''}".strip()
                    )
                elif r is not None and r.get("action") == "situacao_patched":
                    # Só anuncia "foi para" quando a situação mudou de verdade
                    # ("mesma situação" no Bling = nada mudou).
                    out["situacao_recalculada"] = {"para": alvo_depois, "nome": nome}
    await session.commit()
    return out


async def _desfazer_chamado_apos_exclusao(
    session: AsyncSession, *, pedido: str | None, dev_id: UUID, user: User
) -> dict:
    """Chamado automático depois que a linha saiu (commit próprio). Campos da
    resposta: chamado_apagado; chamado_mantido {id, motivo}; chamado_reapontado."""
    restantes = await devolucao_exclusao.linhas_do_pedido(session, pedido)
    ch = await devolucao_exclusao.desfazer_chamado(
        session, pedido=pedido, dev_id=dev_id, restantes=restantes, actor_id=user.id
    )
    await session.commit()
    return {
        "chamado_apagado": bool(ch["apagados"]),
        "chamado_mantido": ch["mantidos"][0] if ch["mantidos"] else None,
        "chamado_reapontado": ch["reapontado"],
    }


# ── Lixeira da lista (M-566, 06/12/2026) ─────────────────────────────────
# Pedido do dono (regra 18): sem a lixeira por peça na janela; caixinha em cada
# linha (PRODUTO) do painel e a lixeira da barra remove o LANÇAMENTO das marcadas.
# A devolução e a linha ficam: a linha volta à etapa que a régua de sempre dá
# (services/devolucao_painel.etapa) com os lançamentos que sobraram.
#
# O id da linha é "<pedido do Bling>|<SKU da venda>". Cada linha passa de novo,
# aqui, pelas MESMAS travas do remover de hoje (permissão de excluir, equipe do
# pedido e de cada lançamento, estoque conferindo, estorno não confirmado) e cada
# peça sai pelo MESMO `_remover_um_lancamento` do DELETE — o estorno, a situação
# do pedido e o chamado automático como hoje, com o commit de cada passo. O
# Histórico fica onde já fica (o gatilho marca cada transação da pessoa).
#
# A confirmação de hoje (o "Remover o lançamento de …? O estoque devolvido será
# estornado…") é a janela da lista: o detalhe de cada linha diz as peças que saem
# e o que acontece com o estoque de cada uma, e a linha só sai se a janela mostrou
# ESSE texto (contrato da peça: `vistos` + `body.confirmado(id, detalhe=…)`). Peça
# lançada ou removida no meio (outra pessoa) muda o texto: a linha é recusada.

_LINHA_SEP = "|"
_MOTIVO_SEM_LANCAMENTO = "Sem lançamento."
_MOTIVO_CONFIRA_NA_JANELA = "Confira na janela antes de remover."
_MOTIVO_LANCAMENTO_MUDOU = (
    "O lançamento desta linha mudou depois que a janela abriu. Abra de novo e confira."
)
# As condições que não decidem a situação do pedido (espelho da tela: o aviso
# "recalculada pelas outras linhas" do remover de hoje).
_CONDICOES_NEUTRAS_TELA = ("Entregue", "Não devolvido")


def _linha_do_id(id_: str) -> tuple[str, str]:
    pedido, _, sku = str(id_).partition(_LINHA_SEP)
    return pedido.strip(), sku.strip()


async def _itens_do_pedido(session: AsyncSession, pedido: str) -> list[tuple[str | None, int]]:
    """Os produtos do pedido no espelho: (SKU, quantidade), um por linha do pedido. O
    `numero` se repete entre anos: vale o pedido mais recente (como
    `_situacoes_por_pedido`)."""
    rows = (
        await session.execute(
            select(BlingOrder.item_codigo, BlingOrder.item_quantidade, BlingOrder.data)
            .where(BlingOrder.numero == pedido)
            .order_by(BlingOrder.item_index)
        )
    ).all()
    datas = [d for _sku, _q, d in rows if d is not None]
    if datas:
        recente = max(datas)
        rows = [r for r in rows if r[2] == recente]
    return [(sku, int(q or 1)) for sku, q, _d in rows]


async def produtos_abertos(
    session: AsyncSession, por_pedido: dict[str, list[tuple[str | None, int | None]]]
) -> dict[str, list[tuple[str | None, list[str]]]]:
    """Cada produto (SKU, quantidade) de cada pedido aberto em peças pela MESMA
    abertura da janela de lançamento (`pecas_do_pedido`): a composição do kit
    (`_split_kit_composition`), o "a+b" (`_split_compound_skus`) e a mala de
    vários tamanhos (`_split_mala_sizes`), uma peça por unidade. É o que liga cada
    lançamento ao produto dele (services/devolucao_painel.lancamentos_por_produto):
    a coluna Condição de cada linha do painel e a lixeira da lista (M-566). Só lê.
    Uma ida ao banco para todos os pedidos (a composição do kit)."""
    unidades: list[dict] = []
    for pedido, itens in por_pedido.items():
        for n, (sku, qtd) in enumerate(itens):
            for _u in range(max(1, int(qtd or 1))):
                unidades.append({
                    "pedido_bling": pedido,
                    "sku": sku,
                    "produtos": None,
                    "custo_produto": 0.0,
                    "quantidade": 1,
                    "_produto": (pedido, n),
                })
    pecas: dict[tuple[str, int], list[str]] = {}
    if unidades:
        abertas = _split_mala_sizes(
            _split_compound_skus(await _split_kit_composition(session, unidades))
        )
        for r in abertas:
            pecas.setdefault(r["_produto"], []).append((r.get("sku") or "").strip().lower())
    return {
        pedido: [(sku, pecas.get((pedido, n), [])) for n, (sku, _q) in enumerate(itens)]
        for pedido, itens in por_pedido.items()
    }


async def _lancamentos_da_linha(
    session: AsyncSession, pedido: str, sku: str
) -> tuple[list[Devolution], list[Devolution]]:
    """(os lançamentos da linha, todos os do pedido) — a MESMA régua da coluna
    Condição (services/devolucao_painel.lancamentos_por_produto, com os produtos
    abertos como a janela de lançamento abre)."""
    if not pedido:
        return [], []
    do_pedido = list(
        (
            await session.execute(
                select(Devolution)
                .where(Devolution.pedido_bling == pedido)
                .order_by(Devolution.created_at, Devolution.id)
                .execution_options(populate_existing=True)
            )
        ).scalars()
    )
    if not do_pedido:
        return [], []
    produtos = (await produtos_abertos(session, {pedido: await _itens_do_pedido(session, pedido)}))[
        pedido
    ]
    por_produto = painel_contas.lancamentos_por_produto(
        produtos, [(d.sku, d.quantidade) for d in do_pedido]
    )
    posicoes = por_produto.get(sku.strip().lower(), [])
    return [do_pedido[i] for i in posicoes], do_pedido


def _trava_do_remover(row: Devolution) -> str | None:
    """As travas do remover de hoje (services/devolution_delete: a conta a pagar e o estoque), só
    lidas: a janela já mostra que a linha vai ser recusada e por quê."""
    if paga := lancada_no_financeiro(row):
        return paga
    z = finalizada_na_manutencao(row)
    if z:
        # M-838/M-863: a peça entrou no Estoque do DaVinci, num z ou no próprio código (a lixeira
        # recusa).
        return (
            f"Esta peça foi finalizada na Manutenção e {como_finalizou(row, z)}, com entrada no "
            f"Estoque do DaVinci: para desfazer, dê antes a saída do {z} no Estoque."
        )
    if row.estoque_status == ESTOQUE_CONFERINDO:
        return _MSG_CONFERINDO
    if row.estoque_status == ESTOQUE_SEM_CONFIRMACAO and estorno_pendente(row):
        return row.estoque_erro or "O estorno anterior pode ter saído: confira o extrato antes."
    return None


def _condicao_da_peca(d: Devolution) -> str:
    lanc = painel_contas.Lancamento(
        sku=d.sku,
        condicao=d.condicao_produto,
        manutencao_destino=d.manutencao_destino,
        troca_condicao=d.troca_condicao,
    )
    if painel_contas.manutencao_pendente(lanc):
        return "no técnico"
    return painel_contas.condicao_da_tela(lanc) or "sem condição"


def _estoque_da_peca(d: Devolution) -> str:
    """O que o remover faz com o estoque desta peça — a mesma regra do remover de
    hoje (services/devolution_delete.excluir_lancamento: estorna o movimento
    registrado e ainda não estornado) e as mesmas notas da confirmação de hoje."""
    if d.estoque_mov_bling_id and d.estoque_mov_revertido_at is None:
        # A mesma quantidade da baixa (devolution_stock_return.reverse_stock_movement).
        qtd = max(1, int(d.estoque_mov_qty or d.quantidade or 1))
        mov_sku = d.estoque_mov_sku or d.sku
        de = f" de {mov_sku}" if mov_sku else ""
        return f"o estoque devolvido sai ({qtd} un.{de})"
    if d.estoque_status == ESTOQUE_FALHOU:
        return "não mexe no estoque (a entrada não aconteceu)"
    if d.estoque_status == ESTOQUE_SEM_CONFIRMACAO:
        return (
            "a entrada não foi confirmada: confira o estoque do SKU e, se entrou, "
            "ajuste à mão"
        )
    if d.data_devolvido_estoque is not None:
        return (
            "o estoque já devolvido NÃO sai (lançamento antigo, sem registro do "
            "movimento): ajuste à mão"
        )
    return "não mexe no estoque"


def _texto_das_pecas(da_linha: list[Devolution]) -> str:
    """O detalhe da linha na janela: cada peça que sai (SKU, condição, quantidade)
    e o que acontece com o estoque dela. É também o que a janela confirma: a linha
    só sai se o texto de agora for o MESMO que ela mostrou."""
    partes = []
    for d in da_linha:
        qtd = f" ×{d.quantidade}" if (d.quantidade or 1) > 1 else ""
        partes.append(f"{d.sku or 'peça'}{qtd} ({_condicao_da_peca(d)}): {_estoque_da_peca(d)}")
    prefixo = f"{len(da_linha)} peças — " if len(da_linha) > 1 else ""
    return prefixo + "; ".join(partes)


def _recusa(mensagem: str, status_code: int = 409) -> HTTPException:
    return HTTPException(status_code, detail={"mensagem": mensagem})


def _brl(valor: float | None) -> str:
    n = float(valor or 0)
    inteiro, centavos = f"{abs(n):,.2f}".split(".")
    return f"{'-' if n < 0 else ''}R$ {inteiro.replace(',', '.')},{centavos}"


def _nota_da_remocao(out: dict) -> str:
    """O que o remover desfez junto, em uma frase (o mesmo aviso da lixeira de
    hoje: situação, prejuízo, chamado, estorno e o que ficou porque alguém mexeu)."""
    partes: list[str] = []
    if out.get("situacao_revertida"):
        partes.append(f"Pedido voltou para {out['situacao_revertida'].get('nome')}")
    elif out.get("situacao_recalculada"):
        partes.append(f"Pedido foi para {out['situacao_recalculada'].get('nome')}")
    apagados = out.get("prejuizos_apagados") or {}
    n = int(apagados.get("qtd") or 0)
    if n:
        s = "s" if n > 1 else ""
        partes.append(f"{n} prejuízo{s} apagado{s} ({_brl(apagados.get('total'))})")
    if out.get("chamado_apagado"):
        partes.append("chamado apagado")
    frases = [" · ".join(partes)] if partes else []
    if out.get("estoque_estornado"):
        frases.append(out.get("mensagem") or "Estoque estornado.")
    avisos: list[str] = []
    if out.get("situacao_aviso"):
        avisos.append(out["situacao_aviso"])
    for m in out.get("prejuizos_mantidos") or []:
        valor = m.get("valor") if m.get("valor") is not None else m.get("prejuizo")
        de = f" de {_brl(valor)}" if valor is not None else ""
        motivo = m.get("motivo") or "alguém mexeu nele"
        avisos.append(
            f"O prejuízo {m.get('tipo') or ''}{de} ficou: {motivo}. Confira na tela Reembolso."
        )
    if out.get("chamado_mantido"):
        avisos.append(
            f"O chamado ficou: {out['chamado_mantido'].get('motivo')}. Confira na aba Chamados."
        )
    if out.get("chamado_aviso"):
        avisos.append(out["chamado_aviso"])
    if avisos:
        frases.append("Nem tudo foi desfeito: " + " ".join(avisos))
    return ". ".join(f.rstrip(".") for f in frases if f) + ("." if frases else "")


@router.post("/remover-lancamentos")
async def remover_lancamentos(
    body: LoteIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    # A MESMA permissão da lixeira de hoje (DELETE /{id}).
    user: Annotated[User, Depends(require_permission("devolucoes", "delete"))],
) -> dict:
    """A lixeira da lista do painel (M-566): remove o LANÇAMENTO das linhas
    marcadas, uma por vez, pelo remover de hoje. Contrato da peça de seleção
    (services/excluir_varios): até 1.000; cada linha sai inteira ou é recusada
    com o motivo, e as outras seguem; `so_conferir` = o detalhe da janela (as
    peças que saem, o que acontece com o estoque de cada uma e o que o remover de
    hoje pergunta), sem remover nada.

    Linha sem lançamento: recusada ("Sem lançamento."). A devolução, o pedido e
    a linha do painel NÃO são apagados."""
    scope = await resolve_team_scope(session, user)

    async def _linha_conferida(id_: str) -> tuple[str, list[Devolution], list[Devolution]]:
        pedido, sku = _linha_do_id(id_)
        if pedido:
            await _exigir_pedido_da_equipe(session, scope, pedido)
        da_linha, do_pedido = await _lancamentos_da_linha(session, pedido, sku)
        if not da_linha:
            raise _recusa(_MOTIVO_SEM_LANCAMENTO)
        for d in da_linha:
            await _exigir_devolucao_da_equipe(session, scope, d.id)
            trava = _trava_do_remover(d)
            if trava:
                raise _recusa(trava)
        return pedido, da_linha, do_pedido

    async def conferir_um(id_: str) -> dict:
        pedido, da_linha, do_pedido = await _linha_conferida(id_)
        sit = (await _situacoes_por_pedido(session, {pedido})).get(pedido)
        tem_chamado = (
            await session.execute(
                select(Chamado.id).where(Chamado.pedido_bling == pedido).limit(1)
            )
        ).first() is not None
        ids_da_linha = {d.id for d in da_linha}
        outras = any(
            d.id not in ids_da_linha
            and (d.condicao_produto or "") not in _CONDICOES_NEUTRAS_TELA
            for d in do_pedido
        )
        return {
            "texto": _texto_das_pecas(da_linha),
            "pedido_bling": pedido,
            "situacao_bling_nome": sit[1] if sit else None,
            "tem_chamado": tem_chamado,
            "outras_decidem": outras,
            "pecas": [
                {
                    "id": str(d.id),
                    "sku": d.sku,
                    "quantidade": d.quantidade,
                    "condicao_produto": d.condicao_produto,
                    "manutencao": bool(d.manutencao),
                }
                for d in da_linha
            ],
        }

    async def fazer_um(id_: str) -> str | None:
        _pedido, da_linha, _ = await _linha_conferida(id_)
        # A confirmação de hoje: só a linha cuja janela mostrou ESTE texto (as
        # mesmas peças, no mesmo estado de estoque).
        if not body.confirmado(id_) or id_ not in {str(k).strip() for k in body.vistos}:
            raise _recusa(_MOTIVO_CONFIRA_NA_JANELA)
        if not body.confirmado(id_, detalhe=_texto_das_pecas(da_linha)):
            raise _recusa(_MOTIVO_LANCAMENTO_MUDOU)
        # Só valores soltos daqui em diante: o remover faz commit/rollback no meio.
        pecas = [(d.id, (d.sku or "").strip() or "peça") for d in da_linha]
        notas: list[str] = []
        for k, (dev_id, rotulo) in enumerate(pecas):
            try:
                out = await _remover_um_lancamento(session, dev_id, user=user, scope=scope)
            except HTTPException as e:
                d = e.detail if isinstance(e.detail, dict) else {}
                if e.status_code == 404 and d.get("code") == "devolution_not_found":
                    # Saiu no meio (outra pessoa, a lixeira do chamado): nada a remover.
                    await session.rollback()
                    notas.append(f"{rotulo}: já tinha saído")
                    continue
                if k == 0:
                    raise
                await session.rollback()
                falta = len(pecas) - k
                raise _recusa(
                    f"Saiu {k} de {len(pecas)} peças desta linha; "
                    f"{'a outra ficou' if falta == 1 else f'as outras {falta} ficaram'}: "
                    f"{motivo_de(e)}",
                    e.status_code,
                ) from e
            except Exception as e:
                if k == 0:
                    raise
                await session.rollback()
                logger.exception(
                    "remover_lancamentos_falha_no_meio", id=id_, devolution_id=str(dev_id)
                )
                raise _recusa(
                    f"Saiu {k} de {len(pecas)} peças desta linha; a que faltou: {MOTIVO_FALHA}"
                ) from e
            nota = _nota_da_remocao(out)
            if nota:
                notas.append(f"{rotulo}: {nota}" if len(pecas) > 1 else nota)
        return " | ".join(notas) or None

    return await responder_lote(
        body, fazer_um=fazer_um, conferir_um=conferir_um, sessao=session, chave="removidos"
    )


@router.get("/{devolution_id}", response_model=DevolutionOut)
async def get_devolution(
    devolution_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("devolucoes", "view"))],
) -> DevolutionOut:
    """Uma linha só — a tela relê as que estão "conferindo" a entrada no Bling
    (0421) sem recarregar a lista. Fica no FIM do arquivo: as rotas GET fixas
    (/acompanhamento, /order-lookup…) têm que casar antes."""
    row = (
        await session.execute(select(Devolution).where(Devolution.id == devolution_id))
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(404, detail={"code": "devolution_not_found"})
    await _exigir_devolucao_da_equipe(session, await resolve_team_scope(session, user), row.id)
    return await _completar_out(session, row, DevolutionOut.model_validate(row))
