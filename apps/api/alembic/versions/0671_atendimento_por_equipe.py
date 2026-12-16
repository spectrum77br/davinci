"""Atendimento por equipe: a conversão única (M-963, Prévia 167, Parte G2) — só dado

O código da M-962 dá a cada pessoa as contas das Equipes dela e, com a caixinha Zap do grupo, os
números dessas contas. Aqui entra o que falta no cadastro para a virada:

- cairo sa e thatcher (sem equipe, viam todas) ficam com as três equipes: `sales_teams`
  [101, 102, 103];
- Atendimento › Zap com Ver e Editar nos grupos Cairo SA, Chamados e devoluções e Vendas (quem vê
  o Zap hoje), e o `users.permissions` dos membros refeito pela soma dos grupos deles.

Sites fica como está e Redes sociais, em nenhum grupo. jinshi não muda (excluído em 15/12).

PARA SEM GRAVAR NADA se as duas pessoas (id, nome exato, ativas, sem ser administrador) ou os três
grupos (id e nome) não baterem, se um desses grupos não tiver a Caixa (a chave do Zap não abriria
nada: a conversão da M-959 vem antes) ou se refazer as permissões mudar outra tela de alguém. Num
banco que não tem nenhum deles (o de teste), não faz nada.

ANTES DE GRAVAR, imprime por pessoa as contas e os números do Zap que entram e saem (a lista por
pessoa de hoje × a regra da M-962) e de quem é cada número, só com o final de 4 dígitos. A lista
por pessoa (`atendimento_lojas_pessoa`) não é apagada.

DOWNGRADE: devolve as equipes das duas pessoas e a caixinha dos grupos como estavam
(`atendimento_equipe_antes_0671`) e refaz as permissões dos membros.

Revision ID: 0671_atendimento_por_equipe
Revises: 0669_fim_da_trava_de_video
Create Date: 2026-12-16
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos, sem entrada de fora
import json
import re
from collections.abc import Sequence
from uuid import UUID

import sqlalchemy as sa

from alembic import op

revision: str = "0671_atendimento_por_equipe"
down_revision: str | None = "0669_fim_da_trava_de_video"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
ANTES = "atendimento_equipe_antes_0671"

PESSOAS = {
    UUID("dc20330d-e9f6-47b7-acd8-9546e5cc5b04"): "cairo sa",
    UUID("bd4b1a26-71ab-475c-a453-869b7a466a02"): "thatcher",
}
GRUPOS = {7: "Cairo SA", 5: "Chamados e devoluções", 2: "Vendas"}
EQUIPES = [101, 102, 103]
CHAVE = "atendimento_zap"
LIGADA = {"view": True, "edit": True, "delete": False}
# Quem, até a M-962, via só os números dele e não todos (marrocos).
SO_OS_NUMEROS_DELE = UUID("8731f741-396d-4b86-9969-b4f2638d2cc6")

_NOME = "coalesce(nullif(btrim(name), ''), 'sem nome ' || left(id::text, 8))"


class NaoBateError(RuntimeError):
    """O banco não está como a M-963 espera: nada foi gravado."""


def _diz(texto: str) -> None:
    print(f"[0671] {texto}", flush=True)


def _lista(nomes) -> str:
    nomes = sorted(nomes, key=str.casefold)
    return f"{len(nomes)}: {', '.join(nomes)}" if nomes else "0"


def _travar(conn) -> None:
    conn.execute(sa.text("SET LOCAL lock_timeout = '5s'"))
    conn.execute(
        sa.text(
            f'LOCK TABLE "{SCHEMA}".users, "{SCHEMA}".acesso_grupos,'
            f' "{SCHEMA}".acesso_grupo_membros IN SHARE ROW EXCLUSIVE MODE'
        )
    )


def _grupos(conn) -> dict[int, tuple[str, dict]]:
    return {
        g.id: (g.nome, g.permissoes or {})
        for g in conn.execute(
            sa.text(f'SELECT id, nome, permissoes FROM "{SCHEMA}".acesso_grupos ORDER BY id')
        )
    }


def _conferir(conn, grupos: dict[int, tuple[str, dict]]) -> bool:
    """False = um banco sem nenhum deles (nada a fazer). Diferente do esperado = `NaoBateError`."""
    achadas = {
        p.id: p
        for p in conn.execute(
            sa.text(
                "SELECT id, name, status::text AS status, role::text AS role, sales_teams"
                f' FROM "{SCHEMA}".users WHERE id = ANY(:ids)'
            ),
            {"ids": list(PESSOAS)},
        )
    }
    if not achadas and not any(grupos.get(i, ("",))[0] == nome for i, nome in GRUPOS.items()):
        return False
    erros: list[str] = []
    for uid, nome in PESSOAS.items():
        p = achadas.get(uid)
        if p is None:
            erros.append(f"{nome}: não existe pelo id")
        elif p.name != nome or p.status != "active" or p.role == "admin":
            erros.append(f"{nome}: o nome, a situação ou o perfil mudou")
        elif p.sales_teams and sorted(p.sales_teams) != EQUIPES:
            erros.append(f"{nome}: já tem as equipes {p.sales_teams}")
    for gid, nome in GRUPOS.items():
        tem, permissoes = grupos.get(gid, (None, {}))
        if tem != nome:
            erros.append(f"grupo {gid}: esperado {nome!r}, achado {tem!r}")
        elif (permissoes.get("atendimento_caixa") or {}).get("view") is not True:
            erros.append(f"grupo {nome}: sem Atendimento › Caixa (a conversão da M-959 vem antes)")
    existem = set(
        conn.execute(
            sa.text(f'SELECT id FROM "{SCHEMA}".equipes WHERE id = ANY(:ids)'), {"ids": EQUIPES}
        ).scalars()
    )
    if existem != set(EQUIPES):
        erros.append(f"equipes {EQUIPES}: só existem {sorted(existem)}")
    if erros:
        raise NaoBateError("M-963, nada foi gravado: " + "; ".join(erros))
    return True


def _membros(conn, grupos: dict[int, dict]) -> dict[UUID, tuple[str, str, dict, dict]]:
    """{pessoa: (nome, situação, as permissões de hoje, as novas)} de quem está em um dos
    `GRUPOS`, com a soma de TODOS os grupos da pessoa (`grupos` = as matrizes como vão ficar)."""
    from app.services import acesso_grupos

    saida = {}
    for p in conn.execute(
        sa.text(
            f"SELECT u.id, {_NOME} AS nome, u.status::text AS status, u.permissions,"
            f' (SELECT array_agg(m.grupo_id) FROM "{SCHEMA}".acesso_grupo_membros m'
            "   WHERE m.user_id = u.id) AS grupos"
            f' FROM "{SCHEMA}".users u WHERE u.id IN (SELECT user_id'
            f' FROM "{SCHEMA}".acesso_grupo_membros WHERE grupo_id = ANY(:ids))'
        ),
        {"ids": list(GRUPOS)},
    ):
        novas = acesso_grupos.calcular(p.permissions, [grupos[g] for g in p.grupos])
        saida[p.id] = (p.nome, p.status, p.permissions or {}, novas)
    return saida


def _gravar_permissoes(conn, membros: dict[UUID, tuple[str, str, dict, dict]]) -> None:
    for uid, (_, _, antes, novas) in membros.items():
        if novas != antes:
            conn.execute(
                sa.text(
                    f'UPDATE "{SCHEMA}".users SET permissions = CAST(:p AS jsonb) WHERE id = :id'
                ),
                {"p": json.dumps(novas), "id": uid},
            )


def _gravar_grupo(conn, gid: int, permissoes: dict) -> None:
    conn.execute(
        sa.text(
            f'UPDATE "{SCHEMA}".acesso_grupos SET permissoes = CAST(:p AS jsonb) WHERE id = :id'
        ),
        {"p": json.dumps(permissoes), "id": gid},
    )


# ── O que muda por pessoa, no log ────────────────────────────────────────────


async def _regra_nova(conn, equipes_por_chave: dict) -> dict:
    """{chave: (as fichas, as integrações, os canais da conta, os canais do Zap)} pela regra da
    M-962 (o código de verdade), para cada conjunto de equipes."""
    from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, AsyncSession

    from app.services.atendimento import escopo, zap_linhas
    from app.services.mail_atendimento import rotear

    saida = {}
    # A mesma conexão (e transação) da migration; a sessão só lê.
    async with AsyncSession(AsyncConnection(AsyncEngine(conn.engine), conn)) as session:
        for chave, equipes in equipes_por_chave.items():
            s = await escopo.escopo_das_contas(session, equipes)
            zap = await zap_linhas.canais_das_contas(session, s)
            saida[chave] = (s.store_info_ids, s.integration_ids, s.canal_ids, zap)
        saida["integracoes"] = await rotear.integracoes_das_fichas(session)
        # O canal sem integração (o robô, a Amazon só de e-mail) é da conta de mesmo nome.
        saida["canais"] = {
            canal: conta
            for conta, canais in (await escopo._canais_sem_integracao(session)).items()
            for canal in canais
        }
    return saida


def _contas_do_numero(conn, fichas: dict, telefone: str) -> list[str]:
    """As contas ligadas ao telefone em Cadastros › Contas › Celular (a ficha e a grade)."""
    so_digitos = "regexp_replace({}, '[^0-9]', '', 'g') IN (:t, '55' || :t)"
    contas = {
        fichas[i]
        for i in conn.execute(
            sa.text(f'SELECT id FROM "{SCHEMA}".store_info WHERE {so_digitos.format("phone")}'),
            {"t": telefone},
        ).scalars()
    }
    for plataforma, apelido in conn.execute(
        sa.text(
            f'SELECT s.marketplace::text, e.apelido FROM "{SCHEMA}".cadastros c'
            f' JOIN "{SCHEMA}".cadastros_stores cs ON cs.cadastro_id = c.id'
            f' JOIN "{SCHEMA}".stores s ON s.id = cs.store_id'
            f' JOIN "{SCHEMA}".companies e ON e.id = s.company_id'
            f" WHERE c.tipo::text = 'fone' AND {so_digitos.format('c.codigo')}"
        ),
        {"t": telefone},
    ):
        rotulo = f"{plataforma} {apelido}"
        if not any(c.casefold().startswith(f"{rotulo} (".casefold()) for c in contas):
            contas.add(f"{rotulo} (pela grade)")
    return sorted(contas, key=str.casefold)


def _conferencia(conn, membros: dict[UUID, tuple[str, str, dict, dict]]) -> None:
    from sqlalchemy.util import await_only

    from app.deps.team_scope import _chave_da_conta
    from app.services.atendimento import zap_linhas

    equipes = dict(conn.execute(sa.text(f'SELECT id, nome FROM "{SCHEMA}".equipes')).all())
    cadastro = conn.execute(
        sa.text(
            "SELECT id, platform, btrim(account_name) AS account_name, sales_team, integration_id,"
            f' archived_at IS NOT NULL AS arquivada FROM "{SCHEMA}".store_info'
        )
    ).all()
    fichas = {
        f.id: f"{f.platform} {f.account_name}"
        f" ({equipes.get(f.sales_team, 'sem equipe')}{', arquivada' if f.arquivada else ''})"
        for f in cadastro
    }
    conta_da_ficha = {f.id: _chave_da_conta(f.platform, f.account_name) for f in cadastro}
    pessoas = conn.execute(
        sa.text(
            f'SELECT id, {_NOME} AS nome, sales_teams, permissions FROM "{SCHEMA}".users'
            " WHERE status::text = 'active' AND role::text <> 'admin' ORDER BY 2"
        )
    ).all()
    das_pessoas = {p.id: EQUIPES if p.id in PESSOAS else (p.sales_teams or []) for p in pessoas}
    nova = await_only(_regra_nova(conn, das_pessoas | {e: [e] for e in equipes}))
    ficha_da_integracao: dict[UUID, set[UUID]] = {}
    for f, i in [*nova["integracoes"].items(), *((f.id, f.integration_id) for f in cadastro)]:
        ficha_da_integracao.setdefault(i, set()).add(f)

    # O carrinho dos sites segue pela caixinha Sites, que não muda.
    dos_sites = set(
        conn.execute(
            sa.text(f"SELECT id FROM \"{SCHEMA}\".atendimento_canais WHERE plataforma = 'site'")
        ).scalars()
    )
    numeros: dict[UUID, str] = {}
    for n in conn.execute(
        sa.text(
            "SELECT c.id, n.display_phone_number AS tel, n.marca_id,"
            " coalesce(nullif(btrim(n.nome_na_barra), ''), n.verified_name) AS nome"
            f' FROM "{SCHEMA}".atendimento_canais c'
            f' LEFT JOIN "{SCHEMA}".atendimento_zap_numeros n ON n.canal_id = c.id'
            " WHERE c.plataforma = 'whatsapp' AND c.canal = 'zap'"
        )
    ).all():
        tel = zap_linhas.digitos(n.tel)
        nome = n.nome if n.nome and not re.search(r"\d{4}", n.nome) else "sem nome"
        numeros[n.id] = f"{nome} {tel[-4:] or '????'}"
        marca = n.marca_id is not None or any(
            zap_linhas.digitos(sac) == tel
            for sac in conn.execute(
                sa.text(f'SELECT sac_fone FROM "{SCHEMA}".marcas WHERE sac_fone IS NOT NULL')
            ).scalars()
        )
        de_quem = [nome_da for e, nome_da in sorted(equipes.items()) if n.id in nova[e][3]]
        _diz(
            f"número {numeros[n.id]}: contas {_lista(_contas_do_numero(conn, fichas, tel))}"
            f"{'; de marca' if marca else ''}; {', '.join(de_quem) or 'só administrador'}"
        )

    for p in pessoas:
        chaves = {"i": set(), "f": set(), "c": set()}
        for chave in conn.execute(
            sa.text(f'SELECT chave FROM "{SCHEMA}".atendimento_lojas_pessoa WHERE user_id = :u'),
            {"u": p.id},
        ).scalars():
            chaves[chave[0]].add(UUID(chave[2:]))
        tinha = any(chaves.values())
        zap_hoje = set(numeros) if tinha and p.id != SO_OS_NUMEROS_DELE else set(numeros)
        if not tinha or p.id == SO_OS_NUMEROS_DELE:
            zap_hoje &= chaves["c"]
        contas, integracoes, canais, zap = nova[p.id]
        permissoes = membros[p.id][3] if p.id in membros else (p.permissions or {})
        if not all(
            (permissoes.get(k) or {}).get("view") is True for k in (CHAVE, "atendimento_caixa")
        ):
            zap = set()
        if not (tinha or contas or zap):
            continue
        hoje = set(chaves["f"])
        das_contas = {nova["canais"][c] for c in chaves["c"] if c in nova["canais"]}
        for i in chaves["i"]:
            hoje |= ficha_da_integracao.get(i, set())
        hoje |= {f for f, conta in conta_da_ficha.items() if conta in das_contas}
        apagadas = len(hoje - set(fichas))
        soltas = len(chaves["i"] - set(ficha_da_integracao) - integracoes) + len(
            chaves["c"] - set(numeros) - set(nova["canais"]) - canais - dos_sites
        )
        _diz(
            f"{p.nome}: contas {len(hoje) - apagadas} → {len(contas)};"
            f" entram {_lista(fichas[f] for f in contas - hoje)};"
            f" saem {_lista(fichas[f] for f in hoje - contas if f in fichas)}"
            + f"; {apagadas} marcada(s) já sem conta no cadastro" * bool(apagadas)
            + f"; {soltas} canal(is) ou integração(ões) sem conta no cadastro saem" * bool(soltas)
        )
        _diz(
            f"{p.nome}: Zap {len(zap_hoje)} → {len(zap)};"
            f" entram {_lista(numeros[c] for c in zap - zap_hoje)};"
            f" saem {_lista(numeros[c] for c in zap_hoje - zap)}"
        )


# ── Subir e descer ───────────────────────────────────────────────────────────


def upgrade() -> None:
    from app.services import acesso_grupos

    conn = op.get_bind()
    _travar(conn)
    grupos = _grupos(conn)
    if not _conferir(conn, grupos):
        _diz("nem as pessoas nem os grupos da M-963 existem neste banco: nada a fazer")
        return
    matrizes = {i: p | ({CHAVE: LIGADA} if i in GRUPOS else {}) for i, (_, p) in grupos.items()}
    membros = _membros(conn, matrizes)
    fora = []
    for nome, _, antes, novas in membros.values():
        mudou = acesso_grupos.diferenca(antes, novas)
        fora += [
            f"{nome} {verbo} {m['tela']} ({m['acao']})"
            for verbo in ("ganha", "perde")
            for m in mudou[verbo]
            if m["tela"] != CHAVE
        ]
    if fora:
        raise NaoBateError(
            "M-963, nada foi gravado: refazer as permissões mudaria " + "; ".join(fora)
        )

    _conferencia(conn, membros)

    conn.execute(
        sa.text(
            f'CREATE TABLE "{SCHEMA}".{ANTES}'
            " (tipo text NOT NULL, ident text NOT NULL, valor jsonb, PRIMARY KEY (tipo, ident))"
        )
    )
    conn.execute(
        sa.text(
            f'COMMENT ON TABLE "{SCHEMA}".{ANTES} IS \'As equipes das pessoas e a caixinha Zap dos'
            " grupos antes da 0671 (M-963), para o downgrade.'"
        )
    )
    conn.execute(
        sa.text(
            f"INSERT INTO \"{SCHEMA}\".{ANTES} SELECT 'pessoa', id::text,"
            f" NULLIF(sales_teams, 'null'::jsonb) FROM \"{SCHEMA}\".users WHERE id = ANY(:ids)"
        ),
        {"ids": list(PESSOAS)},
    )
    conn.execute(
        sa.text(
            f"INSERT INTO \"{SCHEMA}\".{ANTES} SELECT 'grupo', id::text, permissoes -> :chave"
            f' FROM "{SCHEMA}".acesso_grupos WHERE id = ANY(:ids)'
        ),
        {"ids": list(GRUPOS), "chave": CHAVE},
    )
    conn.execute(
        sa.text(
            f'UPDATE "{SCHEMA}".users SET sales_teams = CAST(:t AS jsonb) WHERE id = ANY(:ids)'
        ),
        {"t": json.dumps(EQUIPES), "ids": list(PESSOAS)},
    )
    for gid in GRUPOS:
        _gravar_grupo(conn, gid, matrizes[gid])
    _gravar_permissoes(conn, membros)
    _diz(f"cairo sa e thatcher com as equipes {EQUIPES}")
    _diz(
        f"Atendimento › Zap (Ver e Editar) nos grupos {', '.join(GRUPOS.values())}; ativos: "
        + _lista(nome for nome, status, _, _ in membros.values() if status == "active")
    )


def downgrade() -> None:
    conn = op.get_bind()
    _travar(conn)
    if conn.scalar(sa.text("SELECT to_regclass(:t)"), {"t": f'"{SCHEMA}".{ANTES}'}) is None:
        _diz("volta: nada foi gravado na subida")
        return
    conn.execute(
        sa.text(
            f'UPDATE "{SCHEMA}".users u SET sales_teams = a.valor FROM "{SCHEMA}".{ANTES} a'
            " WHERE a.tipo = 'pessoa' AND a.ident = u.id::text"
        )
    )
    grupos = {i: p for i, (_, p) in _grupos(conn).items()}
    for ident, valor in conn.execute(
        sa.text(f"SELECT ident, valor FROM \"{SCHEMA}\".{ANTES} WHERE tipo = 'grupo'")
    ).all():
        if (gid := int(ident)) not in grupos:
            continue
        sem = {k: v for k, v in grupos[gid].items() if k != CHAVE}
        grupos[gid] = sem | ({CHAVE: valor} if valor is not None else {})
        _gravar_grupo(conn, gid, grupos[gid])
    _gravar_permissoes(conn, _membros(conn, grupos))
    conn.execute(sa.text(f'DROP TABLE "{SCHEMA}".{ANTES}'))
    _diz("volta: as equipes de cairo sa e thatcher e a caixinha Zap dos grupos como estavam")
