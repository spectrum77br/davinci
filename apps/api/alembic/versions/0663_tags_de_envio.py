"""As tags de estoque da pessoa viram tags de envio (M-949)

`users.stock_tags` guardava as tags do CÓDIGO (ci, pi, ra, sa, sp, us, cd, fake, mala, eletro,
insumos). Passa a guardar as tags de ENVIO (Cadastros › Estoque › Tag de envio, sem o ponto: cd, ci,
dv, pi, ra, sp); quem traduz uma na outra é services/sku_tags.tags_da_pessoa (cd abre cd, mala e
eletro; dv abre dv e us).

O QUE FAZ, numa transação só: converte uma vez `stock_tags` e `video_trava_tags` (a Trava de vídeo
é um pedaço das tags da pessoa): cd, mala e eletro → cd; us → dv; ci, pi, ra e sp ficam; sa, fake e
insumos saem. Sem repetir, em A–Z; sem nenhuma → NULL (como a API grava). Valor que não é dessas
onze (nem dv) PARA a migration: nada é jogado fora calado.

O que cada pessoa tinha, das duas colunas, fica guardado em `users_tags_antes_0663` (só o id e as
tags), para o downgrade devolver igual.

DOWNGRADE: quem não mudou desde a conversão volta igual; quem mudou (ou entrou) depois volta pela
tradução (cd → cd, mala e eletro; dv → us). A tabela guardada some.

Revision ID: 0663_tags_de_envio
Revises: 0657_reembolso_novo_na_margem
Create Date: 2026-12-15
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos desta migration (schema), sem entrada de fora
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision: str = "0663_tags_de_envio"
# na junção: 0662_equipes_comissao
down_revision: str | None = "0657_reembolso_novo_na_margem"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
ANTES = "users_tags_antes_0663"
COLUNAS = ("stock_tags", "video_trava_tags")

# Congelado nesta data (nunca importar do código vivo).
PARA_ENVIO: dict[str, str | None] = {
    "cd": "cd",
    "mala": "cd",
    "eletro": "cd",
    "us": "dv",
    "dv": "dv",
    "ci": "ci",
    "pi": "pi",
    "ra": "ra",
    "sp": "sp",
    "sa": None,
    "fake": None,
    "insumos": None,
}
PARA_CODIGO: dict[str, tuple[str, ...]] = {"cd": ("cd", "mala", "eletro"), "dv": ("us",)}


def converter(tags: list[str]) -> list[str] | None:
    """As tags de envio de quem tinha estas; valor desconhecido: KeyError."""
    novas = {PARA_ENVIO[t.strip().lower()] for t in tags}
    return sorted(t for t in novas if t) or None


def _ler(bind: sa.Connection, tabela: str, coluna: str) -> dict[str, list[str]]:
    """{id: tags} de quem tem a lista (NULL e o null do JSON ficam de fora)."""
    consulta = sa.text(
        f'SELECT id::text AS id, {coluna} AS tags FROM "{SCHEMA}".{tabela}'
        f" WHERE jsonb_typeof({coluna}) = 'array'"
    ).columns(id=sa.Text, tags=JSONB)
    return dict(tuple(linha) for linha in bind.execute(consulta).all())


def _gravar(bind: sa.Connection, quem: str, coluna: str, tags: list[str] | None) -> None:
    bind.execute(
        sa.text(
            f'UPDATE "{SCHEMA}".users SET {coluna} = :t WHERE id = CAST(:id AS uuid)'
        ).bindparams(sa.bindparam("t", type_=JSONB(none_as_null=True))),
        {"t": tags, "id": quem},
    )


def _travar() -> None:
    """Ninguém troca as tags de uma pessoa entre a leitura e a gravação (ler continua podendo)."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(f'LOCK TABLE "{SCHEMA}".users IN SHARE ROW EXCLUSIVE MODE')


def upgrade() -> None:
    _travar()
    bind = op.get_bind()
    op.execute(
        f"""
        CREATE TABLE "{SCHEMA}".{ANTES} AS
        SELECT id, stock_tags, video_trava_tags FROM "{SCHEMA}".users
         WHERE jsonb_typeof(stock_tags) = 'array' OR jsonb_typeof(video_trava_tags) = 'array'
        """
    )
    op.execute(f'ALTER TABLE "{SCHEMA}".{ANTES} ADD PRIMARY KEY (id)')
    op.execute(
        f'COMMENT ON TABLE "{SCHEMA}".{ANTES} IS'
        " 'As tags de cada pessoa antes da 0663 (M-949), para o downgrade.'"
    )
    for coluna in COLUNAS:
        for quem, tags in _ler(bind, "users", coluna).items():
            try:
                novas = converter(tags)
            except (KeyError, AttributeError):
                raise RuntimeError(
                    f"0663: o usuário {quem} tem uma tag desconhecida em {coluna}: {tags!r}."
                    " Nada foi mudado."
                ) from None
            _gravar(bind, quem, coluna, novas)


def downgrade() -> None:
    _travar()
    bind = op.get_bind()
    for coluna in COLUNAS:
        antes, agora = _ler(bind, ANTES, coluna), _ler(bind, "users", coluna)
        for quem in antes.keys() | agora.keys():
            hoje = agora.get(quem)
            if quem in antes and converter(antes[quem]) == hoje:
                tags = antes[quem]  # não mudou desde a conversão: volta igual
            else:
                tags = [c for t in hoje or [] for c in PARA_CODIGO.get(t, (t,))] or None
            _gravar(bind, quem, coluna, tags)
    op.execute(f'DROP TABLE "{SCHEMA}".{ANTES}')
