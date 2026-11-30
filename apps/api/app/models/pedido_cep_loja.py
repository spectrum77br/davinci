"""O CEP da ENTREGA que a loja (ML/Shopee) diz, por pedido — migration 0535.

Dono, 30/11/2026 (pedido 311099): o cliente mudou o endereço na Shopee depois da
compra; o Bling ficou com o CEP antigo (02730-020) e a etiqueta saiu com o novo
(02849-020). A NF saía com o endereço velho e o Tracken (busca pelo CEP) dizia
"ainda não está na transportadora".

Quem grava é o `marketplace_shipment_check` (de minuto em minuto, nos pedidos
em aberto), com a MESMA leitura em que já descobre o Flex e o prazo de despacho
— nenhuma chamada a mais (ver services/cep_loja). Guarda SÓ o CEP (8 dígitos)
e quando ele foi lido: nada de nome, rua, número, telefone ou documento.

Escrita pela máquina: fora do Histórico (historico/sql.EXCLUIDAS).
"""

from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, Index, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

# FIXO na migration 0535: o CEP só com os 8 dígitos.
CHECK_CEP = "cep ~ '^[0-9]{8}$'"


class PedidoCepLoja(Base):
    """O CEP de entrega que a loja informou para UM pedido do Bling."""

    __tablename__ = "pedido_cep_loja"
    __table_args__ = (
        CheckConstraint(CHECK_CEP, name="cep"),
        Index("ix_pedido_cep_loja_numero", "numero"),
    )

    bling_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    # Número do pedido no Bling (= bling_orders.numero = logistica.pedido_bling):
    # a NF automática e a aba Flex procuram por ele.
    numero: Mapped[str | None] = mapped_column(Text, nullable=True)
    cep: Mapped[str] = mapped_column(Text, nullable=False)
    # Quando ESTE CEP foi lido (a leitura de cada minuto que acha o mesmo CEP
    # não regrava a linha; o CEP que muda regrava e o relógio recomeça).
    lido_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
