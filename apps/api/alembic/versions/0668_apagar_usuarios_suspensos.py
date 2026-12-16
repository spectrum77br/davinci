"""apaga de vez os 4 usuários suspensos: africa, cairo e os 2 sem nome — só dado

Eduardo, 15/12/2026 (M-944, Prévia 165 U1): "Apagar de vez". Só estes 4 ids, uma vez. O Desabilitar
da tela continua só suspendendo (routers/users.py): nada se apaga por lá.

CADA UM À PARTE, pelo id e nunca pelo nome. Só sai quem:
1. ainda é ele: papel `user`, status `suspended`, não é usuário do sistema (`system:`) e o nome é o
   esperado (africa, cairo, vazio nos 2 sem nome). Se o id sumiu, só avisa; qualquer outra
   diferença, a pessoa fica;
2. não é segurado por nada. Lê no próprio banco (pg_constraint) TODA chave para `users.id` e conta
   as linhas de cada pessoa. Segura: linha em chave RESTRICT, NO ACTION ou SET DEFAULT, e linha em
   chave CASCADE de tabela fora de `LEVA_JUNTO` (apagar a pessoa apagaria esse dado). Chave SET
   NULL não segura: a linha fica, sem o id (o nome copiado no Histórico e nas mensagens continua).
Quem é segurado FICA como está ("NÃO APAGOU: precisa da equipe", com o que segura) e os outros
seguem: a migration não levanta erro por causa de uma pessoa.

Quem sai, num SAVEPOINT só dele: sai da lista de leitores das caixas de e-mail, sai de `users` e
vira uma alteração do Histórico ("Sistema"); um erro do banco volta só a pessoa dele. Um evento
junta os que saíram. O gatilho do Histórico não grava aqui (a transação não é marcada, de propósito:
a rodada do alembic é uma transação só), por isso a alteração é gravada à mão.

NÃO liga `davinci.garantia_expurgo` nem mexe em garantia, imobilizado, tarefa ou e-mail para soltar
ninguém.

DOWNGRADE: não volta; só imprime.

Revision ID: 0668_apagar_usuarios_suspensos
Revises: 0662_equipes_comissao
Create Date: 2026-12-15
"""

# ruff: noqa: S608 — SQL montado só com o schema fixo e com nomes lidos do pg_constraint (entre
# aspas), sem entrada de fora
import json
from collections.abc import Sequence
from uuid import UUID, uuid4

import sqlalchemy as sa
from sqlalchemy.exc import DBAPIError

from alembic import op

revision: str = "0668_apagar_usuarios_suspensos"
down_revision: str | None = "0662_equipes_comissao"  # na junção: 0667_nome_para_entrar
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

# (id, nome esperado sem maiúscula nem espaço nas pontas; vazio = sem nome).
PESSOAS: tuple[tuple[str, str], ...] = (
    ("7ec91f06-5ffe-4cb2-877e-c12ca0681c02", "africa"),
    ("9f89ffdb-9bf0-4062-8845-742f3ad603e1", "cairo"),
    ("ee8a880e-e621-4dc6-93a3-a3fcc7bdcb64", ""),
    ("7e72b4c5-3260-416a-8bce-744a9acab774", ""),
)

# As únicas tabelas em que a linha da pessoa pode sair junto com ela (chave CASCADE): são dela, e
# não do negócio. Linha em qualquer outra tabela CASCADE segura a pessoa.
LEVA_JUNTO: frozenset[str] = frozenset(
    {
        "historico_acesso",
        "acesso_grupo_membros",
        "alerts",
        "alerta_leituras",
        "atendimento_lojas_pessoa",
        "claude_conectores",
        "oauth_states",
        "mail_drafts",
        "mail_leitor_pastas",
        "organizar_previas",
        "pricing_push_idempotency",
        "sistema_mudanca_aprovador",
        "sistema_mudanca_auto_aprovacao",
        "threema_grupo_membro",
        "threema_envio_destinatario",
        "user_settings",
        "background_jobs",
    }
)
REGRAS = {
    "a": "NO ACTION",
    "r": "RESTRICT",
    "c": "CASCADE",
    "n": "SET NULL",
    "d": "SET DEFAULT",
}


def _quem(id_: str, nome: str) -> str:
    """O nome no log do deploy: nunca o e-mail."""
    return nome or f"sem nome ({id_[:8]})"


def _conferir(conn: sa.Connection, id_: str, nome: str) -> tuple[sa.Row | None, str | None]:
    """A linha trancada (ninguém passa a apontar para ela enquanto isso) e o porquê de ficar."""
    u = conn.execute(
        sa.text(
            "SELECT id, open_id, name, email, role::text AS papel, status::text AS status,"
            f' commercial_team, sales_teams FROM "{SCHEMA}".users'
            " WHERE id = CAST(:id AS uuid) FOR UPDATE"
        ),
        {"id": id_},
    ).first()
    if u is None:
        return None, "já não existe"
    if u.papel != "user":
        return u, f"o papel é {u.papel}"
    if u.status != "suspended":
        return u, f"o status é {u.status}"
    if (u.open_id or "").startswith("system:"):
        return u, "é usuário do sistema"
    if (u.name or "").strip().lower() != nome:
        return u, "o nome não é o esperado"
    return u, None


def _chaves(conn: sa.Connection) -> list[sa.Row]:
    """Toda chave estrangeira para `users.id`: tabela, coluna e a regra do ON DELETE. A tabela
    partida em meses entra uma vez (a de cima)."""
    return list(
        conn.execute(
            sa.text(
                "SELECT t.relname AS tabela, a.attname AS coluna, c.confdeltype::text AS regra,"
                " quote_ident(n.nspname) || '.' || quote_ident(t.relname) AS onde,"
                " quote_ident(a.attname) AS col"
                " FROM pg_constraint c"
                " JOIN pg_class t ON t.oid = c.conrelid"
                " JOIN pg_namespace n ON n.oid = t.relnamespace"
                " CROSS JOIN LATERAL unnest(c.conkey, c.confkey) AS k(de, para)"
                " JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = k.de"
                " JOIN pg_attribute d ON d.attrelid = c.confrelid AND d.attnum = k.para"
                " WHERE c.contype = 'f' AND c.conparentid = 0 AND d.attname = 'id'"
                " AND c.confrelid = to_regclass(:users) ORDER BY 1, 2"
            ),
            {"users": f'"{SCHEMA}".users'},
        )
    )


def _contar(
    conn: sa.Connection, chaves: list[sa.Row], ids: list[str]
) -> dict[str, list[tuple[sa.Row, int]]]:
    """id → [(chave, linhas)], só onde há linha."""
    achados: dict[str, list[tuple[sa.Row, int]]] = {i: [] for i in ids}
    for ch in chaves:
        linhas = conn.execute(
            sa.text(
                f"SELECT {ch.col}::text AS id, count(*) AS n FROM {ch.onde}"
                f" WHERE {ch.col} = ANY(CAST(:ids AS uuid[])) GROUP BY 1"
            ),
            {"ids": ids},
        )
        for linha in linhas:
            achados[linha.id].append((ch, linha.n))
    return achados


def _segura(ch: sa.Row) -> bool:
    return ch.regra in ("a", "r", "d") or (ch.regra == "c" and ch.tabela not in LEVA_JUNTO)


def _apagar(conn: sa.Connection, u: sa.Row, req_id: UUID) -> None:
    conn.execute(
        sa.text(
            f'UPDATE "{SCHEMA}".mail_mailbox_settings SET leitores = coalesce(('
            "SELECT jsonb_agg(e.valor ORDER BY e.i)"
            " FROM jsonb_array_elements(leitores) WITH ORDINALITY AS e(valor, i)"
            " WHERE e.valor <> to_jsonb(CAST(:id AS text))), '[]'::jsonb)"
            " WHERE leitores @> jsonb_build_array(CAST(:id AS text))"
        ),
        {"id": str(u.id)},
    )
    n = conn.execute(
        sa.text(
            f'DELETE FROM "{SCHEMA}".users'
            " WHERE id = :id AND role::text = 'user' AND status::text = 'suspended'"
        ),
        {"id": u.id},
    ).rowcount
    if n != 1:
        raise RuntimeError(f"{n} linha(s) apagada(s), esperava 1")
    rotulo = (u.name or "").strip() or u.email
    antes = {
        "name": u.name,
        "email": u.email,
        "role": u.papel,
        "status": u.status,
        "commercial_team": u.commercial_team,
        "sales_teams": u.sales_teams,
    }
    conn.execute(
        sa.text(
            f'INSERT INTO "{SCHEMA}".historico_alteracao'
            " (req_id, ator_id, tabela, operacao, registro_id, rotulo, item, antes)"
            " VALUES (:req, :ator, 'users', 'D', :registro, :rotulo, :rotulo,"
            " CAST(:antes AS jsonb))"
        ),
        {
            "req": req_id,
            "ator": UUID(int=0),  # o "Sistema" do Histórico (app/historico/sistema.py)
            "registro": str(u.id),
            "rotulo": rotulo,
            # Como o gatilho: o campo vazio não vai.
            "antes": json.dumps({k: v for k, v in antes.items() if v is not None}),
        },
    )


def _evento(conn: sa.Connection, req_id: UUID, rotulos: list[str]) -> None:
    conn.execute(
        sa.text(
            f'INSERT INTO "{SCHEMA}".historico_evento'
            " (req_id, ator_id, ator_nome, via, metodo, rota, caminho, tela, acao, status,"
            " n_alteracoes, itens_texto)"
            " VALUES (:req, NULL, 'Sistema', 'sistema', 'DELETE', '/api/users', '/api/users',"
            " 'Cadastros › Usuários', 'apagou de vez os usuários suspensos', 200, :n, :itens)"
        ),
        {"req": req_id, "n": len(rotulos), "itens": " | ".join(rotulos)},
    )


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '30s'")
    conn = op.get_bind()
    quem = {id_: _quem(id_, nome) for id_, nome in PESSOAS}
    ficam: list[str] = []
    candidatos: dict[str, sa.Row] = {}
    for id_, nome in PESSOAS:
        u, motivo = _conferir(conn, id_, nome)
        if motivo is None:
            candidatos[id_] = u
        elif u is None:
            print(f"[0668] {quem[id_]}: {motivo}")
        else:
            ficam.append(f"{quem[id_]} ({motivo})")
            print(f"[0668] {quem[id_]} NÃO APAGOU: precisa da equipe — {motivo}")

    achados = _contar(conn, _chaves(conn), list(candidatos)) if candidatos else {}
    req_id = uuid4()
    rotulos: list[str] = []
    sairam: list[str] = []
    for id_, u in candidatos.items():
        for ch, n in achados[id_]:
            print(f"[0668] {quem[id_]}: {ch.tabela}.{ch.coluna} ({REGRAS[ch.regra]}): {n}")
        presos = [f"{ch.tabela}.{ch.coluna} ({n})" for ch, n in achados[id_] if _segura(ch)]
        if presos:
            ficam.append(f"{quem[id_]} ({', '.join(presos)})")
            print(
                f"[0668] {quem[id_]} NÃO APAGOU: precisa da equipe — segurado por"
                f" {', '.join(presos)}"
            )
            continue
        try:
            with conn.begin_nested():
                _apagar(conn, u, req_id)
        except (DBAPIError, RuntimeError) as e:
            motivo = str(getattr(e, "orig", None) or e).splitlines()[0][:200]
            ficam.append(f"{quem[id_]} (erro)")
            print(f"[0668] {quem[id_]} NÃO APAGOU: precisa da equipe — {motivo}")
            continue
        sairam.append(quem[id_])
        rotulos.append((u.name or "").strip() or u.email)
        zerou = [f"{ch.tabela}.{ch.coluna} ({n})" for ch, n in achados[id_] if ch.regra == "n"]
        levou = [f"{ch.tabela} ({n})" for ch, n in achados[id_] if ch.regra == "c"]
        print(
            f"[0668] {quem[id_]} apagado; ficou sem o id: {', '.join(zerou) or 'nada'};"
            f" saiu junto: {', '.join(levou) or 'nada'}"
        )
    if rotulos:
        _evento(conn, req_id, rotulos)
    print(
        f"[0668] saíram: {', '.join(sairam) or 'ninguém'}; ficaram: {'; '.join(ficam) or 'ninguém'}"
    )


def downgrade() -> None:
    print("[0668] volta: quem foi apagado não volta (o de antes está em Sistema › Histórico)")
