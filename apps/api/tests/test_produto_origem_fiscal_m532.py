"""M-532 (06/12/2026): Cadastros › Origem fiscal, a Origem fiscal do produto e a carga com a 0.

Os testes do pedido:
(a) o GET do cadastro devolve as 9 origens na ordem 0 a 8, com os textos exatos;
(b) depois da carga, nenhum produto sem origem e todos com 0 (simula, grava, não repete, desfaz);
(c) a API de um Simples (dg108) e de um kit (dg108+a003) devolve "0" (o Excel do Produtos 2 é
    conferido em erp_local_tests/ui.cjs, teste "M-532");
(d) o Copiar produto de um item com origem 1 (produto de teste) leva 1 (a cópia é o mesmo número
    com outra tag; o z da Devolução: tests/test_devolucao_marca_condicao.py);
(e) excluir origem em uso é recusado, com a quantidade de produtos;
(f) a nota sai igual antes e depois (a origem não entra no gerador da nota).
E mais: só o administrador inclui, altera e exclui; o Código é fixo; o PUT do produto só aceita
uma origem do cadastro, com Histórico; a migration 0581 sobe igual ao modelo e só desce sem nada a
perder; as constantes fixas da migration e da carga batem com o modelo.
"""

# ruff: noqa: S608
from __future__ import annotations

import csv
import importlib.util
import io
import re
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from httpx import AsyncClient
from openpyxl import load_workbook
from sqlalchemy import select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.historico import leitura
from app.models import (
    Base,
    HistoricoAlteracao,
    HistoricoEvento,
    NfFaturador,
    OrigemFiscal,
    Product,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    ProdutoRegraCarga,
    StoreInfo,
    UserRole,
)
from app.models import origem_fiscal as modelo
from app.models.produto_cadastro import CHAVE_TAG_ENVIO
from app.security.jwt import issue_session_token
from app.services import nf_emissao_gerar as g
from app.services import produto_origem_fiscal as pof
from app.services.produto_copiar import codigo_novo
from scripts import produto_numeros_carga as pn
from scripts import produto_origem_fiscal_carga_m532 as carga
from tests.conftest import TEST_SCHEMA

pytestmark = pytest.mark.asyncio

_RAIZ = Path(__file__).resolve().parent.parent
ROTA = "/api/origens-fiscais"
REGRAS = "/api/produto-regras"
TAGS = (".cd", ".ci", ".dv", ".pi", ".ra", ".sp")
DIA = date(2026, 12, 6)
ZERO = "0 - Nacional, exceto as indicadas nos códigos 3, 4, 5 e 8"
UM = "1 - Estrangeira - Importação direta, exceto a indicada no código 6"
TEXTOS = (
    "Nacional, exceto as indicadas nos códigos 3, 4, 5 e 8",
    "Estrangeira - Importação direta, exceto a indicada no código 6",
    "Estrangeira - Adquirida no mercado interno, exceto a indicada no código 7",
    "Nacional, mercadoria ou bem com Conteúdo de Importação superior a 40% e inferior ou igual a"
    " 70%",
    "Nacional, cuja produção tenha sido feita em conformidade com os processos produtivos básicos"
    " de que tratam as legislações citadas nos Ajustes",
    "Nacional, mercadoria ou bem com Conteúdo de Importação inferior ou igual a 40%",
    "Estrangeira - Importação direta, sem similar nacional, constante em lista da CAMEX",
    "Estrangeira - Adquirida no mercado interno, sem similar nacional, constante em lista da CAMEX",
    "Nacional, mercadoria ou bem com Conteúdo de Importação superior a 70%",
)


@pytest_asyncio.fixture(autouse=True)
async def _cadastro_de_fabrica(db: AsyncSession):
    """O cadastro nasce no create_all (as 9 origens) e o conftest não o limpa: quem mexe nele
    volta às 9 de fábrica no fim."""
    yield
    await db.rollback()
    await db.execute(update(ProdutoRegra).values(origem_fiscal=None))
    tabela = OrigemFiscal.__table__
    stmt = insert(tabela).values([{"codigo": c, "descricao": d} for c, d in modelo.ORIGENS])
    await db.execute(
        stmt.on_conflict_do_update(
            index_elements=["codigo"], set_={"descricao": stmt.excluded.descricao}
        )
    )
    await db.commit()


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user):
    """As tags de envio; o Simples dg108 (duas tags), o kit dg108+a003 (Composto), a peça a003 e o
    produto de teste x532 (com o kit x532+a003)."""
    admin = await make_user(role=UserRole.ADMIN)
    vendedor = await make_user(permissions={"tabela_precos_produtos": {"view": True}})
    estoque = await make_user(permissions={"estoque_produtos": {"view": True}})
    ninguem = await make_user(permissions={"pedidos": {"view": True}})
    tipo = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    db.add(tipo)
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tipo.id, nome=t) for t in TAGS)
    for sku, formato, situacao in (
        ("dg108.ci", "S", "A"),
        ("dg108.sp", "S", "I"),
        ("dg108.ci+a003.ci", "E", "A"),
        ("a003.ci", "S", "A"),
        ("x532.ci", "S", "A"),
        ("x532.ci+a003.ci", "E", "A"),
    ):
        db.add(_produto(admin, sku, formato=formato, situacao=situacao))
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
    return SimpleNamespace(admin=admin, vendedor=vendedor, estoque=estoque, ninguem=ninguem)


def _produto(dono, sku: str, nome: str | None = None, **campos) -> Product:
    return Product(
        user_id=dono.id,
        sku=sku,
        name=nome or f"P {sku.split('.')[0]}",
        stock=1,
        min_stock=0,
        **campos,
    )


def _logar(client: AsyncClient, user) -> None:
    """Login de verdade (cookie), para o gatilho do Histórico gravar quem mudou."""
    token, _, _ = issue_session_token(sub=user.open_id, role=user.role.value)
    client.cookies.set(get_settings().cookie_name, token)


async def _marcar_carga(db: AsyncSession) -> None:
    db.add(ProdutoRegraCarga(nome=modelo.CARGA_ORIGEM_M532, copia="produto_regras_backup_m532_t"))
    await db.commit()


async def _origens(db: AsyncSession) -> dict[str, int | None]:
    await db.commit()
    return dict(
        (await db.execute(select(ProdutoRegra.sku_base, ProdutoRegra.origem_fiscal))).tuples().all()
    )


async def _historico(db: AsyncSession, tabela: str, *campos: str) -> list[list[tuple]]:
    await db.commit()
    alts = (
        (
            await db.execute(
                select(HistoricoAlteracao)
                .where(HistoricoAlteracao.tabela == tabela)
                .order_by(HistoricoAlteracao.id)
            )
        )
        .scalars()
        .all()
    )
    fk = await leitura.nomes_de_fk(db, alts)
    return [
        [
            (c["nome"], c["antes"], c["depois"])
            for c in leitura.campos(a, fk)
            if c["campo"] in campos
        ]
        for a in alts
    ]


# ================================================================ (a) o cadastro


async def test_cadastro_traz_as_9_origens_na_ordem_para_quem_acessa_o_produtos2(
    client, auth_as, cena
):
    for quem, edita in ((cena.admin, True), (cena.vendedor, False), (cena.estoque, False)):
        auth_as(quem)
        r = await client.get(ROTA)
        assert r.status_code == 200, r.text
        corpo = r.json()
        assert (corpo["total"], corpo["pode_editar"]) == (9, edita)
        assert [o["codigo"] for o in corpo["origens"]] == [str(c) for c in range(9)]
        assert [o["descricao"] for o in corpo["origens"]] == list(TEXTOS)
        assert corpo["origens"][0] == {
            "codigo": "0",
            "descricao": TEXTOS[0],
            "texto": ZERO,
            "produtos": 0,
            "pode_excluir": False,  # a 0 é a do produto novo
        }
        assert corpo["origens"][1]["texto"] == UM and corpo["origens"][1]["pode_excluir"] is True
    # Quem não acessa o Produtos 2 não lista.
    auth_as(cena.ninguem)
    assert (await client.get(ROTA)).status_code == 403
    auth_as(None)
    assert (await client.get(ROTA)).status_code == 401


async def test_so_o_administrador_inclui_altera_e_exclui_e_o_codigo_e_fixo(client, cena, db):
    for quem in (cena.vendedor, cena.estoque):
        _logar(client, quem)
        assert (await client.post(ROTA, json={"codigo": 7, "descricao": "X"})).status_code == 403
        assert (await client.patch(f"{ROTA}/3", json={"descricao": "X"})).status_code == 403
        assert (await client.delete(f"{ROTA}/7")).status_code == 403
    _logar(client, cena.admin)
    # Excluir a 7 (ninguém usa) e incluir de novo.
    assert (await client.delete(f"{ROTA}/7")).status_code == 204
    assert [o["codigo"] for o in (await client.get(ROTA)).json()["origens"]] == list("01234568")
    r = await client.post(ROTA, json={"codigo": "7", "descricao": f"  {TEXTOS[7]} "})
    assert r.status_code == 201, r.text
    assert r.json()["texto"] == f"7 - {TEXTOS[7]}"
    r = await client.post(ROTA, json={"codigo": 7, "descricao": "Outra"})
    assert (r.status_code, r.json()["detail"]) == (
        409,
        {"code": "origem_repetida", "message": "Já existe a origem fiscal 7."},
    )
    for codigo in (9, -1, "", None, "a", 1.5, True):
        r = await client.post(ROTA, json={"codigo": codigo, "descricao": "X"})
        assert (r.status_code, r.json()["detail"]["code"]) == (400, "codigo_invalido"), codigo
    for descricao in ("", "   ", None, "a\nb", "x" * 201):
        r = await client.patch(f"{ROTA}/3", json={"descricao": descricao})
        assert (r.status_code, r.json()["detail"]["code"]) == (400, "descricao_invalida")
    # O Código é fixo: só a Descrição muda.
    r = await client.patch(f"{ROTA}/3", json={"codigo": 4, "descricao": "X"})
    assert (r.status_code, r.json()["detail"]) == (
        400,
        {"code": "codigo_fixo", "message": "O Código é fixo: só a Descrição muda."},
    )
    r = await client.patch(f"{ROTA}/3", json={"codigo": "3", "descricao": "Nacional 3"})
    assert r.status_code == 200 and r.json()["texto"] == "3 - Nacional 3"
    assert (await client.patch(f"{ROTA}/9", json={"descricao": "X"})).status_code == 404
    assert (await client.delete(f"{ROTA}/9")).status_code == 404
    assert (await client.post(ROTA, json={"codigo": 1, "extra": 1})).status_code == 400
    # A 0 nunca sai.
    r = await client.delete(f"{ROTA}/0")
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "origem_padrao")
    # O Histórico registra quem mudou, com o antes e o depois.
    assert await _historico(db, "origens_fiscais", "descricao") == [
        [("Descrição", TEXTOS[7], None)],
        [("Descrição", None, TEXTOS[7])],
        [("Descrição", TEXTOS[3], "Nacional 3")],
    ]
    rotas = (await db.execute(select(HistoricoEvento.acao).order_by(HistoricoEvento.id))).scalars()
    assert list(rotas) == [
        "excluiu uma origem fiscal",
        "cadastrou uma origem fiscal",
        "alterou uma origem fiscal",
    ]


# ================================================================ (e) excluir origem em uso


async def test_excluir_origem_em_uso_e_recusado_com_a_quantidade(client, auth_as, cena, db):
    db.add_all(
        [
            ProdutoRegra(sku_base="x532", origem_fiscal=1),
            ProdutoRegra(sku_base="x532+a003", origem_fiscal=1),
            ProdutoRegra(sku_base="a003", origem_fiscal=2),
        ]
    )
    await db.commit()
    auth_as(cena.admin)
    r = await client.delete(f"{ROTA}/1")
    assert (r.status_code, r.json()["detail"]) == (
        409,
        {
            "code": "origem_em_uso",
            "message": "A origem fiscal 1 está em 2 produtos: não pode ser excluída.",
            "produtos": 2,
        },
    )
    r = await client.delete(f"{ROTA}/2")
    assert r.json()["detail"]["message"] == (
        "A origem fiscal 2 está em 1 produto: não pode ser excluída."
    )
    origens = {o["codigo"]: o for o in (await client.get(ROTA)).json()["origens"]}
    assert (origens["1"]["produtos"], origens["1"]["pode_excluir"]) == (2, False)
    assert (origens["2"]["produtos"], origens["3"]["produtos"]) == (1, 0)
    assert await db.get(OrigemFiscal, 1, populate_existing=True) is not None
    # O banco segura também (FK RESTRICT), para quem apagar por fora.
    with pytest.raises(Exception, match="fk_produto_regras_origem_fiscal_origens_fiscais"):
        await db.execute(text(f'DELETE FROM "{TEST_SCHEMA}".origens_fiscais WHERE codigo = 1'))
    await db.rollback()


# ================================================================ (c) o produto: leitura e gravação


async def test_simples_e_kit_devolvem_0_depois_da_carga_e_o_put_grava_com_historico(
    client, auth_as, cena, db
):
    _logar(client, cena.admin)
    # Antes da carga: sem origem.
    for sku in ("dg108.ci", "dg108.ci+a003.ci"):
        b = (await client.get(f"{REGRAS}/{sku}")).json()
        assert (b["origem_fiscal"], b["origem_fiscal_texto"]) == (None, None), sku
    await _marcar_carga(db)
    # Com a carga gravada, quem não tem a gravada é lido com a 0 (o produto novo nasce com a 0).
    for sku in ("dg108.ci", "dg108.sp", "dg108.ci+a003.ci", "x999.ci"):
        b = (await client.get(f"{REGRAS}/{sku}")).json()
        assert (b["origem_fiscal"], b["origem_fiscal_texto"]) == ("0", ZERO), sku
    r = await client.post(
        f"{REGRAS}/lista", json={"produtos": [{"sku": "dg108.ci"}, {"sku": "dg108.ci+a003.ci"}]}
    )
    produtos = r.json()["produtos"]
    assert [(p["origem_fiscal"], p["origem_fiscal_texto"]) for p in produtos.values()] == [
        ("0", ZERO),
        ("0", ZERO),
    ]
    # O PUT grava o Código (todas as tags do número juntas); o kit não herda da peça.
    r = await client.put(f"{REGRAS}/dg108.ci", json={"origem_fiscal": "1"})
    assert r.status_code == 200, r.text
    assert (r.json()["origem_fiscal"], r.json()["origem_fiscal_texto"]) == ("1", UM)
    assert (await client.get(f"{REGRAS}/dg108.sp")).json()["origem_fiscal"] == "1"
    assert (await client.get(f"{REGRAS}/dg108.ci+a003.ci")).json()["origem_fiscal"] == "0"
    assert (await client.put(f"{REGRAS}/dg108.ci", json={"origem_fiscal": 0})).status_code == 200
    assert await _origens(db) == {"dg108": 0}
    assert await _historico(db, "produto_regras", "origem_fiscal") == [
        [("Origem fiscal", None, "1")],
        [("Origem fiscal", "1", "0")],
    ]
    # Vazio, fora de 0 a 8, texto e verdadeiro/falso: recusa; nada muda.
    for ruim, msg in (
        (None, "Escolha uma origem fiscal (de 0 a 8)."),
        ("", "Escolha uma origem fiscal (de 0 a 8)."),
        (9, "O Código da origem fiscal vai de 0 a 8."),
        ("1a", "O Código da origem fiscal vai de 0 a 8."),
        (True, "O Código da origem fiscal vai de 0 a 8."),
        (1.0, "O Código da origem fiscal vai de 0 a 8."),
    ):
        r = await client.put(f"{REGRAS}/dg108.ci", json={"origem_fiscal": ruim})
        assert (r.status_code, r.json()["detail"]) == (
            400,
            {"code": "origem_fiscal_invalida", "message": msg},
        ), ruim
    # Origem que saiu do cadastro.
    assert (await client.delete(f"{ROTA}/7")).status_code == 204
    r = await client.put(f"{REGRAS}/dg108.ci", json={"origem_fiscal": 7})
    assert r.json()["detail"]["message"].startswith("A origem fiscal 7 não está em Cadastros")
    assert await _origens(db) == {"dg108": 0}
    # Quem só vê lê a origem e não grava.
    _logar(client, cena.vendedor)
    assert (await client.get(f"{REGRAS}/dg108.ci")).json()["origem_fiscal"] == "0"
    assert (await client.put(f"{REGRAS}/dg108.ci", json={"origem_fiscal": 1})).status_code == 403


# ================================================================ (d) Copiar, Troca de tag e z


async def test_copiar_e_troca_de_tag_levam_a_origem_do_produto_de_onde_saem(
    client, auth_as, cena, db
):
    """A cópia (e a troca de tag) é o mesmo número com outra tag: leva a origem dele (a do kit é
    a do kit). Sem origem gravada, a 0 (depois da carga)."""
    db.add_all(
        [
            ProdutoRegra(sku_base="x532", origem_fiscal=1),
            ProdutoRegra(sku_base="x532+a003", origem_fiscal=2),
        ]
    )
    await db.commit()
    await _marcar_carga(db)
    auth_as(cena.admin)
    assert codigo_novo("x532.ci", ".sp", list(TAGS)) == "x532.sp"
    assert codigo_novo("x532.ci+a003.ci", ".sp", list(TAGS)) == "x532.sp+a003.sp"
    for sku, esperado in (
        ("x532.sp", "1"),
        ("x532.pi", "1"),
        ("x532.sp+a003.sp", "2"),
        ("a003.sp", "0"),
    ):
        assert (await client.get(f"{REGRAS}/{sku}")).json()["origem_fiscal"] == esperado, sku


async def test_z_da_devolucao_leva_a_origem_do_original_e_so_preenche_o_vazio(cena, db):
    db.add(ProdutoRegra(sku_base="x532", origem_fiscal=1))
    await db.commit()
    assert await pof.copiar_do_original(db, "z9001", "x532.sp", ator=None) == 1
    # Original sem origem: a 0.
    assert await pof.copiar_do_original(db, "z9002", "a003.ci", ator=None) == 0
    # Uma nova tentativa não troca a que já está.
    await db.execute(
        update(ProdutoRegra).where(ProdutoRegra.sku_base == "z9001").values(origem_fiscal=3)
    )
    assert await pof.copiar_do_original(db, "z9001", "x532.sp", ator=None) is None
    # Código que não serve de chave: nada.
    assert await pof.copiar_do_original(db, "  ", "x532.sp", ator=None) is None
    assert await _origens(db) == {"x532": 1, "z9001": 3, "z9002": 0}


# ================================================================ (b) a carga


_ERP = [
    ("dg108.ci", "simple", "active", "Celular", "Uranyx A10 Pro"),
    ("dg108.sp", "simple", "inactive", "Celular", "Uranyx A10 Pro"),
    ("dg108.ci+a003.ci", "kit", "active", "Celular Kit", "Kit Uranyx A10 Pro + Fone"),
    ("a003.ci", "simple", "inactive", "Acessórios", "Fone A003"),
    ("dg109.ci", "simple", "inactive", "Celular", "Uranyx A11"),
    ("x532.ci", "simple", "active", "Celular", "Produto de teste"),
    ("dg110.ci", "simple", "deleted", "Celular", "Excluído"),
    ("s001", "service", "active", "", "Serviço"),
]


async def _copias(db: AsyncSession) -> list[str]:
    await db.commit()
    return sorted(
        (
            await db.execute(
                text(
                    "SELECT table_name FROM information_schema.tables WHERE table_schema = :s"
                    " AND table_name LIKE 'produto_regras_backup_m532%'"
                ),
                {"s": TEST_SCHEMA},
            )
        ).scalars()
    )


async def _apagar_copias(db: AsyncSession) -> None:
    await db.rollback()
    for nome in await _copias(db):
        await db.execute(text(f'DROP TABLE IF EXISTS "{TEST_SCHEMA}".{nome}'))
    await db.commit()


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


async def test_carga_simula_grava_nao_repete_e_desfaz(client, cena, db, capsys):
    _logar(client, cena.admin)  # antes da carga (o commit dela expira o objeto)
    # dg108 já tem linha (outra coisa gravada); a003 já tem origem 2 (fica); zz1 é linha do
    # DaVinci fora da lista (só excluído): recebe a 0 também.
    db.add_all(
        [
            ProdutoRegra(sku_base="dg108", margem_min=0.1),
            ProdutoRegra(sku_base="a003", origem_fiscal=2),
            ProdutoRegra(sku_base="zz1", margem_min=0.2),
        ]
    )
    await db.commit()
    antes = await _origens(db)
    assert antes == {"dg108": None, "a003": 2, "zz1": None}
    try:
        # SIMULA: conta por situação e formato e não grava nada.
        assert await carga.rodar(db, dia=DIA, erp=list(_ERP)) == 5
        saida = capsys.readouterr().out
        assert "SIMULAÇÃO (nada é gravado)" in saida
        assert "Lista lida: Produtos 2 (ERP)." in saida
        assert "Números (código sem a tag de envio): 5, com 6 códigos não excluídos." in saida
        assert "Só com códigos excluídos (fora): 1." in saida
        # Situação | formato | números | códigos
        assert re.search(r"Ativo\s+Composto\s+1\s+1\n", saida)
        assert re.search(r"Ativo\s+Simples\s+2\s+3\n", saida)  # dg108 (2 códigos) e x532
        assert re.search(r"Inativo\s+Simples\s+1\s+1\n", saida)  # dg109
        assert re.search(r"Total ativo\s+3\s+4\n", saida)
        assert re.search(r"Total inativo\s+1\s+1\n", saida)
        assert re.search(r"TOTAL\s+4\s+5\n", saida)
        assert "Já têm origem gravada (ficam como estão): 1 números." in saida
        assert "  origem 2: 1 — a003" in saida
        assert (
            "(número só com códigos excluídos, ou que a lista não tem; também recebem a 0):"
            " 1 — zz1." in saida
        )
        assert "Recebem a origem 0: 5 números (4 da lista, 1 fora dela); 3 ainda sem linha" in saida
        assert await _origens(db) == antes and await _copias(db) == []
        assert not await pof.carga_gravada(db)

        # GRAVA: todos com a 0 (menos quem já tinha), cópia, Histórico por produto e a marca.
        assert await carga.rodar(db, gravar=True, dia=DIA, erp=list(_ERP)) == 5
        assert "Gravados: 5 números com a origem 0 (3 ativos, 1 inativos, 1 fora da lista)." in (
            capsys.readouterr().out
        )
        assert await _origens(db) == {
            "dg108": 0,
            "dg108+a003": 0,
            "dg109": 0,
            "x532": 0,
            "a003": 2,
            "zz1": 0,
        }
        assert (
            await db.scalar(
                text(
                    f'SELECT count(*) FROM "{TEST_SCHEMA}".produto_regras'
                    " WHERE origem_fiscal IS NULL"
                )
            )
            == 0
        )
        assert await _copias(db) == ["produto_regras_backup_m532_20261206"]
        copia = await db.execute(
            text(
                f'SELECT sku_base, existia FROM "{TEST_SCHEMA}"'
                ".produto_regras_backup_m532_20261206 ORDER BY 1"
            )
        )
        assert [tuple(x) for x in copia] == [
            ("dg108", True),
            ("dg108+a003", False),
            ("dg109", False),
            ("x532", False),
            ("zz1", True),
        ]
        assert await _eventos(db, "Carga inicial Origem fiscal") == [
            f"/api/produto-regras/{b}" for b in ("dg108", "dg108+a003", "dg109", "x532", "zz1")
        ]
        assert (
            await _historico(db, "produto_regras", "origem_fiscal")
            == [[("Origem fiscal", "—", "0")]] * 5
        )
        assert await pof.carga_gravada(db)
        # (b) depois da carga: nenhum produto sem origem, todos com a 0 (o a003 ficou com a sua).
        for sku in ("dg108.ci", "dg108.sp", "dg108.ci+a003.ci", "x532.ci", "novo.ci"):
            assert (await client.get(f"{REGRAS}/{sku}")).json()["origem_fiscal"] == "0", sku
        assert (await client.get(f"{REGRAS}/a003.ci")).json()["origem_fiscal"] == "2"
        # Carga única.
        with pytest.raises(SystemExit, match="a carga já está gravada"):
            await carga.rodar(db, gravar=True, dia=DIA, erp=list(_ERP))
        await carga.rodar(db, dia=DIA, erp=list(_ERP))
        assert "A carga JÁ está gravada" in capsys.readouterr().out

        # Alguém troca o x532 para 1 e volta para 0: a escolha é da pessoa, o desfazer não mexe.
        for valor in (1, 0):
            r = await client.put(f"{REGRAS}/x532.ci", json={"origem_fiscal": valor})
            assert r.status_code == 200
        # E o dg109 para 3: fica.
        assert (
            await client.put(f"{REGRAS}/dg109.ci", json={"origem_fiscal": 3})
        ).status_code == 200
        with pytest.raises(SystemExit, match="não achei a cópia"):
            await carga.desfazer(db, copia="produto_regras_backup_m532_19990101")
        assert await carga.desfazer(db) == 3
        saida = capsys.readouterr().out
        assert "3 números voltaram a ficar sem origem (1 linhas que a carga criou saíram)" in saida
        assert "Mexidos depois da carga (ficaram como estão): dg109, x532" in saida
        assert await _origens(db) == {
            "dg108": None,
            "dg109": 3,
            "x532": 0,
            "a003": 2,
            "zz1": None,
        }
        assert await _eventos(db, "Desfazer carga inicial Origem fiscal") == [
            f"/api/produto-regras/{b}" for b in ("dg108", "dg108+a003", "zz1")
        ]
        assert not await pof.carga_gravada(db)
        assert (await client.get(f"{REGRAS}/dg108.ci")).json()["origem_fiscal"] is None
        # Desfeita, pode gravar de novo (outra cópia no mesmo dia).
        assert await carga.rodar(db, gravar=True, dia=DIA, erp=list(_ERP)) == 3
        assert await _copias(db) == [
            "produto_regras_backup_m532_20261206",
            "produto_regras_backup_m532_20261206_2",
        ]
        # Com a carga de agora gravada, desfazer a cópia antiga é recusado.
        with pytest.raises(SystemExit, match="a carga gravada agora é a da cópia"):
            await carga.desfazer(db, copia="produto_regras_backup_m532_20261206")
        assert await carga.desfazer(db) == 3
    finally:
        await _apagar_copias(db)


async def test_carga_grava_so_depois_da_migration(cena, db, monkeypatch, capsys):
    async def _sem_coluna(_session, _coluna):
        return False

    monkeypatch.setattr(pn, "tem_coluna", _sem_coluna)
    with pytest.raises(SystemExit, match="rode antes a migration 0581"):
        await carga.rodar(db, gravar=True, dia=DIA, erp=list(_ERP))
    assert await _origens(db) == {} and await _copias(db) == []
    assert not await pof.carga_gravada(db)
    with pytest.raises(SystemExit, match="não achei a cópia"):
        await carga.desfazer(db)


# ================================================================ (f) a nota não muda


async def _nota(db: AsyncSession) -> list:
    """O que os geradores da nota devolvem para os pedidos de teste: o CSV avulso, os blocos por
    faturador (CSV e as células do .xlsx do Upseller) e os pulados."""
    await db.commit()
    planilha = await g.gerar_planilha(db, ["953201", "953202"])
    blocos = await g.gerar_por_faturador(db, ["953201", "953202"])
    saida: list = [planilha.csv, planilha.pedidos_ok, [p.numero for p in planilha.pulados]]
    for b in blocos.blocos:
        if b.nome_arquivo.endswith(".xlsx"):
            ws = load_workbook(io.BytesIO(b.planilha)).active
            saida.append([[c.value for c in linha] for linha in ws.iter_rows()])
        else:
            saida.append(
                list(csv.reader(io.StringIO(b.planilha.decode("utf-8-sig")), delimiter=";"))
            )
        saida.append(b.numeros)
    return saida


async def test_a_nota_sai_igual_antes_e_depois(client, cena, db):
    from tests.test_nf_duimp_segmento import _pedido

    bling = NfFaturador(
        nome="bling 100%", modo="bling", nf_cheia=True, sku_fonte="principal",
        nome_fonte="produto", ncm="8517.13.00", observacao_duimp=True,
    )  # fmt: skip
    upseller = NfFaturador(
        nome="upseller 2%", modo="upseller", nf_cheia=False, percentual="2",
        sku_fonte="principal", nome_fonte="produto", observacao_duimp=True,
    )  # fmt: skip
    db.add_all([bling, upseller])
    await db.flush()
    db.add_all(
        [
            StoreInfo(user_id=cena.admin.id, platform="amazon", account_name="am532",
                      bling_store_id="9532001", nf_faturador_id=bling.id),
            StoreInfo(user_id=cena.admin.id, platform="shopee", account_name="sh532",
                      bling_store_id="9532002", nf_faturador_id=upseller.id),
        ]
    )  # fmt: skip
    db.add_all(_pedido("953201", "9532001", ["dg108.ci", "dg108.ci+a003.ci"]))
    db.add_all(_pedido("953202", "9532002", ["dg108.sp", "a003.ci"]))
    db.add_all(
        [
            ProdutoRegra(sku_base="dg108", ncm="85171300", duimp_padrao="duimp 26BR0000001-0"),
            ProdutoRegra(sku_base="dg108+a003", duimp_padrao="duimp 26BR0000002-1"),
        ]
    )
    await db.commit()
    antes = await _nota(db)
    assert len(antes) == 7, antes  # o CSV, os ok, os pulados e os dois blocos
    assert antes[1], antes  # algum pedido saiu na planilha avulsa
    # A carga (a 0 em todos e a marca) e depois a origem 1 e 8 escolhidas: a nota não muda.
    assert await carga.rodar(db, gravar=True, dia=DIA, erp=list(_ERP)) > 0
    try:
        assert await _origens(db) == dict.fromkeys(
            ("dg108", "dg108+a003", "a003", "dg109", "x532"), 0
        )
        assert await _nota(db) == antes
        await db.execute(
            update(ProdutoRegra).where(ProdutoRegra.sku_base == "dg108").values(origem_fiscal=1)
        )
        await db.execute(
            update(ProdutoRegra).where(ProdutoRegra.sku_base == "a003").values(origem_fiscal=8)
        )
        assert await _nota(db) == antes
    finally:
        await _apagar_copias(db)


async def test_nada_da_nota_le_a_origem_fiscal():
    """O NF Faturador (services/nf_*, routers/nf*) e a NF-e do ERP (erp_local, em Python) não leem
    o campo novo nem o cadastro: a nota continua tirando a origem de onde tira hoje."""
    app = _RAIZ / "app"
    arquivos = [
        *app.glob("services/nf_*.py"),
        *app.glob("routers/nf*.py"),
        *app.glob("erp_local/*.py"),
        *app.glob("erp_local/**/*.py"),
    ]
    assert len(arquivos) > 30
    proibido = re.compile(r"origem_fiscal|origens_fiscais|OrigemFiscal|origens-fiscais")
    assert [
        str(a.relative_to(_RAIZ)) for a in arquivos if proibido.search(a.read_text("utf-8"))
    ] == []


# ================================================================ migration 0581 e constantes


def _migration():
    arquivo = _RAIZ / "alembic" / "versions" / "0581_origem_fiscal.py"
    spec = importlib.util.spec_from_file_location("migration_0581", arquivo)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def test_constantes_fixas_batem_com_o_modelo():
    mod = _migration()
    assert (mod.revision, mod.down_revision) == (
        "0581_origem_fiscal",
        "0580_produto_compras_vendas",
    )
    assert mod.ORIGENS == modelo.ORIGENS
    assert [d for _, d in modelo.ORIGENS] == list(TEXTOS)
    assert [c for c, _ in modelo.ORIGENS] == list(range(9))
    assert (mod.CHECK_CODIGO, mod.CHECK_DESCRICAO, mod.DESCRICAO_MAX) == (
        modelo.CHECK_CODIGO,
        modelo.CHECK_DESCRICAO,
        modelo.DESCRICAO_MAX,
    )
    assert mod.CARGA == carga.CARGA == modelo.CARGA_ORIGEM_M532
    assert carga.ORIGEM == modelo.ORIGEM_PADRAO == 0
    assert (modelo.CODIGO_MIN, modelo.CODIGO_MAX) == (0, 8)


async def test_migration_0581_sobe_igual_ao_modelo_e_so_desce_sem_nada_a_perder(db):
    mod = _migration()
    base = Base.metadata.schema

    async def passo(nome: str) -> None:
        def rodar(conn) -> None:
            with Operations.context(MigrationContext.configure(conn)):
                getattr(mod, nome)()

        await (await db.connection()).run_sync(rodar)
        await db.commit()

    async def estrutura(schema: str) -> list:
        colunas = await db.execute(
            text(
                "SELECT table_name, column_name, data_type, character_maximum_length,"
                " is_nullable, column_default FROM information_schema.columns"
                " WHERE table_schema = :s AND (table_name = 'origens_fiscais'"
                " OR (table_name = 'produto_regras' AND column_name = 'origem_fiscal'))"
                " ORDER BY 1, 2"
            ),
            {"s": schema},
        )
        regras = await db.execute(
            text(
                "SELECT cl.relname, co.conname, co.contype, co.convalidated,"
                " replace(pg_get_constraintdef(co.oid), :s || '.', '')"
                " FROM pg_constraint co JOIN pg_class cl ON cl.oid = co.conrelid"
                " JOIN pg_namespace n ON n.oid = cl.relnamespace WHERE n.nspname = :s AND"
                " (cl.relname = 'origens_fiscais' OR co.conname LIKE '%origem_fiscal%')"
                " AND co.contype <> 'n' ORDER BY 1, 2"
            ),
            {"s": schema},
        )
        indices = await db.execute(
            text(
                "SELECT indexname, replace(indexdef, :s || '.', '') FROM pg_indexes"
                " WHERE schemaname = :s AND indexname LIKE '%origem_fiscal%' ORDER BY 1"
            ),
            {"s": schema},
        )
        return [tuple(x) for r in (colunas, regras, indices) for x in r.all()]

    do_modelo = await estrutura(base)
    assert len(do_modelo) == 3 + 4 + 1, "\n".join(map(str, do_modelo))
    rascunho = f"{base}_m0581"
    regras = f'"{rascunho}".produto_regras'
    cargas = f'"{rascunho}".produto_regras_cargas'
    cadastro = f'"{rascunho}".origens_fiscais'
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    await db.execute(text(f'CREATE TABLE {regras} (LIKE "{base}".produto_regras INCLUDING ALL)'))
    await db.execute(
        text(f'CREATE TABLE {cargas} (LIKE "{base}".produto_regras_cargas INCLUDING ALL)')
    )
    await db.execute(text(f"ALTER TABLE {regras} DROP COLUMN origem_fiscal"))
    await db.execute(text(f"INSERT INTO {regras} (sku_base, margem_min) VALUES ('dg108', 0.1)"))
    await db.commit()
    assert await estrutura(rascunho) == []
    mod.SCHEMA = rascunho
    try:
        await passo("upgrade")
        assert await estrutura(rascunho) == do_modelo
        # As 9 origens de fábrica; o produto que já existia fica sem origem.
        linhas = await db.execute(text(f"SELECT codigo, descricao FROM {cadastro} ORDER BY 1"))
        assert [tuple(x) for x in linhas] == list(modelo.ORIGENS)
        assert await db.scalar(text(f"SELECT origem_fiscal FROM {regras}")) is None
        for sql in (
            f"INSERT INTO {cadastro} VALUES (9, 'Nove')",
            f"INSERT INTO {cadastro} VALUES (7, 'Repetida')",
            f"UPDATE {cadastro} SET descricao = '  ' WHERE codigo = 1",
            f"UPDATE {regras} SET origem_fiscal = 9",
        ):
            with pytest.raises(Exception, match="origens_fiscais|origem_fiscal"):
                await db.execute(text(sql))
            await db.rollback()
        # Só desce sem nada a perder: carga gravada, produto com origem ou cadastro mudado.
        for sql, msg in (
            (f"INSERT INTO {cargas} (nome, copia) VALUES ('origem_fiscal_m532', 'c')", "gravada"),
            (f"UPDATE {regras} SET origem_fiscal = 0", "1 produto"),
            (f"UPDATE {cadastro} SET descricao = 'Outra' WHERE codigo = 5", "o cadastro mudou"),
            (f"DELETE FROM {cadastro} WHERE codigo = 7", "o cadastro mudou"),
        ):
            await db.execute(text(f"UPDATE {regras} SET origem_fiscal = NULL"))
            await db.execute(text(f"DELETE FROM {cargas}"))
            await db.execute(text(f"DELETE FROM {cadastro}"))
            await db.execute(
                text(f"INSERT INTO {cadastro} (codigo, descricao) VALUES (:c, :d)"),
                [{"c": c, "d": d} for c, d in modelo.ORIGENS],
            )
            await db.execute(text(sql))
            await db.commit()
            with pytest.raises(RuntimeError, match=msg):
                await passo("downgrade")
            await db.rollback()
            assert await estrutura(rascunho) == do_modelo
        await db.execute(text(f"UPDATE {regras} SET origem_fiscal = NULL"))
        await db.execute(text(f"DELETE FROM {cargas}"))
        await db.execute(text(f"DELETE FROM {cadastro}"))
        await db.execute(
            text(f"INSERT INTO {cadastro} (codigo, descricao) VALUES (:c, :d)"),
            [{"c": c, "d": d} for c, d in modelo.ORIGENS],
        )
        await db.commit()
        await passo("downgrade")
        assert await estrutura(rascunho) == []
        assert float(await db.scalar(text(f"SELECT margem_min FROM {regras}"))) == 0.1
        await passo("upgrade")
        assert await estrutura(rascunho) == do_modelo
    finally:
        await db.rollback()
        mod.SCHEMA = "davinci"
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()
