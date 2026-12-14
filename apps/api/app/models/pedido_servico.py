"""Cadastros › Pedidos › Serviços (M-832, parte A de 8 de "Devolução vai para Pedidos", 13/12/2026).

Pedido do dono (prévia aprovada em 13/12): o cadastro dos serviços de manutenção, cada um com o
seu Valor máximo. "Só serviços daqui podem ser escolhidos na Manutenção e no chamado; o valor
lançado não passa do máximo." Substitui o cadastro de Serviço (Centro de custo + Serviço) da
Prévia 129 (P-683): não há centro de custo — todo serviço vale para toda peça.

- `pedido_servicos`: `nome` obrigatório, até 120 (o NOME_MAX da Manutenção), único sem diferenciar
  maiúscula; `valor_maximo` obrigatório, maior que zero e até 99.999.999,99 (o VALOR_MAX da
  Manutenção), Numeric(14,2).
- Começa VAZIO (a migration 0633 não carrega nada). Excluir APAGA a linha; o que já foi lançado
  na Manutenção guarda o nome e o valor (o lançamento grava texto, sem chave para cá).
- Quem lê: services/pedido_manutencao.servicos_do_cadastro (o ÚNICO lugar) e a rota
  /api/pedido-servicos. O Histórico grava pelo gatilho da migration.
"""

from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, Index, Numeric, Text, text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin

NOME_MAX = 120
VALOR_MAXIMO_TETO = Decimal("99999999.99")


class PedidoServico(Base, TimestampMixin):
    __tablename__ = "pedido_servicos"
    __table_args__ = (
        CheckConstraint("length(btrim(nome)) > 0", name="nome_preenchido"),
        CheckConstraint(f"length(nome) <= {NOME_MAX}", name="nome_tamanho"),
        CheckConstraint(
            f"valor_maximo > 0 AND valor_maximo <= {VALOR_MAXIMO_TETO}", name="valor_maximo_faixa"
        ),
        Index("uq_pedido_servicos_nome", text("lower(nome)"), unique=True),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    nome: Mapped[str] = mapped_column(Text, nullable=False)
    valor_maximo: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
