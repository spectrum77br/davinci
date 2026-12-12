"""M-270 (02/12/2026): Importação (servidor) — os produtos vêm do Estoque.

- Item 1/3/6: a linha nasce sozinha ao ler a lista ou a contagem (numeração com simples ativo,
  Compras = Sim — M-519; antes, a Condição Novo — e centro do departamento — escolhido ou herdado
  pela linha da Tabela de Preços ou pela categoria); código: o que não é .sp (A–Z), por fim o
  .sp; sku, modelo_bling = nome e custo_bling = custo; sem linha na aba Kit; nada ao Bling; no
  Histórico como "Sistema"; os campos novos (codigo_estoque, nome_estoque, cor, china,
  produto_modelo, produto_modelo_fabricante, centro_custo).
- Item 4, parte a parte: sai só com certeza (existe sem simples ativo; centro preenchido e de
  outro; M-519: Compras desligado ou kit); fica em branco, não achado, excluído, Salvado (M-519),
  com quantidade em lote aberto; nada é apagado; volta quando o produto volta. A contagem conta as
  mesmas linhas.
- Item 5: troca de código (dg087.pi → dg087.ci; dg101.ra → dg101.pi), só se livre, nunca para o
  .sp, inativo conta como existir; id, quantidades, valores e destinos ficam; updated_at igual.
- Só importacao.view; duas leituras juntas; maiúscula e espaço; erro ao gravar e ao ler; DUIMP
  da nota igual; a linha da Tabela de Preços achada como o ERP acha.
- Item 8: saldo numa função só — vazio, 0, cheio e negativo; o Fechar grava a linha nova do Resumo
  com ele; a linha já gravada não muda.
M-519 (06/12/2026): a Condição "Novo" deixou de contar; no lugar dela, o interruptor Compras da
M-518 (`produto_regras.compras`, pelo número): os cenários daqui ligam o Compras onde antes
marcavam "Novo" (`_compras`) e a linha que fica na tela precisa dele ligado. As regras novas, uma a
uma: tests/test_importacao_compras_m519.py.
Só dados FALSOS; nenhuma rede.
"""

# ruff: noqa: S608
from __future__ import annotations

import asyncio
import json
import sqlite3
from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace
from uuid import UUID

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.testing import capture_logs

from app.config import get_settings
from app.erp_local import price_table
from app.historico import sistema as historico_sistema
from app.models import (
    CentroCusto,
    HistoricoAlteracao,
    HistoricoEvento,
    ImportKitBase,
    ImportLote,
    ImportLoteItem,
    ImportProduct,
    ImportResumo,
    PricingProduct,
    Product,
    ProductCategory,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    ProdutoRegraCondicao,
    Segment,
    UserRole,
)
from app.models.financeiro_contas import FinanceiroAgente
from app.models.produto_cadastro import CHAVE_CONDICAO, CHAVE_COR, CHAVE_TAG_ENVIO
from app.security.jwt import issue_session_token
from app.services import importacao_estoque as est
from app.services import nf_emissao_gerar as nf
from app.services import produto_regras as pregras
from app.services.import_product_bling_create import sync_import_product_to_bling
from app.services.importacao_lote_contas import saldo_do_lote
from tests.conftest import TEST_SCHEMA


@pytest.fixture(autouse=True)
def _duimp_com_a_importacao(monkeypatch: pytest.MonkeyPatch) -> None:
    """M-516 (06/12/2026): a "Só o produto" (NF_DUIMP_SO_PRODUTO) passou a nascer ligada. Este
    módulo foi escrito com a regra de antes (a DUIMP da Importação primeiro) e desliga a chave só
    nele (o teste que liga, liga por cima); o padrão novo e a volta estão em
    test_nf_duimp_so_produto_m406."""
    monkeypatch.setattr(get_settings(), "nf_duimp_so_produto", False)


@pytest.fixture(autouse=True)
def _cadastro_do_erp_fora(monkeypatch: pytest.MonkeyPatch) -> None:
    """M-615 (07/12/2026): a vista lê a situação também no cadastro do ERP (o CSV de produtos,
    pela rede interna). Aqui não há ERP: a leitura falha (None) e vale só a cópia `products`, como
    antes — o "só excluído: fica" continua valendo sem o cadastro confirmar. As regras da M-615:
    tests/test_compras_excluido_m615.py."""

    async def _fora() -> None:
        return None

    monkeypatch.setattr(est, "situacoes_do_erp", _fora)


API = "/api/importacao"
TAGS = (".cd", ".ci", ".pi", ".ra", ".sa", ".sp")
VIEW = {"importacao": {"view": True}}
EDIT = {"importacao": {"view": True, "edit": True}}
# Linha antiga (criada e mudada há meses): a troca de código não espera (revisão de 02/12/2026).
VELHA = {
    "created_at": datetime(2026, 6, 2, 11, 40, tzinfo=UTC),
    "updated_at": datetime(2026, 11, 16, 15, 30, tzinfo=UTC),
}


# ─── cena ──────────────────────────────────────────────────────────────────


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user):
    """Tags de envio, Condição (Novo, Salvado), Cor (Preto), as três raízes com uma categoria de
    venda cada, os três centros de custo e duas categorias do ERP (Celular, Acessórios)."""
    dono = await make_user(role=UserRole.ADMIN)
    leitor = await make_user(permissions=VIEW)
    editor = await make_user(permissions=EDIT)
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    cond = ProdutoCadastroTipo(nome="Condição", chave=CHAVE_CONDICAO)
    cor = ProdutoCadastroTipo(nome="Cor", chave=CHAVE_COR)
    db.add_all([tag, cond, cor])
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tag.id, nome=t) for t in TAGS)
    novo = ProdutoCadastro(tipo_id=cond.id, nome="Novo")
    salvado = ProdutoCadastro(tipo_id=cond.id, nome="Salvado")
    preto = ProdutoCadastro(tipo_id=cor.id, nome="Preto")
    db.add_all([novo, salvado, preto])
    raizes = {
        n: Segment(name=n, slug=n.lower(), sort_order=i)
        for i, n in enumerate(("Celular", "Eletro", "Mala"))
    }
    db.add_all(raizes.values())
    await db.flush()
    folhas = {
        n: Segment(name=f"Regular {n}", slug=f"regular-{n.lower()}", parent_id=r.id)
        for n, r in raizes.items()
    }
    db.add_all(folhas.values())
    centros = {n: CentroCusto(nome=n, segment_id=r.id, fixo=True) for n, r in raizes.items()}
    db.add_all(centros.values())
    db.add_all(
        [
            ProductCategory(bling_category_id=111, name="Celular"),
            ProductCategory(bling_category_id=333, name="Acessórios"),
        ]
    )
    await db.commit()
    # A margem herdada (produto_regras.margens_herdadas) lê esta tabela; vazia, vale o padrão.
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
        db=db,
        dono=dono,
        leitor=leitor,
        editor=editor,
        novo=novo,
        salvado=salvado,
        preto=preto,
        folhas=folhas,
        centros=centros,
    )
    await db.execute(text(f'DELETE FROM "{TEST_SCHEMA}".pricing_product_variant'))
    await db.commit()


def _produto(cena, sku: str, nome: str | None = None, *, situacao="A", formato="S", custo=None,
             categoria: int | None = None, bling_id: int | None = None) -> Product:
    return Product(
        user_id=cena.dono.id,
        sku=sku,
        name=nome or f"Produto {sku}",
        situacao=situacao,
        formato=formato,
        bling_cost_price=custo,
        category=str(categoria) if categoria else None,
        bling_product_id=bling_id,
    )


def _linha(cena, codigos: str, departamento: str) -> PricingProduct:
    """Uma linha da Tabela de Preços na categoria de venda do departamento (o centro herdado)."""
    return PricingProduct(
        user_id=cena.dono.id,
        sku=codigos,
        name=f"Linha {codigos}",
        segment_id=cena.folhas[departamento].id,
    )


def _condicao(cena, base: str, condicao=None) -> ProdutoRegraCondicao:
    return ProdutoRegraCondicao(sku_base=base, condicao_id=(condicao or cena.novo).id)


def _compras(base: str, **outros) -> ProdutoRegra:
    """M-519: o interruptor Compras ligado no número (o que a linha precisa para nascer e ficar)."""
    return ProdutoRegra(sku_base=base, compras=True, **outros)


async def _listar(client: AsyncClient, categoria: str) -> dict[str, dict]:
    r = await client.get(f"{API}/products", params={"categoria": categoria})
    assert r.status_code == 200, r.text
    return {p["sku"]: p for p in r.json()}


async def _contar(client: AsyncClient) -> dict[str, int]:
    r = await client.get(f"{API}/categoria-counts")
    assert r.status_code == 200, r.text
    return r.json()


async def _gravadas(db: AsyncSession) -> dict[str, ImportProduct]:
    await db.commit()  # transação nova: vê o que as rotas gravaram
    linhas = (
        await db.execute(select(ImportProduct).execution_options(populate_existing=True))
    ).scalars().all()
    return {f"{p.categoria}:{p.sku}": p for p in linhas}


# ─── itens 1, 3 e 6: a linha nasce sozinha ─────────────────────────────────


async def test_linha_nasce_sozinha_com_os_campos_do_estoque(client, auth_as, cena):
    db = cena.db
    db.add_all(
        [
            # Celular pela linha da Tabela de Preços (herdado): dg087.ci vence o .sp.
            _produto(cena, "dg087.sp", "Uranyx 87 - Preto", custo=Decimal("101.5")),
            _produto(cena, "dg087.ci", "Uranyx 87 - Preto", custo=Decimal("100.257")),
            _linha(cena, "dg086,dg087", "Celular"),
            _condicao(cena, "dg087"),
            _compras("dg087", cor_id=cena.preto.id, produto_modelo_fabricante="UX-87"),
            # Celular pela categoria do ERP; só o .sp existe: por fim, o .sp.
            _produto(cena, "x100.sp", "Fone X100", categoria=111, custo=Decimal("12")),
            _compras("x100"),
            # Mala pela linha do tamanho; com dados da China herdados da família b025.
            _produto(cena, "b025.12", "Mala Lisa M2 tamanho 12 - Azul", custo=Decimal("80")),
            _produto(cena, "b025.12.sp", "Mala Lisa M2 tamanho 12 - Azul"),
            _linha(cena, "b025.12", "Mala"),
            _compras("b025.12"),
            # Não está no Estoque, com o Compras ligado no número: fica (item 4).
            ImportProduct(
                categoria="mala", sku="b025.20", modelo_bling="M2 lisa 20",
                fornecedor="dtluggage", modelo_china="DTLG025", cor_china="DT01",
            ),
            _compras("b025.20"),
            # Eletro pelo centro ESCOLHIDO no produto (sem linha nem categoria).
            _produto(cena, "uaf002m1.110", "Airfryer 2 110V", custo=Decimal("250")),
            _compras("uaf002m1.110", centro_custo_id=cena.centros["Eletro"].id),
            # Escolhido Mala vence o herdado Celular (categoria): nasce na Mala, não no Celular.
            _produto(cena, "a077.ci", "Capa a077", categoria=111),
            _compras("a077", centro_custo_id=cena.centros["Mala"].id),
            # Não nascem: Compras desligado (sem registro; M-519: "Novo" não basta mais), inativo,
            # kit (+), formato E, excluído e centro em branco.
            _produto(cena, "dg091.ci", categoria=111),
            _produto(cena, "dg090.ci", categoria=111),
            _condicao(cena, "dg090"),
            _produto(cena, "dg095.ci", categoria=111, situacao="I"),
            _compras("dg095"),
            _produto(cena, "dg087.ci+a020.ci", categoria=111),
            _compras("dg087+a020"),
            _produto(cena, "b047", "Kit 6 Malas", formato="E"),
            _linha(cena, "b047", "Mala"),
            _compras("b047"),
            _produto(cena, "dg096.ci", categoria=111, situacao="E"),
            _compras("dg096"),
            _produto(cena, "dg097.ci", categoria=333),  # Acessórios: sem centro
            _compras("dg097"),
        ]
    )
    await db.commit()
    auth_as(cena.leitor)  # só importacao.view

    contagem = await _contar(client)
    assert contagem == {"mala": 3, "eletro": 1, "celular": 2}
    celular = await _listar(client, "celular")
    mala = await _listar(client, "mala")
    eletro = await _listar(client, "eletro")
    assert set(celular) == {"dg087.ci", "x100.sp"}
    assert set(mala) == {"b025.12", "b025.20", "a077.ci"}
    assert set(eletro) == {"uaf002m1.110"}
    assert {k: len(v) for k, v in (("mala", mala), ("eletro", eletro), ("celular", celular))} == (
        contagem
    )

    gravadas = await _gravadas(db)
    nova = gravadas["celular:dg087.ci"]
    assert (nova.modelo_bling, nova.custo_bling) == ("Uranyx 87 - Preto", Decimal("100.26"))
    assert nova.frete_type == "regular" and nova.bling_sync_status is None
    assert nova.duimp is None and nova.cor is None
    assert gravadas["celular:x100.sp"].custo_bling == Decimal("12.00")
    # Sem linha na aba Kit (nem no celular "- Preto") e nada ao Bling.
    assert (await db.execute(select(func.count()).select_from(ImportKitBase))).scalar_one() == 0

    a = celular["dg087.ci"]
    assert a["codigo_estoque"] == "dg087.ci"
    assert a["nome_estoque"] == "Uranyx 87 - Preto"
    assert a["cor"] == "Preto"
    assert a["centro_custo"] == "Celular"
    assert a["produto_modelo"] is None
    assert a["produto_modelo_fabricante"] == "UX-87"
    assert a["china"] is None
    b = mala["b025.12"]
    assert b["china"] == {"modelo": "DTLG025", "cor": "DT01", "fornecedor": "DT Luggage"}
    # M-514: sem o da M-250, vazio ("—" na tela) — o modelo da China não entra mais no lugar.
    assert b["produto_modelo_fabricante"] is None
    assert b["centro_custo"] == "Mala" and b["cor"] is None
    # A linha que não está no Estoque: o código e o nome dela; o modelo_china dela também não.
    sem = mala["b025.20"]
    assert (sem["codigo_estoque"], sem["nome_estoque"]) == ("b025.20", "M2 lisa 20")
    assert sem["produto_modelo_fabricante"] is None and sem["centro_custo"] is None
    assert eletro["uaf002m1.110"]["centro_custo"] == "Eletro"
    assert mala["a077.ci"]["centro_custo"] == "Mala"

    # No Histórico como "Sistema" (sem pessoa), com as linhas criadas.
    eventos = (await db.execute(select(HistoricoEvento))).scalars().all()
    assert len(eventos) == 1
    ev = eventos[0]
    # M-517 (05/12/2026): a tela Importação virou "Compras".
    assert (ev.ator_id, ev.ator_nome, ev.via, ev.tela) == (None, "Sistema", "sistema", "Compras")
    assert ev.acao == "criou 5 linhas de Compras pelo Estoque" and ev.n_alteracoes == 5
    alteracoes = (
        await db.execute(select(HistoricoAlteracao).where(HistoricoAlteracao.req_id == ev.req_id))
    ).scalars().all()
    assert {(x.tabela, x.operacao) for x in alteracoes} == {("import_products", "I")}
    assert {x.ator_id for x in alteracoes} == {historico_sistema.ATOR_SISTEMA}

    # Ler de novo não cria nada (nem outro evento).
    est.limpar_cache()
    assert await _contar(client) == contagem
    assert len(await _gravadas(db)) == 6
    assert (await db.execute(select(func.count()).select_from(HistoricoEvento))).scalar_one() == 1


async def test_a_lista_cria_so_no_departamento_dela(client, auth_as, cena):
    db = cena.db
    db.add_all(
        [
            _produto(cena, "dg087.ci", categoria=111),
            _compras("dg087"),
            _produto(cena, "b025.12"),
            _linha(cena, "b025.12", "Mala"),
            _compras("b025.12"),
        ]
    )
    await db.commit()
    auth_as(cena.leitor)
    assert set(await _listar(client, "celular")) == {"dg087.ci"}
    assert set(await _gravadas(db)) == {"celular:dg087.ci"}
    assert set(await _listar(client, "mala")) == {"b025.12"}
    assert set(await _gravadas(db)) == {"celular:dg087.ci", "mala:b025.12"}


# ─── item 4: só sai com certeza ────────────────────────────────────────────


async def test_linha_gravada_so_sai_com_certeza(client, auth_as, cena):
    db = cena.db
    aberto = ImportLote(nome="AG299", categoria="celular", abertura=date(2026, 11, 1))
    fechado = ImportLote(
        nome="AG200", categoria="celular", abertura=date(2026, 6, 1),
        fechamento=date(2026, 7, 1),
    )
    linhas = {
        sku: ImportProduct(categoria=cat, sku=sku, modelo_bling=f"Modelo {sku}")
        # Todos com o Compras ligado (M-519): aqui só as outras regras do item 4.
        for cat, sku in (
            ("celular", "dg092.ci"),  # só inativo no Estoque: sai
            ("celular", "dg093.ci"),  # só inativo, mas com quantidade em lote aberto: fica
            ("celular", "dg094.ci"),  # só inativo, quantidade só em lote fechado: sai
            ("celular", "dg099.ci"),  # só composição (formato E): sai
            ("celular", "dg090.ci"),  # condição Salvado: M-519, a Condição não conta: fica
            ("celular", "dg098.ci"),  # centro escolhido Mala: sai do Celular
            ("celular", "dg091.ci"),  # condição em branco: fica
            ("celular", "dg097.ci"),  # Novo, centro em branco: fica
            ("celular", "zz999.cd"),  # não está no Estoque: fica
            # Só excluído na cópia, sem o cadastro do ERP confirmar (= não existe): fica. Com o
            # "deleted" no cadastro, sai (M-615, test_compras_excluido_m615).
            ("mala", "b777.20"),
        )
    }
    db.add_all([aberto, fechado, *linhas.values()])
    await db.flush()
    db.add_all(
        [
            ImportLoteItem(lote_id=aberto.id, product_id=linhas["dg093.ci"].id, quantidade=5),
            ImportLoteItem(lote_id=fechado.id, product_id=linhas["dg094.ci"].id, quantidade=5),
            *(_compras(b) for b in ("dg092", "dg093", "dg094", "dg090", "dg091", "dg097")),
            *(_compras(b) for b in ("zz999", "b777.20")),
            _produto(cena, "dg092.ci", categoria=111, situacao="I"),
            _condicao(cena, "dg092"),
            _produto(cena, "dg093.ci", categoria=111, situacao="I"),
            _produto(cena, "dg094.ci", categoria=111, situacao="I"),
            _produto(cena, "dg099.ci", categoria=111, formato="E"),
            _compras("dg099"),  # gravado ligado, mas é kit (Composto): a regra da M-518 tira
            _produto(cena, "dg090.ci", categoria=111),
            _condicao(cena, "dg090", cena.salvado),
            _produto(cena, "dg098.ci", categoria=111),
            _condicao(cena, "dg098"),
            _compras("dg098", centro_custo_id=cena.centros["Mala"].id),
            _produto(cena, "dg091.ci", categoria=111),
            _produto(cena, "dg097.ci", categoria=333),
            _condicao(cena, "dg097"),
            _produto(cena, "b777.20", situacao="E"),
        ]
    )
    await db.commit()
    auth_as(cena.leitor)

    celular = await _listar(client, "celular")
    assert set(celular) == {"dg093.ci", "dg090.ci", "dg091.ci", "dg097.ci", "zz999.cd"}
    assert set(await _listar(client, "mala")) == {"b777.20", "dg098.ci"}  # dg098 nasce na Mala
    assert await _contar(client) == {"mala": 2, "eletro": 0, "celular": 5}
    # Nada foi apagado: as linhas e as quantidades continuam gravadas.
    gravadas = await _gravadas(db)
    assert {k for k in gravadas if k.startswith("celular:")} == {
        f"celular:{s}" for s in linhas if s != "b777.20"
    }
    assert (await db.execute(select(func.count()).select_from(ImportLoteItem))).scalar_one() == 2
    nao_achada = celular["zz999.cd"]
    assert (nao_achada["codigo_estoque"], nao_achada["nome_estoque"]) == (
        "zz999.cd",
        "Modelo zz999.cd",
    )
    assert nao_achada["cor"] is None and nao_achada["centro_custo"] is None

    # Volta quando o produto volta (ativo, Compras ligado, Celular) — sem nascer outra.
    produto = (
        await db.execute(select(Product).where(Product.sku == "dg092.ci"))
    ).scalar_one()
    produto.situacao = "A"
    await db.commit()
    est.limpar_cache()
    assert "dg092.ci" in await _listar(client, "celular")
    assert (await _contar(client))["celular"] == 6
    assert len([k for k in await _gravadas(db) if k.endswith("dg092.ci")]) == 1


# ─── item 5: troca de código ───────────────────────────────────────────────


async def test_codigo_que_saiu_do_estoque_vira_o_ativo(client, auth_as, cena):
    db = cena.db
    lote = ImportLote(nome="AG299", categoria="celular", abertura=date(2026, 11, 1))
    # Linhas antigas (revisão de 02/12: linha criada ou mudada há pouco não é trocada).
    l87 = ImportProduct(
        categoria="celular", sku="dg087.pi", modelo_bling="A87 - Preto",
        bling_product_id=870, bling_sync_status="sent", **VELHA,
    )
    # Como na cópia de 18/11: o id guardado já é o do dg101.pi (o Bling trocou o código).
    l101 = ImportProduct(
        categoria="celular", sku="dg101.ra", modelo_bling="A101 - Azul",
        bling_product_id=16696244418, bling_sync_status="sent", **VELHA,
    )
    l102 = ImportProduct(categoria="celular", sku="dg102.pi", modelo_bling="A102 - Azul", **VELHA)
    l102b = ImportProduct(categoria="celular", sku="dg102.ci", modelo_bling="A102 - Azul")
    l103 = ImportProduct(categoria="celular", sku="dg103.pi", modelo_bling="A103", **VELHA)
    l104 = ImportProduct(categoria="celular", sku="dg104.pi", modelo_bling="A104", **VELHA)
    # Enviada ao Bling, mas o produto do código novo não tem id do Bling: id e status vazios.
    l105 = ImportProduct(
        categoria="celular", sku="dg105.pi", modelo_bling="A105",
        bling_product_id=905, bling_sync_status="sent", **VELHA,
    )
    db.add_all([lote, l87, l101, l102, l102b, l103, l104, l105])
    await db.flush()
    db.add_all(
        [
            ImportLoteItem(
                lote_id=lote.id, product_id=l87.id, quantidade=40,
                valor_usd=Decimal("55.10"), bling_stock_target_sku="dg087.sp",
            ),
            ImportLoteItem(lote_id=lote.id, product_id=l101.id, quantidade=20),
            *(_compras(f"dg{n}") for n in ("087", "101", "102", "103", "104", "105")),
            _produto(cena, "dg087.pi", situacao="E"),  # excluído = não existe
            _produto(cena, "dg087.sp", categoria=111),
            _produto(cena, "dg087.ci", categoria=111, bling_id=16623848117),
            _produto(cena, "dg101.sp", categoria=111),
            _produto(cena, "dg101.pi", categoria=111, bling_id=16696244418),
            _produto(cena, "dg102.ci", categoria=111),  # o código novo já é de outra linha
            _produto(cena, "dg103.sp", categoria=111),  # só o .sp: não troca
            _produto(cena, "dg104.pi", categoria=111, situacao="I"),  # inativo existe
            _produto(cena, "dg104.ci", categoria=111),
            _produto(cena, "dg105.ci", categoria=111),  # sem id do Bling
        ]
    )
    await db.commit()
    antes = {p.id: p.updated_at for p in (await db.execute(select(ImportProduct))).scalars()}
    auth_as(cena.leitor)

    celular = await _listar(client, "celular")
    assert set(celular) == {
        "dg087.ci", "dg101.pi", "dg102.pi", "dg102.ci", "dg103.pi", "dg104.pi", "dg105.ci",
    }
    gravadas = {p.id: p for p in (await _gravadas(db)).values()}
    assert gravadas[l87.id].sku == "dg087.ci"
    # O id do Bling passa a ser o do produto do código novo (o Bling mantém o id ao trocar o
    # código): o "Enviar pro Bling" continua pulando e a entrada do lote vai para o dg087.ci.
    assert (gravadas[l87.id].bling_product_id, gravadas[l87.id].bling_sync_status) == (
        16623848117, "sent",
    )
    assert (gravadas[l101.id].bling_product_id, gravadas[l101.id].bling_sync_status) == (
        16696244418, "sent",
    )
    # Sem o id do produto novo: vazio, e o status também (não fica "Enviado" sem id).
    assert gravadas[l105.id].sku == "dg105.ci"
    assert (gravadas[l105.id].bling_product_id, gravadas[l105.id].bling_sync_status) == (
        None, None,
    )
    assert gravadas[l101.id].sku == "dg101.pi"
    assert gravadas[l102.id].sku == "dg102.pi"
    assert gravadas[l103.id].sku == "dg103.pi"
    assert gravadas[l104.id].sku == "dg104.pi"
    # A mesma linha: id, quantidade, valor e destino escolhido ficam; o updated_at também.
    assert all(gravadas[i].updated_at == antes[i] for i in antes)
    item = (
        await db.execute(
            select(ImportLoteItem)
            .where(ImportLoteItem.product_id == l87.id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert (item.quantidade, item.valor_usd, item.bling_stock_target_sku) == (
        40, Decimal("55.10"), "dg087.sp",
    )
    assert celular["dg087.ci"]["lote_quantidades"] == {str(lote.id): 40}
    assert celular["dg101.pi"]["lote_quantidades"] == {str(lote.id): 20}
    # No Histórico como "Sistema": as três trocas, com o código de antes e o de depois.
    ev = (await db.execute(select(HistoricoEvento))).scalar_one()
    assert ev.ator_nome == "Sistema"
    assert ev.acao == "trocou o código de 3 linhas de Compras pelo do Estoque"
    trocas = (
        await db.execute(select(HistoricoAlteracao).where(HistoricoAlteracao.req_id == ev.req_id))
    ).scalars().all()
    assert sorted((x.antes["sku"], x.depois["sku"]) for x in trocas) == [
        ("dg087.pi", "dg087.ci"),
        ("dg101.ra", "dg101.pi"),
        ("dg105.pi", "dg105.ci"),
    ]
    assert {x.operacao for x in trocas} == {"U"}
    # O "Enviar pro Bling" da linha trocada pula (já tem o id): não cria no Bling um código que
    # já existe.
    assert await sync_import_product_to_bling(l87.id) == {
        "ok": True, "bling_product_id": 16623848117, "skipped": True,
    }


# ─── maiúscula, espaço e duas leituras juntas ──────────────────────────────


async def test_maiuscula_e_espaco_nao_criam_outra_linha(client, auth_as, cena):
    db = cena.db
    db.add_all(
        [
            ImportProduct(categoria="celular", sku=" DG087.CI ", modelo_bling="A87"),
            _produto(cena, "dg087.ci", "Uranyx 87", categoria=111),
            _compras("dg087"),
        ]
    )
    await db.commit()
    auth_as(cena.leitor)
    celular = await _listar(client, "celular")
    assert list(celular) == [" DG087.CI "]
    assert celular[" DG087.CI "]["codigo_estoque"] == "dg087.ci"
    assert celular[" DG087.CI "]["nome_estoque"] == "Uranyx 87"
    assert len(await _gravadas(db)) == 1


async def test_duas_leituras_juntas_nao_duplicam_nem_dao_erro(client, auth_as, cena):
    db = cena.db
    db.add_all(
        [
            _produto(cena, "dg087.ci", categoria=111),
            _compras("dg087"),
            _produto(cena, "dg088.ci", categoria=111),
            _compras("dg088"),
        ]
    )
    await db.commit()
    auth_as(cena.leitor)
    respostas = await asyncio.gather(
        client.get(f"{API}/products", params={"categoria": "celular"}),
        client.get(f"{API}/products", params={"categoria": "celular"}),
        client.get(f"{API}/categoria-counts"),
    )
    assert [r.status_code for r in respostas] == [200, 200, 200], [r.text for r in respostas]
    assert {p["sku"] for p in respostas[0].json()} == {"dg087.ci", "dg088.ci"}
    assert {p["sku"] for p in respostas[1].json()} == {"dg087.ci", "dg088.ci"}
    assert respostas[2].json()["celular"] == 2
    assert sorted(await _gravadas(db)) == ["celular:dg087.ci", "celular:dg088.ci"]
    assert (await db.execute(select(func.count()).select_from(HistoricoEvento))).scalar_one() == 1


# ─── erros: ao gravar e ao ler ──────────────────────────────────────────────


async def test_erro_ao_gravar_registra_e_a_lista_sai(client, auth_as, cena, monkeypatch):
    db = cena.db
    db.add_all(
        [
            ImportProduct(categoria="celular", sku="zz999.cd", modelo_bling="Velho"),
            _compras("zz999"),
            _produto(cena, "dg087.ci", categoria=111),
            _compras("dg087"),
        ]
    )
    await db.commit()
    auth_as(cena.leitor)
    original = est._gravar

    async def falha(session, plano):
        await session.execute(text("SELECT 1 FROM tabela_que_nao_existe_m270"))

    monkeypatch.setattr(est, "_gravar", falha)
    with capture_logs() as logs:
        assert set(await _listar(client, "celular")) == {"zz999.cd"}
        assert (await _contar(client))["celular"] == 1
    assert [e for e in logs if e["event"] == "importacao_linhas_estoque_falhou"]
    assert set(await _gravadas(db)) == {"celular:zz999.cd"}

    monkeypatch.setattr(est, "_gravar", original)
    assert set(await _listar(client, "celular")) == {"zz999.cd", "dg087.ci"}


async def test_erro_ao_ler_o_estoque_nada_sai_e_nada_nasce(client, auth_as, cena, monkeypatch):
    db = cena.db
    db.add_all(
        [
            ImportProduct(categoria="celular", sku="dg090.ci", modelo_bling="Salvado"),
            ImportProduct(categoria="celular", sku="dg092.ci", modelo_bling="Inativo"),
            *(_compras(b) for b in ("dg090", "dg092", "dg087")),
            _produto(cena, "dg090.ci", categoria=111),
            _condicao(cena, "dg090", cena.salvado),
            _produto(cena, "dg092.ci", categoria=111, situacao="I"),
            _produto(cena, "dg087.ci", categoria=111),
            _condicao(cena, "dg087"),
        ]
    )
    await db.commit()
    auth_as(cena.leitor)

    # 1) A lista do Estoque falha DENTRO do banco: o centro fica desconhecido — nada nasce e nada
    #    sai por ele (o inativo sai: o Estoque foi lido; o Compras, M-519, é lido à parte).
    async def lista_falha(session, itens, hoje, escopo_linhas=None):
        await session.execute(text("SELECT 1 FROM tabela_que_nao_existe_m270"))

    monkeypatch.setattr(pregras, "lista", lista_falha)
    with capture_logs() as logs:
        celular = await _listar(client, "celular")
    assert set(celular) == {"dg090.ci"}
    assert celular["dg090.ci"]["codigo_estoque"] == "dg090.ci"
    assert celular["dg090.ci"]["centro_custo"] is None
    assert [e for e in logs if e["event"] == "importacao_estoque_lista_falhou"]
    assert len(await _gravadas(db)) == 2

    # 2) A leitura inteira falha: a lista sai como antes da M-270 (todas as linhas).
    async def leitura_falha(session):
        await session.execute(text("SELECT 1 FROM tabela_que_nao_existe_m270"))

    monkeypatch.setattr(est, "_montar_vista", leitura_falha)
    with capture_logs() as logs:
        celular = await _listar(client, "celular")
        contagem = await _contar(client)
    assert set(celular) == {"dg090.ci", "dg092.ci"}
    assert contagem["celular"] == 2
    assert celular["dg092.ci"]["codigo_estoque"] == "dg092.ci"
    assert celular["dg092.ci"]["nome_estoque"] == "Inativo"
    assert [e for e in logs if e["event"] == "importacao_estoque_leitura_falhou"]
    assert len(await _gravadas(db)) == 2


# ─── permissão e cache ─────────────────────────────────────────────────────


async def test_so_importacao_view_e_sem_ela_recusa(client, auth_as, cena, make_user):
    sem = await make_user(permissions={"tabela_precos_produtos": {"view": True}})
    auth_as(sem)
    assert (await client.get(f"{API}/products", params={"categoria": "celular"})).status_code == 403
    assert (await client.get(f"{API}/categoria-counts")).status_code == 403


async def test_a_lista_do_estoque_e_lida_uma_vez_por_60_s(client, auth_as, cena, monkeypatch):
    db = cena.db
    db.add_all([_produto(cena, "dg087.ci", categoria=111), _compras("dg087")])
    await db.commit()
    auth_as(cena.leitor)
    chamadas = []
    original = pregras.lista

    async def contando(session, itens, hoje, escopo_linhas=None):
        chamadas.append(([i.sku for i in itens], escopo_linhas))
        return await original(session, itens, hoje, escopo_linhas)

    monkeypatch.setattr(pregras, "lista", contando)
    await _contar(client)
    await _listar(client, "celular")
    await _listar(client, "mala")
    # Uma chamada, com os simples ativos e sem o escopo de quem abriu.
    assert chamadas == [(["dg087.ci"], None)]
    est.limpar_cache()
    await _listar(client, "celular")
    assert len(chamadas) == 2


# ─── DUIMP da nota igual ───────────────────────────────────────────────────


async def test_duimp_da_nota_sai_igual(client, auth_as, cena):
    db = cena.db
    db.add_all(
        [
            # Antiga e excluída no Estoque (o sinal de que o código existiu): é trocada.
            ImportProduct(categoria="celular", sku="dg087.pi", duimp="duimp D87", **VELHA),
            _produto(cena, "dg087.pi", situacao="E"),
            ImportProduct(categoria="mala", sku="b025.20", duimp="duimp D25-20"),
            # Mais antiga: a base b025 (kit, sem tamanho) fica com a D25-20, sem empate.
            ImportProduct(
                categoria="mala", sku="b025.24", duimp="duimp D25-24",
                updated_at=datetime(2026, 1, 1, tzinfo=UTC),
            ),
            _produto(cena, "dg087.ci", categoria=111),
            _compras("dg087"),
            _produto(cena, "b025.12"),
            _linha(cena, "b025.12", "Mala"),
            _compras("b025.12"),
        ]
    )
    await db.commit()
    skus = {"dg087.pi", "dg087.ci", "dg087.sp", "dg087", "b025.12", "b025.20", "b025.12.20", "b025"}
    antes = await nf._duimp_da_importacao(db, skus)
    await db.commit()
    auth_as(cena.leitor)
    await _contar(client)
    gravadas = await _gravadas(db)
    assert "celular:dg087.ci" in gravadas and "mala:b025.12" in gravadas  # trocou e nasceu
    assert gravadas["mala:b025.12"].duimp is None
    assert antes["b025.12"] == antes["b025"] == "duimp D25-20"
    assert antes["dg087.ci"] == antes["dg087.pi"] == "duimp D87"
    assert await nf._duimp_da_importacao(db, skus) == antes


async def test_troca_que_mudaria_a_duimp_nao_acontece(client, auth_as, cena):
    """Revisão de 02/12/2026: a troca não pode mudar a DUIMP que a nota lê — nem pelo SKU exato
    (o código novo passaria a casar com esta linha) nem pela base (o código antigo perderia o
    casamento exato). Com DUIMPs diferentes na mesma base, fica como está e vai para o registro
    (uma vez); com a mesma DUIMP, troca."""
    db = cena.db
    pi = ImportProduct(
        categoria="celular", sku="dg087.pi", duimp="duimp ANTIGA", bling_sync_status="sent",
        created_at=datetime(2026, 1, 1, tzinfo=UTC), updated_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    sp = ImportProduct(
        categoria="celular", sku="dg087.sp", duimp="duimp NOVA",
        created_at=datetime(2026, 1, 1, tzinfo=UTC), updated_at=datetime(2026, 6, 1, tzinfo=UTC),
    )
    db.add_all(
        [
            pi,
            sp,
            _compras("dg087"),  # M-519: a linha só aparece com o Compras ligado
            _produto(cena, "dg087.ci", categoria=111),
            _produto(cena, "dg087.sp", categoria=111),
        ]
    )
    await db.commit()
    skus = {"dg087.pi", "dg087.ci", "dg087.sp", "dg087", "dg087.ci+a001.ci"}
    antes = await nf._duimp_da_importacao(db, skus)
    await db.commit()
    assert (antes["dg087.ci"], antes["dg087.pi"]) == ("duimp NOVA", "duimp ANTIGA")
    auth_as(cena.leitor)
    with capture_logs() as logs:
        await _contar(client)
        celular = await _listar(client, "celular")
    assert set(await _gravadas(db)) == {"celular:dg087.pi", "celular:dg087.sp"}
    assert celular["dg087.pi"]["codigo_estoque"] == "dg087.ci"  # só mostra o do Estoque
    assert await nf._duimp_da_importacao(db, skus) == antes
    await db.commit()
    avisos = [e for e in logs if e["event"] == "importacao_troca_bloqueada_duimp"]
    assert [(e["de"], e["para"]) for e in avisos] == [("dg087.pi", "dg087.ci")]  # uma vez só

    # A mesma DUIMP nas duas linhas da base: a troca passa e a nota lê igual.
    sp.duimp = "duimp ANTIGA"
    await db.commit()
    antes = await nf._duimp_da_importacao(db, skus)
    await db.commit()
    est.limpar_cache()
    await _contar(client)
    assert set(await _gravadas(db)) == {"celular:dg087.ci", "celular:dg087.sp"}
    assert await nf._duimp_da_importacao(db, skus) == antes


def test_duimp_lida_e_a_da_nota():
    """A conta da DUIMP que a troca confere é a da nota: SKU exato, senão a base; a mais recente;
    sem DUIMP (ou só espaços) não conta; empate = as candidatas."""
    from uuid import uuid4

    def linha(sku, duimp, dia):
        return est.LinhaGravada(
            id=uuid4(), categoria="celular", sku=sku, duimp=duimp,
            updated_at=datetime(2026, 1, dia, tzinfo=UTC),
        )

    linhas = [
        linha(" DG087.PI ", "  A  ", 1),
        linha("dg087.sp", "B", 2),
        linha("dg087.ci", "   ", 9),  # vazia: não conta
        linha("dg088.ci", "C", 3),
        linha("dg088.pi", "D", 3),  # empate com o C
    ]
    assert est.duimp_lida(linhas, "dg087.pi") == {"A"}
    assert est.duimp_lida(linhas, "dg087.ci") == {"B"}  # vazia no exato: vai para a base
    assert est.duimp_lida(linhas, "dg087") == {"B"}
    assert est.duimp_lida(linhas, "dg088.sa") == {"C", "D"}
    assert est.duimp_lida(linhas, "zz1.ci") == frozenset()
    assert not est.duimp_igual(linhas, linhas[0], "dg087.ci")
    assert est.duimp_igual(linhas, linhas[2], "dg087.ra")  # linha sem DUIMP: sempre igual


# ─── item 5: código que a pessoa digitou não é trocado ─────────────────────


def _logar(client: AsyncClient, user) -> None:
    """Login de verdade (cookie): o Histórico só grava o que uma pessoa identificada muda."""
    token, _, _ = issue_session_token(sub=user.open_id, role=user.role.value)
    client.cookies.set(get_settings().cookie_name, token)


async def _envelhecer(db: AsyncSession, *ids) -> None:
    """A linha passa a ser antiga (criada e mudada há meses), sem passar pelo Histórico."""
    await db.execute(
        update(ImportProduct)
        .where(ImportProduct.id.in_(ids))
        .values(created_at=VELHA["created_at"], updated_at=VELHA["updated_at"])
    )
    await db.commit()


async def test_codigo_digitado_por_pessoa_nao_e_trocado(client, cena):
    """Revisão de 02/12/2026 (M270-DADOS-1): "Criar produto" e o SKU editado na célula ficam
    como a pessoa digitou, mesmo com o código fora do Estoque e outro ativo na numeração — na
    hora, depois de dias e com quantidade em lote. A tela só mostra o do Estoque em
    codigo_estoque."""
    db = cena.db
    lote = ImportLote(nome="AG301", categoria="celular", abertura=date(2026, 11, 1))
    r122 = ImportProduct(
        categoria="celular", sku="dg122.ci", modelo_bling="A122",
        bling_product_id=1220, bling_sync_status="sent", **VELHA,
    )
    db.add_all(
        [
            lote,
            r122,
            # M-519: Compras ligado; a linha do dg120 é a que a pessoa cria (nada nasce antes).
            _produto(cena, "dg120.ci", categoria=111),
            _compras("dg120"),
            _produto(cena, "dg121.ci", categoria=111),  # Compras desligado (sem registro)
            _condicao(cena, "dg121", cena.salvado),
            _produto(cena, "dg122.ci", categoria=111, bling_id=1220),
            _condicao(cena, "dg122"),
            _compras("dg122"),
        ]
    )
    await db.commit()
    _logar(client, cena.editor)  # importacao.edit, pelo cookie

    # (a)/(b) "Criar produto" de códigos que ainda não estão no Bling.
    ids = {}
    for sku in ("dg120.ra", "dg121.ra"):
        r = await client.post(
            f"{API}/products", json={"categoria": "celular", "sku": sku, "modelo_bling": sku}
        )
        assert r.status_code == 201, r.text
        ids[sku] = r.json()["id"]
    # (c) O SKU editado na célula (a linha tinha o id do Bling do dg122.ci).
    r = await client.patch(f"{API}/products/{r122.id}", json={"sku": "dg122.ra"})
    assert r.status_code == 200, r.text

    async def skus_gravados() -> dict[str, str]:
        return {str(p.id): p.sku for p in (await _gravadas(db)).values()}

    esperado = {ids["dg120.ra"]: "dg120.ra", ids["dg121.ra"]: "dg121.ra", str(r122.id): "dg122.ra"}
    celular = await _listar(client, "celular")
    assert await skus_gravados() == esperado
    assert celular["dg120.ra"]["codigo_estoque"] == "dg120.ci"
    assert celular["dg122.ra"]["codigo_estoque"] == "dg122.ci"
    # dg121.ra não é trocada; não aparece porque o Compras do dg121 está desligado (M-519; antes,
    # por ser Salvado).
    assert "dg121.ra" not in celular
    # O Histórico tem a pessoa pondo os três códigos (é por ele que a troca sabe).
    pessoa = (
        await db.execute(
            select(HistoricoAlteracao.registro_id).where(
                HistoricoAlteracao.tabela == "import_products",
                HistoricoAlteracao.ator_id == cena.editor.id,
            )
        )
    ).scalars().all()
    assert set(pessoa) == set(esperado)

    # Dias depois, com quantidade em lote e "Enviado": continua o que a pessoa digitou.
    db.add(ImportLoteItem(lote_id=lote.id, product_id=UUID(ids["dg120.ra"]), quantidade=10))
    await db.commit()
    await _envelhecer(db, *(UUID(i) for i in esperado))
    est.limpar_cache()
    await _listar(client, "celular")
    await _contar(client)
    assert await skus_gravados() == esperado

    # O "Enviar pro Bling" criou a linha no Bling DEPOIS da edição e o código saiu do Estoque:
    # aí o código existiu — troca, e o id do Bling fica o do produto do código novo.
    await db.execute(
        update(ImportProduct)
        .where(ImportProduct.id == r122.id)
        .values(bling_sync_done_at=datetime.now(UTC), updated_at=VELHA["updated_at"])
    )
    await db.commit()
    est.limpar_cache()
    await _listar(client, "celular")
    gravadas = {str(p.id): p for p in (await _gravadas(db)).values()}
    assert gravadas[str(r122.id)].sku == "dg122.ci"
    assert gravadas[str(r122.id)].bling_product_id == 1220
    assert gravadas[ids["dg120.ra"]].sku == "dg120.ra"


async def test_troca_so_com_sinal_de_que_o_codigo_existiu(client, auth_as, cena, monkeypatch):
    """Revisão de 02/12/2026: sem sinal de que o código existiu no Estoque, não troca; "Enviar
    pro Bling" na fila ou com erro, nunca; linha criada ou mudada há pouco, espera; o Histórico
    que não responde, nenhuma troca (as linhas que faltam nascem assim mesmo)."""
    db = cena.db
    lote = ImportLote(nome="AG302", categoria="celular", abertura=date(2026, 11, 1))
    linhas = {
        "dg130.pi": ImportProduct(  # na fila do Bling (com quantidade em lote): nunca
            categoria="celular", sku="dg130.pi", bling_sync_status="pending", **VELHA
        ),
        "dg131.pi": ImportProduct(  # com erro no Bling (excluído no Estoque): nunca
            categoria="celular", sku="dg131.pi", bling_sync_status="error", **VELHA
        ),
        # Enviada, mas mudada agora (sem pessoa no Histórico): espera.
        "dg132.pi": ImportProduct(categoria="celular", sku="dg132.pi", bling_sync_status="sent"),
        "dg133.pi": ImportProduct(categoria="celular", sku="dg133.pi", **VELHA),  # sem sinal
        "dg134.pi": ImportProduct(categoria="celular", sku="dg134.pi", **VELHA),  # excluído: troca
    }
    db.add_all([lote, *linhas.values()])
    await db.flush()
    db.add_all(
        [
            ImportLoteItem(lote_id=lote.id, product_id=linhas["dg130.pi"].id, quantidade=3),
            *(_produto(cena, f"dg13{n}.ci", categoria=111) for n in range(5)),
            *(_compras(f"dg13{n}") for n in range(5)),
            _produto(cena, "dg131.pi", situacao="E"),
            _produto(cena, "dg134.pi", situacao="E"),
        ]
    )
    await db.commit()
    auth_as(cena.leitor)

    celular = await _listar(client, "celular")
    por_id = {p.id: p.sku for p in (await _gravadas(db)).values()}
    assert {sku: por_id[p.id] for sku, p in linhas.items()} == {
        "dg130.pi": "dg130.pi",
        "dg131.pi": "dg131.pi",
        "dg132.pi": "dg132.pi",
        "dg133.pi": "dg133.pi",
        "dg134.pi": "dg134.ci",
    }
    assert celular["dg133.pi"]["codigo_estoque"] == "dg133.ci"  # só mostra
    assert celular["dg130.pi"]["codigo_estoque"] == "dg130.ci"

    # A que esperava: dias depois, troca.
    await _envelhecer(db, linhas["dg132.pi"].id)
    est.limpar_cache()
    await _listar(client, "celular")
    assert (await db.get(ImportProduct, linhas["dg132.pi"].id, populate_existing=True)).sku == (
        "dg132.ci"
    )

    # O Histórico não responde: nenhuma troca, mas a linha que falta nasce.
    db.add_all(
        [
            ImportProduct(categoria="celular", sku="dg135.pi", **VELHA),
            _produto(cena, "dg135.pi", situacao="E"),
            _produto(cena, "dg135.ci", categoria=111),
            _compras("dg135"),
            _produto(cena, "dg136.ci", categoria=111),
            _compras("dg136"),
        ]
    )
    await db.commit()

    async def historico_falha(session, ids):
        await session.execute(text("SELECT 1 FROM tabela_que_nao_existe_m270"))

    monkeypatch.setattr(est, "_codigos_postos_por_pessoa", historico_falha)
    est.limpar_cache()
    with capture_logs() as logs:
        celular = await _listar(client, "celular")
    assert "dg135.pi" in celular and "dg136.ci" in celular
    assert [e for e in logs if e["event"] == "importacao_troca_historico_falhou"]
    gravadas = await _gravadas(db)
    assert "celular:dg135.pi" in gravadas and "celular:dg136.ci" in gravadas


# ─── a linha da Tabela de Preços como o ERP acha ───────────────────────────


def test_linha_do_codigo_e_a_do_erp():
    linhas = [
        ("00000000-0000-0000-0000-00000000000a", "dg052,DG053 , dg054"),
        ("00000000-0000-0000-0000-00000000000b", "b005.20"),
        ("00000000-0000-0000-0000-00000000000c", "b005"),
        ("00000000-0000-0000-0000-00000000000d", "b005.20+a075+bp003+a076"),
        ("00000000-0000-0000-0000-00000000000e", "uaf001m1.110"),
        ("00000000-0000-0000-0000-00000000000f", "dg054"),  # repetido: o de id maior vence
    ]
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE reference_rows (id INTEGER PRIMARY KEY, kind TEXT, data TEXT)")
    for linha_id, sku in linhas:
        db.execute(
            "INSERT INTO reference_rows (kind, data) VALUES ('pricing', ?)",
            (json.dumps({"id": linha_id, "sku": sku}),),
        )
    erp = price_table.index(db)
    nosso = est.indice_de_linhas(linhas)
    for sku in (
        "dg053.sp", "DG053.CI", "dg054.ra", "dg052", "b005.20", "b005.20.sp", "b005.12",
        "b005.20+a075+bp003+a076", "b005.20+a075", "uaf001m1.110", "uaf001m1.220", "x999.sp",
        "dg053.sp+a020.sp", " dg052.ci ",
    ):
        do_erp = (price_table.for_sku(erp, sku) or {}).get("pricing_id") or None
        assert est.linha_do_codigo(nosso, sku) == do_erp, sku


async def test_centro_de_custo_do_produto_numa_funcao_so(cena):
    """O centro do produto para quem só tem os códigos (o resumo dos lotes usa a mesma função):
    o escolhido; vazio, o herdado — pela linha da Tabela de Preços (dg053.ci: Celular) ou pela
    categoria; inativo conta igual; sem nada, None."""
    db = cena.db
    db.add_all(
        [
            _produto(cena, "dg053.ci"),
            _linha(cena, "dg053", "Celular"),
            _produto(cena, "b025.12", situacao="I"),
            _linha(cena, "b025.12", "Mala"),
            _produto(cena, "x100.sp", categoria=111),
            _produto(cena, "a077.ci", categoria=111),
            ProdutoRegra(sku_base="a077", centro_custo_id=cena.centros["Mala"].id),
            _produto(cena, "dg097.ci", categoria=333),
        ]
    )
    await db.commit()
    centros = await est.centros_de_custo(
        db, ["dg053.ci", " b025.12 ", "x100.sp", "a077.ci", "dg097.ci", "zz999.cd"]
    )
    assert centros == {
        "dg053.ci": "Celular",
        "b025.12": "Mala",
        "x100.sp": "Celular",
        "a077.ci": "Mala",
        "dg097.ci": None,
        "zz999.cd": None,
    }
    assert await est.centros_de_custo(db, []) == {}


async def test_linha_ativa_vence_e_a_inativa_e_reserva_como_no_erp(cena):
    """M-526: a cópia que o ERP recebe (erp_local/reference.sql) leva todas as linhas, com o
    is_active; o ERP (price_table.index) e o servidor (ler_indice_de_linhas) escolhem igual. A
    linha desativada guarda os códigos antigos: com o id maior, ela ficaria com o dg054 (a última
    vence) e o centro herdado viria dela (Mala) — a ATIVA vence (Celular). O código que só ela tem
    (dg900, produto que saiu de venda) fica com ela, como reserva: o ERP continua mostrando o EAN,
    a garantia e as fotos dela, e o servidor acha a mesma linha."""
    db = cena.db
    ativa = _linha(cena, "dg053,dg054", "Celular")
    ativa.id = UUID("00000000-0000-0000-0000-00000000000a")
    velha = _linha(cena, "dg054,dg900", "Mala")
    velha.id = UUID("00000000-0000-0000-0000-00000000000f")
    velha.is_active = False
    db.add_all([ativa, velha, _produto(cena, "dg054.ci"), _produto(cena, "dg900.ci")])
    await db.commit()
    indice = await est.ler_indice_de_linhas(db)
    assert est.linha_do_codigo(indice, "dg054.ci") == str(ativa.id)
    assert est.linha_do_codigo(indice, "dg900.ci") == str(velha.id)
    assert est.linha_do_codigo(indice, "dg999.ci") is None
    # A mesma resposta do ERP sobre a cópia (todas as linhas, com o is_active, em ordem de id) —
    # na ordem da cópia e na contrária (a ativa vence de qualquer jeito).
    linhas = [
        {"id": str(ativa.id), "sku": ativa.sku, "is_active": True},
        {"id": str(velha.id), "sku": velha.sku, "is_active": False},
    ]
    for ordem in (linhas, linhas[::-1]):
        erp_db = sqlite3.connect(":memory:")
        erp_db.execute("CREATE TABLE reference_rows (kind TEXT, data TEXT)")
        erp_db.executemany(
            "INSERT INTO reference_rows VALUES ('pricing', ?)", [(json.dumps(r),) for r in ordem]
        )
        erp = price_table.index(erp_db)
        for sku in ("dg054.ci", "dg053.sp", "dg900.ci", "dg999.ci"):
            do_erp = (price_table.for_sku(erp, sku) or {}).get("pricing_id") or None
            assert est.linha_do_codigo(indice, sku) == do_erp, sku
    itens = {i.sku: i.linha for i in await est.itens_no_servidor(db, ["dg054.ci", "dg900.ci"])}
    assert itens == {"dg054.ci": str(ativa.id), "dg900.ci": str(velha.id)}
    centros = await est.centros_de_custo(db, ["dg054.ci", "dg900.ci"])
    assert centros == {"dg054.ci": "Celular", "dg900.ci": "Mala"}


def test_copia_sem_is_active_vale_como_ativa_no_erp_e_no_servidor():
    """M-526, durante a publicação: o ERP novo com a cópia de antes (linhas sem o is_active) e o
    servidor com linhas sem a coluna tratam todas como ativas (a última pelo id vence, como era);
    is_active falso só perde para a ativa."""
    a, b, c = (f"00000000-0000-0000-0000-00000000000{n}" for n in "abc")
    antigas = [{"id": a, "sku": "dg053,dg054"}, {"id": b, "sku": "dg054,dg900"}]
    erp_db = sqlite3.connect(":memory:")
    erp_db.execute("CREATE TABLE reference_rows (kind TEXT, data TEXT)")
    erp_db.executemany(
        "INSERT INTO reference_rows VALUES ('pricing', ?)", [(json.dumps(r),) for r in antigas]
    )
    erp = price_table.index(erp_db)
    nosso = est.indice_de_linhas([(r["id"], r["sku"]) for r in antigas])
    assert nosso == {"dg053": a, "dg054": b, "dg900": b}
    for sku in ("dg053.ci", "dg054.ci", "dg900.sp"):
        assert est.linha_do_codigo(nosso, sku) == price_table.for_sku(erp, sku)["pricing_id"]
    # Misturadas: (id, sku) sem o terceiro = ativa; (id, sku, False) = reserva.
    misto = est.indice_de_linhas([(a, "dg053,dg054"), (b, "dg054,dg900", False), (c, "dg900")])
    assert misto == {"dg053": a, "dg054": a, "dg900": c}


# ─── item 8: o saldo do lote ───────────────────────────────────────────────


def test_saldo_do_lote_so_com_realizado():
    assert saldo_do_lote(Decimal("1034000.00"), Decimal("0")) == Decimal("0.00")
    assert saldo_do_lote(Decimal("1034000.00"), None) == Decimal("0.00")
    assert saldo_do_lote(Decimal("390480.00"), Decimal("372393.60")) == Decimal("18086.40")
    assert saldo_do_lote(Decimal("400"), Decimal("500")) == Decimal("-100")


async def test_saldo_em_toda_resposta_de_lote_e_no_fechar(client, auth_as, cena):
    db = cena.db
    caro = ImportProduct(categoria="celular", sku="dg087.ci", custo_bling=Decimal("600"))
    # M-753: o Fechar pede o Fornecedor e o pagamento; com Frete % (em Eletro só informa, não
    # entra na conta do saldo), a Planilha de frete, que não muda nada além do lote.
    el04 = ImportLote(
        nome="EL04", categoria="eletro", abertura=date(2026, 10, 1),
        previsto_manual=Decimal("1034000.00"), realizado=Decimal("0"), frete_pct=Decimal("0.1"),
    )
    el02 = ImportLote(
        nome="EL02", categoria="eletro", abertura=date(2026, 5, 1),
        previsto_manual=Decimal("392000.00"), realizado=Decimal("384286.53"),
        frete_pct=Decimal("0.1"),
    )
    fornecedor = FinanceiroAgente(papel="fornecedor", nome="Fornecedor M-753")
    el05 = ImportLote(
        nome="EL05", categoria="eletro", abertura=date(2026, 11, 1),
        previsto_manual=Decimal("400.00"), realizado=Decimal("500.00"),
    )
    ag = ImportLote(
        nome="AG299", categoria="celular", abertura=date(2026, 11, 1),
        taxa=Decimal("5"), frete_pct=Decimal("0.1"), adicional=Decimal("10"),
    )
    ag_vazio = ImportLote(
        nome="AG300", categoria="celular", abertura=date(2026, 11, 2),
        previsto_manual=Decimal("1000.00"),
    )
    antiga = ImportResumo(
        categoria="eletro", data=date(2026, 9, 1), lote_nome="EL01", saldo=Decimal("777.00")
    )
    db.add_all([caro, el04, el02, el05, ag, ag_vazio, antiga, fornecedor])
    await db.flush()
    db.add(
        ImportLoteItem(lote_id=ag.id, product_id=caro.id, quantidade=2, valor_usd=Decimal("100"))
    )
    await db.commit()
    auth_as(cena.editor)

    r = await client.get(f"{API}/lotes", params={"categoria": "eletro"})
    assert r.status_code == 200, r.text
    saldos = {x["nome"]: Decimal(x["saldo"]) for x in r.json()}
    assert saldos == {
        "EL02": Decimal("7713.47"),
        "EL04": Decimal("0.00"),
        "EL05": Decimal("-100.00"),
    }
    r = await client.get(f"{API}/lotes", params={"categoria": "celular"})
    lotes = {x["nome"]: x for x in r.json()}
    # AG299: previsto 2 × 600 = 1.200,00; realizado 2 × (100 × 5 × 1,1 + 10) = 1.120,00.
    assert Decimal(lotes["AG299"]["realizado"]) == Decimal("1120.00")
    assert Decimal(lotes["AG299"]["saldo"]) == Decimal("80.00")
    assert Decimal(lotes["AG300"]["realizado"]) == Decimal("0")
    assert Decimal(lotes["AG300"]["saldo"]) == Decimal("0.00")  # era 1.000,00
    r = await client.get(f"{API}/lote-ativo", params={"categoria": "celular"})
    assert Decimal(r.json()["saldo"]) == Decimal("0.00")  # AG300, o mais recente

    # Fechar: a linha nova do Resumo grava o saldo novo; a já gravada não muda.
    for lote, esperado in ((el04, Decimal("0.00")), (el02, Decimal("7713.47"))):
        # M-739 (10/12/2026): fechar é pela janela Fechar lote (lote sem peças: divisão vazia).
        r = await client.post(
            f"{API}/lotes/{lote.id}/fechar",
            json={
                "fechamento": "2026-12-02",
                "divisao": [],
                "pagamento": {"fornecedor_id": str(fornecedor.id), "destino": "frete"},
            },
        )
        assert r.status_code == 200, r.text
        assert Decimal(r.json()["saldo"]) == esperado
        await db.commit()
        resumo = (
            await db.execute(select(ImportResumo).where(ImportResumo.lote_id == lote.id))
        ).scalar_one()
        assert resumo.saldo == esperado
    await db.refresh(antiga)
    assert antiga.saldo == Decimal("777.00")
