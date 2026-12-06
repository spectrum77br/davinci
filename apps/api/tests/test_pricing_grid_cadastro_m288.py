"""M-288 (02/12/2026): o GET /api/pricing/grid ganha Produto modelo, Categoria de venda e (só
administrador) Condição de venda por linha, e as listas de Cadastros do departamento.

- Por linha: `modelo_nomes` (o Produto modelo das peças, pela chave `sku_base`, sem repetir, A–Z
  com o número na ordem), `modelo_codigos` (cada peça na ordem de `condicao_codigos`) e
  `categoria_venda` (o NOME do `segment_id` da linha, mesmo inativa; nunca pela posição).
- Só administrador: `condicao_venda_resumos`, `condicao_venda_codigos` e `condicao_venda_piso`
  (o MAIOR piso das peças que valem, número em %), com as funções do Estoque; os outros recebem
  [] e None e a condição nem é lida.
- Na resposta, com departamento: `modelos_cadastrados`, `kits_cadastrados` (só administrador) do
  centro de custo do departamento e `categorias_venda_cadastradas` (as ativas).
- Até 4 consultas por chamada (as mesmas com 1 e 50 linhas), cada uma num savepoint: a que falha
  deixa os campos dela vazios, vai para o registro e a grade responde.
- Nada do que o /grid já mandava muda (preço, células, contas, ordem das linhas, Condição M-195).
Só dados FALSOS; nenhuma rede.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.testing import capture_logs

import app.db as _db
from app.models import (
    CentroCusto,
    PricingAccount,
    PricingPlatform,
    PricingProduct,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoCondicaoEspecial,
    ProdutoRegra,
    Segment,
    User,
    UserRole,
)
from app.models.produto_cadastro import CHAVE_COMPOSICAO, CHAVE_MODELO, CHAVE_TAG_ENVIO
from app.services.pricing import cadastro_linha as cl
from tests.conftest import TEST_SCHEMA

pytestmark = pytest.mark.asyncio

TAGS = (".cd", ".ci", ".pi", ".ra", ".sa", ".sp")
SO_VE_TABELA = {"tabela_precos": {"view": True, "edit": False, "delete": False}}
CAMPOS_NOVOS_LINHA = (
    "modelo_nomes",
    "modelo_codigos",
    "categoria_venda",
    "condicao_venda_resumos",
    "condicao_venda_codigos",
    "condicao_venda_piso",
)
CAMPOS_NOVOS_GRADE = ("modelos_cadastrados", "kits_cadastrados", "categorias_venda_cadastradas")


def _dm(d) -> str:
    return d.strftime("%d/%m")


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user):
    """Celular, Eletro e Mala (raiz + categorias de venda + centro de custo de cada um) e um centro
    "Brinquedos" sem raiz com kits próprios. Celular: categorias regular (0), Salvado (1, INATIVA,
    no meio), Robusto (2) e Óculos (3); kits Kit 10, Kit 2 e Kit 1 (fora de ordem); modelo X1.
    Mala: modelos M2 Lisa, M10 Grande, M1 Listrada e ME1 Executivo; nenhum kit. Eletro: nada.
    As condições especiais das peças do Celular: vigentes (pisos 5%, 8%, 0, sem piso), vencida e
    futura."""
    admin = await make_user(role=UserRole.ADMIN)
    equipe = await make_user(permissions=SO_VE_TABELA)
    equipe.sales_teams = [101]
    hoje = cl.hoje_sp()

    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    composicao = ProdutoCadastroTipo(nome="Composição", chave=CHAVE_COMPOSICAO)
    modelo = ProdutoCadastroTipo(nome="Modelo", chave=CHAVE_MODELO)
    db.add_all([tag, composicao, modelo])
    raizes = {
        slug: Segment(name=nome, slug=slug, sort_order=i)
        for i, (slug, nome) in enumerate(
            (("celular", "Celular"), ("eletro", "Eletro"), ("mala", "Mala"))
        )
    }
    db.add_all(raizes.values())
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tag.id, nome=t) for t in TAGS)

    def folha(raiz: str, nome: str, ordem: int, ativa: bool = True) -> Segment:
        return Segment(
            name=nome,
            slug=f"{raiz}-{ordem}",
            sort_order=ordem,
            parent_id=raizes[raiz].id,
            active=ativa,
        )

    cat = {
        "regular": folha("celular", "regular", 0),
        "Salvado": folha("celular", "Salvado", 1, ativa=False),
        "Robusto": folha("celular", "Robusto", 2),
        "Óculos": folha("celular", "Óculos", 3),
        "eletro geral": folha("eletro", "eletro geral", 0),
        "mala bordo": folha("mala", "mala bordo", 0),
        "frasqueira": folha("mala", "frasqueira", 1),
    }
    centros = {
        slug: CentroCusto(nome=raizes[slug].name, segment_id=raizes[slug].id, fixo=True)
        for slug in raizes
    }
    brinquedos = CentroCusto(nome="Brinquedos")
    db.add_all([*cat.values(), *centros.values(), brinquedos])
    await db.flush()

    def cadastro(tipo: ProdutoCadastroTipo, nome: str, centro: CentroCusto) -> ProdutoCadastro:
        return ProdutoCadastro(tipo_id=tipo.id, nome=nome, centro_custo_id=centro.id)

    kits = [cadastro(composicao, n, centros["celular"]) for n in ("Kit 10", "Kit 2", "Kit 1")]
    kits += [cadastro(composicao, n, brinquedos) for n in ("Kit 1", "Kit 3")]
    modelos = {
        n: cadastro(modelo, n, centros["mala"])
        for n in ("M2 Lisa", "M10 Grande", "M1 Listrada", "ME1 Executivo")
    }
    modelos["X1"] = cadastro(modelo, "X1", centros["celular"])
    db.add_all([*kits, *modelos.values()])
    await db.flush()

    # O Produto modelo de cada peça, pela chave (sem a tag de envio): b002.12.sp → b002.12.
    db.add_all(
        ProdutoRegra(sku_base=b, produto_modelo_id=modelos[m].id)
        for b, m in (
            ("b001.12", "M1 Listrada"),
            ("b002.12", "M2 Lisa"),
            ("b004.12", "M1 Listrada"),
            ("b005.12", "M1 Listrada"),
            ("f001", "M10 Grande"),
            ("dg019+a020", "X1"),
        )
    )
    # A condição de venda (o Estoque grava pela chave também).
    d = timedelta

    def cond(base: str, de, ate, piso: str | None) -> ProdutoCondicaoEspecial:
        return ProdutoCondicaoEspecial(
            sku_base=base,
            pedido_de=de,
            pedido_ate=ate,
            piso=None if piso is None else Decimal(piso),
        )

    db.add_all(
        [
            cond("dg019", hoje - d(3), hoje + d(10), "0.05"),
            cond("dg020", hoje - d(1), hoje + d(20), "0.08"),
            cond("dg031", hoje - d(30), hoje - d(1), "0.20"),  # vencida
            cond("dg032", hoje + d(5), hoje + d(10), "0.10"),  # futura (vale, como no Estoque)
            cond("dg033", hoje, hoje, None),  # sem piso, só hoje
            cond("dg034", hoje - d(2), hoje + d(2), "0"),  # piso 0
            cond("dg035", hoje - d(2), hoje + d(2), None),
            cond("dg036", hoje - d(2), hoje + d(7), "0.05"),
            cond("dg037", hoje - d(2), hoje + d(7), "0.05"),  # mesmo resumo
            cond("dg019+a020", hoje - d(1), hoje + d(1), "-0.125"),  # o kit tem a sua
        ]
    )

    def linha(nome: str, sku: str, categoria: str | None) -> PricingProduct:
        return PricingProduct(
            user_id=admin.id,
            sku=sku,
            name=nome,
            # `segment_id` é obrigatório: "sem categoria" = a linha na RAIZ (não é categoria de
            # venda; a lista do Produtos 2 também mostra vazia).
            segment_id=cat[categoria].id if categoria else raizes["celular"].id,
            cost_kit1=Decimal("100"),
        )

    linhas = [
        linha("robusto 2 peças", "dg019.ra,dg020", "Robusto"),
        linha("salvado inativa", "dg030", "Salvado"),
        linha("regular vencida", "dg031", "regular"),
        linha("futura", "dg032", "Óculos"),
        linha("sem piso", "dg033", "regular"),
        linha("piso zero", "dg034,dg035", "regular"),
        linha("mesmo resumo", "dg036,dg037", "regular"),
        linha("kit", "dg019.ra+a020.ra", "Robusto"),
        linha("ABS 12", "b001.12, B002.12.sp ,b003.12,b001.12", "mala bordo"),
        linha("ABS 24 sem modelo", "b009.24", "mala bordo"),
        linha("duas peças mesmo modelo", "b004.12,b005.12", "mala bordo"),
        linha("frasqueira", "f001", "frasqueira"),
        linha("airfryer", "uaf001m1", "eletro geral"),
        linha("sem categoria", "zz001", None),
    ]
    db.add_all(linhas)
    db.add(
        PricingAccount(
            user_id=admin.id,
            name="kia",
            platform=PricingPlatform.AMAZON,
            segment_id=raizes["celular"].id,
            commission=Decimal("0.15"),
            margin1=Decimal("0.20"),
        )
    )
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
    return SimpleNamespace(
        admin=admin, equipe=equipe, hoje=hoje, cat=cat, raizes=raizes, modelos=modelos
    )


async def _grade(client: AsyncClient, department: str | None = "celular") -> dict:
    params = {"department": department} if department else {}
    r = await client.get("/api/pricing/grid", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def _por_nome(grade: dict) -> dict[str, dict]:
    return {p["name"]: p for p in grade["products"]}


class _Contador:
    """Os comandos SQL da chamada (texto e parâmetros)."""

    def __init__(self) -> None:
        self.sqls: list[tuple[str, object]] = []

    def __enter__(self):
        event.listen(_db.engine.sync_engine, "before_cursor_execute", self._conta)
        return self

    def __exit__(self, *exc):
        event.remove(_db.engine.sync_engine, "before_cursor_execute", self._conta)

    def _conta(self, _conn, _cur, sql, params, *args, **kwargs) -> None:
        self.sqls.append((sql, params))

    def com(self, *marcas: str) -> list[str]:
        return [s for s, _ in self.sqls if any(m in s for m in marcas)]


# ============================================================ por linha


async def test_produto_modelo_das_pecas_pela_chave(
    client: AsyncClient, auth_as: Callable[[User | None], None], cena
):
    auth_as(cena.admin)
    grade = await _grade(client, "mala")
    p = _por_nome(grade)
    abs12 = p["ABS 12"]
    # Peças como `pecas_da_linha` (minúsculas, sem repetir); b002.12.sp pela chave b002.12.
    assert abs12["modelo_nomes"] == ["M1 Listrada", "M2 Lisa"]
    assert abs12["modelo_codigos"] == [
        {"codigo": "b001.12", "nomes": ["M1 Listrada"]},
        {"codigo": "b002.12.sp", "nomes": ["M2 Lisa"]},
        {"codigo": "b003.12", "nomes": []},
    ]
    # A mesma ordem de peças da Condição (M-195).
    assert [c["codigo"] for c in abs12["modelo_codigos"]] == [
        c["codigo"] for c in abs12["condicao_codigos"]
    ]
    sem = p["ABS 24 sem modelo"]
    assert (sem["modelo_nomes"], sem["modelo_codigos"]) == (
        [],
        [{"codigo": "b009.24", "nomes": []}],
    )
    assert p["duas peças mesmo modelo"]["modelo_nomes"] == ["M1 Listrada"], "sem repetir"
    assert p["frasqueira"]["modelo_nomes"] == ["M10 Grande"]
    # Celular: o kit tem a chave dele (dg019+a020).
    cel = _por_nome(await _grade(client, "celular"))
    assert cel["kit"]["modelo_codigos"] == [{"codigo": "dg019.ra+a020.ra", "nomes": ["X1"]}]
    assert cel["robusto 2 peças"]["modelo_nomes"] == []


async def test_categoria_de_venda_pelo_id_mesmo_inativa(
    client: AsyncClient, auth_as: Callable[[User | None], None], cena
):
    auth_as(cena.admin)
    p = _por_nome(await _grade(client, "celular"))
    # A inativa no meio (posição 1) não empurra as outras: cada linha pelo id do segmento.
    assert p["salvado inativa"]["categoria_venda"] == "Salvado"
    assert p["robusto 2 peças"]["categoria_venda"] == "Robusto"
    assert p["futura"]["categoria_venda"] == "Óculos"
    assert p["regular vencida"]["categoria_venda"] == "regular"
    # O que já vinha (a posição) não mudou.
    assert p["robusto 2 peças"]["product_type"] == 3
    # Sem departamento: todas as linhas; a sem categoria sai None.
    todas = _por_nome(await _grade(client, None))
    assert todas["sem categoria"]["categoria_venda"] is None
    assert todas["airfryer"]["categoria_venda"] == "eletro geral"
    assert todas["frasqueira"]["categoria_venda"] == "frasqueira"


async def test_condicao_de_venda_do_administrador(
    client: AsyncClient, auth_as: Callable[[User | None], None], cena
):
    auth_as(cena.admin)
    p = _por_nome(await _grade(client, "celular"))
    h = cena.hoje
    duas = p["robusto 2 peças"]
    r19 = f"até {_dm(h + timedelta(10))} · piso 5%"
    r20 = f"até {_dm(h + timedelta(20))} · piso 8%"
    assert duas["condicao_venda_resumos"] == [r19, r20], "na ordem das peças"
    assert duas["condicao_venda_codigos"] == [
        {"codigo": "dg019.ra", "resumo": r19},
        {"codigo": "dg020", "resumo": r20},
    ]
    # O MAIOR piso, número JSON em %.
    assert duas["condicao_venda_piso"] == 8
    assert isinstance(duas["condicao_venda_piso"], (int, float))
    # Vencida: nada.
    venc = p["regular vencida"]
    assert (
        venc["condicao_venda_resumos"],
        venc["condicao_venda_codigos"],
        venc["condicao_venda_piso"],
    ) == ([], [], None)
    # Futura: vale, como no Estoque ("05/12 a 10/12 · piso 10%").
    fut = p["futura"]
    resumo_fut = f"{_dm(h + timedelta(5))} a {_dm(h + timedelta(10))} · piso 10%"
    assert fut["condicao_venda_resumos"] == [resumo_fut]
    assert fut["condicao_venda_piso"] == 10
    # Sem piso: o resumo, piso None.
    sem = p["sem piso"]
    assert sem["condicao_venda_resumos"] == [f"até {_dm(h)} · sem piso"]
    assert sem["condicao_venda_piso"] is None
    # Piso 0 é piso (a outra peça sem piso não conta).
    zero = p["piso zero"]
    assert zero["condicao_venda_piso"] == 0 and zero["condicao_venda_piso"] is not None
    assert len(zero["condicao_venda_codigos"]) == 2
    # O mesmo resumo em duas peças: um só na lista, cada código com o seu.
    mesmo = p["mesmo resumo"]
    assert mesmo["condicao_venda_resumos"] == [f"até {_dm(h + timedelta(7))} · piso 5%"]
    assert [c["codigo"] for c in mesmo["condicao_venda_codigos"]] == ["dg036", "dg037"]
    # O kit tem a sua (piso negativo).
    assert p["kit"]["condicao_venda_piso"] == -12.5
    assert p["kit"]["condicao_venda_resumos"] == [f"até {_dm(h + timedelta(1))} · piso -12,5%"]
    # Linha sem condição gravada.
    assert p["salvado inativa"]["condicao_venda_resumos"] == []
    assert p["salvado inativa"]["condicao_venda_piso"] is None


async def test_cada_codigo_igual_ao_estoque(
    client: AsyncClient, auth_as: Callable[[User | None], None], cena
):
    """O modelo e o resumo de cada código saem iguais à lista do Estoque (Produtos 2)."""
    auth_as(cena.admin)
    produtos = (await _grade(client, "celular"))["products"]
    produtos += (await _grade(client, "mala"))["products"]
    codigos = sorted({c["codigo"] for p in produtos for c in p["modelo_codigos"]})
    r = await client.post(
        "/api/produto-regras/lista", json={"produtos": [{"sku": c} for c in codigos]}
    )
    assert r.status_code == 200, r.text
    lista = r.json()["produtos"]
    for p in produtos:
        vigentes = {c["codigo"]: c["resumo"] for c in p["condicao_venda_codigos"]}
        for c in p["modelo_codigos"]:
            estoque = lista[c["codigo"]]
            esperado = [estoque["produto_modelo"]] if estoque["produto_modelo"] else []
            assert c["nomes"] == esperado, c
            if estoque["condicao_vigente"]:
                assert vigentes[c["codigo"]] == estoque["condicao_resumo"], c
            else:
                assert c["codigo"] not in vigentes, c


# ============================================================ administrador × equipe


async def test_equipe_recebe_vazio_e_nem_le_a_condicao_nem_os_kits(
    client: AsyncClient, auth_as: Callable[[User | None], None], cena
):
    auth_as(cena.admin)
    adm = await _grade(client, "celular")
    auth_as(cena.equipe)
    with _Contador() as cont:
        eq = await _grade(client, "celular")
    assert eq["kits_cadastrados"] == []
    assert eq["modelos_cadastrados"] == adm["modelos_cadastrados"] == ["X1"]
    assert eq["categorias_venda_cadastradas"] == adm["categorias_venda_cadastradas"]
    pa, pe = _por_nome(adm), _por_nome(eq)
    assert pa["robusto 2 peças"]["condicao_venda_piso"] == 8  # está gravada
    for nome, linha in pe.items():
        assert linha["condicao_venda_resumos"] == [], nome
        assert linha["condicao_venda_codigos"] == [], nome
        assert linha["condicao_venda_piso"] is None, nome
        # O resto é o mesmo do administrador.
        for campo in ("modelo_nomes", "modelo_codigos", "categoria_venda", "condicao_nomes"):
            assert linha[campo] == pa[nome][campo], (nome, campo)
    # Nem lidos: nenhuma consulta às condições e a dos cadastros só pede o tipo 'modelo'.
    assert cont.com("produto_condicoes_especiais") == []
    # A dos cadastros do centro (M-528: a leitura dos centros da tela Vendas também cita a tabela).
    params = [p for s, p in cont.sqls if "produto_cadastros.centro_custo_id" in s]
    assert len(params) == 1
    assert CHAVE_COMPOSICAO not in str(params[0]) and CHAVE_MODELO in str(params[0])


# ============================================================ listas da grade


async def test_listas_dos_tres_departamentos(
    client: AsyncClient, auth_as: Callable[[User | None], None], cena
):
    auth_as(cena.admin)
    cel = await _grade(client, "celular")
    # A–Z sem olhar maiúscula/acento e com o número na ordem; "Kit 1"/"Kit 3" de Brinquedos não
    # entram; a categoria inativa não entra.
    assert cel["kits_cadastrados"] == ["Kit 1", "Kit 2", "Kit 10"]
    assert cel["modelos_cadastrados"] == ["X1"]
    assert cel["categorias_venda_cadastradas"] == ["Óculos", "regular", "Robusto"]
    ele = await _grade(client, "eletro")
    assert (ele["kits_cadastrados"], ele["modelos_cadastrados"]) == ([], [])
    assert ele["categorias_venda_cadastradas"] == ["eletro geral"]
    assert _por_nome(ele)["airfryer"]["modelo_nomes"] == []
    mala = await _grade(client, "mala")
    assert mala["kits_cadastrados"] == []
    assert mala["modelos_cadastrados"] == ["M1 Listrada", "M2 Lisa", "M10 Grande", "ME1 Executivo"]
    assert mala["categorias_venda_cadastradas"] == ["frasqueira", "mala bordo"]
    # Sem departamento: as listas gerais vazias; as linhas com os campos.
    todas = await _grade(client, None)
    for campo in CAMPOS_NOVOS_GRADE:
        assert todas[campo] == [], campo
    assert _por_nome(todas)["ABS 12"]["modelo_nomes"] == ["M1 Listrada", "M2 Lisa"]


async def test_departamento_sem_centro_de_custo(
    client: AsyncClient, auth_as: Callable[[User | None], None], cena, db: AsyncSession
):
    """Sem centro apontando para a raiz: modelos e kits [] (as categorias continuam)."""
    await db.execute(
        text(f'UPDATE "{TEST_SCHEMA}".centros_custo SET segment_id = NULL WHERE nome = :n'),  # noqa: S608
        {"n": "Celular"},
    )
    await db.commit()
    auth_as(cena.admin)
    cel = await _grade(client, "celular")
    assert (cel["kits_cadastrados"], cel["modelos_cadastrados"]) == ([], [])
    assert cel["categorias_venda_cadastradas"] == ["Óculos", "regular", "Robusto"]
    # O modelo da linha é o do produto (não depende do centro).
    assert _por_nome(cel)["kit"]["modelo_nomes"] == ["X1"]


# ============================================================ nada mais muda


async def test_o_resto_da_grade_nao_muda(
    client: AsyncClient, auth_as: Callable[[User | None], None], cena, db: AsyncSession
):
    """Sem nenhum modelo/condição gravado ou com eles: contas, células, ordem das linhas e os
    campos de antes iguais."""
    auth_as(cena.admin)
    com = await _grade(client, "celular")
    await db.execute(text(f'DELETE FROM "{TEST_SCHEMA}".produto_condicoes_especiais'))  # noqa: S608
    await db.execute(text(f'DELETE FROM "{TEST_SCHEMA}".produto_regras'))  # noqa: S608
    await db.commit()
    sem = await _grade(client, "celular")
    assert com["accounts"] == sem["accounts"]
    assert com["cells"] == sem["cells"]
    assert any(c["price"] is not None for c in com["cells"])
    assert [p["id"] for p in com["products"]] == [p["id"] for p in sem["products"]]
    assert com["condicoes_cadastradas"] == sem["condicoes_cadastradas"]

    def antigos(p: dict) -> dict:
        return {k: v for k, v in p.items() if k not in CAMPOS_NOVOS_LINHA}

    assert [antigos(p) for p in com["products"]] == [antigos(p) for p in sem["products"]]
    # Sem valor: [] nas listas e None no piso (a categoria é da linha, continua).
    k = _por_nome(sem)["kit"]
    assert (k["modelo_nomes"], k["condicao_venda_resumos"], k["condicao_venda_piso"]) == (
        [],
        [],
        None,
    )


# ============================================================ leitura


async def test_mesmas_consultas_com_1_e_50_linhas(
    client: AsyncClient, auth_as: Callable[[User | None], None], cena, db: AsyncSession
):
    auth_as(cena.admin)
    # As 4 leituras da M-288: modelos das peças, condições das peças, cadastros do centro e
    # categorias ativas (o `_segment_index` também lê `segments.active`, mas sem o IS true). Os
    # cadastros do centro pela ligação deles (a M-528 lê `centros_custo` à parte, na mesma conta).
    novas = (
        "produto_regras.produto_modelo_id",
        "produto_condicoes_especiais",
        "produto_cadastros.centro_custo_id",
        "segments.active IS true",
    )
    with _Contador() as antes:
        grade = await _grade(client, "eletro")
    assert len(grade["products"]) == 1
    folha_id = cena.cat["eletro geral"].id
    modelo_id = cena.modelos["X1"].id
    db.add_all(
        PricingProduct(
            user_id=cena.admin.id,
            sku=f"ue{100 + i},ue{200 + i}",
            name=f"linha {i}",
            segment_id=folha_id,
            cost_kit1=Decimal("100"),
        )
        for i in range(49)
    )
    db.add_all(
        ProdutoRegra(sku_base=f"ue{100 + i}", produto_modelo_id=modelo_id) for i in range(49)
    )
    db.add_all(
        ProdutoCondicaoEspecial(
            sku_base=f"ue{200 + i}",
            pedido_de=cena.hoje,
            pedido_ate=cena.hoje,
            piso=Decimal("0.03"),
        )
        for i in range(49)
    )
    await db.commit()
    with _Contador() as depois:
        grade = await _grade(client, "eletro")
    assert len(grade["products"]) == 50
    assert _por_nome(grade)["linha 7"]["modelo_nomes"] == ["X1"]
    assert _por_nome(grade)["linha 7"]["condicao_venda_piso"] == 3
    assert len(antes.com(*novas)) == len(depois.com(*novas)) == 4, depois.com(*novas)
    assert len(antes.sqls) == len(depois.sqls)


async def test_leitura_que_falha_nao_derruba_a_grade(
    client: AsyncClient,
    auth_as: Callable[[User | None], None],
    cena,
    monkeypatch: pytest.MonkeyPatch,
):
    """Erro de banco nos modelos e nos cadastros do centro: os campos delas vazios, erro no
    registro; a condição de venda (lida antes, noutro savepoint) e as categorias seguem."""

    async def quebra(session, *_args):
        await session.execute(text("SELECT 1/0"))

    monkeypatch.setattr(cl, "_modelos_das_pecas", quebra)
    monkeypatch.setattr(cl, "_cadastros_do_centro", quebra)
    auth_as(cena.admin)
    with capture_logs() as logs:
        grade = await _grade(client, "celular")
    p = _por_nome(grade)
    assert p["kit"]["modelo_nomes"] == [] and p["kit"]["modelo_codigos"] == [
        {"codigo": "dg019.ra+a020.ra", "nomes": []}
    ]
    assert (grade["kits_cadastrados"], grade["modelos_cadastrados"]) == ([], [])
    assert p["robusto 2 peças"]["condicao_venda_piso"] == 8
    assert grade["categorias_venda_cadastradas"] == ["Óculos", "regular", "Robusto"]
    assert p["kit"]["condicao_nomes"] == [] and grade["cells"]
    falhas = [e for e in logs if e["event"] == "pricing_grid_cadastro_falhou"]
    assert {e["leitura"] for e in falhas} == {"modelos_das_pecas", "cadastros_do_centro"}
    assert all(e["log_level"] == "error" for e in falhas)

    # Exceção do Python (não do banco) nas condições: idem.
    async def explode(*_args):
        raise RuntimeError("caiu")

    monkeypatch.setattr(cl, "_condicoes_das_pecas", explode)
    grade = await _grade(client, "celular")
    assert _por_nome(grade)["robusto 2 peças"]["condicao_venda_piso"] is None


# ============================================================ funções puras


def test_ordem_piso_e_categoria():
    assert cl.ordenar(["Kit 10", "kit 2", "Kit 1", None, " ", "Kit 2", "Kit 2"]) == [
        "Kit 1",
        "Kit 2",
        "kit 2",
        "Kit 10",
    ]
    assert cl.ordenar(["Robusto", "Óculos", "regular"]) == ["Óculos", "regular", "Robusto"]
    assert cl.piso_em_pct(Decimal("0.05")) == 5.0
    assert cl.piso_em_pct(Decimal("0.0825")) == 8.25
    assert cl.piso_em_pct(Decimal("0")) == 0.0
    assert cl.piso_em_pct(Decimal("-0.125")) == -12.5
    folha, raiz = object(), object()
    nomes = {1: "Robusto", 2: "Celular"}
    assert cl.categoria_da_linha(1, {1: folha}, nomes) == "Robusto"
    assert cl.categoria_da_linha(2, {1: raiz}, nomes) is None, "a raiz não é categoria de venda"
    assert cl.categoria_da_linha(None, {1: folha}, nomes) is None
