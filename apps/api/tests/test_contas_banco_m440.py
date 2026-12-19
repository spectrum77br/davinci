"""Cadastros › Contas: o banco da conta, só da empresa com o mesmo CNPJ (M-440)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest_asyncio
from sqlalchemy import select, update

from app.models import (
    Banco,
    Company,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    Segment,
    StoreInfo,
    StoreInfoFlex,
    UserRole,
)
from tests.cadastro_conta_financeira import ligacoes

URL = "/api/pricing/store-info"
CNPJ_X, CNPJ_Y = "12345678000195", "98765432000198"
PONTOS_X, PONTOS_Y = "12.345.678/0001-95", "98.765.432/0001-98"
OUTRO_CNPJ = "Esse banco não é da empresa do CNPJ desta conta"
TROCA_CNPJ = "Tire o banco desta conta antes de trocar o CNPJ"


@pytest_asyncio.fixture
async def c(db, make_user, auth_as):
    """O Itaú é da empresa X, o Bradesco da Y e a Caixa de uma empresa sem CNPJ."""
    admin = await make_user(role=UserRole.ADMIN)
    auth_as(admin)
    empresas = [
        Company(razao_social="Xis", apelido="xis", cnpj=CNPJ_X),
        Company(razao_social="Ypsilon", apelido="ypsilon", cnpj=CNPJ_Y),
        Company(razao_social="Zeta", apelido="zeta"),
    ]
    db.add_all(empresas)
    await db.flush()
    bancos = [
        Banco(
            company_id=e.id,
            banco=b,
            agencia="ag-777",
            conta="cc-888",
            nome=b.lower(),
            **await ligacoes(db, b),  # M-1118
        )
        for e, b in zip(empresas, ("Itaú", "Bradesco", "Caixa"), strict=True)
    ]
    db.add_all(bancos)
    await db.commit()
    itau, bradesco, caixa = (str(b.id) for b in bancos)
    return SimpleNamespace(
        admin=admin, itau=itau, bradesco=bradesco, caixa=caixa, empresa_x=empresas[0].id
    )


async def _conta(db, c, cnpj=PONTOS_X, banco=None, platform="ml", **campos) -> str:
    row = StoreInfo(user_id=c.admin.id, platform=platform, cnpj=cnpj, banco_id=banco, **campos)
    db.add(row)
    await db.commit()
    return str(row.id)


async def _patch(client, conta: str, **corpo):
    return await client.patch(f"{URL}/{conta}", json=corpo)


async def _ok(client, conta: str, esperado: tuple, **corpo) -> None:
    """Passa e a resposta, como a lista, mostra (banco_id, banco_nome)."""
    r = await _patch(client, conta, **corpo)
    assert r.status_code == 200, r.text
    for x in (r.json(), (await _lista(client))[conta]):
        assert (x["banco_id"], x["banco_nome"]) == esperado


async def _recusa(client, conta: str, frase: str, **corpo) -> None:
    """400 com a frase e a conta igual, também no campo mandado junto."""
    antes = (await _lista(client))[conta]
    r = await _patch(client, conta, **corpo, observation="não grava")
    assert (r.status_code, r.json()) == (400, {"detail": frase}), corpo
    assert (await _lista(client))[conta] == antes


async def _lista(client, arquivadas: bool = False) -> dict[str, dict]:
    r = await client.get(URL, params={"archived": arquivadas})
    assert r.status_code == 200, r.text
    return {x["id"]: x for x in r.json()}


async def test_lista_mostra_so_o_nome_do_banco(client, db, c, make_user, auth_as):
    agora = datetime.now(UTC)
    contas = {
        await _conta(db, c, banco=banco, archived_at=quando): (quando is not None, banco, nome)
        for quando in (None, agora)
        for banco, nome in ((c.itau, "Itaú"), (None, None))
    }
    lojista = await make_user(permissions={"lojas_info": {"view": True, "edit": True}})
    for usuario in (c.admin, lojista):
        auth_as(usuario)
        for arquivadas in (False, True):
            r = await client.get(URL, params={"archived": arquivadas})
            assert {x["id"]: (arquivadas, x["banco_id"], x["banco_nome"]) for x in r.json()} == {
                i: v for i, v in contas.items() if v[0] is arquivadas
            }
            for segredo in ("ag-777", "cc-888", "xis", "Xis", CNPJ_X):
                assert segredo not in r.text
    r = await _patch(client, next(iter(contas)), banco_id=None)
    assert (r.status_code, r.json()["detail"]["code"]) == (403, "admin_only")


async def test_escolhe_troca_e_tira(client, db, c):
    conta = await _conta(db, c)
    await _ok(client, conta, (c.itau, "Itaú"), banco_id=c.itau)
    await _ok(client, conta, (c.itau, "Itaú"), observation="sem banco_id não mexe")
    await _ok(client, conta, (c.itau, "Itaú"), banco_id=c.itau)
    outro = Banco(
        company_id=c.empresa_x,
        banco="Inter",
        agencia="1",
        conta="2",
        nome="x · inter",
        **await ligacoes(db, "Inter"),
    )
    db.add(outro)
    await db.commit()
    await _ok(client, conta, (str(outro.id), "Inter"), banco_id=str(outro.id))
    await _ok(client, conta, (None, None), banco_id=None)


async def test_so_o_banco_da_empresa_do_cnpj(client, db, c):
    conta = await _conta(db, c)
    for banco in (c.bradesco, c.caixa, str(uuid4())):
        await _recusa(client, conta, OUTRO_CNPJ, banco_id=banco)
    for vazio in (None, "", "—"):
        conta = await _conta(db, c, cnpj=vazio)
        for banco in (c.itau, c.caixa):
            await _recusa(client, conta, OUTRO_CNPJ, banco_id=banco)


async def test_cnpj_e_banco_no_mesmo_pedido(client, db, c):
    """Vale o CNPJ que fica gravado."""
    conta = await _conta(db, c)
    await _recusa(client, conta, OUTRO_CNPJ, cnpj=PONTOS_Y, banco_id=c.itau)
    await _ok(client, conta, (c.bradesco, "Bradesco"), cnpj=PONTOS_Y, banco_id=c.bradesco)
    assert (await _lista(client))[conta]["cnpj"] == PONTOS_Y  # como digitado
    await _recusa(client, conta, OUTRO_CNPJ, cnpj=None, banco_id=c.itau)
    await _ok(client, conta, (c.itau, "Itaú"), cnpj=f" {CNPJ_X}", banco_id=c.itau)


async def test_trocar_o_cnpj_de_conta_com_banco(client, db, c):
    conta = await _conta(db, c, banco=c.itau)
    for cnpj in (PONTOS_Y, None, "", "—"):
        await _recusa(client, conta, TROCA_CNPJ, cnpj=cnpj)
        await _recusa(client, conta, TROCA_CNPJ, cnpj=cnpj, banco_id=c.itau)
    await _ok(client, conta, (c.itau, "Itaú"), cnpj=CNPJ_X)  # só a pontuação
    await _ok(client, conta, (None, None), cnpj=PONTOS_Y, banco_id=None)
    await _ok(client, conta, (None, None), cnpj=PONTOS_X)  # sem banco, troca à vontade


async def test_empresa_que_muda_de_cnpj_nao_mexe_na_conta(client, db, c):
    conta = await _conta(db, c, banco=c.itau)
    await db.execute(update(Company).where(Company.id == c.empresa_x).values(cnpj="1"))
    await db.commit()
    corpo = {"observation": "oi", "cnpj": CNPJ_X, "banco_id": c.itau}
    await _ok(client, conta, (c.itau, "Itaú"), **corpo)


async def test_recusa_nao_grava_o_flex_mandado_junto(client, db, c):
    tipo = ProdutoCadastroTipo(nome="Tag de envio", chave="tag_envio")
    db.add(tipo)
    await db.flush()
    db.add(ProdutoCadastro(tipo_id=tipo.id, nome=".sp"))
    conta = await _conta(db, c, banco=c.itau)
    await _recusa(client, conta, OUTRO_CNPJ, banco_id=c.bradesco, flex_tag=".sp")
    await _recusa(client, conta, TROCA_CNPJ, cnpj=PONTOS_Y, flex_tag=".sp")
    assert (await db.execute(select(StoreInfoFlex))).all() == []


async def test_conta_nova_nasce_sem_banco(client, c):
    r = await client.post(URL, json={"platform": "ml", "cnpj": CNPJ_X, "banco_id": c.itau})
    assert (r.status_code, r.json()["banco_id"], r.json()["banco_nome"]) == (201, None, None)
    assert (await _lista(client))[r.json()["id"]]["banco_id"] is None


async def test_as_outras_rotas_da_conta_trazem_o_banco(client, db, c):
    db.add(Segment(name="Mala", slug="mala"))
    conta = await _conta(db, c, banco=c.itau, platform="site")
    for rota, corpo in (
        ("archive", None),
        ("unarchive", None),
        ("department", {"department": "mala"}),
    ):
        r = await client.post(f"{URL}/{conta}/{rota}", json=corpo)
        assert r.status_code == 200, r.text
        assert (r.json()["banco_id"], r.json()["banco_nome"]) == (c.itau, "Itaú"), rota


async def test_banco_mudando_de_empresa_no_meio(client, db, c):
    """A escolha espera a troca da empresa do banco terminar e confere a empresa nova."""
    conta = await _conta(db, c)
    itau = await db.get(Banco, c.itau, with_for_update=True)
    itau.company_id = await db.scalar(select(Company.id).where(Company.cnpj == CNPJ_Y))
    await db.flush()
    escolha = asyncio.create_task(_patch(client, conta, banco_id=c.itau))
    await asyncio.sleep(0.5)
    assert not escolha.done()
    await db.commit()
    r = await escolha
    assert (r.status_code, r.json()) == (400, {"detail": OUTRO_CNPJ})
