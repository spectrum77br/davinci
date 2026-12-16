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
# Every Situação: the list without the filter leaves "Produto não encontrado" and "Nada a
# vincular" out.
EVERY = ",".join(listings.SITUATIONS)
ENDED, UNPUBLISHED, NO_CODE = (
    "Anúncio encerrado na loja",
    "Anúncio não publicado na Magalu",
    "Anúncio sem código na loja",
)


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


def undone(did, iid, platform, external, variation_id=None, before=None):
    """A key whose link a person undid by hand (vinculo_desfeito)."""
    return _row(
        "desfeitos",
        id=did,
        integration_id=iid,
        platform=platform,
        external_id=external,
        variation_id=variation_id,
        auto_anterior_product_id=before,
    )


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
        # Product excluded in Bling and no active one with the code: "Nada a vincular" (it gets
        # 0), the product still shown.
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
    undone_by_hand = [undone("d1", ATLAS_S, "shopee", "999", "4", before="p4")]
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
        "desfeitos": undone_by_hand,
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
    """Every row of the tab ("Nada a vincular" too: the list without the filter leaves it out)."""
    params.setdefault("situacao", EVERY)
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
    for kind in ("variacoes", "desfeitos", "sem_vinculo_lista", "equipes"):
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
    """Doubles of DaVinci's session, of alertas_cerca and of services/equipes (no Postgres here).
    The register has a fourth team (104 → 4, M-939); 201 is a person's code, not a team."""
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

    async def cadastro(session=None):
        assert session is seen["session"], "the register comes from the copy's own session"
        return [{"id": 100 + n, "numero": n, "nome": f"Equipe {n}"} for n in (1, 2, 3, 4)]

    equipes_mod = types.ModuleType("app.services.equipes")
    equipes_mod.equipes_do_cadastro = cadastro
    for name, module in [
        ("app.db", db),
        ("app.services.alertas_cerca", cerca),
        ("app.services.equipes", equipes_mod),
    ]:
        monkeypatch.setitem(sys.modules, name, module)
    return seen


def test_local_reference_fills_the_teams_in_the_same_read_only_session(monkeypatch):
    one, three, four, other = uuid4(), uuid4(), uuid4(), uuid4()
    value = json.dumps(capture(**{**scenario(), "teams": []}))
    seen = _fake_davinci(monkeypatch, value, {one: 101, three: 103, four: 104, other: 201})
    data = reference.LocalReference().read()
    assert data["teams"] == sorted(
        [
            {"id": str(one), "team": "1"},
            {"id": str(three), "team": "3"},
            {"id": str(four), "team": "4"},
        ],
        key=lambda r: r["id"],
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
        f"{ATLAS_M}|ml|MLB1|": ("Produto não encontrado", "l4"),
        f"{KFA}|amazon|a015|B0FW5VDY42": ("Vinculado", "l8"),
        f"{ATLAS_M}|ml|MLB4|v1": ("Vinculado", "l9"),
        f"{ATLAS_M}|ml|MLB5|": ("Vinculado", "l10"),
        f"{ATLAS_M}|ml|MLB6|": ("Vinculado", "l13"),
        f"{ATLAS_S}|shopee|666|1": ("Vinculado", "l14"),
        f"{VR}|magalu|dup|": ("Vinculado", "l15"),
        f"{ATLAS_S}|shopee|111|2": ("Sem vínculo", None),
        # The item whose models were not read has no code yet: unknown, not absent (30/11).
        f"{ATLAS_S}|shopee|666|": ("Sem vínculo", None),
        f"{KFA}|amazon|a016|B0X": ("Produto não encontrado", None),
        f"{ATLAS_S}|shopee|999|4": ("Sem vínculo", None),
        f"{VR}|magalu|dg088-ci-a001-ci|": ("Produto não encontrado", None),
        f"{MEGA}|shopee|131313|": ("Produto não encontrado", None),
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
    assert rows[f"{ATLAS_M}|ml|MLB4|v1"]["plataforma_nome"] == "ML"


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
    # M-812: "Produto excluído no Bling" is "Produto não encontrado" (the screen does not name Bling).
    assert excluded["situacao"] == "Produto não encontrado" and excluded["produto_situacao"] == "E"
    assert excluded["motivo"] is None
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
    # 17 rows, 4 of them "Nada a vincular": out of the list while the Situação filter is off.
    assert everything["total"] == len(rows) == 13 and everything["fora_da_lista"] == 4
    order = [
        (r["plataforma_nome"].casefold(), r["conta"].casefold(), r["nome_anuncio"].casefold())
        for r in rows
    ]
    assert order == sorted(order)
    assert [r["plataforma_nome"] for r in rows][0] == "Amazon"
    paged, offset = [], 0
    while True:
        page = listings.anuncios(tab, offset=offset, limit=4)
        assert page["total"] == 13 and page["limit"] == 4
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
    assert len(unlinked) == 4 and not unlinked & keys(situacao="vinculado")
    assert keys(situacao="vinculado,sem_vinculo") == {r["chave_id"] for r in rows}
    zero = keys(estoque_anuncio="zerado", situacao=EVERY)
    assert f"{VR}|magalu|dg088-ci-a001-ci|" in zero  # "—" is Zerado
    assert f"{ATLAS_S}|shopee|111|2" in zero and f"{ATLAS_M}|ml|MLB1|" in zero
    assert keys(estoque_anuncio="negativo") == {f"{ATLAS_S}|shopee|999|4"}
    assert keys(virtual="com") == {f"{ATLAS_M}|ml|MLB6|"}
    assert len(keys(virtual="sem")) == 12 and len(keys(virtual="sem", situacao=EVERY)) == 16
    positive = keys(estoque_produto="positivo")
    assert f"{ATLAS_S}|shopee|111|1" in positive and f"{ATLAS_S}|shopee|111|2" not in positive
    assert keys(q="B0FW5VDY42") == {f"{KFA}|amazon|a015|B0FW5VDY42"}
    assert keys(q="DG088.CI.A001", situacao=EVERY) == {f"{VR}|magalu|dg088-ci-a001-ci|"}
    assert keys(q="título v7") == {f"{ATLAS_S}|shopee|111|2"}
    assert keys(q="nome velho.sp", situacao=EVERY) == {f"{ATLAS_M}|ml|MLB1|"}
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
        "ML",
        "Netshoes",
        "Shein",
        "Shopee",
        "Site",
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


# ---- Situação: what is left to do with a row that has no live product (30/11) --------------------


def situations(**kinds):
    """(situacao, motivo) of every row build() makes from these kinds, by key."""
    copy = {kind: [] for kind in listings.KINDS}
    copy.update({"integrations": accounts(), **kinds})
    rows = listings.build(copy)["rows"]
    assert all(r["motivo"] is None for r in rows if r["situacao"] != "Nada a vincular")
    return {r["chave_id"]: (r["situacao"], r["motivo"]) for r in rows}


def test_rule_1_the_generic_skus_are_avulso_unless_linked_to_a_live_product():
    rows = situations(
        products=[
            product("p1", "dg088.ci"),
            product("p4", "velho.sp", situacao="E"),
            product("px", "xx1"),
            product("py", "xx2"),
        ],
        links=[
            # Linked to a live product: "Vinculado", whatever the SKU at the store.
            link("l1", "p1", ATLAS_S, "shopee", "1", "1", external_sku="xx1"),
            link("l3", "py", ATLAS_S, "shopee", "4", "1", external_sku="xx2"),
            # The product was excluded: no live product, the SKU decides.
            link("l2", "p4", ATLAS_M, "ml", "MLB1", None, external_sku="XX1"),
            link("l4", "p4", ATLAS_M, "ml", "MLB2", None, external_sku="xx2"),
        ],
        variacoes=[
            variation("v1", ATLAS_S, "shopee", "1", "1", sku_loja="xx1"),
            # A generic code is "Sem vínculo" even with an active product on it: not meant to be linked.
            variation("v2", ATLAS_S, "shopee", "1", "2", sku_loja="xx1"),
            variation("v5", ATLAS_S, "shopee", "4", "2", sku_loja="xx2"),
            # Ended at the store with a generic code: the generic code comes first.
            variation("v3", ATLAS_S, "shopee", "2", "1", sku_loja=" XX-1 ", status="closed"),
            # "xx" and a number, whichever (owner, 30/11: "xx2 a xx13 também são avulso").
            variation("v4", ATLAS_S, "shopee", "3", "1", sku_loja="xx10"),
            variation("v6", ATLAS_S, "shopee", "3", "2", sku_loja="XX13"),
            variation("v7", ATLAS_S, "shopee", "3", "3", sku_loja="xx007"),
        ],
        sem_vinculo_lista=[
            listing("s1", MEGA, "shopee", "9", sku="xx1"),
            listing("s2", MEGA, "shopee", "10", sku="Xx-3"),
        ],
    )
    assert rows == {
        f"{ATLAS_S}|shopee|1|1": ("Vinculado", None),
        f"{ATLAS_S}|shopee|4|1": ("Vinculado", None),
        f"{ATLAS_M}|ml|MLB1|": ("Sem vínculo", None),
        f"{ATLAS_M}|ml|MLB2|": ("Sem vínculo", None),
        f"{ATLAS_S}|shopee|1|2": ("Sem vínculo", None),
        f"{ATLAS_S}|shopee|4|2": ("Sem vínculo", None),
        f"{ATLAS_S}|shopee|2|1": ("Sem vínculo", None),
        f"{ATLAS_S}|shopee|3|1": ("Sem vínculo", None),
        f"{ATLAS_S}|shopee|3|2": ("Sem vínculo", None),
        f"{ATLAS_S}|shopee|3|3": ("Sem vínculo", None),
        f"{MEGA}|shopee|9|": ("Sem vínculo", None),
        f"{MEGA}|shopee|10|": ("Sem vínculo", None),
    }


def test_rule_1_only_xx_and_a_number_is_avulso():
    """No number, a sale lot or a letter after the number, something before "xx": not a generic
    SKU, the next rules decide (here no active product has any of these codes)."""
    others = ["xx", "xx1.ci", "xx1ci", "axx1", "xx1a"]
    rows = situations(
        products=[product("p1", "dg088.ci")],
        variacoes=[
            variation(f"v{n}", ATLAS_S, "shopee", "1", str(n), sku_loja=sku)
            for n, sku in enumerate(others)
        ],
    )
    assert rows == {
        f"{ATLAS_S}|shopee|1|{n}": ("Produto não encontrado", None) for n in range(len(others))
    }
    # With an active product they are a row like any other: xx1.ci is xx1 in another sale lot.
    rows = situations(
        products=[product("px", "xx1"), product("pa", "axx1")],
        variacoes=[
            variation("v1", ATLAS_S, "shopee", "1", "1", sku_loja="xx1.ci"),
            variation("v2", ATLAS_S, "shopee", "1", "2", sku_loja="AXX-1"),
            variation("v3", ATLAS_S, "shopee", "1", "3", sku_loja="xx1a"),
        ],
    )
    assert rows == {
        f"{ATLAS_S}|shopee|1|1": ("Sem vínculo", None),
        f"{ATLAS_S}|shopee|1|2": ("Sem vínculo", None),
        f"{ATLAS_S}|shopee|1|3": ("Produto não encontrado", None),
    }


def test_rule_2_a_link_undone_by_hand_stays_sem_vinculo_whatever_else(erp):
    """The screen tells the person "Para voltar, marque o produto de novo": that row has to be in
    the list. Each undone row has a twin nobody undid, which the next rules leave out."""
    poofy = "i-poofy"
    load(
        erp,
        integrations=[*accounts(), integration(poofy, "magalu", "poofy")],
        products=[product("p1", "dg088.ci"), product("px", "xx1")],
        variacoes=[
            # No code at all; a code no active product has; ended at the store (ML and TikTok).
            variation("v1", ATLAS_S, "shopee", "1", "1"),
            variation("v2", ATLAS_S, "shopee", "1", "2"),
            variation("v3", ATLAS_S, "shopee", "2", "1", sku_loja="nada.ci"),
            variation("v4", ATLAS_S, "shopee", "2", "2", sku_loja="nada.ci"),
            variation("v5", ATLAS_M, "ml", "MLB1", None, sku_loja="dg088.ci", status="closed"),
            variation("v6", ATLAS_M, "ml", "MLB2", None, sku_loja="dg088.ci", status="closed"),
            variation("t1", MINI, "tiktok", "1", "1", status="inactive", status_loja="DELETED"),
            variation("t2", MINI, "tiktok", "1", "2", status="inactive", status_loja="DELETED"),
            # Not published at Magalu, read by variation.
            variation("m1", poofy, "magalu", "nada-1", None, status="paused"),
            variation("m2", poofy, "magalu", "nada-2", None, status="paused"),
            # The generic SKU comes first: undone or not, it is "Sem vínculo" ("Avulso" until 12/12).
            variation("v7", ATLAS_S, "shopee", "3", "1", sku_loja="xx1"),
        ],
        # Stage (a): blocked by Magalu, and ML with no code (Shopee's is not read yet: rule 6).
        sem_vinculo_lista=[
            listing("s1", VR, "magalu", "dg088-ci", status="inactive"),
            listing("s2", VR, "magalu", "dg088-ci-2", sku="dg088.ci", status="inactive"),
            listing("s3", FIORE, "ml", "MLB9"),
            listing("s4", FIORE, "ml", "MLB10"),
        ],
        desfeitos=[
            undone("d1", ATLAS_S, "shopee", "1", "1"),
            undone("d2", ATLAS_S, "shopee", "2", "1"),
            undone("d3", ATLAS_M, "ml", "MLB1"),
            undone("d4", MINI, "tiktok", "1", "1"),
            undone("d5", poofy, "magalu", "nada-1"),
            undone("d6", ATLAS_S, "shopee", "3", "1"),
            undone("d7", VR, "magalu", "dg088-ci"),
            undone("d8", FIORE, "ml", "MLB9"),
        ],
    )
    got = {k: (r["situacao"], r["motivo"], r["desfeito_a_mao"]) for k, r in by_key(erp).items()}
    assert got == {
        f"{ATLAS_S}|shopee|1|1": ("Sem vínculo", None, True),
        f"{ATLAS_S}|shopee|1|2": ("Nada a vincular", NO_CODE, False),
        f"{ATLAS_S}|shopee|2|1": ("Sem vínculo", None, True),
        f"{ATLAS_S}|shopee|2|2": ("Produto não encontrado", None, False),
        f"{ATLAS_M}|ml|MLB1|": ("Sem vínculo", None, True),
        f"{ATLAS_M}|ml|MLB2|": ("Nada a vincular", ENDED, False),
        f"{MINI}|tiktok|1|1": ("Sem vínculo", None, True),
        f"{MINI}|tiktok|1|2": ("Nada a vincular", ENDED, False),
        f"{poofy}|magalu|nada-1|": ("Sem vínculo", None, True),
        f"{poofy}|magalu|nada-2|": ("Nada a vincular", UNPUBLISHED, False),
        f"{ATLAS_S}|shopee|3|1": ("Sem vínculo", None, True),
        f"{VR}|magalu|dg088-ci|": ("Sem vínculo", None, True),
        f"{VR}|magalu|dg088-ci-2|": ("Nada a vincular", UNPUBLISHED, False),
        f"{FIORE}|ml|MLB9|": ("Sem vínculo", None, True),
        f"{FIORE}|ml|MLB10|": ("Nada a vincular", NO_CODE, False),
    }
    # Every undone row is in the list as it opens; only the twins are left out.
    listed = listings.anuncios(erp)
    assert {r["chave_id"] for r in listed["rows"]} == {k for k, row in got.items() if row[2]}
    assert listed["total"] == 8 and listed["fora_da_lista"] == 7
    unlinked = listings.anuncios(erp, situacao="sem_vinculo")
    # M-812: the xx1 one too ("Avulso" until 12/12).
    assert unlinked["total"] == 8 and all(r["desfeito_a_mao"] for r in unlinked["rows"])


def test_rule_2_shopee_keeps_the_mark_of_an_ad_with_no_model_on_model_0():
    """DaVinci writes the mark of a Shopee listing with no model on variation "0"
    (vinculo_manual.normalizar_chave). A row with no variation of its own (variations not read
    yet, or stage (a)) is that same listing: the mark counts, and the row is not left out."""
    not_read = {"variacoes_nao_lidas": True, "sku_loja": "nada.ci"}
    copy = {kind: [] for kind in listings.KINDS}
    copy.update(
        integrations=accounts(),
        products=[product("p1", "dg088.ci"), product("p6", "velho.sp", situacao="E")],
        variacoes=[
            variation("v1", ATLAS_S, "shopee", "1", None, **not_read),
            # Its twin nobody undid; and a mark on another model is not the listing's.
            variation("v2", ATLAS_S, "shopee", "2", None, **not_read),
            variation("v3", ATLAS_S, "shopee", "3", None, **not_read),
        ],
        sem_vinculo_lista=[
            listing("s1", MEGA, "shopee", "9", sku="nada.ci"),
            listing("s2", MEGA, "shopee", "10", sku="nada.ci"),
            # Only Shopee has the model "0": an ML mark is on the key as it is.
            listing("s3", FIORE, "ml", "MLB9", sku="nada.ci"),
        ],
        desfeitos=[
            undone("d1", ATLAS_S, "shopee", "1", "0", before="p6"),
            undone("d2", ATLAS_S, "shopee", "3", "77"),
            undone("d3", MEGA, "shopee", "9", "0"),
            undone("d4", FIORE, "ml", "MLB9", "0"),
        ],
    )
    rows = {r["chave_id"]: r for r in listings.build(copy)["rows"]}
    got = {k: (r["situacao"], r["motivo"], r["desfeito_a_mao"]) for k, r in rows.items()}
    assert got == {
        f"{ATLAS_S}|shopee|1|": ("Sem vínculo", None, True),
        f"{ATLAS_S}|shopee|2|": ("Produto não encontrado", None, False),
        f"{ATLAS_S}|shopee|3|": ("Produto não encontrado", None, False),
        f"{MEGA}|shopee|9|": ("Sem vínculo", None, True),
        f"{MEGA}|shopee|10|": ("Produto não encontrado", None, False),
        f"{FIORE}|ml|MLB9|": ("Produto não encontrado", None, False),
    }
    # The automatic link it had before the person undid it comes with the mark.
    assert rows[f"{ATLAS_S}|shopee|1|"]["antes_sku"] == "velho.sp"


def test_rule_2_a_mark_left_on_a_link_with_no_live_product_counts_too():
    """DaVinci drops the mark when the key is linked again, so a live link does not have one; if
    one is left, the row whose product was excluded stays in the list. "Vinculado" is not
    touched, and the generic SKU still comes first."""
    rows = listings.build(
        {
            **{kind: [] for kind in listings.KINDS},
            "integrations": accounts(),
            "products": [product("p1", "dg088.ci"), product("p6", "velho.sp", situacao="E")],
            "links": [
                link("l1", "p6", ATLAS_S, "shopee", "1", "1", external_sku="velho.sp"),
                link("l2", "p6", ATLAS_S, "shopee", "1", "2", external_sku="velho.sp"),
                link("l3", "p1", ATLAS_S, "shopee", "1", "3", external_sku="dg088.ci"),
                link("l4", "p6", ATLAS_S, "shopee", "1", "4", external_sku="xx2"),
                # Shopee with no model: the link and the mark are both on model "0".
                link("l5", "p6", ATLAS_S, "shopee", "2", None, external_sku="velho.sp"),
            ],
            "desfeitos": [
                undone("d1", ATLAS_S, "shopee", "1", "1"),
                undone("d3", ATLAS_S, "shopee", "1", "3"),
                undone("d4", ATLAS_S, "shopee", "1", "4"),
                undone("d5", ATLAS_S, "shopee", "2", "0"),
            ],
        }
    )["rows"]
    got = {r["chave_id"]: (r["situacao"], r["motivo"], r["desfeito_a_mao"]) for r in rows}
    assert got == {
        f"{ATLAS_S}|shopee|1|1": ("Sem vínculo", None, True),
        f"{ATLAS_S}|shopee|1|2": ("Produto não encontrado", None, False),
        f"{ATLAS_S}|shopee|1|3": ("Vinculado", None, False),
        f"{ATLAS_S}|shopee|1|4": ("Sem vínculo", None, True),
        f"{ATLAS_S}|shopee|2|0": ("Sem vínculo", None, True),
    }


def test_rule_3_an_ad_the_store_gave_as_ended_is_nada_a_vincular():
    same = {"sku_loja": "dg088.ci"}  # an active product has this code: only the status decides
    rows = situations(
        products=[product("p1", "dg088.ci"), product("p4", "velho.sp", situacao="E")],
        links=[
            # A live link to a live product is not touched by the status of the ad.
            link("l1", "p1", ATLAS_M, "ml", "MLB1", None, external_sku="dg088.ci"),
            # Product excluded and ad ended: ended comes first.
            link("l2", "p4", ATLAS_M, "ml", "MLB2", None, external_sku="velho.sp"),
        ],
        variacoes=[
            variation("v1", ATLAS_M, "ml", "MLB1", None, status="closed", status_loja="closed"),
            variation("v2", ATLAS_M, "ml", "MLB2", None, status="closed", status_loja="closed"),
            # The same code as an active product, but ended: it never gets a new link.
            variation("v3", ATLAS_M, "ml", "MLB3", None, status="Closed", **same),
            # The normalized status, not the store's own: paused is not ended.
            variation(
                "v4", ATLAS_M, "ml", "MLB4", None, status="paused", status_loja="closed", **same
            ),
            variation(
                "v5", ATLAS_S, "shopee", "5", "1", status="paused", status_loja="DELETED", **same
            ),
            variation("v6", ATLAS_S, "shopee", "5", "2", status="under_review", **same),
            # TikTok: its raw status, the three auto_link gives as dead.
            variation("t1", MINI, "tiktok", "1", "1", status="inactive", status_loja="DELETED"),
            variation("t2", MINI, "tiktok", "1", "2", status="inactive", status_loja="FREEZE"),
            variation(
                "t3",
                MINI,
                "tiktok",
                "1",
                "3",
                status="inactive",
                status_loja="PLATFORM_DEACTIVATED",
            ),
            variation(
                "t4",
                MINI,
                "tiktok",
                "1",
                "4",
                status="inactive",
                status_loja="SELLER_DEACTIVATED",
                **same,
            ),
        ],
        # Stage (a): the listing's status is the normalized one.
        sem_vinculo_lista=[
            listing("s1", MEGA, "shopee", "9", sku="dg088.ci", status="closed"),
            listing("s2", MEGA, "shopee", "10", sku="dg088.ci", status="paused"),
        ],
    )
    # v4, v5 and t4 have the code of an active product: without an ended status, "Sem vínculo" — or,
    # M-812, "Anúncio desativado" when the store has it deactivated (TikTok's SELLER_DEACTIVATED, the
    # stage (a) Shopee listing paused, which is UNLIST at the store).
    assert rows == {
        f"{ATLAS_M}|ml|MLB1|": ("Vinculado", None),
        f"{ATLAS_M}|ml|MLB2|": ("Nada a vincular", ENDED),
        f"{ATLAS_M}|ml|MLB3|": ("Nada a vincular", ENDED),
        f"{ATLAS_M}|ml|MLB4|": ("Sem vínculo", None),
        f"{ATLAS_S}|shopee|5|1": ("Sem vínculo", None),
        f"{ATLAS_S}|shopee|5|2": ("Sem vínculo", None),
        f"{MINI}|tiktok|1|1": ("Nada a vincular", ENDED),
        f"{MINI}|tiktok|1|2": ("Nada a vincular", ENDED),
        f"{MINI}|tiktok|1|3": ("Nada a vincular", ENDED),
        f"{MINI}|tiktok|1|4": ("Anúncio desativado", None),
        f"{MEGA}|shopee|9|": ("Nada a vincular", ENDED),
        f"{MEGA}|shopee|10|": ("Anúncio desativado", None),
    }


def test_rule_4_a_magalu_ad_that_is_not_published_is_nada_a_vincular():
    """DaVinci's automatic linking only links a Magalu ad that is published (auto_link's
    `not_published`): the day Magalu publishes it, the link comes by itself."""
    poofy = "i-poofy"
    # An active product has this code: only the status decides.
    same, code = {"sku": "dg088.ci"}, {"sku_loja": "dg088.ci"}
    rows = situations(
        integrations=[*accounts(), integration(poofy, "magalu", "poofy")],
        products=[
            product("p1", "dg088.ci"),
            product("p6", "velho.sp", situacao="E"),
            product("px", "xx1"),
        ],
        links=[
            # A live link to a live product is not touched by the status of the ad.
            link("l1", "p1", poofy, "magalu", "dg088-ci", None, external_sku="dg088.ci"),
            # A live link to an excluded product with no reading of the ad: no status known,
            # so the next rules decide (an active product has the code; none has).
            link("l2", "p6", VR, "magalu", "dg088-ci", None, external_sku="dg088.ci"),
            link("l3", "p6", VR, "magalu", "velho-sp", None, external_sku="velho.sp"),
            # The same link with the ad read by variation: the status is known (and the link
            # to a live product above stays "Vinculado" with a paused ad).
            link("l4", "p6", poofy, "magalu", "dg088-ci-3", None, external_sku="dg088.ci"),
        ],
        variacoes=[
            variation("m1", poofy, "magalu", "dg088-ci", None, status="paused"),
            variation("m4", poofy, "magalu", "dg088-ci-3", None, status="inactive"),
            variation("m5", poofy, "magalu", "a5", None, status="paused", **code),
            variation("m6", poofy, "magalu", "a6", None, status="active", **code),
            variation("m7", poofy, "magalu", "a7", None, status=None, **code),
            # Only Magalu: elsewhere an ad that is not active can still be linked.
            variation("v1", ATLAS_M, "ml", "MLB1", None, sku_loja="dg088.ci", status="inactive"),
            variation("v2", ATLAS_S, "shopee", "1", "1", sku_loja="dg088.ci", status="paused"),
        ],
        sem_vinculo_lista=[
            # Blocked by Magalu ("inactive") and unpublished ("paused"), with an active product
            # on the code and with none.
            listing("s1", VR, "magalu", "a1", status="inactive", **same),
            listing("s2", VR, "magalu", "a2", status="paused", **same),
            listing("s3", VR, "magalu", "nada-ci", status="inactive"),
            listing("s4", VR, "magalu", "nada-sp", sku="nada.sp", status="paused"),
            # In any case; a published ad and one with no status known follow the next rules.
            listing("s5", VR, "magalu", "a5", status=" Paused ", **same),
            listing("s6", VR, "magalu", "a6", status="Active", **same),
            listing("s7", VR, "magalu", "a7", status=None, **same),
            listing("s8", VR, "magalu", "nada-pi", status=None),
            # Ended at the store and the generic SKU come first.
            listing("s9", VR, "magalu", "a9", status="closed", **same),
            listing("s10", VR, "magalu", "a10", sku="xx1", status="paused"),
        ],
    )
    assert rows == {
        f"{poofy}|magalu|dg088-ci|": ("Vinculado", None),
        f"{VR}|magalu|dg088-ci|": ("Sem vínculo", None),
        f"{VR}|magalu|velho-sp|": ("Produto não encontrado", None),
        f"{poofy}|magalu|dg088-ci-3|": ("Nada a vincular", UNPUBLISHED),
        f"{poofy}|magalu|a5|": ("Nada a vincular", UNPUBLISHED),
        f"{poofy}|magalu|a6|": ("Sem vínculo", None),
        f"{poofy}|magalu|a7|": ("Sem vínculo", None),
        f"{ATLAS_M}|ml|MLB1|": ("Sem vínculo", None),
        f"{ATLAS_S}|shopee|1|1": ("Sem vínculo", None),
        f"{VR}|magalu|a1|": ("Nada a vincular", UNPUBLISHED),
        f"{VR}|magalu|a2|": ("Nada a vincular", UNPUBLISHED),
        f"{VR}|magalu|nada-ci|": ("Nada a vincular", UNPUBLISHED),
        f"{VR}|magalu|nada-sp|": ("Nada a vincular", UNPUBLISHED),
        f"{VR}|magalu|a5|": ("Nada a vincular", UNPUBLISHED),
        f"{VR}|magalu|a6|": ("Sem vínculo", None),
        f"{VR}|magalu|a7|": ("Sem vínculo", None),
        f"{VR}|magalu|nada-pi|": ("Produto não encontrado", None),
        f"{VR}|magalu|a9|": ("Nada a vincular", ENDED),
        f"{VR}|magalu|a10|": ("Sem vínculo", None),
    }


def test_rule_5_an_active_product_with_the_code_keeps_the_ad_sem_vinculo():
    rows = situations(
        products=[
            product("p1", "dg088.ci"),
            product("p2", "b043.12.20"),
            product("k1", "dg010.sp+a003.sp"),
            product("p5", "parado.ci", situacao="I"),
            product("p6", "velho.sp", situacao="E"),
        ],
        links=[
            # Its product was excluded, but another active one has the code of the ad.
            link("l1", "p6", ATLAS_M, "ml", "MLB1", None, external_sku="dg088.ci"),
        ],
        variacoes=[
            # The same code, but the punctuation and the case.
            variation("v1", ATLAS_S, "shopee", "1", "1", sku_loja="DG088-CI"),
            # The same product in another sale lot; a kit whose code mixes lots.
            variation("v2", ATLAS_S, "shopee", "1", "2", sku_loja="dg088.pi"),
            variation("v3", ATLAS_S, "shopee", "1", "3", sku_loja="dg010.sp+a003.pi"),
            # Not a lot (.30 is a number), another kit, an inactive and an excluded product.
            variation("v4", ATLAS_S, "shopee", "1", "4", sku_loja="b043.12.30"),
            variation("v5", ATLAS_S, "shopee", "1", "5", sku_loja="dg010.sp+a004.sp"),
            variation("v6", ATLAS_S, "shopee", "1", "6", sku_loja="parado.ci"),
            variation("v7", ATLAS_S, "shopee", "1", "7", sku_loja="velho.pi"),
        ],
        sem_vinculo_lista=[
            # Magalu (published: the status of `listing` is "active"): the listing number is a
            # code too (b043-12-20 = b043.12.20), with no SKU or with another one; and the SKU
            # counts as anywhere.
            listing("s1", VR, "magalu", "b043-12-20"),
            listing("s2", VR, "magalu", "B043-12-20-X", sku="b043.12.20"),
            listing("s3", VR, "magalu", "dg088-ci", sku="nada.ci"),
            listing("s4", VR, "magalu", "nada-ci", sku="nada.ci"),
            # Only Magalu: elsewhere the listing number says nothing.
            listing("s5", MEGA, "shopee", "dg088ci", sku="nada.ci"),
        ],
    )
    assert rows == {
        f"{ATLAS_M}|ml|MLB1|": ("Sem vínculo", None),
        f"{ATLAS_S}|shopee|1|1": ("Sem vínculo", None),
        f"{ATLAS_S}|shopee|1|2": ("Sem vínculo", None),
        f"{ATLAS_S}|shopee|1|3": ("Sem vínculo", None),
        f"{ATLAS_S}|shopee|1|4": ("Produto não encontrado", None),
        f"{ATLAS_S}|shopee|1|5": ("Produto não encontrado", None),
        f"{ATLAS_S}|shopee|1|6": ("Produto não encontrado", None),
        f"{ATLAS_S}|shopee|1|7": ("Produto não encontrado", None),
        f"{VR}|magalu|b043-12-20|": ("Sem vínculo", None),
        f"{VR}|magalu|B043-12-20-X|": ("Sem vínculo", None),
        f"{VR}|magalu|dg088-ci|": ("Sem vínculo", None),
        f"{VR}|magalu|nada-ci|": ("Produto não encontrado", None),
        f"{MEGA}|shopee|dg088ci|": ("Produto não encontrado", None),
    }


def test_rule_6_an_ad_with_no_code_at_all_is_nada_a_vincular():
    rows = situations(
        products=[product("p1", "dg088.ci"), product("p6", "velho.sp", situacao="E")],
        # No code comes before the excluded product of the link.
        links=[link("l1", "p6", ATLAS_M, "ml", "MLB1", None)],
        variacoes=[
            variation("v1", ATLAS_S, "shopee", "1", "1"),
            # Nothing left once the punctuation is out.
            variation("v2", ATLAS_S, "shopee", "1", "2", sku_loja=" - "),
            variation("v3", ATLAS_M, "ml", "MLB2", None, status="under_review"),
        ],
        sem_vinculo_lista=[
            listing("s1", FIORE, "ml", "MLB9"),
            # Magalu has its listing number: a code, and no active product on it. Only with
            # no number either it has no code.
            listing("s2", VR, "magalu", "nada-ci"),
            listing("s3", VR, "magalu", "--"),
        ],
    )
    assert rows == {
        f"{ATLAS_M}|ml|MLB1|": ("Nada a vincular", NO_CODE),
        f"{ATLAS_S}|shopee|1|1": ("Nada a vincular", NO_CODE),
        f"{ATLAS_S}|shopee|1|2": ("Nada a vincular", NO_CODE),
        f"{ATLAS_M}|ml|MLB2|": ("Nada a vincular", NO_CODE),
        f"{FIORE}|ml|MLB9|": ("Nada a vincular", NO_CODE),
        f"{VR}|magalu|nada-ci|": ("Produto não encontrado", None),
        f"{VR}|magalu|--|": ("Nada a vincular", NO_CODE),
    }


def test_rule_6_an_ad_whose_variations_were_not_read_yet_stays_sem_vinculo(erp):
    """`variacoes_nao_lidas`: the code is not known yet, not absent, and the screen says
    "variações não lidas" on the row. In the three sources of rows; each one has a twin that was
    read and has no code, left out."""
    not_read = {"variacoes_nao_lidas": True}
    load(
        erp,
        integrations=accounts(),
        products=[product("p1", "dg088.ci"), product("p6", "velho.sp", situacao="E")],
        links=[
            # A live link to an excluded product with no code: its own variation was not read
            # (2|1); the other models of its item were not (3|1: the item's line says so).
            link("l1", "p6", ATLAS_S, "shopee", "2", "1"),
            link("l2", "p6", ATLAS_S, "shopee", "3", "1"),
            # Its twin: the variation was read.
            link("l3", "p6", ATLAS_S, "shopee", "4", "1"),
        ],
        variacoes=[
            variation("v1", ATLAS_S, "shopee", "1", None, **not_read),
            variation("v2", ATLAS_S, "shopee", "2", "1", **not_read),
            variation("v3", ATLAS_S, "shopee", "3", None, **not_read),
            variation("v4", ATLAS_S, "shopee", "4", "1"),
            # The twin of v1: read, and no code.
            variation("v5", ATLAS_S, "shopee", "5", None),
            # Only "no code" waits for the reading: ended at the store comes first, and a code
            # that is known follows its own rules (no active product has it; one has).
            variation("v6", ATLAS_S, "shopee", "6", None, status="closed", **not_read),
            variation("v7", ATLAS_S, "shopee", "7", None, sku_loja="nada.ci", **not_read),
            variation("v8", ATLAS_S, "shopee", "8", None, sku_loja="dg088.ci", **not_read),
        ],
        # Stage (a): Shopee before the account's first reading by variation is not read yet;
        # an ML listing is read whole.
        sem_vinculo_lista=[
            listing("s1", MEGA, "shopee", "9"),
            listing("s2", MEGA, "shopee", "10", status="closed"),
            listing("s3", FIORE, "ml", "MLB9"),
        ],
    )
    rows = by_key(erp)
    got = {k: (r["situacao"], r["motivo"], r["variacoes_nao_lidas"]) for k, r in rows.items()}
    assert got == {
        f"{ATLAS_S}|shopee|1|": ("Sem vínculo", None, True),
        f"{ATLAS_S}|shopee|2|1": ("Sem vínculo", None, True),
        f"{ATLAS_S}|shopee|3|": ("Sem vínculo", None, True),
        f"{ATLAS_S}|shopee|3|1": ("Sem vínculo", None, True),
        f"{ATLAS_S}|shopee|4|1": ("Nada a vincular", NO_CODE, False),
        f"{ATLAS_S}|shopee|5|": ("Nada a vincular", NO_CODE, False),
        f"{ATLAS_S}|shopee|6|": ("Nada a vincular", ENDED, True),
        f"{ATLAS_S}|shopee|7|": ("Produto não encontrado", None, True),
        f"{ATLAS_S}|shopee|8|": ("Sem vínculo", None, True),
        f"{MEGA}|shopee|9|": ("Sem vínculo", None, True),
        f"{MEGA}|shopee|10|": ("Nada a vincular", ENDED, True),
        f"{FIORE}|ml|MLB9|": ("Nada a vincular", NO_CODE, False),
    }
    # The link rows keep their link and the excluded product they point to.
    assert rows[f"{ATLAS_S}|shopee|2|1"]["link_id"] == "l1"
    assert rows[f"{ATLAS_S}|shopee|3|1"]["produto_situacao"] == "E"
    # The ones waiting for the reading are in the list as it opens, under "Sem vínculo".
    waiting = {k for k, row in got.items() if row[0] == "Sem vínculo"}
    listed = listings.anuncios(erp)
    assert {r["chave_id"] for r in listed["rows"]} == waiting
    assert listed["total"] == 6 and listed["fora_da_lista"] == 6
    unlinked = listings.anuncios(erp, situacao="sem_vinculo")
    assert {r["chave_id"] for r in unlinked["rows"]} == waiting and unlinked["fora_da_lista"] == 0


def test_rule_7_nothing_to_link_it_to_is_nada_a_vincular_with_the_reason():
    rows = situations(
        products=[product("p1", "dg088.ci"), product("p6", "velho.sp", situacao="E")],
        links=[
            # A live link whose product was excluded in Bling.
            link("l1", "p6", ATLAS_M, "ml", "MLB1", None, external_sku="velho.sp"),
            # A live link whose product is not in the copy at all.
            link("l2", "sumiu", ATLAS_M, "ml", "MLB2", None, external_sku="velho.sp"),
        ],
        variacoes=[
            variation("v1", ATLAS_S, "shopee", "1", "1", sku_loja="nada.ci"),
            # Amazon: the seller-SKU is the code.
            variation("v2", KFA, "amazon", "a016", "B0X", asin="B0X"),
        ],
        sem_vinculo_lista=[listing("s1", MEGA, "shopee", "9", sku="x1.ci-2")],
    )
    assert rows == {
        f"{ATLAS_M}|ml|MLB1|": ("Produto não encontrado", None),
        f"{ATLAS_M}|ml|MLB2|": ("Produto não encontrado", None),
        f"{ATLAS_S}|shopee|1|1": ("Produto não encontrado", None),
        f"{KFA}|amazon|a016|B0X": ("Produto não encontrado", None),
        f"{MEGA}|shopee|9|": ("Produto não encontrado", None),
    }


def test_produto_nao_encontrado_and_nada_a_vincular_are_out_of_the_list_until_the_filter_asks(tab):
    """The scenario has 4 "Produto não encontrado" (M-812; "Nada a vincular" with the reason "Produto
    excluído no Bling" or "Nenhum produto ativo com esse código" until 12/12): MLB1 (atlas ML, team
    2, stock 0), a016 (kfa Amazon, 7), the Magalu kit (VR, team 3, "—") and 131313 (mega Shopee, 2).
    None has a product in the ERP. 666, the item with no code (Atlas Shopee, team 1), is in the list:
    its models were not read."""
    default = listings.anuncios(tab)
    assert default["total"] == len(default["rows"]) == 13 and default["fora_da_lista"] == 4
    assert default["fora_por_situacao"] == {"produto_nao_encontrado": 4, "nada_a_vincular": 0}
    assert f"{ATLAS_S}|shopee|666|" in {r["chave_id"] for r in default["rows"]}
    assert {r["situacao"] for r in default["rows"]} == {"Vinculado", "Sem vínculo"}

    def out(**params):
        reply = listings.anuncios(tab, **params)
        assert all(r["situacao"] not in listings.OUT_OF_LIST for r in reply["rows"])
        assert reply["fora_da_lista"] == sum(reply["fora_por_situacao"].values())
        return reply["fora_da_lista"]

    # Counted under every other filter of the request.
    assert out(plataforma="ml") == 1 and out(plataforma="ml,amazon") == 2
    assert out(conta="vr,MEGA") == 2 and out(equipe="1") == 0 and out(equipe="2,3") == 2
    assert out(q="velho") == 1 and out(q="DG088") == 1 and out(q="nada disso") == 0
    assert out(estoque_anuncio="zerado") == 2 and out(estoque_anuncio="positivo") == 2
    assert out(estoque_anuncio="negativo") == 0
    assert out(virtual="sem") == 4 and out(virtual="com") == 0
    assert out(estoque_produto="zerado") == 4 and out(estoque_produto="positivo") == 0
    assert out(plataforma="ml", estoque_anuncio="positivo") == 0
    assert out(offset=8, limit=4) == 4  # the page does not change the count
    # The filter in use: nothing is left out, and they are listed as any other row, with no reason
    # (the screen does not name Bling).
    only = listings.anuncios(tab, situacao="produto_nao_encontrado")
    assert only["total"] == 4 and only["fora_da_lista"] == 0
    assert {r["chave_id"]: (r["situacao"], r["motivo"]) for r in only["rows"]} == {
        f"{ATLAS_M}|ml|MLB1|": ("Produto não encontrado", None),
        f"{KFA}|amazon|a016|B0X": ("Produto não encontrado", None),
        f"{VR}|magalu|dg088-ci-a001-ci|": ("Produto não encontrado", None),
        f"{MEGA}|shopee|131313|": ("Produto não encontrado", None),
    }
    assert [r["plataforma_nome"] for r in only["rows"]] == [
        "Amazon",
        "Magalu",
        "ML",
        "Shopee",
    ]
    assert listings.anuncios(tab, situacao="produto_nao_encontrado", plataforma="ml")["total"] == 1
    assert listings.anuncios(tab, situacao="nada_a_vincular")["total"] == 0
    mixed = listings.anuncios(tab, situacao="sem_vinculo,produto_nao_encontrado")
    assert mixed["total"] == 8 and mixed["fora_da_lista"] == 0
    for chosen, total in [
        ("vinculado", 9),
        ("sem_vinculo", 4),
        ("anuncio_desativado", 0),
        ("nada_a_vincular", 0),
        # The old key: its rows are "Sem vínculo" now.
        ("avulso", 4),
        (EVERY, 17),
    ]:
        reply = listings.anuncios(tab, situacao=chosen)
        assert (reply["total"], reply["fora_da_lista"]) == (total, 0), chosen
    # The Excel (todas) follows the same rule.
    sheet = listings.anuncios(tab, todas=True)
    assert sheet["total"] == sheet["limit"] == len(sheet["rows"]) == 13
    assert sheet["fora_da_lista"] == 4
    assert all(r["situacao"] not in listings.OUT_OF_LIST for r in sheet["rows"])
    assert all(r["motivo"] is None for r in sheet["rows"])
    asked = listings.anuncios(
        tab, todas=True, situacao="produto_nao_encontrado", estoque_anuncio="zerado"
    )
    assert [(r["anuncio"], r["situacao"], r["motivo"]) for r in asked["rows"]] == [
        ("dg088-ci-a001-ci", "Produto não encontrado", None),
        ("MLB1", "Produto não encontrado", None),
    ]
    # The route: the same answer, and the five values fit its filter.
    with TestClient(create_app(tab.database), base_url="http://127.0.0.1:8765") as c:
        page = c.get("/api/erp-local/anuncios").json()
        assert (page["total"], page["fora_da_lista"]) == (13, 4)
        assert page["fora_por_situacao"] == {"produto_nao_encontrado": 4, "nada_a_vincular": 0}
        page = c.get("/api/erp-local/anuncios", params={"situacao": "produto_nao_encontrado"})
        assert (page.json()["total"], page.json()["fora_da_lista"]) == (4, 0)
        assert page.json()["rows"][0]["motivo"] is None
        every = c.get("/api/erp-local/anuncios", params={"situacao": EVERY})
        assert every.status_code == 200 and every.json()["total"] == 17
        # With room to spare: the screen sends the five when every box of Situação is checked,
        # and a space after each comma is still the same filter, not a 422.
        assert len(EVERY) == 79
        spaced = c.get("/api/erp-local/anuncios", params={"situacao": EVERY.replace(",", ", ")})
        assert spaced.status_code == 200
        assert (spaced.json()["total"], spaced.json()["fora_da_lista"]) == (17, 0)
        too_long = c.get("/api/erp-local/anuncios", params={"situacao": "x" * 201})
        assert too_long.status_code == 422


def test_the_old_keys_sem_produto_and_avulso_still_filter(tab):
    """The group was "Sem produto" (key `sem_produto`) for a few hours of 30/11, and "Avulso"
    (`avulso`) had its own box until 12/12 (M-812): a screen still open with the old script, or a
    saved address, keeps working and never empties the list. They are not values of their own:
    `sem_produto` is what "Nada a vincular" held then (now also "Produto não encontrado"), and
    `avulso` is "Sem vínculo"."""
    assert listings.OLD_SITUATIONS == {
        "sem_produto": {"Nada a vincular", "Produto não encontrado"},
        "avulso": {"Sem vínculo"},
    }
    for old in listings.OLD_SITUATIONS:
        assert old not in listings.SITUATIONS and old not in EVERY

    def keys(situacao, **params):
        reply = listings.anuncios(tab, todas=True, situacao=situacao, **params)
        assert reply["fora_da_lista"] == 0
        return [r["chave_id"] for r in reply["rows"]]

    gone = keys("produto_nao_encontrado,nada_a_vincular")
    assert len(gone) == 4 and keys("sem_produto") == gone == keys("Sem_Produto, nada_a_vincular")
    assert keys("sem_vinculo,sem_produto") == keys(
        "sem_vinculo,produto_nao_encontrado,nada_a_vincular"
    )
    assert keys("sem_produto", plataforma="ml") == [f"{ATLAS_M}|ml|MLB1|"]
    assert keys("avulso") == keys("sem_vinculo") and len(keys("avulso")) == 4
    assert keys("vinculado,avulso") == keys("vinculado,sem_vinculo")
    with TestClient(create_app(tab.database), base_url="http://127.0.0.1:8765") as c:
        old = c.get("/api/erp-local/anuncios", params={"situacao": "sem_produto"})
        assert old.status_code == 200
        assert (old.json()["total"], old.json()["fora_da_lista"]) == (4, 0)
        assert {r["situacao"] for r in old.json()["rows"]} == {"Produto não encontrado"}
        assert [r["chave_id"] for r in old.json()["rows"]] == gone
        both = c.get("/api/erp-local/anuncios", params={"situacao": EVERY + ",sem_produto,avulso"})
        assert both.status_code == 200 and both.json()["total"] == 17
        # The old screen sends its four boxes: never an empty list.
        before = "sem_vinculo,vinculado,avulso,nada_a_vincular"
        page = c.get("/api/erp-local/anuncios", params={"situacao": before})
        assert page.status_code == 200 and page.json()["total"] == 13
        alone = c.get("/api/erp-local/anuncios", params={"situacao": "avulso"})
        assert alone.status_code == 200 and alone.json()["total"] == 4


def test_the_avulso_codes_are_sem_vinculo_or_anuncio_desativado(tab):
    """M-812 item 2: the generic codes (xx1, xx2…) are "Sem vínculo", in its filter; item 3: the one
    the store has deactivated is "Anúncio desativado"."""
    data = scenario()
    data["variacoes"] += [
        variation("v30", ATLAS_S, "shopee", "70", "1", sku_loja="xx1"),
        variation("v31", ATLAS_S, "shopee", "71", "1", sku_loja="xx2", status_loja="UNLIST"),
    ]
    load(tab, **data)
    default = listings.anuncios(tab)
    assert default["total"] == 15 and default["fora_da_lista"] == 4
    rows = {r["chave_id"]: r for r in default["rows"]}
    loose, off = rows[f"{ATLAS_S}|shopee|70|1"], rows[f"{ATLAS_S}|shopee|71|1"]
    assert (loose["situacao"], loose["motivo"], loose["link_id"]) == ("Sem vínculo", None, None)
    assert (off["situacao"], off["motivo"]) == ("Anúncio desativado", None)
    assert listings.anuncios(tab, situacao="sem_vinculo")["total"] == 5
    (only,) = listings.anuncios(tab, situacao="anuncio_desativado")["rows"]
    assert only["chave_id"] == f"{ATLAS_S}|shopee|71|1"
    assert listings.SITUATIONS == {
        "vinculado": {"Vinculado"},
        "sem_vinculo": {"Sem vínculo"},
        "anuncio_desativado": {"Anúncio desativado"},
        "produto_nao_encontrado": {"Produto não encontrado"},
        "nada_a_vincular": {"Nada a vincular"},
    }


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
    assert lines["dg116"]["contas"] == {}  # the excluded product's link is not "Vinculado"
    # M-775: uma coluna por plataforma do cadastro (as 11 de reserva: a Site ganha a sua).
    assert [p["nome"] for p in reply["plataformas"]][4] == "ML"
    assert len(reply["plataformas"]) == 11 and reply["plataformas"][8] == {
        "id": "site",
        "nome": "Site",
    }
    assert [p["codigo"] for p in reply["plataformas_cadastro"]][:2] == ["ml", "shopee"]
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


def test_produto_x_anuncio_counts_only_vinculado_among_the_five_situations(erp):
    add(erp, "dg088.ci", 10)
    add(erp, "xx1", 4)
    load(
        erp,
        products=[
            product("p1", "dg088.ci"),
            product("px", "xx1"),
            product("e1", "dg088.sp", situacao="E"),
        ],
        integrations=accounts(),
        links=[
            link("a1", "p1", ATLAS_M, "ml", "MLB1", None, external_sku="dg088.ci"),
            # The generic SKU linked to a live product is "Vinculado": it counts.
            link("a2", "px", ATLAS_S, "shopee", "1", "1", external_sku="xx1"),
            # Sem vínculo (generic code, and dg088.ci is the same product in another lot) and
            # Produto não encontrado (no active product has the code "nada").
            link("a3", "e1", ATLAS_S, "shopee", "1", "2", external_sku="xx1"),
            link("a4", "e1", ATLAS_S, "shopee", "1", "3", external_sku="dg088.sp"),
            link("a5", "e1", ATLAS_S, "shopee", "1", "4", external_sku="nada"),
        ],
        variacoes=[variation("v1", ATLAS_M, "ml", "MLB2", None, sku_loja="xx1")],
    )
    assert {r["link_id"] or r["anuncio"]: r["situacao"] for r in by_key(erp).values()} == {
        "a1": "Vinculado",
        "a2": "Vinculado",
        "a3": "Sem vínculo",
        "a4": "Sem vínculo",
        "a5": "Produto não encontrado",
        "MLB2": "Sem vínculo",
    }
    lines = {r["base"]: r for r in listings.produto_anuncio(erp)["rows"]}
    assert lines["dg088"]["contas"] == {
        ATLAS_M: {"numero": 10, "anuncios": 1, "todos_virtual": False}
    }
    assert lines["xx1"]["contas"] == {ATLAS_S: {"numero": 4, "anuncios": 1, "todos_virtual": False}}


# ---- the Vincular menu ---------------------------------------------------------------------------


def test_the_vincular_menu_offers_active_products_and_one_suggestion(tab):
    # M-508 (05/12/2026): código com "+" só pode ser Composto — o kit leva as peças do código
    # (a001.ci só no ERP: a cópia do DaVinci não a tem, então não entra no menu).
    add(tab, "a001.ci")
    parts = [{"sku": "dg088.ci", "quantity": "1"}, {"sku": "a001.ci", "quantity": "1"}]
    add(tab, "dg088.ci+a001.ci", kind="kit", components=parts)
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


def test_the_vincular_menu_suggests_on_every_row_that_is_not_vinculado(tab):
    add(tab, "xx.1")
    data = scenario()
    data["products"].append(product("px", "xx.1"))
    data["variacoes"] += [
        variation("v30", ATLAS_S, "shopee", "70", "1", sku_loja="xx1"),
        variation("v31", ATLAS_M, "ml", "MLB70", None, sku_loja="DG088-CI", status="closed"),
    ]
    load(tab, **data)
    loose, ended = f"{ATLAS_S}|shopee|70|1", f"{ATLAS_M}|ml|MLB70|"
    rows = by_key(tab)
    assert (rows[loose]["situacao"], rows[loose]["motivo"]) == ("Sem vínculo", None)
    assert (rows[ended]["situacao"], rows[ended]["motivo"]) == ("Nada a vincular", ENDED)
    # Sem vínculo and Nada a vincular keep the Vincular of a row with no link: one product whose SKU
    # only differs by the punctuation is suggested, and the search starts from it.
    menu = listings.produtos_para_vincular(tab, chave_id=loose)
    assert menu["sugestao"] == {"id": "px", "sku": "xx.1", "nome": "ERP xx.1"}
    assert menu["busca_inicial"] == "xx.1" and [i["sku"] for i in menu["itens"]] == ["xx.1"]
    menu = listings.produtos_para_vincular(tab, chave_id=ended)
    assert menu["sugestao"]["sku"] == "dg088.ci" and menu["busca_inicial"] == "dg088.ci"
    # No product with the code: no suggestion, the search starts from the first piece of the SKU.
    menu = listings.produtos_para_vincular(tab, chave_id=f"{KFA}|amazon|a016|B0X")
    assert rows[f"{KFA}|amazon|a016|B0X"]["situacao"] == "Produto não encontrado"
    assert menu["sugestao"] is None and menu["busca_inicial"] == "a016" and menu["itens"] == []
    excluded = listings.produtos_para_vincular(tab, chave_id=f"{ATLAS_M}|ml|MLB1|")
    assert excluded["sugestao"] is None and excluded["busca_inicial"] == "velho"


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
        assert page.json()["fora_da_lista"] == 0
        assert page.json()["copia"]["aviso"].startswith("Ainda não chegou a cópia")
        assert len(page.json()["plataformas"]) == 11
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


# ---- M-774 / M-775 (Prévia 144): as plataformas do cadastro Plataforma (M-756) ----------------


def cadastro_plataformas(erp, rows):
    """O cadastro Plataforma na cópia de leitura do ERP (reference_rows kind='plataformas'), como a
    cópia de verdade: substitui o anterior e muda a marca (digest) da cópia."""
    with erp.connection() as db:
        db.execute("DELETE FROM reference_rows WHERE kind='plataformas'")
        for i, (c, n) in enumerate(rows):
            db.execute(
                "INSERT INTO reference_rows VALUES ('plataformas',?,?,'')",
                (c, json.dumps({"id": c, "codigo": c, "nome": n, "ordem": i + 1, "simbolo": ""})),
            )
        meta = json.loads(db.execute("SELECT data FROM reference_meta WHERE id=1").fetchone()[0])
        meta["digest"] = f"{meta['digest']}|{json.dumps(rows)}"
        db.execute("UPDATE reference_meta SET data=? WHERE id=1", (json.dumps(meta),))


SITE, NOVA = "i-site", "i-nova"


@pytest.fixture
def com_site_e_nova(erp):
    add(erp, "dg088.ci", 10)
    add(erp, "dg088.sp", 3)
    add(erp, "a015", 9)
    copia = scenario()
    copia["integrations"] = [
        *copia["integrations"],
        integration(SITE, "site", "loja do site"),
        integration(NOVA, "novaplat", "nova"),
    ]
    load(erp, **copia)
    return erp


def test_m774_toda_conta_entra_com_o_nome_do_cadastro_e_o_filtro_e_o_do_cadastro(com_site_e_nova):
    erp = com_site_e_nova
    reply = listings.anuncios(erp, todas=True, situacao=EVERY)
    contas = {a["integration_id"]: a for a in reply["contas_visiveis"]}
    # A Site (fora da lista fixa de antes) e a plataforma fora do cadastro entram; Bling e
    # arquivada continuam fora.
    assert contas[SITE]["plataforma_nome"] == "Site"
    assert contas[NOVA]["plataforma_nome"] == "novaplat"
    assert contas[ATLAS_M]["plataforma_nome"] == "ML"
    assert BLING not in contas and BANIDA not in contas
    # Filtro: as do cadastro (com o número de contas, 0 sem conta) e o código de conta fora dele.
    assert [(p["id"], p["nome"], p["contas"]) for p in reply["plataformas"]] == [
        ("aliexpress", "AliExpress", 0),
        ("amazon", "Amazon", 1),
        ("carrefour", "Carrefour", 0),
        ("magalu", "Magalu", 1),
        ("ml", "ML", 2),
        ("netshoes", "Netshoes", 0),
        ("novaplat", "novaplat", 1),
        ("shein", "Shein", 0),
        ("shopee", "Shopee", 2),
        ("site", "Site", 1),
        ("temu", "Temu", 0),
        ("tiktok", "TikTok", 1),
    ]
    assert len(reply["plataformas_cadastro"]) == 11
    # O filtro continua pelo código.
    only_ml = listings.anuncios(erp, todas=True, situacao=EVERY, plataforma="ml")
    assert {r["plataforma"] for r in only_ml["rows"]} == {"ml"}


def test_m774_renomear_no_cadastro_muda_o_nome_e_nao_mexe_nas_linhas(com_site_e_nova):
    erp = com_site_e_nova
    antes = listings.anuncios(erp, todas=True, situacao=EVERY)
    cadastro_plataformas(
        erp, [("ml", "Mercado Livre"), ("shopee", "Shopee"), ("amazon", "Amazon"), ("x", "Zz")]
    )
    depois = listings.anuncios(erp, todas=True, situacao=EVERY)
    assert {r["plataforma_nome"] for r in depois["rows"] if r["plataforma"] == "ml"} == {
        "Mercado Livre"
    }
    # Fora do cadastro agora (magalu, tiktok, site, novaplat): o código cru; nada some.
    assert {r["plataforma_nome"] for r in depois["rows"] if r["plataforma"] == "magalu"} == {
        "magalu"
    }
    assert sorted(r["chave_id"] for r in depois["rows"]) == sorted(
        r["chave_id"] for r in antes["rows"]
    )
    assert [p["id"] for p in depois["plataformas"]] == [
        "amazon",
        "magalu",
        "ml",
        "novaplat",
        "shopee",
        "site",
        "tiktok",
        "x",
    ]
    assert [p["nome"] for p in depois["plataformas_cadastro"]] == [
        "Mercado Livre",
        "Shopee",
        "Amazon",
        "Zz",
    ]


def test_m775_produto_x_anuncio_tem_uma_coluna_por_plataforma_do_cadastro(com_site_e_nova):
    erp = com_site_e_nova
    reply = listings.produto_anuncio(erp)
    assert [p["id"] for p in reply["plataformas"]] == [
        "aliexpress",
        "amazon",
        "carrefour",
        "magalu",
        "ml",
        "netshoes",
        "novaplat",
        "shein",
        "shopee",
        "site",
        "temu",
        "tiktok",
    ]
    assert {c["integration_id"]: c["plataforma"] for c in reply["contas"]}[SITE] == "site"
    cadastro_plataformas(erp, [("ml", "Mercado Livre"), ("teste", "Plataforma Teste")])
    depois = listings.produto_anuncio(erp)
    # A de teste (sem conta) vira coluna; as contas fora do cadastro seguem com coluna própria.
    assert [(p["id"], p["nome"]) for p in depois["plataformas"]][:3] == [
        ("amazon", "amazon"),
        ("magalu", "magalu"),
        ("ml", "Mercado Livre"),
    ]
    assert ("teste", "Plataforma Teste") in [(p["id"], p["nome"]) for p in depois["plataformas"]]
