"""Cadastros › Envios Threema (tarefa 16): a tela de cada envio do Threema
— quem recebe, se está ligado, do que depende, o último envio — e as rotas
dos robôs do Mac.

Prefixo `/api/threema` (e não `/api/cadastros/...`: `/api/cadastros/{id}`
capturaria o caminho). Tudo é só de admin, menos:

* `GET /envios/{chave}/quem-recebe`: só os NOMES de quem recebe (sem ID), com
  a porta que o catálogo declara para cada envio (`EnvioDef.leitura`): a
  mesma do botão Informar daquele painel ou a permissão de ver o painel. É o
  atalho dos painéis de origem (`/quem-recebe/regras`: o mesmo, por regra de
  status, para a Mensagem Threema das regras da Logística, item 1);
* `/agent/*`: os robôs do Mac, com o token de agente (`X-Agent-Token`, o
  mesmo do executor de NF). Leem a lista de cada envio do Mac e gravam no
  registro o que mandaram.

Envio do servidor ainda não migrado (o catálogo diz quais; as fatias F1 a
F4 migram aos poucos): quem recebe é a configuração antiga, que a tela mostra
com o lugar onde ela é editada hoje.
A edição (C7, só admin) vale só para o envio que lê o Cadastro — o do
servidor migrado e o do Mac; o do servidor não migrado responde 422
`envio_nao_migrado` (editar aqui não mudaria nada). Grupos, contatos
externos, o envio de teste e o botão de emergência também são só de admin.

M-558 (07/12/2026, pedido do dono; a peça comum da M-550, services/excluir_varios): excluir vários
de uma vez em Grupos e em Contatos externos — POST /grupos/excluir-varios e
/contatos/excluir-varios, só admin (como o DELETE). Cada id passa pela MESMA exclusão do DELETE de
um só (`edicao.apagar_grupo` / `edicao.apagar_contato`): o que está em uso é recusado com a mesma
frase do 409 de hoje e segue lá; o que não existe mais, com a do 404. Cada um sai inteiro ou não
sai (os outros seguem); até 1.000 de uma vez. Com `so_conferir`, só lê: o detalhe de cada um para a
janela é o texto da coluna Uso de hoje ("usado em 4 envios" ou "não está em nenhum envio"; no
contato, as listas ou "—"), da mesma consulta da tela (`tela.pessoas`). O Histórico fica como o do
DELETE: o gatilho registra cada grupo/contato que sai pela pessoa (nada a mais). O DELETE de um
só continua.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_active_user, require_admin
from app.models import ThreemaContato, ThreemaGrupo, User, UserRole
from app.routers.nf import _require_nf_agent_token
from app.schemas.threema_envios import (
    ContatoIn,
    ContatoPatchIn,
    EmergenciaIn,
    EnvioPatchIn,
    GrupoIn,
    GrupoPatchIn,
    RefIn,
    RegistrosRoboIn,
    RegraIn,
)
from app.services import logistica_status_juntar, threema
from app.services import threema_envios_edicao as edicao
from app.services import threema_envios_tela as tela
from app.services.excluir_varios import LoteIn, id_uuid, responder_lote
from app.services.quem_fez import nome_do_usuario
from app.services.threema_catalogo import CATALOGO

router = APIRouter(prefix="/api/threema", tags=["threema"])

Sessao = Annotated[AsyncSession, Depends(get_session)]
Admin = Annotated[User, Depends(require_admin)]


def _erro(e: tela.TelaError) -> HTTPException:
    return HTTPException(e.status, detail=e.detail())


# --- robôs do Mac (token de agente) --------------------------------------------------


@router.get("/agent/destinatarios", dependencies=[Depends(_require_nf_agent_token)])
async def agent_destinatarios(
    session: Sessao,
    onde_roda: Annotated[str, Query(pattern="^mac$")] = "mac",
) -> dict:
    """`{gerado_em, usar_legado, envios: {chave: {ativo, ids, fonte}}}` dos
    envios do Mac. `fonte: "vazio"` = o Mac usa a reserva do .env dele."""
    return await tela.destinatarios_robo(session, onde_roda)


@router.post("/agent/registros", dependencies=[Depends(_require_nf_agent_token)])
async def agent_registros(body: RegistrosRoboIn, session: Sessao) -> dict:
    """Grava no registro o que o Mac mandou (até 200 itens, um por
    destinatário). Chave desconhecida fica com `envio_chave` vazio e volta em
    `chaves_desconhecidas`. Contrato para o Mac (C13): `erro` de preferência é
    um código curto (`http_404`); se vier texto livre, todo ID do Threema nele e
    no `titulo` é gravado mascarado."""
    resposta = await tela.gravar_registros_robo(session, body.itens)
    await session.commit()
    return resposta


# --- leitura de admin ---------------------------------------------------------------


@router.get("/envios")
async def listar_envios(
    session: Sessao,
    _admin: Admin,
    painel: Annotated[str | None, Query(max_length=40)] = None,
    onde_roda: Annotated[str | None, Query(pattern="^(servidor|mac|externo)$")] = None,
    situacao: Annotated[str | None, Query(max_length=20)] = None,
    busca: Annotated[str | None, Query(max_length=100)] = None,
    pessoa: UUID | None = None,
) -> dict:
    """O catálogo inteiro com quem recebe (nomes), situação e faixas, filtrado
    por painel, onde roda, situação, busca e pessoa (`?pessoa=` = só os envios
    em que ela está). `contagem` é do catálogo inteiro."""
    chaves = None
    uso = None
    if pessoa is not None:
        try:
            uso = await tela.envios_da_pessoa(session, pessoa)
        except tela.TelaError as e:
            raise _erro(e) from e
        chaves = {x["chave"] for x in uso["envios"]}
    corpo = await tela.listar(
        session,
        painel=painel,
        onde_roda=onde_roda,
        situacao=situacao if situacao in tela.SITUACOES else None,
        busca=busca,
        chaves=chaves,
    )
    corpo["pessoa"] = uso["usuario"] if uso is not None else None
    return corpo


@router.get("/pessoas")
async def listar_pessoas(session: Sessao, _admin: Admin) -> dict:
    """Usuários ativos (com ou sem Threema), grupos e contatos externos."""
    return await tela.pessoas(session)


@router.get("/pessoas/{user_id}/envios")
async def envios_da_pessoa(user_id: UUID, session: Sessao, _admin: Admin) -> dict:
    """Em quais envios a pessoa está e em quais é a única (o aviso de
    Usuários antes de suspender, excluir ou apagar o Threema)."""
    try:
        return await tela.envios_da_pessoa(session, user_id)
    except tela.TelaError as e:
        raise _erro(e) from e


async def _porta_leitura(user: User, chave: str) -> None:
    """A porta do quem-recebe leve: a declarada no catálogo."""
    from app.routers.informar import _exige_acesso

    d = CATALOGO.get(chave)
    if d is None:
        raise HTTPException(404, detail={"code": "envio_desconhecido"})
    if user.role == UserRole.ADMIN:
        return
    tipo, _, alvo = d.leitura.partition(":")
    if tipo == "informar" and alvo:
        _exige_acesso(user, alvo)
        return
    if tipo == "perm" and alvo:
        recurso, _, acao = alvo.partition(":")
        if (user.permissions or {}).get(recurso, {}).get(acao or "view", False):
            return
    raise HTTPException(status.HTTP_403_FORBIDDEN, detail={"code": "admin_only"})


@router.get("/envios/{chave}/quem-recebe")
async def quem_recebe(
    chave: str,
    session: Sessao,
    user: Annotated[User, Depends(require_active_user)],
) -> dict:
    """Só os nomes de quem recebe o envio (sem ID) e se ele usa a
    configuração antiga. Porta: a do catálogo (`EnvioDef.leitura`)."""
    await _porta_leitura(user, chave)
    try:
        return await tela.quem_recebe_leve(session, chave)
    except tela.TelaError as e:
        raise _erro(e) from e


@router.get("/envios/{chave}/quem-recebe/regras")
async def quem_recebe_regras(
    chave: str,
    session: Sessao,
    user: Annotated[User, Depends(require_active_user)],
) -> dict:
    """Item 1 (F4/C11): só os nomes de quem recebe a Mensagem Threema de cada
    regra de status (a lista própria da regra ou a padrão), sem ID — as
    etiquetas da aba Status da Logística. Porta: a do catálogo."""
    await _porta_leitura(user, chave)
    try:
        return await tela.quem_recebe_regras(session, chave)
    except tela.TelaError as e:
        raise _erro(e) from e


@router.get("/envios/{chave}/registros")
async def registros_do_envio(
    chave: str,
    session: Sessao,
    _admin: Admin,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    antes: datetime | None = None,
) -> dict:
    """Os últimos lotes do envio (mais novo primeiro). `antes` pagina."""
    try:
        return await tela.registros(session, chave, limit=limit, antes=antes)
    except tela.TelaError as e:
        raise _erro(e) from e


@router.get("/envios/{chave}")
async def detalhe_envio(chave: str, session: Sessao, _admin: Admin) -> dict:
    """Um envio com as linhas do Cadastro, o "Antes" (a configuração antiga)
    e, no item 1, as regras de status com Mensagem ou 👤."""
    try:
        return await tela.detalhe(session, chave)
    except tela.TelaError as e:
        raise _erro(e) from e


# --- edição de admin (C7) -----------------------------------------------------------


def _autor(user: User) -> str:
    return nome_do_usuario(user)[:120]


def _refs(itens: list[RefIn] | None) -> list[edicao.RefIn] | None:
    if itens is None:
        return None
    return [edicao.RefIn(tipo=r.tipo, id=r.id) for r in itens]


@router.patch("/envios/{chave}")
async def editar_envio(chave: str, body: EnvioPatchIn, session: Sessao, admin: Admin) -> dict:
    """Liga/desliga, observação, quem recebe e o re-aviso (robôs da
    Ouvidoria). Só envio que lê o Cadastro: o do servidor migrado e o do Mac
    (o do servidor não migrado: 422 `envio_nao_migrado`)."""
    enviados = body.model_fields_set
    try:
        avisos = await edicao.editar_envio(
            session,
            chave,
            autor=_autor(admin),
            ativo=body.ativo if "ativo" in enviados else None,
            observacao=body.observacao,
            mudar_observacao="observacao" in enviados,
            destinatarios=_refs(body.destinatarios) if "destinatarios" in enviados else None,
            reaviso_horas=body.reaviso_horas if "reaviso_horas" in enviados else None,
        )
    except tela.TelaError as e:
        await session.rollback()
        raise _erro(e) from e
    await session.commit()
    corpo = await tela.detalhe(session, chave)
    corpo["avisos_da_edicao"] = avisos
    return corpo


@router.put("/envios/{chave}/regras/{status_id}")
async def editar_regra(
    chave: str, status_id: UUID, body: RegraIn, session: Sessao, admin: Admin
) -> dict:
    """Lista própria de uma regra de status (item 1)."""
    try:
        await edicao.editar_regra(
            session, chave, status_id, autor=_autor(admin), destinatarios=_refs(body.destinatarios)
        )
    except tela.TelaError as e:
        await session.rollback()
        raise _erro(e) from e
    await _juntar_regra(session, status_id, admin)
    await session.commit()
    return await tela.detalhe(session, chave)


@router.delete("/envios/{chave}/regras/{status_id}")
async def regra_volta_ao_padrao(chave: str, status_id: UUID, session: Sessao, admin: Admin) -> dict:
    """A regra volta a usar a lista padrão do envio."""
    try:
        await edicao.editar_regra(
            session, chave, status_id, autor=_autor(admin), destinatarios=None
        )
    except tela.TelaError as e:
        await session.rollback()
        raise _erro(e) from e
    await _juntar_regra(session, status_id, admin)
    await session.commit()
    return await tela.detalhe(session, chave)


async def _juntar_regra(session: AsyncSession, status_id: UUID, admin: User) -> None:
    """M-793: quem recebe a Mensagem Threema conta nas ações da regra da aba
    Status — se a regra ficou igual a outra, as duas viram uma (a mais antiga
    fica, com as Situações das duas; o log `logistica_status_juntada` guarda a
    que saiu). Na mesma transação da edição."""
    await session.flush()
    await logistica_status_juntar.juntar_iguais(
        session, status_id, usuario=str(admin.id), origem="envios_threema"
    )


@router.post("/envios/{chave}/teste")
async def testar_envio(chave: str, session: Sessao, admin: Admin) -> dict:
    """Manda "[TESTE] <nome>" para quem recebe agora, pelo remetente do
    envio (mesmo desligado). Fica no registro com origem `teste`. Só para
    envio do servidor que já lê o Cadastro (422 `teste_nao_migrado`)."""
    try:
        return await edicao.testar(session, chave, autor=_autor(admin))
    except tela.TelaError as e:
        raise _erro(e) from e
    except threema.ThreemaConfigError as e:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            detail={
                "code": "threema_config",
                "message": f"O remetente deste envio não está pronto no servidor ({e}).",
            },
        ) from e
    except Exception as e:  # noqa: BLE001 — erro de rede do Threema vira frase
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            detail={
                "code": "threema_falhou",
                "message": f"O Threema não respondeu ({type(e).__name__}). Tente de novo.",
            },
        ) from e


@router.post("/emergencia")
async def emergencia(body: EmergenciaIn, session: Sessao, admin: Admin) -> dict:
    """Liga/desliga a emergência: TODOS os envios voltam à configuração
    antiga no próximo envio, sem recriar container."""
    estado = await edicao.definir_emergencia(
        session, usar_legado=body.usar_legado, autor=_autor(admin)
    )
    await session.commit()
    return estado


@router.get("/grupos")
async def listar_grupos(session: Sessao, _admin: Admin) -> list[dict]:
    return (await tela.pessoas(session))["grupos"]


@router.post("/grupos", status_code=201)
async def criar_grupo(body: GrupoIn, session: Sessao, _admin: Admin) -> dict:
    try:
        g = await edicao.criar_grupo(
            session, nome=body.nome, descricao=body.descricao, membros=_refs(body.membros) or []
        )
    except tela.TelaError as e:
        await session.rollback()
        raise _erro(e) from e
    await session.commit()
    return edicao.grupo_out(g)


@router.patch("/grupos/{grupo_id}")
async def editar_grupo(grupo_id: UUID, body: GrupoPatchIn, session: Sessao, _admin: Admin) -> dict:
    enviados = body.model_fields_set
    try:
        g = await edicao.editar_grupo(
            session,
            grupo_id,
            nome=body.nome if "nome" in enviados else None,
            descricao=body.descricao,
            mudar_descricao="descricao" in enviados,
            membros=_refs(body.membros) if "membros" in enviados else None,
        )
    except tela.TelaError as e:
        await session.rollback()
        raise _erro(e) from e
    await session.commit()
    return edicao.grupo_out(g)


@router.delete("/grupos/{grupo_id}", status_code=204)
async def apagar_grupo(grupo_id: UUID, session: Sessao, _admin: Admin) -> None:
    """Grupo em uso por algum envio: 409 com a lista dos envios."""
    try:
        await edicao.apagar_grupo(session, grupo_id)
    except tela.TelaError as e:
        await session.rollback()
        raise _erro(e) from e
    await session.commit()


@router.get("/contatos")
async def listar_contatos(session: Sessao, _admin: Admin) -> list[dict]:
    return (await tela.pessoas(session))["contatos"]


@router.post("/contatos", status_code=201)
async def criar_contato(body: ContatoIn, session: Sessao, _admin: Admin) -> dict:
    """ID que já é de alguém de Usuários: 409 "já é de Fulano"."""
    try:
        c = await edicao.criar_contato(
            session, threema_id=body.threema_id, nome=body.nome, observacao=body.observacao
        )
    except tela.TelaError as e:
        await session.rollback()
        raise _erro(e) from e
    await session.commit()
    return edicao.contato_out(c)


@router.patch("/contatos/{contato_id}")
async def editar_contato(
    contato_id: UUID, body: ContatoPatchIn, session: Sessao, _admin: Admin
) -> dict:
    enviados = body.model_fields_set
    try:
        c = await edicao.editar_contato(
            session,
            contato_id,
            nome=body.nome if "nome" in enviados else None,
            threema_id=body.threema_id if "threema_id" in enviados else None,
            ativo=body.ativo if "ativo" in enviados else None,
            observacao=body.observacao,
            mudar_observacao="observacao" in enviados,
        )
    except tela.TelaError as e:
        await session.rollback()
        raise _erro(e) from e
    await session.commit()
    return edicao.contato_out(c)


@router.delete("/contatos/{contato_id}", status_code=204)
async def apagar_contato(contato_id: UUID, session: Sessao, _admin: Admin) -> None:
    """Contato em uso (num envio ou grupo): 409 com onde ele está."""
    try:
        await edicao.apagar_contato(session, contato_id)
    except tela.TelaError as e:
        await session.rollback()
        raise _erro(e) from e
    await session.commit()


# --- excluir vários (M-558) ---------------------------------------------------------

# O texto da coluna Uso de hoje (components/EnviosThreemaGrupos.vue `usadoEm` e a coluna Uso de
# EnviosThreemaContatos.vue): o detalhe de cada um na janela "Excluir selecionados".
USO_GRUPO_LIVRE = "não está em nenhum envio"
USO_CONTATO_LIVRE = "—"
# As frases do 404 do DELETE de hoje (services/threema_envios_edicao).
GRUPO_INEXISTENTE = tela.TelaError(404, "grupo_inexistente", "Esse grupo não existe mais.")
CONTATO_INEXISTENTE = tela.TelaError(404, "contato_inexistente", "Esse contato não existe mais.")


def uso_grupo_texto(usado_em: list[dict]) -> str:
    """O texto do Uso do grupo: "usado em 4 envios" (os envios distintos, como a coluna Uso) ou
    "não está em nenhum envio"."""
    n = len({u.get("chave") for u in usado_em})
    if not n:
        return USO_GRUPO_LIVRE
    return f"usado em {n} {'envio' if n == 1 else 'envios'}"


def uso_contato_texto(usado_em: list[dict]) -> str:
    """As listas em que o contato está (o Cadastro e a configuração antiga), como a coluna Uso,
    ou "—"."""
    return ", ".join(u["nome"] for u in usado_em) if usado_em else USO_CONTATO_LIVRE


async def _nomes_por_id(
    session: AsyncSession, modelo: type[ThreemaGrupo] | type[ThreemaContato], ids: list[str]
) -> dict[str, str]:
    """O nome de cada id que existe (a recusa mostra o nome, não o id)."""
    validos: dict[UUID, str] = {}
    for id_ in ids:
        try:
            validos[UUID(id_)] = id_
        except (ValueError, TypeError, AttributeError):
            continue
    if not validos:
        return {}
    linhas = (
        await session.execute(select(modelo.id, modelo.nome).where(modelo.id.in_(validos)))
    ).all()
    return {validos[i]: nome for i, nome in linhas}


def _conferir_uso(
    session: AsyncSession,
    chave: str,
    inexistente: tela.TelaError,
    texto: Callable[[list[dict]], str],
) -> Callable[[str], Awaitable[str]]:
    """O "só conferir": o texto do Uso de cada id, da MESMA consulta da lista da tela
    (`tela.pessoas`, lida uma vez por pedido). Só lê."""
    usos: dict[str, list[dict]] | None = None

    async def conferir_um(id_: str) -> str:
        nonlocal usos
        chave_id = str(id_uuid(id_))
        if usos is None:
            usos = {x["id"]: x["usado_em"] for x in (await tela.pessoas(session))[chave]}
        if chave_id not in usos:
            raise _erro(inexistente)
        return texto(usos[chave_id])

    return conferir_um


@router.post("/grupos/excluir-varios")
async def excluir_varios_grupos(body: LoteIn, session: Sessao, _admin: Admin) -> dict:
    """M-558: excluir os grupos marcados (até 1.000), cada um pelo DELETE de hoje (em uso: a
    frase do 409; já saiu: a do 404). Com `so_conferir`, só o Uso de cada um (nada sai)."""

    async def fazer_um(id_: str) -> None:
        try:
            await edicao.apagar_grupo(session, id_uuid(id_))
        except tela.TelaError as e:
            raise _erro(e) from e

    return await responder_lote(
        body,
        fazer_um=fazer_um,
        conferir_um=_conferir_uso(session, "grupos", GRUPO_INEXISTENTE, uso_grupo_texto),
        sessao=session,
        nomes=lambda ids: _nomes_por_id(session, ThreemaGrupo, ids),
    )


@router.post("/contatos/excluir-varios")
async def excluir_varios_contatos(body: LoteIn, session: Sessao, _admin: Admin) -> dict:
    """M-558: excluir os contatos externos marcados (até 1.000), cada um pelo DELETE de hoje (em
    uso no Cadastro ou na configuração antiga: a frase do 409; já saiu: a do 404). Com
    `so_conferir`, só o Uso de cada um (as listas ou "—"; nada sai)."""

    async def fazer_um(id_: str) -> None:
        try:
            await edicao.apagar_contato(session, id_uuid(id_))
        except tela.TelaError as e:
            raise _erro(e) from e

    return await responder_lote(
        body,
        fazer_um=fazer_um,
        conferir_um=_conferir_uso(session, "contatos", CONTATO_INEXISTENTE, uso_contato_texto),
        sessao=session,
        nomes=lambda ids: _nomes_por_id(session, ThreemaContato, ids),
    )
