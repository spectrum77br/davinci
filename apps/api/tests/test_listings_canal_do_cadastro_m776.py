"""M-776 (12/12/2026): Produtos › Anúncios — o filtro "todos canais" mostra o cadastro de
Plataforma inteiro (M-756). Canal do cadastro sem integração (AliExpress, Netshoes, Site,
plataforma nova) não tem anúncio: GET /api/listings?platform=<ele> devolve lista vazia (antes
400 invalid_platform). Os canais de sempre filtram como antes; código fora do cadastro continua
recusado."""

from __future__ import annotations

import pytest

from app.models import Listing, Plataforma
from app.services import plataformas as svc
from tests.test_listings_router import _listing, _make_integration, user_full  # noqa: F401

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


@pytest.fixture(autouse=True)
def _sem_leitura_guardada(monkeypatch):
    monkeypatch.setattr(svc, "_ultima", None)


async def test_canal_do_cadastro_sem_integracao_da_lista_vazia(client, auth_as, db, user_full):  # noqa: F811
    for ordem, (codigo, nome) in enumerate([*ONZE, ("kabum", "KaBuM")], 1):
        db.add(Plataforma(codigo=codigo, nome=nome, ordem=ordem))
    integ = await _make_integration(db, user_full)
    db.add(_listing(user_full.id, integ.id, sku="ABC", title="alpha"))
    await db.commit()
    auth_as(user_full)

    r = await client.get("/api/listings", params={"platform": "shopee"})
    assert r.status_code == 200, r.text
    assert [i["title"] for i in r.json()["items"]] == ["alpha"]
    for canal in ("aliexpress", "netshoes", "site", "kabum"):
        r = await client.get("/api/listings", params={"platform": canal})
        assert r.status_code == 200, (canal, r.text)
        corpo = r.json()
        assert corpo["items"] == [] and corpo["total"] == 0, canal
        # Os cartões contam o conjunto do departamento, sem o filtro (como antes).
        assert corpo["resumo"]["total"] == 1
    r = await client.get("/api/listings", params={"platform": "naoexiste"})
    assert r.status_code == 400
    assert r.json()["detail"]["code"] == "invalid_platform"
    assert len((await db.execute(Listing.__table__.select())).all()) == 1
