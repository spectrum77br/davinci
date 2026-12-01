"""Cadastros › Produtos composição e Produtos modelo (M-208): tipos, estrutura, nome e carga

Pedido M-208 do dono (Prévia 65, aprovada em 01/12/2026): "Criar dentro da planilha de cadastro,
produto modelo, produto composiçao. Em Produto Modelo, você vai escolher o centro de custo e criar
o produto do modelo. Pode criar mais de um por centro de custo." e "Em produto composição, você
deve escolher o centro de custo, nomear a composição e falar qual a estrutura da composição.
Exemplo, composição kit 1 no centro de custo de celular. A estrutura vai ser sempre mais 001."

ESTRUTURA (só aditiva, fora o índice do nome):
- dois TIPOS novos em `produto_cadastro_tipos`: "Composição" (chave 'composicao') e "Modelo"
  (chave 'modelo'). Como na 0521: o tipo que já existe com a chave fica; um tipo com o mesmo nome
  criado pela tela (sem chave) ganha a chave; senão nasce;
- a coluna `produto_cadastros.estrutura` (texto até 120, pode ficar vazia), usada só na
  Composição (ex.: "+a001");
- o `centro_custo_id` da M-203 (0537) passa a valer também nesses dois tipos (obrigatório neles;
  quem garante é a rota);
- o ÍNDICE DO NOME: sai `uq_produto_cadastros_tipo_nome` (tipo_id, lower(nome)) e entra
  `uq_produto_cadastros_tipo_centro_nome` (tipo_id, centro_custo_id, lower(nome)) NULLS NOT
  DISTINCT. Composição e Modelo (centro sempre preenchido): nome único POR CENTRO ("Kit 1" em
  Celular e em Eletro). Cor, Condição e Tag de envio (centro vazio): NULLS NOT DISTINCT faz o vazio
  contar como um valor só — nome único POR TIPO, como hoje. Categoria (centro da M-203): o índice
  segura o nome por centro e a rota segue recusando o nome repetido no tipo (o pedido: "nos 4
  tipos de hoje segue único por tipo"); a 0540 (revisão de 01/12/2026) volta essa garantia ao
  banco com um índice parcial por tipo fora da Composição e do Modelo. Os nomes de hoje já cabem
  no índice novo (o velho era mais estrito).

CARGA (aqui mesmo, uma vez; aprovada pelo dono; nada mais é criado — os outros centros nascem
vazios). Só se o centro existir com o nome exato e só o que ainda não existe no centro (sem olhar
maiúsculas); não mexe em nada que já existe:
- Composição, centro Celular, as variações da Tabela de Preços › Produtos: Kit 1 = +a001;
  Kit 2 = +a003; Kit 3 = +a004; Kit 4 = +a003+a004; Kit 5 = +a004+a019; Kit 6 = +a003+a019;
  Kit 7 = +a020; Kit 8 = +a003+a019+a020;
- Modelo, centro Mala, com a classificação na frente do nome: M1 Listrada; M2 Lisa;
  M3 Chanfrada; M4 Losangulo; M5 Mista; M6 Sorriso; ME1 Executivo; ME2 Executivo;
  P1 Brilho Listrada; P2 Arco; P3 Fashion; P4 Escudo; P5 Seta; P6 Minecraft; P7 Onda; P8 Sinal.
Conferido na produção (só leitura, 01/12/2026): os centros Celular e Mala existem com estes nomes
exatos; nenhum tipo "Composição" nem "Modelo" existe. O gatilho do Histórico não grava nada aqui:
a migration não tem pessoa (`davinci.ator` vazio).

EFEITO NO DIA: os 8 kits e os 16 modelos aparecem em Cadastros; nenhum produto muda (a escolha
de cada produto é a coluna da 0539, vazia; a carga das malas é o roteiro
scripts/produto_modelo_carga_m210.py, que o coordenador roda depois do deploy).

DOWNGRADE: apaga TODOS os nomes dos tipos Composição e Modelo (os da carga e os criados na tela:
o índice velho não aceita "Kit 1" em dois centros) e os dois tipos; volta o índice
(tipo_id, lower(nome)) e tira a coluna `estrutura`. Antes, a 0539 desce (ela tira as colunas de
`produto_regras` que apontam para estes nomes).

`SET LOCAL lock_timeout` como na 0537: `produto_cadastros` é pequena, mas a regra da casa vale
para toda migration.

Revision ID: 0538_produto_composicao_modelo
Revises: 0537_produto_cadastros_centro_custo
Create Date: 2026-12-01
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos desta migration (schema, tabelas), sem entrada
# de fora; os nomes da carga vão como parâmetros.
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0538_produto_composicao_modelo"
down_revision: str | None = "0537_produto_cadastros_centro_custo"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TIPOS = "produto_cadastro_tipos"
CADASTROS = "produto_cadastros"
COLUNA = "estrutura"
ESTRUTURA_MAX = 120
INDICE_VELHO = "uq_produto_cadastros_tipo_nome"
INDICE_NOVO = "uq_produto_cadastros_tipo_centro_nome"
# FIXOS (não importam o modelo vivo): models/produto_cadastro.CHAVE_COMPOSICAO e CHAVE_MODELO.
CHAVE_COMPOSICAO = "composicao"
CHAVE_MODELO = "modelo"
NOVOS_TIPOS: tuple[tuple[str, str], ...] = (
    (CHAVE_COMPOSICAO, "Composição"),
    (CHAVE_MODELO, "Modelo"),
)
CENTRO_KITS = "Celular"
CENTRO_MODELOS = "Mala"
# A carga do pedido, pelos nomes e estruturas exatos (item 2).
KITS: tuple[tuple[str, str], ...] = (
    ("Kit 1", "+a001"),
    ("Kit 2", "+a003"),
    ("Kit 3", "+a004"),
    ("Kit 4", "+a003+a004"),
    ("Kit 5", "+a004+a019"),
    ("Kit 6", "+a003+a019"),
    ("Kit 7", "+a020"),
    ("Kit 8", "+a003+a019+a020"),
)
MODELOS: tuple[str, ...] = (
    "M1 Listrada",
    "M2 Lisa",
    "M3 Chanfrada",
    "M4 Losangulo",
    "M5 Mista",
    "M6 Sorriso",
    "ME1 Executivo",
    "ME2 Executivo",
    "P1 Brilho Listrada",
    "P2 Arco",
    "P3 Fashion",
    "P4 Escudo",
    "P5 Seta",
    "P6 Minecraft",
    "P7 Onda",
    "P8 Sinal",
)


def tipo(bind, chave: str, nome: str) -> str:
    """O tipo com a `chave`: o que já existe (pela chave ou pelo nome) ou um novo (molde da 0521).
    Devolve o que foi feito, para o log."""
    s = SCHEMA
    ja = bind.execute(
        sa.text(f'SELECT id FROM "{s}".{TIPOS} WHERE chave = :chave'), {"chave": chave}
    ).first()
    if ja is not None:
        return "já existia com a regra"
    pelo_nome = bind.execute(
        sa.text(
            f'UPDATE "{s}".{TIPOS} SET chave = :chave, updated_at = now() '
            "WHERE lower(btrim(nome)) = lower(:nome) AND chave IS NULL RETURNING id"
        ),
        {"chave": chave, "nome": nome},
    ).first()
    if pelo_nome is not None:
        return "já existia sem a regra e ganhou a regra"
    bind.execute(
        sa.text(f'INSERT INTO "{s}".{TIPOS} (nome, chave) VALUES (:nome, :chave)'),
        {"nome": nome, "chave": chave},
    )
    return "criado"


def carga(bind) -> dict[str, int]:
    """A carga do pedido: os 8 kits no centro Celular e os 16 modelos no centro Mala, só o que
    ainda não existe no centro (sem olhar maiúsculas) e só se o centro existe com o nome exato.
    Devolve quantos entraram de cada tipo. O teste chama de novo para provar que não duplica."""
    s = SCHEMA
    feito = {CHAVE_COMPOSICAO: 0, CHAVE_MODELO: 0}
    linhas = [(CHAVE_COMPOSICAO, CENTRO_KITS, n, e) for n, e in KITS] + [
        (CHAVE_MODELO, CENTRO_MODELOS, n, None) for n in MODELOS
    ]
    for chave, centro, nome, estrutura in linhas:
        r = bind.execute(
            sa.text(
                f'INSERT INTO "{s}".{CADASTROS} (tipo_id, nome, centro_custo_id, {COLUNA}) '
                "SELECT t.id, CAST(:nome AS varchar), cc.id, CAST(:estrutura AS varchar) "
                f'FROM "{s}".{TIPOS} t JOIN "{s}".centros_custo cc ON cc.nome = :centro '
                "WHERE t.chave = :chave AND NOT EXISTS ("
                f'SELECT 1 FROM "{s}".{CADASTROS} c WHERE c.tipo_id = t.id '
                "AND c.centro_custo_id = cc.id AND lower(c.nome) = lower(CAST(:nome AS varchar)))"
            ),
            {"nome": nome, "estrutura": estrutura, "centro": centro, "chave": chave},
        )
        feito[chave] += r.rowcount
    return feito


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    bind = op.get_bind()
    for chave, nome in NOVOS_TIPOS:
        print(f"[0538] tipo {nome} (Cadastros › Produtos): {tipo(bind, chave, nome)}")  # noqa: T201
    op.add_column(
        CADASTROS,
        sa.Column(COLUNA, sa.String(ESTRUTURA_MAX), nullable=True),
        schema=SCHEMA,
    )
    op.drop_index(INDICE_VELHO, table_name=CADASTROS, schema=SCHEMA)
    op.create_index(
        INDICE_NOVO,
        CADASTROS,
        ["tipo_id", "centro_custo_id", sa.text("lower(nome)")],
        unique=True,
        schema=SCHEMA,
        postgresql_nulls_not_distinct=True,
    )
    feito = carga(bind)
    print(  # noqa: T201
        f"[0538] carga: {feito[CHAVE_COMPOSICAO]} composição(ões) em {CENTRO_KITS}, "
        f"{feito[CHAVE_MODELO]} modelo(s) em {CENTRO_MODELOS}"
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    s = SCHEMA
    chaves = {"chaves": [CHAVE_COMPOSICAO, CHAVE_MODELO]}
    op.get_bind().execute(
        sa.text(
            f'DELETE FROM "{s}".{CADASTROS} WHERE tipo_id IN ('
            f'SELECT id FROM "{s}".{TIPOS} WHERE chave = ANY(CAST(:chaves AS text[])))'
        ),
        chaves,
    )
    op.get_bind().execute(
        sa.text(f'DELETE FROM "{s}".{TIPOS} WHERE chave = ANY(CAST(:chaves AS text[]))'), chaves
    )
    op.drop_index(INDICE_NOVO, table_name=CADASTROS, schema=SCHEMA)
    op.create_index(
        INDICE_VELHO, CADASTROS, ["tipo_id", sa.text("lower(nome)")], unique=True, schema=SCHEMA
    )
    op.drop_column(CADASTROS, COLUNA, schema=SCHEMA)
