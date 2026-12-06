"""Tela Vendas (DaVinci, M-528): the Real dimensions and the category of every product in one
read, for DaVinci's grid. No service, no deleted product, no product without any of them."""

from test_core import run

from app.erp_local import vendas_cadastro


def test_one_read_with_the_real_dimensions_and_the_category(erp):
    run(
        erp,
        "product.update",
        {
            "sku": "demo.aparelho",
            "version": 0,
            "data": {
                "length_cm": "20",
                "width_cm": "15",
                "height_cm": "8",
                "gross_weight_kg": "0.5",
            },
        },
    )
    run(erp, "product.create", {"sku": "frete.ci", "name": "Frete", "kind": "service"})
    with erp.connection() as db:
        db.execute("INSERT INTO own_categories VALUES ('c1',NULL,'Celular','active',1,'{}','x')")
        for sku in ("demo.aparelho", "demo.fone", "frete.ci"):
            db.execute("INSERT INTO own_product_categories VALUES (?, 'c1', 1, 'x')", (sku,))
        got = vendas_cadastro.products(db)
    assert got == {
        "produtos": [
            {
                "sku": "demo.aparelho",
                "length_cm": "20.000",
                "width_cm": "15.000",
                "height_cm": "8.000",
                "gross_weight_kg": "0.500",
                "categoria": "Celular",
            },
            # Only the category: the dimensions go as null.
            {
                "sku": "demo.fone",
                "length_cm": None,
                "width_cm": None,
                "height_cm": None,
                "gross_weight_kg": None,
                "categoria": "Celular",
            },
        ]
    }, "demo.kit has nothing; frete.ci is a service"


def test_a_deleted_product_stays_out(erp):
    with erp.connection() as db:
        db.execute(
            "INSERT INTO product_details VALUES ('demo.fone',1,?,'x')",
            ('{"status":"deleted","length_cm":"9.000"}',),
        )
        assert vendas_cadastro.products(db) == {"produtos": []}
