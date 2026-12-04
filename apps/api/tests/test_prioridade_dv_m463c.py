"""M-463, parte C (04/12/2026): o .dv como destino da prioridade, só quando a pessoa o escolhe.

- a migration 0569 igual ao modelo, com os dados intactos; não desce com .dv escolhido;
- a soma dos anúncios (irmãos e saldo) não muda com o .dv aceito na prioridade;
- o robô troca só com .dv escolhido e peça nele, o kit inteiro, e não tira nada do .dv;
- as regras por dia e horário, o Estoque (opções e recusas) e o produto z com .dv só no cadastro;
- quem tira o lote do código (margem, DUIMP, garantia, devolução) e o Flex entendem o .dv.
Só dados FALSOS; nenhuma rede.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
from datetime import time
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app import redis_client
from app.config import get_settings
from app.models import (
    Base,
    BlingOrder,
    Product,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    UserRole,
)
from app.models.pedido_situacao import PedidoAlteracao
from app.models.produto_cadastro import CHAVE_TAG_ENVIO
from app.services import (
    devolution_stock_return,
    estoque_familia,
    flex_tag_conta,
    flex_tag_em_uso,
    garantia_resumo,
    marketplace_financials,
    nf_emissao_gerar,
)
from app.services import prioridade_estoque as prio
from app.services import prioridade_regras_robo as robo
from app.services import produto_prioridade as pprio
from app.services.produto_prioridade_regras import Especifica, Regras
from tests.test_flex_tag_ativo_m370 import _Redis
from tests.test_prioridade_regras_robo_m360 import QUI, SAB, SEMANA, _cache, _decidir, cena, em

__all__ = ["cena"]  # a fixture do Bling de mentira

pytestmark = pytest.mark.asyncio

ROTA = "/api/produto-regras"
MSG_TAG = "Escolha uma tag de venda: .ci, .dv, .pi, .ra, .sa ou .sp."
_RAIZ = Path(__file__).resolve().parent.parent


# ================================================================ a migration


async def test_migration_0569(db: AsyncSession):
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    assert len(ScriptDirectory.from_config(cfg).get_heads()) == 1
    arquivo = _RAIZ / "alembic" / "versions" / "0569_prioridade_dv.py"
    spec = importlib.util.spec_from_file_location("migration_0569", arquivo)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0569"

    async def passo(nome: str) -> None:
        def rodar(conn) -> None:
            with Operations.context(MigrationContext.configure(conn)):
                getattr(mod, nome)()

        await (await db.connection()).run_sync(rodar)
        await db.commit()

    async def checks(schema: str) -> list[tuple]:
        linhas = await db.execute(
            text(
                "SELECT conname, pg_get_constraintdef(oid), convalidated FROM pg_constraint"
                " WHERE conname = ANY(:n) AND connamespace = CAST(:s AS regnamespace) ORDER BY 1"
            ),
            {"n": [c[1] for c in mod.CHECKS], "s": schema},
        )
        return [tuple(x) for x in linhas]

    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    for tabela, check, _nova, antes in mod.CHECKS:
        await db.execute(
            text(f'CREATE TABLE "{rascunho}".{tabela} (LIKE "{modelo}".{tabela} INCLUDING ALL)')
        )
        await db.execute(
            text(
                f'ALTER TABLE "{rascunho}".{tabela} DROP CONSTRAINT {check},'
                f" ADD CONSTRAINT {check} CHECK ({antes})"
            )
        )
    regras = f'"{rascunho}".produto_regras'
    especificas = f'"{rascunho}".produto_prioridade_regras'
    await db.execute(
        text(f"INSERT INTO {regras} (sku_base, prioridade_estoque) VALUES ('dg010', 'sp')")
    )
    await db.execute(
        text(
            f"INSERT INTO {especificas} (sku_base, tipo, tags)"
            " VALUES ('dg010', 'geral', ARRAY['ci'])"
        )
    )
    await db.commit()
    mod.SCHEMA = rascunho
    try:
        de_antes = await checks(rascunho)
        await passo("upgrade")
        feito = await checks(rascunho)
        assert feito == await checks(modelo) != de_antes
        assert [v for _n, _d, v in feito] == [True, True]
        assert (
            await db.execute(text(f"SELECT prioridade_estoque FROM {regras}"))
        ).scalar_one() == "sp"
        # Com .dv escolhido em qualquer uma das duas, não desce e nada muda.
        for por, tirar in (
            ("prioridade_estoque = 'dv'", "prioridade_estoque = NULL"),
            ("tags = ARRAY['ci', 'dv']", "tags = ARRAY['ci']"),
        ):
            tabela = regras if "estoque" in por else especificas
            await db.execute(text(f"UPDATE {tabela} SET {por}"))
            await db.commit()
            with pytest.raises(RuntimeError, match=r"há 1 produto\(s\) com a prioridade \.dv"):
                await passo("downgrade")
            await db.rollback()
            assert await checks(rascunho) == feito
            await db.execute(text(f"UPDATE {tabela} SET {tirar}"))
            await db.commit()
        await passo("downgrade")
        assert await checks(rascunho) == de_antes
        with pytest.raises(Exception, match="ck_produto_regras_prioridade_estoque"):
            await db.execute(text(f"UPDATE {regras} SET prioridade_estoque = 'dv'"))
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()


# ================================================================ a soma dos anúncios


async def test_o_anuncio_nao_soma_o_dv(db, make_user, monkeypatch):
    """Os mesmos números de antes: o .dv não é irmão, não forma família e não entra na soma."""
    assert estoque_familia.LOTES_DE_VENDA == {"ci", "pi", "ra", "sa", "sp"}
    cfg = get_settings()
    for chave, valor in {"ativo": True, "prefixos": "", "minimo": 0}.items():
        monkeypatch.setattr(cfg, f"estoque_familia_{chave}", valor)
    dono = (await make_user()).id
    saldos = {"dg010.ci": 3, "dg010.sp": 4, "dg010.dv": 500}
    produtos = {
        s: Product(user_id=dono, sku=s, name=s, stock=n, situacao="A") for s, n in saldos.items()
    }
    db.add_all(produtos.values())
    db.add(ProdutoRegra(sku_base="dg010", prioridade_estoque="dv"))
    await db.commit()
    assert estoque_familia.irmaos("dg010.ci") == [
        f"dg010.{t}" for t in ("ci", "pi", "ra", "sa", "sp")
    ]
    assert estoque_familia.irmaos("dg010.dv") == []
    assert estoque_familia.lote_de("dg010.dv") is estoque_familia.chave_familia("dg010.dv") is None
    for sku, publica in {"dg010.ci": 7, "dg010.sp": 7, "dg010.dv": 500}.items():
        assert await estoque_familia.saldo_publicavel(db, produtos[sku]) == publica, sku


# ================================================================ o robô da prioridade


async def _itens(db: AsyncSession) -> list[str]:
    db.expire_all()
    ordem = (BlingOrder.numero, BlingOrder.item_index)
    return list((await db.execute(select(BlingOrder.item_codigo).order_by(*ordem))).scalars())


async def test_so_troca_com_o_dv_escolhido_e_com_peca(db, cena):  # noqa: F811
    await cena.produtos(
        dg010_ci=9, dg010_dv=3, a001_ci=9, a001_dv=9, dg010_ci__a001_ci=0, dg010_dv__a001_dv=0
    )
    await cena.pedido(1, [("dg010.ci", 1)], em(QUI, "10:00"))
    await cena.pedido(2, [("dg010.ci+a001.ci", 1)], em(QUI, "10:00"))
    await cena.pedido(3, [("dg010.ci", 2)], em(QUI, "10:00"))  # só sobra 1 no .dv
    await cena.pedido(4, [("dg010.us", 1)], em(QUI, "10:00"))
    antes = await _itens(db)
    assert (await prio.prioridade_estoque_sweep())["trocados"] == 0
    assert await _itens(db) == antes

    await cena.regras("dg010", Regras((".dv",)))
    assert (await prio.prioridade_estoque_sweep())["trocados"] == 2
    ficou = ["dg010.dv", "dg010.dv+a001.dv", "dg010.ci", "dg010.us"]
    assert await _itens(db) == ficou
    linhas = (await db.execute(select(PedidoAlteracao.sku_depois))).scalars().all()
    assert sorted(linhas) == ["dg010.dv", "dg010.dv+a001.dv"]  # aparece em ALTERAÇÕES

    # O que está no .dv fica: nem a prioridade desmarcada, nem outra, tira de lá.
    for outra in (None, "ci"):
        regra = await db.get(ProdutoRegra, "dg010", populate_existing=True)
        regra.prioridade_estoque = outra
        await db.commit()
        assert (await prio.prioridade_estoque_sweep())["trocados"] == 0
        assert await _itens(db) == ficou


@pytest.mark.parametrize("no_dv", [None, 0, 5])
async def test_o_resto_do_pedido_fica_num_estoque_so(db, cena, no_dv):  # noqa: F811
    """Sem peça no .dv (ou sem o dg010.dv), o pedido é decidido como se não houvesse prioridade; com
    peça, só o dg010 vai para lá. Tudo numa rodada: a NF automática lê logo depois."""
    saldos = {f"dg0{n}_{t}": s for n in (10, 52, 53) for t, s in (("ci", 9), ("sp", 3))}
    await cena.produtos(**saldos, **({} if no_dv is None else {"dg010_dv": no_dv}))
    await cena.regras("dg010", Regras((".dv",)))
    await cena.pedido(1, [("dg010.ci", 1), ("dg052.sp", 1)], em(QUI, "10:00"))
    await cena.pedido(2, [("dg010.ci", 1), ("dg052.sp", 1), ("dg053.ci", 1)], em(QUI, "10:00"))
    await prio.prioridade_estoque_sweep()
    ficou = await _itens(db)
    juntos = ["dg010.ci", "dg052.ci"]
    if no_dv:
        assert ficou == ["dg010.dv", "dg052.sp", "dg010.dv", "dg052.ci", "dg053.ci"]
    else:
        assert ficou == [*juntos, *juntos, "dg053.ci"]
    assert (await prio.prioridade_estoque_sweep())["trocados"] == 0
    assert await _itens(db) == ficou


async def test_o_pedido_flex_avisa_do_item_levado_ao_dv():
    """O pedido que virou Flex depois da troca: antes, o item sem lote de venda ficava calado."""

    async def faltas(codigo: str, mapa: dict[str, str]) -> list[str]:
        plano = await prio._decidir_flex(None, {}, qtd_por_codigo={codigo: 1}, mapa=mapa)
        return plano["faltas"]

    (falta,) = await faltas("dg010.dv", {"dg010": "dv"})
    assert falta == "dg010.dv: o lote .dv não tem .sp equivalente — trocar à mão"
    for codigo in ("dg010.dv", "b025.12", "z0218"):  # sem .dv escolhido, como antes
        assert await faltas(codigo, {"dg010": "sp", "z0218": "dv"}) == []


# ================================================================ as regras por dia e horário


async def test_o_dv_nas_regras():
    cache = _cache(dg054_ci=9, dg054_sp=0, dg054_dv=5, a001_ci=9, a001_sp=9)
    dia_todo = (Especifica(SEMANA, time(0), time(23, 59), ".dv"),)
    for regra, ficou in (
        (Regras((".dv", ".sp")), ("dg054.dv", "Geral 1º")),
        (Regras((".sp", ".dv")), ("dg054.dv", "Geral 2º")),
        (Regras((".sp",), dia_todo), ("dg054.dv", "Seg a Sex 00:00–23:59")),
    ):
        assert await _decidir({"dg054.ci": 1}, cache, regras={"dg054": regra}) == {
            "dg054.ci": ficou
        }
    # Dois itens: com o .dv em 1º, cada um vai para o seu; em 2º, não leva o pedido para o .dv.
    dois = {"dg054.ci": 1, "a001.ci": 1}
    for geral, ficou in (
        ((".dv", ".sp"), {"dg054.ci": "dg054.dv", "a001.ci": "a001.ci"}),
        ((".sp", ".dv"), {"dg054.ci": "dg054.ci", "a001.ci": "a001.ci"}),
    ):
        destinos = await _decidir(dois, cache, regras={"dg054": Regras(geral)})
        assert {c: d[0] for c, d in destinos.items()} == ficou
    # Sem peça no .dv, a tag seguinte; e o resto do pedido segue num estoque só.
    cache = _cache(dg054_ci=9, dg054_sp=9, dg054_dv=0, a001_ci=9, a001_sp=9, a003_ci=9, a003_sp=1)
    for geral, saldo, ficou in (
        ((".dv",), 0, {"dg054.ci": "dg054.ci", "a001.sp": "a001.ci"}),
        ((".dv", ".sp"), 0, {"dg054.ci": "dg054.sp", "a001.sp": "a001.sp"}),
        ((".dv",), 5, {"dg054.ci": "dg054.dv", "a001.sp": "a001.ci", "a003.ci": "a003.ci"}),
    ):
        cache["dg054.dv"]["stock"] = saldo
        destinos = await _decidir(dict.fromkeys(ficou, 1), cache, regras={"dg054": Regras(geral)})
        assert {c: d[0] for c, d in destinos.items()} == ficou
    # O item no .dv não sai de lá; o saldo do .dv só é lido quando a regra o tem.
    assert await _decidir({"dg054.dv": 1}, cache) == {}
    assert "dg054.dv" in robo._codigos(["dg054.ci"], {"dg054": Regras((".dv",))})
    assert "dg054.dv" not in robo._codigos(["dg054.ci"], {"dg054": Regras((".sp",))})


async def test_o_registro_mostra_o_dv(db, cena):  # noqa: F811
    await cena.produtos(dg010_ci=9, dg010_dv=3)
    await cena.regras("dg010", Regras((".dv", ".ci")))
    await cena.pedido(1, [("dg010.ci", 1)], em(SAB, "10:00"))
    await prio.prioridade_estoque_sweep()
    assert await cena.ficou() == {1: ("dv", "dv", "Geral 1º")}
    await prio.prioridade_estoque_sweep()  # já no .dv: a linha fica como estava
    assert await cena.ficou() == {1: ("dv", "dv", "Geral 1º")}


# ================================================================ o Estoque


@pytest.fixture
async def estoque(db: AsyncSession, make_user, auth_as):
    admin = await make_user(role=UserRole.ADMIN)
    tipo = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    db.add(tipo)
    await db.flush()
    tags = {
        t: ProdutoCadastro(tipo_id=tipo.id, nome=t)
        for t in (".cd", ".ci", ".dv", ".pi", ".ra", ".sa", ".sp")
    }
    db.add_all(tags.values())
    db.add_all(
        Product(user_id=admin.id, sku=s, name=s, situacao="A", formato="S", stock=n)
        for s, n in {"dg010.ci": 5, "dg010.dv": 7, "z0218": 4, "z0218.sp": 2, "dg057.ci": 1}.items()
    )
    await db.flush()
    db.add(ProdutoRegra(sku_base="z0218", tag_envio_id=tags[".dv"].id))
    await db.execute(
        text(
            f'CREATE TABLE IF NOT EXISTS "{Base.metadata.schema}".pricing_product_variant ('
            " pricing_product_id uuid NOT NULL, segment_id uuid, variant_norm text NOT NULL,"
            " vlen int NOT NULL)"
        )
    )
    await db.commit()
    auth_as(admin)


async def test_o_dv_no_produto(client, estoque, db):
    opcao = {"tag": ".dv", "sku": "dg010.dv", "estoque": 7, "ativo": True}
    r = (await client.get(f"{ROTA}/dg010.ci")).json()
    assert (r["prioridade_estoque"], r["prioridade_opcoes"]) == (None, [opcao])
    r = await client.put(f"{ROTA}/dg010.ci", json={"prioridade_estoque": ".dv"})
    assert (r.status_code, r.json()["prioridade_estoque"]) == (200, "dv"), r.text
    assert await prio._mapa_prioridades(db) == {"dg010": "dv"}
    # O dg010.dv não tem prioridade própria, como o .cd.
    r = (await client.get(f"{ROTA}/dg010.dv")).json()
    assert (r["prioridade_estoque"], r["prioridade_opcoes"]) == (None, [])
    r = await client.put(f"{ROTA}/dg010.dv", json={"prioridade_estoque": None})
    assert (r.status_code, r.json()["detail"]["code"]) == (400, pprio.CODE_FORA)
    r = await client.put(f"{ROTA}/dg010.ci", json={"prioridade_estoque": "cd"})
    assert (r.status_code, r.json()["detail"]["message"]) == (400, MSG_TAG)
    # A lista e as regras por dia e horário.
    corpo = {"produtos": [{"sku": s} for s in ("dg010.ci", "dg010.dv")]}
    r = (await client.post(f"{ROTA}/lista", json=corpo)).json()["produtos"]
    assert [r[s]["prioridade_estoque"] for s in ("dg010.ci", "dg010.dv")] == ["dv", None]
    r = (await client.get(f"{ROTA}/dg010.ci/prioridade-regras")).json()
    assert r["pode_editar"] and r["geral"] == [".dv"]
    assert [o["tag"] for o in r["opcoes"]] == [".ci", ".dv"]
    manha = {"dias": [0], "de": "08:00", "ate": "12:00", "tag": ".dv"}
    r = await client.put(
        f"{ROTA}/dg010.ci/prioridade-regras",
        json={"geral": [".ci", ".dv"], "especificas": [manha], "versao": r["versao"]},
    )
    assert (r.status_code, r.json()["geral"]) == (200, [".ci", ".dv"]), r.text


async def test_produto_z_com_dv_so_no_cadastro(client, estoque, db):
    """z0218 (Tag de envio .dv, sem tag no código): não há para onde trocar, e nada dá erro."""
    for sku in ("z0218", "z0218.sp"):
        r = await client.get(f"{ROTA}/{sku}")
        assert (r.status_code, r.json()["prioridade_opcoes"]) == (200, []), r.text
        r = (await client.get(f"{ROTA}/{sku}/prioridade-regras")).json()
        assert (r["pode_editar"], r["opcoes"]) == (False, [])
    for sku, code in (("z0218", pprio.CODE_FORA), ("z0218.sp", pprio.CODE_SEM_ATIVO)):
        r = await client.put(f"{ROTA}/{sku}", json={"prioridade_estoque": "dv"})
        assert (r.status_code, r.json()["detail"]["code"]) == (400, code)
    # Nem com a prioridade gravada no banco.
    assert prio.analisa_codigo("z0218") is prio.onde_ficou("z0218") is None
    destinos = await _decidir(
        {"z0218": 1}, _cache(z0218=4), regras={"z0218": Regras((".dv", ".sp"))}
    )
    assert destinos == {}


# ================================================================ quem tira o lote do código


async def test_quem_tira_o_lote_entende_o_dv():
    chaves = marketplace_financials._ml_chaves_de_sku
    assert "dg010" in chaves({"dg010.dv"}) & chaves({"DG010.ci"})
    assert "dg010+a001" in chaves({"dg010.dv+a001.dv"}) & chaves({"dg010.sp+a001.sp"})
    assert nf_emissao_gerar._candidatos_da_peca("dg010.dv") == ["dg010.dv", "dg010"]
    assert garantia_resumo.produto_base("dg010.dv+a001.dv") == "dg010"
    assert devolution_stock_return._sku_base("dg010.dv") == "dg010"
    assert prio._base_de("DG010.dv") == "dg010"
    for sku in ("uaf001m1.110", "b025.12", "z0218"):  # como antes
        assert chaves({sku}) == {sku}
        assert nf_emissao_gerar._candidatos_da_peca(sku) == [sku]
        assert garantia_resumo.produto_base(sku) == devolution_stock_return._sku_base(sku) == sku


async def test_flex_os_codigos_sem_tag_de_cada_tag(db, estoque, make_user, monkeypatch):
    """A Tag de envio do cadastro vence a Categoria: a mala com .dv sai do .cd e entra no .dv."""
    dono = (await make_user()).id
    cadastro = {c.nome: c.id for c in (await db.execute(select(ProdutoCadastro))).scalars()}
    db.add_all(
        Product(user_id=dono, sku=s, name=s, situacao="A", formato="S", categoria_nome="Mala")
        for s in ("b001", "b002", "b003", "z2827.us", "z2828.us")
    )
    db.add_all(
        ProdutoRegra(sku_base=s, tag_envio_id=cadastro[t])
        for s, t in {"b002": ".dv", "b003": ".cd", "z2827.us": ".dv"}.items()
    )
    await db.commit()

    async def lidos(**k) -> set[str]:
        return set((await flex_tag_conta._sem_tag(db, kits=True, **k))[0])

    assert await lidos() == {"b001", "b003"}
    assert await lidos(da_tag=".dv") == {"z0218", "b002", "z2827.us"}
    assert await lidos(da_tag=".sa") == set()

    # O robô lê de novo a cada rodada; se não der, valem os guardados (e nada é ligado com eles).
    monkeypatch.setattr(redis_client, "redis", _Redis())
    codigos = frozenset({"z0218", "b002", "z2827.us"}), frozenset()
    assert await flex_tag_em_uso._ler_codigos_sem_tag("dv", kits=True) == (codigos, True)
    assert await flex_tag_em_uso._ler_codigos_sem_tag("sa", kits=True) == (
        (frozenset(), frozenset()),
        True,
    )
    assert "flex:codigos_do_dv:com_kits" in redis_client.redis.guardado

    async def caiu(*_a, **_k):
        raise TimeoutError

    monkeypatch.setattr(flex_tag_conta, "_sem_tag", caiu)
    assert await flex_tag_em_uso._ler_codigos_sem_tag("dv", kits=True) == (codigos, False)
