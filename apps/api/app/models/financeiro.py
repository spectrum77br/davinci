from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    Numeric,
    SmallInteger,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class ContaAReceber(Base, TimestampMixin):
    __tablename__ = "financeiro_contas_a_receber"
    __table_args__ = (CheckConstraint("valor > 0", name="valor_positivo"),)

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    descricao: Mapped[str] = mapped_column(Text)
    pagador: Mapped[str | None] = mapped_column(Text)
    valor: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    vencimento: Mapped[date] = mapped_column(Date, index=True)
    data_recebimento: Mapped[date | None] = mapped_column(Date)


class FinanceiroConsorcio(Base, TimestampMixin):
    __tablename__ = "financeiro_consorcio"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    credito: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    emp: Mapped[str | None] = mapped_column(Text, nullable=True)
    grupo: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cota: Mapped[int | None] = mapped_column(Integer, nullable=True)
    alienacao: Mapped[str | None] = mapped_column(Text, nullable=True)
    nf: Mapped[str | None] = mapped_column(Text, nullable=True)
    parc_a_pagar: Mapped[int | None] = mapped_column(Integer, nullable=True)
    lance: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    valor_parc: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    atualizado: Mapped[date | None] = mapped_column(Date, nullable=True)
    fundo_reserva: Mapped[str | None] = mapped_column(Text, nullable=True)
    obs: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Imposto 1% digitado na tela (0447). NULL = automático (1% do crédito nas
    # cotas com lance, calculado na tela); 0 = zerado à mão.
    imposto1_manual: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    # Banco da cota (0559), texto livre digitado na tela. NULL = sem banco.
    banco: Mapped[str | None] = mapped_column(Text, nullable=True)
    # O banco escolhido da aba Banco (M-438, 0562); não se mistura com o texto acima.
    banco_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("bancos.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )


# Valores do Certificado (sempre em minúsculas; '' ou NULL = sem certificado).
# A trava do banco (ck_financeiro_suprimentos_..._certificado, migrations 0083 e
# 0512) aceita estes e ''. Anvisa entrou com a M-68 (26/11/2026) e é SÓ MANUAL:
# não existe consulta de Anvisa, e as consultas da Anatel e do Inmetro não se
# ligam a uma linha Anvisa nem a mudam (`so_manual`).
CERTIFICADOS = ("anatel", "inmetro", "anvisa", "isento")
CERTIFICADOS_SO_MANUAIS = frozenset({"anvisa"})


class FinanceiroSuprimentos(Base, TimestampMixin):
    __tablename__ = "financeiro_suprimentos"
    __table_args__ = (
        # Prazo da garantia do certificado (06/11/2026, migration 0461): 0 a
        # 120 meses (0 = sem garantia), como a coluna da Tabela de Preços.
        CheckConstraint(
            "garantia_meses IS NULL OR garantia_meses BETWEEN 0 AND 120",
            name="garantia_meses",
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    produto: Mapped[str | None] = mapped_column(Text, nullable=True)
    modelo: Mapped[str | None] = mapped_column(Text, nullable=True)
    nome_comercial: Mapped[str | None] = mapped_column(Text, nullable=True)
    certificado: Mapped[str | None] = mapped_column(Text, nullable=True)
    numero: Mapped[str | None] = mapped_column(Text, nullable=True)
    valor: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    inicio: Mapped[date | None] = mapped_column(Date, nullable=True)
    fim: Mapped[date | None] = mapped_column(Date, nullable=True)
    # Campos cadastrados/corrigidos pelo usuário não são substituídos pela consulta oficial.
    campos_manuais: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
    pdf_nome: Mapped[str | None] = mapped_column(Text, nullable=True)
    # A listagem e a exportação usam só os metadados, sem carregar os anexos.
    pdf_arquivo: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True, deferred=True)
    anatel_numero: Mapped[str | None] = mapped_column(Text, nullable=True, unique=True)
    anatel_dados: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    anatel_consultado_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    anatel_encontrado: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    inmetro_chave: Mapped[str | None] = mapped_column(Text, nullable=True, unique=True)
    inmetro_dados: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    inmetro_consultado_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    inmetro_encontrado: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # Garantia (meses) do certificado (06/11/2026, "em certificações adicione
    # o campo garantia, e aí ele passa a mudar de acordo com o certificado"):
    # mudar aqui muda a Garantia (meses) de todos os produtos da Tabela de
    # Preços deste certificado (services/certificacao_produto.py). NULL = o
    # certificado não define o prazo (os produtos ficam com o deles); 0 = sem
    # garantia. A sincronização da Anatel/Inmetro não mexe neste campo.
    garantia_meses: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)

    @property
    def tem_pdf(self) -> bool:
        return bool(self.pdf_nome)

    @property
    def so_manual(self) -> bool:
        """Certificado só manual (Anvisa, M-68): as consultas da Anatel e do
        Inmetro não se ligam a esta linha nem a mudam."""
        return (self.certificado or "").strip().lower() in CERTIFICADOS_SO_MANUAIS


class FinanceiroSuprimentoSku(Base):
    """SKU da certificação (M-69, 26/11/2026, migration 0512): coluna "SKU" da
    aba Importação › Certificações. É a ligação entre o certificado e os
    produtos (services/certificacao_produto.py): o produto da Tabela de Preços
    com esse SKU passa a ter este certificado. Guardado SEM a tag, como a
    family() do ERP ("dg019.ra" → "dg019"; "uaf001m1.110" → "uaf001m1"). A
    chave é o próprio SKU: um SKU fica num certificado só. Excluir o
    certificado apaga os SKUs dele."""

    __tablename__ = "financeiro_suprimento_skus"

    sku: Mapped[str] = mapped_column(Text, primary_key=True)
    suprimento_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("financeiro_suprimentos.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(),
    )


class CertificacoesSyncState(Base):
    __tablename__ = "certificacoes_sync_state"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    ultima_tentativa_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ultimo_sucesso_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    proxima_tentativa_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    erro: Mapped[str | None] = mapped_column(Text)
    source_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    source_sha256: Mapped[str | None] = mapped_column(Text)
    resumo: Mapped[dict | None] = mapped_column(JSONB)


class CertificacoesSyncHistorico(Base):
    __tablename__ = "certificacoes_sync_historico"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    suprimento_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("financeiro_suprimentos.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    anatel_numero: Mapped[str | None] = mapped_column(Text, nullable=True)
    fonte: Mapped[str] = mapped_column(
        Text, nullable=False, default="anatel", server_default="anatel",
    )
    chave_fonte: Mapped[str | None] = mapped_column(Text, nullable=True)
    ocorrido_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(),
    )
    evento: Mapped[str] = mapped_column(Text, nullable=False)
    antes: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    depois: Mapped[dict] = mapped_column(JSONB, nullable=False)


class FinanceiroSimulacao(Base, TimestampMixin):
    __tablename__ = "financeiro_simulacao"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    # Cabeçalho
    numero_cotacao: Mapped[str | None] = mapped_column(Text, nullable=True)
    cliente: Mapped[str | None] = mapped_column(Text, nullable=True)
    data: Mapped[date | None] = mapped_column(Date, nullable=True)
    processo: Mapped[str | None] = mapped_column(Text, nullable=True)
    exportador: Mapped[str | None] = mapped_column(Text, nullable=True)
    pais_origem: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Mercadoria
    descricao: Mapped[str | None] = mapped_column(Text, nullable=True)
    fornecedor: Mapped[str | None] = mapped_column(Text, nullable=True)
    quantidade: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ncm: Mapped[str | None] = mapped_column(Text, nullable=True)
    descricao_ncm: Mapped[str | None] = mapped_column(Text, nullable=True)
    invoice_numero: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Logística
    porto_origem: Mapped[str | None] = mapped_column(Text, nullable=True)
    porto_destino: Mapped[str | None] = mapped_column(Text, nullable=True)
    etd: Mapped[date | None] = mapped_column(Date, nullable=True)
    eta: Mapped[date | None] = mapped_column(Date, nullable=True)
    taxa_cambio: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    # Custos USD
    frete_seguro_usd: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    valor_unitario_usd: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    # Alíquotas NCM (snapshot)
    aliquota_ii: Mapped[Decimal | None] = mapped_column(Numeric(7, 4), nullable=True)
    aliquota_ipi: Mapped[Decimal | None] = mapped_column(Numeric(7, 4), nullable=True)
    aliquota_pis: Mapped[Decimal | None] = mapped_column(Numeric(7, 4), nullable=True)
    aliquota_cofins: Mapped[Decimal | None] = mapped_column(Numeric(7, 4), nullable=True)
    # Outras taxas (BRL — taxas brasileiras fixas; entram no cálculo USD ÷ câmbio)
    taxa_siscomex_brl: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    armazenagem_brl: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    despachante_sda_brl: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    despachante_honorarios_brl: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    corretagem_cambio_brl: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    inspecao_brl: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    outras_taxas_brl: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    taxa_bl_brl: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    # Alíquotas finais
    aliquota_taxas_gerais: Mapped[Decimal | None] = mapped_column(Numeric(7, 4), nullable=True)
    aliquota_impostos_fed: Mapped[Decimal | None] = mapped_column(Numeric(7, 4), nullable=True)
    aliquota_icms: Mapped[Decimal | None] = mapped_column(Numeric(7, 4), nullable=True)
    frete_nacional_usd: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    aliquota_intermediacao: Mapped[Decimal | None] = mapped_column(Numeric(7, 4), nullable=True)
    # Vínculo com o lote da Importação (pra anexar o PDF da simulação)
    lote_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("import_lotes.id", ondelete="SET NULL"),
        nullable=True,
    )


class DNPConfig(Base):
    __tablename__ = "dnp_config"

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    dolar_dia: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    certificado: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class DNPProduto(Base, TimestampMixin):
    __tablename__ = "dnp_produtos"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    produto: Mapped[str | None] = mapped_column(Text, nullable=True)
    link: Mapped[str | None] = mapped_column(Text, nullable=True)
    fabrica: Mapped[str | None] = mapped_column(Text, nullable=True)
    modelo: Mapped[str | None] = mapped_column(Text, nullable=True)
    moq: Mapped[int | None] = mapped_column(Integer, nullable=True)
    descricao: Mapped[str | None] = mapped_column(Text, nullable=True)
    foto_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    valor_usd: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    projecao_compra: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fator: Mapped[Decimal | None] = mapped_column(Numeric(8, 4), nullable=True)
    venda_estimada: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    frete: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    comissao: Mapped[Decimal | None] = mapped_column(Numeric(7, 4), nullable=True)
    inmetro: Mapped[str | None] = mapped_column(Text, nullable=True)
    obs: Mapped[str | None] = mapped_column(Text, nullable=True)


class NCMCache(Base):
    __tablename__ = "ncm_cache"

    ncm: Mapped[str] = mapped_column(Text, primary_key=True)
    descricao: Mapped[str | None] = mapped_column(Text, nullable=True)
    aliquota_ii: Mapped[Decimal | None] = mapped_column(Numeric(7, 4), nullable=True)
    aliquota_ipi: Mapped[Decimal | None] = mapped_column(Numeric(7, 4), nullable=True)
    aliquota_pis: Mapped[Decimal | None] = mapped_column(Numeric(7, 4), nullable=True)
    aliquota_cofins: Mapped[Decimal | None] = mapped_column(Numeric(7, 4), nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
