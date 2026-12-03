"""Tabela de Preços › Tarefas e Resumo (M-218/M-221, 01/12/2026).

O departamento das listas vem por `segment_id` (a raiz) ou por `dept` (o slug do `?dept=` da
tela, a mesma régua do `/accounts`): quem vê a Tabela de Preços sem a permissão `segmentos`
não lê /api/segments e não tem o id da raiz.

Tarefas (tabela `pricing_tarefas`):
- GET    /api/pricing/tarefas?segment_id=   — permissão `tabela_precos_tarefas` (view; admin
  sempre). TODAS as tarefas do departamento, sem a cerca de equipe da Contas.
- GET    /api/pricing/tarefas/opcoes?segment_id= — o mesmo view: o que os menus oferecem e o
  total do "Todas (N)" das células; usuários e equipes da Cobrança só para o administrador.
- POST   /api/pricing/tarefas               — só administrador (201).
- PATCH  /api/pricing/tarefas/{id}          — só administrador; corpo parcial.
- DELETE /api/pricing/tarefas/{id}          — só administrador (204; a confirmação é na tela).
Criar, editar e excluir são conferidos na rota (`require_admin`), como em /tarefas. As regras
da M-218 (422 com frase curta) ficam em `services/precos_tarefas.aplicar`.

Resumo (tabela `pricing_tarefas_resumo`, gravada pelo disparo do worker):
- GET   /api/pricing/resumo?segment_id=&de=&ate=&erro= — permissão `tabela_precos` (view).
  Só as linhas cuja equipe GRAVADA é de quem vê (`users.sales_teams`, como a aba Contas;
  administrador e quem tem `tabela_precos_todas_contas` veem tudo). `erro` (true/false) filtra
  ANTES do teto: a tela abre com Erro = Sim e a pendência antiga não pode sumir atrás das
  linhas sem erro. Mais novas primeiro, no máximo `TETO_RESUMO` linhas (`cortado` diz se
  havia mais).
- PATCH /api/pricing/resumo/{id}/melhoria    — quem vê a linha escreve e edita a melhoria
  (só linha com erro); o aviso "Escreva a melhoria" da linha sai do sino.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Annotated
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_admin, require_permission
from app.models import PricingTarefa, PricingTarefaResumo, User, UserRole
from app.schemas.pricing_tarefas import (
    MelhoriaIn,
    ResumoListaOut,
    ResumoOut,
    TarefaCreate,
    TarefaOut,
    TarefaPatch,
    TarefasOpcoesOut,
)
from app.services import precos_tarefas as svc

logger = structlog.get_logger()
router = APIRouter(prefix="/api/pricing", tags=["pricing"])


def _recusa(e: svc.TarefaInvalidaError) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=e.mensagem)


async def _departamento(session: AsyncSession, segment_id: UUID | None, dept: str | None) -> UUID:
    """A raiz do departamento: o `segment_id` ou, sem ele, a do slug `dept` (400
    invalid_department se não existir, como no `/accounts`)."""
    if segment_id is not None:
        return segment_id
    if dept:
        from app.routers.pricing import _resolve_root_segment_id  # tardio: o router importa muito

        raiz = await _resolve_root_segment_id(session, dept)
        if raiz is None:
            raise HTTPException(400, detail={"code": "invalid_department"})
        return raiz
    raise HTTPException(
        status.HTTP_422_UNPROCESSABLE_CONTENT, detail={"code": "segment_id_required"}
    )


async def _tarefa(session: AsyncSession, tarefa_id: UUID, *, travar: bool = False) -> PricingTarefa:
    """`travar` (a edição, M-345): SELECT … FOR UPDATE e a linha relida do banco. O disparo
    reserva com FOR UPDATE SKIP LOCKED: enquanto a edição segura a linha, ele passa reto e a
    pega no tique seguinte; se ele a reservou antes, a edição espera e lê o horário que ele
    gravou (a troca de frequência compara com esse)."""
    t = await session.get(
        PricingTarefa,
        tarefa_id,
        with_for_update=True if travar else None,
        populate_existing=travar,
    )
    if t is None:
        raise HTTPException(404, detail={"code": "tarefa_not_found"})
    return t


# =============================================================================
# Tarefas (M-218)
# =============================================================================


@router.get("/tarefas", response_model=list[TarefaOut])
async def listar_tarefas(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("tabela_precos_tarefas", "view"))],
    segment_id: UUID | None = Query(None),
    dept: str | None = Query(None),
) -> list[TarefaOut]:
    raiz = await _departamento(session, segment_id, dept)
    rows = (
        (await session.execute(select(PricingTarefa).where(PricingTarefa.segment_id == raiz)))
        .scalars()
        .all()
    )
    return await svc.tarefas_out(session, rows)


@router.get("/tarefas/opcoes", response_model=TarefasOpcoesOut)
async def opcoes_das_tarefas(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("tabela_precos_tarefas", "view"))],
    segment_id: UUID | None = Query(None),
    dept: str | None = Query(None),
) -> TarefasOpcoesOut:
    # Quem só vê recebe as plataformas e as contas (o "Todas (N)" das células, M-219 item 4);
    # os usuários e as equipes da Cobrança são do menu, que só o administrador abre.
    raiz = await _departamento(session, segment_id, dept)
    return await svc.opcoes(session, raiz, com_usuarios=user.role == UserRole.ADMIN)


@router.post("/tarefas", response_model=TarefaOut, status_code=status.HTTP_201_CREATED)
async def criar_tarefa(
    body: TarefaCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
    admin: Annotated[User, Depends(require_admin)],
) -> TarefaOut:
    t = PricingTarefa(segment_id=body.segment_id, criado_por=admin.id, ativo=True)
    try:
        await svc.aplicar(session, t, body.model_dump(), nova=True)
    except svc.TarefaInvalidaError as e:
        raise _recusa(e) from e
    session.add(t)
    await session.commit()
    await session.refresh(t)
    logger.info("precos_tarefa_criada", id=str(t.id), segment_id=str(t.segment_id))
    return (await svc.tarefas_out(session, [t]))[0]


@router.patch("/tarefas/{tarefa_id}", response_model=TarefaOut)
async def editar_tarefa(
    tarefa_id: UUID,
    body: TarefaPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    _admin: Annotated[User, Depends(require_admin)],
) -> TarefaOut:
    t = await _tarefa(session, tarefa_id, travar=True)
    try:
        await svc.aplicar(session, t, body.model_dump(exclude_unset=True), nova=False)
    except svc.TarefaInvalidaError as e:
        await session.rollback()
        raise _recusa(e) from e
    await session.commit()
    await session.refresh(t)
    return (await svc.tarefas_out(session, [t]))[0]


@router.delete("/tarefas/{tarefa_id}", status_code=status.HTTP_204_NO_CONTENT)
async def excluir_tarefa(
    tarefa_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _admin: Annotated[User, Depends(require_admin)],
) -> Response:
    t = await _tarefa(session, tarefa_id)
    # As linhas do Resumo ficam (tarefa_id vira NULL: a foto do disparo continua).
    await session.delete(t)
    await session.commit()
    logger.info("precos_tarefa_excluida", id=str(tarefa_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# =============================================================================
# Resumo (M-221)
# =============================================================================


@router.get("/resumo", response_model=ResumoListaOut)
async def listar_resumo(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("tabela_precos", "view"))],
    segment_id: UUID | None = Query(None),
    dept: str | None = Query(None),
    de: date | None = Query(None),
    ate: date | None = Query(None),
    erro: bool | None = Query(None),
) -> ResumoListaOut:
    if de is not None and ate is not None and de > ate:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="A data inicial precisa ser antes da final.",
        )
    raiz = await _departamento(session, segment_id, dept)
    equipes = await svc.equipes_que_ve(session, user)
    filtros = [
        PricingTarefaResumo.segment_id == raiz,
        svc.clausula_resumo_visivel(equipes),
        svc.clausula_periodo(de, ate),
    ]
    if erro is not None:
        filtros.append(PricingTarefaResumo.erro.is_(erro))
    rows = (
        (
            await session.execute(
                select(PricingTarefaResumo)
                .where(*filtros)
                .order_by(*svc.ordem_do_resumo())
                .limit(svc.TETO_RESUMO + 1)
            )
        )
        .scalars()
        .all()
    )
    return ResumoListaOut(
        linhas=[svc.resumo_out(r) for r in rows[: svc.TETO_RESUMO]],
        cortado=len(rows) > svc.TETO_RESUMO,
    )


@router.patch("/resumo/{resumo_id}/melhoria", response_model=ResumoOut)
async def gravar_melhoria(
    resumo_id: UUID,
    body: MelhoriaIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("tabela_precos", "view"))],
) -> ResumoOut:
    equipes = await svc.equipes_que_ve(session, user)
    linha = (
        await session.execute(
            select(PricingTarefaResumo).where(
                PricingTarefaResumo.id == resumo_id, svc.clausula_resumo_visivel(equipes)
            )
        )
    ).scalar_one_or_none()
    if linha is None:
        # Fora da cerca é como se não existisse.
        raise HTTPException(404, detail={"code": "resumo_not_found"})
    if not linha.erro:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Só a linha com erro recebe melhoria.",
        )
    texto = (body.melhoria or "").strip()
    if not texto:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Escreva a melhoria.")
    linha.melhoria = texto
    linha.melhoria_por = user.id
    linha.melhoria_por_nome = svc.nome_do_usuario(user)
    linha.melhoria_em = datetime.now(UTC)
    await svc.tirar_aviso_da_melhoria(session, linha.id)
    await session.commit()
    await session.refresh(linha)
    return svc.resumo_out(linha)
