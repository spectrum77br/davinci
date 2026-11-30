"""Bling's own "Ocorrências", posted by the reader: stored once, served to Pedidos 2."""

import pytest
from test_consulta import LOCAL, app_client, mirrored

from app.erp_local import access, bling_occurrences, consulta
from app.erp_local.core import ERPError

VIA_API = "Situação alterada via API v3"


def occurrence(ident, day, hour, situation, name, user="HEISENBERG", text=VIA_API):
    return {
        "id": str(ident),
        "data": day,
        "hora": hour,
        "ocorrencia": text,
        "usuario": user,
        "situacao": {"id": str(situation), "nome": name},
    }


def order(number="311036", situation="15", rows=None):
    return {
        "numero": number,
        "bling_id": "27542214244",
        "situacao_atual": situation,
        "ocorrencias": rows
        if rows is not None
        else [
            # As Bling answers: the newest first.
            occurrence(19286515405, "30/11/2026", "08:14", 15, "Em andamento"),
            occurrence(19279454801, "28/11/2026", "11:30", 21, "Em digitação"),
            occurrence(19279368428, "28/11/2026", "11:14", 6, "Em aberto"),
            occurrence(19279368115, "28/11/2026", "11:14", 9, "Atendido"),
            occurrence(19278935850, "28/11/2026", "09:56", 83955, "Aguardando Cancelamento"),
        ],
    }


def test_occurrences_are_stored_once_and_come_back_oldest_first(erp):
    with erp.connection() as db:
        assert bling_occurrences.for_order(db, "311036") == {
            "numero": "311036",
            "lido_em": None,
            "ocorrencias": [],
        }
    first = bling_occurrences.store(erp, {"pedidos": [order()]})
    assert first == {"pedidos": 1, "novas": 5, "iguais": 0}
    again = bling_occurrences.store(erp, {"pedidos": [order()]})
    assert again == {"pedidos": 1, "novas": 0, "iguais": 5}
    with erp.connection() as db:
        got = bling_occurrences.for_order(db, "311036")
    assert got["lido_em"]
    assert [(o["data"], o["hora"], o["situacao"]["nome"]) for o in got["ocorrencias"]] == [
        ("28/11/2026", "09:56", "Aguardando Cancelamento"),
        ("28/11/2026", "11:14", "Atendido"),
        ("28/11/2026", "11:14", "Em aberto"),
        ("28/11/2026", "11:30", "Em digitação"),
        ("30/11/2026", "08:14", "Em andamento"),
    ]
    assert got["ocorrencias"][0] == {
        "id": "19278935850",
        "data": "28/11/2026",
        "hora": "09:56",
        "situacao": {"id": "83955", "nome": "Aguardando Cancelamento"},
        "usuario": "HEISENBERG",
        "texto": "Situação alterada via API v3",
    }


def _row(ident=1, day="30/11/2026", hour="08:14", **changes):
    return {**occurrence(ident, day, hour, 15, "Em andamento"), **changes}


@pytest.mark.parametrize(
    "body",
    [
        None,
        {"pedidos": []},
        {"pedidos": [{**order(), "numero": "31-1036"}]},
        {"pedidos": [{**order(), "bling_id": ""}]},
        {"pedidos": [order(rows=[_row(day="31/02/2026")])]},
        {"pedidos": [order(rows=[_row(hour="8h14")])]},
        {"pedidos": [order(rows=[_row(ident="x")])]},
        {"pedidos": [order(rows=[_row(situacao=None)])]},
    ],
)
def test_a_post_out_of_shape_is_refused_whole(erp, body):
    with pytest.raises(ERPError) as refused:
        bling_occurrences.store(erp, body)
    assert refused.value.code == "ocorrencias_invalidas"
    with erp.connection() as db:
        assert bling_occurrences.for_order(db, "311036")["ocorrencias"] == []


def test_pending_are_the_unread_and_the_ones_whose_situation_changed(erp):
    copy = [
        {"numero": "311036", "bling_id": "27542214244", "situacao": "15", "dia": "2026-11-28"},
        {"numero": "311400", "bling_id": "27554848344", "situacao": "6", "dia": "2026-11-30"},
        {"numero": "310000", "bling_id": "27500000001", "situacao": "83953", "dia": "2026-11-20"},
        {"numero": "311300", "bling_id": "27550000002", "situacao": "21", "dia": "2026-11-29"},
    ]
    with erp.connection() as db:
        todo = bling_occurrences.pending(db, reader=lambda _sql: copy)
    # The ones still being worked on first, the newest first; the delivered one last.
    assert [o["numero"] for o in todo["pedidos"]] == ["311400", "311300", "311036", "310000"]
    assert todo["total"] == 4 and todo["pedidos"][0] == {
        "numero": "311400",
        "bling_id": "27554848344",
    }
    bling_occurrences.store(erp, {"pedidos": [order(), order("311400", "6", rows=[])]})
    with erp.connection() as db:
        left = bling_occurrences.pending(db, reader=lambda _sql: copy)
        one = bling_occurrences.pending(db, 1, reader=lambda _sql: copy)
    assert [o["numero"] for o in left["pedidos"]] == ["311300", "310000"]
    assert one["total"] == 2 and [o["numero"] for o in one["pedidos"]] == ["311300"]
    # The order moved on at Bling: it is read again.
    copy[1]["situacao"] = "21"
    with erp.connection() as db:
        moved = bling_occurrences.pending(db, reader=lambda _sql: copy)
    assert [o["numero"] for o in moved["pedidos"]] == ["311400", "311300", "310000"]


def test_the_routes_take_the_reading_in_consulta_and_serve_the_order(tmp_path):
    with app_client(tmp_path) as c:
        mirrored(c.app.state.erp)
        assert c.get("/api/erp-local/state").json()["consulta"]["active"] is True
        sent = c.post(
            "/api/erp-local/bling-ocorrencias", json={"pedidos": [order()]}, headers=LOCAL
        )
        assert sent.status_code == 200, sent.text
        assert sent.json() == {"pedidos": 1, "novas": 5, "iguais": 0}
        got = c.get("/api/erp-local/store-sales/ocorrencias", params={"numero": "311036"})
        assert got.status_code == 200 and len(got.json()["ocorrencias"]) == 5
        bad = c.post("/api/erp-local/bling-ocorrencias", json={"pedidos": "x"}, headers=LOCAL)
        assert bad.status_code == 422 and bad.json()["code"] == "ocorrencias_invalidas"
        odd = c.get("/api/erp-local/store-sales/ocorrencias", params={"numero": "abc"})
        assert odd.status_code == 422
    assert "/api/erp-local/bling-ocorrencias" in consulta.READ_POSTS
    assert access.ROUTE_AREAS["/api/erp-local/bling-ocorrencias"] == "integracoes"
