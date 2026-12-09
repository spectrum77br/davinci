"""Celulares de prontidão: a tabela dos celulares da tela Admin › Celulares (09/12/2026)

Pedido do dono (09/12/2026, plano em relatorios/celulares_prontidao/plano.md): de qualquer lugar,
o admin abre pelo DaVinci a tela do celular da empresa que fica na casa do titular (droidVNC-NG no
celular + túnel SSH até o servidor), liga o IP da loja, entra no Mercado Livre e clica em
"Encerrar" antes da facial. Só o dono e os admins de CELULARES_USUARIOS abrem.

ESTRUTURA (só aditiva, uma tabela nova):
- `celulares`: um celular. O `id` (1 a 999, identidade, nunca reaproveitado) decide as portas do
  túnel: 15900+id (tela) e 16900+id (controle). Celular que sai é desativado (`ativo`), não
  apagado, para a porta dele nunca ir para outro aparelho.
  - `chave_publica`: a chave SSH do celular ("ssh-ed25519 AAAA…", única). A api escreve o
    authorized_keys do túnel a partir daqui (só os ativos com chave).
  - `senha_vnc_enc`: a senha da tela, cifrada (security/cipher); o Histórico mascara. A chave de
    acesso do droidVNC-NG fica só no celular (o DaVinci não a usa, então não guarda).
  - `ultimo_sinal_em`: a última vez que o controle do celular respondeu.
  - `alerta_liberado_em`: a vigia do túnel avisa quando a chave do celular aparece em dois
    lugares (cópia da chave) e o Abrir fica bloqueado; quem conferiu libera (com o segundo
    código) e os avisos até esta hora deixam de valer.
- Sem FK para `users` de propósito: quem abriu e quem mudou fica no Histórico.

DADOS: nada muda. A tabela nasce vazia; cada celular entra pela tela. O Histórico põe o gatilho
nela (cadastro e edição são de pessoa).

O código de antes roda igual com a tabela (não a lê).

DOWNGRADE: apaga a tabela (com ela, o authorized_keys perde as linhas na próxima gravação).

ENCADEAMENTO: vem depois da 0596_financeiro_estoque_flex (a ponta do main em 09/12/2026, que junta
a 0594_financeiro_estoque_grupos e a 0595_flex_robo_nao_mexe). Se outra migration entrar antes,
quem publicar por último troca o `down_revision` (só essa linha e o "Revises" abaixo).

Revision ID: 0597_celulares
Revises: 0596_financeiro_estoque_flex
Create Date: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0597_celulares"
down_revision: str | None = "0596_financeiro_estoque_flex"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
TABELA = "celulares"


def upgrade() -> None:
    op.create_table(
        TABELA,
        sa.Column("id", sa.Integer(), sa.Identity(start=1), nullable=False),
        sa.Column("nome", sa.Text(), nullable=False),
        sa.Column("titular", sa.Text(), nullable=False),
        sa.Column("lojas", sa.Text(), nullable=True),
        sa.Column("observacao", sa.Text(), nullable=True),
        sa.Column("chave_publica", sa.Text(), nullable=True),
        sa.Column("senha_vnc_enc", sa.LargeBinary(), nullable=True),
        sa.Column("ativo", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("ultimo_sinal_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("alerta_liberado_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "criado_em", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "atualizado_em",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("id BETWEEN 1 AND 999", name=op.f("ck_celulares_id_faixa")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_celulares")),
        sa.UniqueConstraint("nome", name=op.f("uq_celulares_nome")),
        sa.UniqueConstraint("chave_publica", name=op.f("uq_celulares_chave_publica")),
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.drop_table(TABELA, schema=SCHEMA)
