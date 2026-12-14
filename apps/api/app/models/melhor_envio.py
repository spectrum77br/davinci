"""Pedidos › Envios Melhor Envio (13/12/2026): a etiqueta do envio próprio feita dentro do DaVinci.

Pedido do Eduardo (13/12/2026): "vamos fazer o sistema de melhor envio dentro do nosso sistema
davinci, com a api dele, para ficar o mesmo jeito de dentro do bling ... sempre em sedex correios,
valor declarado de 1000, peso 0,500, 15 por 15 por 15 no padrão de sempre, depois disso acho que
ela tem que ser autorizada, depois leva para comprar etiqueta, e depois sai a etiqueta".

`melhor_envio_envios`: um envio por pedido (o número do pedido no sistema, `bling_orders.numero`),
com o que foi preenchido no formulário, o resultado de cada etapa (cotar → autorizar → carrinho →
comprar → gerar → imprimir → rastreio) e o histórico de quem fez o quê. O cancelado fica guardado
(com `cancelado_em`); um pedido tem no máximo UM envio vivo (índice único parcial).

`melhor_envio_remetentes`: o remetente (quem envia) que entra no carrinho do Melhor Envio. A chave
é `padrao` (vale para todas as contas) ou o id da conta (`store_info.id`), quando uma conta envia
com outro endereço ou outro CNPJ.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, Index, Integer, Numeric, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class MelhorEnvioEnvio(Base, TimestampMixin):
    __tablename__ = "melhor_envio_envios"
    __table_args__ = (
        Index(
            "uq_melhor_envio_envios_pedido_vivo",
            "pedido_bling",
            unique=True,
            postgresql_where=text("cancelado_em IS NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    pedido_bling: Mapped[str] = mapped_column(Text, nullable=False)
    pedido_marketplace: Mapped[str | None] = mapped_column(Text, nullable=True)
    plataforma: Mapped[str | None] = mapped_column(Text, nullable=True)
    conta: Mapped[str | None] = mapped_column(Text, nullable=True)
    store_info_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    # producao | sandbox: em qual Melhor Envio o envio foi criado (o sandbox não gasta dinheiro).
    ambiente: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'producao'"))
    # rascunho → cotado → autorizado → no_carrinho → comprado → etiqueta_gerada → impressa → postado
    # (e cancelado). `services/melhor_envio_fluxo.ETAPAS` tem a ordem e os nomes da tela.
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'rascunho'"))

    servico_id: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("2"))
    servico_nome: Mapped[str | None] = mapped_column(Text, nullable=True)
    altura: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("15"))
    largura: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("15"))
    comprimento: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("15"))
    peso: Mapped[Decimal] = mapped_column(Numeric(8, 3), nullable=False, server_default=text("0.5"))
    valor_declarado: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default=text("1000")
    )
    destinatario: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    remetente: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    produtos: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    nf_chave: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Cotar
    frete_cotado: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    prazo_dias: Mapped[int | None] = mapped_column(Integer, nullable=True)
    frete_projetado: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    cotado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Autorizar: dentro_do_projetado | acima_do_projetado_pelo_administrador |
    # sem_projetado_pelo_administrador
    autorizado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    autorizado_por: Mapped[str | None] = mapped_column(Text, nullable=True)
    autorizacao_motivo: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Carrinho do Melhor Envio (POST /api/v2/me/cart)
    me_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    me_protocolo: Mapped[str | None] = mapped_column(Text, nullable=True)
    me_preco: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    carrinho_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Comprar (POST /api/v2/me/shipment/checkout) — gasta o saldo da carteira do Melhor Envio
    me_compra_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    comprado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    comprado_por: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Gerar e imprimir
    gerado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    etiqueta_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    impresso_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Rastreio (POST /api/v2/me/shipment/tracking)
    rastreio: Mapped[str | None] = mapped_column(Text, nullable=True)
    rastreio_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # A etiqueta em PDF guardada no DaVinci (`nf_etiqueta_arquivo`, 14/12/2026): o "Imprimir"
    # junta com a DANFE simplificada do Bling 104, como nas outras etiquetas.
    etiqueta_guardada_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # O sha256 do PDF que ESTE envio guardou: cancelar só tira do DaVinci a etiqueta dele (a que
    # subiu depois por outro caminho fica na mesma linha, com o mesmo nome).
    etiqueta_sha256: Mapped[str | None] = mapped_column(Text, nullable=True)
    # O aviso à Amazon de que o pedido saiu (Correios + rastreio, 14/12/2026). `amazon_aviso` é
    # a última mensagem (avisada, ou por que não foi).
    amazon_avisado_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    amazon_aviso: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Cancelar
    cancelado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelado_por: Mapped[str | None] = mapped_column(Text, nullable=True)
    # A última falha (a etapa e a mensagem do Melhor Envio); some quando a etapa passa.
    erro: Mapped[str | None] = mapped_column(Text, nullable=True)
    erro_etapa: Mapped[str | None] = mapped_column(Text, nullable=True)
    historico: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class MelhorEnvioRemetente(Base, TimestampMixin):
    __tablename__ = "melhor_envio_remetentes"

    # 'padrao' ou o id da conta (store_info.id) em texto.
    chave: Mapped[str] = mapped_column(Text, primary_key=True)
    dados: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    atualizado_por: Mapped[str | None] = mapped_column(Text, nullable=True)
