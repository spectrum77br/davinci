"""Operação › Pedidos para quem não é administrador (09/12/2026, Marco) — só leitura.

  POST /api/pedidos-consulta/lista   o mesmo corpo de POST /api/erp-local/store-sales/lista
       (busca, filtros, ordem, offset e limit) → a mesma resposta ({items, total, offset, limit,
       fora_do_filtro, situations, opcoes}), só com os pedidos da cerca da pessoa e sem os campos
       das colunas que os grupos dela fecham. Regras em services/pedidos_consulta.py.
       11/12/2026: o corpo aceita também `data_por`: "compra" (ou ausente: como sempre,
       `data_de`/`data_ate` são o dia da compra) ou "envio" (`data_de`/`data_ate` passam a ser o
       DIA DO ENVIO, o do Controle de Estoque › Pedidos: sem `data_ate` = sem teto; sem `data_de`
       = os 180 dias até o `data_ate`). A troca pelos pedidos enviados no período é feita aqui no
       servidor; `enviados` e `cerca` vindos do navegador são jogados fora.
       17/12/2026: o Filtrar do Vídeo envio, do Vídeo devolução, da Devolução, do Reembolso
       (`sim_nao`: {coluna: {"quer": "sim" | "nao" | "nenhum" | null}}) e do Chamado (`chamado`:
       {"marcados": ["aberto", "resolvido", "sem"]}) vem só com a escolha: os números da lista
       inteira são lidos aqui e não saem do servidor (os que vierem do navegador são jogados fora);
       a coluna que os grupos da pessoa fecham sai do corpo (sem filtro e sem contagem).

       17/12/2026: `listas_skus` só com as chaves da tela (produtos, sku, categoria_venda,
       centro_custo, condicoes) das colunas que a pessoa vê; `produtos_da_cerca` do navegador é
       jogado fora (e nunca volta na resposta).

  GET  /api/pedidos-consulta/produtos   (17/12/2026)
       o catálogo do Filtrar da Descrição, do Código, da Categoria de venda, das Produtos condições
       e do Centro de custo: {produtos: [{sku, name}], regras: {sku: {categoria_venda?,
       condicao_nomes?, centro_custo?}} | null}, só dos produtos que aparecem nos pedidos da cerca
       da pessoa e só com os valores das colunas que os grupos dela abrem (`name` vazio com a
       Descrição fechada; `regras` null = a conta das regras falhou). As cinco colunas fechadas:
       403 `coluna_fechada`. ERP fora: 503 `pedidos_indisponiveis`.

  GET  /api/pedidos-consulta/resumo?channel=&store=&number=   (11/12/2026)
       o pedido para o painel de quem altera os produtos (`deps.erp.require_pedido_produtos`: o
       administrador com o Pedidos inteiro e as três equipes de venda): {number, channel,
       store_id, store, plataforma, bling_number, created_at, source, produtos}, sem o cliente e
       sem os totais. Fora da cerca da pessoa, sem número no sistema ou venda que não existe: 404
       `pedido_nao_encontrado`. ERP fora: 503 `pedidos_indisponiveis`.

Quem pode: quem lê os pedidos (`deps.erp.require_pedidos_ler`): a permissão `erp_pedidos` dos
grupos (não administrador, com tag de estoque) ou o Pedidos inteiro (administrador liberado, sem
cerca, para conferir).

Recusas: 403 erp_sem_acesso; 403 no_stock_tag (sem tag de estoque); 422 filtro_invalido (a
mensagem do ERP; ou, do dia do envio, "Filtro inválido: data_por.", "Filtro inválido: data_de." /
"data_ate." e "Dia do envio: escolha um período de até 180 dias."; ou "Filtro inválido: sim_nao."
/ "chamado."); 503 pedidos_indisponiveis
"Não foi possível ler os pedidos agora." (ERP fora: nunca uma lista vazia no lugar).
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.erp import require_pedido_produtos, require_pedidos_ler
from app.models import User
from app.services import pedidos_consulta as svc

router = APIRouter(prefix="/api/pedidos-consulta", tags=["pedidos"])

Sessao = Annotated[AsyncSession, Depends(get_session)]
Quem = Annotated[User, Depends(require_pedidos_ler)]


@router.post("/lista")
async def lista(
    session: Sessao, user: Quem, corpo: Annotated[dict[str, Any] | None, Body()] = None
) -> dict[str, Any]:
    try:
        return await svc.lista(session, user, corpo)
    except svc.FiltroInvalidoError as e:
        raise HTTPException(422, detail={"code": "filtro_invalido", "message": str(e)}) from None
    except svc.ErpForaError:
        raise HTTPException(
            503, detail={"code": "pedidos_indisponiveis", "message": svc.ERP_FORA}
        ) from None


@router.get("/produtos")
async def produtos(session: Sessao, user: Quem) -> dict[str, Any]:
    try:
        return await svc.produtos_dos_filtros(session, user)
    except svc.ColunaFechadaError:
        raise HTTPException(
            403,
            detail={"code": "coluna_fechada", "message": "Os grupos fecham estas colunas."},
        ) from None
    except (svc.ErpForaError, svc.FiltroInvalidoError):
        raise HTTPException(
            503, detail={"code": "pedidos_indisponiveis", "message": svc.ERP_FORA}
        ) from None


@router.get("/resumo")
async def resumo(
    session: Sessao,
    user: Annotated[User, Depends(require_pedido_produtos)],
    channel: Annotated[str, Query(max_length=40)],
    store: Annotated[str, Query(max_length=120)],
    number: Annotated[str, Query(max_length=120)],
) -> dict[str, Any]:
    try:
        return await svc.resumo(session, user, channel, store, number)
    except svc.PedidoForaError:
        raise HTTPException(
            404, detail={"code": "pedido_nao_encontrado", "message": "Pedido não encontrado."}
        ) from None
    except svc.ErpForaError:
        raise HTTPException(
            503, detail={"code": "pedidos_indisponiveis", "message": svc.ERP_FORA}
        ) from None
