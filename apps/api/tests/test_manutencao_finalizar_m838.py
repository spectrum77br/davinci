"""M-838 (13/12/2026, parte F de 8; troca o teste da M-695) — Pedidos › Manutenção › "Finalizar
manutenção": a prévia da janela (GET /api/pedidos-venda/manutencao/{id}/finalizar) e a finalização
(POST, com Idempotency-Key). Aqui, a condição SALVADO (M-863: a janela voltou a pedir a condição; o
Novo e a Sucata estão em test_manutencao_condicao_m863): um z NOVO (o próximo da sequência, também
quando a peça já é z), Salvado, com a Descrição da origem sem " SALVADO", Vendas Sim, a Tag de envio
= o armazém escolhido (obrigatório; celular nunca .cd; o .dv, desde 18/12/2026, sim no Salvado e na
Sucata: test_manutencao_dv_grupo_1812); o z e a entrada só no Estoque do
DaVinci (REGRA SEM TAG: nunca z.pi), com chaves de operação (repetir não duplica); a peça vira
Resolvido e o pedido recalcula pela pior peça (parte B, M-834); a mensagem com a situação real; o
Tentar de novo na janela quando o z ou a entrada não terminou; a aba de antes (sem condição) recebe
422; o robô antigo e o Tentar de novo da tela antiga não pegam a linha; a migration 0605 (M-695).

O ERP é o de verdade (SQLite temporário, atrás do portão como na produção). O Bling é de mentira e
NADA pode chegar nele (a prova de "só no DaVinci"). Só dados FALSOS.
"""

# ruff: noqa: S608
from __future__ import annotations

import asyncio
import importlib.util
import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import select, text

import app.redis_client as rc
from app.config import get_settings
from app.db import session_scope
from app.erp_local import lotes_abertos, product_details
from app.erp_local.api import create_app
from app.models import (
    Base,
    BlingOrder,
    CentroCusto,
    Devolution,
    Product,
    ProductCategory,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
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
from app.services.pricing import linhas_do_cadastro_leitura as leitura

pytestmark = pytest.mark.asyncio

ROTA = "/api/pedidos-venda/manutencao"
# M-1015 (17/12/2026): o Pedidos dos grupos e a linha Pedidos › Manutenção (o grupo Vendas depois da
# migração 0687): lê a lista, não finaliza.
VER = {
    "erp_pedidos": {"view": True, "edit": False, "delete": False},
    "pedidos_manutencao": {"view": True, "edit": True, "delete": True},
}
CHAVE = {"Idempotency-Key": "tela-m838-0001"}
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


async def _finalizar(client, row, chave=CHAVE, condicao="Salvado", **corpo):
    if condicao is not None:
        corpo["condicao"] = condicao
    return await client.post(f"{ROTA}/{row.id}/finalizar", json=corpo, headers=chave)


def _da_previa(p: dict, condicao: str = "Salvado") -> dict:
    """Uma das condições da janela (GET)."""
    return next(c for c in p["condicoes"] if c["condicao"] == condicao)


# ================================================================ M-838: a prévia


def _sem_bling(cena) -> None:
    """Nada foi ao Bling: nem produto, nem entrada, nem situação do pedido."""
    assert cena.bling.criados == {}
    assert cena.bling.entradas == []
    assert cena.bling.situacoes == []


async def _regra(db, sku: str) -> ProdutoRegra | None:
    return await db.scalar(
        select(ProdutoRegra)
        .where(ProdutoRegra.sku_base == sku)
        .execution_options(populate_existing=True)
    )


async def _tag_id(db, tag: str):
    return await db.scalar(
        select(ProdutoCadastro.id)
        .join(ProdutoCadastroTipo, ProdutoCadastroTipo.id == ProdutoCadastro.tipo_id)
        .where(ProdutoCadastroTipo.chave == CHAVE_TAG_ENVIO, ProdutoCadastro.nome == tag)
    )


class _EntradaFalha(httpx.AsyncBaseTransport):
    """O Estoque do DaVinci que recusa a Entrada enquanto `falhar` (o resto passa)."""

    def __init__(self, base):
        self.base, self.falhar, self.entradas = base, True, 0

    async def handle_async_request(self, request):
        if request.url.path.endswith("/estoque/entradas") and request.method == "POST":
            if self.falhar:
                return httpx.Response(503, json={"detail": "fora do ar"}, request=request)
            self.entradas += 1
        return await self.base.handle_async_request(request)


async def test_previa_do_salvado_o_proximo_z_e_os_armazens(client, db, cena, erp, auth_as):
    await _pedido(db)
    row = await _lanc(db, "dg010.pi")
    antes = _produtos_erp(erp)
    auth_as(cena.harry)

    r = await client.get(f"{ROTA}/{row.id}/finalizar")

    assert r.status_code == 200, r.text
    p = r.json()
    assert (p["codigo"], p["quantidade"], p["tentar_de_novo"], p["pode_finalizar"]) == (
        "dg010",
        1,
        False,
        True,
    )
    # O próximo z (z0399 é o maior), com a Descrição da origem SEM " SALVADO".
    z = _da_previa(p)
    assert z["codigo"] == "z0400"
    assert z["nome"] == "Uranyx F105 12.64 - Preto"
    assert z["texto"] == (
        "Cria o z0400 · Uranyx F105 12.64 - Preto · Salvado, Ativo, Vendas Sim, sem kits · "
        "Entrada de 1 unidade no armazém escolhido"
    )
    assert z["faltam"] == [] and z["erro"] is None
    # Celular: os armazéns ativos sem .cd (18/12/2026: o .dv vale no Salvado; no Novo, não); o
    # sugerido é o do código vendido.
    assert p["celular"] is True
    assert [a["armazem"] for a in z["armazens"]] == [".ci", ".dv", ".pi", ".ra", ".sp"]
    assert z["armazem"] == ".pi"
    # Só leitura: nada reservado nem criado; nenhum texto cita o Bling ou a Devolução.
    assert await _regra(db, "z0400") is None
    assert _produtos_erp(erp) == antes
    textos = {k: v for k, v in p.items() if k != "pedido_bling"}
    assert "bling" not in json.dumps(textos, ensure_ascii=False).lower()
    assert "devolu" not in json.dumps(p["condicoes"], ensure_ascii=False).lower()
    _sem_bling(cena)


# ================================================================ M-838: finalizar


async def test_finalizar_cria_o_z_novo_salvado_e_a_entrada_so_no_davinci(
    client, db, cena, erp, auth_as
):
    await _pedido(db)
    row = await _lanc(db, "dg010.pi", quantidade=1)
    auth_as(cena.harry)

    r = await _finalizar(client, row, armazem=".sp", campos={})

    assert r.status_code == 200, r.text
    j = r.json()
    hoje = mf._br(mf.dia(datetime.now(UTC)))
    assert (j["codigo"], j["estoque_status"], j["tentar_de_novo"]) == ("z0400", "ok", False)
    assert j["mensagem"] == "Finalizado: z0400 criado. O pedido passa para Resolvido."
    assert j["resumo"] == f"Resolvido em {hoje}. z0400 criado (Salvado) · entrada no armazém sp"
    # O z no Estoque: ativo, a Descrição sem SALVADO, a entrada da quantidade no z SEM tag.
    assert _situacao(erp, "z0400") == "active"
    assert _saldo_erp(erp, "z0400") == 1
    assert not any(s.startswith("z0400.") for s in _produtos_erp(erp)), "nunca z com tag"
    with erp.connection() as con:
        nome = con.execute("SELECT name FROM products WHERE sku='z0400'").fetchone()[0]
    assert nome == "Uranyx F105 12.64 - Preto"
    # O cadastro do z no DaVinci: a Tag de envio = o armazém escolhido, Vendas Sim, Salvado.
    regra = await _regra(db, "z0400")
    assert regra is not None
    assert regra.tag_envio_id == await _tag_id(db, ".sp")
    assert regra.vendas is True
    # A peça: finalizada aqui, Resolvido (parte B); a entrada feita; nada no Bling.
    row = await _linha(db, row)
    assert row.manutencao_finalizada_em is not None
    assert row.peca_situacao_id == 545902
    assert (row.estoque_status, row.estoque_mov_sku, row.estoque_destino_sku) == (
        "ok",
        "z0400",
        "z0400",
    )
    assert row.estoque_conferir_action == mf.MARCA_DAVINCI
    _sem_bling(cena)
    # Repetir (o 2º clique, outra aba): o mesmo estado, nenhuma entrada a mais.
    r = await _finalizar(client, row, chave={"Idempotency-Key": "outra-aba-0002"}, armazem=".sp")
    assert r.status_code == 200 and r.json()["codigo"] == "z0400"
    assert _saldo_erp(erp, "z0400") == 1
    # A lista: a data e o resumo; sem botão.
    item = next(i for i in (await client.get(ROTA)).json()["itens"] if i["id"] == str(row.id))
    assert (item["finalizado"], item["pode_finalizar"], item["tentar_de_novo"]) == (
        mf.dia(datetime.now(UTC)),
        False,
        False,
    )


async def test_reabilitar_no_erp_fica_para_a_parte_b(erp):
    """O Finalizar não reabilita mais, mas a parte B (M-834, o Resolvido num código sem tag
    inativo ou excluído) usa `mf.reabilitar_no_erp`: excluído e inativo voltam Ativo; ativo fica;
    o que não está no Estoque é recusado (409), nada gravado."""
    _no_erp(erp, "dg901", "Uranyx dg901", situacao="deleted")
    _no_erp(erp, "dg902", "Uranyx dg902", situacao="inactive")
    _no_erp(erp, "dg903", "Uranyx dg903")
    for sku in ("dg901", "dg902", "dg903"):
        await mf.reabilitar_no_erp(sku)
        assert _situacao(erp, sku) == "active", sku
    with pytest.raises(mf.RecusaError) as e:
        await mf.reabilitar_no_erp("dg999")
    assert (e.value.status, e.value.code) == (409, "reabilitar_recusado")
    assert _situacao(erp, "dg999") is None


async def test_peca_que_ja_e_z_cria_outro_z(client, db, cena, erp, auth_as):
    await _pedido(db)
    row = await _lanc(db, "z0399", quantidade=2)
    auth_as(cena.harry)

    p = (await client.get(f"{ROTA}/{row.id}/finalizar")).json()
    z = _da_previa(p)
    assert z["codigo"] == "z0400"
    assert z["nome"] == "Uranyx salvado", "sem o SALVADO do nome da origem"

    r = await _finalizar(client, row, armazem=".pi")

    assert r.status_code == 200, r.text
    assert r.json()["codigo"] == "z0400"
    assert (_saldo_erp(erp, "z0400"), _saldo_erp(erp, "z0399")) == (2, 0)
    _sem_bling(cena)


async def test_armazem_obrigatorio_celular_sem_cd_e_a_aba_de_antes(client, db, cena, erp, auth_as):
    await _pedido(db)
    row = await _lanc(db, "dg010.pi")
    antes = _produtos_erp(erp)
    auth_as(cena.harry)

    for corpo, status, code in (
        ({}, 422, "armazem_invalido"),
        ({"armazem": ".xx"}, 422, "armazem_invalido"),
        ({"armazem": ".cd"}, 422, "armazem_celular"),
        # 18/12/2026: o .dv do celular vale no Salvado (test_manutencao_dv_grupo_1812).
        ({"condicao": None, "armazem": ".pi"}, 422, "condicao_invalida"),
    ):
        r = await _finalizar(client, row, **corpo)
        assert (r.status_code, r.json()["detail"]["code"]) == (status, code), (corpo, r.text)
    # Nada gravado: nem o z reservado, nem a linha, nem o Estoque.
    assert await _regra(db, "z0400") is None
    row = await _linha(db, row)
    assert (row.manutencao_finalizada_em, row.estoque_status, row.peca_situacao_id) == (
        None,
        None,
        None,
    )
    assert _produtos_erp(erp) == antes
    _sem_bling(cena)


async def test_faltou_campo_do_z_pergunta_e_nao_grava_nada(client, db, cena, erp, auth_as):
    await _pedido(db)
    row = await _lanc(db, "dg020.pi")  # sem Cor no cadastro
    preto = cena.preto.id
    auth_as(cena.harry)

    p = (await client.get(f"{ROTA}/{row.id}/finalizar")).json()
    assert "cor" in [f["campo"] for f in _da_previa(p)["faltam"]]
    r = await _finalizar(client, row, armazem=".pi")
    assert r.status_code == 422 and r.json()["detail"]["code"] == "faltam_campos"
    assert "cor" in [f["campo"] for f in r.json()["detail"]["faltam"]]
    assert await _regra(db, "z0400") is None
    assert (await _linha(db, row)).manutencao_finalizada_em is None

    r = await _finalizar(client, row, armazem=".pi", campos={"cor": str(preto)})

    assert r.status_code == 200, r.text
    assert (await _regra(db, "z0400")).cor_id == preto
    assert _saldo_erp(erp, "z0400") == 1


async def test_situacao_real_do_pedido_na_mensagem(client, db, cena, erp, auth_as, monkeypatch):
    from app.services import devolucao_pecas

    async def _perdimento(session, devolution_id, *, usuario_id, usuario_nome):
        linha = await session.get(Devolution, devolution_id)
        linha.peca_situacao_id = 545902
        return {"situacao": {"id": 83956, "nome": "Perdimento"}, "pior_peca": "a004"}

    monkeypatch.setattr(devolucao_pecas, "finalizar_manutencao_da_peca", _perdimento)
    await _pedido(db)
    row = await _lanc(db, "dg010.pi")
    auth_as(cena.harry)

    r = await _finalizar(client, row, armazem=".pi")

    assert r.status_code == 200, r.text
    assert r.json()["mensagem"] == "Finalizado: z0400 criado. O pedido segue em Perdimento (a004)."
    assert r.json()["situacao"] == "Perdimento"
    _sem_bling(cena)


async def test_peca_nova_da_parte_b_entra_na_lista_e_finaliza(client, db, cena, erp, auth_as):
    """A peça lançada pela janela nova (parte B): situação 84677, sem condição. Entra na lista e
    finaliza igual; depois de finalizada, segue na lista com a data."""
    await _pedido(db)
    row = await _lanc(db, "dg010.pi", condicao_produto=None, peca_situacao_id=84677)
    auth_as(cena.harry)

    ids = [i["id"] for i in (await client.get(ROTA)).json()["itens"]]
    assert str(row.id) in ids

    r = await _finalizar(client, row, armazem=".ra")

    assert r.status_code == 200, r.text
    row = await _linha(db, row)
    assert (row.peca_situacao_id, row.estoque_status) == (545902, "ok")
    item = next(i for i in (await client.get(ROTA)).json()["itens"] if i["id"] == str(row.id))
    assert item["finalizado"] is not None
    _sem_bling(cena)


async def test_chamado_com_erro_no_finalizar_a_mensagem_traz_a_frase_da_c(
    client, db, cena, erp, auth_as, monkeypatch
):
    """Conferência no ar 14/12 (ponta-a-ponta #1): o gancho da C com erro no sistema (contrato
    §5) não desfaz o Finalizar (o z e a peça Resolvido ficam), e a mensagem traz a frase da C; a
    resposta leva o pedaço "chamado" (a tela mostra em vermelho)."""
    from app.services import chamados_cobranca as cc
    from app.services import devolucao_pecas as dp

    async def _gancho_com_erro(session, numero, *, pecas, motivo):
        return {"chamado_id": None, "texto": cc.FALHOU, "valor": 30.0, "acao": "erro"}

    monkeypatch.setattr(dp, "depois_de_gravar", _gancho_com_erro)
    await _pedido(db)
    row = await _lanc(db, "dg010.pi", condicao_produto=None, peca_situacao_id=84677)
    auth_as(cena.harry)

    r = await _finalizar(client, row, armazem=".ra")

    assert r.status_code == 200, r.text
    j = r.json()
    assert j["mensagem"].startswith("Finalizado: z") and j["mensagem"].endswith(cc.FALHOU)
    assert j["chamado"]["acao"] == "erro" and j["tentar_de_novo"] is False
    row = await _linha(db, row)
    assert (row.peca_situacao_id, row.estoque_status) == (545902, "ok")


async def test_finalizar_pega_a_trava_do_pedido_antes_da_linha(
    client, db, cena, erp, auth_as, monkeypatch
):
    """Conferência no ar 14/12: o Tentar de novo e o PATCH dos serviços na MESMA peça, ao mesmo
    tempo, não se travam (deadlock). Os dois pegam a trava do pedido antes da linha: o PATCH espera
    o Finalizar terminar e acha a peça já Resolvido (409 ja_finalizada, nada gravado)."""
    from decimal import Decimal

    from app.services import pedido_manutencao as pm

    async def _servicos(_s):
        return [pm.ServicoDoCadastro("Limpeza", None, Decimal("40"))]

    monkeypatch.setattr(pm, "servicos_do_cadastro", _servicos)
    falha = _EntradaFalha(devolucao_erp._TRANSPORTE_ERP)
    monkeypatch.setattr(devolucao_erp, "_TRANSPORTE_ERP", falha)
    await _pedido(db)
    row = await _lanc(db, "dg010.pi", condicao_produto=None, peca_situacao_id=84677)
    auth_as(cena.harry)
    assert (await _finalizar(client, row, armazem=".sp")).json()["tentar_de_novo"] is True
    falha.falhar = False
    # O Estoque devagar: o Tentar de novo segura a peça enquanto o PATCH chega.
    devagar = mf.criar_e_dar_entrada

    async def _entrada_devagar(*a, **k):
        await asyncio.sleep(0.5)
        return await devagar(*a, **k)

    monkeypatch.setattr(mf, "criar_e_dar_entrada", _entrada_devagar)

    async def _patch():
        await asyncio.sleep(0.1)
        return await client.patch(
            f"{ROTA}/{row.id}", json={"servicos": [{"nome": "Limpeza", "valor": 30}]}
        )

    fim, patch = await asyncio.gather(
        _finalizar(client, row, chave={"Idempotency-Key": "tela-m838-0003"}), _patch()
    )

    assert fim.status_code == 200, fim.text
    assert fim.json()["tentar_de_novo"] is False
    assert patch.status_code == 409 and patch.json()["detail"]["code"] == "ja_finalizada"
    row = await _linha(db, row)
    assert row.peca_situacao_id == 545902 and not row.peca_servicos


async def test_patch_durante_o_estoque_vale_no_chamado_do_finalizar(
    client, db, cena, erp, auth_as, monkeypatch
):
    """Revisão 14/12: no Finalizar da primeira vez, o PATCH dos serviços gravado enquanto o
    Estoque responde (depois do commit 1, a peça ainda em Manutenção) vale: o Finalizar pega a
    trava do pedido e lê a linha de novo; o chamado da C é refeito com os serviços NOVOS."""
    from decimal import Decimal

    from app.services import devolucao_pecas as dp
    from app.services import pedido_manutencao as pm

    async def _servicos(_s):
        return [pm.ServicoDoCadastro("Limpeza", None, Decimal("40"))]

    monkeypatch.setattr(pm, "servicos_do_cadastro", _servicos)
    vistos = []

    async def _gancho(session, numero, *, pecas, motivo):
        vistos.append([dict(x) for x in pecas[0].peca_servicos or []])

    monkeypatch.setattr(dp, "depois_de_gravar", _gancho)
    devagar = mf.criar_e_dar_entrada

    async def _entrada_devagar(*a, **k):
        await asyncio.sleep(0.5)
        return await devagar(*a, **k)

    monkeypatch.setattr(mf, "criar_e_dar_entrada", _entrada_devagar)
    await _pedido(db)
    row = await _lanc(
        db,
        "dg010.pi",
        condicao_produto=None,
        peca_situacao_id=84677,
        peca_servicos=[{"nome": "Limpeza", "valor": 30.0}],
    )
    auth_as(cena.harry)

    async def _patch():
        await asyncio.sleep(0.25)
        return await client.patch(
            f"{ROTA}/{row.id}", json={"servicos": [{"nome": "Limpeza", "valor": 35}]}
        )

    fim, patch = await asyncio.gather(_finalizar(client, row, armazem=".sp"), _patch())

    assert patch.status_code == 200, patch.text
    assert fim.status_code == 200 and fim.json()["tentar_de_novo"] is False, fim.text
    # O último gancho é o do Finalizar: com a Limpeza de 35 (a de 30 seria a linha velha).
    assert vistos[-1] == [{"nome": "Limpeza", "valor": 35.0}]
    row = await _linha(db, row)
    assert row.peca_situacao_id == 545902 and row.custo_manutencao == 35.0


# ================================================================ M-838: o Tentar de novo


async def test_entrada_que_falhou_fica_com_o_tentar_de_novo_e_refaz_sem_duplicar(
    client, db, cena, erp, auth_as, monkeypatch
):
    falha = _EntradaFalha(devolucao_erp._TRANSPORTE_ERP)
    monkeypatch.setattr(devolucao_erp, "_TRANSPORTE_ERP", falha)
    await _pedido(db)
    row = await _lanc(db, "dg010.pi")
    auth_as(cena.harry)

    r = await _finalizar(client, row, armazem=".sp")

    assert r.status_code == 200, r.text
    j = r.json()
    assert (j["tentar_de_novo"], j["estoque_status"], j["finalizado"]) == (True, "falhou", None)
    assert j["mensagem"].endswith("Use Tentar de novo no Finalizar.")
    assert "devolu" not in j["mensagem"].lower() and "bling" not in j["mensagem"].lower()
    row = await _linha(db, row)
    assert row.manutencao_finalizada_em is not None and row.peca_situacao_id is None
    assert row.estoque_conferir_action == mf.MARCA_DAVINCI
    assert _saldo_erp(erp, "z0400") == 0, "o z existe, a entrada não"
    # A lista oferece o botão; a prévia, o Tentar de novo com o MESMO z e armazém.
    item = next(i for i in (await client.get(ROTA)).json()["itens"] if i["id"] == str(row.id))
    assert (item["tentar_de_novo"], item["pode_finalizar"], item["finalizado"]) == (
        True,
        True,
        None,
    )
    p = (await client.get(f"{ROTA}/{row.id}/finalizar")).json()
    assert (p["tentar_de_novo"], p["condicao"], len(p["condicoes"])) == (True, "Salvado", 1)
    z = _da_previa(p)
    assert (z["codigo"], z["armazem"]) == ("z0400", ".sp")
    assert p["erro_entrada"]
    # Nem o Tentar de novo da tela antiga, nem o robô antigo pegam a linha.
    r = await client.post(f"/api/devolutions/{row.id}/estoque/tentar-de-novo", json={})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "manutencao_davinci"
    assert (await dsr.retentar_entradas_recusadas(db))["tentadas"] == 0

    falha.falhar = False
    r = await _finalizar(client, row, chave={"Idempotency-Key": "tela-m838-0002"})

    assert r.status_code == 200, r.text
    assert (r.json()["tentar_de_novo"], r.json()["estoque_status"]) == (False, "ok")
    assert r.json()["mensagem"] == "Finalizado: z0400 criado. O pedido passa para Resolvido."
    assert _saldo_erp(erp, "z0400") == 1
    assert [s for s in _produtos_erp(erp) if s.startswith("z04")] == ["z0400"]
    row = await _linha(db, row)
    assert (row.peca_situacao_id, row.estoque_status) == (545902, "ok")
    # Repetir de novo não lança outra entrada.
    await _finalizar(client, row, chave={"Idempotency-Key": "tela-m838-0003"})
    assert _saldo_erp(erp, "z0400") == 1
    _sem_bling(cena)


async def test_situacao_que_falhou_depois_da_entrada_refaz_so_o_resto(
    client, db, cena, erp, auth_as, monkeypatch
):
    from app.services import devolucao_pecas

    original = devolucao_pecas.finalizar_manutencao_da_peca

    async def _cai(*_a, **_k):
        raise RuntimeError("o chamado caiu")

    monkeypatch.setattr(devolucao_pecas, "finalizar_manutencao_da_peca", _cai)
    await _pedido(db)
    row = await _lanc(db, "dg010.pi")
    auth_as(cena.harry)

    r = await _finalizar(client, row, armazem=".pi")

    assert r.status_code == 200, r.text
    assert r.json()["tentar_de_novo"] is True
    row = await _linha(db, row)
    assert row.estoque_erro == mf.MSG_SITUACAO_FALHOU
    assert _saldo_erp(erp, "z0400") == 1

    monkeypatch.setattr(devolucao_pecas, "finalizar_manutencao_da_peca", original)
    r = await _finalizar(client, row, chave={"Idempotency-Key": "tela-m838-0002"})

    assert r.status_code == 200 and r.json()["estoque_status"] == "ok", r.text
    assert _saldo_erp(erp, "z0400") == 1, "a entrada não se repete"
    assert (await _linha(db, row)).peca_situacao_id == 545902


class _EntradaSemResposta(httpx.AsyncBaseTransport):
    """O Estoque que GRAVA a Entrada mas a resposta não chega (o tempo estourou) enquanto
    `cair`; o resto passa. Guarda o autor de cada Entrada."""

    def __init__(self, base):
        self.base, self.cair, self.autores = base, True, []

    async def handle_async_request(self, request):
        resposta = await self.base.handle_async_request(request)
        if request.url.path.endswith("/estoque/entradas") and request.method == "POST":
            self.autores.append(request.headers.get("X-ERP-Actor"))
            if self.cair:
                raise httpx.ReadTimeout("o tempo estourou", request=request)
        return resposta


async def test_tentar_de_novo_de_outra_pessoa_vai_com_o_autor_da_primeira_vez(
    client, db, cena, erp, auth_as, make_user, monkeypatch
):
    """Revisão da M-838: o Estoque confere a chave junto com o autor. A Entrada que entrou mas
    não respondeu, repetida por OUTRA pessoa, vai com o autor de quem finalizou: o Estoque
    reconhece a mesma operação (não recusa nem lança 2 vezes) e a peça termina."""
    bruno = await make_user(role=UserRole.ADMIN, email=f"bruno-{uuid4().hex[:6]}@davinci-test.com")
    monkeypatch.setattr(
        erp_acesso, "usuarios_liberados", lambda: frozenset({cena.harry.email, bruno.email})
    )
    cai = _EntradaSemResposta(devolucao_erp._TRANSPORTE_ERP)
    monkeypatch.setattr(devolucao_erp, "_TRANSPORTE_ERP", cai)
    await _pedido(db)
    row = await _lanc(db, "dg010.pi")
    auth_as(cena.harry)

    r = await _finalizar(client, row, armazem=".sp")

    assert r.status_code == 200 and r.json()["tentar_de_novo"] is True, r.text
    assert _saldo_erp(erp, "z0400") == 1, "a Entrada entrou; só a resposta não chegou"
    cai.cair = False
    auth_as(bruno)
    r = await _finalizar(client, row, chave={"Idempotency-Key": "tela-m838-0002"})

    assert r.status_code == 200, r.text
    assert (r.json()["tentar_de_novo"], r.json()["estoque_status"]) == (False, "ok"), r.text
    assert _saldo_erp(erp, "z0400") == 1, "a mesma operação: nada lançado 2 vezes"
    assert cai.autores == [cena.harry.email, cena.harry.email]
    assert (await _linha(db, row)).peca_situacao_id == 545902


async def test_lixeira_nao_exclui_a_peca_finalizada_na_manutencao(client, db, cena, erp, auth_as):
    """Revisão da M-838: a peça finalizada virou um z com entrada no Estoque do DaVinci (sem
    Bling, nada a estornar por lá). Excluir o lançamento deixaria o z à venda sem dono: a lixeira
    recusa com o porquê e a linha fica."""
    from app.services.devolution_delete import FinalizadaNaManutencaoError, excluir_lancamento

    await _pedido(db)
    row = await _lanc(db, "dg010.pi")
    row_id = row.id
    auth_as(cena.harry)
    assert (await _finalizar(client, row, armazem=".sp")).status_code == 200

    r = await client.delete(f"/api/devolutions/{row_id}")

    assert r.status_code == 409, r.text
    # Com a parte B (M-834) no ar, a rota recusa antes, pela peça adotada ("Lançada em Pedidos ›
    # Pedidos", 409 lancada_em_pedidos); sem ela, pela recusa daqui. As duas deixam a linha.
    codigo = r.json()["detail"]["code"]
    assert codigo in {"finalizada_na_manutencao", "lancada_em_pedidos"}, r.text
    if codigo == "finalizada_na_manutencao":
        assert "z0400" in r.json()["detail"]["message"]
    with pytest.raises(FinalizadaNaManutencaoError):
        await excluir_lancamento(db, await _linha(db, row))
    await db.rollback()
    assert await db.get(Devolution, row_id) is not None
    assert _saldo_erp(erp, "z0400") == 1


async def test_outra_manutencao_antiga_do_pedido_continua_segurando(client, db, cena, erp, auth_as):
    """Revisão da M-838: duas linhas antigas do mesmo pedido em Manutenção; finalizar a 1ª não
    põe o pedido em Resolvido (a outra ainda está com o técnico, como na M-695): ela entra
    também como peça em Manutenção."""
    await _pedido(db)
    row = await _lanc(db, "dg010.pi")
    outra = await _lanc(db, "dg011.pi")
    novo = await _lanc(db, "dg012.pi", condicao_produto="Novo")
    auth_as(cena.harry)

    r = await _finalizar(client, row, armazem=".sp")

    assert r.status_code == 200, r.text
    assert r.json()["situacao"] == "Manutenção", r.json()["mensagem"]
    assert (await _linha(db, row)).peca_situacao_id == 545902
    assert (await _linha(db, outra)).peca_situacao_id == 84677
    assert (await _linha(db, novo)).peca_situacao_id is None


async def test_outra_aba_com_outro_armazem_avisa_o_da_primeira_vez(client, db, cena, erp, auth_as):
    await _pedido(db)
    row = await _lanc(db, "dg010.pi")
    auth_as(cena.harry)
    assert (await _finalizar(client, row, armazem=".sp")).status_code == 200

    r = await _finalizar(client, row, chave={"Idempotency-Key": "tela-m838-0009"}, armazem=".pi")

    assert r.status_code == 200, r.text
    assert r.json()["mensagem"].endswith("O armazém ficou o da primeira vez: sp."), r.json()
    assert _saldo_erp(erp, "z0400") == 1


async def test_dois_posts_juntos_sao_um_z_e_uma_entrada(client, db, cena, erp, auth_as):
    await _pedido(db)
    row = await _lanc(db, "dg010.pi")
    auth_as(cena.harry)

    r1, r2 = await asyncio.gather(
        _finalizar(client, row, armazem=".pi"),
        _finalizar(client, row, chave={"Idempotency-Key": "outra-aba-0002"}, armazem=".sp"),
    )

    assert {r1.status_code, r2.status_code} <= {200, 409}, (r1.text, r2.text)
    assert 200 in (r1.status_code, r2.status_code)
    assert [s for s in _produtos_erp(erp) if s.startswith("z04")] == ["z0400"]
    assert _saldo_erp(erp, "z0400") == 1
    row = await _linha(db, row)
    assert (row.estoque_status, row.estoque_mov_sku) == ("ok", "z0400")
    _sem_bling(cena)


# ================================================================ o que segue da M-695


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
    # 18/12/2026: quem tem a caixinha Editar da linha Manutenção finaliza (o VER daqui tem):
    # test_manutencao_dv_grupo_1812. Só consulta = a linha com Ver, sem Editar.
    db.add(BlingOrder(bling_id=31, numero="313401", item_codigo="dg090.pi", item_index=0))
    row = await _lanc(db, "dg010.pi", pedido="313401")
    so_ver = {**VER, "pedidos_manutencao": {"view": True, "edit": False, "delete": False}}
    pi = await make_user(role=UserRole.USER, permissions=so_ver)
    pi.stock_tags = ["pi"]
    await db.commit()
    auth_as(pi)

    r = await client.get(f"{ROTA}/{row.id}/finalizar")
    assert r.status_code == 403 and r.json()["detail"] == {"code": "erp_sem_acesso"}
    r = await _finalizar(client, row, armazem=".pi")
    assert r.status_code == 403
    assert (await _linha(db, row)).manutencao_finalizada_em is None
    lista = (await client.get(ROTA)).json()
    assert lista["pode_editar"] is False


async def test_recusas_404_409(client, db, cena, auth_as):
    auth_as(cena.harry)
    r = await client.get(f"{ROTA}/{uuid4()}/finalizar")
    assert r.status_code == 404 and r.json()["detail"]["code"] == "lancamento_nao_encontrado"
    r = await _finalizar(client, SimpleNamespace(id=uuid4()), armazem=".pi")
    assert r.status_code == 404
    fora = await _lanc(db, "dg010.pi", condicao_produto="Novo")
    r = await _finalizar(client, fora, armazem=".pi")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "fora_da_manutencao"
    na_devolucao = await _lanc(db, "dg010.pi", manutencao_destino="Novo", devolver_estoque=True)
    r = await _finalizar(client, na_devolucao, armazem=".pi")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "ja_finalizado"
    conferindo = await _lanc(db, "dg010.pi", estoque_status="conferindo")
    r = await _finalizar(client, conferindo, armazem=".pi")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "estoque_conferindo"
    _sem_bling(cena)


# ================================================================ o PATCH da Devolução


async def test_patch_da_devolucao_nao_troca_o_destino_da_linha_finalizada(
    client, db, cena, erp, auth_as
):
    await _pedido(db)
    row = await _lanc(db, "dg010.pi")
    auth_as(cena.harry)
    assert (await _finalizar(client, row, armazem=".pi")).status_code == 200

    for corpo in (
        {"manutencao_destino": "Novo"},
        {"devolver_estoque": False},
        {"condicao_produto": "Novo"},
        {"estoque_destino_sku": "dg010.sp"},
    ):
        r = await client.patch(f"/api/devolutions/{row.id}", json=corpo)
        assert r.status_code == 409, (corpo, r.text)
    assert _saldo_erp(erp, "z0400") == 1
    _sem_bling(cena)


# ================================================================ migration 0605

_VERSOES = Path(__file__).resolve().parent.parent / "alembic" / "versions"


def _carregar():
    spec = importlib.util.spec_from_file_location(
        "migration_0605", _VERSOES / "0605_devolutions_manutencao_finalizada.py"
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


async def test_migration_0605_sobe_igual_ao_modelo_e_desce(db):
    mod = _carregar()
    assert (mod.revision, mod.down_revision) == (
        "0605_devolutions_manutencao_finalizada",
        "0604_import_lote_divisoes",
    )
    modelo = Base.metadata.schema
    r = f"{modelo}_m0605"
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
