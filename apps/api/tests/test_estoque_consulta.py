"""05/12/2026: Estoque › aba Produtos só para consultar (GET /api/estoque/consulta).

O ERP é o de verdade, como em test_estoque_movimentacao.py (as mesmas `erp` e `cena`).
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.models import PricingProduct, Segment, UserRole
from app.models.enums import Department
from app.services.atendimento.acesso import operador_de_estoque
from tests.test_estoque_movimentacao import cena, erp, variantes  # noqa: F401 (fixtures)

VER = {"estoque_produtos": {"view": True}}
CAMPOS = {
    "sku", "kit", "numero", "tag_envio", "nome", "descricao", "produto_modelo", "cor", "condicao",
    "categoria", "disponivel", "fotos", "videos", "linha",
}  # fmt: skip


async def _pessoa(db, make_user, tags, permissions=VER):
    u = await make_user(role=UserRole.USER, permissions=permissions)
    u.stock_tags = list(tags)
    await db.commit()
    return u


def _kit(erp, sku, *pecas):  # noqa: F811
    erp.command(
        "criar-" + sku,
        "product.create",
        {
            "sku": sku,
            "name": "Kit " + sku,
            "kind": "kit",
            "components": [{"sku": p, "quantity": "1"} for p in pecas],
        },
    )


def _saldo(erp, sku, n):  # noqa: F811
    with erp.connection() as db:
        db.execute("INSERT INTO balances VALUES (?,'geral',?,'0')", (sku, str(n)))
        db.commit()


@pytest.mark.asyncio
async def test_produtos_kits_estoque_e_fotos_so_das_tags_e_sem_custo(
    db, client, auth_as, make_user, erp, cena  # noqa: F811
):
    _saldo(erp, "a001.ci", 40)
    _saldo(erp, "a001.pi", 7)
    # Sem cadastro salvo no ERP e inativo na origem: inativo também aqui, como na lista Produtos.
    _kit(erp, "a009.pi", "a001.pi")
    with erp.connection() as con:
        con.execute("DELETE FROM product_details WHERE sku='a009.pi'")
        con.execute(
            "INSERT OR REPLACE INTO catalog_origin(sku,data) VALUES ('a009.pi','{\"sellable\": false}')"
        )
        con.commit()
    _kit(erp, "a001.pi+a002.pi", "a001.pi", "a001.ci")  # o saldo é o da peça com menos
    seg = Segment(name="Celular", slug="celular-consulta")
    db.add(seg)
    await db.flush()
    linha = PricingProduct(
        user_id=cena.admin.id,
        segment_id=seg.id,
        sku="a001",
        name="Fone A001",
        department=Department.CELULAR,
        fotos_count=3,
        videos_count=1,
    )
    db.add(linha)
    await db.commit()

    auth_as(await _pessoa(db, make_user, ["pi"]))
    r = await client.get("/api/estoque/consulta")
    assert r.status_code == 200, r.text
    d = {p["sku"]: p for p in r.json()["data"]}
    # a002.pi é inativo no ERP, frete.ci é serviço, a001.ci é de outra tag.
    assert set(d) == {"a001.pi", "a001.pi+a002.pi"}
    assert all(set(p) == CAMPOS for p in d.values())
    assert d["a001.pi"] | {"linha": None} == {
        "sku": "a001.pi",
        "kit": False,
        "numero": "a001",
        "tag_envio": ".pi",
        "nome": "Fone Bluetooth A001 - Preto",
        "descricao": "Fone Bluetooth A001",
        "produto_modelo": None,
        "cor": "Preto",
        "condicao": None,
        "categoria": None,
        "disponivel": 7,
        "fotos": 3,
        "videos": 1,
        "linha": None,
    }
    assert d["a001.pi"]["linha"] == str(linha.id)
    assert d["a001.pi+a002.pi"]["kit"] is True and d["a001.pi+a002.pi"]["disponivel"] == 7
    assert r.json()["tags_envio"] == [".pi"]
    assert "cust" not in r.text.lower()
    # As fotos abrem só para ver: enviar, recontar e trocar a pasta continuam de quem edita.
    foto = (await client.get(f"/api/pricing/mega/products/{linha.id}")).json()
    assert (foto["fotos_count"], foto["pode_editar"]) == (3, False)
    for metodo, rota in (("post", "recontar"), ("delete", "pasta")):
        r = await getattr(client, metodo)(f"/api/pricing/mega/products/{linha.id}/{rota}")
        assert r.status_code == 403, rota


@pytest.mark.asyncio
async def test_quem_entra(db, client, auth_as, make_user, erp, cena):  # noqa: F811
    async def ver(u):
        auth_as(u)
        return (await client.get("/api/estoque/consulta")).status_code

    com = await _pessoa(db, make_user, ["pi"])
    assert await ver(com) == 200
    assert (await client.get("/api/auth/me")).json()["erp_produtos"] is True
    sem = await _pessoa(db, make_user, ["pi"], {"controle_estoque": {"view": True}})
    assert await ver(sem) == 403
    assert (await client.get("/api/auth/me")).json()["erp_produtos"] is False
    assert await ver(await _pessoa(db, make_user, [])) == 403
    # A permissão é mais uma aba do Estoque: não tira ninguém do "operador de estoque".
    assert operador_de_estoque(com)
    assert await db.scalar(select(PricingProduct.id).limit(1)) is None


@pytest.mark.asyncio
async def test_erp_fora_avisa_e_nunca_vira_zero(
    db, client, auth_as, make_user, cena, monkeypatch  # noqa: F811
):
    from app.services import estoque_movimentacao as mov

    async def fora(rota, params):
        raise mov.ErpForaError

    monkeypatch.setattr(mov, "ler_erp", fora)
    auth_as(await _pessoa(db, make_user, ["pi"]))
    r = await client.get("/api/estoque/consulta")
    assert (r.status_code, r.json()["detail"]["code"]) == (503, "consulta_indisponivel")


@pytest.mark.asyncio
async def test_m515_descricao_da_mala_simples_e_kit(
    db, client, auth_as, make_user, erp, cena, variantes  # noqa: F811
):
    """M-515: no centro Mala a Descrição sai sem o Produto modelo; o kit de malas vira "Kit Malas
    tamanho …" e o simples fica "Mala tamanho …". O Nome não muda."""
    from app.models import CentroCusto, ProdutoCadastro, ProdutoCadastroTipo, ProdutoRegra
    from app.models.produto_cadastro import CHAVE_MODELO

    mala = CentroCusto(nome="Mala")
    db.add(mala)
    await db.flush()
    tipo = await db.scalar(
        select(ProdutoCadastroTipo.id).where(ProdutoCadastroTipo.chave == CHAVE_MODELO)
    )
    listrada = ProdutoCadastro(tipo_id=tipo, nome="P1 Brilho Listrada", centro_custo_id=mala.id)
    db.add(listrada)
    await db.flush()
    preto = await db.scalar(select(ProdutoCadastro.id).where(ProdutoCadastro.nome == "Preto"))
    db.add_all(
        ProdutoRegra(
            sku_base=b, cor_id=preto, produto_modelo_id=listrada.id, centro_custo_id=mala.id
        )
        for b in ("b064.14", "b064.24", "b064.14.24")
    )
    await db.commit()
    nomes = {
        "b064.14.pi": "Mala Brilho Listrada P1 tamanho 14 - Preto",
        "b064.24.pi": "Mala Brilho Listrada P1 tamanho 24 - Preto",
    }
    for sku, nome in nomes.items():
        erp.command("criar-" + sku, "product.create", {"sku": sku, "name": nome, "kind": "simple"})
        _saldo(erp, sku, 2)
    erp.command(
        "criar-b064.14.24.pi",
        "product.create",
        {
            "sku": "b064.14.24.pi",
            "name": "Mala Brilho Listrada P1 tamanho 14.24 - Preto",
            "kind": "kit",
            "components": [{"sku": s, "quantity": "1"} for s in nomes],
        },
    )

    auth_as(await _pessoa(db, make_user, ["pi"]))
    r = await client.get("/api/estoque/consulta")
    assert r.status_code == 200, r.text
    d = {p["sku"]: p for p in r.json()["data"]}
    assert {s: (d[s]["kit"], d[s]["descricao"]) for s in (*nomes, "b064.14.24.pi")} == {
        "b064.14.pi": (False, "Mala tamanho 14"),
        "b064.24.pi": (False, "Mala tamanho 24"),
        "b064.14.24.pi": (True, "Kit Malas tamanho 14.24"),
    }
    assert d["b064.14.pi"]["nome"] == nomes["b064.14.pi"]
    assert d["b064.14.pi"]["produto_modelo"] == "P1 Brilho Listrada"
    # O celular e o fone, fora do centro Mala: como hoje.
    assert d["a001.pi"]["descricao"] == "Fone Bluetooth A001"


@pytest.mark.asyncio
async def test_m540_disponivel_negativo_aparece_como_esta(
    db, client, auth_as, make_user, erp, cena  # noqa: F811
):
    """M-540: com o Reservado calculado pelos pedidos, o Disponível pode ficar abaixo de zero
    (Estoque 0, Reservado 1 = -1). A consulta mostra o número como o ERP diz: nem 0, nem "—"; o kit
    segue a peça com menos (o chão: -1, nunca "-0")."""
    with erp.connection() as con:
        con.execute("INSERT INTO balances VALUES ('a001.pi','geral','0','1')")
        con.execute("INSERT INTO balances VALUES ('a001.ci','geral','40','0')")
        con.commit()
    _kit(erp, "a001.pi+a002.pi", "a001.pi", "a001.ci")

    auth_as(await _pessoa(db, make_user, ["pi"]))
    r = await client.get("/api/estoque/consulta")
    assert r.status_code == 200, r.text
    d = {p["sku"]: p for p in r.json()["data"]}
    assert d["a001.pi"]["disponivel"] == -1
    assert d["a001.pi+a002.pi"]["disponivel"] == -1
