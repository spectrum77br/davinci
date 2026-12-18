"""M-464 (04/12/2026): "Criar novo" da Devolução cria um z sem tag, com a Tag de envio e a Condição
no cadastro, e ele nasce também no ERP (Produtos 2) com o saldo.

O ERP é o de verdade (SQLite, atrás do portão como na produção); o Bling e o Redis são de mentira.
"""

# ruff: noqa: S608
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

import app.redis_client as rc
from app.config import get_settings
from app.db import session_scope
from app.erp_local.api import create_app
from app.models import (
    CentroCusto,
    Devolution,
    Product,
    ProductCategory,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    ProdutoRegraCondicao,
    Segment,
    StockMovement,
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
from app.services import devolucao_erp, devolucao_produto_novo, produto_tag_envio, sku_tags
from app.services import devolution_stock_return as dsr
from app.services.conferencia_shopee import vendas
from app.services.conferencia_shopee.contas_tabela import Centro, ContaTabela
from app.services.devolucao_mensagem_comprador import texto_para
from app.services.nf_auto_enfileirar import pedido_sai_no_sabado
from scripts import devolucao_z_no_erp as script
from tests.conftest import TEST_SCHEMA

pytestmark = pytest.mark.asyncio

CORRECAO = "/api/devolutions/stock-correction"
ORIGINAIS = {
    "dg077.pi": ("Uranyx A17 Pro Max 12.256 - Preto", "Celular", 1),
    "b024.20": ("Mala de viagem M2 tamanho 20", "Mala", 2),
    "uaf001m1": ("Air Fryer 5L", "Eletro", 3),
    "qq01": ("Produto sem família", None, None),
}


class _Redis(dict):
    async def hset(self, _chave, campo, valor):
        self[campo] = valor

    async def hgetall(self, _chave):
        return dict(self)

    async def hdel(self, _chave, campo):
        self.pop(campo, None)


class _Bling:
    """`falha_entrada` = o status do erro na próxima entrada (5xx: gravou e respondeu erro);
    `perde_resposta` = a próxima criação grava e não responde."""

    def __init__(self):
        self.criados: dict[str, dict] = {}
        self.saldo: dict[int, int] = {}
        self.falha_entrada, self.perde_resposta = 0, False

    async def produtos_com_codigo(self, codigo):
        await asyncio.sleep(0)
        return [self.criados[codigo]] if codigo in self.criados else []

    async def create_product(self, *, sku, name, price=None, category_id=None):
        assert sku not in self.criados
        pid = 990000 + len(self.criados)
        self.criados[sku] = {"id": pid, "nome": name, "categoria": category_id}
        if self.perde_resposta:
            self.perde_resposta = False
            raise httpx.ReadTimeout("sem resposta")
        return {"id": pid}

    async def get_product(self, pid):
        async with session_scope() as s:
            p = await s.scalar(select(Product).where(Product.bling_product_id == pid))
        return {"nome": p.name, "categoria": {"id": p.category}}

    # 07/12/2026 (M-596, revisão 2): aceita `estrito`/`exato`, como o BlingClient.
    async def find_active_product_by_sku(self, _sku, **_kw):
        return None

    async def _request(self, _metodo, caminho, *, params):
        assert caminho == "/estoques/saldos"
        saldos = [
            {"produto": {"id": int(pid)}, "saldoFisicoTotal": self.saldo.get(int(pid), 0)}
            for _, pid in params
        ]
        return httpx.Response(200, json={"data": saldos}, request=httpx.Request("GET", "http://b"))

    async def update_stock_by_id(self, pid, *, qty, operation, **_kw):
        status, self.falha_entrada = self.falha_entrada, 0
        if status != 400:
            self.saldo[pid] = self.saldo.get(pid, 0) + (qty if operation == "E" else -qty)
        if status:
            resposta = httpx.Response(status, request=httpx.Request("POST", "http://bling/estoques"))
            raise httpx.HTTPStatusError("erro", request=resposta.request, response=resposta)
        return {}


@pytest.fixture
def erp(tmp_path, monkeypatch):
    monkeypatch.setenv("ERP_ALLOWED_HOSTS", urlsplit(get_settings().erp_interno_url).hostname or "")
    monkeypatch.setenv("ERP_TRUST_PROXY", "1")
    monkeypatch.setenv("ERP_ESTOQUE_PONTE", "0")
    app = create_app(tmp_path / "erp.sqlite3")
    base = app.state.erp
    base.command("seed", "demo.seed", {})
    with base.connection() as db:
        for chave, nome in (("c1", "Celular"), ("c2", "Mala"), ("c3", "Eletro")):
            db.execute(
                "INSERT INTO own_categories VALUES (?,NULL,?,'active',1,'{}','x')", (chave, nome)
            )
        db.commit()
    monkeypatch.setattr(devolucao_erp, "_TRANSPORTE_ERP", httpx.ASGITransport(app=app))
    return base


def _no_erp(erp, sku: str) -> tuple[str, int] | None:
    """(nome, saldo) do produto no ERP."""
    with erp.connection() as db:
        linha = db.execute("SELECT name FROM products WHERE sku=?", (sku,)).fetchone()
        return (linha[0], int(erp.balance(db, sku, "geral")[0])) if linha else None


def _categoria_no_erp(erp, sku: str) -> str | None:
    """O nome da Categoria do produto no ERP (None = sem)."""
    with erp.connection() as db:
        linha = db.execute(
            "SELECT c.name FROM own_product_categories p JOIN own_categories c"
            " ON c.id=p.category_id WHERE p.sku=?",
            (sku,),
        ).fetchone()
    return linha[0] if linha else None


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user, erp, monkeypatch):
    admin = await make_user(role=UserRole.ADMIN)
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    cond = ProdutoCadastroTipo(nome="Condição", chave=CHAVE_CONDICAO)
    tipo_cor = ProdutoCadastroTipo(nome="Cor", chave=CHAVE_COR)
    tipo_cat = ProdutoCadastroTipo(nome="Categoria", chave=CHAVE_CATEGORIA)
    db.add_all([tag, cond, tipo_cor, tipo_cat])
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tag.id, nome=t) for t in (".cd", ".dv", ".pi", ".sp"))
    db.add_all(ProdutoCadastro(tipo_id=cond.id, nome=n) for n in ("Novo", "Salvado"))
    preto = ProdutoCadastro(tipo_id=tipo_cor.id, nome="Preto")
    db.add(preto)
    # M-596: cada centro com a tabela de contas e as categorias de venda avulso e salvado (o
    # código novo nasce com uma delas), e a Categoria de Cadastros › Produtos de mesmo nome.
    for i, nome in ((1, "Celular"), (2, "Mala"), (3, "Eletro"), (4, "Outros")):
        raiz = Segment(name=nome, slug=nome.lower())
        db.add(raiz)
        await db.flush()
        db.add_all(
            Segment(name=n, slug=n, parent_id=raiz.id, sort_order=j)
            for j, n in enumerate(("avulso", "salvado"))
        )
        centro = CentroCusto(nome=nome, segment_id=raiz.id)
        db.add_all([centro, ProductCategory(bling_category_id=i, name=nome)])
        await db.flush()
        db.add(ProdutoCadastro(tipo_id=tipo_cat.id, nome=nome, centro_custo_id=centro.id))
    for i, (sku, (nome, _centro, categoria)) in enumerate(ORIGINAIS.items()):
        db.add(
            Product(
                user_id=admin.id, sku=sku, name=nome, stock=0, min_stock=0, situacao="A",
                bling_product_id=100 + i, category=categoria and str(categoria), cost_price=50,
            )
        )
        # M-596: a Cor, o NCM e a DUIMP padrão do original (o centro e a categoria vêm da
        # categoria do produto; o qq01, sem família, não tem centro nem categoria).
        db.add(
            ProdutoRegra(
                sku_base=sku.removesuffix(".pi"), cor_id=preto.id, ncm="85171300",
                duimp_padrao="DUIMP 26BR0000000001-0",
            )
        )
    await db.execute(
        text(
            f'CREATE TABLE IF NOT EXISTS "{TEST_SCHEMA}".pricing_product_variant ('
            " pricing_product_id uuid NOT NULL, segment_id uuid, variant_norm text NOT NULL,"
            " vlen int NOT NULL)"
        )
    )
    await db.commit()

    bling, redis = _Bling(), _Redis()

    async def _client(_session):
        return bling

    async def _nada(*_a, **_k):
        return None

    async def _em_products(session, pid, _ctx):
        sku, p = next((s, p) for s, p in bling.criados.items() if p["id"] == pid)
        if not await session.scalar(select(Product.id).where(Product.sku == sku)):
            session.add(
                Product(
                    user_id=admin.id, sku=sku, name=p["nome"], stock=0, min_stock=0, situacao="A",
                    bling_product_id=pid, category=p["categoria"],
                )
            )
            await session.commit()

    monkeypatch.setattr(rc, "redis", redis)
    monkeypatch.setattr(dsr, "_get_bling_client", _client)
    monkeypatch.setattr(dsr, "_ensure_local_product", _em_products)
    monkeypatch.setattr(dsr, "_persist_cost", _nada)
    monkeypatch.setattr(devolutions_router, "apply_order_situacao", _nada)
    return SimpleNamespace(admin=admin, bling=bling, redis=redis)


async def _ja_existe(db, cena, erp, sku: str, no_bling: int, no_erp: int, nome="Celular A") -> int:
    """Um código z que já existe, com o saldo de cada lado. Devolve o id dele no Bling."""
    pid = 990000 + len(cena.bling.criados)
    cena.bling.criados[sku] = {"id": pid, "nome": nome, "categoria": "1"}
    cena.bling.saldo[pid] = no_bling
    db.add(
        Product(
            user_id=cena.admin.id, sku=sku, name=nome, stock=no_bling, min_stock=0, situacao="A",
            bling_product_id=pid, category="1",
        )
    )
    await db.commit()
    erp.command(f"cria:{sku}", "product.create", {"sku": sku, "name": nome, "kind": "simple"})
    if no_erp:
        entrada = {"sku": sku, "type": "E", "quantity": no_erp, "note": ""}
        erp.command(f"entra:{sku}", "stock.own.post", entrada)
    return pid


async def _devolver(db: AsyncSession, sku="dg077.pi", condicao="Novo", **campos) -> Devolution:
    row = Devolution(
        pedido_bling="309999", conta="Shopee KFA", sku=sku, produtos=sku,
        condicao_produto=condicao, devolver_estoque=True,
        **{"quantidade": 1, "estoque_nova_tag": "-", **campos},
    )
    db.add(row)
    await db.commit()
    return row


async def _lancar(db: AsyncSession, row: Devolution) -> dict:
    sr = await dsr.return_product_to_bling_stock(db, row)
    dsr.registrar_resultado_estoque(row, sr, inicio=dsr.datetime.now(dsr.UTC))
    await db.commit()
    return sr


async def _cadastro(sku: str) -> tuple[str | None, list[str]]:
    """(Tag de envio, Condição) do cadastro do produto."""
    async with session_scope() as s:
        condicoes = await s.scalars(
            select(ProdutoCadastro.nome)
            .join(ProdutoRegraCondicao, ProdutoRegraCondicao.condicao_id == ProdutoCadastro.id)
            .where(ProdutoRegraCondicao.sku_base == sku)
        )
        return (await produto_tag_envio.tags_gravadas(s)).get(sku), list(condicoes)


# ================================================================ os casos do pedido


@pytest.mark.parametrize(
    ("sku", "condicao", "fim", "cadastro"),
    [
        ("dg077.pi", "Novo", "", (".dv", ["Novo"])),
        ("dg077.pi", "Usado", " SALVADO", (".dv", ["Salvado"])),
        ("b024.20", "Usado", " SALVADO", (".cd", ["Salvado"])),
    ],
)
async def test_cria_sem_tag_e_aparece_no_erp(db, cena, erp, sku, condicao, fim, cadastro):
    # A tag que uma tela antiga ainda mande é ignorada.
    sr = await _lancar(db, await _devolver(db, sku, condicao, estoque_nova_tag="sp", quantidade=2))
    assert sr["ok"] and (sr["sku"], sr["action"]) == ("z0001", "product_created_avulso"), sr
    assert "Tag de envio" not in sr["message"]
    nome = ORIGINAIS[sku][0] + fim
    assert cena.bling.criados["z0001"]["nome"] == nome
    assert _no_erp(erp, "z0001") == (nome, 2)
    with erp.connection() as s:
        categoria = s.execute(
            "SELECT c.name FROM own_product_categories p JOIN own_categories c"
            " ON c.id=p.category_id WHERE p.sku='z0001'"
        ).fetchone()
    assert categoria[0] == ORIGINAIS[sku][1]
    assert await _cadastro("z0001") == cadastro
    assert cena.redis == {}


async def _cadastro_id(db: AsyncSession, modelo, nome: str) -> str:
    """O id (texto) do centro de custo ou da Categoria de Cadastros › Produtos com este nome."""
    if modelo is CentroCusto:
        return str(await db.scalar(select(CentroCusto.id).where(CentroCusto.nome == nome)))
    return str(
        await db.scalar(
            select(ProdutoCadastro.id)
            .join(ProdutoCadastroTipo, ProdutoCadastroTipo.id == ProdutoCadastro.tipo_id)
            .where(ProdutoCadastroTipo.chave == CHAVE_CATEGORIA, ProdutoCadastro.nome == nome)
        )
    )


async def test_sem_centro_de_custo_cria_sem_tag_e_avisa(db, cena, erp):
    # M-596: sem centro e sem categoria nada é criado; com as respostas da pessoa (um centro que
    # não é departamento), cria sem a Tag de envio e avisa, como antes.
    row = await _devolver(db, "qq01")
    sr = await _lancar(db, row)
    assert (sr["ok"], sr["action"]) == (False, "faltam_campos"), sr
    assert sr["faltam"] == ["Centro de custo", "Categoria", "Categoria de venda"]
    assert cena.bling.criados == {} and row.estoque_destino_sku is None
    row.estoque_novo_campos = {
        "centro_custo_id": await _cadastro_id(db, CentroCusto, "Outros"),
        "categoria_id": await _cadastro_id(db, ProdutoCadastro, "Outros"),
    }
    await db.commit()
    # M-596 (revisão): a Categoria "Outros" é de Cadastros › Produtos e o ERP não a tem: ela falta
    # e nada é criado (antes o z nascia no ERP sem Categoria e ficava só o aviso no log).
    sr = await _lancar(db, row)
    assert (sr["ok"], sr["action"], sr["faltam"]) == (False, "faltam_campos", ["Categoria"]), sr
    assert 'A Categoria "Outros" não existe no ERP (Produtos 2).' in sr["message"]
    assert cena.bling.criados == {} and _no_erp(erp, "z0001") is None
    erp.command("cat-outros", "category.save", {"data": {"name": "Outros"}})
    sr = await _lancar(db, row)
    assert sr["ok"] and "Escolha a Tag de envio dele no cadastro" in sr["message"]
    assert "ERP" not in sr["message"]
    assert await _cadastro("z0001") == (None, ["Novo"])
    assert _no_erp(erp, "z0001") == ("Produto sem família", 1)
    assert _categoria_no_erp(erp, "z0001") == "Outros"


async def test_o_centro_escolhido_no_original_manda_e_vai_para_o_codigo_novo(db, cena):
    mala = await db.scalar(select(CentroCusto.id).where(CentroCusto.nome == "Mala"))
    (await db.get(ProdutoRegra, "qq01")).centro_custo_id = mala
    await db.commit()
    categoria = {"categoria_id": await _cadastro_id(db, ProdutoCadastro, "Mala")}
    await _lancar(db, await _devolver(db, "qq01", estoque_novo_campos=categoria))
    assert (await _cadastro("z0001"))[0] == ".cd"
    assert (await db.get(ProdutoRegra, "z0001", populate_existing=True)).centro_custo_id == mala


async def test_usado_sem_destino_passa_pelo_mesmo_caminho(db, cena, erp):
    sr = await _lancar(db, await _devolver(db, condicao="Usado", estoque_nova_tag=None))
    assert sr["ok"] and sr["sku"] == "z0001"
    assert _no_erp(erp, "z0001") == (ORIGINAIS["dg077.pi"][0] + " SALVADO", 1)


async def test_o_codigo_pula_o_que_ja_existe_em_qualquer_lugar(db, cena, erp):
    db.add(Product(user_id=cena.admin.id, sku="Z0005.SP", name="x", stock=0, min_stock=0))
    db.add(ProdutoRegra(sku_base="z0006"))
    cena.bling.criados["z0007"] = {"id": 1, "nome": "só no Bling", "categoria": None}
    erp.command("k", "product.create", {"sku": "z0008", "name": "só no ERP", "kind": "simple"})
    await db.commit()
    assert (await _lancar(db, await _devolver(db)))["sku"] == "z0009"


# ================================================================ nunca dobrar


def _erp_cai_depois_da_ficha(monkeypatch, fora: httpx.AsyncBaseTransport) -> None:
    """07/12/2026 (M-596, acabamento): o ERP cai DEPOIS de a ficha do código novo ler o original
    (Categoria e NCM), uma vez; com ele fora já na leitura nada é criado (é tentativa adiada:
    test_devolucao_produto_novo_m596)."""
    montar = devolucao_produto_novo.montar
    caiu: list[bool] = []

    async def _le_e_cai(*a, **k):
        ficha = await montar(*a, **k)
        if not caiu:
            caiu.append(True)
            monkeypatch.setattr(devolucao_erp, "_TRANSPORTE_ERP", fora)
        return ficha

    monkeypatch.setattr(devolucao_produto_novo, "montar", _le_e_cai)


async def test_erp_fora_do_ar_nao_derruba_e_o_worker_completa(db, cena, erp, monkeypatch):
    ligado = devolucao_erp._TRANSPORTE_ERP

    def _fora(request):
        raise httpx.ConnectError("fora do ar", request=request)

    _erp_cai_depois_da_ficha(monkeypatch, httpx.MockTransport(_fora))
    row = await _devolver(db)
    assert (await _lancar(db, row))["ok"] and row.estoque_status == "ok"
    assert await devolucao_erp.completar_pendentes() == 0
    assert len(cena.redis) == 1 and _no_erp(erp, "z0001") is None

    monkeypatch.setattr(devolucao_erp, "_TRANSPORTE_ERP", ligado)
    guardado = dict(cena.redis)
    assert await devolucao_erp.completar_pendentes() == 1
    # O ERP gravou e a confirmação se perdeu: repete sem dobrar o produto nem a entrada.
    cena.redis.update(guardado)
    assert await devolucao_erp.completar_pendentes() == 1
    assert _no_erp(erp, "z0001") == (ORIGINAIS["dg077.pi"][0], 1) and cena.redis == {}


async def test_nova_tentativa_usa_o_mesmo_codigo(db, cena, erp):
    cena.bling.perde_resposta, cena.bling.falha_entrada = True, 400
    row = await _devolver(db, data_devolvido_estoque=dsr.datetime.now(dsr.UTC))
    assert not (await _lancar(db, row))["ok"]
    assert (row.estoque_status, row.estoque_destino_sku) == ("falhou", "z0001")
    assert devolucoes_painel._sku_lancado(row) is None  # o código ainda não recebeu nada
    assert _no_erp(erp, "z0001") is None  # não entrou no Bling: não entra no ERP

    assert (await _lancar(db, row))["sku"] == "z0001"
    assert list(cena.bling.criados) == ["z0001"] and list(cena.bling.saldo.values()) == [1]
    assert _no_erp(erp, "z0001")[1] == 1


async def test_entrada_conferida_depois_tambem_vai_ao_erp(db, cena, erp, monkeypatch):
    async def _nada(*_a, **_k):
        return None

    monkeypatch.setattr(dsr, "apply_order_situacao", _nada)
    cena.bling.falha_entrada = 504  # gravou e respondeu erro
    row = await _devolver(db)
    await _lancar(db, row)
    assert row.estoque_status == "conferindo" and _no_erp(erp, "z0001") is None
    db.add(
        StockMovement(
            bling_product_id=row.estoque_conferir_bling_id, sku="z0001", tipo="E", quantidade=1,
            date=row.estoque_tentativa_at,
        )
    )
    await db.commit()
    for _ in range(2):
        await dsr.conferir_entradas_pendentes(db)
        assert row.estoque_status == "ok" and _no_erp(erp, "z0001")[1] == 1


async def _escolheu_mala(db: AsyncSession) -> dict:
    """As respostas da janela para o dg077.pi (Celular no espelho do Bling): o centro e a
    Categoria Mala (no ERP, a c2)."""
    return {
        "centro_custo_id": await _cadastro_id(db, CentroCusto, "Mala"),
        "categoria_id": await _cadastro_id(db, ProdutoCadastro, "Mala"),
    }


def _depois_da_janela(monkeypatch) -> None:
    """O relógio do ERP passa a janela da conferência (a entrada guardada chega na hora dela)."""
    agora = devolucao_erp.time.time()
    monkeypatch.setattr(devolucao_erp.time, "time", lambda: agora + 601)


async def test_resposta_incerta_conferida_depois_leva_a_categoria_da_ficha(
    db, cena, erp, monkeypatch
):
    """07/12/2026 (M-596, revisão): o Bling respondeu erro depois de receber a entrada do z que
    acabou de ser criado. A entrada no ERP vem pela conferência do worker, que não sabe a
    Categoria: antes o z nascia no ERP com a do espelho do Bling (Celular, a do original lá).
    Agora a criação deixa guardada a da ficha (Mala), e quem cria o z usa ela."""

    async def _nada(*_a, **_k):
        return None

    monkeypatch.setattr(dsr, "apply_order_situacao", _nada)
    cena.bling.falha_entrada = 504  # gravou e respondeu erro
    row = await _devolver(db, estoque_novo_campos=await _escolheu_mala(db))
    await _lancar(db, row)
    assert row.estoque_status == "conferindo" and _no_erp(erp, "z0001") is None
    assert len(cena.redis) == 1  # a entrada do ERP com a Categoria, esperando a janela
    db.add(
        StockMovement(
            bling_product_id=row.estoque_conferir_bling_id, sku="z0001", tipo="E", quantidade=1,
            date=row.estoque_tentativa_at,
        )
    )
    await db.commit()
    await dsr.conferir_entradas_pendentes(db)
    assert row.estoque_status == "ok" and _no_erp(erp, "z0001")[1] == 1
    assert _categoria_no_erp(erp, "z0001") == "Mala"
    # A guardada, na hora dela, não dobra a entrada.
    _depois_da_janela(monkeypatch)
    assert await devolucao_erp.completar_pendentes() == 1 and cena.redis == {}
    assert (_no_erp(erp, "z0001")[1], _categoria_no_erp(erp, "z0001")) == (1, "Mala")


async def test_resposta_incerta_e_ja_entrou_leva_a_categoria_da_ficha(
    client, auth_as, db, cena, erp, monkeypatch
):
    """O mesmo pelo "Já entrou (conferi no Bling)": a rota não sabe a Categoria."""
    auth_as(cena.admin)
    cena.bling.falha_entrada = 504
    row = await _devolver(db, estoque_novo_campos=await _escolheu_mala(db))
    await _lancar(db, row)
    row.estoque_status = "sem_confirmacao"
    await db.commit()
    r = await client.post(f"/api/devolutions/{row.id}/estoque/ja-entrou", json={"sku": "z0001"})
    assert r.status_code == 200 and r.json()["estoque_status"] == "ok", r.text
    assert (_no_erp(erp, "z0001")[1], _categoria_no_erp(erp, "z0001")) == (1, "Mala")
    _depois_da_janela(monkeypatch)
    assert await devolucao_erp.completar_pendentes() == 1
    assert (_no_erp(erp, "z0001")[1], _categoria_no_erp(erp, "z0001")) == (1, "Mala")


async def test_correcao_com_resposta_incerta_cria_o_z_com_a_categoria_da_ficha(
    client, auth_as, db, cena, erp, monkeypatch
):
    """O mesmo pela Correção de estoque: a entrada do ERP que a criação guardou (com a Categoria)
    é a única; a rota não guarda outra sem ela."""
    auth_as(cena.admin)
    cena.bling.falha_entrada = 504
    corpo = {
        "sku": "dg077.pi",
        "condicao_produto": "Novo",
        "quantidade": 1,
        "estoque_nova_tag": "-",
        "estoque_novo_campos": await _escolheu_mala(db),
    }
    r = await client.post(CORRECAO, json=corpo)
    assert r.json()["action"] == "unconfirmed_correcao", r.text
    assert len(cena.redis) == 1 and _no_erp(erp, "z0001") is None
    _depois_da_janela(monkeypatch)
    assert await devolucao_erp.completar_pendentes() == 1 and cena.redis == {}
    assert (_no_erp(erp, "z0001")[1], _categoria_no_erp(erp, "z0001")) == (1, "Mala")


async def test_categoria_recusada_pelo_erp_na_criacao_avisa_a_pessoa(db, cena, erp, monkeypatch):
    """A lista lida na ficha dizia ativa, e na criação o ERP recusou (ficou inativa no meio): o
    z fica sem Categoria no ERP e a pessoa recebe o aviso (antes, só o log)."""
    lista = await devolucao_erp.categorias()
    assert {c["name"]: c["effective_active"] for c in lista} == {
        "Celular": True,
        "Eletro": True,
        "Mala": True,
    }

    async def _a_de_antes():
        return lista

    monkeypatch.setattr(devolucao_erp, "categorias", _a_de_antes)
    with erp.connection() as s:
        s.execute("UPDATE own_categories SET status='inactive' WHERE id='c2'")
        s.commit()
    sr = await _lancar(db, await _devolver(db, "b024.20", "Usado"))
    assert sr["ok"] and sr["sku"] == "z0001", sr
    assert sr["message"].endswith(
        ". A Categoria Mala não entrou no ERP (Categoria ou categoria superior inativa.): "
        "Escolha a Categoria de z0001 no Produtos 2."
    )
    assert _no_erp(erp, "z0001")[1] == 1 and _categoria_no_erp(erp, "z0001") is None


async def test_duas_devolucoes_ao_mesmo_tempo(db, cena, erp):
    ids = [(await _devolver(db)).id for _ in range(3)]

    async def _uma(dev_id):
        async with session_scope() as s:
            return await _lancar(s, await s.get(Devolution, dev_id))

    feitas = await asyncio.gather(*map(_uma, ids))
    codigos = sorted(sr["sku"] for sr in feitas)
    assert codigos == ["z0001", "z0002", "z0003"] == sorted(cena.bling.criados)
    assert [_no_erp(erp, c)[1] for c in codigos] == [1, 1, 1]


async def test_estorno_tira_do_erp_uma_vez_e_outra_entrada_cria_outro_codigo(db, cena, erp):
    row = await _devolver(db, quantidade=2)
    await _lancar(db, row)
    assert (await dsr.reverse_stock_movement(db, row))["ok"]
    await db.commit()
    assert _no_erp(erp, "z0001")[1] == 0
    assert await dsr.reverse_stock_movement(db, row) is None

    assert (await _lancar(db, row))["sku"] == "z0002"
    assert (_no_erp(erp, "z0001")[1], _no_erp(erp, "z0002")[1]) == (0, 2)


async def test_estorno_com_a_entrada_ainda_pendente(db, cena, erp, monkeypatch):
    ligado = devolucao_erp._TRANSPORTE_ERP

    def _fora(request):
        raise httpx.ConnectError("fora do ar", request=request)

    _erp_cai_depois_da_ficha(monkeypatch, httpx.MockTransport(_fora))
    row = await _devolver(db)
    await _lancar(db, row)
    await dsr.reverse_stock_movement(db, row)
    await db.commit()
    assert len(cena.redis) == 2
    monkeypatch.setattr(devolucao_erp, "_TRANSPORTE_ERP", ligado)
    assert await devolucao_erp.completar_pendentes() == 2
    assert _no_erp(erp, "z0001")[1] == 0


def _no_bling(cena, sku: str) -> int:
    """O saldo do código no Bling."""
    return cena.bling.saldo.get(cena.bling.criados[sku]["id"], 0)


async def test_outras_entradas_no_mesmo_codigo_contam_nos_dois_lados(db, cena, erp):
    """A entra criando o z0001; B e C somam nele; as exclusões tiram uma por uma."""
    a = await _devolver(db)
    await _lancar(db, a)
    existente = {"estoque_nova_tag": None, "estoque_destino_sku": "z0001"}
    b, c = await _devolver(db, **existente), await _devolver(db, "b024.20", **existente)
    for esperado, acao in (
        (2, _lancar(db, b)), (3, _lancar(db, c)),
        (2, dsr.reverse_stock_movement(db, a)), (1, dsr.reverse_stock_movement(db, b)),
    ):
        assert (await acao)["ok"]
        assert (_no_erp(erp, "z0001")[1], _no_bling(cena, "z0001")) == (esperado, esperado)
    # Relançada no mesmo código depois do estorno (z2825, 01/12).
    b.estoque_tentativa_at = dsr.datetime.now(dsr.UTC)
    await _lancar(db, b)
    assert (_no_erp(erp, "z0001")[1], _no_bling(cena, "z0001")) == (2, 2)


def _saldos(cena, erp, sku: str) -> tuple[int, int]:
    """(Bling, ERP)."""
    return _no_bling(cena, sku), _no_erp(erp, sku)[1]


@pytest.mark.parametrize(
    ("antes", "depois"),
    [
        ((0, 0), (1, 1)),  # vendido antes da última cópia do Bling (03/12): saiu dos dois
        ((0, 1), (1, 1)),  # vendido depois: a venda não tira do ERP, a unidade já está lá
        ((5, 0), (6, 1)),  # as 5 saíram pelo Produtos 2: entra só a que voltou
    ],
)
@pytest.mark.parametrize("campo", ["estoque_destino_sku", "estoque_suffix"])
async def test_entrada_em_z_que_ja_existe(db, cena, erp, monkeypatch, antes, depois, campo):
    await _ja_existe(db, cena, erp, "z0093.us", *antes)

    async def _ativo(sku, **_kw):
        return cena.bling.criados.get(sku)

    monkeypatch.setattr(cena.bling, "find_active_product_by_sku", _ativo)
    destino = {"estoque_destino_sku": "z0093.us", "estoque_suffix": "us"}[campo]
    volta = await _devolver(db, "z0093.us", "Usado", **{"estoque_nova_tag": None, campo: destino})
    assert (await _lancar(db, volta))["sku"] == "z0093.us"
    assert _saldos(cena, erp, "z0093.us") == depois


async def test_formato_velho_nao_entra_em_produto_excluido(db, cena):
    db.add(
        Product(
            user_id=cena.admin.id, sku="dg077.us", name="x", stock=0, min_stock=0, situacao="E",
            bling_product_id=77,
        )
    )
    row = await _devolver(db, condicao="Usado", estoque_nova_tag=None, estoque_suffix="us")
    assert (await _lancar(db, row))["sku"] == "z0001" and 77 not in cena.bling.saldo


@pytest.mark.parametrize(
    ("antes", "quantidade", "depois"),
    [
        ((1, 1), 1, (0, 0)),  # voltou no próprio código antes de 03/12
        ((2, 1), 1, (1, 1)),  # a entrada foi só no Bling, antes da M-464
        ((2, 1), 2, (0, 0)),  # uma das duas já tinha saído pelo Produtos 2
    ],
)
async def test_estorno_em_z_que_ja_existe(db, cena, erp, antes, quantidade, depois):
    pid = await _ja_existe(db, cena, erp, "z0096", *antes)
    row = await _devolver(
        db, "z0096", quantidade=quantidade, estoque_nova_tag=None, estoque_mov_sku="z0096",
        estoque_mov_bling_id=pid, estoque_mov_qty=quantidade,
    )
    assert (await dsr.reverse_stock_movement(db, row))["ok"]
    await db.commit()
    assert _saldos(cena, erp, "z0096") == depois


async def test_estorno_depois_de_trocar_a_condicao(client, auth_as, db, cena, erp):
    """M-1040 (17/12/2026): a linha antiga Trocado, já lançada no z0094 e sem o `troca_sku` (que
    saiu do banco): o PATCH para Novo ainda estorna o z0094 (pelo estoque_mov_*) e lança no
    destino novo."""
    auth_as(cena.admin)
    pid = await _ja_existe(db, cena, erp, "z0094", 2, 2)
    lancada = {
        "estoque_nova_tag": None, "estoque_destino_sku": "z0094", "troca_condicao": "Novo",
        "estoque_mov_sku": "z0094", "estoque_mov_bling_id": pid, "estoque_mov_qty": 1,
        "estoque_mov_action": "entry_existing", "estoque_status": dsr.ESTOQUE_OK,
    }
    row = await _devolver(db, condicao="Trocado", **lancada)
    corpo = {"condicao_produto": "Novo", "estoque_destino_sku": "dg077.pi"}
    r = await client.patch(f"/api/devolutions/{row.id}", json=corpo)
    assert r.json()["bling_stock_result"]["sku"] == "dg077.pi", r.text
    assert _saldos(cena, erp, "z0094") == (1, 1)


async def test_estorno_conferido_a_mao_nao_tira_duas_vezes(client, auth_as, db, cena, erp):
    """A saída foi feita nos dois lados e a api caiu antes de gravar a linha."""
    auth_as(cena.admin)
    pid = await _ja_existe(db, cena, erp, "z0095", 3, 3)
    row = await _devolver(
        db, estoque_nova_tag=None, estoque_mov_sku="z0095", estoque_mov_bling_id=pid,
        estoque_mov_qty=1,
    )
    await dsr.reverse_stock_movement(db, row)
    await db.rollback()
    for x in (row, cena.admin):
        await db.refresh(x)
    assert row.estoque_mov_revertido_at is None and _saldos(cena, erp, "z0095") == (2, 2)
    row.estoque_status = "sem_confirmacao"
    await db.commit()
    r = await client.post(f"/api/devolutions/{row.id}/estoque/ja-entrou", json={})
    assert r.status_code == 200, r.text
    assert _saldos(cena, erp, "z0095") == (2, 2)


async def test_ja_entrou_de_linha_antiga_nao_dobra_no_erp(client, auth_as, db, cena, erp):
    auth_as(cena.admin)
    await _ja_existe(db, cena, erp, "z0095.us", 1, 1)
    row = await _devolver(db, estoque_nova_tag=None, estoque_status="sem_confirmacao")
    url = f"/api/devolutions/{row.id}/estoque/ja-entrou"
    assert (await client.post(url, json={"sku": "z0095.us"})).status_code == 200
    assert _saldos(cena, erp, "z0095.us") == (1, 1)


async def test_operacoes_guardadas_do_mesmo_codigo_nao_dobram(db, cena, erp):
    """A carga do script já conta a unidade da devolução que esperava o ERP voltar."""
    await _ja_existe(db, cena, erp, "z0099", 2, 0)
    for quantidade in (2, 1):
        op = {"quantidade": quantidade, "observacao": "", "custo": None, "a_partir_de": 0}
        cena.redis[f"z0099:entrada:{quantidade}"] = devolucao_erp.json.dumps(op)
    assert await devolucao_erp.completar_pendentes() == 2
    assert _saldos(cena, erp, "z0099") == (2, 2)


async def test_redis_fora_do_ar_nao_perde_a_entrada(db, cena, erp, monkeypatch):
    async def _fora(*_a):
        raise devolucao_erp.RedisError("fora do ar")

    monkeypatch.setattr(cena.redis, "hset", _fora)
    assert (await _lancar(db, await _devolver(db)))["ok"]
    assert _saldos(cena, erp, "z0001") == (1, 1)


async def test_correcao_que_falhou_e_foi_refeita_no_codigo_criado(client, auth_as, db, cena, erp):
    auth_as(cena.admin)
    corpo = {"sku": "dg077.pi", "condicao_produto": "Novo", "quantidade": 1}
    cena.bling.falha_entrada = 400
    r = await client.post(CORRECAO, json={**corpo, "estoque_nova_tag": "-"})
    assert not r.json()["ok"] and "→ z0001" in r.json()["message"]
    assert _no_erp(erp, "z0001") is None
    r = await client.post(CORRECAO, json={**corpo, "estoque_destino_sku": "z0001"})
    assert r.json()["ok"], r.text
    assert (_no_erp(erp, "z0001")[1], _no_bling(cena, "z0001")) == (1, 1)


@pytest.mark.parametrize(("entrou", "refeita"), [(1, 0), (0, 0), (0, 1)])
async def test_correcao_sem_resposta_do_bling_acerta_o_erp_depois(
    client, auth_as, db, cena, erp, monkeypatch, entrou, refeita
):
    auth_as(cena.admin)
    corpo = {"sku": "dg077.pi", "condicao_produto": "Novo", "quantidade": 1}
    cena.bling.falha_entrada = 504
    r = await client.post(CORRECAO, json={**corpo, "estoque_nova_tag": "-"})
    assert r.json()["action"] == "unconfirmed_correcao"
    if refeita:
        await client.post(CORRECAO, json={**corpo, "estoque_destino_sku": "z0001"})
    assert await devolucao_erp.completar_pendentes() == 0 and len(cena.redis) == 1
    cena.bling.saldo[cena.bling.criados["z0001"]["id"]] = entrou + refeita
    agora = devolucao_erp.time.time()
    monkeypatch.setattr(devolucao_erp.time, "time", lambda: agora + 601)
    assert await devolucao_erp.completar_pendentes() == 1
    assert _no_erp(erp, "z0001")[1] == entrou + refeita and cena.redis == {}


async def test_correcao_sem_resposta_nao_traz_o_que_saiu_pelo_produtos_2(
    client, auth_as, db, cena, erp, monkeypatch
):
    auth_as(cena.admin)
    await _ja_existe(db, cena, erp, "z0097", 5, 0)
    cena.bling.falha_entrada = 504
    corpo = {"sku": "dg077.pi", "condicao_produto": "Novo", "estoque_destino_sku": "z0097"}
    assert (await client.post(CORRECAO, json=corpo)).json()["action"] == "unconfirmed_correcao"
    agora = devolucao_erp.time.time()
    monkeypatch.setattr(devolucao_erp.time, "time", lambda: agora + 601)
    assert await devolucao_erp.completar_pendentes() == 1
    assert _saldos(cena, erp, "z0097") == (6, 1)


async def test_criar_novo_outra_vez_usa_o_codigo_que_ficou_vazio(client, auth_as, db, cena):
    auth_as(cena.admin)
    cena.bling.falha_entrada = 400
    row = await _devolver(db)
    await _lancar(db, row)
    assert (row.estoque_status, row.estoque_destino_sku) == ("falhou", "z0001")
    url = f"/api/devolutions/{row.id}"
    assert (await client.patch(url, json={"devolver_estoque": False})).status_code == 200
    novo = {"estoque_destino_sku": None, "estoque_nova_tag": "-"}
    r = await client.patch(url, json={**novo, "devolver_estoque": True})
    assert r.json()["bling_stock_result"]["sku"] == "z0001", r.text
    # Outra condição é outro produto: o nome e a Condição do z0001 são de novo.
    r = await client.patch(url, json={**novo, "condicao_produto": "Usado"})
    assert r.json()["bling_stock_result"]["sku"] == "z0002", r.text


# ================================================================ a janela, a tag e o script


async def test_a_janela_mostra_o_codigo_novo_e_os_que_existem(client, auth_as, db, cena):
    auth_as(cena.admin)
    for sku, condicao, novo in (
        ("dg077.pi", "Novo", {"sku": "z0001", "tag_envio": ".dv", "condicao": "Novo"}),
        ("b024.20", "Usado", {"sku": "z0001", "tag_envio": ".cd", "condicao": "Salvado"}),
        ("qq01", "Novo", {"sku": "z0001", "tag_envio": None, "condicao": "Novo"}),
    ):
        r = await client.get(
            "/api/devolutions/sku-suffixes", params={"sku": sku, "condicao": condicao}
        )
        assert r.status_code == 200, r.text
        # M-596: a prévia também traz os 11 campos, o que falta e as listas (test_..._m596).
        assert {k: r.json()["novo"][k] for k in novo} == novo, r.text
        existem = [v["sku"] for v in r.json()["variants"] if v["exists"]]
        assert existem == ([] if condicao == "Usado" else [sku])  # usado não volta no novo
    # nada reservado (as linhas de produto_regras que existem são as dos originais)
    z = select(ProdutoRegra.sku_base).where(ProdutoRegra.sku_base.like("z%"))
    assert await db.scalar(z) is None


async def test_a_janela_oferece_o_proprio_salvado_que_voltou_usado(client, auth_as, db, cena):
    auth_as(cena.admin)
    for condicao in ("Usado", "Novo"):
        sku = (await _lancar(db, await _devolver(db, condicao=condicao)))["sku"]
        r = await client.get(
            "/api/devolutions/sku-suffixes", params={"sku": sku, "condicao": "Usado"}
        )
        existem = [v["sku"] for v in r.json()["variants"] if v["exists"]]
        assert existem == ([sku] if condicao == "Usado" else [])


async def test_o_codigo_criado_fica_no_estoque_do_original(client, auth_as, db, cena):
    for sku in ("b024.20", "dg077.pi", "uaf001m1"):
        await _lancar(db, await _devolver(db, sku, "Usado"))
    # A Tag de envio é só onde o estoque conta: trocar a do celular não faz dele uma mala.
    await produto_tag_envio.gravar(db, "z0002", ".cd", ator=None)
    db.add(Product(user_id=cena.admin.id, sku="z0001+a001", name="Kit", stock=0, min_stock=0))
    await db.commit()
    do_centro = await sku_tags.z_do_centro(db)
    assert do_centro == {"z0001": "mala", "z0003": "eletro"}
    for tag, skus in (
        ("mala", ["b024.20", "z0001"]),
        ("us", ["z0001+a001", "z0002"]),
        ("eletro", ["uaf001m1", "z0003"]),
    ):
        assert {sku_tags.classify_sku_tag(sku, do_centro) for sku in skus} == {tag}
        no_banco = select(Product.sku).where(sku_tags.sql_clause_for_tag(Product.sku, tag))
        assert sorted(await db.scalars(no_banco)) == skus
    centros = tuple(Centro(uuid4(), nome) for nome in ("Celular", "Mala"))
    conta = ContaTabela("ml", None, "X", None, centros, None)
    for sku, centro in zip(("z0002", "z0001"), centros, strict=True):
        assert vendas._centro_do_item(conta, sku, False, do_centro) == centro.id
    assert pedido_sai_no_sabado(["b024.20", "z0001"], {"mala", "eletro"}, do_centro)

    # Vendida e devolvida de novo: continua mala para o vídeo do envio e para a mensagem da senha.
    auth_as(cena.admin)
    corpo = {"conta": "KFA", "condicao_produto": "Não devolvido", "motivo_devolucao": "Golpe"}
    r = await client.post("/api/devolutions", json={**corpo, "sku": "z0001"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "link_envio_obrigatorio"
    r = await client.post("/api/devolutions", json={**corpo, "sku": "z0002"})
    assert r.status_code == 201, r.text
    mala = Devolution(sku="z0001", tag=sku_tags.classify_sku_tag("z0001", do_centro))
    assert "o cadeado está travado" in texto_para(mala)
    assert "o cadeado está travado" not in texto_para(Devolution(sku="z0002", tag="us"))


async def test_script_simula_e_grava_sem_duplicar(db, cena, erp, capsys):
    codigos = (("z2828", "Celular A", 1), ("z2833.mala", "Mala B", 0))
    for pid, (sku, nome, saldo) in enumerate(codigos, 2828):
        cena.bling.saldo[pid] = saldo
        db.add(
            Product(
                user_id=cena.admin.id, sku=sku, name=nome, stock=saldo, min_stock=0,
                category="1" if saldo else "2", bling_product_id=pid,
            )
        )
    await db.commit()
    codigos = ["z2828", "z2833.mala", "z9999"]
    await script.rodar(codigos)
    tela = capsys.readouterr().out
    assert "z2828 | Celular A | Tag de envio .dv | Condição — | saldo 1" in tela
    assert "PULADO z9999" in tela
    assert _no_erp(erp, "z2828") is None and await _cadastro("z2828") == (None, [])

    for _ in range(2):
        await script.rodar(codigos, gravar=True)
        assert _no_erp(erp, "z2828") == ("Celular A", 1)
        assert _no_erp(erp, "z2833.mala") == ("Mala B", 0)
        assert (await _cadastro("z2828"))[0] == ".dv"
        assert (await _cadastro("z2833.mala"))[0] is None


async def test_script_usa_a_tag_do_original_e_completa_o_saldo(db, cena, erp):
    # Sem categoria nem centro de custo, quem diz a tag é o produto devolvido. Uma das 3 unidades
    # está reservada no Bling.
    cena.bling.saldo[2831] = 3
    db.add(
        Product(
            user_id=cena.admin.id, sku="z2831", name="Relógio", stock=2, reserved_stock=1,
            min_stock=0, bling_product_id=2831,
        )
    )
    await _devolver(db, estoque_mov_sku="z2831", estoque_mov_action="product_created_avulso")
    await devolucao_erp.entrada("z2831", 1, "outra devolução, antes da carga")
    for _ in range(2):
        await script.rodar(["z2831"], gravar=True)
        assert _no_erp(erp, "z2831")[1] == 3
    assert (await _cadastro("z2831"))[0] == ".dv"
