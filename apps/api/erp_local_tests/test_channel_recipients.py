"""Synthetic replies shaped like the 06/11 probe. Masked data must never pass as real data."""

import gzip
from pathlib import Path

import pytest

from app.erp_local import cep_bairros
from app.erp_local import channel_recipients as cr
from app.erp_local.cutover import city_name

CPF = "52998224725"


def ml_reply(**overrides):
    billing = {
        "billing_info": {
            "doc_type": "CPF",
            "doc_number": CPF,
            "additional_info": [
                {"type": "FIRST_NAME", "value": "Ana"},
                {"type": "LAST_NAME", "value": "Souza"},
            ],
        }
    }
    shipment = {
        "destination": {
            "receiver_name": "Bia Souza",
            "receiver_phone": "31 99999-0000",
            "shipping_address": {
                "street_name": "Rua Exemplo",
                "street_number": "20",
                "comment": "Casa",
                "neighborhood": {"name": "Centro"},
                "city": {"name": "Belo Horizonte"},
                "state": {"id": "BR-MG"},
                "zip_code": "30110-000",
                **overrides,
            },
        }
    }
    return billing, shipment


def test_ml_keeps_buyer_and_receiver_apart_and_resolves_city_code():
    result = cr.from_ml(*ml_reply())
    assert result["ready"] is True
    assert result["buyer"] == {"name": "Ana Souza", "document": CPF}
    assert result["recipient"]["name"] == "Bia Souza" and result["recipient"]["state"] == "MG"
    assert result["recipient"]["ibge_code"] == "3106200"
    assert result["recipient"]["postal_code"] == "30110000"


def test_ml_company_name_wins_and_missing_number_becomes_explicit():
    billing, shipment = ml_reply(street_number="")
    billing["billing_info"]["additional_info"].append(
        {"type": "BUSINESS_NAME", "value": "Empresa LTDA"}
    )
    result = cr.from_ml(billing, shipment)
    assert result["buyer"]["name"] == "Empresa LTDA" and result["recipient"]["number"] == "S/N"


def test_masked_values_are_treated_as_absent_and_block_the_order():
    billing, shipment = ml_reply(street_name="R** E*****", city={"name": "B*** H*******"})
    billing["billing_info"]["doc_number"] = "***.***.247-25"
    result = cr.from_ml(billing, shipment)
    assert result["ready"] is False
    assert {"documento", "logradouro", "município"} <= set(result["missing"])
    assert "*" not in str(result["buyer"]) and "*" not in str(result["recipient"])


def test_city_outside_the_official_table_blocks_instead_of_guessing(cep_table):
    cep_table([])
    result = cr.from_ml(*ml_reply(city={"name": "Cidade Inventada"}))
    assert result["ready"] is False and "município sem código oficial" in result["missing"]
    assert result["recipient"]["city"] == "Cidade Inventada"


# ------------------------------------------- a district named as the city (08/12/2026)

CAMANDUCAIA, EXTREMA, ITAPEVA, SAO_PAULO = "3110509", "3125101", "3133600", "3550308"
JAGUARIBE = "2306900"


@pytest.fixture
def cep_table(tmp_path, monkeypatch):
    """A CEP register of the test's own in place of IBGE's: the neighborhood table (CEP, city
    code, neighborhood) and the CEPs it left out, each with its city (CEP, city code)."""

    def write(rows, left_out=()):
        path, cities = tmp_path / "cep_bairros.tsv.gz", tmp_path / "cep_cidades.tsv.gz"
        with gzip.open(path, "wt", encoding="utf-8") as out:
            out.writelines(f"{cep}\t{city}\t{name}\n" for cep, city, name in sorted(rows))
        with gzip.open(cities, "wt", encoding="utf-8") as out:
            out.writelines(f"{cep}\t{city}\n" for cep, city in sorted(left_out))
        monkeypatch.setattr(cep_bairros, "PATH", path)
        monkeypatch.setattr(cep_bairros, "CITIES_PATH", cities)
        # Each file is read once and kept: a test that writes twice starts from nothing.
        cep_bairros._TABLE.clear()
        cep_bairros._CITIES.clear()

    return write


def district(**overrides):
    """Sale 312343 as Mercado Livre sent it: the district in the city and in the neighborhood."""
    return ml_reply(
        **{
            "neighborhood": {"name": "Monte Verde"},
            "city": {"name": "Monte Verde"},
            "zip_code": "37653-000",
            **overrides,
        }
    )


def test_a_district_named_as_the_city_takes_the_city_of_its_cep(cep_table):
    cep_table([("37653000", CAMANDUCAIA, "Monte Verde")])
    result = cr.from_ml(*district())
    assert result["ready"] is True and result["missing"] == []
    delivery = result["recipient"]
    # As on the invoice issued for this sale: xMun Camanducaia, xBairro Monte Verde.
    assert (delivery["city"], delivery["ibge_code"]) == ("Camanducaia", CAMANDUCAIA)
    assert delivery["district"] == "Monte Verde" and delivery["postal_code"] == "37653000"
    # The neighborhood the store sent stays; without one, the place it named is not lost.
    assert cr.from_ml(*district(neighborhood={"name": "Centro"}))["recipient"]["district"] == (
        "Centro"
    )
    assert cr.from_ml(*district(neighborhood={"name": ""}))["recipient"]["district"] == (
        "Monte Verde"
    )


def test_the_cep_of_a_whole_district_has_its_city_in_the_second_file(cep_table):
    """The four sales of 08/12/2026 the neighborhood table could not place: the CEP of a whole
    district has no single neighborhood, and the CEPs around it are of other cities."""
    around = [("37640000", EXTREMA, "Centro"), ("37655000", ITAPEVA, "Centro")]
    cep_table(around)
    assert cep_bairros.city("37653-000") == ""
    assert cr.from_ml(*district())["ready"] is False
    cep_table(around, left_out=[("37653000", CAMANDUCAIA)])
    assert cep_bairros.city("37653-000") == CAMANDUCAIA
    result = cr.from_ml(*district())
    assert result["ready"] is True
    assert (result["recipient"]["city"], result["recipient"]["district"]) == (
        "Camanducaia",
        "Monte Verde",
    )
    # Without the neighborhood table (an ERP started before its file), the second one answers.
    assert cep_bairros.city("37653-000", "/no/such/table.tsv.gz") == CAMANDUCAIA
    # The second file names its own CEPs only: the next one is nobody's.
    assert cep_bairros.city("37653-001") == ""


def test_a_cep_the_register_left_out_takes_the_city_of_both_its_neighbors(cep_table):
    cep_table(
        [
            ("37640000", EXTREMA, "Centro"),
            ("37652000", CAMANDUCAIA, "Centro"),
            ("37653970", CAMANDUCAIA, "Monte Verde"),
            ("37655000", ITAPEVA, "Centro"),
        ]
    )
    assert cep_bairros.city("37653-000") == CAMANDUCAIA
    assert cr.from_ml(*district())["recipient"]["ibge_code"] == CAMANDUCAIA
    # The neighbors come from the two tables together: Nova Floresta/CE (sale 312618) sits between
    # two CEPs of whole districts of Jaguaribe, both in the second file.
    cep_table([("63475970", JAGUARIBE, "Centro")], left_out=[("63479000", JAGUARIBE)])
    assert cep_bairros.city("63478-000") == JAGUARIBE
    cep_table([], left_out=[("63477000", JAGUARIBE), ("63479000", JAGUARIBE)])
    assert cep_bairros.city("63478-000") == JAGUARIBE
    cep_table([("63478970", EXTREMA, "Centro")], left_out=[("63477000", JAGUARIBE)])
    assert cep_bairros.city("63478-000") == ""
    cep_table(
        [
            ("37640000", EXTREMA, "Centro"),
            ("37652000", CAMANDUCAIA, "Centro"),
            ("37653970", CAMANDUCAIA, "Monte Verde"),
            ("37655000", ITAPEVA, "Centro"),
        ]
    )
    # Between two cities, before the first CEP and after the last one, nobody guesses.
    for cep in ("37645000", "37654000", "30000000", "99999999", "3765300", "", None):
        assert cep_bairros.city(cep) == "", cep
    between = cr.from_ml(*district(zip_code="37654-000"))
    assert between["ready"] is False and between["missing"] == ["município sem código oficial"]
    assert between["recipient"]["city"] == "Monte Verde" and not between["recipient"]["ibge_code"]


def test_the_cep_only_names_a_city_of_the_state_the_store_gave(cep_table):
    cep_table([("37653000", SAO_PAULO, "Sé")])
    result = cr.from_ml(*district())
    assert result["ready"] is False and result["missing"] == ["município sem código oficial"]
    assert result["recipient"]["city"] == "Monte Verde" and not result["recipient"]["ibge_code"]


def test_a_city_the_store_named_right_is_never_changed_by_the_cep(cep_table):
    cep_table([("30110000", CAMANDUCAIA, "Centro")])
    delivery = cr.from_ml(*ml_reply())["recipient"]
    assert (delivery["city"], delivery["ibge_code"]) == ("Belo Horizonte", "3106200")
    # A masked city is absent, not a name to look for: the CEP does not fill it.
    masked = cr.from_ml(*ml_reply(city={"name": "B*** H*******"}))
    assert masked["ready"] is False and masked["recipient"]["city"] == ""


def test_the_register_that_ships_places_the_districts_of_08_12_2026():
    """The five sales Mercado Livre sent with the district as the city. Four have the city each
    invoice has (311344 and 312343) or the one the district belongs to; the fifth is a CEP the
    Census did not see, between a CEP of Campo Formoso (the city on its invoice) and one of
    Umburanas, and stays without an answer."""
    folder = Path(cep_bairros.__file__).parent
    shipped = folder / "cep_bairros.tsv.gz", folder / "cep_cidades.tsv.gz"
    for cep, state, name in [
        ("23870-000", "RJ", "Mangaratiba"),  # Vila Muriqui: in the neighborhood table
        ("37653-000", "MG", "Camanducaia"),  # Monte Verde: in the cities table
        ("78803-000", "MT", "Poxoréu"),  # Alto Coité: in the cities table
        ("63478-000", "CE", "Jaguaribe"),  # Nova Floresta: both neighbors
        ("44796-000", "BA", ""),  # Lage dos Negros
    ]:
        assert city_name(cep_bairros.city(cep, *shipped), state) == name, cep
    assert cep_bairros.city("01002-001", *shipped) == SAO_PAULO


def test_magalu_reads_customer_and_delivery_recipient():
    order = {
        "customer": {"name": "Ana", "document_number": CPF},
        "deliveries": [
            {
                "shipping": {
                    "recipient": {
                        "name": "Bia",
                        "address": {
                            "street": "Rua A",
                            "number": "1",
                            "district": "Centro",
                            "city": "São Paulo",
                            "state": "SP",
                            "zipcode": "01001000",
                        },
                    }
                }
            }
        ],
    }
    result = cr.from_magalu(order)
    assert result["ready"] is True and result["recipient"]["ibge_code"] == "3550308"


def test_tiktok_uses_cpf_fields_and_ignores_the_masked_phone():
    order = {
        "cpf": CPF,
        "cpf_name": "Ana",
        "recipient_address": {
            "name": "Bia",
            "phone_number": "(+55)31*****00",
            "address_line1": "Rua A",
            "address_line2": "20",
            "address_line3": "Centro",
            "postal_code": "30110000",
            "district_info": [
                {"address_level_name": "Country", "address_name": "Brasil", "iso_code": "BR"},
                {"address_level_name": "State", "address_name": "Minas", "iso_code": "BR-MG"},
                {"address_level_name": "City", "address_name": "Belo Horizonte"},
            ],
        },
    }
    result = cr.from_tiktok(order)
    assert result["ready"] is True and result["buyer"]["document"] == CPF
    assert result["recipient"]["state"] == "MG" and result["recipient"]["phone"] == ""


def test_empty_reply_lists_everything_missing():
    result = cr.from_tiktok({})
    assert result["ready"] is False and {"documento", "nome", "CEP"} <= set(result["missing"])


def test_tiktok_levels_as_the_store_sends_them():
    order = {
        "cpf": CPF,
        "cpf_name": "Ana",
        "recipient_address": {
            "name": "Bia",
            "address_line1": "Rua A",
            "address_line2": "20",
            "address_line3": "Centro",
            "postal_code": "30110000",
            "district_info": [
                {
                    "address_level_name": "Country",
                    "address_level": "L0",
                    "address_name": "Brasil",
                    "iso_code": "BR",
                },
                {
                    "address_level_name": "state",
                    "address_level": "L1",
                    "address_name": "MG",
                    "iso_code": "BR-MG",
                },
                {
                    "address_level_name": "municipality",
                    "address_level": "L2",
                    "address_name": "Belo Horizonte",
                },
            ],
        },
    }
    result = cr.from_tiktok(order)
    assert result["ready"] is True, result["missing"]
    assert result["recipient"]["state"] == "MG" and result["recipient"]["ibge_code"] == "3106200"


def test_magalu_state_by_name_is_accepted():
    order = {
        "customer": {"name": "Ana", "document_number": CPF},
        "deliveries": [
            {
                "shipping": {
                    "recipient": {
                        "name": "Bia",
                        "address": {
                            "street": "Rua A",
                            "number": "1",
                            "district": "Centro",
                            "city": "São Paulo",
                            "state": "São Paulo",
                            "zipcode": "01001000",
                        },
                    }
                }
            }
        ],
    }
    assert cr.from_magalu(order)["recipient"]["state"] == "SP"
