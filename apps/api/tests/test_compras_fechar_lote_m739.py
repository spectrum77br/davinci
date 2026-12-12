"""M-739 (10/12/2026): Compras › Fechar lote — a Entrada só no Estoque do DaVinci, dividida entre
os armazéns escolhidos para cada produto.

De ponta a ponta: a rota do DaVinci fala com o Estoque DE VERDADE (o aplicativo do ERP num arquivo
de teste, na base já sem o armazém no código), sem rede. O caso real do AG001 (as Entradas feitas
à mão contam como lançadas), a divisão entre dois armazéns (com o armazém que o produto ainda não
tinha), as recusas que não gravam nada, a mala e o eletro no .cd, a parte que falha e o retentar,
o reabrir e fechar de novo, o lote fechado antes da mudança e a migration 0604.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
import json
import sqlite3
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.erp_local import migrar_sem_armazem, produto_novo
from app.erp_local.api import create_app
from app.erp_local.core import LocalERP
from app.models import (
    Base,
    ImportLote,
    ImportLoteDivisao,
    ImportLoteItem,
    ImportProduct,
    ImportResumo,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    UserRole,
)
from app.models.financeiro_contas import FinanceiroAgente
from app.models.produto_cadastro import CHAVE_TAG_ENVIO
from app.services import importacao_estoque
from app.services import importacao_fechar as svc

pytestmark = pytest.mark.asyncio

_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0604_import_lote_divisoes.py"

API = "/api/importacao"
TAGS = (".cd", ".ci", ".pi", ".sp")
HOJE = "2026-12-10"


def _estoque(caminho, monkeypatch):
    """O Estoque de teste, na forma nova: dg090, dg091 e dg092 só no .sp; a mala b057.24 e o
    eletro uaf001 sem armazém (o saldo deles é o do .cd)."""
    monkeypatch.setenv("ERP_ESTOQUE_PONTE", "0")
    monkeypatch.setenv("ERP_TRUST_PROXY", "1")  # como em produção: quem lança é quem fechou
    monkeypatch.setenv("ERP_ALLOWED_HOSTS", "erp")  # o nome por que o DaVinci chama o Estoque
    aplicativo = create_app(caminho)
    erp = LocalERP(caminho)
    for sku in ("dg090.sp", "dg091.sp", "dg092.sp"):
        erp.command(
            str(uuid4()), "product.create", {"sku": sku, "name": "Celular", "cost_price": "100"}
        )
    with erp.connection() as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS envio_tags (id INTEGER PRIMARY KEY CHECK(id=1),"
            " nomes TEXT NOT NULL, lida_em TEXT NOT NULL)"
        )
        db.execute(
            "INSERT OR REPLACE INTO envio_tags VALUES (1,?,'agora')", (json.dumps(list(TAGS)),)
        )
        db.execute("INSERT OR IGNORE INTO deposits VALUES ('geral','Geral')")
        for nome in ("Celular", "Mala", "Eletro"):
            db.execute(
                "INSERT OR IGNORE INTO own_categories VALUES (?,NULL,?,'active',1,'{}','x')",
                (nome.lower(), nome),
            )
        db.execute("BEGIN IMMEDIATE")
        migrar_sem_armazem.aplicar(db, migrar_sem_armazem.plano(db), "agora")
        db.commit()
    for sku, categoria in (("b057.24", "Mala"), ("uaf001", "Eletro")):
        erp.command(
            str(uuid4()),
            produto_novo.COMMAND,
            {"sku": sku, "kind": "simple", "name": sku, "cost_price": "10", "category": categoria},
        )
    return aplicativo, erp


def _linhas(caminho, sql, *args):
    with sqlite3.connect(caminho) as db:
        return [tuple(r) for r in db.execute(sql, args)]


class _Falha(httpx.AsyncBaseTransport):
    """O Estoque de verdade, menos a Entrada do código marcado: essa volta 500 (uma vez)."""

    def __init__(self, dentro):
        self.dentro, self.falhar = dentro, set()

    async def handle_async_request(self, request):
        if request.method == "POST" and request.url.path.endswith("/estoque/entradas"):
            sku = json.loads(request.content)["sku"]
            if sku in self.falhar:
                self.falhar.discard(sku)
                return httpx.Response(500, json={"message": "caiu"})
        return await self.dentro.handle_async_request(request)


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user, monkeypatch, tmp_path):
    caminho = tmp_path / "erp.sqlite3"
    aplicativo, erp = _estoque(caminho, monkeypatch)
    ponte = _Falha(httpx.ASGITransport(app=aplicativo))
    monkeypatch.setattr(svc, "_TRANSPORTE_ERP", ponte)

    async def _sem_vista(_session):
        return None

    monkeypatch.setattr(importacao_estoque, "vista_do_estoque", _sem_vista)
    admin = await make_user(role=UserRole.ADMIN)
    vendedor = await make_user(role=UserRole.USER)
    tipo = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    db.add(tipo)
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tipo.id, nome=t) for t in TAGS)
    # M-753: o Fechar pede o Fornecedor e o pagamento; aqui, a Planilha de frete (o lote tem
    # Frete %), que não muda nada além do lote (o pagamento tem os testes dele, M-753).
    fornecedor = FinanceiroAgente(papel="fornecedor", nome="king")
    db.add(fornecedor)
    await db.commit()

    async def lote(nome, categoria, itens, **kw):
        kw.setdefault("frete_pct", Decimal("0.18"))
        row = ImportLote(nome=nome, categoria=categoria, abertura=date(2026, 12, 1), **kw)
        db.add(row)
        await db.flush()
        ids = {}
        for sku, quantidade in itens:
            produto = ImportProduct(
                categoria=categoria, sku=sku, custo_bling=Decimal("0"), modelo_bling="Modelo " + sku
            )
            db.add(produto)
            await db.flush()
            item = ImportLoteItem(lote_id=row.id, product_id=produto.id, quantidade=quantidade)
            db.add(item)
            await db.flush()
            ids[sku] = str(item.id)
        await db.commit()
        return SimpleNamespace(id=str(row.id), itens=ids, fornecedor=str(fornecedor.id))

    def entradas():
        """As Entradas do Estoque: (produto, depósito, quantidade, observação, quem)."""
        if not _linhas(caminho, "SELECT 1 FROM sqlite_master WHERE name='movement_orders'"):
            return []  # nenhuma Entrada feita ainda: a tabela nasce na primeira
        return _linhas(
            caminho,
            "SELECT m.sku, m.depot, o.quantity, o.note, o.who FROM movement_orders o "
            "JOIN movements m ON m.id=o.movement_id WHERE o.source='entrada' ORDER BY m.id",
        )

    def a_mao(sku, quantidade, observacao):
        return erp.command(
            f"estoque:{uuid4()}",
            "stock.own.post",
            {"sku": sku, "type": "E", "quantity": quantidade, "note": observacao},
        )

    return SimpleNamespace(
        admin=admin,
        vendedor=vendedor,
        lote=lote,
        entradas=entradas,
        a_mao=a_mao,
        ponte=ponte,
        erp=lambda sql, *a: _linhas(caminho, sql, *a),
    )


def _parte(lote, sku, armazem, quantidade):
    return {"item_id": lote.itens[sku], "armazem": armazem, "quantidade": quantidade}


async def _fechar(client, lote, divisao, fechamento=HOJE):
    return await client.post(
        f"{API}/lotes/{lote.id}/fechar",
        json={
            "fechamento": fechamento,
            "divisao": divisao,
            "pagamento": {"fornecedor_id": lote.fornecedor, "destino": "frete"},
        },
    )


async def _divisao(db: AsyncSession, lote) -> list[tuple]:
    linhas = (
        await db.execute(
            select(ImportLoteDivisao)
            .where(ImportLoteDivisao.lote_id == lote.id)
            .order_by(ImportLoteDivisao.armazem, ImportLoteDivisao.quantidade)
            .execution_options(populate_existing=True)
        )
    ).scalars()
    return [(d.armazem, d.quantidade, d.situacao, d.entrada, d.erro) for d in linhas]


def _contagem(corpo) -> tuple[int, int, int, int]:
    return tuple(corpo[f"bling_stock_{k}"] for k in ("total", "sent", "skipped", "errors"))


async def test_ag001_as_entradas_feitas_a_mao_contam_e_nada_e_lancado_de_novo(
    client, auth_as, cena, db
):
    """O caso real: dg090.sp 60 e dg091.sp 80 já lançados à mão com "Lote AG001"; fechar com o
    .sp 60/80 lança 0 e conta 2. A linha do Resumo nasce como sempre."""
    lote = await cena.lote("AG001", "celular", [("dg090.sp", 60), ("dg091.sp", 80)])
    cena.a_mao("dg090.sp", 60, "Lote AG001")
    cena.a_mao("dg091.sp", 80, "Lote AG001 conferido")
    cena.a_mao("dg091.sp", 80, "Lote AG0011")  # outro lote: não conta
    antes = cena.entradas()
    auth_as(cena.admin)
    r = await _fechar(
        client, lote, [_parte(lote, "dg090.sp", ".sp", 60), _parte(lote, "dg091.sp", ".sp", 80)]
    )
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert (corpo["fechamento"], corpo["falhas"], _contagem(corpo)) == (HOJE, [], (2, 2, 0, 0))
    assert cena.entradas() == antes, "nenhuma Entrada nova"
    assert await _divisao(db, lote) == [
        (".sp", 60, "lancada", "E1", None),
        (".sp", 80, "lancada", "E2", None),
    ]
    resumo = (await db.execute(select(ImportResumo))).scalars().all()
    assert [(x.lote_nome, x.data, x.categoria) for x in resumo] == [
        ("AG001", date(2026, 12, 10), "celular")
    ]
    # A lista dos lotes conta igual (por produto e armazém).
    lista = (await client.get(f"{API}/lotes", params={"categoria": "celular"})).json()
    assert [_contagem(x) for x in lista] == [(2, 2, 0, 0)]


async def test_dividir_entre_dois_armazens_abre_o_que_o_produto_nao_tinha(
    client, auth_as, cena, db
):
    lote = await cena.lote("T1", "celular", [("dg092.sp", 60)])
    auth_as(cena.admin)
    r = await _fechar(
        client, lote, [_parte(lote, "dg092.sp", ".pi", 20), _parte(lote, "dg092.sp", ".sp", 40)]
    )
    assert r.status_code == 200, r.text
    assert (_contagem(r.json()), r.json()["falhas"]) == ((2, 2, 0, 0), [])
    quem = cena.admin.email
    assert cena.entradas() == [
        ("dg092", ".pi", "20", "Lote T1", quem),
        ("dg092", ".sp", "40", "Lote T1", quem),
    ]
    assert cena.erp("SELECT depot FROM produto_armazens WHERE sku='dg092' ORDER BY depot") == [
        (".pi",),
        (".sp",),
    ], "o .pi foi aberto na Entrada"
    assert cena.erp("SELECT sku FROM products WHERE sku LIKE 'dg092%'") == [("dg092",)]
    assert [x[:3] for x in await _divisao(db, lote)] == [
        (".pi", 20, "lancada"),
        (".sp", 40, "lancada"),
    ]
    # Fechar duas vezes: 400 na 2ª. Retentar: nada a lançar, nada em dobro.
    de_novo = await _fechar(client, lote, [_parte(lote, "dg092.sp", ".sp", 60)])
    assert (de_novo.status_code, de_novo.json()["detail"]["message"]) == (400, "Lote já fechado.")
    retentar = await client.post(f"{API}/lotes/{lote.id}/fechar/retentar")
    assert (retentar.status_code, _contagem(retentar.json())) == (200, (2, 2, 0, 0))
    assert len(cena.entradas()) == 2


async def test_um_problema_e_nada_gravado(client, auth_as, cena, db):
    lote = await cena.lote("T2", "celular", [("dg092.sp", 60), ("dg090.sp", 0)])
    outro = await cena.lote("T3", "celular", [("dg091.sp", 5)])
    p = lambda sku, armazem, q: _parte(lote, sku, armazem, q)  # noqa: E731
    casos = (
        ([p("dg092.sp", ".sp", 50)], "A soma do dg092 dá 50; o lote tem 60."),
        ([], "A soma do dg092 dá 0; o lote tem 60."),
        ([p("dg092.sp", ".us", 60)], "O armazém .us não existe."),
        ([p("dg092.sp", ".sp", 30), p("dg092.sp", ".sp", 30)], "O dg092 está duas vezes no .sp."),
        (
            [p("dg092.sp", ".sp", 60), _parte(outro, "dg091.sp", ".sp", 5)],
            "Item fora do lote.",
        ),
        ([p("dg092.sp", ".sp", -1)], "Quantidade inválida no dg092."),
        ([p("dg092.sp", ".sp", 59.5)], "Quantidade inválida no dg092."),
        ([p("dg092.sp", ".sp", "60")], "Quantidade inválida no dg092."),
        (
            [p("dg092.sp", ".sp", 60), p("dg090.sp", ".sp", 1)],
            "O dg090 não tem peças neste lote.",
        ),
    )
    auth_as(cena.vendedor)
    assert (await _fechar(client, lote, [p("dg092.sp", ".sp", 60)])).status_code == 403
    auth_as(cena.admin)
    for divisao, mensagem in casos:
        r = await _fechar(client, lote, divisao)
        assert (r.status_code, r.json()["detail"]["message"]) == (400, mensagem), divisao
    sem_data = await client.post(f"{API}/lotes/{lote.id}/fechar", json={"divisao": []})
    assert sem_data.json()["detail"]["message"] == "Informe a data do fechamento."
    # O PATCH só com a data não fecha mais: 400 e o lote fica aberto.
    patch = await client.patch(f"{API}/lotes/{lote.id}", json={"fechamento": HOJE})
    assert (patch.status_code, patch.json()["detail"]["message"]) == (
        400,
        "Feche o lote pela janela Fechar lote.",
    )
    aberto = await db.execute(select(ImportLote.fechamento).where(ImportLote.id == lote.id))
    assert aberto.scalar_one() is None
    assert await _divisao(db, lote) == []
    assert cena.entradas() == []
    assert (await db.execute(select(func.count()).select_from(ImportResumo))).scalar_one() == 0
    # Produto que o Estoque não tem: recusado antes de gravar, com o motivo dele.
    novo = await cena.lote("T4", "celular", [("dg777.sp", 3)])
    r = await _fechar(client, novo, [_parte(novo, "dg777.sp", ".sp", 3)])
    assert (r.status_code, r.json()["detail"]["message"]) == (
        400,
        "dg777 no .sp: Produto não encontrado: dg777.sp.",
    )
    # Lote sem peças fecha com a divisão vazia e não lança nada.
    vazio = await cena.lote("T5", "celular", [("dg091.sp", 0)])
    r = await _fechar(client, vazio, [])
    assert (r.status_code, r.json()["fechamento"], _contagem(r.json())) == (200, HOJE, (0,) * 4)
    assert cena.entradas() == []
    # Trocar a data de um lote já fechado e reabrir seguem pelo PATCH.
    troca = await client.patch(f"{API}/lotes/{vazio.id}", json={"fechamento": "2026-12-09"})
    assert (troca.status_code, troca.json()["fechamento"]) == (200, "2026-12-09")
    reabre = await client.patch(f"{API}/lotes/{vazio.id}", json={"fechamento": None})
    assert (reabre.status_code, reabre.json()["fechamento"]) == (200, None)


async def test_mala_e_eletro_entram_no_numero_sem_armazem_e_so_no_cd(client, auth_as, cena, db):
    mala = await cena.lote("ML1", "mala", [("b057.24", 5)])
    eletro = await cena.lote("EL1", "eletro", [("uaf001", 320)])
    auth_as(cena.admin)
    fora = await _fechar(client, mala, [_parte(mala, "b057.24", ".sp", 5)])
    assert (fora.status_code, fora.json()["detail"]["message"]) == (
        400,
        "b057.24 no .sp: Mala e eletro ficam no .cd.",
    )
    assert cena.entradas() == []
    r = await _fechar(client, mala, [_parte(mala, "b057.24", ".cd", 5)])
    assert (r.status_code, r.json()["falhas"], _contagem(r.json())) == (200, [], (1, 1, 0, 0))
    r = await _fechar(client, eletro, [_parte(eletro, "uaf001", ".cd", 320)])
    assert (r.status_code, _contagem(r.json())) == (200, (1, 1, 0, 0)), "Eletro também lança"
    assert [x[:4] for x in cena.entradas()] == [
        ("b057.24", "geral", "5", "Lote ML1"),
        ("uaf001", "geral", "320", "Lote EL1"),
    ]
    assert cena.erp("SELECT count(*) FROM produto_armazens WHERE sku IN ('b057.24','uaf001')") == [
        (0,)
    ], "nenhum armazém aberto para mala e eletro"
    # A Entrada da mala feita à mão (no número, sem armazém) conta no .cd.
    outra = await cena.lote("ML2", "mala", [("b057.24", 7)])
    cena.a_mao("b057.24", 7, "Lote ML2")
    r = await _fechar(client, outra, [_parte(outra, "b057.24", ".cd", 7)])
    assert (r.status_code, _contagem(r.json())) == (200, (1, 1, 0, 0))
    assert len(cena.entradas()) == 3


async def test_a_parte_que_falha_fica_com_o_motivo_e_o_retentar_lanca_so_ela(
    client, auth_as, cena, db
):
    lote = await cena.lote("T6", "celular", [("dg090.sp", 10), ("dg091.sp", 4)])
    cena.ponte.falhar.add("dg091.ci")
    auth_as(cena.admin)
    r = await _fechar(
        client,
        lote,
        [
            _parte(lote, "dg090.sp", ".sp", 10),
            _parte(lote, "dg091.sp", ".ci", 3),
            _parte(lote, "dg091.sp", ".sp", 1),
        ],
    )
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["fechamento"] == HOJE, "o lote fica fechado mesmo com uma parte com erro"
    assert _contagem(corpo) == (3, 2, 0, 1)
    assert corpo["falhas"] == [
        {"codigo": "dg091", "armazem": ".ci", "motivo": "O Estoque não respondeu. Tente de novo."}
    ]
    assert [x[:3] for x in cena.entradas()] == [("dg090", ".sp", "10"), ("dg091", ".sp", "1")]
    r = await client.post(f"{API}/lotes/{lote.id}/fechar/retentar")
    assert (r.status_code, _contagem(r.json()), r.json()["falhas"]) == (200, (3, 3, 0, 0), [])
    assert [x[:3] for x in cena.entradas()] == [
        ("dg090", ".sp", "10"),
        ("dg091", ".sp", "1"),
        ("dg091", ".ci", "3"),
    ]
    # De novo: nada a lançar, nada em dobro.
    await client.post(f"{API}/lotes/{lote.id}/fechar/retentar")
    assert len(cena.entradas()) == 3


async def test_reabrir_nao_desfaz_e_fechar_de_novo_so_com_a_mesma_divisao(
    client, auth_as, cena, db
):
    lote = await cena.lote("T7", "celular", [("dg092.sp", 60)])
    auth_as(cena.admin)
    assert (await _fechar(client, lote, [_parte(lote, "dg092.sp", ".sp", 60)])).status_code == 200
    assert (
        await client.patch(f"{API}/lotes/{lote.id}", json={"fechamento": None})
    ).status_code == 200
    assert len(cena.entradas()) == 1, "reabrir não desfaz a Entrada"
    previa = (await client.get(f"{API}/lotes/{lote.id}/fechar")).json()
    assert previa["lancadas"] == [
        {"item_id": lote.itens["dg092.sp"], "armazem": ".sp", "quantidade": 60}
    ]
    outra = await _fechar(client, lote, [_parte(lote, "dg092.sp", ".pi", 60)])
    assert (outra.status_code, outra.json()["detail"]["message"]) == (
        400,
        "Este lote já lançou 60 do dg092 no .sp; acerte pelo Estoque.",
    )
    igual = await _fechar(client, lote, [_parte(lote, "dg092.sp", ".sp", 60)])
    assert (igual.status_code, _contagem(igual.json())) == (200, (1, 1, 0, 0))
    assert len(cena.entradas()) == 1, "a parte lançada não é lançada de novo"


async def test_lote_fechado_antes_da_mudanca(client, auth_as, cena, db):
    """Sem divisão gravada o retentar recusa; reaberto, o item que o lançamento de antes já
    lançou não entra na janela nem é lançado de novo."""
    lote = await cena.lote(
        "ML0", "celular", [("dg090.sp", 8), ("dg091.sp", 2)], fechamento=date(2026, 11, 1)
    )
    auth_as(cena.admin)
    r = await client.post(f"{API}/lotes/{lote.id}/fechar/retentar")
    assert (r.status_code, r.json()["detail"]["message"]) == (
        400,
        "Lote fechado antes da mudança; lance pelo Estoque.",
    )
    item = await db.get(ImportLoteItem, lote.itens["dg090.sp"])
    item.bling_stock_status, item.bling_stock_pushed_at = "sent", datetime.now(UTC)
    await db.commit()
    await client.patch(f"{API}/lotes/{lote.id}", json={"fechamento": None})
    previa = (await client.get(f"{API}/lotes/{lote.id}/fechar")).json()
    assert [(i["codigo"], i["quantidade"]) for i in previa["itens"]] == [("dg091", 2)]
    assert previa["lancados_antes"] == 1
    r = await _fechar(client, lote, [_parte(lote, "dg091.sp", ".sp", 2)])
    assert (r.status_code, _contagem(r.json())) == (200, (1, 1, 0, 0))
    assert [x[:3] for x in cena.entradas()] == [("dg091", ".sp", "2")]


async def test_o_config_traz_os_armazens_e_a_previa_os_itens(client, auth_as, cena):
    lote = await cena.lote("T8", "celular", [("dg092.sp", 60), ("dg090.sp", 0)])
    auth_as(cena.vendedor)
    assert (await client.get(f"{API}/lotes/{lote.id}/fechar")).status_code == 403
    auth_as(cena.admin)
    config = (await client.get(f"{API}/config", params={"categoria": "celular"})).json()
    assert config["tags_envio"] == [".cd", ".ci", ".pi", ".sp"]
    previa = (await client.get(f"{API}/lotes/{lote.id}/fechar")).json()
    assert (previa["nome"], previa["categoria"], previa["armazens"]) == (
        "T8",
        "celular",
        [".cd", ".ci", ".pi", ".sp"],
    )
    assert previa["itens"] == [
        {
            "item_id": lote.itens["dg092.sp"],
            "descricao": "Modelo dg092.sp",
            "cor": "",
            "codigo": "dg092",
            "quantidade": 60,
        }
    ]
    assert (previa["lancadas"], previa["lancados_antes"]) == ([], 0)


async def test_o_lancamento_de_antes_nao_roda_mais():
    from app.services.import_lote_bling_stock import push_lote_stock_to_bling

    assert await push_lote_stock_to_bling(uuid4()) == {"ok": True, "desligado": True}


async def test_migration_0604_cria_e_apaga_so_a_tabela_da_divisao(db: AsyncSession):
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    (ponta,) = script.get_heads()
    assert "0604_import_lote_divisoes" in {
        r.revision for r in script.iterate_revisions(ponta, "base")
    }
    assert script.get_revision("0604_import_lote_divisoes").down_revision == (
        "0603_composicao_texto_descricao"
    )
    spec = importlib.util.spec_from_file_location("migration_0604", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0604"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    for tabela in ("import_lotes", "import_lote_items"):
        await db.execute(
            text(
                f'CREATE TABLE "{rascunho}".{tabela} (LIKE "{modelo}".{tabela} '
                "INCLUDING DEFAULTS INCLUDING INDEXES)"
            )
        )
    await db.commit()

    def _rodar(nome_do_passo):
        def _f(conn) -> None:
            with Operations.context(MigrationContext.configure(conn)):
                getattr(mod, nome_do_passo)()

        return _f

    async def _colunas(schema) -> list[tuple]:
        r = await db.execute(
            text(
                "SELECT column_name, data_type, is_nullable FROM information_schema.columns "
                "WHERE table_schema = :s AND table_name = 'import_lote_divisoes' "
                "ORDER BY column_name"
            ),
            {"s": schema},
        )
        return [tuple(x) for x in r.all()]

    mod.SCHEMA = rascunho
    try:
        await (await db.connection()).run_sync(_rodar("upgrade"))
        await db.commit()
        assert await _colunas(rascunho) == await _colunas(modelo), "igual ao modelo"
        assert len(await _colunas(rascunho)) == 11
        await (await db.connection()).run_sync(_rodar("downgrade"))
        await db.commit()
        assert await _colunas(rascunho) == []
        ficou = await db.execute(text(f'SELECT count(*) FROM "{rascunho}".import_lotes'))
        assert ficou.scalar_one() == 0
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()
