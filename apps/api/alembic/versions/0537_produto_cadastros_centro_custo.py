"""Centro de custo de cada CATEGORIA de Cadastros › Produtos categoria (M-203) + a carga das 8

Pedido M-203 do Harry (01/12/2026): "todos os produtos da categoria devem pertencer a um centro de
custo, semelhante ao que foi feito na categoria de venda". O robô de mudanças pôs a coluna no
modelo (models/produto_cadastro.py), as rotas, a tela e a herança; esta migration é o item 1 (da
equipe): a coluna no banco e a carga das 8 categorias de hoje.

ESTRUTURA (só aditiva, molde da 0518): a coluna `produto_cadastros.centro_custo_id` (uuid, pode
ficar vazia), com FK para `centros_custo(id)` ON DELETE RESTRICT (centro com categoria ligada não
sai; a aba Centro de custo já recusa antes, dizendo quantas categorias usam —
services/centros_custo.uso_do_centro). Sem índice: o modelo não tem (são 8 linhas no tipo
Categoria). Vale só para o tipo de chave 'categoria' (nos outros tipos fica vazia; quem garante é
a rota).

CARGA (aqui mesmo, uma vez): por NOME, só no tipo de chave 'categoria' e só onde a coluna está
vazia; não cria categoria nem centro (nome que não existir fica como está, vazio):
- Acessórios, Celular, Celular Kit → Celular;
- Eletro, Eletro Kit → Eletro;
- Insumos → Insumos;
- Mala, Mala Kit → Mala.
Conferido na produção (só leitura, 01/12/2026): as 8 categorias e os 4 centros existem com estes
nomes exatos. O gatilho do Histórico (0516) não grava nada aqui: a migration não tem pessoa
(`davinci.ator` vazio).

EFEITO: a herança do centro do produto sem linha na Tabela de Preços passa a usar o centro gravado
na categoria (services/produto_regras.centro_por_categoria); "Acessórios" sem linha passa a herdar
Celular. Nos 2.376 ativos de 30/11 o herdado fica igual (os 27 Acessórios já herdam Celular pela
linha).

DOWNGRADE: tira a FK e a coluna (o centro de cada categoria se perde; a herança volta à regra pelo
nome).

`SET LOCAL lock_timeout` como na 0518: `produto_cadastros` é pequena, mas a regra da casa vale para
toda migration.

Revision ID: 0537_produto_cadastros_centro_custo
Revises: 0536_ml_agenda_envio
Create Date: 2026-12-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0537_produto_cadastros_centro_custo"
down_revision: str | None = "0536_ml_agenda_envio"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "produto_cadastros"
COLUNA = "centro_custo_id"
# Nome final (`op.f`), o mesmo que a convenção do modelo dá (models/base.NAMING_CONVENTION).
FK = "fk_produto_cadastros_centro_custo_id_centros_custo"
# FIXO (não importa o model vivo): models/produto_cadastro.CHAVE_CATEGORIA.
CHAVE_CATEGORIA = "categoria"
# A carga do pedido: (categoria, centro de custo), pelos nomes exatos.
CARGA: tuple[tuple[str, str], ...] = (
    ("Acessórios", "Celular"),
    ("Celular", "Celular"),
    ("Celular Kit", "Celular"),
    ("Eletro", "Eletro"),
    ("Eletro Kit", "Eletro"),
    ("Insumos", "Insumos"),
    ("Mala", "Mala"),
    ("Mala Kit", "Mala"),
)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(
        TABELA,
        sa.Column(COLUNA, postgresql.UUID(as_uuid=True), nullable=True),
        schema=SCHEMA,
    )
    op.create_foreign_key(
        op.f(FK),
        TABELA,
        "centros_custo",
        [COLUNA],
        ["id"],
        source_schema=SCHEMA,
        referent_schema=SCHEMA,
        ondelete="RESTRICT",
    )
    carga()


def carga() -> int:
    """A carga das 8: só no tipo Categoria, só onde a coluna está vazia, sem criar nada (nome que
    não existe não casa). Devolve quantas linhas ganharam centro. O teste chama de novo para provar
    que não mexe no que já tem centro.

    SQL montado só com nomes fixos desta migration (schema, tabela, coluna); os nomes da carga vão
    como parâmetros."""
    r = op.get_bind().execute(
        sa.text(
            f'UPDATE "{SCHEMA}".{TABELA} AS c SET {COLUNA} = cc.id '  # noqa: S608
            f'FROM "{SCHEMA}".produto_cadastro_tipos AS t, "{SCHEMA}".centros_custo AS cc, '
            f"({_valores_sql()}) AS carga(categoria, centro) "
            "WHERE t.id = c.tipo_id AND t.chave = :chave AND c.nome = carga.categoria "
            f"AND cc.nome = carga.centro AND c.{COLUNA} IS NULL"
        ),
        {"chave": CHAVE_CATEGORIA, **_parametros()},
    )
    return r.rowcount


def _valores_sql() -> str:
    """`VALUES (:cat0, :cc0), (:cat1, :cc1), …` — os nomes vão como parâmetros."""
    return "VALUES " + ", ".join(f"(:cat{i}, :cc{i})" for i in range(len(CARGA)))


def _parametros() -> dict[str, str]:
    p: dict[str, str] = {}
    for i, (categoria, centro) in enumerate(CARGA):
        p[f"cat{i}"] = categoria
        p[f"cc{i}"] = centro
    return p


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    op.drop_constraint(op.f(FK), TABELA, type_="foreignkey", schema=SCHEMA)
    op.drop_column(TABELA, COLUNA, schema=SCHEMA)
