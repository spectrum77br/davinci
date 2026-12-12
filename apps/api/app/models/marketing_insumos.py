"""Cadastros › Marketing › Tipos e Insumos (M-788, Prévia 145, 11/12/2026).

O pedido do dono: "crie subabas insumos e tipo dentro de marketing"; "crie um cadastro de tipos:
domínio, servidor, ia"; "crie um cadastro de insumos com as colunas: tipo, nome, vencimento,
valor, obs". Insumos avisa o vencimento como a Contas › Pagar (a bolinha da subaba e o sino).

- `marketing_tipos`: o Tipo do insumo. Nome obrigatório, até 60, único sem diferenciar maiúscula
  ("ia" e "IA" são o mesmo). Nasce com Domínio, IA e Servidor (migration 0620).
- `marketing_insumos`: um insumo. `tipo_id` OBRIGATÓRIO (o Tipo* da tela) e RESTRICT: o tipo em
  uso não sai (a rota recusa antes, dizendo quantos insumos usam). `nome` obrigatório e PODE
  repetir (a hostinguer tem 10). `vencimento` e `valor` opcionais; o valor aceita zero e negativo,
  como a Pagar. `obs` até 2000 (com as quebras de linha).

Excluir APAGA de vez (como a Contas), não desliga. O Histórico grava pelo gatilho (migration).
Não usa nem muda o enum CadastroTipo, o centro de custo "Insumos" nem a tag insumos do estoque.
"""

from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, Date, ForeignKey, Index, Numeric, Text, text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin

TIPO_NOME_MAX = 60
INSUMO_NOME_MAX = 120
OBS_MAX = 2000


class MarketingTipo(Base, TimestampMixin):
    __tablename__ = "marketing_tipos"
    __table_args__ = (
        CheckConstraint("length(btrim(nome)) > 0", name="nome_preenchido"),
        CheckConstraint(f"length(nome) <= {TIPO_NOME_MAX}", name="nome_tamanho"),
        Index("uq_marketing_tipos_nome", text("lower(nome)"), unique=True),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    nome: Mapped[str] = mapped_column(Text, nullable=False)


class MarketingInsumo(Base, TimestampMixin):
    __tablename__ = "marketing_insumos"
    __table_args__ = (
        CheckConstraint("length(btrim(nome)) > 0", name="nome_preenchido"),
        CheckConstraint(f"obs IS NULL OR length(obs) <= {OBS_MAX}", name="obs_tamanho"),
        Index("ix_marketing_insumos_tipo_id", "tipo_id"),
        Index("ix_marketing_insumos_vencimento", "vencimento"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    tipo_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("marketing_tipos.id", ondelete="RESTRICT"),
        nullable=False,
    )
    nome: Mapped[str] = mapped_column(Text, nullable=False)
    vencimento: Mapped[date | None] = mapped_column(Date)
    valor: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    obs: Mapped[str | None] = mapped_column(Text)
