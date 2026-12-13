from datetime import datetime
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
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin
from app.models.enums import (
    IntegrationPlatform,
    ListingRequestStatus,
    ListingStatus,
)


def _enum(py_enum, name: str):
    return Enum(
        py_enum,
        name=name,
        schema=None,
        create_type=False,
        values_callable=lambda x: [e.value for e in x],
    )


class Listing(Base, TimestampMixin):
    __tablename__ = "listings"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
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
    sku: Mapped[str | None] = mapped_column(Text, nullable=True)
    listing_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    price: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    stock: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[ListingStatus] = mapped_column(
        _enum(ListingStatus, "listing_status"),
        nullable=False,
        default=ListingStatus.ACTIVE,
        server_default=text("'active'"),
    )
    category: Mapped[str | None] = mapped_column(Text, nullable=True)
    thumbnail_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    product_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("products.id", ondelete="SET NULL"),
        nullable=True,
    )
    raw_data: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    imported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class ListingRequest(Base, TimestampMixin):
    __tablename__ = "listing_requests"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    platform: Mapped[IntegrationPlatform] = mapped_column(
        _enum(IntegrationPlatform, "integration_platform"),
        nullable=False,
    )
    sku: Mapped[str | None] = mapped_column(Text, nullable=True)
    product_name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    requested_price: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    category: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[ListingRequestStatus] = mapped_column(
        _enum(ListingRequestStatus, "listing_request_status"),
        nullable=False,
        default=ListingRequestStatus.PENDING,
        server_default=text("'pending'"),
    )


# ---- M-157 (migration 0529): todas as variações de todas as contas -----------
#
# Escritas SÓ pelo coletor (services/anuncios_variacoes.py), numa sessão
# própria, ouvindo as leituras que já existem (lista de anúncios e Vincular).
# Ninguém decide vínculo, estoque, preço nem Flex por estas tabelas.


class ListingLeitura(Base):
    """Uma leitura da lista de UMA conta (qualquer caminho)."""

    __tablename__ = "listing_leituras"
    __table_args__ = (
        CheckConstraint(
            "resultado IN ('em_andamento', 'lida_inteira', 'incompleta', 'erro')",
            name="resultado",
        ),
        Index(
            "ix_listing_leituras_integration_iniciou",
            "integration_id",
            text("iniciou_em DESC"),
        ),
        Index(
            "ix_listing_leituras_atualizar_por_conta",
            "terminou_em",
            postgresql_where=text("origem = 'atualizar_por_conta'"),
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
    # atualizar_por_conta | atualizar | vincular | varredura_10h | shopee_1h30 | importar
    origem: Mapped[str] = mapped_column(Text, nullable=False)
    job_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("background_jobs.id", ondelete="SET NULL"),
        nullable=True,
    )
    iniciou_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    terminou_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resultado: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'em_andamento'")
    )
    motivo: Mapped[str | None] = mapped_column(Text, nullable=True)
    lidas: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    novas: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    voltaram: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    sumiram: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))


class ListingVariation(Base):
    """Uma variação que existe (ou existiu) na loja, com a chave do vínculo:
    (conta, plataforma, anúncio, variação) — a mesma do `product_links`."""

    __tablename__ = "listing_variations"
    __table_args__ = (
        CheckConstraint("length(btrim(external_id)) > 0", name="external_id"),
        # Alvo do ON CONFLICT do coletor (mesma chave do uq_product_links_identity).
        Index(
            "uq_listing_variations_chave",
            "integration_id",
            "platform",
            "external_id",
            text("(COALESCE(variation_id, ''))"),
            unique=True,
        ),
        Index("ix_listing_variations_integration_visto", "integration_id", "visto_em"),
        Index("ix_listing_variations_leitura", "leitura_id"),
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
    sku_loja: Mapped[str | None] = mapped_column(Text, nullable=True)
    titulo: Mapped[str | None] = mapped_column(Text, nullable=True)
    variacao_nome: Mapped[str | None] = mapped_column(Text, nullable=True)
    estoque_loja: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # normalizado (active, paused, under_review, closed, inactive)
    status: Mapped[str | None] = mapped_column(Text, nullable=True)
    # cru da loja (DRAFT, FAILED, BLOCKED, PUBLISHED, UNLIST, BANNED, REVIEWING…)
    status_loja: Mapped[str | None] = mapped_column(Text, nullable=True)
    status_detalhe: Mapped[str | None] = mapped_column(Text, nullable=True)
    listing_type: Mapped[str | None] = mapped_column(Text, nullable=True)
    asin: Mapped[str | None] = mapped_column(Text, nullable=True)
    asin_pai: Mapped[str | None] = mapped_column(Text, nullable=True)
    variacoes_nao_lidas: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    primeira_vez_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    visto_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    sumiu_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Faltou numa leitura inteira em que o sumiço foi grande demais para marcar
    # de uma vez (válvula do coletor): a leitura inteira seguinte confirma (o
    # que segue sem vir ganha `sumiu_em` com esta data); aparecer o apaga.
    faltou_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    leitura_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("listing_leituras.id", ondelete="SET NULL"),
        nullable=True,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class AnuncioExcluido(Base):
    """M-465 (migration 0568): anúncio inativo apagado da base. As leituras o pulam enquanto a loja
    disser que ele está inativo ou encerrado (services/anuncios_inativos)."""

    __tablename__ = "anuncios_excluidos"

    integration_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("integrations.id", ondelete="CASCADE"),
        primary_key=True,
    )
    # O id do anúncio como as leituras e o vínculo usam (na Amazon, o SKU da loja).
    external_id: Mapped[str] = mapped_column(Text, primary_key=True)
    platform: Mapped[IntegrationPlatform] = mapped_column(
        _enum(IntegrationPlatform, "integration_platform"),
        nullable=False,
    )
    sku: Mapped[str | None] = mapped_column(Text, nullable=True)
    titulo: Mapped[str | None] = mapped_column(Text, nullable=True)
    excluido_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    # Voltou a ficar vivo na loja: saiu da lista (a linha fica, com a cópia).
    voltou_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # As linhas apagadas: [{"tabela": "product_links", "linha": {…}}, …].
    dados: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))


class AnuncioLixeira(Base):
    """M-813 (migration 0630): anúncio excluído pela pessoa na aba Estoque › Anúncios do ERP. Sai SÓ
    do DaVinci (a loja não muda) e fica aqui até ser restaurado: enquanto estiver na lixeira,
    nenhuma leitura nem robô o traz de volta (services/anuncios_lixeira)."""

    __tablename__ = "anuncios_lixeira"
    __table_args__ = (
        # Uma linha viva por chave: a restaurada fica (com a data), outra exclusão abre outra.
        Index(
            "uq_anuncios_lixeira_chave",
            "integration_id",
            "external_id",
            "variation_id",
            unique=True,
            postgresql_where=text("restaurado_em IS NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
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
    # A chave da linha da aba (a do vínculo e da `listing_variations`; na Shopee sem modelo, "0").
    # '' = o anúncio sem variação, ou o anúncio inteiro lido só pela lista.
    external_id: Mapped[str] = mapped_column(Text, nullable=False)
    variation_id: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    sku: Mapped[str | None] = mapped_column(Text, nullable=True)
    titulo: Mapped[str | None] = mapped_column(Text, nullable=True)
    # A linha da `listings` saiu junto (não sobrou variação nem vínculo do anúncio): a leitura da
    # lista também não a recria.
    anuncio_inteiro: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    excluido_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    excluido_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    restaurado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    restaurado_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # As linhas apagadas, como em `anuncios_excluidos`: [{"tabela", "linha"}, …].
    dados: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
