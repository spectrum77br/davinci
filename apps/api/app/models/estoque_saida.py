"""Saída avulsa de estoque — botão "Saída" do painel de estoque do Estoque (antigo Produtos 2),
M-252 (dono, 02/12/2026; Prévia 72): só administrador e até o disponível.

Uma linha por saída, com as colunas e os índices da `estoque_entradas` (models/estoque_entrada.py):
quem lançou (`criado_por`/`criado_por_nome`, do login, nunca do corpo), quando (`created_at`;
`lancada_at` quando saiu), produto, quantidade, observação, o estado e o id do lançamento. `custo`
fica sempre vazio: a saída não leva custo (como a perna de saída da transferência). `numero` tem
sequência própria ("Saída DaVinci #N" no extrato).

Estados: pendente (gravada; ainda não enviada) → enviando (gravado ANTES do envio) → ok | falhou
(com certeza nada saiu) | sem_confirmacao (pode ter saído: a pessoa confere o estoque). Não há
"conferindo": a saída em dúvida nunca é relançada nem confirmada sozinha pelo extrato — uma venda
do mesmo SKU passaria por ela.
"""

from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    Sequence,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin

ESTADOS_SAIDA = ("pendente", "enviando", "ok", "falhou", "sem_confirmacao")
NUMERO_SEQ = Sequence("estoque_saidas_numero_seq")


class EstoqueSaida(Base, TimestampMixin):
    __tablename__ = "estoque_saidas"
    __table_args__ = (
        CheckConstraint("quantidade BETWEEN 1 AND 100000", name="quantidade"),
        CheckConstraint(
            "status IN ('pendente','enviando','ok','falhou','sem_confirmacao')",
            name="status",
        ),
        # A lista da tela é por produto (sem olhar maiúsculas).
        Index("ix_estoque_saidas_sku", text("lower(sku)")),
        # O robô só olha as saídas em andamento: índice parcial pequeno.
        Index(
            "ix_estoque_saidas_andamento",
            "status",
            postgresql_where=text("status IN ('pendente','enviando')"),
        ),
        # Por produto, como o da estoque_entradas (M-252 item 8: os mesmos índices).
        Index("ix_estoque_saidas_bling_product_id", "bling_product_id"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    # Número curto, próprio da saída ("Saída DaVinci #N" na observação do extrato).
    numero: Mapped[int] = mapped_column(
        BigInteger,
        NUMERO_SEQ,
        server_default=NUMERO_SEQ.next_value(),
        nullable=False,
        unique=True,
    )
    # Vem da tela (uma por abertura da janela): clique duplo devolve a mesma saída.
    idem_key: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    sku: Mapped[str] = mapped_column(Text, nullable=False)
    bling_product_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    quantidade: Mapped[int] = mapped_column(Integer, nullable=False)
    # Sempre vazio: a saída não manda custo (coluna mantida igual à da entrada).
    custo: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    observacao: Mapped[str | None] = mapped_column(Text, nullable=True)
    criado_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # Gravado sempre (nome ou e-mail de quem lançou): fica mesmo se o usuário for apagado.
    criado_por_nome: Mapped[str] = mapped_column(Text, nullable=False)

    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="pendente", server_default=text("'pendente'")
    )
    # O texto que a tela mostra quando a saída não saiu ("A saída não foi lançada." ou
    # "Só há N disponíveis."); o motivo técnico fica só no log.
    erro: Mapped[str | None] = mapped_column(Text, nullable=True)
    tentativa_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    lancada_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Coluna da entrada mantida igual; a saída nunca é confirmada pelo extrato (fica vazia).
    mov_ref: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    # O id do lançamento que o envio devolve. NULL quando não veio resposta direito.
    bling_lancamento_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
