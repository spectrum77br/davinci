"""Tarefas CRUD.

Admin: full CRUD over every row. Regular user: read-only view of rows
where they are the responsavel, except `observacao` which they can edit
on their own rows. The spec used PUT for update; we use PATCH to match
the rest of the codebase (partial updates).
"""

from typing import Annotated
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import case, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.db import get_session
from app.deps.auth import require_active_user, require_admin
from app.models import Tarefa, User, UserRole
from app.models.enums import AlertSeverity, AlertType
from app.schemas.tarefas import TarefaCreate, TarefaOut, TarefaPatch
from app.services.alerts import emit_alert
from app.services.excluir_varios import LoteIn, id_uuid, responder_lote

logger = structlog.get_logger()
router = APIRouter(prefix="/api/tarefas", tags=["tarefas"])


def _is_admin(u: User) -> bool:
    return u.role == UserRole.ADMIN


def _to_out(t: Tarefa, responsavel: User | None) -> TarefaOut:
    return TarefaOut(
        id=t.id,
        responsavel_id=t.responsavel_id,
        responsavel_name=responsavel.name if responsavel else None,
        responsavel_email=responsavel.email if responsavel else None,
        data_inicio=t.data_inicio,
        data_conclusao=t.data_conclusao,
        tarefa=t.tarefa,
        observacao=t.observacao,
        created_by=t.created_by,
        created_at=t.created_at,
        updated_at=t.updated_at,
    )


@router.get("/meu-pendente-count")
async def meu_pendente_count(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_active_user)],
) -> dict[str, int]:
    """Counts the active tarefas assigned to the current user — "pending"
    is encoded as `data_conclusao IS NULL` (the existing list endpoint
    already orders by this same predicate). Drives the pulsing red dot
    on the Tarefas item in the sidebar. Returns `{"count": N}` for an
    obvious JSON shape on the front-end."""
    n = (
        await session.execute(
            select(func.count())
            .select_from(Tarefa)
            .where(
                Tarefa.responsavel_id == user.id,
                Tarefa.data_conclusao.is_(None),
            )
        )
    ).scalar_one()
    return {"count": int(n or 0)}


@router.get("", response_model=list[TarefaOut])
async def list_tarefas(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_active_user)],
) -> list[TarefaOut]:
    resp = aliased(User)
    stmt = (
        select(Tarefa, resp)
        .outerjoin(resp, resp.id == Tarefa.responsavel_id)
        # Pending (data_conclusao IS NULL) first, then by start date DESC.
        .order_by(
            case((Tarefa.data_conclusao.is_(None), 0), else_=1),
            desc(Tarefa.data_inicio),
            desc(Tarefa.created_at),
        )
    )
    if not _is_admin(user):
        stmt = stmt.where(Tarefa.responsavel_id == user.id)
    rows = (await session.execute(stmt)).all()
    return [_to_out(t, r) for (t, r) in rows]


@router.post("", response_model=TarefaOut, status_code=status.HTTP_201_CREATED)
async def create_tarefa(
    body: TarefaCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
    admin: Annotated[User, Depends(require_admin)],
) -> TarefaOut:
    # Validate responsavel exists.
    resp = (
        await session.execute(select(User).where(User.id == body.responsavel_id))
    ).scalar_one_or_none()
    if resp is None:
        raise HTTPException(404, detail={"code": "responsavel_not_found"})

    t = Tarefa(
        responsavel_id=body.responsavel_id,
        data_inicio=body.data_inicio,
        tarefa=body.tarefa.strip(),
        created_by=admin.id,
    )
    session.add(t)
    await session.commit()
    await session.refresh(t)
    logger.info("tarefa_created", id=str(t.id), responsavel_id=str(t.responsavel_id))

    # Drop the modal-style notification on the responsável's screen via
    # the alerts pipeline. emit_alert writes an Alert row (M-20: sem
    # Telegram); the TarefaNotification.vue component polls
    # /api/alerts and pops the dialog. Admin self-assigning their own
    # tarefa skips the notification (avoid surprising the creator).
    if t.responsavel_id != admin.id:
        await emit_alert(
            session,
            user_id=t.responsavel_id,
            type=AlertType.TAREFA_ATRIBUIDA,
            escopo="pessoal",  # M-19: só a pessoa vê
            title="📋 Nova tarefa atribuída a você",
            severity=AlertSeverity.INFO,
            message=t.tarefa,
            payload={
                "tarefa_id": str(t.id),
                "atribuida_por": admin.name or admin.email,
                "data_inicio": t.data_inicio.isoformat() if t.data_inicio else None,
            },
        )
        await session.commit()
    return _to_out(t, resp)


@router.patch("/{tarefa_id}", response_model=TarefaOut)
async def patch_tarefa(
    tarefa_id: UUID,
    body: TarefaPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_active_user)],
) -> TarefaOut:
    t = (
        await session.execute(select(Tarefa).where(Tarefa.id == tarefa_id))
    ).scalar_one_or_none()
    if t is None:
        raise HTTPException(404, detail={"code": "tarefa_not_found"})

    is_admin = _is_admin(user)
    if not is_admin and t.responsavel_id != user.id:
        # Don't leak existence — same 404 as missing.
        raise HTTPException(404, detail={"code": "tarefa_not_found"})

    data = body.model_dump(exclude_unset=True)

    # Track reassignment so we can notify AFTER the commit.
    reassigned_to: UUID | None = None

    if is_admin:
        if "responsavel_id" in data and data["responsavel_id"] is not None:
            new_resp = (
                await session.execute(select(User).where(User.id == data["responsavel_id"]))
            ).scalar_one_or_none()
            if new_resp is None:
                raise HTTPException(404, detail={"code": "responsavel_not_found"})
            old_resp = t.responsavel_id
            t.responsavel_id = data["responsavel_id"]
            # Notify only if the responsável actually changed and the
            # admin isn't reassigning to themselves.
            if t.responsavel_id != old_resp and t.responsavel_id != user.id:
                reassigned_to = t.responsavel_id
        if "data_inicio" in data and data["data_inicio"] is not None:
            t.data_inicio = data["data_inicio"]
        if "data_conclusao" in data:
            # Explicit None unsets it (mark as pending again).
            t.data_conclusao = data["data_conclusao"]
        if "tarefa" in data and data["tarefa"] is not None:
            t.tarefa = data["tarefa"].strip()
        if "observacao" in data:
            t.observacao = data["observacao"]
    else:
        # Regular user: ignore everything except observacao.
        if "observacao" in data:
            t.observacao = data["observacao"]
        forbidden = set(data) - {"observacao"}
        if forbidden:
            logger.info(
                "tarefa_patch_dropped_admin_fields",
                user_id=str(user.id),
                tarefa_id=str(t.id),
                ignored=sorted(forbidden),
            )

    await session.commit()
    await session.refresh(t)

    if reassigned_to is not None:
        await emit_alert(
            session,
            user_id=reassigned_to,
            type=AlertType.TAREFA_ATRIBUIDA,
            escopo="pessoal",  # M-19: só a pessoa vê
            title="📋 Tarefa reatribuída a você",
            severity=AlertSeverity.INFO,
            message=t.tarefa,
            payload={
                "tarefa_id": str(t.id),
                "atribuida_por": user.name or user.email,
                "data_inicio": t.data_inicio.isoformat() if t.data_inicio else None,
            },
        )
        await session.commit()

    resp = (
        await session.execute(select(User).where(User.id == t.responsavel_id))
    ).scalar_one_or_none()
    return _to_out(t, resp)


async def _excluir_tarefa(session: AsyncSession, tarefa_id: UUID) -> None:
    """A exclusão de UMA tarefa (o DELETE de hoje e cada marcada do excluir-varios): a tarefa
    tem que existir; sai do banco (nada aponta para ela: o aviso "Nova tarefa atribuída" guarda o
    id só no texto). O commit fica com quem chama."""
    t = (await session.execute(select(Tarefa).where(Tarefa.id == tarefa_id))).scalar_one_or_none()
    if t is None:
        raise HTTPException(404, detail={"code": "tarefa_not_found"})
    await session.delete(t)
    await session.flush()


@router.delete("/{tarefa_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_tarefa(
    tarefa_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _admin: Annotated[User, Depends(require_admin)],
) -> None:
    await _excluir_tarefa(session, tarefa_id)
    await session.commit()
    logger.info("tarefa_deleted", id=str(tarefa_id))
    return None


# M-559 (06/12/2026, pedido do dono; regra 18, a peça da M-550): Configurações › Tarefas exclui as
# tarefas MARCADAS de uma vez, pela lixeira da barra (o "deletar" saiu da janela da tarefa).
MOTIVO_TAREFA_SUMIU = "Tarefa não encontrada (já tinha saído)."


def _resumo_tarefa(texto: str | None, limite: int = 100) -> str:
    t = " ".join((texto or "").split())
    return t if len(t) <= limite else t[: limite - 1].rstrip() + "…"


async def _nomes_tarefas(session: AsyncSession, ids: list[str]) -> dict[str, str]:
    """O nome de cada marcada nos recusados: "tarefa · responsável" (como a janela lista)."""
    uuids: list[UUID] = []
    for i in ids:
        try:
            uuids.append(UUID(i))
        except ValueError:
            continue
    if not uuids:
        return {}
    resp = aliased(User)
    linhas = (
        await session.execute(
            select(Tarefa.id, Tarefa.tarefa, resp.name, resp.email)
            .outerjoin(resp, resp.id == Tarefa.responsavel_id)
            .where(Tarefa.id.in_(uuids))
        )
    ).all()
    return {
        str(tid): f"{_resumo_tarefa(texto)} · {nome or email or '—'}"
        for (tid, texto, nome, email) in linhas
    }


@router.post("/excluir-varios")
async def excluir_varias_tarefas(
    body: LoteIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    _admin: Annotated[User, Depends(require_admin)],
) -> dict:
    """Exclui as tarefas marcadas (contrato em app/services/excluir_varios.py).

    Cada uma passa pela MESMA exclusão do DELETE de hoje: só administrador (a mesma dependência;
    quem não é recebe 403 "admin_only" e nada sai), a tarefa tem que existir (a que já saiu volta
    recusada com o motivo e não para as outras), um commit por tarefa, até 1.000 de uma vez. Sem
    regra nova e sem detalhe por tarefa: o "só conferir" é recusado sem ler nem apagar nada. O
    Histórico registra cada uma como hoje (o gatilho da tabela `tarefas`), nada a mais."""

    async def fazer_um(id_: str) -> None:
        try:
            await _excluir_tarefa(session, id_uuid(id_))
        except HTTPException as e:
            if e.status_code == status.HTTP_404_NOT_FOUND:
                raise HTTPException(
                    status.HTTP_404_NOT_FOUND,
                    detail={"code": "tarefa_not_found", "mensagem": MOTIVO_TAREFA_SUMIU},
                ) from e
            raise

    r = await responder_lote(
        body,
        fazer_um=fazer_um,
        sessao=session,
        nomes=lambda ids: _nomes_tarefas(session, ids),
    )
    for id_ in r.get("excluidos", []):
        logger.info("tarefa_deleted", id=id_, via="excluir_varios")
    return r
