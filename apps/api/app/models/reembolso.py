"""Reembolsos (Prévia 142, 11/12/2026): o sistema novo que troca a tela PÓS-VENDA › Reembolso.

M-746 (Parte A): `reembolso_tipos` é o cadastro de Cadastros › Pedidos › Reembolso — os 5 tipos do
dono (Cliente, Extraviado, Logística, Manutenção, Sucata), a fonte do campo "Tipo do reembolso" e
do filtro Tipo de reembolso da subaba Pedidos › Reembolsos.

M-748 a M-751 (Partes C a F): `reembolsos` é a tabela nova, uma linha por reembolso, com o Valor
COM SINAL (negativo = sai dinheiro: gera conta a pagar; positivo = entra: conta a receber).
- `pedido`: o número da Pedidos (o do marketplace); vazio no pedido interno. `pedido_interno`: o
  número antigo do sistema (a dica do interno; não aparece na coluna nem na busca).
- `conta`: a conta da loja no marketplace ("ML Marquezini"; a coluna Conta do Layout — não é a
  coluna Contas). `plataforma`: a do pedido (o Cliente da conta a receber, M-750).
- `situacao_id` (M-833): a Situação do reembolso, um id de Cadastros › Pedidos › Situação (83953
  Entregue, 84677 Manutenção, 83956 Perdimento, 83960 Problemas, 545902 Resolvido); vazio = "—"
  (frete, acerto com o cliente, as linhas antigas e as automáticas da regra antiga). Sem chave
  estrangeira: quem confere a lista é services/reembolsos.situacao_do_reembolso.
- `tipo_id`: o tipo ANTIGO (Cadastros › Pedidos › Reembolso, que saiu da tela na M-832). Fica no
  banco, sem uso na tela, e as linhas novas não gravam mais (M-833: o nome do tipo foi para o começo
  da Observação). `centro_custo_id`: o do produto do pedido; vazio = "—".
- `observacoes`: o texto; `chamado`: o número do chamado (a tela mostra "Chamado <nº> · texto").
- `data`: o dia do lançamento (na migração, a data de identificação da tela antiga).
- `origem`: 'tela' (o + Incluir), 'migrado' (as linhas da tela antiga: ANTIGAS, nunca geram conta),
  'manutencao' (o custo_manutencao da Devolução, M-696), 'garantia' (o Custo da Garantia, M-738) e
  'automatico' (os lançamentos que nascem sozinhos na tabela antiga depois da virada: frete,
  extravio, sucata). `origem_ref`: de onde veio (o id da linha antiga, com ":prejuizo" ou
  ":reembolso" nas divididas; o id do lançamento da Devolução;
  "envio:…", o envio da tela, para o mesmo clique repetido não entrar duas vezes), único na tabela.
- `finalizado`: a linha antiga que estava finalizada ("Finalizado" na coluna Contas).
- `lancamento_id`: o lançamento da Devolução (condição Manutenção) dono da linha: um por
  lançamento; mudar o custo lá muda o Valor desta linha (M-749, item 3).
- `excluido_em`: a linha que veio de outro lugar (migrada ou automática) e foi excluída na tela:
  fica guardada e escondida, para a leitura dos lançamentos não a criar de novo.
- `conta_id`: a conta gerada em Financeiro › Contas (M-750); a conta excluída lá devolve o
  reembolso para "Gerar conta" (SET NULL). A conta guarda o reembolso em `reembolso_id`.

`reembolso_virada`: uma linha só, gravada pela migração dos antigos (scripts/reembolsos_migrar).
A partir dela a tela antiga fica só de leitura e os lançamentos automáticos passam a entrar na
tabela nova (antes disso eles chegam pela própria migração). `espelhado_em`: a última vez em que
os lançamentos automáticos foram trazidos (services/reembolsos.em_dia).
"""

from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    SmallInteger,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin

# Os 5 do dono, em A–Z (a carga da migration 0614).
TIPOS_INICIAIS = ("Cliente", "Extraviado", "Logística", "Manutenção", "Sucata")


class ReembolsoTipo(Base, TimestampMixin):
    __tablename__ = "reembolso_tipos"
    __table_args__ = (Index("uq_reembolso_tipos_nome", text("lower(nome)"), unique=True),)

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    nome: Mapped[str] = mapped_column(Text)


# M-835 (13/12/2026): "chamado" = a linha que o chamado da devolução reembolsado cria sozinho
# (origem_ref "chamado:<chamado>:<peça>", migração 0636).
ORIGENS = ("tela", "migrado", "manutencao", "garantia", "automatico", "chamado")
ORIGEM_CHAMADO = "chamado"
ORIGEM_MIGRADO = "migrado"


class Reembolso(Base, TimestampMixin):
    __tablename__ = "reembolsos"
    __table_args__ = (
        CheckConstraint(
            "origem IN ('tela', 'migrado', 'manutencao', 'garantia', 'automatico', 'chamado')",
            name="origem_valida",
        ),
        Index(
            "uq_reembolsos_origem_ref",
            "origem_ref",
            unique=True,
            postgresql_where=text("origem_ref IS NOT NULL"),
        ),
        Index(
            "uq_reembolsos_conta_id",
            "conta_id",
            unique=True,
            postgresql_where=text("conta_id IS NOT NULL"),
        ),
        Index(
            "uq_reembolsos_lancamento_id",
            "lancamento_id",
            unique=True,
            postgresql_where=text("lancamento_id IS NOT NULL"),
        ),
        Index("ix_reembolsos_pedido", "pedido"),
        Index("ix_reembolsos_pedido_interno", "pedido_interno"),
        Index("ix_reembolsos_data", "data"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    pedido: Mapped[str | None] = mapped_column(Text)
    pedido_interno: Mapped[str | None] = mapped_column(Text)
    conta: Mapped[str | None] = mapped_column(Text)
    plataforma: Mapped[str | None] = mapped_column(Text)
    tipo_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("reembolso_tipos.id", ondelete="RESTRICT")
    )
    # M-833 (migration 0634): a Situação; NULL = "—". Sem FK (o servidor confere a lista).
    situacao_id: Mapped[int | None] = mapped_column(BigInteger)
    centro_custo_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("centros_custo.id", ondelete="RESTRICT")
    )
    valor: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    observacoes: Mapped[str | None] = mapped_column(Text)
    chamado: Mapped[str | None] = mapped_column(Text)
    data: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    origem: Mapped[str] = mapped_column(Text, default="tela", server_default="tela")
    origem_ref: Mapped[str | None] = mapped_column(Text)
    finalizado: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    conta_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("financeiro_contas.id", ondelete="SET NULL")
    )
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    lancamento_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    excluido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    @property
    def antigo(self) -> bool:
        return self.origem == ORIGEM_MIGRADO


class ReembolsoVirada(Base):
    __tablename__ = "reembolso_virada"
    __table_args__ = (CheckConstraint("id = 1", name="uma_linha"),)

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, default=1)
    migrado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    por: Mapped[str | None] = mapped_column(Text)
    espelhado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
