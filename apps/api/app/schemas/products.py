from datetime import datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

SkuStr = Annotated[str, Field(min_length=1, max_length=120)]


class ProductLinkOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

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
    # Anúncio que o marketplace disse que acabou (services/vinculo_saude.py).
    morto_desde: datetime | None = None
    morto_motivo: str | None = None
    created_at: datetime
    updated_at: datetime
    # M-159 (migration 0531): estoque virtual do vínculo (o número só vale ligado). Só leitura
    # aqui; muda pela rota /api/product-links/{id}/estoque-virtual.
    estoque_virtual_ligado: bool = False
    estoque_virtual: int | None = None

    @field_validator("estoque_virtual_ligado", mode="before")
    @classmethod
    def _ligado_sem_valor_e_desligado(cls, v):  # noqa: ANN001 — vínculo ainda não gravado
        return bool(v)


class ProductOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    sku: str
    name: str
    category: str | None = None
    segment_id: UUID | None = None
    segment_name: str | None = None
    segment_path: str | None = None
    cost_price: Decimal | None = None
    bling_cost_price: Decimal | None = None
    price: Decimal | None = None
    stock: int
    min_stock: int
    bling_product_id: int | None = None
    integration_id: UUID | None = None
    image_url: str | None = None
    observation: str | None = None
    observation2: str | None = None
    observation3: str | None = None
    last_imported_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    links: list[ProductLinkOut] = Field(default_factory=list)


class SaudeVinculos(BaseModel):
    """Contagem de vínculos com problema (todos os produtos visíveis, não só a
    página): mortos, SKU do anúncio diferente do produto, erro no envio."""

    mortos: int = 0
    sku_divergente: int = 0
    erro: int = 0


class ProductPage(BaseModel):
    items: list[ProductOut]
    total: int
    page: int
    page_size: int
    saude: SaudeVinculos | None = None


class DepartamentosContagem(BaseModel):
    """Quantidade por departamento (Organização do DaVinci, 13/11/2026)."""

    celular: int = 0
    mala: int = 0
    eletro: int = 0
    sem: int = 0


class DepartamentosOut(BaseModel):
    """GET /api/products/departamentos. Cada parte é null para quem não pode
    ver aquela lista (produtos / anuncios)."""

    produtos: DepartamentosContagem | None = None
    anuncios: DepartamentosContagem | None = None


class ProductCreate(BaseModel):
    sku: SkuStr
    name: str = Field(min_length=1)
    category: str | None = None
    cost_price: Decimal | None = None
    price: Decimal | None = None
    stock: int = 0
    min_stock: int = 0
    integration_id: UUID | None = None
    image_url: str | None = None
    observation: str | None = None
    observation2: str | None = None
    observation3: str | None = None

    @field_validator("sku")
    @classmethod
    def _strip_sku(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("sku must not be blank")
        return v


class ProductPatch(BaseModel):
    name: str | None = None
    category: str | None = None
    segment_id: UUID | None = None
    cost_price: Decimal | None = None
    price: Decimal | None = None
    stock: int | None = None
    min_stock: int | None = None
    image_url: str | None = None
    observation: str | None = None
    observation2: str | None = None
    observation3: str | None = None


class BulkDeleteIn(BaseModel):
    ids: list[UUID] = Field(min_length=1)


class BulkLinkDeleteIn(BaseModel):
    link_ids: list[UUID] = Field(min_length=1, max_length=2000)


class BulkSegmentAssignIn(BaseModel):
    product_ids: list[UUID] = Field(min_length=1)
    segment_id: UUID | None = None


# ---------- Bling import ----------

class BlingPreviewItem(BaseModel):
    bling_product_id: int
    sku: str | None
    name: str
    cost_price: Decimal | None = None
    bling_cost_price: Decimal | None = None
    price: Decimal | None = None
    stock: int | None = None
    min_stock: int | None = None
    image_url: str | None = None
    category: str | None = None
    observation: str | None = None
    already_imported: bool = False


class BlingPreviewOut(BaseModel):
    integration_id: UUID
    page: int
    items: list[BlingPreviewItem]


class BlingImportIn(BaseModel):
    integration_id: UUID
    bling_product_ids: list[int] = Field(min_length=1)


class BlingImportSummary(BaseModel):
    imported: int
    updated: int
    skipped_no_sku: list[int]


class CsvImportSummary(BaseModel):
    imported: int
    updated: int
    errors: list[str]


# ---------- Auto-link job ----------

class AutoLinkIn(BaseModel):
    integration_ids: list[UUID] | None = None


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    type: str
    status: str
    total: int
    processed: int
    payload: dict
    result: dict
    details: list
    error: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    last_heartbeat_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class JobCreatedOut(BaseModel):
    job_id: UUID


class JobPage(BaseModel):
    items: list[JobOut]
    total: int
    limit: int
    offset: int


class JobStats(BaseModel):
    pending: int
    running: int
    succeeded: int
    failed: int
    cancelled: int


class JobStatusOut(BaseModel):
    """Lightweight job snapshot for polling — everything JobOut carries EXCEPT
    the (now offloaded) `details` array, plus `details_count` so the client
    knows when to fetch the next detail delta from /jobs/{id}/details."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    type: str
    status: str
    total: int
    processed: int
    payload: dict
    result: dict
    error: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    last_heartbeat_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    details_count: int = 0


class JobDetailsOut(BaseModel):
    """A slice of a job's progress log, paged by child-row id. `items` are the
    raw entry objects (insertion order); `max_id` is the cursor to pass back as
    `after` on the next request."""

    items: list[dict]
    max_id: int
