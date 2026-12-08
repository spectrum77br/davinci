"""M-210 (01/12/2026): Composição e Produto modelo de cada produto do Produtos 2 (servidor).

Cobre:
- migration 0539 num schema de teste: `produto_regras.composicao_id` e `produto_modelo_id` iguais
  ao modelo (FK RESTRICT para produto_cadastros e índice), vazias; desce e sobe de novo;
- a composição RECONHECIDA pelo código (regra viva): tudo o que vem depois do produto principal,
  sem as tags, igual à estrutura de uma composição do centro que vale (nunca "termina com");
  código sem "+" não reconhece; a estrutura devolvida com a tag do produto principal;
- PUT composicao_id / produto_modelo_id: tipo certo e do centro que vale (o escolhido, também o
  do mesmo PUT; senão o herdado), as recusas do pedido, tirar a escolha volta à reconhecida, vale
  para o código em todas as tags, só administrador, Histórico com o nome;
- POST /lista com os mesmos campos do GET; o Modelo do certificado vazio sem certificado (item 5);
- Cadastros: composição ou modelo em uso num produto não sai nem muda de tipo (item 7).
Só dados FALSOS; nenhuma rede.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.historico import leitura, nomes
from app.models import (
    Base,
    CentroCusto,
    FinanceiroSuprimentos,
    HistoricoAlteracao,
    PricingProduct,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    Segment,
    UserRole,
)
from app.models.produto_cadastro import (
    CHAVE_CATEGORIA,
    CHAVE_COMPOSICAO,
    CHAVE_COR,
    CHAVE_MODELO,
    CHAVE_TAG_ENVIO,
)
from app.security.jwt import issue_session_token
from app.services import produto_composicao as pcomp
from tests.conftest import TEST_SCHEMA

pytestmark = pytest.mark.asyncio

REGRAS = "/api/produto-regras"
CADS = "/api/produto-cadastros"
TAGS = (".cd", ".ci", ".pi", ".ra", ".sa", ".sp")
_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0539_produto_regras_composicao_modelo.py"
KITS = {
    "Kit 1": "+a001",
    "Kit 2": "+a003",
    "Kit 3": "+a004",
    "Kit 4": "+a003+a004",
    "Kit 5": "+a004+a019",
    "Kit 6": "+a003+a019",
    "Kit 7": "+a020",
    "Kit 8": "+a003+a019+a020",
}
CAMPOS = (
    "composicao_id",
    "composicao",
    "composicao_estrutura",
    "composicao_origem",
    "composicao_centro_custo_id",
    "composicao_centro_custo",
    "produto_modelo_id",
    "produto_modelo",
    "produto_modelo_centro_custo_id",
    "produto_modelo_centro_custo",
)


# ================================================================ cenário


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user):
    """As tags de envio; os centros Celular, Eletro e Mala (com as categorias Celular Kit, Eletro
    Kit e Mala Kit gravadas neles); os 8 kits da carga em Celular, um "Kit 1" (+a001) em Eletro;
    os modelos M1 Listrada e M2 Lisa em Mala e X1 em Celular; uma cor; a tabela das variantes
    (margem herdada) vazia."""
    admin = await make_user(role=UserRole.ADMIN)
    leitor = await make_user(permissions={"tabela_precos_produtos": {"view": True}})
    tipo = {
        c: ProdutoCadastroTipo(nome=n, chave=c)
        for c, n in (
            (CHAVE_TAG_ENVIO, "Tag de envio"),
            (CHAVE_CATEGORIA, "Categoria"),
            (CHAVE_COR, "Cor"),
            (CHAVE_COMPOSICAO, "Composição"),
            (CHAVE_MODELO, "Modelo"),
        )
    }
    cc = {n: CentroCusto(nome=n) for n in ("Celular", "Eletro", "Mala")}
    db.add_all([*tipo.values(), *cc.values()])
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tipo[CHAVE_TAG_ENVIO].id, nome=t) for t in TAGS)
    db.add_all(
        ProdutoCadastro(tipo_id=tipo[CHAVE_CATEGORIA].id, nome=f"{n} Kit", centro_custo_id=c.id)
        for n, c in cc.items()
    )
    kits = {
        n: ProdutoCadastro(
            tipo_id=tipo[CHAVE_COMPOSICAO].id,
            nome=n,
            centro_custo_id=cc["Celular"].id,
            estrutura=e,
        )
        for n, e in KITS.items()
    }
    kit_eletro = ProdutoCadastro(
        tipo_id=tipo[CHAVE_COMPOSICAO].id,
        nome="Kit 1",
        centro_custo_id=cc["Eletro"].id,
        estrutura="+A001",
    )
    modelos = {
        n: ProdutoCadastro(tipo_id=tipo[CHAVE_MODELO].id, nome=n, centro_custo_id=cc[c].id)
        for n, c in (("M1 Listrada", "Mala"), ("M2 Lisa", "Mala"), ("X1", "Celular"))
    }
    azul = ProdutoCadastro(tipo_id=tipo[CHAVE_COR].id, nome="Azul")
    db.add_all([*kits.values(), kit_eletro, *modelos.values(), azul])
    await db.commit()
    await db.execute(
        text(
            f'CREATE TABLE IF NOT EXISTS "{TEST_SCHEMA}".pricing_product_variant ('
            " pricing_product_id uuid NOT NULL, segment_id uuid, variant_norm text NOT NULL,"
            " vlen int NOT NULL)"
        )
    )
    await db.execute(text(f'DELETE FROM "{TEST_SCHEMA}".pricing_product_variant'))
    await db.commit()
    yield SimpleNamespace(
        admin=admin,
        leitor=leitor,
        tipo=tipo,
        cc=cc,
        kits=kits,
        kit_eletro=kit_eletro,
        modelos=modelos,
        azul=azul,
    )


@pytest.fixture
def erp_kits(monkeypatch):
    """O ERP falso da lixeira de Cadastros (services/produto_cadastros.uso_no_erp): `kits` são os
    kits que ele lista (código, linha e categoria, como a lista do Produtos 2 manda); `fora` = sem
    resposta. Guarda as perguntas."""
    from app.services import produto_cadastros as svc_cads

    estado = SimpleNamespace(kits=[], fora=False, perguntas=[])

    async def falso(tags=None, kits=False):
        estado.perguntas.append({"tags": tags, "kits": kits})
        if estado.fora:
            return None
        uso = {"products": 0, "categories": {}, "without_category": 0, "tags": {}}
        if kits:
            uso["kits"] = [dict(k) for k in estado.kits]
        return uso

    monkeypatch.setattr(svc_cads, "uso_no_erp", falso)
    return estado


async def _get(client: AsyncClient, sku: str, **q) -> dict:
    r = await client.get(f"{REGRAS}/{sku}", params={k: v for k, v in q.items() if v is not None})
    assert r.status_code == 200, r.text
    return r.json()


async def _put(client: AsyncClient, sku: str, corpo: dict, **q):
    return await client.put(
        f"{REGRAS}/{sku}", json=corpo, params={k: v for k, v in q.items() if v is not None}
    )


def _comp(d: dict) -> tuple:
    return (d["composicao"], d["composicao_estrutura"], d["composicao_origem"])


# ================================================================ sem banco


async def test_estrutura_normalizada_resto_do_codigo_e_tag():
    t = list(TAGS)
    assert pcomp.normalizar_estrutura("+a001", t) == "+a001"
    assert pcomp.normalizar_estrutura(" + A003 + a004.pi ", t) == "+a003+a004"
    assert pcomp.normalizar_estrutura("a001", t) == "+a001"
    assert pcomp.normalizar_estrutura("++a001++", t) == "+a001"
    for vazia in (None, "", "  ", "+", " + "):
        assert pcomp.normalizar_estrutura(vazia, t) is None, vazia
    assert pcomp.resto_do_codigo("dg002+a001") == "+a001"
    assert pcomp.resto_do_codigo("dg002+a003+a019+a020") == "+a003+a019+a020"
    assert pcomp.resto_do_codigo("dg002") is None
    assert pcomp.resto_do_codigo("dg002+") is None
    assert pcomp.resto_do_codigo(None) is None
    assert pcomp.tag_principal("dg002.pi+a001.pi", t) == ".pi"
    assert pcomp.tag_principal("DG002.CI+a001", t) == ".ci"
    assert pcomp.tag_principal("dg002+a001.pi", t) is None
    assert pcomp.com_tag("+a003+a004", ".pi") == "+a003.pi+a004.pi"
    assert pcomp.com_tag("+a001", None) == "+a001"
    assert pcomp.com_tag(None, ".pi") is None


async def test_reconhecida_e_a_primeira_em_ordem_quando_duas_tem_a_mesma_estrutura():
    c1, c2 = uuid.uuid4(), uuid.uuid4()

    def cad(nome, centro, estrutura):
        return pcomp.CadastroCentro(uuid.uuid4(), nome, CHAVE_COMPOSICAO, centro, None, estrutura)

    a, b, c = cad("Kit 10", c1, "+a001"), cad("Kit 2", c1, "+A001 "), cad("Kit 1", c2, "+a001")
    cat = pcomp.Catalogo({x.id: x for x in (a, b, c)}, {}, TAGS)
    assert cat.reconhecida(c1, "+a001") is b
    assert cat.reconhecida(c2, "+a001") is c
    assert cat.reconhecida(None, "+a001") is None
    assert cat.reconhecida(c1, None) is None


# ================================================================ migration 0539


async def _estrutura(db: AsyncSession, schema: str) -> dict:
    def limpo(s: str | None) -> str | None:
        return s.replace(f'"{schema}".', "").replace(f"{schema}.", "") if s else s

    p = {"s": schema, "t": "produto_regras"}
    colunas = (
        await db.execute(
            text(
                "SELECT column_name, udt_name, is_nullable, column_default "
                "FROM information_schema.columns WHERE table_schema = :s AND table_name = :t "
                "AND column_name IN ('composicao_id', 'produto_modelo_id') ORDER BY column_name"
            ),
            p,
        )
    ).all()
    fks = (
        await db.execute(
            text(
                "SELECT co.conname, pg_get_constraintdef(co.oid) FROM pg_constraint co "
                "JOIN pg_class cl ON cl.oid = co.conrelid "
                "JOIN pg_namespace n ON n.oid = cl.relnamespace "
                "WHERE n.nspname = :s AND cl.relname = :t AND co.contype = 'f' "
                "AND (co.conname LIKE '%composicao%' OR co.conname LIKE '%produto_modelo%') "
                "ORDER BY co.conname"
            ),
            p,
        )
    ).all()
    indices = (
        await db.execute(
            text(
                "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = :s "
                "AND tablename = :t ORDER BY indexname"
            ),
            p,
        )
    ).all()
    return {
        "colunas": [tuple(r) for r in colunas],
        "fks": [(r[0], limpo(r[1])) for r in fks],
        "indices": [
            (r[0], limpo(r[1])) for r in indices if "composicao" in r[0] or "produto_modelo" in r[0]
        ],
    }


async def test_migration_0539_sobe_igual_ao_modelo_restrict_e_desce(db: AsyncSession):
    spec = importlib.util.spec_from_file_location("migration_0539", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.revision == "0539_produto_regras_composicao_modelo"
    assert mod.down_revision == "0538_produto_composicao_modelo"
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    # Uma ponta só (a 0540, revisão da M-208, vem depois desta).
    assert len(ScriptDirectory.from_config(cfg).get_heads()) == 1

    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0539"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    for t in ("produto_cadastros", "produto_regras"):
        await db.execute(text(f'CREATE TABLE "{rascunho}".{t} (LIKE "{modelo}".{t} INCLUDING ALL)'))
    for c in ("composicao_id", "produto_modelo_id"):
        await db.execute(text(f'ALTER TABLE "{rascunho}".produto_regras DROP COLUMN {c}'))
    kit, outro = uuid.uuid4(), uuid.uuid4()
    for cid, nome in ((kit, "Kit 1"), (outro, "M1")):
        await db.execute(
            text(
                f'INSERT INTO "{rascunho}".produto_cadastros (id, tipo_id, nome) '
                "VALUES (:id, :t, :n)"
            ),
            {"id": cid, "t": uuid.uuid4(), "n": nome},
        )
    await db.execute(
        text(
            f"INSERT INTO \"{rascunho}\".produto_regras (sku_base, modelo) VALUES ('b019.12', 'x')"
        )
    )
    await db.commit()

    def _rodar(conn, passo: str) -> None:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            getattr(mod, passo)()

    mod.SCHEMA = rascunho
    try:
        conn = await db.connection()
        await conn.run_sync(_rodar, "upgrade")
        await db.commit()
        feito = await _estrutura(db, rascunho)
        assert feito["colunas"] == [
            ("composicao_id", "uuid", "YES", None),
            ("produto_modelo_id", "uuid", "YES", None),
        ]
        assert feito["fks"] == [
            (
                "fk_produto_regras_composicao_id_produto_cadastros",
                "FOREIGN KEY (composicao_id) REFERENCES produto_cadastros(id) ON DELETE RESTRICT",
            ),
            (
                "fk_produto_regras_produto_modelo_id_produto_cadastros",
                "FOREIGN KEY (produto_modelo_id) REFERENCES produto_cadastros(id) "
                "ON DELETE RESTRICT",
            ),
        ]
        assert feito == await _estrutura(db, modelo)
        # Vazias em todos; o resto da linha não muda.
        linha = (
            await db.execute(
                text(
                    f'SELECT modelo, composicao_id, produto_modelo_id FROM "{rascunho}".'
                    "produto_regras"
                )
            )
        ).one()
        assert tuple(linha) == ("x", None, None)
        # RESTRICT: o cadastro em uso não sai; o que não existe não entra.
        await db.execute(
            text(
                f'UPDATE "{rascunho}".produto_regras SET composicao_id = :k, produto_modelo_id = :m'
            ),
            {"k": kit, "m": outro},
        )
        await db.commit()
        for cid, fk in ((kit, "composicao_id"), (outro, "produto_modelo_id")):
            with pytest.raises(IntegrityError, match=f"fk_produto_regras_{fk}"):
                await db.execute(
                    text(f'DELETE FROM "{rascunho}".produto_cadastros WHERE id = :id'), {"id": cid}
                )
            await db.rollback()
        with pytest.raises(IntegrityError, match="fk_produto_regras_composicao_id"):
            await db.execute(
                text(f'UPDATE "{rascunho}".produto_regras SET composicao_id = :x'),
                {"x": uuid.uuid4()},
            )
        await db.rollback()

        conn = await db.connection()
        await conn.run_sync(_rodar, "downgrade")
        await db.commit()
        assert await _estrutura(db, rascunho) == {"colunas": [], "fks": [], "indices": []}
        conn = await db.connection()
        await conn.run_sync(_rodar, "upgrade")
        await db.commit()
        assert await _estrutura(db, rascunho) == await _estrutura(db, modelo)
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()


# ================================================================ composição reconhecida


async def test_composicao_reconhecida_pelo_codigo_no_centro_que_vale(client, auth_as, cena):
    auth_as(cena.admin)
    kits = cena.kits
    # Kit 1: tudo o que vem depois do produto principal, sem as tags.
    d = await _get(client, "dg002.pi+a001.pi", categoria="Celular Kit")
    assert _comp(d) == ("Kit 1", "+a001.pi", "reconhecida")
    assert (d["composicao_id"], d["composicao_tag"]) == (str(kits["Kit 1"].id), ".pi")
    assert (d["composicao_centro_custo"], d["composicao_centro_custo_id"]) == (
        "Celular",
        str(cena.cc["Celular"].id),
    )
    # Kit 8, nunca o Kit 7 ("+a020" termina igual).
    d = await _get(client, "dg002.pi+a003.pi+a019.pi+a020.pi", categoria="Celular Kit")
    assert _comp(d) == ("Kit 8", "+a003.pi+a019.pi+a020.pi", "reconhecida")
    d = await _get(client, "dg002.ci+a020.ci", categoria="Celular Kit")
    assert _comp(d) == ("Kit 7", "+a020.ci", "reconhecida")
    # Ordem importa; "+a019" sozinho não é kit; código sem "+" não reconhece.
    for sku in ("dg002.pi+a004.pi+a003.pi", "dg002.pi+a019.pi", "dg002.pi"):
        assert _comp(await _get(client, sku, categoria="Celular Kit")) == (None, None, None), sku
    assert (await _get(client, "dg002.pi", categoria="Celular Kit"))["composicao_tag"] == ".pi"
    # Outro centro: a composição daquele centro (a estrutura gravada "+A001" casa igual).
    d = await _get(client, "uaf001.ra+a001.ra", categoria="Eletro Kit")
    assert (d["composicao_id"], _comp(d)) == (
        str(cena.kit_eletro.id),
        ("Kit 1", "+a001.ra", "reconhecida"),
    )
    # Sem centro (nem escolhido nem herdado): nada.
    assert _comp(await _get(client, "dg002.pi+a001.pi")) == (None, None, None)
    # Centro escolhido vence o herdado.
    r = await _put(client, "dg002.pi+a001.pi", {"centro_custo_id": str(cena.cc["Eletro"].id)})
    assert r.status_code == 200, r.text
    d = await _get(client, "dg002.ci+a001.ci", categoria="Celular Kit")
    assert (d["composicao_id"], d["composicao_estrutura"]) == (str(cena.kit_eletro.id), "+a001.ci")
    # Regra viva: a estrutura nova vale na hora (kit novo).
    await client.patch(
        f"{CADS}/{kits['Kit 3'].id}",
        json={"tipo_id": str(cena.tipo[CHAVE_COMPOSICAO].id), "estrutura": "+a019"},
    )
    assert _comp(await _get(client, "dg009.sp+a019.sp", categoria="Celular Kit")) == (
        "Kit 3",
        "+a019.sp",
        "reconhecida",
    )
    # Sem tag no produto principal: a estrutura vai como está.
    assert _comp(await _get(client, "dg009+a001", categoria="Celular Kit")) == (
        "Kit 1",
        "+a001",
        "reconhecida",
    )


# ================================================================ escolher (PUT)


async def test_escolher_composicao_vale_em_todas_as_tags_e_tirar_volta_a_reconhecida(
    client, auth_as, cena, db: AsyncSession
):
    auth_as(cena.admin)
    kit4 = cena.kits["Kit 4"]
    q = {"categoria": "Celular Kit"}
    r = await _put(client, "dg002.pi+a001.pi", {"composicao_id": str(kit4.id)}, **q)
    assert r.status_code == 200, r.text
    assert _comp(r.json()) == ("Kit 4", "+a003.pi+a004.pi", "escolhida")
    regra = await db.get(ProdutoRegra, "dg002+a001", populate_existing=True)
    assert (regra.composicao_id, regra.atualizado_por) == (kit4.id, cena.admin.id)
    # A outra tag do mesmo código mostra a mesma, com a tag dela.
    assert _comp(await _get(client, "dg002.ci+a001.ci", **q)) == (
        "Kit 4",
        "+a003.ci+a004.ci",
        "escolhida",
    )
    # Tirar a escolha (null ou "") volta à reconhecida.
    for vazio in (None, ""):
        r = await _put(client, "dg002.ci+a001.ci", {"composicao_id": vazio}, **q)
        assert r.status_code == 200, r.text
        assert _comp(r.json()) == ("Kit 1", "+a001.ci", "reconhecida")
    assert (await db.get(ProdutoRegra, "dg002+a001", populate_existing=True)).composicao_id is None
    # Produto sem "+" pode escolher (não há reconhecida).
    r = await _put(client, "dg002.pi", {"composicao_id": str(cena.kits["Kit 2"].id)}, **q)
    assert _comp(r.json()) == ("Kit 2", "+a003.pi", "escolhida")


async def test_escolha_recusada_nao_grava(client, auth_as, cena, db: AsyncSession):
    auth_as(cena.admin)
    q = {"categoria": "Celular Kit"}
    sku = "dg002.pi+a001.pi"
    # Outro centro: a frase do pedido, com o centro que vale.
    r = await _put(client, sku, {"composicao_id": str(cena.kit_eletro.id)}, **q)
    assert r.status_code == 400, r.text
    assert r.json()["detail"] == {
        "code": "composicao_outro_centro",
        "message": "Escolha uma composição do centro de custo Celular.",
    }
    r = await _put(client, sku, {"produto_modelo_id": str(cena.modelos["M1 Listrada"].id)}, **q)
    assert r.status_code == 400, r.text
    assert r.json()["detail"] == {
        "code": "produto_modelo_outro_centro",
        "message": "Escolha um modelo do centro de custo Celular.",
    }
    # Tipo errado (um modelo na composição, uma cor, um id que não existe, lixo).
    for ruim in (str(cena.modelos["X1"].id), str(cena.azul.id), str(uuid.uuid4()), "kit", 3):
        r = await _put(client, sku, {"composicao_id": ruim}, **q)
        assert r.status_code == 400, ruim
        assert r.json()["detail"]["code"] == "composicao_invalida", ruim
        # M-655: o nome novo da sub-aba.
        assert "Cadastros › Estoque composição" in r.json()["detail"]["message"]
    for ruim in (str(cena.kits["Kit 1"].id), str(uuid.uuid4())):
        r = await _put(client, sku, {"produto_modelo_id": ruim}, **q)
        assert r.status_code == 400 and r.json()["detail"]["code"] == "produto_modelo_invalido"
        assert "Cadastros › Estoque modelo" in r.json()["detail"]["message"]
    # Sem centro de custo: "Escolha o centro de custo antes."
    r = await _put(client, sku, {"composicao_id": str(cena.kits["Kit 1"].id)})
    assert r.status_code == 400, r.text
    assert r.json()["detail"] == {
        "code": "composicao_sem_centro",
        "message": "Escolha o centro de custo antes.",
    }
    r = await _put(client, sku, {"produto_modelo_id": str(cena.modelos["X1"].id)})
    assert r.json()["detail"]["code"] == "produto_modelo_sem_centro"
    # Uma recusa não grava nada do resto do PUT.
    r = await _put(
        client,
        sku,
        {"cor_id": str(cena.azul.id), "composicao_id": str(cena.kit_eletro.id)},
        **q,
    )
    assert r.status_code == 400
    assert await db.get(ProdutoRegra, "dg002+a001", populate_existing=True) is None
    # Só administrador grava; quem vê a Tabela de Preços lê.
    auth_as(cena.leitor)
    r = await _put(client, sku, {"composicao_id": str(cena.kits["Kit 1"].id)}, **q)
    assert r.status_code == 403
    d = await _get(client, sku, **q)
    assert (d["pode_editar"], d["composicao"]) == (False, "Kit 1")


async def test_centro_do_mesmo_put_vale_e_trocar_o_centro_nao_tira_a_escolha(
    client, auth_as, cena, db: AsyncSession
):
    auth_as(cena.admin)
    q = {"categoria": "Celular Kit"}
    sku = "dg002.pi+a001.pi"
    # O centro escolhido no mesmo PUT é o que vale para conferir.
    r = await _put(
        client,
        sku,
        {"centro_custo_id": str(cena.cc["Eletro"].id), "composicao_id": str(cena.kit_eletro.id)},
        **q,
    )
    assert r.status_code == 200, r.text
    assert (r.json()["composicao_id"], r.json()["composicao_origem"]) == (
        str(cena.kit_eletro.id),
        "escolhida",
    )
    # Voltar ao centro herdado (Celular) NÃO tira a composição de Eletro: a tela avisa.
    r = await _put(client, sku, {"centro_custo_id": None}, **q)
    d = r.json()
    assert (
        d["composicao_id"],
        d["composicao_centro_custo"],
        d["centro_custo_herdado"]["nome"],
    ) == (
        str(cena.kit_eletro.id),
        "Eletro",
        "Celular",
    )
    # Mandar de novo a que já está gravada passa (nada muda); outra de Eletro, não.
    r = await _put(client, sku, {"composicao_id": str(cena.kit_eletro.id)}, **q)
    assert r.status_code == 200, r.text


async def test_produto_modelo_por_codigo(client, auth_as, cena, db: AsyncSession):
    auth_as(cena.admin)
    q = {"categoria": "Mala Kit"}
    m1 = cena.modelos["M1 Listrada"]
    d = await _get(client, "b019.12.24", **q)
    assert (d["produto_modelo_id"], d["produto_modelo"]) == (None, None)
    r = await _put(client, "b019.12.24", {"produto_modelo_id": str(m1.id)}, **q)
    assert r.status_code == 200, r.text
    d = r.json()
    assert (
        d["produto_modelo_id"],
        d["produto_modelo"],
        d["produto_modelo_centro_custo"],
        d["produto_modelo_centro_custo_id"],
    ) == (str(m1.id), "M1 Listrada", "Mala", str(cena.cc["Mala"].id))
    assert (await db.get(ProdutoRegra, "b019.12.24", populate_existing=True)).produto_modelo_id == (
        m1.id
    )
    # Renomear no Cadastros muda o que o produto mostra (guarda o id).
    r = await client.patch(f"{CADS}/{m1.id}", json={"nome": "M1 Listrada Nova"})
    assert r.status_code == 200, r.text
    assert (await _get(client, "b019.12.24", **q))["produto_modelo"] == "M1 Listrada Nova"
    r = await _put(client, "b019.12.24", {"produto_modelo_id": None}, **q)
    assert (r.json()["produto_modelo_id"], r.json()["produto_modelo"]) == (None, None)


async def test_historico_mostra_composicao_e_produto_modelo_com_o_nome(
    client, db: AsyncSession, cena
):
    token, _, _ = issue_session_token(sub=cena.admin.open_id, role=cena.admin.role.value)
    client.cookies.set(get_settings().cookie_name, token)
    q = {"categoria": "Celular Kit"}
    sku = "dg002.pi+a001.pi"
    assert (
        await _put(client, sku, {"composicao_id": str(cena.kits["Kit 1"].id)}, **q)
    ).status_code == 200
    assert (
        await _put(client, sku, {"composicao_id": str(cena.kits["Kit 4"].id)}, **q)
    ).status_code == 200
    r = await _put(client, sku, {"produto_modelo_id": str(cena.modelos["X1"].id)}, **q)
    assert r.status_code == 200, r.text
    alteracoes = (
        (
            await db.execute(
                select(HistoricoAlteracao)
                .where(HistoricoAlteracao.tabela == "produto_regras")
                .order_by(HistoricoAlteracao.id)
            )
        )
        .scalars()
        .all()
    )
    assert [a.operacao for a in alteracoes] == ["I", "U", "U"]
    fk = await leitura.nomes_de_fk(db, alteracoes)
    mudou = next(c for c in leitura.campos(alteracoes[1], fk) if c["campo"] == "composicao_id")
    assert mudou == {
        "campo": "composicao_id",
        "nome": "Composição",
        "antes": "Kit 1",
        "depois": "Kit 4",
    }
    mudou = next(c for c in leitura.campos(alteracoes[2], fk) if c["campo"] == "produto_modelo_id")
    assert (mudou["nome"], mudou["antes"], mudou["depois"]) == ("Produto modelo", "—", "X1")
    assert nomes.nome_campo("produto_modelo_id") == "Produto modelo"
    assert alteracoes[1].rotulo == "dg002+a001"


# ================================================================ lista


async def test_lista_traz_os_mesmos_campos_do_get(client, auth_as, cena):
    auth_as(cena.admin)
    await _put(
        client,
        "b019.12.24",
        {"produto_modelo_id": str(cena.modelos["M2 Lisa"].id)},
        categoria="Mala Kit",
    )
    await _put(
        client,
        "dg002.sp+a003.sp",
        {"composicao_id": str(cena.kits["Kit 6"].id)},
        categoria="Celular Kit",
    )
    itens = [
        {"sku": "dg002.pi+a001.pi", "categoria": "Celular Kit"},
        {"sku": "dg002.ci+a003.ci", "categoria": "Celular Kit"},
        {"sku": "dg002.pi", "categoria": "Celular Kit"},
        {"sku": "b019.12.24", "categoria": "Mala Kit"},
        {"sku": "b019.12.24.sp", "categoria": "Mala Kit"},
        {"sku": "uaf001.ra+a001.ra", "categoria": "Eletro Kit"},
        {"sku": "z2813"},
    ]
    r = await client.post(f"{REGRAS}/lista", json={"produtos": itens})
    assert r.status_code == 200, r.text
    p = r.json()["produtos"]
    assert _comp(p["dg002.pi+a001.pi"]) == ("Kit 1", "+a001.pi", "reconhecida")
    assert _comp(p["dg002.ci+a003.ci"]) == ("Kit 6", "+a003.ci+a019.ci", "escolhida")
    assert p["b019.12.24"]["produto_modelo"] == "M2 Lisa"
    # A outra tag do mesmo código (b019.12.24.sp → b019.12.24) mostra o mesmo.
    assert p["b019.12.24.sp"]["produto_modelo"] == "M2 Lisa"
    for item in itens:
        um = await _get(client, item["sku"], categoria=item.get("categoria"))
        assert {k: p[item["sku"]][k] for k in CAMPOS} == {k: um[k] for k in CAMPOS}, item


# ================================================================ Modelo do certificado (item 5)


async def test_modelo_do_certificado_fica_vazio_sem_certificado(
    client, auth_as, cena, db: AsyncSession
):
    auth_as(cena.admin)
    raiz = Segment(name="Mala", slug="mala", sort_order=0)
    db.add(raiz)
    await db.flush()
    folha = Segment(name="Mala despacho", slug="mala-despacho", parent_id=raiz.id, sort_order=0)
    db.add(folha)
    await db.flush()
    linha = PricingProduct(
        user_id=cena.admin.id, sku="b019.12.24", name="mala", model="ABS", segment_id=folha.id
    )
    db.add(linha)
    await db.commit()
    q = {"linha": str(linha.id), "categoria": "Mala Kit"}
    r = await _put(client, "b019.12.24", {"modelo": "Listrada M1"}, **q)
    assert r.status_code == 200, r.text
    d = r.json()
    # Sem certificado: vazio (nem o digitado nem o da linha); o digitado continua guardado.
    assert (d["modelo"], d["modelo_efetivo"], d["modelo_origem"], d["modelo_travado"]) == (
        "Listrada M1",
        None,
        None,
        False,
    )
    assert d["modelo_linha"] == "ABS"
    lista = (
        await client.post(
            f"{REGRAS}/lista",
            json={"produtos": [{"sku": "b019.12.24", "linha": str(linha.id)}]},
        )
    ).json()["produtos"]["b019.12.24"]
    assert (lista["modelo"], lista["modelo_origem"]) == (None, None)
    # Com certificado (sem número): como antes, o digitado.
    cert = FinanceiroSuprimentos(produto="mala", modelo=None, certificado="inmetro")
    db.add(cert)
    await db.flush()
    linha.certificacao_id = cert.id
    await db.commit()
    try:
        d = await _get(client, "b019.12.24", **q)
        assert (d["modelo_efetivo"], d["modelo_origem"]) == ("Listrada M1", "digitado")
    finally:
        linha.certificacao_id = None
        await db.commit()
        await db.delete(cert)
        await db.commit()


# ================================================================ Cadastros: em uso não sai


async def test_composicao_ou_modelo_em_uso_nao_sai_nem_muda_de_tipo(
    client, auth_as, cena, db: AsyncSession, erp_kits
):
    auth_as(cena.admin)
    kit4, m1 = cena.kits["Kit 4"], cena.modelos["M1 Listrada"]
    await _put(client, "dg002.pi+a001.pi", {"composicao_id": str(kit4.id)}, categoria="Celular Kit")
    await _put(client, "dg003.pi+a001.pi", {"composicao_id": str(kit4.id)}, categoria="Celular Kit")
    await _put(client, "b019.12.24", {"produto_modelo_id": str(m1.id)}, categoria="Mala Kit")
    uso = (await client.get(f"{CADS}/{kit4.id}/uso")).json()
    msg_kit = (
        "2 produtos usam a composição “Kit 4”. Troque a composição desses produtos antes: nenhum "
        "produto pode perder a composição."
    )
    assert uso == {"regra": "composicao", "produtos": 2, "bloqueia": True, "mensagem": msg_kit}
    r = await client.delete(f"{CADS}/{kit4.id}?confirmar=true")
    assert r.status_code == 409, r.text
    assert r.json()["detail"] == {"code": "composicao_em_uso", "produtos": 2, "mensagem": msg_kit}
    r = await client.patch(f"{CADS}/{kit4.id}", json={"tipo_id": str(cena.tipo[CHAVE_COR].id)})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "composicao_em_uso"
    msg_m1 = (
        "1 produto usa o modelo “M1 Listrada”. Troque o modelo desses produtos antes: nenhum "
        "produto pode perder o modelo."
    )
    r = await client.delete(f"{CADS}/{m1.id}")
    assert r.status_code == 409, r.text
    assert r.json()["detail"] == {"code": "modelo_em_uso", "produtos": 1, "mensagem": msg_m1}
    # Renomear pode (o produto guarda o id).
    r = await client.patch(f"{CADS}/{kit4.id}", json={"nome": "Kit Quatro"})
    assert r.status_code == 200, r.text
    assert (await _get(client, "dg002.ci+a001.ci", categoria="Celular Kit"))["composicao"] == (
        "Kit Quatro"
    )
    # Nenhum kit do ERP mostra o Kit 1 reconhecido (a lista falsa está vazia): ele pode sair. Com
    # kit que o mostra, não sai (test_composicao_reconhecida_conta_como_uso_e_nao_sai).
    assert (await client.get(f"{CADS}/{cena.kits['Kit 1'].id}/uso")).json()["bloqueia"] is False
    # Tirada a escolha nos produtos, sai.
    await _put(client, "dg002.pi+a001.pi", {"composicao_id": None}, categoria="Celular Kit")
    await _put(client, "dg003.pi+a001.pi", {"composicao_id": None}, categoria="Celular Kit")
    assert (await client.delete(f"{CADS}/{kit4.id}")).status_code == 204
    assert await db.get(ProdutoCadastro, kit4.id, populate_existing=True) is None


async def test_composicao_reconhecida_conta_como_uso_e_nao_sai(
    client, auth_as, cena, db: AsyncSession, erp_kits
):
    """Revisão de 01/12/2026 (M-208 item 3 / M-210 itens 4 e 7): a composição que o kit mostra
    RECONHECIDA pelo código (não gravada) é a composição dele — excluir o "Kit 1" deixaria esses
    kits com Composição "—". Conta como uso, como a Cor: a mesma conta da lista (o centro que vale:
    o escolhido, senão a linha da Tabela de Preços, senão a categoria), por código sem a tag."""
    auth_as(cena.admin)
    kit1, kit2 = cena.kits["Kit 1"], cena.kits["Kit 2"]
    # Uma linha da Tabela de Preços no departamento Celular (a raiz do centro Celular).
    raiz = Segment(name="Celular", slug="celular", sort_order=0)
    db.add(raiz)
    await db.flush()
    folha = Segment(name="Celular kit", slug="celular-kit", parent_id=raiz.id, sort_order=0)
    db.add(folha)
    cena.cc["Celular"].segment_id = raiz.id
    await db.flush()
    linha = PricingProduct(user_id=cena.admin.id, sku="dg010", name="kit", segment_id=folha.id)
    db.add(linha)
    await db.commit()
    # dg004: escolheu o Kit 2; dg006: centro Celular escolhido (a categoria é de Eletro).
    q = {"categoria": "Celular Kit"}
    assert (await _put(client, "dg004.pi+a001.pi", {"composicao_id": str(kit2.id)}, **q)).is_success
    r = await _put(client, "dg006.pi+a001.pi", {"centro_custo_id": str(cena.cc["Celular"].id)})
    assert r.is_success, r.text
    erp_kits.kits = [
        # Reconhecem o Kit 1 de Celular: pela categoria (duas tags do mesmo código contam uma vez),
        # pela linha (que vence a categoria de Eletro) e pelo centro escolhido.
        {"sku": "dg002.pi+a001.pi", "pricing_id": None, "category": "Celular Kit"},
        {"sku": "dg002.ci+a001.ci", "pricing_id": None, "category": "Celular Kit"},
        {"sku": "dg010.pi+a001.pi", "pricing_id": str(linha.id), "category": "Eletro Kit"},
        {"sku": "dg006.pi+a001.pi", "pricing_id": None, "category": "Eletro Kit"},
        # Não contam para o Kit 1 de Celular: o "Kit 1" do centro Eletro, a escolha de outra
        # composição, sem centro, outra estrutura (nunca "termina com"), sem "+".
        {"sku": "uaf001.ra+a001.ra", "pricing_id": None, "category": "Eletro Kit"},
        {"sku": "dg004.pi+a001.pi", "pricing_id": None, "category": "Celular Kit"},
        {"sku": "dg005.pi+a001.pi", "pricing_id": None, "category": None},
        {"sku": "dg007.pi+a003.pi+a001.pi", "pricing_id": None, "category": "Celular Kit"},
        {"sku": "dg008.pi", "pricing_id": None, "category": "Celular Kit"},
    ]
    # A mesma conta da lista do Produtos 2: quem mostra o Kit 1 reconhecido.
    campos = (("sku", "sku"), ("linha", "pricing_id"), ("categoria", "category"))
    itens = [{k: i[d] for k, d in campos if i[d]} for i in erp_kits.kits]
    p = (await client.post(f"{REGRAS}/lista", json={"produtos": itens})).json()["produtos"]
    na_lista = {
        p[i["sku"]]["sku_base"]
        for i in itens
        if p[i["sku"]]["composicao_id"] == str(kit1.id)
        and p[i["sku"]]["composicao_origem"] == "reconhecida"
    }
    assert na_lista == {"dg002+a001", "dg010+a001", "dg006+a001"}

    msg = (
        "3 produtos usam a composição “Kit 1”. Troque a composição desses produtos antes: nenhum "
        "produto pode perder a composição."
    )
    uso = (await client.get(f"{CADS}/{kit1.id}/uso")).json()
    assert uso == {"regra": "composicao", "produtos": 3, "bloqueia": True, "mensagem": msg}
    assert erp_kits.perguntas[-1] == {"tags": None, "kits": True}
    r = await client.delete(f"{CADS}/{kit1.id}?confirmar=true")
    assert r.status_code == 409, r.text
    assert r.json()["detail"] == {"code": "composicao_em_uso", "produtos": 3, "mensagem": msg}
    r = await client.patch(f"{CADS}/{kit1.id}", json={"tipo_id": str(cena.tipo[CHAVE_COR].id)})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "composicao_em_uso"
    assert await db.get(ProdutoCadastro, kit1.id, populate_existing=True) is not None
    # A escolhida e a reconhecida somam: o Kit 2 (+a003) escolhido no dg004 e reconhecido no dg011.
    erp_kits.kits.append({"sku": "dg011.sp+a003.sp", "pricing_id": None, "category": "Celular Kit"})
    assert (await client.get(f"{CADS}/{kit2.id}/uso")).json()["produtos"] == 2
    # O "Kit 1" de Eletro: só o uaf001 (o dg010 e o dg006 valem em Celular).
    uso = (await client.get(f"{CADS}/{cena.kit_eletro.id}/uso")).json()
    assert (uso["produtos"], uso["bloqueia"]) == (1, True)

    # Sem resposta do ERP: não dá para conferir — recusa, como a Categoria (nada sai).
    erp_kits.fora = True
    sem = (
        "Não consegui conferir na base da tela Estoque quantos produtos usam a composição “Kit 1”. "
        "Nada foi mudado; tente de novo em instantes."
    )
    uso = (await client.get(f"{CADS}/{kit1.id}/uso")).json()
    assert uso == {"regra": "composicao", "produtos": None, "bloqueia": True, "mensagem": sem}
    r = await client.delete(f"{CADS}/{kit1.id}")
    assert r.status_code == 503, r.text
    assert r.json()["detail"] == {"code": "erp_indisponivel", "mensagem": sem}
    assert await db.get(ProdutoCadastro, kit1.id, populate_existing=True) is not None

    # Composição sem estrutura não é reconhecida em nenhum kit: nem pergunta ao ERP, e sai.
    sem_estrutura = ProdutoCadastro(
        tipo_id=cena.tipo[CHAVE_COMPOSICAO].id, nome="Kit 9", centro_custo_id=cena.cc["Celular"].id
    )
    db.add(sem_estrutura)
    await db.commit()
    perguntas = len(erp_kits.perguntas)
    assert (await client.get(f"{CADS}/{sem_estrutura.id}/uso")).json()["bloqueia"] is False
    assert (await client.delete(f"{CADS}/{sem_estrutura.id}")).status_code == 204
    assert len(erp_kits.perguntas) == perguntas

    # O ERP volta e os kits passam a escolher outra composição: o Kit 1 sai.
    erp_kits.fora = False
    for sku in ("dg002.pi+a001.pi", "dg010.pi+a001.pi", "dg006.pi+a001.pi"):
        r = await _put(client, sku, {"composicao_id": str(kit2.id)}, **q)
        assert r.status_code == 200, r.text
    assert (await client.get(f"{CADS}/{kit1.id}/uso")).json()["bloqueia"] is False
    assert (await client.delete(f"{CADS}/{kit1.id}")).status_code == 204
