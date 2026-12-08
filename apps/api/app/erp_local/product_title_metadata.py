"""M-645: cópia local dos dados usados na Descrição, sem rede durante a venda.

O erp_worker lê os SKUs do ERP (inclusive inativos/excluídos) e os cadastros do DaVinci em
transação somente leitura a cada volta. Não copia nomes: a venda lê o products.name e esta
cópia na mesma transação SQLite. Falha preserva a última cópia; em produção, cópia ausente,
vencida ou sem o SKU recusa uma NOVA descrição. ERP_DOCUMENT_TITLES=1 habilita essa exigência
antes da primeira leitura; ERP isolado sem a variável nem a tabela funciona como antes.
"""

import asyncio
import json
import logging
import os
import sqlite3
from datetime import UTC, datetime, timedelta

from app.erp_local.core import ERPError, dumps

log = logging.getLogger("erp.product_title_metadata")
TABLE = """CREATE TABLE IF NOT EXISTS product_title_metadata (
 sku TEXT PRIMARY KEY, data TEXT NOT NULL, captured_at TEXT NOT NULL)"""
VALIDITY = timedelta(minutes=30)
MESSAGE = "Não deu para conferir a Descrição e a Cor do produto. Atualize e tente de novo."
FIELDS = {"cor", "modelo", "condicoes", "china", "centro"}


async def read_metadata(session, skus):
    """A regra exata da lista, reutilizável pela simulação M-646 na sessão só leitura dela."""
    from app.services.estoque_movimentacao import _cadastros

    found, _tags = await _cadastros(session, skus, strict_centers=True)
    return {
        sku: {
            "cor": c.cor,
            "modelo": c.produto_modelo,
            "condicoes": c.condicoes,
            "china": c.china,
            "centro": c.centro,
        }
        for sku, c in found.items()
    }


def ler(skus):
    """Só o worker lê o DaVinci. Não abre conexão na criação de pedidos/documentos."""

    async def run():
        from app.db import SessionLocal, engine

        try:
            async with SessionLocal() as session:
                connection = await session.connection()
                await connection.exec_driver_sql(
                    "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
                )
                await connection.exec_driver_sql("SET LOCAL statement_timeout = '25s'")
                await connection.exec_driver_sql("SET LOCAL lock_timeout = '2s'")
                result = await read_metadata(session, skus)
                await session.rollback()
                return result
        finally:
            await engine.dispose()

    return asyncio.run(run())


def guardar(erp, rows):
    """Substituição atômica: nunca mistura Cor/Modelo/Condição de leituras diferentes."""
    if not isinstance(rows, dict) or any(
        not isinstance(sku, str)
        or not isinstance(data, dict)
        or set(data) != FIELDS
        or not isinstance(data["condicoes"], list)
        for sku, data in rows.items()
    ):
        raise ValueError("Metadados da Descrição fora do formato")
    with erp.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(TABLE)
        db.execute("DELETE FROM product_title_metadata")
        db.executemany(
            "INSERT INTO product_title_metadata VALUES (?,?,?)",
            [(sku, dumps(data), erp.now()) for sku, data in rows.items()],
        )
        db.commit()


def atualizar(erp, reader=None):
    """Falhas são registradas; uma cópia ruim não substitui a anterior."""
    try:
        with erp.connection() as db:
            skus = [r[0] for r in db.execute("SELECT sku FROM products ORDER BY sku")]
        rows = (reader or ler)(skus)
        if set(rows) != set(skus):
            raise ValueError("Cópia da Descrição incompleta")
        guardar(erp, rows)
        return {"ok": True, "products": len(rows)}
    except Exception as error:  # noqa: BLE001 - preserva a cópia; a venda confere sua validade
        log.warning("Descrição e Cor não lidas: %s", type(error).__name__)
        return {"ok": False, "error": type(error).__name__}


def copia(db, sku, *, now=None):
    """Dados do SKU, ou None apenas no ERP independente sem fonte configurada."""
    required = os.environ.get("ERP_DOCUMENT_TITLES") == "1"
    try:
        row = db.execute(
            "SELECT data,captured_at FROM product_title_metadata WHERE sku=?", (sku,)
        ).fetchone()
    except sqlite3.OperationalError:
        if not required:
            return None
        raise ERPError("document_title_metadata", MESSAGE, 409) from None
    try:
        stamp = datetime.fromisoformat(row[1])
        if stamp.tzinfo is None or abs((now or datetime.now(UTC)) - stamp) > VALIDITY:
            raise ValueError("Cópia da Descrição vencida")
        data = json.loads(row[0])
        if set(data) != FIELDS:
            raise ValueError("Cópia da Descrição inválida")
        return data
    except (TypeError, ValueError):
        raise ERPError("document_title_metadata", MESSAGE, 409) from None
