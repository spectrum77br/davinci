from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    Date,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin


class Segment(Base, TimestampMixin):
    __tablename__ = "segments"
    __table_args__ = (
        UniqueConstraint("parent_id", "slug", name="uq_segments_parent_slug"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
    )
    parent_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("segments.id", ondelete="CASCADE"),
        nullable=True,
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    slug: Mapped[str] = mapped_column(String(128), nullable=False)
    sort_order: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    min_margin: Mapped[Decimal | None] = mapped_column(Numeric(6, 4), nullable=True)
    # M-322 (03/12/2026, migration 0552): só na categoria de venda (filha de uma raiz). Desmarcada,
    # a categoria pode vender abaixo da Margem mínima da conta e fica fora do Custo total calculado
    # por ela (services/pricing/custo_total). Toda categoria nasce marcada; só o PATCH
    # /api/produto-cadastros/categorias-venda/{id} (administrador) muda. NÃO é o `min_margin`
    # acima, que não muda. M-497 (05/12/2026): na Margem, desmarcada = mínima 0% no pedido;
    # marcada = a Margem mínima da conta (routers/margens._MARGEM_MINIMA_SQL).
    obedece_margem_minima: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    # Physical defaults per subsegment: dimensions in cm, peso in kg. Nullable.
    altura: Mapped[Decimal | None] = mapped_column(Numeric(10, 3), nullable=True)
    largura: Mapped[Decimal | None] = mapped_column(Numeric(10, 3), nullable=True)
    comprimento: Mapped[Decimal | None] = mapped_column(Numeric(10, 3), nullable=True)
    peso: Mapped[Decimal | None] = mapped_column(Numeric(10, 3), nullable=True)
    # migration 0488 (Eduardo, 16/11/2026): o texto que vai na nota/etiqueta no
    # lugar da DUIMP quando o produto não tem DUIMP na Importação (usado, avulso,
    # produto fora da Importação). Subsegmento vazio herda o da raiz. Quem usa:
    # nf_emissao_gerar._texto_segmento_por_sku.
    duimp_padrao: Mapped[str | None] = mapped_column(Text, nullable=True)

    # lazy="selectin": carrega junto em qualquer SELECT de Segment (inclusive
    # session.refresh), então SegmentOut.special_dates nunca dispara lazy-load
    # em contexto async.
    special_dates: Mapped[list["SegmentSpecialDate"]] = relationship(
        "SegmentSpecialDate",
        lazy="selectin",
        cascade="all, delete-orphan",
        order_by="SegmentSpecialDate.date_start",
    )


class SegmentSpecialDate(Base, TimestampMixin):
    """Condição Especial (ex-"Datas Especiais") — exceção da triagem de margem por segmento.

    Desde a migration 0256 (10/09/2026) a condição pode ser por período, por
    nome do produto (`nome_contem`) e/ou por SKU (`sku_contem`), combinados
    em E; pelo menos uma das três é obrigatória. O texto abaixo descreve o
    período, que continua igual.

    Pedido do Eduardo (01/09/2026): "em segmentos, que as margens que
    utilizamos em margens, vamos colocar um novo campo chamado datas
    especiais, que é a regra que vamos aprovar, para exceção, por exemplo
    está com margem negativa, aprova". Dentro do período (date_start..
    date_end, datas no fuso de São Paulo, inclusivo dos dois lados), pedido
    cujo segmento é este — ou um DESCENDENTE dele (regra na raiz vale para a
    família toda) — não é travado por margem baixa:
      • min_margin NULL  → aprova qualquer margem (até negativa);
      • min_margin cheio → piso especial, em FRAÇÃO como segments.min_margin
        (-0.15 = -15%); aprova enquanto a margem ficar >= esse piso.
    Consumido por _MARGEM_DATA_ESPECIAL_SQL (routers/margens.py), que o
    auto-hold herda por import — o robô também para de segurar no período.
    """

    __tablename__ = "segment_special_dates"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    segment_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("segments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Período pela DATA DO PEDIDO (fuso SP, inclusivo) — opcional desde a
    # 0256; as duas datas vêm juntas ou nenhuma (CHECK no banco).
    date_start: Mapped[date | None] = mapped_column(Date, nullable=True)
    date_end: Mapped[date | None] = mapped_column(Date, nullable=True)
    min_margin: Mapped[Decimal | None] = mapped_column(Numeric(6, 4), nullable=True)
    # Condição por produto (10/09): "todo anúncio com M3 no nome" / "todo SKU
    # a001". `nome_contem` casa por ILIKE '%x%' no nome do produto;
    # `sku_contem` casa se o SKU CONTÉM o texto (ILIKE '%x%'); kit 'a+b'
    # entra porque o texto está dentro. Decisão de 10/09 ("pode ser o
    # contém"), ciente de que 'a001' também casa 'ha001'. Consumidos por
    # _MARGEM_DATA_ESPECIAL_SQL.
    nome_contem: Mapped[str | None] = mapped_column(Text, nullable=True)
    sku_contem: Mapped[str | None] = mapped_column(Text, nullable=True)
