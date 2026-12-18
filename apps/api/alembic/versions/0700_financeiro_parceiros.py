"""Cadastros › Financeiro › Parceiro: Fornecedor e Cliente viram um cadastro só (M-1099, 18/12/2026)

Pedido do dono (Financeiro passo 3, prévias 189/190): o `papel` de `financeiro_agentes` deixa de
separar os cadastros. O parceiro ganha `ativo` e a Empresa do grupo (`company_id`).

DADOS (marcados "Sistema" no Histórico: o gatilho grava cada linha e um evento junta tudo):
1. Tarefas da Contas › Gerente: a tarefa "Só fornecedores" / "Só clientes" SEM nomes marcados passa
   a ter marcados os parceiros daquele papel (lidos ANTES da junção); depois toda tarefa fica
   "todos" (a lista de nomes é o que vale).
2. Junção: dois cadastros são o mesmo parceiro quando têm o MESMO CPF/CNPJ, ou o mesmo nome (sem
   diferenciar maiúscula) e o CPF/CNPJ igual ou faltando em um. Fica o que tem os dados de
   pagamento (empate: o do papel fornecedor, depois o mais antigo); os campos vazios dele vêm do
   outro (CPF/CNPJ com o Tipo e a Inscrição juntos; os dados de pagamento em bloco, nunca
   misturados). Antes de apagar a sobra, o que apontava para ela passa a apontar para o que fica:
   financeiro_contas.agente_id, equipes.fornecedor_id, produto_tag_fornecedores.fornecedor_id,
   import_lotes.fornecedor_id e cotacao_itens.fornecedor_id (estas três são SET NULL: sem repontar,
   perderiam o fornecedor) e pricing_tarefas.agente_ids (array_replace, sem repetir).
3. PARA (nada muda) se houver nome igual com CPF/CNPJ diferentes, listando os ids: o dono resolve
   antes. Também para se alguma chave nova apontar para a tabela fora da lista acima.

ESTRUTURA:
- saem o CHECK do papel (o nome é lido do banco) e os índices únicos (papel, lower(nome)) e
  (papel, documento); entram os únicos em lower(nome) e em documento (WHERE documento IS NOT NULL);
- `papel` aceita vazio (fica só como informação);
- `ativo` (boolean, padrão true) e `company_id` (FK companies, RESTRICT, com índice);
- pricing_tarefas: o CHECK `agente_tipo` passa a aceitar só 'todos'.

TRAVA: `SET LOCAL lock_timeout = '5s'` (as tabelas têm poucas linhas; presa por alguém, desiste).

DOWNGRADE: recusa (a junção apaga cadastros e não tem volta).

Revision ID: 0700_financeiro_parceiros
Revises: 0699_financeiro_categorias
Create Date: 2026-12-18
"""

# ruff: noqa: S608 — SQL montado só com o schema e nomes fixos deste arquivo (e o nome do CHECK lido
# do pg_constraint, entre aspas)
from collections.abc import Sequence
from uuid import UUID, uuid4

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0700_financeiro_parceiros"
down_revision: str | None = "0699_financeiro_categorias"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
AGENTES = "financeiro_agentes"
TAREFAS = "pricing_tarefas"

# Quem aponta para o parceiro (tabela, coluna). Repontados antes de apagar a sobra.
REPONTAR: tuple[tuple[str, str], ...] = (
    ("financeiro_contas", "agente_id"),
    ("equipes", "fornecedor_id"),
    ("produto_tag_fornecedores", "fornecedor_id"),
    ("import_lotes", "fornecedor_id"),
    ("cotacao_itens", "fornecedor_id"),
)

CAMPOS_SIMPLES = ("endereco", "email", "telefone", "contato", "modelo_id")
PAGAMENTO = ("forma_pagamento", "chave_pix", "banco", "agencia", "conta")
COLUNAS = (
    "id",
    "papel",
    "nome",
    "tipo_pessoa",
    "documento",
    "inscricao_estadual",
    *CAMPOS_SIMPLES,
    *PAGAMENTO,
    "created_at",
)

ATOR_SISTEMA = str(UUID(int=0))  # o "Sistema" do Histórico (app/historico/sistema.py)


def _t(tabela: str) -> str:
    return f'"{SCHEMA}".{tabela}'


def _com_pagamento(a: dict) -> bool:
    """A regra de FinanceiroAgente.com_dados_de_pagamento."""
    if not a["documento"]:
        return False
    if a["forma_pagamento"] == "pix":
        return bool(a["chave_pix"])
    if a["forma_pagamento"] == "transferencia":
        return bool(a["banco"] and a["agencia"] and a["conta"])
    return False


def _preferencia(a: dict) -> tuple:
    """Quem fica: com dados de pagamento, depois o do papel fornecedor, depois o mais antigo."""
    return (
        not _com_pagamento(a),
        a["papel"] != "fornecedor",
        a["created_at"],
        str(a["id"]),
    )


def _ligados(a: dict, b: dict) -> bool:
    doc_a, doc_b = a["documento"], b["documento"]
    if doc_a and doc_a == doc_b:
        return True
    return a["nome"].lower() == b["nome"].lower() and (not doc_a or not doc_b or doc_a == doc_b)


def conflitos(agentes: list[dict]) -> list[tuple[str, str]]:
    """Os pares com o mesmo nome e CPF/CNPJ diferentes (ids, em ordem)."""
    saida = []
    for i, a in enumerate(agentes):
        for b in agentes[i + 1 :]:
            if (
                a["nome"].lower() == b["nome"].lower()
                and a["documento"]
                and b["documento"]
                and a["documento"] != b["documento"]
            ):
                saida.append(tuple(sorted((str(a["id"]), str(b["id"])))))
    return sorted(saida)


def grupos(agentes: list[dict]) -> list[list[dict]]:
    """Os grupos a juntar (2 ou mais), cada um com o que fica primeiro."""
    pai = {a["id"]: a["id"] for a in agentes}

    def raiz(x):
        while pai[x] != x:
            pai[x] = pai[pai[x]]
            x = pai[x]
        return x

    for i, a in enumerate(agentes):
        for b in agentes[i + 1 :]:
            if _ligados(a, b):
                ra, rb = raiz(a["id"]), raiz(b["id"])
                if ra != rb:
                    pai[rb] = ra
    juntos: dict = {}
    for a in agentes:
        juntos.setdefault(raiz(a["id"]), []).append(a)
    saida = [sorted(g, key=_preferencia) for g in juntos.values() if len(g) > 1]
    for g in saida:
        docs = {a["documento"] for a in g if a["documento"]}
        if len(docs) > 1:  # não acontece sem um conflito de nome; por garantia, não junta
            raise RuntimeError(
                "[0700] PAROU: um grupo com CPF/CNPJ diferentes: "
                + ", ".join(str(a["id"]) for a in g)
                + ". Nada foi mudado."
            )
    return sorted(saida, key=lambda g: str(g[0]["id"]))


def juntado(g: list[dict]) -> dict:
    """Os campos do que fica, com os vazios preenchidos pelos outros (na ordem de preferência)."""
    fica = dict(g[0])
    outros = g[1:]
    com_doc = next((o for o in outros if o["documento"]), None)
    if not fica["documento"] and com_doc is not None:
        # O CPF/CNPJ vem com o Tipo dele (CNPJ não vira CPF).
        fica["documento"] = com_doc["documento"]
        fica["tipo_pessoa"] = com_doc["tipo_pessoa"]
    if not fica["tipo_pessoa"]:
        fica["tipo_pessoa"] = next((o["tipo_pessoa"] for o in outros if o["tipo_pessoa"]), None)
    if fica["tipo_pessoa"] == "PJ":
        if not fica["inscricao_estadual"]:
            fica["inscricao_estadual"] = next(
                (
                    o["inscricao_estadual"]
                    for o in outros
                    if o["inscricao_estadual"] and o["tipo_pessoa"] == "PJ"
                ),
                None,
            )
    else:
        fica["inscricao_estadual"] = None
    for c in CAMPOS_SIMPLES:
        if not fica[c]:
            fica[c] = next((o[c] for o in outros if o[c]), None)
    if not fica["forma_pagamento"]:
        doador = next((o for o in outros if o["forma_pagamento"]), None)
        if doador is not None:
            for c in PAGAMENTO:
                fica[c] = doador[c]
    return fica


def _chaves_para_agentes(conn: sa.Connection) -> set[tuple[str, str]]:
    linhas = conn.execute(
        sa.text(
            "SELECT cl.relname, a.attname FROM pg_constraint co"
            " JOIN pg_class cl ON cl.oid = co.conrelid"
            " JOIN pg_attribute a ON a.attrelid = co.conrelid AND a.attnum = ANY (co.conkey)"
            " WHERE co.contype = 'f' AND co.confrelid = CAST(:t AS regclass)"
        ),
        {"t": _t(AGENTES)},
    ).all()
    return {(r[0], r[1]) for r in linhas if r[0] != AGENTES}


def _tarefas(conn: sa.Connection) -> int:
    """A tarefa "Só fornecedores"/"Só clientes" sem nomes ganha os do papel; depois todas
    'todos'."""
    n = conn.execute(
        sa.text(
            f"UPDATE {_t(TAREFAS)} t SET agente_ids = coalesce(("
            f"  SELECT array_agg(a.id ORDER BY lower(a.nome), a.id) FROM {_t(AGENTES)} a"
            "   WHERE a.papel = t.agente_tipo), '{}')"
            " WHERE t.agente_tipo IN ('fornecedor', 'cliente') AND cardinality(t.agente_ids) = 0"
        )
    ).rowcount
    n += conn.execute(
        sa.text(f"UPDATE {_t(TAREFAS)} SET agente_tipo = 'todos' WHERE agente_tipo <> 'todos'")
    ).rowcount
    return n


def _juntar(conn: sa.Connection, g: list[dict]) -> None:
    fica = juntado(g)
    for sobra in g[1:]:
        par = {"fica": fica["id"], "sobra": sobra["id"]}
        for tabela, coluna in REPONTAR:
            conn.execute(
                sa.text(f"UPDATE {_t(tabela)} SET {coluna} = :fica WHERE {coluna} = :sobra"), par
            )
        conn.execute(
            sa.text(
                f"UPDATE {_t(TAREFAS)} SET agente_ids = array_replace(agente_ids, :sobra, :fica)"
                " WHERE :sobra = ANY (agente_ids)"
            ),
            par,
        )
    # Sem repetir o mesmo parceiro na tarefa (a ordem de quem já estava fica).
    conn.execute(
        sa.text(
            f"UPDATE {_t(TAREFAS)} SET agente_ids = ARRAY("
            "  SELECT u.x FROM unnest(agente_ids) WITH ORDINALITY AS u(x, n)"
            "  GROUP BY u.x ORDER BY min(u.n))"
            " WHERE :fica = ANY (agente_ids)"
            " AND cardinality(agente_ids) <> (SELECT count(DISTINCT x) FROM unnest(agente_ids) x)"
        ),
        {"fica": fica["id"]},
    )
    # A sobra sai ANTES de o que fica receber o CPF/CNPJ dela (os índices únicos ainda são por
    # papel).
    conn.execute(
        sa.text(f"DELETE FROM {_t(AGENTES)} WHERE id = ANY (:ids)"),
        {"ids": [s["id"] for s in g[1:]]},
    )
    mudou = {
        c: fica[c]
        for c in ("tipo_pessoa", "documento", "inscricao_estadual", *CAMPOS_SIMPLES, *PAGAMENTO)
        if fica[c] != g[0][c]
    }
    if mudou:
        conn.execute(
            sa.text(
                f"UPDATE {_t(AGENTES)} SET "
                + ", ".join(f"{c} = :{c}" for c in mudou)
                + ", updated_at = now() WHERE id = :id"
            ),
            {**mudou, "id": fica["id"]},
        )


def _evento(conn: sa.Connection, req_id: str, juntados: int) -> None:
    """O evento "Sistema" com as alterações que o gatilho guardou (como historico/sistema.py)."""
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
            " VALUES (:req, NULL, 'Sistema', 'sistema', 'POST', '/api/financeiro/parceiros',"
            " '/api/financeiro/parceiros', 'Cadastros › Financeiro › Parceiro', :acao, 200, :n,"
            " :itens)"
        ),
        {
            "req": req_id,
            "acao": "juntou Fornecedor e Cliente no Parceiro (migração 0700)",
            "n": n,
            "itens": f"{juntados} parceiro(s) juntado(s)",
        },
    )


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    conn = op.get_bind()

    fora = _chaves_para_agentes(conn) - set(REPONTAR)
    if fora:
        raise RuntimeError(
            f"[0700] PAROU: chave para {AGENTES} fora da lista de repontar: {sorted(fora)}."
            " Nada foi mudado."
        )
    agentes = [
        dict(r._mapping)
        for r in conn.execute(
            sa.text(f"SELECT {', '.join(COLUNAS)} FROM {_t(AGENTES)} ORDER BY created_at, id")
        )
    ]
    if pares := conflitos(agentes):
        raise RuntimeError(
            f"[0700] PAROU: {len(pares)} par(es) com o mesmo nome e CPF/CNPJ diferentes (ids: "
            + "; ".join(f"{a} × {b}" for a, b in pares)
            + "). O dono resolve no cadastro antes. Nada foi mudado."
        )
    juntar = grupos(agentes)

    # Marca a transação como "Sistema": o gatilho do Histórico grava cada linha mudada.
    req_id = str(uuid4())
    conn.execute(
        sa.text(
            "SELECT set_config('davinci.ator', :ator, true), set_config('davinci.req', :req, true)"
        ),
        {"ator": ATOR_SISTEMA, "req": req_id},
    )
    tarefas = _tarefas(conn)
    for g in juntar:
        _juntar(conn, g)
    _evento(conn, req_id, sum(len(g) - 1 for g in juntar))
    # Daqui em diante (e nas migrações seguintes desta rodada) nada vai ao Histórico.
    conn.execute(
        sa.text("SELECT set_config('davinci.ator', '', true), set_config('davinci.req', '', true)")
    )
    print(
        f"[0700] parceiros: {len(agentes)} cadastros, {len(juntar)} grupo(s) juntado(s),"
        f" {sum(len(g) - 1 for g in juntar)} sobra(s) apagada(s); tarefas mudadas: {tarefas}"
    )

    # O CHECK do papel, pelo nome que está no banco.
    for (nome,) in conn.execute(
        sa.text(
            "SELECT conname FROM pg_constraint WHERE conrelid = CAST(:t AS regclass)"
            " AND contype = 'c' AND pg_get_constraintdef(oid) ~ '\\mpapel\\M'"
        ),
        {"t": _t(AGENTES)},
    ).all():
        op.execute(f'ALTER TABLE {_t(AGENTES)} DROP CONSTRAINT "{nome}"')
    op.execute(f'DROP INDEX IF EXISTS "{SCHEMA}".uq_financeiro_agentes_papel_nome')
    op.execute(f'DROP INDEX IF EXISTS "{SCHEMA}".uq_financeiro_agentes_papel_documento')
    op.alter_column(AGENTES, "papel", existing_type=sa.Text(), nullable=True, schema=SCHEMA)
    op.create_index(
        "uq_financeiro_agentes_nome", AGENTES, [sa.text("lower(nome)")], unique=True, schema=SCHEMA
    )
    op.create_index(
        "uq_financeiro_agentes_documento",
        AGENTES,
        ["documento"],
        unique=True,
        schema=SCHEMA,
        postgresql_where=sa.text("documento IS NOT NULL"),
    )
    op.add_column(
        AGENTES,
        sa.Column("ativo", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        schema=SCHEMA,
    )
    op.add_column(
        AGENTES,
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=True),
        schema=SCHEMA,
    )
    op.create_foreign_key(
        op.f("fk_financeiro_agentes_company_id_companies"),
        AGENTES,
        "companies",
        ["company_id"],
        ["id"],
        source_schema=SCHEMA,
        referent_schema=SCHEMA,
        ondelete="RESTRICT",
    )
    op.create_index("ix_financeiro_agentes_company_id", AGENTES, ["company_id"], schema=SCHEMA)

    # Tarefa: o Agente é sempre "todos" (a lista de nomes marcados é o que vale).
    op.execute(
        f'ALTER TABLE {_t(TAREFAS)} DROP CONSTRAINT IF EXISTS "ck_pricing_tarefas_agente_tipo"'
    )
    op.create_check_constraint(
        op.f("ck_pricing_tarefas_agente_tipo"), TAREFAS, "agente_tipo = 'todos'", schema=SCHEMA
    )


def downgrade() -> None:
    raise RuntimeError(
        "[0700] não desce: a junção apagou cadastros repetidos e o papel deixou de separar (o"
        " Histórico tem o antes). Nada feito."
    )
