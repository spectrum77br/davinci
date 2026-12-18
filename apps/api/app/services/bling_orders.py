"""Ingest Bling pedidos de venda from API into `bling_orders`.

Triggered by Bling webhook (`pedido.alteracao`, `pedido.alteracao.situacao`,
`pedido.exclusao`). Webhook payload only carries an order id; full order is
fetched via `GET /pedidos/vendas/{id}` and split into one row per item.

`pedido.exclusao` sets `situacao='excluido'` (soft delete — audit trail).
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    BackgroundJob,
    BackgroundJobStatus,
    BackgroundJobType,
    BlingOrder,
    Integration,
    IntegrationPlatform,
    LinkSyncStatus,
    Product,
    ProductCategory,
    ProductLink,
    Store,
)
from app.models.pedido_situacao import SITUACOES_QUE_O_BLING_VENCE, PedidoSituacaoLocal
from app.security.cipher import decrypt_json, encrypt_json
from app.services import custo_do_estoque, pedido_ajustes_locais, pedido_itens_locais
from app.services.bling_situacoes import SITUACOES_ENVIADO_ETIQUETA_STR

# Cutoff operacional (< 10h BRT = dia anterior). Webhooks/sync do Bling
# que chegam de madrugada são quase sempre re-emissão do despacho da
# véspera — sem o cutoff, esses eventos caem no dia errado da planilha.
from app.services.marketplace_shipment_check import _operational_ship_date
from app.services.marketplaces.bling import BlingClient
from app.services.reembolso_sync import sync_reembolso_for_pedido
from app.services.verificar_margem import refresh_silent as _verificar_margem_refresh_silent
from app.worker_pool import (
    get_arq_financials_pool,
    get_arq_sync_pool,
)

# em_andamento_data is the operator-facing ship-date column on the
# planilha. Stamp it in Brasília-local date — without this conversion,
# orders shipped late evening BRT would land on the next calendar day.
_BRT = ZoneInfo("America/Sao_Paulo")

# Situações que significam "despachado": etiqueta enviada — 21 (Em digitação,
# canônico desde 03/09/2026) ou 83965 (Enviado Etiqueta, legado) — ou 15
# (Atendido = agência confirmou). em_andamento_data é carimbada já na etiqueta
# — é quando o operador despacha. Antes só carimbávamos no 15, então pedidos
# parados na etiqueta ficavam com data NULL e "flutuavam" pra HOJE todo dia
# no filtro da aba (effective_date = COALESCE(em_andamento_data, hoje)).
_SHIP_STAMP_SITUACOES = ("15", *SITUACOES_ENVIADO_ETIQUETA_STR)

logger = structlog.get_logger()


def _to_dt(raw: Any) -> datetime | None:
    """Datas do Bling (ex.: `data` do pedido) vêm sem timezone e são locais
    de São Paulo. Carimbar como _BRT — não UTC: '2026-07-01' como 00:00 UTC
    vira 30/06 21h em SP e o pedido cai UM DIA ANTES em todo relatório que
    agrupa por dia/mês SP (Valuation, margem, envios). Corrigido em 2026-07-02;
    o histórico gravado errado foi normalizado pela migration 0166."""
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw
    s = str(raw).strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=_BRT)
        except ValueError:
            continue
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        # ISO sem offset explícito também é hora local de SP.
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=_BRT)
    except ValueError:
        return None


def _num(raw: Any) -> float | None:
    if raw is None or raw == "":
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _int(raw: Any) -> int | None:
    if raw is None or raw == "":
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _documento(raw: Any) -> str | None:
    """CPF/CNPJ só com dígitos (o Bling manda formatado, com pontos e traços)."""
    if raw is None:
        return None
    digitos = "".join(c for c in str(raw) if c.isdigit())
    return digitos or None


async def _resolve_store_id(
    session: AsyncSession, bling_loja_id: int | None
) -> UUID | None:
    if bling_loja_id is None:
        return None
    row = (
        await session.execute(
            select(Store.id).where(Store.bling_store_id == bling_loja_id).limit(1)
        )
    ).scalar_one_or_none()
    return row


async def _bling_client_for_user(
    session: AsyncSession, user_id: UUID
) -> BlingClient | None:
    integ = (
        await session.execute(
            select(Integration).where(
                Integration.platform == IntegrationPlatform.BLING
            ).limit(1)
        )
    ).scalar_one_or_none()
    if integ is None:
        return None
    creds = decrypt_json(integ.credentials)

    async def _persist(new_creds: dict) -> None:
        integ.credentials = encrypt_json(new_creds)
        exp = new_creds.get("expires_at")
        if exp:
            integ.token_expires_at = datetime.fromtimestamp(int(exp), tz=UTC)
        await session.commit()

    return BlingClient(creds, on_token_refresh=_persist, integration_id=integ.id)


# Pedidos Amazon chegam com transporte.contato.nome = nome da CONTA
# ("Amazon DBA", "Amazon KFA", ...), não do cliente. O nome real do
# destinatário vem em transporte.etiqueta.nome / contato.nome. Não dá pra
# inverter a precedência geral (nos demais marketplaces transporte.contato
# é o destinatário correto) — então só quando o nome é genérico da conta
# caímos pra etiqueta/contato.
# 13/10 (Eduardo): SEDEX gerado pelo Melhor Envio dentro do pedido do Bling
# grava transporte.contato = {"id": 0, "nome": "Correios"} — o DaVinci mostrava
# "Correios" como cliente. Transportadora também é nome genérico: "Correios"
# como palavra inicial; as demais só com o nome EXATO (não pegar cliente real).
_GENERIC_TRANSPORT_NAME = re.compile(
    r"^(?:amazon\b|correios\b|(?:melhor envio|jadlog|loggi|j&t express|total express"
    r"|azul cargo(?: express)?|kangu|buslog|braspress)\s*$)",
    re.IGNORECASE,
)


def _melhor_nome_destinatario(
    t_contato_nome: str | None,
    etiqueta_nome: str | None,
    buyer_nome: str | None,
) -> str | None:
    nome = (t_contato_nome or "").strip()
    if not nome or _GENERIC_TRANSPORT_NAME.match(nome):
        return (
            (etiqueta_nome or "").strip()
            or (buyer_nome or "").strip()
            or nome
            or None
        )
    return nome


def _row_from_item(
    raw_order: dict[str, Any],
    item: dict[str, Any],
    *,
    item_index: int,
    store_id: UUID | None,
    category_names_by_id: dict[int, str] | None = None,
    product_categories_by_id: dict[int, tuple[int | None, str]] | None = None,
    product_categories_by_sku: dict[str, tuple[int | None, str]] | None = None,
    em_andamento_data_final: date | None = None,
    aguardando_devolucao_data_final: date | None = None,
) -> dict[str, Any]:
    """Flatten one (order, item) pair into a `bling_orders` row dict.

    `em_andamento_data_final`: data já decidida pelo caller via
    `_next_em_andamento_data` (que conhece a situação ANTERIOR e aplica a
    regra de transição). Este helper só repassa — toda a lógica de
    transição etiqueta (21; 83965 legado) → 15 mora no caller.
    """
    loja = raw_order.get("loja") or {}
    if not isinstance(loja, dict):
        loja = {}
    categoria = (item.get("produto") or {}).get("categoria") or {}
    if not isinstance(categoria, dict):
        categoria = {}
    comissao = item.get("comissao") or {}
    if not isinstance(comissao, dict):
        comissao = {}
    produto = item.get("produto") or {}
    if not isinstance(produto, dict):
        produto = {}
    item_codigo = item.get("codigo") or produto.get("codigo")
    item_produto_id = _int(produto.get("id"))
    categoria_id = _int(categoria.get("id"))
    categoria_nome = categoria.get("descricao") or categoria.get("nome")
    if not categoria_nome and categoria_id is not None and category_names_by_id:
        categoria_nome = category_names_by_id.get(categoria_id)
    if not categoria_nome:
        product_category = None
        if item_produto_id is not None and product_categories_by_id:
            product_category = product_categories_by_id.get(item_produto_id)
        if product_category is None and item_codigo and product_categories_by_sku:
            product_category = product_categories_by_sku.get(str(item_codigo).strip().lower())
        if product_category is not None:
            fallback_category_id, categoria_nome = product_category
            if categoria_id is None:
                categoria_id = fallback_category_id

    # Marketplace fees live under `taxas` (valorBase / custoFrete / taxaComissao),
    # not at the top level. Bling populates these AFTER the marketplace settles,
    # so they may be NULL on the first webhook and arrive on a later
    # `pedido.alteracao.situacao` event. Fallback to `originaldata.taxas` (raw
    # marketplace payload preserved by Bling) if the normalized field is empty.
    taxas = raw_order.get("taxas") if isinstance(raw_order.get("taxas"), dict) else {}
    orig_taxas = (
        (raw_order.get("originaldata") or {}).get("taxas")
        if isinstance(raw_order.get("originaldata"), dict)
        else {}
    )
    if not isinstance(orig_taxas, dict):
        orig_taxas = {}

    situacao_id = (
        str(((raw_order.get("situacao") or {}) or {}).get("id"))
        if isinstance(raw_order.get("situacao"), dict)
        else (str(raw_order.get("situacao")) if raw_order.get("situacao") is not None else None)
    )
    # em_andamento_data é decidida pelo caller (upsert_order via
    # _next_em_andamento_data) e passada pronta — a regra de transição
    # etiqueta (21 / 83965 legado) -> 15 mora no caller, que conhece a
    # situação ANTERIOR.
    em_andamento_data = em_andamento_data_final

    transporte = raw_order.get("transporte") or {}
    if not isinstance(transporte, dict):
        transporte = {}
    _t_contato = transporte.get("contato") or {}
    if not isinstance(_t_contato, dict):
        _t_contato = {}
    _t_endereco = transporte.get("enderecoEntrega") or {}
    if not isinstance(_t_endereco, dict):
        _t_endereco = {}
    # Na API v3 o endereço de entrega costuma vir SÓ em transporte.etiqueta
    # (enderecoEntrega chega null) — sem esse fallback, uf/cep_destino ficam
    # vazios e regras como a restrição Apple→RJ nunca disparam.
    _t_etiqueta = transporte.get("etiqueta") or {}
    if not isinstance(_t_etiqueta, dict):
        _t_etiqueta = {}

    # Fallback to contato.nome / contato.endereco when transporte has no data.
    # Amazon orders typically have no transporte.enderecoEntrega but do have the
    # buyer's delivery address under contato.endereco.
    _buyer = raw_order.get("contato") or {}
    if not isinstance(_buyer, dict):
        _buyer = {}
    _buyer_endereco = _buyer.get("endereco") or {}
    if not isinstance(_buyer_endereco, dict):
        _buyer_endereco = {}

    def _addr(tp_field: str, buyer_field: str | None = None) -> str | None:
        return (
            _t_endereco.get(tp_field)
            or _t_etiqueta.get(tp_field)
            or _buyer_endereco.get(buyer_field or tp_field)
            or None
        )

    total_val = _num(raw_order.get("total"))
    valorbase_val = _num(
        taxas.get("valorBase") if taxas.get("valorBase") is not None
        else orig_taxas.get("valorBase")
    )
    # valorBase é a base de cálculo da comissão do marketplace. Alguns canais
    # (ex.: TikTok) não populam `taxas.valorBase` no Bling — chega 0/NULL. Nesse
    # caso usamos o `total` do pedido como base. Quando o valorBase real existe
    # (>0), ele é preservado; o fallback só age quando vem 0/NULL. Espelha o
    # COALESCE(NULLIF(valorbase,0), total) que a vw_bling_pedidos já fazia.
    if not valorbase_val:
        valorbase_val = total_val

    return {
        "bling_id": _int(raw_order.get("id")),
        "numero": str(raw_order["numero"]) if raw_order.get("numero") is not None else None,
        "numeroloja": (str(raw_order["numeroLoja"]) if raw_order.get("numeroLoja") else None),
        "numero_documento": (
            str(raw_order["numeroPedidoCompra"])
            if raw_order.get("numeroPedidoCompra") else None
        ),
        "data": _to_dt(raw_order.get("data")),
        # 17/12/2026: o 0 é valor (o pedido fake, sem produto, tem Produtos 0); só sem a chave
        # vale a outra grafia.
        "totalprodutos": _num(
            raw_order["totalProdutos"]
            if raw_order.get("totalProdutos") is not None
            else raw_order.get("totalprodutos")
        ),
        "total": total_val,
        "situacao": situacao_id,
        "em_andamento_data": em_andamento_data,
        "aguardando_devolucao_data": aguardando_devolucao_data_final,
        "loja": str(loja.get("id")) if loja.get("id") is not None else None,
        "store_id": store_id,
        "itens": raw_order.get("itens"),
        "valorbase": valorbase_val,
        "custofrete": _num(
            taxas.get("custoFrete") if taxas.get("custoFrete") is not None
            else orig_taxas.get("custoFrete")
        ),
        "taxacomissao": _num(
            taxas.get("taxaComissao") if taxas.get("taxaComissao") is not None
            else orig_taxas.get("taxaComissao")
        ),
        "item_id": _int(item.get("id")),
        "item_index": item_index,
        "itemvalor": _num(item.get("valor")),
        "item_codigo": item_codigo,
        "item_produto_id": item_produto_id,
        "item_descricao": item.get("descricao") or produto.get("nome"),
        "item_quantidade": _int(item.get("quantidade")),
        "item_desconto": _num(item.get("desconto")),
        "item_comissao_base": _num(comissao.get("base")),
        "item_comissao_valor": _num(comissao.get("valor")),
        "categoria_id": categoria_id,
        "categoria_nome": categoria_nome,
        "nome_destinatario": _melhor_nome_destinatario(
            _t_contato.get("nome"), _t_etiqueta.get("nome"), _buyer.get("nome")
        ),
        "documento_destinatario": _documento(
            _buyer.get("numeroDocumento") or _t_contato.get("numeroDocumento")
        ),
        "cep_destino": _addr("cep"),
        "endereco_destino": _addr("endereco"),
        "numero_destino": _addr("numero"),
        "complemento_destino": _addr("complemento"),
        "bairro_destino": _addr("bairro"),
        "cidade_destino": _addr("municipio"),
        "uf_destino": _addr("uf"),
    }


def _situacao_id(raw_order: dict[str, Any]) -> str | None:
    s = raw_order.get("situacao")
    if isinstance(s, dict):
        sid = s.get("id")
        return str(sid) if sid is not None else None
    return str(s) if s is not None else None


def _next_em_andamento_data(
    *,
    nova_situacao: str | None,
    situacao_antiga: str | None,
    data_existente: date | None,
    agora: datetime,
) -> date | None:
    """Decide a em_andamento_data (data operacional na planilha de Pedidos).

    - Transição **etiqueta (21 Em digitação; 83965 legado) → 15** (etiqueta
      confirmada pela agência AGORA): carimba o DIA DA CONFIRMAÇÃO,
      sobrescrevendo o provisório da etiqueta. Único caso de overwrite.
      Operação: etiqueta dia 30 + confirmação dia 31 => pedido fica no dia 31.
    - Qualquer outra transição pra 15 (15↔15 re-disparo de taxa/endereço,
      oscilação 83953→15 do Bling, etc.): PRESERVA a data existente — não
      empurra pra hoje. A condição estreita `in SITUACOES_ENVIADO_ETIQUETA_STR`
      evita o bug em que `!= "15"` (commit 1fe10b6) pegava todas as voltas
      pra 15 e re-carimbava o dia do sync.
    - 21/83965 (etiqueta enviada) sem data ainda: provisório = dia da
      etiqueta, só pra não 'flutuar' pra HOJE no filtro. Badge segue vermelho.
    - Demais (6 Em aberto etc.): mantém o que houver (normalmente NULL).
    """
    if nova_situacao == "15" and situacao_antiga in SITUACOES_ENVIADO_ETIQUETA_STR:
        return _operational_ship_date(agora)
    if data_existente is not None:
        return data_existente
    if nova_situacao in _SHIP_STAMP_SITUACOES:
        return _operational_ship_date(agora)
    return None


_SITUACAO_AGUARDANDO_DEVOLUCAO = "83957"


def _next_aguardando_devolucao_data(
    *,
    nova_situacao: str | None,
    situacao_antiga: str | None,
    data_existente: date | None,
    agora: datetime,
) -> date | None:
    """Decide a aguardando_devolucao_data (aba Acompanhamento de Devoluções).

    Mesma forma da `_next_em_andamento_data` (retorno = valor a GRAVAR;
    None = "não tenho info, não mexe" — nunca significa "limpa"):

    - ENTRADA em 83957 (situação anterior era outra): carimba o dia de HOJE
      (fuso SP). Re-entrada re-carimba — é uma devolução nova do mesmo pedido.
    - Qualquer outro caso com data existente: PRESERVA (a data NÃO é limpa
      quando o pedido sai da situação — trilha histórica).
    - Já em 83957 sem data (pedido que o backfill da migration 0236 não viu):
      carimba hoje como aproximação.
    """
    if (
        nova_situacao == _SITUACAO_AGUARDANDO_DEVOLUCAO
        and situacao_antiga != _SITUACAO_AGUARDANDO_DEVOLUCAO
    ):
        return agora.astimezone(_BRT).date()
    if data_existente is not None:
        return data_existente
    if nova_situacao == _SITUACAO_AGUARDANDO_DEVOLUCAO:
        return agora.astimezone(_BRT).date()
    return None


# Idade máxima do `bling_cost_price` aceita ao criar um pedido. Acima disso,
# a ingestão re-busca o `precoCusto` no Bling para os SKUs do pedido — assim o
# pedido nasce com o custo correto mesmo se o cron diário tiver perdido a janela.
_COST_INGEST_MAX_AGE = timedelta(hours=3)


async def _cost_price_by_sku(
    session: AsyncSession,
    skus: set[str],
    *,
    client: "BlingClient | None" = None,
    max_age: timedelta = _COST_INGEST_MAX_AGE,
) -> dict[str, float]:
    """Custo unitário p/ snapshot do pedido = o Custo do Estoque › Produtos
    (11/12/2026, services/custo_do_estoque); para o que ele não resolve,
    `products.bling_cost_price` (custo sincronizado do Bling), não `cost_price`.

    Quando `client` é fornecido (caminho de ingestão), os SKUs cujo custo
    local está velho (`bling_cost_synced_at` NULL ou além de `max_age`) são
    re-buscados no Bling AGORA: atualiza `products.bling_cost_price` +
    `bling_cost_synced_at` e usa o valor fresco no carimbo. Sem `client`
    (ou se o Bling falhar), cai no valor já gravado — nunca quebra o ingest."""
    if not skus:
        return {}
    rows = (
        await session.execute(
            select(
                Product.sku,
                Product.bling_cost_price,
                Product.bling_cost_synced_at,
            ).where(Product.sku.in_(skus))
        )
    ).all()
    cost: dict[str, float] = {
        sku: float(c) for sku, c, _ in rows if c is not None
    }

    if client is not None:
        now = datetime.now(UTC)
        fresh_enough: set[str] = set()
        for sku, c, synced_at in rows:
            if (
                c is not None
                and synced_at is not None
                and (now - synced_at) <= max_age
            ):
                fresh_enough.add(sku)
        stale = skus - fresh_enough
        if stale:
            try:
                fresh = await client.cost_by_skus(stale)
            except Exception as e:  # noqa: BLE001
                logger.warning("cost_ingest_refresh_failed", err=str(e))
                fresh = {}
            for sku, new_cost in fresh.items():
                cost[sku] = new_cost
                await session.execute(
                    update(Product)
                    .where(Product.sku == sku)
                    .values(
                        bling_cost_price=new_cost,
                        bling_cost_synced_at=now,
                    )
                )
    # 11/12/2026 (Marco): o carimbo segue o Custo do Estoque › Produtos — o simples pelo custo
    # dele lá, o kit pela soma das peças; o que o Estoque não resolve fica o do Bling, acima
    # (services/custo_do_estoque).
    for sku, do_estoque in (await custo_do_estoque.custos_dos_codigos(session, skus)).items():
        cost[sku] = float(do_estoque)
    return cost


async def _category_names_by_bling_id(
    session: AsyncSession, category_ids: set[int]
) -> dict[int, str]:
    if not category_ids:
        return {}
    rows = (
        await session.execute(
            select(
                ProductCategory.bling_category_id,
                ProductCategory.name,
            ).where(ProductCategory.bling_category_id.in_(category_ids))
        )
    ).all()
    return {int(category_id): name for category_id, name in rows}


async def _product_categories_by_item(
    session: AsyncSession, itens: list[Any]
) -> tuple[dict[int, tuple[int | None, str]], dict[str, tuple[int | None, str]]]:
    product_ids: set[int] = set()
    sku_keys: set[str] = set()
    for item in itens:
        if not isinstance(item, dict):
            continue
        produto = item.get("produto") or {}
        if not isinstance(produto, dict):
            produto = {}
        product_id = _int(produto.get("id"))
        if product_id is not None:
            product_ids.add(product_id)
        sku = item.get("codigo") or produto.get("codigo")
        if sku is not None:
            sku_key = str(sku).strip().lower()
            if sku_key:
                sku_keys.add(sku_key)

    if not product_ids and not sku_keys:
        return {}, {}

    category_rows = (
        await session.execute(
            select(ProductCategory.bling_category_id, ProductCategory.name)
        )
    ).all()
    category_by_id = {
        str(category_id): (int(category_id), name)
        for category_id, name in category_rows
    }
    category_by_name = {
        name.strip().lower(): (int(category_id), name)
        for category_id, name in category_rows
    }

    filters = []
    if product_ids:
        filters.append(Product.bling_product_id.in_(product_ids))
    if sku_keys:
        filters.append(func.lower(func.btrim(Product.sku)).in_(sku_keys))

    product_rows = (
        await session.execute(
            select(
                Product.bling_product_id,
                Product.sku,
                Product.category,
            ).where(or_(*filters))
        )
    ).all()
    by_product_id: dict[int, tuple[int | None, str]] = {}
    by_sku: dict[str, tuple[int | None, str]] = {}
    for product_id, sku, raw_category in product_rows:
        if raw_category is None:
            continue
        category = str(raw_category).strip()
        if not category:
            continue
        resolved = category_by_id.get(category) or category_by_name.get(category.lower())
        if resolved is None and not category.isdigit():
            resolved = (None, category)
        if resolved is None:
            continue
        if product_id is not None:
            by_product_id[int(product_id)] = resolved
        if sku is not None:
            sku_key = str(sku).strip().lower()
            if sku_key:
                by_sku[sku_key] = resolved
    return by_product_id, by_sku


def _normalize_new_itens(itens: list[Any]) -> list[tuple[str, int, float]]:
    out: list[tuple[str, int, float]] = []
    for it in itens:
        if not isinstance(it, dict):
            continue
        produto = it.get("produto") if isinstance(it.get("produto"), dict) else {}
        codigo = it.get("codigo") or produto.get("codigo") or ""
        qty = _int(it.get("quantidade")) or 0
        valor = _num(it.get("valor")) or 0.0
        out.append((str(codigo).strip(), qty, float(valor)))
    return sorted(out)


async def _existing_itens_signature(
    session: AsyncSession, bling_id: int
) -> list[tuple[str, int, float]]:
    rows = (
        await session.execute(
            select(
                BlingOrder.item_codigo,
                BlingOrder.item_quantidade,
                BlingOrder.itemvalor,
            ).where(BlingOrder.bling_id == bling_id)
        )
    ).all()
    return sorted(
        (
            ((codigo or "").strip(), int(qty or 0), float(valor or 0))
            for codigo, qty, valor in rows
        )
    )


async def upsert_order(
    session: AsyncSession,
    raw_order: dict[str, Any],
    *,
    client: "BlingClient | None" = None,
    lido_em: datetime | None = None,
) -> int:
    """Persist a Bling order. Strategy:
    - full replace (situacao=6, pedido novo, ou itens diferentes): snapshot
      `preco_custo` from `products.bling_cost_price` para CADA item — todo
      pedido que entra carimba o custo, em qualquer situacao.
    - itens inalterados vs. DB (não-6): só UPDATE `situacao` (preserva
      preco_custo, taxas_checked_at, etc.), evitando re-stamp desnecessário.

    `lido_em` = quando saiu o GET que trouxe `raw_order` (o ingest do aviso diz): o histórico de
    situação (M-173) não toma por troca de fora a leitura que saiu antes de uma troca do DaVinci.
    """
    bling_id = _int(raw_order.get("id"))
    if bling_id is None:
        return 0

    situacao = _situacao_id(raw_order)

    # Os itens que o DaVinci pôs no pedido e que a conta de origem não conhece (o brinde,
    # 11/12/2026) entram no fim, toda vez: esta gravação reescreve o pedido pelo que a conta
    # devolveu, e sem isto o item sumiria daqui (e do Estoque, que reserva pelos itens do espelho).
    # Antes deles, o que o Alterar e a lixeira do painel do pedido mudaram num item vendido
    # (11/12/2026): a conta continua com o item como foi vendido, e esta gravação desfaria a
    # mudança. Refeitas aqui, na ordem, o pedido fica como o DaVinci o deixou.
    ajustes = await pedido_ajustes_locais.do_pedido(session, bling_id)
    if ajustes:
        raw_order = pedido_ajustes_locais.aplicar(raw_order, ajustes)
    locais = await pedido_itens_locais.do_pedido(session, bling_id)
    pinos_locais = pedido_itens_locais.pinos_de(locais)
    if locais:
        raw_order = pedido_itens_locais.com_os_itens(
            raw_order, [pedido_itens_locais.como_item(x) for x in locais]
        )

    itens = raw_order.get("itens") or []
    if not isinstance(itens, list):
        itens = []

    # Estado anterior do pedido (pra decidir em_andamento_data). situacao_antiga
    # distingue etiqueta (21; 83965 legado)→15 (etiqueta confirmada agora =>
    # carimba dia da confirmação; único caso de overwrite) de qualquer outra
    # volta pra 15 (oscilação Bling 15↔83953 etc. => preserva).
    # data_existente = ship-date já gravado.
    # item_index, item_codigo e status (17/12/2026): a linha sem código decidida `Aprovado` (o pino
    # do pedido que a lixeira deixou sem produto) que um produto volte a ocupar sai do pino, mais abaixo.
    # M-1011 (17/12/2026): a marca da situação dona no DaVinci (pedido_situacao_local) vem na
    # MESMA consulta, por subconsulta pela chave: nenhuma ida a mais ao banco. Tabela vazia (hoje)
    # = None em toda linha, e o pedido segue o caminho de sempre. Lida pelo nome (marca_local).
    marca_local = (
        select(PedidoSituacaoLocal.situacao)
        .where(PedidoSituacaoLocal.bling_id == bling_id)
        .scalar_subquery()
        .label("marca_local")
    )
    prev_rows = (
        await session.execute(
            select(
                BlingOrder.situacao,
                BlingOrder.em_andamento_data,
                BlingOrder.aguardando_devolucao_data,
                BlingOrder.item_index,
                BlingOrder.item_codigo,
                BlingOrder.status,
                marca_local,
            )
            .where(BlingOrder.bling_id == bling_id)
        )
    ).all()
    existing_count = len(prev_rows)
    situacao_antiga = prev_rows[0][0] if prev_rows else None
    marca = prev_rows[0].marca_local if prev_rows else None
    pelas_pecas = False
    pela_marca = False
    if prev_rows:
        # M-834 (13/12/2026): o pedido com peça lançada pela janela do Pedidos tem a situação do
        # DaVinci (a pior das peças, services/devolucao_pecas); o Bling não troca e não vira
        # "Fora do DaVinci". Vem das peças (não do espelho lido acima): uma releitura que leu o
        # espelho antes do Salvar não deixa o pedido voltar para Aguardando. Pedido sem peça
        # gravada (None): igual a hoje. O resto do pedido segue a releitura.
        from app.services.devolucao_pecas import situacao_pelas_pecas

        pela_peca = await situacao_pelas_pecas(session, raw_order.get("numero"), bling_id)
        if pela_peca is not None:
            pelas_pecas = True
            if str(situacao) != str(pela_peca):
                logger.info(
                    "bling_order_situacao_pecas_no_davinci",
                    bling_id=bling_id,
                    no_bling=situacao,
                    no_davinci=pela_peca,
                )
            situacao = str(pela_peca)
            raw_order = {**raw_order, "situacao": {"id": int(pela_peca)}}
    if prev_rows and not pelas_pecas and marca is not None:
        # M-1011 (17/12/2026): a situação dona no DaVinci (situacao_local.mudar, que ninguém chama
        # ainda). Cancelado (12) e Verificar Cancelamento (83962) do Bling vencem: a marca sai e o
        # pedido segue o caminho de hoje ("Fora do DaVinci"). Qualquer outra: vale a marca, no
        # raw_order e no espelho, sem linha de fora (o Bling não desfaz o que o DaVinci mudou). As
        # peças da devolução (acima) vencem a marca.
        if _int(situacao) in SITUACOES_QUE_O_BLING_VENCE:
            from app.services import situacao_local

            await situacao_local.apagar(session, bling_id)
            logger.info(
                "bling_order_situacao_local_apagada",
                bling_id=bling_id,
                no_bling=situacao,
                no_davinci=marca,
            )
        else:
            pela_marca = True
            if str(situacao) != str(marca):
                logger.info(
                    "bling_order_situacao_local_no_davinci",
                    bling_id=bling_id,
                    no_bling=situacao,
                    no_davinci=marca,
                )
            situacao = str(marca)
            raw_order = {**raw_order, "situacao": {"id": int(marca)}}
    if prev_rows and not pelas_pecas and not pela_marca:
        # M-173 (29/11/2026): troca feita FORA do DaVinci (pessoa na tela do Bling ou
        # integração) vira uma linha "Fora do DaVinci" no histórico de situação do pedido — a
        # do próprio DaVinci já está lá (update_order_situacao) e não duplica. Pedido novo não
        # gera linha. Erro do histórico nunca derruba esta gravação: a leitura vai num SAVEPOINT
        # e a linha de fora numa sessão própria, com commit curto (a troca do DaVinci a enxerga
        # antes do commit desta transação).
        from app.services.pedido_situacao_historico import registrar_troca_fora

        await registrar_troca_fora(
            session,
            bling_id=bling_id,
            numero=raw_order.get("numero"),
            situacao_antiga=situacao_antiga,
            situacao_nova=situacao,
            lido_em=lido_em,
        )
    data_existente = next((r[1] for r in prev_rows if r[1] is not None), None)
    nova_data = _next_em_andamento_data(
        nova_situacao=situacao,
        situacao_antiga=situacao_antiga,
        data_existente=data_existente,
        agora=datetime.now(UTC),
    )
    # Data de entrada em Aguardando Devolução (aba Acompanhamento) — mesma
    # mecânica da em_andamento_data: decidida aqui, repassada aos dois caminhos.
    dev_data_existente = next((r[2] for r in prev_rows if r[2] is not None), None)
    nova_data_devolucao = _next_aguardando_devolucao_data(
        nova_situacao=situacao,
        situacao_antiga=situacao_antiga,
        data_existente=dev_data_existente,
        agora=datetime.now(UTC),
    )

    # Non-6 + existing rows + itens unchanged → narrow UPDATE only.
    if situacao != "6" and existing_count > 0:
        new_sig = _normalize_new_itens(itens)
        old_sig = await _existing_itens_signature(session, bling_id)
        if new_sig == old_sig:
            values: dict[str, Any] = {"situacao": situacao}
            # em_andamento_data decidida por _next_em_andamento_data: só a
            # transição 21/83965→15 sobrescreve (dia da confirmação); demais
            # voltas pra 15 (oscilação Bling) preservam; 21/83965 sem data ganha
            # provisório (dia da etiqueta) pra não flutuar pra hoje no filtro.
            if nova_data is not None:
                values["em_andamento_data"] = nova_data
            if nova_data_devolucao is not None:
                values["aguardando_devolucao_data"] = nova_data_devolucao
            # Backfill address data for orders synced before migrations 0088/0094.
            # Prefer transporte.enderecoEntrega; fall back to contato.endereco
            # (Amazon and some other marketplaces omit transporte address).
            _tp = raw_order.get("transporte") or {}
            _tp = _tp if isinstance(_tp, dict) else {}
            _ct = _tp.get("contato") or {}
            _en = _tp.get("enderecoEntrega") or {}
            # v3 entrega o endereço em transporte.etiqueta (enderecoEntrega
            # vem null) — mesma cadeia de fallback do parse principal.
            _et = _tp.get("etiqueta") or {}
            _ct = _ct if isinstance(_ct, dict) else {}
            _en = _en if isinstance(_en, dict) else {}
            _et = _et if isinstance(_et, dict) else {}
            _buyer = raw_order.get("contato") or {}
            _buyer = _buyer if isinstance(_buyer, dict) else {}
            _ben = _buyer.get("endereco") or {}
            _ben = _ben if isinstance(_ben, dict) else {}

            def _v(tp_f: str, buyer_f: str | None = None) -> str | None:
                return (
                    _en.get(tp_f)
                    or _et.get(tp_f)
                    or _ben.get(buyer_f or tp_f)
                    or None
                )

            nome = _melhor_nome_destinatario(
                _ct.get("nome"), _et.get("nome"), _buyer.get("nome")
            )
            if nome:
                values["nome_destinatario"] = nome
            # Backfill do CPF/CNPJ (migration 0215): cada webhook de mudança de
            # situação preenche os pedidos antigos, sem varredura em massa.
            doc = _documento(
                _buyer.get("numeroDocumento") or _ct.get("numeroDocumento")
            )
            if doc:
                values["documento_destinatario"] = doc
            for col, tp_f, buyer_f in [
                ("cep_destino", "cep", None),
                ("endereco_destino", "endereco", None),
                ("numero_destino", "numero", None),
                ("complemento_destino", "complemento", None),
                ("bairro_destino", "bairro", None),
                ("cidade_destino", "municipio", None),
                ("uf_destino", "uf", None),
            ]:
                val = _v(tp_f, buyer_f)
                if val:
                    values[col] = val
            await session.execute(
                update(BlingOrder)
                .where(BlingOrder.bling_id == bling_id)
                .values(**values)
            )
            return existing_count

    loja = raw_order.get("loja") or {}
    bling_loja_id = _int(loja.get("id")) if isinstance(loja, dict) else None
    store_id = await _resolve_store_id(session, bling_loja_id)

    # Snapshot unit cost from products.bling_cost_price em QUALQUER situacao —
    # todo pedido que entra carimba o custo (antes só situacao=6, então pedidos
    # criados direto em outra situacao ficavam com preco_custo NULL). Re-ingest
    # com itens iguais não passa por aqui (narrow UPDATE acima preserva o valor).
    cost_by_sku: dict[str, float] = {}
    category_ids: set[int] = set()
    if itens:
        skus: set[str] = set()
        for it in itens:
            if not isinstance(it, dict):
                continue
            raw_sku = it.get("codigo") or (it.get("produto") or {}).get("codigo")
            if raw_sku is None:
                continue
            s = str(raw_sku).strip()
            if s:
                skus.add(s)
        cost_by_sku = await _cost_price_by_sku(session, skus, client=client)
    for it in itens:
        if not isinstance(it, dict):
            continue
        produto = it.get("produto") or {}
        if not isinstance(produto, dict):
            continue
        categoria = produto.get("categoria") or {}
        if not isinstance(categoria, dict):
            continue
        categoria_id = _int(categoria.get("id"))
        if categoria_id is not None:
            category_ids.add(categoria_id)
    category_names_by_id = await _category_names_by_bling_id(session, category_ids)
    (
        product_categories_by_id,
        product_categories_by_sku,
    ) = await _product_categories_by_item(session, itens)

    rows: list[dict[str, Any]] = []
    if not itens:
        # Order with no items — keep one summary row at item_index=0.
        row = _row_from_item(
            raw_order,
            {},
            item_index=0,
            store_id=store_id,
            category_names_by_id=category_names_by_id,
            product_categories_by_id=product_categories_by_id,
            product_categories_by_sku=product_categories_by_sku,
            em_andamento_data_final=nova_data,
            aguardando_devolucao_data_final=nova_data_devolucao,
        )
        row["preco_custo"] = None
        rows.append(row)
    else:
        for idx, item in enumerate(itens):
            if not isinstance(item, dict):
                continue
            row = _row_from_item(
                raw_order,
                item,
                item_index=idx,
                store_id=store_id,
                category_names_by_id=category_names_by_id,
                product_categories_by_id=product_categories_by_id,
                product_categories_by_sku=product_categories_by_sku,
                em_andamento_data_final=nova_data,
                aguardando_devolucao_data_final=nova_data_devolucao,
            )
            sku = (row.get("item_codigo") or "").strip() if row.get("item_codigo") else None
            row["preco_custo"] = cost_by_sku.get(sku) if sku else None
            rows.append(row)

    if not rows:
        return 0

    # Upsert por (bling_id, item_index) em vez de DELETE+INSERT: preserva
    # bling_orders.id entre re-ingests. O uuid4 trocava a cada re-ingest e
    # defasava o PK guardado no snapshot verificar_margem — causando
    # bling_order_not_found na página de margens. A UNIQUE (bling_id,
    # item_index) (migration 0111) também serializa webhooks concorrentes
    # que antes geravam linhas duplicadas. id é gerado aqui (não via default
    # do ORM) porque pg_insert não dispara defaults Python; na colisão o id
    # NÃO entra no SET, então o id existente é preservado. Colunas fora de
    # _row_from_item (status, observacao, aprovado_por, entregue_at, …) também
    # ficam de fora do SET e são preservadas — antes o DELETE+INSERT as perdia.
    for row in rows:
        row["id"] = uuid4()
    stmt = pg_insert(BlingOrder).values(rows)
    # em_andamento_data usa COALESCE(nova, velha) pra NUNCA sobrescrever
    # valor existente com NULL. `_next_em_andamento_data` é a fonte de
    # verdade: quando devolve uma data, é uma decisão legítima (incluindo
    # overwrite 21/83965→15); quando devolve None, NÃO é "limpa a data" e
    # sim "não tenho info, não mexe". Ordem importa — `coalesce(excluded,
    # table)` pega a nova se não-NULL, senão preserva a velha. Inverter
    # quebraria o overwrite legítimo.
    # Sem este fix: 774 pedidos em prod 22-30/05 tiveram em_andamento_data
    # nullada (situações 83953/83957/545902). Camada redundante com o
    # trigger DB `bling_orders_protect_data` — defesa em profundidade.
    protected_cols = {"em_andamento_data", "aguardando_devolucao_data"}
    stmt = stmt.on_conflict_do_update(
        index_elements=["bling_id", "item_index"],
        set_={
            col: (
                func.coalesce(getattr(stmt.excluded, col), getattr(BlingOrder, col))
                if col in protected_cols
                else getattr(stmt.excluded, col)
            )
            for col in rows[0]
            if col not in ("id", "bling_id", "item_index")
        },
    )
    await session.execute(stmt)

    # Remove itens que saíram do pedido (existiam antes, não vieram agora),
    # sem tocar nos ids dos que permanecem.
    kept_item_index = [row["item_index"] for row in rows]
    await session.execute(
        delete(BlingOrder).where(
            BlingOrder.bling_id == bling_id,
            BlingOrder.item_index.notin_(kept_item_index),
        )
    )

    # 17/12/2026: o pino `Aprovado` do pedido sem produto não passa para o produto que volte a
    # ocupar a linha (a conta ganhou outro produto, o código mudou nela): a linha fica sem decisão
    # e a Margem a lê de novo. Antes dos pinos do item local, que valem para ele.
    if itens:
        vazias = [
            r.item_index for r in prev_rows if r.item_codigo is None and r.status == "Aprovado"
        ]
        if vazias:
            await pedido_ajustes_locais.soltar_pino_sem_produto(
                session, bling_id, rows[0].get("numero"), vazias
            )

    # A linha do item local nasce com a decisão da Margem que o item traz (o brinde: Aprovado).
    await pedido_itens_locais.aplicar_pinos(session, bling_id, itens, pinos_locais)
    # 17/12/2026: o pedido que a lixeira deixou sem produto (o pedido fake): a linha do pedido,
    # sem código, não vai para a Margem como "sem categoria" (o robô o seguraria na conta).
    if not itens and ajustes:
        await pedido_ajustes_locais.aplicar_pino_sem_produto(
            session, bling_id, rows[0].get("numero"), ajustes
        )

    # Re-aplica o reembolso dos refunds CONFERIDOS deste pedido. A coluna
    # `reembolso` não vem do Bling (não está em _row_from_item), então o upsert
    # acima não a toca na colisão e linhas novas nascem com 0 (server_default).
    # Sem isto, o 1º ingest de um pedido que já tinha refund lançado — ou um
    # re-ingest que cria item_index novo — perderia o reembolso até alguém
    # reeditar o refund. Idempotente; o caller commita logo em seguida e então
    # refaz o snapshot verificar_margem por bling_id.
    await sync_reembolso_for_pedido(session, rows[0].get("numero"))

    return len(rows)


async def mark_order_excluido(
    session: AsyncSession,
    bling_order_id: int,
) -> int:
    """Soft-delete: stamp `situacao='excluido'` across all rows of the order."""
    rows = (
        await session.execute(
            select(BlingOrder).where(BlingOrder.bling_id == bling_order_id)
        )
    ).scalars().all()
    for r in rows:
        r.situacao = "excluido"
    return len(rows)


async def _resolve_local_product(
    session: AsyncSession,
    *,
    sku: str | None,
    bling_product_id: int | None,
) -> Product | None:
    if sku:
        p = (
            await session.execute(
                select(Product).where(Product.sku == sku).limit(1)
            )
        ).scalar_one_or_none()
        if p is not None:
            return p
    if bling_product_id is not None:
        p = (
            await session.execute(
                select(Product).where(
                    Product.bling_product_id == bling_product_id
                ).limit(1)
            )
        ).scalar_one_or_none()
        if p is not None:
            return p
        link = (
            await session.execute(
                select(ProductLink).where(
                    ProductLink.platform == IntegrationPlatform.BLING,
                    ProductLink.external_id == str(bling_product_id),
                ).limit(1)
            )
        ).scalar_one_or_none()
        if link is not None:
            return await session.get(Product, link.product_id)
    return None


async def _enqueue_stock_refresh_for_order(
    session: AsyncSession,
    *,
    raw_order: dict[str, Any],
    user_id: UUID,
) -> list[tuple[UUID, UUID, list[str]]]:
    """For each item in the order, resolve local Product and create a
    SYNC_PRODUCT BackgroundJob so the stock refresh shows up in the jobs UI."""
    itens = raw_order.get("itens") or []
    if not isinstance(itens, list):
        return []
    seen_products: set[UUID] = set()
    jobs: list[tuple[UUID, UUID, list[str]]] = []
    for item in itens:
        if not isinstance(item, dict):
            continue
        produto = item.get("produto") or {}
        if not isinstance(produto, dict):
            produto = {}
        sku_raw = item.get("codigo") or produto.get("codigo")
        sku = (str(sku_raw).strip() or None) if sku_raw is not None else None
        bling_pid = _int(produto.get("id"))
        product = await _resolve_local_product(
            session, sku=sku, bling_product_id=bling_pid
        )
        if product is None or product.id in seen_products:
            continue
        seen_products.add(product.id)
        links = (
            await session.execute(
                select(ProductLink).where(
                    ProductLink.product_id == product.id,
                    ProductLink.morto_desde.is_(None),
                    ProductLink.last_sync_status.in_(
                        [
                            LinkSyncStatus.OK,
                            LinkSyncStatus.PENDING,
                            LinkSyncStatus.REQUIRES_REVIEW,
                        ]
                    ),
                )
            )
        ).scalars().all()
        link_ids = [str(link.id) for link in links]
        job = BackgroundJob(
            type=BackgroundJobType.SYNC_PRODUCT,
            status=BackgroundJobStatus.PENDING,
            created_by=user_id,
            total=len(link_ids),
            payload={
                "trigger": "bling_pedido",
                "bling_order_id": _int(raw_order.get("id")),
                "product_id": str(product.id),
                "link_ids": link_ids,
                "sku": sku,
            },
        )
        session.add(job)
        await session.flush()
        jobs.append((job.id, product.id, link_ids))
    return jobs


# Eventos de RE-SYNC de pedido já existente: pulam o refresh per-ingest do
# snapshot verificar_margem. Eram o grosso do backlog do worker e cada um
# custava ~6s no refresh (serializado por advisory lock → teto de ~10/min).
# Sem o refresh processam a ~30/min e a fila não acumula. As mudanças de status
# deles chegam ao snapshot via rebuild_all — no load da página /margem (throttle
# 5min) e pelo cron verificar_margem_snapshot (30min, cobre período ocioso).
# Pedidos NOVOS (order.created/daily_backfill/manual_resync/None) seguem com
# refresh imediato → aparecem na Margem na hora.
_DEFER_MARGEM_REFRESH_EVENTS = frozenset(
    {"order.updated", "safety_net", "period_sync"}
)


async def run_ingest_bling_order(
    session: AsyncSession,
    *,
    bling_order_id: int,
    user_id: UUID,
    event: str | None,
) -> dict[str, Any]:
    """Worker entrypoint. Fetches order from Bling and upserts (or marks excluded).
    For non-exclusion events, also enqueues a SYNC_PRODUCT job per matched SKU
    so the sale-driven stock refresh is visible in the jobs UI."""
    if event in ("pedido.exclusao", "order.deleted"):
        n = await mark_order_excluido(session, bling_order_id)
        await session.commit()
        await _verificar_margem_refresh_silent(session, bling_id=bling_order_id)
        logger.info(
            "bling_order_excluido", bling_order_id=bling_order_id, rows=n
        )
        return {"ok": True, "rows": n, "deleted": True}

    client = await _bling_client_for_user(session, user_id)
    if client is None:
        logger.warning(
            "bling_order_ingest_no_integration",
            bling_order_id=bling_order_id,
            user_id=str(user_id),
        )
        return {"ok": False, "error": "no_bling_integration"}

    # M-173: quando o GET saiu (o histórico de situação reconhece a leitura que saiu antes de
    # uma troca do DaVinci, ex. o aviso do 9 na volta 83955 → 9 → 6, e não a grava como de fora).
    lido_em = datetime.now(UTC)
    raw = await client.get_order(bling_order_id)
    if not raw:
        # Fetch vazio num evento de pedido REAL (criação/alteração — exclusão
        # já foi tratada acima) é quase sempre um soluço transitório do Bling.
        # Antes retornávamos ok:False: o job "terminava com sucesso" e o pedido
        # NUNCA entrava — perda silenciosa recuperada só pelo backfill diário.
        # Levantar erro deixa o arq re-tentar e, esgotados os retries, o
        # BackgroundJob durável fica FAILED e o ingest_orders_retry_sweep
        # re-dirige (com teto de tentativas). Se o pedido de fato não existe no
        # Bling, o sweep para no teto e o backfill diário — que casa contra a
        # listagem do Bling — nunca o ressuscita.
        logger.warning(
            "bling_order_ingest_empty", bling_order_id=bling_order_id
        )
        raise RuntimeError(f"bling_order_empty:{bling_order_id}")

    n = await upsert_order(session, raw, client=client, lido_em=lido_em)
    jobs = await _enqueue_stock_refresh_for_order(
        session, raw_order=raw, user_id=user_id
    )
    await session.commit()
    # Re-syncs pulam o refresh (propagado por rebuild_all da página/cron);
    # pedidos novos refrescam na hora. Ver _DEFER_MARGEM_REFRESH_EVENTS.
    if event not in _DEFER_MARGEM_REFRESH_EVENTS:
        await _verificar_margem_refresh_silent(session, bling_id=bling_order_id)

    try:
        # Fila dedicada (davinci_financials): isola o financeiro real — lento e
        # rate-limited — do ingest de pedido, que mora na fila default. Sem
        # isso o financeiro afogava o ingest no mesmo worker e o backlog
        # explodia (ver worker_pool.ARQ_FINANCIALS_QUEUE).
        fin_pool = await get_arq_financials_pool()
        arq = await fin_pool.enqueue_job(
            "sync_marketplace_financials_for_order_run",
            int(bling_order_id),
            "webhook",
        )
        logger.info(
            "bling_order_financial_sync_enqueued",
            bling_order_id=bling_order_id,
            arq_job_id=arq.job_id if arq is not None else None,
        )
    except Exception as e:  # noqa: BLE001
        logger.warning(
            "bling_order_financial_sync_enqueue_failed",
            bling_order_id=bling_order_id,
            err=str(e)[:500],
        )

    if jobs:
        # Fila dedicada de sync (davinci_sync): o push de estoque por produto
        # sai do refresh de estoque do pedido, isolado do ingest na default.
        pool = await get_arq_sync_pool()
        for job_id, product_id, link_ids in jobs:
            arq = await pool.enqueue_job(
                "sync_product_run",
                str(job_id),
                str(user_id),
                str(product_id),
                link_ids or None,
            )
            if arq is not None:
                job = await session.get(BackgroundJob, job_id)
                if job is not None:
                    job.arq_job_id = arq.job_id
        await session.commit()

    logger.info(
        "bling_order_ingested",
        bling_order_id=bling_order_id,
        bling_event=event,
        rows=n,
        refresh_jobs=len(jobs),
    )
    return {
        "ok": True,
        "rows": n,
        "deleted": False,
        "refresh_jobs": len(jobs),
    }
