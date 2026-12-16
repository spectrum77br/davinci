"""M-508 (05/12/2026): Estoque › Produtos 2, ficha do produto — o Formato de Simples para Composto.

O administrador troca pela ficha (product.to_kit, que grava pelo _structure_replace com o motivo
"Troca de Formato pela ficha"); as peças vêm do código (as partes do "+", Qtde 1, a repetida
somada). E a trava: Simples com "+" no código é recusado ao criar, ao copiar e ao trocar o código
("Código com + só pode ser Composto."), menos no POST /produtos com formato E (o robô de kits cria
e grava as peças depois).

Banco SQLite temporário, sem rede. Os produtos são de teste: os 5 kits reais (M-509) não mudam
aqui. O Simples com "+" de antes da trava é gravado direto na tabela, como a carga do Bling
(catalog_follow, initial_load) fez.
"""

import json
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from test_core import run

from app.erp_local import access, catalog_follow, consulta, estoque_proprio, product_actions
from app.erp_local.api import create_app
from app.erp_local.core import ERPError, LocalERP

REASON = "Troca de Formato pela ficha"
PLUS = "Código com + só pode ser Composto."
STOCK = (
    "Para virar Composto, o estoque deste produto precisa estar zerado ({}). "
    "Lance a Saída antes; se forem kits montados, dê Entrada nas peças."
)
RESERVED = (
    "Este produto tem {} reservado em pedido ({}). "
    "Para virar Composto, a reserva precisa estar zerada."
)
LOCAL = {"X-ERP-Local": "1"}
OWNER, SELLER = "dono@x.com", "ana@x.com"


def legacy(erp, sku, name="Kit marcado como Simples"):
    """Um Simples com "+" de antes da trava (a carga do Bling grava direto, sem product.create)."""
    with erp.connection() as db:
        db.execute("INSERT INTO products VALUES (?,?,?,?)", (sku, name, "simple", "[]"))


def part(erp, sku, units=0):
    run(erp, "product.create", {"sku": sku, "name": "Peça " + sku})
    if units:
        run(
            erp,
            "stock.post",
            {"sku": sku, "depot": "geral", "type": "E", "quantity": str(units), "reason": "teste"},
        )


def one(sku, quantity="1"):
    return {"sku": sku, "quantity": quantity}


def to_kit(erp, sku, components, version=0, key=None):
    return run(
        erp, "product.to_kit", {"sku": sku, "version": version, "components": components}, key
    )


def product(erp, sku):
    return next(p for p in erp.snapshot()["products"] if p["sku"] == sku)


def plan(erp, sku):
    return product_actions.to_kit_plan(erp, sku)


def unchanged(erp, sku):
    """Nada mudou: continua Simples, sem estrutura nem histórico dela."""
    found = product(erp, sku)
    assert found["kind"] == "simple" and found["components"] == []
    assert found["structure"]["version"] == 0 and "history" not in found["structure"]


def tags(erp, *names):
    """A lista de Cadastros › Tag de envio que o robô guarda no ERP (tags_envio.atualizar)."""
    from app.erp_local import tags_envio

    with erp.connection() as db:
        db.execute(tags_envio.TABLE)
        db.execute(
            "INSERT OR REPLACE INTO envio_tags VALUES (1,?,?)",
            (json.dumps(list(names)), "2026-12-05T12:00:00+00:00"),
        )


def category(erp, sku, name):
    identifier = run(erp, "category.save", {"data": {"name": name}})["id"]
    run(
        erp,
        "category.assign",
        {"items": [{"sku": sku, "version": 0, "category_id": identifier}]},
    )


def refused(call, *args, **kwargs):
    with pytest.raises(ERPError) as error:
        call(*args, **kwargs)
    return error.value.message


# ---- (a) a troca


def test_a_simple_x1_x2_without_stock_turns_kit_with_the_parts_of_the_code(erp):
    part(erp, "x1", 7)
    part(erp, "x2", 3)
    legacy(erp, "x1+x2")
    shown = plan(erp, "x1+x2")
    assert shown == {
        "sku": "x1+x2",
        "version": 0,
        "components": [one("x1"), one("x2")],
        "refusal": None,
    }
    done = to_kit(erp, "x1+x2", shown["components"])
    assert done["kind"] == "kit" and done["external_writes"] is False
    kit = product(erp, "x1+x2")
    assert kit["kind"] == "kit"
    assert [(c["sku"], float(c["quantity"])) for c in kit["components"]] == [
        ("x1", 1.0),
        ("x2", 1.0),
    ]
    # O histórico da estrutura: a versão 0 (como era) e a 1, com o motivo.
    history = kit["structure"]["history"]
    assert [h["version"] for h in history] == [1, 0]
    assert history[0]["data"]["reason"] == REASON and kit["structure"]["reason"] == REASON
    assert history[1]["data"]["components"] == []
    # Disponível = o menor saldo das peças (x1 7, x2 3).
    geral = next(b for b in kit["balances"] if b["depot"] == "geral")
    assert float(geral["available"]) == 3
    # A pessoa escolheu as peças aqui: a leitura do Bling não as troca.
    with erp.connection() as db:
        assert catalog_follow.kept(db, "x1+x2", "structure")
    # Nenhum saldo foi lançado nas peças.
    assert (
        float(next(b for b in product(erp, "x1")["balances"] if b["depot"] == "geral")["physical"])
        == 7
    )


def test_the_same_send_again_is_replayed_and_a_kit_does_not_turn_again(erp):
    part(erp, "x1")
    part(erp, "x2")
    legacy(erp, "x1+x2")
    first = to_kit(erp, "x1+x2", [one("x1"), one("x2")], key="m508-a")
    again = to_kit(erp, "x1+x2", [one("x1"), one("x2")], key="m508-a")
    assert first["replayed"] is False and again["replayed"] is True
    assert [h["version"] for h in product(erp, "x1+x2")["structure"]["history"]] == [1, 0]
    message = refused(to_kit, erp, "x1+x2", [one("x1"), one("x2")], version=1)
    assert message == "O produto já é Composto."
    assert plan(erp, "x1+x2")["refusal"] == "O produto já é Composto."


def test_the_fechar_of_the_ficha_saves_the_rest_after_the_switch_with_the_version_read_before(erp):
    """O Fechar com a troca e outro campo mexido: product.to_kit e depois o product.update, com a
    versão do cadastro lida ao abrir (a troca não mexe nela)."""
    part(erp, "x1")
    part(erp, "x2")
    legacy(erp, "x1+x2")
    to_kit(erp, "x1+x2", [one("x1"), one("x2", "2")])
    run(erp, "product.update", {"sku": "x1+x2", "version": 0, "data": {"cost_price": "50"}})
    kit = product(erp, "x1+x2")
    assert kit["kind"] == "kit" and kit["details"]["version"] == 1
    assert [(c["sku"], float(c["quantity"])) for c in kit["components"]] == [
        ("x1", 1.0),
        ("x2", 2.0),
    ]


# ---- (b) (c) (d) as recusas, com nada mudando


def test_b_with_stock_the_sentence_says_how_much_and_where_and_nothing_changes(erp):
    tags(erp, ".cd", ".sp")
    part(erp, "x1.sp")
    part(erp, "x2.sp")
    legacy(erp, "x1.sp+x2.sp")
    part_stock = {"sku": "x1.sp+x2.sp", "depot": "geral", "type": "E", "reason": "teste"}
    run(erp, "stock.post", {**part_stock, "quantity": "5"})
    expected = STOCK.format("5 em .sp")
    assert plan(erp, "x1.sp+x2.sp") == {
        "sku": "x1.sp+x2.sp",
        "version": 0,
        "components": [],
        "refusal": expected,
    }
    assert refused(to_kit, erp, "x1.sp+x2.sp", [one("x1.sp"), one("x2.sp")]) == expected
    unchanged(erp, "x1.sp+x2.sp")
    assert float(product(erp, "x1.sp+x2.sp")["balances"][0]["physical"]) == 5


def test_b_the_luggage_without_tag_in_the_code_says_cd_and_without_tags_sem_tag(erp):
    # O caso do pedido: b113.20+a075+bp003+a076, Mala Kit, sem tag no código: a tag padrão da mala.
    code = "b113.20+a075+bp003+a076"
    for sku in code.split("+"):
        part(erp, sku)
    legacy(erp, code, "Mala Sinal P8 tamanho 20 + Acessórios")
    category(erp, code, "Mala Kit")
    run(
        erp,
        "stock.post",
        {"sku": code, "depot": "geral", "type": "E", "quantity": "150", "reason": "t"},
    )
    # Sem a lista de tags guardada: "sem tag" (M-508 revisão: nunca o nome do depósito).
    assert plan(erp, code)["refusal"] == STOCK.format("150 sem tag")
    tags(erp, ".cd", ".ci", ".sp")
    assert plan(erp, code)["refusal"] == STOCK.format("150 em .cd")
    # Saldo zerado (a Saída): as 4 peças, Qtde 1.
    run(
        erp,
        "stock.post",
        {"sku": code, "depot": "geral", "type": "S", "quantity": "150", "reason": "t"},
    )
    assert plan(erp, code)["components"] == [one(s) for s in code.split("+")]
    to_kit(erp, code, plan(erp, code)["components"])
    assert product(erp, code)["kind"] == "kit"


def test_b_c_a_code_without_tag_says_sem_tag_and_never_the_name_of_the_depot(erp):
    """M-508 (revisão, 05/12/2026): na produção o depósito geral se chama "Saldo agregado de
    origem"; a frase do código sem tag (nem categoria de mala ou eletro) diz "sem tag"."""
    tags(erp, ".cd", ".ci", ".dv", ".pi", ".ra", ".sp")
    with erp.connection() as db:
        db.execute("UPDATE deposits SET name='Saldo agregado de origem' WHERE id='geral'")
    part(erp, "x1")
    part(erp, "x2")
    legacy(erp, "x1+x2")
    run(
        erp,
        "stock.post",
        {"sku": "x1+x2", "depot": "geral", "type": "E", "quantity": "5", "reason": "t"},
    )
    expected = STOCK.format("5 sem tag")
    assert plan(erp, "x1+x2")["refusal"] == expected
    assert refused(to_kit, erp, "x1+x2", [one("x1"), one("x2")]) == expected
    assert "Saldo agregado" not in expected
    unchanged(erp, "x1+x2")
    # A reserva, também sem tag.
    legacy(erp, "x1+x2+x1")
    with erp.connection() as db:
        db.execute("INSERT INTO balances VALUES ('x1+x2+x1','geral','0','3')")
    assert plan(erp, "x1+x2+x1")["refusal"] == RESERVED.format("3", "sem tag")
    unchanged(erp, "x1+x2+x1")


def test_c_with_a_reservation_it_is_refused_and_nothing_changes(erp):
    tags(erp, ".cd", ".sp")
    part(erp, "x1.sp")
    part(erp, "x2.sp")
    legacy(erp, "x1.sp+x2.sp")
    # O espelho do Bling copia saldo e reserva assim: reserva sem estoque físico.
    with erp.connection() as db:
        db.execute("INSERT INTO balances VALUES ('x1.sp+x2.sp','geral','0','2')")
    expected = RESERVED.format("2", ".sp")
    assert plan(erp, "x1.sp+x2.sp")["refusal"] == expected
    assert refused(to_kit, erp, "x1.sp+x2.sp", [one("x1.sp"), one("x2.sp")]) == expected
    unchanged(erp, "x1.sp+x2.sp")


def test_d_a_part_of_another_kit_does_not_turn_composto(erp):
    part(erp, "x1")
    part(erp, "x2")
    legacy(erp, "x1+x2")
    run(
        erp,
        "product.create",
        {
            "sku": "k1",
            "name": "Kit que usa o x1+x2",
            "kind": "kit",
            "components": [one("x1+x2"), one("demo.fone")],
        },
    )
    expected = "Este produto é peça do kit k1 e não pode virar Composto."
    assert plan(erp, "x1+x2")["refusal"] == expected
    assert refused(to_kit, erp, "x1+x2", [one("x1"), one("x2")]) == expected
    unchanged(erp, "x1+x2")


# ---- (h) as peças do código


def test_h_a_repeated_part_is_one_line_with_the_quantity_summed(erp):
    part(erp, "x1", 9)
    part(erp, "x2", 4)
    legacy(erp, "x1+x1+x2")
    assert plan(erp, "x1+x1+x2")["components"] == [one("x1", "2"), one("x2", "1")]
    to_kit(erp, "x1+x1+x2", [one("x1", "2"), one("x2", "1")])
    kit = product(erp, "x1+x1+x2")
    assert [(c["sku"], float(c["quantity"])) for c in kit["components"]] == [
        ("x1", 2.0),
        ("x2", 1.0),
    ]
    assert float(next(b for b in kit["balances"] if b["depot"] == "geral")["available"]) == 4


def test_h_a_part_that_does_not_exist_or_is_inactive_stops_the_change(erp):
    part(erp, "x1")
    legacy(erp, "x1+zz")
    expected = "A peça zz não existe no cadastro."
    assert plan(erp, "x1+zz")["refusal"] == expected
    # Nunca um kit com menos peças que o código: nem mandando só a que existe.
    assert refused(to_kit, erp, "x1+zz", [one("x1")]) == expected
    unchanged(erp, "x1+zz")
    part(erp, "x3")
    run(erp, "product.update", {"sku": "x3", "version": 0, "data": {"status": "inactive"}})
    legacy(erp, "x1+x3")
    assert plan(erp, "x1+x3")["refusal"] == "A peça x3 não existe no cadastro."
    unchanged(erp, "x1+x3")


def test_h_the_parts_are_found_without_minding_capitals_and_none_of_the_code_may_leave(erp):
    part(erp, "x1")
    part(erp, "x2")
    part(erp, "x3")
    legacy(erp, "X1+x2")
    assert plan(erp, "X1+x2")["components"] == [one("x1"), one("x2")]
    message = refused(to_kit, erp, "X1+x2", [one("x1")])
    assert message == "A peça x2 do código precisa ficar na Estrutura."
    unchanged(erp, "X1+x2")
    # Editável como qualquer kit: Qtde mudada e uma peça a mais.
    to_kit(erp, "X1+x2", [one("x1", "2"), one("x2"), one("x3")])
    assert [(c["sku"], float(c["quantity"])) for c in product(erp, "X1+x2")["components"]] == [
        ("x1", 2.0),
        ("x2", 1.0),
        ("x3", 1.0),
    ]


def test_a_service_or_a_deleted_product_does_not_turn(erp):
    run(erp, "product.create", {"sku": "srv.1", "name": "Serviço", "kind": "service"})
    assert plan(erp, "srv.1")["refusal"] == "Serviço não vira Composto."
    part(erp, "x1")
    part(erp, "x2")
    legacy(erp, "x1+x2")
    run(erp, "product.delete", {"items": [{"sku": "x1+x2", "version": 0}]})
    assert plan(erp, "x1+x2")["refusal"] == "Restaure o produto antes de editar."


# ---- (f) Composto não volta a Simples


def test_f_a_composto_does_not_go_back_to_simple(erp):
    assert plan(erp, "demo.kit")["refusal"] == "O produto já é Composto."
    with pytest.raises(ERPError):
        run(erp, "product.update", {"sku": "demo.kit", "version": 0, "data": {}, "type": "product"})
    assert product(erp, "demo.kit")["kind"] == "kit"


# ---- (g) a trava: Simples com "+" no código


def test_g_product_create_refuses_a_simple_with_plus_and_accepts_the_kit(erp):
    assert refused(run, erp, "product.create", {"sku": "a+b", "name": "ab"}) == PLUS
    message = refused(run, erp, "product.create", {"sku": "a+b", "name": "ab", "kind": "simple"})
    assert message == PLUS
    with erp.connection() as db:
        assert not db.execute("SELECT 1 FROM products WHERE sku='a+b'").fetchone()
    run(
        erp,
        "product.create",
        {
            "sku": "demo.aparelho+demo.fone",
            "name": "Kit",
            "kind": "kit",
            "components": [one("demo.aparelho"), one("demo.fone")],
        },
    )
    assert product(erp, "demo.aparelho+demo.fone")["kind"] == "kit"


def test_g_copy_and_clone_refuse_a_simple_with_plus(erp, monkeypatch):
    monkeypatch.setenv(estoque_proprio.ENV, "0")
    tag_list = [".cd", ".sp"]
    part(erp, "x1.cd")
    part(erp, "x2.cd")
    legacy(erp, "x1.cd+x2.cd")
    # Copiar produto (Produtos 2 › Incluir) saiu na M-741 (10/12/2026): o comando só recusa.
    preview = {"sku": "x1.cd+x2.cd", "tag": ".sp", "tags": tag_list}
    assert refused(run, erp, "product.tag_copy", preview) == estoque_proprio.COPIAR_SAIU
    with erp.connection() as db:
        assert not db.execute("SELECT 1 FROM products WHERE sku LIKE '%.sp'").fetchone()
    # Clonar para um código com "+".
    message = refused(
        run, erp, "product.clone", {"sku": "demo.fone", "new_sku": "c+d", "name": "Clone"}
    )
    assert message == PLUS


def test_g_changing_the_code_of_a_simple_to_one_with_plus_is_refused(erp, monkeypatch):
    monkeypatch.setenv(estoque_proprio.ENV, "0")
    message = refused(run, erp, "product.rename", {"from": "demo.fone", "to": "demo.fone+a1"})
    assert message == PLUS
    run(erp, "product.rename", {"from": "demo.fone", "to": "demo.fone2"})
    # O kit pode ter "+" no código novo.
    run(erp, "product.rename", {"from": "demo.kit", "to": "demo.aparelho+demo.fone2"})
    assert product(erp, "demo.aparelho+demo.fone2")["kind"] == "kit"


def test_g_bling_api_post_produtos_refuses_plus_only_when_the_format_is_not_e(erp, monkeypatch):
    from app.erp_local.bling_compat import TOKEN_ENV

    monkeypatch.setenv(TOKEN_ENV, "synthetic-compat-token")
    http = TestClient(
        create_app(erp.database), base_url="http://127.0.0.1:8765", raise_server_exceptions=False
    )
    headers = {"Authorization": "Bearer synthetic-compat-token"}
    base = "/api/erp-local/bling/v3/produtos"
    for body in (
        {"codigo": "s1+s2", "nome": "Simples", "formato": "S"},
        {"codigo": "s1+s2", "nome": "Sem formato"},
    ):
        answer = http.post(base, json=body, headers=headers)
        assert 400 <= answer.status_code < 500, answer.text
        assert PLUS in answer.text
    with erp.connection() as db:
        assert not db.execute("SELECT 1 FROM products WHERE sku='s1+s2'").fetchone()
    # Formato E sem as peças: aceito (o robô de kits grava a estrutura em seguida).
    created = http.post(
        base,
        json={"codigo": "demo.aparelho+demo.fone", "nome": "Kit", "formato": "E"},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    assert product(erp, "demo.aparelho+demo.fone")["kind"] == "simple"
    listed = {p["codigo"]: p["id"] for p in http.get(base, headers=headers).json()["data"]}
    structure = http.put(
        f"{base}/estruturas/{created.json()['data']['id']}",
        json={
            "tipoEstoque": "V",
            "lancamentoEstoque": "P",
            "componentes": [
                {"produto": {"id": listed["demo.aparelho"]}, "quantidade": 1},
                {"produto": {"id": listed["demo.fone"]}, "quantidade": 1},
            ],
        },
        headers=headers,
    )
    assert structure.status_code < 300, structure.text
    assert product(erp, "demo.aparelho+demo.fone")["kind"] == "kit"


# ---- (e) só o administrador, pela rota da tela


@pytest.fixture
def gate(tmp_path, monkeypatch):
    monkeypatch.setenv("ERP_TRUST_PROXY", "1")
    monkeypatch.setenv(access.ADMINS_ENV, OWNER)
    monkeypatch.delenv(consulta.ENV, raising=False)
    database = tmp_path / "api.sqlite3"
    local = LocalERP(database)
    local.command("seed", "demo.seed", {})
    part(local, "x1", 4)
    part(local, "x2", 6)
    legacy(local, "x1+x2")
    return local, TestClient(create_app(database), base_url="http://127.0.0.1:8765")


def send(client, actor, kind, payload, role=None):
    headers = {**LOCAL, "x-erp-actor": actor, **({"x-erp-role": role} if role else {})}
    return client.post(
        "/api/erp-local/commands",
        headers=headers,
        json={"operation_key": str(uuid4()), "kind": kind, "payload": payload},
    )


def test_e_only_the_administrator_changes_the_format_and_anyone_reads_the_preview(gate):
    erp, client = gate
    granted = send(
        client, OWNER, "access.user.save", {"actor": SELLER, "profile": "estoque", "active": True}
    )
    assert granted.status_code == 200, granted.text
    preview = client.get(
        "/api/erp-local/products/x1%2Bx2/formato-composto", headers={"x-erp-actor": SELLER}
    )
    assert preview.status_code == 200
    assert preview.json() == {
        "sku": "x1+x2",
        "version": 0,
        "components": [one("x1"), one("x2")],
        "refusal": None,
    }
    payload = {"sku": "x1+x2", "version": 0, "components": [one("x1"), one("x2")]}
    # Perfil com Cadastros, mas não administrador: o servidor recusa.
    denied = send(client, SELLER, "product.to_kit", payload)
    assert denied.status_code == 403 and denied.json()["code"] == "access_denied"
    # Usuário do DaVinci que não é admin, sem perfil aqui: também.
    assert send(client, "ze@x.com", "product.to_kit", payload, role="user").status_code == 403
    unchanged(erp, "x1+x2")
    # O administrador (do ERP ou do DaVinci) troca.
    done = send(client, "eduardo@x.com", "product.to_kit", payload, role="admin")
    assert done.status_code == 200, done.text
    kit = product(erp, "x1+x2")
    # M-957: the base keeps the key; the history shows the name ("—": no such user in the copy).
    assert kit["kind"] == "kit" and kit["structure"]["history"][0]["data"]["actor"] == "—"
    with erp.connection() as db:
        salvo = db.execute("SELECT data FROM product_structures WHERE sku='x1+x2'").fetchone()[0]
    assert json.loads(salvo)["actor"] == "eduardo@x.com"


def test_g_the_lock_cannot_be_skipped_by_a_command_sent_from_outside(gate):
    """M-508 (revisão, 05/12/2026): o aviso do formato E (product_actions.parts_pending) não é campo
    do product.create. Mandado à mão pelo /api/erp-local/commands, nem quem tem Cadastros nem o
    administrador grava um Simples com "+"."""
    erp, client = gate
    granted = send(
        client, OWNER, "access.user.save", {"actor": SELLER, "profile": "estoque", "active": True}
    )
    assert granted.status_code == 200, granted.text
    plain = send(client, SELLER, "product.create", {"sku": "a+b", "name": "ab"})
    assert plain.status_code == 422 and plain.json() == {"code": "plus_simple", "message": PLUS}
    for actor in (SELLER, OWNER):
        for flag in (True, 1, "sim"):
            sent = send(
                client,
                actor,
                "product.create",
                {"sku": "a+b", "name": "ab", "parts_pending": flag},
            )
            assert sent.status_code == 422, sent.text
            assert sent.json()["code"] == "unsupported_fields"
    with erp.connection() as db:
        assert not db.execute("SELECT 1 FROM products WHERE sku='a+b'").fetchone()
    # O aviso não sobra ligado depois do bloco (nem vaza para o comando seguinte).
    with product_actions.parts_pending():
        assert product_actions.PARTS_PENDING.get() is True
    assert product_actions.PARTS_PENDING.get() is False
    assert send(client, OWNER, "product.create", {"sku": "c+d", "name": "cd"}).status_code == 422


def test_e_the_change_is_accepted_in_modo_consulta(gate, monkeypatch):
    erp, client = gate
    monkeypatch.setenv(consulta.ENV, "1")
    assert (
        "product.to_kit"
        in client.get("/api/erp-local/state", headers={"x-erp-actor": OWNER}).json()["consulta"][
            "commands"
        ]
    )
    payload = {"sku": "x1+x2", "version": 0, "components": [one("x1"), one("x2")]}
    done = send(client, OWNER, "product.to_kit", payload)
    assert done.status_code == 200, done.text
    assert product(erp, "x1+x2")["kind"] == "kit"
    # A recusa chega à tela com a frase.
    legacy(erp, "x1+x2+x9")
    refusal = send(
        client,
        OWNER,
        "product.to_kit",
        {"sku": "x1+x2+x9", "version": 0, "components": [one("x1")]},
    )
    assert refusal.status_code == 409
    assert refusal.json() == {
        "code": "structure_product",
        "message": "A peça x9 não existe no cadastro.",
    }
