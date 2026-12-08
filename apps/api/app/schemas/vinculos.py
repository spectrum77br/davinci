"""Vínculo manual por variação (M-158): corpos e respostas de /api/vinculos/manual."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field


class VincularIn(BaseModel):
    integration_id: UUID
    # Como o DaVinci grava (product_links/listing_variations): ML "MLB…", Shopee item_id, TikTok
    # product_id, Temu goodsId, Magalu o SKU cru, Carrefour offer_id, Amazon o seller-SKU.
    external_id: str = Field(min_length=1, max_length=200)
    # Vazio/None = anúncio sem variação (Shopee sem modelo vira '0'); Amazon: o ASIN.
    variation_id: str | None = Field(default=None, max_length=200)
    product_id: UUID


class DesfazerIn(BaseModel):
    integration_id: UUID
    external_id: str = Field(min_length=1, max_length=200)
    variation_id: str | None = Field(default=None, max_length=200)


class VinculoOut(BaseModel):
    # Os campos do ProductLinkOut …
    id: UUID
    product_id: UUID
    integration_id: UUID
    store_id: UUID | None = None
    platform: str
    external_id: str
    variation_id: str | None = None
    external_sku: str | None = None
    listing_title: str | None = None
    listing_type: str | None = None
    stock: int | None = None
    price: Decimal | None = None
    last_sync_status: str
    last_sync_at: datetime | None = None
    last_error: str | None = None
    morto_desde: datetime | None = None
    morto_motivo: str | None = None
    created_at: datetime
    updated_at: datetime
    # … e os da M-158.
    origem: str  # 'automatico' | 'manual'
    origem_por: UUID | None = None
    origem_por_nome: str | None = None
    origem_em: datetime | None = None
    auto_anterior_product_id: UUID | None = None
    auto_anterior_sku: str | None = None
    produto_sku: str | None = None
    produto_nome: str | None = None
    produto_situacao: str | None = None
    situacao: str  # 'Vinculado' | 'Sem vínculo' (produto excluído)
    # … e os da M-159 (estoque virtual da linha; o número só vale ligado).
    estoque_virtual_ligado: bool = False
    estoque_virtual: int | None = None
    estoque_virtual_por: UUID | None = None
    estoque_virtual_por_nome: str | None = None
    estoque_virtual_em: datetime | None = None


class EnvioOut(BaseModel):
    """O envio de estoque feito na hora (o SyncLog que ele gravou)."""

    job_id: UUID | None = None
    # ok | skipped | retryable | fatal | requires_review | pending | nao_enviado | falhou
    status: str
    error_code: str | None = None
    detalhe: str | None = None
    enviado: int | None = None  # o número pedido ao anúncio
    estoque_antes: int | None = None
    estoque_depois: int | None = None


class VincularOut(BaseModel):
    acao: str  # criado | movido | mantido
    vinculo: VinculoOut
    envio: EnvioOut
    aviso: str | None = None
    avisos: list[str] = []


class DesfazerOut(BaseModel):
    # voltou_ao_excluido | apagado | desfeito_a_mao | ja_sem_vinculo
    acao: str
    vinculo: VinculoOut | None = None
    situacao: str  # 'Sem vínculo' | 'Vinculado'
    desfeito_a_mao: bool
    envio: EnvioOut | None = None
    # O último número enviado ao anúncio (o que ele continua mostrando quando o vínculo é apagado).
    estoque_no_anuncio: int | None = None
    aviso: str | None = None
    avisos: list[str] = []


class EstoqueVirtualIn(BaseModel):
    """M-159: corpo de POST/PATCH /api/product-links/{id}/estoque-virtual. Tipos soltos de
    propósito: a validação (em português, 422 `estoque_virtual_invalido`) é do serviço
    `estoque_virtual.validar` — número negativo, fracionado (1.5, "1,5"), não-número e ligar sem
    número são recusados com o motivo."""

    ligado: Any = None
    numero: Any = None


class EstoqueVirtualOut(BaseModel):
    """M-159: o vínculo como ficou e os dois números da nota "Sem o virtual o anúncio recebe X;
    com ele, recebe Y." (`sem_virtual` = X, `com_virtual` = Y; desligado, Y = X)."""

    vinculo: VinculoOut
    ligado: bool
    numero: int | None = None  # o guardado (desligado: o último escolhido, que não vale)
    sem_virtual: int
    com_virtual: int
    envio: EnvioOut | None = None  # só no POST/PATCH (o GET não envia)
    aviso: str | None = None
    avisos: list[str] = []


class DesfazerPorProdutosIn(BaseModel):
    """M-616: os códigos com a tag, como no cadastro (dg1021.pi, dg1021.pi+a001.pi)."""

    # Até 1000, como o lote do product.delete do ERP.
    skus: list[str] = Field(min_length=1, max_length=1000)
    # True (o padrão) só lista o que aconteceria; False grava, e só código já excluído no cadastro.
    simular: bool = True


class DepoisDaExclusaoIn(BaseModel):
    """M-619: os códigos (com a tag) que a lixeira do Estoque › Produtos acabou de excluir."""

    skus: list[str] = Field(min_length=1, max_length=1000)
