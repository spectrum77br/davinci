"""Financeiro › Contas: a origem + origem_id das contas antigas e o índice que não deixa duplicar
(M-1107)

Pedido do dono (Financeiro passo 3, 18/12/2026, prévias 189/190). As junções lançam pela porta única
(services/financeiro_lancar.criar_conta) com a origem e o id do que gerou a conta (`origem_id`).

DADOS (antes do índice; marcados "Sistema" no Histórico — o gatilho da tabela grava cada conta e um
evento junta todas):
- a conta do Fechar lote de antes, origem 'importacao_lote:<id do lote>', vira origem 'compras' +
  origem_id = <id do lote> (só com um id de verdade depois do ':'; a torta fica como está e o log
  diz quantas);
- a conta de reembolso (origem 'reembolso') ganha origem_id = reembolso_id.
Nenhuma outra coluna muda; nenhuma conta é criada nem apagada.

ESTRUTURA: índice único parcial `uq_financeiro_contas_origem_id` em
(origem, origem_id, tipo, COALESCE(parcela_numero, 0)) WHERE origem_id IS NOT NULL — o 2º lançamento
do mesmo origem + origem_id não entra (as parcelas de um lançamento têm números diferentes).

PARA ("[0704] PAROU", nada muda) se, depois de trocar os dados, duas contas caírem na mesma chave do
índice (seria um lançamento em dobro de antes: decidir antes, à mão).

TRAVA: `SET LOCAL lock_timeout = '5s'` (UPDATE e CREATE INDEX em financeiro_contas). Se estourar,
nada mudou; é só rodar de novo.

DOWNGRADE: tira o índice e devolve os dados como eram (Compras volta a 'importacao_lote:<id>' sem
origem_id; o reembolso fica sem origem_id), também marcado "Sistema".

Revision ID: 0704_financeiro_contas_origem_id
Revises: 0703_financeiro_juncoes
Create Date: 2026-12-18
"""

# ruff: noqa: S608 — SQL montado só com o schema e nomes fixos deste arquivo
from collections.abc import Sequence
from uuid import UUID, uuid4

import sqlalchemy as sa

from alembic import op

revision: str = "0704_financeiro_contas_origem_id"
down_revision: str | None = "0703_financeiro_juncoes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
TABELA = "financeiro_contas"
INDICE = "uq_financeiro_contas_origem_id"
ATOR_SISTEMA = str(UUID(int=0))  # o "Sistema" do Histórico (app/historico/sistema.py)
ANTIGA = "importacao_lote:"
UUID_RE = "^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
CHAVE_DO_INDICE = "origem, origem_id, tipo, COALESCE(parcela_numero, 0)"


def _t(tabela: str) -> str:
    return f'"{SCHEMA}".{tabela}'


# Os SELECTs da simulação (só leem): a simulação na produção roda os mesmos. Montados na hora (o
# teste troca o SCHEMA).
_DO_LOTE = f"origem LIKE '{ANTIGA}%' AND substr(origem, {len(ANTIGA) + 1})"


def sql_compras() -> str:
    return f"SELECT count(*) FROM {_t(TABELA)} WHERE {_DO_LOTE} ~ '{UUID_RE}'"


def sql_compras_tortas() -> str:
    return f"SELECT count(*) FROM {_t(TABELA)} WHERE {_DO_LOTE} !~ '{UUID_RE}'"


def sql_reembolsos() -> str:
    return (
        f"SELECT count(*) FROM {_t(TABELA)} WHERE origem = 'reembolso'"
        " AND reembolso_id IS NOT NULL AND origem_id IS NULL"
    )


def sql_repetidas() -> str:
    """As chaves do índice que ficariam repetidas DEPOIS da troca (a origem e o id já trocados)."""
    lote = f"{_DO_LOTE} ~ '{UUID_RE}'"
    return (
        "SELECT o, oid, tipo, p, count(*) FROM ("
        f" SELECT CASE WHEN {lote} THEN 'compras' ELSE origem END AS o,"
        f" CASE WHEN {lote} THEN substr(origem, {len(ANTIGA) + 1})::uuid"
        " WHEN origem = 'reembolso' AND origem_id IS NULL THEN reembolso_id"
        " ELSE origem_id END AS oid,"
        " tipo, COALESCE(parcela_numero, 0) AS p"
        f" FROM {_t(TABELA)}) x"
        " WHERE oid IS NOT NULL GROUP BY o, oid, tipo, p HAVING count(*) > 1"
    )


def simular(conn: sa.Connection) -> dict:
    """O que a 0704 faria (só lê): quantas contas de Compras e de reembolso mudam, quantas antigas
    tortas ficam e as chaves do índice que repetiriam."""
    return {
        "compras": conn.execute(sa.text(sql_compras())).scalar_one(),
        "compras_tortas": conn.execute(sa.text(sql_compras_tortas())).scalar_one(),
        "reembolsos": conn.execute(sa.text(sql_reembolsos())).scalar_one(),
        "repetidas": [tuple(r) for r in conn.execute(sa.text(sql_repetidas()))],
    }


def _sistema(conn: sa.Connection, req_id: str) -> None:
    conn.execute(
        sa.text(
            "SELECT set_config('davinci.ator', :ator, true), set_config('davinci.req', :req, true)"
        ),
        {"ator": ATOR_SISTEMA, "req": req_id},
    )


def _fim_sistema(conn: sa.Connection, req_id: str, acao: str) -> None:
    """O evento "Sistema" com as contas que o gatilho guardou (como a 0703) e o fim da marca."""
    n = conn.execute(
        sa.text(f"SELECT count(*) FROM {_t('historico_alteracao')} WHERE req_id = :req"),
        {"req": req_id},
    ).scalar_one()
    if n:
        conn.execute(
            sa.text(
                f"INSERT INTO {_t('historico_evento')}"
                " (req_id, ator_id, ator_nome, via, metodo, rota, caminho, tela, acao, status,"
                " n_alteracoes, itens_texto)"
                " VALUES (:req, NULL, 'Sistema', 'sistema', 'PATCH', '/api/financeiro/contas',"
                " '/api/financeiro/contas', 'Financeiro › Contas', :acao, 200, :n, :itens)"
            ),
            {"req": req_id, "acao": acao, "n": n, "itens": f"{n} conta(s)"},
        )
    conn.execute(
        sa.text("SELECT set_config('davinci.ator', '', true), set_config('davinci.req', '', true)")
    )


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    conn = op.get_bind()
    conta = simular(conn)
    if conta["repetidas"]:
        raise RuntimeError(
            f"[0704] PAROU: {len(conta['repetidas'])} chave(s) do índice ficariam repetidas"
            f" (origem, id, tipo, parcela): {conta['repetidas'][:5]}. Nada feito."
        )
    req_id = str(uuid4())
    _sistema(conn, req_id)
    conn.execute(
        sa.text(
            f"UPDATE {_t(TABELA)} SET origem = 'compras',"
            f" origem_id = substr(origem, {len(ANTIGA) + 1})::uuid"
            f" WHERE {_DO_LOTE} ~ '{UUID_RE}'"
        )
    )
    conn.execute(
        sa.text(
            f"UPDATE {_t(TABELA)} SET origem_id = reembolso_id WHERE origem = 'reembolso'"
            " AND reembolso_id IS NOT NULL AND origem_id IS NULL"
        )
    )
    _fim_sistema(
        conn, req_id, "ligou as contas antigas de Compras e de reembolso à origem (migração 0704)"
    )
    op.execute(
        f"CREATE UNIQUE INDEX {INDICE} ON {_t(TABELA)} ({CHAVE_DO_INDICE})"
        " WHERE origem_id IS NOT NULL"
    )
    print(
        f"[0704] contas de Compras ligadas ao lote: {conta['compras']}; de reembolso: "
        f"{conta['reembolsos']}; antigas de Compras sem id de lote (ficam): "
        f"{conta['compras_tortas']}"
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    conn = op.get_bind()
    op.execute(f'DROP INDEX IF EXISTS "{SCHEMA}".{INDICE}')
    req_id = str(uuid4())
    _sistema(conn, req_id)
    conn.execute(
        sa.text(
            f"UPDATE {_t(TABELA)} SET origem = '{ANTIGA}' || origem_id::text, origem_id = NULL"
            " WHERE origem = 'compras' AND origem_id IS NOT NULL"
        )
    )
    conn.execute(
        sa.text(
            f"UPDATE {_t(TABELA)} SET origem_id = NULL"
            " WHERE origem = 'reembolso' AND origem_id = reembolso_id"
        )
    )
    _fim_sistema(conn, req_id, "devolveu a origem antiga das contas (migração 0704 desfeita)")
