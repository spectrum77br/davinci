"""M-759 (11/12/2026): the team of an order comes from Cadastros › Contas when the account's
integration gives none.

The owner's rule: "o certo é mostrar pela cadastro → conta"; an account that arrived and no longer
exists in DaVinci is archived there, and its data stays. So the copy of DaVinci brings the Contas
that have a team (`contas_equipe`: store_info.commercial_team, active AND archived) and Pedidos
looks there, in this order: a) the Conta with the order's store code; b) platform + account name,
without case or spaces. Where the integration gives the team, nothing changes; a Conta that does
not match stays "Sem equipe"; nothing is made up.
"""

from pathlib import Path

import pytest
from test_store_sales_lista import (
    MARQUEZINI,
    SEM_EQUIPE,
    VORTAN,
    account,
    catalog,
    lista,
    numbers,
    reference,
    sale,
)

from app.erp_local import reference as erp_reference
from app.erp_local import store_sales_filtros

TEMU_ERON = "206288707"  # the store code of the example (order 313873, Temu Eron, Equipe 3)


def conta(cid, platform, name, team, *, code=None, archived=False):
    return {
        "id": cid,
        "platform": platform,
        "name": name,
        "bling_store_id": code,
        "team": team,
        "archived": archived,
    }


def copia_da_temu(erp):
    """An order of a store with no integration in DaVinci (only the store code), as copied."""
    reference(
        erp,
        "orders",
        [
            {
                "id": "t1",
                "number": "313873",
                "store_number": "PO-029-07660608287352754",
                "situation": "6",
                "store": TEMU_ERON,
                "date": "2026-12-11T03:00:00+00:00",
                "total": "47.93",
                "items": [{"sku": "a001.pi", "quantity": 1, "unit_price": "47.93"}],
            }
        ],
    )
    catalog(erp)


def test_the_copy_of_davinci_brings_the_contas_with_a_team():
    assert erp_reference.FIELDS["contas_equipe"] == {
        "id",
        "platform",
        "name",
        "bling_store_id",
        "team",
        "archived",
    }
    sql = (Path(erp_reference.__file__).parent / "reference.sql").read_text("utf-8")
    assert "'contas_equipe',(SELECT coalesce(json_agg(t),'[]') FROM (" in sql
    # Cadastros › Contas, with the team of the screen (1/2/3), the active and the archived ones.
    assert "FROM davinci.store_info i WHERE i.commercial_team IS NOT NULL" in sql
    assert "(i.archived_at IS NOT NULL) AS archived" in sql
    assert "i.commercial_team::text AS team" in sql


def test_an_order_of_an_account_with_no_integration_takes_the_team_of_the_conta_by_store_code(erp):
    copia_da_temu(erp)
    # Before (and with a copy of DaVinci taken before the change): "Sem equipe".
    (antes,) = lista(erp, {"equipes": ["sem"]})["items"]
    assert antes["number"] == "PO-029-07660608287352754" and antes["equipe"] is None
    assert lista(erp, {"equipes": ["3"]})["total"] == 0
    reference(erp, "contas_equipe", [conta("c1", "temu", "temu eron", "3", code=TEMU_ERON)])
    # The Equipes filter, "Sem equipe", the options of the menu and the fence use the same value.
    assert lista(erp, {"equipes": ["sem"]})["total"] == 0
    reply = lista(erp, {"equipes": ["3"]})
    assert numbers(reply) == ["PO-029-07660608287352754"] and reply["items"][0]["equipe"] == "3"
    assert reply["opcoes"]["equipes"] == ["3"]
    assert [c["equipe"] for c in reply["opcoes"]["contas"]] == ["3"]
    assert numbers(lista(erp, {"cerca": {"equipes": ["3"]}})) == ["PO-029-07660608287352754"]
    assert lista(erp, {"cerca": {"equipes": ["1"]}})["total"] == 0
    achado = lista(erp, {"q": "313873", "equipes": ["3"]})
    assert numbers(achado) == ["PO-029-07660608287352754"]


def test_without_the_store_code_the_conta_is_found_by_platform_and_name(erp):
    """The store "ML Eron 2" (ml) is the archived Conta "eron2" of ml, Equipe 1, no store code."""
    catalog(erp)
    account(erp, "ml", SEM_EQUIPE, "ML Eron 2")
    sale(erp, "ml", SEM_EQUIPE, "2000099", "paid", [("a001.pi", 1)])
    assert lista(erp, {"equipes": ["sem"]})["total"] == 1
    reference(
        erp,
        "contas_equipe",
        [
            conta("c1", "ml", "eron2", "1", archived=True),
            conta("c2", "shopee", "eron2", "2"),  # another platform: not this one
        ],
    )
    reply = lista(erp, {"equipes": ["1"]})
    assert numbers(reply) == ["2000099"] and reply["items"][0]["equipe"] == "1"
    assert lista(erp, {"equipes": ["sem"]})["total"] == 0


def test_where_the_integration_gives_the_team_nothing_changes(erp):
    catalog(erp)
    account(erp, "shopee", VORTAN, "vortan")
    account(erp, "ml", MARQUEZINI, "marquezini")
    sale(erp, "shopee", VORTAN, "S1", "READY_TO_SHIP", [("a001.pi", 1)])
    sale(erp, "ml", MARQUEZINI, "M1", "paid", [("a001.pi", 1)])
    reference(erp, "teams", [{"id": VORTAN, "team": "2"}])
    reference(
        erp,
        "contas_equipe",
        [conta("c1", "shopee", "vortan", "3"), conta("c2", "amazon", "marquezini", "1")],
    )
    teams = {s["number"]: s["equipe"] for s in lista(erp)["items"]}
    # vortan: the integration's team stays; marquezini: no Conta of ml with this name, no team.
    assert teams == {"S1": "2", "M1": None}


def src(contas, teams=None, by_code=None):
    return {
        "teams": teams or {},
        "by_code": by_code or {},
        "contas": store_sales_filtros._contas_equipe(contas),
    }


@pytest.mark.parametrize(
    ("contas", "channel", "store", "name", "expected"),
    [
        # a) the store code, whatever the name.
        ([conta("1", "shein", "kfa", "3", code="204808793")], "shein", "204808793", "Shein X", "3"),
        # b) platform + name: no case, no space, with or without the platform written in front.
        ([conta("1", "ml", "eron2", "1")], "ml", "206356887", "ML Eron 2", "1"),
        ([conta("1", "ml", "Eron 2", "1")], "ml", "x", "eron2", "1"),
        ([conta("1", "temu", "temu eron", "3")], "temu", "x", "Eron", "3"),
        ([conta("1", "temu", "eron", "3")], "temu", "x", "Temu · Eron", "3"),
        # "mercadolivre" in Contas is the ml of the orders (both exist there).
        ([conta("1", "mercadolivre", "eron2", "1")], "ml", "x", "Mercado Livre Eron 2", "1"),
        # The code comes before the name.
        (
            [conta("1", "temu", "eron", "1"), conta("2", "temu", "outra", "3", code="77")],
            "temu",
            "77",
            "eron",
            "3",
        ),
        # An active Conta comes before an archived one with the same key.
        (
            [conta("1", "ml", "eron", "1", archived=True), conta("2", "ml", "eron", "2")],
            "ml",
            "x",
            "eron",
            "2",
        ),
        # Two Contas of the same kind with the same key and different teams: not guessed.
        ([conta("1", "ml", "eron", "1"), conta("2", "ml", "eron", "2")], "ml", "x", "eron", None),
        (
            [conta("1", "ml", "a", "1", code="9"), conta("2", "ml", "b", "2", code="9")],
            "ml",
            "9",
            "zzz",
            None,
        ),
        # Another platform, another name, a Conta with no team, no Contas at all: "Sem equipe".
        ([conta("1", "shopee", "eron", "1")], "ml", "x", "eron", None),
        ([conta("1", "ml", "eron", "1")], "ml", "x", "eron 3", None),
        ([conta("1", "ml", "eron", None)], "ml", "x", "eron", None),
        ([], "ml", "x", "eron", None),
        ([conta("1", "ml", "eron", "1")], "ml", "x", "", None),
    ],
)
def test_the_rule_of_the_conta(contas, channel, store, name, expected):
    assert store_sales_filtros._equipe(src(contas), channel, store, name) == expected


def test_the_team_of_the_integration_comes_first_and_an_old_copy_changes_nothing():
    contas = [conta("1", "ml", "eron", "3", code="55")]
    by_integration = src(contas, teams={"i1": "2"}, by_code={"55": "i1"})
    assert store_sales_filtros._equipe(by_integration, "ml", "i1", "eron") == "2"
    assert store_sales_filtros._equipe(by_integration, "ml", "55", "eron") == "2"
    # A build made before the change (no `contas` in the sources): as it always was.
    assert store_sales_filtros._equipe({"teams": {}, "by_code": {}}, "ml", "55", "eron") is None


def test_the_copy_is_refused_with_a_field_out_of_the_projection():
    from test_anuncios import capture

    good = capture(contas_equipe=[conta("c1", "temu", "temu eron", "3", code=TEMU_ERON)])
    assert erp_reference.validate_reference(good)["contas_equipe"][0]["team"] == "3"
    bad = capture(contas_equipe=[{**conta("c1", "temu", "x", "3"), "user_id": "u"}])
    with pytest.raises(Exception, match="projeção"):
        erp_reference.validate_reference(bad)


def test_m758_renomear_no_cadastro_nao_muda_a_equipe():
    """M-758 (Prévia 144): o Nome do cadastro Plataforma só muda o que se VÊ. A busca da equipe
    pelo nome da conta (e com ela a cerca de quem vê o pedido) segue os nomes fixos de antes."""
    contas = [
        {"platform": "ml", "name": "Mercado Livre Eron 2", "team": "3", "archived": False},
        {"platform": "tiktok", "name": "TikTok Shop Kfa", "team": "5", "archived": False},
    ]
    achadas = store_sales_filtros._contas_equipe(contas)["nome"]
    assert achadas[("ml", "eron2")] == "3"
    assert achadas[("tiktok", "kfa")] == "5"
    assert "meli" not in "".join(k for _p, k in achadas)
    assert store_sales_filtros._conta_names("ml", "ML Eron 2") == ["mleron2", "eron2"]
