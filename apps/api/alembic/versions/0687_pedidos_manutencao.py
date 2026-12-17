"""Grupos: Pedidos › Manutenção ganha a caixinha dela, com o que a Pedidos tinha (M-1015)

17/12/2026 (dono: "quando desmarco a flag manutenção, desmarca de pedidos. corrigir."; aprovado com
"Sim, pode enviar", opção a). Até aqui as linhas Pedidos › Manutenção e Pedidos › Pedidos da janela
do grupo usavam a MESMA chave (`erp_pedidos`) e mudavam juntas. O código novo dá à Manutenção a
chave `pedidos_manutencao`. Para ninguém perder nada no dia, esta migração copia o `erp_pedidos` de
cada grupo e de cada pessoa para `pedidos_manutencao`, com os mesmos Ver, Editar e Excluir (a
cascata de sempre: excluir liga editar e ver; editar liga ver). Depois o dono desmarca no grupo o
que quiser.

Quem tem: os grupos que já tinham a linha Pedidos (em 17/12/2026, Vendas, Churchill e Cairo SA:
Ver, Editar e Excluir) e as pessoas com `erp_pedidos` em `users.permissions` (a soma dos grupos ou
a permissão antiga por pessoa, de quem nunca entrou em grupo). Uma chave `pedidos_manutencao` que
já exista fica com o que tem MAIS o que vem do `erp_pedidos` (nunca perde caixinha). Nenhuma
outra chave muda.

SOBE JUNTO COM A API NOVA: a API de antes não conhece a chave nova (o GET /api/users/me/permissions
dela, que nenhuma tela chama, recusaria a pessoa). Com a API nova sem esta migração, quem lê a
Manutenção pelos grupos perde a subaba e o botão "Manutenção" do Estoque › Produtos.

DOWNGRADE: tira a chave `pedidos_manutencao` de todos os grupos e de todas as pessoas (o código de
antes volta a ler a Manutenção pelo `erp_pedidos`). O que o administrador desmarcou só na
Manutenção depois daqui se perde: volta a valer o da Pedidos, como era.

Revision ID: 0687_pedidos_manutencao
Revises: 0682_lives_mega_produtos
Create Date: 2026-12-17
"""

# ruff: noqa: S608  (o schema é constante do módulo)
import json
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision: str = "0687_pedidos_manutencao"
down_revision: str | None = "0682_lives_mega_produtos"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
DE = "erp_pedidos"
PARA = "pedidos_manutencao"
ACOES = ("view", "edit", "delete")
# (tabela, coluna das caixinhas)
TABELAS = (("acesso_grupos", "permissoes"), ("users", "permissions"))


def _log(texto: str) -> None:
    print(f"[0687 manutenção] {texto}", flush=True)  # noqa: T201


def _uma(p) -> dict[str, bool]:
    """Uma tela com a cascata: excluir liga editar e ver; editar liga ver. Formato torto = nada."""
    p = p if isinstance(p, dict) else {}
    excluir = p.get("delete") is True
    editar = excluir or p.get("edit") is True
    return {"view": editar or p.get("view") is True, "edit": editar, "delete": excluir}


def _linhas(sql: str) -> list:
    consulta = sa.text(sql).columns(caixinhas=JSONB)
    return list(op.get_bind().execute(consulta).mappings())


def _travar() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(f'LOCK TABLE "{SCHEMA}".users, "{SCHEMA}".acesso_grupos IN SHARE ROW EXCLUSIVE MODE')


def upgrade() -> None:
    _travar()
    for tabela, coluna in TABELAS:
        linhas = _linhas(
            f"SELECT id, {'nome' if tabela == 'acesso_grupos' else 'name'} AS nome,"
            f' {coluna} AS caixinhas FROM "{SCHEMA}".{tabela}'
            f" WHERE jsonb_typeof({coluna}) = 'object' AND {coluna} ? '{DE}'"
            " ORDER BY 2, 1"
        )
        mudou = 0
        for linha in linhas:
            caixinhas = linha["caixinhas"]
            de, ja = _uma(caixinhas.get(DE)), _uma(caixinhas.get(PARA))
            novo = {a: de[a] or ja[a] for a in ACOES}
            # O grupo só guarda a tela que ele liga (services/acesso_grupos.limpar): sem Ver, nada.
            if tabela == "acesso_grupos" and not novo["view"]:
                continue
            if caixinhas.get(PARA) == novo:
                continue
            op.get_bind().execute(
                sa.text(
                    f'UPDATE "{SCHEMA}".{tabela}'
                    f" SET {coluna} = {coluna} || jsonb_build_object('{PARA}', cast(:p as jsonb)),"
                    " updated_at = now() WHERE id = :id"
                ),
                {"p": json.dumps(novo), "id": linha["id"]},
            )
            mudou += 1
            if novo["view"]:
                letras = "".join(n for a, n in zip(ACOES, "VEX", strict=True) if novo[a])
                _log(f"{tabela}: {linha['nome'] or str(linha['id'])[:8]} ganha {PARA} {letras}")
        _log(f"{tabela}: {mudou} de {len(linhas)} com {DE} receberam {PARA}")


def downgrade() -> None:
    _travar()
    for tabela, coluna in TABELAS:
        op.execute(
            f"UPDATE \"{SCHEMA}\".{tabela} SET {coluna} = {coluna} - '{PARA}', updated_at = now()"
            f" WHERE jsonb_typeof({coluna}) = 'object' AND {coluna} ? '{PARA}'"
        )
    _log(f"{PARA} tirada dos grupos e das pessoas")
