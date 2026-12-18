"""M-869 (14/12/2026): Cadastros › Estoque › Tag de envio — o Fornecedor de cada tag (armazém).

Mora em `produto_tag_fornecedores` (migration 0646; aqui o schema dos testes a cria pelo modelo), no
molde da Cidade (tests/test_tag_envio_cidade_m361.py). Cobre:
- GET "": `fornecedor_id` e `fornecedor_nome` só nas tags, e `tag_com_fornecedor`;
- GET /fornecedores: só os de papel fornecedor, de A a Z, com a permissão do cadastro;
- POST e PATCH: escolher, trocar, tirar (null), ausente não mexe; cliente ou id que não existe dá
  422 fornecedor_invalido e nada grava; nos outros tipos é ignorado; só administrador grava;
- excluir o fornecedor do cadastro Financeiro deixa a tag sem fornecedor (sem erro);
- apagar a tag apaga a linha; sair do tipo Tag de envio tira o fornecedor;
- `tag_fornecedor.por_tag` (o que a Conferência lê);
- Histórico: "Fornecedor" de/para pelo nome, com a tag como item;
- sem a tabela no banco: tudo como antes; a migration 0646 igual ao modelo, sobe e desce.
O ERP é falso (monkeypatch): nenhuma rede.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import select, text

from app.config import get_settings
from app.historico import leitura as hleitura
from app.historico import nomes as hnomes
from app.models import (
    Base,
    HistoricoAcesso,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoTagFornecedor,
    UserRole,
)
from app.models.financeiro_contas import FinanceiroAgente
from app.security.jwt import issue_session_token
from app.services import produto_cadastros as svc
from app.services import tag_fornecedor

pytestmark = pytest.mark.asyncio

CADS = "/api/produto-cadastros"
TAGS = (".cd", ".dv", ".pi", ".sp")


@pytest.fixture
async def base(db):
    """Categoria e Tag de envio, com 4 tags; 3 fornecedores e 1 cliente no cadastro Financeiro."""
    cat = ProdutoCadastroTipo(nome="Categoria", chave="categoria")
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave="tag_envio")
    db.add_all([cat, tag])
    await db.flush()
    db.add(ProdutoCadastro(tipo_id=cat.id, nome="Celular"))
    db.add_all([ProdutoCadastro(tipo_id=tag.id, nome=n) for n in TAGS])
    agentes = {
        nome: FinanceiroAgente(papel=papel, nome=nome)
        for nome, papel in (
            ("mega", "fornecedor"),
            ("Armazém Sul", "fornecedor"),
            ("zeta", "fornecedor"),
            ("Shopee", "cliente"),
        )
    }
    db.add_all(agentes.values())
    await db.commit()
    return {"categoria": cat.id, "tag": tag.id, **{n: str(a.id) for n, a in agentes.items()}}


@pytest.fixture
def erp(monkeypatch):
    async def falso(tags=None, kits=False):
        return {"products": 0, "categories": {}, "without_category": 0, "tags": {}}

    monkeypatch.setattr(svc, "uso_no_erp", falso)


@pytest.fixture
async def sem_tabela(db):
    """O banco antes da migration 0646: a tabela sai do caminho e volta no fim."""
    tabela = f'"{Base.metadata.schema}".produto_tag_fornecedores'
    await db.execute(text(f"ALTER TABLE {tabela} RENAME TO produto_tag_fornecedores_fora"))
    await db.commit()
    yield
    await db.rollback()
    await db.execute(text(f"ALTER TABLE {tabela}_fora RENAME TO produto_tag_fornecedores"))
    await db.commit()


async def _admin(make_user, auth_as):
    u = await make_user(role=UserRole.ADMIN)
    auth_as(u)
    return u


async def _lista(client) -> dict:
    r = await client.get(CADS)
    assert r.status_code == 200, r.text
    return r.json()


async def _linha(client, nome: str, tipo: str = "Tag de envio") -> dict:
    linhas = (await _lista(client))["cadastros"]
    return next(c for c in linhas if (c["tipo_nome"], c["nome"]) == (tipo, nome))


async def _no_banco(db) -> dict[str, str | None]:
    """{nome da tag: nome do fornecedor}, lido direto da tabela."""
    q = (
        select(ProdutoCadastro.nome, FinanceiroAgente.nome)
        .join(ProdutoTagFornecedor, ProdutoTagFornecedor.produto_cadastro_id == ProdutoCadastro.id)
        .outerjoin(FinanceiroAgente, FinanceiroAgente.id == ProdutoTagFornecedor.fornecedor_id)
    )
    return dict((await db.execute(q)).tuples().all())


async def test_lista_e_opcoes(client, make_user, auth_as, base, db):
    await _admin(make_user, auth_as)
    corpo = await _lista(client)
    assert corpo["tag_com_fornecedor"] is True
    assert all(c["fornecedor_id"] is None for c in corpo["cadastros"])
    # A lista do campo: os parceiros ATIVOS (M-1099, 18/12/2026: o Cliente também; o inativo
    # não), de A a Z sem olhar maiúscula.
    zeta = await db.get(FinanceiroAgente, cd_id(base, "zeta"))
    zeta.ativo = False
    await db.commit()
    r = await client.get(f"{CADS}/fornecedores")
    assert r.status_code == 200, r.text
    assert [f["nome"] for f in r.json()] == ["Armazém Sul", "mega", "Shopee"]
    zeta.ativo = True
    await db.commit()
    assert set(r.json()[0]) == {"id", "nome"}
    cd = await _linha(client, ".cd")
    r = await client.patch(f"{CADS}/{cd['id']}", json={"fornecedor_id": base["mega"]})
    assert r.status_code == 200, r.text
    assert (r.json()["fornecedor_id"], r.json()["fornecedor_nome"]) == (base["mega"], "mega")
    por_nome = {c["nome"]: c["fornecedor_nome"] for c in (await _lista(client))["cadastros"]}
    assert por_nome == {"Celular": None, ".cd": "mega", ".dv": None, ".pi": None, ".sp": None}
    assert await tag_fornecedor.por_tag(db) == {".cd": (cd_id(base, "mega"), "mega")}
    # Quem só vê o cadastro lê a lista do campo; sem a permissão, não.
    auth_as(await make_user(permissions={"cadastro_produtos": {"view": True}}))
    assert (await client.get(f"{CADS}/fornecedores")).status_code == 200
    auth_as(await make_user(permissions={}))
    assert (await client.get(f"{CADS}/fornecedores")).status_code == 403


def cd_id(base, nome):
    from uuid import UUID

    return UUID(base[nome])


async def test_criar_trocar_tirar_e_recusas(client, make_user, auth_as, base, db, erp):
    await _admin(make_user, auth_as)
    tag = str(base["tag"])
    r = await client.post(CADS, json={"tipo_id": tag, "nome": ".ra", "fornecedor_id": base["zeta"]})
    assert r.status_code == 201, r.text
    assert r.json()["fornecedor_nome"] == "zeta"
    ra = r.json()["id"]
    # trocar; só o nome (o fornecedor fica); tirar
    r = await client.patch(f"{CADS}/{ra}", json={"fornecedor_id": base["mega"]})
    assert r.json()["fornecedor_nome"] == "mega"
    r = await client.patch(f"{CADS}/{ra}", json={"nome": ".rb"})
    assert (r.json()["nome"], r.json()["fornecedor_nome"]) == (".rb", "mega")
    assert await _no_banco(db) == {".rb": "mega"}
    r = await client.patch(f"{CADS}/{ra}", json={"fornecedor_id": None})
    assert r.status_code == 200 and r.json()["fornecedor_id"] is None
    assert await _no_banco(db) == {}
    # id que não existe: 422, nada grava (nem a tag nova). M-1099: o Cliente virou Parceiro (vale).
    for ruim in (str(uuid4()),):
        r = await client.patch(f"{CADS}/{ra}", json={"fornecedor_id": ruim})
        assert r.status_code == 422 and r.json()["detail"]["code"] == "fornecedor_invalido"
        r = await client.post(CADS, json={"tipo_id": tag, "nome": ".zz", "fornecedor_id": ruim})
        assert r.status_code == 422, r.text
    assert await _no_banco(db) == {}
    assert ".zz" not in {c["nome"] for c in (await _lista(client))["cadastros"]}
    r = await client.patch(f"{CADS}/{ra}", json={"fornecedor_id": base["Shopee"]})
    assert (r.status_code, r.json()["fornecedor_nome"]) == (200, "Shopee"), r.text
    r = await client.patch(f"{CADS}/{ra}", json={"fornecedor_id": None})
    assert await _no_banco(db) == {}
    # nos outros tipos o fornecedor é ignorado
    r = await client.post(
        CADS,
        json={"tipo_id": str(base["categoria"]), "nome": "Mala", "fornecedor_id": base["mega"]},
    )
    assert r.status_code in (201, 422), r.text  # a Categoria pede centro de custo (422 de sempre)
    assert await _no_banco(db) == {}


async def test_so_administrador_grava(client, make_user, auth_as, base, db, erp):
    await _admin(make_user, auth_as)
    cd = (await _linha(client, ".cd"))["id"]
    auth_as(
        await make_user(
            permissions={"cadastro_produtos": {"view": True, "edit": True, "delete": True}}
        )
    )
    r = await client.patch(f"{CADS}/{cd}", json={"fornecedor_id": base["mega"]})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "admin_only"
    assert await _no_banco(db) == {}
    assert (await _lista(client))["tag_com_fornecedor"] is True


async def test_excluir_o_fornecedor_ou_a_tag_e_sair_do_tipo(
    client, make_user, auth_as, base, db, erp
):
    await _admin(make_user, auth_as)
    ids = {n: (await _linha(client, n))["id"] for n in (".cd", ".dv", ".pi")}
    for nome, forn in ((".cd", "mega"), (".dv", "zeta"), (".pi", "Armazém Sul")):
        r = await client.patch(f"{CADS}/{ids[nome]}", json={"fornecedor_id": base[forn]})
        assert r.status_code == 200, r.text
    # O fornecedor sai do cadastro Financeiro: a tag fica sem fornecedor, sem erro.
    r = await client.delete(f"/api/financeiro/agentes/fornecedor/{base['mega']}")
    assert r.status_code == 204, r.text
    cd = await _linha(client, ".cd")
    assert (cd["fornecedor_id"], cd["fornecedor_nome"]) == (None, None)
    assert ".cd" not in await tag_fornecedor.por_tag(db)
    # Apagar a tag apaga a linha dela.
    assert (await client.delete(f"{CADS}/{ids['.dv']}")).status_code == 204
    assert ".dv" not in await _no_banco(db)
    # Sair do tipo Tag de envio tira o fornecedor.
    r = await client.post(CADS + "/tipos", json={"nome": "Outro"})
    assert r.status_code == 201, r.text
    r = await client.patch(
        f"{CADS}/{ids['.pi']}", json={"tipo_id": r.json()["id"], "confirmar": True}
    )
    assert r.status_code == 200, r.text
    assert r.json()["fornecedor_id"] is None and ".pi" not in await _no_banco(db)


async def test_sem_a_tabela_tudo_como_antes(client, make_user, auth_as, base, db, erp, sem_tabela):
    await _admin(make_user, auth_as)
    corpo = await _lista(client)
    assert corpo["tag_com_fornecedor"] is False
    assert all(c["fornecedor_id"] is None for c in corpo["cadastros"])
    assert await tag_fornecedor.por_tag(db) == {}
    tag = str(base["tag"])
    r = await client.post(CADS, json={"tipo_id": tag, "nome": ".sa", "fornecedor_id": base["mega"]})
    assert r.status_code == 201 and r.json()["fornecedor_id"] is None
    r = await client.patch(
        f"{CADS}/{r.json()['id']}", json={"nome": ".sb", "fornecedor_id": base["mega"]}
    )
    assert r.status_code == 200 and (r.json()["nome"], r.json()["fornecedor_id"]) == (".sb", None)
    sp = (await _linha(client, ".sp"))["id"]
    assert (await client.delete(f"{CADS}/{sp}")).status_code == 204


async def _catalogo(db, schema: str) -> dict:
    consultas = {
        "colunas": "SELECT column_name, udt_name, is_nullable, column_default "
        "FROM information_schema.columns "
        "WHERE table_schema = :s AND table_name = 'produto_tag_fornecedores' ORDER BY column_name",
        "constraints": "SELECT co.conname, replace(pg_get_constraintdef(co.oid), :s || '.', '') "
        "FROM pg_constraint co JOIN pg_class cl ON cl.oid = co.conrelid "
        "JOIN pg_namespace n ON n.oid = cl.relnamespace "
        "WHERE n.nspname = :s AND cl.relname = 'produto_tag_fornecedores' ORDER BY co.conname",
    }
    return {n: (await db.execute(text(q), {"s": schema})).all() for n, q in consultas.items()}


async def test_0646_igual_ao_modelo_e_desce(db):
    versoes = Path(__file__).resolve().parent.parent / "alembic" / "versions"
    spec = importlib.util.spec_from_file_location("m0646", versoes / "0646_tag_envio_fornecedor.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.down_revision == "0645_melhor_envio_envios"

    do_modelo, rascunho = Base.metadata.schema, f"{Base.metadata.schema}_m0646"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    await db.execute(text(f'CREATE TABLE "{rascunho}".produto_cadastros (id uuid PRIMARY KEY)'))
    await db.execute(text(f'CREATE TABLE "{rascunho}".financeiro_agentes (id uuid PRIMARY KEY)'))
    await db.commit()

    def _rodar(conn, passo: str) -> None:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, passo)()

    mod.SCHEMA = rascunho
    try:
        for _volta in range(2):
            await (await db.connection()).run_sync(_rodar, "upgrade")
            await db.commit()
            novo = await _catalogo(db, rascunho)
            assert novo["colunas"]
            # M-1105 (migration 0703): a Empresa pagadora entrou depois, na mesma tabela.
            modelo = await _catalogo(db, do_modelo)
            depois = {
                "colunas": [c for c in modelo["colunas"] if c[0] != "company_id"],
                "constraints": [c for c in modelo["constraints"] if "company_id" not in c[0]],
            }
            assert len(depois["colunas"]) == len(modelo["colunas"]) - 1
            assert novo == depois
            await (await db.connection()).run_sync(_rodar, "downgrade")
            await db.commit()
            assert (await _catalogo(db, rascunho))["colunas"] == []
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()


def _logar(client, user) -> None:
    token, _, _ = issue_session_token(sub=user.open_id, role=user.role.value)
    client.cookies.set(get_settings().cookie_name, token)


async def test_historico_mostra_o_fornecedor_com_a_tag(client, make_user, db, base):
    assert hnomes.nome_tabela("produto_tag_fornecedores") == (
        "Fornecedor da tag de envio (Cadastros › Tag de envio)"
    )
    assert hnomes.nome_campo("fornecedor_id") == "Fornecedor"
    assert hleitura.ITEM_FKS["produto_tag_fornecedores"] == ("produto_cadastro_id",)

    eu = await make_user(role=UserRole.ADMIN)
    db.add(HistoricoAcesso(user_id=eu.id, pode_gerenciar=True))
    await db.commit()
    _logar(client, eu)
    cd = next(c["id"] for c in (await client.get(CADS)).json()["cadastros"] if c["nome"] == ".cd")
    for forn in ("mega", "zeta"):
        r = await client.patch(f"{CADS}/{cd}", json={"fornecedor_id": base[forn]})
        assert r.status_code == 200, r.text

    dados = (await client.get("/api/historico")).json()
    alts = [
        alt
        for i in dados["items"]
        for alt in i["alteracoes"]
        if alt["tabela"] == "produto_tag_fornecedores"
    ]
    assert {a["operacao"] for a in alts} == {"I", "U"}, dados["items"]
    troca = next(a for a in alts if a["operacao"] == "U")
    assert troca["entidade"] == "Fornecedor da tag de envio (Cadastros › Tag de envio)"
    assert troca["item"] == ".cd"
    campo = {c["nome"]: c for c in troca["campos"]}["Fornecedor"]
    assert (campo["antes"], campo["depois"]) == ("mega", "zeta")
