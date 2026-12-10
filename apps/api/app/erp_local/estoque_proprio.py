"""Estoque sem a ponte do Bling (03/12/2026).

Asked by the owner: "nenhuma leitura" and "qualquer alteração de tag, informação, qualquer no
produto em Estoque fica só aqui e não se aplica ao Bling"; "pedidos ainda mantemos o paralelismo".

With ERP_ESTOQUE_PONTE=0 (docker-compose.prod.yml, erp and erp_worker) the Estoque screen and the
worker stop talking to Bling about products and balances:

- the worker copies no balance and no register from Bling (bling_mirror.stock_stopped: the same
  "stopped" every copy already answers after a store is switched) and makes no stock comparison
  with it. Orders are read and their situations copied as before;
- the screen's five actions that used to write in Bling through DaVinci's routes (Entrada, Saída,
  Transferir, Trocar a tag, Copiar produto) write here instead, through the routes below, which
  answer in the same shape as DaVinci's so the windows stay the same. Nothing goes to Bling, to
  DaVinci, to a store or to a listing.

What it means until the day Bling is switched off (said to the owner before he chose it): the
balance here is the one of the last copy plus what is launched here; sales do not take units here;
a code changed here is no longer Bling's code for that product (orders and listings keep arriving
under Bling's). On that day the stock is read from Bling once more, before the transfer.

Without the variable (tests, demo, a rollback) everything is as before.
"""

import json
import os
import re
from decimal import Decimal

from app.erp_local import armazem
from app.erp_local.core import ERPError, sku_taken

ENV = "ERP_ESTOQUE_PONTE"
DEPOT = "geral"
PREFIX = "/api/erp-local/estoque"
# The twins of DaVinci's routes, by exact path. All of them are for administrators, as DaVinci's.
ROUTES = tuple(
    PREFIX + route
    for route in (
        "/entradas",
        "/saidas",
        "/transferencias",
        "/transferencias/conferir",
        "/trocar-tag",
        "/trocar-tag/previa",
        "/copiar",
        "/copiar/previa",
    )
)
COMMANDS = ("stock.own.post", "stock.own.transfer", "product.retag", "product.tag_copy")
ENTRY, EXIT, TRANSFER = "entrada", "saida", "transferencia"
MAX_UNITS = 100000
MAX_NOTE = 500
MAX_TAG_SKUS = 200
LINKS = (
    "CREATE TABLE IF NOT EXISTS movement_orders (movement_id INTEGER NOT NULL,"
    " number TEXT NOT NULL, quantity TEXT NOT NULL, source TEXT NOT NULL, shipped_at TEXT,"
    " note TEXT, who TEXT, PRIMARY KEY (movement_id, number))"
)


def cut():
    """Whether the Estoque no longer talks to Bling (see the module's text)."""
    return os.environ.get(ENV, "").strip() == "0"


def _refuse(code, message, status=422):
    return ERPError(code, message, status)


def _whole(value):
    return str(int(value)) if value == value.to_integral_value() else str(value.normalize())


def _units(value):
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= MAX_UNITS:
        raise _refuse("quantidade", "Informe uma quantidade inteira maior que zero.")
    return value


def _note(value):
    if value is None:
        return ""
    if not isinstance(value, str):
        raise _refuse("observacao", "Observação inválida.")
    value = value.strip()
    if len(value) > MAX_NOTE:
        raise _refuse("observacao", f"A observação pode ter até {MAX_NOTE} letras.")
    return value


def _code(value):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 120:
        raise _refuse("sku", "Informe o código do produto.")
    return value.strip()


def _found(db, sku):
    """The product as it is stored, found also when only the capitals differ."""
    code = _code(sku)
    # r_products: o produto como a tela o conhece — com a base sem o armazém no código, o código
    # com a tag (dg019.sp) é o produto dg019 no armazém .sp (armazem.py).
    row = db.execute("SELECT * FROM r_products WHERE sku=?", (code,)).fetchone()
    if not row:
        stored = _taken(db, code)
        row = stored and db.execute("SELECT * FROM r_products WHERE sku=?", (stored,)).fetchone()
    return dict(row) if row else None


def _taken(db, code):
    """sku_taken que também acha o produto de um armazém (dg019.sp), com a base sem o armazém no
    código: o código como a tela o conhece, ou None."""
    stored = sku_taken(db, code)
    if stored is None and armazem.nova(db):
        row = db.execute("SELECT sku FROM r_products WHERE sku=?", (code,)).fetchone()
        stored = row[0] if row else armazem.parecido(db, code)
    return stored


def _onde(db, sku):
    """(produto, depósito) do código que a tela lança: o próprio código no "geral" ou, com a
    base sem o armazém no código, o número no depósito do armazém."""
    numero, depot = armazem.numero(db, sku)
    return numero, depot or DEPOT


def _status(db, sku):
    from app.erp_local import product_details

    return product_details.details(db, sku)["status"]


def _physical_product(db, sku, what):
    product = _found(db, sku)
    if not product:
        raise _refuse("produto", f"Produto não encontrado: {_code(sku)}.", 404)
    if product["kind"] != "simple":
        raise _refuse("kit", f"{product['sku']} não tem estoque próprio: {what} nas peças.")
    return product["sku"]


def balance(erp, db, sku):
    physical, reserved = erp.balance(db, sku, DEPOT)
    return physical, reserved, physical - reserved


def available(erp, sku):
    """GET .../estoque/disponivel: the numbers the Saída accepts or refuses with."""
    with erp.connection() as db:
        db.execute("BEGIN")
        code = _physical_product(db, sku, "o saldo fica")
        physical, reserved, free = balance(erp, db, code)
    return {
        "sku": code,
        "fisico": int(physical),
        "reservado": int(reserved),
        "disponivel": int(free),
        "lido_em": erp.now(),
    }


def _actor(db, key):
    row = db.execute("SELECT actor FROM events WHERE operation_key=?", (key,)).fetchone()
    return row["actor"] if row else ""


def _next_number(db, sources):
    """The next number of a hand-made entry ("E"), exit ("S") or transfer ("T") made here: one
    more than the highest this base has, whoever made it (the ones copied before 03/12 included)."""
    marks = ",".join("?" for _ in sources)
    highest = 0
    for (number,) in db.execute(
        f"SELECT number FROM movement_orders WHERE source IN ({marks})",  # noqa: S608
        sources,
    ):
        digits = re.sub(r"\D", "", str(number or ""))
        if digits:
            highest = max(highest, int(digits))
    return highest + 1


def _link(erp, db, key, sku, source, number, units, note, who, moment):
    movement = db.execute(
        "SELECT max(id) FROM movements WHERE operation_key=? AND sku=? AND depot=?",
        (key, *_onde(db, sku)),
    ).fetchone()[0]
    db.execute(
        "INSERT INTO movement_orders(movement_id,number,quantity,source,shipped_at,note,who) "
        "VALUES (?,?,?,?,?,?,?)",
        (movement, number, str(units), source, moment, note, who),
    )


def _links_ready(db):
    from app.erp_local import bling_mirror

    db.execute(LINKS)
    bling_mirror._columns(db)


def _post(erp, db, key, p):
    """Entrada or Saída made by hand, here only: one movement in the depot, with who and why."""
    if not isinstance(p, dict) or set(p) != {"sku", "type", "quantity", "note"}:
        raise _refuse("estoque_campos", "Informe produto, tipo, quantidade e observação.")
    if p["type"] not in {"E", "S"}:
        raise _refuse("estoque_campos", "Escolha entrada ou saída.")
    entry = p["type"] == "E"
    sku = _physical_product(db, p["sku"], "lance")
    units, note = _units(p["quantity"]), _note(p["note"])
    if not entry:
        free = balance(erp, db, sku)[2]
        if units > free:
            left = max(free, Decimal(0))
            raise _refuse("saldo", f"Só há {_whole(left)} disponíveis.", 409)
    _links_ready(db)
    erp.move(
        db,
        key,
        *_onde(db, sku),
        Decimal(units if entry else -units),
        Decimal(0),
        "Entrada manual" if entry else "Saída manual",
    )
    source = ENTRY if entry else EXIT
    number = f"{'E' if entry else 'S'}{_next_number(db, (source,))}"
    moment = erp.now()
    _link(erp, db, key, sku, source, number, units, note, _actor(db, key), moment)
    return {
        "sku": sku,
        "quantidade": units,
        "estado": "ok",
        "texto": "Entrada lançada." if entry else "Saída lançada.",
        "numero": number,
        "lancada_em": moment,
        "external_writes": False,
    }


# ---- tags: the end of the code ("dg050.ra" → ".ra"), from the list the screen has (DaVinci's
# cadastro "tags de envio"; the copy kept in tags_envio.py, M-355, is not read here).


def _tags(raw):
    if not isinstance(raw, list) or not raw:
        raise _refuse("tags", "A lista de tags não foi lida. Atualize a tela e tente de novo.")
    out = []
    for item in raw[:200]:
        tag = str(item or "").strip().lower()
        if tag and len(tag) <= 40 and "+" not in tag and not re.search(r"\s", tag):
            if tag not in out:
                out.append(tag)
    if not out:
        raise _refuse("tags", "A lista de tags não foi lida. Atualize a tela e tente de novo.")
    return out


def _tag(raw, tags):
    """The chosen tag as the list has it: ".sp", "sp" and ".SP" are the same."""
    tag = str(raw or "").strip().lower()
    for known in tags:
        if tag and tag in {known, known.lstrip(".")}:
            return known
    raise _refuse("tag", "Tag não reconhecida.")


def tag_of(sku, tags):
    code = str(sku or "").strip().lower()
    for tag in sorted(tags, key=len, reverse=True):
        if tag and len(code) > len(tag) and code.endswith(tag):
            return tag
    return ""


def with_tag(sku, tag, tags):
    """`z2819` + `.sa` → `z2819.sa`; `dg050.ra` + `.sp` → `dg050.sp`; a kit, part by part."""
    code = str(sku or "").strip()
    if "+" in code:
        return "+".join(with_tag(part, tag, tags) for part in code.split("+"))
    own = tag_of(code, tags)
    return (code[: -len(own)] if own else code) + tag


def _tag_name(tag):
    return str(tag or "").strip().lower().lstrip(".")


def _pair_note(note, origin_tag, target_tag):
    """The transfer's note with "cd --> sp" in front, as the screen shows it before sending."""
    pair = (
        f"{_tag_name(origin_tag)} --> {_tag_name(target_tag)}"
        if _tag_name(origin_tag) and _tag_name(target_tag)
        else ""
    )
    if not pair:
        return note
    if not note:
        return pair
    return note if note.lower().startswith(pair) else f"{pair} · {note}"


# ---- Transferir: between lots of the same product (same numbering, another tag).


def _lines(raw):
    if not isinstance(raw, list) or not 1 <= len(raw) <= 50:
        raise _refuse("linhas", "Informe o que transferir.")
    out = []
    for line in raw:
        if not isinstance(line, dict):
            raise _refuse("linhas", "Informe o que transferir.")
        out.append(
            {
                "origem": line.get("origem"),
                "destino": line.get("destino"),
                "quantidade": line.get("quantidade"),
                "tag_destino": line.get("tag_destino"),
            }
        )
    return out


def _check_line(erp, db, line, tags, taken):
    """One line's refusals (none: it can be launched) and what it would move."""
    errors, origin, target, units = [], None, None, None
    try:
        origin = _physical_product(db, line["origem"], "transfira")
    except ERPError as error:
        errors.append(error.message)
    try:
        units = _units(line["quantidade"])
    except ERPError as error:
        errors.append(error.message)
    wanted = line["destino"]
    if line["tag_destino"] not in (None, "") and origin:
        try:
            wanted = with_tag(origin, _tag(line["tag_destino"], tags), tags)
        except ERPError as error:
            errors.append(error.message)
            wanted = None
    if wanted:
        try:
            target = _physical_product(db, wanted, "transfira")
        except ERPError as error:
            errors.append(
                f"{_code(wanted)} não existe: copie o produto primeiro."
                if error.code == "produto"
                else error.message
            )
    elif not errors:
        errors.append("Escolha a tag de destino.")
    if origin and target:
        if origin == target:
            errors.append("Origem e destino são o mesmo produto.")
        else:
            own, other = tag_of(origin, tags), tag_of(target, tags)
            stem = origin[: -len(own)] if own else origin
            other_stem = target[: -len(other)] if other else target
            if stem.lower() != other_stem.lower():
                errors.append("Só dá para transferir entre lotes do mesmo produto.")
            elif _status(db, target) != "active":
                errors.append(f"{target} não pode receber: não está ativo.")
    if origin and units and not errors:
        free = balance(erp, db, origin)[2] - taken.get(origin, 0)
        if units > free:
            errors.append(f"Só há {_whole(max(free, Decimal(0)))} disponíveis em {origin}.")
        else:
            taken[origin] = taken.get(origin, 0) + units
    return {"origem": origin, "destino": target, "quantidade": units, "erros": errors}


def _checked(erp, db, body):
    tags = _tags(body.get("tags"))
    taken = {}
    return tags, [_check_line(erp, db, line, tags, taken) for line in _lines(body.get("linhas"))]


def transfer_check(erp, body):
    """POST .../transferencias/conferir: each line's refusals; nothing is written."""
    if not isinstance(body, dict):
        raise _refuse("linhas", "Informe o que transferir.")
    with erp.connection() as db:
        db.execute("BEGIN")
        _, lines = _checked(erp, db, body)
    return {"linhas": lines}


def _transfer(erp, db, key, p):
    from app.erp_local import procurement

    if not isinstance(p, dict) or set(p) != {"linhas", "observacao", "tags"}:
        raise _refuse("linhas", "Informe o que transferir.")
    note = _note(p["observacao"])
    tags, lines = _checked(erp, db, p)
    errors = [text for line in lines for text in line["erros"]]
    if errors:
        raise _refuse("transferencia", " ".join(errors), 409)
    _links_ready(db)
    number, who, moment = _next_number(db, (TRANSFER,)), _actor(db, key), erp.now()
    out, shown = [], ""
    for line in lines:
        origin, target, units = line["origem"], line["destino"], line["quantidade"]
        text = _pair_note(note, tag_of(origin, tags), tag_of(target, tags))
        if len(text) > MAX_NOTE:
            raise _refuse("observacao", f"A observação pode ter até {MAX_NOTE} letras.")
        shown = shown or text
        cost = procurement.average(erp, db, *_onde(db, origin))
        erp.move(
            db, key, *_onde(db, origin), Decimal(-units), Decimal(0), "Transferência entre lotes"
        )
        erp.move(
            db,
            key,
            *_onde(db, target),
            Decimal(units),
            Decimal(0),
            "Transferência entre lotes",
            cost if cost is not None else "unknown",
        )
        for sku in (origin, target):
            _link(erp, db, key, sku, TRANSFER, f"T{number}", units, text, who, moment)
        out.append(
            {
                "origem": origin,
                "destino": target,
                "quantidade": units,
                "estado": "ok",
                "texto": "",
                "saida_status": "ok",
                "entrada_status": "ok",
            }
        )
    return {
        "numero": number,
        "estado": "ok",
        "observacao": shown,
        "criado_em": moment,
        "criado_por": who,
        "linhas": out,
        "external_writes": False,
    }


# ---- Trocar a tag: the code changes here only (catalog_follow.move_code).


def _kit_parts(db):
    """Every code some kit uses as a part, with one kit that uses it."""
    used = {}
    for row in db.execute("SELECT sku,components FROM products WHERE kind='kit'"):
        for part in json.loads(row["components"] or "[]"):
            if isinstance(part, dict) and part.get("sku"):
                used.setdefault(part["sku"], row["sku"])
    return used


# Com a base sem o armazém no código o produto é um só e a tag é onde o saldo está: mudar de
# armazém é copiar o produto para a outra tag e transferir o saldo.
SEM_TROCA = "A tag agora é o armazém do saldo: use Copiar produto e depois Transferir."


def _retag_plan(db, body):
    if armazem.nova(db):
        raise _refuse("trocar_tag", SEM_TROCA, 409)
    if not isinstance(body, dict) or not isinstance(body.get("skus"), list):
        raise _refuse("skus", "Marque os produtos.")
    tags = _tags(body.get("tags"))
    tag = _tag(body.get("tag"), tags)
    skus = [str(s or "").strip() for s in body["skus"]]
    if not skus or len(skus) > MAX_TAG_SKUS:
        raise _refuse("skus", f"Marque de 1 a {MAX_TAG_SKUS} produtos por vez.")
    used, seen, targets, items = _kit_parts(db), set(), {}, []
    for typed in skus:
        product = _found(db, typed) if typed else None
        sku = product["sku"] if product else typed
        new, reason = None, None
        if not product:
            reason = "não encontrado"
        elif sku in seen:
            reason = "repetido na lista"
        elif product["kind"] != "simple" or "+" in sku:
            reason = "kit, com composição ou serviço: a tag não é trocada por aqui"
        elif _status(db, sku) != "active":
            reason = "inativo ou excluído"
        elif tag_of(sku, tags) == tag:
            reason = "já tem a tag"
        elif sku.lower().startswith("z") and not tag_of(sku, tags):
            # M-463: o código z fica sem tag; a dele é um campo do cadastro.
            reason = "sem tag no código: mude a Tag de envio no cadastro"
        elif sku in used:
            reason = f"peça do kit {used[sku]}: o código do kit não muda junto"
        else:
            new = with_tag(sku, tag, tags)
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+\-]{0,99}", new):
                reason = "o código novo teria letras não aceitas"
            elif sku_taken(db, new, exclude=sku) is not None:
                reason = "já existe: use Transferir no estoque"
            elif new.lower() in targets:
                reason = f"{targets[new.lower()]} da lista já vira este código"
            else:
                targets[new.lower()] = sku
        seen.add(sku)
        items.append({"sku": sku, "novo": new, "motivo": reason})
    return items


def retag_preview(erp, body):
    """POST .../trocar-tag/previa: what would change and what is skipped, and why."""
    with erp.connection() as db:
        db.execute("BEGIN")
        items = _retag_plan(db, body)
    out = [{**i, "acao": "pular" if i["motivo"] else "alterar"} for i in items]
    change = sum(1 for i in out if i["acao"] == "alterar")
    return {"itens": out, "alterar": change, "pular": len(out) - change}


def _retag(erp, db, key, p):
    from app.erp_local import catalog_follow

    if not isinstance(p, dict) or set(p) != {"skus", "tag", "tags"}:
        raise _refuse("skus", "Marque os produtos.")
    out = []
    for item in _retag_plan(db, p):
        if item["motivo"]:
            out.append({**item, "estado": "pulado", "situacao": "pulado"})
            continue
        catalog_follow.move_code(db, item["sku"], item["novo"])
        out.append({**item, "estado": "ok", "situacao": "ok"})
    done = sum(1 for i in out if i["estado"] == "ok")
    return {
        "itens": out,
        "ok": done,
        "pulado": len(out) - done,
        "falhou": 0,
        "sem_confirmacao": 0,
        "external_writes": False,
    }


# ---- Copiar produto: the same product under another tag, made here.


def _copy_source(db, sku):
    product = _found(db, sku)
    if not product:
        raise _refuse("produto", f"Produto não encontrado: {_code(sku)}.", 404)
    if product["kind"] == "service":
        raise _refuse("servico", "Serviço não é copiado.")
    if _status(db, product["sku"]) != "active":
        raise _refuse("inativo", "Só produto ativo é copiado.")
    return product


def _copy_tags(db, product, tags):
    out = []
    for tag in tags:
        code = with_tag(product["sku"], tag, tags)
        if code.lower() == product["sku"].lower():
            state = "tag de hoje"
        elif _taken(db, code) is not None:
            state = "já existe"
        else:
            state = "livre"
        out.append({"tag": tag, "codigo": code, "situacao": state})
    return out


def _copy_parts(db, product, tag, tags):
    """A kit's parts under the new tag: today's code, the new one and whether it is already here."""
    out = []
    for part in json.loads(product["components"] or "[]") if product["kind"] == "kit" else []:
        new = with_tag(part["sku"], tag, tags)
        stored = _taken(db, new)
        quantity = Decimal(str(part.get("quantity") or "1"))
        out.append(
            {
                "hoje": part["sku"],
                "nova": stored or new,
                "quantidade": int(quantity)
                if quantity == quantity.to_integral_value()
                else float(quantity),
                "existe": stored is not None,
            }
        )
    return out


def _copy_plan(db, body):
    if not isinstance(body, dict):
        raise _refuse("sku", "Escolha o produto.")
    tags = _tags(body.get("tags"))
    product = _copy_source(db, body.get("sku"))
    plan = {
        "sku": product["sku"],
        "nome": product["name"],
        "prazo_min": 0,
        "tags": _copy_tags(db, product, tags),
    }
    if body.get("tag") in (None, ""):
        return product, tags, plan
    tag = _tag(body["tag"], tags)
    chosen = next(t for t in plan["tags"] if t["tag"] == tag)
    if chosen["situacao"] != "livre":
        raise _refuse(
            "tag_ocupada",
            "É a tag que o produto já tem."
            if chosen["situacao"] == "tag de hoje"
            else f"{chosen['codigo']} já existe.",
            409,
        )
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+\-]{0,99}", chosen["codigo"]):
        raise _refuse("codigo", "O código novo teria letras não aceitas.")
    from app.erp_local.product_actions import require_not_plus_simple

    # M-508 (05/12/2026): a cópia de um Simples com "+" seria outro Simples com "+": recusada já na
    # prévia, com a frase do product.create ("Código com + só pode ser Composto.").
    require_not_plus_simple(chosen["codigo"], product["kind"])
    parts = _copy_parts(db, product, tag, tags)
    for part in parts:
        if not part["existe"]:
            source = _found(db, part["hoje"])
            if not source or source["kind"] != "simple":
                raise _refuse("peca", f"A peça {part['hoje']} não pode ser copiada.", 409)
            require_not_plus_simple(part["nova"], source["kind"])
    plan.update(
        {
            "tag": tag,
            "codigo": chosen["codigo"],
            "kit": product["kind"] == "kit",
            "pecas": parts,
            "avisos": [],
        }
    )
    return product, tags, plan


def copy_preview(erp, body):
    """POST .../copiar/previa: {sku} gives the tags and what each one already has; {sku, tag} the
    new code and, for a kit, its parts under the new tag."""
    with erp.connection() as db:
        db.execute("BEGIN")
        return _copy_plan(db, body)[2]


def _copy(erp, db, key, p):
    from app.erp_local import product_actions

    if not isinstance(p, dict) or set(p) != {"sku", "tag", "tags"} or p["tag"] in (None, ""):
        raise _refuse("sku", "Escolha o produto e a tag.")
    product, _, plan = _copy_plan(db, p)
    made = []
    if armazem.nova(db):
        # O produto (e a peça do kit que ainda não está lá) passa a existir no outro armazém.
        numero, depot = armazem.numero(db, product["sku"])
        if not depot:
            raise _refuse("copiar", armazem.NAO_ADAPTADO, 409)
        for part in plan["pecas"]:
            if not part["existe"]:
                armazem.abrir(db, armazem.numero(db, part["hoje"])[0], plan["tag"])
                made.append(part["nova"])
        armazem.abrir(db, numero, plan["tag"])
        return {
            "codigo": plan["codigo"],
            "pecas_criadas": made,
            "avisos": [],
            "prazo_min": 0,
            "external_writes": False,
        }
    for part in plan["pecas"]:
        if part["existe"]:
            continue
        source = _found(db, part["hoje"])
        product_actions.clone(
            erp, db, key, {"sku": source["sku"], "new_sku": part["nova"], "name": source["name"]}
        )
        made.append(part["nova"])
    components = None
    if product["kind"] == "kit":
        today = {part["hoje"]: part["nova"] for part in plan["pecas"]}
        components = [
            {**part, "sku": today[part["sku"]]} for part in json.loads(product["components"])
        ]
    product_actions.clone(
        erp,
        db,
        key,
        {"sku": product["sku"], "new_sku": plan["codigo"], "name": product["name"]},
        components=components,
    )
    return {
        "codigo": plan["codigo"],
        "pecas_criadas": made,
        "avisos": [],
        "prazo_min": 0,
        "external_writes": False,
    }


def apply(erp, db, key, kind, p):
    if kind == "stock.own.post":
        return _post(erp, db, key, p)
    if kind == "stock.own.transfer":
        return _transfer(erp, db, key, p)
    if kind == "product.retag":
        return _retag(erp, db, key, p)
    return _copy(erp, db, key, p)
