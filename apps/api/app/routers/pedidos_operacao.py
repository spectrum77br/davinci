"""Pedidos do estoque: projeção operacional dos itens autorizados para separação."""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_active_user
from app.models import User, UserRole
from app.routers import estoque
from app.services import acesso_colunas, erp_acesso, pedidos_estoque_catalogo
from app.services.estoque_movimentacao import ErpForaError
from app.services.sku_tags import VALID_TAGS, classify_sku_tag, z_do_centro

router = APIRouter(prefix="/api/estoque/pedidos", tags=["estoque"])
# O servidor autoriza o conjunto completo antes de Layout, busca ou Excel receberem linhas.
COLUNAS = (
    "pedido_marketplace",
    "pedido_bling",
    "data_envio",
    "loja",
    "cliente",
    "status",
    "sku",
    "produto",
    "quantidade",
    "tag",
    "disponivel",
    "ship_deadline",
    "etiqueta_em",
    "etiqueta_impressa_em",
    "enviado_em",
    "previsao_impressa_em",
    "video",
    "observacao",
    "etiqueta_disponivel",
    "chamado_atraso",
)
METADADOS = (
    "id",
    "pede_video",
    "flex",
    "flex_saida",
    "estoque_compartilhado",
    "etiqueta_restrita",
    "nf_caixa",
    "ship_deadline_agenda",
)
# Também delimita os objetos: ampliar no futuro o resultado legado não libera outros campos.
SUBCAMPOS = {
    "video": ("link", "salvo_em", "salvo_por"),
    "chamado_atraso": ("chamado_id", "chamado", "canal", "resolvido", "status", "motivo"),
    "flex_saida": ("cidade", "lote"),
    "ship_deadline_agenda": ("vendido_ate", "envie_ate"),
}


class Periodo(BaseModel):
    model_config = ConfigDict(extra="forbid")
    data_inicio: date | None = None
    data_fim: date | None = None


@router.get("/operacao")
async def pedidos_operacao(
    response: Response,
    periodo: Annotated[Periodo, Query()],
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_active_user)],
) -> dict:
    if not erp_acesso.ve_pedidos_estoque(user):
        raise HTTPException(403, detail={"code": "pedidos_estoque_sem_acesso"})
    response.headers["Cache-Control"] = "private, no-store"
    inicio, fim = estoque._resolve_dates(periodo.data_inicio, periodo.data_fim)
    if fim < inicio:
        raise HTTPException(422, detail={"code": "periodo_invalido"})
    pedidos = await estoque.itens_do_estoque(
        session, user, data_inicio=inicio, data_fim=fim, status_filter=None, tag=None
    )
    tags_saldo = {t.lower() for t in user.stock_tags or [] if isinstance(t, str)} & VALID_TAGS
    todas_tags_pedidos = (user.permissions or {}).get("controle_estoque_pedidos_todas_tags") is True
    centros = await z_do_centro(session) if pedidos["data"] else {}
    itens = []
    saidas = []  # o código de saída de cada item, na mesma ordem (o saldo é o desse registro)
    skus_estoque = set()
    for linha in pedidos["data"]:
        # O item que chegou sem o armazém no código vale pelo armazém que a reserva escolheu
        # (`sku_saida`); o código mostrado continua o do item.
        sku = linha.get("sku_saida") or linha["sku"]
        tag = classify_sku_tag(sku, centros)
        if tag not in tags_saldo and not todas_tags_pedidos:
            continue
        item = {campo: linha.get(campo) for campo in (*COLUNAS, *METADADOS)}
        for campo, chaves in SUBCAMPOS.items():
            fonte = linha.get(campo)
            item[campo] = {k: fonte.get(k) for k in chaves} if isinstance(fonte, dict) else None
        item.update(tag=tag, disponivel=None)
        itens.append(item)
        saidas.append(sku)
        if tag in tags_saldo and sku:
            skus_estoque.add(sku)

    # A exceção do gerente de etiquetas vale para pedidos. O saldo é só das tags do estoque dele.
    try:
        catalogo = await pedidos_estoque_catalogo.por_sku(skus_estoque) if skus_estoque else {}
    except ErpForaError:
        raise HTTPException(
            503,
            detail={
                "code": "catalogo_estoque_indisponivel",
                "message": "Não foi possível consultar o estoque dos produtos agora.",
            },
        ) from None
    for item, saida in zip(itens, saidas, strict=True):
        produto = catalogo.get(saida)
        if produto is not None:
            # A venda conserva a grafia do SKU e a descrição da época do pedido.
            item["disponivel"] = produto["disponivel"]

    cortados = acesso_colunas.campos_fechados_na_operacao(user)
    if cortados:
        for item in itens:
            for campo in cortados:
                item.pop(campo, None)
    return {
        "colunas": [coluna for coluna in COLUNAS if coluna not in cortados],
        # Só os grupos: a trava do operador de estoque (10/12/2026) é da tela Pedidos do ERP.
        "sem_layout": acesso_colunas.sem_layout_dos_grupos(user, "pedidos"),
        "data": itens,
        "periodo": {"inicio": inicio, "fim": fim},
    }


@router.get("/catalogo")
async def catalogo_da_equipe(
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_active_user)],
    tag: str | None = None,
) -> dict:
    """Estoque atual, inclusive de produtos que ainda não têm pedido."""
    if not pedidos_estoque_catalogo.usa_catalogo(user):
        raise HTTPException(403, detail={"code": "pedidos_estoque_sem_acesso"})
    response.headers["Cache-Control"] = "private, no-store"
    tags = estoque._resolve_tags(user, tag) if user.role == UserRole.ADMIN else None
    return {"data": await pedidos_estoque_catalogo.da_equipe(session, user, tags=tags)}
