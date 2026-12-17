"""M-985 (16/12/2026): o nome do Fornecedor e do Cliente é gravado sempre em letras minúsculas.

Pedido do dono: "Todos os fornecedores e clientes devem ser criados com letras minúsculas. Trave o
sistema para que aconteça isso." Os outros campos ficam como foram digitados.
"""

from app.models import UserRole
from app.models.financeiro_contas import FinanceiroAgente
from app.services import financeiro_agentes as regras

FORN = "/api/financeiro/agentes/fornecedor"
CLI = "/api/financeiro/agentes/cliente"


def test_conferir_baixa_o_nome_com_acento():
    out = regras.conferir({"nome": "AÇÚCAR & CIA ÉLITE", "contato": "Ana Paula"}, {"nome"})
    assert out["nome"] == "açúcar & cia élite"
    assert out["contato"] == "Ana Paula", "só o nome muda"


async def test_incluir_grava_o_nome_em_minusculas(client, make_user, auth_as):
    auth_as(await make_user(role=UserRole.ADMIN))
    r = await client.post(
        FORN,
        json={
            "nome": "  Magazine LUIZA ",
            "endereco": "Rua XV de Novembro, 10",
            "email": "Fiscal@Magalu.com.br",
            "contato": "Ana Paula",
        },
    )
    assert r.status_code == 201, r.text
    f = r.json()
    assert f["nome"] == "magazine luiza"
    # Os outros campos ficam como foram digitados.
    assert (f["endereco"], f["email"], f["contato"]) == (
        "Rua XV de Novembro, 10",
        "Fiscal@Magalu.com.br",
        "Ana Paula",
    )
    # O nome repetido continua sem diferenciar maiúscula.
    r = await client.post(FORN, json={"nome": "MAGAZINE Luiza"})
    assert r.status_code == 409 and "magazine luiza" in r.json()["detail"]["mensagem"]
    # O Cliente também, com acento.
    r = await client.post(CLI, json={"nome": "ÇÉU Azul"})
    assert (r.status_code, r.json()["nome"]) == (201, "çéu azul")


async def test_editar_qualquer_campo_deixa_o_nome_em_minusculas(client, db, make_user, auth_as):
    auth_as(await make_user(role=UserRole.ADMIN))
    # Um cadastro antigo, gravado do jeito que foi digitado (antes da M-985).
    antigo = FinanceiroAgente(papel="fornecedor", nome="Company Hero M985", contato="Ana")
    db.add(antigo)
    await db.commit()

    r = await client.patch(f"{FORN}/{antigo.id}", json={"telefone": "11 5000"})
    assert r.status_code == 200, r.text
    assert (r.json()["nome"], r.json()["telefone"], r.json()["contato"]) == (
        "company hero m985",
        "11 5000",
        "Ana",
    )
    await db.refresh(antigo)
    assert antigo.nome == "company hero m985"

    r = await client.patch(f"{FORN}/{antigo.id}", json={"nome": "Company HERO Nova"})
    assert (r.status_code, r.json()["nome"]) == (200, "company hero nova")
    nomes = [a["nome"] for a in (await client.get(FORN)).json()]
    assert "company hero nova" in nomes and "Company HERO Nova" not in nomes
