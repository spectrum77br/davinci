"""Financeiro: o Grupo e o Tipo da categoria de contas viram cadastros próprios (M-1115)

Pedido do dono (19/12/2026, Prévia 201, aprovada): "separar o cadastro de grupo e tipo para que eles
não fiquem no código, e fique no sistema para o usuário possa alterar". Até aqui o grupo era outra
categoria (`parent_id`) e o tipo a lista fixa 'despesa' | 'receita' | 'fora_resultado'.

ESTRUTURA:
- `financeiro_categoria_grupos` (nova): id, nome (obrigatório, até 100, único sem diferenciar
  maiúscula), ativo (padrão sim), timestamps. Gatilho do Histórico.
- `financeiro_categoria_tipos` (nova): id, nome (igual), aparece_em ('pagar' | 'receber' |
  'ambos'), efeito ('aumenta' | 'diminui' | 'nao_entra'), ativo, timestamps. Gatilho do Histórico.
- `financeiro_categorias` ganha `grupo_id` (opcional) e `tipo_id` (obrigatório depois da carga),
  FK RESTRICT, com índice. O nome continua único dentro do mesmo grupo (o índice único passa a
  olhar o `grupo_id`). `parent_id` e `tipo` ficam GUARDADOS como estão, sem uso: sai a FK do
  `parent_id` (a categoria que era grupo pode sair como qualquer outra) e o `tipo` deixa de ser
  obrigatório (a categoria nova não o preenche).

DADOS (a carga, marcada "Sistema" no Histórico: o gatilho grava as linhas e um evento junta tudo):
- tipos: Despesa (pagar, diminui), Fora do resultado (ambos, não entra), Receita (receber,
  aumenta); cada categoria recebe o tipo_id do tipo que já tem;
- grupos: um para cada categoria que hoje tem categorias dentro (em 19/12 são 7: Compras, Contas
  Consumo, Folha, Material, Reembolso Cliente, Taxa, Transporte), com o nome e o "ativa" dela; as
  de dentro recebem o grupo_id.
- NENHUMA categoria é apagada nem muda de nome: as 65 continuam, inclusive as 7 que viraram grupo.
  As contas e as Regras de lançamento não mudam.

ORDEM: roda ANTES da API nova (o model lê `grupo_id`/`tipo_id`). A API de antes continua lendo
com tudo criado; só o incluir categoria dela falha (sem o tipo_id) até a troca.

TRAVA: `SET LOCAL lock_timeout = '5s'` (ALTER TABLE em financeiro_categorias). Se estourar, nada
mudou; é só rodar de novo.

DOWNGRADE (volta a lista fixa, sem perder categoria): refaz o `tipo` de cada categoria pelo
"Aparece em" do tipo dela (só Pagar = despesa, só Receber = receita, os dois = fora do resultado:
os três tipos da carga batem) e o `parent_id` pelo grupo (a categoria sem grupo com o mesmo nome do
grupo; o grupo em uso sem essa categoria ganha uma, com o nome e o "ativo" dele); volta a FK, o
índice único e o NOT NULL de antes e apaga as duas tabelas.

Revision ID: 0711_financeiro_categoria_grupos_tipos
Revises: 0714_empresas_apelido_minusculas
Create Date: 2026-12-19
"""

# ruff: noqa: S608 — SQL montado só com o schema e nomes fixos deste arquivo
from collections.abc import Sequence
from uuid import UUID, uuid4

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0711_financeiro_categoria_grupos_tipos"
down_revision: str | None = "0714_empresas_apelido_minusculas"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
CATEGORIAS = "financeiro_categorias"
GRUPOS = "financeiro_categoria_grupos"
TIPOS = "financeiro_categoria_tipos"
ATOR_SISTEMA = str(UUID(int=0))  # o "Sistema" do Histórico (app/historico/sistema.py)
# A "falta de grupo" no índice único do nome (o mesmo de models/financeiro_contas.SEM_GRUPO).
SEM_GRUPO = "00000000-0000-0000-0000-000000000000"
# Os três tipos da carga: (nome, aparece_em, efeito, o tipo da lista fixa de antes). Cópia do pedido
# do dono; o "Aparece em" de cada um bate com models/financeiro_contas.TIPO_ANTIGO (teste confere).
TIPOS_CARGA: tuple[tuple[str, str, str, str], ...] = (
    ("Despesa", "pagar", "diminui", "despesa"),
    ("Fora do resultado", "ambos", "nao_entra", "fora_resultado"),
    ("Receita", "receber", "aumenta", "receita"),
)
INDICE_NOME = "uq_financeiro_categorias_grupo_nome"
FK_PARENT = "fk_financeiro_categorias_parent_id_financeiro_categorias"


def _t(tabela: str) -> str:
    return f'"{SCHEMA}".{tabela}'


def _gatilho(tabela: str) -> str:
    return (
        f'CREATE TRIGGER historico_captura AFTER INSERT OR UPDATE OR DELETE ON "{SCHEMA}".{tabela}'
        " FOR EACH ROW WHEN (coalesce(current_setting('davinci.ator', true), '') <> '')"
        f' EXECUTE FUNCTION "{SCHEMA}".historico_captura()'
    )


def _tabela_com_nome(tabela: str, *mais: sa.schema.SchemaItem) -> None:
    """Grupo e Tipo: id, nome (preenchido, até 100, único sem diferenciar maiúscula), o que vier em
    `mais`, ativo e timestamps; com o gatilho do Histórico."""
    op.create_table(
        tabela,
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("nome", sa.Text(), nullable=False),
        *[m for m in mais if isinstance(m, sa.Column)],
        sa.Column("ativo", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("length(btrim(nome)) > 0", name=op.f(f"ck_{tabela}_nome_preenchido")),
        sa.CheckConstraint("length(nome) <= 100", name=op.f(f"ck_{tabela}_nome_tamanho")),
        *[m for m in mais if not isinstance(m, sa.Column)],
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{tabela}")),
        schema=SCHEMA,
    )
    op.create_index(
        f"uq_{tabela}_nome", tabela, [sa.text("lower(nome)")], unique=True, schema=SCHEMA
    )
    op.execute(_gatilho(tabela))


def _evento(conn: sa.Connection, req_id: str, n_grupos: int, n_categorias: int) -> None:
    """O evento "Sistema" com as linhas que o gatilho guardou (como a 0703)."""
    n = conn.execute(
        sa.text(f"SELECT count(*) FROM {_t('historico_alteracao')} WHERE req_id = :req"),
        {"req": req_id},
    ).scalar_one()
    if not n:
        return
    conn.execute(
        sa.text(
            f"INSERT INTO {_t('historico_evento')}"
            " (req_id, ator_id, ator_nome, via, metodo, rota, caminho, tela, acao, status,"
            " n_alteracoes, itens_texto)"
            " VALUES (:req, NULL, 'Sistema', 'sistema', 'POST', '/api/financeiro/categorias',"
            " '/api/financeiro/categorias', 'Cadastros › Financeiro › Categoria', :acao,"
            " 200, :n, :itens)"
        ),
        {
            "req": req_id,
            "acao": "separou o grupo e o tipo das categorias financeiras (migração 0711)",
            "n": n,
            "itens": f"3 tipos, {n_grupos} grupos e {n_categorias} categorias",
        },
    )


def carga(conn: sa.Connection) -> tuple[int, int]:
    """Os 3 tipos e os grupos, e o tipo_id/grupo_id de cada categoria. Devolve (grupos, categorias
    com grupo_id ou tipo_id gravado)."""
    for nome, aparece_em, efeito, _antigo in TIPOS_CARGA:
        conn.execute(
            sa.text(f"INSERT INTO {_t(TIPOS)} (nome, aparece_em, efeito) VALUES (:n, :a, :e)"),
            {"n": nome, "a": aparece_em, "e": efeito},
        )
    for nome, _a, _e, antigo in TIPOS_CARGA:
        conn.execute(
            sa.text(
                f"UPDATE {_t(CATEGORIAS)} c SET tipo_id = t.id FROM {_t(TIPOS)} t"
                " WHERE t.nome = :n AND c.tipo = :antigo"
            ),
            {"n": nome, "antigo": antigo},
        )
    # Um grupo para cada categoria que tem categorias dentro, com o nome e o "ativa" dela.
    n_grupos = conn.execute(
        sa.text(
            f"INSERT INTO {_t(GRUPOS)} (nome, ativo)"
            f" SELECT p.nome, p.ativa FROM {_t(CATEGORIAS)} p"
            f" WHERE EXISTS (SELECT 1 FROM {_t(CATEGORIAS)} c WHERE c.parent_id = p.id)"
            " ORDER BY p.nome"
        )
    ).rowcount
    conn.execute(
        sa.text(
            f"UPDATE {_t(CATEGORIAS)} c SET grupo_id = g.id"
            f" FROM {_t(CATEGORIAS)} p, {_t(GRUPOS)} g"
            " WHERE p.id = c.parent_id AND lower(g.nome) = lower(p.nome)"
        )
    )
    n_categorias = conn.execute(sa.text(f"SELECT count(*) FROM {_t(CATEGORIAS)}")).scalar_one()
    return n_grupos, n_categorias


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    _tabela_com_nome(GRUPOS)
    _tabela_com_nome(
        TIPOS,
        sa.Column("aparece_em", sa.Text(), nullable=False),
        sa.Column("efeito", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "aparece_em IN ('pagar', 'receber', 'ambos')",
            name=op.f(f"ck_{TIPOS}_aparece_em_valido"),
        ),
        sa.CheckConstraint(
            "efeito IN ('aumenta', 'diminui', 'nao_entra')", name=op.f(f"ck_{TIPOS}_efeito_valido")
        ),
    )
    for coluna, alvo in (("grupo_id", GRUPOS), ("tipo_id", TIPOS)):
        op.add_column(
            CATEGORIAS,
            sa.Column(coluna, postgresql.UUID(as_uuid=True), nullable=True),
            schema=SCHEMA,
        )
        op.create_foreign_key(
            op.f(f"fk_{CATEGORIAS}_{coluna}_{alvo}"),
            CATEGORIAS,
            alvo,
            [coluna],
            ["id"],
            source_schema=SCHEMA,
            referent_schema=SCHEMA,
            ondelete="RESTRICT",
        )
        op.create_index(f"ix_{CATEGORIAS}_{coluna}", CATEGORIAS, [coluna], schema=SCHEMA)

    # A carga, marcada "Sistema": o gatilho do Histórico grava os tipos, os grupos e as categorias.
    conn = op.get_bind()
    req_id = str(uuid4())
    conn.execute(
        sa.text(
            "SELECT set_config('davinci.ator', :ator, true), set_config('davinci.req', :req, true)"
        ),
        {"ator": ATOR_SISTEMA, "req": req_id},
    )
    n_grupos, n_categorias = carga(conn)
    _evento(conn, req_id, n_grupos, n_categorias)
    conn.execute(
        sa.text("SELECT set_config('davinci.ator', '', true), set_config('davinci.req', '', true)")
    )

    sem_tipo = conn.execute(
        sa.text(f"SELECT count(*) FROM {_t(CATEGORIAS)} WHERE tipo_id IS NULL")
    ).scalar_one()
    if sem_tipo:  # o CHECK de antes não deixa; se acontecer, nada muda
        raise RuntimeError(f"[0711] {sem_tipo} categoria(s) sem tipo conhecido. Nada feito.")
    op.alter_column(CATEGORIAS, "tipo_id", nullable=False, schema=SCHEMA)
    # O nome único passa a olhar o grupo novo (as de dentro de um grupo tinham o mesmo pai: nada
    # repete); `parent_id` e `tipo` ficam guardados, sem FK e sem obrigar.
    op.drop_index(INDICE_NOME, table_name=CATEGORIAS, schema=SCHEMA)
    op.create_index(
        INDICE_NOME,
        CATEGORIAS,
        [sa.text(f"coalesce(grupo_id, '{SEM_GRUPO}'::uuid)"), sa.text("lower(nome)")],
        unique=True,
        schema=SCHEMA,
    )
    op.drop_constraint(FK_PARENT, CATEGORIAS, type_="foreignkey", schema=SCHEMA)
    op.alter_column(CATEGORIAS, "tipo", nullable=True, schema=SCHEMA)
    print(f"[0711] 3 tipos e {n_grupos} grupos criados; {n_categorias} categorias com tipo e grupo")


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    conn = op.get_bind()
    # O grupo em uso sem a categoria sem grupo de mesmo nome ganha uma (o tipo da 1ª de dentro).
    conn.execute(
        sa.text(
            f"INSERT INTO {_t(CATEGORIAS)} (nome, tipo_id, ativa)"
            " SELECT g.nome, (SELECT c.tipo_id FROM "
            f"{_t(CATEGORIAS)} c WHERE c.grupo_id = g.id ORDER BY c.created_at, c.id LIMIT 1),"
            f" g.ativo FROM {_t(GRUPOS)} g"
            f" WHERE EXISTS (SELECT 1 FROM {_t(CATEGORIAS)} c WHERE c.grupo_id = g.id)"
            f" AND NOT EXISTS (SELECT 1 FROM {_t(CATEGORIAS)} p"
            " WHERE p.grupo_id IS NULL AND lower(p.nome) = lower(g.nome))"
        )
    )
    conn.execute(
        sa.text(
            f"UPDATE {_t(CATEGORIAS)} c SET tipo = CASE t.aparece_em WHEN 'pagar' THEN 'despesa'"
            " WHEN 'receber' THEN 'receita' ELSE 'fora_resultado' END"
            f" FROM {_t(TIPOS)} t WHERE t.id = c.tipo_id"
        )
    )
    conn.execute(
        sa.text(
            f"UPDATE {_t(CATEGORIAS)} c SET parent_id = (SELECT p.id FROM {_t(CATEGORIAS)} p"
            f" JOIN {_t(GRUPOS)} g ON lower(g.nome) = lower(p.nome)"
            " WHERE g.id = c.grupo_id AND p.grupo_id IS NULL)"
        )
    )
    op.drop_index(INDICE_NOME, table_name=CATEGORIAS, schema=SCHEMA)
    for coluna, alvo in (("grupo_id", GRUPOS), ("tipo_id", TIPOS)):
        op.drop_index(f"ix_{CATEGORIAS}_{coluna}", table_name=CATEGORIAS, schema=SCHEMA)
        op.drop_constraint(
            op.f(f"fk_{CATEGORIAS}_{coluna}_{alvo}"), CATEGORIAS, type_="foreignkey", schema=SCHEMA
        )
        op.drop_column(CATEGORIAS, coluna, schema=SCHEMA)
    op.create_index(
        INDICE_NOME,
        CATEGORIAS,
        [sa.text(f"coalesce(parent_id, '{SEM_GRUPO}'::uuid)"), sa.text("lower(nome)")],
        unique=True,
        schema=SCHEMA,
    )
    op.create_foreign_key(
        FK_PARENT,
        CATEGORIAS,
        CATEGORIAS,
        ["parent_id"],
        ["id"],
        source_schema=SCHEMA,
        referent_schema=SCHEMA,
        ondelete="RESTRICT",
    )
    op.alter_column(CATEGORIAS, "tipo", nullable=False, schema=SCHEMA)
    op.drop_table(TIPOS, schema=SCHEMA)
    op.drop_table(GRUPOS, schema=SCHEMA)
