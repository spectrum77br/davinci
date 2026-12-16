"""Catálogo do Estoque para os itens que o operador já pode ver em Pedidos."""

from collections.abc import Iterable
from urllib.parse import urlencode

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.erp_local import stock_consult
from app.models import User, UserStatus
from app.services import erp_acesso
from app.services import estoque_movimentacao as mov
from app.services.estoque_consulta import ROTA, _produtos_do_erp
from app.services.sku_tags import na_cerca, tag_para_mostrar, z_do_centro


async def por_sku(skus: Iterable[str]) -> dict[str, dict]:
    """Lê uma vez os saldos atuais dos códigos. Ausência ou saldo desconhecido nunca viram zero."""
    codigos = {s for s in skus if s}
    if not codigos:
        return {}
    params: dict[str, str | list[str]] = {"situacao": stock_consult.TODAS}
    # Em uma página curta, o ERP só calcula o disponível desses itens. Em lotes grandes
    # lemos tudo de uma vez, em vez de quebrar a mesma fotografia do estoque em requisições.
    codigos_ordenados = sorted(codigos)
    if len(urlencode({"sku": codigos_ordenados}, doseq=True)) <= 3500:
        params["sku"] = codigos_ordenados
    dados = await mov.ler_erp(ROTA, params)
    if dados.get("situacoes") != stock_consult.TODAS:
        raise mov.ErpForaError
    produtos = stock_consult.por_codigo(_produtos_do_erp(dados), codigos)
    if any(not isinstance(p.get("nome"), str) or "disponivel" not in p for p in produtos.values()):
        raise mov.ErpForaError
    return {
        codigo: {
            "sku": p["sku"],
            "nome": p["nome"],
            "disponivel": mov._num(mov._dec(p["disponivel"]))
            if p["disponivel"] is not None
            else None,
        }
        for codigo, p in produtos.items()
    }


def usa_catalogo(user: User) -> bool:
    return erp_acesso.ve_pedidos_estoque(user) or (
        user.status == UserStatus.ACTIVE and erp_acesso.liberado(user)
    )


async def da_equipe(
    session: AsyncSession,
    user: User,
    *,
    tags=None,
    estoque_filter=None,
    sku=None,
) -> list[dict]:
    """O universo comum ao estoque, conferência e contagem do dia. Tags de pedidos não dão saldo."""
    if not usa_catalogo(user):
        raise HTTPException(403, detail={"code": "pedidos_estoque_sem_acesso"})
    permitidas = mov.tags_do_usuario(user)
    visiveis = set(tags) if tags is not None else None
    if permitidas is not None:
        visiveis = set(permitidas) if visiveis is None else visiveis.intersection(permitidas)
    centros = await z_do_centro(session)
    params = {"saldos": "1"}
    if sku is not None:
        params["sku"] = sku
    try:
        produtos = _produtos_do_erp(await mov.ler_erp(ROTA, params))
        linhas = []
        for p in produtos:
            if (visiveis is not None and not na_cerca(p["sku"], visiveis, centros)) or (
                sku is not None and p["sku"] != sku
            ):
                continue
            if (
                not isinstance(p.get("nome"), str)
                or not {"fisico", "reserva", "disponivel"} <= p.keys()
            ):
                raise mov.ErpForaError
            saldos = {
                k: mov._num(mov._dec(p[k])) if p[k] is not None else None
                for k in ("fisico", "reserva", "disponivel")
            }
            com_saldo = saldos["disponivel"] is not None and saldos["disponivel"] > 0
            if (estoque_filter == "com" and not com_saldo) or (
                estoque_filter == "sem" and com_saldo
            ):
                continue
            linhas.append({"sku": p["sku"], "produto": p["nome"],
                           "tag": tag_para_mostrar(p["sku"], centros), **saldos})
    except mov.ErpForaError:
        raise HTTPException(503, detail={"code": "catalogo_estoque_indisponivel"}) from None
    return linhas
