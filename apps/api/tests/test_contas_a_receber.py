from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models import Fatura, UserRole
from app.security.senha_extra import fazer_token

URL = "/api/financeiro/contas-a-receber"
DADOS = {"descricao": " Serviço de teste ", "valor": "200.35", "vencimento": "2030-05-17"}
pytestmark = pytest.mark.asyncio


async def test_conta_manual_independente(db, client, make_user, auth_as):
    auth_as(await make_user(role=UserRole.ADMIN))
    client.headers["X-Valuation-Token"] = fazer_token("valuation")[0]
    contas_a_pagar = (await db.scalars(select(Fatura.id))).all()
    antes = (await client.get(URL)).json()
    r = await client.post(URL, json=DADOS)
    assert r.status_code == 201, r.text
    conta = r.json()
    assert conta["descricao"] == "Serviço de teste"
    assert conta["valor"] == "200.35"
    assert conta["pagador"] is None and conta["data_recebimento"] is None
    destino = URL + "/" + conta["id"]
    assert conta in (await client.get(URL)).json()
    assert (await client.patch(destino, json={"pagador": " Loja "})).json()["pagador"] == "Loja"
    r = await client.patch(destino, json={"data_recebimento": "2026-05-17"})
    assert r.json()["data_recebimento"] == "2026-05-17"
    assert r.json()["pagador"] == "Loja" and r.json()["valor"] == "200.35"
    assert (await client.patch(destino, json={"data_recebimento": None})).json()[
        "data_recebimento"
    ] is None
    for dados in ({"descricao": "  "}, {"vencimento": None}, {"valor": 0}, {"valor": "9.001"}):
        assert (await client.patch(destino, json=dados)).status_code == 422
    assert (await client.patch(destino, json={"data_recebimento": "9999-12-31"})).status_code == 422
    outro = (await client.post(URL, json={**DADOS, "descricao": "Outro recebimento"})).json()["id"]
    removido = str(uuid4())
    r = await client.post(URL + "/excluir-varias", json={"ids": [outro, removido, outro]})
    assert r.status_code == 200, r.text
    assert r.json()["excluidos"] == [outro]
    assert [x["id"] for x in r.json()["recusados"]] == [removido]
    assert (await client.delete(destino)).status_code == 204
    assert (await client.delete(destino)).status_code == 404
    assert (await client.get(URL)).json() == antes
    assert (await db.scalars(select(Fatura.id))).all() == contas_a_pagar


async def test_senha_e_perfil_protegem_todas_as_operacoes(client, make_user, auth_as):
    destino = f"{URL}/{uuid4()}"
    reqs = (
        ("GET", URL, None),
        ("POST", URL, DADOS),
        ("PATCH", destino, {"pagador": None}),
        ("DELETE", destino, None),
        ("POST", URL + "/excluir-varias", {"ids": [str(uuid4())]}),
    )
    auth_as(await make_user(role=UserRole.ADMIN))
    for method, url, body in reqs:
        r = await client.request(method, url, json=body)
        assert r.status_code == 401, r.text
        assert r.json()["detail"]["code"] == "valuation_locked"
    auth_as(await make_user(role=UserRole.USER))
    client.headers["X-Valuation-Token"] = fazer_token("valuation")[0]
    for method, url, body in reqs:
        assert (await client.request(method, url, json=body)).status_code == 403
