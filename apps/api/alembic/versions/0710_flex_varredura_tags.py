"""Flex pelo Estoque: a varredura de 1 hora e o "Não autorizado" (M-1111) e o botão Flex por tag
(M-1112)

18/12/2026. ESTRUTURA (só aditiva); nenhum dado existente é mudado aqui.

M-1111, em `flex_anuncio_estado` (models/flex.FlexAnuncioEstado):
- `recusas` (integer, NOT NULL, padrão 0): recusas seguidas que não são passageiras ao LIGAR;
- `recusa_desde` (timestamptz, NULL): a 1ª delas;
- `nao_autorizado_em` (timestamptz, NULL): quando o anúncio virou Não autorizado;
- `desligado_fora_em` (timestamptz, NULL): lido desligado na conta com a regra querendo ligado.
Todas as linhas de hoje ficam com 0 / NULL. Os 10 anúncios do ML que hoje recebem 409 ao ligar
viram Não autorizado na 1ª rodada do robô, pelos dados que ele já guarda
(`flex_motor._recusas_guardadas`), não por esta migration.

M-1112:
- tabela nova `flex_tag_desligada` (tag_id PK → produto_cadastros CASCADE, desligada_em,
  desligada_por → users SET NULL): a tag com o Flex desligado no botão Flex. Sem linha = ligada.
  Nasce vazia (todas ligadas, como hoje). Entra no Histórico (gatilho `historico_captura`);
- tabela nova `flex_tag_desligou` (tag_id, integration_id → integrations CASCADE, external_id,
  plataforma, desligado_em): os anúncios que o botão desligou, para ligar de novo exatamente
  estes nas contas que o robô ainda não controla pelo saldo. Escrita da máquina: fora do
  Histórico (historico/sql.EXCLUIDAS);
- `flex_emergencia` ganha `tag_id` (→ produto_cadastros SET NULL, NULL nas linhas de hoje) e
  `acao` ('desligar' | 'ligar', NOT NULL, padrão 'desligar' — as linhas de hoje são desligar);
- o CHECK `ck_flex_log_acao` passa a aceitar 'tag_flex' (a troca de uma tag no botão). Recriado
  com a lista inteira de hoje + a nova: nenhuma linha antiga deixa de valer.

ORDEM: roda ANTES da API e dos workers novos (o model lê as colunas novas em todo select de
`flex_anuncio_estado` e `flex_emergencia`: código novo sem a 0710 = a rodada do Flex falha). O
código de antes não usa nada disto e fica no ar com tudo criado. As colunas com padrão constante
não reescrevem a tabela.

`SET LOCAL lock_timeout`: desiste em 5 s se a rodada do Flex estiver presa numa tabela.

DOWNGRADE: apaga as tabelas e as colunas novas e volta o CHECK (recusa se houver linha de
`flex_log` com 'tag_flex': o CHECK antigo não aceitaria — nada é apagado da trilha sozinho).

Revision ID: 0710_flex_varredura_tags
Revises: 0704_financeiro_contas_origem_id
Create Date: 2026-12-18
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID as PG_UUID

from alembic import op

revision: str = "0710_flex_varredura_tags"
down_revision: str | None = "0704_financeiro_contas_origem_id"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

ESTADO = "flex_anuncio_estado"
COLUNAS_ESTADO = (
    ("recusas", sa.Integer(), False, sa.text("0")),
    ("recusa_desde", sa.DateTime(timezone=True), True, None),
    ("nao_autorizado_em", sa.DateTime(timezone=True), True, None),
    ("desligado_fora_em", sa.DateTime(timezone=True), True, None),
)
DESLIGADA = "flex_tag_desligada"
DESLIGOU = "flex_tag_desligou"
EMERGENCIA = "flex_emergencia"

# As ações da trilha do Flex (models/flex.FLEX_ACOES): as de hoje (0367) e a nova.
_ACOES_ANTES = (
    "decidir",
    "ligar",
    "desligar",
    "pedir_aprovacao",
    "aprovar",
    "emergencia",
    "ler",
    "pedido_sp",
    "pedido_sem_sp",
    "acertar_estoque",
)
_ACOES = (*_ACOES_ANTES, "tag_flex")


def _in(coluna: str, valores: tuple[str, ...]) -> str:
    return f"{coluna} IN ({', '.join(repr(v) for v in valores)})"


def _check_acao(valores: tuple[str, ...]) -> None:
    op.drop_constraint(op.f("ck_flex_log_acao"), "flex_log", type_="check", schema=SCHEMA)
    op.create_check_constraint(
        op.f("ck_flex_log_acao"), "flex_log", _in("acao", valores), schema=SCHEMA
    )


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    for nome, tipo, nulo, padrao in COLUNAS_ESTADO:
        op.add_column(
            ESTADO,
            sa.Column(nome, tipo, nullable=nulo, server_default=padrao),
            schema=SCHEMA,
        )

    op.create_table(
        DESLIGADA,
        sa.Column("tag_id", PG_UUID(as_uuid=True), nullable=False),
        sa.Column(
            "desligada_em",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("desligada_por", PG_UUID(as_uuid=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["tag_id"],
            [f"{SCHEMA}.produto_cadastros.id"],
            name=op.f("fk_flex_tag_desligada_tag_id_produto_cadastros"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["desligada_por"],
            [f"{SCHEMA}.users.id"],
            name=op.f("fk_flex_tag_desligada_desligada_por_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("tag_id", name=op.f("pk_flex_tag_desligada")),
        schema=SCHEMA,
    )
    op.execute(
        "CREATE TRIGGER historico_captura AFTER INSERT OR UPDATE OR DELETE"
        f' ON "{SCHEMA}".{DESLIGADA}'
        " FOR EACH ROW WHEN (coalesce(current_setting('davinci.ator', true), '') <> '')"
        f' EXECUTE FUNCTION "{SCHEMA}".historico_captura()'
    )

    op.create_table(
        DESLIGOU,
        sa.Column("tag_id", PG_UUID(as_uuid=True), nullable=False),
        sa.Column("integration_id", PG_UUID(as_uuid=True), nullable=False),
        sa.Column("external_id", sa.Text(), nullable=False),
        sa.Column("plataforma", sa.Text(), nullable=False),
        sa.Column(
            "desligado_em",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["tag_id"],
            [f"{SCHEMA}.produto_cadastros.id"],
            name=op.f("fk_flex_tag_desligou_tag_id_produto_cadastros"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["integration_id"],
            [f"{SCHEMA}.integrations.id"],
            name=op.f("fk_flex_tag_desligou_integration_id_integrations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "tag_id", "integration_id", "external_id", name=op.f("pk_flex_tag_desligou")
        ),
        schema=SCHEMA,
    )

    op.add_column(
        EMERGENCIA, sa.Column("tag_id", PG_UUID(as_uuid=True), nullable=True), schema=SCHEMA
    )
    op.add_column(
        EMERGENCIA,
        sa.Column("acao", sa.Text(), nullable=False, server_default=sa.text("'desligar'")),
        schema=SCHEMA,
    )
    op.create_foreign_key(
        op.f("fk_flex_emergencia_tag_id_produto_cadastros"),
        EMERGENCIA,
        "produto_cadastros",
        ["tag_id"],
        ["id"],
        source_schema=SCHEMA,
        referent_schema=SCHEMA,
        ondelete="SET NULL",
    )
    op.create_check_constraint(
        op.f("ck_flex_emergencia_acao"),
        EMERGENCIA,
        _in("acao", ("desligar", "ligar")),
        schema=SCHEMA,
    )

    _check_acao(_ACOES)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    # SCHEMA é constante do módulo (o teste troca pelo schema de teste): nada vem de fora.
    consulta = f"SELECT count(*) FROM \"{SCHEMA}\".flex_log WHERE acao = 'tag_flex'"  # noqa: S608
    trilha = op.get_bind().execute(sa.text(consulta)).scalar()
    if trilha:
        raise RuntimeError(
            f"{SCHEMA}.flex_log tem {trilha} linha(s) do botão Flex ('tag_flex'): o CHECK antigo "
            "não as aceita e a trilha não é apagada sozinha. Nada feito."
        )
    _check_acao(_ACOES_ANTES)
    op.drop_constraint(op.f("ck_flex_emergencia_acao"), EMERGENCIA, type_="check", schema=SCHEMA)
    op.drop_constraint(
        op.f("fk_flex_emergencia_tag_id_produto_cadastros"),
        EMERGENCIA,
        type_="foreignkey",
        schema=SCHEMA,
    )
    op.drop_column(EMERGENCIA, "acao", schema=SCHEMA)
    op.drop_column(EMERGENCIA, "tag_id", schema=SCHEMA)
    op.drop_table(DESLIGOU, schema=SCHEMA)
    op.drop_table(DESLIGADA, schema=SCHEMA)
    for nome, *_ in reversed(COLUNAS_ESTADO):
        op.drop_column(ESTADO, nome, schema=SCHEMA)
