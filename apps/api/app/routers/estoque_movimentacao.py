"""Estoque (antigo Produtos 2) › aba Movimentação (M-253, dono 02/12/2026) — só leitura.

Pede `controle_estoque` ver e, até o ok do Eduardo ou do Thorfinn (pedido do acesso), só
administrador (403 admin_only). Por baixo, a cerca do Controle de Estoque (`_resolve_tags`, sem
parâmetro de tag): administrador vê tudo; os outros, só as suas stock_tags (sem nenhuma, 403
no_stock_tag); código fora da sua lista, exista ou não, 403 tag_not_allowed (administrador, 404
nao_encontrado). Nada guardado entre pessoas. Regras e fontes em services/estoque_movimentacao.py.

  GET /api/estoque/movimentacao?de=AAAA-MM-DD&ate=AAAA-MM-DD
      {"data": [{sku, numero, tag_envio, nome, produto_modelo, cor, produto_modelo_fabricante,
      condicao, categoria, centro_custo, situacao, tag, descricao, titulo_limpo, entrada, saida,
      saldo, reserva, pedidos_enviados, pedidos_conferidos, conferido, conferido_por,
      conferido_em}], "periodo": {de, ate},
      "tags_envio": [...]}
      (numero, tag_envio, condicao: M-379; pedidos_enviados, os números de pedido das saídas no
      período, sem repetir: M-380; pedidos_conferidos, os deles com o código conferido no próprio
      dia da saída: M-381; centro_custo, o nome do Centro de custo do produto, o escolhido ou o
      herdado, ou null: M-626; produto_modelo_fabricante, o digitado no cadastro, vazio = "", só
      para a busca: M-643; descricao, o nome gravado no cadastro, e titulo_limpo, o título limpo
      de antes, só para a busca: M-639)
  GET /api/estoque/movimentacao/entradas?sku=&de=&ate=
      [{data_hora, quem, quantidade, observacao}], mais nova primeiro
  GET /api/estoque/movimentacao/saidas?sku=&de=&ate=
      [{data_hora, quem, quantidade, observacao, pedido}], mais nova primeiro
  GET /api/estoque/conferencia?de=AAAA-MM-DD&ate=AAAA-MM-DD&centro=Mala&centro=Eletro  (M-633)
      {"de", "ate", "tags": [...], "centros": [...], "dias": [{data, pedidos: {tag: [números]}}]}
      os pedidos conferidos (a regra de pedidos_conferidos) por dia em cada tag de envio, cada
      pedido uma vez por tag, no primeiro dia; centro opcional e repetível (sem ele, todos)
      SÓ ADMINISTRADOR (dono, 11/12/2026: "a aba Conferência é só do administrador"): os outros,
      403 admin_only, também quem tem o Controle de Estoque "ver" e tag (esse lê a Movimentação)

Recusas: 422 periodo "Período inválido." (vazio, inválido ou invertido); 503
movimentacao_indisponivel "Não foi possível ler a movimentação." (ERP fora: nunca zero).
"""

from __future__ import annotations

from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_permission
from app.models import User
from app.services import estoque_movimentacao as svc

router = APIRouter(prefix="/api/estoque/movimentacao", tags=["estoque"])

Ver = Annotated[User, Depends(require_permission("controle_estoque", "view"))]
Sessao = Annotated[AsyncSession, Depends(get_session)]


def _erro(code: str, message: str, status: int) -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message})


def _entrar(user: User, de: str | None, ate: str | None) -> tuple[date, date]:
    if svc.SO_ADMINISTRADOR and not svc.admin(user):
        raise HTTPException(403, detail={"code": "admin_only"})
    dias = svc.periodo(de, ate)
    if dias is None:
        raise _erro("periodo", svc.PERIODO_INVALIDO, 422)
    return dias


def _fora(user: User) -> HTTPException:
    if svc.admin(user):
        return _erro("nao_encontrado", svc.NAO_ENCONTRADO, 404)
    return HTTPException(403, detail={"code": "tag_not_allowed"})


def _erp_fora() -> HTTPException:
    return _erro("movimentacao_indisponivel", svc.ERP_FORA, 503)


@router.get("")
async def movimentacao(
    session: Sessao,
    user: Ver,
    de: str | None = Query(None),
    ate: str | None = Query(None),
) -> dict[str, Any]:
    inicio, fim = _entrar(user, de, ate)
    try:
        data, tags_envio = await svc.lista(session, user, inicio, fim)
    except svc.ErpForaError:
        raise _erp_fora() from None
    return {
        "data": data,
        "periodo": {"de": inicio.isoformat(), "ate": fim.isoformat()},
        "tags_envio": tags_envio,
    }


async def _detalhe(
    session: AsyncSession, user: User, sku: str | None, de: str | None, ate: str | None, sinal: int
) -> list[dict]:
    inicio, fim = _entrar(user, de, ate)
    try:
        return await svc.lancamentos(session, user, sku or "", inicio, fim, sinal)
    except svc.ForaDaListaError:
        raise _fora(user) from None
    except svc.ErpForaError:
        raise _erp_fora() from None


@router.get("/entradas")
async def movimentacao_entradas(
    session: Sessao,
    user: Ver,
    sku: str | None = Query(None),
    de: str | None = Query(None),
    ate: str | None = Query(None),
) -> list[dict]:
    return await _detalhe(session, user, sku, de, ate, 1)


@router.get("/saidas")
async def movimentacao_saidas(
    session: Sessao,
    user: Ver,
    sku: str | None = Query(None),
    de: str | None = Query(None),
    ate: str | None = Query(None),
) -> list[dict]:
    return await _detalhe(session, user, sku, de, ate, -1)


# M-633: Estoque › aba Conferência — os pedidos conferidos por dia em cada armazém (tag de envio).
# Mesmas recusas da Movimentação. 11/12/2026 (dono): só o administrador lê (403 admin_only para os
# outros, antes de qualquer outra conta); a Movimentação continua de quem entra por tag.
conferencia_router = APIRouter(prefix="/api/estoque/conferencia", tags=["estoque"])


@conferencia_router.get("")
async def conferencia(
    session: Sessao,
    user: Ver,
    de: str | None = Query(None),
    ate: str | None = Query(None),
    centro: list[str] | None = Query(None),
) -> dict[str, Any]:
    if not svc.admin(user):
        raise HTTPException(403, detail={"code": "admin_only"})
    inicio, fim = _entrar(user, de, ate)
    try:
        return await svc.conferencia(session, user, inicio, fim, centro or [])
    except svc.ErpForaError:
        raise _erp_fora() from None
