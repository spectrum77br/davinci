"""As permissões por grupo (Cadastros › Usuários grupos, 08/12/2026).

Pedido do Marco (08/12/2026): as permissões saem das caixinhas por pessoa e passam a ser de
grupos; a pessoa entra em um ou mais e abre o que a SOMA deles libera (a tela que um grupo libera
continua liberada mesmo que outro grupo da pessoa não a tenha). Administrador segue com tudo.

Como fica gravado: `users.permissions` continua sendo o que cada rota confere
(deps/auth.require_permission) e vira o RESULTADO da soma dos grupos da pessoa. Ela só é
regravada quando um administrador troca os grupos da pessoa ou muda um grupo em que ela está:
- quem nunca entrou em grupo fica com o que já tinha (nada muda para ninguém na publicação);
- tirar a pessoa de todos os grupos é uma decisão do administrador: as telas de grupo dela se
  apagam (a tela avisa o que ela perde antes de gravar);
- o que não é tela de grupo dentro de `users.permissions` nunca é mexido: as duas do e-mail
  (`FORA_DOS_GRUPOS`: quem liga é Atendimento › E-mail › Administração, por pessoa) e as chaves
  soltas (`controle_estoque_see_all`, `controle_estoque_pedidos_todas_tags` e as antigas).

As colunas das tabelas (09/12/2026): o grupo também diz quais colunas as pessoas dele veem
(services/acesso_colunas); o resultado por pessoa (`users.colunas_grupo`) é regravado nos mesmos
momentos que `users.permissions`.

As lojas e as tags de estoque continuam por pessoa (a decisão de 08/12/2026): o grupo diz O QUE a
pessoa abre; a pessoa, DE QUAIS lojas e tags.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from app.models import AcessoGrupo, AcessoGrupoMembro, User
from app.schemas.permissions import RESOURCES
from app.services import acesso_colunas
from app.services.quem_fez import nome_do_usuario

ACOES: tuple[str, ...] = ("view", "edit", "delete")
# Telas que não entram em grupo: quem liga é Atendimento › E-mail › Administração, por pessoa
# (services/mail_atendimento/usuarios).
FORA_DOS_GRUPOS: tuple[str, ...] = ("atendimento_email_leitura", "atendimento_email_operacao")
TELAS: tuple[str, ...] = tuple(r for r in RESOURCES if r not in FORA_DOS_GRUPOS)


def _uma(p: Any) -> dict[str, bool]:
    """Uma tela com a cascata de sempre: excluir liga editar e ver; editar liga ver."""
    p = p if isinstance(p, Mapping) else {}
    excluir = p.get("delete") is True
    editar = excluir or p.get("edit") is True
    ver = editar or p.get("view") is True
    return {"view": ver, "edit": editar, "delete": excluir}


def desconhecidas(permissoes: Any) -> list[str]:
    """As chaves que não são tela nenhuma (a rota recusa o grupo que as trouxer)."""
    if not isinstance(permissoes, Mapping):
        return []
    return sorted(str(k) for k in permissoes if k not in RESOURCES)


def limpar(permissoes: Any) -> dict[str, dict[str, bool]]:
    """As telas de um grupo como ficam gravadas: só as de grupo que ele liga, com a cascata."""
    if not isinstance(permissoes, Mapping):
        return {}
    saida: dict[str, dict[str, bool]] = {}
    for tela in TELAS:
        p = _uma(permissoes.get(tela))
        if p["view"]:
            saida[tela] = p
    return saida


def soma(matrizes: Iterable[Any]) -> dict[str, dict[str, bool]]:
    """Todas as telas de grupo, cada uma ligada se ALGUM dos grupos a liga."""
    saida = {t: {"view": False, "edit": False, "delete": False} for t in TELAS}
    for m in matrizes:
        for tela, p in limpar(m).items():
            for acao in ACOES:
                saida[tela][acao] = saida[tela][acao] or p[acao]
    return saida


def calcular(atual: Any, matrizes: Iterable[Any]) -> dict:
    """O `users.permissions` novo da pessoa: as telas de grupo viram a soma dos grupos; o resto
    (as duas do e-mail e as chaves soltas) fica como estava."""
    novo = dict(atual) if isinstance(atual, Mapping) else {}
    novo.update(soma(matrizes))
    return novo


def diferenca(antes: Any, depois: Any) -> dict[str, list[dict[str, str]]]:
    """O que a pessoa ganha e perde, tela por tela (só as de grupo), para a tela avisar."""
    antes = antes if isinstance(antes, Mapping) else {}
    depois = depois if isinstance(depois, Mapping) else {}
    ganha: list[dict[str, str]] = []
    perde: list[dict[str, str]] = []
    for tela in TELAS:
        a, d = _uma(antes.get(tela)), _uma(depois.get(tela))
        for acao in ACOES:
            if d[acao] and not a[acao]:
                ganha.append({"tela": tela, "acao": acao})
            elif a[acao] and not d[acao]:
                perde.append({"tela": tela, "acao": acao})
    return {"ganha": ganha, "perde": perde}


def telas_ligadas(permissoes: Any) -> int:
    """Quantas telas de grupo a matriz libera (para o "15 telas" da lista)."""
    return len(limpar(permissoes))


async def grupos_das_pessoas(
    session: AsyncSession, user_ids: Iterable[UUID]
) -> dict[UUID, list[AcessoGrupo]]:
    """pessoa → os grupos dela, em A–Z."""
    ids = list(user_ids)
    saida: dict[UUID, list[AcessoGrupo]] = {i: [] for i in ids}
    if not ids:
        return saida
    linhas = await session.execute(
        select(AcessoGrupoMembro.user_id, AcessoGrupo)
        .join(AcessoGrupo, AcessoGrupo.id == AcessoGrupoMembro.grupo_id)
        .where(AcessoGrupoMembro.user_id.in_(ids))
        .order_by(func.lower(AcessoGrupo.nome), AcessoGrupo.id)
    )
    for user_id, grupo in linhas.all():
        saida[user_id].append(grupo)
    return saida


async def pessoas_dos_grupos(
    session: AsyncSession, grupo_ids: Iterable[int]
) -> dict[int, list[User]]:
    """grupo → as pessoas dele, em A–Z pelo nome (ou e-mail)."""
    ids = list(grupo_ids)
    saida: dict[int, list[User]] = {i: [] for i in ids}
    if not ids:
        return saida
    linhas = await session.execute(
        select(AcessoGrupoMembro.grupo_id, User)
        .join(User, User.id == AcessoGrupoMembro.user_id)
        .where(AcessoGrupoMembro.grupo_id.in_(ids))
        .order_by(func.lower(func.coalesce(User.name, User.email)), User.id)
    )
    for grupo_id, pessoa in linhas.all():
        saida[grupo_id].append(pessoa)
    return saida


def _gravar(pessoa: User, novo: dict) -> None:
    pessoa.permissions = novo
    # JSONB: sem isto o SQLAlchemy pode não ver a troca (ver routers/users.patch_permissions).
    flag_modified(pessoa, "permissions")


def _gravar_colunas(pessoa: User, pares: Iterable[tuple[Any, Any]]) -> None:
    """As colunas fechadas para a pessoa pelos (telas, colunas) dos grupos dela (09/12/2026)."""
    novo = acesso_colunas.resultado(pares)
    if novo != pessoa.colunas_grupo:
        pessoa.colunas_grupo = novo
        flag_modified(pessoa, "colunas_grupo")


async def trocar_grupos(
    session: AsyncSession, pessoa: User, grupos: list[AcessoGrupo], *, gravar: bool
) -> dict[str, Any]:
    """Põe a pessoa exatamente nestes grupos e regrava as permissões dela como a soma deles.

    Devolve o que ela ganha e perde; com `gravar=False`, só isso (nada muda). Não faz commit."""
    novo = calcular(pessoa.permissions, [g.permissoes for g in grupos])
    mudou = diferenca(pessoa.permissions, novo)
    if gravar:
        atuais = (
            (
                await session.execute(
                    select(AcessoGrupoMembro).where(AcessoGrupoMembro.user_id == pessoa.id)
                )
            )
            .scalars()
            .all()
        )
        querem = {g.id for g in grupos}
        tem = {m.grupo_id for m in atuais}
        for m in atuais:
            if m.grupo_id not in querem:
                await session.delete(m)
        for gid in sorted(querem - tem):
            session.add(AcessoGrupoMembro(grupo_id=gid, user_id=pessoa.id))
        _gravar(pessoa, novo)
        _gravar_colunas(pessoa, [(g.permissoes, g.colunas) for g in grupos])
    return {**mudou, "permissions": novo}


async def mudancas_do_grupo(
    session: AsyncSession, grupo: AcessoGrupo, permissoes: Any, *, gravar: bool
) -> list[dict[str, Any]]:
    """O que muda para cada pessoa do grupo se as telas dele passarem a ser `permissoes`.

    Cada pessoa é recalculada com TODOS os grupos dela (este com as telas novas). Com
    `gravar=True`, regrava as permissões de quem mudou. Não mexe no grupo nem faz commit."""
    novas = limpar(permissoes)
    pessoas = (await pessoas_dos_grupos(session, [grupo.id]))[grupo.id]
    dos_outros = await grupos_das_pessoas(session, [p.id for p in pessoas])
    saida: list[dict[str, Any]] = []
    for pessoa in pessoas:
        matrizes = [novas if g.id == grupo.id else g.permissoes for g in dos_outros[pessoa.id]]
        novo = calcular(pessoa.permissions, matrizes)
        mudou = diferenca(pessoa.permissions, novo)
        if mudou["ganha"] or mudou["perde"]:
            saida.append({"id": str(pessoa.id), "nome": nome_do_usuario(pessoa), **mudou})
            if gravar:
                _gravar(pessoa, novo)
    return saida


async def regravar_colunas_do_grupo(
    session: AsyncSession, grupo: AcessoGrupo, permissoes: Any, colunas: Any
) -> None:
    """As colunas fechadas de cada pessoa do grupo, com ele passando a ter estas telas e estas
    colunas (os outros grupos dela como estão). Não mexe no grupo nem faz commit."""
    pessoas = (await pessoas_dos_grupos(session, [grupo.id]))[grupo.id]
    dos_outros = await grupos_das_pessoas(session, [p.id for p in pessoas])
    for pessoa in pessoas:
        _gravar_colunas(
            pessoa,
            [
                (permissoes, colunas) if g.id == grupo.id else (g.permissoes, g.colunas)
                for g in dos_outros[pessoa.id]
            ],
        )
