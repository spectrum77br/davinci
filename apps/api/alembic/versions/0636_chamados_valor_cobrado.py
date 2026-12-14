"""Chamado da devolução que cobra a plataforma pelo custo das peças (M-835, parte C)

Pedido M-835 do Harry (13/12/2026): ao salvar a janela da devolução por peça, o chamado do
pedido (UM por nº do marketplace) leva o que cobrar da plataforma — o custo da peça no
Perdimento e nos Problemas, a soma dos serviços na Manutenção, só quando não foi de fábrica.
Quando a plataforma paga (ou a pessoa grava o Valor), o sistema cria sozinho as linhas em
Pedidos › Reembolsos.

ESTRUTURA (só aditiva / relaxa):
  - `chamados.valor_cobrado` numeric(12,2) NULL — o total cobrado (coluna "Valor cobrado");
  - `chamados.cobranca` jsonb NULL — o que foi cobrado de cada peça (para refazer o valor e para as
    linhas de Reembolsos);
  - CHECK `origem_valida` de `reembolsos`: aceita também 'chamado' (a linha que o chamado
    reembolsado cria; `origem_ref` "chamado:<chamado>:<peça>" com o índice único que já existe =
    nunca duplica).
As linhas que existem ficam como estão (NULL; nenhuma origem muda).

DOWNGRADE: recusa (RuntimeError, nada feito) se algum chamado tiver `valor_cobrado` ou `cobranca`
preenchidos — descer apagaria o que foi cobrado. Sem nenhum: tira as duas colunas e volta o CHECK
antigo NOT VALID (uma linha 'chamado' que exista em Reembolsos fica como está; nada apagado).

Revision ID: 0636_chamados_valor_cobrado
Revises: 0635_devolucao_pecas
Create Date: 2026-12-13
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0636_chamados_valor_cobrado"
down_revision: str | None = "0635_devolucao_pecas"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

ORIGENS_ANTES = ("tela", "migrado", "manutencao", "garantia", "automatico")
ORIGENS_DEPOIS = (*ORIGENS_ANTES, "chamado")
CHECK_ORIGEM = "ck_reembolsos_origem_valida"


def _check(origens: tuple[str, ...]) -> str:
    return "origem IN (" + ", ".join(f"'{o}'" for o in origens) + ")"


def upgrade() -> None:
    # Chamados e Reembolsos são gravados o tempo todo pelos robôs: sem esperar mais que 5 s.
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(
        "chamados", sa.Column("valor_cobrado", sa.Numeric(12, 2), nullable=True), schema=SCHEMA
    )
    op.add_column(
        "chamados",
        sa.Column("cobranca", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        schema=SCHEMA,
    )
    _trocar_check(ORIGENS_DEPOIS)


def _trocar_check(origens: tuple[str, ...], *, validar: bool = True) -> None:
    # O nome inteiro, como a 0615 criou e o model gera (ck_<tabela>_<nome>).
    op.execute(f'ALTER TABLE "{SCHEMA}".reembolsos DROP CONSTRAINT {CHECK_ORIGEM}')
    fim = "" if validar else " NOT VALID"
    op.execute(
        f'ALTER TABLE "{SCHEMA}".reembolsos ADD CONSTRAINT {CHECK_ORIGEM} '
        f"CHECK ({_check(origens)}){fim}"
    )


def downgrade() -> None:
    # Descer apagaria o que os chamados cobraram: recusa se houver algum (como a 0633/0634/0635).
    n = (
        op.get_bind()
        .execute(
            sa.text(
                f'SELECT count(*) FROM "{SCHEMA}".chamados'  # noqa: S608 - SCHEMA é a constante
                " WHERE valor_cobrado IS NOT NULL OR cobranca IS NOT NULL"
            )
        )
        .scalar()
    )
    if n:
        raise RuntimeError(
            f"0636: {n} chamado(s) com o valor cobrado das peças; descer apagaria. Nada foi feito."
        )
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    # As linhas "chamado" já criadas ficam (nada apagado): o CHECK antigo volta só para as novas.
    _trocar_check(ORIGENS_ANTES, validar=False)
    op.drop_column("chamados", "cobranca", schema=SCHEMA)
    op.drop_column("chamados", "valor_cobrado", schema=SCHEMA)
