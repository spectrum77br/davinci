"""M-1076 (17/12/2026, Prévia 185 lote 2 parte 8): a Auditoria de pedidos devolve o nº do
pedido NA PLATAFORMA (e o código da loja) e acha o registro pelos dois números.

O registro continua com a chave de hoje (pedido_bling). Sem o pedido no espelho (ou sem
nº da plataforma, como o balcão), os dois campos novos vêm null e nada some da lista.
"""

from __future__ import annotations

import pytest

from app.models import BlingOrder, MargemAudit, StoreInfo


async def _pedir(client, dono, **params):
    from app.deps.auth import require_owner
    from app.main import app

    app.dependency_overrides[require_owner] = lambda: dono
    try:
        r = await client.get("/api/margem-audit", params=params)
    finally:
        app.dependency_overrides.pop(require_owner, None)
    assert r.status_code == 200, r.text
    return r.json()


async def _cenario(db, make_user):
    dono = await make_user()
    db.add(
        StoreInfo(
            user_id=dono.id, platform="Shopee", account_name="loja teste", bling_store_id="7001"
        )
    )
    # Dois itens do mesmo pedido = duas linhas no espelho (não pode duplicar a auditoria).
    for item in (0, 1):
        db.add(
            BlingOrder(
                numero="314711",
                numeroloja="2612162AWPSD54",
                loja="7001",
                item_index=item,
                item_codigo=f"sku{item}",
                situacao="6",
            )
        )
    # Balcão: no espelho, mas sem nº da plataforma.
    db.add(BlingOrder(numero="313800", numeroloja=None, loja=None, situacao="6"))
    db.add(MargemAudit(acao="situacao", pedido_bling="314711", origem="teste"))
    db.add(MargemAudit(acao="saldo_final", pedido_bling="314711", origem="teste"))
    db.add(MargemAudit(acao="situacao", pedido_bling="313800", origem="teste"))
    db.add(MargemAudit(acao="situacao", pedido_bling="999001", origem="teste"))
    await db.commit()
    return dono


@pytest.mark.asyncio
async def test_devolve_o_numero_da_plataforma_e_a_loja(client, db, make_user):
    dono = await _cenario(db, make_user)
    corpo = await _pedir(client, dono)
    assert corpo["total"] == 4
    assert len(corpo["items"]) == 4  # os dois itens no espelho não duplicam a linha
    por_acao = {(x["pedido_bling"], x["acao"]): x for x in corpo["items"]}
    for acao in ("situacao", "saldo_final"):
        x = por_acao[("314711", acao)]
        assert x["pedido_plataforma"] == "2612162AWPSD54"
        assert x["plataforma"] == "shopee"  # minúsculas, a tela normaliza
    balcao = por_acao[("313800", "situacao")]
    assert balcao["pedido_plataforma"] is None and balcao["plataforma"] is None
    fora = por_acao[("999001", "situacao")]
    assert fora["pedido_plataforma"] is None and fora["plataforma"] is None


@pytest.mark.asyncio
async def test_busca_pelos_dois_numeros_da_o_mesmo(client, db, make_user):
    dono = await _cenario(db, make_user)
    pela_plataforma = await _pedir(client, dono, pedido_bling="2612162AWPSD54")
    pelo_antigo = await _pedir(client, dono, pedido_bling="314711")
    assert pela_plataforma["total"] == pelo_antigo["total"] == 2
    ids = lambda c: sorted(x["id"] for x in c["items"])  # noqa: E731
    assert ids(pela_plataforma) == ids(pelo_antigo)
    assert {x["pedido_bling"] for x in pela_plataforma["items"]} == {"314711"}
    assert {x["pedido_plataforma"] for x in pela_plataforma["items"]} == {"2612162AWPSD54"}
    # O balcão continua achado pelo nº que tem; número que não existe não acha nada.
    assert (await _pedir(client, dono, pedido_bling="313800"))["total"] == 1
    assert (await _pedir(client, dono, pedido_bling="NAOEXISTE"))["total"] == 0
