"""M-306 (02/12/2026): a porta do robô da nota do Mercado Livre — SÓ LEITURA.

  POST /api/nf-bloqueio-robo/consultar
       cabeçalho  X-NF-Bloqueio-Token: <NF_BLOQUEIO_ROBO_TOKEN>
       corpo      {"pedidos": ["311870", "2000019939025126", ...]}   (até 50; 51 ou mais: 422)
       resposta   {"pedidos": [{"numero": "311870", "achado": true, "bloqueado": true,
                                "texto": "Falta o NCM: dg1021.pi"}, ...]}

Quem decide é services/nf_bloqueio_robo (a regra única da M-301, `avaliar`, sem sino). O robô
pula o pedido com `bloqueado: true` e segue com os outros; `false`, erro ou demora: como hoje
(instruções em ~/DaVinci/relatorios/mudancas_02dez/m306_robo_instrucoes.md).

ACESSO: só o robô, só esta leitura. O token é PRÓPRIO (NF_BLOQUEIO_ROBO_TOKEN no .env da api; não
serve para nenhuma outra rota, e nenhum outro token serve aqui), comparado em tempo constante.
Vazio (como nasce) = a rota recusa (503) — o deploy não abre nada. Sem o cabeçalho ou com outro
valor: 403. Não há usuário por trás.

O CORPO só é lido DEPOIS do token, com teto (413). Erro de formato (422) diz o campo e o tipo,
nunca o valor. A leitura roda numa transação SOMENTE-LEITURA, desfeita no fim, com prazo de 8 s
por consulta (o robô espera 10 s): nada é gravado, nada vai ao sino, e a resposta não leva dado de
cliente. Resposta nunca em cache.
"""

from __future__ import annotations

import secrets
from typing import Annotated

import structlog
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.services import nf_bloqueio_robo as consulta

logger = structlog.get_logger()

router = APIRouter(prefix="/api/nf-bloqueio-robo", tags=["nf_cadastro"], include_in_schema=False)

HEADER_TOKEN = "X-NF-Bloqueio-Token"  # noqa: S105 — o NOME do cabeçalho, não o token
ENDERECO = "/api/nf-bloqueio-robo/consultar"
# 50 números de até 64 letras cabem com folga (o JSON de 50 números do ML tem ~1 KB).
CORPO_MAX_BYTES = 32 * 1024
# Prazo de cada consulta no banco: o robô desiste em 10 s e segue como hoje.
PRAZO_CONSULTA_MS = 8000

_SEM_CACHE = {"Cache-Control": "no-store"}


async def _robo_autorizado(
    token: Annotated[str | None, Header(alias=HEADER_TOKEN)] = None,
) -> None:
    esperado = (get_settings().nf_bloqueio_robo_token or "").strip()
    if not esperado:
        raise HTTPException(503, detail={"code": "nf_bloqueio_robo_desligado"}, headers=_SEM_CACHE)
    enviado = (token or "").strip()
    # Em bytes: compare_digest com texto fora do ASCII levanta TypeError (500).
    if not enviado or not secrets.compare_digest(
        enviado.encode("utf-8", "surrogateescape"), esperado.encode("utf-8")
    ):
        raise HTTPException(403, detail={"code": "nf_bloqueio_robo_sem_acesso"}, headers=_SEM_CACHE)


class ConsultaIn(BaseModel):
    # O número pode vir como texto ou número do JSON (311870 → "311870").
    model_config = ConfigDict(coerce_numbers_to_str=True)

    pedidos: list[Annotated[str, StringConstraints(max_length=consulta.MAX_TAMANHO_NUMERO)]] = (
        Field(default_factory=list)
    )


async def _corpo(request: Request) -> bytes:
    """O corpo cru, com teto (413) — pelo cabeçalho e, sem ele, lendo aos pedaços."""
    declarado = request.headers.get("content-length", "")
    if declarado.isdigit() and int(declarado) > CORPO_MAX_BYTES:
        raise HTTPException(
            413, detail={"code": "corpo_grande_demais", "teto_bytes": CORPO_MAX_BYTES}
        )
    partes = bytearray()
    async for pedaco in request.stream():
        partes.extend(pedaco)
        if len(partes) > CORPO_MAX_BYTES:
            raise HTTPException(
                413, detail={"code": "corpo_grande_demais", "teto_bytes": CORPO_MAX_BYTES}
            )
    return bytes(partes)


def _validar(bruto: bytes) -> ConsultaIn:
    """JSON → ConsultaIn; 422 com o CAMPO e o tipo do erro, sem o valor recebido."""
    try:
        body = ConsultaIn.model_validate_json(bruto or b"{}")
    except ValidationError as e:
        erros = [
            {"campo": ".".join(str(p) for p in erro.get("loc", ())), "tipo": erro.get("type")}
            for erro in e.errors(include_input=False, include_url=False)[:20]
        ]
        raise HTTPException(422, detail={"code": "corpo_invalido", "erros": erros}) from None
    if len(body.pedidos) > consulta.MAX_PEDIDOS:
        raise HTTPException(
            422,
            detail={
                "code": "nf_bloqueio_robo_pedidos_demais",
                "maximo": consulta.MAX_PEDIDOS,
                "recebidos": len(body.pedidos),
            },
        )
    return body


@router.post("/consultar", dependencies=[Depends(_robo_autorizado)])
async def consultar(
    request: Request,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict:
    """Por número recebido: {numero, achado, bloqueado, texto}. Só leitura."""
    response.headers.update(_SEM_CACHE)
    body = _validar(await _corpo(request))
    try:
        await session.execute(text("SET TRANSACTION READ ONLY"))
        await session.execute(text(f"SET LOCAL statement_timeout = {PRAZO_CONSULTA_MS}"))
        pedidos = await consulta.consultar(session, body.pedidos)
    except Exception as e:  # noqa: BLE001 — o robô trata o erro como "segue como hoje"
        logger.error("nf_bloqueio_robo_falhou", erro=type(e).__name__)
        raise HTTPException(
            503, detail={"code": "nf_bloqueio_robo_falhou"}, headers=_SEM_CACHE
        ) from None
    finally:
        await session.rollback()
    return {"pedidos": pedidos}
