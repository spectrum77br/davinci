"""Condição do produto (M-122): tipo "Condição" em Cadastros › Produtos e as de cada produto

Pedido M-122 do Harry (28/11/2026, aprovado): na Tabela "Produtos 2" de Cadastros › Produtos, o
tipo novo "Condição", que JÁ NASCE com três nomes (Avulso, Novo, Salvado); no cadastro do produto
(Produtos 2), o campo "Condição" (no lugar da Margem mín, que só sai da TELA), com caixinhas: o
produto pode ter MAIS DE UMA condição (confirmado pelo dono em 28/11/2026). Vale pelo código sem a
tag de envio (`sku_base`, a mesma chave da Cor e da Margem mín): dg019.ra e dg019.sp têm a mesma.

ESTRUTURA E DADOS (só aditivos, nada existente é reescrito):
- o TIPO "Condição" em `produto_cadastro_tipos`, com a chave fixa 'condicao' (como a Cor da 0521:
  o servidor reconhece o tipo pela chave, então renomear o tipo não perde a regra). Se já houver
  um tipo chamado "Condição" (ou "Condicao"; sem olhar maiúsculas), criado pela tela e sem chave,
  ele GANHA a chave e fica com os nomes que já tiver; senão o tipo nasce;
- os nomes Avulso, Novo e Salvado no tipo (diferente da Cor, que nasceu vazia). Nome que o tipo já
  tem (sem olhar maiúsculas) não é repetido;
- a tabela `produto_regra_condicoes` (uma linha por produto × condição marcada; PK sku_base +
  condicao_id), com FK para `produto_cadastros(id)` ON DELETE RESTRICT (condição em uso não sai:
  a tela recusa antes com 409 e o RESTRICT segura a corrida) e índice na condição (a contagem de
  uso da lixeira). `sku` é a cópia gerada do sku_base, para o Histórico mostrar o produto;
- o gatilho do Histórico na tabela nova, se a função do Histórico existir (o worker também põe ao
  subir; aqui é para valer já no primeiro minuto): cada marca e cada desmarca ficam registradas.

NO DIA EM QUE FOR AO AR nenhum produto tem condição (nada é preenchido a partir do nome, como
"AVULSO SALVADO" no nome do z0400). NÃO mexe em `produto_regras.margem_min` (a Margem mín só sai da
tela; a margem dos pedidos, a view vw_bling_pedidos, a Margem, o robô e o vigia continuam iguais),
nem no `condition` do Bling (o "Condição" novo/usado do ERP), nem na Condição especial
(`produto_condicoes_especiais`).

DOWNGRADE: tira a tabela (as condições marcadas em cada produto se perdem) e tira a chave
'condicao' do tipo, que fica como um tipo comum da lista, COM os nomes (Avulso, Novo, Salvado e os
outros que tiver) — nada é apagado de Cadastros › Produtos; um upgrade de novo reencontra o tipo
pelo nome, devolve a chave e não repete os nomes.

`SET LOCAL lock_timeout` como na 0508/0518/0521: as tabelas são pequenas, mas a regra da casa vale
para toda migration.

Revision ID: 0522_produto_condicao
Revises: 0521_produto_cor
Create Date: 2026-11-28
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos desta migration (schema), sem entrada de fora
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0522_produto_condicao"
down_revision: str | None = "0521_produto_cor"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TIPOS = "produto_cadastro_tipos"
CADASTROS = "produto_cadastros"
TABELA = "produto_regra_condicoes"
# FIXOS (não importam o modelo vivo): a chave, o nome do tipo, os nomes que já nascem e os nomes
# finais (`op.f`) da PK, do CHECK, das FKs e do índice, os mesmos que a convenção do modelo dá
# (models/base.NAMING_CONVENTION). O CHECK é o texto de models/produto_regras.CHECK_SKU_BASE.
CHAVE = "condicao"
NOME = "Condição"
NOMES_DO_TIPO = ("condição", "condicao")  # o tipo criado pela tela, com ou sem acento
NOMES = ("Avulso", "Novo", "Salvado")
CHECK_SKU_BASE = "sku_base <> '' AND sku_base = lower(sku_base)"
PK = "pk_produto_regra_condicoes"
CK = "ck_produto_regra_condicoes_sku_base"
FK_CONDICAO = "fk_produto_regra_condicoes_condicao_id_produto_cadastros"
FK_QUEM = "fk_produto_regra_condicoes_criado_por_users"
INDICE = "ix_produto_regra_condicoes_condicao_id"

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


def tipo_condicao(bind) -> tuple[object, str]:
    """O tipo "Condição" com a chave 'condicao': o que já existe (pela chave ou pelo nome) ou um
    novo. Devolve (id, o que foi feito), para o log."""
    s = SCHEMA
    ja = bind.execute(
        sa.text(f"SELECT id FROM {s}.{TIPOS} WHERE chave = :chave"), {"chave": CHAVE}
    ).first()
    if ja is not None:
        return ja.id, "já existia com a regra"
    pelo_nome = bind.execute(
        sa.text(
            f"UPDATE {s}.{TIPOS} SET chave = :chave, updated_at = now() "
            f"WHERE id = (SELECT id FROM {s}.{TIPOS} "
            "             WHERE lower(btrim(nome)) IN :nomes AND chave IS NULL "
            "             ORDER BY created_at, id LIMIT 1) "
            "RETURNING id"
        ).bindparams(sa.bindparam("nomes", expanding=True)),
        {"chave": CHAVE, "nomes": list(NOMES_DO_TIPO)},
    ).first()
    if pelo_nome is not None:
        n = bind.execute(
            sa.text(f"SELECT count(*) FROM {s}.{CADASTROS} WHERE tipo_id = :t"),
            {"t": pelo_nome.id},
        ).scalar_one()
        return pelo_nome.id, f"já existia sem a regra ({n} nome(s)) e ganhou a regra"
    novo = bind.execute(
        sa.text(f"INSERT INTO {s}.{TIPOS} (nome, chave) VALUES (:nome, :chave) RETURNING id"),
        {"nome": NOME, "chave": CHAVE},
    ).first()
    return novo.id, "criado"


def nomes_iniciais(bind, tipo_id) -> list[str]:
    """Avulso, Novo e Salvado no tipo, sem repetir nome que ele já tenha (sem olhar maiúsculas).
    Devolve os que entraram."""
    s = SCHEMA
    entraram = []
    for nome in NOMES:
        r = bind.execute(
            sa.text(
                "WITH v AS (SELECT CAST(:t AS uuid) AS tipo_id, CAST(:nome AS varchar) AS nome) "
                f"INSERT INTO {s}.{CADASTROS} (tipo_id, nome) "
                "SELECT v.tipo_id, v.nome FROM v WHERE NOT EXISTS ("
                f"  SELECT 1 FROM {s}.{CADASTROS} c "
                "   WHERE c.tipo_id = v.tipo_id AND lower(btrim(c.nome)) = lower(v.nome)) "
                "RETURNING id"
            ),
            {"t": tipo_id, "nome": nome},
        ).first()
        if r is not None:
            entraram.append(nome)
    return entraram


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    bind = op.get_bind()
    tipo_id, feito = tipo_condicao(bind)
    entraram = nomes_iniciais(bind, tipo_id)
    print(  # noqa: T201
        f"[0522] tipo Condição (Cadastros › Produtos): {feito}; "
        f"nomes novos: {', '.join(entraram) if entraram else 'nenhum (já estavam)'}"
    )
    op.create_table(
        TABELA,
        sa.Column("sku_base", sa.Text(), nullable=False),
        sa.Column("condicao_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("sku", sa.Text(), sa.Computed("sku_base", persisted=True)),
        sa.Column("criado_por", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "criado_em",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.PrimaryKeyConstraint("sku_base", "condicao_id", name=op.f(PK)),
        sa.CheckConstraint(CHECK_SKU_BASE, name=op.f(CK)),
        sa.ForeignKeyConstraint(
            ["condicao_id"],
            [f"{SCHEMA}.{CADASTROS}.id"],
            name=op.f(FK_CONDICAO),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["criado_por"],
            [f"{SCHEMA}.users.id"],
            name=op.f(FK_QUEM),
            ondelete="SET NULL",
        ),
        schema=SCHEMA,
    )
    op.create_index(op.f(INDICE), TABELA, ["condicao_id"], schema=SCHEMA)
    op.execute(_GATILHO.format(schema=SCHEMA, tabela=TABELA))


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    op.drop_index(op.f(INDICE), table_name=TABELA, schema=SCHEMA)
    op.drop_table(TABELA, schema=SCHEMA)
    # O tipo fica (com Avulso, Novo, Salvado e os outros nomes que tiver), só sem a regra: nada
    # sai de Cadastros › Produtos.
    op.execute(
        sa.text(
            f"UPDATE {SCHEMA}.{TIPOS} SET chave = NULL, updated_at = now() WHERE chave = :chave"
        ).bindparams(chave=CHAVE)
    )
