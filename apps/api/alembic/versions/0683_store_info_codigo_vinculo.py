"""Contas: código de vínculo próprio de cada conta (M-1005, Prévia 177, Fase 1, item 1)

17/12/2026. O dono aprovou ("Sim, pode seguir"): toda conta de Cadastros › Contas ganha um código
de vínculo, para o pedido achar a conta quando o DaVinci passar a criar os pedidos.

ESTRUTURA (só aditiva), em `store_info` (models/pricing.StoreInfo):
- sequência `store_info_codigo_vinculo_seq` (bigint), de 800000000000001 a 800999999999999, SEM
  volta (NO CYCLE): os códigos de loja do Bling têm 9 dígitos, nada colide. Um número dado nunca é
  dado de novo (a sequência não devolve número, nem de uma inserção desfeita).
- coluna `codigo_vinculo` (bigint, NOT NULL, única `uq_store_info_codigo_vinculo`), com o padrão
  na sequência: TODA conta, antiga ou nova, tem um. As de hoje ganham o número na própria
  `ADD COLUMN` (o Postgres reescreve a tabela e preenche linha a linha): sem UPDATE, então o
  `trg_store_info_updated_at` não roda e o `updated_at` de nenhuma conta muda; o gatilho do
  Histórico também não.
- `bling_store_id` NÃO é tocado. Ninguém grava o número em `store_info.bling_store_id` nem em
  `stores.bling_store_id` nesta fase (essa cópia é do dia da troca, atrás da chave).
- Nenhum schema de resposta ou PATCH tem a coluna: a tela não muda. Só a cópia do ERP lê
  (`erp_local/reference.sql`, "contas_cadastro").

ORDEM: roda ANTES da API nova. O model lê a coluna em todo select(StoreInfo): API nova sem a 0683 =
500 em toda tela que lê contas. O código de antes não usa a coluna e fica no ar com ela criada (a
inserção de conta da API velha ganha o número pelo padrão). O ERP que lê a cópia nova
(reference.sql com `codigo_vinculo`) antes da 0683 só falha a leitura e guarda a cópia anterior.
Pelo publicar_frente.sh, COM_MIGRACAO=1.

CADEIA (18/12/2026): nasceu em cima da 0682; a fila M-1033..M-1092 publicou 0687 → 0698 → 0693 →
… → 0697 antes. Agora vem logo depois da 0697 (0697 → 0683 → 0684 → 0685 → 0688), uma cabeça só.
O número fica (não repete nenhum dos que estão no banco).

`SET LOCAL lock_timeout`: a `ADD COLUMN` com padrão volátil reescreve `store_info` (~70 linhas,
milissegundos) com a trava exclusiva; desiste em 5 s se algo estiver preso na tabela.

DOWNGRADE: apaga a restrição e a coluna; a SEQUÊNCIA FICA, de propósito: subir de novo continua de
onde parou, e nenhum número volta a ser dado (a subida usa `CREATE SEQUENCE IF NOT EXISTS`).

Revision ID: 0683_store_info_codigo_vinculo
Revises: 0697_devolucao_sem_troca_sku
Create Date: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0683_store_info_codigo_vinculo"
down_revision: str | None = "0697_devolucao_sem_troca_sku"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "store_info"
COLUNA = "codigo_vinculo"
SEQUENCIA = "store_info_codigo_vinculo_seq"
UNICA = "uq_store_info_codigo_vinculo"
PRIMEIRO = 800000000000001
ULTIMO = 800999999999999


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(
        f'CREATE SEQUENCE IF NOT EXISTS "{SCHEMA}".{SEQUENCIA} AS bigint '
        f"START WITH {PRIMEIRO} MINVALUE {PRIMEIRO} MAXVALUE {ULTIMO} NO CYCLE"
    )
    op.add_column(
        TABELA,
        sa.Column(
            COLUNA,
            sa.BigInteger(),
            server_default=sa.text(f"nextval('\"{SCHEMA}\".{SEQUENCIA}'::regclass)"),
            nullable=False,
        ),
        schema=SCHEMA,
    )
    op.create_unique_constraint(UNICA, TABELA, [COLUNA], schema=SCHEMA)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.drop_constraint(UNICA, TABELA, type_="unique", schema=SCHEMA)
    op.drop_column(TABELA, COLUNA, schema=SCHEMA)
