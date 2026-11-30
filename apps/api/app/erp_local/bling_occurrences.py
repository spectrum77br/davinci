"""Bling's own "Ocorrências" of each sale order, kept beside the ERP (30/11/2026).

DaVinci records every change of situation it makes since 29/11/2026 23:10 (M-173). What came
before, and whatever someone changes on Bling's own screen, only Bling's "Ocorrências" has (date,
time, text, user, situation), and Bling's API does not give them. A reader that runs in a browser
logged into Bling asks Bling's screen for them, order by order, and posts here what it got. The
ERP only stores them (by the occurrence's own id: reading twice changes nothing) and shows them in
Pedidos 2 › Situações do pedido, beside DaVinci's own record. Nothing goes to Bling.
"""

import re
import sqlite3
from datetime import UTC, datetime

from app.erp_local.core import ERPError

SCHEMA = """
CREATE TABLE IF NOT EXISTS bling_occurrences(
 id TEXT PRIMARY KEY, number TEXT NOT NULL, bling_id TEXT NOT NULL, at TEXT NOT NULL,
 situation_id TEXT NOT NULL, situation TEXT NOT NULL, user TEXT NOT NULL, text TEXT NOT NULL,
 seen_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS bling_occurrences_number ON bling_occurrences(number, at);
CREATE TABLE IF NOT EXISTS bling_occurrence_reads(
 number TEXT PRIMARY KEY, bling_id TEXT NOT NULL, read_at TEXT NOT NULL, situation TEXT NOT NULL,
 count INTEGER NOT NULL);
"""
MAX_ORDERS = 400
MAX_PER_ORDER = 500
DIGITS = re.compile(r"\d{1,20}")
DAY = re.compile(r"(\d{2})/(\d{2})/(\d{4})")
HOUR = re.compile(r"([01]\d|2[0-3]):([0-5]\d)")
# Situations an order no longer leaves: read after the ones still being worked on.
FINAL = {"12", "83953", "545902"}
PENDING_SQL = (
    "SELECT coalesce(json_agg(t),'[]') FROM (SELECT numero::text AS numero,"
    " max(bling_id)::text AS bling_id, max(situacao)::text AS situacao,"
    " min(data)::date::text AS dia FROM davinci.bling_orders"
    # 45 days: older orders no longer change.
    " WHERE data >= current_date - 45 AND bling_id IS NOT NULL AND numero IS NOT NULL"
    " GROUP BY numero) t"
)


def _fail(what):
    return ERPError("ocorrencias_invalidas", f"Ocorrências fora do formato ({what}).")


def _digits(value, what):
    text = str(value if value is not None else "").strip()
    if not DIGITS.fullmatch(text):
        raise _fail(what)
    return text


def _text(value, limit):
    return re.sub(r"\s+", " ", str(value if value is not None else "")).strip()[:limit]


def _occurrence(raw):
    if not isinstance(raw, dict):
        raise _fail("ocorrência")
    day, hour = DAY.fullmatch(_text(raw.get("data"), 10)), HOUR.fullmatch(_text(raw.get("hora"), 5))
    if not day or not hour:
        raise _fail("data e hora")
    try:
        datetime(int(day[3]), int(day[2]), int(day[1]))
    except ValueError:
        raise _fail("data e hora") from None
    situation = raw.get("situacao") if isinstance(raw.get("situacao"), dict) else {}
    return {
        "id": _digits(raw.get("id"), "id da ocorrência"),
        # As Bling shows it, in Brasília's time.
        "at": f"{day[3]}-{day[2]}-{day[1]}T{hour[1]}:{hour[2]}",
        "situation_id": _digits(situation.get("id"), "situação"),
        "situation": _text(situation.get("nome"), 60),
        "user": _text(raw.get("usuario"), 80),
        "text": _text(raw.get("ocorrencia"), 500),
    }


def store(erp, body, now=None):
    """POST /api/erp-local/bling-ocorrencias: what the reader got from Bling's screen."""
    orders = body.get("pedidos") if isinstance(body, dict) else None
    if not isinstance(orders, list) or not 0 < len(orders) <= MAX_ORDERS:
        raise _fail("pedidos")
    parsed = []
    for order in orders:
        if not isinstance(order, dict):
            raise _fail("pedido")
        rows = order.get("ocorrencias")
        if not isinstance(rows, list) or len(rows) > MAX_PER_ORDER:
            raise _fail("ocorrências do pedido")
        parsed.append(
            (
                _digits(order.get("numero"), "número do pedido"),
                _digits(order.get("bling_id"), "id do pedido"),
                _digits(order.get("situacao_atual"), "situação do pedido"),
                [_occurrence(row) for row in rows],
            )
        )
    moment = (now or datetime.now(UTC)).replace(microsecond=0).isoformat()
    added = same = 0
    with erp.connection() as db:
        db.executescript(SCHEMA)
        for number, bling_id, situation, rows in parsed:
            for row in rows:
                done = db.execute(
                    "INSERT OR IGNORE INTO bling_occurrences VALUES (?,?,?,?,?,?,?,?,?)",
                    (
                        row["id"],
                        number,
                        bling_id,
                        row["at"],
                        row["situation_id"],
                        row["situation"],
                        row["user"],
                        row["text"],
                        moment,
                    ),
                ).rowcount
                added += done
                same += not done
            db.execute(
                "INSERT INTO bling_occurrence_reads VALUES (?,?,?,?,?) ON CONFLICT(number) DO "
                "UPDATE SET bling_id=excluded.bling_id,read_at=excluded.read_at,"
                "situation=excluded.situation,count=excluded.count",
                (number, bling_id, moment, situation, len(rows)),
            )
        db.commit()
    return {"pedidos": len(parsed), "novas": added, "iguais": same}


def _reads(db):
    try:
        return {
            row[0]: row[1]
            for row in db.execute("SELECT number,situation FROM bling_occurrence_reads")
        }
    except sqlite3.OperationalError:  # the tables appear with the first reading
        return {}


def pending(db, limit=None, reader=None):
    """GET …/pendentes: orders whose occurrences were never read, or whose situation changed since
    the reading. The ones still being worked on come first, the newest first."""
    if reader is None:
        from app.erp_local.bling_mirror import read_local as reader
    read = _reads(db)
    todo = [
        order
        for order in reader(PENDING_SQL)
        if read.get(str(order["numero"])) != str(order["situacao"])
    ]
    todo.sort(key=lambda o: (str(o["situacao"]) in FINAL, -int(o["numero"])))
    cut = todo if limit is None else todo[: max(int(limit), 0)]
    return {
        "total": len(todo),
        "pedidos": [{"numero": str(o["numero"]), "bling_id": str(o["bling_id"])} for o in cut],
    }


def for_order(db, number):
    """GET /api/erp-local/store-sales/ocorrencias: the order's occurrences, oldest first, and when
    they were read (None: never)."""
    number = _digits(number, "número do pedido")
    try:
        read = db.execute(
            "SELECT read_at FROM bling_occurrence_reads WHERE number=?", (number,)
        ).fetchone()
        rows = db.execute(
            "SELECT id,at,situation_id,situation,user,text FROM bling_occurrences "
            "WHERE number=? ORDER BY at, CAST(id AS INTEGER)",
            (number,),
        ).fetchall()
    except sqlite3.OperationalError:  # the tables appear with the first reading
        read, rows = None, []
    return {
        "numero": number,
        "lido_em": read[0] if read else None,
        "ocorrencias": [
            {
                "id": row[0],
                "data": f"{row[1][8:10]}/{row[1][5:7]}/{row[1][0:4]}",
                "hora": row[1][11:16],
                "situacao": {"id": row[2], "nome": row[3]},
                "usuario": row[4],
                "texto": row[5],
            }
            for row in rows
        ],
    }
