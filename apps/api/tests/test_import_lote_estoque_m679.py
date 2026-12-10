"""M-679 (Harry 09/12/2026): fechar o lote da Compras lança a Entrada no Estoque do DaVinci na Tag
do lote, em todo departamento; nada vai ao Bling; o lote ganha o campo Tag (migration 0599).

O Estoque é o de verdade (SQLite, atrás do portão como na produção); a fila é de mentira (o job
roda aqui, na mão). Só dados FALSOS.

- destino (pura): dg087.ci + .ci → dg087.ci; dg101.pi + .ci → cópia; uco001m1.110 + .cd → ele
  mesmo; código sem tag e sem Tag de envio → ele mesmo; a tag escrita ganha do cadastro; kit não;
- fechar: Tag .ci com dg087.ci 40 e dg101.pi 20 → 40 em dg087.ci, dg101.ci criado (Simples) com
  20, observação "Lote AG299", quem = quem fechou; contadores na tela; nada ao Bling;
- Eletro .cd: uco001m1.110 320 entra nele, sem cópia;
- Tag null: 400 tag_vazia, o lote não fecha, nada na fila;
- PATCH {tag}: fora da lista, lote fechado, troca depois de lançado; minúsculas; "" = null;
- sem dobro: fechar, reabrir e fechar; queda entre a Entrada e a marca; quantidade mudada depois
  (não lança a diferença); dois lançamentos juntos;
- 2ª Entrada falha: a 1ª fica, errors 1, o lote segue fechado;
- Estoque fora do ar: fica pendente; o retomar lança;
- migration 0599 sobe igual ao modelo e desce.
"""

# ruff: noqa: S608
from __future__ import annotations

import asyncio
import importlib.util
from datetime import date
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import select, text

from app.config import get_settings
from app.erp_local import estoque_proprio
from app.erp_local.api import create_app
from app.models import (
    Base,
    ImportLote,
    ImportLoteItem,
    ImportProduct,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    UserRole,
)
from app.models.produto_cadastro import CHAVE_TAG_ENVIO
from app.routers import importacao as rota
from app.services import import_lote_estoque as svc

pytestmark = pytest.mark.asyncio

API = "/api/importacao"
TAGS = (".cd", ".ci", ".dv", ".pi", ".ra", ".sp")
LISTA = sorted(TAGS, key=lambda t: (-len(t), t))


# ================================================================ destino (pura)


def _p(sku, categoria="Celular", *, kit=False, situacao="active"):
    return {"sku": sku, "categoria": categoria, "kit": kit, "situacao": situacao}


def test_destino_os_tres_exemplos_do_pedido():
    def destino(sku, tag, produtos, categoria="celular", gravadas=None):
        return svc.escolher_destino(
            sku, tag, tags=LISTA, gravadas=gravadas or {}, categoria=categoria, produtos=produtos
        )

    assert destino("dg087.ci", ".ci", [_p("dg087.ci")]) == ("lancar", "dg087.ci")
    # dg101 sem a coluna .ci: copiar (dg101.sp e dg101.pi são de outras colunas)
    assert destino("dg101.pi", ".ci", [_p("dg101.pi"), _p("dg101.sp")]) == ("copiar", None)
    # Eletro sem tag escrita: o .cd de mala/eletro; sem categoria no Estoque, a do item
    assert destino("uco001m1.110", ".cd", [_p("uco001m1.110", "Eletro")], "eletro") == (
        "lancar",
        "uco001m1.110",
    )
    assert destino("uco001m1.110", ".cd", [_p("uco001m1.110", None)], "eletro") == (
        "lancar",
        "uco001m1.110",
    )
    # código sem tag no fim e sem Tag de envio (celular): nele mesmo, sem cópia
    assert destino("b007.8", ".ci", [], "celular") == ("lancar", "b007.8")
    # a tag escrita ganha do cadastro; kit e outro número ficam fora; empate A–Z
    produtos = [
        _p("dg087"),
        _p("dg087.ci+dg088.ci", kit=True),
        _p("dg0870.ci"),
        _p("dg087.ci", situacao="inactive"),
    ]
    assert destino("dg087.pi", ".ci", produtos, gravadas={"dg087": ".ci"}) == (
        "lancar",
        "dg087.ci",
    )
    assert destino("dg087.pi", ".ci", [_p("dg087")], gravadas={"dg087": ".ci"}) == (
        "lancar",
        "dg087",
    )
    assert svc.candidatos("dg101.pi", ".ci", LISTA) == ["dg101", "dg101.ci", "dg101.pi"]
    assert svc.chave("0e3c", "DG087.CI ") == "compras:lote:0e3c:dg087.ci"
    assert svc.ator("Heisenberg Ó'Neil") == "Heisenberg ONeil"
    assert svc.ator(None) == "compras"


# ================================================================ cenário


@pytest.fixture
async def tags(db):
    tipo = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    db.add(tipo)
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tipo.id, nome=t) for t in TAGS)
    await db.commit()


@pytest.fixture
def erp(tmp_path, monkeypatch):
    monkeypatch.setenv("ERP_ALLOWED_HOSTS", urlsplit(get_settings().erp_interno_url).hostname or "")
    monkeypatch.setenv("ERP_TRUST_PROXY", "1")
    monkeypatch.setenv("ERP_ESTOQUE_PONTE", "0")
    app = create_app(tmp_path / "erp.sqlite3")
    monkeypatch.setattr(svc, "_TRANSPORTE_ERP", httpx.ASGITransport(app=app))
    base = app.state.erp
    base.command("seed", "demo.seed", {})  # o depósito de sempre
    for sku in ("dg087.ci", "dg101.pi", "dg101.sp", "uco001m1.110"):
        base.command(f"{sku}-p", "product.create", {"sku": sku, "name": "Produto " + sku})
    return base


class _Fila:
    def __init__(self):
        self.jobs: list[tuple] = []

    async def enqueue_job(self, nome, *args, **_kw):
        self.jobs.append((nome, *args))


@pytest.fixture
def fila(monkeypatch):
    f = _Fila()

    async def _pool():
        return f

    monkeypatch.setattr(rota, "get_arq_ui_pool", _pool)
    return f


@pytest.fixture
async def admin(db, make_user, auth_as):
    u = await make_user(role=UserRole.ADMIN)
    u.name = "Heisenberg"
    await db.commit()
    auth_as(u)
    return u


async def _lote(db, nome, categoria, itens, *, tag=None):
    lote = ImportLote(nome=nome, categoria=categoria, tag=tag, abertura=date(2026, 12, 1))
    db.add(lote)
    await db.flush()
    for sku, qtd in itens:
        prod = ImportProduct(categoria=categoria, sku=sku, custo_bling=Decimal("10"))
        db.add(prod)
        await db.flush()
        db.add(ImportLoteItem(lote_id=lote.id, product_id=prod.id, quantidade=qtd))
    await db.commit()
    await db.refresh(lote)
    return lote


async def _rodar_fila(fila):
    """Roda o que o fechamento pôs na fila, como o worker."""
    feitos = []
    while fila.jobs:
        nome, *args = fila.jobs.pop(0)
        assert nome == "lancar_lote_no_estoque_job"
        feitos.append(await svc.lancar_lote_no_estoque_job({}, *args))
    return feitos


def _saldo(erp, sku) -> int:
    with erp.connection() as conn:
        conn.execute("BEGIN")
        return int(estoque_proprio.balance(erp, conn, sku)[0])


def _entradas(erp) -> list[tuple]:
    with erp.connection() as conn:
        return [
            tuple(r)
            for r in conn.execute(
                "SELECT m.sku, o.quantity, o.note, o.who FROM movement_orders o "
                "JOIN movements m ON m.id = o.movement_id ORDER BY m.sku"
            )
        ]


def _produtos(erp) -> dict[str, str]:
    with erp.connection() as conn:
        return {r["sku"]: r["kind"] for r in conn.execute("SELECT sku, kind FROM products")}


async def _itens(db, lote_id) -> dict[str, tuple]:
    linhas = (
        await db.execute(
            select(ImportProduct.sku, ImportLoteItem)
            .join(ImportLoteItem, ImportLoteItem.product_id == ImportProduct.id)
            .where(ImportLoteItem.lote_id == lote_id)
            .execution_options(populate_existing=True)
        )
    ).all()
    return {
        sku: (i.bling_stock_status, i.bling_stock_error, i.bling_stock_pushed_at is not None)
        for sku, i in linhas
    }


# ================================================================ fechar


async def test_fechar_lanca_na_tag_do_lote_e_cria_a_coluna_vazia(
    client, db, tags, erp, fila, admin
):
    lote = await _lote(db, "AG299", "celular", [("dg087.ci", 40), ("dg101.pi", 20), ("dg099", 0)])
    lid = lote.id
    r = await client.patch(f"{API}/lotes/{lid}", json={"tag": ".CI "})
    assert r.status_code == 200, r.text
    assert r.json()["tag"] == ".ci"
    r = await client.patch(f"{API}/lotes/{lid}", json={"fechamento": "2026-12-09"})
    assert r.status_code == 200, r.text
    assert fila.jobs == [("lancar_lote_no_estoque_job", str(lid), "Heisenberg")]

    (resumo,) = await _rodar_fila(fila)
    assert resumo == {"ok": True, "total": 2, "sent": 2, "skipped": 0, "errors": 0, "pendentes": 0}
    assert _saldo(erp, "dg087.ci") == 40
    assert _saldo(erp, "dg101.ci") == 20
    assert _saldo(erp, "dg101.pi") == 0
    assert _produtos(erp)["dg101.ci"] == "simple"
    assert _entradas(erp) == [
        ("dg087.ci", "40", "Lote AG299", "Heisenberg"),
        ("dg101.ci", "20", "Lote AG299", "Heisenberg"),
    ]
    itens = await _itens(db, lid)
    assert itens["dg087.ci"] == ("sent", None, True)
    assert itens["dg101.pi"] == ("sent", None, True)
    assert itens["dg099"] == (None, None, False)  # quantidade 0: fora

    r = await client.get(f"{API}/lotes", params={"categoria": "celular"})
    (linha,) = [x for x in r.json() if x["nome"] == "AG299"]
    assert linha["tag"] == ".ci"
    assert (linha["bling_stock_total"], linha["bling_stock_sent"], linha["bling_stock_errors"]) == (
        2,
        2,
        0,
    )
    r = await client.get(f"{API}/lotes/resumo")
    assert [x["tag"] for x in r.json()["items"] if x["nome"] == "AG299"] == [".ci"]
    r = await client.get(f"{API}/config", params={"categoria": "celular"})
    assert r.json()["tags_envio"] == sorted(TAGS)
    r = await client.patch(f"{API}/config", params={"categoria": "celular"}, json={})
    assert r.json()["tags_envio"] == sorted(TAGS), "o PATCH também (a tela troca o config todo)"


async def test_eletro_cd_lanca_no_proprio_codigo_sem_copia(client, db, tags, erp, fila, admin):
    lote = await _lote(db, "EL05", "eletro", [("uco001m1.110", 320)], tag=".cd")
    lid = lote.id
    antes = _produtos(erp)
    r = await client.patch(f"{API}/lotes/{lid}", json={"fechamento": "2026-12-09"})
    assert r.status_code == 200, r.text
    (resumo,) = await _rodar_fila(fila)
    assert (resumo["sent"], resumo["errors"]) == (1, 0)
    assert _saldo(erp, "uco001m1.110") == 320
    assert _produtos(erp) == antes  # sem cópia
    r = await client.get(f"{API}/lotes", params={"categoria": "eletro"})
    (linha,) = r.json()
    assert (linha["bling_stock_total"], linha["bling_stock_sent"]) == (1, 1)


async def test_sem_tag_nao_fecha(client, db, tags, erp, fila, admin):
    lote = await _lote(db, "EL04", "eletro", [("uco001m1.110", 2)])
    lid = lote.id
    r = await client.patch(f"{API}/lotes/{lid}", json={"fechamento": "2026-12-09"})
    assert r.status_code == 400, r.text
    assert r.json()["detail"] == {
        "code": "tag_vazia",
        "message": "Escolha a Tag do lote antes de fechar.",
    }
    await db.refresh(lote)
    assert lote.fechamento is None
    assert fila.jobs == []
    # a Tag no mesmo PATCH do fechamento vale
    r = await client.patch(f"{API}/lotes/{lid}", json={"tag": ".cd", "fechamento": "2026-12-09"})
    assert r.status_code == 200, r.text
    assert len(fila.jobs) == 1


async def test_patch_da_tag_recusas(client, db, tags, erp, fila, admin):
    lote = await _lote(db, "AG300", "celular", [("dg087.ci", 1)])
    lid = lote.id
    url = f"{API}/lotes/{lid}"
    r = await client.patch(url, json={"tag": ".xx"})
    assert (r.status_code, r.json()["detail"]["code"]) == (400, "tag_invalida")
    r = await client.patch(url, json={"tag": ".sp"})
    assert r.json()["tag"] == ".sp"
    r = await client.patch(url, json={"tag": ""})
    assert r.json()["tag"] is None
    await client.patch(url, json={"tag": ".ci"})
    r = await client.patch(url, json={"fechamento": "2026-12-09"})
    assert r.status_code == 200, r.text
    # fechado: a mesma Tag passa (a tela manda o lote inteiro); outra, não
    r = await client.patch(url, json={"tag": ".ci"})
    assert r.status_code == 200, r.text
    r = await client.patch(url, json={"tag": ".pi"})
    assert (r.status_code, r.json()["detail"]["code"]) == (400, "lote_fechado")
    await _rodar_fila(fila)
    # reaberto, mas com item lançado: a Tag não muda
    r = await client.patch(url, json={"fechamento": None})
    assert r.status_code == 200, r.text
    r = await client.patch(url, json={"tag": ".pi"})
    assert (r.status_code, r.json()["detail"]["code"]) == (400, "tag_com_entrada")
    await db.refresh(lote)
    assert lote.tag == ".ci"


# ================================================================ sem dobro


async def test_fechar_reabrir_e_fechar_uma_entrada_so(client, db, tags, erp, fila, admin):
    lote = await _lote(db, "AG301", "celular", [("dg087.ci", 40)], tag=".ci")
    lid = lote.id
    url = f"{API}/lotes/{lid}"
    for _ in range(2):
        assert (await client.patch(url, json={"fechamento": "2026-12-09"})).status_code == 200
        await _rodar_fila(fila)
        assert (await client.patch(url, json={"fechamento": None})).status_code == 200
    assert (await client.patch(url, json={"fechamento": "2026-12-10"})).status_code == 200
    (resumo,) = await _rodar_fila(fila)
    assert (resumo["sent"], resumo["total"]) == (1, 1)
    assert _saldo(erp, "dg087.ci") == 40

    # queda entre a Entrada e a marca: o item volta sem marca; a mesma chave não lança de novo
    item = (
        await db.execute(select(ImportLoteItem).where(ImportLoteItem.lote_id == lid))
    ).scalar_one()
    item.bling_stock_status = None
    item.bling_stock_pushed_at = None
    await db.commit()
    assert await svc.retomar_pendentes() == ["AG301"]
    assert _saldo(erp, "dg087.ci") == 40
    assert (await _itens(db, lid))["dg087.ci"][0] == "sent"

    # quantidade mudada depois (e sem marca, como numa queda): não lança a diferença
    item = (
        await db.execute(select(ImportLoteItem).where(ImportLoteItem.lote_id == lid))
    ).scalar_one()
    item.quantidade = 50
    item.bling_stock_status = None
    item.bling_stock_pushed_at = None
    await db.commit()
    resumo = await svc.lancar_lote_no_estoque(lid, "Heisenberg")
    assert (resumo["sent"], resumo["errors"]) == (1, 0)
    assert _saldo(erp, "dg087.ci") == 40
    assert len(_entradas(erp)) == 1


async def test_dois_lancamentos_juntos_nao_dobram(db, tags, erp):
    lote = await _lote(db, "AG302", "celular", [("dg087.ci", 7), ("dg101.pi", 3)], tag=".ci")
    lid = lote.id
    lote.fechamento = date(2026, 12, 9)
    await db.commit()
    a, b = await asyncio.gather(
        svc.lancar_lote_no_estoque(lid, "Heisenberg"),
        svc.lancar_lote_no_estoque(lid, "Heisenberg"),
    )
    assert a["errors"] == b["errors"] == 0
    assert _saldo(erp, "dg087.ci") == 7
    assert _saldo(erp, "dg101.ci") == 3
    assert len(_entradas(erp)) == 2


# ================================================================ falhas


async def test_segunda_entrada_falha_e_a_primeira_fica(client, db, tags, erp, fila, admin):
    # zz999.pi não existe no Estoque: a cópia para .ci é recusada
    lote = await _lote(db, "AG303", "celular", [("dg087.ci", 40), ("zz999.pi", 5)], tag=".ci")
    lid = lote.id
    r = await client.patch(f"{API}/lotes/{lid}", json={"fechamento": "2026-12-09"})
    assert r.status_code == 200, r.text
    (resumo,) = await _rodar_fila(fila)
    assert resumo == {
        "ok": False,
        "total": 2,
        "sent": 1,
        "skipped": 0,
        "errors": 1,
        "pendentes": 0,
    }
    assert _saldo(erp, "dg087.ci") == 40
    itens = await _itens(db, lid)
    assert itens["dg087.ci"] == ("sent", None, True)
    status, erro, marcado = itens["zz999.pi"]
    assert (status, marcado) == ("error", False)
    assert erro.startswith("Cópia para .ci recusada: ")
    await db.refresh(lote)
    assert lote.fechamento is not None
    r = await client.get(f"{API}/lotes", params={"categoria": "celular"})
    (linha,) = r.json()
    assert (linha["bling_stock_sent"], linha["bling_stock_errors"]) == (1, 1)


async def test_estoque_fora_do_ar_fica_pendente_e_o_retomar_lanca(db, tags, erp, monkeypatch):
    lote = await _lote(db, "AG304", "celular", [("dg087.ci", 4)], tag=".ci")
    lid = lote.id
    lote.fechamento = date(2026, 12, 9)
    await db.commit()
    de_verdade = svc._TRANSPORTE_ERP

    def _caiu(request):
        raise httpx.ConnectError("fora", request=request)

    monkeypatch.setattr(svc, "_TRANSPORTE_ERP", httpx.MockTransport(_caiu))
    resumo = await svc.lancar_lote_no_estoque(lid, "Heisenberg")
    assert (resumo["pendentes"], resumo["sent"], resumo["errors"]) == (1, 0, 0)
    assert (await _itens(db, lid))["dg087.ci"] == (None, svc.AVISO_FORA, False)
    assert _saldo(erp, "dg087.ci") == 0

    monkeypatch.setattr(svc, "_TRANSPORTE_ERP", de_verdade)
    assert await svc.retomar_pendentes() == ["AG304"]
    assert _saldo(erp, "dg087.ci") == 4
    assert (await _itens(db, lid))["dg087.ci"] == ("sent", None, True)
    assert await svc.retomar_pendentes() == []
    # o retomar vai como "compras"
    assert _entradas(erp) == [("dg087.ci", "4", "Lote AG304", "compras")]


async def test_lote_sem_tag_ou_aberto_nao_lanca(db, tags, erp):
    aberto = await _lote(db, "AG305", "celular", [("dg087.ci", 4)], tag=".ci")
    antigo = await _lote(db, "AG306", "celular", [("dg087.ci", 4)])
    aberto_id, antigo_id = aberto.id, antigo.id
    antigo.fechamento = date(2026, 12, 9)
    await db.commit()
    assert (await svc.lancar_lote_no_estoque(aberto_id))["pulado"] == "aberto"
    assert (await svc.lancar_lote_no_estoque(antigo_id))["pulado"] == "sem_tag"
    assert await svc.retomar_pendentes() == []
    assert _saldo(erp, "dg087.ci") == 0


# ================================================================ migration 0599

_VERSOES = Path(__file__).resolve().parent.parent / "alembic" / "versions"


def _carregar():
    spec = importlib.util.spec_from_file_location(
        "migration_0599", _VERSOES / "0599_import_lotes_tag.py"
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
                    "SELECT column_name, data_type, is_nullable, column_default"
                    " FROM information_schema.columns WHERE table_schema = :s"
                    " AND table_name = 'import_lotes' AND column_name = 'tag'"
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


async def test_migration_0599_sobe_igual_ao_modelo_e_desce(db):
    mod = _carregar()
    assert (mod.revision, mod.down_revision) == (
        "0599_import_lotes_tag",
        "0598_store_info_restricao_centros",
    )
    modelo = Base.metadata.schema
    r = f"{modelo}_m0599"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{r}"'))
    await db.execute(text(f'CREATE TABLE "{r}".import_lotes (id int PRIMARY KEY, nome text)'))
    await db.execute(text(f"INSERT INTO \"{r}\".import_lotes VALUES (1, 'AG299')"))
    await db.commit()
    mod.SCHEMA = r
    try:
        await _passo(db, mod, "upgrade")
        assert await _coluna(db, r) == await _coluna(db, modelo) == [("tag", "text", "YES", None)]
        # nada retroativo: o lote que existe fica sem Tag
        assert (await db.execute(text(f'SELECT tag FROM "{r}".import_lotes'))).scalar_one() is None
        await _passo(db, mod, "downgrade")
        assert await _coluna(db, r) == []
        await _passo(db, mod, "upgrade")
        assert len(await _coluna(db, r)) == 1
    finally:
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
        await db.commit()
