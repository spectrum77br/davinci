"""M-361 (03/12/2026): Cadastros › Tag de envio — a Cidade de onde cada tag sai.

Mora em `produto_tag_cidades` (migration 0556; aqui o schema dos testes a cria pelo modelo). Cobre:
- GET "": `cidade` nas tags (null sem cidade e nos outros cadastros) e `tag_com_cidade`;
- POST: com e sem cidade; espaços nas pontas saem; vazia/null = sem cidade; 60 letras passa, 61
  e número dão 422 (nada grava); nos outros tipos a cidade é ignorada;
- PATCH: só a cidade, só o nome (a cidade fica), os dois, null apaga, ausente não mexe; nome
  recusado não grava a cidade; sair do tipo Tag de envio apaga a cidade;
- só administrador (403); renomear a tag mantém a cidade; apagar a tag apaga a cidade;
- GET /listas igual (só os nomes);
- Histórico: "Cidade" de/para, com a tag como item;
- sem a tabela no banco: listar, criar, editar e excluir como antes, sem cidade;
- a migration 0556 igual ao modelo, sobe e desce; a carga (só mostra; grava; repetida não duplica).
O ERP é falso (monkeypatch): nenhuma rede.
"""

from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path
from uuid import UUID

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import func, select, text

from app.config import get_settings
from app.historico import leitura as hleitura
from app.historico import nomes as hnomes
from app.models import (
    Base,
    HistoricoAcesso,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoTagCidade,
    UserRole,
)
from app.security.jwt import issue_session_token
from app.services import produto_cadastros as svc
from scripts import tag_cidade_carga_m361 as carga

pytestmark = pytest.mark.asyncio

CADS = "/api/produto-cadastros"
TAGS = (".cd", ".ci", ".dv", ".pi", ".ra", ".sp")
SBC = "São Bernardo do Campo"


@pytest.fixture
async def base(db):
    """Categoria e Tag de envio, com as 6 tags de hoje e uma categoria."""
    cat = ProdutoCadastroTipo(nome="Categoria", chave="categoria")
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave="tag_envio")
    db.add_all([cat, tag])
    await db.flush()
    db.add(ProdutoCadastro(tipo_id=cat.id, nome="Celular"))
    db.add_all([ProdutoCadastro(tipo_id=tag.id, nome=n) for n in TAGS])
    await db.commit()
    return {"categoria": cat.id, "tag": tag.id}


@pytest.fixture
def erp(monkeypatch):
    """ERP falso: nenhuma tag em uso (renomear e excluir passam sem confirmar)."""

    async def falso(tags=None, kits=False):
        return {"products": 0, "categories": {}, "without_category": 0, "tags": {}}

    monkeypatch.setattr(svc, "uso_no_erp", falso)


@pytest.fixture
async def sem_tabela(db):
    """O banco antes da migration 0556: a tabela sai do caminho e volta no fim."""
    tabela = f'"{Base.metadata.schema}".produto_tag_cidades'
    await db.execute(text(f"ALTER TABLE {tabela} RENAME TO produto_tag_cidades_fora"))
    await db.commit()
    yield
    await db.rollback()
    await db.execute(text(f"ALTER TABLE {tabela}_fora RENAME TO produto_tag_cidades"))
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


async def _cidades_no_banco(db) -> dict[str, str]:
    """{nome da tag: cidade}, lido direto da tabela."""
    q = select(ProdutoCadastro.nome, ProdutoTagCidade.cidade).join(
        ProdutoCadastro, ProdutoCadastro.id == ProdutoTagCidade.produto_cadastro_id
    )
    return dict((await db.execute(q)).tuples().all())


# ================================================================ leitura


async def test_lista_traz_a_cidade_so_nas_tags(client, make_user, auth_as, base, db):
    await _admin(make_user, auth_as)
    corpo = await _lista(client)
    assert corpo["tag_com_cidade"] is True, "a tabela existe no schema dos testes"
    assert all(c["cidade"] is None for c in corpo["cadastros"]), "sem carga, todas vazias"
    cd = await _linha(client, ".cd")
    r = await client.patch(f"{CADS}/{cd['id']}", json={"cidade": "Saltinho"})
    assert r.status_code == 200, r.text
    por_nome = {c["nome"]: c["cidade"] for c in (await _lista(client))["cadastros"]}
    assert por_nome == {
        "Celular": None,
        ".cd": "Saltinho",
        ".ci": None,
        ".dv": None,
        ".pi": None,
        ".ra": None,
        ".sp": None,
    }


async def test_listas_dos_filtros_continuam_so_com_os_nomes(client, make_user, auth_as, base):
    await _admin(make_user, auth_as)
    sp = await _linha(client, ".sp")
    await client.patch(f"{CADS}/{sp['id']}", json={"cidade": SBC})
    r = await client.get(f"{CADS}/listas")
    assert r.status_code == 200, r.text
    assert r.json()["tags_envio"] == list(TAGS)
    assert SBC not in str(r.json())


# ================================================================ criar


async def test_criar_com_e_sem_cidade(client, make_user, auth_as, base, db):
    await _admin(make_user, auth_as)
    tag = str(base["tag"])
    r = await client.post(CADS, json={"tipo_id": tag, "nome": ".sa", "cidade": "  Saltinho  "})
    assert r.status_code == 201, r.text
    assert (r.json()["nome"], r.json()["cidade"]) == (".sa", "Saltinho"), "espaço nas pontas sai"
    r = await client.post(CADS, json={"tipo_id": tag, "nome": ".us"})
    assert r.status_code == 201, r.text
    assert r.json()["cidade"] is None
    r = await client.post(CADS, json={"tipo_id": tag, "nome": ".rj", "cidade": None})
    assert r.status_code == 201 and r.json()["cidade"] is None
    r = await client.post(CADS, json={"tipo_id": tag, "nome": ".mg", "cidade": "   "})
    assert r.status_code == 201 and r.json()["cidade"] is None, "só espaços = vazia"
    assert await _cidades_no_banco(db) == {".sa": "Saltinho"}, "sem cidade, sem linha"
    # Outro tipo (Cor): a cidade é ignorada.
    cor = ProdutoCadastroTipo(nome="Cor", chave="cor")
    db.add(cor)
    await db.commit()
    r = await client.post(CADS, json={"tipo_id": str(cor.id), "nome": "Azul", "cidade": "Itu"})
    assert r.status_code == 201, r.text
    assert r.json()["cidade"] is None
    assert await _cidades_no_banco(db) == {".sa": "Saltinho"}


async def test_criar_60_letras_passa_61_e_numero_nao(client, make_user, auth_as, base, db):
    await _admin(make_user, auth_as)
    tag = str(base["tag"])
    sessenta = " " + "a" * 60 + " "  # 60 letras e um espaço em cada ponta
    r = await client.post(CADS, json={"tipo_id": tag, "nome": ".x1", "cidade": sessenta})
    assert r.status_code == 201, r.text
    assert r.json()["cidade"] == "a" * 60
    r = await client.post(CADS, json={"tipo_id": tag, "nome": ".x2", "cidade": "a" * 61})
    assert r.status_code == 422
    assert r.json()["detail"] == {"code": "cidade_longa", "mensagem": "A cidade vai até 60 letras."}
    r = await client.post(CADS, json={"tipo_id": tag, "nome": ".x3", "cidade": 123})
    assert r.status_code == 422
    nomes = {c["nome"] for c in (await _lista(client))["cadastros"]}
    assert ".x2" not in nomes and ".x3" not in nomes, "recusada: nem a tag grava"
    assert await _cidades_no_banco(db) == {".x1": "a" * 60}


async def test_criar_com_nome_repetido_nao_grava_a_cidade(client, make_user, auth_as, base, db):
    await _admin(make_user, auth_as)
    r = await client.post(CADS, json={"tipo_id": str(base["tag"]), "nome": ".CD", "cidade": "X"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "nome_repetido"
    assert await _cidades_no_banco(db) == {}


# ================================================================ editar


async def test_editar_so_cidade_so_nome_os_dois_e_apagar(client, make_user, auth_as, base, db, erp):
    await _admin(make_user, auth_as)
    cd = (await _linha(client, ".cd"))["id"]
    url = f"{CADS}/{cd}"
    # só a cidade
    r = await client.patch(url, json={"cidade": " Saltinho "})
    assert r.status_code == 200, r.text
    assert (r.json()["nome"], r.json()["cidade"]) == (".cd", "Saltinho")
    # a mesma (o lápis manda tipo e nome de sempre): nada muda
    lapis = {"tipo_id": str(base["tag"]), "nome": ".cd", "cidade": "Saltinho"}
    r = await client.patch(url, json=lapis)
    assert r.status_code == 200 and r.json()["cidade"] == "Saltinho"
    # só o nome: a cidade fica (ausente não mexe) — renomear acompanha
    r = await client.patch(url, json={"nome": ".cd2"})
    assert r.status_code == 200, r.text
    assert (r.json()["nome"], r.json()["cidade"]) == (".cd2", "Saltinho")
    assert await _cidades_no_banco(db) == {".cd2": "Saltinho"}
    # os dois
    r = await client.patch(url, json={"nome": ".cd", "cidade": "Itu"})
    assert (r.json()["nome"], r.json()["cidade"]) == (".cd", "Itu")
    # null apaga; vazia também
    r = await client.patch(url, json={"cidade": None})
    assert r.status_code == 200 and r.json()["cidade"] is None
    assert await _cidades_no_banco(db) == {}
    await client.patch(url, json={"cidade": "Itu"})
    r = await client.patch(url, json={"cidade": "  "})
    assert r.status_code == 200 and r.json()["cidade"] is None
    assert await _cidades_no_banco(db) == {}


async def test_editar_recusado_nao_grava_nada(client, make_user, auth_as, base, db, erp):
    await _admin(make_user, auth_as)
    sp = (await _linha(client, ".sp"))["id"]
    await client.patch(f"{CADS}/{sp}", json={"cidade": SBC})
    # nome repetido junto com a cidade: 409, a cidade fica a de antes
    r = await client.patch(f"{CADS}/{sp}", json={"nome": ".cd", "cidade": "Itu"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "nome_repetido"
    # cidade longa e número: 422, nada muda (nem o nome)
    r = await client.patch(f"{CADS}/{sp}", json={"nome": ".sp2", "cidade": "a" * 61})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "cidade_longa"
    r = await client.patch(f"{CADS}/{sp}", json={"cidade": 5})
    assert r.status_code == 422
    linha = await _linha(client, ".sp")
    assert linha["cidade"] == SBC
    assert await _cidades_no_banco(db) == {".sp": SBC}


async def test_sair_do_tipo_tag_apaga_a_cidade(client, make_user, auth_as, base, db, erp):
    await _admin(make_user, auth_as)
    cor = ProdutoCadastroTipo(nome="Cor", chave="cor")
    db.add(cor)
    await db.commit()
    dv = (await _linha(client, ".dv"))["id"]
    await client.patch(f"{CADS}/{dv}", json={"cidade": "Itu"})
    r = await client.patch(f"{CADS}/{dv}", json={"tipo_id": str(cor.id), "cidade": "Itu"})
    assert r.status_code == 200, r.text
    assert (r.json()["tipo_nome"], r.json()["cidade"]) == ("Cor", None)
    assert await _cidades_no_banco(db) == {}
    # e entrar no tipo Tag de envio já com a cidade
    r = await client.patch(f"{CADS}/{dv}", json={"tipo_id": str(base["tag"]), "cidade": "Itu"})
    assert r.status_code == 200, r.text
    assert (r.json()["tipo_nome"], r.json()["cidade"]) == ("Tag de envio", "Itu")
    assert await _cidades_no_banco(db) == {".dv": "Itu"}


@pytest.mark.parametrize("outra_apaga", [False, True])
async def test_duas_gravacoes_ao_mesmo_tempo_vale_a_ultima(
    client, make_user, auth_as, base, db, outra_apaga
):
    """Enquanto a outra gravação põe (tag ainda vazia) ou apaga a cidade, esta põe "Saltinho"."""
    await _admin(make_user, auth_as)
    cd = (await _linha(client, ".cd"))["id"]
    outra = ProdutoTagCidade(produto_cadastro_id=UUID(cd), cidade="Itu")
    db.add(outra)
    if outra_apaga:
        await db.commit()
        await db.delete(outra)
    await db.flush()  # a outra gravação, ainda sem commit
    esta = asyncio.create_task(client.patch(f"{CADS}/{cd}", json={"cidade": "Saltinho"}))
    await asyncio.sleep(0.5)  # já leu o banco de antes e espera a outra
    await db.commit()
    r = await esta
    assert r.status_code == 200, r.text
    assert r.json()["cidade"] == "Saltinho"
    assert await _cidades_no_banco(db) == {".cd": "Saltinho"}


async def test_apagar_a_tag_apaga_a_cidade(client, make_user, auth_as, base, db, erp):
    await _admin(make_user, auth_as)
    pi = (await _linha(client, ".pi"))["id"]
    ra = (await _linha(client, ".ra"))["id"]
    await client.patch(f"{CADS}/{pi}", json={"cidade": "Piracicaba"})
    await client.patch(f"{CADS}/{ra}", json={"cidade": "Ribeirão"})
    r = await client.delete(f"{CADS}/{pi}")
    assert r.status_code == 204, r.text
    assert await _cidades_no_banco(db) == {".ra": "Ribeirão"}
    n = (await db.execute(select(func.count()).select_from(ProdutoTagCidade))).scalar_one()
    assert n == 1


async def test_so_administrador_grava_a_cidade(client, make_user, auth_as, base, db, erp):
    await _admin(make_user, auth_as)
    cd = (await _linha(client, ".cd"))["id"]
    quase = await make_user(
        permissions={"cadastro_produtos": {"view": True, "edit": True, "delete": True}}
    )
    auth_as(quase)
    r = await client.patch(f"{CADS}/{cd}", json={"cidade": "Saltinho"})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "admin_only"
    r = await client.post(CADS, json={"tipo_id": str(base["tag"]), "nome": ".sa", "cidade": "X"})
    assert r.status_code == 403
    assert await _cidades_no_banco(db) == {}
    # quem só vê enxerga a coluna
    corpo = await _lista(client)
    assert corpo["tag_com_cidade"] is True


# ================================================================ sem a tabela (antes da migration)


async def test_sem_a_tabela_tudo_como_antes(client, make_user, auth_as, base, db, erp, sem_tabela):
    await _admin(make_user, auth_as)
    corpo = await _lista(client)
    assert corpo["tag_com_cidade"] is False
    assert all(c["cidade"] is None for c in corpo["cadastros"])
    tag = str(base["tag"])
    r = await client.post(CADS, json={"tipo_id": tag, "nome": ".sa", "cidade": "Saltinho"})
    assert r.status_code == 201, r.text
    assert r.json()["cidade"] is None
    r = await client.patch(f"{CADS}/{r.json()['id']}", json={"nome": ".sb", "cidade": "Itu"})
    assert r.status_code == 200, r.text
    assert (r.json()["nome"], r.json()["cidade"]) == (".sb", None)
    # só a cidade: nada muda
    sp = (await _linha(client, ".sp"))["id"]
    r = await client.patch(f"{CADS}/{sp}", json={"cidade": "Itu"})
    assert r.status_code == 200 and r.json()["cidade"] is None
    assert (await client.delete(f"{CADS}/{sp}")).status_code == 204


async def test_carga_sem_a_tabela_avisa_e_sai(db, base, sem_tabela, capsys):
    assert await carga.rodar(db, gravar=True) is False
    assert "Nada foi feito" in capsys.readouterr().out


# ================================================================ carga (item 7)


async def test_carga_mostra_grava_e_repetida_nao_duplica(db, base, capsys):
    await carga.rodar(db)
    assert ".cd → Saltinho" in capsys.readouterr().out
    assert await _cidades_no_banco(db) == {}, "conferir não grava"
    await carga.rodar(db, gravar=True)
    assert "Gravadas: 2" in capsys.readouterr().out
    assert await _cidades_no_banco(db) == {".cd": "Saltinho", ".sp": SBC}
    await carga.rodar(db, gravar=True)
    assert "Gravadas: 0" in capsys.readouterr().out
    assert await _cidades_no_banco(db) == {".cd": "Saltinho", ".sp": SBC}


async def test_carga_nao_troca_cidade_preenchida(db, base):
    sp = await db.scalar(select(ProdutoCadastro.id).where(ProdutoCadastro.nome == ".sp"))
    db.add(ProdutoTagCidade(produto_cadastro_id=sp, cidade="Itu"))
    await db.commit()
    await carga.rodar(db, gravar=True)
    assert await _cidades_no_banco(db) == {".cd": "Saltinho", ".sp": "Itu"}


# ================================================================ migration 0556


async def _catalogo(db, schema: str) -> dict:
    consultas = {
        "colunas": "SELECT column_name, udt_name, character_maximum_length, is_nullable, "
        "column_default FROM information_schema.columns "
        "WHERE table_schema = :s AND table_name = 'produto_tag_cidades' ORDER BY column_name",
        "constraints": "SELECT co.conname, replace(pg_get_constraintdef(co.oid), :s || '.', '') "
        "FROM pg_constraint co JOIN pg_class cl ON cl.oid = co.conrelid "
        "JOIN pg_namespace n ON n.oid = cl.relnamespace "
        "WHERE n.nspname = :s AND cl.relname = 'produto_tag_cidades' ORDER BY co.conname",
    }
    return {n: (await db.execute(text(q), {"s": schema})).all() for n, q in consultas.items()}


async def test_0556_igual_ao_modelo_e_desce(db):
    versoes = Path(__file__).resolve().parent.parent / "alembic" / "versions"
    spec = importlib.util.spec_from_file_location("m0556", versoes / "0556_tag_envio_cidade.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    do_modelo, rascunho = Base.metadata.schema, f"{Base.metadata.schema}_m0556"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    await db.execute(text(f'CREATE TABLE "{rascunho}".produto_cadastros (id uuid PRIMARY KEY)'))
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
            assert novo == await _catalogo(db, do_modelo)
            await (await db.connection()).run_sync(_rodar, "downgrade")
            await db.commit()
            assert (await _catalogo(db, rascunho))["colunas"] == []
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()


# ================================================================ Histórico


def _logar(client, user) -> None:
    """O Histórico pega a pessoa pelo cookie de sessão (não pelo auth_as)."""
    token, _, _ = issue_session_token(sub=user.open_id, role=user.role.value)
    client.cookies.set(get_settings().cookie_name, token)


async def test_historico_mostra_a_cidade_com_a_tag(client, make_user, db, base):
    assert hnomes.nome_tabela("produto_tag_cidades") == (
        "Cidade da tag de envio (Cadastros › Tag de envio)"
    )
    assert hnomes.nome_campo("cidade") == "Cidade"
    assert hleitura.ITEM_FKS["produto_tag_cidades"] == ("produto_cadastro_id",)
    assert hleitura.fks("produto_tag_cidades")["produto_cadastro_id"].name == "produto_cadastros"

    eu = await make_user(role=UserRole.ADMIN)
    db.add(HistoricoAcesso(user_id=eu.id, pode_gerenciar=True))
    await db.commit()
    _logar(client, eu)
    cd = next(c["id"] for c in (await client.get(CADS)).json()["cadastros"] if c["nome"] == ".cd")
    r = await client.patch(f"{CADS}/{cd}", json={"cidade": "Itu"})
    assert r.status_code == 200, r.text
    r = await client.patch(f"{CADS}/{cd}", json={"cidade": "Saltinho"})
    assert r.status_code == 200, r.text

    dados = (await client.get("/api/historico")).json()
    alts = [
        alt
        for i in dados["items"]
        for alt in i["alteracoes"]
        if alt["tabela"] == "produto_tag_cidades"
    ]
    assert {a["operacao"] for a in alts} == {"I", "U"}, dados["items"]
    troca = next(a for a in alts if a["operacao"] == "U")
    assert troca["entidade"] == "Cidade da tag de envio (Cadastros › Tag de envio)"
    assert troca["item"] == ".cd"
    campo = {c["nome"]: c for c in troca["campos"]}["Cidade"]
    assert (campo["antes"], campo["depois"]) == ("Itu", "Saltinho")
