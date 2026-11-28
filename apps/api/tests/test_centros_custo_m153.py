"""Cadastros › Centro de custo, M-153 (Harry 28/11/2026), etapa 1 — a caixinha "Tabela de Preços".

Cobre:
- a lista manda a marca `tabela_precos` (Celular, Eletro e Mala sempre marcados);
- marcar (só administrador; o servidor recusa os outros) cria, numa operação só, a raiz ATIVA em
  Segmentos com o nome do centro e grava segment_id ("Contas Brinquedos"); marcar de novo não cria
  outra; nome já usado por outra raiz é recusado sem criar nada; slug repetido ganha "-2";
- os fixos não desmarcam; renomear o centro marcado renomeia a raiz (o slug não);
- o marcado aceita categoria de venda (a recusa fica só para o desmarcado, com a frase nova); o
  menu e a lista de Categoria de venda só têm os marcados;
- desmarcar: só sem categoria de venda (nem desativada), conta ou linha; aceito, limpa segment_id e
  apaga a raiz vazia; a lixeira do centro marcado faz a mesma conferência e o mesmo fim da raiz;
- TRAVAS: a raiz do centro novo e os filhos dela saem do produto (tela Produtos: PATCH e em lote) e
  da linha da Tabela de Preços (linha nova, PATCH por segment_id ou por departamento, importação),
  com o GET /api/segments dizendo quais são (`fora_do_produto`); as telas da Tabela de Preços e
  Lojas não dão erro com o departamento novo;
- a 0528 sobe igual ao modelo (verdadeira nos que têm raiz), desce e sobe de novo.
Só dados FALSOS.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import select, text

from app.models import (
    Base,
    CentroCusto,
    PricingAccount,
    PricingPlatform,
    PricingProduct,
    Product,
    Segment,
    UserRole,
)

pytestmark = pytest.mark.asyncio

ROTA = "/api/centros-custo"
VENDA = "/api/produto-cadastros/categorias-venda"
MSG_SO_MARCADOS = (
    "Categoria de venda só em centro de custo marcado na Tabela de Preços "
    "(Cadastros › Centro de custo)."
)


@pytest.fixture
async def base(db):
    """Celular, Mala, Eletro (fixos, com 2 categorias cada) e o Catálogo antigo, como a 0514."""
    raizes = {
        nome: Segment(name=nome, slug=slug, sort_order=i)
        for i, (nome, slug) in enumerate(
            (
                ("Celular", "celular"),
                ("Mala", "mala"),
                ("Eletro", "eletro"),
                ("Catálogo", "catalogo"),
            )
        )
    }
    db.add_all(raizes.values())
    await db.flush()
    filhos = {}
    for nome, raiz in raizes.items():
        for i in range(2):
            s = Segment(parent_id=raiz.id, name=f"{nome} {i + 1}", slug=f"t{i}", sort_order=i)
            db.add(s)
            filhos[f"{nome}/{i + 1}"] = s
    ccs = {
        n: CentroCusto(nome=n, segment_id=raizes[n].id, fixo=True, tabela_precos=True)
        for n in ("Celular", "Eletro", "Mala")
    }
    db.add_all(ccs.values())
    await db.commit()
    return {"raiz": raizes, "filho": filhos, "cc": ccs}


async def _admin(make_user, auth_as):
    u = await make_user(role=UserRole.ADMIN)
    auth_as(u)
    return u


async def _centro(db, centro_id) -> CentroCusto:
    return (
        await db.execute(
            select(CentroCusto)
            .where(CentroCusto.id == centro_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


async def _raizes(db) -> list[tuple[str, str, bool]]:
    return [
        (s.name, s.slug, s.active)
        for s in (
            await db.execute(
                select(Segment)
                .where(Segment.parent_id.is_(None))
                .order_by(Segment.sort_order)
                .execution_options(populate_existing=True)
            )
        ).scalars()
    ]


async def _marcar(client, centro_id, valor: bool = True):
    return await client.patch(f"{ROTA}/{centro_id}/tabela-precos", json={"tabela_precos": valor})


async def _brinquedos_marcado(client) -> dict:
    novo = (await client.post(ROTA, json={"nome": "Brinquedos"})).json()
    r = await _marcar(client, novo["id"])
    assert r.status_code == 200, r.text
    return r.json()


# ================================================================ lista e marcar


async def test_lista_manda_a_marca_e_os_fixos_vem_marcados(client, db, make_user, auth_as, base):
    # Fixo com a coluna falsa (antes da 0528): continua marcado.
    db.add(CentroCusto(nome="Brinquedos"))
    base["cc"]["Mala"].tabela_precos = False
    await db.commit()
    auth_as(await make_user(permissions={"cadastro_produtos": {"view": True}}))
    r = await client.get(ROTA)
    assert r.status_code == 200, r.text
    assert [(c["nome"], c["tabela_precos"], c["tabela_contas"]) for c in r.json()] == [
        ("Celular", True, "Contas Celular"),
        ("Eletro", True, "Contas Eletro"),
        ("Mala", True, "Contas Mala"),
        ("Brinquedos", False, None),
    ]


async def test_marcar_cria_a_raiz_ativa_numa_operacao_so(client, db, make_user, auth_as, base):
    await _admin(make_user, auth_as)
    novo = (await client.post(ROTA, json={"nome": "Brinquedos"})).json()
    assert novo["tabela_precos"] is False and novo["segment_id"] is None
    r = await _marcar(client, novo["id"])
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["tabela_precos"] is True
    assert out["tabela_contas"] == "Contas Brinquedos"
    assert out["segment_id"] is not None
    raiz = await db.get(Segment, out["segment_id"])
    await db.refresh(raiz)
    assert (raiz.name, raiz.slug, raiz.active, raiz.parent_id) == (
        "Brinquedos",
        "brinquedos",
        True,
        None,
    )
    assert raiz.sort_order == 4, "depois das raízes que já existem"
    # Marcar de novo não cria outra raiz.
    antes = await _raizes(db)
    r = await _marcar(client, novo["id"])
    assert r.status_code == 200
    assert r.json()["segment_id"] == out["segment_id"]
    assert await _raizes(db) == antes
    # Vira botão: o GET /api/segments traz a raiz ativa, marcada como fora do produto.
    segs = {s["name"]: s for s in (await client.get("/api/segments")).json()}
    assert segs["Brinquedos"]["active"] is True
    assert segs["Brinquedos"]["fora_do_produto"] is True
    assert not any(segs[n]["fora_do_produto"] for n in ("Celular", "Mala", "Eletro", "Catálogo"))


async def test_so_administrador_marca_ou_desmarca(client, db, make_user, auth_as, base):
    await _admin(make_user, auth_as)
    novo = (await client.post(ROTA, json={"nome": "Brinquedos"})).json()
    antes = await _raizes(db)
    auth_as(await make_user(permissions={"cadastro_produtos": {"view": True, "edit": True}}))
    for valor in (True, False):
        r = await _marcar(client, novo["id"], valor)
        assert r.status_code == 403, r.text
    assert await _raizes(db) == antes
    assert (await _centro(db, novo["id"])).tabela_precos is False


async def test_fixos_ficam_marcados(client, db, make_user, auth_as, base):
    await _admin(make_user, auth_as)
    for nome in ("Celular", "Eletro", "Mala"):
        cc = base["cc"][nome]
        r = await _marcar(client, cc.id, False)
        assert r.status_code == 409, nome
        assert r.json()["detail"] == {
            "code": "centro_fixo_tabela",
            "mensagem": "Celular, Eletro e Mala ficam sempre na Tabela de Preços.",
        }
        r = await _marcar(client, cc.id, True)
        assert r.status_code == 200
        assert r.json()["segment_id"] == str(base["raiz"][nome].id), "nada muda"
        assert (await _centro(db, cc.id)).segment_id == base["raiz"][nome].id


async def test_nome_de_outra_raiz_recusa_e_slug_repetido_ganha_sufixo(
    client, db, make_user, auth_as, base
):
    await _admin(make_user, auth_as)
    novo = (await client.post(ROTA, json={"nome": "Brinquedos"})).json()
    # Alguém criou, em Cadastros › Segmentos, uma raiz com o mesmo nome depois do centro.
    db.add(Segment(name="BRINQUEDOS", slug="brinq", sort_order=9))
    await db.commit()
    antes = await _raizes(db)
    r = await _marcar(client, novo["id"])
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["code"] == "nome_de_raiz"
    assert "BRINQUEDOS" in r.json()["detail"]["mensagem"]
    assert await _raizes(db) == antes, "nada criado"
    assert (await _centro(db, novo["id"])).segment_id is None
    # Outra raiz com o mesmo slug (nome diferente): a nova ganha "-2".
    outro = (await client.post(ROTA, json={"nome": "Pets"})).json()
    db.add(Segment(name="Animais", slug="pets", sort_order=10))
    await db.commit()
    r = await _marcar(client, outro["id"])
    assert r.status_code == 200, r.text
    raiz = await db.get(Segment, r.json()["segment_id"])
    assert raiz.slug == "pets-2"


async def test_renomear_o_marcado_renomeia_a_raiz(client, db, make_user, auth_as, base):
    await _admin(make_user, auth_as)
    b = await _brinquedos_marcado(client)
    r = await client.patch(f"{ROTA}/{b['id']}", json={"nome": "Brinquedos e Jogos"})
    assert r.status_code == 200, r.text
    assert r.json()["tabela_contas"] == "Contas Brinquedos e Jogos"
    raiz = await db.get(Segment, b["segment_id"])
    await db.refresh(raiz)
    assert (raiz.name, raiz.slug) == ("Brinquedos e Jogos", "brinquedos")


# ================================================================ categoria de venda


async def test_marcado_recebe_categoria_de_venda_desmarcado_nao(
    client, db, make_user, auth_as, base
):
    await _admin(make_user, auth_as)
    desmarcado = (await client.post(ROTA, json={"nome": "Pets"})).json()
    r = await client.post(VENDA, json={"centro_custo_id": desmarcado["id"], "nome": "Rações"})
    assert r.status_code == 409
    assert r.json()["detail"] == {
        "code": "categoria_venda_centro_sem_raiz",
        "mensagem": MSG_SO_MARCADOS,
    }
    b = await _brinquedos_marcado(client)
    r = await client.post(VENDA, json={"centro_custo_id": b["id"], "nome": "Pelúcias"})
    assert r.status_code == 201, r.text
    assert r.json()["centro_custo"] == "Brinquedos"
    lista = (await client.get("/api/produto-cadastros")).json()
    menu = {c["nome"]: c["aceita_categoria"] for c in lista["centros_custo"]}
    assert menu == {
        "Celular": True,
        "Eletro": True,
        "Mala": True,
        "Brinquedos": True,
        "Pets": False,
    }
    vendas = [
        (c["centro_custo"], c["nome"])
        for c in lista["cadastros"]
        if c["tipo_chave"] == "categoria_venda"
    ]
    assert ("Brinquedos", "Pelúcias") in vendas
    assert {centro for centro, _ in vendas} == {"Celular", "Eletro", "Mala", "Brinquedos"}


# ================================================================ desmarcar e lixeira


async def test_desmarcar_so_sem_categoria_conta_ou_linha(client, db, make_user, auth_as, base):
    dono = await _admin(make_user, auth_as)
    b = await _brinquedos_marcado(client)
    raiz_id = b["segment_id"]
    # Categoria de venda desativada também segura.
    cat = Segment(parent_id=raiz_id, name="Pelúcias", slug="pelucias", sort_order=0, active=False)
    db.add(cat)
    await db.commit()
    r = await _marcar(client, b["id"], False)
    assert r.status_code == 409, r.text
    d = r.json()["detail"]
    assert d["code"] == "centro_em_uso_na_tabela"
    assert d["mensagem"] == (
        "“Brinquedos” não pode sair da Tabela de Preços: tem 1 categoria de venda. Só sai sem "
        "categoria de venda (nem desativada), sem conta na aba Contas e sem linha na Tabela de "
        "Preços."
    )
    assert (await _centro(db, b["id"])).tabela_precos is True, "a caixinha volta marcada"
    await db.delete(await db.get(Segment, cat.id))
    await db.commit()
    # Conta na aba Contas.
    conta = PricingAccount(
        user_id=dono.id, name="loja b", platform=PricingPlatform.SHOPEE, segment_id=raiz_id
    )
    db.add(conta)
    await db.commit()
    r = await _marcar(client, b["id"], False)
    assert r.status_code == 409
    assert "1 conta na aba Contas" in r.json()["detail"]["mensagem"]
    await db.delete(conta)
    await db.commit()
    # Linha na Tabela de Preços (dado antigo: a trava não deixa criar pela API).
    linha = PricingProduct(user_id=dono.id, sku="z1", name="Z", segment_id=raiz_id)
    db.add(linha)
    await db.commit()
    r = await _marcar(client, b["id"], False)
    assert r.status_code == 409
    assert "1 linha na Tabela de Preços" in r.json()["detail"]["mensagem"]
    await db.delete(linha)
    await db.commit()
    # Livre: desmarca numa operação só — limpa segment_id e apaga a raiz vazia.
    r = await _marcar(client, b["id"], False)
    assert r.status_code == 200, r.text
    assert (r.json()["tabela_precos"], r.json()["segment_id"], r.json()["tabela_contas"]) == (
        False,
        None,
        None,
    )
    assert (
        await db.execute(select(Segment.id).where(Segment.id == raiz_id))
    ).scalar_one_or_none() is None, "a raiz vazia saiu"
    assert "Brinquedos" not in [n for n, _s, _a in await _raizes(db)]
    # Desmarcar de novo: nada muda.
    r = await _marcar(client, b["id"], False)
    assert r.status_code == 200


async def test_lixeira_do_centro_marcado_leva_a_raiz(client, db, make_user, auth_as, base):
    await _admin(make_user, auth_as)
    b = await _brinquedos_marcado(client)
    r = await client.post(VENDA, json={"centro_custo_id": b["id"], "nome": "Pelúcias"})
    assert r.status_code == 201
    r = await client.delete(f"{ROTA}/{b['id']}")
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "centro_em_uso"
    assert "Brinquedos" in [n for n, _s, _a in await _raizes(db)]
    cat = (
        await db.execute(select(Segment).where(Segment.parent_id == b["segment_id"]))
    ).scalar_one()
    r = await client.delete(f"{VENDA}/{cat.id}")
    assert r.status_code == 204, r.text
    r = await client.delete(f"{ROTA}/{b['id']}")
    assert r.status_code == 204, r.text
    assert "Brinquedos" not in [n for n, _s, _a in await _raizes(db)]
    assert (
        await db.execute(select(CentroCusto.id).where(CentroCusto.id == b["id"]))
    ).scalar_one_or_none() is None


# ================================================================ travas da etapa 1


async def test_raiz_nova_e_filhos_fora_do_produto(client, db, make_user, auth_as, base):
    dono = await _admin(make_user, auth_as)
    b = await _brinquedos_marcado(client)
    r = await client.post(VENDA, json={"centro_custo_id": b["id"], "nome": "Pelúcias"})
    assert r.status_code == 201
    cat_id = (
        await db.execute(select(Segment.id).where(Segment.parent_id == b["segment_id"]))
    ).scalar_one()
    produto = Product(user_id=dono.id, sku="p1", name="P1", segment_id=base["filho"]["Mala/1"].id)
    outro = Product(user_id=dono.id, sku="p2", name="P2")
    db.add_all([produto, outro])
    await db.commit()
    for sid in (b["segment_id"], cat_id):
        r = await client.patch(f"/api/products/{produto.id}", json={"segment_id": str(sid)})
        assert r.status_code == 409, r.text
        assert r.json()["detail"]["code"] == "segmento_centro_novo_produto"
        r = await client.post(
            "/api/products/bulk-segment",
            json={"product_ids": [str(produto.id), str(outro.id)], "segment_id": str(sid)},
        )
        assert r.status_code == 409, r.text
    linhas = (
        await db.execute(
            select(Product.sku, Product.segment_id)
            .order_by(Product.sku)
            .execution_options(populate_existing=True)
        )
    ).all()
    assert linhas == [("p1", base["filho"]["Mala/1"].id), ("p2", None)], "nada gravado"
    # Os de Celular, Eletro e Mala continuam.
    r = await client.patch(
        f"/api/products/{produto.id}", json={"segment_id": str(base["filho"]["Celular/2"].id)}
    )
    assert r.status_code == 200, r.text
    # O GET /api/segments diz quais ficam fora (a raiz e os filhos); o /tree também.
    segs = {s["id"]: s["fora_do_produto"] for s in (await client.get("/api/segments")).json()}
    assert segs[b["segment_id"]] is True and segs[str(cat_id)] is True
    assert sum(segs.values()) == 2
    arvore = (await client.get("/api/segments/tree")).json()
    brinq = next(n for n in arvore if n["name"] == "Brinquedos")
    assert brinq["fora_do_produto"] is True
    assert [c["fora_do_produto"] for c in brinq["children"]] == [True]
    assert not any(n["fora_do_produto"] for n in arvore if n["name"] != "Brinquedos")


async def test_raiz_nova_e_filhos_fora_da_linha_da_tabela(client, db, make_user, auth_as, base):
    dono = await _admin(make_user, auth_as)
    b = await _brinquedos_marcado(client)
    r = await client.post(VENDA, json={"centro_custo_id": b["id"], "nome": "Pelúcias"})
    assert r.status_code == 201
    cat_id = (
        await db.execute(select(Segment.id).where(Segment.parent_id == b["segment_id"]))
    ).scalar_one()
    corpo = {"sku": "t1", "name": "T1", "cost_kit1": "10.00"}
    # Linha nova: pelo departamento + product_type e pelo segment_id explícito.
    for extra in (
        {"department": "brinquedos", "product_type": 1},
        {"segment_id": b["segment_id"]},
        {"segment_id": str(cat_id)},
    ):
        r = await client.post("/api/pricing/products", json={**corpo, **extra})
        assert r.status_code == 409, (extra, r.text)
        assert r.json()["detail"]["code"] == "segmento_centro_novo_linha"
    assert (await db.execute(select(PricingProduct.id))).first() is None
    # PATCH de uma linha de Mala: nem por segment_id nem por departamento.
    linha = PricingProduct(
        user_id=dono.id, sku="b1", name="Mala", segment_id=base["filho"]["Mala/1"].id
    )
    db.add(linha)
    await db.commit()
    for corpo_patch in (
        {"segment_id": str(cat_id)},
        {"segment_id": b["segment_id"]},
        {"department": "brinquedos", "product_type": 1},
    ):
        r = await client.patch(f"/api/pricing/products/{linha.id}", json=corpo_patch)
        assert r.status_code == 409, (corpo_patch, r.text)
    await db.refresh(linha)
    assert linha.segment_id == base["filho"]["Mala/1"].id
    # Importação: recusada inteira, sem gravar nada.
    r = await client.post(
        "/api/pricing/products/import",
        json={
            "items": [
                {"sku": "c1", "name": "C1", "department": "celular", "product_type": 1},
                {"sku": "t2", "name": "T2", "department": "brinquedos", "product_type": 1},
            ]
        },
    )
    assert r.status_code == 409, r.text
    skus = (await db.execute(select(PricingProduct.sku))).scalars().all()
    assert skus == ["b1"]
    # Mala continua aceitando linha nova.
    r = await client.post(
        "/api/pricing/products", json={**corpo, "department": "mala", "product_type": 1}
    )
    assert r.status_code == 201, r.text


async def test_telas_da_tabela_e_lojas_nao_dao_erro_com_o_departamento_novo(
    client, db, make_user, auth_as, base
):
    dono = await _admin(make_user, auth_as)
    await _brinquedos_marcado(client)
    # Uma linha de Mala: o botão do centro novo continua abrindo a tabela sem linhas.
    db.add(
        PricingProduct(
            user_id=dono.id, sku="b1", name="Mala", segment_id=base["filho"]["Mala/1"].id
        )
    )
    await db.commit()
    for url in (
        "/api/pricing/accounts?department=brinquedos",
        "/api/pricing/products?department=brinquedos",
        "/api/pricing/overrides?department=brinquedos",
        "/api/pricing/grid?department=brinquedos",
        "/api/pricing/store-info",
        "/api/segments",
        "/api/segments/tree",
        "/api/produto-cadastros",
        ROTA,
    ):
        r = await client.get(url)
        assert r.status_code == 200, (url, r.text)
    assert (await client.get("/api/pricing/products?department=brinquedos")).json() == []
    assert [
        p["sku"] for p in (await client.get("/api/pricing/products?department=mala")).json()
    ] == ["b1"]
    assert (await client.get("/api/pricing/accounts?department=brinquedos")).json() == []
    assert (await client.get("/api/pricing/grid?department=brinquedos")).json()["products"] == []


# ================================================================ migration 0528

_VERSOES = Path(__file__).resolve().parent.parent / "alembic" / "versions"


def _carregar():
    spec = importlib.util.spec_from_file_location(
        "migration_0528", _VERSOES / "0528_centros_custo_tabela_precos.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _coluna(db, schema: str) -> list[tuple]:
    return [
        tuple(r)
        for r in (
            await db.execute(
                text(
                    "SELECT column_name, udt_name, is_nullable, column_default"
                    " FROM information_schema.columns WHERE table_schema = :s"
                    " AND table_name = 'centros_custo' AND column_name = 'tabela_precos'"
                ),
                {"s": schema},
            )
        ).all()
    ]


async def _passo(db, mod, nome: str) -> None:
    def _rodar(conn) -> None:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            getattr(mod, nome)()

    conn = await db.connection()
    await conn.run_sync(_rodar)
    await db.commit()


async def test_migration_0528_sobe_igual_ao_modelo_e_desce(db):
    mod = _carregar()
    assert (mod.revision, mod.down_revision) == (
        "0528_centros_custo_tabela_precos",
        "0527_marcas_classes_inpi",
    )
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    raiz = Path(__file__).resolve().parent.parent
    cfg = Config(str(raiz / "alembic.ini"))
    cfg.set_main_option("script_location", str(raiz / "alembic"))
    assert ScriptDirectory.from_config(cfg).get_heads() == ["0528_centros_custo_tabela_precos"]

    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0528"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    await db.execute(
        text(
            f'CREATE TABLE "{rascunho}".centros_custo (id uuid PRIMARY KEY, nome varchar(60) '
            "NOT NULL, segment_id uuid, fixo boolean NOT NULL DEFAULT false)"
        )
    )
    await db.execute(
        text(
            f'INSERT INTO "{rascunho}".centros_custo (id, nome, segment_id, fixo) VALUES '
            "(gen_random_uuid(), 'Celular', gen_random_uuid(), true), "
            "(gen_random_uuid(), 'Mala', gen_random_uuid(), true), "
            "(gen_random_uuid(), 'Brinquedos', NULL, false)"
        )
    )
    await db.commit()
    mod.SCHEMA = rascunho

    async def linhas():
        return (
            await db.execute(
                text(f'SELECT nome, tabela_precos FROM "{rascunho}".centros_custo ORDER BY nome')
            )
        ).all()

    try:
        await _passo(db, mod, "upgrade")
        feito = await _coluna(db, rascunho)
        assert len(feito) == 1
        assert feito == await _coluna(db, modelo)
        assert await linhas() == [("Brinquedos", False), ("Celular", True), ("Mala", True)]
        await _passo(db, mod, "downgrade")
        assert await _coluna(db, rascunho) == []
        await _passo(db, mod, "upgrade")
        assert await _coluna(db, rascunho) == feito
        assert await linhas() == [("Brinquedos", False), ("Celular", True), ("Mala", True)]
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()
