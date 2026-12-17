"""A nota do pedido no DaVinci (M-1012, Prévia 177, Fase 1, item 8; migration 0685).

O dono, 17/12/2026: uma "nota do pedido" no DaVinci, no lugar das Observações do Bling, na ficha da
Pedidos e no Atendimento. Uma linha por registro (`pedido_nota_linha`), na regra de
`logistica_bling.compose_observacoes`: "dd/mm - texto", a mais nova em cima, sem repetir a mesma
linha do dia. Nada é apagado nem reescrito.

A chave do pedido é o NÚMERO DA PLATAFORMA (`numeroloja`, o número da loja virtual), com a conta
(`integration_id`) ao lado, ANULÁVEL: a loja nem sempre é uma conta ligada ao DaVinci. Sem FK na
conta: uma integração apagada não pode reescrever a nota. Nenhum número de pedido nasce aqui.

Nesta fase ninguém grava (`services/pedido_nota.adicionar` existe, ninguém chama): a tabela nasce
vazia, o Atendimento e a ficha da Pedidos mostram o mesmo de hoje. FORA do Histórico
(`historico/sql.EXCLUIDAS`): a linha já diz quem (criado_por), quando e de onde (origem).
"""

from datetime import date, datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

# De onde vem a linha: a troca de produto, a nota fiscal, o robô da Margem, a devolução e a equipe.
ORIGENS_NOTA = ("troca", "nf", "margem", "devolucao", "equipe")
TEXTO_MAX = 2000
NUMEROLOJA_MAX = 64


class PedidoNotaLinha(Base):
    __tablename__ = "pedido_nota_linha"
    __table_args__ = (
        CheckConstraint("origem IN ('" + "', '".join(ORIGENS_NOTA) + "')", name="origem"),
        CheckConstraint(
            f"length(btrim(numeroloja)) > 0 AND length(numeroloja) <= {NUMEROLOJA_MAX}",
            name="numeroloja",
        ),
        CheckConstraint(
            f"length(btrim(texto)) > 0 AND length(texto) <= {TEXTO_MAX}", name="texto"
        ),
        # A leitura é sempre pelo número da plataforma, da mais nova para a mais velha.
        Index("ix_pedido_nota_linha_numeroloja_id", "numeroloja", "id"),
        Index(
            "ix_pedido_nota_linha_criado_por",
            "criado_por",
            postgresql_where=text("criado_por IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=False), primary_key=True)
    numeroloja: Mapped[str] = mapped_column(Text, nullable=False)
    integration_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    data: Mapped[date] = mapped_column(Date, nullable=False)
    texto: Mapped[str] = mapped_column(Text, nullable=False)
    origem: Mapped[str] = mapped_column(Text, nullable=False)
    criado_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
