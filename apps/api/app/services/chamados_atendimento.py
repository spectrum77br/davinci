"""Reclamações do cliente viram chamado na tela Chamados (M-822, 13/12/2026).

O dono (12/12): toda reclamação, mediação, disputa ou devolução do cliente que o
DaVinci já lê (`atendimento_reclamacoes`: ML pela API, Shopee e TikTok pela
Logística) vira chamado de origem Atendimento em Robô — a IA de Chamado atende
sozinha. A Amazon (caso lido do e-mail) segue sem chamado.

SÓ BANCO: nada aqui fala com a plataforma. Roda dentro da rodada das reclamações
(`reclamacoes.atendimento_reclamacoes`, de 10 em 10 min, dentro da trava), com
sessão e try próprios, e SÓ com a chave CHAMADOS_ATENDIMENTO_ATIVA (nasce
desligada). Desligada, nada nasce e nada é acompanhado.

A rodada:
1. ACOMPANHA os chamados que ela abriu e seguem abertos:
   - nasceu depois um chamado de origem 'devolucao' do mesmo pedido e plataforma →
     o daqui vai para Encerrado ("Encerrado: chamado da Devolução — a contestação
     segue lá"), uma vez, e no ML passa a canal 'manual' (a leitura do claim para);
   - Shopee/TikTok: a linha foi encerrada na plataforma → Encerrado com a hora da
     plataforma, uma vez (no ML quem faz isso é o monitor e a varredura do claim);
   - a devolução que não tinha o id da plataforma ("pedido 250930ABC") ganhou o
     id → ele vira o nº do chamado.
2. CRIA no máximo `LIMITE_RODADA` chamados, prazo mais curto primeiro, só de linha
   ABERTA de ML/Shopee/TikTok que ainda não virou chamado (`chamado_aberto_em`,
   gravada ao criar: chamado excluído não volta). Pedido que já tem chamado aberto
   na mesma plataforma fica para outra rodada; nº da plataforma que já é o nº de um
   chamado (aberto ou fechado) não ganha outro.

As regras da IA para estes chamados (`_robo_atende`, a lista de trabalho, a
resposta pela mediação do ML e a recusa no Atendimento) moram em
`services/chamados.py` (`ia_atende_reclamacao`), `routers/chamados.py` e
`atendimento/enviar.py`, todas atrás da mesma chave.
"""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import UUID

import structlog
from sqlalchemy import Text, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    AtendimentoMensagem,
    AtendimentoReclamacao,
    BlingOrder,
    Chamado,
    ChamadoMensagem,
    ChamadoPedido,
    Integration,
)
from app.models.atendimento import AtendimentoConversa
from app.services import chamados as svc
from app.services.atendimento import reclamacoes, reclamacoes_devolucoes
from app.services.atendimento.constantes import (
    AUTOR_LOJA,
    CANAL_POS_VENDA,
    CANAL_RECLAMACAO,
)

logger = structlog.get_logger(__name__)

ORIGEM = svc.ORIGEM_ATENDIMENTO
REF_PREFIXO = svc.REF_ATENDIMENTO
# Só o que o Atendimento lê por API/Logística. Amazon (e-mail) fica de fora.
PLATAFORMAS = ("ml", "shopee", "tiktok")
LIMITE_RODADA = 20

EVENTO_DEVOLUCAO = f"{svc.ENCERRADO_PREFIXO}chamado da Devolução — a contestação segue lá"
AUTOR_COPIA = "Atendimento (loja)"
# Status das falas da loja no Atendimento que de fato saíram.
_FALAS_QUE_SAIRAM = ("enviada", "recebida")

MOTIVO_DESLIGADA = "o robô de reclamações do Atendimento está desligado"
MOTIVO_SEM_LOJA = "a loja desta reclamação não está mais conectada ao DaVinci"
MOTIVO_OBSERVAR = "a loja está em modo observar: quem responde é o Duoke/Seller Center"
RECUSA_NO_ATENDIMENTO = (
    "Esta reclamação é respondida pela tela Chamados. Mande a instrução por lá."
)


def _ref(rec_id: UUID) -> str:
    return f"{REF_PREFIXO}{rec_id}"


def _id_da_linha(ch: Chamado) -> UUID | None:
    try:
        return UUID((ch.origem_ref or "")[len(REF_PREFIXO):].strip())
    except ValueError:
        return None


def _na(plataforma: str | None) -> str:
    """'no Mercado Livre' / 'na Shopee' / 'no TikTok' (Nome do cadastro, M-763)."""
    nome = reclamacoes.nome_plataforma(plataforma) or (plataforma or "")
    return f"{'na' if (plataforma or '') == 'shopee' else 'no'} {nome}".strip()


def _nome_do_tipo(rec: AtendimentoReclamacao) -> str:
    if rec.plataforma in ("shopee", "tiktok"):
        return reclamacoes_devolucoes.nome_do_tipo(rec.tipo)
    return reclamacoes.NOME_TIPO.get(rec.tipo, "Reclamação")


def _numero(rec: AtendimentoReclamacao) -> str | None:
    """O id da plataforma, ou None quando a Logística ainda não o tinha."""
    externo = (rec.externo_id or "").strip()
    if not externo or externo.startswith(reclamacoes.PREFIXO_SEM_ID):
        return None
    return externo


def _quando(dt: datetime | None) -> str:
    return dt.astimezone(svc.SAO_PAULO).strftime("%d/%m/%Y %H:%M") if dt else ""


def texto_da_abertura(rec: AtendimentoReclamacao) -> str:
    """A fala de abertura da Shopee/TikTok: o que a linha tem (tipo, motivo,
    solução pedida, prazo da loja). Texto da PLATAFORMA, nunca do comprador."""
    dados = rec.dados or {}
    motivo = reclamacoes_devolucoes.motivo_legivel(rec.motivo)
    texto = f"{_nome_do_tipo(rec)} aberta {_na(rec.plataforma)}" + (
        f": {motivo}." if motivo else "."
    )
    solucao = str(dados.get("solucao") or "").strip()
    if solucao:
        texto += f" Pede: {solucao}."
    if rec.prazo_em:
        texto += f" Prazo da loja: {_quando(rec.prazo_em)}."
    return texto


# ---------------------------------------------------------------- consultas


def _chave_pedido_plataforma(pedido: str | None, plataforma: str | None) -> tuple[str, str]:
    return ((pedido or "").strip(), svc.plataforma_canonica(plataforma))


async def _pedidos_com_chamado_aberto(
    session: AsyncSession, pedidos: set[str]
) -> set[tuple[str, str]]:
    """(pedido marketplace, plataforma) que já têm chamado aberto — pelo pedido do
    marketplace ou pelo nº do Bling do mesmo pedido, no chamado ou nos pedidos a mais
    dele (`chamado_pedidos`). Plataforma vazia no chamado ocupa o pedido inteiro
    (vale a cautela: não abrir um segundo chamado do mesmo pedido)."""
    if not pedidos:
        return set()
    loja_do_numero: dict[str, str] = {
        numero.strip(): numeroloja.strip()
        for numero, numeroloja in (
            await session.execute(
                select(BlingOrder.numero, BlingOrder.numeroloja)
                # sem trim: usa o índice de `numeroloja` (a rodada é de 10 em 10 min)
                .where(BlingOrder.numeroloja.in_(sorted(pedidos)))
                .distinct()
            )
        ).all()
        if numero and numeroloja
    }
    numeros = sorted(loja_do_numero)

    def _onde(col_pm, col_pb):
        conds = [func.trim(col_pm).in_(sorted(pedidos))]
        if numeros:
            conds.append(func.trim(col_pb).in_(numeros))
        return or_(*conds)

    achados = list(
        (
            await session.execute(
                select(Chamado.pedido_marketplace, Chamado.pedido_bling, Chamado.plataforma).where(
                    Chamado.resolvido.is_(False),
                    _onde(Chamado.pedido_marketplace, Chamado.pedido_bling),
                )
            )
        ).all()
    ) + list(
        (
            await session.execute(
                select(
                    ChamadoPedido.pedido_marketplace, ChamadoPedido.pedido_bling, Chamado.plataforma
                )
                .join(Chamado, Chamado.id == ChamadoPedido.chamado_id)
                .where(
                    Chamado.resolvido.is_(False),
                    _onde(ChamadoPedido.pedido_marketplace, ChamadoPedido.pedido_bling),
                )
            )
        ).all()
    )
    ocupados: set[tuple[str, str]] = set()
    for pm, pb, plat in achados:
        chave_plat = svc.plataforma_canonica(plat)
        pm = (pm or "").strip()
        if pm in pedidos:
            ocupados.add((pm, chave_plat))
        pb = (pb or "").strip()
        if pb in loja_do_numero:
            ocupados.add((loja_do_numero[pb], chave_plat))
    return ocupados


async def _numeros_com_chamado(session: AsyncSession, numeros: set[str]) -> set[str]:
    """Os nºs da plataforma (claim, return_sn, return_id) que já são o nº de algum
    chamado, ABERTO OU FECHADO: o caso já foi tratado por alguém (ex.: o chamado da
    Devolução que uma pessoa concluiu) e não ganha um segundo chamado em que a IA
    responderia de novo."""
    if not numeros:
        return set()
    return {
        (n or "").strip()
        for n in (
            await session.execute(
                select(Chamado.chamado).where(func.trim(Chamado.chamado).in_(sorted(numeros)))
            )
        ).scalars()
    }


def _ocupado(ocupados: set[tuple[str, str]], pedido: str, plataforma: str) -> bool:
    return (pedido, svc.plataforma_canonica(plataforma)) in ocupados or (pedido, "") in ocupados


async def reclamacao_do_chamado(
    session: AsyncSession, ch: Chamado
) -> AtendimentoReclamacao | None:
    rid = _id_da_linha(ch)
    return await session.get(AtendimentoReclamacao, rid) if rid is not None else None


# ---------------------------------------------------------------- criar


async def _copiar_falas_da_loja(
    session: AsyncSession, ch: Chamado, rec: AtendimentoReclamacao
) -> int:
    """ML: só as falas da LOJA da conversa 'reclamacao', na hora em que saíram. As do
    comprador e do mediador NÃO: a varredura das :25 lê o claim de todo chamado canal
    'api' do ML (`chamados_devolucao_sync`), e copiar aqui duplicaria as falas — as da
    loja (`respondent`) ela pula."""
    if rec.conversa_id is None:
        return 0
    conversa = await session.get(AtendimentoConversa, rec.conversa_id)
    if conversa is None or conversa.canal != CANAL_RECLAMACAO:
        return 0
    falas = (
        (
            await session.execute(
                select(AtendimentoMensagem)
                .where(
                    AtendimentoMensagem.conversa_id == conversa.id,
                    AtendimentoMensagem.autor == AUTOR_LOJA,
                    AtendimentoMensagem.status.in_(_FALAS_QUE_SAIRAM),
                    AtendimentoMensagem.enviada_em.is_not(None),
                )
                .order_by(AtendimentoMensagem.enviada_em, AtendimentoMensagem.id)
            )
        )
        .scalars()
        .all()
    )
    copiadas = 0
    for m in falas:
        texto = (m.texto or "").strip()
        if not texto:
            continue
        msg = svc.nova_mensagem(
            ch,
            texto=texto,
            tipo="historico",
            direcao="enviada",
            autor_nome=AUTOR_COPIA,
            autor_id=m.autor_user_id,
            status="registrada",
        )
        msg.created_at = msg.enviada_at = m.enviada_em
        session.add(msg)
        copiadas += 1
    return copiadas


async def _criar_um(
    session: AsyncSession, rec: AtendimentoReclamacao, agora: datetime
) -> Chamado:
    integ = (
        await session.get(Integration, rec.integration_id) if rec.integration_id else None
    )
    numero = _numero(rec)
    ml = rec.plataforma == "ml"
    ch = Chamado(
        data=agora.astimezone(svc.SAO_PAULO).date(),
        pedido_marketplace=(rec.pedido_marketplace or "").strip() or None,
        plataforma=rec.plataforma,
        # A conta é a da loja da reclamação; o espelho do pedido só completa o vazio.
        conta=((integ.name or "").strip() or None) if integ is not None else None,
        origem=ORIGEM,
        origem_ref=_ref(rec.id),
        chamado=numero,
        canal="api" if ml else "robo",
    )
    await svc.preencher_do_pedido(session, ch)
    session.add(ch)
    await session.flush()
    session.add(
        svc.registrar_sistema(
            ch,
            f"Chamado aberto pelo robô de reclamações do Atendimento: {_nome_do_tipo(rec)}"
            f"{(' ' + numero) if numero else ''} {_na(rec.plataforma)}",
        )
    )
    if ml:
        await _copiar_falas_da_loja(session, ch, rec)
    else:
        abertura = svc.nova_mensagem(
            ch,
            texto=texto_da_abertura(rec),
            tipo="resposta",
            direcao="recebida",
            autor_nome=reclamacoes.nome_plataforma(rec.plataforma) or rec.plataforma,
            status="registrada",
        )
        abertura.created_at = abertura.enviada_at = rec.aberta_em or agora
        session.add(abertura)
    rec.chamado_aberto_em = agora
    return ch


async def criar(
    session: AsyncSession, *, agora: datetime, limite: int = LIMITE_RODADA
) -> dict:
    """No máximo `limite` chamados novos, do prazo mais curto ao mais longo (sem
    prazo por último). NÃO commita."""
    candidatas = (
        (
            await session.execute(
                select(AtendimentoReclamacao)
                .where(
                    AtendimentoReclamacao.encerrada_em.is_(None),
                    AtendimentoReclamacao.plataforma.in_(PLATAFORMAS),
                    AtendimentoReclamacao.chamado_aberto_em.is_(None),
                )
                .order_by(
                    AtendimentoReclamacao.prazo_em.asc().nulls_last(),
                    AtendimentoReclamacao.aberta_em.asc().nulls_last(),
                    AtendimentoReclamacao.id,
                )
            )
        )
        .scalars()
        .all()
    )
    pedidos = {(r.pedido_marketplace or "").strip() for r in candidatas} - {""}
    ocupados = await _pedidos_com_chamado_aberto(session, pedidos)
    tratados = await _numeros_com_chamado(
        session, {n for r in candidatas if (n := _numero(r))}
    )
    criados: list[Chamado] = []
    esperando = ja_tratados = 0
    for rec in candidatas:
        if len(criados) >= limite:
            break
        if _numero(rec) in tratados:
            ja_tratados += 1
            continue
        pedido = (rec.pedido_marketplace or "").strip()
        if pedido and _ocupado(ocupados, pedido, rec.plataforma):
            esperando += 1
            continue
        criados.append(await _criar_um(session, rec, agora))
        if pedido:
            ocupados.add(_chave_pedido_plataforma(pedido, rec.plataforma))
    return {
        "criados": len(criados),
        "esperando": esperando,
        "ja_tratados": ja_tratados,
        "na_fila": max(len(candidatas) - len(criados) - esperando - ja_tratados, 0),
        "ids": [str(c.id) for c in criados],
    }


# ---------------------------------------------------------------- acompanhar


def _texto_encerrada(rec: AtendimentoReclamacao) -> str:
    return f"{_nome_do_tipo(rec)} encerrada {_na(rec.plataforma)} — aguardando fechamento"


def _texto_numero(numero: str, rec: AtendimentoReclamacao) -> str:
    return f"Nº {numero} {_na(rec.plataforma)} anotado pela leitura das devoluções"


async def acompanhar(session: AsyncSession, *, agora: datetime) -> dict:
    """Os chamados abertos pelo robô que seguem abertos (ver o topo). NÃO commita."""
    abertos = (
        (
            await session.execute(
                select(Chamado).where(
                    svc.do_robo_de_reclamacoes_sql(), Chamado.resolvido.is_(False)
                )
            )
        )
        .scalars()
        .all()
    )
    resumo = {"acompanhados": len(abertos), "devolucao": 0, "encerrados": 0, "numeros": 0}
    if not abertos:
        return resumo
    ids_das_linhas = [_id_da_linha(ch) for ch in abertos]
    linhas = {
        r.id: r
        for r in (
            await session.execute(
                select(AtendimentoReclamacao).where(
                    AtendimentoReclamacao.id.in_([i for i in ids_das_linhas if i is not None])
                )
            )
        ).scalars()
    }
    eventos = {
        (cid, texto)
        for cid, texto in (
            await session.execute(
                select(ChamadoMensagem.chamado_id, ChamadoMensagem.texto).where(
                    ChamadoMensagem.chamado_id.in_([ch.id for ch in abertos]),
                    ChamadoMensagem.direcao == "sistema",
                )
            )
        ).all()
    }
    # O chamado da Devolução do mesmo pedido (pelo pedido do marketplace ou do Bling).
    pms = {(ch.pedido_marketplace or "").strip() for ch in abertos} - {""}
    pbs = {(ch.pedido_bling or "").strip() for ch in abertos} - {""}
    devolucoes = []
    if pms or pbs:
        conds = []
        if pms:
            conds.append(func.trim(Chamado.pedido_marketplace).in_(sorted(pms)))
        if pbs:
            conds.append(func.trim(Chamado.pedido_bling).in_(sorted(pbs)))
        devolucoes = (
            await session.execute(
                select(
                    Chamado.pedido_marketplace,
                    Chamado.pedido_bling,
                    Chamado.plataforma,
                    Chamado.created_at,
                ).where(Chamado.origem == "devolucao", or_(*conds))
            )
        ).all()

    def _devolucao_depois(ch: Chamado) -> bool:
        pm = (ch.pedido_marketplace or "").strip()
        pb = (ch.pedido_bling or "").strip()
        plat = svc.plataforma_canonica(ch.plataforma)
        for d_pm, d_pb, d_plat, d_criado in devolucoes:
            mesmo_pedido = (pm and (d_pm or "").strip() == pm) or (
                pb and (d_pb or "").strip() == pb
            )
            d_chave = svc.plataforma_canonica(d_plat)
            if mesmo_pedido and d_chave in ("", plat) and d_criado > ch.created_at:
                return True
        return False

    for ch in abertos:
        rec = linhas.get(_id_da_linha(ch))
        if _devolucao_depois(ch):
            if (ch.id, EVENTO_DEVOLUCAO) in eventos:
                continue
            if ch.status_plataforma not in svc.STATUS_FINAIS:
                svc.set_status_plataforma(ch, svc.STATUS_ENCERRADO, agora)
            ch.auto_ligada = False
            if svc._eh_ml(ch) and ch.canal == "api":
                ch.canal = "manual"  # a leitura do claim (monitor e varredura) para
            await _tirar_da_fila(session, ch)
            session.add(svc.registrar_sistema(ch, EVENTO_DEVOLUCAO))
            resumo["devolucao"] += 1
            continue
        if rec is None:
            continue
        numero = _numero(rec)
        if numero and not (ch.chamado or "").strip():
            ch.chamado = numero
            session.add(svc.registrar_sistema(ch, _texto_numero(numero, rec)))
            resumo["numeros"] += 1
        if (
            rec.plataforma in ("shopee", "tiktok")
            and rec.encerrada_em is not None
            and ch.status_plataforma not in svc.STATUS_FINAIS
            and (ch.id, _texto_encerrada(rec)) not in eventos
        ):
            svc.set_status_plataforma(ch, svc.STATUS_ENCERRADO, rec.encerrada_em)
            ch.auto_ligada = False
            session.add(svc.registrar_sistema(ch, _texto_encerrada(rec)))
            resumo["encerrados"] += 1
    return resumo


async def _tirar_da_fila(session: AsyncSession, ch: Chamado) -> None:
    """A contestação segue no chamado da Devolução: a réplica que a IA deixou na fila
    do robô de navegador sai como `registrada` (mesmo tratamento do `resolver` da IA),
    senão o lease ainda a entregava."""
    presas = (
        (
            await session.execute(
                select(ChamadoMensagem).where(
                    ChamadoMensagem.chamado_id == ch.id,
                    ChamadoMensagem.direcao == "enviada",
                    ChamadoMensagem.status.in_(("pendente", "segurada")),
                )
            )
        )
        .scalars()
        .all()
    )
    for presa in presas:
        presa.status = "registrada"
        presa.erro = None


# ---------------------------------------------------------------- a rodada


async def rodada(
    session: AsyncSession, *, agora: datetime | None = None, limite: int = LIMITE_RODADA
) -> dict | None:
    """A passada do cron das reclamações. Só com a chave; commita no fim."""
    if not svc.atendimento_ativa():
        return None
    agora = agora or datetime.now(UTC)
    resumo = await acompanhar(session, agora=agora)
    novos = await criar(session, agora=agora, limite=limite)
    await session.commit()
    resumo.update({k: v for k, v in novos.items() if k != "ids"})
    logger.info("chamados_atendimento_rodada", **resumo)
    return resumo


# ---------------------------------------------------------------- a IA e o Atendimento


async def motivo_ia_nao_responde(session: AsyncSession, ch: Chamado) -> str | None:
    """Por que a IA de Chamado NÃO responde este chamado do robô de reclamações
    (None = pode, ou o chamado não é do robô). A mesma régua do Atendimento: com a
    loja em `observar` quem responde é o Duoke/Seller Center, e a IA também recusa."""
    if not svc.do_robo_de_reclamacoes(ch):
        return None
    if not svc.atendimento_ativa():
        return MOTIVO_DESLIGADA
    rec = await reclamacao_do_chamado(session, ch)
    if rec is None or rec.integration_id is None:
        return MOTIVO_SEM_LOJA
    from app.services.atendimento import enviar  # lazy: enviar importa meio Atendimento

    integration, canal = await enviar._loja_da_conversa(
        session, SimpleNamespace(integration_id=rec.integration_id), caixa=CANAL_POS_VENDA
    )
    if integration is None:
        return MOTIVO_SEM_LOJA
    if canal is None:
        return MOTIVO_OBSERVAR
    return None


async def conversa_respondida_nos_chamados(session: AsyncSession, conversa_id: UUID) -> bool:
    """A reclamação desta conversa tem chamado aberto pelo robô (M-822)? Então quem
    responde é a tela Chamados. Só com a chave ligada."""
    if not svc.atendimento_ativa():
        return False
    achado = (
        await session.execute(
            select(Chamado.id)
            .join(
                AtendimentoReclamacao,
                Chamado.origem_ref
                == func.concat(REF_PREFIXO, cast(AtendimentoReclamacao.id, Text)),
            )
            .where(
                AtendimentoReclamacao.conversa_id == conversa_id,
                Chamado.origem == ORIGEM,
                Chamado.resolvido.is_(False),
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    return achado is not None
