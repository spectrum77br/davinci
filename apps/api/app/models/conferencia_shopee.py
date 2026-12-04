"""Conferência Shopee — relatório semanal de marketing por loja (migration 0377).

Segunda e quarta (as duas com a semana fechada dom–sáb) às 13:30 BRT o worker cria
uma EXECUÇÃO com uma COLETA por loja ativa; o executor do Mac abre cada loja
pelo perfil do AdsPower, lê as APIs internas da Central do Vendedor e devolve
os números (ColetaDados, docs/conferencia-shopee.md). Quando a última coleta
chega (ou no prazo), o servidor calcula o relatório (services/
conferencia_shopee/calculo) e o congela na execução.

  • `conferencia_shopee_conta` — a lista de lojas (perfil do AdsPower, nome
    exibido, grupo Mala/Celular). Editada por PESSOAS na tela: fica COM o
    gatilho do Histórico.
  • `conferencia_shopee_execucao` — uma rodada: as 4 semanas fixadas na
    criação, os prazos e o relatório congelado.
  • `conferencia_shopee_coleta` — uma loja numa rodada: a fila do executor
    (status, tentativas, adiamentos) e os números crus (`dados`).
  • `conferencia_shopee_saldo` — o saldo de Ads lido em cada coleta. A Shopee
    só mostra o saldo do momento: o "saldo da semana anterior" sai daqui.

As três últimas são da MÁQUINA (fora do Histórico, historico/sql.EXCLUIDAS).
Valores fechados em TEXT com CHECK — nada de enum do Postgres.

Migration 0382 (07/10/2026): as mesmas tabelas servem também ao Mercado Livre
e à Amazon (`plataforma` na conta e na execução; uma rodada coletando por
plataforma). Conta do ML/Amazon não tem perfil do AdsPower: é achada pela
integração do DaVinci (`integration_id`) e pela loja do Bling
(`bling_loja_id`). Os nomes `conferencia_shopee_*` ficaram (renomear mexeria
nas exclusões do Histórico).

Migration 0561 (M-433, 04/12/2026): o banco aceita o TikTok (a rota e o coletor
ainda não: services/conferencia_shopee/plataformas.py), o grupo da conta deixa
de ser lista fixa e nasce `conferencia_dia`, o histórico por dia (da máquina,
também fora do Histórico).

Migration 0563 (M-436, 04/12/2026): a coleta pode não ter rodada. É a leitura
do robô do Mac que enche o histórico por dia (services/conferencia_shopee/
leituras.py).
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
    Identity,
    Index,
    Integer,
    Numeric,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

# Valores fechados (espelhados nos CHECK das migrations 0377, 0382 e 0561).
CONFERENCIA_PLATAFORMAS = ("shopee", "ml", "amazon", "tiktok")
# O grupo da conta é um destes ou o id de um centro de custo (a raiz em
# Segmentos): quem confere o id é services/conferencia_shopee/centros.py.
CONFERENCIA_GRUPOS = ("mala", "celular")
CONFERENCIA_TIPOS = ("semanal", "parcial")
CONFERENCIA_ORIGENS = ("agenda", "manual")
CONFERENCIA_EXECUCAO_STATUS = ("coletando", "pronto", "cancelado")
# pendente/coletando = na fila; o resto é final. `expirada` só o varredor do
# servidor marca (passou do prazo sem o executor voltar).
CONFERENCIA_COLETA_STATUS = (
    "pendente",
    "coletando",
    "ok",
    "parcial",
    "deslogada",
    "perfil_em_uso",
    "sem_automacao",
    "bloqueada",
    "interrompida",
    "erro",
    "expirada",
)
# A coleta sem rodada: a leitura de todo dia, ou a carga do passado.
CONFERENCIA_LEITURAS = ("diaria", "carga")
# O histórico por dia (`conferencia_dia`). Centro que não é um id: 0 = número
# só da conta; -1 = venda fora dos centros.
CONFERENCIA_DIA_CENTROS_ESPECIAIS = ("0", "-1")
CONFERENCIA_DIA_CANAIS = ("afiliados", "ads", "periodo")


def _in(coluna: str, valores: tuple[str, ...]) -> str:
    lista = ", ".join(f"'{v}'" for v in valores)
    return f"{coluna} IN ({lista})"


def _in_ou_id(coluna: str, valores: tuple[str, ...]) -> str:
    """Um dos valores ou um id (uuid, em minúsculas)."""
    e_id = "'^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$'"
    return f"{_in(coluna, valores)} OR {coluna} ~ {e_id}"


def _uuid_pk() -> Mapped[UUID]:
    return mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )


class ConferenciaShopeeConta(Base):
    """Uma loja da conferência. Na Shopee a chave é o id do perfil no AdsPower
    (`k1d…`): o número do perfil muda quando o AdsPower renumera, o id não. No
    Mercado Livre e na Amazon é a integração do DaVinci (sem perfil)."""

    __tablename__ = "conferencia_shopee_conta"
    __table_args__ = (
        CheckConstraint(_in_ou_id("grupo", CONFERENCIA_GRUPOS), name="grupo"),
        CheckConstraint(_in("plataforma", CONFERENCIA_PLATAFORMAS), name="plataforma"),
        # Um perfil, uma integração e uma loja do Bling aparecem uma vez só em
        # cada plataforma.
        Index(
            "uq_conferencia_shopee_conta_plataforma_adspower_user_id",
            "plataforma",
            "adspower_user_id",
            unique=True,
            postgresql_where=text("adspower_user_id IS NOT NULL"),
        ),
        Index(
            "uq_conferencia_shopee_conta_plataforma_integration_id",
            "plataforma",
            "integration_id",
            unique=True,
            postgresql_where=text("integration_id IS NOT NULL"),
        ),
        # A mesma loja do Bling em duas contas contaria as vendas duas vezes.
        Index(
            "uq_conferencia_shopee_conta_plataforma_bling_loja_id",
            "plataforma",
            "bling_loja_id",
            unique=True,
            postgresql_where=text("bling_loja_id IS NOT NULL"),
        ),
    )

    id: Mapped[UUID] = _uuid_pk()
    # shopee | ml | amazon | tiktok.
    plataforma: Mapped[str] = mapped_column(
        Text, nullable=False, default="shopee", server_default=text("'shopee'")
    )
    # O perfil que o robô do Mac abre: a Shopee nas rodadas; as outras, só na
    # leitura diária (leituras.py).
    adspower_user_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Nome exibido no relatório (KIA aparece como Fiore, JLAS como Atlas).
    nome: Mapped[str] = mapped_column(Text, nullable=False)
    # mala | celular, ou o id de um centro de custo novo (0561). Eletro não é
    # grupo de conta: é a parte eletro de cada conta de celular, separada
    # produto a produto no cálculo.
    grupo: Mapped[str] = mapped_column(Text, nullable=False)
    ativo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    ordem: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    # Shopee: `store_info.account_name` em minúsculas — acha a loja e a
    # integração do DaVinci (vínculos dos anúncios → o que é eletro). ML e
    # Amazon: o nome da integração sem espaço nem pontuação ("jlas2"), a chave
    # da semente da 0382. NULL = sem vínculo.
    conta_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    # ML e Amazon: a integração do DaVinci (Ads do ML, vínculos dos anúncios).
    # SET NULL: integração apagada deixa a conta sem vínculo (a coleta avisa).
    integration_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey(
            "integrations.id",
            ondelete="SET NULL",
            name="fk_conferencia_shopee_conta_integration",
        ),
        nullable=True,
    )
    # ML e Amazon: o id da loja no Bling (`bling_orders.loja`) de onde saem as
    # Vendas. Texto, como em `bling_orders.loja`.
    bling_loja_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    observacao: Mapped[str | None] = mapped_column(Text, nullable=True)
    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class ConferenciaShopeeExecucao(Base):
    """Uma rodada da conferência. As semanas e os prazos são fixados na
    criação: uma coleta atrasada continua cobrindo o mesmo período."""

    __tablename__ = "conferencia_shopee_execucao"
    __table_args__ = (
        CheckConstraint(_in("tipo", CONFERENCIA_TIPOS), name="tipo"),
        CheckConstraint(_in("origem", CONFERENCIA_ORIGENS), name="origem"),
        CheckConstraint(_in("status", CONFERENCIA_EXECUCAO_STATUS), name="status"),
        CheckConstraint(_in("plataforma", CONFERENCIA_PLATAFORMAS), name="plataforma"),
        Index("ix_conferencia_shopee_execucao_criado_em", text("criado_em DESC")),
        # Uma rodada coletando por plataforma (a trava da criação já garante;
        # isto é o cinto).
        Index(
            "uq_conferencia_shopee_execucao_plataforma_coletando",
            "plataforma",
            unique=True,
            postgresql_where=text("status = 'coletando'"),
        ),
    )

    id: Mapped[UUID] = _uuid_pk()
    # shopee | ml | amazon | tiktok.
    plataforma: Mapped[str] = mapped_column(
        Text, nullable=False, default="shopee", server_default=text("'shopee'")
    )
    tipo: Mapped[str] = mapped_column(Text, nullable=False)
    origem: Mapped[str] = mapped_column(Text, nullable=False)
    # E-mail de quem apertou "Gerar agora"; NULL = agenda.
    criado_por: Mapped[str | None] = mapped_column(Text, nullable=True)
    # [{"inicio": "YYYY-MM-DD", "fim": "YYYY-MM-DD"}] × 4; 0 = S1 (a do
    # relatório), 3 = S4 (a mais antiga).
    semanas: Mapped[list] = mapped_column(JSONB, nullable=False)
    # Último dia cujos afiliados têm de estar publicados (= S1.fim).
    afiliados_ate: Mapped[date] = mapped_column(Date, nullable=False)
    # Até quando o executor espera a Shopee publicar os afiliados de ontem.
    esperar_afiliados_ate: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # Depois disto nenhuma loja nova começa (às 18h o robô de Ads usa os perfis).
    corte: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # O varredor marca o que sobrou como `expirada` e fecha o relatório.
    prazo: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="coletando", server_default=text("'coletando'")
    )
    # Relatório congelado (calculo.montar_relatorio, versao 1). NULL enquanto
    # coleta; "recalcular" refaz a partir dos `dados` guardados.
    relatorio: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    finalizado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Carimbo do aviso no Threema: manda uma vez só, mesmo com reinício.
    threema_enviado_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ConferenciaShopeeColeta(Base):
    """Uma loja numa rodada: item da fila do executor e os números crus. Sem
    rodada (`execucao_id` NULL) é uma leitura do robô do Mac: os números dela
    vão para `conferencia_dia`."""

    __tablename__ = "conferencia_shopee_coleta"
    __table_args__ = (
        CheckConstraint(_in("status", CONFERENCIA_COLETA_STATUS), name="status"),
        CheckConstraint(_in("leitura", CONFERENCIA_LEITURAS), name="leitura"),
        # Ou tem rodada, ou tem leitura, de e ate.
        CheckConstraint(
            "num_nonnulls(leitura, de, ate) = CASE WHEN execucao_id IS NULL THEN 3 ELSE 0 END",
            name="rodada_ou_leitura",
        ),
        Index("ix_conferencia_shopee_coleta_execucao_id", "execucao_id"),
        Index("ix_conferencia_shopee_coleta_status_disponivel_apos", "status", "disponivel_apos"),
    )

    id: Mapped[UUID] = _uuid_pk()
    execucao_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey(
            "conferencia_shopee_execucao.id",
            ondelete="CASCADE",
            name="fk_conferencia_shopee_coleta_execucao",
        ),
        nullable=True,
    )
    # Só na leitura sem rodada: diaria | carga e os dias que ela cobre (os dois
    # incluídos).
    leitura: Mapped[str | None] = mapped_column(Text, nullable=True)
    de: Mapped[date | None] = mapped_column(Date, nullable=True)
    ate: Mapped[date | None] = mapped_column(Date, nullable=True)
    # SET NULL: a loja apagada da lista não leva junto o histórico; os nomes
    # abaixo são a foto do momento da rodada.
    conta_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey(
            "conferencia_shopee_conta.id",
            ondelete="SET NULL",
            name="fk_conferencia_shopee_coleta_conta",
        ),
        nullable=True,
    )
    # O perfil que o robô do Mac abre (Shopee e leituras).
    adspower_user_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    nome: Mapped[str] = mapped_column(Text, nullable=False)
    grupo: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="pendente", server_default=text("'pendente'")
    )
    tentativas: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    # Quantas vezes voltou para a fila sem gastar tentativa (perfil em uso,
    # afiliados ainda não publicados).
    adiamentos: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    # Só os de perfil em uso: é esta que tem o limite de 3 (esperar os
    # afiliados a manhã toda não gasta as voltas de quem achou o perfil aberto).
    adiamentos_perfil: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    disponivel_apos: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    concluido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    agente: Mapped[str | None] = mapped_column(Text, nullable=True)
    erro: Mapped[str | None] = mapped_column(Text, nullable=True)
    # ColetaDados versao 1 (docs/conferencia-shopee.md §4; services/
    # conferencia_shopee/dados.py).
    dados: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ConferenciaShopeeSaldo(Base):
    """Saldo de Ads lido numa coleta. Sem FK de propósito: o histórico do saldo
    sobrevive à execução apagada."""

    __tablename__ = "conferencia_shopee_saldo"
    __table_args__ = (
        Index(
            "ix_conferencia_shopee_saldo_adspower_user_id_lido_em", "adspower_user_id", "lido_em"
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=False), primary_key=True)
    adspower_user_id: Mapped[str] = mapped_column(Text, nullable=False)
    lido_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    valor: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    execucao_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)


class ConferenciaDia(Base):
    """O histórico por dia da Conferência (M-433, migration 0561): uma linha por
    plataforma × conta × dia × centro de custo × canal. Grava-se e lê-se por
    services/conferencia_shopee/historico.py. Guardado sem prazo.

    NULL = não lido (a tela mostra "—"); 0 = lido e zero. Só totais do dia, sem
    dado de comprador. O Ads do Mercado Livre não vem para cá: segue em
    `marketing_metrics` e `marketing_gasto_dia`."""

    __tablename__ = "conferencia_dia"
    __table_args__ = (
        CheckConstraint(_in("plataforma", CONFERENCIA_PLATAFORMAS), name="plataforma"),
        CheckConstraint(_in_ou_id("centro", CONFERENCIA_DIA_CENTROS_ESPECIAIS), name="centro"),
        CheckConstraint(_in("canal", CONFERENCIA_DIA_CANAIS), name="canal"),
        # O Resumo mensal lê 4 meses da plataforma.
        Index("ix_conferencia_dia_plataforma_dia", "plataforma", "dia"),
    )

    plataforma: Mapped[str] = mapped_column(Text, primary_key=True)
    # RESTRICT: apagar a conta não leva o histórico junto.
    conta_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey(
            "conferencia_shopee_conta.id", ondelete="RESTRICT", name="fk_conferencia_dia_conta"
        ),
        primary_key=True,
    )
    dia: Mapped[date] = mapped_column(Date, primary_key=True)
    # O id da raiz do centro de custo (segments.id) em texto, ou "0" / "-1".
    # Sem FK: os dois especiais não existem em Segmentos, e a raiz que sair de
    # lá não leva o histórico.
    centro: Mapped[str] = mapped_column(Text, primary_key=True)
    # afiliados | ads | periodo (= Vendas no período da Shopee).
    canal: Mapped[str] = mapped_column(Text, primary_key=True)
    # R$.
    vendas: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    impressoes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    cliques: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    pedidos: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    unidades: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # R$: o gasto em Ads ou a comissão de afiliados.
    investimento: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    # A última leitura que trouxe todos os números da linha e de onde ela veio
    # (a que só trouxe parte deles não muda a data: historico.gravar).
    lido_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    fonte: Mapped[str] = mapped_column(Text, nullable=False)
