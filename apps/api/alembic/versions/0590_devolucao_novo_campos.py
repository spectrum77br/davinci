"""Devolução › Criar novo: as respostas da pessoa para os campos do código novo (M-596)

Pedido M-596 do dono (07/12/2026, Prévia 110 aprovada): o código z que a Devolução cria só nasce
com os 11 campos obrigatórios (Nome, Cor, Formato, Código, Centro de custo, Categoria, Categoria de
venda, Condição, Custo, NCM e DUIMP padrão). O que o produto original não tem a pessoa preenche na
janela "Criar novo" (Nome, Cor, Centro de custo, Categoria, Custo, NCM e DUIMP padrão).

ESTRUTURA (só aditiva): a coluna `devolutions.estoque_novo_campos` JSONB NULL, com as respostas da
pessoa, já limpas (services/devolucao_produto_novo.limpar_respostas), por exemplo
    {"cor_id": "…", "ncm": "42021210", "custo": 100.0}
A criação pode acontecer depois do pedido da pessoa: o worker tenta de novo sozinho quando o Bling
recusa por excesso de chamadas, e a pessoa usa "Tentar de novo". Sem a coluna, a nova tentativa
perderia o que a pessoa respondeu. A tabela `devolutions` não tinha coluna JSON; guardar no Redis
perderia as respostas numa queda dele. NULL = a pessoa não respondeu nada (tudo vem do original).
O ADD COLUMN sem DEFAULT é só metadado no Postgres (nada é reescrito).

Com a coluna e o código de antes, nada muda (o código de antes não lê a coluna).

`SET LOCAL lock_timeout = '5s'` como na 0587: `devolutions` é lida a toda hora (painel, worker do
estoque); se algo segurar a tabela por mais de 5 s, a migration desiste sem mudar nada e é só rodar
de novo.

DOWNGRADE: apaga a coluna (as respostas guardadas se perdem; as devoluções continuam).

ENCADEAMENTO: vem depois da 0589_brinde_3h_lembrete_desligado (a ponta única do main em
07/12/2026, origin/main c5094778a, que já tem a 0588_flex_pedido_anuncios e a 0589 do brinde).
07/12/2026 (M-596): nasceu como 0588, depois da 0587; renumerada para 0590 porque o main ganhou a
0588 do Flex e a 0589 do brinde (com a 0588 aqui, o `alembic upgrade head` teria duas pontas). Se
outra 0590 chegar antes ao main, quem publicar por último reencadeia a sua e confere
`alembic heads` com UMA ponta só antes do deploy.

Revision ID: 0590_devolucao_novo_campos
Revises: 0589_brinde_3h_lembrete_desligado
Create Date: 2026-12-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0590_devolucao_novo_campos"
down_revision: str | None = "0589_brinde_3h_lembrete_desligado"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "devolutions"
COLUNA = "estoque_novo_campos"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(
        TABELA,
        sa.Column(COLUNA, postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    op.drop_column(TABELA, COLUNA, schema=SCHEMA)
