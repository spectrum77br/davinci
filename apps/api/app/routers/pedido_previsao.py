"""Pedidos › a ampulheta ("em previsão") e o caminhão ("liberado") de cada pedido Em aberto
(11/12/2026, Eduardo). A regra e a leitura estão em services/pedido_previsao.py.

  GET /api/pedidos-venda/previsao
      → 200 {"grupos": [{"chave": "liberado", "pedidos": 44, "numeros": ["313604", …]},
                        {"chave": "previsao", "pedidos": 134, "numeros": ["313590", …]}],
             "itens": {"313604": {"grupo": "liberado", "prazo": "2026-12-11T18:00:00+00:00"}, …},
             "sem_icone": 3,
             "lido_em": "2026-12-11T14:00:00+00:00"}

`numeros` é o número do pedido no sistema (`bling_orders.numero`): a tela usa a mesma resposta para
o ícone ao lado do número, para os dois botões da barra ("Liberados (N)" e "Em previsão (N)") e
para o filtro (manda os números do grupo no campo `numeros` da lista, que o ERP já aceita).
`prazo` é o "despachar até" da plataforma, em ISO (UTC). `sem_icone` é só a contagem dos "Em
aberto" da pessoa que ficaram de fora dos dois grupos. `lido_em` é a hora da leitura do banco (a
tela esconde tudo quando ela fica velha).

Quem pode: quem lê os pedidos (`deps.erp.require_pedidos_ler`). O administrador liberado no ERP vê
tudo; os demais, só os pedidos da cerca deles (as tags de estoque e as lojas da equipe, a regra de
routers/estoque._pedidos_na_cerca, a mesma da rota /expedicao). Quem passa pela porta NUNCA recebe
erro por causa da cerca: sem tag de estoque, os grupos vêm zerados. O ícone é o "Horário de corte"
em forma de desenho: se o grupo da pessoa fechou essa coluna (Cadastros › Usuários grupos), a
resposta vem sem grupo nenhum (`grupos: []`) e a tela não mostra ícone nem botão.

SÓ LEITURA, SÓ BANCO. Arquivo próprio de propósito: routers/pedido_expedicao.py está recebendo
outra rota em outra tarefa.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.erp import require_pedidos_ler
from app.models import User
from app.services import acesso_colunas, erp_acesso
from app.services import pedido_previsao as svc

router = APIRouter(prefix="/api/pedidos-venda", tags=["pedidos"])

Sessao = Annotated[AsyncSession, Depends(get_session)]
Quem = Annotated[User, Depends(require_pedidos_ler)]
# A coluna dos grupos que manda no ícone (services/acesso_colunas, tabela "pedidos").
COLUNA = "corte"


async def _cerca(
    session: AsyncSession, user: User
) -> tuple[list[str] | None, set[str] | None] | None:
    """(tags, lojas) da pessoa; (None, None) = sem cerca (o administrador liberado). Devolve None
    para quem não tem o que ver (sem tag de estoque): vazio, nunca o 403 das outras telas."""
    if erp_acesso.liberado(user):
        return None, None
    from app.routers.estoque import _lojas_da_equipe, _tags_pedidos

    try:
        tags = _tags_pedidos(user, None)
    except HTTPException:
        return None
    return tags, await _lojas_da_equipe(session, user)


@router.get("/previsao")
async def previsao_dos_pedidos(session: Sessao, user: Quem) -> dict[str, Any]:
    if COLUNA in acesso_colunas.ocultas(user, "pedidos"):
        return svc.vazio(svc._agora(), com_grupos=False)
    da_pessoa = await _cerca(session, user)
    if da_pessoa is None:
        return svc.vazio(svc._agora())
    tags, lojas = da_pessoa
    return svc.para_a_pessoa(await svc.do_momento(session), tags, lojas)
