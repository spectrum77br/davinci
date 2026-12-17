"""Produtos 2 › Anúncios (M-161/M-162) and Produto x Anúncio (M-164), from DaVinci's copy.

The rows come from the copy (`reference_rows`): one per live link of an account that is not
archived (Bling out), one more per variation DaVinci read at the store (`variacoes`, M-157) with no
link on its key, and, while an account has no variation kept yet, its listings read in the last 30
days with no live link (`sem_vinculo_lista`, stage (a) of M-161). Never the same key twice. Out:
archived accounts, Bling, dead links and their variations, variations gone from the store
(`sumiu_em`) with their links, TikTok drafts and failures.

Situação has five values (M-812, 12/12/2026: "Avulso" is gone; "Produto não encontrado" and
"Anúncio desativado" are new). "Vinculado" is a live link to a product that was not excluded
(inactive, outside the ERP and SKU-different ones get stock). The rest has no live link, or its
product was excluded (the listing gets 0), and `_not_linked` says what is left to do with it: "Sem
vínculo" (somebody has to look: a person undid its link by hand, an active product has its code,
its code is not known yet because its variations were not read, or it is a generic SKU of the
loose-item listings, "xx" and a number — "Avulso" until 12/12), "Anúncio desativado" (one of those,
but the store has it deactivated: `_deactivated`), "Produto não encontrado" (product excluded in
Bling, or no active product with that code: the screen does not name Bling) and "Nada a vincular"
(nothing to do with it now; `motivo` says why: ended at the store, not published at Magalu, no code
at the store). "Produto não encontrado" and "Nada a vincular" stay out of the list unless the
Situação filter asks for them (`produto_nao_encontrado`, `nada_a_vincular`; the old keys are still
accepted: `sem_produto`, the key of both until 30/11, and `avulso`, now "Sem vínculo"), and
`fora_da_lista` counts the ones left out (`fora_por_situacao`, each one).
"Organizar" is gone: `listing_hidden` stays as it is, but hides nothing any more.

Nothing here writes: links and the stock cap are DaVinci's, through its own routes. M-709
(10/12/2026): with `estoque_de_venda` (the screen of M-710 asks for it), "Estoque produto" (the
column and its filter) is the Estoque de venda of the NÚMERO of the linked code — the code without
its tag (dg054 and dg054.ci → dg054; new rule of 10/12, products with no tag) —, the same sum the
stores get from M-705 (estoque_venda.calcular), without its floor 0, whatever `por_numero` says;
an excluded code with a tag does not zero it. Without it, the one of before, the one the screen of
today shows (and filters by): with `por_numero`, the M-359 sum of the número (_number_view, the
Total of Estoque › Produtos); without, the stock of the code. The armazém of a register (for
Estoque Flex) comes from one function, estoque_venda.armazem_do_registro. With `por_numero` and the
tags (M-359) the número still names the product (produto_numero, SKU diferente, Código do
produto). Each row also gets the Flex of its account (_linhas_venda): the armazém of the
Flex column of Cadastros › Contas, the Disponível of the product there and "Ativado"/"Desativado",
and what the Flex robot last read at the store (anuncios_flex). Only shown: nothing is sent.
"""

import json
import re
import sqlite3
import threading
import unicodedata
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from app.erp_local.core import ERPError, available_total
from app.erp_local.equipes import RESERVA as EQUIPES_RESERVA
from app.erp_local.equipes import equipes_do_cadastro
from app.erp_local.numero import numero, tags_da_lista
from app.erp_local.plataformas import RESERVA, nome_da_plataforma, plataformas_do_cadastro

COMMANDS = {"product.listings.organize", "product.listings.show"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS listing_hidden (
 id TEXT PRIMARY KEY, reason TEXT NOT NULL, actor TEXT NOT NULL, created_at TEXT NOT NULL);
"""
# M-774 (Prévia 144, 11/12/2026): the platforms and their names come from the Plataforma register
# (Cadastros › Contas › Plataforma, M-756), as the ERP's copy has it (erp_local.plataformas). The
# code (ml, shopee…) stays the key of everything; the name only shows. Until 11/12 they were a fixed
# list of 10 here (PLATFORMS, without Site, ML as "Mercado Livre").
LINKED, UNLINKED, NOTHING = "Vinculado", "Sem vínculo", "Nada a vincular"
DEACTIVATED, NOT_FOUND = "Anúncio desativado", "Produto não encontrado"
SITUATIONS = {
    "vinculado": {LINKED},
    "sem_vinculo": {UNLINKED},
    "anuncio_desativado": {DEACTIVATED},
    "produto_nao_encontrado": {NOT_FOUND},
    "nada_a_vincular": {NOTHING},
}
# Old filter keys, still accepted (the screen no longer sends them; a saved address or an old
# screen may): "sem_produto", the key of "Nada a vincular" until 30/11, when it also held the two
# reasons that are "Produto não encontrado" now; "avulso" (until 12/12), whose rows are "Sem
# vínculo" now (M-812 item 2).
OLD_SITUATIONS = {"sem_produto": {NOTHING, NOT_FOUND}, "avulso": {UNLINKED}}
# Left out of the list while the Situação filter is off ("sem filtro" of the screen, ANU_NEUTRO).
OUT_OF_LIST = (NOT_FOUND, NOTHING)
OUT_KEYS = {NOT_FOUND: "produto_nao_encontrado", NOTHING: "nada_a_vincular"}
# The generic SKUs of the loose-item listings, on the SKU without punctuation: "xx" and a number
# (owner, 30/11: "xx1 são avulso", then "xx2 a xx13 também são avulso"). Never linked: "Sem
# vínculo" (or "Anúncio desativado") whatever else, as "Avulso" was until 12/12.
AVULSO_SKU = re.compile(r"xx[0-9]+")
# M-812 item 3: what the store gives as deactivated. Its own status (`status_loja`, ML, Shopee and
# Amazon, read by variation) when DaVinci has it, else the normalized one (`status`: the stage (a)
# listing, a link with no variation read; Shopee UNLIST is "paused" there, TikTok's
# SELLER_DEACTIVATED too, Temu's InActive too, Carrefour's offer off is "inactive"). Magalu is not
# here: one that is not "active" is "Anúncio não publicado na Magalu" first (rule 4, item 4 of
# M-812: that one does not change).
DEACTIVATED_AT_STORE = {
    "amazon": {"inactive"},
    "ml": {"paused", "inactive"},
    "shopee": {"unlist"},
    # Not read by variation today (anuncios_variacoes.PLATAFORMAS_COLETA), but the collector keeps
    # their own status the day they are: TikTok's "desativado pelo vendedor", Temu's InActive and
    # the Carrefour offer off.
    "tiktok": {"seller_deactivated"},
    "temu": {"inactive"},
    "carrefour": {"inactive"},
}
DEACTIVATED_NORMALIZED = {
    "amazon": {"inactive"},
    "ml": {"paused", "inactive"},
    "shopee": {"paused"},
    "tiktok": {"paused"},
    "temu": {"paused"},
    "carrefour": {"inactive"},
}
# What the store itself gives as ended, as auto_link._MORTO_POR_STATUS (the normalized status;
# TikTok's raw one): such a listing never gets a new link.
ENDED, TIKTOK_ENDED = "closed", {"DELETED", "FREEZE", "PLATFORM_DEACTIVATED"}
# Magalu: the only normalized status auto_link links (`not_published` there is the rest).
PUBLISHED = "active"
ENDED_REASON = "Anúncio encerrado na loja"
UNPUBLISHED_REASON = "Anúncio não publicado na Magalu"
NO_CODE_REASON = "Anúncio sem código na loja"
DRAFTS = {"DRAFT", "FAILED"}
PAGE, PAGE_MAX = 100, 500
# The filters by Código do anúncio and Código do produto (M-269): one code per line (a code may
# have a comma or a "+"), "(em branco)" travels as BLANK. With both lists at the cap the address
# has a little over 8 thousand letters before the encoding (%0A, %2B).
BLANK = "__branco__"
CODE_MODES = ("so", "menos")
CODE_COLUMNS = ("anuncio", "produto")
CODES_MAX = 4000
CODES_SHOWN = 50
STALE = timedelta(hours=2)
ZONE = ZoneInfo("America/Sao_Paulo")
# A Shopee link made before the model went to its own column: "item_model".
LEGACY_SHOPEE = re.compile(r"^(\d+)_(\d+)$")
# The sale lots (stock_families.SALE_LOTS): .cd, .us and numbers (.20, .110, .2l) are not lots.
SALE_LOTS = ("ci", "pi", "ra", "sa", "sp")
KINDS = (
    "products",
    "integrations",
    "teams",
    "links",
    "variacoes",
    "desfeitos",
    "sem_vinculo_lista",
    # M-809: Cadastros › Contas (only the Produto x Anúncio reads it: _nomes_do_cadastro).
    "contas_cadastro",
)

_cache, _lock = {}, threading.Lock()


def _az(value):
    """A–Z key: accents and case do not count."""
    text = unicodedata.normalize("NFKD", str(value or ""))
    return "".join(c for c in text if not unicodedata.combining(c)).casefold()


def _plain(value):
    """The SKU without punctuation, spaces or case (dg088-ci-a001-ci = dg088.ci+a001.ci)."""
    return re.sub(r"[\W_]+", "", str(value or "").casefold())


def _number(value):
    if value is None:
        return None
    return int(value) if value == value.to_integral_value() else float(value)


def sku_base(sku):
    """Produto x Anúncio: each piece of the SKU without its sale lot (dg116.ci → dg116,
    dg088.sp+a001.sp → dg088+a001). Kits keep the "+": a kit is a row of its own."""
    pieces = []
    for piece in str(sku or "").strip().casefold().split("+"):
        piece = piece.strip()
        head, dot, lot = piece.rpartition(".")
        pieces.append(head if dot and head and lot in SALE_LOTS else piece)
    return "+".join(p for p in pieces if p)


def link_key(link):
    """The key a link is on, as listing_variations keeps it: Shopee without a model is "0" and a
    legacy "item_model" link is (item, model)."""
    platform = str(link.get("platform") or "")
    external = str(link.get("external_id") or "")
    variation = link.get("variation_id")
    variation = "" if variation is None else str(variation)
    if platform == "shopee" and not variation:
        legacy = LEGACY_SHOPEE.match(external)
        external, variation = legacy.groups() if legacy else (external, "0")
    return (str(link.get("integration_id") or ""), platform, external, variation)


def stored_key(row):
    variation = row.get("variation_id")
    return (
        str(row.get("integration_id") or ""),
        str(row.get("platform") or ""),
        str(row.get("external_id") or ""),
        "" if variation is None else str(variation),
    )


def _rows(db, kind):
    return [
        json.loads(r[0])
        for r in db.execute("SELECT data FROM reference_rows WHERE kind=?", (kind,))
    ]


def _copy(db):
    try:
        meta = db.execute("SELECT data FROM reference_meta WHERE id=1").fetchone()
    except sqlite3.OperationalError:
        meta = None
    try:
        data = {kind: _rows(db, kind) for kind in KINDS}
    except sqlite3.OperationalError:
        data = {kind: [] for kind in KINDS}
    return {
        "meta": json.loads(meta[0]) if meta else None,
        **data,
        "plataformas": plataformas_do_cadastro(db),
        "equipes": equipes_do_cadastro(db),
    }


def _digest(db):
    try:
        row = db.execute("SELECT data FROM reference_meta WHERE id=1").fetchone()
    except sqlite3.OperationalError:
        return None
    return json.loads(row[0]).get("digest") if row else None


def catalog_version(db):
    """Changes whenever a command ran (stock, situation, names) or the catalog grew."""
    seq = db.execute("SELECT max(seq) FROM events").fetchone()[0]
    count = db.execute("SELECT count(*) FROM products").fetchone()[0]
    moved = db.execute("SELECT max(id) FROM movements").fetchone()[0]
    return (seq, count, moved)


def erp_stock(erp, db):
    """Estoque of every ERP product, by lower-case SKU: the same number the Produtos list shows
    (LocalERP.balances + core.available_total; None = unknown, a service or no deposit)."""
    from app.erp_local import deposits as depots

    counted = depots.snapshot(db)
    out = {}
    for row in db.execute("SELECT sku,kind,components FROM r_products"):
        product = {
            "sku": row["sku"],
            "kind": row["kind"],
            "components": json.loads(row["components"]),
        }
        out[row["sku"].casefold()] = _number(available_total(erp.balances(db, product, counted)))
    return out


def _accounts(integrations, teams, plataformas):
    """Every account but Bling's and the archived ones (M-774: also one whose platform is not in
    the register; its name is then its code). plataforma_nome = the register's Nome."""
    out = {}
    for i in integrations:
        platform = str(i.get("platform") or "")
        if not platform or platform == "bling" or i.get("archived_at"):
            continue
        out[str(i["id"])] = {
            "integration_id": str(i["id"]),
            "conta": str(i.get("name") or "").strip(),
            "plataforma": platform,
            "plataforma_nome": nome_da_plataforma(platform, plataformas),
            "equipe": teams.get(str(i["id"])),
        }
    return out


def _gone(variation):
    return bool(variation.get("sumiu_em")) or (
        str(variation.get("status_loja") or "").upper() in DRAFTS
    )


def _row(account, key, chave, **fields):
    row = {
        "chave_id": "|".join(key),
        "chave": chave,
        "plataforma": account["plataforma"],
        "plataforma_nome": account["plataforma_nome"],
        "integration_id": account["integration_id"],
        "conta": account["conta"],
        "equipe": account["equipe"],
        "anuncio": key[2],
        "variacao": key[3],
        "nome_anuncio": "",
        "sku_anuncio": "",
        "produto_id": None,
        "produto_sku": None,
        "produto_nome": None,
        "produto_situacao": None,
        "estoque_anuncio": None,
        "estoque_fonte": "lido",
        "last_sync_status": None,
        "last_sync_at": None,
        "estoque_produto": None,
        "situacao": UNLINKED,
        "motivo": None,
        "link_id": None,
        "origem": None,
        "antes_sku": None,
        "sku_diferente": False,
        "virtual_ligado": False,
        "virtual": None,
        "desfeito_a_mao": False,
        "variacoes_nao_lidas": False,
        "status_loja": None,
    }
    row.update(fields)
    if account["plataforma"] == "shopee" and row["variacao"] == "0":
        row["variacao"] = ""  # Shopee without a model: no variation to show
    return row


def _excluded_sku(product):
    if product and str(product.get("situacao") or "").upper() == "E":
        return product.get("sku")
    return None


def _undo(undone, key, platform):
    """The mark of a link a person undid by hand, for the row on `key`. Shopee: DaVinci keeps the
    mark of a listing with no model on model "0" (vinculo_manual.normalizar_chave), and a row with
    no variation of its own (stage (a), or variations not read yet) is that same listing."""
    undo = undone.get(key)
    if undo is None and platform == "shopee" and not key[3]:
        undo = undone.get((*key[:3], "0"))
    return undo


def _active_codes(products):
    """The SKUs of the copy's active products: without punctuation, and without the sale lot."""
    skus = [
        p["sku"] for p in products if str(p.get("situacao") or "").upper() == "A" and p.get("sku")
    ]
    return {_plain(s) for s in skus} - {""}, {sku_base(s) for s in skus} - {""}


def _deactivated(platform, read):
    """M-812 item 3: is the listing deactivated at the store? Its own status when DaVinci read it
    (`status_loja`), else the normalized one (DEACTIVATED_AT_STORE, DEACTIVATED_NORMALIZED)."""
    own = str(read.get("status_loja") or "").strip().casefold()
    if own and platform in DEACTIVATED_AT_STORE:
        return own in DEACTIVATED_AT_STORE[platform]
    normalized = str(read.get("status") or "").strip().casefold()
    return normalized in DEACTIVATED_NORMALIZED.get(platform, ())


def _not_linked(active, account, key, sku, read=None, undone=False, unread=False):
    """(situacao, motivo) of a row with no live product: the first rule that fits, in this order.
    `read` is what DaVinci read at the store (the variation, or the stage (a) listing, whose only
    status is the normalized one; a live link whose product was excluded in Bling comes here too);
    `undone`, a link a person undid by hand (the row is `desfeito_a_mao`); `unread`, a row whose
    variations were not read yet (the row is `variacoes_nao_lidas`).
    1 A generic SKU is "Sem vínculo" ("Avulso" until 12/12, M-812 item 2): "xx" and only digits once
    the punctuation is out (xx1, XX-2, xx13; not xx, xx1.ci nor axx1). 2 Undone by hand stays "Sem
    vínculo" whatever its code: the screen says how to bring it back. 3 Ended at the store:
    TikTok's three ended statuses count in either status field, in any case. 4 Magalu has not
    published it (a status that is not "active": "inactive" is blocked, "paused" unpublished):
    DaVinci links it by itself the day Magalu publishes it; with no status known (a live link with
    no reading) the next rules decide. 5 An active product has its code, or is the same product in
    another sale lot (`sku_base`: the lot comes after a dot, dg116.sp for dg116.ci; "dg116-sp" is
    not read as a lot): "Sem vínculo", somebody has to look. 6 No code at all: a SKU with nothing
    left once the punctuation is out (" - " as ""); Magalu's listing number is a code too. Except
    while its variations were not read: the code is not known yet, not absent, so the row stays
    "Sem vínculo" (the screen says "variações não lidas" on it). 7 Nothing to link it to: "Produto
    não encontrado" (product excluded in Bling, or no active product with that code; "Nada a
    vincular" until 12/12, with the reason).
    M-812 item 3: every "Sem vínculo" above (1, 2, 5 and 6) is "Anúncio desativado" when the store
    has it deactivated (_deactivated); "Produto não encontrado" and "Nada a vincular" stay as they
    are (item 4), and so does "Vinculado" (build)."""
    plain, bases = active
    platform, read = account["plataforma"], read or {}

    def unlinked():
        return (DEACTIVATED if _deactivated(platform, read) else UNLINKED), None

    code = _plain(sku)
    if AVULSO_SKU.fullmatch(code) or undone:
        return unlinked()
    statuses = [str(read.get(k) or "").strip() for k in ("status", "status_loja")]
    if statuses[0].casefold() == ENDED or (
        platform == "tiktok" and any(s.upper() in TIKTOK_ENDED for s in statuses)
    ):
        return NOTHING, ENDED_REASON
    if platform == "magalu" and statuses[0] and statuses[0].casefold() != PUBLISHED:
        return NOTHING, UNPUBLISHED_REASON
    # Magalu: the listing number is the SKU with "-" (b043-12-20 = b043.12.20).
    codes = {code, _plain(key[2]) if platform == "magalu" else ""} - {""}
    if codes & plain or sku_base(sku) in bases:
        return unlinked()
    if not codes:
        return unlinked() if unread else (NOTHING, NO_CODE_REASON)
    return NOT_FOUND, None


def build(copy):
    """Every row of the Anúncios tab, A–Z by Plataforma, Conta and Nome do anúncio (then
    anúncio, variação and key, so pages never move). Estoque produto is filled per request."""
    products = {p["id"]: p for p in copy["products"]}
    active = _active_codes(copy["products"])
    teams = {str(t["id"]): t["team"] for t in copy["teams"]}
    plataformas = copy.get("plataformas") or RESERVA
    accounts = _accounts(copy["integrations"], teams, plataformas)
    variations = {stored_key(v): v for v in copy["variacoes"]}
    unread = {
        stored_key(v)[:3]
        for v in copy["variacoes"]
        if v.get("variacoes_nao_lidas") and v.get("platform") == "shopee"
    }
    undone = {stored_key(d): d for d in copy["desfeitos"]}
    dead = {link_key(link) for link in copy["links"] if link.get("morto_desde")}
    rows, seen = [], set()
    for link in copy["links"]:
        account = accounts.get(str(link.get("integration_id") or ""))
        if link.get("morto_desde") or not account or link.get("platform") == "bling":
            continue
        key = link_key(link)
        if key in seen:
            continue
        seen.add(key)
        variation = variations.get(key)
        if variation and _gone(variation):
            continue
        product = products.get(link.get("product_id"))
        manual = link.get("origem") == "manual"
        amazon = account["plataforma"] == "amazon"
        listing_sku = (
            (variation or {}).get("sku_loja")
            or (link.get("external_id") if amazon else link.get("external_sku"))
            or ""
        )
        product_sku = (product or {}).get("sku")
        linked = bool(product) and str(product.get("situacao") or "").upper() != "E"
        not_read = bool((variation or {}).get("variacoes_nao_lidas")) or key[:3] in unread
        # DaVinci drops the mark when the key is linked again: one left on a link with no live
        # product still counts (rule 2).
        by_hand = not linked and key in undone
        situation, reason = (
            (LINKED, None)
            if linked
            else _not_linked(
                active, account, key, listing_sku, variation, by_hand, not_read
            )
        )
        before = _excluded_sku(product)
        if manual and not before:
            before = _excluded_sku(products.get(link.get("auto_anterior_product_id")))
        rows.append(
            _row(
                account,
                key,
                {
                    "integration_id": key[0],
                    "external_id": link.get("external_id"),
                    "variation_id": link.get("variation_id"),
                },
                anuncio=(link.get("variation_id") or "") if amazon else key[2],
                variacao="" if amazon else key[3],
                nome_anuncio=(variation or {}).get("titulo") or link.get("listing_title") or "",
                sku_anuncio=listing_sku,
                produto_id=(product or {}).get("id"),
                produto_sku=product_sku,
                produto_nome=(product or {}).get("name"),
                produto_situacao=(product or {}).get("situacao"),
                estoque_anuncio=link.get("stock"),
                estoque_fonte="enviado",
                last_sync_status=link.get("last_sync_status"),
                last_sync_at=link.get("last_sync_at"),
                situacao=situation,
                motivo=reason,
                link_id=link.get("id"),
                origem=link.get("origem"),
                antes_sku=before,
                sku_diferente=bool(
                    linked
                    and not manual
                    and listing_sku
                    and product_sku
                    and listing_sku.strip().casefold() != product_sku.strip().casefold()
                ),
                virtual_ligado=bool(link.get("estoque_virtual_ligado")),
                virtual=link.get("estoque_virtual"),
                desfeito_a_mao=by_hand,
                variacoes_nao_lidas=not_read,
                status_loja=(variation or {}).get("status_loja"),
            )
        )
    for variation in copy["variacoes"]:
        account = accounts.get(str(variation.get("integration_id") or ""))
        key = stored_key(variation)
        if not account or key in seen or key in dead or _gone(variation):
            continue
        seen.add(key)
        amazon = account["plataforma"] == "amazon"
        undo = _undo(undone, key, account["plataforma"])
        listing_sku = (
            variation.get("sku_loja") or (variation.get("external_id") if amazon else "") or ""
        )
        not_read = bool(variation.get("variacoes_nao_lidas"))
        situation, reason = _not_linked(
            active, account, key, listing_sku, variation, undone=undo is not None, unread=not_read
        )
        rows.append(
            _row(
                account,
                key,
                {
                    "integration_id": key[0],
                    "external_id": variation.get("external_id"),
                    "variation_id": variation.get("variation_id"),
                },
                anuncio=(variation.get("asin") or variation.get("variation_id") or "")
                if amazon
                else key[2],
                variacao="" if amazon else key[3],
                nome_anuncio=variation.get("titulo") or "",
                sku_anuncio=listing_sku,
                estoque_anuncio=variation.get("estoque_loja"),
                situacao=situation,
                motivo=reason,
                antes_sku=_excluded_sku(products.get((undo or {}).get("auto_anterior_product_id"))),
                desfeito_a_mao=undo is not None,
                variacoes_nao_lidas=not_read,
                status_loja=variation.get("status_loja"),
            )
        )
    dead_listings = {key[:3] for key in dead}
    read_by_variation = {str(v.get("integration_id") or "") for v in copy["variacoes"]}
    for listing in copy["sem_vinculo_lista"]:
        account = accounts.get(str(listing.get("integration_id") or ""))
        key = (*stored_key(listing)[:3], "")
        if (
            not account
            or account["integration_id"] in read_by_variation
            or key in seen
            or key[:3] in dead_listings
        ):
            # Stage (a) only while the account has no variation kept; a listing whose links died
            # is out with them ("vínculos mortos e suas variações").
            continue
        seen.add(key)
        undo = _undo(undone, key, account["plataforma"])
        # Shopee before the account's first reading by variation: not read yet (M-157).
        not_read = account["plataforma"] == "shopee"
        situation, reason = _not_linked(
            active,
            account,
            key,
            listing.get("sku"),
            listing,
            undone=undo is not None,
            unread=not_read,
        )
        rows.append(
            _row(
                account,
                key,
                {
                    "integration_id": key[0],
                    "external_id": listing.get("external_id"),
                    "variation_id": None,
                },
                nome_anuncio=listing.get("title") or "",
                sku_anuncio=listing.get("sku") or "",
                estoque_anuncio=listing.get("stock"),
                situacao=situation,
                motivo=reason,
                antes_sku=_excluded_sku(products.get((undo or {}).get("auto_anterior_product_id"))),
                desfeito_a_mao=undo is not None,
                variacoes_nao_lidas=not_read,
                status_loja=listing.get("status"),
            )
        )
    rows.sort(
        key=lambda r: (
            _az(r["plataforma_nome"]),
            _az(r["conta"]),
            _az(r["nome_anuncio"]),
            str(r["anuncio"]),
            str(r["variacao"]),
            r["chave_id"],
        )
    )
    search = [
        " ".join(
            str(r[k] or "")
            for k in ("anuncio", "variacao", "sku_anuncio", "produto_sku", "nome_anuncio")
        ).casefold()
        + " "
        + str(r["produto_nome"] or "").casefold()
        + " "
        + str(r["chave"]["external_id"] or "").casefold()
        for r in rows
    ]
    by_key = {r["chave_id"]: r for r in rows}
    return {
        "rows": rows,
        "search": search,
        "accounts": accounts,
        "by_key": by_key,
        "plataformas": plataformas,
        "equipes": copy.get("equipes") or [dict(e) for e in EQUIPES_RESERVA],
    }


def _copy_note(meta):
    if not meta:
        return {
            "captured_at": None,
            "links_total": None,
            "links_copiados": 0,
            "variacoes_total": None,
            "variacoes_copiadas": 0,
            "aviso": "Ainda não chegou a cópia do DaVinci: os anúncios aparecem quando ela chegar.",
        }
    coverage, counts = meta.get("coverage") or {}, meta.get("counts") or {}
    note = {
        "captured_at": meta.get("captured_at"),
        "links_total": coverage.get("links_total"),
        "links_copiados": counts.get("links", 0),
        "variacoes_total": coverage.get("variacoes_total"),
        "variacoes_copiadas": counts.get("variacoes", 0),
    }
    warnings = []
    for total, copied, name in (
        (note["links_total"], note["links_copiados"], "vínculos"),
        (note["variacoes_total"], note["variacoes_copiadas"], "variações"),
    ):
        if total is not None and copied < total:
            amount = f"{copied:,} de {total:,}".replace(",", ".")
            warnings.append(f"A cópia do DaVinci veio cortada: {amount} {name}.")
    if "variacoes_total" not in coverage:
        warnings.append(
            "A cópia do DaVinci ainda é a de antes (sem as variações); a próxima leitura traz tudo."
        )
    try:
        taken = datetime.fromisoformat(str(meta.get("captured_at")).replace("Z", "+00:00"))
        if datetime.now(UTC) - taken > STALE:
            warnings.append(
                f"A cópia do DaVinci é de {taken.astimezone(ZONE):%d/%m %H:%M}; "
                "a lista pode estar atrasada."
            )
    except (TypeError, ValueError):
        pass
    note["aviso"] = " ".join(warnings) or None
    return note


def view(erp):
    """The rows (refreshed when the copy changes), the ERP stock, catalog and Estoque de venda
    (refreshed when the ERP or its list of Tag de envio changes) and the Flex reading (refreshed
    when the robot reads it again), kept between requests."""
    from app.erp_local import anuncios_flex, tags_envio

    with erp.connection() as db:
        digest, version = _digest(db), catalog_version(db)
        tags, flex_at = tags_envio.lidas(db), anuncios_flex.lida_em(db)
    key = str(erp.database)
    with _lock:
        cached = _cache.get(key) or {}
        if digest is None or cached.get("digest") != digest or "built" not in cached:
            # A new copy (no digest: rows written without ReferenceStore, never kept).
            with erp.connection() as db:
                copy = _copy(db)
            cached = {"digest": digest, "built": build(copy), "meta": copy["meta"]}
            cached["copy_products"] = copy["products"]
            cached["contas_cadastro"] = copy["contas_cadastro"]
            # The codes of the filter's list (M-269) come from the rows only: a new copy, new ones.
            cached["codigos"] = _code_index(cached["built"]["rows"])
            _cache[key] = cached
        if (
            cached.get("version") != version
            or "stock" not in cached
            or cached.get("venda_tags") != tags
        ):
            with erp.connection() as db:
                db.execute("BEGIN")
                cached["stock"] = erp_stock(erp, db)
                cached["catalog"] = _catalog(db)
                cached["venda"] = _venda(db, cached["catalog"], tags)
            cached["version"], cached["venda_tags"] = version, tags
            cached.pop("pxa", None)
            cached.pop("choices", None)
            cached.pop("por_numero", None)
            cached.pop("linhas_venda", None)
        if "flex" not in cached or cached.get("flex_at") != flex_at:
            with erp.connection() as db:
                cached["flex"] = anuncios_flex.lida(db)
            cached["flex_at"] = flex_at
            cached.pop("linhas_venda", None)
        return cached


def _venda(db, catalog, tags):
    """M-709: the Estoque de venda of every code of the ERP (estoque_venda.calcular, the one sum
    of M-705, read once with the stock) and the parts of each kit (the armazém of a kit with no tag
    in its code, b002.12.18, is the one of its parts)."""
    from app.erp_local import estoque_venda, stock_publish_preview

    lidos = stock_publish_preview.erp_available(db)
    ativo = {p["sku"]: p["status"] == "active" for p in catalog}
    codigos = estoque_venda.calcular(db, tags, lidos=lidos, ativo=ativo)
    partes = {
        r["sku"]: [str(c.get("sku") or "") for c in json.loads(r["components"] or "[]")]
        # r_products: na base sem o armazém no código o kit volta com as peças com a tag
        # (dg9.sp+a7.sp → dg9.sp, a7.sp), como nas outras leituras deste arquivo.
        for r in db.execute("SELECT sku,components FROM r_products WHERE kind='kit'")
    }
    return {
        "codigos": codigos,
        "partes": partes,
        "tags": tuple(tags),
        "numeros": estoque_venda.por_numero(codigos),
        "existem": {c.numero for c in codigos.values()},
    }


def _catalog(db):
    """The ERP catalog for Produto x Anúncio and the Vincular menu: name, kind, status and the
    category name of each product."""
    from app.erp_local import product_details

    try:
        names = {
            r[0]: r[1]
            for r in db.execute(
                "SELECT p.sku,c.name FROM r_own_product_categories p "
                "JOIN own_categories c ON c.id=p.category_id"
            )
        }
    except sqlite3.OperationalError:
        names = {}
    return [
        {
            "sku": r["sku"],
            "name": r["name"],
            "kind": r["kind"],
            "status": product_details.details(db, r["sku"])["status"],
            "category": names.get(r["sku"]) or "",
        }
        for r in db.execute("SELECT sku,name,kind FROM r_products ORDER BY sku")
    ]


def _choices(raw):
    return {p.strip().casefold() for p in str(raw or "").split(",") if p.strip()}


def _sign(value):
    if value is None or value == 0:
        return "zerado"
    return "negativo" if value < 0 else "positivo"


def _accounts_view(accounts, plataformas, contas, equipes):
    visible = [
        a
        for a in accounts.values()
        if (not plataformas or a["plataforma"] in plataformas)
        and (not contas or a["conta"].casefold() in contas)
        and (not equipes or (a["equipe"] or "") in equipes)
    ]
    return sorted(visible, key=lambda a: (_az(a["plataforma_nome"]), _az(a["conta"])))


def _platforms(accounts, plataformas):
    """The Plataforma menu (M-774): every platform of the register, with its Nome, plus the code
    of an account that is not in it (its name is the code); A–Z by name, with the number of
    accounts."""
    per = Counter(a["plataforma"] for a in accounts.values())
    names = {a["plataforma"]: a["plataforma_nome"] for a in accounts.values()}
    names.update((p["codigo"], p["nome"]) for p in plataformas)
    return [
        {"id": pid, "nome": name, "contas": per.get(pid, 0)}
        for pid, name in sorted(names.items(), key=lambda p: (_az(p[1]), p[0]))
    ]


def _names(accounts):
    grouped = defaultdict(list)
    for a in accounts.values():
        grouped[a["conta"].casefold()].append(a)
    out = []
    for group in grouped.values():
        spelled = Counter(a["conta"] for a in group)
        name = min(spelled, key=lambda n: (-spelled[n], n))
        out.append(
            {
                "nome": name,
                "integration_ids": sorted(a["integration_id"] for a in group),
                "plataformas": sorted({a["plataforma"] for a in group}),
            }
        )
    return sorted(out, key=lambda c: (_az(c["nome"]), c["nome"]))


def _row_code(row, coluna, numbers=None):
    """The code of a row in the column, without the spaces at the ends nor case; "" is em branco.
    Anúncio: sku_anuncio ("-" is a code). Produto: only a "Vinculado" row has one (the SKU of an
    excluded product is em branco); with `numbers` (por_numero, M-359), its número instead."""
    if coluna == "anuncio":
        return str(row["sku_anuncio"] or "").strip().casefold()
    if row["situacao"] != LINKED:
        return ""
    if numbers is not None:
        return (numbers.get(row["chave_id"]) or ("",))[0].strip().casefold()
    return str(row["produto_sku"] or "").strip().casefold()


def _code_list(raw):
    """The codes of a filter: one per line, without the spaces at the ends nor case; BLANK is ""
    (em branco); an empty line is left out. Never split on commas."""
    codes = set()
    for line in str(raw or "").split("\n"):
        code = line.strip().casefold()
        if code:
            codes.add("" if code == BLANK else code)
    return codes


def _code_filters(*filters):
    """(coluna, keep_listed, codes) of each filter with a mode; without a mode, no filter."""
    out = []
    for coluna, mode, raw in filters:
        mode = str(mode or "").strip()
        if not mode:
            continue
        if mode not in CODE_MODES:
            raise ERPError("anuncios_codigo_modo", "Filtro de código: o modo é so ou menos.", 422)
        if len(str(raw or "")) > CODES_MAX:
            raise ERPError(
                "anuncios_codigo_lista",
                f"Filtro de código: a lista passa de {CODES_MAX:,} letras.".replace(",", "."),
                422,
            )
        out.append((coluna, mode == "so", _code_list(raw)))
    return out


def _natural(code):
    """A–Z with the numbers in order: 3x, 10x, a001.cd (accents and case do not count)."""
    parts = re.split(r"([0-9]+)", code)
    return tuple(int(p) if i % 2 else _az(p) for i, p in enumerate(parts))


def _most_common(spelling):
    return (-spelling[1], spelling[0])


def _code_index(rows, numbers=None, columns=CODE_COLUMNS):
    """Per column, its codes once each (case and the spaces at the ends do not count), in the
    spelling most rows have, A–Z with the numbers in order; and how many rows are em branco.
    Anúncio: every row with a code, "Nada a vincular" too. Produto: only "Vinculado"; with
    `numbers` (por_numero, M-359), the número of each row instead of its code."""
    index = {}
    for coluna in columns:
        spelled, blank = defaultdict(Counter), 0
        for row in rows:
            code = _row_code(row, coluna, numbers)
            if not code:
                blank += 1
                continue
            if coluna == "anuncio":
                raw = row["sku_anuncio"]
            else:
                raw = code if numbers is not None else row["produto_sku"]
            spelled[code][str(raw).strip()] += 1
        codes = [
            (code, min(spellings.items(), key=_most_common)[0])
            for code, spellings in spelled.items()
        ]
        codes.sort(key=lambda c: (_natural(c[1]), c[1]))
        index[coluna] = {"codigos": codes, "em_branco": blank}
    return index


# How many tag lists the cache keeps at once (the people of the tab send the same list).
NUMBER_LISTS = 8


def _by_number(cached, tags_envio):
    """M-359: the Estoque produto by número, kept with the stock (view drops it when the stock
    changes; a new copy is a new cache) and per tag list (another list, another reading). None
    without tags: the answer is the one of before."""
    tags = tags_da_lista(tags_envio)
    if not tags:
        return None
    kept = cached.setdefault("por_numero", {})
    found = kept.get(tags)
    if found is None:
        found = _number_view(cached, tags)
        if len(kept) >= NUMBER_LISTS:
            kept.clear()
        kept[tags] = found
    return found


def _number_view(cached, tags):
    """One reading for every row (never one per row):
    - `estoque`: per número, the sum of the Estoque (the number of the Produtos list, erp_stock)
      of every product of the ERP with that número that is not excluded in the ERP, active or
      inactive, any tag: the Total of Estoque › Produtos (static/product-number.js), so one only
      excluded in DaVinci's copy, inactive here, counts too. A kit is a número of its own
      ("dg054+a001"), so its sum is of the kits' stock only, never of the simple product. One
      unknown stock leaves the sum unknown (None). A service has no stock: left out. It is the
      Estoque produto of the screen of today (anuNumberStock, the same rule) and of its filter;
      the Estoque de venda (M-709) only with `estoque_de_venda` (anuncios).
    - `linhas`: per "Vinculado" row, (its número, sku_diferente by número): dg054.sp listed for
      dg054.ci is not "SKU diferente" any more; "manual" never was (build). A row left on an
      excluded product has none.
    - `codigos`: the list of the filter by Código do produto, by número."""
    stock = cached["stock"]
    sums = {}
    for p in cached["catalog"]:
        if p["kind"] == "service" or p["status"] == "deleted":
            continue
        number = numero(p["sku"], tags)
        value = stock.get(p["sku"].casefold())
        if value is None:
            sums[number] = None
        elif number not in sums:
            sums[number] = value
        elif sums[number] is not None:
            sums[number] += value
    lines = {}
    for row in cached["built"]["rows"]:
        if row["situacao"] != LINKED or not row["produto_sku"]:
            continue
        number = numero(row["produto_sku"], tags)
        different = bool(row["sku_diferente"]) and numero(row["sku_anuncio"], tags) != number
        lines[row["chave_id"]] = (number, different)
    return {
        "estoque": sums,
        "linhas": lines,
        "codigos": _code_index(cached["built"]["rows"], lines, columns=("produto",)),
    }


# M-709: the filters of the two Flex columns (the unchecked ones stay out, as the others) and the
# sorting by them.
FLEX_CHOICES = ("ativado", "desativado", "sem_flex")
FLEX_STOCK_CHOICES = ("com_estoque", "sem_flex", "zerado")
ORDERS = ("estoque_flex", "-estoque_flex", "flex", "-flex")


def _armazens(venda, flex):
    """{(número, armazém): [Codigo]}: each code of the ERP in its armazém, from the one function
    that knows it (estoque_venda.armazem_do_registro: today the tag at the end of the code while
    it exists; a code with no tag, the Tag de envio of its register — M-463, read with the Flex:
    b061.20 → .cd —; a kit with no tag in its code, the one of its parts, when they all have the
    same — b002.12.18 → .cd)."""
    from app.erp_local.estoque_venda import armazem_do_registro

    tags, registered = venda["tags"], flex["tags_produto"]
    index = defaultdict(list)
    for code in venda["codigos"].values():
        where = code.armazem
        if where is None:
            where = armazem_do_registro(
                code.sku,
                tags,
                tag_do_cadastro=registered.get,
                partes=venda["partes"].get(code.sku) if code.kit else None,
            )
        if where:
            index[(code.numero, where)].append(code)
    return index


def _in_armazem(codes):
    """The Disponível of the product in the armazém: its active code there (a kit, its own
    number: the shortest part). None there: 0 (an inactive or excluded one does not count);
    unknown: None."""
    from app.erp_local.estoque_venda import inteiro

    total = 0
    for code in codes:
        if not code.ativo:
            continue
        if code.disponivel is None:
            return None
        total += inteiro(code.disponivel)
    return total


def _venda_da_linha(venda, flex, index, by_case, integration_id, produto_sku, linked, anuncio):
    """The M-709 fields of one row: Estoque produto (the Estoque de venda of the NÚMERO of the
    linked code — the code without its tag —, without the floor 0; None without a product or
    unknown, `sem_registro_estoque` when no register of the número is in the ERP), the armazém of
    the Flex column of the account, the Estoque Flex there and the Flex ("Ativado" from 1,
    "Desativado" at 0 or less; None without Flex) and the Flex the robot last read at the
    store."""
    from app.erp_local.anuncios_flex import ATIVADO, DESATIVADO

    sku = str(produto_sku or "").strip()
    code = None
    if linked and sku:
        code = venda["codigos"].get(sku)
        if code is None:
            found = by_case.get(sku.casefold()) or []
            code = found[0] if len(found) == 1 else None
    where = flex["contas"].get(str(integration_id or ""))
    number = None
    if linked and sku:
        number = code.numero if code else numero(sku, venda["tags"])
    out = {
        "estoque_produto": venda["numeros"].get(number) if number else None,
        "sem_registro_estoque": bool(number and number not in venda["existem"]),
        "armazem_flex": where,
        "estoque_flex": None,
        "flex": None,
        "flex_loja": None,
    }
    if where is None:
        return out
    stock = _in_armazem(index.get((number, where), ())) if number else 0
    out["estoque_flex"] = stock
    if stock is not None:
        out["flex"] = ATIVADO if stock >= 1 else DESATIVADO
    out["flex_loja"] = flex["anuncios"].get((str(integration_id), str(anuncio or "")))
    return out


def _by_case(venda):
    found = venda.get("_by_case")
    if found is None:
        found = defaultdict(list)
        for sku, code in venda["codigos"].items():
            found[sku.casefold()].append(code)
        venda["_by_case"] = found
    return found


class _Linhas(dict):
    """{chave_id: the M-709 fields} of the rows, each one worked out the first time it is asked
    (a page asks 100; the filters, the order and the Excel ask every row) and kept until the
    stock, the tags, the copy or the Flex reading change (view drops it)."""

    def __init__(self, cached):
        super().__init__()
        self.venda, self.flex = cached["venda"], cached["flex"]
        self.index, self.by_case = _armazens(self.venda, self.flex), _by_case(self.venda)
        self.rows = cached["built"]["by_key"]

    def __missing__(self, chave_id):
        row = self.rows[chave_id]
        found = self[chave_id] = self.of(
            row["integration_id"], row["produto_sku"], row["situacao"] == LINKED, row["anuncio"]
        )
        return found

    def of(self, integration_id, produto_sku, linked, anuncio):
        return _venda_da_linha(
            self.venda,
            self.flex,
            self.index,
            self.by_case,
            integration_id,
            produto_sku,
            linked,
            anuncio,
        )


def _linhas_venda(cached):
    found = cached.get("linhas_venda")
    if found is None:
        found = cached["linhas_venda"] = _Linhas(cached)
    return found


def _flex_choice(fields):
    if fields["armazem_flex"] is None:
        return "sem_flex"
    return "ativado" if fields["flex"] == "Ativado" else "desativado"


def _flex_stock_choice(fields):
    if fields["armazem_flex"] is None:
        return "sem_flex"
    return "com_estoque" if (fields["estoque_flex"] or 0) >= 1 else "zerado"


def _ordered(rows, fields, ordem):
    """The rows by Estoque Flex or Flex (a "-" in front: from the largest; Desativado first), the
    ones with no Flex at the end either way; the A–Z order of the tab breaks the ties."""
    column, descending = ordem.lstrip("-"), ordem.startswith("-")
    present = [r for r in rows if fields[r["chave_id"]][column] is not None]
    absent = [r for r in rows if fields[r["chave_id"]][column] is None]
    present.sort(key=lambda r: fields[r["chave_id"]][column], reverse=descending)
    return present + absent


def venda_da_linha(erp, *, produto_sku="", integration_id=""):
    """GET /api/erp-local/anuncios/venda (M-709): the M-709 fields of a row linked now on the screen
    to `produto_sku` in the account `integration_id`, the same ones the list gives (the row changes
    at once and the copy brings it later). Read only."""
    sku = str(produto_sku or "").strip()
    fields = _linhas_venda(view(erp)).of(integration_id, sku, bool(sku), "")
    fields.pop("flex_loja")
    return fields


def codigos(
    erp, *, coluna="", q="", limite=CODES_SHOWN, por_numero=False, tags_envio="", todos=False
):
    """GET /api/erp-local/anuncios/codigos (M-269): the list of the filter by Código do anúncio or
    Código do produto. `total` counts the codes with `q` in them; `em_branco`, the rows em branco
    of the column (with or without `q`). The other filters of the tab do not count.
    M-359: `por_numero` with the tags (`tags_envio`), Código do produto lists the números
    (dg054, not dg054.ci); without the tags, as before.
    M-982: `todos`, every code with `q` (not only `limite`), for DaVinci's API to cut by cost
    center before the 50."""
    if coluna not in CODE_COLUMNS:
        raise ERPError("anuncios_codigos_coluna", "Coluna do código: anuncio ou produto.", 422)
    limite = max(1, min(CODES_SHOWN, int(limite or CODES_SHOWN)))
    cached = view(erp)
    by_number = _by_number(cached, tags_envio) if por_numero else None
    if by_number is not None and coluna == "produto":
        index = by_number["codigos"][coluna]
    else:
        index = cached["codigos"][coluna]
    needle = str(q or "").strip().casefold()
    found = [shown for code, shown in index["codigos"] if needle in code]
    itens = found if todos else found[:limite]
    return {"itens": itens, "total": len(found), "em_branco": index["em_branco"]}


def anuncios(
    erp,
    *,
    q="",
    plataforma="",
    conta="",
    equipe="",
    situacao="",
    estoque_anuncio="",
    virtual="",
    estoque_produto="",
    codigo_anuncio_modo="",
    codigo_anuncio="",
    codigo_produto_modo="",
    codigo_produto="",
    offset=0,
    limit=PAGE,
    todas=False,
    por_numero=False,
    tags_envio="",
    flex="",
    estoque_flex="",
    ordem="",
    estoque_de_venda=False,
):
    """GET /api/erp-local/anuncios: one page of the tab (or every filtered row, for the Excel).
    Without the Situação filter the "Produto não encontrado" and "Nada a vincular" rows are left
    out and counted in `fora_da_lista` (the ones the other filters of the request would bring;
    `fora_por_situacao`, each one; M-812).
    Código do anúncio / Código do produto (M-269): "so" keeps only the codes of the list (an
    empty list, no row), "menos" every row but those (an empty list, every row).
    M-359: `por_numero` with the tags of Cadastros › Tag de envio (`tags_envio`, the screen reads
    them from DaVinci): each row gets `produto_numero` (the code without the tag; "" without a
    product), Estoque produto is the sum of its número (_number_view), "SKU diferente" compares
    the números, and the filters by Estoque produto and Código do produto go by them. Without it,
    or without the tags, the answer is the one of before.
    M-709: every row gets `sem_registro_estoque`, `armazem_flex`, `estoque_flex`, `flex` and
    `flex_loja` (_linhas_venda), with or without `por_numero`; with `estoque_de_venda`, Estoque
    produto and its filter are the Estoque de venda (the screen of M-710). Without it, the column
    and the filter stay on the same count as before (the screen of today shows the M-359 sum it
    works out itself, anuNumberStock: the filter goes by the same). `flex` (ativado,
    desativado, sem_flex) and `estoque_flex` (com_estoque, sem_flex, zerado) keep only the
    checked ones, as the other filters; `ordem` sorts by estoque_flex or flex ("-" in front: from
    the largest)."""
    code_filters = _code_filters(
        ("anuncio", codigo_anuncio_modo, codigo_anuncio),
        ("produto", codigo_produto_modo, codigo_produto),
    )
    cached = view(erp)
    built, stock = cached["built"], cached["stock"]
    fields = _linhas_venda(cached)
    by_number = _by_number(cached, tags_envio) if por_numero else None
    numbers = by_number["linhas"] if by_number is not None else None
    plataformas, contas, equipes = _choices(plataforma), _choices(conta), _choices(equipe)
    known = {**SITUATIONS, **OLD_SITUATIONS}
    situations = {name for s in _choices(situacao) if s in known for name in known[s]}
    listing_signs, product_signs = _choices(estoque_anuncio), _choices(estoque_produto)
    virtuals = _choices(virtual)
    flexes, flex_stocks = _choices(flex), _choices(estoque_flex)
    ordem = str(ordem or "").strip().lower()
    needle = str(q or "").strip().casefold()
    visible = _accounts_view(built["accounts"], plataformas, contas, equipes)
    allowed = {a["integration_id"] for a in visible}

    def product_stock(row):
        """Estoque produto: one count for the column and its filter (M-709)."""
        if estoque_de_venda:
            return fields[row["chave_id"]]["estoque_produto"]
        if not row["produto_sku"]:
            return None
        if numbers is not None:
            number = (numbers.get(row["chave_id"]) or ("",))[0]
            return by_number["estoque"].get(number) if number else None
        return stock.get(str(row["produto_sku"]).casefold())

    def shown(row):
        out = {**row, **fields[row["chave_id"]], "estoque_produto": product_stock(row)}
        if numbers is not None:
            number, different = numbers.get(row["chave_id"]) or ("", False)
            out["produto_numero"] = number
            out["sku_diferente"] = different
        return out

    matched, left_out = [], Counter()
    for row, text in zip(built["rows"], built["search"], strict=True):
        if row["integration_id"] not in allowed or (needle and needle not in text):
            continue
        if (situacao and row["situacao"] not in situations) or (
            listing_signs and _sign(row["estoque_anuncio"]) not in listing_signs
        ):
            continue
        if virtuals and ("com" if row["virtual_ligado"] else "sem") not in virtuals:
            continue
        if product_signs and _sign(product_stock(row)) not in product_signs:
            continue
        if flexes or flex_stocks:
            mine = fields[row["chave_id"]]
            if flexes and _flex_choice(mine) not in flexes:
                continue
            if flex_stocks and _flex_stock_choice(mine) not in flex_stocks:
                continue
        if any((_row_code(row, c, numbers) in codes) != keep for c, keep, codes in code_filters):
            continue
        if not situacao and row["situacao"] in OUT_OF_LIST:
            left_out[row["situacao"]] += 1
            continue
        matched.append(row)
    if ordem in ORDERS:
        matched = _ordered(matched, fields, ordem)
    offset = max(0, int(offset or 0))
    limit = max(1, min(PAGE_MAX, int(limit or PAGE)))
    page = matched if todas else matched[offset : offset + limit]
    return {
        "rows": [shown(row) for row in page],
        "total": len(matched),
        "fora_da_lista": sum(left_out.values()),
        # M-812: the ones left out, by Situação (filter key → how many).
        "fora_por_situacao": {key: left_out[name] for name, key in OUT_KEYS.items()},
        "offset": 0 if todas else offset,
        "limit": len(matched) if todas else limit,
        "plataformas": _platforms(built["accounts"], built["plataformas"]),
        "contas": _names(built["accounts"]),
        "equipes": [e["id"] for e in built["equipes"]],
        "contas_visiveis": visible,
        "copia": _copy_note(cached["meta"]),
        # M-774: the register itself ({codigo, nome, ordem}): the screen's code → name map (also for
        # whoever opens Anúncios through DaVinci's API, without the ERP's state).
        "plataformas_cadastro": built["plataformas"],
        # M-939: the teams' register ([{id, nome}]): the key is the number, the name is only shown.
        "equipes_cadastro": built["equipes"],
    }


def _active_choices(cached):
    """Products the Vincular menu offers: active in the ERP and active in DaVinci's copy (the
    route refuses any other), with DaVinci's id. A–Z by SKU."""
    if "choices" not in cached:
        ids = {}
        for p in cached["copy_products"]:
            if str(p.get("situacao") or "").upper() == "A" and p.get("sku"):
                ids.setdefault(str(p["sku"]).strip().casefold(), p["id"])
        items = [
            {"id": ids[p["sku"].casefold()], "sku": p["sku"], "nome": p["name"]}
            for p in cached["catalog"]
            if p["status"] == "active" and p["sku"].casefold() in ids
        ]
        items.sort(key=lambda p: (_az(p["sku"]), p["sku"]))
        plain = defaultdict(list)
        for item in items:
            plain[_plain(item["sku"])].append(item)
        search = [(item["sku"].casefold(), _az(item["nome"])) for item in items]
        cached["choices"] = (items, plain, search)
    return cached["choices"]


def _first_piece(sku):
    return re.split(r"[.\-+\s]", str(sku or "").strip(), maxsplit=1)[0]


def _exact(cached, items, q):
    """(item, motivo) of `exato=1` (M-269): the product the menu offers whose code is `q` (the
    spaces at the ends and case do not count; of two that differ only in case, the one spelled as
    typed). With none, why: inativo (it exists, not active in the ERP or in the copy), sem_copia
    (active in the ERP, not in the copy yet), excluido (it exists only excluded) or nao_cadastrado.
    An empty `q`: no item and no motivo."""
    typed = str(q or "").strip()
    code = typed.casefold()
    if not code:
        return None, None
    same = [i for i in items if i["sku"].strip().casefold() == code]
    if same:
        return next((i for i in same if i["sku"].strip() == typed), same[0]), None
    in_erp = {p["status"] for p in cached["catalog"] if p["sku"].strip().casefold() == code}
    in_copy = {
        str(p.get("situacao") or "").upper()
        for p in cached["copy_products"]
        if str(p.get("sku") or "").strip().casefold() == code
    }
    if "active" in in_erp and not in_copy:
        return None, "sem_copia"
    if (in_erp - {"deleted"}) or (in_copy - {"E"}):
        return None, "inativo"
    return None, "excluido" if in_erp or in_copy else "nao_cadastrado"


def produtos_para_vincular(erp, *, q=None, chave_id="", limit=50, exato=False):
    """GET /api/erp-local/anuncios/produtos: the menu "Vincular a um produto" (M-163). Without
    `q`, the search starts from `busca_inicial`. `exato` (M-269): at most the one product whose
    code is `q`, with `motivo` when there is none (_exact). `limit=None` (M-982, `todos=1`):
    every product that matches."""
    cached = view(erp)
    items, plain, search = _active_choices(cached)
    row = cached["built"]["by_key"].get(chave_id)
    suggestion = None
    if row and row["situacao"] != LINKED:
        targets = {_plain(row["sku_anuncio"])}
        if row["plataforma"] == "magalu":
            targets.add(_plain(row["anuncio"]))
        found = {i["id"]: i for t in targets if t for i in plain.get(t, [])}
        if len(found) == 1:
            suggestion = dict(next(iter(found.values())))
    if row and row["situacao"] == LINKED:
        start = row["produto_sku"] or ""
    elif suggestion:
        start = suggestion["sku"]
    else:
        start = _first_piece(row["sku_anuncio"]) if row else ""
    if exato:
        item, reason = _exact(cached, items, q)
        shown = [dict(item)] if item else []
        return {
            "itens": shown,
            "mostrando": len(shown),
            "total": len(shown),
            "sugestao": suggestion,
            "busca_inicial": start,
            "motivo": reason,
        }
    needle = (start if q is None else str(q)).strip().casefold()
    name_needle = _az(needle)
    matched = [
        item
        for item, (sku, name) in zip(items, search, strict=True)
        if not needle or needle in sku or name_needle in name
    ]
    shown = matched[:limit]
    return {
        "itens": [dict(i) for i in shown],
        "mostrando": len(shown),
        "total": len(matched),
        "sugestao": suggestion,
        "busca_inicial": start,
    }


def _plataforma_da_conta(value):
    """A platform as one key, the register's and the integration's alike (mercadolivre = ml,
    tiktokshop = tiktok): the same translation Pedidos uses (store_sales_filtros, M-759)."""
    from app.erp_local.store_sales_filtros import _conta_platform

    return _conta_platform(value)


def _nomes_do_cadastro(accounts, contas):
    """M-809 (12/12/2026): {integration_id: the name the Produto x Anúncio shows}. The
    account_name of Cadastros › Contas (no spaces at the ends, written as it is there), of the
    same platform:
    (a) the account whose Integração column is this integration (archived ones too);
    (b) without one, the not archived account with the same name, case not counting;
    (c) without either, the integration's name, as before.
    Two different names in (a) or in (b) (no way to tell which): the integration's name, as
    before."""
    by_integration, by_name = defaultdict(set), defaultdict(set)
    for c in contas:
        name = str(c.get("name") or "").strip()
        if not name:
            continue
        platform = _plataforma_da_conta(c.get("platform"))
        if c.get("integration_id"):
            by_integration[(str(c["integration_id"]), platform)].add(name)
        if not c.get("archived"):
            by_name[(platform, name.casefold())].add(name)
    out = {}
    for integration_id, account in accounts.items():
        today, platform = account["conta"], _plataforma_da_conta(account["plataforma"])
        found = by_integration.get((integration_id, platform))
        if found is None:
            found = by_name.get((platform, today.casefold()), set())
        out[integration_id] = next(iter(found)) if len(found) == 1 else today
    return out


def produto_anuncio(erp):
    """GET /api/erp-local/produto-anuncio (M-164): one row per product without its sale lot."""
    cached = view(erp)
    if "pxa" not in cached:
        cached["pxa"] = _produto_anuncio(cached)
    return {**cached["pxa"], "copia": _copy_note(cached["meta"])}


def _produto_anuncio(cached):
    stock, built = cached["stock"], cached["built"]
    excluded_in_copy = defaultdict(set)
    for p in cached["copy_products"]:
        excluded_in_copy[str(p.get("sku") or "").strip().casefold()].add(
            str(p.get("situacao") or "").upper()
        )
    groups = defaultdict(list)
    for p in cached["catalog"]:
        if p["kind"] != "service":
            groups[sku_base(p["sku"])].append(p)
    lines = {}
    for base, members in groups.items():
        active = sorted((m for m in members if m["status"] == "active"), key=lambda m: m["sku"])
        if not base or not active:
            continue
        kept = [
            m
            for m in members
            if m["status"] != "deleted"
            and excluded_in_copy.get(m["sku"].casefold(), {"A"}) != {"E"}
        ]
        known = [stock.get(m["sku"].casefold()) for m in kept]
        known = [v for v in known if v is not None]
        lines[base] = {
            "base": base,
            "nome": active[0]["name"],
            "lotes": sorted(m["sku"] for m in kept),
            "categoria": active[0]["category"],
            "estoque": sum(known) if known else None,
            "contas": {},
        }
    listed = defaultdict(list)
    for row in built["rows"]:
        if row["situacao"] == LINKED and row["produto_sku"]:
            line = lines.get(sku_base(row["produto_sku"]))
            if line:
                listed[(line["base"], row["integration_id"])].append(row)
    for (base, integration_id), rows in listed.items():
        line = lines[base]
        every = all(r["virtual_ligado"] and r["virtual"] is not None for r in rows)
        number = line["estoque"]
        if every and number is not None:
            number = min(max(r["virtual"] for r in rows), number)
        line["contas"][integration_id] = {
            "numero": number,
            "anuncios": len(rows),
            "todos_virtual": every,
        }
    # M-809: the account's name from Cadastros › Contas, only in this answer (the Anúncios tab keeps
    # the integration's name); A–Z again after the change.
    names = _nomes_do_cadastro(built["accounts"], cached.get("contas_cadastro") or [])
    renamed = (
        {**a, "conta": names.get(a["integration_id"], a["conta"])}
        for a in built["accounts"].values()
    )
    accounts = sorted(
        renamed,
        key=lambda a: (_az(a["plataforma_nome"]), _az(a["conta"])),
    )
    return {
        # M-775: one column per platform of the register (and per code of an account outside it).
        "plataformas": [
            {"id": p["id"], "nome": p["nome"]}
            for p in _platforms(built["accounts"], built["plataformas"])
        ],
        "plataformas_cadastro": built["plataformas"],
        "contas": [
            {k: a[k] for k in ("integration_id", "conta", "plataforma", "equipe")} for a in accounts
        ],
        "rows": sorted(lines.values(), key=lambda r: (_az(r["nome"]), r["base"])),
    }


def apply(erp, db, key, kind, p):
    """The Organizar button left the tab (M-161/M-162): nothing is hidden any more, and the rows
    already in listing_hidden stay as they are. The commands stay known only to refuse them."""
    raise ERPError(
        "listings_organize_gone",
        "O Organizar saiu da aba Anúncios: nenhum anúncio é ocultado e nada foi alterado.",
        409,
    )
