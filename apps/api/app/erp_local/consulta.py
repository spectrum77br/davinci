"""Consulta: the ERP open to the team while Bling still owns stock, orders and the register.

While the worker mirrors Bling (stock and order situations) and no store has been switched, any
change made on the screen would be overwritten by the next mirror round or would drift from Bling.
So the screen only reads: every change is refused with the same message, and the page says why.
The worker keeps reading and mirroring as before, since it does not go through these routes.
The writes let through are the two of CONSULTA_WRITES (Produtos 2 › Configuração) and, since
02/12/2026, the product register (PRODUCT_COMMANDS): Bling is still read as before, but a product
is now changed here.

On by itself on the real base while Bling owns it (mirror kept, no store switched). Off in the
homologation (a copy where every store is the ERP's) and in the demo (no mirror). ERP_CONSULTA=1
forces it on, ERP_CONSULTA=0 off.
"""

import os
import sqlite3

ENV = "ERP_CONSULTA"
MESSAGE = (
    "Modo consulta: o Bling manda em estoque e pedidos até a troca. Faça a alteração no Bling."
)
# With the Estoque's bridge cut (estoque_proprio, 03/12/2026) only the orders are still Bling's.
MESSAGE_ORDERS = "Modo consulta: o Bling manda nos pedidos até a troca. Faça a alteração no Bling."
# Posts that only read: a price quote, papers made from what the ERP already has, the tracking
# the store shows and a fresh read of DaVinci's copy of Bling. Labels stay out: downloading one at
# Mercado Livre marks it printed there.
READ_POSTS = (
    "/api/erp-local/price-preview",
    "/api/erp-local/store-sales/tracking",
    # Pedidos 2 (M-175): the list with its filters and its Excel only read what the ERP has.
    "/api/erp-local/store-sales/lista",
    "/api/erp-local/store-sales/excel",
    # M-1063 (17/12/2026): a soma por hora da Valuation do DaVinci, só lida.
    "/api/erp-local/store-sales/por-hora",
    # M-1008 (Prévia 177): the buyer and the address of the sales, read by DaVinci's invoice.
    "/api/erp-local/store-sales/comprador-por-numero",
    "/api/erp-local/reference-refresh",
    # Produtos 2 › Anúncios › Atualizar (M-161 item 6): asks the worker to read DaVinci's copy
    # again; the screen only records the request in the ERP's own base.
    "/api/erp-local/anuncios/releitura",
    # Orders and buyers from UpSeller's export (Temu, Amazon): intake, nothing goes to Bling.
    "/api/erp-local/upseller-import",
    "/api/erp-local/upseller-import/rodada-vazia",
    # Bling's own "Ocorrências", read from its screen and only stored here (bling_occurrences).
    "/api/erp-local/bling-ocorrencias",
    # Produtos 2 › Excel (M-487): the Descrição curta of the rows, only read.
    "/api/erp-local/products/descricoes-curtas",
    # 07/12/2026 (M-624): o que a exclusão de produtos recusaria (estoque e lote aberto da
    # Compras), só lido; o product.delete passa no modo consulta (PRODUCT_COMMANDS), ela também.
    "/api/erp-local/produtos/recusas",
)
READ_PREFIXES = ("/api/erp-local/store-sales/papers/",)
# The only changes accepted while Bling owns the base, by exact path (M-45 and M-47, asked by the
# administrator on 25/11/2026 for Produtos 2 › Configuração › Alterar em massa):
# - the category of the selected products: it is DaVinci's own classification (the Categoria
#   filter of Produtos 2 reads it); Bling keeps its own, no mirror round copies it back, and the
#   manual register load leaves a category chosen here alone (catalog_metadata);
# - the ERP's own sale price of the selected products: it goes to no listing and no store (the
#   listings get the Tabela de Preços), only suggests the price of a manual sale and is the base
#   of the ERP's price lists; Bling's price does not change and the mirror never copies it back.
#   M-490 (05/12/2026): the own price left the product; the route stays and changes nothing.
# Everything else, /api/erp-local/commands included (category.assign, product.price_adjust), is
# still refused.
CONSULTA_WRITES = (
    "/api/erp-local/catalog/bulk-category",
    "/api/erp-local/catalog/bulk-price",
)
# Pedidos › janela da venda › Alterar (08/12/2026, Marco: "precisamos deixar que alterações aqui
# na info do pedido da venda seja permitido também"): the buyer and the delivery address of a
# sale, corrected by a person. It writes only the ERP's own reading of the buyer
# (recipient_capture.correct): nothing goes to Bling, to the store or to UpSeller, and no mirror
# round brings it back. The order itself (items, situation, values) is still Bling's until the
# switch and keeps its own doors (Pedidos 2 › Alterar/Incluir/Mudar situação, through DaVinci).
ORDER_WRITES = ("/api/erp-local/store-sales/comprador",)
# Produtos (02/12/2026, asked by the owner: "em produtos pode desativar o modo leitura do Bling…
# qualquer mudança em produtos realmente altera… a leitura fica do jeito que está"). The product
# register is released for change while Bling is still read. These commands are accepted with
# consulta on. They write only the ERP's own base: nothing goes to Bling, to a store or to a
# listing. What a person changes here in name, cost, situation or kit parts stops following Bling
# for that product (catalog_follow.keep), so the next read does not undo it; everything else is
# read as before (new products, code changes, stock, the other products).
# Still refused, each for its own reason:
# - product.rename (the code): orders and stock still arrive under Bling's code, so it keeps
#   waiting for the first store switched (its own check says so);
# - depots, stock moves, orders, fiscal, finance: Bling still owns them;
# - Bling's compatible API (/bling/v3): it is the door DaVinci will use at the switch.
PRODUCT_COMMANDS = (
    "product.create",
    "product.update",
    "product.delete",
    "product.restore",
    "product.clone",
    "product.batch",
    "product.price_adjust",
    # M-508 (05/12/2026): o Formato de Simples para Composto, pela ficha (só o administrador).
    "product.to_kit",
    "category.save",
    "category.assign",
    "price_list.save",
)
# With the Estoque's bridge cut (estoque_proprio): the code change and the screen's own launches.
OWN_STOCK_COMMANDS = (
    "product.rename",
    "product.retag",
    "product.tag_copy",
    "product.include",  # M-741: Incluir › Novo produto
    "stock.own.post",
    "stock.own.transfer",
)
COMMANDS_PATH = "/api/erp-local/commands"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def _owned_by_bling(db):
    try:
        if db.execute("SELECT 1 FROM homolog_info LIMIT 1").fetchone():
            return False  # the homologation: a copy made to be changed
    except sqlite3.OperationalError:
        pass
    try:
        mirrored = db.execute("SELECT 1 FROM bling_mirror_stock LIMIT 1").fetchone()
    except sqlite3.OperationalError:  # never mirrored: a demo or a new base
        return False
    if not mirrored:
        return False
    try:
        switched = db.execute(
            "SELECT 1 FROM ingest_accounts WHERE authority='own' LIMIT 1"
        ).fetchone()
    except sqlite3.OperationalError:
        switched = None
    return not switched


def active(db):
    flag = os.environ.get(ENV, "").strip()
    if flag in {"0", "1"}:
        return flag == "1"
    return _owned_by_bling(db)


def _own_stock():
    """Estoque sem a ponte do Bling (estoque_proprio, 03/12/2026): its routes and the code change
    are accepted with consulta on. They write only here; orders, fiscal and finance stay refused."""
    from app.erp_local import estoque_proprio

    return estoque_proprio.cut()


def message():
    """What a refused change answers: who still owns what."""
    return MESSAGE_ORDERS if _own_stock() else MESSAGE


def state(db):
    from app.erp_local import estoque_proprio

    flag = os.environ.get(ENV, "").strip()
    own = _own_stock()
    return {
        "active": active(db),
        "reason": "forçado" if flag == "1" else "desligado" if flag == "0" else "automático",
        "message": message(),
        "read_posts": [*READ_POSTS, *READ_PREFIXES],
        "writes": [*CONSULTA_WRITES, *ORDER_WRITES, *(estoque_proprio.ROUTES if own else ())],
        # Regra sem tag (10/12/2026): os comandos desligados não são anunciados.
        "commands": [
            k
            for k in (*PRODUCT_COMMANDS, *(OWN_STOCK_COMMANDS if own else ()))
            if k not in estoque_proprio.COMMANDS_OFF
        ],
        # False: the Estoque screen launches and changes codes here, not in Bling.
        "stock_bridge": not own,
    }


def refuses(method, path):
    """Whether this request is a change (consulta refuses it) rather than a read or one of the
    writes let through by exact path."""
    if method.upper() in SAFE_METHODS or not path.startswith("/api/erp-local/"):
        return False
    if path in CONSULTA_WRITES or path in ORDER_WRITES:
        return False
    if path.startswith("/api/erp-local/estoque/") and _own_stock():
        from app.erp_local import estoque_proprio

        if path in estoque_proprio.ROUTES:
            return False
    if path == COMMANDS_PATH:
        return False  # decided by the command's kind, in the route (refuses_command)
    return path not in READ_POSTS and not path.startswith(READ_PREFIXES)


def refuses_command(kind):
    """Whether this command is still refused while Bling owns the base: all but the product
    register's (PRODUCT_COMMANDS)."""
    if kind in OWN_STOCK_COMMANDS and _own_stock():
        return False
    return kind not in PRODUCT_COMMANDS
