"""M-949 (15/12/2026): `users.stock_tags` passa a guardar as tags de ENVIO (Cadastros › Estoque ›
Tag de envio) e a cerca do estoque aprende `.dv`, sem mudar a tag do código; a Trava de vídeo sai.

Cobre:
- a função única (pessoa → tags do código) e a da cerca (código → tags), e que `classify_sku_tag` e
  SUFFIX_TAGS continuam iguais;
- o SQL da cerca dá o mesmo que o Python, para cada tag de envio;
- o ANTES e o DEPOIS de cada pessoa ativa de produção (as tags dela, sem dado de ninguém): quem
  ganhou e quem perdeu o quê;
- o cadastro: só as tags do cadastro Tag de envio, 422 `tag_invalida`, nada calado; o /me;
- as telas por papel (administrador, equipe de venda, armazém, sem nada);
- a Trava de vídeo não tranca, não grava e não aparece mais;
- a migração 0663 (sobe, converte, para em tag desconhecida e desce igual);
- o espelho do navegador (nivel.js) e a lista das Contas, que não muda.
"""

from __future__ import annotations

import importlib.util
import json
import re
import uuid
from datetime import UTC, date, datetime
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import String, column, or_, select, text, values

from app.erp_local import store_sales_filtros
from app.models import (
    BlingOrder,
    DevolucaoRastreio,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    StoreInfo,
    User,
    UserRole,
    UserStatus,
)
from app.models.base import Base
from app.models.produto_cadastro import CHAVE_TAG_ENVIO
from app.routers.estoque import _resolve_tags
from app.schemas.pricing import normaliza_tags_estoque
from app.services import erp_acesso, pedidos_estoque_catalogo, sku_tags
from app.services.atendimento import acesso as atendimento_acesso
from app.services.sku_tags import (
    classify_sku_tag,
    na_cerca,
    sql_clause_for_tag,
    tag_para_mostrar,
    tags_da_cerca,
    tags_da_pessoa,
)

_RAIZ = Path(__file__).resolve().parent.parent
ENVIO = ["cd", "ci", "dv", "pi", "ra", "sp"]

# Um código de cada jeito que existe no estoque (inventados), com a tag que ele TEM hoje.
CODIGOS: dict[str, str | None] = {
    "dg900.ci": "ci",
    "dg900.pi": "pi",
    "dg900.ra": "ra",
    "dg900.sa": "sa",
    "dg900.sp": "sp",
    "dg900.us": "us",
    "dg900.cd": "cd",
    "dg900.dv": None,
    "dg900": None,
    "z9001": "us",
    "z9001.dv": None,
    "z9001.mala": "mala",
    "z9001.eletro": "eletro",
    "z9001.ra": "ra",
    "b900": "mala",
    "B900.DV": "mala",
    "b900.ra": "ra",
    "u900": "eletro",
    "u900.dv": "eletro",
    "bp001": "mala",
    "a006": "mala",
    "dg001.us": "sa",
    "fake.900": "fake",
    "a001": None,
}


def _pessoa(tags, role=UserRole.USER, permissions=None) -> User:
    return User(
        role=role, stock_tags=tags, permissions=permissions or {}, status=UserStatus.ACTIVE
    )


# ------------------------------------------------------------------ as funções


def test_a_tag_do_codigo_nao_mudou():
    assert {c: classify_sku_tag(c) for c in CODIGOS} == CODIGOS
    assert sku_tags.SUFFIX_TAGS == ("ci", "pi", "ra", "sa", "sp", "us", "cd")
    assert "dv" not in sku_tags.VALID_TAGS


def test_uma_funcao_so_traduz_a_tag_da_pessoa():
    assert tags_da_pessoa(["cd"]) == ["cd", "mala", "eletro"]
    assert tags_da_pessoa(["dv"]) == ["dv", "us"]
    for t in ("ci", "pi", "ra", "sp"):
        assert tags_da_pessoa([t]) == [t]
    assert tags_da_pessoa([" CD ", "cd", "pi", None, 3]) == ["cd", "mala", "eletro", "pi"]
    assert tags_da_pessoa(None) == tags_da_pessoa([]) == tags_da_pessoa([""]) == []


def test_a_cerca_aprende_dv_somando():
    assert tags_da_cerca("dg900.dv") == {"dv"}
    assert tags_da_cerca("b900.dv") == {"mala", "dv"}
    assert tags_da_cerca("U900.DV") == {"eletro", "dv"}
    assert tags_da_cerca("z9001", {"z9001": "mala"}) == {"mala"}  # o centro (M-464) continua
    assert tags_da_cerca("z9001") == {"us"}
    # Kit: basta um componente .dv; a tag de sempre fica.
    assert tags_da_cerca("dg900.ra+a001.dv") == {"ra", "dv"}
    assert tags_da_cerca("dg900.dv+a001") == {"dv"}
    for vazio in (None, "", " + ", "dg900", "a001"):
        assert tags_da_cerca(vazio) == set()
    # A tag de envio nova do cadastro vale na cerca sem mexer no código.
    assert tags_da_cerca("dg900.mg") == {"mg"}
    assert na_cerca("dg900.mg", tags_da_pessoa(["mg"]))
    assert tag_para_mostrar("b900.dv") == "mala" and tag_para_mostrar("dg900.dv") == "dv"


async def test_o_sql_da_cerca_da_o_mesmo_que_o_python(db):
    """As listas do estoque cercam em SQL; os pedidos, em Python: nunca discordam."""
    codigos = [*CODIGOS, "dg900.mg", "dg900_mg", "dg900xdv", "x.dvx"]
    tabela = values(column("sku", String), name="c").data([(c,) for c in codigos])
    for tag in [*ENVIO, "mg"]:
        dela = tags_da_pessoa([tag])
        onde = or_(*[sql_clause_for_tag(tabela.c.sku, t) for t in dela])
        no_sql = set(await db.scalars(select(tabela.c.sku).where(onde)))
        assert no_sql == {c for c in codigos if na_cerca(c, dela)}, tag
    assert not (await db.scalars(select(tabela.c.sku).where(
        sql_clause_for_tag(tabela.c.sku, "insumos")))).all()


# ------------------------------------------------------------------ antes e depois, por pessoa

TODAS = ["ci", "pi", "ra", "sa", "cd", "insumos", "eletro", "us", "sp", "mala", "fake"]
# As tags de antes de cada pessoa ativa (produção, 15/12/2026) e as de envio que o dono aprovou.
PESSOAS = {
    "azeroth": (["ra"], ["ra"]),
    "coreia": (["sp"], ["sp"]),
    "espanha": (["ci"], ["ci"]),
    "factor": (["mala", "eletro", "cd"], ["cd"]),
    "paris": (["pi"], ["pi"]),
    "thatcher": (["us"], ["dv"]),
    "cairo sa": (TODAS, ENVIO),
    "churchill": (TODAS, ENVIO),
    "israel": ([t for t in TODAS if t != "insumos"], ENVIO),
    "londres": ([t for t in TODAS if t != "insumos"], ENVIO),
    "marrocos": ([t for t in TODAS if t != "insumos"], ENVIO),
}
SO_DV = {"dg900.dv", "z9001.dv"}


@pytest.mark.parametrize("nome", PESSOAS)
def test_antes_e_depois_de_cada_pessoa(nome):
    velhas, novas = PESSOAS[nome]
    assert _carregar().converter(velhas) == novas
    antes = {c for c in CODIGOS if classify_sku_tag(c) in velhas}
    depois = {c for c in CODIGOS if na_cerca(c, tags_da_pessoa(novas))}
    ganhou, perdeu = depois - antes, antes - depois
    if nome in ("azeroth", "coreia", "espanha", "factor", "paris"):
        assert (ganhou, perdeu) == (set(), set())
    elif nome == "thatcher":  # continua com os usados e ganha todo .dv, também a mala e o eletro
        assert (ganhou, perdeu) == (SO_DV | {"B900.DV", "u900.dv"}, set())
    else:  # quem tinha tudo: ganha o .dv; o .sa e o fake ficam só para o administrador
        assert (ganhou, perdeu) == (SO_DV, {"dg900.sa", "dg001.us", "fake.900"})


def test_o_administrador_tambem_fica_com_as_seis():
    """A heisenberg: as tags dela mudam no cadastro; o que ela vê, não (administrador vê tudo)."""
    antes = ["ci", "sp", "pi", "ra", "sa", "us", "eletro", "fake"]
    assert _carregar().converter(antes) == ENVIO
    assert _resolve_tags(_pessoa(ENVIO, UserRole.ADMIN), None) is None


def test_resolve_tags_por_papel():
    from fastapi import HTTPException

    assert _resolve_tags(_pessoa(None, UserRole.ADMIN), None) is None
    assert _resolve_tags(_pessoa(["ci"], UserRole.ADMIN), None) is None
    assert _resolve_tags(_pessoa(None, UserRole.ADMIN), "dv,sa") == ["dv", "sa"]
    assert _resolve_tags(_pessoa(["cd"]), None) == ["cd", "mala", "eletro"]
    assert _resolve_tags(_pessoa(["cd"]), "mala") == ["mala"]
    for pessoa, tag, code in (
        (_pessoa(["cd"]), "us", "tag_not_allowed"),
        (_pessoa(ENVIO), "sa", "tag_not_allowed"),
        (_pessoa(None), None, "no_stock_tag"),
        (_pessoa([]), "pi", "no_stock_tag"),
    ):
        with pytest.raises(HTTPException) as e:
            _resolve_tags(pessoa, tag)
        assert (e.value.status_code, e.value.detail["code"]) == (403, code)


def test_os_outros_leitores_usam_a_mesma_funcao():
    ver = {"controle_estoque": {"view": True}}
    assert erp_acesso._tem_tag(_pessoa(["dv"])) and not erp_acesso._tem_tag(_pessoa([]))
    assert atendimento_acesso.operador_de_estoque(_pessoa(["dv"], permissions=ver))
    assert not atendimento_acesso.operador_de_estoque(_pessoa(None, permissions=ver))
    assert not atendimento_acesso.operador_de_estoque(_pessoa(["dv"], UserRole.ADMIN, ver))


def test_a_cerca_do_pedidos_de_consulta_ve_o_dv():
    def venda(*skus):
        return {
            "equipe": "1", "bling_situation": 6, "channel": "shopee", "skus": list(skus),
            "bling_skus": None, "registros": None,
        }

    def ve(tags, *skus):
        cerca = store_sales_filtros._fence(
            {"tags": tags_da_pessoa(tags), "equipes": ["1"], "z_centro": {}}
        )
        return store_sales_filtros.within(venda(*skus), cerca)

    assert ve(["dv"], "dg900.dv") and ve(["dv"], "b900.dv") and ve(["dv"], "z9001")
    assert ve(["cd"], "b900.dv") and not ve(["cd"], "dg900.dv")
    assert not ve(["ra"], "dg900.dv") and not ve(ENVIO, "dg900.sa")


# ------------------------------------------------------------------ o cadastro de usuários e o /me


@pytest.fixture
async def cadastro(db):
    tipo = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    db.add(tipo)
    await db.flush()
    db.add_all([ProdutoCadastro(tipo_id=tipo.id, nome=f".{t}") for t in ENVIO])
    await db.commit()
    return tipo


async def test_so_vale_a_tag_do_cadastro_e_nada_some_calado(
    client, db, make_user, auth_as, cadastro
):
    pessoa = await make_user(email=f"alvo-{uuid.uuid4().hex[:6]}@davinci-test.com")
    auth_as(await make_user(role=UserRole.ADMIN))
    url = f"/api/users/{pessoa.id}"
    r = await client.patch(url, json={"stock_tags": ["sp", ".CD", "cd"]})
    assert r.status_code == 200 and r.json()["stock_tags"] == ["cd", "sp"]
    # Uma tag que não existe recusa tudo, com o nome dela; o que estava fica.
    for fora in (["cd", "mala"], ["sa"], ["us"], ["xx"]):
        r = await client.patch(url, json={"stock_tags": fora, "tuta": "não grava"})
        assert r.status_code == 422, r.text
        assert r.json()["detail"]["code"] == "tag_invalida"
        assert r.json()["detail"]["message"] == f"Não existe no cadastro Tag de envio: .{fora[-1]}"
    r = await client.get(url)
    assert r.json()["stock_tags"] == ["cd", "sp"] and r.json()["tuta"] != "não grava"
    # A tag nova do cadastro entra sozinha; se ela sai de lá, quem já a tem continua salvando.
    nova = ProdutoCadastro(tipo_id=cadastro.id, nome=".mg")
    db.add(nova)
    await db.commit()
    r = await client.patch(url, json={"stock_tags": ["mg"]})
    assert r.json()["stock_tags"] == ["mg"]
    await db.delete(nova)
    await db.commit()
    assert (await client.patch(url, json={"stock_tags": ["mg", "cd"]})).status_code == 200
    r = await client.patch(url, json={"stock_tags": []})
    assert r.json()["stock_tags"] is None
    # No Incluir vale igual.
    novo = {"email": f"novo-{uuid.uuid4().hex[:6]}@davinci-test.com", "name": "novo"}
    r = await client.post("/api/users", json={**novo, "stock_tags": ["fake"]})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "tag_invalida"
    r = await client.post("/api/users", json={**novo, "stock_tags": ["dv"]})
    assert r.status_code == 201 and r.json()["stock_tags"] == ["dv"]


async def test_a_trava_de_video_nao_grava_nem_aparece(client, db, make_user, auth_as, cadastro):
    pessoa = await make_user(email=f"alvo-{uuid.uuid4().hex[:6]}@davinci-test.com")
    auth_as(await make_user(role=UserRole.ADMIN))
    # A janela do usuário ainda manda o campo (Parte B2): é ignorado.
    r = await client.patch(
        f"/api/users/{pessoa.id}", json={"stock_tags": ["sp"], "video_trava_tags": ["sp"]}
    )
    assert r.status_code == 200 and "video_trava_tags" not in r.json()
    await db.refresh(pessoa)
    assert pessoa.video_trava_tags is None
    auth_as(pessoa)
    eu = (await client.get("/api/auth/me")).json()
    assert eu["stock_tags"] == ["sp"] and "video_trava_tags" not in eu


# ------------------------------------------------------------------ as telas, por papel

DIA = date(2026, 11, 18)
PERIODO = {"data_inicio": DIA.isoformat(), "data_fim": DIA.isoformat()}


@pytest.fixture
async def vendas(db, make_user):
    """Uma venda de cada código, metade em cada loja (equipe 101 e 102)."""
    dono = await make_user(role=UserRole.ADMIN)
    for loja, equipe in (("981", 101), ("982", 102)):
        db.add(
            StoreInfo(
                user_id=dono.id, platform="ml", account_name=f"loja-{equipe}",
                bling_store_id=loja, sales_team=equipe,
            )
        )
    for i, sku in enumerate(CODIGOS):
        db.add(
            BlingOrder(
                bling_id=949000 + i, numero=str(949000 + i), numeroloja=f"MK{i}",
                loja="981" if i % 2 == 0 else "982", item_index=0, item_codigo=sku,
                item_descricao=sku, item_quantidade=1, situacao="83953", em_andamento_data=DIA,
                data=datetime(2026, 11, 18, 12, tzinfo=UTC), nome_destinatario="Cliente inventado",
            )
        )
    await db.commit()
    return dono


@pytest.mark.usefixtures("tela_antiga_aberta")
async def test_o_que_cada_papel_ve_nos_pedidos(client, db, make_user, auth_as, vendas, monkeypatch):
    monkeypatch.setattr(pedidos_estoque_catalogo, "por_sku", AsyncMock(return_value={}))
    ver = {"controle_estoque": {"view": True}}

    async def lista(tags, equipes=None, permissions=ver, rota="/api/estoque/pedidos"):
        pessoa = await make_user(permissions=permissions)
        pessoa.stock_tags, pessoa.sales_teams = tags, equipes
        await db.commit()
        auth_as(pessoa)
        r = await client.get(rota, params=PERIODO)
        return {x["sku"] for x in r.json()["data"]} if r.status_code == 200 else r.status_code

    auth_as(vendas)  # administrador: tudo
    r = await client.get("/api/estoque/pedidos", params=PERIODO)
    assert {x["sku"] for x in r.json()["data"]} == set(CODIGOS)

    dv = {"dg900.dv", "z9001.dv", "B900.DV", "u900.dv", "dg900.us", "z9001"}
    cd = {"dg900.cd", "b900", "B900.DV", "bp001", "a006", "z9001.mala", "z9001.eletro"} | {
        "u900", "u900.dv"}
    ra = {"dg900.ra", "z9001.ra", "b900.ra"}
    operacao = "/api/estoque/pedidos/operacao"
    for rota in ("/api/estoque/pedidos", operacao):  # armazém: a lista e o Pedidos do estoque
        assert await lista(["dv"], rota=rota) == dv
        assert await lista(["cd"], rota=rota) == cd
        assert await lista(["ra"], rota=rota) == ra
        assert await lista(None, rota=rota) == 403  # sem tag nenhuma
        # A equipe de venda cerca por cima: a interseção, nunca mais.
        todas = await lista(ENVIO, [101], rota=rota)
        assert todas == {
            c for i, c in enumerate(CODIGOS)
            if i % 2 == 0 and na_cerca(c, tags_da_pessoa(ENVIO))
        }
        assert todas and "dg900.sa" not in await lista(ENVIO, rota=rota)
    assert await lista(["ra"], permissions={}) == 403  # com tag e sem a tela


async def test_o_video_pedido_nao_tranca_os_pedidos(client, db, make_user, auth_as, vendas):
    pessoa = await make_user(permissions={"controle_estoque": {"view": True, "edit": True}})
    pessoa.stock_tags, pessoa.video_trava_tags = ["ra"], ["ra"]  # como antes da migração
    numero = str(949000 + list(CODIGOS).index("dg900.ra"))
    db.add(DevolucaoRastreio(pedido_bling=numero, video_solicitado_em=datetime.now(UTC)))
    await db.commit()
    auth_as(pessoa)
    r = await client.get("/api/estoque/pedidos/operacao", params=PERIODO)
    assert r.status_code != 409, r.text
    r = await client.get("/api/estoque/videos-pendentes")
    assert r.status_code == 200 and r.json()["total"] == 1  # o aviso continua
    assert "total_trava" not in r.json() and "trava" not in r.json()["data"][0]


# ------------------------------------------------------------------ o que não muda e o espelho


def test_a_lista_das_contas_continua_com_as_onze():
    assert normaliza_tags_estoque("fake; SA, mala,us, insumos,eletro") == (
        "sa, us, fake, mala, eletro, insumos"
    )
    with pytest.raises(ValueError, match="dv"):
        normaliza_tags_estoque("dv")


def test_o_nivel_js_traduz_igual():
    js = (_RAIZ / "app/erp_local/static/nivel.js").read_text(encoding="utf-8")
    corpo = re.search(r"const ERP_TAGS_DA_PESSOA=(\{.*?\});", js).group(1)
    mapa = json.loads(re.sub(r"(\w+):", r'"\1":', corpo).replace("'", '"'))
    assert {k: tuple(v) for k, v in mapa.items()} == sku_tags.TAGS_DO_CODIGO


# ------------------------------------------------------------------ a migração


def _carregar():
    spec = importlib.util.spec_from_file_location(
        "migration_0663", _RAIZ / "alembic/versions/0663_tags_de_envio.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _passo(db, mod, nome):
    def _rodar(conn):
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, nome)()

    conn = await db.connection()
    await conn.run_sync(_rodar)
    await db.commit()


async def test_a_migracao_converte_e_desce_igual(db):
    mod = _carregar()
    assert mod.revision == "0663_tags_de_envio"
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    assert len(ScriptDirectory.from_config(cfg).get_heads()) == 1
    r = mod.SCHEMA = f"{Base.metadata.schema}_m0663"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{r}"'))
    await db.execute(
        text(
            f'CREATE TABLE "{r}".users (id uuid PRIMARY KEY, nome text,'
            " stock_tags jsonb, video_trava_tags jsonb)"
        )
    )

    async def por(nome, tags, video=None):
        await db.execute(
            text(
                f'INSERT INTO "{r}".users VALUES (gen_random_uuid(), :n,'
                " CAST(:t AS jsonb), CAST(:v AS jsonb))"
            ),
            {"n": nome, "t": tags, "v": video},
        )

    async def ler():
        linhas = await db.execute(
            text(f'SELECT nome, stock_tags::text, video_trava_tags::text FROM "{r}".users')
        )
        return {
            n: (t and json.loads(t), v and json.loads(v)) for n, t, v in linhas.all()
        }

    async def trocar(nome, tags):
        await db.execute(
            text(f'UPDATE "{r}".users SET stock_tags = CAST(:t AS jsonb) WHERE nome = :n'),
            {"t": tags, "n": nome},
        )
        await db.commit()

    for nome, (velhas, _novas) in PESSOAS.items():
        await por(nome, json.dumps(velhas), json.dumps(velhas[:1]))
    await por("nada", None)
    await por("null do json", "null", "null")
    await por("vazia", "[]")
    await por("so o que sai", '["sa","fake"]')
    await por("muda depois", '["mala"]', '["mala"]')
    await por("perde depois", '["us"]')
    await por("ganha depois", None)
    await db.commit()
    antes = await ler()
    try:
        await _passo(db, mod, "upgrade")
        depois = await ler()
        for nome, (velhas, novas) in PESSOAS.items():
            assert depois[nome] == (novas, mod.converter(velhas[:1])), nome
        for nome in ("nada", "null do json", "vazia", "so o que sai"):
            assert depois[nome] == (None, None), nome
        # O que mudou no meio do caminho não volta ao que era: segue a escolha nova.
        await trocar("muda depois", '["dv","pi"]')
        await trocar("perde depois", None)
        await trocar("ganha depois", '["cd"]')
        await _passo(db, mod, "downgrade")
        volta = await ler()
        for nome in (*PESSOAS, "nada", "vazia", "so o que sai"):
            assert volta[nome] == antes[nome], nome
        assert volta["null do json"] == (None, None)
        assert volta["muda depois"] == (["us", "pi"], ["mala"])
        assert volta["perde depois"] == (None, None)
        assert volta["ganha depois"] == (["cd", "mala", "eletro"], None)
        assert await db.scalar(text("SELECT to_regclass(:t)"), {"t": f"{r}.{mod.ANTES}"}) is None
        # Uma tag que ninguém conhece para tudo: nada é jogado fora calado.
        await por("estranha", '["xx"]')
        await db.commit()
        antes = await ler()
        with pytest.raises(RuntimeError, match="desconhecida"):
            await _passo(db, mod, "upgrade")
        await db.rollback()
        assert await ler() == antes
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
        await db.commit()


async def test_a_0669_tira_a_trava_de_todos_e_desce_igual(db):
    arquivo = _RAIZ / "alembic" / "versions" / "0669_fim_da_trava_de_video.py"
    spec = importlib.util.spec_from_file_location("m0669", arquivo)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    r = mod.SCHEMA = f"{Base.metadata.schema}_m0669"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{r}"'))
    await db.execute(
        text(
            f'CREATE TABLE "{r}".users (id uuid PRIMARY KEY DEFAULT gen_random_uuid(),'
            " nome text, video_trava_tags jsonb)"
        )
    )
    await db.execute(
        text(
            f'INSERT INTO "{r}".users (nome, video_trava_tags)'
            " VALUES ('com', '[\"ci\",\"pi\"]'), ('sem', NULL)"
        )
    )
    await db.commit()

    async def ler():
        linhas = await db.execute(text(f'SELECT nome, video_trava_tags FROM "{r}".users'))
        return dict(tuple(x) for x in linhas.all())

    try:
        antes = await ler()
        await _passo(db, mod, "upgrade")
        assert await ler() == {"com": None, "sem": None}
        await _passo(db, mod, "downgrade")
        assert await ler() == antes
        assert await db.scalar(text("SELECT to_regclass(:t)"), {"t": f"{r}.{mod.ANTES}"}) is None
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
        await db.commit()
