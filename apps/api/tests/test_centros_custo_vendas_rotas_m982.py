"""M-982 (revisão de 16/12/2026): a cerca dos centros de custo nas rotas da Vendas além do /grid.

O dono: "coloque dentro do usuario um campo para selecionar qual centro de custo ele pode enxergar,
ele so conseguira ver os produtos do centro de custo que ele tiver acesso". A junção cercou só o
GET /grid e /products; a revisão achou o resto aberto (pessoa só com Mala: GET
/stock-map?department=celular → 200 com os dados e PATCH /products/{linha do Celular} → 200).

A cerca foi para `deps/auth.user_scope` (o lugar natural que o texto apontou): nas linhas da Vendas
(`PricingProduct`), quem tem centros marcados só vê as das raízes dos centros dela — a MESMA régua
do /grid (routers/pricing._folhas_da_cerca). As rotas com `?department=` recusam o de fora (403
centro_nao_permitido) e as gravações em linha de outro centro dão 404 (a linha "não existe") ou 403
(linha que iria para outro centro). Administrador e NULL: tudo como antes. A lista de regras que a
lista de Pedidos lê (POST /api/produto-regras/lista) continua sem a cerca das linhas.
Só dados de teste; nenhuma rede (o ERP do estoque é uma resposta de mentira).
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.deps.auth import centros_marcados, user_scope
from app.models import (
    CentroCusto,
    PricingAccount,
    PricingOverride,
    PricingPlatform,
    PricingProduct,
    Segment,
    StoreInfo,
    UserRole,
)
from app.models.enums import CellStatus
from app.routers.pricing import _folhas_da_cerca, _segment_index
from app.services import centro_custo_acesso as cca
from app.services import estoque_movimentacao as mov

pytestmark = pytest.mark.asyncio

FORA = {"detail": {"code": cca.CODE_FORA, "message": cca.MSG_FORA}}
VENDAS = {
    "tabela_precos": {"view": True, "edit": True, "delete": True},
    "tabela_precos_produtos": {"view": True, "edit": True, "delete": True},
    "tabela_precos_contas": {"view": True, "edit": True},
}
TODAS = ["b005", "cat001", "dg900", "uaf001"]
CELULA = (("cell-status", {"cell_status": "NA"}), ("cell-color", {"cell_color": "red"}))


@pytest_asyncio.fixture
async def cena(db, make_user):
    """As raízes Celular, Mala, Eletro (com centro) e Catálogo (sem centro), cada uma com um tipo;
    o Insumos sem raiz; uma linha da Vendas em cada raiz; uma conta no Celular e uma na Mala, com
    uma célula gravada em cada uma (a linha do mesmo departamento)."""
    admin = await make_user(role=UserRole.ADMIN)
    raiz = {
        s: Segment(name=n, slug=s, sort_order=i)
        for i, (n, s) in enumerate(
            (
                ("Celular", "celular"),
                ("Mala", "mala"),
                ("Eletro", "eletro"),
                ("Catálogo", "catalogo"),
            )
        )
    }
    db.add_all(raiz.values())
    await db.flush()
    folha = {
        s: Segment(name=f"Tipo {s}", slug=f"{s}-tipo", sort_order=0, parent_id=r.id)
        for s, r in raiz.items()
    }
    db.add_all(folha.values())
    centro = {
        "celular": CentroCusto(nome="Celular", segment_id=raiz["celular"].id, fixo=True),
        "eletro": CentroCusto(nome="Eletro", segment_id=raiz["eletro"].id, fixo=True),
        "mala": CentroCusto(nome="Mala", segment_id=raiz["mala"].id, fixo=True),
        "insumos": CentroCusto(nome="Insumos"),
    }
    db.add_all(centro.values())
    await db.flush()
    linha = {
        s: PricingProduct(user_id=admin.id, sku=sku, name=f"Linha {s}", segment_id=folha[s].id)
        for s, sku in (
            ("celular", "dg900"),
            ("mala", "b005"),
            ("eletro", "uaf001"),
            ("catalogo", "cat001"),
        )
    }
    db.add_all(linha.values())
    conta = {
        s: PricingAccount(
            user_id=admin.id,
            name=f"conta-{s}",
            platform=PricingPlatform.SHOPEE,
            segment_id=raiz[s].id,
            commission=Decimal("0.14"),
        )
        for s in ("celular", "mala")
    }
    db.add_all(conta.values())
    await db.flush()
    celula = {
        s: PricingOverride(
            user_id=admin.id,
            pricing_product_id=linha[s].id,
            pricing_account_id=conta[s].id,
            cell_status=CellStatus.AUTO,
        )
        for s in ("celular", "mala")
    }
    db.add_all(celula.values())
    await db.commit()
    return SimpleNamespace(
        admin=admin, raiz=raiz, folha=folha, centro=centro, linha=linha, conta=conta, celula=celula
    )


async def _pessoa(db, make_user, centros, permissions=None, **kw):
    u = await make_user(role=UserRole.USER, permissions=permissions or {}, **kw)
    u.centros_custo = None if centros is None else [str(c) for c in centros]
    await db.commit()
    return u


def _ids(cena, *nomes):
    return [cena.centro[n].id for n in nomes]


@pytest.fixture
def erp_do_estoque(monkeypatch):
    """O ERP do GET /estoque-vendas (uma resposta de mentira, sem saldo)."""

    async def ler(rota, params):
        return {"produtos": []}

    monkeypatch.setattr(mov, "ler_erp", ler)


# ─────────────────────────────────────────────── a regra em user_scope


async def test_user_scope_das_linhas_e_a_mesma_regua_do_grid(db, make_user, cena):
    async def linhas(u, **kw):
        stmt = select(PricingProduct.sku).where(user_scope(PricingProduct, u, **kw))
        return sorted((await db.execute(stmt)).scalars())

    async def do_grid(u):
        """As linhas que o /grid sem ?department= deixa (centro_custo_acesso + _folhas_da_cerca)."""
        cerca = await cca.da_pessoa(db, u)
        if cerca is None:
            return TODAS
        _, folhas, _ = await _segment_index(db)
        ids = set(_folhas_da_cerca(folhas, cerca))
        return sorted(p.sku for p in cena.linha.values() if p.segment_id in ids)

    casos = {
        "admin": (cena.admin, TODAS),
        "null": (await _pessoa(db, make_user, None), TODAS),
        "todos": (await _pessoa(db, make_user, [c.id for c in cena.centro.values()]), TODAS),
        "mala": (await _pessoa(db, make_user, _ids(cena, "mala")), ["b005"]),
        "dois": (
            await _pessoa(db, make_user, _ids(cena, "celular", "eletro")),
            ["dg900", "uaf001"],
        ),
        # Centro sem raiz, centro que saiu do cadastro e a lista vazia gravada à mão: nada.
        "insumos": (await _pessoa(db, make_user, _ids(cena, "insumos")), []),
        "saiu": (await _pessoa(db, make_user, [uuid.uuid4()]), []),
        "vazia": (await _pessoa(db, make_user, []), []),
    }
    for nome, (u, esperado) in casos.items():
        assert await linhas(u) == esperado == await do_grid(u), nome
    # Sem centros marcados: nenhuma consulta a mais (o filtro é o true() de antes).
    assert not centros_marcados(cena.admin) and not centros_marcados(casos["null"][0])
    assert centros_marcados(casos["mala"][0])
    for u in (cena.admin, casos["null"][0]):
        assert str(user_scope(PricingProduct, u).compile()) == "true"
    # `centros_de_custo=False`: a cerca das linhas não vale (a lista de regras dos Pedidos).
    assert await linhas(casos["mala"][0], centros_de_custo=False) == TODAS
    # As outras tabelas não mudam: só a equipe nas Lojas; o resto, true().
    equipe = await _pessoa(db, make_user, _ids(cena, "mala"))
    equipe.sales_teams = [101]
    await db.commit()
    assert "sales_team" in str(user_scope(StoreInfo, equipe).compile())
    for modelo in (PricingAccount, PricingOverride, CentroCusto):
        assert str(user_scope(modelo, equipe).compile()) == "true", modelo
    # Numa consulta que já junta pricing_products (as células com ?department=), a mesma cerca.
    stmt = (
        select(PricingOverride.pricing_product_id)
        .join(PricingProduct, PricingProduct.id == PricingOverride.pricing_product_id)
        .where(user_scope(PricingProduct, casos["mala"][0]))
    )
    assert list((await db.execute(stmt)).scalars()) == [cena.linha["mala"].id]


# ─────────────────────────────────────────────── leituras da pessoa só com Mala


async def test_leituras_cortadas_para_quem_so_tem_mala(
    db, client, make_user, auth_as, cena, erp_do_estoque
):
    marrocos = await _pessoa(db, make_user, _ids(cena, "mala"), VENDAS)
    auth_as(marrocos)
    mala = str(cena.linha["mala"].id)
    celular = str(cena.linha["celular"].id)

    def ids_da_resposta(rota, corpo):
        if rota.endswith("/overrides"):
            return {c["pricing_product_id"] for c in corpo}
        return set(corpo)

    rotas = (
        "/api/pricing/stock-map",
        "/api/pricing/sales-map",
        "/api/pricing/estoque-vendas",
        "/api/pricing/overrides",
    )
    for rota in rotas:
        for dept in ("celular", "eletro", "catalogo"):
            r = await client.get(rota, params={"department": dept})
            assert (r.status_code, r.json()) == (403, FORA), (rota, dept)
        r = await client.get(rota, params={"department": "mala"})
        assert r.status_code == 200, (rota, r.text)
        assert ids_da_resposta(rota, r.json()) == {mala}, rota
        # Sem ?department=: só as linhas dos centros dela (antes, as quatro).
        r = await client.get(rota)
        assert r.status_code == 200, (rota, r.text)
        assert ids_da_resposta(rota, r.json()) == {mala}, rota
        # Departamento que não existe continua 400.
        assert (await client.get(rota, params={"department": "nada"})).status_code == 400, rota
    r = await client.get("/api/pricing/stock-map", params={"department": "mala", "detalhe": 1})
    assert set(r.json()) == {mala}
    # O preço vivo de uma linha de outro centro: a linha "não existe" (404).
    r = await client.get(f"/api/pricing/actual-prices/{celular}")
    assert (r.status_code, r.json()["detail"]["code"]) == (404, "product_not_found")
    r = await client.get(f"/api/pricing/actual-prices/{mala}", params={"department": "celular"})
    assert (r.status_code, r.json()) == (403, FORA)
    r = await client.get(f"/api/pricing/actual-prices/{mala}", params={"department": "mala"})
    assert r.status_code == 200, r.text
    # Os prazos da Reposição (os da Compras) de outro centro.
    r = await client.get("/api/pricing/reposicao-config", params={"department": "celular"})
    assert (r.status_code, r.json()) == (403, FORA)
    r = await client.get("/api/pricing/reposicao-config", params={"department": "mala"})
    assert r.status_code == 200, r.text
    # O Ads da aba Contas: o SKU e o nome dos produtos de outro centro não saem.
    for dept in ("celular", "eletro"):
        r = await client.get("/api/pricing/ads", params={"department": dept})
        assert (r.status_code, r.json()) == (403, FORA), dept
    r = await client.get("/api/pricing/ads", params={"department": "mala"})
    assert r.status_code == 200, r.text
    assert [p["sku"] for p in r.json()["produtos"]] == ["b005"]
    # As mídias (MEGA) de uma linha: a de outro centro, 404.
    assert (await client.get(f"/api/pricing/mega/products/{celular}")).status_code == 404
    assert (await client.get(f"/api/pricing/mega/products/{mala}")).status_code == 200
    # O /grid e o /products seguem como a junção fez.
    r = await client.get("/api/pricing/grid", params={"department": "celular"})
    assert r.status_code == 403
    r = await client.get("/api/pricing/products")
    assert [p["sku"] for p in r.json()] == ["b005"]


async def test_lista_das_regras_dos_pedidos_nao_ganha_a_cerca_das_linhas(
    db, client, make_user, auth_as, cena
):
    """A lista de Pedidos (que não muda) lê o Centro de custo dos produtos de todos os centros
    pelo POST /api/produto-regras/lista: a linha do Celular continua entrando na conta da regra."""
    corpo = {"produtos": [{"sku": "dg900.pi", "linha": str(cena.linha["celular"].id)}]}
    respostas = []
    for u in (
        cena.admin,
        await _pessoa(db, make_user, _ids(cena, "mala"), VENDAS),
        await _pessoa(db, make_user, None, VENDAS),
    ):
        auth_as(u)
        r = await client.post("/api/produto-regras/lista", json=corpo)
        assert r.status_code == 200, r.text
        respostas.append(r.json()["produtos"]["dg900.pi"]["centro_custo_herdado"])
    assert respostas == ["Celular", "Celular", "Celular"]


# ─────────────────────────────────────────────── gravações da pessoa só com Mala


async def test_gravacoes_em_linha_de_outro_centro_recusadas(db, client, make_user, auth_as, cena):
    marrocos = await _pessoa(db, make_user, _ids(cena, "mala"), VENDAS)
    auth_as(marrocos)
    mala = str(cena.linha["mala"].id)
    celular = str(cena.linha["celular"].id)
    conta_cel = str(cena.conta["celular"].id)
    conta_mala = str(cena.conta["mala"].id)

    # A linha do Celular: PATCH e DELETE 404 (não existe para ela); nada muda.
    r = await client.patch(f"/api/pricing/products/{celular}", json={"name": "trocado"})
    assert (r.status_code, r.json()["detail"]["code"]) == (404, "product_not_found")
    r = await client.delete(f"/api/pricing/products/{celular}")
    assert (r.status_code, r.json()["detail"]["code"]) == (404, "product_not_found")
    # A dela não vai para a categoria de outro centro (pelo segment_id ou pelo departamento).
    r = await client.patch(
        f"/api/pricing/products/{mala}", json={"segment_id": str(cena.folha["celular"].id)}
    )
    assert (r.status_code, r.json()) == (403, FORA)
    r = await client.patch(f"/api/pricing/products/{mala}", json={"department": "eletro"})
    assert (r.status_code, r.json()) == (403, FORA)
    r = await client.patch(f"/api/pricing/products/{mala}", json={"name": "Mala nova"})
    assert r.status_code == 200, r.text
    # Linha nova de outro centro.
    r = await client.post(
        "/api/pricing/products",
        json={"sku": "novo-cel", "name": "n", "department": "celular", "product_type": 1},
    )
    assert (r.status_code, r.json()) == (403, FORA)

    # As células da linha do Celular (a que já está gravada e a que nasceria).
    r = await client.put(
        "/api/pricing/overrides",
        json={"pricing_product_id": celular, "pricing_account_id": conta_cel},
    )
    assert (r.status_code, r.json()["detail"]["code"]) == (404, "product_not_found")
    for conta in (conta_cel, conta_mala):
        alvo = {"pricing_product_id": celular, "pricing_account_id": conta}
        for rota, campo in CELULA:
            r = await client.put(f"/api/pricing/overrides/{rota}", json={**alvo, **campo})
            assert (r.status_code, r.json()["detail"]["code"]) == (
                404,
                "override_target_not_found",
            ), (rota, conta)
    r = await client.delete(
        "/api/pricing/overrides",
        params={"pricing_product_id": celular, "pricing_account_id": conta_cel},
    )
    assert (r.status_code, r.json()["detail"]["code"]) == (404, "override_not_found")
    # A célula dela grava.
    r = await client.put(
        "/api/pricing/overrides/cell-color",
        json={"pricing_product_id": mala, "pricing_account_id": conta_mala, "cell_color": "red"},
    )
    assert r.status_code == 200, r.text

    # A importação: código que já está numa linha de outro centro, ou categoria de outro centro,
    # recusa a importação inteira; a da Mala passa.
    for itens in (
        [{"sku": "dg900", "name": "x", "department": "mala", "product_type": 1}],
        [
            {"sku": "novo-mala", "name": "x", "department": "mala", "product_type": 1},
            {"sku": "novo-cel", "name": "x", "department": "celular", "product_type": 1},
        ],
    ):
        r = await client.post("/api/pricing/products/import", json={"items": itens})
        assert (r.status_code, r.json()) == (403, FORA), itens
    item = {"sku": "novo-mala", "name": "x", "department": "mala", "product_type": 1}
    r = await client.post("/api/pricing/products/import", json={"items": [item]})
    assert r.status_code == 200, r.text
    assert r.json() == {"created": 1, "updated": 0, "skipped": 0}

    # O Ads da conta do Celular (e de um produto dela).
    r = await client.put(f"/api/pricing/ads/{conta_cel}", json={"gasto_dia": "10"})
    assert (r.status_code, r.json()) == (403, FORA)
    r = await client.put(f"/api/pricing/ads/{conta_cel}/produto/{celular}", json={"gasto_dia": "5"})
    assert (r.status_code, r.json()) == (403, FORA)
    r = await client.put(f"/api/pricing/ads/{conta_mala}", json={"gasto_dia": "10"})
    assert r.status_code == 200, r.text

    # O envio de preço de uma linha de outro centro: a linha "não existe".
    r = await client.post(
        "/api/pricing/push",
        json={"items": [{"pricing_account_id": conta_mala, "pricing_product_id": celular}]},
    )
    assert r.status_code == 200, r.text
    assert r.json()["results"][0]["code"] == "product_not_found"

    # Nada mudou na linha nem na célula do Celular; só uma linha nova (a da Mala).
    await db.refresh(cena.linha["celular"])
    await db.refresh(cena.celula["celular"])
    assert (cena.linha["celular"].name, cena.linha["celular"].segment_id) == (
        "Linha celular",
        cena.folha["celular"].id,
    )
    assert (cena.celula["celular"].cell_status, cena.celula["celular"].cell_color) == (
        CellStatus.AUTO,
        None,
    )
    skus = sorted((await db.execute(select(PricingProduct.sku))).scalars())
    assert skus == ["b005", "cat001", "dg900", "novo-mala", "uaf001"]


# ─────────────────────────────────────────────── administrador e NULL: como antes


@pytest.mark.parametrize("quem", ["admin", "null"])
async def test_administrador_e_null_como_antes(
    db, client, make_user, auth_as, cena, erp_do_estoque, quem
):
    u = cena.admin if quem == "admin" else await _pessoa(db, make_user, None, VENDAS)
    auth_as(u)
    todas = {str(p.id) for p in cena.linha.values()}
    celular = str(cena.linha["celular"].id)
    conta_cel = str(cena.conta["celular"].id)
    for rota in ("/api/pricing/stock-map", "/api/pricing/sales-map", "/api/pricing/estoque-vendas"):
        r = await client.get(rota)
        assert r.status_code == 200 and set(r.json()) == todas, rota
        r = await client.get(rota, params={"department": "celular"})
        assert set(r.json()) == {celular}, rota
    r = await client.get("/api/pricing/overrides")
    assert {c["pricing_product_id"] for c in r.json()} == {
        str(cena.linha["celular"].id),
        str(cena.linha["mala"].id),
    }
    r = await client.get("/api/pricing/overrides", params={"department": "celular"})
    assert [c["pricing_product_id"] for c in r.json()] == [celular]
    assert (await client.get(f"/api/pricing/actual-prices/{celular}")).status_code == 200
    r = await client.get("/api/pricing/reposicao-config", params={"department": "celular"})
    assert r.status_code == 200, r.text
    r = await client.get("/api/pricing/ads", params={"department": "celular"})
    assert [p["sku"] for p in r.json()["produtos"]] == ["dg900"]
    assert (await client.get(f"/api/pricing/mega/products/{celular}")).status_code == 200
    # As gravações na linha do Celular passam.
    r = await client.patch(f"/api/pricing/products/{celular}", json={"name": f"Celular {quem}"})
    assert r.status_code == 200, r.text
    alvo = {"pricing_product_id": celular, "pricing_account_id": conta_cel}
    r = await client.put("/api/pricing/overrides/cell-color", json={**alvo, "cell_color": "blue"})
    assert r.status_code == 200, r.text
    r = await client.put("/api/pricing/overrides/cell-status", json={**alvo, "cell_status": "NA"})
    assert r.status_code == 200, r.text
    r = await client.put(f"/api/pricing/ads/{conta_cel}", json={"gasto_dia": "10"})
    assert r.status_code == 200, r.text
    item = {"sku": "dg900", "name": "Celular importado", "department": "celular", "product_type": 1}
    r = await client.post("/api/pricing/products/import", json={"items": [item]})
    assert r.json() == {"created": 0, "updated": 1, "skipped": 0}
    # O envio de preço da linha do Celular passa da linha: para na célula NA marcada acima.
    r = await client.post("/api/pricing/push", json={"items": [alvo]})
    assert r.json()["results"][0]["code"] == "cell_na"
    r = await client.delete("/api/pricing/overrides", params=alvo)
    assert r.status_code == 204, r.text
    r = await client.delete(f"/api/pricing/products/{cena.linha['catalogo'].id}")
    assert r.status_code == 200, r.text
