"""Financeiro: Banco e Categoria da conta financeira viram cadastros próprios (M-1118)

Pedido do dono (19/12/2026, Prévia 202): "Precisamos fazer um cadastro padrão para aparecer somente
a escolha que cadastrarmos." E: "Crie uma subaba chamada categoria [...] Caixa, carteira e banco."
Hoje `bancos.banco` e `plataforma` são texto livre ("STONE" e "stone") e `tipo` é lista fixa.

ESTRUTURA (nada é apagado):
  • `conta_financeira_categorias` (nova): nome (obrigatório, até 100, único sem diferenciar
    maiúscula, gravado em minúsculas), funciona_como ('banco' | 'caixa' | 'carteira', obrigatório),
    ativa (padrão sim), timestamps. Com o gatilho do Histórico;
  • `conta_financeira_bancos` (nova): nome (igual), categoria_id (obrigatória, RESTRICT; só
    categoria que funciona como banco ou carteira, conferido no servidor), ativo (padrão sim),
    timestamps. Com o gatilho do Histórico;
  • `bancos` (a conta financeira) ganha `categoria_id` (obrigatória depois da carga) e
    `banco_cadastro_id` (obrigatório no tipo banco, vazio no caixa: CHECK), as duas RESTRICT, com
    índice. `tipo`, `banco` e `plataforma` FICAM (o servidor os preenche a partir dos cadastros).
    A tabela `bancos` segue fora do gatilho do Histórico.

CARGA (aqui, sem apagar nada):
  • categorias: banco, caixa e carteira (cada uma funciona como ela mesma);
  • bancos do cadastro: bb, bmp (inativo), btg, inter, santander e stone na categoria banco;
    amazon, mercado pago, shopee, temu e tiktok na carteira. Outro texto que existir em `banco` ou
    `plataforma` também vira cadastro (em minúsculas; o da plataforma ou o de uma carteira, na
    categoria carteira; os outros, na banco). "MP" = mercado pago;
  • cada conta financeira recebe a categoria do tipo que já tem e o banco de mesmo nome, sem
    diferenciar maiúscula ("STONE" e "stone" = stone; na carteira, pela plataforma e, sem ela,
    pelo banco); o caixa fica sem banco (o texto que ele tiver fica, sem virar cadastro). O texto
    gravado passa a ser o do cadastro: `banco` com o nome dele e, na carteira, `plataforma`
    também (a chave única já ignorava maiúsculas). A linha
    "MP" segue no tipo banco (agora "mercado pago", da categoria carteira) até a carga da M-1067
    (services/contas_financeiras_carga.py, que NÃO roda aqui) fazê-la carteira.
Produção em 19/12 (conferido só lendo): 66 contas financeiras, todas do tipo banco e ativas
(textos BB, BMP, BTG, INTER, MP, SANTANDER, stone e STONE; nenhuma plataforma).

NA JUNÇÃO com a M-1115 (0711, as categorias de contas): esta passa a vir depois da 0711
(`down_revision` = "0711_…"); as duas não mexem nas mesmas tabelas.

ORDEM: roda ANTES da API nova. O código de antes lê igual; o "+ Incluir" e a edição de conta
financeira da API de antes falham (a categoria é obrigatória) até a API nova subir.
`SET LOCAL lock_timeout`: se estourar, nada mudou; é só rodar de novo.

DOWNGRADE: para e avisa (nada feito) se houver categoria além das três da carga ou banco do cadastro
que se perderia (fora da carga e sem conta financeira que leve o nome dele); senão tira as colunas,
as travas e as duas tabelas. Os textos ficam como o cadastro deixou ("stone", "mercado pago").

Revision ID: 0712_financeiro_conta_categorias_bancos
Revises: 0710_flex_varredura_tags
Create Date: 2026-12-19
"""

# ruff: noqa: S608  (o schema é constante do módulo)
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0712_financeiro_conta_categorias_bancos"
down_revision: str | None = "0710_flex_varredura_tags"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
CATEGORIAS = "conta_financeira_categorias"
BANCOS_CADASTRO = "conta_financeira_bancos"
CONTAS = "bancos"
NOME_MAX = 100
# A carga (o mesmo de services/contas_financeiras_cadastros.py, congelado aqui).
CATEGORIAS_INICIAIS = ("banco", "caixa", "carteira")
BANCOS_INICIAIS = {
    "bb": "banco",
    "bmp": "banco",
    "btg": "banco",
    "inter": "banco",
    "santander": "banco",
    "stone": "banco",
    "amazon": "carteira",
    "mercado pago": "carteira",
    "shopee": "carteira",
    "temu": "carteira",
    "tiktok": "carteira",
}
BANCOS_INATIVOS = ("bmp",)
APELIDOS = {"mp": "mercado pago"}
CHECKS = {
    "banco_do_cadastro": "tipo <> 'banco' OR banco_cadastro_id IS NOT NULL",
    "caixa_sem_banco": "tipo <> 'caixa' OR banco_cadastro_id IS NULL",
}


def _log(texto: str) -> None:
    print(f"[0712 contas financeiras] {texto}", flush=True)  # noqa: T201


def _gatilho(tabela: str) -> str:
    return (
        f'CREATE TRIGGER historico_captura AFTER INSERT OR UPDATE OR DELETE ON "{SCHEMA}".{tabela}'
        " FOR EACH ROW WHEN (coalesce(current_setting('davinci.ator', true), '') <> '')"
        f' EXECUTE FUNCTION "{SCHEMA}".historico_captura()'
    )


def _colunas_comuns() -> tuple[sa.Column, ...]:
    return (
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("nome", sa.Text(), nullable=False),
    )


def _carimbos() -> tuple[sa.Column, ...]:
    return (
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )


def _criar_tabelas() -> None:
    op.create_table(
        CATEGORIAS,
        *_colunas_comuns(),
        sa.Column("funciona_como", sa.Text(), nullable=False),
        sa.Column("ativa", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        *_carimbos(),
        sa.CheckConstraint(
            "funciona_como IN ('banco', 'caixa', 'carteira')",
            name=op.f(f"ck_{CATEGORIAS}_funciona_como_valido"),
        ),
        sa.CheckConstraint(
            "length(btrim(nome)) > 0", name=op.f(f"ck_{CATEGORIAS}_nome_preenchido")
        ),
        sa.CheckConstraint(
            f"length(nome) <= {NOME_MAX}", name=op.f(f"ck_{CATEGORIAS}_nome_tamanho")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{CATEGORIAS}")),
        schema=SCHEMA,
    )
    op.create_index(
        f"uq_{CATEGORIAS}_nome", CATEGORIAS, [sa.text("lower(nome)")], unique=True, schema=SCHEMA
    )
    op.create_table(
        BANCOS_CADASTRO,
        *_colunas_comuns(),
        sa.Column("categoria_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("ativo", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        *_carimbos(),
        sa.CheckConstraint(
            "length(btrim(nome)) > 0", name=op.f(f"ck_{BANCOS_CADASTRO}_nome_preenchido")
        ),
        sa.CheckConstraint(
            f"length(nome) <= {NOME_MAX}", name=op.f(f"ck_{BANCOS_CADASTRO}_nome_tamanho")
        ),
        sa.ForeignKeyConstraint(
            ["categoria_id"],
            [f"{SCHEMA}.{CATEGORIAS}.id"],
            name=op.f(f"fk_{BANCOS_CADASTRO}_categoria_id_{CATEGORIAS}"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{BANCOS_CADASTRO}")),
        schema=SCHEMA,
    )
    op.create_index(
        f"uq_{BANCOS_CADASTRO}_nome",
        BANCOS_CADASTRO,
        [sa.text("lower(nome)")],
        unique=True,
        schema=SCHEMA,
    )
    op.create_index(
        f"ix_{BANCOS_CADASTRO}_categoria_id", BANCOS_CADASTRO, ["categoria_id"], schema=SCHEMA
    )
    op.execute(_gatilho(CATEGORIAS))
    op.execute(_gatilho(BANCOS_CADASTRO))


def _bancos_da_carga(conn) -> dict[str, str]:
    """{nome do banco: nome da categoria}: os da lista e os outros textos de hoje que dão o banco
    de uma conta financeira (em minúsculas, pelo `lower` do próprio Postgres, o mesmo das
    comparações daqui): o banco do tipo banco; na carteira, a plataforma (sem ela, o banco). O
    texto que sobra num caixa não vira cadastro (o caixa não tem banco; o texto fica como está)."""
    sem_plataforma = "btrim(coalesce(plataforma, '')) = ''"
    textos = conn.execute(
        sa.text(
            "SELECT lower(btrim(banco)), tipo"
            f" FROM \"{SCHEMA}\".{CONTAS} WHERE btrim(coalesce(banco, '')) <> ''"
            f" AND (tipo = 'banco' OR (tipo = 'carteira' AND {sem_plataforma}))"
            " UNION ALL"
            " SELECT lower(btrim(plataforma)), 'carteira'"
            f" FROM \"{SCHEMA}\".{CONTAS} WHERE tipo = 'carteira' AND NOT {sem_plataforma}"
        )
    ).all()
    saida = dict(BANCOS_INICIAIS)
    outros: dict[str, str] = {}
    for texto, categoria in textos:
        nome = APELIDOS.get(texto, texto)
        if nome in saida:
            continue
        # O mesmo texto num banco e numa carteira: fica na categoria banco.
        outros[nome] = min(outros.get(nome, categoria), categoria)
    compridos = [n for n in outros if len(n) > NOME_MAX]
    if compridos:
        raise RuntimeError(
            f"0712 não sobe: {len(compridos)} texto(s) de banco com mais de {NOME_MAX} letras"
            " (encurte antes). Nada feito."
        )
    if outros:
        _log(f"outros textos que viram cadastro: {', '.join(sorted(outros))}")
    return saida | outros


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    conn = op.get_bind()
    bancos = _bancos_da_carga(conn)  # antes de criar: o texto comprido recusa sem mudar nada
    _criar_tabelas()

    for nome in CATEGORIAS_INICIAIS:
        conn.execute(
            sa.text(f'INSERT INTO "{SCHEMA}".{CATEGORIAS} (nome, funciona_como) VALUES (:n, :n)'),
            {"n": nome},
        )
    for nome, categoria in sorted(bancos.items()):
        conn.execute(
            sa.text(
                f'INSERT INTO "{SCHEMA}".{BANCOS_CADASTRO} (nome, categoria_id, ativo)'
                f' SELECT :n, c.id, :ativo FROM "{SCHEMA}".{CATEGORIAS} c WHERE c.nome = :c'
            ),
            {"n": nome, "c": categoria, "ativo": nome not in BANCOS_INATIVOS},
        )
    _log(f"{len(CATEGORIAS_INICIAIS)} categorias e {len(bancos)} bancos no cadastro")

    op.add_column(
        CONTAS,
        sa.Column("categoria_id", postgresql.UUID(as_uuid=True), nullable=True),
        schema=SCHEMA,
    )
    op.add_column(
        CONTAS,
        sa.Column("banco_cadastro_id", postgresql.UUID(as_uuid=True), nullable=True),
        schema=SCHEMA,
    )
    n = conn.execute(
        sa.text(
            f'UPDATE "{SCHEMA}".{CONTAS} b SET categoria_id = c.id'
            f' FROM "{SCHEMA}".{CATEGORIAS} c WHERE c.nome = b.tipo'
        )
    ).rowcount
    _log(f"categoria em {n} conta(s) financeira(s)")
    # O texto que dá o banco: no tipo banco, o banco; na carteira, a plataforma (sem ela, o banco).
    texto = (
        "lower(btrim(CASE WHEN b.tipo = 'carteira'"
        " THEN coalesce(nullif(btrim(b.plataforma), ''), b.banco) ELSE b.banco END))"
    )
    apelidos = " ".join(f"WHEN '{de}' THEN '{para}'" for de, para in APELIDOS.items())
    n = conn.execute(
        sa.text(
            f'UPDATE "{SCHEMA}".{CONTAS} b SET banco_cadastro_id = cb.id'
            f' FROM "{SCHEMA}".{BANCOS_CADASTRO} cb'
            f" WHERE b.tipo IN ('banco', 'carteira') AND cb.nome = CASE {texto} {apelidos}"
            f" ELSE {texto} END"
        )
    ).rowcount
    _log(f"banco do cadastro em {n} conta(s) financeira(s)")
    n = conn.execute(
        sa.text(
            f'UPDATE "{SCHEMA}".{CONTAS} b SET banco = cb.nome,'
            " plataforma = CASE WHEN b.tipo = 'carteira' THEN cb.nome END"
            f' FROM "{SCHEMA}".{BANCOS_CADASTRO} cb WHERE cb.id = b.banco_cadastro_id'
            " AND (b.banco IS DISTINCT FROM cb.nome"
            " OR b.plataforma IS DISTINCT FROM CASE WHEN b.tipo = 'carteira' THEN cb.nome END)"
        )
    ).rowcount
    _log(f"texto do banco trocado pelo do cadastro em {n} conta(s) financeira(s)")

    op.alter_column(CONTAS, "categoria_id", nullable=False, schema=SCHEMA)
    for coluna, destino in (("categoria_id", CATEGORIAS), ("banco_cadastro_id", BANCOS_CADASTRO)):
        op.create_foreign_key(
            op.f(f"fk_{CONTAS}_{coluna}_{destino}"),
            CONTAS,
            destino,
            [coluna],
            ["id"],
            source_schema=SCHEMA,
            referent_schema=SCHEMA,
            ondelete="RESTRICT",
        )
        op.create_index(f"ix_{CONTAS}_{coluna}", CONTAS, [coluna], schema=SCHEMA)
    for nome, regra in CHECKS.items():
        op.create_check_constraint(op.f(f"ck_{CONTAS}_{nome}"), CONTAS, regra, schema=SCHEMA)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    conn = op.get_bind()
    extras = conn.execute(
        sa.text(f'SELECT count(*) FROM "{SCHEMA}".{CATEGORIAS} WHERE nome <> ALL(:n)'),
        {"n": list(CATEGORIAS_INICIAIS)},
    ).scalar_one()
    # O banco do cadastro que se perderia: fora da carga e sem conta financeira com o nome dele.
    perdidos = conn.execute(
        sa.text(
            f'SELECT count(*) FROM "{SCHEMA}".{BANCOS_CADASTRO} cb WHERE cb.nome <> ALL(:n)'
            f' AND NOT EXISTS (SELECT 1 FROM "{SCHEMA}".{CONTAS} b'
            " WHERE b.banco_cadastro_id = cb.id)"
        ),
        {"n": list(BANCOS_INICIAIS)},
    ).scalar_one()
    if extras or perdidos:
        raise RuntimeError(
            "0712 não desce: o downgrade apagaria cadastro"
            f" (categorias novas: {extras}; bancos novos sem conta financeira: {perdidos})."
            " Nada feito."
        )
    for nome in CHECKS:
        op.drop_constraint(op.f(f"ck_{CONTAS}_{nome}"), CONTAS, type_="check", schema=SCHEMA)
    for coluna, destino in (("banco_cadastro_id", BANCOS_CADASTRO), ("categoria_id", CATEGORIAS)):
        op.drop_index(f"ix_{CONTAS}_{coluna}", table_name=CONTAS, schema=SCHEMA)
        op.drop_constraint(
            op.f(f"fk_{CONTAS}_{coluna}_{destino}"), CONTAS, type_="foreignkey", schema=SCHEMA
        )
        op.drop_column(CONTAS, coluna, schema=SCHEMA)
    op.drop_table(BANCOS_CADASTRO, schema=SCHEMA)
    op.drop_table(CATEGORIAS, schema=SCHEMA)
