"""Actions on selected products. A batch commits whole or not at all and erases no history.

Removal is reversible: documents and movements keep every reference. A product only
becomes a service when no stock or composition depends on it.
"""

import contextlib
import contextvars
from decimal import Decimal

from app.erp_local import armazem, product_details, product_structures
from app.erp_local.core import ERPError, duplicate_sku, sku_taken, text

SCHEMA = """
CREATE TABLE IF NOT EXISTS product_price_history (
 id INTEGER PRIMARY KEY AUTOINCREMENT, sku TEXT NOT NULL REFERENCES products(sku),
 price_from TEXT, price_to TEXT NOT NULL, operation_key TEXT NOT NULL, actor TEXT NOT NULL,
 created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS product_price_history_sku ON product_price_history(sku,id);
"""
COMMANDS = {
    "product.batch",
    "product.clone",
    "product.delete",
    "product.restore",
    "product.price_adjust",
    "product.structure.replace",
    "product.rename",
    "product.to_kit",
}
BATCH_LIMIT = 1000
# M-508 (05/12/2026): o código com "+" é de kit; o Simples com "+" é recusado ao criar, ao copiar e
# ao trocar o código (core.product.create, _rename). Quem já é Simples com "+" vira Composto pela
# ficha (product.to_kit).
PLUS_SIMPLE = "Código com + só pode ser Composto."


# M-508 (revisão, 05/12/2026): só o POST /produtos formato E da API compatível (bling_compat) cria
# o Composto ainda sem as peças, que chegam na chamada seguinte (PUT /produtos/estruturas), como no
# Bling: ele passa pela trava com parts_pending(). O aviso fica fora do payload: um campo no payload
# deixava qualquer pessoa com Cadastros gravar um Simples com "+" pelo /api/erp-local/commands.
PARTS_PENDING = contextvars.ContextVar("m508_parts_pending", default=False)


@contextlib.contextmanager
def parts_pending():
    """M-508: o product.create de dentro deste bloco aceita o Simples com "+" (formato E)."""
    token = PARTS_PENDING.set(True)
    try:
        yield
    finally:
        PARTS_PENDING.reset(token)


def require_not_plus_simple(sku, kind):
    """M-508: "Código com + só pode ser Composto." para o Simples cujo código tem "+"."""
    if kind == "simple" and "+" in str(sku or ""):
        raise ERPError("plus_simple", PLUS_SIMPLE, 422)


def _selected(erp, db, raw, limit=BATCH_LIMIT):
    if not isinstance(raw, list) or not 1 <= len(raw) <= limit:
        raise ERPError("product_batch", f"Selecione de 1 a {limit} produtos.")
    rows, seen, codes, gerais = [], set(), set(), {}
    for item in raw:
        if not isinstance(item, dict) or set(item) != {"sku", "version"}:
            raise ERPError("product_batch", "Informe produto e versão de cada item.")
        sku = erp.product(db, item["sku"])["sku"]
        # M-1023: o geral de mala, eletro e z (z2845) tem a Situação da ficha e cada armazém
        # (z2845.sp) a dele; juntos na mesma seleção, a alteração ficaria só nos armazéns.
        achado = armazem.local(db, item["sku"]) if armazem.nova(db) else None
        geral = bool(achado) and achado[1] == armazem.GERAL
        if gerais.setdefault(sku, geral) != geral:
            raise ERPError(
                "product_batch", f"Selecione o {sku} e os armazéns dele em vezes separadas."
            )
        if sku in seen:
            if len(armazem.foco(sku)) > 1 and item["sku"] not in codes:
                # Outro armazém do mesmo produto (dg019.sp e dg019.ci): o produto é um só, e a
                # alteração vale para os armazéns marcados.
                codes.add(item["sku"])
                continue
            raise ERPError("product_batch", "Há produtos repetidos na seleção.")
        seen.add(sku)
        codes.add(item["sku"])
        rows.append((sku, item["version"]))
    return rows


def _check_version(current, version):
    if isinstance(version, bool) or version != current["version"]:
        raise ERPError("product_conflict", "O produto mudou. Atualize antes de salvar.", 409)


def _require_no_stock(db, sku, message, *, todos=False):
    """`todos`: em qualquer depósito; senão, com armazém em foco, só nos armazéns endereçados."""
    em_foco = () if todos else armazem.foco(sku)
    for row in db.execute("SELECT depot,physical,reserved FROM balances WHERE sku=?", (sku,)):
        if em_foco and row["depot"] not in em_foco:
            continue
        if Decimal(row["physical"]) or Decimal(row["reserved"]):
            raise ERPError("product_has_stock", f"{message} {sku} ainda tem estoque.", 409)


def _deleted(db, sku):
    return product_details.details(db, sku)["status"] == "deleted"


def _require_unused(db, sku, message, *, skip_deleted=False):
    _, recipes = product_structures.graph(db)
    parents = [parent for parent, parts in recipes.items() if any(p["sku"] == sku for p in parts)]
    em_foco = armazem.foco(sku)
    if em_foco:
        # Só conta o kit que tira a peça de um dos armazéns endereçados (e, na exclusão, que não
        # está excluído lá).
        parents = [p for p in parents if _usa_de(db, p, recipes[p], sku, em_foco, skip_deleted)]
    elif skip_deleted:
        parents = [parent for parent in parents if not _deleted(db, parent)]
    if parents:
        raise ERPError("product_in_structure", f"{message} {sku} compõe {sorted(parents)[0]}.", 409)


def _usa_de(db, kit, parts, peca, armazens, vivos):
    presas = {p.get("depot") for p in parts if p["sku"] == peca}
    do = armazem.do_produto(db, kit)
    for depot in armazens:
        if depot in presas and not (vivos and _deleted(db, kit)):
            return True
        if None in presas and depot in do and not (vivos and do[depot]["status"] == "deleted"):
            return True
    return False


def _peca_excluida(db, kit, part):
    """A peça está excluída no armazém de onde o kit a tira (base sem o armazém no código)."""
    armazens = [part["depot"]] if part.get("depot") else list(armazem.foco(kit))
    if not armazens or not armazem.do_produto(db, part["sku"]):
        return _deleted(db, part["sku"])
    return any(armazem.situacao_em(db, part["sku"], d) in (None, "deleted") for d in armazens)


def _require_parts(erp, db, sku):
    parts = product_structures.details(db, erp.product(db, sku))["components"]
    missing = sorted(part["sku"] for part in parts if _peca_excluida(db, sku, part))
    if missing:
        raise ERPError(
            "product_part_deleted",
            f"Para restaurar, {sku} usa peça excluída: {', '.join(missing)}.",
            409,
        )


def set_type(erp, db, product, raw):
    if raw not in {"product", "service"}:
        raise ERPError("product_type", "Escolha produto ou serviço.")
    target = "service" if raw == "service" else "simple"
    if product["kind"] == target:
        return
    sku = product["sku"]
    _, recipes = product_structures.graph(db)
    if product["kind"] == "kit" or recipes.get(sku):
        raise ERPError("product_type", "Produto com composição não pode virar serviço.", 409)
    if target == "service":
        _require_no_stock(db, sku, "Para virar serviço,", todos=True)
        _require_unused(db, sku, "Para virar serviço,")
    db.execute("UPDATE products SET kind=? WHERE sku=?", (target, sku))


def _structure_replace(erp, db, key, p):
    """Bling creates a composed product first and sets its structure in a second call."""
    if set(p) != {"sku", "version", "components", "virtual", "reason"}:
        raise ERPError("structure_fields", "Informe produto, versão, componentes e motivo.")
    product = erp.product(db, p["sku"])
    sku = product["sku"]
    if p["virtual"] and product["kind"] == "simple" and armazem.do_produto(db, sku):
        raise ERPError("structure_kind", armazem.NAO_ADAPTADO, 409)
    if p["virtual"] and product["kind"] == "simple":
        _require_no_stock(db, sku, "Para virar kit,")
        _require_unused(db, sku, "Para virar kit,")
        db.execute("UPDATE products SET kind='kit' WHERE sku=?", (sku,))
    elif not p["virtual"] and product["kind"] == "kit":
        raise ERPError("structure_kind", "Kit virtual não vira estoque físico por estrutura.", 409)
    product_structures.apply(
        erp,
        db,
        key,
        {
            "sku": sku,
            "version": p["version"],
            "components": p["components"],
            "reason": p["reason"],
        },
    )
    return {"sku": sku, "external_writes": False}


# ---- M-508 (05/12/2026): Estoque › Produtos 2, ficha do produto: o Formato de Simples para
# Composto. Só o administrador (access.ADMIN_COMMANDS: o servidor recusa os outros). As peças vêm do
# código (as partes do "+", Qtde 1; a parte repetida soma) e aparecem na aba Estrutura, editáveis
# como em qualquer kit; o Salvar da ficha manda as da aba. Grava pelo _structure_replace (o mesmo da
# estrutura do Bling), com o motivo abaixo no histórico da estrutura (versão 0, a de antes, e 1). As
# recusas do _structure_replace (saldo, reserva, peça de outro kit) vêm antes, com as frases do
# pedido. Composto não volta a Simples (product.update e set_type não aceitam).
TO_KIT_REASON = "Troca de Formato pela ficha"
TO_KIT_STOCK = (
    "Para virar Composto, o estoque deste produto precisa estar zerado ({onde}). "
    "Lance a Saída antes; se forem kits montados, dê Entrada nas peças."
)
TO_KIT_RESERVED = (
    "Este produto tem {x} reservado em pedido ({onde}). "
    "Para virar Composto, a reserva precisa estar zerada."
)
TO_KIT_PART_OF = "Este produto é peça do kit {kit} e não pode virar Composto."
TO_KIT_MISSING = "A peça {peca} não existe no cadastro."
TO_KIT_KEEP = "A peça {peca} do código precisa ficar na Estrutura."
# A tag da mala e do eletro sem tag no código (product-number.js NUMERO_TAG_PADRAO).
DEFAULT_TAG = ".cd"
# O código sem tag: "(5 sem tag)", como a fatia "Sem tag" do filtro Tags da lista (product-list.js).
NO_TAG = "sem tag"


def _quantity_text(value):
    """Como a tela escreve: 5.000 → "5"; 2.500 → "2,5"; -3 → "-3"."""
    if value == value.to_integral_value():
        return str(int(value))
    return format(value.normalize(), "f").replace(".", ",")


def _tag_of_product(db, product):
    """A tag de envio do produto, como a ficha a mostra (product-number.js numeroLer, com a lista de
    Cadastros guardada no ERP, tags_envio.lidas): a do fim do código, quando todas as peças a têm;
    sem tag em peça nenhuma (nem fim fora do cadastro, como .us), a padrão da mala e do eletro.
    "" = sem tag (a frase diz "sem tag"; M-508 revisão: nunca o nome do depósito, que na produção é
    "Saldo agregado de origem" e não diz nada a quem usa a tela)."""
    import re

    from app.erp_local import categories, tags_envio

    tags = tags_envio.lidas(db)
    pieces = [piece.strip().lower() for piece in product["sku"].split("+")]
    found = [next((t for t in tags if len(p) > len(t) and p.endswith(t)), "") for p in pieces]
    if found[0] and len(set(found)) == 1:
        return found[0]
    if any(found) or any(re.search(r".(\.[a-z]{2})$", p) for p in pieces):
        return ""
    path = categories.document_snapshot(db, product["sku"])["path"]
    name = str(path[-1]["name"]) if path else ""
    if re.match(r"(mala|eletro)", name, re.I) and DEFAULT_TAG in tags:
        return DEFAULT_TAG
    return ""


def _active_part(db, typed):
    """O código da peça como está gravado (sem diferenciar maiúsculas), só se for produto ativo e
    não serviço; None = não existe no cadastro."""
    stored = (
        typed
        if db.execute("SELECT 1 FROM products WHERE sku=?", (typed,)).fetchone()
        else sku_taken(db, typed)
    )
    if not stored:
        return None
    kind = db.execute("SELECT kind FROM products WHERE sku=?", (stored,)).fetchone()[0]
    if kind == "service" or product_details.details(db, stored)["status"] != "active":
        return None
    return stored


def code_parts(sku):
    """As peças lidas do código: as partes do "+", na ordem do código, Qtde 1 cada; a repetida vira
    uma linha só com a Qtde somada ("x1+x1+x2" → x1 2, x2 1). Código sem "+": nenhuma."""
    counted = {}
    if "+" in str(sku or ""):
        for piece in str(sku).split("+"):
            if piece.strip():
                counted[piece.strip()] = counted.get(piece.strip(), 0) + 1
    return counted


def _to_kit_check(erp, db, product):
    """As recusas da troca de Formato, na ordem do pedido, com as frases dele. Devolve as peças
    lidas do código, com o código de cada uma como está gravado."""
    sku = product["sku"]
    if product["kind"] == "kit":
        raise ERPError("product_kind", "O produto já é Composto.", 409)
    if product["kind"] != "simple":
        raise ERPError("product_kind", "Serviço não vira Composto.", 409)
    if product_details.details(db, sku)["status"] == "deleted":
        raise ERPError("product_deleted", "Restaure o produto antes de editar.", 409)
    rows = [
        dict(r)
        for r in db.execute(
            "SELECT depot,physical,reserved FROM balances WHERE sku=? ORDER BY depot", (sku,)
        )
    ]
    held = [r for r in rows if Decimal(r["physical"])]
    if held:
        tag = _tag_of_product(db, product)
        total = sum((Decimal(r["physical"]) for r in held), Decimal(0))
        onde = f"{_quantity_text(total)} em {tag}" if tag else f"{_quantity_text(total)} {NO_TAG}"
        raise ERPError("product_has_stock", TO_KIT_STOCK.format(onde=onde), 409)
    held = [r for r in rows if Decimal(r["reserved"])]
    if held:
        total = sum((Decimal(r["reserved"]) for r in held), Decimal(0))
        onde = _tag_of_product(db, product) or NO_TAG
        raise ERPError(
            "product_has_reserved",
            TO_KIT_RESERVED.format(x=_quantity_text(total), onde=onde),
            409,
        )
    _, recipes = product_structures.graph(db)
    parents = sorted(
        parent for parent, parts in recipes.items() if any(p["sku"] == sku for p in parts)
    )
    if parents:
        raise ERPError("product_in_structure", TO_KIT_PART_OF.format(kit=parents[0]), 409)
    parts = {}
    for typed, quantity in code_parts(sku).items():
        stored = _active_part(db, typed)
        # Nunca um kit com menos peças que o código: a que falta para tudo.
        if not stored:
            raise ERPError("structure_product", TO_KIT_MISSING.format(peca=typed), 409)
        parts[stored] = parts.get(stored, 0) + quantity
    return [{"sku": part, "quantity": str(quantity)} for part, quantity in parts.items()]


def to_kit_plan(erp, sku):
    """GET /products/{sku}/formato-composto: o que a ficha mostra ao escolher Composto — as peças
    lidas do código e a versão da estrutura; com recusa (saldo, reserva, peça de outro kit, peça
    que não existe), só a frase. Só lê."""
    from app.erp_local import armazem

    with erp.connection() as db:
        db.execute("BEGIN")
        if armazem.numero(db, sku)[1]:
            return {"sku": sku, "version": 0, "components": [], "refusal": armazem.NAO_ADAPTADO}
        product = erp.product(db, sku)
        version = product_structures.details(db, product)["version"]
        try:
            components = _to_kit_check(erp, db, product)
        except ERPError as error:
            return {
                "sku": product["sku"],
                "version": version,
                "components": [],
                "refusal": error.message,
            }
        return {
            "sku": product["sku"],
            "version": version,
            "components": components,
            "refusal": None,
        }


def _to_kit(erp, db, key, p):
    from app.erp_local import catalog_follow

    if set(p) != {"sku", "version", "components"}:
        raise ERPError("structure_fields", "Informe produto, versão e peças.")
    product = erp.product(db, p["sku"])
    sku = product["sku"]
    if armazem.do_produto(db, sku):
        raise ERPError("product_to_kit", armazem.NAO_ADAPTADO, 409)
    from_code = _to_kit_check(erp, db, product)
    components = p["components"]
    if not isinstance(components, list) or not components:
        raise ERPError("structure_items", "O produto composto precisa de pelo menos uma peça.")
    sent = {item.get("sku") for item in components if isinstance(item, dict)}
    for part in from_code:
        if part["sku"] not in sent:
            raise ERPError("structure_items", TO_KIT_KEEP.format(peca=part["sku"]), 409)
    result = _structure_replace(
        erp,
        db,
        key,
        {
            "sku": sku,
            "version": p["version"],
            "components": components,
            "virtual": True,
            "reason": TO_KIT_REASON,
        },
    )
    # Uma pessoa escolheu as peças aqui: a leitura do Bling não as troca (como no product.update).
    catalog_follow.keep(erp, db, sku, "structure")
    return {**result, "kind": "kit"}


def _batch(erp, db, key, p):
    # M-488: "incluir tags" (details.tags) left with the field; an old call's add_tags is ignored.
    if set(p) - {"items", "status", "add_tags"} or not {"status", "add_tags"} & set(p):
        raise ERPError("product_batch", "Escolha a alteração dos produtos selecionados.")
    results = []
    for sku, version in _selected(erp, db, p.get("items")):
        if "status" in p:
            data = {"status": p["status"]}
            results.append(
                product_details.apply(erp, db, key, {"sku": sku, "version": version, "data": data})
            )
    return {"updated": len(results), "external_writes": False}


def price_history(db, sku):
    """Who changed the ERP's own sale price, when, and from what to what (M-47), up to M-490: the
    record stays as it was; nothing writes here any more (the own price left the product)."""
    return [
        dict(r)
        for r in db.execute(
            "SELECT price_from,price_to,actor,operation_key,created_at "
            "FROM product_price_history WHERE sku=? ORDER BY id DESC",
            (sku,),
        )
    ]


def _price_adjust(erp, db, key, p):
    """M-490 (05/12/2026): the product has no own price any more. Novo preço, Acrescer and
    Descontar are accepted and ignored in silence (never refused, nothing written): no change."""
    return {"changes": [], "published": False, "external_writes": False}


def bulk_price(erp, body, actor=None):
    """Produtos 2 › Configuração (M-47), the Preço line. M-490 (05/12/2026): the product has no
    own price any more, so the price that comes is ignored in silence: nothing is written, never
    refused because of it, and the answer says that no product changed. The line stays on the
    screen (product-list.js); Categoria and Tag go by their own routes, as before."""
    if not isinstance(body, dict):
        raise ERPError("bulk_price_fields", "Informe os produtos, a ação e o valor.")
    return {
        "changed": 0,
        "changes": [],
        "message": "Nada foi alterado: o produto não tem mais preço próprio.",
        "replayed": False,
    }


def _remove(erp, db, key, p, *, restore):
    if set(p) != {"items"}:
        raise ERPError("product_batch", "Selecione os produtos.")
    selected = _selected(erp, db, p["items"])
    if not restore:
        # 07/12/2026 (M-624): produto com quantidade em lote aberto da Compras não é excluído, e
        # sem a cópia dos lotes em dia nada é (lotes_abertos, a mesma função da rota de recusas).
        # Antes de gravar qualquer coisa: tudo ou nada.
        from app.erp_local import lotes_abertos

        lotes_abertos.recusar_exclusao(
            db, [code for sku, _ in selected for code in armazem.codigos_em_foco(sku)]
        )
    for sku, version in selected:
        current = product_details.details(db, sku)
        _check_version(current, version)
        armazem.exigir_foco(db, sku)
        if restore:
            if current["status"] != "deleted":
                raise ERPError("product_not_deleted", "O produto não está excluído: " + sku, 409)
        else:
            if current["status"] == "deleted":
                raise ERPError("product_deleted", "O produto já está excluído: " + sku, 409)
            _require_no_stock(db, sku, "Para excluir,")
        data = {k: v for k, v in current.items() if k != "version"}
        # A restored product stays out of new sales until someone activates it again.
        data["status"] = "inactive" if restore else "deleted"
        product_details.store(erp, db, key, sku, current, data)
        # Decided here by a person: Bling's situation no longer rewrites it (catalog_follow.keep).
        from app.erp_local import catalog_follow

        catalog_follow.keep(erp, db, sku, "status")
    # M-461: only after the whole selection, so a kit and its parts go (or come back) together in
    # any order. A deleted kit holds no part; it comes back only with every part here.
    for sku, _ in selected:
        if restore:
            _require_parts(erp, db, sku)
        else:
            _require_unused(db, sku, "Para excluir,", skip_deleted=True)
    return {"count": len(p["items"]), "external_writes": False}


def _clone(erp, db, key, p, components=None):
    """`components` (estoque_proprio, a kit copied under another tag): the new kit's parts, in
    place of the source's."""
    from app.erp_local import categories, product_suppliers, product_tax

    if set(p) != {"sku", "new_sku", "name"}:
        raise ERPError("product_clone", "Informe produto de origem, novo SKU e nome.")
    source = erp.product(db, p["sku"])
    sku = source["sku"]
    # M-490: only the cost goes to the clone (the own price left the product).
    pricing = db.execute("SELECT cost_price FROM product_pricing WHERE sku=?", (sku,)).fetchone()
    structure = product_structures.details(db, source)
    new_sku = text(p["new_sku"], "novo SKU")
    created = {
        # M-130: o código como veio, para a trava do product.create dizer "SKU já cadastrado: X."
        # também quando só muda o espaço nas pontas; ele grava sem os espaços, como sempre.
        "sku": p["new_sku"],
        "name": text(p["name"], "nome"),
        "kind": source["kind"],
        "cost_price": (pricing["cost_price"] if pricing else None) or "0",
    }
    original = product_details.details(db, sku)
    # Codes identify one item; a clone must not make the barcode reader ambiguous.
    data = {k: v for k, v in original.items() if k not in {"version", "status", "gtin", "gtin_tax"}}
    if source["kind"] == "kit":
        created["components"] = components or structure["components"]
        # M-660 (08/12/2026): a ficha do kit copiado vai no próprio product.create, que grava a
        # estrutura sem recalcular o kit e o calcula nessa gravação da ficha (uma versão só, sem
        # "O produto mudou"). As 4 medidas copiadas são ignoradas: o kit novo nasce calculado.
        created.update(data, status="active")
    # Base sem o armazém no código: copiar para um código cujo número já existe (dg019.dv, de
    # dg019.sp) só abre o produto no outro armazém; o cadastro é o mesmo.
    mesmo = armazem.nova(db) and (
        (lido := armazem.ler(new_sku, armazem.armazens(db)))[1]
        and sku_taken(db, lido[0]) is not None
    )
    erp.apply(db, key, "product.create", created)
    if mesmo:
        return {"sku": new_sku, "source": sku, "external_writes": False}
    if source["kind"] != "kit" and structure["components"]:
        product_structures.apply(
            erp,
            db,
            key,
            {
                "sku": new_sku,
                "version": 0,
                "components": structure["components"],
                "reason": "Clonado de " + sku,
            },
        )
    if source["kind"] != "kit":
        product_details.apply(
            erp, db, key, {"sku": new_sku, "version": 0, "data": {**data, "status": "active"}}
        )
    tax = product_tax.details(db, sku)
    if tax["version"]:
        product_tax.apply(
            erp,
            db,
            key,
            {"sku": new_sku, "version": 0, "data": tax["data"], "reason": "Clonado de " + sku},
        )
    suppliers = product_suppliers.details(db, sku)
    if suppliers["rows"]:
        rows = [
            {
                field: row[field]
                for field in [
                    "contact_id",
                    "description",
                    "code",
                    "purchase_price",
                    "cost_price",
                    "warranty_months",
                    "is_default",
                ]
            }
            for row in suppliers["rows"]
        ]
        product_suppliers.apply(
            erp,
            db,
            key,
            {"sku": new_sku, "version": 0, "rows": rows, "reason": "Clonado de " + sku},
        )
    # M-491 (05/12/2026): no images go to the clone (the product has none in the ERP).
    category = categories.document_snapshot(db, sku)
    if category["id"]:
        categories.apply(
            erp,
            db,
            "category.assign",
            {"items": [{"sku": new_sku, "version": 0, "category_id": category["id"]}]},
            key,
        )
    return {"sku": new_sku, "source": sku, "external_writes": False}


clone = _clone


# Regra sem tag de armazém (10/12/2026): trocar o código não põe nem troca a tag de armazém
# (m100 → m100.sa, dg055.ci → dg055.sp era a M-46 de um em um). Tirar a tag (dg054.ci → dg054,
# o que a conversão vai precisar) e trocar o número mantendo a tag continuam.
RENAME_TAG = (
    "Trocar o código não põe nem troca a tag de armazém (regra sem tag de armazém, 10/12/2026)."
)


def _code_tags(tags, sku):
    """As tags de armazém (da lista de Cadastros › Tag de envio) no fim das peças do código."""
    found = set()
    for piece in str(sku or "").lower().split("+"):
        piece = piece.strip()
        tag = next((t for t in tags if t and len(piece) > len(t) and piece.endswith(t)), None)
        if tag:
            found.add(tag)
    return found


def _rename(erp, db, p):
    """The ERP's own code change, as Bling allows: same product, same number for DaVinci, which
    hears it as Bling's produto.alteracao (bling_compat.capture_events). While Bling still owns
    the catalog the change is made there and the ERP follows it (catalog_follow), so here it waits
    for the first store switched to the ERP."""
    import re

    from app.erp_local import bling_mirror, catalog_follow

    if set(p) != {"from", "to"}:
        raise ERPError("product_rename", "Informe o código atual e o novo.")
    if not bling_mirror.stock_stopped(db):
        raise ERPError(
            "product_rename_bling",
            "O cadastro ainda segue o Bling: troque o código no Bling e o ERP acompanha.",
            409,
        )
    current = erp.product(db, text(p["from"], "código atual"))
    old = current["sku"]
    if armazem.do_produto(db, old):
        raise ERPError("product_rename", armazem.NAO_ADAPTADO, 409)
    new = text(p["to"], "código novo")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+\-]{0,99}", new):
        raise ERPError("invalid_sku", "SKU contém caracteres não permitidos.")
    # M-508: o Simples não fica com "+" no código (o que já tem vira Composto pela ficha antes).
    require_not_plus_simple(new, current["kind"])
    if new == old:
        raise ERPError("product_rename", "O código novo é igual ao atual.")
    # M-130: repetido também sem olhar maiúsculas nem espaços nas pontas; o próprio produto não
    # conta (trocar só as maiúsculas do próprio código pode).
    taken = sku_taken(db, new, exclude=old)
    if taken is not None:
        raise duplicate_sku(p["to"], taken)
    from app.erp_local import tags_envio

    tags = tags_envio.lidas(db)
    if not _code_tags(tags, new) <= _code_tags(tags, old):
        raise ERPError("product_rename_tag", RENAME_TAG, 409)
    return catalog_follow.move_code(db, old, new)


def apply(erp, db, key, kind, p):
    if not isinstance(p, dict):
        raise ERPError("product_batch", "Dados da operação não reconhecidos.")
    if kind == "product.rename":
        return _rename(erp, db, p)
    if kind == "product.batch":
        return _batch(erp, db, key, p)
    if kind == "product.price_adjust":
        return _price_adjust(erp, db, key, p)
    if kind == "product.clone":
        return _clone(erp, db, key, p)
    if kind == "product.structure.replace":
        return _structure_replace(erp, db, key, p)
    if kind == "product.to_kit":
        return _to_kit(erp, db, key, p)
    return _remove(erp, db, key, p, restore=kind == "product.restore")
