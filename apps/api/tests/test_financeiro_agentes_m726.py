"""M-726: Cadastros › Financeiro › Fornecedor e Cliente e a carga inicial (só simula por padrão)."""

from datetime import date
from uuid import uuid4

from sqlalchemy import delete, select

from app.models import ContaAReceber, Fatura, UserRole
from app.models.financeiro_contas import FinanceiroAgente, FinanceiroConta
from app.services import financeiro_carga as carga

FORN = "/api/financeiro/agentes/fornecedor"
CLI = "/api/financeiro/agentes/cliente"
CNPJ = "11.222.333/0001-81"
CPF = "111.444.777-35"
V = {"view": True, "edit": False, "delete": False}


async def test_incluir_editar_e_regras(client, make_user, auth_as):
    auth_as(await make_user(role=UserRole.ADMIN))
    r = await client.post(
        FORN,
        json={
            "nome": "  Company Hero ",
            "tipo_pessoa": "PJ",
            "documento": CNPJ,
            "inscricao_estadual": "Isento",
            "endereco": "Av. Paulista, 1636 - Bela Vista, São Paulo - SP, 01310-200",
            "email": "a@b.com.br",
            "telefone": "(11) 4000-0000",
            "contato": "Ana",
        },
    )
    assert r.status_code == 201, r.text
    f = r.json()
    assert f["nome"] == "company hero" and f["papel"] == "fornecedor"
    assert f["documento"] == "11222333000181" and f["inscricao_estadual"] == "isento"

    # Nome e CNPJ não se repetem (sem diferença de caixa)…
    r = await client.post(FORN, json={"nome": "company hero"})
    assert r.status_code == 409 and "Já existe um parceiro" in r.json()["detail"]["mensagem"]
    r = await client.post(FORN, json={"nome": "Outro", "tipo_pessoa": "PJ", "documento": CNPJ})
    assert r.status_code == 409 and "company hero" in r.json()["detail"]["mensagem"]
    # …e, desde a M-1099 (18/12/2026), o Cliente é o MESMO cadastro (o Parceiro): também recusa.
    r = await client.post(CLI, json={"nome": "Company Hero"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "nome_repetido", r.text
    r = await client.post(CLI, json={"nome": "Outro", "tipo_pessoa": "PJ", "documento": CNPJ})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "documento_repetido", r.text

    # Dígitos errados, documento sem Tipo, IE em pessoa física, IE com letras, e-mail.
    for corpo, codigo in (
        ({"nome": "X1", "tipo_pessoa": "PJ", "documento": "11.222.333/0001-82"}, "cnpj_invalido"),
        ({"nome": "X2", "tipo_pessoa": "PF", "documento": "111.444.777-36"}, "cpf_invalido"),
        ({"nome": "X3", "tipo_pessoa": "PF", "documento": CNPJ}, "cpf_invalido"),
        ({"nome": "X8", "tipo_pessoa": "PF", "documento": "111.111.111-11"}, "cpf_invalido"),
        ({"nome": "X4", "documento": CPF}, "tipo_obrigatorio"),
        ({"nome": "X5", "tipo_pessoa": "PF", "inscricao_estadual": "123"}, "ie_so_pj"),
        ({"nome": "X6", "tipo_pessoa": "PJ", "inscricao_estadual": "12a"}, "ie_invalida"),
        ({"nome": "X7", "email": "sem-arroba"}, "email_invalido"),
    ):
        r = await client.post(FORN, json=corpo)
        assert r.status_code == 422 and r.json()["detail"]["code"] == codigo, (corpo, r.text)
    assert (await client.post(FORN, json={"nome": "   "})).status_code == 422
    # A recusa diz por quê (15/12/2026: o celular no campo do CPF, com e sem traço).
    celular = "este número parece um celular. Confira e digite o CPF ou o CNPJ."
    errado = "algum número está errado. Confira e digite de novo."
    for tipo, documento, mensagem in (
        ("PF", "(11) 90000-0000", f"CPF inválido: {celular}"),
        ("PF", "119.000.000-00", f"CPF inválido: {celular}"),
        ("PJ", "+55 11 90000-0000", f"CNPJ inválido: {celular}"),
        ("PF", "111.444.777-36", f"CPF inválido: {errado}"),
        ("PJ", "11.222.333/0001-82", f"CNPJ inválido: {errado}"),
        ("PF", "111.444.777-3", "CPF inválido: aqui há 10 números. O CPF tem 11 e o CNPJ tem 14."),
        ("PF", CNPJ, "CPF inválido: este número é um CNPJ. Confira o Tipo."),
        ("PJ", CPF, "CNPJ inválido: este número é um CPF. Confira o Tipo."),
        # Um CPF certo com cara de celular (DDD + 9): o errado é o Tipo.
        ("PJ", "119.000.000-83", "CNPJ inválido: este número é um CPF. Confira o Tipo."),
        ("PJ", f"CPF: {CPF}", "CNPJ inválido: confira e digite só o CPF ou o CNPJ."),
        ("PF", "---", "CPF inválido: confira e digite só o CPF ou o CNPJ."),
        (
            "PJ",
            "111.444.777-355",
            "CNPJ inválido: aqui há 12 números. O CPF tem 11 e o CNPJ tem 14.",
        ),
    ):
        corpo = {"nome": "X9", "tipo_pessoa": tipo, "documento": documento}
        r = await client.post(FORN, json=corpo)
        assert r.status_code == 422 and r.json()["detail"]["mensagem"] == mensagem, documento

    # PJ → PF: a Inscrição gravada sai junto; o CPF tem de vir.
    destino = f"{FORN}/{f['id']}"
    r = await client.patch(destino, json={"tipo_pessoa": "PF"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "cpf_invalido"
    r = await client.patch(destino, json={"tipo_pessoa": "PF", "documento": CPF})
    assert r.status_code == 200, r.text
    assert r.json()["documento"] == "11144477735" and r.json()["inscricao_estadual"] is None
    assert r.json()["email"] == "a@b.com.br", "o que não veio fica"
    assert (await client.patch(destino, json={"nome": None})).status_code == 422
    # M-1099: a rota antiga não filtra mais o papel (o do caminho não importa) e o papel gravado
    # fica como informação.
    r = await client.patch(f"{CLI}/{f['id']}", json={"contato": "Ana"})
    assert r.status_code == 200 and r.json()["papel"] == "fornecedor", r.text

    nomes = [a["nome"] for a in (await client.get(FORN)).json()]
    assert "company hero" in nomes
    # M-1099: a lista antiga traz todos os parceiros, sem filtrar o papel (as duas iguais).
    assert [a["id"] for a in (await client.get(CLI)).json()] == [
        a["id"] for a in (await client.get(FORN)).json()
    ]


async def test_corrida_no_nome_repetido_vira_409(client, make_user, auth_as, monkeypatch):
    """Dois salvamentos ao mesmo tempo: a conferência passa nos dois e o índice único barra o
    segundo. Simulado com a conferência desligada: 409 "repetido", não erro 500."""
    auth_as(await make_user(role=UserRole.ADMIN))
    nome = f"Corrida {uuid4().hex[:6]}"
    assert (await client.post(FORN, json={"nome": nome})).status_code == 201

    async def passa(*_a, **_k):
        return None

    monkeypatch.setattr("app.services.financeiro_agentes.conferir_repetidos", passa)
    r = await client.post(FORN, json={"nome": nome.upper()})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "repetido", r.text
    assert (await client.get(FORN)).status_code == 200


async def test_lixeira_e_excluir(client, make_user, auth_as):
    auth_as(await make_user(role=UserRole.ADMIN))
    sufixo = uuid4().hex[:6]
    ids = [
        (await client.post(FORN, json={"nome": f"{n} {sufixo}"})).json()["id"] for n in ("zb", "za")
    ]
    lista = [a["id"] for a in (await client.get(FORN)).json()]
    assert lista.index(ids[1]) < lista.index(ids[0]), "A–Z"
    antes = len(lista)
    sumiu = str(uuid4())
    r = await client.post(
        f"{FORN}/excluir-varios", json={"ids": [*ids, sumiu], "so_conferir": True}
    )
    assert r.status_code == 200, r.text
    assert r.json()["detalhes"] == {ids[0]: "sem uso", ids[1]: "sem uso"}
    assert len((await client.get(FORN)).json()) == antes, "só conferir não apaga"
    r = await client.post(f"{FORN}/excluir-varios", json={"ids": [*ids, sumiu]})
    assert sorted(r.json()["excluidos"]) == sorted(ids)
    assert [x["id"] for x in r.json()["recusados"]] == [sumiu]
    assert len((await client.get(FORN)).json()) == antes - 2
    assert (await client.delete(f"{FORN}/{ids[0]}")).status_code == 404


async def test_so_administrador(client, make_user, auth_as):
    """Só administrador: ver, incluir, editar e excluir (decisão do Eduardo, 10/12/2026). Quem não
    é administrador leva 403 em tudo, mesmo com a permissão dos outros Cadastros
    (`cadastro_produtos`, a que valia antes para ver)."""
    tudo = {"view": True, "edit": True, "delete": True}
    reqs = (
        ("GET", FORN, None),
        ("GET", CLI, None),
        ("POST", FORN, {"nome": "Z"}),
        ("POST", CLI, {"nome": "Z"}),
        ("PATCH", f"{FORN}/{uuid4()}", {"nome": "Z"}),
        ("DELETE", f"{CLI}/{uuid4()}", None),
        ("POST", f"{FORN}/excluir-varios", {"ids": [str(uuid4())]}),
    )
    for permissoes in (
        {"cadastro": V, "marcas": V},
        {"cadastro_produtos": V},
        {"cadastro_produtos": tudo, "cadastro": tudo, "valuation": tudo},
    ):
        auth_as(await make_user(role=UserRole.USER, permissions=permissoes))
        for metodo, url, corpo in reqs:
            r = await client.request(metodo, url, json=corpo)
            # M-973 (16/12/2026): o GET da lista aceita também a caixinha Pagar/Receber da Contas
            # (tests/test_financeiro_contas_grupos_m973.py); sem ela, a recusa é a da caixinha.
            codigo = "forbidden" if metodo == "GET" else "admin_only"
            assert r.status_code == 403 and r.json()["detail"]["code"] == codigo, (
                permissoes,
                metodo,
                url,
            )
    auth_as(await make_user(role=UserRole.ADMIN))
    assert (await client.get(FORN)).status_code == 200
    assert (await client.get(CLI)).status_code == 200


def test_nome_curto():
    assert carga.nome_curto("company hero - endereço fiscal") == ("company hero", "endereço fiscal")
    assert carga.nome_curto("higgsfield - 3 planos") == ("higgsfield", "3 planos")
    assert carga.nome_curto(" hostinguer ") == ("hostinguer", "")
    assert carga.nome_curto("a - b - c") == ("a", "b - c"), "só o primeiro ' - '"
    assert carga.nome_curto("x-y") == ("x-y", ""), "sem os espaços não corta"
    assert carga.nome_curto(None) == ("", "")


def test_plano_com_os_servicos_de_hoje():
    """Os 24 Serviços da Contas a pagar de 10/12/2026 (lidos em produção, só leitura)."""
    servicos = (
        ["adspower", "canva", "capcut"]
        + ["company hero - endereço fiscal"] * 6
        + ["higgsfield - 3 planos"]
        + ["hostinguer"] * 10
        + ["IP", "mega", "tuta", "vurtr"]
    )
    plano = carga.planejar_agentes(servicos, [], {})
    assert [(n.papel, n.nome, n.linhas) for n in plano.nomes] == [
        ("fornecedor", "adspower", 1),
        ("fornecedor", "canva", 1),
        ("fornecedor", "capcut", 1),
        ("fornecedor", "company hero", 6),
        ("fornecedor", "higgsfield", 1),
        ("fornecedor", "hostinguer", 10),
        ("fornecedor", "IP", 1),
        ("fornecedor", "mega", 1),
        ("fornecedor", "tuta", 1),
        ("fornecedor", "vurtr", 1),
    ]
    assert plano.vazios == []
    # Grafias diferentes = um só; o que já existe não é criado; vazio não cria. Cliente = o
    # Pagador INTEIRO (nome curto só no Fornecedor); sem Pagador não cria (a Descrição não é nome).
    plano = carga.planejar_agentes(
        ["Mega", "mega", "mega - fotos", " ", None],
        [
            ("Loja X - filial", "venda"),
            ("loja x - filial", "outra"),
            (None, "Consultoria Y - dez"),
            ("", ""),
        ],
        {"fornecedor": {"canva"}, "cliente": {"loja x"}},
    )
    assert [(n.papel, n.nome, n.linhas, n.grafias, n.ja_existe) for n in plano.nomes] == [
        ("cliente", "Loja X - filial", 2, ["Loja X - filial", "loja x - filial"], False),
        ("fornecedor", "mega", 3, ["Mega", "mega"], False),
    ]
    assert plano.vazios == [
        "fornecedor: Serviço em branco",
        "fornecedor: Serviço em branco",
        "cliente: conta a receber “Consultoria Y - dez” sem Pagador",
        "cliente: conta a receber “” sem Pagador",
    ]


async def test_carga_grava_uma_vez_e_desfaz(db, make_user):
    # O banco de teste não se limpa entre os testes: começa sem faturas, contas e cadastros.
    for modelo in (FinanceiroConta, FinanceiroAgente, ContaAReceber, Fatura):
        await db.execute(delete(modelo))
    for s in ("canva", "company hero - endereço fiscal", "company hero - endereço fiscal"):
        db.add(Fatura(servico=s, data_vencimento=date(2027, 1, 1)))
    db.add(
        ContaAReceber(
            descricao="Serviço", pagador="Cliente A", valor=10, vencimento=date(2027, 1, 1)
        )
    )
    db.add(FinanceiroAgente(papel="fornecedor", nome="Canva"))
    await db.commit()

    plano, _ = await carga.planejar(db)
    assert [(n.nome, n.ja_existe) for n in plano.nomes] == [
        ("Cliente A", False),
        ("canva", True),
        ("company hero", False),
    ]
    assert await carga.gravar_agentes(db, plano) == 2
    await db.commit()
    assert await carga.gravar_agentes(db, (await carga.planejar(db))[0]) == 0, "rodar de novo"
    linhas = (
        await db.execute(
            select(FinanceiroAgente.papel, FinanceiroAgente.nome, FinanceiroAgente.origem).order_by(
                FinanceiroAgente.nome
            )
        )
    ).all()
    assert linhas == [
        ("fornecedor", "Canva", None),
        ("cliente", "cliente a", carga.ORIGEM_CARGA),
        ("fornecedor", "company hero", carga.ORIGEM_CARGA),
    ]
    # O desfazer só apaga o que a equipe não mexeu: "company hero" ganhou o e-mail pela tela (outra
    # transação, então updated_at muda) e fica; o de antes da carga também fica.
    hero = (
        await db.scalars(select(FinanceiroAgente).where(FinanceiroAgente.nome == "company hero"))
    ).one()
    hero.email = "fiscal@companyhero.com"
    await db.commit()
    plano_d = await carga.planejar_desfazer(db)
    assert plano_d.sair == [("cliente", "cliente a")]
    assert plano_d.ficam == [("fornecedor", "company hero", "editado pela equipe")]
    # M-727: o desfazer apaga primeiro as contas copiadas (nenhuma aqui) e devolve as duas contas.
    assert await carga.desfazer(db, plano_d) == (0, 1)
    await db.commit()
    nomes = sorted((await db.scalars(select(FinanceiroAgente.nome))).all())
    assert nomes == ["Canva", "company hero"], "o de antes e o editado ficam"
