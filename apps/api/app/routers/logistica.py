"""Logística — casos de pós-venda a acompanhar (CRUD manual) + aba Status.

Aba "Logística": formato da planilha (Data | pedido bling | pedido marketplace
| plataforma | conta | STATUS PLATAFORMA | rastreio | localização | STATUS
BLING | Chamado). Cada linha guarda os dados do pedido + a assinatura de status
do Meli (`meli_status`); a partir dela, `/sugestao` devolve os Status Bling
candidatos que a curadoria da planilha já viu — é só uma dica, a classificação
final é do operador.

Aba "Status": cadastro/referência do que fazer pra cada STATUS PLATAFORMA
(alterar status bling, abrir chamado, mensagem). Por enquanto é só cadastro —
não escreve no Bling automaticamente.

Mensagem Threema das regras (tarefa 16, F4/C11 — "só ADM altera quem recebe",
decisão do dono, 23/11): quem recebe vem de Cadastros › Envios Threema (o
envio "Mensagem da regra de status", com uma lista própria por regra ou a
padrão), editado só por admin. O POST e o PATCH das regras IGNORAM o 👤
(`threema_recipients`, congelado como reserva de emergência) com um aviso em
`avisos` — não 422: a aba aberta antes da publicação continua salvando o
resto. Os dois botões de envio (o da regra e o da linha) seguem para quem tem
`logistica:edit`, mandando pelo núcleo do Cadastro; a escolha avulsa de
destinatários que uma aba velha ainda mande é ignorada, também com aviso.

Gated pelo recurso `logistica`.
"""

import dataclasses
import hashlib
from collections.abc import Sequence
from contextvars import ContextVar
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Annotated, Literal
from uuid import UUID

import httpx
import structlog
from arq.jobs import Job, JobStatus
from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from sqlalchemy import desc, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db import get_session
from app.deps.auth import get_current_user, require_permission
from app.deps.team_scope import (
    TeamScope,
    _chave_da_conta,
    clausula_conta,
    conta_no_escopo,
    resolve_team_scope,
)
from app.models import (
    BlingOrder,
    Chamado,
    DevolucaoRastreio,
    Logistica,
    LogisticaMensagemCliente,
    LogisticaStatus,
    LogisticaStatusAnexo,
    LogisticaTracken,
    SituacaoBling,
    StoreInfo,
    User,
    UserRole,
)
from app.config import get_settings
from app.schemas.logistica import (
    AnexoEnviadoOut,
    AnexoOut,
    AtualizarRastreioOut,
    CandidatoOut,
    CepDivergenteOut,
    ChamadoAbaOut,
    EnviarThreemaIn,
    EnviarThreemaOut,
    FlexNaoEntregueAvisoOut,
    FlexNaoEntregueIn,
    FlexNaoEntregueOut,
    FlexNaoEntreguePreviewOut,
    LogisticaCreate,
    LogisticaExportIn,
    LogisticaOut,
    TrackenAlvoOut,
    TrackenFimIn,
    TrackenOut,
    TrackenResultadoIn,
    LogisticaPatch,
    LogisticaProdutoOut,
    LogisticaStatusCreate,
    LogisticaStatusOut,
    LogisticaStatusPatch,
    MensagemBlingOut,
    MensagemBlingPreviewOut,
    MensagemClienteOut,
    MensagemTemplateIn,
    MensagemTemplateOut,
    MensagemAgoraIn,
    MensagemAgoraOut,
    MensagemTesteIn,
    MensagemTesteOut,
    MensagensClienteConfigOut,
    OpcoesOut,
    RecarregarOut,
    RecarregarStatusOut,
    RoboHeartbeatIn,
    RoboLeaseIn,
    RoboLeaseOut,
    RoboResultadoIn,
    StatusBlingOut,
    StatusBlingPreviewOut,
    StatusDetalheOut,
    SugestaoIn,
    SugestaoOut,
    ThreemaDestinatarioOut,
)
from app.services import (
    cep_loja,
    chamados_melhor_envio_abrir,
    flex_nao_entregue,
    flex_pedido_tag,
    logistica_amazon,
    logistica_amazon_bling,
    logistica_amazon_canal,
    logistica_bling,
    logistica_cliente_mensagens,
    logistica_datas,
    logistica_export_xlsx,
    logistica_match,
    logistica_meli,
    logistica_robo,
    logistica_rules,
    logistica_shopee,
    logistica_status_juntar,
    logistica_suspensao_me,
    logistica_temu,
    logistica_tiktok,
    logistica_track,
    logistica_track_sync,
    flex_config,
    threema,
    threema_envios,
    tracken,
)
from app.services.excluir_varios import LoteIn, responder_lote
from app.services.quem_fez import nome_do_usuario
from app.services.plataformas import plataformas_do_cadastro
from app.services.threema_catalogo import K
from app.worker_pool import get_arq_marketplace_pool

logger = structlog.get_logger()

# Quem vê o Flex (admin + cairo SA e churchill, `flex_config.pode_ver`): para os outros a linha sai sem
# `envio_tipo`/`envio_flex` (sem selo "Flex") e `?envio=flex` é 404. Marcado
# uma vez por pedido (dependência do router, async: roda na mesma tarefa da
# rota) e lido em `_to_out` — que tem muitos chamadores e nenhum usuário.
_ver_flex: ContextVar[bool] = ContextVar("logistica_ver_flex", default=False)


async def _marca_quem_ve_flex(user: Annotated[User | None, Depends(get_current_user)]) -> None:
    _ver_flex.set(flex_config.pode_ver(user))


router = APIRouter(
    prefix="/api/logistica", tags=["logistica"], dependencies=[Depends(_marca_quem_ve_flex)]
)

# M-766 (11/12/2026): o filtro da aba recebe o CÓDIGO da plataforma (ml,
# shopee...) e casa os textos gravados em `logistica.plataforma` pelo cadastro
# (Cadastros › Contas › Plataforma) — ver `_filtro_plataforma`. Saiu o
# dicionário fixo código → rótulo.


async def _plataformas_cadastro(session: AsyncSession) -> list[tuple[str, str]]:
    """Os pares (código, nome) do cadastro de plataformas (M-756), lidos uma vez."""
    return [(p["codigo"], p["nome"]) for p in await plataformas_do_cadastro(session)]


def _status_detalhe(c: Logistica) -> list[StatusDetalheOut]:
    """Assinatura da plataforma aberta linha a linha + a data de cada campo
    (`logistica.status_datas`). É o que o balãozinho da coluna mostra."""
    datas = c.status_datas if isinstance(c.status_datas, dict) else {}
    out: list[StatusDetalheOut] = []
    for linha in logistica_rules.detalhe_para(c.plataforma, c.meli_status or {}):
        carimbo = datas.get(linha["campo"])
        carimbo = carimbo if isinstance(carimbo, dict) else {}
        out.append(
            StatusDetalheOut(
                campo=linha["campo"],
                rotulo=linha["rotulo"],
                valor=linha["valor"],
                em=str(carimbo["em"]) if carimbo.get("em") else None,
                fonte=str(carimbo["fonte"]) if carimbo.get("fonte") else None,
            )
        )
    return out


async def _produtos_map(
    session: AsyncSession, numeros: set[str | None]
) -> dict[str, list[LogisticaProdutoOut]]:
    """Itens (nome + SKU) de cada pedido, pelo espelho `bling_orders` (uma linha
    por item, casada pelo `numero` == `pedido_bling` — o mesmo join do escopo de
    equipe). Em LOTE: a listagem tem milhares de linhas, uma query por linha
    mataria a página. Dedup por (sku, nome) — o espelho pode repetir o pedido."""
    limpos = {n for n in numeros if n}
    if not limpos:
        return {}
    res = await session.execute(
        select(
            BlingOrder.numero,
            BlingOrder.item_codigo,
            BlingOrder.item_descricao,
            BlingOrder.item_quantidade,
        )
        .where(BlingOrder.numero.in_(list(limpos)))
        .order_by(BlingOrder.numero, BlingOrder.item_index)
    )
    out: dict[str, list[LogisticaProdutoOut]] = {}
    vistos: dict[str, set[tuple[str, str]]] = {}
    for numero, sku, nome, qtd in res:
        if not numero or (not sku and not nome):
            continue
        chave = (sku or "", nome or "")
        if chave in vistos.setdefault(numero, set()):
            continue
        vistos[numero].add(chave)
        out.setdefault(numero, []).append(
            LogisticaProdutoOut(sku=sku, nome=nome, quantidade=qtd)
        )
    return out


async def _produtos_for(session: AsyncSession, c: Logistica) -> list[LogisticaProdutoOut]:
    """Itens de UMA linha (endpoints de create/patch/ações por linha)."""
    if not c.pedido_bling:
        return []
    m = await _produtos_map(session, {c.pedido_bling})
    return m.get(c.pedido_bling, [])


def _mensagem_out(m: LogisticaMensagemCliente) -> MensagemClienteOut:
    return MensagemClienteOut(
        evento=m.evento,
        evento_label=logistica_cliente_mensagens.EVENTO_LABELS_PT.get(m.evento, m.evento),
        assunto=m.assunto or "",
        enviado_em=m.enviado_em,
        erro=m.erro,
        tentativas=m.tentativas or 0,
    )


async def _mensagens_map(
    session: AsyncSession, ids: set[UUID]
) -> dict[UUID, list[MensagemClienteOut]]:
    """Histórico de mensagens ao cliente de todos os pedidos da página, numa
    query só (só linhas Amazon têm; as outras voltam vazias)."""
    if not ids:
        return {}
    rows = (
        await session.execute(
            select(LogisticaMensagemCliente)
            .where(LogisticaMensagemCliente.logistica_id.in_(list(ids)))
            .order_by(LogisticaMensagemCliente.created_at)
        )
    ).scalars().all()
    out: dict[UUID, list[MensagemClienteOut]] = {}
    for m in rows:
        out.setdefault(m.logistica_id, []).append(_mensagem_out(m))
    return out


async def _mensagens_for(session: AsyncSession, c: Logistica) -> list[MensagemClienteOut]:
    return (await _mensagens_map(session, {c.id})).get(c.id, [])


def _chamado_aba_out(ch: Chamado) -> ChamadoAbaOut:
    return ChamadoAbaOut(
        id=ch.id,
        chamado=(ch.chamado or "").strip() or None,
        canal=ch.canal or "",
        origem=ch.origem or "",
        resolvido=bool(ch.resolvido),
        data=ch.data,
        created_at=ch.created_at,
    )


async def _chamados_aba_map(
    session: AsyncSession, pedidos: set[str]
) -> dict[str, ChamadoAbaOut]:
    """Ticket da aba Chamados por pedido Bling, numa query só (DISTINCT ON):
    prefere o ABERTO mais recente; sem aberto, o encerrado mais recente. É o
    que a coluna Chamado mostra enquanto a linha não tem protocolo (Vinicius
    17/09, Amazon 291365: SAFE-T se abre na mão e a Amazon não tem API — ao
    menos dá pra ver se alguém já abriu ou se está pendente)."""
    pedidos = {p for p in pedidos if (p or "").strip()}
    if not pedidos:
        return {}
    rows = (
        await session.execute(
            select(Chamado)
            .where(Chamado.pedido_bling.in_(pedidos))
            .distinct(Chamado.pedido_bling)
            .order_by(Chamado.pedido_bling, Chamado.resolvido.asc(), Chamado.created_at.desc())
        )
    ).scalars().all()
    return {ch.pedido_bling: _chamado_aba_out(ch) for ch in rows if ch.pedido_bling}


async def _chamado_aba_for(session: AsyncSession, c: Logistica) -> ChamadoAbaOut | None:
    return (await _chamados_aba_map(session, {c.pedido_bling or ""})).get(c.pedido_bling or "")


async def _voltas_map(
    session: AsyncSession, pedidos: set[str]
) -> dict[str, DevolucaoRastreio]:
    """Pacote de VOLTA de cada pedido da página (tabela da aba Acompanhamento),
    numa query só — só os que têm código ou localização da volta."""
    pedidos = {p for p in pedidos if (p or "").strip()}
    if not pedidos:
        return {}
    rows = (
        await session.execute(
            select(DevolucaoRastreio).where(
                DevolucaoRastreio.pedido_bling.in_(pedidos),
                or_(
                    func.coalesce(func.btrim(DevolucaoRastreio.rastreio), "") != "",
                    func.coalesce(func.btrim(DevolucaoRastreio.localizacao), "") != "",
                    DevolucaoRastreio.rastreio_auto.is_not(None),
                    DevolucaoRastreio.localizacao_auto.is_not(None),
                ),
            )
        )
    ).scalars().all()
    return {r.pedido_bling: r for r in rows}


async def _volta_for(session: AsyncSession, c: Logistica) -> DevolucaoRastreio | None:
    return (await _voltas_map(session, {c.pedido_bling or ""})).get(c.pedido_bling or "")


def _volta_campos(volta: DevolucaoRastreio | None) -> dict:
    """Campos `volta_*` do LogisticaOut. O que foi digitado na aba
    Acompanhamento vence o automático, como lá."""
    if volta is None:
        return {}
    loc_manual = (volta.localizacao or "").strip()
    loc = loc_manual or (volta.localizacao_auto or "").strip() or None
    codigo = (volta.rastreio or "").strip() or (volta.rastreio_auto or "").strip()
    return {
        "volta_rastreio": codigo or None,
        "volta_localizacao": loc,
        "volta_localizacao_em": (
            volta.localizacao_data if loc_manual else volta.localizacao_auto_data
        ),
        "volta_grave": bool(logistica_track.evento_grave_volta(loc)),
    }


def _to_out(
    c: Logistica,
    rules: list[LogisticaStatus] | None = None,
    produtos: list[LogisticaProdutoOut] | None = None,
    mensagens: list[MensagemClienteOut] | None = None,
    chamado_aba: ChamadoAbaOut | None = None,
    volta: DevolucaoRastreio | None = None,
    tracken_linha: LogisticaTracken | None = None,
    cliente_bling: str | None = None,
    ceps: cep_loja.CepsDoPedido | None = None,
    flex_saida: dict[str, str] | None = None,
) -> LogisticaOut:
    """`rules` = candidatas da aba Status que casam a chave deste pedido (máquina
    de estados). A regra ATIVA (desambiguada pela situação atual do Bling) alimenta
    match/setinha/resumo; o conjunto alimenta monitorar/resolvido."""
    rules = rules or []
    rule = logistica_match.regra_ativa(rules, c.status_bling)
    # Canal Amazon: o persistido ou, enquanto o enrich não passou, o que dá pra
    # deduzir agora da assinatura + serviço do Bling.
    canal = logistica_amazon_canal.canal_exibido(
        c.amazon_canal
        or logistica_amazon_canal.classificar(c.meli_status or {}, c.servico_envio)
    )
    return LogisticaOut(
        id=c.id,
        data=c.data,
        pedido_bling=c.pedido_bling,
        pedido_marketplace=c.pedido_marketplace,
        plataforma=c.plataforma,
        conta=c.conta,
        produtos=produtos or [],
        meli_status=c.meli_status or {},
        status_plataforma=logistica_rules.assinatura_para(c.plataforma, c.meli_status or {}),
        status_detalhe=_status_detalhe(c),
        rastreio=c.rastreio,
        localizacao=c.localizacao,
        localizacao_at=c.localizacao_at,
        rastreio_lido_em=c.rastreio_lido_em,
        status_lido_em=c.status_lido_em,
        divergencia=c.divergencia,
        status_bling=c.status_bling,
        chamado=c.chamado,
        observacao=c.observacao,
        chamado_auto_at=c.chamado_auto_at,
        chamado_auto_erro=c.chamado_auto_erro,
        amazon_canal=canal,
        amazon_canal_label=logistica_amazon_canal.CANAL_LABELS_PT.get(canal or "", ""),
        servico_envio=c.servico_envio,
        envio_tipo=c.envio_tipo if _ver_flex.get() else None,
        envio_flex=c.envio_flex if _ver_flex.get() else None,
        flex_saida=flex_saida,
        tracken=_tracken_out(tracken_linha) if _ver_flex.get() else None,
        cep_divergente=_cep_divergente_out(ceps) if _ver_flex.get() else None,
        postagem_data=c.postagem_data,
        previsao_correios=c.previsao_correios,
        prazo_entrega_amazon=c.prazo_entrega_amazon,
        entregue_em=c.entregue_em,
        problema_correios=c.problema_correios,
        **_volta_campos(volta),
        # Aba Flex (16/11/2026): sem o nome gravado na linha (só a Amazon grava),
        # vale o destinatário do pedido no Bling — só para mostrar.
        cliente_nome=c.cliente_nome or cliente_bling,
        cliente_email=c.cliente_email,
        bling_enriquecido_em=c.bling_enriquecido_em,
        aviso_previsao_correios_at=c.aviso_previsao_correios_at,
        aviso_prazo_amazon_3d_at=c.aviso_prazo_amazon_3d_at,
        aviso_prazo_amazon_vencido_at=c.aviso_prazo_amazon_vencido_at,
        mensagens_cliente=mensagens or [],
        chamado_aba=chamado_aba,
        suspensao_status=c.suspensao_status,
        suspensao_em=c.suspensao_em,
        suspensao_detalhe=c.suspensao_detalhe,
        acao_match=rule is not None,
        acao_status_id=rule.id if rule is not None else None,
        acao_resumo=logistica_match.resumo_acoes(rule),
        acao_monitorar=logistica_match.deve_monitorar(rules, c.status_bling),
        # Devolução viva sem regra pro estado atual (buraco na matriz) não se
        # esconde: sem isso o pedido some do painel esperando uma transição que
        # não existe. "Problemas" no Bling NÃO é exceção (o passe-livre de 360d
        # saiu em 17/09): obedece o Monitorar cadastrado pro estado, como todos.
        acao_resolvido=logistica_match.estado_resolvido(
            rules,
            c.status_bling,
            threema_enviado=c.threema_enviado_at is not None,
            chamado_aberto=bool((c.chamado or "").strip()),
            mensagem_bling_regra_id=c.mensagem_bling_regra_id,
        )
        and not logistica_match.devolucao_travada(
            rules,
            plataforma=c.plataforma,
            meli_status=c.meli_status or {},
            status_bling=c.status_bling,
        ),
        created_by=c.created_by,
        created_at=c.created_at,
        updated_at=c.updated_at,
    )


def _tracken_out(tk: LogisticaTracken | None) -> TrackenOut | None:
    """Coluna "Tracken" (aba Flex): o que a transportadora do Flex diz."""
    if tk is None:
        return None
    out = TrackenOut.model_validate(tk)
    out.problema = out.tentativas > 0 or any(
        tracken.eh_problema(t)
        for t in (out.status, out.ultimo_evento, *(e.descricao for e in out.historico))
    )
    return out


def _cep_divergente_out(ceps: cep_loja.CepsDoPedido | None) -> CepDivergenteOut | None:
    """Aba Flex (30/11/2026): o aviso "CEP do Bling diferente do da entrega"."""
    if ceps is None or not ceps.diferentes:
        return None
    bling, entrega = cep_loja.formatar(ceps.bling), cep_loja.formatar(ceps.loja)
    if not bling or not entrega:
        return None
    return CepDivergenteOut(bling=bling, entrega=entrega, nf_segura=ceps.nf_segura)


async def _ceps_flex_map(
    session: AsyncSession, rows: Sequence[Logistica]
) -> dict[str, cep_loja.CepsDoPedido]:
    """Os dois CEPs (Bling × entrega) dos pedidos Flex da página — o aviso da
    linha na aba Flex. Só quem vê o Flex. `nf_segura` só nos que a NF
    automática do DaVinci de fato segura (o ML com NF_AUTO_ML=false sai pelo
    robô do Eduardo: a dica da linha não pode dizer que a nota está segura)."""
    numeros = {(c.pedido_bling or "").strip() for c in rows if c.envio_flex is True} - {""}
    if not numeros or not _ver_flex.get():
        return {}
    ceps = await cep_loja.ceps_por_numero(session, numeros)
    divergentes = [n for n, c in ceps.items() if c.diferentes]
    if divergentes:
        seguros = await cep_loja.nf_automatica_segura(session, divergentes)
        for n in seguros & set(divergentes):
            ceps[n] = dataclasses.replace(ceps[n], nf_segura=True)
    return ceps


async def _trackens_map(
    session: AsyncSession, rows: Sequence[Logistica]
) -> dict[UUID, LogisticaTracken]:
    """A leitura do Tracken de cada pedido Flex da página (só quem vê o Flex)."""
    ids = [c.id for c in rows if c.envio_flex is True]
    if not ids or not _ver_flex.get():
        return {}
    res = await session.execute(
        select(LogisticaTracken).where(LogisticaTracken.logistica_id.in_(ids))
    )
    return {t.logistica_id: t for t in res.scalars().all()}


async def _nomes_bling_map(
    session: AsyncSession, rows: Sequence[Logistica]
) -> dict[str, str]:
    """Coluna "Cliente" da aba Flex (Vinicius, 16/11/2026): o destinatário do
    pedido no Bling (espelho; uma linha por item — vale o primeiro nome
    preenchido), para os pedidos Flex sem o nome gravado. Só quem vê o Flex."""
    numeros = {
        (c.pedido_bling or "").strip()
        for c in rows
        if c.envio_flex is True and not (c.cliente_nome or "").strip()
    } - {""}
    if not numeros or not _ver_flex.get():
        return {}
    res = await session.execute(
        select(BlingOrder.numero, func.min(BlingOrder.nome_destinatario))
        .where(
            BlingOrder.numero.in_(sorted(numeros)),
            BlingOrder.nome_destinatario.is_not(None),
            BlingOrder.nome_destinatario != "",
        )
        .group_by(BlingOrder.numero)
    )
    return {str(n): str(nome).strip() for n, nome in res.all() if n and nome}


async def _match_rules(session: AsyncSession, c: Logistica) -> list[LogisticaStatus]:
    """Candidatas da aba Status que casam a chave (assinatura PT) do pedido."""
    rows = (await session.execute(select(LogisticaStatus))).scalars().all()
    assinatura = logistica_rules.assinatura_para(c.plataforma, c.meli_status or {})
    return logistica_match.find_matching_rules(
        list(rows),
        assinatura=assinatura,
        plataforma=logistica_match.plataforma_regra_da_linha(c),
        localizacao=logistica_match.localizacao_da_linha(c),
    )


def _to_status_out(s: LogisticaStatus, avisos: Sequence[str] | None = None) -> LogisticaStatusOut:
    return LogisticaStatusOut(
        id=s.id,
        plataforma=s.plataforma,
        status_plataforma=s.status_plataforma,
        status_atual=s.status_atual,
        localizacao_contem=s.localizacao_contem,
        alterar_status_bling=s.alterar_status_bling,
        monitoramento=s.monitoramento,
        abrir_chamado=s.abrir_chamado,
        abrir_reembolso=s.abrir_reembolso,
        mensagem_chamado=s.mensagem_chamado,
        mensagem_bling=s.mensagem_bling,
        mensagem_threema=s.mensagem_threema,
        threema_recipients=s.threema_recipients,
        avisos=list(avisos or []),
        anexos=[
            AnexoOut(
                id=a.id,
                filename=a.filename,
                content_type=a.content_type,
                size_bytes=a.size_bytes,
                created_at=a.created_at,
            )
            for a in s.anexos
        ],
        created_by=s.created_by,
        created_at=s.created_at,
        updated_at=s.updated_at,
    )


def _clean(v: str | None) -> str | None:
    if v is None:
        return None
    v = v.strip()
    return v or None


def _clean_meli(m: dict[str, str] | None) -> dict[str, str]:
    """Mantém só os campos conhecidos com valor não-vazio: os 8 do Meli mais o
    `return_type` que o sweep do TikTok grava (devolução × só reembolso) e o
    `return_destino` do ML (galpão × loja) — uma edição manual da assinatura
    não pode apagá-los."""
    if not m:
        return {}
    campos = [*logistica_rules.FIELD_ORDER, "return_type", logistica_rules.RETURN_DESTINO_KEY]
    return {f: str(m[f]).strip() for f in campos if m.get(f) and str(m[f]).strip()}


# ---- Opções + sugestão ----


@router.get("/opcoes", response_model=OpcoesOut)
async def opcoes(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("logistica", "view"))],
) -> OpcoesOut:
    # Só situações que existem no Bling hoje (`ativo` — sync diário do catálogo).
    nomes = (
        await session.execute(
            select(SituacaoBling.nome)
            .where(SituacaoBling.ativo.is_(True))
            .distinct()
            .order_by(SituacaoBling.nome)
        )
    ).scalars().all()
    return OpcoesOut(
        field_order=logistica_rules.FIELD_ORDER,
        field_labels=logistica_rules.FIELD_LABELS,
        field_options=logistica_rules.FIELD_OPTIONS,
        status_bling_options=[n for n in nomes if n],
    )


@router.post("/sugestao", response_model=SugestaoOut)
async def sugestao(
    body: SugestaoIn,
    _user: Annotated[User, Depends(require_permission("logistica", "view"))],
) -> SugestaoOut:
    cand = logistica_rules.sugerir(body.meli_status)
    return SugestaoOut(candidatos=[CandidatoOut(**c) for c in cand])


# ---- Aba Status (cadastro) ----

# Quem recebe a Mensagem Threema de uma regra (tarefa 16, F4/C11): Cadastros ›
# Envios Threema, só admin. O 👤 e a escolha avulsa da tela de antes são
# ignorados, com estes avisos.
_EM_CADASTROS = "Cadastros › Threema (só admin)"
_AVISO_PESSOA_IGNORADA = (
    f"Quem recebe a Mensagem Threema agora é escolhido em {_EM_CADASTROS}: "
    "o 👤 mandado não foi gravado."
)
_AVISO_ESCOLHA_IGNORADA = (
    f"Quem recebe a Mensagem Threema é escolhido em {_EM_CADASTROS}: a escolha "
    "feita na tela não vale — a mensagem foi para a lista da regra."
)


async def _load_status(session: AsyncSession, status_id: UUID) -> LogisticaStatus | None:
    return (
        await session.execute(
            select(LogisticaStatus)
            .options(selectinload(LogisticaStatus.anexos))
            .where(LogisticaStatus.id == status_id)
        )
    ).scalar_one_or_none()


@router.get("/status", response_model=list[LogisticaStatusOut])
async def list_status(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("logistica", "view"))],
) -> list[LogisticaStatusOut]:
    stmt = (
        select(LogisticaStatus)
        .options(selectinload(LogisticaStatus.anexos))
        .order_by(LogisticaStatus.status_plataforma)
    )
    rows = (await session.execute(stmt)).scalars().all()
    return [_to_status_out(s) for s in rows]


@router.post("/status", response_model=LogisticaStatusOut, status_code=status.HTTP_201_CREATED)
async def create_status(
    body: LogisticaStatusCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("logistica", "edit"))],
) -> LogisticaStatusOut:
    s = LogisticaStatus(
        plataforma=_clean(body.plataforma),
        status_plataforma=_clean(body.status_plataforma),
        status_atual=logistica_match.juntar_status_atual(body.status_atual),
        localizacao_contem=logistica_match.juntar_localizacao_contem(body.localizacao_contem),
        alterar_status_bling=_clean(body.alterar_status_bling),
        monitoramento=bool(body.monitoramento),
        abrir_chamado=bool(body.abrir_chamado),
        abrir_reembolso=bool(body.abrir_reembolso),
        mensagem_chamado=_clean(body.mensagem_chamado),
        mensagem_bling=_clean(body.mensagem_bling),
        mensagem_threema=_clean(body.mensagem_threema),
        created_by=user.id,
    )
    session.add(s)
    # M-793: a regra que contradiz outra não grava (409); a igual a outra(s)
    # vira uma só com ela (fica a mais antiga — pode não ser esta).
    ret = await _conferir_contradicao(session, s)
    juntada = await logistica_status_juntar.juntar_iguais(
        session, s.id, usuario=str(user.id), origem="incluir", ret=ret
    )
    await session.commit()
    avisos = []
    if _clean(body.threema_recipients):
        # O 👤 não é mais gravado (tarefa 16, F4/C11): a regra nova usa a lista
        # padrão do envio até o admin dar uma lista própria a ela.
        avisos.append(_AVISO_PESSOA_IGNORADA)
        # Juntou: o id que existe é o da regra que ficou.
        ficou = juntada.manter.id if juntada is not None else s.id
        logger.info("logistica_status_threema_ignorado", status_id=str(ficou), por=str(user.id))
    return await _status_gravado(session, s.id, avisos, juntada)


async def _conferir_contradicao(
    session: AsyncSession,
    s: LogisticaStatus,
    antes: SimpleNamespace | None = None,
) -> logistica_status_juntar.Retrato:
    """M-793: 409 (`detail.message` + o `id` da outra) quando a regra gravada
    tem a mesma chave de outra, alguma Situação em comum e ações diferentes.
    `antes` = a regra antes do PATCH (só barra se a edição mudou chave,
    Situação ou ações). Desfaz o que estava pendente na sessão."""
    ret = await logistica_status_juntar.retrato(session)
    try:
        logistica_status_juntar.conferir(
            s, ret, antes=logistica_status_juntar.foto(antes, ret) if antes is not None else None
        )
    except logistica_status_juntar.RegraContradizError as e:
        detail = e.detail()  # antes do rollback, que expira as linhas
        await session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, detail=detail) from e
    return ret


async def _status_gravado(
    session: AsyncSession,
    status_id: UUID,
    avisos: Sequence[str],
    juntada: logistica_status_juntar.Juntada | None,
) -> LogisticaStatusOut:
    """A resposta do POST/PATCH: a regra que ficou (a mais antiga, se juntou),
    os ids que saíram e os avisos."""
    if juntada is None:
        return _to_status_out(await _load_status(session, status_id), avisos)
    out = _to_status_out(
        await _load_status(session, juntada.manter.id),
        logistica_status_juntar.avisos_sem_repetir(avisos, juntada.avisos),
    )
    out.removidas = list(juntada.removidas)
    return out


def _copia_da_regra(s: LogisticaStatus) -> SimpleNamespace:
    """A regra antes da edição (só o que conta na chave, Situação e ações)."""
    return SimpleNamespace(
        id=s.id,
        plataforma=s.plataforma,
        status_plataforma=s.status_plataforma,
        status_atual=s.status_atual,
        localizacao_contem=s.localizacao_contem,
        alterar_status_bling=s.alterar_status_bling,
        monitoramento=s.monitoramento,
        abrir_chamado=s.abrir_chamado,
        abrir_reembolso=s.abrir_reembolso,
        mensagem_chamado=s.mensagem_chamado,
        mensagem_bling=s.mensagem_bling,
        mensagem_threema=s.mensagem_threema,
        threema_recipients=s.threema_recipients,
    )


@router.patch("/status/{status_id}", response_model=LogisticaStatusOut)
async def patch_status(
    status_id: UUID,
    body: LogisticaStatusPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("logistica", "edit"))],
) -> LogisticaStatusOut:
    """Edita uma regra. O 👤 (`threema_recipients`) é IGNORADO (tarefa 16,
    F4/C11: quem recebe é escolhido em Cadastros › Envios Threema, só por
    admin), com um aviso em `avisos` quando o valor mandado mudaria algo — a
    aba aberta antes da publicação manda o 👤 de sempre junto com o resto."""
    s = await _load_status(session, status_id)
    if s is None:
        raise HTTPException(404, detail={"code": "logistica_status_not_found"})
    antes = _copia_da_regra(s)

    data = body.model_dump(exclude_unset=True)
    if "plataforma" in data:
        s.plataforma = _clean(data["plataforma"])
    if "status_plataforma" in data:
        s.status_plataforma = _clean(data["status_plataforma"])
    if "status_atual" in data:
        s.status_atual = logistica_match.juntar_status_atual(data["status_atual"])
    if "localizacao_contem" in data:
        s.localizacao_contem = logistica_match.juntar_localizacao_contem(
            data["localizacao_contem"]
        )
    if "alterar_status_bling" in data:
        s.alterar_status_bling = _clean(data["alterar_status_bling"])
    if "monitoramento" in data:
        s.monitoramento = bool(data["monitoramento"])
    if "abrir_chamado" in data:
        s.abrir_chamado = bool(data["abrir_chamado"])
    if "abrir_reembolso" in data:
        s.abrir_reembolso = bool(data["abrir_reembolso"])
    if "mensagem_chamado" in data:
        s.mensagem_chamado = _clean(data["mensagem_chamado"])
    if "mensagem_bling" in data:
        s.mensagem_bling = _clean(data["mensagem_bling"])
    if "mensagem_threema" in data:
        s.mensagem_threema = _clean(data["mensagem_threema"])
    avisos = []
    if "threema_recipients" in data and _clean(data["threema_recipients"]) != _clean(
        s.threema_recipients
    ):
        avisos.append(_AVISO_PESSOA_IGNORADA)
        logger.info("logistica_status_threema_ignorado", status_id=str(s.id), por=str(user.id))

    # M-793: barra a edição que cria contradição; junta se ficou igual a outra.
    ret = await _conferir_contradicao(session, s, antes)
    juntada = await logistica_status_juntar.juntar_iguais(
        session, s.id, usuario=str(user.id), origem="editar", ret=ret
    )
    await session.commit()
    return await _status_gravado(session, s.id, avisos, juntada)


# O item único da rota de antes do seletor (abaixo): não é ID do Threema (não
# tem o formato), só a chave do quadradinho da tela de antes.
_DESTINATARIO_DA_TELA_ANTIGA = ThreemaDestinatarioOut(
    id="CADASTRO-ENVIOS-THREEMA",
    nome="Quem recebe a regra em Cadastros › Threema",
)


@router.get("/threema/destinatarios", response_model=list[ThreemaDestinatarioOut])
async def threema_destinatarios(
    _user: Annotated[User, Depends(require_permission("logistica", "view"))],
) -> list[ThreemaDestinatarioOut]:
    """O seletor do 👤 da tela de ANTES da F4 (tarefa 16, revisão F4): a aba
    aberta antes da publicação ainda chama esta rota ao clicar em Enviar.
    Sem ela (404), o modal velho dizia "Nenhum destinatário configurado" e
    travava o Enviar das regras sem 👤. Agora devolve um item só, sem ID do
    Threema: o modal velho o marca, o POST leva `recipients` e o envio ignora
    a escolha com aviso (vai para quem recebe a regra no Cadastro); o
    "Salvar" do 👤 velho também é ignorado com aviso. A tela nova não usa.
    Sai junto com as fontes antigas, 30 dias depois da F4."""
    return [_DESTINATARIO_DA_TELA_ANTIGA]


@router.post("/status/{status_id}/enviar-threema", response_model=EnviarThreemaOut)
async def enviar_threema(
    status_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("logistica", "edit"))],
    payload: EnviarThreemaIn | None = None,
) -> EnviarThreemaOut:
    """Envia a `mensagem_threema` desta linha da aba Status para quem recebe
    a regra em Cadastros › Envios Threema (a lista própria dela ou a padrão;
    tarefa 16, F4/C11). `pedido`/`loja` opcionais entram no topo da mensagem;
    `recipients` (a escolha avulsa da tela de antes) é ignorado, com aviso.
    404 se a linha some; 422 sem mensagem, sem ninguém para receber ou sem
    config."""
    payload = payload or EnviarThreemaIn()
    s = await _load_status(session, status_id)
    if s is None:
        raise HTTPException(404, detail={"code": "logistica_status_not_found"})
    texto = (s.mensagem_threema or "").strip()
    if not texto:
        raise HTTPException(422, detail={"code": "logistica_sem_mensagem_threema"})
    avisos = _escolha_avulsa_ignorada(payload, onde="regra", status_id=status_id)
    texto = threema.compose_texto(texto, pedido=payload.pedido, loja=payload.loja)
    result = await _mandar_mensagem_da_regra(session, status_id, texto)
    logger.info(
        "logistica_threema_enviado",
        status_id=str(status_id),
        via=result["via"],
        sent=len(result["sent"]),
        failed=len(result["failed"]),
    )
    return EnviarThreemaOut(sent=result["sent"], failed=result["failed"], avisos=avisos)


def _escolha_avulsa_ignorada(payload: EnviarThreemaIn, **contexto) -> list[str]:
    """A escolha avulsa de quem recebe (o modal de antes) não vale mais: só
    admin escolhe, em Cadastros › Envios Threema (tarefa 16, F4/C11)."""
    if payload.recipients is None:
        return []
    logger.info(
        "logistica_threema_escolha_ignorada",
        escolhidos=len(payload.recipients),
        **{k: str(v) for k, v in contexto.items()},
    )
    return [_AVISO_ESCOLHA_IGNORADA]


async def _mandar_mensagem_da_regra(
    session: AsyncSession, regra_id: UUID, texto: str
) -> dict:
    """A Mensagem Threema de uma regra pelo núcleo do Cadastro (tarefa 16,
    F4/C11): a lista própria da regra (escopo) ou a padrão do envio, com o
    remetente de sempre (`logistica`, do catálogo). O núcleo põe a marca do
    registro.

    * Ninguém para receber → 422 `sem_destinatarios` (no ninguém válido do
      Cadastro o núcleo já gravou o registro `ok=false` e acendeu o sino dos
      admins; pela configuração antiga — emergência ou sem semente — é a
      lista vazia de antes).
    * Sem config do Threema → 422 com o código do erro, como antes."""
    try:
        result = await threema_envios.enviar(
            K.LOGISTICA_MENSAGEM_REGRA, texto, escopo=regra_id, session=session
        )
    except threema.ThreemaConfigError as e:
        raise HTTPException(422, detail={"code": str(e)}) from e
    if result["motivo"] == threema_envios.DESLIGADO:  # o item 1 não desliga; por garantia
        raise HTTPException(
            422,
            detail={
                "code": "envio_desligado",
                "message": f"Este envio está desligado em {_EM_CADASTROS}.",
            },
        )
    if result["motivo"]:
        antiga = result["via"] == "legado"
        raise HTTPException(
            422,
            detail={
                "code": "sem_destinatarios",
                "message": (
                    "Ninguém recebe esta mensagem pela configuração antiga (o 👤 da regra "
                    "e a lista do servidor estão vazios)."
                    if antiga
                    else "Ninguém recebe esta mensagem: escolha quem recebe em "
                    f"{_EM_CADASTROS}."
                ),
            },
        )
    return result


# A regra que não existe (já removida em outra aba, ou o id nem é de regra da aba Status). O
# `code` é o de sempre (a tela de antes mostrava só ele); a frase é a das recusas da lixeira.
_REGRA_NAO_ENCONTRADA = {
    "code": "logistica_status_not_found",
    "mensagem": "Regra não encontrada (já foi removida?).",
}


async def _remover_regra_status(session: AsyncSession, status_id: UUID) -> None:
    """A remoção de UMA regra da aba Status — a do DELETE de hoje e, desde a M-560, a de cada
    regra marcada na lixeira (POST /status/excluir-varios). A regra tem que existir na tabela da
    aba Status (id de caso ou de outra coisa não acha nada: 404). As imagens dela e a lista própria
    de quem recebe a Mensagem Threema saem junto (CASCADE), como sempre. NÃO confere uso: hoje
    nenhuma regra é recusada por casar com caso (nenhum caso aponta para a regra). Não faz commit:
    o DELETE faz; no lote, a peça faz um por regra."""
    s = (
        await session.execute(select(LogisticaStatus).where(LogisticaStatus.id == status_id))
    ).scalar_one_or_none()
    if s is None:
        raise HTTPException(404, detail=_REGRA_NAO_ENCONTRADA)
    await session.delete(s)


@router.delete("/status/{status_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_status(
    status_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("logistica", "edit"))],
) -> None:
    await _remover_regra_status(session, status_id)
    await session.commit()
    return None


def _id_da_regra(id_: str) -> UUID:
    """O id da tela como UUID; o que não é UUID não é regra (a mesma recusa da que não existe)."""
    try:
        return UUID(str(id_).strip())
    except (ValueError, TypeError, AttributeError) as e:
        raise HTTPException(404, detail=_REGRA_NAO_ENCONTRADA) from e


async def _nomes_das_regras(session: AsyncSession, ids: list[str]) -> dict[str, str]:
    """"Plataforma · Status plataforma" de cada regra (o nome da janela e das recusas)."""
    validos: list[UUID] = []
    for i in ids:
        try:
            validos.append(UUID(i))
        except ValueError:
            continue
    if not validos:
        return {}
    linhas = (
        await session.execute(
            select(
                LogisticaStatus.id, LogisticaStatus.plataforma, LogisticaStatus.status_plataforma
            ).where(LogisticaStatus.id.in_(validos))
        )
    ).all()
    nomes: dict[str, str] = {}
    for r in linhas:
        plataforma = (r.plataforma or "").strip() or "Geral"
        nomes[str(r.id)] = f"{plataforma} · {(r.status_plataforma or '').strip() or '—'}"
    return nomes


@router.post("/status/excluir-varios")
async def excluir_varias_regras_status(
    body: LoteIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("logistica", "edit"))],
) -> dict:
    """M-560 (06/12/2026, pedido do dono; regra 18, a peça da M-550): a lixeira da aba Status
    remove as regras MARCADAS de uma vez (contrato em app/services/excluir_varios.py).

    A mesma permissão do DELETE de hoje (logistica:edit) e, em CADA regra, a mesma remoção
    (`_remover_regra_status`): a que não existe é recusada com o motivo e as outras seguem; cada
    regra sai inteira (com as imagens e a lista própria do Threema) ou não sai — um commit por
    regra. Até 1.000 de uma vez. O Histórico registra cada uma pelo gatilho da tabela, como a
    remoção de uma hoje (nada a mais). Sem detalhe por regra: a remoção de hoje não confere uso,
    então o "só conferir" (a mesma URL) é recusado sem ler nem gravar nada."""

    async def fazer_um(id_: str) -> None:
        await _remover_regra_status(session, _id_da_regra(id_))

    return await responder_lote(
        body,
        fazer_um=fazer_um,
        sessao=session,
        nomes=lambda ids: _nomes_das_regras(session, ids),
    )


# ---- Anexos (imagens) da aba Status ----

_ANEXO_TIPOS = {"image/png", "image/jpeg", "image/webp", "image/gif"}
_ANEXO_MAX_BYTES = 8 * 1024 * 1024  # 8 MB


@router.post(
    "/status/{status_id}/anexos",
    response_model=AnexoEnviadoOut,
    status_code=status.HTTP_201_CREATED,
)
async def upload_status_anexo(
    status_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("logistica", "edit"))],
    file: Annotated[UploadFile, File(...)],
) -> AnexoEnviadoOut:
    s = (
        await session.execute(select(LogisticaStatus).where(LogisticaStatus.id == status_id))
    ).scalar_one_or_none()
    if s is None:
        raise HTTPException(404, detail={"code": "logistica_status_not_found"})

    ctype = (file.content_type or "").lower()
    if ctype not in _ANEXO_TIPOS:
        raise HTTPException(400, detail={"code": "logistica_anexo_tipo_invalido"})
    raw = await file.read()
    if not raw:
        raise HTTPException(400, detail={"code": "logistica_anexo_vazio"})
    if len(raw) > _ANEXO_MAX_BYTES:
        raise HTTPException(413, detail={"code": "logistica_anexo_muito_grande"})

    a = LogisticaStatusAnexo(
        status_id=status_id,
        filename=(file.filename or "imagem").strip() or "imagem",
        content_type=ctype,
        size_bytes=len(raw),
        blob=raw,
        created_by=user.id,
    )
    session.add(a)
    await session.flush()
    # M-793: a imagem conta nas ações — se a regra ficou igual a outra, junta.
    juntada = await logistica_status_juntar.juntar_iguais(
        session, status_id, usuario=str(user.id), origem="imagem"
    )
    await session.commit()
    if juntada is not None and status_id in juntada.removidas:
        # A regra que recebeu a imagem saiu (a mais antiga, igual a ela e com a
        # mesma imagem, ficou): devolve a imagem igual da que ficou.
        # Procurada pelo hash no banco (o arquivo não vem para a memória).
        a = (
            await session.execute(
                select(LogisticaStatusAnexo)
                .where(
                    LogisticaStatusAnexo.status_id == juntada.manter.id,
                    func.sha256(LogisticaStatusAnexo.blob) == hashlib.sha256(raw).digest(),
                )
                .order_by(LogisticaStatusAnexo.created_at)
                .limit(1)
            )
        ).scalar_one()
    else:
        await session.refresh(a)
    return AnexoEnviadoOut(
        id=a.id,
        filename=a.filename,
        content_type=a.content_type,
        size_bytes=a.size_bytes,
        created_at=a.created_at,
        status_id=juntada.manter.id if juntada is not None else status_id,
        removidas=list(juntada.removidas) if juntada is not None else [],
        avisos=list(juntada.avisos) if juntada is not None else [],
    )


@router.get("/anexos/{anexo_id}")
async def get_status_anexo(
    anexo_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("logistica", "view"))],
) -> Response:
    a = (
        await session.execute(
            select(LogisticaStatusAnexo).where(LogisticaStatusAnexo.id == anexo_id)
        )
    ).scalar_one_or_none()
    if a is None:
        raise HTTPException(404, detail={"code": "logistica_anexo_not_found"})
    return Response(
        content=a.blob,
        media_type=a.content_type,
        headers={"Cache-Control": "private, max-age=86400"},
    )


@router.delete("/anexos/{anexo_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_status_anexo(
    anexo_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("logistica", "edit"))],
) -> None:
    a = (
        await session.execute(
            select(LogisticaStatusAnexo).where(LogisticaStatusAnexo.id == anexo_id)
        )
    ).scalar_one_or_none()
    if a is None:
        raise HTTPException(404, detail={"code": "logistica_anexo_not_found"})
    status_id = a.status_id
    await session.delete(a)
    await session.flush()
    # M-793: sem a imagem, a regra pode ter ficado igual a outra — junta.
    await logistica_status_juntar.juntar_iguais(
        session, status_id, usuario=str(user.id), origem="imagem"
    )
    await session.commit()
    return None


# ---- Aba Logística (casos) ----


def _team_scope_clause(scope: TeamScope):
    """Restringe a Logística à equipe do usuário (não-admin com equipe). Casa
    pela loja da linha — `plataforma` + `conta` — OU por `pedido_bling` de um
    pedido das lojas da equipe (bling_orders.loja == bling_store_id). Retorna
    None quando irrestrito (admin / sem equipe). Sem chaves = clause que zera.

    A conta sozinha vazava (30/10/2026): "inova", "barbosa", "mega" e "eron"
    são lojas de equipes diferentes em plataformas diferentes, e a Shopee
    inova aparecia para a equipe do ML inova (`team_scope.clausula_conta`)."""
    if scope.unrestricted:
        return None
    ors = []
    pela_conta = clausula_conta(scope, Logistica.plataforma, Logistica.conta)
    if pela_conta is not None:
        ors.append(pela_conta)
    if scope.bling_store_ids:
        ors.append(
            Logistica.pedido_bling.in_(
                select(BlingOrder.numero).where(
                    BlingOrder.loja.in_(scope.bling_store_ids)
                )
            )
        )
    if not ors:
        return text("1=0")
    return or_(*ors)


async def _exigir_linha_da_equipe(
    logistica_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(get_current_user)],
) -> None:
    """Os botões de uma linha (atualizar, mensagem e situação no Bling,
    chamado, editar, excluir) só valem na linha que a pessoa enxerga na lista:
    a de outra equipe é 404, como no Reembolso (30/10/2026)."""
    clausula = _team_scope_clause(await resolve_team_scope(session, user))
    if clausula is None:
        return
    linha = await session.execute(
        select(Logistica.id).where(Logistica.id == logistica_id, clausula)
    )
    if linha.first() is None:
        raise HTTPException(404, detail="Not Found")


_DA_EQUIPE = [Depends(_exigir_linha_da_equipe)]


# Aba Flex (02/10/2026): rótulos de `logistica.plataforma` que têm Flex — o
# Flex existe no Mercado Livre (Envios Flex) e na Shopee (Entrega Direta).
_PLATAFORMAS_FLEX = tuple(
    sorted(logistica_rules._ML_PLATAFORMAS | logistica_rules._SHOPEE_PLATAFORMAS)
)
_CODIGOS_FLEX = ("ml", "shopee")


def _filtro_plataforma(plataforma: str, cadastro: list[tuple[str, str]]):
    """O filtro da aba (`?plataforma=`). Código do cadastro (ou uma das 5 da
    Logística): as linhas em que lower(trim(plataforma)) é o código, um apelido
    dele ("mercado livre", "mercadolivre"...) ou o Nome do cadastro em minúsculas
    — o caso gravado "ML" ou "mercado livre" entra na aba ML. Valor que não é
    código: o texto exato, como antes."""
    codigo = plataforma.strip().lower()
    codigos = {c.strip().lower() for c, _ in cadastro} | set(logistica_rules.APELIDOS_POR_CODIGO)
    if codigo in codigos:
        textos = logistica_rules.textos_da_plataforma(codigo, cadastro)
        return func.lower(func.trim(Logistica.plataforma)).in_(sorted(textos))
    return Logistica.plataforma == plataforma


@router.get("", response_model=list[LogisticaOut])
async def list_logistica(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("logistica", "view"))],
    plataforma: Annotated[str | None, Query()] = None,
    # `envio=flex`: a aba Flex — junta ML e Shopee. Desde 13/11/2026 o pedido
    # Flex sai das abas ML/Shopee para quem vê o Flex (ver acima). Valor
    # desconhecido é 422, não "sem filtro" (a tela nunca pode achar que está
    # vendo só Flex quando está vendo tudo).
    envio: Annotated[Literal["flex"] | None, Query()] = None,
) -> list[LogisticaOut]:
    # Mais recentes primeiro (data desc, depois criação desc).
    stmt = select(Logistica).order_by(
        desc(Logistica.data.is_(None)), desc(Logistica.data), desc(Logistica.created_at)
    )
    if plataforma:
        cadastro = await _plataformas_cadastro(session)
        stmt = stmt.where(_filtro_plataforma(plataforma, cadastro))
        # 13/11/2026 (Vinicius: "o flex está aparecendo na sub aba shopee e também
        # na flex — deixa apenas na flex"): quem vê a aba Flex não vê o pedido
        # Flex nas abas ML/Shopee. Quem NÃO vê o Flex continua vendo ali — não
        # tem a aba Flex e o pedido sumiria para ele. M-766: vale pelo código
        # (ml ou shopee), não pelo rótulo — mesmo resultado.
        if (
            envio != "flex"
            and flex_config.pode_ver(user)
            and logistica_rules.codigo_da_plataforma(plataforma, cadastro) in _CODIGOS_FLEX
        ):
            stmt = stmt.where(Logistica.envio_flex.is_not(True))
    if envio == "flex":
        if not flex_config.pode_ver(user):
            raise HTTPException(404, detail="Not Found")
        stmt = stmt.where(
            Logistica.envio_flex.is_(True),
            func.lower(func.trim(Logistica.plataforma)).in_(_PLATAFORMAS_FLEX),
        )
    # Escopo por equipe: não-admin com equipe(s) só vê as linhas das lojas da
    # sua equipe (admin / sem-equipe = irrestrito).
    team_clause = _team_scope_clause(await resolve_team_scope(session, user))
    if team_clause is not None:
        stmt = stmt.where(team_clause)
    rows = (await session.execute(stmt)).scalars().all()
    # Casa cada pedido com a regra da aba Status (carrega o índice uma vez).
    status_rows = list((await session.execute(select(LogisticaStatus))).scalars().all())
    # Nome + SKU dos itens de todos os pedidos da página, numa query só.
    produtos_map = await _produtos_map(session, {c.pedido_bling for c in rows})
    # Histórico de mensagens ao cliente (só existe em linha Amazon).
    mensagens_map = await _mensagens_map(
        session,
        {
            c.id
            for c in rows
            if (c.plataforma or "").strip().lower() in logistica_rules._AMAZON_PLATAFORMAS
        },
    )
    # Ticket da aba Chamados de cada pedido (coluna Chamado sem protocolo).
    chamados_map = await _chamados_aba_map(session, {c.pedido_bling or "" for c in rows})
    # Pacote de volta (devolução) de cada pedido — colunas Rastreio/Localização.
    voltas_map = await _voltas_map(session, {c.pedido_bling or "" for c in rows})
    # Coluna "Tracken" (aba Flex): a transportadora do Flex.
    trackens_map = await _trackens_map(session, rows)
    # Coluna "Cliente" da aba Flex: o destinatário do pedido no Bling.
    nomes_bling = await _nomes_bling_map(session, rows)
    # Aba Flex: CEP do Bling × CEP da entrega que a loja diz.
    ceps_flex = await _ceps_flex_map(session, rows)
    # M-373: de onde sai cada pedido Flex, com a tag por conta valendo.
    saidas = await flex_pedido_tag.saidas(
        session, {c.pedido_bling for c in rows if c.envio_flex and _ver_flex.get()}
    )
    out: list[LogisticaOut] = []
    for c in rows:
        assinatura = logistica_rules.assinatura_para(c.plataforma, c.meli_status or {})
        cands = logistica_match.find_matching_rules(
            status_rows,
            assinatura=assinatura,
            plataforma=logistica_match.plataforma_regra_da_linha(c),
            localizacao=logistica_match.localizacao_da_linha(c),
        )
        out.append(
            _to_out(
                c,
                cands,
                produtos=produtos_map.get(c.pedido_bling or ""),
                mensagens=mensagens_map.get(c.id),
                chamado_aba=chamados_map.get(c.pedido_bling or ""),
                volta=voltas_map.get(c.pedido_bling or ""),
                tracken_linha=trackens_map.get(c.id),
                cliente_bling=nomes_bling.get((c.pedido_bling or "").strip()),
                ceps=ceps_flex.get((c.pedido_bling or "").strip()),
                flex_saida=saidas.get(c.pedido_bling),
            )
        )
    return out


def _so_quem_ve_flex(user: User) -> None:
    if not flex_config.pode_ver(user):
        raise HTTPException(404, detail="Not Found")


@router.get("/tracken/alvos", response_model=list[TrackenAlvoOut])
async def tracken_alvos(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("logistica", "view"))],
    ids: Annotated[str | None, Query(max_length=4000)] = None,
    tudo: bool = False,
    leitura: Annotated[str | None, Query(max_length=64)] = None,
) -> list[TrackenAlvoOut]:
    """Coluna "Tracken" (aba Flex): os pedidos Flex que a TELA consulta no
    rastreio da transportadora — o Tracken responde 403 ao servidor (fora do
    Brasil), ao navegador não. `ids` (separados por vírgula): só esses (botão
    do Raio-X); sem `ids`, os dos últimos dias ainda não entregues e não lidos
    há pouco; `tudo` (botão "Atualizar Tracken"): também os lidos há pouco.
    `leitura`: o código da leitura da tela — uma por vez no sistema todo; com
    outra tela lendo, 409 `tracken_outra_tela`."""
    _so_quem_ve_flex(user)
    somente: set[UUID] | None = None
    if ids:
        try:
            somente = {UUID(i.strip()) for i in ids.split(",") if i.strip()}
        except ValueError as e:
            raise HTTPException(422, detail={"code": "ids_invalidos"}) from e
    elif leitura and not await tracken.pegar_vez(leitura):
        raise HTTPException(409, detail={"code": "tracken_outra_tela"})
    lista = await tracken.alvos(session, datetime.now(UTC), somente, tudo=tudo)
    return [
        TrackenAlvoOut(
            logistica_id=a.logistica_id,
            pedido=a.pedido,
            rastreio=a.rastreio,
            cep=a.cep,
            cep_entrega=a.cep_entrega,
        )
        for a in lista
    ]


@router.post("/tracken/resultado")
async def tracken_resultado(
    body: TrackenResultadoIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("logistica", "view"))],
) -> dict[str, int]:
    """A tela devolve a resposta crua do Tracken; aqui ela é interpretada e
    gravada. Só vale para pedido Flex (o resto é ignorado). Depois, o
    "Não conseguiu entregar" automático (16/11/2026): pedido com tentativa sem
    entrega nova → chamado aberto e cliente avisado (services/flex_nao_entregue)."""
    _so_quem_ve_flex(user)
    pedidos = {i.logistica_id for i in body.itens}
    flex = set(
        (
            await session.execute(
                select(Logistica.id).where(
                    Logistica.id.in_(list(pedidos)), Logistica.envio_flex.is_(True)
                )
            )
        ).scalars()
    ) if pedidos else set()
    agora = datetime.now(UTC)
    gravados = achados = 0
    com_tentativa: list[UUID] = []
    for item in body.itens:
        if item.logistica_id not in flex:
            continue
        if item.lista is not None:
            achado = tracken.mais_novo(item.lista)
            dados = tracken.interpretar(achado) if achado is not None else None
            erro = None
            achados += dados is not None
        else:
            dados = None
            erro = f"Tracken: {(item.erro or 'não deu para consultar').strip()[:250]}"
        await tracken.gravar(session, item.logistica_id, agora, dados, erro)
        gravados += 1
        if dados is not None and dados.get("tentativas"):
            com_tentativa.append(item.logistica_id)
    await session.commit()
    if body.leitura:
        await tracken.renovar_vez(body.leitura)
    avisados = await flex_nao_entregue.automatico(session, com_tentativa, agora)
    return {"gravados": gravados, "achados": achados, "avisados": avisados}


@router.post("/tracken/fim")
async def tracken_fim(
    body: TrackenFimIn,
    user: Annotated[User, Depends(require_permission("logistica", "view"))],
) -> dict[str, bool]:
    """A leitura da tela terminou (ou parou): solta a vez para outra tela."""
    _so_quem_ve_flex(user)
    await tracken.soltar_vez(body.leitura)
    return {"ok": True}


@router.post("/export.xlsx")
async def export_logistica(
    body: LogisticaExportIn,
    _user: Annotated[User, Depends(require_permission("logistica", "view"))],
) -> Response:
    """Botão "Excel" do painel: devolve o .xlsx das linhas que a tela está
    mostrando. A tela manda as linhas já filtradas e formatadas (ver
    services/logistica_export_xlsx) — nada é lido do banco aqui, então o
    arquivo nunca traz pedido que a pessoa não via (escopo por equipe incluso)."""
    conteudo = logistica_export_xlsx.montar_xlsx(
        body.aba,
        [(c.titulo, c.tipo) for c in body.colunas],
        body.linhas,
    )
    logger.info("logistica_export_xlsx", aba=body.aba, linhas=len(body.linhas))
    return Response(
        content=conteudo,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="logistica.xlsx"'},
    )


@router.post("/mensagens-cliente/{evento}/enviar-agora", response_model=MensagemAgoraOut)
async def enviar_mensagem_cliente_agora(
    evento: str,
    body: MensagemAgoraIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("logistica", "edit"))],
) -> MensagemAgoraOut:
    """Manda AGORA a mensagem de um evento pro COMPRADOR do pedido escolhido —
    com o cartão de rastreio anexado. Chega no cliente de verdade: é o disparo
    controlado pra conferir no Seller Central se a Amazon repassou o anexo,
    antes de deixar o robô mandar pra todo mundo."""
    if not _pode_editar_mensagens(user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail={"code": "admin_only"})
    try:
        res = await logistica_cliente_mensagens.enviar_agora(
            session, pedido_bling=body.pedido_bling, evento=evento
        )
    except logistica_cliente_mensagens.TemplateInvalidoError as e:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, detail={"code": e.code}
        ) from e
    except Exception as e:  # noqa: BLE001 — Mailjet fora do ar
        logger.warning("logistica_cliente_mensagem_agora_erro", err=str(e)[:200])
        raise HTTPException(502, detail={"code": "email_falhou"}) from e
    return MensagemAgoraOut(**res)


@router.post("/mensagens-cliente/{evento}/teste", response_model=MensagemTesteOut)
async def testar_mensagem_cliente(
    evento: str,
    body: MensagemTesteIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("logistica", "edit"))],
) -> MensagemTesteOut:
    """Manda o texto do evento pra um e-mail seu, montado com um pedido real
    (ou exemplo) — pra ver o que o cliente receberia. Nunca vai pro cliente."""
    if not _pode_editar_mensagens(user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail={"code": "admin_only"})
    try:
        res = await logistica_cliente_mensagens.enviar_teste(
            session, evento, email=body.email, pedido_bling=body.pedido_bling
        )
    except logistica_cliente_mensagens.TemplateInvalidoError as e:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, detail={"code": e.code}
        ) from e
    except Exception as e:  # noqa: BLE001 — Mailjet fora do ar
        logger.warning("logistica_cliente_mensagem_teste_falhou", err=str(e)[:200])
        raise HTTPException(502, detail={"code": "email_falhou"}) from e
    return MensagemTesteOut(**res)


# ---- Robô da Logística (executor local): suspender entrega no Melhor Envio ----
#
# /agent/* são M2M: o executor se identifica pelo mesmo X-Agent-Token da
# Marketing (settings.marketing_agent_token) — é o mesmo processo no Mac.
# Declarados ANTES das rotas /{logistica_id}/… por clareza.


def _require_agent_token_logistica():
    from app.routers.marketing import _require_agent_token

    return _require_agent_token


@router.post("/agent/lease", response_model=RoboLeaseOut)
async def robo_lease(
    body: RoboLeaseIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    _tok: Annotated[None, Depends(_require_agent_token_logistica())],
) -> RoboLeaseOut:
    """Executor puxa os comandos pendentes do robô da Logística (hoje:
    `melhorenvio_suspender` e a leitura do Tuta) e eles viram `claimed`. Cada
    máquina recebe só as `acoes` que declarou."""
    return RoboLeaseOut(
        comandos=await logistica_robo.lease(session, limit=body.limit, acoes=body.acoes)
    )


@router.post("/agent/heartbeat")
async def robo_heartbeat(
    body: RoboHeartbeatIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    _tok: Annotated[None, Depends(_require_agent_token_logistica())],
) -> dict:
    """Sinal de vida do executor do Melhor Envio — a Ouvidoria avisa quando
    ele some (vigia_robo_melhorenvio)."""
    await logistica_robo.registrar_heartbeat(
        session,
        agent_name=body.agent_name,
        version=body.version,
        adspower_ok=body.adspower_ok,
        info=body.info,
    )
    return {"ok": True}


@router.post("/agent/comandos/{comando_id}/resultado")
async def robo_resultado(
    comando_id: UUID,
    body: RoboResultadoIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    _tok: Annotated[None, Depends(_require_agent_token_logistica())],
) -> dict:
    """Executor devolve o desfecho; a linha da Logística reflete
    (solicitada | falhou + detalhe)."""
    try:
        cmd = await logistica_robo.registrar_resultado(
            session, comando_id, status=body.status, result=body.result
        )
    except logistica_robo.RoboError as e:
        raise HTTPException(404, detail={"code": e.code}) from e
    return {"ok": True, "status": cmd.status}


@router.get("/agent/comandos/{comando_id}/foto")
async def robo_foto(
    comando_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _tok: Annotated[None, Depends(_require_agent_token_logistica())],
) -> Response:
    """Foto do produto que o robô anexa no chat da TikTok (tarefa
    `tiktok_senha` em andamento). 404 = sem foto: o robô manda só o texto."""
    from app.services import devolucao_mensagem_comprador

    try:
        foto = await devolucao_mensagem_comprador.foto_para_robo(session, comando_id)
    except RuntimeError as e:  # tipo não aceito / não deu pra reduzir
        raise HTTPException(404, detail={"code": "foto_invalida", "erro": str(e)[:200]}) from e
    if foto is None:
        raise HTTPException(404, detail={"code": "sem_foto"})
    nome, dados, ctype = foto
    return Response(
        content=dados,
        media_type=ctype,
        headers={"Content-Disposition": f'attachment; filename="{nome}"'},
    )


@router.post(
    "/{logistica_id}/suspender-entrega",
    response_model=LogisticaOut,
    dependencies=_DA_EQUIPE,
)
async def suspender_entrega(
    logistica_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("logistica", "edit"))],
) -> LogisticaOut:
    """Botão "Suspender entrega" (Amazon Envio próprio com rastreio dos
    Correios, ainda não entregue). Desde 18/11/2026 pede direto na API do Melhor
    Envio e a linha volta com o resultado (`logistica_suspensao_me`); sem o token
    do ME, enfileira pro robô como antes. Irreversível lá; o frete não volta."""
    c = (
        await session.execute(select(Logistica).where(Logistica.id == logistica_id))
    ).scalar_one_or_none()
    if c is None:
        raise HTTPException(404, detail={"code": "logistica_not_found"})
    try:
        await logistica_suspensao_me.suspender(session, c, user_id=user.id)
    except logistica_robo.RoboError as e:
        raise HTTPException(422, detail={"code": e.code}) from e
    await session.refresh(c)
    return _to_out(
        c,
        await _match_rules(session, c),
        produtos=await _produtos_for(session, c),
        mensagens=await _mensagens_for(session, c),
        chamado_aba=await _chamado_aba_for(session, c),
        volta=await _volta_for(session, c),
    )


# ---- Abrir atendimento no Melhor Envio (Amazon Envio próprio, 18/11/2026) ----
# Vinicius: "nos Amazon envio próprio … a gente clica, Abrir chamado, vem os
# motivos do Melhor Envio e a gente abre o chamado". A regra mora em
# services/chamados_melhor_envio_abrir; aqui só a porta (mesma permissão e cerca
# de equipe do "Suspender entrega").


def _recusa_me(e: chamados_melhor_envio_abrir.AberturaRecusadaError) -> HTTPException:
    return HTTPException(e.http, detail={"code": e.code, "mensagem": e.mensagem})


async def _linha_ou_404(session: AsyncSession, logistica_id: UUID) -> Logistica:
    c = (
        await session.execute(select(Logistica).where(Logistica.id == logistica_id))
    ).scalar_one_or_none()
    if c is None:
        raise HTTPException(404, detail={"code": "logistica_not_found"})
    return c


@router.get("/{logistica_id}/melhor-envio/abrir", dependencies=_DA_EQUIPE)
async def melhor_envio_abrir_preparar(
    logistica_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("logistica", "edit"))],
) -> dict:
    """Janela "Abrir chamado no Melhor Envio": o envio no ME e os motivos do site."""
    c = await _linha_ou_404(session, logistica_id)
    try:
        return await chamados_melhor_envio_abrir.preparar(session, c)
    except chamados_melhor_envio_abrir.AberturaRecusadaError as e:
        raise _recusa_me(e) from e


@router.get("/{logistica_id}/melhor-envio/abrir/consulta", dependencies=_DA_EQUIPE)
async def melhor_envio_abrir_consulta(
    logistica_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("logistica", "edit"))],
    tipo: Annotated[str, Query(pattern=r"^[a-z_]{1,48}$")],
) -> dict:
    """O que o ME diz do envio nesse motivo (prazo, 48 h, se libera) — só leitura."""
    c = await _linha_ou_404(session, logistica_id)
    try:
        return await chamados_melhor_envio_abrir.consultar(session, c, tipo)
    except chamados_melhor_envio_abrir.AberturaRecusadaError as e:
        raise _recusa_me(e) from e


@router.post(
    "/{logistica_id}/melhor-envio/abrir",
    response_model=LogisticaOut,
    dependencies=_DA_EQUIPE,
)
async def melhor_envio_abrir(
    logistica_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("logistica", "edit"))],
    tipo: Annotated[str, Form(pattern=r"^[a-z_]{1,48}$")],
    descricao: Annotated[str, Form()] = "",
    recebedor: Annotated[str, Form()] = "",
    files: Annotated[list[UploadFile], File()] = [],  # noqa: B006 — FastAPI lê o default por request
) -> LogisticaOut:
    """Abre o atendimento no Melhor Envio e já cria o chamado da aba Chamados — a
    linha volta com a coluna Chamado em "Aberto"."""
    c = await _linha_ou_404(session, logistica_id)
    anexos: list[tuple[str, bytes, str]] = []
    for f in files or []:
        raw = await f.read()
        nome = (f.filename or "").strip() or "arquivo"
        anexos.append((nome, raw, (f.content_type or "").lower()))
    try:
        await chamados_melhor_envio_abrir.abrir(
            session,
            c,
            slug=tipo,
            descricao=descricao,
            recebedor=recebedor,
            anexos=anexos,
            por=nome_do_usuario(user),
        )
    except chamados_melhor_envio_abrir.AberturaRecusadaError as e:
        await session.rollback()
        raise _recusa_me(e) from e
    await session.commit()
    await session.refresh(c)
    return _to_out(
        c,
        await _match_rules(session, c),
        produtos=await _produtos_for(session, c),
        mensagens=await _mensagens_for(session, c),
        chamado_aba=await _chamado_aba_for(session, c),
        volta=await _volta_for(session, c),
    )


# ---- Mensagens ao comprador da Amazon (textos + estado do envio) ----


def _pode_editar_mensagens(user: User) -> bool:
    """Admin, ou o gerente liberado no Informar da Amazon/Margem (Vinicius
    15/09: o login do dia a dia é o do gerente, sa.geral). Espelho no front:
    canInformarAmazon em pages/logistica.vue."""
    if user.role == UserRole.ADMIN:
        return True
    from app.routers.informar import _EMAILS_MARGEM

    return (user.email or "").strip().lower() in _EMAILS_MARGEM


def _mensagens_config_out(
    templates: dict[str, logistica_cliente_mensagens.Template],
) -> MensagensClienteConfigOut:
    settings = get_settings()
    return MensagensClienteConfigOut(
        envio_ligado=bool(settings.amazon_mensagens_cliente),
        remetente=settings.email_from,
        placeholders=dict(logistica_cliente_mensagens.PLACEHOLDERS),
        templates=[
            MensagemTemplateOut(
                evento=t.evento,
                label=logistica_cliente_mensagens.EVENTO_LABELS_PT.get(t.evento, t.evento),
                assunto=t.assunto,
                corpo=t.corpo,
                ativo=t.ativo,
                padrao=t.padrao,
            )
            for t in (templates[e] for e in logistica_cliente_mensagens.EVENTOS)
        ],
    )


@router.get("/mensagens-cliente", response_model=MensagensClienteConfigOut)
async def mensagens_cliente_config(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("logistica", "view"))],
) -> MensagensClienteConfigOut:
    """Textos das mensagens ao comprador da Amazon (problema, previsão vencida,
    entrega) + se o envio está ligado no servidor."""
    return _mensagens_config_out(await logistica_cliente_mensagens.carregar_templates(session))


@router.put("/mensagens-cliente/{evento}", response_model=MensagensClienteConfigOut)
async def salvar_mensagem_cliente(
    evento: str,
    body: MensagemTemplateIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("logistica", "edit"))],
) -> MensagensClienteConfigOut:
    """Edita o texto de um evento (admin ou gerente). Recusa link, e-mail e
    HTML — a Amazon bloquearia — e exige o `{pedido_amazon}` no corpo."""
    if not _pode_editar_mensagens(user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail={"code": "admin_only"})
    try:
        await logistica_cliente_mensagens.salvar_template(
            session, evento, assunto=body.assunto, corpo=body.corpo, ativo=body.ativo
        )
    except logistica_cliente_mensagens.TemplateInvalidoError as e:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, detail={"code": e.code}
        ) from e
    return _mensagens_config_out(await logistica_cliente_mensagens.carregar_templates(session))


@router.post("/recarregar", response_model=RecarregarOut)
async def recarregar(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("logistica", "edit"))],
) -> RecarregarOut:
    """Enfileira a recarga em massa (re-enriquece o status do Meli de TODAS as
    linhas ML e aplica no Bling a mudança de situação das que casam uma regra da
    aba Status). Roda em background porque pode passar do timeout do Cloudflare.
    O front acompanha pelo `job_id` (GET /recarregar/{job_id}) e repuxa a lista
    enquanto isso."""
    # O motor roda no worker de marketplace (fila própria, sem disputar com os
    # syncs financeiros do default — 15/09); o job_id precisa ser lido na
    # mesma fila.
    pool = await get_arq_marketplace_pool()
    job = await pool.enqueue_job("logistica_recarregar")
    job_id = job.job_id if job else None
    logger.info("logistica_recarregar_enqueued", job_id=job_id)
    return RecarregarOut(enqueued=True, job_id=job_id)


@router.get("/recarregar/{job_id}", response_model=RecarregarStatusOut)
async def recarregar_status(
    job_id: str,
    _user: Annotated[User, Depends(require_permission("logistica", "edit"))],
) -> RecarregarStatusOut:
    """Andamento da recarga em massa do botão. O front consulta a cada poll pra
    manter o spinner até o job REALMENTE acabar (antes eram 4 min fixos: recarga
    mais longa parecia quebrada e a lista parava de atualizar antes do fim) e
    pra mostrar o resumo no toast. `failed` = o job rodou e estourou; que não
    aconteça — mas se acontecer o operador fica sabendo em vez de olhar um
    spinner mudo."""
    pool = await get_arq_marketplace_pool()
    job = Job(job_id, pool)
    st = await job.status()
    if st == JobStatus.complete:
        info = await job.result_info()
        if info is None:
            return RecarregarStatusOut(status="not_found")
        if not info.success:
            return RecarregarStatusOut(status="failed")
        resumo = (
            {k: v for k, v in info.result.items() if isinstance(v, int)}
            if isinstance(info.result, dict)
            else None
        )
        return RecarregarStatusOut(status="complete", resumo=resumo)
    return RecarregarStatusOut(status=st.value)


@router.post("", response_model=LogisticaOut, status_code=status.HTTP_201_CREATED)
async def create_logistica(
    body: LogisticaCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("logistica", "edit"))],
) -> LogisticaOut:
    pedido_bling = _clean(body.pedido_bling)
    pedido_marketplace = _clean(body.pedido_marketplace)
    # M-1074 (Prévia 185): a janela "Novo caso" manda só o nº da plataforma. O nº antigo fica fora
    # da TELA, não do funcionamento: acha sozinho, para os botões do Raio-X, o cartão "Problemas"
    # e a cerca da equipe continuarem como num caso do robô.
    achou_antigo = False
    if not pedido_bling and pedido_marketplace:
        pedido_bling = await _pedido_antigo_pela_plataforma(
            session, pedido_marketplace, _clean(body.plataforma), _clean(body.conta)
        )
        achou_antigo = pedido_bling is not None
    c = Logistica(
        data=body.data,
        pedido_bling=pedido_bling,
        pedido_marketplace=pedido_marketplace,
        plataforma=_clean(body.plataforma),
        conta=_clean(body.conta),
        meli_status=_clean_meli(body.meli_status),
        # Linha nascendo com status preenchido na mão: carimba agora.
        status_datas=logistica_datas.merge_datas(
            anterior_status={}, novo_status=_clean_meli(body.meli_status)
        ),
        rastreio=_clean(body.rastreio),
        localizacao=_clean(body.localizacao),
        status_bling=_clean(body.status_bling),
        chamado=_clean(body.chamado),
        observacao=_clean(body.observacao),
        created_by=user.id,
    )
    session.add(c)
    await session.commit()
    await session.refresh(c)
    if achou_antigo and not c.status_bling:
        # a situação do pedido, como o "Atualizar" faz (M-1074); falhar só fica no log
        try:
            await logistica_bling.sync_status_bling_row(session, c)
        except Exception as e:  # noqa: BLE001
            logger.warning("logistica_sync_status_bling_falhou", id=str(c.id), err=str(e)[:200])
            await session.rollback()  # o caso já está gravado: só a situação fica para depois
        await session.commit()
        await session.refresh(c)
    logger.info("logistica_created", id=str(c.id), pedido_bling=c.pedido_bling)
    return _to_out(
        c,
        await _match_rules(session, c),
        produtos=await _produtos_for(session, c),
        mensagens=await _mensagens_for(session, c),
        chamado_aba=await _chamado_aba_for(session, c),
        volta=await _volta_for(session, c),
    )


async def _pedido_antigo_pela_plataforma(
    session: AsyncSession, numeroloja: str, plataforma: str | None, conta: str | None
) -> str | None:
    """M-1074: o nº antigo do pedido (bling_orders.numero) pelo nº da plataforma (numeroloja).

    Só quando é UM número (bling_orders tem uma linha por item: distinct). Dois ou mais (pack do
    ML, ou o mesmo nº em lojas diferentes) não chuta: com plataforma e conta no corpo, tenta
    restringir às lojas do cadastro dessa conta; se ainda não for um só, fica vazio como antes."""
    rows = (
        await session.execute(
            select(BlingOrder.numero, BlingOrder.loja)
            .where(BlingOrder.numeroloja == numeroloja, BlingOrder.numero.is_not(None))
            .distinct()
        )
    ).all()
    numeros = {str(n).strip() for n, _ in rows if str(n or "").strip()}
    if len(numeros) == 1:
        return numeros.pop()
    if len(numeros) < 2 or not plataforma or not conta:
        return None
    lojas = (
        await session.execute(
            select(StoreInfo.platform, StoreInfo.account_name, StoreInfo.bling_store_id).where(
                StoreInfo.archived_at.is_(None), StoreInfo.bling_store_id.is_not(None)
            )
        )
    ).all()
    ids: set[str] = set()
    for plat, nome, bling_store_id in lojas:
        chave = _chave_da_conta(plat, nome)
        if chave and conta_no_escopo(
            TeamScope(unrestricted=False, platform_accounts={chave}), plataforma, conta
        ):
            ids.add(str(bling_store_id).strip())
    if not ids:
        return None
    da_loja = {
        str(n).strip()
        for n, loja in rows
        if str(n or "").strip() and str(loja or "").strip() in ids
    }
    return da_loja.pop() if len(da_loja) == 1 else None


@router.post("/{logistica_id}/atualizar-meli", response_model=LogisticaOut, dependencies=_DA_EQUIPE)
async def atualizar_meli(
    logistica_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("logistica", "edit"))],
) -> LogisticaOut:
    """Puxa a assinatura de status do Meli (8 campos) da API do ML e grava em
    `meli_status`. Só vale pra pedidos de Mercado Livre com pedido de
    marketplace e conta com integração ML."""
    c = (
        await session.execute(select(Logistica).where(Logistica.id == logistica_id))
    ).scalar_one_or_none()
    if c is None:
        raise HTTPException(404, detail={"code": "logistica_not_found"})
    try:
        await logistica_meli.enrich_row(session, c)
    except logistica_meli.MeliEnrichError as e:
        raise HTTPException(422, detail={"code": e.code}) from e
    except Exception as e:  # noqa: BLE001
        logger.warning("logistica_meli_atualizar_falhou", id=str(logistica_id), err=str(e)[:200])
        raise HTTPException(502, detail={"code": "logistica_meli_erro"}) from e
    try:
        await logistica_bling.sync_status_bling_row(session, c)
    except Exception as e:  # noqa: BLE001
        logger.warning("logistica_sync_status_bling_falhou", id=str(logistica_id), err=str(e)[:200])
    await session.commit()
    await session.refresh(c)
    return _to_out(
        c,
        await _match_rules(session, c),
        produtos=await _produtos_for(session, c),
        mensagens=await _mensagens_for(session, c),
        chamado_aba=await _chamado_aba_for(session, c),
        volta=await _volta_for(session, c),
    )


@router.post(
    "/{logistica_id}/atualizar-shopee",
    response_model=LogisticaOut,
    dependencies=_DA_EQUIPE,
)
async def atualizar_shopee(
    logistica_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("logistica", "edit"))],
) -> LogisticaOut:
    """Puxa o order_status da Shopee (API v2) e grava em `meli_status`. Só vale
    pra pedidos Shopee com pedido de marketplace e conta com integração Shopee."""
    c = (
        await session.execute(select(Logistica).where(Logistica.id == logistica_id))
    ).scalar_one_or_none()
    if c is None:
        raise HTTPException(404, detail={"code": "logistica_not_found"})
    try:
        await logistica_shopee.enrich_row(session, c)
    except logistica_shopee.ShopeeEnrichError as e:
        raise HTTPException(422, detail={"code": e.code}) from e
    except Exception as e:  # noqa: BLE001
        logger.warning("logistica_shopee_atualizar_falhou", id=str(logistica_id), err=str(e)[:200])
        raise HTTPException(502, detail={"code": "logistica_shopee_erro"}) from e
    try:
        await logistica_bling.sync_status_bling_row(session, c)
    except Exception as e:  # noqa: BLE001
        logger.warning("logistica_sync_status_bling_falhou", id=str(logistica_id), err=str(e)[:200])
    await session.commit()
    await session.refresh(c)
    return _to_out(
        c,
        await _match_rules(session, c),
        produtos=await _produtos_for(session, c),
        mensagens=await _mensagens_for(session, c),
        chamado_aba=await _chamado_aba_for(session, c),
        volta=await _volta_for(session, c),
    )


@router.post(
    "/{logistica_id}/atualizar-tiktok",
    response_model=LogisticaOut,
    dependencies=_DA_EQUIPE,
)
async def atualizar_tiktok(
    logistica_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("logistica", "edit"))],
) -> LogisticaOut:
    """Puxa o status do pedido TikTok (Order API 202309) + rastreio + localização
    e grava em `meli_status`. Só vale pra pedidos TikTok com pedido de
    marketplace e conta com integração TikTok."""
    c = (
        await session.execute(select(Logistica).where(Logistica.id == logistica_id))
    ).scalar_one_or_none()
    if c is None:
        raise HTTPException(404, detail={"code": "logistica_not_found"})
    try:
        await logistica_tiktok.enrich_row(session, c, reler_devolucao=True)
    except logistica_tiktok.TikTokEnrichError as e:
        raise HTTPException(422, detail={"code": e.code}) from e
    except Exception as e:  # noqa: BLE001
        logger.warning("logistica_tiktok_atualizar_falhou", id=str(logistica_id), err=str(e)[:200])
        raise HTTPException(502, detail={"code": "logistica_tiktok_erro"}) from e
    try:
        await logistica_bling.sync_status_bling_row(session, c)
    except Exception as e:  # noqa: BLE001
        logger.warning("logistica_sync_status_bling_falhou", id=str(logistica_id), err=str(e)[:200])
    await session.commit()
    await session.refresh(c)
    return _to_out(
        c,
        await _match_rules(session, c),
        produtos=await _produtos_for(session, c),
        mensagens=await _mensagens_for(session, c),
        chamado_aba=await _chamado_aba_for(session, c),
        volta=await _volta_for(session, c),
    )


@router.post(
    "/{logistica_id}/atualizar-amazon",
    response_model=LogisticaOut,
    dependencies=_DA_EQUIPE,
)
async def atualizar_amazon(
    logistica_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("logistica", "edit"))],
) -> LogisticaOut:
    """Puxa o status do pedido Amazon (OrderStatus + EasyShip) e grava em
    `meli_status`. Só vale pra pedidos Amazon com pedido de marketplace e conta
    com integração Amazon."""
    c = (
        await session.execute(select(Logistica).where(Logistica.id == logistica_id))
    ).scalar_one_or_none()
    if c is None:
        raise HTTPException(404, detail={"code": "logistica_not_found"})
    try:
        await logistica_amazon.enrich_row(session, c)
    except logistica_amazon.AmazonEnrichError as e:
        raise HTTPException(422, detail={"code": e.code}) from e
    except Exception as e:  # noqa: BLE001
        logger.warning("logistica_amazon_atualizar_falhou", id=str(logistica_id), err=str(e)[:200])
        raise HTTPException(502, detail={"code": "logistica_amazon_erro"}) from e
    try:
        await logistica_bling.sync_status_bling_row(session, c)
    except Exception as e:  # noqa: BLE001
        logger.warning("logistica_sync_status_bling_falhou", id=str(logistica_id), err=str(e)[:200])
    await session.commit()
    await session.refresh(c)
    return _to_out(
        c,
        await _match_rules(session, c),
        produtos=await _produtos_for(session, c),
        mensagens=await _mensagens_for(session, c),
        chamado_aba=await _chamado_aba_for(session, c),
        volta=await _volta_for(session, c),
    )


@router.post(
    "/{logistica_id}/atualizar-temu",
    response_model=LogisticaOut,
    dependencies=_DA_EQUIPE,
)
async def atualizar_temu(
    logistica_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("logistica", "edit"))],
) -> LogisticaOut:
    """Puxa o pedido Temu (status, prazo de entrega e rastreio) pela Open API e
    grava em `meli_status`. Só vale pra loja Temu com a API ligada (26/11/2026:
    a Barbosa)."""
    c = (
        await session.execute(select(Logistica).where(Logistica.id == logistica_id))
    ).scalar_one_or_none()
    if c is None:
        raise HTTPException(404, detail={"code": "logistica_not_found"})
    try:
        await logistica_temu.enrich_row(session, c)
    except logistica_temu.TemuEnrichError as e:
        raise HTTPException(422, detail={"code": e.code}) from e
    except Exception as e:  # noqa: BLE001
        logger.warning("logistica_temu_atualizar_falhou", id=str(logistica_id), err=str(e)[:200])
        raise HTTPException(502, detail={"code": "logistica_temu_erro"}) from e
    try:
        await logistica_bling.sync_status_bling_row(session, c)
    except Exception as e:  # noqa: BLE001
        logger.warning("logistica_sync_status_bling_falhou", id=str(logistica_id), err=str(e)[:200])
    await session.commit()
    await session.refresh(c)
    return _to_out(
        c,
        await _match_rules(session, c),
        produtos=await _produtos_for(session, c),
        mensagens=await _mensagens_for(session, c),
        chamado_aba=await _chamado_aba_for(session, c),
        volta=await _volta_for(session, c),
    )


@router.post(
    "/{logistica_id}/atualizar-rastreio",
    response_model=AtualizarRastreioOut,
    dependencies=_DA_EQUIPE,
)
async def atualizar_rastreio(
    logistica_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("logistica", "edit"))],
) -> AtualizarRastreioOut:
    """Botão ⟳ da coluna Localização: consulta os Correios AGORA pelo 17track
    (registra o número se preciso, força a releitura e espera até ~40 s). Só
    vale pra rastreio dos Correios (`…BR`); pode gastar 1 crédito do 17track
    quando o "retomar" gratuito daquele número já foi usado.

    Linha Amazon ainda SEM `…BR` (Envio próprio recém-etiquetado): antes lê o
    pedido no Bling na hora — é de lá que vem o código dos Correios, e o motor
    só relê cada linha de hora em hora (Vinicius, 21/09/2026). Se o Bling já
    tem o código, segue pro 17track como se a linha sempre o tivesse; senão
    devolve `sem_rastreio_no_bling` (200) com a linha já com o que o Bling deu
    (serviço, contato). Bling fora do ar → 502 `logistica_bling_erro`. Linha
    de outra plataforma sem `…BR` continua 422."""
    c = (
        await session.execute(select(Logistica).where(Logistica.id == logistica_id))
    ).scalar_one_or_none()
    if c is None:
        raise HTTPException(404, detail={"code": "logistica_not_found"})
    eh_amazon = (c.plataforma or "").strip().lower() in logistica_amazon._AMAZON_PLATAFORMAS
    if eh_amazon and not logistica_track.is_correios(c.rastreio):
        detalhe: str | None = None
        try:
            bid = await logistica_bling._bling_order_id_for_row(session, c)
        except logistica_bling.BlingObsError:
            bid = None
            detalhe = "pedido sem espelho do Bling"
        if bid is not None:
            try:
                bling = await logistica_bling._bling_client(session)
            except logistica_bling.BlingObsError as e:
                raise HTTPException(422, detail={"code": e.code}) from e
            try:
                await logistica_amazon_bling.enrich_row(c, bling, bid)
            except httpx.HTTPStatusError as e:
                if e.response.status_code != 404:
                    logger.warning(
                        "logistica_atualizar_rastreio_bling_falhou",
                        id=str(logistica_id),
                        status=e.response.status_code,
                    )
                    raise HTTPException(502, detail={"code": "logistica_bling_erro"}) from e
                # Pedido apagado no Bling (espelho ainda tem o id): o Bling
                # respondeu — não é "fora do ar", é "não tem".
                await session.rollback()
                detalhe = "pedido não existe mais no Bling"
            except Exception as e:  # noqa: BLE001
                logger.warning(
                    "logistica_atualizar_rastreio_bling_falhou",
                    id=str(logistica_id),
                    err=str(e)[:200],
                )
                raise HTTPException(502, detail={"code": "logistica_bling_erro"}) from e
            else:
                await session.commit()
            await session.refresh(c)
        if not logistica_track.is_correios(c.rastreio):
            return AtualizarRastreioOut(
                resultado="sem_rastreio_no_bling",
                detalhe=detalhe,
                linha=_to_out(
                    c,
                    await _match_rules(session, c),
                    produtos=await _produtos_for(session, c),
                    mensagens=await _mensagens_for(session, c),
                    chamado_aba=await _chamado_aba_for(session, c),
                    volta=await _volta_for(session, c),
                ),
            )
    if not logistica_track.is_correios(c.rastreio):
        raise HTTPException(422, detail={"code": "logistica_sem_rastreio_correios"})
    try:
        res = await logistica_track_sync.atualizar_linha(session, c)
    except Exception as e:  # noqa: BLE001
        logger.warning(
            "logistica_atualizar_rastreio_falhou", id=str(logistica_id), err=str(e)[:200]
        )
        raise HTTPException(502, detail={"code": "logistica_17track_erro"}) from e
    await session.refresh(c)
    return AtualizarRastreioOut(
        resultado=str(res.get("resultado")),
        detalhe=res.get("detalhe"),
        linha=_to_out(
            c,
            await _match_rules(session, c),
            produtos=await _produtos_for(session, c),
            mensagens=await _mensagens_for(session, c),
            chamado_aba=await _chamado_aba_for(session, c),
            volta=await _volta_for(session, c),
        ),
    )


@router.post(
    "/{logistica_id}/enviar-threema",
    response_model=EnviarThreemaOut,
    dependencies=_DA_EQUIPE,
)
async def enviar_threema_pedido(
    logistica_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("logistica", "edit"))],
    payload: EnviarThreemaIn | None = None,
) -> EnviarThreemaOut:
    """Envia a Mensagem Threema da regra que CASA com este pedido (coligação da
    aba Status), já com `Pedido X | Loja Y` no topo — vindos da própria linha do
    marketplace. Quem recebe: a regra em Cadastros › Envios Threema (a lista
    própria dela ou a padrão; tarefa 16, F4/C11); `recipients` (a escolha
    avulsa de antes) é ignorado, com aviso. 404 se a linha some; 422 sem regra
    com mensagem Threema / sem ninguém para receber / sem config."""
    payload = payload or EnviarThreemaIn()
    c = (
        await session.execute(select(Logistica).where(Logistica.id == logistica_id))
    ).scalar_one_or_none()
    if c is None:
        raise HTTPException(404, detail={"code": "logistica_not_found"})
    # Só regra aplicável ao estado atual do Bling (a mesma que deixa a linha
    # pendente no painel) — regra de outro estado não empresta a mensagem.
    rule = next(
        (
            r
            for r in logistica_match.regras_aplicaveis(
                await _match_rules(session, c), c.status_bling
            )
            if (r.mensagem_threema or "").strip()
        ),
        None,
    )
    if rule is None:
        raise HTTPException(422, detail={"code": "logistica_sem_mensagem_threema"})
    avisos = _escolha_avulsa_ignorada(payload, onde="linha", logistica_id=logistica_id)
    texto = threema.compose_texto(
        (rule.mensagem_threema or "").strip(),
        pedido=c.pedido_marketplace or c.pedido_bling,
        loja=c.plataforma,
    )
    result = await _mandar_mensagem_da_regra(session, rule.id, texto)
    # Enviou pra ao menos um → o aviso foi feito: carimba e o pedido resolve
    # (a Mensagem Threema deixa de contar como pendência) e some do painel.
    if result["sent"]:
        c.threema_enviado_at = datetime.now(UTC)
        await session.commit()
    logger.info(
        "logistica_threema_pedido_enviado",
        id=str(logistica_id),
        regra=str(rule.id),
        via=result["via"],
        sent=len(result["sent"]),
        failed=len(result["failed"]),
    )
    return EnviarThreemaOut(sent=result["sent"], failed=result["failed"], avisos=avisos)


async def _mensagem_chamado_para(session: AsyncSession, c: Logistica) -> str | None:
    """Mensagem do chamado da regra da aba Status que vale AGORA pra linha:
    chave (assinatura PT) casada — específica da plataforma > geral — E
    aplicável ao estado atual do Bling (status_atual igual ou curinga). Regra
    de outro estado não empresta mensagem. None se nenhuma aplicável tiver."""
    cands = await _match_rules(session, c)
    for r in logistica_match.regras_aplicaveis(cands, c.status_bling):
        msg = (r.mensagem_chamado or "").strip()
        if msg:
            return msg
    return None


@router.post("/{logistica_id}/enviar-chamado", response_model=LogisticaOut, dependencies=_DA_EQUIPE)
async def enviar_chamado(
    logistica_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("logistica", "edit"))],
) -> LogisticaOut:
    """Abre o chamado (mediação) direto no Mercado Livre pro pedido da linha e
    manda a mensagem da regra da aba Status (que casa com o Status Plataforma)
    pro mediador do ML. Grava o claim_id em `chamado`. Só vale pra pedidos de ML
    que já tenham uma reclamação aberta pelo comprador (a API do ML não deixa o
    vendedor abrir reclamação do zero)."""
    c = (
        await session.execute(select(Logistica).where(Logistica.id == logistica_id))
    ).scalar_one_or_none()
    if c is None:
        raise HTTPException(404, detail={"code": "logistica_not_found"})
    mensagem = await _mensagem_chamado_para(session, c)
    if not mensagem:
        raise HTTPException(422, detail={"code": "logistica_sem_mensagem_chamado"})
    try:
        claim_id = await logistica_meli.enviar_chamado_for_row(session, c, mensagem)
    except logistica_meli.MeliEnrichError as e:
        raise HTTPException(422, detail={"code": e.code}) from e
    except Exception as e:  # noqa: BLE001
        logger.warning("logistica_enviar_chamado_falhou", id=str(logistica_id), err=str(e)[:300])
        raise HTTPException(502, detail={"code": "logistica_chamado_erro", "erro": str(e)[:300]}) from e
    # Mesmo destino do motor automático: a aba Chamados ganha a linha/histórico.
    from app.services import chamados as chamados_svc

    await chamados_svc.abrir_chamado_logistica(
        session, c, claim_id=claim_id, mensagem=mensagem, autor_nome=nome_do_usuario(_user)
    )
    c.chamado_auto_at = datetime.now(UTC)
    c.chamado_auto_erro = None
    await session.commit()
    await session.refresh(c)
    logger.info("logistica_chamado_enviado", id=str(logistica_id), chamado=c.chamado)
    return _to_out(
        c,
        await _match_rules(session, c),
        produtos=await _produtos_for(session, c),
        mensagens=await _mensagens_for(session, c),
        chamado_aba=await _chamado_aba_for(session, c),
        volta=await _volta_for(session, c),
    )


async def _linha_flex_nao_entregue(
    session: AsyncSession, logistica_id: UUID, user: User, *, travar: bool = False
) -> tuple[Logistica, str]:
    """A linha do botão "Não conseguiu entregar": só quem vê o Flex, só pedido
    Flex do Mercado Livre ou da Shopee. `travar`: FOR UPDATE até o 1º commit —
    dois cliques ao mesmo tempo no pedido viram um (o 2º vê a nota do 1º)."""
    _so_quem_ve_flex(user)
    stmt = select(Logistica).where(Logistica.id == logistica_id)
    if travar:
        stmt = stmt.with_for_update()
    c = (await session.execute(stmt)).scalar_one_or_none()
    if c is None:
        raise HTTPException(404, detail={"code": "logistica_not_found"})
    plataforma = flex_nao_entregue.plataforma_de(c)
    if plataforma is None:
        raise HTTPException(422, detail={"code": "nao_e_flex"})
    return c, plataforma


async def _nome_bling_da_linha(session: AsyncSession, c: Logistica) -> str | None:
    return await flex_nao_entregue.nome_do_cliente(session, c)


@router.get(
    "/{logistica_id}/flex-nao-entregue",
    response_model=FlexNaoEntreguePreviewOut,
    dependencies=_DA_EQUIPE,
)
async def flex_nao_entregue_preview(
    logistica_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("logistica", "edit"))],
) -> FlexNaoEntreguePreviewOut:
    """Botão "Não conseguiu entregar" da aba Flex (Vinicius, 16/11/2026): os
    textos prontos do chamado e da mensagem ao cliente, com o motivo e a hora
    do Tracken, e o que vai acontecer com o chamado do pedido. Não grava nada."""
    c, plataforma = await _linha_flex_nao_entregue(session, logistica_id, user)
    tk = await session.get(LogisticaTracken, c.id)
    dados = flex_nao_entregue.preview_dados(
        c, plataforma, tk, await _nome_bling_da_linha(session, c), datetime.now(UTC)
    )
    ch, acao = await flex_nao_entregue.como_vai_o_chamado(session, c, plataforma)
    avisos = await flex_nao_entregue.avisos_anteriores(session, c)
    return FlexNaoEntreguePreviewOut(
        **dados,
        chamado_acao=acao,
        chamado_id=ch.id if ch is not None else None,
        avisos=[FlexNaoEntregueAvisoOut(em=m.created_at, texto=m.texto or "") for m in avisos],
    )


@router.post(
    "/{logistica_id}/flex-nao-entregue",
    response_model=FlexNaoEntregueOut,
    dependencies=_DA_EQUIPE,
)
async def flex_nao_entregue_enviar(
    logistica_id: UUID,
    body: FlexNaoEntregueIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("logistica", "edit"))],
) -> FlexNaoEntregueOut:
    """Abre o chamado na loja (aba Chamados → IA de Chamado) e, se pedido, manda
    a mensagem ao cliente pelo canal da plataforma. O chamado e a nota do clique
    ("enviando…") são gravados ANTES da mensagem sair, com a linha travada: se a
    mensagem falhar, o chamado fica e a falha é anotada nele (a pessoa manda à
    mão); outro clique no pedido nos próximos minutos é 409. Ver
    services/flex_nao_entregue."""
    c, plataforma = await _linha_flex_nao_entregue(session, logistica_id, user, travar=True)
    texto_cliente = body.texto_cliente
    if plataforma == flex_nao_entregue.PLAT_ML:
        texto_cliente = flex_nao_entregue.normalizar_ml(texto_cliente)
    try:
        flex_nao_entregue.validar(
            plataforma, body.texto_chamado, texto_cliente, body.mandar_mensagem
        )
        await flex_nao_entregue.recusar_repetido(session, c, datetime.now(UTC))
        ch, acao = await flex_nao_entregue.registrar_chamado(
            session, c, plataforma, body.texto_chamado, user
        )
    except flex_nao_entregue.FlexNaoEntregueError as e:
        await session.rollback()
        status_http = 409 if e.code == "acabou_de_avisar" else 422
        extra = {k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in e.extra.items()}
        raise HTTPException(status_http, detail={"code": e.code, **extra}) from e
    nota = flex_nao_entregue.nota_enviando(
        ch, acao=acao, user=user, mandar=body.mandar_mensagem
    )
    session.add(nota)
    await session.commit()

    status_msg, erro_msg = flex_nao_entregue.MENSAGEM_NAO_PEDIDA, None
    if body.mandar_mensagem:
        status_msg, erro_msg = await flex_nao_entregue.mandar_mensagem(
            session, c, plataforma, texto_cliente
        )
        flex_nao_entregue.completar_nota(
            nota,
            plataforma=plataforma,
            mensagem_status=status_msg,
            mensagem_erro=erro_msg,
            texto_cliente=texto_cliente,
        )
        await session.commit()
    await session.refresh(c)
    return FlexNaoEntregueOut(
        linha=_to_out(
            c,
            await _match_rules(session, c),
            produtos=await _produtos_for(session, c),
            mensagens=await _mensagens_for(session, c),
            chamado_aba=await _chamado_aba_for(session, c),
            volta=await _volta_for(session, c),
            tracken_linha=await session.get(LogisticaTracken, c.id),
            cliente_bling=await _nome_bling_da_linha(session, c),
        ),
        chamado_id=ch.id,
        chamado_acao=acao,
        mensagem_status=status_msg,
        mensagem_erro=erro_msg,
    )


@router.post(
    "/{logistica_id}/mensagem-bling/preview",
    response_model=MensagemBlingPreviewOut,
    dependencies=_DA_EQUIPE,
)
async def preview_mensagem_bling(
    logistica_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("logistica", "edit"))],
) -> MensagemBlingPreviewOut:
    """Dry-run: mostra o que SERIA escrito nas Observações do pedido Bling
    (linha datada com a `mensagem_bling` da regra casada, no topo), SEM
    escrever nada. Faz só um GET do pedido pra montar o corpo do PUT."""
    c = (
        await session.execute(select(Logistica).where(Logistica.id == logistica_id))
    ).scalar_one_or_none()
    if c is None:
        raise HTTPException(404, detail={"code": "logistica_not_found"})
    try:
        data = await logistica_bling.preview_mensagem_bling(session, c)
    except logistica_bling.BlingObsError as e:
        raise HTTPException(422, detail={"code": e.code}) from e
    except Exception as e:  # noqa: BLE001
        logger.warning("logistica_mensagem_bling_preview_falhou", id=str(logistica_id), err=str(e)[:300])
        raise HTTPException(502, detail={"code": "logistica_mensagem_bling_erro", "erro": str(e)[:300]}) from e
    return MensagemBlingPreviewOut(**data)


@router.post(
    "/{logistica_id}/mensagem-bling",
    response_model=MensagemBlingOut,
    dependencies=_DA_EQUIPE,
)
async def aplicar_mensagem_bling(
    logistica_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("logistica", "edit"))],
) -> MensagemBlingOut:
    """Aplica a Mensagem Bling: anexa a linha datada com a `mensagem_bling` da
    regra casada NO TOPO das Observações (Dados adicionais) do pedido no Bling
    via PUT (reenvio do pedido inteiro sanitizado). Nunca sobrescreve o que já
    estava."""
    c = (
        await session.execute(select(Logistica).where(Logistica.id == logistica_id))
    ).scalar_one_or_none()
    if c is None:
        raise HTTPException(404, detail={"code": "logistica_not_found"})
    try:
        data = await logistica_bling.apply_mensagem_bling(session, c)
    except logistica_bling.BlingObsError as e:
        raise HTTPException(422, detail={"code": e.code}) from e
    except Exception as e:  # noqa: BLE001
        logger.warning("logistica_mensagem_bling_falhou", id=str(logistica_id), err=str(e)[:300])
        raise HTTPException(502, detail={"code": "logistica_mensagem_bling_erro", "erro": str(e)[:300]}) from e
    await session.commit()
    logger.info("logistica_mensagem_bling_ok", id=str(logistica_id), bling_order_id=data.get("bling_order_id"))
    return MensagemBlingOut(**data)


@router.post(
    "/{logistica_id}/alterar-status-bling/preview",
    response_model=StatusBlingPreviewOut,
    dependencies=_DA_EQUIPE,
)
async def preview_alterar_status_bling(
    logistica_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("logistica", "edit"))],
) -> StatusBlingPreviewOut:
    """Dry-run: lê a situação ATUAL do pedido no Bling e mostra atual -> alvo
    (o `alterar_status_bling` da regra casada), SEM mudar nada. Faz só um GET."""
    c = (
        await session.execute(select(Logistica).where(Logistica.id == logistica_id))
    ).scalar_one_or_none()
    if c is None:
        raise HTTPException(404, detail={"code": "logistica_not_found"})
    try:
        data = await logistica_bling.preview_alterar_status_bling(session, c)
    except logistica_bling.BlingObsError as e:
        raise HTTPException(422, detail={"code": e.code}) from e
    except Exception as e:  # noqa: BLE001
        logger.warning("logistica_alterar_status_bling_preview_falhou", id=str(logistica_id), err=str(e)[:300])
        raise HTTPException(502, detail={"code": "logistica_alterar_status_bling_erro", "erro": str(e)[:300]}) from e
    # O preview sincroniza `status_bling` com a situação viva do Bling (dentro do
    # _resolve_status). Persiste pra o painel se auto-corrigir mesmo em "nada a fazer".
    await session.commit()
    return StatusBlingPreviewOut(**data)


@router.post(
    "/{logistica_id}/alterar-status-bling",
    response_model=StatusBlingOut,
    dependencies=_DA_EQUIPE,
)
async def aplicar_alterar_status_bling(
    logistica_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("logistica", "edit"))],
    forcar: bool = False,
) -> StatusBlingOut:
    """Muda a situação do pedido no Bling para a `alterar_status_bling` da regra
    casada (via PATCH /situacoes — não reenvia o pedido) e sincroniza o
    `status_bling` local da linha. `forcar=true` = a pessoa confirmou mudar
    mesmo depois de alguém ter tirado o pedido do alvo que o robô aplicou."""
    c = (
        await session.execute(select(Logistica).where(Logistica.id == logistica_id))
    ).scalar_one_or_none()
    if c is None:
        raise HTTPException(404, detail={"code": "logistica_not_found"})
    try:
        data = await logistica_bling.apply_alterar_status_bling(
            session, c, forcar=forcar, por=nome_do_usuario(_user)
        )
    except logistica_bling.BlingObsError as e:
        raise HTTPException(422, detail={"code": e.code}) from e
    except Exception as e:  # noqa: BLE001
        logger.warning("logistica_alterar_status_bling_falhou", id=str(logistica_id), err=str(e)[:300])
        raise HTTPException(502, detail={"code": "logistica_alterar_status_bling_erro", "erro": str(e)[:300]}) from e
    await session.commit()
    logger.info("logistica_alterar_status_bling_ok", id=str(logistica_id), bling_order_id=data.get("bling_order_id"))
    return StatusBlingOut(**data)


@router.patch("/{logistica_id}", response_model=LogisticaOut, dependencies=_DA_EQUIPE)
async def patch_logistica(
    logistica_id: UUID,
    body: LogisticaPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("logistica", "edit"))],
) -> LogisticaOut:
    c = (
        await session.execute(select(Logistica).where(Logistica.id == logistica_id))
    ).scalar_one_or_none()
    if c is None:
        raise HTTPException(404, detail={"code": "logistica_not_found"})

    data = body.model_dump(exclude_unset=True)
    if "data" in data:
        c.data = data["data"]
    if "pedido_bling" in data:
        c.pedido_bling = _clean(data["pedido_bling"])
    if "pedido_marketplace" in data:
        c.pedido_marketplace = _clean(data["pedido_marketplace"])
    if "plataforma" in data:
        c.plataforma = _clean(data["plataforma"])
    if "conta" in data:
        c.conta = _clean(data["conta"])
    if "meli_status" in data:
        # Edição na mão também carimba: o campo que o operador mudar passa a
        # contar a partir de agora (fonte "davinci"); o que ele não mexeu
        # mantém a data que já tinha.
        novo_status = _clean_meli(data["meli_status"])
        # O modal só edita os campos de status — o TIPO do caso do TikTok
        # (devolução × só reembolso) é do sweep e não aparece no formulário;
        # sem isto, salvar o modal apagaria o tipo e a assinatura regrediria
        # pra "Devolução solicitada".
        tipo_atual = (c.meli_status or {}).get("return_type")
        if tipo_atual and "return_type" not in (data["meli_status"] or {}):
            novo_status["return_type"] = str(tipo_atual)
        # Idem pro destino da perna da devolução do ML (galpão × loja).
        dest_key = logistica_rules.RETURN_DESTINO_KEY
        dest_atual = (c.meli_status or {}).get(dest_key)
        if dest_atual and dest_key not in (data["meli_status"] or {}):
            novo_status[dest_key] = str(dest_atual)
        c.status_datas = logistica_datas.aplicar(c, novo_status)
        c.meli_status = novo_status
    if "rastreio" in data:
        c.rastreio = _clean(data["rastreio"])
    if "localizacao" in data:
        c.localizacao = _clean(data["localizacao"])
    if "status_bling" in data:
        c.status_bling = _clean(data["status_bling"])
    if "chamado" in data:
        c.chamado = _clean(data["chamado"])
    if "observacao" in data:
        c.observacao = _clean(data["observacao"])

    await session.commit()
    await session.refresh(c)
    return _to_out(
        c,
        await _match_rules(session, c),
        produtos=await _produtos_for(session, c),
        mensagens=await _mensagens_for(session, c),
        chamado_aba=await _chamado_aba_for(session, c),
        volta=await _volta_for(session, c),
    )


# ---- Remover casos: o "remover" de um e, desde a M-580, a lixeira de vários ----

# O caso que não existe (já removido em outra aba, ou o id nem é de caso) ou que é de outra
# equipe (a pessoa não o enxerga na lista: o mesmo 404 da cerca de hoje, sem dizer se existe).
# O `code` é o de sempre; a frase é a das recusas da lixeira de vários.
_CASO_NAO_ENCONTRADO = {
    "code": "logistica_not_found",
    "mensagem": "Caso não encontrado (já foi removido?).",
}


async def _remover_caso(session: AsyncSession, logistica_id: UUID) -> None:
    """A remoção de UM caso — a do DELETE de hoje e, desde a M-580, a de cada caso marcado na
    lixeira (POST /excluir-varios). Só a linha do acompanhamento sai, com o que cai junto em
    cascata (o registro das mensagens ao comprador, os comandos do robô e a leitura do Tracken
    daquele caso). O pedido do cliente e o chamado da aba Chamados não mudam: são de outras
    tabelas, ligados pelo número do pedido. Pedido ainda vivo dentro da janela da importação volta
    sozinho na próxima rodada (logistica_ingest), sem as anotações. Não confere uso nem pede
    confirmação por caso (hoje não há). Não faz commit: o DELETE faz; no lote, a peça faz um por
    caso."""
    c = (
        await session.execute(select(Logistica).where(Logistica.id == logistica_id))
    ).scalar_one_or_none()
    if c is None:
        raise HTTPException(404, detail=_CASO_NAO_ENCONTRADO)
    await session.delete(c)


@router.delete("/{logistica_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=_DA_EQUIPE)
async def delete_logistica(
    logistica_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("logistica", "edit"))],
) -> None:
    await _remover_caso(session, logistica_id)
    await session.commit()
    logger.info("logistica_deleted", id=str(logistica_id))
    return None


def _id_do_caso(id_: str) -> UUID:
    """O id da tela como UUID; o que não é UUID não é caso (a mesma recusa do que não existe)."""
    try:
        return UUID(str(id_).strip())
    except (ValueError, TypeError, AttributeError) as e:
        raise HTTPException(404, detail=_CASO_NAO_ENCONTRADO) from e


async def _caso_da_equipe(session: AsyncSession, logistica_id: UUID, clausula) -> Logistica:
    """O caso, se a pessoa o enxerga na lista: a mesma cerca de `_exigir_linha_da_equipe` (o
    DELETE de hoje), com a cláusula da equipe calculada uma vez por pedido. Fora dela, ou caso
    que não existe: 404 com a mesma frase."""
    stmt = select(Logistica).where(Logistica.id == logistica_id)
    if clausula is not None:
        stmt = stmt.where(clausula)
    c = (await session.execute(stmt)).scalar_one_or_none()
    if c is None:
        raise HTTPException(404, detail=_CASO_NAO_ENCONTRADO)
    return c


async def _detalhe_do_caso(session: AsyncSession, c: Logistica) -> str:
    """O que a janela da lixeira mostra ao lado de cada caso: o chamado ligado a ele. O número é
    o protocolo anotado no caso ou, sem ele, o do chamado da aba Chamados do mesmo pedido (o
    mesmo que a coluna Chamado e o cartão "Com chamado" olham)."""
    aba = await _chamado_aba_for(session, c)
    numero = (c.chamado or "").strip() or ((aba.chamado or "").strip() if aba else "")
    if numero:
        return f"com chamado {numero}"
    if aba is not None:
        return "com chamado (sem número)"
    return "sem chamado"


def _nome_do_caso(c: Logistica) -> str:
    """O nome do caso na janela e na lista de recusados: "data · Nº na plataforma · conta"."""
    data = c.data.strftime("%d/%m/%Y") if c.data else "—"
    numero = (c.pedido_marketplace or "").strip() or "—"
    conta = (c.conta or "").strip() or "—"
    return f"{data} · {numero} · {conta}"


async def _nomes_dos_casos(session: AsyncSession, ids: list[str], clausula) -> dict[str, str]:
    """O nome de cada caso marcado — só dos que a pessoa enxerga (o de outra equipe fica só com
    o id, sem revelar a venda)."""
    validos: list[UUID] = []
    for i in ids:
        try:
            validos.append(UUID(i))
        except ValueError:
            continue
    if not validos:
        return {}
    stmt = select(Logistica).where(Logistica.id.in_(validos))
    if clausula is not None:
        stmt = stmt.where(clausula)
    return {str(c.id): _nome_do_caso(c) for c in (await session.execute(stmt)).scalars().all()}


@router.post("/excluir-varios")
async def excluir_varios_casos(
    body: LoteIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("logistica", "edit"))],
) -> dict:
    """M-580 (07/12/2026, pedido do dono; regra 18, a peça da M-550): a lixeira dos Casos (abas
    Mercado Livre, Shopee, Amazon, TikTok, Temu e Flex) remove do acompanhamento os casos
    MARCADOS de uma vez (contrato em app/services/excluir_varios.py).

    A mesma permissão do "remover" de hoje (logistica:edit; não há permissão própria de remover)
    e, em CADA caso, as mesmas conferências do DELETE de hoje, sem confiar na tela: o id tem que
    ser de um caso, que a pessoa enxerga (a cerca da equipe), e sai pela mesma remoção
    (`_remover_caso`, com os mesmos efeitos: o pedido e o chamado não mudam). O recusado vai com
    o motivo e os outros seguem; cada caso sai inteiro ou não sai (um commit por caso). Até 1.000
    de uma vez. O Histórico registra cada caso pelo gatilho da tabela, como a remoção de um hoje
    (nada a mais).

    O "só conferir" (a mesma URL, `so_conferir`): só lê — para cada caso, "com chamado N" ou
    "sem chamado"; o caso que não existe (ou de outra equipe) volta recusado com o motivo. Hoje
    não há confirmação extra por caso: `confirmados`/`vistos` não mudam nada."""
    clausula = _team_scope_clause(await resolve_team_scope(session, user))

    async def conferir_um(id_: str) -> str:
        c = await _caso_da_equipe(session, _id_do_caso(id_), clausula)
        return await _detalhe_do_caso(session, c)

    async def fazer_um(id_: str) -> None:
        logistica_id = _id_do_caso(id_)
        await _caso_da_equipe(session, logistica_id, clausula)
        await _remover_caso(session, logistica_id)
        logger.info("logistica_deleted", id=str(logistica_id), lote=True)

    return await responder_lote(
        body,
        fazer_um=fazer_um,
        conferir_um=conferir_um,
        sessao=session,
        nomes=lambda ids: _nomes_dos_casos(session, ids, clausula),
    )
