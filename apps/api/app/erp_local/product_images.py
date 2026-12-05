"""Own immutable raster assets (the library).

Files stay local. M-491 (05/12/2026, the owner: "Não utilizamos essas imagens. O banco de dados do
DaVinci já tem imagens novas. Pode excluir."): the product has no images in the ERP any more, so
the gallery (product.images.save, the product's "images", its history route) left. The library's
upload and reading stay. What a product still has stored (product_images and its history) is
cleaned by limpar_imagens_m491; the history keeps the old versions, as release.py checks.
"""

import hashlib
import io
import warnings
from pathlib import PurePath
from uuid import UUID, uuid4

from app.erp_local.core import ERPError, text

MAX_BYTES, MAX_PIXELS = 3_000_000, 40_000_000
FORMATS = {"JPEG": {"jpg", "jpeg"}, "PNG": {"png"}, "WEBP": {"webp"}}
MEDIA = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}
ASSET_SELECT = (
    "SELECT id,digest,format,width,height,size,filename,created_at FROM catalog_image_assets"
)
SCHEMA = """
CREATE TABLE IF NOT EXISTS catalog_image_assets (
 id TEXT PRIMARY KEY, digest TEXT UNIQUE NOT NULL, format TEXT NOT NULL,
 width INTEGER NOT NULL, height INTEGER NOT NULL, size INTEGER NOT NULL,
 filename TEXT NOT NULL, body BLOB NOT NULL, created_at TEXT NOT NULL,
 operation_key TEXT REFERENCES events(operation_key) DEFERRABLE INITIALLY DEFERRED);
CREATE TABLE IF NOT EXISTS product_images (
 sku TEXT PRIMARY KEY REFERENCES products(sku), version INTEGER NOT NULL,
 data TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS product_image_history (
 sku TEXT REFERENCES products(sku), version INTEGER NOT NULL, data TEXT NOT NULL,
 reason TEXT NOT NULL, operation_key TEXT REFERENCES events(operation_key), created_at TEXT,
 PRIMARY KEY(sku,version));
"""
COMMANDS = {"catalog.image.upload"}


def identifier(raw):
    try:
        result = str(UUID(raw))
        if result != raw:
            raise ValueError
        return result
    except (ValueError, TypeError, AttributeError):
        raise ERPError("image_identity", "Identificador da imagem inválido.") from None


def descriptor(row):
    return {**dict(row), "url": "/api/erp-local/catalog/images/" + row["id"]}


def inspect_image(raw, filename):
    # Imported here so the reception service runs without the image library.
    from PIL import Image, UnidentifiedImageError

    if not isinstance(filename, str) or any(ord(c) < 32 for c in filename):
        raise ERPError("image_name", "Nome do arquivo inválido.")
    filename = text(filename, "nome do arquivo", 120)
    if "/" in filename or "\\" in filename or any(ord(c) < 32 for c in filename):
        raise ERPError("image_name", "Informe somente o nome do arquivo.")
    if not isinstance(raw, bytes) or not raw or len(raw) > MAX_BYTES:
        raise ERPError("image_size", "Envie imagem de até 3 MB.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw), formats=list(FORMATS)) as image:
                kind, width, height = image.format, image.width, image.height
                if (
                    kind not in FORMATS
                    or PurePath(filename).suffix.lower().lstrip(".") not in FORMATS[kind]
                    or not 1 <= width * height <= MAX_PIXELS
                    or getattr(image, "n_frames", 1) != 1
                ):
                    raise ValueError
                image.verify()
            with Image.open(io.BytesIO(raw), formats=list(FORMATS)) as image:
                image.load()
    except (
        UnidentifiedImageError,
        OSError,
        ValueError,
        SyntaxError,
        EOFError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ):
        raise ERPError(
            "image_invalid", "Confira JPG, PNG ou WebP estático, com até 40 milhões de pixels."
        ) from None
    return {
        "format": kind,
        "width": width,
        "height": height,
        "filename": filename,
        "size": len(raw),
    }


def upload(erp, raw, filename):
    info = inspect_image(raw, filename)
    filename = info["filename"]
    digest = hashlib.sha256(raw).hexdigest()
    operation_key = "catalog-image-" + digest
    with erp.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            old = db.execute(ASSET_SELECT + " WHERE digest=?", (digest,)).fetchone()
            asset_id = old["id"] if old else str(uuid4())
            if not old:
                db.execute(
                    "INSERT INTO catalog_image_assets VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (
                        asset_id,
                        digest,
                        info["format"],
                        info["width"],
                        info["height"],
                        len(raw),
                        filename,
                        raw,
                        erp.now(),
                        operation_key,
                    ),
                )
            result = erp.execute_in(
                db,
                operation_key,
                "catalog.image.upload",
                {"id": asset_id, "digest": digest},
                actor="envio de imagem local",
            )
            db.commit()
            return {**result, "duplicate": bool(old)}
        except Exception:
            db.rollback()
            raise


def library(db, query="", offset=0):
    query = text(query, "pesquisa", 120) if query else ""
    total = db.execute(
        "SELECT count(*) FROM catalog_image_assets WHERE instr(lower(filename),lower(?))>0",
        (query,),
    ).fetchone()[0]
    rows = db.execute(
        ASSET_SELECT + " WHERE instr(lower(filename),lower(?))>0 "
        "ORDER BY created_at DESC,id LIMIT 50 OFFSET ?",
        (query, offset),
    ).fetchall()
    return {"items": [descriptor(r) for r in rows], "total": total, "offset": offset, "limit": 50}


def apply(erp, db, operation_key, kind, payload):
    if not isinstance(payload, dict) or set(payload) != {"id", "digest"}:
        raise ERPError("image_fields", "Dados da imagem não reconhecidos.")
    asset = db.execute(ASSET_SELECT + " WHERE id=?", (identifier(payload["id"]),)).fetchone()
    if not asset or asset["digest"] != payload["digest"]:
        raise ERPError("image_missing", "Envie o arquivo antes de vinculá-lo.")
    return {"image": descriptor(asset), "external_writes": False}
