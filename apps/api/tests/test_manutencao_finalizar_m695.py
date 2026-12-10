"""M-695 (10/12/2026) — Pedidos › Manutenção › "Finalizar manutenção": a prévia da janela
(GET /api/pedidos-venda/manutencao/{id}/finalizar) e a finalização (POST, com Idempotency-Key):
Novo num armazém ativo do mesmo número (a janela escolhe o armazém, nunca o código; registro com
tag nunca é reabilitado; a mala sem tag, sim), Salvado num z sem kits, pelo caminho da Devolução,
resolvendo o MESMO lançamento; a tela sempre com o código sem a tag de envio e o armazém à parte
(a ideia nova de 10/12/2026); a trava do PATCH da Devolução na linha finalizada; a migration 0604.

O ERP é o de verdade (SQLite temporário, atrás do portão como na produção): o Estoque da janela é
o CSV de produtos dele (a mesma leitura da lista), a reabilitação é o product.restore e o Ativo
dele, e o z entra lá pelo espelho da Devolução. O Bling e o Redis são de mentira. Só dados FALSOS.
"""

# ruff: noqa: S608
from __future__ import annotations

import asyncio
import importlib.util
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import func, select, text

import app.redis_client as rc
from app.config import get_settings
from app.db import session_scope
from app.erp_local import lotes_abertos, product_details
from app.erp_local.api import create_app
from app.historico import nomes
from app.models import (
    Base,
    BlingOrder,
    CentroCusto,
    Devolution,
    HistoricoEvento,
    Product,
    ProductCategory,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    ProdutoRegraCondicao,
    Refund,
    Segment,
    UserRole,
)
from app.models.produto_cadastro import (
    CHAVE_CATEGORIA,
    CHAVE_CONDICAO,
    CHAVE_COR,
    CHAVE_TAG_ENVIO,
)
from app.security.jwt import issue_session_token
from app.services import devolucao_erp, erp_acesso
from app.services import devolution_stock_return as dsr
from app.services import manutencao_finalizar as mf
from app.services import pedido_manutencao as pm
from app.services.pricing import linhas_do_cadastro_leitura as leitura

pytestmark = pytest.mark.asyncio

ROTA = "/api/pedidos-venda/manutencao"
VER = {"erp_pedidos": {"view": True, "edit": False, "delete": False}}
CHAVE = {"Idempotency-Key": "tela-m695-0001"}
TAGS = (".cd", ".ci", ".dv", ".pi", ".ra", ".sp")
# Os códigos que já existem no Bling (e em products), com o id de lá.
NO_BLING = {
    "dg010.pi": 101,
    "dg010.sp": 102,
    "dg1022.pi": 103,
    "dg023": 104,
    "dg020.pi": 105,
    "z0399": 106,
    "z0398": 107,
    "b030.18": 108,
}


class _Redis(dict):
    async def hset(self, _chave, campo, valor):
        self[campo] = valor

    async def hgetall(self, _chave):
        return dict(self)

    async def hdel(self, _chave, campo):
        self.pop(campo, None)

    async def sadd(self, *_a):
        return 1

    async def srem(self, *_a):
        return 1


class Queda(BaseException):  # noqa: N818 — o processo caiu (nenhum except Exception pega)
    """O processo caiu no meio (não é um erro que o código trata)."""


class _Bling:
    """O Bling de mentira: os produtos (código → id), o saldo, as entradas lançadas e a situação
    do pedido. `cai_ao_criar` = a próxima criação derruba o processo."""

    def __init__(self):
        self.criados: dict[str, dict] = {}
        self.ids: dict[str, int] = dict(NO_BLING)
        self.saldo: dict[int, int] = {}
        self.entradas: list[tuple[int, int, str, str]] = []
        self.situacoes: list[tuple[int, int]] = []
        self.cai_ao_criar = False

    async def produtos_com_codigo(self, codigo):
        await asyncio.sleep(0)
        pid = self.ids.get(codigo)
        return [{"id": pid, "situacao": "A"}] if pid else []

    async def create_product(self, *, sku, name, price=None, category_id=None):
        await asyncio.sleep(0)
        if self.cai_ao_criar:
            self.cai_ao_criar = False
            raise Queda("o processo caiu")
        assert sku not in self.ids, f"{sku} criado 2 vezes no Bling"
        pid = 990000 + len(self.criados)
        self.criados[sku] = {"id": pid, "nome": name, "categoria": category_id, "preco": price}
        self.ids[sku] = pid
        return {"id": pid}

    async def get_product(self, pid):
        async with session_scope() as s:
            p = await s.scalar(select(Product).where(Product.bling_product_id == pid))
        return {"nome": p.name, "categoria": {"id": p.category}}

    async def find_active_product_by_sku(self, sku, **_kw):
        pid = self.ids.get(sku)
        return {"id": pid} if pid else None

    async def _request(self, _metodo, caminho, *, params):
        assert caminho == "/estoques/saldos"
        saldos = [
            {"produto": {"id": int(pid)}, "saldoFisicoTotal": self.saldo.get(int(pid), 0)}
            for _, pid in params
        ]
        return httpx.Response(200, json={"data": saldos}, request=httpx.Request("GET", "http://b"))

    async def update_stock_by_id(self, pid, *, qty, operation, observacao="", **_kw):
        await asyncio.sleep(0)
        self.saldo[pid] = self.saldo.get(pid, 0) + (qty if operation == "E" else -qty)
        self.entradas.append((pid, qty, operation, observacao))
        return {}

    async def update_order_situacao(self, bling_id, situacao):
        await asyncio.sleep(0)
        self.situacoes.append((int(bling_id), int(situacao)))
        return True


# ================================================================ o ERP de verdade


@pytest.fixture
def erp(tmp_path, monkeypatch):
    """O ERP (SQLite temporário): o Estoque da janela (o CSV de produtos), a reabilitação e o
    espelho do z da Devolução passam todos por ele."""
    monkeypatch.setenv("ERP_ALLOWED_HOSTS", urlsplit(get_settings().erp_interno_url).hostname or "")
    monkeypatch.setenv("ERP_TRUST_PROXY", "1")
    monkeypatch.setenv("ERP_ESTOQUE_PONTE", "0")
    app = create_app(tmp_path / "erp.sqlite3")
    base = app.state.erp
    base.command("seed", "demo.seed", {})
    with base.connection() as db:
        for chave, nome in (("c1", "Celular"), ("c2", "Mala")):
            db.execute(
                "INSERT INTO own_categories VALUES (?,NULL,?,'active',1,'{}','x')", (chave, nome)
            )
        db.commit()
    lotes_abertos.guardar(base, [])  # a cópia dos lotes da Compras em dia (a lixeira funciona)
    transporte = httpx.ASGITransport(app=app)
    monkeypatch.setattr(devolucao_erp, "_TRANSPORTE_ERP", transporte)
    original = leitura.buscar_produtos_do_erp

    async def _csv(transport=None):
        return await original(transport=transporte)

    monkeypatch.setattr(leitura, "buscar_produtos_do_erp", _csv)
    return base


def _versao(base, sku: str) -> int:
    with base.connection() as db:
        return product_details.details(db, sku)["version"]


def _situacao(base, sku: str) -> str | None:
    with base.connection() as db:
        if not db.execute("SELECT 1 FROM products WHERE sku=?", (sku,)).fetchone():
            return None
        return product_details.details(db, sku)["status"]


def _saldo_erp(base, sku: str) -> int:
    with base.connection() as db:
        return int(base.balance(db, sku, "geral")[0])


def _produtos_erp(base) -> list[str]:
    with base.connection() as db:
        return sorted(r[0] for r in db.execute("SELECT sku FROM products"))


def _entradas_erp(base, texto: str) -> int:
    """Quantos lançamentos de estoque do ERP levam `texto` na observação."""
    with base.connection() as db:
        payloads = [
            r[0] for r in db.execute("SELECT payload FROM events WHERE kind='stock.own.post'")
        ]
    return sum(texto in json.dumps(json.loads(p), ensure_ascii=False) for p in payloads)


def _devolucao_lanca_o_codigo_normal_no_erp() -> bool:
    """O caminho da Devolução lança no ERP a volta no código normal (não z)? Sim desde o 55bb07e6
    do main (10/12/2026, "a volta ao estoque no código do pedido entra também no Estoque do
    DaVinci"); numa base de antes dele, só o z. A M-695 segue a Devolução nos dois casos."""
    return hasattr(devolucao_erp, "_no_codigo_do_pedido")


def _no_erp(base, sku: str, nome: str, custo: str = "100", situacao: str = "active") -> None:
    base.command(
        f"c-{sku}",
        "product.create",
        {"sku": sku, "name": nome, "kind": "simple", "price": custo, "cost_price": custo},
    )
    base.command(
        f"cat-{sku}",
        "category.assign",
        {"items": [{"sku": sku, "version": 0, "category_id": "c1"}]},
    )
    if situacao == "deleted":
        base.command(
            f"del-{sku}", "product.delete", {"items": [{"sku": sku, "version": _versao(base, sku)}]}
        )
    elif situacao == "inactive":
        base.command(
            f"ina-{sku}",
            "product.batch",
            {"items": [{"sku": sku, "version": _versao(base, sku)}], "status": "inactive"},
        )


# ================================================================ a cena


@pytest_asyncio.fixture
async def cena(db, make_user, erp, monkeypatch):
    harry = await make_user(role=UserRole.ADMIN, email=f"harry-{uuid4().hex[:6]}@davinci-test.com")
    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({harry.email}))
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    cond = ProdutoCadastroTipo(nome="Condição", chave=CHAVE_CONDICAO)
    tipo_cor = ProdutoCadastroTipo(nome="Cor", chave=CHAVE_COR)
    tipo_cat = ProdutoCadastroTipo(nome="Categoria", chave=CHAVE_CATEGORIA)
    db.add_all([tag, cond, tipo_cor, tipo_cat])
    await db.flush()
    tags = {t: ProdutoCadastro(tipo_id=tag.id, nome=t) for t in TAGS}
    db.add_all(tags.values())
    db.add_all(ProdutoCadastro(tipo_id=cond.id, nome=n) for n in ("Novo", "Salvado"))
    preto = ProdutoCadastro(tipo_id=tipo_cor.id, nome="Preto")
    db.add(preto)
    centros = {}
    categorias = {}
    for i, nome in ((1, "Celular"), (2, "Mala")):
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
        cat = ProdutoCadastro(tipo_id=tipo_cat.id, nome=nome, centro_custo_id=centro.id)
        db.add(cat)
        await db.flush()
        centros[nome], categorias[nome] = centro, cat
    for sku, pid in NO_BLING.items():
        db.add(
            Product(
                user_id=harry.id,
                sku=sku,
                name=f"Uranyx {sku}",
                stock=0,
                min_stock=0,
                situacao="A",
                bling_product_id=pid,
                category="1",
                cost_price=50,
            )
        )
    # O cadastro do DaVinci dos originais (Cor, NCM, DUIMP, centro); o dg020 sem Cor; o dg023
    # (sem tag) com o armazém .sp.
    for base, cor in (("dg010", preto.id), ("dg1022", preto.id), ("dg020", None)):
        db.add(
            ProdutoRegra(
                sku_base=base,
                cor_id=cor,
                ncm="85171300",
                duimp_padrao="DUIMP 26BR0000000001-0",
                centro_custo_id=centros["Celular"].id,
            )
        )
    db.add(ProdutoRegra(sku_base="dg023", tag_envio_id=tags[".sp"].id))
    for sku in ("z0399", "z0398"):
        db.add(
            ProdutoRegra(
                sku_base=sku,
                cor_id=preto.id,
                ncm="85171300",
                duimp_padrao="DUIMP 26BR0000000001-0",
                centro_custo_id=centros["Celular"].id,
            )
        )
    await db.execute(
        text(
            f'CREATE TABLE IF NOT EXISTS "{Base.metadata.schema}".pricing_product_variant ('
            " pricing_product_id uuid NOT NULL, segment_id uuid, variant_norm text NOT NULL,"
            " vlen int NOT NULL)"
        )
    )
    await db.commit()

    # O Estoque (ERP): dg010 ativo em 2 armazéns (.pi e .sp) e excluído no .ci; dg023.ra não existe
    # mais, o dg023 (sem tag) sim; dg1022.pi e dg1022.sp excluídos; z0399 ativo, z0398 excluído; o
    # dg020.pi sem Cor no cadastro; a mala b030.18 (sem tag no código) excluída.
    _no_erp(erp, "dg010.pi", "Uranyx F105 12.64 - Preto", "1720")
    _no_erp(erp, "dg010.sp", "Uranyx F105 12.64 - Preto", "1720")
    _no_erp(erp, "dg010.ci", "Uranyx F105 12.64 - Preto", "1720", situacao="deleted")
    _no_erp(erp, "b030.18", "Mala Lisa M2", "80", situacao="deleted")
    _no_erp(erp, "dg023", "Uranyx A17", "470")
    _no_erp(erp, "dg023.ra", "Uranyx A17 antigo", "300", situacao="inactive")
    _no_erp(erp, "dg1022.pi", "Uranyx X9", "800", situacao="deleted")
    _no_erp(erp, "dg1022.sp", "Uranyx X9", "800", situacao="deleted")
    _no_erp(erp, "dg020.pi", "Uranyx Sem Cor", "200")
    _no_erp(erp, "z0399", "Uranyx salvado SALVADO", "674.5")
    _no_erp(erp, "z0398", "Uranyx outro SALVADO", "300", situacao="deleted")

    bling, redis = _Bling(), _Redis()

    async def _client(_session):
        return bling

    async def _nada(*_a, **_k):
        return None

    async def _em_products(session, pid, _ctx):
        sku = next(s for s, i in bling.ids.items() if i == pid)
        if not await session.scalar(select(Product.id).where(Product.sku == sku)):
            p = bling.criados[sku]
            session.add(
                Product(
                    user_id=harry.id,
                    sku=sku,
                    name=p["nome"],
                    stock=0,
                    min_stock=0,
                    situacao="A",
                    bling_product_id=pid,
                    category=p["categoria"],
                )
            )
            await session.commit()

    monkeypatch.setattr(rc, "redis", redis)
    monkeypatch.setattr(dsr, "_get_bling_client", _client)
    monkeypatch.setattr(dsr, "_ensure_local_product", _em_products)
    monkeypatch.setattr(dsr, "_persist_cost", _nada)
    return SimpleNamespace(
        harry=harry,
        bling=bling,
        redis=redis,
        preto=preto,
        centros=centros,
        categorias=categorias,
    )


async def _lanc(db, sku: str, pedido: str = "313500", **kw) -> Devolution:
    base = {
        "conta": "Shopee ATV",
        "condicao_produto": "Manutenção",
        "quantidade": 1,
        "pedido_bling": pedido,
        "sku": sku,
        "produtos": f"Produto {sku}",
        "custo_produto": 90.0,
        "tecnico": "Ozarias",
        "custo_manutencao": 150.0,
    }
    row = Devolution(**{**base, **kw})
    db.add(row)
    await db.commit()
    return row


async def _pedido(db, numero: str = "313500", bling_id: int = 91) -> None:
    db.add(BlingOrder(bling_id=bling_id, numero=numero, item_codigo="x", item_index=0))
    await db.commit()


async def _linha(db, row: Devolution) -> Devolution:
    await db.refresh(row)
    return row


def _logar(client, user) -> None:
    """O login de verdade (o cookie): o Histórico fica com a pessoa."""
    token, _, _ = issue_session_token(sub=user.open_id, role=user.role.value)
    client.cookies.set(get_settings().cookie_name, token)


async def _finalizar(client, row, chave=CHAVE, **corpo):
    return await client.post(f"{ROTA}/{row.id}/finalizar", json=corpo, headers=chave)


# ================================================================ a prévia


async def test_previa_novo_nos_armazens_ativos_com_o_codigo_sem_tag(client, db, cena, auth_as):
    vendido = await _lanc(db, "dg010.pi", custo_manutencao=None)
    sem_tag = await _lanc(db, "dg023.ra", pedido="313501", quantidade=2)
    outra = await _lanc(db, "a001.pi", condicao_produto="Novo")
    auth_as(cena.harry)

    r = await client.get(f"{ROTA}/{vendido.id}/finalizar")

    assert r.status_code == 200, r.text
    p = r.json()
    assert (p["pedido"], p["produto"], p["codigo"], p["quantidade"]) == (
        "313500",
        "Uranyx F105 12.64 - Preto",
        "dg010",
        1,
    )
    assert (p["valor"], p["valor_vazio_aviso"]) == (None, True)
    # As outras peças: o código sem a tag e a condição ("a001 Novo"), sem armazém.
    assert p["outras_pecas"] == [{"codigo": "a001", "condicao": "Novo"}]
    novo = p["novo"]
    assert (novo["ligado"], novo["motivo"], novo["aviso"], novo["reabilita"]) == (
        True,
        None,
        None,
        False,
    )
    assert novo["escolha_unica"] is False  # caixinhas, a origem marcada
    # Só os armazéns ATIVOS do número (o .ci excluído não aparece); o armazém à parte do código.
    assert [(a["armazem"], a["nome"], a["origem"], a["ativo"]) for a in novo["armazens"]] == [
        (".pi", "pi", True, True),
        (".sp", "sp", False, True),
    ]
    assert novo["texto"] == "Armazém pi · Entrada de 1 unidade, no armazém de origem"
    assert novo["armazens"][1]["texto"] == (
        "Armazém sp · Entrada de 1 unidade, fora do armazém de origem (pi)"
    )
    # Nenhum código com a tag na janela.
    assert not any(c in json.dumps(p) for c in ("dg010.pi", "dg010.sp", "a001.pi"))
    salvado = p["salvado"]
    assert (salvado["acao"], salvado["codigo"], salvado["faltam"]) == ("criar", "z0400", [])
    assert salvado["texto"] == (
        "Cria o z0400 · Produto com a mesma Descrição, Condição Salvado, sem kits. "
        "Entrada de 1 unidade"
    )
    assert (p["finalizado"], p["pode_finalizar"], p["estoque_lido"]) == (None, True, True)
    del outra

    # dg023.ra não existe mais (inativo): não é opção nem origem; o produto sem tag (dg023, que
    # conta no armazém .sp pela Tag de envio do cadastro) é.
    r = await client.get(f"{ROTA}/{sem_tag.id}/finalizar")
    novo = r.json()["novo"]
    assert [(a["armazem"], a["nome"], a["origem"]) for a in novo["armazens"]] == [("", "sp", False)]
    assert novo["escolha_unica"] is True
    assert novo["texto"] == "Armazém sp · Entrada de 2 unidades, fora do armazém de origem (ra)"
    assert r.json()["codigo"] == "dg023"
    assert "dg023.ra" not in r.text
    # Nada foi gravado nem reservado pela prévia.
    assert (
        await db.scalar(
            select(func.count()).select_from(ProdutoRegra).where(ProdutoRegra.sku_base == "z0400")
        )
        == 0
    )
    assert (await _linha(db, vendido)).manutencao_destino is None


async def test_registro_do_armazem_e_o_unico_lugar_da_traducao():
    """número + armazém → o código onde a entrada é lançada (hoje, o registro com a tag)."""
    assert mf.registro_do_armazem("dg010", ".pi") == "dg010.pi"
    assert mf.registro_do_armazem("dg023+a004", ".ci") == "dg023.ci+a004.ci"
    assert mf.registro_do_armazem("b030.18", "") == "b030.18"
    assert mf.registro_do_armazem("b030.18", None) == "b030.18"
    # Com o código vendido como molde, a tag só nas peças que têm tag nele (o acessório sem tag
    # fica sem); o kit misturado, uma tag por peça com tag, na ordem.
    assert mf.registro_do_armazem("dg077+a001", ".sp", "dg077.ci+a001") == "dg077.sp+a001"
    assert mf.registro_do_armazem("dg077+a001", ".ci", "dg077.ci+a001") == "dg077.ci+a001"
    assert mf.registro_do_armazem("dg023+a004", ".ci", "dg023+a004") == "dg023.ci+a004.ci"
    assert mf.registro_do_armazem("dg088+a003", ".ci+.pi", "dg088.ci+a003.pi") == (
        "dg088.ci+a003.pi"
    )
    assert mf.registro_do_armazem("dg088+a003", ".sp", "dg088.ci+a003.pi") == "dg088.sp+a003.sp"
    tags = list(TAGS)
    assert mf.sem_tag("dg023.ci+a004.ci", tags) == "dg023+a004"
    assert mf.armazem_do_codigo("dg023.ci+a004.ci", tags) == ".ci"
    assert mf.armazem_do_codigo("dg077.ci+a001", tags) == ".ci"  # o acessório sem tag não conta
    assert mf.armazem_do_codigo("dg023.ci+a004.sp", tags) == ".ci+.sp"  # o kit misturado
    assert mf.nome_do_armazem(".ci+.sp") == "ci+sp"
    assert mf.armazem_do_codigo("b030.18", tags) is None
    # O kit: o mesmo número em cada armazém ativo, pela mesma tradução.
    estoque = pm.indice_do_estoque(
        leitura.ler_produtos_csv(
            "Código;Descrição;Tipo;Situação;Custo inicial\n"
            "dg023.ci+a004.ci;Kit;kit;active;520\n"
            "dg023.sp+a004.sp;Kit;kit;inactive;520\n"
        )
    )
    plano = mf.plano_novo("dg023.sp+a004.sp", estoque, tags, {})
    assert (plano.ligado, plano.numero) == (True, "dg023+a004")
    assert [(a.armazem, a.registro, a.origem) for a in plano.armazens] == [
        (".ci", "dg023.ci+a004.ci", False)
    ]
    assert plano.texto(plano.armazens[0], 1) == (
        "Armazém ci · Entrada de 1 unidade, fora do armazém de origem (sp)"
    )


async def test_novo_do_kit_com_acessorio_sem_tag_ou_misturado_volta_ao_proprio_kit():
    """O kit cujas peças não têm todas a mesma tag (o acessório sem tag, dg077.ci+a001; tags
    diferentes, dg088.ci+a003.pi e dg023.ci+a004.sp) existe no Estoque: o Novo liga com o próprio
    kit vendido como origem, nunca "Sem cadastro" nem outro kit."""
    tags = list(TAGS)
    estoque = pm.indice_do_estoque(
        leitura.ler_produtos_csv(
            "Código;Descrição;Tipo;Situação;Custo inicial\n"
            "dg077.ci+a001;Kit;kit;active;300\n"
            "dg088.ci+a003.pi;Kit;kit;active;300\n"
            "dg023.ci+a004.sp;Kit;kit;active;300\n"
            "dg017.pi+cp01;Kit;kit;active;300\n"
            "dg053.sp+a001;Kit;kit;active;300\n"
            "dg053.sp+a001.sp;Kit;kit;active;310\n"
            "dg053.ci+a001.ci;Kit;kit;active;320\n"
        )
    )
    casos = {
        "dg077.ci+a001": ("dg077+a001", [(".ci", "dg077.ci+a001", "ci", True)]),
        "dg088.ci+a003.pi": ("dg088+a003", [(".ci+.pi", "dg088.ci+a003.pi", "ci+pi", True)]),
        "dg023.ci+a004.sp": ("dg023+a004", [(".ci+.sp", "dg023.ci+a004.sp", "ci+sp", True)]),
        "dg017.pi+cp01": ("dg017+cp01", [(".pi", "dg017.pi+cp01", "pi", True)]),
        # O mesmo número com a tag também no acessório (dg053.sp+a001.sp): a entrada vai no kit
        # vendido; o .ci, pelo registro dele.
        "dg053.sp+a001": (
            "dg053+a001",
            [(".ci", "dg053.ci+a001.ci", "ci", False), (".sp", "dg053.sp+a001", "sp", True)],
        ),
    }
    for vendido, (numero, opcoes) in casos.items():
        plano = mf.plano_novo(vendido, estoque, tags, {})
        assert (plano.ligado, plano.numero, plano.motivo) == (True, numero, None), vendido
        assert [(a.armazem, a.registro, a.nome, a.origem) for a in plano.armazens] == opcoes
        origem = plano.origem
        assert plano.texto(origem, 1) == (
            f"Armazém {origem.nome} · Entrada de 1 unidade, no armazém de origem"
        )
        # O POST manda o armazém com ou sem os pontos.
        assert plano.armazem(origem.nome) is origem
        assert plano.armazem(origem.armazem) is origem
        # A lista mostra o custo do Estoque para o mesmo lançamento (a lista e a janela batem).
        assert pm.codigo_e_custo(vendido, 1, 9.0, estoque, tags).custo_dica == pm.DICA_ATIVO
    # O kit misturado inativo: nenhum armazém ativo (não "Sem cadastro"); nunca reabilita.
    inativo = pm.indice_do_estoque(
        leitura.ler_produtos_csv(
            "Código;Descrição;Tipo;Situação;Custo inicial\ndg088.ci+a003.pi;Kit;kit;inactive;300\n"
        )
    )
    plano = mf.plano_novo("dg088.ci+a003.pi", inativo, tags, {})
    assert (plano.ligado, plano.motivo, plano.armazens) == (False, mf.NENHUM_ATIVO, [])


async def test_previa_novo_desligado_sem_cadastro_e_ja_z(client, db, cena, auth_as):
    sem_cadastro = await _lanc(db, "dg1017.pi")
    ja_z = await _lanc(db, "z0399", pedido="313502")
    sem_z = await _lanc(db, "z0391", pedido="313503", custo_produto=560.0)
    auth_as(cena.harry)

    p = (await client.get(f"{ROTA}/{sem_cadastro.id}/finalizar")).json()
    assert (p["novo"]["ligado"], p["novo"]["motivo"]) == (False, "Sem cadastro no Estoque")
    assert p["novo"]["aviso"] == "Sem cadastro no Estoque: só pode voltar como Salvado."
    assert p["codigo"] == "dg1017"
    assert p["produto"] == "Produto dg1017.pi"  # sem cadastro: o nome do lançamento
    p = (await client.get(f"{ROTA}/{ja_z.id}/finalizar")).json()
    assert (p["novo"]["ligado"], p["novo"]["motivo"]) == (False, "Produto já é salvado")
    assert (p["salvado"]["acao"], p["salvado"]["codigo"]) == ("voltar", "z0399")
    p = (await client.get(f"{ROTA}/{sem_z.id}/finalizar")).json()
    assert (p["salvado"]["acao"], p["salvado"]["codigo"]) == ("criar_mesmo_codigo", "z0391")
    # Sem cadastro: a Cor, a Categoria, o NCM e a DUIMP a janela pergunta (o centro veio do
    # começo do código, o Custo e o Nome do lançamento).
    assert [f["campo"] for f in p["salvado"]["faltam"]] == [
        "cor",
        "categoria",
        "ncm",
        "duimp_padrao",
    ]
    cor = p["salvado"]["faltam"][0]
    assert (cor["rotulo"], cor["tipo"], cor["opcoes"]) == (
        "Cor",
        "lista",
        [{"id": str(cena.preto.id), "nome": "Preto"}],
    )

    # POST Novo nos dois: 422, nada gravado.
    for row, motivo in ((sem_cadastro, "Sem cadastro no Estoque"), (ja_z, "Produto já é salvado")):
        r = await _finalizar(client, row, condicao="Novo", armazem=".pi")
        assert r.status_code == 422, r.text
        assert r.json()["detail"] == {
            "code": "novo_indisponivel",
            "message": f"{motivo}: só pode voltar como Salvado.",
        }
        row = await _linha(db, row)
        assert (row.manutencao_finalizada_em, row.manutencao_destino, row.estoque_status) == (
            None,
            None,
            None,
        )
    assert cena.bling.entradas == []


# ================================================================ Novo


async def test_novo_ativo_entra_no_armazem_escolhido_e_resolve_o_lancamento(client, db, cena, erp):
    await _pedido(db)
    reembolso = Refund(pedido_bling="313500", conta="Shopee ATV", tipo="Manutenção", reembolso=-150)
    db.add(reembolso)
    row = await _lanc(db, "dg010.pi")
    refunds_antes = await db.scalar(select(func.count()).select_from(Refund))
    _logar(client, cena.harry)

    r = await _finalizar(client, row, condicao="Novo", armazem=".pi")

    assert r.status_code == 200, r.text
    hoje = mf.dia(datetime.now(UTC))
    assert r.json() == {
        "id": str(row.id),
        "finalizado": hoje,
        "condicao": "Novo",
        "codigo": "dg010",
        "armazem": "pi",
        "estoque_status": "ok",
        "resumo": f"Resolvido em {mf._br(hoje)}. dg010 voltou Novo ao armazém pi",
        "situacao": "Resolvido",
        "mensagem": "Finalizado: a situação do pedido passa para Resolvido.",
    }
    # A entrada vai no registro do armazém (registro_do_armazem: dg010 + .pi), só no servidor.
    row = await _linha(db, row)
    assert (row.manutencao_destino, row.estoque_destino_sku, row.estoque_mov_sku) == (
        "Novo",
        "dg010.pi",
        "dg010.pi",
    )
    assert (row.devolver_estoque, row.manutencao, row.estoque_status) == (True, True, "ok")
    assert row.manutencao_finalizada_por == cena.harry.id
    assert row.manutencao_finalizada_em is not None and row.data_devolvido_estoque is not None
    # Uma entrada, de 1 unidade, no dg010.pi, com a observação da finalização.
    assert cena.bling.entradas == [
        (101, 1, "E", "Manutenção finalizada · pedido 313500"),
    ]
    assert cena.bling.situacoes == [(91, dsr.SITUACAO_RESOLVIDO)]
    # No ERP, o que a Devolução lança: desde 10/12 (55bb07e6) a volta no código normal entra
    # também lá, 1 unidade no dg010.pi, com a mesma observação; numa base de antes, só o z (o ERP
    # não muda).
    obs = "Manutenção finalizada · pedido 313500"
    if _devolucao_lanca_o_codigo_normal_no_erp():
        assert (_saldo_erp(erp, "dg010.pi"), _entradas_erp(erp, obs)) == (1, 1)
    else:
        assert (_saldo_erp(erp, "dg010.pi"), _entradas_erp(erp, obs)) == (0, 0)
    assert cena.redis == {}
    # Reembolso: nenhum débito novo; o Valor fica como estava.
    await db.refresh(reembolso)
    assert reembolso.reembolso == -150
    assert await db.scalar(select(func.count()).select_from(Refund)) == refunds_antes
    assert row.custo_manutencao == 150.0
    # O Histórico com a pessoa e o nome da ação.
    [ev] = (
        await db.scalars(
            select(HistoricoEvento)
            .where(HistoricoEvento.metodo == "POST")
            .execution_options(populate_existing=True)
        )
    ).all()
    rota = "/api/pedidos-venda/manutencao/{lancamento_id}/finalizar"
    assert (ev.rota, ev.ator_id, ev.acao) == (rota, cena.harry.id, nomes.ACOES[("POST", rota)])

    # A lista: a data, a dica, sem o botão; sai das pendências da Devolução (destino escolhido).
    item = next(i for i in (await client.get(ROTA)).json()["itens"] if i["id"] == str(row.id))
    assert (item["finalizado"], item["pode_finalizar"], item["estoque_status"]) == (
        hoje,
        False,
        "ok",
    )
    assert (
        item["finalizado_resumo"] == f"Resolvido em {mf._br(hoje)}. dg010 voltou Novo ao armazém pi"
    )
    assert item["codigo"] == "dg010"
    # A prévia de depois: o finalizado com o código sem a tag e o armazém à parte.
    fin = (await client.get(f"{ROTA}/{row.id}/finalizar")).json()["finalizado"]
    assert (fin["condicao"], fin["codigo"], fin["armazem"]) == ("Novo", "dg010", "pi")

    # O mesmo POST de novo (2º clique, outra aba, outra chave): o estado gravado, nada novo.
    r2 = await _finalizar(
        client, row, chave={"Idempotency-Key": "outra-aba-0002"}, condicao="Novo", armazem=".pi"
    )
    assert r2.status_code == 200 and r2.json()["estoque_status"] == "ok"
    assert len(cena.bling.entradas) == 1
    assert _entradas_erp(erp, obs) <= 1 and _saldo_erp(erp, "dg010.pi") <= 1
    # Outra condição depois de finalizado: 409.
    r3 = await _finalizar(client, row, condicao="Salvado")
    assert r3.status_code == 409 and r3.json()["detail"]["code"] == "ja_finalizado"
    # O Técnico, o Serviço e o Valor continuam editáveis (M-694).
    r4 = await client.patch(f"{ROTA}/{row.id}", json={"valor": 99})
    assert r4.status_code == 200 and r4.json()["valor"] == 99.0


async def test_novo_fora_do_armazem_de_origem_e_armazem_invalido(client, db, cena, erp, auth_as):
    await _pedido(db)
    row = await _lanc(db, "dg010.pi")
    auth_as(cena.harry)

    # O .ci excluído não é opção (nunca reabilita registro com tag); sem armazém, também não.
    for corpo in ({"armazem": ".ci"}, {}, {"armazem": ""}, {"armazem": "dg010.pi"}):
        r = await _finalizar(client, row, condicao="Novo", **corpo)
        assert r.status_code == 422 and r.json()["detail"]["code"] == "codigo_invalido", corpo
    assert _situacao(erp, "dg010.ci") == "deleted"
    r = await _finalizar(client, row, condicao="Usado")
    assert r.status_code == 422 and r.json()["detail"]["code"] == "condicao_invalida"
    r = await client.post(f"{ROTA}/{row.id}/finalizar", json={"condicao": "Novo"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "idempotency_key"
    assert (await _linha(db, row)).manutencao_finalizada_em is None

    # O armazém com ou sem o ponto ("sp" = ".sp").
    r = await _finalizar(client, row, condicao="Novo", armazem="sp")
    assert r.status_code == 200, r.text
    assert (r.json()["codigo"], r.json()["armazem"], r.json()["estoque_status"]) == (
        "dg010",
        "sp",
        "ok",
    )
    assert cena.bling.entradas == [(102, 1, "E", "Manutenção finalizada · pedido 313500")]


async def test_novo_nunca_reabilita_registro_com_tag(client, db, cena, erp, auth_as):
    await _pedido(db)
    # Todos os armazéns do dg1022 excluídos: Novo desligado, nada reabilitado.
    row = await _lanc(db, "dg1022.pi", quantidade=2)
    # A origem (dg010.ci) excluída: não aparece; os outros armazéns ativos, sem origem marcada.
    origem_fora = await _lanc(db, "dg010.ci", pedido="313501")
    antes = _produtos_erp(erp)
    auth_as(cena.harry)

    p = (await client.get(f"{ROTA}/{row.id}/finalizar")).json()
    aviso = "Nenhum armazém ativo para este produto: finalize como Salvado."
    assert (p["novo"]["ligado"], p["novo"]["armazens"], p["novo"]["reabilita"]) == (
        False,
        [],
        False,
    )
    assert (p["novo"]["motivo"], p["novo"]["aviso"]) == (
        "Nenhum armazém ativo para este produto",
        aviso,
    )
    assert p["salvado"]["acao"] == "criar"  # o Salvado continua

    for armazem in (".pi", ".sp", ""):
        r = await _finalizar(client, row, condicao="Novo", armazem=armazem)
        assert r.status_code == 422, r.text
        assert r.json()["detail"] == {"code": "novo_indisponivel", "message": aviso}
    assert (_situacao(erp, "dg1022.pi"), _situacao(erp, "dg1022.sp")) == ("deleted", "deleted")
    assert _produtos_erp(erp) == antes
    assert cena.bling.entradas == []
    row = await _linha(db, row)
    assert (row.manutencao_finalizada_em, row.manutencao_destino) == (None, None)

    p = (await client.get(f"{ROTA}/{origem_fora.id}/finalizar")).json()
    assert p["novo"]["ligado"] is True and p["novo"]["escolha_unica"] is False
    assert [(a["armazem"], a["origem"]) for a in p["novo"]["armazens"]] == [
        (".pi", False),
        (".sp", False),
    ]
    assert p["novo"]["texto"] is None  # nenhum marcado: a janela pede o armazém
    assert p["novo"]["armazens"][0]["texto"] == (
        "Armazém pi · Entrada de 1 unidade, fora do armazém de origem (ci)"
    )
    r = await _finalizar(client, origem_fora, condicao="Novo", armazem=".ci")
    assert r.status_code == 422 and r.json()["detail"]["code"] == "codigo_invalido"
    assert _situacao(erp, "dg010.ci") == "deleted"


async def test_novo_da_mala_sem_tag_reabilita_o_proprio_produto(client, db, cena, erp, auth_as):
    await _pedido(db)
    row = await _lanc(db, "b030.18", quantidade=2)
    antes = _produtos_erp(erp)
    auth_as(cena.harry)

    p = (await client.get(f"{ROTA}/{row.id}/finalizar")).json()
    assert p["codigo"] == "b030.18"
    assert p["novo"]["reabilita"] is True and p["novo"]["escolha_unica"] is True
    assert [(a["armazem"], a["nome"], a["origem"], a["ativo"]) for a in p["novo"]["armazens"]] == [
        ("", None, True, False)
    ]
    assert p["novo"]["texto"] == "Reabilita o b030.18, que foi excluído, e dá entrada de 2 unidades"

    r = await _finalizar(client, row, condicao="Novo", armazem="")

    assert r.status_code == 200, r.text
    assert (r.json()["estoque_status"], r.json()["codigo"], r.json()["armazem"]) == (
        "ok",
        "b030.18",
        None,
    )
    assert r.json()["resumo"].endswith("b030.18 voltou Novo")
    # ATIVO (o restaurar sozinho deixa Inativo), só a peça: nenhum produto (nem kit) nasceu no ERP.
    assert _situacao(erp, "b030.18") == "active"
    assert _produtos_erp(erp) == antes
    assert cena.bling.entradas == [(108, 2, "E", "Manutenção finalizada · pedido 313500")]
    # O 2º pedido do mesmo código: só a entrada (já está ativo).
    outro = await _lanc(db, "b030.18", pedido="313600")
    p = (await client.get(f"{ROTA}/{outro.id}/finalizar")).json()
    assert p["novo"]["reabilita"] is False
    assert p["novo"]["texto"] == "Volta ao b030.18 · Entrada de 1 unidade"


async def test_novo_do_kit_vendido_entra_no_proprio_kit(client, db, cena, erp, auth_as):
    """O kit com o acessório sem tag (dg077.ci+a001) e o kit misturado (dg088.ci+a003.pi), ativos
    no Estoque: a janela liga o Novo com a origem marcada, sem código com tag, e a entrada é
    lançada no próprio kit vendido."""
    for peca in ("dg077.ci", "dg088.ci", "a001", "a003.pi"):
        _no_erp(erp, peca, "Peça Uranyx")
    kits = (
        ("dg077.ci+a001", ("dg077.ci", "a001"), 109, "313520", "dg077+a001", ".ci", "ci"),
        (
            "dg088.ci+a003.pi",
            ("dg088.ci", "a003.pi"),
            110,
            "313521",
            "dg088+a003",
            ".ci+.pi",
            "ci+pi",
        ),
    )
    for kit, pecas, pid, pedido, *_r in kits:
        erp.command(
            f"c-{kit}",
            "product.create",
            {
                "sku": kit,
                "name": "Kit Uranyx com capa",
                "kind": "kit",
                "components": [{"sku": p, "quantity": "1"} for p in pecas],
                "cost_price": "300",
            },
        )
        cena.bling.ids[kit] = pid
        db.add(
            Product(
                user_id=cena.harry.id,
                sku=kit,
                name="Kit Uranyx com capa",
                stock=0,
                min_stock=0,
                situacao="A",
                bling_product_id=pid,
                category="1",
                cost_price=50,
            )
        )
        await _pedido(db, pedido, pid)
    auth_as(cena.harry)

    for kit, _pecas, pid, pedido, numero, armazem, nome in kits:
        row = await _lanc(db, kit, pedido=pedido)
        p = (await client.get(f"{ROTA}/{row.id}/finalizar")).json()
        assert (p["codigo"], p["novo"]["ligado"], p["novo"]["escolha_unica"]) == (
            numero,
            True,
            True,
        )
        assert [
            (a["armazem"], a["nome"], a["origem"], a["ativo"]) for a in p["novo"]["armazens"]
        ] == [(armazem, nome, True, True)]
        assert p["novo"]["texto"] == f"Armazém {nome} · Entrada de 1 unidade, no armazém de origem"
        assert kit not in json.dumps(p)
        # A lista mostra, na mesma linha, o custo do Estoque (a lista e a janela batem).
        item = next(i for i in (await client.get(ROTA)).json()["itens"] if i["id"] == str(row.id))
        assert (item["codigo"], item["custo_dica"]) == (numero, "Custo do produto no Estoque")

        r = await _finalizar(client, row, condicao="Novo", armazem=armazem)

        assert r.status_code == 200, r.text
        assert (r.json()["codigo"], r.json()["armazem"], r.json()["estoque_status"]) == (
            numero,
            nome,
            "ok",
        )
        assert r.json()["resumo"].endswith(f"{numero} voltou Novo ao armazém {nome}")
        assert kit not in r.text
        row = await _linha(db, row)
        assert (row.manutencao_destino, row.estoque_destino_sku, row.estoque_mov_sku) == (
            "Novo",
            kit,
            kit,
        )
        assert cena.bling.entradas[-1] == (pid, 1, "E", f"Manutenção finalizada · pedido {pedido}")
    assert len(cena.bling.entradas) == 2


async def test_erro_da_entrada_sai_na_mensagem_com_o_codigo_sem_tag(
    client, db, cena, auth_as, monkeypatch
):
    """O erro da Devolução cita o registro em que a entrada foi lançada ("SKU dg010.pi não
    encontrado no Bling"): a mensagem da janela mostra o código sem a tag e o armazém à parte."""
    await _pedido(db)
    row = await _lanc(db, "dg010.pi")
    auth_as(cena.harry)

    async def _nenhum(*_a, **_k):
        return None

    monkeypatch.setattr(dsr, "_resolve_product_id", _nenhum)
    r = await _finalizar(client, row, condicao="Novo", armazem=".pi")

    assert r.status_code == 200, r.text
    assert r.json()["estoque_status"] == "falhou"
    assert r.json()["mensagem"] == (
        "Finalizado, mas a entrada no estoque não entrou: SKU dg010 (armazém pi) não encontrado "
        "no Bling. Use Tentar de novo na Devolução."
    )
    assert "dg010.pi" not in r.text
    # Na linha (a Devolução e o log), o erro como veio.
    assert (await _linha(db, row)).estoque_erro == "SKU dg010.pi não encontrado no Bling"


async def test_novo_com_o_erp_fora_nao_grava_nada(client, db, cena, auth_as, monkeypatch):
    row = await _lanc(db, "b030.18")
    auth_as(cena.harry)

    async def _fora(*_a, **_k):
        raise httpx.ConnectError("fora")

    monkeypatch.setattr(mf, "_ler_no_erp", _fora)
    r = await _finalizar(client, row, condicao="Novo", armazem="")

    assert r.status_code == 503 and r.json()["detail"]["code"] == "erp_fora_do_ar"
    row = await _linha(db, row)
    assert (row.manutencao_finalizada_em, row.manutencao_destino, row.devolver_estoque) == (
        None,
        None,
        False,
    )
    assert cena.bling.entradas == []


async def test_estoque_fora_nao_finaliza_nem_como_salvado(
    client, db, cena, erp, auth_as, monkeypatch
):
    """Sem a leitura do Estoque não se sabe se o Novo era possível: a prévia diz que não leu
    (a janela mostra o erro temporário) e o POST recusa as DUAS condições com 503, sem gravar."""
    await _pedido(db)
    row = await _lanc(db, "dg010.pi")
    z = await _lanc(db, "z0399", pedido="313800")
    antes = _produtos_erp(erp)
    auth_as(cena.harry)

    async def _sem_estoque(*_a, **_k):
        return None

    monkeypatch.setattr(pm, "ler_estoque", _sem_estoque)
    p = (await client.get(f"{ROTA}/{row.id}/finalizar")).json()
    assert (p["estoque_lido"], p["novo"]["ligado"], p["pode_finalizar"]) == (False, False, True)

    for lanc, corpo in (
        (row, {"condicao": "Novo", "armazem": ".pi"}),
        (row, {"condicao": "Salvado"}),
        (z, {"condicao": "Salvado"}),
    ):
        r = await _finalizar(client, lanc, **corpo)
        assert r.status_code == 503, (corpo, r.text)
        assert r.json()["detail"] == {
            "code": "estoque_fora",
            "message": "Não foi possível ler o Estoque agora: tente de novo em instantes.",
        }
        lanc = await _linha(db, lanc)
        assert (lanc.manutencao_finalizada_em, lanc.manutencao_destino, lanc.estoque_status) == (
            None,
            None,
            None,
        )
    assert cena.bling.criados == {} and cena.bling.entradas == []
    assert _produtos_erp(erp) == antes
    assert await dsr.proximo_codigo(db) == 400  # nenhum z reservado


async def test_estoque_obs_da_devolucao_e_a_observacao_lancada():
    """DevolutionOut.estoque_obs = devolution_stock_return._obs: o texto que a tela da Devolução
    manda procurar no extrato é o da entrada que foi ao Bling."""
    from app.schemas.devolutions import DevolutionOut

    agora = datetime.now(UTC)
    comum = {
        "id": uuid4(),
        "conta": "x",
        "reembolso": False,
        "devolver_estoque": False,
        "manutencao": False,
        "quantidade": 1,
        "created_at": agora,
    }
    linha = Devolution(**comum, pedido_bling="313500", updated_at=agora)
    assert DevolutionOut.model_validate(linha).estoque_obs == "Devolução pedido 313500"
    assert dsr._obs(linha) == "Devolução pedido 313500"
    linha.manutencao_finalizada_em = agora
    out = DevolutionOut.model_validate(linha)
    assert out.estoque_obs == dsr._obs(linha) == "Manutenção finalizada · pedido 313500"
    assert out.manutencao_finalizada_em == agora


# ================================================================ Salvado


async def test_salvado_cria_o_proximo_z_sem_kits_com_o_custo_da_coluna(client, db, cena, erp):
    await _pedido(db)
    row = await _lanc(db, "dg010.pi", custo_produto=90.0)
    antes = _produtos_erp(erp)
    _logar(client, cena.harry)

    r = await _finalizar(client, row, condicao="Salvado")

    assert r.status_code == 200, r.text
    hoje = mf.dia(datetime.now(UTC))
    corpo = r.json()
    assert (corpo["condicao"], corpo["codigo"], corpo["estoque_status"]) == (
        "Salvado",
        "z0400",
        "ok",
    )
    assert corpo["resumo"] == f"Resolvido em {mf._br(hoje)}. z0400 voltou Salvado (cadastro criado)"
    assert corpo["mensagem"] == "Finalizado: a situação do pedido passa para Resolvido."
    # O z: nome do original + SALVADO, o custo da coluna (o do Estoque, não o do lançamento),
    # sem tag, Condição Salvado; no ERP com 1 unidade.
    criado = cena.bling.criados["z0400"]
    assert (criado["nome"], criado["preco"]) == ("Uranyx dg010.pi SALVADO", 1720.0)
    assert list(cena.bling.criados) == ["z0400"]
    assert cena.bling.entradas == [(criado["id"], 1, "E", "Manutenção finalizada · pedido 313500")]
    assert _saldo_erp(erp, "z0400") == 1
    condicoes = (
        await db.scalars(
            select(ProdutoCadastro.nome)
            .join(ProdutoRegraCondicao, ProdutoRegraCondicao.condicao_id == ProdutoCadastro.id)
            .where(ProdutoRegraCondicao.sku_base == "z0400")
        )
    ).all()
    assert list(condicoes) == ["Salvado"]
    # NUNCA kits: no ERP nasceu só o z (nenhum código com "+").
    assert _produtos_erp(erp) == sorted([*antes, "z0400"])
    row = await _linha(db, row)
    assert (row.manutencao_destino, row.estoque_destino_sku, row.estoque_nova_tag) == (
        "Usado",
        "z0400",
        "-",
    )
    assert row.estoque_novo_campos == {"custo": 1720.0}
    item = next(i for i in (await client.get(ROTA)).json()["itens"] if i["id"] == str(row.id))
    assert item["finalizado_resumo"] == corpo["resumo"]

    # Salvado é um z novo a cada finalização: a próxima pega o z0401.
    outro = await _lanc(db, "dg010.sp", pedido="313700")
    r = await _finalizar(client, outro, condicao="Salvado")
    assert r.status_code == 200 and r.json()["codigo"] == "z0401"


async def test_salvado_de_um_z_volta_ao_proprio_z(client, db, cena, erp, auth_as):
    ativo = await _lanc(db, "z0399", pedido="313800")
    excluido = await _lanc(db, "z0398", pedido="313801")
    auth_as(cena.harry)

    r = await _finalizar(client, ativo, condicao="Salvado")

    assert r.status_code == 200, r.text
    assert (r.json()["codigo"], r.json()["estoque_status"]) == ("z0399", "ok")
    assert r.json()["resumo"].endswith("z0399 voltou Salvado")  # sem cadastro criado
    assert cena.bling.criados == {}  # nenhum código novo
    assert cena.bling.entradas == [(106, 1, "E", "Manutenção finalizada · pedido 313800")]
    assert _saldo_erp(erp, "z0399") == 1

    # O excluído reabilita (ATIVO) e dá entrada nele.
    p = (await client.get(f"{ROTA}/{excluido.id}/finalizar")).json()
    assert (p["salvado"]["acao"], p["salvado"]["codigo"]) == ("reabilitar", "z0398")
    assert p["salvado"]["texto"] == "Reabilita o z0398, que foi excluído, e dá entrada de 1 unidade"
    r = await _finalizar(client, excluido, condicao="Salvado")
    assert r.status_code == 200, r.text
    assert (r.json()["codigo"], r.json()["estoque_status"]) == ("z0398", "ok")
    assert _situacao(erp, "z0398") == "active"
    assert _saldo_erp(erp, "z0398") == 1
    assert cena.bling.criados == {}
    # O próximo z segue o mesmo (nenhum número gasto).
    assert await dsr.proximo_codigo(db) == 400


async def test_salvado_sem_cadastro_pergunta_os_campos_e_nao_grava_nada(client, db, cena, erp):
    await _pedido(db, "313900", 93)
    row = await _lanc(db, "z0391", pedido="313900", custo_produto=560.0, produtos="Uranyx Z velho")
    regras_antes = await db.scalar(select(func.count()).select_from(ProdutoRegra))
    _logar(client, cena.harry)

    r = await _finalizar(client, row, condicao="Salvado")

    assert r.status_code == 422, r.text
    detalhe = r.json()["detail"]
    assert detalhe["code"] == "faltam_campos"
    assert detalhe["message"] == "Falta preencher: Cor, Categoria, NCM, DUIMP padrão."
    assert [f["campo"] for f in detalhe["faltam"]] == ["cor", "categoria", "ncm", "duimp_padrao"]
    # Nada gravado: nem a linha, nem a reserva do código, nem o Bling, nem o ERP.
    row = await _linha(db, row)
    assert (row.manutencao_finalizada_em, row.manutencao_destino, row.estoque_status) == (
        None,
        None,
        None,
    )
    assert (row.estoque_novo_campos, row.devolver_estoque) == (None, False)
    assert await db.scalar(select(func.count()).select_from(ProdutoRegra)) == regras_antes
    assert cena.bling.criados == {} and cena.bling.entradas == []
    assert _situacao(erp, "z0391") is None

    # Resposta que não serve: 422 com o campo.
    r = await _finalizar(client, row, condicao="Salvado", campos={"ncm": "12"})
    assert r.status_code == 422 and r.json()["detail"]["campo"] == "ncm"

    campos = {
        "cor": str(cena.preto.id),
        "categoria": str(cena.categorias["Celular"].id),
        "ncm": "8517.13.00",
        "duimp_padrao": "DUIMP 26BR0000000002-0",
    }
    r = await _finalizar(client, row, condicao="Salvado", campos=campos)

    assert r.status_code == 200, r.text
    assert (r.json()["codigo"], r.json()["estoque_status"]) == ("z0391", "ok")
    hoje = mf._br(mf.dia(datetime.now(UTC)))
    assert r.json()["resumo"] == f"Resolvido em {hoje}. z0391 voltou Salvado (cadastro criado)"
    # O próprio código, com o nome e o custo do lançamento (560,00) e o centro pelo começo.
    assert cena.bling.criados["z0391"]["nome"] == "Uranyx Z velho SALVADO"
    assert cena.bling.criados["z0391"]["preco"] == 560.0
    regra = await db.get(ProdutoRegra, "z0391", populate_existing=True)
    assert (regra.cor_id, regra.centro_custo_id, regra.ncm) == (
        cena.preto.id,
        cena.centros["Celular"].id,
        "85171300",
    )
    assert _situacao(erp, "z0391") == "active" and _saldo_erp(erp, "z0391") == 1
    assert await dsr.proximo_codigo(db) == 400  # o próximo segue z0400


# ================================================================ a trava e a retomada


async def test_dois_posts_juntos_sao_uma_finalizacao_uma_entrada_e_um_z(
    client, db, cena, erp, auth_as
):
    await _pedido(db)
    row = await _lanc(db, "dg010.pi")
    auth_as(cena.harry)

    r1, r2 = await asyncio.gather(
        _finalizar(client, row, condicao="Salvado"),
        _finalizar(client, row, chave={"Idempotency-Key": "outra-aba-0002"}, condicao="Salvado"),
    )

    assert (r1.status_code, r2.status_code) == (200, 200), (r1.text, r2.text)
    assert list(cena.bling.criados) == ["z0400"]
    assert len(cena.bling.entradas) == 1
    assert _saldo_erp(erp, "z0400") == 1
    row = await _linha(db, row)
    assert (row.estoque_status, row.estoque_mov_sku) == ("ok", "z0400")
    # O outro clique, com a outra condição ao mesmo tempo: só um vale.
    outro = await _lanc(db, "dg010.sp", pedido="313700")
    r1, r2 = await asyncio.gather(
        _finalizar(client, outro, condicao="Novo", armazem=".sp"),
        _finalizar(client, outro, chave={"Idempotency-Key": "outra-aba-0003"}, condicao="Salvado"),
    )
    assert sorted((r1.status_code, r2.status_code)) == [200, 409]
    venceu = r1 if r1.status_code == 200 else r2
    assert len(cena.bling.entradas) == 2  # uma por lançamento
    outro = await _linha(db, outro)
    if venceu.json()["condicao"] == "Novo":
        assert (outro.manutencao_destino, list(cena.bling.criados)) == ("Novo", ["z0400"])
    else:
        assert (outro.manutencao_destino, list(cena.bling.criados)) == ("Usado", ["z0400", "z0401"])


async def test_queda_no_meio_retoma_sem_outra_entrada_nem_outro_z(client, db, cena, erp, auth_as):
    await _pedido(db)
    row = await _lanc(db, "dg010.pi")
    auth_as(cena.harry)
    cena.bling.cai_ao_criar = True

    # O processo cai depois do commit 1 e da reserva do z, antes de criá-lo no Bling.
    with pytest.raises(Queda):
        await mf.finalizar(db, row.id, cena.harry, condicao="Salvado", armazem=None, campos=None)
    await db.rollback()
    await db.refresh(cena.harry)  # o login da tela (auth_as) é este objeto
    row = await _linha(db, row)
    assert (row.estoque_status, row.estoque_destino_sku) == ("conferindo", "z0400")
    assert row.manutencao_finalizada_em is not None
    assert cena.bling.criados == {} and cena.bling.entradas == []

    # A tela manda de novo: o estado gravado, nada novo (nem z, nem entrada).
    r = await _finalizar(client, row, condicao="Salvado")
    assert r.status_code == 200, r.text
    assert (r.json()["estoque_status"], r.json()["finalizado"]) == ("conferindo", None)
    assert r.json()["mensagem"].startswith("Finalizado. A entrada no estoque está sendo conferida")
    assert cena.bling.criados == {} and cena.bling.entradas == []
    # A Devolução também espera (o PATCH que mexe no estoque recebe 409).
    r = await client.patch(f"/api/devolutions/{row.id}", json={"devolver_estoque": False})
    assert r.status_code == 409

    # O worker da Devolução: sem o movimento em 10 min, "sem confirmação".
    await dsr.conferir_entradas_pendentes(db, agora=datetime.now(UTC) + timedelta(minutes=11))
    row = await _linha(db, row)
    assert row.estoque_status == "sem_confirmacao"
    item = next(i for i in (await client.get(ROTA)).json()["itens"] if i["id"] == str(row.id))
    assert (item["finalizado"], item["pode_finalizar"]) == (None, False)
    obs = "Manutenção finalizada · pedido 313500"
    assert "não foi confirmada" in item["finalizado_resumo"]
    assert f'procure no extrato do Bling a entrada "{obs}"' in item["finalizado_resumo"]
    # A Devolução manda procurar no extrato ESTE texto (não "Devolução pedido 313500"): é a
    # observação com que a entrada foi ao Bling (o "Tentar de novo" e o "Já entrou" da tela).
    r = await client.get(f"/api/devolutions/{row.id}")
    assert r.status_code == 200, r.text
    assert (r.json()["estoque_obs"], r.json()["manutencao_finalizada_em"] is not None) == (
        obs,
        True,
    )

    # O Tentar de novo da Devolução (a pessoa conferiu o extrato): o MESMO z, uma entrada.
    r = await client.post(
        f"/api/devolutions/{row.id}/estoque/tentar-de-novo",
        json={"confirmo_conferi_no_bling": True},
    )
    assert r.status_code == 200, r.text
    row = await _linha(db, row)
    assert (row.estoque_status, row.estoque_mov_sku) == ("ok", "z0400")
    assert list(cena.bling.criados) == ["z0400"] and len(cena.bling.entradas) == 1
    assert cena.bling.entradas[0][3] == obs == r.json()["estoque_obs"]
    assert _saldo_erp(erp, "z0400") == 1
    assert await dsr.proximo_codigo(db) == 401


async def test_entrada_recusada_fica_falhou_e_a_finalizacao_nao_repete(
    client, db, cena, auth_as, monkeypatch
):
    await _pedido(db)
    row = await _lanc(db, "dg010.pi")
    auth_as(cena.harry)

    async def _recusa(pid, *, qty, operation, **_kw):
        resposta = httpx.Response(400, request=httpx.Request("POST", "http://bling/estoques"))
        raise httpx.HTTPStatusError("recusou", request=resposta.request, response=resposta)

    monkeypatch.setattr(cena.bling, "update_stock_by_id", _recusa)
    r = await _finalizar(client, row, condicao="Novo", armazem=".pi")

    assert r.status_code == 200, r.text
    assert (r.json()["estoque_status"], r.json()["finalizado"]) == ("falhou", None)
    assert "Use Tentar de novo na Devolução" in r.json()["mensagem"]
    # Resolvido e data só no fim: o pedido não vai para Resolvido com a peça fora do estoque.
    assert dsr.SITUACAO_RESOLVIDO not in [s for _b, s in cena.bling.situacoes]
    chamadas = []

    async def _conta(*a, **k):
        chamadas.append(a)
        return None

    monkeypatch.setattr(dsr, "return_product_to_bling_stock", _conta)
    r = await _finalizar(client, row, condicao="Novo", armazem=".pi")
    assert r.status_code == 200 and r.json()["estoque_status"] == "falhou"
    assert chamadas == []  # não repete a entrada


# ================================================================ a situação do pedido


async def test_pedido_com_outra_peca_pendente_nao_vai_para_resolvido(client, db, cena, auth_as):
    await _pedido(db)
    row = await _lanc(db, "dg010.pi")
    await _lanc(db, "a001.pi")  # outra peça ainda com o técnico
    await _pedido(db, "314000", 94)
    extraviado = await _lanc(db, "dg010.sp", pedido="314000")
    await _lanc(db, "a001.sp", pedido="314000", condicao_produto="Extraviado")
    auth_as(cena.harry)

    r = await _finalizar(client, row, condicao="Novo", armazem=".pi")

    assert r.status_code == 200, r.text
    assert r.json()["situacao"] == "Manutenção"
    assert r.json()["mensagem"] == (
        "Finalizado. A situação do pedido não passa para Resolvido: ainda pendente "
        "a001 (em Manutenção)."
    )
    assert cena.bling.situacoes == [(91, dsr.SITUACAO_MANUTENCAO)]
    # Com uma peça Extraviado (o 2000015342626297 da Prévia 130, item 2c): Resolvido, não
    # Extraviado/Problemas. O Extraviado não segura o Resolvido de um pedido finalizado aqui.
    r = await _finalizar(client, extraviado, condicao="Novo", armazem=".sp")
    assert r.status_code == 200, r.text
    assert r.json()["situacao"] == "Resolvido"
    assert r.json()["mensagem"] == "Finalizado: a situação do pedido passa para Resolvido."
    assert cena.bling.situacoes[-1] == (94, dsr.SITUACAO_RESOLVIDO)
    # O worker da Devolução, recalculando depois, não devolve o pedido para Extraviado.
    assert await dsr.apply_order_situacao(db, "314000") is not None
    assert cena.bling.situacoes[-1] == (94, dsr.SITUACAO_RESOLVIDO)


def _dev(condicao: str, **kw) -> Devolution:
    return Devolution(conta="x", condicao_produto=condicao, quantidade=1, **kw)


async def test_extraviado_so_deixa_de_segurar_com_a_finalizacao_da_manutencao():
    """A regra da Devolução segue (Extraviado na frente de tudo); só o pedido com um lançamento
    finalizado pela subaba Manutenção do Pedidos vai para Resolvido com a peça Extraviado."""
    agora = datetime.now(UTC)
    pela_devolucao = [_dev("Extraviado"), _dev("Manutenção", manutencao_destino="Novo")]
    assert dsr._order_situacao_target(pela_devolucao) == dsr.SITUACAO_EXTRAVIADO
    assert dsr._order_situacao_target([_dev("Extraviado"), _dev("Novo")]) == (
        dsr.SITUACAO_EXTRAVIADO
    )
    finalizada = [
        _dev("Extraviado"),
        _dev("Manutenção", manutencao_destino="Novo", manutencao_finalizada_em=agora),
    ]
    assert dsr._order_situacao_target(finalizada) == dsr.SITUACAO_RESOLVIDO
    # O resto da precedência não muda: Sucata (Perdimento) e outra peça com o técnico seguram.
    assert dsr._order_situacao_target([*finalizada, _dev("Sucata")]) == dsr.SITUACAO_PERDIMENTO
    assert dsr._order_situacao_target([*finalizada, _dev("Manutenção")]) == (
        dsr.SITUACAO_MANUTENCAO
    )


# ================================================================ quem pode


async def test_quem_so_consulta_recebe_403(client, db, cena, make_user, auth_as):
    db.add(BlingOrder(bling_id=31, numero="313401", item_codigo="dg090.pi", item_index=0))
    row = await _lanc(db, "dg010.pi", pedido="313401")
    pi = await make_user(role=UserRole.USER, permissions=VER)
    pi.stock_tags = ["pi"]
    await db.commit()
    auth_as(pi)

    r = await client.get(f"{ROTA}/{row.id}/finalizar")
    assert r.status_code == 403 and r.json()["detail"] == {"code": "erp_sem_acesso"}
    r = await _finalizar(client, row, condicao="Novo", armazem=".pi")
    assert r.status_code == 403
    assert (await _linha(db, row)).manutencao_finalizada_em is None
    # Lê a lista (a cerca), sem o botão de ninguém poder finalizar daqui.
    lista = (await client.get(ROTA)).json()
    assert lista["pode_editar"] is False


async def test_recusas_404_409(client, db, cena, auth_as):
    auth_as(cena.harry)
    r = await client.get(f"{ROTA}/{uuid4()}/finalizar")
    assert r.status_code == 404 and r.json()["detail"]["code"] == "lancamento_nao_encontrado"
    r = await _finalizar(client, SimpleNamespace(id=uuid4()), condicao="Novo")
    assert r.status_code == 404
    fora = await _lanc(db, "dg010.pi", condicao_produto="Novo")
    r = await _finalizar(client, fora, condicao="Novo", armazem=".pi")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "fora_da_manutencao"
    na_devolucao = await _lanc(db, "dg010.pi", manutencao_destino="Novo", devolver_estoque=True)
    r = await _finalizar(client, na_devolucao, condicao="Novo", armazem=".pi")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "ja_finalizado"
    conferindo = await _lanc(db, "dg010.pi", estoque_status="conferindo")
    r = await _finalizar(client, conferindo, condicao="Novo", armazem=".pi")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "estoque_conferindo"
    anterior = await _lanc(db, "dg010.pi", estoque_mov_bling_id=101, estoque_mov_sku="dg010.pi")
    r = await _finalizar(client, anterior, condicao="Novo", armazem=".pi")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "entrada_anterior"
    assert "(dg010)" in r.json()["detail"]["message"]  # o código sem a tag
    assert cena.bling.entradas == []


# ================================================================ o PATCH da Devolução


async def test_patch_da_devolucao_nao_troca_o_destino_da_linha_finalizada(
    client, db, cena, auth_as
):
    await _pedido(db)
    row = await _lanc(db, "dg010.pi")
    auth_as(cena.harry)
    assert (await _finalizar(client, row, condicao="Novo", armazem=".pi")).status_code == 200

    for corpo in (
        {"manutencao_destino": "Usado"},
        {"devolver_estoque": False},
        {"condicao_produto": "Novo"},
        {"estoque_destino_sku": "dg010.sp"},
    ):
        r = await client.patch(f"/api/devolutions/{row.id}", json=corpo)
        assert r.status_code == 409, (corpo, r.text)
        assert r.json()["detail"]["code"] == "manutencao_finalizada"
    # O que não mexe no estoque segue (e o mesmo valor do destino também).
    r = await client.patch(
        f"/api/devolutions/{row.id}", json={"observacao": "voltou ok", "manutencao_destino": "Novo"}
    )
    assert r.status_code == 200, r.text
    row = await _linha(db, row)
    assert (row.manutencao_destino, row.devolver_estoque, row.observacao) == (
        "Novo",
        True,
        "voltou ok",
    )
    assert len(cena.bling.entradas) == 1 and not any(
        op == "S" for *_x, op, _o in cena.bling.entradas
    )


# ================================================================ migration 0604

_VERSOES = Path(__file__).resolve().parent.parent / "alembic" / "versions"


def _carregar():
    spec = importlib.util.spec_from_file_location(
        "migration_0604", _VERSOES / "0604_devolutions_manutencao_finalizada.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _colunas(db, schema: str) -> list[tuple]:
    return [
        tuple(r)
        for r in (
            await db.execute(
                text(
                    "SELECT column_name, data_type, is_nullable, column_default"
                    " FROM information_schema.columns WHERE table_schema = :s"
                    " AND table_name = 'devolutions'"
                    " AND column_name LIKE 'manutencao_finalizada%' ORDER BY column_name"
                ),
                {"s": schema},
            )
        ).all()
    ]


async def _fks(db, schema: str) -> list[tuple]:
    return [
        tuple(r)
        for r in (
            await db.execute(
                text(
                    "SELECT c.conname, c.confdeltype::text FROM pg_constraint c"
                    " JOIN pg_namespace n ON n.oid = c.connamespace"
                    " WHERE n.nspname = :s AND c.contype = 'f'"
                    " AND c.conname = 'fk_devolutions_manutencao_finalizada_por_users'"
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


async def test_migration_0604_sobe_igual_ao_modelo_e_desce(db):
    mod = _carregar()
    assert (mod.revision, mod.down_revision) == (
        "0604_devolutions_manutencao_finalizada",
        "0603_composicao_texto_descricao",
    )
    modelo = Base.metadata.schema
    r = f"{modelo}_m0604"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{r}"'))
    await db.execute(text(f'CREATE TABLE "{r}".users (id uuid PRIMARY KEY)'))
    await db.execute(text(f'CREATE TABLE "{r}".devolutions (id int PRIMARY KEY, sku text)'))
    await db.execute(text(f"INSERT INTO \"{r}\".devolutions VALUES (1, 'dg010.pi')"))
    await db.commit()
    mod.SCHEMA = r
    try:
        await _passo(db, mod, "upgrade")
        esperado = [
            ("manutencao_finalizada_em", "timestamp with time zone", "YES", None),
            ("manutencao_finalizada_por", "uuid", "YES", None),
        ]
        assert await _colunas(db, r) == await _colunas(db, modelo) == esperado
        # ON DELETE SET NULL, com o nome que o modelo dá.
        assert (
            await _fks(db, r)
            == await _fks(db, modelo)
            == [("fk_devolutions_manutencao_finalizada_por_users", "n")]
        )
        # nada retroativo
        linha = (
            await db.execute(
                text(
                    "SELECT manutencao_finalizada_em, manutencao_finalizada_por"
                    f' FROM "{r}".devolutions'
                )
            )
        ).one()
        assert tuple(linha) == (None, None)
        await _passo(db, mod, "downgrade")
        assert await _colunas(db, r) == [] and await _fks(db, r) == []
        await _passo(db, mod, "upgrade")
        assert len(await _colunas(db, r)) == 2
    finally:
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
        await db.commit()
