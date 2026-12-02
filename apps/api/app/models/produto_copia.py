"""Produtos 2 › Incluir › Copiar produto (M-230, 02/12/2026): cada cópia pedida pela tela.

Uma linha por chave da tela (`idem_key`, única): quem, quando, a origem (código e número), a tag
escolhida e o código novo. `codigos` é o passo a passo — cada código que a cópia cria, na ordem
(as peças que faltam e depois o kit, ou o produto simples), com o que vai no cadastro novo, o
estado e o número que o cadastro devolveu:
  pendente → enviando (gravado ANTES de mandar) → ok | falhou (com certeza não foi criado).
`pecas` são as peças do kit novo (as que já existiam e as criadas), `custos` o custo de cada uma
guardado ANTES do kit (o cadastro zera o custo da peça que entra num kit; a cópia regrava),
`falhas` o que deu errado (com a hora) e `avisos` o que a tela mostra no fim.

Estado da cópia: rodando (o pedido está fazendo) → pronta | parada (parou no meio; a mesma chave
continua de onde parou). Ver services/produto_copiar.py.

M-244 (02/12/2026): código que só existe excluído no cadastro é criado mesmo assim, com número
novo, e a linha antiga do DaVinci com esse código vira a da cópia. Cada passo de `codigos` guarda,
no "enviando", como a linha estava (`linha`), os números que o código já tinha (`numeros_antes`,
até excluídos) e o estoque virtual de antes de cada anúncio da linha (`vinculos`).
`linhas_antigas` = as linhas do DaVinci que esta cópia ainda vai limpar (do "enviando" até a
gravação única depois de criar): kit, Transferir e entrada de estoque não as usam
(`fora_de_copia`). Ver services/produto_copiar_linha.py.
"""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Text, func, select, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin

ESTADOS = ("rodando", "pronta", "parada")


class ProdutoCopia(Base, TimestampMixin):
    __tablename__ = "produto_copias"
    __table_args__ = (CheckConstraint("estado IN ('rodando','pronta','parada')", name="estado"),)

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    idem_key: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    origem_sku: Mapped[str] = mapped_column(Text, nullable=False)
    origem_bling_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    tag: Mapped[str] = mapped_column(Text, nullable=False)
    codigo: Mapped[str] = mapped_column(Text, nullable=False)
    estado: Mapped[str] = mapped_column(
        Text, nullable=False, default="rodando", server_default=text("'rodando'")
    )
    codigos: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    pecas: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    custos: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    falhas: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    avisos: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    # Por que parou (a frase que a tela mostrou); vazia na pronta.
    mensagem: Mapped[str | None] = mapped_column(Text, nullable=True)
    criado_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    criado_por_nome: Mapped[str | None] = mapped_column(Text, nullable=True)
    concluido_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    # M-244: as linhas do DaVinci (products.id) que esta cópia reaproveita e ainda não limpou.
    linhas_antigas: Mapped[list[UUID]] = mapped_column(
        ARRAY(PG_UUID(as_uuid=True)),
        nullable=False,
        default=list,
        server_default=text("'{}'::uuid[]"),
    )


def fora_de_copia(coluna_id):
    """M-244: a linha do DaVinci não está sendo reaproveitada por uma cópia (do "enviando" até a
    gravação única). Para kit, Transferir e entrada de estoque: até lá, não a usam."""
    return coluna_id.not_in(select(func.unnest(ProdutoCopia.linhas_antigas)))
