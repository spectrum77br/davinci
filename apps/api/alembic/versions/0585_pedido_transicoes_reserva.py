"""Cadastros › Pedidos transições: Lançar contas, Retornar reserva e Lançar reserva (M-543)

Pedido do dono (06/12/2026, foto aprovada): "Divida a coluna reserva em duas. Retornar reserva.
Lançar reserva. Faça o checkbox igual estornar estoque e lançar estoque." e "Crie uma coluna
'Lançar contas', após estornar contas.". As três são caixinhas do quadro `pedido_transicoes`
(0532), iguais às de Estornar estoque e Lançar estoque.

ESTRUTURA (só aditiva): três colunas novas em `pedido_transicoes`, todas BOOLEAN NOT NULL DEFAULT
false — `lancar_contas` (ainda sem efeito; a Conciliação vai usar), `retornar_reserva` (a troca
tira a reserva de estoque do pedido) e `lancar_reserva` (a troca faz o pedido reservar). Quem as
lê é a regra do Reservado (M-544) e a cópia em `pedido_situacao_historico.acoes_previstas`.
Nenhuma linha muda de valor aqui: todas ficam com as três vazias (o DEFAULT). O ADD COLUMN com
DEFAULT constante não reescreve a tabela (só o catálogo; 38 linhas de qualquer jeito).

Histórico: a tabela já tem o gatilho (0532), que grava a linha inteira (`to_jsonb`), sem lista de
colunas: as três entram sozinhas. Os rótulos ficam em `historico/nomes.CAMPOS`.

DADO: nada aqui. A carga inicial (o que a coluna Reserva da M-541 mostra hoje) é do script
scripts/pedido_transicoes_reserva_carga_m543.py, com simulação, --gravar e --desfazer.

A equipe aplica esta migration ANTES de publicar o código novo (o model passa a pedir as três
colunas em todo SELECT do quadro, inclusive na gravação do histórico de situação de cada troca).
O código de hoje roda igual com ela (as colunas têm DEFAULT).

`SET LOCAL lock_timeout = '5s'` como as outras: o ALTER pega um lock curto na tabela; se não pegar
a vez em 5 s, é só rodar de novo.

DOWNGRADE: apaga as três colunas (o que estiver marcado nelas se perde; as outras caixinhas, o
Status e as linhas ficam como estão).

ENCADEAMENTO: vem depois da 0581 (a ponta do main em 06/12/2026). Se outra migration entrar antes,
quem publicar por último troca o `down_revision` (só essa linha e o "Revises" abaixo). Já se sabe
de uma: o ramo feat/m537-migration (esperando OK do dono) tem 0582_segments_sem_min_margin →
0583 → 0584_segmento_sem_condicao_especial, também depois da 0581. Quem entrar por último
reencadeia (esta passa a vir depois da 0584_segmento_sem_condicao_especial, ou a 0582 passa a vir
depois desta), ajusta a tupla esperada no teste da ponta (test_pedido_transicoes_reserva_m543 ou o
da 0582) e confere `alembic heads` com UMA ponta só antes do deploy.

Revision ID: 0585_pedido_transicoes_reserva
Revises: 0581_origem_fiscal
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0585_pedido_transicoes_reserva"
down_revision: str | None = "0581_origem_fiscal"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "pedido_transicoes"
# FIXOS (não importam o modelo vivo; o teste confere que batem com models/pedido_situacao), na
# ordem da tela: Lançar contas (depois de Estornar contas), Retornar reserva e Lançar reserva
# (depois de Lançar estoque).
COLUNAS = ("lancar_contas", "retornar_reserva", "lancar_reserva")


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    for coluna in COLUNAS:
        op.add_column(
            TABELA,
            sa.Column(coluna, sa.Boolean(), nullable=False, server_default=sa.false()),
            schema=SCHEMA,
        )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    for coluna in reversed(COLUNAS):
        op.drop_column(TABELA, coluna, schema=SCHEMA)
