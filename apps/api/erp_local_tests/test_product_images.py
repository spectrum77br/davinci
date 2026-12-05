import io

import pytest
from PIL import Image
from test_api import client
from test_core import run

from app.erp_local import product_images, release
from app.erp_local.core import ERPError, dumps


def raster(kind="PNG", color="blue"):
    out = io.BytesIO()
    Image.new("RGB", (8, 6), color).save(out, format=kind)
    return out.getvalue()


def old_gallery(erp, images):
    """M-491 (05/12/2026): the product has no images any more (product.images.save left); this is
    a gallery stored before, as limpar_imagens_m491 finds it."""
    data = dumps([{"id": image["id"], "alt": image.get("alt", "")} for image in images])
    with erp.connection() as db:
        db.execute("INSERT INTO product_images VALUES ('demo.aparelho',1,?,'x')", (data,))
        db.execute(
            "INSERT INTO product_image_history VALUES ('demo.aparelho',1,?,'Foto',NULL,'x')",
            (data,),
        )


@pytest.mark.parametrize("kind,suffix", [("PNG", "png"), ("JPEG", "jpg"), ("WEBP", "webp")])
def test_verified_image_upload_preserves_original_bytes_and_never_links_to_a_product(
    erp, kind, suffix
):
    before = erp.snapshot()
    raw = raster(kind)
    result = product_images.upload(erp, raw, "Produto." + suffix)
    assert result["image"]["format"] == kind
    assert result["image"]["width"] == 8 and result["image"]["height"] == 6
    with erp.connection() as db:
        assert not db.execute("SELECT 1 FROM product_images").fetchone()
        assert bytes(db.execute("SELECT body FROM catalog_image_assets").fetchone()[0]) == raw
    assert erp.snapshot()["movements"] == before["movements"] and not erp.snapshot()["accounts"]
    assert all("images" not in p for p in erp.snapshot()["products"])


def test_duplicate_upload_is_one_asset_and_one_event_without_binary_in_the_event_payload(erp):
    raw = raster()
    first = product_images.upload(erp, raw, "one.png")
    again = product_images.upload(erp, raw, "other.png")
    assert first["image"]["id"] == again["image"]["id"] and again["duplicate"] and again["replayed"]
    with erp.connection() as db:
        assert db.execute("SELECT count(*) FROM catalog_image_assets").fetchone()[0] == 1
        rows = db.execute("SELECT payload FROM events WHERE kind='catalog.image.upload'").fetchall()
        assert len(rows) == 1 and len(rows[0][0]) < 200


@pytest.mark.parametrize(
    "raw,name",
    [
        (b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>', "unsafe.svg"),
        (b"PRIVATE-invalid-image", "image.png"),
        (b"x" * 3000001, "large.png"),
        (raster(), "../image.png"),
        (raster(), "line\n.png"),
        (raster(), "wrong.jpg"),
        (raster()[:30], "truncated.png"),
    ],
)
def test_unaccepted_raster_size_names_or_corruption_never_create_assets_or_events(erp, raw, name):
    before = erp.snapshot()
    with pytest.raises(ERPError):
        product_images.upload(erp, raw, name)
    assert erp.snapshot() == before
    with erp.connection() as db:
        assert db.execute("SELECT count(*) FROM catalog_image_assets").fetchone()[0] == 0


def test_m491_the_gallery_command_left_and_images_in_a_save_are_ignored(erp):
    """M-491: product.images.save is refused as an unknown command; "images" in product.update is
    ignored in silence (no "imagens mudaram"); the library keeps every file."""
    first = product_images.upload(erp, raster(color="red"), "first.png")["image"]
    second = product_images.upload(erp, raster(color="blue"), "second.png")["image"]
    with pytest.raises(ERPError) as refused:
        run(
            erp,
            "product.images.save",
            {
                "sku": "demo.aparelho",
                "version": 0,
                "rows": [{"id": first["id"], "alt": ""}],
                "reason": "Conferência de imagens locais",
            },
        )
    assert refused.value.code == "unsupported_command"
    run(
        erp,
        "product.update",
        {
            "sku": "demo.aparelho",
            "version": 0,
            "data": {"name": "Outro"},
            "images": {"version": 7, "rows": [{"id": second["id"], "alt": ""}], "reason": "x"},
        },
    )
    product = next(p for p in erp.snapshot()["products"] if p["sku"] == "demo.aparelho")
    assert product["name"] == "Outro" and "images" not in product
    with erp.connection() as db:
        assert len(product_images.library(db)["items"]) == 2
        assert not db.execute("SELECT 1 FROM product_images").fetchone()
    assert release.inspect_database(erp.database)["ledger_ok"]


def test_asset_integrity_and_gallery_history_survive_backup_and_restore(erp, tmp_path):
    asset = product_images.upload(erp, raster(), "one.png")["image"]
    old_gallery(erp, [asset])
    path = tmp_path / "images.sqlite3"
    release.backup(erp.database, path)
    assert release.restore(path, tmp_path / "images-restored.sqlite3")["restore_verified"]
    with erp.connection() as db:
        db.execute("UPDATE catalog_image_assets SET body=?", (b"invalid",))
    assert "catalog_image_digest_mismatch" in release.inspect_database(erp.database)["issues"]


def test_image_api_sniffs_bytes_returns_fixed_mime_and_blocks_foreign_origin(tmp_path):
    raw = raster()
    with client(tmp_path) as c:
        response = c.post(
            "/api/erp-local/catalog/images?name=one.png",
            content=raw,
            headers={"X-ERP-Local": "1", "Content-Type": "text/html"},
        )
        assert response.status_code == 200
        asset = response.json()["image"]
        read = c.get(asset["url"])
        assert read.content == raw and read.headers["content-type"] == "image/png"
        assert read.headers["x-content-type-options"] == "nosniff"
        assert c.get("/api/erp-local/catalog/images?q=one").json()["total"] == 1
        blocked = c.post(
            "/api/erp-local/catalog/images?name=other.png",
            content=raster(color="red"),
            headers={"X-ERP-Local": "1", "Origin": "https://evil.invalid"},
        )
        assert blocked.status_code == 403
        assert c.get("/api/erp-local/catalog/images").json()["total"] == 1
