"""M-1062 (Prévia 156, 17/12/2026): o valor do Estoque de cada número num dia, para a Valuation do
DaVinci — GET /api/erp-local/inventory/values?ate=AAAA-MM-DD (estoque_valores). Só lê.

A conta de cada (produto, depósito) é a de procurement.pool (o valor gravado; sem linha, físico ×
Custo; desconhecido fica desconhecido), somando os depósitos que entram no total, pelo número (o
código sem a tag de envio). Dia passado = o de agora menos os value_delta gravados depois do fim
daquele dia em São Paulo.
"""

import json
from datetime import date

from fastapi.testclient import TestClient

from app.erp_local import estoque_valores, procurement, tags_envio
from app.erp_local.api import create_app

HOJE = date(2026, 12, 17)


def _base(erp):
    """dg1: .sp com valor gravado 100 e .pi sem linha (2 × 30); dg2.sp no "geral" (código com a
    tag, a forma de antes): 1 × 50; dg3: .sp com físico negativo sem linha (desconhecido) e .pi
    gravado 10; z5 num depósito fora do total."""
    with erp.connection() as db:
        db.execute("PRAGMA foreign_keys=OFF")
        db.execute(tags_envio.TABLE)
        db.execute(
            "INSERT OR REPLACE INTO envio_tags VALUES (1,?,?)",
            (json.dumps([".sp", ".pi"]), "2026-12-01T00:00:00+00:00"),
        )
        for depot in (".sp", ".pi", "fora"):
            db.execute("INSERT OR IGNORE INTO deposits VALUES (?,?)", (depot, depot))
        db.execute(
            "INSERT INTO own_depot_settings VALUES ('fora',1,'active',1,'stock',0,'2026-12-01')"
        )
        for sku, custo in (("dg1", "30"), ("dg2.sp", "50"), ("dg3", "7"), ("z5", "9")):
            db.execute("INSERT INTO products VALUES (?,?,?,?)", (sku, sku, "simple", "[]"))
            db.execute("INSERT INTO product_pricing VALUES (?,NULL,?)", (sku, custo))
        for sku, depot, fisico in (
            ("dg1", ".sp", "5"),
            ("dg1", ".pi", "2"),
            ("dg2.sp", "geral", "1"),
            ("dg3", ".sp", "-1"),
            ("dg3", ".pi", "1"),
            ("z5", "fora", "3"),
        ):
            db.execute("INSERT INTO balances VALUES (?,?,?,?)", (sku, depot, fisico, "0"))
        for sku, depot, valor in (("dg1", ".sp", "100"), ("dg3", ".pi", "10")):
            db.execute("INSERT INTO inventory_values VALUES (?,?,?)", (sku, depot, valor))


def _entrada(erp, sku, depot, delta, quando):
    with erp.connection() as db:
        db.execute(
            "INSERT INTO inventory_cost_entries(operation_key,sku,depot,quantity,value_delta,"
            "unit_cost,created_at) VALUES (NULL,?,?,?,?,?,?)",
            (sku, depot, "1", delta, None, quando),
        )


def _valores(erp, ate=None):
    with erp.connection() as db:
        return estoque_valores.valores(db, ate, HOJE)


def test_valor_de_agora_soma_os_armazens_pelo_numero(erp):
    _base(erp)
    v = _valores(erp)
    assert v["dg1"] == "160.00"  # 100 gravado + 2 × 30
    assert v["dg2"] == "50.00"  # dg2.sp → o número dg2
    assert v["dg3"] is None  # um armazém desconhecido: o número fica desconhecido
    assert "z5" not in v  # depósito fora do total
    # Igual ao procurement.pool de cada parte.
    with erp.connection() as db:
        assert procurement.pool(erp, db, "dg1", ".pi") == 60


def test_dia_passado_volta_as_entradas_depois_do_fim_do_dia(erp):
    _base(erp)
    # 10/12 23:30 em SP = 11/12 02:30 UTC: ainda é do dia 10 (não volta).
    _entrada(erp, "dg1", ".sp", "15", "2026-12-11T02:30:00+00:00")
    # 11/12 03:00:01 UTC = 11/12 00:00:01 em SP: depois do dia 10 (volta).
    _entrada(erp, "dg1", ".sp", "40", "2026-12-11T03:00:01.123456+00:00")
    assert _valores(erp, date(2026, 12, 10))["dg1"] == "120.00"  # 100 − 40 + 60
    # De hoje em diante: o de agora.
    assert _valores(erp, HOJE)["dg1"] == "160.00"
    assert _valores(erp, date(2026, 12, 31))["dg1"] == "160.00"
    # Uma entrada sem valor depois do corte deixa o número desconhecido naquele dia.
    _entrada(erp, "dg2.sp", "geral", None, "2026-12-12T10:00:00+00:00")
    assert _valores(erp, date(2026, 12, 10))["dg2"] is None
    assert _valores(erp, date(2026, 12, 13))["dg2"] == "50.00"


def test_corte_e_o_fim_do_dia_em_sao_paulo():
    assert estoque_valores.corte(date(2026, 12, 10)) == "2026-12-11T03:00:00+00:00"


def test_rota_so_le_e_recusa_data_ruim(tmp_path):
    c = TestClient(create_app(tmp_path / "api.sqlite3"), base_url="http://127.0.0.1:8765")
    with c:
        erp = c.app.state.erp
        erp.command("seed", "demo.seed", {})
        _base(erp)
        r = c.get("/api/erp-local/inventory/values")
        assert r.status_code == 200, r.text
        assert r.json()["valores"]["dg1"] == "160.00"
        r = c.get("/api/erp-local/inventory/values", params={"ate": "2026-12-01"})
        assert r.status_code == 200 and r.json()["valores"]["dg2"] == "50.00"
        assert c.get("/api/erp-local/inventory/values", params={"ate": "01/12"}).status_code == 422


def test_atras_do_portao_so_admin_compras_e_o_davinci_leem(tmp_path, monkeypatch):
    """Revisão da M-1062: o valor é o custo médio da Compras, que o /state esconde de quem não tem
    a área Compras (access.STATE_AREAS["procurement"]). Quem só acompanha (usuário do DaVinci sem
    perfil aqui) e um perfil sem Compras recebem 403; admin, perfil com Compras e o ator do DaVinci
    (a Valuation, pela rede interna), 200."""
    from app.erp_local import access

    monkeypatch.setenv("ERP_TRUST_PROXY", "1")
    monkeypatch.setenv(access.ADMINS_ENV, "dono@x.com")
    c = TestClient(create_app(tmp_path / "api.sqlite3"), base_url="http://127.0.0.1:8765")
    rota = "/api/erp-local/inventory/values"
    with c:
        erp = c.app.state.erp
        erp.command("seed", "demo.seed", {})
        _base(erp)
        for quem, perfil in (("ana@x.com", "vendas"), ("ze@x.com", "estoque")):
            r = c.post(
                "/api/erp-local/commands",
                headers={"x-erp-local": "1", "x-erp-actor": "dono@x.com"},
                json={
                    "operation_key": "perfil-" + quem,
                    "kind": "access.user.save",
                    "payload": {"actor": quem, "profile": perfil, "active": True},
                },
            )
            assert r.status_code == 200, r.text

        def ler(ator, papel=None):
            cab = {"x-erp-actor": ator, **({"x-erp-role": papel} if papel else {})}
            return c.get(rota, headers=cab)

        # Quem só acompanha: usuário ativo do DaVinci sem perfil aqui (entra, não vê o valor).
        r = ler("pessoa@x.com", "user")
        assert r.status_code == 403 and r.json()["code"] == "access_denied"
        assert "valores" not in r.json()
        assert ler("ana@x.com").status_code == 403  # perfil Vendas: sem a área Compras
        assert ler("fora@x.com").status_code == 403  # desconhecido: nem entra
        assert c.get(rota).status_code == 403  # sem ator
        # Admin (do servidor ou do DaVinci), perfil com Compras e o próprio DaVinci leem.
        for ator, papel in (
            ("dono@x.com", None),
            ("chefe@x.com", "admin"),
            ("ze@x.com", None),
            (estoque_valores.ATOR_DAVINCI, "user"),
        ):
            r = ler(ator, papel)
            assert r.status_code == 200, (ator, r.text)
            assert r.json()["valores"]["dg1"] == "160.00"
        # A data ruim continua 422 para quem pode ler; quem não pode leva 403 antes.
        assert (
            c.get(rota, params={"ate": "01/12"}, headers={"x-erp-actor": "ze@x.com"}).status_code
            == 422
        )
        r = c.get(rota, params={"ate": "01/12"}, headers={"x-erp-actor": "ana@x.com"})
        assert r.status_code == 403
