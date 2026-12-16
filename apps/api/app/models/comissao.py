"""M-955 (15/12/2026, Prévia 168): a Comissão das equipes (Vendas › Faturamento › Comissão).

- `ComissaoPagamento`: a FOTO do mês de uma equipe no dia em que o botão Financeiro lançou a conta a
  pagar dela (uma linha por equipe × mês). Mês lançado é lido daqui, sem recalcular.
  `financeiro_conta_id` é a conta: excluí-la em Financeiro › Contas deixa a linha sem conta (ON
  DELETE SET NULL), e linha sem conta = mês NÃO lançado: ele e o estorno dele ficam livres, e o
  lançamento seguinte aproveita a linha.
  `estorno` é o que foi descontado (positivo) e `estorno_de_id`, a linha do mês descontado (3 meses
  antes, da mesma equipe).
- `ComissaoPagamentoPedido`: os pedidos que formaram o faturamento no dia do lançamento. É por eles
  que o estorno sabe o que caiu depois, mesmo se a loja trocar de equipe. `estornado_no_id` = o
  pagamento que já descontou este pedido (a lista do estorno de um mês lançado é a que foi paga).
- `ComissaoPendencias`: os cartões vermelhos da tela Vendas nas contas da equipe, uma contagem por
  dia (o robô das 23:40, `services/comissao_pendencias`). O mês fechado mostra a última do mês."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Identity,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class ComissaoPagamento(Base):
    __tablename__ = "comissao_pagamentos"
    __table_args__ = (
        UniqueConstraint("equipe_id", "competencia"),
        CheckConstraint("extract(day FROM competencia) = 1", name="competencia_dia_1"),
        CheckConstraint("estorno >= 0", name="estorno_positivo"),
        CheckConstraint("valor = comissao - estorno", name="valor_da_conta"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    # RESTRICT: a equipe com comissão lançada não sai do cadastro (routers/equipes recusa antes).
    equipe_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("equipes.id", ondelete="RESTRICT"), nullable=False
    )
    competencia: Mapped[date] = mapped_column(Date, nullable=False)
    faturamento: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    pedidos: Mapped[int] = mapped_column(Integer, nullable=False)
    sobrou: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    ads: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    custo: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    # Fração (0,327 = 32,7%), como na aba Faturamento; vazia = sem custo para dividir.
    margem: Mapped[Decimal | None] = mapped_column(Numeric(14, 6), nullable=True)
    pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    comissao: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    estorno: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    estorno_de_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("comissao_pagamentos.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    valor: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    financeiro_conta_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("financeiro_contas.id", ondelete="SET NULL"),
        nullable=True,
        unique=True,
    )
    lancado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    lancado_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class ComissaoPagamentoPedido(Base):
    __tablename__ = "comissao_pagamento_pedidos"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    pagamento_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("comissao_pagamentos.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # store_info.id do dia (sem FK: a loja pode sair do cadastro e o pedido continua contando).
    loja: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    bling_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    numero: Mapped[str | None] = mapped_column(Text, nullable=True)
    total: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    estornado_no_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("comissao_pagamentos.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )


class ComissaoPendencias(Base):
    __tablename__ = "comissao_pendencias"

    equipe_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("equipes.id", ondelete="CASCADE"), primary_key=True, autoincrement=False
    )
    dia: Mapped[date] = mapped_column(Date, primary_key=True)
    total: Mapped[int] = mapped_column(Integer, nullable=False)
    contado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
