"""M-957 (15/12/2026, Prévia 167): the ERP keeps the key of who did it (the gate's e-mail, or the
open_id of whoever has none) and shows the NAME, read from the copy's kind `usuarios`
(erp_local/quem_fez.py). People invented for the tests."""

# ruff: noqa: F811 - fixtures imported from the shared suites

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_access import OWNER, SELLER, client, grant, send  # noqa: F401
from test_order_situation import sale
from test_reference import capture
from test_store_sales_docs import keep_incomplete, observe, shown

from app.erp_local import (
    access,
    bling_compat,
    bling_mirror,
    cash_register,
    price_table,
    product_structures,
    quem_fez,
    recipient_capture,
)
from app.erp_local.api import create_app
from app.erp_local.core import ERPError
from app.erp_local.reference import FIELDS, ReferenceStore, validate_reference

ANA, SEM_EMAIL = "ana@x.com", "usuario:11111111-2222-4333-8444-555555555555"
USUARIOS = [
    {
        "id": "a0000000-0000-4000-8000-000000000001",
        "open_id": "email:ana@x.com",
        "email": "Ana@x.com",
        "nome": "Ana Márcia",
        "ativo": True,
    },
    {
        "id": "a0000000-0000-4000-8000-000000000002",
        "open_id": SEM_EMAIL,
        "email": "",
        "nome": "bruno",
        "ativo": True,
    },
    {
        "id": "a0000000-0000-4000-8000-000000000003",
        "open_id": "email:sem.nome@x.com",
        "email": "sem.nome@x.com",
        "nome": "",
        "ativo": True,
    },
    {
        "id": "a0000000-0000-4000-8000-000000000004",
        "open_id": "email:saiu@x.com",
        "email": "saiu@x.com",
        "nome": "Saiu",
        "ativo": False,
    },
    {
        "id": "a0000000-0000-4000-8000-000000000005",
        "open_id": "system:robo",
        "email": "robo@x.com",
        "nome": "Robô",
        "ativo": True,
    },
]


def copiar(erp, usuarios=USUARIOS):
    """The people alone in the copy (the rest of it has its own tests)."""
    ReferenceStore(erp)
    with erp.connection() as db:
        db.execute("DELETE FROM reference_rows WHERE kind='usuarios'")
        db.executemany(
            "INSERT INTO reference_rows(kind,id,data,search) VALUES ('usuarios',?,?,'')",
            [(u["id"], json.dumps(u)) for u in usuarios],
        )


@pytest.fixture
def com_nomes(erp):
    copiar(erp)
    return erp


# ---------------------------------------------------------------- the translation


@pytest.mark.parametrize(
    ("guardado", "mostrado"),
    [
        (ANA, "Ana Márcia"),
        (" ANA@X.COM ", "Ana Márcia"),
        ("email:ana@x.com", "Ana Márcia"),
        ("a0000000-0000-4000-8000-000000000001", "Ana Márcia"),
        (SEM_EMAIL, "bruno"),
        (SEM_EMAIL.upper(), "bruno"),
        ("usuario:a0000000-0000-4000-8000-000000000002", "bruno"),
        ("saiu@x.com", "Saiu"),
        # A person with no name, or with no user in DaVinci: the dash, never the e-mail.
        ("sem.nome@x.com", "—"),
        ("fora@x.com", "—"),
        ("usuario:99999999-2222-4333-8444-555555555555", "—"),
        # Not a person's key: as today.
        ("espelho do Bling", "espelho do Bling"),
        ("harry potter", "harry potter"),
        ("integração davinci", "integração davinci"),
        ("Compras: lote 12 @ SP", "Compras: lote 12 @ SP"),
        ("ERP", "ERP"),
        ("—", "—"),
        ("", ""),
        (None, None),
    ],
)
def test_a_chave_vira_o_nome_e_o_resto_passa_como_esta(com_nomes, guardado, mostrado):
    with com_nomes.connection() as db:
        assert quem_fez.tradutor(db)(guardado) == mostrado


def test_sem_a_copia_o_email_nao_aparece_e_a_leitura_e_uma_so(erp):
    with erp.connection() as db:
        assert quem_fez.tradutor(db)(ANA) == "—"
    copiar(erp, [*USUARIOS, {"id": "x"}])
    with erp.connection() as db:
        lidos = []
        db.set_trace_callback(lambda sql: lidos.append(sql) if "usuarios" in sql else None)
        quem = quem_fez.tradutor(db)
        assert quem("ERP") == "ERP" and lidos == [], "no person, no reading"
        assert [quem(ANA), quem(SEM_EMAIL), quem(ANA)] == ["Ana Márcia", "bruno", "Ana Márcia"]
        assert len(lidos) == 1


def test_a_copia_traz_os_usuarios_e_a_rota_por_area_nao_os_entrega(com_nomes):
    assert FIELDS["usuarios"] == {"id", "open_id", "email", "nome", "ativo"}
    sql = Path(quem_fez.__file__).with_name("reference.sql").read_text()
    assert "'usuarios',(SELECT coalesce(json_agg(t),'[]') FROM (" in sql
    assert "FROM davinci.users ORDER BY id" in sql and "password" not in sql
    data = {**capture(), "usuarios": USUARIOS}
    assert validate_reference(data)["usuarios"] == USUARIOS
    with pytest.raises(ERPError):
        validate_reference({**data, "usuarios": [{**USUARIOS[0], "password_hash": "x"}]})
    with pytest.raises(ERPError) as recusa:
        ReferenceStore(com_nomes).rows("usuarios")
    assert recusa.value.status == 404
    assert ReferenceStore(com_nomes).rows("equipes")["items"] == []


# ---------------------------------------------------------------- each screen


def test_a_painel_de_estoque_do_produto(com_nomes, tmp_path):
    erp = com_nomes
    chaves = [ANA, SEM_EMAIL, "fora@x.com", "harry potter", None]
    for i, _ in enumerate(chaves):
        erp.command(
            f"m{i}",
            "stock.post",
            {
                "sku": "demo.fone",
                "depot": "geral",
                "type": "E",
                "quantity": "1",
                "reason": "Entrada",
            },
        )
    with erp.connection() as db:
        db.executescript(bling_mirror.SCHEMA)
        ids = [
            r[0]
            for r in db.execute(
                "SELECT id FROM movements WHERE sku='demo.fone' ORDER BY id DESC LIMIT 5"
            )
        ][::-1]
        for i, (movimento, chave) in enumerate(zip(ids, chaves, strict=True), 1):
            db.execute(
                "INSERT INTO movement_orders(movement_id,number,quantity,source,shipped_at,note,"
                "who) VALUES (?,?,'1','entrada','2026-12-15T10:00:00+00:00','obs',?)",
                (movimento, f"E{i}", chave),
            )
    with TestClient(create_app(tmp_path / "test.sqlite3"), base_url="http://127.0.0.1:8765") as c:
        itens = c.get("/api/erp-local/stock-movements", params={"sku": "demo.fone"}).json()["items"]
    vistos = {m["numero"]: m["quem"] for item in itens for m in item["manuais"]}
    assert vistos == {"E1": "Ana Márcia", "E2": "bruno", "E3": "—", "E4": "harry potter", "E5": ""}
    with erp.connection() as db:
        guardado = [r[0] for r in db.execute("SELECT who FROM movement_orders ORDER BY number")]
    assert guardado == chaves, "what the ERP keeps does not change"


def test_b_historico_da_estrutura(com_nomes):
    erp = com_nomes
    for i, quem in enumerate((ANA, "equipe"), 1):
        erp.command(
            f"e{i}",
            "product.structure.save",
            {
                "sku": "demo.kit",
                "version": i - 1,
                "reason": "Receita conferida",
                "components": [{"sku": "demo.fone", "quantity": str(i)}],
            },
            actor=quem,
        )
    (kit,) = erp.snapshot(skus=["demo.kit"])["products"]
    history = kit["structure"]["history"]
    # Version 0 is the composition from before ("Base anterior" on the screen): no one.
    assert [h["data"].get("actor") for h in history] == ["equipe", "Ana Márcia", None]
    assert history[1]["data"]["reason"] == "Receita conferida"
    with erp.connection() as db:
        assert product_structures.history(db, "demo.kit") == history
        (guardado,) = db.execute(
            "SELECT data FROM product_structure_history WHERE sku='demo.kit' AND version=1"
        ).fetchone()
    assert json.loads(guardado)["actor"] == ANA


def test_c_corrigido_a_mao_do_pedido(com_nomes):
    observe(com_nomes, "D1", "paid")
    keep_incomplete(com_nomes, "D1")
    for nome, quem in (("Um", ANA), ("Dois", "fora@x.com"), ("Três", "Marco")):
        recipient_capture.correct(com_nomes, "ml", "conta", "D1", {"buyer": {"name": nome}}, quem)
    assert [e["actor"] for e in shown(com_nomes)["edits"]] == ["Marco", "—", "Ana Márcia"]
    with com_nomes.connection() as db:
        rows = db.execute("SELECT actor FROM native_order_recipient_edits ORDER BY id")
        assert [r[0] for r in rows] == [ANA, "fora@x.com", "Marco"]


def test_d_mudancas_de_custo_e_a_planilha(com_nomes):
    for versao, (custo, quem) in enumerate((("100", "ana"), ("120", ANA), ("70", "fora@x.com"))):
        com_nomes.command(
            f"c{versao}",
            "product.update",
            {"sku": "demo.aparelho", "version": versao, "data": {"cost_price": custo}},
            actor=quem,
        )
    with com_nomes.connection() as db:
        assert [r["actor"] for r in price_table.cost_changes(db)][:2] == ["—", "Ana Márcia"]
        planilha = price_table.cost_changes_csv(db)
        assert [r[0] for r in db.execute("SELECT actor FROM cost_changes ORDER BY id DESC")][
            :2
        ] == ["fora@x.com", ANA]
    assert [linha.split(";")[-1] for linha in planilha.splitlines()[-2:]] == ["Ana Márcia", "—"]
    assert "@" not in planilha


def test_e_ocorrencias_do_pedido_proprio(com_nomes):
    pedido = sale(com_nomes)
    com_nomes.command("o1", "order.compat_situation", {"id": pedido, "situation_id": 15}, actor=ANA)
    with com_nomes.connection() as db:
        assert [o["actor"] for o in bling_compat.occurrences(db, pedido)][0] == "Ana Márcia"
        assert ANA in {r[0] for r in db.execute("SELECT actor FROM order_occurrences")}


def test_e_controle_de_caixa_na_tela_e_no_impresso(com_nomes):
    erp = com_nomes
    aberto = {"register": "Balcão 1", "channel": "local", "store": "manual", "opening": "100"}
    caixa = erp.command("x1", "cash.open", aberto, actor=ANA)["id"]

    def caixas():
        with erp.connection() as db:
            return next(c for c in cash_register.snapshot(erp, db) if c["id"] == caixa)

    assert caixas()["data"]["opened_by"] == "Ana Márcia"
    mais = {"id": caixa, "amount": "50", "reference": "S1", "reason": "Troco"}
    erp.command(
        "x2", "cash.supply", {**mais, "version": caixas()["data"]["version"]}, actor=SEM_EMAIL
    )
    erp.command(
        "x3",
        "cash.close",
        {
            "id": caixa,
            "version": caixas()["data"]["version"],
            "counted": {"cash": "150"},
            "reason": "",
        },
        actor="fora@x.com",
    )
    visto = caixas()
    assert "@x.com" not in json.dumps(visto) and "usuario:" not in json.dumps(visto)
    assert visto["operations"][0]["data"]["reference"] == "S1"
    with erp.connection() as db:
        impresso = cash_register.print_html(erp, db, caixa)
        guardado = json.loads(
            db.execute("SELECT data FROM cash_sessions WHERE id=?", (caixa,)).fetchone()[0]
        )
    assert "Operador da abertura: Ana Márcia<" in impresso and "@" not in impresso
    # Writing again (the close above) kept the key, never the name.
    assert guardado["opened_by"] == ANA and "Ana Márcia" not in json.dumps(
        guardado, ensure_ascii=False
    )


def test_operacoes_confirmadas_pelo_nome(com_nomes):
    entrada = {
        "sku": "demo.fone",
        "depot": "geral",
        "type": "E",
        "quantity": "1",
        "reason": "Entrada",
    }
    com_nomes.command("ev1", "stock.post", entrada, actor=ANA)
    assert com_nomes.snapshot()["events"][0]["actor"] == "Ana Márcia"
    with com_nomes.connection() as db:
        assert db.execute("SELECT actor FROM events WHERE operation_key='ev1'").fetchone()[0] == ANA


# ---------------------------------------------------------------- f) Usuários e perfis


def test_f_usuarios_e_perfis_mostra_e_escolhe_pelo_nome_e_grava_a_chave(client):
    copiar(client.app.state.erp)
    grant(client, SELLER, "vendas")  # SELLER = ana@x.com
    grant(client, "fora@x.com", "estoque")
    grant(client, "saiu@x.com", "estoque")
    dono = client.get("/api/erp-local/state", headers={"x-erp-actor": OWNER}).json()
    assert [(u["nome"], u["actor"], u["profile"]) for u in dono["access"]["users"]] == [
        ("Ana Márcia", "ana@x.com", "vendas"),
        ("Saiu", "saiu@x.com", "estoque"),
        ("—", "fora@x.com", "estoque"),
    ]
    # Who can be chosen: the active ones with a name and who is already in the list; never a robot.
    assert dono["access"]["pessoas"] == [
        {"chave": "ana@x.com", "nome": "Ana Márcia"},
        {"chave": SEM_EMAIL, "nome": "bruno"},
        {"chave": "saiu@x.com", "nome": "Saiu"},
    ]
    # Whoever has no e-mail is saved by the code the gate sends, and gets in with it.
    grant(client, SEM_EMAIL, "vendas")
    with client.app.state.erp.connection() as db:
        assert access.who(db, SEM_EMAIL)["profile"] == "vendas"
        assert [r[0] for r in db.execute("SELECT actor FROM access_users ORDER BY actor")] == [
            "ana@x.com",
            "fora@x.com",
            "saiu@x.com",
            SEM_EMAIL,
        ]
    # A person who is not an administrator receives no list of people.
    vendedora = client.get("/api/erp-local/state", headers={"x-erp-actor": SELLER}).json()
    assert vendedora["access"]["pessoas"] == [] and vendedora["access"]["users"] == []
    assert "@" not in json.dumps(vendedora["access"])


def test_o_acesso_de_ninguem_muda_com_os_nomes(client):
    """Who gets in is decided by the key, with or without the copy of the people."""
    grant(client, SELLER, "vendas")
    antes = client.get("/api/erp-local/state", headers={"x-erp-actor": SELLER}).json()["me"]
    copiar(client.app.state.erp)
    depois = client.get("/api/erp-local/state", headers={"x-erp-actor": SELLER}).json()["me"]
    assert depois == antes == {**antes, "actor": SELLER, "profile": "vendas", "admin": False}
    for nome in ("Ana Márcia", "Ana"):
        with client.app.state.erp.connection() as db:
            assert access.who(db, nome) is None, "a name is never a key"
    recusa = send(client, "bruno", "n1", "category.save", {"name": "X"})
    assert recusa.status_code == 403
