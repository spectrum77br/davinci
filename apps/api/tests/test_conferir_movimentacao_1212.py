"""12/12/2026 (Eduardo, com foto: "O pessoal dos armazéns não está conseguindo conferir o estoque em
Movimentação").

A lista da Movimentação vem do Controle de Estoque (davinci.products, a cerca de tags de
services/estoque_movimentacao._onde_produtos); o Conferido de HOJE de quem usa o catálogo
(pedidos_estoque_catalogo.usa_catalogo) só aceitava o que o catálogo do ERP devolve. Na produção, o
paris conferiu 49 códigos e parou no a1002.pi (excluído no ERP): 403 tag_not_allowed, e a tela
apagava a lista. Agora o Conferido (um código e o lote) aceita também o que a lista mostra à pessoa,
com o saldo que a lista mostra e sem fotografia do catálogo; fora das tags dela, 403 como sempre.

Os casos são os reais de 12/12 (só leitura na produção): a1002.pi (armazém excluído no ERP),
z2828 e zABS-01 (z sem armazém, excluídos no ERP), a3005.cd (nem existe no ERP). O ERP é o de
verdade (erp_local.api.create_app numa base SQLite temporária), ligado por httpx.ASGITransport.
"""

from __future__ import annotations

import json
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
import pytest
from sqlalchemy import select

from app.erp_local.api import create_app
from app.models import Product, StockCheck, UserRole
from app.services import estoque_movimentacao as svc

BRT = ZoneInfo("America/Sao_Paulo")
EDITA = {"controle_estoque": {"view": True, "edit": True, "delete": False}}


def _host_do_erp() -> str:
    from urllib.parse import urlsplit

    from app.config import get_settings

    return urlsplit(get_settings().erp_interno_url).hostname or ""


@pytest.fixture
def erp(tmp_path, monkeypatch):
    """O ERP de verdade, atrás do portão como na produção, com os códigos como estavam em 12/12."""
    monkeypatch.setenv("ERP_ALLOWED_HOSTS", _host_do_erp())
    monkeypatch.setenv("ERP_TRUST_PROXY", "1")
    app = create_app(tmp_path / "erp.sqlite3")
    base = app.state.erp
    for sku in ("a001.pi", "a001.ci", "a1002.pi", "z2828", "zABS-01"):
        base.command("criar-" + sku, "product.create", {"sku": sku, "name": sku, "kind": "simple"})
    with base.connection() as db:
        # Excluídos no ERP (na produção: a1002 com o armazém .pi "deleted"; z2828 e zABS-01 sem
        # armazém, "deleted"). O catálogo (stock_consult.products) só devolve os ativos.
        for sku in ("a1002.pi", "z2828", "zABS-01"):
            db.execute(
                "INSERT INTO product_details VALUES (?,1,?,'x')",
                (sku, json.dumps({"status": "deleted"})),
            )
        db.commit()
    monkeypatch.setattr(svc, "_TRANSPORTE_ERP", httpx.ASGITransport(app=app))
    return base


async def _pessoa(make_user, db, nome, tags):
    u = await make_user(permissions=EDITA)
    u.name = nome
    u.stock_tags = list(tags)
    await db.commit()
    return u


async def _produtos(db, dono):
    """O Controle de Estoque (o espelho do Bling), de onde a lista sai: (sku, saldo, reserva,
    situação, formato)."""
    for sku, estoque, reserva, situacao, formato in (
        ("a001.pi", 5, 0, "A", "S"),  # no catálogo do ERP
        ("a001.ci", 7, 0, "A", "S"),  # outra tag
        ("a1002.pi", 3, 1, "A", "S"),  # excluído no ERP
        ("z2828", 0, 0, None, None),  # z sem armazém (us), excluído no ERP
        ("zABS-01", 2, 0, "A", "S"),  # z da mala (override), excluído no ERP
        ("a3005.cd", 4, 0, "A", "S"),  # nem existe no ERP
        ("velho.pi", 9, 0, "I", "S"),  # inativo: fora da lista
        ("dg001.pi+a001.pi", 1, 0, "A", "S"),  # kit: fora da lista
    ):
        db.add(
            Product(
                user_id=dono.id, sku=sku, name=f"Produto {sku}", stock=estoque,
                reserved_stock=reserva, min_stock=0, situacao=situacao, formato=formato,
            )
        )
    await db.commit()


def _hoje() -> str:
    return datetime.now(BRT).date().isoformat()


async def _lista(client) -> list[dict]:
    r = await client.get("/api/estoque/movimentacao", params={"de": _hoje(), "ate": _hoje()})
    assert r.status_code == 200, r.text
    return r.json()["data"]


async def _conferir(client, sku, conferido=True):
    return await client.post(
        "/api/estoque/check",
        params={
            "section": "estoque", "reference_id": sku, "reference_date": _hoje(),
            "conferido": str(conferido).lower(),
        },
    )


async def _check(db, user, sku) -> StockCheck | None:
    stmt = select(StockCheck).where(
        StockCheck.user_id == user.id, StockCheck.reference_id == sku
    ).execution_options(populate_existing=True)
    return await db.scalar(stmt)


@pytest.mark.asyncio
async def test_paris_confere_tudo_o_que_a_lista_mostra_inclusive_o_excluido_no_erp(
    db, client, auth_as, make_user, erp
):
    paris = await _pessoa(make_user, db, "paris", ["pi"])
    await _produtos(db, paris)
    auth_as(paris)
    lista = await _lista(client)
    assert [x["sku"] for x in lista] == ["a001.pi", "a1002.pi"]
    # Tudo o que a lista mostra, a pessoa confere (antes: o a1002.pi dava 403 e a tela sumia).
    for linha in lista:
        r = await _conferir(client, linha["sku"])
        assert r.status_code == 200, (linha["sku"], r.text)
    assert all(x["conferido"] for x in await _lista(client))

    # O do catálogo guarda a fotografia do ERP, como antes.
    no_catalogo = await _check(db, paris, "a001.pi")
    assert no_catalogo.estoque_catalogo is not None
    assert no_catalogo.estoque_catalogo["sku"] == "a001.pi"
    # O que só a lista mostra: o saldo que a lista mostra (Saldo 3 + 1, Reserva 1), sem fotografia
    # do catálogo (nada inventado).
    excluido = await _check(db, paris, "a1002.pi")
    assert (excluido.conferido, excluido.saldo_virtual, excluido.reserved) == (True, 3, 1)
    assert excluido.estoque_catalogo is None
    [linha] = [x for x in lista if x["sku"] == "a1002.pi"]
    assert (linha["saldo"], linha["reserva"]) == (4, 1)

    # Desmarcar também vale, e limpa o saldo guardado (como no resto da conferência).
    assert (await _conferir(client, "a1002.pi", False)).status_code == 200
    excluido = await _check(db, paris, "a1002.pi")
    assert (excluido.conferido, excluido.saldo_virtual, excluido.reserved) == (False, None, None)

    # Fora das tags dela, ou fora da lista (inativo, kit, nem existe): 403 como sempre.
    for sku in ("a001.ci", "a3005.cd", "velho.pi", "dg001.pi+a001.pi", "naoexiste.pi"):
        r = await _conferir(client, sku)
        assert (r.status_code, r.json()["detail"]) == (403, {"code": "tag_not_allowed"}), sku
        assert await _check(db, paris, sku) is None


@pytest.mark.asyncio
async def test_z_sem_armazem_e_codigo_ausente_do_erp_na_tag_de_quem_ve(
    db, client, auth_as, make_user, erp
):
    thatcher = await _pessoa(make_user, db, "thatcher", ["us"])
    factor = await _pessoa(make_user, db, "factor", ["mala", "eletro", "cd"])
    await _produtos(db, thatcher)

    auth_as(thatcher)
    assert [x["sku"] for x in await _lista(client)] == ["z2828"]
    assert (await _conferir(client, "z2828")).status_code == 200
    z = await _check(db, thatcher, "z2828")
    assert (z.saldo_virtual, z.reserved, z.estoque_catalogo) == (0, 0, None)
    # O zABS-01 é da mala (override), não dos usados.
    assert (await _conferir(client, "zABS-01")).status_code == 403

    auth_as(factor)
    assert [x["sku"] for x in await _lista(client)] == ["a3005.cd", "zABS-01"]
    for sku in ("a3005.cd", "zABS-01"):
        r = await _conferir(client, sku)
        assert r.status_code == 200, (sku, r.text)
    ausente = await _check(db, factor, "a3005.cd")
    assert (ausente.saldo_virtual, ausente.reserved, ausente.estoque_catalogo) == (4, 0, None)
    assert (await _conferir(client, "z2828")).status_code == 403


@pytest.mark.asyncio
async def test_lote_aceita_a_lista_e_recusa_inteiro_com_codigo_de_fora(
    db, client, auth_as, make_user, erp
):
    paris = await _pessoa(make_user, db, "paris", ["pi"])
    await _produtos(db, paris)
    auth_as(paris)

    async def lote(skus):
        return await client.post(
            "/api/estoque/check/lote", json={"skus": skus, "reference_date": _hoje()}
        )

    # Um só de fora derruba o lote inteiro, sem gravar nada.
    r = await lote(["a001.pi", "a1002.pi", "a001.ci"])
    assert (r.status_code, r.json()["detail"]) == (403, {"code": "tag_not_allowed"})
    assert (await db.scalars(select(StockCheck).where(StockCheck.user_id == paris.id))).all() == []

    r = await lote(["a001.pi", "a1002.pi"])
    assert r.status_code == 200, r.text
    assert r.json() == {"ok": True, "total": 2}
    no_catalogo = await _check(db, paris, "a001.pi")
    assert no_catalogo.conferido and no_catalogo.estoque_catalogo["sku"] == "a001.pi"
    excluido = await _check(db, paris, "a1002.pi")
    assert (excluido.conferido, excluido.saldo_virtual, excluido.reserved) == (True, 3, 1)
    assert excluido.estoque_catalogo is None
    assert all(x["conferido"] for x in await _lista(client))

    # Repetir o lote preserva o primeiro ✓ (o saldo de quando foi conferido).
    produto = await db.scalar(select(Product).where(Product.sku == "a1002.pi"))
    produto.stock = 50
    await db.commit()
    assert (await lote(["a1002.pi"])).status_code == 200
    assert (await _check(db, paris, "a1002.pi")).saldo_virtual == 3


@pytest.mark.asyncio
async def test_administrador_liberado_confere_o_que_a_lista_dele_mostra(
    db, client, auth_as, make_user, erp, monkeypatch
):
    from app.services import erp_acesso

    adm = await make_user(role=UserRole.ADMIN, permissions=EDITA)
    monkeypatch.setattr(erp_acesso, "LIBERADOS_POR_ID", {str(adm.id)})
    await _produtos(db, adm)
    auth_as(adm)
    skus = [x["sku"] for x in await _lista(client)]
    assert skus == ["a001.ci", "a001.pi", "a1002.pi", "a3005.cd", "z2828", "zABS-01"]
    for sku in skus:
        r = await _conferir(client, sku)
        assert r.status_code == 200, (sku, r.text)
    # O que não está na lista de ninguém (inativo) continua recusado.
    assert (await _conferir(client, "velho.pi")).status_code == 403
