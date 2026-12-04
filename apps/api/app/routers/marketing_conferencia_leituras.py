"""Conferência — a porta das leituras do robô do Mac (M-435 a M-437, 04/12/2026).

Ads da Amazon, afiliados do Mercado Livre e TikTok, lidos na página da conta pelo perfil do
AdsPower. Mesmo X-Agent-Token e mesmo limite de 3 MB do executor da Shopee. A regra mora em
services/conferencia_shopee/leituras.py; as plataformas não têm nada de diferente aqui.

  POST /agent/leituras/lease                   {agente}
    → {job: null | {coleta_id, plataforma, conta, adspower_user_id, de, ate, por_item}}

    Uma leitura por vez. Ler os dias de `de` a `ate` (os dois incluídos), do mais novo para o mais
    antigo. `por_item` = a conta tem mais de um centro de custo: mandar também os itens.

  POST /agent/leituras/{coleta_id}/resultado   ResultadoIn
    → {ok, status, reagendada, disponivel_apos}

    O que não foi lido é null; o que foi lido e deu zero é 0. Bloco null não grava nada e o que já
    existe fica. Os dias lidos entram mesmo com falha: mandar junto com o status dela.
    404 coleta_nao_encontrada · 409 coleta_ja_concluida · 413 conferencia_payload_grande ·
    422 conferencia_payload_invalido (nada foi gravado: fechar a leitura mandando só status e erro).

Nunca mandar dado de comprador, cabeçalho, cookie ou token da página.
"""

import json
from datetime import UTC, date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.routers.marketing_conferencia import (
    LeaseIn,
    _corpo_limitado,
    _http,
    _require_agent_token,
)
from app.services.conferencia_shopee import fila, leituras

router = APIRouter(
    prefix="/api/marketing/conferencia-shopee/agent/leituras", tags=["marketing-conferencia"]
)

_Numero = Annotated[float, Field(ge=-1e11, le=1e11, allow_inf_nan=False)] | None


class Numeros(BaseModel):
    vendas: _Numero = None  # R$
    impressoes: _Numero = None
    cliques: _Numero = None
    pedidos: _Numero = None
    unidades: _Numero = None
    investimento: _Numero = None  # R$: o gasto em Ads ou a comissão de afiliados


class Item(Numeros):
    # Amazon: o SKU (null = anúncio sem SKU). ML: o anúncio ("MLB…"). TikTok: o id da categoria.
    model_config = ConfigDict(coerce_numbers_to_str=True)
    chave: str | None = None
    titulo: str | None = None


class Bloco(BaseModel):
    total: Numeros  # o da conta no dia, inteiro
    # [] = lido e sem item nenhum; null = não lido (conta de um centro só não precisa).
    itens: list[Item] | None = None


class Dia(BaseModel):
    dia: date
    afiliados: Bloco | None = None
    ads: Bloco | None = None  # o Ads do Mercado Livre não vem por aqui


class ResultadoIn(BaseModel):
    status: Literal[
        "ok",
        "parcial",
        "deslogada",
        "perfil_em_uso",
        "sem_automacao",
        "bloqueada",
        "interrompida",
        "erro",
    ]
    erro: str | None = None
    # A conta não tem Ads na plataforma: não é erro.
    sem_ads: bool = False
    # O número da loja que a página abriu: leitura com a loja errada não grava nada.
    loja: str | None = Field(default=None, max_length=40)
    avisos: list[str] = []
    dias: list[Dia] = []


def _agora() -> datetime:
    return datetime.now(UTC)


@router.post("/lease")
async def lease(
    body: LeaseIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    _tok: Annotated[None, Depends(_require_agent_token)],
) -> dict:
    job = await leituras.lease(session, body.agente, _agora())
    await session.commit()
    return {"job": job}


@router.post("/{coleta_id}/resultado")
async def resultado(
    coleta_id: UUID,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    _tok: Annotated[None, Depends(_require_agent_token)],
) -> dict:
    bruto = await _corpo_limitado(request)
    try:
        body = ResultadoIn.model_validate(json.loads(bruto or b"null")).model_dump()
        coleta = await leituras.registrar(session, coleta_id, **body, agora=_agora())
    except fila.FilaError as e:
        raise _http(e) from e
    except (ValueError, RecursionError) as e:
        # ValidationError é ValueError: o motivo vai sem o que o robô mandou.
        erros = (
            e.errors(include_url=False, include_input=False, include_context=False)
            if isinstance(e, ValidationError)
            else str(e)[:300]
        )
        raise HTTPException(
            422, detail={"code": "conferencia_payload_invalido", "erros": erros}
        ) from e
    await session.commit()
    na_fila = coleta.status == "pendente"
    return {
        "ok": True,
        "status": coleta.status,
        "reagendada": na_fila,
        "disponivel_apos": coleta.disponivel_apos if na_fila else None,
    }
