# ruff: noqa: S608 — schema interpolado vem de DATABASE_SCHEMA (config
# confiável, nunca input de usuário); mesmo padrão do job_details.
"""Atualizar por conta (M-160, 29/11/2026) — o "Atualizar" das abas Anúncios e
Produto x Anúncio do Produtos 2 ("Ler os anúncios das lojas e vincular pelo SKU.").

    GET  /api/anuncios/atualizar-contas/contas  as contas que a pessoa pode marcar
                                                (Produtos › ver)
    POST /api/anuncios/atualizar-contas         enfileira a tarefa com as contas
                                                escolhidas (Produtos › editar)

M-815 (13/12/2026): o menu ganhou "Um anúncio", "Anúncios novos" e "Só vincular", e cada conta do
"Por conta" diz quando foi lida.

    POST /api/anuncios/atualizar-um             lê UM anúncio em todas as contas e vincula, na hora
                                                (Produtos › editar; sem a trava de massa)
    POST /api/anuncios/vincular-ao-abrir        M-814: ao abrir a aba, o vínculo dos já lidos no
                                                servidor (só com a chave ANUNCIOS_VINCULO_SEM_TAG
                                                ligada, só quem edita Produtos, uma vez a cada
                                                10 min, dentro da trava de massa)

As contas são montadas no SERVIDOR pela régua do botão (`contas_do_botao`: não
arquivadas, sem o Bling, só as da equipe de quem pede); o corpo só estreita.
Uma rodada de massa por vez para TODOS: com outra rodando, 409
`sync_already_running` com `message` em português (qual, de quem, desde
quando). A tarefa: services/atualizar_contas.py. Andamento em GET /api/jobs/{id}
e /api/jobs/{id}/details. Recusa = {code, message} (o `davinciErrorText` do ERP
mostra `detail.message`).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.deps.auth import require_permission
from app.deps.team_scope import numero_da_equipe
from app.models import (
    BackgroundJob,
    BackgroundJobStatus,
    BackgroundJobType,
    Integration,
    IntegrationPlatform,
    User,
    UserRole,
)
from app.schemas.anuncios import (
    AtualizarContasIn,
    AtualizarContasOut,
    AtualizarUmIn,
    AtualizarUmOut,
    ContasParaAtualizarOut,
    VincularAoAbrirOut,
)
from app.services import anuncios_variacoes as av
from app.services import vinculo_sem_tag
from app.services.advisory_lock import (
    frase_da_massa,
    massa_em_andamento,
    massa_ocupada_para_robo,
    recusar_se_massa_em_andamento,
)
from app.services.atualizar_contas import (
    TRIGGER,
    leitor_da_plataforma,
    nome_da_plataforma,
)
from app.services.plataformas import plataformas_do_cadastro
from app.services.produtos_botoes import contas_do_botao
from app.worker_pool import get_arq_sync_pool

logger = structlog.get_logger()
router = APIRouter(prefix="/api/anuncios", tags=["products"])

_TODAS_MENOS_BLING = [p for p in IntegrationPlatform if p != IntegrationPlatform.BLING]


async def _contas(session: AsyncSession, user: User) -> list[Integration]:
    return await contas_do_botao(session, user, _TODAS_MENOS_BLING)


def _pode_editar(user: User) -> bool:
    if user.role == UserRole.ADMIN:
        return True
    return bool(((user.permissions or {}).get("produtos") or {}).get("edit"))


async def _ultimas_leituras(
    session: AsyncSession, ids: list[UUID], *, so_lidas: bool = False
) -> dict[UUID, dict]:
    """A última leitura de cada conta. `so_lidas` (M-815): só a que LEU a conta até o fim (a
    inteira ou a "só os novos" que terminou; a cortada no meio não conta) — o "lida hoje 10:25"
    do Por conta."""
    if not ids:
        return {}
    sc = get_settings().database_schema
    filtro = (
        " AND (resultado = 'lida_inteira' OR (resultado = 'incompleta' AND motivo = :parcial))"
        if so_lidas
        else ""
    )
    rows = (
        (
            await session.execute(
                text(
                    "SELECT DISTINCT ON (integration_id) integration_id, origem, resultado, motivo,"
                    f' iniciou_em, terminou_em FROM "{sc}".listing_leituras'
                    " WHERE integration_id = ANY(CAST(:ids AS uuid[]))"
                    f"{filtro}"
                    " ORDER BY integration_id, iniciou_em DESC"
                ),
                {
                    "ids": [str(i) for i in ids],
                    **({"parcial": av.MOTIVO_PARCIAL} if so_lidas else {}),
                },
            )
        )
        .mappings()
        .all()
    )
    return {r["integration_id"]: dict(r) for r in rows}


def _sem_contas(message: str) -> HTTPException:
    return HTTPException(
        status.HTTP_400_BAD_REQUEST, detail={"code": "sem_contas", "message": message}
    )


@router.get("/atualizar-contas/contas", response_model=ContasParaAtualizarOut)
async def contas_para_atualizar(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("produtos", "view"))],
) -> dict:
    """As contas do menu "Por conta" (A–Z, "conta · plataforma"), com a equipe,
    se têm leitor e a última leitura. Só lê."""
    from app.services.alertas_cerca import equipes_das_integracoes

    contas = await _contas(session, user)
    equipes = await equipes_das_integracoes(session)
    ultimas = await _ultimas_leituras(session, [c.id for c in contas])
    lidas = await _ultimas_leituras(session, [c.id for c in contas], so_lidas=True)
    await plataformas_do_cadastro(session)  # M-776: os nomes do cadastro, lidos uma vez
    itens = []
    for c in contas:
        leitor = leitor_da_plataforma(c.platform)
        plataforma_nome = nome_da_plataforma(c.platform)
        equipe = numero_da_equipe(equipes.get(c.id))
        itens.append(
            {
                "integration_id": c.id,
                "conta": c.name,
                "plataforma": c.platform.value,
                "plataforma_nome": plataforma_nome,
                "rotulo": f"{c.name} · {plataforma_nome}",
                "equipe": str(equipe) if equipe is not None else None,
                "leitor": leitor,
                "tem_leitor": leitor is not None,
                "guarda_variacoes": c.platform in av.PLATAFORMAS_COLETA,
                "ultima_leitura": ultimas.get(c.id),
                "ultima_lida": lidas.get(c.id),
            }
        )
    itens.sort(key=lambda x: (x["conta"].lower(), x["plataforma_nome"].lower()))
    ativo = await massa_em_andamento(session)
    return {
        "contas": itens,
        "total": len(itens),
        "com_leitor": sum(1 for x in itens if x["tem_leitor"]),
        "pode_atualizar": _pode_editar(user),
        "em_andamento": {**ativo, "message": frase_da_massa(ativo)} if ativo else None,
        "vinculo_sem_tag": vinculo_sem_tag.ligado(),
    }


@router.post(
    "/atualizar-contas",
    response_model=AtualizarContasOut,
    status_code=status.HTTP_201_CREATED,
)
async def atualizar_contas(
    body: AtualizarContasIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("produtos", "edit"))],
) -> dict:
    """Enfileira o Atualizar por conta (job IMPORT_LISTINGS, trigger
    'atualizar_por_conta', fila davinci_sync). Devolve o id na hora.

    400 `sem_contas`: lista vazia, ou nenhuma das contas pedidas passa na régua;
    400 `sem_leitor`: nenhuma das contas tem leitor de anúncios;
    409 `sync_already_running` (+ `message`): já há Sincronizar, Vincular,
    Atualizar, Atualizar por conta, a noturna ou a varredura das 10h de
    QUALQUER pessoa."""
    pedidas = list(dict.fromkeys(body.integration_ids))
    if not pedidas:
        raise _sem_contas("Marque ao menos uma conta para atualizar.")
    try:
        await recusar_se_massa_em_andamento(session)
    except HTTPException as e:
        if e.status_code == status.HTTP_409_CONFLICT and isinstance(e.detail, dict):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail={**e.detail, "message": frase_da_massa(e.detail)},
            ) from e
        raise

    por_id = {c.id: c for c in await _contas(session, user)}
    escolhidas = [por_id[i] for i in pedidas if i in por_id]
    ignoradas = [str(i) for i in pedidas if i not in por_id]
    if not escolhidas:
        raise _sem_contas(
            "Nenhuma das contas marcadas pode ser atualizada por você "
            "(arquivada, do Bling ou fora da sua equipe)."
        )
    com_leitor = [c for c in escolhidas if leitor_da_plataforma(c.platform) is not None]
    if not com_leitor:
        await plataformas_do_cadastro(session)  # M-776: os nomes do cadastro
        nomes = sorted({nome_da_plataforma(c.platform) for c in escolhidas})
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "sem_leitor",
                "message": (
                    "Nenhuma das contas marcadas tem leitor de anúncios no DaVinci "
                    f"({', '.join(nomes)})."
                ),
            },
        )

    ids_txt = [str(c.id) for c in escolhidas]
    job = BackgroundJob(
        type=BackgroundJobType.IMPORT_LISTINGS,
        status=BackgroundJobStatus.PENDING,
        created_by=user.id,
        total=len(ids_txt),
        payload={
            "trigger": TRIGGER,
            "integration_ids": ids_txt,
            "ignoradas": ignoradas,
            "modo": body.modo,
        },
    )
    session.add(job)
    await session.flush()

    pool = await get_arq_sync_pool()
    arq = await pool.enqueue_job("atualizar_contas_run", str(job.id), ids_txt)
    if arq is not None:
        job.arq_job_id = arq.job_id
    await session.commit()
    logger.info(
        "atualizar_contas_enfileirado",
        job_id=str(job.id),
        contas=len(ids_txt),
        ignoradas=len(ignoradas),
        modo=body.modo,
    )
    return {
        "job_id": job.id,
        "contas": len(ids_txt),
        "com_leitor": len(com_leitor),
        "ignoradas": len(ignoradas),
    }


@router.post("/atualizar-um", response_model=AtualizarUmOut)
async def atualizar_um_anuncio(
    body: AtualizarUmIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("produtos", "edit"))],
) -> dict:
    """M-815 "Um anúncio": lê só este anúncio em todas as contas (da pessoa) onde ele existe e
    vincula pela regra que vale (services/atualizar_um). Na hora, sem a trava de massa. Não achou
    = 200 com `encontrado` False e `message`. 400 `numero_invalido`."""
    from app.services.atualizar_um import NumeroInvalido, atualizar_um

    try:
        return await atualizar_um(session, user, body.numero)
    except NumeroInvalido as e:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail={"code": "numero_invalido", "message": str(e)}
        ) from e


TRIGGER_AO_ABRIR = "vincular_ao_abrir"
INTERVALO_AO_ABRIR = timedelta(minutes=10)


@router.post("/vincular-ao-abrir", response_model=VincularAoAbrirOut)
async def vincular_ao_abrir(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("produtos", "view"))],
) -> dict:
    """M-814 item 2: "ao abrir a aba Estoque › Anúncios, em segundo plano e sem travar a tela, em
    todos os sem vínculo". Com a chave ANUNCIOS_VINCULO_SEM_TAG DESLIGADA não faz nada (como
    hoje). Ligada: só quem EDITA Produtos dispara (quem só vê não grava nada), no máximo uma vez a
    cada 10 min por pessoa, e só com a trava de massa livre; o servidor roda o "Só vincular" (job
    do Atualizar por conta, modo so_vincular) nas contas não arquivadas que guardam os anúncios
    lidos (ML, Shopee e Amazon) e que a pessoa vê (equipe: só as da equipe; como o botão)."""
    if not vinculo_sem_tag.ligado():
        return {"iniciado": False, "motivo": "desligado"}
    if not _pode_editar(user):
        return {"iniciado": False, "motivo": "sem_permissao"}
    sc = get_settings().database_schema
    recente = (
        await session.execute(
            text(
                f"SELECT 1 FROM \"{sc}\".background_jobs WHERE payload->>'trigger' = :t"
                " AND created_by = :u AND created_at >= :desde LIMIT 1"
            ),
            {"t": TRIGGER_AO_ABRIR, "u": user.id, "desde": datetime.now(UTC) - INTERVALO_AO_ABRIR},
        )
    ).first()
    if recente is not None:
        return {"iniciado": False, "motivo": "recente"}
    if await massa_ocupada_para_robo(session) is not None:
        return {"iniciado": False, "motivo": "ocupado"}
    from app.services.produtos_botoes import contas_do_botao

    ids = [str(c.id) for c in await contas_do_botao(session, user, list(av.PLATAFORMAS_COLETA))]
    if not ids:
        return {"iniciado": False, "motivo": "sem_contas"}
    job = BackgroundJob(
        type=BackgroundJobType.IMPORT_LISTINGS,
        status=BackgroundJobStatus.PENDING,
        created_by=user.id,
        total=len(ids),
        payload={
            "trigger": TRIGGER_AO_ABRIR,
            "integration_ids": ids,
            "ignoradas": [],
            "modo": "so_vincular",
        },
    )
    session.add(job)
    await session.flush()
    pool = await get_arq_sync_pool()
    arq = await pool.enqueue_job("atualizar_contas_run", str(job.id), ids)
    if arq is not None:
        job.arq_job_id = arq.job_id
    await session.commit()
    logger.info("vincular_ao_abrir_enfileirado", job_id=str(job.id), contas=len(ids))
    return {"iniciado": True, "motivo": None, "job_id": job.id}
