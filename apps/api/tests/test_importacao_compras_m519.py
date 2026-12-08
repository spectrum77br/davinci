# ruff: noqa: F811 — a cena (fixture) vem de tests/test_importacao_estoque_m270.py
"""M-519 (06/12/2026): tela Compras (Celular, Eletro e Mala) só com os Simples de Compras = Sim.

Pedido do dono (05/12/2026): "Só vai aparecer na planilha de compras os produtos com flag de compra
marcados com sim e de composição simples." O interruptor é o da M-518 (`produto_regras.compras`,
pelo número sem a tag; sem registro = Não) e o kit é o da M-518 ("+" ou Composto no cadastro).

- Simples do Celular fora dos lotes abertos, com Compras = Sim: nasce e aparece; desligado no
  Produtos 2 (por outra tag do mesmo número), some da lista e da contagem na hora; religado, volta
  a MESMA linha (id, DUIMP e NCM), sem nascer outra.
- dg057.ci desligado com 40 no AG299 aberto: continua, com a dica "Compras desligado; fica até o
  lote fechar"; lote fechado, sai; reaberto, volta com a dica; Compras ligado, sem a dica.
- Salvado (Condição que não é Novo) com Compras = Sim aparece; Novo sem Compras não nasce.
- Kit ("+", Composto, número com um código Composto) nunca aparece nem nasce, mesmo com o Compras
  gravado ligado; com quantidade em lote aberto, a exceção do lote vale (com a dica).
- Mala e Eletro iguais; Insumos não tem aba (Simples de Insumos com Compras = Sim não nasce).
- A contagem (GET /categoria-counts) é sempre o tamanho da lista; nenhuma linha sai de
  import_products. O Excel da lista e a Cotação do Celular saem da lista que o servidor manda (a
  tela: apps/web/tests/importacao-m519.cjs).
Só dados FALSOS; nenhuma rede.
"""

from __future__ import annotations

import asyncio
from datetime import date
from types import SimpleNamespace

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    CentroCusto,
    ImportLote,
    ImportLoteItem,
    ImportProduct,
    ProdutoRegra,
    Segment,
)
from app.services import importacao_estoque as est
from app.services import produto_compras_vendas as pcv
from tests.test_importacao_estoque_m270 import (  # noqa: F401 — a cena é fixture
    API,
    _cadastro_do_erp_fora,  # M-615: sem ERP nos testes (fixture automática)
    _condicao,
    _contar,
    _gravadas,
    _linha,
    _listar,
    _logar,
    _produto,
    cena,
)

REGRAS = "/api/produto-regras"
DICA = "Compras desligado; fica até o lote fechar"


def _compras(base: str, ligado: bool = True, **outros) -> ProdutoRegra:
    return ProdutoRegra(sku_base=base, compras=ligado, **outros)


async def _total(db: AsyncSession) -> int:
    await db.commit()
    return (await db.execute(select(func.count()).select_from(ImportProduct))).scalar_one()


async def _a_vista(client: AsyncClient) -> dict[str, dict[str, dict]]:
    """As três abas e a contagem; a contagem é sempre o tamanho de cada lista."""
    abas = {cat: await _listar(client, cat) for cat in ("celular", "eletro", "mala")}
    assert await _contar(client) == {cat: len(linhas) for cat, linhas in abas.items()}
    return abas


async def _interruptor(client: AsyncClient, sku: str, ligado: bool) -> None:
    """O Compras pelo Produtos 2 (PUT da M-518, só administrador)."""
    r = await client.put(f"{REGRAS}/{sku}", json={"compras": ligado})
    assert r.status_code == 200, r.text
    assert r.json()["compras"] is ligado


# ─── Simples do Celular: aparece, some e volta igual ─────────────────────────


async def test_simples_do_celular_com_compras_aparece_some_e_volta_igual(client, cena):
    db = cena.db
    lote = ImportLote(nome="AG299", categoria="celular", abertura=date(2026, 11, 1))
    no_lote = ImportProduct(categoria="celular", sku="dg053.ci", modelo_bling="A17")
    db.add_all([lote, no_lote])
    await db.flush()
    db.add_all(
        [
            ImportLoteItem(lote_id=lote.id, product_id=no_lote.id, quantidade=93),
            _produto(cena, "dg053.ci", categoria=111),
            _compras("dg053"),
            # Fora dos lotes abertos: duas tags do mesmo número, uma linha só (a que não é .sp).
            _produto(cena, "dg060.sp", "Uranyx 60 - Preto", categoria=111),
            _produto(cena, "dg060.ci", "Uranyx 60 - Preto", categoria=111),
            _compras("dg060"),
            # Mesmo centro, Compras desligado (sem registro e gravado Não): não nasce.
            _produto(cena, "dg061.ci", categoria=111),
            _condicao(cena, "dg061"),  # "Novo" não basta mais
            _produto(cena, "dg062.ci", categoria=111),
            _compras("dg062", ligado=False),
        ]
    )
    await db.commit()
    _logar(client, cena.dono)

    abas = await _a_vista(client)
    assert set(abas["celular"]) == {"dg053.ci", "dg060.ci"}
    linha = abas["celular"]["dg060.ci"]
    assert linha["dica_compras"] is None and linha["codigo_estoque"] == "dg060.ci"
    r = await client.patch(
        f"{API}/products/{linha['id']}", json={"duimp": "26BR0000000001-1", "ncm": "8517.13.00"}
    )
    assert r.status_code == 200, r.text
    total = await _total(db)
    assert total == 2

    # Desligado pela outra tag do número (dg060.sp): some da lista e da contagem na hora.
    await _interruptor(client, "dg060.sp", False)
    abas = await _a_vista(client)
    assert set(abas["celular"]) == {"dg053.ci"}
    # Nada foi apagado: a linha continua gravada, com a DUIMP e o NCM.
    assert await _total(db) == total
    gravada = (await _gravadas(db))["celular:dg060.ci"]
    assert (str(gravada.id), gravada.duimp, gravada.ncm) == (
        linha["id"], "26BR0000000001-1", "8517.13.00",
    )

    # Religado: volta a MESMA linha, sem nascer outra.
    await _interruptor(client, "dg060.ci", True)
    abas = await _a_vista(client)
    assert set(abas["celular"]) == {"dg053.ci", "dg060.ci"}
    volta = abas["celular"]["dg060.ci"]
    assert (volta["id"], volta["duimp"], volta["ncm"], volta["dica_compras"]) == (
        linha["id"], "26BR0000000001-1", "8517.13.00", None,
    )
    assert await _total(db) == total


# ─── desligado com quantidade em lote aberto: fica com a dica ────────────────


async def test_desligado_com_quantidade_em_lote_aberto_fica_com_a_dica(client, cena):
    db = cena.db
    ag299 = ImportLote(nome="AG299", categoria="celular", abertura=date(2026, 11, 1))
    dg057 = ImportProduct(categoria="celular", sku="dg057.ci", modelo_bling="A57")
    dg053 = ImportProduct(categoria="celular", sku="dg053.ci", modelo_bling="A17")
    db.add_all([ag299, dg057, dg053])
    await db.flush()
    db.add_all(
        [
            ImportLoteItem(lote_id=ag299.id, product_id=dg057.id, quantidade=40),
            ImportLoteItem(lote_id=ag299.id, product_id=dg053.id, quantidade=93),
            _produto(cena, "dg057.ci", categoria=111),
            _produto(cena, "dg057.sp", categoria=111),
            _compras("dg057", ligado=False),
            _produto(cena, "dg053.ci", categoria=111),
            _compras("dg053"),
        ]
    )
    await db.commit()
    _logar(client, cena.dono)

    celular = (await _a_vista(client))["celular"]
    assert set(celular) == {"dg057.ci", "dg053.ci"}
    assert celular["dg057.ci"]["dica_compras"] == DICA
    assert celular["dg057.ci"]["lote_quantidades"] == {str(ag299.id): 40}
    assert celular["dg053.ci"]["dica_compras"] is None  # Compras ligado: sem a dica

    # O lote fecha: a linha desligada sai (a quantidade continua gravada).
    await db.execute(
        update(ImportLote).where(ImportLote.id == ag299.id).values(fechamento=date(2026, 12, 6))
    )
    await db.commit()
    est.limpar_cache()
    assert set((await _a_vista(client))["celular"]) == {"dg053.ci"}
    assert (await _total(db)) == 2
    item = (
        await db.execute(
            select(ImportLoteItem.quantidade).where(ImportLoteItem.product_id == dg057.id)
        )
    ).scalar_one()
    assert item == 40

    # Reaberto: volta, com a dica.
    await db.execute(update(ImportLote).where(ImportLote.id == ag299.id).values(fechamento=None))
    await db.commit()
    est.limpar_cache()
    assert (await _a_vista(client))["celular"]["dg057.ci"]["dica_compras"] == DICA

    # Compras ligado: fica sem a dica (e fica depois do lote fechar).
    await _interruptor(client, "dg057.sp", True)
    assert (await _a_vista(client))["celular"]["dg057.ci"]["dica_compras"] is None


# ─── Salvado com Compras = Sim ────────────────────────────────────────────────


async def test_salvado_com_compras_sim_aparece(client, auth_as, cena):
    """A Condição deixou de contar: Salvado com Compras = Sim nasce e a linha que já existia
    (antes escondida por ser Salvado) aparece; Novo sem Compras não nasce."""
    db = cena.db
    db.add_all(
        [
            ImportProduct(categoria="celular", sku="dg091.ci", modelo_bling="A91 salvado"),
            _produto(cena, "dg091.ci", categoria=111),
            _condicao(cena, "dg091", cena.salvado),
            _compras("dg091"),
            _produto(cena, "dg090.ci", "Uranyx 90 salvado", categoria=111),
            _condicao(cena, "dg090", cena.salvado),
            _compras("dg090"),
            _produto(cena, "dg092.ci", categoria=111),
            _condicao(cena, "dg092"),
        ]
    )
    await db.commit()
    auth_as(cena.leitor)

    celular = (await _a_vista(client))["celular"]
    assert set(celular) == {"dg090.ci", "dg091.ci"}
    assert set(await _gravadas(db)) == {"celular:dg090.ci", "celular:dg091.ci"}


# ─── kit nunca aparece ────────────────────────────────────────────────────────


async def test_kit_nunca_aparece_nem_nasce(client, auth_as, cena):
    """Kit pela regra da M-518 — código com "+", Composto (b113.16.20.24) ou número com um código
    Composto (b114.20.sp) — fica fora mesmo com o Compras gravado ligado (de antes, à mão). A
    linha de kit com quantidade em lote aberto segue a exceção do lote: fica com a dica até ele
    fechar."""
    db = cena.db
    lote = ImportLote(nome="MA12", categoria="mala", abertura=date(2026, 11, 1))
    kit_mais = ImportProduct(categoria="celular", sku="dg087.ci+a020.ci", modelo_bling="Kit")
    kit_mala = ImportProduct(categoria="mala", sku="b113.16.20.24", modelo_bling="Trio")
    kit_lote = ImportProduct(categoria="mala", sku="b115.16.20.24", modelo_bling="Trio 115")
    db.add_all([lote, kit_mais, kit_mala, kit_lote])
    await db.flush()
    db.add_all(
        [
            ImportLoteItem(lote_id=lote.id, product_id=kit_lote.id, quantidade=12),
            _produto(cena, "dg087.ci+a020.ci", categoria=111),
            _compras("dg087+a020"),
            _produto(cena, "b113.16.20.24", formato="E"),
            _linha(cena, "b113.16.20.24", "Mala"),
            _compras("b113.16.20.24"),
            _produto(cena, "b115.16.20.24", formato="E"),
            _linha(cena, "b115", "Mala"),
            _compras("b115.16.20.24"),
            # O número b114.20 tem um código Simples e um Composto: é kit (M-518), não nasce.
            _produto(cena, "b114.20"),
            _produto(cena, "b114.20.sp", formato="E"),
            _linha(cena, "b114.20", "Mala"),
            _compras("b114.20"),
        ]
    )
    await db.commit()
    auth_as(cena.leitor)

    abas = await _a_vista(client)
    assert abas["celular"] == {}
    assert set(abas["mala"]) == {"b115.16.20.24"}
    assert abas["mala"]["b115.16.20.24"]["dica_compras"] == DICA
    assert set(await _gravadas(db)) == {
        "celular:dg087.ci+a020.ci", "mala:b113.16.20.24", "mala:b115.16.20.24",
    }

    # Lote fechado: o kit sai também.
    await db.execute(
        update(ImportLote).where(ImportLote.id == lote.id).values(fechamento=date(2026, 12, 6))
    )
    await db.commit()
    est.limpar_cache()
    assert (await _a_vista(client))["mala"] == {}
    assert await _total(db) == 3


# ─── Mala e Eletro iguais; Insumos sem aba ───────────────────────────────────


@pytest.mark.parametrize(
    ("categoria", "codigo", "outra_tag"),
    [("mala", "b113.20.ci", "b113.20.sp"), ("eletro", "uaf001m1.110", "uaf001m1.110")],
)
async def test_mala_e_eletro_iguais(client, cena, categoria, codigo, outra_tag):
    db = cena.db
    db.add_all(
        [
            # Mala pela linha da família (centro herdado); Eletro pelo centro escolhido.
            _produto(cena, "b113.20.ci", "Mala Listrada 20"),
            _produto(cena, "b113.20.sp", "Mala Listrada 20"),
            _linha(cena, "b113", "Mala"),
            _compras("b113.20"),
            _produto(cena, "uaf001m1.110", "Airfryer 110V"),
            _compras("uaf001m1.110", centro_custo_id=cena.centros["Eletro"].id),
            # Desligados nos dois: não nascem.
            _produto(cena, "b116.20"),
            _linha(cena, "b116.20", "Mala"),
            _produto(cena, "uaf002m1.220"),
            _compras("uaf002m1.220", ligado=False, centro_custo_id=cena.centros["Eletro"].id),
        ]
    )
    await db.commit()
    _logar(client, cena.dono)

    abas = await _a_vista(client)
    assert set(abas["mala"]) == {"b113.20.ci"} and set(abas["eletro"]) == {"uaf001m1.110"}
    assert abas["celular"] == {}
    linha = abas[categoria][codigo]
    total = await _total(db)

    await _interruptor(client, outra_tag, False)
    abas = await _a_vista(client)
    assert codigo not in abas[categoria]
    assert await _total(db) == total

    await _interruptor(client, codigo, True)
    volta = (await _a_vista(client))[categoria][codigo]
    assert (volta["id"], volta["dica_compras"]) == (linha["id"], None)
    assert await _total(db) == total


async def test_insumos_nao_tem_aba(client, auth_as, cena):
    """Simples de Insumos com Compras = Sim não nasce em nenhuma aba; a linha de Insumos que já
    existia numa aba sai (centro de outro departamento, como antes)."""
    db = cena.db
    raiz = Segment(name="Insumos", slug="insumos", sort_order=9)
    db.add(raiz)
    await db.flush()
    insumos = CentroCusto(nome="Insumos", segment_id=raiz.id, fixo=True)
    db.add(insumos)
    await db.flush()
    db.add_all(
        [
            _produto(cena, "z0218", "Caixa de papelão"),
            _compras("z0218", centro_custo_id=insumos.id),
            ImportProduct(categoria="mala", sku="z0300", modelo_bling="Fita"),
            _produto(cena, "z0300", "Fita adesiva"),
            _compras("z0300", centro_custo_id=insumos.id),
        ]
    )
    await db.commit()
    auth_as(cena.leitor)
    assert await _a_vista(client) == {"celular": {}, "eletro": {}, "mala": {}}
    assert set(await _gravadas(db)) == {"mala:z0300"}


# ─── desligado no meio de uma leitura ────────────────────────────────────────


async def test_desligado_no_meio_da_leitura_some_na_hora(client, cena, monkeypatch):
    """Revisão M-519: o PUT que desliga o Compras enquanto outra leitura da tela está no meio (a
    pergunta ao ERP sobre kits, depois de ler o Compras) não fica escondido pela leitura de antes:
    a leitura que terminar depois do PUT lê de novo (não nasce a linha do número desligado) e a
    próxima abertura da tela não traz o número (nada fica guardado com o Compras de antes)."""
    db = cena.db
    db.add_all(
        [
            _produto(cena, "dg053.ci", categoria=111),
            _compras("dg053"),
            _produto(cena, "dg060.ci", "Uranyx 60 - Preto", categoria=111),
            _compras("dg060"),
        ]
    )
    await db.commit()
    _logar(client, cena.dono)

    parada = asyncio.Event()
    segue = asyncio.Event()
    paradas = 0

    async def kits_parado(session, bases, **kw):
        nonlocal paradas
        if paradas == 0:  # só a 1ª leitura para (a releitura passa direto)
            paradas += 1
            parada.set()
            await segue.wait()
        return await pcv.kits(session, bases, **kw)

    # Só a pergunta da leitura da tela (`_montar_vista`, depois de ler o Compras) para; a da
    # `produto_regras.lista` e a do PUT usam o módulo de verdade.
    monkeypatch.setattr(est, "pcv", SimpleNamespace(kits=kits_parado))
    leitura = asyncio.create_task(client.get(f"{API}/products", params={"categoria": "celular"}))
    await asyncio.wait_for(parada.wait(), timeout=30)
    await _interruptor(client, "dg060.ci", False)  # grava e limpa o guardado
    segue.set()
    r = await asyncio.wait_for(leitura, timeout=60)
    assert r.status_code == 200, r.text
    assert {p["sku"] for p in r.json()} == {"dg053.ci"}
    # A linha do número desligado não nasceu; a próxima abertura também não o traz.
    assert set(await _gravadas(db)) == {"celular:dg053.ci"}
    assert set((await _a_vista(client))["celular"]) == {"dg053.ci"}


async def test_limpeza_no_meio_da_releitura_nao_guarda(db, monkeypatch):
    """Revisão M-519: limpou de novo no meio da releitura (outro PUT do Compras) — a leitura sai
    para quem pediu, mas não fica guardada; sem limpeza no meio, fica."""
    vezes = 0

    async def montar(session, *, limpa: bool):
        nonlocal vezes
        vezes += 1
        if limpa:
            est.limpar_cache()  # o PUT do Compras gravou no meio desta leitura
        return est.VistaEstoque(
            tags=[], bases={}, existentes=frozenset(), fabricantes={}, lida=True
        )

    monkeypatch.setattr(est, "_montar_vista", lambda s: montar(s, limpa=True))
    assert await est.vista_do_estoque(db) is not None
    assert vezes == 2  # leu de novo uma vez só
    assert est._CACHE == {}

    vezes = 0
    monkeypatch.setattr(est, "_montar_vista", lambda s: montar(s, limpa=False))
    vista = await est.vista_do_estoque(db)
    assert vezes == 1
    assert await est.vista_do_estoque(db) is vista  # guardada
    assert vezes == 1


# ─── a regra pura ─────────────────────────────────────────────────────────────


def test_dica_so_na_linha_que_fica_pelo_lote():
    vista = est.VistaEstoque(
        tags=[".ci", ".sp"],
        bases={},
        existentes=frozenset(),
        fabricantes={},
        lida=True,
        compras=frozenset({"dg053"}),
    )
    assert est.dica_da_linha(vista, "dg057.ci", True) == est.DICA_COMPRAS_DESLIGADO == DICA
    assert est.dica_da_linha(vista, "dg057.ci", False) is None  # sem lote aberto: sai
    assert est.dica_da_linha(vista, "DG053.SP", True) is None  # ligado (pelo número)
    assert est.dica_da_linha(None, "dg057.ci", True) is None  # leitura falhou: fica, sem dica
    assert not est.fica_na_resposta(vista, "celular", "dg057.ci", False)
    assert est.fica_na_resposta(vista, "celular", "dg057.ci", True)
    assert est.fica_na_resposta(None, "celular", "dg057.ci", False)
