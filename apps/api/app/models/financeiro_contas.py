"""Financeiro: os cadastros de Fornecedor e Cliente (M-726, Prévia 137, 10/12/2026).

Cadastros › Financeiro › Fornecedor e › Cliente. Os dois são iguais: uma tabela só
(`financeiro_agentes`), separada pelo `papel`. É o "Agente" da Contas (Pagar/Receber) e da aba
Gerente da Contas.

- `tipo_pessoa`: 'PJ' (pessoa jurídica) ou 'PF' (pessoa física); vazio nos nomes da carga inicial
  (não se inventa dado).
- `documento`: CNPJ (PJ, 14, aceita o alfanumérico) ou CPF (PF, 11), sem pontuação.
- `inscricao_estadual`: só PJ — números ou "isento".
- `origem`: 'carga_m726' nos nomes criados pela carga inicial (scripts/financeiro_carga.py), para o
  --desfazer achar só o que ela criou; vazio no que a tela cria.
"""

from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, Index, Text, text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin

PAPEIS = ("fornecedor", "cliente")
TIPOS_PESSOA = ("PJ", "PF")


class FinanceiroAgente(Base, TimestampMixin):
    __tablename__ = "financeiro_agentes"
    __table_args__ = (
        CheckConstraint("papel IN ('fornecedor', 'cliente')", name="papel_valido"),
        CheckConstraint(
            "tipo_pessoa IS NULL OR tipo_pessoa IN ('PJ', 'PF')", name="tipo_pessoa_valido"
        ),
        CheckConstraint("inscricao_estadual IS NULL OR tipo_pessoa = 'PJ'", name="ie_so_pj"),
        Index("uq_financeiro_agentes_papel_nome", "papel", text("lower(nome)"), unique=True),
        Index(
            "uq_financeiro_agentes_papel_documento",
            "papel",
            "documento",
            unique=True,
            postgresql_where=text("documento IS NOT NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    papel: Mapped[str] = mapped_column(Text)
    nome: Mapped[str] = mapped_column(Text)
    tipo_pessoa: Mapped[str | None] = mapped_column(Text)
    documento: Mapped[str | None] = mapped_column(Text)
    inscricao_estadual: Mapped[str | None] = mapped_column(Text)
    endereco: Mapped[str | None] = mapped_column(Text)
    email: Mapped[str | None] = mapped_column(Text)
    telefone: Mapped[str | None] = mapped_column(Text)
    contato: Mapped[str | None] = mapped_column(Text)
    origem: Mapped[str | None] = mapped_column(Text)
