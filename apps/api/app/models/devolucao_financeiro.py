"""Pedidos › Devolução, coluna Financeiro (M-867, Prévia 154 parte A, 14/12/2026).

`devolucao_pedido_financeiro`: uma linha por PEDIDO da Devolução que já está resolvido no
Financeiro. O pedido é o par (`pedido_bling`, `bling_id`): o número se repete entre anos, e o
pedido de outro ano não herda nada. Duas formas, nunca as duas na mesma linha (CHECK):
- lançado: `financeiro_conta_id` (a conta a pagar que paga este pedido, a mesma de vários),
  `lancado_em`, `lancado_por`, `valor` (o valor por pedido daquele dia) e `pecas`;
- finalizado sem conta: `finalizado_sem_conta_em` e `finalizado_motivo` (a carga da migration 0650:
  as devoluções até 30/11/2026, que ninguém paga por aqui).

A chave única é a última defesa do "um pedido nunca entra em duas contas". Excluir a conta em
Financeiro › Contas apaga as linhas dela (CASCADE): os pedidos voltam a poder ser lançados. Sem
linha nesta tabela = quem diz é a situação do pedido (services/devolucao_financeiro.py).
"""

from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin

MOTIVO_ATE_30_11 = "devolucoes_ate_30_11_2026"


class DevolucaoPedidoFinanceiro(Base, TimestampMixin):
    __tablename__ = "devolucao_pedido_financeiro"
    __table_args__ = (
        UniqueConstraint("pedido_bling", "bling_id", name="uq_devolucao_pedido_financeiro_pedido"),
        CheckConstraint(
            "(financeiro_conta_id IS NOT NULL) <> (finalizado_sem_conta_em IS NOT NULL)",
            name="conta_ou_finalizado",
        ),
        CheckConstraint(
            "financeiro_conta_id IS NULL OR (lancado_em IS NOT NULL AND valor IS NOT NULL)",
            name="lancado_completo",
        ),
        CheckConstraint(
            "finalizado_sem_conta_em IS NULL OR finalizado_motivo IS NOT NULL",
            name="finalizado_com_motivo",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    pedido_bling: Mapped[str] = mapped_column(Text, nullable=False)
    bling_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    financeiro_conta_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        # Nome próprio: o da convenção passaria dos 63 caracteres do Postgres.
        ForeignKey(
            "financeiro_contas.id", ondelete="CASCADE", name="fk_devolucao_pedido_financeiro_conta"
        ),
        index=True,
    )
    lancado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lancado_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    valor: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    pecas: Mapped[int | None] = mapped_column(Integer)
    finalizado_sem_conta_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finalizado_motivo: Mapped[str | None] = mapped_column(Text)
