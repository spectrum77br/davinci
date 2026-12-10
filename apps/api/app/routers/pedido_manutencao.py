"""Pedidos › subaba Manutenção (M-694 + M-703, Prévia 130 Parte B, aprovada em 09/12/2026).

  GET   /api/pedidos-venda/manutencao              → a lista inteira (a tela filtra e pagina)
        → 200 {"itens": [...], "tecnicos": [...], "servicos": [{"nome", "centro"}], "estoque_lido",
               "pode_editar"}
  PATCH /api/pedidos-venda/manutencao/{lancamento}  {"tecnico"?, "servico"?, "valor"?}
        → 200 {"id", "tecnico", "servico", "valor"}

As regras da lista (Código e Custo pelo Estoque, os cadastros de Técnico e Serviço, o centro da
peça) estão em services/pedido_manutencao.py. São ~60 lançamentos (09/12/2026): a lista vem
inteira e a tela faz os filtros, a ordem (data ↓), as páginas de 50 e o Excel (xlsx.js, como
Produtos e Anúncios).

Quem pode:
  - ler: quem lê os pedidos (`deps.erp.require_pedidos_ler`): o Pedidos inteiro (`liberado`) e o de
    consulta dos grupos (`erp_pedidos`), este com a cerca dele (as tags de estoque e as lojas da
    equipe, services/pedidos_consulta.numeros_na_cerca, pelo número do pedido: lançamento sem número
    fica fora da cerca);
  - gravar: só o Pedidos inteiro (`deps.erp.require_erp_pedidos`); o de consulta é só leitura (403).

A GRAVAÇÃO muda SÓ `tecnico`, `servico` e `custo_manutencao` do lançamento (os mesmos campos da
Devolução): nada no débito da tela Reembolso, no estoque ou no Bling, por decisão da coordenação
(10/12/2026). O Histórico é o de sempre: o gatilho `historico_captura` grava o antes e o depois da
linha da `devolutions`, com a pessoa (como no PATCH da Devolução), e o evento leva o nome da ação
(historico/nomes.ACOES). Recusas: 404 lancamento_nao_encontrado; 409 fora_da_manutencao (mudou de
condição na Devolução); 422 tecnico_fora_do_cadastro / servico_fora_do_cadastro / valor_invalido.
"""

from __future__ import annotations

import math
from datetime import datetime
from typing import Annotated, Any
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Text, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.db import get_session
from app.deps.erp import require_erp_pedidos, require_pedidos_ler
from app.models import BlingOrder, Devolution, Store, User, UserRole
from app.services import erp_acesso
from app.services import pedido_manutencao as pm

router = APIRouter(prefix="/api/pedidos-venda", tags=["pedidos"])

Sessao = Annotated[AsyncSession, Depends(get_session)]
Le = Annotated[User, Depends(require_pedidos_ler)]
Grava = Annotated[User, Depends(require_erp_pedidos)]

_BRT = ZoneInfo("America/Sao_Paulo")
# A plataforma pelo marketplace da loja do pedido; sem loja, pela 1ª palavra da conta
# ("Shopee ATV").
NOMES_PLATAFORMA = {
    "ml": "Mercado Livre",
    "shopee": "Shopee",
    "amazon": "Amazon",
    "tiktok": "TikTok",
    "temu": "Temu",
    "shein": "Shein",
    "magalu": "Magalu",
    "carrefour": "Carrefour",
    "aliexpress": "AliExpress",
    "netshoes": "Netshoes",
    "site": "Site",
    "mercado": "Mercado Livre",
    "meli": "Mercado Livre",
}
VALOR_INVALIDO = "Digite só o número, por exemplo 150,00."


def _txt(v: str | None) -> str:
    return (v or "").strip()


def _dia(v: datetime | None) -> str | None:
    """O dia em Brasília (aaaa-mm-dd): a venda das 22:30 daqui não vira o dia seguinte."""
    if v is None:
        return None
    if v.tzinfo is None:
        return v.date().isoformat()
    return v.astimezone(_BRT).date().isoformat()


def _plataforma(marketplace: Any, conta: str) -> str | None:
    chave = str(getattr(marketplace, "value", marketplace) or "").strip().lower()
    if chave in NOMES_PLATAFORMA:
        return NOMES_PLATAFORMA[chave]
    primeira = conta.split()[0].lower() if conta.split() else ""
    return NOMES_PLATAFORMA.get(primeira)


async def _pedidos(session: AsyncSession, numeros: set[str]) -> dict[str, dict[str, Any]]:
    """{número do sistema: o marketplace, a data e a loja do pedido}, numa consulta (a 1ª linha do
    pedido: as de item repetem o cabeçalho)."""
    if not numeros:
        return {}
    # A loja: a do pedido; sem ela, a de mesmo id do Bling (como o painel da Devolução).
    s3 = aliased(Store)
    loja = (
        select(s3.id)
        .where(cast(s3.bling_store_id, Text) == BlingOrder.loja)
        .limit(1)
        .scalar_subquery()
    )
    linhas = (
        await session.execute(
            select(
                BlingOrder.numero,
                BlingOrder.numeroloja,
                BlingOrder.data,
                Store.marketplace,
                Store.apelido_override,
            )
            .outerjoin(Store, Store.id == func.coalesce(BlingOrder.store_id, loja))
            .where(BlingOrder.numero.in_(sorted(numeros)))
            .order_by(BlingOrder.numero, BlingOrder.id)
        )
    ).all()
    out: dict[str, dict[str, Any]] = {}
    for numero, numeroloja, data, marketplace, apelido in linhas:
        if numero in out:
            continue
        out[numero] = {
            "numeroloja": numeroloja,
            "data": data,
            "marketplace": marketplace,
            "apelido": apelido,
        }
    return out


async def _na_cerca(
    session: AsyncSession, user: User, linhas: list[Devolution]
) -> list[Devolution]:
    """O Pedidos inteiro vê tudo; o de consulta, só os lançamentos de pedido dentro da cerca."""
    if erp_acesso.liberado(user) or user.role == UserRole.ADMIN:
        return linhas
    from app.services.pedidos_consulta import numeros_na_cerca

    numeros = sorted({_txt(d.pedido_bling) for d in linhas if _txt(d.pedido_bling)})
    dentro = set(await numeros_na_cerca(session, user, numeros))
    return [d for d in linhas if _txt(d.pedido_bling) in dentro]


def _finalizado(d: Devolution) -> str | None:
    """M-695 entra AQUI (o único lugar da coluna Finalizado): a data em que a peça voltou do
    técnico, a mesma "data de fechamento" da Devolução (routers/devolucoes_painel._fechado_em: a
    entrada no estoque, não estornada, ou o dia do lançamento); com o técnico (ou com a entrada
    pendente), None = "—"."""
    from app.routers.devolucoes_painel import _conta_lanc, _fechado_em

    return _dia(_fechado_em(d, _conta_lanc(d)))


@router.get("/manutencao")
async def lista(session: Sessao, user: Le) -> dict[str, Any]:
    from app.services.produto_tag_envio import tags_gravadas
    from app.services.sku_tag_envio import tags_de_envio

    linhas = (
        (
            await session.execute(
                select(Devolution)
                .where(func.btrim(Devolution.condicao_produto) == pm.CONDICAO_MANUTENCAO)
                .order_by(Devolution.created_at.desc(), Devolution.id)
            )
        )
        .scalars()
        .all()
    )
    linhas = await _na_cerca(session, user, list(linhas))
    pedidos = await _pedidos(
        session, {_txt(d.pedido_bling) for d in linhas if _txt(d.pedido_bling)}
    )
    estoque = await pm.ler_estoque() if linhas else {}
    tags = await tags_de_envio(session)
    gravadas = await tags_gravadas(session)
    centros = await pm.centros_das_pecas(session, (_txt(d.sku) for d in linhas))
    itens = []
    for d in linhas:
        conta = _txt(d.conta)
        p = pedidos.get(_txt(d.pedido_bling)) or {}
        cc = pm.codigo_e_custo(d.sku, d.quantidade, d.custo_produto, estoque, tags, gravadas)
        itens.append(
            {
                "id": str(d.id),
                "pedido_bling": _txt(d.pedido_bling) or None,
                "pedido_marketplace": _txt(d.pedido_marketplace)
                or _txt(p.get("numeroloja"))
                or None,
                "plataforma": _plataforma(p.get("marketplace"), conta),
                "conta": conta or _txt(p.get("apelido")) or None,
                "data": _dia(p.get("data")),
                "produto": _txt(d.produtos) or None,
                "sku": _txt(d.sku) or None,
                "quantidade": max(1, int(d.quantidade or 1)),
                "codigo": cc.codigo,
                "codigo_dica": cc.codigo_dica,
                "custo": cc.custo,
                "custo_dica": cc.custo_dica,
                "centro": centros.get(_txt(d.sku)),
                "tecnico": _txt(d.tecnico) or None,
                "servico": _txt(d.servico) or None,
                "valor": d.custo_manutencao,
                "finalizado": _finalizado(d),
            }
        )
    servicos = await pm.servicos_do_cadastro(session)
    return {
        "itens": itens,
        "tecnicos": await pm.tecnicos_do_cadastro(session),
        "servicos": [{"nome": s.nome, "centro": s.centro} for s in servicos],
        "estoque_lido": estoque is not None,
        "pode_editar": erp_acesso.liberado(user),
    }


class ManutencaoIn(BaseModel):
    tecnico: str | None = Field(default=None, max_length=pm.NOME_MAX)
    servico: str | None = Field(default=None, max_length=pm.NOME_MAX)
    valor: float | None = None


def _recusa(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message})


@router.patch("/manutencao/{lancamento_id}")
async def gravar(
    lancamento_id: UUID, corpo: ManutencaoIn, session: Sessao, _user: Grava
) -> dict[str, Any]:
    d = await session.get(Devolution, lancamento_id)
    if d is None:
        raise _recusa(
            404, "lancamento_nao_encontrado", "Lançamento não encontrado: atualize a lista."
        )
    if _txt(d.condicao_produto) != pm.CONDICAO_MANUTENCAO:
        raise _recusa(
            409,
            "fora_da_manutencao",
            "Este lançamento não está mais em Manutenção: atualize a lista.",
        )
    mudou = corpo.model_fields_set
    if "tecnico" in mudou:
        nome = pm.nome_gravado(corpo.tecnico)
        # O nome que já está no lançamento (escrito na Devolução) fica; um novo só do cadastro.
        if (
            nome is not None
            and nome != _txt(d.tecnico)
            and nome not in await pm.tecnicos_do_cadastro(session)
        ):
            raise _recusa(
                422, "tecnico_fora_do_cadastro", f'"{nome}" não está no cadastro de técnicos.'
            )
        d.tecnico = nome
    if "servico" in mudou:
        nome = pm.nome_gravado(corpo.servico)
        if nome is not None and nome != _txt(d.servico):
            centro = (await pm.centros_das_pecas(session, [_txt(d.sku)])).get(_txt(d.sku))
            validos = pm.servicos_do_centro(await pm.servicos_do_cadastro(session), centro)
            if nome not in validos:
                raise _recusa(
                    422, "servico_fora_do_cadastro", f'"{nome}" não está no cadastro de serviços.'
                )
        d.servico = nome
    if "valor" in mudou:
        v = corpo.valor
        if v is not None and (not math.isfinite(v) or v < 0 or v > pm.VALOR_MAX):
            raise _recusa(422, "valor_invalido", VALOR_INVALIDO)
        d.custo_manutencao = pm.valor_gravado(v)
    await session.commit()
    return {
        "id": str(d.id),
        "tecnico": _txt(d.tecnico) or None,
        "servico": _txt(d.servico) or None,
        "valor": d.custo_manutencao,
    }
