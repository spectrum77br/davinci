"""M-973 (Prévia 172, dono 16/12/2026: "Tudo liberado"): Financeiro › Contas › Pagar e Receber pelos
grupos, com uma caixinha por aba (`financeiro_pagar` e `financeiro_receber`).

- Ver: a lista (com o PIX do fornecedor na Pagar), a prévia, a bolinha (só a Pagar), a lista do
  cadastro que a janela lê (Fornecedor = Pagar, Cliente = Receber) e os centros de custo;
- Editar: incluir, editar, Pago e desfazer o Pago (só na Pagar);
- Excluir: excluir uma e várias;
- o aviso de vencimento das contas a pagar chega também a quem vê a Pagar (alerta pessoal).

Incluir, editar e excluir o cadastro (Fornecedor/Cliente) e o centro de custo continuam só do
administrador. A IA do Gerentão (sem PIX, Pago bloqueado) fica em tests/test_gerente_api.py.
Só dados de teste."""

from datetime import date, timedelta
from uuid import uuid4

from sqlalchemy import delete, select

from app.models import Alert, Company, ContaAReceber, Fatura, UserRole, UserStatus
from app.models.centro_custo import CentroCusto
from app.models.financeiro_contas import FinanceiroAgente, FinanceiroCategoria, FinanceiroConta
from app.services import contas_acesso
from tests import financeiro_categoria_apoio as cat_apoio

PAGAR = "/api/financeiro/contas/pagar"
RECEBER = "/api/financeiro/contas/receber"
CONTAGEM = "/api/financeiro/contas/vencendo-count"
VER = {"view": True}
EDITAR = {"view": True, "edit": True}
TUDO = {"view": True, "edit": True, "delete": True}


async def _base(db) -> dict:
    for modelo in (FinanceiroConta, FinanceiroAgente, ContaAReceber, Fatura):
        await db.execute(delete(modelo))
    await db.execute(delete(FinanceiroCategoria).where(FinanceiroCategoria.nome == "Teste M973"))
    forn = FinanceiroAgente(
        papel="fornecedor", nome="Fornecedor M973", forma_pagamento="pix", chave_pix="pix@teste"
    )
    cli = FinanceiroAgente(papel="cliente", nome="Cliente M973")
    centro = CentroCusto(nome=f"Centro M973 {uuid4().hex[:6]}")
    # M-1102: a conta incluída à mão pede Empresa e Categoria ("fora do resultado": as duas abas).
    empresa = Company(razao_social="EMPRESA TESTE M973 LTDA", apelido=f"m973-{uuid4().hex[:6]}")
    categoria = FinanceiroCategoria(
        nome="Teste M973", tipo_id=await cat_apoio.tipo_id(db, "fora_resultado")
    )
    db.add_all([forn, cli, centro, empresa, categoria])
    await db.commit()
    return {
        "forn": str(forn.id),
        "cli": str(cli.id),
        "centro": str(centro.id),
        "empresa": str(empresa.id),
        "categoria": str(categoria.id),
    }


def _conta(b: dict, papel: str = "forn", **extra) -> dict:
    return {
        "company_id": b["empresa"],
        "categoria_id": b["categoria"],
        "agente_id": b[papel],
        "centro_custo_id": b["centro"],
        "vencimento": "2027-01-10",
        "valor": "10.00",
        **extra,
    }


async def _como(make_user, auth_as, **permissoes):
    auth_as(await make_user(role=UserRole.USER, permissions=permissoes))


async def test_so_ver_a_pagar(client, db, make_user, auth_as):
    b = await _base(db)
    auth_as(await make_user(role=UserRole.ADMIN))
    (conta,) = (await client.post(PAGAR, json=_conta(b))).json()
    (receber,) = (await client.post(RECEBER, json=_conta(b, "cli"))).json()

    await _como(make_user, auth_as, financeiro_pagar=VER)
    r = await client.get(PAGAR)
    assert r.status_code == 200, r.text
    (linha,) = r.json()
    # "Tudo liberado": quem vê a Pagar vê o PIX do fornecedor, como o administrador.
    assert linha["id"] == conta["id"] and linha["pagamento"]["chave_pix"] == "pix@teste"
    assert (await client.post(f"{PAGAR}/previa", json=_conta(b))).status_code == 200
    assert (await client.get(CONTAGEM)).status_code == 200
    # Só ver: nada grava.
    for metodo, url, corpo in (
        ("POST", PAGAR, _conta(b)),
        ("PATCH", f"{PAGAR}/{conta['id']}", {"observacao": "x"}),
        ("POST", f"{PAGAR}/{conta['id']}/pago", {"pago_em": "2026-12-16"}),
        ("DELETE", f"{PAGAR}/{conta['id']}/pago", None),
        ("DELETE", f"{PAGAR}/{conta['id']}", None),
        ("POST", f"{PAGAR}/excluir-varios", {"ids": [conta["id"]]}),
        # A outra aba, nem para ver.
        ("GET", RECEBER, None),
        ("POST", f"{RECEBER}/previa", _conta(b, "cli")),
        ("PATCH", f"{RECEBER}/{receber['id']}", {"observacao": "x"}),
    ):
        r = await client.request(metodo, url, json=corpo)
        assert r.status_code == 403, (metodo, url, r.status_code, r.text)
        d = r.json()["detail"]
        assert d["code"] == "forbidden" and d["resource"] in contas_acesso.CHAVES, d
    assert len((await db.scalars(select(FinanceiroConta))).all()) == 2


async def test_editar_e_excluir_pela_caixinha(client, db, make_user, auth_as):
    b = await _base(db)
    await _como(make_user, auth_as, financeiro_pagar=EDITAR)
    r = await client.post(PAGAR, json=_conta(b, observacao="Peça"))
    assert r.status_code == 201, r.text
    (conta,) = r.json()
    r = await client.patch(f"{PAGAR}/{conta['id']}", json={"observacao": "Peça 2"})
    assert r.status_code == 200 and r.json()["observacao"] == "Peça 2", r.text
    r = await client.post(f"{PAGAR}/{conta['id']}/pago", json={"pago_em": "2026-12-16"})
    assert r.status_code == 200 and r.json()["pago_em"] == "2026-12-16", r.text
    r = await client.delete(f"{PAGAR}/{conta['id']}/pago")
    assert r.status_code == 200 and r.json()["pago_em"] is None, r.text
    # Sem o Excluir: a lixeira e a de várias recusam.
    assert (await client.delete(f"{PAGAR}/{conta['id']}")).status_code == 403
    r = await client.post(f"{PAGAR}/excluir-varios", json={"ids": [conta["id"]]})
    assert r.status_code == 403
    # Receber continua fechada (outra caixinha).
    assert (await client.post(RECEBER, json=_conta(b, "cli"))).status_code == 403

    await _como(make_user, auth_as, financeiro_pagar=TUDO)
    assert (await client.delete(f"{PAGAR}/{conta['id']}")).status_code == 204
    (outra,) = (await client.post(PAGAR, json=_conta(b))).json()
    r = await client.post(f"{PAGAR}/excluir-varios", json={"ids": [outra["id"]]})
    assert r.status_code == 200 and r.json()["recusados"] == [], r.text
    assert (await db.scalars(select(FinanceiroConta))).all() == []


async def test_so_a_receber(client, db, make_user, auth_as):
    b = await _base(db)
    auth_as(await make_user(role=UserRole.ADMIN))
    (pagar,) = (await client.post(PAGAR, json=_conta(b))).json()

    await _como(make_user, auth_as, financeiro_receber=TUDO)
    r = await client.post(RECEBER, json=_conta(b, "cli"))
    assert r.status_code == 201, r.text
    (conta,) = r.json()
    assert (await client.get(RECEBER)).status_code == 200
    r = await client.patch(f"{RECEBER}/{conta['id']}", json={"observacao": "ok"})
    assert r.status_code == 200
    assert (await client.delete(f"{RECEBER}/{conta['id']}")).status_code == 204
    # A Pagar, a bolinha e o Pago (que só existe na Pagar) não.
    for metodo, url, corpo in (
        ("GET", PAGAR, None),
        ("GET", CONTAGEM, None),
        ("POST", f"{PAGAR}/{pagar['id']}/pago", {"pago_em": "2026-12-16"}),
        ("DELETE", f"{PAGAR}/{pagar['id']}/pago", None),
        ("DELETE", f"{PAGAR}/{pagar['id']}", None),
    ):
        r = await client.request(metodo, url, json=corpo)
        assert r.status_code == 403, (metodo, url, r.status_code)


async def test_sem_caixinha_nada_e_formato_torto_nao_libera(client, db, make_user, auth_as):
    b = await _base(db)
    for permissoes in (
        {},
        {"financeiro_consorcio": TUDO, "financeiro": TUDO},
        {"financeiro_pagar": True, "financeiro_receber": [1]},
        {"financeiro_pagar": {"view": "true"}},
    ):
        await _como(make_user, auth_as, **permissoes)
        for metodo, url in (("GET", PAGAR), ("GET", RECEBER), ("GET", CONTAGEM)):
            r = await client.request(metodo, url)
            assert r.status_code == 403, (permissoes, url)
        assert (await client.post(PAGAR, json=_conta(b))).status_code == 403
    auth_as(None)
    assert (await client.get(PAGAR)).status_code == 401


async def test_cadastro_e_centros_so_a_lista(client, db, make_user, auth_as):
    """A janela de Incluir/editar lê o cadastro da aba e os centros de custo: só o GET da lista."""
    b = await _base(db)
    await _como(make_user, auth_as, financeiro_pagar=TUDO)
    r = await client.get("/api/financeiro/agentes/fornecedor")
    assert r.status_code == 200, r.text
    # M-1099 (18/12/2026): Fornecedor e Cliente viraram o Parceiro: a lista (as rotas antigas e a
    # nova) traz todos, para quem vê a Pagar OU a Receber; o PIX, só para quem vê a Pagar.
    todos = [("Cliente M973", None), ("Fornecedor M973", "pix@teste")]
    assert [(x["nome"], x["chave_pix"]) for x in r.json()] == todos
    for rota in ("/api/financeiro/agentes/cliente", "/api/financeiro/parceiros"):
        r = await client.get(rota)
        assert r.status_code == 200 and [(x["nome"], x["chave_pix"]) for x in r.json()] == todos
    centros = await client.get("/api/centros-custo")
    assert centros.status_code == 200 and any(c["id"] == b["centro"] for c in centros.json())
    # Mexer no cadastro e nos centros continua só do administrador.
    for metodo, url, corpo in (
        ("POST", "/api/financeiro/agentes/fornecedor", {"nome": "Novo", "tipo_pessoa": "PJ"}),
        ("PATCH", f"/api/financeiro/agentes/fornecedor/{b['forn']}", {"nome": "Outro"}),
        ("DELETE", f"/api/financeiro/agentes/fornecedor/{b['forn']}", None),
        ("POST", "/api/financeiro/agentes/fornecedor/excluir-varios", {"ids": [b["forn"]]}),
        ("POST", "/api/centros-custo", {"nome": "Centro novo M973"}),
        ("DELETE", f"/api/centros-custo/{b['centro']}", None),
    ):
        r = await client.request(metodo, url, json=corpo)
        assert r.status_code == 403, (metodo, url, r.status_code)

    await _como(make_user, auth_as, financeiro_receber=VER)
    for rota in (
        "/api/financeiro/agentes/cliente",
        "/api/financeiro/agentes/fornecedor",
        "/api/financeiro/parceiros",
    ):
        r = await client.get(rota)
        assert r.status_code == 200, rota
        # Sem a Pagar: o PIX e a conta do banco vêm vazios (a Forma e o "com dados" ficam).
        forn = next(x for x in r.json() if x["nome"] == "Fornecedor M973")
        assert (forn["chave_pix"], forn["forma_pagamento"]) == (None, "pix"), rota
    assert (await client.get("/api/centros-custo")).status_code == 200

    await _como(make_user, auth_as)
    for rota in ("/api/financeiro/agentes/fornecedor", "/api/financeiro/parceiros"):
        assert (await client.get(rota)).status_code == 403
    assert (await client.get("/api/centros-custo")).status_code == 403


async def test_aviso_de_vencimento_chega_a_quem_ve_a_pagar(client, db, make_user, auth_as):
    from app.worker import faturas_vencimento_scan

    b = await _base(db)
    await db.execute(delete(Alert).where(Alert.dedupe_key.like("fatura_venc:%")))
    await db.commit()
    amanha = date.today() + timedelta(days=1)
    conta = FinanceiroConta(tipo="pagar", agente_id=b["forn"], vencimento=amanha)
    db.add(conta)
    await db.commit()

    ve = await make_user(role=UserRole.USER, permissions={"financeiro_pagar": VER})
    so_receber = await make_user(role=UserRole.USER, permissions={"financeiro_receber": TUDO})
    suspenso = await make_user(
        role=UserRole.USER, status=UserStatus.SUSPENDED, permissions={"financeiro_pagar": VER}
    )
    admin = await make_user(role=UserRole.ADMIN, permissions={"financeiro_pagar": VER})

    await faturas_vencimento_scan({})
    await faturas_vencimento_scan({})  # de novo: nada repete
    chave = f"fatura_venc:{conta.id}:{amanha.isoformat()}"
    avisos = (
        await db.execute(select(Alert.escopo, Alert.user_id).where(Alert.dedupe_key == chave))
    ).all()
    assert sorted((e, u) for e, u in avisos) == sorted([("adm", None), ("pessoal", ve.id)])
    assert {so_receber.id, suspenso.id, admin.id}.isdisjoint({u for _, u in avisos})

    # Quem vê a Pagar enxerga o aviso no sino, com o texto da Pagar; quem só tem a Receber, não.
    auth_as(ve)
    r = await client.get("/api/alerts")
    assert r.status_code == 200, r.text
    titulos = [a["title"] for a in r.json()["items"]]
    assert titulos.count("Vencimento de conta a pagar") == 1
    auth_as(so_receber)
    r = await client.get("/api/alerts")
    assert "Vencimento de conta a pagar" not in [a["title"] for a in r.json()["items"]]
    # O administrador continua com o ADM (um só).
    auth_as(admin)
    r = await client.get("/api/alerts")
    assert [a["title"] for a in r.json()["items"]].count("Vencimento de conta a pagar") == 1
