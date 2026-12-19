"""Chamados — aba de Pós-venda que centraliza os chamados abertos nas
plataformas (origem Margem / Logística / Devolução). Formato da aba
`Chamados` da planilha: Data | pedido bling | pedido marketplace | plataforma
| produto | sku | conta | status bling | origem | chamado | réplica | réplica
automática | alterar status bling | observação | valor.

Recurso de permissão: `chamados` (view/edit/delete). As regras/ações vivem em
app.services.chamados; aqui é CRUD + histórico + anexos + os botões.
"""

import hashlib
import re
import secrets
from dataclasses import dataclass
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Annotated
from uuid import UUID
from zoneinfo import ZoneInfo

import structlog
from arq.jobs import Job, JobStatus
from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import Text, and_, case, cast, exists, false, func, literal, or_, select
from sqlalchemy.dialects.postgresql import aggregate_order_by
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, defer, selectinload

from app.config import get_settings
from app.db import get_session
from app.deps.auth import require_permission
from app.deps.team_scope import (
    TeamScope,
    clausula_conta,
    escopo_das_equipes,
    nome_da_equipe,
    resolve_team_scope,
)
from app.models import (
    BlingOrder,
    Chamado,
    ChamadoAnexo,
    ChamadoCerebro,
    ChamadoIaAvaliacao,
    ChamadoIaRegra,
    ChamadoLeitor,
    ChamadoMensagem,
    ChamadoPedido,
    ChamadoLoginUso,
    ChamadoProposta,
    ChamadoRevisaoDia,
    DevolucaoAnexo,
    DevolucaoRastreio,
    Devolution,
    Logistica,
    StoreInfo,
    User,
    UserRole,
)
from app.models.chamado import CANAIS, ORIGENS, ORIGENS_MANUAIS
from app.redis_client import redis
from app.schemas.chamados import (
    AgentAbrirMlIn,
    AgentAbrirLojaResultadoIn,
    AgentAbrirMlResultadoIn,
    AgentAnalisarIn,
    AgentAnalisarOut,
    AgentAnaliseIn,
    AgentAnaliseOut,
    AgentAprendizadoOut,
    AgentBloqueioOut,
    AgentCasoIn,
    AgentCasoLeituraOut,
    AgentCerebroIn,
    AgentCerebroOut,
    AgentChamadoAnaliseOut,
    AgentExemplosIn,
    AgentPropostaIn,
    AgentParecidoMsgOut,
    AgentParecidoOut,
    AgentLoginLojaIn,
    AgentLoginLojaOut,
    AgentLoginResultadoIn,
    AgentLoginResultadoOut,
    AgentParecidosIn,
    AgentParecidosOut,
    AgentParecidosPlacarOut,
    AgentExemplosOut,
    AgentHistoricoIn,
    AgentHistoricoOut,
    AgentInstrucaoOut,
    AgentLeaseIn,
    AgentLeaseOut,
    AgentLeitorFilaIn,
    AgentLeituraIn,
    AgentLeituraOut,
    AgentLeituraResultadoIn,
    AgentLeituraResultadoOut,
    AgentMaosMlFilaIn,
    AgentMensagemOut,
    AgentPagamentoMlIn,
    AgentPagamentoMlItem,
    AgentPagamentoMlOut,
    AgentRecebidaIn,
    AgentRecebidaOut,
    AgentRegistrarIn,
    AgentRegistrarOut,
    AgentRegraOut,
    AgentResultadoIn,
    AgentShopeeProvaIn,
    AgentTarefaOut,
    AlterarStatusIn,
    AlterarStatusOut,
    AtualizarOut,
    AtualizarStatusOut,
    ChamadoAdsPowerOut,
    ChamadoAnexoOut,
    ChamadoCreate,
    ChamadoLookupOut,
    ChamadoMensagemOut,
    ChamadoOut,
    ChamadoPage,
    ChamadoPatch,
    ExcluirEstornoOut,
    ExcluirIn,
    ExcluirOut,
    ExcluirPrejuizoMantidoOut,
    ExcluirPrejuizosOut,
    ExcluirVariosIn,
    ExclusaoLancamentoOut,
    ExclusaoPreviewOut,
    IaAvaliacaoOut,
    InstrucaoIn,
    JuridicoIn,
    JuridicoOut,
    ResolverIn,
    RevisaoDiaOut,
    RevisaoDiasOut,
    RevisaoIn,
    RevisaoOut,
    SituacoesOut,
)
from app.security.cipher import decrypt
from app.services import chamados as svc
from app.services import (
    chamado_frete_ml,
    chamados_adspower,
    chamados_atendimento,
    chamados_atualizar,
    chamados_cobranca,
    chamados_devolucao,
    chamados_devolucao_sync,
    chamados_ia_aviso,
    chamados_juridico,
    chamados_leitura,
    chamados_lista,
    chamados_revisao,
    devolucao_exclusao,
)
from app.services.devolution_delete import (
    EstoqueConferindoError,
    EstornoFalhouError,
    EstornoSemConfirmacaoError,
    LancadaNoFinanceiroError,
    excluir_lancamento,
    lancada_no_financeiro,
)
from app.services.devolution_stock_return import (
    ESTOQUE_CONFERINDO,
    ESTOQUE_SEM_CONFIRMACAO,
    estorno_pendente,
    status_estoque,
)
from app.services.equipes import equipes_do_cadastro
from app.services.excluir_varios import LIMITE as LIMITE_LOTE
from app.services.excluir_varios import MOTIVO_FALHA as MOTIVO_FALHA_LOTE
from app.services.excluir_varios import MOTIVO_LIMITE as MOTIVO_LIMITE_LOTE
from app.services.excluir_varios import conferir_varios, id_uuid
from app.services.excluir_varios import motivo_de as motivo_do_lote
from app.services.mail_atendimento.enderecos import endereco_do_cadastro
from app.services.quem_fez import nome_do_usuario
from app.services.plataformas import nome_da_plataforma, plataformas_do_cadastro
from app.services.texto_html import limpar_html
from app.worker_pool import get_arq_ui_pool

logger = structlog.get_logger()
router = APIRouter(prefix="/api/chamados", tags=["chamados"])

_ANEXO_TIPOS = {"image/png", "image/jpeg", "image/webp", "image/gif"}
_ANEXO_MAX_BYTES = 8 * 1024 * 1024  # 8 MB


def _autor(user: User) -> str:
    return nome_do_usuario(user)


def _pode(user: User, resource: str, action: str) -> bool:
    """Mesma regra do `require_permission`, em bool (sem levantar 403) — pra
    rota que faz MAIS quando o usuário tem outra permissão (lixeira do chamado
    + devolucoes.delete)."""
    if user.role == UserRole.ADMIN:
        return True
    return bool(((user.permissions or {}).get(resource) or {}).get(action, False))


def _anexo_out(a: ChamadoAnexo) -> ChamadoAnexoOut:
    return ChamadoAnexoOut(
        id=a.id,
        mensagem_id=a.mensagem_id,
        filename=a.filename,
        content_type=a.content_type,
        size_bytes=a.size_bytes,
        created_at=a.created_at,
    )


def _mensagem_out(m: ChamadoMensagem) -> ChamadoMensagemOut:
    return ChamadoMensagemOut(
        id=m.id,
        chamado_id=m.chamado_id,
        direcao=m.direcao,
        tipo=m.tipo,
        texto=limpar_html(m.texto),
        canal=m.canal,
        status=m.status,
        erro=m.erro,
        autor_nome=m.autor_nome,
        enviada_at=m.enviada_at,
        created_at=m.created_at,
        anexos=[_anexo_out(a) for a in (m.anexos or [])],
        quem=chamados_lista.quem_da_mensagem(m),
        na_conversa=chamados_lista.na_conversa(m),
    )


async def _custo_produto_map(
    session: AsyncSession, numeros: set[str]
) -> dict[str, tuple[Decimal | None, str | None]]:
    """19/09 (só mostrar): custo dos itens do pedido no espelho bling_orders, por
    nº Bling — SUM(preco_custo × quantidade) (linhas sem custo não somam) e o
    detalhe "sku × qtd; …" (todas as linhas, mesmo sem custo) — pra pessoa
    decidir lucro/prejuízo ao concluir. Uma query pra página."""
    limpos = {n for n in numeros if n}
    if not limpos:
        return {}
    qtd = func.coalesce(BlingOrder.item_quantidade, 1)
    custo_linha = case(
        (func.coalesce(BlingOrder.preco_custo, 0) > 0, BlingOrder.preco_custo * qtd),
        else_=0,
    )
    detalhe_linha = func.coalesce(BlingOrder.item_codigo, "?") + " × " + cast(qtd, Text)
    rows = await session.execute(
        select(
            BlingOrder.numero,
            func.sum(custo_linha),
            func.string_agg(
                detalhe_linha,
                aggregate_order_by(literal("; "), BlingOrder.item_index, BlingOrder.item_codigo),
            ),
        )
        .where(BlingOrder.numero.in_(list(limpos)))
        .group_by(BlingOrder.numero)
    )
    out: dict[str, tuple[Decimal | None, str | None]] = {}
    for numero, custo, detalhe in rows.all():
        if not numero:
            continue
        valor = Decimal(str(custo)).quantize(Decimal("0.01")) if custo else None
        out[str(numero)] = (valor if valor and valor > 0 else None, detalhe or None)
    return out


def _instrucao_pendente(msgs: list[ChamadoMensagem]) -> ChamadoMensagem | None:
    """19/09: a última `instrucao` nossa que o robô ainda não leu (mais nova que
    a última `analise`). A análise do cérebro é o que consome a instrução."""
    instrucoes = [m for m in msgs if m.tipo == "instrucao"]
    if not instrucoes:
        return None
    ultima = instrucoes[-1]
    analises = [m for m in msgs if m.tipo == "analise"]
    if analises and analises[-1].created_at >= ultima.created_at:
        return None
    return ultima


async def _to_out(session: AsyncSession, rows: list[Chamado]) -> list[ChamadoOut]:
    """Monta a saída em LOTE: status Bling vivo, custo do produto, histórico
    resumido (contagem, última fala, instrução pendente, status da aba — do
    CASO, juntando as linhas irmãs) e anexos da réplica automática — 5 queries
    pra página inteira."""
    if not rows:
        return []
    ids = [r.id for r in rows]
    numeros = {r.pedido_bling for r in rows if r.pedido_bling}
    status_map = await svc.status_bling_atual_map(session, numeros)
    custo_map = await _custo_produto_map(session, numeros)
    # 17/09 (Vinicius): a linha mostra a última FALA (nossa ou da plataforma —
    # análise do robô e evento não contam) e o Status, que depende de quem falou
    # por último e do que o cérebro pediu. A conversa completa (`historico`)
    # fica fora, como antes.
    #
    # 18/09: a conversa é do CASO, não da linha — a mesma consulta do ML vale pra
    # vários pedidos e o leitor grava a resposta numa linha, o cérebro replica por
    # outra (ver `_mensagens_do_caso`). As linhas irmãs podem estar fora da página
    # (resolvidas, outro filtro), por isso a busca é pelo protocolo + conta.
    chave_por_linha = {r.id: _chave_caso(r) for r in rows}
    irmas: dict[tuple[str, str], list[UUID]] = {}
    protocolos = {c[0] for c in chave_por_linha.values() if c}
    if protocolos:
        for cid, protocolo, conta in (
            await session.execute(
                select(Chamado.id, Chamado.chamado, Chamado.conta).where(Chamado.chamado.in_(protocolos))
            )
        ).all():
            irmas.setdefault(((protocolo or "").strip(), (conta or "").strip().lower()), []).append(cid)
    ids_caso = set(ids) | {cid for grupo in irmas.values() for cid in grupo}
    por_chamado: dict[UUID, list[ChamadoMensagem]] = {}
    for m in (
        await session.execute(
            select(ChamadoMensagem)
            .where(ChamadoMensagem.chamado_id.in_(ids_caso), ChamadoMensagem.tipo != TIPO_HISTORICO)
            .order_by(ChamadoMensagem.created_at, _ORDEM_SISTEMA_SQL, ChamadoMensagem.id)
        )
    ).scalars():
        por_chamado.setdefault(m.chamado_id, []).append(m)

    def mensagens_do_caso(r: Chamado) -> list[ChamadoMensagem]:
        chave = chave_por_linha[r.id]
        grupo = (set(irmas.get(chave, [])) if chave else set()) | {r.id}
        if len(grupo) == 1:
            return por_chamado.get(r.id, [])
        juntas = [m for cid in grupo for m in por_chamado.get(cid, [])]
        juntas.sort(key=_ordem_mensagem)
        return _sem_repetidas(juntas)

    # M-819 (12/12/2026): a coluna Msgs conta as falas da conversa com a MESMA regra
    # do painel (`/mensagens` → `_mensagens_do_caso` sem as escondidas + `na_conversa`),
    # inclusive as falas `historico` (as da loja copiadas do Atendimento, M-822), que a
    # consulta de cima deixa de fora. Só as falas: o `historico` de sistema (página
    # inteira do caso) continua sem ser lido aqui.
    falas_historico: dict[UUID, list[ChamadoMensagem]] = {}
    for m in (
        await session.execute(
            select(ChamadoMensagem).where(
                ChamadoMensagem.chamado_id.in_(ids_caso),
                ChamadoMensagem.tipo == TIPO_HISTORICO,
                ChamadoMensagem.direcao.in_(("enviada", "recebida")),
                ChamadoMensagem.excluida_at.is_(None),
            )
        )
    ).scalars():
        falas_historico.setdefault(m.chamado_id, []).append(m)

    def falas_do_caso(r: Chamado) -> list[ChamadoMensagem]:
        chave = chave_por_linha[r.id]
        grupo = (set(irmas.get(chave, [])) if chave else set()) | {r.id}
        candidatas = [
            m
            for cid in grupo
            for m in por_chamado.get(cid, []) + falas_historico.get(cid, [])
            if m.excluida_at is None and m.direcao in ("enviada", "recebida")
        ]
        candidatas.sort(key=_ordem_mensagem)
        if len(grupo) > 1:
            candidatas = _sem_repetidas(candidatas)
        return chamados_lista.falas_da_conversa(candidatas)

    lista = await chamados_lista.dados_da_lista(session, [r.pedido_bling for r in rows])
    # M-1026: a plataforma VAZIA vem da loja do pedido (só os sem plataforma; nada se grava).
    plataformas_vazias = await chamados_lista.plataformas_pela_loja(
        session, [r.pedido_bling for r in rows if not (r.plataforma or "").strip()]
    )
    anexos_auto: dict[UUID, list[ChamadoAnexoOut]] = {}
    for a in (
        await session.execute(
            select(ChamadoAnexo)
            .where(ChamadoAnexo.chamado_id.in_(ids), ChamadoAnexo.mensagem_id.is_(None))
            .order_by(ChamadoAnexo.created_at)
        )
    ).scalars():
        anexos_auto.setdefault(a.chamado_id, []).append(_anexo_out(a))

    quem_ids = {r.juridico_enviado_por for r in rows if r.juridico_enviado_por}
    nomes: dict[UUID, str] = {}
    if quem_ids:
        for u in (await session.execute(select(User).where(User.id.in_(quem_ids)))).scalars():
            nomes[u.id] = nome_do_usuario(u)

    equipes = await _equipes_dos_chamados(session, ids)

    hoje = chamados_revisao.hoje_sp()
    out: list[ChamadoOut] = []
    for r in rows:
        msgs = mensagens_do_caso(r)
        o = ChamadoOut.model_validate(r)
        o.equipes = equipes.get(r.id, [])
        o.status_bling_atual = status_map.get(r.pedido_bling or "") or r.status_bling
        o.custo_produto, o.custo_detalhe = custo_map.get(r.pedido_bling or "", (None, None))
        o.mensagens_total = len(msgs)
        o.ultima_mensagem_at = msgs[-1].created_at if msgs else None
        falas = [
            m
            for m in msgs
            if m.direcao in ("enviada", "recebida") and m.status != STATUS_CANCELADA
        ]
        entregues = [m for m in falas if m.status not in ("pendente", "falhou", "segurada")]
        if entregues:
            u = entregues[-1]
            o.ultima_resposta_at = u.enviada_at or u.created_at
            o.ultima_resposta_direcao = u.direcao
            o.ultima_resposta_autor = u.autor_nome
        # 09/11/2026: coluna Última ação (o que a IA fez na tela conta; ver
        # `svc.ultima_acao`). Os campos de cima seguem: a Revisão usa a fala.
        acao, acao_msg = svc._ultima_acao_e_mensagem(msgs)
        if acao is not None:
            o.ultima_acao_at, o.ultima_acao_tipo, o.ultima_acao_autor, o.ultima_acao_resumo = acao
            o.ultima_acao_quem = chamados_lista.quem_da_acao(acao[1], acao_msg)
        # M-819: cliente, falas da conversa e a conta do cadastro.
        pedido = (r.pedido_bling or "").strip()
        o.cliente = lista.clientes.get(pedido) if pedido else None
        # M-1026 (Prévia 180): o chamado grava o nº do pedido na plataforma só na criação; o que
        # ficou vazio vem do espelho na leitura, e a plataforma vazia pela loja do pedido.
        if pedido:
            if not (o.pedido_marketplace or "").strip():
                o.pedido_marketplace = lista.numerolojas.get(pedido)
            if not (o.plataforma or "").strip():
                o.plataforma = plataformas_vazias.get(pedido) or o.plataforma
        o.mensagens_conversa = len(falas_do_caso(r))
        o.conta_nome, o.conta_arquivada = chamados_lista.conta_do_cadastro(
            lista.cadastro,
            plataforma=r.plataforma,
            conta=r.conta,
            origem=r.origem,
            loja=lista.lojas.get(pedido) if pedido else None,
            cadastro_plataformas=lista.cadastro_plataformas,
        )
        analises = [m for m in msgs if m.tipo == "analise"]
        ultima_analise = analises[-1] if analises else None
        instrucao = _instrucao_pendente(msgs)
        o.instrucao_pendente = instrucao.texto if instrucao else None
        # 19/09 (regra 5, prova): alguma fala NOSSA que saiu depois do status oficial?
        # Olhar só a última fala fazia a prova já enviada voltar a "pedir humano"
        # quando a Shopee respondia em seguida.
        nossa_apos_status = any(
            m.direcao == "enviada"
            and m.status in ("enviada", "registrada")
            and (r.status_plataforma_at is None or m.created_at > r.status_plataforma_at)
            for m in falas
        )
        o.status_aba, o.status_aba_at, o.status_aba_motivo = svc.status_e_motivo_da_aba(
            r,
            ultima_fala=falas[-1] if falas else None,
            ultima_analise=ultima_analise,
            analise_pede_humano=bool(
                ultima_analise and ultima_analise.texto.endswith(_ACAO_TXT["humano"])
            ),
            analise_pede_esperar=bool(
                ultima_analise and ultima_analise.texto.endswith(_ACAO_TXT["esperar"])
            ),
            instrucao_pendente=instrucao,
            nossa_fala_apos_status=nossa_apos_status,
            # 07/10: Encerrado porque alguém mexeu no motivo da devolução (só os
            # eventos DESTA linha — a irmã do caso ML tem a sua história).
            encerrado_por=(
                svc.encerrado_por_pessoa(por_chamado.get(r.id, []))
                if r.status_plataforma == svc.STATUS_ENCERRADO
                else None
            ),
        )
        o.revisao_estado = chamados_revisao.estado_da_revisao(
            r,
            ultima_resposta_at=o.ultima_resposta_at,
            ultima_resposta_direcao=o.ultima_resposta_direcao,
            hoje=hoje,
        )
        o.auto_proximo_envio_at = svc.auto_proximo_envio(r)
        o.anexos_auto = anexos_auto.get(r.id, [])
        if r.juridico_enviado_por:
            o.juridico_enviado_por_nome = nomes.get(r.juridico_enviado_por)
        if r.juridico_token and r.juridico_enviado_at:
            o.juridico_link = chamados_juridico.link_dossie(r.juridico_token)
        o.juridico_enviados = [x for x in (r.juridico_destinatarios or "").split(",") if x.strip()]
        out.append(o)
    return out


async def _get(session: AsyncSession, chamado_id: UUID) -> Chamado:
    ch = (
        await session.execute(select(Chamado).where(Chamado.id == chamado_id))
    ).scalar_one_or_none()
    if ch is None:
        raise HTTPException(404, detail={"code": "chamado_not_found"})
    return ch


async def _one_out(session: AsyncSession, ch: Chamado) -> ChamadoOut:
    return (await _to_out(session, [ch]))[0]


def _ler_anexo(file: UploadFile, raw: bytes) -> None:
    ctype = (file.content_type or "").lower()
    if ctype not in _ANEXO_TIPOS:
        raise HTTPException(400, detail={"code": "chamado_anexo_tipo_invalido"})
    if not raw:
        raise HTTPException(400, detail={"code": "chamado_anexo_vazio"})
    if len(raw) > _ANEXO_MAX_BYTES:
        raise HTTPException(413, detail={"code": "chamado_anexo_muito_grande"})


# ------------------------------------------------------------- equipe de vendas
# Eduardo, 30/10/2026: três equipes — 101 Londres, 102 Israel, 103 Marrocos — e
# cada uma só enxerga as lojas dela, em todas as telas. O chamado é da equipe do
# PEDIDO: `pedido_bling` (ou, no chamado em lote, qualquer pedido de
# `chamado_pedidos`) numa loja do Bling da equipe. Sem pedido no espelho (nº
# digitado à mão, pedido fora do bling_orders), vale a conta da linha, pela
# plataforma + nome (`team_scope.clausula_conta`, a régua da Logística e do
# Reembolso). Com pedido no espelho, o pedido manda: a conta da linha não puxa
# pra uma equipe o chamado de pedido da loja de outra. Admin e quem não tem
# equipe: sem filtro, como sempre. Equipe sem loja nenhuma: não vê nada.
_CHAMADO_FORA_DA_EQUIPE = "Esse chamado não é de uma loja da sua equipe."
_PEDIDO_FORA_DA_EQUIPE = "Esse pedido não é de uma loja da sua equipe."


def _clausula_equipe(scope: TeamScope):
    """WHERE da equipe numa consulta com `chamados` no FROM; None = irrestrito.
    Sem chave nenhuma (equipe sem loja), zera — nunca "tudo"."""
    if scope.unrestricted:
        return None
    # correlate(Chamado) explícito: numa consulta que já tenha bling_orders no
    # FROM, a auto-correlação levaria o espelho junto e o EXISTS ficaria sem FROM.
    pedido_da_linha = (
        select(BlingOrder.id)
        .where(BlingOrder.numero == func.trim(Chamado.pedido_bling))
        .correlate(Chamado)
    )
    pedido_do_lote = (
        select(ChamadoPedido.id)
        .join(BlingOrder, BlingOrder.numero == ChamadoPedido.pedido_bling)
        .where(ChamadoPedido.chamado_id == Chamado.id)
        .correlate(Chamado)
    )
    ors = []
    if scope.bling_store_ids:
        lojas = sorted(scope.bling_store_ids)
        ors.append(pedido_da_linha.where(BlingOrder.loja.in_(lojas)).exists())
        ors.append(pedido_do_lote.where(BlingOrder.loja.in_(lojas)).exists())
    pela_conta = clausula_conta(scope, Chamado.plataforma, Chamado.conta)
    if pela_conta is not None:
        ors.append(and_(~pedido_da_linha.exists(), ~pedido_do_lote.exists(), pela_conta))
    return or_(*ors) if ors else false()


async def _equipes_dos_chamados(session: AsyncSession, ids: list[UUID]) -> dict[UUID, list[str]]:
    """Coluna Equipe da aba (09/11/2026, Vinicius: "colocar equipes logo depois
    da data"): o nome de cada equipe cuja cerca deixa ver o chamado. A régua é
    a MESMA `_clausula_equipe` da lista, rodada pra cada equipe que tem loja —
    a coluna nunca diz Londres num chamado que a cerca mostra só pra Israel.
    Sem equipe (loja sem cadastro, conta que não casa): lista vazia."""
    if not ids:
        return {}
    await equipes_do_cadastro(session)  # M-917: os nomes e os números de agora
    numeros = (
        await session.execute(
            select(StoreInfo.sales_team)
            .where(StoreInfo.sales_team.is_not(None))
            .distinct()
            .order_by(StoreInfo.sales_team)
        )
    ).scalars().all()
    out: dict[UUID, list[str]] = {}
    for numero in numeros:
        clausula = _clausula_equipe(await escopo_das_equipes(session, {numero}))
        if clausula is None:
            continue
        for cid in (
            await session.execute(select(Chamado.id).where(Chamado.id.in_(ids), clausula))
        ).scalars():
            out.setdefault(cid, []).append(nome_da_equipe(numero))
    return out


async def _clausula_do_usuario(session: AsyncSession, user: User):
    """A cerca da equipe do usuário nos chamados (None = vê tudo)."""
    return _clausula_equipe(await resolve_team_scope(session, user))


def _fora_da_equipe(mensagem: str, **extra) -> HTTPException:
    """403 `pedido_de_outra_equipe` — o código do Controle de Estoque. A tela
    dos Chamados não traduz o código: mostra o `message`."""
    return HTTPException(
        403, detail={"code": "pedido_de_outra_equipe", **extra, "message": mensagem}
    )


async def _na_cerca(session: AsyncSession, clausula, chamado_id: UUID) -> bool:
    return (
        await session.execute(select(Chamado.id).where(Chamado.id == chamado_id, clausula))
    ).scalar_one_or_none() is not None


async def _exigir_da_equipe(session: AsyncSession, user: User, chamado_id: UUID) -> None:
    """403 quando o chamado não é da equipe do usuário — a MESMA régua da
    lista, no banco. Roda antes de mostrar ou mexer em qualquer coisa dele."""
    clausula = await _clausula_do_usuario(session, user)
    if clausula is not None and not await _na_cerca(session, clausula, chamado_id):
        raise _fora_da_equipe(_CHAMADO_FORA_DA_EQUIPE)


async def _get_da_equipe(session: AsyncSession, user: User, chamado_id: UUID) -> Chamado:
    """`_get` com a cerca da equipe: 404 se não existe, 403 se é de outra equipe."""
    ch = await _get(session, chamado_id)
    await _exigir_da_equipe(session, user, ch.id)
    return ch


async def _exigir_pedido_achado_da_equipe(
    session: AsyncSession, scope: TeamScope, digitado: str, info: dict | None
) -> None:
    """O pedido que o espelho ACHA — pelo nº do Bling ou pelo da plataforma
    (`svc.lookup_pedido`) — tem de ser de loja da equipe. A cerca da lista só
    compara o nº do Bling: sem isto, abrir chamado com o nº da plataforma de
    um pedido de outra equipe copiava os dados dele (revisão de 30/10)."""
    if scope.unrestricted or info is None:
        return
    numero = str(info.get("pedido_bling") or "")
    da_equipe = bool(scope.bling_store_ids) and (
        await session.execute(
            select(BlingOrder.id)
            .where(
                BlingOrder.numero == numero,
                BlingOrder.loja.in_(sorted(scope.bling_store_ids)),
            )
            .limit(1)
        )
    ).first() is not None
    if not da_equipe:
        raise _fora_da_equipe(_PEDIDO_FORA_DA_EQUIPE, pedidos=[digitado.strip()])


async def _conferir_equipe_gravando(session: AsyncSession, user: User, ch: Chamado) -> None:
    """Chamado novo (ou com pedido/conta/protocolo trocados) que a pessoa da
    equipe não enxergaria depois: desfaz a transação e recusa — senão a linha
    sumiria da tela de quem a gravou (o caso do Reembolso, 289662). E o caso
    (protocolo + conta) não pode juntar linha de outra equipe: as mensagens
    dela viriam junto. Admin e sem equipe: nada (nem o flush)."""
    clausula = await _clausula_do_usuario(session, user)
    if clausula is None:
        return
    await session.flush()
    if not await _na_cerca(session, clausula, ch.id):
        await session.rollback()
        raise _fora_da_equipe(_PEDIDO_FORA_DA_EQUIPE)
    irmas = [i for i in await _ids_do_caso(session, ch) if i != ch.id]
    if irmas and (
        await session.execute(
            select(Chamado.id).where(Chamado.id.in_(irmas), ~clausula).limit(1)
        )
    ).first() is not None:
        await session.rollback()
        raise _fora_da_equipe(_CHAMADO_FORA_DA_EQUIPE)


# ------------------------------------------------------------- estáticas
# (antes das rotas /{chamado_id} — path param UUID não cai pro próximo match)


@router.get("/situacoes", response_model=SituacoesOut)
async def situacoes(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("chamados", "view"))],
) -> SituacoesOut:
    """Nomes das situações do Bling (dropdown de "alterar status bling")."""
    return SituacoesOut(nomes=await svc.situacoes_nomes(session))


@router.get("/pedido-lookup", response_model=ChamadoLookupOut)
async def pedido_lookup(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("chamados", "view"))],
    pedido: str = Query(..., min_length=1),
) -> ChamadoLookupOut:
    info = await svc.lookup_pedido(session, pedido)
    if info is None:
        raise HTTPException(404, detail={"code": "chamado_pedido_nao_encontrado"})
    # Equipe (30/10/2026): é o 1º passo de abrir chamado, e a resposta traz os
    # dados do pedido.
    await _exigir_pedido_achado_da_equipe(
        session, await resolve_team_scope(session, user), pedido, info
    )
    return ChamadoLookupOut(**info)


# Pedidos 2 › coluna e filtro Chamado (M-175 item 4): o chamado de cada pedido, em lote.
# O nome de cada origem é o da aba Chamados (ChamadosPainel.vue ORIGENS_TODAS).
ORIGEM_NOMES = {
    "margem": "Margem",
    "logistica": "Logística",
    "devolucao": "Devolução",
    "vendas": "Vendas",
    "melhor_envio": "Melhor Envio",
    # M-819 (12/12/2026): as áreas novas.
    "atendimento": "Atendimento",
    "estoque": "Estoque",
    "conciliacao": "Conciliação",
    "contas": "Contas",
    "marketing": "Marketing",
    "juridico": "Jurídico",
}
POR_PEDIDOS_MAX = 20000


class ChamadosPorPedidosIn(BaseModel):
    # Número do pedido no sistema OU no marketplace; `null` = todos os pedidos com chamado.
    numeros: list[Annotated[str, StringConstraints(max_length=60)]] | None = Field(
        default=None, max_length=POR_PEDIDOS_MAX
    )


def _vence(novo: tuple, atual: tuple | None) -> bool:
    """Aberto vence; entre dois do mesmo estado, o mais recente (resolvido: pela resolução)."""
    return atual is None or novo[0] > atual[0]


@router.post("/por-pedidos")
async def chamados_por_pedidos(
    body: ChamadosPorPedidosIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("chamados", "view"))],
) -> dict:
    """Pedido → chamado (aberto ou resolvido, aberto vence), com a cerca da equipe de sempre:
    casa por `chamados.pedido_bling`, `chamados.pedido_marketplace` e os pedidos do lote
    (`chamado_pedidos`, pelo número do sistema ou do marketplace). Só os pedidos COM chamado
    aparecem; a chave é o número como veio (com `numeros: null`, o número do sistema). Só lê."""
    equipe = await _clausula_do_usuario(session, user)
    consulta = select(
        Chamado.id,
        Chamado.pedido_bling,
        Chamado.pedido_marketplace,
        Chamado.origem,
        Chamado.chamado,
        Chamado.resolvido,
        Chamado.resolvido_at,
        Chamado.created_at,
    )
    if equipe is not None:
        consulta = consulta.where(equipe)
    chamados = (await session.execute(consulta)).all()
    lotes: dict[UUID, list[tuple[str, str]]] = defaultdict(list)
    if chamados:
        for cid, bling, marketplace in await session.execute(
            select(
                ChamadoPedido.chamado_id,
                ChamadoPedido.pedido_bling,
                ChamadoPedido.pedido_marketplace,
            ).where(ChamadoPedido.chamado_id.in_([c.id for c in chamados]))
        ):
            lotes[cid].append(((bling or "").strip(), (marketplace or "").strip()))
    pedidos: dict[tuple[str, str], tuple] = {}
    for ch in chamados:
        recente = ch.resolvido_at if ch.resolvido else ch.created_at
        ordem = (
            not ch.resolvido,
            recente or ch.created_at or datetime.min.replace(tzinfo=UTC),
            str(ch.id),
        )
        proprio = ((ch.pedido_bling or "").strip(), (ch.pedido_marketplace or "").strip())
        for par in {proprio, *lotes.get(ch.id, [])}:
            if not any(par):
                continue
            if _vence(ordem, (pedidos.get(par) or (None,))[0]):
                pedidos[par] = (ordem, ch)
    por_numero: dict[str, tuple] = {}
    for (bling, marketplace), (ordem, ch) in pedidos.items():
        for numero in {bling, marketplace} - {""}:
            atual = por_numero.get(numero)
            if _vence(ordem, atual[0] if atual else None):
                por_numero[numero] = (ordem, ch, bling, marketplace)

    def saida(achado: tuple) -> dict:
        _, ch, bling, marketplace = achado
        return {
            "estado": "resolvido" if ch.resolvido else "aberto",
            "chamado": ch.chamado,
            "origem": ch.origem,
            "origem_nome": ORIGEM_NOMES.get(ch.origem, ch.origem),
            "pedido_bling": bling or None,
            "pedido_marketplace": marketplace or None,
        }

    if body.numeros is None:
        out: dict[str, dict] = {}
        for bling, marketplace in pedidos:
            chave = bling or marketplace
            if chave not in out:
                out[chave] = saida(por_numero[chave])
        return {"pedidos": out}
    return {
        "pedidos": {
            numero: saida(por_numero[numero.strip()])
            for numero in body.numeros
            if numero.strip() in por_numero
        }
    }


@router.get("/anexos/{anexo_id}")
async def get_anexo(
    anexo_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("chamados", "view"))],
) -> Response:
    a = (
        await session.execute(select(ChamadoAnexo).where(ChamadoAnexo.id == anexo_id))
    ).scalar_one_or_none()
    if a is None:
        raise HTTPException(404, detail={"code": "chamado_anexo_not_found"})
    await _exigir_da_equipe(session, user, a.chamado_id)
    return Response(
        content=a.blob,
        media_type=a.content_type,
        headers={"Cache-Control": "private, max-age=86400"},
    )


@router.delete("/anexos/{anexo_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_anexo(
    anexo_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("chamados", "edit"))],
) -> None:
    a = (
        await session.execute(select(ChamadoAnexo).where(ChamadoAnexo.id == anexo_id))
    ).scalar_one_or_none()
    if a is None:
        raise HTTPException(404, detail={"code": "chamado_anexo_not_found"})
    await _exigir_da_equipe(session, user, a.chamado_id)
    await session.delete(a)
    await session.commit()


# ------------------------------------------------------------- listagem / CRUD


async def _abertos_com_estado(session: AsyncSession, conds: list) -> list[ChamadoOut]:
    """Os chamados abertos com o status da aba e o estado da revisão calculados."""
    rows = list(
        (await session.execute(select(Chamado).where(Chamado.resolvido.is_(False), *conds)))
        .scalars()
        .all()
    )
    return await _to_out(session, rows)


async def fotografar_revisao(session: AsyncSession) -> dict:
    """Grava como a revisão de hoje está agora (cron de hora em hora)."""
    resumo = chamados_revisao.resumir_dia(await _abertos_com_estado(session, []))
    await chamados_revisao.gravar_foto(session, chamados_revisao.hoje_sp(), resumo)
    return resumo


# ------------------------------------------------------------- fechar o Encerrado parado
# M-820 (12/12/2026, dono: "Encerrado é o fim"): o chamado em Encerrado — a MESMA conta
# da tela (`_abertos_com_estado`; fica de fora a instrução pendente e o Encerrado que
# seguiu) — sem fala nossa na fila e sem novidade há 30 dias fecha de vez, pelo
# sistema, com o valor sugerido. Chave `chamados_fechar_encerrado_ativo` (nasce
# DESLIGADA): desligada só conta e escreve no log. O fechado pelo `sistema` não volta
# para a IA sozinho (não está em `_FECHOU_REABRIVEL`).
FECHAR_ENCERRADO_DIAS = 30
FECHAR_ENCERRADO_LIMITE = 200
FECHAR_ENCERRADO_OBS = "Encerrado sem novidade há 30 dias"


async def fechar_encerrados_parados(
    session: AsyncSession,
    *,
    ativo: bool | None = None,
    agora: datetime | None = None,
    limite: int = FECHAR_ENCERRADO_LIMITE,
) -> dict:
    """Relógio de cada um = o mais novo entre: a criação do chamado; o status da
    plataforma; fala recebida (não escondida); instrução ou fala nossa de PESSOA
    (`autor_id`); o evento "Chamado reaberto". Lembrete automático e réplica da IA não
    contam. A conversa é do CASO (linhas irmãs do mesmo protocolo na conta). O parado
    há mais tempo primeiro, até `limite` por rodada."""
    agora = agora or datetime.now(UTC)
    if ativo is None:
        ativo = get_settings().chamados_fechar_encerrado_ativo
    corte = agora - timedelta(days=FECHAR_ENCERRADO_DIAS)
    encerrados = [
        o.id for o in await _abertos_com_estado(session, []) if o.status_aba == svc.ABA_ENCERRADO
    ]
    candidatos: list[tuple[datetime, Chamado]] = []
    if encerrados:
        rows = list(
            (await session.execute(select(Chamado).where(Chamado.id.in_(encerrados)))).scalars()
        )
        chave_por_id = {r.id: _chave_caso(r) for r in rows}
        irmas: dict[tuple[str, str], set[UUID]] = {}
        # irmã fechada não segura pela fila: o lease só entrega de chamado aberto
        irmas_abertas: set[UUID] = {r.id for r in rows}
        protocolos = {c[0] for c in chave_por_id.values() if c}
        if protocolos:
            for cid, protocolo, conta, resolvido in (
                await session.execute(
                    select(Chamado.id, Chamado.chamado, Chamado.conta, Chamado.resolvido).where(
                        Chamado.chamado.in_(protocolos)
                    )
                )
            ).all():
                chave = ((protocolo or "").strip(), (conta or "").strip().lower())
                irmas.setdefault(chave, set()).add(cid)
                if not resolvido:
                    irmas_abertas.add(cid)
        ids_caso = {r.id for r in rows} | {cid for grupo in irmas.values() for cid in grupo}
        novidade: dict[UUID, datetime] = {}
        na_fila: set[UUID] = set()
        for cid, direcao, tipo, status_, autor_id, excluida, criada in (
            await session.execute(
                select(
                    ChamadoMensagem.chamado_id,
                    ChamadoMensagem.direcao,
                    ChamadoMensagem.tipo,
                    ChamadoMensagem.status,
                    ChamadoMensagem.autor_id,
                    ChamadoMensagem.excluida_at,
                    ChamadoMensagem.created_at,
                ).where(
                    ChamadoMensagem.chamado_id.in_(ids_caso),
                    or_(
                        and_(
                            ChamadoMensagem.direcao == "recebida",
                            ChamadoMensagem.excluida_at.is_(None),
                        ),
                        and_(
                            or_(
                                ChamadoMensagem.tipo == "instrucao",
                                ChamadoMensagem.direcao == "enviada",
                            ),
                            ChamadoMensagem.autor_id.is_not(None),
                        ),
                        and_(
                            ChamadoMensagem.tipo == "sistema",
                            ChamadoMensagem.texto.like("Chamado reaberto%"),
                        ),
                        and_(
                            ChamadoMensagem.direcao == "enviada",
                            ChamadoMensagem.status.in_(("pendente", "enviando")),
                        ),
                    ),
                )
            )
        ).all():
            pendente = direcao == "enviada" and status_ in ("pendente", "enviando")
            if pendente and cid in irmas_abertas:
                na_fila.add(cid)
            # A fala da IA na fila veio só pelo `na_fila`: não é novidade. Contam a
            # recebida não escondida, a fala/instrução de pessoa e o "Chamado reaberto".
            conta_no_relogio = (
                (direcao == "recebida" and excluida is None)
                or (autor_id is not None and (direcao == "enviada" or tipo == "instrucao"))
                or tipo == "sistema"
            )
            if conta_no_relogio and criada is not None:
                novidade[cid] = max(novidade.get(cid, criada), criada)
        for r in rows:
            chave = chave_por_id.get(r.id)
            grupo = (irmas.get(chave, set()) if chave else set()) | {r.id}
            # réplica na fila do robô, nesta linha ou numa irmã aberta do mesmo caso
            if grupo & na_fila:
                continue
            relogio = max(
                [r.created_at]
                + ([r.status_plataforma_at] if r.status_plataforma_at else [])
                + [novidade[c] for c in grupo if c in novidade]
            )
            if relogio <= corte:
                candidatos.append((relogio, r))
    candidatos.sort(key=lambda x: (x[0], str(x[1].id)))
    rodada = candidatos[:limite]
    lista = [
        {
            "id": str(r.id),
            "pedido": r.pedido_bling or r.pedido_marketplace,
            "origem": r.origem,
            "plataforma": r.plataforma,
            "dias_parado": (agora - relogio).days,
            "valor_sugerido": float(r.valor_sugerido) if r.valor_sugerido is not None else None,
        }
        for relogio, r in rodada
    ]
    resumo = {
        "ativo": bool(ativo),
        "total": len(candidatos),
        "rodada": len(rodada),
        "fechados": 0,
        "falhas": 0,
    }
    if not ativo:
        logger.info("chamados_fechar_encerrado_previa", total=len(candidatos), lista=lista)
        return resumo
    # Ids em mão ANTES do laço: depois de um rollback, ler `ch.id` de objeto expirado
    # quebra (MissingGreenlet, services/chamados_devolucao_sync.py:1717-1722).
    for cid in [r.id for _relogio, r in rodada]:
        try:
            ch = await session.get(Chamado, cid, populate_existing=True)
            if ch is None or ch.resolvido:
                continue
            session.add(
                svc.marcar_resolvido(
                    ch,
                    True,
                    autor_nome=svc.AUTOR_SISTEMA,
                    valor=ch.valor_sugerido,
                    observacao=FECHAR_ENCERRADO_OBS,
                )
            )
            await session.commit()
            resumo["fechados"] += 1
        except Exception as e:  # noqa: BLE001 — um que falha não para os outros
            await session.rollback()
            resumo["falhas"] += 1
            logger.warning(
                "chamados_fechar_encerrado_falhou", chamado_id=str(cid), err=str(e)[:200]
            )
    logger.info("chamados_fechar_encerrado_done", lista=lista, **resumo)
    return resumo


@router.get("/dias", response_model=RevisaoDiasOut)
async def dias_da_revisao(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("chamados", "view"))],
    meses: int = Query(6, ge=1, le=24),
) -> RevisaoDiasOut:
    """Painel por mês (Vinicius 05/11/2026): quantos abriram e fecharam em cada dia,
    como ficou a revisão e o lucro/prejuízo dos concluídos, dia a dia, dos últimos
    `meses` meses (a tela junta por mês). Abertos, novos e concluídos saem de
    `created_at`/`resolvido_at`, com a cerca da equipe. A foto é da empresa inteira,
    então quem tem equipe vê a revisão só de hoje (calculada com a cerca); hoje é
    sempre ao vivo."""
    equipe = await _clausula_do_usuario(session, user)
    conds = [] if equipe is None else [equipe]
    hoje = chamados_revisao.hoje_sp()

    def dia_sp(quando: datetime) -> date:
        return quando.astimezone(svc.SAO_PAULO).date()

    linhas = [
        (dia_sp(criado), (dia_sp(fechado) if fechado else date.min) if resolvido else None, valor)
        for criado, resolvido, fechado, valor in (
            await session.execute(
                select(
                    Chamado.created_at,
                    Chamado.resolvido,
                    Chamado.resolvido_at,
                    Chamado.valor_recuperado,
                ).where(*conds)
            )
        ).all()
    ]
    mes_inicial = hoje.year * 12 + hoje.month - meses
    inicio = date(mes_inicial // 12, mes_inicial % 12 + 1, 1)
    if linhas:
        inicio = min(hoje, max(inicio, min(aberto for aberto, _, _ in linhas)))
    dias = [hoje - timedelta(days=i) for i in range((hoje - inicio).days + 1)]

    def abertos_em(dia: date) -> int:
        return sum(
            1
            for aberto, fechado, _ in linhas
            if aberto <= dia and (fechado is None or fechado > dia)
        )

    lucro: dict[date, Decimal] = defaultdict(Decimal)
    prejuizo: dict[date, Decimal] = defaultdict(Decimal)
    for _, fechado, valor in linhas:
        if fechado and valor:
            (lucro if valor > 0 else prejuizo)[fechado] += valor
    acumulado: dict[date, Decimal] = {}
    soma = Decimal(0)
    for dia in reversed(dias):
        if dia.day == 1:
            soma = Decimal(0)
        soma += lucro[dia] + prejuizo[dia]
        acumulado[dia] = soma

    fotos: dict[date, dict] = {}
    if equipe is None:
        for foto in (
            await session.execute(select(ChamadoRevisaoDia).where(ChamadoRevisaoDia.dia.in_(dias)))
        ).scalars():
            fotos[foto.dia] = {
                "conferido": foto.conferido,
                "revisar": foto.revisar,
                "fixo": foto.fixo,
                "encerrar": foto.encerrar,
                "falta": foto.falta,
                "prazos": foto.prazos,
                "por_status": foto.por_status,
                "faltaram": foto.faltaram,
                "fechado_at": foto.fechado_at,
                "fechado_por_nome": foto.fechado_por_nome,
            }
    # Hoje é ao vivo, mas quem fechou está na foto.
    fotos[hoje] = {
        **fotos.get(hoje, {}),
        **chamados_revisao.resumir_dia(await _abertos_com_estado(session, conds)),
    }

    saida = [
        RevisaoDiaOut(
            dia=dia,
            abertos=abertos_em(dia),
            novos=sum(1 for aberto, _, _ in linhas if aberto == dia),
            concluidos=sum(1 for _, fechado, _ in linhas if fechado == dia),
            lucro=float(lucro[dia]),
            prejuizo=float(prejuizo[dia]),
            acumulado=float(acumulado[dia]),
            tem_registro=dia in fotos,
            **fotos.get(dia, {}),
        )
        for dia in dias
    ]
    pode_fechar = equipe is None and _pode(user, "chamados", "edit")
    return RevisaoDiasOut(dias=saida, pode_fechar=pode_fechar)


async def _exigir_ver_o_dia_inteiro(session: AsyncSession, user: User) -> None:
    """O dia é da empresa inteira: quem tem equipe só enxerga as lojas dela."""
    if await _clausula_do_usuario(session, user) is not None:
        raise _fora_da_equipe("Só quem vê todas as lojas fecha o dia.")


@router.post("/dias/{dia}/fechar", status_code=status.HTTP_204_NO_CONTENT)
async def fechar_dia(
    dia: date,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("chamados", "edit"))],
) -> None:
    """Cairo 06/11/2026: dá o dia por encerrado (hoje ou um dia que passou, pra quem
    esqueceu de apertar). Os pendentes continuam na conta; só muda como o dia aparece."""
    await _exigir_ver_o_dia_inteiro(session, user)
    hoje = chamados_revisao.hoje_sp()
    if dia > hoje:
        raise HTTPException(422, detail={"code": "dia_futuro"})
    if dia == hoje:
        # A primeira foto do dia só sai no :50; fechar antes disso precisa da linha.
        await fotografar_revisao(session)
    foto = await session.get(ChamadoRevisaoDia, dia)
    if foto is None:
        raise HTTPException(404, detail={"code": "dia_sem_registro"})
    chamados_revisao.fechar_dia(foto, autor_nome=_autor(user), autor_id=user.id)
    await session.commit()
    logger.info("chamados_dia_fechado", dia=dia.isoformat(), por=foto.fechado_por_nome)


@router.delete("/dias/{dia}/fechar", status_code=status.HTTP_204_NO_CONTENT)
async def reabrir_dia(
    dia: date,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("chamados", "edit"))],
) -> None:
    await _exigir_ver_o_dia_inteiro(session, user)
    foto = await session.get(ChamadoRevisaoDia, dia)
    if foto is None:
        raise HTTPException(404, detail={"code": "dia_sem_registro"})
    chamados_revisao.reabrir_dia(foto)
    await session.commit()
    logger.info("chamados_dia_reaberto", dia=dia.isoformat(), por=_autor(user))


# ------------------------------------------------------------- botão Atualizar
# 09/11/2026 (Vinicius): "um botão atualizar aqui fora — faz a leitura de todos os
# chamados e atualiza tudo". Só a leitura pela API (ver `services/chamados_atualizar`).


@router.post("/atualizar", response_model=AtualizarOut)
async def atualizar_todos(
    user: Annotated[User, Depends(require_permission("chamados", "edit"))],
) -> AtualizarOut:
    """Pede a leitura geral pela API agora, em vez de esperar o :25. Uma a cada
    15 min para a empresa inteira: dentro desse tempo devolve a que já foi
    pedida (`enfileirado=False`, com o job pra acompanhar)."""
    agora = chamados_atualizar.agora_utc()
    por = _autor(user)
    chave = chamados_atualizar.CHAVE_PEDIDO
    try:
        pegou = await redis.set(
            chave,
            chamados_atualizar.valor_do_pedido(pedido_em=agora, por=por, job_id=None),
            nx=True,
            ex=chamados_atualizar.INTERVALO_S,
        )
        if not pegou:
            antes = chamados_atualizar.ler_pedido(await redis.get(chave))
            ttl = await redis.ttl(chave)
            return AtualizarOut(
                enfileirado=False,
                job_id=antes.get("job_id"),
                pedido_em=antes.get("pedido_em"),
                por=antes.get("por"),
                pode_atualizar_em=chamados_atualizar.pode_de_novo_em(agora, ttl),
            )
    except Exception as e:  # noqa: BLE001
        logger.warning("chamados_atualizar_redis_falhou", err=str(e)[:200])
        raise HTTPException(503, detail={"code": "fila_indisponivel"}) from e
    try:
        # Fila UI: a default pode estar horas atrás dos webhooks.
        job = await (await get_arq_ui_pool()).enqueue_job(chamados_atualizar.JOB)
    except Exception as e:  # noqa: BLE001
        logger.warning("chamados_atualizar_fila_falhou", err=str(e)[:200])
        # Não enfileirou: solta a trava, senão o botão ficaria 15 min parado à toa.
        try:
            await redis.delete(chave)
        except Exception:  # noqa: BLE001, S110 — o TTL solta sozinho
            pass
        raise HTTPException(503, detail={"code": "fila_indisponivel"}) from e
    job_id = getattr(job, "job_id", None)
    try:
        await redis.set(
            chave,
            chamados_atualizar.valor_do_pedido(pedido_em=agora, por=por, job_id=job_id),
            xx=True,
            keepttl=True,
        )
    except Exception:  # noqa: BLE001, S110 — só quem clicar de novo deixa de acompanhar
        pass
    logger.info("chamados_atualizar_enfileirado", job_id=job_id, autor=por)
    return AtualizarOut(
        enfileirado=True,
        job_id=job_id,
        pedido_em=agora,
        por=por,
        pode_atualizar_em=chamados_atualizar.pode_de_novo_em(agora, chamados_atualizar.INTERVALO_S),
    )


@router.get("/atualizar/{job_id}", response_model=AtualizarStatusOut)
async def atualizar_status(
    job_id: str,
    _user: Annotated[User, Depends(require_permission("chamados", "view"))],
) -> AtualizarStatusOut:
    """Andamento da leitura geral (a tela consulta até terminar e mostra o resumo)."""
    job = Job(job_id, await get_arq_ui_pool())
    st = await job.status()
    if st == JobStatus.complete:
        info = await job.result_info()
        if info is None:
            return AtualizarStatusOut(status="not_found")
        if not info.success:
            return AtualizarStatusOut(status="failed")
        resumo = (
            {k: v for k, v in info.result.items() if isinstance(v, int)}
            if isinstance(info.result, dict)
            else None
        )
        return AtualizarStatusOut(status="complete", resumo=resumo)
    return AtualizarStatusOut(status=st.value)


@router.get("", response_model=ChamadoPage)
async def list_chamados(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("chamados", "view"))],
    search: str | None = Query(None),
    origem: str | None = Query(None),
    # M-819 (12/12/2026, subaba Chamados dos Gerentes): várias origens, "a,b". Valor
    # fora de ORIGENS é ignorado; mandado sem nenhum válido = lista vazia.
    origens: str | None = Query(None),
    plataforma: str | None = Query(None),
    conta: str | None = Query(None),
    mostrar: str = Query("abertos", pattern="^(abertos|resolvidos|todos)$"),
    juridico: bool | None = Query(None),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> ChamadoPage:
    # Equipe (30/10/2026): a cerca vale pras linhas, pro total e pros dropdowns
    # de plataforma/conta (senão eles contam as lojas das outras equipes).
    equipe = await _clausula_do_usuario(session, user)
    conds = [] if equipe is None else [equipe]
    if juridico:
        # Aba Jurídico: tudo que já foi encaminhado, aberto ou resolvido.
        conds.append(Chamado.juridico_enviado_at.is_not(None))
    elif mostrar == "abertos":
        conds.append(Chamado.resolvido.is_(False))
    elif mostrar == "resolvidos":
        conds.append(Chamado.resolvido.is_(True))
    if origem and origem in ORIGENS:
        conds.append(Chamado.origem == origem)
    if origens is not None:
        validas = sorted({o.strip() for o in origens.split(",") if o.strip() in ORIGENS})
        conds.append(Chamado.origem.in_(validas) if validas else false())
    # M-771 (11/12/2026): a chave de cada plataforma é o CÓDIGO do cadastro
    # (Cadastros › Contas › Plataforma, lido uma vez aqui): opções do filtro,
    # totais das abas e o próprio filtro.
    cadastro = [(p["codigo"], p["nome"]) for p in await plataformas_do_cadastro(session)]

    def canonica(p: str | None) -> str:
        return svc.plataforma_canonica(p, cadastro)

    cond_plataforma = None
    if plataforma:
        # "ml" e "mercado livre" são a mesma plataforma (28/09). Aceita o código e
        # os valores antigos ("mercado livre", links e filtros guardados) e casa
        # TODO texto gravado cuja canônica é a pedida — o mesmo número da aba.
        pedida = canonica(plataforma)
        texto_gravado = func.coalesce(Chamado.plataforma, "")
        textos = sorted(
            {
                t
                for t in (await session.execute(select(texto_gravado).distinct())).scalars()
                if canonica(t) == pedida
            }
        )
        cond_plataforma = texto_gravado.in_(textos) if textos else false()
        conds.append(cond_plataforma)
    if conta and conta.strip():
        # Filtro por conta (Eduardo 15/09: "ex. ML Aguiar 2").
        conds.append(func.lower(func.coalesce(Chamado.conta, "")) == conta.strip().lower())
    if search and search.strip():
        q = f"%{search.strip()}%"
        conds.append(
            or_(
                Chamado.pedido_bling.ilike(q),
                Chamado.pedido_marketplace.ilike(q),
                Chamado.conta.ilike(q),
                Chamado.produto.ilike(q),
                Chamado.sku.ilike(q),
                Chamado.chamado.ilike(q),
                Chamado.observacao.ilike(q),
                # M-819: também pelo cliente (destinatário do pedido no espelho).
                # correlate(Chamado) como na cerca da equipe (`_clausula_equipe`).
                # M-1026: e pelo nº do pedido na plataforma do espelho, que a lista mostra
                # quando o chamado não o gravou (o link da IA de Chamado e da Gerente › Casos).
                select(BlingOrder.id)
                .where(
                    BlingOrder.numero == func.trim(Chamado.pedido_bling),
                    or_(
                        BlingOrder.nome_destinatario.ilike(q),
                        BlingOrder.numeroloja.ilike(q),
                    ),
                )
                .correlate(Chamado)
                .exists(),
            )
        )
    base = select(Chamado).where(*conds)
    total = int(
        (await session.execute(select(func.count()).select_from(base.subquery()))).scalar_one() or 0
    )
    rows = list(
        (
            await session.execute(
                base.order_by(Chamado.data.desc().nulls_last(), Chamado.created_at.desc())
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    q_plataformas = select(func.lower(Chamado.plataforma)).distinct()
    if equipe is not None:
        q_plataformas = q_plataformas.where(equipe)
    plataformas = sorted(
        {canonica(p) for p in (await session.execute(q_plataformas)).scalars() if (p or "").strip()}
    )
    # Contas do dropdown: só as da plataforma filtrada (quando há uma), uma
    # por nome ignorando caixa, na grafia que aparece na linha.
    q_contas = (
        select(func.min(Chamado.conta))
        .where(func.coalesce(Chamado.conta, "") != "")
        .group_by(func.lower(Chamado.conta))
        .order_by(func.lower(func.min(Chamado.conta)))
    )
    if equipe is not None:
        q_contas = q_contas.where(equipe)
    if cond_plataforma is not None:
        q_contas = q_contas.where(cond_plataforma)
    contas = [c for c in (await session.execute(q_contas)).scalars() if c]
    # Abas de plataforma (05/11/2026): os mesmos filtros, menos o de plataforma.
    plataforma_totais: dict[str, int] = {}
    nome_plataforma = func.lower(func.trim(func.coalesce(Chamado.plataforma, "")))
    for p, n in await session.execute(
        select(nome_plataforma, func.count())
        .where(*[c for c in conds if c is not cond_plataforma])
        .group_by(nome_plataforma)
    ):
        if p:
            chave = canonica(p)
            plataforma_totais[chave] = plataforma_totais.get(chave, 0) + int(n)
    return ChamadoPage(
        items=await _to_out(session, rows),
        total=total,
        limit=limit,
        offset=offset,
        plataformas=plataformas,
        contas=contas,
        plataforma_totais=plataforma_totais,
        pode_encerrar=equipe is None and _pode(user, "chamados", "edit"),
    )


@router.post("", response_model=ChamadoOut, status_code=status.HTTP_201_CREATED)
async def create_chamado(
    body: ChamadoCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("chamados", "edit"))],
) -> ChamadoOut:
    ch = Chamado(
        data=body.data,
        pedido_bling=body.pedido_bling,
        pedido_marketplace=body.pedido_marketplace,
        plataforma=body.plataforma,
        conta=body.conta,
        produto=body.produto,
        sku=body.sku,
        status_bling=body.status_bling,
        origem=body.origem,
        origem_ref=body.origem_ref,
        chamado=body.chamado,
        chamado_url=body.chamado_url,
        canal=body.canal,
        alterar_status_bling=body.alterar_status_bling,
        observacao=body.observacao,
        created_by=user.id,
    )
    scope = await resolve_team_scope(session, user)
    if not scope.unrestricted:
        digitado = ch.pedido_bling or ch.pedido_marketplace or ""
        await _exigir_pedido_achado_da_equipe(
            session, scope, digitado, await svc.lookup_pedido(session, digitado)
        )
    # Espelho do pedido preenche o que veio vazio (data/pedidos/produto/sku/
    # conta/status). Sem pedido no espelho, fica o que o operador digitou.
    await svc.preencher_do_pedido(session, ch)
    if ch.alterar_status_bling is None:
        ch.alterar_status_bling = svc.STATUS_ABERTURA_POR_ORIGEM.get(ch.origem)
    if ch.data is None:
        ch.data = datetime.now(svc.SAO_PAULO).date()
    session.add(ch)
    await session.flush()
    # Equipe (30/10/2026): chamado de pedido (ou conta) de outra equipe não nasce.
    await _conferir_equipe_gravando(session, user, ch)
    session.add(
        svc.registrar_sistema(ch, f"Chamado registrado (origem {ch.origem}) por {_autor(user)}")
    )
    await session.commit()
    await session.refresh(ch)
    logger.info("chamado_created", id=str(ch.id), pedido_bling=ch.pedido_bling, origem=ch.origem)
    return await _one_out(session, ch)


@router.patch("/{chamado_id}", response_model=ChamadoOut)
async def patch_chamado(
    chamado_id: UUID,
    body: ChamadoPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("chamados", "edit"))],
) -> ChamadoOut:
    ch = await _get_da_equipe(session, user, chamado_id)
    data = body.model_dump(exclude_unset=True)
    if "canal" in data and data["canal"] not in CANAIS:
        raise HTTPException(422, detail={"code": "chamado_canal_invalido"})
    if "origem" in data and data["origem"] not in ORIGENS_MANUAIS:
        raise HTTPException(422, detail={"code": "chamado_origem_invalida"})
    ligando_auto = bool(data.get("auto_ligada")) and not ch.auto_ligada
    if data.get("consulta_portal") == "":
        data["consulta_portal"] = None  # campo apagado na tela
    if data.get("consulta_portal"):
        # 11/11/2026: no ML a consulta do Fale conosco (9 dígitos, 297650); na Shopee
        # a do Portal (19). O validador só tira os dígitos do link.
        plataforma = (data.get("plataforma") or ch.plataforma or "").strip().lower()
        formato = r"^\d{6,12}$" if plataforma in svc.PLATAFORMA_ML else r"^\d{15,}$"
        if not re.match(formato, data["consulta_portal"]):
            raise HTTPException(422, detail={"code": "chamado_consulta_invalida"})
        if data["consulta_portal"] != (ch.consulta_portal or ""):
            ch.leitura_robo_at = None  # o robô lê a consulta nova no próximo poll
    for key, value in data.items():
        setattr(ch, key, value)
    if data.get("valor_recuperado") is not None and data["valor_recuperado"] > 0:
        # M-835: o chamado da devolução por peça reembolsado → as linhas em Pedidos › Reembolsos.
        await chamados_cobranca.reembolsar(session, ch, data["valor_recuperado"], quem=_autor(user))
    if "observacao" in data and "consulta_portal" not in data:
        # 25/09 (294571): "abri na mão… id da consulta 2103…" na Observação liga a
        # consulta do Portal ao chamado — o executor de leitura passa a ler lá.
        chamados_leitura.ligar_consulta_do_texto(ch, data["observacao"])
    if ligando_auto and ch.auto_ultimo_envio_at is None:
        # Ligar não dispara na hora: a 1ª réplica automática sai N dias depois.
        ch.auto_ultimo_envio_at = datetime.now(UTC)
    if data.keys() & {"pedido_bling", "pedido_marketplace", "plataforma", "conta", "chamado"}:
        # Equipe (30/10/2026): trocar o pedido/conta/protocolo não leva o
        # chamado pra loja (nem pro caso) de outra equipe — é o mesmo que abrir
        # chamado lá.
        scope = await resolve_team_scope(session, user)
        if not scope.unrestricted and data.keys() & {"pedido_bling", "pedido_marketplace"}:
            digitado = ch.pedido_bling or ch.pedido_marketplace or ""
            await _exigir_pedido_achado_da_equipe(
                session, scope, digitado, await svc.lookup_pedido(session, digitado)
            )
        await _conferir_equipe_gravando(session, user, ch)
    await session.commit()
    await session.refresh(ch)
    return await _one_out(session, ch)


@router.delete("/{chamado_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_chamado(
    chamado_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("chamados", "delete"))],
) -> None:
    ch = await _get_da_equipe(session, user, chamado_id)
    # 17/11/2026: chamado do robô de frete do ML — a linha do Reembolso fica "resolvida"
    # (senão o robô cria outro na rodada seguinte).
    await chamado_frete_ml.ao_apagar_chamado(session, ch, _autor(user))
    await session.delete(ch)
    await session.commit()


# 15/09: conversa COMPLETA da página do caso (ver agent_historico). direcao=sistema →
# o cérebro (/agent/analisar), a fila (/agent/lease) e os leitores (recebida) ignoram.
TIPO_HISTORICO = "historico"

# 15/09 (Eduardo, consulta 478705311): a MESMA consulta do ML fica ligada a vários
# pedidos (uma linha da aba por pedido). O leitor grava a resposta numa linha só
# (o 1º pedido do grupo) e o histórico ficava picado — o pedido certo aparecia
# vazio. Aqui o histórico é do CASO: todas as linhas da conta com o mesmo
# protocolo NUMÉRICO (texto livre tipo "Disputa na venda" não agrupa), sem repetir
# a mensagem gravada em todas as linhas (mesmo tipo e texto em até 2 min).
#
# 18/09 (Vinicius, mesma consulta 478538390 × 3 pedidos): a coluna Status e a
# Últ. resposta da lista usam a MESMA junção (`_chave_caso` + `_sem_repetidas`)
# — olhando só a própria linha, o 290397 ficava "Plataforma respondeu" 3 dias
# depois de o robô já ter replicado pela linha irmã.
def _chave_caso(ch: Chamado) -> tuple[str, str] | None:
    """(protocolo, conta) que junta as linhas de um mesmo caso; None quando o
    protocolo não é numérico (texto livre não agrupa)."""
    protocolo = (ch.chamado or "").strip()
    if protocolo.isdigit() and len(protocolo) >= 6:
        return protocolo, (ch.conta or "").strip().lower()
    return None


# 15/09 (Eduardo: "colocar a mensagem e depois caso encerrado"): a fala e o evento
# "Chamado marcado como resolvido" nascem na MESMA transação (mesmo created_at) — o
# desempate pelo id (uuid aleatório) punha o encerrado antes da mensagem. Empate: sistema por último.
# e entre os eventos de sistema do mesmo instante, a análise vem antes do
# "Chamado marcado como resolvido/reaberto" (tipo sistema).
_ORDEM_SISTEMA_SQL = case(
    ((ChamadoMensagem.direcao == "sistema") & (ChamadoMensagem.tipo == "sistema"), 2),
    (ChamadoMensagem.direcao == "sistema", 1),
    else_=0,
)


def _ordem_mensagem(m: ChamadoMensagem) -> tuple:
    """Mesma ordem do SQL acima, pra juntar em memória as linhas irmãs de um caso."""
    sistema = 2 if (m.direcao == "sistema" and m.tipo == "sistema") else 1 if m.direcao == "sistema" else 0
    return m.created_at, sistema, str(m.id)


def _sem_repetidas(rows: list[ChamadoMensagem]) -> list[ChamadoMensagem]:
    """Tira a mensagem gravada em todas as linhas do caso (mesma direção, tipo e
    texto em até 2 min). `rows` já em ordem cronológica."""
    vistos: dict[tuple, object] = {}
    out: list[ChamadoMensagem] = []
    for m in rows:
        chave = (m.direcao, m.tipo, (m.texto or "").strip())
        ant = vistos.get(chave)
        if ant is not None and m.created_at and ant and abs((m.created_at - ant).total_seconds()) <= 120:
            continue
        vistos[chave] = m.created_at
        out.append(m)
    return out


async def _ids_do_caso(session: AsyncSession, ch: Chamado) -> list[UUID]:
    """As linhas do CASO (irmãs com o mesmo protocolo numérico na conta) — só a
    própria quando o protocolo não agrupa."""
    chave = _chave_caso(ch)
    if chave is None:
        return [ch.id]
    return list(
        (
            await session.execute(
                select(Chamado.id).where(
                    Chamado.chamado == chave[0],
                    func.lower(func.coalesce(Chamado.conta, "")) == chave[1],
                )
            )
        ).scalars().all()
    ) or [ch.id]


async def _mensagens_do_caso(
    session: AsyncSession,
    ch: Chamado,
    *,
    com_anexos: bool = False,
    sem_excluidas: bool = False,
) -> list[ChamadoMensagem]:
    """`sem_excluidas` (25/09, lixeirinha): o que a PESSOA e a IA de Chamado leem —
    tira as mensagens escondidas. Status da aba e robôs continuam vendo todas."""
    ids = await _ids_do_caso(session, ch)
    q = select(ChamadoMensagem).where(ChamadoMensagem.chamado_id.in_(ids))
    if sem_excluidas:
        q = q.where(ChamadoMensagem.excluida_at.is_(None))
    if com_anexos:
        q = q.options(selectinload(ChamadoMensagem.anexos))
    rows = (await session.execute(q.order_by(ChamadoMensagem.created_at, _ORDEM_SISTEMA_SQL, ChamadoMensagem.id))).scalars().all()
    if len(ids) == 1:
        return list(rows)
    return _sem_repetidas(list(rows))


# ------------------------------------------------------------- histórico / réplica


@router.get("/{chamado_id}/adspower", response_model=ChamadoAdsPowerOut)
async def perfil_adspower_do_chamado(
    chamado_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("chamados", "view"))],
) -> ChamadoAdsPowerOut:
    """Botão Servidor do histórico (09/11/2026): QUAL perfil do AdsPower abre a
    loja do chamado (campo Servidor da loja). Quem abre é o navegador de quem
    clicou, no AdsPower do computador dele — o DaVinci não fala com o AdsPower."""
    ch = await _get_da_equipe(session, user, chamado_id)
    return ChamadoAdsPowerOut(**await chamados_adspower.perfil_do_chamado(session, ch))


@router.get("/{chamado_id}/mensagens", response_model=list[ChamadoMensagemOut])
async def list_mensagens(
    chamado_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("chamados", "view"))],
) -> list[ChamadoMensagemOut]:
    ch = await _get_da_equipe(session, user, chamado_id)
    rows = await _mensagens_do_caso(session, ch, com_anexos=True, sem_excluidas=True)
    out = [_mensagem_out(m) for m in rows]
    # 24/09: as análises da IA de Chamado levam o ✓/✗ (a pessoa avalia no histórico)
    nomes_ia = set(
        (
            await session.execute(
                select(ChamadoCerebro.nome).where(ChamadoCerebro.revoked_at.is_(None))
            )
        ).scalars()
    )
    ids_ia = [m.id for m in rows if m.tipo == "analise" and m.autor_nome in nomes_ia]
    if ids_ia:
        avs = (
            await session.execute(
                select(ChamadoIaAvaliacao, User)
                .outerjoin(User, User.id == ChamadoIaAvaliacao.updated_by)
                .where(ChamadoIaAvaliacao.mensagem_id.in_(ids_ia))
            )
        ).all()
        por_msg = {
            av.mensagem_id: IaAvaliacaoOut(
                certo=av.certo,
                correcao=av.correcao,
                autor=_autor(u) if u is not None else None,
                quando=av.updated_at,
            )
            for av, u in avs
        }
        for o in out:
            if o.id in ids_ia:
                o.da_ia = True
                o.avaliacao_ia = por_msg.get(o.id)
    return out


# 25/09 (Vinicius, lixeirinha no histórico): a abertura nunca some — sem ela a
# varredura para de acompanhar o chamado. Mensagem nossa que o robô está POSTANDO
# agora (`enviando`) também não. 30/09 (298394): a que ainda está `pendente` pode
# — a lixeira a CANCELA (`cancelada`, o robô não pega mais), pra trocar o texto
# de uma réplica antes de sair.
_TIPOS_SEM_LIXEIRA = frozenset({"abertura"})
STATUS_CANCELADA = "cancelada"


@router.delete("/mensagens/{mensagem_id}", status_code=status.HTTP_204_NO_CONTENT)
async def excluir_mensagem(
    mensagem_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("chamados", "delete"))],
) -> None:
    """Esconde a mensagem do histórico (tela e IA de Chamado). Não apaga: a
    varredura reescreveria a fala da plataforma na passada seguinte e as marcas
    de sistema seguram respostas automáticas. A cópia da mesma mensagem nas linhas
    irmãs do caso (mesma direção, tipo e texto em até 2 min — a que o histórico
    junta) some junto. Status da aba e robôs continuam contando."""
    # FOR UPDATE: a réplica pendente pode estar sendo entregue ao robô agora
    m = (
        await session.execute(
            select(ChamadoMensagem).where(ChamadoMensagem.id == mensagem_id).with_for_update()
        )
    ).scalar_one_or_none()
    if m is None or m.excluida_at is not None:
        raise HTTPException(404, detail={"code": "chamado_mensagem_not_found"})
    ch = await _get_da_equipe(session, user, m.chamado_id)
    if m.tipo in _TIPOS_SEM_LIXEIRA:
        raise HTTPException(422, detail={"code": "chamado_mensagem_abertura"})
    if m.direcao == "enviada" and m.status == "enviando":
        raise HTTPException(422, detail={"code": "chamado_mensagem_na_fila"})
    cancelar = m.direcao == "enviada" and m.status == "pendente"
    alvo = [m]
    irmas = [i for i in await _ids_do_caso(session, ch) if i != ch.id]
    if irmas and m.created_at is not None:
        alvo += (
            await session.execute(
                select(ChamadoMensagem).where(
                    ChamadoMensagem.chamado_id.in_(irmas),
                    ChamadoMensagem.excluida_at.is_(None),
                    ChamadoMensagem.direcao == m.direcao,
                    ChamadoMensagem.tipo == m.tipo,
                    ChamadoMensagem.texto == m.texto,
                    ChamadoMensagem.created_at.between(
                        m.created_at - timedelta(seconds=120),
                        m.created_at + timedelta(seconds=120),
                    ),
                )
            )
        ).scalars().all()
    agora, quem = datetime.now(UTC), _autor(user)
    for x in alvo:
        x.excluida_at = agora
        x.excluida_por = quem
        if cancelar and x.direcao == "enviada" and x.status == "pendente":
            x.status = STATUS_CANCELADA
    if cancelar:
        session.add(
            svc.registrar_sistema(
                ch, f"Réplica cancelada por {quem} antes de sair — não foi enviada"
            )
        )
    await session.commit()
    logger.info(
        "chamado_mensagem_excluida",
        chamado_id=str(ch.id), mensagem_id=str(mensagem_id), tipo=m.tipo,
        copias=len(alvo) - 1, autor=quem, cancelada=cancelar,
    )


@router.post(
    "/{chamado_id}/mensagens",
    response_model=ChamadoMensagemOut,
    status_code=status.HTTP_201_CREATED,
)
async def replicar(
    chamado_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("chamados", "edit"))],
    texto: Annotated[str, Form()],
    files: Annotated[list[UploadFile], File()] = [],  # noqa: B006 — FastAPI lê o default por request
) -> ChamadoMensagemOut:
    """Réplica MANUAL: grava no histórico (quem/quando), guarda as fotos e
    despacha pelo canal do chamado (api → ML na hora; robo → fila; manual →
    só registro). Falha de envio não perde a mensagem: fica `falhou` + erro."""
    ch = await _get_da_equipe(session, user, chamado_id)
    texto = (texto or "").strip()
    if not texto:
        raise HTTPException(422, detail={"code": "chamado_mensagem_vazia"})
    lidos: list[tuple[UploadFile, bytes]] = []
    for f in files or []:
        raw = await f.read()
        _ler_anexo(f, raw)
        lidos.append((f, raw))

    msg = svc.nova_mensagem(
        ch, texto=texto, tipo="replica", autor_nome=_autor(user), autor_id=user.id
    )
    session.add(msg)
    await session.flush()
    for f, raw in lidos:
        session.add(
            ChamadoAnexo(
                chamado_id=ch.id,
                mensagem_id=msg.id,
                filename=(f.filename or "imagem").strip() or "imagem",
                content_type=(f.content_type or "").lower(),
                size_bytes=len(raw),
                blob=raw,
                created_by=user.id,
            )
        )
    await svc.enviar_mensagem(session, ch, msg)
    if msg.status != "falhou":
        # 25/09 (296550): respondemos num Encerrado sem decisão → o caso seguiu
        # (a coluna vai pra Aguard. Plataforma e a varredura volta a ler).
        evento = svc.sair_de_encerrado(ch, "respondemos à plataforma")
        if evento is not None:
            session.add(evento)
    await session.commit()
    m = (
        await session.execute(
            select(ChamadoMensagem)
            .options(selectinload(ChamadoMensagem.anexos))
            .where(ChamadoMensagem.id == msg.id)
        )
    ).scalar_one()
    logger.info("chamado_replica", chamado_id=str(ch.id), canal=ch.canal, status=m.status)
    return _mensagem_out(m)


@router.post(
    "/{chamado_id}/anexos-auto",
    response_model=ChamadoAnexoOut,
    status_code=status.HTTP_201_CREATED,
)
async def upload_anexo_auto(
    chamado_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("chamados", "edit"))],
    file: Annotated[UploadFile, File(...)],
) -> ChamadoAnexoOut:
    """Foto da RÉPLICA AUTOMÁTICA (vai junto de `auto_mensagem` a cada envio)."""
    ch = await _get_da_equipe(session, user, chamado_id)
    raw = await file.read()
    _ler_anexo(file, raw)
    a = ChamadoAnexo(
        chamado_id=ch.id,
        mensagem_id=None,
        filename=(file.filename or "imagem").strip() or "imagem",
        content_type=(file.content_type or "").lower(),
        size_bytes=len(raw),
        blob=raw,
        created_by=user.id,
    )
    session.add(a)
    await session.commit()
    await session.refresh(a)
    return _anexo_out(a)


# ------------------------------------------------------------- jurídico


@router.post("/{chamado_id}/juridico", response_model=JuridicoOut)
async def encaminhar_juridico(
    chamado_id: UUID,
    body: JuridicoIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("chamados", "edit"))],
) -> JuridicoOut:
    """Encaminha o chamado ao jurídico: aviso no Threema (quem recebe o envio
    "Encaminhar ao jurídico" em Cadastros › Envios Threema) com o link do
    dossiê (histórico + fotos), carimba quem/quando e registra no histórico.
    Pode repetir (reenvio)."""
    ch = await _get_da_equipe(session, user, chamado_id)
    try:
        r = await chamados_juridico.encaminhar(session, ch, user, body.observacao)
    except svc.ChamadoError as e:
        raise HTTPException(422, detail={"code": e.code}) from e
    await session.commit()
    await session.refresh(ch)
    out = await _one_out(session, ch)
    return JuridicoOut(chamado=out, sent=r["sent"], failed=r["failed"], link=r["link"])


async def _chamado_por_token(session: AsyncSession, token: str) -> Chamado:
    token = (token or "").strip()
    if len(token) < 16:
        raise HTTPException(404, detail={"code": "chamado_not_found"})
    ch = (
        await session.execute(select(Chamado).where(Chamado.juridico_token == token))
    ).scalar_one_or_none()
    if ch is None or ch.juridico_enviado_at is None:
        raise HTTPException(404, detail={"code": "chamado_not_found"})
    return ch


@router.get("/juridico/dossie/{token}", response_class=HTMLResponse)
async def dossie_juridico(
    token: str,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> HTMLResponse:
    """PÚBLICO (por token secreto): dossiê do chamado pro jurídico — cabeçalho,
    devolução, histórico completo e fotos. É o link que vai no Threema."""
    ch = await _chamado_por_token(session, token)
    d = await chamados_juridico.dados_dossie(session, ch)
    return HTMLResponse(
        chamados_juridico.render_html(d, link=chamados_juridico.link_dossie(token)),
        headers={"Cache-Control": "no-store", "X-Robots-Tag": "noindex"},
    )


@router.get("/juridico/dossie/{token}/anexo/{tipo}/{anexo_id}")
async def dossie_juridico_anexo(
    token: str,
    tipo: str,
    anexo_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    """Foto/vídeo do dossiê (tipo `c` = anexo do chamado, `d` = da devolução),
    só se pertencer ao chamado do token."""
    ch = await _chamado_por_token(session, token)
    a = None
    ok = False
    if tipo == "c":
        a = await session.get(ChamadoAnexo, anexo_id)
        ok = a is not None and a.chamado_id == ch.id
    elif tipo == "d":
        a = await session.get(DevolucaoAnexo, anexo_id)
        if a is not None:
            dev = await session.get(Devolution, a.devolution_id)
            ok = dev is not None and bool(
                (ch.pedido_bling and dev.pedido_bling == ch.pedido_bling)
                or str(dev.id) == (ch.origem_ref or "")
            )
    if not ok or a is None:
        raise HTTPException(404, detail={"code": "chamado_anexo_not_found"})
    return Response(
        content=a.blob,
        media_type=a.content_type,
        headers={
            "Content-Disposition": f'inline; filename="{a.filename}"',
            "Cache-Control": "no-store",
        },
    )


# ------------------------------------------------------------- botões


@router.post("/{chamado_id}/alterar-status-bling", response_model=AlterarStatusOut)
async def alterar_status_bling(
    chamado_id: UUID,
    body: AlterarStatusIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("chamados", "edit"))],
) -> AlterarStatusOut:
    ch = await _get_da_equipe(session, user, chamado_id)
    try:
        res = await svc.aplicar_status_bling(session, ch, body.situacao, actor_id=user.id)
    except svc.ChamadoError as e:
        raise HTTPException(422, detail={"code": e.code}) from e
    except Exception as e:  # noqa: BLE001
        logger.warning("chamado_alterar_status_bling_falhou", id=str(chamado_id), err=str(e)[:300])
        raise HTTPException(
            502, detail={"code": "chamado_status_bling_erro", "erro": str(e)[:300]}
        ) from e
    ch.alterar_status_bling = body.situacao.strip()
    await session.commit()
    return AlterarStatusOut(**res)


@router.post("/{chamado_id}/resolver", response_model=ChamadoOut)
async def resolver(
    chamado_id: UUID,
    body: ResolverIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("chamados", "edit"))],
) -> ChamadoOut:
    """Encerra (ou reabre). Ao encerrar, `valor_recuperado` (lucro/prejuízo em R$) e
    `situacao` (nova situação do pedido, ex. Resolvido / Perdimento) são OPCIONAIS
    (M-820, dono 12/12/2026: "Encerrado é o fim"; até então eram obrigatórios —
    Eduardo 15/09 e Vinicius 19/09). Com a situação, ela é aplicada no pedido como
    antes; sem valor, nada é gravado no valor. Reabrir não exige nada.

    Efeito na Devoluções de encerrar SEM valor e SEM situação: o chamado conta R$ 0
    recebido e não manda a devolução para "A finalizar"; o pedido segue na situação
    de hoje (ex. Aguardando Devolução) até alguém lançar ou trocar a situação.

    11/11/2026 (Vinicius): "somente eu consigo encerrar". Quem tem equipe (Londres,
    Israel, Marrocos) não encerra; quem vê todas as lojas confere e encerra (403
    `chamado_encerrar_so_sem_equipe`). Reabrir segue livre."""
    ch = await _get_da_equipe(session, user, chamado_id)
    if body.resolvido and await _clausula_do_usuario(session, user) is not None:
        raise HTTPException(
            403,
            detail={
                "code": "chamado_encerrar_so_sem_equipe",
                "message": "Quem tem equipe não encerra.",
            },
        )
    if body.situacao:
        try:
            await svc.aplicar_status_bling(session, ch, body.situacao, actor_id=user.id)
        except svc.ChamadoError as e:
            raise HTTPException(422, detail={"code": e.code}) from e
        except Exception as e:  # noqa: BLE001
            raise HTTPException(
                502, detail={"code": "chamado_status_bling_erro", "erro": str(e)[:300]}
            ) from e
        ch.alterar_status_bling = body.situacao
    # 23/09: a observação da janela É a da coluna (vem preenchida com ela).
    if body.resolvido and "observacao" in body.model_fields_set:
        ch.observacao = body.observacao
    session.add(
        svc.marcar_resolvido(
            ch,
            body.resolvido,
            autor_nome=_autor(user),
            valor=body.valor_recuperado if body.resolvido else None,
            observacao=ch.observacao if body.resolvido else None,
        )
    )
    if body.resolvido and body.valor_recuperado is not None and body.valor_recuperado > 0:
        # M-835: o chamado da devolução por peça reembolsado → as linhas em Pedidos › Reembolsos.
        await chamados_cobranca.reembolsar(session, ch, body.valor_recuperado, quem=_autor(user))
    await session.commit()
    await session.refresh(ch)
    return await _one_out(session, ch)


# ------------------------------------------------------------- lixeira
# Vinicius, 21/09/2026 (caso 294263: a operadora lançou "Não recebido" nos 2
# itens e o pacote chegou): a lixeira do histórico apaga o chamado E os
# lançamentos de devolução do mesmo pedido que a pessoa escolher, com a nova
# situação do Bling obrigatória igual ao resolver. A escolha é POR LINHA porque
# num pedido com 2 linhas uma pode ter voltado pro estoque e a outra não — a
# que voltou é estornada no Bling ao excluir (services/devolution_delete, a
# mesma regra do DELETE /api/devolutions/{id}). O DELETE /{chamado_id} antigo
# continua: só o chamado.


async def _lancamentos_do_chamado(session: AsyncSession, ch: Chamado) -> list[Devolution]:
    """Linhas de devolução que a lixeira pode levar junto: TODAS as do pedido
    Bling do chamado (kit = várias linhas, 1 chamado); sem pedido, só a linha
    que abriu o chamado (`origem_ref`), se ainda existir."""
    numero = (ch.pedido_bling or "").strip()
    if numero:
        rows = await session.execute(
            select(Devolution)
            .where(func.trim(Devolution.pedido_bling) == numero)
            .order_by(Devolution.created_at, Devolution.id)
        )
        return list(rows.scalars().all())
    try:
        ref = UUID(ch.origem_ref or "")
    except ValueError:
        return []
    dev = (
        await session.execute(select(Devolution).where(Devolution.id == ref))
    ).scalar_one_or_none()
    return [dev] if dev is not None else []


def _estornavel(dev: Devolution) -> bool:
    return bool(dev.estoque_mov_bling_id) and dev.estoque_mov_revertido_at is None


async def _previa_exclusao(
    session: AsyncSession, user: User, ch: Chamado, *, so_do_pedido: bool = False
) -> ExclusaoPreviewOut:
    """A prévia da lixeira de um chamado (GET /{id}/exclusao e o "só conferir" da
    exclusão de vários). `so_do_pedido` (M-564): chamado sem pedido não leva
    lançamento nenhum — a janela de vários mostra a linha sem situação nem
    lançamentos."""
    numero = (ch.pedido_bling or "").strip()
    status_map = await svc.status_bling_atual_map(session, {numero}) if numero else {}
    abertura_enviada = (
        await session.execute(
            select(ChamadoMensagem.id)
            .where(
                ChamadoMensagem.chamado_id == ch.id,
                ChamadoMensagem.tipo == "abertura",
                ChamadoMensagem.status == "enviada",
            )
            .limit(1)
        )
    ).scalar_one_or_none() is not None
    # 21/09: chamado de devolução SUBSTITUÍDO por outro mais novo do mesmo pedido
    # (troca de motivo) — as linhas agora alimentam o chamado novo; a lixeira
    # deste não as pré-marca, senão apagar o Encerrado levaria a linha viva junto.
    substituido = False
    if ch.origem == "devolucao" and (numero or (ch.origem_ref or "").strip()):
        mesmo_caso = (
            Chamado.pedido_bling == numero
            if numero
            else Chamado.origem_ref == (ch.origem_ref or "").strip()
        )
        substituido = (
            await session.execute(
                select(Chamado.id)
                .where(
                    Chamado.origem == "devolucao",
                    mesmo_caso,
                    Chamado.created_at > ch.created_at,
                )
                .limit(1)
            )
        ).scalar_one_or_none() is not None
    devs = [] if so_do_pedido and not numero else await _lancamentos_do_chamado(session, ch)
    lancamentos = [
        ExclusaoLancamentoOut(
            id=dev.id,
            sku=dev.sku,
            produtos=dev.produtos,
            condicao_produto=dev.condicao_produto,
            motivo_devolucao=dev.motivo_devolucao,
            data_devolvido_estoque=dev.data_devolvido_estoque,
            estoque_status=status_estoque(dev),
            estoque_estornavel=_estornavel(dev),
            estoque_mov_sku=dev.estoque_mov_sku,
            estoque_mov_qty=dev.estoque_mov_qty,
            marcado_padrao=svc.motivo_pede_chamado(dev) and not substituido,
            manutencao=bool(dev.manutencao),
        )
        for dev in devs
    ]
    return ExclusaoPreviewOut(
        chamado_id=ch.id,
        pedido_bling=ch.pedido_bling,
        plataforma=ch.plataforma,
        status_bling_atual=status_map.get(numero) or ch.status_bling,
        exige_situacao=bool(numero),
        abertura_enviada=abertura_enviada,
        pode_excluir_lancamentos=_pode(user, "devolucoes", "delete"),
        lancamentos=lancamentos,
    )


@router.get("/{chamado_id}/exclusao", response_model=ExclusaoPreviewOut)
async def exclusao_preview(
    chamado_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("chamados", "delete"))],
) -> ExclusaoPreviewOut:
    """O que a janela da lixeira mostra antes de apagar: situação viva do pedido
    no Bling, se a nova situação é obrigatória, se a disputa já foi aberta na
    plataforma e os lançamentos de devolução do pedido (marcados por padrão os
    de motivo que abre chamado)."""
    ch = await _get_da_equipe(session, user, chamado_id)
    return await _previa_exclusao(session, user, ch)


# A exclusão de hoje em quatro passos — a lixeira de um chamado (POST
# /{id}/excluir) e a exclusão de vários (POST /excluir-varios, M-564) chamam os
# MESMOS, na mesma ordem: conferir, trocar a situação, excluir os lançamentos,
# apagar o chamado.


async def _conferir_exclusao(
    session: AsyncSession,
    user: User,
    ch: Chamado,
    situacao: str | None,
    devolucoes: list[UUID],
    *,
    so_do_pedido: bool = False,
) -> list[Devolution]:
    """As travas de hoje, antes de mexer em qualquer coisa: a nova situação
    (obrigatória com pedido no Bling), a permissão de excluir lançamentos, os
    lançamentos do pedido e o estoque em conferência. Devolve os lançamentos
    escolhidos (na ordem do pedido de quem escolheu). `so_do_pedido` (M-564):
    chamado sem pedido não leva lançamento nenhum."""
    numero = (ch.pedido_bling or "").strip()
    if numero and not situacao:
        raise HTTPException(422, detail={"code": "chamado_situacao_obrigatoria"})
    if devolucoes and not _pode(user, "devolucoes", "delete"):
        raise HTTPException(403, detail={"code": "devolucoes_delete_forbidden"})
    do_pedido = [] if so_do_pedido and not numero else await _lancamentos_do_chamado(session, ch)
    por_id = {dev.id: dev for dev in do_pedido}
    escolhidas: list[Devolution] = []
    for did in dict.fromkeys(devolucoes):
        dev = por_id.get(did)
        if dev is None:
            raise HTTPException(422, detail={"code": "devolucao_fora_do_pedido"})
        escolhidas.append(dev)
    # Entrada no Bling ainda em conferência: excluir agora deixaria a entrada
    # sem dono (ninguém estorna). Barra ANTES de mexer na situação no Bling.
    if any(dev.estoque_status == ESTOQUE_CONFERINDO for dev in escolhidas):
        raise HTTPException(409, detail={"code": "estoque_conferindo"})
    # Estorno anterior que pode ter saído: excluir estornaria de novo.
    if any(
        dev.estoque_status == ESTOQUE_SEM_CONFIRMACAO and estorno_pendente(dev)
        for dev in escolhidas
    ):
        raise HTTPException(409, detail={"code": "estoque_estorno_sem_confirmacao"})
    # M-865: a peça já está numa conta a pagar. Barra aqui, antes de mexer na situação do pedido.
    for dev in escolhidas:
        if paga := lancada_no_financeiro(dev):
            raise HTTPException(409, detail={"code": "lancada_no_financeiro", "message": paga})
    return escolhidas


async def _trocar_situacao(session: AsyncSession, user: User, ch: Chamado, situacao: str) -> str:
    """Troca a situação do pedido no Bling (se o Bling recusar, nada mais é
    feito) e grava. Devolve o nome aplicado."""
    try:
        res = await svc.aplicar_status_bling(session, ch, situacao, actor_id=user.id)
    except svc.ChamadoError as e:
        raise HTTPException(422, detail={"code": e.code}) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(
            502, detail={"code": "chamado_status_bling_erro", "erro": str(e)[:300]}
        ) from e
    ch.alterar_status_bling = situacao
    # Commit antes das exclusões: o Bling já mudou, então o snapshot e o
    # histórico ficam certos mesmo que um estorno falhe e o chamado sobreviva.
    await session.commit()
    return res["situacao"]


async def _excluir_lancamentos(
    session: AsyncSession, user: User, escolhidas: list[Devolution], *, chamado_id: UUID
) -> tuple[int, list[ExcluirEstornoOut], list[dict]]:
    """Exclui os lançamentos um a um, com commit por linha (o estorno feito no
    Bling nunca fica sem a exclusão correspondente). Se um estorno falhar, para
    ali: 409/502 com quantos já saíram em `lancamentos_excluidos`."""
    excluidos = 0
    estornos: list[ExcluirEstornoOut] = []
    prejuizos: list[dict] = []
    for dev in escolhidas:
        # Guardados antes: o rollback do estorno que falha expira o objeto.
        dev_id, sku, qty = dev.id, dev.estoque_mov_sku, dev.estoque_mov_qty
        try:
            r = await excluir_lancamento(session, dev, actor_id=user.id)
        except LancadaNoFinanceiroError as e:
            # Lançada por outra pessoa entre a conferência e aqui.
            raise HTTPException(
                409,
                detail={
                    "code": "lancada_no_financeiro",
                    "message": e.message,
                    "lancamentos_excluidos": excluidos,
                },
            ) from e
        except (EstoqueConferindoError, EstornoSemConfirmacaoError) as e:
            raise HTTPException(
                409,
                detail={
                    "code": "estoque_conferindo"
                    if isinstance(e, EstoqueConferindoError)
                    else "estoque_estorno_sem_confirmacao",
                    "lancamentos_excluidos": excluidos,
                },
            ) from e
        except EstornoFalhouError as e:
            logger.warning(
                "chamado_excluir_estorno_falhou",
                chamado_id=str(chamado_id),
                devolution_id=str(dev_id),
                excluidos=excluidos,
            )
            raise HTTPException(
                502,
                detail={
                    "code": "estoque_estorno_falhou",
                    "message": e.message,
                    "lancamentos_excluidos": excluidos,
                },
            ) from e
        excluidos += 1
        prejuizos.extend(r.get("prejuizos") or [])
        if r.get("estoque_estornado"):
            estornos.append(ExcluirEstornoOut(sku=sku, qty=qty, mensagem=r.get("mensagem")))
    return excluidos, estornos, prejuizos


async def _apagar_chamado(session: AsyncSession, user: User, ch: Chamado) -> None:
    """Apaga o chamado (o histórico vai junto). Não commita."""
    await chamado_frete_ml.ao_apagar_chamado(session, ch, _autor(user))
    await session.delete(ch)


# exclude_unset: os prejuízos só aparecem quando há o que dizer (caso 300978).
@router.post(
    "/{chamado_id}/excluir", response_model=ExcluirOut, response_model_exclude_unset=True
)
async def excluir_chamado(
    chamado_id: UUID,
    body: ExcluirIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("chamados", "delete"))],
) -> ExcluirOut:
    """Apaga o chamado e os lançamentos escolhidos. Ordem: valida tudo, troca a
    situação no Bling (se o Bling recusar, nada é apagado), exclui as linhas uma
    a uma com commit por linha (o estorno feito no Bling nunca fica sem a
    exclusão correspondente; se um estorno falhar, para ali e o chamado FICA),
    e só então apaga o chamado.

    Cada linha leva junto o prejuízo automático que o DaVinci criou para ela,
    se ninguém mexeu (mesma regra da lixeira da aba Devoluções — caso 300978);
    a resposta diz quantos saíram e quais ficaram. A situação NÃO é mexida
    aqui além da que a pessoa escolheu."""
    ch = await _get_da_equipe(session, user, chamado_id)
    escolhidas = await _conferir_exclusao(session, user, ch, body.situacao, body.devolucoes)
    situacao_aplicada: str | None = None
    if body.situacao:
        situacao_aplicada = await _trocar_situacao(session, user, ch, body.situacao)
    excluidos, estornos, prejuizos = await _excluir_lancamentos(
        session, user, escolhidas, chamado_id=chamado_id
    )
    pedido_bling = ch.pedido_bling
    await _apagar_chamado(session, user, ch)
    await session.commit()
    logger.info(
        "chamado_excluido",
        id=str(chamado_id),
        pedido_bling=pedido_bling,
        lancamentos_excluidos=excluidos,
        estornos=len(estornos),
        situacao=situacao_aplicada,
        autor=_autor(user),
    )
    out = ExcluirOut(
        ok=True,
        lancamentos_excluidos=excluidos,
        estornos=estornos,
        situacao=situacao_aplicada,
    )
    resumo = devolucao_exclusao.resumo_prejuizos(prejuizos)
    if resumo["prejuizos_apagados"]["qtd"]:
        out.prejuizos_apagados = ExcluirPrejuizosOut(**resumo["prejuizos_apagados"])
    if resumo["prejuizos_mantidos"]:
        out.prejuizos_mantidos = [
            ExcluirPrejuizoMantidoOut(**m) for m in resumo["prejuizos_mantidos"]
        ]
    return out


# ------------------------------------------------------------- excluir vários
# M-564 (06/12/2026, pedido do dono, regra 18): a coluna da lixeira saiu (do Raio-X
# e da conversa) e a aba usa a peça comum de seleção (M-550). A janela junta os
# chamados marcados por pedido — uma linha por pedido, com a nova situação e os
# lançamentos dele; o chamado sem pedido é uma linha só dele, sem situação nem
# lançamentos — e a tela chama esta rota UMA LINHA POR VEZ, no ritmo do Bling.
# Cada chamado da linha passa pelas MESMAS travas da lixeira de hoje antes de
# qualquer efeito; os efeitos de hoje acontecem uma vez por pedido (uma troca de
# situação, cada lançamento uma vez) e só então os chamados saem, juntos. Nada é
# desfeito: se algo é recusado no meio, todos os chamados da linha ficam, com o
# mesmo motivo e os passos que já tinham sido feitos.

_FRASES_EXCLUSAO: dict[str, str] = {
    "chamado_not_found": "Chamado não encontrado (já tinha saído).",
    "chamado_situacao_obrigatoria": "Escolha a nova situação do pedido.",
    "devolucoes_delete_forbidden": "Sem permissão para excluir lançamentos de devolução.",
    "devolucao_fora_do_pedido": (
        "Lançamento escolhido não é deste pedido: feche e abra a janela de novo."
    ),
    "estoque_conferindo": (
        "A entrada no estoque de um desses lançamentos ainda está sendo conferida: "
        "espere até 10 min."
    ),
    "estoque_estorno_sem_confirmacao": (
        'O estorno de um desses lançamentos pode ter saído: confira o extrato e use '
        '"Estorno já saiu" em Devoluções antes de excluir.'
    ),
    "estoque_estorno_falhou": "Não consegui estornar o estoque devolvido.",
    "chamado_sem_pedido_bling": "Linha sem pedido: não há situação para trocar.",
    "chamado_pedido_bling_nao_achado": "Pedido não encontrado no DaVinci.",
    "chamado_status_bling_desconhecido": "Situação desconhecida.",
    "chamado_sem_status_bling": "Escolha a nova situação do pedido.",
    "chamado_sem_integracao_bling": "Sem a integração para trocar a situação.",
    "chamado_status_bling_erro": "A troca de situação do pedido foi recusada.",
}


def _frase_exclusao(e: HTTPException) -> str:
    """A frase da recusa (a mesma da janela de hoje), com o erro de fora quando há."""
    d = e.detail
    if isinstance(d, dict):
        texto = d.get("mensagem") or d.get("message")
        if texto:
            return str(texto)
        frase = _FRASES_EXCLUSAO.get(str(d.get("code") or ""))
        if frase:
            erro = str(d.get("erro") or "").strip()
            return f"{frase} ({erro})" if erro else frase
    return motivo_do_lote(e)


async def _nomes_dos_chamados(session: AsyncSession, ids: list[str]) -> dict[str, str]:
    """"pedido Shopee 2612162AWPSD54 · chamado 2612090DEN4XHYN" — o nome do chamado nas recusas.
    M-1026 (Prévia 180): o nº do pedido NA PLATAFORMA vem primeiro, com o nome da plataforma (o
    Nome do cadastro); sem ele, o nº de hoje ("pedido 294263 · chamado 478705311")."""

    uuids: list[UUID] = []
    for i in ids:
        try:
            uuids.append(UUID(i))
        except ValueError:
            continue
    if not uuids:
        return {}
    rows = await session.execute(
        select(
            Chamado.id,
            Chamado.pedido_bling,
            Chamado.pedido_marketplace,
            Chamado.chamado,
            Chamado.plataforma,
        ).where(Chamado.id.in_(uuids))
    )
    out: dict[str, str] = {}
    for cid, bling, marketplace, protocolo, plataforma in rows.all():
        marketplace = (marketplace or "").strip()
        if marketplace:
            codigo = svc.plataforma_canonica(plataforma)
            nome = nome_da_plataforma(codigo) if codigo else ""
            pedido = f"{nome} {marketplace}".strip()
        else:
            pedido = (bling or "").strip()
        out[str(cid)] = (
            f"{f'pedido {pedido}' if pedido else 'sem pedido'} · "
            f"{f'chamado {protocolo}' if (protocolo or '').strip() else 'chamado sem nº'}"
        )
    return out


def _texto_feito(situacao: str | None, excluidos: int, estornos: list, prejuizos: dict) -> str:
    """O que a exclusão da linha fez (a nota de cada chamado que saiu)."""
    partes: list[str] = []
    if situacao:
        partes.append(f"situação do pedido → {situacao}")
    if excluidos:
        partes.append(
            f"{excluidos} lançamento{'s' if excluidos > 1 else ''} "
            f"removido{'s' if excluidos > 1 else ''}"
        )
    if estornos:
        lista = ", ".join(
            f"{x.sku or '?'} ×{x.qty if x.qty is not None else '?'}" for x in estornos
        )
        partes.append(f"estoque estornado: {lista}")
    apagados = prejuizos["prejuizos_apagados"]
    if apagados["qtd"]:
        n = apagados["qtd"]
        total = f"R$ {apagados['total']:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        partes.append(f"{n} prejuízo{'s' if n > 1 else ''} apagado{'s' if n > 1 else ''} ({total})")
    if prejuizos["prejuizos_mantidos"]:
        n = len(prejuizos["prejuizos_mantidos"])
        partes.append(
            "1 prejuízo ficou na tela Reembolso"
            if n == 1
            else f"{n} prejuízos ficaram na tela Reembolso"
        )
    return " · ".join(partes)


async def _excluir_linha(session: AsyncSession, user: User, body: ExcluirVariosIn) -> dict:
    """Uma linha da janela: os chamados de um pedido (ou um chamado sem pedido),
    a nova situação e os lançamentos marcados. Resultado por chamado."""
    ids = body.ids_texto()
    if len(ids) > LIMITE_LOTE:
        return {
            "excluidos": [],
            "recusados": [{"id": i, "nome": i, "motivo": MOTIVO_LIMITE_LOTE} for i in ids],
            "notas": [],
        }
    if not ids:
        return {"excluidos": [], "recusados": [], "notas": []}
    try:
        nomes = await _nomes_dos_chamados(session, ids)
    except Exception as e:  # noqa: BLE001 — sem os nomes, a recusa mostra o id
        logger.warning("chamados_excluir_varios_nomes", erro=str(e)[:200])
        await session.rollback()
        # O rollback expira a pessoa (permissão e equipe são lidas nela logo abaixo).
        try:
            await session.refresh(user)
        except Exception:  # noqa: BLE001
            logger.warning("chamados_excluir_varios_falha_ao_recarregar")
        nomes = {}

    def todos_recusados(motivo: str) -> dict:
        return {
            "excluidos": [],
            "recusados": [{"id": i, "nome": nomes.get(i) or i, "motivo": motivo} for i in ids],
            "notas": [],
        }

    # 1) As travas de hoje em CADA chamado, antes de qualquer efeito. Um recusado
    # recusa a linha inteira (nada foi feito).
    try:
        chs = [await _get_da_equipe(session, user, id_uuid(i)) for i in ids]
        numeros = {(c.pedido_bling or "").strip() for c in chs}
        if len(numeros) > 1 or (numeros == {""} and len(chs) > 1):
            raise HTTPException(
                422,
                detail={
                    "code": "chamados_de_pedidos_diferentes",
                    "message": "Os chamados não são do mesmo pedido: abra a janela de novo.",
                },
            )
        # Lançamento só sai com a prévia mostrada na janela (a confirmação por
        # item da peça): nunca por padrão.
        if body.devolucoes and not all(body.confirmado(i) for i in ids):
            raise HTTPException(
                422,
                detail={
                    "code": "exclusao_sem_previa",
                    "message": "Os lançamentos só saem com a prévia deste pedido na janela: "
                    "abra a janela de novo.",
                },
            )
        escolhidas: list[Devolution] = []
        for ch in chs:
            escolhidas = await _conferir_exclusao(
                session, user, ch, body.situacao, body.devolucoes, so_do_pedido=True
            )
    except HTTPException as e:
        await session.rollback()
        return todos_recusados(_frase_exclusao(e))

    # 2) Os efeitos de hoje, uma vez por pedido: uma troca de situação e cada
    # lançamento uma vez. O que já foi feito fica (nada é desfeito) e vai junto
    # no motivo de cada chamado que ficou.
    principal = chs[0]
    passos: list[str] = []
    situacao_aplicada: str | None = None
    try:
        if body.situacao:
            situacao_aplicada = await _trocar_situacao(session, user, principal, body.situacao)
            passos.append(f"situação do pedido já trocada para {situacao_aplicada}")
        excluidos, estornos, prejuizos = await _excluir_lancamentos(
            session, user, escolhidas, chamado_id=principal.id
        )
    except HTTPException as e:
        n = e.detail.get("lancamentos_excluidos") if isinstance(e.detail, dict) else None
        if n:
            passos.append(f"{n} lançamento{'s' if n > 1 else ''} já excluído{'s' if n > 1 else ''}")
        await session.rollback()
        motivo = _frase_exclusao(e)
        if passos:
            motivo = f"{motivo} · {' · '.join(passos)}; o chamado ficou"
        return todos_recusados(motivo)
    except Exception as e:  # noqa: BLE001 — erro inesperado depois de mexer: diz o que já foi feito
        logger.warning("chamados_excluir_varios_erro", ids=ids, erro=str(e)[:300])
        await session.rollback()
        if escolhidas:
            passos.append("confira em Devoluções os lançamentos deste pedido")
        motivo = MOTIVO_FALHA_LOTE
        if passos:
            motivo = f"{motivo} · {' · '.join(passos)}; o chamado ficou"
        return todos_recusados(motivo)

    # 3) Os chamados da linha saem juntos (um commit): ou todos, ou nenhum.
    resumo = devolucao_exclusao.resumo_prejuizos(prejuizos)
    try:
        for ch in chs:
            await _apagar_chamado(session, user, ch)
        await session.commit()
    except Exception as e:  # noqa: BLE001
        logger.warning("chamados_excluir_varios_falhou", ids=ids, erro=str(e)[:300])
        await session.rollback()
        motivo = MOTIVO_FALHA_LOTE
        if passos or excluidos:
            feitos = [*passos]
            if excluidos:
                feitos.append(
                    f"{excluidos} lançamento{'s' if excluidos > 1 else ''} "
                    f"já excluído{'s' if excluidos > 1 else ''}"
                )
            motivo = f"{motivo} · {' · '.join(feitos)}; o chamado ficou"
        return todos_recusados(motivo)
    for i in ids:
        logger.info(
            "chamado_excluido",
            id=i,
            pedido_bling=next(iter(numeros)) or None,
            lancamentos_excluidos=excluidos,
            estornos=len(estornos),
            situacao=situacao_aplicada,
            autor=_autor(user),
            junto=len(ids),
        )
    feito = _texto_feito(situacao_aplicada, excluidos, estornos, resumo)
    out: dict = {
        "excluidos": ids,
        "recusados": [],
        "notas": (
            [{"id": i, "nome": nomes.get(i) or i, "motivo": feito} for i in ids] if feito else []
        ),
    }
    if resumo["prejuizos_mantidos"]:
        out["prejuizos_mantidos"] = resumo["prejuizos_mantidos"]
    return out


@router.post("/excluir-varios")
async def excluir_varios_chamados(
    body: ExcluirVariosIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("chamados", "delete"))],
) -> dict:
    """M-564: a exclusão de vários pela peça comum, com a MESMA permissão da
    lixeira de hoje (`chamados.delete`, não só administrador).

    - `so_conferir`: a prévia de hoje de cada chamado marcado (até 1.000), para
      a janela montar as linhas por pedido; só lê (rollback no fim);
    - senão: UMA linha da janela (os chamados de um pedido, ou um chamado sem
      pedido), com `situacao` e `devolucoes`; até 1.000 ids, acima recusa todos
      sem tocar em nada. Resposta da peça: {"excluidos", "recusados", "notas"}
      (+ "prejuizos_mantidos", o aviso de hoje, quando há)."""
    if body.so_conferir:

        async def conferir_um(id_: str) -> dict:
            try:
                ch = await _get_da_equipe(session, user, id_uuid(id_))
                previa = await _previa_exclusao(session, user, ch, so_do_pedido=True)
            except HTTPException as e:
                raise HTTPException(e.status_code, detail={"mensagem": _frase_exclusao(e)}) from e
            return previa.model_dump(mode="json")

        return await conferir_varios(
            body.ids,
            conferir_um,
            nomes=lambda ids: _nomes_dos_chamados(session, ids),
            sessao=session,
        )
    return await _excluir_linha(session, user, body)


@router.post("/{chamado_id}/reler", response_model=ChamadoOut)
async def reler_na_plataforma(
    chamado_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("chamados", "edit"))],
) -> ChamadoOut:
    """Relê o caso na plataforma AGORA (o cron faz isso de hora em hora, no
    minuto :25). Vinicius 22/09: quando a TikTok está com um prazo correndo —
    "sem resposta, a plataforma aprova o reembolso sozinha" — esperar a próxima
    janela é caro. Traz status, arbitragem, o que o comprador escreveu e anexou
    e o que a plataforma espera de nós. Plataforma sem API responde 422.

    Caso aberto NA TELA (22/09, 292592) não tem API pra consultar: o protocolo é
    de tela e a Shopee responde "The return you queried doesn't exist". Aqui
    "Atualizar" passa a significar FURAR A FILA da leitura — o caso vai pro topo
    e o robô o lê no próximo poll, em vez de bater numa porta que não existe."""
    ch = await _get_da_equipe(session, user, chamado_id)
    # 05/11: o caso do suporte da Amazon também não tem API, mesmo aberto à mão.
    if chamados_leitura.e_caso_amazon(ch) or await chamados_leitura.e_caso_de_tela(session, ch):
        cid = ch.id  # antes do commit: ele expira a linha (ver `sync_um`)
        await chamados_leitura.furar_a_fila(session, ch)
        await session.refresh(ch)
        logger.info("chamado_reler_fila_leitura", chamado_id=str(cid), autor=_autor(user))
        return await _one_out(session, ch)
    r = await chamados_devolucao_sync.sync_um(session, ch)
    await session.refresh(ch)
    if (ch.consulta_portal or "").strip() or chamados_leitura.e_devolucao_shopee_da_api(ch):
        # 25/09 (294571/296012): o que só a TELA mostra (consulta do Portal, "Upload
        # Evidence" da 2ª disputa) não vem pela API — o Atualizar também põe o caso
        # na frente da fila do executor de leitura (lê em até 10 min).
        await chamados_leitura.furar_a_fila(session, ch)
        await session.refresh(ch)
    if not r.get("lido") and not (ch.consulta_portal or "").strip():
        raise HTTPException(
            422, detail={"code": r.get("erro") or "chamado_sem_api", "plataforma": r.get("plataforma")}
        )
    return await _one_out(session, ch)


@router.post("/{chamado_id}/revisao", response_model=RevisaoOut)
async def marcar_revisao(
    chamado_id: UUID,
    body: RevisaoIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("chamados", "edit"))],
) -> RevisaoOut:
    """05/11/2026 (Vinicius): coluna Revisão — Conferido e Revisar valem no dia,
    Fixo até a data. A marca vale pro CASO: as linhas abertas irmãs (mesma consulta
    do ML) levam junto, senão ele teria de marcar pedido por pedido. Concluído não
    entra na revisão do dia: 422 `revisao_chamado_concluido`."""
    ch = await _get_da_equipe(session, user, chamado_id)
    if ch.resolvido:
        raise HTTPException(422, detail={"code": "revisao_chamado_concluido"})
    hoje = chamados_revisao.hoje_sp()
    if body.tipo == chamados_revisao.FIXO:
        if body.ate is None or body.ate <= hoje:
            raise HTTPException(422, detail={"code": "revisao_data_invalida"})
        if not body.motivo:
            raise HTTPException(422, detail={"code": "revisao_motivo_vazio"})
    linhas = [ch]
    ids = await _ids_do_caso(session, ch)
    if len(ids) > 1:
        linhas += list(
            (
                await session.execute(
                    select(Chamado)
                    .where(Chamado.id.in_(ids), Chamado.id != ch.id, Chamado.resolvido.is_(False))
                    .order_by(Chamado.created_at)
                )
            ).scalars()
        )
    for linha in linhas:
        session.add(
            chamados_revisao.marcar(
                linha,
                tipo=body.tipo,
                ate=body.ate,
                motivo=body.motivo,
                autor_nome=_autor(user),
                autor_id=user.id,
                hoje=hoje,
            )
        )
    await session.commit()
    for linha in linhas:
        await session.refresh(linha)
    logger.info("chamado_revisao", chamado_id=str(ch.id), tipo=body.tipo, linhas=len(linhas))
    return RevisaoOut(itens=await _to_out(session, linhas))


@router.post("/{chamado_id}/instrucao", response_model=ChamadoOut)
async def instruir_robo(
    chamado_id: UUID,
    body: InstrucaoIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("chamados", "edit"))],
) -> ChamadoOut:
    """19/09 (Vinicius): recado de uma pessoa PRO ROBÔ — "responde que o pacote foi
    entregue dia 12", "desiste desse". Entra no histórico como `instrucao`
    (direcao=sistema, não vai pra plataforma); a linha vira Análise Robô até o
    cérebro ler no `/agent/analisar` e responder (a análise dele consome).
    Vale em qualquer canal e em chamado Encerrado (é o jeito de o robô voltar num
    caso que a plataforma fechou). Em Concluído (resolvido por pessoa) NÃO: a
    pessoa reabre pela aba antes de instruir — 422 `chamado_concluido` (19/09)."""
    ch = await _get_da_equipe(session, user, chamado_id)
    if ch.resolvido:
        raise HTTPException(422, detail={"code": "chamado_concluido"})
    m = svc.nova_mensagem(
        ch,
        texto=body.texto,
        tipo="instrucao",
        direcao="sistema",
        autor_nome=_autor(user),
        autor_id=user.id,
        status="registrada",
    )
    session.add(m)
    chamados_leitura.ligar_consulta_do_texto(ch, body.texto)  # 25/09: link do Portal na instrução
    await session.commit()
    await session.refresh(ch)
    logger.info("chamado_instrucao", chamado_id=str(ch.id), autor=_autor(user))
    return await _one_out(session, ch)


# ============================================================= robô (agent)
# Contrato do robô de chamados (runner de frete + monitor), no padrão do
# executor de NF: X-Agent-Token (mesmo NF_AGENT_TOKEN), router separado e
# incluído ANTES do da aba (senão "/agent/lease" cairia em "/{chamado_id}").
#
#   POST /agent/registrar  robô abriu um chamado → linha na aba + histórico
#   POST /agent/lease      réplicas pendentes (canal robô) → tarefas abrir/responder
#   POST /agent/resultado  robô devolve enviada/falhou (+ protocolo ao abrir)
#   POST /agent/recebida   monitor grava a resposta da plataforma (+ resolvido)
#   POST /agent/anexo      robô guarda um print (evidência) no histórico
#   GET  /agent/anexos/{id} robô baixa a foto da réplica pra anexar no ML

agent_router = APIRouter(prefix="/api/chamados/agent", tags=["chamados"])

AUTOR_ROBO = "robô"
AUTOR_MONITOR = "monitor"
# Tarefa leased há mais tempo que isso volta pra fila (robô morreu no meio).
_LEASE_STALE = timedelta(minutes=30)
# Quantas aberturas as filas de só olhar (`abrir-ml/fila` e `abrir-loja/fila`) mostram. Eram 20,
# da mais velha pra mais nova: com 41 na do ML (18/12/2026), o gerente não via as 21 mais novas,
# nem conseguia pegar uma delas (a ferramenta dele procura a abertura nesta lista).
_FILA_DE_OLHAR = 200


async def _require_agent_token(
    x_agent_token: Annotated[str | None, Header(alias="X-Agent-Token")] = None,
) -> None:
    expected = get_settings().nf_agent_token
    if not expected or not x_agent_token or not secrets.compare_digest(x_agent_token, expected):
        raise HTTPException(401, detail={"code": "chamados_agent_unauthorized"})


_agent_dep = [Depends(_require_agent_token)]


@dataclass(frozen=True)
class _Cerebro:
    """Quem chama as rotas do cérebro. `row` = cérebro cadastrado com senha
    própria (Hermes, 24/09); `None` = o token antigo (NF), que é o cérebro do
    Eduardo. `substituido` = token antigo depois que um cadastrado virou
    `exclusivo` — ele para de ver e de decidir, sem erro do lado dele."""

    row: ChamadoCerebro | None
    substituido: bool = False

    @property
    def nome(self) -> str | None:
        return self.row.nome if self.row is not None else None


# last_used_at / legado_ignorado_at: grava no máximo 1×/min (o cérebro chama a cada rodada)
_CEREBRO_CARIMBO = timedelta(minutes=1)


async def _cerebro(
    session: Annotated[AsyncSession, Depends(get_session)],
    x_agent_token: Annotated[str | None, Header(alias="X-Agent-Token")] = None,
) -> _Cerebro:
    token = (x_agent_token or "").strip()
    if not token:
        raise HTTPException(401, detail={"code": "chamados_agent_unauthorized"})
    agora = datetime.now(UTC)
    legado = get_settings().nf_agent_token
    if legado and secrets.compare_digest(token, legado):
        dono = (
            await session.execute(
                select(ChamadoCerebro)
                .where(ChamadoCerebro.exclusivo.is_(True), ChamadoCerebro.revoked_at.is_(None))
                .limit(1)
            )
        ).scalar_one_or_none()
        if dono is not None and (
            dono.legado_ignorado_at is None or dono.legado_ignorado_at < agora - _CEREBRO_CARIMBO
        ):
            dono.legado_ignorado_at = agora
            await session.commit()
        return _Cerebro(row=None, substituido=dono is not None)
    row = (
        await session.execute(
            select(ChamadoCerebro).where(
                ChamadoCerebro.token_hash == hashlib.sha256(token.encode()).hexdigest(),
                ChamadoCerebro.revoked_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(401, detail={"code": "chamados_agent_unauthorized"})
    if row.last_used_at is None or row.last_used_at < agora - _CEREBRO_CARIMBO:
        row.last_used_at = agora
        await session.commit()
    return _Cerebro(row=row)


async def _agente_ou_cerebro(
    session: Annotated[AsyncSession, Depends(get_session)],
    x_agent_token: Annotated[str | None, Header(alias="X-Agent-Token")] = None,
) -> None:
    """Anexos do chamado (baixar e guardar print): o robô do Eduardo (token
    antigo) e, desde 25/09, a IA de Chamado cadastrada — ela escolhe as fotos
    que sobem no "Upload Evidence" da Shopee e guarda o print do envio. Sem o
    carimbo de `legado_ignorado_at` do `_cerebro`: mexer em anexo não é decidir."""
    token = (x_agent_token or "").strip()
    legado = get_settings().nf_agent_token
    if token and legado and secrets.compare_digest(token, legado):
        return
    if token:
        cadastrado = (
            await session.execute(
                select(ChamadoCerebro.id).where(
                    ChamadoCerebro.token_hash == hashlib.sha256(token.encode()).hexdigest(),
                    ChamadoCerebro.revoked_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if cadastrado is not None:
            return
        # 30/09: as mãos do ML (Mac Santiago) anexam a foto da réplica na consulta
        maos = (
            await session.execute(
                select(ChamadoLeitor.id).where(
                    ChamadoLeitor.token_hash == hashlib.sha256(token.encode()).hexdigest(),
                    ChamadoLeitor.responde_ml.is_(True),
                    ChamadoLeitor.revoked_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if maos is not None:
            return
    raise HTTPException(401, detail={"code": "chamados_agent_unauthorized"})


def _so_cadastrado(cerebro: _Cerebro) -> ChamadoCerebro:
    if cerebro.row is None:
        raise HTTPException(403, detail={"code": "cerebro_sem_cadastro"})
    return cerebro.row


async def _chamado_aberto(session: AsyncSession, pedido_bling: str, origem: str) -> Chamado | None:
    return (
        await session.execute(
            select(Chamado)
            .where(
                Chamado.pedido_bling == pedido_bling,
                Chamado.origem == origem,
                Chamado.resolvido.is_(False),
            )
            .order_by(Chamado.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


@agent_router.post("/registrar", response_model=AgentRegistrarOut, dependencies=_agent_dep)
async def agent_registrar(
    body: AgentRegistrarIn,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> AgentRegistrarOut:
    """Robô abriu (ou tentou abrir) um chamado: cria/atualiza a linha (canal
    robô) e grava a mensagem de abertura no histórico com o status do envio.
    Reenviar o mesmo pedido não duplica: atualiza protocolo/URL da linha aberta."""
    ch = await _chamado_aberto(session, body.pedido_bling, body.origem)
    criado = ch is None
    if ch is None:
        ch = Chamado(
            pedido_bling=body.pedido_bling,
            pedido_marketplace=body.pedido_marketplace,
            plataforma=body.plataforma,
            conta=body.conta,
            origem=body.origem,
            origem_ref=body.origem_ref,
            canal="robo",
            observacao=body.observacao,
            # Data do chamado = HOJE (quando o robô abriu). Antes ficava vazia e
            # `preencher_do_pedido` punha a data da VENDA (08/09: chamado novo da
            # Marquezini com data 10/08 afundava na lista, ordenada por data —
            # "só não gravou no davinci em chamados").
            data=datetime.now(svc.SAO_PAULO).date(),
        )
        await svc.preencher_do_pedido(session, ch)
        if ch.alterar_status_bling is None:
            ch.alterar_status_bling = svc.STATUS_ABERTURA_POR_ORIGEM.get(ch.origem)
        session.add(ch)
        await session.flush()
        session.add(
            svc.registrar_sistema(ch, f"Chamado registrado pelo {AUTOR_ROBO} (origem {ch.origem})")
        )
    if body.chamado:
        ch.chamado = body.chamado
        # Quem registra aqui é o robô, e ele só tem protocolo porque abriu na tela.
        ch.chamado_de_tela = True
    if body.chamado_url:
        ch.chamado_url = body.chamado_url
    if body.observacao and not criado:
        ch.observacao = body.observacao
    msg = None
    if body.mensagem:
        msg = svc.nova_mensagem(
            ch,
            texto=body.mensagem,
            tipo="abertura",
            autor_nome=AUTOR_ROBO,
            status=body.status_envio,
        )
        msg.canal = "robo"
        msg.erro = body.erro
        if body.status_envio == "enviada":
            msg.enviada_at = datetime.now(UTC)
        session.add(msg)
        await session.flush()
    await session.commit()
    logger.info(
        "chamado_agent_registrar",
        chamado_id=str(ch.id),
        pedido=ch.pedido_bling,
        criado=criado,
        protocolo=ch.chamado,
    )
    return AgentRegistrarOut(chamado_id=ch.id, mensagem_id=msg.id if msg else None, criado=criado)


@agent_router.post("/historico", response_model=AgentHistoricoOut, dependencies=_agent_dep)
async def agent_historico(
    body: AgentHistoricoIn,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> AgentHistoricoOut:
    """Leitor da página do caso guarda a conversa COMPLETA (falas desde a abertura na
    plataforma) numa mensagem só por chamado, atualizada quando muda. É contexto pra
    quem analisa na aba — não é resposta nova: `direcao=sistema`, então o cérebro,
    a fila de envio e a deduplicação dos leitores não enxergam."""
    ch: Chamado | None = None
    if body.chamado_id:
        ch = await _get(session, body.chamado_id)
    elif body.chamado:
        q = select(Chamado).where(Chamado.chamado == body.chamado)
        if body.pedido_bling:
            q = q.where(Chamado.pedido_bling == body.pedido_bling)
        ch = (
            await session.execute(q.order_by(Chamado.created_at.desc()).limit(1))
        ).scalar_one_or_none()
    if ch is None:
        raise HTTPException(404, detail={"code": "chamado_not_found"})
    texto = limpar_html(body.texto.strip())
    m = (
        await session.execute(
            select(ChamadoMensagem)
            .where(
                ChamadoMensagem.chamado_id == ch.id,
                ChamadoMensagem.tipo == TIPO_HISTORICO,
                # M-822: as falas da loja copiadas do Atendimento também são `historico`
                # (enviadas); a página inteira do caso é só a de sistema.
                ChamadoMensagem.direcao == "sistema",
            )
            .order_by(ChamadoMensagem.created_at)
            .limit(1)
        )
    ).scalar_one_or_none()
    if m is not None:
        if (m.texto or "").strip() == texto:
            return AgentHistoricoOut(chamado_id=ch.id, mensagem_id=m.id, alterado=False)
        m.texto = texto
    else:
        m = svc.nova_mensagem(
            ch, texto=texto, tipo=TIPO_HISTORICO, direcao="sistema",
            autor_nome="página do caso", status="registrada",
        )
        session.add(m)
    await session.commit()
    await session.refresh(m)
    return AgentHistoricoOut(chamado_id=ch.id, mensagem_id=m.id, alterado=True)


@agent_router.post("/pagamento-ml", response_model=AgentPagamentoMlOut)
async def agent_pagamento_ml(
    body: AgentPagamentoMlIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    _quem: Annotated[_Cerebro, Depends(_cerebro)],
) -> AgentPagamentoMlOut:
    """15/09 (Eduardo: "sim dá para fazer"): pagamento da venda de cada pedido na API
    do ML — aprovação, liberação pra loja, estorno (e QUEM pagou o estorno) e envio.
    O agente usa pra responder com fato e pra encerrar sem prejuízo quando o ML
    cobriu o comprador e o valor ficou com a loja (482061374 / 285250)."""
    from app.services.chamados_pagamento_ml import pagamento_da_venda

    clientes: dict = {}
    itens: list[AgentPagamentoMlItem] = []
    for pedido in dict.fromkeys(p.strip() for p in body.pedidos_bling if p and p.strip()):
        try:
            itens.append(AgentPagamentoMlItem(**(await pagamento_da_venda(session, pedido, clientes))))
        except Exception as exc:  # noqa: BLE001 — um pedido com erro não derruba o lote
            itens.append(AgentPagamentoMlItem(pedido_bling=pedido, ok=False, erro=f"{type(exc).__name__}: {str(exc)[:160]}"))
    await session.commit()  # tokens do ML renovados durante as consultas
    return AgentPagamentoMlOut(pedidos=itens)


@agent_router.post("/shopee-prova")
async def agent_shopee_prova(
    body: AgentShopeeProvaIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    quem: Annotated[_Cerebro, Depends(_cerebro)],
) -> dict:
    """25/09 (296012): a Shopee reabriu a disputa pelo chat e pede evidência
    ("Upload Evidence"), mas o sync só manda prova com `seller_proof` PENDING.
    `consultar` mostra o que a API diz da disputa/prova; `enviar` manda as fotos
    da devolução + o texto pelo upload_proof e registra no histórico."""
    from app.services import chamados_devolucao_sync as sync

    ia = _so_cadastrado(quem)
    ch = await session.get(Chamado, body.chamado_id)
    if ch is None:
        raise HTTPException(404, detail={"code": "chamado_nao_encontrado"})
    if sync.cd.plataforma_de(ch.plataforma) != sync.cd.PLAT_SHOPEE:
        raise HTTPException(409, detail={"code": "chamado_nao_e_shopee"})
    try:
        out = await sync.prova_shopee_agente(
            session, ch, enviar=body.acao == "enviar", texto=body.texto, autor=ia.nome
        )
    except svc.ChamadoError as e:
        raise HTTPException(409, detail={"code": str(e)}) from e
    await session.commit()
    return out


def _condicoes_da_fila(agora: datetime) -> list:
    """O que é tarefa do robô: réplica/abertura nossa de canal robô ainda na fila
    (ou presa em `enviando` há mais de 30 min), de chamado não resolvido."""
    return [
        ChamadoMensagem.canal == "robo",
        ChamadoMensagem.direcao == "enviada",
        Chamado.resolvido.is_(False),
        or_(
            ChamadoMensagem.status == "pendente",
            (ChamadoMensagem.status == "enviando")
            & (ChamadoMensagem.updated_at < agora - _LEASE_STALE),
        ),
        # 21/09: ABERTURA de chamado já Encerrado (ex. motivo trocado e outro
        # chamado aberto no lugar) não volta pro robô — nem presa em `enviando`.
        # Réplica e instrução em Encerrado continuam saindo (é o jeito de o robô
        # voltar num caso).
        or_(ChamadoMensagem.tipo != "abertura", svc.NAO_ENCERRADO_SQL),
    ]


_SEM_PROTOCOLO = or_(Chamado.chamado.is_(None), func.trim(Chamado.chamado) == "")


async def _maos_do_ml_ativas(session: AsyncSession) -> bool:
    """30/09: o Mac Santiago tem as mãos do ML (senha com `responde_ml`)?"""
    return (
        await session.execute(
            select(ChamadoLeitor.id)
            .where(ChamadoLeitor.responde_ml.is_(True), ChamadoLeitor.revoked_at.is_(None))
            .limit(1)
        )
    ).scalar_one_or_none() is not None


async def _ia_abre_ml(session: AsyncSession) -> bool:
    """30/09 (passo 4): a IA de Chamado abre as consultas do ML (Fale conosco)?"""
    return (
        await session.execute(
            select(ChamadoCerebro.id)
            .where(ChamadoCerebro.abre_ml.is_(True), ChamadoCerebro.revoked_at.is_(None))
            .limit(1)
        )
    ).scalar_one_or_none() is not None


def _plataforma_ml_sql():
    return func.lower(func.trim(func.coalesce(Chamado.plataforma, ""))).in_(_PLATAFORMA_ML)


# 02/10 (296985): a abertura falhou no robô do Eduardo e o Cairo mandou o texto de
# novo pelo "Enfileirar pro robô" — isso grava RÉPLICA. Sem consulta aberta, a
# réplica manual É a abertura (o lease antigo também entregava como "abrir");
# sem ela aqui, ninguém pegava: a IA só via "abertura" e o Eduardo já não recebe ML.
_TIPOS_ABERTURA_ML = ("abertura", "replica")


def _condicoes_abrir_ml(agora: datetime) -> list:
    """Abertura de chamado do ML ainda sem consulta, na fila do robô (canal robô)."""
    return [
        *_condicoes_da_fila(agora),
        _SEM_PROTOCOLO,
        ChamadoMensagem.tipo.in_(_TIPOS_ABERTURA_ML),
        _plataforma_ml_sql(),
    ]


async def _entregar(
    session: AsyncSession, conds: list, limite: int, *, marcar: bool = True
) -> list[AgentTarefaOut]:
    """As tarefas que casam com `conds`, da mais velha pra mais nova. `marcar`:
    passa pra `enviando` (o robô vai postar); sem marcar é só olhar (modo seco).

    Marcando, trava as mensagens e PULA as travadas (26/10, caso 300978): a
    lixeira da aba Devoluções pode estar apagando o chamado automático agora —
    sem isso o lease marcava uma mensagem que sumia e respondia 500 ao robô."""
    q = (
        select(ChamadoMensagem, Chamado)
        .join(Chamado, Chamado.id == ChamadoMensagem.chamado_id)
        .options(selectinload(ChamadoMensagem.anexos))
        .where(*conds)
        .order_by(ChamadoMensagem.created_at)
        .limit(limite)
    )
    if marcar:
        q = q.with_for_update(skip_locked=True, of=ChamadoMensagem)
    rows = (await session.execute(q)).all()
    tarefas: list[AgentTarefaOut] = []
    if not rows:
        return tarefas
    anexos_auto = {}
    for a in (
        await session.execute(
            select(ChamadoAnexo).where(
                ChamadoAnexo.chamado_id.in_([c.id for _, c in rows]),
                ChamadoAnexo.mensagem_id.is_(None),
            )
        )
    ).scalars():
        anexos_auto.setdefault(a.chamado_id, []).append(a.id)
    for m, c in rows:
        if marcar:
            m.status = "enviando"
        anexos = [a.id for a in (m.anexos or [])]
        if m.tipo == "replica_auto":
            anexos += anexos_auto.get(c.id, [])
        tarefas.append(
            AgentTarefaOut(
                tipo="responder" if (c.chamado or "").strip() else "abrir",
                mensagem_id=m.id,
                chamado_id=c.id,
                pedido_bling=c.pedido_bling,
                pedido_marketplace=c.pedido_marketplace,
                conta=c.conta,
                plataforma=c.plataforma,
                chamado=c.chamado,
                chamado_url=c.chamado_url,
                texto=limpar_html(m.texto),
                anexos=anexos,
                criada_em=m.created_at,
            )
        )
    if marcar:
        await session.commit()
        logger.info("chamado_agent_lease", tarefas=len(tarefas))
    return tarefas


@agent_router.post("/lease", response_model=AgentLeaseOut, dependencies=_agent_dep)
async def agent_lease(
    body: AgentLeaseIn,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> AgentLeaseOut:
    """Entrega ao robô as réplicas pendentes de canal robô (manuais e
    automáticas) e marca-as `enviando`. Tarefa presa em `enviando` há mais de
    30 min volta pra fila. Chamado resolvido não gera tarefa."""
    conds = _condicoes_da_fila(datetime.now(UTC))
    if body.tipo == "abrir":
        conds.append(_SEM_PROTOCOLO)
    elif body.tipo == "responder":
        conds.append(~_SEM_PROTOCOLO)
    # Plataforma: TikTok/Shopee (regra da aba Status → robô abre no Seller
    # Center) só saem pra quem pede por elas; o consumidor padrão (robô do
    # formulário do ML) nunca as recebe — senão tentaria abrir no lugar errado.
    plat_col = func.lower(func.trim(func.coalesce(Chamado.plataforma, "")))
    plat = (body.plataforma or "").strip().lower()
    if plat == "ml":
        conds.append(plat_col.in_(_PLATAFORMA_ML))
    elif plat:
        aceitas = _PLATAFORMAS_SELLER_CENTER.get(plat, (plat,))
        conds.append(plat_col.in_(aceitas))
    else:
        conds.append(plat_col.not_in(_PLATAFORMAS_SO_COM_PEDIDO))
    # 30/09 (298394): com as mãos do ML no Mac Santiago, a resposta numa consulta
    # do ML é SÓ dele (`/agent/leitor/responder/*`) — este token (o do Eduardo)
    # não recebe mais, senão os dois postariam a mesma réplica.
    if await _maos_do_ml_ativas(session):
        conds.append(~and_(~_SEM_PROTOCOLO, chamados_leitura.consulta_ml_sql()))
    # 30/09 (passo 4): com a IA de Chamado abrindo no ML (Fale conosco), a
    # abertura do ML sem consulta também não sai mais pra este token.
    if await _ia_abre_ml(session):
        conds.append(~and_(_SEM_PROTOCOLO, _plataforma_ml_sql()))
    return AgentLeaseOut(tarefas=await _entregar(session, conds, body.limite))


@agent_router.post("/leitura", response_model=AgentLeituraOut, dependencies=_agent_dep)
async def agent_leitura(
    body: AgentLeituraIn,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> AgentLeituraOut:
    """Casos que o robô deve RELER na tela da plataforma (Vinicius 22/09, 292592).

    Fila separada do `/lease` de propósito: no lease vale o invariante "tudo que
    ele te dá, você POSTA" (toda tarefa carrega uma fala nossa). Leitura não posta
    nada, e misturar as duas obrigaria a afrouxar `mensagem_id`/`texto` — um robô
    que implementasse errado escreveria um texto vazio na conversa com o cliente.
    Aqui não existe `texto` pra postar por engano.

    O caso sai da fila por 3 h (24 h se está frio) assim que é entregue; robô que
    morre no meio não trava nada — o claim vence em 30 min. Depois de ler, o robô
    é OBRIGADO a chamar `/leitura/resultado`, mesmo sem novidade."""
    casos = await chamados_leitura.fila(
        session,
        plataformas=body.plataformas,
        limite=body.limite,
        conta=body.conta,
    )
    return AgentLeituraOut(
        casos=[
            AgentCasoLeituraOut(
                chamado_id=c.id,
                chamado=(c.chamado or "").strip(),
                chamado_url=(c.chamado_url or "").strip() or None,
                pedido_bling=c.pedido_bling,
                pedido_marketplace=c.pedido_marketplace,
                conta=c.conta,
                plataforma=c.plataforma,
                leitura_robo_at=c.leitura_robo_at,
            )
            for c in casos
        ]
    )


@agent_router.post(
    "/leitura/resultado", response_model=AgentLeituraResultadoOut, dependencies=_agent_dep
)
async def agent_leitura_resultado(
    body: AgentLeituraResultadoIn,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> AgentLeituraResultadoOut:
    """O que o robô leu na página do caso.

    `falas[]` CONTA como resposta da plataforma (mexe na coluna "Últ. resposta" e
    no Status da aba, com a hora que a TELA mostra); `historico` é só contexto.
    Duas travas no servidor deixam a regra do robô ser "na dúvida, mande": fala
    igual a uma NOSSA é descartada como eco, e fala repetida não entra de novo.
    `ok: false` não grava nada e abre ocorrência na Ouvidoria — leitura que parou
    de funcionar tem que ser vista."""
    ch = await _get(session, body.chamado_id)
    r = await chamados_leitura.registrar(
        session,
        ch,
        ok=body.ok,
        erro=body.erro,
        falas=[
            chamados_leitura.FalaLida(
                texto=f.texto, quando=f.quando, autor=f.autor, so_dia=f.so_dia
            )
            for f in body.falas
        ],
        historico=body.historico,
        encerrado=body.encerrado,
    )
    return AgentLeituraResultadoOut(
        chamado_id=ch.id,
        falas_novas=r.falas_novas,
        ecos=r.ecos,
        duplicadas=r.duplicadas,
        historico_alterado=r.historico_alterado,
        encerrado=r.encerrado,
        proxima_leitura_at=await chamados_leitura.proxima_leitura(session, ch, ok=body.ok),
    )


# ---- executor de leitura de chamado (24/09, 296012) --------------------------
# A recusa escrita da Shopee só existe no Seller Center ("Histórico da
# Solicitação"); a API diz só "aguardando análise". Um executor no Mac Santiago
# abre a devolução pelo AdsPower e devolve o que leu. Senha PRÓPRIA
# (`chamados_leitores`): com o NF_AGENT_TOKEN ele poderia postar na conversa com
# o cliente; com esta, só pede a lista e devolve a leitura.


async def _leitor(
    session: Annotated[AsyncSession, Depends(get_session)],
    x_agent_token: Annotated[str | None, Header(alias="X-Agent-Token")] = None,
) -> ChamadoLeitor:
    token = (x_agent_token or "").strip()
    row = None
    if token:
        row = (
            await session.execute(
                select(ChamadoLeitor).where(
                    ChamadoLeitor.token_hash == hashlib.sha256(token.encode()).hexdigest(),
                    ChamadoLeitor.revoked_at.is_(None),
                )
            )
        ).scalar_one_or_none()
    if row is None:
        raise HTTPException(401, detail={"code": "chamados_leitor_unauthorized"})
    agora = datetime.now(UTC)
    if row.last_used_at is None or row.last_used_at < agora - _CEREBRO_CARIMBO:
        row.last_used_at = agora
        await session.commit()
    return row


@agent_router.post("/leitor/fila", response_model=AgentLeituraOut)
async def agent_leitor_fila(
    body: AgentLeitorFilaIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    _quem: Annotated[ChamadoLeitor, Depends(_leitor)],
) -> AgentLeituraOut:
    """Devoluções da Shopee contestadas pela API pra reler na tela. `chamado` = nº
    da solicitação; o robô busca pelo `pedido_marketplace`. Mesma cadência e claim
    do `/agent/leitura` (3 h / 24 h frio / claim 30 min); `espiar` não marca."""
    casos = await chamados_leitura.fila_devolucao_shopee(
        session,
        limite=body.limite,
        contas=body.contas,
        espiar=body.espiar,
        portal=body.portal,
        consultas=body.consultas,
        ml_lojas=body.ml_lojas,
        amazon_lojas=body.amazon_lojas,
    )
    out: list[AgentCasoLeituraOut] = []
    for c in casos:
        # 11/11/2026 (297650): chamado do ML com consulta ligada vai como a própria
        # consulta (`chamado` = nº da consulta): o executor só sabe ler a página dela.
        ml = chamados_leitura.le_consulta_ml(c)
        if ml or chamados_leitura.e_caso_amazon(c):
            out.append(
                AgentCasoLeituraOut(
                    chamado_id=c.id,
                    chamado=(
                        chamados_leitura.numero_da_consulta_ml(c)
                        if ml
                        else (c.chamado or "").strip()
                    ),
                    chamado_url=(
                        chamados_leitura.url_da_consulta_ml(c)
                        if ml
                        else chamados_leitura.url_do_caso_amazon(c)
                    ),
                    pedido_bling=c.pedido_bling,
                    pedido_marketplace=(c.pedido_marketplace or "").strip() or None,
                    conta=c.conta,
                    plataforma=c.plataforma,
                    leitura_robo_at=c.leitura_robo_at,
                    tipo="ml_consulta" if ml else "amazon_caso",
                )
            )
            continue
        de_tela = chamados_leitura.e_portal_shopee(c)
        if body.consultas:
            tipo = chamados_leitura.tipo_de_leitura(c)
        else:  # executor que só conhece devolução/portal-de-tela (v1.1)
            tipo = "portal" if de_tela else "devolucao"
        consulta = chamados_leitura.consulta_do_portal(c) if tipo != "devolucao" else None
        out.append(
            AgentCasoLeituraOut(
                chamado_id=c.id,
                chamado=(c.chamado or "").strip(),
                chamado_url=(
                    chamados_leitura.url_do_portal(c)
                    if de_tela
                    else (c.chamado_url or "").strip() or None
                ),
                pedido_bling=c.pedido_bling,
                pedido_marketplace=(c.pedido_marketplace or "").strip() or None,
                conta=c.conta,
                plataforma=c.plataforma,
                leitura_robo_at=c.leitura_robo_at,
                tipo=tipo,
                consulta_portal=consulta,
                consulta_url=chamados_leitura.url_do_portal(c) if consulta else None,
            )
        )
    return AgentLeituraOut(casos=out)


@agent_router.post("/leitor/resultado", response_model=AgentLeituraResultadoOut)
async def agent_leitor_resultado(
    body: AgentLeituraResultadoIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    _quem: Annotated[ChamadoLeitor, Depends(_leitor)],
) -> AgentLeituraResultadoOut:
    """O que o executor leu — mesmas regras do `/agent/leitura/resultado` (falas
    com a hora da tela, eco e repetida descartados, `ok: false` vira ocorrência).
    Só aceita chamado do tipo que a fila dele entrega."""
    ch = await _get(session, body.chamado_id)
    if not (
        chamados_leitura.e_devolucao_shopee_da_api(ch)
        or chamados_leitura.consulta_do_portal(ch) is not None
        or chamados_leitura.le_consulta_ml(ch)
        or chamados_leitura.e_caso_amazon(ch)
    ):
        raise HTTPException(409, detail={"code": "chamado_fora_do_leitor"})
    r = await chamados_leitura.registrar(
        session,
        ch,
        ok=body.ok,
        erro=body.erro,
        falas=[
            chamados_leitura.FalaLida(
                texto=f.texto, quando=f.quando, autor=f.autor, so_dia=f.so_dia
            )
            for f in body.falas
        ],
        historico=body.historico,
        encerrado=body.encerrado,
        pendencias=body.pendencias,
    )
    return AgentLeituraResultadoOut(
        chamado_id=ch.id,
        falas_novas=r.falas_novas,
        ecos=r.ecos,
        duplicadas=r.duplicadas,
        historico_alterado=r.historico_alterado,
        encerrado=r.encerrado,
        pendencias_novas=r.pendencias_novas,
        proxima_leitura_at=await chamados_leitura.proxima_leitura(session, ch, ok=body.ok),
    )


# ------------------------------------------------ mãos do ML (Mac Santiago, 30/09)
# 298394: a réplica do Cairo ficou "pendente" desde 29/09 — ninguém pedia a fila
# "responder" do ML (o robô do Eduardo respondia pelo e-mail do Tuta e parou ~24/09).
# Agora quem responde é o executor do Mac Santiago, na página da consulta
# ("Retomar consulta" › "Digite uma mensagem" › Enviar), com a senha da linha de
# `chamados_leitores` que tem `responde_ml` — a senha de leitura segue só lendo.


async def _maos_ml(
    leitor: Annotated[ChamadoLeitor, Depends(_leitor)],
) -> ChamadoLeitor:
    if not leitor.responde_ml:
        raise HTTPException(403, detail={"code": "chamados_leitor_sem_maos"})
    return leitor


@agent_router.post("/leitor/responder/fila", response_model=AgentLeaseOut)
async def agent_maos_ml_fila(
    body: AgentMaosMlFilaIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    _quem: Annotated[ChamadoLeitor, Depends(_maos_ml)],
) -> AgentLeaseOut:
    """Réplicas nossas pra postar numa consulta do formulário de ajuda do ML (as
    mesmas regras do `/agent/lease`: canal robô, pendente ou presa há 30 min,
    chamado não resolvido). `espiar` = modo seco: devolve sem marcar `enviando`."""
    conds = [
        *_condicoes_da_fila(datetime.now(UTC)),
        ~_SEM_PROTOCOLO,
        ChamadoMensagem.tipo != "abertura",
        chamados_leitura.consulta_ml_sql(),
    ]
    return AgentLeaseOut(
        tarefas=await _entregar(session, conds, body.limite, marcar=not body.espiar)
    )


@agent_router.post("/leitor/responder/resultado", response_model=ChamadoMensagemOut)
async def agent_maos_ml_resultado(
    body: AgentResultadoIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    _quem: Annotated[ChamadoLeitor, Depends(_maos_ml)],
) -> ChamadoMensagemOut:
    """Enviada/falhou da réplica — mesmas regras do `/agent/resultado` (falha
    volta pra fila até `MAX_TENTATIVAS_ROBO`). Enviada: a consulta vai pro topo da
    fila de leitura, e a conversa com a nossa fala entra no histórico na mesma
    passada do robô (é a prova de que saiu)."""
    m = (
        await session.execute(
            select(ChamadoMensagem)
            .options(selectinload(ChamadoMensagem.anexos))
            .where(ChamadoMensagem.id == body.mensagem_id)
        )
    ).scalar_one_or_none()
    if m is None:
        raise HTTPException(404, detail={"code": "chamado_mensagem_not_found"})
    ch = await _get(session, m.chamado_id)
    if not (
        chamados_leitura.e_consulta_ml(ch)
        and (m.canal or "") == "robo"
        and m.direcao == "enviada"
        and m.tipo != "abertura"
    ):
        raise HTTPException(409, detail={"code": "chamado_fora_das_maos"})
    if body.ok:
        ch.leitura_robo_at = None
        ch.leitura_robo_claim_at = None
    return await agent_resultado(body, session)


# --------------------------------- IA de Chamado abre a consulta do ML (30/09)
# Passo 4 da saída do Eduardo: o chamado do ML sem mediação aberta e sem devolução
# pra revisar ia pro robô dele, que abria num formulário de ajuda. Agora a IA de
# Chamado (Mac Santiago) abre pelo Fale conosco — assistente › atendente › E-mail
# › formulário. É conversa: uma tarefa por vez, pega (`enviando`) antes de ir pra
# tela, e devolve o nº da consulta. Com `abre_ml` desligado ela só OLHA a fila
# (teste); pegar e devolver exigem `abre_ml`, que também tira a fila do Eduardo.


def _so_quem_abre_ml(cerebro: _Cerebro) -> ChamadoCerebro:
    row = _so_cadastrado(cerebro)
    if not row.abre_ml:
        raise HTTPException(409, detail={"code": "ia_nao_abre_ml"})
    return row


@agent_router.post("/abrir-ml/fila", response_model=AgentLeaseOut)
async def agent_abrir_ml_fila(
    session: Annotated[AsyncSession, Depends(get_session)],
    cerebro: Annotated[_Cerebro, Depends(_cerebro)],
) -> AgentLeaseOut:
    """Aberturas do ML esperando consulta (só olha — não marca nada)."""
    _so_cadastrado(cerebro)
    conds = _condicoes_abrir_ml(datetime.now(UTC))
    return AgentLeaseOut(tarefas=await _entregar(session, conds, _FILA_DE_OLHAR, marcar=False))


@agent_router.post("/abrir-ml/pegar", response_model=AgentTarefaOut)
async def agent_abrir_ml_pegar(
    body: AgentAbrirMlIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    cerebro: Annotated[_Cerebro, Depends(_cerebro)],
) -> AgentTarefaOut:
    """A IA vai abrir ESTA no Fale conosco: marca `enviando` (ninguém mais pega;
    se ela sumir, volta pra fila em 30 min). 409 se já não está na fila."""
    _so_quem_abre_ml(cerebro)
    achada = (
        await session.execute(
            select(ChamadoMensagem.id)
            .join(Chamado, Chamado.id == ChamadoMensagem.chamado_id)
            .where(ChamadoMensagem.id == body.mensagem_id, *_condicoes_abrir_ml(datetime.now(UTC)))
            .with_for_update(of=ChamadoMensagem)
        )
    ).scalar_one_or_none()
    if achada is None:
        raise HTTPException(409, detail={"code": "abertura_fora_da_fila"})
    (t,) = await _entregar(
        session, [ChamadoMensagem.id == body.mensagem_id], 1, marcar=True
    )
    return t


# Nota do robô/IA quando a tarefa não sai (ver `agent_resultado`).
ERRO_ROBO_MAX = 2000


async def _ligar_protocolo(
    session: AsyncSession,
    ch: Chamado,
    numero: str,
    url: str | None,
    *,
    de_tela: bool,
    nota: str,
) -> None:
    """O nº que o robô/IA trouxe da tela vira o protocolo do chamado sem nº e volta
    pra linha de onde o chamado nasceu (Logística, Reembolso de frete). `de_tela`:
    22/09 — tira o caso da varredura por API (que não conhece protocolo de tela) e o
    põe na fila de leitura do robô (`chamados.CASO_DE_TELA_SQL`); só pra número que
    o robô de leitura sabe abrir (consulta do ML, Portal da Shopee)."""
    ch.chamado = numero
    ch.chamado_url = url or ch.chamado_url
    if de_tela:
        ch.chamado_de_tela = True
    session.add(svc.registrar_sistema(ch, nota))
    # Chamado que a Logística encaminhou ao robô do formulário: o
    # protocolo volta pra linha da Logística (deixa de ser pendência lá).
    if ch.origem == "logistica" and ch.origem_ref:
        try:
            lrow = await session.get(Logistica, UUID(str(ch.origem_ref)))
        except ValueError:
            lrow = None
        if lrow is not None and not (lrow.chamado or "").strip():
            lrow.chamado = numero
            lrow.chamado_auto_at = datetime.now(UTC)
            lrow.chamado_auto_erro = None
    # 17/11/2026: chamado de frete que o robô criou a partir do Reembolso
    # (services/chamado_frete_ml): o nº da consulta volta pra linha de lá,
    # como o robô do Eduardo fazia. 18/12/2026: de cada venda do chamado.
    for refund in await chamado_frete_ml.refunds_do_chamado(session, ch):
        if not (refund.chamado or "").strip():
            refund.chamado = numero
            refund.chamado_url = ch.chamado_url or refund.chamado_url


# ── Abrir na TELA da Shopee/TikTok (17/11/2026) ──────────────────────────────
# Vinicius: "ele joga para o painel de chamado, lá no painel de chamado a IA de
# Chamado vai analisar se abriu ou não, caso não ele reabre como precisar". O que a
# API não aceita mais (só reembolso que a plataforma já pagou ou está analisando)
# vira abertura `pendente` no canal robô (`chamados_devolucao._encaminhar_robo`), e
# ninguém pegava essa fila desde set/2026: 298295 esperou 19 dias, a Fraude
# automática empilhou 307228, 307238 e 308618. A IA de Chamado agora pega, abre pelo
# atendimento da plataforma e devolve o protocolo — mesmo desenho do "abrir no ML".
# Como a coluna `chamados.plataforma` grava as duas ("tiktok shop", "tik tok"…).
_PLATAFORMAS_LOJA = svc.PLATAFORMAS_SO_COM_PEDIDO


def _e_da_loja(ch: Chamado) -> bool:
    return (ch.plataforma or "").strip().lower() in _PLATAFORMAS_LOJA


def _condicoes_abrir_loja(agora: datetime) -> list:
    """Abertura (ou réplica que a refaz) de chamado de DEVOLUÇÃO Shopee/TikTok, SÓ
    REEMBOLSO (o tipo do caso na plataforma, o mesmo sinal do painel Fraude), sem nº,
    na fila do robô. Fica de fora:
    - a de Logística e o "não recebi o pacote de volta" com pacote: o texto e o
      caminho da tela (defesa do só reembolso) não servem pra eles;
    - a que alguém tratou DEPOIS de ir pro robô (análise, instrução ou fala da
      plataforma): o caso já anda por outro caminho (298295: a IA resolveu pela
      instrução do Cairo em 04/11 e a abertura de 29/10 ficou `pendente`). Conta a
      hora em que ela foi pro robô (`updated_at`), não a em que nasceu na API;
    - pedido com outro chamado de devolução que já tem nº na plataforma (troca de
      motivo abre outro chamado): abrir de novo duplicaria o caso lá."""
    depois = aliased(ChamadoMensagem)
    irmao = aliased(Chamado)
    return [
        *_condicoes_da_fila(agora),
        _SEM_PROTOCOLO,
        Chamado.origem == "devolucao",
        ChamadoMensagem.tipo.in_(_TIPOS_ABERTURA_ML),
        func.lower(func.trim(func.coalesce(Chamado.plataforma, ""))).in_(_PLATAFORMAS_LOJA),
        exists().where(
            DevolucaoRastreio.pedido_bling == Chamado.pedido_bling,
            func.upper(func.trim(func.coalesce(DevolucaoRastreio.devolucao_tipo_auto, "")))
            == "REFUND",
        ),
        ~exists().where(
            depois.chamado_id == Chamado.id,
            depois.created_at > ChamadoMensagem.updated_at,
            or_(depois.tipo.in_(("analise", "instrucao")), depois.direcao == "recebida"),
        ),
        ~exists().where(
            irmao.pedido_bling == Chamado.pedido_bling,
            irmao.id != Chamado.id,
            irmao.origem == "devolucao",
            func.trim(func.coalesce(irmao.chamado, "")) != "",
        ),
    ]


@agent_router.post("/abrir-loja/fila", response_model=AgentLeaseOut)
async def agent_abrir_loja_fila(
    session: Annotated[AsyncSession, Depends(get_session)],
    cerebro: Annotated[_Cerebro, Depends(_cerebro)],
) -> AgentLeaseOut:
    """Aberturas da Shopee/TikTok esperando a tela (só olha — não marca nada)."""
    _so_cadastrado(cerebro)
    conds = _condicoes_abrir_loja(datetime.now(UTC))
    return AgentLeaseOut(tarefas=await _entregar(session, conds, _FILA_DE_OLHAR, marcar=False))


@agent_router.post("/abrir-loja/pegar", response_model=AgentTarefaOut)
async def agent_abrir_loja_pegar(
    body: AgentAbrirMlIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    cerebro: Annotated[_Cerebro, Depends(_cerebro)],
) -> AgentTarefaOut:
    """A IA vai abrir ESTA na tela: marca `enviando` (ninguém mais pega; se ela
    sumir, volta pra fila em 30 min). 409 se já não está na fila."""
    _so_cadastrado(cerebro)
    achada = (
        await session.execute(
            select(ChamadoMensagem.id)
            .join(Chamado, Chamado.id == ChamadoMensagem.chamado_id)
            .where(
                ChamadoMensagem.id == body.mensagem_id,
                *_condicoes_abrir_loja(datetime.now(UTC)),
            )
            .with_for_update(of=ChamadoMensagem)
        )
    ).scalar_one_or_none()
    if achada is None:
        raise HTTPException(409, detail={"code": "abertura_fora_da_fila"})
    (t,) = await _entregar(session, [ChamadoMensagem.id == body.mensagem_id], 1, marcar=True)
    # Marca no histórico: se a rodada morrer no meio (a tarefa volta em 30 min sem
    # resultado), a IA vê que já esteve na tela e confere antes de mandar de novo.
    ch = await _get(session, t.chamado_id)
    quando = datetime.now(svc.SAO_PAULO).strftime("%d/%m %H:%M")
    session.add(
        svc.registrar_sistema(
            ch, f"A {cerebro.row.nome or 'IA de Chamado'} pegou pra abrir na tela ({quando})"
        )
    )
    await session.commit()
    return t


@agent_router.post("/abrir-loja/resultado", response_model=ChamadoMensagemOut)
async def agent_abrir_loja_resultado(
    body: AgentAbrirLojaResultadoIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    cerebro: Annotated[_Cerebro, Depends(_cerebro)],
) -> ChamadoMensagemOut:
    """Abriu: a conversa da tela entra como falas, o protocolo vira o nº do chamado
    e fica a análise "Feito na tela … → aguardar a plataforma" (o lembrete de 2 dias
    sem resposta traz a IA de volta pra conferir na tela). Não abriu: as regras do
    robô (volta pra fila até 3 tentativas; erro que pede gente → Análise Humano) e a
    conversa vira nota."""
    row = _so_cadastrado(cerebro)
    m = (
        await session.execute(
            select(ChamadoMensagem)
            .options(selectinload(ChamadoMensagem.anexos))
            .where(ChamadoMensagem.id == body.mensagem_id)
        )
    ).scalar_one_or_none()
    if m is None:
        raise HTTPException(404, detail={"code": "chamado_mensagem_not_found"})
    ch = await _get(session, m.chamado_id)
    if not (m.tipo in _TIPOS_ABERTURA_ML and (m.canal or "") == "robo" and _e_da_loja(ch)):
        raise HTTPException(409, detail={"code": "abertura_fora_da_ia"})
    if m.status == "enviada":
        raise HTTPException(409, detail={"code": "abertura_ja_enviada"})
    nome = row.nome or "IA de Chamado"
    loja = "Shopee" if (ch.plataforma or "").strip().lower() == "shopee" else "TikTok"
    encerrado = ch.resolvido or ch.status_plataforma in svc.STATUS_FINAIS
    if body.ok and encerrado:
        # Motivo trocado/retirado enquanto a IA estava na tela: o `agent_resultado`
        # marca "retire a contestação". Sem análise "aguardar" (o lembrete de 2 dias
        # mandaria a IA conferir um caso que a equipe foi mandada desistir) e a
        # conversa vai como nota (fala nova tiraria o chamado do Encerrado).
        nota = chamados_leitura.nota_da_conversa_da_tela(
            body.conversa, titulo=f"Conversa na tela da {loja} (o chamado já estava Encerrado):"
        )
        session.add(
            svc.registrar_sistema(
                ch,
                f"A {nome} abriu na tela da {loja} (protocolo {body.protocolo}) depois de o "
                "chamado ficar Encerrado.",
            )
        )
        if nota:
            session.add(svc.registrar_sistema(ch, nota))
        return await agent_resultado(
            AgentResultadoIn(mensagem_id=m.id, ok=True, erro=None, chamado=None), session
        )
    if body.ok:
        agora = datetime.now(UTC)
        # Daqui em diante quem fala com a plataforma por este chamado é a tela: sai
        # da varredura por API (chamado que o `chamados_pendencias` deixou em `api`
        # seria lido pelo nº do chat — "essa devolução não existe" de hora em hora).
        ch.canal = "robo"
        if body.conversa:
            await chamados_leitura.gravar_conversa_da_tela(
                session, ch, body.conversa, autor_nosso=f"{nome} · na tela", agora=agora
            )
        if not (ch.chamado or "").strip():
            await _ligar_protocolo(
                session, ch, body.protocolo, None, de_tela=body.portal and loja == "Shopee",
                nota=f"Protocolo {body.protocolo} anotado pela {nome} (aberto na tela da {loja})",
            )
        elif ch.chamado.strip() != body.protocolo:
            session.add(
                svc.registrar_sistema(
                    ch,
                    f"A {nome} abriu na tela da {loja} com o protocolo {body.protocolo}, mas o "
                    f"chamado já tinha o nº {ch.chamado.strip()} — conferir se ficaram dois.",
                )
            )
        resumo = body.resumo or ""
        if not resumo.startswith("Feito na tela"):
            resumo = f"Feito na tela ({ch.conta or loja}): {resumo}"
        analise = svc.nova_mensagem(
            ch,
            texto=f"Análise da {nome} [abertura_na_tela]: {resumo} → {svc.ACAO_ESPERAR_TXT}",
            tipo="analise",
            direcao="sistema",
            autor_nome=nome,
            status="registrada",
        )
        analise.canal = "robo"
        # Depois das falas gravadas (todas antes de `agora`): a análise é a mais nova
        # e a IA não acorda pra ler o que ela mesma acabou de gravar.
        analise.created_at = analise.updated_at = agora
        session.add(analise)
        return await agent_resultado(
            AgentResultadoIn(mensagem_id=m.id, ok=True, erro=None, chamado=None),
            session,
        )
    erro = (body.erro or "").strip()
    if erro[:7].lower() == "humano:":
        erro = "humano:" + erro[7:]
    if body.parado:
        erro = f"humano: parou na tela ({body.parado}) — {body.erro or 'perfil deixado aberto'}"
    elif not erro:
        erro = f"a IA não conseguiu abrir o chamado na {loja}"
    nota = chamados_leitura.nota_da_conversa_da_tela(
        body.conversa,
        titulo=f"Conversa na tela da {loja} (o chamado não foi aberto):",
    )
    if nota:
        session.add(svc.registrar_sistema(ch, nota))  # o commit é o do agent_resultado
    out = await agent_resultado(
        AgentResultadoIn(mensagem_id=m.id, ok=False, erro=erro, chamado=None), session
    )
    if body.parado:
        try:
            ch = await _get(session, m.chamado_id)
            await chamados_ia_aviso.avisar(session, ch, body.parado, erro)
            await session.commit()
        except Exception:
            await session.rollback()
            logger.exception("chamados_ia_aviso_falhou", chamado_id=str(m.chamado_id))
    return out


@agent_router.post("/abrir-ml/resultado", response_model=ChamadoMensagemOut)
async def agent_abrir_ml_resultado(
    body: AgentAbrirMlResultadoIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    cerebro: Annotated[_Cerebro, Depends(_cerebro)],
) -> ChamadoMensagemOut:
    """Abriu: o nº da consulta vira o protocolo (caso de tela), a linha da
    Logística recebe o protocolo e a consulta vai pro topo da leitura. Não abriu:
    as mesmas regras do robô antigo (volta pra fila até 3 tentativas; erro que
    pede gente vai direto pra Análise Humano)."""
    _so_quem_abre_ml(cerebro)
    m = (
        await session.execute(
            select(ChamadoMensagem)
            .options(selectinload(ChamadoMensagem.anexos))
            .where(ChamadoMensagem.id == body.mensagem_id)
        )
    ).scalar_one_or_none()
    if m is None:
        raise HTTPException(404, detail={"code": "chamado_mensagem_not_found"})
    ch = await _get(session, m.chamado_id)
    if not (
        m.tipo in _TIPOS_ABERTURA_ML
        and (m.canal or "") == "robo"
        and (ch.plataforma or "").strip().lower() in _PLATAFORMA_ML
    ):
        raise HTTPException(409, detail={"code": "abertura_fora_da_ia"})
    # réplica de consulta JÁ aberta é das mãos do ML (responder), não da IA
    if m.tipo == "replica" and m.status != "enviada" and (ch.chamado or "").strip():
        raise HTTPException(409, detail={"code": "abertura_fora_da_ia"})
    if body.ok and (ch.chamado or "").strip() and ch.chamado.strip() != body.consulta:
        raise HTTPException(409, detail={"code": "chamado_ja_tem_protocolo", "chamado": ch.chamado})
    erro = body.erro
    if body.parado:
        erro = f"humano: parou na tela ({body.parado}) — {body.erro or 'perfil deixado aberto'}"
    elif not body.ok and not erro:
        erro = "a IA não conseguiu abrir a consulta"
    if body.ok:
        ch.leitura_robo_at = None
        ch.leitura_robo_claim_at = None
    nota = chamados_leitura.nota_da_conversa_da_tela(
        body.conversa,
        titulo=(
            "Conversa no Fale conosco do ML, antes da consulta:"
            if body.ok
            else "Conversa no Fale conosco do ML (a consulta não foi aberta):"
        ),
    )
    if nota:
        session.add(svc.registrar_sistema(ch, nota))  # o commit é o do agent_resultado
    out = await agent_resultado(
        AgentResultadoIn(
            mensagem_id=m.id,
            ok=body.ok,
            erro=erro,
            chamado=body.consulta if body.ok else None,
            chamado_url=(
                chamados_leitura.CONSULTA_ML_URL.format(body.consulta) if body.ok else None
            ),
        ),
        session,
    )
    if body.parado:
        # mesmo aviso da decisão `parado` (297130): Threema pra quem está no cadastro
        try:
            ch = await _get(session, m.chamado_id)
            await chamados_ia_aviso.avisar(session, ch, body.parado, erro)
            await session.commit()
        except Exception:
            await session.rollback()
            logger.exception("chamados_ia_aviso_falhou", chamado_id=str(m.chamado_id))
    return out


@agent_router.post("/resultado", response_model=ChamadoMensagemOut, dependencies=_agent_dep)
async def agent_resultado(
    body: AgentResultadoIn,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ChamadoMensagemOut:
    """Robô devolve o resultado de uma tarefa: enviada (+ protocolo/URL quando
    foi abertura) ou falhou (+ erro). 19/09 (Vinicius: "envio falhou → fila do
    robô; se não conseguir, humano"): falha que não pede gente volta a mensagem
    pra `pendente` (o lease reentrega) até `MAX_TENTATIVAS_ROBO`; na última, ou
    quando o erro pede humano (foto, quebra-cabeça, login), fica `falhou` e a
    linha vira Análise Humano."""
    m = (
        await session.execute(
            select(ChamadoMensagem)
            .options(selectinload(ChamadoMensagem.anexos))
            .where(ChamadoMensagem.id == body.mensagem_id)
        )
    ).scalar_one_or_none()
    if m is None:
        raise HTTPException(404, detail={"code": "chamado_mensagem_not_found"})
    ch = await _get(session, m.chamado_id)
    encerrado = ch.resolvido or ch.status_plataforma in svc.STATUS_FINAIS
    if body.ok:
        m.status = "enviada"
        m.enviada_at = datetime.now(UTC)
        m.erro = None
        if m.tipo == "abertura" and encerrado:
            # 21/09: o robô abriu DEPOIS de o chamado ficar Encerrado (motivo
            # trocado/retirado enquanto a tarefa estava com ele): a marca faz a
            # tela Devoluções mostrar "retire a contestação no painel".
            m.erro = chamados_devolucao.ERRO_RETIRAR_CONTESTACAO
            session.add(
                svc.registrar_sistema(
                    ch,
                    "Atenção: o robô abriu na tela da plataforma"
                    f"{' (protocolo ' + body.chamado + ')' if body.chamado else ''} depois de o "
                    "chamado ficar Encerrado — desista dela no painel da plataforma; o DaVinci "
                    "não tem como cancelar pela API.",
                )
            )
        if body.chamado and not (ch.chamado or "").strip():
            await _ligar_protocolo(
                session, ch, body.chamado, body.chamado_url, de_tela=True,
                nota=f"Protocolo {body.chamado} capturado pelo {AUTOR_ROBO}",
            )
        elif body.chamado_url and not ch.chamado_url:
            ch.chamado_url = body.chamado_url
    else:
        # 13/11/2026 (297587): eram 300 letras e o fim da nota da IA (o que a pessoa
        # tem de fazer: "conferir se uma delas é da venda… e ligar o nº") sumia.
        erro = (body.erro or "falha no robô")[:ERRO_ROBO_MAX]
        tentativas = (m.tentativas or 0) + 1
        if m.tipo == "abertura" and encerrado:
            # 21/09: o chamado foi Encerrado enquanto o robô estava com a tarefa
            # (motivo trocado, outro chamado no lugar): a abertura antiga não
            # volta pra fila.
            m.tentativas = tentativas
            m.status = "registrada"
            m.erro = chamados_devolucao.ERRO_CONTESTACAO_CANCELADA
            session.add(
                svc.registrar_sistema(
                    ch, f"Tarefa do robô falhou ({erro}) e o chamado já está Encerrado — cancelada."
                )
            )
        elif not svc._erro_pede_humano(erro) and tentativas < svc.MAX_TENTATIVAS_ROBO:
            m.tentativas = tentativas
            m.erro = erro
            m.status = "pendente"
            session.add(
                svc.registrar_sistema(
                    ch,
                    f"Envio falhou (tentativa {tentativas} de {svc.MAX_TENTATIVAS_ROBO}): "
                    f"{erro} — volta pra fila do robô",
                )
            )
        else:
            m.tentativas = tentativas
            m.status = "falhou"
            m.erro = erro
    await session.commit()
    await session.refresh(m)
    logger.info(
        "chamado_agent_resultado", mensagem_id=str(m.id), status=m.status, tentativas=m.tentativas
    )
    return _mensagem_out(m)


# Estado Encerrado porque o robô viu o caso fechado na plataforma. Mora em
# `services.chamados` desde 22/09: o monitor (`/agent/recebida`) e a leitura da
# tela (`/agent/leitura/resultado`) precisam exatamente do mesmo comportamento.
_monitor_encerrou = svc.encerrado_pelo_robo


@agent_router.post("/recebida", response_model=AgentRecebidaOut, dependencies=_agent_dep)
async def agent_recebida(
    body: AgentRecebidaIn,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> AgentRecebidaOut:
    """Monitor leu uma resposta da plataforma: entra no histórico como
    `recebida` (autor monitor). Com `resolvido=true` o chamado vai pro estado
    Encerrado (status oficial `encerrado` + evento) — 19/09 (Vinicius): não
    fecha; uma pessoa conclui pela aba. `resolvido` na resposta continua
    refletindo `ch.resolvido`."""
    ch: Chamado | None = None
    if body.chamado_id:
        ch = await _get(session, body.chamado_id)
    elif body.chamado:
        # O monitor do Tuta só conhece o PROTOCOLO (assunto "Serviço ao Cliente
        # [Case: 479770243]"); o pedido é opcional e só desempata.
        q = select(Chamado).where(Chamado.chamado == body.chamado)
        if body.pedido_bling:
            q = q.where(Chamado.pedido_bling == body.pedido_bling)
        ch = (
            await session.execute(q.order_by(Chamado.created_at.desc()).limit(1))
        ).scalar_one_or_none()
    if ch is None:
        raise HTTPException(404, detail={"code": "chamado_not_found"})
    texto = body.texto.strip()
    if body.resumo:
        texto = f"{body.resumo.strip()}\n\n{texto}"
    bruto = texto
    texto = limpar_html(texto)
    # Idempotente: o monitor relê a caixa a cada rodada — a mesma resposta do
    # ML (mesmo texto) não entra duas vezes no histórico.
    dup = (
        await session.execute(
            select(ChamadoMensagem)
            .where(
                ChamadoMensagem.chamado_id == ch.id,
                ChamadoMensagem.direcao == "recebida",
                ChamadoMensagem.texto.in_({texto, bruto}),
            )
            .order_by(ChamadoMensagem.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if dup is not None:
        if body.resolvido and _monitor_encerrou(session, ch):
            await session.commit()
        return AgentRecebidaOut(chamado_id=ch.id, mensagem_id=dup.id, resolvido=ch.resolvido)
    m = svc.nova_mensagem(
        ch,
        texto=texto,
        tipo="resposta",
        direcao="recebida",
        autor_nome=AUTOR_MONITOR,
        status="registrada",
    )
    m.canal = "robo"
    # 22/09: a hora que a PLATAFORMA mostra, quando o monitor souber informar —
    # sem ela a fala entra com a hora do POST e a coluna "Últ. resposta" mente.
    # Data no futuro (relógio torto, parse errado) fica com a hora de agora.
    if body.quando is not None:
        quando = body.quando
        if quando.tzinfo is None:
            quando = quando.replace(tzinfo=svc.SAO_PAULO)
        if quando <= datetime.now(UTC) + chamados_leitura.FUTURO_TOLERADO:
            m.created_at = quando
            m.enviada_at = quando
    session.add(m)
    if body.resolvido:
        _monitor_encerrou(session, ch)
    await session.commit()
    await session.refresh(m)
    return AgentRecebidaOut(chamado_id=ch.id, mensagem_id=m.id, resolvido=ch.resolvido)


# ---- cérebro dos chamados (robô do Tuta, 08/09) -----------------------------
AUTOR_CEREBRO = "cérebro"
# 17/09 (Eduardo, "Plataforma respondeu" e ninguém respondeu): o cérebro reabriu às 09:00
# os chamados que o acompanhamento fechou às 08:25 com a decisão da plataforma (290985 e
# 289899 GANHOS, 290920) — leu "Shopee PAGOU a compensação" como resposta nova e mandou
# pra humano. Reabrir sozinho só vale pro que o monitor antigo fechou cedo demais (o
# motivo original) ou o próprio cérebro fechou; decisão da plataforma e pessoa, não.
# 19/09: monitor e cérebro não fecham mais nada (viram estado Encerrado) — isto
# só vale pros chamados que eles fecharam ANTES de 19/09. Chamado fechado por
# pessoa volta a abrir apenas com instrução (ver `agent_analise`).
_FECHOU_REABRIVEL = (
    f"Chamado marcado como resolvido por {AUTOR_MONITOR}%",
    f"Chamado marcado como resolvido por {AUTOR_CEREBRO}%",
)


def _ultimo_fechamento():
    """Texto do último evento "Chamado marcado como resolvido…" do chamado (correlacionado)."""
    return (
        select(ChamadoMensagem.texto)
        .where(
            ChamadoMensagem.chamado_id == Chamado.id,
            ChamadoMensagem.tipo == "sistema",
            ChamadoMensagem.texto.like("Chamado marcado como resolvido%"),
        )
        .order_by(ChamadoMensagem.created_at.desc())
        .limit(1)
        .correlate(Chamado)
        .scalar_subquery()
    )


async def _cerebro_pode_reabrir(session: AsyncSession, ch: Chamado) -> bool:
    ult = (
        await session.execute(
            select(ChamadoMensagem.texto)
            .where(
                ChamadoMensagem.chamado_id == ch.id,
                ChamadoMensagem.tipo == "sistema",
                ChamadoMensagem.texto.like("Chamado marcado como resolvido%"),
            )
            .order_by(ChamadoMensagem.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if ult is None:
        return True
    return any(ult.startswith(p.rstrip("%")) for p in _FECHOU_REABRIVEL)
_ACAO_TXT = {
    "esperar": svc.ACAO_ESPERAR_TXT,
    "responder": "réplica enfileirada pro robô",
    "resolver": "robô sugere fechar",
    "humano": "precisa de humano",
}
_PLATAFORMA_ML = ("ml", "mercado livre", "mercadolivre", "meli")
# Plataformas sem API de reclamação: o chamado da aba Status vai pro robô abrir
# no Seller Center, e só o robô que PEDE por elas no lease as recebe.
_PLATAFORMAS_SELLER_CENTER: dict[str, tuple[str, ...]] = {
    "tiktok": ("tiktok", "tik tok", "tiktok shop"),
    "shopee": ("shopee",),
}
_PLATAFORMAS_SO_COM_PEDIDO: tuple[str, ...] = tuple(
    p for aceitas in _PLATAFORMAS_SELLER_CENTER.values() for p in aceitas
)


async def _anexos_da_abertura(session: AsyncSession, ch: Chamado) -> list[ChamadoAnexo]:
    abertura_ids = (
        await session.execute(
            select(ChamadoMensagem.id).where(
                ChamadoMensagem.chamado_id == ch.id, ChamadoMensagem.tipo == "abertura"
            )
        )
    ).scalars().all()
    cond = ChamadoAnexo.mensagem_id.is_(None)
    if abertura_ids:
        cond = or_(cond, ChamadoAnexo.mensagem_id.in_(abertura_ids))
    return list(
        (
            await session.execute(
                select(ChamadoAnexo)
                .where(ChamadoAnexo.chamado_id == ch.id, cond)
                .order_by(ChamadoAnexo.created_at)
            )
        ).scalars().all()
    )


async def _plataforma_falou_depois(session: AsyncSession, ch: Chamado) -> bool:
    """A plataforma mandou mensagem DEPOIS de o chamado entrar no status atual?"""
    ult = (
        await session.execute(
            select(func.max(ChamadoMensagem.created_at)).where(
                ChamadoMensagem.chamado_id == ch.id, ChamadoMensagem.direcao == "recebida"
            )
        )
    ).scalar_one_or_none()
    return ult is not None and ult > ch.status_plataforma_at


def _bloqueio_de(
    msgs: list[ChamadoMensagem],
) -> tuple[ChamadoMensagem | None, AgentBloqueioOut | None]:
    """19/09: a última fala NOSSA está presa na API (pendente/enviando com erro em
    ERROS_ESPERA_PLATAFORMA)? Devolve (a mensagem, o bloqueio pro robô)."""
    nossas = [m for m in msgs if m.direcao == "enviada"]
    if not nossas:
        return None, None
    m = nossas[-1]
    erro = (m.erro or "").strip()
    if m.status in ("pendente", "enviando") and erro in svc.ERROS_ESPERA_PLATAFORMA:
        return m, AgentBloqueioOut(
            erro=erro, motivo=svc.MOTIVO_DO_ERRO.get(erro), desde=m.enviada_at or m.created_at
        )
    return None, None


def _ultima_fala_nossa(ch: Chamado):
    return (
        select(ChamadoMensagem)
        .where(ChamadoMensagem.chamado_id == ch.id, ChamadoMensagem.direcao == "enviada")
        .order_by(ChamadoMensagem.created_at.desc(), ChamadoMensagem.id.desc())
        .limit(1)
    )


def _trabalho_do_cerebro(plataforma: str | None, canais: list[str]):
    """Os chamados com trabalho pro cérebro (a regra está no `agent_analisar`) —
    a mesma consulta serve a lista da IA e o "esperando" da aba IA de Chamado."""

    def _ult(cond):
        return (
            select(
                ChamadoMensagem.chamado_id, func.max(ChamadoMensagem.created_at).label("ult")
            )
            .where(cond)
            .group_by(ChamadoMensagem.chamado_id)
            .subquery()
        )

    rec = _ult(ChamadoMensagem.direcao == "recebida")
    # 05/11 (288967): a fala lida na TELA grava a hora da plataforma em `created_at`.
    # Com o robô passando de 3 em 3 h, uma análise pode cair entre a resposta e a
    # leitura; pela hora da plataforma a fala pareceria já analisada e a IA não
    # acordaria. `updated_at` da `recebida` diz quando ela chegou aqui. Só o canal
    # robô: a fala da API é regravada quando o link assinado muda (TikTok, 303842)
    # e acordaria a IA a cada passada. A lixeirinha também mexe na linha.
    rec_chegou = (
        select(
            ChamadoMensagem.chamado_id,
            func.max(ChamadoMensagem.updated_at).label("ult"),
        )
        .where(
            ChamadoMensagem.direcao == "recebida",
            ChamadoMensagem.canal == "robo",
            ChamadoMensagem.excluida_at.is_(None),
        )
        .group_by(ChamadoMensagem.chamado_id)
        .subquery()
    )
    ana = _ult(ChamadoMensagem.tipo == "analise")
    ins = _ult(ChamadoMensagem.tipo == "instrucao")
    env = _ult(ChamadoMensagem.direcao == "enviada")
    blq = _ult(
        (ChamadoMensagem.direcao == "enviada")
        & ChamadoMensagem.status.in_(("pendente", "enviando"))
        & ChamadoMensagem.erro.in_(sorted(svc.ERROS_ESPERA_PLATAFORMA))
    )
    fechou = _ultimo_fechamento()
    resposta_nova = rec.c.ult.is_not(None) & or_(
        ana.c.ult.is_(None),
        rec.c.ult > ana.c.ult,
        rec_chegou.c.ult > ana.c.ult,
    )
    bloqueio = (
        blq.c.ult.is_not(None)
        & (blq.c.ult == env.c.ult)
        & or_(ana.c.ult.is_(None), ana.c.ult < blq.c.ult)
    )
    # Instrução pendente: qualquer canal/plataforma, inclusive Encerrado — mas
    # não Concluído: a pessoa fechou, o robô não tem o que fazer (e a réplica
    # ficaria presa, o lease só entrega de chamado aberto). Quem quiser o robô
    # num Concluído reabre pela aba; a instrução volta a valer sozinha.
    instrucao = (
        ins.c.ult.is_not(None)
        & or_(ana.c.ult.is_(None), ins.c.ult > ana.c.ult)
        & Chamado.resolvido.is_(False)
    )
    encerrado = func.coalesce(Chamado.status_plataforma, "").in_(
        sorted(svc.STATUS_FINAIS)
    ) & Chamado.resolvido.is_(False)
    # resolvido pela plataforma/pessoa não volta pro cérebro (17/09)
    nao_fechado_por_gente = or_(
        Chamado.resolvido.is_(False),
        fechou.is_(None),
        *[fechou.like(p) for p in _FECHOU_REABRIVEL],
    )
    # 25/09 (296550): Encerrado não cega a IA quando a plataforma fala DEPOIS do
    # encerramento — o `resolver` dela é só sugestão e o caso pode seguir vivo.
    falou_depois = rec.c.ult > Chamado.status_plataforma_at
    # M-822 (13/12/2026): o chamado que o robô de reclamações do Atendimento abriu
    # entra também no canal `api` (o claim do ML) — só com a chave ligada. Desligada,
    # a IA não pega a resposta nova de nenhum deles; o de origem Atendimento aberto à
    # mão segue a regra de sempre.
    robo_reclamacoes = svc.do_robo_de_reclamacoes_sql()
    if svc.atendimento_ativa():
        canal_da_ia = or_(Chamado.canal.in_(canais), robo_reclamacoes & (Chamado.canal == "api"))
    else:
        canal_da_ia = Chamado.canal.in_(canais) & ~robo_reclamacoes
    ramo_resposta = (
        canal_da_ia
        & or_(~encerrado, falou_depois)
        & nao_fechado_por_gente
        & resposta_nova
        # 13/11: no Melhor Envio a conversa inteira vem da leitura, inclusive o que
        # digitamos no site — só é "resposta nova" se a atendente falou por último.
        & or_(
            Chamado.origem != "melhor_envio",
            env.c.ult.is_(None),
            rec.c.ult > env.c.ult,
        )
    )
    if plataforma:
        plat = plataforma.strip().lower()
        aceitas = _PLATAFORMA_ML if plat == "ml" else (plat,)
        ramo_resposta = ramo_resposta & func.lower(
            func.coalesce(Chamado.plataforma, "")
        ).in_(aceitas)
    # bloqueio: a fala presa é nossa e o caso está vivo — qualquer canal/plataforma
    ramo_bloqueio = bloqueio & ~encerrado & Chamado.resolvido.is_(False)
    return (
        select(Chamado)
        .outerjoin(rec, rec.c.chamado_id == Chamado.id)
        .outerjoin(rec_chegou, rec_chegou.c.chamado_id == Chamado.id)
        .outerjoin(ana, ana.c.chamado_id == Chamado.id)
        .outerjoin(ins, ins.c.chamado_id == Chamado.id)
        .outerjoin(env, env.c.chamado_id == Chamado.id)
        .outerjoin(blq, blq.c.chamado_id == Chamado.id)
        .where(or_(instrucao, ramo_bloqueio, ramo_resposta))
        # 24/09 (Vinicius: "quando eu apertar instrução, ela consegue cortar fila?"):
        # instrução de pessoa passa na frente de tudo; o resto, mais antigo primeiro.
        .order_by(
            case((instrucao, 0), else_=1),
            func.greatest(rec.c.ult, ins.c.ult, blq.c.ult),
            Chamado.created_at,
        )
    )


@agent_router.post("/analisar", response_model=AgentAnalisarOut)
async def agent_analisar(
    body: AgentAnalisarIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    cerebro: Annotated[_Cerebro, Depends(_cerebro)],
) -> AgentAnalisarOut:
    """Chamados com trabalho pro cérebro:
    - resposta da plataforma ainda não analisada (nenhuma `analise`, ou a última
      é mais velha que a última `recebida`) — inclui chamados que o monitor
      antigo fechou na primeira resposta (479765445, 08/09);
    - 19/09 `bloqueio`: a última fala nossa está presa na API (plataforma não
      libera) e nenhuma análise veio depois dela — Vinicius: o robô procura
      outro caminho (`responder` vira tarefa no Seller Center);
    - 19/09 `instrucao`: recado de pessoa mais novo que a última análise —
      qualquer canal, mesmo Encerrado (em Concluído a aba nem aceita instrução);
      a análise consome.
    Fora isso, Encerrado (status final sem pessoa fechar) e resolvido pela
    plataforma/pessoa não voltam pro cérebro (17/09).

    Os filtros `canais` e `plataforma` valem SÓ pro ramo "resposta nova" (o robô
    do Tuta pede canal robô/ML). Instrução e bloqueio saem pra quem chamar, em
    qualquer canal e plataforma (19/09): a pessoa mandou, ou a API travou — se o
    robô não atende aquela plataforma ele responde `humano` com o motivo, mas
    tem que VER o chamado.

    24/09: com um cérebro cadastrado `exclusivo` (Hermes), o token antigo recebe
    lista vazia — o cérebro do Eduardo para de ver sem quebrar nada do lado dele."""
    if cerebro.substituido:
        logger.info("chamados_cerebro_legado_ignorado", rota="analisar")
        return AgentAnalisarOut(chamados=[])
    if cerebro.row is not None and not cerebro.row.ligada:
        return AgentAnalisarOut(chamados=[])

    rows = (
        await session.execute(_trabalho_do_cerebro(body.plataforma, body.canais).limit(body.limite))
    ).scalars().all()
    return AgentAnalisarOut(chamados=[await _item_do_cerebro(session, ch) for ch in rows])


async def _fotos_da_devolucao(session: AsyncSession, ch: Chamado) -> list[ChamadoAnexoOut]:
    """Fotos das linhas de devolução do pedido, pro chamado que não tem nenhuma.

    29/09 (294654): a abertura só copia as fotos pro chamado quando sai (ou vai
    pro robô). Falhou — loja sem integração, prazo vencido — e o chamado fica sem
    foto; aí o atendente da Shopee abre a disputa na mão e pede evidência, e a IA
    não tinha o que mandar. Baixa pelo mesmo /agent/anexos/{id}. Sem o cartão do
    vídeo (é gerado por nós, não é prova)."""
    if ch.origem != "devolucao":
        return []
    ids = [d.id for d in await _lancamentos_do_chamado(session, ch)]
    if not ids:
        return []
    rows = (
        await session.execute(
            select(DevolucaoAnexo)
            .options(defer(DevolucaoAnexo.blob))
            .where(DevolucaoAnexo.devolution_id.in_(ids))
            .order_by(DevolucaoAnexo.created_at)
        )
    ).scalars()
    return [
        ChamadoAnexoOut(
            id=a.id,
            filename=a.filename,
            content_type=a.content_type,
            size_bytes=a.size_bytes,
            created_at=a.created_at,
        )
        for a in rows
        if (a.content_type or "").lower().startswith("image/")
        and not chamados_devolucao._e_cartao_video(a)
    ]


async def _videos_da_devolucao(session: AsyncSession, ch: Chamado) -> tuple[str | None, str | None]:
    """Link do vídeo de envio e do vídeo de abertura das linhas de devolução do pedido.

    05/11 (300121): a TikTok não abre link do MEGA e pediu o arquivo. No motivo
    "Bloqueado" o link nem vai no texto da abertura (302299, 301805), então a IA não
    tinha como achar. Só vale link: a operadora já digitou "nao ha, …" nesse campo."""
    if ch.origem != "devolucao":
        return None, None
    linhas = await _lancamentos_do_chamado(session, ch)

    def primeiro(campo: str) -> str | None:
        valores = ((getattr(d, campo) or "").strip() for d in linhas)
        return next((v for v in valores if v.startswith("http")), None)

    return primeiro("link_envio"), primeiro("link_abertura")


async def _item_do_cerebro(session: AsyncSession, ch: Chamado) -> AgentChamadoAnaliseOut:
    """O chamado como o cérebro enxerga: a conversa do CASO inteiro (linhas irmãs
    da mesma consulta), instrução/bloqueio pendentes e os prints da abertura."""
    # 25/09: mensagem que a pessoa escondeu (lixeirinha) a IA também não lê.
    msgs = await _mensagens_do_caso(session, ch, sem_excluidas=True)
    anexos = await _anexos_da_abertura(session, ch)
    # 25/09 (Upload Evidence da Shopee): TODOS os arquivos do chamado, sem o
    # conteúdo — a IA escolhe quais fotos sobem e baixa pelo /agent/anexos/{id}.
    # O de mensagem escondida (lixeirinha) fica de fora, como a mensagem.
    visiveis = {m.id for m in msgs}
    todos = [
        a
        for a in (
            await session.execute(
                select(ChamadoAnexo)
                .options(defer(ChamadoAnexo.blob))
                .where(ChamadoAnexo.chamado_id == ch.id)
                .order_by(ChamadoAnexo.created_at)
            )
        ).scalars()
        if a.mensagem_id is None or a.mensagem_id in visiveis
    ]
    # 02/10 (293090): o print que a IA guarda na análise dela não é foto do caso —
    # contava como "já tem foto" e escondia as da devolução no Upload Evidence.
    analises = {m.id for m in msgs if m.tipo == "analise"}
    # 08/10 (298350): o cartão do vídeo (QR) que a abertura mandou também não é
    # foto — com ele no chamado, as 3 fotos lançadas depois na devolução sumiam do caso.
    tem_foto = any(
        (a.content_type or "").lower().startswith("image/")
        and a.mensagem_id not in analises
        and not chamados_devolucao._e_cartao_video(a)
        for a in todos
    )
    fotos_dev = [] if tem_foto else await _fotos_da_devolucao(session, ch)
    link_envio, link_abertura = await _videos_da_devolucao(session, ch)
    pend = _instrucao_pendente(msgs)
    _m, bloq = _bloqueio_de(msgs)
    return AgentChamadoAnaliseOut(
        chamado_id=ch.id,
        chamado=ch.chamado,
        chamado_url=ch.chamado_url,
        pedido_bling=ch.pedido_bling,
        pedido_marketplace=ch.pedido_marketplace,
        conta=ch.conta,
        plataforma=ch.plataforma,
        canal=ch.canal,
        origem=ch.origem,
        resolvido=ch.resolvido,
        valor_recuperado=ch.valor_recuperado,
        valor_sugerido=ch.valor_sugerido,
        status_plataforma=ch.status_plataforma,
        observacao=ch.observacao,
        created_at=ch.created_at,
        mensagens=[
            AgentMensagemOut(
                id=m.id,
                direcao=m.direcao,
                tipo=m.tipo,
                status=m.status,
                autor_nome=m.autor_nome,
                created_at=m.created_at,
                texto=limpar_html(m.texto),
            )
            for m in msgs
        ],
        anexos_abertura=[a.id for a in anexos],
        anexos=[_anexo_out(a) for a in todos] + fotos_dev,
        link_envio=link_envio,
        link_abertura=link_abertura,
        replicas_robo=sum(
            1 for m in msgs if m.direcao == "enviada" and m.autor_nome == AUTOR_CEREBRO
        ),
        analises=sum(1 for m in msgs if m.tipo == "analise"),
        instrucao=(
            AgentInstrucaoOut(
                texto=pend.texto, autor=pend.autor_nome, quando=pend.created_at
            )
            if pend
            else None
        ),
        bloqueio=bloq,
    )


@agent_router.post("/analise", response_model=AgentAnaliseOut)
async def agent_analise(
    body: AgentAnaliseIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    cerebro: Annotated[_Cerebro, Depends(_cerebro)],
) -> AgentAnaliseOut:
    """Decisão do cérebro sobre a última resposta (ou instrução/bloqueio): grava
    a `analise` no histórico (é o marcador de "já vi" — consome a instrução) e
    executa a ação. `responder` reabre o chamado se preciso (o lease só entrega
    réplica de chamado aberto) e enfileira a réplica (canal robô, pendente;
    `abertura` se o chamado ainda não tem protocolo) — com os prints da
    abertura copiados quando `reanexar_abertura`. 19/09: `responder` em canal
    api COM bloqueio é aceito — o robô assume por outro caminho (Seller Center)
    e a fala presa na API sai da fila. `resolver` NÃO fecha: põe o chamado em
    Encerrado; `valor_recuperado` (qualquer ação) vira `valor_sugerido`.
    `humano` só anota (e reabre se `reabrir`).

    24/09: o cérebro cadastrado assina a análise ("Análise do robô Hermes …");
    o token antigo, depois da troca de guarda (`exclusivo`), leva 409."""
    if cerebro.substituido:
        logger.info("chamados_cerebro_legado_ignorado", rota="analise")
        raise HTTPException(409, detail={"code": "cerebro_substituido"})
    if cerebro.row is not None and not cerebro.row.ligada:
        # desligada na aba IA de Chamado: não decide nada
        raise HTTPException(409, detail={"code": "ia_desligada"})
    ch = await _get(session, body.chamado_id)
    # antes de gravar a análise (que consome a instrução)
    com_instrucao = _instrucao_pendente(await _mensagens_do_caso(session, ch)) is not None
    assumido: ChamadoMensagem | None = None
    # M-822 (13/12/2026): no chamado do robô de reclamações do Atendimento a IA não
    # responde com a chave desligada nem em loja em `observar` (quem responde é o
    # Duoke/Seller Center — o Atendimento já recusa até pessoa ali). A decisão vira
    # `humano`: a análise fica gravada (a IA não acorda de novo pela mesma fala) e
    # uma pessoa vê o porquê no histórico.
    if body.acao == "responder" and svc.do_robo_de_reclamacoes(ch):
        motivo = await chamados_atendimento.motivo_ia_nao_responde(session, ch)
        if motivo:
            session.add(
                svc.registrar_sistema(ch, f"A IA de Chamado não respondeu: {motivo}")
            )
            logger.info(
                "chamado_atendimento_ia_recusada", chamado_id=str(ch.id), motivo=motivo
            )
            body = body.model_copy(
                update={"acao": "humano", "texto_replica": None, "reanexar_abertura": False}
            )
    # 25/09 (Vinicius, 296550: "a IA consegue responder pela própria API?"): no
    # canal `api` do Mercado Livre, com instrução de PESSOA, a IA responde direto
    # na reclamação (mesmo envio da Réplica manual). Sem instrução, segue só
    # sugerindo (`humano`). Shopee/TikTok não têm API de mensagem na disputa.
    via_api = body.acao == "responder" and (
        (
            ch.canal == "api"
            and com_instrucao
            and svc._eh_ml(ch)
            and not (ch.origem_ref or "").startswith("tiktok_reembolso:")
        )
        # 13/11 (Vinicius, passo 4: "sempre sozinha"): no atendimento do Melhor
        # Envio a IA responde SEM esperar instrução — sai pelo mesmo envio da
        # Réplica da aba (POST do atendimento no ME).
        or ch.origem == "melhor_envio"
        # M-822 (13/12/2026): na reclamação do ML que o robô de reclamações abriu, a
        # IA responde SEM esperar instrução, pela mediação — só com a chave ligada.
        or (svc.ia_atende_reclamacao(ch) and ch.canal == "api" and svc._eh_ml(ch))
    )
    if body.acao == "responder" and ch.canal != "robo" and not via_api:
        # Réplica de robô só sai pelo robô de browser (Tuta no ML; Seller Center
        # na Shopee/TikTok). Manual do ML: o robô ASSUME o chamado (Eduardo
        # 09/09: "para os manuais nós vamos tomar conta") — canal vira robô.
        # Canal `api` (devolução) só quando a plataforma NÃO libera pela API
        # (bloqueio) — Vinicius 19/09: o robô procura outro caminho; a fala
        # presa sai da fila com `substituida_pelo_robo`. Manual de outra
        # plataforma e api sem bloqueio: não tem por onde responder.
        e_ml = (ch.plataforma or "").strip().lower() in _PLATAFORMA_ML
        presa = (await session.execute(_ultima_fala_nossa(ch))).scalar_one_or_none()
        presa, bloqueio = _bloqueio_de([presa] if presa is not None else [])
        if ch.canal == "api" and presa is not None:
            presa.status = "falhou"
            presa.erro = "substituida_pelo_robo"
            aviso = (
                f"Chamado assumido pelo robô: a plataforma não libera pela API "
                f"({bloqueio.motivo or bloqueio.erro}) — o robô abre/responde no Seller Center"
            )
        elif ch.canal == "manual" and e_ml:
            aviso = "Chamado assumido pelo robô: as réplicas passam a sair pelo e-mail (Tuta)"
        else:
            raise HTTPException(
                422,
                detail={"code": "canal_sem_robo", "canal": ch.canal, "plataforma": ch.plataforma},
            )
        ch.canal = "robo"
        assumido = svc.nova_mensagem(
            ch,
            texto=aviso,
            tipo="sistema",
            direcao="sistema",
            autor_nome=AUTOR_CEREBRO,
            status="registrada",
        )
        assumido.canal = "robo"
        session.add(assumido)
    # 13/11/2026 (296423): a conversa que a IA teve na tela entra na coluna da
    # esquerda e o protocolo que a plataforma deu vira o nº do chamado. O nº não
    # marca `chamado_de_tela`: protocolo do chat da atendente não é consulta do
    # Portal, e a fila de leitura abriria uma página vazia de 3 em 3 h.
    agora = datetime.now(UTC)
    conversa_gravada = 0
    if body.conversa:
        conversa_gravada = await chamados_leitura.gravar_conversa_da_tela(
            session,
            ch,
            body.conversa,
            autor_nosso=f"{cerebro.nome or 'IA de Chamado'} · na tela",
            agora=agora,
        )
    if body.protocolo and not (ch.chamado or "").strip():
        ch.chamado = body.protocolo
        session.add(
            svc.registrar_sistema(
                ch,
                f"Protocolo {body.protocolo} anotado pela {cerebro.nome or 'IA de Chamado'} "
                "(visto na tela da plataforma)",
            )
        )
    resumo = body.resumo
    if body.parado == "captcha" and not svc.pede_verificacao(resumo):
        # 18/12/2026: a coluna Status lê o captcha no texto da análise
        # (`svc.pede_verificacao`); com `parado` ele vale mesmo sem estar no resumo.
        resumo = f"{resumo} (parou no captcha da loja)"
    analise = svc.nova_mensagem(
        ch,
        texto=(
            f"Análise da {cerebro.nome} [{body.classe}]: " if cerebro.nome
            else f"Análise do robô [{body.classe}]: "
        )
        + f"{resumo} → {_ACAO_TXT[body.acao]}",
        tipo="analise",
        direcao="sistema",
        # 24/09: a IA de Chamado assina com o nome (a aba lista "o que ela decidiu"
        # por aqui); o cérebro antigo segue "cérebro".
        autor_nome=cerebro.nome or AUTOR_CEREBRO,
        status="registrada",
    )
    analise.canal = "robo"
    if conversa_gravada:
        # Mesmo relógio das falas gravadas acima (todas antes de `agora`): a análise
        # fica sendo a mais nova e a IA não acorda pra ler o que ela mesma gravou.
        analise.created_at = analise.updated_at = agora
    session.add(analise)
    # 11/11/2026 (297650): a IA abre/retoma consulta pelo Fale conosco do ML e cita
    # o número na análise; sem ligar, ninguém trazia a conversa dela pro chamado.
    if chamados_leitura.e_ml(ch) and chamados_leitura.ligar_consulta_do_texto(ch, body.resumo):
        session.add(
            svc.registrar_sistema(
                ch,
                f"Consulta {ch.consulta_portal} do ML ligada ao chamado (citada pela IA de "
                "Chamado): o robô de leitura passa a trazer a conversa dela pra cá",
            )
        )
    replica: ChamadoMensagem | None = None
    # `esperar`+`reabrir`: o monitor antigo fechava o chamado na 1ª leitura —
    # se o caso ainda está vivo no ML (só a abertura, ou fomos nós que falamos
    # por último), o cérebro reabre pra aba mostrar que está em andamento.
    # 19/09 (ajuste): instrução NÃO reabre chamado Concluído por pessoa nem fechado
    # pela plataforma — quem quer o robô de volta num Concluído reabre pela aba
    # antes (o `/instrucao` recusa em resolvido, 422 `chamado_concluido`). Reabrir
    # sozinho continua valendo só pro que monitor/cérebro fecharam antes de 19/09.
    reabrir = body.acao == "responder" or (body.acao in ("humano", "esperar") and body.reabrir)
    if reabrir and ch.resolvido and await _cerebro_pode_reabrir(session, ch):
        session.add(svc.marcar_resolvido(ch, False, autor_nome=AUTOR_CEREBRO))
    if (
        body.acao == "responder"
        and com_instrucao
        and not ch.resolvido
        and ch.status_plataforma == svc.STATUS_ENCERRADO
    ):
        # Encerrado SEM decisão (monitor/robô disseram que a plataforma fechou) e a
        # pessoa mandou responder: o caso segue — sai do Encerrado. Ganhamos/perdemos
        # (decisão lida da API) ficam.
        ch.status_plataforma = None
        ch.status_plataforma_at = None
        session.add(
            svc.registrar_sistema(ch, "Chamado saiu de Encerrado: o robô vai responder por instrução")
        )
    if (
        body.acao != "resolver"
        and ch.status_plataforma == svc.STATUS_ENCERRADO
        and ch.status_plataforma_at is not None
        and await _plataforma_falou_depois(session, ch)
    ):
        # 25/09 (296550): a plataforma voltou a falar depois do Encerrado e a IA não
        # sugeriu fechar de novo — o caso está vivo.
        evento = svc.sair_de_encerrado(ch, "a plataforma voltou a falar depois do encerramento")
        if evento is not None:
            session.add(evento)
    if via_api:
        replica = svc.nova_mensagem(
            ch,
            texto=(body.texto_replica or "").strip(),
            tipo="replica",
            direcao="enviada",
            autor_nome=cerebro.nome or AUTOR_CEREBRO,
            status="pendente",
        )
        session.add(replica)
        await session.flush()
        await svc.enviar_mensagem(session, ch, replica)  # falha vira `falhou` + erro
    elif body.acao == "responder":
        replica = svc.nova_mensagem(
            ch,
            texto=(body.texto_replica or "").strip(),
            tipo="abertura" if not (ch.chamado or "").strip() else "replica",
            direcao="enviada",
            autor_nome=AUTOR_CEREBRO,
            status="pendente",
        )
        replica.canal = "robo"
        session.add(replica)
        await session.flush()
        if body.reanexar_abertura:
            for a in await _anexos_da_abertura(session, ch):
                session.add(
                    ChamadoAnexo(
                        chamado_id=ch.id,
                        mensagem_id=replica.id,
                        filename=a.filename,
                        content_type=a.content_type,
                        size_bytes=a.size_bytes,
                        blob=a.blob,
                        created_by=a.created_by,
                    )
                )
    if body.valor_recuperado is not None:
        # 19/09: sugestão — a pessoa confirma ao concluir (nunca mais grava direto).
        ch.valor_sugerido = body.valor_recuperado
    if body.observacao:
        atual = (ch.observacao or "").strip()
        ch.observacao = f"{atual}\n{body.observacao}" if atual else body.observacao
    if (
        body.acao == "resolver"
        and not ch.resolvido
        # Já decidido (ganhamos/perdemos lidos da API, ou Encerrado de antes): o
        # status fica como está e a sugestão de valor (acima) é tudo que o
        # `resolver` grava — sem evento repetido (19/09).
        and ch.status_plataforma not in svc.STATUS_FINAIS
        and svc.set_status_plataforma(ch, svc.STATUS_ENCERRADO)
    ):
        ch.auto_ligada = False  # não há mais a quem cobrar
        session.add(
            svc.registrar_sistema(
                ch, "Robô sugere fechar o chamado — aguardando fechamento por uma pessoa"
            )
        )
        # Tarefa presa na fila (abertura/réplica `pendente`) não faz sentido num
        # chamado que o próprio robô mandou fechar — sai da fila como `registrada`
        # (mesmo tratamento do `encerrar_chamado_por_motivo`), senão o lease a
        # entregava de novo e a coluna ficava "na fila do robô" pra sempre.
        presas = (
            await session.execute(
                select(ChamadoMensagem).where(
                    ChamadoMensagem.chamado_id == ch.id,
                    ChamadoMensagem.direcao == "enviada",
                    ChamadoMensagem.status.in_(("pendente", "segurada")),
                )
            )
        ).scalars().all()
        for presa in presas:
            presa.status = "registrada"
            # abertura cancelada usa o código que a tela Devoluções já conhece
            presa.erro = "contestacao_cancelada" if presa.tipo == "abertura" else None
        if presas:
            session.add(
                svc.registrar_sistema(
                    ch,
                    f"{len(presas)} mensagem(ns) pendente(s) na fila cancelada(s) — o robô "
                    "sugeriu fechar o chamado",
                )
            )
    await session.commit()
    await session.refresh(analise)
    aviso: str | None = None
    if body.parado:
        # 30/09 (297130): IA parada em captcha/login na tela → Threema (Cairo).
        # Depois do commit: a decisão já está salva mesmo se o Threema falhar.
        try:
            aviso = await chamados_ia_aviso.avisar(session, ch, body.parado, body.resumo)
            await session.commit()
        except Exception:
            await session.rollback()
            logger.exception("chamados_ia_aviso_falhou", chamado_id=str(ch.id))
            aviso = "aviso não saiu: erro no DaVinci"
    logger.info(
        "chamado_agent_analise",
        chamado_id=str(ch.id),
        classe=body.classe,
        acao=body.acao,
        replica=str(replica.id) if replica else None,
        cerebro=cerebro.nome,
        parado=body.parado,
        conversa_gravada=conversa_gravada,
        protocolo=body.protocolo,
    )
    return AgentAnaliseOut(
        chamado_id=ch.id,
        analise_id=analise.id,
        replica_id=replica.id if replica else None,
        resolvido=ch.resolvido,
        aviso=aviso,
        conversa_gravada=conversa_gravada,
    )


@agent_router.post("/exemplos", response_model=AgentExemplosOut)
async def agent_exemplos(
    body: AgentExemplosIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    cerebro: Annotated[_Cerebro, Depends(_cerebro)],
) -> AgentExemplosOut:
    """24/09 (Hermes): casos que já passaram pelo cérebro — conversa inteira,
    análises, e como terminaram (status oficial, valor sugerido × valor que a
    pessoa gravou ao concluir). Mais nova análise primeiro."""
    _so_cadastrado(cerebro)
    ana = (
        select(
            ChamadoMensagem.chamado_id, func.max(ChamadoMensagem.created_at).label("ult")
        )
        .where(ChamadoMensagem.tipo == "analise")
        .group_by(ChamadoMensagem.chamado_id)
        .subquery()
    )
    q = select(Chamado).join(ana, ana.c.chamado_id == Chamado.id)
    if body.desde is not None:
        q = q.where(ana.c.ult >= body.desde)
    if body.plataforma:
        plat = body.plataforma.lower()
        aceitas = _PLATAFORMA_ML if plat == "ml" else (plat,)
        q = q.where(func.lower(func.coalesce(Chamado.plataforma, "")).in_(aceitas))
    total = (await session.execute(select(func.count()).select_from(q.subquery()))).scalar_one()
    rows = (
        await session.execute(
            q.order_by(ana.c.ult.desc(), Chamado.id).offset(body.offset).limit(body.limite)
        )
    ).scalars().all()
    return AgentExemplosOut(
        total=total, chamados=[await _item_do_cerebro(session, ch) for ch in rows]
    )


@agent_router.post("/caso", response_model=AgentAnalisarOut)
async def agent_caso(
    body: AgentCasoIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    cerebro: Annotated[_Cerebro, Depends(_cerebro)],
) -> AgentAnalisarOut:
    """24/09 (Hermes): "no chamado do pedido X, vê como está / faz tal coisa" — o
    chamado pedido, no mesmo formato do `/agent/analisar`, esteja ele pendente ou
    não. Abertos primeiro, depois o mais novo; no máximo 5 (um pedido pode ter
    chamado de margem, de logística e de devolução)."""
    _so_cadastrado(cerebro)
    q = select(Chamado)
    if body.chamado_id:
        q = q.where(Chamado.id == body.chamado_id)
    if body.pedido_bling:
        q = q.where(Chamado.pedido_bling == body.pedido_bling)
    if body.chamado:
        q = q.where(Chamado.chamado == body.chamado)
    rows = (
        await session.execute(
            q.order_by(Chamado.resolvido, Chamado.created_at.desc()).limit(5)
        )
    ).scalars().all()
    return AgentAnalisarOut(chamados=[await _item_do_cerebro(session, ch) for ch in rows])


@agent_router.post("/proposta")
async def agent_proposta(
    body: AgentPropostaIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    cerebro: Annotated[_Cerebro, Depends(_cerebro)],
) -> dict:
    """14/12/2026 (Marco): o Gerente de Chamados "já marca ali o que responderia e bota no
    DaVinci". Guarda a proposta do chamado (uma por chamado: a nova troca a anterior) e mais
    nada: não é mensagem nem análise, não muda o chamado, não reacorda, não avisa ninguém. Por
    isso vale também para o cérebro desligado (`ligada = false`), que lê e não decide."""
    dono = _so_cadastrado(cerebro)
    q = select(Chamado)
    if body.chamado_id:
        q = q.where(Chamado.id == body.chamado_id)
    if body.pedido_bling:
        q = q.where(Chamado.pedido_bling == body.pedido_bling)
    if body.chamado:
        q = q.where(Chamado.chamado == body.chamado)
    ch = (
        await session.execute(q.order_by(Chamado.resolvido, Chamado.created_at.desc()).limit(1))
    ).scalar_one_or_none()
    if ch is None:
        raise HTTPException(404, detail={"code": "chamado_nao_encontrado"})
    campos = body.model_dump(exclude={"pedido_bling", "chamado", "chamado_id"})
    linha = (
        await session.execute(select(ChamadoProposta).where(ChamadoProposta.chamado_id == ch.id))
    ).scalar_one_or_none()
    if linha is None:
        linha = ChamadoProposta(chamado_id=ch.id)
        session.add(linha)
    for campo, valor in campos.items():
        setattr(linha, campo, valor)
    linha.cerebro_id, linha.cerebro_nome = dono.id, dono.nome
    linha.updated_at = datetime.now(UTC)  # a mesma proposta de novo também conta como "vista agora"
    await session.commit()
    return {"ok": True, "chamado_id": str(ch.id), "pedido_bling": ch.pedido_bling}


# 15/12/2026 — casos parecidos: quanto de cada conversa vai no resumo. Caso fechado tem
# dezenas de falas (306057: 17 nossas, 24 da plataforma, 14 instruções); o que ensina é a
# JOGADA: o que mandamos, o que a plataforma respondeu logo depois, e o que a equipe mandou.
_PARECIDO_NOSSAS_INICIO = 2
_PARECIDO_NOSSAS_FIM = 4
_PARECIDO_EQUIPE = 3
_PARECIDO_RESPOSTAS_FIM = 2
_PARECIDO_CORTE = 450


async def _parecido_out(session: AsyncSession, ch: Chamado) -> AgentParecidoOut:
    """O caso fechado como JOGADA: só o que foi dito de verdade (o que enviamos e saiu, o que
    a plataforma respondeu, a instrução de uma PESSOA). Análise, evento de sistema e lembrete
    automático ficam de fora: quem quiser o caso inteiro pede `/agent/caso`."""
    msgs = await _mensagens_do_caso(session, ch, sem_excluidas=True)
    falas: list[tuple[str, ChamadoMensagem]] = []
    for m in msgs:
        if m.direcao == "enviada" and m.status in ("enviada", "registrada"):
            falas.append(("nos", m))
        elif m.direcao == "recebida":
            falas.append(("plataforma", m))
        elif m.tipo == "instrucao" and (m.autor_nome or "sistema").strip().lower() != "sistema":
            falas.append(("equipe", m))
    falas = [(de, m) for de, m in falas if limpar_html(m.texto).strip()]
    de_quem = [de for de, _m in falas]
    i_nos = [i for i, de in enumerate(de_quem) if de == "nos"]
    i_plat = [i for i, de in enumerate(de_quem) if de == "plataforma"]
    i_equipe = [i for i, de in enumerate(de_quem) if de == "equipe"]
    if len(i_nos) > _PARECIDO_NOSSAS_INICIO + _PARECIDO_NOSSAS_FIM:
        fica_nos = i_nos[:_PARECIDO_NOSSAS_INICIO] + i_nos[-_PARECIDO_NOSSAS_FIM:]
    else:
        fica_nos = i_nos
    fica = set(fica_nos) | set(i_equipe[-_PARECIDO_EQUIPE:])
    fica |= set(i_plat[-_PARECIDO_RESPOSTAS_FIM:])
    for i in fica_nos:  # a primeira resposta da plataforma depois de cada fala nossa
        depois = next((k for k in i_plat if k > i), None)
        if depois is not None:
            fica.add(depois)
    conversa = []
    for i in sorted(fica):
        de, m = falas[i]
        texto = limpar_html(m.texto).strip()
        if len(texto) > _PARECIDO_CORTE:
            texto = texto[:_PARECIDO_CORTE].rstrip() + " […]"
        quando = m.enviada_at or m.created_at
        conversa.append(AgentParecidoMsgOut(quando=quando, de=de, tipo=m.tipo, texto=texto))
    return AgentParecidoOut(
        chamado_id=ch.id,
        pedido_bling=ch.pedido_bling,
        plataforma=ch.plataforma,
        conta=ch.conta,
        origem=ch.origem,
        produto=ch.produto,
        status_plataforma=ch.status_plataforma,
        valor=ch.valor_recuperado,
        aberto_em=ch.created_at,
        resolvido_em=ch.resolvido_at,
        nossas=len(i_nos),
        recebidas=len(i_plat),
        observacao=ch.observacao,
        conversa=conversa,
        cortada=len(conversa) < len(falas),
    )


@agent_router.post("/parecidos", response_model=AgentParecidosOut)
async def agent_parecidos(
    body: AgentParecidosIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    cerebro: Annotated[_Cerebro, Depends(_cerebro)],
) -> AgentParecidosOut:
    """15/12/2026 (Marco: "pegar o que já foi resolvido no nosso banco e deu certo como
    contexto"): os chamados FECHADOS COM VALOR da mesma plataforma e origem do caso, os ganhos
    e as perdas separados, do fechamento mais novo para o mais velho, e o placar do grupo
    inteiro. Só leitura; vale para o cérebro desligado, como o `/agent/caso`."""
    _so_cadastrado(cerebro)
    ref: Chamado | None = None
    if body.chamado_id or body.pedido_bling or body.chamado:
        q = select(Chamado)
        if body.chamado_id:
            q = q.where(Chamado.id == body.chamado_id)
        if body.pedido_bling:
            q = q.where(Chamado.pedido_bling == body.pedido_bling)
        if body.chamado:
            q = q.where(Chamado.chamado == body.chamado)
        ref = (
            await session.execute(
                q.order_by(Chamado.resolvido, Chamado.created_at.desc()).limit(1)
            )
        ).scalar_one_or_none()
        if ref is None:
            raise HTTPException(404, detail={"code": "chamado_nao_encontrado"})
    plataforma = (body.plataforma or (ref.plataforma if ref else None) or "").strip().lower()
    origem = body.origem or (ref.origem if ref else None)
    if not plataforma:
        raise HTTPException(422, detail={"code": "sem_plataforma"})
    aceitas = _PLATAFORMA_ML if plataforma in _PLATAFORMA_ML else (plataforma,)
    filtros = [
        Chamado.resolvido.is_(True),
        Chamado.valor_recuperado.is_not(None),
        Chamado.valor_recuperado != 0,
        func.lower(func.coalesce(Chamado.plataforma, "")).in_(aceitas),
    ]
    if origem:
        filtros.append(Chamado.origem == origem)
    if ref is not None:
        filtros.append(Chamado.id != ref.id)
    if body.termo:
        cru = body.termo.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        like = f"%{cru}%"
        filtros.append(
            or_(
                Chamado.observacao.ilike(like, escape="\\"),
                Chamado.produto.ilike(like, escape="\\"),
                Chamado.sku.ilike(like, escape="\\"),
                exists().where(
                    ChamadoMensagem.chamado_id == Chamado.id,
                    ChamadoMensagem.excluida_at.is_(None),
                    ChamadoMensagem.tipo != "analise",
                    ChamadoMensagem.texto.ilike(like, escape="\\"),
                ),
            )
        )
    ganho = Chamado.valor_recuperado > 0
    n_g, v_g, n_p, v_p = (
        await session.execute(
            select(
                func.count().filter(ganho),
                func.coalesce(func.sum(Chamado.valor_recuperado).filter(ganho), 0),
                func.count().filter(~ganho),
                func.coalesce(func.sum(Chamado.valor_recuperado).filter(~ganho), 0),
            ).where(*filtros)
        )
    ).one()

    async def _lado(cond) -> list[AgentParecidoOut]:
        rows = (
            await session.execute(
                select(Chamado)
                .where(*filtros, cond)
                .order_by(Chamado.resolvido_at.desc().nulls_last(), Chamado.created_at.desc())
                .limit(body.limite)
            )
        ).scalars().all()
        return [await _parecido_out(session, ch) for ch in rows]

    return AgentParecidosOut(
        plataforma=plataforma,
        origem=origem,
        termo=body.termo,
        placar=AgentParecidosPlacarOut(
            ganhos=n_g, valor_ganho=v_g, perdas=n_p, valor_perdido=-v_p
        ),
        ganhos=await _lado(ganho),
        perdas=await _lado(~ganho),
    )


# Login de loja para o Gerente de Chamados (Marco, 15/12/2026: "daria pra ele logar nas contas
# pegando os dados da loja no davinci" / "Sim, faz"). Começa pela Temu, que derruba a sessão todo
# dia; outra plataforma entra aqui depois de provada. Só o cérebro com este nome recebe senha.
# Marco, 15/12/2026: "e as outras contas q pedir ja vai chamar esse ngc pra logar" / "e ml tambem".
_LOGIN_PLATAFORMAS = frozenset({"temu", "shopee", "tiktok", "ml"})
_LOGIN_CEREBROS = frozenset({"gerente de chamados"})
_LOGIN_FUSO = ZoneInfo("America/Sao_Paulo")
# Palavra do nome da conta que é só a plataforma ("TikTok Poofy" e "poofy" são a mesma loja).
def _login_tipo(valor: str) -> str:
    """E-mail, telefone ou nome de usuário? (a mesma conta que a ferramenta do gerente faz)."""
    if "@" in valor:
        return "email"
    return "telefone" if re.fullmatch(r"\+?[\d\s().-]{8,}", valor) else "usuario"


def _login_da_loja(valor: str | None) -> str:
    """O login do cadastro como a loja espera. Marco, 15/12/2026: "vc ta botando o @tuta.com no
    final das contas de lojas pq falo q era so 1 login mas tdas la sao email". A tela Lojas guarda
    quase sempre só a parte antes do @ ("21max"): vira "21max@tuta.com", a mesma decisão do
    atendimento por e-mail (08/10/2026). Telefone fica como está. "sac@marca", sem o fim do
    domínio, não dá para completar: devolve ""."""
    valor = (valor or "").strip()
    if not valor or _login_tipo(valor) == "telefone":
        return valor
    return endereco_do_cadastro(valor)


@agent_router.post("/login-loja", response_model=AgentLoginLojaOut)
async def agent_login_loja(
    body: AgentLoginLojaIn,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
    cerebro: Annotated[_Cerebro, Depends(_cerebro)],
) -> AgentLoginLojaOut:
    """Entrega ao Gerente de Chamados o usuário e a senha de UMA loja (os da tela Lojas), para a
    ferramenta dele refazer a sessão que caiu no perfil do AdsPower. Freios, todos aqui no
    servidor: só o cérebro do gerente; só plataforma liberada; uma entrega por loja por dia; cada
    entrega fica em `chamado_login_usos` (sem a senha). A loja não precisa mais ter chamado
    aberto (Marco, 15/12/2026, "Sim, tira e sobe"): o gerente refaz também o login que os
    gerentes de loja pedem, como o da Shopee Oliveira. O usuário sai como e-mail
    (`_login_da_loja`); `tela_pede` é o que a ferramenta viu na tela."""
    dono = _so_cadastrado(cerebro)
    if (dono.nome or "").strip().lower() not in _LOGIN_CEREBROS:
        raise HTTPException(403, detail={"code": "login_so_do_gerente"})
    plataforma = body.plataforma.strip().lower()
    if plataforma in _PLATAFORMA_ML:
        plataforma = "ml"
    if plataforma not in _LOGIN_PLATAFORMAS:
        raise HTTPException(
            403,
            detail={
                "code": "login_plataforma_fechada",
                "message": "O login automático ainda não está liberado para esta plataforma.",
                "liberadas": sorted(_LOGIN_PLATAFORMAS),
            },
        )
    aceitas = _PLATAFORMA_ML if plataforma == "ml" else (plataforma,)
    lojas = (
        (
            await session.execute(
                select(StoreInfo).where(
                    func.lower(func.trim(StoreInfo.platform)).in_(aceitas),
                    func.trim(func.coalesce(StoreInfo.server, "")) == body.perfil,
                )
            )
        )
        .scalars()
        .all()
    )
    if not lojas:
        raise HTTPException(404, detail={"code": "loja_nao_encontrada"})
    if len(lojas) > 1:
        raise HTTPException(409, detail={"code": "loja_ambigua", "lojas": len(lojas)})
    loja = lojas[0]
    if not (loja.email or "").strip() or not loja.password_enc:
        raise HTTPException(404, detail={"code": "loja_sem_login"})
    usuario = _login_da_loja(loja.email)
    if not usuario:
        raise HTTPException(
            409,
            detail={
                "code": "loja_login_incompleto",
                "message": (
                    "O login do cadastro da loja é um e-mail sem o fim do domínio (sac@marca): "
                    "completar na tela Lojas."
                ),
            },
        )
    hoje = datetime.now(_LOGIN_FUSO).replace(hour=0, minute=0, second=0, microsecond=0)
    ja = (
        await session.execute(
            select(func.max(ChamadoLoginUso.created_at)).where(
                ChamadoLoginUso.store_info_id == loja.id, ChamadoLoginUso.created_at >= hoje
            )
        )
    ).scalar_one_or_none()
    if ja is not None:
        raise HTTPException(
            429,
            detail={
                "code": "login_ja_tentado_hoje",
                "message": "Esta loja já teve uma tentativa de login hoje; a próxima é amanhã.",
                "quando": ja.isoformat(),
            },
        )
    try:
        senha = decrypt(loja.password_enc)
    except Exception as exc:  # noqa: BLE001 — chave trocada ou valor antigo: sem senha, sem tentativa
        raise HTTPException(404, detail={"code": "loja_sem_login"}) from exc
    uso = ChamadoLoginUso(
        cerebro_id=dono.id,
        cerebro_nome=dono.nome,
        store_info_id=loja.id,
        plataforma=plataforma,
        perfil=body.perfil,
        conta=loja.account_name,
    )
    session.add(uso)
    await session.commit()
    logger.info(
        "chamados.login_loja_entregue",
        cerebro=dono.nome,
        store_info_id=str(loja.id),
        plataforma=plataforma,
        perfil=body.perfil,
    )
    response.headers["Cache-Control"] = "no-store"
    return AgentLoginLojaOut(
        uso_id=uso.id,
        plataforma=plataforma,
        perfil=body.perfil,
        conta=loja.account_name,
        usuario=usuario,
        senha=senha,
    )


@agent_router.post("/login-loja/resultado", response_model=AgentLoginResultadoOut)
async def agent_login_loja_resultado(
    body: AgentLoginResultadoIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    cerebro: Annotated[_Cerebro, Depends(_cerebro)],
) -> AgentLoginResultadoOut:
    """O que aconteceu depois de preencher o login (entrou, pede_codigo, captcha, recusou…):
    fica no mesmo registro da entrega. Só quem pediu grava."""
    dono = _so_cadastrado(cerebro)
    uso = await session.get(ChamadoLoginUso, body.uso_id)
    if uso is None or uso.cerebro_id != dono.id:
        raise HTTPException(404, detail={"code": "uso_nao_encontrado"})
    uso.resultado = body.resultado
    await session.commit()
    return AgentLoginResultadoOut()


# Quanto do aprendizado vai pra IA em cada passada (as mais novas).
_APRENDIZADO_ERROS = 30
_APRENDIZADO_ACERTOS = 20


@agent_router.post("/cerebro", response_model=AgentCerebroOut)
async def agent_cerebro(
    body: AgentCerebroIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    cerebro: Annotated[_Cerebro, Depends(_cerebro)],
) -> AgentCerebroOut:
    """24/09: troca de guarda. `exclusivo: true` = este cérebro passa a ser o
    único (o token antigo para de ver e de decidir); `false` devolve a vez pro
    antigo; `null` só consulta."""
    row = _so_cadastrado(cerebro)
    if body.exclusivo is not None and body.exclusivo != row.exclusivo:
        if body.exclusivo:
            outro = (
                await session.execute(
                    select(ChamadoCerebro).where(
                        ChamadoCerebro.exclusivo.is_(True),
                        ChamadoCerebro.revoked_at.is_(None),
                        ChamadoCerebro.id != row.id,
                    )
                )
            ).scalar_one_or_none()
            if outro is not None:
                raise HTTPException(
                    409, detail={"code": "outro_cerebro_exclusivo", "cerebro": outro.nome}
                )
        row.exclusivo = body.exclusivo
        await session.commit()
        logger.info("chamados_cerebro_exclusivo", cerebro=row.nome, exclusivo=row.exclusivo)
    if body.abre_ml is not None and body.abre_ml != row.abre_ml:
        row.abre_ml = body.abre_ml
        await session.commit()
        logger.info("chamados_cerebro_abre_ml", cerebro=row.nome, abre_ml=row.abre_ml)
    regras = (
        await session.execute(
            select(ChamadoIaRegra)
            .where(ChamadoIaRegra.ativa.is_(True))
            .order_by(ChamadoIaRegra.created_at)
        )
    ).scalars().all()
    # 24/09: o que a pessoa corrigiu (✗) e confirmou (✓) — mais novas primeiro
    avaliadas = (
        await session.execute(
            select(ChamadoIaAvaliacao, ChamadoMensagem, Chamado)
            .join(ChamadoMensagem, ChamadoMensagem.id == ChamadoIaAvaliacao.mensagem_id)
            .join(Chamado, Chamado.id == ChamadoIaAvaliacao.chamado_id)
            .order_by(ChamadoIaAvaliacao.updated_at.desc())
            .limit(200)
        )
    ).all()
    erradas = [x for x in avaliadas if not x[0].certo][:_APRENDIZADO_ERROS]
    certas = [x for x in avaliadas if x[0].certo][:_APRENDIZADO_ACERTOS]
    return AgentCerebroOut(
        nome=row.nome,
        exclusivo=row.exclusivo,
        abre_ml=row.abre_ml,
        ligada=row.ligada,
        last_used_at=row.last_used_at,
        legado_ignorado_at=row.legado_ignorado_at,
        regras=[
            AgentRegraOut(quando=r.quando, faca=r.faca, plataforma=r.plataforma) for r in regras
        ],
        aprendizado=[
            AgentAprendizadoOut(
                certo=av.certo,
                pedido_bling=ch.pedido_bling,
                plataforma=ch.plataforma,
                decisao=m.texto,
                correcao=av.correcao,
            )
            for av, m, ch in erradas + certas
        ],
    )


@agent_router.post(
    "/anexo",
    response_model=ChamadoAnexoOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(_agente_ou_cerebro)],
)
async def agent_anexo(
    session: Annotated[AsyncSession, Depends(get_session)],
    chamado_id: Annotated[UUID, Form()],
    file: Annotated[UploadFile, File(...)],
    mensagem_id: Annotated[UUID | None, Form()] = None,
) -> ChamadoAnexoOut:
    """Print/evidência capturado pelo robô, ligado ao chamado (e à mensagem,
    quando informada) — aparece no histórico da aba."""
    ch = await _get(session, chamado_id)
    if mensagem_id is not None:
        m = (
            await session.execute(select(ChamadoMensagem).where(ChamadoMensagem.id == mensagem_id))
        ).scalar_one_or_none()
        if m is None or m.chamado_id != ch.id:
            raise HTTPException(404, detail={"code": "chamado_mensagem_not_found"})
    raw = await file.read()
    _ler_anexo(file, raw)
    a = ChamadoAnexo(
        chamado_id=ch.id,
        mensagem_id=mensagem_id,
        filename=(file.filename or "print").strip() or "print",
        content_type=(file.content_type or "").lower(),
        size_bytes=len(raw),
        blob=raw,
    )
    session.add(a)
    await session.commit()
    await session.refresh(a)
    return _anexo_out(a)


@agent_router.get("/anexos/{anexo_id}", dependencies=[Depends(_agente_ou_cerebro)])
async def agent_get_anexo(
    anexo_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    a = (
        await session.execute(select(ChamadoAnexo).where(ChamadoAnexo.id == anexo_id))
    ).scalar_one_or_none()
    if a is not None:
        return Response(content=a.blob, media_type=a.content_type)
    # 29/09: foto da devolução que o caso lista quando o chamado não tem nenhuma
    # (`_fotos_da_devolucao`) — só de pedido que tem chamado de devolução.
    d = await session.get(DevolucaoAnexo, anexo_id)
    dev = await session.get(Devolution, d.devolution_id) if d is not None else None
    if dev is not None:
        pedido = (dev.pedido_bling or "").strip()
        dono = (
            await session.execute(
                select(Chamado.id)
                .where(
                    Chamado.origem == "devolucao",
                    or_(
                        Chamado.origem_ref == str(dev.id),
                        func.trim(Chamado.pedido_bling) == pedido if pedido else literal(False),
                    ),
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if dono is not None:
            return Response(content=d.blob, media_type=d.content_type)
    raise HTTPException(404, detail={"code": "chamado_anexo_not_found"})
