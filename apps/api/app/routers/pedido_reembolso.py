"""Pedidos › coluna Reembolso (M-696, Prévia 130 Parte D, aprovada pelo dono em 09/12/2026).

M-751 (Prévia 142, Parte F, 11/12/2026): "a coluna reembolso passa a somar todos os reembolsos dos
pedidos". O `valor` passa a ser a SOMA COM SINAL dos reembolsos do pedido na tabela nova
(`reembolsos`, services/reembolsos.somas), e vem também `n` (quantos). O custo da Manutenção entra
porque vira linha lá (negativo). O texto abaixo é o da M-696 (o que valia até a virada).

Pedido do dono: "Crie uma coluna reembolso em pedidos e vamos colocar esse custo em reembolso". O
valor é o `custo_manutencao` do lançamento da Devolução com condição Manutenção do pedido (a tabela
`devolutions`): o mesmo campo que a Devolução grava, o que a subaba Manutenção vai gravar (M-694) e
o débito da tela Reembolso (P-663). Lido SEMPRE de lá, sem cópia no pedido: Pedidos, Manutenção,
Devolução e Reembolso mostram o mesmo número. O lançamento finalizado na Manutenção (M-695)
continua com a condição Manutenção e com o valor: o Reembolso segue na linha do pedido, que passa a
Resolvido.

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
(routers/pedido_logistica.py). SÓ LEITURA, SÓ BANCO: uma consulta por chamada, nada sai daqui.
Gravar o valor continua na Devolução (e na Manutenção, M-694).

14/12/2026 (Marco: "a parte de reembolso tem que ser incluída pra eles também"): a coluna passa a
existir também no Pedidos de consulta das equipes de venda, para quem lê a subaba Reembolsos
(`routers/pedido_reembolsos.require_reembolsos_ler`: o Pedidos dos grupos com o Reembolso "ver").
A equipe só soma as linhas que ela vê na subaba (a mesma cerca: `reembolsos.clausula_da_equipe`),
com `numeros` ou sem (`null`, o Excel). Para o Pedidos inteiro nada muda.

17/12/2026: a conta é `somas_da_pessoa`, que o Filtrar do Reembolso de quem só consulta também
usa (services/pedidos_consulta.lista: os números de todos os pedidos com reembolso vão ao ERP sem
sair do servidor).
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import Devolution, User
from app.routers.pedido_reembolsos import _escopo, require_reembolsos_ler
from app.services import reembolsos as regras

router = APIRouter(prefix="/api/pedidos-venda", tags=["pedidos"])

Sessao = Annotated[AsyncSession, Depends(get_session)]
Quem = Annotated[User, Depends(require_reembolsos_ler)]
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
async def reembolso_dos_pedidos(body: ReembolsoIn, session: Sessao, user: Quem) -> dict[str, Any]:
    """M-751: a soma (com sinal) dos reembolsos do pedido na tabela nova."""
    return {"pedidos": await somas_da_pessoa(session, user, body.numeros)}


async def somas_da_pessoa(
    session: AsyncSession, user: User, numeros: list[str] | None, *, sincronizar: bool = True
) -> dict[str, dict[str, Any]]:
    """A soma de cada pedido que a pessoa vê (a cerca da equipe dela). Antes da virada (a
    migração dos antigos ainda não rodou), o custo da Manutenção ainda não virou linha: entra
    daqui, já com o sinal de débito, para a coluna não perder o que mostrava (só sem cerca: o
    lançamento antigo não tem a loja para cercar).

    `sincronizar=False` (17/12/2026, o Filtrar do Reembolso de quem só consulta, lido dentro de
    services/pedidos_consulta.lista): sem `regras.em_dia`, que desfaz a transação quando a trava
    está ocupada; a célula da página (esta rota) o chama a cada leitura. A cerca e a pessoa são
    lidas ANTES dele: o desfazer expira o usuário da sessão."""
    escopo, quem = await _escopo(session, user), user.id
    if sincronizar:
        await regras.em_dia(session)
    cerca = regras.clausula_da_equipe(escopo, quem)
    pedidos = await regras.somas(session, numeros, cerca)
    if cerca is None and await regras.virada(session) is None:
        for chave, p in (await _custos_da_manutencao(session, numeros)).items():
            atual = pedidos.setdefault(
                chave, {"valor": 0.0, "n": 0, "pedido_bling": None, "pedido_marketplace": None}
            )
            atual["valor"] = round(atual["valor"] - p["valor"], 2)
            atual["n"] += p["n"]
            atual["pedido_bling"] = atual["pedido_bling"] or p["pedido_bling"]
            atual["pedido_marketplace"] = atual["pedido_marketplace"] or p["pedido_marketplace"]
    for p in pedidos.values():
        p["valor"] = round(p["valor"], 2)
    return pedidos


async def _custos_da_manutencao(
    session: AsyncSession, numeros: list[str] | None
) -> dict[str, dict[str, Any]]:
    """O que a coluna mostrava até a M-751 (M-696): o `custo_manutencao` dos lançamentos."""
    consulta = select(
        Devolution.pedido_bling, Devolution.pedido_marketplace, Devolution.custo_manutencao
    ).where(
        func.btrim(Devolution.condicao_produto) == CONDICAO_MANUTENCAO,
        Devolution.custo_manutencao.isnot(None),
    )
    if numeros is not None:
        alvo = sorted({_txt(n) for n in numeros} - {""})
        if not alvo:
            return {}
        consulta = consulta.where(
            or_(
                func.btrim(Devolution.pedido_bling).in_(alvo),
                func.btrim(Devolution.pedido_marketplace).in_(alvo),
            )
        )
    pedidos: dict[str, dict[str, Any]] = {}
    for bling, marketplace, valor in (await session.execute(consulta)).all():
        bling, marketplace = _txt(bling), _txt(marketplace)
        chave = bling or marketplace
        if not chave or not valor:
            continue  # lançamento sem pedido: não há linha da lista para ele
        atual = pedidos.setdefault(
            chave,
            {"valor": 0.0, "n": 0, "pedido_bling": bling or None, "pedido_marketplace": None},
        )
        atual["valor"] += float(valor)
        atual["n"] += 1
        if marketplace and not atual["pedido_marketplace"]:
            atual["pedido_marketplace"] = marketplace
    return pedidos
