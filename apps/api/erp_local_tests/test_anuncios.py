"""Produtos 2 › Anúncios, Produto x Anúncio and the Vincular menu (M-161 … M-164), from a copy of
DaVinci made here. Nothing is read from or written to DaVinci."""

import json
import sys
import types
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from test_core import run

from app.erp_local import listings, reference
from app.erp_local.api import create_app
from app.erp_local.core import ERPError, available_total
from app.erp_local.reference import FIELDS, ReferenceStore, validate_reference

STAMP = "2026-11-29T10:00:00+00:00"
LOCAL = {"X-ERP-Local": "1"}
ATLAS_S, ATLAS_M, FIORE, KFA, VR, MINI, MEGA = (
    "i-atlas-shopee",
    "i-atlas-ml",
    "i-fiore-ml",
    "i-kfa",
    "i-vr",
    "i-mini",
    "i-mega",
)
BANIDA, BLING = "i-banida", "i-bling"


def _row(kind, **values):
    row = dict.fromkeys(FIELDS[kind])
    row.update(values)
    return row


def integration(iid, platform, name, archived=None):
    return _row(
        "integrations",
        id=iid,
        platform=platform,
        name=name,
        status="active",
        archived_at=archived,
        vacation_mode=False,
        credentials_present=True,
        updated_at=STAMP,
    )


def product(pid, sku, situacao="A", stock=5):
    return _row(
        "products",
        id=pid,
        bling_product_id=pid,
        sku=sku,
        name="Nome " + sku,
        formato="S",
        situacao=situacao,
        stock=stock,
        reserved_stock=0,
        saldo_fisico=stock,
        saldo_virtual_total=stock,
        updated_at=STAMP,
    )


def link(lid, pid, iid, platform, external, variation=None, **extra):
    values = {
        "id": lid,
        "product_id": pid,
        "integration_id": iid,
        "platform": platform,
        "external_id": external,
        "variation_id": variation,
        "external_sku": None,
        "listing_title": "Anúncio " + lid,
        "stock": 4,
        "price": "10",
        "last_sync_status": "ok",
        "last_sync_at": STAMP,
        "updated_at": STAMP,
        "origem": "automatico",
        "estoque_virtual_ligado": False,
    }
    values.update(extra)
    return _row("links", **values)


def variation(vid, iid, platform, external, variation_id=None, **extra):
    values = {
        "id": vid,
        "integration_id": iid,
        "platform": platform,
        "external_id": external,
        "variation_id": variation_id,
        "titulo": "Título " + vid,
        "estoque_loja": 7,
        "status": "active",
        "status_loja": "NORMAL",
        "variacoes_nao_lidas": False,
        "visto_em": STAMP,
    }
    values.update(extra)
    return _row("variacoes", **values)


def listing(lid, iid, platform, external, **extra):
    values = {
        "id": lid,
        "integration_id": iid,
        "platform": platform,
        "external_id": external,
        "title": "Lista " + lid,
        "stock": 2,
        "status": "active",
        "imported_at": STAMP,
    }
    values.update(extra)
    return _row("sem_vinculo_lista", **values)


def capture(**kinds):
    data = {
        "version": 1,
        "source": "davinci_mirror",
        "read_only": "on",
        "captured_at": kinds.pop("captured_at", STAMP),
        **{kind: [] for kind in FIELDS},
    }
    data.update(kinds)
    data["coverage"] = {
        "products_total": len(data["products"]),
        "orders_total": 0,
        "orders_eligible": 0,
        "orders_window_days": 30,
        "orders_limit": 10000,
        "links_total": len(data["links"]),
        "links_limit": 400000,
        "variacoes_total": len(data["variacoes"]),
        "variacoes_limit": 400000,
    }
    return data


def load(erp, **kinds):
    return ReferenceStore(erp).replace(capture(**kinds))


def add(erp, sku, quantity=0, kind="simple", components=None):
    payload = {"sku": sku, "name": "ERP " + sku, "kind": kind}
    if components:
        payload["components"] = components
    run(erp, "product.create", payload)
    if quantity:
        run(
            erp,
            "stock.post",
            {"sku": sku, "depot": "geral", "type": "E", "quantity": str(quantity), "reason": "t"},
        )


def accounts():
    return [
        integration(ATLAS_S, "shopee", "Atlas"),
        integration(ATLAS_M, "ml", " atlas "),
        integration(FIORE, "ml", "fiore"),
        integration(KFA, "amazon", "kfa"),
        integration(VR, "magalu", "VR"),
        integration(MINI, "tiktok", "Mini"),
        integration(MEGA, "shopee", "mega"),
        integration(BANIDA, "ml", "Banida", archived="2026-11-09T21:41:52+00:00"),
        integration(BLING, "bling", "Bling"),
    ]


def scenario():
    products = [
        product("p1", "dg088.ci"),
        product("p2", "dg088.sp"),
        product("p3", "a015"),
        product("p4", "velho.sp", situacao="E"),
    ]
    links = [
        # Shopee by model, with its variation read: one row, the link's.
        link("l1", "p1", ATLAS_S, "shopee", "111", "1", external_sku="dg088.ci"),
        # Shopee legacy "item_model": the variation (222, 5) is the same key.
        link("l2", "p2", ATLAS_S, "shopee", "222_5", None, external_sku="dg088.sp"),
        # Shopee without a model: variation "0".
        link("l3", "p1", ATLAS_S, "shopee", "333", None, external_sku="dg088.ci"),
        # Product excluded in Bling: "Sem vínculo" (it gets 0), the product still shown.
        link("l4", "p4", ATLAS_M, "ml", "MLB1", None, external_sku="velho.sp", stock=0),
        # Dead: out, and its variation with it.
        link("l5", "p1", ATLAS_M, "ml", "MLB2", None, morto_desde=STAMP),
        # Archived account and Bling: out.
        link("l6", "p1", BANIDA, "ml", "MLB3", None),
        link("l7", "p1", BLING, "bling", "B1", None),
        # Amazon: anúncio = ASIN, SKU = seller-SKU.
        link("l8", "p3", KFA, "amazon", "a015", "B0FW5VDY42", external_sku="a015", stock=1641),
        # Automatic with another SKU at the store: " · SKU diferente".
        link("l9", "p1", ATLAS_M, "ml", "MLB4", "v1", external_sku="outro.sku"),
        # Manual over an automatic of an excluded product: "Antes: velho.sp".
        link(
            "l10",
            "p1",
            ATLAS_M,
            "ml",
            "MLB5",
            None,
            external_sku="zzz",
            origem="manual",
            auto_anterior_product_id="p4",
        ),
        # Its variation left the store / is a TikTok draft: out.
        link("l11", "p1", ATLAS_S, "shopee", "444", "9"),
        link("l12", "p1", MINI, "tiktok", "555", "7"),
        # Stock cap on.
        link(
            "l13",
            "p2",
            ATLAS_M,
            "ml",
            "MLB6",
            None,
            stock=3,
            estoque_virtual_ligado=True,
            estoque_virtual=3,
        ),
        # Shopee item whose other models were not read.
        link("l14", "p1", ATLAS_S, "shopee", "666", "1"),
        # Magalu: same key as a stage (a) listing below, shown once.
        link("l15", "p1", VR, "magalu", "dup", None, external_sku="dg088.ci"),
        # A dead link on fiore: its listing stays out of stage (a).
        link("l16", "p1", FIORE, "ml", "MLB9", None, morto_desde=STAMP),
    ]
    variations = [
        variation("v1", ATLAS_S, "shopee", "111", "1", sku_loja="dg088.ci"),
        variation("v2", ATLAS_S, "shopee", "222", "5", sku_loja="dg088.sp"),
        variation("v3", ATLAS_S, "shopee", "333", "0", sku_loja="dg088.ci"),
        variation("v4", ATLAS_M, "ml", "MLB2", None),
        variation("v5", ATLAS_S, "shopee", "444", "9", sumiu_em=STAMP),
        variation("v6", MINI, "tiktok", "555", "7", status_loja="DRAFT"),
        variation("v7", ATLAS_S, "shopee", "111", "2", sku_loja="dg088.ci", estoque_loja=0),
        variation("v8", ATLAS_S, "shopee", "666", None, variacoes_nao_lidas=True),
        variation("v9", KFA, "amazon", "a016", "B0X", asin="B0X", sku_loja="a016"),
        variation("v10", MINI, "tiktok", "777", "8", status_loja="FAILED"),
        variation("v11", ATLAS_S, "shopee", "888", "3", sumiu_em=STAMP),
        variation("v12", ATLAS_S, "shopee", "999", "4", sku_loja="dg088-ci", estoque_loja=-2),
    ]
    undone = [
        _row(
            "desfeitos",
            id="d1",
            integration_id=ATLAS_S,
            platform="shopee",
            external_id="999",
            variation_id="4",
            auto_anterior_product_id="p4",
        )
    ]
    stage_a = [
        listing("s1", VR, "magalu", "dg088-ci-a001-ci", sku="dg088.ci.a001.ci", stock=None),
        # Atlas (Shopee) already has variations: no stage (a) for it.
        listing("s2", ATLAS_S, "shopee", "121212"),
        listing("s3", MEGA, "shopee", "131313", sku="x1.ci-2"),
        listing("s4", VR, "magalu", "dup", sku="dg088.ci"),
        listing("s5", FIORE, "ml", "MLB9"),
        listing("s6", FIORE, "ml", "MLB10", sku="dg088.sp", stock=0),
        listing("s7", BANIDA, "ml", "MLB11"),
    ]
    teams = [{"id": ATLAS_S, "team": "1"}, {"id": ATLAS_M, "team": "2"}, {"id": VR, "team": "3"}]
    return {
        "products": products,
        "integrations": accounts(),
        "links": links,
        "variacoes": variations,
        "desfeitos": undone,
        "sem_vinculo_lista": stage_a,
        "teams": teams,
    }


@pytest.fixture
def tab(erp):
    add(erp, "dg088.ci", 10)
    add(erp, "dg088.sp", 3)
    add(erp, "a015", 9)
    load(erp, **scenario())
    return erp


def by_key(erp, **params):
    return {r["chave_id"]: r for r in listings.anuncios(erp, todas=True, **params)["rows"]}


# ---- the copy ------------------------------------------------------------------------------------


def test_the_new_copy_is_checked_field_by_field_with_its_coverage(erp, monkeypatch):
    data = capture(**scenario())
    assert validate_reference(data) is data
    for kind, field in [
        ("links", "morto_desde"),
        ("variacoes", "sumiu_em"),
        ("desfeitos", "auto_anterior_product_id"),
        ("sem_vinculo_lista", "imported_at"),
        ("teams", "team"),
    ]:
        broken = capture(**scenario())
        del broken[kind][0][field]
        with pytest.raises(ERPError, match="campos fora"):
            validate_reference(broken)
        extra = capture(**scenario())
        extra[kind][0]["faltou_em"] = None
        with pytest.raises(ERPError, match="campos fora"):
            validate_reference(extra)
    # A copy of before (no variations in the coverage, no new kinds) is refused whole.
    old = capture(**scenario())
    del old["coverage"]["variacoes_total"], old["coverage"]["variacoes_limit"]
    with pytest.raises(ERPError, match="Abrangência"):
        validate_reference(old)
    old = capture(**scenario())
    del old["variacoes"]
    with pytest.raises(ERPError, match="Formato"):
        validate_reference(old)
    # Fewer variations than DaVinci counted: incomplete, refused.
    short = capture(**scenario())
    short["coverage"]["variacoes_total"] += 1
    with pytest.raises(ERPError, match="variações está incompleta"):
        validate_reference(short)
    # Cut at the limit is accepted and said (copia.aviso), never silent.
    now = datetime.now(UTC)
    cut = capture(captured_at=now.isoformat(), **scenario())
    cut["coverage"]["links_total"], cut["coverage"]["links_limit"] = 20, len(cut["links"])
    ReferenceStore(erp).replace(cut)
    note = listings.anuncios(erp)["copia"]
    assert note["links_total"] == 20 and note["links_copiados"] == 16
    assert note["aviso"] == "A cópia do DaVinci veio cortada: 16 de 20 vínculos."
    # Older than 2 hours: said too.
    ReferenceStore(erp).replace(capture(captured_at=(now - timedelta(hours=3)).isoformat()))
    note = listings.anuncios(erp)["copia"]
    assert note["aviso"].endswith("a lista pode estar atrasada.") and "cortada" not in note["aviso"]
    ReferenceStore(erp).replace(capture(captured_at=now.isoformat()))
    assert listings.anuncios(erp)["copia"]["aviso"] is None
    # The per-kind limit (400.000, the SQL's LIMIT follows it).
    monkeypatch.setattr(reference, "KIND_LIMIT", 3)
    with pytest.raises(ERPError, match="Volume"):
        validate_reference(capture(**scenario()))
    sql = (reference.Path(reference.__file__).with_name("reference.sql")).read_text()
    assert sql.count("LIMIT 400000") == 2 and "'links_limit',400000" in sql
    assert "'variacoes_limit',400000" in sql and "'teams','[]'::json" in sql
    for kind in ("variacoes", "desfeitos", "sem_vinculo_lista"):
        assert f"'{kind}'," in sql
        assert all(field in sql for field in FIELDS[kind])
    assert "BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY" in sql and "ROLLBACK" in sql


def test_a_copy_kept_from_before_is_read_without_revalidating(erp):
    """Only replace() checks: rows already stored in the old format still list (no variations)."""
    with erp.connection() as db:
        ReferenceStore(erp)
        meta = {"captured_at": STAMP, "digest": "antes", "coverage": {"links_total": 1}}
        db.execute("INSERT INTO reference_meta VALUES (1,?)", (json.dumps(meta),))
        old_link = dict(link("l1", "p1", ATLAS_S, "shopee", "1", "2"))
        for k in ("origem", "estoque_virtual_ligado", "morto_desde", "listing_type"):
            old_link.pop(k)
        for kind, row in [
            ("links", old_link),
            ("products", product("p1", "dg088.ci")),
            ("integrations", integration(ATLAS_S, "shopee", "Atlas")),
        ]:
            db.execute(
                "INSERT INTO reference_rows VALUES (?,?,?,'')", (kind, row["id"], json.dumps(row))
            )
    reply = listings.anuncios(erp)
    assert [r["situacao"] for r in reply["rows"]] == ["Vinculado"]
    assert "ainda é a de antes" in reply["copia"]["aviso"]


def _fake_davinci(monkeypatch, value, teams=None, fail=False):
    """Doubles of DaVinci's session, of alertas_cerca and of team_scope (no Postgres here)."""
    seen = {"sql": [], "rolled_back": False, "disposed": False, "session": None}

    class Connection:
        async def exec_driver_sql(self, sql):
            seen["sql"].append(sql)
            return types.SimpleNamespace(scalar_one=lambda: value)

    class Session:
        async def __aenter__(self):
            seen["session"] = self
            return self

        async def __aexit__(self, *exc):
            return False

        async def connection(self):
            return Connection()

        async def rollback(self):
            seen["rolled_back"] = True

    async def dispose():
        seen["disposed"] = True

    async def equipes(session):
        assert session is seen["session"], "the teams come from the copy's own session"
        assert seen["sql"][0] == "SET TRANSACTION READ ONLY" and not seen["rolled_back"]
        if fail:
            raise RuntimeError("store_info")
        return teams or {}

    db = types.ModuleType("app.db")
    db.SessionLocal, db.engine = Session, types.SimpleNamespace(dispose=dispose)
    cerca = types.ModuleType("app.services.alertas_cerca")
    cerca.equipes_das_integracoes = equipes
    scope = types.ModuleType("app.deps.team_scope")
    scope.numero_da_equipe = {101: 1, 102: 2, 103: 3}.get
    for name, module in [
        ("app.db", db),
        ("app.services.alertas_cerca", cerca),
        ("app.deps.team_scope", scope),
    ]:
        monkeypatch.setitem(sys.modules, name, module)
    return seen


def test_local_reference_fills_the_teams_in_the_same_read_only_session(monkeypatch):
    one, three, other = uuid4(), uuid4(), uuid4()
    value = json.dumps(capture(**{**scenario(), "teams": []}))
    seen = _fake_davinci(monkeypatch, value, {one: 101, three: 103, other: 104})
    data = reference.LocalReference().read()
    assert data["teams"] == sorted(
        [{"id": str(one), "team": "1"}, {"id": str(three), "team": "3"}], key=lambda r: r["id"]
    )
    assert seen["sql"][:2] == ["SET TRANSACTION READ ONLY", "SET LOCAL statement_timeout = '25s'"]
    assert seen["sql"][2] == reference.reference_query() and "BEGIN" not in seen["sql"][2]
    assert seen["rolled_back"] and seen["disposed"]
    # The team lookup failing never costs the copy: it comes without teams.
    _fake_davinci(monkeypatch, value, fail=True)
    assert reference.LocalReference().read()["teams"] == []


# ---- the rows ------------------------------------------------------------------------------------


def test_one_row_per_live_link_and_per_variation_without_one_never_twice(tab):
    rows = by_key(tab)
    expected = {
        f"{ATLAS_S}|shopee|111|1": ("Vinculado", "l1"),
        f"{ATLAS_S}|shopee|222|5": ("Vinculado", "l2"),
        f"{ATLAS_S}|shopee|333|0": ("Vinculado", "l3"),
        f"{ATLAS_M}|ml|MLB1|": ("Sem vínculo", "l4"),
        f"{KFA}|amazon|a015|B0FW5VDY42": ("Vinculado", "l8"),
        f"{ATLAS_M}|ml|MLB4|v1": ("Vinculado", "l9"),
        f"{ATLAS_M}|ml|MLB5|": ("Vinculado", "l10"),
        f"{ATLAS_M}|ml|MLB6|": ("Vinculado", "l13"),
        f"{ATLAS_S}|shopee|666|1": ("Vinculado", "l14"),
        f"{VR}|magalu|dup|": ("Vinculado", "l15"),
        f"{ATLAS_S}|shopee|111|2": ("Sem vínculo", None),
        f"{ATLAS_S}|shopee|666|": ("Sem vínculo", None),
        f"{KFA}|amazon|a016|B0X": ("Sem vínculo", None),
        f"{ATLAS_S}|shopee|999|4": ("Sem vínculo", None),
        f"{VR}|magalu|dg088-ci-a001-ci|": ("Sem vínculo", None),
        f"{MEGA}|shopee|131313|": ("Sem vínculo", None),
        f"{FIORE}|ml|MLB10|": ("Sem vínculo", None),
    }
    assert {k: (r["situacao"], r["link_id"]) for k, r in rows.items()} == expected
    # Legacy Shopee and Shopee without a model, as the store shows them; the routes get the key
    # the way DaVinci keeps it.
    legacy = rows[f"{ATLAS_S}|shopee|222|5"]
    assert (legacy["anuncio"], legacy["variacao"]) == ("222", "5")
    assert legacy["chave"] == {
        "integration_id": ATLAS_S,
        "external_id": "222_5",
        "variation_id": None,
    }
    no_model = rows[f"{ATLAS_S}|shopee|333|0"]
    assert no_model["variacao"] == "" and no_model["chave"]["variation_id"] is None
    merged = rows[f"{ATLAS_S}|shopee|111|1"]
    assert merged["nome_anuncio"] == "Título v1" and merged["estoque_anuncio"] == 4
    assert merged["estoque_fonte"] == "enviado" and merged["status_loja"] == "NORMAL"
    assert merged["conta"] == "Atlas" and merged["equipe"] == "1"
    assert merged["plataforma_nome"] == "Shopee" and merged["produto_sku"] == "dg088.ci"
    assert rows[f"{ATLAS_M}|ml|MLB4|v1"]["conta"] == "atlas"  # trimmed
    assert rows[f"{ATLAS_M}|ml|MLB4|v1"]["plataforma_nome"] == "Mercado Livre"


def test_amazon_magalu_excluded_products_and_the_link_marks(tab):
    rows = by_key(tab)
    amazon = rows[f"{KFA}|amazon|a015|B0FW5VDY42"]
    assert (amazon["anuncio"], amazon["variacao"], amazon["sku_anuncio"]) == (
        "B0FW5VDY42",
        "",
        "a015",
    )
    assert amazon["chave"] == {
        "integration_id": KFA,
        "external_id": "a015",
        "variation_id": "B0FW5VDY42",
    }
    assert amazon["estoque_anuncio"] == 1641 and amazon["situacao"] == "Vinculado"
    unlinked_amazon = rows[f"{KFA}|amazon|a016|B0X"]
    assert (unlinked_amazon["anuncio"], unlinked_amazon["sku_anuncio"]) == ("B0X", "a016")
    magalu = rows[f"{VR}|magalu|dg088-ci-a001-ci|"]
    assert magalu["estoque_anuncio"] is None and magalu["estoque_fonte"] == "lido"
    assert magalu["sku_anuncio"] == "dg088.ci.a001.ci" and magalu["produto_sku"] is None
    excluded = rows[f"{ATLAS_M}|ml|MLB1|"]
    assert excluded["situacao"] == "Sem vínculo" and excluded["produto_situacao"] == "E"
    assert excluded["produto_sku"] == "velho.sp" and excluded["antes_sku"] == "velho.sp"
    assert excluded["sku_diferente"] is False
    assert rows[f"{ATLAS_M}|ml|MLB4|v1"]["sku_diferente"] is True
    manual = rows[f"{ATLAS_M}|ml|MLB5|"]
    assert manual["origem"] == "manual" and manual["sku_diferente"] is False
    assert manual["antes_sku"] == "velho.sp"
    capped = rows[f"{ATLAS_M}|ml|MLB6|"]
    assert capped["virtual_ligado"] is True and capped["virtual"] == 3
    assert rows[f"{ATLAS_S}|shopee|999|4"]["desfeito_a_mao"] is True
    assert rows[f"{ATLAS_S}|shopee|999|4"]["antes_sku"] == "velho.sp"
    assert rows[f"{ATLAS_S}|shopee|111|2"]["desfeito_a_mao"] is False
    # Shopee models not read yet: the item's line, its links, and stage (a) of Shopee.
    assert rows[f"{ATLAS_S}|shopee|666|"]["variacoes_nao_lidas"] is True
    assert rows[f"{ATLAS_S}|shopee|666|1"]["variacoes_nao_lidas"] is True
    assert rows[f"{MEGA}|shopee|131313|"]["variacoes_nao_lidas"] is True
    assert rows[f"{FIORE}|ml|MLB10|"]["variacoes_nao_lidas"] is False
    assert rows[f"{ATLAS_S}|shopee|111|1"]["variacoes_nao_lidas"] is False


def test_listing_hidden_no_longer_hides_and_organizar_is_refused_untouched(tab):
    with tab.connection() as db:
        db.executescript(listings.SCHEMA)
        db.execute("INSERT INTO listing_hidden VALUES ('l1','archived','adm','2026-11-20')")
    assert f"{ATLAS_S}|shopee|111|1" in by_key(tab)
    for kind, payload in [
        ("product.listings.organize", {"states": ["archived"]}),
        ("product.listings.show", {"ids": ["l1"]}),
    ]:
        with pytest.raises(ERPError, match="Organizar saiu"):
            run(tab, kind, payload)
    with tab.connection() as db:
        assert db.execute("SELECT id FROM listing_hidden").fetchall()[0][0] == "l1"


def test_filters_order_and_stable_pages(tab):
    everything = listings.anuncios(tab, todas=True)
    rows = everything["rows"]
    assert everything["total"] == len(rows) == 17
    order = [
        (r["plataforma_nome"], r["conta"].casefold(), r["nome_anuncio"].casefold()) for r in rows
    ]
    assert order == sorted(order)
    assert [r["plataforma_nome"] for r in rows][0] == "Amazon"
    paged, offset = [], 0
    while True:
        page = listings.anuncios(tab, offset=offset, limit=4)
        assert page["total"] == 17 and page["limit"] == 4
        if not page["rows"]:
            break
        paged += [r["chave_id"] for r in page["rows"]]
        offset += 4
    assert paged == [r["chave_id"] for r in rows]
    assert listings.anuncios(tab, limit=10000)["limit"] == 500
    assert listings.anuncios(tab)["limit"] == 100

    def keys(**params):
        return {r["chave_id"] for r in listings.anuncios(tab, todas=True, **params)["rows"]}

    assert all("|shopee|" in k for k in keys(plataforma="shopee"))
    assert keys(plataforma="shopee,amazon") == keys(plataforma="shopee") | keys(plataforma="amazon")
    atlas = keys(conta="ATLAS")
    assert {k.split("|")[0] for k in atlas} == {ATLAS_S, ATLAS_M}
    assert {k.split("|")[0] for k in keys(equipe="1,3")} == {ATLAS_S, VR}
    assert keys(equipe="2") == {k for k in atlas if k.startswith(ATLAS_M)}
    unlinked = keys(situacao="sem_vinculo")
    assert len(unlinked) == 8 and not unlinked & keys(situacao="vinculado")
    assert keys(situacao="vinculado,sem_vinculo") == {r["chave_id"] for r in rows}
    zero = keys(estoque_anuncio="zerado")
    assert f"{VR}|magalu|dg088-ci-a001-ci|" in zero  # "—" is Zerado
    assert f"{ATLAS_S}|shopee|111|2" in zero and f"{ATLAS_M}|ml|MLB1|" in zero
    assert keys(estoque_anuncio="negativo") == {f"{ATLAS_S}|shopee|999|4"}
    assert keys(virtual="com") == {f"{ATLAS_M}|ml|MLB6|"}
    assert len(keys(virtual="sem")) == 16
    positive = keys(estoque_produto="positivo")
    assert f"{ATLAS_S}|shopee|111|1" in positive and f"{ATLAS_S}|shopee|111|2" not in positive
    assert keys(q="B0FW5VDY42") == {f"{KFA}|amazon|a015|B0FW5VDY42"}
    assert keys(q="DG088.CI.A001") == {f"{VR}|magalu|dg088-ci-a001-ci|"}
    assert keys(q="título v7") == {f"{ATLAS_S}|shopee|111|2"}
    assert keys(q="nome velho.sp") == {f"{ATLAS_M}|ml|MLB1|"}
    reply = listings.anuncios(tab, conta="atlas", plataforma="ml")
    assert [a["integration_id"] for a in reply["contas_visiveis"]] == [ATLAS_M]
    assert reply["equipes"] == ["1", "2", "3"]
    names = {c["nome"].casefold(): c for c in reply["contas"]}
    assert names["atlas"]["integration_ids"] == sorted([ATLAS_M, ATLAS_S])
    assert names["atlas"]["plataformas"] == ["ml", "shopee"]
    assert "banida" not in names and "bling" not in names
    assert [c["nome"] for c in reply["contas"]] == ["Atlas", "fiore", "kfa", "mega", "Mini", "VR"]
    platforms = reply["plataformas"]
    assert [p["nome"] for p in platforms] == [
        "AliExpress",
        "Amazon",
        "Carrefour",
        "Magalu",
        "Mercado Livre",
        "Netshoes",
        "Shein",
        "Shopee",
        "Temu",
        "TikTok",
    ]
    assert {p["id"]: p["contas"] for p in platforms}["ml"] == 2
    assert {p["id"]: p["contas"] for p in platforms}["aliexpress"] == 0


def test_estoque_produto_is_the_number_of_the_products_list(tab):
    add(tab, "kit.ci", kind="kit", components=[{"sku": "dg088.ci", "quantity": "2"}])
    data = scenario()
    data["products"].append(product("p9", "kit.ci"))
    data["links"].append(link("l99", "p9", ATLAS_M, "ml", "MLB99", None))
    load(tab, **data)
    with TestClient(create_app(tab.database), base_url="http://127.0.0.1:8765") as c:
        listed = {
            i["sku"]: i["available"]
            for i in c.get("/api/erp-local/products/list", params={"limit": 100}).json()["items"]
        }
    snapshot = {p["sku"]: available_total(p["balances"]) for p in tab.snapshot()["products"]}
    rows = by_key(tab)
    for key, sku in [(f"{ATLAS_S}|shopee|111|1", "dg088.ci"), (f"{ATLAS_M}|ml|MLB99|", "kit.ci")]:
        assert Decimal(rows[key]["estoque_produto"]) == Decimal(listed[sku]) == snapshot[sku]
    assert rows[f"{ATLAS_M}|ml|MLB99|"]["estoque_produto"] == 5
    assert rows[f"{ATLAS_M}|ml|MLB1|"]["estoque_produto"] is None  # velho.sp is not in the ERP
    # A stock change in the ERP is seen on the next request (the rows themselves are kept).
    run(
        tab,
        "stock.post",
        {"sku": "dg088.ci", "depot": "geral", "type": "E", "quantity": "4", "reason": "t"},
    )
    assert by_key(tab)[f"{ATLAS_S}|shopee|111|1"]["estoque_produto"] == 14


# ---- Produto x Anúncio -------------------------------------------------------------------------


def test_sku_base_takes_off_only_the_sale_lot():
    assert listings.sku_base("dg116.ci") == listings.sku_base("DG116.SP") == "dg116"
    assert listings.sku_base("dg088.ci+a001.ci") == listings.sku_base("dg088.sp+a001.sp")
    assert listings.sku_base("dg088.sp+a001.sp") == "dg088+a001"
    for intact in ("b005.20", "uaf001m1.110", "uaf001m1.2l", "dg116.cd", "a030.us", "b009.8.12.20"):
        assert listings.sku_base(intact) == intact
    assert listings.sku_base("b005.20.ci") == "b005.20"


def test_produto_x_anuncio_rows_and_numbers_per_account(erp):
    for sku, quantity in [
        ("dg088.ci", 472),
        ("dg088.sp", 40),
        ("a001.ci", 900),
        ("a001.sp", 900),
        ("dg116.ci", 2),
        ("dg116.cd", 7),
        ("b005.20", 1),
        ("uaf001m1.110", 1),
        ("uaf001m1.2l", 1),
        ("so.inativo", 1),
        ("apagado.ci", 1),
        ("apagado.sp", 0),
    ]:
        add(erp, sku, quantity)
    for kit, lot in [("dg088.ci+a001.ci", "ci"), ("dg088.sp+a001.sp", "sp")]:
        add(
            erp,
            kit,
            kind="kit",
            components=[
                {"sku": f"dg088.{lot}", "quantity": "1"},
                {"sku": f"a001.{lot}", "quantity": "1"},
            ],
        )
    from test_product_details import batch_items, update

    update(erp, sku="so.inativo", status="inactive")
    run(erp, "product.delete", {"items": batch_items(erp, "apagado.sp")})
    products = [
        product("p1", "dg088.ci"),
        product("p2", "dg088.sp"),
        product("k1", "dg088.ci+a001.ci"),
        product("k2", "dg088.sp+a001.sp"),
        product("e1", "dg116.ci", situacao="E"),
        product("p6", "dg116.cd"),
    ]
    links = [
        link("a1", "k1", KFA, "amazon", "dg088.ci+a001.ci", "B1"),
        link("a2", "k2", ATLAS_M, "ml", "MLB1", None),
        link("a3", "k1", ATLAS_M, "ml", "MLB2", None),
        # All the links of the account capped: the greatest cap, up to the Estoque.
        link(
            "a4", "k1", ATLAS_S, "shopee", "1", "1", estoque_virtual_ligado=True, estoque_virtual=7
        ),
        link(
            "a5", "k2", ATLAS_S, "shopee", "1", "2", estoque_virtual_ligado=True, estoque_virtual=3
        ),
        # One capped, one not: the Estoque.
        link("a6", "k1", MINI, "tiktok", "9", "1", estoque_virtual_ligado=True, estoque_virtual=2),
        link("a7", "k2", MINI, "tiktok", "9", "2"),
        # A cap above the Estoque: the Estoque.
        link(
            "a8",
            "p1",
            VR,
            "magalu",
            "dg088-ci",
            None,
            estoque_virtual_ligado=True,
            estoque_virtual=9999,
        ),
        # Not "Vinculado": dead, archived, excluded product.
        link("a9", "p2", FIORE, "ml", "MLB3", None, morto_desde=STAMP),
        link("a10", "p2", BANIDA, "ml", "MLB4", None),
        link("a11", "e1", ATLAS_M, "ml", "MLB5", None),
    ]
    load(erp, products=products, integrations=accounts(), links=links)
    reply = listings.produto_anuncio(erp)
    lines = {r["base"]: r for r in reply["rows"]}
    assert "so.inativo" not in lines  # no active member
    assert {
        "dg088",
        "dg088+a001",
        "dg116",
        "dg116.cd",
        "b005.20",
        "uaf001m1.110",
        "uaf001m1.2l",
    } <= set(lines)
    kit = lines["dg088+a001"]
    assert kit["lotes"] == ["dg088.ci+a001.ci", "dg088.sp+a001.sp"] and kit["estoque"] == 512
    assert kit["nome"] == "ERP dg088.ci+a001.ci"
    assert lines["dg088"]["estoque"] == 512 and lines["dg088"]["lotes"] == ["dg088.ci", "dg088.sp"]
    assert lines["apagado"]["lotes"] == ["apagado.ci"] and lines["apagado"]["estoque"] == 1
    assert kit["contas"] == {
        KFA: {"numero": 512, "anuncios": 1, "todos_virtual": False},
        ATLAS_M: {"numero": 512, "anuncios": 2, "todos_virtual": False},
        ATLAS_S: {"numero": 7, "anuncios": 2, "todos_virtual": True},
        MINI: {"numero": 512, "anuncios": 2, "todos_virtual": False},
    }
    assert lines["dg088"]["contas"] == {VR: {"numero": 512, "anuncios": 1, "todos_virtual": True}}
    assert lines["dg116"]["contas"] == {}  # the excluded product's link is "Sem vínculo"
    assert [p["nome"] for p in reply["plataformas"]][4] == "Mercado Livre"
    assert len(reply["plataformas"]) == 10
    assert {c["integration_id"] for c in reply["contas"]} == {
        ATLAS_S,
        ATLAS_M,
        FIORE,
        KFA,
        VR,
        MINI,
        MEGA,
    }
    assert reply["rows"] == sorted(
        reply["rows"], key=lambda r: (listings._az(r["nome"]), r["base"])
    )


# ---- the Vincular menu ---------------------------------------------------------------------------


def test_the_vincular_menu_offers_active_products_and_one_suggestion(tab):
    add(tab, "dg088.ci+a001.ci")
    add(tab, "dg088.ci.a001", 0)
    add(tab, "dg088-ci-a001", 0)
    add(tab, "parado.ci")
    from test_product_details import update

    update(tab, sku="parado.ci", status="inactive")
    data = scenario()
    data["products"] += [
        product("k1", "dg088.ci+a001.ci"),
        product("k2", "dg088.ci.a001"),
        product("k3", "dg088-ci-a001"),
        product("x9", "parado.ci"),
    ]
    data["variacoes"].append(
        variation("v20", ATLAS_S, "shopee", "50", "1", sku_loja="DG088 CI A001")
    )
    load(tab, **data)
    # Magalu: the listing number counts too (dg088-ci-a001-ci = dg088.ci+a001.ci): one product.
    menu = listings.produtos_para_vincular(tab, chave_id=f"{VR}|magalu|dg088-ci-a001-ci|")
    assert menu["sugestao"] == {
        "id": "k1",
        "sku": "dg088.ci+a001.ci",
        "nome": "ERP dg088.ci+a001.ci",
    }
    assert menu["busca_inicial"] == "dg088.ci+a001.ci"
    assert [i["sku"] for i in menu["itens"]] == ["dg088.ci+a001.ci"]
    # Two products with the same SKU but the punctuation: no suggestion.
    two = listings.produtos_para_vincular(tab, chave_id=f"{ATLAS_S}|shopee|50|1")
    assert two["sugestao"] is None and two["busca_inicial"] == "DG088"
    assert [i["sku"] for i in two["itens"]] == [
        "dg088-ci-a001",
        "dg088.ci",
        "dg088.ci+a001.ci",
        "dg088.ci.a001",
        "dg088.sp",
    ]
    # Only active ones (and only those DaVinci's copy has, with its id); A–Z; q in SKU and name.
    every = listings.produtos_para_vincular(tab, q="")
    skus = [i["sku"] for i in every["itens"]]
    assert "parado.ci" not in skus and "demo.aparelho" not in skus and skus == sorted(skus)
    assert every["total"] == every["mostrando"] == 6
    assert {i["id"] for i in every["itens"]} >= {"p1", "p2", "p3", "k1", "k2"}
    assert [i["sku"] for i in listings.produtos_para_vincular(tab, q="ERP A015")["itens"]] == [
        "a015"
    ]
    # Linked row: the search starts at the product's SKU; no suggestion is offered there.
    linked = listings.produtos_para_vincular(tab, chave_id=f"{ATLAS_M}|ml|MLB4|v1")
    assert linked["busca_inicial"] == "dg088.ci" and linked["sugestao"] is None
    # Without a suggestion: the listing SKU up to the first ".", "-", "+" or space.
    first = listings.produtos_para_vincular(tab, chave_id=f"{MEGA}|shopee|131313|")
    assert first["busca_inicial"] == "x1" and first["sugestao"] is None
    assert first["itens"] == [] and first["total"] == 0
    # "dg088-ci" at the store is dg088.ci, one product: suggested on any platform.
    shopee = listings.produtos_para_vincular(tab, chave_id=f"{ATLAS_S}|shopee|999|4")
    assert shopee["sugestao"]["sku"] == "dg088.ci" and shopee["busca_inicial"] == "dg088.ci"
    assert listings.produtos_para_vincular(tab, chave_id="nada")["busca_inicial"] == ""


def test_the_vincular_menu_shows_at_most_fifty(erp):
    skus = [f"z{n:03d}" for n in range(60)]
    for sku in skus:
        add(erp, sku)
    load(
        erp,
        products=[product(f"id{n}", sku) for n, sku in enumerate(skus)],
        integrations=accounts(),
    )
    menu = listings.produtos_para_vincular(erp, q="z")
    assert menu["mostrando"] == 50 and menu["total"] == 60
    assert menu["itens"][0] == {"id": "id0", "sku": "z000", "nome": "ERP z000"}


def test_uuid_ids_from_davinci_are_text_in_the_rows(erp):
    iid = str(UUID(int=7))
    load(
        erp,
        products=[product("p1", "dg088.ci")],
        integrations=[integration(iid, "shopee", "Atlas")],
        links=[link("l1", "p1", iid, "shopee", "1", "2")],
    )
    (row,) = listings.anuncios(erp)["rows"]
    assert row["chave_id"] == f"{iid}|shopee|1|2" and row["integration_id"] == iid
    assert row["equipe"] is None


def test_the_routes_answer_from_an_empty_base(tmp_path):
    with TestClient(create_app(tmp_path / "api.sqlite3"), base_url="http://127.0.0.1:8765") as c:
        c.app.state.erp.command("seed", "demo.seed", {})
        page = c.get("/api/erp-local/anuncios", params={"limit": 5, "todas": 0})
        assert page.status_code == 200 and page.json()["rows"] == []
        assert page.json()["copia"]["aviso"].startswith("Ainda não chegou a cópia")
        assert len(page.json()["plataformas"]) == 10
        assert c.get("/api/erp-local/anuncios", params={"todas": 2}).status_code == 422
        pxa = c.get("/api/erp-local/produto-anuncio").json()
        assert [r["base"] for r in pxa["rows"]] == ["demo.aparelho", "demo.fone", "demo.kit"]
        assert all(r["contas"] == {} for r in pxa["rows"]) and pxa["contas"] == []
        assert c.get("/api/erp-local/anuncios/produtos").json()["itens"] == []
        assert c.get("/api/erp-local/listings").status_code == 404  # the old tab's list left


def test_the_homolog_copy_follows_the_new_copy_into_the_tabs(tmp_path):
    """erp_homolog: the copy that arrives from the real base every 10 min (homolog.follow) reaches
    Anúncios and Produto x Anúncio, and the copy warning says when it was taken."""
    from app.erp_local import homolog
    from app.erp_local.core import LocalERP

    live_path, copy_path = tmp_path / "live.sqlite3", tmp_path / "homolog.sqlite3"
    live = LocalERP(live_path)
    live.command("seed", "demo.seed", {})
    ReferenceStore(live).replace(capture(**scenario()))
    assert homolog.seed(live_path, copy_path)
    copy = LocalERP(copy_path)
    before = listings.anuncios(copy, todas=True)
    assert before["copia"]["captured_at"] == STAMP
    assert not any(r["anuncio"] == "MLB999" for r in before["rows"])
    data = scenario()
    data["links"].append(link("l99", "p1", ATLAS_M, "ml", "MLB999", None, external_sku="dg088.ci"))
    newer = "2026-11-29T11:00:00+00:00"
    ReferenceStore(live).replace(capture(captured_at=newer, **data))
    homolog.follow(copy, live_path, reference=True)
    after = listings.anuncios(copy, todas=True)
    assert after["total"] == before["total"] + 1
    assert any(r["anuncio"] == "MLB999" for r in after["rows"])
    assert after["copia"]["captured_at"] == newer
    assert ReferenceStore(copy).info()["snapshot"]["captured_at"] == newer


def test_the_search_takes_a_whole_listing_name_pasted_from_the_tab(tmp_path):
    """The longest listing name in DaVinci has 189 letters: pasted whole into "Buscar por SKU ou
    nome...", it finds its row (and the Vincular menu takes as much)."""
    words = "Kit 3 Malas De Viagem Bordo P M G Rígida Polipropileno Com Rodinhas 360 Cadeado "
    title = (words * 3)[:189]
    with TestClient(create_app(tmp_path / "api.sqlite3"), base_url="http://127.0.0.1:8765") as c:
        erp = c.app.state.erp
        erp.command("seed", "demo.seed", {})
        load(
            erp,
            products=[product("p1", "dg088.ci")],
            integrations=[integration("i1", "ml", "atlas")],
            links=[link("l1", "p1", "i1", "ml", "MLB1", None, listing_title=title)],
        )
        found = c.get("/api/erp-local/anuncios", params={"q": title})
        assert found.status_code == 200 and found.json()["total"] == 1
        assert found.json()["rows"][0]["nome_anuncio"] == title
        assert c.get("/api/erp-local/anuncios", params={"q": "x" * 301}).status_code == 422
        menu = c.get("/api/erp-local/anuncios/produtos", params={"q": title})
        assert menu.status_code == 200 and menu.json()["itens"] == []
