"""Pedidos › Devolução: o Financeiro por pedido e os finalizados até 30/11 (M-867, 14/12/2026)

Pedido do dono (Prévia 154, parte A, aprovada em 14/12/2026): na aba Devolução do Pedidos, lançar
uma conta a pagar com os pedidos marcados (R$ 12,00 cada). As devoluções até 30/11/2026 não são
pagas por aqui: ficam "Finalizado". Ver `app/models/devolucao_financeiro.py`.

ESTRUTURA (só aditiva): a tabela `devolucao_pedido_financeiro`, única por (pedido_bling, bling_id),
com a conta (CASCADE: excluir a conta solta os pedidos) OU o "finalizado sem conta", nunca os dois.

CARGA (`carregar`): marca "finalizado sem conta" todo pedido da Devolução com o 1º lançamento antes
de 01/12/2026 00:00 de Brasília, de qualquer situação (o que ainda espera e só se resolver em
dezembro também não vira conta). O pedido de cada peça é o `peca_bling_id`; sem ele, o do espelho
com o número e a data mais nova que não passa do lançamento. Só INSERT, com ON CONFLICT DO NOTHING:
rodar de novo não muda nada, e nenhuma outra tabela é tocada. O log diz o total e quantos estão em
Resolvido, Manutenção e Problemas com peça desde 01/06/2026.

DOWNGRADE: para e avisa se algum pedido já tiver conta (perderia a trava contra lançar de novo).

Revision ID: 0650_devolucao_pedido_financeiro
Revises: 0649_manutencao_financeiro
Create Date: 2026-12-14
"""
# ruff: noqa: S608  (o schema é constante do módulo)

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0650_devolucao_pedido_financeiro"
down_revision: str | None = "0649_manutencao_financeiro"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
TABELA = "devolucao_pedido_financeiro"

MOTIVO = "devolucoes_ate_30_11_2026"
CORTE = "2026-12-01 00:00:00-03"  # o 1º lançamento antes disto = finalizado sem conta
DESDE = "2026-06-01 00:00:00-03"  # a lista da aba começa aqui (só para o log)
SITUACOES = {"545902": "Resolvido", "84677": "Manutenção", "83960": "Problemas"}


def _log(texto: str) -> None:
    print(f"[0650 devolucao] {texto}", flush=True)  # noqa: T201


def _pedidos() -> str:
    """Os pedidos da Devolução: número, bling_id, 1º lançamento, peças e peças desde 01/06."""
    return f"""
        SELECT l.numero, l.bling_id, min(l.created_at) AS primeiro, count(*) AS pecas,
               count(*) FILTER (WHERE l.created_at >= '{DESDE}'::timestamptz) AS pecas_da_lista
        FROM (
            SELECT btrim(d.pedido_bling) AS numero, d.created_at,
                   coalesce(d.peca_bling_id, (
                       SELECT b.bling_id FROM "{SCHEMA}".bling_orders b
                       WHERE b.numero = btrim(d.pedido_bling) AND b.bling_id IS NOT NULL
                         AND b.data <= d.created_at
                       ORDER BY b.data DESC, b.bling_id DESC LIMIT 1
                   )) AS bling_id
            FROM "{SCHEMA}".devolutions d
            WHERE btrim(coalesce(d.pedido_bling, '')) <> ''
        ) l
        GROUP BY l.numero, l.bling_id
    """


def carregar(conn) -> int:
    """A carga (o teste roda de novo para provar que não repete): quantos pedidos entraram agora."""
    sem_pedido = conn.execute(
        sa.text(f"SELECT count(*) FROM ({_pedidos()}) p WHERE p.bling_id IS NULL")
    ).scalar_one()
    # Sem número não há pedido para marcar; a data da peça já basta para ela não ser paga
    # (devolucao_financeiro.estado). Só para o log.
    sem_numero = conn.execute(
        sa.text(
            f'SELECT count(*) FROM "{SCHEMA}".devolutions '
            f"WHERE btrim(coalesce(pedido_bling, '')) = '' AND created_at < '{CORTE}'::timestamptz"
        )
    ).scalar_one()
    entraram = conn.execute(
        sa.text(
            f"""
            INSERT INTO "{SCHEMA}".{TABELA}
                (pedido_bling, bling_id, pecas, finalizado_sem_conta_em, finalizado_motivo)
            SELECT p.numero, p.bling_id, p.pecas, now(), '{MOTIVO}'
            FROM ({_pedidos()}) p
            WHERE p.bling_id IS NOT NULL AND p.primeiro < '{CORTE}'::timestamptz
            ON CONFLICT (pedido_bling, bling_id) DO NOTHING
            """
        )
    ).rowcount
    total = conn.execute(
        sa.text(f'SELECT count(*) FROM "{SCHEMA}".{TABELA} WHERE finalizado_motivo = :m'),
        {"m": MOTIVO},
    ).scalar_one()
    na_lista = conn.execute(
        sa.text(
            f"""
            SELECT s.situacao, count(*) AS pedidos, sum(p.pecas_da_lista) AS pecas
            FROM ({_pedidos()}) p
            JOIN "{SCHEMA}".{TABELA} f
              ON f.pedido_bling = p.numero AND f.bling_id = p.bling_id AND f.finalizado_motivo = :m
            JOIN LATERAL (
                SELECT b.situacao FROM "{SCHEMA}".bling_orders b
                WHERE b.bling_id = p.bling_id ORDER BY b.item_index, b.id LIMIT 1
            ) s ON s.situacao IN ('545902', '84677', '83960')
            WHERE p.pecas_da_lista > 0
            GROUP BY s.situacao
            """
        ),
        {"m": MOTIVO},
    ).all()
    por_nome = {SITUACOES[s]: (int(n), int(q)) for s, n, q in na_lista}
    detalhe = ", ".join(f"{n} {por_nome.get(n, (0, 0))[0]}" for n in SITUACOES.values())
    _log(
        f"finalizados sem conta: {entraram} pedido(s) agora, {total} no total; na lista da aba "
        f"(desde 01/06/2026): {sum(v[0] for v in por_nome.values())} pedido(s) e "
        f"{sum(v[1] for v in por_nome.values())} peça(s) ({detalhe}); "
        f"número sem pedido no espelho (não marcado): {sem_pedido}; "
        f"peça sem número até 30/11 (não marcada): {sem_numero}"
    )
    return int(entraram)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(
        f"""
        CREATE TABLE "{SCHEMA}".{TABELA} (
            id                      uuid NOT NULL DEFAULT gen_random_uuid(),
            pedido_bling            text NOT NULL,
            bling_id                bigint NOT NULL,
            financeiro_conta_id     uuid,
            lancado_em              timestamptz,
            lancado_por             uuid,
            valor                   numeric(14, 2),
            pecas                   integer,
            finalizado_sem_conta_em timestamptz,
            finalizado_motivo       text,
            created_at              timestamptz NOT NULL DEFAULT now(),
            updated_at              timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_{TABELA} PRIMARY KEY (id),
            CONSTRAINT uq_{TABELA}_pedido UNIQUE (pedido_bling, bling_id),
            CONSTRAINT fk_{TABELA}_conta
                FOREIGN KEY (financeiro_conta_id)
                REFERENCES "{SCHEMA}".financeiro_contas (id) ON DELETE CASCADE,
            CONSTRAINT fk_{TABELA}_lancado_por_users
                FOREIGN KEY (lancado_por) REFERENCES "{SCHEMA}".users (id) ON DELETE SET NULL,
            CONSTRAINT ck_{TABELA}_conta_ou_finalizado CHECK
                ((financeiro_conta_id IS NOT NULL) <> (finalizado_sem_conta_em IS NOT NULL)),
            CONSTRAINT ck_{TABELA}_lancado_completo CHECK
                (financeiro_conta_id IS NULL OR (lancado_em IS NOT NULL AND valor IS NOT NULL)),
            CONSTRAINT ck_{TABELA}_finalizado_com_motivo CHECK
                (finalizado_sem_conta_em IS NULL OR finalizado_motivo IS NOT NULL)
        )
        """
    )
    op.execute(
        f'CREATE INDEX ix_{TABELA}_financeiro_conta_id ON "{SCHEMA}".{TABELA} (financeiro_conta_id)'
    )
    # O gatilho do Histórico (o molde da 0615).
    op.execute(
        f'CREATE TRIGGER historico_captura AFTER INSERT OR UPDATE OR DELETE ON "{SCHEMA}".{TABELA}'
        " FOR EACH ROW WHEN (coalesce(current_setting('davinci.ator', true), '') <> '')"
        f' EXECUTE FUNCTION "{SCHEMA}".historico_captura()'
    )
    carregar(op.get_bind())


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    # Antes de contar: nenhum pedido é lançado entre a conta e o desfazer.
    op.execute(f'LOCK TABLE "{SCHEMA}".{TABELA} IN ACCESS EXCLUSIVE MODE')
    com_conta = (
        op.get_bind()
        .execute(
            sa.text(
                f'SELECT count(*) FROM "{SCHEMA}".{TABELA} WHERE financeiro_conta_id IS NOT NULL'
            )
        )
        .scalar_one()
    )
    if com_conta:
        raise RuntimeError(
            f"{com_conta} pedido(s) da Devolução com conta a pagar lançada: o downgrade apagaria a "
            "ligação e o mesmo pedido poderia ser pago duas vezes. Confira antes de desfazer."
        )
    op.execute(f'DROP TABLE "{SCHEMA}".{TABELA}')
