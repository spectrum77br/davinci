"""Financeiro fase 1: o cadastro Banco vira Conta financeira (M-1067)

Pedido do dono (17/12/2026, prévia 187 aprovada: "Pode enviar"). SEM trocar de tabela: `bancos`
ganha as colunas da conta financeira e as ligações das Contas (`store_info.banco_id`) e do
Consórcio (`financeiro_consorcio.banco_id`) ficam como estão.

ESTRUTURA (nada é apagado):
  • `tipo` ('banco' | 'caixa' | 'carteira', padrão 'banco'), `nome` (obrigatório), `saldo_inicial`
    (numérico), `data_saldo` (data), `ativa` (padrão sim), `plataforma` e `store_info_id` (só na
    carteira; uma carteira por conta de marketplace, SET NULL se a conta sair);
  • `company_id`, `banco`, `agencia` e `conta` aceitam vazio: banco, agência e conta são
    obrigatórios só no tipo 'banco', e a empresa só falta na carteira (a pendência da conta de
    marketplace sem banco). As regras ficam também em CHECK.

DADOS: as linhas de hoje (todas bancos) ganham tipo 'banco' e o nome "empresa · banco" em
minúsculas (ex.: "atlas · stone"). O resto da carga (BMP inativa, a linha MP da Barbosa como
carteira e as carteiras das contas de marketplace) NÃO é feito aqui: é o
`scripts/contas_financeiras_carga.py`, que só simula sem `--gravar`.

Sobe antes do código novo (o código de antes lê e grava igual: as colunas novas têm padrão, menos o
`nome`, que o código de antes não manda — o "+ Novo banco" da tela de antes falha até o código novo
subir). `SET LOCAL lock_timeout`: se estourar, nada mudou; é só rodar de novo.

DOWNGRADE: para e avisa se houver conta financeira sem banco, agência, conta ou empresa (as
carteiras da carga: apague-as antes); senão tira as colunas novas (o tipo, o nome, o saldo inicial,
a data do saldo, a ativa, a plataforma e a conta de marketplace se perdem) e volta os NOT NULL.

Revision ID: 0698_contas_financeiras
Revises: 0697_devolucao_sem_troca_sku
Create Date: 2026-12-17
"""

# ruff: noqa: S608  (o schema é constante do módulo)
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0698_contas_financeiras"
down_revision: str | None = "0697_devolucao_sem_troca_sku"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
TABELA = "bancos"
OPCIONAIS = ("company_id", "banco", "agencia", "conta")
CHECKS = {
    "tipo": "tipo IN ('banco', 'caixa', 'carteira')",
    "banco_completo": (
        "tipo <> 'banco' OR (banco IS NOT NULL AND agencia IS NOT NULL AND conta IS NOT NULL)"
    ),
    "empresa": "tipo = 'carteira' OR company_id IS NOT NULL",
    "so_carteira": "tipo = 'carteira' OR (plataforma IS NULL AND store_info_id IS NULL)",
    "carteira_conciliacao_sem_saldo": (
        "store_info_id IS NULL OR (saldo_inicial IS NULL AND data_saldo IS NULL)"
    ),
}


def _log(texto: str) -> None:
    print(f"[0698 contas financeiras] {texto}", flush=True)  # noqa: T201


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    novas = (
        sa.Column("tipo", sa.Text(), server_default=sa.text("'banco'"), nullable=False),
        sa.Column("nome", sa.Text(), nullable=True),  # NOT NULL depois de preencher
        sa.Column("saldo_inicial", sa.Numeric(14, 2), nullable=True),
        sa.Column("data_saldo", sa.Date(), nullable=True),
        sa.Column("ativa", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("plataforma", sa.Text(), nullable=True),
        sa.Column("store_info_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    for coluna in novas:
        op.add_column(TABELA, coluna, schema=SCHEMA)
    n = (
        op.get_bind()
        .execute(
            sa.text(
                f'UPDATE "{SCHEMA}".{TABELA} b'
                " SET nome = lower(btrim(coalesce(c.apelido, c.razao_social, ''))"
                " || ' · ' || btrim(b.banco))"
                f' FROM "{SCHEMA}".companies c WHERE c.id = b.company_id'
            )
        )
        .rowcount
    )
    _log(f"nome 'empresa · banco' em {n} linha(s)")
    op.alter_column(TABELA, "nome", nullable=False, schema=SCHEMA)
    for coluna in OPCIONAIS:
        op.alter_column(TABELA, coluna, nullable=True, schema=SCHEMA)
    op.create_foreign_key(
        op.f(f"fk_{TABELA}_store_info_id_store_info"),
        TABELA,
        "store_info",
        ["store_info_id"],
        ["id"],
        source_schema=SCHEMA,
        referent_schema=SCHEMA,
        ondelete="SET NULL",
    )
    op.create_index(
        "uq_bancos_store_info_id",
        TABELA,
        ["store_info_id"],
        unique=True,
        schema=SCHEMA,
        postgresql_where=sa.text("store_info_id IS NOT NULL"),
    )
    for nome, regra in CHECKS.items():
        op.create_check_constraint(op.f(f"ck_{TABELA}_{nome}"), TABELA, regra, schema=SCHEMA)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    faltando = " OR ".join(f"{c} IS NULL" for c in OPCIONAIS)
    n = (
        op.get_bind()
        .execute(sa.text(f'SELECT count(*) FROM "{SCHEMA}".{TABELA} WHERE {faltando}'))
        .scalar_one()
    )
    if n:
        raise RuntimeError(
            "0698 não desce: há contas financeiras sem banco, agência, conta ou empresa"
            f" (contas financeiras sem banco: {n}); apague as carteiras antes"
        )
    for nome in CHECKS:
        op.drop_constraint(op.f(f"ck_{TABELA}_{nome}"), TABELA, type_="check", schema=SCHEMA)
    op.drop_index("uq_bancos_store_info_id", table_name=TABELA, schema=SCHEMA)
    op.drop_constraint(
        op.f(f"fk_{TABELA}_store_info_id_store_info"), TABELA, type_="foreignkey", schema=SCHEMA
    )
    for coluna in OPCIONAIS:
        op.alter_column(TABELA, coluna, nullable=False, schema=SCHEMA)
    for coluna in (
        "store_info_id",
        "plataforma",
        "ativa",
        "data_saldo",
        "saldo_inicial",
        "nome",
        "tipo",
    ):
        op.drop_column(TABELA, coluna, schema=SCHEMA)
