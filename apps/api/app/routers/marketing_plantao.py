"""O plantão de aprovação dos vídeos: as rotas do gerente de marketing (`/api/marketing/plantao`).

Marco, 16/12/2026: "se até umas 11:45 ninguém aprovou um vídeo lá em marketing ele vai lá e aprova
1 para cada marca [...] e às 18:45 ali também". Em 18/12/2026 o fluxo dos vídeos rodou inteiro e
a aprovação ainda foi de uma pessoa; estas rotas são o que faltava para o gerente de marketing do
OpenBot achar os pendentes, assistir e aprovar sozinho.

QUEM ENTRA: a senha da porta dos gerentes (`X-Gerente-Token`, cadastro em Cadastros › Usuários ›
Tarefas › Gerentes do OpenBot) de um gerente com a área Marketing. Router próprio de propósito: a
porta de leitura (`/api/gerente-agente`) só tem GET e continua assim, e o portal das agências
(`/api/portal`) não aprova nem mostra o vídeo de uma equipe à outra.

- GET  /estado                                   cada marca: a vaga está vazia? a janela, aberta?
- GET  /pendentes                                os vídeos que esperam decisão, de todas as
                                                 equipes, e a mesma resposta do /estado por marca
- GET  /pendentes/{creative_id}/arquivo/{file_id} o vídeo, para assistir antes de escolher
- GET  /desempenho                               o que cada vídeo postado rendeu, por conta
- POST /aprovar                                  aprova 1 (só o gerente listado em
                                                 `MARKETING_PLANTAO_GERENTES`)

As três leituras não gravam nada. A de aprovar confere tudo de novo no servidor: o agente pode
perguntar antes, mas quem decide se pode é a rota.

As regras (só quando a vaga está vazia, só na janela, um por marca em cada horário, só o que está
pendente, a mesma aprovação da tela, tudo no Histórico): services/marketing/plantao.py.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

import structlog
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.historico.contexto import ator_atual
from app.models import GerenteAgente
from app.models.pricing_tarefa import AREA_MARKETING
from app.routers.marketing_creatives import AprovarIn, decidir
from app.routers.portal_criativos import _entrega
from app.services import gerente_api, gerente_porta
from app.services.marketing import plantao
from app.services.marketing.anexos import MIMES_VIDEO

logger = structlog.get_logger()
router = APIRouter(prefix="/api/marketing/plantao", tags=["marketing-plantao"])

Sessao = Annotated[AsyncSession, Depends(get_session)]

MOTIVO_MINIMO = 10
MOTIVO_MAXIMO = 500


async def _agente(
    session: Sessao,
    x_gerente_token: Annotated[str | None, Header(alias="X-Gerente-Token")] = None,
) -> GerenteAgente:
    """O gerente dono da senha, com a área Marketing (401 sem senha válida, 403 sem a área)."""
    agente = await gerente_api.agente_da_senha(session, x_gerente_token)
    if AREA_MARKETING not in (agente.areas or []):
        raise HTTPException(403, detail={"code": "area_nao_permitida"})
    return agente


Agente = Annotated[GerenteAgente, Depends(_agente)]


async def _da_marca(session: AsyncSession, marca) -> dict[str, Any]:
    """A resposta do plantão para a marca: vaga vazia, janela aberta, a rodada do robô."""
    est = await plantao.estado_da_marca(session, marca)
    return plantao.estado_out(est, await plantao.pendentes(session, marca.id))


@router.get("/estado")
async def estado(agente: Agente, session: Sessao) -> dict[str, Any]:
    """"A vaga desta marca está vazia agora?", sem aprovar nada: por marca, `vaga_vazia`,
    `janela_aberta`, a hora da rodada do robô e `pode` (as três condições juntas)."""
    return {
        "agora": gerente_porta.agora_iso(),
        "gerente": agente.nome,
        # Falso = este gerente só lê: o nome dele não está em MARKETING_PLANTAO_GERENTES.
        "aprova": plantao.pode_aprovar(agente.nome),
        "marcas": [await _da_marca(session, m) for m in await plantao.marcas_do_plantao(session)],
    }


@router.get("/pendentes")
async def pendentes(
    agente: Agente,
    session: Sessao,
    marca: Annotated[str | None, Query(description="Slug ou nome; sem ela, todas")] = None,
    limite: Annotated[int, Query(ge=1, le=plantao.MAX_CANDIDATOS)] = 12,
    offset: Annotated[int, Query(ge=0)] = 0,
    ordem: Literal["novos", "antigos"] = "novos",
) -> dict[str, Any]:
    """Os vídeos pendentes por marca, de todas as equipes (as agências, a OpenBot e os sem
    equipe), com o que impediria cada um e, em `plantao`, a mesma resposta do /estado."""
    if marca is None:
        marcas = await plantao.marcas_do_plantao(session)
    else:
        achada = await plantao.marca_do_plantao(session, marca)
        if achada is None:
            raise HTTPException(404, detail={"code": "marca_fora_do_plantao"})
        marcas = [achada]
    return {
        "agora": gerente_porta.agora_iso(),
        "aprova": plantao.pode_aprovar(agente.nome),
        "marcas": [
            {
                **await plantao.candidatos(
                    session, m, limite=limite, offset=offset, antigos_primeiro=ordem == "antigos"
                ),
                "plantao": await _da_marca(session, m),
            }
            for m in marcas
        ],
    }


@router.get("/pendentes/{creative_id}/arquivo/{file_id}")
async def baixar_pendente(
    creative_id: UUID, file_id: UUID, _agente: Agente, session: Sessao
) -> FileResponse:
    """O vídeo de um pendente. A linha é achada com o mesmo WHERE da lista: o que já foi
    decidido, o de outra marca e o que não existe respondem o mesmo 404."""
    achado = await plantao.candidato(session, creative_id)
    rec = achado and next((f for f in plantao.videos_de(achado[0]) if f.id == file_id), None)
    if not rec:
        raise HTTPException(404, detail={"code": "nao_encontrado"})
    return _entrega(rec, permitidos=MIMES_VIDEO, baixar=True)


@router.get("/desempenho")
async def desempenho(
    _agente: Agente,
    session: Sessao,
    marca: Annotated[str | None, Query(description="Slug ou nome; sem ela, todas")] = None,
    dias: Annotated[int, Query(ge=1, le=365)] = 30,
    limite: Annotated[int, Query(ge=1, le=500)] = 200,
) -> dict[str, Any]:
    """O resultado de cada vídeo postado (visualizações, curtidas, compartilhamentos), por
    criativo e por conta, para a equipe aprender com o que rendeu. Só lê."""
    if marca is None:
        marcas = await plantao.marcas_do_plantao(session)
    else:
        achada = await plantao.marca_do_plantao(session, marca)
        if achada is None:
            raise HTTPException(404, detail={"code": "marca_fora_do_plantao"})
        marcas = [achada]
    return {
        "agora": gerente_porta.agora_iso(),
        "marcas": [await plantao.desempenho(session, m, dias=dias, limite=limite) for m in marcas],
    }


class AprovarPeloPlantao(BaseModel):
    creative_id: UUID
    # Por que este vídeo, em texto curto. Fica no Histórico e no recado da linha: a equipe que
    # fez o vídeo também lê, então fala só deste vídeo.
    motivo: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=MOTIVO_MINIMO, max_length=MOTIVO_MAXIMO
        ),
    ]
    # A nota que o agente juiz deu (hoje, de 0 a 20). O servidor guarda; não decide por ela.
    nota: Annotated[float, Field(ge=0, le=100)]


def _janela(est: plantao.Estado) -> dict[str, Any]:
    return {
        "marca": est.marca.slug,
        "horario": est.horario.isoformat() if est.horario else None,
        "abre": est.abre.isoformat() if est.abre else None,
        "rodada_do_robo": est.rodada.isoformat() if est.rodada else None,
    }


def _recusa(est: plantao.Estado) -> dict[str, Any]:
    """Por que o plantão não aprova agora, com a frase para o relatório do agente."""
    return {"code": est.motivo, "frase": plantao.frase(est), **_janela(est)}


@router.post("/aprovar")
async def aprovar(
    body: AprovarPeloPlantao, request: Request, agente: Agente, session: Sessao
) -> dict[str, Any]:
    """Aprova 1 vídeo pendente, se a marca ficaria sem vídeo no próximo horário do robô."""
    if not plantao.pode_aprovar(agente.nome):
        raise HTTPException(403, detail={"code": "plantao_desligado"})
    achado = await plantao.candidato(session, body.creative_id)
    if achado is None:
        raise HTTPException(404, detail={"code": "nao_esta_pendente"})
    marca = achado[1]

    # Daqui até o commit da aprovação, um pedido por marca de cada vez. O segundo não espera
    # (o primeiro pode estar enviando o vídeo ao MEGA): recebe a recusa e confere no /estado.
    if not await plantao.travar_marca(session, marca.id):
        raise HTTPException(409, detail={"code": "aprovacao_em_andamento"})
    est = await plantao.estado_da_marca(session, marca)
    if not est.pode or est.horario is None:
        raise HTTPException(409, detail=_recusa(est))

    # A linha, lida de novo e segura: o que uma pessoa decidiu enquanto isso vale.
    achado = await plantao.candidato(session, body.creative_id, travar=True)
    if achado is None:
        raise HTTPException(409, detail={"code": "nao_esta_pendente"})
    row = achado[0]
    if impede := await plantao.impedimentos(session, row):
        raise HTTPException(409, detail={"code": "com_impedimento", "impedimentos": impede})

    ator = ator_atual()
    req_id = ator.req_id if ator is not None else uuid4()
    await plantao.abrir_registro(
        session,
        req_id=req_id,
        agente=agente,
        row=row,
        marca=marca,
        horario=est.horario,
        motivo=body.motivo,
        nota=body.nota,
        ip=request.headers.get("cf-connecting-ip"),
    )
    # A mesma aprovação da tela (envio ao MEGA e commit). Se ela recusar, nada fica: nem o
    # registro, nem o recado.
    saida = await decidir(
        session,
        row,
        AprovarIn(aprovado=True, feedback=plantao.recado(est.horario, body.nota, body.motivo)),
        por=f"gerente:{agente.id}",
    )
    await plantao.fechar_registro(session, req_id)
    logger.info(
        "plantao_aprovou",
        creative_id=str(row.id),
        marca=marca.slug,
        horario=est.horario.isoformat(),
        gerente=str(agente.id),
    )
    return {
        "aprovado": True,
        "id": str(row.id),
        "aprovado_por": plantao.quem(agente),
        "nota": body.nota,
        "enviados_ao_mega": saida.get("enviados"),
        **_janela(est),
        # As contas em que este vídeo é o próximo que o robô posta.
        "proximo_em": await plantao.proximo_em(session, est, row.id),
        "desfazer": (
            "Antes de o robô postar, uma pessoa recusa a linha em Marketing › Criativos. "
            "Depois de postado não há como desfazer por aqui."
        ),
    }
