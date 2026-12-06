"""Cadastros › Origem fiscal e a Origem fiscal do produto (M-532)

Pedido do dono (06/12/2026, Prévia 104): "Crie um campo na tabela de produtos chamado origem fiscal.
Na tabela de cadastro, crie um subitem cadastro, origem fiscal, e crie todas as origens fiscais
conforme foto 1. Depois de criada, pode anexar todas as origens fiscais como 0 nacional".

ESTRUTURA (só aditiva):
- `origens_fiscais`: Código (SMALLINT, a chave, de 0 a 8 — `ck_origens_fiscais_codigo`) e Descrição
  (até 200 letras, com texto — `ck_origens_fiscais_descricao`), já com as 9 origens da SEFAZ (os
  textos exatos do pedido) e com o gatilho do Histórico;
- `produto_regras.origem_fiscal` SMALLINT, vazia pode, FK RESTRICT para `origens_fiscais(codigo)`
  (`fk_produto_regras_origem_fiscal_origens_fiscais`, NOT VALID e validada logo depois, como o CHECK
  da 0580) e o índice `ix_produto_regras_origem_fiscal` (a contagem de uso do cadastro).

DADOS: nenhum produto muda aqui. As linhas que já existem em `produto_regras` ficam com a origem
vazia até a carga da M-532 (scripts/produto_origem_fiscal_carga_m532.py, com simulação, --gravar e
--desfazer), que põe a 0 em todos os produtos e grava a marca `origem_fiscal_m532` em
`produto_regras_cargas` (a tabela da 0580): com ela gravada, o produto sem origem é lido com a 0 (o
produto novo nasce com a 0; services/produto_origem_fiscal). A nota fiscal não lê nada disto.

A equipe aplica esta migration ANTES de publicar o código novo (o modelo passa a pedir a coluna em
todo SELECT de `produto_regras`). O código de hoje roda igual com ela.

`SET LOCAL lock_timeout = '5s'` como na 0580: a tabela é muito lida; se não pegar a vez em 5 s, é só
rodar de novo (o ALTER em produto_regras já travou um deploy: rodar o alembic em laço).

DOWNGRADE: para e avisa se a carga estiver gravada, se algum produto tiver origem gravada ou se o
cadastro não for mais o das 9 origens de fábrica (se perderia). Desfaça antes a carga (--desfazer) e
confira com o dono o resto. Sem nada disso, tira o índice, o FK, a coluna e a tabela.

ENCADEAMENTO: vem depois da 0580 (a ponta do main em 06/12/2026). Se outra migration entrar antes,
quem publicar por último troca o `down_revision` (só essa linha e o "Revises" abaixo).

Revision ID: 0581_origem_fiscal
Revises: 0580_produto_compras_vendas
Create Date: 2026-12-06
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos desta migration (schema), sem entrada de fora
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0581_origem_fiscal"
down_revision: str | None = "0580_produto_compras_vendas"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "origens_fiscais"
REGRAS = "produto_regras"
CARGAS = "produto_regras_cargas"
COLUNA = "origem_fiscal"
# FIXOS (não importam o modelo vivo; o teste confere que batem com models/origem_fiscal): os
# CHECKs, o tamanho da Descrição, as 9 origens, o nome da carga e os nomes finais (`op.f`) da PK,
# dos CHECKs, do FK e do índice, os mesmos que a convenção do modelo dá (models/base).
CHECK_CODIGO = "codigo BETWEEN 0 AND 8"
CHECK_DESCRICAO = "btrim(descricao) <> ''"
DESCRICAO_MAX = 200
CARGA = "origem_fiscal_m532"
ORIGENS = (
    (0, "Nacional, exceto as indicadas nos códigos 3, 4, 5 e 8"),
    (1, "Estrangeira - Importação direta, exceto a indicada no código 6"),
    (2, "Estrangeira - Adquirida no mercado interno, exceto a indicada no código 7"),
    (
        3,
        "Nacional, mercadoria ou bem com Conteúdo de Importação superior a 40% e inferior ou "
        "igual a 70%",
    ),
    (
        4,
        "Nacional, cuja produção tenha sido feita em conformidade com os processos produtivos "
        "básicos de que tratam as legislações citadas nos Ajustes",
    ),
    (5, "Nacional, mercadoria ou bem com Conteúdo de Importação inferior ou igual a 40%"),
    (6, "Estrangeira - Importação direta, sem similar nacional, constante em lista da CAMEX"),
    (
        7,
        "Estrangeira - Adquirida no mercado interno, sem similar nacional, constante em lista da "
        "CAMEX",
    ),
    (8, "Nacional, mercadoria ou bem com Conteúdo de Importação superior a 70%"),
)
PK = "pk_origens_fiscais"
CK_CODIGO = "ck_origens_fiscais_codigo"
CK_DESCRICAO = "ck_origens_fiscais_descricao"
FK = "fk_produto_regras_origem_fiscal_origens_fiscais"
INDICE = "ix_produto_regras_origem_fiscal"

# O gatilho do Histórico na tabela nova (o mesmo texto da 0522; o worker põe nas que faltarem).
_GATILHO = (
    "DO $$ BEGIN"
    " IF EXISTS (SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace"
    "            WHERE n.nspname = '{schema}' AND p.proname = 'historico_captura')"
    " AND NOT EXISTS (SELECT 1 FROM pg_trigger t"
    "                 WHERE t.tgrelid = '\"{schema}\".{tabela}'::regclass"
    "                 AND t.tgname = 'historico_captura') THEN"
    '  CREATE TRIGGER historico_captura AFTER INSERT OR UPDATE OR DELETE ON "{schema}".{tabela}'
    "  FOR EACH ROW WHEN (coalesce(current_setting('davinci.ator', true), '') <> '')"
    '  EXECUTE FUNCTION "{schema}".historico_captura();'
    " END IF; END $$"
)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    tabela = op.create_table(
        TABELA,
        sa.Column("codigo", sa.SmallInteger(), autoincrement=False, nullable=False),
        sa.Column("descricao", sa.String(DESCRICAO_MAX), nullable=False),
        sa.PrimaryKeyConstraint("codigo", name=op.f(PK)),
        sa.CheckConstraint(CHECK_CODIGO, name=op.f(CK_CODIGO)),
        sa.CheckConstraint(CHECK_DESCRICAO, name=op.f(CK_DESCRICAO)),
        schema=SCHEMA,
    )
    op.bulk_insert(tabela, [{"codigo": c, "descricao": d} for c, d in ORIGENS])
    op.execute(_GATILHO.format(schema=SCHEMA, tabela=TABELA))
    op.add_column(REGRAS, sa.Column(COLUNA, sa.SmallInteger(), nullable=True), schema=SCHEMA)
    op.execute(
        f'ALTER TABLE "{SCHEMA}".{REGRAS} ADD CONSTRAINT {FK} FOREIGN KEY ({COLUNA})'
        f' REFERENCES "{SCHEMA}".{TABELA} (codigo) ON DELETE RESTRICT NOT VALID'
    )
    op.execute(f'ALTER TABLE "{SCHEMA}".{REGRAS} VALIDATE CONSTRAINT {FK}')
    op.create_index(op.f(INDICE), REGRAS, [COLUNA], schema=SCHEMA)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    # Ninguém grava uma origem entre a contagem e a volta.
    op.execute(f'LOCK TABLE "{SCHEMA}".{REGRAS} IN ACCESS EXCLUSIVE MODE')
    op.execute(f'LOCK TABLE "{SCHEMA}".{TABELA} IN ACCESS EXCLUSIVE MODE')
    bind = op.get_bind()
    carga = bind.execute(
        sa.text(f'SELECT count(*) FROM "{SCHEMA}".{CARGAS} WHERE nome = :n'), {"n": CARGA}
    ).scalar_one()
    gravadas = bind.execute(
        sa.text(f'SELECT count(*) FROM "{SCHEMA}".{REGRAS} WHERE {COLUNA} IS NOT NULL')
    ).scalar_one()
    cadastro = [
        tuple(r)
        for r in bind.execute(
            sa.text(f'SELECT codigo, descricao FROM "{SCHEMA}".{TABELA} ORDER BY codigo')
        ).all()
    ]
    mudou = cadastro != [tuple(o) for o in ORIGENS]
    if carga or gravadas or mudou:
        raise RuntimeError(
            f"A 0581 não desce: a carga da Origem fiscal está {'gravada' if carga else 'desfeita'},"
            f" {gravadas} produto(s) têm a origem gravada e o cadastro"
            f" {'mudou' if mudou else 'é o de fábrica'}; isso se perderia. Nada foi mudado."
            " Desfaça a carga (--desfazer) e confira com o dono o resto antes de voltar."
        )
    op.drop_index(op.f(INDICE), table_name=REGRAS, schema=SCHEMA)
    op.drop_constraint(FK, REGRAS, type_="foreignkey", schema=SCHEMA)
    op.drop_column(REGRAS, COLUNA, schema=SCHEMA)
    op.drop_table(TABELA, schema=SCHEMA)
