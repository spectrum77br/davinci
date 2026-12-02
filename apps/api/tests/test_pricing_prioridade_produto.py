"""M-296 (02/12/2026): Tabela de Preços › Produtos, coluna "Prioridade" só leitura.

Pedido do dono: "Em estoques, dentro do produto, acrescentar campo prioridade". Desde a M-292 a
prioridade é do PRODUTO (`produto_regras.prioridade_estoque`, pelo número sem a tag) e é escolhida
no Estoque; a coluna da Tabela de Preços só mostra, para os números da linha:

- todos com a mesma: ".sp"; só parte: ".sp (2 de 4)"; tags diferentes: ".ci (1 de 4) · .sp (2 de
  4)", A–Z; nenhum (kit também): None (a tela mostra "—");
- os números da linha = as peças (vírgula) sem a tag, sem repetir: "dg090.ci,dg090.sp" é um só;
- kit e peça .cd entram no total, mas nunca com prioridade (02/12/2026): "dg052,dg010.pi+a020.pi"
  com dg052 = sp dá ".sp (1 de 2)"; "dg054.cd" sozinho, "—";
- a lista (GET /api/pricing/products), o POST e o PATCH trazem `prioridade_produto`; as chaves de
  hoje continuam (a coluna antiga, `prioridade_estoque` da linha, não entra no texto);
- uma leitura para a tabela inteira, nunca uma por linha;
- gravar outro campo não muda o texto; mudou no Estoque, aparece ao abrir de novo.

Precisa da coluna da M-292 (`ProdutoRegra.prioridade_estoque`) e do robô da M-293 lendo dela: sem
as duas, este arquivo fica vermelho de propósito (ORDEM, services/pricing/prioridade_linha). Só
dados FALSOS; nenhuma rede.
"""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from types import SimpleNamespace

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import delete, event, update
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as _db
from app.models import (
    PricingProduct,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    Segment,
    User,
    UserRole,
)
from app.models.produto_cadastro import CHAVE_TAG_ENVIO
from app.services.pricing.prioridade_linha import (
    LeitorPrioridade,
    carregar_prioridades,
    itens_da_linha,
    numeros_da_linha,
    prioridade_da_linha,
)
from app.services.prioridade_estoque import _mapa_prioridades

pytestmark = pytest.mark.asyncio

TAGS = (".cd", ".ci", ".pi", ".ra", ".sa", ".sp")
EDITA = {"tabela_precos_produtos": {"view": True, "edit": True, "delete": False}}
SO_VE = {"tabela_precos_produtos": {"view": True, "edit": False, "delete": False}}

# A prioridade de cada número no Estoque (M-292: a tag sem o ponto, pela chave sem a tag).
PRIORIDADES = {
    # A17 Pro Max 12.128: os 4 números com .sp (o exemplo de 02/12).
    "dg052": "sp",
    "dg053": "sp",
    "dg054": "sp",
    "dg115": "sp",
    # Só parte: 2 de 4.
    "dg060": "sp",
    "dg061": "sp",
    # Misto: .ci e .sp.
    "dg070": "ci",
    "dg071": "sp",
    "dg072": "sp",
    # O mesmo número em duas tags na linha.
    "dg090": "sp",
    "dg091": "ra",
    # A 1ª peça do kit tem; o kit não herda (M-292, foto 1: "—").
    "dg010": "sp",
}

LINHAS = {
    "A17 Pro Max 12.128": "dg052,dg053,dg054,dg115",
    "parte": "dg060,dg061,dg062,dg063",
    "misto": "dg070,dg071,dg072,dg073",
    "nenhum": "dg080,dg081",
    "um código": "dg054",
    "duas tags": "dg090.ci,dg090.sp",
    "duas tags e outro": "dg091.ci, DG091.SP ,dg092",
    "kit": "dg010.pi+a020.pi",
    # 02/12/2026: o kit conta no total, sem prioridade (a linha não é toda .sp).
    "kit e simples": "dg052,dg010.pi+a020.pi",
    # .cd não é tag de venda: o Estoque mostra "—" e o robô nunca troca (M-292 item 3; M-293
    # item 4).
    "cd": "dg054.cd",
    "cd e venda": "dg054.cd,dg053.ci",
    "o mesmo número no .ci e no .cd": "dg115.ci,dg115.cd",
}

ESPERADO = {
    "A17 Pro Max 12.128": ".sp",
    "parte": ".sp (2 de 4)",
    "misto": ".ci (1 de 4) · .sp (2 de 4)",
    "nenhum": None,
    "um código": ".sp",
    "duas tags": ".sp",
    "duas tags e outro": ".ra (1 de 2)",
    "kit": None,
    "kit e simples": ".sp (1 de 2)",
    "cd": None,
    "cd e venda": ".sp (1 de 2)",
    "o mesmo número no .ci e no .cd": ".sp",
}


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user):
    admin = await make_user(role=UserRole.ADMIN)
    editor = await make_user(permissions=EDITA)
    leitor = await make_user(permissions=SO_VE)
    tipo = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    db.add(tipo)
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tipo.id, nome=t) for t in TAGS)
    raiz = Segment(name="Celular", slug="celular", sort_order=0)
    db.add(raiz)
    await db.flush()
    folha = Segment(name="Regular", slug="cel-regular", sort_order=0, parent_id=raiz.id)
    db.add(folha)
    await db.flush()
    linhas = {
        nome: PricingProduct(
            user_id=admin.id, sku=sku, name=nome, segment_id=folha.id, cost_kit1=Decimal("100")
        )
        for nome, sku in LINHAS.items()
    }
    # A coluna antiga da linha (a que a tela gravava) NÃO entra no texto: fica parada.
    linhas["nenhum"].prioridade_estoque = "sp"
    db.add_all(linhas.values())
    db.add_all(ProdutoRegra(sku_base=b, prioridade_estoque=t) for b, t in PRIORIDADES.items())
    # Produto com outra regra (Cor, DUIMP…) e sem prioridade: conta como número sem prioridade.
    db.add(ProdutoRegra(sku_base="dg062", duimp_padrao="DUIMP de teste"))
    await db.commit()
    return SimpleNamespace(admin=admin, editor=editor, leitor=leitor, linhas=linhas, folha=folha)


async def _lista(client: AsyncClient) -> dict[str, dict]:
    r = await client.get("/api/pricing/products")
    assert r.status_code == 200, r.text
    return {p["name"]: p for p in r.json()}


async def test_lista_traz_o_texto_de_cada_linha(
    client: AsyncClient, auth_as: Callable[[User | None], None], cena
):
    auth_as(cena.admin)
    lista = await _lista(client)
    assert {n: lista[n]["prioridade_produto"] for n in LINHAS} == ESPERADO
    # As chaves de hoje continuam (só acrescentou); a coluna antiga segue na resposta, parada.
    nenhum = lista["nenhum"]
    assert nenhum["prioridade_estoque"] == "sp" and nenhum["prioridade_produto"] is None
    a17 = lista["A17 Pro Max 12.128"]
    assert a17["sku"] == "dg052,dg053,dg054,dg115" and a17["department"] == "celular"
    assert {"certificacao_conflito", "garantia_meses", "fotos_count"} <= set(a17)


async def test_quem_edita_e_quem_so_ve_recebem_o_mesmo_texto(
    client: AsyncClient, auth_as: Callable[[User | None], None], cena
):
    for quem in (cena.editor, cena.leitor):
        auth_as(quem)
        lista = await _lista(client)
        assert {n: lista[n]["prioridade_produto"] for n in LINHAS} == ESPERADO


async def test_gravar_outro_campo_nao_muda_o_texto(
    client: AsyncClient, auth_as: Callable[[User | None], None], cena
):
    auth_as(cena.editor)
    pid = cena.linhas["misto"].id
    for corpo in ({"name": "misto (nome novo)"}, {"garantia_meses": 12}, {"cost_kit1": "120.00"}):
        r = await client.patch(f"/api/pricing/products/{pid}", json=corpo)
        assert r.status_code == 200, (corpo, r.text)
        assert r.json()["prioridade_produto"] == ".ci (1 de 4) · .sp (2 de 4)", corpo
    lista = await _lista(client)
    assert lista["misto (nome novo)"]["prioridade_produto"] == ".ci (1 de 4) · .sp (2 de 4)"
    # Trocar os códigos da linha: o texto é o dos códigos novos.
    r = await client.patch(f"/api/pricing/products/{pid}", json={"sku": "dg052,dg080"})
    assert r.status_code == 200, r.text
    assert r.json()["prioridade_produto"] == ".sp (1 de 2)"


async def test_criar_linha_traz_o_texto(
    client: AsyncClient, auth_as: Callable[[User | None], None], cena
):
    auth_as(cena.admin)
    r = await client.post(
        "/api/pricing/products",
        json={"sku": "dg053,dg115", "name": "linha nova", "segment_id": str(cena.folha.id)},
    )
    assert r.status_code == 201, r.text
    assert r.json()["prioridade_produto"] == ".sp"
    r = await client.post(
        "/api/pricing/products",
        json={"sku": "dg999", "name": "linha sem prioridade", "segment_id": str(cena.folha.id)},
    )
    assert r.status_code == 201, r.text
    assert r.json()["prioridade_produto"] is None


async def test_mudou_no_estoque_aparece_ao_abrir_de_novo(
    client: AsyncClient, auth_as: Callable[[User | None], None], cena, db: AsyncSession
):
    """O exemplo de 02/12: dg052 e dg115 desmarcados → ".sp (2 de 4)"; os 4 → "—"."""
    auth_as(cena.admin)
    await db.execute(
        update(ProdutoRegra)
        .where(ProdutoRegra.sku_base.in_(["dg052", "dg115"]))
        .values(prioridade_estoque=None)
    )
    await db.commit()
    assert (await _lista(client))["A17 Pro Max 12.128"]["prioridade_produto"] == ".sp (2 de 4)"
    await db.execute(delete(ProdutoRegra).where(ProdutoRegra.sku_base.in_(["dg053", "dg054"])))
    await db.commit()
    lista = await _lista(client)
    assert lista["A17 Pro Max 12.128"]["prioridade_produto"] is None
    assert lista["um código"]["prioridade_produto"] is None


async def test_lista_le_uma_vez_nao_por_linha(
    client: AsyncClient, auth_as: Callable[[User | None], None], cena, db: AsyncSession
):
    """Mais linhas não fazem mais consultas em produto_regras nem na lista de tags."""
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

    def da_prioridade(sqls: list[str]) -> int:
        return sum("produto_regras" in s or "produto_cadastro_tipos" in s for s in sqls)

    with _Contador() as antes:
        await _lista(client)
    admin_id, folha_id = cena.admin.id, cena.folha.id
    db.add_all(
        PricingProduct(
            user_id=admin_id,
            sku=f"dg{300 + i},dg{400 + i}",
            name=f"linha {i}",
            segment_id=folha_id,
            cost_kit1=Decimal("100"),
        )
        for i in range(30)
    )
    await db.commit()
    with _Contador() as depois:
        lista = await _lista(client)
    assert len(lista) == len(LINHAS) + 30
    assert da_prioridade(depois.sqls) == da_prioridade(antes.sqls) == 2, (antes.sqls, depois.sqls)


async def test_leitor_e_a_linha_pura(db: AsyncSession, cena):
    leitor = await carregar_prioridades(db, list(LINHAS.values()))
    assert {s: prioridade_da_linha(leitor, s) for s in LINHAS.values()} == {
        LINHAS[n]: e for n, e in ESPERADO.items()
    }
    # Só os números com prioridade são lidos (o kit e o .cd nunca; dg062 tem regra sem prioridade).
    assert "dg062" not in leitor.por_numero and "dg010+a020" not in leitor.por_numero
    assert leitor.por_numero["dg091"] == "ra"
    # Sem linha: nada a ler (só a lista de tags).
    vazio = await carregar_prioridades(db, [None, "", " , "])
    assert vazio.por_numero == {}

    tags = tuple(TAGS)
    puro = LeitorPrioridade(tags, {"a019": "pi", "b005.20": "sp", "dg010": "sp"})
    assert numeros_da_linha(" A019.CI , a019.ra,a019 ", tags) == ["a019"], "um número só"
    assert numeros_da_linha("dg010.pi+a020.pi,.ra,dg011", tags) == ["dg011"], "só os que podem ter"
    # O kit e o .cd entram na linha (no total) sem poder ter; só-tag fica fora.
    assert itens_da_linha("dg010.pi+a020.pi,.ra,dg011,a019.cd", tags) == {
        "dg010+a020": False,
        "dg011": True,
        "a019": False,
    }
    assert itens_da_linha("a019.cd,a019.ci", tags) == {"a019": True}, "o .ci vale pelo número"
    assert prioridade_da_linha(puro, "a019.ci,a019.ra") == ".pi"
    assert prioridade_da_linha(puro, "b005.20") == ".sp", "mala: o tamanho é do número"
    assert prioridade_da_linha(puro, "a019,b005.20,z2826") == ".pi (1 de 3) · .sp (1 de 3)"
    # Kit: nunca tem (a 1ª peça, dg010, tem .sp); com um número simples, só conta no total.
    assert prioridade_da_linha(puro, "dg010.pi+a020.pi") is None
    assert prioridade_da_linha(puro, "dg010.pi+a020.pi,dg010.ci+a020.ci") is None, "um kit só"
    assert prioridade_da_linha(puro, "a019,dg010.pi+a020.pi") == ".pi (1 de 2)"
    assert prioridade_da_linha(puro, "dg010,dg010.pi+a020.pi") == ".sp (1 de 2)"
    # .cd: tag de envio que não é de venda; o número dela não tem prioridade nessa peça.
    assert prioridade_da_linha(puro, "a019.cd") is None
    assert prioridade_da_linha(puro, "a019.cd,b005.20") == ".sp (1 de 2)"
    assert prioridade_da_linha(puro, "a019.ci,a019.cd") == ".pi", "mesmo número, pela peça .ci"
    # .us: hoje nem é tag de envio (o código inteiro é a chave, que o Estoque nunca deixa ter
    # prioridade); se entrar na lista, vale como o .cd.
    assert numeros_da_linha("a019.us", tags) == ["a019.us"]
    assert prioridade_da_linha(puro, "a019.us") is None
    com_us = LeitorPrioridade((*tags, ".us"), puro.por_numero)
    assert prioridade_da_linha(com_us, "a019.us") is None
    assert prioridade_da_linha(com_us, "a019.us,a019.pi") == ".pi"
    assert prioridade_da_linha(puro, None) is None
    assert prioridade_da_linha(puro, "") is None


async def test_ordem_depende_da_m292():
    """ORDEM (02/12/2026): sem a coluna da M-292 a lista, o POST e o PATCH da aba dão 500."""
    assert hasattr(ProdutoRegra, "prioridade_estoque"), (
        "Falta a M-292 (migration 0551, ProdutoRegra.prioridade_estoque): não juntar a M-296."
    )


async def test_ordem_depende_da_m293_robo_le_do_produto(db: AsyncSession, cena):
    """ORDEM (02/12/2026): o robô precisa ler a MESMA prioridade que a coluna mostra (M-293). A
    linha "nenhum" (dg080,dg081) tem .sp só na coluna antiga da Tabela: o robô não pode usar."""
    mapa = await _mapa_prioridades(db)
    assert "dg080" not in mapa and "dg081" not in mapa, (
        "Falta a M-293: o robô ainda lê pricing_products.prioridade_estoque e a coluna mostraria"
        " outra coisa. Não juntar a M-296."
    )
    assert (mapa.get("dg052") or "").lstrip(".") == "sp", mapa
