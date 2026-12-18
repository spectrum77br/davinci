"""O gerente de chamados procura problema no DaVinci e cria o chamado (15/12/2026).

Marco: "tem q ver a qstao dele procurar problemas no davinci pra abrir os chamados por ele
mesmo se estiver algo deslocado se os robos n estiverem fazendo certo ou se pedirem direto
no chat tambem".

Até aqui o cérebro só abria na loja o que um robô do DaVinci ou uma pessoa já tinha posto
na fila; a linha do chamado ele não criava (`/agent/registrar` é do token antigo). Duas
rotas, as duas só para cérebro cadastrado:

- `POST /agent/achados` (só leitura): o que devia ter chamado e não tem, e o que travou.
  Quatro fontes que o DaVinci já guarda: linha do painel Reembolso com prejuízo e sem chamado
  nenhum do pedido; abertura de chamado parada há mais de um dia sem protocolo; ocorrência
  aberta na Ouvidoria dos robôs de chamados, margem e logística; avaliação de 1 a 3 estrelas
  com texto, dos últimos 30 dias, de pedido sem chamado de `vendas` (Marco, 15/12/2026, o
  caso da avaliação que falava de um perfume que a loja nem vende: "outro chamado q ele pode
  abrir"). Não julga: entrega os candidatos, e quem pensa é o gerente.
  Quinta fonte (`cobrancas`, 18/12/2026): o chamado que a devolução por peça (M-835) criou
  para cobrar a plataforma e que nunca falou com ela. Marco: "cheque por que o gerente de
  chamados ta deixando tantos casos no precisa de humano [...] faca ele conseguir oq da".
  Com a chave de envio desligada nada sai sozinho, e nenhuma fila trazia esses casos.
- `POST /agent/novo`: cria a linha do chamado de um pedido que existe no DaVinci, com o
  texto da abertura. Só o cérebro que está com a guarda E ligado (antes da troca de guarda
  responde 403, então nada muda enquanto a IA de Chamado trabalha). Mercado Livre nasce
  `pendente` e cai na fila `abrir-ml`, a mesma do robô do frete; as outras plataformas
  nascem `registrada` (fora de qualquer fila): o gerente abre na tela da loja e devolve o
  protocolo pela decisão do caso. Freios: pedido que não está no DaVinci não cria; chamado
  do mesmo pedido e origem aberto, ou criado nos últimos 30 dias, não cria outro; no
  máximo `_TETO_HORA` criados por hora.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import Text, and_, cast, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import (
    AtendimentoAvaliacaoLoja,
    Chamado,
    ChamadoAnexo,
    ChamadoMensagem,
    ChamadoPedido,
    DevolucaoRastreio,
    Devolution,
    Integration,
    OuvidoriaOcorrencia,
    OuvidoriaRobo,
    Refund,
)
from app.routers.chamados import (
    _PLATAFORMA_ML,
    _SEM_PROTOCOLO,
    _Cerebro,
    _cerebro,
    _so_cadastrado,
)
from app.schemas.chamados import Origem
from app.services import chamados as svc
from app.services import chamados_cobranca as cobranca
from app.services.chamado_frete_ml import ORIGEM as ORIGEM_FRETE

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/api/chamados/agent", tags=["chamados"])

_ABERTURA_PARADA = timedelta(hours=24)
_AREAS_DA_OUVIDORIA = ("chamados", "margem", "logistica")
_RECENTE = timedelta(days=30)
_AVALIACAO_DIAS = 30  # depois disso o comprador já não edita e a plataforma já não revê
_TETO_HORA = 6
_TEXTO_MAX = 400
_COBRANCAS_LIDAS = 500  # a ordem (prazo) é feita aqui: lê todas e devolve as `limite` primeiras


class AgentAchadosIn(BaseModel):
    dias: int = Field(default=45, ge=1, le=120)
    limite: int = Field(default=60, ge=1, le=200)


class AchadoReembolso(BaseModel):
    """Linha do painel Reembolso com prejuízo, que ninguém conferiu nem deu por resolvida,
    de um pedido que não tem chamado nenhum (aberto ou fechado)."""

    refund_id: UUID
    tipo: str | None
    data: datetime | None
    pedido_bling: str | None
    pedido_marketplace: str | None
    plataforma: str | None
    conta: str | None
    prejuizo: float
    motivo: str | None
    observacao: str | None


class AchadoAbertura(BaseModel):
    """Chamado aberto no DaVinci, sem protocolo, cuja abertura não saiu há mais de um dia."""

    chamado_id: UUID
    pedido_bling: str | None
    plataforma: str | None
    conta: str | None
    origem: str | None
    status: str
    erro: str | None
    parada_ha_horas: int


class AchadoOuvidoria(BaseModel):
    """O que um robô vigia do DaVinci encontrou e ainda está aberto."""

    robo: str
    titulo: str | None
    detalhe: str | None
    pedido: str | None
    plataforma: str | None
    conta: str | None
    aberta_em: datetime | None
    precisa_pessoa: bool


class AchadoAvaliacao(BaseModel):
    """Avaliação de 1 a 3 estrelas, com texto, de pedido sem chamado de `vendas`. Sem o nome
    do comprador: o caso é o pedido."""

    avaliacao_id: UUID
    plataforma: str
    conta: str | None
    pedido_marketplace: str | None
    estrelas: int
    texto: str | None
    avaliada_em: datetime | None
    respondida: bool
    # Shopee: EDITABLE (o comprador ainda pode mudar a nota) | HAVE_EDITED_ONCE | EXPIRED
    editavel: str | None


class AchadoCobranca(BaseModel):
    """Chamado da devolução por peça (M-835) que cobra a plataforma e ainda não falou com ela
    (18/12/2026). Com a chave `CHAMADOS_COBRANCA_PLATAFORMA_ATIVA` desligada nada sai sozinho:
    sem fala, a aba mostra "Humano — registrado à mão" e nenhuma outra fila traz o caso. O
    gerente cobra na tela da loja e grava pela decisão do caso, com a conversa; com a fala
    gravada o caso sai daqui. Ordem: o que vence primeiro; depois sem prazo; vencido por último
    (do maior valor ao menor)."""

    chamado_id: UUID
    pedido_bling: str | None
    pedido_marketplace: str | None
    plataforma: str | None
    conta: str | None
    valor_cobrado: float
    # O que cada peça cobra: código, nome, situação, valor e o que pedir (`pede`).
    pecas: list[dict] = []
    criado_em: datetime | None
    # O que a plataforma espera da loja e até quando (rastreio da devolução). Passado o prazo
    # ela decide sozinha; vencido segue pelo caminho de depois do prazo do playbook.
    acao_da_loja: str | None
    prazo: datetime | None
    vencido: bool
    videos: list[str] = []  # link do vídeo da abertura do pacote, de cada peça (MEGA)
    anexos: int  # arquivos já presos ao chamado (fotos da peça)
    ultima_analise: str | None  # a última decisão gravada no caso, se houver
    ultima_analise_em: datetime | None


class AgentAchadosOut(BaseModel):
    reembolso: list[AchadoReembolso]
    reembolso_total: int
    reembolso_prejuizo: float
    aberturas_paradas: list[AchadoAbertura]
    ouvidoria: list[AchadoOuvidoria]
    avaliacoes: list[AchadoAvaliacao] = []
    cobrancas: list[AchadoCobranca] = []
    cobrancas_total: int = 0
    cobrancas_valor: float = 0.0


def _vazio(col):
    return or_(col.is_(None), func.trim(col) == "")


def _chamado_do_pedido_sql():
    """Qualquer chamado (de qualquer origem, aberto ou fechado) do pedido da linha."""
    return or_(
        Chamado.origem_ref == cast(Refund.id, Text),
        Chamado.pedido_bling == Refund.pedido_bling,
        and_(
            ~_vazio(Refund.pedido_marketplace),
            Chamado.pedido_marketplace == Refund.pedido_marketplace,
        ),
    )


def _reembolso_sem_chamado(desde: datetime) -> list:
    return [
        Refund.prejuizo > 0,
        _vazio(Refund.chamado),
        _vazio(Refund.chamado_url),
        Refund.chamado_resolvido.is_(False),
        Refund.conferido.is_(False),
        or_(Refund.reembolso.is_(None), Refund.reembolso == 0),
        ~_vazio(Refund.pedido_bling),
        func.coalesce(Refund.data, Refund.created_at) >= desde,
        ~exists().where(_chamado_do_pedido_sql()),
        # a venda que entrou no chamado de frete de outra (services/chamado_frete_ml)
        ~exists().where(
            ChamadoPedido.pedido_bling == Refund.pedido_bling,
            ChamadoPedido.chamado_id == Chamado.id,
            Chamado.origem == ORIGEM_FRETE,
        ),
    ]


def _corta(texto: str | None) -> str | None:
    texto = (texto or "").strip()
    return texto[:_TEXTO_MAX] or None


def _cobranca_sem_fala() -> list:
    """Chamado aberto pela devolução por peça, ainda vivo, sem protocolo e sem nenhuma fala
    (nossa ou da plataforma): o que ninguém mandou à plataforma."""
    fala = exists().where(
        ChamadoMensagem.chamado_id == Chamado.id,
        ChamadoMensagem.direcao.in_(("enviada", "recebida")),
        ChamadoMensagem.excluida_at.is_(None),
    )
    return [
        Chamado.origem == "devolucao",
        Chamado.observacao.startswith(cobranca.OBS_ABERTURA, autoescape=True),
        Chamado.valor_cobrado > 0,
        Chamado.resolvido.is_(False),
        svc.NAO_ENCERRADO_SQL,
        _SEM_PROTOCOLO,
        ~fala,
    ]


def _pecas_cobradas(registro: object) -> list[dict]:
    return [
        {k: r.get(k) for k in ("codigo", "nome", "situacao", "valor", "pede")}
        for r in (registro if isinstance(registro, list) else [])
        if isinstance(r, dict)
    ]


async def _cobrancas(
    session: AsyncSession, agora: datetime, limite: int
) -> tuple[list[AchadoCobranca], int, float]:
    conds = _cobranca_sem_fala()
    total, valor = (
        await session.execute(
            select(func.count(), func.coalesce(func.sum(Chamado.valor_cobrado), 0)).where(*conds)
        )
    ).one()
    linhas = (
        await session.execute(
            select(Chamado, DevolucaoRastreio.acao_auto, DevolucaoRastreio.prazo_acao_auto)
            .outerjoin(DevolucaoRastreio, DevolucaoRastreio.pedido_bling == Chamado.pedido_bling)
            .where(*conds)
            .order_by(Chamado.created_at.desc(), Chamado.id)
            .limit(_COBRANCAS_LIDAS)
        )
    ).all()
    if not linhas:
        return [], int(total), round(float(valor or 0), 2)
    ids = [ch.id for ch, _a, _p in linhas]

    # O vídeo da abertura de cada peça cobrada (a C guarda as peças em `cobranca`).
    pecas_do_chamado = {
        ch.id: [str(r.get("peca")) for r in (ch.cobranca or []) if isinstance(r, dict)]
        for ch, _a, _p in linhas
    }
    pecas_ids: set[UUID] = set()
    for lista in pecas_do_chamado.values():
        for p in lista:
            try:
                pecas_ids.add(UUID(p))
            except ValueError:
                continue
    link_da_peca: dict[str, str] = {}
    if pecas_ids:
        for pid, link in (
            await session.execute(
                select(Devolution.id, Devolution.link_abertura).where(
                    Devolution.id.in_(sorted(pecas_ids)), ~_vazio(Devolution.link_abertura)
                )
            )
        ).all():
            link_da_peca[str(pid)] = link.strip()

    anexos = dict(
        (
            await session.execute(
                select(ChamadoAnexo.chamado_id, func.count())
                .where(ChamadoAnexo.chamado_id.in_(ids))
                .group_by(ChamadoAnexo.chamado_id)
            )
        ).all()
    )
    analises: dict[UUID, ChamadoMensagem] = {}
    for m in (
        await session.execute(
            select(ChamadoMensagem)
            .where(ChamadoMensagem.chamado_id.in_(ids), ChamadoMensagem.tipo == "analise")
            .order_by(ChamadoMensagem.created_at.desc())
        )
    ).scalars():
        analises.setdefault(m.chamado_id, m)

    out: list[AchadoCobranca] = []
    for ch, acao, prazo in linhas:
        videos: list[str] = []
        for p in pecas_do_chamado.get(ch.id, []):
            link = link_da_peca.get(p)
            if link and link not in videos:
                videos.append(link)
        ultima = analises.get(ch.id)
        out.append(
            AchadoCobranca(
                chamado_id=ch.id,
                pedido_bling=ch.pedido_bling,
                pedido_marketplace=ch.pedido_marketplace,
                plataforma=ch.plataforma,
                conta=ch.conta,
                valor_cobrado=float(ch.valor_cobrado or 0),
                pecas=_pecas_cobradas(ch.cobranca),
                criado_em=ch.created_at,
                acao_da_loja=acao,
                prazo=prazo,
                vencido=prazo is not None and prazo < agora,
                videos=videos,
                anexos=int(anexos.get(ch.id, 0)),
                ultima_analise=_corta(ultima.texto) if ultima else None,
                ultima_analise_em=ultima.created_at if ultima else None,
            )
        )

    def ordem(a: AchadoCobranca) -> tuple:
        if a.prazo is not None and not a.vencido:
            return (0, a.prazo.timestamp(), 0.0)
        if a.prazo is None:
            return (1, (a.criado_em or agora).timestamp(), 0.0)
        return (2, 0.0, -a.valor_cobrado)

    out.sort(key=ordem)
    return out[:limite], int(total), round(float(valor or 0), 2)


@router.post("/achados", response_model=AgentAchadosOut)
async def agent_achados(
    body: AgentAchadosIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    cerebro: Annotated[_Cerebro, Depends(_cerebro)],
) -> AgentAchadosOut:
    """O que devia ter chamado e não tem, e o que travou. Só lê."""
    _so_cadastrado(cerebro)
    agora = datetime.now(UTC)
    conds = _reembolso_sem_chamado(agora - timedelta(days=body.dias))
    total, prejuizo = (
        await session.execute(
            select(func.count(), func.coalesce(func.sum(Refund.prejuizo), 0)).where(*conds)
        )
    ).one()
    linhas = (
        (
            await session.execute(
                select(Refund)
                .where(*conds)
                .order_by(Refund.prejuizo.desc(), Refund.created_at.asc(), Refund.id)
                .limit(body.limite)
            )
        )
        .scalars()
        .all()
    )
    cobrancas, cobrancas_total, cobrancas_valor = await _cobrancas(session, agora, body.limite)

    paradas: dict[UUID, AchadoAbertura] = {}
    for msg, ch in (
        await session.execute(
            select(ChamadoMensagem, Chamado)
            .join(Chamado, Chamado.id == ChamadoMensagem.chamado_id)
            .where(
                ChamadoMensagem.tipo == "abertura",
                ChamadoMensagem.status != "enviada",
                ChamadoMensagem.created_at < agora - _ABERTURA_PARADA,
                Chamado.resolvido.is_(False),
                svc.NAO_ENCERRADO_SQL,
                _SEM_PROTOCOLO,
            )
            .order_by(ChamadoMensagem.created_at.desc())
            .limit(body.limite * 3)
        )
    ).all():
        if ch.id in paradas or len(paradas) >= body.limite:
            continue  # vale a abertura mais nova de cada chamado
        paradas[ch.id] = AchadoAbertura(
            chamado_id=ch.id,
            pedido_bling=ch.pedido_bling,
            plataforma=ch.plataforma,
            conta=ch.conta,
            origem=ch.origem,
            status=msg.status,
            erro=_corta(msg.erro),
            parada_ha_horas=int((agora - msg.created_at).total_seconds() // 3600),
        )

    ocorrencias = (
        await session.execute(
            select(OuvidoriaOcorrencia, OuvidoriaRobo.nome)
            .join(OuvidoriaRobo, OuvidoriaRobo.chave == OuvidoriaOcorrencia.robo_chave)
            .where(
                OuvidoriaOcorrencia.fechada_em.is_(None),
                OuvidoriaRobo.arquivado_em.is_(None),
                OuvidoriaRobo.area.in_(_AREAS_DA_OUVIDORIA),
            )
            .order_by(OuvidoriaOcorrencia.aberta_em.desc())
            .limit(body.limite)
        )
    ).all()

    avaliacoes = (
        await session.execute(
            select(AtendimentoAvaliacaoLoja, Integration.name)
            .join(Integration, Integration.id == AtendimentoAvaliacaoLoja.integration_id)
            .where(
                AtendimentoAvaliacaoLoja.estrelas <= 3,
                ~_vazio(AtendimentoAvaliacaoLoja.texto),
                ~_vazio(AtendimentoAvaliacaoLoja.pedido),
                AtendimentoAvaliacaoLoja.criado_em
                >= agora - timedelta(days=min(body.dias, _AVALIACAO_DIAS)),
                ~exists().where(
                    Chamado.origem == "vendas",
                    Chamado.pedido_marketplace == AtendimentoAvaliacaoLoja.pedido,
                ),
            )
            .order_by(AtendimentoAvaliacaoLoja.criado_em.desc())
            .limit(body.limite)
        )
    ).all()

    return AgentAchadosOut(
        avaliacoes=[
            AchadoAvaliacao(
                avaliacao_id=a.id,
                plataforma=a.plataforma,
                conta=conta,
                pedido_marketplace=a.pedido,
                estrelas=a.estrelas,
                texto=_corta(a.texto),
                avaliada_em=a.criado_em,
                respondida=bool((a.resposta_loja or "").strip()),
                editavel=a.editavel,
            )
            for a, conta in avaliacoes
        ],
        reembolso=[
            AchadoReembolso(
                refund_id=r.id,
                tipo=r.tipo,
                data=r.data,
                pedido_bling=r.pedido_bling,
                pedido_marketplace=r.pedido_marketplace,
                plataforma=r.plataforma,
                conta=r.conta,
                prejuizo=float(r.prejuizo or 0),
                motivo=r.motivo,
                observacao=_corta(r.observacao),
            )
            for r in linhas
        ],
        reembolso_total=int(total),
        reembolso_prejuizo=round(float(prejuizo or 0), 2),
        aberturas_paradas=list(paradas.values()),
        ouvidoria=[
            AchadoOuvidoria(
                robo=nome or o.robo_chave,
                titulo=_corta(o.titulo),
                detalhe=_corta(o.detalhe),
                pedido=o.pedido,
                plataforma=o.plataforma,
                conta=o.conta,
                aberta_em=o.aberta_em,
                precisa_pessoa=bool(o.precisa_pessoa),
            )
            for o, nome in ocorrencias
        ],
        cobrancas=cobrancas,
        cobrancas_total=cobrancas_total,
        cobrancas_valor=cobrancas_valor,
    )


class AgentNovoIn(BaseModel):
    """Chamado novo criado pelo gerente: por achado dele ou a pedido do Marco ou do Eduardo."""

    pedido: str = Field(min_length=1, max_length=60)
    origem: Origem
    motivo: str = Field(min_length=5, max_length=160)
    texto: str = Field(min_length=30, max_length=4000)
    refund_id: UUID | None = None
    a_pedido_de: str | None = Field(default=None, max_length=60)

    @field_validator("pedido", "motivo", "texto", "a_pedido_de")
    @classmethod
    def _limpa(cls, v: str | None) -> str | None:
        return v.strip() if isinstance(v, str) else v


class AgentNovoOut(BaseModel):
    chamado_id: UUID
    mensagem_id: UUID
    # "ml" = entrou na fila `abrir-ml`; "tela" = o gerente abre na tela da loja e devolve o
    # protocolo pela decisão do caso
    fila: str
    pedido_bling: str | None
    plataforma: str | None
    conta: str | None


def _marca(nome: str | None) -> str:
    """Começo da observação de todo chamado criado aqui: é por ele que o teto por hora conta."""
    return f"Aberto pelo {nome or 'cérebro'}"


def _com_a_guarda(cerebro: _Cerebro):
    row = _so_cadastrado(cerebro)
    if not (row.exclusivo and row.ligada):
        raise HTTPException(403, detail={"code": "cerebro_sem_guarda"})
    return row


@router.post("/novo", response_model=AgentNovoOut)
async def agent_novo(
    body: AgentNovoIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    cerebro: Annotated[_Cerebro, Depends(_cerebro)],
) -> AgentNovoOut:
    """Cria a linha do chamado e a abertura. Só o cérebro com a guarda e ligado."""
    row = _com_a_guarda(cerebro)
    agora = datetime.now(UTC)
    info = await svc.lookup_pedido(session, body.pedido)
    if info is None or not info.get("pedido_bling"):
        raise HTTPException(404, detail={"code": "chamado_pedido_nao_encontrado"})
    pedido_bling = info["pedido_bling"]

    if body.refund_id is not None:
        linha = await session.get(Refund, body.refund_id)
        if linha is None:
            raise HTTPException(404, detail={"code": "reembolso_nao_encontrado"})
        if (linha.pedido_bling or "").strip() != pedido_bling:
            raise HTTPException(422, detail={"code": "reembolso_de_outro_pedido"})
        if linha.conferido or linha.chamado_resolvido or (linha.chamado or "").strip():
            raise HTTPException(409, detail={"code": "reembolso_ja_tratado"})

    ja = (
        await session.execute(
            select(Chamado)
            .where(
                or_(
                    Chamado.pedido_bling == pedido_bling,
                    and_(  # a venda que entrou no chamado de frete de outra
                        Chamado.origem == ORIGEM_FRETE,
                        exists().where(
                            ChamadoPedido.chamado_id == Chamado.id,
                            ChamadoPedido.pedido_bling == pedido_bling,
                        ),
                    ),
                ),
                Chamado.origem == body.origem,
                or_(Chamado.resolvido.is_(False), Chamado.created_at >= agora - _RECENTE),
            )
            .order_by(Chamado.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if ja is not None:
        raise HTTPException(
            409,
            detail={
                "code": "chamado_ja_existe" if not ja.resolvido else "chamado_recente",
                "chamado_id": str(ja.id),
                "protocolo": ja.chamado,
            },
        )

    na_hora = (
        await session.execute(
            select(func.count())
            .select_from(Chamado)
            .where(
                Chamado.canal == "robo",
                Chamado.observacao.like(f"{_marca(row.nome)}%"),
                Chamado.created_at >= agora - timedelta(hours=1),
            )
        )
    ).scalar_one()
    if na_hora >= _TETO_HORA:
        raise HTTPException(429, detail={"code": "limite_de_criacao_hora", "teto": _TETO_HORA})

    quem = f" (a pedido de {body.a_pedido_de})" if body.a_pedido_de else ""
    ch = Chamado(
        pedido_bling=pedido_bling,
        pedido_marketplace=info.get("pedido_marketplace"),
        plataforma=info.get("plataforma"),
        conta=info.get("conta"),
        origem=body.origem,
        origem_ref=str(body.refund_id) if body.refund_id else None,
        canal="robo",
        observacao=f"{_marca(row.nome)}{quem}: {body.motivo}",
        data=datetime.now(svc.SAO_PAULO).date(),
    )
    await svc.preencher_do_pedido(session, ch)
    if ch.alterar_status_bling is None:
        ch.alterar_status_bling = svc.STATUS_ABERTURA_POR_ORIGEM.get(ch.origem)
    session.add(ch)
    await session.flush()
    session.add(
        svc.registrar_sistema(
            ch, f"Chamado registrado pelo {row.nome}{quem} (origem {ch.origem}): {body.motivo}"
        )
    )
    no_ml = (ch.plataforma or "").strip().lower() in _PLATAFORMA_ML
    msg = svc.nova_mensagem(
        ch,
        texto=body.texto,
        tipo="abertura",
        autor_nome=row.nome,
        status="pendente" if no_ml else "registrada",
    )
    msg.canal = "robo"
    session.add(msg)
    await session.flush()
    await session.commit()
    logger.info(
        "chamado_agent_novo",
        chamado_id=str(ch.id),
        pedido=ch.pedido_bling,
        origem=ch.origem,
        cerebro=row.nome,
        fila="ml" if no_ml else "tela",
    )
    return AgentNovoOut(
        chamado_id=ch.id,
        mensagem_id=msg.id,
        fila="ml" if no_ml else "tela",
        pedido_bling=ch.pedido_bling,
        plataforma=ch.plataforma,
        conta=ch.conta,
    )
