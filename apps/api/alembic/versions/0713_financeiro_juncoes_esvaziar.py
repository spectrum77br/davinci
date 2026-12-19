"""Financeiro: sai a Regra de lançamento; as 7 junções ficam sem empresa, categoria, centro e
parceiro (M-1121)

Pedido do dono (19/12/2026, Prévia 204): "Vamos excluir essa tabela de regras. Vai ficar muito
genérico." Quem cobra o que falta passa a ser a Contas › Pagar (M-1120). A aba, a página e as rotas
GET/PATCH /api/financeiro/juncoes saíram do código; as 7 origens lançam sem ler daqui.

DADOS (marcados "Sistema" no Histórico: o gatilho grava cada linha e um evento junta todas):
- nas 7 linhas de `financeiro_juncoes`, `empresa_padrao_id`, `categoria_id`, `categoria_receber_id`,
  `centro_custo_id` e `parceiro_id` ficam VAZIAS. Sem isso, a categoria, o centro, o parceiro ou a
  empresa usados ali não poderiam ser excluídos (FK RESTRICT) e ninguém veria o porquê.
- NADA mais muda: a tabela, as colunas (vazias), a coluna `regra` (a FONTE dos valores da
  Devolução, da Manutenção e da Conferência), o nome, a empresa_origem e o `atualizado_por` ficam
  como estão. Nenhuma conta muda.

Em 19/12/2026 a produção tinha as 7 linhas com a categoria (e o Reembolsos com a de receber) e sem
empresa, centro nem parceiro: Comissão = Bonificação; Compras e DUIMP = Compras › IMPORTADO;
Conferência = Folha › ENVIOS; Devolução = Folha › PGTO; Manutenção = Conserto; Reembolsos =
Reembolso Cliente (receber: Vendas em marketplace).

Não para por nada: só UPDATE de até 7 linhas. TRAVA: `SET LOCAL lock_timeout = '5s'`; se estourar,
nada mudou; é só rodar de novo.

ORDEM: pode rodar antes ou depois da API nova (a de antes lê as colunas e aceita vazio; a nova não
lê).

DOWNGRADE: devolve os valores que ESTA migration tirou, lidos do Histórico (o "antes" das linhas do
último evento dela; a linha do Histórico tem o nome da junção, que é fixo), só na coluna que
continua vazia e se o cadastro ainda existe (o que foi excluído depois fica vazio). Sem o evento
(rodou sem o Histórico), nada volta.

Revision ID: 0713_financeiro_juncoes_esvaziar
Revises: 0712_financeiro_conta_categorias_bancos
Create Date: 2026-12-19
"""

# ruff: noqa: S608 — SQL montado só com o schema e nomes fixos deste arquivo
from collections.abc import Sequence
from uuid import UUID, uuid4

import sqlalchemy as sa

from alembic import op

revision: str = "0713_financeiro_juncoes_esvaziar"
down_revision: str | None = "0712_financeiro_conta_categorias_bancos"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
TABELA = "financeiro_juncoes"
ATOR_SISTEMA = str(UUID(int=0))  # o "Sistema" do Histórico (app/historico/sistema.py)
# A coluna e a tabela para onde ela aponta (a FK RESTRICT de cada uma).
COLUNAS: tuple[tuple[str, str], ...] = (
    ("empresa_padrao_id", "companies"),
    ("categoria_id", "financeiro_categorias"),
    ("categoria_receber_id", "financeiro_categorias"),
    ("centro_custo_id", "centros_custo"),
    ("parceiro_id", "financeiro_agentes"),
)
ROTA = "/api/financeiro/juncoes"
TELA = "Cadastros › Financeiro › Regra de lançamento"
ACAO = "esvaziou a empresa, a categoria, o centro e o parceiro das junções (migração 0713)"


def _t(tabela: str) -> str:
    return f'"{SCHEMA}".{tabela}'


def _log(texto: str) -> None:
    print(f"[0713 junções] {texto}", flush=True)  # noqa: T201


def _alguma_preenchida() -> str:
    return " OR ".join(f"{c} IS NOT NULL" for c, _t2 in COLUNAS)


def _existe() -> str:
    return "SELECT to_regclass(:nome) IS NOT NULL"


# A simulação (só lê): a simulação na produção roda os mesmos SELECTs.
def sql_preenchidas() -> str:
    return f"SELECT count(*) FROM {_t(TABELA)} WHERE {_alguma_preenchida()}"


def sql_por_coluna() -> str:
    contas = ", ".join(f"count({c})" for c, _t2 in COLUNAS)
    return f"SELECT {contas} FROM {_t(TABELA)}"


def simular(conn: sa.Connection) -> dict:
    """O que a 0713 faria (só lê): quantas linhas mudam e quantas têm cada coluna preenchida."""
    if not conn.execute(sa.text(_existe()), {"nome": _t(TABELA)}).scalar_one():
        return {"tabela": False, "linhas": 0, "por_coluna": {}}
    por_coluna = conn.execute(sa.text(sql_por_coluna())).one()
    return {
        "tabela": True,
        "linhas": conn.execute(sa.text(sql_preenchidas())).scalar_one(),
        "por_coluna": {c: n for (c, _t2), n in zip(COLUNAS, por_coluna, strict=True) if n},
    }


def _sistema(conn: sa.Connection, req_id: str) -> None:
    conn.execute(
        sa.text(
            "SELECT set_config('davinci.ator', :ator, true), set_config('davinci.req', :req, true)"
        ),
        {"ator": ATOR_SISTEMA, "req": req_id},
    )


def _fim_sistema(conn: sa.Connection, req_id: str, acao: str) -> None:
    """O evento "Sistema" com as linhas que o gatilho guardou (como a 0703) e o fim da marca."""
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
                " VALUES (:req, NULL, 'Sistema', 'sistema', 'PATCH', :rota, :rota, :tela, :acao,"
                " 200, :n, :itens)"
            ),
            {
                "req": req_id,
                "rota": ROTA,
                "tela": TELA,
                "acao": acao,
                "n": n,
                "itens": f"{n} junção(ões)",
            },
        )
    conn.execute(
        sa.text("SELECT set_config('davinci.ator', '', true), set_config('davinci.req', '', true)")
    )


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    conn = op.get_bind()
    antes = simular(conn)
    if not antes["tabela"]:
        _log("sem a tabela financeiro_juncoes: nada a fazer.")
        return
    req_id = str(uuid4())
    _sistema(conn, req_id)
    mudou = conn.execute(
        sa.text(
            f"UPDATE {_t(TABELA)} SET "
            + ", ".join(f"{c} = NULL" for c, _t2 in COLUNAS)
            + f" WHERE {_alguma_preenchida()}"
        )
    ).rowcount
    _fim_sistema(conn, req_id, ACAO)
    detalhe = ", ".join(f"{c}: {n}" for c, n in antes["por_coluna"].items()) or "nenhuma"
    _log(f"linhas esvaziadas: {mudou} (preenchidas antes: {detalhe}); a regra do valor não muda.")


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    conn = op.get_bind()
    if not conn.execute(sa.text(_existe()), {"nome": _t(TABELA)}).scalar_one():
        return
    req = conn.execute(
        sa.text(
            f"SELECT req_id FROM {_t('historico_evento')}"
            " WHERE via = 'sistema' AND rota = :rota AND acao = :acao ORDER BY id DESC LIMIT 1"
        ),
        {"rota": ROTA, "acao": ACAO},
    ).scalar_one_or_none()
    if req is None:
        _log("downgrade: sem o evento da 0713 no Histórico; os valores não voltam.")
        return
    req_id = str(uuid4())
    _sistema(conn, req_id)
    voltou = 0
    for coluna, alvo in COLUNAS:
        voltou += conn.execute(
            sa.text(
                f"UPDATE {_t(TABELA)} j SET {coluna} = (h.antes ->> :col)::uuid"
                f" FROM {_t('historico_alteracao')} h"
                f" WHERE h.req_id = :req AND h.tabela = '{TABELA}' AND h.operacao = 'U'"
                " AND h.rotulo = j.nome AND h.antes ? :col"
                f" AND jsonb_typeof(h.antes -> :col) = 'string' AND j.{coluna} IS NULL"
                f" AND EXISTS (SELECT 1 FROM {_t(alvo)} a WHERE a.id = (h.antes ->> :col)::uuid)"
            ),
            {"col": coluna, "req": req},
        ).rowcount
    _fim_sistema(conn, req_id, "devolveu a empresa, a categoria, o centro e o parceiro das junções")
    _log(f"downgrade: {voltou} valor(es) devolvido(s).")
