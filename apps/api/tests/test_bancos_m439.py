"""Cadastros › Banco (M-439): /api/bancos e a lista de escolha das Contas e do Consórcio."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import func, select

from app.models import Banco, Company, FinanceiroConsorcio, StoreInfo, UserRole
from app.services.bancos import bancos_do_cnpj

BASE = "/api/bancos"
CNPJ_A, CNPJ_B = "12345678000195", "98765432000198"
SEM_EMPRESA = "Escolha uma empresa cadastrada"
FALTA = "Preencha banco, agência e conta"
REPETIDO = "Esse banco já está cadastrado para essa empresa"


@pytest_asyncio.fixture
async def empresas(db):
    """Duas empresas com CNPJ ("alfa" em minúscula, para a ordem) e uma sem."""
    linhas = [
        Company(razao_social="B", apelido="Beta", cnpj=CNPJ_B),
        Company(razao_social="A", apelido="alfa", cnpj=CNPJ_A),
        Company(razao_social="S", apelido="Sem CNPJ"),
    ]
    db.add_all(linhas)
    await db.commit()
    beta, alfa, sem = (str(e.id) for e in linhas)
    return {"alfa": alfa, "beta": beta, "sem": sem}


@pytest_asyncio.fixture
async def admin(make_user, auth_as):
    u = await make_user(role=UserRole.ADMIN)
    auth_as(u)
    return u


async def _banco(client, empresa_id, banco="Itaú", agencia="0001", conta="12345-x") -> dict:
    corpo = {"company_id": empresa_id, "banco": banco, "agencia": agencia, "conta": conta}
    r = await client.post(BASE, json=corpo)
    assert r.status_code == 201, r.text
    return r.json()


async def _recusa(resposta, status: int, frase: str) -> None:
    assert (resposta.status_code, resposta.json()) == (status, {"detail": frase})


async def _loja(db, dono, **campos) -> StoreInfo:
    loja = StoreInfo(user_id=dono.id, platform="ml", **campos)
    db.add(loja)
    await db.commit()
    return loja


async def test_crud_em_ordem(client, db, admin, empresas):
    assert (await client.get(BASE)).json() == []
    item = await _banco(client, empresas["alfa"], " Itaú ", "\t0001 ", " 12345-x\n")
    assert item == {
        "id": item["id"],
        "company_id": empresas["alfa"],
        "empresa": "alfa",
        "banco": "Itaú",
        "agencia": "0001",
        "conta": "12345-x",
    }
    await _banco(client, empresas["beta"], "Ágora")
    await _banco(client, empresas["alfa"], "bradesco")
    lista = (await client.get(BASE)).json()
    assert [(x["empresa"], x["banco"]) for x in lista] == [
        ("alfa", "bradesco"),
        ("alfa", "Itaú"),
        ("Beta", "Ágora"),
    ]
    assert lista[1] == item

    # Só o campo mandado muda; a empresa também pode ser trocada.
    r = await client.patch(f"{BASE}/{item['id']}", json={"agencia": " 0002 "})
    assert (r.status_code, r.json()) == (200, item | {"agencia": "0002"})
    r = await client.patch(f"{BASE}/{item['id']}", json={"company_id": empresas["beta"]})
    novo = item | {"agencia": "0002", "company_id": empresas["beta"], "empresa": "Beta"}
    assert (r.status_code, r.json()) == (200, novo)
    assert novo in (await client.get(BASE)).json()

    assert (await client.delete(f"{BASE}/{item['id']}")).status_code == 204
    assert len((await client.get(BASE)).json()) == 2
    for metodo in ("patch", "delete"):
        corpo = {"json": {"banco": "x"}} if metodo == "patch" else {}
        r = await getattr(client, metodo)(f"{BASE}/{item['id']}", **corpo)
        await _recusa(r, 404, "Banco não encontrado")


async def test_crud_so_administrador(client, db, admin, empresas, make_user, auth_as):
    item = await _banco(client, empresas["alfa"])
    tudo = {"view": True, "edit": True, "delete": True}
    telas = ("lojas_info", "financeiro_consorcio", "empresa")
    auth_as(await make_user(permissions=dict.fromkeys(telas, tudo)))
    for metodo, rota, corpo in (
        ("GET", BASE, None),
        ("POST", BASE, item),
        ("PATCH", f"{BASE}/{item['id']}", {"banco": "Outro"}),
        ("DELETE", f"{BASE}/{item['id']}", None),
    ):
        r = await client.request(metodo, rota, json=corpo)
        assert (r.status_code, r.json()["detail"]["code"]) == (403, "admin_only"), metodo
    assert (await db.execute(select(Banco.banco))).scalars().all() == ["Itaú"]


async def test_empresa_e_textos_obrigatorios(client, db, admin, empresas):
    certo = {"company_id": empresas["alfa"], "banco": "Itaú", "agencia": "1", "conta": "2"}
    item = await _banco(client, empresas["beta"])
    recusas = [({"company_id": v}, SEM_EMPRESA) for v in (None, "", "x", 7, str(uuid4()))]
    for campo in ("banco", "agencia", "conta"):
        recusas += [({campo: v}, FALTA) for v in (None, "", " \t\n ", "\x00", 7, ["x"])]
    for troca, frase in recusas:
        await _recusa(await client.post(BASE, json=certo | troca), 400, frase)
        await _recusa(await client.patch(f"{BASE}/{item['id']}", json=troca), 400, frase)
    for campo in certo:
        sem = {k: v for k, v in certo.items() if k != campo}
        frase = SEM_EMPRESA if campo == "company_id" else FALTA
        await _recusa(await client.post(BASE, json=sem), 400, frase)
    assert (await client.get(BASE)).json() == [item]


async def test_repetido_na_mesma_empresa(client, db, admin, empresas):
    await _banco(client, empresas["alfa"])
    repetido = {
        "company_id": empresas["alfa"],
        "banco": " ITAÚ",
        "agencia": "0001 ",
        "conta": "12345-X",
    }
    await _recusa(await client.post(BASE, json=repetido), 409, REPETIDO)
    da_beta = await _banco(client, empresas["beta"])
    outro = await _banco(client, empresas["alfa"], "Bradesco")
    for item, troca in ((da_beta, {"company_id": empresas["alfa"]}), (outro, {"banco": "itaú"})):
        r = await client.patch(f"{BASE}/{item['id']}", json=troca)
        await _recusa(r, 409, REPETIDO)
    # O próprio banco não é repetido dele mesmo.
    r = await client.patch(f"{BASE}/{outro['id']}", json={"banco": "BRADESCO"})
    assert (r.status_code, r.json()["banco"]) == (200, "BRADESCO")


@pytest.mark.parametrize("editar", [False, True])
async def test_repetido_que_so_a_chave_unica_ve(client, db, admin, empresas, editar):
    """O igual ainda não confirmado não aparece na conferência: quem recusa é a chave única."""
    outro = await _banco(client, empresas["alfa"], "Bradesco")
    db.add(Banco(company_id=empresas["alfa"], banco="Itaú", agencia="0001", conta="12345-x"))
    await db.flush()
    if editar:
        pedido = client.patch(f"{BASE}/{outro['id']}", json={"banco": "itaú"})
    else:
        pedido = client.post(BASE, json=outro | {"banco": "itaú"})
    tarefa = asyncio.create_task(pedido)
    await asyncio.sleep(1)
    assert not tarefa.done()  # esperando na chave única
    await db.commit()
    await _recusa(await tarefa, 409, REPETIDO)
    assert len((await client.get(BASE)).json()) == 2


async def test_dois_iguais_ao_mesmo_tempo(client, db, admin, empresas):
    corpo = {"company_id": empresas["alfa"], "banco": "Itaú", "agencia": "1", "conta": "2"}
    respostas = await asyncio.gather(*(client.post(BASE, json=corpo) for _ in range(4)))
    assert sorted(r.status_code for r in respostas) == [201, 409, 409, 409]


async def test_excluir_em_uso(client, db, admin, empresas):
    item = await _banco(client, empresas["alfa"])
    conta, arquivada = (
        StoreInfo(user_id=admin.id, platform="ml", banco_id=item["id"], archived_at=quando)
        for quando in (None, datetime.now(UTC))
    )
    cotas = [FinanceiroConsorcio(emp="x", banco_id=item["id"]) for _ in range(2)]
    for liga, uso in (
        (conta, "1 conta"),
        (arquivada, "2 contas"),
        (cotas[0], "2 contas e 1 cota do Consórcio"),
        (cotas[1], "2 contas e 2 cotas do Consórcio"),
    ):
        db.add(liga)
        await db.commit()
        r = await client.delete(f"{BASE}/{item['id']}")
        await _recusa(r, 409, f"Banco em uso em {uso}; troque antes de excluir")
    for linha in (conta, arquivada, cotas[0]):
        await db.delete(linha)
    await db.commit()
    r = await client.delete(f"{BASE}/{item['id']}")
    await _recusa(r, 409, "Banco em uso em 1 cota do Consórcio; troque antes de excluir")
    assert (await client.get(BASE)).json() == [item]
    await db.delete(cotas[1])
    await db.commit()
    assert (await client.delete(f"{BASE}/{item['id']}")).status_code == 204
    assert await db.scalar(select(func.count()).select_from(Banco)) == 0


async def test_trocar_a_empresa_de_banco_em_uso(client, db, admin, empresas):
    item = await _banco(client, empresas["alfa"])
    rota, troca = f"{BASE}/{item['id']}", {"company_id": empresas["beta"]}
    # Ligado só ao Consórcio: pode.
    db.add(FinanceiroConsorcio(emp="x", banco_id=item["id"]))
    await db.commit()
    assert (await client.patch(rota, json=troca)).json()["empresa"] == "Beta"
    item = (await client.patch(rota, json={"company_id": empresas["alfa"]})).json()

    arquivada = await _loja(db, admin, banco_id=item["id"], archived_at=datetime.now(UTC))
    frase = "Banco em uso em {}; a empresa não pode mudar"
    await _recusa(await client.patch(rota, json=troca), 409, frase.format("1 conta"))
    await _loja(db, admin, banco_id=item["id"])
    tudo = troca | {"banco": "Outro"}
    await _recusa(await client.patch(rota, json=tudo), 409, frase.format("2 contas"))
    await db.delete(arquivada)
    await db.commit()
    await _recusa(await client.patch(rota, json=troca), 409, frase.format("1 conta"))
    assert (await client.get(BASE)).json() == [item]
    # A mesma empresa, ou outro campo, continua passando.
    r = await client.patch(rota, json={"company_id": empresas["alfa"], "banco": "Itaú SA"})
    assert (r.status_code, r.json()["banco"]) == (200, "Itaú SA")


async def test_opcoes_da_conta(client, db, admin, empresas):
    itau = await _banco(client, empresas["alfa"])
    agora = await _banco(client, empresas["alfa"], "ágora")
    itau_2 = await _banco(client, empresas["alfa"], "ITAÚ", "0002")
    await _banco(client, empresas["beta"], "Bradesco")
    await _banco(client, empresas["sem"], "Caixa")
    certas = [{"id": x["id"], "banco": x["banco"]} for x in (agora, itau, itau_2)]
    for cnpj, arquivada, esperado in (
        ("12.345.678/0001-95", None, certas),
        (f"  {CNPJ_A}", datetime.now(UTC), certas),
        ("11.222.333/0001-81", None, []),  # nenhuma empresa com ele
        (None, None, []),
        ("", None, []),
        ("—", None, []),
        ("../-", None, []),
    ):
        loja = await _loja(db, admin, cnpj=cnpj, archived_at=arquivada)
        r = await client.get(f"{BASE}/opcoes", params={"conta": str(loja.id)})
        assert (r.status_code, r.json()) == (200, esperado), cnpj
        assert [str(b.id) for b in await bancos_do_cnpj(db, cnpj)] == [x["id"] for x in esperado]
    for inexistente in (str(uuid4()), "x", ""):
        r = await client.get(f"{BASE}/opcoes", params={"conta": inexistente})
        await _recusa(r, 404, "Conta não encontrada")


async def test_opcoes_da_conta_pedem_lojas_info_e_a_equipe(
    client, db, admin, empresas, make_user, auth_as
):
    item = await _banco(client, empresas["alfa"])
    da_101 = {"conta": str((await _loja(db, admin, cnpj=CNPJ_A, sales_team=101)).id)}
    da_102 = {"conta": str((await _loja(db, admin, cnpj=CNPJ_A, sales_team=102)).id)}
    vendedor = await make_user(permissions={"lojas_info": {"view": True}})
    vendedor.sales_teams = [101]
    await db.commit()
    auth_as(vendedor)
    r = await client.get(f"{BASE}/opcoes", params=da_101)
    assert r.json() == [{"id": item["id"], "banco": "Itaú"}]
    r = await client.get(f"{BASE}/opcoes", params=da_102)
    await _recusa(r, 404, "Conta não encontrada")
    r = await client.get(f"{BASE}/opcoes", params={"para": "consorcio"})
    assert (r.status_code, r.json()["detail"]["resource"]) == (403, "financeiro_consorcio")


async def test_opcoes_do_consorcio(client, db, admin, empresas, make_user, auth_as):
    linhas = [
        await _banco(client, empresas[e], b)
        for e, b in (("beta", "Itaú"), ("alfa", "itaú"), ("sem", "Bradesco"))
    ]
    esperado = [{k: linhas[i][k] for k in ("id", "banco", "empresa")} for i in (2, 1, 0)]
    loja = await _loja(db, admin, cnpj=CNPJ_A)
    assert (await client.get(f"{BASE}/opcoes?para=consorcio")).json() == esperado
    auth_as(await make_user(permissions={"financeiro_consorcio": {"view": True}}))
    assert (await client.get(f"{BASE}/opcoes?para=consorcio")).json() == esperado
    r = await client.get(f"{BASE}/opcoes", params={"conta": str(loja.id)})
    assert (r.status_code, r.json()["detail"]["resource"]) == (403, "lojas_info")


async def test_opcoes_com_parametro_errado(client, db, admin):
    for params in (
        {},
        {"conta": str(uuid4()), "para": "consorcio"},
        {"para": "contas"},
        {"para": ""},
        {"conta": str(uuid4()), "para": "x"},
    ):
        r = await client.get(f"{BASE}/opcoes", params=params)
        assert r.status_code == 400, params


async def test_sem_login(client):
    for rota in (BASE, f"{BASE}/opcoes?para=consorcio"):
        assert (await client.get(rota)).status_code == 401
