"""Apagar o usuário do banco (M-976, 16/12/2026).

Pedido do dono: "excluir os usuários inativos, quando excluir o usuário, exclua do banco de dados do
DaVinci". A lixeira de Cadastros › Usuários (POST /api/users/excluir-varios) e o DELETE
/api/users/{id} APAGAM a pessoa; antes, para cada uma, o servidor confere e RECUSA com o motivo, sem
apagar nada:

- o próprio usuário, administrador (o último administrador inclusive), o usuário do sistema
  (`system:`) e o gerente do OpenBot (`gerente:`);
- quem tem linha numa tabela que SEGURA a pessoa. As chaves para `users.id` são lidas no próprio
  banco (pg_constraint, como a migration 0670), não de uma lista fixa:
  - RESTRICT ou sem ON DELETE (o Postgres não deixaria apagar): tarefas, garantias, Imobilizado,
    caixa de e-mail e fila de saída. Todas as linhas, não só os itens ativos;
  - CASCADE de dado do negócio (sumiria junto): produtos, contas, integrações, anúncios, Tabela de
    Preços, auditorias, sincronizações… Tudo que é CASCADE e não está em `LEVA_JUNTO`.

O que é só da pessoa vai junto (`LEVA_JUNTO`: grupos, preferências, trava da senha, acessos ao
Histórico, conector do Claude, rascunhos e pastas do e-mail, Threema, alertas, aprovador de
mudanças, prévias do Organizar, lojas do Atendimento e, desde a M-991 de 17/12/2026, as marcas de
conferido que não contam na Conferência: as da tela antiga Controle de Estoque nas seções Pedidos e
Envios e as desmarcadas). A marca de Conferido da seção Estoque (aba Operação › Estoque ›
Movimentação e a tela antiga), que a Conferência por armazém e o Financeiro contam, continua
segurando a pessoa (`SEGURA_SO`); chave SET NULL vira NULL; o Histórico
continua com o `ator_nome`. Ela também sai dos leitores das caixas de e-mail (uma lista em JSON,
sem chave). Depois de apagada, o nome fica livre. O id, as chaves (e-mail, open_id) e o nome vão
para `usuarios_excluidos` (0678): o ERP e o DaVinci mostram o nome de quem lançou pela chave
guardada, e sem isso viraria "—".

A linha 'D' de `users` no Histórico (a única com o nome de quem saiu) é garantida: no lote, as
linhas de quem saiu antes podem gastar o teto do gatilho (200 por pedido), e ela é gravada à mão
quando falta (revisão da junção, 16/12/2026).

Diferença da 0670: lá `background_jobs`, `oauth_states` e `pricing_push_idempotency` iam junto; aqui
SEGURAM, como pede o texto da M-976 (estão na lista do negócio). E `stock_checks` (M-991): lá segura
inteira; aqui só a marca que a Conferência conta.
"""

# ruff: noqa: S608 — SQL montado só com nomes lidos do pg_constraint (entre aspas, quote_ident)
from __future__ import annotations

import json
from dataclasses import dataclass
from uuid import UUID

import structlog
from fastapi import HTTPException, status
from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import HistoricoAlteracao, MailMailboxSettings, User, UserRole
from app.models.user import LOGIN_DE_GERENTE, UsuarioExcluido

logger = structlog.get_logger()

# As tabelas CASCADE em que a linha da pessoa sai junto com ela: são dela, não do negócio.
LEVA_JUNTO: frozenset[str] = frozenset(
    {
        "acesso_grupo_membros",
        "alerta_leituras",
        "alerts",
        "atendimento_lojas_pessoa",
        "claude_conectores",
        "historico_acesso",
        "mail_drafts",
        "mail_leitor_pastas",
        "organizar_previas",
        "senha_travas",
        "sistema_mudanca_aprovador",
        # Não está no texto do Harry: é a regra de auto-aprovação pedida pela pessoa (dela).
        "sistema_mudanca_auto_aprovacao",
        # M-991: a marca de conferido da tela antiga Controle de Estoque é da pessoa (dono,
        # 17/12/2026: apagar junto). Só a que a Conferência conta segura (SEGURA_SO).
        "stock_checks",
        "threema_envio_destinatario",
        "threema_grupo_membro",
        "user_settings",
    }
)


# M-991: de uma tabela que vai junto, as linhas que ainda seguram a pessoa (condição SQL fixa, sem
# nada vindo de fora). A marca de Conferido da seção Estoque é a que a Conferência por armazém e o
# Financeiro contam (services/estoque_movimentacao._conferidos e conferencia_base): apagá-la mudaria
# os pedidos conferidos e o "a pagar" dos dias passados.
SEGURA_SO: dict[str, str] = {"stock_checks": "section = 'estoque' AND conferido"}


@dataclass(frozen=True)
class Grupo:
    """Como o motivo conta as linhas de uma ou mais tabelas: `frase` com {n} e o substantivo;
    `distinto` = tabela → a coluna que identifica a coisa (a garantia em 3 tabelas conta 1)."""

    frase: str
    singular: str
    plural: str
    distinto: dict[str, str] | None = None
    negocio: bool = False


GRUPOS: dict[str, Grupo] = {
    "tarefas": Grupo("responde por {n}", "tarefa", "tarefas"),
    "garantia": Grupo(
        "aparece em {n}",
        "garantia",
        "garantias",
        {"garantias": "id", "garantia_atendimentos": "garantia_id", "garantia_log": "garantia_id"},
    ),
    "imobilizado": Grupo(
        "aparece em {n} do Imobilizado",
        "item",
        "itens",
        {"imobilizado": "id", "imobilizado_historico": "imobilizado_id"},
    ),
    "mail_mailboxes": Grupo("é dono de {n}", "caixa de e-mail", "caixas de e-mail"),
    "mail_outbox": Grupo("tem {n} na fila de saída", "e-mail", "e-mails"),
    # O que é do negócio: "tem em nome dele: 12 produtos, 1 conta".
    "products": Grupo("{n}", "produto", "produtos", negocio=True),
    "store_info": Grupo("{n}", "conta", "contas", negocio=True),
    "integrations": Grupo("{n}", "integração", "integrações", negocio=True),
    "listings": Grupo("{n}", "anúncio", "anúncios", negocio=True),
    "listing_requests": Grupo("{n}", "pedido de anúncio", "pedidos de anúncio", negocio=True),
    "product_links": Grupo("{n}", "vínculo de produto", "vínculos de produto", negocio=True),
    "pricing_accounts": Grupo(
        "{n}", "conta da Tabela de Preços", "contas da Tabela de Preços", negocio=True
    ),
    "pricing_products": Grupo(
        "{n}", "produto da Tabela de Preços", "produtos da Tabela de Preços", negocio=True
    ),
    "pricing_overrides": Grupo("{n}", "ajuste de preço", "ajustes de preço", negocio=True),
    "pricing_push_idempotency": Grupo("{n}", "envio de preço", "envios de preço", negocio=True),
    "segments": Grupo("{n}", "segmento", "segmentos", negocio=True),
    # M-991: só as marcas de SEGURA_SO (as outras vão junto).
    "stock_checks": Grupo(
        "{n}", "conferência de estoque", "conferências de estoque", negocio=True
    ),
    "auditoria": Grupo("{n}", "registro de auditoria", "registros de auditoria", negocio=True),
    "sync_logs": Grupo(
        "{n}", "registro de sincronização", "registros de sincronização", negocio=True
    ),
    "background_jobs": Grupo(
        "{n}", "tarefa em segundo plano", "tarefas em segundo plano", negocio=True
    ),
    "oauth_states": Grupo(
        "{n}", "autorização em andamento", "autorizações em andamento", negocio=True
    ),
}
# A tabela → o grupo dela (sem entrada: o grupo é a própria tabela).
GRUPO_DA_TABELA: dict[str, str] = {
    "garantias": "garantia",
    "garantia_atendimentos": "garantia",
    "garantia_log": "garantia",
    "imobilizado": "imobilizado",
    "imobilizado_historico": "imobilizado",
    "audit_dismissed_skus": "auditoria",
    "audit_findings": "auditoria",
    "audit_runs": "auditoria",
    "audit_uploads": "auditoria",
}

MSG_PROPRIO = "É o seu usuário: não dá para excluir o próprio."
MSG_NAO_ENCONTRADO = "Usuário não encontrado (já saiu da lista?)."
MSG_ADMIN = "É administrador: não sai."
MSG_SISTEMA = "É usuário do sistema: não sai."
MSG_GERENTE = "É um gerente do OpenBot (a IA): não sai por aqui."
MSG_MUDOU = "Ganhou dados novos agora há pouco: confira de novo."
MSG_SEM_0678 = "Falta rodar a atualização do banco (0678): tente de novo daqui a pouco."
PODE = "pode excluir"


def _n(n: int, singular: str, plural: str) -> str:
    return f"{n} {singular if n == 1 else plural}"


def _recusa(code: str, mensagem: str, http: int = status.HTTP_409_CONFLICT) -> HTTPException:
    return HTTPException(http, detail={"code": code, "mensagem": mensagem})


@dataclass(frozen=True)
class Chave:
    tabela: str
    onde: str  # "schema"."tabela", já entre aspas
    col: str  # a coluna, já entre aspas
    regra: str  # a (NO ACTION), r (RESTRICT), c (CASCADE), n (SET NULL), d (SET DEFAULT)


async def chaves(session: AsyncSession) -> list[Chave]:
    """Toda chave estrangeira para `users.id`. A tabela partida em meses entra uma vez (a de
    cima)."""
    tabela = User.__table__
    linhas = await session.execute(
        text(
            "SELECT t.relname AS tabela, c.confdeltype::text AS regra,"
            " quote_ident(n.nspname) || '.' || quote_ident(t.relname) AS onde,"
            " quote_ident(a.attname) AS col"
            " FROM pg_constraint c"
            " JOIN pg_class t ON t.oid = c.conrelid"
            " JOIN pg_namespace n ON n.oid = t.relnamespace"
            " CROSS JOIN LATERAL unnest(c.conkey, c.confkey) AS k(de, para)"
            " JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = k.de"
            " JOIN pg_attribute d ON d.attrelid = c.confrelid AND d.attnum = k.para"
            " WHERE c.contype = 'f' AND c.conparentid = 0 AND d.attname = 'id'"
            " AND c.confrelid = to_regclass(:users) ORDER BY 1, 4"
        ),
        {"users": f'"{tabela.schema}".{tabela.name}' if tabela.schema else tabela.name},
    )
    return [Chave(x.tabela, x.onde, x.col, x.regra) for x in linhas]


def segura(ch: Chave) -> bool:
    """A linha nesta chave segura a pessoa? RESTRICT, NO ACTION e SET DEFAULT sim; CASCADE só fora
    de `LEVA_JUNTO`; SET NULL não."""
    return ch.regra in ("a", "r", "d") or (ch.regra == "c" and ch.tabela not in LEVA_JUNTO)


async def _contar_grupo(
    session: AsyncSession, grupo: Grupo, tabelas: dict[str, list[Chave]], user_id: UUID
) -> int:
    partes = []
    for nome, cs in tabelas.items():
        onde = cs[0].onde
        cond = " OR ".join(f"{c.col} = :id" for c in cs)
        if nome in SEGURA_SO:
            cond = f"({cond}) AND {SEGURA_SO[nome]}"
        if grupo.distinto and nome in grupo.distinto:
            partes.append(f'SELECT "{grupo.distinto[nome]}"::text AS x FROM {onde} WHERE {cond}')
        else:
            # tableoid: a tabela partida em meses repete o ctid entre as partes.
            partes.append(f"SELECT tableoid::text || ctid::text AS x FROM {onde} WHERE {cond}")
    sql = f"SELECT count(DISTINCT x) FROM ({' UNION ALL '.join(partes)}) s"
    return int((await session.execute(text(sql), {"id": user_id})).scalar_one())


async def o_que_segura(session: AsyncSession, user_id: UUID) -> str | None:
    """O motivo de a pessoa ficar ("Responde por 3 tarefas; tem em nome dele: 12 produtos."), ou
    None se nada segura. Só lê."""
    por_grupo: dict[str, dict[str, list[Chave]]] = {}
    for ch in await chaves(session):
        if segura(ch) or ch.tabela in SEGURA_SO:
            g = GRUPO_DA_TABELA.get(ch.tabela, ch.tabela)
            por_grupo.setdefault(g, {}).setdefault(ch.tabela, []).append(ch)
    partes: list[str] = []
    negocio: list[str] = []
    # Os conhecidos na ordem de GRUPOS; os outros (tabela nova), pelo nome.
    ordem = [g for g in GRUPOS if g in por_grupo] + sorted(set(por_grupo) - set(GRUPOS))
    for g in ordem:
        grupo = GRUPOS.get(g) or Grupo("{n}", f"linha em {g}", f"linhas em {g}", negocio=True)
        n = await _contar_grupo(session, grupo, por_grupo[g], user_id)
        if not n:
            continue
        texto = grupo.frase.format(n=_n(n, grupo.singular, grupo.plural))
        (negocio if grupo.negocio else partes).append(texto)
    if negocio:
        partes.append("tem em nome dele: " + ", ".join(negocio))
    if not partes:
        return None
    motivo = "; ".join(partes)
    return motivo[0].upper() + motivo[1:] + "."


async def conferir(session: AsyncSession, admin_id: UUID, u: User | None) -> None:
    """Levanta a recusa (409/404, com a frase) se a pessoa não pode sair. Só lê."""
    if u is None:
        raise _recusa("user_not_found", MSG_NAO_ENCONTRADO, status.HTTP_404_NOT_FOUND)
    if u.id == admin_id:
        raise _recusa("cannot_delete_self", MSG_PROPRIO)
    open_id = u.open_id or ""
    if open_id.startswith("system:"):
        raise _recusa("usuario_do_sistema", MSG_SISTEMA)
    if open_id.startswith(LOGIN_DE_GERENTE):
        raise _recusa("gerente_openbot", MSG_GERENTE)
    if u.role == UserRole.ADMIN:
        raise _recusa("administrador", MSG_ADMIN)
    if motivo := await o_que_segura(session, u.id):
        raise _recusa("tem_dados", motivo)


async def previa(session: AsyncSession, admin_id: UUID, user_id: UUID) -> str:
    """O "pode excluir", ou a recusa (como `conferir`). Só lê."""
    u = await session.get(User, user_id)
    await conferir(session, admin_id, u)
    return PODE


async def apagar(session: AsyncSession, admin_id: UUID, user_id: UUID) -> str:
    """Confere de novo com a linha da pessoa trancada (ninguém passa a apontar para ela enquanto
    isso) e apaga. Devolve o nome (para o log). Não faz commit."""
    u = (
        await session.execute(
            select(User)
            .where(User.id == user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    await conferir(session, admin_id, u)
    nome = (u.name or "").strip() or "—"
    # Sai dos leitores das caixas de e-mail (JSON, sem chave estrangeira).
    await session.execute(
        text(
            f"UPDATE {_tabela(MailMailboxSettings)} SET leitores = coalesce(("
            "SELECT jsonb_agg(e.valor ORDER BY e.i)"
            " FROM jsonb_array_elements(leitores) WITH ORDINALITY AS e(valor, i)"
            " WHERE e.valor <> to_jsonb(CAST(:id AS text))), '[]'::jsonb)"
            " WHERE leitores @> jsonb_build_array(CAST(:id AS text))"
        ),
        {"id": str(user_id)},
    )
    if not await _tem_tabela(session, UsuarioExcluido):
        # O código novo subiu antes da 0678: sem onde guardar o nome, ninguém sai.
        raise _recusa("falta_migracao", MSG_SEM_0678)
    try:
        async with session.begin_nested():
            await session.execute(
                text(
                    f"INSERT INTO {_tabela(UsuarioExcluido)} (id, open_id, email, nome)"
                    " VALUES (:id, :open_id, :email, :nome) ON CONFLICT (id) DO NOTHING"
                ),
                {"id": u.id, "open_id": u.open_id, "email": u.email, "nome": u.name},
            )
            await session.execute(
                delete(User)
                .where(User.id == user_id)
                .execution_options(synchronize_session=False)
            )
    except IntegrityError as e:
        # Alguém gravou uma linha que segura a pessoa entre a conferência e o DELETE.
        logger.warning("usuario_nao_apagado", user_id=str(user_id), erro=str(e.orig)[:200])
        raise _recusa("tem_dados", MSG_MUDOU) from None
    await _garantir_linha_do_historico(session, u)
    session.expunge(u)
    return nome


async def _garantir_linha_do_historico(session: AsyncSession, u: User) -> None:
    """A linha 'D' de `users` deste pedido, com o nome. O gatilho do Histórico detalha até
    `TETO_POR_PEDIDO` linhas por pedido (historico/sql.py) e o lote apaga todos no MESMO pedido: as
    linhas de quem saiu antes (as que viram NULL, as que vão junto) gastam o teto e a 'D' da pessoa
    seguinte não é gravada. Aí vai à mão, como a 0670 fez. Pedido sem a marca do Histórico (robô,
    teste sem login): nada."""
    req, ator = (
        await session.execute(
            text(
                "SELECT current_setting('davinci.req', true),"
                " current_setting('davinci.ator', true)"
            )
        )
    ).one()
    try:
        req_id, ator_id = UUID(req or ""), UUID(ator or "")
    except ValueError:
        return
    ja = await session.scalar(
        select(HistoricoAlteracao.id)
        .where(
            HistoricoAlteracao.req_id == req_id,
            HistoricoAlteracao.tabela == "users",
            HistoricoAlteracao.operacao == "D",
            HistoricoAlteracao.registro_id == str(u.id),
        )
        .limit(1)
    )
    if ja is not None:
        return
    # Como o gatilho (historico/sql._ROTULO): o rótulo de `users` é o nome; nunca o e-mail (M-953).
    rotulo = (u.name or "").strip()[:200] or None
    antes = {
        "name": u.name,
        "email": u.email,
        "role": u.role.value if u.role else None,
        "status": u.status.value if u.status else None,
    }
    await session.execute(
        text(
            f"INSERT INTO {_tabela(HistoricoAlteracao)}"
            " (req_id, ator_id, tabela, operacao, registro_id, rotulo, antes, app)"
            " VALUES (:req, :ator, 'users', 'D', :registro, :rotulo,"
            " CAST(:antes AS jsonb), current_setting('application_name', true))"
        ),
        {
            "req": req_id,
            "ator": ator_id,
            "registro": str(u.id),
            "rotulo": rotulo,
            # Como o gatilho: o campo vazio não vai.
            "antes": json.dumps({k: v for k, v in antes.items() if v is not None}),
        },
    )


def _tabela(model: type) -> str:
    t = model.__table__
    return f'"{t.schema}"."{t.name}"' if t.schema else f'"{t.name}"'


async def _tem_tabela(session: AsyncSession, model: type) -> bool:
    return await session.scalar(text("SELECT to_regclass(:t)"), {"t": _tabela(model)}) is not None
