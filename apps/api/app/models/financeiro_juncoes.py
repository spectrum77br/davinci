"""M-1105 (Financeiro fase 3, 18/12/2026): a Regra de lançamento (`financeiro_juncoes`).

Pedido do dono (Financeiro passo 3). Cada JUNÇÃO é uma tela que lança conta a pagar (ou a receber)
no Financeiro: Comissão, Compras, Conferência, Devolução, DUIMP, Manutenção e Reembolsos. A tabela
tem as 7 linhas fixas (a migration 0703 cria e faz a carga; nada inclui nem exclui junção):

- `chave` (PK): comissao | compras | conferencia | devolucao | duimp | manutencao | reembolsos;
- `nome`: o nome de tela ("Comissão", "DUIMP"…);
- `regra` (JSONB): a regra do valor, só nas 3 que têm — Devolução {"valor_pedido": "12.00"},
  Manutenção {"prazo_dias": 30, "no_prazo": "10.00", "fora_prazo": "10.00"} (o dinheiro em texto,
  como services/financeiro_regras grava) e Conferência {armazém: valor de envio}; as outras {};
- `empresa_origem` (fixa por junção): de onde vem a empresa da conta — 'equipe' (a Empresa pagadora
  da Equipe), 'lote' (a Empresa compradora do lote), 'tag' (a Empresa pagadora da Tag de envio),
  'escolher' (a `empresa_padrao_id` daqui) ou 'loja_do_pedido' (a empresa da conta do pedido);
- `empresa_padrao_id` (só Devolução e Manutenção), `categoria_id`, `categoria_receber_id` (só
  Reembolsos: a categoria da conta a receber), `centro_custo_id` e `parceiro_id` (só DUIMP). Todas
  opcionais, FK RESTRICT: a empresa, a categoria, o centro e o parceiro usados aqui não saem;
- `atualizado_por`: o nome de quem gravou por último (vazio = como a carga deixou).

A regra do valor da Devolução, da Manutenção e da Conferência é lida e gravada AQUI
(services/financeiro_regras e services/conferencia_financeiro, pelas rotas de antes).
M-1107 (18/12): as junções lançavam com a empresa, a categoria e o centro daqui; na DUIMP (M-1109)
o parceiro era a sugestão da janela.
M-1121 (19/12/2026): saiu a aba Regra de lançamento e as junções não leem mais daqui a empresa, as
categorias, o centro nem o parceiro. A tabela e a coluna `regra` FICAM (a fonte dos valores); as
colunas `empresa_padrao_id`, `categoria_id`, `categoria_receber_id`, `centro_custo_id` e
`parceiro_id` ficam, vazias (a migration 0713 esvaziou; nada mais grava nelas).
O Histórico grava pelo gatilho.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin

# chave -> (nome de tela, empresa_origem). A ordem é a A–Z dos nomes (a da tela).
JUNCOES: dict[str, tuple[str, str]] = {
    "comissao": ("Comissão", "equipe"),
    "compras": ("Compras", "lote"),
    "conferencia": ("Conferência", "tag"),
    "devolucao": ("Devolução", "escolher"),
    "duimp": ("DUIMP", "lote"),
    "manutencao": ("Manutenção", "escolher"),
    "reembolsos": ("Reembolsos", "loja_do_pedido"),
}
EMPRESA_ORIGENS = ("equipe", "lote", "tag", "escolher", "loja_do_pedido")
# Onde cada campo vale (o resto fica vazio: CHECK no banco e recusa na rota).
COM_EMPRESA_PADRAO = ("devolucao", "manutencao")
COM_CATEGORIA_RECEBER = ("reembolsos",)
COM_PARCEIRO = ("duimp",)


def _lista(valores) -> str:
    return ", ".join(f"'{v}'" for v in valores)


# O par chave × empresa_origem que vale (a empresa_origem é fixa).
PARES_SQL = " OR ".join(
    f"(chave = '{c}' AND empresa_origem = '{o}')" for c, (_n, o) in JUNCOES.items()
)


class FinanceiroJuncao(Base, TimestampMixin):
    __tablename__ = "financeiro_juncoes"
    __table_args__ = (
        CheckConstraint(f"chave IN ({_lista(JUNCOES)})", name="chave_valida"),
        CheckConstraint(
            f"empresa_origem IN ({_lista(EMPRESA_ORIGENS)})", name="empresa_origem_valida"
        ),
        CheckConstraint(PARES_SQL, name="empresa_origem_da_juncao"),
        CheckConstraint(
            f"empresa_padrao_id IS NULL OR chave IN ({_lista(COM_EMPRESA_PADRAO)})",
            name="empresa_padrao_so_escolher",
        ),
        CheckConstraint(
            f"categoria_receber_id IS NULL OR chave IN ({_lista(COM_CATEGORIA_RECEBER)})",
            name="categoria_receber_so_reembolsos",
        ),
        CheckConstraint(
            f"parceiro_id IS NULL OR chave IN ({_lista(COM_PARCEIRO)})", name="parceiro_so_duimp"
        ),
        CheckConstraint("jsonb_typeof(regra) = 'object'", name="regra_objeto"),
    )

    chave: Mapped[str] = mapped_column(Text, primary_key=True)
    nome: Mapped[str] = mapped_column(Text, nullable=False)
    regra: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    empresa_origem: Mapped[str] = mapped_column(Text, nullable=False)
    empresa_padrao_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("companies.id", ondelete="RESTRICT"), nullable=True
    )
    categoria_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("financeiro_categorias.id", ondelete="RESTRICT"),
        nullable=True,
    )
    categoria_receber_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("financeiro_categorias.id", ondelete="RESTRICT"),
        nullable=True,
    )
    centro_custo_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("centros_custo.id", ondelete="RESTRICT"), nullable=True
    )
    parceiro_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("financeiro_agentes.id", ondelete="RESTRICT"),
        nullable=True,
    )
    atualizado_por: Mapped[str | None] = mapped_column(Text, nullable=True)
