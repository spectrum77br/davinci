"""Estoque › aba Produtos só para consultar (05/12/2026) — só leitura, sem custo.

  GET /api/estoque/consulta   (permissão `estoque_produtos` ver; só as tags de estoque da pessoa)
      {"data": [{sku, kit, numero, tag_envio, nome, descricao, produto_modelo, cor,
      produto_modelo_fabricante, condicao, categoria, disponivel, fotos, videos, linha}],
      "tags_envio": [...]}
      (produto_modelo_fabricante: o digitado no cadastro, vazio = "", só para a busca: M-643)

Recusas: 403 no_stock_tag (pessoa sem tag de estoque); 503 consulta_indisponivel (ERP fora: nunca
zero). Regras e fontes em services/estoque_consulta.py.

11/12/2026 (dono, para o pessoal de vendas): a PÁGINA do produto dessa aba. A caixinha do grupo na
tela "Estoque — aba Produtos" passa a valer inteira (services/erp_acesso.ve_produtos e
produtos_edita; regras e fontes em services/estoque_consulta_produto.py):

  GET /api/estoque/consulta/produto?sku=   (Ver) a página só para olhar, com o Custo só para ler
  PUT /api/estoque/consulta/produto        (Editar) {sku, versao, e só os campos mudados entre
      nome, comprimento, largura, altura, peso, cor_id, produto_modelo_id, garantia_meses, ean}

O código vai na consulta e no corpo, nunca no caminho (a tela de quem não é administrador só solta
caminho exato, static/nivel.js). Recusas: 403 sem_acesso / sem_editar (a caixinha); 404
produto_nao_encontrado (fora das tags da pessoa, inativo ou inexistente: a MESMA resposta); 403
campo_nao_permitido (campo fora da lista) e 422 (campo da lista que não se altera neste produto,
valor inválido), sempre sem gravar; 409 product_conflict (a página ficou velha); 503.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_active_user, require_permission
from app.models import User
from app.services import estoque_consulta as svc
from app.services import estoque_consulta_produto as pagina
from app.services.estoque_movimentacao import ErpForaError

router = APIRouter(prefix="/api/estoque/consulta", tags=["estoque"])


@router.get("")
async def consulta(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("estoque_produtos", "view"))],
) -> dict[str, Any]:
    try:
        data, tags_envio = await svc.lista(session, user)
    except ErpForaError:
        raise HTTPException(
            503,
            detail={
                "code": "consulta_indisponivel",
                "message": "Não foi possível ler os produtos.",
            },
        ) from None
    return {"data": data, "tags_envio": tags_envio}


# ------------------------------------------------------------ a página do produto (11/12/2026)

NAO_ENCONTRADO = {"code": "produto_nao_encontrado", "message": "Produto não encontrado."}
INDISPONIVEL = {"code": "consulta_indisponivel", "message": "Não foi possível ler o produto."}


async def _ve(user: Annotated[User, Depends(require_active_user)]) -> User:
    """Quem abre a página: a caixinha Ver da tela (e tag de estoque) ou o administrador do ERP.
    Não é o require_permission: ele deixaria passar o administrador de fora da lista do ERP."""
    if not pagina.pode_ver(user):
        raise HTTPException(
            403, detail={"code": "sem_acesso", "message": "Você não tem acesso aos produtos."}
        )
    return user


async def _edita(user: Annotated[User, Depends(_ve)]) -> User:
    if not pagina.pode_editar(user):
        raise HTTPException(
            403,
            detail={
                "code": "sem_editar",
                "message": "Seu grupo só consulta os produtos (sem o Editar em Estoque — aba "
                "Produtos). Nada foi gravado.",
            },
        )
    return user


@router.get("/produto")
async def produto(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_ve)],
    sku: Annotated[str, Query(max_length=200)] = "",
) -> dict[str, Any]:
    try:
        return await pagina.ler(session, user, sku)
    except pagina.NaoEncontradoError:
        raise HTTPException(404, detail=NAO_ENCONTRADO) from None
    except ErpForaError:
        raise HTTPException(503, detail=INDISPONIVEL) from None


@router.put("/produto")
async def gravar_produto(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_edita)],
    corpo: Annotated[dict[str, Any], Body()],
) -> dict[str, Any]:
    try:
        return await pagina.gravar(session, user, corpo)
    except pagina.NaoEncontradoError:
        raise HTTPException(404, detail=NAO_ENCONTRADO) from None
    except pagina.RecusaError as e:
        raise HTTPException(e.status, detail={"code": e.code, "message": e.mensagem}) from None
    except ErpForaError:
        raise HTTPException(
            503,
            detail={"code": "consulta_indisponivel", "message": "Não foi possível gravar agora."},
        ) from None
