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
    "produto_modelo_fabricante",  # M-643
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
        # M-639: a Descrição é o nome como está gravado no cadastro (a lista Produtos, M-647).
        "descricao": "Fone Bluetooth A001 - Preto",
        "produto_modelo": None,
        "cor": "Preto",
        "produto_modelo_fabricante": "",  # M-643: vazio = ""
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
    """M-515 (até a M-639): no centro Mala a Descrição saía sem o Produto modelo ("Kit Malas
    tamanho …", "Mala tamanho …"). M-639 (dono, 08/12/2026: "tem que ser igual"): a Descrição é
    o nome gravado, inteiro, como a lista Produtos mostra; o Nome não muda."""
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
        "b064.14.pi": (False, "Mala Brilho Listrada P1 tamanho 14 - Preto"),
        "b064.24.pi": (False, "Mala Brilho Listrada P1 tamanho 24 - Preto"),
        "b064.14.24.pi": (True, "Mala Brilho Listrada P1 tamanho 14.24 - Preto"),
    }
    assert all(d[s]["descricao"] == d[s]["nome"] for s in (*nomes, "b064.14.24.pi"))
    assert d["b064.14.pi"]["nome"] == nomes["b064.14.pi"]
    assert d["b064.14.pi"]["produto_modelo"] == "P1 Brilho Listrada"
    # O fone com cor, fora do centro Mala: também o nome gravado, com a cor.
    assert d["a001.pi"]["descricao"] == "Fone Bluetooth A001 - Preto"


@pytest.mark.asyncio
async def test_m643_cor_produto_modelo_e_fabricante_em_cada_linha(
    db, client, auth_as, make_user, erp, cena  # noqa: F811
):
    """M-643: cada linha traz a Cor, o Produto modelo e o Produto modelo fabricante do cadastro
    (os da lista Produtos), para a busca da tela; a Descrição não muda com eles."""
    from sqlalchemy import update

    from app.models import CentroCusto, ProdutoCadastro, ProdutoCadastroTipo, ProdutoRegra
    from app.models.produto_cadastro import CHAVE_COR, CHAVE_MODELO

    mala = CentroCusto(nome="Mala")
    db.add(mala)
    await db.flush()
    tipo_cor = await db.scalar(
        select(ProdutoCadastroTipo.id).where(ProdutoCadastroTipo.chave == CHAVE_COR)
    )
    tipo_modelo = await db.scalar(
        select(ProdutoCadastroTipo.id).where(ProdutoCadastroTipo.chave == CHAVE_MODELO)
    )
    cores = {
        n: ProdutoCadastro(tipo_id=tipo_cor, nome=n) for n in ("Champanhe", "Branco", "Cinza")
    }
    me1 = ProdutoCadastro(tipo_id=tipo_modelo, nome="ME1 Executivo", centro_custo_id=mala.id)
    m2 = ProdutoCadastro(tipo_id=tipo_modelo, nome="M2 Lisa", centro_custo_id=mala.id)
    db.add_all([*cores.values(), me1, m2])
    await db.flush()
    db.add_all(
        [
            ProdutoRegra(
                sku_base="b096.20+a075+bp003+a076",
                cor_id=cores["Champanhe"].id,
                produto_modelo_id=me1.id,
            ),
            ProdutoRegra(sku_base="b001.24", cor_id=cores["Branco"].id, produto_modelo_id=m2.id),
            ProdutoRegra(sku_base="dg009+a004+a019", cor_id=cores["Cinza"].id),
        ]
    )
    await db.commit()
    simples = {
        "b096.20.pi": "Mala Executiva ME1 tamanho 20 - Champanhe",
        "a075.pi": "Relógio A075",
        "bp003.pi": "Tag BP003",
        "a076.pi": "Relógio A076",
        "b001.24.pi": "Mala Lisa M2 DT DTLG014 tamanho 24 - Branco",
        "dg009.pi": "Uranyx S7 32.256 - Cinza",
        "a004.pi": "Relógio A004",
        "a019.pi": "Tag A019",
    }
    for sku, nome in simples.items():
        erp.command("criar-" + sku, "product.create", {"sku": sku, "name": nome, "kind": "simple"})
        _saldo(erp, sku, 1)
    mala_kit = ("b096.20.pi", "a075.pi", "bp003.pi", "a076.pi")
    _kit(erp, "+".join(mala_kit), *mala_kit)
    _kit(erp, "dg009.pi+a004.pi+a019.pi", "dg009.pi", "a004.pi", "a019.pi")

    auth_as(await _pessoa(db, make_user, ["pi"]))
    r = await client.get("/api/estoque/consulta")
    assert r.status_code == 200, r.text
    antes = {p["sku"]: p["descricao"] for p in r.json()["data"]}

    # O Produto modelo fabricante digitado no cadastro (M-250).
    await db.execute(
        update(ProdutoRegra)
        .where(ProdutoRegra.sku_base == "b001.24")
        .values(produto_modelo_fabricante="DT - DTLG014 - DT16")
    )
    await db.commit()
    r = await client.get("/api/estoque/consulta")
    assert r.status_code == 200, r.text
    d = {p["sku"]: p for p in r.json()["data"]}
    assert all(set(p) == CAMPOS for p in d.values())

    def campos(sku):
        return tuple(d[sku][c] for c in ("cor", "produto_modelo", "produto_modelo_fabricante"))

    assert campos("b096.20.pi+a075.pi+bp003.pi+a076.pi") == ("Champanhe", "ME1 Executivo", "")
    assert campos("b001.24.pi") == ("Branco", "M2 Lisa", "DT - DTLG014 - DT16")
    assert campos("dg009.pi+a004.pi+a019.pi") == ("Cinza", None, "")
    # Sem cadastro: vazio.
    assert d["a004.pi"]["produto_modelo_fabricante"] == ""
    # A Descrição é a mesma de antes do Produto modelo fabricante, em todas as linhas.
    assert {s: p["descricao"] for s, p in d.items()} == antes
    # M-639: e é o nome gravado (a mala do Produto modelo ME1 e o celular com cor).
    assert d["b096.20.pi"]["descricao"] == "Mala Executiva ME1 tamanho 20 - Champanhe"
    assert d["dg009.pi"]["descricao"] == "Uranyx S7 32.256 - Cinza"
    assert all(p["descricao"] == p["nome"] for p in d.values())


@pytest.mark.asyncio
async def test_m639_descricao_igual_ao_cadastro_com_o_layout_que_for(
    db, client, auth_as, make_user, erp, cena  # noqa: F811
):
    """M-639: o exemplo de produção (11/12/2026). O kit b096.20+a075+bp003+a076 está gravado
    "Mala ME1 20 Acessorios" (Produto modelo ME1 Executivo, centro Mala) e a consulta mostrava
    "Mala 20 Acessorios"; o celular salvado z2839 mostrava sem a cor. Agora: o nome gravado."""
    from app.models import (
        CentroCusto,
        ProdutoCadastro,
        ProdutoCadastroTipo,
        ProdutoRegra,
        ProdutoRegraCondicao,
    )
    from app.models.produto_cadastro import CHAVE_COR, CHAVE_MODELO

    mala = CentroCusto(nome="Mala")
    db.add(mala)
    await db.flush()

    def tipo(chave):
        return select(ProdutoCadastroTipo.id).where(ProdutoCadastroTipo.chave == chave)

    champanhe = ProdutoCadastro(tipo_id=await db.scalar(tipo(CHAVE_COR)), nome="Champanhe")
    me1 = ProdutoCadastro(
        tipo_id=await db.scalar(tipo(CHAVE_MODELO)), nome="ME1 Executivo", centro_custo_id=mala.id
    )
    db.add_all([champanhe, me1])
    await db.flush()
    preto = await db.scalar(select(ProdutoCadastro.id).where(ProdutoCadastro.nome == "Preto"))
    salvado = await db.scalar(select(ProdutoCadastro.id).where(ProdutoCadastro.nome == "Salvado"))
    db.add_all(
        [
            ProdutoRegra(
                sku_base=b,
                cor_id=champanhe.id,
                produto_modelo_id=me1.id,
                centro_custo_id=mala.id,
            )
            for b in ("b096.20", "b096.20+a075+bp003+a076")
        ]
        + [ProdutoRegra(sku_base="z2839", cor_id=preto)]
    )
    if salvado:
        db.add(ProdutoRegraCondicao(sku_base="z2839", condicao_id=salvado))
    await db.commit()
    nomes = {
        "b096.20.pi": "Mala ME1 20",
        "a075.pi": "Relógio A075",
        "bp003.pi": "Tag BP003",
        "a076.pi": "Relógio A076",
        "z2839.pi": "Uranyx F105 12.64 - Preto + cartão 64GB SALVADO",
    }
    for sku, nome in nomes.items():
        erp.command("criar-" + sku, "product.create", {"sku": sku, "name": nome, "kind": "simple"})
        _saldo(erp, sku, 1)
    pecas = ("b096.20.pi", "a075.pi", "bp003.pi", "a076.pi")
    kit = "+".join(pecas)
    erp.command(
        "criar-" + kit,
        "product.create",
        {
            "sku": kit,
            "name": "Mala ME1 20 Acessorios",
            "kind": "kit",
            "components": [{"sku": p, "quantity": "1"} for p in pecas],
        },
    )

    auth_as(await _pessoa(db, make_user, ["pi"]))
    r = await client.get("/api/estoque/consulta")
    assert r.status_code == 200, r.text
    d = {p["sku"]: p for p in r.json()["data"]}
    assert (d[kit]["kit"], d[kit]["descricao"], d[kit]["produto_modelo"]) == (
        True,
        "Mala ME1 20 Acessorios",
        "ME1 Executivo",
    )
    assert d["b096.20.pi"]["descricao"] == "Mala ME1 20"
    assert (d["z2839.pi"]["descricao"], d["z2839.pi"]["cor"]) == (
        "Uranyx F105 12.64 - Preto + cartão 64GB SALVADO",
        "Preto",
    )
    assert all(p["descricao"] == p["nome"] for p in d.values() if p["nome"])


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
