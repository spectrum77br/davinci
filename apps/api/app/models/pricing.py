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
    Sequence,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin
from app.models.enums import CellStatus, Department, PricingPlatform
from app.models.plataforma import EnumDePlataforma


def _enum(py_enum, name: str):
    return Enum(
        py_enum,
        name=name,
        schema=None,
        create_type=False,
        values_callable=lambda x: [e.value for e in x],
    )


# Canais da conta de preço (Catálogo ML, 06/10/2026 — migration 0378).
CANAL_KIT = "kit"
CANAL_CATALOGO = "catalogo"

# Dia/mês válido sem ano ("26/06"; 29/02 vale), o CHECK de desconto_ate e
# cupom_ate (M-11, migration 0502): 01–29 em todo mês, 30 fora fevereiro, 31
# nos meses de 31 dias.
DIA_MES_REGEX = "^((0[1-9]|1[0-9]|2[0-9])/(0[1-9]|1[0-2])|30/(0[13-9]|1[0-2])|31/(0[13578]|1[02]))$"


class PricingAccount(Base, TimestampMixin):
    __tablename__ = "pricing_accounts"
    __table_args__ = (
        CheckConstraint("canal IN ('kit', 'catalogo')", name="canal_valido"),
        CheckConstraint(
            "(canal = 'catalogo' AND conta_base_id IS NOT NULL AND integration_id IS NULL)"
            " OR (canal = 'kit' AND conta_base_id IS NULL)",
            name="canal_conta_base",
        ),
        # Uma coluna de catálogo por conta de kit.
        Index(
            "uq_pricing_accounts_catalogo_por_base",
            "conta_base_id",
            unique=True,
            postgresql_where=text("canal = 'catalogo'"),
        ),
        # M-11 (18/11/2026, migration 0502): "DD/MM" com dia e mês que existem
        # (sem ano: 29/02 vale) e percentuais de 0 a 100.
        CheckConstraint(f"desconto_ate ~ '{DIA_MES_REGEX}'", name="desconto_ate"),
        CheckConstraint(f"cupom_ate ~ '{DIA_MES_REGEX}'", name="cupom_ate"),
        CheckConstraint("afiliado_pct BETWEEN 0 AND 100", name="afiliado_pct"),
        CheckConstraint("oferta_limite_pct BETWEEN 0 AND 100", name="oferta_limite_pct"),
        # M-55/M-56 (25/11/2026, migration 0511): Desconto % e Custo total %.
        CheckConstraint("desconto_pct BETWEEN 0 AND 100", name="desconto_pct"),
        CheckConstraint("custo_total_pct BETWEEN 0 AND 100", name="custo_total_pct"),
        # M-85 (26/11/2026, migration 0519): Margem mínima %.
        CheckConstraint("margem_minima_pct BETWEEN 0 AND 100", name="margem_minima_pct"),
        # M-53 (migration 0511): no par só um Clássico e um Premium.
        Index(
            "uq_pricing_accounts_par_tipo",
            "par_id",
            "listing_type",
            unique=True,
            postgresql_where=text("par_id IS NOT NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    # M-756: aceita também código novo do cadastro de Plataforma (models/plataforma.py).
    platform: Mapped[PricingPlatform] = mapped_column(
        EnumDePlataforma(PricingPlatform, "pricing_platform"), nullable=False
    )
    listing_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    segment_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("segments.id", ondelete="RESTRICT"),
        nullable=False,
    )
    kit_number: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    commission: Mapped[Decimal | None] = mapped_column(Numeric(6, 4), nullable=True)
    margin1: Mapped[Decimal | None] = mapped_column(Numeric(6, 4), nullable=True)
    shipping1: Mapped[Decimal | None] = mapped_column(Numeric(8, 2), nullable=True)
    margin2: Mapped[Decimal | None] = mapped_column(Numeric(6, 4), nullable=True)
    shipping2: Mapped[Decimal | None] = mapped_column(Numeric(8, 2), nullable=True)
    margin3: Mapped[Decimal | None] = mapped_column(Numeric(6, 4), nullable=True)
    shipping3: Mapped[Decimal | None] = mapped_column(Numeric(8, 2), nullable=True)
    margin4: Mapped[Decimal | None] = mapped_column(Numeric(6, 4), nullable=True)
    shipping4: Mapped[Decimal | None] = mapped_column(Numeric(8, 2), nullable=True)
    margin5: Mapped[Decimal | None] = mapped_column(Numeric(6, 4), nullable=True)
    shipping5: Mapped[Decimal | None] = mapped_column(Numeric(8, 2), nullable=True)
    # M-93 (26/11/2026, migration 0520): até 10 categorias de venda por tabela de Contas
    # (services/pricing/posicoes.MAX_CATEGORIAS_VENDA). As posições 6..10 nasceram vazias.
    margin6: Mapped[Decimal | None] = mapped_column(Numeric(6, 4), nullable=True)
    shipping6: Mapped[Decimal | None] = mapped_column(Numeric(8, 2), nullable=True)
    margin7: Mapped[Decimal | None] = mapped_column(Numeric(6, 4), nullable=True)
    shipping7: Mapped[Decimal | None] = mapped_column(Numeric(8, 2), nullable=True)
    margin8: Mapped[Decimal | None] = mapped_column(Numeric(6, 4), nullable=True)
    shipping8: Mapped[Decimal | None] = mapped_column(Numeric(8, 2), nullable=True)
    margin9: Mapped[Decimal | None] = mapped_column(Numeric(6, 4), nullable=True)
    shipping9: Mapped[Decimal | None] = mapped_column(Numeric(8, 2), nullable=True)
    margin10: Mapped[Decimal | None] = mapped_column(Numeric(6, 4), nullable=True)
    shipping10: Mapped[Decimal | None] = mapped_column(Numeric(8, 2), nullable=True)
    server: Mapped[str | None] = mapped_column(String(64), nullable=True)
    email: Mapped[str | None] = mapped_column(String(256), nullable=True)
    password_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    phone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    shipping_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    return_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    observation: Mapped[str | None] = mapped_column(Text, nullable=True)
    observation2: Mapped[str | None] = mapped_column(Text, nullable=True)
    observation3: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Campos livres exibidos embaixo do nome da loja na tabela de preço.
    # Substituem os antigos obs2/obs3 na UI (obs1 vira "obs" = `observation`);
    # os 4 abaixo são colunas próprias, rotuladas. Migration 0173.
    discount: Mapped[str | None] = mapped_column(Text, nullable=True)
    affiliate: Mapped[str | None] = mapped_column(Text, nullable=True)
    ads: Mapped[str | None] = mapped_column(Text, nullable=True)
    coupon: Mapped[str | None] = mapped_column(Text, nullable=True)
    # "Oferta" — mesmo padrão dos 4 acima. Migration 0213.
    offer: Mapped[str | None] = mapped_column(Text, nullable=True)
    # M-11 (18/11/2026, migration 0502): campos próprios da aba Contas no
    # lugar dos textos livres discount/coupon/affiliate/offer (que ficam no
    # banco, fora da tela). Até que dia/mês vão o desconto e o cupom ("26/06")
    # e quanto pode gastar com afiliado / limite de oferta, em % (4 = 4%).
    # Não entram no cálculo de preço.
    desconto_ate: Mapped[str | None] = mapped_column(Text, nullable=True)
    cupom_ate: Mapped[str | None] = mapped_column(Text, nullable=True)
    afiliado_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    oferta_limite_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    # M-55 (25/11/2026, migration 0511): Desconto (%) da conta, só anotação
    # como o Afiliado (não entra no preço). Campo novo: não é o `discount`
    # antigo nem o "Desconto: 0" da Obs.
    desconto_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    # M-56 (migration 0511): teto de Afiliado % + Desconto % + Ads % da conta
    # (vazio = sem teto). Só o administrador grava; todos veem. Fora do preço.
    custo_total_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    # M-85 (26/11/2026, migration 0519): Margem mínima (%) da conta, em % como o
    # Custo total (25 = 25%). Só o administrador vê e grava. M-86: preenchida, o
    # Custo total acima deixa de ser digitado e é calculado e gravado pelo
    # servidor (services/pricing/custo_total.custo_total_pela_margem_minima).
    # Fora do cálculo do preço. M-497 (05/12/2026): é a mínima que segura o
    # pedido na Margem quando a categoria de venda do item obedece a margem
    # mínima (routers/margens._MARGEM_MINIMA_SQL); categoria que não obedece
    # tem mínima 0. M-506 (05/12/2026): a mínima antiga (produto, categoria,
    # Queima de estoque, 9%) não decide mais nada — item sem categoria de
    # venda, sem conta ou com esta coluna vazia não é liberado e ganha um
    # motivo (_MOTIVO_SEM_MINIMA_SQL). A Condição de venda do produto vigente
    # continua valendo por cima.
    margem_minima_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    # M-586 (07/12/2026, migration 0587): a caixinha "Salvado" da aba Contas. Marcada, a linha
    # Salvado (todos os códigos com a Condição Salvado) precisa de anúncio nesta conta, mesmo sem
    # preço — sem anúncio, cartão vermelho; desmarcada, a linha Salvado não acende "sem
    # integração" nem "sem anúncio" aqui (lib/cartaoVermelho.ts). No ML o par grava junto; a
    # coluna de catálogo segue a da conta base. Nada a ver com a categoria de venda "salvado".
    exige_anuncio_salvado: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # M-53 (migration 0511): o Clássico e o Premium da mesma conta ML de kit
    # têm o mesmo `par_id` (nas outras linhas NULL). A aba Contas mostra o par
    # numa linha e a API grava as duas juntas; a grade, o cálculo, o envio e a
    # Margem continuam com as duas linhas separadas.
    par_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True, index=True)
    store_info_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("store_info.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # Slot-to-segment binding (one FK per shipping{N}/margin{N} pair). Lets
    # analysts JOIN slot{N}_segment_id → segments to see which subtype each
    # slot represents on a given account. Calc code keeps reading
    # shipping{N} / margin{N} directly by position; the slots are what the
    # Margem view (frete "Projetado") and the M-91 column shift use.
    # M-93 (migration 0520): slot6..10 for categories 6..10.
    slot1_segment_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("segments.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    slot2_segment_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("segments.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    slot3_segment_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("segments.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    slot4_segment_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("segments.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    slot5_segment_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("segments.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    slot6_segment_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("segments.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    slot7_segment_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("segments.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    slot8_segment_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("segments.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    slot9_segment_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("segments.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    slot10_segment_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("segments.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    integration_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("integrations.id", ondelete="SET NULL"),
        nullable=True,
    )
    sort_order: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    # Catálogo ML (06/10/2026, migration 0378). 'kit' = a conta de sempre.
    # 'catalogo' = coluna de catálogo ligada numa conta ML de kit (a "base",
    # `conta_base_id`): sem integração própria (Margem, frete projetado e
    # Lojas só enxergam a base), e comissão/margens/fretes/anotações vêm da
    # base na hora do cálculo — a filha não guarda números.
    canal: Mapped[str] = mapped_column(
        Text, nullable=False, default=CANAL_KIT, server_default=text("'kit'")
    )
    conta_base_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("pricing_accounts.id", ondelete="CASCADE"),
        nullable=True,
    )


class PricingProduct(Base, TimestampMixin):
    __tablename__ = "pricing_products"
    __table_args__ = (
        # Same SKU can repeat across departments (mala vs celular vs catalogo).
        # The original UQ was (user_id, sku); migration 0049 widened it to
        # include `department` so segments can fork pricing for the same code.
        UniqueConstraint(
            "user_id", "sku", "department", name="uq_pricing_products_user_sku_dept"
        ),
        # Prazo da garantia do produto (06/11/2026, migration 0459): 0 a 120
        # meses (0 = sem garantia, migration 0460: "se for avulso não tem
        # garantia"); NULL = sem prazo cadastrado.
        CheckConstraint(
            "garantia_meses IS NULL OR garantia_meses BETWEEN 0 AND 120",
            name="garantia_meses",
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    product_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("products.id", ondelete="SET NULL"),
        nullable=True,
    )
    sku: Mapped[str] = mapped_column(String(2048), nullable=False)
    name: Mapped[str] = mapped_column(String(512), nullable=False)
    segment_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("segments.id", ondelete="RESTRICT"),
        nullable=False,
    )
    # Legacy enum column kept in sync with segment_id's root; the unique
    # constraint includes it so the same SKU can fork pricing per department.
    department: Mapped[Department | None] = mapped_column(
        _enum(Department, "department"), nullable=True
    )
    bling_cost_price: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    cost_kit1: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), nullable=False, default=Decimal("0"), server_default=text("0")
    )
    cost_kit2: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    cost_kit3: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    cost_kit4: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    cost_kit5: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    cost_kit6: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    cost_kit7: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    cost_kit8: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    # Custo base do anúncio de catálogo do ML (coluna "Catálogo" em Produtos,
    # migration 0378): entra na conta como os Kit 1..8. NULL = sem preço de
    # catálogo — as colunas de catálogo mostram "—" e não enviam.
    preco_catalogo: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    description: Mapped[str | None] = mapped_column(String(256), nullable=True)
    model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # 1000 chars (Eduardo, 03/09): cabe colar VÁRIOS EANs na mesma linha
    # (uma linha agrupa as cores i238,i239,... e cada cor tem EAN próprio).
    ean: Mapped[str | None] = mapped_column(String(4000), nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    in_catalog: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # Link das fotos do produto (pasta do MEGA com todas as cores) —
    # aba Produtos mostra ícone de câmera que abre pra ver/baixar.
    fotos_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Caminho da pasta DENTRO da conta MEGA (ex.: "/Fotos/Redmi 13C").
    # Alimentado pela sincronização/upload via sidecar MEGAcmd; é o alvo
    # do mega-put quando o operador sobe fotos pelo DaVinci.
    fotos_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Quantas fotos/vídeos existem na pasta (contado pelo sidecar via
    # mega-find; NULL = nunca contado). Atualizado no sync/refresh/upload.
    fotos_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    videos_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Embalagens (Eduardo, 29/09/2026): foto de caixa, embalagem e arte de
    # impressão ficam na subpasta "Embalagens" DENTRO da pasta de fotos —
    # mesma pasta da linha, link próprio. O que está lá dentro não conta em
    # fotos_count/videos_count e não aparece no portal das agências.
    # A caixa é da LINHA: upload e contagem gravam em todos os produtos com o
    # mesmo fotos_path. embalagens_count NULL = nunca contado.
    embalagens_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    embalagens_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    embalagens_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Quando as três contagens acima foram feitas pela última vez (upload,
    # "Recontar", botão da aba ou o cron da madrugada). A tela mostra isto
    # para o operador saber se o número está velho.
    midias_contadas_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Tag de estoque prioritária (ci/pi/ra/sa/sp/us/cd). Eduardo (2026-08-27):
    # "a tag que eu colocar la, o sku com a tag, ja deve trocar, porque a
    # prioridade e ele" — o robô (services/prioridade_estoque.py) troca o item
    # do pedido no Bling pra essa tag ANTES da emissão de NF, se o SKU alvo
    # existir no Bling com saldo virtual suficiente. NULL = sem prioridade.
    prioridade_estoque: Mapped[str | None] = mapped_column(String(8), nullable=True)
    # Certificado do produto (Tabela de Preços › Produtos, migration 0457):
    # escolhido na coluna Modelo. NULL = ainda sem vínculo — a tela tenta o
    # código no fim do nome ("… - USM003"), como no 1º dia.
    certificacao_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("financeiro_suprimentos.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Prazo da garantia do produto, em meses (coluna "Garantia (meses)" da aba
    # Produtos, 06/11/2026 — "cada produto tem um prazo único de garantia").
    # Aumentar vale para todas as vendas; diminuir, só para as vendas a partir
    # da mudança; corrigir no mesmo dia desfaz o valor anterior: quem decide é
    # a vigência (`PricingGarantiaPrazo`, gravada a cada mudança) e
    # services/garantia_prazo.py. NULL = sem prazo cadastrado; 0 = sem
    # garantia (o produto avulso).
    garantia_meses: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)


class PricingGarantiaPrazo(Base):
    """Cada mudança do prazo da garantia de um produto (06/11/2026): a vigência
    (o prazo vale desde `vale_desde`) e o log (quem mudou, de quanto para
    quanto). Só recebe linha nova. `meses` NULL = apagou o prazo; 0 = sem
    garantia."""

    __tablename__ = "pricing_garantia_prazo"
    __table_args__ = (
        Index(
            "ix_pricing_garantia_prazo_pricing_product_id_vale_desde",
            "pricing_product_id",
            "vale_desde",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    pricing_product_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("pricing_products.id", ondelete="CASCADE"),
        nullable=False,
    )
    meses: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    meses_anterior: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    vale_desde: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    user_nome: Mapped[str | None] = mapped_column(Text, nullable=True)


class PricingOverride(Base, TimestampMixin):
    __tablename__ = "pricing_overrides"
    __table_args__ = (
        UniqueConstraint(
            "pricing_product_id",
            "pricing_account_id",
            name="uq_pricing_overrides_product_account",
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    pricing_product_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("pricing_products.id", ondelete="CASCADE"),
        nullable=False,
    )
    pricing_account_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("pricing_accounts.id", ondelete="CASCADE"),
        nullable=False,
    )
    price_override: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    cell_status: Mapped[CellStatus] = mapped_column(
        _enum(CellStatus, "cell_status"),
        nullable=False,
        default=CellStatus.AUTO,
        server_default=text("'auto'"),
    )
    # Operator-picked highlight color (Excel-style). NULL = no highlight.
    # Allowed values are whitelisted at the API; column itself is free-form
    # short string so we can add palette entries without a migration.
    cell_color: Mapped[str | None] = mapped_column(String(20), nullable=True)


class AuditDismissedSku(Base):
    __tablename__ = "audit_dismissed_skus"
    __table_args__ = (
        UniqueConstraint("user_id", "sku", name="uq_audit_dismissed_skus_user_sku"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    sku: Mapped[str] = mapped_column(Text, nullable=False)
    dismissed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )


# M-1005 (17/12/2026, migration 0683): o código de vínculo próprio de cada conta, numa faixa que
# nenhum código de loja usa (os do Bling têm 9 dígitos). A sequência nunca volta atrás: um número
# dado não é dado de novo, nem depois de a migração descer e subir (o downgrade deixa a sequência).
CODIGO_VINCULO_PRIMEIRO = 800000000000001
CODIGO_VINCULO_ULTIMO = 800999999999999
codigo_vinculo_seq = Sequence(
    "store_info_codigo_vinculo_seq",
    start=CODIGO_VINCULO_PRIMEIRO,
    minvalue=CODIGO_VINCULO_PRIMEIRO,
    maxvalue=CODIGO_VINCULO_ULTIMO,
    cycle=False,
    data_type=BigInteger,
    metadata=Base.metadata,
)


class StoreInfo(Base, TimestampMixin):
    __tablename__ = "store_info"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    platform: Mapped[str] = mapped_column(String(64), nullable=False)
    # Tipo da loja sem tabela de preços (Site). Carrefour/Netshoes usam
    # PricingAccount desde a migration 0379, que converte os tipos legados.
    manual_departments: Mapped[list[str] | None] = mapped_column(ARRAY(Text), nullable=True)
    segment: Mapped[str | None] = mapped_column(String(128), nullable=True)
    freight: Mapped[str | None] = mapped_column(String(128), nullable=True)
    cpf_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # Equipe de vendas da loja (o `id` do cadastro de equipes: 101, 102, 103…):
    # é ela que decide quem vê a loja (team_scope). Desde 03/11/2026 (0445)
    # anda junto com `commercial_team` (o `numero`: 1, 2, 3…, a "Equipe" da
    # tela de Lojas): gravar um grava o outro (`team_scope.equipe_de_vendas` /
    # `numero_da_equipe`). Desde a 0659 (M-921) a chave garante que existe.
    sales_team: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("equipes.id", ondelete="RESTRICT"), nullable=True
    )
    commercial_team: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("equipes.numero", ondelete="RESTRICT"), nullable=True
    )
    account_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    server: Mapped[str | None] = mapped_column(String(64), nullable=True)
    cnpj: Mapped[str | None] = mapped_column(String(32), nullable=True)
    email: Mapped[str | None] = mapped_column(String(256), nullable=True)
    observation: Mapped[str | None] = mapped_column(Text, nullable=True)
    shipping_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    return_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    phone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    password_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    link: Mapped[str | None] = mapped_column(Text, nullable=True)
    integration_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("integrations.id", ondelete="SET NULL"),
        nullable=True,
    )
    sort_order: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    # Lojas screen extras (migration 0043).
    bling_store_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    upseseller: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    duoker: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    uf_restrictions: Mapped[list[str] | None] = mapped_column(
        ARRAY(Text), nullable=True
    )
    # Exceções de envio POR LOJA (migration 0216): o que PODE ir pras UFs do
    # campo "Restrição" acima (uf_restrictions). O sweep automático de NF
    # barra o pedido pra essas UFs que não casa nenhuma exceção: Aguardando
    # Cancelamento com "restrição" nas Observações (a restrição Apple→RJ da
    # Shopee segue hardcoded à parte; no ML vale pela trava do ML, mesmo com
    # o automático do ML desligado). Loja sem Restrição ou sem exceção = nada
    # é barrado. Cada regra LIBERA quando:
    #   {"tipo": "valor", "valor": 700}       → valor total < 700
    #   {"tipo": "sku", "termos": [...]}      → algum item tem o SKU
    #   {"tipo": "palavra", "termos": [...]}  → nome de algum item contém
    # (regras antigas podem carregar "uf" — chave ignorada.) NULL/[] = sem
    # exceções.
    excecoes: Mapped[list[dict] | None] = mapped_column(JSONB, nullable=True)
    # M-676 (Harry 09/12/2026, migration 0598): os centros de custo que a Restrição barra
    # ("celular", "eletro", "mala"). O pedido só é barrado se a UF estiver marcada E algum item for
    # de um centro marcado (centro do cadastro do produto); as exceções continuam liberando por
    # cima. NULL/[] = nenhum centro marcado = a Restrição não barra nada. A 0598 marcou, nas contas
    # que tinham UF, os centros da própria conta (coluna Tipo), para nada mudar sozinho.
    restricao_centros: Mapped[list[str] | None] = mapped_column(ARRAY(Text), nullable=True)
    # "Arquivada": loja suspensa tirada de circulação. Quando != NULL, some da
    # tela Lojas (e a integração vinculada é arquivada junto). NULL = ativa.
    # Migration 0170.
    archived_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # NF automáticas (migration 0196): cada loja aponta pra um cadastro de
    # Faturador / Etiqueta / Impressão. A coluna "Impressão" substitui "Frete"
    # na tela Lojas. NULL = sem cadastro atribuído. FK SET NULL.
    nf_faturador_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("nf_faturador.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Migration 0228: faturador POR TIPO pra contas que vendem 2+ tipos na
    # mesma loja (Eduardo, 2026-08-26: "celular e um faturador, eletro que
    # vende na mesma conta e outra"). Dict {slug do tipo: uuid str do
    # nf_faturador}, ex. {"celular": "…", "eletro": "…"}; os slugs são os da
    # coluna Tipo (departments). NULL/{} = regra única (nf_faturador_id
    # acima, que segue como fallback). Sem FK (JSONB). Só cadastro — a regra
    # de emissão é programada depois (mesmo estado do Faturador produto).
    nf_faturador_por_tipo: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # Migration 0226: faturador que emite a NF PRODUTO desta loja (coluna
    # "Faturador produto" na tela Lojas; mesma lista de faturadores). NULL =
    # sem cadastro. Só cadastro — a regra de emissão é programada depois.
    nf_faturador_produto_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("nf_faturador.id", ondelete="SET NULL"),
        nullable=True,
    )
    nf_etiqueta_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("nf_etiqueta.id", ondelete="SET NULL"),
        nullable=True,
    )
    nf_impressao_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("nf_impressao.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Migration 0222: horários (BRT) em que as etiquetas desta loja são
    # impressas, "HH:MM" separados por vírgula. NULL/vazio = contínuo.
    etiqueta_horarios: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Migration 0223: regra de sábado (só Mercado Livre). Correios segue
    # contínuo; agência emite uma vez em `etiqueta_sabado_horario` ("HH:MM"
    # BRT) e só para os estoques de `etiqueta_sabado_tags` (slugs por vírgula).
    etiqueta_sabado_horario: Mapped[str | None] = mapped_column(Text, nullable=True)
    etiqueta_sabado_tags: Mapped[str | None] = mapped_column(Text, nullable=True)
    # O banco da conta, da aba Banco (M-438, migration 0562). NULL = sem banco.
    banco_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("bancos.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    # M-1005 (17/12/2026, migration 0683): o código de vínculo próprio da conta, que o pedido do
    # DaVinci usa para achar a conta quando ela não tem o código da loja (bling_store_id, que NÃO
    # é tocado). Toda conta tem um (a antiga ganhou na migração; a nova, ao nascer, pela
    # sequência). Escondido: fora de todo schema de resposta e do PATCH; ninguém vê nem digita.
    # Só a cópia do ERP lê (reference.sql, "contas_cadastro" → bling_compat.store_code).
    codigo_vinculo: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        unique=True,
        server_default=codigo_vinculo_seq.next_value(),
    )


class StoreInfoImpressao(Base):
    """Tipos de Impressão ADICIONAIS de uma conta (migration 0544, 02/12/2026).

    Pedido do dono: "tem lugar que faz agência, correios e flex" — a conta passa a aceitar mais
    de um tipo. O PRINCIPAL continua em `store_info.nf_impressao_id` e é o ÚNICO que o robô da NF
    (`nf_auto_enfileirar.loja_emite_agora`) e a coluna Envio (`envio_modo.modo_do_cadastro`) leem:
    esta tabela só registra os outros modos pelos quais a conta também despacha, e nada na
    operação a consulta. Tabela à parte (e não coluna em `store_info`) para o model da conta não
    mudar: quem lê `StoreInfo` segue igual mesmo antes de a migration rodar.
    """

    __tablename__ = "store_info_impressao"

    store_info_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("store_info.id", ondelete="CASCADE"),
        primary_key=True,
    )
    nf_impressao_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("nf_impressao.id", ondelete="CASCADE"),
        primary_key=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class StoreInfoFlex(Base):
    """A tag de envio do Flex de cada conta (M-357, migration 0557, 03/12/2026).

    `flex_tag_id` é a ESCOLHIDA na coluna Flex de Cadastros › Contas: a linha da Tag de envio em
    `produto_cadastros` (renomear acompanha; RESTRICT, a tag escolhida não sai). Os três campos
    "em uso" são do robô do Flex (M-370, `services/flex_tag_em_uso`): a tela só os esvazia, com "—".
    Tabela à parte, como a `store_info_impressao`, para quem lê `StoreInfo` seguir igual mesmo antes
    de a migration rodar (services/store_info_flex confere se ela existe).
    """

    __tablename__ = "store_info_flex"

    store_info_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("store_info.id", ondelete="CASCADE"),
        primary_key=True,
    )
    flex_tag_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("produto_cadastros.id", ondelete="RESTRICT"),
        nullable=True,
    )
    tag_em_uso: Mapped[str | None] = mapped_column(Text, nullable=True)
    cidade_em_uso: Mapped[str | None] = mapped_column(Text, nullable=True)
    em_uso_desde: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PricingPushIdempotency(Base):
    __tablename__ = "pricing_push_idempotency"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    response: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class PricingPushConfirmacao(Base):
    """Conferência do preço VIVO na Amazon depois de um envio.

    O envio pela Listings API é aceito e guardado, mas a Amazon decide depois se
    aplica (16/09/2026: 445 aceito, loja seguiu a 599). Um cron lê o preço vivo
    minutos depois de cada envio e registra aqui: `confirmado`, `divergente`
    (com a lista em `divergentes`) ou `sem_leitura` (API não respondeu; o
    próximo tick tenta de novo enquanto a janela durar)."""

    __tablename__ = "pricing_push_confirmacao"

    push_key: Mapped[str] = mapped_column(String(128), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    account_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    product_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    integration_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    preco_enviado: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    conferidos: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    divergentes: Mapped[list] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    conferido_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )
