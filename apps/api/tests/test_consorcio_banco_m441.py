"""Consórcio: o banco da cota escolhido da aba Banco (M-441). O texto livre é o da M-396."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from uuid import uuid4

import pytest_asyncio
from sqlalchemy import func, select

from app.models import Banco, Company, FinanceiroConsorcio, UserRole
from tests.cadastro_conta_financeira import ligacoes

BASE = "/api/financeiro/consorcio"
SEM_CADASTRO = {"detail": "Esse banco não está cadastrado em Conta financeira"}
NENHUM = (None, None, None)


@pytest_asyncio.fixture
async def c(db, make_user, auth_as):
    auth_as(await make_user(role=UserRole.ADMIN))
    kia = Company(razao_social="Kia Ltda", apelido="KIA", cnpj="12345678000195")
    db.add(kia)
    await db.flush()
    itau, inter = [
        Banco(
            company_id=kia.id,
            banco=nome,
            agencia="ag-777",
            conta="cc-888",
            nome=nome,
            **await ligacoes(db, nome),  # M-1118
        )
        for nome in ("Itaú", "Inter")
    ]
    db.add_all([itau, inter])
    await db.commit()
    return SimpleNamespace(kia=kia, itau=str(itau.id), inter=str(inter.id))


def _banco(x: dict) -> tuple:
    return x["banco_id"], x["banco_nome"], x["banco_empresa"]


async def _lista(client) -> dict[str, dict]:
    r = await client.get(BASE)
    assert r.status_code == 200, r.text
    for segredo in ("ag-777", "cc-888", "12345678000195"):
        assert segredo not in r.text
    return {x["id"]: x for x in r.json()}


async def _gravou(client, resposta, status: int, esperado: tuple) -> dict:
    """A resposta já traz o banco, igual à lista."""
    assert resposta.status_code == status, resposta.text
    x = resposta.json()
    assert _banco(x) == esperado
    assert (await _lista(client))[x["id"]] == x
    return x


async def test_post_com_sem_e_inexistente(client, db, c):
    itau = (c.itau, "Itaú", "KIA")
    # A empresa da linha é texto livre: vale banco de qualquer empresa.
    com = await _gravou(
        client, await client.post(BASE, json={"emp": "Vita", "banco_id": c.itau}), 201, itau
    )
    sem = await _gravou(client, await client.post(BASE, json={"emp": "Kia"}), 201, NENHUM)
    r = await client.post(BASE, json={"emp": "x", "banco_id": str(uuid4())})
    assert (r.status_code, r.json()) == (400, SEM_CADASTRO)
    assert list(await _lista(client)) == [sem["id"], com["id"]]


async def test_patch_escolhe_mantem_troca_e_tira(client, c):
    rota = f"{BASE}/{(await client.post(BASE, json={'emp': 'Vita'})).json()['id']}"
    for corpo, esperado in (
        ({"banco_id": c.itau}, (c.itau, "Itaú", "KIA")),
        ({"nf": "NF 100"}, (c.itau, "Itaú", "KIA")),
        ({"banco_id": c.inter, "credito": "1000"}, (c.inter, "Inter", "KIA")),
        ({"banco_id": None}, NENHUM),
    ):
        x = await _gravou(client, await client.patch(rota, json=corpo), 200, esperado)
        assert x["banco"] is None
    assert (x["nf"], x["credito"]) == ("NF 100", "1000.00")


async def test_patch_inexistente_nao_grava_nada(client, c):
    x = (await client.post(BASE, json={"obs": "antes", "banco_id": c.itau})).json()
    r = await client.patch(f"{BASE}/{x['id']}", json={"obs": "x", "banco_id": str(uuid4())})
    assert (r.status_code, r.json()) == (400, SEM_CADASTRO)
    assert await _lista(client) == {x["id"]: x}


async def test_banco_excluido_no_meio(client, db, c):
    x = (await client.post(BASE, json={"obs": "antes"})).json()
    await db.delete(await db.get(Banco, c.itau))
    await db.flush()
    troca = asyncio.create_task(client.patch(f"{BASE}/{x['id']}", json={"banco_id": c.itau}))
    await asyncio.sleep(0.5)
    assert not troca.done()
    await db.commit()
    r = await troca
    assert (r.status_code, r.json()) == (400, SEM_CADASTRO)
    assert await _lista(client) == {x["id"]: x}


async def test_lista_traz_todas_as_cotas_na_mesma_ordem(client, db, c):
    for i in range(6):
        db.add(FinanceiroConsorcio(emp="x", cota=6 - i, banco_id=c.itau if i % 2 else None))
    await db.commit()
    lista = (await _lista(client)).values()
    assert [x["cota"] for x in lista] == [1, 2, 3, 4, 5, 6]
    assert [x["banco_nome"] for x in lista] == ["Itaú", None] * 3


async def test_nome_do_cadastro_na_hora(client, db, c):
    await client.post(BASE, json={"banco_id": c.itau})
    c.kia.apelido = "Nova"
    (await db.get(Banco, c.itau)).banco = "Itaú SA"
    await db.commit()
    (x,) = (await _lista(client)).values()
    assert _banco(x) == (c.itau, "Itaú SA", "Nova")


async def test_texto_antigo_e_banco_escolhido_nao_se_misturam(client, c):
    x = (await client.post(BASE, json={"banco": "Inter"})).json()
    rota, itau = f"{BASE}/{x['id']}", (c.itau, "Itaú", "KIA")
    assert (x["banco"], *_banco(x)) == ("Inter", *NENHUM)
    for corpo, texto, escolhido in (
        ({"banco_id": c.itau}, "Inter", itau),
        ({"banco": ""}, None, itau),
        ({"banco": "Caixa"}, "Caixa", itau),
        ({"banco_id": None}, "Caixa", NENHUM),
    ):
        x = (await client.patch(rota, json=corpo)).json()
        assert (x["banco"], *_banco(x)) == (texto, *escolhido)


async def test_permissoes_como_antes(client, db, c, make_user, auth_as):
    x = (await client.post(BASE, json={"banco_id": c.itau})).json()
    auth_as(await make_user(permissions={"financeiro_consorcio": {"view": True}}))
    assert await _lista(client) == {x["id"]: x}
    assert (await client.patch(f"{BASE}/{x['id']}", json={"banco_id": None})).status_code == 403
    assert (await client.post(BASE, json={"banco_id": c.itau})).status_code == 403
    auth_as(await make_user())
    assert (await client.get(BASE)).status_code == 403
    assert await db.scalar(select(func.count(FinanceiroConsorcio.banco_id))) == 1
