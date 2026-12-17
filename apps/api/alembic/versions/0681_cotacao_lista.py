"""A Cotação de Compras em lista, com a matriz copiada e as Fotos (M-988 e M-989, Prévia 157)

16/12/2026. O dono: a Cotação vira uma LISTA igual em Celular, Eletro e Mala, cada linha um
produto de um fornecedor (Produto, Descrição, MOQ, Valor USD, Fator, Valor R$ = preço base,
Fotos, Fornecedor).

ESTRUTURA (só aditiva): as tabelas `cotacao_itens` (models/importacao.CotacaoItem, Parte B) e
`cotacao_arquivos` (as Fotos de cada linha, guardadas no MEGA: CotacaoArquivo, Parte C, M-989;
a pasta da linha fica em `cotacao_itens.pasta_mega`). Nada é apagado:
as tabelas da matriz (cotacao_produtos, cotacao_fabricantes, cotacao_valores) ficam guardadas, e a
Cotação antiga do Celular (colunas de import_products e import_cotacao_params) não é tocada.

CÓPIA DA MATRIZ (só Eletro e Mala; o Celular começa vazio, decisão do dono):
- cada célula preenchida (capacidade, valor_real ou valor_usd) vira UMA linha: produto = o nome do
  produto, fornecedor = o fabricante, moq = só os dígitos da capacidade, valor_usd, valor_brl =
  valor_real; na ordem da matriz (a do produto e, dentro dele, a do fabricante);
- produto sem célula preenchida vira uma linha só com o nome (o sem nome e sem célula, não);
- fabricante que não está em Cadastros › Financeiro › Fornecedor (comparando sem acento, sem
  maiúscula e sem espaço sobrando) é cadastrado só com o nome, em minúsculas (M-985), com
  `origem = 'cotacao_m988'`; o dono completa os dados depois. Em 16/12: tywit, anbolife, suplas,
  ningbo lonwe enviroment technology, dtlugagge e omaska;
- as linhas ficam com `criado_por` = o administrador ativo "harry potter" (o usuário do dono).
Rodar de novo (depois de um downgrade) acha os fornecedores pelo nome e não os repete.

ORDEM: depois da 0680 (o Simulador). O código novo lê a tabela; o de antes não a usa.
`SET LOCAL lock_timeout`: cria uma tabela nova e insere poucas linhas em financeiro_agentes.

DOWNGRADE: apaga `cotacao_arquivos` e `cotacao_itens` (a matriz antiga continua lá; os arquivos
continuam no MEGA). Os fornecedores cadastrados aqui ficam (podem já estar em contas).

Revision ID: 0681_cotacao_lista
Revises: 0680_compras_simulador
Create Date: 2026-12-16
"""

import re
import unicodedata
import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0681_cotacao_lista"
down_revision: str | None = "0680_compras_simulador"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
TABELA = "cotacao_itens"
ARQUIVOS = "cotacao_arquivos"
DONO = "harry potter"
ORIGEM = "cotacao_m988"
CATEGORIAS = ("eletro", "mala")
_INT_MAX = 2_147_483_647


def chave_do_nome(nome: str | None) -> str:
    """O nome para comparar: sem acento, minúsculas, um espaço entre as palavras."""
    sem_acento = "".join(
        c for c in unicodedata.normalize("NFKD", nome or "") if not unicodedata.combining(c)
    )
    return " ".join(sem_acento.lower().split())


# A capacidade que é um número de peças: "2270", "1.336", "1,336 pcs", "500 peças".
_NUMERO_DE_PECAS = re.compile(
    r"^(\d{1,3}(?:[.,]\d{3})+|\d+)\s*(?:pcs?|p[çc]s|pe[çc]as?|un|unid|unidades)?\.?$",
    re.IGNORECASE,
)


def moq_da_capacidade(capacidade: str | None) -> int | None:
    """A capacidade como MOQ só quando ela é um número de peças ("2270" → 2270, "1.336 pcs" →
    1336). Texto livre ("20cm", "20-24 pol", "tamanho M") não vira número: vai para a Descrição
    (`descricao_da_capacidade`), para nada se perder."""
    m = _NUMERO_DE_PECAS.match(" ".join((capacidade or "").split()))
    if m is None:
        return None
    n = int(re.sub(r"\D", "", m.group(1)))
    return n if n <= _INT_MAX else None


def descricao_da_capacidade(capacidade: str | None) -> str | None:
    """A capacidade que não virou MOQ, para a Descrição da linha ("Capacidade: 20cm")."""
    texto = " ".join((capacidade or "").split())
    if not texto or moq_da_capacidade(texto) is not None:
        return None
    return f"Capacidade: {texto}"


def _preenchida(capacidade: str | None, valor_real: object, valor_usd: object) -> bool:
    return bool((capacidade or "").strip()) or valor_real is not None or valor_usd is not None


def _criar_tabela() -> None:
    op.create_table(
        TABELA,
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("categoria", sa.String(20), nullable=False),
        sa.Column("produto", sa.Text(), server_default="", nullable=False),
        sa.Column("descricao", sa.Text(), nullable=True),
        sa.Column("moq", sa.Integer(), nullable=True),
        sa.Column("valor_usd", sa.Numeric(12, 2), nullable=True),
        sa.Column("valor_brl", sa.Numeric(12, 2), nullable=True),
        sa.Column("fator", sa.Numeric(10, 4), nullable=True),
        sa.Column("fornecedor_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("simulador_proprio", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("ordem", sa.Integer(), server_default="0", nullable=False),
        sa.Column("criado_por", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("excluido_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("excluido_por", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("pasta_mega", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "categoria IN ('celular', 'eletro', 'mala')",
            name=op.f("ck_cotacao_itens_categoria_valida"),
        ),
        sa.ForeignKeyConstraint(
            ["fornecedor_id"],
            [f"{SCHEMA}.financeiro_agentes.id"],
            name=op.f("fk_cotacao_itens_fornecedor_id_financeiro_agentes"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["criado_por"],
            [f"{SCHEMA}.users.id"],
            name=op.f("fk_cotacao_itens_criado_por_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["excluido_por"],
            [f"{SCHEMA}.users.id"],
            name=op.f("fk_cotacao_itens_excluido_por_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cotacao_itens")),
        schema=SCHEMA,
    )
    op.create_index(
        op.f("ix_cotacao_itens_categoria"), TABELA, ["categoria"], unique=False, schema=SCHEMA
    )
    op.create_index(
        op.f("ix_cotacao_itens_fornecedor_id"),
        TABELA,
        ["fornecedor_id"],
        unique=False,
        schema=SCHEMA,
    )


def _criar_arquivos() -> None:
    op.create_table(
        ARQUIVOS,
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("item_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("nome", sa.Text(), nullable=False),
        sa.Column("tipo", sa.String(10), nullable=False),
        sa.Column("caminho", sa.Text(), nullable=False),
        sa.Column("tamanho", sa.BigInteger(), nullable=True),
        sa.Column("enviado_por", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "enviado_em",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("tipo IN ('foto', 'pdf')", name=op.f("ck_cotacao_arquivos_tipo_valido")),
        sa.ForeignKeyConstraint(
            ["item_id"],
            [f"{SCHEMA}.{TABELA}.id"],
            name=op.f("fk_cotacao_arquivos_item_id_cotacao_itens"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["enviado_por"],
            [f"{SCHEMA}.users.id"],
            name=op.f("fk_cotacao_arquivos_enviado_por_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cotacao_arquivos")),
        sa.UniqueConstraint("caminho", name=op.f("uq_cotacao_arquivos_caminho")),
        schema=SCHEMA,
    )
    op.create_index(
        op.f("ix_cotacao_arquivos_item_id"), ARQUIVOS, ["item_id"], unique=False, schema=SCHEMA
    )


def _copiar_a_matriz() -> None:
    conn = op.get_bind()
    s = SCHEMA
    dono = conn.execute(
        sa.text(
            f'SELECT id FROM "{s}".users WHERE lower(name) = :n'  # noqa: S608
            " AND role = 'admin' AND status = 'active' ORDER BY created_at LIMIT 1"
        ),
        {"n": DONO},
    ).scalar()

    # Os fornecedores de hoje, pelo nome comparável.
    fornecedores: dict[str, object] = {}
    for fid, nome in conn.execute(
        sa.text(
            f'SELECT id, nome FROM "{s}".financeiro_agentes'  # noqa: S608
            " WHERE papel = 'fornecedor' ORDER BY created_at, id"
        )
    ):
        fornecedores.setdefault(chave_do_nome(nome), fid)

    # Cada fabricante → o fornecedor (cadastra o que falta, em minúsculas).
    fabricante_para: dict[object, object] = {}
    ordem_do_fab: dict[object, tuple] = {}
    novos: list[str] = []
    for fab_id, nome, ordem, criado in conn.execute(
        sa.text(
            f'SELECT id, nome, ordem, created_at FROM "{s}".cotacao_fabricantes'  # noqa: S608
            " WHERE categoria IN :cats ORDER BY categoria, ordem, created_at"
        ).bindparams(sa.bindparam("cats", expanding=True)),
        {"cats": list(CATEGORIAS)},
    ):
        ordem_do_fab[fab_id] = (ordem, criado)
        limpo = " ".join((nome or "").split())
        if not limpo:
            continue
        chave = chave_do_nome(limpo)
        if chave not in fornecedores:
            novo = uuid.uuid4()
            conn.execute(
                sa.text(
                    f'INSERT INTO "{s}".financeiro_agentes (id, papel, nome, origem)'  # noqa: S608
                    " VALUES (:id, 'fornecedor', :nome, :origem)"
                ),
                {"id": novo, "nome": limpo.lower(), "origem": ORIGEM},
            )
            fornecedores[chave] = novo
            novos.append(limpo.lower())
        fabricante_para[fab_id] = fornecedores[chave]

    # As células preenchidas de cada produto (só fabricante do mesmo departamento).
    celulas: dict[object, list] = {}
    for prod_id, fab_id, capacidade, valor_real, valor_usd in conn.execute(
        sa.text(
            "SELECT v.produto_id, v.fabricante_id, v.capacidade, v.valor_real, v.valor_usd"  # noqa: S608
            f' FROM "{s}".cotacao_valores v'
            f' JOIN "{s}".cotacao_produtos p ON p.id = v.produto_id'
            f' JOIN "{s}".cotacao_fabricantes f ON f.id = v.fabricante_id'
            " WHERE p.categoria = f.categoria AND p.categoria IN :cats"
        ).bindparams(sa.bindparam("cats", expanding=True)),
        {"cats": list(CATEGORIAS)},
    ):
        if _preenchida(capacidade, valor_real, valor_usd):
            celulas.setdefault(prod_id, []).append((fab_id, capacidade, valor_real, valor_usd))

    inserir = sa.text(
        f'INSERT INTO "{s}".{TABELA}'  # noqa: S608
        " (categoria, produto, descricao, moq, valor_usd, valor_brl, fornecedor_id, ordem,"
        " criado_por) VALUES (:categoria, :produto, :descricao, :moq, :valor_usd, :valor_brl,"
        " :fornecedor_id, :ordem, :criado_por)"
    )
    ordem_por_cat: dict[str, int] = {}
    linhas = 0
    for prod_id, categoria, nome in conn.execute(
        sa.text(
            f'SELECT id, categoria, nome FROM "{s}".cotacao_produtos'  # noqa: S608
            " WHERE categoria IN :cats ORDER BY categoria, ordem, created_at, id"
        ).bindparams(sa.bindparam("cats", expanding=True)),
        {"cats": list(CATEGORIAS)},
    ):
        produto = " ".join((nome or "").split())
        do_produto = sorted(celulas.get(prod_id, []), key=lambda c: (ordem_do_fab[c[0]], str(c[0])))
        if not do_produto:
            if not produto:
                continue  # linha vazia da matriz
            do_produto = [(None, None, None, None)]
        for fab_id, capacidade, valor_real, valor_usd in do_produto:
            ordem = ordem_por_cat.get(categoria, 0)
            ordem_por_cat[categoria] = ordem + 1
            conn.execute(
                inserir,
                {
                    "categoria": categoria,
                    "produto": produto,
                    "descricao": descricao_da_capacidade(capacidade),
                    "moq": moq_da_capacidade(capacidade),
                    "valor_usd": valor_usd,
                    "valor_brl": valor_real,
                    "fornecedor_id": fabricante_para.get(fab_id),
                    "ordem": ordem,
                    "criado_por": dono,
                },
            )
            linhas += 1
    print(  # noqa: T201
        f"0681: {linhas} linha(s) na Cotação nova ({ordem_por_cat}); "
        f"fornecedores cadastrados: {', '.join(novos) or 'nenhum'}"
    )


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    _criar_tabela()
    _criar_arquivos()
    _copiar_a_matriz()


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.drop_table(ARQUIVOS, schema=SCHEMA)
    op.drop_table(TABELA, schema=SCHEMA)
