"""DaVinci's real lot priorities, read the way its robot reads them."""

from app.erp_local import stock_priority as sp


def test_map_reads_comma_lists_any_lot_and_drops_conflicts():
    rows = [
        {"sku": "dg053.ci, dg054", "priority": "sp"},
        {"sku": "i203,i204", "priority": "ra"},
        {"sku": "x001.sp+a001.sp", "priority": "ci"},
        {"sku": "i204", "priority": "sp"},
        {"sku": "a009", "priority": ""},
    ]
    assert sp.map_from_rows(rows) == {"dg053": "sp", "dg054": "sp", "i203": "ra", "x001": "ci"}


def test_preferred_moves_whole_kit_only_when_target_covers():
    mapping = {"dg053": "sp"}
    assert sp.preferred("dg053.ci+a001.ci", mapping) == "dg053.sp+a001.sp"
    assert sp.preferred("dg053.ci", mapping, {"dg053.sp": "3"}, 2) == "dg053.sp"
    assert sp.preferred("dg053.ci", mapping, {"dg053.sp": "1"}, 2) == "dg053.ci"
    assert sp.preferred("dg053.ci", mapping, {}, 1) == "dg053.ci"
    assert sp.preferred("dg053.sp", mapping) == "dg053.sp"
    assert sp.preferred("b009.8", mapping) == "b009.8"


def test_sync_keeps_rules_equal_to_the_table(erp):
    assert sp.sync_rules(erp, [{"sku": "dg053", "priority": "sp"}]) == {"rules": 1, "changed": 1}
    assert sp.sync_rules(erp, [{"sku": "dg053", "priority": "sp"}]) == {"rules": 1, "changed": 0}
    assert sp.sync_rules(erp, []) == {"rules": 0, "changed": 1}
    with erp.connection() as db:
        assert db.execute("SELECT count(*) FROM stock_priority_rules").fetchone()[0] == 0


def test_whole_sale_follows_flex_then_one_lot_then_priority():
    from app.erp_local.stock_priority import preferred_order

    available = {"dg1.sp": 5, "dg1.ci": 3, "a1.sp": 5, "a1.ci": 1, "dg1.pi": 2, "a1.pi": 2}
    # Flex leaves from the Flex lot when it covers; otherwise it stays for a person.
    assert preferred_order([("dg1.ci", 1)], {}, available, flex=True) == ["dg1.sp"]
    assert preferred_order([("dg1.ci", 6)], {}, available, flex=True) == ["dg1.ci"]
    # Two items stay in one lot: the priority voted for, when it covers both.
    assert preferred_order([("dg1.ci", 1), ("a1.sp", 1)], {"dg1": "pi"}, available) == [
        "dg1.pi",
        "a1.pi",
    ]
    # No priority: the lot with more balance among those covering both.
    assert preferred_order([("dg1.ci", 1), ("a1.sp", 1)], {}, available) == ["dg1.sp", "a1.sp"]
    # Already in one lot that covers: nothing moves.
    assert preferred_order([("dg1.ci", 1), ("a1.ci", 1)], {}, available) == ["dg1.ci", "a1.ci"]
    # One item: its own priority, guarded by the balance.
    assert preferred_order([("dg1.ci", 1)], {"dg1": "sp"}, available) == ["dg1.sp"]


# M-293 (02/12/2026): DaVinci's copy now comes from the product's Prioridade (produto_regras, one
# row per number without the lot: id = sku = "dg052"), no longer from the Tabela de Preços lines.
A17_LINE = [{"id": "l1", "sku": "dg052,dg053,dg054,dg115", "priority": "sp"}]
A17_PRODUCTS = [
    {"id": base, "sku": base, "priority": "sp"} for base in ("dg052", "dg053", "dg054", "dg115")
]


def test_the_products_rows_give_the_same_map_as_the_old_line():
    expected = {"dg052": "sp", "dg053": "sp", "dg054": "sp", "dg115": "sp"}
    assert sp.map_from_rows(A17_LINE) == expected
    assert sp.map_from_rows(A17_PRODUCTS) == expected


def test_switching_the_copy_to_the_products_rows_changes_no_rule(erp):
    """The order of the publication: the load wrote the same 4 numbers, so the first sync after
    the new copy finds nothing to change."""
    assert sp.sync_rules(erp, A17_LINE) == {"rules": 4, "changed": 4}
    assert sp.sync_rules(erp, A17_PRODUCTS) == {"rules": 4, "changed": 0}
    # Unmarked in the product: the rule goes away (the robot stops moving; what moved stays).
    assert sp.sync_rules(erp, A17_PRODUCTS[1:]) == {"rules": 3, "changed": 1}
    with erp.connection() as db:
        rules = dict(db.execute("SELECT base,lot FROM stock_priority_rules").fetchall())
    assert rules == {"dg053": "sp", "dg054": "sp", "dg115": "sp"}


def test_used_and_cd_are_never_a_priority_nor_moved():
    available = {"a017.sp": 9, "a017.ci": 9, "a001.sp": 9}
    # The reading keeps a .us row as it is (an old copy may have one); sync_rules and preferred
    # skip it — DaVinci's new column does not even accept it.
    assert sp.map_from_rows([{"sku": "a017", "priority": "us"}]) == {"a017": "us"}
    assert sp.preferred("a017.ci", {"a017": "us"}, available) == "a017.ci"
    # An item or kit in .us (used) or .cd is never moved by the priority.
    mapping = {"a017": "sp"}
    assert sp.preferred("a017.us", mapping, available) == "a017.us"
    assert sp.preferred("a017.cd", mapping, available) == "a017.cd"
    assert sp.preferred("a017.us+a001.us", mapping) == "a017.us+a001.us"
    # The same number in a sale lot still moves.
    assert sp.preferred("a017.ci", mapping, available) == "a017.sp"


def test_sync_skips_used_and_cd_rows(erp):
    rows = [{"sku": "a017", "priority": "us"}, {"sku": "z001", "priority": "cd"}]
    assert sp.sync_rules(erp, rows + A17_PRODUCTS[:1]) == {"rules": 1, "changed": 1}
