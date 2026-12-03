"""A lista "Tag de envio" de Cadastros › Produtos, guardada no ERP (M-355, 03/12/2026).

Quem tem a lista é o DaVinci. O robô do ERP a lê a cada rodada (só leitura) e guarda aqui a última
que conseguiu ler. É com ela que um comando que grava em todas as tags acha os outros códigos do
número do produto (numero.numero): nunca com uma lista mandada pela tela, que, vazia ou errada,
juntaria códigos de produtos diferentes. Sem a lista, o pedido é recusado e nada é gravado.
"""

import json
import logging
import sqlite3
from collections import defaultdict

from app.erp_local.core import ERPError, dumps
from app.erp_local.numero import numero, tags_da_lista

log = logging.getLogger("erp.tags_envio")

TABLE = (
    "CREATE TABLE IF NOT EXISTS envio_tags (id INTEGER PRIMARY KEY CHECK(id=1),"
    " nomes TEXT NOT NULL, lida_em TEXT NOT NULL)"
)
# A mesma lista de services/sku_tag_envio.tags_de_envio, em um valor JSON (read_local).
TAGS_SQL = (
    "SELECT coalesce(json_agg(c.nome ORDER BY c.nome),'[]') FROM davinci.produto_cadastros c"
    " JOIN davinci.produto_cadastro_tipos t ON t.id=c.tipo_id WHERE t.chave='tag_envio'"
)


def atualizar(erp, reader=None):
    """Lê a lista no DaVinci e a guarda quando mudou. Sem resposta, fica a última lida; nunca para a
    rodada do robô."""
    try:
        if reader is None:
            from app.erp_local.bling_mirror import read_local as reader
        nomes = [str(n) for n in reader(TAGS_SQL)]
        with erp.connection() as db:
            db.execute(TABLE)
            antes = db.execute("SELECT nomes FROM envio_tags").fetchone()
            if not antes or antes[0] != dumps(nomes):
                db.execute(
                    "INSERT OR REPLACE INTO envio_tags VALUES (1,?,?)", (dumps(nomes), erp.now())
                )
    except Exception as error:  # noqa: BLE001 - a rodada segue, com a última lista lida
        log.warning("tags de envio não lidas: %s", type(error).__name__)


def lidas(db):
    """As tags guardadas, como `numero` as pede; () sem nenhuma lida. Só as que começam com ponto:
    um nome solto ("4") tiraria o fim da numeração e juntaria produtos diferentes (dg054 e dg05)."""
    try:
        row = db.execute("SELECT nomes FROM envio_tags").fetchone()
    except sqlite3.OperationalError:  # o robô ainda não leu nenhuma vez
        return ()
    nomes = json.loads(row[0]) if row else []
    return tuple(t for t in tags_da_lista(",".join(nomes)) if t.startswith("."))


def _excluidos_na_origem(db):
    """Os códigos excluídos antes de o cadastro ser do ERP: aqui ficaram "Inativo"
    (catalog_follow.FOLLOWED). Vale a cópia do DaVinci, por código, como no Estoque produto dos
    Anúncios (listings._number_view, M-359); fora dela, a situação com que o produto veio. Quem teve
    a Situação mudada por uma pessoa aqui não é um deles."""
    from app.erp_local import catalog_follow

    copia = defaultdict(set)
    try:
        for sku, letra in db.execute(
            "SELECT json_extract(data,'$.sku'),json_extract(data,'$.situacao') "
            "FROM reference_rows WHERE kind='products'"
        ):
            copia[str(sku or "").strip().casefold()].add(str(letra or "").upper())
    except sqlite3.OperationalError:  # a cópia ainda não chegou
        pass
    fora = {
        sku
        for sku, letra in db.execute(
            "SELECT p.sku,json_extract(o.data,'$.source_status') FROM products p"
            " LEFT JOIN catalog_origin o ON o.sku=p.sku"
        )
        if copia.get(sku.strip().casefold(), {str(letra or "").upper()}) == {"E"}
    }
    return fora - {sku for sku, campo in catalog_follow.kept(db) if campo == "status"}


def outros_codigos(db, *skus):
    """Os outros códigos do número de cada um (dg054.ci → dg054.sp), ativos e inativos; excluído,
    não, nem o que já veio excluído da origem e aqui aparece como inativo."""
    from app.erp_local.product_details import details

    tags = lidas(db)
    if not tags:
        raise ERPError("tags_envio", "Não deu para ler as tags de envio.", 409)
    numeros = {numero(sku, tags) for sku in skus}
    excluidos = _excluidos_na_origem(db)
    return [
        codigo
        for (codigo,) in db.execute("SELECT sku FROM products ORDER BY sku").fetchall()
        if codigo not in skus
        and numero(codigo, tags) in numeros
        and (situacao := details(db, codigo)["status"]) != "deleted"
        and not (situacao == "inactive" and codigo in excluidos)
    ]


def recusa_de(codigo, error):
    """A recusa de outro código do número, dizendo qual."""
    return ERPError(error.code, f"{codigo}: {error.message}", error.status)
