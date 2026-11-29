"""Situações dos pedidos: transições, histórico de situação e alterações (M-172, M-173, M-180)

Pedidos do Harry (29/11/2026, aprovados na Prévia 59), "em paralelo ao Bling": nada aqui muda o
quadro do Bling, `situacao_bling`, os robôs, o estoque ou as contas.

ESTRUTURA (só aditiva: três tabelas novas, nenhuma existente é tocada):

- `pedido_transicoes` (M-172, Cadastros › Pedidos transições): origem → destino (ids de
  `situacao_bling`, FK RESTRICT; a sincronização das situações nunca apaga, só desliga), as três
  ações (`estornar_contas`, `estornar_estoque`, `lancar_estoque`) e `ativa`; criado/atualizado
  em/por (FK users SET NULL). UNIQUE(origem_situacao_id, destino_situacao_id) e CHECK de que as
  duas são diferentes. As colunas terminam em `_situacao_id` (nome único no schema: o Histórico dá
  nome de coluna pelo nome, e `origem_id` já é de `marketing_roteiros`); o final `_id` põe as duas
  na identificação da linha, e o Histórico mostra "Em aberto · Atendido" (`leitura.ITEM_FKS`).
  Recebe o gatilho do Histórico (é cadastro de pessoa; o worker também põe ao subir).
- `pedido_situacao_historico` (M-173): uma linha por troca de situação do PEDIDO (não por item):
  `bling_id` e `numero` como em `bling_orders`; `de_id`/`para_id` (ids de `situacao_bling`, SEM
  FK — o registro nunca falha por situação ainda não sincronizada; de nulo = sem situação antes);
  `quando`; `usuario_id` (FK users SET NULL) e `usuario_nome` (login, robô, "DaVinci" ou "Fora do
  DaVinci"); `observacao`; `fora_da_tabela`; `acoes_previstas` (jsonb, cópia das caixinhas);
  `origem` ('davinci' | 'fora'). Índices: (numero, quando, id) para a rota do Pedidos 2,
  (bling_id, quando, id) para o "último para" de cada troca, (quando) e (usuario_id) parcial.
  FORA do Histórico (`historico/sql.EXCLUIDAS`): é da máquina e já é a trilha.
- `pedido_alteracoes` (M-180): numero (o do sistema), bling_id, quando, usuario_id/usuario_nome,
  tipo ('produto_trocado' e os próximos: CHECK só do formato), texto, sku/nome antes e depois,
  `dados` (jsonb, o resto de cada tipo) e `idem_key` (a chave da tela). Índices: (numero, quando,
  id), único parcial em idem_key e (usuario_id) parcial. FORA do Histórico pelo mesmo motivo.

DADO (M-172, "CARGA INICIAL"): as 38 transições do pedido, na ordem do texto (`CARGA`; a mesma de
`models/pedido_situacao.TRANSICOES_INICIAIS`, conferida no teste). Na produção as 13 situações
existem em `situacao_bling` (conferido em 29/11/2026, todas ativas). Numa cópia sem situações
(`situacao_bling` vazia: previaint e os bancos de teste feitos dela) a carga é PULADA com aviso,
para o `upgrade head` não travar; com o catálogo preenchido e alguma das 13 faltando, a migration
RECUSA (as transições ficariam pela metade) e diz quais faltam.

DOWNGRADE: apaga só as três tabelas (o quadro, o histórico gravado e as alterações gravadas se
perdem; nada mais muda).

`SET LOCAL lock_timeout` como na 0508/0518/0521…0531: as tabelas são novas, mas a regra da casa
vale para toda migration (as FKs pegam um lock curto em `users` e `situacao_bling`).

Revision ID: 0532_pedidos_situacoes
Revises: 0531_estoque_virtual
Create Date: 2026-11-29
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos desta migration (schema), sem entrada de fora
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0532_pedidos_situacoes"
down_revision: str | None = "0531_estoque_virtual"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TRANSICOES = "pedido_transicoes"
HISTORICO = "pedido_situacao_historico"
ALTERACOES = "pedido_alteracoes"

# FIXOS (não importam o modelo vivo): os nomes finais (`op.f`) que a convenção do modelo dá
# (models/base.NAMING_CONVENTION) e os textos dos CHECKs de models/pedido_situacao.
ORIGENS = ("davinci", "fora")  # FIXO: models/pedido_situacao.ORIGENS_HISTORICO
CHECK_TIPO = "tipo ~ '^[a-z][a-z_]*$'"
CHECK_NUMERO = "numero ~ '^[0-9]{1,20}$'"

# (origem, destino, estornar_contas, estornar_estoque, lancar_estoque, ativa) — o texto do pedido:
# "6: 9 (LE, Inativa), 12 (EE), 15 (LE), 21, 83953 (LE), 83955 (EE), 83962 | 9: 6 (EE) | 12: 9 |
# 15: 21 (EE, Inativa), 83953, 83957, 83960 | 21: 6 (EE), 12 (EC, EE), 15 (LE), 83953, 83955 (EE) |
# 83953: 83957, 83960 | 83955: 6 (a nova), 9 (LE), 12 (EE) | 83956: 83957, 83960 | 83957: 83953,
# 83956, 83960, 84677, 545902 | 83960: 9 (LE), 83953, 83956, 83957, 545902 | 83962: 12 (EE) |
# 84677: 545902 | 545902: 83957". LE Lançar estoque, EE Estornar estoque, EC Estornar contas.
_LE = (False, False, True)
_EE = (False, True, False)
_EC_EE = (True, True, False)
_NADA = (False, False, False)
CARGA: tuple[tuple[int, int, bool, bool, bool, bool], ...] = tuple(
    (origem, destino, *acoes, ativa)
    for origem, destino, acoes, ativa in (
        (6, 9, _LE, False),
        (6, 12, _EE, True),
        (6, 15, _LE, True),
        (6, 21, _NADA, True),
        (6, 83953, _LE, True),
        (6, 83955, _EE, True),
        (6, 83962, _NADA, True),
        (9, 6, _EE, True),
        (12, 9, _NADA, True),
        (15, 21, _EE, False),
        (15, 83953, _NADA, True),
        (15, 83957, _NADA, True),
        (15, 83960, _NADA, True),
        (21, 6, _EE, True),
        (21, 12, _EC_EE, True),
        (21, 15, _LE, True),
        (21, 83953, _NADA, True),
        (21, 83955, _EE, True),
        (83953, 83957, _NADA, True),
        (83953, 83960, _NADA, True),
        (83955, 6, _NADA, True),
        (83955, 9, _LE, True),
        (83955, 12, _EE, True),
        (83956, 83957, _NADA, True),
        (83956, 83960, _NADA, True),
        (83957, 83953, _NADA, True),
        (83957, 83956, _NADA, True),
        (83957, 83960, _NADA, True),
        (83957, 84677, _NADA, True),
        (83957, 545902, _NADA, True),
        (83960, 9, _LE, True),
        (83960, 83953, _NADA, True),
        (83960, 83956, _NADA, True),
        (83960, 83957, _NADA, True),
        (83960, 545902, _NADA, True),
        (83962, 12, _EE, True),
        (84677, 545902, _NADA, True),
        (545902, 83957, _NADA, True),
    )
)

_GATILHO = (
    "DO $$ BEGIN"
    " IF EXISTS (SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace"
    "            WHERE n.nspname = '{schema}' AND p.proname = 'historico_captura')"
    " AND NOT EXISTS (SELECT 1 FROM pg_trigger t"
    "                 WHERE t.tgrelid = '\"{schema}\".{tabela}'::regclass"
    "                 AND t.tgname = 'historico_captura') THEN"
    '  CREATE TRIGGER historico_captura AFTER INSERT OR UPDATE OR DELETE ON "{schema}".{tabela}'
    "  FOR EACH ROW WHEN (coalesce(current_setting('davinci.ator', true), '') <> '')"
    '  EXECUTE FUNCTION "{schema}".historico_captura();'
    " END IF; END $$"
)


def _quem(coluna: str, tabela: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        [coluna],
        [f"{SCHEMA}.users.id"],
        name=op.f(f"fk_{tabela}_{coluna}_users"),
        ondelete="SET NULL",
    )


def _criar_transicoes() -> None:
    op.create_table(
        TRANSICOES,
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("origem_situacao_id", sa.BigInteger(), nullable=False),
        sa.Column("destino_situacao_id", sa.BigInteger(), nullable=False),
        sa.Column("estornar_contas", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("estornar_estoque", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("lancar_estoque", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("ativa", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "criado_em", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
        ),
        sa.Column("criado_por", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "atualizado_em",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("atualizado_por", postgresql.UUID(as_uuid=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TRANSICOES}")),
        sa.UniqueConstraint(
            "origem_situacao_id",
            "destino_situacao_id",
            name=op.f(f"uq_{TRANSICOES}_origem_situacao_id_destino_situacao_id"),
        ),
        sa.CheckConstraint(
            "origem_situacao_id <> destino_situacao_id",
            name=op.f(f"ck_{TRANSICOES}_origem_destino"),
        ),
        sa.ForeignKeyConstraint(
            ["origem_situacao_id"],
            [f"{SCHEMA}.situacao_bling.id"],
            name=op.f(f"fk_{TRANSICOES}_origem_situacao_id_situacao_bling"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["destino_situacao_id"],
            [f"{SCHEMA}.situacao_bling.id"],
            name=op.f(f"fk_{TRANSICOES}_destino_situacao_id_situacao_bling"),
            ondelete="RESTRICT",
        ),
        _quem("criado_por", TRANSICOES),
        _quem("atualizado_por", TRANSICOES),
        schema=SCHEMA,
    )


def _criar_historico() -> None:
    origens = ", ".join(f"'{o}'" for o in ORIGENS)
    op.create_table(
        HISTORICO,
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("bling_id", sa.BigInteger(), nullable=False),
        sa.Column("numero", sa.Text(), nullable=True),
        sa.Column("de_id", sa.BigInteger(), nullable=True),
        sa.Column("para_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "quando", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
        ),
        sa.Column("usuario_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("usuario_nome", sa.Text(), nullable=False),
        sa.Column("observacao", sa.Text(), nullable=True),
        sa.Column("fora_da_tabela", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("acoes_previstas", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("origem", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{HISTORICO}")),
        sa.CheckConstraint(f"origem IN ({origens})", name=op.f(f"ck_{HISTORICO}_origem")),
        sa.CheckConstraint(
            "length(btrim(usuario_nome)) > 0", name=op.f(f"ck_{HISTORICO}_usuario_nome")
        ),
        sa.CheckConstraint(
            f"numero IS NULL OR {CHECK_NUMERO}", name=op.f(f"ck_{HISTORICO}_numero")
        ),
        _quem("usuario_id", HISTORICO),
        schema=SCHEMA,
    )
    op.create_index(
        op.f(f"ix_{HISTORICO}_numero_quando_id"),
        HISTORICO,
        ["numero", "quando", "id"],
        schema=SCHEMA,
    )
    op.create_index(
        op.f(f"ix_{HISTORICO}_bling_id_quando_id"),
        HISTORICO,
        ["bling_id", "quando", "id"],
        schema=SCHEMA,
    )
    op.create_index(op.f(f"ix_{HISTORICO}_quando"), HISTORICO, ["quando"], schema=SCHEMA)
    op.create_index(
        op.f(f"ix_{HISTORICO}_usuario_id"),
        HISTORICO,
        ["usuario_id"],
        schema=SCHEMA,
        postgresql_where=sa.text("usuario_id IS NOT NULL"),
    )


def _criar_alteracoes() -> None:
    op.create_table(
        ALTERACOES,
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("numero", sa.Text(), nullable=False),
        sa.Column("bling_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "quando", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
        ),
        sa.Column("usuario_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("usuario_nome", sa.Text(), nullable=False),
        sa.Column("tipo", sa.Text(), nullable=False),
        sa.Column("texto", sa.Text(), nullable=False),
        sa.Column("sku_antes", sa.Text(), nullable=True),
        sa.Column("nome_antes", sa.Text(), nullable=True),
        sa.Column("sku_depois", sa.Text(), nullable=True),
        sa.Column("nome_depois", sa.Text(), nullable=True),
        sa.Column("dados", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("idem_key", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{ALTERACOES}")),
        sa.CheckConstraint(CHECK_TIPO, name=op.f(f"ck_{ALTERACOES}_tipo")),
        sa.CheckConstraint(CHECK_NUMERO, name=op.f(f"ck_{ALTERACOES}_numero")),
        sa.CheckConstraint(
            "length(btrim(usuario_nome)) > 0", name=op.f(f"ck_{ALTERACOES}_usuario_nome")
        ),
        _quem("usuario_id", ALTERACOES),
        schema=SCHEMA,
    )
    op.create_index(
        op.f(f"ix_{ALTERACOES}_numero_quando_id"),
        ALTERACOES,
        ["numero", "quando", "id"],
        schema=SCHEMA,
    )
    op.create_index(
        op.f(f"uq_{ALTERACOES}_idem_key"),
        ALTERACOES,
        ["idem_key"],
        unique=True,
        schema=SCHEMA,
        postgresql_where=sa.text("idem_key IS NOT NULL"),
    )
    op.create_index(
        op.f(f"ix_{ALTERACOES}_usuario_id"),
        ALTERACOES,
        ["usuario_id"],
        schema=SCHEMA,
        postgresql_where=sa.text("usuario_id IS NOT NULL"),
    )


def carga(bind) -> int:
    """As 38 transições do pedido. Devolve quantas entraram (0 = catálogo de situações vazio)."""
    s = SCHEMA
    ids = sorted({i for linha in CARGA for i in linha[:2]})
    existem = {
        r[0]
        for r in bind.execute(
            sa.text(f'SELECT id FROM "{s}".situacao_bling WHERE id = ANY(:ids)'), {"ids": ids}
        )
    }
    faltam = [i for i in ids if i not in existem]
    if faltam:
        total = bind.execute(sa.text(f'SELECT count(*) FROM "{s}".situacao_bling')).scalar_one()
        if total == 0:
            print(  # noqa: T201
                "[0532] situacao_bling vazia (cópia sem situações): carga das transições pulada"
            )
            return 0
        raise RuntimeError(
            "0532: faltam em situacao_bling as situações "
            + ", ".join(str(i) for i in faltam)
            + " — rode a sincronização das situações do Bling antes (a carga das 38 transições"
            " ficaria pela metade)."
        )
    tabela = sa.table(
        TRANSICOES,
        sa.column("origem_situacao_id", sa.BigInteger()),
        sa.column("destino_situacao_id", sa.BigInteger()),
        sa.column("estornar_contas", sa.Boolean()),
        sa.column("estornar_estoque", sa.Boolean()),
        sa.column("lancar_estoque", sa.Boolean()),
        sa.column("ativa", sa.Boolean()),
        schema=s,
    )
    op.bulk_insert(
        tabela,
        [
            {
                "origem_situacao_id": o,
                "destino_situacao_id": d,
                "estornar_contas": ec,
                "estornar_estoque": ee,
                "lancar_estoque": le,
                "ativa": ativa,
            }
            for o, d, ec, ee, le, ativa in CARGA
        ],
    )
    return len(CARGA)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    _criar_transicoes()
    _criar_historico()
    _criar_alteracoes()
    # Só o quadro recebe o gatilho do Histórico; as outras duas são a própria trilha.
    op.execute(_GATILHO.format(schema=SCHEMA, tabela=TRANSICOES))
    n = carga(op.get_bind())
    print(f"[0532] pedido_transicoes: {n} transições da carga inicial")  # noqa: T201


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    for tabela in (ALTERACOES, HISTORICO, TRANSICOES):
        op.execute(f'DROP TABLE IF EXISTS "{SCHEMA}".{tabela}')
