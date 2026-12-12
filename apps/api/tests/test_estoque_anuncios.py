"""11/12/2026: Estoque › Anúncios e Produto x Anúncio para quem não é administrador.

Marco, para tirar a tela antiga Operação › Produtos: "deixa eles de venda ali, as 3 equipes, ver
essa parte de anúncio toda pra vincular". As leituras das duas abas passam pela API do DaVinci
(/api/estoque-anuncios/*), com a permissão `produtos` "ver"; o ERP é o de verdade, como em
test_estoque_movimentacao.py (a mesma `erp`).
"""

from __future__ import annotations

import pytest

from app.models import UserRole
from app.services import erp_acesso
from tests.test_estoque_movimentacao import erp  # noqa: F401 (fixture)

VER = {"produtos": {"view": True, "edit": True}}
LEITURAS = (
    "lista",
    "codigos?coluna=anuncio",
    "produtos?q=a001",
    "produto-anuncio",
    "copia",
    "venda?produto_sku=a001",
)


async def _vendedor(db, make_user, permissions=VER):
    u = await make_user(role=UserRole.USER, permissions=permissions)
    await db.commit()
    return u


@pytest.mark.asyncio
async def test_quem_entra(db, make_user):
    vendedor = await _vendedor(db, make_user)
    assert erp_acesso.ve_anuncios(vendedor) and erp_acesso.nivel(vendedor) == "movimentacao"
    assert not erp_acesso.liberado(vendedor)  # os dados do ERP continuam só do nível completo
    so_edita = await _vendedor(db, make_user, {"produtos": {"view": False, "edit": True}})
    sem = await _vendedor(db, make_user, {"controle_estoque": {"view": True}})
    admin = await make_user(role=UserRole.ADMIN, permissions=VER)
    for fora in (so_edita, sem, admin):
        assert not erp_acesso.ve_anuncios(fora), fora.permissions
    assert erp_acesso.nivel(sem) is None


@pytest.mark.asyncio
async def test_me_traz_a_chave(db, client, auth_as, make_user):
    auth_as(await _vendedor(db, make_user))
    eu = (await client.get("/api/auth/me")).json()
    assert eu["erp_anuncios"] is True and eu["erp"] is False
    auth_as(await _vendedor(db, make_user, {"controle_estoque": {"view": True}}))
    assert (await client.get("/api/auth/me")).json()["erp_anuncios"] is False


@pytest.mark.asyncio
async def test_sem_a_permissao_nada_abre(db, client, auth_as, make_user, erp):  # noqa: F811
    auth_as(await _vendedor(db, make_user, {"controle_estoque": {"view": True, "edit": True}}))
    for rota in (*LEITURAS, "catalogo"):
        assert (await client.get(f"/api/estoque-anuncios/{rota}")).status_code == 403, rota
    assert (await client.post("/api/estoque-anuncios/releitura")).status_code == 403


@pytest.mark.asyncio
async def test_as_leituras_das_duas_abas(db, client, auth_as, make_user, erp):  # noqa: F811
    auth_as(await _vendedor(db, make_user, {"produtos": {"view": True}}))

    r = await client.get("/api/estoque-anuncios/lista?limit=5&situacao=vinculado")
    assert r.status_code == 200 and isinstance(r.json()["rows"], list), r.text
    # O filtro que o ERP recusa volta como ele respondeu (a tela mostra o motivo).
    r = await client.get("/api/estoque-anuncios/lista?codigo_anuncio_modo=xx&codigo_anuncio=a")
    assert r.status_code == 422, r.text

    r = await client.get("/api/estoque-anuncios/codigos?coluna=anuncio")
    assert r.status_code == 200, r.text
    r = await client.get("/api/estoque-anuncios/produtos?q=a001")
    assert r.status_code == 200, r.text
    r = await client.get("/api/estoque-anuncios/produto-anuncio")
    assert r.status_code == 200 and isinstance(r.json()["rows"], list), r.text

    # M-710: os números da linha que acabou de vincular (sem equipe de vendas: sem cerca).
    r = await client.get("/api/estoque-anuncios/venda?produto_sku=a001&integration_id=x")
    assert r.status_code == 200 and "estoque_produto" in r.json() and "flex" in r.json(), r.text

    # A hora da cópia: só ela, nada mais do que o ERP guarda da referência.
    r = await client.get("/api/estoque-anuncios/copia")
    assert r.status_code == 200 and set(r.json()) == {"snapshot"}, r.text
    assert set(r.json()["snapshot"]) == {"captured_at"}

    r = await client.post("/api/estoque-anuncios/releitura")
    assert r.status_code in (200, 202), r.text


@pytest.mark.asyncio
async def test_catalogo_sem_custo(db, client, auth_as, make_user, erp):  # noqa: F811
    with erp.connection() as con:
        con.execute("INSERT INTO balances VALUES ('a001.ci','geral','40','3')")
        con.commit()
    auth_as(await _vendedor(db, make_user, {"produtos": {"view": True}}))
    r = await client.get("/api/estoque-anuncios/catalogo")
    assert r.status_code == 200, r.text
    produtos = {p["sku"]: p for p in r.json()["products"]}
    assert "frete.ci" not in produtos  # serviço não tem estoque
    fone = produtos["a001.ci"]
    assert set(fone) == {"sku", "name", "kind", "category_name", "details", "balances"}
    assert (fone["name"], fone["kind"], fone["category_name"]) == (
        "Fone Bluetooth A001 - Preto",
        "simple",
        "Fones",
    )
    assert fone["details"] == {"status": "active"}
    assert fone["balances"] == [{"in_total": True, "available": 37, "physical": 40, "reserved": 3}]
    assert produtos["a002.pi"]["details"] == {"status": "inactive"}  # o inativo vem, com a situação


@pytest.mark.asyncio
async def test_erp_fora_avisa(db, client, auth_as, make_user, monkeypatch):
    import httpx

    from app.services import estoque_movimentacao as mov

    def caiu(request):
        raise httpx.ConnectError("fora")

    monkeypatch.setattr(mov, "_TRANSPORTE_ERP", httpx.MockTransport(caiu))
    auth_as(await _vendedor(db, make_user))
    for rota in ("lista", "catalogo", "copia"):
        r = await client.get(f"/api/estoque-anuncios/{rota}")
        assert r.status_code == 503 and r.json()["detail"]["code"] == "estoque_indisponivel"
    assert (await client.post("/api/estoque-anuncios/releitura")).status_code == 503


# ─── A cerca da equipe ───────────────────────────────────────────────────────────────────────────
MINHA, DELES = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"


def _erp_de_mentira(monkeypatch, pedidos):
    """O ERP responde a lista e a Produto x Anúncio com duas contas (uma de cada equipe) e guarda
    o que a API pediu."""
    import httpx

    from app.services import estoque_movimentacao as mov

    contas = [
        {"integration_id": MINHA, "conta": "barbosa", "plataforma": "shopee", "equipe": "2"},
        {"integration_id": DELES, "conta": "atlas", "plataforma": "ml", "equipe": "1"},
    ]

    def responde(request):
        pedidos.append((request.url.path, dict(request.url.params)))
        if request.url.path.endswith("/produto-anuncio"):
            linha = {"base": "dg088", "contas": {MINHA: {"numero": 3}, DELES: {"numero": 9}}}
            return httpx.Response(200, json={"contas": contas, "rows": [linha]})
        return httpx.Response(
            200,
            json={
                "rows": [],
                "equipes": ["1", "2", "3"],
                "contas": [
                    {"nome": "barbosa", "integration_ids": [MINHA], "plataformas": ["shopee"]},
                    {"nome": "atlas", "integration_ids": [DELES], "plataformas": ["ml"]},
                ],
                "contas_visiveis": contas,
            },
        )

    monkeypatch.setattr(mov, "_TRANSPORTE_ERP", httpx.MockTransport(responde))


@pytest.mark.asyncio
async def test_quem_tem_equipe_so_le_as_contas_dela(db, client, auth_as, make_user, monkeypatch):
    from uuid import UUID

    from app.deps.team_scope import TeamScope
    from app.services import estoque_anuncios as svc

    pedidos: list = []
    _erp_de_mentira(monkeypatch, pedidos)
    vendedor = await _vendedor(db, make_user)
    vendedor.sales_teams = [102]
    await db.commit()

    async def escopo(_session, _user):
        return TeamScope(unrestricted=False, integration_ids={UUID(MINHA)})

    monkeypatch.setattr(svc, "resolve_team_scope", escopo)
    auth_as(vendedor)

    r = await client.get("/api/estoque-anuncios/lista?limit=5")
    assert r.status_code == 200 and pedidos[-1][1]["equipe"] == "2", r.text
    corpo = r.json()
    assert corpo["equipes"] == ["2"]
    assert [c["nome"] for c in corpo["contas"]] == ["barbosa"]
    assert [a["integration_id"] for a in corpo["contas_visiveis"]] == [MINHA]
    # O que ela marca no filtro Equipes só estreita: a equipe dos outros nunca vai ao ERP.
    await client.get("/api/estoque-anuncios/lista?equipe=1,2")
    assert pedidos[-1][1]["equipe"] == "2"
    await client.get("/api/estoque-anuncios/lista?equipe=1")
    assert pedidos[-1][1]["equipe"] == svc.SEM_EQUIPE

    r = await client.get("/api/estoque-anuncios/produto-anuncio")
    corpo = r.json()
    assert [a["integration_id"] for a in corpo["contas"]] == [MINHA]
    assert corpo["rows"][0]["contas"] == {MINHA: {"numero": 3}}

    # M-710: os números da linha vinculada agora, só de uma conta dela; a de fora nem vai ao ERP.
    antes = len(pedidos)
    r = await client.get(f"/api/estoque-anuncios/venda?produto_sku=a001&integration_id={DELES}")
    assert r.status_code == 403 and len(pedidos) == antes, r.text
    r = await client.get("/api/estoque-anuncios/venda?produto_sku=a001")
    assert r.status_code == 403 and len(pedidos) == antes, r.text
    r = await client.get(f"/api/estoque-anuncios/venda?produto_sku=a001&integration_id={MINHA}")
    assert r.status_code == 200, r.text
    assert pedidos[-1] == (
        "/api/erp-local/anuncios/venda",
        {"produto_sku": "a001", "integration_id": MINHA},
    )


@pytest.mark.asyncio
async def test_sem_equipe_le_tudo_como_nas_outras_telas(
    db, client, auth_as, make_user, monkeypatch
):
    pedidos: list = []
    _erp_de_mentira(monkeypatch, pedidos)
    auth_as(await _vendedor(db, make_user))  # sem equipe de vendas: sem cerca (deps/team_scope)
    r = await client.get("/api/estoque-anuncios/lista?equipe=1")
    assert r.status_code == 200 and pedidos[-1][1]["equipe"] == "1"
    assert r.json()["equipes"] == ["1", "2", "3"] and len(r.json()["contas"]) == 2
    r = await client.get("/api/estoque-anuncios/produto-anuncio")
    assert len(r.json()["contas"]) == 2 and len(r.json()["rows"][0]["contas"]) == 2
