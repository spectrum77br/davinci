"""M-982 (Prévia 173, Parte C1; 16/12/2026): os centros de custo que a pessoa enxerga.

O dono: "coloque dentro do usuario um campo para selecionar qual centro de custo ele pode enxergar,
ele so conseguira ver os produtos do centro de custo que ele tiver acesso" (ex.: a marrocos só com
Mala).

- `users.centros_custo` (migration 0679): NULL = todos; o PATCH /api/users/{id} confere, recusa o
  vazio e o que não existe, grava NULL com todos marcados e não aceita lista no administrador.
- /api/auth/me manda `centros_custo` e `centros_departamentos` (as abas que a tela mostra).
- services/centro_custo_acesso: a regra da pessoa e o centro do produto (o mesmo do Produtos 2).
- A cerca: Vendas (/grid, /products, Faturamento), Compras (todas as rotas), Pedidos (a busca do
  Alterar/Incluir e a gravação) e os Anúncios do Estoque. O administrador e quem tem todos os
  centros: como antes. A lista de Pedidos não é filtrada (não é tocada aqui).
Só dados de teste; nenhuma rede (o ERP dos Anúncios é uma resposta de mentira).
"""

from __future__ import annotations

import importlib.util
import uuid
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text

from app.main import app
from app.models import (
    CentroCusto,
    ImportLote,
    PricingProduct,
    Product,
    ProductCategory,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    Segment,
    UserRole,
)
from app.models.base import Base
from app.models.produto_cadastro import CHAVE_TAG_ENVIO
from app.routers import pedido_alteracoes as rotas_alteracoes
from app.services import centro_custo_acesso as cca
from app.services import estoque_anuncios, importacao_estoque
from app.services import pedido_alteracoes as alteracoes
from tests.test_estoque_movimentacao import variantes  # noqa: F401 (fixture)
from tests.test_faturamento_departments import (  # noqa: F401 (fixture)
    _POR_DEPARTAMENTO,
    PERIOD,
    _row_key,
    _seed_revenue,
    department_roster,
)

pytestmark = pytest.mark.asyncio

FORA = {"detail": {"code": cca.CODE_FORA, "message": cca.MSG_FORA}}
VENDAS = {
    "tabela_precos": {"view": True},
    "tabela_precos_produtos": {"view": True},
    "faturamento": {"view": True},
}
COMPRAS = {"importacao": {"view": True, "edit": True}}


@pytest_asyncio.fixture
async def cena(db, make_user):
    """As raízes Celular, Eletro e Mala (cada uma com um tipo) e o Catálogo; os centros fixos
    ligados a elas e o Insumos sem raiz; as tags de envio; uma linha da Vendas em cada centro."""
    admin = await make_user(role=UserRole.ADMIN)
    tipo = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    db.add(tipo)
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tipo.id, nome=t) for t in (".cd", ".ci", ".pi", ".sp"))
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
        for s, sku in (("celular", "dg900"), ("mala", "b005"), ("eletro", "uaf001"))
    }
    linha["catalogo"] = PricingProduct(
        user_id=admin.id, sku="cat001", name="Linha do catálogo", segment_id=folha["catalogo"].id
    )
    db.add_all(linha.values())
    await db.commit()
    return SimpleNamespace(admin=admin, raiz=raiz, folha=folha, centro=centro, linha=linha)


async def _pessoa(db, make_user, centros, permissions=None, **kw):
    u = await make_user(role=UserRole.USER, permissions=permissions or {}, **kw)
    u.centros_custo = None if centros is None else [str(c) for c in centros]
    await db.commit()
    return u


def _ids(cena, *nomes):
    return [cena.centro[n].id for n in nomes]


# ─────────────────────────────────────────────── a migration 0679


ARQUIVO_0679 = Path(__file__).parents[1] / "alembic/versions/0679_usuario_centros_custo.py"


def _carregar(arquivo: Path, nome: str):
    spec = importlib.util.spec_from_file_location(nome, arquivo)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _rodar(db, mod, passo: str) -> None:
    def rodar(conexao):
        with Operations.context(MigrationContext.configure(conexao)):
            getattr(mod, passo)()

    await (await db.connection()).run_sync(rodar)
    await db.commit()


async def test_migration_0679_sobe_e_desce_e_todos_ficam_null(db, make_user):
    """A 0679 cria `users.centros_custo` (JSONB, NULL) igual ao model, depois da 0678; quem já
    existe fica NULL (todos os centros); o downgrade tira a coluna e o upgrade a põe de volta."""
    mod = _carregar(ARQUIVO_0679, "m0679")
    assert (mod.revision, mod.down_revision) == (
        "0679_usuario_centros_custo",
        "0678_usuarios_excluidos",
    )
    mod.SCHEMA = Base.metadata.schema
    u = await make_user()
    coluna = text(
        "SELECT data_type, is_nullable, column_default FROM information_schema.columns"
        " WHERE table_schema = :s AND table_name = 'users' AND column_name = 'centros_custo'"
    )
    do_model = (await db.execute(coluna, {"s": Base.metadata.schema})).all()
    assert do_model == [("jsonb", "YES", None)]
    await _rodar(db, mod, "downgrade")
    try:
        assert (await db.execute(coluna, {"s": Base.metadata.schema})).all() == []
    finally:
        await _rodar(db, mod, "upgrade")
    assert (await db.execute(coluna, {"s": Base.metadata.schema})).all() == do_model
    valor = await db.scalar(
        text(f'SELECT centros_custo FROM "{Base.metadata.schema}".users WHERE id = :i'),  # noqa: S608
        {"i": u.id},
    )
    assert valor is None


# ─────────────────────────────────────────────── o campo no usuário


async def test_patch_grava_confere_e_recusa(db, client, make_user, auth_as, cena):
    auth_as(cena.admin)
    marrocos = await _pessoa(db, make_user, None)
    rota = f"/api/users/{marrocos.id}"

    async def patch(valor):
        return await client.patch(rota, json={"centros_custo": valor})

    r = await patch([str(cena.centro["mala"].id)])
    assert r.status_code == 200, r.text
    assert r.json()["centros_custo"] == [str(cena.centro["mala"].id)]
    assert (await client.get(rota)).json()["centros_custo"] == [str(cena.centro["mala"].id)]
    # Na ordem do cadastro (Celular, Eletro, Mala, os novos), sem repetir.
    r = await patch([str(i) for i in _ids(cena, "mala", "celular", "mala")])
    assert r.json()["centros_custo"] == [str(i) for i in _ids(cena, "celular", "mala")]
    # Vazio: recusado (o servidor também recusa, como a tela).
    r = await patch([])
    assert r.status_code == 400
    assert r.json()["detail"] == {
        "code": "centro_obrigatorio",
        "mensagem": "Marque ao menos um centro de custo.",
    }
    # O que não está em Cadastros › Centro de custo: recusado, nada muda.
    for valor in ([str(uuid.uuid4())], ["mala"], [str(cena.centro["mala"].id), "x"]):
        r = await patch(valor)
        assert r.status_code == 400, valor
        assert r.json()["detail"]["code"] == "centro_inexistente"
    assert (await client.get(rota)).json()["centros_custo"] == [
        str(i) for i in _ids(cena, "celular", "mala")
    ]
    # Todos marcados = NULL (também os criados depois); null também.
    r = await patch([str(c.id) for c in cena.centro.values()])
    assert r.status_code == 200 and r.json()["centros_custo"] is None
    await patch([str(cena.centro["mala"].id)])
    r = await patch(None)
    assert r.status_code == 200 and r.json()["centros_custo"] is None
    # Sem o campo, nada muda.
    await patch([str(cena.centro["eletro"].id)])
    r = await client.patch(rota, json={"tuta": "x"})
    assert r.json()["centros_custo"] == [str(cena.centro["eletro"].id)]
    # Na lista de usuários também.
    lista = (await client.get("/api/users", params={"per_page": 200})).json()["items"]
    assert next(u for u in lista if u["id"] == str(marrocos.id))["centros_custo"] == [
        str(cena.centro["eletro"].id)
    ]


async def test_administrador_ve_todos_e_nao_grava_lista(db, client, make_user, auth_as, cena):
    auth_as(cena.admin)
    outro_admin = await make_user(role=UserRole.ADMIN)
    rota = f"/api/users/{outro_admin.id}"
    r = await client.patch(rota, json={"centros_custo": [str(cena.centro["mala"].id)]})
    assert r.status_code == 422
    assert r.json()["detail"] == {
        "code": "admin_todos_centros",
        "mensagem": "Administrador vê todos os centros de custo.",
    }
    r = await client.patch(rota, json={"centros_custo": None})
    assert r.status_code == 200 and r.json()["centros_custo"] is None


async def test_me_manda_os_centros_e_os_departamentos(db, client, make_user, auth_as, cena):
    async def me(u):
        auth_as(u)
        r = await client.get("/api/auth/me")
        assert r.status_code == 200, r.text
        return r.json()["centros_custo"], r.json()["centros_departamentos"]

    mala = await _pessoa(db, make_user, _ids(cena, "mala"))
    assert await me(mala) == ([str(cena.centro["mala"].id)], ["mala"])
    dois = await _pessoa(db, make_user, _ids(cena, "mala", "celular"))
    assert await me(dois) == (
        [str(i) for i in _ids(cena, "celular", "mala")],
        ["celular", "mala"],
    )
    # Insumos não tem raiz: nenhum departamento (nenhuma aba de Vendas nem de Compras).
    insumos = await _pessoa(db, make_user, _ids(cena, "insumos"))
    assert await me(insumos) == ([str(cena.centro["insumos"].id)], [])
    # Sem cerca: os dois null (administrador, NULL e a lista com todos).
    assert await me(cena.admin) == (None, None)
    assert await me(await _pessoa(db, make_user, None)) == (None, None)
    todos = await _pessoa(db, make_user, [c.id for c in cena.centro.values()])
    assert await me(todos) == (None, None)


# ─────────────────────────────────────────────── a regra (services/centro_custo_acesso)


async def test_regra_da_pessoa(db, make_user, cena):
    assert await cca.da_pessoa(db, cena.admin) is None
    assert await cca.da_pessoa(db, await _pessoa(db, make_user, None)) is None
    todos = await _pessoa(db, make_user, [c.id for c in cena.centro.values()])
    assert await cca.da_pessoa(db, todos) is None
    mala = await cca.da_pessoa(db, await _pessoa(db, make_user, _ids(cena, "mala")))
    assert mala.ids == {cena.centro["mala"].id} and mala.departamentos == ("mala",)
    assert mala.permite(cena.centro["mala"]) and not mala.permite(cena.centro["celular"])
    assert not mala.permite(None)  # produto sem centro: só o administrador
    # O id que saiu do cadastro não abre nada; a lista vazia (gravada à mão) também não.
    saiu = await cca.da_pessoa(db, await _pessoa(db, make_user, [uuid.uuid4()]))
    assert saiu.ids == frozenset() and saiu.departamentos == ()
    vazia = await cca.da_pessoa(db, await _pessoa(db, make_user, []))
    assert vazia.ids == frozenset()


async def test_centro_do_produto_e_o_mesmo_do_produtos2(db, make_user, cena, variantes):  # noqa: F811
    """O centro de cada código pela função única é o da coluna Centro de custo (a lista do
    Produtos 2, importacao_estoque.centros_de_custo): o escolhido; vazio, o da linha da Vendas;
    sem linha, o da categoria; nada, nenhum."""
    db.add_all(
        [
            # Escolhido no produto vence a linha (b005 está numa linha de Mala; escolhido Eletro).
            ProdutoRegra(sku_base="b005", centro_custo_id=cena.centro["eletro"].id),
            ProductCategory(bling_category_id=777, name="Mala"),
            Product(user_id=cena.admin.id, sku="b777.cd", name="Mala sem linha", category="777"),
        ]
    )
    await db.commit()
    codigos = ["dg900.pi", "b005.sp", "uaf001", "b777.cd", "cat001", "x999", "b005.sp+dg900.pi"]
    pela_funcao = await cca.centros_dos_codigos(db, codigos)
    da_lista = await importacao_estoque.centros_de_custo(db, codigos)
    assert {c: (pela_funcao[c].nome if pela_funcao.get(c) else None) for c in codigos} == da_lista
    assert da_lista == {
        "dg900.pi": "Celular",  # a linha da Vendas
        "b005.sp": "Eletro",  # o escolhido
        "uaf001": "Eletro",
        "b777.cd": "Mala",  # a categoria
        "cat001": None,  # a linha do Catálogo: não é centro de custo
        "x999": None,
        "b005.sp+dg900.pi": da_lista["b005.sp+dg900.pi"],
    }
    mala = await cca.da_pessoa(db, await _pessoa(db, make_user, _ids(cena, "mala")))
    # Permitido = o que a coluna do Produtos 2 diz que é Mala (o kit segue a mesma regra).
    assert (
        await cca.codigos_permitidos(db, mala, codigos)
        == {c for c, nome in da_lista.items() if nome == "Mala"}
        >= {"b777.cd"}
    )
    assert await cca.codigos_permitidos(db, None, ["a", "b"]) == {"a", "b"}


# ─────────────────────────────────────────────── Vendas


async def test_vendas_grid_e_products_so_dos_centros(db, client, make_user, auth_as, cena):
    marrocos = await _pessoa(db, make_user, _ids(cena, "mala"), VENDAS)
    auth_as(marrocos)
    for rota in ("/api/pricing/grid", "/api/pricing/products"):
        for dept in ("celular", "eletro", "catalogo"):
            r = await client.get(rota, params={"department": dept})
            assert (r.status_code, r.json()) == (403, FORA), (rota, dept)
        r = await client.get(rota, params={"department": "mala"})
        assert r.status_code == 200, r.text
        linhas = r.json()["products"] if rota.endswith("grid") else r.json()
        assert [p["sku"] for p in linhas] == ["b005"]
        # Sem departamento: só as linhas das raízes dos centros dela.
        r = await client.get(rota)
        linhas = r.json()["products"] if rota.endswith("grid") else r.json()
        assert [p["sku"] for p in linhas] == ["b005"], rota
        # Departamento que não existe continua 400.
        assert (await client.get(rota, params={"department": "nada"})).status_code == 400
    # Celular + Eletro.
    auth_as(await _pessoa(db, make_user, _ids(cena, "celular", "eletro"), VENDAS))
    r = await client.get("/api/pricing/grid")
    assert sorted(p["sku"] for p in r.json()["products"]) == ["dg900", "uaf001"]
    assert (await client.get("/api/pricing/grid", params={"department": "mala"})).status_code == 403
    # Administrador e quem tem todos (NULL): como antes, as quatro linhas.
    for u in (cena.admin, await _pessoa(db, make_user, None, VENDAS)):
        auth_as(u)
        r = await client.get("/api/pricing/grid")
        assert sorted(p["sku"] for p in r.json()["products"]) == [
            "b005", "cat001", "dg900", "uaf001"
        ]  # fmt: skip
        assert (
            await client.get("/api/pricing/grid", params={"department": "celular"})
        ).status_code == 200


async def test_faturamento_so_a_parte_dos_centros_dela(
    db,
    client,
    make_user,
    auth_as,
    department_roster,  # noqa: F811
):
    """A pessoa com Mala vê, em cada loja, só a parte dos itens de Mala — os mesmos números que o
    administrador vê com o filtro Mala; a loja que não vendeu Mala fica zerada (não some)."""
    roots = department_roster["roots"]
    stores = department_roster["stores"]
    centros = {
        s: CentroCusto(nome=s.title(), segment_id=roots[s].id, fixo=True)
        for s in ("celular", "mala", "eletro")
    }
    db.add_all(centros.values())
    await db.commit()
    await _seed_revenue(db, stores)

    async def faturamento(u, **filtros):
        auth_as(u)
        r = await client.get("/api/faturamento", params={**PERIOD, **filtros})
        assert r.status_code == 200, r.text
        return r.json()

    admin = department_roster["owner"]
    admin_mala = await faturamento(admin, department="mala")
    marrocos = await _pessoa(db, make_user, [centros["mala"].id], {"faturamento": {"view": True}})
    dela = await faturamento(marrocos)
    assert dela["total_pedidos"] == admin_mala["total_pedidos"] == 4
    assert dela["total_faturamento"] == pytest.approx(admin_mala["total_faturamento"])
    linhas = {_row_key(stores, x["store_id"]): x for x in dela["itens"]}
    for loja, (pedidos, valor) in _POR_DEPARTAMENTO["mala"].items():
        assert (linhas[loja]["pedidos"], linhas[loja]["faturamento"]) == (pedidos, valor), loja
    assert (linhas["kfa2"]["pedidos"], linhas["kfa2"]["faturamento"]) == (0, 0)  # não some
    # Ela não escolhe departamento (só o administrador).
    auth_as(marrocos)
    r = await client.get("/api/faturamento", params={**PERIOD, "department": "celular"})
    assert r.status_code == 403
    # Celular + Eletro: o pedido com os dois conta uma vez (kfa2: 100 + 100).
    dois = await _pessoa(
        db,
        make_user,
        [centros["celular"].id, centros["eletro"].id],
        {"faturamento": {"view": True}},
    )
    soma = await faturamento(dois)
    linhas = {_row_key(stores, x["store_id"]): x for x in soma["itens"]}
    assert (linhas["kfa2"]["pedidos"], linhas["kfa2"]["faturamento"]) == (1, 200)
    esperado = sum(v for d in ("celular", "eletro") for _, v in _POR_DEPARTAMENTO[d].values())
    assert soma["total_faturamento"] == pytest.approx(esperado)
    # Sem cerca: o total de sempre.
    assert (await faturamento(admin))["total_faturamento"] == pytest.approx(1190.25)


# ─────────────────────────────────────────────── Compras


async def test_compras_so_as_categorias_dos_centros(db, client, make_user, auth_as, cena):
    celular = ImportLote(categoria="celular", nome="L-cel", abertura=date(2026, 12, 1))
    mala = ImportLote(categoria="mala", nome="L-mala", abertura=date(2026, 12, 1))
    db.add_all([celular, mala])
    await db.commit()
    marrocos = await _pessoa(db, make_user, _ids(cena, "mala"), COMPRAS)
    auth_as(marrocos)
    # Pelo ?categoria= (e o padrão da rota, que é Celular em /config).
    for rota in ("/config", "/lotes", "/products", "/frete", "/kit", "/resumo", "/cotacao"):
        r = await client.get(f"/api/importacao{rota}", params={"categoria": "celular"})
        assert (r.status_code, r.json()) == (403, FORA), rota
    assert (await client.get("/api/importacao/config")).status_code == 403
    assert (await client.get("/api/importacao/lote-ativo")).status_code == 403
    r = await client.get("/api/importacao/config", params={"categoria": "mala"})
    assert r.status_code == 200, r.text
    r = await client.get("/api/importacao/lotes", params={"categoria": "mala"})
    assert [x["nome"] for x in r.json()] == ["L-mala"]
    # Pelo id no endereço.
    r = await client.patch(f"/api/importacao/lotes/{celular.id}", json={"obs": "x"})
    assert (r.status_code, r.json()) == (403, FORA)
    assert (await client.get(f"/api/importacao/lotes/{celular.id}/fechar")).status_code == 403
    r = await client.patch(f"/api/importacao/lotes/{mala.id}", json={"obs": "ok"})
    assert r.status_code == 200, r.text
    # Pelo corpo.
    r = await client.post(
        "/api/importacao/lotes",
        json={"nome": "novo", "abertura": "2026-12-16", "categoria": "celular"},
    )
    assert (r.status_code, r.json()) == (403, FORA)
    r = await client.post(
        "/api/importacao/resumo",
        json={"lote_id": str(celular.id), "data": "2026-12-16", "saldo": "1", "categoria": "mala"},
    )
    assert r.status_code == 403
    # O contador e o resumo dos lotes só com as categorias dela.
    contagem = (await client.get("/api/importacao/categoria-counts")).json()
    assert set(contagem) == {"mala"}
    resumo = (await client.get("/api/importacao/lotes/resumo")).json()
    assert [x["nome"] for x in resumo["items"]] == ["L-mala"]
    assert resumo["totais"]["lotes"] == 1
    # Administrador: tudo, como antes.
    auth_as(cena.admin)
    assert (await client.get("/api/importacao/config")).status_code == 200
    assert set((await client.get("/api/importacao/categoria-counts")).json()) == {
        "celular", "eletro", "mala"
    }  # fmt: skip
    resumo = (await client.get("/api/importacao/lotes/resumo")).json()
    assert sorted(x["nome"] for x in resumo["items"]) == ["L-cel", "L-mala"]


# ─────────────────────────────────────────────── Pedidos: Alterar e Incluir produto


async def test_pedidos_alterar_incluir_so_produtos_dos_centros(
    db, client, make_user, monkeypatch, cena
):
    marrocos = await _pessoa(db, make_user, _ids(cena, "mala"))
    monkeypatch.setitem(app.dependency_overrides, rotas_alteracoes._quem_altera, lambda: marrocos)
    monkeypatch.setattr(alteracoes, "_incluir_pelo_bling", lambda: False)
    achados = [{"sku": f"b{n:03d}", "nome": f"Mala {n}", "disponivel": 1} for n in range(5, 15)] + [
        {"sku": "dg900", "nome": "A celular", "disponivel": 3}
    ]
    pedidos: list[dict] = []

    async def buscar(session, termo, *, quantidade=1, sem=(), maximo=alteracoes.BUSCA_MAXIMO):
        pedidos.append({"maximo": maximo})
        return {"itens": achados[:maximo], "total": len(achados)}

    monkeypatch.setattr(alteracoes, "buscar_pelo_numero", buscar)
    # Só o b005 é de Mala (linha da Vendas): os outros b não têm centro, a dg900 é Celular.
    r = await client.get("/api/pedidos-venda/123/produtos-com-estoque", params={"q": "a"})
    assert r.status_code == 200, r.text
    assert r.json() == {"itens": [achados[0]], "total": 1}
    assert pedidos[-1]["maximo"] > len(achados)  # a busca veio inteira antes do corte
    # Gravar produto de outro centro: 403, nada chamado.
    chamados = []

    async def nao_chame(*a, **k):
        chamados.append(k)
        raise alteracoes.AlteracaoRecusada("teste")

    monkeypatch.setattr(alteracoes, "incluir_produto", nao_chame)
    monkeypatch.setattr(alteracoes, "trocar_produto", nao_chame)
    cab = {"Idempotency-Key": "chave-de-teste-123"}
    r = await client.post(
        "/api/pedidos-venda/123/incluir-produto", json={"sku": "dg900"}, headers=cab
    )
    assert (r.status_code, r.json()) == (403, FORA)
    r = await client.post(
        "/api/pedidos-venda/123/trocar-produto",
        json={"sku_antes": "b005", "sku_depois": "dg900"},
        headers=cab,
    )
    assert (r.status_code, r.json()) == (403, FORA)
    assert chamados == []
    # Do centro dela: segue para o serviço (que aqui recusa com outro motivo).
    r = await client.post(
        "/api/pedidos-venda/123/trocar-produto",
        json={"sku_antes": "dg900", "sku_depois": "b005"},
        headers=cab,
    )
    assert r.status_code == 409 and len(chamados) == 1
    # Administrador: a busca de sempre (8 e o total de tudo).
    monkeypatch.setitem(app.dependency_overrides, rotas_alteracoes._quem_altera, lambda: cena.admin)
    r = await client.get("/api/pedidos-venda/123/produtos-com-estoque", params={"q": "a"})
    assert r.json()["total"] == len(achados) and len(r.json()["itens"]) == 8
    assert pedidos[-1]["maximo"] == alteracoes.BUSCA_MAXIMO


# ─────────────────────────────────────────────── Estoque › Anúncios e Produto x Anúncio


def _respostas(monkeypatch, por_rota: dict[str, dict]) -> list[tuple[str, list]]:
    pedidos: list[tuple[str, list]] = []

    async def erp(metodo, rota, params=None):
        pedidos.append((rota, list(params or [])))
        return httpx.Response(200, json=por_rota[rota], request=httpx.Request(metodo, "http://e"))

    monkeypatch.setattr(estoque_anuncios, "_erp", erp)
    return pedidos


async def test_anuncios_so_produtos_dos_centros(db, client, make_user, auth_as, monkeypatch, cena):
    linhas = [
        {"chave_id": "1", "produto_sku": "b005.sp", "integration_id": "i1"},
        {"chave_id": "2", "produto_sku": "dg900.pi", "integration_id": "i1"},
        {"chave_id": "3", "produto_sku": "", "integration_id": "i1"},  # sem vínculo: fica
        {"chave_id": "4", "produto_sku": "b005.cd", "integration_id": "i1"},
    ]
    pedidos = _respostas(
        monkeypatch,
        {
            estoque_anuncios.LEITURAS["lista"]: {"rows": linhas, "total": 4, "offset": 0},
            estoque_anuncios.LEITURAS["produto-anuncio"]: {
                "rows": [
                    {"base": "b005", "lotes": ["b005.cd", "b005.sp"]},
                    {"base": "dg900", "lotes": ["dg900.pi"]},
                ]
            },
            estoque_anuncios.LEITURAS["produtos"]: {
                "itens": [{"id": "p1", "sku": "dg900.pi"}, {"id": "p2", "sku": "b005.sp"}],
                "mostrando": 2,
                "total": 2,
                "sugestao": {"id": "p1", "sku": "dg900.pi"},
            },
            estoque_anuncios.LEITURAS["codigos"]: {
                "itens": ["b005.sp", "dg900.pi", "zz-anuncio"],
                "total": 3,
                "em_branco": 0,
            },
        },
    )
    auth_as(await _pessoa(db, make_user, _ids(cena, "mala"), {"produtos": {"view": True}}))
    r = await client.get("/api/estoque-anuncios/lista", params={"offset": 1, "limit": 1})
    assert r.status_code == 200, r.text
    # A lista vai inteira ao ERP e a página é feita depois do corte.
    assert ("todas", "1") in pedidos[-1][1] and ("offset", "1") not in pedidos[-1][1]
    assert [x["chave_id"] for x in r.json()["rows"]] == ["3"]
    assert (r.json()["total"], r.json()["offset"], r.json()["limit"]) == (3, 1, 1)
    r = await client.get("/api/estoque-anuncios/lista", params={"todas": 1})
    assert [x["chave_id"] for x in r.json()["rows"]] == ["1", "3", "4"]
    r = await client.get("/api/estoque-anuncios/produto-anuncio")
    assert [x["base"] for x in r.json()["rows"]] == ["b005"]
    r = await client.get("/api/estoque-anuncios/produtos", params={"q": "x"})
    assert r.json()["itens"] == [{"id": "p2", "sku": "b005.sp"}]
    assert (r.json()["sugestao"], r.json()["mostrando"], r.json()["total"]) == (None, 1, 1)
    r = await client.get("/api/estoque-anuncios/codigos", params={"coluna": "produto"})
    assert (r.json()["itens"], r.json()["total"]) == (["b005.sp"], 1)
    # Código do anúncio: sai só o que é com certeza de outro centro.
    r = await client.get("/api/estoque-anuncios/codigos", params={"coluna": "anuncio"})
    assert r.json()["itens"] == ["b005.sp", "zz-anuncio"]
    # Administrador: a resposta do ERP como veio, com a página do ERP.
    auth_as(cena.admin)
    r = await client.get("/api/estoque-anuncios/lista", params={"offset": 1, "limit": 1})
    assert ("offset", "1") in pedidos[-1][1] and ("todas", "1") not in pedidos[-1][1]
    assert len(r.json()["rows"]) == 4
    r = await client.get("/api/estoque-anuncios/produtos", params={"q": "x"})
    assert len(r.json()["itens"]) == 2
