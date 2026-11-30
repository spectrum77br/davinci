"""Conciliação — pedido × financeiro das lojas (passo 2, 14/10/2026).

Avaliação e decisões em `docs/conciliacao-avaliacao.md`. Aqui só o formato:

* `conciliacao_lojas` — quais contas entram na conciliação e desde quando
  (`inicio`: pedidos vendidos a partir desta data entram; linha do extrato de
  pedido anterior é classificada "anterior ao início", não cobra ninguém).
* `conciliacao_movimentos` — o livro-razão: cada linha do extrato do Mercado
  Pago (Relatório de liberações) e cada cobrança/bonificação da fatura do ML,
  normalizadas, com o pedido do marketplace e o pedido do Bling resolvidos.
* `conciliacao_pedidos` — uma linha por pedido do Bling com as quatro versões
  do dinheiro (Bling, venda, fatura, extrato), o resultado (custo, reembolso,
  sobrou, margem), a situação e a etapa (aguardando → conciliado/pendência →
  finalizado → reaberto). Reconstruída pelo recálculo, com as marcas manuais
  preservadas.
* `conciliacao_previstos` — o previsto por pedido lido da tela da plataforma quando a
  Margem não lê a venda (Temu).
* `conciliacao_sync` — controle das leituras (janela do extrato pedida/lida,
  última página da fatura por período e tipo).
* `conciliacao_dias` — o fechamento do dia por loja (saldo inicial, entradas,
  saídas, saldo final, quem fechou).
* `conciliacao_rateios` / `_rateio_origens` / `_rateio_partes` — despesa sem pedido
  (Ads, ajuste) rateada entre pedidos da mesma loja (tarefa 14, 19/11/2026): o
  cabeçalho, as linhas de despesa e a parte de cada pedido. Nunca se apagam: desfazer
  só marca (`desfeito_*`, `ativa = false`).

As regras ficam em `services/conciliacao_*.py`.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin
from app.models.enums import IntegrationPlatform
from app.models.integration import _enum

# Origem de um movimento.
ORIGEM_EXTRATO = "mp_extrato"  # Relatório de liberações do Mercado Pago
ORIGEM_CARTEIRA = "shopee_carteira"  # carteira da Shopee (get_wallet_transaction_list)
# As origens que são "o dinheiro" (uma por plataforma); a fatura do ML é a conta de tarifas.
ORIGEM_TIKTOK = "tiktok_extrato"  # extratos (statements) diários da TikTok + repasses
ORIGEM_AMAZON = "amazon_transacoes"  # Finances API: transações dia a dia + repasses
# Temu (17/11/2026): sem API de extrato — o robô do Mac mini lê Finanças › Pagamentos ›
# Extratos na tela do Seller Center e envia (services/conciliacao_temu.py)
ORIGEM_TEMU = "temu_extrato"
ORIGENS_EXTRATO = (ORIGEM_EXTRATO, ORIGEM_CARTEIRA, ORIGEM_TIKTOK, ORIGEM_AMAZON, ORIGEM_TEMU)
ORIGEM_FATURA = "ml_fatura"  # detalhes de faturamento do ML por período

# Situação do pedido na conciliação (o que a coluna mostra).
SITUACOES = (
    "aguardando",  # vendeu, ainda não liberou
    "vencido",  # passou a previsão e nada entrou
    "bateu",  # liberou e o valor fechou com o previsto
    "recebido_a_menos",
    "recebido_a_mais",
    "bling_diferente",  # dinheiro ok, mas o Bling não bate com a venda
    "cancelado",  # venda desfeita: nada a receber
    "estornado_depois",  # liberou e depois saiu dinheiro (mediação, estorno, chargeback)
    "sem_venda",  # pedido do Bling sem venda do ML encontrada
    "fora_da_loja",  # saiu desta loja no Bling (apagado ou mudou de loja) — 16/10, revisão
    # 19/10, revisão: liberou, mas a plataforma reteve parte (reserva por reclamação/
    # estorno que não voltou) — não é "bateu" enquanto o dinheiro estiver preso
    "em_disputa",
)
# Etapa do pedido (o ciclo): ver docs, seção 12.
ETAPAS = ("aguardando", "conciliado", "pendencia", "finalizado", "reaberto")
ETAPA_PELO_ROBO = "robô"
# Critério do rateio de despesa (tarefa 14): peso = bling_total do pedido, partes iguais
# ou digitadas à mão. A migration 0534 tem a mesma lista FIXA no CHECK.
CRITERIOS_RATEIO = ("iguais", "proporcional", "digitado")


class ConciliacaoLoja(Base, TimestampMixin):
    __tablename__ = "conciliacao_lojas"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    integration_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("integrations.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    platform: Mapped[IntegrationPlatform] = mapped_column(
        _enum(IntegrationPlatform, "integration_platform"), nullable=False
    )
    conta: Mapped[str] = mapped_column(String(128), nullable=False)
    ativa: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    inicio: Mapped[date] = mapped_column(Date, nullable=False)
    # "api" = o robô lê a plataforma; "upload" = alguém envia o arquivo de transações
    # (KFA: a Amazon nega a API, caso 21731531021 — 16/10)
    modo_extrato: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'api'"), default="api"
    )
    extrato_config_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    ultimo_extrato_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    ultimo_fatura_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    ultimo_recalculo_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    ultimo_erro: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Loja do Bling (`bling_orders.loja`) escrita aqui quando a conta não tem integração
    # de verdade (Temu, 17/11/2026): a `integration_id` é só uma âncora arquivada, sem
    # nome nem Store pra casar. Vazio = como sempre (tela Lojas / stores).
    bling_loja: Mapped[str | None] = mapped_column(String(40), nullable=True)


class ConciliacaoMovimento(Base, TimestampMixin):
    __tablename__ = "conciliacao_movimentos"
    __table_args__ = (
        UniqueConstraint(
            "integration_id", "origem", "id_externo", name="uq_conciliacao_mov_externo"
        ),
        Index("ix_conciliacao_mov_loja_data", "integration_id", "data"),
        Index("ix_conciliacao_mov_pedido_mkt", "pedido_marketplace"),
        Index("ix_conciliacao_mov_pedido_bling", "pedido_bling"),
        Index("ix_conciliacao_mov_tipo", "integration_id", "tipo"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    integration_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("integrations.id", ondelete="CASCADE"), nullable=False
    )
    platform: Mapped[IntegrationPlatform] = mapped_column(
        _enum(IntegrationPlatform, "integration_platform"), nullable=False
    )
    origem: Mapped[str] = mapped_column(String(20), nullable=False)
    id_externo: Mapped[str] = mapped_column(String(80), nullable=False)
    data: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    tipo: Mapped[str] = mapped_column(String(40), nullable=False)
    descricao: Mapped[str | None] = mapped_column(Text, nullable=True)
    sub_tipo: Mapped[str | None] = mapped_column(String(120), nullable=True)
    pagamento_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    pedido_marketplace: Mapped[str | None] = mapped_column(String(120), nullable=True)
    pack_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    shipping_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    pedido_bling: Mapped[str | None] = mapped_column(String(20), nullable=True)
    bling_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    bruto: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    tarifa: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    parcelamento: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    frete: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    cupom: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    credito: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, server_default=text("0")
    )
    debito: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, server_default=text("0")
    )
    saldo_apos: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    # Fatura: a cobrança foi descontada da própria venda (YES) ou cobrada à parte?
    descontado_da_venda: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    sku: Mapped[str | None] = mapped_column(String(500), nullable=True)
    item_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    data_aprovacao: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Classificação dada por regra ou à mão quando não há pedido (saque,
    # fatura do ML, publicidade, anterior ao início, ajuste, outro).
    classificacao: Mapped[str | None] = mapped_column(String(40), nullable=True)
    vinculado_por: Mapped[str | None] = mapped_column(String(120), nullable=True)
    vinculado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    raw: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )


class ConciliacaoPedido(Base, TimestampMixin):
    __tablename__ = "conciliacao_pedidos"
    __table_args__ = (
        UniqueConstraint("integration_id", "pedido_bling", name="uq_conciliacao_pedido_loja"),
        Index("ix_conciliacao_ped_numeroloja", "numeroloja"),
        Index("ix_conciliacao_ped_situacao", "integration_id", "situacao"),
        Index("ix_conciliacao_ped_etapa", "integration_id", "etapa"),
        Index("ix_conciliacao_ped_data", "integration_id", "data_pedido"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    integration_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("integrations.id", ondelete="CASCADE"), nullable=False
    )
    platform: Mapped[IntegrationPlatform] = mapped_column(
        _enum(IntegrationPlatform, "integration_platform"), nullable=False
    )
    pedido_bling: Mapped[str] = mapped_column(String(20), nullable=False)
    bling_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    numeroloja: Mapped[str | None] = mapped_column(String(40), nullable=True)
    pack_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    conta: Mapped[str | None] = mapped_column(String(128), nullable=True)
    data_pedido: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    situacao_bling: Mapped[str | None] = mapped_column(String(60), nullable=True)
    # Bling
    bling_total: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    bling_produtos: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    bling_valorbase: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    bling_custofrete: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    bling_taxacomissao: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    # Venda (marketplace_order_financials)
    venda_valor: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    venda_tarifa: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    venda_frete: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    venda_cupom: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    # comissão de afiliados (Shopee AMS / TikTok): sai da tarifa e vai pra Extras (15/10)
    venda_afiliados: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    # frete pago FORA da plataforma (Melhor Envio, envio próprio da Amazon): entra no
    # Sobrou, não no Líquido (15/10, Vinicius)
    venda_frete_pago: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    venda_estorno: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    venda_liquido: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    # o líquido previsto como estava ANTES de liberar (19/10): a Shopee/TikTok fecham a
    # conta na liberação e a Margem relê — sem isto a diferença que a plataforma
    # acrescentou sumia atrás do "bateu"
    previsto_na_venda: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    # Shopee: a conta linha a linha (conta_shopee, em texto) como estava ANTES de liberar
    # (03/11): o Previsto do raio-x e da grade é o que a venda prometeu, não a conta que
    # a Shopee fecha na liberação. Atualiza a cada rodada até liberar; depois congela.
    conta_na_venda: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    venda_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    previsao_liberacao: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Fatura do ML
    fatura_tarifa: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    fatura_parcelamento: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    fatura_frete: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    fatura_bonificacao: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    fatura_outros: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    # Extrato
    liberado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    liberado_valor: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    saidas_depois: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    recebido: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    ultimo_movimento_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Resultado
    custo: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    # de onde vem o custo (22/10): cheio | manutencao | cancelado | manual — ver
    # `regra_do_custo`; quem zerou à mão ao finalizar fica nos três campos seguintes
    custo_regra: Mapped[str | None] = mapped_column(String(20), nullable=True)
    custo_zerado_por: Mapped[str | None] = mapped_column(String(120), nullable=True)
    custo_zerado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    custo_zerado_motivo: Mapped[str | None] = mapped_column(Text, nullable=True)
    reembolso: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    # ICMS DIFAL cobrado à parte do pedido (Shopee, linha da carteira com o nº no texto):
    # entra no Sobrou, não no recebido nem na situação (09/11, mig 0463)
    imposto: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    # Parte do pedido nos rateios de despesa ATIVOS (Ads, ajuste — tarefa 14, 19/11, mig
    # 0534): entra no Sobrou como o DIFAL, fora do recebido e da situação. Recalculada em
    # toda rodada a partir de `conciliacao_rateio_partes`; NULL = nenhuma
    rateio: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    sobrou: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    margem: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    # Conciliação
    dif_bling_venda: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    dif_previsto_recebido: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    situacao: Mapped[str] = mapped_column(String(30), nullable=False, server_default="aguardando")
    motivo: Mapped[str | None] = mapped_column(Text, nullable=True)
    etapa: Mapped[str] = mapped_column(String(20), nullable=False, server_default="aguardando")
    etapa_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    etapa_por: Mapped[str | None] = mapped_column(String(120), nullable=True)
    etapa_motivo: Mapped[str | None] = mapped_column(Text, nullable=True)
    bateu_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    conferido_por: Mapped[str | None] = mapped_column(String(120), nullable=True)
    conferido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # 23/11 (mig 0504): conferido = "já vi, estou esperando" — sai do Onde agir até mudar
    # algo do que a pessoa viu (foto: situação, etapa, recebido, custo) ou chegar a data
    conferido_ate: Mapped[date | None] = mapped_column(Date, nullable=True)
    conferido_motivo: Mapped[str | None] = mapped_column(Text, nullable=True)
    conferido_foto: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    observacao: Mapped[str | None] = mapped_column(Text, nullable=True)
    recalculado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ConciliacaoPrevisto(Base, TimestampMixin):
    """O que a plataforma disse que vai pagar por um pedido, lido da tela dela ANTES de
    pagar (Temu, 17/11/2026: Finanças › Pagamentos › Pedidos não processados).

    Fica aqui e não na Margem (`marketplace_order_financials`) de propósito: com valor
    real gravado lá, a Margem passa a acusar "saldo divergente" contra o Bling e o robô
    `margem_auto_hold` segura os pedidos da Temu. Aqui só a Conciliação lê.

    `valor` acompanha a tela enquanto o pedido aparece nela; quando a Temu paga, o pedido
    some da lista e o último valor fica — é com ele que o recebido é comparado.
    `primeiro_valor` guarda a primeira estimativa: se mudou, o motivo do pedido conta."""

    __tablename__ = "conciliacao_previstos"
    __table_args__ = (
        UniqueConstraint(
            "integration_id", "pedido_marketplace", name="uq_conciliacao_previsto_pedido"
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    integration_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("integrations.id", ondelete="CASCADE"), nullable=False
    )
    pedido_marketplace: Mapped[str] = mapped_column(String(120), nullable=False)
    valor: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    primeiro_valor: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    # data em que a plataforma diz que paga (vazio enquanto ela só diz "entregue + 7 dias")
    liquidacao_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status_pedido: Mapped[str | None] = mapped_column(String(60), nullable=True)
    primeiro_lido_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    lido_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    raw: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )


class ConciliacaoSync(Base, TimestampMixin):
    __tablename__ = "conciliacao_sync"
    __table_args__ = (
        UniqueConstraint("integration_id", "origem", "chave", name="uq_conciliacao_sync_chave"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    integration_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("integrations.id", ondelete="CASCADE"), nullable=False
    )
    origem: Mapped[str] = mapped_column(String(20), nullable=False)
    chave: Mapped[str] = mapped_column(String(60), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="pedido")
    arquivo: Mapped[str | None] = mapped_column(Text, nullable=True)
    pedido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    lido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    linhas: Mapped[int | None] = mapped_column(Integer, nullable=True)
    detalhe: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    erro: Mapped[str | None] = mapped_column(Text, nullable=True)


class ConciliacaoDia(Base, TimestampMixin):
    __tablename__ = "conciliacao_dias"
    __table_args__ = (UniqueConstraint("integration_id", "dia", name="uq_conciliacao_dia_loja"),)

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    integration_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("integrations.id", ondelete="CASCADE"), nullable=False
    )
    dia: Mapped[date] = mapped_column(Date, nullable=False)
    saldo_inicial: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    creditos: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    debitos: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    saldo_final: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    saldo_informado: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    linhas: Mapped[int | None] = mapped_column(Integer, nullable=True)
    pendentes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fechado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fechado_por: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # 16/10 (revisão): fechado à mão com o saldo diferente exige motivo; reaberto por
    # quem (pessoa ou "robô") e por quê — o robô não refecha o que a pessoa reabriu
    fechado_motivo: Mapped[str | None] = mapped_column(Text, nullable=True)
    reaberto_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reaberto_por: Mapped[str | None] = mapped_column(String(120), nullable=True)
    reaberto_motivo: Mapped[str | None] = mapped_column(Text, nullable=True)


class ConciliacaoFretePago(Base, TimestampMixin):
    """Um envio pago fora da plataforma (Melhor Envio), casado com o pedido do Bling
    pela etiqueta `mi:reference_code` (15/10/2026). `frete_pago` = preço − desconto +
    conferência de peso cobrada a mais."""

    __tablename__ = "conciliacao_fretes_pagos"
    __table_args__ = (UniqueConstraint("fonte", "envio_id", name="uq_conciliacao_frete_envio"),)

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    integration_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("integrations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    fonte: Mapped[str] = mapped_column(String(20), nullable=False, server_default="melhor_envio")
    envio_id: Mapped[str] = mapped_column(String(80), nullable=False)
    pedido_bling: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    pedido_marketplace: Mapped[str | None] = mapped_column(String(40), nullable=True)
    protocolo: Mapped[str | None] = mapped_column(String(60), nullable=True)
    status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    servico: Mapped[str | None] = mapped_column(String(80), nullable=True)
    rastreio: Mapped[str | None] = mapped_column(String(60), nullable=True)
    preco: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    desconto: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    conferencia: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    frete_pago: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    pago_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    postado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    entregue_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    raw: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )


def _in(coluna: str, valores: tuple[str, ...]) -> str:
    return f"{coluna} IN ({', '.join(repr(v) for v in valores)})"


class ConciliacaoRateio(Base):
    """Uma despesa sem pedido (linhas inteiras do extrato ou da fatura do ML) rateada entre
    pedidos da MESMA loja (tarefa 14, aprovada pelo dono em 19/11/2026).

    A parte de cada pedido desconta só do Sobrou e da margem, como o ICMS DIFAL: fica fora
    do recebido e da situação, e não é vínculo (a linha continua sem `pedido_bling`, com a
    classificação "rateado"). A lista de pedidos é uma FOTO: pedido que entra no período
    depois não ganha parte. Nunca se apaga — desfazer preenche `desfeito_*` (motivo
    obrigatório) e desliga as origens e as partes. Fora do Histórico
    (`historico/sql.EXCLUIDAS`): a própria tabela é a trilha (quem rateou e quem desfez)."""

    __tablename__ = "conciliacao_rateios"
    __table_args__ = (
        CheckConstraint("valor_total > 0", name="valor_total_positivo"),
        CheckConstraint(_in("criterio", CRITERIOS_RATEIO), name="criterio"),
        Index("ix_conciliacao_rateios_loja_criado", "integration_id", "criado_em"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    integration_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("integrations.id", ondelete="CASCADE"), nullable=False
    )
    valor_total: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    criterio: Mapped[str] = mapped_column(String(20), nullable=False)
    # o período e o filtro escolhidos no diálogo: só registro (a lista final é a das partes)
    periodo_de: Mapped[date | None] = mapped_column(Date, nullable=True)
    periodo_ate: Mapped[date | None] = mapped_column(Date, nullable=True)
    filtro: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    descricao: Mapped[str | None] = mapped_column(String(200), nullable=True)
    criado_por: Mapped[str] = mapped_column(String(120), nullable=False)
    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    desfeito_por: Mapped[str | None] = mapped_column(String(120), nullable=True)
    desfeito_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    desfeito_motivo: Mapped[str | None] = mapped_column(Text, nullable=True)


class ConciliacaoRateioOrigem(Base):
    """Uma linha de despesa do rateio. A ligação é `movimento_id` (o UUID sobrevive à troca
    do `id_externo`, que 4 rotinas reescrevem); origem/id_externo/data/tipo/descrição são só
    a FOTO da hora do rateio. FK SET NULL: o robô que apaga a linha nunca leva o rateio junto
    calado (nem trava a rodada) — a origem sem linha é o "rateio órfão" que o recálculo
    tenta religar e, se não der, conta no Resumo. `*_anterior` = como a linha estava, pro
    desfazer devolver."""

    __tablename__ = "conciliacao_rateio_origens"
    __table_args__ = (
        # uma linha nunca entra em dois rateios ativos
        Index(
            "uq_conciliacao_rateio_origens_movimento_ativa",
            "movimento_id",
            unique=True,
            postgresql_where=text("ativa AND movimento_id IS NOT NULL"),
        ),
        Index("ix_conciliacao_rateio_origens_rateio", "rateio_id"),
        Index(
            "ix_conciliacao_rateio_origens_loja_ativa",
            "integration_id",
            postgresql_where=text("ativa"),
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    rateio_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("conciliacao_rateios.id", ondelete="CASCADE"),
        nullable=False,
    )
    integration_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    movimento_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("conciliacao_movimentos.id", ondelete="SET NULL"),
        nullable=True,
    )
    origem: Mapped[str | None] = mapped_column(String(20), nullable=True)
    id_externo: Mapped[str | None] = mapped_column(String(80), nullable=True)
    data: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    tipo: Mapped[str | None] = mapped_column(String(40), nullable=True)
    descricao_linha: Mapped[str | None] = mapped_column(Text, nullable=True)
    # débito − crédito da linha na hora do rateio
    valor: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    classificacao_anterior: Mapped[str | None] = mapped_column(String(40), nullable=True)
    vinculado_por_anterior: Mapped[str | None] = mapped_column(String(120), nullable=True)
    vinculado_em_anterior: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    ativa: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )


class ConciliacaoRateioParte(Base):
    """A parte de um pedido no rateio. A chave lógica é loja + nº do Bling (o nº se repete
    entre contas); `pedido_id` só ajuda o join (SET NULL se a linha do pedido sumir)."""

    __tablename__ = "conciliacao_rateio_partes"
    __table_args__ = (
        CheckConstraint("valor > 0", name="valor_positivo"),
        Index(
            "ix_conciliacao_rateio_partes_pedido_ativa",
            "integration_id",
            "pedido_bling",
            postgresql_where=text("ativa"),
        ),
        Index("ix_conciliacao_rateio_partes_rateio", "rateio_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    rateio_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("conciliacao_rateios.id", ondelete="CASCADE"),
        nullable=False,
    )
    integration_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    pedido_bling: Mapped[str] = mapped_column(String(20), nullable=False)
    pedido_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("conciliacao_pedidos.id", ondelete="SET NULL"),
        nullable=True,
    )
    # o peso usado no proporcional (bling_total na hora)
    base: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    valor: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    ativa: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
