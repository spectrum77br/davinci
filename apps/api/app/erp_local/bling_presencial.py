"""Read-only display of Bling's Venda Presencial sales without a marketplace number."""

import json
import sqlite3

from app.erp_local import bling_mirror
from app.erp_local.core import ERPError

STORE = "205975478"
CHANNEL = "presencial"
NAME = "Venda Presencial"
# The same 180 days as the old orders' copy (bling_old_orders.DAYS, M-831 on 14/12/2026).
# This store has a DaVinci account record but no marketplace integration. Other
# physical channels (returns/counts and distribution) must stay out of sales.
SQL = f"""
WITH cadastro AS (
    SELECT max(account_name) AS name,
           CASE WHEN count(*) = count(sales_team) AND min(sales_team) = max(sales_team)
                THEN max(sales_team) END AS sales_team
    FROM davinci.store_info WHERE bling_store_id = '{STORE}' AND platform = 'presencial'
    HAVING count(*) > 0
), versoes AS (
    SELECT numero, max(bling_id) AS bling_id
    FROM davinci.bling_orders
    WHERE loja = '{STORE}' AND data >= current_date - 180
      AND numero ~ '^[0-9]+$'
    GROUP BY numero
)
SELECT coalesce(json_agg(p ORDER BY number), '[]') FROM (
    SELECT v.numero AS number, max(b.situacao) AS situation,
           min((b.data AT TIME ZONE 'America/Sao_Paulo')::date)::text AS day,
           max(b.total)::text AS total, c.name, c.sales_team,
           q.numero::text AS equipe_numero,
           json_agg(json_build_object(
               'sku', b.item_codigo, 'name', b.item_descricao,
               'quantity', coalesce(nullif(b.item_quantidade, 0), 1)::text,
               'price', b.itemvalor::text) ORDER BY b.item_index) AS items
    FROM versoes v JOIN davinci.bling_orders b ON b.bling_id = v.bling_id AND b.numero = v.numero
    CROSS JOIN cadastro c
    LEFT JOIN davinci.equipes q ON q.id = c.sales_team
    WHERE b.loja = '{STORE}' AND nullif(trim(b.numeroloja), '') IS NULL
      AND b.situacao ~ '^[0-9]+$' AND b.item_index IS NOT NULL
      AND nullif(trim(b.item_codigo), '') IS NOT NULL
    GROUP BY v.numero, c.name, c.sales_team, q.numero
) p
"""  # noqa: S608 - the store id is a static identifier
SIGNATURE_SQL = "SELECT number, data FROM bling_vendas_presenciais ORDER BY number"


def run(erp, reader=bling_mirror.read_local):
    """Replace only the physical display copy, atomically, after a successful read."""
    try:
        rows = reader(SQL)
    except ERPError as error:
        return {"state": error.code}
    if not isinstance(rows, list):
        return {"state": "source_unavailable"}
    records = {}
    for row in rows:
        if not isinstance(row, dict) or not str(row.get("number") or "").isdigit():
            return {"state": "invalid_rows"}
        items = bling_mirror.display_lines(row.get("items"))
        if not items:
            return {"state": "invalid_rows"}
        # M-939: the number comes from Cadastros › Venda › Equipe, in the same read.
        team = str(row.get("equipe_numero") or "").strip()
        total = bling_mirror._number(row.get("total"))
        record = {
            **row,
            "items": items,
            "equipe": team or None,
            "total": f"{total:.2f}" if total is not None else None,
        }
        number = str(row["number"])
        if number in records:
            return {"state": "invalid_rows"}
        records[number] = json.dumps(record, separators=(",", ":"), sort_keys=True)
    with erp.connection() as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS bling_vendas_presenciais "
            "(number TEXT PRIMARY KEY, data TEXT NOT NULL)"
        )
        db.execute("BEGIN IMMEDIATE")
        previous = dict(db.execute(SIGNATURE_SQL))
        db.executemany(
            "DELETE FROM bling_vendas_presenciais WHERE number = ?",
            [(key,) for key in previous.keys() - records.keys()],
        )
        db.executemany(
            "INSERT OR REPLACE INTO bling_vendas_presenciais VALUES (?, ?)",
            [(key, value) for key, value in records.items() if previous.get(key) != value],
        )
        db.commit()
    return {"orders": len(records)}


def one(db, number):
    try:
        row = db.execute(
            "SELECT data FROM bling_vendas_presenciais WHERE number=?", (number,)
        ).fetchone()
    except sqlite3.OperationalError as error:
        if "no such table" not in str(error):
            raise
        return None
    return json.loads(row[0]) if row else None
