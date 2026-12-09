"""Faturas CRUD (admin-only).

Assinaturas/planos recorrentes que o admin acompanha (ex.: plano de 12 meses
do Higgsfield). Um cron avisa 1 dia antes do vencimento via alerta na tela.
Renovação é manual: o admin edita `data_vencimento` pro próximo ciclo.

M-575 (Harry 06/12/2026, pedido do dono; regra 18, a peça comum da M-550): a tela exclui as
faturas MARCADAS de uma vez pelo POST /excluir-varios (abaixo); o DELETE de uma continua.
"""

import re
from datetime import date, timedelta
from typing import Annotated
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import asc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_admin
from app.models import Fatura, User
from app.schemas.faturas import FaturaCreate, FaturaOut, FaturaPatch
from app.security.senha_extra import require_valuation_unlock
from app.services.excluir_varios import LoteIn, responder_lote

logger = structlog.get_logger()
router = APIRouter(prefix="/api/faturas", tags=["faturas"])


def _to_out(f: Fatura) -> FaturaOut:
    return FaturaOut(
        id=f.id,
        servico=f.servico,
        detalhes=f.detalhes,
        plano=f.plano,
        valor=f.valor,
        data_vencimento=f.data_vencimento,
        created_by=f.created_by,
        created_at=f.created_at,
        updated_at=f.updated_at,
    )


async def _salvar(session: AsyncSession, fatura: Fatura) -> FaturaOut:
    # Obtém os valores do banco enquanto esta transação ainda protege a linha.
    await session.flush()
    await session.refresh(fatura)
    resposta = _to_out(fatura)
    await session.commit()
    return resposta


@router.get("/vencendo-count")
async def vencendo_count(
    session: Annotated[AsyncSession, Depends(get_session)],
    _admin: Annotated[User, Depends(require_admin)],
) -> dict[str, int]:
    """Conta faturas vencidas ou vencendo (`data_vencimento <= hoje+1`) —
    alimenta a bolinha vermelha no item Faturas da sidebar. Continua contando
    as vencidas até o admin renovar (mover a data) ou apagar."""
    limit = date.today() + timedelta(days=1)
    n = (
        await session.execute(
            select(func.count())
            .select_from(Fatura)
            .where(Fatura.data_vencimento <= limit)
        )
    ).scalar_one()
    return {"count": int(n or 0)}


@router.get("", response_model=list[FaturaOut])
async def list_faturas(
    session: Annotated[AsyncSession, Depends(get_session)],
    _admin: Annotated[User, Depends(require_admin)],
    _liberado: Annotated[None, Depends(require_valuation_unlock)],
) -> list[FaturaOut]:
    # Mais perto do vencimento primeiro.
    stmt = select(Fatura).order_by(asc(Fatura.data_vencimento), asc(Fatura.servico))
    rows = (await session.execute(stmt)).scalars().all()
    return [_to_out(f) for f in rows]


@router.post("", response_model=FaturaOut, status_code=status.HTTP_201_CREATED)
async def create_fatura(
    body: FaturaCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
    admin: Annotated[User, Depends(require_admin)],
    _liberado: Annotated[None, Depends(require_valuation_unlock)],
) -> FaturaOut:
    f = Fatura(
        servico=body.servico.strip(),
        detalhes=body.detalhes.strip() if body.detalhes and body.detalhes.strip() else None,
        plano=body.plano.strip() if body.plano else None,
        valor=body.valor,
        data_vencimento=body.data_vencimento,
        created_by=admin.id,
    )
    session.add(f)
    resposta = await _salvar(session, f)
    logger.info("fatura_created", id=str(resposta.id), servico=resposta.servico)
    return resposta


@router.patch("/{fatura_id}", response_model=FaturaOut)
async def patch_fatura(
    fatura_id: UUID,
    body: FaturaPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    _admin: Annotated[User, Depends(require_admin)],
    _liberado: Annotated[None, Depends(require_valuation_unlock)],
) -> FaturaOut:
    f = await session.get(Fatura, fatura_id, with_for_update=True)
    if f is None:
        raise HTTPException(404, detail={"code": "fatura_not_found"})

    data = body.model_dump(exclude_unset=True)
    if "servico" in data and data["servico"] is not None:
        f.servico = data["servico"].strip()
    if "detalhes" in data:
        f.detalhes = data["detalhes"].strip() if data["detalhes"] and data["detalhes"].strip() else None
    if "plano" in data:
        f.plano = data["plano"].strip() if data["plano"] else None
    if "valor" in data:
        f.valor = data["valor"]
    if "data_vencimento" in data and data["data_vencimento"] is not None:
        f.data_vencimento = data["data_vencimento"]

    return await _salvar(session, f)


@router.delete("/{fatura_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_fatura(
    fatura_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _admin: Annotated[User, Depends(require_admin)],
    _liberado: Annotated[None, Depends(require_valuation_unlock)],
) -> None:
    f = await session.get(Fatura, fatura_id, with_for_update=True)
    if f is None:
        raise HTTPException(404, detail={"code": "fatura_not_found"})
    await _remover(session, f)
    return None


async def _remover(session: AsyncSession, f: Fatura) -> None:
    """O "remover" de UMA fatura, o mesmo de sempre: apaga a linha de vez (não há lixeira nem
    como desfazer), grava e anota no log. Hoje não tem trava nenhuma além de ser administrador e
    de a fatura existir: nenhuma tabela aponta para `faturas`. O Histórico registra pelo gatilho
    da tabela (com a pessoa). M-575 (06/12/2026): saiu de dentro do DELETE para o excluir várias
    fazer o MESMO em cada uma (a busca e o 404 do DELETE continuam nele)."""
    fatura_id = f.id
    await session.delete(f)
    await session.commit()
    logger.info("fatura_deleted", id=str(fatura_id))


# ---------------------------------------------------------------------------
# EXCLUIR VÁRIAS (M-575, Harry 06/12/2026, pedido do dono; regra 18, a peça comum da M-550 —
# services/excluir_varios.py): POST /api/faturas/excluir-varios. A mesma permissão do "remover"
# de hoje (só administrador). Em CADA id: a fatura é procurada (a que já saiu, ou o que não é id,
# volta recusada como não encontrada, como o 404 do DELETE de hoje) e sai pela exclusão de hoje
# (`_remover`: apaga de vez, o mesmo log, o Histórico pelo gatilho). Hoje o "remover" só recusa o
# que não existe mais e quem não é administrador; nada mais é recusado, e nada novo é recusado
# aqui. Não é tudo ou nada: cada uma sai inteira ou não sai; as recusadas voltam com o motivo.
# Sem detalhe por fatura: o "só conferir" é recusado sem apagar nada (a janela não consulta o
# servidor; ela mostra o serviço, os detalhes, o valor e o vencimento que já estão na tela).
# ---------------------------------------------------------------------------

MSG_FATURA_NAO_ENCONTRADA = "Fatura não encontrada."


async def _fatura_do_lote(session: AsyncSession, id_: str) -> Fatura:
    """A fatura do id; senão, o 404 do DELETE de hoje (com a frase da recusa)."""
    sumiu = {"code": "fatura_not_found", "mensagem": MSG_FATURA_NAO_ENCONTRADA}
    try:
        uid = UUID(str(id_))
    except (ValueError, TypeError, AttributeError) as e:
        raise HTTPException(404, detail=sumiu) from e
    f = await session.get(Fatura, uid, with_for_update=True)
    if f is None:
        raise HTTPException(404, detail=sumiu)
    return f


def nome_da_fatura(servico: str, detalhes: str | None, vencimento: date) -> str:
    """Como a tela chama a fatura nas recusas: o serviço, o 1º item dos detalhes e o vencimento
    ("hostinguer · hadken.com · 31/12/2030"): o mesmo serviço aparece em várias linhas."""
    itens = [x.strip() for x in re.split(r"\r?\n|\s*/\s*", detalhes or "") if x.strip()]
    partes = [servico, *itens[:1], vencimento.strftime("%d/%m/%Y")]
    return " · ".join(p for p in partes if p)


async def _nomes_das_faturas(session: AsyncSession, ids: list[str]) -> dict[str, str]:
    uids: dict[UUID, str] = {}
    for id_ in ids:
        try:
            uids[UUID(id_)] = id_
        except ValueError:
            continue
    if not uids:
        return {}
    q = select(Fatura.id, Fatura.servico, Fatura.detalhes, Fatura.data_vencimento).where(
        Fatura.id.in_(list(uids))
    )
    return {uids[i]: nome_da_fatura(s, d, v) for i, s, d, v in (await session.execute(q)).all()}


@router.post("/excluir-varios")
async def excluir_varias_faturas(
    body: LoteIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    _admin: Annotated[User, Depends(require_admin)],
    _liberado: Annotated[None, Depends(require_valuation_unlock)],
) -> dict:
    """Excluir as faturas marcadas (até 1.000), cada uma pelo "remover" de hoje."""

    async def fazer_um(id_: str) -> None:
        await _remover(session, await _fatura_do_lote(session, id_))

    return await responder_lote(
        body,
        fazer_um=fazer_um,
        sessao=session,
        nomes=lambda ids: _nomes_das_faturas(session, ids),
    )
