"""conciliacao_rateio — despesa sem pedido rateada entre pedidos (tarefa 14)

Aprovado pelo dono em 19/11/2026 ("pode construir no localhost", lista de 14 pontos).
A despesa sem pedido da Conciliação (Product Ads do ML pela fatura, Ads da Amazon,
ajustes) só aparecia somada no quadro "Cobranças da plataforma sem pedido". Agora pode
ser rateada entre os pedidos da MESMA loja; a parte de cada pedido desconta só do
Sobrou e da margem, como o ICMS DIFAL (0463) — fora do recebido e da situação.

* `conciliacao_rateios`: o cabeçalho (loja, valor, critério, período/filtro só como
  registro, quem fez; desfazer preenche `desfeito_*`). Nunca se apaga.
* `conciliacao_rateio_origens`: as linhas de despesa. A ligação é `movimento_id`
  (FK SET NULL — nunca CASCADE, que sumiria com o rateio calado, nem RESTRICT, que
  derrubaria a rodada do robô que apaga a linha duplicada); o resto é foto. Índice
  ÚNICO PARCIAL: uma linha num rateio ativo só.
* `conciliacao_rateio_partes`: a parte de cada pedido (loja + nº do Bling; `pedido_id`
  SET NULL só ajuda o join).
* `conciliacao_pedidos.rateio`: a soma das partes ativas, recalculada em toda rodada.
  NULL = nenhuma; não há dado a migrar.

As três tabelas ficam fora do Histórico (`historico/sql.EXCLUIDAS`): a trilha é a
própria tabela. DOWNGRADE: primeiro devolve as linhas "rateado" de
`conciliacao_movimentos` à classificação e ao quem/quando de antes (o que o "Desfazer"
faz; reabre o dia fechado da linha do extrato que volta sem dono) — senão o código
antigo não reconhecia "rateado" e a despesa sumia do Resumo; devolve a parte ao Sobrou
e à margem do pedido (a rodada antiga não recalcula quem saiu da loja: a despesa
ficaria descontada nele e de volta nas Cobranças); depois apaga as tabelas e a coluna.

Revision ID: 0534_conciliacao_rateio
Revises: 0533_produto_ean
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0534_conciliacao_rateio"
down_revision: str | None = "0533_produto_ean"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
# FIXO (não importa a constante viva do model): models/conciliacao.CRITERIOS_RATEIO
CRITERIOS = ("iguais", "proporcional", "digitado")
TABELAS = ("conciliacao_rateios", "conciliacao_rateio_origens", "conciliacao_rateio_partes")
# FIXO (não importa a constante viva): models/conciliacao.ORIGENS_EXTRATO — as linhas que
# fazem parte de um dia (a fatura do ML, não)
ORIGENS_EXTRATO = (
    "mp_extrato",
    "shopee_carteira",
    "tiktok_extrato",
    "amazon_transacoes",
    "temu_extrato",
)


def _in(coluna: str, valores: tuple[str, ...]) -> str:
    return f"{coluna} IN ({', '.join(repr(v) for v in valores)})"


def _id() -> sa.Column:
    return sa.Column(
        "id",
        postgresql.UUID(as_uuid=True),
        server_default=sa.text("gen_random_uuid()"),
        nullable=False,
    )


def upgrade() -> None:
    # ADD COLUMN sem default em conciliacao_pedidos (só catálogo) + tabelas novas; o
    # limite vale para as FKs em integrations, movimentos e pedidos.
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(
        "conciliacao_pedidos",
        sa.Column("rateio", sa.Numeric(14, 2), nullable=True),
        schema=SCHEMA,
    )
    op.create_table(
        "conciliacao_rateios",
        _id(),
        sa.Column("integration_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("valor_total", sa.Numeric(14, 2), nullable=False),
        sa.Column("criterio", sa.String(20), nullable=False),
        sa.Column("periodo_de", sa.Date(), nullable=True),
        sa.Column("periodo_ate", sa.Date(), nullable=True),
        sa.Column("filtro", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("descricao", sa.String(200), nullable=True),
        sa.Column("criado_por", sa.String(120), nullable=False),
        sa.Column(
            "criado_em", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("desfeito_por", sa.String(120), nullable=True),
        sa.Column("desfeito_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("desfeito_motivo", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_conciliacao_rateios")),
        sa.ForeignKeyConstraint(
            ["integration_id"],
            [f"{SCHEMA}.integrations.id"],
            name=op.f("fk_conciliacao_rateios_integration_id_integrations"),
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "valor_total > 0", name=op.f("ck_conciliacao_rateios_valor_total_positivo")
        ),
        sa.CheckConstraint(
            _in("criterio", CRITERIOS), name=op.f("ck_conciliacao_rateios_criterio")
        ),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_conciliacao_rateios_loja_criado",
        "conciliacao_rateios",
        ["integration_id", "criado_em"],
        schema=SCHEMA,
    )
    op.create_table(
        "conciliacao_rateio_origens",
        _id(),
        sa.Column("rateio_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("integration_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("movimento_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("origem", sa.String(20), nullable=True),
        sa.Column("id_externo", sa.String(80), nullable=True),
        sa.Column("data", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tipo", sa.String(40), nullable=True),
        sa.Column("descricao_linha", sa.Text(), nullable=True),
        sa.Column("valor", sa.Numeric(14, 2), nullable=False),
        sa.Column("classificacao_anterior", sa.String(40), nullable=True),
        sa.Column("vinculado_por_anterior", sa.String(120), nullable=True),
        sa.Column("vinculado_em_anterior", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ativa", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_conciliacao_rateio_origens")),
        sa.ForeignKeyConstraint(
            ["rateio_id"],
            [f"{SCHEMA}.conciliacao_rateios.id"],
            name=op.f("fk_conciliacao_rateio_origens_rateio_id_conciliacao_rateios"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["movimento_id"],
            [f"{SCHEMA}.conciliacao_movimentos.id"],
            name=op.f("fk_conciliacao_rateio_origens_movimento_id_conciliacao_movimentos"),
            ondelete="SET NULL",
        ),
        schema=SCHEMA,
    )
    op.create_index(
        "uq_conciliacao_rateio_origens_movimento_ativa",
        "conciliacao_rateio_origens",
        ["movimento_id"],
        unique=True,
        postgresql_where=sa.text("ativa AND movimento_id IS NOT NULL"),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_conciliacao_rateio_origens_rateio",
        "conciliacao_rateio_origens",
        ["rateio_id"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_conciliacao_rateio_origens_loja_ativa",
        "conciliacao_rateio_origens",
        ["integration_id"],
        postgresql_where=sa.text("ativa"),
        schema=SCHEMA,
    )
    op.create_table(
        "conciliacao_rateio_partes",
        _id(),
        sa.Column("rateio_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("integration_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("pedido_bling", sa.String(20), nullable=False),
        sa.Column("pedido_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("base", sa.Numeric(14, 2), nullable=True),
        sa.Column("valor", sa.Numeric(14, 2), nullable=False),
        sa.Column("ativa", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_conciliacao_rateio_partes")),
        sa.ForeignKeyConstraint(
            ["rateio_id"],
            [f"{SCHEMA}.conciliacao_rateios.id"],
            name=op.f("fk_conciliacao_rateio_partes_rateio_id_conciliacao_rateios"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["pedido_id"],
            [f"{SCHEMA}.conciliacao_pedidos.id"],
            name=op.f("fk_conciliacao_rateio_partes_pedido_id_conciliacao_pedidos"),
            ondelete="SET NULL",
        ),
        sa.CheckConstraint("valor > 0", name=op.f("ck_conciliacao_rateio_partes_valor_positivo")),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_conciliacao_rateio_partes_pedido_ativa",
        "conciliacao_rateio_partes",
        ["integration_id", "pedido_bling"],
        postgresql_where=sa.text("ativa"),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_conciliacao_rateio_partes_rateio",
        "conciliacao_rateio_partes",
        ["rateio_id"],
        schema=SCHEMA,
    )
    # Tabelas novas nunca analisadas: o recálculo junta as partes em toda rodada
    for tabela in TABELAS:
        op.execute(f"ANALYZE {SCHEMA}.{tabela}")


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    # 1. A linha rateada volta como estava (o "Desfazer"): classificação e quem/quando
    # da origem ativa (no máximo uma por linha: índice único parcial). A do extrato que
    # volta SEM dono num dia fechado reabre o dia, como o robô faz.
    op.execute(
        f"""
        WITH volta AS (
          UPDATE {SCHEMA}.conciliacao_movimentos m
             SET classificacao = o.classificacao_anterior,
                 vinculado_por = o.vinculado_por_anterior,
                 vinculado_em = o.vinculado_em_anterior
            FROM {SCHEMA}.conciliacao_rateio_origens o
           WHERE o.ativa AND o.movimento_id = m.id AND m.classificacao = 'rateado'
          RETURNING m.integration_id, m.data, m.origem, m.pedido_bling, m.classificacao
        )
        UPDATE {SCHEMA}.conciliacao_dias d
           SET fechado_em = NULL, fechado_por = NULL, fechado_motivo = NULL,
               reaberto_em = now(), reaberto_por = 'robô',
               reaberto_motivo = 'downgrade da 0534: linha rateada volta sem dono'
          FROM volta v
         WHERE v.classificacao IS NULL
           AND coalesce(v.pedido_bling, '') = ''
           AND {_in("v.origem", ORIGENS_EXTRATO)}
           AND d.integration_id = v.integration_id
           AND d.dia = (v.data AT TIME ZONE 'America/Sao_Paulo')::date
           AND d.fechado_em IS NOT NULL
        """  # noqa: S608 — SCHEMA é a constante do módulo
    )
    # 2. O que ficou "rateado" sem origem ativa (estado inconsistente): o Product Ads da
    # fatura volta a "publicidade" (o que o robô da fatura grava — sem classificação ele
    # também sumia das Cobranças); o resto volta sem dono
    op.execute(
        f"UPDATE {SCHEMA}.conciliacao_movimentos"  # noqa: S608
        " SET classificacao = CASE WHEN tipo = 'fatura_publicidade' THEN 'publicidade' END"
        " WHERE classificacao = 'rateado'"
    )
    # 3. A parte volta ao Sobrou e à margem do pedido (a conta do sobrou_com_rateio_novo
    # com rateio novo = 0; a rodada sempre grava sobrou e rateio juntos). Sem isso o pedido
    # que a rodada antiga não recalcula — saiu da loja, loja desativada — ficava com a parte
    # descontada para sempre, e a despesa, de volta às Cobranças, contava duas vezes.
    # Margem: nula no cancelado e sem custo; o teto do Numeric(10,4) (MARGEM_MAXIMA) evita
    # o "numeric field overflow" que derrubaria o downgrade inteiro (custo de centavos).
    op.execute(
        f"""
        UPDATE {SCHEMA}.conciliacao_pedidos
           SET sobrou = sobrou + rateio,
               margem = CASE WHEN situacao <> 'cancelado' AND custo > 0
                              AND abs(round((sobrou + rateio) / custo, 4)) < 999999
                             THEN round((sobrou + rateio) / custo, 4) END
         WHERE rateio IS NOT NULL AND sobrou IS NOT NULL
        """  # noqa: S608 — SCHEMA é a constante do módulo
    )
    op.drop_table("conciliacao_rateio_partes", schema=SCHEMA)
    op.drop_table("conciliacao_rateio_origens", schema=SCHEMA)
    op.drop_table("conciliacao_rateios", schema=SCHEMA)
    op.drop_column("conciliacao_pedidos", "rateio", schema=SCHEMA)
