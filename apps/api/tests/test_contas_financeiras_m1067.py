"""M-1067 (Financeiro fase 1, 17/12/2026): o cadastro Banco vira Conta financeira.

Tipo, nome, saldo inicial (com a senha extra), data do saldo, ativa, plataforma e a conta de
marketplace da carteira; a migration 0698; a carga única (simula antes); a IA do Gerente sem
excluir nem alterar. Só dados de mentira (empresas, bancos e contas inventados).

M-1118 (19/12/2026): o banco e a plataforma vêm do cadastro Banco da conta financeira (o texto
gravado é o de lá, em minúsculas) e a conta tem categoria; a carga marca os dois nas carteiras.
"""

# ruff: noqa: S608 — o schema rascunho da migration é o do teste (conftest), não do usuário.
from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import delete, select, text

from app.models import Banco, Base, Company, FinanceiroConsorcio, StoreInfo, UserRole
from app.models.banco import ContaFinanceiraBanco
from app.security import senha_extra
from app.services import gerente_rotas
from app.services.contas_financeiras_carga import carga
from tests.cadastro_conta_financeira import categoria, ligacoes
from tests.test_conferencia_shopee_migration import _VERSOES, _carregar
from tests.test_historico import _liberar, _logar

BASE = "/api/bancos"
SENHA = "246810"


@pytest.fixture
def senha(monkeypatch):
    """A senha extra de teste e um Redis de mentira (conta os erros)."""
    cfg = SimpleNamespace(valuation_password=SENHA)
    monkeypatch.setattr(senha_extra, "get_settings", lambda: cfg)
    guardado: dict[str, int] = {}

    class _R:
        async def incr(self, k):
            guardado[k] = guardado.get(k, 0) + 1
            return guardado[k]

        async def expire(self, *_a, **_k):
            return True

        async def delete(self, k):
            guardado.pop(k, None)

    async def _redis():
        return _R()

    async def _sem_espera(_s):
        return None

    monkeypatch.setattr(senha_extra, "_redis", _redis)
    monkeypatch.setattr(senha_extra.asyncio, "sleep", _sem_espera)
    return SENHA


@pytest_asyncio.fixture
async def empresas(db):
    linhas = [
        Company(razao_social="A", apelido="Atlas", cnpj="12345678000195"),
        Company(razao_social="B", apelido="Barbosa", cnpj="98765432000198"),
    ]
    db.add_all(linhas)
    await db.commit()
    return {"atlas": str(linhas[0].id), "barbosa": str(linhas[1].id)}


@pytest_asyncio.fixture
async def admin(make_user, auth_as):
    u = await make_user(role=UserRole.ADMIN)
    auth_as(u)
    return u


async def _criar(client, **corpo) -> dict:
    r = await client.post(BASE, json=corpo)
    assert r.status_code == 201, r.text
    return r.json()


async def _recusa(r, status: int, frase) -> None:
    assert (r.status_code, r.json()["detail"]) == (status, frase), r.text


# ─────────────────────────────────────────────── os campos novos


async def test_banco_caixa_e_carteira(client, db, admin, empresas):
    # Banco: sem nome, o sugerido "empresa · banco" em minúsculas.
    banco = await _criar(
        client, company_id=empresas["atlas"], banco="STONE", agencia="1", conta="2"
    )
    assert (banco["tipo"], banco["nome"], banco["ativa"]) == ("banco", "atlas · stone", True)
    # Caixa: banco, agência e conta opcionais; nome e empresa obrigatórios.
    caixa = await _criar(client, tipo="caixa", nome="Caixa da loja", company_id=empresas["atlas"])
    assert (caixa["tipo"], caixa["banco"], caixa["agencia"], caixa["conta"]) == (
        "caixa",
        None,
        None,
        None,
    )
    await _recusa(
        await client.post(BASE, json={"tipo": "caixa", "company_id": empresas["atlas"]}),
        400,
        "Preencha o nome",
    )
    await _recusa(
        await client.post(BASE, json={"tipo": "caixa", "nome": "x"}),
        400,
        "Escolha uma empresa cadastrada",
    )
    # Carteira: sem empresa = pendência (aceita); plataforma só nela.
    carteira = await _criar(client, tipo="carteira", nome="shopee · teste", plataforma="Shopee")
    # M-1118: a plataforma é o banco do cadastro (o nome de lá, em minúsculas).
    assert (carteira["empresa"], carteira["company_id"], carteira["plataforma"]) == (
        None,
        None,
        "shopee",
    )
    assert (carteira["banco"], carteira["categoria"], carteira["funciona_como"]) == (
        "shopee",
        "carteira",
        "carteira",
    )
    assert caixa["banco_cadastro_id"] is None and caixa["categoria"] == "caixa"
    await _recusa(
        await client.post(
            BASE,
            json={"tipo": "caixa", "nome": "y", "company_id": empresas["atlas"], "plataforma": "X"},
        ),
        400,
        "Conta de marketplace só na carteira",
    )
    # Banco continua pedindo banco, agência e conta; tipo fora da lista não entra.
    await _recusa(
        await client.post(
            BASE, json={"tipo": "banco", "nome": "z", "company_id": empresas["atlas"]}
        ),
        400,
        "Preencha banco, agência e conta",
    )
    await _recusa(
        await client.post(BASE, json={"tipo": "poupança", "nome": "z"}),
        400,
        "Escolha a categoria: banco, caixa ou carteira",
    )
    # A lista: as três, com os campos novos; a lista de escolha do Consórcio só com banco.
    lista = (await client.get(BASE)).json()
    assert {x["nome"] for x in lista} == {"atlas · stone", "Caixa da loja", "shopee · teste"}
    r = await client.get(f"{BASE}/opcoes", params={"para": "consorcio"})
    assert [x["id"] for x in r.json()] == [banco["id"]]
    # PATCH: inativar, renomear; nome vazio recusa.
    r = await client.patch(f"{BASE}/{banco['id']}", json={"ativa": False, "nome": "Atlas Stone"})
    assert (r.status_code, r.json()["ativa"], r.json()["nome"]) == (200, False, "Atlas Stone")
    await _recusa(
        await client.patch(f"{BASE}/{banco['id']}", json={"nome": " "}), 400, "Preencha o nome"
    )
    await _recusa(
        await client.patch(f"{BASE}/{banco['id']}", json={"ativa": "talvez"}),
        400,
        "Ativa: escolha sim ou não",
    )


async def test_tipo_do_banco_em_uso_nao_muda(client, db, admin, empresas):
    banco = await _criar(
        client, company_id=empresas["atlas"], banco="Inter", agencia="1", conta="2"
    )
    db.add(FinanceiroConsorcio(emp="x", banco_id=banco["id"]))
    await db.commit()
    await _recusa(
        await client.patch(f"{BASE}/{banco['id']}", json={"tipo": "caixa"}),
        409,
        "Conta financeira em uso em 1 cota do Consórcio; a categoria não pode mudar",
    )


async def test_saindo_da_carteira_e_as_listas_de_escolha(client, db, admin, empresas):
    """Revisão de 18/12: o menu do Tipo manda só o tipo; caixa e carteira fora das escolhas."""
    carteira = await _criar(
        client,
        tipo="carteira",
        nome="mp · solta",
        plataforma="Mercado Pago",
        company_id=empresas["atlas"],
    )
    r = await client.patch(f"{BASE}/{carteira['id']}", json={"tipo": "caixa"})
    assert r.status_code == 200, r.text
    assert (r.json()["tipo"], r.json()["plataforma"]) == ("caixa", None), "a plataforma sai junto"
    # A carteira de uma conta de marketplace (a da Conciliação) não muda de tipo.
    conta = StoreInfo(user_id=admin.id, platform="shopee", account_name="teste")
    db.add(conta)
    await db.commit()
    ligada = await _criar(
        client,
        tipo="carteira",
        nome="shopee · teste",
        store_info_id=str(conta.id),
        company_id=empresas["atlas"],
    )
    await _recusa(
        await client.patch(f"{BASE}/{ligada['id']}", json={"tipo": "caixa"}),
        409,
        "Carteira ligada a uma conta de marketplace; a categoria não pode mudar",
    )
    # As listas de escolha (Contas e Consórcio): só o tipo banco, mesmo com o banco guardado.
    banco = await _criar(
        client, company_id=empresas["atlas"], banco="Inter", agencia="1", conta="2"
    )
    virou = await _criar(
        client, company_id=empresas["atlas"], banco="Stone", agencia="1", conta="3"
    )
    r = await client.patch(f"{BASE}/{virou['id']}", json={"tipo": "caixa"})
    # M-1118: o caixa não tem banco (sai junto); a agência e a conta ficam.
    assert r.status_code == 200, r.text
    assert (r.json()["banco"], r.json()["banco_cadastro_id"], r.json()["categoria"]) == (
        None,
        None,
        "caixa",
    )
    assert (r.json()["agencia"], r.json()["conta"]) == ("1", "3")
    opcoes = (await client.get(f"{BASE}/opcoes", params={"para": "consorcio"})).json()
    assert [o["id"] for o in opcoes] == [banco["id"]]
    # E o Consórcio não aceita caixa nem carteira como banco da cota.
    for outro in (virou["id"], ligada["id"]):
        r = await client.post("/api/financeiro/consorcio", json={"emp": "x", "banco_id": outro})
        await _recusa(r, 400, "Esse banco não está cadastrado em Conta financeira")
    r = await client.post("/api/financeiro/consorcio", json={"emp": "x", "banco_id": banco["id"]})
    assert r.status_code == 201, r.text


async def test_saldo_inicial_pede_a_senha_extra_e_fica_no_historico(
    client, db, make_user, empresas, senha
):
    eu = await make_user(role=UserRole.ADMIN)
    await _liberar(db, eu)
    _logar(client, eu)
    banco = await _criar(client, company_id=empresas["atlas"], banco="BB", agencia="1", conta="2")
    rota = f"{BASE}/{banco['id']}"
    r = await client.patch(rota, json={"saldo_inicial": "1.500,50"})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "senha_obrigatoria"
    r = await client.patch(rota, json={"saldo_inicial": 1500.5, "senha": "000000"})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "senha_errada"
    assert (await db.get(Banco, banco["id"])).saldo_inicial is None
    r = await client.patch(
        rota, json={"saldo_inicial": "1.500,50", "data_saldo": "2026-12-01", "senha": senha}
    )
    assert r.status_code == 200, r.text
    assert (r.json()["saldo_inicial"], r.json()["data_saldo"]) == ("1500.50", "2026-12-01")
    # Mandar o mesmo valor (ou outro campo) não pede a senha.
    r = await client.patch(rota, json={"saldo_inicial": "1500.50", "nome": "bb atlas"})
    assert r.status_code == 200, r.text
    # Número torto e data torta: 400 antes da senha.
    for corpo, frase in (
        ({"saldo_inicial": "abc"}, "Saldo inicial: use um número com até 2 casas (ex.: 1500,00)"),
        ({"saldo_inicial": 1.555}, "Saldo inicial: use um número com até 2 casas (ex.: 1500,00)"),
        ({"data_saldo": "31/02/2026"}, "Data do saldo: use uma data válida"),
    ):
        await _recusa(await client.patch(rota, json=corpo), 400, frase)
    # O Histórico: o saldo de antes e o de depois, sem a senha, a agência e a conta.
    hist = await client.get("/api/historico")
    assert SENHA not in hist.text
    acao = "alterou uma conta financeira"  # M-1118
    itens = [i["itens"] for i in hist.json()["items"] if i["acao"] == acao]
    assert any(
        "saldo inicial — → 1.500,50, data do saldo — → 01/12/2026" in (x or "") for x in itens
    ), itens


@pytest.mark.parametrize(
    ("digitado", "gravado"),
    [
        ("1.500", "1500.00"),  # mil e quinhentos (não 1,50)
        ("10.000", "10000.00"),
        ("1.500.000", "1500000.00"),
        ("-2.000", "-2000.00"),
        ("1.500,5", "1500.50"),
        ("1.500,50", "1500.50"),
        ("1500.50", "1500.50"),
        ("1500.5", "1500.50"),
        ("1500", "1500.00"),
        ("0.50", "0.50"),
        (1500.5, "1500.50"),
    ],
)
def test_saldo_digitado_do_jeito_brasileiro(digitado, gravado):
    from decimal import Decimal

    from app.services.bancos import _saldo

    assert _saldo(digitado) == Decimal(gravado)


@pytest.mark.parametrize("digitado", ["1.500.50", "1.50.000", "1,5,0", "1.500,505"])
def test_saldo_com_pontos_tortos_e_recusado(digitado):
    from fastapi import HTTPException

    from app.services.bancos import _saldo

    with pytest.raises(HTTPException) as e:
        _saldo(digitado)
    assert e.value.status_code == 400


async def test_saldo_so_com_ponto_de_milhar_grava_mil_e_quinhentos(
    client, db, make_user, empresas, senha
):
    eu = await make_user(role=UserRole.ADMIN)
    await _liberar(db, eu)
    _logar(client, eu)
    banco = await _criar(client, company_id=empresas["atlas"], banco="BB", agencia="1", conta="2")
    r = await client.patch(f"{BASE}/{banco['id']}", json={"saldo_inicial": "1.500", "senha": senha})
    assert r.status_code == 200, r.text
    assert r.json()["saldo_inicial"] == "1500.00"
    r = await client.post(
        BASE,
        json={"nome": "cofre", "tipo": "caixa", "company_id": empresas["atlas"]}
        | {"saldo_inicial": "10.000", "senha": senha},
    )
    assert r.status_code == 201, r.text
    assert r.json()["saldo_inicial"] == "10000.00"


async def test_carteira_da_conciliacao(client, db, admin, empresas):
    dono = admin
    conta = StoreInfo(user_id=dono.id, platform="shopee", account_name="teste")
    db.add(conta)
    await db.commit()
    corpo = {"tipo": "carteira", "nome": "shopee · teste", "store_info_id": str(conta.id)}
    await _recusa(
        await client.post(BASE, json=corpo | {"saldo_inicial": 10}),
        400,
        "A carteira lida pela Conciliação não tem saldo inicial digitado",
    )
    carteira = await _criar(client, **corpo)
    assert carteira["store_info_id"] == str(conta.id)
    await _recusa(
        await client.post(BASE, json=corpo | {"nome": "outra"}),
        409,
        "Essa conta de marketplace já tem carteira",
    )
    await _recusa(
        await client.post(BASE, json=corpo | {"store_info_id": "nao-e-id"}),
        400,
        "Escolha uma conta de Cadastros › Contas",
    )


async def test_lista_saca_para_e_contas_de_marketplace(client, db, admin, empresas):
    banco = await _criar(
        client, company_id=empresas["atlas"], banco="STONE", agencia="1", conta="2"
    )
    ligada = StoreInfo(user_id=admin.id, platform="ml", account_name="atlas", banco_id=banco["id"])
    sem = StoreInfo(user_id=admin.id, platform="tiktok", account_name="solta")
    db.add_all([ligada, sem])
    await db.commit()
    c1 = await _criar(
        client, tipo="carteira", nome="mercado pago · atlas", store_info_id=str(ligada.id)
    )
    c2 = await _criar(client, tipo="carteira", nome="tiktok · solta", store_info_id=str(sem.id))
    por_id = {x["id"]: x for x in (await client.get(BASE)).json()}
    assert por_id[c1["id"]]["saca_para"] == "atlas · stone"
    assert por_id[c2["id"]]["saca_para"] is None
    assert por_id[banco["id"]]["contas_marketplace"] == [
        {"id": str(ligada.id), "nome": "atlas", "plataforma": "ml", "arquivada": False}
    ]
    assert por_id[c1["id"]]["contas_marketplace"] == []


def test_ia_do_gerente_nao_exclui_nem_altera():
    for rota in (
        "POST /api/bancos",
        "PATCH /api/bancos/{banco_id}",
        "DELETE /api/bancos/{banco_id}",
        "POST /api/bancos/excluir-varios",
    ):
        assert gerente_rotas.BLOQUEADAS.get(rota) == "dinheiro", rota
        assert rota not in gerente_rotas.CUIDADOS


# ─────────────────────────────────────────────── a carga única


async def test_carga_simula_e_grava(db, make_user):
    dono = await make_user(role=UserRole.ADMIN)
    atlas = Company(razao_social="A", apelido="ATLAS")
    barbosa = Company(razao_social="B", apelido="Barbosa")
    db.add_all([atlas, barbosa])
    await db.flush()

    # M-1118: como a 0712 deixa: o texto do cadastro, a categoria do tipo e o banco do cadastro
    # (a linha MP virou "mercado pago", da categoria carteira, ainda no tipo banco; o nome fica).
    ligados = {n: await ligacoes(db, n) for n in ("stone", "bmp")}
    ligados["mercado pago"] = {
        "categoria_id": (await categoria(db, "banco")).id,
        "banco_cadastro_id": (await ligacoes(db, "mercado pago", tipo="carteira"))[
            "banco_cadastro_id"
        ],
    }
    # O tiktok sai do cadastro: a carga cria o que faltar.
    await db.execute(delete(ContaFinanceiraBanco).where(ContaFinanceiraBanco.nome == "tiktok"))

    def banco(empresa, nome_banco, ag="0001", ct="1", nome=None):
        return Banco(
            company_id=empresa.id,
            banco=nome_banco,
            agencia=ag,
            conta=ct,
            nome=nome or f"{empresa.apelido} · {nome_banco}".lower(),
            **ligados[nome_banco],
        )

    stone, bmp, bmp2, mp = (
        banco(atlas, "stone"),
        banco(atlas, "bmp"),
        banco(barbosa, "bmp"),
        banco(barbosa, "mercado pago", ct="9", nome="barbosa · mp"),
    )
    db.add_all([stone, bmp, bmp2, mp])
    await db.flush()
    bmp_id, barbosa_id = bmp.id, barbosa.id  # a simulação desfaz (rollback) e expira os objetos
    contas = [
        StoreInfo(user_id=dono.id, platform="ml", account_name="atlas", banco_id=stone.id),
        StoreInfo(
            user_id=dono.id, platform="mercadolivre", account_name="Poofy BP", banco_id=stone.id
        ),
        StoreInfo(user_id=dono.id, platform="shopee", account_name="barbosa", banco_id=bmp2.id),
        StoreInfo(user_id=dono.id, platform="tiktok", account_name="solta"),  # sem banco
        StoreInfo(user_id=dono.id, platform="magalu", account_name="fora"),  # outra plataforma
        StoreInfo(
            user_id=dono.id, platform="temu", account_name="velha", archived_at=datetime.now(UTC)
        ),
    ]
    db.add_all(contas)
    await db.flush()
    solta_id = contas[3].id
    await db.commit()

    r = await carga(db)
    assert not r.gravado
    assert r.inativar == ["atlas · bmp", "barbosa · bmp"]
    assert r.mp == '"barbosa · mp" vira carteira Mercado Pago, nome "barbosa · mercado pago"'
    assert [(c["nome"], c["plataforma"], c["empresa"]) for c in r.carteiras] == [
        ("mercado pago · atlas", "mercado pago", "ATLAS"),
        ("mercado pago · poofy bp", "mercado pago", "ATLAS"),
        ("shopee · barbosa", "shopee", "Barbosa"),
        ("tiktok · solta", "tiktok", None),
    ]
    assert r.pendencias == ["tiktok · solta"]
    assert r.bancos_novos == ["tiktok"]  # M-1118: a simulação só avisa
    assert any("SIMULAÇÃO" in x for x in r.linhas())
    assert not any("0001" in x for x in r.linhas()), "nunca a agência"
    # A simulação não gravou nada.
    assert (await db.scalar(select(Banco.ativa).where(Banco.id == bmp_id))) is True
    assert await db.scalar(select(Banco.id).where(Banco.tipo == "carteira")) is None
    tiktok = select(ContaFinanceiraBanco).where(ContaFinanceiraBanco.nome == "tiktok")
    assert await db.scalar(tiktok) is None

    r = await carga(db, gravar=True)
    assert r.gravado and len(r.carteiras) == 4
    db.expire_all()
    linhas = {b.nome: b for b in (await db.scalars(select(Banco))).all()}
    assert not linhas["atlas · bmp"].ativa and not linhas["barbosa · bmp"].ativa
    assert linhas["atlas · stone"].ativa
    mp_ = linhas["barbosa · mercado pago"]
    # M-1118: a plataforma e o banco são o nome do cadastro; a categoria, a carteira.
    carteira_ = await categoria(db, "carteira")
    cadastro = {b.nome: b for b in (await db.scalars(select(ContaFinanceiraBanco))).all()}
    assert (mp_.tipo, mp_.plataforma, mp_.banco) == ("carteira", "mercado pago", "mercado pago")
    assert (mp_.categoria_id, mp_.banco_cadastro_id) == (
        carteira_.id,
        cadastro["mercado pago"].id,
    )
    assert (mp_.agencia, mp_.conta) == ("0001", "9")  # ficam
    solta = linhas["tiktok · solta"]
    assert (solta.tipo, solta.company_id, solta.store_info_id) == ("carteira", None, solta_id)
    # O tiktok que faltava: criado na categoria carteira.
    assert (cadastro["tiktok"].categoria_id, cadastro["tiktok"].ativo) == (carteira_.id, True)
    assert (solta.categoria_id, solta.banco_cadastro_id, solta.plataforma) == (
        carteira_.id,
        cadastro["tiktok"].id,
        "tiktok",
    )
    for nome, plataforma in (
        ("mercado pago · atlas", "mercado pago"),
        ("mercado pago · poofy bp", "mercado pago"),
        ("shopee · barbosa", "shopee"),
    ):
        c = linhas[nome]
        assert (c.categoria_id, c.banco_cadastro_id, c.plataforma, c.banco) == (
            carteira_.id,
            cadastro[plataforma].id,
            plataforma,
            plataforma,
        ), nome
    assert linhas["shopee · barbosa"].company_id == barbosa_id

    # De novo: nada a fazer (a carteira da linha MP não é achada de novo como linha MP).
    r = await carga(db, gravar=True)
    assert (r.inativar, r.mp, r.carteiras, r.ja_tinham, r.bancos_novos) == ([], None, [], 4, [])


async def test_carga_nao_mexe_na_linha_mp_em_uso(db, make_user):
    """Revisão de 18/12: a linha MP em uso (Contas ou Consórcio) fica como está, com o aviso."""
    dono = await make_user(role=UserRole.ADMIN)
    barbosa = Company(razao_social="B", apelido="Barbosa")
    db.add(barbosa)
    await db.flush()
    # M-1118: o texto "MP" de antes da 0712 também é achado.
    mercado_pago = await ligacoes(db, "mercado pago", tipo="carteira")
    mp = Banco(
        company_id=barbosa.id,
        banco="MP",
        agencia="1",
        conta="9",
        nome="barbosa · mp",
        categoria_id=(await categoria(db, "banco")).id,
        banco_cadastro_id=mercado_pago["banco_cadastro_id"],
    )
    db.add(mp)
    await db.flush()
    db.add(StoreInfo(user_id=dono.id, platform="magalu", account_name="fora", banco_id=mp.id))
    await db.commit()
    mp_id = mp.id
    r = await carga(db, gravar=True)
    assert r.mp is None
    assert r.avisos == ["linha MP da Barbosa em uso em 1 conta: nada mexido (confira à mão)"]
    db.expire_all()
    assert (await db.scalar(select(Banco.tipo).where(Banco.id == mp_id))) == "banco"


# ─────────────────────────────────────────────── a migration 0698


async def test_migration_0698_nome_e_volta(db):
    modelo = Base.metadata.schema
    r = f"{modelo}_m0698"
    m562 = _carregar(_VERSOES / "0562_bancos.py")
    m698 = _carregar(_VERSOES / "0698_contas_financeiras.py")
    assert (m698.revision, m698.down_revision) == (
        "0698_contas_financeiras",
        "0687_pedidos_manutencao",
    )
    m562.SCHEMA = m698.SCHEMA = r
    tabelas = ("companies", "store_info", "financeiro_consorcio")

    async def rodar(mod, passo: str) -> None:
        def _f(conn) -> None:
            ctx = MigrationContext.configure(conn, opts={"target_metadata": Base.metadata})
            with Operations.context(ctx):
                getattr(mod, passo)()

        await (await db.connection()).run_sync(_f)
        await db.commit()

    async def sql(comando: str):
        res = await db.execute(text(comando))
        await db.commit()
        return res

    await sql(f'DROP SCHEMA IF EXISTS "{r}" CASCADE')
    await sql(f'CREATE SCHEMA "{r}"')
    try:
        for t in tabelas:
            await sql(f'CREATE TABLE "{r}".{t} (LIKE "{modelo}".{t} INCLUDING ALL)')
        for t in tabelas[1:]:
            await sql(f'ALTER TABLE "{r}".{t} DROP COLUMN banco_id')
        await rodar(m562, "upgrade")
        await sql(
            f'INSERT INTO "{r}".companies (id, razao_social, apelido)'
            " VALUES (gen_random_uuid(), 'Empresa', ' ATLAS ')"
        )
        await sql(
            f'INSERT INTO "{r}".bancos (company_id, banco, agencia, conta)'
            f" SELECT id, ' Stone ', '1', '2' FROM \"{r}\".companies"
        )
        await rodar(m698, "upgrade")
        linha = (await sql(f'SELECT tipo, nome, ativa, saldo_inicial FROM "{r}".bancos')).one()
        assert tuple(linha) == ("banco", "atlas · stone", True, None)
        # A CHECK recusa banco sem agência.
        with pytest.raises(Exception, match="ck_bancos_banco_completo"):
            await sql(f'UPDATE "{r}".bancos SET agencia = NULL')
        await db.rollback()
        # Com carteira sem banco, não desce.
        await sql(f"INSERT INTO \"{r}\".bancos (tipo, nome) VALUES ('carteira', 'shopee · x')")
        with pytest.raises(RuntimeError, match="0698 não desce"):
            await rodar(m698, "downgrade")
        await db.rollback()
        await sql(f"DELETE FROM \"{r}\".bancos WHERE tipo = 'carteira'")
        await rodar(m698, "downgrade")
        colunas = (
            (
                await sql(
                    "SELECT column_name FROM information_schema.columns"
                    f" WHERE table_schema = '{r}' AND table_name = 'bancos' ORDER BY 1"
                )
            )
            .scalars()
            .all()
        )
        assert colunas == [
            "agencia",
            "banco",
            "company_id",
            "conta",
            "created_at",
            "id",
            "updated_at",
        ]
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
        await db.commit()
