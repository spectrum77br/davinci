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

from app.erp_local import armazem, produto_novo
from app.erp_local.core import ERPError, sku_taken

ENV = "ERP_ESTOQUE_PONTE"
DEPOT = "geral"
PREFIX = "/api/erp-local/estoque"
# The twins of DaVinci's routes, by exact path. All of them are for administrators, as DaVinci's.
ROUTES = tuple(
    PREFIX + route
    for route in (
        "/entradas",
        "/entradas/conferir",
        "/saidas",
        "/transferencias",
        "/transferencias/conferir",
        "/trocar-tag",
        "/trocar-tag/previa",
        "/copiar",
        "/copiar/previa",
        "/incluir",
        "/incluir/previa",
    )
)
COMMANDS = (
    "stock.own.post",
    "stock.own.transfer",
    "product.retag",
    "product.tag_copy",
    "product.include",
)
# M-741 (10/12/2026): o Copiar produto saiu. O produto nasce pelo Incluir › Novo produto, sem
# armazém, e o armazém abre na 1ª Entrada ou no Transferir (produto_novo.py). As duas rotas e o
# comando só respondem isto.
COPIAR_SAIU = "O Copiar produto saiu: use Incluir › Novo produto ou a Entrada no armazém."
# Regra sem tag de armazém (10/12/2026): a Troca de tag em massa punha tag em código sem tag. As
# duas rotas da tela (/trocar-tag, /trocar-tag/previa) respondem 410 com {"detail": a frase} e a
# porta geral (/api/erp-local/commands) recusa o comando do mesmo jeito: nada é lido nem gravado.
# O Copiar (product.tag_copy) e o Clonar (product_actions.clone, o mesmo motor, que pela API criava
# qualquer código com tag: a001.cd → a001.us) também são recusados na porta geral, com a frase do
# M-741. Os comandos continuam aqui dentro (erp.command), com os seus testes.
OFF = {
    "product.tag_copy": COPIAR_SAIU,
    "product.retag": (
        "Troca de tag em massa foi desligada pela regra sem tag de armazém (10/12/2026)."
    ),
}
COMMANDS_OFF = {**OFF, "product.clone": COPIAR_SAIU}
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


def _open(db, where):
    return produto_novo.abrir(db, *where) if where else []


def _server_tags(db, body):
    """M-741: os armazéns são os de Cadastros › Tag de envio lidos aqui, nunca os do corpo. Na
    forma antiga da base (testes, uma volta atrás) vale a lista da tela, como sempre."""
    if not armazem.nova(db):
        return _tags(body.get("tags"))
    tags = [t for t in armazem.armazens(db) if t]
    if not tags:
        raise _refuse("tags", "A lista de tags não foi lida. Atualize a tela e tente de novo.")
    return tags


def _post(erp, db, key, p):
    """Entrada or Saída made by hand, here only: one movement in the depot, with who and why."""
    if not isinstance(p, dict) or set(p) != {"sku", "type", "quantity", "note"}:
        raise _refuse("estoque_campos", "Informe produto, tipo, quantidade e observação.")
    if p["type"] not in {"E", "S"}:
        raise _refuse("estoque_campos", "Escolha entrada ou saída.")
    entry = p["type"] == "E"
    # M-741: a Entrada num armazém em que o produto ainda não está abre o armazém (e os kits dele
    # com as peças lá), na mesma gravação. A Saída nunca abre.
    opened = _open(db, produto_novo.a_abrir(db, p["sku"])) if entry else []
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
        **({"abertos": opened} if opened else {}),
    }


def entries_noted(erp, note):
    """M-739 (10/12/2026): GET .../estoque/entradas?observacao= — as Entradas feitas aqui com esta
    observação ("Lote AG001") ou começando por ela e um espaço. Só leitura: o Fechar lote da
    Compras (DaVinci) confere por ela o que já foi lançado à mão antes de lançar de novo."""
    text = str(note or "").strip()
    if not text or len(text) > 200:
        raise _refuse("observacao", "Informe a observação.")
    with erp.connection() as db:
        db.execute("BEGIN")
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='movement_orders'"
        ).fetchone():
            return {"entradas": []}
        rows = db.execute(
            "SELECT o.number, o.quantity, o.note, m.sku, m.depot, m.operation_key "
            "FROM movement_orders o JOIN movements m ON m.id=o.movement_id "
            "WHERE o.source=? AND (o.note=? OR substr(o.note,1,?)=?) ORDER BY m.id",
            (ENTRY, text, len(text) + 1, text + " "),
        ).fetchall()
    return {
        "entradas": [
            {
                "numero": row["number"],
                "sku": row["sku"],
                "armazem": row["depot"] if armazem.e_armazem(row["depot"]) else "",
                "codigo": armazem.codigo_de(row["sku"], row["depot"]),
                "quantidade": int(Decimal(str(row["quantity"] or 0))),
                "observacao": row["note"],
                "chave": row["operation_key"],
            }
            for row in rows
        ]
    }


def _entry_code(db, code):
    """M-739: o código em que a Entrada do lote da Compras entra — o próprio (dg090.sp, abrindo o
    armazém se o produto ainda não o tem) ou, para a mala e o eletro pedidos no .cd, o número
    sozinho (eles não levam o armazém no código). Só lê; recusa como a Entrada recusaria."""
    text = _code(code)
    try:
        opens = produto_novo.a_abrir(db, text)
    except ERPError:
        numero, tag = armazem.ler(text, armazem.armazens(db)) if armazem.nova(db) else (text, "")
        stored = sku_taken(db, numero) if tag == ".cd" else None
        if not stored or not produto_novo.fica_no_geral(db, stored):
            raise
        text, opens = stored, produto_novo.a_abrir(db, stored)
    if opens is None:
        text = _physical_product(db, text, "lance")
    return text, bool(opens)


def entries_check(erp, body):
    """M-739 (10/12/2026): POST .../estoque/entradas/conferir {codigos: [...]} — para cada código
    (produto + armazém, como dg090.sp), se a Entrada entra: `lancar` = o código a lançar, `abre` =
    abre o armazém ao lançar, ou `erro` = o motivo da recusa. Só leitura, nada é gravado."""
    codes = body.get("codigos") if isinstance(body, dict) else None
    if not isinstance(codes, list) or len(codes) > 5000:
        raise _refuse("estoque_campos", "Informe os códigos a conferir.")
    lines = []
    with erp.connection() as db:
        db.execute("BEGIN")
        for code in codes:
            try:
                target, opens = _entry_code(db, code)
                lines.append({"codigo": code, "lancar": target, "abre": opens, "erro": None})
            except ERPError as exc:
                lines.append({"codigo": code, "lancar": None, "abre": False, "erro": exc.message})
    return {"linhas": lines}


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


def _tag_da_linha(db, sku, tags):
    """A tag do lote para o par da observação: a do fim do código; o código sem tag de quem mora
    no geral (M-1023: z2845) está na tag do geral (.cd, ou a do campo), para sair "cd --> sp"."""
    tag = tag_of(sku, tags)
    if tag or not armazem.nova(db):
        return tag
    stored = sku_taken(db, sku)
    return (
        produto_novo.tag_do_geral(db, stored)
        if stored and produto_novo.fica_no_geral(db, stored)
        else ""
    )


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
    errors, origin, target, units, opens = [], None, None, None, None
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
        # M-741: o armazém em que o produto ainda não está é destino: a conferência aceita sem
        # abrir, o lançamento abre e recebe.
        try:
            opens = produto_novo.a_abrir(db, wanted, transferir=True)
            target = (
                armazem.codigo_de(*opens) if opens else _physical_product(db, wanted, "transfira")
            )
        except ERPError as error:
            errors.append(
                f"{_code(wanted)} não existe." if error.code == "produto" else error.message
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
            elif not opens and _status(db, target) != "active":
                errors.append(f"{target} não pode receber: não está ativo.")
    if origin and units and not errors:
        free = balance(erp, db, origin)[2] - taken.get(origin, 0)
        if units > free:
            errors.append(f"Só há {_whole(max(free, Decimal(0)))} disponíveis em {origin}.")
        else:
            taken[origin] = taken.get(origin, 0) + units
    line = {"origem": origin, "destino": target, "quantidade": units, "erros": errors}
    if opens and not errors:
        line["abre"] = True
    return line, opens


def _checked(erp, db, body):
    """(tags, the lines as the screen reads them, what each one opens)."""
    tags = _server_tags(db, body)
    taken = {}
    pairs = [_check_line(erp, db, line, tags, taken) for line in _lines(body.get("linhas"))]
    return tags, [line for line, _ in pairs], [opens for _, opens in pairs]


def transfer_check(erp, body):
    """POST .../transferencias/conferir: each line's refusals; nothing is written."""
    if not isinstance(body, dict):
        raise _refuse("linhas", "Informe o que transferir.")
    with erp.connection() as db:
        db.execute("BEGIN")
        _, lines, _ = _checked(erp, db, body)
    return {"linhas": lines}


def _transfer(erp, db, key, p):
    from app.erp_local import procurement

    if not isinstance(p, dict) or set(p) != {"linhas", "observacao", "tags"}:
        raise _refuse("linhas", "Informe o que transferir.")
    note = _note(p["observacao"])
    tags, lines, opening = _checked(erp, db, p)
    errors = [text for line in lines for text in line["erros"]]
    if errors:
        raise _refuse("transferencia", " ".join(errors), 409)
    opened = [code for where in opening for code in _open(db, where)]
    _links_ready(db)
    number, who, moment = _next_number(db, (TRANSFER,)), _actor(db, key), erp.now()
    out, shown = [], ""
    for line in lines:
        origin, target, units = line["origem"], line["destino"], line["quantidade"]
        text = _pair_note(note, _tag_da_linha(db, origin, tags), _tag_da_linha(db, target, tags))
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
        **({"abertos": opened} if opened else {}),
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
# armazém é transferir o saldo (o Transferir abre o armazém de destino, M-741).
SEM_TROCA = "A tag agora é o armazém do saldo: use a Entrada ou o Transferir no outro armazém."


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


# ---- Copiar produto: saiu (M-741). As rotas e o comando só respondem o 410.


def copy_gone(*_):
    raise _refuse("copiar_saiu", COPIAR_SAIU, 410)


def apply(erp, db, key, kind, p):
    if kind == "stock.own.post":
        return _post(erp, db, key, p)
    if kind == "stock.own.transfer":
        return _transfer(erp, db, key, p)
    if kind == "product.retag":
        return _retag(erp, db, key, p)
    if kind == "product.include":
        return produto_novo.incluir(erp, db, key, p)
    return copy_gone()
