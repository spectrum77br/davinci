# ruff: noqa: F811, S608 — a cena (fixture) vem de tests/test_importacao_estoque_m270.py
"""M-521 (07/12/2026): Compras refeita pela regra nova e os itens dos lotes abertos recolocados.

scripts/compras_refazer_m521.py apaga as linhas de import_products das 3 abas (os itens de todos os
lotes saem junto, ON DELETE CASCADE), recria pela regra da M-519 com a função da tela
(importacao_estoque.sincronizar_na_transacao) na mesma transação e recoloca os itens dos lotes
abertos pelo número do produto, com o mesmo id e todos os campos. Os testes:
- a simulação não muda nada (e mostra o que o --gravar faria);
- gravar: as linhas saem e voltam só pela regra (Simples ativo com Compras = Sim, do centro do
  departamento), os itens dos lotes abertos voltam iguais (mesmo id, quantidade, USD, pago,
  destino, bling_stock_*), o lote fechado fica sem itens, nenhum lote muda, as contas da tela
  (previsto, realizado, saldo) ficam iguais, cópias e marca gravadas, Histórico como sistema, e a
  tela Compras mostra exatamente as linhas novas;
- rodar 2 vezes não grava 2 vezes;
- desfazer volta tudo igual (mesmos ids, itens de todos os lotes, inclusive o fechado);
- código de lote aberto sem linha nova (Compras = Não) ou com OUTRO código pela regra: o --gravar
  para sem mudar nada; a chave "Só o produto" da DUIMP desligada também;
- desfazer para se um item foi mexido depois da carga;
- as diferenças contra a lista do pedido.
Só dados FALSOS; nenhuma rede (o ERP dos kits "não responde").
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as _db
from app.config import get_settings
from app.historico.contexto import MARCAR_TRANSACAO
from app.models import (
    HistoricoEvento,
    ImportCotacaoParams,
    ImportLote,
    ImportLoteItem,
    ImportProduct,
    ProdutoRegra,
    ProdutoRegraCarga,
)
from app.services import importacao_estoque as est
from app.services import produto_compras_vendas as pcv
from scripts import compras_refazer_m521 as carga
from tests.conftest import TEST_SCHEMA
from tests.test_importacao_estoque_m270 import (  # noqa: F401 — a cena é fixture
    _cadastro_do_erp_fora,  # M-615: sem ERP nos testes (fixture automática)
    _contar,
    _linha,
    _listar,
    _produto,
    cena,
)

pytestmark = pytest.mark.asyncio

DIA = date(2026, 12, 7)
SUFIXO = "20261207"
EMPURRADO = datetime(2026, 11, 20, 14, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _sem_erp_e_com_a_chave(monkeypatch: pytest.MonkeyPatch) -> None:
    """O ERP dos kits não responde (vale o kit do cadastro daqui, como a tela) e a "Só o produto"
    da DUIMP (M-516) ligada, como na produção."""

    async def sem_resposta(_timeout: float):
        return None

    monkeypatch.setattr(pcv, "tipos_do_erp", sem_resposta)
    monkeypatch.setitem(pcv._cache_leitura, "produtos", None)
    monkeypatch.setattr(get_settings(), "nf_duimp_so_produto", True)
    est.limpar_cache()


async def _copias(db: AsyncSession) -> list[str]:
    await db.commit()
    return sorted(
        (
            await db.execute(
                text(
                    "SELECT table_name FROM information_schema.tables WHERE table_schema = :s"
                    " AND table_name LIKE 'import_%backup_m521%'"
                ),
                {"s": TEST_SCHEMA},
            )
        ).scalars()
    )


@pytest_asyncio.fixture
async def compras(cena, db: AsyncSession):
    """O Estoque, as regras (Compras), as linhas de hoje da Compras e 3 lotes: AG299 (Celular,
    aberto), EL06 (Eletro, aberto) e AG100 (Celular, fechado, com a entrada de estoque feita)."""
    db.add_all(
        [
            # Celular (categoria 111 = Celular → centro Celular).
            _produto(cena, "dg053.ci", "Uranyx A17 - Laranja", custo=Decimal("630"), categoria=111),
            _produto(cena, "dg053.sp", "Uranyx A17 - Laranja", custo=Decimal("630"), categoria=111),
            _produto(cena, "dg057.ci", "Uranyx A17 - Branco", custo=Decimal("530"), categoria=111),
            _produto(cena, "dg060.ci", "Uranyx 60 - Preto", custo=Decimal("700"), categoria=111),
            _produto(cena, "dg099.ci", "Uranyx 99 - Preto", custo=Decimal("900"), categoria=111),
            _produto(
                cena, "dg087.ci", "Uranyx Hyper - Preto", custo=Decimal("1180"), categoria=111
            ),
            # Eletro e Mala: o centro herdado pela linha da Tabela de Preços.
            _produto(cena, "uaf001m1.110", "airfryer 110v", custo=Decimal("240")),
            _linha(cena, "uaf001m1", "Eletro"),
            _produto(cena, "b001.20", "Mala M2 - Preta", custo=Decimal("150")),
            _linha(cena, "b001", "Mala"),
            ProdutoRegra(sku_base="dg053", compras=True),
            ProdutoRegra(sku_base="dg057", compras=True),
            ProdutoRegra(sku_base="dg060", compras=True),
            ProdutoRegra(sku_base="dg099", compras=False),
            ProdutoRegra(sku_base="dg087", compras=True),
            ProdutoRegra(sku_base="uaf001m1.110", compras=True),
            ProdutoRegra(sku_base="b001.20", compras=True),
            ImportCotacaoParams(categoria="celular", adicional=Decimal("12.00")),
        ]
    )
    linhas = {
        "dg053.ci": ImportProduct(
            categoria="celular",
            sku="dg053.ci",
            modelo_bling="A17 antigo",
            custo_bling=Decimal("630"),
            duimp="26BR0000000001-1",
            ncm="8517.13.00",
            valor_usd=Decimal("91"),
            modelo_china="china 53",
        ),
        "dg057.ci": ImportProduct(categoria="celular", sku="dg057.ci", custo_bling=Decimal("530")),
        "dg099.ci": ImportProduct(categoria="celular", sku="dg099.ci", custo_bling=Decimal("900")),
        "uaf001m1.110": ImportProduct(
            categoria="eletro", sku="uaf001m1.110", custo_bling=Decimal("240")
        ),
        "b001.20": ImportProduct(categoria="mala", sku="b001.20", custo_bling=Decimal("150")),
        "b777": ImportProduct(categoria="mala", sku="b777", custo_bling=Decimal("10")),
    }
    db.add_all(linhas.values())
    ag299 = ImportLote(
        nome="AG299",
        categoria="celular",
        abertura=date(2026, 11, 26),
        taxa=Decimal("5.6"),
        frete_pct=Decimal("0.18"),
        adicional=Decimal("12"),
        transportadora="king",
        simulacao_pdf=b"%PDF-simulacao",
    )
    el06 = ImportLote(nome="EL06", categoria="eletro", abertura=date(2026, 8, 17))
    ag100 = ImportLote(
        nome="AG100",
        categoria="celular",
        abertura=date(2026, 10, 1),
        fechamento=date(2026, 11, 20),
        taxa=Decimal("5.5"),
        frete_pct=Decimal("0.16"),
    )
    db.add_all([ag299, el06, ag100])
    await db.flush()
    db.add_all(
        [
            ImportLoteItem(
                lote_id=ag299.id,
                product_id=linhas["dg053.ci"].id,
                quantidade=93,
                valor_usd=Decimal("90"),
            ),
            ImportLoteItem(
                lote_id=ag299.id,
                product_id=linhas["dg057.ci"].id,
                quantidade=40,
                valor_usd=Decimal("75"),
                pago=True,
                custo_manual=Decimal("444.44"),
                bling_stock_target_sku="dg057.ci",
            ),
            ImportLoteItem(lote_id=el06.id, product_id=linhas["uaf001m1.110"].id, quantidade=1535),
            ImportLoteItem(
                lote_id=ag100.id,
                product_id=linhas["dg053.ci"].id,
                quantidade=10,
                valor_usd=Decimal("88"),
                bling_stock_status="sent",
                bling_stock_pushed_at=EMPURRADO,
            ),
        ]
    )
    await db.commit()
    yield SimpleNamespace(cena=cena, db=db, linhas=linhas, ag299=ag299, el06=el06, ag100=ag100)
    await db.rollback()
    for nome in await _copias(db):
        await db.execute(text(f'DROP TABLE IF EXISTS "{TEST_SCHEMA}".{nome}'))
    await db.commit()


# --------------------------------------------------------------- leitura do estado


async def _estado(db: AsyncSession) -> dict:
    """Tudo o que a carga pode mexer: as linhas (inteiras), os itens (inteiros) e os lotes."""
    await db.commit()
    linhas = {
        r["id"]: dict(r)
        for r in (await db.execute(text("SELECT * FROM import_products"))).mappings()
    }
    itens = {
        r["id"]: dict(r)
        for r in (await db.execute(text("SELECT * FROM import_lote_items"))).mappings()
    }
    lotes = {
        r["id"]: dict(r) for r in (await db.execute(text("SELECT * FROM import_lotes"))).mappings()
    }
    return {"linhas": linhas, "itens": itens, "lotes": lotes}


async def _linhas_por_sku(db: AsyncSession) -> dict[str, ImportProduct]:
    await db.commit()
    return {
        f"{p.categoria}:{p.sku}": p
        for p in (
            await db.execute(select(ImportProduct).execution_options(populate_existing=True))
        ).scalars()
    }


async def _rodar(**kw) -> carga.Resultado:
    async with _db.SessionLocal() as s:
        return await carga.rodar(s, dia=DIA, **kw)


async def _desfazer(**kw) -> carga.Resultado:
    async with _db.SessionLocal() as s:
        return await carga.desfazer(s, **kw)


def _sem_produto(item: dict) -> dict:
    return {k: v for k, v in item.items() if k != "product_id"}


# --------------------------------------------------------------- a simulação


async def test_simula_nao_muda_nada_e_mostra_o_que_faria(compras, capsys):
    antes = await _estado(compras.db)

    res = await _rodar()

    assert res.gravado is False and res.paradas == []
    assert await _estado(compras.db) == antes
    assert await _copias(compras.db) == []
    # As linhas que a regra cria: só Simples ativo com Compras = Sim, do centro do departamento;
    # o .sp não (há o .ci), dg099 (Compras = Não) e b777 (fora do Estoque) não.
    assert sorted((n.categoria, n.sku) for n in res.novas) == [
        ("celular", "dg053.ci"),
        ("celular", "dg057.ci"),
        ("celular", "dg060.ci"),
        ("celular", "dg087.ci"),
        ("eletro", "uaf001m1.110"),
        ("mala", "b001.20"),
    ]
    assert sorted((it.lote, it.sku, it.quantidade) for it, _ in res.recolocados) == [
        ("AG299", "dg053.ci", 93),
        ("AG299", "dg057.ci", 40),
        ("EL06", "uaf001m1.110", 1535),
    ]
    assert res.antes.linhas == {"celular": 3, "eletro": 1, "mala": 2}
    assert res.depois.linhas == {"celular": 4, "eletro": 1, "mala": 1}
    assert (res.antes.itens, res.antes.itens_abertos, res.antes.itens_fechados) == (4, 3, 1)
    assert (res.depois.itens, res.depois.itens_abertos, res.depois.itens_fechados) == (3, 3, 0)
    assert res.contas_antes == res.contas_depois
    saida = capsys.readouterr().out
    assert "SIMULAÇÃO" in saida and "Nada impede o --gravar" in saida
    assert "AG299" in saida and "dg053.ci" in saida


# --------------------------------------------------------------- gravar


async def test_gravar_apaga_recria_pela_regra_e_recoloca_os_itens(compras, client, auth_as, capsys):
    db = compras.db
    antes = await _estado(db)
    itens_antes = antes["itens"]
    fechado = next(v for v in itens_antes.values() if v["lote_id"] == compras.ag100.id)

    res = await _rodar(gravar=True)

    assert res.gravado is True
    depois = await _estado(db)
    # Linhas: todas novas (nenhum id antigo), só as da regra.
    assert not set(depois["linhas"]) & set(antes["linhas"])
    linhas = await _linhas_por_sku(db)
    assert sorted(linhas) == [
        "celular:dg053.ci",
        "celular:dg057.ci",
        "celular:dg060.ci",
        "celular:dg087.ci",
        "eletro:uaf001m1.110",
        "mala:b001.20",
    ]
    nova = linhas["celular:dg053.ci"]
    # A linha nasce como a tela cria: nome e custo do Estoque; DUIMP, NCM, China e Cotação somem.
    assert (nova.modelo_bling, nova.custo_bling, nova.duimp, nova.ncm, nova.valor_usd) == (
        "Uranyx A17 - Laranja",
        Decimal("630.00"),
        None,
        None,
        None,
    )
    assert nova.modelo_china is None

    # Itens dos lotes abertos: o mesmo id e todos os campos; só o produto muda (mesmo código).
    abertos = {
        i: v for i, v in itens_antes.items() if v["lote_id"] in (compras.ag299.id, compras.el06.id)
    }
    assert set(depois["itens"]) == set(abertos)
    for item_id, velho in abertos.items():
        agora = depois["itens"][item_id]
        assert _sem_produto(agora) == _sem_produto(velho)
        sku_velho = antes["linhas"][velho["product_id"]]["sku"]
        assert depois["linhas"][agora["product_id"]]["sku"] == sku_velho
    dg057 = next(v for v in depois["itens"].values() if v["quantidade"] == 40)
    assert (dg057["pago"], dg057["custo_manual"], dg057["bling_stock_target_sku"]) == (
        True,
        Decimal("444.44"),
        "dg057.ci",
    )
    # O lote fechado fica sem itens; nenhum lote muda.
    assert fechado["id"] not in depois["itens"]
    assert depois["lotes"] == antes["lotes"]
    # As contas da tela (previsto, realizado, saldo) iguais.
    assert res.contas_antes == res.contas_depois
    realizado = res.contas_depois[compras.ag299.id].realizado
    assert (
        realizado
        == Decimal("90") * Decimal("5.6") * Decimal("1.18") * 93
        + 12 * 93
        + (Decimal("75") * Decimal("5.6") * Decimal("1.18") + 12) * 40
    )

    # Cópias completas, com o product_id_novo dos itens recolocados, e a marca.
    nomes = [f"{tab}_backup_m521_{SUFIXO}" for tab in carga.TABELAS]
    assert await _copias(db) == sorted(nomes)
    for chave, nome in zip(("linhas", "itens", "lotes"), nomes, strict=True):
        n = await db.scalar(text(f'SELECT count(*) FROM "{TEST_SCHEMA}".{nome}'))
        assert n == len(antes[chave])
    novos = dict(
        (
            await db.execute(
                text(
                    "SELECT id, product_id_novo"
                    f' FROM "{TEST_SCHEMA}".import_lote_items_backup_m521_{SUFIXO}'
                )
            )
        ).all()
    )
    assert novos[fechado["id"]] is None
    assert {i: novos[i] for i in abertos} == {i: depois["itens"][i]["product_id"] for i in abertos}
    marca = await db.scalar(
        select(ProdutoRegraCarga.copia).where(ProdutoRegraCarga.nome == carga.CARGA)
    )
    assert marca == f"import_products_backup_m521_{SUFIXO}"

    # Histórico como sistema: as linhas apagadas, as criadas pela tela e os itens recolocados.
    acoes = set(
        (
            await db.execute(
                select(HistoricoEvento.acao).where(HistoricoEvento.ator_nome == "Sistema")
            )
        ).scalars()
    )
    assert {carga.ACAO_APAGAR, carga.ACAO_ITENS, "criou 6 linhas de Compras pelo Estoque"} <= acoes

    # A tela Compras mostra exatamente as linhas novas (a regra da M-519) e não cria outra.
    auth_as(compras.cena.dono)
    est.limpar_cache()
    assert set(await _listar(client, "celular")) == {"dg053.ci", "dg057.ci", "dg060.ci", "dg087.ci"}
    assert set(await _listar(client, "eletro")) == {"uaf001m1.110"}
    assert set(await _listar(client, "mala")) == {"b001.20"}
    assert await _contar(client) == {"celular": 4, "eletro": 1, "mala": 1}
    assert set((await _estado(db))["linhas"]) == set(depois["linhas"])
    assert "Gravado:" in capsys.readouterr().out


async def test_rodar_duas_vezes_nao_grava_duas(compras):
    await _rodar(gravar=True)
    depois = await _estado(compras.db)

    sim = await _rodar()
    assert any("já está gravada" in p for p in sim.paradas)
    with pytest.raises(SystemExit, match="já está gravada"):
        await _rodar(gravar=True)

    assert await _estado(compras.db) == depois
    assert len(await _copias(compras.db)) == 3


# --------------------------------------------------------------- desfazer


async def test_desfazer_volta_tudo_igual_com_os_mesmos_ids(compras):
    db = compras.db
    antes = await _estado(db)
    await _rodar(gravar=True)
    gravado = await _estado(db)

    simulado = await _desfazer()
    assert simulado.gravado is False and simulado.paradas == []
    assert await _estado(db) == gravado

    res = await _desfazer(gravar=True)

    assert res.gravado is True
    voltou = await _estado(db)
    assert voltou["linhas"] == antes["linhas"]  # mesmos ids e todas as colunas
    assert voltou["itens"] == antes["itens"]  # inclusive o do lote fechado
    assert voltou["lotes"] == antes["lotes"]
    assert (
        await db.scalar(
            select(ProdutoRegraCarga.copia).where(ProdutoRegraCarga.nome == carga.CARGA)
        )
        is None
    )
    assert len(await _copias(db)) == 3  # as cópias ficam
    with pytest.raises(SystemExit, match="não está gravada"):
        await _desfazer(gravar=True)

    # Gravar de novo depois de desfazer: outra cópia (_2).
    await _rodar(gravar=True)
    assert f"import_products_backup_m521_{SUFIXO}_2" in await _copias(db)


async def test_desfazer_para_com_item_mexido_depois(compras):
    db = compras.db
    await _rodar(gravar=True)
    await db.execute(
        update(ImportLoteItem).where(ImportLoteItem.quantidade == 93).values(quantidade=95)
    )
    await db.commit()
    mexido = await _estado(db)

    simulado = await _desfazer()
    assert any("AG299 dg053.ci (mudado depois da carga)" in p for p in simulado.paradas)
    with pytest.raises(SystemExit, match="itens mexidos depois da carga"):
        await _desfazer(gravar=True)

    assert await _estado(db) == mexido


async def test_desfazer_para_com_lote_fechado_depois(compras):
    db = compras.db
    await _rodar(gravar=True)
    await db.execute(
        update(ImportLote)
        .where(ImportLote.id == compras.el06.id)
        .values(fechamento=date(2026, 12, 8))
    )
    await db.commit()

    with pytest.raises(SystemExit, match="EL06 \\(fechado/reaberto depois\\)"):
        await _desfazer(gravar=True)


async def test_desfazer_para_com_linha_mexida_por_pessoa_depois(compras):
    """A DUIMP digitada por uma pessoa numa linha nova depois da carga (Histórico): o desfazer
    apagaria — para e lista."""
    db = compras.db
    await _rodar(gravar=True)
    await db.execute(MARCAR_TRANSACAO, {"ator": str(compras.cena.dono.id), "req": str(uuid4())})
    await db.execute(
        update(ImportProduct)
        .where(ImportProduct.sku == "dg060.ci")
        .values(duimp="26BR0000000009-9")
    )
    await db.commit()
    mexido = await _estado(db)

    with pytest.raises(SystemExit, match="celular:dg060.ci"):
        await _desfazer(gravar=True)
    assert await _estado(db) == mexido


async def test_desfazer_para_com_pessoa_cuja_transacao_comecou_antes_da_marca(compras):
    """Revisão: o `criado_em` do Histórico é a hora em que a transação da pessoa COMEÇOU — a que
    esperou a trava da carga fica com hora de antes da marca. A linha de hoje tem id novo, então
    qualquer registro de pessoa nela é de depois da carga: o desfazer para do mesmo jeito (antes,
    o corte por hora deixava passar e a linha mexida/criada pela pessoa era apagada calada)."""
    db = compras.db
    await _rodar(gravar=True)
    await db.execute(MARCAR_TRANSACAO, {"ator": str(compras.cena.dono.id), "req": str(uuid4())})
    await db.execute(
        update(ImportProduct)
        .where(ImportProduct.sku == "dg060.ci")
        .values(duimp="26BR0000000009-9")
    )
    await db.commit()
    linha_id = await db.scalar(select(ImportProduct.id).where(ImportProduct.sku == "dg060.ci"))
    await db.execute(
        text(
            "UPDATE historico_alteracao SET criado_em = criado_em - interval '1 day'"
            " WHERE tabela = 'import_products' AND registro_id = :r"
        ),
        {"r": str(linha_id)},
    )
    await db.commit()
    mexido = await _estado(db)

    simulado = await _desfazer()
    assert any("celular:dg060.ci" in p for p in simulado.paradas)
    with pytest.raises(SystemExit, match="celular:dg060.ci"):
        await _desfazer(gravar=True)
    assert await _estado(db) == mexido


async def test_lotes_fechados_mostram_a_conta_que_muda(compras, capsys):
    """Revisão: o lote fechado fica sem itens (decisão do dono) e a conta da tela dele muda —
    previsto (sem o digitado, a soma dos itens) e realizado do Celular vão a 0; o lote em si não
    muda. A simulação mostra antes → depois, e o --gravar deixa exatamente o que ela mostrou."""
    sim = await _rodar()

    assert [lote.nome for lote in sim.fechados] == ["AG100"]
    antes = sim.contas_fechados_antes[compras.ag100.id]
    # 10 × 630 de previsto; realizado = 10 × (88 × 5,5 × 1,16 + 12 do Adicional da Cotação).
    assert (antes.previsto, antes.realizado, antes.saldo) == (
        Decimal("6300.00"),
        Decimal("5734.40"),
        Decimal("565.60"),
    )
    depois = sim.contas_fechados_depois[compras.ag100.id]
    assert (depois.previsto, depois.realizado, depois.saldo) == (0, 0, 0)
    saida = capsys.readouterr().out
    assert "Lotes FECHADOS" in saida and "AG100" in saida

    res = await _rodar(gravar=True)

    assert res.gravado is True
    assert res.contas_fechados_antes == sim.contas_fechados_antes
    assert res.contas_fechados_depois == sim.contas_fechados_depois
    assert "Lotes FECHADOS" in capsys.readouterr().out


async def test_codigo_com_espaco_e_maiuscula_e_as_duas_voltagens(compras):
    """Revisão: a linha antiga com espaço e maiúscula (" DG053.CI ") é o mesmo código da nova
    (dg053.ci, do Estoque) — a simulação diz que grava e o --gravar grava (antes parava com "item
    mudou", pela ordem da leitura). E o lote de Eletro com as duas voltagens (EL04–EL06): .110 e
    .220 são números diferentes, cada item volta para a linha dele."""
    db = compras.db
    db.add_all(
        [
            _produto(compras.cena, "uaf001m1.220", "airfryer 220v", custo=Decimal("240")),
            ProdutoRegra(sku_base="uaf001m1.220", compras=True),
        ]
    )
    velha_220 = ImportProduct(categoria="eletro", sku="uaf001m1.220", custo_bling=Decimal("240"))
    db.add(velha_220)
    await db.flush()
    db.add(ImportLoteItem(lote_id=compras.el06.id, product_id=velha_220.id, quantidade=510))
    await db.execute(
        update(ImportProduct)
        .where(ImportProduct.id == compras.linhas["dg053.ci"].id)
        .values(sku=" DG053.CI ")
    )
    await db.commit()
    antes = await _estado(db)

    sim = await _rodar()
    assert sim.paradas == [] and sim.sem_linha == [] and sim.outro_codigo == []

    res = await _rodar(gravar=True)

    assert res.gravado is True
    depois = await _estado(db)
    abertos = {
        i: v
        for i, v in antes["itens"].items()
        if v["lote_id"] in (compras.ag299.id, compras.el06.id)
    }
    assert set(depois["itens"]) == set(abertos)
    for item_id, velho in abertos.items():
        agora = depois["itens"][item_id]
        assert _sem_produto(agora) == _sem_produto(velho)
        sku_velho = antes["linhas"][velho["product_id"]]["sku"].strip().lower()
        assert depois["linhas"][agora["product_id"]]["sku"] == sku_velho
    el06 = sorted(
        (depois["linhas"][v["product_id"]]["sku"], v["quantidade"])
        for v in depois["itens"].values()
        if v["lote_id"] == compras.el06.id
    )
    assert el06 == [("uaf001m1.110", 1535), ("uaf001m1.220", 510)]
    assert res.contas_antes == res.contas_depois


# --------------------------------------------------------------- o --gravar para


async def test_codigo_de_lote_aberto_sem_linha_nova_para_sem_mudar_nada(compras, capsys):
    db = compras.db
    db.add(
        ImportLoteItem(
            lote_id=compras.ag299.id, product_id=compras.linhas["dg099.ci"].id, quantidade=5
        )
    )
    await db.commit()
    antes = await _estado(db)

    sim = await _rodar()
    assert [(it.sku, motivo) for it, motivo in sim.sem_linha] == [
        ("dg099.ci", "número dg099 com Compras = Não (ou sem registro) ou kit")
    ]
    assert "O --gravar PARA" in capsys.readouterr().out
    with pytest.raises(SystemExit, match="sem linha nova pela regra"):
        await _rodar(gravar=True)

    assert await _estado(db) == antes
    assert await _copias(db) == []
    assert (
        await db.scalar(
            select(ProdutoRegraCarga.copia).where(ProdutoRegraCarga.nome == carga.CARGA)
        )
        is None
    )


async def test_linha_nova_com_outro_codigo_para(compras):
    """dg087.pi no lote: o número dg087 ganha a linha dg087.ci (o .pi não existe mais): a entrada
    de estoque do fechamento iria para outro código — para."""
    db = compras.db
    velha = ImportProduct(categoria="celular", sku="dg087.pi", custo_bling=Decimal("1180"))
    db.add(velha)
    await db.flush()
    db.add(ImportLoteItem(lote_id=compras.ag299.id, product_id=velha.id, quantidade=40))
    await db.commit()
    antes = await _estado(db)

    sim = await _rodar()
    assert [(it.sku, n.sku) for it, n in sim.outro_codigo] == [("dg087.pi", "dg087.ci")]
    with pytest.raises(SystemExit, match="outro código"):
        await _rodar(gravar=True)
    assert await _estado(db) == antes


async def test_chave_so_produto_desligada_para(compras, monkeypatch):
    monkeypatch.setattr(get_settings(), "nf_duimp_so_produto", False)
    antes = await _estado(compras.db)

    with pytest.raises(SystemExit, match="Só o produto"):
        await _rodar(gravar=True)
    assert await _estado(compras.db) == antes


async def test_leitura_do_estoque_falhou_para(compras, monkeypatch):
    async def falha(_session):
        raise RuntimeError("caiu")

    monkeypatch.setattr(est, "_montar_vista", falha)
    antes = await _estado(compras.db)
    with pytest.raises(SystemExit, match="leitura do Estoque"):
        await _rodar(gravar=True)
    assert await _estado(compras.db) == antes


# --------------------------------------------------------------- a lista do pedido


_LOTE_IDS = {nome: uuid4() for nome in carga.PEDIDO}


def _item(lote: str, sku: str, qtd: int, usd: Decimal | None, **outros) -> carga.Item:
    return carga.Item(
        id=uuid4(),
        lote_id=_LOTE_IDS[lote],
        lote=lote,
        lote_categoria=outros.get("lote_categoria", "celular"),
        product_id=UUID(int=1),
        categoria=outros.get("categoria", "celular"),
        sku=sku,
        custo_bling=None,
        quantidade=qtd,
        valor_usd=usd,
        custo_manual=outros.get("custo_manual"),
        pago=outros.get("pago", False),
        destino=outros.get("destino"),
        bling_stock_status=None,
        bling_stock_pushed_at=None,
    )


async def test_a_lista_do_pedido_e_as_diferencas():
    assert sum(len(v) for v in carga.PEDIDO.values()) == 24
    assert sum(q for v in carga.PEDIDO.values() for _, q, _ in v) == 4514
    lotes = [
        carga.Lote(_LOTE_IDS[n], n, "celular", date(2026, 12, 1), *[None] * 6) for n in carga.PEDIDO
    ]
    itens = [
        _item(nome, sku, qtd, Decimal(usd).quantize(Decimal("0.01")) if usd else None)
        for nome, lista in carga.PEDIDO.items()
        for sku, qtd, usd in lista
    ]
    assert carga.diferencas_do_pedido(lotes, itens) == []

    mudados = [
        _item("AG001", "dg090.pi", 61, Decimal("297.00")) if it.sku == "dg090.pi" else it
        for it in itens
        if it.sku != "dg091.pi"
    ] + [_item("AG001", "dg092.pi", 5, Decimal("10"), pago=True)]
    ag400 = carga.Lote(uuid4(), "AG400", "celular", date(2026, 12, 6), *[None] * 6)
    difs = carga.diferencas_do_pedido([*lotes, ag400], mudados)
    assert "lote AG001: dg090.pi quantidade 60 no pedido, 61 no sistema" in difs
    assert "lote AG001: dg091.pi está no pedido e não no sistema" in difs
    assert "lote AG001: dg092.pi (5) está no sistema e não no pedido" in difs
    assert "lote AG400: aberto no sistema e não está no pedido" in difs
    assert "lote AG001: dg092.pi com frete pago (o pedido diz nenhum)" in difs
