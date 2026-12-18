"""Cadastros › Venda › Equipe (M-916, Prévia 165 E1, 15/12/2026; migration 0658).

O cadastro único das equipes de venda. Quem monta nome, opção ou conversão de equipe lê daqui
(services/equipes.py). Nasce com as 3 de antes: 101/1 "Equipe 1", 102/2 "Equipe 2" e 103/3
"Equipe 3".

- `id`: o código gravado em `store_info.sales_team`, `users.sales_teams`,
  `atendimento_modelos(_desativados).equipe` e `alerts.equipe`. Sempre numero + 100, e nunca muda.
- `numero`: o de `commercial_team` (contas e usuários). Vem da sequência, que não reaproveita o
  número de uma equipe excluída.
- `nome`: só o que aparece. Único sem olhar maiúsculas.
- `fornecedor_id` (M-946, migration 0661): o Fornecedor da equipe, de Cadastros › Financeiro ›
  Fornecedor; opcional. RESTRICT: fornecedor usado em equipe não sai do cadastro.
- `comissao_pct` (M-947, migration 0662): a Comissão da equipe, em % (0.40 = 0,40%); opcional. Só
  cadastro: nada é calculado com ela aqui.
- `company_id` (M-1105, migration 0703): a Empresa pagadora (Cadastros › Empresas); opcional.

Os códigos 201 e 10001 de `users.sales_teams` são soltos: não são equipe e não entram aqui.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    Sequence,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

NOME_MAX = 120

numero_seq = Sequence("equipes_numero_seq", start=4, data_type=Integer, metadata=Base.metadata)


class Equipe(Base):
    __tablename__ = "equipes"
    __table_args__ = (
        CheckConstraint("id = numero + 100", name="id_do_numero"),
        CheckConstraint("length(btrim(nome)) > 0", name="nome_preenchido"),
        CheckConstraint(f"length(nome) <= {NOME_MAX}", name="nome_tamanho"),
        CheckConstraint("comissao_pct BETWEEN 0 AND 100", name="comissao_pct"),
        UniqueConstraint("numero", name="uq_equipes_numero"),
        Index("uq_equipes_nome", text("lower(nome)"), unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    numero: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=numero_seq.next_value()
    )
    nome: Mapped[str] = mapped_column(Text, nullable=False)
    fornecedor_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("financeiro_agentes.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    comissao_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    # M-1105 (18/12/2026, migration 0703): a "Empresa pagadora" da equipe (a empresa da conta da
    # Comissão, na Regra de lançamento); opcional. RESTRICT: a empresa usada aqui não sai.
    company_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
    criado_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
