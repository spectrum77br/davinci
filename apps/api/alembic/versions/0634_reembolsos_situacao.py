"""Pedidos › Reembolsos: o "Tipo do reembolso" vira "Situação" (M-833, parte G de 8)

Parte G de 8 de "Devolução vai para Pedidos".

Pedido do dono (prévia aprovada em 13/12/2026): "Não existe mais tipo de reembolso. A situação gera
um reembolso."

ESTRUTURA (só aditiva):
- `reembolsos.situacao_id` BIGINT NULL, SEM chave estrangeira (como pedido_situacao_historico: o
  servidor confere a lista). Os 5 ids: 83953 Entregue, 84677 Manutenção, 83956 Perdimento,
  83960 Problemas, 545902 Resolvido. NULL = "—" (sem situação). Todas as linhas que já existem
  ficam NULL.
- `reembolsos_bkp_1412`: a cópia da Observação de cada linha que este acerto muda (id, a Observação
  de antes, o nome do tipo, o Valor, quando). É ela que desfaz o acerto e que impede repetir.

ACERTO, UMA VEZ SÓ (item 6 do pedido), em TODAS as linhas (as da lixeira também):
- com tipo: o nome do tipo vai para o COMEÇO da Observação — "<tipo>" se ela está vazia, senão
  "<tipo> · <texto que já estava>";
- a linha cuja Observação já começa pelo nome do tipo (como está escrito) fica como está; a que já
  está na cópia também (rodar de novo não repete o nome);
- sem tipo: nada muda;
- nada é apagado; Valor, conta, data, chamado, lixeira e estado não mudam; `tipo_id` e
  `reembolso_tipos` ficam no banco (sem uso na tela).
- O log mostra quantas linhas e a soma do Valor antes e depois; se mudarem, PARA (desfaz tudo).
- Sem `davinci.ator`, o gatilho do Histórico não grava: o acerto não enche o Histórico.

DOWNGRADE: recusa (e nada muda) se alguma linha já tem Situação (apagaria dado); senão devolve a
Observação de antes a cada linha da cópia e apaga a cópia e a coluna.

ENCADEAMENTO: o `down_revision` é a cabeça do origin/main na hora de publicar (uma só).

Revision ID: 0634_reembolsos_situacao
Revises: 0633_pedido_servicos
Create Date: 2026-12-13
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0634_reembolsos_situacao"
down_revision: str | None = "0633_pedido_servicos"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
COPIA = "reembolsos_bkp_1412"
# O que sai das pontas da Observação (como o .strip() do Python): espaço, tab e quebra de linha.
ESPACOS = " \t\r\n"


def _contagem(conn) -> tuple[int, str, int]:
    """(linhas, soma do Valor, linhas na lixeira) de TODAS as linhas."""
    linhas, soma, lixeira = conn.execute(
        sa.text(
            f"SELECT count(*), coalesce(sum(valor), 0)::text, count(excluido_em) "  # noqa: S608
            f"FROM {SCHEMA}.reembolsos"
        )
    ).one()
    return int(linhas), str(soma), int(lixeira)


def _log(texto: str) -> None:
    print(f"[0634 reembolsos] {texto}", flush=True)


def upgrade() -> None:
    conn = op.get_bind()
    op.add_column(
        "reembolsos", sa.Column("situacao_id", sa.BigInteger(), nullable=True), schema=SCHEMA
    )
    op.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {SCHEMA}.{COPIA} (
            id uuid PRIMARY KEY,
            observacoes_antes text,
            tipo text NOT NULL,
            valor numeric(14, 2),
            gravado_em timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    acertar(conn)


def acertar(conn) -> int:
    """O acerto do item 6 (o teste roda de novo para provar que não repete): devolve quantas
    Observações mudaram agora. Se o número de linhas, a soma do Valor ou a lixeira mudarem, PARA."""
    antes = _contagem(conn)
    sql_com_tipo = f"SELECT count(*) FROM {SCHEMA}.reembolsos WHERE tipo_id IS NOT NULL"  # noqa: S608
    com_tipo = conn.execute(sa.text(sql_com_tipo)).scalar_one()
    _log(
        f"ANTES: {antes[0]} linhas (lixeira {antes[2]}), soma do Valor {antes[1]}; "
        f"com tipo {com_tipo}, sem tipo {antes[0] - com_tipo}"
    )
    # A cópia e o acerto no mesmo comando (a mesma foto das linhas): só as que têm tipo, ainda não
    # estão na cópia e cuja Observação não começa pelo nome do tipo.
    mudadas = conn.execute(
        sa.text(
            f"""
            WITH alvo AS (
                SELECT r.id, r.observacoes, t.nome AS tipo, r.valor
                FROM {SCHEMA}.reembolsos r
                JOIN {SCHEMA}.reembolso_tipos t ON t.id = r.tipo_id
                WHERE NOT EXISTS (SELECT 1 FROM {SCHEMA}.{COPIA} c WHERE c.id = r.id)
                  AND NOT starts_with(btrim(coalesce(r.observacoes, ''), :espacos), t.nome)
            ), copia AS (
                INSERT INTO {SCHEMA}.{COPIA} (id, observacoes_antes, tipo, valor)
                SELECT id, observacoes, tipo, valor FROM alvo
                RETURNING id
            )
            UPDATE {SCHEMA}.reembolsos r
            SET observacoes = CASE
                WHEN btrim(coalesce(a.observacoes, ''), :espacos) = '' THEN a.tipo
                ELSE a.tipo || ' · ' || btrim(a.observacoes, :espacos)
            END
            FROM alvo a
            WHERE a.id = r.id
            """  # noqa: S608
        ),
        {"espacos": ESPACOS},
    ).rowcount
    sql_copia = f"SELECT count(*) FROM {SCHEMA}.{COPIA}"  # noqa: S608
    na_copia = conn.execute(sa.text(sql_copia)).scalar_one()
    depois = _contagem(conn)
    _log(
        f"DEPOIS: {depois[0]} linhas (lixeira {depois[2]}), soma do Valor {depois[1]}; "
        f"Observação com o tipo no começo agora: {mudadas}; com tipo e sem mudança (já começava "
        f"pelo tipo ou já estava na cópia): {com_tipo - mudadas}; na cópia: {na_copia}"
    )
    if depois != antes:
        raise RuntimeError(
            f"0634: linhas/soma/lixeira mudaram ({antes} → {depois}); nada foi gravado"
        )
    return mudadas


def downgrade() -> None:
    conn = op.get_bind()
    sql = f"SELECT count(*) FROM {SCHEMA}.reembolsos WHERE situacao_id IS NOT NULL"  # noqa: S608
    com_situacao = conn.execute(sa.text(sql)).scalar_one()
    if com_situacao:
        raise RuntimeError(
            f"0634: {com_situacao} reembolso(s) já têm Situação; descer apagaria dado"
        )
    voltaram = conn.execute(
        sa.text(
            f"""
            UPDATE {SCHEMA}.reembolsos r SET observacoes = c.observacoes_antes
            FROM {SCHEMA}.{COPIA} c WHERE c.id = r.id
            """  # noqa: S608
        )
    ).rowcount
    _log(f"DOWNGRADE: Observação de antes devolvida a {voltaram} linhas")
    op.execute(f"DROP TABLE {SCHEMA}.{COPIA}")
    op.drop_column("reembolsos", "situacao_id", schema=SCHEMA)
