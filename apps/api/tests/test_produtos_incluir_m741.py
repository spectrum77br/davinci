"""M-741 (10/12/2026): Estoque › Incluir › Novo produto — POST /api/produtos-incluir e /previa.

De ponta a ponta: a rota do DaVinci fala com o Estoque DE VERDADE (o aplicativo do ERP num arquivo
de teste, na base já sem o armazém no código), sem rede. Os obrigatórios ("Falta preencher: …"),
um problema e nada criado, o produto numa linha só sem armazém, os kits do celular criados
sozinhos com a Descrição e o Custo somado, a mesma chave que não cria duas vezes, e o Copiar
produto que saiu (410).
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.erp_local import migrar_sem_armazem
from app.erp_local.api import create_app
from app.erp_local.core import LocalERP
from app.models import (
    Base,
    CentroCusto,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoComposicaoTexto,
    ProdutoRegra,
    ProdutoRegraCondicao,
    Segment,
    UserRole,
)
from app.models.produto_cadastro import (
    CHAVE_CATEGORIA,
    CHAVE_COMPOSICAO,
    CHAVE_CONDICAO,
    CHAVE_COR,
    CHAVE_TAG_ENVIO,
)
from app.services import produto_incluir as svc

pytestmark = pytest.mark.asyncio

_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0603_composicao_texto_descricao.py"

URL = "/api/produtos-incluir"
PREVIA = f"{URL}/previa"
NCM = "85171300"
DUIMP = "produto importado duimp 26BR0001398015-8"
CHAVE = "chave-da-tela-0001"
OS_11 = (
    "Falta preencher: Descrição, Cor, Formato, Código (SKU), Centro de custo, Categoria, "
    "Categoria de venda, Condição, Custo, NCM, DUIMP padrão."
)


def _estoque(caminho, monkeypatch):
    """O Estoque de teste: a001 (5,00), a003 (7,00) e a020 (20,00) ativos, as categorias, os
    armazéns lidos e a base já na forma nova (um produto por número)."""
    monkeypatch.setenv("ERP_ESTOQUE_PONTE", "0")
    monkeypatch.delenv("ERP_TRUST_PROXY", raising=False)
    monkeypatch.setenv("ERP_ALLOWED_HOSTS", "erp")  # o nome por que o DaVinci chama o Estoque
    aplicativo = create_app(caminho)
    erp = LocalERP(caminho)
    for sku, custo in (("a001", "5"), ("a003", "7"), ("a020", "20")):
        erp.command(
            str(uuid4()), "product.create", {"sku": sku, "name": "Peça " + sku, "cost_price": custo}
        )
    with erp.connection() as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS envio_tags (id INTEGER PRIMARY KEY CHECK(id=1),"
            " nomes TEXT NOT NULL, lida_em TEXT NOT NULL)"
        )
        db.execute(
            "INSERT OR REPLACE INTO envio_tags VALUES (1,?,'agora')",
            (json.dumps([".cd", ".ci", ".dv"]),),
        )
        for nome in ("Celular", "Celular Kit", "Acessórios", "Mala", "Insumos"):
            db.execute(
                "INSERT OR IGNORE INTO own_categories VALUES (?,NULL,?,'active',1,'{}','x')",
                (nome.lower().replace(" ", "-"), nome),
            )
        db.execute("BEGIN IMMEDIATE")
        plano = migrar_sem_armazem.plano(db)
        migrar_sem_armazem.aplicar(db, plano, "agora")
        db.commit()
    return aplicativo


def _linhas(caminho, sql, *args):
    with sqlite3.connect(caminho) as db:
        return [tuple(r) for r in db.execute(sql, args)]


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user, monkeypatch, tmp_path):
    caminho = tmp_path / "erp.sqlite3"
    aplicativo = _estoque(caminho, monkeypatch)
    monkeypatch.setattr(svc, "_TRANSPORTE_ERP", httpx.ASGITransport(app=aplicativo))
    admin = await make_user(role=UserRole.ADMIN)
    vendedor = await make_user(role=UserRole.USER)
    tipos = {
        chave: ProdutoCadastroTipo(nome=nome, chave=chave)
        for chave, nome in (
            (CHAVE_TAG_ENVIO, "Tag de envio"),
            (CHAVE_COR, "Cor"),
            (CHAVE_CONDICAO, "Condição"),
            (CHAVE_CATEGORIA, "Categoria"),
            (CHAVE_COMPOSICAO, "Estoque composição"),
        )
    }
    db.add_all(tipos.values())
    await db.flush()
    db.add_all(
        ProdutoCadastro(tipo_id=tipos[CHAVE_TAG_ENVIO].id, nome=t) for t in (".cd", ".ci", ".dv")
    )
    cor = ProdutoCadastro(tipo_id=tipos[CHAVE_COR].id, nome="Preto")
    novo = ProdutoCadastro(tipo_id=tipos[CHAVE_CONDICAO].id, nome="Novo")
    db.add_all([cor, novo])
    centros: dict[str, CentroCusto] = {}
    cv: dict[tuple[str, str], Segment] = {}
    for nome, filhas in (
        ("Celular", ("varejo", "avulso")),
        ("Mala", ("varejo",)),
        ("Insumos", ()),
    ):
        raiz = Segment(name=nome, slug=f"m741-{nome.lower()}")
        db.add(raiz)
        await db.flush()
        for i, f in enumerate(filhas):
            cv[(nome, f)] = Segment(
                name=f, slug=f"m741-{nome.lower()}-{f}", parent_id=raiz.id, sort_order=i
            )
            db.add(cv[(nome, f)])
        centros[nome] = CentroCusto(nome=nome, segment_id=raiz.id)
        db.add(centros[nome])
    await db.flush()
    db.add_all(
        ProdutoCadastro(tipo_id=tipos[CHAVE_CATEGORIA].id, nome=n, centro_custo_id=centros[c].id)
        for n, c in (
            ("Celular", "Celular"),
            ("Celular Kit", "Celular"),
            ("Acessórios", "Celular"),
            ("Mala", "Mala"),
            ("Insumos", "Insumos"),
        )
    )
    # Fora da ordem e com espaço, de propósito: os kits saem pela ordem do nome, com a estrutura
    # limpa. O Kit 9 não tem texto: o kit dele nasce só com a Descrição do celular.
    for nome, estrutura, texto in (
        ("Kit 7", "+a020", "+ Óculos"),
        ("Kit 1", " + A001 ", "+ Fone"),
        ("Kit 9", "+a003+a020", None),
    ):
        comp = ProdutoCadastro(
            tipo_id=tipos[CHAVE_COMPOSICAO].id,
            nome=nome,
            estrutura=estrutura,
            centro_custo_id=centros["Celular"].id,
        )
        db.add(comp)
        await db.flush()
        if texto:
            db.add(ProdutoComposicaoTexto(produto_cadastro_id=comp.id, texto=texto))
    await db.commit()

    def corpo(**troca):
        base = {
            "sku": "dg200",
            "kind": "simple",
            "name": "Celular Uranyx X",
            "cost_price": "100,00",
            "category": "Celular",
            "cor_id": str(cor.id),
            "centro_custo_id": str(centros["Celular"].id),
            "categoria_venda_id": str(cv[("Celular", "varejo")].id),
            "condicao_id": str(novo.id),
            "ncm": NCM,
            "duimp_padrao": DUIMP,
        }
        base.update(troca)
        return {k: v for k, v in base.items() if v is not None}

    return SimpleNamespace(
        admin=admin,
        vendedor=vendedor,
        corpo=corpo,
        cor=cor,
        novo=novo,
        centros=centros,
        cv=cv,
        erp=lambda sql, *a: _linhas(caminho, sql, *a),
    )


async def _post(client, url, corpo, chave=CHAVE):
    return await client.post(url, json=corpo, headers={"Idempotency-Key": chave} if chave else {})


async def _regras(db: AsyncSession) -> dict[str, ProdutoRegra]:
    linhas = (await db.execute(select(ProdutoRegra))).scalars().all()
    return {r.sku_base: r for r in linhas}


async def test_so_administrador_e_o_copiar_saiu(client, auth_as, cena):
    auth_as(cena.vendedor)
    for url in (URL, PREVIA, "/api/produtos-copiar", "/api/produtos-copiar/previa"):
        assert (await _post(client, url, cena.corpo())).status_code == 403, url
    auth_as(cena.admin)
    for url in ("/api/produtos-copiar", "/api/produtos-copiar/previa"):
        saiu = await _post(client, url, {"sku": "dg200.cd", "tag": ".ci"})
        assert (saiu.status_code, saiu.json()["detail"]["message"]) == (
            410,
            "O Copiar produto saiu: use Incluir › Novo produto ou a Entrada no armazém.",
        )
    sem_chave = await _post(client, URL, cena.corpo(), chave=None)
    assert sem_chave.status_code == 422
    assert cena.erp("SELECT sku FROM products WHERE sku LIKE 'dg200%'") == []


async def test_as_opcoes_do_cadastro_em_branco(client, auth_as, cena):
    auth_as(cena.vendedor)
    assert (await client.get(f"{URL}/opcoes")).status_code == 403
    auth_as(cena.admin)
    lido = (await client.get(f"{URL}/opcoes")).json()
    assert [c["nome"] for c in lido["cores"]] == ["Preto"]
    assert [c["nome"] for c in lido["condicoes"]] == ["Novo"]
    centros = {c["nome"]: c for c in lido["centros"]}
    assert list(centros) == ["Celular", "Insumos", "Mala"]
    assert centros["Celular"]["categorias"] == ["Acessórios", "Celular", "Celular Kit"]
    assert [v["nome"] for v in centros["Celular"]["categorias_venda"]] == ["varejo", "avulso"]
    assert (centros["Celular"]["pede_categoria_venda"], centros["Celular"]["pede_duimp"]) == (
        True,
        True,
    )
    assert centros["Insumos"] == {
        "id": str(cena.centros["Insumos"].id),
        "nome": "Insumos",
        "pede_categoria_venda": False,
        "pede_duimp": False,
        "categorias": ["Insumos"],
        "categorias_venda": [],
    }


async def test_a_previa_le_so_o_codigo_e_o_formato(client, auth_as, cena):
    auth_as(cena.admin)
    simples = await _post(client, PREVIA, {"sku": " DG200 "})
    assert simples.status_code == 200, simples.text
    assert (simples.json()["sku"], simples.json()["kind"], simples.json()["pecas"]) == (
        "dg200",
        "simple",
        [],
    )
    composto = (await _post(client, PREVIA, {"sku": "a001+a003"})).json()
    assert composto["kind"] == "kit"
    assert [p["sku"] for p in composto["pecas"]] == ["a001", "a003"]
    assert float(composto["custo"]) == 12
    for sku, frase in (
        ("dg200.ci", "Sem o armazém no fim: escreva dg200."),
        ("dg200.us", "O fim .us não é armazém: tire do código."),
        ("a001", "Já existe o a001."),
        ("a001+a099", "A peça a099 não existe."),
    ):
        recusa = await _post(client, PREVIA, {"sku": sku})
        assert recusa.status_code in (409, 422), sku
        assert recusa.json()["detail"]["message"] == frase, sku


async def test_falta_preencher_e_nada_e_criado(client, auth_as, cena, db):
    auth_as(cena.admin)
    em_branco = await _post(client, URL, {})
    assert em_branco.status_code == 422
    assert em_branco.json()["detail"]["message"] == OS_11
    assert len(em_branco.json()["detail"]["faltam"]) == 11
    falta = await _post(client, URL, cena.corpo(cor_id=None, ncm=""))
    assert falta.json()["detail"]["message"] == "Falta preencher: Cor, NCM."
    for troca, frase in (
        ({"cost_price": "0"}, "Custo maior que 0."),
        ({"ncm": "8517"}, "NCM com 8 números."),
        ({"sku": "dg200.ci"}, "Sem o armazém no fim: escreva dg200."),
        ({"sku": "dg200+a001"}, "Com + ou tamanhos em sequência, só Composto."),
        ({"sku": "a001"}, "Já existe o a001."),
        ({"category": "Mala"}, "A Categoria Mala não é do centro Celular."),
        ({"cor_id": str(uuid4())}, None),  # recusa do cadastro do DaVinci: nada no Estoque
    ):
        recusa = await _post(client, URL, cena.corpo(**troca))
        assert recusa.status_code in (409, 422), troca
        if frase:
            assert recusa.json()["detail"]["message"] == frase, troca
    assert cena.erp("SELECT sku FROM products WHERE sku LIKE 'dg200%'") == []
    assert await _regras(db) == {}


async def test_celular_nasce_numa_linha_sem_armazem_com_os_kits(client, auth_as, cena, db):
    auth_as(cena.admin)
    feito = await _post(client, URL, cena.corpo(sku=" DG200 "))
    assert feito.status_code == 200, feito.text
    assert feito.json() == {
        "sku_abrir": "dg200",
        "kits": [
            {"nome": "Kit 1", "sku": "dg200+a001"},
            {"nome": "Kit 7", "sku": "dg200+a020"},
            {"nome": "Kit 9", "sku": "dg200+a003+a020"},
        ],
    }
    assert cena.erp("SELECT sku,kind,name FROM products WHERE sku LIKE 'dg200%' ORDER BY sku") == [
        ("dg200", "simple", "Celular Uranyx X"),
        ("dg200+a001", "kit", "Celular Uranyx X + Fone"),
        ("dg200+a003+a020", "kit", "Celular Uranyx X"),
        ("dg200+a020", "kit", "Celular Uranyx X + Óculos"),
    ]
    # uma linha por produto e nenhum armazém aberto; saldo zero
    assert cena.erp("SELECT sku FROM produto_armazens WHERE sku LIKE 'dg200%'") == []
    assert cena.erp("SELECT sku FROM balances WHERE sku LIKE 'dg200%' AND physical<>0") == []
    custos = dict(
        cena.erp("SELECT sku,cost_price FROM product_pricing WHERE sku LIKE 'dg200%' ORDER BY sku")
    )
    assert {k: float(v) for k, v in custos.items()} == {
        "dg200": 100,
        "dg200+a001": 105,
        "dg200+a003+a020": 127,
        "dg200+a020": 120,
    }
    categorias = dict(
        cena.erp(
            "SELECT p.sku,c.name FROM own_product_categories p JOIN own_categories c"
            " ON c.id=p.category_id WHERE p.sku LIKE 'dg200%'"
        )
    )
    assert categorias["dg200"] == "Celular"
    assert {categorias[k] for k in categorias if "+" in k} == {"Celular Kit"}
    # o cadastro do DaVinci: o número com tudo; os kits com Cor, Centro, Categoria de venda e
    # Condição do celular, sem NCM nem DUIMP
    regras = await _regras(db)
    assert set(regras) == {"dg200", "dg200+a001", "dg200+a020", "dg200+a003+a020"}
    numero, kit = regras["dg200"], regras["dg200+a020"]
    assert (numero.ncm, numero.cor_id, numero.centro_custo_id) == (
        NCM,
        cena.cor.id,
        cena.centros["Celular"].id,
    )
    assert numero.duimp_padrao and numero.tag_envio_id is None
    assert (kit.cor_id, kit.centro_custo_id, kit.categoria_venda_id) == (
        cena.cor.id,
        cena.centros["Celular"].id,
        cena.cv[("Celular", "varejo")].id,
    )
    assert (kit.ncm, kit.duimp_padrao) == (None, None)
    condicoes = (
        await db.execute(
            select(ProdutoRegraCondicao.sku_base, ProdutoRegraCondicao.condicao_id).order_by(
                ProdutoRegraCondicao.sku_base
            )
        )
    ).all()
    assert [tuple(c) for c in condicoes] == [(k, cena.novo.id) for k in sorted(regras)]

    # a mesma chave não cria duas vezes e devolve o mesmo; outra chave é recusada
    de_novo = await _post(client, URL, cena.corpo(sku=" DG200 "))
    assert (de_novo.status_code, de_novo.json()) == (200, feito.json())
    assert cena.erp("SELECT count(*) FROM products WHERE sku LIKE 'dg200%'") == [(4,)]
    outra = await _post(client, URL, cena.corpo(), chave="chave-da-tela-0002")
    assert (outra.status_code, outra.json()["detail"]["message"]) == (409, "Já existe o dg200.")
    assert (await db.execute(select(func.count()).select_from(ProdutoRegra))).scalar_one() == 4


async def test_avulso_acessorio_insumo_mala_e_composto_sem_kits(client, auth_as, cena, db):
    auth_as(cena.admin)
    avulso = cena.corpo(sku="dg201", categoria_venda_id=str(cena.cv[("Celular", "avulso")].id))
    acessorio = cena.corpo(sku="a200", category="Acessórios")
    # Insumos: sem Categoria de venda e sem DUIMP
    insumo = cena.corpo(
        sku="i200",
        category="Insumos",
        centro_custo_id=str(cena.centros["Insumos"].id),
        categoria_venda_id=None,
        duimp_padrao=None,
    )
    mala = cena.corpo(
        sku="b300.20",
        category="Mala",
        centro_custo_id=str(cena.centros["Mala"].id),
        categoria_venda_id=str(cena.cv[("Mala", "varejo")].id),
    )
    # Composto: sem NCM, sem DUIMP e sem Custo (é a soma das peças)
    composto = cena.corpo(
        sku="a001+a003", kind="kit", category="Acessórios", ncm=None, duimp_padrao=None
    )
    composto.pop("cost_price")
    for n, corpo in enumerate((avulso, acessorio, insumo, mala, composto)):
        feito = await _post(client, URL, corpo, chave=f"chave-sem-kits-{n:04d}")
        assert feito.status_code == 200, (corpo["sku"], feito.text)
        assert feito.json() == {"sku_abrir": corpo["sku"], "kits": []}
    assert cena.erp("SELECT count(*) FROM products WHERE sku LIKE '%+%'") == [(1,)]
    assert cena.erp("SELECT kind FROM products WHERE sku='a001+a003'") == [("kit",)]
    (custo,) = cena.erp("SELECT cost_price FROM product_pricing WHERE sku='a001+a003'")[0]
    assert float(custo) == 12
    regras = await _regras(db)
    # mala e eletro ficam no .cd: a Tag de envio já nasce gravada
    tag_cd = (
        await db.execute(select(ProdutoCadastro.id).where(ProdutoCadastro.nome == ".cd"))
    ).scalar_one()
    assert regras["b300.20"].tag_envio_id == tag_cd
    assert regras["dg201"].tag_envio_id is None
    assert (regras["i200"].categoria_venda_id, regras["i200"].duimp_padrao) == (None, None)
    assert regras["a001+a003"].ncm is None
    faltou = await _post(client, URL, cena.corpo(sku="i201", category="Insumos", cor_id=None))
    assert faltou.json()["detail"]["message"] == "Falta preencher: Cor."


async def test_sem_o_estoque_nada_e_gravado(client, auth_as, cena, db, monkeypatch):
    auth_as(cena.admin)

    def fora(_request):
        raise httpx.ConnectError("fora do ar")

    monkeypatch.setattr(svc, "_TRANSPORTE_ERP", httpx.MockTransport(fora))
    recusa = await _post(client, URL, cena.corpo())
    assert (recusa.status_code, recusa.json()["detail"]["message"]) == (409, svc.MSG_CONFERIR)
    assert await _regras(db) == {}


# ---------------------------------------------------------------------------------- a migration


async def test_migration_0603_cria_a_tabela_e_poe_os_textos_pela_estrutura(db: AsyncSession):
    """Num schema de rascunho: a tabela nasce, cada composição do centro Celular ganha o texto
    pela ESTRUTURA (com espaço e maiúscula), a de outro centro e a sem par ficam sem; descer apaga
    só a tabela."""
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    (ponta,) = script.get_heads()
    assert "0603_composicao_texto_descricao" in {
        r.revision for r in script.iterate_revisions(ponta, "base")
    }
    assert script.get_revision("0603_composicao_texto_descricao").down_revision == (
        "0602_pedido_item_armazem"
    )
    spec = importlib.util.spec_from_file_location("migration_0603", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert len(mod.TEXTOS) == 8

    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0603"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    for tabela in ("produto_cadastro_tipos", "centros_custo", "produto_cadastros"):
        await db.execute(
            text(
                f'CREATE TABLE "{rascunho}".{tabela} (LIKE "{modelo}".{tabela} '
                "INCLUDING DEFAULTS INCLUDING INDEXES)"
            )
        )
    tipo, outro_tipo, celular, mala = uuid4(), uuid4(), uuid4(), uuid4()
    await db.execute(
        text(
            f'INSERT INTO "{rascunho}".produto_cadastro_tipos (id, nome, chave) VALUES '
            "(:a, 'Estoque composição', 'composicao'), (:b, 'Cor', 'cor')"
        ),
        {"a": tipo, "b": outro_tipo},
    )
    await db.execute(
        text(
            f'INSERT INTO "{rascunho}".centros_custo (id, nome) VALUES '
            "(:c, 'Celular'), (:m, 'Mala')"
        ),
        {"c": celular, "m": mala},
    )
    linhas = (
        ("Kit 1", tipo, celular, "+a001"),
        ("Kit 4", tipo, celular, " +A003 + a004 "),
        ("Kit 8", tipo, celular, "+a003+a019+a020"),
        ("Kit 99", tipo, celular, "+a777"),  # sem texto aprovado
        ("M1", tipo, mala, "+a001"),  # outro centro
        ("+a020", outro_tipo, celular, "+a020"),  # outro tipo
    )
    for nome, tipo_id, centro_id, estrutura in linhas:
        await db.execute(
            text(
                f'INSERT INTO "{rascunho}".produto_cadastros '
                "(tipo_id, nome, centro_custo_id, estrutura) VALUES (:t, :n, :c, :e)"
            ),
            {"t": tipo_id, "n": nome, "c": centro_id, "e": estrutura},
        )
    await db.commit()

    def _rodar(nome_do_passo):
        def _f(conn) -> None:
            with Operations.context(MigrationContext.configure(conn)):
                getattr(mod, nome_do_passo)()

        return _f

    async def _existe() -> bool:
        r = await db.execute(
            text(
                "SELECT 1 FROM information_schema.tables "
                "WHERE table_schema = :s AND table_name = 'produto_composicao_textos'"
            ),
            {"s": rascunho},
        )
        return r.first() is not None

    mod.SCHEMA = rascunho
    try:
        await (await db.connection()).run_sync(_rodar("upgrade"))
        await db.commit()
        textos = (
            await db.execute(
                text(
                    f'SELECT c.nome, t.texto FROM "{rascunho}".produto_composicao_textos t '
                    f'JOIN "{rascunho}".produto_cadastros c ON c.id = t.produto_cadastro_id '
                    "ORDER BY c.nome"
                )
            )
        ).all()
        assert [tuple(x) for x in textos] == [
            ("Kit 1", "+ Fone"),
            ("Kit 4", "+ Fone U9 + Relógio"),
            ("Kit 8", "+ Óculos + Fone + Tag"),
        ]
        await (await db.connection()).run_sync(_rodar("downgrade"))
        await db.commit()
        assert not await _existe()
        ficaram = await db.execute(text(f'SELECT count(*) FROM "{rascunho}".produto_cadastros'))
        assert ficaram.scalar_one() == len(linhas)
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()
