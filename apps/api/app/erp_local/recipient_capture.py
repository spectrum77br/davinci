"""Buyer and recipient kept per order while the store still shows them.

Stores open this data only for a while: Shopee masks it again after PROCESSED. So a complete
reading is kept and a later masked one never replaces it. Only the projection is stored, never the
store's raw reply. No store is read here: the reader is handed in and lives with the credentials.

A person may correct the buyer and the delivery address on the sale's window (correct, 08/12/2026,
Marco: "precisamos deixar que alterações aqui na info do pedido da venda seja permitido também").
The correction is kept here only: nothing goes to the store, to Bling or to UpSeller, and what the
store shows later never replaces it (read_status MANUAL). Who changed which fields stays in
native_order_recipient_edits, without the values.
"""

import hashlib
import json
import os
import re
from datetime import UTC, datetime

from app.erp_local import bling_copy_order_probe, channel_recipients, pii, quem_fez
from app.erp_local.core import ERPError, dumps, text

SCHEMA = (
    """
CREATE TABLE IF NOT EXISTS native_order_recipients (
 channel TEXT NOT NULL, store TEXT NOT NULL, external_id TEXT NOT NULL, ready INTEGER NOT NULL,
 missing TEXT NOT NULL, data TEXT NOT NULL, read_status TEXT, captured_at TEXT NOT NULL,
 PRIMARY KEY(channel,store,external_id));
CREATE TABLE IF NOT EXISTS native_order_recipient_edits (
 id INTEGER PRIMARY KEY AUTOINCREMENT, channel TEXT NOT NULL, store TEXT NOT NULL,
 number TEXT NOT NULL, actor TEXT NOT NULL, fields TEXT NOT NULL, edited_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS native_order_recipient_edits_sale
 ON native_order_recipient_edits(channel,store,number);
"""
    + pii.SCHEMA
)
COMMANDS = {"recipient.capture", "recipient.correct"}
# read_status of a reading a person corrected: the store's later readings leave it alone.
MANUAL = "manual"
# What the sale's window lets a person change, with the name each field has there.
EDITABLE = {
    "buyer": {"name": "Cliente", "document": "CPF/CNPJ"},
    "recipient": {
        "name": "Nome",
        "postal_code": "CEP",
        "state": "UF",
        "city": "Cidade",
        "district": "Bairro",
        "street": "Endereço",
        "number": "Número",
        "complement": "Complemento",
        "phone": "Telefone",
    },
}
FIELD_SIZE = 120
CAPTURE_ENV = "ERP_RECIPIENT_CAPTURE"
BATCH = 50
CLOSED = {"cancelled", "canceled", "delivered", "completed", "complete", "returned", "refunded"}
ADDRESS = ["street", "number", "complement", "district", "city", "state", "postal_code"]


def apply(erp, db, p):
    fields = {"channel", "store", "external_id", "read_status", "captured_at", "projection"}
    if not isinstance(p, dict) or set(p) != fields or not isinstance(p["projection"], dict):
        raise ERPError("recipient_fields", "Leitura do destinatário não reconhecida.")
    channel, store = text(p["channel"], "canal"), text(p["store"], "conta")
    external, projection = text(p["external_id"], "pedido"), p["projection"]
    current = db.execute(
        "SELECT ready,read_status FROM native_order_recipients "
        "WHERE channel=? AND store=? AND external_id=?",
        (channel, store, external),
    ).fetchone()
    ready = bool(projection.get("ready"))
    if current and current["read_status"] == MANUAL:
        return {"kept": True, "ready": bool(current["ready"])}
    if current and current["ready"] and not ready:
        return {"kept": True, "ready": True}
    db.execute(
        "INSERT OR REPLACE INTO native_order_recipients VALUES (?,?,?,?,?,?,?,?)",
        (
            channel,
            store,
            external,
            int(ready),
            dumps(projection.get("missing") or []),
            # Sealed when the server has a master key: the log and the table keep ciphertext.
            dumps(
                projection["sealed"]
                if pii.is_sealed(projection.get("sealed"))
                else {"buyer": projection["buyer"], "recipient": projection["recipient"]}
            ),
            p["read_status"],
            p["captured_at"],
        ),
    )
    return {"kept": False, "ready": ready}


def capture(erp, channel, store, external, raw, *, status=None, now=None):
    projection = channel_recipients.project(channel, raw, store)
    with erp.connection() as db:
        stored = for_order(db, channel, store, external)
    if stored and stored["manual"]:
        # Corrected by a person on the sale's window: what the store shows does not undo it.
        return {"kept": True, "ready": stored["ready"]}
    if stored and (stored["ready"] or not projection["ready"]):
        same = {"buyer": stored["buyer"], "recipient": stored["recipient"]} == {
            "buyer": projection["buyer"],
            "recipient": projection["recipient"],
        }
        # The same reading every five minutes would only pile up identical records.
        if same or stored["ready"] and not projection["ready"]:
            return {"kept": True, "ready": stored["ready"]}
    moment = (now or datetime.now(UTC)).isoformat()
    digest = hashlib.sha256(dumps([projection, status, moment]).encode()).hexdigest()
    ref = f"{channel}:{store}:{external}"
    try:
        with erp.connection() as db:
            sealed = pii.seal(
                db,
                ref,
                channel,
                {"buyer": projection["buyer"], "recipient": projection["recipient"]},
            )
    except ERPError as error:
        if error.code in {"pii_key_missing", "pii_purged"}:
            return {"kept": False, "ready": False, "state": error.code}
        raise
    if pii.is_sealed(sealed):
        projection = {
            "ready": projection.get("ready"),
            "missing": projection.get("missing") or [],
            "sealed": sealed,
        }
    return erp.command(
        f"recipient-v1:{channel}:{store}:{external}:{digest[:32]}",
        "recipient.capture",
        {
            "channel": channel,
            "store": store,
            "external_id": external,
            "read_status": status,
            "captured_at": moment,
            "projection": projection,
        },
        actor="recepção de pedidos",
    )


def for_order(db, channel, store, external):
    row = db.execute(
        "SELECT * FROM native_order_recipients WHERE channel=? AND store=? AND external_id=?",
        (channel, store, external),
    ).fetchone()
    if not row:
        return None
    data = pii.open_value(db, json.loads(row["data"]))
    if data is None:
        # Erased by the retention window, or sealed and the master key is absent.
        return None
    return {
        **data,
        "ready": bool(row["ready"]),
        "missing": json.loads(row["missing"]),
        "captured_at": row["captured_at"],
        "manual": row["read_status"] == MANUAL,
    }


def for_sale(db, channel, store, externals):
    """The reading a sale shows, from the orders of the sale: a complete one wins over the others,
    else the first kept. None when no order of the sale has one."""
    shown = None
    for external in externals:
        reading = for_order(db, channel, store, external)
        if reading and (shown is None or reading["ready"]):
            shown = reading
    return shown


def due(db, channel, store):
    """Orders worth reading now: open at the store and still without a complete reading."""
    latest = {}
    for row in db.execute(
        "SELECT external_id,data FROM native_order_observations "
        "WHERE channel=? AND store=? ORDER BY updated_at",
        (channel, store),
    ):
        latest[row["external_id"]] = json.loads(row["data"]).get("status")
    done = {
        row[0]
        for row in db.execute(
            "SELECT external_id FROM native_order_recipients "
            "WHERE channel=? AND store=? AND (ready=1 OR read_status=?)",
            (channel, store, MANUAL),
        )
    }
    from app.erp_local.native_ingest import OPEN_STATUS

    # Stores only show the buyer while the sale is released for shipping; unpaid shows nothing.
    # The copy of Bling has it for any sale Bling keeps (Temu; ML Fioree's sales read until 17/12).
    allowed = None if bling_copy_order_probe.copied(channel, store) else OPEN_STATUS.get(channel)
    result = {}
    for external, status in sorted(latest.items()):
        if external in done or str(status or "").casefold() in CLOSED:
            continue
        if allowed is None or str(status or "").upper() in allowed:
            result[external] = status
    return result


def read_due(erp, channel, store, reader, *, now=None):
    """One capture round. Read failures leave the orders due for the next one."""
    with erp.connection() as db:
        pending = due(db, channel, store)
    if channel not in channel_recipients.READERS:
        return {"state": "not_supported", "due": len(pending), "ready": 0}
    ids = list(pending)[:BATCH]
    if not ids:
        return {"state": "nothing_due", "due": 0, "ready": 0}
    replies = reader(channel=channel, store=store, ids=ids)
    ready = 0
    for external in ids:
        if external in replies:
            done = capture(
                erp, channel, store, external, replies[external], status=pending[external], now=now
            )
            ready += bool(done.get("ready"))
    return {"state": "read", "due": len(pending), "ready": ready}


def _typed(body, current):
    """The buyer and the delivery address as the window sent them, over what is kept: only the
    fields of EDITABLE, each a short text. A masked value ("Jo** Si***") is refused instead of
    stored: it is how a store hides the data, never the data."""
    typed = {}
    for side, fields in EDITABLE.items():
        given = body.get(side)
        if given is None:
            given = {}
        if not isinstance(given, dict) or set(given) - set(fields):
            raise ERPError("recipient_fields", "Dados do comprador não reconhecidos.", 422)
        typed[side] = {field: str((current.get(side) or {}).get(field) or "") for field in fields}
        for field, value in given.items():
            if not isinstance(value, str) or len(value) > FIELD_SIZE:
                raise ERPError(
                    "recipient_field", f"{fields[field]}: use até {FIELD_SIZE} letras.", 422
                )
            if "*" in value:
                raise ERPError(
                    "recipient_masked",
                    f"{fields[field]}: tire os asteriscos. O dado escondido pela loja não serve.",
                    422,
                )
            typed[side][field] = value.strip()
    return typed


def correct(erp, channel, store, number, body, actor=None, *, now=None):
    """The sale's window › Alterar: the buyer and the delivery address a person typed take the
    place of the reading, for every order of the sale (a cart has one buyer and one address).
    Checked as a store's reply is (channel_recipients.by_hand): what is missing is said, never
    refused, so a half-corrected address is not lost. Nothing leaves the ERP."""
    from app.erp_local import native_ingest

    if not isinstance(body, dict):
        raise ERPError("recipient_fields", "Dados do comprador não reconhecidos.", 422)
    channel, store, number = (str(v or "").strip() for v in (channel, store, number))
    with erp.connection() as db:
        unit = native_ingest._units(db, channel, store).get(number)
        if not unit:
            raise ERPError("store_sale_not_found", "Venda da conta não encontrada.", 404)
        shown = None
        for external in unit:
            reading = for_order(db, channel, store, external)
            if reading and (shown is None or reading["ready"]):
                shown = reading
    shown = shown or {}
    typed = _typed(body, shown)
    projection = channel_recipients.by_hand(typed["buyer"], typed["recipient"])
    changed = [
        label
        for side, fields in EDITABLE.items()
        for field, label in fields.items()
        if str((shown.get(side) or {}).get(field) or "") != projection[side][field]
    ]
    result = {"changed": changed, "ready": projection["ready"], "missing": projection["missing"]}
    if not changed:
        return result
    moment = (now or datetime.now(UTC)).isoformat()
    kept = {"buyer": projection["buyer"], "recipient": projection["recipient"]}
    readings = []
    with erp.connection() as db:
        for external in sorted(unit):
            sealed = pii.seal(db, f"{channel}:{store}:{external}", channel, kept)
            readings.append({"external_id": external, "data": sealed})
    digest = hashlib.sha256(dumps([kept, moment]).encode()).hexdigest()
    erp.command(
        f"recipient-correct-v1:{channel}:{store}:{number}:{digest[:32]}",
        "recipient.correct",
        {
            "channel": channel,
            "store": store,
            "number": number,
            "edited_at": moment,
            "ready": projection["ready"],
            "missing": projection["missing"],
            "fields": changed,
            "readings": readings,
        },
        actor=actor or "operador local",
    )
    return result


def apply_correction(erp, db, key, p):
    fields = {"channel", "store", "number", "edited_at", "ready", "missing", "fields", "readings"}
    if not isinstance(p, dict) or set(p) != fields or not isinstance(p["readings"], list):
        raise ERPError("recipient_fields", "Correção do comprador não reconhecida.")
    channel, store = text(p["channel"], "canal"), text(p["store"], "conta")
    number = text(p["number"], "pedido")
    for reading in p["readings"]:
        db.execute(
            "INSERT OR REPLACE INTO native_order_recipients VALUES (?,?,?,?,?,?,?,?)",
            (
                channel,
                store,
                text(reading["external_id"], "pedido"),
                int(bool(p["ready"])),
                dumps(p["missing"] or []),
                dumps(reading["data"]),
                MANUAL,
                p["edited_at"],
            ),
        )
    actor = db.execute("SELECT actor FROM events WHERE operation_key=?", (key,)).fetchone()[0]
    db.execute(
        "INSERT INTO native_order_recipient_edits(channel,store,number,actor,fields,edited_at) "
        "VALUES (?,?,?,?,?,?)",
        (channel, store, number, actor, dumps(p["fields"]), p["edited_at"]),
    )
    return {"ready": bool(p["ready"]), "missing": p["missing"] or []}


def edits(db, channel, store, number, limit=10):
    """Who corrected the buyer of a sale, when and which fields (never the values), newest first.
    Who, by name (M-957); the table keeps the key."""
    quem = quem_fez.tradutor(db)
    return [
        {"actor": quem(row["actor"]), "at": row["edited_at"], "fields": json.loads(row["fields"])}
        for row in db.execute(
            "SELECT actor,fields,edited_at FROM native_order_recipient_edits "
            "WHERE channel=? AND store=? AND number=? ORDER BY id DESC LIMIT ?",
            (channel, store, str(number), limit),
        )
    ]


def summary(db):
    """Counts per account. Names, documents and addresses never reach a report."""
    report = {}
    for row in db.execute("SELECT channel,store,ready,missing FROM native_order_recipients"):
        entry = report.setdefault(
            f"{row['channel']}:{row['store']}", {"ready": 0, "incomplete": 0, "missing": {}}
        )
        entry["ready" if row["ready"] else "incomplete"] += 1
        for reason in json.loads(row["missing"]):
            entry["missing"][reason] = entry["missing"].get(reason, 0) + 1
    return report


def _address(delivery):
    return {
        **{field: delivery[field] for field in ADDRESS if delivery.get(field)},
        **({"ibge_code": delivery["ibge_code"]} if delivery.get("ibge_code") else {}),
    }


def contact_for(erp, captured):
    """The buyer as a customer, on the address of this order. Repeat buyers keep their record."""
    buyer, delivery = captured["buyer"], captured["recipient"]
    document = buyer["document"]
    wanted = {
        "name": buyer["name"][:120],
        "person_type": "J" if len(document) > 11 else "F",
        "document": document,
        **_address(delivery),
    }
    with erp.connection() as db:
        existing = next(
            (
                row
                for row in db.execute("SELECT id,version,data FROM own_contacts")
                if re.sub(r"\D", "", json.loads(row["data"]).get("document") or "") == document
            ),
            None,
        )
        old = json.loads(existing["data"]) if existing else None
    if old and all(old.get(field) == value for field, value in wanted.items()):
        return existing["id"]
    roles = sorted({*(old.get("roles") or []), "customer"}) if old else ["customer"]
    payload = {"data": {**(old or {}), **wanted, "roles": roles}}
    if existing:
        payload.update(id=existing["id"], version=existing["version"])
    digest = hashlib.sha256(dumps(payload).encode()).hexdigest()
    return erp.command("recipient-contact-v1:" + digest, "contact.save", payload)["id"]


def order_recipient(captured):
    """What the label needs, from the delivery side of the reading."""
    delivery = captured["recipient"]
    return {"name": delivery.get("name") or "", **{f: delivery.get(f) or "" for f in ADDRESS}}


# Channels whose buyer comes from DaVinci's copy of Bling while Bling is on (no own access yet).
# Amazon: buyer and address need restricted roles; at the switch they come from our own app.
# Temu: the whole sale comes from the copy until the store authorizes our own app. So did ML
# Fioree's, until 17/12/2026 (bling_copy_order_probe.ENCERRADAS): read straight since then.
FROM_BLING = {"amazon", "temu"}
AMAZON_ID = re.compile(r"\d{3}-\d{7}-\d{7}")
SALE_NUMBERS = {"amazon": AMAZON_ID, **bling_copy_order_probe.NUMBERS}


def from_bling(channel, store):
    return channel in FROM_BLING or bling_copy_order_probe.copied(channel, store)


BLING_COPY_SQL = (
    "SELECT coalesce(json_agg(t),'[]') FROM (SELECT DISTINCT ON (numeroloja)"
    " numeroloja::text AS order_id, nome_destinatario AS name,"
    " documento_destinatario AS document, endereco_destino AS street,"
    " numero_destino AS number, complemento_destino AS complement,"
    " bairro_destino AS district, cidade_destino AS city, uf_destino AS state,"
    " cep_destino AS postal_code FROM davinci.bling_orders WHERE numeroloja IN ({ids})"
    " ORDER BY numeroloja, updated_at DESC) t"
)


def bling_copy_reader(read=None):
    """Reads the buyer of these sales from DaVinci's copy of Bling, read only, by order number."""
    if read is None:
        from app.erp_local.bling_mirror import read_local as read

    def reader(*, channel, store, ids):
        pattern = SALE_NUMBERS.get(channel)
        valid = [i for i in ids if pattern and pattern.fullmatch(str(i))]
        if not from_bling(channel, store) or not valid:
            return {}
        rows = read(BLING_COPY_SQL.format(ids=",".join(f"'{i}'" for i in valid)))
        return {str(r["order_id"]): r for r in rows if r.get("name") or r.get("document")}

    return reader


def ssh_reader(alias="davinci-prod"):
    """Brings buyer data to wherever the ERP runs, so it opens only where that is the server."""
    from pathlib import Path

    if os.environ.get(CAPTURE_ENV) != "1":
        raise ERPError(
            "recipient_capture_closed", "A leitura de compradores segue fechada aqui.", 409
        )
    here = Path(__file__).parent

    def read(*, channel, store, ids):
        from app.erp_local.native_ingest import run_on_host

        helpers = (here / f"{channel}_order_probe.py").read_text("utf-8")
        script = (
            helpers.split('if __name__ == "__main__":')[0]
            + "\n"
            + (here / "recipient_order_read.py").read_text("utf-8")
        )
        request = {"platform": channel, "integration_id": store, "ids": ids}
        return run_on_host(script.encode("utf-8"), request, alias=alias)

    return read
