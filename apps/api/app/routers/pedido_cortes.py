"""Pedidos › o Corte por dia dos pedidos a enviar (M-816, 12/12/2026): a base do filtro rápido
"Corte" da barra da Pedidos › Pedidos (M-817). A regra e a leitura estão em
services/pedido_cortes.py.

  GET /api/pedidos-venda/cortes
      → 200 {"lido_em": "2026-12-12T20:00:00+00:00",
             "hoje": "2026-12-12",
             "dias": [{"dia": "2026-12-11", "pedidos": 2, "numeros": ["313590", "313604"]},
                      {"dia": "2026-12-12", "pedidos": 44, "numeros": […]}, …],
             "sem_corte": {"pedidos": 3, "numeros": ["313640", …]}}

`numeros` são os números do pedido no sistema (`bling_orders.numero`): a tela os manda no campo
`numeros` da lista, que o ERP já aceita. Os dias vêm em ordem; os de antes de `hoje` (o dia de
Brasília) são os atrasados. `lido_em` é a hora da leitura do banco.

Quem pode: quem lê os pedidos (`deps.erp.require_pedidos_ler`, a mesma porta da Pedidos). O
administrador liberado no ERP vê tudo (não tem cerca). Os demais, só os pedidos da cerca deles: as
tags de estoque e as lojas da equipe (a regra de routers/estoque._pedidos_na_cerca, a mesma da
previsão de 11/12). Quem passa pela porta NUNCA recebe erro por causa da cerca: sem tag de estoque
(ou equipe sem loja), a resposta vem vazia — não o 403 no_stock_tag da /expedicao
(pedidos_consulta._tags_pedidos). O pessoal de armazém travado (erp_acesso.situacoes_do_armazem)
só conta os pedidos das situações que a lista dele mostra (Em aberto e Em digitação; o 83965 não),
para o número do Corte bater com o que aparece. Se o grupo da pessoa fechou a coluna Corte
(Cadastros › Usuários grupos), a resposta vem sem dia nenhum.

SÓ LEITURA, SÓ BANCO. Arquivo próprio: nada daqui importa da previsão (que sai na M-817) nem do
router da /expedicao.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.erp import require_pedidos_ler
from app.models import User
from app.services import acesso_colunas, erp_acesso
from app.services import pedido_cortes as svc

router = APIRouter(prefix="/api/pedidos-venda", tags=["pedidos"])

Sessao = Annotated[AsyncSession, Depends(get_session)]
Quem = Annotated[User, Depends(require_pedidos_ler)]
# A coluna dos grupos que manda no filtro (services/acesso_colunas, tabela "pedidos").
COLUNA = "corte"


async def _cerca(
    session: AsyncSession, user: User
) -> tuple[list[str] | None, set[str] | None, frozenset[str]] | None:
    """(tags, lojas, as situações em que a tag não corta) da pessoa; (None, None, vazio) = sem
    cerca (o administrador liberado). Devolve None para quem não tem o que ver (sem tag de
    estoque): vazio, nunca o 403 das outras telas."""
    if erp_acesso.liberado(user):
        return None, None, frozenset()
    from app.routers.estoque import _lojas_da_equipe
    from app.services.pedidos_consulta import tags_dos_pedidos

    try:
        # 17/12/2026: o Corte conta os PEDIDOS da lista, com a mesma tag (`tags_dos_pedidos`), para
        # o número bater com o que aparece. Para quem faz a devolução pelos grupos a tag só corta
        # nas situações do envio (pedidos_consulta.SITUACOES_DO_ENVIO), que são as do Corte.
        tags, livres = await tags_dos_pedidos(session, user)
    except HTTPException:
        return None
    return tags, await _lojas_da_equipe(session, user), frozenset(livres)


def _situacoes(user: User) -> set[str] | None:
    """As situações que a lista da pessoa mostra (o armazém travado: 6, 21 e 15); None = todas."""
    do_armazem = erp_acesso.situacoes_do_armazem(user)
    return None if do_armazem is None else {str(s) for s in do_armazem}


@router.get("/cortes")
async def cortes_dos_pedidos(session: Sessao, user: Quem) -> dict[str, Any]:
    if COLUNA in acesso_colunas.ocultas(user, "pedidos"):
        return svc.vazio(svc._agora())
    da_pessoa = await _cerca(session, user)
    if da_pessoa is None:
        return svc.vazio(svc._agora())
    tags, lojas, livres = da_pessoa
    return svc.para_a_pessoa(
        await svc.do_momento(session), tags, lojas, _situacoes(user), sem_tag=livres
    )
