"""M-518, M-525 e M-530 (06/12/2026): os interruptores Compras e Vendas e a Garantia do produto no
Produtos 2, e as duas cargas iniciais.

- Compras (M-518): por número (todas as tags juntas); só o Simples liga; o kit (Composto ou com
  "+") é recusado com "Compras só vale para produto Simples."; desligar sempre pode.
- Vendas (M-525/M-530): Simples e kit; sem registro = Sim (produto novo nasce Sim, Compras Não).
- Só o administrador muda; quem só vê recebe os valores e `pode_editar` falso; PUT é 403.
- Histórico: "Compras (interruptor): Não → Sim", "Vendas (interruptor): Sim → Não", "Garantia
  (meses): 3 → 12", "Categoria de venda: …" e, no 1º registro do número, "Vendas (interruptor): Sim
  (padrão)" (revisão de 06/12/2026: não "padrão de produto novo" — o registro nasce no 1º PUT de
  qualquer campo, não quando o produto nasce).
- Kit também é o que só existe no Produtos 2 (o ERP diz; revisão de 06/12/2026): Compras recusado;
  sem resposta do ERP, ligar Compras é 409 e nada grava.
- Garantia e Categoria de venda do produto: antes da carga de Vendas, da linha (a Garantia é
  recusada com 409); com a carga gravada (`produto_regras_cargas`), as do produto, também com
  linha de outro segment_id.
- Migration 0580 num schema de rascunho: sobe igual ao modelo, desce só sem nada a perder.
- Cargas: simulam (contagem por centro e formato), --gravar (cópia, Histórico por produto, marca
  da carga), não gravam duas vezes nem com número de duas Descrições, --desfazer volta só o que
  ainda é da carga.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
import re
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import pytest_asyncio
import respx
from alembic.migration import MigrationContext
from alembic.operations import Operations
from httpx import AsyncClient
from sqlalchemy import delete, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.historico import leitura, nomes
from app.models import (
    Base,
    CentroCusto,
    HistoricoAlteracao,
    HistoricoEvento,
    PricingProduct,
    Product,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    ProdutoRegraCarga,
    Segment,
    UserRole,
)
from app.models.produto_cadastro import CHAVE_TAG_ENVIO
from app.models.produto_regras import (
    CARGA_VENDAS_M525,
    CHECK_GARANTIA_MESES,
    GARANTIA_MESES_MAX,
)
from app.security.jwt import issue_session_token
from app.services import produto_compras_vendas as pcv
from app.services.produto_compras_vendas import tipos_do_erp as tipos_do_erp_de_verdade
from scripts import produto_compras_carga_m518 as carga518
from scripts import produto_numeros_carga as pn
from scripts import produto_vendas_carga_m525 as carga525
from tests.conftest import TEST_SCHEMA

pytestmark = pytest.mark.asyncio

_RAIZ = Path(__file__).resolve().parent.parent
ROTA = "/api/produto-regras"
TAGS = (".cd", ".ci", ".dv", ".pi", ".ra", ".sp")
DIA = date(2026, 12, 6)
FRASE_KIT = {"code": "compras_so_simples", "message": "Compras só vale para produto Simples."}


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user):
    """Celular (Regular, Robusto) e Mala (Malas, Frasqueira) com os centros; as linhas da Tabela
    de Preços da família b113 (Malas, 3 meses), do b113.20 (Frasqueira, 6) e do dg115 (Regular,
    12); o b113.20 Simples em duas tags, o kit b113.16.20.24 (Composto) e o x900 (Composto só no
    código excluído: Simples) e o x901 (só excluído, Composto: kit)."""
    admin = await make_user(role=UserRole.ADMIN)
    vendedor = await make_user(permissions={"tabela_precos_produtos": {"view": True}})
    tipo = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    db.add(tipo)
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tipo.id, nome=t) for t in TAGS)
    raiz = {
        n: Segment(name=n, slug=n.lower(), sort_order=i) for i, n in enumerate(("Celular", "Mala"))
    }
    db.add_all(raiz.values())
    await db.flush()
    folha = {
        nome: Segment(parent_id=raiz[pai].id, name=nome, slug=f"f{i}", sort_order=i)
        for i, (pai, nome) in enumerate(
            (
                ("Celular", "Regular"),
                ("Celular", "Robusto"),
                ("Mala", "Malas"),
                ("Mala", "Frasqueira"),
            )
        )
    }
    db.add_all(folha.values())
    await db.flush()
    cc = {n: CentroCusto(nome=n, segment_id=raiz[n].id, fixo=True) for n in ("Celular", "Mala")}
    db.add_all(cc.values())

    def _linha(sku, nome, seg, garantia):
        return PricingProduct(
            user_id=admin.id, sku=sku, name=nome, segment_id=folha[seg].id, garantia_meses=garantia
        )

    linha = {
        "b113": _linha("b113", "Mala Listrada", "Malas", 3),
        "b113.20": _linha("b113.20", "Mala Listrada 20", "Frasqueira", 6),
        "dg115": _linha("dg115", "Uranyx F115", "Regular", 12),
    }
    db.add_all(linha.values())
    for sku, formato, situacao in (
        ("b113.20.ci", "S", "A"),
        ("b113.20.sp", "S", "A"),
        ("b113.16.20.24.ci", "E", "A"),
        ("dg115.ci", "S", "A"),
        ("x900.ci", "E", "E"),
        ("x900.sp", "S", "A"),
        ("x901.ci", "E", "E"),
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
    return SimpleNamespace(
        admin=admin, vendedor=vendedor, raiz=raiz, folha=folha, cc=cc, linha=linha
    )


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


async def _regra(db: AsyncSession, base: str) -> ProdutoRegra | None:
    await db.commit()
    return await db.get(ProdutoRegra, base, populate_existing=True)


async def _historico(db: AsyncSession, *campos: str) -> list[list[tuple]]:
    """Cada alteração de produto_regras (em ordem), só com os campos pedidos (nome, antes,
    depois)."""
    await db.commit()
    alts = (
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
    fk = await leitura.nomes_de_fk(db, alts)
    # Em ordem de nome (o JSONB guarda as chaves na ordem dele).
    return [
        sorted(
            (
                (c["nome"], c["antes"], c["depois"])
                for c in leitura.campos(a, fk)
                if c["campo"] in campos
            ),
            key=lambda t: t[0],
        )
        for a in alts
    ]


async def _gravar_carga(db: AsyncSession) -> None:
    db.add(ProdutoRegraCarga(nome=CARGA_VENDAS_M525, copia="produto_regras_backup_m525_teste"))
    await db.commit()


# ================================================================ Compras e Vendas no cadastro


async def test_compras_liga_e_desliga_no_simples_com_historico(client, cena, db):
    _logar(client, cena.admin)
    b = (await client.get(f"{ROTA}/b113.20.ci")).json()
    assert (b["compras"], b["vendas"], b["compras_kit"], b["pode_editar"]) == (
        False,
        True,
        False,
        True,
    )
    r = await client.put(f"{ROTA}/b113.20.ci", json={"compras": True})
    assert r.status_code == 200, r.text
    assert (r.json()["compras"], r.json()["vendas"]) == (True, True)
    # Todas as tags do número juntas.
    assert (await client.get(f"{ROTA}/b113.20.sp")).json()["compras"] is True
    assert (await _regra(db, "b113.20")).compras is True
    r = await client.put(f"{ROTA}/b113.20.sp", json={"compras": False})
    assert r.status_code == 200 and r.json()["compras"] is False
    for valor in (False, True):
        r = await client.put(f"{ROTA}/b113.20.ci", json={"vendas": valor})
        assert r.status_code == 200 and r.json()["vendas"] is valor
    # Mandar o mesmo valor não grava nada.
    assert (await client.put(f"{ROTA}/b113.20.ci", json={"vendas": True})).status_code == 200
    campos = ("compras", "vendas")
    assert await _historico(db, *campos) == [
        # 1º registro do número: a troca a partir do padrão e o Vendas que nasceu Sim (M-530).
        [
            ("Compras (interruptor)", "Não", "Sim"),
            ("Vendas (interruptor)", None, "Sim (padrão)"),
        ],
        [("Compras (interruptor)", "Sim", "Não")],
        [("Vendas (interruptor)", "Sim", "Não")],
        [("Vendas (interruptor)", "Não", "Sim")],
    ]
    # Só true/false: nada é gravado com outro valor.
    for ruim in ("sim", 1, None, "true"):
        r = await client.put(f"{ROTA}/b113.20.ci", json={"compras": ruim, "vendas": False})
        assert r.status_code == 400, ruim
        assert r.json()["detail"]["code"] == "compras_invalido"
        r = await client.put(f"{ROTA}/b113.20.ci", json={"vendas": ruim})
        assert r.json()["detail"] == {
            "code": "vendas_invalido",
            "message": "Vendas: mande Sim (true) ou Não (false).",
        }
    regra = await _regra(db, "b113.20")
    assert (regra.compras, regra.vendas) == (False, True)


async def test_kit_nao_liga_compras_e_liga_e_desliga_vendas(client, auth_as, cena, db):
    auth_as(cena.admin)
    for sku in ("b113.16.20.24.ci", "dg019.ra+a020.ra", "x901.ci"):
        b = (await client.get(f"{ROTA}/{sku}")).json()
        assert (b["compras_kit"], b["compras"], b["vendas"]) == (True, False, True), sku
        r = await client.put(f"{ROTA}/{sku}", json={"compras": True})
        assert (r.status_code, r.json()["detail"]) == (400, FRASE_KIT), sku
        # A recusa leva o PUT inteiro: nem o Vendas junto grava.
        r = await client.put(f"{ROTA}/{sku}", json={"compras": True, "vendas": False})
        assert r.status_code == 400
        # Desligar sempre pode (e o padrão não cria registro).
        assert (await client.put(f"{ROTA}/{sku}", json={"compras": False})).status_code == 200
    assert (await db.execute(select(ProdutoRegra))).first() is None
    # Composto só no código excluído e Simples no ativo: Simples.
    assert (await client.get(f"{ROTA}/x900.sp")).json()["compras_kit"] is False
    assert (await client.put(f"{ROTA}/x900.sp", json={"compras": True})).status_code == 200
    # Vendas no kit liga e desliga.
    for valor in (False, True):
        r = await client.put(f"{ROTA}/b113.16.20.24.ci", json={"vendas": valor})
        assert r.status_code == 200 and r.json()["vendas"] is valor
    regra = await _regra(db, "b113.16.20.24")
    assert (regra.compras, regra.vendas) == (False, True)
    assert await pcv.kits(db, ["b113.16.20.24", "dg019+a020", "x900", "x901", "b113.20", ""]) == {
        "b113.16.20.24",
        "dg019+a020",
        "x901",
    }


async def test_quem_nao_e_administrador_so_ve(client, auth_as, cena, db):
    db.add(ProdutoRegra(sku_base="b113.20", compras=True, vendas=False))
    await db.commit()
    auth_as(cena.vendedor)
    b = (await client.get(f"{ROTA}/b113.20.ci")).json()
    assert (b["compras"], b["vendas"], b["pode_editar"]) == (True, False, False)
    for corpo in ({"compras": False}, {"vendas": True}, {"garantia_meses": 3}):
        assert (await client.put(f"{ROTA}/b113.20.ci", json=corpo)).status_code == 403
    regra = await _regra(db, "b113.20")
    assert (regra.compras, regra.vendas) == (True, False)
    r = await client.post(f"{ROTA}/lista", json={"produtos": [{"sku": "b113.20.ci"}]})
    assert r.json()["pode_editar"] is False
    assert (
        r.json()["produtos"]["b113.20.ci"]["compras"],
        r.json()["produtos"]["b113.20.ci"]["vendas"],
    ) == (True, False)


async def test_produto_novo_nasce_vendas_sim_e_compras_nao(client, cena, db):
    """M-530: sem registro (Incluir, Copiar, ERP, código novo do estoque) = Vendas Sim, Compras
    Não; o padrão não cria registro; o banco nasce igual; o desligado à mão continua Não."""
    _logar(client, cena.admin)
    db.add(_produto(cena.admin, "x777.ci", formato="S", situacao="A"))
    await db.commit()
    b = (await client.get(f"{ROTA}/x777.ci")).json()
    assert (b["vendas"], b["compras"]) == (True, False)
    r = await client.put(f"{ROTA}/x777.ci", json={"compras": False, "vendas": True})
    assert r.status_code == 200
    assert await _regra(db, "x777") is None
    # O banco nasce com os mesmos padrões (o produto que entra por fora da rota).
    await db.execute(
        text(f"INSERT INTO \"{TEST_SCHEMA}\".produto_regras (sku_base) VALUES ('x778')")
    )
    regra = await _regra(db, "x778")
    assert (regra.compras, regra.vendas, regra.garantia_meses) == (False, True, None)
    # O 1º registro por outro campo: o Histórico diz que os interruptores vieram do padrão, sem
    # dizer que o produto é novo (revisão de 06/12/2026: o 1º PUT da Margem num produto antigo
    # também cria o registro).
    assert (await client.put(f"{ROTA}/x777.ci", json={"margem_min": 0.1})).status_code == 200
    assert (await _historico(db, "compras", "vendas"))[-1] == [
        ("Compras (interruptor)", None, "Não (padrão)"),
        ("Vendas (interruptor)", None, "Sim (padrão)"),
    ]
    do_produto = HistoricoAlteracao.tabela == "produto_regras"
    alts = (await db.execute(select(HistoricoAlteracao).where(do_produto))).scalars().all()
    textos = [c["depois"] or "" for a in alts for c in leitura.campos(a, {})]
    assert not any("produto novo" in t for t in textos), textos
    # Desligado à mão continua Não; a outra tag do mesmo número (Copiar com outra tag) lê o
    # mesmo número (a chave é o número, sem a tag). Revisão (06/12/2026): é o que a M-530, item 1,
    # NÃO pede ("Copiar produto também nasce Sim, mesmo que o original esteja Não"); contradiz
    # "todas as tags do número juntas" e fica assim até o dono decidir.
    assert (await client.put(f"{ROTA}/b113.20.ci", json={"vendas": False})).status_code == 200
    db.add(_produto(cena.admin, "b113.20.pi", formato="S", situacao="A"))
    await db.commit()
    b = (await client.get(f"{ROTA}/b113.20.pi")).json()
    assert (b["vendas"], b["compras"]) == (False, False)
    # Kit novo também nasce Vendas Sim.
    assert (await client.get(f"{ROTA}/b113.16.20.24.ci")).json()["vendas"] is True
    # Os nomes só valem em produto_regras (há "vendas" número em outras tabelas).
    assert nomes.nome_campo("vendas", "produto_regras") == "Vendas (interruptor)"
    assert nomes.nome_campo("vendas", "denuncia") != "Vendas (interruptor)"
    assert nomes.nome_campo("garantia_meses", "pricing_products") != "Garantia (meses)"


# ================================================================ Garantia e Categoria de venda


async def test_garantia_antes_da_carga_vem_da_linha_e_nao_e_digitada(client, auth_as, cena, db):
    auth_as(cena.admin)
    q = {"linha": str(cena.linha["dg115"].id)}
    b = (await client.get(f"{ROTA}/dg115.ci", params=q)).json()
    assert (b["garantia_meses"], b["garantia_origem"], b["garantia_do_produto"]) == (
        12,
        "linha",
        False,
    )
    r = await client.put(f"{ROTA}/dg115.ci", params=q, json={"garantia_meses": 6})
    assert (r.status_code, r.json()["detail"]) == (
        409,
        {"code": "garantia_da_linha", "message": pcv.MSG_GARANTIA_ANTES_DA_CARGA},
    )
    assert (await client.put(f"{ROTA}/dg115.ci", json={"garantia_meses": "x"})).status_code == 400
    # A Categoria de venda com linha continua travada na linha (como sempre).
    r = await client.put(
        f"{ROTA}/dg115.ci", params=q, json={"categoria_venda_id": str(cena.folha["Robusto"].id)}
    )
    assert r.status_code == 409 and r.json()["detail"]["code"] == "categoria_venda_da_linha"
    assert await _regra(db, "dg115") is None
    r = await client.post(f"{ROTA}/lista", json={"produtos": [{"sku": "dg115.ci", **q}]})
    p = r.json()["produtos"]["dg115.ci"]
    assert (p["garantia_meses"], p["garantia_origem"], p["categoria_venda"]) == (
        12,
        "linha",
        "Regular",
    )


async def test_garantia_depois_da_carga_e_a_do_produto(client, cena, db):
    _logar(client, cena.admin)
    await _gravar_carga(db)
    q = {"linha": str(cena.linha["dg115"].id)}
    b = (await client.get(f"{ROTA}/dg115.ci", params=q)).json()
    # A da linha (12) deixa de valer: o produto ainda não tem a sua.
    assert (b["garantia_meses"], b["garantia_origem"], b["garantia_do_produto"]) == (
        None,
        "produto",
        True,
    )
    assert b["linha"]["garantia_meses"] == 12
    for valor, gravado in ((3, 3), ("12", 12), (0, 0), (GARANTIA_MESES_MAX, 120), (12.0, 12)):
        r = await client.put(f"{ROTA}/dg115.ci", params=q, json={"garantia_meses": valor})
        assert r.status_code == 200, (valor, r.text)
        assert r.json()["garantia_meses"] == gravado
    for ruim in (121, -1, 1.5, True, "doze", "1 2", [3]):
        r = await client.put(f"{ROTA}/dg115.ci", json={"garantia_meses": ruim})
        assert (r.status_code, r.json()["detail"]) == (
            400,
            {
                "code": "garantia_invalida",
                "message": "Garantia (meses): um número inteiro de 0 a 120.",
            },
        ), ruim
    assert (await _regra(db, "dg115")).garantia_meses == 12
    r = await client.post(f"{ROTA}/lista", json={"produtos": [{"sku": "dg115.ci", **q}]})
    p = r.json()["produtos"]["dg115.ci"]
    assert (p["garantia_meses"], p["garantia_origem"]) == (12, "produto")
    # Vazio apaga.
    r = await client.put(f"{ROTA}/dg115.ci", json={"garantia_meses": ""})
    assert r.json()["garantia_meses"] is None
    assert await _historico(db, "garantia_meses") == [
        [("Garantia (meses)", None, "3")],
        [("Garantia (meses)", "3", "12")],
        [("Garantia (meses)", "12", "0")],
        [("Garantia (meses)", "0", "120")],
        [("Garantia (meses)", "120", "12")],
        [("Garantia (meses)", "12", "—")],
    ]


async def test_categoria_de_venda_do_produto_vale_com_linha_de_outro_segmento(client, cena, db):
    _logar(client, cena.admin)
    await _gravar_carga(db)
    q = {"linha": str(cena.linha["dg115"].id)}
    b = (await client.get(f"{ROTA}/dg115.ci", params=q)).json()
    cv = b["categoria_venda"]
    # Com a carga: a do produto (vazia aqui), pelas opções do centro da linha (Celular).
    assert (cv["caso"], cv["nome"], cv["editavel"]) == ("produto", None, True)
    assert [o["nome"] for o in cv["opcoes"]] == ["Regular", "Robusto"]
    assert cv["nota"].endswith("a linha da tela Vendas e o preço não mudam.")
    robusto = str(cena.folha["Robusto"].id)
    r = await client.put(f"{ROTA}/dg115.ci", params=q, json={"categoria_venda_id": robusto})
    assert r.status_code == 200, r.text
    cv = r.json()["categoria_venda"]
    assert (cv["nome"], cv["origem"], cv["segment_id"]) == ("Robusto", "produto", robusto)
    # A linha continua em Regular (nada da linha muda).
    linha = await db.get(PricingProduct, cena.linha["dg115"].id, populate_existing=True)
    assert linha.segment_id == cena.folha["Regular"].id
    r = await client.post(f"{ROTA}/lista", json={"produtos": [{"sku": "dg115.ci", **q}]})
    p = r.json()["produtos"]["dg115.ci"]
    assert (p["categoria_venda"], p["categoria_venda_origem"]) == ("Robusto", "produto")
    # Categoria de outro departamento: recusada (as opções são as do centro).
    r = await client.put(
        f"{ROTA}/dg115.ci", params=q, json={"categoria_venda_id": str(cena.folha["Malas"].id)}
    )
    assert r.status_code == 400
    assert await _historico(db, "categoria_venda_id") == [[("Categoria de venda", None, "Robusto")]]


async def test_lista_traz_os_interruptores_e_o_kit(client, auth_as, cena, db):
    db.add_all(
        [
            ProdutoRegra(sku_base="b113.20", compras=True),
            ProdutoRegra(sku_base="b113.16.20.24", vendas=False),
        ]
    )
    await db.commit()
    auth_as(cena.admin)
    itens = ["b113.20.ci", "b113.20.sp", "b113.16.20.24.ci", "dg019.ra+a020.ra", "x900.sp", "x1.ci"]
    r = await client.post(f"{ROTA}/lista", json={"produtos": [{"sku": s} for s in itens]})
    assert r.status_code == 200, r.text
    p = r.json()["produtos"]
    assert {s: (p[s]["compras"], p[s]["compras_kit"], p[s]["vendas"]) for s in itens} == {
        "b113.20.ci": (True, False, True),
        "b113.20.sp": (True, False, True),
        "b113.16.20.24.ci": (False, True, False),
        "dg019.ra+a020.ra": (False, True, True),
        "x900.sp": (False, False, True),
        "x1.ci": (False, False, True),
    }


# ================================================================ kit só do Produtos 2 (revisão)


async def test_kit_que_so_existe_no_produtos2_nao_liga_compras(
    client, auth_as, cena, db, monkeypatch
):
    """Revisão M-518 (06/12/2026): o b026.12.24 é kit no Produtos 2 e não está em `products` (o kit
    de malas criado lá depois de 03/12/2026). O servidor pergunta ao ERP e recusa ligar Compras, em
    qualquer tag do número; o GET e a lista dizem `compras_kit`. A regra dos excluídos é a do
    cadastro: kit excluído com Simples ativo no número = Simples; só excluídos e kit = kit."""
    esperas: list[float] = []

    async def erp(timeout: float) -> list[dict]:
        esperas.append(timeout)
        return [
            {"sku": "b026.12", "kit": False, "excluido": False},
            {"sku": "b026.12.24", "kit": True, "excluido": False},
            {"sku": "y1.20.ci", "kit": True, "excluido": True},
            {"sku": "y1.20.sp", "kit": False, "excluido": False},
            {"sku": "y2.ci", "kit": True, "excluido": True},
        ]

    monkeypatch.setattr(pcv, "tipos_do_erp", erp)
    auth_as(cena.admin)
    for sku in ("b026.12.24", "b026.12.24.sp", "y2.ci"):
        b = (await client.get(f"{ROTA}/{sku}")).json()
        assert (b["compras_kit"], b["compras"], b["vendas"]) == (True, False, True), sku
        r = await client.put(f"{ROTA}/{sku}", json={"compras": True})
        assert (r.status_code, r.json()["detail"]) == (400, FRASE_KIT), sku
        r = await client.put(f"{ROTA}/{sku}", json={"compras": True, "vendas": False})
        assert r.status_code == 400, sku
        assert (await client.put(f"{ROTA}/{sku}", json={"compras": False})).status_code == 200
    assert (await db.execute(select(ProdutoRegra))).first() is None
    # Ligar pergunta com a espera de gravar; mostrar, com a curta.
    assert pcv.TIMEOUT_GRAVAR in esperas and pcv.TIMEOUT_LEITURA in esperas
    for sku in ("b026.12", "y1.20.sp"):
        assert (await client.get(f"{ROTA}/{sku}")).json()["compras_kit"] is False, sku
        r = await client.put(f"{ROTA}/{sku}", json={"compras": True})
        assert r.status_code == 200 and r.json()["compras"] is True, sku
    itens = ["b026.12.24", "b026.12", "y1.20.ci", "b113.16.20.24.ci", "b113.20.ci"]
    r = await client.post(f"{ROTA}/lista", json={"produtos": [{"sku": s} for s in itens]})
    p = r.json()["produtos"]
    assert {s: p[s]["compras_kit"] for s in itens} == {
        "b026.12.24": True,
        "b026.12": False,
        "y1.20.ci": False,
        "b113.16.20.24.ci": True,
        "b113.20.ci": False,
    }
    assert await pcv.kits(db, ["b026.12.24", "y2", "y1.20", "b113.20"]) == {"b026.12.24", "y2"}


async def test_sem_resposta_do_erp_compras_nao_liga_e_o_resto_segue(
    client, auth_as, cena, db, monkeypatch
):
    """Revisão M-518: sem resposta do ERP, ligar Compras é 409 e nada do PUT grava (não liga sem
    conferir); desligar, o Vendas e o kit do cadastro daqui não precisam do ERP; o GET e a lista
    mostram o que o cadastro daqui sabe."""

    async def fora(timeout: float) -> None:
        return None

    monkeypatch.setattr(pcv, "tipos_do_erp", fora)
    auth_as(cena.admin)
    assert (await client.get(f"{ROTA}/b113.20.ci")).json()["compras_kit"] is False
    assert (await client.get(f"{ROTA}/b113.16.20.24.ci")).json()["compras_kit"] is True
    for corpo in ({"compras": True}, {"compras": True, "vendas": False}):
        r = await client.put(f"{ROTA}/b113.20.ci", json=corpo)
        assert (r.status_code, r.json()["detail"]) == (
            409,
            {"code": "compras_sem_conferir", "message": pcv.MSG_COMPRAS_SEM_ERP},
        )
    assert await _regra(db, "b113.20") is None
    r = await client.put(f"{ROTA}/b113.16.20.24.ci", json={"compras": True})
    assert (r.status_code, r.json()["detail"]) == (400, FRASE_KIT)
    for corpo in ({"vendas": False}, {"compras": False}):
        assert (await client.put(f"{ROTA}/b113.20.ci", json=corpo)).status_code == 200
    regra = await _regra(db, "b113.20")
    assert (regra.compras, regra.vendas) == (False, False)
    itens = ["b113.20.ci", "b113.16.20.24.ci", "dg019.ra+a020.ra"]
    r = await client.post(f"{ROTA}/lista", json={"produtos": [{"sku": s} for s in itens]})
    assert {s: r.json()["produtos"][s]["compras_kit"] for s in itens} == {
        "b113.20.ci": False,
        "b113.16.20.24.ci": True,
        "dg019.ra+a020.ra": True,
    }


async def test_pergunta_os_tipos_ao_erp_pela_rede_interna():
    base_url = get_settings().erp_interno_url.rstrip("/")
    produtos = [
        {"sku": "b026.12.24", "kit": True, "excluido": False},
        {"sku": "b026.12", "kit": False, "excluido": True},
        {"sku": 3, "kit": True},
        "x",
        {"sku": "z1", "kit": "sim", "excluido": 1},
    ]
    with respx.mock(assert_all_called=True) as mock:
        rota = mock.get(f"{base_url}/api/erp-local/catalog/tipos").mock(
            return_value=httpx.Response(200, json={"produtos": produtos})
        )
        tipos = await tipos_do_erp_de_verdade(pcv.TIMEOUT_LEITURA)
    # Só true é true (nada de "sim" ou 1); item sem código fica fora.
    assert tipos == [
        {"sku": "b026.12.24", "kit": True, "excluido": False},
        {"sku": "b026.12", "kit": False, "excluido": True},
        {"sku": "z1", "kit": False, "excluido": False},
    ]
    pedido = rota.calls.last.request
    assert pedido.headers["x-erp-role"] == "user"
    assert pedido.headers["x-erp-actor"] == pcv.ATOR_ERP


@pytest.mark.parametrize(
    "resposta",
    [
        httpx.Response(403, json={"code": "access_unknown"}),
        httpx.Response(404, json={"detail": "Not Found"}),  # o ERP de antes do deploy dele
        httpx.Response(200, text="não é json"),
        httpx.Response(200, json={"produtos": "x"}),
        httpx.Response(200, json=[]),
        httpx.ConnectError("sem rota"),
        httpx.ReadTimeout("lento"),
    ],
)
async def test_erp_que_nao_responde_direito_vira_none(resposta):
    base_url = get_settings().erp_interno_url.rstrip("/")
    with respx.mock() as mock:
        rota = mock.get(f"{base_url}/api/erp-local/catalog/tipos")
        if isinstance(resposta, Exception):
            rota.mock(side_effect=resposta)
        else:
            rota.mock(return_value=resposta)
        assert await tipos_do_erp_de_verdade(pcv.TIMEOUT_LEITURA) is None


# ================================================================ migration 0580


def _migration():
    arquivo = _RAIZ / "alembic" / "versions" / "0580_produto_compras_vendas.py"
    spec = importlib.util.spec_from_file_location("migration_0580", arquivo)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def test_constantes_fixas_batem_com_o_modelo():
    mod = _migration()
    assert mod.revision == "0580_produto_compras_vendas"
    assert mod.down_revision == "0574_pricing_tarefa_informativo"
    assert (mod.CHECK_GARANTIA, mod.GARANTIA_MAX) == (CHECK_GARANTIA_MESES, GARANTIA_MESES_MAX)
    assert carga525.CARGA == CARGA_VENDAS_M525


async def test_migration_0580_sobe_igual_ao_modelo_e_so_desce_sem_nada_a_perder(cena, db):
    mod = _migration()
    modelo = Base.metadata.schema

    async def passo(nome: str) -> None:
        def rodar(conn) -> None:
            with Operations.context(MigrationContext.configure(conn)):
                getattr(mod, nome)()

        await (await db.connection()).run_sync(rodar)
        await db.commit()

    async def estrutura(schema: str) -> list:
        colunas = await db.execute(
            text(
                "SELECT table_name, column_name, data_type, is_nullable, column_default"
                " FROM information_schema.columns WHERE table_schema = :s AND"
                " ((table_name = 'produto_regras' AND column_name IN"
                " ('compras', 'vendas', 'garantia_meses')) OR table_name = 'produto_regras_cargas')"
                " ORDER BY 1, 2"
            ),
            {"s": schema},
        )
        regras = await db.execute(
            text(
                "SELECT cl.relname, co.conname, pg_get_constraintdef(co.oid) FROM pg_constraint co"
                " JOIN pg_class cl ON cl.oid = co.conrelid"
                " JOIN pg_namespace n ON n.oid = cl.relnamespace WHERE n.nspname = :s AND"
                " ((cl.relname = 'produto_regras' AND co.conname LIKE '%garantia%')"
                " OR cl.relname = 'produto_regras_cargas')"
                " AND co.contype NOT IN ('f', 'n') ORDER BY 1, 2"
            ),
            {"s": schema},
        )
        return [tuple(x) for x in colunas.all()] + [tuple(x) for x in regras.all()]

    do_modelo = await estrutura(modelo)
    assert len(do_modelo) == 9, "\n".join(map(str, do_modelo))
    rascunho = f"{modelo}_m0580"
    regras = f'"{rascunho}".produto_regras'
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    await db.execute(text(f'CREATE TABLE {regras} (LIKE "{modelo}".produto_regras INCLUDING ALL)'))
    for coluna in ("compras", "vendas", "garantia_meses"):
        await db.execute(text(f"ALTER TABLE {regras} DROP COLUMN {coluna}"))
    await db.execute(text(f"INSERT INTO {regras} (sku_base, margem_min) VALUES ('b113.20', 0.1)"))
    await db.commit()
    assert await estrutura(rascunho) == []
    mod.SCHEMA = rascunho
    try:
        await passo("upgrade")
        assert await estrutura(rascunho) == do_modelo
        # Quem já tinha registro fica com os padrões; nada mais muda.
        linha = (
            await db.execute(
                text(f"SELECT compras, vendas, garantia_meses, margem_min FROM {regras}")
            )
        ).one()
        assert tuple(linha)[:3] == (False, True, None) and float(linha[3]) == 0.1
        cargas = f'"{rascunho}".produto_regras_cargas'
        for sql, msg in (
            (f"UPDATE {regras} SET vendas = false", r"há 0 carga\(s\) gravada\(s\) e 1 produto"),
            (f"UPDATE {regras} SET compras = true", "1 produto"),
            (f"UPDATE {regras} SET garantia_meses = 12", "1 produto"),
            (f"INSERT INTO {cargas} (nome, copia) VALUES ('vendas_m525', 'c')", r"há 1 carga"),
        ):
            await db.execute(
                text(f"UPDATE {regras} SET compras = false, vendas = true, garantia_meses = NULL")
            )
            await db.execute(text(f"DELETE FROM {cargas}"))
            await db.execute(text(sql))
            await db.commit()
            with pytest.raises(RuntimeError, match=msg):
                await passo("downgrade")
            await db.rollback()
            assert await estrutura(rascunho) == do_modelo
        with pytest.raises(Exception, match="garantia_meses"):
            await db.execute(text(f"UPDATE {regras} SET garantia_meses = 121"))
        await db.rollback()
        await db.execute(
            text(f"UPDATE {regras} SET compras = false, vendas = true, garantia_meses = NULL")
        )
        await db.execute(text(f"DELETE FROM {cargas}"))
        await db.commit()
        await passo("downgrade")
        assert await estrutura(rascunho) == []
        await passo("upgrade")
        assert await estrutura(rascunho) == do_modelo
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()


# ================================================================ carga M-518 (Compras)


async def _copias(db: AsyncSession) -> list[str]:
    await db.commit()
    return sorted(
        (
            await db.execute(
                text(
                    "SELECT table_name FROM information_schema.tables WHERE table_schema = :s"
                    " AND table_name LIKE 'produto_regras_backup_m5%'"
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
    eventos = await db.execute(
        select(HistoricoEvento.rota)
        .where(HistoricoEvento.acao == acao)
        .order_by(HistoricoEvento.rota)
    )
    return list(eventos.scalars())


async def _cena_compras(db: AsyncSession, dono) -> None:
    # Os códigos desta carga (sem os do cenário comum).
    await db.execute(delete(Product))
    for sku, formato, situacao, nome, categoria in (
        ("b113.20.ci", "S", "A", "Mala Listrada 20", None),
        ("b113.20.sp", "S", "I", "Mala Listrada  20", None),  # espaço a mais: a mesma Descrição
        ("b113.16.20.24.ci", "E", "A", "Kit 3 malas", "Mala Kit"),
        ("dg019.ra+a020.ra", "S", "A", "Uranyx + fone", "Celular Kit"),
        ("dg115.ci", "S", "I", "Uranyx F115", None),
        ("dg116.ra", "S", "A", "Uranyx F116", "Celular"),
        ("x900.ci", "S", "E", "Excluído", None),
        ("a007.cd", "S", "A", "Cabo Branco Tipo C/Tipo C", None),
        ("a007.ci", "S", "A", "Cabo Branco Tipo C", None),
    ):
        db.add(_produto(dono, sku, nome, formato=formato, situacao=situacao, category=categoria))
    db.add(ProdutoRegra(sku_base="dg116", compras=True))
    db.add(ProdutoRegra(sku_base="dg115", margem_min=0.1))
    await db.commit()


async def _compras(db: AsyncSession) -> dict[str, bool]:
    await db.commit()
    return dict(
        (await db.execute(select(ProdutoRegra.sku_base, ProdutoRegra.compras))).tuples().all()
    )


async def test_carga_compras_simula_grava_nao_repete_e_desfaz(cena, db, capsys):
    await _cena_compras(db, cena.admin)
    antes = await _compras(db)
    assert antes == {"dg116": True, "dg115": False}
    try:
        # SIMULA: conta e não grava nada.
        assert await carga518.rodar(db, dia=DIA) == 3
        saida = capsys.readouterr().out
        assert "SIMULAÇÃO (nada é gravado)" in saida
        assert "Lista lida: cadastro do DaVinci (sem --erp)." in saida
        assert "Números (código sem a tag de envio): 6, com 8 códigos não excluídos." in saida
        assert "Só com códigos excluídos (fora): 1." in saida
        # Centro | formato | números ativos | inativos | códigos ativos | inativos
        assert re.search(r"Celular\s+Simples\s+1\s+1\s+1\s+1\n", saida)
        assert re.search(r"Mala\s+Simples\s+1\s+0\s+1\s+1\n", saida)
        assert re.search(r"sem centro\s+Simples\s+1\s+0\s+2\s+0\n", saida)
        assert re.search(r"Mala\s+Composto\s+1\s+0\s+1\s+0\n", saida)
        assert re.search(r'Celular\s+Simples com "\+" \(conta como kit\)\s+1\s+0\s+1\s+0\n', saida)
        assert "Já estão Sim: 1. Mudam (Não → Sim): 3 (2 ativos, 1 inativos)." in saida
        assert "a007 (a007.cd, a007.ci): Cabo Branco Tipo C/Tipo C | Cabo Branco Tipo C" in saida
        assert await _compras(db) == antes and await _copias(db) == []

        # Número com mais de uma Descrição: não grava.
        with pytest.raises(SystemExit, match="mais de uma Descrição"):
            await carga518.rodar(db, gravar=True, dia=DIA)
        assert await _compras(db) == antes and await _copias(db) == []

        # Grava sem ele.
        assert await carga518.rodar(db, gravar=True, dia=DIA, pular_repetidos=True) == 2
        capsys.readouterr()
        assert await _compras(db) == {"dg116": True, "dg115": True, "b113.20": True}
        assert await _copias(db) == ["produto_regras_backup_m518_20261206"]
        copia = await db.execute(
            text(
                f'SELECT sku_base, existia, compras_antes FROM "{TEST_SCHEMA}"'
                ".produto_regras_backup_m518_20261206 ORDER BY 1"
            )
        )
        assert [tuple(x) for x in copia] == [("b113.20", False, False), ("dg115", True, False)]
        assert await _eventos(db, "Carga inicial Compras") == [
            "/api/produto-regras/b113.20",
            "/api/produto-regras/dg115",
        ]
        assert await _historico(db, "compras") == [
            [("Compras (interruptor)", "Não", "Sim")],
            [("Compras (interruptor)", "Não", "Sim")],
        ]
        # Carga única.
        with pytest.raises(SystemExit, match="a carga já foi gravada"):
            await carga518.rodar(db, gravar=True, dia=DIA, pular_repetidos=True)

        # Alguém desliga o dg115 depois: o desfazer não mexe nele.
        await db.execute(
            update(ProdutoRegra).where(ProdutoRegra.sku_base == "dg115").values(compras=False)
        )
        await db.commit()
        assert await carga518.desfazer(db) == 1
        saida = capsys.readouterr().out
        assert "1 números voltaram a Não (1 linhas que a carga criou saíram)" in saida
        assert "Mexidos depois da carga (ficaram como estão): dg115" in saida
        assert await _compras(db) == antes
        assert await _eventos(db, "Desfazer carga inicial Compras") == [
            "/api/produto-regras/b113.20"
        ]
        # Desfeita, pode gravar de novo (outra cópia no mesmo dia).
        assert await carga518.rodar(db, gravar=True, dia=DIA, pular_repetidos=True) == 2
        assert await _copias(db) == [
            "produto_regras_backup_m518_20261206",
            "produto_regras_backup_m518_20261206_2",
        ]
        assert await carga518.desfazer(db) == 2
        assert await _compras(db) == antes
    finally:
        await _apagar_copias(db)


async def test_carga_le_a_lista_do_erp(cena, db, capsys, tmp_path):
    """--erp: a lista do Produtos 2 (código, tipo, situação, categoria, nome); serviço e excluído
    ficam fora; o tipo kit do ERP é kit mesmo sem formato no DaVinci."""
    arquivo = tmp_path / "erp.tsv"
    arquivo.write_text(
        "b113.20.ci\tsimple\tactive\tMala\tMala Listrada 20\n"
        "b113.20.sp\tsimple\tinactive\tMala\tMala Listrada 20\n"
        "\n"
        "b113.16.20.24.ci\tkit\tactive\tMala Kit\tKit 3 malas\n"
        "s001\tservice\tactive\t\tServiço\n"
        "dg115.ci\tsimple\tdeleted\tCelular\tUranyx F115\n",
        encoding="utf-8",
    )
    erp = pn.ler_erp(str(arquivo))
    assert len(erp) == 5
    assert await carga518.rodar(db, erp=erp) == 1
    saida = capsys.readouterr().out
    assert "Lista lida: Produtos 2 (ERP)." in saida
    assert "Números (código sem a tag de envio): 2, com 3 códigos não excluídos." in saida
    assert "Só com códigos excluídos (fora): 1." in saida
    assert re.search(r"Mala\s+Composto\s+1\s+0\s+1\s+0\n", saida)
    for ruim, msg in (
        ("b113.20.ci\tsimple\tactive\tMala\n", "a linha 1 da lista do ERP"),
        ("b113.20.ci\tproduto\tactive\tMala\tX\n", "a linha 1 da lista do ERP"),
        ("\n", "veio vazia"),
    ):
        arquivo.write_text(ruim, encoding="utf-8")
        with pytest.raises(SystemExit, match=msg):
            pn.ler_erp(str(arquivo))


# ================================================================ carga M-525 (Vendas)


async def _cena_vendas(db: AsyncSession, cena) -> None:
    def _linha(sku, nome, seg, garantia):
        return PricingProduct(
            user_id=cena.admin.id,
            sku=sku,
            name=nome,
            segment_id=cena.folha[seg].id,
            garantia_meses=garantia,
        )

    cena.linha.update(
        {
            "dg115b": _linha("dg115", "Uranyx F115 B", "Robusto", 24),
            "dg116": _linha("dg116", "Uranyx F116", "Regular", None),
            "dg117": _linha("dg117", "Uranyx F117", "Regular", 12),
            "dg118": _linha("dg118", "Uranyx F118", "Regular", 12),
        }
    )
    db.add_all(cena.linha.values())
    for sku, formato in (
        ("dg116.ra", "S"),
        ("dg117.ci", "S"),
        ("dg118.ci", "S"),
        ("x100.ci", "S"),
    ):
        db.add(_produto(cena.admin, sku, formato=formato, situacao="A"))
    db.add_all(
        [
            ProdutoRegra(sku_base="dg116", vendas=False),  # desligado à mão
            ProdutoRegra(
                sku_base="dg117", garantia_meses=9, categoria_venda_id=cena.folha["Robusto"].id
            ),
            ProdutoRegra(sku_base="dg118", centro_custo_id=cena.cc["Mala"].id),
        ]
    )
    await db.commit()


async def _vendas(db: AsyncSession) -> dict[str, tuple]:
    await db.commit()
    linhas = await db.execute(
        select(
            ProdutoRegra.sku_base,
            ProdutoRegra.garantia_meses,
            ProdutoRegra.categoria_venda_id,
            ProdutoRegra.vendas,
        )
    )
    return {b: (g, c, v) for b, g, c, v in linhas}


async def test_carga_vendas_simula_grava_nao_repete_e_desfaz(client, auth_as, cena, db, capsys):
    await _cena_vendas(db, cena)
    # Os ids antes das cargas (o rollback da simulação expira os objetos da sessão).
    f = {n: s.id for n, s in cena.folha.items()}
    q = {"linha": str(cena.linha["b113.20"].id)}
    q116 = {"linha": str(cena.linha["dg116"].id)}
    auth_as(cena.admin)
    antes = await _vendas(db)
    try:
        assert await carga525.rodar(db, dia=DIA) == 4
        saida = capsys.readouterr().out
        assert "Desligados à mão (ficam Não): 1: dg116." in saida
        assert "b) GARANTIA: grava em 3 números" in saida
        assert "c) CATEGORIA DE VENDA: grava em 3 números" in saida
        assert "- dg115: valores 12, 24" in saida
        assert "- dg116: linha sem garantia" in saida
        assert "- dg117: produto 9, linha 12 (fica a do produto)" in saida
        assert "- dg118: centro escolhido Mala, linha em Regular" in saida
        assert "- dg117: produto Robusto, linha Regular" in saida
        assert "- dg115: Regular, Robusto" in saida
        assert "Sem linha na tela Vendas: 2 números (2 ativos, 0 inativos)." in saida
        assert "   Ativos: x100, x900\n   Inativos: —\n" in saida
        assert re.search(r"Mala\s+Composto\s+1\s+0\s+1\s+0\n", saida)
        assert "Mudam: 4 números." in saida
        assert await _vendas(db) == antes and await _copias(db) == []
        assert not await pcv.carga_vendas_gravada(db)

        assert await carga525.rodar(db, gravar=True, dia=DIA) == 4
        capsys.readouterr()
        assert await pcv.carga_vendas_gravada(db)
        assert await _vendas(db) == {
            **antes,
            # O mais específico vence: o b113.20 é da linha do b113.20 (não da família b113).
            "b113.20": (6, f["Frasqueira"], True),
            "b113.16.20.24": (3, f["Malas"], True),
            "dg116": (None, f["Regular"], False),
            "dg118": (12, None, True),
        }
        assert await _copias(db) == ["produto_regras_backup_m525_20261206"]
        assert await _eventos(db, "Carga inicial Vendas") == [
            "/api/produto-regras/b113.16.20.24",
            "/api/produto-regras/b113.20",
            "/api/produto-regras/dg116",
            "/api/produto-regras/dg118",
        ]
        hist = await _historico(db, "garantia_meses", "categoria_venda_id")
        assert [("Categoria de venda", "—", "Frasqueira"), ("Garantia (meses)", "—", "6")] in hist
        # O Produtos 2 passa a ler a do produto.
        await db.refresh(cena.admin)
        b = (await client.get(f"{ROTA}/b113.20.ci", params=q)).json()
        assert (b["garantia_meses"], b["garantia_origem"], b["categoria_venda"]["nome"]) == (
            6,
            "produto",
            "Frasqueira",
        )
        with pytest.raises(SystemExit, match="a carga já está gravada"):
            await carga525.rodar(db, gravar=True, dia=DIA)

        # Alguém troca a categoria do dg116 depois da carga: o desfazer não mexe nele.
        await db.refresh(cena.admin)  # a recusa acima desfez a transação da sessão
        r = await client.put(
            f"{ROTA}/dg116.ra", params=q116, json={"categoria_venda_id": str(f["Robusto"])}
        )
        assert r.status_code == 200, r.text
        assert await carga525.desfazer(db) == 3
        saida = capsys.readouterr().out
        assert "3 números voltaram (2 linhas que a carga criou saíram)" in saida
        assert "Mexidos depois da carga (ficaram como estão): dg116" in saida
        assert await _vendas(db) == {**antes, "dg116": (None, f["Robusto"], False)}
        assert not await pcv.carga_vendas_gravada(db)
        # Desfeita: a Garantia volta a ser lida da linha.
        b = (await client.get(f"{ROTA}/b113.20.ci", params=q)).json()
        assert (b["garantia_meses"], b["garantia_origem"]) == (6, "linha")
        assert await _eventos(db, "Desfazer carga inicial Vendas") == [
            "/api/produto-regras/b113.16.20.24",
            "/api/produto-regras/b113.20",
            "/api/produto-regras/dg118",
        ]
    finally:
        await _apagar_copias(db)


async def test_carga_vendas_para_com_numero_de_duas_descricoes(cena, db, capsys):
    for sku, nome in (("a007.cd", "Cabo Branco Tipo C/Tipo C"), ("a007.ci", "Cabo Branco Tipo C")):
        db.add(_produto(cena.admin, sku, nome, formato="S", situacao="A"))
    await db.commit()
    try:
        with pytest.raises(SystemExit, match="mais de uma Descrição"):
            await carga525.rodar(db, gravar=True, dia=DIA)
        assert "a007 (a007.cd, a007.ci)" in capsys.readouterr().out
        assert not await pcv.carga_vendas_gravada(db) and await _copias(db) == []
        # b113.20, o kit b113.16.20.24 e o dg115 (a linha do cenário); o a007 fica como está.
        assert await carga525.rodar(db, gravar=True, dia=DIA, pular_repetidos=True) == 3
        assert await pcv.carga_vendas_gravada(db)
        assert await db.get(ProdutoRegra, "a007") is None
    finally:
        await _apagar_copias(db)


# ================================================================ revisão das cargas (06/12/2026)


async def test_carga_compras_desfazer_nao_apaga_quem_desligou_e_religou(client, cena, db, capsys):
    """Revisão: o administrador desliga e religa o b113.20 depois da carga (Sim → Não → Sim). O
    Sim de agora é escolha dele: o --desfazer não volta, lista em "Mexidos" e volta o resto."""
    _logar(client, cena.admin)
    await _cena_compras(db, cena.admin)
    try:
        assert await carga518.rodar(db, gravar=True, dia=DIA, pular_repetidos=True) == 2
        for valor in (False, True):
            r = await client.put(f"{ROTA}/b113.20.ci", json={"compras": valor})
            assert r.status_code == 200, r.text
        capsys.readouterr()
        assert await carga518.desfazer(db) == 1
        saida = capsys.readouterr().out
        assert "Mexidos depois da carga (ficaram como estão): b113.20" in saida
        assert await _compras(db) == {"dg116": True, "dg115": False, "b113.20": True}
        assert await _eventos(db, "Desfazer carga inicial Compras") == ["/api/produto-regras/dg115"]
    finally:
        await _apagar_copias(db)


async def test_carga_vendas_desfazer_nao_apaga_a_garantia_que_foi_e_voltou(
    client, cena, db, capsys
):
    """Revisão: a carga grava Garantia 6 no b113.20; a pessoa muda para 9 e volta para 6. O
    --desfazer deixa a Garantia (é escolha da pessoa) e lista o número; a Categoria de venda, que
    ninguém mexeu, volta."""
    _logar(client, cena.admin)
    q = {"linha": str(cena.linha["b113.20"].id)}
    try:
        assert await carga525.rodar(db, gravar=True, dia=DIA) == 3
        for valor in (9, 6):
            r = await client.put(f"{ROTA}/b113.20.ci", params=q, json={"garantia_meses": valor})
            assert r.status_code == 200, r.text
        capsys.readouterr()
        assert await carga525.desfazer(db) == 3
        saida = capsys.readouterr().out
        assert "Mexidos depois da carga (ficaram como estão): b113.20" in saida
        vendas = await _vendas(db)
        assert vendas == {"b113.20": (6, None, True)}
        assert not await pcv.carga_vendas_gravada(db)
    finally:
        await _apagar_copias(db)


async def test_carga_vendas_desfazer_com_copia_antiga_e_recusado(cena, db, capsys):
    """Revisão: gravar, desfazer e gravar de novo (cópia _2); --desfazer --copia da cópia antiga
    (já desfeita) não volta nada e tirava a marca da carga de agora. Agora é recusado; o --desfazer
    de sempre usa a cópia da carga gravada."""
    antiga = "produto_regras_backup_m525_20261206"
    try:
        assert await carga525.rodar(db, gravar=True, dia=DIA) == 3
        assert await carga525.desfazer(db) == 3
        assert await carga525.rodar(db, gravar=True, dia=DIA) == 3
        capsys.readouterr()
        with pytest.raises(SystemExit, match=f"a carga gravada agora é a da cópia {antiga}_2"):
            await carga525.desfazer(db, copia=antiga)
        assert await pcv.carga_vendas_gravada(db)
        assert (await _vendas(db))["b113.20"][0] == 6
        assert await carga525.desfazer(db) == 3
        assert f"Desfeito pela cópia {antiga}_2" in capsys.readouterr().out
        assert not await pcv.carga_vendas_gravada(db) and await _vendas(db) == {}
        # Sem carga gravada, a cópia antiga pode ser lida de novo (nada a voltar, nada a tirar).
        assert await carga525.desfazer(db, copia=antiga) == 0
        # E grava de novo, com a 3ª cópia, e desfaz certo.
        assert await carga525.rodar(db, gravar=True, dia=DIA) == 3
        assert await carga525.desfazer(db) == 3
    finally:
        await _apagar_copias(db)


async def test_mostrar_guarda_a_resposta_do_erp_por_60s_e_ligar_sempre_pergunta(
    db, cena, monkeypatch
):
    """A lista pede em pedaços: para MOSTRAR, a resposta certa do ERP vale 60 s (uma pergunta só);
    para LIGAR Compras, pergunta sempre. Resposta errada (None) não fica guardada."""
    chamadas: list[float] = []
    resposta: list = [None]

    async def erp(timeout: float):
        chamadas.append(timeout)
        return resposta[0]

    monkeypatch.setattr(pcv, "tipos_do_erp", erp)
    assert await pcv.kits(db, ["b026.12.24"]) == set()
    assert len(chamadas) == 1  # sem resposta: nada guardado, a próxima pergunta de novo
    resposta[0] = [{"sku": "b026.12.24", "kit": True, "excluido": False}]
    for _ in range(3):
        assert await pcv.kits(db, ["b026.12.24", "b113.20"]) == {"b026.12.24"}
    assert len(chamadas) == 2
    with pytest.raises(pcv.CompraVendaRecusadaError):
        await pcv.conferir_ligar_compras(db, "b026.12.24")
    assert chamadas[-1] == pcv.TIMEOUT_GRAVAR and len(chamadas) == 3
    monkeypatch.setitem(pcv._cache_leitura, "em", pcv._cache_leitura["em"] - 61)
    await pcv.kits(db, ["b026.12.24"])
    assert len(chamadas) == 4
