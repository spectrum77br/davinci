"""Own editable catalogue fields and unambiguous barcode resolution.

GTIN checks format/check digit, not registration with GS1. No remote lookup.
Catalogue cost is distinct from the cost valuation of physical stock.
"""

import json
import logging
import re
from decimal import ROUND_HALF_UP, Decimal

from stdnum import ean

from app.erp_local import rich_text
from app.erp_local.core import ERPError, dumps, number, text

# M-660 (08/12/2026): as 4 medidas reais que o kit (Composto) tira das peças finais.
MEDIDAS = ("length_cm", "width_cm", "height_cm", "gross_weight_kg")
log = logging.getLogger("erp.kit_medidas")
SEM_CALCULO = "kit_medidas_sem_calculo kit=%s peca=%s campo=%s"

SCHEMA = """
CREATE TABLE IF NOT EXISTS product_details (
 sku TEXT PRIMARY KEY REFERENCES products(sku), version INTEGER NOT NULL,
 data TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS product_details_history (
 sku TEXT NOT NULL REFERENCES products(sku), version INTEGER NOT NULL, data TEXT NOT NULL,
 operation_key TEXT NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY(sku,version));
"""
COMMANDS = {"product.update"}
DETAIL_FIELDS = {
    "unit",
    "gtin",
    "gtin_tax",
    "status",
    "height_cm",
    "width_cm",
    "length_cm",
    "gross_weight_kg",
    "short_description_html",
}
# M-488 (05/12/2026, the owner: "não fazem parte do projeto"): the 23 fields the Produtos 2 sheet
# does not show left the product. Arriving from an old screen, Clonar, the Bling translator or a
# load, they are ignored in silence: nothing is stored and no "Campos do produto não reconhecidos".
# Never returned by `details`; what was already stored is cleaned by limpar_campos_m488.
REMOVED_FIELDS = frozenset(
    {
        "brand",
        "description",
        "complementary_html",
        "notes",
        "free_shipping",
        "expiry_date",
        "department",
        "location",
        "crossdocking",
        "external_link",
        "video_url",
        "dun",
        "tags",
        "weight_kg",
        "voltage",
        "condition",
        "production",
        "volumes",
        "items_per_box",
        "dimension_unit",
        "net_weight_kg",
        "stock_min",
        "stock_max",
    }
)
# M-355 (03/12/2026): the fields one save may write in every code of the product's number, by the
# command's own names (Nome, Situação, Custo, the Real measures and Descrição curta).
TODAS_AS_TAGS = {
    "name",
    "status",
    "cost_price",
    "length_cm",
    "width_cm",
    "height_cm",
    "gross_weight_kg",
    "short_description_html",
}


def empty(status="active"):
    """Unknown stays empty: older rows never gain a default the owner did not choose."""
    return {
        "unit": "",
        "gtin": "",
        "gtin_tax": "",
        "status": status,
        "height_cm": None,
        "width_cm": None,
        "length_cm": None,
        "gross_weight_kg": None,
        "short_description_html": "",
    }


def gtin(raw):
    if raw in (None, ""):
        return ""
    value = text(raw, "GTIN", 40).upper()
    if value == "SEM GTIN":
        return value
    value = re.sub(r"[\s-]", "", value)
    if not value.isascii() or not value.isdigit() or not ean.is_valid(value):
        raise ERPError("product_gtin", "GTIN inválido. Confira o tamanho e o dígito verificador.")
    return value


def details(db, sku):
    from app.erp_local import armazem

    row = db.execute("SELECT version,data FROM product_details WHERE sku=?", (sku,)).fetchone()
    if row:
        stored = json.loads(row["data"])
        data = {**empty(), **{k: v for k, v in stored.items() if k not in REMOVED_FIELDS}}
        # Produto com armazéns (base sem o armazém no código): a Situação mora em cada armazém;
        # a da ficha não vale (armazem.situacao).
        situacao = armazem.situacao(db, sku)
        if situacao:
            data["status"] = situacao
        return {"version": row["version"], **data}
    # O código com a tag que veio de fora (base sem o armazém no código): a ficha é a do número e
    # a Situação, a daquele armazém.
    numero, depot = armazem.numero(db, sku)
    if depot:
        return {**details(db, numero), "status": armazem.do_produto(db, numero)[depot]["status"]}
    origin = db.execute("SELECT data FROM catalog_origin WHERE sku=?", (sku,)).fetchone()
    source_active = not origin or json.loads(origin[0]).get("sellable", True)
    return {"version": 0, **empty("active" if source_active else "inactive")}


SHORT_DESCRIPTIONS_MAX = 20000
TABLE_CELL_END = re.compile(r"</t[dh]\s*>", re.I)


def short_descriptions(db, body):
    """Produtos 2 › Excel (M-487): the Descrição curta of many codes in one read, as plain text,
    only for the codes asked ({"skus": [...]}) that have one. The light product of the page's
    state does not carry it; this is read only when the sheet is built."""
    skus = (body or {}).get("skus")
    if (
        not isinstance(skus, list)
        or len(skus) > SHORT_DESCRIPTIONS_MAX
        or not all(isinstance(s, str) and 0 < len(s) <= 120 for s in skus)
    ):
        raise ERPError("invalid_skus", "Lista de códigos inválida.")
    out = {}
    for sku, html in db.execute(
        "SELECT sku,json_extract(data,'$.short_description_html') FROM product_details "
        "WHERE sku IN (SELECT value FROM json_each(?))",
        (json.dumps(sorted(set(skus))),),
    ):
        # As células de uma tabela não grudam: um espaço depois de cada uma (some no fim da linha).
        plain = (
            "\n".join(
                line.rstrip()
                for line in rich_text.plain_text(TABLE_CELL_END.sub(r"\g<0> ", html)).split("\n")
            ).strip()
            if isinstance(html, str)
            else ""
        )
        if plain:
            out[sku] = plain
    return {"descricoes": out}


def history(db, sku):
    # M-488: the removed fields stay in the stored versions (the record), but are not shown.
    rows = [
        {
            **dict(r),
            "data": {k: v for k, v in json.loads(r["data"]).items() if k not in REMOVED_FIELDS},
        }
        for r in db.execute(
            "SELECT version,data,created_at FROM product_details_history "
            "WHERE sku=? ORDER BY version DESC LIMIT 21",
            (sku,),
        )
    ]
    for index, row in enumerate(rows):
        older = rows[index + 1]["data"] if index + 1 < len(rows) else None
        row["changed"] = (
            sorted(k for k in set(row["data"]) | set(older) if row["data"].get(k) != older.get(k))
            if older is not None
            else None
        )
    return rows[:20]


def normalize(raw):
    # M-490: "price" (the product's own price, which left the product) is accepted and ignored.
    allowed = DETAIL_FIELDS | REMOVED_FIELDS | {"name", "price", "cost_price"}
    if not isinstance(raw, dict) or set(raw) - allowed:
        raise ERPError("product_fields", "Campos do produto não reconhecidos.")
    data = {"unit": text(raw["unit"], "unidade", 6).upper() if raw.get("unit") else ""}
    data.update(gtin=gtin(raw.get("gtin")), gtin_tax=gtin(raw.get("gtin_tax")))
    data["status"] = raw.get("status", "active")
    if data["status"] not in {"active", "inactive"}:
        raise ERPError("product_status", "Escolha produto ativo ou inativo.")
    for key in ["gross_weight_kg", "height_cm", "width_cm", "length_cm"]:
        data[key] = _medida(raw.get(key))
    data["short_description_html"] = rich_text.clean(
        raw.get("short_description_html"), "descrição curta"
    )
    return data


def _medida(value):
    """Uma medida real como a ficha grava (texto com 3 casas); vazio fica None."""
    return str(number(value, zero=True)) if value not in (None, "") else None


def _positivo(value):
    """M-660: o valor gravado da peça, só se for número maior que zero (vazio e zero: falta)."""
    if value in (None, ""):
        return None
    try:
        n = Decimal(str(value))
    except ArithmeticError:
        return None
    return n if n.is_finite() and n > 0 else None


def _pecas_finais(db, sku):
    """M-660: as peças finais do kit com a quantidade multiplicada — a lista aberta gravada em
    products.components; um subkit que ainda esteja nela é aberto até as peças."""
    pecas = {}

    def abrir(codigo, quantidade, caminho):
        row = db.execute("SELECT kind,components FROM products WHERE sku=?", (codigo,)).fetchone()
        if row is None or codigo in caminho or len(caminho) >= 20:
            raise LookupError(codigo)
        if row["kind"] != "kit":
            pecas[codigo] = pecas.get(codigo, Decimal(0)) + quantidade
            return
        for parte in json.loads(row["components"] or "[]"):
            abrir(parte["sku"], quantidade * Decimal(str(parte["quantity"])), (*caminho, codigo))

    row = db.execute("SELECT components FROM products WHERE sku=?", (sku,)).fetchone()
    for parte in json.loads((row["components"] if row else None) or "[]"):
        abrir(parte["sku"], Decimal(str(parte["quantity"])), (sku,))
    return pecas


def medidas_do_kit(db, sku):
    """M-660 (08/12/2026, regra do dono): as 4 medidas reais do kit pelas peças finais.
    Comprimento, largura e altura = os da peça de MAIOR volume (C × L × A), cada um no mesmo campo;
    empate: a primeira na ordem dos códigos. Peso bruto = soma de peso × quantidade, 3 casas.
    Devolve None (e um aviso no registro com kit, peça e campo) quando não dá para calcular: kit sem
    peça, peça excluída, ou peça sem um dos 4 valores (vazio ou zero)."""
    try:
        pecas = _pecas_finais(db, sku)
    except (LookupError, ValueError, ArithmeticError, TypeError) as erro:
        log.warning(SEM_CALCULO, sku, erro, "estrutura")
        return None
    if not pecas:
        log.warning(SEM_CALCULO, sku, "-", "pecas")
        return None
    maior, maior_volume, peso = None, None, Decimal(0)
    for peca in sorted(pecas):
        ficha = details(db, peca)
        if ficha["status"] == "deleted":
            log.warning(SEM_CALCULO, sku, peca, "status")
            return None
        valores = {}
        for campo in MEDIDAS:
            valores[campo] = _positivo(ficha.get(campo))
            if valores[campo] is None:
                log.warning(SEM_CALCULO, sku, peca, campo)
                return None
        volume = valores["length_cm"] * valores["width_cm"] * valores["height_cm"]
        if maior_volume is None or volume > maior_volume:
            maior, maior_volume = valores, volume
        peso += valores["gross_weight_kg"] * pecas[peca]
    try:
        peso = peso.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
        return {
            "length_cm": _medida(maior["length_cm"]),
            "width_cm": _medida(maior["width_cm"]),
            "height_cm": _medida(maior["height_cm"]),
            "gross_weight_kg": _medida(peso),
        }
    except (ERPError, ArithmeticError):
        log.warning(SEM_CALCULO, sku, "-", "valor fora do limite")
        return None


def recalcular_kit(erp, db, key, sku):
    """M-660: grava no kit as 4 medidas calculadas, relendo a versão atual da ficha. Só grava
    versão nova se algum dos 4 valores mudou; o resto da ficha fica como está."""
    novas = medidas_do_kit(db, sku)
    if novas is None:
        return False
    current = details(db, sku)
    if all(current[campo] == novas[campo] for campo in MEDIDAS):
        return False
    data = {k: v for k, v in current.items() if k != "version"}
    store(erp, db, key, sku, current, {**data, **novas})
    return True


def recalcular_kits_da_peca(erp, db, key, peca):
    """M-660: a peça mudou uma das 4 medidas: recalcula, na mesma transação, todos os kits não
    excluídos (ativos e inativos) que a têm entre as peças finais."""
    kits, novos = set(), {peca}
    while novos:
        achados = {
            r[0]
            for r in db.execute(
                "SELECT DISTINCT p.sku FROM products p, json_each(p.components) c "
                "WHERE p.kind='kit' AND json_extract(c.value,'$.sku') IN "
                "(SELECT value FROM json_each(?))",
                (json.dumps(sorted(novos)),),
            )
        }
        novos = achados - kits
        kits |= novos
    for kit in sorted(kits):
        if details(db, kit)["status"] == "deleted":
            continue
        recalcular_kit(erp, db, key, kit)


def store(erp, db, key, sku, current, data, *, keep_removed=True):
    # M-488: a row not cleaned yet keeps the removed fields it has, as they are (never shown, never
    # changed by a save, a batch or the Bling robot): only limpar_campos_m488 takes them, with its
    # copy and leaving out its exceptions. `keep_removed=False`: a sheet reset to empty.
    row = db.execute("SELECT data FROM product_details WHERE sku=?", (sku,)).fetchone()
    kept = {k: v for k, v in json.loads(row[0]).items() if k in REMOVED_FIELDS} if row else {}
    if keep_removed:
        data = {**data, **kept}
    from app.erp_local import armazem

    status = data.get("status")
    ficha, previous = data, {**{k: v for k, v in current.items() if k != "version"}, **kept}
    if armazem.foco(sku) and armazem.do_produto(db, sku) and armazem.fica_no_geral(db, sku):
        # M-1023: o comando no armazém (z2845.sp) de quem mora no geral muda a Situação daquele
        # armazém; a da ficha é a do geral (o z2845) e fica como estava.
        with armazem.comando():
            do_geral = details(db, sku)["status"]
        ficha, previous = {**data, "status": do_geral}, {**previous, "status": do_geral}
    db.execute(
        "INSERT INTO product_details VALUES (?,?,?,?) ON CONFLICT(sku) DO UPDATE SET "
        "version=excluded.version,data=excluded.data,updated_at=excluded.updated_at",
        (sku, current["version"] + 1, dumps(ficha), erp.now()),
    )
    if current["version"]:
        db.execute(
            "INSERT OR IGNORE INTO product_details_history VALUES (?,?,?,?,?)",
            (sku, current["version"], dumps(previous), "anterior", erp.now()),
        )
    db.execute(
        "INSERT INTO product_details_history VALUES (?,?,?,?,?)",
        (sku, current["version"] + 1, dumps(ficha), key, erp.now()),
    )
    armazem.gravar_situacao(db, sku, status)


def _todas_as_tags(erp, db, key, sku, raw, fields):
    """M-355 (03/12/2026): the changed fields of a save also in the other codes of the product's
    number (dg054.ci → dg054.sp), in the same transaction, each with its own version and effects.
    A field that did not come in `raw` changes nobody. Returns every code this save changed."""
    from app.erp_local import tags_envio

    if not isinstance(fields, list) or any(
        not isinstance(f, str) or f not in TODAS_AS_TAGS for f in fields
    ):
        raise ERPError("product_fields", "Campos do produto não reconhecidos.")
    data, codes = {f: raw[f] for f in fields if f in raw}, [sku]
    from app.erp_local import armazem

    do = armazem.do_produto(db, sku)
    if do:
        # Base sem o armazém no código: o cadastro já é um só; só a Situação é de cada armazém, e
        # vai para os outros que não estão excluídos (como outros_codigos).
        if "status" in data:
            # M-1023: sem foco, quem mora no geral não tem Situação de armazém: vale a da ficha.
            gravada = armazem.situacao(db, sku) or details(db, sku)["status"]
            db.execute(
                f"UPDATE {armazem.TABELA} SET status=? WHERE sku=? AND status<>'deleted'",  # noqa: S608
                (gravada, sku),
            )
        em_foco = armazem.foco(sku)
        return sorted(
            armazem.codigo_de(sku, d)
            for d, v in do.items()
            if v["status"] != "deleted" or d in em_foco
        )
    for code in tags_envio.outros_codigos(db, sku):
        version = details(db, code)["version"]
        try:
            changed = apply(
                erp, db, key, {"sku": code, "version": version, "data": data}, _other_tag=True
            )
        except ERPError as error:
            raise tags_envio.recusa_de(code, error) from None
        if changed:
            codes.append(code)
    return sorted(codes)


def apply(erp, db, key, p, *, _other_tag=False):
    from app.erp_local.channels import capture_stock_changes

    if (
        not isinstance(p, dict)
        or not {"sku", "version", "data"} <= set(p)
        or set(p)
        - {
            "sku",
            "version",
            "data",
            "structure",
            "suppliers",
            "tax",
            "images",
            "category",
            "type",
            "todas_as_tags",
        }
    ):
        raise ERPError("product_fields", "Informe produto, versão e dados do cadastro.")
    product = erp.product(db, p["sku"])
    current = details(db, product["sku"])
    if isinstance(p["version"], bool) or p["version"] != current["version"]:
        raise ERPError("product_conflict", "O produto mudou. Atualize antes de salvar.", 409)
    if current["status"] == "deleted":
        raise ERPError("product_deleted", "Restaure o produto antes de editar.", 409)
    raw = p["data"]
    if not isinstance(raw, dict):
        raise ERPError("product_fields", "Dados do produto não reconhecidos.")
    from app.erp_local import armazem

    if raw.get("status", current["status"]) != current["status"]:
        armazem.exigir_foco(db, product["sku"])
    merged = {**{field: current[field] for field in DETAIL_FIELDS}, **raw}
    kit = product["kind"] == "kit"
    if kit:
        # M-660: as 4 medidas que chegam para um kit são ignoradas (o cálculo vem abaixo).
        merged.update({campo: current[campo] for campo in MEDIDAS})
    data = normalize(merged)
    name = product["name"]
    if not _other_tag or "name" in raw:
        name = text(raw.get("name", name), "nome")
    # M-490 (05/12/2026): the product has no own price any more. A "price" that still comes (an old
    # sheet, Novo, Clonar, the translator's PATCH) is ignored in silence and never refused; the one
    # stored stays as it is until limpar_preco_m490 (no save takes it out). Only the cost is kept.
    row = db.execute(
        "SELECT cost_price FROM product_pricing WHERE sku=?", (product["sku"],)
    ).fetchone()
    cost_before = row[0] if row else None
    cost = (
        str(number(raw["cost_price"], unit=True, zero=True))
        if raw.get("cost_price") not in (None, "")
        else cost_before
    )
    # What a person changes here stops following Bling for this product (catalog_follow.keep).
    from app.erp_local import catalog_follow

    own = []
    if name != product["name"]:
        own.append("name")
    if catalog_follow._decimal(cost) != catalog_follow._decimal(cost_before):
        own.append("cost")
    if current["status"] != data["status"]:
        own.append("status")
    if "structure" in p:
        from app.erp_local import product_structures

        parts_before = product_structures.details(db, product)["components"]
        raw_structure = p["structure"]
        if not isinstance(raw_structure, dict) or set(raw_structure) != {
            "version",
            "components",
            "reason",
        }:
            raise ERPError("structure_fields", "Informe versão, componentes e motivo da estrutura.")
        # M-660: o próprio kit sai calculado nesta gravação da ficha (uma versão só).
        product_structures.apply(
            erp,
            db,
            key,
            {**raw_structure, "sku": product["sku"]},
            recalcular_proprio=False,
        )
        parts_after = product_structures.details(db, erp.product(db, product["sku"]))["components"]
        if parts_after != parts_before:
            own.append("structure")
    if kit:
        # M-660 (08/12/2026): as 4 medidas reais do kit vêm sempre das peças (já com a estrutura
        # gravada acima); as que chegaram são ignoradas. Sem cálculo, ficam as gravadas.
        novas = medidas_do_kit(db, product["sku"])
        data.update(novas or {campo: current[campo] for campo in MEDIDAS})
    compared = {f for f in raw if f in DETAIL_FIELDS} | (set(MEDIDAS) if kit else set())
    if _other_tag and not own and all(data[f] == current[f] for f in compared):
        return None  # M-355: it already has what was saved: no version without a change
    if own:
        catalog_follow.keep(erp, db, product["sku"], *own)
    if "suppliers" in p:
        from app.erp_local import product_suppliers

        raw_suppliers = p["suppliers"]
        if not isinstance(raw_suppliers, dict) or set(raw_suppliers) != {
            "version",
            "rows",
            "reason",
        }:
            raise ERPError("supplier_fields", "Informe versão, fornecedores e motivo.")
        product_suppliers.apply(erp, db, key, {"sku": product["sku"], **raw_suppliers})
    if "tax" in p:
        from app.erp_local import product_tax

        raw_tax = p["tax"]
        if not isinstance(raw_tax, dict) or set(raw_tax) != {"version", "data", "reason"}:
            raise ERPError("product_tax_fields", "Informe versão, dados fiscais e motivo.")
        product_tax.apply(erp, db, key, {"sku": product["sku"], **raw_tax})
    # M-491 (05/12/2026): the product has no images in the ERP (the photos that count are
    # DaVinci's). "images" that still comes (an old screen, a robot) is ignored in silence, whatever
    # its shape, never refused; what is stored stays until limpar_imagens_m491.
    if "type" in p:
        from app.erp_local import product_actions

        product_actions.set_type(erp, db, product, p["type"])
    if "category" in p:
        from app.erp_local import categories

        raw_category = p["category"]
        if not isinstance(raw_category, dict) or set(raw_category) != {"version", "category_id"}:
            raise ERPError("category_fields", "Informe categoria e versão do vínculo.")
        categories.apply(
            erp, db, "category.assign", {"items": [{"sku": product["sku"], **raw_category}]}, key
        )
    db.execute("UPDATE products SET name=? WHERE sku=?", (name, product["sku"]))
    db.execute(
        "INSERT INTO product_pricing(sku,price,cost_price) VALUES (?,NULL,?) ON CONFLICT(sku) "
        "DO UPDATE SET cost_price=excluded.cost_price",
        (product["sku"], cost),
    )
    from app.erp_local import price_table

    actor = db.execute("SELECT actor FROM events WHERE operation_key=?", (key,)).fetchone()
    price_table.record_cost_change(
        erp, db, key, product["sku"], cost_before, cost, actor[0] if actor else "ERP"
    )
    store(erp, db, key, product["sku"], current, data)
    if not kit and any(data[campo] != current[campo] for campo in MEDIDAS):
        # M-660: a peça mudou uma das 4 medidas: os kits dela são recalculados com os valores novos.
        recalcular_kits_da_peca(erp, db, key, product["sku"])
    if current["status"] != data["status"]:
        capture_stock_changes(erp, db, key, changed_skus={product["sku"]})
    result = {"sku": product["sku"], "version": current["version"] + 1, "external_writes": False}
    if p.get("todas_as_tags"):
        result["codigos"] = _todas_as_tags(erp, db, key, product["sku"], raw, p["todas_as_tags"])
    return result


def resolve_reading(db, identifier, *, identifier_type="auto", allowed=None):
    """Return the product a read stands for, by SKU, GTIN or tax GTIN: always one unit (M-488: the
    box code, DUN, left the product)."""
    value = text(identifier, "SKU ou GTIN")
    if identifier_type not in {"auto", "sku"}:
        raise ERPError("product_identifier", "Tipo de leitura não reconhecido.")
    candidates = {
        r[0]: Decimal(1) for r in db.execute("SELECT sku FROM products WHERE sku=?", (value,))
    }
    if identifier_type == "auto" and value.isascii() and value.isdigit():
        for row in db.execute("SELECT sku,data FROM product_details"):
            data = json.loads(row["data"])
            if value in {data["gtin"], data["gtin_tax"]}:
                candidates[row["sku"]] = Decimal(1)
    if allowed is not None:
        candidates = {sku: units for sku, units in candidates.items() if sku in set(allowed)}
    if len(candidates) > 1:
        raise ERPError(
            "product_identifier_ambiguous",
            "Código corresponde a mais de um produto. Selecione leitura por SKU.",
            409,
        )
    if not candidates:
        raise ERPError("product_not_found", "SKU ou GTIN não encontrado no cadastro próprio.", 404)
    return next(iter(candidates.items()))


def document_snapshot(erp, db, sku, *, compose_title=True, previous=None):
    from app.erp_local import product_structures, product_tax
    from app.erp_local.categories import document_snapshot as category_snapshot

    product, extra = erp.product(db, sku), details(db, sku)
    title = {}
    if previous and "name" in previous:
        # Editar o pedido/orçamento não reescreve o texto já entregue ao cliente.
        title = {k: previous[k] for k in ("name", "document_title") if k in previous}
    elif compose_title:
        from app.erp_local import product_title, product_title_metadata

        metadata = product_title_metadata.copia(db, sku)
        if metadata is not None:
            frozen = product_title.document_title(
                product["name"], metadata, composed=product["kind"] == "kit"
            )
            title = {"name": frozen["name"], "document_title": frozen}
    return {
        "sku": sku,
        "name": product["name"],
        **title,
        "category": category_snapshot(db, sku),
        "structure": product_structures.details(db, product),
        "tax": product_tax.details(db, sku),
        **{
            k: extra[k]
            # M-488: new orders no longer copy the removed fields; old copies keep them and
            # every reader takes a copy with or without them.
            for k in [
                "version",
                "unit",
                "gtin",
                "gtin_tax",
                "height_cm",
                "width_cm",
                "length_cm",
                "gross_weight_kg",
            ]
        },
        **({"type": "service"} if product["kind"] == "service" else {}),
    }
