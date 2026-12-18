"""M-1114 (18/12/2026): o Aprovar de uma pessoa saiu (flex_motor.aprovar, POST …/aprovar, e o job
flex_aprovado_run). O motor de antes continua — com a chave FLEX_PELO_ESTOQUE desligada, o LIGAR
espera uma aprovação, que hoje só o "Aprovar sozinho" grava. Os testes desse motor aprovam por
aqui, como o "Aprovar sozinho" faria: a aprovação gravada no estado e, em piloto/ativo, a rodada
só para o anúncio (`rodar_motor(somente=…)`, como fazia o Aprovar). Sem trilha "aprovar"."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from app.db import session_scope
from app.models import FlexAnuncioEstado
from app.services import flex_config, flex_local, flex_motor


async def aprovar(integration_id: UUID, external_id: str, *, por: UUID | None = None) -> dict:
    m = flex_config.modo()
    await flex_local.carregar()
    agora = flex_motor._agora()
    async with session_scope() as s:
        est = await s.get(FlexAnuncioEstado, (integration_id, external_id))
        assert est is not None, "o motor ainda não avaliou este anúncio"
        est.aprovado_por = por
        est.aprovado_em = agora
        est.aguardando_aprovacao = False
        est.recusa = None
        est.desligado_mao_em = None
        est.desligado_mao_por = None
        est.atualizado_em = agora
    out: dict[str, Any] = {"aprovado": True, "modo": m, "aplicado": False, "ocupado": False}
    if flex_config.pode_escrever(m):
        resumo = await flex_motor.rodar_motor(
            modo=m, somente={(integration_id, external_id)}, por=por, origem="aprovacao"
        )
        out.update(
            motor=resumo,
            aplicado=bool(resumo.get("ligar_ok")),
            ocupado=bool(resumo.get("ocupado")),
        )
    return out
