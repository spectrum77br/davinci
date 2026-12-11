"""M-746 e M-747 (Prévia 142, Partes A e B): tipos de reembolso e pagamento do fornecedor

Pedido do dono (11/12/2026): "crie em cadastro. Pedidos. Uma subaba reembolso […] Logística,
cliente, manutenção, extraviado e sucata" e "quando for para o contas a pagar tem que ter um
fornecedor […] so pode chegar ao contas a pagar fornecedores com dados de pagamento. se for um
contas a receber o cliente é a propria plataforma".

ESTRUTURA (só aditiva):
  * `reembolso_tipos`: o cadastro de Cadastros › Pedidos › Reembolso, a fonte do "Tipo do reembolso"
    da tabela nova de reembolsos (Partes C a F). Nasce com os 5 tipos do dono.
  * `financeiro_agentes` ganha os 5 campos de pagamento do Fornecedor: `forma_pagamento` ('pix' ou
    'transferencia'), `chave_pix`, `banco`, `agencia` e `conta`. Todos vazios nos cadastros de hoje.

DADOS: os 4 clientes das contas a receber de reembolso, um por plataforma (Amazon, Mercado Livre,
Shopee e TikTok Shop), só com o Nome e `origem` = 'carga_m747'. Quem já existir com o mesmo nome
fica como está.

DOWNGRADE: tira os 4 clientes da carga que não estiverem em uso, as 5 colunas e a tabela.

Revision ID: 0614_reembolso_tipos_pagamento_fornecedor
Revises: 0613_pedido_item_local
Create Date: 2026-12-11
"""

# ruff: noqa: S608
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0614_reembolso_tipos_pagamento_fornecedor"
down_revision: str | None = "0613_pedido_item_local"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TIPOS = ("Cliente", "Extraviado", "Logística", "Manutenção", "Sucata")
PLATAFORMAS = ("Amazon", "Mercado Livre", "Shopee", "TikTok Shop")
ORIGEM = "carga_m747"
CAMPOS_PAGAMENTO = ("forma_pagamento", "chave_pix", "banco", "agencia", "conta")
CHECK_FORMA = "ck_financeiro_agentes_forma_pagamento_valida"


def _gatilho(tabela: str) -> None:
    op.execute(
        f'CREATE TRIGGER historico_captura AFTER INSERT OR UPDATE OR DELETE ON "{SCHEMA}".{tabela}'
        " FOR EACH ROW WHEN (coalesce(current_setting('davinci.ator', true), '') <> '')"
        f' EXECUTE FUNCTION "{SCHEMA}".historico_captura()'
    )


def upgrade() -> None:
    op.create_table(
        "reembolso_tipos",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("nome", sa.Text(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        schema=SCHEMA,
    )
    op.execute(
        f'CREATE UNIQUE INDEX uq_reembolso_tipos_nome ON "{SCHEMA}".reembolso_tipos (lower(nome))'
    )
    _gatilho("reembolso_tipos")
    for nome in TIPOS:
        op.execute(
            sa.text(f'INSERT INTO "{SCHEMA}".reembolso_tipos (nome) VALUES (:nome)').bindparams(
                nome=nome
            )
        )

    for campo in CAMPOS_PAGAMENTO:
        op.add_column("financeiro_agentes", sa.Column(campo, sa.Text()), schema=SCHEMA)
    # O nome inteiro, como o model gera (ck_<tabela>_<nome>): igual com e sem a convenção do env.
    op.execute(
        f'ALTER TABLE "{SCHEMA}".financeiro_agentes ADD CONSTRAINT {CHECK_FORMA}'
        " CHECK (forma_pagamento IS NULL OR forma_pagamento IN ('pix', 'transferencia'))"
    )
    for nome in PLATAFORMAS:
        op.execute(
            sa.text(
                f'INSERT INTO "{SCHEMA}".financeiro_agentes (id, papel, nome, origem)'
                " SELECT gen_random_uuid(), 'cliente', :nome, :origem"
                f' WHERE NOT EXISTS (SELECT 1 FROM "{SCHEMA}".financeiro_agentes'
                "  WHERE papel = 'cliente' AND lower(nome) = lower(:nome))"
            ).bindparams(nome=nome, origem=ORIGEM)
        )


def downgrade() -> None:
    op.execute(
        sa.text(
            f'DELETE FROM "{SCHEMA}".financeiro_agentes a WHERE a.origem = :origem'
            " AND NOT EXISTS (SELECT 1"
            f' FROM "{SCHEMA}".financeiro_contas c WHERE c.agente_id = a.id)'
        ).bindparams(origem=ORIGEM)
    )
    op.execute(f'ALTER TABLE "{SCHEMA}".financeiro_agentes DROP CONSTRAINT IF EXISTS {CHECK_FORMA}')
    for campo in reversed(CAMPOS_PAGAMENTO):
        op.drop_column("financeiro_agentes", campo, schema=SCHEMA)
    op.drop_table("reembolso_tipos", schema=SCHEMA)
