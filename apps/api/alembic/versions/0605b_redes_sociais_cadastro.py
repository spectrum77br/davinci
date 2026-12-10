"""Cadastros › Marketing › Redes sociais: a tabela do cadastro das redes (M-720, 10/12/2026)

Pedido do dono (Prévia 133): "crie um cadastro redes sociais (instagram, facebook, x (twitter),
tiktok, youtube, shopee video)". As colunas de rede da "Marcas x redes sociais" (a antiga aba Redes
sociais, M-719) passam a seguir este cadastro.

ESTRUTURA (só aditiva, uma tabela nova):
- `redes_sociais_cadastro`: uma rede.
  - `codigo`: a chave estável que `redes_sociais.plataforma` guarda; nunca muda (renomear troca
    só o nome). Minúsculas, números e "_", até 32 (o tamanho de `redes_sociais.plataforma`).
  - `nome`: o que a tela mostra; `ordem`: a ordem das colunas; `ativo`: excluir só desliga.
  - `created_at`/`updated_at` (TimestampMixin).

DADOS: a tabela nasce com as 6 redes de hoje, na ordem das colunas de hoje e com os nomes da tela
(apps/web/lib/redesSociais.ts): Instagram, Facebook, X (Twitter), TikTok, YouTube, Shopee Vídeo
(códigos = enums.RedeSocialPlataforma). NADA muda em `redes_sociais` (24 contas na produção em
10/12/2026, 10 tokens, 9 com publicação automática): nenhum UPDATE nem DELETE lá. O Histórico põe
o gatilho na tabela nova (cadastro de pessoa).

O código de antes roda igual com a tabela (não a lê). O código novo, sem as linhas (banco sem
esta migration), usa a mesma lista das 6 (services/redes_sociais_cadastro.REDES_PADRAO).

DOWNGRADE: apaga a tabela (as contas das marcas ficam; a grade volta às 6 colunas fixas).

ENCADEAMENTO: vem depois da 0605_pricing_tarefas_marketing (do mesmo pacote). Se outra migration
entrar antes, quem publicar por último troca o `down_revision` (só essa linha e o "Revises").

Revision ID: 0605b_redes_sociais_cadastro
Revises: 0605_pricing_tarefas_marketing
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0605b_redes_sociais_cadastro"
down_revision: str | None = "0605_pricing_tarefas_marketing"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
TABELA = "redes_sociais_cadastro"

# As 6 de hoje (código, nome), na ordem das colunas. Igual a REDES_PADRAO do service (o teste
# confere); copiada aqui para a migration não depender do código do app.
REDES: tuple[tuple[str, str], ...] = (
    ("instagram", "Instagram"),
    ("facebook", "Facebook"),
    ("twitter", "X (Twitter)"),
    ("tiktok", "TikTok"),
    ("youtube", "YouTube"),
    ("shopee", "Shopee Vídeo"),
)


def upgrade() -> None:
    tabela = op.create_table(
        TABELA,
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("codigo", sa.String(length=32), nullable=False),
        sa.Column("nome", sa.Text(), nullable=False),
        sa.Column("ordem", sa.Integer(), nullable=False),
        sa.Column("ativo", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "codigo ~ '^[a-z0-9_]{1,32}$'", name=op.f("ck_redes_sociais_cadastro_codigo_formato")
        ),
        sa.CheckConstraint(
            "length(btrim(nome)) > 0", name=op.f("ck_redes_sociais_cadastro_nome_preenchido")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_redes_sociais_cadastro")),
        sa.UniqueConstraint("codigo", name=op.f("uq_redes_sociais_cadastro_codigo")),
        schema=SCHEMA,
    )
    op.bulk_insert(
        tabela,
        [
            {"codigo": codigo, "nome": nome, "ordem": ordem}
            for ordem, (codigo, nome) in enumerate(REDES, start=1)
        ],
    )


def downgrade() -> None:
    op.drop_table(TABELA, schema=SCHEMA)
