"""Conferência do dia e Envios usam o mesmo catálogo da equipe que Pedidos."""

import asyncio
from datetime import datetime, timedelta
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from app.models import BlingEnvioEvento, Product, StockCheck
from app.services import estoque_movimentacao as mov

# As listas do Controle de Estoque pedidas como o operador: ver conftest.tela_antiga_aberta.
pytestmark = pytest.mark.usefixtures("tela_antiga_aberta")


@pytest.mark.parametrize("dias_atras", [0, 1])
async def test_conferencia_legada_reenvio_e_observacao_preservam_saldos(
    client, db, auth_as, make_user, monkeypatch, dias_atras
):
    dia = datetime.now(ZoneInfo("America/Sao_Paulo")).date() - timedelta(days=dias_atras)
    pessoa = await make_user(permissions={"controle_estoque": {"view": True, "edit": True}})
    pessoa.stock_tags = ["pi"]
    sku = "arquivo.pi"
    check = StockCheck(
        user_id=pessoa.id, section="estoque", reference_id=sku, reference_date=dia,
        conferido=True, saldo_virtual=0, reserved=3, observacao="Primeira contagem",
    )
    db.add_all([check, Product(
        user_id=pessoa.id, sku=sku, name="Arquivo", stock=11, reserved_stock=2,
    )])
    await db.commit()
    auth_as(pessoa)
    erp = AsyncMock(return_value={
        "produtos": [{"sku": sku, "nome": "Arquivo", "fisico": 20, "disponivel": 17, "reserva": 3}]
    })
    monkeypatch.setattr(mov, "ler_erp", erp)
    params = {"section": "estoque", "reference_id": sku, "reference_date": str(dia)}

    async def marcar(conferido, **campos):
        r = await client.post(
            "/api/estoque/check", params={**params, "conferido": conferido, **campos}
        )
        assert r.status_code == 200, r.text
        await db.refresh(check)

    data_original = check.updated_at
    await marcar(True)
    assert check.updated_at == data_original
    assert check.observacao == "Primeira contagem"
    await marcar(True, observacao="Anotação revista")
    assert check.observacao == "Anotação revista"
    assert (check.saldo_virtual, check.reserved, check.estoque_catalogo) == (0, 3, None)
    if dias_atras:
        lista = await client.get(
            "/api/estoque/produtos", params={"data_inicio": str(dia), "data_fim": str(dia)}
        )
        assert lista.status_code == 200, lista.text
        [produto] = lista.json()["data"]
        assert produto["saldo_congelado"]
        assert (produto["saldo_virtual"], produto["reserva"], produto["saldo_fisico"]) == (0, 3, 3)

    await marcar(False)
    await marcar(True)
    if dias_atras:
        assert (check.saldo_virtual, check.reserved, check.estoque_catalogo) == (11, 2, None)
        erp.assert_not_awaited()
    else:
        assert (check.saldo_virtual, check.reserved, check.estoque_catalogo["disponivel"]) == (
            17, 3, 17,
        )


async def test_reenvios_concorrentes_preservam_saldo_do_primeiro_check(
    client, db, auth_as, make_user, monkeypatch
):
    hoje = datetime.now(ZoneInfo("America/Sao_Paulo")).date().isoformat()
    pessoa = await make_user(permissions={"controle_estoque": {"view": True, "edit": True}})
    pessoa.stock_tags = ["pi"]
    await db.commit()
    auth_as(pessoa)
    produto = {"sku": "a.pi", "nome": "A", "fisico": "3", "reserva": "1", "disponivel": "2"}
    monkeypatch.setattr(mov, "ler_erp", AsyncMock(return_value={"produtos": [produto]}))
    params = {"section": "estoque", "reference_id": "a.pi", "reference_date": hoje}

    async def marcar(conferido, **campos):
        return await client.post(
            "/api/estoque/check", params={**params, "conferido": conferido, **campos}
        )

    assert (await marcar(True)).status_code == 200
    produto.update(fisico="10", disponivel="9")
    respostas = await asyncio.gather(
        marcar(True, observacao="Separado"),
        client.post("/api/estoque/check/lote", json={"skus": ["a.pi"], "reference_date": hoje}),
    )
    assert [r.status_code for r in respostas] == [200, 200]
    stmt = select(StockCheck).where(StockCheck.user_id == pessoa.id)
    check = (await db.scalars(stmt)).one()
    assert (check.saldo_virtual, check.estoque_catalogo["disponivel"]) == (2, 2)
    assert check.observacao == "Separado"

    assert (await marcar(False)).status_code == 200
    assert (await marcar(True)).status_code == 200
    await db.refresh(check)
    assert (check.saldo_virtual, check.estoque_catalogo["disponivel"]) == (9, 9)


@pytest.mark.asyncio
async def test_fotografia_contagem_e_liberação_por_sku_autorizado(
    client, db, auth_as, make_user, monkeypatch
):
    hoje = datetime.now(ZoneInfo("America/Sao_Paulo")).date()
    ontem = hoje - timedelta(days=1)
    pessoa = await make_user(
        permissions={
            "controle_estoque": {"view": True, "edit": True},
            "controle_estoque_pedidos_todas_tags": True,
        }
    )
    pessoa.stock_tags = ["pi"]
    db.add_all(
        [
            Product(user_id=pessoa.id, sku="antigo.pi", name="Só no espelho", stock=900),
            StockCheck(
                user_id=pessoa.id,
                section="estoque",
                reference_id="antigo.pi",
                reference_date=hoje,
                conferido=True,
            ),
            BlingEnvioEvento(
                bling_id=962000,
                item_index=0,
                item_codigo="peca.pi",
                numero="962000",
                shipping_day=hoje,
            ),
        ]
    )
    await db.commit()
    auth_as(pessoa)
    dados = {
        "produtos": [
            {
                "sku": "peca.pi",
                "nome": "Produto ERP",
                "fisico": "8",
                "reserva": "1.5",
                "disponivel": "6.5",
            },
            {"sku": "kit.pi", "nome": "Kit", "fisico": "4", "reserva": None, "disponivel": "0"},
            {
                "sku": "nulo.pi",
                "nome": "Desconhecido",
                "fisico": None,
                "reserva": None,
                "disponivel": None,
            },
            {
                "sku": "fora.ci",
                "nome": "Outra tag",
                "fisico": "500",
                "reserva": "0",
                "disponivel": "500",
            },
        ]
    }
    ler = AsyncMock(return_value=dados)
    monkeypatch.setattr(mov, "ler_erp", ler)

    async def tic(sku, valor=True):
        return await client.post(
            "/api/estoque/check",
            params={
                "section": "estoque",
                "reference_id": sku,
                "reference_date": hoje,
                "conferido": valor,
            },
        )

    async def conferencia(filtro="all"):
        r = await client.get("/api/estoque/conferencia-hoje", params={"estoque_filter": filtro})
        assert r.status_code == 200, r.text
        return [r.json()[k] for k in ("total", "conferido", "percent")]

    lista = (await client.get("/api/estoque/produtos")).json()["data"]
    assert {
        (p["sku"], p["nome"], p["saldo_fisico"], p["reserva"], p["saldo_virtual"]) for p in lista
    } == {
        ("peca.pi", "Produto ERP", 8, 1.5, 6.5),
        ("kit.pi", "Kit", 4, None, 0),
        ("nulo.pi", "Desconhecido", None, None, None),
    }
    assert await conferencia() == [3, 0, 0]
    assert (await client.get("/api/estoque/envios")).status_code == 409
    assert (await tic("fora.ci")).status_code == 403
    # 12/12/2026: o que só o espelho tem também está na lista da Movimentação da pessoa (a tag é
    # dela): o ✓ vale (tests/test_conferir_movimentacao_1212.py), sem fotografia do catálogo e sem
    # entrar na conta do dia, que é a do catálogo.
    assert (await tic("antigo.pi")).status_code == 200
    for sku in ("peca.pi", "kit.pi", "nulo.pi"):
        r = await tic(sku)
        assert r.status_code == 200, r.text
    assert await conferencia("com") == [1, 1, 100]
    assert await conferencia("sem") == [2, 2, 100]
    assert await conferencia() == [3, 3, 100]
    r = await client.get("/api/estoque/envios")
    assert r.status_code == 200, r.text
    assert r.json()["data"][0]["conferencia_estoque"] == "total"
    r = await client.get("/api/estoque/produtos", params={"estoque_filter": "sem"})
    assert {p["sku"] for p in r.json()["data"]} == {"nulo.pi", "kit.pi"}
    assert (await tic("kit.pi", False)).status_code == 200
    assert await conferencia() == [3, 2, 67]
    assert (await client.get("/api/estoque/envios")).status_code == 409
    assert (await tic("kit.pi")).status_code == 200

    # Simula a virada do dia sem depender da data do computador. O ERP não precisa responder
    # para ler a fotografia de ontem, inclusive SKU sem espelho Bling e kit sem reserva própria.
    confs = (await db.scalars(select(StockCheck).where(StockCheck.user_id == pessoa.id))).all()
    for check in confs:
        check.reference_date = ontem
    await db.commit()
    ler.side_effect = mov.ErpForaError()
    r = await client.get("/api/estoque/produtos", params={"data_inicio": ontem, "data_fim": ontem})
    assert r.status_code == 200, r.text
    fotos = {p["sku"]: p for p in r.json()["data"] if p["saldo_congelado"]}
    assert set(fotos) == {"peca.pi", "kit.pi", "nulo.pi"}
    assert [fotos["peca.pi"][k] for k in ("saldo_fisico", "reserva", "saldo_virtual")] == [
        8,
        1.5,
        6.5,
    ]
    assert fotos["kit.pi"]["reserva"] is None and fotos["kit.pi"]["saldo_fisico"] == 4
    assert fotos["nulo.pi"]["saldo_virtual"] is None
    assert (await client.get("/api/estoque/produtos")).status_code == 503
    assert (await client.get("/api/estoque/conferencia-hoje")).status_code == 503


@pytest.mark.asyncio
async def test_lote_atomico_so_uma_leitura_e_reenvio_preserva_foto(
    client, db, auth_as, make_user, monkeypatch
):
    hoje = datetime.now(ZoneInfo("America/Sao_Paulo")).date()
    pessoa = await make_user(permissions={"controle_estoque": {"view": True, "edit": True}})
    pessoa.stock_tags = ["pi"]
    await db.commit()
    auth_as(pessoa)
    produtos = [
        {
            "sku": f"A{i}.pi",
            "nome": f"Produto {i}",
            "fisico": "7",
            "reserva": "2",
            "disponivel": "5",
        }
        for i in range(1001)
    ]
    produtos.append(
        {"sku": "outro.ci", "nome": "Fora", "fisico": "1", "reserva": "0", "disponivel": "1"}
    )
    ler = AsyncMock(return_value={"produtos": produtos})
    monkeypatch.setattr(mov, "ler_erp", ler)

    async def lote(skus, dia=hoje):
        return await client.post(
            "/api/estoque/check/lote", json={"skus": skus, "reference_date": str(dia)}
        )

    assert (await lote(["A0.pi"], hoje - timedelta(days=1))).status_code == 422
    ler.assert_not_awaited()
    assert (await lote(["A0.pi", "outro.ci"])).status_code == 403
    stmt = select(StockCheck).where(StockCheck.user_id == pessoa.id)
    assert (await db.scalars(stmt)).all() == []
    ler.reset_mock()
    skus = [p["sku"] for p in produtos[:-1]]
    r = await lote([*skus, skus[0]])
    assert r.status_code == 200, r.text
    assert r.json() == {"ok": True, "total": len(skus)}
    ler.assert_awaited_once()
    assert len((await db.scalars(stmt)).all()) == len(skus)
    produtos[0]["disponivel"] = "9"
    assert (await lote([skus[0]])).status_code == 200
    original = await db.scalar(stmt.where(StockCheck.reference_id == skus[0]))
    assert original.estoque_catalogo["disponivel"] == 5


@pytest.mark.asyncio
async def test_admin_erp_le_todas_as_tags_filtra_e_congela_fotografia(
    client, db, auth_as, make_user, monkeypatch
):
    from app.models import UserRole
    from app.services import erp_acesso

    hoje = datetime.now(ZoneInfo("America/Sao_Paulo")).date()
    ontem = hoje - timedelta(days=1)
    pessoa = await make_user(role=UserRole.ADMIN)
    monkeypatch.setattr(erp_acesso, "LIBERADOS_POR_ID", {str(pessoa.id)})
    db.add(
        BlingEnvioEvento(
            bling_id=962022, item_index=0, item_codigo="p.pi", numero="962022", shipping_day=hoje
        )
    )
    await db.commit()
    auth_as(pessoa)
    erp = AsyncMock(
        return_value={
            "produtos": [
                {
                    "sku": "p.pi",
                    "nome": "Com reserva",
                    "fisico": "14.5",
                    "reserva": "2",
                    "disponivel": "12.5",
                },
                {
                    "sku": "p.ci",
                    "nome": "Outro estoque",
                    "fisico": "2",
                    "reserva": "0",
                    "disponivel": "2",
                },
                {"sku": "sku", "nome": "Sem tag", "fisico": "0", "reserva": "0", "disponivel": "0"},
            ]
        }
    )
    monkeypatch.setattr(mov, "ler_erp", erp)
    for rota in ("/api/estoque/produtos", "/api/estoque/pedidos/catalogo"):
        r = await client.get(rota)
        assert r.status_code == 200, r.text
        assert {p["sku"] for p in r.json()["data"]} == {"p.pi", "p.ci", "sku"}
        r = await client.get(rota, params={"tag": "pi"})
        assert [p["sku"] for p in r.json()["data"]] == ["p.pi"]
    assert (await client.get("/api/estoque/conferencia-hoje")).json()["total"] == 3
    assert (await client.get("/api/estoque/envios")).status_code == 200
    r = await client.post(
        "/api/estoque/check",
        params={
            "section": "estoque",
            "reference_id": "p.pi",
            "reference_date": hoje,
            "conferido": True,
        },
    )
    assert r.status_code == 200, r.text
    lote = await client.post(
        "/api/estoque/check/lote", json={"skus": ["sku"], "reference_date": str(hoje)}
    )
    assert lote.status_code == 200, lote.text
    r = await client.get("/api/estoque/envios")
    assert r.json()["data"][0]["conferencia_estoque"] == "parcial"
    r = await client.get("/api/estoque/envios", params={"tag": "pi"})
    assert r.json()["data"][0]["conferencia_estoque"] == "total"
    for conf in await db.scalars(select(StockCheck).where(StockCheck.user_id == pessoa.id)):
        conf.reference_date = ontem
    await db.commit()
    erp.side_effect = mov.ErpForaError()
    periodo = {"data_inicio": ontem, "data_fim": ontem}
    for tag, esperado in ((None, {"p.pi", "sku"}), ("pi", {"p.pi"}), ("ci", set())):
        r = await client.get(
            "/api/estoque/produtos", params={**periodo, **({"tag": tag} if tag else {})}
        )
        assert r.status_code == 200, r.text
        linhas = {p["sku"]: p for p in r.json()["data"]}
        assert set(linhas) == esperado
        if "p.pi" in linhas:
            assert (linhas["p.pi"]["saldo_virtual"], linhas["p.pi"]["saldo_congelado"]) == (
                12.5,
                True,
            )
    r = await client.get("/api/estoque/envios")
    assert r.status_code == 200 and r.json()["data"][0]["conferencia_estoque"] == "indisponivel"


@pytest.mark.asyncio
async def test_admin_fora_da_lista_fica_no_espelho_sem_acesso_ao_erp(
    client, db, auth_as, make_user, monkeypatch
):
    from app.models import UserRole, UserStatus
    from app.services import erp_acesso, pedidos_estoque_catalogo

    hoje = datetime.now(ZoneInfo("America/Sao_Paulo")).date()
    pessoa = await make_user(role=UserRole.ADMIN)
    db.add(
        Product(
            user_id=pessoa.id, sku="legado.pi", name="Produto anterior", stock=12, reserved_stock=4
        )
    )
    await db.commit()
    auth_as(pessoa)
    erp = AsyncMock(side_effect=AssertionError("O ERP não deve ser consultado"))
    monkeypatch.setattr(mov, "ler_erp", erp)
    assert not erp_acesso.liberado(pessoa)
    r = await client.get("/api/estoque/produtos")
    assert r.status_code == 200
    [produto] = r.json()["data"]
    assert (produto["sku"], produto["saldo_fisico"], produto["saldo_virtual"]) == (
        "legado.pi",
        16,
        12,
    )
    assert (await client.get("/api/estoque/conferencia-hoje")).json()["total"] == 1
    assert (await client.get("/api/estoque/envios")).status_code == 200
    assert (await client.get("/api/estoque/pedidos/catalogo")).status_code == 403
    assert (await client.get("/api/erp-gate/authorize")).status_code == 403
    r = await client.post(
        "/api/estoque/check",
        params={
            "section": "estoque",
            "reference_id": "legado.pi",
            "reference_date": hoje,
            "conferido": True,
        },
    )
    assert r.status_code == 200
    [conf] = (await db.scalars(select(StockCheck))).all()
    assert (conf.saldo_virtual, conf.reserved, conf.estoque_catalogo) == (12, 4, None)
    erp.assert_not_awaited()
    monkeypatch.setattr(erp_acesso, "LIBERADOS_POR_ID", {str(pessoa.id)})
    db.expunge(pessoa)
    pessoa.status = UserStatus.SUSPENDED
    assert not pedidos_estoque_catalogo.usa_catalogo(pessoa)
