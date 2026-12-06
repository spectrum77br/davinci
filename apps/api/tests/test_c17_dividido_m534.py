"""M-534 (06/12/2026): o Uranyx C17 dividido em 6.9 e 6.52 (roteiro
app/erp_local/c17_dividido_m534.py), a parte do DaVinci: as regras do produto por número.

- Lê (só SELECT) as regras, a Condição, o certificado da coluna SKU, o "sem certificado", a cópia
  do Bling dos códigos e os pedidos em aberto com código 6.52.
- --gravar: cada número 6.52 recebe a linha de produto_regras do 6.9 MENOS o EAN, a Condição e (no
  aparelho) o certificado ou o "sem certificado"; Histórico como "Sistema" por número; cópia em
  produto_regras_backup_m534_<dia>; marca `c17_m534`. Não grava duas vezes; para se o 6.52 já tem
  algo. O 6.9 não muda.
- --desfazer: apaga o que ainda está como a M-534 deixou; o mexido depois fica.
"""

# ruff: noqa: S608
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import delete, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.erp_local import c17_dividido_m534 as m
from app.models import (
    BlingOrder,
    FinanceiroSuprimentos,
    FinanceiroSuprimentoSku,
    HistoricoEvento,
    Product,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    ProdutoRegraCarga,
    ProdutoRegraCondicao,
    ProdutoSemCertificado,
)
from app.models.produto_cadastro import CHAVE_CONDICAO, CHAVE_COR
from tests.conftest import TEST_SCHEMA

pytestmark = pytest.mark.asyncio

DIA = date(2026, 12, 6)
EAN = "7894900011517"


async def _copias(db: AsyncSession) -> list[str]:
    await db.commit()
    return sorted(
        (
            await db.execute(
                text(
                    "SELECT table_name FROM information_schema.tables WHERE table_schema = :s"
                    " AND table_name LIKE 'produto_regras_backup_m534%'"
                ),
                {"s": TEST_SCHEMA},
            )
        ).scalars()
    )


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user):
    """dg106 (com EAN, Compras, NCM, Garantia, DUIMP, Cor e Condição Novo; certificado na coluna
    SKU), dg106+a003 (kit: Cor e Condição), dg107 ("sem certificado") e dg108 (certificado); o
    dg117.ci na cópia do Bling e o pedido 312635 em aberto com ele."""
    dono = await make_user()
    tipos = {
        c: ProdutoCadastroTipo(nome=n, chave=c)
        for c, n in ((CHAVE_COR, "Cor"), (CHAVE_CONDICAO, "Condição"))
    }
    db.add_all(tipos.values())
    await db.flush()
    azul = ProdutoCadastro(tipo_id=tipos[CHAVE_COR].id, nome="Azul")
    novo = ProdutoCadastro(tipo_id=tipos[CHAVE_CONDICAO].id, nome="Novo")
    db.add_all([azul, novo])
    await db.flush()
    cert = FinanceiroSuprimentos(
        produto="smartphone 4G", modelo="USM003", certificado="anatel", numero="07197-26-18234"
    )
    db.add(cert)
    await db.flush()
    db.add_all(FinanceiroSuprimentoSku(sku=s, suprimento_id=cert.id) for s in ("dg106", "dg108"))
    db.add(ProdutoSemCertificado(sku="dg107"))
    db.add_all(
        [
            ProdutoRegra(
                sku_base="dg106",
                ean=EAN,
                compras=True,
                ncm="85171300",
                garantia_meses=12,
                duimp_padrao="produto importado duimp 26BR0001329175-1",
                cor_id=azul.id,
            ),
            ProdutoRegra(sku_base="dg106+a003", cor_id=azul.id, garantia_meses=12),
            ProdutoRegra(sku_base="dg108", compras=True, garantia_meses=12),
        ]
    )
    db.add_all(
        ProdutoRegraCondicao(sku_base=b, condicao_id=novo.id) for b in ("dg106", "dg106+a003")
    )
    db.add(
        Product(
            user_id=dono.id,
            sku="dg117.ci",
            name='Uranyx C17 6.52" 16.128 - Prata',
            stock=199,
            reserved_stock=1,
            min_stock=0,
            bling_product_id=16745139906,
            situacao="A",
            formato="S",
        )
    )
    db.add(
        BlingOrder(
            numero="312635",
            situacao="6",
            itens=[{"codigo": "dg117.ci", "quantidade": 1}, {"codigo": "a003.ci"}],
        )
    )
    ids = SimpleNamespace(cert=cert.id, azul=azul.id, novo=novo.id)
    await db.commit()
    yield ids
    await db.rollback()
    for nome in await _copias(db):
        await db.execute(text(f'DROP TABLE IF EXISTS "{TEST_SCHEMA}".{nome}'))
    await db.execute(delete(FinanceiroSuprimentos).where(FinanceiroSuprimentos.id == ids.cert))
    await db.commit()


async def _regras(db: AsyncSession) -> dict[str, dict]:
    await db.commit()
    linhas = (
        await db.execute(
            text(f'SELECT sku_base, to_jsonb(r) AS j FROM "{TEST_SCHEMA}".produto_regras r')
        )
    ).all()
    return {b: m._json(j) for b, j in linhas}


async def _condicoes(db: AsyncSession) -> set[tuple]:
    await db.commit()
    return set(
        (await db.execute(select(ProdutoRegraCondicao.sku_base, ProdutoRegraCondicao.condicao_id)))
        .tuples()
        .all()
    )


async def _certs(db: AsyncSession) -> dict:
    await db.commit()
    skus = dict(
        (
            await db.execute(
                select(FinanceiroSuprimentoSku.sku, FinanceiroSuprimentoSku.suprimento_id)
            )
        )
        .tuples()
        .all()
    )
    sem = set((await db.execute(select(ProdutoSemCertificado.sku))).scalars())
    return {"skus": skus, "sem": sem}


async def _eventos(db: AsyncSession, acao: str) -> list[str]:
    await db.commit()
    return list(
        (
            await db.execute(
                select(HistoricoEvento.rota)
                .where(HistoricoEvento.acao == acao)
                .order_by(HistoricoEvento.rota)
            )
        ).scalars()
    )


async def test_le_o_que_o_davinci_tem(cena, db):
    dados = await m.ler_davinci(db)
    await db.rollback()
    assert set(dados["regras"]) == {"dg106", "dg106+a003", "dg108"}
    assert dados["regras"]["dg106"]["ean"] == EAN
    assert {(c["sku_base"], c["nome"]) for c in dados["condicoes"]} == {
        ("dg106", "Novo"),
        ("dg106+a003", "Novo"),
    }
    assert {c["sku"]: c["modelo"] for c in dados["certificados"]} == {
        "dg106": "USM003",
        "dg108": "USM003",
    }
    assert dados["sem_certificado"] == ["dg107"]
    assert [(p["sku"], p["bling_product_id"]) for p in dados["produtos"]] == [
        ("dg117.ci", "16745139906")
    ]
    assert [(p["numero"], p["sku"], p["quantidade"]) for p in dados["pedidos"]] == [
        ("312635", "dg117.ci", "1")
    ]
    assert dados["carga"] is None
    assert dados["nomes"][str(cena.azul)] == "Azul"


async def test_grava_copia_menos_o_ean_com_historico_e_nao_repete(cena, db):
    antes = await _regras(db)
    r = await m.gravar_davinci(db, dia=DIA)
    assert r == {
        "estado": "gravado",
        "copia": "produto_regras_backup_m534_20261206",
        "regras": 3,
        "condicoes": 2,
        "certificados": 2,
        "sem_certificado": 1,
    }
    regras = await _regras(db)
    # O 6.9 não muda.
    assert {b: regras[b] for b in antes} == antes
    for velho, novo in (("dg106", "dg118"), ("dg106+a003", "dg118+a003"), ("dg108", "dg117")):
        copiada = regras[novo]
        assert copiada["ean"] is None and copiada["atualizado_por"] is None
        sem = ("sku_base", "sku", "ean", "atualizado_por", "atualizado_em")
        assert {k: v for k, v in copiada.items() if k not in sem} == {
            k: v for k, v in antes[velho].items() if k not in sem
        }
    assert regras["dg118"]["ncm"] == "85171300" and regras["dg118"]["compras"] is True
    assert "dg116" not in regras  # o dg107 não tem regras: nada a copiar
    assert await _condicoes(db) == {
        ("dg106", cena.novo),
        ("dg106+a003", cena.novo),
        ("dg118", cena.novo),
        ("dg118+a003", cena.novo),
    }
    certs = await _certs(db)
    assert certs["skus"] == dict.fromkeys(("dg106", "dg108", "dg118", "dg117"), cena.cert)
    assert certs["sem"] == {"dg107", "dg116"}
    assert await _eventos(db, m.ACAO) == [
        "/api/produto-regras/dg116",
        "/api/produto-regras/dg117",
        "/api/produto-regras/dg118",
        "/api/produto-regras/dg118+a003",
    ]
    nomes = (await db.execute(select(HistoricoEvento.ator_nome).distinct())).scalars().all()
    assert nomes == ["Sistema"]
    assert await _copias(db) == ["produto_regras_backup_m534_20261206"]
    copia = (
        await db.execute(
            text(
                f'SELECT tabela, chave, origem FROM "{TEST_SCHEMA}"'
                ".produto_regras_backup_m534_20261206 ORDER BY 1, 2"
            )
        )
    ).all()
    assert [tuple(x) for x in copia] == [
        ("financeiro_suprimento_skus", "dg117", "dg108"),
        ("financeiro_suprimento_skus", "dg118", "dg106"),
        ("produto_regra_condicoes", f"dg118+a003|{cena.novo}", "dg106+a003"),
        ("produto_regra_condicoes", f"dg118|{cena.novo}", "dg106"),
        ("produto_regras", "dg117", "dg108"),
        ("produto_regras", "dg118", "dg106"),
        ("produto_regras", "dg118+a003", "dg106+a003"),
        ("produto_sem_certificado", "dg116", "dg107"),
    ]
    marca = (await db.get(ProdutoRegraCarga, m.CARGA)).copia
    assert marca == "produto_regras_backup_m534_20261206"
    # De novo: já gravado, nada muda.
    assert (await m.gravar_davinci(db, dia=DIA))["estado"] == "já gravado"
    assert await _regras(db) == regras
    assert m.planejar_davinci(await m.ler_davinci(db)).gravada == marca
    await db.rollback()


async def test_para_se_o_652_ja_tem_algo(cena, db):
    db.add(ProdutoRegra(sku_base="dg117+a020", garantia_meses=3))
    await db.commit()
    with pytest.raises(m.M534Error, match=r"dg117\+a020 já tem regras do produto"):
        await m.gravar_davinci(db, dia=DIA)
    assert await _copias(db) == []
    assert await db.get(ProdutoRegraCarga, m.CARGA) is None
    assert "dg118" not in await _regras(db)


async def test_desfazer_apaga_so_o_que_ainda_e_da_m534(cena, db):
    await m.gravar_davinci(db, dia=DIA)
    # Alguém muda a Garantia do dg118 depois: fica.
    await db.execute(
        update(ProdutoRegra).where(ProdutoRegra.sku_base == "dg118").values(garantia_meses=6)
    )
    await db.commit()
    plano = await m.planejar_desfazer_davinci(db)
    await db.rollback()
    assert plano["mexidas"] == [("produto_regras", "dg118", "mudada depois da M-534")]
    assert len(plano["voltam"]) == 7
    r = await m.desfazer_davinci(db)
    assert (r["estado"], r["voltaram"]) == ("desfeito", 7)
    regras = await _regras(db)
    assert set(regras) == {"dg106", "dg106+a003", "dg108", "dg118"}
    assert regras["dg118"]["garantia_meses"] == 6
    assert await _condicoes(db) == {("dg106", cena.novo), ("dg106+a003", cena.novo)}
    certs = await _certs(db)
    assert certs == {"skus": {"dg106": cena.cert, "dg108": cena.cert}, "sem": {"dg107"}}
    assert await db.get(ProdutoRegraCarga, m.CARGA) is None
    assert await _eventos(db, m.ACAO_DESFAZER) == [
        "/api/produto-regras/dg116",
        "/api/produto-regras/dg117",
        "/api/produto-regras/dg118",  # a Condição e o certificado; a regra mexida fica
        "/api/produto-regras/dg118+a003",
    ]
    marcas = (
        await db.execute(
            text(
                f'SELECT chave, desfeito_em IS NOT NULL, mexido FROM "{TEST_SCHEMA}"'
                ".produto_regras_backup_m534_20261206 WHERE tabela = 'produto_regras'"
                " ORDER BY chave"
            )
        )
    ).all()
    assert [tuple(x) for x in marcas] == [
        ("dg117", True, None),
        ("dg118", False, True),
        ("dg118+a003", True, None),
    ]
    assert (await m.desfazer_davinci(db))["estado"] == "nada a desfazer"
