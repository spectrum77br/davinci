"""Marketing › Lives — cadastro das lives e a porta do gravador do Mac (03/11/2026).

Eduardo, 03/11/2026: alguém cria a live no DaVinci e cola o link de compartilhar
(Shopee ou TikTok); um robô no Mac mini pega as cadastradas, grava a live
inteira e, com as gravações, a gente tira o padrão de uma boa live.

  Tela (permissão `marketing_lives` OU `marketing_criativos` — 03/12/2026: quem
  só tem `marketing_lives` vê e cadastra lives sem ver Criativos/Roteiros):
    GET    /api/marketing/lives            — a lista, mais nova primeiro
    GET    /api/marketing/lives/lojas      — lojas Shopee/TikTok pro select
    GET    /api/marketing/lives/produtos   — busca de produtos Simples do Estoque (M-997)
    GET    /api/marketing/lives/usuarios   — os usuários ativos, A–Z, pro campo Usuário (M-1033)
    POST   /api/marketing/lives            — cadastra (plataforma sai do link)
    PATCH  /api/marketing/lives/{id}       — corrige o cadastro
    POST   /api/marketing/lives/{id}/regravar — erro → aguardando de novo
    DELETE /api/marketing/lives/{id}       — só o que não está gravando/gravado
    POST   /api/marketing/lives/excluir-varios — as marcadas, cada uma como o
           DELETE de uma só (M-562, a peça comum da M-550)

  Robô (`X-Agent-Token` = MARKETING_AGENT_TOKEN, o mesmo do executor do TikTok):
    GET  /api/marketing/lives/robo/pendentes    — aguardando + gravando
    POST /api/marketing/lives/robo/{id}/estado  — status, arquivo e métricas

Só o robô muda o status. O vídeo fica no Mac; aqui vai só o caminho.

M-997 (Prévia 177, 17/12/2026; migração 0682):
  - `link_mega`: o vídeo da live no MEGA (services/link_mega: só mega.nz/file/… com a chave; 422
    com o code de lá). O gravador manda sozinho pelo /robo/{id}/estado, também numa live já
    "gravada" (um envio só com o link, sem mudar o status). A tela só grava o link enquanto o
    gravador não mandou (senão 409 `veio_do_gravador`).
  - Números e horários à mão (LiveIn/LivePatch): inicio_em, fim_em, espectadores_media,
    total_espectadores e seguidores_ganhos. O que veio da plataforma manda: a tela só grava o que o
    robô NÃO preencheu (trocar o que ele deu = 409 `veio_da_plataforma`). Os números vão para as
    chaves de `metricas` e ficam também em `metricas_manual`, para o robô não apagar: a chave que
    ele mandar com valor vence; a que ele não mandar (ou mandar vazia) fica a manual. Fim antes do
    início = 422 `fim_antes_do_inicio`; duracao_s = fim − início quando o robô não deu duração.
    O LiveOut diz em `da_plataforma` os campos que a tela não pode mudar.
  - Produtos do Estoque: `produtos_codigos` (os códigos sem a tag) e, no LiveOut, `produtos_lista`
    [{codigo, descricao}]. Só produtos Simples e ativos (services/lives_produtos; 422
    `produto_nao_simples` / `produto_nao_encontrado`). A janela busca em
    GET /api/marketing/lives/produtos?q=… (até 8, A–Z). O texto antigo `produtos` fica.

M-1033 (Prévia 184, 17/12/2026; dono: "Substituir quem apresenta pelo usuário"):
  - O Usuário da live é o `created_by`: LiveIn e LivePatch aceitam `usuario_id` (tem de existir e
    estar ativo, senão 422 `usuario_invalido`); sem ele no POST, é quem está logado (como antes).
    O LiveOut devolve o id (`created_by`) e o nome (`created_by_nome`) também no POST, no PATCH e
    no regravar.
  - GET /api/marketing/lives/usuarios: [{id, nome}] dos usuários ativos, A–Z, com a permissão de
    ver a tela (o /api/users é só do administrador).
  - O texto `apresentador` saiu da API (entrada e saída). A coluna fica no banco, guardada.
"""

import contextlib
from datetime import UTC, datetime
from typing import Annotated, Any
from urllib.parse import urlparse
from uuid import UUID
from zoneinfo import ZoneInfo

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_permission_any
from app.models import Integration, MarketingLive, User, UserStatus
from app.models.enums import IntegrationPlatform
from app.models.marketing_live import (
    STATUS_AGUARDANDO,
    STATUS_ERRO,
    STATUS_GRAVADA,
    STATUS_GRAVANDO,
    STATUS_LIVE,
)
from app.routers.marketing import _require_agent_token
from app.services import lives_produtos as lprod
from app.services.excluir_varios import LoteIn, id_uuid, responder_lote
from app.services.link_mega import com_https, erro_link_mega
from app.services.pedido_transicoes import chave_az
from app.services.quem_fez import nome_do_usuario

logger = structlog.get_logger()
router = APIRouter(prefix="/api/marketing/lives", tags=["marketing_lives"])

# `marketing_lives` primeiro: é a permissão da aba; `marketing_criativos` segue
# valendo pra quem já via a aba por ela (a aba nasceu dentro de Criativos).
_view = require_permission_any(("marketing_lives", "marketing_criativos"), "view")
_edit = require_permission_any(("marketing_lives", "marketing_criativos"), "edit")

# Hosts aceitos por plataforma. O link curto (s.shopee.com.br, shp.ee,
# vm.tiktok.com) o robô resolve na hora de gravar.
_HOSTS: dict[str, tuple[str, ...]] = {
    "shopee": ("shopee.com.br", "shp.ee"),
    "tiktok": ("tiktok.com",),
}

# O robô pode ir de um status para estes. `gravada` é final; `erro` só sai
# pela tela (regravar).
_TRANSICOES: dict[str, tuple[str, ...]] = {
    STATUS_AGUARDANDO: (STATUS_AGUARDANDO, STATUS_GRAVANDO, STATUS_GRAVADA, STATUS_ERRO),
    STATUS_GRAVANDO: (STATUS_GRAVANDO, STATUS_GRAVADA, STATUS_ERRO),
}


def plataforma_do_link(link: str) -> str | None:
    """'shopee' | 'tiktok' pelo host do link; None se não for de nenhuma."""
    try:
        u = urlparse(link.strip())
    except ValueError:
        return None
    if u.scheme not in ("http", "https"):
        return None
    host = (u.hostname or "").lower()
    for plataforma, hosts in _HOSTS.items():
        if any(host == h or host.endswith("." + h) for h in hosts):
            return plataforma
    return None


# M-997: o que a pessoa preenche à mão na janela (só vale o que o robô não preencheu).
_NUMERO_MAX = 2_000_000_000


class _CamposDaJanela(BaseModel):
    link_mega: str | None = Field(default=None, max_length=2000)
    inicio_em: datetime | None = None
    fim_em: datetime | None = None
    espectadores_media: int | None = Field(default=None, ge=0, le=_NUMERO_MAX)
    total_espectadores: int | None = Field(default=None, ge=0, le=_NUMERO_MAX)
    seguidores_ganhos: int | None = Field(default=None, ge=0, le=_NUMERO_MAX)
    produtos_codigos: list[str] | None = Field(default=None, max_length=lprod.LIMITE_PRODUTOS)


class LiveIn(_CamposDaJanela):
    link: str = Field(min_length=10, max_length=2000)
    # M-1033: o Usuário da live (vira o created_by). Sem ele, quem está logado.
    usuario_id: UUID | None = None
    integration_id: UUID | None = None
    produtos: str | None = Field(default=None, max_length=4000)
    observacao: str | None = Field(default=None, max_length=4000)


class LivePatch(_CamposDaJanela):
    link: str | None = Field(default=None, min_length=10, max_length=2000)
    # M-1033: troca o Usuário da live (o created_by).
    usuario_id: UUID | None = None
    integration_id: UUID | None = None
    produtos: str | None = Field(default=None, max_length=4000)
    observacao: str | None = Field(default=None, max_length=4000)


class ProdutoDaLive(BaseModel):
    codigo: str
    descricao: str


class LiveOut(BaseModel):
    model_config = {"from_attributes": True}

    id: UUID
    plataforma: str
    link: str
    integration_id: UUID | None
    loja: str | None
    produtos: str | None
    observacao: str | None
    status: str
    titulo: str | None
    canal: str | None
    sala_id: str | None
    inicio_em: datetime | None
    fim_em: datetime | None
    duracao_s: int | None
    arquivo: str | None
    tamanho_bytes: int | None
    metricas: dict[str, Any] | None
    erro: str | None
    robo_visto_em: datetime | None
    created_at: datetime
    # M-1033: o Usuário da live (id e nome).
    created_by: UUID | None = None
    created_by_nome: str | None = None
    # M-997
    link_mega: str | None = None
    produtos_codigos: list[str] | None = None
    produtos_lista: list[ProdutoDaLive] = Field(default_factory=list)
    # Os campos da janela que vieram da plataforma (do robô): a tela trava.
    da_plataforma: list[str] = Field(default_factory=list)


class EstadoIn(BaseModel):
    status: str
    titulo: str | None = Field(default=None, max_length=500)
    canal: str | None = Field(default=None, max_length=200)
    sala_id: str | None = Field(default=None, max_length=100)
    inicio_em: datetime | None = None
    fim_em: datetime | None = None
    duracao_s: int | None = Field(default=None, ge=0)
    arquivo: str | None = Field(default=None, max_length=1000)
    tamanho_bytes: int | None = Field(default=None, ge=0)
    metricas: dict[str, Any] | None = None
    erro: str | None = Field(default=None, max_length=2000)
    # M-997: o vídeo no MEGA, que o gravador sobe sozinho (None não apaga).
    link_mega: str | None = Field(default=None, max_length=2000)


async def _live_or_404(session: AsyncSession, live_id: UUID) -> MarketingLive:
    live = await session.get(MarketingLive, live_id)
    if live is None:
        raise HTTPException(404, detail={"code": "live_nao_encontrada"})
    return live


async def _loja(session: AsyncSession, integration_id: UUID | None, plataforma: str) -> str | None:
    """Nome da loja (guardado junto: a integração pode sumir e o nome fica)."""
    if integration_id is None:
        return None
    integ = await session.get(Integration, integration_id)
    if integ is None:
        raise HTTPException(422, detail={"code": "loja_nao_encontrada"})
    if str(integ.platform) != plataforma:
        raise HTTPException(422, detail={"code": "loja_de_outra_plataforma"})
    return integ.name


def _ativo(u: User | None) -> bool:
    """A regra de "ativo" do login: status ativo e não excluído."""
    return u is not None and u.status == UserStatus.ACTIVE and u.disabled_at is None


async def _usuario_ok(session: AsyncSession, usuario_id: UUID | None) -> User:
    """M-1033: o Usuário escolhido na janela. Tem de existir e estar ativo."""
    u = await session.get(User, usuario_id) if usuario_id is not None else None
    if not _ativo(u):
        raise HTTPException(422, detail={"code": "usuario_invalido"})
    return u


async def _nome_de(session: AsyncSession, user_id: UUID | None) -> str | None:
    """O nome do Usuário da live, como a lista mostra (users.name)."""
    if user_id is None:
        return None
    return await session.scalar(select(User.name).where(User.id == user_id))


def _link_ok(link: str) -> tuple[str, str]:
    link = link.strip()
    plataforma = plataforma_do_link(link)
    if plataforma is None:
        raise HTTPException(422, detail={"code": "link_invalido"})
    return link, plataforma


def _limpo(texto: str | None) -> str | None:
    return (texto or "").strip() or None


# ── M-997: o link do MEGA, o que veio da plataforma e o que é à mão ──────────

_SP = ZoneInfo("America/Sao_Paulo")
NUMEROS = ("espectadores_media", "total_espectadores", "seguidores_ganhos")
HORARIOS = ("inicio_em", "fim_em")
# Na ordem da janela; duracao_s entra só para a conta do Tempo.
CAMPOS_DA_JANELA = (*HORARIOS, *NUMEROS, "duracao_s", "link_mega")


def _link_mega_ok(link: str | None) -> str | None:
    """O link do MEGA como fica guardado (com https://); vazio = None. Link que não abre o vídeo
    sozinho: 422 com o code de services/link_mega."""
    texto = (link or "").strip()
    if not texto:
        return None
    problema = erro_link_mega(texto)
    if problema:
        raise HTTPException(422, detail={"code": problema[0], "mensagem": problema[1]})
    return com_https(texto)


def _com_fuso(valor: datetime | None) -> datetime | None:
    """Horário sem fuso vindo da tela é de São Paulo."""
    if valor is None or valor.tzinfo is not None:
        return valor
    return valor.replace(tzinfo=_SP)


def _do_robo(valor: Any) -> Any:
    """Horário sem fuso vindo do robô: UTC (o fuso padrão da sessão do banco, como já era
    gravado). Para comparar com o horário à mão sem TypeError (com fuso × sem fuso)."""
    if isinstance(valor, datetime) and valor.tzinfo is None:
        return valor.replace(tzinfo=UTC)
    return valor


def _minuto(valor: datetime) -> datetime:
    """A janela escreve horário até o minuto: a comparação do Fim com o Início também."""
    return valor.replace(second=0, microsecond=0)


def _manual_de(live: MarketingLive, campo: str) -> Any:
    v = (live.metricas_manual or {}).get(campo)
    if campo in HORARIOS and isinstance(v, str):
        try:
            return datetime.fromisoformat(v)
        except ValueError:
            return None
    return v


def _valor(live: MarketingLive, campo: str) -> Any:
    if campo in NUMEROS:
        return (live.metricas or {}).get(campo)
    return getattr(live, campo)


def da_plataforma(live: MarketingLive) -> list[str]:
    """Os campos da janela que têm valor e não são o que a pessoa preencheu à mão: vieram do robô
    (da plataforma, ou o link do gravador). A tela trava esses; o PATCH recusa trocar."""
    manual = live.metricas_manual or {}
    saida = []
    for campo in CAMPOS_DA_JANELA:
        atual = _valor(live, campo)
        if atual is None:
            continue
        if campo in manual and _manual_de(live, campo) == atual:
            continue
        saida.append(campo)
    return saida


def _acertar_duracao(live: MarketingLive, manual: dict[str, Any]) -> None:
    """duracao_s = fim − início quando o robô não deu a duração e algum horário é à mão. Sem nada à
    mão, nada muda (como antes)."""
    if live.duracao_s is not None and manual.get("duracao_s") != live.duracao_s:
        return  # a duração é do robô
    if not any(c in manual for c in (*HORARIOS, "duracao_s")):
        return
    if live.inicio_em and live.fim_em and _minuto(live.fim_em) >= _minuto(live.inicio_em):
        segundos = max(0, int((live.fim_em - live.inicio_em).total_seconds()))
        live.duracao_s = segundos
        manual["duracao_s"] = segundos
    elif "duracao_s" in manual:
        live.duracao_s = None
        manual.pop("duracao_s", None)


def _recusar_troca(campo: str) -> HTTPException:
    code = "veio_do_gravador" if campo == "link_mega" else "veio_da_plataforma"
    return HTTPException(409, detail={"code": code, "campo": campo})


async def _aplicar_janela(
    session: AsyncSession, live: MarketingLive, body: _CamposDaJanela
) -> None:
    """Grava na live o que veio da janela (só os campos mandados). O que o robô já deu não muda:
    mandar o mesmo valor passa; outro valor (ou vazio) = 409."""
    campos = body.model_fields_set
    plataforma = set(da_plataforma(live))
    manual: dict[str, Any] = dict(live.metricas_manual or {})
    metricas: dict[str, Any] = dict(live.metricas or {})

    if "link_mega" in campos:
        novo = _link_mega_ok(body.link_mega)
        if "link_mega" in plataforma:
            if novo != live.link_mega:
                raise _recusar_troca("link_mega")
        else:
            live.link_mega = novo
            if novo:
                manual["link_mega"] = novo
            else:
                manual.pop("link_mega", None)

    for campo in NUMEROS:
        if campo not in campos:
            continue
        novo = getattr(body, campo)
        if campo in plataforma:
            if novo != metricas.get(campo):
                raise _recusar_troca(campo)
            continue
        if novo is None:
            metricas.pop(campo, None)
            manual.pop(campo, None)
        else:
            metricas[campo] = novo
            manual[campo] = novo

    mexeu_horario = False
    for campo in HORARIOS:
        if campo not in campos:
            continue
        novo = _com_fuso(getattr(body, campo))
        if campo in plataforma:
            if novo != getattr(live, campo):
                raise _recusar_troca(campo)
            continue
        mexeu_horario = True
        setattr(live, campo, novo)
        if novo is None:
            manual.pop(campo, None)
        else:
            manual[campo] = novo.isoformat()
    if (
        mexeu_horario
        and live.inicio_em
        and live.fim_em
        and _minuto(live.fim_em) < _minuto(live.inicio_em)
    ):
        raise HTTPException(422, detail={"code": "fim_antes_do_inicio"})
    _acertar_duracao(live, manual)

    if "produtos_codigos" in campos:
        ja = dict(live.produtos_descricoes or {})
        ja = {c: ja.get(c, c) for c in (live.produtos_codigos or [])}
        try:
            codigos, descricoes = await lprod.conferir_codigos(
                session, body.produtos_codigos or [], ja
            )
        except lprod.ProdutoRecusado as e:
            raise HTTPException(422, detail={"code": e.code, "codigo": e.codigo}) from e
        except lprod.EstoqueForaError as e:
            raise HTTPException(503, detail={"code": "estoque_fora_do_ar"}) from e
        live.produtos_codigos = codigos or None
        live.produtos_descricoes = descricoes or None

    # JSONB: só troca quando mudou (o gatilho do Histórico não registra o que não mudou).
    if (metricas or None) != (live.metricas or None):
        live.metricas = metricas or None
    if (manual or None) != (live.metricas_manual or None):
        live.metricas_manual = manual or None


def _out(live: MarketingLive, nome: str | None = None) -> LiveOut:
    out = LiveOut.model_validate(live)
    out.created_by_nome = nome
    codigos = list(live.produtos_codigos or [])
    descricoes = live.produtos_descricoes or {}
    out.produtos_codigos = codigos
    out.produtos_lista = [
        ProdutoDaLive(codigo=c, descricao=descricoes.get(c) or c) for c in codigos
    ]
    out.da_plataforma = da_plataforma(live)
    return out


@router.get("", response_model=list[LiveOut])
async def listar(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_view)],
    status: Annotated[str | None, Query()] = None,
    # M-997: a tabela mostra o histórico todo.
    limit: Annotated[int, Query(ge=1, le=2000)] = 500,
) -> list[LiveOut]:
    q = (
        select(MarketingLive, User.name)
        .outerjoin(User, User.id == MarketingLive.created_by)
        .order_by(MarketingLive.created_at.desc())
        .limit(limit)
    )
    if status:
        q = q.where(MarketingLive.status == status)
    return [_out(live, nome) for live, nome in (await session.execute(q)).all()]


@router.get("/lojas")
async def lojas(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_view)],
) -> list[dict[str, str]]:
    rows = (
        await session.execute(
            select(Integration.id, Integration.name, Integration.platform)
            .where(
                Integration.platform.in_((IntegrationPlatform.SHOPEE, IntegrationPlatform.TIKTOK)),
                Integration.status == "active",
                Integration.archived_at.is_(None),
            )
            .order_by(Integration.name)
        )
    ).all()
    return [{"id": str(i), "nome": n, "plataforma": str(p)} for i, n, p in rows]


class UsuarioDaLive(BaseModel):
    id: UUID
    nome: str


@router.get("/usuarios", response_model=list[UsuarioDaLive])
async def usuarios(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_view)],
) -> list[UsuarioDaLive]:
    """M-1033: as opções do campo Usuário da janela — os usuários ativos, A–Z pelo nome. Só id e
    nome (nunca o e-mail), com a permissão de ver a tela (o /api/users é só do administrador)."""
    pessoas = (
        await session.scalars(
            select(User).where(User.status == UserStatus.ACTIVE, User.disabled_at.is_(None))
        )
    ).all()
    saida = [UsuarioDaLive(id=u.id, nome=nome_do_usuario(u)) for u in pessoas]
    return sorted(saida, key=lambda p: (chave_az(p.nome), str(p.id)))


@router.get("/produtos", response_model=list[ProdutoDaLive])
async def produtos(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_edit)],
    q: Annotated[str, Query(max_length=200)] = "",
) -> list[ProdutoDaLive]:
    """M-997: a busca da janela — até 8 produtos Simples e ativos do Estoque, A–Z pela Descrição,
    sem acento, pela Descrição ou pelo código (services/lives_produtos)."""
    try:
        cat = await lprod.catalogo(session)
    except lprod.EstoqueForaError as e:
        raise HTTPException(503, detail={"code": "estoque_fora_do_ar"}) from e
    return [ProdutoDaLive(codigo=p.codigo, descricao=p.descricao) for p in lprod.buscar(cat, q)]


@router.post("", response_model=LiveOut, status_code=201)
async def criar(
    body: LiveIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_edit)],
) -> LiveOut:
    link, plataforma = _link_ok(body.link)
    # M-1033: o Usuário escolhido; sem ele, quem está logado (como antes).
    dono = user if body.usuario_id is None else await _usuario_ok(session, body.usuario_id)
    live = MarketingLive(
        plataforma=plataforma,
        link=link,
        integration_id=body.integration_id,
        loja=await _loja(session, body.integration_id, plataforma),
        produtos=_limpo(body.produtos),
        observacao=_limpo(body.observacao),
        status=STATUS_AGUARDANDO,
        created_by=dono.id,
    )
    await _aplicar_janela(session, live, body)
    session.add(live)
    await session.commit()
    await session.refresh(live)
    logger.info("live_cadastrada", live_id=str(live.id), plataforma=plataforma)
    return _out(live, dono.name)


@router.patch("/{live_id}", response_model=LiveOut)
async def editar(
    live_id: UUID,
    body: LivePatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_edit)],
) -> LiveOut:
    live = await _live_or_404(session, live_id)
    campos = body.model_fields_set
    if "link" in campos and body.link is not None:
        if live.status != STATUS_AGUARDANDO and body.link.strip() != live.link:
            raise HTTPException(409, detail={"code": "live_ja_comecou"})
        live.link, live.plataforma = _link_ok(body.link)
    if "usuario_id" in campos:
        live.created_by = (await _usuario_ok(session, body.usuario_id)).id
    if "produtos" in campos:
        live.produtos = _limpo(body.produtos)
    if "observacao" in campos:
        live.observacao = _limpo(body.observacao)
    if "integration_id" in campos or "link" in campos:
        integ = body.integration_id if "integration_id" in campos else live.integration_id
        live.loja = await _loja(session, integ, live.plataforma)
        live.integration_id = integ
    await _aplicar_janela(session, live, body)
    await session.commit()
    await session.refresh(live)
    return _out(live, await _nome_de(session, live.created_by))


@router.post("/{live_id}/regravar", response_model=LiveOut)
async def regravar(
    live_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_edit)],
) -> LiveOut:
    """Live que deu erro volta pra fila (ex.: o link estava errado e foi corrigido)."""
    live = await _live_or_404(session, live_id)
    if live.status != STATUS_ERRO:
        raise HTTPException(409, detail={"code": "live_nao_deu_erro"})
    live.status = STATUS_AGUARDANDO
    live.erro = None
    await session.commit()
    await session.refresh(live)
    return _out(live, await _nome_de(session, live.created_by))


@router.delete("/{live_id}", status_code=204)
async def apagar(
    live_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_edit)],
) -> None:
    await _apagar_um(session, live_id)


async def _apagar_um(session: AsyncSession, live_id: UUID) -> None:
    """A exclusão de UMA live: a do DELETE acima e a de cada item do excluir
    vários (M-562). Só aguardando ou erro saem; gravando e gravada são
    recusadas. Sai só a linha do cadastro: o vídeo (quando há) fica no Mac,
    como sempre ficou.

    A linha é lida travada (FOR UPDATE): o robô que passa a live para
    "gravando" no mesmo instante espera esta exclusão acabar, ou ela espera o
    robô e já vê o status novo — a live que começou a gravar não sai."""
    live = (
        await session.execute(
            select(MarketingLive)
            .where(MarketingLive.id == live_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if live is None:
        raise HTTPException(
            404, detail={"code": "live_nao_encontrada", "mensagem": "Live não encontrada."}
        )
    if live.status not in (STATUS_AGUARDANDO, STATUS_ERRO):
        # Gravando: o robô ainda está nela. Gravada: tem arquivo no Mac e
        # métricas — apagar o cadastro perderia o elo entre os dois (e é a
        # base do pagamento das lives gravadas).
        raise HTTPException(
            409,
            detail={"code": "live_nao_apagavel", "mensagem": f"Live {live.status} não sai."},
        )
    await session.delete(live)
    await session.commit()


# ── Excluir várias (M-562) ────────────────────────────────────────────────
#
# Harry 06/12/2026, pedido do dono (regra 18): os cartões ganharam a caixinha
# e a lixeira da barra, para excluir várias de uma vez (a peça comum da M-550,
# services/excluir_varios). Cada live marcada passa pela MESMA exclusão de uma
# só (`_apagar_um`): a mesma permissão (`edit` de Lives ou de Criativos, como
# o DELETE), a mesma trava (só aguardando ou erro; gravando e gravada voltam
# recusadas com o motivo) e o mesmo efeito (só a linha do cadastro). Não é
# tudo ou nada: cada uma sai inteira ou não sai. Sem detalhe por item: o "só
# conferir" é recusado (400) sem apagar nada. O Histórico registra pelo
# gatilho da tabela, como no DELETE (nada a mais).


async def _nomes(session: AsyncSession, ids: list[str]) -> dict[str, str]:
    """O nome de cada live para a recusa: o título (ou o canal) e a plataforma."""
    uuids: list[UUID] = []
    for i in ids:
        with contextlib.suppress(ValueError, TypeError):
            uuids.append(UUID(i))
    if not uuids:
        return {}
    q = select(
        MarketingLive.id, MarketingLive.titulo, MarketingLive.canal, MarketingLive.plataforma
    ).where(MarketingLive.id.in_(uuids))
    return {
        str(i): f"{titulo or canal or 'Live sem título ainda'} ({plataforma})"
        for i, titulo, canal, plataforma in (await session.execute(q)).all()
    }


@router.post("/excluir-varios")
async def excluir_varias(
    body: LoteIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_edit)],
) -> dict[str, Any]:
    """Excluir as lives marcadas (até 1.000), cada uma como o DELETE de uma só."""

    async def fazer_um(id_: str) -> None:
        await _apagar_um(session, id_uuid(id_))

    return await responder_lote(
        body,
        fazer_um=fazer_um,
        sessao=session,
        nomes=lambda ids: _nomes(session, ids),
    )


# ── Robô do Mac ───────────────────────────────────────────────────────────


@router.get("/robo/pendentes", dependencies=[Depends(_require_agent_token)])
async def robo_pendentes(
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[dict[str, Any]]:
    """O que o gravador deve olhar: aguardando e gravando.

    `gravando` volta também: se o Mac reiniciou no meio, o robô retoma a
    gravação num arquivo novo (parte 2) em vez de largar a live.
    """
    rows = (
        (
            await session.execute(
                select(MarketingLive)
                .where(MarketingLive.status.in_((STATUS_AGUARDANDO, STATUS_GRAVANDO)))
                .order_by(MarketingLive.created_at.asc())
                .limit(50)
            )
        )
        .scalars()
        .all()
    )
    return [
        {
            "id": str(r.id),
            "plataforma": r.plataforma,
            "link": r.link,
            "status": r.status,
            "created_at": r.created_at.isoformat(),
            # M-997: o início escrito à mão não vai ao gravador (para ele, a live não começou).
            "inicio_em": (
                r.inicio_em.isoformat() if r.inicio_em and "inicio_em" in da_plataforma(r) else None
            ),
            "arquivo": r.arquivo,
        }
        for r in rows
    ]


@router.post("/robo/{live_id}/estado", dependencies=[Depends(_require_agent_token)])
async def robo_estado(
    live_id: UUID,
    body: EstadoIn,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict[str, str]:
    """O robô conta como está a live. Campo ausente (None) não apaga o que já tem.

    M-997: `link_mega` (o vídeo no MEGA) vem também depois de "gravada": numa live gravada, um
    envio com status "gravada" e o link grava só o link, sem mudar mais nada. O que a pessoa
    preencheu à mão (`metricas_manual`) fica: a chave de `metricas` que o robô manda com valor
    vence; a que ele não manda, ou manda vazia, fica a manual."""
    if body.status not in STATUS_LIVE:
        raise HTTPException(400, detail={"code": "status_invalido"})
    live = await _live_or_404(session, live_id)
    link_mega = _link_mega_ok(body.link_mega) if body.link_mega is not None else None
    manual: dict[str, Any] = dict(live.metricas_manual or {})
    if live.status == STATUS_GRAVADA and body.status == STATUS_GRAVADA and link_mega:
        live.link_mega = link_mega
        manual.pop("link_mega", None)
        live.metricas_manual = manual or None
        live.robo_visto_em = datetime.now(UTC)
        await session.commit()
        logger.info("live_link_mega", live_id=str(live_id))
        return {"status": "ok"}
    if body.status not in _TRANSICOES.get(live.status, ()):
        raise HTTPException(409, detail={"code": "transicao_invalida", "atual": live.status})
    live.status = body.status
    for campo in (
        "titulo",
        "canal",
        "sala_id",
        "inicio_em",
        "fim_em",
        "duracao_s",
        "arquivo",
        "tamanho_bytes",
    ):
        valor = _do_robo(getattr(body, campo))
        if valor is not None:
            setattr(live, campo, valor)
            # O robô deu o horário (ou a duração): é dele agora, não mais o escrito à mão.
            manual.pop(campo, None)
    if body.metricas is not None:
        metricas = dict(body.metricas)
        for chave in NUMEROS:
            if metricas.get(chave) is not None:
                # O robô deu o número: é da plataforma agora; o escrito à mão sai (um envio vazio
                # depois não traz de volta o número velho).
                manual.pop(chave, None)
            elif chave in manual:
                metricas[chave] = manual[chave]
        live.metricas = metricas
    if link_mega:
        live.link_mega = link_mega
        manual.pop("link_mega", None)
    if body.duracao_s is None:
        _acertar_duracao(live, manual)
    if (manual or None) != (live.metricas_manual or None):
        live.metricas_manual = manual or None
    if body.status == STATUS_ERRO:
        live.erro = (body.erro or "erro sem detalhe")[:2000]
    elif body.erro is not None:
        live.erro = body.erro[:2000] or None
    elif body.status == STATUS_GRAVADA:
        live.erro = None
    live.robo_visto_em = datetime.now(UTC)
    await session.commit()
    if body.status != STATUS_GRAVANDO or live.inicio_em is None:
        logger.info("live_estado", live_id=str(live_id), status=body.status)
    return {"status": "ok"}
