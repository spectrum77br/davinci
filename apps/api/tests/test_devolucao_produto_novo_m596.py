"""M-596 (07/12/2026): o código z que a Devolução cria só nasce com os 11 campos obrigatórios.

Nome, Cor, Formato, Código, Centro de custo, Categoria, Categoria de venda, Condição, Custo, NCM e
DUIMP padrão, tirados do produto ORIGINAL; o que ele não tem a pessoa responde na janela
(`estoque_novo_campos`, alembic 0590). Faltou algum: nada é criado (422 com a pessoa; sem ela, a
linha fica "falhou" com o aviso e o pedido em "Chegou (falta lançar)"). A ordem: a ficha (só
leitura), a reserva do código + o cadastro do DaVinci numa transação só, e só depois o Bling.

Os exemplos são os do pedido (lidos do banco em 07/12): b005.20 Usado → Mala/Mala/salvado/Salvado,
Preto, 100,00, NCM 42021210, DUIMP 26BR0001398015-8, nada falta; a073 Novo → falta só a Cor.
Bling e ERP de mentira; nenhuma rede.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Base,
    CentroCusto,
    Devolution,
    Product,
    ProductCategory,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    ProdutoRegraCondicao,
    Segment,
    UserRole,
)
from app.models.produto_cadastro import (
    CHAVE_CATEGORIA,
    CHAVE_CONDICAO,
    CHAVE_COR,
    CHAVE_TAG_ENVIO,
)
from app.routers import devolucoes_painel
from app.routers import devolutions as devolutions_router
from app.services import devolucao_erp, devolucao_painel, nf_emissao_gerar
from app.services import devolucao_produto_novo as novo
from app.services import devolution_stock_return as dsr
from app.services import produto_condicao as pc
from app.services.marketplaces.bling import BlingClient, BlingCloudflareError
from tests.conftest import TEST_SCHEMA

pytestmark = pytest.mark.asyncio

NOME_B005 = "Mala Listrada M1 tamanho 20 - Preto (DT - DTLG056 - DT02)"
NOME_A073 = "Kit 2 Rodinha Omaska"
DUIMP = "produto importado duimp 26BR0001398015-8"
NCM = "42021210"
CORRECAO = "/api/devolutions/stock-correction"
_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0590_devolucao_novo_campos.py"


class _Bling:
    """`recusas` = quantas consultas por código o Bling recusa (429) antes de responder."""

    def __init__(self):
        self.criados: list[dict] = []
        self.entradas: list[dict] = []
        self.recusas = 0

    async def produtos_com_codigo(self, codigo):
        if self.recusas:
            self.recusas -= 1
            raise BlingCloudflareError("status=429 cf_html=False")
        return [{"id": c["id"], "situacao": "A"} for c in self.criados if c["sku"] == codigo]

    async def create_product(self, *, sku, name, price=None, category_id=None):
        self.criados.append({"sku": sku, "name": name, "id": 990001 + len(self.criados)})
        return {"id": self.criados[-1]["id"]}

    async def get_product(self, _pid):
        return {"nome": "o do Bling", "categoria": {"id": 2}}

    # 07/12/2026 (M-596, revisão 2): aceita `estrito`/`exato`, como o BlingClient.
    async def find_active_product_by_sku(self, _sku, **_kw):
        return None

    async def update_stock_by_id(self, pid, *, qty, operation, custo=None, **_kw):
        self.entradas.append({"pid": pid, "qty": qty, "op": operation, "custo": custo})
        return {}


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user, monkeypatch):
    """Os cadastros (tags, cores, condições, categorias com centro), os centros Mala e Celular
    com as categorias de venda avulso e salvado, o Insumos sem elas, e os dois originais do
    pedido: b005.20 (com tudo) e a073 (sem Cor)."""
    admin = await make_user(role=UserRole.ADMIN)
    tipos = {
        chave: ProdutoCadastroTipo(nome=nome, chave=chave)
        for chave, nome in (
            (CHAVE_TAG_ENVIO, "Tag de envio"),
            (CHAVE_COR, "Cor"),
            (CHAVE_CONDICAO, "Condição"),
            (CHAVE_CATEGORIA, "Categoria"),
        )
    }
    db.add_all(tipos.values())
    await db.flush()
    db.add_all(
        ProdutoCadastro(tipo_id=tipos[CHAVE_TAG_ENVIO].id, nome=t) for t in (".cd", ".dv", ".sp")
    )
    cores = {n: ProdutoCadastro(tipo_id=tipos[CHAVE_COR].id, nome=n) for n in ("Preto", "Vermelho")}
    tipo_cond = tipos[CHAVE_CONDICAO].id
    cond = {n: ProdutoCadastro(tipo_id=tipo_cond, nome=n) for n in ("Novo", "Salvado")}
    db.add_all([*cores.values(), *cond.values()])
    centros: dict[str, CentroCusto] = {}
    cv: dict[tuple[str, str], Segment] = {}
    for nome in ("Mala", "Celular", "Insumos"):
        raiz = Segment(name=nome, slug=nome.lower())
        db.add(raiz)
        await db.flush()
        filhas = ("avulso", "salvado", "acessórios") if nome != "Insumos" else ("insumo",)
        for i, f in enumerate(filhas):
            seg = Segment(name=f, slug=f"{nome.lower()}-{i}", parent_id=raiz.id, sort_order=i)
            db.add(seg)
            cv[(nome, f)] = seg
        centros[nome] = CentroCusto(nome=nome, segment_id=raiz.id)
        db.add(centros[nome])
    await db.flush()
    cats = {
        n: ProdutoCadastro(tipo_id=tipos[CHAVE_CATEGORIA].id, nome=n, centro_custo_id=centros[c].id)
        for n, c in (("Mala", "Mala"), ("Acessórios", "Celular"), ("Insumos", "Insumos"))
    }
    db.add_all(cats.values())
    db.add(ProductCategory(bling_category_id=2, name="Mala"))
    for pid, (sku, nome, custo) in enumerate(
        (("b005.20", NOME_B005, 115), ("a073", NOME_A073, 10)), 501
    ):
        db.add(
            Product(
                user_id=admin.id,
                sku=sku,
                name=nome,
                stock=0,
                min_stock=0,
                situacao="A",
                bling_product_id=pid,
                category="2",
                cost_price=custo,
            )
        )
    db.add_all(
        [
            ProdutoRegra(sku_base="b005.20", cor_id=cores["Preto"].id, ncm=NCM, duimp_padrao=DUIMP),
            ProdutoRegra(sku_base="a073", ncm=NCM, duimp_padrao=DUIMP),
        ]
    )
    await db.execute(
        text(
            f'CREATE TABLE IF NOT EXISTS "{TEST_SCHEMA}".pricing_product_variant ('
            " pricing_product_id uuid NOT NULL, segment_id uuid, variant_norm text NOT NULL,"
            " vlen int NOT NULL)"
        )
    )
    await db.commit()

    bling = _Bling()
    no_erp = {
        sku: devolucao_erp.ProdutoNoErp(
            lido=True, existe=True, nome=nome, categoria_id="cat-mala", categoria="Mala", ncm=NCM
        )
        for sku, nome in (("b005.20", NOME_B005), ("a073", NOME_A073))
    }
    erp_entradas: list[dict] = []
    # M-596 (revisão): as categorias do ERP (a Categoria só vale se ele a tem e aceita).
    categorias_erp = [
        {
            "id": f"cat-{n.lower()}",
            "name": n,
            "parent_id": None,
            "status": "active",
            "effective_active": True,
        }
        for n in ("Mala", "Acessórios", "Insumos")
    ]

    async def _client(_session):
        return bling

    async def _nada(*_a, **_k):
        return None

    async def _ler(sku):
        return no_erp.get((sku or "").strip().lower(), devolucao_erp.ProdutoNoErp(lido=True))

    async def _fora(_sku):
        return False

    async def _entrada(sku, quantidade, observacao, custo=None, espera=0, categoria=None):
        erp_entradas.append({"sku": sku, "qtd": quantidade, "custo": custo, "categoria": categoria})

    async def _categorias():
        return categorias_erp

    monkeypatch.setattr(devolucao_erp, "ler_produto", _ler)
    monkeypatch.setattr(devolucao_erp, "categorias", _categorias)
    monkeypatch.setattr(devolucao_erp, "existe", _fora)
    monkeypatch.setattr(devolucao_erp, "entrada", _entrada)
    monkeypatch.setattr(dsr, "_get_bling_client", _client)
    monkeypatch.setattr(dsr, "_ensure_local_product", _nada)
    monkeypatch.setattr(dsr, "_persist_cost", _nada)
    monkeypatch.setattr(dsr, "apply_order_situacao", _nada)
    monkeypatch.setattr(devolutions_router, "apply_order_situacao", _nada)
    return SimpleNamespace(
        admin=admin,
        bling=bling,
        erp=erp_entradas,
        no_erp=no_erp,
        categorias_erp=categorias_erp,
        cores=cores,
        cond=cond,
        centros=centros,
        cv=cv,
        cats=cats,
    )


def _campos(previa: dict) -> dict:
    return {c["campo"]: c["valor"] for c in previa["campos"]}


async def _cadastro(db: AsyncSession, sku: str) -> dict | None:
    """O cadastro do DaVinci do código: centro, cor, categoria de venda, NCM, DUIMP e condições."""
    regra = await db.get(ProdutoRegra, sku, populate_existing=True)
    if regra is None:
        return None
    nomes = {}
    for chave, id_ in (
        ("centro", regra.centro_custo_id),
        ("cor", regra.cor_id),
        ("cv", regra.categoria_venda_id),
    ):
        modelo = {"centro": CentroCusto, "cor": ProdutoCadastro, "cv": Segment}[chave]
        obj = await db.get(modelo, id_) if id_ is not None else None
        nomes[chave] = (getattr(obj, "nome", None) or getattr(obj, "name", None)) if obj else None
    condicoes = list(
        await db.scalars(
            select(ProdutoCadastro.nome)
            .join(ProdutoRegraCondicao, ProdutoRegraCondicao.condicao_id == ProdutoCadastro.id)
            .where(ProdutoRegraCondicao.sku_base == sku)
        )
    )
    return {**nomes, "ncm": regra.ncm, "duimp": regra.duimp_padrao, "condicoes": condicoes}


def _corpo(sku="a073", condicao="Novo", **extra) -> dict:
    return {
        "pedido_bling": f"31{uuid4().hex[:4]}",
        "conta": "Shopee KFA",
        "sku": sku,
        "produtos": sku,
        "custo_produto": 100,
        "condicao_produto": condicao,
        "devolver_estoque": True,
        "quantidade": 1,
        **extra,
    }


# ================================================================ a prévia da janela


async def test_previa_do_b005_20_usado_nada_falta(client, auth_as, db, cena):
    auth_as(cena.admin)
    r = await client.get(
        "/api/devolutions/sku-suffixes",
        params={"sku": "b005.20", "condicao": "Usado", "custo": 100},
    )
    assert r.status_code == 200, r.text
    p = r.json()["novo"]
    assert (p["sku"], p["tag_envio"], p["condicao"], p["origem"]) == (
        "z0001",
        ".cd",
        "Salvado",
        "b005.20",
    )
    assert p["faltam"] == []
    assert _campos(p) == {
        "Nome": f"{NOME_B005} SALVADO",
        "Cor": "Preto",
        "Formato": "Simples",
        "Código": "z0001",
        "Centro de custo": "Mala",
        "Categoria": "Mala",
        "Categoria de venda": "salvado",
        "Condição": "Salvado",
        "Custo": 100.0,
        "NCM": NCM,
        "DUIMP padrão": DUIMP,
    }
    # O que a pessoa pode responder (a chave em `campos` da confirmação) e os ids.
    por_campo = {c["campo"]: c for c in p["campos"]}
    assert [c["campo"] for c in p["campos"] if c["resposta"]] == [
        "Nome",
        "Cor",
        "Centro de custo",
        "Categoria",
        "Custo",
        "NCM",
        "DUIMP padrão",
    ]
    assert por_campo["Cor"]["id"] == str(cena.cores["Preto"].id)
    assert por_campo["Categoria"]["id"] == str(cena.cats["Mala"].id)
    assert por_campo["Categoria de venda"]["id"] == str(cena.cv[("Mala", "salvado")].id)
    assert p["motivo"] == 'Categoria de venda "salvado" porque voltou Usado; Condição Salvado.'
    # As listas: cores, centros (cada um com a categoria de venda que o código teria nele) e
    # categorias com o centro.
    assert [c["nome"] for c in p["opcoes"]["cores"]] == ["Preto", "Vermelho"]
    centros = {c["nome"]: c for c in p["opcoes"]["centros"]}
    assert centros["Celular"]["categoria_venda_id"] == str(cena.cv[("Celular", "salvado")].id)
    assert (centros["Insumos"]["categoria_venda"], centros["Mala"]["condicao"]) == (None, "Salvado")
    assert {c["nome"]: c["centro_custo_id"] for c in p["opcoes"]["categorias"]} == {
        n: str(cena.cats[n].centro_custo_id) for n in ("Acessórios", "Insumos", "Mala")
    }
    # Só leitura: nada reservado.
    assert await db.get(ProdutoRegra, "z0001") is None and cena.bling.criados == []


async def test_previa_do_a073_novo_falta_so_a_cor(client, auth_as, cena):
    auth_as(cena.admin)
    params = {"sku": "a073", "condicao": "Novo"}
    r = await client.get("/api/devolutions/sku-suffixes", params=params)
    p = r.json()["novo"]
    assert p["faltam"] == ["Cor"] and p["condicao"] == "Novo"
    valores = _campos(p)
    assert (valores["Nome"], valores["Cor"], valores["Custo"]) == (NOME_A073, None, 10.0)
    assert (valores["Centro de custo"], valores["Categoria de venda"]) == ("Mala", "avulso")
    assert [c["campo"] for c in p["campos"] if c["falta"]] == ["Cor"]
    assert p["motivo"] == (
        'Categoria de venda "avulso" porque voltou Novo e o produto é criado (não tem na '
        "tabela); Condição Novo."
    )


async def test_a_duimp_vazia_vem_da_herdada_e_o_ncm_vazio_do_erp(db, cena, monkeypatch):
    regra = await db.get(ProdutoRegra, "a073")
    regra.duimp_padrao, regra.ncm = None, None
    await db.commit()
    cena.no_erp["a073"] = devolucao_erp.ProdutoNoErp(
        lido=True,
        existe=True,
        nome=NOME_A073,
        categoria_id="cat-mala",
        categoria="Mala",
        ncm="8714.10.00",
    )

    async def _cinza(_session, sku):
        assert sku == "a073"
        return SimpleNamespace(herdada="DUIMP DO SEGMENTO")

    monkeypatch.setattr(nf_emissao_gerar, "duimp_do_cadastro", _cinza)
    ficha = await novo.montar(db, "a073", False)
    assert (ficha.ncm, ficha.duimp, ficha.faltam) == ("87141000", "DUIMP DO SEGMENTO", ["Cor"])


async def test_trocar_o_centro_recalcula_a_categoria_de_venda_e_a_condicao(db, cena):
    celular = str(cena.centros["Celular"].id)
    ficha = await novo.montar(db, "b005.20", True, respostas={"centro_custo_id": celular})
    assert (ficha.centro, ficha.categoria_venda) == ("Celular", "salvado")
    assert ficha.condicao == "Salvado"
    assert ficha.categoria_venda_id == cena.cv[("Celular", "salvado")].id
    # 07/12/2026 (M-596, acabamento): a Categoria do original (Mala) é de outro centro: falta.
    assert ficha.faltam == ["Categoria"] and ficha.categoria_erp is None
    assert ficha.aviso() == (
        'Falta preencher: Categoria. A Categoria "Mala" do produto de origem é de outro centro de '
        "custo, não do Celular. Nada foi criado."
    )
    assert ficha.motivo.endswith(
        'A Categoria "Mala" do produto de origem é de outro centro de custo, não do Celular. '
        "Escolha outra."
    )
    ficha = await novo.montar(
        db,
        "b005.20",
        True,
        respostas={"centro_custo_id": celular, "categoria_id": str(cena.cats["Acessórios"].id)},
    )
    assert ficha.faltam == [] and ficha.categoria == "Acessórios"
    # o mesmo centro do original: a Categoria dele continua valendo
    mala = str(cena.centros["Mala"].id)
    ficha = await novo.montar(db, "b005.20", True, respostas={"centro_custo_id": mala})
    assert (ficha.faltam, ficha.categoria) == ([], "Mala")
    ficha = await novo.montar(db, "a073", False, respostas={"centro_custo_id": celular})
    assert (ficha.categoria_venda_id, ficha.condicao) == (cena.cv[("Celular", "avulso")].id, "Novo")
    # Centro sem a categoria de venda "avulso": ela falta e o motivo diz por quê.
    insumos = str(cena.centros["Insumos"].id)
    ficha = await novo.montar(db, "a073", False, respostas={"centro_custo_id": insumos})
    assert ficha.faltam == ["Cor", "Categoria", "Categoria de venda"]
    assert ficha.motivo.startswith(
        'O centro de custo Insumos não tem a categoria de venda "avulso" ativa '
        "(Cadastros › Categorias de venda)."
    )
    # Resposta com id que não existe não vale: o campo fica faltando.
    ficha = await novo.montar(db, "b005.20", True, respostas={"cor_id": str(uuid4())})
    assert ficha.faltam == ["Cor"]


async def test_as_respostas_sao_limpas_e_a_que_nao_serve_e_recusada():
    cor = str(uuid4())
    limpas = novo.limpar_respostas(
        {
            "nome": "  Rodinha   nova ",
            "cor_id": cor,
            "custo": "1.234,56",
            "ncm": "4202.12.10",
            "duimp_padrao": " 26BR0001398015-8 ",
            "categoria_id": "",
            "outra": "x",
        }
    )
    assert limpas == {
        "nome": "Rodinha nova",
        "cor_id": cor,
        "custo": 1234.56,
        "ncm": NCM,
        "duimp_padrao": "26BR0001398015-8",
    }
    assert novo.limpar_respostas(None) == {} and novo.limpar_respostas({"cor_id": None}) == {}
    for bruto, code, campo in (
        ({"ncm": "4202"}, "ncm_invalido", "NCM"),
        ({"custo": 0}, "custo_invalido", "Custo"),
        ({"cor_id": "preto"}, "id_invalido", "Cor"),
        ({"duimp_padrao": "x" * 76}, "duimp_padrao_muito_longo", "DUIMP padrão"),
        ({"nome": "x" * 121}, "nome_muito_longo", "Nome"),
        ("cor", "campos_invalidos", None),
    ):
        with pytest.raises(novo.RespostaInvalidaError) as e:
            novo.limpar_respostas(bruto)
        assert (e.value.code, e.value.campo) == (code, campo)


# ================================================================ a confirmação


async def test_completo_cria_com_os_11_campos(client, auth_as, db, cena):
    auth_as(cena.admin)
    r = await client.post("/api/devolutions", json=_corpo("b005.20", "Usado", estoque_nova_tag="-"))
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["estoque_status"] == "ok" and out["bling_stock_result"]["sku"] == "z0001"
    assert "Tag de envio" not in out["bling_stock_result"]["message"]
    assert cena.bling.criados == [{"sku": "z0001", "name": f"{NOME_B005} SALVADO", "id": 990001}]
    assert cena.bling.entradas == [{"pid": 990001, "qty": 1, "op": "E", "custo": 100.0}]
    assert await _cadastro(db, "z0001") == {
        "centro": "Mala",
        "cor": "Preto",
        "cv": "salvado",
        "ncm": NCM,
        "duimp": DUIMP,
        "condicoes": ["Salvado"],
    }
    # A Tag de envio é a de sempre (o departamento do original).
    regra = await db.get(ProdutoRegra, "z0001", populate_existing=True)
    assert regra.tag_envio_id is not None
    # O ERP recebe a Categoria do original pelo id.
    assert cena.erp == [
        {"sku": "z0001", "qtd": 1, "custo": 100.0, "categoria": {"id": "cat-mala", "nome": "Mala"}}
    ]


async def test_com_a_resposta_da_pessoa_cria_e_guarda_as_respostas(client, auth_as, db, cena):
    auth_as(cena.admin)
    vermelho = str(cena.cores["Vermelho"].id)
    # M-596 (acabamento): a Categoria escolhida é do centro escolhido (Acessórios é do Celular).
    campos = {
        "cor_id": vermelho,
        "centro_custo_id": str(cena.centros["Celular"].id),
        "categoria_id": str(cena.cats["Acessórios"].id),
        "custo": "12,5",
    }
    r = await client.post(
        "/api/devolutions", json=_corpo(estoque_nova_tag="-", estoque_novo_campos=campos)
    )
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["bling_stock_result"]["ok"] and out["bling_stock_result"]["sku"] == "z0001"
    assert out["estoque_novo_campos"] == {**campos, "custo": 12.5}
    assert cena.bling.criados[0]["name"] == NOME_A073
    cad = await _cadastro(db, "z0001")
    assert (cad["cor"], cad["cv"], cad["condicoes"]) == ("Vermelho", "avulso", ["Novo"])
    assert cad["centro"] == "Celular"
    # A Categoria escolhida (de Cadastros › Produtos) vai ao ERP pelo id que o ERP tem com esse
    # nome (M-596, revisão: antes ia só pelo nome, sem garantia).
    assert cena.erp[0]["categoria"] == {"id": "cat-acessórios", "nome": "Acessórios"}
    assert cena.erp[0]["custo"] == 12.5


async def test_falta_campo_e_422_sem_criar_nada(client, auth_as, db, cena):
    auth_as(cena.admin)
    r = await client.post("/api/devolutions", json=_corpo(estoque_nova_tag="-"))
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == {
        "code": "falta_preencher",
        "message": "Falta preencher: Cor. Nada foi criado.",
        "faltam": ["Cor"],
    }
    assert (await db.execute(select(Devolution))).first() is None
    assert await db.get(ProdutoRegra, "z0001") is None
    assert cena.bling.criados == [] and cena.bling.entradas == [] and cena.erp == []

    # Pelo PATCH (ligar "devolver estoque" com Criar novo): 422 e a linha fica como estava.
    row = Devolution(pedido_bling="311419", conta="Shopee KFA", sku="a073", condicao_produto="Novo")
    db.add(row)
    await db.commit()
    url = f"/api/devolutions/{row.id}"
    r = await client.patch(url, json={"devolver_estoque": True, "estoque_nova_tag": "-"})
    assert r.status_code == 422 and r.json()["detail"]["faltam"] == ["Cor"], r.text
    await db.refresh(row)
    assert (row.devolver_estoque, row.estoque_nova_tag, row.estoque_status) == (False, None, None)
    # Resposta que não serve: 422 com o campo.
    campos = {"cor_id": str(cena.cores["Vermelho"].id), "ncm": "123"}
    corpo = {"devolver_estoque": True, "estoque_nova_tag": "-", "estoque_novo_campos": campos}
    r = await client.patch(url, json=corpo)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "ncm_invalido", r.text
    assert r.json()["detail"]["campo"] == "NCM"
    # Com a resposta: cria.
    corpo["estoque_novo_campos"] = {"cor_id": str(cena.cores["Vermelho"].id)}
    r = await client.patch(url, json=corpo)
    assert r.status_code == 200 and r.json()["bling_stock_result"]["sku"] == "z0001", r.text
    assert (await _cadastro(db, "z0001"))["cor"] == "Vermelho"


async def test_outra_peca_sem_respostas_novas_esquece_as_da_janela(client, auth_as, db, cena):
    auth_as(cena.admin)
    row = Devolution(
        pedido_bling="311419",
        conta="Shopee KFA",
        sku="a073",
        condicao_produto="Novo",
        estoque_nova_tag="-",
        estoque_novo_campos={"cor_id": str(cena.cores["Vermelho"].id)},
    )
    db.add(row)
    await db.commit()
    r = await client.patch(f"/api/devolutions/{row.id}", json={"condicao_produto": "Extraviado"})
    assert r.status_code == 200, r.text
    await db.refresh(row)
    assert row.estoque_novo_campos is None


# ================================================================ sem a pessoa


async def test_usado_automatico_nao_cria_e_fica_em_falta_lancar(client, auth_as, db, cena):
    auth_as(cena.admin)
    r = await client.post("/api/devolutions", json=_corpo(condicao="Usado"))
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["bling_stock_result"]["action"] == "faltam_campos"
    assert out["bling_stock_result"]["faltam"] == ["Cor"]
    assert (out["estoque_status"], out["estoque_conferir_action"]) == ("falhou", "faltam_campos")
    assert out["estoque_erro"] == "Falta preencher: Cor. Nada foi criado."
    assert out["estoque_destino_sku"] is None
    assert cena.bling.criados == [] and cena.bling.entradas == []
    assert await db.scalar(select(ProdutoRegra).where(ProdutoRegra.sku_base.like("z%"))) is None
    row = await db.get(Devolution, out["id"])
    lanc = devolucoes_painel._conta_lanc(row)
    assert lanc.faltam_campos
    assert devolucao_painel.falta_lancar(devolucao_painel.CHEGOU, [lanc])
    # O worker não tenta sozinho (não é o Bling ocupado).
    depois = datetime.now(UTC) + timedelta(hours=1)
    assert (await dsr.retentar_entradas_recusadas(db, agora=depois))["tentadas"] == 0

    # Tentar de novo com a resposta: cria e entra.
    url = f"/api/devolutions/{row.id}/estoque/tentar-de-novo"
    campos = {"cor_id": str(cena.cores["Preto"].id)}
    r = await client.post(url, json={"estoque_novo_campos": campos})
    assert r.status_code == 200, r.text
    assert (r.json()["estoque_status"], r.json()["bling_stock_result"]["sku"]) == ("ok", "z0001")
    assert cena.bling.criados[0]["name"] == f"{NOME_A073} SALVADO"
    assert (await _cadastro(db, "z0001"))["condicoes"] == ["Salvado"]
    await db.refresh(row)
    assert not devolucoes_painel._conta_lanc(row).faltam_campos


async def test_correcao_de_estoque_recusa_sem_criar_e_sem_mexer_no_estoque(client, auth_as, cena):
    auth_as(cena.admin)
    base = {"sku": "a073", "quantidade": 1, "produtos": NOME_A073}
    for corpo in (
        {**base, "condicao_produto": "Usado"},  # o usado automático
        {**base, "condicao_produto": "Novo", "estoque_nova_tag": "-"},  # Criar novo
    ):
        r = await client.post(CORRECAO, json=corpo)
        assert r.status_code == 422, r.text
        assert r.json()["detail"] == {
            "code": "falta_preencher",
            "message": "Falta preencher: Cor. Nada foi criado.",
            "faltam": ["Cor"],
        }
    assert cena.bling.criados == [] and cena.bling.entradas == [] and cena.erp == []
    campos = {"cor_id": str(cena.cores["Preto"].id)}
    corpo = {**base, "condicao_produto": "Novo", "estoque_nova_tag": "-"}
    r = await client.post(CORRECAO, json={**corpo, "estoque_novo_campos": campos})
    assert r.status_code == 200 and r.json()["ok"] and r.json()["sku"] == "z0001", r.text


# ================================================================ a Categoria no ERP (revisão)


def _cat_erp(id_, nome, *, pai=None, ativa=True) -> dict:
    return {
        "id": id_,
        "name": nome,
        "parent_id": pai,
        "status": "active" if ativa else "inactive",
        "effective_active": ativa,
    }


async def test_categoria_no_erp_segue_a_regra_do_erp():
    """07/12/2026 (M-596, revisão): pelo id (a do original) ou pelo nome como o ERP acha
    (categories.by_name): sem maiúsculas, a de cima ganha da subcategoria de mesmo nome, duas
    iguais não servem; inativa (ela ou uma de cima) não serve."""
    lista = [
        _cat_erp("c-mala", "Mala"),
        _cat_erp("c-sub", "mala", pai="c-outra"),
        _cat_erp("c-sub2", "Bordo", pai="c-mala"),
        _cat_erp("c-velha", "Velha", ativa=False),
        _cat_erp("c-d1", "Dupla", pai="c-mala"),
        _cat_erp("c-d2", "dupla", pai="c-velha"),
    ]
    assert novo.categoria_no_erp(lista, " MALA ") == ("c-mala", None)
    assert novo.categoria_no_erp(lista, "Bordo") == ("c-sub2", None)
    assert novo.categoria_no_erp(lista, "Mala", "c-sub") == ("c-sub", None)
    assert novo.categoria_no_erp(lista, "Outros") == (
        None,
        'A Categoria "Outros" não existe no ERP (Produtos 2).',
    )
    assert novo.categoria_no_erp(lista, "Velha") == (
        None,
        'A Categoria "Velha" está inativa no ERP (Produtos 2).',
    )
    assert novo.categoria_no_erp(lista, "Dupla") == (
        None,
        'Há mais de uma Categoria "Dupla" no ERP (Produtos 2).',
    )


async def test_categoria_que_o_erp_nao_tem_fica_faltando_e_sai_do_menu(client, auth_as, db, cena):
    """O problema da revisão: a Categoria escolhida (de Cadastros › Produtos) ia ao ERP só pelo
    nome; sem ela lá, o z nascia sem Categoria e ficava só um aviso no log. Agora ela falta (nada
    é criado), com o porquê, e a janela nem a oferece."""
    auth_as(cena.admin)
    cena.categorias_erp[:] = [c for c in cena.categorias_erp if c["name"] != "Acessórios"]
    campos = {
        "cor_id": str(cena.cores["Vermelho"].id),
        "categoria_id": str(cena.cats["Acessórios"].id),
    }
    ficha = await novo.montar(db, "a073", False, respostas=campos)
    assert (ficha.faltam, ficha.categoria, ficha.categoria_erp) == (["Categoria"], None, None)
    porque = 'A Categoria "Acessórios" não existe no ERP (Produtos 2).'
    assert ficha.aviso() == f"Falta preencher: Categoria. {porque} Nada foi criado."
    assert ficha.motivo.endswith(f"Condição Novo. {porque} Escolha outra.")
    # A janela só oferece as que o ERP tem.
    opcoes = await novo.opcoes(db, False)
    assert [c["nome"] for c in opcoes["categorias"]] == ["Insumos", "Mala"]
    # A confirmação recusa (422) sem criar nada.
    r = await client.post(
        "/api/devolutions", json=_corpo(estoque_nova_tag="-", estoque_novo_campos=campos)
    )
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == {
        "code": "falta_preencher",
        "message": f"Falta preencher: Categoria. {porque} Nada foi criado.",
        "faltam": ["Categoria"],
    }
    assert cena.bling.criados == [] and cena.erp == []
    assert await db.scalar(select(ProdutoRegra).where(ProdutoRegra.sku_base.like("z%"))) is None


async def test_categoria_do_original_inativa_no_erp_fica_faltando(client, auth_as, cena):
    """A do original (pelo id do ERP) inativa: o ERP recusaria a atribuição; ela falta."""
    auth_as(cena.admin)
    mala = next(c for c in cena.categorias_erp if c["name"] == "Mala")
    mala["effective_active"] = False
    r = await client.get(
        "/api/devolutions/sku-suffixes", params={"sku": "b005.20", "condicao": "Usado"}
    )
    p = r.json()["novo"]
    assert p["faltam"] == ["Categoria"] and _campos(p)["Categoria"] is None
    assert 'A Categoria "Mala" está inativa no ERP (Produtos 2). Escolha outra.' in p["motivo"]
    assert [c["nome"] for c in p["opcoes"]["categorias"]] == ["Acessórios", "Insumos"]


async def test_erp_sem_responder_a_lista_segue_como_antes(db, cena, monkeypatch):
    """ERP fora do ar (ou de antes da rota, até o contêiner ser refeito): sem conferir, como
    antes — a Categoria vai pelo nome e o menu traz todas."""

    async def _sem_lista():
        return None

    monkeypatch.setattr(devolucao_erp, "categorias", _sem_lista)
    campos = {
        "cor_id": str(cena.cores["Vermelho"].id),
        "centro_custo_id": str(cena.centros["Celular"].id),
        "categoria_id": str(cena.cats["Acessórios"].id),
    }
    ficha = await novo.montar(db, "a073", False, respostas=campos)
    assert ficha.faltam == [] and ficha.categoria_erp == {"id": None, "nome": "Acessórios"}
    assert len((await novo.opcoes(db, False))["categorias"]) == 3


# ================================================================ nova tentativa e falha


async def test_o_worker_reaproveita_as_respostas_guardadas(db, cena):
    """O Bling recusou (429) já na escolha do código: nada foi reservado; a nova tentativa do
    worker, fora da requisição, cria com as respostas que ficaram na linha."""
    campos = {"cor_id": str(cena.cores["Vermelho"].id), "nome": "Rodinha da devolução"}
    row = Devolution(
        pedido_bling="311419",
        conta="Shopee KFA",
        sku="a073",
        condicao_produto="Novo",
        devolver_estoque=True,
        quantidade=1,
        estoque_nova_tag="-",
        estoque_novo_campos=campos,
    )
    db.add(row)
    await db.commit()
    cena.bling.recusas = 1
    inicio = datetime.now(UTC)
    sr = await dsr.return_product_to_bling_stock(db, row)
    dsr.registrar_resultado_estoque(row, sr, inicio=inicio)
    await db.commit()
    assert (row.estoque_status, row.estoque_conferir_action) == ("falhou", dsr.ESTOQUE_AUTO)
    assert row.estoque_destino_sku is None and await db.get(ProdutoRegra, "z0001") is None

    out = await dsr.retentar_entradas_recusadas(db, agora=inicio + timedelta(hours=1))
    assert out == {"tentadas": 1, "entraram": 1}
    assert cena.bling.criados == [{"sku": "z0001", "name": "Rodinha da devolução", "id": 990001}]
    assert (await _cadastro(db, "z0001"))["cor"] == "Vermelho"


async def test_falha_no_cadastro_nao_deixa_z_pela_metade(db, cena, monkeypatch):
    original = pc.gravar_condicoes
    falhas = [RuntimeError("banco fora")]

    async def _quebra_uma_vez(*a, **k):
        if falhas:
            raise falhas.pop()
        return await original(*a, **k)

    monkeypatch.setattr(pc, "gravar_condicoes", _quebra_uma_vez)
    row = Devolution(
        pedido_bling="311419",
        conta="Shopee KFA",
        sku="b005.20",
        condicao_produto="Usado",
        devolver_estoque=True,
        quantidade=1,
        estoque_nova_tag="-",
    )
    db.add(row)
    await db.commit()
    sr = await dsr.return_product_to_bling_stock(db, row)
    dsr.registrar_resultado_estoque(row, sr, inicio=datetime.now(UTC))
    await db.commit()
    assert (sr["ok"], sr["action"]) == (False, dsr.ACAO_CADASTRO_FALHOU)
    assert "Nada foi criado" in sr["message"] and row.estoque_status == "falhou"
    # Nada ficou: nem a reserva do código, nem o cadastro, nem o Bling, nem o ERP.
    assert row.estoque_destino_sku is None
    assert await db.scalar(select(ProdutoRegra).where(ProdutoRegra.sku_base.like("z%"))) is None
    assert cena.bling.criados == [] and cena.bling.entradas == [] and cena.erp == []
    # Tentar de novo: o mesmo código (nada tinha ficado reservado) e o cadastro inteiro.
    sr = await dsr.return_product_to_bling_stock(db, row)
    assert sr["ok"] and sr["sku"] == "z0001", sr
    assert await _cadastro(db, "z0001") == {
        "centro": "Mala",
        "cor": "Preto",
        "cv": "salvado",
        "ncm": NCM,
        "duimp": DUIMP,
        "condicoes": ["Salvado"],
    }


# ================================================================ acabamento (07/12/2026)


def _linha_falhou(**extra) -> Devolution:
    """Uma linha "falhou" com "devolver estoque" ligado, pronta para o Tentar de novo."""
    return Devolution(
        **{
            "pedido_bling": "311419",
            "conta": "Shopee KFA",
            "sku": "a073",
            "produtos": NOME_A073,
            "condicao_produto": "Novo",
            "devolver_estoque": True,
            "quantidade": 1,
            "estoque_nova_tag": "-",
            "estoque_status": "falhou",
            **extra,
        }
    )


async def test_tentar_de_novo_com_estorno_confere_os_campos_antes_de_estornar(
    client, auth_as, db, cena
):
    """1) Com a entrada anterior ainda sem estorno, o Tentar de novo estornava no Bling e só
    depois a criação era recusada (o estoque mexia e nada entrava). Agora: 422 antes."""
    auth_as(cena.admin)
    row = _linha_falhou(
        estoque_mov_sku="a073",
        estoque_mov_bling_id=502,
        estoque_mov_action="entry_existing",
        estoque_mov_qty=1,
    )
    db.add(row)
    await db.commit()
    url = f"/api/devolutions/{row.id}/estoque/tentar-de-novo"
    r = await client.post(url, json={})
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["faltam"] == ["Cor"]
    assert cena.bling.entradas == []  # nem o estorno ("S") nem a entrada
    await db.refresh(row)
    assert (row.estoque_status, row.estoque_mov_revertido_at) == ("falhou", None)
    # Com a resposta: estorna a anterior e cria o código novo.
    r = await client.post(
        url, json={"estoque_novo_campos": {"cor_id": str(cena.cores["Preto"].id)}}
    )
    assert r.status_code == 200, r.text
    assert [e["op"] for e in cena.bling.entradas] == ["S", "E"]
    assert r.json()["bling_stock_result"]["sku"] == "z0001"


async def test_tentar_de_novo_com_o_z_ja_no_bling_so_lanca(client, auth_as, db, cena):
    """7) O z reservado já nasceu no Bling (a linha em products ainda não): o Tentar de novo não
    confere os campos de novo (o original pode ter mudado) — só lança nele, como o
    _create_z_product faz."""
    auth_as(cena.admin)
    cena.bling.criados.append({"sku": "z0001", "name": NOME_A073, "id": 990001})
    db.add(ProdutoRegra(sku_base="z0001"))
    row = _linha_falhou(estoque_destino_sku="z0001")
    db.add(row)
    await db.commit()
    r = await client.post(f"/api/devolutions/{row.id}/estoque/tentar-de-novo", json={})
    assert r.status_code == 200, r.text
    assert r.json()["estoque_status"] == "ok" and r.json()["bling_stock_result"]["sku"] == "z0001"
    assert cena.bling.entradas == [{"pid": 990001, "qty": 1, "op": "E", "custo": 10.0}]
    assert len(cena.bling.criados) == 1


async def test_nome_respondido_de_usado_ganha_salvado_e_o_produtos_da_linha_vale(db, cena):
    """3) O Nome respondido para Usado também ganha " SALVADO"; sem o nome do original (nem em
    products nem no ERP), vale o texto "produtos" da linha antes de perguntar."""
    ficha = await novo.montar(db, "b005.20", True, respostas={"nome": "Mala azul"})
    assert ficha.nome == "Mala azul SALVADO"
    ficha = await novo.montar(db, "b005.20", False, respostas={"nome": "Mala azul AVULSO"})
    assert ficha.nome == "Mala azul"
    # x999: o original não está em products nem no ERP.
    assert "Nome" in (await novo.montar(db, "x999", False)).faltam
    ficha = await novo.montar(db, "x999", True, produtos_linha="Fone X9  preto")
    assert ficha.nome == "Fone X9 preto SALVADO" and "Nome" not in ficha.faltam


async def test_categoria_de_outro_centro_e_recusada(client, auth_as, db, cena):
    """4) A janela só oferece as Categorias do centro; pela API passava qualquer uma."""
    auth_as(cena.admin)
    campos = {
        "cor_id": str(cena.cores["Vermelho"].id),
        "categoria_id": str(cena.cats["Acessórios"].id),  # do Celular; o a073 é do Mala
    }
    with pytest.raises(novo.RespostaInvalidaError) as e:
        await novo.montar(db, "a073", False, respostas=campos)
    assert (e.value.code, e.value.campo) == ("categoria_de_outro_centro", "Categoria")
    r = await client.post(
        "/api/devolutions", json=_corpo(estoque_nova_tag="-", estoque_novo_campos=campos)
    )
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == {
        "code": "categoria_de_outro_centro",
        "message": (
            'A Categoria "Acessórios" é de outro centro de custo, não do Mala: escolha uma '
            "Categoria do Mala."
        ),
        "campo": "Categoria",
    }
    assert cena.bling.criados == [] and (await db.execute(select(Devolution))).first() is None


async def test_centro_sem_a_categoria_de_venda_vira_pergunta(client, auth_as, db, cena):
    """5) Centro gravado sem a "avulso"/"salvado" ativa (Insumos): a Categoria de venda falta e
    quem a pessoa responde é o Centro de custo (antes nada era perguntado e o confirmar ficava
    desligado para sempre)."""
    auth_as(cena.admin)
    regra = await db.get(ProdutoRegra, "b005.20")
    regra.centro_custo_id = cena.centros["Insumos"].id
    await db.commit()
    ficha = await novo.montar(db, "b005.20", True)
    assert ficha.faltam == ["Categoria de venda"]
    assert ficha.perguntas == ["Centro de custo"]
    assert ficha.aviso() == (
        "Falta preencher: Categoria de venda. O centro de custo Insumos não tem a categoria de "
        'venda "salvado" ativa: escolha outro centro. Nada foi criado.'
    )
    r = await client.get(
        "/api/devolutions/sku-suffixes", params={"sku": "b005.20", "condicao": "Usado"}
    )
    p = r.json()["novo"]
    assert [c["campo"] for c in p["campos"] if c["pergunta"]] == ["Centro de custo"]
    assert [c["campo"] for c in p["campos"] if c["falta"]] == ["Categoria de venda"]
    # Respondido o centro (com a Categoria dele), cria com a "salvado" desse centro.
    campos = {
        "centro_custo_id": str(cena.centros["Celular"].id),
        "categoria_id": str(cena.cats["Acessórios"].id),
    }
    corpo = _corpo("b005.20", "Usado", estoque_nova_tag="-", estoque_novo_campos=campos)
    r = await client.post("/api/devolutions", json=corpo)
    assert r.status_code == 201 and r.json()["bling_stock_result"]["ok"], r.text
    assert (await _cadastro(db, "z0001"))["cv"] == "salvado"
    regra_z = await db.get(ProdutoRegra, "z0001", populate_existing=True)
    assert regra_z.categoria_venda_id == cena.cv[("Celular", "salvado")].id


async def test_erp_fora_do_ar_e_erro_temporario_e_nao_falta_ncm(
    client, auth_as, db, cena, monkeypatch
):
    """6) O ERP sem responder ao ler o original não vira "Falta preencher: NCM" nem troca a
    fonte da Categoria: a janela diz para tentar de novo, a confirmação responde 503 e o Usado
    automático é tentativa adiada (o worker tenta sozinho), nunca "faltam_campos"."""
    auth_as(cena.admin)
    regra = await db.get(ProdutoRegra, "b005.20")
    regra.ncm = None  # o NCM viria do ERP
    await db.commit()
    ler = devolucao_erp.ler_produto

    async def _fora(_sku):
        return devolucao_erp.ProdutoNoErp(lido=False)

    monkeypatch.setattr(devolucao_erp, "ler_produto", _fora)
    r = await client.get(
        "/api/devolutions/sku-suffixes", params={"sku": "b005.20", "condicao": "Usado"}
    )
    p = r.json()["novo"]
    assert p["erro"] == "ERP fora do ar, tente de novo em instantes."
    assert _campos(p)["Categoria"] is None  # não vem do espelho do Bling no lugar
    r = await client.post("/api/devolutions", json=_corpo("b005.20", "Usado", estoque_nova_tag="-"))
    assert r.status_code == 503, r.text
    assert r.json()["detail"] == {
        "code": "erp_fora_do_ar",
        "message": "ERP fora do ar, tente de novo em instantes.",
    }
    # O Usado automático (sem a janela): falhou, e o worker tenta de novo sozinho.
    r = await client.post("/api/devolutions", json=_corpo("b005.20", "Usado"))
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["bling_stock_result"]["action"] == "erp_fora_do_ar"
    assert (out["estoque_status"], out["estoque_conferir_action"]) == ("falhou", "auto_retry")
    assert out["estoque_erro"].startswith("ERP fora do ar, tente de novo em instantes.")
    assert cena.bling.criados == [] and cena.bling.entradas == []
    # O ERP voltou: o worker cria com a Categoria e o NCM do ERP.
    monkeypatch.setattr(devolucao_erp, "ler_produto", ler)
    row = await db.get(Devolution, out["id"])
    depois = datetime.now(UTC) + timedelta(hours=1)
    assert await dsr.retentar_entradas_recusadas(db, agora=depois) == {"tentadas": 1, "entraram": 1}
    assert (await _cadastro(db, "z0001"))["ncm"] == NCM
    await db.refresh(row)
    assert row.estoque_status == "ok"


# ================================================================ revisão (07/12/2026, 3 pontos)


def _linha_que_entrou(sku="a073", **extra) -> Devolution:
    """Uma linha que já entrou Novo no próprio SKU (a entrada ainda sem estorno), sem a janela."""
    return Devolution(
        **{
            "pedido_bling": "311419",
            "conta": "Shopee KFA",
            "sku": sku,
            "produtos": NOME_A073,
            "condicao_produto": "Novo",
            "devolver_estoque": True,
            "quantidade": 1,
            "estoque_status": "ok",
            "estoque_mov_sku": sku,
            "estoque_mov_bling_id": 502,
            "estoque_mov_action": "entry_novo",
            "estoque_mov_qty": 1,
            **extra,
        }
    )


def _consulta_real(consultas: list[str], fora: list[bool], existem: dict[str, int] | None = None):
    """07/12/2026 (M-596, revisão 2): o `find_active_product_by_sku` DE VERDADE do BlingClient,
    com o `_request` de mentira. Com `fora[0]`, o `_request` levanta o 429 (BlingCloudflareError,
    como o de verdade depois das 3 tentativas); sem, o Bling responde: os códigos de `existem`
    (código → id) ativos, o resto não existe. O método real engole o erro e devolve None quando a
    consulta não é estrita — um fake que levanta direto não pegava isso."""
    existem = existem or {}

    async def _request(_metodo, _caminho, *, params=None, **_kw):
        codigo = (params or {}).get("codigo")
        consultas.append(codigo)
        if fora[0]:
            raise BlingCloudflareError("status=429 cf_html=False")
        ativo = {"id": existem.get(codigo), "codigo": codigo, "situacao": "A"}
        data = [ativo] if codigo in existem else []
        return httpx.Response(200, json={"data": data}, request=httpx.Request("GET", "http://b"))

    async def _get_product(pid):
        return {"id": pid}

    falso = SimpleNamespace(_request=_request, get_product=_get_product)

    async def _consulta(sku, **kw):
        return await BlingClient.find_active_product_by_sku(falso, sku, **kw)

    return _consulta


async def test_patch_para_usado_sem_escolha_confere_os_campos_antes_de_estornar(
    client, auth_as, db, cena
):
    """1) Pela API, a linha que entrou Novo vira Usado sem escolher o destino: o Usado sem o ".us"
    cria um z (_return_usado). Antes o PATCH estornava no Bling e só depois a criação era recusada
    (a unidade ficava fora do estoque). Agora: 422 antes de qualquer estorno; nada muda."""
    auth_as(cena.admin)
    row = _linha_que_entrou()
    db.add(row)
    await db.commit()
    url = f"/api/devolutions/{row.id}"
    r = await client.patch(url, json={"condicao_produto": "Usado"})
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["faltam"] == ["Cor"]
    assert cena.bling.entradas == [] and cena.bling.criados == []  # nem o estorno ("S")
    await db.refresh(row)
    assert (row.condicao_produto, row.estoque_mov_revertido_at) == ("Novo", None)
    # Com a resposta: estorna a anterior e cria o código novo.
    campos = {"cor_id": str(cena.cores["Preto"].id)}
    r = await client.patch(url, json={"condicao_produto": "Usado", "estoque_novo_campos": campos})
    assert r.status_code == 200, r.text
    assert [e["op"] for e in cena.bling.entradas] == ["S", "E"]
    assert r.json()["bling_stock_result"]["sku"] == "z0001"


async def test_patch_para_usado_com_o_us_existente_nao_confere_e_lanca_nele(
    client, auth_as, db, cena
):
    """1) O mesmo, mas o ".us" existe: nenhum z é criado; estorna e lança no ".us" (a falta da Cor
    do original não importa)."""
    auth_as(cena.admin)
    regra = await db.get(ProdutoRegra, "b005.20")
    regra.cor_id = None
    db.add(
        Product(
            user_id=cena.admin.id,
            sku="b005.us",
            name="Mala usada",
            stock=0,
            min_stock=0,
            situacao="A",
            bling_product_id=601,
        )
    )
    row = _linha_que_entrou("b005.20")
    db.add(row)
    await db.commit()
    assert "Cor" in (await novo.montar(db, "b005.20", True)).faltam
    r = await client.patch(f"/api/devolutions/{row.id}", json={"condicao_produto": "Usado"})
    assert r.status_code == 200, r.text
    assert [(e["pid"], e["op"]) for e in cena.bling.entradas] == [(502, "S"), (601, "E")]
    assert cena.bling.criados == []


async def test_tentar_de_novo_sem_escolha_com_estorno_confere_antes_de_estornar(
    client, auth_as, db, cena
):
    """1) "Tentar de novo" da linha Usado sem escolha (o estorno da entrada anterior falhou na troca
    de condição): conferia só o "Criar novo"; agora também o z do Usado automático, antes do
    estorno. Com a resposta (a janela "só Criar novo" da tela), estorna e cria."""
    auth_as(cena.admin)
    row = _linha_que_entrou(condicao_produto="Usado", estoque_status="falhou")
    db.add(row)
    await db.commit()
    url = f"/api/devolutions/{row.id}/estoque/tentar-de-novo"
    r = await client.post(url, json={})
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["faltam"] == ["Cor"]
    assert cena.bling.entradas == []
    await db.refresh(row)
    assert (row.estoque_status, row.estoque_mov_revertido_at) == ("falhou", None)
    campos = {"cor_id": str(cena.cores["Preto"].id)}
    r = await client.post(url, json={"estoque_novo_campos": campos})
    assert r.status_code == 200, r.text
    assert [e["op"] for e in cena.bling.entradas] == ["S", "E"]
    assert r.json()["bling_stock_result"]["sku"] == "z0001"
    assert cena.bling.criados[0]["name"] == f"{NOME_A073} SALVADO"


async def test_bling_sem_responder_na_consulta_do_us_e_erro_temporario_sem_estornar(
    client, auth_as, db, cena, monkeypatch
):
    """07/12/2026 (M-596, revisão): a consulta do ".us" no Bling falha (429): não se sabe se um z
    vai ser criado. Antes valia "vai criar": a ficha montava e o PATCH dava 422 "Falta preencher:
    Cor" (enganava a pessoa). Agora: 503 "O Bling não respondeu", sem estornar nem gravar nada
    — no PATCH e no Tentar de novo. O Bling voltou: a conferência dos campos de sempre.

    07/12/2026 (M-596, revisão 2): com o método DE VERDADE do BlingClient (`_consulta_real`): ele
    engole o 429 e devolve None se a consulta não for estrita — o fake que levantava direto deixava
    o teste passar com a produção dando 422."""
    auth_as(cena.admin)
    consultas: list[str] = []
    fora = [True]
    monkeypatch.setattr(cena.bling, "find_active_product_by_sku", _consulta_real(consultas, fora))
    entrou = _linha_que_entrou()
    falhou = _linha_que_entrou(condicao_produto="Usado", estoque_status="falhou")
    db.add_all([entrou, falhou])
    await db.commit()
    esperado = {"code": "bling_indisponivel", "message": dsr.MSG_BLING_FORA}
    assert dsr.MSG_BLING_FORA == "O Bling não respondeu, tente de novo em instantes."
    r = await client.patch(f"/api/devolutions/{entrou.id}", json={"condicao_produto": "Usado"})
    assert r.status_code == 503, r.text
    assert r.json()["detail"] == esperado
    url = f"/api/devolutions/{falhou.id}/estoque/tentar-de-novo"
    r = await client.post(url, json={})
    assert r.status_code == 503, r.text
    assert r.json()["detail"] == esperado
    assert consultas == ["a.us", "a.us"], "perguntou ao Bling pelo .us"
    assert cena.bling.entradas == [] and cena.bling.criados == []  # nem o estorno ("S")
    for row, condicao, status in ((entrou, "Novo", "ok"), (falhou, "Usado", "falhou")):
        await db.refresh(row)
        assert (row.condicao_produto, row.estoque_status) == (condicao, status)
        assert row.estoque_mov_revertido_at is None
    # O Bling voltou (o ".us" não existe): agora sim, falta a Cor do original.
    fora[0] = False
    r = await client.patch(f"/api/devolutions/{entrou.id}", json={"condicao_produto": "Usado"})
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["faltam"] == ["Cor"]
    assert cena.bling.entradas == []


async def test_us_so_no_bling_e_o_bling_sem_responder_nao_estorna_nem_cria_z(
    client, auth_as, db, cena, monkeypatch
):
    """07/12/2026 (M-596, revisão 2): o b005.20 tem os 11 campos e o b005.us existe só no Bling
    (sem linha em products). Com a consulta levando 429, o PATCH para Usado passava: estornava a
    entrada e criava um z "... SALVADO" no lugar de lançar no .us. Agora: 503, nada estornado nem
    criado. O Bling voltou: estorna e lança no .us."""
    auth_as(cena.admin)
    consultas: list[str] = []
    fora = [True]
    consulta = _consulta_real(consultas, fora, {"b005.us": 777})
    monkeypatch.setattr(cena.bling, "find_active_product_by_sku", consulta)
    row = _linha_que_entrou("b005.20")
    db.add(row)
    await db.commit()
    r = await client.patch(f"/api/devolutions/{row.id}", json={"condicao_produto": "Usado"})
    assert r.status_code == 503, r.text
    assert r.json()["detail"]["code"] == "bling_indisponivel"
    assert consultas == ["b005.us"]
    assert cena.bling.entradas == [] and cena.bling.criados == []
    await db.refresh(row)
    assert (row.condicao_produto, row.estoque_status, row.estoque_mov_revertido_at) == (
        "Novo",
        "ok",
        None,
    )
    fora[0] = False
    r = await client.patch(f"/api/devolutions/{row.id}", json={"condicao_produto": "Usado"})
    assert r.status_code == 200, r.text
    res = r.json()["bling_stock_result"]
    assert (res["action"], res["sku"], res["bling_product_id"]) == ("entry_usado", "b005.us", 777)
    assert [(e["pid"], e["op"]) for e in cena.bling.entradas] == [(502, "S"), (777, "E")]
    assert cena.bling.criados == []


@pytest.mark.parametrize("extra", [{}, {"estoque_suffix": "us"}], ids=["usado", "sufixo_antigo"])
async def test_lancar_com_o_bling_sem_responder_a_consulta_falha_com_limite_sem_criar_z(
    db, cena, monkeypatch, extra
):
    """07/12/2026 (M-596, revisão 2): na hora de lançar (o worker, a linha nova sem estorno antes),
    a consulta que decide criar um z — o ".us" do Usado (`_return_usado`) e o código do sufixo do
    modal antigo (caminho 3) — levava 429 e o None virava "não existe": nascia um z. Agora é falha
    com `limite` (o worker tenta de novo sozinho), nada enviado ao Bling."""
    consultas: list[str] = []
    consulta = _consulta_real(consultas, [True], {"b005.us": 777})
    monkeypatch.setattr(cena.bling, "find_active_product_by_sku", consulta)
    row = Devolution(
        pedido_bling="311420",
        conta="Shopee KFA",
        sku="b005.20",
        produtos=NOME_B005,
        condicao_produto="Usado",
        devolver_estoque=True,
        quantidade=1,
        **extra,
    )
    db.add(row)
    await db.commit()
    sr = await dsr.return_product_to_bling_stock(db, row)
    assert consultas, "perguntou ao Bling"
    assert (sr["ok"], sr["limite"], sr["message"]) == (False, True, dsr.MSG_CONSULTA_SEM_RESPOSTA)
    assert cena.bling.entradas == [] and cena.bling.criados == []
    assert await db.get(ProdutoRegra, "z0001") is None  # nenhum código reservado
    dsr.registrar_resultado_estoque(row, sr, inicio=datetime.now(UTC))
    await db.commit()  # como o worker (retentar_entradas_recusadas)
    await db.refresh(row)
    assert (row.estoque_status, row.estoque_conferir_action) == (
        dsr.ESTOQUE_FALHOU,
        dsr.ESTOQUE_AUTO,
    )
    assert "tenta de novo sozinho" in row.estoque_erro


async def test_renovar_o_token_ao_conferir_o_codigo_nao_grava_a_linha_antes_de_decidir(
    client, auth_as, db, cena, monkeypatch
):
    """2) O código reservado (z0001) ainda não está em products: a conferência pergunta ao Bling.
    Se o token renovava nessa hora, o commit da renovação ia na sessão da requisição e gravava o
    "devolver estoque" novo antes do 422: a linha ficava lançada sem a entrada."""
    auth_as(cena.admin)
    sessoes = []

    class _Renova:
        def __getattr__(self, nome):
            return getattr(cena.bling, nome)

        async def produtos_com_codigo(self, codigo):
            await sessoes[-1].commit()  # o _persist da renovação do token
            return await cena.bling.produtos_com_codigo(codigo)

    async def _cliente(sessao):
        sessoes.append(sessao)
        return _Renova()

    monkeypatch.setattr(dsr, "_get_bling_client", _cliente)
    row = Devolution(
        pedido_bling="311419",
        conta="Shopee KFA",
        sku="a073",
        produtos=NOME_A073,
        condicao_produto="Novo",
        devolver_estoque=False,
        quantidade=1,
        estoque_nova_tag="-",
        estoque_destino_sku="z0001",
    )
    db.add_all([row, ProdutoRegra(sku_base="z0001")])
    await db.commit()
    r = await client.patch(f"/api/devolutions/{row.id}", json={"devolver_estoque": True})
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["faltam"] == ["Cor"]
    assert sessoes, "perguntou ao Bling"
    await db.refresh(row)
    assert (row.devolver_estoque, row.data_devolvido_estoque) == (False, None)


async def test_centro_sem_categoria_aceita_pelo_erp_tambem_e_perguntado(client, auth_as, db, cena):
    """3) Falta a Categoria (a Mala do original está inativa no ERP) e o centro do original (Mala)
    não tem nenhuma outra que o ERP aceite: o menu de Categoria ficava vazio, o Centro não era
    perguntado e o confirmar ficava desligado para sempre. Agora o Centro também é, com o porquê."""
    auth_as(cena.admin)
    mala = next(c for c in cena.categorias_erp if c["name"] == "Mala")
    mala["effective_active"] = False
    params = {"sku": "b005.20", "condicao": "Usado"}
    p = (await client.get("/api/devolutions/sku-suffixes", params=params)).json()["novo"]
    assert p["faltam"] == ["Categoria"] and _campos(p)["Centro de custo"] == "Mala"
    assert [c["campo"] for c in p["campos"] if c["pergunta"]] == ["Centro de custo", "Categoria"]
    ficha = await novo.montar(db, "b005.20", True)
    assert ficha.centro_sem_categoria
    assert ficha.aviso() == (
        'Falta preencher: Categoria. A Categoria "Mala" está inativa no ERP (Produtos 2). O centro '
        "de custo Mala não tem nenhuma Categoria que o ERP (Produtos 2) aceite: escolha outro "
        "centro. Nada foi criado."
    )
    # Respondidos outro centro e a Categoria dele: cria.
    campos = {
        "centro_custo_id": str(cena.centros["Celular"].id),
        "categoria_id": str(cena.cats["Acessórios"].id),
    }
    corpo = _corpo("b005.20", "Usado", estoque_nova_tag="-", estoque_novo_campos=campos)
    r = await client.post("/api/devolutions", json=corpo)
    assert r.status_code == 201 and r.json()["bling_stock_result"]["ok"], r.text
    # O centro com outra Categoria que o ERP aceita: só a Categoria é perguntada (como antes).
    db.add(
        ProdutoCadastro(
            tipo_id=cena.cats["Mala"].tipo_id,
            nome="Mala Bordo",
            centro_custo_id=cena.centros["Mala"].id,
        )
    )
    await db.commit()
    cena.categorias_erp.append(
        {**mala, "id": "cat-bordo", "name": "Mala Bordo", "effective_active": True}
    )
    ficha = await novo.montar(db, "b005.20", True)
    assert (ficha.faltam, ficha.centro_sem_categoria, ficha.perguntas) == (
        ["Categoria"],
        False,
        ["Categoria"],
    )


# ================================================================ a migration


async def _passo(db: AsyncSession, mod, nome: str) -> None:
    def _rodar(conn) -> None:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, nome)()

    conn = await db.connection()
    await conn.run_sync(_rodar)
    await db.commit()


async def _coluna(db: AsyncSession, schema: str) -> list[tuple]:
    r = await db.execute(
        text(
            "SELECT data_type, is_nullable, column_default FROM information_schema.columns "
            "WHERE table_schema = :s AND table_name = 'devolutions' "
            "AND column_name = 'estoque_novo_campos'"
        ),
        {"s": schema},
    )
    return [tuple(x) for x in r.all()]


async def test_migration_0590_sobe_e_desce_sem_mexer_nas_linhas(db: AsyncSession):
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    # Uma ponta só, com a 0590 no caminho, depois da 0589 do brinde (07/12/2026: o main ganhou a
    # 0588 do Flex e a 0589 do brinde; a desta mudança era a 0588 e virou a 0590).
    (ponta,) = script.get_heads()
    assert "0590_devolucao_novo_campos" in {
        r.revision for r in script.iterate_revisions(ponta, "base")
    }
    assert script.get_revision("0590_devolucao_novo_campos").down_revision == (
        "0589_brinde_3h_lembrete_desligado"
    )
    spec = importlib.util.spec_from_file_location("migration_0590", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0590"
    tabela = f'"{rascunho}".devolutions'
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    await db.execute(text(f'CREATE TABLE {tabela} (LIKE "{modelo}".devolutions INCLUDING ALL)'))
    await db.execute(text(f"ALTER TABLE {tabela} DROP COLUMN estoque_novo_campos"))
    await db.execute(text(f"INSERT INTO {tabela} (conta, sku) VALUES ('KFA', 'a073')"))
    await db.commit()
    mod.SCHEMA = rascunho
    try:
        await _passo(db, mod, "upgrade")
        assert await _coluna(db, rascunho) == [("jsonb", "YES", None)]
        assert await _coluna(db, rascunho) == await _coluna(db, modelo)
        linhas = (await db.execute(text(f"SELECT sku, estoque_novo_campos FROM {tabela}"))).all()
        assert [tuple(x) for x in linhas] == [("a073", None)]
        await _passo(db, mod, "downgrade")
        assert await _coluna(db, rascunho) == []
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()
