"""17/12/2026: a Movimentação mostra o código que só existe no ERP.

Na produção, a pessoa do PI (tag só "pi") abriu Operação › Estoque › Movimentação e não achou
dg053.pi, dg054.pi e dg087.pi: três devoluções deram Entrada no armazém .pi de celulares que nunca
tinham existido no PI. O ERP abriu o armazém e tem 1 de cada (Estoque › Produtos mostra), mas a
lista da Movimentação saía só da cópia do Bling (davinci.products), que não tem esses códigos.

Agora a lista, o ✓ (`na_lista`) e o detalhe (Entradas/Saídas) também aceitam o código ativo na
estoque-consulta do ERP, simples, dentro das tags da pessoa, fora das exclusões de sempre e sem
nenhuma linha na cópia. Os códigos da cópia não mudam; ERP fora nessa leitura = como antes.

Os códigos são fictícios (nenhum dado de cliente). O ERP é o de verdade (erp_local.api.create_app
numa base SQLite temporária), ligado por httpx.ASGITransport no lugar da rede interna.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import pytest
from sqlalchemy import select

from app.erp_local import bling_mirror
from app.erp_local.api import create_app
from app.models import Product, ProdutoCadastro, ProdutoCadastroTipo, StockCheck, UserRole
from app.models.produto_cadastro import CHAVE_TAG_ENVIO
from app.services import estoque_movimentacao as svc

BRT = ZoneInfo("America/Sao_Paulo")
EDITA = {"controle_estoque": {"view": True, "edit": True, "delete": False}}
ROTA_CONSULTA = "/api/erp-local/estoque-consulta"
VENDA_DIA = "2026-12-01"  # o dia das vendas da Conferência (fora da tolerância da M-381)


def _host_do_erp() -> str:
    from urllib.parse import urlsplit

    from app.config import get_settings

    return urlsplit(get_settings().erp_interno_url).hostname or ""


def _hoje() -> str:
    return datetime.now(BRT).date().isoformat()


def _ontem() -> str:
    return (datetime.now(BRT).date() - timedelta(days=1)).isoformat()


@pytest.fixture
def erp(tmp_path, monkeypatch):
    """O ERP de verdade, atrás do portão como na produção, com os casos de 17/12:
    * a001.pi: também na cópia (a linha da cópia não muda: o saldo continua o dela);
    * dg053.pi e dg054.pi: só no ERP, ativos, com a Entrada da devolução (1 de cada);
    * dg053.ci: só no ERP, de outra tag;
    * dg073.pi: o armazém excluído no ERP (fora da estoque-consulta), com uma Entrada (a lista
      de somas do ERP o chama de Ativo);
    * dg012.pi: ativo no ERP, mas a cópia o tem inativo (com outra grafia e espaço no fim);
    * semsaldo.pi: só no ERP, com o saldo desconhecido;
    * kitx.pi (kit), frete.pi (serviço), 7 e n9 (as exclusões de sempre): fora."""
    monkeypatch.setenv("ERP_ALLOWED_HOSTS", _host_do_erp())
    monkeypatch.setenv("ERP_TRUST_PROXY", "1")
    app = create_app(tmp_path / "erp.sqlite3")
    base = app.state.erp
    base.command("geral", "depot.create", {"id": "geral", "name": "Geral"})
    for sku, tipo in (
        ("a001.pi", "simple"),
        ("dg053.pi", "simple"),
        ("dg054.pi", "simple"),
        ("dg053.ci", "simple"),
        ("dg073.pi", "simple"),
        ("dg012.pi", "simple"),
        ("semsaldo.pi", "simple"),
        ("frete.pi", "service"),
        ("7", "simple"),
        ("n9", "simple"),
    ):
        base.command(
            "criar-" + sku, "product.create", {"sku": sku, "name": "P " + sku, "kind": tipo}
        )
    base.command(
        "criar-kitx.pi",
        "product.create",
        {
            "sku": "kitx.pi",
            "name": "Kit",
            "kind": "kit",
            "components": [{"sku": "a001.pi", "quantity": "1"}],
        },
    )
    for sku, qtd in (
        ("a001.pi", 2),
        ("dg053.pi", 1),
        ("dg054.pi", 1),
        ("dg053.ci", 1),
        ("dg073.pi", 1),
        ("dg012.pi", 1),
        ("7", 1),
        ("n9", 1),
    ):
        base.command(
            f"entrada-{sku}",
            "stock.post",
            {
                "sku": sku,
                "depot": "geral",
                "type": "E",
                "quantity": str(qtd),
                "reason": "devolução",
            },
        )
    with base.connection() as db:
        db.execute(
            "INSERT INTO product_details VALUES ('dg073.pi',1,?,'x')",
            (json.dumps({"status": "deleted"}),),
        )
        db.execute(
            "INSERT INTO catalog_origin VALUES ('semsaldo.pi',?)",
            (json.dumps({"stock_state": "unknown"}),),
        )
        db.commit()
    monkeypatch.setattr(svc, "_TRANSPORTE_ERP", httpx.ASGITransport(app=app))
    return base


async def _copia(db, dono) -> None:
    """A cópia do Bling (davinci.products) e a Tag de envio .pi/.ci do cadastro."""
    tipo = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    db.add(tipo)
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tipo.id, nome=t) for t in (".ci", ".pi"))
    for sku, estoque, reserva, situacao in (
        ("a001.pi", 5, 0, "A"),  # no ERP também (lá com 2): a linha é a da cópia
        ("b009.pi", 3, 1, "A"),  # só na cópia
        ("DG012.PI ", 9, 0, "I"),  # a cópia o tira de propósito (inativo)
    ):
        db.add(
            Product(
                user_id=dono.id,
                sku=sku,
                name=f"Cópia {sku.strip()}",
                stock=estoque,
                reserved_stock=reserva,
                min_stock=0,
                situacao=situacao,
                formato="S",
            )
        )
    await db.commit()


async def _pessoa(make_user, db, nome, tags, role=UserRole.USER):
    u = await make_user(role=role, permissions=EDITA)
    u.name = nome
    u.stock_tags = list(tags)
    await db.commit()
    return u


async def _lista(client, de=None, ate=None) -> list[dict]:
    r = await client.get(
        "/api/estoque/movimentacao", params={"de": de or _hoje(), "ate": ate or _hoje()}
    )
    assert r.status_code == 200, r.text
    return r.json()["data"]


async def _detalhe(client, rota, sku):
    return await client.get(
        f"/api/estoque/movimentacao/{rota}", params={"sku": sku, "de": _hoje(), "ate": _hoje()}
    )


def _sem_consulta(monkeypatch):
    """A estoque-consulta do ERP fora (500); as outras rotas do ERP respondem."""
    original = svc._TRANSPORTE_ERP

    class SemConsulta(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            if request.url.path == ROTA_CONSULTA:
                return httpx.Response(500, json={"code": "fora"})
            return await original.handle_async_request(request)

    monkeypatch.setattr(svc, "_TRANSPORTE_ERP", SemConsulta())


@pytest.mark.asyncio
async def test_codigo_so_no_erp_aparece_com_o_saldo_do_erp_e_a_copia_nao_muda(
    db, client, auth_as, make_user, erp, monkeypatch
):
    paris = await _pessoa(make_user, db, "paris", ["pi"])
    await _copia(db, paris)
    auth_as(paris)
    linhas = await _lista(client)
    # Os da cópia, em ordem de código; depois, os que só o ERP tem (a tela ordena).
    assert [x["sku"] for x in linhas] == [
        "a001.pi",
        "b009.pi",
        "dg053.pi",
        "dg054.pi",
        "semsaldo.pi",
    ]
    por_sku = {x["sku"]: x for x in linhas}
    dg053 = por_sku["dg053.pi"]
    assert (dg053["entrada"], dg053["saida"], dg053["saldo"], dg053["reserva"]) == (1, 0, 1, 0)
    assert (dg053["nome"], dg053["situacao"], dg053["tag_envio"], dg053["numero"]) == (
        "P dg053.pi",
        "Ativo",
        ".pi",
        "dg053",
    )
    assert (por_sku["dg054.pi"]["entrada"], por_sku["dg054.pi"]["saldo"]) == (1, 1)
    # Saldo que o ERP não sabe: null, nunca 0.
    assert (por_sku["semsaldo.pi"]["saldo"], por_sku["semsaldo.pi"]["reserva"]) == (None, None)
    # A linha da cópia é a de sempre: o saldo da cópia (5), não o do ERP (2); a Entrada do ERP.
    assert (por_sku["a001.pi"]["saldo"], por_sku["a001.pi"]["entrada"]) == (5, 2)

    # Sem a estoque-consulta (ERP fora nessa leitura): a lista de antes, sem erro, e as linhas da
    # cópia são IGUAIS nas duas.
    _sem_consulta(monkeypatch)
    antes = await _lista(client)
    assert [x["sku"] for x in antes] == ["a001.pi", "b009.pi"]
    assert antes == linhas[:2]


@pytest.mark.asyncio
async def test_codigo_so_no_erp_abre_as_entradas_e_aceita_o_conferido(
    db, client, auth_as, make_user, erp
):
    paris = await _pessoa(make_user, db, "paris", ["pi"])
    await _copia(db, paris)
    auth_as(paris)
    r = await _detalhe(client, "entradas", "dg053.pi")
    assert r.status_code == 200, r.text
    assert [(x["quantidade"], x["observacao"]) for x in r.json()] == [(1, "Ajuste automático")]
    # Pelo código em outra grafia: o do ERP.
    assert (await _detalhe(client, "entradas", "DG053.PI")).json() == r.json()
    r = await _detalhe(client, "saidas", "dg053.pi")
    assert (r.status_code, r.json()) == (200, [])

    # O ✓ de hoje, um código e o lote; e a lista passa a mostrar a marca.
    r = await client.post(
        "/api/estoque/check",
        params={
            "section": "estoque",
            "reference_id": "dg053.pi",
            "reference_date": _hoje(),
            "conferido": "true",
        },
    )
    assert r.status_code == 200, r.text
    r = await client.post(
        "/api/estoque/check/lote",
        json={"skus": ["a001.pi", "dg054.pi", "semsaldo.pi"], "reference_date": _hoje()},
    )
    assert r.status_code == 200, r.text
    marcados = {x["sku"] for x in await _lista(client) if x["conferido"]}
    assert marcados == {"a001.pi", "dg053.pi", "dg054.pi", "semsaldo.pi"}

    # A cerca do ✓ (na_lista): o código só no ERP com o saldo do ERP (desconhecido = None).
    pedidos = [
        "a001.pi",
        "dg053.pi",
        "semsaldo.pi",
        "dg053.ci",
        "dg073.pi",
        "dg012.pi",
        "kitx.pi",
        "frete.pi",
        "nada.pi",
    ]
    assert await svc.na_lista(db, paris, pedidos) == {
        "a001.pi": (5, 0),
        "dg053.pi": (1, 0),
        "semsaldo.pi": (None, None),
    }


@pytest.mark.asyncio
async def test_outra_tag_armazem_excluido_e_o_que_a_copia_tira_continuam_fora(
    db, client, auth_as, make_user, erp
):
    paris = await _pessoa(make_user, db, "paris", ["pi"])
    await _copia(db, paris)
    auth_as(paris)
    skus = {x["sku"] for x in await _lista(client)}
    # Outra tag (dg053.ci), armazém excluído no ERP (dg073.pi, mesmo com a lista de somas do ERP
    # dizendo "Ativo" e com Entrada), inativo na cópia (dg012.pi), kit e serviço: fora.
    assert skus.isdisjoint({"dg053.ci", "dg073.pi", "dg012.pi", "DG012.PI ", "kitx.pi", "frete.pi"})
    for sku in ("dg053.ci", "dg073.pi", "dg012.pi", "kitx.pi", "frete.pi", "nada.pi"):
        for rota in ("entradas", "saidas"):
            r = await _detalhe(client, rota, sku)
            assert (r.status_code, r.json()["detail"]) == (403, {"code": "tag_not_allowed"}), sku
    r = await client.post(
        "/api/estoque/check",
        params={
            "section": "estoque",
            "reference_id": "dg053.ci",
            "reference_date": _hoje(),
            "conferido": "true",
        },
    )
    assert (r.status_code, r.json()["detail"]) == (403, {"code": "tag_not_allowed"})

    # Administrador: o de outra tag aparece; o excluído, o que a cópia tira, o kit, o serviço e as
    # exclusões de sempre (7, n9), não.
    adm = await _pessoa(make_user, db, "harry", [], role=UserRole.ADMIN)
    auth_as(adm)
    assert [x["sku"] for x in await _lista(client)] == [
        "a001.pi",
        "b009.pi",
        "dg053.ci",
        "dg053.pi",
        "dg054.pi",
        "semsaldo.pi",
    ]
    assert (await _detalhe(client, "entradas", "dg053.ci")).status_code == 200
    for sku in ("dg073.pi", "dg012.pi", "kitx.pi", "frete.pi", "7", "n9"):
        r = await _detalhe(client, "entradas", sku)
        assert r.status_code == 404, sku


@pytest.mark.asyncio
async def test_erp_fora_fica_como_hoje(db, client, auth_as, make_user, erp, monkeypatch):
    paris = await _pessoa(make_user, db, "paris", ["pi"])
    await _copia(db, paris)
    auth_as(paris)
    _sem_consulta(monkeypatch)
    assert [x["sku"] for x in await _lista(client)] == ["a001.pi", "b009.pi"]
    # Sem a consulta, o código só no ERP fica fora da lista, como antes (nenhum erro novo).
    r = await _detalhe(client, "entradas", "dg053.pi")
    assert (r.status_code, r.json()["detail"]) == (403, {"code": "tag_not_allowed"})
    assert await svc.na_lista(db, paris, ["a001.pi", "dg053.pi"]) == {"a001.pi": (5, 0)}
    # Resposta da consulta que não dá para ler: o mesmo.
    original = svc._TRANSPORTE_ERP

    class Torta(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            if request.url.path == ROTA_CONSULTA:
                return httpx.Response(200, json={"produtos": [{"sku": "dg053.pi"}]})
            return await original.handle_async_request(request)

    monkeypatch.setattr(svc, "_TRANSPORTE_ERP", Torta())
    assert [x["sku"] for x in await _lista(client)] == ["a001.pi", "b009.pi"]
    # As somas fora continuam 503, nunca zero.
    monkeypatch.setattr(
        svc, "_TRANSPORTE_ERP", httpx.MockTransport(lambda _r: httpx.Response(500, json={}))
    )
    r = await client.get("/api/estoque/movimentacao", params={"de": _hoje(), "ate": _hoje()})
    assert r.status_code == 503


def _vender(erp, sku, numero, quando) -> None:
    """Uma saída de venda ligada ao pedido, como o espelho grava (no dia `quando`)."""
    with erp.connection() as db:
        db.executescript(bling_mirror.SCHEMA)
        db.execute(
            "INSERT INTO movements(operation_key,sku,depot,physical_delta,reserved_delta,reason,"
            "created_at) VALUES (NULL,?,'geral','-1','0',?,?)",
            (sku, bling_mirror.REASON, quando.astimezone(UTC).isoformat()),
        )
        mov = db.execute("SELECT max(id) FROM movements").fetchone()[0]
        db.execute(
            "INSERT INTO movement_orders(movement_id,number,quantity,source,shipped_at,note,who)"
            " VALUES (?,?,'1','envio',?,NULL,NULL)",
            (mov, numero, quando.astimezone(UTC).isoformat()),
        )
        db.commit()


@pytest.mark.asyncio
async def test_conferencia_ve_o_codigo_so_no_erp_sem_mudar_os_da_copia(
    db, make_user, erp, monkeypatch
):
    adm = await _pessoa(make_user, db, "harry", [], role=UserRole.ADMIN)
    await _copia(db, adm)
    quando = datetime.fromisoformat(f"{VENDA_DIA}T10:00:00").replace(tzinfo=BRT)
    _vender(erp, "a001.pi", "330500", quando)
    _vender(erp, "dg053.pi", "330502", quando)
    _vender(erp, "dg053.pi", "330500", quando)  # o mesmo pedido em dois códigos do .pi
    dia = date.fromisoformat(VENDA_DIA)
    for sku in ("a001.pi", "dg053.pi"):
        db.add(
            StockCheck(
                user_id=adm.id,
                section="estoque",
                reference_id=sku,
                reference_date=dia,
                conferido=True,
                created_at=quando,
                updated_at=quando,
            )
        )
    await db.commit()
    novo = await svc.conferencia_base(db, adm, dia, dia, [])
    _sem_consulta(monkeypatch)
    antes = await svc.conferencia_base(db, adm, dia, dia, [])
    assert antes[2] == {(".pi", "330500"): dia}
    # As colunas e o que já existia não mudam; o pedido do código só no ERP entra.
    assert novo[0] == antes[0] == [".ci", ".pi"]
    assert {k: v for k, v in novo[2].items() if k in antes[2]} == antes[2]
    assert novo[2] == {(".pi", "330500"): dia, (".pi", "330502"): dia}


@pytest.mark.asyncio
async def test_uma_leitura_da_consulta_para_a_lista_inteira(
    db, client, auth_as, make_user, erp, monkeypatch
):
    """A lista lê a estoque-consulta UMA vez (com os saldos, sem código), junto com as somas e os
    pedidos; o detalhe de um código que não está na cópia, só aquele código."""
    pedidos = []
    original = svc._TRANSPORTE_ERP

    class Contando(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            pedidos.append(request)
            return await original.handle_async_request(request)

    monkeypatch.setattr(svc, "_TRANSPORTE_ERP", Contando())
    paris = await _pessoa(make_user, db, "paris", ["pi"])
    await _copia(db, paris)
    auth_as(paris)
    await _lista(client)
    consultas = [p for p in pedidos if p.url.path == ROTA_CONSULTA]
    assert len(pedidos) == 3 and len(consultas) == 1
    assert dict(consultas[0].url.params) == {"saldos": "1"}
    pedidos.clear()
    assert (await _detalhe(client, "entradas", "dg053.pi")).status_code == 200
    consultas = [p for p in pedidos if p.url.path == ROTA_CONSULTA]
    assert [c.url.params.get_list("sku") for c in consultas] == [["dg053.pi"]]
    # O da cópia nem pergunta à consulta.
    pedidos.clear()
    assert (await _detalhe(client, "entradas", "a001.pi")).status_code == 200
    assert [p for p in pedidos if p.url.path == ROTA_CONSULTA] == []


async def _conferir(client, sku: str, dia: str, marcar: bool = True):
    return await client.post(
        "/api/estoque/check",
        params={
            "section": "estoque",
            "reference_id": sku,
            "reference_date": dia,
            "conferido": "true" if marcar else "false",
        },
    )


@pytest.mark.asyncio
async def test_conferido_de_outro_dia_aceita_o_codigo_so_no_erp(
    db, client, auth_as, make_user, erp, monkeypatch
):
    """18/12/2026 (revisão): a lista mostra o código que só o ERP tem em qualquer período, e a tela
    deixa marcar o Conferido de qualquer dia único. O ✓ de um dia que não é hoje só olhava a cópia
    do Bling (403 tag_not_allowed em dg053.pi); agora aceita o que a lista mostra (`na_lista`)."""
    paris = await _pessoa(make_user, db, "paris", ["pi"])
    await _copia(db, paris)
    auth_as(paris)
    ontem = _ontem()
    assert {"dg053.pi", "semsaldo.pi"} <= {x["sku"] for x in await _lista(client, ontem, ontem)}
    for sku in ("a001.pi", "dg053.pi", "semsaldo.pi"):
        r = await _conferir(client, sku, ontem)
        assert r.status_code == 200, (sku, r.text)
    marcados = {x["sku"] for x in await _lista(client, ontem, ontem) if x["conferido"]}
    assert marcados == {"a001.pi", "dg053.pi", "semsaldo.pi"}
    # O saldo congelado do código só no ERP fica vazio (nada inventado, nunca 0); o da cópia é o
    # de sempre (o saldo vivo da cópia, como antes).
    marcas = {
        c.reference_id: (c.saldo_virtual, c.reserved, c.estoque_catalogo)
        for c in (
            await db.execute(select(StockCheck).where(StockCheck.user_id == paris.id))
        ).scalars()
    }
    assert marcas == {
        "a001.pi": (5, 0, None),
        "dg053.pi": (None, None, None),
        "semsaldo.pi": (None, None, None),
    }
    # Desmarcar também vale.
    assert (await _conferir(client, "dg053.pi", ontem, marcar=False)).status_code == 200
    marcados = {x["sku"] for x in await _lista(client, ontem, ontem) if x["conferido"]}
    assert marcados == {"a001.pi", "semsaldo.pi"}

    # Continuam fora: outra tag, armazém excluído no ERP, o que a cópia tira (inativo, com outra
    # grafia), serviço e o que nem existe.
    for sku in ("dg053.ci", "dg073.pi", "dg012.pi", "frete.pi", "nada.pi"):
        r = await _conferir(client, sku, ontem)
        assert (r.status_code, r.json()["detail"]) == (403, {"code": "tag_not_allowed"}), sku
    # Junção 2 (18/12/2026): o kit dentro da tag dela que o ERP tem entra pela outra régua do dia
    # passado (`_so_do_erp_na_cerca`, frente conferido-dia-passado-erp: na_cerca, inclusive kit),
    # como no ✓ de hoje pelo catálogo; o saldo congelado fica vazio. A lista continua sem ele.
    assert (await _conferir(client, "kitx.pi", ontem)).status_code == 200
    kit = await db.scalar(
        select(StockCheck)
        .where(StockCheck.user_id == paris.id, StockCheck.reference_id == "kitx.pi")
        .execution_options(populate_existing=True)
    )
    assert (kit.conferido, kit.saldo_virtual, kit.reserved, kit.estoque_catalogo) == (
        True, None, None, None
    )
    assert "kitx.pi" not in {x["sku"] for x in await _lista(client, ontem, ontem)}

    # Com a estoque-consulta do ERP fora: o código só no ERP fica recusado, como antes (nenhum
    # erro novo); o da cópia segue aceito.
    _sem_consulta(monkeypatch)
    r = await _conferir(client, "dg054.pi", ontem)
    assert (r.status_code, r.json()["detail"]) == (403, {"code": "tag_not_allowed"})
    assert (await _conferir(client, "a001.pi", ontem)).status_code == 200
