"""Tabela de Preços › Tarefas: a tarefa passa a guardar um ou mais centros de custo (M-501)

Pedido M-501 do dono (05/12/2026, com a foto da aba Tarefas e a prévia 97): "Coloque a opção de
selecionar os centros de custos. Cada linha poderá ter mais de um centro de custo para selecionar
plataforma e conta." Aqui só o banco: a tabela de ligação e a cópia dos centros de hoje.

ESTRUTURA (só aditiva):
- `pricing_tarefa_centros`: uma linha por tarefa × centro. `tarefa_id` (FK pricing_tarefas
  CASCADE: apagar a tarefa apaga os centros dela) e `segment_id` (FK segments RESTRICT, como
  `pricing_tarefas.segment_id`); o par é a chave (não repete). Índice por `segment_id` (a lista
  `?dept=` procura as tarefas de um centro, e o RESTRICT de apagar um segmento não varre a
  tabela).
- DADOS: cada tarefa de hoje ganha UMA linha, com o `segment_id` dela (na produção, 05/12/2026:
  9 tarefas — 8 Celular e 1 Eletro). Nenhuma coluna de tabela existente muda:
  `pricing_tarefas.segment_id` fica NOT NULL e passa a ser gravado pelo código com o primeiro
  centro da lista (A–Z pelo nome), só para compatibilidade.

A equipe aplica esta migration ANTES de publicar o código novo: o código novo lê e grava a
tabela. Com a tabela e o código de antes, nada muda — só a tarefa criada pelo código de antes
depois da migration fica sem linha aqui, e o código novo a lê com o `segment_id` dela como
centro único (`services/precos_tarefas.centros_das_tarefas`).

`SET LOCAL lock_timeout = '5s'` como na 0554: a FK nova trava por um instante pricing_tarefas
(que o disparo do worker lê com FOR UPDATE a cada 5 min) e segments; se algo segurar por mais
de 5 s, a migration desiste e é só rodar de novo.

DOWNGRADE: apaga a tabela; `pricing_tarefas` fica como está (`segment_id` e `conta_ids` não
mudam). A tarefa com mais de um centro passa a valer só com o `segment_id` (o primeiro A–Z).
Subir de novo NÃO devolve os outros centros (revisão da M-501, 05/12/2026): o upgrade só copia
o `segment_id`. As contas dos outros centros continuam gravadas no `conta_ids`, mas a tela e a
cobrança não as mostram (`contas_da_tarefa` só olha as contas dos centros da tarefa) até alguém
marcar aquele centro de novo na tarefa — aí elas voltam sem precisar escolher de novo. Quem for
desfazer a 0573 na produção anota antes os centros das tarefas que têm mais de um
(`SELECT tarefa_id, segment_id FROM davinci.pricing_tarefa_centros`).

ENCADEAMENTO: a 0573 vem depois da 0569 (a ponta do main em 05/12/2026). A M-498/499 (ramo
feat/m498-499) traz a 0571 e a 0572, e a 0571 também vem depois da 0569: os dois ramos juntos
no main dão duas pontas, e o `alembic upgrade head` do deploy recusa. Quem publicar por último
troca o `down_revision` da primeira migration dele para a ponta que já estiver no main (aqui:
"0572_segmento_sem_condicao_especial", se a M-498/499 entrar antes) — só essa linha e o
"Revises" abaixo. O teste (`tests/test_precos_tarefas_centros_migration.py`) não fixa a mãe:
exige uma ponta só, com a 0573 nela, e diz o nome da migration irmã quando aparecem duas.

Revision ID: 0573_pricing_tarefa_centros
Revises: 0569_prioridade_dv
Create Date: 2026-12-05
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos desta migration (schema), sem entrada de fora
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0573_pricing_tarefa_centros"
down_revision: str | None = "0569_prioridade_dv"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "pricing_tarefa_centros"
TAREFAS = "pricing_tarefas"


def _fk(coluna: str, alvo: str, ondelete: str) -> sa.ForeignKeyConstraint:
    # Nome final (`op.f`), o mesmo que a convenção fk_<tabela>_<coluna>_<alvo> dá ao modelo.
    return sa.ForeignKeyConstraint(
        [coluna],
        [f"{SCHEMA}.{alvo}.id"],
        name=op.f(f"fk_{TABELA}_{coluna}_{alvo}"),
        ondelete=ondelete,
    )


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        TABELA,
        sa.Column("tarefa_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("segment_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.PrimaryKeyConstraint("tarefa_id", "segment_id", name=op.f(f"pk_{TABELA}")),
        _fk("tarefa_id", TAREFAS, "CASCADE"),
        _fk("segment_id", "segments", "RESTRICT"),
        schema=SCHEMA,
    )
    op.create_index(f"ix_{TABELA}_segment_id", TABELA, ["segment_id"], schema=SCHEMA)
    copiadas = (
        op.get_bind()
        .execute(
            sa.text(
                f'INSERT INTO "{SCHEMA}".{TABELA} (tarefa_id, segment_id) '
                f'SELECT id, segment_id FROM "{SCHEMA}".{TAREFAS} '
                "ON CONFLICT DO NOTHING"
            )
        )
        .rowcount
    )
    print(f"[0573] {copiadas} tarefa(s) com o centro de custo copiado")  # noqa: T201


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    op.drop_index(f"ix_{TABELA}_segment_id", table_name=TABELA, schema=SCHEMA)
    op.drop_table(TABELA, schema=SCHEMA)
