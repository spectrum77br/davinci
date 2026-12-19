"""Cadastros › Empresas: o nome da conta (apelido) gravado em minúsculas (M-1123)

Pedido do dono (19/12/2026): "Pode colocar tudo em letra minúscula até no cadastro de empresas."
Daqui em diante o servidor grava o apelido em minúsculas e sem espaço nas pontas
(schemas/companies._normalize_company_payload). Esta migração troca os que já estão gravados:
apelido = minúsculas e sem espaço nas pontas (o mesmo strip() do servidor: espaço, TAB, quebra de
linha e espaço não separável) onde for diferente. Em 19/12 eram 24 das 50 empresas (Aguiar, ATLAS,
KFA, Kia, "VR " com espaço no fim...). Nenhuma outra coluna muda: a razão social fica como está
(sai em nota de serviço e em documento), nem CNPJ, I.E., UF, IP, certificado ou os nomes das lojas.

REPETIDA: se o apelido novo de uma empresa já for o de outra (igual depois das minúsculas e das
pontas limpas), essa empresa NÃO é trocada e o nome sai no log ("[0714] não troquei ..."): decidir à mão. Em 19/12
nenhuma ficava repetida ("dream" e "dream 2" são diferentes).

HISTÓRICO: a troca é marcada "Sistema" (o gatilho da tabela grava cada empresa com o antes e o
depois; um evento junta todas), no molde da 0704.

IDEMPOTENTE: rodar de novo não acha nada diferente e não grava nada (nem evento).

TRAVA: `SET LOCAL lock_timeout = '5s'` (UPDATE em companies). Se estourar, nada mudou; é só rodar
de novo.

DOWNGRADE: não volta os nomes (a grafia de antes fica no Histórico, empresa por empresa).

Revision ID: 0714_empresas_apelido_minusculas
Revises: 0710_flex_varredura_tags
Create Date: 2026-12-19
"""

# ruff: noqa: S608 — SQL montado só com o schema e nomes fixos deste arquivo
from collections.abc import Sequence
from uuid import UUID, uuid4

import sqlalchemy as sa

from alembic import op

revision: str = "0714_empresas_apelido_minusculas"
down_revision: str | None = "0710_flex_varredura_tags"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
TABELA = "companies"
ATOR_SISTEMA = str(UUID(int=0))  # o "Sistema" do Histórico (app/historico/sistema.py)


def _limpo(coluna: str) -> str:
    """O apelido em minúsculas e sem espaço nas pontas, como o `str.strip().lower()` do servidor.

    O btrim do Postgres só tira o espaço comum; aqui saem também TAB, quebra de linha e o espaço
    não separável (U+00A0), para a migração e o servidor darem o mesmo nome.
    """
    return f"lower(regexp_replace({coluna}, '^[\\s\\u00a0]+|[\\s\\u00a0]+$', '', 'g'))"


NOVO = _limpo("c.apelido")


def _t(tabela: str) -> str:
    return f'"{SCHEMA}".{tabela}'


# Os SELECTs da simulação (só leem): a simulação na produção roda os mesmos. Montados na hora (o
# teste troca o SCHEMA).
def _repetida() -> str:
    """A empresa `c` cujo apelido novo já é (ou vai ser) o de outra empresa."""
    return (
        f"EXISTS (SELECT 1 FROM {_t(TABELA)} o WHERE o.id <> c.id"
        f" AND {_limpo('o.apelido')} = {NOVO})"
    )


def sql_trocam() -> str:
    return f"SELECT count(*) FROM {_t(TABELA)} c WHERE c.apelido <> {NOVO} AND NOT {_repetida()}"


def sql_repetidas() -> str:
    """Os apelidos (como estão gravados) que mudariam mas ficariam iguais ao de outra empresa."""
    return (
        f"SELECT c.apelido FROM {_t(TABELA)} c WHERE c.apelido <> {NOVO} AND {_repetida()}"
        " ORDER BY c.apelido"
    )


def simular(conn: sa.Connection) -> dict:
    """O que a 0714 faria (só lê): quantas empresas trocam e as que ficam por repetir o nome."""
    return {
        "trocam": conn.execute(sa.text(sql_trocam())).scalar_one(),
        "repetidas": [r[0] for r in conn.execute(sa.text(sql_repetidas()))],
    }


def _sistema(conn: sa.Connection, req_id: str) -> None:
    conn.execute(
        sa.text(
            "SELECT set_config('davinci.ator', :ator, true), set_config('davinci.req', :req, true)"
        ),
        {"ator": ATOR_SISTEMA, "req": req_id},
    )


def _fim_sistema(conn: sa.Connection, req_id: str, acao: str) -> None:
    """O evento "Sistema" com as empresas que o gatilho guardou (como a 0704) e o fim da marca."""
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
                " VALUES (:req, NULL, 'Sistema', 'sistema', 'PATCH', '/api/companies',"
                " '/api/companies', 'Cadastros › Empresas', :acao, 200, :n, :itens)"
            ),
            {"req": req_id, "acao": acao, "n": n, "itens": f"{n} empresa(s)"},
        )
    conn.execute(
        sa.text("SELECT set_config('davinci.ator', '', true), set_config('davinci.req', '', true)")
    )


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    conn = op.get_bind()
    conta = simular(conn)
    for nome in conta["repetidas"]:
        print(f"[0714] não troquei {nome!r}: ficaria com o mesmo nome de outra empresa")
    req_id = str(uuid4())
    _sistema(conn, req_id)
    trocadas = conn.execute(
        sa.text(
            f"UPDATE {_t(TABELA)} c SET apelido = {NOVO}"
            f" WHERE c.apelido <> {NOVO} AND NOT {_repetida()}"
        )
    ).rowcount
    _fim_sistema(
        conn, req_id, "passou o nome da conta das empresas para minúsculas (migração 0714)"
    )
    print(
        f"[0714] empresas com o nome da conta em minúsculas: {trocadas}; "
        f"que ficaram como estavam por repetir o nome: {len(conta['repetidas'])}"
    )


def downgrade() -> None:
    # Não volta os nomes: a grafia de antes de cada empresa está no Histórico ("Sistema").
    pass
