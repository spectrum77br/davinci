"""M-955 (15/12/2026, Prévia 168): Vendas › Faturamento › Comissão.

- GET /api/comissao?mes=AAAA-MM → {"mes", "linhas": [uma por equipe do cadastro, A–Z]}: faturamento,
    margem (fração), pendencias (só de mês fechado), pct, comissao, estorno (positivo), estorno_mes,
    a_pagar e pago {em, conta_id}. Mês lançado: os números da foto.
- GET /api/comissao/estorno?equipe_id=&mes= → {"itens": [...]}: os pedidos do estorno do mês.
- POST /api/comissao/financeiro/lancar {mes, equipes: [{equipe_id, valor_visto}], vencimento}, com
    a Idempotency-Key → 201 {"contas": [{equipe_id, conta_id, valor}]}: uma conta a pagar por
    equipe, para o Fornecedor dela. Tudo ou nada; o mesmo envio devolve as mesmas contas.

Só administrador (403 admin_only). Recusas com `message`, nada gravado: 404 equipe_nao_encontrada;
409 ja_lancado, valor_mudou, estorno_ja_descontado, idempotency_conflito; 422 sem_comissao,
sem_fornecedor, sem_valor, mes_futuro, vencimento, idempotency_key. As contas: services/comissao."""

from datetime import date
from decimal import Decimal
from typing import Annotated, Any

import structlog
from fastapi import APIRouter, Depends, Header, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_admin
from app.models import User
from app.services import comissao as svc
from app.services import financeiro_lancar

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/comissao", tags=["faturamento"])
Sessao = Annotated[AsyncSession, Depends(get_session)]
Admin = Annotated[User, Depends(require_admin)]
MES = r"^20\d{2}-(0[1-9]|1[0-2])$"
Mes = Annotated[str, Query(pattern=MES)]
EQUIPES_MAX = 100


class EquipeLancarIn(BaseModel):
    equipe_id: int = Field(ge=1, le=2**31 - 1)
    # O "A pagar" que a tela mostrou: se a conta de agora der outro valor, nada é lançado.
    valor_visto: Decimal


class LancarIn(BaseModel):
    mes: str = Field(pattern=MES)
    equipes: list[EquipeLancarIn] = Field(min_length=1, max_length=EQUIPES_MAX)
    vencimento: date


@router.get("")
async def listar(session: Sessao, admin: Admin, mes: Mes) -> dict[str, Any]:
    return {"mes": mes, "linhas": await svc.listar(session, admin, svc.ler_mes(mes))}


@router.get("/estorno")
async def estorno(
    session: Sessao, _admin: Admin, equipe_id: Annotated[int, Query(ge=1, le=2**31 - 1)], mes: Mes
) -> dict[str, Any]:
    return {"itens": await svc.itens_do_estorno(session, equipe_id, svc.ler_mes(mes))}


@router.post("/financeiro/lancar", status_code=status.HTTP_201_CREATED)
async def lancar(
    corpo: LancarIn,
    session: Sessao,
    admin: Admin,
    idempotency_key: Annotated[str | None, Header()] = None,
) -> dict[str, Any]:
    chave = financeiro_lancar.chave_da_tela(idempotency_key)
    vistos = {x.equipe_id: x.valor_visto for x in corpo.equipes}
    if len(vistos) != len(corpo.equipes):
        raise svc.recusa("equipe_repetida", "A mesma equipe foi marcada duas vezes.", 422)
    contas = await svc.lancar(
        session,
        admin,
        mes=svc.ler_mes(corpo.mes),
        vistos=vistos,
        vencimento=corpo.vencimento,
        chave=chave,
        assinatura=financeiro_lancar.assinatura(svc.TABELA, corpo.model_dump(mode="json")),
    )
    await session.commit()
    logger.info("comissao_lancada", mes=corpo.mes, equipes=[c["equipe_id"] for c in contas])
    return {"contas": contas}
