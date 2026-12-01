"""Cadastros › Produtos: o banco volta a garantir o nome único POR TIPO nos tipos de antes (M-208)

Pedido M-208 item 1 do dono (Prévia 65, aprovada em 01/12/2026): "Neles [Composição e Modelo] o
nome é único por centro de custo; nos 4 tipos de hoje segue único por tipo."

O QUE FALTAVA: a 0538 trocou o índice `uq_produto_cadastros_tipo_nome` (tipo_id, lower(nome)) por
`uq_produto_cadastros_tipo_centro_nome` (tipo_id, centro_custo_id, lower(nome)) NULLS NOT
DISTINCT. Nos tipos sem centro (Cor, Condição, Tag de envio e os criados na tela) o vazio conta
como um valor só e o nome segue único por tipo. Mas a CATEGORIA tem centro desde a M-203 (0537): o
índice da 0538 aceita "Acessórios" em Celular e em Mala, e só a rota (`_sem_repetir_nome`)
recusava. Duas gravações ao mesmo tempo (as duas passam pela conferência antes de gravar) ou um
INSERT direto criavam a mesma categoria em dois centros — e o ERP acha a categoria pelo nome; o
downgrade da 0538, que volta o índice por tipo, quebraria.

ESTRUTURA (só aditiva): o índice único PARCIAL `uq_produto_cadastros_tipo_nome_por_tipo`
(tipo_id, lower(nome)) WHERE tipo_id NOT IN (<ids dos tipos Composição e Modelo>), com os ids
lidos aqui mesmo (índice parcial não aceita subconsulta). Junto com o da 0538: na Composição e no
Modelo o nome é único por centro; em todo outro tipo (os 4 de hoje e os criados na tela), único
por tipo, como antes da 0538. Os dois tipos não mudam de id (a chave é única e não há rota que
apague tipo). Banco sem os dois tipos: o índice vale para todos (o de antes da 0538).

O índice NÃO está no modelo (models/produto_cadastro.py): os ids mudam de um banco para outro. O
schema dos testes (create_all) não o tem; o teste desta migration o sobe num schema de rascunho.

ANTES DE CRIAR, confere se algum desses tipos já tem nome repetido (sem olhar maiúsculas). Se
tiver, PARA com a lista (RuntimeError; nada muda) — o índice não seria criado e o deploy precisa
avisar. Conferido na produção (só leitura, 01/12/2026, depois da 0539): nenhum repetido (8
categorias, 29 cores, 3 condições, 6 tags de envio; nenhum tipo criado na tela).

EFEITO: nenhum dado muda. A corrida que passar pela conferência da rota cai no índice e a rota
responde o 409 `nome_repetido` de sempre (routers/produto_cadastros._repetido).

DOWNGRADE: tira o índice (volta ao que a 0538 deixou).

`SET LOCAL lock_timeout` como na 0538: `produto_cadastros` é pequena, mas a regra da casa vale
para toda migration.

Revision ID: 0540_produto_cadastros_nome_por_tipo
Revises: 0539_produto_regras_composicao_modelo
Create Date: 2026-12-01
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos desta migration (schema, tabelas) e com ids
# que o próprio banco devolveu (conferidos como uuid); nada de fora.
from collections.abc import Sequence
from uuid import UUID

import sqlalchemy as sa

from alembic import op

revision: str = "0540_produto_cadastros_nome_por_tipo"
down_revision: str | None = "0539_produto_regras_composicao_modelo"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TIPOS = "produto_cadastro_tipos"
CADASTROS = "produto_cadastros"
INDICE = "uq_produto_cadastros_tipo_nome_por_tipo"
# FIXOS (não importam o modelo vivo): models/produto_cadastro.CHAVES_POR_CENTRO.
CHAVES_POR_CENTRO: tuple[str, ...] = ("composicao", "modelo")


def ids_por_centro(bind) -> list[UUID]:
    """Os ids dos tipos Composição e Modelo (os que têm nome único por centro), em ordem."""
    linhas = bind.execute(
        sa.text(
            f'SELECT id FROM "{SCHEMA}".{TIPOS} WHERE chave = ANY(CAST(:chaves AS text[])) '
            "ORDER BY id"
        ),
        {"chaves": list(CHAVES_POR_CENTRO)},
    ).all()
    return [UUID(str(r[0])) for r in linhas]


def repetidos(bind) -> list[tuple[str, str, int]]:
    """(tipo, nome, quantos) dos nomes repetidos (sem olhar maiúsculas) nos tipos fora da
    Composição e do Modelo — o que impediria o índice."""
    s = SCHEMA
    return [
        (str(t), str(n), int(q))
        for t, n, q in bind.execute(
            sa.text(
                f'SELECT t.nome, min(c.nome), count(*) FROM "{s}".{CADASTROS} c '
                f'JOIN "{s}".{TIPOS} t ON t.id = c.tipo_id '
                "WHERE t.chave IS NULL OR NOT (t.chave = ANY(CAST(:chaves AS text[]))) "
                "GROUP BY t.id, t.nome, lower(c.nome) HAVING count(*) > 1 "
                "ORDER BY t.nome, min(c.nome)"
            ),
            {"chaves": list(CHAVES_POR_CENTRO)},
        ).all()
    ]


def predicado(ids: Sequence[UUID]) -> str | None:
    """A condição do índice parcial: fora dos tipos Composição e Modelo (None = todos)."""
    if not ids:
        return None
    return "tipo_id NOT IN (" + ", ".join(f"'{UUID(str(i))}'::uuid" for i in ids) + ")"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    bind = op.get_bind()
    ja = repetidos(bind)
    if ja:
        lista = "; ".join(f"{t}: “{n}” ({q}×)" for t, n, q in ja)
        raise RuntimeError(
            f"[0540] nome repetido no mesmo tipo (sem olhar maiúsculas): {lista}. Renomeie ou "
            "exclua em Cadastros › Produtos e rode de novo; nada foi mudado."
        )
    ids = ids_por_centro(bind)
    onde = predicado(ids)
    op.create_index(
        INDICE,
        CADASTROS,
        ["tipo_id", sa.text("lower(nome)")],
        unique=True,
        schema=SCHEMA,
        postgresql_where=sa.text(onde) if onde else None,
    )
    print(  # noqa: T201
        f"[0540] índice {INDICE}: nome único por tipo fora de "
        f"{len(ids)} tipo(s) por centro (Composição e Modelo)"
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    op.drop_index(INDICE, table_name=CADASTROS, schema=SCHEMA)
