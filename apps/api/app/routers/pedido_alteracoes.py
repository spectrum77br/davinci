"""Pedidos 2 › resumo do pedido › ALTERAÇÕES e "Alterar" o produto (M-180).

Arquivo da frente ALT (o esqueleto e o registro em app/main.py vieram da BASE). Contrato:
~/DaVinci/relatorios/mudancas_29nov/contrato_M172_M182.md §5. Regras e o passo a passo em
`services/pedido_alteracoes.py`. Tabela: models/pedido_situacao.PedidoAlteracao (migration 0532).

  GET  /api/pedidos-venda/{numero}/alteracoes
       quem vê o Pedidos 2 (`deps.erp.require_erp_pedidos`) → 200
       {"numero", "pode_alterar", "motivo", "alteracoes": [Alteracao…]} (mais nova primeiro).
       SÓ BANCO: não chama nada de fora (abre a cada clique no Número).
  POST /api/pedidos-venda/{numero}/trocar-produto   {"sku_antes", "sku_depois"}
       quem vê o Pedidos 2 E pode a troca de produto do Atendimento (`troca.pode_escrever`;
       senão 403 `sem_permissao_troca`), com `Idempotency-Key` (8–100; sem ela 422
       `idempotency_key`; a mesma chave devolve a mesma alteração; com outro corpo, 409
       `idempotency_conflito`) → 201 {"alteracao", "alteracoes", "pode_alterar"}; recusa → 409
       {"detail": {"code", "message"}} com nada gravado (404 `pedido_nao_encontrado`).

O número é o do pedido no sistema (`bling_orders.numero`, só dígitos; fora disso, 422).
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Path, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.erp import require_erp_pedidos
from app.models import User
from app.services import pedido_alteracoes as svc
from app.services.atendimento import troca

router = APIRouter(prefix="/api/pedidos-venda", tags=["pedidos"])

Sessao = Annotated[AsyncSession, Depends(get_session)]
Numero = Annotated[str, Path(pattern=r"^[0-9]{1,20}$")]


async def _quem_troca(user: Annotated[User, Depends(require_erp_pedidos)]) -> User:
    """Quem vê o Pedidos 2 E pode a troca de produto do Atendimento (a mesma régua do botão
    "Trocar" de lá: `troca.pode_escrever`)."""
    if not troca.pode_escrever(user):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            detail={"code": "sem_permissao_troca", "message": svc.TEXTOS["sem_permissao_troca"]},
        )
    return user


class TrocarProdutoIn(BaseModel):
    sku_antes: str = Field(..., max_length=200)
    sku_depois: str = Field(..., max_length=200)


@router.get("/{numero}/alteracoes")
async def alteracoes_do_pedido(
    numero: Numero,
    session: Sessao,
    user: Annotated[User, Depends(require_erp_pedidos)],
) -> dict[str, Any]:
    return await svc.consultar(session, numero, pode=troca.pode_escrever(user))


@router.post("/{numero}/trocar-produto", status_code=status.HTTP_201_CREATED)
async def trocar_produto(
    numero: Numero,
    body: TrocarProdutoIn,
    session: Sessao,
    user: Annotated[User, Depends(_quem_troca)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, Any]:
    chave = (idempotency_key or "").strip()
    if not (8 <= len(chave) <= 100):
        raise HTTPException(
            422, detail={"code": "idempotency_key", "message": "Chave da tela ausente."}
        )
    # Antes do serviço: a recusa faz rollback e expira o usuário (a mesma sessão da autenticação).
    usuario_id, usuario_nome = user.id, svc.nome_de_quem(user)
    try:
        alteracao, _nova = await svc.trocar_produto(
            session,
            numero=numero,
            sku_antes=body.sku_antes,
            sku_depois=body.sku_depois,
            idem_key=chave,
            usuario_id=usuario_id,
            usuario_nome=usuario_nome,
        )
    except svc.AlteracaoRecusada as e:
        await session.rollback()  # nada gravado; solta os locks
        raise HTTPException(e.status, detail={"code": e.code, "message": e.message}) from e
    saida = await svc.consultar(session, numero, pode=True)
    return {
        "alteracao": svc.alteracao_out(alteracao),
        "alteracoes": saida["alteracoes"],
        "pode_alterar": saida["pode_alterar"],
    }
