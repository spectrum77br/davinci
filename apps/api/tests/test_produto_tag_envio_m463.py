"""M-463 (04/12/2026): a Tag de envio do produto sem tag no código.

Os casos comuns com a tela (erp_local_tests/tag_envio_casos.json), o GET/PUT do cadastro e as
recusas, a trava em Cadastros › Tag de envio, o mapa de /listas, a migration 0567 e a carga. Só
dados FALSOS; nenhuma rede.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
import json
import re
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.historico import leitura
from app.models import (
    Base,
    CentroCusto,
    HistoricoAlteracao,
    Product,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    ProdutoRegraCondicao,
    UserRole,
)
from app.models.produto_cadastro import CHAVE_CONDICAO, CHAVE_TAG_ENVIO
from app.routers import produto_cadastros as rota_cadastros
from app.security.jwt import issue_session_token
from app.services import estoque_movimentacao as mov
from app.services import produto_tag_envio as ptag
from scripts import produto_tag_envio_carga_m463 as carga
from tests.conftest import TEST_SCHEMA

_RAIZ = Path(__file__).resolve().parent.parent
CASOS = json.loads((_RAIZ / "erp_local_tests" / "tag_envio_casos.json").read_text(encoding="utf-8"))
ROTA = "/api/produto-regras"
CADS = "/api/produto-cadastros"


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user):
    admin = await make_user(role=UserRole.ADMIN)
    tipo = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    livre = ProdutoCadastroTipo(nome="Livre")
    condicao = ProdutoCadastroTipo(nome="Condição", chave=CHAVE_CONDICAO)
    celular = CentroCusto(nome="Celular")
    db.add_all([tipo, livre, condicao, celular])
    await db.flush()
    tags = {t: ProdutoCadastro(tipo_id=tipo.id, nome=t) for t in CASOS["tags"]}
    salvado = ProdutoCadastro(tipo_id=condicao.id, nome="Salvado")
    db.add_all([*tags.values(), salvado, ProdutoCadastro(tipo_id=condicao.id, nome="Novo")])
    await db.execute(
        text(
            f'CREATE TABLE IF NOT EXISTS "{TEST_SCHEMA}".pricing_product_variant ('
            " pricing_product_id uuid NOT NULL, segment_id uuid, variant_norm text NOT NULL,"
            " vlen int NOT NULL)"
        )
    )
    await db.commit()
    return SimpleNamespace(
        admin=admin,
        livre=livre.id,
        celular=celular.id,
        salvado=salvado.id,
        tags={t: c.id for t, c in tags.items()},
    )


def _produto(dono, sku: str, **campos) -> Product:
    return Product(user_id=dono.id, sku=sku, name=f"P {sku}", stock=1, min_stock=0, **campos)


async def _gravadas(db: AsyncSession) -> dict[str, str]:
    await db.commit()  # relê o que a rota gravou
    return await ptag.tags_gravadas(db)


# ================================================================ a regra


@pytest.mark.parametrize("caso", CASOS["casos"], ids=lambda c: f"{c['codigo']} {c['gravadas']}")
def test_os_casos_da_tela(caso):
    tags, gravadas = CASOS["tags"], caso["gravadas"]
    lida = mov.tag_do_codigo(caso["codigo"], caso["categoria"], tags, gravadas)
    assert lida == (caso["tag"], caso["escrita"])
    # Sem o .cd padrão da mala (só dos quadros de estoque), é a mesma tag.
    if caso["escrita"] or gravadas:
        assert ptag.tag_de_envio(caso["codigo"], tags, gravadas) == caso["tag"]


def test_tag_que_saiu_de_cadastros_nao_vale():
    assert ptag.tag_de_envio("z0218", [".sp"], {"z0218": ".dv"}) is None
    assert mov.tag_do_codigo("z0218", "Celular", [".sp"], {"z0218": ".dv"}) == (None, False)


# ================================================================ o cadastro do produto


@pytest.mark.asyncio
async def test_grava_le_e_apaga(client, auth_as, cena, db):
    auth_as(cena.admin)
    for valor in (".dv", "dv", " .DV "):
        r = await client.put(f"{ROTA}/Z0218", json={"tag_envio": valor})
        assert (r.status_code, r.json()["tag_envio"]) == (200, ".dv"), r.text
        assert await _gravadas(db) == {"z0218": ".dv"}
        # A mesma chave: o código com tag não mostra, não troca e não apaga a do z0218.
        assert (await client.get(f"{ROTA}/z0218.sp")).json()["tag_envio"] is None
        for outro in (".ra", None):
            r = await client.put(f"{ROTA}/z0218.sp", json={"tag_envio": outro})
            assert r.status_code == 400
        assert (await client.get(f"{ROTA}/z0218")).json()["tag_envio"] == ".dv"
        vazio = None if valor == "dv" else ""
        r = await client.put(f"{ROTA}/z0218", json={"tag_envio": vazio})
        assert (r.status_code, r.json()["tag_envio"]) == (200, None), r.text
        assert await _gravadas(db) == {}


@pytest.mark.asyncio
async def test_o_fim_que_virou_tag_depois_vale_mais_que_o_cadastro(client, auth_as, cena, db):
    auth_as(cena.admin)
    r = await client.put(f"{ROTA}/z2827.us", json={"tag_envio": ".dv"})
    assert (r.status_code, r.json()["tag_envio"]) == (200, ".dv"), r.text
    tipo = await db.scalar(select(ProdutoCadastroTipo.id).filter_by(chave=CHAVE_TAG_ENVIO))
    db.add(ProdutoCadastro(tipo_id=tipo, nome=".us"))
    await db.commit()
    lido = (await client.get(f"{ROTA}/z2827.us")).json()
    assert (lido["sku_base"], lido["tag_envio"]) == ("z2827", None)


@pytest.mark.asyncio
async def test_recusas_sem_gravar(client, auth_as, cena, db):
    db.add(_produto(cena.admin, "b019.12.24", situacao="A", formato="E"))
    await db.commit()
    auth_as(cena.admin)
    for sku, valor, mensagem in (
        ("dg010+a020", ".dv", "Kit não tem Tag de envio própria."),
        ("b019.12.24", ".dv", "Kit não tem Tag de envio própria."),
        ("dg057.sp", ".dv", "O código dg057.sp já termina em .sp: a tag é a do código."),
        ("z0218", ".us", "Escolha uma tag de Cadastros › Produtos › Tag de envio."),
        ("z0218", 5, "Escolha uma tag de Cadastros › Produtos › Tag de envio."),
    ):
        r = await client.put(f"{ROTA}/{sku}", json={"tag_envio": valor, "modelo": "X"})
        assert (r.status_code, r.json()["detail"]["message"]) == (400, mensagem), (sku, valor)
    assert (await db.execute(select(func.count()).select_from(ProdutoRegra))).scalar_one() == 0


@pytest.mark.asyncio
async def test_so_o_administrador_grava(client, auth_as, cena, make_user, db):
    auth_as(await make_user(permissions={"tabela_precos_produtos": {"view": True}}))
    assert (await client.put(f"{ROTA}/z0218", json={"tag_envio": ".dv"})).status_code == 403
    assert await _gravadas(db) == {}


@pytest.mark.asyncio
async def test_historico_mostra_a_tag_pelo_nome(client, cena, db):
    token, _, _ = issue_session_token(sub=cena.admin.open_id, role=cena.admin.role.value)
    client.cookies.set(get_settings().cookie_name, token)
    for valor in (".dv", ".cd"):
        r = await client.put(f"{ROTA}/z0218", json={"tag_envio": valor})
        assert r.status_code == 200, r.text
    alteracoes = (
        await db.execute(
            select(HistoricoAlteracao)
            .where(HistoricoAlteracao.tabela == "produto_regras")
            .order_by(HistoricoAlteracao.id)
        )
    ).scalars()
    ultima = alteracoes.all()[-1]
    campos = leitura.campos(ultima, await leitura.nomes_de_fk(db, [ultima]))
    mudou = next(c for c in campos if c["campo"] == "tag_envio_id")
    assert (mudou["nome"], mudou["antes"], mudou["depois"]) == ("Tag de envio", ".dv", ".cd")


@pytest.mark.asyncio
async def test_gravar_so_vazio_nao_troca(cena, db):
    db.add(ProdutoRegra(sku_base="z0218", centro_custo_id=cena.celular))
    await db.commit()
    assert await ptag.gravar(db, "Z0218", ".dv", ator=cena.admin.id)
    assert not await ptag.gravar(db, "z0218", ".dv", ator=cena.admin.id), "já é a mesma"
    assert not await ptag.gravar(db, "z0218", ".cd", ator=None, so_vazio=True)
    assert await ptag.gravar(db, "z2828", ".cd", ator=None, so_vazio=True)
    with pytest.raises(ptag.TagEnvioRecusadaError):
        await ptag.gravar(db, "z0218", "", ator=None)
    await db.commit()
    assert await _gravadas(db) == {"z0218": ".dv", "z2828": ".cd"}
    regra = await db.get(ProdutoRegra, "z0218", populate_existing=True)
    assert (regra.centro_custo_id, regra.atualizado_por) == (cena.celular, cena.admin.id)


# ================================================================ Cadastros › Tag de envio


@pytest.mark.asyncio
async def test_listas_e_a_tag_em_uso_nao_sai(client, auth_as, cena, make_user, db, monkeypatch):
    for sku in ("z2815", "z0218"):
        await ptag.gravar(db, sku, ".dv", ator=None)
    await db.commit()
    auth_as(await make_user(permissions={}))
    r = await client.get(f"{CADS}/listas")
    assert list(r.json()["tags_produtos"].items()) == [("z0218", ".dv"), ("z2815", ".dv")]
    auth_as(cena.admin)
    url = f"{CADS}/{cena.tags['.dv']}"
    esperado = {
        "code": "tag_no_produto",
        "produtos": 2,
        "mensagem": "2 produtos usam a Tag de envio “.dv” no cadastro: z0218, z2815. Troque a Tag "
        "de envio desses produtos antes.",
    }
    uso = (await client.get(f"{url}/uso")).json()
    assert (uso["bloqueia"], uso["mensagem"]) == (True, esperado["mensagem"])
    for pedido in (
        client.delete(f"{url}?confirmar=true"),
        client.patch(url, json={"tipo_id": str(cena.livre), "confirmar": True}),
    ):
        r = await pedido
        assert (r.status_code, r.json()["detail"]) == (409, esperado)
    # A corrida que passa pela conferência: o banco segura.
    de_verdade, vezes = rota_cadastros.produtos_com_tag_envio, []

    async def ninguem_na_1a(*args):
        vezes.append(1)
        return [] if len(vezes) == 1 else await de_verdade(*args)

    async def erp(*_args, **_kw):
        return {"categories": {}, "tags": {}}

    monkeypatch.setattr(rota_cadastros, "produtos_com_tag_envio", ninguem_na_1a)
    monkeypatch.setattr(rota_cadastros.svc, "uso_no_erp", erp)
    r = await client.delete(url)
    assert (r.status_code, r.json()["detail"]) == (409, esperado)
    # Renomear pode (o produto guarda o id) e, sem uso, a tag sai.
    assert (await client.patch(url, json={"nome": ".dx"})).status_code == 200
    assert (await client.get(f"{ROTA}/z0218")).json()["tag_envio"] == ".dx"
    for sku in ("z2815", "z0218"):
        assert (await client.put(f"{ROTA}/{sku}", json={"tag_envio": None})).status_code == 200
    assert (await client.delete(url)).status_code == 204


# ================================================================ migration 0567


@pytest.mark.asyncio
async def test_migration_0567_sobe_vazia_e_so_desce_sem_tag(cena, db):
    arquivo = _RAIZ / "alembic" / "versions" / "0567_produto_tag_envio.py"
    spec = importlib.util.spec_from_file_location("migration_0567", arquivo)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    modelo = Base.metadata.schema

    async def passo(nome: str) -> None:
        def rodar(conn) -> None:
            with Operations.context(MigrationContext.configure(conn)):
                getattr(mod, nome)()

        await (await db.connection()).run_sync(rodar)
        await db.commit()

    async def estrutura(schema: str) -> list[str]:
        linhas = await db.execute(
            text(
                "SELECT pg_get_constraintdef(c.oid) || ' ' || c.conname FROM pg_constraint c"
                " WHERE c.conrelid = to_regclass(:t) AND c.conname LIKE '%tag_envio%'"
                " UNION ALL SELECT i.indexdef FROM pg_indexes i WHERE i.schemaname = :s"
                " AND i.indexname LIKE 'ix_produto_regras_tag%'"
            ),
            {"t": f"{schema}.produto_regras", "s": schema},
        )
        return sorted(x.replace(f"{schema}.", "") for x in linhas.scalars())

    do_modelo = await estrutura(modelo)
    assert len(do_modelo) == 2
    rascunho = f"{modelo}_m0567"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    for tabela in ("produto_cadastros", "produto_regras"):
        await db.execute(
            text(f'CREATE TABLE "{rascunho}".{tabela} (LIKE "{modelo}".{tabela} INCLUDING ALL)')
        )
    regras = f'"{rascunho}".produto_regras'
    await db.execute(text(f"ALTER TABLE {regras} DROP COLUMN tag_envio_id"))
    await db.execute(
        text(
            f'INSERT INTO "{rascunho}".produto_cadastros SELECT * FROM "{modelo}".produto_cadastros'
        )
    )
    await db.execute(text(f"INSERT INTO {regras} (sku_base) VALUES ('z0218')"))
    await db.commit()
    mod.SCHEMA = rascunho
    try:
        await passo("upgrade")
        assert await estrutura(rascunho) == do_modelo
        await db.execute(text(f"UPDATE {regras} SET tag_envio_id = :t"), {"t": cena.tags[".dv"]})
        await db.commit()
        with pytest.raises(RuntimeError, match=r"A 0567 não desce: há 1 produto"):
            await passo("downgrade")
        await db.rollback()
        await db.execute(text(f"UPDATE {regras} SET tag_envio_id = NULL"))
        await db.commit()
        await passo("downgrade")
        assert await estrutura(rascunho) == []
        await passo("upgrade")
        assert await estrutura(rascunho) == do_modelo
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()


# ================================================================ a carga


async def _estado(db: AsyncSession) -> tuple:
    await db.commit()
    regras = await db.execute(select(ProdutoRegra.sku_base, ProdutoRegra.centro_custo_id))
    marcas = await db.execute(select(ProdutoRegraCondicao.sku_base))
    return (
        await ptag.tags_gravadas(db),
        {b for b, centro in regras if centro is not None},
        set(marcas.scalars()),
    )


@pytest.mark.asyncio
async def test_carga_simula_grava_repete_e_desfaz(cena, db, capsys):
    dia = date(2026, 12, 4)
    copia = f"{TEST_SCHEMA}.produto_regras_backup_m463_20261204"
    codigos = {c: t for t, lista in carga.TAGS.items() for c in lista}
    assert len(codigos) == 24
    for sku in codigos:
        if sku not in ("z0217", "z2815"):  # não existe; excluído (abaixo)
            db.add(_produto(cena.admin, sku, situacao="A", formato="S"))
    db.add(_produto(cena.admin, "z2815", situacao="E", formato="S"))
    db.add(ProdutoRegra(sku_base="zabs-01", tag_envio_id=cena.tags[".sp"]))  # escolhida na tela
    db.add(ProdutoRegra(sku_base="z2826", modelo="X"))
    await db.commit()
    vazio = ({"zabs-01": ".sp"}, set(), set())

    assert await carga.rodar(db, dia=dia) == 21
    saida = capsys.readouterr().out
    assert "PULADO z0217: não está no Estoque" in saida and "PULADO z2815" in saida
    assert "z2826 | P z2826 | centro gravado — → Celular | Condição — | — → .dv" in saida
    assert "zABS-01 | P zABS-01 | centro gravado — | Condição — | já tinha .sp" in saida
    assert await _estado(db) == vazio
    assert await db.scalar(text(f"SELECT to_regclass('{copia}')")) is None

    cheio = (
        {c.lower(): t for c, t in codigos.items() if c not in ("z0217", "z2815")}
        | {"zabs-01": ".sp"},
        {"z2826"},
        {"z2827.us"},
    )
    try:
        assert await carga.rodar(db, gravar=True, dia=dia) == 21
        assert await _estado(db) == cheio
        assert await carga.rodar(db, gravar=True, dia=dia) == 0
        assert await _estado(db) == cheio
        linhas = await db.execute(text(f"SELECT sku_base, antes->>'modelo' FROM {copia}"))
        guardadas = dict(linhas.tuples().all())
        assert len(guardadas) == 21 and guardadas["z2826"] == "X" and guardadas["z0218"] is None

        # O comando de desfazer do topo do roteiro, no schema do teste.
        sql = re.search(r"BEGIN;(.*)COMMIT;", carga.__doc__, re.S).group(1)
        sql = sql.replace("davinci.", f"{TEST_SCHEMA}.").replace("<AAAAMMDD>", "20261204")
        for comando in filter(str.strip, sql.split(";")):
            await db.execute(text(comando))
        await db.commit()
        assert await _estado(db) == vazio
    finally:
        await db.rollback()
        await db.execute(text(f"DROP TABLE IF EXISTS {copia}"))
        await db.commit()


@pytest.mark.asyncio
async def test_carga_para_sem_a_tag_em_cadastros(cena, db):
    await db.execute(
        text(f"DELETE FROM {TEST_SCHEMA}.produto_cadastros WHERE nome = '.dv'"),
    )
    await db.commit()
    with pytest.raises(SystemExit, match="falta em Cadastros"):
        await carga.rodar(db, gravar=True)
