"""Grupos: Atendimento › Caixa e Métricas marcadas, e sai o grupo "E-mail do atendimento" (M-959)

Prévia 167, parte D1 (16/12/2026). O código novo abre o Atendimento pelos grupos: a Caixa com
`atendimento_caixa` e as Métricas com `atendimento_metricas`. Até aqui ele abria para toda pessoa
ativa, menos o operador de estoque. Para ninguém perder a tela, esta migração marca o Ver das duas
nos 6 grupos. E apaga o grupo 3, "E-mail do atendimento": a chave dele (`atendimento_email`) não
abre nada desde a M-732.

SOBE JUNTO COM A API NOVA: sem ela, quem não é administrador perde o Atendimento. A API de antes
não lê as duas chaves novas, então a migração pode subir antes do código.

QUEM GANHA E QUEM PERDE (produção conferida em 16/12/2026, só leitura):
  - perde tela: ninguém;
  - cairo sa, churchill, israel, londres, marrocos e thatcher: as duas chaves; continuam com a
    Caixa, a Garantia e as Métricas, como já tinham;
  - azeroth, coreia, espanha, factor e paris: recebem as duas chaves pelo grupo Estoque e continuam
    sem o Atendimento, porque são operadores de estoque (services/atendimento/acesso.SO_DE_ESTOQUE);
  - israel: sai do grupo 3 e perde a chave `atendimento_email`, que não abria nada. Continua em
    Vendas, com tudo o que tem;
  - bill gates (o dono, sem grupo): nada aqui; ele vê pelo `owner_open_id`;
  - a subaba Pedidos › Devolução abre para cairo sa, churchill, israel, londres, marrocos e
    thatcher pela linha Devoluções que os grupos deles JÁ têm: é código, nada se grava aqui.

TRAVAS: os grupos têm de ser exatamente estes, por número E nome, e o grupo 3 só pode ter a
chave do e-mail e o israel dentro, que tem de estar também em Vendas. Qualquer diferença (um grupo
novo, um nome trocado, outra pessoa no grupo 3) para a migração SEM mudar nada. Sem grupo nenhum
(banco novo) não há o que fazer.

`users.permissions`: só as três chaves desta mudança são refeitas, com a soma dos grupos da pessoa
(a conta de services/acesso_grupos.calcular); as outras telas não são tocadas.

DOWNGRADE: devolve o grupo 3 (mesmo número, nome e pessoa) e as três chaves como estavam, com a
tabela `acesso_grupos_antes_0670` (só números, nomes de grupo e caixinhas). O que o administrador
tiver mudado nas outras telas dos grupos depois daqui fica como está.

Revision ID: 0670_grupos_atendimento
Revises: 0669_fim_da_trava_de_video
Create Date: 2026-12-16
"""

# ruff: noqa: S608  (o schema é constante do módulo)
import json
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision: str = "0670_grupos_atendimento"
down_revision: str | None = "0669_fim_da_trava_de_video"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
ANTES = "acesso_grupos_antes_0670"

MARCAR = ("atendimento_caixa", "atendimento_metricas")
CHAVE_DO_EMAIL = "atendimento_email"
CHAVES = (*MARCAR, CHAVE_DO_EMAIL)
VENDAS = 2
GRUPOS = {
    1: "Estoque",
    VENDAS: "Vendas",
    4: "Estoque produtos",
    5: "Chamados e devoluções",
    6: "Churchill",
    7: "Cairo SA",
}
SAI, SAI_NOME, SAI_PESSOA = 3, "E-mail do atendimento", "israel"


def _log(texto: str) -> None:
    print(f"[0670 grupos] {texto}", flush=True)  # noqa: T201


def _travar() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(
        f'LOCK TABLE "{SCHEMA}".users, "{SCHEMA}".acesso_grupos, "{SCHEMA}".acesso_grupo_membros'
        " IN SHARE ROW EXCLUSIVE MODE"
    )


def _linhas(sql: str, *caixinhas: str) -> list:
    """As linhas; `caixinhas` são as colunas jsonb (sem o tipo, o driver as devolve como texto)."""
    consulta = sa.text(sql).columns(**dict.fromkeys(caixinhas, JSONB))
    return list(op.get_bind().execute(consulta).mappings())


def _uma(p) -> dict[str, bool]:
    """Uma tela com a cascata: excluir liga editar e ver; editar liga ver."""
    p = p if isinstance(p, dict) else {}
    excluir = p.get("delete") is True
    editar = excluir or p.get("edit") is True
    return {"view": editar or p.get("view") is True, "edit": editar, "delete": excluir}


def _soma(matrizes: list[dict], chave: str) -> dict[str, bool]:
    partes = [_uma(m.get(chave)) for m in matrizes]
    return {acao: any(p[acao] for p in partes) for acao in ("view", "edit", "delete")}


def _guardar(tipo: str, chave: str, antes: dict) -> None:
    op.get_bind().execute(
        sa.text(
            f'INSERT INTO "{SCHEMA}".{ANTES} (tipo, chave, antes)'
            " VALUES (:tipo, :chave, cast(:antes as jsonb))"
        ),
        {"tipo": tipo, "chave": chave, "antes": json.dumps(antes)},
    )


def _so_as_chaves(permissoes) -> dict:
    """As três chaves como estão gravadas; a que não existe não vem."""
    permissoes = permissoes if isinstance(permissoes, dict) else {}
    return {c: permissoes[c] for c in CHAVES if c in permissoes}


def _gravar(tabela: str, ident, permissoes: dict, coluna: str) -> None:
    op.get_bind().execute(
        sa.text(
            f'UPDATE "{SCHEMA}".{tabela} SET {coluna} = cast(:p as jsonb), updated_at = now()'
            " WHERE id = :id"
        ),
        {"p": json.dumps(permissoes), "id": ident},
    )


def _conferir(grupos: dict[int, dict], membros: list) -> None:
    """Os grupos e as pessoas de 16/12/2026, por número e nome; senão para, sem mudar nada."""
    esperado = {**GRUPOS, SAI: SAI_NOME}
    achado = {i: g["nome"] for i, g in grupos.items()}
    if achado != esperado:
        difere = sorted(i for i in {*achado, *esperado} if achado.get(i) != esperado.get(i))
        raise RuntimeError(f"0670: os grupos {difere} não são os conferidos. Nada foi mudado.")
    if set(grupos[SAI]["permissoes"] or {}) - {CHAVE_DO_EMAIL} or grupos[SAI]["colunas"]:
        raise RuntimeError(f"0670: o grupo {SAI} libera mais que o e-mail. Nada foi mudado.")
    dentro = [m for m in membros if m["grupo_id"] == SAI]
    de_vendas = {m["user_id"] for m in membros if m["grupo_id"] == VENDAS}
    if (
        len(dentro) != 1
        or (dentro[0]["name"] or "").strip().lower() != SAI_PESSOA
        or dentro[0]["user_id"] not in de_vendas
    ):
        raise RuntimeError(
            f"0670: no grupo {SAI} tinha de haver só {SAI_PESSOA}, que também está em"
            f" {GRUPOS[VENDAS]}. Nada foi mudado."
        )


def upgrade() -> None:
    _travar()
    grupos = {
        g["id"]: g
        for g in _linhas(
            f'SELECT id, nome, permissoes, colunas FROM "{SCHEMA}".acesso_grupos',
            "permissoes",
            "colunas",
        )
    }
    membros = _linhas(
        f"""
        SELECT m.grupo_id, m.user_id, u.name, u.permissions
          FROM "{SCHEMA}".acesso_grupo_membros m JOIN "{SCHEMA}".users u ON u.id = m.user_id
         ORDER BY lower(u.name), m.grupo_id
        """,
        "permissions",
    )
    if grupos:
        _conferir(grupos, membros)

    op.execute(
        f"""
        CREATE TABLE "{SCHEMA}".{ANTES} (
            tipo text NOT NULL, chave text NOT NULL, antes jsonb NOT NULL, PRIMARY KEY (tipo, chave)
        )
        """
    )
    op.execute(
        f'COMMENT ON TABLE "{SCHEMA}".{ANTES} IS'
        " 'Os grupos e as caixinhas do Atendimento antes da 0670 (M-959), para o downgrade.'"
    )
    if not grupos:
        _log("sem grupos: nada a fazer")
        return

    # O grupo que sai, inteiro, e quem está nele (o DELETE leva os membros junto).
    op.execute(
        f"""
        INSERT INTO "{SCHEMA}".{ANTES}
        SELECT 'grupo_que_sai', id::text, to_jsonb(g) FROM "{SCHEMA}".acesso_grupos g
         WHERE id = {SAI}
        UNION ALL
        SELECT 'membro_que_sai', user_id::text, to_jsonb(m)
          FROM "{SCHEMA}".acesso_grupo_membros m WHERE grupo_id = {SAI}
        """
    )
    op.execute(f'DELETE FROM "{SCHEMA}".acesso_grupos WHERE id = {SAI}')

    novos: dict[int, dict] = {}
    for gid in GRUPOS:
        antes = grupos[gid]["permissoes"] or {}
        novos[gid] = {**antes, **{c: {**_uma(antes.get(c)), "view": True} for c in MARCAR}}
        _guardar("grupo", str(gid), _so_as_chaves(antes))
        _gravar("acesso_grupos", gid, novos[gid], "permissoes")

    pessoas = {m["user_id"]: m for m in membros}
    for uid, pessoa in pessoas.items():
        antes = pessoa["permissions"] if isinstance(pessoa["permissions"], dict) else {}
        dela = [
            novos[m["grupo_id"]] for m in membros if m["user_id"] == uid and m["grupo_id"] != SAI
        ]
        depois = {**antes, **{c: _soma(dela, c) for c in CHAVES}}
        _guardar("pessoa", str(uid), _so_as_chaves(antes))
        _gravar("users", uid, depois, "permissions")
        ganha = [c for c in CHAVES if depois[c]["view"] and not _uma(antes.get(c))["view"]]
        perde = [c for c in CHAVES if _uma(antes.get(c))["view"] and not depois[c]["view"]]
        _log(
            f"{pessoa['name'] or str(uid)[:8]}: ganha {', '.join(ganha) or 'nada'};"
            f" perde {', '.join(perde) or 'nada'}"
        )
    _log(f"{len(GRUPOS)} grupos marcados, {len(pessoas)} pessoas refeitas, grupo {SAI} apagado")


def downgrade() -> None:
    _travar()
    guardado = _linhas(f'SELECT tipo, chave, antes FROM "{SCHEMA}".{ANTES}', "antes")
    repetido = _linhas(
        f"""
        SELECT g.id FROM "{SCHEMA}".acesso_grupos g
          JOIN "{SCHEMA}".{ANTES} a ON a.tipo = 'grupo_que_sai'
         WHERE g.id = a.chave::int OR lower(g.nome) = lower(a.antes->>'nome')
        """
    )
    if repetido:
        raise RuntimeError(
            f"0670: já existe um grupo com o número ou o nome do que volta ({SAI_NOME})."
            " Nada foi mudado."
        )
    op.execute(
        f"""
        INSERT INTO "{SCHEMA}".acesso_grupos
        SELECT (jsonb_populate_record(NULL::"{SCHEMA}".acesso_grupos, antes)).*
          FROM "{SCHEMA}".{ANTES} WHERE tipo = 'grupo_que_sai'
        """
    )
    op.execute(
        f"""
        INSERT INTO "{SCHEMA}".acesso_grupo_membros
        SELECT (jsonb_populate_record(NULL::"{SCHEMA}".acesso_grupo_membros, antes)).*
          FROM "{SCHEMA}".{ANTES} a WHERE tipo = 'membro_que_sai'
           AND EXISTS (SELECT 1 FROM "{SCHEMA}".users u WHERE u.id::text = a.chave)
        """
    )
    for tipo, tabela, coluna in (
        ("grupo", "acesso_grupos", "permissoes"),
        ("pessoa", "users", "permissions"),
    ):
        agora = {
            str(x["id"]): x
            for x in _linhas(
                f'SELECT id, {coluna} AS permissoes FROM "{SCHEMA}".{tabela}', "permissoes"
            )
        }
        for g in guardado:
            if g["tipo"] != tipo or g["chave"] not in agora:
                continue
            atual = agora[g["chave"]]
            permissoes = atual["permissoes"] if isinstance(atual["permissoes"], dict) else {}
            outras = {c: v for c, v in permissoes.items() if c not in CHAVES}
            _gravar(tabela, atual["id"], {**outras, **g["antes"]}, coluna)
    op.execute(f'DROP TABLE "{SCHEMA}".{ANTES}')
    _log(f"grupo {SAI} e as caixinhas do Atendimento de volta como estavam")
