"""Segmento sem altura, largura, comprimento e peso (M-498)

Pedido M-498 do dono (05/12/2026 16:10, com a foto da aba Segmentos): "O que vai ser excluído é a
tabela cadastro -->segmentos. Me expressei errado. pode excluir essa tabela". Lido como: sai a aba
Segmentos (M-496) e, com ela, o dado que só ela editava e que ninguém usa. A tabela `segments`
fica: é o cadastro de Categoria de venda.

O QUE FAZ, nesta ordem, numa transação só:
(a) trava `segments` (ACCESS EXCLUSIVE: ninguém grava entre a cópia e o DROP) e cria a cópia
    `segments_backup_m498_20261205` com id, parent_id, name, altura, largura, comprimento e peso de
    TODOS os segmentos (com e sem medida). Se a cópia já existir, para e avisa: nunca sobrescreve;
(b) apaga as 4 colunas de `segments` (as da 0149). Nenhuma outra coluna muda, nenhuma linha entra
    ou sai, e `segment_special_dates` não muda.
A cópia fica no banco. O nome tem "backup": o Histórico nunca põe gatilho nela
(historico/sql.EXCLUIDAS).

ORDEM NO AR: primeiro o código da M-498 (modelo Segment e schemas sem os 4 campos), só com ele
rodando esta migration. Na ordem contrária, todo SELECT da linha inteira de `segments` (Tabela de
Preços, Produtos, Categoria de venda…) pede coluna que não existe e dá erro 500. E só depois da
M-496 no ar (sem apps/web/pages/admin/segments.vue).

Esperado na produção (leitura de 05/12/2026 16:18): 27 segmentos, 9 com medidas (Celular
acessórios, regular e robusto; Eletro acessórios e airfryer; Mala Acessórios, frasqueira, mala
bordo e mala despacho). Conferir ANTES e DEPOIS do upgrade:
    SELECT count(*) FROM davinci.segments;                                   -- antes e depois: 27
    SELECT count(*) FROM davinci.segments_backup_m498_20261205;              -- depois: 27
    SELECT count(*) FROM davinci.segments_backup_m498_20261205
     WHERE coalesce(altura, largura, comprimento, peso) IS NOT NULL;         -- depois: 9

`SET LOCAL lock_timeout = '5s'` como na 0552: `segments` é lida a toda hora; se algo a segurar por
mais de 5 s, a migration desiste sem mudar nada (nem a cópia fica) e é só rodar de novo.

DOWNGRADE: recria as 4 colunas (NUMERIC(10,3), vazias, agora no fim da tabela) e devolve os valores
da cópia pelo id. Segmento criado depois do upgrade fica sem medida. A cópia continua no banco
(para subir de novo, ela tem de ser apagada à mão antes, depois de conferida). Sem a cópia, o
downgrade para com erro e nada muda.

Revision ID: 0583_segments_sem_medidas
Revises: 0582_segments_sem_min_margin
Create Date: 2026-12-05
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos desta migration (schema), sem entrada de fora
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0583_segments_sem_medidas"
down_revision: str | None = "0582_segments_sem_min_margin"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "segments"
COPIA = "segments_backup_m498_20261205"
MEDIDAS: tuple[str, ...] = ("altura", "largura", "comprimento", "peso")
_JA_EXISTE = (
    f"M-498: a cópia {COPIA} já existe. Confira e apague à mão antes de rodar esta migration de"
    " novo (ela nunca sobrescreve a cópia)."
)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(f'LOCK TABLE "{SCHEMA}".{TABELA} IN ACCESS EXCLUSIVE MODE')
    op.execute(
        f"""
        DO $$
        BEGIN
          IF to_regclass('"{SCHEMA}".{COPIA}') IS NOT NULL THEN
            RAISE EXCEPTION '{_JA_EXISTE}';
          END IF;
        END $$
        """
    )
    op.execute(
        f'CREATE TABLE "{SCHEMA}".{COPIA} AS'
        f' SELECT id, parent_id, name, {", ".join(MEDIDAS)} FROM "{SCHEMA}".{TABELA}'
    )
    op.execute(
        f'COMMENT ON TABLE "{SCHEMA}".{COPIA} IS'
        " 'M-498 (05/12/2026): altura, largura, comprimento e peso de todos os segmentos antes"
        " de as 4 colunas saírem de segments (migration 0583). O downgrade devolve daqui.'"
    )
    for coluna in MEDIDAS:
        op.drop_column(TABELA, coluna, schema=SCHEMA)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    for coluna in MEDIDAS:
        op.add_column(TABELA, sa.Column(coluna, sa.Numeric(10, 3), nullable=True), schema=SCHEMA)
    op.execute(
        f'UPDATE "{SCHEMA}".{TABELA} AS s SET '
        + ", ".join(f"{c} = c.{c}" for c in MEDIDAS)
        + f' FROM "{SCHEMA}".{COPIA} AS c WHERE c.id = s.id'
    )
