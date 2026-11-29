from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin
from app.models.enums import (
    BackgroundJobStatus,
    BackgroundJobType,
    IntegrationPlatform,
    LinkSyncStatus,
)


def _enum(py_enum, name: str):
    return Enum(
        py_enum,
        name=name,
        schema=None,
        create_type=False,
        values_callable=lambda x: [e.value for e in x],
    )


class Product(Base, TimestampMixin):
    __tablename__ = "products"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    sku: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Nome da categoria do Bling gravado pela carga antiga (coluna da 0017; o
    # import de hoje não preenche — a categoria atual é a do `category`, pelo
    # product_categories). Só leitura aqui: entra no departamento reserva do
    # produto sem segmento (services/departamento.py).
    categoria_nome: Mapped[str | None] = mapped_column(Text, nullable=True)
    segment_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("segments.id", ondelete="SET NULL"),
        nullable=True,
    )
    cost_price: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    bling_cost_price: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    # Quando o `bling_cost_price` foi conferido vs. Bling pela última vez
    # (cron diário ou refresh on-ingest). Usado para decidir se o custo do
    # SKU está velho o bastante para re-buscar no Bling ao criar um pedido.
    bling_cost_synced_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    price: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    stock: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    # Units held by ongoing sales — `saldoFisicoTotal - saldoVirtualTotal`
    # from the Bling estoque webhook. Updated by the webhook handler
    # whenever a payload carries both totals. Default 0 until the first
    # estoque event arrives. Negative when an open order carries a negative
    # quantity (lot transfer): Bling adds it to the virtual balance.
    reserved_stock: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    # saldoFisicoTotal / saldoVirtualTotal — populated by the explicit
    # Bling refresh (POST /api/estoque/atualizar-bling). Distinct from
    # `stock` / `reserved_stock` (which come from webhooks) because the
    # refresh hits GET /estoques/saldos and is more reliable when a
    # webhook is missed. Used by the estoque-negativo report
    # (saldo_virtual_total < 0) and the sufixos exporter.
    saldo_fisico: Mapped[int | None] = mapped_column(Integer, nullable=True)
    saldo_virtual_total: Mapped[int | None] = mapped_column(Integer, nullable=True)
    min_stock: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    bling_product_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # Bling product flags (char(1) in DB, populated by the importer):
    #   situacao: A=Ativo, E=Excluído, I=Inativo, NULL=desconhecido
    #   formato:  S=Simples, E=Composto/kit
    # Used by the audit to skip deleted products and to switch the cost
    # comparison to cost_kit1 when the source is a kit.
    situacao: Mapped[str | None] = mapped_column(String(1), nullable=True)
    formato: Mapped[str | None] = mapped_column(String(1), nullable=True)
    integration_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("integrations.id", ondelete="SET NULL"),
        nullable=True,
    )
    image_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    observation: Mapped[str | None] = mapped_column(Text, nullable=True)
    observation2: Mapped[str | None] = mapped_column(Text, nullable=True)
    observation3: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_imported_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class ProductCategory(Base, TimestampMixin):
    __tablename__ = "product_categories"
    __table_args__ = (CheckConstraint("length(trim(name)) > 0", name="name_not_blank"),)

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    bling_category_id: Mapped[int] = mapped_column(BigInteger, nullable=False, unique=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    parent_bling_category_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey(
            "product_categories.bling_category_id",
            ondelete="SET NULL",
            name="fk_product_categories_parent_bling_cat_id",
        ),
        nullable=True,
    )


# M-158 (migration 0530): de onde veio o vínculo. "manual" = escolhido à mão
# (rota POST /api/vinculos/manual) ou mapeamento explícito da Magalu de SKU
# diferente (marcado pela 0530); o automático não move nem apaga o manual.
ORIGEM_AUTOMATICO = "automatico"
ORIGEM_MANUAL = "manual"
ORIGENS_VINCULO = (ORIGEM_AUTOMATICO, ORIGEM_MANUAL)


class ProductLink(Base, TimestampMixin):
    __tablename__ = "product_links"
    __table_args__ = (
        # A Tabela de Preços carrega os anúncios de catálogo por integração
        # (migration 0378).
        Index(
            "ix_product_links_catalogo",
            "integration_id",
            postgresql_where=text("catalog_listing IS TRUE"),
        ),
        # M-158 (migration 0530).
        CheckConstraint("origem IN ('automatico', 'manual')", name="origem"),
        Index(
            "ix_product_links_auto_anterior_product_id",
            "auto_anterior_product_id",
            postgresql_where=text("auto_anterior_product_id IS NOT NULL"),
        ),
        Index(
            "ix_product_links_origem_por",
            "origem_por",
            postgresql_where=text("origem_por IS NOT NULL"),
        ),
        # M-159 (migration 0531): estoque virtual por vínculo.
        CheckConstraint(
            "estoque_virtual IS NULL OR estoque_virtual >= 0", name="estoque_virtual"
        ),
        CheckConstraint(
            "NOT estoque_virtual_ligado OR estoque_virtual IS NOT NULL",
            name="estoque_virtual_ligado",
        ),
        Index(
            "ix_product_links_estoque_virtual_ligado",
            "integration_id",
            postgresql_where=text("estoque_virtual_ligado"),
        ),
        Index(
            "ix_product_links_estoque_virtual_por",
            "estoque_virtual_por",
            postgresql_where=text("estoque_virtual_por IS NOT NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    product_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("products.id", ondelete="CASCADE"),
        nullable=False,
    )
    integration_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("integrations.id", ondelete="CASCADE"),
        nullable=False,
    )
    store_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("stores.id", ondelete="SET NULL"),
        nullable=True,
    )
    platform: Mapped[IntegrationPlatform] = mapped_column(
        _enum(IntegrationPlatform, "integration_platform"),
        nullable=False,
    )
    external_id: Mapped[str] = mapped_column(Text, nullable=False)
    variation_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    external_sku: Mapped[str | None] = mapped_column(Text, nullable=True)
    listing_title: Mapped[str | None] = mapped_column(Text, nullable=True)
    listing_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    stock: Mapped[int | None] = mapped_column(Integer, nullable=True)
    price: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    last_sync_status: Mapped[LinkSyncStatus] = mapped_column(
        _enum(LinkSyncStatus, "link_sync_status"),
        nullable=False,
        default=LinkSyncStatus.PENDING,
        server_default=text("'pending'"),
    )
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Anúncio que o marketplace disse que não existe mais / foi encerrado ou
    # bloqueado de vez (services/vinculo_saude.py). Não recebe envio de
    # estoque; sai sozinho depois de 30 dias; volta a viver se reaparecer.
    morto_desde: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    morto_motivo: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Marca de catálogo do ML (migration 0378), gravada pela varredura diária
    # de vínculos com o item que ela já lê (sem chamada nova ao ML).
    # catalog_listing NULL = ainda não lido. catalogo_relacionado = anúncios de
    # `item_relations` separados por vírgula: catálogo preso ao anúncio comum
    # (o ML replica o preço entre os dois). anuncio_status = status lido
    # (active/paused/under_review/closed/inactive).
    catalog_listing: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    catalog_product_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    catalogo_relacionado: Mapped[str | None] = mapped_column(Text, nullable=True)
    catalogo_lido_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    anuncio_status: Mapped[str | None] = mapped_column(Text, nullable=True)
    # M-158 (migration 0530): origem do vínculo, quem/quando a definiu e o
    # produto do vínculo AUTOMÁTICO de antes de virar manual (NULL = nenhum).
    # Escolhido de novo esse produto, a origem volta a "automatico".
    origem: Mapped[str] = mapped_column(
        Text, nullable=False, default=ORIGEM_AUTOMATICO, server_default=text("'automatico'")
    )
    origem_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    origem_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    auto_anterior_product_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("products.id", ondelete="SET NULL"),
        nullable=True,
    )
    # M-159 (migration 0531): estoque virtual do vínculo. Ligado, o anúncio recebe o menor entre
    # o que receberia (`saldo_publicavel`) e `estoque_virtual` — em todo caminho de envio, pelo
    # ponto único `services/estoque_virtual.py`. Desligado (todos nascem assim), nada muda; o
    # número fica guardado. É da LINHA do vínculo: trocar o produto (mesmo id) o mantém; apagar o
    # vínculo o leva junto.
    estoque_virtual_ligado: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    estoque_virtual: Mapped[int | None] = mapped_column(Integer, nullable=True)
    estoque_virtual_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    estoque_virtual_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class VinculoDesfeito(Base):
    """M-158 (migration 0530): chave (conta, plataforma, anúncio, variação)
    cujo vínculo foi desfeito à mão. O automático (Vincular, varredura das
    10h, Atualizar, promoção da lista, Sincronizar anúncio) não recria vínculo
    nessa chave; sai quando alguém escolhe um produto para ela."""

    __tablename__ = "vinculo_desfeito"
    __table_args__ = (
        CheckConstraint("length(btrim(external_id)) > 0", name="external_id"),
        CheckConstraint("platform <> 'bling'", name="platform"),
        Index(
            "uq_vinculo_desfeito_chave",
            "integration_id",
            "platform",
            "external_id",
            text("(COALESCE(variation_id, ''))"),
            unique=True,
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    integration_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("integrations.id", ondelete="CASCADE"),
        nullable=False,
    )
    platform: Mapped[IntegrationPlatform] = mapped_column(
        _enum(IntegrationPlatform, "integration_platform"),
        nullable=False,
    )
    external_id: Mapped[str] = mapped_column(Text, nullable=False)
    variation_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    # O automático de antes (o que o Vincular tinha ligado; NULL = nenhum).
    auto_anterior_product_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("products.id", ondelete="SET NULL"),
        nullable=True,
    )
    # O produto do vínculo que foi apagado ao desfazer.
    ultimo_product_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("products.id", ondelete="SET NULL"),
        nullable=True,
    )
    desfeito_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    desfeito_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class BackgroundJob(Base, TimestampMixin):
    __tablename__ = "background_jobs"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    type: Mapped[BackgroundJobType] = mapped_column(
        _enum(BackgroundJobType, "background_job_type"),
        nullable=False,
    )
    status: Mapped[BackgroundJobStatus] = mapped_column(
        _enum(BackgroundJobStatus, "background_job_status"),
        nullable=False,
        default=BackgroundJobStatus.PENDING,
        server_default=text("'pending'"),
    )
    created_by: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    arq_job_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    total: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    processed: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    result: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    details: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class BackgroundJobDetail(Base):
    """One progress entry for a `BackgroundJob`, kept off the hot
    `background_jobs` row.

    `background_jobs.details` (a JSONB array on the job row) turned quadratic
    under `sync_all`: every append rewrote the whole array under a row lock and
    the 8 parallel sub-orchestrators all hammered the same row. Each progress
    entry is now one cheap INSERT here — O(1) append, no row-lock contention —
    and the read API pages the tail by `id`. See `app.services.job_details`
    and migration 0165.
    """

    __tablename__ = "background_job_details"
    __table_args__ = (
        Index("ix_background_job_details_job_id_id", "job_id", "id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    job_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("background_jobs.id", ondelete="CASCADE"),
        nullable=False,
    )
    at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    entry: Mapped[dict] = mapped_column(JSONB, nullable=False)
