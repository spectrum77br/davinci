"""Estoque (antigo Produtos 2) › painel de estoque › "Saída" (M-252, dono 02/12/2026) — só admin.

Saída manual de estoque, até o disponível, guardando quem lançou (do login) com data e hora. No
molde da entrada (routers/estoque_entradas.py); regras e o passo a passo em
`services/estoque_saida.py`.

  POST /api/estoque/saidas         {sku, quantidade, observacao} + Idempotency-Key (8 a 100,
                                   vista antes do resto). Resposta {id, sku, quantidade, estado,
                                   texto}; estado: ok | pendente | enviando | falhou |
                                   sem_confirmacao. Recusas (nada gravado): 422 idempotency_key,
                                   quantidade, observacao, kit, nao_simples, inativo, sem_bling,
                                   nao_encontrado, sem_disponivel; 409 idempotency_velha,
                                   idempotency_conflito; 503 bling_not_connected,
                                   saldo_indisponivel; 403 admin_only.
  GET  /api/estoque/saidas?sku=    últimas saídas (do produto), mais recente primeiro, com
                                   observacao, criado_em e criado_por.

M-299 (02/12/2026):
  POST e GET também trazem `numero` ("S2", igual ao `manuais[].numero` do /stock-movements do
  ERP) e `lancada_em` (a hora em que saiu, com fuso, no formato da `manuais[].lancada_em`; sem
  ela, null — nunca a de criação). No POST ok já vem preenchida.
  GET  /api/estoque/disponivel?sku=  só admin (403 admin_only). As recusas da Saída (422 kit,
                                   nao_simples, inativo, sem_bling, nao_encontrado) e a leitura
                                   AO VIVO da Saída, nunca a cópia: {sku, fisico, reservado,
                                   disponivel, lido_em}, da mesma leitura; `disponivel` é o N com
                                   que a Saída aceita ou recusa. Em até 5 s: sem conexão, sem
                                   leitura ou lenta → 503 saldo_indisponivel ("Não consegui
                                   conferir o saldo agora. Tente de novo."). Só lê: não grava
                                   nada, não pega nem espera a trava, sem cache. 60 por minuto
                                   por pessoa (429 limite_consultas).
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_admin
from app.models import EstoqueSaida, User
from app.services import estoque_saida as svc
from app.services.quem_fez import nome_do_usuario
from app.services.rate_limit import RateLimitError, sliding_window_check

logger = structlog.get_logger()

router = APIRouter(prefix="/api/estoque/saidas", tags=["estoque"])
# M-299: GET /api/estoque/disponivel (caminho exato, fora do /saidas).
disponivel_router = APIRouter(prefix="/api/estoque", tags=["estoque"])

Admin = Annotated[User, Depends(require_admin)]
Sessao = Annotated[AsyncSession, Depends(get_session)]


class SaidaIn(BaseModel):
    # Tipos soltos de propósito: a Idempotency-Key é vista antes do resto, e cada recusa sai com
    # o código e o texto da saída (1,5, "1,5" e 100.001 → 422 `quantidade`).
    sku: Any = None
    quantidade: Any = None
    observacao: Any = None


class SaidaOut(BaseModel):
    id: UUID
    sku: str
    quantidade: int
    estado: str
    texto: str
    # M-299: o número e a hora do lançamento ("S2"; null enquanto não saiu).
    numero: str
    lancada_em: str | None


class SaidaListaOut(SaidaOut):
    observacao: str | None
    criado_em: datetime
    criado_por: str | None


def _out(s: EstoqueSaida) -> SaidaOut:
    estado, texto = svc.situacao(s)
    return SaidaOut(
        id=s.id,
        sku=s.sku,
        quantidade=s.quantidade,
        estado=estado,
        texto=texto,
        numero=svc.numero_tela(s),
        lancada_em=svc.lancada_em(s.lancada_at),
    )


def _erro(code: str, message: str, status: int = 422) -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message})


async def _client(session: AsyncSession):
    from app.services.devolution_stock_return import _get_bling_client

    client = await _get_bling_client(session)
    if client is None:
        raise _erro("bling_not_connected", svc.SEM_CONEXAO, 503)
    return client


async def _recarregar(session: AsyncSession, saida_id: UUID) -> EstoqueSaida:
    return (
        await session.execute(
            select(EstoqueSaida)
            .where(EstoqueSaida.id == saida_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


@router.post("", response_model=SaidaOut)
async def lancar(
    body: SaidaIn,
    session: Sessao,
    user: Admin,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> SaidaOut:
    chave = (idempotency_key or "").strip()
    if not (8 <= len(chave) <= 100):
        raise _erro("idempotency_key", svc.TEXTO_CHAVE)
    sku = body.sku if isinstance(body.sku, str) else ""
    # A tela repetiu o POST (clique duplo, rede): a mesma saída, sem lançar nem reler o saldo.
    # Chave de saída criada há mais de 15 min, ou com outro pedido: 409, nada lançado.
    existente = await svc.por_idem(session, chave)
    if existente is not None:
        try:
            svc.conferir_repeticao(existente, sku, body.quantidade)
        except svc.SaidaInvalidaError as exc:
            raise _erro(exc.code, exc.message, exc.status) from exc
        return _out(existente)
    if svc.quantidade_valida(body.quantidade) is None:
        raise _erro("quantidade", svc.TEXTO_QUANTIDADE)
    obs = body.observacao
    if obs is not None and not isinstance(obs, str):
        raise _erro("observacao", svc.TEXTO_OBSERVACAO)
    if len((obs or "").strip()) > svc.MAX_OBSERVACAO:
        raise _erro("observacao", svc.TEXTO_OBSERVACAO)
    client = await _client(session)
    try:
        s, nova = await svc.criar(
            session,
            client,
            idem_key=chave,
            # Quem lançou vem SEMPRE do login, nunca do corpo.
            user_id=user.id,
            user_nome=nome_do_usuario(user),
            sku=sku,
            quantidade=body.quantidade,
            observacao=obs,
        )
    except svc.SaidaInvalidaError as exc:
        await session.rollback()
        raise _erro(exc.code, exc.message, exc.status) from exc
    if nova:
        logger.info(
            "estoque_saida_criada",
            numero=s.numero,
            user=str(user.id),
            sku=s.sku,
            qtd=s.quantidade,
        )
        await svc.executar(client, s.id)
    return _out(await _recarregar(session, s.id))


@router.get("", response_model=list[SaidaListaOut])
async def listar(
    session: Sessao,
    _u: Admin,
    sku: Annotated[str | None, Query(max_length=80)] = None,
    limite: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[SaidaListaOut]:
    q = select(EstoqueSaida)
    if sku and sku.strip():
        q = q.where(func.lower(EstoqueSaida.sku) == svc.norm(sku))
    rows = (
        (await session.execute(q.order_by(EstoqueSaida.created_at.desc()).limit(limite)))
        .scalars()
        .all()
    )
    out = []
    for s in rows:
        estado, texto = svc.situacao(s)
        out.append(
            SaidaListaOut(
                id=s.id,
                sku=s.sku,
                quantidade=s.quantidade,
                estado=estado,
                texto=texto,
                numero=svc.numero_tela(s),
                lancada_em=svc.lancada_em(s.lancada_at),
                observacao=s.observacao,
                criado_em=s.created_at,
                criado_por=s.criado_por_nome,
            )
        )
    return out


# ── Disponível ao vivo (M-299) ───────────────────────────────────────────

PRAZO_DISPONIVEL_S = 5.0  # o número ou o 503, sempre dentro disto
LIMITE_DISPONIVEL_MIN = 60  # por pessoa (as janelas chamam ao abrir e após recusa)
_PRAZO_LIMITE_S = 1.0  # o contador do limite fora ou lento não barra a janela
_MAX_SKU = 200
# Leituras que passaram do prazo seguem até o fim (um token renovado no meio nunca é cortado),
# já sem ninguém esperando: a referência fica aqui até acabarem.
_LEITURAS_SOLTAS: set[asyncio.Future] = set()


class DisponivelOut(BaseModel):
    sku: str
    fisico: int
    reservado: int
    disponivel: int
    lido_em: str


def _sem_saldo() -> HTTPException:
    return _erro("saldo_indisponivel", svc.SALDO_ILEGIVEL, 503)


async def _limite_por_pessoa(user: User) -> None:
    try:
        await asyncio.wait_for(
            sliding_window_check(
                key=f"estoque:disponivel:{user.id}",
                limit=LIMITE_DISPONIVEL_MIN,
                window_seconds=60,
            ),
            timeout=_PRAZO_LIMITE_S,
        )
    except RateLimitError as exc:
        erro = _erro("limite_consultas", svc.SALDO_ILEGIVEL, 429)
        erro.headers = {"Retry-After": str(exc.retry_after)}
        raise erro from None
    except Exception as exc:  # noqa: BLE001 — contador fora do ar ou lento: segue sem limite
        logger.warning("estoque_disponivel_sem_limite", erro=type(exc).__name__)


def _soltar(leitura: asyncio.Future) -> None:
    def _fim(f: asyncio.Future) -> None:
        _LEITURAS_SOLTAS.discard(f)
        if not f.cancelled() and f.exception() is not None:
            logger.info("estoque_disponivel_leitura_atrasada_falhou")

    _LEITURAS_SOLTAS.add(leitura)
    leitura.add_done_callback(_fim)


@disponivel_router.get("/disponivel", response_model=DisponivelOut)
async def disponivel(
    session: Sessao,
    user: Admin,
    sku: Annotated[str | None, Query()] = None,
) -> DisponivelOut:
    """O disponível AO VIVO para a janela da Saída (e o físico para a da Entrada): a conferência
    do produto e a leitura da Saída (`svc.saldo_ao_vivo`), nunca a cópia. Só lê: nada é gravado
    (nem a cópia do saldo), a trava do produto não é pedida nem esperada e não há cache."""
    relogio = asyncio.get_running_loop().time
    prazo = relogio() + PRAZO_DISPONIVEL_S
    await _limite_por_pessoa(user)
    sku_txt = sku if isinstance(sku, str) and len(sku) <= _MAX_SKU else ""
    try:
        produto = await svc.produto_para_saida(session, sku_txt)
    except svc.SaidaInvalidaError as exc:
        raise _erro(exc.code, exc.message, exc.status) from exc
    sku_produto, pid = produto.sku.strip(), int(produto.bling_product_id)
    from app.services.devolution_stock_return import _get_bling_client

    try:
        client = await _get_bling_client(session)
    except Exception as exc:  # noqa: BLE001 — sem conexão = não deu para conferir
        logger.warning("estoque_disponivel_sem_conexao", erro=type(exc).__name__)
        client = None
    # Daqui em diante esta sessão não lê nem grava mais nada (e a conexão volta ao pool antes
    # da leitura lá fora).
    await session.rollback()
    if client is None:
        raise _sem_saldo()
    # A leitura pode passar do prazo e seguir sozinha: um token renovado no meio é gravado pelo
    # próprio cliente, em sessão própria; o retorno antigo gravaria na sessão desta requisição.
    if hasattr(client, "_on_refresh"):
        client._on_refresh = None
    leitura = asyncio.ensure_future(svc.saldo_ao_vivo(client, pid))
    try:
        fisico, virtual = await asyncio.wait_for(
            asyncio.shield(leitura), timeout=max(0.0, prazo - relogio())
        )
    except TimeoutError:
        logger.warning("estoque_disponivel_lento", sku=sku_produto)
        raise _sem_saldo() from None
    except svc.SaidaInvalidaError as exc:
        raise _erro(exc.code, exc.message, exc.status) from exc
    finally:
        # Passou do prazo (ou a janela desistiu): a leitura termina sozinha.
        if not leitura.done():
            _soltar(leitura)
    return DisponivelOut(
        sku=sku_produto,
        fisico=fisico,
        reservado=fisico - virtual,
        disponivel=svc.disponivel_de(fisico, virtual),
        # Com fuso, no formato da `lancada_em` (UTC até o segundo).
        lido_em=datetime.now(UTC).isoformat(timespec="seconds"),
    )
