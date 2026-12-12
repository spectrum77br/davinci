"""M-768 (12/12/2026): Vendas › Contas — conta com plataforma incluída no cadastro de Plataforma
(M-756) grava, sai na lista e no filtro, e a grade da Tabela abre com ela.

Antes o servidor só aceitava as plataformas fixas (PricingPlatform) e recusava o resto com
400 invalid_platform. Agora aceita também o código de uma plataforma do cadastro que esteja na
Vendas (o enum do banco já o recebeu na inclusão: services/plataformas.aceitar_codigo_nos_enums).
O Site (fora da Vendas) e código fora do cadastro continuam recusados como antes; as de sempre
gravam como antes (o membro do enum).
"""

from __future__ import annotations

from uuid import UUID

import pytest
from sqlalchemy import select

from app.models import (
    CodigoPlataforma,
    Plataforma,
    PricingAccount,
    PricingPlatform,
    Segment,
    UserRole,
)
from app.services import plataformas as svc
from app.services import store_departments as sd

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
CONTAS = "/api/pricing/accounts"


@pytest.fixture(autouse=True)
def _sem_leitura_guardada(monkeypatch):
    # Cada teste começa sem "a última leitura" de outro (base M-756 e a Vendas).
    monkeypatch.setattr(svc, "_ultima", None)
    monkeypatch.setattr(sd, "_cadastro_lido", None)


@pytest.fixture
async def cenario(db, make_user, auth_as):
    """O cadastro como a 0617 semeia + o Celular; o administrador inclui "KaBuM" pela tela da
    M-756 (o código novo entra nos enums do banco)."""
    for ordem, (codigo, nome) in enumerate(ONZE, 1):
        db.add(Plataforma(codigo=codigo, nome=nome, ordem=ordem))
    db.add(Segment(name="Celular", slug="celular"))
    await db.commit()
    admin = await make_user(role=UserRole.ADMIN)
    auth_as(admin)
    return admin


async def _incluir_kabum(client):
    r = await client.post("/api/plataformas", json={"nome": "KaBuM"})
    assert r.status_code == 201, r.text
    assert r.json()["codigo"] == "kabum"


async def test_plataforma_do_cadastro_grava_conta_e_aparece(client, db, cenario):
    await _incluir_kabum(client)
    r = await client.post(
        CONTAS, json={"name": "loja-k", "platform": "kabum", "department": "celular"}
    )
    assert r.status_code == 201, r.text
    conta = r.json()
    assert conta["platform"] == "kabum"
    assert conta["department"] == "celular"
    gravada = (
        await db.execute(
            select(PricingAccount)
            .where(PricingAccount.id == UUID(conta["id"]))
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert isinstance(gravada.platform, CodigoPlataforma) and gravada.platform == "kabum"

    # Lista, filtro por plataforma e a grade da Tabela abrem com ela.
    todas = (await client.get(CONTAS, params={"department": "celular"})).json()
    assert [(c["name"], c["platform"]) for c in todas] == [("loja-k", "kabum")]
    r = await client.get(CONTAS, params={"platform": "kabum"})
    assert r.status_code == 200, r.text
    assert [c["id"] for c in r.json()] == [conta["id"]]
    r = await client.get("/api/pricing/grid", params={"department": "celular"})
    assert r.status_code == 200, r.text
    assert [a["platform"] for a in r.json()["accounts"]] == ["kabum"]


async def test_trocar_para_plataforma_do_cadastro_e_voltar(client, db, cenario):
    await _incluir_kabum(client)
    r = await client.post(
        CONTAS, json={"name": "loja-s", "platform": "shopee", "department": "celular"}
    )
    assert r.status_code == 201, r.text
    conta_id = r.json()["id"]
    r = await client.patch(f"{CONTAS}/{conta_id}", json={"platform": "kabum"})
    assert r.status_code == 200, r.text
    assert r.json()["platform"] == "kabum"
    r = await client.patch(f"{CONTAS}/{conta_id}", json={"platform": "shopee"})
    assert r.status_code == 200, r.text
    assert r.json()["platform"] == "shopee"
    gravada = (
        await db.execute(
            select(PricingAccount)
            .where(PricingAccount.id == UUID(conta_id))
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert gravada.platform is PricingPlatform.SHOPEE


async def test_site_e_codigo_fora_do_cadastro_continuam_recusados(client, db, cenario):
    await _incluir_kabum(client)
    for codigo in ("site", "ml", "naoexiste", "KABUM"):
        r = await client.post(
            CONTAS, json={"name": "x", "platform": codigo, "department": "celular"}
        )
        assert r.status_code == 400, (codigo, r.text)
        assert r.json()["detail"]["code"] == "invalid_platform"
    r = await client.get(CONTAS, params={"platform": "naoexiste"})
    assert r.status_code == 400
    assert (await db.execute(select(PricingAccount))).scalars().all() == []


async def test_as_de_sempre_gravam_como_antes_sem_ler_o_cadastro(client, db, cenario, monkeypatch):
    lidas = []
    original = sd.plataformas_do_cadastro

    async def contar(*a, **kw):
        lidas.append(1)
        return await original(*a, **kw)

    monkeypatch.setattr(sd, "plataformas_do_cadastro", contar)
    r = await client.post(
        CONTAS, json={"name": "loja-a", "platform": "amazon", "department": "celular"}
    )
    assert r.status_code == 201, r.text
    assert r.json()["platform"] == "amazon"
    assert lidas == []
    gravada = (await db.execute(select(PricingAccount))).scalar_one()
    assert gravada.platform is PricingPlatform.AMAZON
