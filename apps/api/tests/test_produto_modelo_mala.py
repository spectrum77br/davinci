"""Modelo da mala (30/11/2026): o modelo NOSSO pelo nome, os dados da China e a carga.

- `linha_da_mala`: a linha (Lisa M2, Mista M5…) lida do NOME, nos formatos reais dos títulos.
- Os dados da China (Importação, `import_products`): do próprio código; senão herdados da família
  (kit, kit com acessórios, "Kit 6 Malas"), só quando todas as linhas da família concordam.
- O GET de um produto e a lista do Produtos 2 devolvem `modelo_linha` e `china`, iguais nos dois,
  com UMA leitura da Importação por chamada da lista.
- A carga (scripts/produto_modelo_mala_carga): o PLANO é função pura (testado sem banco); em seco
  nada é gravado; `--commit` grava só o Modelo digitado VAZIO, nunca em excluído nem onde o
  certificado manda no modelo (em qualquer tag da chave); rodar de novo não grava nada. A mala
  cujo nome não diz a linha fica com a da família, quando a família diz uma só.
Só dados FALSOS (os títulos são os de exemplo do pedido); nenhuma rede.
"""

# ruff: noqa: S608
from __future__ import annotations

import uuid
from collections import Counter
from types import SimpleNamespace

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import delete, event, select, text
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as _db
from app.models import (
    CentroCusto,
    FinanceiroSuprimentos,
    FinanceiroSuprimentoSku,
    ImportProduct,
    PricingProduct,
    Product,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    Segment,
    UserRole,
)
from app.models.produto_cadastro import CHAVE_TAG_ENVIO
from app.services import produto_modelo_mala as pmm
from app.services.certificacao_produto import Certificacao, Ligacoes
from scripts import produto_modelo_mala_carga as carga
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


# ================================================================ o plano da carga (sem banco)

P = carga.Produto
PRODUTOS = [
    P("b002.18", LISA, "A"),
    P("b002.12.18", KIT, "A"),
    P("b002", "Kit 6 Malas Lisa M2 - Roxa", "A"),
    P("b113.16.20", "Kit Malas sinal P8 tamanho 16.20 Polegadas - Preto", "I"),  # inativo entra
    P("z2807.mala", "Mala Lisa M2 tamanho 20 - Cinza Escuro (DT - DTLG014 - DT14) AVULSO", "A"),
    P("b003.18", "Mala Lisa M2 tamanho 18 - Prata (DT - DTLG014 - DT13)", "A"),  # já digitado
    P("b004.18", "Mala Lisa M2 tamanho 18 - Azul Escuro (DT - DTLG014 - DT01)", "A"),  # outro
    P("b025.18", "Mala Chanfrada M3 tamanho 18 - Preto", "E"),  # excluído
    P("b039.10.12.20.24", KIT4, "A"),  # mala sem a linha no nome
    P("b033.26", "Mala Chanfrada tamanho 26 - Coral", "I"),
    P("b038.10.12.20.24", "Kit 4 Malas M3 tamanho 10.12.20.24 Polegadas - Bordo", "E"),
    P("b090.20", "Mala Executivo ME1 tamanho 20 - Preto (DT - DTLG197E - DT02 - Duplo)", "A"),
    P("dg115.ci", "Uranyx A17 Pro Max 12.128 - Vermelho", "A"),
    P("a015", "Balança de Mala", "A"),
    P(".ra", "Mala Lisa M2 tamanho 18 - Roxa", "A"),  # não serve de chave
    P("", "Mala Lisa M2 tamanho 18 - Roxa", "A"),
]
DIGITADOS = {"b003.18": "Lisa M2", "b004.18": "  M2-18 ", "b002.18": None, "b002": "  "}


def _gravacoes(plano: carga.Plano) -> dict[str, tuple[str, str]]:
    return {linha.sku: (linha.base, linha.modelo) for linha in plano.linhas}


def test_plano_as_regras():
    plano = carga.planejar(PRODUTOS, DIGITADOS, TAGS, trava=lambda sku: sku == "b090.20")
    assert _gravacoes(plano) == {
        "b002": ("b002", "Lisa M2"),
        "b002.12.18": ("b002.12.18", "Lisa M2"),
        "b002.18": ("b002.18", "Lisa M2"),
        "b113.16.20": ("b113.16.20", "Sinal P8"),
        "z2807.mala": ("z2807.mala", "Lisa M2"),
    }
    assert plano.por_modelo == Counter({"Lisa M2": 4, "Sinal P8": 1})
    assert dict(plano.totais) == {
        "produtos": 15,
        "produtos com a linha no nome": 10,
        carga.TOTAL_EXCLUIDO: 1,
        carga.TOTAL_SEM_CHAVE: 1,
        carga.TOTAL_GRAVAR: 5,
        carga.TOTAL_JA_TEM: 2,
        carga.TOTAL_CERTIFICADO: 1,
        "malas sem a linha no nome (ficam como estão)": 2,
        "linhas com dúvida": 2,
    }
    # As malas cujo nome não diz a linha (as não excluídas) ficam como estão, e listadas.
    assert [p.sku for p in plano.sem_linha] == ["b033.26", "b039.10.12.20.24"]
    # Dúvidas: o digitado diferente do nome (fica o digitado) e o certificado que manda no modelo.
    assert [(d.sku, d.motivo) for d in plano.duvidas] == [
        ("b004.18", f"{carga.DUVIDA_DIGITADO_DIFERENTE} (digitado: M2-18; nome: Lisa M2)"),
        ("b090.20", carga.DUVIDA_CERTIFICADO),
    ]
    assert plano.nao_achados == []


def test_plano_e_idempotente_e_sem_trava_ninguem_e_travado():
    plano = carga.planejar(PRODUTOS, DIGITADOS, TAGS)
    assert "b090.20" in _gravacoes(plano) and len(plano.linhas) == 6
    depois = {**DIGITADOS, **{linha.base: linha.modelo for linha in plano.linhas}}
    de_novo = carga.planejar(PRODUTOS, depois, TAGS)
    assert de_novo.linhas == [] and de_novo.totais[carga.TOTAL_GRAVAR] == 0
    assert de_novo.totais[carga.TOTAL_JA_TEM] == 8


def test_plano_o_modelo_e_da_chave_tags_que_divergem_nao_gravam():
    produtos = [
        P("b200.18.ra", "Mala Lisa M2 tamanho 18 - Roxa", "A"),
        P("b200.18.sp", "Mala Mista M5 tamanho 18 - Roxa", "A"),  # outra linha na mesma chave
        P("b201.18.ra", "Mala Seta P5 tamanho 18 - Preto", "A"),
        P("b201.18.sp", "Mala Seta P5 tamanho 18 - Preto", "A"),  # concordam: uma gravação só
        P("B202.18", "Mala Onda P7 tamanho 18 - Preto", "E"),
        P("b202.18", "Mala Onda P7 tamanho 18 - Preto", "A"),  # o não excluído vence o excluído
    ]
    plano = carga.planejar(produtos, {}, TAGS)
    assert _gravacoes(plano) == {
        "b201.18.ra": ("b201.18", "Seta P5"),
        "b202.18": ("b202.18", "Onda P7"),
    }
    assert plano.totais[carga.TOTAL_ENTRE_TAGS] == 2 and plano.totais[carga.TOTAL_MESMA_CHAVE] == 1
    assert plano.totais[carga.TOTAL_EXCLUIDO] == 0 and plano.totais["produtos"] == 5
    entre = "b200.18.ra: Lisa M2; b200.18.sp: Mista M5"
    assert [(d.sku, d.motivo) for d in plano.duvidas] == [
        ("b200.18.ra", f"{carga.DUVIDA_ENTRE_TAGS} ({entre})"),
        ("b200.18.sp", f"{carga.DUVIDA_ENTRE_TAGS} ({entre})"),
    ]
    # --so com uma tag só: a divergência é decidida com TODAS as tags, e nada grava.
    so = carga.planejar(produtos, {}, TAGS, so=["B200.18.RA", "b201.18.sp", "nao.existe"])
    assert _gravacoes(so) == {"b201.18.sp": ("b201.18", "Seta P5")}
    assert [d.sku for d in so.duvidas] == ["b200.18.ra"]
    assert so.nao_achados == ["nao.existe"] and so.totais["códigos na lista (--so)"] == 3


def test_plano_so_restringe_tambem_a_lista_das_malas_sem_linha():
    plano = carga.planejar(PRODUTOS, DIGITADOS, TAGS, so=["b002.18", "b039.10.12.20.24"])
    assert _gravacoes(plano) == {"b002.18": ("b002.18", "Lisa M2")}
    assert [p.sku for p in plano.sem_linha] == ["b039.10.12.20.24"]


LOSANGULO = "Mala Losangulo M4 tamanho {} - Cinza Escuro (DT - XS5426 - DT14)"
KIT4_ACESSORIOS = "Kit 4 Malas M4 tamanho 10.12.20.24 Polegadas - Cinza Escuro + Acessórios"
FAMILIAS = [
    # b039: as malas e o kit de 2 dizem "Losangulo M4"; os dois "Kit 4 Malas M4" só dizem o código.
    P("b039.20", LOSANGULO.format(20), "A"),
    P("b039.24", LOSANGULO.format(24), "I"),
    P("b039.10.12", "Kit Malas Losangulo M4 tamanho 10.12 Polegadas - Cinza Escuro", "A"),
    P("b039.10.12.20.24", KIT4, "A"),
    P("B039.10.12.20.24+a075+bp003+a076 ", KIT4_ACESSORIOS, "A"),
    # b033: o nome sem o código do modelo; o excluído que diz outra coisa não conta.
    P("b033.20", "Mala Chanfrada M3 tamanho 20 - Coral", "A"),
    P("b033.26", "Mala Chanfrada tamanho 26 - Coral", "I"),
    P("b033", "Kit 6 Malas chanfradas M3 - Coral", "E"),
    P("b033.10.12.20.24", "Kit 4 Malas M3 tamanho 10.12.20.24 Polegadas - Coral", "E"),
    # b070: a família diz DUAS linhas — o kit sem a linha não ganha nenhuma.
    P("b070.18", "Mala Lisa M2 tamanho 18 - Roxa", "A"),
    P("b070.20", "Mala Mista M5 tamanho 20 - Roxa", "A"),
    P("b070.24", "Mala Mista M5 tamanho 24 - Roxa", "A"),
    P("b070.10.12.20.24", "Kit 4 Malas M2 tamanho 10.12.20.24 Polegadas - Roxa", "A"),
    # b071: só excluído diz a linha; b072: ninguém diz. Ficam como estão.
    P("b071.18", "Mala Lisa M2 tamanho 18 - Preto", "E"),
    P("b071.10.12.20.24", "Kit 4 Malas M2 tamanho 10.12.20.24 Polegadas - Preto", "A"),
    P("b072.10.12.20.24", "Kit 4 Malas M9 tamanho 10.12.20.24 Polegadas - Preto", "A"),
    # Não é mala: nunca herda, mesmo numa família que diz a linha.
    P("b039+a015", "Balança de Mala", "A"),
    P("b039.sp", "Capa Losangulo", "A"),
]


def test_plano_a_mala_sem_a_linha_no_nome_fica_com_a_da_familia_se_ela_diz_uma_so():
    plano = carga.planejar(FAMILIAS, {}, TAGS)
    assert {linha.sku: (linha.base, linha.modelo, linha.origem) for linha in plano.linhas} == {
        "b033.20": ("b033.20", "Chanfrada M3", "nome"),
        "b033.26": ("b033.26", "Chanfrada M3", "familia"),
        "b039.10.12": ("b039.10.12", "Losangulo M4", "nome"),
        "b039.10.12.20.24": ("b039.10.12.20.24", "Losangulo M4", "familia"),
        "B039.10.12.20.24+a075+bp003+a076": (
            "b039.10.12.20.24+a075+bp003+a076",
            "Losangulo M4",
            "familia",
        ),
        "b039.20": ("b039.20", "Losangulo M4", "nome"),
        "b039.24": ("b039.24", "Losangulo M4", "nome"),
        "b070.18": ("b070.18", "Lisa M2", "nome"),
        "b070.20": ("b070.20", "Mista M5", "nome"),
        "b070.24": ("b070.24", "Mista M5", "nome"),
    }
    assert plano.por_modelo == Counter(
        {"Losangulo M4": 5, "Chanfrada M3": 2, "Mista M5": 2, "Lisa M2": 1}
    )
    assert plano.totais[carga.TOTAL_PELA_FAMILIA] == 3 and plano.totais[carga.TOTAL_GRAVAR] == 10
    assert plano.totais[carga.TOTAL_FAMILIA_DIVERGE] == 1
    # Ninguém (não excluído) da família diz a linha: fica como está, na lista de sempre.
    assert [p.sku for p in plano.sem_linha] == ["b071.10.12.20.24", "b072.10.12.20.24"]
    # A família diz duas linhas: nada gravado, e a pessoa vê o que a família diz.
    assert [(d.sku, d.motivo) for d in plano.duvidas] == [
        ("b070.10.12.20.24", f"{carga.DUVIDA_FAMILIA} (Lisa M2: 1; Mista M5: 2)")
    ]
    # De novo depois de gravar: nada (a regra do Modelo vazio vale para a linha da família).
    depois = {linha.base: linha.modelo for linha in plano.linhas}
    de_novo = carga.planejar(FAMILIAS, depois, TAGS)
    assert de_novo.linhas == [] and de_novo.totais[carga.TOTAL_JA_TEM] == 10
    assert [d.sku for d in de_novo.duvidas] == ["b070.10.12.20.24"]


def test_plano_a_linha_da_familia_segue_as_outras_regras_da_carga():
    # A família é decidida com TODOS os produtos, não só os do --so.
    so = carga.planejar(FAMILIAS, {}, TAGS, so=["b039.10.12.20.24", "b070.10.12.20.24", "b071.18"])
    assert _gravacoes(so) == {"b039.10.12.20.24": ("b039.10.12.20.24", "Losangulo M4")}
    assert [d.sku for d in so.duvidas] == ["b070.10.12.20.24"] and so.sem_linha == []
    # Modelo já digitado no kit: fica (diferente da linha da família, sai em Dúvidas).
    digitado = carga.planejar(
        FAMILIAS, {"b039.10.12.20.24": "Losango", "b033.26": "Chanfrada M3"}, TAGS
    )
    assert "b039.10.12.20.24" not in _gravacoes(digitado) and "b033.26" not in _gravacoes(digitado)
    assert (
        "b039.10.12.20.24",
        f"{carga.DUVIDA_DIGITADO_DIFERENTE} (digitado: Losango; família: Losangulo M4)",
    ) in [(d.sku, d.motivo) for d in digitado.duvidas]
    # O certificado que manda no modelo do kit: não grava.
    travado = carga.planejar(FAMILIAS, {}, TAGS, trava=lambda sku: sku == "b039.10.12.20.24")
    assert "b039.10.12.20.24" not in _gravacoes(travado)
    assert ("b039.10.12.20.24", carga.DUVIDA_CERTIFICADO) in [
        (d.sku, d.motivo) for d in travado.duvidas
    ]
    # Tags da mesma chave: a que herda da família e a que diz OUTRA linha no nome não gravam.
    tags = [
        P("b080.20", "Mala Lisa M2 tamanho 20 - Preto", "A"),
        P("b080.10.12.20.24.ra", "Kit 4 Malas M2 tamanho 10.12.20.24 Polegadas - Preto", "A"),
        P("b080.10.12.20.24.sp", "Kit Malas Mista M5 tamanho 10.12.20.24 Polegadas - Preto", "A"),
    ]
    # A família b080 diz duas linhas (Lisa M2 e Mista M5): a .ra não herda nenhuma.
    plano = carga.planejar(tags, {}, TAGS)
    assert sorted(_gravacoes(plano)) == ["b080.10.12.20.24.sp", "b080.20"]
    assert [d.sku for d in plano.duvidas] == ["b080.10.12.20.24.ra"]
    # A família concorda: as duas tags do kit são uma chave só, uma gravação só.
    tags[2] = P("b080.10.12.20.24.sp", "Kit Malas Lisa M2 tamanho 10.12.20.24 - Preto", "A")
    plano = carga.planejar(tags, {}, TAGS)
    assert _gravacoes(plano) == {
        "b080.10.12.20.24.ra": ("b080.10.12.20.24", "Lisa M2"),
        "b080.20": ("b080.20", "Lisa M2"),
    }
    assert plano.totais[carga.TOTAL_MESMA_CHAVE] == 1 and plano.duvidas == []


def test_plano_o_certificado_que_manda_em_uma_tag_trava_a_chave_inteira():
    produtos = [
        P("b400.18.ra", "Mala Lisa M2 tamanho 18 - Roxa", "A"),
        P("b400.18.sp", "Mala Lisa M2 tamanho 18 - Roxa", "A"),
        P("b401.18.sp", "Mala Lisa M2 tamanho 18 - Preto", "A"),
    ]
    perguntados: list[str] = []

    def trava(sku: str) -> bool:
        perguntados.append(sku)
        return sku == "b400.18.ra"

    plano = carga.planejar(produtos, {}, TAGS, trava=trava)
    # O modelo é da chave b400.18: gravar pela .sp gravaria também na .ra, que o certificado trava.
    assert _gravacoes(plano) == {"b401.18.sp": ("b401.18", "Lisa M2")}
    assert plano.totais[carga.TOTAL_CERTIFICADO] == 2
    assert [(d.sku, d.motivo) for d in plano.duvidas] == [
        ("b400.18.ra", carga.DUVIDA_CERTIFICADO),
        ("b400.18.sp", f"{carga.DUVIDA_CERTIFICADO_DA_CHAVE} (b400.18.ra)"),
    ]
    # Vale também com --so só na tag que o certificado não trava.
    so = carga.planejar(produtos, {}, TAGS, trava=trava, so=["b400.18.sp"])
    assert so.linhas == [] and [d.sku for d in so.duvidas] == ["b400.18.sp"]
    # Com o Modelo já digitado na chave a regra (b) vem antes: a trava nem é perguntada.
    perguntados.clear()
    ja = carga.planejar(produtos, {"b400.18": "Lisa M2"}, TAGS, trava=trava)
    assert _gravacoes(ja) == {"b401.18.sp": ("b401.18", "Lisa M2")} and ja.duvidas == []
    assert perguntados == ["b401.18.sp"]


def test_trava_do_certificado_so_com_numero_e_modelo_pela_linha_ou_pela_coluna_sku():
    com, sem_numero, da_coluna = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    ligacoes = Ligacoes(
        [
            Certificacao(com, "mala", "MOD-1", None, "inmetro", "000123", None),
            Certificacao(sem_numero, "mala", "MOD-2", None, "inmetro", None, None),
            Certificacao(da_coluna, "mala", "MOD-3", None, "inmetro", "000999", None),
        ],
        skus={"b300": da_coluna},
        nenhum={"b304"},
    )
    trava = carga.trava_do_certificado(
        ligacoes,
        [
            ("b301.18, B301.24", com),  # o código inteiro
            ("b302.18+a075", None),
            ("b302.18", com),  # o código antes do "+"
            ("b303", sem_numero),  # a família; certificado sem número não trava
            ("b304", com),  # desmarcado no cadastro ("nenhum"): sem certificado
            ("b305", None),
            ("b305", com),  # dois gravados possíveis: basta um mandar
            (None, com),
        ],
    )
    assert trava("b300.18") and trava("b300.12.18+a075")  # a coluna SKU, pela família
    assert trava("b301.18") and trava(" B301.24 ")
    assert trava("b302.18+bp003") and not trava("b302.18+a075")  # a linha mais específica vence
    assert not trava("b303.18") and not trava("b304.18")
    assert trava("b305.18")
    assert not trava("b999.18") and not trava("")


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


@pytest_asyncio.fixture
async def certs(db: AsyncSession):
    """Cria certificações (com a coluna SKU) e apaga no fim (a coluna sai junto, em cascata)."""
    criados: list[uuid.UUID] = []

    async def _novo(modelo: str | None, skus: list[str] | None = None, **campos):
        row = FinanceiroSuprimentos(produto="mala", modelo=modelo, certificado="inmetro", **campos)
        db.add(row)
        await db.flush()
        for s in skus or []:
            db.add(FinanceiroSuprimentoSku(sku=s, suprimento_id=row.id))
        await db.commit()
        criados.append(row.id)
        return row

    yield _novo
    await db.rollback()
    await db.execute(
        PricingProduct.__table__.update()
        .where(PricingProduct.__table__.c.certificacao_id.in_(criados))
        .values(certificacao_id=None)
    )
    await db.execute(delete(FinanceiroSuprimentos).where(FinanceiroSuprimentos.id.in_(criados)))
    await db.commit()


async def _linha(db, cena, sku: str, model: str | None, cert=None) -> PricingProduct:
    p = PricingProduct(
        user_id=cena.admin.id,
        sku=sku,
        name=f"linha {sku}",
        segment_id=cena.despacho.id,
        model=model,
        certificacao_id=cert.id if cert is not None else None,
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
    # Os campos de antes não mudam de sentido: sem nada digitado, o Modelo é o da linha.
    assert (p["b002.18"]["modelo"], p["b002.18"]["modelo_origem"]) == ("ABS", "linha")
    assert (p["b002.12"]["modelo"], p["b002.12"]["modelo_origem"]) == (None, None)
    # Digitado o modelo nosso: a coluna mostra ele e o da linha continua em `modelo_linha`.
    r = await client.put(
        f"{ROTA}/b002.18", json={"modelo": "Lisa M2"}, params={"linha": str(abs_.id)}
    )
    assert r.status_code == 200, r.text
    d = r.json()
    assert (d["modelo"], d["modelo_efetivo"], d["modelo_origem"], d["modelo_linha"]) == (
        "Lisa M2",
        "Lisa M2",
        "digitado",
        "ABS",
    )
    assert d["china"] == {**lisa, "modelo": "dt-lg014", "cor": "dt17"}
    p = (await client.post(f"{ROTA}/lista", json={"produtos": itens})).json()["produtos"]
    assert (
        p["b002.18"]["modelo"],
        p["b002.18"]["modelo_origem"],
        p["b002.18"]["modelo_linha"],
    ) == (
        "Lisa M2",
        "digitado",
        "ABS",
    )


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


# ================================================================ a carga (com banco)

# (código, título, situação no Bling)
NO_BANCO = [
    ("b002.18", LISA, "A"),
    ("b002.12.18", KIT, "A"),
    ("b003.18", "Mala Lisa M2 tamanho 18 - Prata (DT - DTLG014 - DT13)", "A"),  # já digitado
    ("b113.16.20", "Kit Malas sinal P8 tamanho 16.20 Polegadas - Preto", "I"),
    ("b025.18", "Mala Chanfrada M3 tamanho 18 - Preto", "E"),
    ("b039.10.12.20.24", KIT4, "A"),
    ("b300.18", "Mala Onda P7 tamanho 18 - Preto", "A"),  # certificado pela coluna SKU
    ("b301.18", "Mala Seta P5 tamanho 18 - Preto", "A"),  # certificado gravado na linha
    ("b302.18", "Mala Arco P2 tamanho 18 - Preto", "A"),  # certificado sem número: não trava
    ("dg115.ci", "Uranyx A17 Pro Max 12.128 - Vermelho", "A"),
]
GRAVACOES = {
    "b002.12.18": "Lisa M2",
    "b002.18": "Lisa M2",
    "b113.16.20": "Sinal P8",
    "b302.18": "Arco P2",
}


@pytest_asyncio.fixture
async def carga_cena(db: AsyncSession, cena, certs):
    db.add_all(
        Product(user_id=cena.admin.id, sku=sku, name=nome, situacao=sit)
        for sku, nome, sit in NO_BANCO
    )
    # O que já existe em produto_regras: um modelo digitado (não troca) e uma linha sem modelo
    # (a carga preenche sem mexer no resto).
    db.add(ProdutoRegra(sku_base="b003.18", modelo="Lisa especial"))
    db.add(ProdutoRegra(sku_base="b002.18", duimp_padrao="duimp da mala"))
    await db.commit()
    await certs("MOD-1", skus=["b300"], numero="000123")
    na_linha = await certs("MOD-2", numero="000456")
    sem_numero = await certs("MOD-3")
    await _linha(db, cena, "b301.18", "PP", cert=na_linha)
    await _linha(db, cena, "b302.18", "PP", cert=sem_numero)
    await _linha(db, cena, "b002.18, b002.12.18", "ABS")
    return cena


async def _modelos(db: AsyncSession) -> dict[str, str | None]:
    return dict((await db.execute(select(ProdutoRegra.sku_base, ProdutoRegra.modelo))).all())


async def test_carga_em_seco_nao_grava_nada_e_mostra_o_plano(db: AsyncSession, carga_cena):
    antes = await _modelos(db)
    saida: list[str] = []
    with _Comandos() as comandos:
        plano, feito = await carga.rodar(db, commit=False, saida=saida.append)
    # Nenhum comando de escrita foi mandado (nem para ser desfeito depois), em número fixo.
    assert comandos.sql and set(comandos.sql) == {"SELECT"}, Counter(comandos.sql)
    assert len(comandos.sql) == 7
    assert feito == Counter()
    await db.rollback()
    assert await _modelos(db) == antes == {"b003.18": "Lisa especial", "b002.18": None}
    assert {linha.sku: linha.modelo for linha in plano.linhas} == GRAVACOES
    assert plano.totais[carga.TOTAL_CERTIFICADO] == 2 and plano.totais[carga.TOTAL_EXCLUIDO] == 1
    assert plano.totais[carga.TOTAL_JA_TEM] == 1
    texto = "\n".join(saida)
    assert saida[0].startswith("CARGA EM SECO: só mostra — NADA é gravado")
    assert saida[-1] == "\nEM SECO — nada foi gravado. Passe --commit para gravar."
    assert f"Propostas ({len(GRAVACOES)}):" in texto
    assert f"  b002.18: Modelo +Lisa M2 — {LISA}" in saida
    assert "  Lisa M2: 2" in saida and "  Sinal P8: 1" in saida
    assert "\nMalas sem a linha no nome (1):" in saida and f"  b039.10.12.20.24: {KIT4}" in saida
    assert f"  b300.18: {carga.DUVIDA_CERTIFICADO} — Mala Onda P7 tamanho 18 - Preto" in saida
    assert (
        f"  b003.18: {carga.DUVIDA_DIGITADO_DIFERENTE} (digitado: Lisa especial; nome: Lisa M2)"
        " — Mala Lisa M2 tamanho 18 - Prata (DT - DTLG014 - DT13)"
    ) in saida


async def test_carga_commit_grava_so_o_modelo_vazio_e_e_idempotente(
    client: AsyncClient, auth_as, db: AsyncSession, carga_cena
):
    saida: list[str] = []
    plano, feito = await carga.rodar(db, commit=True, saida=saida.append)
    assert feito == Counter({"modelo gravado": len(GRAVACOES)})
    assert saida[0].startswith("CARGA (--commit)") and "modelo gravado: 4" in saida[-1]
    # Só o Modelo vazio foi preenchido: o digitado fica, o excluído, o do certificado e o celular
    # não ganham linha, e o resto da linha que já existia não muda.
    assert await _modelos(db) == {**GRAVACOES, "b003.18": "Lisa especial"}
    regra = await db.get(ProdutoRegra, "b002.18", populate_existing=True)
    assert (regra.modelo, regra.duimp_padrao, regra.atualizado_por) == (
        "Lisa M2",
        "duimp da mala",
        None,
    )
    # A lista do Produtos 2 passa a mostrar o modelo nosso (origem "digitado"), e o cadastro
    # continua aceitando outro; o modelo da linha segue em `modelo_linha`.
    auth_as(carga_cena.admin)
    linha = (
        await db.execute(select(PricingProduct.id).where(PricingProduct.model == "ABS"))
    ).scalar_one()
    itens = [{"sku": s, "linha": str(linha)} for s in ("b002.18", "b002.12.18")]
    p = (await client.post(f"{ROTA}/lista", json={"produtos": itens})).json()["produtos"]
    for sku in ("b002.18", "b002.12.18"):
        assert (p[sku]["modelo"], p[sku]["modelo_origem"], p[sku]["modelo_linha"]) == (
            "Lisa M2",
            "digitado",
            "ABS",
        )
    r = await client.put(f"{ROTA}/b002.12.18", json={"modelo": "Lisa M2 kit"})
    assert r.status_code == 200 and r.json()["modelo_efetivo"] == "Lisa M2 kit"
    # De novo: nada a gravar (e o que a pessoa trocou fica).
    de_novo, feito = await carga.rodar(db, commit=True, saida=lambda _t: None)
    assert de_novo.linhas == [] and feito == Counter()
    assert await _modelos(db) == {
        **GRAVACOES,
        "b003.18": "Lisa especial",
        "b002.12.18": "Lisa M2 kit",
    }


async def test_carga_grava_a_linha_da_familia_na_mala_que_so_tem_o_codigo_no_nome(
    db: AsyncSession, carga_cena
):
    # Entra uma mala da família b039 que diz a linha: o "Kit 4 Malas M4" passa a herdá-la.
    db.add(
        Product(user_id=carga_cena.admin.id, sku="b039.20", name=LOSANGULO.format(20), situacao="A")
    )
    await db.commit()
    saida: list[str] = []
    plano, feito = await carga.rodar(db, commit=True, saida=saida.append)
    assert feito == Counter({"modelo gravado": len(GRAVACOES) + 2})
    assert f"  b039.10.12.20.24: Modelo +Losangulo M4 (pela família b039) — {KIT4}" in saida
    assert f"  b039.20: Modelo +Losangulo M4 — {LOSANGULO.format(20)}" in saida
    assert "\nMalas sem a linha no nome (0):" in saida
    assert f"  {carga.TOTAL_PELA_FAMILIA}: 1" in saida
    assert await _modelos(db) == {
        **GRAVACOES,
        "b003.18": "Lisa especial",
        "b039.10.12.20.24": "Losangulo M4",
        "b039.20": "Losangulo M4",
    }
    de_novo, feito = await carga.rodar(db, commit=True, saida=lambda _t: None)
    assert de_novo.linhas == [] and feito == Counter()


async def test_carga_nao_troca_o_modelo_digitado_entre_o_plano_e_a_gravacao(
    db: AsyncSession, carga_cena
):
    dados = await carga.carregar(db)
    plano = carga.planejar(dados.produtos, dados.digitados, dados.tags, trava=dados.trava)
    # Alguém digita o modelo de uma das malas depois do plano pronto.
    regra = await db.get(ProdutoRegra, "b002.18")
    regra.modelo = "digitado agora"
    db.add(ProdutoRegra(sku_base="b113.16.20", modelo="outro"))
    await db.commit()
    feito = await carga.aplicar(db, plano)
    await db.commit()
    assert feito == Counter({"modelo gravado": 2})
    assert await _modelos(db) == {
        "b002.12.18": "Lisa M2",
        "b002.18": "digitado agora",
        "b003.18": "Lisa especial",
        "b113.16.20": "outro",
        "b302.18": "Arco P2",
    }


async def test_carga_linha_de_comando_seco_por_padrao_e_commit_grava(
    db: AsyncSession, carga_cena, tmp_path, capsys
):
    arquivo = tmp_path / "aprovados.txt"
    arquivo.write_text("B002.18  # a roxa\n\nnao.existe\n", encoding="utf-8")
    assert carga._argumentos([]).commit is False
    assert await carga._rodar(carga._argumentos(["--so", str(arquivo)])) == 0
    fora = capsys.readouterr().out
    assert "CARGA EM SECO" in fora and "Propostas (1):" in fora
    assert "Na lista (--so) e não achados (1): nao.existe" in fora
    assert (await _modelos(db))["b002.18"] is None
    assert await carga._rodar(carga._argumentos(["--so", str(arquivo), "--commit"])) == 0
    assert "modelo gravado: 1" in capsys.readouterr().out
    assert await _modelos(db) == {"b002.18": "Lisa M2", "b003.18": "Lisa especial"}
    # Lista que não existe ou vazia: sai com erro e não grava.
    assert await carga._rodar(carga._argumentos(["--so", str(tmp_path / "nada.txt")])) == 1
    vazia = tmp_path / "vazia.txt"
    vazia.write_text("# nada\n\n", encoding="utf-8")
    assert await carga._rodar(carga._argumentos(["--so", str(vazia), "--commit"])) == 1
    assert await _modelos(db) == {"b002.18": "Lisa M2", "b003.18": "Lisa especial"}
