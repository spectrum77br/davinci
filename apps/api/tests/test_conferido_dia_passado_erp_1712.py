"""17/12/2026: o ✓ de um dia PASSADO num código que só o ERP tem.

O ERP abre um armazém novo para um produto (as devoluções de 17/12: dg053.pi, dg054.pi, dg087.pi;
os kits dg0xx.pi+a00x.pi) e a cópia do Bling (davinci.products) não ganha linha. No dia passado,
sem fotografia anterior, o POST /api/estoque/check só olhava a cópia: 403 tag_not_allowed para o
código da própria tag da pessoa. Agora vale a régua da observação (`na_cerca`), com o ERP dizendo
que o código existe; fora da tag, ou o que nem o ERP tem, 403 como hoje. O que a cópia tem segue
a régua de sempre, sem perguntar ao ERP. ERP fora = como hoje (403), sem erro novo. O saldo
congelado do código só do ERP fica vazio (nenhum número inventado).

O ERP é o de verdade (erp_local.api.create_app numa base SQLite temporária), ligado por
httpx.ASGITransport, como em test_conferir_movimentacao_1212. Códigos inventados.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import pytest
from sqlalchemy import select

from app.erp_local.api import create_app
from app.models import Product, StockCheck
from app.services import estoque_movimentacao as svc
from app.services import pedidos_estoque_catalogo

BRT = ZoneInfo("America/Sao_Paulo")
EDITA = {"controle_estoque": {"view": True, "edit": True, "delete": False}}
KIT = "dg953.pi+a953.pi"
KIT_MISTO = "x953.pi+y953.ci"  # na cópia: a tag dele pela cópia é ci; pela régua nova, pi


def _host_do_erp() -> str:
    from urllib.parse import urlsplit

    from app.config import get_settings

    return urlsplit(get_settings().erp_interno_url).hostname or ""


@pytest.fixture
def erp(tmp_path, monkeypatch):
    """O ERP de verdade, atrás do portão como na produção."""
    monkeypatch.setenv("ERP_ALLOWED_HOSTS", _host_do_erp())
    monkeypatch.setenv("ERP_TRUST_PROXY", "1")
    app = create_app(tmp_path / "erp.sqlite3")
    base = app.state.erp
    simples = (
        "dg953.pi", "a953.pi", "dg953.ci", "DG957.pi", "dg958.pi",
        "m953.pi", "m953.ci", "x953.pi", "y953.ci",
    )
    for sku in simples:
        base.command("criar-" + sku, "product.create", {"sku": sku, "name": sku, "kind": "simple"})
    for kit, pecas in ((KIT, ("dg953.pi", "a953.pi")), (KIT_MISTO, ("x953.pi", "y953.ci"))):
        base.command(
            "criar-" + kit, "product.create",
            {"sku": kit, "name": kit, "kind": "kit",
             "components": [{"sku": p, "quantity": "1"} for p in pecas]},
        )
    with base.connection() as db:
        # Excluído no ERP: o catálogo nunca devolve o excluído.
        db.execute(
            "INSERT INTO product_details VALUES (?,1,?,'x')", ("dg958.pi", '{"status": "deleted"}')
        )
        db.commit()
    monkeypatch.setattr(svc, "_TRANSPORTE_ERP", httpx.ASGITransport(app=app))
    return base


@pytest.fixture
def leituras(monkeypatch):
    """Os códigos que o ✓ perguntou ao ERP (pedidos_estoque_catalogo.por_sku)."""
    pedidos: list[list[str]] = []
    original = pedidos_estoque_catalogo.por_sku

    async def por_sku(skus):
        pedidos.append(sorted(skus))
        return await original(skus)

    monkeypatch.setattr(pedidos_estoque_catalogo, "por_sku", por_sku)
    return pedidos


async def _pessoa(make_user, db, tags):
    u = await make_user(permissions=EDITA)
    u.stock_tags = list(tags)
    await db.commit()
    return u


async def _copia(db, dono):
    """A cópia do Bling: (sku, saldo, reserva)."""
    for sku, estoque, reserva in (("m953.pi", 5, 1), ("m953.ci", 7, 0), (KIT_MISTO, 2, 0)):
        db.add(Product(
            user_id=dono.id, sku=sku, name=f"Produto {sku}", stock=estoque,
            reserved_stock=reserva, min_stock=0, situacao="A", formato="S",
        ))
    await db.commit()


def _ontem() -> str:
    return (datetime.now(BRT).date() - timedelta(days=1)).isoformat()


async def _conferir(client, sku, conferido=True):
    return await client.post(
        "/api/estoque/check",
        params={
            "section": "estoque", "reference_id": sku, "reference_date": _ontem(),
            "conferido": str(conferido).lower(),
        },
    )


async def _check(db, user, sku) -> StockCheck | None:
    stmt = select(StockCheck).where(
        StockCheck.user_id == user.id, StockCheck.reference_id == sku
    ).execution_options(populate_existing=True)
    return await db.scalar(stmt)


@pytest.mark.asyncio
async def test_dia_passado_codigo_so_do_erp_dentro_da_tag_confere(
    db, client, auth_as, make_user, erp, leituras
):
    paris = await _pessoa(make_user, db, ["pi"])
    await _copia(db, paris)
    auth_as(paris)

    # O armazém novo que o ERP abriu e o kit: aceitos, sem saldo congelado (o ERP não é a cópia).
    for sku in ("dg953.pi", KIT):
        r = await _conferir(client, sku)
        assert r.status_code == 200, (sku, r.text)
        check = await _check(db, paris, sku)
        assert check.conferido is True
        assert (check.saldo_virtual, check.reserved, check.estoque_catalogo) == (None, None, None)
    assert leituras == [["dg953.pi"], [KIT]]

    # Desmarcar também vale.
    assert (await _conferir(client, "dg953.pi", False)).status_code == 200
    assert (await _check(db, paris, "dg953.pi")).conferido is False


@pytest.mark.asyncio
async def test_dia_passado_fora_da_tag_ou_fora_do_erp_continua_403(
    db, client, auth_as, make_user, erp, leituras
):
    paris = await _pessoa(make_user, db, ["pi"])
    await _copia(db, paris)
    auth_as(paris)

    # Fora da tag dela (nem pergunta ao ERP); o que nem o ERP tem; o excluído no ERP; e o código
    # que o ERP só tem com outra grafia (o ✓ guarda o código exato).
    for sku in ("dg953.ci", "m953.ci", "naoexiste.pi", "dg958.pi", "dg957.pi"):
        r = await _conferir(client, sku)
        assert (r.status_code, r.json()["detail"]) == (403, {"code": "tag_not_allowed"}), sku
        assert await _check(db, paris, sku) is None
    assert leituras == [["naoexiste.pi"], ["dg958.pi"], ["dg957.pi"]]


@pytest.mark.asyncio
async def test_dia_passado_codigo_da_copia_segue_como_hoje(
    db, client, auth_as, make_user, erp, leituras
):
    paris = await _pessoa(make_user, db, ["pi"])
    await _copia(db, paris)
    auth_as(paris)

    # Na cópia e na tag: o saldo congelado da cópia, como sempre, sem perguntar ao ERP.
    assert (await _conferir(client, "m953.pi")).status_code == 200
    check = await _check(db, paris, "m953.pi")
    assert (check.saldo_virtual, check.reserved, check.estoque_catalogo) == (5, 1, None)
    # O kit misto que a cópia tem e a régua da cópia deixa de fora: de fora, como hoje, mesmo
    # com o ERP tendo o código.
    r = await _conferir(client, KIT_MISTO)
    assert (r.status_code, r.json()["detail"]) == (403, {"code": "tag_not_allowed"})
    assert leituras == []


@pytest.mark.asyncio
async def test_dia_passado_erp_fora_fica_como_hoje(db, client, auth_as, make_user, monkeypatch):
    paris = await _pessoa(make_user, db, ["pi"])
    await _copia(db, paris)
    auth_as(paris)

    def _fora(request):
        return httpx.Response(503, json={"detail": "fora"})

    def _lixo(request):
        return httpx.Response(200, json={"produtos": [{"sku": "dg953.pi"}]})

    for resposta in (_fora, _lixo):
        monkeypatch.setattr(svc, "_TRANSPORTE_ERP", httpx.MockTransport(resposta))
        r = await _conferir(client, "dg953.pi")
        assert (r.status_code, r.json()["detail"]) == (403, {"code": "tag_not_allowed"})
        assert await _check(db, paris, "dg953.pi") is None
    # A cópia não depende do ERP.
    assert (await _conferir(client, "m953.pi")).status_code == 200
