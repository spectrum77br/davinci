"""M-528 (06/12/2026): o GET /api/pricing/grid (tela Vendas) ganha, por linha, Código, as Dimensões
REAIS do cadastro (Comprimento, Largura, Altura, Peso), Certificado, Modelo do certificado,
Garantia (meses), Centro de custo e Categoria — e a grade, `cadastro_erp_lido`.

- `codigos`: os códigos do sku da linha (como estão guardados), A–Z com o número na ordem.
- Cada campo junta os códigos da linha: todos iguais → o valor, `divergente` False; diferem ou
  algum não tem → o valor que mais aparece (empate: o do primeiro código), `divergente` True e
  `diferentes` pronto para a dica ("dg115: sem medida"). Vazio = None; garantia 0 é 0.
- Medidas e Categoria vêm do cadastro do produto no ERP (o de verdade: erp_local.api.create_app
  numa base SQLite temporária, ligado por httpx.ASGITransport no lugar da rede interna, atrás do
  portão como na produção), numa chamada só; os códigos com tag (dg052.sp, dg052.ci) contam pela
  chave do produto; produto excluído e serviço ficam de fora.
- Leitura: 1 chamada ao ERP e o mesmo número de consultas com 1 e 50 linhas; ERP fora ou leitura
  que falha não derruba a grade.
- Nada do que o /grid já mandava muda (preço, células, contas, ordem e os campos de antes).
Só dados FALSOS; nenhuma rede.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from decimal import Decimal
from types import SimpleNamespace
from urllib.parse import urlsplit

import httpx
import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import delete, event, text
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.testing import capture_logs

import app.db as _db
from app.config import get_settings
from app.erp_local.api import create_app
from app.models import (
    CentroCusto,
    FinanceiroSuprimentos,
    FinanceiroSuprimentoSku,
    PricingAccount,
    PricingPlatform,
    PricingProduct,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    ProdutoSemCertificado,
    Segment,
    User,
    UserRole,
)
from app.models.produto_cadastro import CHAVE_TAG_ENVIO
from app.routers import pricing as pricing_router
from app.services.pricing import colunas_cadastro as cc

pytestmark = pytest.mark.asyncio

TAGS = (".cd", ".ci", ".pi", ".ra", ".sa", ".sp")
SO_VE_TABELA = {"tabela_precos": {"view": True, "edit": False, "delete": False}}
CAMPOS = (
    "comprimento_cm",
    "largura_cm",
    "altura_cm",
    "peso_kg",
    "certificado",
    "modelo_certificado",
    "garantia",
    "centro_custo",
    "categoria",
)
NOVOS = {"codigos", *CAMPOS}
FAMILIAS = ("dg052", "dg053", "dg054", "dg115", "dg060", "dg061", "dg062", "dg070", "dg071")
VAZIO = {"valor": None, "divergente": False, "diferentes": []}


def _medidas(comp: str, larg: str, alt: str, peso: str) -> dict[str, str]:
    """Como o ERP guarda (texto com 3 casas)."""
    return {"length_cm": comp, "width_cm": larg, "height_cm": alt, "gross_weight_kg": peso}


A17 = _medidas("20.000", "15.000", "8.000", "0.500")
# (sku, tipo, detalhes, categoria)
ERP_PRODUTOS = (
    # A17: dg052 em duas tags (contam juntas); dg053 com uma tag fora (vale a que mais aparece);
    # dg054 com uma tag EXCLUÍDA de medida estranha (não conta); dg115 sem medida.
    ("dg052.sp", "simple", A17, "Celular"),
    ("dg052.ci", "simple", A17, "Celular"),
    ("dg053.ci", "simple", _medidas("21.000", "15.000", "8.000", "0.500"), "Celular"),
    ("dg053.pi", "simple", A17, "Celular"),
    ("dg053.sp", "simple", A17, "Celular"),
    (
        "dg054.ra",
        "simple",
        {**_medidas("99.000", "99.000", "99.000", "9.000"), "status": "deleted"},
        "Insumos",
    ),
    ("dg054.sp", "simple", A17, "Celular"),
    ("dg115.sp", "simple", {}, "Celular"),
    # Fone: o peso de um difere.
    ("dg060.sp", "simple", _medidas("10.000", "5.000", "3.000", "0.450"), "Acessórios"),
    ("dg061.sp", "simple", _medidas("10.000", "5.000", "3.000", "0.500"), "Acessórios"),
    ("dg062.sp", "simple", _medidas("10.000", "5.000", "3.000", "0.500"), "Acessórios"),
    # Categoria e centro empatados (1 × 1): vale a do primeiro código.
    ("dg070.sp", "simple", {}, "Celular"),
    ("dg071.sp", "simple", {}, "Acessórios"),
    # Mala: tamanhos e o kit (com tag em cada peça).
    ("b113.20.sp", "simple", _medidas("28.000", "40.000", "58.000", "2.530"), "Mala"),
    ("b113.24.sp", "simple", _medidas("30.000", "45.000", "68.000", "3.100"), "Mala"),
    ("b113.9.sp", "simple", _medidas("20.000", "30.000", "40.000", "1.000"), "Mala"),
    (
        "b113.20.sp+a075.sp+bp012.sp",
        "kit",
        _medidas("30.000", "42.000", "60.000", "3.400"),
        "Mala Kit",
    ),
    # Eletro: só a 110 no cadastro.
    ("uaf001m1.110", "simple", _medidas("35.000", "30.000", "32.000", "5.200"), "Eletro"),
    # Fora da lista do ERP: serviço, e produto sem nada.
    ("frete.ci", "service", _medidas("1.000", "1.000", "1.000", "1.000"), "Insumos"),
    ("zz999.sp", "simple", {}, None),
)


def _host_do_erp() -> str:
    return urlsplit(get_settings().erp_interno_url).hostname or ""


@pytest.fixture
def erp(tmp_path, monkeypatch):
    """O ERP de verdade, atrás do portão como na produção, contando as chamadas."""
    monkeypatch.setenv("ERP_ALLOWED_HOSTS", _host_do_erp())
    monkeypatch.setenv("ERP_TRUST_PROXY", "1")
    app = create_app(tmp_path / "erp.sqlite3")
    base = app.state.erp
    categorias = sorted({c for *_, c in ERP_PRODUTOS if c})
    ids = {nome: f"c{i}" for i, nome in enumerate(categorias)}
    with base.connection() as db:
        for nome, cid in ids.items():
            db.execute(
                "INSERT INTO own_categories VALUES (?,NULL,?,'active',1,'{}','x')", (cid, nome)
            )
        for sku, tipo, detalhes, categoria in ERP_PRODUTOS:
            db.execute("INSERT INTO products VALUES (?,?,?,?)", (sku, f"Produto {sku}", tipo, "[]"))
            dados = {"status": "active", **detalhes}
            db.execute("INSERT INTO product_details VALUES (?,1,?,'x')", (sku, json.dumps(dados)))
            if categoria:
                db.execute(
                    "INSERT INTO own_product_categories VALUES (?,?,1,'x')", (sku, ids[categoria])
                )
        db.commit()
    transporte = httpx.ASGITransport(app=app)
    chamadas: list[httpx.Request] = []

    class Contando(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            chamadas.append(request)
            return await transporte.handle_async_request(request)

    monkeypatch.setattr(cc, "_TRANSPORTE_ERP", Contando())
    return SimpleNamespace(app=app, chamadas=chamadas)


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user):
    """Celular, Eletro e Mala (raiz + categoria de venda + centro de custo de cada um) e
    Brinquedos (raiz sem centro). Um centro "Acessórios" sem raiz, escolhido no dg071. Dois
    certificados: o do A17 (Anatel com número e modelo, pela coluna SKU) e o do fone (Inmetro sem
    número, gravado na linha; o dg061 desmarcado no cadastro)."""
    admin = await make_user(role=UserRole.ADMIN)
    equipe = await make_user(permissions=SO_VE_TABELA)
    equipe.sales_teams = [101]

    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    db.add(tag)
    raizes = {
        slug: Segment(name=nome, slug=slug, sort_order=i)
        for i, (slug, nome) in enumerate(
            (
                ("celular", "Celular"),
                ("eletro", "Eletro"),
                ("mala", "Mala"),
                ("brinquedos", "Brinquedos"),
            )
        )
    }
    db.add_all(raizes.values())
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tag.id, nome=t) for t in TAGS)
    cat = {
        nome: Segment(
            name=nome, slug=f"{raiz}-{i}", sort_order=i, parent_id=raizes[raiz].id, active=True
        )
        for i, (raiz, nome) in enumerate(
            (
                ("celular", "regular"),
                ("celular", "Salvado"),
                ("eletro", "eletro geral"),
                ("mala", "mala bordo"),
                ("brinquedos", "brinquedo geral"),
            )
        )
    }
    centros = {
        slug: CentroCusto(nome=raizes[slug].name, segment_id=raizes[slug].id, fixo=True)
        for slug in ("celular", "eletro", "mala")
    }
    acessorios = CentroCusto(nome="Acessórios")
    a17 = FinanceiroSuprimentos(
        produto="smartphone 4G", modelo="USM003", certificado="anatel", numero="07197-26-18234"
    )
    fone = FinanceiroSuprimentos(produto="fone", modelo="UFF001", certificado="inmetro")
    # A coluna SKU da Certificações não é limpa pelo conftest: as famílias desta cena saem antes
    # (e os certificados dela no fim, a coluna junto, em cascata).
    await db.execute(
        delete(FinanceiroSuprimentoSku).where(FinanceiroSuprimentoSku.sku.in_(FAMILIAS))
    )
    db.add_all([*cat.values(), *centros.values(), acessorios, a17, fone])
    await db.flush()
    db.add_all(
        FinanceiroSuprimentoSku(sku=s, suprimento_id=a17.id)
        for s in ("dg052", "dg053", "dg054", "dg115")
    )
    db.add(ProdutoSemCertificado(sku="dg061"))
    db.add_all(
        [
            ProdutoRegra(sku_base="dg071", centro_custo_id=acessorios.id, garantia_meses=6),
            # O certificado do fone não tem número: vale o modelo digitado no produto.
            ProdutoRegra(sku_base="dg062", modelo="M62X"),
        ]
    )

    def linha(nome: str, sku: str, categoria: str, **extra) -> PricingProduct:
        return PricingProduct(
            user_id=admin.id,
            sku=sku,
            name=nome,
            segment_id=cat[categoria].id,
            cost_kit1=Decimal("100"),
            **extra,
        )

    db.add_all(
        [
            linha("A17 Pro Max 12.128", "dg115,dg052,dg054,dg053", "regular", garantia_meses=12),
            linha(
                "fone três",
                "dg060,dg061,dg062",
                "regular",
                garantia_meses=0,
                certificacao_id=fone.id,
                model="M60",
            ),
            linha("centro diferente", "dg070,dg071", "Salvado"),
            linha("P8 Sinal 20", "b113.20", "mala bordo"),
            linha("P8 Sinal todos", "b113.24, B113.20 ,b113.9", "mala bordo"),
            linha("kit mala", "b113.20+a075+bp012", "mala bordo"),
            linha("airfryer", "uaf001m1.220,uaf001m1.110", "eletro geral"),
            linha("sem nada", "zz999", "brinquedo geral"),
        ]
    )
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
    yield SimpleNamespace(admin=admin, equipe=equipe, cat=cat)
    await db.rollback()
    await db.execute(
        delete(FinanceiroSuprimentos).where(FinanceiroSuprimentos.id.in_([a17.id, fone.id]))
    )
    await db.commit()


async def _grade(client: AsyncClient, department: str | None = "celular") -> dict:
    params = {"department": department} if department else {}
    r = await client.get("/api/pricing/grid", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def _por_nome(grade: dict) -> dict[str, dict]:
    return {p["name"]: p for p in grade["products"]}


def _campo(valor, *diferentes: str) -> dict:
    return {"valor": valor, "divergente": bool(diferentes), "diferentes": list(diferentes)}


# ============================================================ Código


async def test_codigos_em_ordem_com_o_numero_na_ordem(
    client: AsyncClient, auth_as: Callable[[User | None], None], cena, erp
):
    auth_as(cena.admin)
    cel = _por_nome(await _grade(client, "celular"))
    assert cel["A17 Pro Max 12.128"]["codigos"] == ["dg052", "dg053", "dg054", "dg115"]
    assert cel["centro diferente"]["codigos"] == ["dg070", "dg071"]
    mala = _por_nome(await _grade(client, "mala"))
    # Como guardados (minúsculas, sem espaços), o tamanho pelo número: 9 < 20 < 24.
    assert mala["P8 Sinal todos"]["codigos"] == ["b113.9", "b113.20", "b113.24"]
    assert mala["kit mala"]["codigos"] == ["b113.20+a075+bp012"]
    eletro = _por_nome(await _grade(client, "eletro"))
    assert eletro["airfryer"]["codigos"] == ["uaf001m1.110", "uaf001m1.220"]
    # O sku da linha não muda (só a lista nova é ordenada).
    assert cel["A17 Pro Max 12.128"]["sku"] == "dg115,dg052,dg054,dg053"


# ============================================================ medidas e categoria (ERP)


async def test_a17_medidas_divergentes_com_a_dica(
    client: AsyncClient, auth_as: Callable[[User | None], None], cena, erp
):
    """O teste do pedido: 20/15/8/0,50 em cinza com a dica "dg115: sem medida"; Certificado
    Anatel, Modelo USM003, Garantia 12, Centro Celular, Categoria Celular."""
    auth_as(cena.admin)
    grade = await _grade(client, "celular")
    assert grade["cadastro_erp_lido"] is True
    a17 = _por_nome(grade)["A17 Pro Max 12.128"]
    # dg052 em .sp e .ci contam juntos; o dg053.ci (21) perde para as outras tags (20); o
    # dg054.ra excluído (99) não conta.
    assert a17["comprimento_cm"] == _campo(20.0, "dg115: sem medida")
    assert a17["largura_cm"] == _campo(15.0, "dg115: sem medida")
    assert a17["altura_cm"] == _campo(8.0, "dg115: sem medida")
    assert a17["peso_kg"] == _campo(0.5, "dg115: sem medida")
    assert a17["certificado"] == _campo("Anatel")
    assert a17["modelo_certificado"] == _campo("USM003")
    assert a17["garantia"] == _campo(12)
    assert a17["centro_custo"] == _campo("Celular")
    assert a17["categoria"] == _campo("Celular")
    # Número JSON (a tela formata 0,50).
    assert isinstance(a17["peso_kg"]["valor"], float)


async def test_valor_igual_em_todos_e_valor_divergente(
    client: AsyncClient, auth_as: Callable[[User | None], None], cena, erp
):
    auth_as(cena.admin)
    mala = _por_nome(await _grade(client, "mala"))
    p8 = mala["P8 Sinal 20"]
    assert [p8[c] for c in ("comprimento_cm", "largura_cm", "altura_cm", "peso_kg")] == [
        _campo(28.0),
        _campo(40.0),
        _campo(58.0),
        _campo(2.53),
    ]
    assert p8["categoria"] == _campo("Mala") and p8["centro_custo"] == _campo("Mala")
    # Três tamanhos, três medidas: empate → o do primeiro código (b113.9), os outros na dica.
    todos = mala["P8 Sinal todos"]
    assert todos["comprimento_cm"] == _campo(20.0, "b113.20: 28", "b113.24: 30")
    assert todos["peso_kg"] == _campo(1.0, "b113.20: 2,53", "b113.24: 3,10")
    # O kit pela chave dele (cada peça sem a tag).
    kit = mala["kit mala"]
    assert kit["comprimento_cm"] == _campo(30.0) and kit["peso_kg"] == _campo(3.4)
    assert kit["categoria"] == _campo("Mala Kit")
    # Fone: um peso difere ("0,45" no formato brasileiro); o comprimento é igual nos três.
    fone = _por_nome(await _grade(client, "celular"))["fone três"]
    assert fone["peso_kg"] == _campo(0.5, "dg060: 0,45")
    assert fone["comprimento_cm"] == _campo(10.0)
    assert fone["categoria"] == _campo("Acessórios")


async def test_codigo_sem_medida_e_sem_categoria(
    client: AsyncClient, auth_as: Callable[[User | None], None], cena, erp
):
    auth_as(cena.admin)
    air = _por_nome(await _grade(client, "eletro"))["airfryer"]
    assert air["comprimento_cm"] == _campo(35.0, "uaf001m1.220: sem medida")
    assert air["peso_kg"] == _campo(5.2, "uaf001m1.220: sem medida")
    assert air["categoria"] == _campo("Eletro", "uaf001m1.220: sem categoria")
    assert air["centro_custo"] == _campo("Eletro"), "o do departamento, nos dois"


# ============================================================ certificado, garantia e centro


async def test_certificado_modelo_garantia_zero_e_centro_divergentes(
    client: AsyncClient, auth_as: Callable[[User | None], None], cena, erp
):
    auth_as(cena.admin)
    p = _por_nome(await _grade(client, "celular"))
    fone = p["fone três"]
    # O gravado na linha (Inmetro) vale para dg060/dg062; o dg061 desmarcado fica sem.
    assert fone["certificado"] == _campo("Inmetro", "dg061: sem certificado")
    # Sem número: o digitado (dg062) senão o da linha (dg060); sem certificado, vazio (dg061).
    assert fone["modelo_certificado"] == _campo("M60", "dg061: sem modelo", "dg062: M62X")
    # Garantia 0 é 0 (não é vazio) e não diverge.
    assert fone["garantia"] == _campo(0)
    assert fone["garantia"]["valor"] == 0 and fone["garantia"]["valor"] is not None
    # Centro escolhido no dg071 x o do departamento no dg070: empate → o do primeiro código.
    outro = p["centro diferente"]
    assert outro["centro_custo"] == _campo("Celular", "dg071: Acessórios")
    assert outro["categoria"] == _campo("Celular", "dg071: Acessórios")
    # Sem garantia na linha; a Garantia digitada no produto (M-525) vale para o dg071 e o dg070
    # fica sem: mostra 6, divergente.
    assert outro["garantia"]["valor"] == 6 and outro["garantia"]["divergente"] is True
    assert any("dg070" in d for d in outro["garantia"]["diferentes"])


async def test_vazio_e_null(client: AsyncClient, auth_as: Callable[[User | None], None], cena, erp):
    """Linha sem nada (nem medida, categoria, certificado, garantia, e um departamento que não é
    centro de custo): todos os campos None, nenhum divergente."""
    auth_as(cena.admin)
    sem = _por_nome(await _grade(client, "brinquedos"))["sem nada"]
    assert sem["codigos"] == ["zz999"]
    for campo in CAMPOS:
        assert sem[campo] == VAZIO, campo


async def test_equipe_recebe_os_mesmos_campos(
    client: AsyncClient, auth_as: Callable[[User | None], None], cena, erp
):
    auth_as(cena.admin)
    adm = _por_nome(await _grade(client, "celular"))
    auth_as(cena.equipe)
    eq = _por_nome(await _grade(client, "celular"))
    assert "A17 Pro Max 12.128" in eq
    for nome, linha in eq.items():
        for campo in NOVOS:
            assert linha[campo] == adm[nome][campo], (nome, campo)


# ============================================================ leitura


async def test_erp_fora_nao_derruba_a_grade(
    client: AsyncClient,
    auth_as: Callable[[User | None], None],
    cena,
    monkeypatch: pytest.MonkeyPatch,
):
    def fora(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    monkeypatch.setattr(cc, "_TRANSPORTE_ERP", httpx.MockTransport(fora))
    auth_as(cena.admin)
    with capture_logs() as logs:
        grade = await _grade(client, "celular")
    assert grade["cadastro_erp_lido"] is False
    a17 = _por_nome(grade)["A17 Pro Max 12.128"]
    for campo in ("comprimento_cm", "largura_cm", "altura_cm", "peso_kg", "categoria"):
        assert a17[campo] == VAZIO, campo
    # O resto não depende do ERP.
    assert a17["codigos"] == ["dg052", "dg053", "dg054", "dg115"]
    assert a17["certificado"] == _campo("Anatel")
    assert a17["garantia"] == _campo(12) and a17["centro_custo"] == _campo("Celular")
    assert grade["cells"]
    assert any(e["event"] == "pricing_grid_cadastro_erp_resposta" for e in logs)


async def test_leitura_que_falha_deixa_so_os_campos_dela_vazios(
    client: AsyncClient,
    auth_as: Callable[[User | None], None],
    cena,
    erp,
    monkeypatch: pytest.MonkeyPatch,
):
    async def quebra(session, *_args):
        await session.execute(text("SELECT 1/0"))

    monkeypatch.setattr(cc, "_regras", quebra)
    monkeypatch.setattr(cc, "carregar_ligacoes", quebra)
    auth_as(cena.admin)
    with capture_logs() as logs:
        grade = await _grade(client, "celular")
    p = _por_nome(grade)
    # Sem as regras: o centro escolhido some (fica o do departamento); sem as certificações: vazio.
    assert p["centro diferente"]["centro_custo"] == _campo("Celular")
    assert p["A17 Pro Max 12.128"]["certificado"] == VAZIO
    # O ERP e os centros seguem.
    assert p["A17 Pro Max 12.128"]["comprimento_cm"]["valor"] == 20.0
    assert p["A17 Pro Max 12.128"]["centro_custo"] == _campo("Celular")
    falhas = [e for e in logs if e["event"] == "pricing_grid_cadastro_falhou"]
    assert {e["leitura"] for e in falhas} == {"regras_dos_codigos", "certificacoes"}


async def test_uma_chamada_ao_erp_e_as_mesmas_consultas_com_1_e_50_linhas(
    client: AsyncClient,
    auth_as: Callable[[User | None], None],
    cena,
    erp,
    db: AsyncSession,
):
    auth_as(cena.admin)
    sqls: list[str] = []

    def conta(_conn, _cur, sql, *_a, **_kw) -> None:
        sqls.append(sql)

    motor = _db.engine.sync_engine
    event.listen(motor, "before_cursor_execute", conta)
    try:
        grade = await _grade(client, "eletro")
        antes, erp_antes = list(sqls), len(erp.chamadas)
        assert len(grade["products"]) == 1 and erp_antes == 1
        db.add_all(
            PricingProduct(
                user_id=cena.admin.id,
                sku=f"ue{100 + i},ue{200 + i}",
                name=f"linha {i}",
                segment_id=cena.cat["eletro geral"].id,
                cost_kit1=Decimal("100"),
            )
            for i in range(49)
        )
        db.add_all(ProdutoRegra(sku_base=f"ue{100 + i}", modelo=f"M{i}") for i in range(49))
        await db.commit()
        sqls.clear()
        grade = await _grade(client, "eletro")
        depois = list(sqls)
    finally:
        event.remove(motor, "before_cursor_execute", conta)
    assert len(grade["products"]) == 50
    assert len(erp.chamadas) == 2, "uma chamada por grade"
    assert len(antes) == len(depois)
    # A chamada: a rota só de leitura, como uma pessoa comum.
    pedido = erp.chamadas[-1]
    assert pedido.method == "GET" and pedido.url.path == cc.ROTA_ERP
    assert pedido.headers["X-ERP-Role"] == "user"


async def test_a_rota_do_erp(erp):
    """Só leitura; fora o serviço, o excluído e o produto sem medida nem categoria; as medidas
    como o ERP guarda (texto)."""
    transporte = httpx.ASGITransport(app=erp.app)
    async with httpx.AsyncClient(
        transport=transporte, base_url=get_settings().erp_interno_url
    ) as c:
        r = await c.get(cc.ROTA_ERP, headers={"X-ERP-Actor": cc.ATOR_ERP, "X-ERP-Role": "user"})
        sem_quem = await c.get(cc.ROTA_ERP)
    assert r.status_code == 200, r.text
    assert sem_quem.status_code == 403, "atrás do portão, como na produção"
    por_sku = {p["sku"]: p for p in r.json()["produtos"]}
    assert "frete.ci" not in por_sku and "dg054.ra" not in por_sku and "zz999.sp" not in por_sku
    assert por_sku["dg052.sp"] == {"sku": "dg052.sp", **A17, "categoria": "Celular"}
    assert por_sku["dg115.sp"] == {
        "sku": "dg115.sp",
        "length_cm": None,
        "width_cm": None,
        "height_cm": None,
        "gross_weight_kg": None,
        "categoria": "Celular",
    }
    assert por_sku["b113.20.sp+a075.sp+bp012.sp"]["categoria"] == "Mala Kit"
    assert list(por_sku) == sorted(por_sku), "em ordem de código"


# ============================================================ nada mais muda


async def test_os_campos_de_hoje_nao_mudam(
    client: AsyncClient,
    auth_as: Callable[[User | None], None],
    cena,
    erp,
    monkeypatch: pytest.MonkeyPatch,
):
    """Com as colunas novas lidas ou sem nada lido: contas, células, ordem das linhas, as listas
    e todos os campos de antes de cada linha iguais."""
    auth_as(cena.admin)
    com = await _grade(client, None)

    async def nada(_session, _pecas, *, tags):
        return cc.LeitorColunas(tags=tuple(tags))

    monkeypatch.setattr(pricing_router, "carregar_colunas", nada)
    sem = await _grade(client, None)
    assert com["accounts"] == sem["accounts"]
    assert com["cells"] == sem["cells"]
    assert any(c["price"] is not None for c in com["cells"])
    assert [p["id"] for p in com["products"]] == [p["id"] for p in sem["products"]]
    for lista in (
        "condicoes_cadastradas",
        "modelos_cadastrados",
        "kits_cadastrados",
        "categorias_venda_cadastradas",
    ):
        assert com[lista] == sem[lista], lista
    for a, b in zip(com["products"], sem["products"], strict=True):
        assert NOVOS <= set(a)
        assert {k: v for k, v in a.items() if k not in NOVOS} == {
            k: v for k, v in b.items() if k not in NOVOS
        }, a["name"]
    p = _por_nome(com)
    # A Garantia (meses) da linha e a Categoria de venda continuam como eram.
    assert p["A17 Pro Max 12.128"]["garantia_meses"] == 12
    assert p["fone três"]["garantia_meses"] == 0
    assert p["A17 Pro Max 12.128"]["categoria_venda"] == "regular"
    assert p["centro diferente"]["categoria_venda"] == "Salvado"


# ============================================================ funções puras


def test_numero_brasileiro_e_a_regra_do_valor_mais_comum():
    assert cc.numero_br(Decimal("20.000")) == "20"
    assert cc.numero_br(Decimal("28.5")) == "28,5"
    assert cc.numero_br(Decimal("0.5"), 2) == "0,50"
    assert cc.numero_br(Decimal("2.530"), 2) == "2,53"
    assert cc.numero_br(Decimal("0"), 2) == "0,00"
    # Todos iguais (20 e 20.000 são o mesmo número).
    igual = cc.resumir("comprimento_cm", [("a", Decimal("20")), ("b", Decimal("20.000"))])
    assert (igual.valor, igual.divergente, igual.diferentes) == (Decimal("20"), False, ())
    # O mais comum vence mesmo que não seja o do primeiro código.
    maioria = cc.resumir("garantia", [("a", 6), ("b", 12), ("c", 12)])
    assert (maioria.valor, maioria.diferentes) == (12, ("a: 6",))
    # Só um tem: ele vale, os outros na dica.
    um = cc.resumir("certificado", [("a", None), ("b", "Anatel"), ("c", None)])
    assert (um.valor, um.diferentes) == ("Anatel", ("a: sem certificado", "c: sem certificado"))
    assert cc.resumir("garantia", [("a", None)]) == cc.CampoDaLinha()
    assert cc.resumir("garantia", []) == cc.CampoDaLinha()
    # M-525: a garantia do produto vence a da linha; sem ela, a da linha (0 é 0).
    assert cc.garantia_do_codigo(12, 6) == 6
    assert cc.garantia_do_codigo(12, 0) == 0
    assert cc.garantia_do_codigo(0) == 0
    assert cc.garantia_do_codigo(None) is None


def test_cadastro_por_base_junta_as_tags():
    produtos = [
        {"sku": "dg052.sp", "length_cm": "20.000", "categoria": "Celular"},
        {"sku": "dg052.ci", "length_cm": "20.000", "categoria": None},
        {"sku": "dg052.pi", "length_cm": "21.000", "categoria": "Celular"},
        {"sku": "dg053.sp", "length_cm": "x", "gross_weight_kg": "-1"},
        {"sku": "dg999.sp", "length_cm": "5.000"},
        {"sem": "sku"},
    ]
    out = cc.cadastro_por_base(produtos, TAGS, {"dg052", "dg053"})
    assert set(out) == {"dg052", "dg053"}
    assert out["dg052"]["comprimento_cm"] == Decimal("20")
    assert out["dg052"]["categoria"] == "Celular"
    assert out["dg052"]["peso_kg"] is None
    # Número que não é número (ou negativo) vale como vazio.
    assert out["dg053"]["comprimento_cm"] is None and out["dg053"]["peso_kg"] is None
