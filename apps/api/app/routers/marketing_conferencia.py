"""Marketing › Conferência — relatório semanal por loja (Shopee 06/10/2026; ML e Amazon 07/10).

Doc para a equipe: docs/conferencia-shopee.md. A regra mora em
services/conferencia_shopee (fila, cálculo, arquivos, aviso no Threema); aqui
só as portas.

Executor do Mac (X-Agent-Token = `marketing_agent_token`, o mesmo do robô de
horários da Shopee; vazio = fechado):
  POST /agent/lease                         uma loja por vez (ou job null)
  POST /agent/coletas/{id}/resultado        status + números (até 3 MB; forma
                                            do ColetaDados v1 conferida → 422)

Tela (Marketing ver/editar):
  GET  /resumo?plataforma=&modo=&centros=   os 4 últimos períodos fechados, por
                                            centro de custo (M-426)
  GET  /execucoes?plataforma=               as últimas rodadas da plataforma
  POST /execucoes?plataforma=               "Gerar agora" (editar)
  GET  /atualizar                           coletando? e fim da última pronta
  POST /atualizar                           uma plataforma ou Geral (editar)
  GET  /execucoes/{id}                      rodada + coletas + relatório
  POST /execucoes/{id}/recalcular           refaz o relatório (editar)
  POST /execucoes/{id}/cancelar             para a rodada (editar)
  GET  /execucoes/{id}/arquivo/{fmt}        xlsx | csv | md | json | html
  GET  /execucoes/{id}/excel/link?t=…       o Excel do Threema, SEM login
  GET  /contas?plataforma=&sem_cadastro= · PUT /contas/{id}
                                            a lista de lojas (PUT: editar)
  POST /contas                              põe na conferência a conta da aba
                                            Contas sem cadastro aqui (editar)
  GET  /contas/integracoes?plataforma=      integrações do DaVinci para ligar
                                            uma conta do ML/Amazon

A lista (M-423, 04/12/2026) = as contas com tabela na aba Contas da Tabela de
Preços (contas_tabela.py); na Shopee fica também a conta que não casou com
Contas, porque o robô do Mac segue coletando todas.

`plataforma` = shopee (padrão) | ml | amazon | tiktok. As três últimas são do
SERVIDOR (services/conferencia_shopee/servidor.py): "Gerar agora" cria a
rodada e enfileira o job no worker. O executor do Mac (/agent/*) só recebe
coleta da Shopee.

As rotas /agent/* vêm antes de qualquer rota com {id}. Montado no main.py só
com `enable_marketing`, como o resto do Marketing.

M-1000 (Prévia 179, 17/12/2026): a tela olha a cerca dos centros de custo da pessoa
(centro_custo_acesso.da_pessoa; administrador, NULL e todos os centros = sem cerca): o Resumo só
com os centros dela; as contas, o placar, as coletas e o relatório das rodadas só com as contas
cuja tabela em Contas é de um centro dela; gravar conta de fora, 403 (services/conferencia_shopee/
cerca.py). O link do Excel do Threema (sem login) continua inteiro.
"""

import json
import logging
import re
import secrets
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field, ValidationError, field_validator
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session, is_unique_violation
from app.deps.auth import require_permission
from app.models import (
    ConferenciaShopeeColeta,
    ConferenciaShopeeConta,
    ConferenciaShopeeExecucao,
    Integration,
    StoreInfo,
    User,
)
from app.services import centro_custo_acesso
from app.services.conferencia_shopee import (
    atualizar,
    calculo,
    cerca,
    classificacao,
    fila,
    periodos,
    plataformas,
    resumo,
    saida,
    servidor,
    threema_aviso,
)
from app.services.conferencia_shopee.contas_lidas import Situacao, situacao_das_contas
from app.services.conferencia_shopee.contas_tabela import ContaTabela, contas_com_tabela
from app.services.conferencia_shopee.dados import ColetaDadosV1, ConfereDados, limpar_dias
from app.services.conferencia_shopee.observacao import observacao_da_conta
from app.services.departamento import departamento_do_centro
from app.services.quem_fez import nome_do_usuario

# Reexportado: o modelo do ColetaDados morava aqui até 07/10/2026.
__all__ = ["ColetaDadosV1", "router"]

logger = structlog.get_logger()

router = APIRouter(prefix="/api/marketing/conferencia-shopee", tags=["marketing-conferencia"])
_ver = require_permission("marketing", "view")
_editar = require_permission("marketing", "edit")

# Corpo do resultado: ~1 MB numa loja grande (centenas de itens × 4 semanas);
# acima disto é engano do executor, e ele manda só o status.
MAX_CORPO = 3 * 1024 * 1024

_STATUS_HTTP = {
    "conferencia_em_andamento": 409,
    "conferencia_sem_contas": 409,
    "conferencia_sem_leitura": 409,
    "conferencia_nao_pronta": 409,
    "conferencia_nao_coletando": 409,
    "coleta_ja_concluida": 409,
    "coleta_nao_encontrada": 404,
    "tipo_invalido": 422,
    "origem_invalida": 422,
    "plataforma_invalida": 422,
    "status_invalido": 422,
}

Plataforma = Literal["shopee", "ml", "amazon", "tiktok"]

_ARQUIVOS: dict[str, tuple[str, str]] = {
    # fmt → (extensão, media type)
    "xlsx": ("xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    "csv": ("csv", "text/csv; charset=utf-8"),
    "md": ("md", "text/markdown; charset=utf-8"),
    "json": ("json", "application/json"),
    "html": ("html", "text/html; charset=utf-8"),
}


def _agora() -> datetime:
    return datetime.now(UTC)


def _http(e: fila.FilaError) -> HTTPException:
    return HTTPException(_STATUS_HTTP.get(e.code, 400), detail={"code": e.code})


# ─── executor do Mac ──────────────────────────────────────────────────


async def _require_agent_token(
    x_agent_token: Annotated[str | None, Header(alias="X-Agent-Token")] = None,
) -> None:
    esperado = get_settings().marketing_agent_token
    # Em bytes (como no adspower_agent): com um caractere não-ASCII no
    # cabeçalho, compare_digest de dois textos levanta TypeError e a resposta
    # vira 500 em vez de 401.
    if (
        not esperado
        or not x_agent_token
        or not secrets.compare_digest(
            x_agent_token.encode("utf-8", "surrogateescape"), esperado.encode("utf-8")
        )
    ):
        raise HTTPException(401, detail={"code": "agent_unauthorized"})


class LeaseIn(BaseModel):
    # O nome é cortado em 100 no serviço: nome comprido não pode travar o executor.
    agente: str = "executor"
    # M-434: o robô sabe ler por dia (o de antes de 04/12/2026 não manda).
    por_dia: bool = False


# ColetaDados versao 1 (contrato §4; apps/executor/src/conferencia_util.ts): a
# forma conferida mora em services/conferencia_shopee/dados.py (o job do
# servidor usa a mesma régua).


class ResultadoIn(BaseModel):
    status: Literal[
        "ok",
        "parcial",
        "deslogada",
        "perfil_em_uso",
        "aguardando_afiliados",
        "sem_automacao",
        "bloqueada",
        "interrompida",
        "erro",
    ]
    erro: str | None = None
    dados: dict[str, Any] | None = None


async def _fechar_e_avisar(session: AsyncSession, execucao_id: UUID, agora: datetime) -> bool:
    """Fecha a execução se não sobrou loja na fila e manda o aviso (o mesmo do
    job do servidor: servidor.fechar_e_avisar)."""
    return await servidor.fechar_e_avisar(session, execucao_id, agora)


@router.post("/agent/lease")
async def agent_lease(
    body: LeaseIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    _tok: Annotated[None, Depends(_require_agent_token)],
) -> dict:
    """Uma loja para o executor coletar agora; `{"job": null}` = nada (sem
    rodada coletando, lojas adiadas para depois, ou passou do corte)."""
    agora = _agora()
    s = get_settings()
    job, esgotadas = await fila.lease(
        session,
        body.agente,
        agora,
        login_auto=s.conferencia_shopee_login_auto,
        le_dias=body.por_dia and s.conferencia_shopee_diaria,
    )
    await session.commit()
    # Loja encerrada por "muitas tentativas" pode ter sido a última da rodada.
    for execucao_id in esgotadas:
        await _fechar_e_avisar(session, execucao_id, agora)
    return {"job": job}


async def _corpo_limitado(request: Request) -> bytes:
    """O corpo cru, recusando acima de MAX_CORPO SEM ler tudo (Content-Length
    primeiro; sem ele ou mentindo, conta o que chega)."""
    tamanho = request.headers.get("content-length")
    if tamanho and tamanho.isdigit() and int(tamanho) > MAX_CORPO:
        raise HTTPException(413, detail={"code": "conferencia_payload_grande"})
    partes: list[bytes] = []
    lido = 0
    async for parte in request.stream():
        lido += len(parte)
        if lido > MAX_CORPO:
            raise HTTPException(413, detail={"code": "conferencia_payload_grande"})
        partes.append(parte)
    return b"".join(partes)


@router.post("/agent/coletas/{coleta_id}/resultado")
async def agent_resultado(
    coleta_id: UUID,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    _tok: Annotated[None, Depends(_require_agent_token)],
) -> dict:
    """O executor devolve uma loja. `perfil_em_uso`/`aguardando_afiliados`
    voltam para a fila em 10 min; o resto encerra a loja e, se era a última,
    fecha o relatório e avisa no Threema na mesma chamada."""
    bruto = await _corpo_limitado(request)
    try:
        body = ResultadoIn.model_validate(json.loads(bruto or b"null"))
        if body.dados is not None:
            # M-36 item 6 (24/11/2026): o dia a dia de afiliados/Ads é conferido
            # à parte — torto sai sozinho, a loja continua (dados.limpar_dias).
            body.dados = limpar_dias(body.dados)
            ConfereDados.model_validate({"dados": body.dados})
    except (ValueError, RecursionError, ValidationError) as e:
        erros = (
            e.errors(include_url=False, include_input=False, include_context=False)
            if isinstance(e, ValidationError)
            else None
        )
        raise HTTPException(
            422, detail={"code": "conferencia_payload_invalido", "erros": erros}
        ) from e
    agora = _agora()
    try:
        coleta = await fila.registrar_resultado(
            session, coleta_id, body.status, body.erro, body.dados, agora
        )
    except fila.FilaError as e:
        raise _http(e) from e
    await session.commit()
    # Lido antes de fechar: um rollback lá expira o objeto.
    resposta = {
        "ok": True,
        "status": coleta.status,
        "reagendada": coleta.status == "pendente",
        "disponivel_apos": coleta.disponivel_apos if coleta.status == "pendente" else None,
        "execucao_pronta": False,
    }
    if coleta.status not in fila.NA_FILA:
        resposta["execucao_pronta"] = await _fechar_e_avisar(session, coleta.execucao_id, agora)
    return resposta


# ─── tela ─────────────────────────────────────────────────────────────


def _execucao_out(ex: ConferenciaShopeeExecucao) -> dict[str, Any]:
    return {
        "id": ex.id,
        "plataforma": ex.plataforma,
        "tipo": ex.tipo,
        "origem": ex.origem,
        "status": ex.status,
        "criado_por": ex.criado_por,
        "semanas": ex.semanas,
        "afiliados_ate": ex.afiliados_ate,
        "esperar_afiliados_ate": ex.esperar_afiliados_ate,
        "corte": ex.corte,
        "prazo": ex.prazo,
        "criado_em": ex.criado_em,
        "finalizado_em": ex.finalizado_em,
        "threema_enviado_em": ex.threema_enviado_em,
    }


def _coleta_out(c: ConferenciaShopeeColeta) -> dict[str, Any]:
    return {
        "id": c.id,
        "conta_id": c.conta_id,
        "nome": c.nome,
        "grupo": c.grupo,
        "status": c.status,
        "erro": c.erro,
        "tentativas": c.tentativas,
        "adiamentos": c.adiamentos,
        "adiamentos_perfil": c.adiamentos_perfil,
        "disponivel_apos": c.disponivel_apos,
        "concluido_em": c.concluido_em,
    }


async def _situacoes(
    session: AsyncSession, plataforma: str, contas: list[UUID]
) -> dict[UUID, Situacao]:
    """O que as coletas dizem de cada conta, para a Observação."""
    hoje = periodos.no_fuso(_agora()).date()
    return await situacao_das_contas(session, plataforma, contas, hoje, com_diaria=True)


def _conta_out(
    c: ConferenciaShopeeConta,
    integracao: Integration | None,
    tabela: ContaTabela | None,
    situacao: Situacao | None,
) -> dict[str, Any]:
    """`integracao_nome`: o que a tela mostra no ML/Amazon no lugar do perfil
    do AdsPower (a Shopee continua com `adspower_user_id`). `tabela`: a conta
    na aba Contas (None = não casou) — os centros de custo e a loja são dela.
    `observacao` é a que a pessoa escreve; `observacao_coleta`, a das coletas."""
    return {
        "id": c.id,
        "plataforma": c.plataforma,
        "adspower_user_id": c.adspower_user_id,
        "integration_id": c.integration_id,
        "integracao_nome": integracao.name if integracao is not None else None,
        "integracao_arquivada": (
            integracao.archived_at is not None if integracao is not None else None
        ),
        "bling_loja_id": c.bling_loja_id,
        "nome": c.nome,
        "grupo": c.grupo,
        "ativo": c.ativo,
        "ordem": c.ordem,
        "conta_key": c.conta_key,
        "observacao": c.observacao,
        "observacao_coleta": observacao_da_conta(situacao, c.ativo),
        "sem_cadastro": c.id is None,
        "centros_custo": [centro.nome for centro in tabela.centros] if tabela else [],
        "store_info_id": tabela.store_info_id if tabela else None,
    }


async def _execucao(session: AsyncSession, execucao_id: UUID) -> ConferenciaShopeeExecucao:
    ex = await session.get(ConferenciaShopeeExecucao, execucao_id)
    if ex is None:
        raise HTTPException(404, detail={"code": "conferencia_nao_encontrada"})
    return ex


async def _da_cerca(
    session: AsyncSession, user: User, plataforma: str
) -> tuple[frozenset[UUID], tuple[str, ...]] | None:
    """M-1000: as contas (id do cadastro daqui) e os departamentos que a pessoa vê na plataforma;
    None = sem cerca (vê todas)."""
    dela = await centro_custo_acesso.da_pessoa(session, user)
    if dela is None:
        return None
    return await cerca.contas_dela(session, plataforma, dela) or frozenset(), dela.departamentos


def _relatorio_dela(rel: dict, cortes: tuple[frozenset[UUID], tuple[str, ...]] | None) -> dict:
    """O relatório só com as contas e os grupos da pessoa (M-1000); sem cerca, inteiro."""
    if cortes is None:
        return rel
    contas, departamentos = cortes
    return cerca.relatorio_da_cerca(rel, {str(c) for c in contas}, departamentos)


async def _detalhe(
    session: AsyncSession, ex: ConferenciaShopeeExecucao, user: User
) -> dict[str, Any]:
    """A rodada, as coletas e o relatório; com cerca (M-1000), só as contas da pessoa."""
    coletas = (
        await session.execute(
            select(ConferenciaShopeeColeta)
            .where(ConferenciaShopeeColeta.execucao_id == ex.id)
            .order_by(ConferenciaShopeeColeta.criado_em, ConferenciaShopeeColeta.id)
            .execution_options(populate_existing=True)
        )
    ).scalars().all()
    execucao = _execucao_out(ex)
    # Enquanto coleta, a tela mostra o andamento (relatório ainda não há).
    relatorio = ex.relatorio if ex.status != "coletando" else None
    cortes = await _da_cerca(session, user, ex.plataforma)
    if cortes is not None:
        coletas = [c for c in coletas if c.conta_id in cortes[0]]
    return {
        "execucao": execucao,
        "coletas": [_coleta_out(c) for c in coletas],
        "relatorio": _relatorio_dela(relatorio, cortes) if relatorio else relatorio,
    }


@router.get("/resumo")
async def ver_resumo(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_ver)],
    plataforma: Plataforma = "shopee",
    modo: Literal["diario", "semanal", "quinzenal", "mensal"] = "semanal",
    centros: str | None = None,
) -> dict[str, Any]:
    """O Resumo (M-426). `centros`: ids (ou, M-1000, os slugs) separados por
    vírgula; sem o parâmetro, todos; vazio, nenhum. Com a cerca dos centros de
    custo (M-1000), só os da pessoa; pedido só de fora, 403."""
    dela = await centro_custo_acesso.da_pessoa(session, user)
    departamentos = None if dela is None else dela.departamentos
    return await resumo.montar(
        session, plataforma, modo, centros, _agora(), departamentos=departamentos
    )


@router.get("/execucoes")
async def listar_execucoes(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_ver)],
    limite: Annotated[int, Query(ge=1, le=200)] = 30,
    plataforma: Plataforma = "shopee",
) -> list[dict]:
    """As últimas rodadas da plataforma, mais nova primeiro, com o placar das
    lojas (`ok` = com números, ok ou parcial; `sem_dados` = encerradas sem).
    Com cerca (M-1000), o placar só conta as lojas da pessoa."""
    cortes = await _da_cerca(session, user, plataforma)
    execucoes = (
        await session.execute(
            select(ConferenciaShopeeExecucao)
            .where(ConferenciaShopeeExecucao.plataforma == plataforma, ~fila.SO_DIAS)
            .order_by(ConferenciaShopeeExecucao.criado_em.desc())
            .limit(limite)
        )
    ).scalars().all()
    ids = [e.id for e in execucoes]
    placar: dict[UUID, dict[str, int]] = {}
    if ids:
        c = ConferenciaShopeeColeta
        linhas = (
            await session.execute(
                select(
                    c.execucao_id,
                    func.count(),
                    func.count().filter(c.status.in_(calculo.STATUS_COM_DADOS)),
                    func.count().filter(
                        c.status.not_in((*fila.NA_FILA, *calculo.STATUS_COM_DADOS))
                    ),
                )
                .where(
                    c.execucao_id.in_(ids),
                    *(() if cortes is None else (c.conta_id.in_(cortes[0]),)),
                )
                .group_by(c.execucao_id)
            )
        ).all()
        placar = {
            execucao_id: {"contas": contas, "ok": ok, "sem_dados": sem}
            for execucao_id, contas, ok, sem in linhas
        }
    return [
        {
            "id": e.id,
            "plataforma": e.plataforma,
            "tipo": e.tipo,
            "origem": e.origem,
            "status": e.status,
            "criado_em": e.criado_em,
            "finalizado_em": e.finalizado_em,
            "semanas": e.semanas,
            "resumo": placar.get(e.id, {"contas": 0, "ok": 0, "sem_dados": 0}),
        }
        for e in execucoes
    ]


class ExecucaoIn(BaseModel):
    tipo: Literal["semanal", "parcial"]
    # Também pode vir na query (?plataforma=); o corpo vence.
    plataforma: Plataforma | None = None


@router.post("/execucoes")
async def criar_execucao(
    body: ExecucaoIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_editar)],
    plataforma: Plataforma = "shopee",
) -> dict:
    """"Gerar agora": parcial num domingo vira semanal (não há dia ainda). No
    ML e na Amazon a coleta é do servidor: a rodada nasce e o job entra na
    fila do worker na hora (Redis fora → o varredor enfileira em até 10 min)."""
    plataforma = body.plataforma or plataforma
    agora = _agora()
    try:
        ex = await fila.criar_execucao(
            session, body.tipo, "manual", nome_do_usuario(user), agora, plataforma=plataforma
        )
    except fila.FilaError as e:
        raise _http(e) from e
    await session.commit()
    if plataformas.do_servidor(plataforma):
        await servidor.enfileirar(ex.id, agora)
    return await _detalhe(session, ex, user)


class AtualizarIn(BaseModel):
    # O menu da tela, não o `Plataforma` das rodadas: tem o Geral.
    plataforma: Literal["amazon", "geral", "ml", "shopee", "tiktok"]


@router.post("/atualizar")
async def atualizar_plataforma(
    body: AtualizarIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_editar)],
) -> list[dict]:
    """O botão Atualizar: uma linha por plataforma, com a mensagem pronta para
    a tela. Já coletando, sem leitura ou erro também é 200."""
    return await atualizar.atualizar(session, body.plataforma, nome_do_usuario(user), _agora())


@router.get("/atualizar")
async def situacao_atualizar(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_ver)],
) -> list[dict]:
    return await atualizar.situacao(session)


@router.get("/execucoes/{execucao_id}")
async def detalhe_execucao(
    execucao_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_ver)],
) -> dict:
    return await _detalhe(session, await _execucao(session, execucao_id), user)


@router.post("/execucoes/{execucao_id}/recalcular")
async def recalcular_execucao(
    execucao_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_editar)],
) -> dict:
    """Refaz o relatório com os números guardados (vínculo novo no DaVinci,
    loja mudada de grupo não conta: o grupo é a foto da rodada)."""
    ex = await _execucao(session, execucao_id)
    try:
        ex = await fila.recalcular(session, ex, _agora())
    except fila.FilaError as e:
        raise _http(e) from e
    await session.commit()
    return await _detalhe(session, ex, user)


@router.post("/execucoes/{execucao_id}/cancelar")
async def cancelar_execucao(
    execucao_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_editar)],
) -> dict:
    ex = await _execucao(session, execucao_id)
    try:
        ex = await fila.cancelar(session, ex, _agora())
    except fila.FilaError as e:
        raise _http(e) from e
    await session.commit()
    return await _detalhe(session, ex, user)


def _arquivo(rel: dict, fmt: str, grupo: str | None = None) -> Response:
    ext, media = _ARQUIVOS[fmt]
    # `grupo` só vale no Excel (o da tela por departamento); os outros formatos
    # são os dados inteiros do relatório.
    grupo = grupo if fmt == "xlsx" else None
    if fmt == "xlsx":
        conteudo: bytes | str = saida.excel(rel, grupo).getvalue()
    elif fmt == "csv":
        conteudo = saida.csv(rel)
    elif fmt == "md":
        conteudo = saida.markdown(rel)
    elif fmt == "json":
        conteudo = saida.json_bytes(rel)
    else:
        conteudo = saida.html(rel)
    if isinstance(conteudo, str):
        conteudo = conteudo.encode("utf-8")
    return Response(
        content=conteudo,
        media_type=media,
        headers={
            "Content-Disposition": (
                f'attachment; filename="{saida.nome_arquivo(rel, ext, grupo)}"'
            )
        },
    )


async def _relatorio(session: AsyncSession, execucao_id: UUID) -> dict:
    ex = await _execucao(session, execucao_id)
    if not ex.relatorio or ex.status == "coletando":
        raise HTTPException(404, detail={"code": "conferencia_sem_relatorio"})
    return ex.relatorio


@router.get("/execucoes/{execucao_id}/arquivo/{fmt}")
async def arquivo_execucao(
    execucao_id: UUID,
    fmt: Literal["xlsx", "csv", "md", "json", "html"],
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_ver)],
    grupo: Literal["celular", "eletro", "mala"] | None = Query(None),
) -> Response:
    """O relatório congelado em arquivo (o HTML é uma página só, tema claro).
    `?grupo=` (04/12/2026, só no Excel): a planilha de um departamento da Tabela
    de Preços — só a coluna dele, como a tela mostra.

    M-1000: com a cerca dos centros de custo, só as linhas das contas da pessoa e
    os grupos dela, com os totais e o Geral refeitos; `?grupo=` de fora, 403; com
    um grupo só, o Excel sai só com a coluna dele (sem o Geral), como o `?grupo=`."""
    rel = await _relatorio(session, execucao_id)
    plataforma = (await _execucao(session, execucao_id)).plataforma
    cortes = await _da_cerca(session, user, plataforma)
    if cortes is not None:
        rel = _relatorio_dela(rel, cortes)
        if grupo is not None and grupo not in cortes[1]:
            raise centro_custo_acesso.recusa()
        dela = [g for g, _ in saida.GRUPOS_PLANILHA if g != "geral" and g in cortes[1]]
        if grupo is None and len(dela) == 1:
            grupo = dela[0]
    return _arquivo(rel, fmt, grupo)


@router.get("/execucoes/{execucao_id}/excel/link")
async def excel_link(
    execucao_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    t: str = "",
) -> Response:
    """O Excel do link que vai no Threema — baixa SEM login, só com o token
    assinado DAQUELA execução, que vale 7 dias (services/conferencia_shopee/
    threema_aviso). O token sai do access log (mascarar_link_no_access_log)."""
    if not threema_aviso.confere_excel(execucao_id, t, _agora()):
        raise HTTPException(403, detail={"code": "conferencia_link_invalido"})
    return _arquivo(await _relatorio(session, execucao_id), "xlsx")


_RX_LINK_NO_LOG = re.compile(
    r"(/api/marketing/conferencia-shopee/execucoes/[^/\s?]+/excel/link\?(?:[^\s]*&)?t=)[^\s&]+"
)


def mascarar_link_no_access_log() -> None:
    """Tira o token do link do Excel do access log do uvicorn: quem lê o log
    do container ganharia 7 dias de acesso ao relatório sem login. Mesmo
    molde do marketing_creatives.mascarar_link_no_access_log."""

    class _Mascara(logging.Filter):
        def filter(self, record: logging.LogRecord) -> bool:
            args = record.args
            if isinstance(args, tuple) and len(args) >= 3 and isinstance(args[2], str):
                record.args = (*args[:2], _RX_LINK_NO_LOG.sub(r"\1***", args[2]), *args[3:])
            return True

    logging.getLogger("uvicorn.access").addFilter(_Mascara())


# ─── lista de lojas ───────────────────────────────────────────────────


def _conta_nova(tabela: ContaTabela) -> ConferenciaShopeeConta:
    """O cadastro de uma conta da aba Contas que ainda não tem um (só o POST grava)."""
    grupos = {departamento_do_centro(c.nome) for c in tabela.centros}
    return ConferenciaShopeeConta(
        plataforma=tabela.plataforma,
        nome=tabela.nome,
        grupo="celular" if grupos & {"celular", "eletro"} else "mala",
        ativo=tabela.marcada,
        ordem=0,
    )


async def _tabela_da_conta(
    session: AsyncSession, conta: ConferenciaShopeeConta
) -> ContaTabela | None:
    """A conta da aba Contas a que este cadastro se liga."""
    tabelas = await contas_com_tabela(session, conta.plataforma)
    return next((t for t in tabelas if t.conta is not None and t.conta.id == conta.id), None)


async def _ligacoes_de_contas(session: AsyncSession, tabela: ContaTabela | None) -> dict[str, Any]:
    """ML/Amazon: a integração e a loja da conta na aba Contas — é delas que o servidor lê o Ads e
    as vendas."""
    if tabela is None or not plataformas.do_servidor(tabela.plataforma):
        return {}
    loja = await session.get(StoreInfo, tabela.store_info_id) if tabela.store_info_id else None
    return {
        "integration_id": tabela.integration_id,
        "bling_loja_id": loja.bling_store_id if loja is not None else None,
    }


@router.get("/contas")
async def listar_contas(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_ver)],
    plataforma: Plataforma = "shopee",
    sem_cadastro: bool = False,
) -> list[dict]:
    """As contas com tabela na aba Contas. Com `?sem_cadastro=true` vêm também,
    no fim, as que ainda não têm cadastro aqui: `id` null (marcar = POST
    /contas). A tela de hoje não pede, porque guarda cada linha pelo id; a nova
    (M-431) tem de pedir. Com cerca (M-1000), só as que têm tabela num centro
    de custo da pessoa (a da Shopee sem tabela, não)."""
    tabelas = await contas_com_tabela(session, plataforma)
    dela = await centro_custo_acesso.da_pessoa(session, user)
    if dela is not None:
        raizes = await cerca.raizes(session, dela)
        tabelas = [t for t in tabelas if cerca.tabela_dela(t, raizes)]
    por_conta = {t.conta.id: t for t in tabelas if t.conta is not None}
    linhas = (
        await session.execute(
            select(ConferenciaShopeeConta, Integration)
            .outerjoin(Integration, Integration.id == ConferenciaShopeeConta.integration_id)
            .where(ConferenciaShopeeConta.plataforma == plataforma)
        )
    ).all()
    linhas = sorted(linhas, key=lambda r: (r[0].ordem, classificacao.sem_acento(r[0].nome)))
    situacoes = await _situacoes(session, plataforma, [c.id for c, _ in linhas])
    return [
        _conta_out(c, i, por_conta.get(c.id), situacoes.get(c.id))
        for c, i in linhas
        if (plataforma == "shopee" and dela is None) or c.id in por_conta
    ] + [
        _conta_out(_conta_nova(t), None, t, None)
        for t in tabelas
        if sem_cadastro and t.conta is None
    ]


async def _ligacoes_dela(
    session: AsyncSession, plataforma: str, raizes: frozenset[UUID]
) -> tuple[set[UUID], set[str]]:
    """M-1000: as integrações e as lojas do Bling das contas da pessoa (as da tabela em Contas e as
    já ligadas ao cadastro daqui). Com cerca, só essas aparecem e só essas se ligam a uma conta:
    outra daria a ela o Ads e as vendas de um centro de fora."""
    integracoes: set[UUID] = set()
    lojas: set[str] = set()
    for t in await contas_com_tabela(session, plataforma):
        if not cerca.tabela_dela(t, raizes):
            continue
        ligacoes = await _ligacoes_de_contas(session, t)
        integracoes |= {i for i in (t.integration_id, t.conta and t.conta.integration_id) if i}
        lojas |= {
            loja
            for loja in (ligacoes.get("bling_loja_id"), t.conta and t.conta.bling_loja_id)
            if loja
        }
    return integracoes, lojas


@router.get("/contas/integracoes")
async def listar_integracoes(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_ver)],
    plataforma: Literal["ml", "amazon", "tiktok"] = "ml",
) -> list[dict]:
    """As integrações do DaVinci da plataforma, para ligar uma conta do
    ML/Amazon (`integration_id` no PUT). Arquivadas vêm marcadas, no fim. Com
    cerca (M-1000), só as das contas da pessoa: a da tabela em Contas e a ligada
    ao cadastro daqui."""
    integracoes = (
        await session.execute(
            select(Integration).where(Integration.platform == plataforma)
        )
    ).scalars().all()
    dela = await centro_custo_acesso.da_pessoa(session, user)
    if dela is not None:
        suas, _lojas = await _ligacoes_dela(session, plataforma, await cerca.raizes(session, dela))
        integracoes = [i for i in integracoes if i.id in suas]
    integracoes = sorted(
        integracoes,
        key=lambda i: (i.archived_at is not None, classificacao.sem_acento(i.name)),
    )
    return [
        {"id": i.id, "nome": i.name, "arquivada": i.archived_at is not None}
        for i in integracoes
    ]


class ContaIn(BaseModel):
    nome: str | None = Field(default=None, max_length=80)
    grupo: Literal["mala", "celular"] | None = None
    ativo: bool | None = None
    ordem: int | None = Field(default=None, ge=0, le=9999)
    observacao: str | None = Field(default=None, max_length=500)
    # Só ML/Amazon: a integração do DaVinci e a loja do Bling (null desliga).
    integration_id: UUID | None = None
    bling_loja_id: str | None = Field(default=None, max_length=20)

    @field_validator("bling_loja_id")
    @classmethod
    def _loja(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        if not v:
            return None
        if not (v.isascii() and v.isdigit()):
            raise ValueError("o id da loja do Bling é só número")
        return v

    @field_validator("nome")
    @classmethod
    def _nome(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        if not v:
            raise ValueError("nome vazio")
        return v


class ContaNovaIn(BaseModel):
    plataforma: Plataforma
    # A "Conta no DaVinci": a loja, como veio na lista.
    store_info_id: UUID


@router.post("/contas")
async def criar_conta(
    body: ContaNovaIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    u: Annotated[User, Depends(_editar)],
) -> dict:
    """Põe na conferência uma conta da aba Contas que ainda não tem cadastro
    aqui. Clicar duas vezes (ou duas pessoas juntas) não cria outra: a que já
    existe só é marcada."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:k))"),
        {"k": f"conferencia_conta:{body.plataforma}"},
    )
    tabelas = await contas_com_tabela(session, body.plataforma)
    tabela = next((t for t in tabelas if t.store_info_id == body.store_info_id), None)
    if tabela is None:
        raise HTTPException(404, detail={"code": "conta_nao_encontrada"})
    await _exigir_tabela_dela(session, u, tabela)
    if tabela.conta is not None:
        return await editar_conta(tabela.conta.id, ContaIn(ativo=True), session, u)
    conta = _conta_nova(tabela)
    conta.ativo = True
    loja = await session.get_one(StoreInfo, body.store_info_id)
    conta.conta_key = loja.account_name.strip().lower()
    for campo, valor in (await _ligacoes_de_contas(session, tabela)).items():
        setattr(conta, campo, valor)
    session.add(conta)
    return await _gravar_conta(session, conta, tabela)


async def _gravar_conta(
    session: AsyncSession, conta: ConferenciaShopeeConta, tabela: ContaTabela | None
) -> dict:
    try:
        await session.commit()
    except IntegrityError as e:
        await session.rollback()
        if is_unique_violation(e):
            # Dois salvando ao mesmo tempo: o único parcial diz qual ligação bateu.
            loja = "bling_loja_id" in str(e.orig)
            codigo = "loja_bling_em_uso" if loja else "integracao_em_uso"
            raise HTTPException(409, detail={"code": codigo}) from e
        raise
    await session.refresh(conta)
    integracao = (
        await session.get(Integration, conta.integration_id) if conta.integration_id else None
    )
    situacoes = await _situacoes(session, conta.plataforma, [conta.id])
    return _conta_out(conta, integracao, tabela, situacoes.get(conta.id))


async def _exigir_tabela_dela(
    session: AsyncSession, user: User, tabela: ContaTabela | None
) -> None:
    """M-1000: conta de fora dos centros de custo da pessoa (ou sem tabela em Contas), 403."""
    dela = await centro_custo_acesso.da_pessoa(session, user)
    if dela is not None and (
        tabela is None or not cerca.tabela_dela(tabela, await cerca.raizes(session, dela))
    ):
        raise centro_custo_acesso.recusa()


@router.put("/contas/{conta_id}")
async def editar_conta(
    conta_id: UUID,
    body: ContaIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_editar)],
) -> dict:
    """Muda nome/grupo/ativo/ordem/observação (e, no ML/Amazon, a integração e
    a loja do Bling). Vale da PRÓXIMA rodada em diante: a rodada guarda a foto
    do nome e do grupo de cada loja.

    ML/Amazon: a integração tem de ser da mesma plataforma
    (`integracao_invalida`) e não estar em outra conta (`integracao_em_uso`);
    a loja do Bling também não pode estar em outra conta da plataforma
    (`loja_bling_em_uso` — contaria as mesmas vendas duas vezes); conta ativa
    precisa das duas ligações (`conta_sem_integracao`, `conta_sem_loja_bling`)
    — sem elas a coleta do servidor não tem de onde ler. Ao marcar, as que
    faltam saem da aba Contas (M-423); conta que nem lá tem (Amazon Atlas)
    entra assim mesmo e a coleta diz o que falta."""
    conta = await session.get(ConferenciaShopeeConta, conta_id)
    if conta is None:
        raise HTTPException(404, detail={"code": "conta_nao_encontrada"})
    campos = body.model_fields_set
    servidor_ = plataformas.do_servidor(conta.plataforma)
    if not servidor_ and campos & {"integration_id", "bling_loja_id"}:
        raise HTTPException(422, detail={"code": "campo_so_ml_amazon"})
    # Antes de mexer na conta: o autoflush destas consultas gravaria metade.
    tabela = await _tabela_da_conta(session, conta)
    await _exigir_tabela_dela(session, user, tabela)
    ligacoes = await _ligacoes_de_contas(session, tabela)
    dela = await centro_custo_acesso.da_pessoa(session, user)
    if dela is not None and campos & {"integration_id", "bling_loja_id"}:
        # M-1000: só a integração e a loja do Bling das contas dela (o que a lista mostra).
        raizes = await cerca.raizes(session, dela)
        suas, lojas = await _ligacoes_dela(session, conta.plataforma, raizes)
        if ("integration_id" in campos and body.integration_id not in (None, *suas)) or (
            "bling_loja_id" in campos and body.bling_loja_id and body.bling_loja_id not in lojas
        ):
            raise centro_custo_acesso.recusa()
    if "integration_id" in campos and body.integration_id is not None:
        integracao = await session.get(Integration, body.integration_id)
        if integracao is None or str(integracao.platform) != conta.plataforma:
            raise HTTPException(422, detail={"code": "integracao_invalida"})
    if "bling_loja_id" in campos and body.bling_loja_id:
        # Antes de mexer na conta (o autoflush do SELECT gravaria a loja nova).
        outra = (
            await session.execute(
                select(ConferenciaShopeeConta.nome)
                .where(
                    ConferenciaShopeeConta.plataforma == conta.plataforma,
                    ConferenciaShopeeConta.bling_loja_id == body.bling_loja_id,
                    ConferenciaShopeeConta.id != conta.id,
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if outra is not None:
            raise HTTPException(409, detail={"code": "loja_bling_em_uso", "conta": outra})
    for campo in ("nome", "grupo", "ativo", "ordem"):
        valor = getattr(body, campo)
        if campo in campos and valor is not None:
            setattr(conta, campo, valor)
    if "observacao" in campos:
        conta.observacao = (body.observacao or "").strip() or None
    if "integration_id" in campos:
        conta.integration_id = body.integration_id
    if "bling_loja_id" in campos:
        conta.bling_loja_id = body.bling_loja_id
    if servidor_ and conta.ativo:
        for campo, codigo in (
            ("integration_id", "conta_sem_integracao"),
            ("bling_loja_id", "conta_sem_loja_bling"),
        ):
            if campo not in campos and not getattr(conta, campo):
                setattr(conta, campo, ligacoes.get(campo))
            if not getattr(conta, campo) and (tabela is None or campo in campos):
                await session.rollback()
                raise HTTPException(422, detail={"code": codigo})
    return await _gravar_conta(session, conta, tabela)
