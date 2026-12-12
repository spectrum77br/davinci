"""M-757 e M-780 (Prévia 144, 12/12/2026) — Contas, Empresas e Celular seguem o cadastro de
plataformas (Cadastros › Contas › Plataforma, a base M-756). O servidor:

- M-757: as grades de Cadastros › Empresas (GET /api/companies/grid) e de Cadastros › Contas ›
  Celular/E-mail/Servidor (GET /api/cadastros/grid) têm uma coluna por plataforma do cadastro, na
  ordem dele; plataforma incluída = coluna nova, com o "+" em cada empresa (entra liberada nas
  empresas, e a conta dela grava); conta de um código fora do cadastro continua com a coluna dela;
- M-780 item 1: o texto dos vínculos do Excluir selecionadas usa o Nome do cadastro ("AliExpress",
  "TikTok"), na ordem do cadastro; renomear com a janela aberta faz o Excluir recusar;
- M-780 item 2: o nome no proxy do "Usar este IP no celular" = o Nome do cadastro ("mercadolivre"
  vale ml), e as 11 saem iguais às de antes;
- M-780 item 3: a empresa nova nasce com todas as plataformas do cadastro daquele momento.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.ip_celular import servico as ipcel
from app.models import (
    Cadastro,
    CadastroStore,
    CadastroTipo,
    Company,
    Marketplace,
    Plataforma,
    Store,
    StoreInfo,
    StoreStatus,
    UserRole,
)
from app.routers.cadastros import texto_vinculos
from app.schemas.companies import CadastroGridStoreCell
from app.services import plataformas as svc

pytestmark = pytest.mark.asyncio

ONZE = [
    ("ml", "ML"),
    ("shopee", "Shopee"),
    ("amazon", "Amazon"),
    ("aliexpress", "AliExpress"),
    ("temu", "Temu"),
    ("tiktok", "TikTok"),
    ("shein", "Shein"),
    ("magalu", "Magalu"),
    ("carrefour", "Carrefour"),
    ("netshoes", "Netshoes"),
    ("site", "Site"),
]
CODIGOS = [c for c, _ in ONZE]
EXCLUIR = "/api/cadastros/excluir-varios"


@pytest.fixture(autouse=True)
def _sem_leitura_guardada(monkeypatch):
    monkeypatch.setattr(svc, "_ultima", None)


@pytest.fixture
async def cadastro(db):
    """O cadastro como a 0617 semeia."""
    for ordem, (codigo, nome) in enumerate(ONZE, 1):
        db.add(Plataforma(codigo=codigo, nome=nome, ordem=ordem))
    await db.commit()


@pytest.fixture
async def admin(make_user, auth_as):
    u = await make_user(role=UserRole.ADMIN)
    auth_as(u)
    return u


async def _incluir(client, nome: str) -> str:
    r = await client.post("/api/plataformas", json={"nome": nome})
    assert r.status_code == 201, r.text
    return r.json()["codigo"]


# ─────────────────────────────────────────── M-757: Empresas


async def test_empresas_uma_coluna_por_plataforma_do_cadastro_e_a_nova_com_o_mais(
    client, cadastro, admin, db
):
    acme = await client.post("/api/companies", json={"razao_social": "ACME", "apelido": "acme"})
    assert acme.status_code == 201, acme.text
    acme_id = acme.json()["id"]
    g = (await client.get("/api/companies/grid")).json()
    assert g["marketplaces"] == CODIGOS, "as mesmas 11 colunas de hoje, na ordem do cadastro"

    # Plataforma nova no cadastro = coluna nova, no fim; a empresa que já existia a recebe liberada
    # (o "+", não o "×" de bloqueada) e a conta dela grava.
    codigo = await _incluir(client, "Mercado Pago")
    g = (await client.get("/api/companies/grid")).json()
    assert g["marketplaces"] == [*CODIGOS, "mercadopago"]
    linha = next(x for x in g["rows"] if x["company"]["id"] == acme_id)
    assert linha["stores"]["mercadopago"] is None
    assert "mercadopago" in linha["company"]["enabled_marketplaces"]
    r = await client.post(
        "/api/stores", json={"company_id": acme_id, "marketplace": codigo, "status": "active"}
    )
    assert r.status_code == 201, r.text
    assert r.json()["marketplace"] == "mercadopago"
    g = (await client.get("/api/companies/grid")).json()
    linha = next(x for x in g["rows"] if x["company"]["id"] == acme_id)
    assert linha["stores"]["mercadopago"]["status"] == "active"
    # Código fora do cadastro e fora dos 11 continua recusado, como antes.
    r = await client.post("/api/stores", json={"company_id": acme_id, "marketplace": "xyz"})
    assert r.status_code == 400 and r.json()["detail"]["code"] == "marketplace_invalid"
    # Bloqueada pela empresa (o "×"), a conta da plataforma nova não grava, como as outras.
    r = await client.patch(f"/api/companies/{acme_id}", json={"enabled_marketplaces": CODIGOS})
    assert r.status_code == 200, r.text
    outra = await client.post("/api/companies", json={"razao_social": "B", "apelido": "b"})
    r = await client.patch(
        f"/api/companies/{outra.json()['id']}", json={"enabled_marketplaces": CODIGOS}
    )
    r = await client.post(
        "/api/stores", json={"company_id": outra.json()["id"], "marketplace": codigo}
    )
    assert r.status_code == 403 and r.json()["detail"]["code"] == "marketplace_not_enabled"


async def test_incluir_libera_so_quem_nao_tem_e_nao_mexe_no_resto(client, cadastro, admin, db):
    db.add(Company(razao_social="X", apelido="x", enabled_marketplaces=["ml", "shopee"]))
    db.add(Company(razao_social="Y", apelido="y", enabled_marketplaces=["ml", "novaloja"]))
    await db.commit()
    await _incluir(client, "Nova Loja")
    db.expire_all()
    por = {c.apelido: c.enabled_marketplaces for c in (await db.execute(select(Company))).scalars()}
    assert por == {"x": ["ml", "shopee", "novaloja"], "y": ["ml", "novaloja"]}


async def test_empresa_nova_nasce_com_todas_as_plataformas_do_cadastro(client, cadastro, admin):
    r = await client.post("/api/companies", json={"razao_social": "A", "apelido": "a"})
    assert r.json()["enabled_marketplaces"] == CODIGOS, "sem plataforma nova: as 11 de hoje"
    await _incluir(client, "Mercado Pago")
    r = await client.post("/api/companies", json={"razao_social": "B", "apelido": "b"})
    assert r.json()["enabled_marketplaces"] == [*CODIGOS, "mercadopago"]


async def test_conta_de_codigo_fora_do_cadastro_continua_com_a_coluna(client, cadastro, admin, db):
    await _incluir(client, "Antiga")
    empresa = Company(razao_social="Z", apelido="z")
    db.add(empresa)
    await db.flush()
    db.add(Store(company_id=empresa.id, marketplace="antiga", status=StoreStatus.ACTIVE))
    await db.commit()
    # O cadastro perdeu a linha (só a leitura: a exclusão de verdade fica bloqueada com conta).
    await db.execute(Plataforma.__table__.delete().where(Plataforma.codigo == "antiga"))
    await db.commit()
    g = (await client.get("/api/companies/grid")).json()
    assert g["marketplaces"] == [*CODIGOS, "antiga"], "nada some"
    linha = next(x for x in g["rows"] if x["company"]["apelido"] == "z")
    assert linha["stores"]["antiga"]["status"] == "active"


# ─────────────────────────────────────────── M-757: Celular (a grade de cadastros)


async def test_celular_uma_coluna_por_plataforma_do_cadastro(client, cadastro, admin, db):
    g = (await client.get("/api/cadastros/grid")).json()
    assert g["marketplaces"] == CODIGOS
    await _incluir(client, "Mercado Pago")
    fone = Cadastro(tipo=CadastroTipo.FONE, codigo="11900000001", label="T")
    empresa = Company(razao_social="W", apelido="w")
    db.add_all([fone, empresa])
    await db.flush()
    loja = Store(company_id=empresa.id, marketplace="mercadopago", status=StoreStatus.ACTIVE)
    db.add(loja)
    await db.flush()
    db.add(CadastroStore(cadastro_id=fone.id, store_id=loja.id))
    await db.commit()
    g = (await client.get("/api/cadastros/grid")).json()
    assert g["marketplaces"] == [*CODIGOS, "mercadopago"]
    linha = next(x for x in g["rows"] if x["cadastro"]["id"] == str(fone.id))
    assert [c["company_apelido"] for c in linha["cells"]["mercadopago"]] == ["w"]
    assert all(linha["cells"][c] == [] for c in CODIGOS)
    # Os livres da coluna nova (a janela do "+"): o código do cadastro vale; fora dele, 400.
    r = await client.get(
        "/api/cadastros/available", params={"tipo": "fone", "marketplace": "mercadopago"}
    )
    assert r.status_code == 200, r.text
    r = await client.get("/api/cadastros/available", params={"tipo": "fone", "marketplace": "xyz"})
    assert r.status_code == 400 and r.json()["detail"]["code"] == "marketplace_invalid"


# ─────────────────────────────────────────── M-780 item 1: o Excluir


async def test_excluir_diz_o_nome_do_cadastro_na_ordem_dele(client, cadastro, admin, db):
    email = Cadastro(tipo=CadastroTipo.EMAIL, codigo="t@davinci-test.com", label="T")
    tk = Company(razao_social="X", apelido="x")
    ali = Company(razao_social="J", apelido="jlas2")
    db.add_all([email, tk, ali])
    await db.flush()
    lojas = [
        Store(company_id=tk.id, marketplace=Marketplace.TIKTOK, status=StoreStatus.ACTIVE),
        Store(company_id=ali.id, marketplace=Marketplace.ALIEXPRESS, status=StoreStatus.ACTIVE),
    ]
    db.add_all(lojas)
    await db.flush()
    db.add_all([CadastroStore(cadastro_id=email.id, store_id=s.id) for s in lojas])
    await db.commit()
    eid = str(email.id)
    conf = await client.post(EXCLUIR, json={"tipo": "email", "ids": [eid], "so_conferir": True})
    vistos = conf.json()["detalhes"]
    assert vistos == {eid: "AliExpress jlas2, TikTok x"}, "antes: 'Aliexpress jlas2, Tik tok x'"
    # Renomear com a janela aberta: o Excluir recusa ("Os vínculos mudaram…"), como hoje.
    r = await client.patch("/api/plataformas/tiktok", json={"nome": "TikTok Shop"})
    assert r.status_code == 200, r.text
    r = await client.post(
        EXCLUIR, json={"tipo": "email", "ids": [eid], "confirmados": [eid], "vistos": vistos}
    )
    assert r.json()["recusados"][0]["motivo"].startswith("Os vínculos mudaram")
    assert (await db.execute(select(Cadastro.id))).scalars().all(), "não excluiu"
    conf = await client.post(EXCLUIR, json={"tipo": "email", "ids": [eid], "so_conferir": True})
    assert conf.json()["detalhes"] == {eid: "AliExpress jlas2, TikTok Shop x"}


async def test_texto_dos_vinculos_codigo_fora_do_cadastro_no_fim_com_o_codigo(db, cadastro):
    lista = await svc.plataformas_do_cadastro(db)

    def cel(nome):
        return [CadastroGridStoreCell(company_apelido=nome, store_status="active")]

    cells = {"xyz": cel("velha"), "tiktok": cel("b"), "ml": cel("a"), "shopee": []}
    assert texto_vinculos(cells, lista) == "ML a, TikTok b, xyz velha"
    assert texto_vinculos({c: [] for c in CODIGOS}, lista) == "sem vínculo"


# ─────────────────────────────────────────── M-780 item 2: o nome no proxy


# Como era (ip_celular/servico.py, o _PLATAFORMAS de antes da M-780).
ANTES = {
    "ml": "ML",
    "mercadolivre": "ML",
    "shopee": "Shopee",
    "amazon": "Amazon",
    "tiktok": "TikTok",
    "temu": "Temu",
    "magalu": "Magalu",
    "shein": "Shein",
    "aliexpress": "AliExpress",
    "carrefour": "Carrefour",
    "netshoes": "Netshoes",
    "site": "Site",
}


async def test_ip_no_celular_nome_do_proxy_igual_ao_de_hoje_e_segue_o_cadastro(db, cadastro, admin):
    empresa = Company(razao_social="ATLAS LTDA", apelido="Atlas")
    db.add(empresa)
    contas = {
        p: StoreInfo(user_id=admin.id, platform=p, account_name="atlas")
        for p in [*ANTES, "iFood", "MercadoLivre"]
    }
    db.add_all(contas.values())
    await db.commit()

    async def nome(p):
        alvo = await ipcel.resolver_alvo(db, company_id=None, store_info_id=contas[p].id)
        assert alvo.empresa.id == empresa.id
        return alvo.nome

    for p, rotulo in ANTES.items():
        assert await nome(p) == f"{rotulo} Atlas", p
    assert await nome("MercadoLivre") == "ML Atlas"
    assert await nome("iFood") == "iFood Atlas", "fora do cadastro: o texto da conta, como antes"
    await db.execute(
        Plataforma.__table__.update().where(Plataforma.codigo == "tiktok").values(nome="Tik Tok BR")
    )
    await db.commit()
    assert await nome("tiktok") == "Tik Tok BR Atlas", "renomeado no cadastro"
