"""Estoque › aba Produtos só para consultar (05/12/2026, o dono, para o marrocos) — o servidor.

A lista Produtos de quem não é administrador: produtos e kits ativos, com o estoque de cada tag de
envio, o Total e as fotos, só das tags de estoque da pessoa. NUNCA custo, preço ou fornecedor.

De onde vem cada coisa:
  * Código, nome, categoria, kit e disponível: do ERP, o mesmo número da coluna Estoque da lista
    Produtos (erp_local/stock_consult.py, pela rede interna, como a Movimentação).
  * Cor, Produto modelo, Condição, número e tag de envio: as regras da Movimentação
    (services/estoque_movimentacao.py), com o kit sempre fora da linha do produto simples.
  * Fotos: as contagens da linha da Tabela de Preços do código (a regra do ERP, linha_do_codigo).
  * Quem vê o quê: a tag do código (sku_tags.na_cerca, a mesma dos pedidos, que já cobre os
    kits) precisa estar nas stock_tags da pessoa. M-982 (16/12/2026): e o centro de custo do
    produto, nos centros dela (services/centro_custo_acesso).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.deps.auth import user_scope
from app.erp_local.numero import numero as numero_do_codigo
from app.models import PricingProduct, User
from app.services import centro_custo_acesso
from app.services import estoque_movimentacao as mov
from app.services.importacao_estoque import ler_indice_de_linhas, linha_do_codigo
from app.services.produto_tag_envio import tags_gravadas
from app.services.sku_tags import na_cerca, z_do_centro

ROTA = "/api/erp-local/estoque-consulta"


def _produtos_do_erp(dados: dict) -> list[dict]:
    produtos = dados.get("produtos")
    if not isinstance(produtos, list) or not all(
        isinstance(p, dict) and isinstance(p.get("sku"), str) for p in produtos
    ):
        raise mov.ErpForaError
    return produtos


async def _fotos(session: AsyncSession, user: User) -> dict[str, tuple[int, int]]:
    """{id da linha da Tabela de Preços: (fotos, vídeos)}, só das que têm algum.

    M-982 (revisão, 16/12/2026): sem a cerca dos centros de custo nas linhas da Vendas
    (`centros_de_custo=False`). O Estoque cerca pelo centro do PRODUTO (o escolhido; vazio, o da
    linha; sem linha, o da categoria), e a Vendas, pela raiz da linha: o produto de centro
    escolhido Mala com a linha no Celular ficaria com 0 fotos para quem só tem Mala. Nada vaza:
    o dicionário só serve para achar a linha dos produtos que `lista` já cercou."""
    linhas = await session.execute(
        select(PricingProduct.id, PricingProduct.fotos_count, PricingProduct.videos_count).where(
            or_(PricingProduct.fotos_count > 0, PricingProduct.videos_count > 0),
            user_scope(PricingProduct, user, centros_de_custo=False),
        )
    )
    return {str(i): (int(f or 0), int(v or 0)) for i, f, v in linhas}


async def lista(session: AsyncSession, user: User) -> tuple[list[dict[str, Any]], list[str]]:
    """(linhas, tags_envio): uma linha por código, em ordem de código. ErpForaError: o ERP não
    respondeu (a tela avisa; nunca zero)."""
    tags = mov.tags_do_usuario(user)  # sem tag: 403 no_stock_tag
    produtos = _produtos_do_erp(await mov.ler_erp(ROTA, {}))
    if tags is not None:
        centros = await z_do_centro(session)
        produtos = [p for p in produtos if na_cerca(p["sku"], tags, centros)]
    # M-982 (16/12/2026): depois das tags, só os produtos dos centros de custo da pessoa (o centro
    # que a coluna Centro de custo mostra; sem centro, só o administrador). Falha: 503, nunca tudo.
    cerca = await centro_custo_acesso.da_pessoa(session, user)
    if cerca is not None:
        meus = await centro_custo_acesso.codigos_permitidos(
            session, cerca, [p["sku"] for p in produtos]
        )
        produtos = [p for p in produtos if p["sku"] in meus]
    cadastros, tags_envio = await mov._cadastros(session, [p["sku"] for p in produtos])
    gravadas = await tags_gravadas(session)
    indice = await ler_indice_de_linhas(session)
    fotos = await _fotos(session, user)

    # O kit nunca entra no grupo do produto simples, mesmo com o mesmo número (product-number.js).
    leituras = [
        (
            f"{'kit' if p.get('kit') else ''}|{numero_do_codigo(p['sku'], tags_envio)}",
            *mov.tag_do_codigo(p["sku"], p.get("categoria"), tags_envio, gravadas),
        )
        for p in produtos
    ]
    na_tag = mov.tags_no_numero(leituras)
    out: list[dict[str, Any]] = []
    for p, (chave, _, _), tag_envio in zip(produtos, leituras, na_tag, strict=True):
        sku, c = p["sku"], cadastros[p["sku"]]
        linha = linha_do_codigo(indice, sku)
        n_fotos, n_videos = fotos.get(linha or "", (0, 0))
        saldo = p.get("disponivel")
        out.append(
            {
                "sku": sku,
                "kit": bool(p.get("kit")),
                "numero": chave.split("|", 1)[1],
                "tag_envio": tag_envio,
                "nome": p.get("nome") or None,
                # M-639 (dono, 08/12/2026: "tem que ser igual"): o nome como está gravado no
                # cadastro, o mesmo texto da lista Produtos (M-647), sem limpar de novo. A busca
                # desta tela não usa a Descrição (product-consulta.js, consFiltradas).
                "descricao": p.get("nome") or None,
                "produto_modelo": c.produto_modelo,
                "cor": c.cor,
                # M-643: para a busca da tela (vazio = ""); a Descrição não muda.
                "produto_modelo_fabricante": c.produto_modelo_fabricante,
                "condicao": ", ".join(c.condicoes) or None,
                "categoria": p.get("categoria") or None,
                # O que a coluna Estoque mostra; None = o ERP não sabe o saldo ("—").
                "disponivel": None if saldo is None else mov._num(mov._dec(saldo)),
                "fotos": n_fotos,
                "videos": n_videos,
                "linha": linha if n_fotos or n_videos else None,
            }
        )
    return out, sorted({t for t in na_tag if t})
