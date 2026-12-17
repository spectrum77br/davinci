"""M-982 (Prévia 173, Parte C1; revisão de 16/12/2026): a cerca dos centros de custo na Compras
confere a categoria EFETIVA das rotas que gravam e as marcas do Kit.

O texto da M-982: "Compras: TODAS as rotas de routers/importacao.py com ?categoria= [...] e as que
gravam; de fora → 403". O defeito achado na revisão: a dependência `_cerca_dos_centros` só
conferia a categoria quando a chave vinha no corpo. Sem ela, o POST /lote_ajuste gravava no
padrão do modelo ('celular') e o POST /products, /lotes e /resumo em 'mala' — quem só tinha Mala
gravava um ajuste de frete no Celular. Também ficavam sem conferência:
- o /kit/mark/{mark_id}/resync e o /resync-pricing (a marca do Kit tem categoria);
- a variação do PUT /kit/mark (respondia o 422 do cruzamento, não o 403);
- o corpo JSON com Content-Type em outra caixa ('Application/JSON') ou sem Content-Type, que o
  FastAPI lê como JSON e a cerca não lia.

A tela sempre manda a categoria: nada muda para ela. O administrador e quem não tem centro marcado
(users.centros_custo NULL) gravam como antes, no padrão de cada rota.
Só dados de teste; nenhuma rede (nenhum caso chega a enfileirar no Bling).
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import func, select

from app.models import (
    CentroCusto,
    ImportKitBase,
    ImportKitMark,
    ImportKitVariation,
    ImportLote,
    ImportProduct,
    ImportResumo,
    Segment,
    UserRole,
)
from app.services import centro_custo_acesso as cca

pytestmark = pytest.mark.asyncio

FORA = {"detail": {"code": cca.CODE_FORA, "message": cca.MSG_FORA}}
COMPRAS = {"importacao": {"view": True, "edit": True}}
AJUSTE = {"transportadora": "Rápido", "abertura": "2026-12-16", "saldo": "10"}


@pytest_asyncio.fixture
async def cena(db, make_user):
    """As raízes Celular, Eletro e Mala, os centros fixos ligados a elas e o Insumos sem raiz (com
    ele, "só Mala" não é "todos os centros"); quem só tem Mala, quem só tem Celular e quem não tem
    centro marcado (NULL)."""
    admin = await make_user(role=UserRole.ADMIN)
    raiz = {
        s: Segment(name=n, slug=s, sort_order=i)
        for i, (n, s) in enumerate((("Celular", "celular"), ("Mala", "mala"), ("Eletro", "eletro")))
    }
    db.add_all(raiz.values())
    await db.flush()
    centro = {s: CentroCusto(nome=r.name, segment_id=r.id, fixo=True) for s, r in raiz.items()}
    centro["insumos"] = CentroCusto(nome="Insumos")
    db.add_all(centro.values())
    await db.commit()

    async def pessoa(*nomes):
        u = await make_user(role=UserRole.USER, permissions=COMPRAS)
        u.centros_custo = [str(centro[n].id) for n in nomes] if nomes else None
        await db.commit()
        return u

    return SimpleNamespace(
        admin=admin,
        mala=await pessoa("mala"),
        celular=await pessoa("celular"),
        sem_centro=await pessoa(),
    )


async def _quantas(db, modelo, **filtro) -> int:
    consulta = select(func.count()).select_from(modelo)
    for coluna, valor in filtro.items():
        consulta = consulta.where(getattr(modelo, coluna) == valor)
    return int(await db.scalar(consulta))


# ─────────────────────────────────────────────── a categoria padrão do corpo


async def test_lote_ajuste_sem_categoria_confere_o_padrao_celular(db, client, auth_as, cena):
    """O cenário da revisão: só Mala, POST /lote_ajuste sem categoria → antes 201 gravado no
    Celular; agora 403 e nada gravado. Com a categoria dela (o que a tela manda), grava."""
    auth_as(cena.mala)
    r = await client.post("/api/importacao/lote_ajuste", json=AJUSTE)
    assert (r.status_code, r.json()) == (403, FORA)
    assert await _quantas(db, ImportResumo) == 0
    r = await client.post("/api/importacao/lote_ajuste", json={**AJUSTE, "categoria": "mala"})
    assert r.status_code == 201, r.text
    assert r.json()["categoria"] == "mala"
    # Quem só tem Celular grava no padrão (é a categoria dela).
    auth_as(cena.celular)
    r = await client.post("/api/importacao/lote_ajuste", json=AJUSTE)
    assert r.status_code == 201, r.text
    assert r.json()["categoria"] == "celular"


@pytest.mark.parametrize(
    ("rota", "corpo", "modelo"),
    [
        ("/products", {"sku": "b777"}, ImportProduct),
        ("/lotes", {"nome": "L-novo", "abertura": "2026-12-16"}, ImportLote),
        ("/resumo", {"data": "2026-12-16", "saldo": "5"}, ImportResumo),
    ],
)
async def test_rotas_que_gravam_em_mala_sem_categoria(
    db, client, auth_as, cena, rota, corpo, modelo
):
    """POST /products, /lotes e /resumo sem categoria gravam em 'mala': só Celular → 403 e nada
    gravado; só Mala → 201 em 'mala'; com 'celular' escrito, a de Celular grava."""
    url = f"/api/importacao{rota}"
    auth_as(cena.celular)
    r = await client.post(url, json=corpo)
    assert (r.status_code, r.json()) == (403, FORA), rota
    assert await _quantas(db, modelo) == 0
    r = await client.post(url, json={**corpo, "categoria": "celular"})
    assert r.status_code == 201, r.text
    auth_as(cena.mala)
    r = await client.post(url, json=corpo)
    assert r.status_code == 201, r.text
    assert r.json()["categoria"] == "mala"
    assert await _quantas(db, modelo, categoria="mala") == 1
    assert await _quantas(db, modelo, categoria="celular") == 1


async def test_sem_centro_e_administrador_gravam_no_padrao_como_antes(db, client, auth_as, cena):
    """Quem não tem centro marcado (NULL) e o administrador: sem categoria, o padrão de cada rota,
    como hoje."""
    for quem in (cena.sem_centro, cena.admin):
        auth_as(quem)
        r = await client.post("/api/importacao/lote_ajuste", json=AJUSTE)
        assert (r.status_code, r.json()["categoria"]) == (201, "celular"), r.text
        r = await client.post(
            "/api/importacao/lotes", json={"nome": "L-x", "abertura": "2026-12-16"}
        )
        assert (r.status_code, r.json()["categoria"]) == (201, "mala"), r.text
        r = await client.post("/api/importacao/products", json={"sku": f"b{quem.id.hex[:6]}"})
        assert (r.status_code, r.json()["categoria"]) == (201, "mala"), r.text
    assert await _quantas(db, ImportResumo, categoria="celular") == 2


async def test_corpo_json_em_outra_caixa_ou_sem_content_type(db, client, auth_as, cena):
    """O FastAPI lê o corpo como JSON com 'Application/JSON' (e, fora do modo estrito, sem
    Content-Type): a cerca lê nos mesmos casos — antes ela só procurava "json" em minúsculas."""
    auth_as(cena.mala)
    corpo = json.dumps({"nome": "L-cel", "abertura": "2026-12-16", "categoria": "celular"})
    r = await client.post(
        "/api/importacao/lotes",
        content=corpo,
        headers={"Content-Type": "Application/JSON; charset=UTF-8"},
    )
    assert (r.status_code, r.json()) == (403, FORA)
    r = await client.post("/api/importacao/lotes", content=corpo)
    assert "content-type" not in r.request.headers
    assert (r.status_code, r.json()) == (403, FORA)
    assert await _quantas(db, ImportLote) == 0
    # A de Mala com a caixa diferente grava (o FastAPI leu o JSON).
    r = await client.post(
        "/api/importacao/lotes",
        content=json.dumps({"nome": "L-mala", "abertura": "2026-12-16", "categoria": "mala"}),
        headers={"Content-Type": "Application/JSON"},
    )
    assert (r.status_code, r.json()["categoria"]) == (201, "mala"), r.text


# ─────────────────────────────────────────────── as marcas do Kit


async def test_kit_resync_e_variacao_de_outra_categoria(db, client, auth_as, cena):
    """/kit/mark/{mark_id}/resync e /resync-pricing: a marca de Celular → 403 para quem só tem
    Mala; a dela responde como antes. PUT /kit/mark com a variação de Celular → 403."""
    base_cel = ImportKitBase(categoria="celular", sku_base="dg900", ordem=1)
    var_cel = ImportKitVariation(categoria="celular", code="c1", label="C1", ordem=1)
    base_mala = ImportKitBase(categoria="mala", sku_base="b005", ordem=1)
    var_mala = ImportKitVariation(categoria="mala", code="8", label="8", ordem=1)
    db.add_all([base_cel, var_cel, base_mala, var_mala])
    await db.flush()
    # bling_product_id preenchido: o /resync responde sem enfileirar nada.
    marca_cel = ImportKitMark(
        categoria="celular", base_id=base_cel.id, variation_id=var_cel.id, bling_product_id=11
    )
    marca_mala = ImportKitMark(
        categoria="mala", base_id=base_mala.id, variation_id=var_mala.id, bling_product_id=22
    )
    db.add_all([marca_cel, marca_mala])
    await db.commit()

    auth_as(cena.mala)
    for fim in ("resync", "resync-pricing"):
        r = await client.post(f"/api/importacao/kit/mark/{marca_cel.id}/{fim}")
        assert (r.status_code, r.json()) == (403, FORA), fim
    r = await client.post(f"/api/importacao/kit/mark/{marca_mala.id}/resync")
    assert (r.status_code, r.json()["id"]) == (200, str(marca_mala.id)), r.text
    # Id que não existe: a rota responde o 404 de sempre.
    r = await client.post(f"/api/importacao/kit/mark/{base_cel.id}/resync")
    assert r.status_code == 404
    r = await client.put(
        "/api/importacao/kit/mark",
        json={"base_id": str(base_mala.id), "variation_id": str(var_cel.id), "marked": True},
    )
    assert (r.status_code, r.json()) == (403, FORA)

    # Administrador: como antes (o cruzamento Mala × Celular é o 422 de sempre).
    auth_as(cena.admin)
    r = await client.post(f"/api/importacao/kit/mark/{marca_cel.id}/resync")
    assert r.status_code == 200, r.text
    r = await client.put(
        "/api/importacao/kit/mark",
        json={"base_id": str(base_mala.id), "variation_id": str(var_cel.id), "marked": True},
    )
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "kit_categoria_mismatch")
