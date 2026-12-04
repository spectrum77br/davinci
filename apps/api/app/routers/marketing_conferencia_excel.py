"""Marketing › Conferência › Resumo: o botão Excel (M-430).

  GET /api/marketing/conferencia-shopee/resumo.xlsx?plataforma=&modo=&centros=

Só leitura, com os parâmetros e os números da rota do Resumo (M-426). O Excel
do relatório gravado e o do Threema continuam em marketing_conferencia.py.
"""

from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_permission
from app.models import User
from app.services.conferencia_shopee import resumo, resumo_excel
from app.services.conferencia_shopee.periodos import FUSO

router = APIRouter(prefix="/api/marketing/conferencia-shopee", tags=["marketing-conferencia"])
_ver = require_permission("marketing", "view")


def _agora() -> datetime:
    return datetime.now(UTC)


@router.get("/resumo.xlsx")
async def resumo_xlsx(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_ver)],
    plataforma: Literal["shopee", "ml", "amazon", "tiktok"] = "shopee",
    modo: Literal["diario", "semanal", "quinzenal", "mensal"] = "semanal",
    centros: str | None = None,
) -> Response:
    """Sem `centros` = todos; vazio = nenhum (só a coluna Métrica)."""
    agora = _agora()
    dados = await resumo.montar(session, plataforma, modo, centros, agora)
    nome = resumo_excel.nome_arquivo(dados, agora.astimezone(FUSO).date())
    return Response(
        content=resumo_excel.excel(dados),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{nome}"'},
    )
