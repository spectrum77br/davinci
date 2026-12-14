"""Atendimento servidor, dados novos (M-855 "S", Harry 13/12/2026, Prévia 152)

ESTRUTURA (só cria; nada some):
- marcas: atendimento_redes, atendimento_sites (boolean, false), emails e dominios (text[], vazios).
- redes_sociais_cadastro: simbolo (bytea), simbolo_mime, simbolo_em (o símbolo da rede, M-783).
- atendimento_zap_linhas (NOVA): uma por telefone do Celular — nome (único sem caixa; vazio
  repete), símbolo e o último envio da foto do perfil (M-861).

DADOS (a carga do texto, liberada pelo "publique" do Eduardo de 13/12 21:40):
services/atendimento/carga_1412.executar — flags, listas de e-mails e domínios,
sac@charlotscom.br → sac@charlots.com.br, as linhas e os nomes dos 36 números, o nome_na_barra dos
ligados (só onde vazio) e o símbolo das 6 redes. O valor de antes vai para marcas_bkp_1412,
marca_emails_bkp_1412 e atendimento_zap_numeros_bkp_1412. O log imprime as contagens
antes -> depois. Nada é apagado.

DOWNGRADE: devolve sac_email/marca_emails/nome_na_barra do bkp e tira as colunas e a tabela novas
(as tabelas _bkp_1412 ficam).

ENCADEAMENTO: linear, depois da ponta do main na hora de publicar. Uma ponta só.

Revision ID: 0639_atendimento_dados_novos
Revises: 0632_pricing_tarefas_juridico
Create Date: 2026-12-13
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos desta migration (schema), sem entrada de fora
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0639_atendimento_dados_novos"
down_revision: str | None = "0632_pricing_tarefas_juridico"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"


def upgrade() -> None:
    s = SCHEMA
    op.execute("SET LOCAL lock_timeout = '10s'")
    op.add_column(
        "marcas",
        sa.Column(
            "atendimento_redes", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        schema=s,
    )
    op.add_column(
        "marcas",
        sa.Column(
            "atendimento_sites", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        schema=s,
    )
    op.add_column(
        "marcas",
        sa.Column(
            "emails",
            postgresql.ARRAY(sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::text[]"),
        ),
        schema=s,
    )
    op.add_column(
        "marcas",
        sa.Column(
            "dominios",
            postgresql.ARRAY(sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::text[]"),
        ),
        schema=s,
    )
    op.add_column(
        "redes_sociais_cadastro", sa.Column("simbolo", sa.LargeBinary(), nullable=True), schema=s
    )
    op.add_column(
        "redes_sociais_cadastro", sa.Column("simbolo_mime", sa.String(64), nullable=True), schema=s
    )
    op.add_column(
        "redes_sociais_cadastro",
        sa.Column("simbolo_em", sa.DateTime(timezone=True), nullable=True),
        schema=s,
    )
    op.create_table(
        "atendimento_zap_linhas",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("telefone", sa.String(20), nullable=False, unique=True),
        sa.Column("nome", sa.String(120), nullable=True),
        sa.Column("simbolo", sa.LargeBinary(), nullable=True),
        sa.Column("simbolo_mime", sa.String(64), nullable=True),
        sa.Column("simbolo_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("foto_status", sa.String(16), nullable=True),
        sa.Column("foto_enviada_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("foto_tentativa_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("foto_mensagem", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        schema=s,
    )
    op.create_index(
        "uq_atendimento_zap_linhas_nome",
        "atendimento_zap_linhas",
        [sa.text("lower(nome)")],
        unique=True,
        schema=s,
        postgresql_where=sa.text("nome IS NOT NULL"),
    )

    from app.services.atendimento import carga_1412

    resultado = carga_1412.executar(op.get_bind(), s)
    carga_1412.imprimir(resultado)


def downgrade() -> None:
    s = SCHEMA
    op.execute(
        f"UPDATE {s}.marcas m SET sac_email = b.sac_email FROM {s}.marcas_bkp_1412 b "
        "WHERE b.id = m.id AND m.sac_email IS DISTINCT FROM b.sac_email"
    )
    op.execute(
        f"UPDATE {s}.marca_emails m SET email = b.email FROM {s}.marca_emails_bkp_1412 b "
        "WHERE b.id = m.id AND m.email IS DISTINCT FROM b.email"
    )
    op.execute(
        f"UPDATE {s}.atendimento_zap_numeros n SET nome_na_barra = b.nome_na_barra "
        f"FROM {s}.atendimento_zap_numeros_bkp_1412 b "
        "WHERE b.id = n.id AND n.nome_na_barra IS DISTINCT FROM b.nome_na_barra"
    )
    op.drop_index("uq_atendimento_zap_linhas_nome", table_name="atendimento_zap_linhas", schema=s)
    op.drop_table("atendimento_zap_linhas", schema=s)
    for col in ("simbolo_em", "simbolo_mime", "simbolo"):
        op.drop_column("redes_sociais_cadastro", col, schema=s)
    for col in ("dominios", "emails", "atendimento_sites", "atendimento_redes"):
        op.drop_column("marcas", col, schema=s)
