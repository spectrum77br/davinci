"""Vendas › Faturamento › Comissão: a foto do mês pago, os pedidos dela e as pendências (M-955)

Prévia 168 (15/12/2026). O botão Financeiro da Comissão gera uma conta a pagar por equipe e guarda
como o mês estava naquele dia; 3 meses depois, os pedidos guardados dizem o que caiu (o estorno).

ESTRUTURA (só aditiva: três tabelas novas, vazias; nenhuma tabela de hoje é mexida):
- `comissao_pagamentos`: uma linha por equipe × mês (única), com os números do lançamento, o
  estorno descontado e a linha de onde ele veio. `financeiro_conta_id` ON DELETE SET NULL: excluir a
  conta em Financeiro › Contas libera o mês e o estorno. Equipe com linha aqui não sai do cadastro
  (RESTRICT). Com o gatilho do Histórico;
- `comissao_pagamento_pedidos`: os pedidos que formaram o faturamento (some com o pagamento), SEM o
  gatilho: mais de mil linhas por equipe a cada lançamento (historico/sql.EXCLUIDAS);
- `comissao_pendencias`: quantos cartões vermelhos as contas da equipe tinham em cada dia, gravada
  pelo robô das 23:40, também sem o gatilho.

O código de antes não lê nenhuma das três. `SET LOCAL lock_timeout`: as chaves pedem uma trava curta
em `equipes`, `financeiro_contas` e `users`.

DOWNGRADE: com comissão lançada, recusa e nada muda (perderia o que já foi pago e o estorno dos
meses seguintes); senão apaga as três.

Revision ID: 0664_comissao_pagamentos
Revises: 0662_equipes_comissao
Create Date: 2026-12-15
"""
# ruff: noqa: S608  (o schema é constante do módulo)

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0664_comissao_pagamentos"
# na junção: 0663_tags_de_envio (M-949); neste ramo, a última que existe.
down_revision: str | None = "0662_equipes_comissao"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
PAGAMENTOS = "comissao_pagamentos"
PEDIDOS = "comissao_pagamento_pedidos"
PENDENCIAS = "comissao_pendencias"
DINHEIRO = ("faturamento", "sobrou", "ads", "custo", "comissao", "estorno", "valor")


def _uuid(nome: str, *chaves: sa.ForeignKey, nulo: bool = False) -> sa.Column:
    return sa.Column(nome, postgresql.UUID(as_uuid=True), *chaves, nullable=nulo)


def _fk(tabela: str, coluna: str, alvo: str, ondelete: str) -> sa.ForeignKey:
    # Nomes finais (`op.f`), os mesmos que a convenção do modelo dá.
    return sa.ForeignKey(
        f"{SCHEMA}.{alvo}.id", ondelete=ondelete, name=op.f(f"fk_{tabela}_{coluna}_{alvo}")
    )


def _agora(nome: str) -> sa.Column:
    return sa.Column(
        nome, sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
    )


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        PAGAMENTOS,
        _uuid("id"),
        sa.Column(
            "equipe_id",
            sa.Integer(),
            _fk(PAGAMENTOS, "equipe_id", "equipes", "RESTRICT"),
            nullable=False,
        ),
        sa.Column("competencia", sa.Date(), nullable=False),
        *(sa.Column(nome, sa.Numeric(14, 2), nullable=False) for nome in DINHEIRO),
        sa.Column("pedidos", sa.Integer(), nullable=False),
        sa.Column("margem", sa.Numeric(14, 6), nullable=True),
        sa.Column("pct", sa.Numeric(5, 2), nullable=False),
        _uuid(
            "estorno_de_id",
            _fk(PAGAMENTOS, "estorno_de_id", PAGAMENTOS, "SET NULL"),
            nulo=True,
        ),
        _uuid(
            "financeiro_conta_id",
            _fk(PAGAMENTOS, "financeiro_conta_id", "financeiro_contas", "SET NULL"),
            nulo=True,
        ),
        _agora("lancado_em"),
        _uuid("lancado_por", _fk(PAGAMENTOS, "lancado_por", "users", "SET NULL"), nulo=True),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{PAGAMENTOS}")),
        sa.UniqueConstraint(
            "equipe_id", "competencia", name=op.f(f"uq_{PAGAMENTOS}_equipe_id_competencia")
        ),
        sa.UniqueConstraint(
            "financeiro_conta_id", name=op.f(f"uq_{PAGAMENTOS}_financeiro_conta_id")
        ),
        sa.CheckConstraint(
            "extract(day FROM competencia) = 1", name=op.f(f"ck_{PAGAMENTOS}_competencia_dia_1")
        ),
        sa.CheckConstraint("estorno >= 0", name=op.f(f"ck_{PAGAMENTOS}_estorno_positivo")),
        sa.CheckConstraint(
            "valor = comissao - estorno", name=op.f(f"ck_{PAGAMENTOS}_valor_da_conta")
        ),
        schema=SCHEMA,
    )
    op.create_index(
        op.f(f"ix_{PAGAMENTOS}_estorno_de_id"), PAGAMENTOS, ["estorno_de_id"], schema=SCHEMA
    )
    op.execute(
        f'CREATE TRIGGER historico_captura AFTER INSERT OR UPDATE OR DELETE ON "{SCHEMA}"'
        f".{PAGAMENTOS} FOR EACH ROW"
        " WHEN (coalesce(current_setting('davinci.ator', true), '') <> '')"
        f' EXECUTE FUNCTION "{SCHEMA}".historico_captura()'
    )

    op.create_table(
        PEDIDOS,
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        _uuid("pagamento_id", _fk(PEDIDOS, "pagamento_id", PAGAMENTOS, "CASCADE")),
        _uuid("loja"),
        sa.Column("bling_id", sa.BigInteger(), nullable=True),
        sa.Column("numero", sa.Text(), nullable=True),
        sa.Column("total", sa.Numeric(14, 2), nullable=False),
        _uuid(
            "estornado_no_id",
            _fk(PEDIDOS, "estornado_no_id", PAGAMENTOS, "SET NULL"),
            nulo=True,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{PEDIDOS}")),
        schema=SCHEMA,
    )
    for coluna in ("pagamento_id", "estornado_no_id"):
        op.create_index(op.f(f"ix_{PEDIDOS}_{coluna}"), PEDIDOS, [coluna], schema=SCHEMA)

    op.create_table(
        PENDENCIAS,
        sa.Column(
            "equipe_id",
            sa.Integer(),
            _fk(PENDENCIAS, "equipe_id", "equipes", "CASCADE"),
            autoincrement=False,
            nullable=False,
        ),
        sa.Column("dia", sa.Date(), nullable=False),
        sa.Column("total", sa.Integer(), nullable=False),
        _agora("contado_em"),
        sa.PrimaryKeyConstraint("equipe_id", "dia", name=op.f(f"pk_{PENDENCIAS}")),
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    n = op.get_bind().execute(sa.text(f'SELECT count(*) FROM "{SCHEMA}".{PAGAMENTOS}')).scalar_one()
    if n:
        raise RuntimeError(
            f"{PAGAMENTOS} tem {n} comissão(ões) lançada(s): o downgrade perderia o que já foi pago"
            " e o estorno dos meses seguintes. Apague as linhas à mão se for isso mesmo."
        )
    for tabela in (PENDENCIAS, PEDIDOS, PAGAMENTOS):
        op.drop_table(tabela, schema=SCHEMA)
