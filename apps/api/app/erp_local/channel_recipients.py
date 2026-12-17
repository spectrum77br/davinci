"""Who buys and who receives, from each store's own reply. Runs where the credentials live.

Field names come from the 06/11 probe. A masked or missing value never becomes data: the order
stops with the reason, so an invoice is never issued from a partial buyer. The correspondence of
each field still has to be proven in the parallel run against Bling.
"""

import re

from app.erp_local import bling_copy_order_probe, cep_bairros
from app.erp_local.core import ERPError
from app.erp_local.cutover import _fold, city_code, city_name

UF = re.compile(r"[A-Z]{2}$")
STREET_NUMBER = re.compile(r"(\d+[A-Za-z]?|s\.?/?n\.?)$", re.IGNORECASE)
UF_NAMES = {
    _fold(name): code
    for code, name in {
        "AC": "Acre",
        "AL": "Alagoas",
        "AM": "Amazonas",
        "AP": "Amapá",
        "BA": "Bahia",
        "CE": "Ceará",
        "DF": "Distrito Federal",
        "ES": "Espírito Santo",
        "GO": "Goiás",
        "MA": "Maranhão",
        "MG": "Minas Gerais",
        "MS": "Mato Grosso do Sul",
        "MT": "Mato Grosso",
        "PA": "Pará",
        "PB": "Paraíba",
        "PE": "Pernambuco",
        "PI": "Piauí",
        "PR": "Paraná",
        "RJ": "Rio de Janeiro",
        "RN": "Rio Grande do Norte",
        "RO": "Rondônia",
        "RR": "Roraima",
        "RS": "Rio Grande do Sul",
        "SC": "Santa Catarina",
        "SE": "Sergipe",
        "SP": "São Paulo",
        "TO": "Tocantins",
    }.items()
}


def _clean(value):
    text = str(value or "").strip()
    return "" if "*" in text else text


def _digits(value):
    return re.sub(r"\D", "", _clean(value))


def _finish(buyer, delivery):
    reasons = []
    if len(buyer["document"]) not in {11, 14}:
        reasons.append("documento")
    if not buyer["name"]:
        reasons.append("nome")
    for field, label in [
        ("street", "logradouro"),
        ("city", "município"),
        ("state", "UF"),
        ("postal_code", "CEP"),
    ]:
        if not delivery[field]:
            reasons.append(label)
    if delivery["state"] and not UF.fullmatch(delivery["state"]):
        reasons.append("UF")
    delivery["ibge_code"] = city_code(delivery["city"], delivery["state"])
    if not delivery["ibge_code"] and delivery["city"]:
        _city_by_cep(delivery)
    if not delivery["ibge_code"]:
        reasons.append("município sem código oficial")
    return {"buyer": buyer, "recipient": delivery, "missing": reasons, "ready": not reasons}


def by_hand(buyer, delivery):
    """A buyer and a delivery address a person typed on the sale's window (recipient_capture.
    correct), checked as a store's reply is: the same reasons stop it and the city gets its
    official code the same way."""
    return _finish(
        {"name": _clean(buyer.get("name")), "document": _digits(buyer.get("document"))},
        {
            "name": _clean(delivery.get("name")),
            "street": _clean(delivery.get("street")),
            "number": _clean(delivery.get("number")) or "S/N",
            "complement": _clean(delivery.get("complement")),
            "district": _clean(delivery.get("district")),
            "city": _clean(delivery.get("city")),
            "state": _uf(delivery.get("state")),
            "postal_code": _digits(delivery.get("postal_code")),
            "phone": _digits(delivery.get("phone")),
        },
    )


def _city_by_cep(delivery):
    """A store may name a district or a village as the city (Mercado Livre, 08/12/2026: "Monte
    Verde", a district of Camanducaia/MG, and four more that week). The CEP tells the municipality,
    when it is one of the state the store gave: the address takes its official name and code, as
    the invoices issued for these sales have them (xMun Camanducaia, xBairro Monte Verde), and the
    place the store named stays as the neighborhood where it sent none. A CEP the register cannot
    place leaves everything as it came: the order still stops with the reason."""
    code = cep_bairros.city(delivery["postal_code"])
    name = city_name(code, delivery["state"])
    if not name:
        return
    delivery["district"] = delivery["district"] or delivery["city"]
    delivery.update(city=name, ibge_code=code)


def from_ml(billing, shipment):
    info = (billing or {}).get("billing_info") or {}
    extra = {row.get("type"): row.get("value") for row in info.get("additional_info") or []}
    company = _clean(extra.get("BUSINESS_NAME"))
    person = " ".join(
        p for p in [_clean(extra.get("FIRST_NAME")), _clean(extra.get("LAST_NAME"))] if p
    )
    destination = (shipment or {}).get("destination") or {}
    address = destination.get("shipping_address") or {}
    state = _clean((address.get("state") or {}).get("id")).removeprefix("BR-")
    return _finish(
        {"name": company or person, "document": _digits(info.get("doc_number"))},
        {
            "name": _clean(destination.get("receiver_name")),
            "street": _clean(address.get("street_name")),
            "number": _clean(address.get("street_number")) or "S/N",
            "complement": _clean(address.get("comment")),
            "district": _clean((address.get("neighborhood") or {}).get("name")),
            "city": _clean((address.get("city") or {}).get("name")),
            "state": state,
            "postal_code": _digits(address.get("zip_code")),
            "phone": _digits(destination.get("receiver_phone")),
        },
    )


def from_magalu(order):
    customer = order.get("customer") or {}
    deliveries = order.get("deliveries") or [{}]
    recipient = (deliveries[0].get("shipping") or {}).get("recipient") or {}
    address = recipient.get("address") or {}
    return _finish(
        {
            "name": _clean(customer.get("name")),
            "document": _digits(customer.get("document_number")),
        },
        {
            "name": _clean(recipient.get("name")),
            "street": _clean(address.get("street")),
            "number": _clean(address.get("number")) or "S/N",
            "complement": _clean(address.get("complement")),
            "district": _clean(address.get("district")),
            "city": _clean(address.get("city")),
            "state": _uf(address.get("state")),
            "postal_code": _digits(address.get("zipcode")),
            "phone": "",
        },
    )


def from_tiktok(order):
    """Levels seen on 09/11/2026: L1 'state' (UF), L2 'municipality'. Unknown levels stay empty."""
    address = order.get("recipient_address") or {}
    by_level, by_name, iso = {}, {}, ""
    for row in address.get("district_info") or []:
        value = _clean(row.get("address_name"))
        code = _clean(row.get("iso_code"))
        iso = code if code.startswith("BR-") else iso
        if row.get("address_level"):
            by_level[str(row["address_level"])] = (value, code)
        by_name[str(row.get("address_level_name") or "").casefold()] = value
    state_name = by_level.get("L1", ("", ""))[0] or by_name.get("state", "")
    state = _uf(state_name) or _uf(iso.removeprefix("BR-"))
    city = by_level.get("L2", ("", ""))[0] or by_name.get("municipality") or by_name.get("city", "")
    district = by_level.get("L3", ("", ""))[0] or by_name.get("district", "")
    return _finish(
        {
            "name": _clean(order.get("cpf_name")) or _clean(address.get("name")),
            "document": _digits(order.get("cpf")),
        },
        {
            "name": _clean(address.get("name")),
            "street": _clean(address.get("address_line1")) or _clean(address.get("address_detail")),
            "number": _clean(address.get("address_line2")) or "S/N",
            "complement": _clean(address.get("address_line4")),
            "district": _clean(address.get("address_line3")) or district,
            "city": city,
            "state": state,
            "postal_code": _digits(address.get("postal_code")),
            "phone": "",
        },
    )


def _uf(value):
    text = _clean(value)
    return text.upper() if UF.fullmatch(text.upper()) else UF_NAMES.get(_fold(text), "")


def _split_street(full, stops, postal_code):
    """Shopee only gives one line. Where each part sits still needs proof on a real order."""
    parts = [part.strip() for part in full.split(",") if part.strip()]
    if not parts:
        return "", "S/N", ""
    index = next((i for i, part in enumerate(parts) if i and STREET_NUMBER.fullmatch(part)), None)
    if index is None:
        return parts[0], "S/N", ""
    complement = []
    for part in parts[index + 1 :]:
        if part.casefold() in stops or (postal_code and _digits(part) == postal_code):
            break
        complement.append(part)
    number = "S/N" if not parts[index][0].isdigit() else parts[index]
    return ", ".join(parts[:index]), number, ", ".join(complement)


def from_shopee(order):
    address = order.get("recipient_address") or {}
    city = _clean(address.get("city"))
    district = _clean(address.get("district")) or _clean(address.get("town"))
    state = _uf(address.get("state"))
    postal_code = _digits(address.get("zipcode"))
    stops = {v.casefold() for v in [city, district, _clean(address.get("state"))] if v}
    street, number, complement = _split_street(
        _clean(address.get("full_address")), stops, postal_code
    )
    name = _clean(address.get("name"))
    return _finish(
        {"name": name, "document": _digits(order.get("buyer_cpf_id"))},
        {
            "name": name,
            "street": street,
            "number": number,
            "complement": complement,
            "district": district,
            "city": city,
            "state": state,
            "postal_code": postal_code,
            "phone": "",
        },
    )


def from_bling_copy(row):
    """A sale as DaVinci's copy of Bling has it (bling_orders): used for Amazon while Bling is on,
    since Amazon only opens the buyer to approved restricted roles. Bling keeps one name, the
    recipient's, which is also the buyer on the invoice."""
    name = _clean(row.get("name"))
    result = _finish(
        {"name": name, "document": _digits(row.get("document"))},
        {
            "name": name,
            "street": _clean(row.get("street")),
            "number": _clean(row.get("number")) or "S/N",
            "complement": _clean(row.get("complement")),
            "district": _clean(row.get("district")),
            "city": _clean(row.get("city")),
            "state": _uf(row.get("state")),
            "postal_code": _digits(row.get("postal_code")),
            "phone": "",
        },
    )
    # UpSeller's export (upseller_import): an address whose district could not be told apart is
    # kept, but checked by a person before any invoice.
    if row.get("address_review"):
        result["missing"].append("endereço a conferir")
        result["ready"] = False
    return result


READERS = {
    "ml": lambda raw: from_ml(raw.get("billing"), raw.get("shipment")),
    "shopee": from_shopee,
    "tiktok": from_tiktok,
    "magalu": from_magalu,
    "amazon": from_bling_copy,
    "temu": from_bling_copy,
    # Shein and AliExpress come only from UpSeller's export, shaped as the copy of Bling.
    "shein": from_bling_copy,
    "aliexpress": from_bling_copy,
}


def project(channel, raw, store=None):
    # A store read from the copy of Bling (Temu; ML Fioree until 17/12) has its buyer as Bling
    # keeps it.
    # Stores kept by their Bling store code (the copy of Bling, UpSeller's export) have their buyer
    # as the copy of Bling shapes it; the stores read straight are DaVinci integrations (uuid).
    if store is not None and (
        bling_copy_order_probe.copied(channel, store) or str(store).isdigit()
    ):
        return from_bling_copy(raw)
    if channel not in READERS:
        raise ERPError("recipient_channel", "Canal sem leitor de destinatário.", 409)
    return READERS[channel](raw)
