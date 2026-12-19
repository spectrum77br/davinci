"""Cadastros › Banco: banco, agência e conta de uma empresa cadastrada (M-438, migration 0562).

As contas (`store_info.banco_id`) e as cotas do Consórcio (`financeiro_consorcio.banco_id`) apontam
para cá. Sem relationship() de propósito: com ela, apagar pelo ORM limparia as ligações em vez de o
RESTRICT recusar.

M-1067 (Financeiro fase 1, 17/12/2026, migration 0698): a linha passa a ser a CONTA FINANCEIRA, sem
trocar de tabela (as ligações das Contas e do Consórcio ficam):
  • `tipo`: 'banco' | 'caixa' | 'carteira'; `nome` (obrigatório; o sugerido é "empresa · banco" em
    minúsculas); `ativa` (padrão sim);
  • `saldo_inicial` e `data_saldo`, opcionais (só administrador, com a senha extra);
  • `plataforma` e `store_info_id`, só na carteira (a carteira da conta de marketplace que a
    Conciliação lê: uma por conta, sem saldo inicial digitado);
  • banco, agência e conta obrigatórios só no tipo 'banco'; a empresa, em 'banco' e 'caixa' (a
    carteira sem empresa é a pendência da conta de marketplace sem banco).
"""

from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import Boolean, CheckConstraint, Date, ForeignKey, Index, Numeric, Text, text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin

TIPOS_CONTA_FINANCEIRA = ("banco", "caixa", "carteira")
# M-1118: o que a categoria da conta financeira faz (o mesmo `tipo` de hoje).
FUNCIONA_COMO = TIPOS_CONTA_FINANCEIRA
# M-1118: o banco do cadastro só pode ser de uma categoria que funciona como banco ou carteira.
FUNCIONA_COM_BANCO = ("banco", "carteira")
CADASTRO_NOME_MAX = 100


class ContaFinanceiraCategoria(Base, TimestampMixin):
    """M-1118: Cadastros › Financeiro › Conta financeira › Categoria (banco, caixa, carteira…)."""

    __tablename__ = "conta_financeira_categorias"
    __table_args__ = (
        CheckConstraint(
            "funciona_como IN ('banco', 'caixa', 'carteira')", name="funciona_como_valido"
        ),
        CheckConstraint("length(btrim(nome)) > 0", name="nome_preenchido"),
        CheckConstraint(f"length(nome) <= {CADASTRO_NOME_MAX}", name="nome_tamanho"),
        Index("uq_conta_financeira_categorias_nome", text("lower(nome)"), unique=True),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    nome: Mapped[str] = mapped_column(Text, nullable=False)
    funciona_como: Mapped[str] = mapped_column(Text, nullable=False)
    ativa: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )


class ContaFinanceiraBanco(Base, TimestampMixin):
    """M-1118: Cadastros › Financeiro › Conta financeira › Banco (stone, inter, mercado pago…)."""

    __tablename__ = "conta_financeira_bancos"
    __table_args__ = (
        CheckConstraint("length(btrim(nome)) > 0", name="nome_preenchido"),
        CheckConstraint(f"length(nome) <= {CADASTRO_NOME_MAX}", name="nome_tamanho"),
        Index("uq_conta_financeira_bancos_nome", text("lower(nome)"), unique=True),
        Index("ix_conta_financeira_bancos_categoria_id", "categoria_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    nome: Mapped[str] = mapped_column(Text, nullable=False)
    categoria_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("conta_financeira_categorias.id", ondelete="RESTRICT"),
        nullable=False,
    )
    ativo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )


class Banco(Base, TimestampMixin):
    __tablename__ = "bancos"
    __table_args__ = (
        Index(
            "uq_bancos_empresa_banco_agencia_conta",
            "company_id",
            text("lower(btrim(banco))"),
            text("lower(btrim(agencia))"),
            text("lower(btrim(conta))"),
            unique=True,
        ),
        # M-1067: uma carteira por conta de marketplace.
        Index(
            "uq_bancos_store_info_id",
            "store_info_id",
            unique=True,
            postgresql_where=text("store_info_id IS NOT NULL"),
        ),
        CheckConstraint("tipo IN ('banco', 'caixa', 'carteira')", name="tipo"),
        CheckConstraint(
            "tipo <> 'banco' OR (banco IS NOT NULL AND agencia IS NOT NULL AND conta IS NOT NULL)",
            name="banco_completo",
        ),
        CheckConstraint("tipo = 'carteira' OR company_id IS NOT NULL", name="empresa"),
        CheckConstraint(
            "tipo = 'carteira' OR (plataforma IS NULL AND store_info_id IS NULL)",
            name="so_carteira",
        ),
        CheckConstraint(
            "store_info_id IS NULL OR (saldo_inicial IS NULL AND data_saldo IS NULL)",
            name="carteira_conciliacao_sem_saldo",
        ),
        # M-1118: o banco do cadastro é obrigatório no tipo banco e fica vazio no caixa.
        CheckConstraint(
            "tipo <> 'banco' OR banco_cadastro_id IS NOT NULL", name="banco_do_cadastro"
        ),
        CheckConstraint("tipo <> 'caixa' OR banco_cadastro_id IS NULL", name="caixa_sem_banco"),
        Index("ix_bancos_categoria_id", "categoria_id"),
        Index("ix_bancos_banco_cadastro_id", "banco_cadastro_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    company_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="RESTRICT"),
        nullable=True,
    )
    banco: Mapped[str | None] = mapped_column(Text, nullable=True)
    agencia: Mapped[str | None] = mapped_column(Text, nullable=True)
    conta: Mapped[str | None] = mapped_column(Text, nullable=True)
    # M-1067
    tipo: Mapped[str] = mapped_column(
        Text, nullable=False, default="banco", server_default=text("'banco'")
    )
    nome: Mapped[str] = mapped_column(Text, nullable=False)
    saldo_inicial: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    data_saldo: Mapped[date | None] = mapped_column(Date, nullable=True)
    ativa: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    plataforma: Mapped[str | None] = mapped_column(Text, nullable=True)
    store_info_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("store_info.id", ondelete="SET NULL"),
        nullable=True,
    )
    # M-1118
    categoria_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("conta_financeira_categorias.id", ondelete="RESTRICT"),
        nullable=False,
    )
    banco_cadastro_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("conta_financeira_bancos.id", ondelete="RESTRICT"),
        nullable=True,
    )
