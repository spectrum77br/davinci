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

  M-188/M-189/M-190 (30/11/2026):
  GET  /api/pedidos-venda/{numero}/alteracoes também devolve `pode_incluir`, `pode_tirar` e
       `estoque` ({código: {"disponivel", "falta"}}, lido ao vivo, só quando `pode_alterar`).
  GET  /api/pedidos-venda/{numero}/produtos-com-estoque?q=&quantidade=1&sem=a&sem=b
       a busca com saldo (a permissão do GET) → {"itens": [{"sku", "nome", "disponivel"}…] (até
       8, A–Z), "total"}. "Trocar por": a quantidade do item, sem o atual; "Incluir": 1, sem os
       do pedido.
  POST /api/pedidos-venda/{numero}/incluir-produto   {"sku"}
  POST /api/pedidos-venda/{numero}/tirar-produto     {"sku", "sku_recebe"}
       sem `sku_recebe` = tirar o ÚNICO produto (o pedido fake fica sem produto): só com os
       pedidos no ERP próprio (`pode_tirar_o_unico` no GET).
       as mesmas regras do trocar-produto (Idempotency-Key, 201/409/404/422) e, enquanto
       `svc.INCLUIR_TIRAR_PARA_TODOS` for False, SÓ ADMINISTRADOR (senão 403 `so_administrador`).
       O 201 traz `aviso` (texto, senão null) quando o pedido mudou mas o total ou as parcelas
       não ficaram como o pago: a alteração fica gravada e a nota não sai sozinha.

O número é o do pedido no sistema (`bling_orders.numero`, só dígitos; fora disso, 422).
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Query, status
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


async def _quem_inclui_ou_tira(user: Annotated[User, Depends(require_erp_pedidos)]) -> User:
    """M-188/M-189: quem pode o "Alterar" E, enquanto `svc.INCLUIR_TIRAR_PARA_TODOS` for False,
    é administrador (o teste no pedido real e a conferência da nota vêm antes de liberar)."""
    if not troca.pode_escrever(user):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            detail={
                "code": "sem_permissao_alterar",
                "message": svc.TEXTOS["sem_permissao_alterar"],
            },
        )
    if not svc.libera_incluir_tirar(user):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            detail={"code": "so_administrador", "message": svc.TEXTOS["so_administrador"]},
        )
    return user


def _chave_da_tela(idempotency_key: str | None) -> str:
    chave = (idempotency_key or "").strip()
    if not (8 <= len(chave) <= 100):
        raise HTTPException(
            422, detail={"code": "idempotency_key", "message": "Chave da tela ausente."}
        )
    return chave


async def _resposta(session: AsyncSession, numero: str, alteracao, user_flags) -> dict[str, Any]:
    """O corpo do 201: a alteração, a lista e o GET de agora (com o estoque relido)."""
    pode, pode_incluir_tirar = user_flags
    saida = await svc.consultar(session, numero, pode=pode, pode_incluir_tirar=pode_incluir_tirar)
    return {
        "alteracao": svc.alteracao_out(alteracao),
        "alteracoes": saida["alteracoes"],
        "pode_alterar": saida["pode_alterar"],
        "motivo": saida["motivo"],
        "aviso_nota": saida["aviso_nota"],
        "pode_incluir": saida["pode_incluir"],
        "pode_tirar": saida["pode_tirar"],
        "pode_tirar_o_unico": saida["pode_tirar_o_unico"],
        "estoque": saida["estoque"],
        # Incluir/Tirar: o PUT valeu, mas o total ou as parcelas mudaram (a nota fica segura).
        "aviso": svc.aviso_da_alteracao(alteracao),
    }


class TrocarProdutoIn(BaseModel):
    sku_antes: str = Field(..., max_length=200)
    sku_depois: str = Field(..., max_length=200)


class IncluirProdutoIn(BaseModel):
    sku: str = Field(..., max_length=200)


class TirarProdutoIn(BaseModel):
    sku: str = Field(..., max_length=200)
    # Vazio = tirar o ÚNICO produto (o pedido fake, só com os pedidos no ERP próprio).
    sku_recebe: str = Field("", max_length=200)


@router.get("/{numero}/alteracoes")
async def alteracoes_do_pedido(
    numero: Numero,
    session: Sessao,
    user: Annotated[User, Depends(require_erp_pedidos)],
) -> dict[str, Any]:
    return await svc.consultar(
        session,
        numero,
        pode=troca.pode_escrever(user),
        pode_incluir_tirar=svc.libera_incluir_tirar(user),
    )


@router.get("/{numero}/produtos-com-estoque")
async def produtos_com_estoque(
    numero: Numero,
    session: Sessao,
    user: Annotated[User, Depends(require_erp_pedidos)],
    q: Annotated[str, Query(max_length=120)] = "",
    quantidade: Annotated[int, Query(ge=1, le=100000)] = 1,
    sem: Annotated[list[str] | None, Query(max_length=200)] = None,
) -> dict[str, Any]:
    return await svc.buscar_com_estoque(session, q, quantidade=quantidade, sem=sem or [])


@router.post("/{numero}/trocar-produto", status_code=status.HTTP_201_CREATED)
async def trocar_produto(
    numero: Numero,
    body: TrocarProdutoIn,
    session: Sessao,
    user: Annotated[User, Depends(_quem_troca)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, Any]:
    chave = _chave_da_tela(idempotency_key)
    # Antes do serviço: a recusa faz rollback e expira o usuário (a mesma sessão da autenticação).
    usuario_id, usuario_nome = user.id, svc.nome_de_quem(user)
    flags = (True, svc.libera_incluir_tirar(user))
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
    return await _resposta(session, numero, alteracao, flags)


@router.post("/{numero}/incluir-produto", status_code=status.HTTP_201_CREATED)
async def incluir_produto(
    numero: Numero,
    body: IncluirProdutoIn,
    session: Sessao,
    user: Annotated[User, Depends(_quem_inclui_ou_tira)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, Any]:
    chave = _chave_da_tela(idempotency_key)
    usuario_id, usuario_nome = user.id, svc.nome_de_quem(user)
    try:
        alteracao, _nova = await svc.incluir_produto(
            session,
            numero=numero,
            sku=body.sku,
            idem_key=chave,
            usuario_id=usuario_id,
            usuario_nome=usuario_nome,
        )
    except svc.AlteracaoRecusada as e:
        await session.rollback()  # nada gravado; solta os locks
        raise HTTPException(e.status, detail={"code": e.code, "message": e.message}) from e
    return await _resposta(session, numero, alteracao, (True, True))


@router.post("/{numero}/tirar-produto", status_code=status.HTTP_201_CREATED)
async def tirar_produto(
    numero: Numero,
    body: TirarProdutoIn,
    session: Sessao,
    user: Annotated[User, Depends(_quem_inclui_ou_tira)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, Any]:
    chave = _chave_da_tela(idempotency_key)
    usuario_id, usuario_nome = user.id, svc.nome_de_quem(user)
    try:
        alteracao, _nova = await svc.tirar_produto(
            session,
            numero=numero,
            sku=body.sku,
            sku_recebe=body.sku_recebe,
            idem_key=chave,
            usuario_id=usuario_id,
            usuario_nome=usuario_nome,
        )
    except svc.AlteracaoRecusada as e:
        await session.rollback()  # nada gravado; solta os locks
        raise HTTPException(e.status, detail={"code": e.code, "message": e.message}) from e
    return await _resposta(session, numero, alteracao, (True, True))
