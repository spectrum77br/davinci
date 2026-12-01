"""Modelo da mala (30/11/2026): o modelo NOSSO pelo nome, os dados da China e a carga.

- `linha_da_mala`: a linha (Lisa M2, Mista M5…) lida do NOME, nos formatos reais dos títulos.
- Os dados da China (Importação, `import_products`): do próprio código; senão herdados da família
  (kit, kit com acessórios, "Kit 6 Malas"), só quando todas as linhas da família concordam.
- O GET de um produto e a lista do Produtos 2 devolvem `modelo_linha` e `china`, iguais nos dois,
  com UMA leitura da Importação por chamada da lista.
- A carga de 30/11 (scripts/produto_modelo_mala_carga) foi APOSENTADA na M-210 (01/12/2026): o
  modelo nosso da mala é o Produto modelo (a carga nova é scripts/produto_modelo_carga_m210,
  testada em test_produto_modelo_carga_m210.py); o roteiro velho só avisa e não grava nada.
- M-210 item 5: o Modelo do cadastro e da lista é o "Modelo do certificado" — sem certificado,
  vazio (nem o digitado nem o da linha); `modelo_linha` e `china` continuam vindo.
Só dados FALSOS (os títulos são os de exemplo do pedido); nenhuma rede.
"""

# ruff: noqa: S608
from __future__ import annotations

from types import SimpleNamespace

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as _db
from app.models import (
    CentroCusto,
    ImportProduct,
    PricingProduct,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    Segment,
    UserRole,
)
from app.models.produto_cadastro import CHAVE_TAG_ENVIO
from app.services import produto_modelo_mala as pmm
from scripts import produto_modelo_mala_carga as carga_aposentada
from tests.conftest import TEST_SCHEMA

ROTA = "/api/produto-regras"
TAGS = (".cd", ".ci", ".pi", ".ra", ".sa", ".sp")

LISA = "Mala Lisa M2 tamanho 18 - Roxa (DT - DTLG014 - DT17)"
KIT = "Kit Malas Lisa M2 tamanho 12.18 Polegadas - Roxa"
KIT4 = "Kit 4 Malas M4 tamanho 10.12.20.24 Polegadas - Preto"


# ================================================================ a linha, pelo nome (sem banco)


@pytest.mark.parametrize(
    ("nome", "linha"),
    [
        (LISA, "Lisa M2"),
        (KIT, "Lisa M2"),
        ("Kit 6 Malas Lisa M2 - Branco", "Lisa M2"),
        ("Kit 6 Malas Lisa M2  - Preto", "Lisa M2"),
        ("Mala Lisa M2 tamanho 18 - Branca + Acessórios", "Lisa M2"),
        ("Kit Malas Lisa M2 tamanho 8.12.20.24 Polegadas - Roxa + Acessórios", "Lisa M2"),
        ("Mala Brilho Listrada P1 tamanho 14 - Preto (DT - PPDT802 - DT01)", "Brilho Listrada P1"),
        ("Kit Malas sinal P8 tamanho 16.20 Polegadas - Azul", "Sinal P8"),
        ("Mala Executivo ME2 tamanho 20 - Preto (OM - ALOB2058 - Black)", "Executivo ME2"),
        (
            "Mala dt Executivo ME2 tamanho 20 - Preto (LAP-DT2588 - Black - Trava Tripla)"
            " tamanho 20",
            "Executivo ME2",
        ),
        ("Mala Executivo ME1 tamanho 20 - Prata (DT - DTLG197E - DT13 - Duplo)", "Executivo ME1"),
        ("Mala Chanfrada M3 tamanho 24 - Prata AVULSO SALVADO", "Chanfrada M3"),
        ("  mala  minecraft   p6 tamanho 14 - Cinza", "Minecraft P6"),
        ("Malas Onda P7 tamanho 24", "Onda P7"),
        # Cada palavra com a inicial maiúscula e o resto minúsculo; o código, maiúsculo.
        ("MALA LISA M2 TAMANHO 18 - ROXA", "Lisa M2"),
        ("KIT MALAS BRILHO LISTRADA p1 TAMANHO 12.14", "Brilho Listrada P1"),
        ("mala dT eXECUTIVO me2 tamanho 20", "Executivo ME2"),
        # O nome diz no plural: a linha é o que o nome diz (os oito "Kit 6 Malas chanfradas M3"
        # estão excluídos; a carga não grava em excluído).
        ("Kit 6 Malas chanfradas M3 - Preto", "Chanfradas M3"),
        # Sem a linha: o código do modelo fecha a linha e ela precisa de um nome antes dele.
        (KIT4, None),
        ("Mala Chanfrada tamanho 26 - Coral", None),
        ("Mala dt M2 tamanho 20", None),
        ("Mala M2", None),
        # Não é mala.
        ("Balança de Mala", None),
        ("Kit 2 Rodinha Omaska", None),
        ("Kit 8 Silicone rodinha", None),
        ("Mochila - Bege", None),
        ("Mochila + Oculos + Tag - Bege", None),
        ("SUCATA MALA", None),
        ("Lote ABS zABS-03 - 2 Mala 28 + 2 Mala 24 + 1 Frasqueira 12 AVULSO SALVADO", None),
        ("Uranyx A17 Pro Max 12.128 - Vermelho", None),
        ("Maleta Lisa M2", None),
        ("", None),
        (None, None),
    ],
)
def test_linha_da_mala_pelos_nomes_reais(nome, linha):
    assert pmm.linha_da_mala(nome) == linha


def test_parece_mala_so_pelo_comeco_do_nome():
    for nome in (LISA, KIT, KIT4, "Kit 6 Malas Lisa M2 - Branco", "Mala Chanfrada tamanho 26"):
        assert pmm.parece_mala(nome), nome
    for nome in ("Balança de Mala", "SUCATA MALA", "Mochila - Bege", "Maleta X", "", None):
        assert not pmm.parece_mala(nome), nome


# ================================================================ os dados da China (sem banco)

# (sku, fornecedor, modelo_china, cor_china), como a Importação guarda.
IMPORTACAO = [
    ("b002.8", "dtluggage", "DT-LG014", "DT17"),
    ("b002.12", "dtluggage", "DT-LG014", "DT17"),
    ("B002.18 ", "dtluggage", "dt-lg014", "dt17"),  # outra grafia: ainda concorda
    ("b003.18", "dtluggage", "DT-LG014", "DT13"),
    ("b111.24", "omaska", "ppb810", "grey blue"),
    ("b111.20", "omaska", "PPB810", "Grey Blue"),
    # Família que NÃO concorda (duas cores da China): nada é herdado.
    ("b050.20", "dtluggage", "DT-LG045", "DT13"),
    ("b050.24", "dtluggage", "DT-LG045", "DT14"),
    ("b060.20", "tywit", None, "azul"),  # só a cor já é dado
    # Sem dado da China: celular, eletro, mala sem preenchimento e o acessório.
    ("dg115", "uranyx", None, None),
    ("uaf001m1.110", "tywit", "", "  "),
    ("b117.20", None, None, None),
    ("a075", "omaska", "acessorios", None),
    ("a015", "uranyx", "Acessórios", ""),
    ("bp001", "omaska", "mochila", "bege"),
    ("", "dtluggage", "DT-LG014", "DT17"),
]


def test_china_do_proprio_codigo_e_herdada_da_familia():
    dados = pmm.indexar(IMPORTACAO)
    lisa = {"modelo": "DT-LG014", "cor": "DT17", "fornecedor": "DT Luggage"}

    def china(sku):
        r = dados.do_produto(sku)
        return r.out(), r.origem

    # O próprio código (sem olhar maiúsculas nem espaços em volta), como está guardado.
    assert china("b002.12") == (lisa, "exato")
    assert china(" B002.12 ") == (lisa, "exato")
    assert china("b002.18") == (
        {"modelo": "dt-lg014", "cor": "dt17", "fornecedor": "DT Luggage"},
        "exato",
    )
    assert china("b111.24") == (
        {"modelo": "ppb810", "cor": "grey blue", "fornecedor": "Omaska"},
        "exato",
    )
    assert china("b060.20") == ({"modelo": None, "cor": "azul", "fornecedor": "tywit"}, "exato")
    # Herdado da família: o kit, o kit com acessórios, o "Kit 6 Malas" (só a família) e uma tag.
    for sku in ("b002.12.18", "b002.12.18+a075+bp003+a076", "b002", "B002.24", "b002.20.sp"):
        assert china(sku) == (lisa, "familia"), sku
    assert china("b111.20.24+a075+bp001+a076") == (
        {"modelo": "PPB810", "cor": "Grey Blue", "fornecedor": "Omaska"},
        "familia",
    )
    # A família diverge: o código que tem linha própria responde; o kit não herda nada.
    assert china("b050.20")[1] == "exato" and china("b050.24")[0]["cor"] == "DT14"
    assert china("b050.20.24") == (None, "diverge")
    assert china("b050") == (None, "diverge")
    # Sem dado da China: nada ("acessorios" e "mochila" não são modelo — a mochila nem com a cor
    # preenchida; o kit que começa pelo acessório ou pela mochila também).
    for sku in ("dg115.ci", "uaf001m1.110", "b117.20", "b117.20+a075", "a075", "a075.sp", "a015"):
        assert china(sku) == (None, None), sku
    for sku in ("bp001", "BP001", "bp001+a019+a020"):
        assert china(sku) == (None, None), sku
    for sku in ("a075+b002.18", "z2807.mala", "b0020.18", "", None):
        assert china(sku) == (None, None), sku


def test_linhas_repetidas_do_mesmo_codigo_so_valem_se_concordam():
    iguais = pmm.indexar([("b002.18", "dtluggage", "DT-LG014", "DT17")] * 2)
    assert iguais.do_produto("b002.18").origem == "exato"
    brigam = pmm.indexar(
        [("b002.18", "dtluggage", "DT-LG014", "DT17"), ("b002.18", "omaska", "DT-LG014", "DT17")]
    )
    assert brigam.do_produto("b002.18") == pmm.ChinaDoProduto(None, "diverge")
    assert brigam.do_produto("b002.12.18") == pmm.ChinaDoProduto(None, "diverge")


def test_fornecedor_como_a_tela_escreve_e_a_chave_de_comparar():
    assert pmm.nome_do_fornecedor("dtluggage") == "DT Luggage"
    assert pmm.nome_do_fornecedor(" DT Luggage ") == "DT Luggage"
    assert pmm.nome_do_fornecedor("OMASKA") == "Omaska"
    assert pmm.nome_do_fornecedor("tywit") == "tywit"
    assert pmm.nome_do_fornecedor("  ") is None and pmm.nome_do_fornecedor(None) is None
    assert pmm.chave("DT-LG014") == pmm.chave("dtlg 014") == "dtlg014"
    assert pmm.chave("Grey Blue") == pmm.chave("grey blue") and pmm.chave(None) == ""


# ================================================================ a API (GET e lista)


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user):
    """As tags de envio, o departamento Mala com o centro de custo e uma categoria de venda, a
    tabela das variantes (margem herdada) vazia e a Importação de exemplo."""
    admin = await make_user(role=UserRole.ADMIN)
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    db.add(tag)
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tag.id, nome=t) for t in TAGS)
    raiz = Segment(name="Mala", slug="mala", sort_order=0)
    db.add(raiz)
    await db.flush()
    despacho = Segment(parent_id=raiz.id, name="mala despacho", slug="m0", sort_order=0)
    db.add_all([despacho, CentroCusto(nome="Mala", segment_id=raiz.id, fixo=True)])
    db.add_all(
        ImportProduct(sku=sku, fornecedor=f, modelo_china=m, cor_china=c)
        for sku, f, m, c in IMPORTACAO
        if sku
    )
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
    return SimpleNamespace(admin=admin, despacho=despacho)


async def _linha(db, cena, sku: str, model: str | None) -> PricingProduct:
    p = PricingProduct(
        user_id=cena.admin.id,
        sku=sku,
        name=f"linha {sku}",
        segment_id=cena.despacho.id,
        model=model,
    )
    db.add(p)
    await db.commit()
    return p


class _Comandos:
    """Guarda os comandos SQL mandados ao banco durante o bloco."""

    def __init__(self) -> None:
        self.sql: list[str] = []

    def __enter__(self):
        event.listen(_db.engine.sync_engine, "before_cursor_execute", self._guarda)
        return self

    def __exit__(self, *exc):
        event.remove(_db.engine.sync_engine, "before_cursor_execute", self._guarda)

    def _guarda(self, conn, cursor, statement, *args, **kwargs) -> None:
        self.sql.append(statement.lstrip().split(None, 1)[0].upper())


async def test_get_e_lista_devolvem_o_modelo_da_linha_e_os_dados_da_china(
    client: AsyncClient, auth_as, cena, db: AsyncSession
):
    auth_as(cena.admin)
    abs_ = await _linha(db, cena, "b002.18, b002.12.18, b050.20.24", " ABS ")
    sem_modelo = await _linha(db, cena, "b111.24", None)
    lisa = {"modelo": "DT-LG014", "cor": "DT17", "fornecedor": "DT Luggage"}
    # (código, linha da Tabela de Preços, modelo_linha, china)
    casos = [
        ("b002.12", None, None, lisa),  # o próprio código; sem linha
        ("b002.18", abs_, "ABS", {**lisa, "modelo": "dt-lg014", "cor": "dt17"}),
        ("b002.12.18", abs_, "ABS", lisa),  # kit: herda da família
        ("b002.12.18+a075+bp003+a076", None, None, lisa),
        ("b002", None, None, lisa),  # "Kit 6 Malas"
        (
            "b111.24",
            sem_modelo,
            None,
            {"modelo": "ppb810", "cor": "grey blue", "fornecedor": "Omaska"},
        ),
        ("b050.20.24", abs_, "ABS", None),  # a família diverge: nada herdado
        ("b117.20", None, None, None),
        ("a075.sp", None, None, None),  # "acessorios" não é modelo
        ("dg115.ci", None, None, None),
    ]
    itens = [
        {"sku": sku, **({"linha": str(linha.id)} if linha is not None else {})}
        for sku, linha, _, _ in casos
    ]
    r = await client.post(f"{ROTA}/lista", json={"produtos": itens})
    assert r.status_code == 200, r.text
    p = r.json()["produtos"]
    for (sku, _, modelo_linha, china), item in zip(casos, itens, strict=True):
        assert (p[sku]["modelo_linha"], p[sku]["china"]) == (modelo_linha, china), sku
        # Igual ao GET de um produto (o cadastro).
        um = await client.get(f"{ROTA}/{sku}", params={k: v for k, v in item.items() if k != "sku"})
        assert um.status_code == 200, um.text
        assert (um.json()["modelo_linha"], um.json()["china"]) == (modelo_linha, china), sku
    # M-210 item 5: o Modelo é o do certificado — sem certificado, vazio (não o da linha).
    assert (p["b002.18"]["modelo"], p["b002.18"]["modelo_origem"]) == (None, None)
    assert (p["b002.12"]["modelo"], p["b002.12"]["modelo_origem"]) == (None, None)
    # Nem o digitado: ele fica guardado e o da linha continua em `modelo_linha`.
    r = await client.put(
        f"{ROTA}/b002.18", json={"modelo": "Lisa M2"}, params={"linha": str(abs_.id)}
    )
    assert r.status_code == 200, r.text
    d = r.json()
    assert (d["modelo"], d["modelo_efetivo"], d["modelo_origem"], d["modelo_linha"]) == (
        "Lisa M2",
        None,
        None,
        "ABS",
    )
    assert d["china"] == {**lisa, "modelo": "dt-lg014", "cor": "dt17"}
    p = (await client.post(f"{ROTA}/lista", json={"produtos": itens})).json()["produtos"]
    assert (
        p["b002.18"]["modelo"],
        p["b002.18"]["modelo_origem"],
        p["b002.18"]["modelo_linha"],
    ) == (None, None, "ABS")


async def test_lista_le_a_importacao_uma_vez_so(client: AsyncClient, auth_as, cena):
    auth_as(cena.admin)
    contagens = []
    for n in (3, 60):
        produtos = [{"sku": f"b002.{i}"} for i in range(n)]
        with _Comandos() as c:
            r = await client.post(f"{ROTA}/lista", json={"produtos": produtos})
        assert r.status_code == 200 and len(r.json()["produtos"]) == n
        # Todos com os dados da China (do código ou herdados): uma leitura serve a lista inteira.
        assert all(
            p["china"]["modelo"].upper() == "DT-LG014" for p in r.json()["produtos"].values()
        )
        contagens.append(len(c.sql))
    assert 0 < contagens[0] == contagens[1], contagens


# ================================================================ a carga de 30/11, aposentada


async def test_carga_de_30_11_aposentada_nao_le_nem_grava(db: AsyncSession, capsys):
    # M-210 item 6: o roteiro de 30/11 não pode voltar a preencher o Modelo digitado.
    db.add(ProdutoRegra(sku_base="b002.18"))
    await db.commit()
    with _Comandos() as comandos:
        assert carga_aposentada.main([]) == 2
        assert carga_aposentada.main(["--commit"]) == 2
    assert comandos.sql == [], "nem abre o banco"
    erro = capsys.readouterr().err
    assert "APOSENTADO" in erro and "scripts.produto_modelo_carga_m210" in erro
    assert (await db.get(ProdutoRegra, "b002.18", populate_existing=True)).modelo is None
    assert not hasattr(carga_aposentada, "aplicar") and not hasattr(carga_aposentada, "rodar")
