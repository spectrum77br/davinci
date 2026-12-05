"""Tabela de Preços › Tarefas: a cobrança pode ser "nenhuma" e a tarefa ganha o Informativo (M-504)

Pedido M-504 do dono (05/12/2026, prévia 98 aprovada com "Sim, enviar"): cobrança e informativo
separados, cada um podendo ser ninguém — "Eu posso ter cobrança para a plataforma informativo ao
Harry Potter". Aqui só o banco.

ESTRUTURA:
- `pricing_tarefas.cobranca_tipo`: o CHECK (`ck_pricing_tarefas_cobranca_tipo`) passa a aceitar
  também 'nenhuma' (ninguém cobra: nenhuma mensagem, nada no Resumo nem no sino). O CHECK de par
  (`cobranca_usuario_so_no_tipo_usuario`) já serve: fora do tipo 'usuario', usuário vazio. O
  CHECK do `modo` do Resumo NÃO muda (só os 3 tipos que gravam linha; 'nenhuma' não grava).
- `pricing_tarefas.informativo_tipo` TEXT NOT NULL DEFAULT 'nenhum', CHECK nenhum / equipe /
  usuario (`ck_pricing_tarefas_informativo_tipo`).
- `pricing_tarefas.informativo_usuario_id` (FK users ON DELETE SET NULL), com o mesmo CHECK de
  par da cobrança (`ck_pricing_tarefas_informativo_usuario_so_no_tipo_usuario`).
- DADOS: nenhum UPDATE. As tarefas de hoje ficam com o informativo 'nenhum' (o padrão da coluna)
  e a cobrança delas não muda (na produção, 05/12/2026: 9 tarefas — 8 cobradas a um usuário e 1
  por equipe).

Como a 0569: os CHECKs e a FK entram NOT VALID e são validados logo depois. O ADD COLUMN com
padrão constante é só metadado (PG 11+), sem reescrever a tabela; tudo numa transação curta (a
tabela tem poucas linhas).

A equipe aplica esta migration ANTES de publicar o código novo: o modelo passa a pedir as colunas
novas em todo SELECT da tarefa (a sub-aba Tarefas e o disparo do worker, a cada 5 min). Com as
colunas e o código de antes, nada muda (o código de antes não lê nem grava o informativo e não
grava 'nenhuma').

`SET LOCAL lock_timeout = '5s'` como na 0554/0573: o ALTER espera o disparo do worker (FOR UPDATE
nas tarefas a cada 5 min) e a FK nova trava `users` por um instante; se algo segurar por mais de
5 s, a migration desiste e é só rodar de novo.

DOWNGRADE: a tarefa com a cobrança 'nenhuma' volta como 'plataforma' (o código de antes não sabe
o que é 'nenhuma'; 'plataforma' também não manda nada nem grava no Resumo), as duas colunas do
informativo saem (com os CHECKs e a FK delas) e o CHECK da cobrança volta aos 3 tipos. Subir de
novo NÃO devolve o 'nenhuma' nem o informativo: quem for desfazer anota antes
(`SELECT id, cobranca_tipo, informativo_tipo, informativo_usuario_id FROM davinci.pricing_tarefas
WHERE cobranca_tipo = 'nenhuma' OR informativo_tipo <> 'nenhum'`).

ENCADEAMENTO: a 0574 vem depois da 0573 (a ponta do main em 05/12/2026). A 0571 e a 0572 são da
M-498/499 (outro ramo) e não estão no main: se entrarem antes, quem publicar por último troca o
`down_revision` da primeira migration dele para a ponta do main (só essa linha e o "Revises"
abaixo). O teste (`tests/test_precos_tarefas_informativo_migration.py`) não fixa a mãe: exige uma
ponta só, com a 0574 nela.

Revision ID: 0574_pricing_tarefa_informativo
Revises: 0573_pricing_tarefa_centros
Create Date: 2026-12-05
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos desta migration (schema), sem entrada de fora
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0574_pricing_tarefa_informativo"
down_revision: str | None = "0573_pricing_tarefa_centros"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "pricing_tarefas"
# FIXOS (não importam as constantes vivas de models/pricing_tarefa).
TIPOS_COBRANCA_ANTES = ("plataforma", "equipe", "usuario")
TIPOS_COBRANCA = (*TIPOS_COBRANCA_ANTES, "nenhuma")
TIPOS_INFORMATIVO = ("nenhum", "equipe", "usuario")

CK_COBRANCA = f"ck_{TABELA}_cobranca_tipo"
CK_INFORMATIVO = f"ck_{TABELA}_informativo_tipo"
CK_PAR_INFORMATIVO = f"ck_{TABELA}_informativo_usuario_so_no_tipo_usuario"
FK_INFORMATIVO = f"fk_{TABELA}_informativo_usuario_id_users"


def _in(coluna: str, valores: tuple) -> str:
    return f"{coluna} IN ({', '.join(repr(v) for v in valores)})"


def _tabela() -> str:
    return f'"{SCHEMA}".{TABELA}'


def _validar(constraint: str) -> None:
    op.execute(f"ALTER TABLE {_tabela()} VALIDATE CONSTRAINT {constraint}")


def _trocar_check_da_cobranca(tipos: tuple) -> None:
    """O CHECK da cobrança com os `tipos`: troca NOT VALID e valida logo depois (como a 0569)."""
    op.execute(
        f"ALTER TABLE {_tabela()} DROP CONSTRAINT {CK_COBRANCA},"
        f" ADD CONSTRAINT {CK_COBRANCA} CHECK ({_in('cobranca_tipo', tipos)}) NOT VALID"
    )
    _validar(CK_COBRANCA)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    _trocar_check_da_cobranca(TIPOS_COBRANCA)
    op.execute(
        f"ALTER TABLE {_tabela()}"
        " ADD COLUMN informativo_tipo text NOT NULL DEFAULT 'nenhum',"
        " ADD COLUMN informativo_usuario_id uuid"
    )
    op.execute(
        f"ALTER TABLE {_tabela()}"
        f" ADD CONSTRAINT {CK_INFORMATIVO}"
        f" CHECK ({_in('informativo_tipo', TIPOS_INFORMATIVO)}) NOT VALID,"
        f" ADD CONSTRAINT {CK_PAR_INFORMATIVO}"
        " CHECK (informativo_tipo = 'usuario' OR informativo_usuario_id IS NULL) NOT VALID,"
        f" ADD CONSTRAINT {FK_INFORMATIVO} FOREIGN KEY (informativo_usuario_id)"
        f' REFERENCES "{SCHEMA}".users (id) ON DELETE SET NULL NOT VALID'
    )
    for constraint in (CK_INFORMATIVO, CK_PAR_INFORMATIVO, FK_INFORMATIVO):
        _validar(constraint)
    bind = op.get_bind()
    total = bind.execute(sa.text(f"SELECT count(*) FROM {_tabela()}")).scalar_one()
    print(  # noqa: T201
        f"[0574] cobrança aceita 'nenhuma'; {total} tarefa(s) com o informativo 'nenhum' "
        "(a cobrança delas não mudou)"
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    # Ninguém grava 'nenhuma' entre a troca e a volta do CHECK.
    op.execute(f"LOCK TABLE {_tabela()} IN ACCESS EXCLUSIVE MODE")
    voltaram = (
        op.get_bind()
        .execute(
            sa.text(
                f"UPDATE {_tabela()} SET cobranca_tipo = 'plataforma' "
                "WHERE cobranca_tipo = 'nenhuma'"
            )
        )
        .rowcount
    )
    op.execute(
        f"ALTER TABLE {_tabela()}"
        f" DROP CONSTRAINT {CK_PAR_INFORMATIVO},"
        f" DROP CONSTRAINT {CK_INFORMATIVO},"
        f" DROP CONSTRAINT {FK_INFORMATIVO},"
        " DROP COLUMN informativo_usuario_id,"
        " DROP COLUMN informativo_tipo"
    )
    _trocar_check_da_cobranca(TIPOS_COBRANCA_ANTES)
    print(  # noqa: T201
        f"[0574] {voltaram} tarefa(s) com a cobrança 'nenhuma' voltaram como 'plataforma'; "
        "o informativo saiu"
    )
