"""Estoque › Anúncios e Produto x Anúncio para quem não é administrador (11/12/2026).

As leituras que as duas abas fazem no ERP, pela API do DaVinci, para quem tem a permissão
`produtos` "ver" (services/estoque_anuncios, services/erp_acesso.ve_anuncios). Só leitura; gravar
continua nas rotas de sempre (/api/vinculos, /api/anuncios, /api/product-links).
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_permission
from app.models import User
from app.services import centro_custo_acesso
from app.services import estoque_anuncios as svc
from app.services import estoque_movimentacao as mov

router = APIRouter(prefix="/api/estoque-anuncios", tags=["estoque"])

Ver = Annotated[User, Depends(require_permission("produtos", "view"))]
Sessao = Annotated[AsyncSession, Depends(get_session)]


def _erp_fora() -> HTTPException:
    return HTTPException(503, detail={"code": "estoque_indisponivel", "message": svc.ERP_FORA})


async def _ler(nome: str, request: Request, cerca: svc.Cerca | None = None) -> JSONResponse:
    try:
        status, corpo = await svc.ler(nome, list(request.query_params.multi_items()), cerca)
    except mov.ErpForaError:
        raise _erp_fora() from None
    return JSONResponse(corpo, status_code=status)


async def _ler_com_centro(
    nome: str, request: Request, session: AsyncSession, user: User, cerca: svc.Cerca | None = None
) -> JSONResponse:
    """M-982 (16/12/2026): a leitura `nome`, com os produtos só dos centros de custo da pessoa
    (services/estoque_anuncios.ler_com_centro). Sem cerca de centro, a de sempre: a mesma chamada
    ao ERP e a mesma resposta."""
    centros = await centro_custo_acesso.da_pessoa(session, user)
    if centros is None:
        return await _ler(nome, request, cerca)
    try:
        status, corpo = await svc.ler_com_centro(
            nome, list(request.query_params.multi_items()), cerca, session, centros
        )
    except mov.ErpForaError:
        raise _erp_fora() from None
    return JSONResponse(corpo, status_code=status)


@router.get("/lista")
async def lista(request: Request, user: Ver, session: Sessao) -> JSONResponse:
    """Aba Anúncios: uma linha por variação de anúncio (os mesmos filtros da tela), só das contas
    da equipe de quem pede. M-982: e, das vinculadas, só as de produto dos centros de custo dela (a
    sem vínculo fica, senão ninguém vincula)."""
    return await _ler_com_centro(
        "lista", request, session, user, await svc.cerca_da_pessoa(session, user)
    )


@router.get("/venda")
async def venda(request: Request, user: Ver, session: Sessao) -> JSONResponse:
    """M-710: Estoque produto, Estoque Flex e Flex da linha que a pessoa acabou de vincular ou
    desfazer (a cópia traz o vínculo depois), como GET /api/erp-local/anuncios/venda. Só de uma
    conta da equipe de quem pede: a de fora não vai ao ERP."""
    cerca = await svc.cerca_da_pessoa(session, user)
    if cerca is not None and request.query_params.get("integration_id", "") not in cerca.contas:
        raise HTTPException(403, detail={"code": "fora_da_equipe"})
    return await _ler("venda", request)


@router.get("/codigos")
async def codigos(request: Request, user: Ver, session: Sessao) -> JSONResponse:
    """Os códigos do Filtrar de Código do anúncio / Código do produto. M-982: só os dos centros
    de custo da pessoa (a busca inteira; os 50 e o total, depois do corte)."""
    return await _ler_com_centro("codigos", request, session, user)


@router.get("/produtos")
async def produtos(request: Request, user: Ver, session: Sessao) -> JSONResponse:
    """Os produtos que o menu Vincular oferece. M-982: só os dos centros de custo da pessoa (a
    busca inteira; os 50 e o total, depois do corte)."""
    return await _ler_com_centro("produtos", request, session, user)


@router.get("/produto-anuncio")
async def produto_anuncio(request: Request, user: Ver, session: Sessao) -> JSONResponse:
    """Aba Produto x Anúncio: todas as linhas de uma vez, com as contas da equipe de quem pede.
    M-982: só as linhas de produto dos centros de custo dela."""
    return await _ler_com_centro(
        "produto-anuncio", request, session, user, await svc.cerca_da_pessoa(session, user)
    )


@router.get("/copia")
async def copia(_user: Ver) -> dict:
    """De quando é a cópia dos anúncios que o Estoque tem (depois do Atualizar): só a hora."""
    try:
        _status, corpo = await svc.ler("copia", [])
    except mov.ErpForaError:
        raise _erp_fora() from None
    foto = corpo.get("snapshot") if isinstance(corpo, dict) else None
    return {
        "snapshot": {"captured_at": foto.get("captured_at") if isinstance(foto, dict) else None}
    }


@router.post("/releitura", status_code=202)
async def releitura(_user: Ver) -> JSONResponse:
    """Pede ao Estoque a releitura da cópia dos anúncios (só o DaVinci é lido)."""
    try:
        status, corpo = await svc.pedir_releitura()
    except mov.ErpForaError:
        raise _erp_fora() from None
    return JSONResponse(corpo, status_code=status)


@router.get("/catalogo")
async def catalogo(_user: Ver) -> dict:
    """Os produtos e kits do Estoque que as duas abas usam (nome, situação, saldo); sem custo."""
    try:
        return {"products": await svc.catalogo()}
    except mov.ErpForaError:
        raise _erp_fora() from None
