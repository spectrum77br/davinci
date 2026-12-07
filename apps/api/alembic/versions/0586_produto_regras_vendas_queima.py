"""Vendas: a marca "desligado pelo sistema" da queima de estoque (M-549)

Pedido do dono (06/12/2026, aprovado sobre a Prévia 107): "produto da categoria de venda que não
tem exigência para 'obedecer à margem mínima', estiver com estoque disponível 0, deve se desmarcar
dentro da tabela de produtos a flag vendas [...] a transição na tabela de vendas é sempre
temporária." A regra (services/vendas_queima, a cada 5 min no worker, logo antes do acerto das
linhas da M-526) desliga o Vendas e, quando volta peça, religa — mas SÓ o que ela mesma desligou.

ESTRUTURA (só aditiva):
- `produto_regras.vendas_desligado_pelo_sistema_em` TIMESTAMPTZ, vazia pode, sem DEFAULT: quando a
  regra desligou o Vendas do número. Vazia = não foi o sistema.
- a função e o gatilho `produto_regras_vendas_marca_m549` (BEFORE UPDATE OF vendas): quando o
  Vendas muda e a marca NÃO muda junto (a tela do Produtos 2, um lote, um roteiro, outro robô), a
  marca é apagada — a pessoa decidiu e a regra não religa mais. A regra grava as duas juntas
  (desliga: Não + agora; religa: Sim + vazia), então a marca dela fica.

A CHAVE da regra NÃO mora aqui: é a do .env, como as outras regras dos robôs (VENDAS_QUEIMA_ESTOQUE,
config.vendas_queima_estoque, nasce LIGADA; ANUNCIOS_INATIVOS_APAGAR, NF_EXIGIR_DUIMP…).

DADOS: nenhum. As 2 mil e poucas linhas de `produto_regras` ficam com a marca vazia (ADD COLUMN
anulável sem DEFAULT: só o catálogo, sem reescrever a tabela).

A equipe aplica esta migration ANTES de publicar o código novo (o modelo passa a pedir a coluna em
todo SELECT de `produto_regras`). O código de hoje roda igual com ela (a coluna fica vazia e o
gatilho só apaga uma marca que ninguém grava).

`SET LOCAL lock_timeout = '5s'` como na 0580: a tabela é muito lida e o ALTER em produto_regras já
travou um deploy; se não pegar a vez em 5 s, é só rodar de novo (o alembic em laço).

DOWNGRADE: para e avisa se algum número estiver desligado pelo sistema (a marca se perderia e a
regra não o religaria mais): desligue a chave e religue à mão (ou espere a peça voltar) antes. Sem
marca, tira o gatilho, a função e a coluna.

ENCADEAMENTO: vem depois da 0585 (a ponta do main em 06/12/2026). Se outra migration entrar antes,
quem publicar por último troca o `down_revision` (só essa linha e o "Revises" abaixo) e o teste da
ponta (tests/test_vendas_queima_m549.py).

Revision ID: 0586_produto_regras_vendas_queima
Revises: 0585_pedido_transicoes_reserva
Create Date: 2026-12-06
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos desta migration (schema), sem entrada de fora
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0586_produto_regras_vendas_queima"
down_revision: str | None = "0585_pedido_transicoes_reserva"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "produto_regras"
COLUNA = "vendas_desligado_pelo_sistema_em"
# FIXOS (não importam o modelo vivo; o teste confere que batem com models/produto_regras).
GATILHO = "produto_regras_vendas_marca_m549"


def sql_gatilho(schema: str) -> tuple[str, str]:
    funcao = (
        f'CREATE OR REPLACE FUNCTION "{schema}".{GATILHO}() RETURNS trigger '
        "LANGUAGE plpgsql AS $$ BEGIN "
        "IF NEW.vendas IS DISTINCT FROM OLD.vendas AND NEW.vendas_desligado_pelo_sistema_em "
        "IS NOT DISTINCT FROM OLD.vendas_desligado_pelo_sistema_em THEN "
        "NEW.vendas_desligado_pelo_sistema_em := NULL; END IF; RETURN NEW; END $$"
    )
    gatilho = (
        f"CREATE TRIGGER {GATILHO} BEFORE UPDATE OF vendas "
        f'ON "{schema}".produto_regras FOR EACH ROW '
        f'EXECUTE FUNCTION "{schema}".{GATILHO}()'
    )
    return funcao, gatilho


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(
        TABELA,
        sa.Column(COLUNA, sa.DateTime(timezone=True), nullable=True),
        schema=SCHEMA,
    )
    for comando in sql_gatilho(SCHEMA):
        op.execute(comando)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    marcados = (
        op.get_bind()
        .execute(sa.text(f'SELECT count(*) FROM "{SCHEMA}".{TABELA} WHERE {COLUNA} IS NOT NULL'))
        .scalar_one()
    )
    if marcados:
        raise RuntimeError(
            f"há {marcados} produto(s) com o Vendas desligado pelo sistema (queima de estoque): a "
            "marca se perderia e a regra não os religaria mais. Desligue a chave "
            "VENDAS_QUEIMA_ESTOQUE e religue à mão (ou espere a peça voltar) antes. Nada mudou."
        )
    op.execute(f'DROP TRIGGER IF EXISTS {GATILHO} ON "{SCHEMA}".{TABELA}')
    op.execute(f'DROP FUNCTION IF EXISTS "{SCHEMA}".{GATILHO}()')
    op.drop_column(TABELA, COLUNA, schema=SCHEMA)
