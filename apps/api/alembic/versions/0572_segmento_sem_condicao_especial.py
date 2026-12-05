"""Condição Especial do segmento: cópia e DROP de segment_special_dates (M-499)

Pedido M-499 do dono (05/12/2026 16:10, com a foto da aba Segmentos, que tem a coluna Condição
Especial): "O que vai ser excluído é a tabela cadastro -->segmentos. Me expressei errado. pode
excluir essa tabela". Lido como: a Condição Especial do segmento só se cadastrava na aba Segmentos
(que saiu na M-496); sem a aba, ela deixa de existir. A Condição de venda do produto
(`produto_condicoes_especiais`, tela do Produtos 2) e a tabela `segments` não mudam.

O QUE FAZ, nesta ordem, numa transação só:
(a) trava `segment_special_dates` (ACCESS EXCLUSIVE: ninguém grava entre a cópia e o DROP) e cria
    a cópia `segment_special_dates_backup_m499_20261205` com a tabela inteira (todas as colunas e
    todas as linhas, mesmo se estiver vazia). Se a cópia já existir, para e avisa: nunca
    sobrescreve;
(b) DROP TABLE `segment_special_dates` (sem CASCADE: se algo depender dela, para sem mudar nada).
    Saem junto o índice, os 2 CHECKs, a FK para `segments` e o gatilho do Histórico.
A cópia fica no banco. O nome tem "backup": o Histórico nunca põe gatilho nela
(historico/sql.EXCLUIDAS).

ORDEM NO AR: primeiro o código da M-499 (sem o modelo SegmentSpecialDate, sem as rotas
/special-dates, sem o robô condicao_especial_gc e sem o ramo do segmento na Margem), só com ele
rodando esta migration. Na ordem contrária, GET /api/segments (o modelo antigo carrega
special_dates), a tela Margem, o Excel e os robôs da Margem (a consulta antiga lê a tabela) dão
erro. E só depois da M-496 no ar.

TRAVA DO PEDIDO (antes de publicar QUALQUER parte da M-499; tem de vir sem linha):
    SELECT s.name, count(*) FROM davinci.segment_special_dates sd
      JOIN davinci.segments s ON s.id = sd.segment_id
     WHERE sd.date_end IS NULL OR sd.date_end >= current_date GROUP BY 1;
Esperado na produção (leitura de 05/12/2026 16:18): 227 linhas em 7 categorias, todas com fim
(7 em 06/11/2026 e 220 em 10/11/2026), nenhuma vigente. Conferir ANTES e DEPOIS do upgrade:
    SELECT count(*) FROM davinci.segment_special_dates;                       -- antes: 227
    SELECT count(*) FROM davinci.segment_special_dates_backup_m499_20261205;  -- depois: 227
    SELECT to_regclass('davinci.segment_special_dates');                      -- depois: vazio

`SET LOCAL lock_timeout = '5s'` como na 0571: se algo segurar a tabela (ou `segments`, de onde
sai a FK) por mais de 5 s, a migration desiste sem mudar nada (nem a cópia fica) e é só rodar de
novo.

DOWNGRADE: recria `segment_special_dates` como estava (as mesmas colunas, na mesma ordem, com os
mesmos padrões; chave, FK ON DELETE CASCADE para `segments`, índice e os 2 CHECKs com os mesmos
nomes das migrations 0233/0256/0257) e devolve as linhas da cópia com id e datas de criação.
Linha cujo segmento foi excluído depois do upgrade não volta (no banco de antes, a FK a teria
levado junto). A cópia continua no banco (para subir de novo, ela tem de ser apagada à mão antes,
depois de conferida). Sem a cópia, o downgrade para com erro e nada muda. O gatilho do Histórico
volta sozinho no garantir_gatilhos diário do worker.

Revision ID: 0572_segmento_sem_condicao_especial
Revises: 0571_segments_sem_medidas
Create Date: 2026-12-05
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos desta migration (schema), sem entrada de fora
from collections.abc import Sequence

from alembic import op

revision: str = "0572_segmento_sem_condicao_especial"
down_revision: str | None = "0571_segments_sem_medidas"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "segment_special_dates"
COPIA = "segment_special_dates_backup_m499_20261205"
# As colunas de hoje, na ordem da tabela (0233 + 0256/0257).
COLUNAS: tuple[str, ...] = (
    "id",
    "segment_id",
    "date_start",
    "date_end",
    "min_margin",
    "created_at",
    "updated_at",
    "nome_contem",
    "sku_contem",
)
_JA_EXISTE = (
    f"M-499: a cópia {COPIA} já existe. Confira e apague à mão antes de rodar esta migration de"
    " novo (ela nunca sobrescreve a cópia)."
)
_SEM_COPIA = (
    f"M-499: a cópia {COPIA} não existe; o downgrade não tem de onde devolver as linhas."
    " Nada mudou."
)


def _parar_se(condicao: str, mensagem: str) -> None:
    op.execute(f"DO $$ BEGIN IF {condicao} THEN RAISE EXCEPTION '{mensagem}'; END IF; END $$")


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(f'LOCK TABLE "{SCHEMA}".{TABELA} IN ACCESS EXCLUSIVE MODE')
    _parar_se(f"""to_regclass('"{SCHEMA}".{COPIA}') IS NOT NULL""", _JA_EXISTE)
    op.execute(f'CREATE TABLE "{SCHEMA}".{COPIA} AS TABLE "{SCHEMA}".{TABELA}')
    op.execute(
        f'COMMENT ON TABLE "{SCHEMA}".{COPIA} IS'
        " 'M-499 (05/12/2026): segment_special_dates inteira (a Condição Especial do segmento)"
        " antes do DROP da migration 0572. O downgrade devolve daqui.'"
    )
    op.execute(f'DROP TABLE "{SCHEMA}".{TABELA}')


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    _parar_se(f"""to_regclass('"{SCHEMA}".{COPIA}') IS NULL""", _SEM_COPIA)
    # Os nomes são os que as migrations 0233/0256/0257 deixaram (naming convention do env.py).
    op.execute(
        f"""
        CREATE TABLE "{SCHEMA}".{TABELA} (
            id uuid DEFAULT gen_random_uuid() NOT NULL,
            segment_id uuid NOT NULL,
            date_start date,
            date_end date,
            min_margin numeric(6, 4),
            created_at timestamp with time zone DEFAULT now() NOT NULL,
            updated_at timestamp with time zone DEFAULT now() NOT NULL,
            nome_contem text,
            sku_contem text,
            CONSTRAINT pk_{TABELA} PRIMARY KEY (id),
            CONSTRAINT fk_{TABELA}_segment_id_segments FOREIGN KEY (segment_id)
                REFERENCES "{SCHEMA}".segments (id) ON DELETE CASCADE,
            CONSTRAINT ck_{TABELA}_ck_{TABELA}_condicao
                CHECK (date_start IS NOT NULL OR nome_contem IS NOT NULL
                       OR sku_contem IS NOT NULL),
            CONSTRAINT ck_{TABELA}_ck_{TABELA}_periodo_par
                CHECK ((date_start IS NULL) = (date_end IS NULL))
        )
        """
    )
    op.execute(f'CREATE INDEX ix_{TABELA}_segment_id ON "{SCHEMA}".{TABELA} (segment_id)')
    colunas = ", ".join(COLUNAS)
    op.execute(
        f'INSERT INTO "{SCHEMA}".{TABELA} ({colunas})'
        f' SELECT {colunas} FROM "{SCHEMA}".{COPIA} c'
        f' WHERE EXISTS (SELECT 1 FROM "{SCHEMA}".segments s WHERE s.id = c.segment_id)'
    )
