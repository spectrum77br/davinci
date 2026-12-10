"""Pedidos › coluna Reembolso (M-696, Prévia 130 Parte D, aprovada pelo dono em 09/12/2026).

Pedido do dono: "Crie uma coluna reembolso em pedidos e vamos colocar esse custo em reembolso". O
valor é o `custo_manutencao` do lançamento da Devolução com condição Manutenção do pedido (a tabela
`devolutions`): o mesmo campo que a Devolução grava, o que a subaba Manutenção vai gravar (M-694) e
o débito da tela Reembolso (P-663). Lido SEMPRE de lá, sem cópia no pedido: Pedidos, Manutenção,
Devolução e Reembolso mostram o mesmo número. O lançamento finalizado na Manutenção (M-695) continua
com a condição Manutenção e com o valor: o Reembolso segue na linha do pedido, que passa a Resolvido.

  POST /api/pedidos-venda/reembolso   {"numeros": ["313138", "2000018509205724", …] | null}
       → 200 {"pedidos": {chave: {"valor", "pedido_bling", "pedido_marketplace"}}}

`numeros`: os números dos pedidos de uma página da lista, do sistema (`bling_orders.numero`) ou do
marketplace, como o Chamado (routers/chamados.py, /por-pedidos): o lançamento casa pelo
`pedido_bling` ou pelo `pedido_marketplace` dele. `null` = todos os pedidos com valor (o Excel da
lista filtrada, que passa de uma página; são poucos: 52 pedidos em Manutenção em 09/12/2026).
A chave é o número do sistema do lançamento ou, sem ele, o do marketplace; a tela procura pelos
dois (o do sistema primeiro). Só entram os pedidos com algum valor digitado: sem lançamento
Manutenção, ou com o valor vazio, o pedido não vem (a tela mostra "—"). Mais de um lançamento
Manutenção no mesmo pedido (duas peças com o técnico): a soma dos valores digitados.

Quem pode: quem vê o Pedidos inteiro (`deps.erp.require_erp_pedidos`), como a coluna Status
(routers/pedido_logistica.py). O Pedidos de consulta dos grupos (`erp_pedidos`) não tem esta
coluna. SÓ LEITURA, SÓ BANCO: uma consulta por chamada, nada sai daqui. Gravar o valor continua na
Devolução (e na Manutenção, M-694).
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.erp import require_erp_pedidos
from app.models import Devolution, User

router = APIRouter(prefix="/api/pedidos-venda", tags=["pedidos"])

Sessao = Annotated[AsyncSession, Depends(get_session)]
Quem = Annotated[User, Depends(require_erp_pedidos)]
# Uma página da lista tem 50 pedidos, com o número do sistema e o do marketplace de cada um.
MAX_NUMEROS = 400
CONDICAO_MANUTENCAO = "Manutenção"


class ReembolsoIn(BaseModel):
    numeros: list[Annotated[str, StringConstraints(max_length=60)]] | None = Field(
        default=None, max_length=MAX_NUMEROS
    )


def _txt(valor: str | None) -> str:
    return (valor or "").strip()


@router.post("/reembolso")
async def reembolso_dos_pedidos(body: ReembolsoIn, session: Sessao, _user: Quem) -> dict[str, Any]:
    consulta = select(
        Devolution.pedido_bling, Devolution.pedido_marketplace, Devolution.custo_manutencao
    ).where(
        func.btrim(Devolution.condicao_produto) == CONDICAO_MANUTENCAO,
        Devolution.custo_manutencao.isnot(None),
    )
    if body.numeros is not None:
        numeros = sorted({_txt(n) for n in body.numeros} - {""})
        if not numeros:
            return {"pedidos": {}}
        consulta = consulta.where(
            or_(
                func.btrim(Devolution.pedido_bling).in_(numeros),
                func.btrim(Devolution.pedido_marketplace).in_(numeros),
            )
        )
    pedidos: dict[str, dict[str, Any]] = {}
    for bling, marketplace, valor in (await session.execute(consulta)).all():
        bling, marketplace = _txt(bling), _txt(marketplace)
        chave = bling or marketplace
        if not chave:
            continue  # lançamento sem pedido: não há linha da lista para ele
        atual = pedidos.setdefault(
            chave, {"valor": 0.0, "pedido_bling": bling or None, "pedido_marketplace": None}
        )
        atual["valor"] += float(valor)
        if marketplace and not atual["pedido_marketplace"]:
            atual["pedido_marketplace"] = marketplace
    for p in pedidos.values():
        p["valor"] = round(p["valor"], 2)
    return {"pedidos": pedidos}
