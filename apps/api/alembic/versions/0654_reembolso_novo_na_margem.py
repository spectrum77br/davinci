"""A tela Margem passa a descontar o reembolso lançado por Pedidos › Reembolsos

Desde a virada de 11/12/2026 a equipe lança o reembolso na tabela nova (`reembolsos`), e a coluna
Reembolsos e a "Margem pós reembolso" da tela Margem ainda somavam só a antiga (`refunds`).

O QUE FAZ, numa transação só:
(a) cria a view `vw_reembolsos_que_contam` (pedido_bling, valor), a mesma regra de
    services/reembolso_sync.reembolsos_que_contam, onde está o porquê de cada origem:
      - as linhas da tabela antiga, menos a que teve a cópia EXCLUÍDA na tela nova;
      - as lançadas na tela nova (origem 'tela'), só as negativas (o que saiu para o cliente).
    As cópias (migrado, automatico, garantia), o custo da Manutenção e o chamado reembolsado não
    entram: já contam pela tabela antiga ou chegam pelo extrato da plataforma;
(b) troca, nas duas views da Margem e nas duas funções que repetem o texto delas, SÓ a soma
    `reembolso_total` (a do prejuízo, que não desconta de nada, fica como está). O texto é o do
    banco (pg_get_viewdef e pg_proc); sem exatamente 1 trecho em cada uma, PARA (RuntimeError) e
    nada muda.

As colunas, os tipos e a ordem são os mesmos: a cópia `verificar_margem` (SELECT v.*) e quem lê as
views não mudam. Nenhum dado muda aqui: a cópia da Margem é relida sozinha (a cada 30 minutos, os
últimos 20 dias) e os pedidos que já tinham reembolso novo são acertados por
`python -m scripts.reembolsos_recalcular --gravar`.

`SET LOCAL lock_timeout = '5s'`: a releitura da Margem segura as views por uns 20 s; se calhar
junto, a migration desiste sem mudar nada e é só rodar de novo.

DOWNGRADE: volta a soma de antes nas quatro e apaga a view.

Revision ID: 0654_reembolso_novo_na_margem
Revises: 0653_chamado_login_usos
Create Date: 2026-12-15
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos desta migration (schema), sem entrada de fora
import re
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0654_reembolso_novo_na_margem"
down_revision: str | None = "0653_chamado_login_usos"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

CONTAM = "vw_reembolsos_que_contam"
VIEWS = ("vw_conciliacao_margens_marketplace", "vw_conciliacao_margens_marketplace_all")
FUNCOES = ("conciliacao_margens_for_bling_id", "refunds_freight_for_pedido")

# Os padrões aceitam o texto "bonito" do pg_get_viewdef (o da produção) e o com parênteses a mais.
_SOMA_ANTIGA = re.compile(
    r"\(?COALESCE\(sum\(r\.reembolso\),\s*\(?0\)?::double precision\)\)?::numeric"
    r"\s+AS\s+reembolso_total"
)
_SOMA_NOVA = re.compile(
    r"\(\s*SELECT\s+COALESCE\(sum\(q\.valor\),\s*\(?0\)?::numeric\)\s+AS\s+total"
    rf'\s+FROM\s+(?:"?\w+"?\.)?{CONTAM}\s+q'
    r"\s+WHERE\s+\(?q\.pedido_bling\s*=\s*j\.pedido_bling\)?\)\s+AS\s+reembolso_total"
)


def _soma_nova() -> str:
    return (
        "( SELECT COALESCE(sum(q.valor), 0::numeric) AS total"
        f'\n                   FROM "{SCHEMA}".{CONTAM} q'
        "\n                  WHERE q.pedido_bling = j.pedido_bling) AS reembolso_total"
    )


def _trocar(nome: str, texto: str, subir: bool) -> str:
    de = _SOMA_ANTIGA if subir else _SOMA_NOVA
    para = (
        _soma_nova()
        if subir
        else "COALESCE(sum(r.reembolso), 0::double precision)::numeric AS reembolso_total"
    )
    novo, n = de.subn(lambda _m: para, texto)
    if n != 1:
        raise RuntimeError(
            f"0654: {nome} não tem o trecho esperado da soma dos reembolsos ({n} de 1). Nada foi "
            "mudado; confira a definição."
        )
    return novo


def _trocar_todas(subir: bool) -> None:
    """Texto do próprio banco, mandado como está (sem o text() do SQLAlchemy, que leria um
    ":palavra" dentro de um literal como parâmetro)."""
    bind = op.get_bind()
    for view in VIEWS:
        qual = f'"{SCHEMA}".{view}'
        texto = bind.execute(
            sa.text("SELECT pg_get_viewdef(to_regclass(:q), true)"), {"q": qual}
        ).scalar()
        if texto is None:
            print(f"0654: view {qual} não existe; pulada.")
            continue
        corpo = _trocar(view, texto, subir).rstrip().rstrip(";")
        bind.exec_driver_sql(f"CREATE OR REPLACE VIEW {qual} AS {corpo}")
    for funcao in FUNCOES:
        # O CREATE OR REPLACE inteiro vem do banco: o retorno, o STABLE e o search_path ficam.
        texto = bind.execute(
            sa.text(
                "SELECT pg_get_functiondef(p.oid) FROM pg_proc p"
                " JOIN pg_namespace n ON n.oid = p.pronamespace"
                " WHERE n.nspname = :s AND p.proname = :f"
            ),
            {"s": SCHEMA, "f": funcao},
        ).scalar_one_or_none()
        if texto is None:
            print(f"0654: função {SCHEMA}.{funcao} não existe; pulada.")
            continue
        bind.exec_driver_sql(_trocar(funcao, texto, subir))


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    # exec_driver_sql: o ':reembolso' do texto não é um parâmetro.
    op.get_bind().exec_driver_sql(
        f"""
        CREATE VIEW "{SCHEMA}".{CONTAM} AS
        SELECT r.pedido_bling, r.reembolso::numeric(14,2) AS valor
          FROM "{SCHEMA}".refunds r
         WHERE NOT EXISTS (
                 SELECT 1 FROM "{SCHEMA}".reembolsos x
                  WHERE x.origem_ref = 'refund:' || r.id::text || ':reembolso'
                    AND x.excluido_em IS NOT NULL)
        UNION ALL
        SELECT n.pedido_interno, n.valor
          FROM "{SCHEMA}".reembolsos n
         WHERE n.origem = 'tela' AND n.excluido_em IS NULL AND n.valor < 0
        """
    )
    op.execute(
        f'COMMENT ON VIEW "{SCHEMA}".{CONTAM} IS'
        " 'Os reembolsos que descontam do pedido, das duas tabelas e sem repetir. A mesma regra de"
        " services/reembolso_sync.reembolsos_que_contam: mudou lá, muda aqui.'"
    )
    _trocar_todas(subir=True)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    _trocar_todas(subir=False)
    op.execute(f'DROP VIEW "{SCHEMA}".{CONTAM}')
