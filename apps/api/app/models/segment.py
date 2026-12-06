from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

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
    # M-537 (06/12/2026): a Margem Mín do segmento (`min_margin`, em fração) saiu do modelo: desde
    # a M-506 ela não decide a margem do pedido, e só a aba Segmentos (que saiu na M-496) a
    # editava. GET /api/segments e /tree não a devolvem; POST e PATCH que ainda a mandem não gravam
    # nada. A coluna sai do banco na migration 0582, que guarda os valores em
    # segments_backup_m537_<data> e recria a vw_bling_pedidos sem ela; este código vai ao ar ANTES
    # dela (com a coluna ainda no banco, o SELECT do modelo só não a lê).
    # M-322 (03/12/2026, migration 0552): só na categoria de venda (filha de uma raiz). Desmarcada,
    # a categoria pode vender abaixo da Margem mínima da conta e fica fora do Custo total calculado
    # por ela (services/pricing/custo_total). Toda categoria nasce marcada; só o PATCH
    # /api/produto-cadastros/categorias-venda/{id} (administrador) muda. M-497 (05/12/2026): na
    # Margem, desmarcada = mínima 0% no pedido; marcada = a Margem mínima da conta
    # (routers/margens._MARGEM_MINIMA_SQL).
    obedece_margem_minima: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    # M-498 (05/12/2026): altura, largura, comprimento e peso (0149) saíram do modelo: ninguém lia,
    # só a aba Segmentos mostrava. O frete usa as medidas do produto. As colunas saem do banco na
    # migration 0571, que guarda os valores em segments_backup_m498_20261205; este código vai ao
    # ar ANTES dela (com as colunas ainda no banco, o SELECT do modelo só não as lê).
    # migration 0488 (Eduardo, 16/11/2026): o texto que vai na nota/etiqueta no
    # lugar da DUIMP quando o produto não tem DUIMP na Importação (usado, avulso,
    # produto fora da Importação). Subsegmento vazio herda o da raiz. Quem usa:
    # nf_emissao_gerar._texto_segmento_por_sku.
    duimp_padrao: Mapped[str | None] = mapped_column(Text, nullable=True)
    # M-499 (05/12/2026): sem a Condição Especial do segmento (SegmentSpecialDate e a lista
    # special_dates saíram). A tabela segment_special_dates sai do banco na migration 0572, que
    # guarda as linhas em segment_special_dates_backup_m499_20261205; este código vai ao ar ANTES
    # dela (até lá, a FK ON DELETE CASCADE do banco leva as linhas de um segmento excluído).
