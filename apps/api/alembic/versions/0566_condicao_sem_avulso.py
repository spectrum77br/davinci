"""Condição do produto sem "Avulso": ficam Novo e Salvado (M-462)

Pedido M-462 do dono (04/12/2026): "Não existe mais produtos avulso. Transforme os produtos avulsos
em novos, desde que não tenha nada escrito salvado na frente deles" e "Exclua do cadastro a condição
avulso."

DADOS (só `produto_regra_condicoes` e `produto_cadastros`):
1. o produto que ainda tem a marca Avulso troca de condição: Salvado se o nome dele
   (`products.name`, pelo código sem ou com a tag de envio) tem SALVADO ou AVARIAD*; senão Novo.
   Quem já tem OUTRA condição só perde a marca Avulso (uma condição por produto, M-201);
2. o nome "Avulso" sai do tipo de chave 'condicao', e SÓ dele: a Categoria de venda "Avulso"
   (`segments`) é outra coisa e fica.

O Histórico guarda a condição pelo id e acha o nome aqui; como o nome sai, fica em
`historico_alteracao` uma linha com o último nome dele (fora de qualquer pedido: não aparece na
tela), de onde `historico/leitura.nomes_de_fk` tira o nome do que foi apagado.

Sem o cadastro (ou num banco vazio) não faz nada. Roda com o código de antes no ar: sem o cadastro,
a Devolução dele só avisa no log que não marcou o código novo.

DOWNGRADE: o nome "Avulso" volta ao tipo, sem produto nenhum.

Revision ID: 0566_condicao_sem_avulso
Revises: 0565_produto_videos_medidas
Create Date: 2026-12-04
"""
# ruff: noqa: S608  (o schema é constante do módulo)

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0566_condicao_sem_avulso"
down_revision: str | None = "0565_produto_videos_medidas"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    bind, s = op.get_bind(), SCHEMA
    # FOR UPDATE: ninguém marca Avulso num produto entre a troca e a exclusão.
    avulso = bind.execute(
        sa.text(
            f"SELECT c.id FROM {s}.produto_cadastros c "
            f"JOIN {s}.produto_cadastro_tipos t ON t.id = c.tipo_id "
            "WHERE t.chave = 'condicao' AND lower(btrim(c.nome)) = 'avulso' FOR UPDATE OF c"
        )
    ).scalar()
    if avulso is None:
        return
    bind.execute(
        sa.text(
            f"DELETE FROM {s}.produto_regra_condicoes m WHERE m.condicao_id = :avulso AND EXISTS ("
            f" SELECT 1 FROM {s}.produto_regra_condicoes o"
            "  WHERE o.sku_base = m.sku_base AND o.condicao_id <> :avulso)"
        ),
        {"avulso": avulso},
    )
    trocados = bind.execute(
        sa.text(
            f"UPDATE {s}.produto_regra_condicoes m SET condicao_id = c.id "
            f"FROM {s}.produto_cadastros c "
            f"JOIN {s}.produto_cadastro_tipos t ON t.id = c.tipo_id AND t.chave = 'condicao' "
            "WHERE m.condicao_id = :avulso AND lower(btrim(c.nome)) = CASE WHEN EXISTS ("
            f" SELECT 1 FROM {s}.products p"
            r"  WHERE p.name ~* '\m(SALVADO|AVARIAD\w*)\M' AND (lower(btrim(p.sku)) = m.sku_base"
            "   OR lower(btrim(p.sku)) IN (SELECT m.sku_base || lower(btrim(g.nome))"
            f"     FROM {s}.produto_cadastros g"
            f"     JOIN {s}.produto_cadastro_tipos tg ON tg.id = g.tipo_id"
            "      WHERE tg.chave = 'tag_envio'))"
            ") THEN 'salvado' ELSE 'novo' END "
            "RETURNING m.sku_base, c.nome"
        ),
        {"avulso": avulso},
    ).all()
    bind.execute(
        sa.text(
            f"INSERT INTO {s}.historico_alteracao (tabela, operacao, registro_id, rotulo) "
            "VALUES ('produto_cadastros', 'D', CAST(:avulso AS text), 'Avulso')"
        ),
        {"avulso": str(avulso)},
    )
    bind.execute(
        sa.text(f"DELETE FROM {s}.produto_cadastros WHERE id = :avulso"), {"avulso": avulso}
    )
    print(f"[0566] Avulso saiu; trocados: {sorted(map(tuple, trocados))}")  # noqa: T201


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(
        f"INSERT INTO {SCHEMA}.produto_cadastros (tipo_id, nome) "
        f"SELECT t.id, 'Avulso' FROM {SCHEMA}.produto_cadastro_tipos t "
        f"WHERE t.chave = 'condicao' AND NOT EXISTS (SELECT 1 FROM {SCHEMA}.produto_cadastros c "
        "WHERE c.tipo_id = t.id AND lower(btrim(c.nome)) = 'avulso')"
    )
