"""Cadastros › Financeiro › Parceiro modelo: sem papel, com a Categoria sugerida (M-1100)

Pedido do dono (Financeiro passo 3, prévias 189/190): Cliente modelo e Fornecedor modelo viram UM
cadastro, o Parceiro modelo (`financeiro_agente_modelos` sem `papel`), com a Categoria sugerida.

DADOS (NÃO vão ao Histórico: a migration não marca `davinci.ator`, como a 0634 e a 0648; a junção e
a carga ficam no log do alembic):
1. Junção: modelos com o mesmo nome (sem diferenciar maiúscula) viram um. Fica o do papel
   fornecedor (empate: o mais antigo); `financeiro_agentes.modelo_id` da sobra passa para o que
   fica (a FK é RESTRICT) e só então a sobra sai. PARA (nada muda) se outra chave apontar para os
   modelos.
2. Carga: o modelo "fabricante" ganha a Categoria sugerida IMPORTADO do grupo Compras (pelo nome e
   pelo nome do grupo). Não achou (a categoria, o grupo ou o modelo): fica vazio e a linha do log
   diz.

ESTRUTURA:
- saem o CHECK do papel (o nome é lido do banco), o índice único (papel, lower(nome)) e a coluna
  `papel`; entra o único `uq_financeiro_agente_modelos_nome` em lower(nome);
- `categoria_id` (uuid, opcional) = "Categoria sugerida", FK financeiro_categorias(id) ON DELETE
  RESTRICT, com índice.

O gatilho do Histórico da tabela (0675) continua.

TRAVA: `SET LOCAL lock_timeout = '5s'` (como a 0675).

DOWNGRADE: recusa (a junção apaga modelos e o papel some).

Revision ID: 0701_financeiro_parceiro_modelos
Revises: 0700_financeiro_parceiros
Create Date: 2026-12-18
"""

# ruff: noqa: S608 — SQL montado só com o schema e nomes fixos deste arquivo (e o nome do CHECK lido
# do pg_constraint, entre aspas)
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0701_financeiro_parceiro_modelos"
down_revision: str | None = "0700_financeiro_parceiros"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
MODELOS = "financeiro_agente_modelos"
AGENTES = "financeiro_agentes"
CATEGORIAS = "financeiro_categorias"

# Quem aponta para o modelo (tabela, coluna): repontado antes de apagar a sobra.
REPONTAR: tuple[tuple[str, str], ...] = ((AGENTES, "modelo_id"),)

# A carga: o modelo e a categoria (nome, nome do grupo).
MODELO_DA_CARGA = "fabricante"
CATEGORIA_DA_CARGA = ("IMPORTADO", "Compras")


def _t(tabela: str) -> str:
    return f'"{SCHEMA}".{tabela}'


def _preferencia(m: dict) -> tuple:
    """Quem fica: o do papel fornecedor, depois o mais antigo."""
    return (m["papel"] != "fornecedor", m["created_at"], str(m["id"]))


def grupos(modelos: list[dict]) -> list[list[dict]]:
    """Os grupos com mais de um modelo de mesmo lower(nome); o primeiro de cada um é o que fica."""
    por_nome: dict[str, list[dict]] = {}
    for m in modelos:
        por_nome.setdefault(m["nome"].strip().lower(), []).append(m)
    return [sorted(g, key=_preferencia) for _, g in sorted(por_nome.items()) if len(g) > 1]


def _chaves_para_modelos(conn: sa.Connection) -> set[tuple[str, str]]:
    linhas = conn.execute(
        sa.text(
            "SELECT cl.relname, a.attname FROM pg_constraint co"
            " JOIN pg_class cl ON cl.oid = co.conrelid"
            " JOIN pg_attribute a ON a.attrelid = co.conrelid AND a.attnum = ANY (co.conkey)"
            " WHERE co.contype = 'f' AND co.confrelid = CAST(:t AS regclass)"
        ),
        {"t": _t(MODELOS)},
    ).all()
    return {(r[0], r[1]) for r in linhas}


def _juntar(conn: sa.Connection, grupo: list[dict]) -> int:
    """Reponta os parceiros das sobras para o que fica e apaga as sobras. Devolve os repontados."""
    fica, *sobras = grupo
    ids = [s["id"] for s in sobras]
    n = conn.execute(
        sa.text(
            f"UPDATE {_t(AGENTES)} SET modelo_id = :fica, updated_at = now()"
            " WHERE modelo_id = ANY(:ids)"
        ),
        {"fica": fica["id"], "ids": ids},
    ).rowcount
    conn.execute(sa.text(f"DELETE FROM {_t(MODELOS)} WHERE id = ANY(:ids)"), {"ids": ids})
    return n or 0


def _carga(conn: sa.Connection) -> str:
    """O modelo "fabricante" → Compras › IMPORTADO. Devolve a linha do log."""
    nome, grupo = CATEGORIA_DA_CARGA
    achadas = conn.execute(
        sa.text(
            f"SELECT c.id FROM {_t(CATEGORIAS)} c JOIN {_t(CATEGORIAS)} g ON g.id = c.parent_id"
            " WHERE lower(c.nome) = lower(:nome) AND lower(g.nome) = lower(:grupo)"
            " ORDER BY c.created_at, c.id"
        ),
        {"nome": nome, "grupo": grupo},
    ).all()
    if not achadas:
        return (
            f"categoria {grupo} › {nome} não encontrada: o modelo “{MODELO_DA_CARGA}” fica sem"
            " Categoria sugerida"
        )
    n = conn.execute(
        sa.text(
            f"UPDATE {_t(MODELOS)} SET categoria_id = :cat"
            " WHERE lower(nome) = lower(:modelo) AND categoria_id IS NULL"
        ),
        {"cat": achadas[0][0], "modelo": MODELO_DA_CARGA},
    ).rowcount
    if not n:
        return f"modelo “{MODELO_DA_CARGA}” não encontrado: nenhuma Categoria sugerida gravada"
    return f"modelo “{MODELO_DA_CARGA}” → {grupo} › {nome}"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    conn = op.get_bind()

    fora = _chaves_para_modelos(conn) - set(REPONTAR)
    if fora:
        raise RuntimeError(
            f"[0701] PAROU: chave para {MODELOS} fora da lista de repontar: {sorted(fora)}."
            " Nada foi mudado."
        )
    modelos = [
        dict(r._mapping)
        for r in conn.execute(
            sa.text(
                f"SELECT id, papel, nome, created_at FROM {_t(MODELOS)} ORDER BY created_at, id"
            )
        )
    ]
    juntar = grupos(modelos)
    repontados = sum(_juntar(conn, g) for g in juntar)
    print(
        f"[0701] parceiro modelo: {len(modelos)} modelos, {len(juntar)} grupo(s) juntado(s),"
        f" {sum(len(g) - 1 for g in juntar)} sobra(s) apagada(s), {repontados} parceiro(s)"
        " repontado(s)"
    )

    # O CHECK do papel, pelo nome que está no banco; o índice único (papel, nome); a coluna.
    for (nome,) in conn.execute(
        sa.text(
            "SELECT conname FROM pg_constraint WHERE conrelid = CAST(:t AS regclass)"
            " AND contype = 'c' AND pg_get_constraintdef(oid) ~ '\\mpapel\\M'"
        ),
        {"t": _t(MODELOS)},
    ).all():
        op.execute(f'ALTER TABLE {_t(MODELOS)} DROP CONSTRAINT "{nome}"')
    op.execute(f'DROP INDEX IF EXISTS "{SCHEMA}".uq_financeiro_agente_modelos_papel_nome')
    op.drop_column(MODELOS, "papel", schema=SCHEMA)
    op.create_index(
        "uq_financeiro_agente_modelos_nome",
        MODELOS,
        [sa.text("lower(nome)")],
        unique=True,
        schema=SCHEMA,
    )

    op.add_column(
        MODELOS,
        sa.Column("categoria_id", postgresql.UUID(as_uuid=True), nullable=True),
        schema=SCHEMA,
    )
    op.create_foreign_key(
        op.f("fk_financeiro_agente_modelos_categoria_id_financeiro_categorias"),
        MODELOS,
        CATEGORIAS,
        ["categoria_id"],
        ["id"],
        source_schema=SCHEMA,
        referent_schema=SCHEMA,
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_financeiro_agente_modelos_categoria_id", MODELOS, ["categoria_id"], schema=SCHEMA
    )

    print(f"[0701] carga: {_carga(conn)}")


def downgrade() -> None:
    raise RuntimeError(
        "[0701] não desce: a junção apagou modelos repetidos e o papel saiu da tabela. Nada feito."
    )
