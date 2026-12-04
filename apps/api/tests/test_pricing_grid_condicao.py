"""M-195 (30/11/2026): coluna Condição na Tabela de Preços — o que o GET /api/pricing/grid manda.

- Cada linha ganha `condicao_nomes` (as condições de todas as peças de `pecas_da_linha`, sem
  repetir, A–Z) e `condicao_codigos` (cada peça, na ordem da linha, com as suas — a dica).
- A grade ganha `condicoes_cadastradas`: os nomes do tipo Condição de Cadastros › Produtos, A–Z
  (as opções do filtro do Layout).
- Cada código sai IGUAL ao Produtos 2 (POST /api/produto-regras/lista, `condicao_nomes`): só o
  campo; o título ("… AVULSO") não entra, porque a lista também não usa.
- Sem permissão nova: quem vê a Tabela (tabela_precos view) recebe, mesmo sem ver o Produtos 2.
- O leitor de sempre (`carregar_leitor`) continua com três consultas e a grade lê UMA vez.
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
    ProdutoRegraCondicao,
    Segment,
    User,
    UserRole,
)
from app.models.produto_cadastro import CHAVE_CONDICAO, CHAVE_COR, CHAVE_TAG_ENVIO
from app.services import produto_condicao as pc
from app.services.pricing.condicao_linha import condicao_da_linha, pecas_da_grade
from tests.conftest import TEST_SCHEMA

pytestmark = pytest.mark.asyncio

TAGS = (".cd", ".ci", ".pi", ".ra", ".sa", ".sp")
SO_VE_TABELA = {"tabela_precos": {"view": True, "edit": False, "delete": False}}


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user):
    """Celular com uma conta e cinco linhas; tipo Condição com Avulso, Novo, Salvado e "Vitrine"
    (criada na tela), criados fora de ordem (a resposta ordena A–Z)."""
    admin = await make_user(role=UserRole.ADMIN)
    leitor = await make_user(permissions=SO_VE_TABELA)
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    cor = ProdutoCadastroTipo(nome="Cor", chave=CHAVE_COR)
    tipo = ProdutoCadastroTipo(nome="Condição", chave=CHAVE_CONDICAO)
    db.add_all([tag, cor, tipo])
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tag.id, nome=t) for t in TAGS)
    cond = {n: ProdutoCadastro(tipo_id=tipo.id, nome=n) for n in ("Vitrine", "Salvado", "Novo")}
    cond["Avulso"] = ProdutoCadastro(tipo_id=tipo.id, nome="Avulso")
    preto = ProdutoCadastro(tipo_id=cor.id, nome="Preto")
    db.add_all([*cond.values(), preto])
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
        "c2": linha("dg1000,dg1033", "Oukitel C2 4.256 AVULSO"),
        "a17": linha("dg052", "uranyx A17 pro max 12.128"),
        "mista": linha("dg019, DG020 ,dg019,dg021", "linha de três códigos"),
        "titulo": linha("dg900", "Oukitel sem campo AVULSO"),
        "kit": linha("dg019.ra+a020.ra", "kit com acessório"),
    }
    db.add_all(linhas.values())
    await db.flush()
    # As condições pelo CAMPO (chave = código sem a tag, minúsculo), como a carga grava.
    marcar = [
        ("dg1000", "Avulso"),
        ("dg1033", "Avulso"),
        ("dg052", "Novo"),
        ("dg019", "Novo"),
        ("dg020", "Avulso"),
        ("dg020", "Vitrine"),
        ("dg019+a020", "Salvado"),
    ]
    db.add_all(ProdutoRegraCondicao(sku_base=b, condicao_id=cond[n].id) for b, n in marcar)
    await db.commit()
    # A lista do Produtos 2 lê as variantes da Tabela de Preços para a margem herdada.
    await db.execute(
        text(
            f'CREATE TABLE IF NOT EXISTS "{TEST_SCHEMA}".pricing_product_variant ('
            " pricing_product_id uuid NOT NULL, segment_id uuid, variant_norm text NOT NULL,"
            " vlen int NOT NULL)"
        )
    )
    await db.execute(text(f'DELETE FROM "{TEST_SCHEMA}".pricing_product_variant'))  # noqa: S608
    await db.commit()
    return SimpleNamespace(admin=admin, leitor=leitor, linhas=linhas, cond=cond, folha=folha)


async def _grade(client: AsyncClient) -> dict:
    r = await client.get("/api/pricing/grid", params={"department": "celular"})
    assert r.status_code == 200, r.text
    return r.json()


def _por_nome(grade: dict) -> dict[str, dict]:
    return {p["name"]: p for p in grade["products"]}


async def test_grade_traz_a_condicao_de_cada_linha_e_de_cada_codigo(
    client: AsyncClient, auth_as: Callable[[User | None], None], cena
):
    auth_as(cena.admin)
    grade = await _grade(client)
    assert grade["condicoes_cadastradas"] == ["Avulso", "Novo", "Salvado", "Vitrine"]
    p = _por_nome(grade)
    c2 = p["Oukitel C2 4.256 AVULSO"]
    assert c2["condicao_nomes"] == ["Avulso"], "sem repetir"
    assert c2["condicao_codigos"] == [
        {"codigo": "dg1000", "nomes": ["Avulso"]},
        {"codigo": "dg1033", "nomes": ["Avulso"]},
    ]
    assert p["uranyx A17 pro max 12.128"]["condicao_nomes"] == ["Novo"]
    # Peças com espaço/maiúscula e repetidas: como `pecas_da_linha` (minúsculas, sem repetir).
    mista = p["linha de três códigos"]
    assert mista["condicao_nomes"] == ["Avulso", "Novo", "Vitrine"], "soma das peças, A–Z"
    assert mista["condicao_codigos"] == [
        {"codigo": "dg019", "nomes": ["Novo"]},
        {"codigo": "dg020", "nomes": ["Avulso", "Vitrine"]},
        {"codigo": "dg021", "nomes": []},
    ]
    # O título "… AVULSO" sem nada no campo: sem condição (a lista do Produtos 2 também não lê).
    titulo = p["Oukitel sem campo AVULSO"]
    assert (titulo["condicao_nomes"], titulo["condicao_codigos"]) == (
        [],
        [{"codigo": "dg900", "nomes": []}],
    )
    # O kit tem a chave dele (sem as tags de cada peça).
    assert p["kit com acessório"]["condicao_nomes"] == ["Salvado"]
    # O resto da linha não mudou (só acrescentou).
    assert c2["sku"] == "dg1000,dg1033" and c2["department"] == "celular"


async def test_cada_codigo_igual_ao_produtos_2(
    client: AsyncClient, auth_as: Callable[[User | None], None], cena
):
    auth_as(cena.admin)
    grade = await _grade(client)
    codigos = sorted({c["codigo"] for p in grade["products"] for c in p["condicao_codigos"]})
    r = await client.post(
        "/api/produto-regras/lista", json={"produtos": [{"sku": c} for c in codigos]}
    )
    assert r.status_code == 200, r.text
    lista = r.json()["produtos"]
    for p in grade["products"]:
        for c in p["condicao_codigos"]:
            assert c["nomes"] == lista[c["codigo"]]["condicao_nomes"], c


async def test_quem_so_ve_a_tabela_recebe_sem_permissao_nova(
    client: AsyncClient, auth_as: Callable[[User | None], None], cena
):
    auth_as(cena.leitor)
    grade = await _grade(client)
    assert grade["condicoes_cadastradas"] == ["Avulso", "Novo", "Salvado", "Vitrine"]
    # As linhas (o escopo de sempre do /grid) vêm com a Condição, igual às do administrador.
    assert _por_nome(grade)["uranyx A17 pro max 12.128"]["condicao_nomes"] == ["Novo"]
    # O Produtos 2 continua fechado para ele (a Tabela não abriu a rota dele).
    r = await client.post("/api/produto-regras/lista", json={"produtos": [{"sku": "dg052"}]})
    assert r.status_code == 403


async def test_grade_le_a_condicao_uma_vez_nao_por_linha(
    client: AsyncClient, auth_as: Callable[[User | None], None], cena, db: AsyncSession
):
    """Mais linhas não fazem mais consultas: o leitor (3) + a lista do tipo (1), uma vez."""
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

    def da_condicao(sqls: list[str]) -> int:
        return sum("produto_regra_condicoes" in s or "produto_cadastro_tipos" in s for s in sqls)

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
    assert da_condicao(depois.sqls) == da_condicao(antes.sqls), (antes.sqls, depois.sqls)


async def test_leitor_nomes_e_a_linha_pura(db: AsyncSession, cena):
    leitor = await pc.carregar_leitor(db)
    # Pela chave: dg020.ra e dg020.sp são o mesmo produto.
    assert leitor.nomes("dg020.ra") == ("Avulso", "Vitrine") == leitor.nomes("DG020.sp")
    assert leitor.nomes("dg021") == ()
    assert leitor.condicoes("dg020") == frozenset(), "nenhuma das duas é de chave fixa (M-462)"
    assert await pc.nomes_das_condicoes(db) == ["Avulso", "Novo", "Salvado", "Vitrine"]
    linha = condicao_da_linha(leitor, "dg021,dg020,dg019")
    assert linha.nomes == ("Avulso", "Novo", "Vitrine")
    assert linha.codigos == (("dg021", ()), ("dg020", ("Avulso", "Vitrine")), ("dg019", ("Novo",)))
    # Código que não serve de chave (só a tag): sem condição, como a lista pula.
    assert condicao_da_linha(leitor, ".ra").codigos == ((".ra", ()),)
    assert condicao_da_linha(leitor, "").nomes == ()
    assert condicao_da_linha(leitor, None).codigos == ()
    assert pecas_da_grade(["dg019,dg020", "dg020", None, " DG021 "]) == ["dg019", "dg020", "dg021"]
