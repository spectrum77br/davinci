"""Shared SKU matching helpers (nasceram com a auditoria de SKUs, Fase 9d).

M-529 (06/12/2026): a auditoria (`scan_missing_skus`, a caixa de Pendências da sub-aba Produtos
com "Fora da tabela", "Custo divergente" e "Sem anúncio", e o `find_pricing_for_product_sku` /
`build_product_lookup` que só ela usava) saiu com a sub-aba. A tabela `audit_dismissed_skus` fica
no banco. Fica aqui o que outros usam, para não duplicar o casamento por base do celular:

  * `match_pricing_to_product_keys` — the per-row wrapper (today only the
    tests use it; /sales-map and the Importação call `match_one_sku_to_keys`
    piece by piece).
    Given a list of `pricing_products` and the set of all product SKU keys
    (lowercased), returns `{pricing_product_id: set(matched_product_keys)}`.

Matching rules (per `pricing_product` root segment slug):
  - `celular`: each comma piece is treated as a *base* — products whose
    SKU equals the base or starts with `base + '.'` are matched.
    Example: pricing piece `dg078` matches products `dg078`, `dg078.pi`,
    `dg078.ra`, etc.
  - `mala` / `eletro` / others: exact case-insensitive match.
  - `catalogo`: exact match, but pieces containing `+` are skipped (catálogo
    composite SKUs only exist on the products side).
"""

from __future__ import annotations

from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    PricingProduct,
    Segment,
)


async def _load_segment_roots(session: AsyncSession) -> dict[UUID, str]:
    """Returns {segment_id: root_slug} for every segment in the taxonomy.

    Built fresh per call rather than cached across requests — the taxonomy
    table is tiny and rarely changes. Callers that need it more than once
    per request should pass the result around.
    """
    rows = (await session.execute(select(Segment))).scalars().all()
    by_id = {s.id: s for s in rows}
    out: dict[UUID, str] = {}
    for s in rows:
        cur = s
        seen: set[UUID] = set()
        while cur.parent_id and cur.id not in seen:
            seen.add(cur.id)
            parent = by_id.get(cur.parent_id)
            if parent is None:
                break
            cur = parent
        out[s.id] = cur.slug
    return out


def _dept_value(pp: PricingProduct, segment_roots: dict[UUID, str]) -> str:
    """Returns the root segment slug for a pricing_product."""
    return segment_roots.get(pp.segment_id, "")


# ---------------------------------------------------------------------------
# Shared matching helpers
# ---------------------------------------------------------------------------


def build_match_indexes(
    product_keys: Iterable[str],
) -> tuple[
    dict[str, set[str]],
    dict[str, set[str]],
    dict[str, list[tuple[str, frozenset[str]]]],
]:
    """Build the 3 indexes that `match_one_sku_to_keys` consults.

    Returns (by_exact, by_base_celular, by_base_sizes):
      * by_exact[k]            = {k}                 — lookup helper
      * by_base_celular[base]  = every k.* with that base prefix
      * by_base_sizes[base]    = list of (k, sizes-of-k) for every
                                 base.size[.size...] key (no '+')

    Same set of keys is shared across all dept rules — each rule
    consumes a subset of the indexes. Built once per request.
    """
    keys = {k.strip().lower() for k in product_keys if k}
    by_exact: dict[str, set[str]] = {}
    by_base_celular: dict[str, set[str]] = {}
    by_base_sizes: dict[str, list[tuple[str, frozenset[str]]]] = {}
    for k in keys:
        by_exact.setdefault(k, set()).add(k)
        parts = k.split(".")
        base = parts[0]
        if base:
            by_base_celular.setdefault(base, set()).add(k)
            if "+" not in k and len(parts) >= 2:
                sizes = frozenset(p for p in parts[1:] if p.isdigit())
                if sizes:
                    by_base_sizes.setdefault(base, []).append((k, sizes))
    return by_exact, by_base_celular, by_base_sizes


def match_one_sku_to_keys(
    sku_key: str,
    dept: str,
    by_exact: dict[str, set[str]],
    by_base_celular: dict[str, set[str]],
    by_base_sizes: dict[str, list[tuple[str, frozenset[str]]]],
) -> set[str]:
    """Return the bling_order item_codigo keys that count as sales for
    `sku_key`. Pure per-piece logic — caller handles comma-split,
    aggregation, and dept resolution.

    Per-dept rules:
      * celular  : base-SKU prefix wins (everything before first dot)
      * catalogo : exact only; pieces with '+' are skipped
      * mala     : exact + bidirectional kit↔piece match (see below)
      * default  : exact only

    Mala bidirectional rule (piece without '+'):
      1. exact key (if any)
      2. every key in the same base whose sizes ⊇ piece's sizes —
         single piece (b045.18) catches kits b045.X.18 / b045.18.Y;
         kit (b045.18.20) catches bigger kits b045.X.18.20.Y.
    O "Kit 6 Malas" (SKU só a base, b045) não tem tamanho no SKU: as vendas
    dele chegam às peças pela composição do Bling (services/vendas_periodo).
    Sem o fallback de componentes do af9465c desde 02/11/2026 (coluna "30d" =
    vendas do produto): o conjunto que não vendeu mostrava as malas avulsas
    da cor — "ABS 8+12+20+24" com 843 em 30 dias para 53 conjuntos vendidos.
    """
    key = (sku_key or "").strip().lower()
    if not key:
        return set()
    # Composite SKUs with '+' are zero by operator decision for both
    # catalogo and mala (the two depts that use composite pricing
    # SKUs like `b005.8.12.20.24+a075+bp003+a076`). Other depts
    # default to exact match including '+' since their composites
    # would map 1:1 in bling_orders if they existed.
    if "+" in key and dept in ("catalogo", "mala"):
        return set()
    if dept == "celular":
        return set(by_base_celular.get(key, set()))

    matched: set[str] = set(by_exact.get(key, set()))

    if dept != "mala":
        return matched

    parts = key.split(".")
    if len(parts) < 2:
        return matched
    base = parts[0]
    piece_sizes = frozenset(p for p in parts[1:] if p.isdigit())
    if not base or not piece_sizes:
        return matched

    # Bidirectional superset: any bling_order key with same base whose
    # sizes ⊇ piece's sizes. Skip self (already in matched via exact).
    for bo_key, bo_sizes in by_base_sizes.get(base, ()):
        if bo_key == key:
            continue
        if piece_sizes.issubset(bo_sizes):
            matched.add(bo_key)

    return matched


def match_pricing_to_product_keys(
    pricing_rows: Iterable[PricingProduct],
    product_keys: Iterable[str],
    segment_roots: dict[UUID, str],
) -> dict[UUID, set[str]]:
    """Returns {pricing_product_id: {matched product sku keys (lowercased)}}.

    Thin wrapper over `match_one_sku_to_keys`: builds the indexes once
    and iterates the pricing_rows × pieces grid, OR-merging per-piece
    matches. Caller dispatches by dept via `segment_roots`.
    """
    by_exact, by_base_celular, by_base_sizes = build_match_indexes(product_keys)
    out: dict[UUID, set[str]] = {}
    for pp in pricing_rows:
        dept = _dept_value(pp, segment_roots)
        matched: set[str] = set()
        for piece in (pp.sku or "").split(","):
            matched |= match_one_sku_to_keys(
                piece, dept, by_exact, by_base_celular, by_base_sizes,
            )
        if matched:
            out[pp.id] = matched
    return out


__all__ = [
    "match_pricing_to_product_keys",
    "match_one_sku_to_keys",
    "build_match_indexes",
    "_load_segment_roots",
]
