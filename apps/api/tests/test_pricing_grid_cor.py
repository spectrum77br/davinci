"""M-547 (06/12/2026): coluna Cor na tela Vendas — o que o GET /api/pricing/grid manda.

- Cada linha ganha `cores` (as cores de TODOS os códigos da linha, sem repetir, A–Z sem olhar
  acento) e `cores_por_codigo` ({código: nome da cor ou None}, na ordem da coluna Código).
- A cor de cada código é a do Produtos 2 (`produto_regras.cor_id`, pela chave `sku_base`: o código
  sem a tag de envio); o kit tem a sua (não herda das peças).
- Nada é gravado; o leitor de sempre (`carregar_leitor`) já lia as cores: a grade não faz mais
  consultas por linha.
Só dados FALSOS; nenhuma rede.
"""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from types import SimpleNamespace

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as _db
from app.models import (
    PricingAccount,
    PricingPlatform,
    PricingProduct,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    Segment,
    User,
    UserRole,
)
from app.models.produto_cadastro import CHAVE_CONDICAO, CHAVE_COR, CHAVE_TAG_ENVIO
from app.services import produto_condicao as pc
from app.services.pricing.condicao_linha import cor_da_linha
from tests.conftest import TEST_SCHEMA

pytestmark = pytest.mark.asyncio

TAGS = (".cd", ".ci", ".pi", ".ra", ".sa", ".sp")
SO_VE_TABELA = {"tabela_precos": {"view": True, "edit": False, "delete": False}}


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user):
    """Celular com uma conta e cinco linhas; cores criadas fora de ordem (a resposta ordena A–Z,
    "Âmbar" antes de "Azul": sem olhar acento)."""
    admin = await make_user(role=UserRole.ADMIN)
    leitor = await make_user(permissions=SO_VE_TABELA)
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    tipo_cor = ProdutoCadastroTipo(nome="Cor", chave=CHAVE_COR)
    tipo_cond = ProdutoCadastroTipo(nome="Condição", chave=CHAVE_CONDICAO)
    db.add_all([tag, tipo_cor, tipo_cond])
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tag.id, nome=t) for t in TAGS)
    cores = {
        n: ProdutoCadastro(tipo_id=tipo_cor.id, nome=n)
        for n in ("Preto", "Dourado", "Cinza", "Azul", "Laranja", "Âmbar")
    }
    db.add_all(cores.values())
    raiz = Segment(name="Celular", slug="celular", sort_order=0)
    db.add(raiz)
    await db.flush()
    folha = Segment(name="Regular", slug="cel-regular", sort_order=0, parent_id=raiz.id)
    db.add(folha)
    await db.flush()
    db.add(
        PricingAccount(
            user_id=admin.id,
            name="kia",
            platform=PricingPlatform.AMAZON,
            segment_id=raiz.id,
            commission=Decimal("0.15"),
            margin1=Decimal("0.20"),
        )
    )

    def linha(sku: str, nome: str) -> PricingProduct:
        return PricingProduct(
            user_id=admin.id, sku=sku, name=nome, segment_id=folha.id, cost_kit1=Decimal("100")
        )

    linhas = {
        # Fora de ordem, com tag e maiúscula: a resposta vem na ordem da coluna Código.
        "s7": linha("dg004,dg002.ra, DG003", "S7 16.128"),
        "mista": linha("dg102,dg100,dg101", "linha com um código sem cor"),
        "sem": linha("z2827.us", "sem cor nenhuma"),
        "kit": linha("dg002.ra+a020.ra", "kit com acessório"),
        "dupla": linha("dg002,dg005", "duas peças da mesma cor"),
    }
    db.add_all(linhas.values())
    await db.flush()
    # A cor pelo CAMPO (chave = código sem a tag, minúsculo), como o Produtos 2 grava.
    marcar = [
        ("dg002", "Preto"),
        ("dg003", "Dourado"),
        ("dg004", "Cinza"),
        ("dg005", "Preto"),
        ("dg100", "Âmbar"),
        ("dg102", "Azul"),
        ("dg002+a020", "Laranja"),
    ]
    db.add_all(ProdutoRegra(sku_base=b, cor_id=cores[n].id) for b, n in marcar)
    await db.commit()
    # Mesmo preparo do teste da Condição (a lista do Produtos 2 lê esta tabela).
    await db.execute(
        text(
            f'CREATE TABLE IF NOT EXISTS "{TEST_SCHEMA}".pricing_product_variant ('
            " pricing_product_id uuid NOT NULL, segment_id uuid, variant_norm text NOT NULL,"
            " vlen int NOT NULL)"
        )
    )
    await db.execute(text(f'DELETE FROM "{TEST_SCHEMA}".pricing_product_variant'))  # noqa: S608
    await db.commit()
    return SimpleNamespace(admin=admin, leitor=leitor, linhas=linhas, folha=folha)


async def _grade(client: AsyncClient) -> dict:
    r = await client.get("/api/pricing/grid", params={"department": "celular"})
    assert r.status_code == 200, r.text
    return r.json()


def _por_nome(grade: dict) -> dict[str, dict]:
    return {p["name"]: p for p in grade["products"]}


async def test_grade_traz_as_cores_de_cada_linha_e_de_cada_codigo(
    client: AsyncClient, auth_as: Callable[[User | None], None], cena
):
    auth_as(cena.admin)
    p = _por_nome(await _grade(client))
    s7 = p["S7 16.128"]
    assert s7["cores"] == ["Cinza", "Dourado", "Preto"], "todas as cores, A–Z"
    assert s7["cores_por_codigo"] == {"dg002.ra": "Preto", "dg003": "Dourado", "dg004": "Cinza"}
    # A ordem do objeto é a da coluna Código (a dica "dg002: Preto; dg003: Dourado; …").
    assert list(s7["cores_por_codigo"]) == s7["codigos"] == ["dg002.ra", "dg003", "dg004"]
    # Um código sem cor: as cores dos outros e ele com None (a tela mostra "Sem cor" no filtro).
    mista = p["linha com um código sem cor"]
    assert mista["cores"] == ["Âmbar", "Azul"], "A–Z sem olhar acento"
    assert mista["cores_por_codigo"] == {"dg100": "Âmbar", "dg101": None, "dg102": "Azul"}
    sem = p["sem cor nenhuma"]
    assert (sem["cores"], sem["cores_por_codigo"]) == ([], {"z2827.us": None})
    # O kit tem a cor dele (não a do dg002).
    kit = p["kit com acessório"]
    assert kit["cores"] == ["Laranja"]
    assert kit["cores_por_codigo"] == {"dg002.ra+a020.ra": "Laranja"}
    # Sem repetir.
    assert p["duas peças da mesma cor"]["cores"] == ["Preto"]
    # O resto da linha não mudou (só acrescentou).
    assert s7["sku"] == "dg004,dg002.ra, DG003" and s7["department"] == "celular"
    assert s7["condicao_nomes"] == []


async def test_cor_apagada_e_produto_sem_cor_nao_quebram_a_grade(
    client: AsyncClient, auth_as: Callable[[User | None], None], cena, db: AsyncSession
):
    """A cor excluída de Cadastros › Produtos (o SET NULL do cor_id) e o produto com linha no
    Produtos 2 mas sem cor marcada (código novo) saem como null; a grade responde."""
    auth_as(cena.admin)
    dourado = (
        await db.execute(
            text(f'SELECT id FROM "{TEST_SCHEMA}".produto_cadastros WHERE nome = :n'),  # noqa: S608
            {"n": "Dourado"},
        )
    ).scalar_one()
    await db.execute(
        text(f'DELETE FROM "{TEST_SCHEMA}".produto_cadastros WHERE id = :i'),  # noqa: S608
        {"i": dourado},
    )
    db.add(ProdutoRegra(sku_base="dg101", cor_id=None))
    await db.commit()
    p = _por_nome(await _grade(client))
    s7 = p["S7 16.128"]
    assert s7["cores"] == ["Cinza", "Preto"]
    assert s7["cores_por_codigo"] == {"dg002.ra": "Preto", "dg003": None, "dg004": "Cinza"}
    mista = p["linha com um código sem cor"]
    assert mista["cores_por_codigo"] == {"dg100": "Âmbar", "dg101": None, "dg102": "Azul"}


async def test_quem_so_ve_a_tabela_recebe_a_cor(
    client: AsyncClient, auth_as: Callable[[User | None], None], cena
):
    auth_as(cena.leitor)
    p = _por_nome(await _grade(client))
    assert p["S7 16.128"]["cores"] == ["Cinza", "Dourado", "Preto"]


async def test_grade_le_as_cores_uma_vez_nao_por_linha(
    client: AsyncClient, auth_as: Callable[[User | None], None], cena, db: AsyncSession
):
    """Mais linhas não fazem mais consultas da cor: o leitor de sempre já a lê, uma vez."""
    auth_as(cena.admin)

    class _Contador:
        def __init__(self) -> None:
            self.sqls: list[str] = []

        def __enter__(self):
            event.listen(_db.engine.sync_engine, "before_cursor_execute", self._conta)
            return self

        def __exit__(self, *exc):
            event.remove(_db.engine.sync_engine, "before_cursor_execute", self._conta)

        def _conta(self, _conn, _cur, sql, *args, **kwargs) -> None:
            self.sqls.append(sql)

    def da_cor(sqls: list[str]) -> int:
        return sum("cor_id" in s for s in sqls)

    with _Contador() as antes:
        await _grade(client)
    folha_id = cena.folha.id
    admin_id = cena.admin.id
    db.add_all(
        PricingProduct(
            user_id=admin_id,
            sku=f"dg{500 + i},dg{600 + i}",
            name=f"linha {i}",
            segment_id=folha_id,
            cost_kit1=Decimal("100"),
        )
        for i in range(30)
    )
    await db.commit()
    with _Contador() as depois:
        grade = await _grade(client)
    assert len(grade["products"]) == 35
    assert da_cor(depois.sqls) == da_cor(antes.sqls), (antes.sqls, depois.sqls)


async def test_cor_da_linha_pura(db: AsyncSession, cena):
    leitor = await pc.carregar_leitor(db)
    linha = cor_da_linha(leitor, "dg004, DG002.sp ,dg101,dg004")
    # Peças como `pecas_da_linha` (minúsculas, sem repetir), na ordem da coluna Código.
    assert linha.por_codigo == (("dg002.sp", "Preto"), ("dg004", "Cinza"), ("dg101", None))
    assert linha.cores == ("Cinza", "Preto")
    # Código que não serve de chave (só a tag): sem cor.
    assert cor_da_linha(leitor, ".ra").por_codigo == ((".ra", None),)
    assert cor_da_linha(leitor, "").cores == ()
    assert cor_da_linha(leitor, None).por_codigo == ()
