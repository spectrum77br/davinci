# ruff: noqa: S608 — o schema e a tabela da cópia são os do teste (conftest), não do usuário.
"""M-513 (06/12/2026): a carga das malas — o Produto modelo fabricante dos Simples do centro Mala
sai do parêntese do Nome, e 4 salvados recebem o Produto modelo
(scripts/produto_fabricante_carga_m513).

- O VALOR é o do pedido: só o parêntese (o que vem depois do ")" não entra), cortado em
  " - Premium", " - Trava Tripla" ou " - Duplo" sem olhar acento; "Champagn" → "Champagne",
  "Sakura Pol" → "Sakura Pollen".
- A CHAVE é a da tela (sku_base com a lista "Tag de envio"): não corta ".14", ".8" nem ".mala";
  chave com mais de um produto, ou que cortaria o tamanho, é exceção.
- Quem entra: ativo, Centro de custo Mala (o da tela, pela produto_regras.lista), Simples, sem "+".
  Kit fica vazio; o que já tem valor fica e é listado.
- SIMULAR só lê; GRAVAR trava e confere, guarda a cópia (com a marca das linhas criadas), grava num
  commit só e deixa o Histórico como sistema com o motivo da Prévia 100; DESFAZER volta tudo e apaga
  só as linhas que a carga criou e que continuam como ela deixou.
Só dados FALSOS; nenhuma rede (o ERP é um MockTransport ou um arquivo).
"""

from __future__ import annotations

import json
import uuid
from collections import Counter
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import event, select, text
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as _db
from app.config import get_settings
from app.historico.sistema import ATOR_SISTEMA, NOME_SISTEMA
from app.models import (
    CentroCusto,
    HistoricoAlteracao,
    HistoricoEvento,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    UserRole,
)
from app.models.produto_cadastro import CHAVE_MODELO, CHAVE_TAG_ENVIO
from app.services.produto_regras import sku_base
from scripts import produto_fabricante_carga_m513 as carga

TAGS = (".cd", ".ci", ".pi", ".sp")
DIA = date(2026, 12, 6)
COPIA = "produto_regras_backup_m513_20261206"
SCHEMA = get_settings().database_schema
P = carga.ProdutoErp
NOME_B117 = (
    "Mala dt Executivo ME2 tamanho 20 - Preto (LAP-DT2588 - Black - Trava Tripla) tamanho 20"
)
# As situações e os campos, curtos (a tabela do plano cabe na tela).
G, PM, J, E, S = (
    carga.GRAVAR,
    carga.PRODUTO_MODELO,
    carga.JA_TINHA,
    carga.EXCECAO,
    carga.SEM_PARENTESE,
)
F, M = carga.CAMPO_FABRICANTE, carga.CAMPO_MODELO


class _Comandos:
    """Guarda o primeiro verbo de cada comando SQL mandado ao banco durante o bloco."""

    def __init__(self) -> None:
        self.sql: list[str] = []

    def __enter__(self):
        event.listen(_db.engine.sync_engine, "before_cursor_execute", self._guarda)
        return self

    def __exit__(self, *exc):
        event.remove(_db.engine.sync_engine, "before_cursor_execute", self._guarda)

    def _guarda(self, conn, cursor, statement, *args, **kwargs) -> None:
        self.sql.append(statement.lstrip().split(None, 1)[0].upper())


ESCRITA = {"INSERT", "UPDATE", "DELETE", "CREATE", "DROP", "ALTER", "TRUNCATE"}


# ================================================================ o valor (sem banco)


@pytest.mark.parametrize(
    ("nome", "valor"),
    [
        # Os exemplos do pedido.
        ("Mala Arco P2 tamanho 14 - Roxo Escuro (DT - PPDT804 - DT07)", "DT - PPDT804 - DT07"),
        ("Mala Lisa M2 tamanho 20 - Preto (DT - DTLG014 - DT16)", "DT - DTLG014 - DT16"),
        (
            "Mala Premium tamanho 20 - Preto (OM - PPB012 - Black - Premium - Extensiva / Roda "
            "Removivel)",
            "OM - PPB012 - Black",
        ),
        # b114.20: a cor chinesa cortada no fim do Nome (parêntese sem fechar) ou antes do corte.
        (
            "Mala Premium Extensiva tamanho 20 - Champanhe (OM - PPB012 - Champagn",
            "OM - PPB012 - Champagne",
        ),
        (
            "Mala tamanho 20 - Champanhe (OM - PPB012 - Champagn - Premium)",
            "OM - PPB012 - Champagne",
        ),
        ("Mala tamanho 24 - Rosa (OM - PPB106 - Sakura Pol", "OM - PPB106 - Sakura Pollen"),
        ("Mala tamanho 20 - Preto (OM - ALOB2058 - Black - Duplo)", "OM - ALOB2058 - Black"),
        ("Mala tamanho 20 - Azul (DT - DTLG197E - DT01)", "DT - DTLG197E - DT01"),
        # b117.20: " tamanho 20" depois do parêntese não entra; corta em " - Trava Tripla".
        (
            NOME_B117,
            "LAP-DT2588 - Black",
        ),
        # Sem diferença de acento nem de maiúsculas; espaços a mais entre as palavras.
        ("Mala (OM - X1 - Black - Prêmium - Extensiva)", "OM - X1 - Black"),
        ("Mala (OM - X1 - Black - TRAVA  TRÍPLA)", "OM - X1 - Black"),
        ("Mala (OM - X1 - Black - Dúplo)", "OM - X1 - Black"),
        # "Champagne" inteiro não vira "Champagnee"; "Premiumline" não é a palavra Premium.
        ("Mala (OM - PPB012 - Champagne)", "OM - PPB012 - Champagne"),
        ("Mala (OM - Premiumline - Black)", "OM - Premiumline - Black"),
        ("Mala (  DT - PPDT804 - DT07  )", "DT - PPDT804 - DT07"),
    ],
)
def test_valor_do_nome_pela_regra_do_pedido(nome, valor):
    v = carga.valor_do_nome(nome)
    assert (v.texto, v.erro, v.sem_parentese) == (valor, "", False)


def test_valor_do_nome_sem_parentese_e_excecoes():
    assert carga.valor_do_nome("Mala Lisa tamanho 12 - Preto").sem_parentese
    assert carga.valor_do_nome(None).sem_parentese
    assert carga.valor_do_nome("Mala (DT - A) (DT - B)").erro == "mais de um parêntese no Nome"
    assert (
        carga.valor_do_nome("Mala ) x (DT - A").erro == "o parêntese do Nome fecha antes de abrir"
    )
    assert carga.valor_do_nome("Mala ()").erro == "parêntese vazio"
    assert (
        carga.valor_do_nome("Mala (Premium - Extensiva)").erro == "só característica no parêntese"
    )
    longo = carga.valor_do_nome("Mala (" + "X" * 61 + ")")
    assert longo.erro == "passa de 60 letras" and longo.texto == "X" * 61
    assert carga.valor_do_nome("Mala (OM - A\tB)").erro.startswith("o texto tem quebra")
    # O parêntese que não fecha vale até o fim, com aviso.
    cortado = carga.valor_do_nome("Mala (OM - PPB012 - Champagn")
    assert cortado.aviso.startswith("o parêntese não fecha")


def test_a_chave_nao_corta_tamanho_nem_mala():
    """A chave é a da tela (services/produto_regras.sku_base): b072.14 ≠ b072."""
    assert sku_base("b072.14", TAGS) == "b072.14"
    assert sku_base("b072.14", TAGS) != sku_base("b072", TAGS)
    assert sku_base("b056.8", TAGS) == "b056.8"
    assert sku_base("z2836.mala", TAGS) == "z2836.mala"
    assert sku_base("B117.20", TAGS) == "b117.20"
    assert sku_base("b072.14.sp", TAGS) == "b072.14"  # a Tag de envio sai
    # Lista de tags que cortaria o tamanho ou o ".mala": exceção, nada a gravar.
    ruins = (*TAGS, ".14", ".mala")
    plano = carga.planejar(
        [
            P("b072.14", "Mala (DT - A - DT07)", "simple", "active", "Mala"),
            P("z2836.mala", "Mala (DT - B - DT07)", "simple", "active", "Mala"),
        ],
        {"b072.14": "Mala", "z2836.mala": "Mala"},
        {},
        {"P2 Arco": uuid.uuid4()},
        {},
        ruins,
    )
    detalhes = {(i.codigo, i.campo): (i.situacao, i.detalhe) for i in plano.itens}
    assert detalhes[("b072.14", "fabricante")] == (
        carga.EXCECAO,
        "a Tag de envio cortaria “.14” do código (b072.14 → b072)",
    )
    assert detalhes[("z2836.mala", "fabricante")][0] == carga.EXCECAO
    assert detalhes[("z2836.mala", "modelo")][0] == carga.EXCECAO
    assert plano.gravam == []


def test_tags_do_mesmo_numero_sao_um_produto_so():
    """As tags de envio do mesmo número (uma linha no Produtos 2 e no Excel) gravam juntas; só é
    exceção quando os códigos ativos dão valores diferentes. O "sem parêntese" do pedido é por
    número (zABS-01 vale para zABS-01.sp)."""
    produtos = [
        # Duas tags ativas, o mesmo parêntese (uma com o Nome cortado): grava, uma vez.
        P("b001.20", "Mala Lisa M2 tamanho 20 (DT - DTLG014 - DT16)", "simple", "active", "Mala"),
        P("b001.20.ci", "Mala Lisa M2 tamanho 20 (DT - DTLG014 - DT16", "simple", "active", "Mala"),
        # Duas tags ativas com parênteses diferentes: exceção.
        P("b089.20", "Mala tamanho 20 (DT - DTLG197E - DT01)", "simple", "active", "Mala"),
        P("b089.20.sp", "Mala tamanho 20 (DT - DTLG197E - DT02)", "simple", "active", "Mala"),
        # Só a tag .sp ativa, sem parêntese: o número está na lista do pedido.
        P("zABS-01.sp", "Mala ABS 01", "simple", "active", "Mala"),
    ]
    plano = carga.planejar(produtos, {p.sku: "Mala" for p in produtos}, {}, {}, {}, TAGS)
    linhas = {i.chave: (i.codigo, i.valor, i.situacao, i.detalhe) for i in plano.itens}
    assert linhas["b001.20"] == (
        "b001.20",
        "DT - DTLG014 - DT16",
        carga.GRAVAR,
        "mesmo número: b001.20.ci",
    )
    assert linhas["b089.20"][2:] == (
        carga.EXCECAO,
        "os códigos ativos da chave b089.20 dão valores diferentes: b089.20 “DT - DTLG197E - "
        "DT01”, b089.20.sp “DT - DTLG197E - DT02”",
    )
    assert linhas["zabs-01"][2] == carga.SEM_PARENTESE
    assert [a.chave for a in plano.gravam] == ["b001.20"]
    a_mais, faltando = plano.sem_parentese_diferente()
    assert a_mais == [] and "zabs-01" not in faltando and len(faltando) == 34


# ================================================================ o plano (sem banco)


def _produtos() -> list[carga.ProdutoErp]:
    return [
        P(
            "b072.14",
            "Mala Arco P2 tamanho 14 - Roxo Escuro (DT - PPDT804 - DT07)",
            "simple",
            "active",
            "Mala",
        ),
        # Outra tag do mesmo número: o mesmo produto (uma linha no Produtos 2), não é exceção.
        P(
            "b072.14.sp",
            "Mala Arco P2 tamanho 14 - Roxo Escuro (DT - PPDT804 - DT07)",
            "simple",
            "inactive",
            "Mala",
        ),
        P(
            "b114.20",
            "Mala Premium Extensiva tamanho 20 - Champanhe (OM - PPB012 - Champagn",
            "simple",
            "active",
            "Mala",
        ),
        P(
            "b113.20",
            "Mala Premium tamanho 20 - Preto (OM - PPB012 - Black - Premium - Extensiva / Roda "
            "Removivel)",
            "simple",
            "",
            "Mala",
        ),
        P(
            "b117.20",
            NOME_B117,
            "simple",
            "active",
            "Mala",
        ),
        P(
            "b106.24",
            "Mala tamanho 24 - Rosa (OM - PPB106 - Sakura Pol",
            "simple",
            "active",
            "Mala",
        ),
        # Valor próprio: fica e é listado.
        P(
            "b056.8",
            "Mala Onda P7 tamanho 8 - Azul (DT - DTLG056 - DT02)",
            "simple",
            "active",
            "Mala",
        ),
        # Kit: em branco (fora).
        P("b072.14.20", "Kit Malas Arco P2 tamanho 14.20", "kit", "active", "Mala"),
        # Sem parêntese.
        P("b025.12", "Mala Lisa M2 tamanho 12 - Preto", "simple", "active", "Mala"),
        # Simples com "+": fora.
        P(
            "b072.14+a001",
            "Mala Arco P2 tamanho 14 + Acessórios (DT - PPDT804 - DT07)",
            "simple",
            "active",
            "Mala",
        ),
        # Salvados.
        P(
            "z2836.mala",
            "Mala Arco P2 tamanho 14 SALVADO (DT - PPDT804 - DT07)",
            "simple",
            "active",
            "Mala",
        ),
        P(
            "z2835.mala",
            "Mala Brilho Listrada P1 SALVADO (DT - X - DT01)",
            "simple",
            "active",
            "Mala",
        ),
        P("z2834.mala", "Mala Losangulo M4 tamanho 20 SALVADO", "simple", "active", "Mala"),
        # A mesma chave num kit e num Simples: produtos diferentes (exceção nos dois campos).
        P("z2833.mala", "Mala Lisa M2 SALVADO (DT - Y - DT02)", "simple", "active", "Mala"),
        P("z2833.mala.sp", "Kit Mala Lisa M2 SALVADO", "kit", "inactive", "Mala"),
        # Fora do universo: inativo, outro centro, excluído, centro escolhido Celular.
        P("b300.20", "Mala tamanho 20 (DT - Z - DT03)", "simple", "inactive", "Mala"),
        P("dg019.ci", "Celular Uranyx (Preto)", "simple", "active", "Celular"),
        P("b099.16", "Mala tamanho 16 (OM - PPB099 - Champagn", "simple", "deleted", "Mala"),
        P("b200.20", "Mala tamanho 20 (DT - W - DT04)", "simple", "active", "Mala"),
    ]


def test_plano_quem_entra_o_valor_e_as_situacoes():
    ids = {n: uuid.uuid4() for n in carga.SALVADOS.values()}
    m1 = uuid.uuid4()
    produtos = _produtos()
    centros = {p.sku: p.categoria for p in produtos}
    centros["b200.20"] = "Celular"  # escolhido no cadastro
    centros["z2835.mala"] = "Celular"
    regras = {
        "b056.8": carga.Regra("b056.8", "PP-DT056 próprio"),
        "b113.20": carga.Regra("b113.20", None),
        "z2834.mala": carga.Regra("z2834.mala", None, m1),
    }
    plano = carga.planejar(
        produtos, centros, regras, ids, {**{i: n for n, i in ids.items()}, m1: "M1 Listrada"}, TAGS
    )
    linhas = {(i.codigo, i.campo): (i.valor, i.situacao) for i in plano.itens}
    assert linhas == {
        ("b072.14", F): ("DT - PPDT804 - DT07", G),
        ("b113.20", F): ("OM - PPB012 - Black", G),
        ("b114.20", F): ("OM - PPB012 - Champagne", G),
        ("b117.20", F): ("LAP-DT2588 - Black", G),
        ("b106.24", F): ("OM - PPB106 - Sakura Pollen", G),
        ("z2836.mala", F): ("DT - PPDT804 - DT07", G),
        ("z2836.mala", M): ("P2 Arco", PM),
        ("b056.8", F): ("DT - DTLG056 - DT02", J),
        ("z2834.mala", M): ("M4 Losangulo", J),
        ("z2833.mala", F): ("DT - Y - DT02", E),
        ("z2833.mala", M): ("M2 Lisa", E),
        ("z2835.mala", M): ("P1 Brilho Listrada", E),
        ("b025.12", F): (None, S),
        ("z2834.mala", F): (None, S),
    }
    por = {(i.codigo, i.campo): i.detalhe for i in plano.itens}
    assert por[("b056.8", F)] == "hoje: “PP-DT056 próprio” (não troco)"
    assert por[("z2834.mala", M)] == "hoje: “M1 Listrada” (não troco)"
    assert por[("z2833.mala", F)] == (
        "a chave z2833.mala junta produtos de Formato diferente: z2833.mala (Simples), "
        "z2833.mala.sp (Composto)"
    )
    assert por[("z2833.mala", M)] == por[("z2833.mala", F)]
    assert por[("b072.14", F)] == "mesmo número: b072.14.sp"
    assert por[("z2835.mala", M)] == "o Centro de custo do salvado é Celular, não Mala"
    assert por[("b114.20", F)].startswith("o parêntese não fecha")
    # O que grava, por chave: z2836.mala leva os dois campos numa linha nova; b113.20 já tem linha.
    alvos = {a.chave: (a.fabricante, a.modelo_id, a.criar) for a in plano.gravam}
    assert alvos == {
        "b072.14": ("DT - PPDT804 - DT07", None, True),
        "b113.20": ("OM - PPB012 - Black", None, False),
        "b114.20": ("OM - PPB012 - Champagne", None, True),
        "b117.20": ("LAP-DT2588 - Black", None, True),
        "b106.24": ("OM - PPB106 - Sakura Pollen", None, True),
        "z2836.mala": ("DT - PPDT804 - DT07", ids["P2 Arco"], True),
    }
    assert plano.com_mais == ["b072.14+a001"] and plano.kits == 1
    c = plano.contagens()
    assert (c[G], c[PM], c[J], c[E], c[S]) == (6, 1, 2, 3, 2)
    assert c["linhas novas em produto_regras (a carga cria)"] == 5
    a_mais, faltando = plano.sem_parentese_diferente()
    assert a_mais == ["z2834.mala"] and "b025.12" not in faltando and len(faltando) == 34
    # A saída: código | valor novo | situação, na ordem das situações.
    saida: list[str] = []
    carga.imprimir(plano, gravar=False, saida=saida.append)
    assert (
        "  b114.20 | OM - PPB012 - Champagne | gravar — o parêntese não fecha no Nome (Nome "
        "cortado no fim)" in saida
    )
    assert "  b117.20 | LAP-DT2588 - Black | gravar" in saida
    assert "  z2836.mala | Produto modelo: P2 Arco | produto modelo" in saida
    assert (
        "  b056.8 | DT - DTLG056 - DT02 | já tinha — hoje: “PP-DT056 próprio” (não troco)" in saida
    )
    assert "  b025.12 | — | sem parêntese" in saida
    assert saida.index("  b117.20 | LAP-DT2588 - Black | gravar") < saida.index(
        "  z2836.mala | Produto modelo: P2 Arco | produto modelo"
    )
    assert "  gravar: 6" in saida and "  sem parêntese: 2 (o pedido lista 35)" in saida
    assert "\nMaior valor novo: 27 letras (b106.24)" in saida


# ================================================================ o ERP


CABECALHO_ERP = (
    "Código;Descrição;Tipo;Situação;Unidade;Custo inicial;GTIN;GTIN tributário;Peso bruto;"
    "Largura cm;Altura cm;Profundidade cm;Categoria;NCM;Origem"
)


def _csv_do_erp(produtos: list[carga.ProdutoErp]) -> str:
    linhas = [CABECALHO_ERP]
    for p in produtos:
        cat = f"Bagagem > {p.categoria}" if p.categoria else ""
        linhas.append(f"{p.sku};{p.nome};{p.tipo};{p.situacao};UN;;;;;;;;{cat};;")
    return "﻿" + "\n".join(linhas) + "\n"


async def test_le_o_csv_de_produtos_do_erp_pela_rede_interna():
    produtos = _produtos()
    pedidos: list[httpx.Request] = []

    def _responde(req: httpx.Request) -> httpx.Response:
        pedidos.append(req)
        return httpx.Response(200, content=_csv_do_erp(produtos).encode("utf-8"))

    texto = await carga.buscar_produtos_do_erp(httpx.MockTransport(_responde))
    lidos = carga.ler_produtos_csv(texto)
    assert lidos == produtos
    assert pedidos[0].url.path == "/api/erp-local/products.csv"
    assert pedidos[0].headers["X-ERP-Role"] == "user"
    # O apóstrofo de proteção do ERP sai.
    assert carga.ler_produtos_csv(CABECALHO_ERP + "\n'-x1;'=Nome;simple;active")[0].nome == "=Nome"

    def _erro(req: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    with pytest.raises(carga.CargaError, match="O ERP respondeu 503"):
        await carga.buscar_produtos_do_erp(httpx.MockTransport(_erro))
    with pytest.raises(carga.CargaError, match="não tem as colunas"):
        carga.ler_produtos_csv("Código;NCM\nb001;12345678")


# ================================================================ com banco


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user):
    pessoa = await make_user(role=UserRole.ADMIN)
    # A lista do Produtos 2 (a margem herdada) lê esta tabela, que só a migration cria; vazia.
    await db.execute(
        text(
            f'CREATE TABLE IF NOT EXISTS "{SCHEMA}".pricing_product_variant ('
            " pricing_product_id uuid NOT NULL, segment_id uuid, variant_norm text NOT NULL,"
            " vlen int NOT NULL)"
        )
    )
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    modelo = ProdutoCadastroTipo(nome="Modelo", chave=CHAVE_MODELO)
    mala, celular = CentroCusto(nome="Mala"), CentroCusto(nome="Celular")
    db.add_all([tag, modelo, mala, celular])
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tag.id, nome=t) for t in TAGS)
    modelos = {
        n: ProdutoCadastro(tipo_id=modelo.id, nome=n, centro_custo_id=mala.id)
        for n in [*carga.SALVADOS.values(), "M1 Listrada"]
    }
    # O mesmo nome em outro centro não é destino.
    outro = ProdutoCadastro(tipo_id=modelo.id, nome="P2 Arco", centro_custo_id=celular.id)
    db.add_all([*modelos.values(), outro])
    await db.flush()
    db.add_all(
        [
            ProdutoRegra(sku_base="b056.8", produto_modelo_fabricante="PP-DT056 próprio"),
            ProdutoRegra(sku_base="b113.20", margem_min=Decimal("0.1"), atualizado_por=pessoa.id),
            ProdutoRegra(sku_base="b200.20", centro_custo_id=celular.id),
            ProdutoRegra(sku_base="z2835.mala", centro_custo_id=celular.id),
            ProdutoRegra(sku_base="z2834.mala", produto_modelo_id=modelos["M1 Listrada"].id),
        ]
    )
    await db.commit()
    # Só os ids: o rollback da simulação expira os objetos da sessão.
    yield SimpleNamespace(pessoa=pessoa.id, modelos={n: m.id for n, m in modelos.items()})
    await db.rollback()
    await db.execute(text(f'DROP TABLE IF EXISTS "{SCHEMA}"."{COPIA}"'))
    await db.commit()


async def _regras(db: AsyncSession) -> dict[str, tuple]:
    rows = (
        await db.execute(
            select(
                ProdutoRegra.sku_base,
                ProdutoRegra.produto_modelo_fabricante,
                ProdutoRegra.produto_modelo_id,
                ProdutoRegra.margem_min,
                ProdutoRegra.atualizado_por,
                ProdutoRegra.atualizado_em,
            )
        )
    ).all()
    return {r[0]: tuple(r[1:]) for r in rows}


async def test_simular_nao_grava_nada(db: AsyncSession, cena):
    antes = await _regras(db)
    saida: list[str] = []
    with _Comandos() as comandos:
        plano, feito = await carga.rodar(db, _produtos(), gravar=False, saida=saida.append)
    assert comandos.sql and not (ESCRITA & set(comandos.sql)), Counter(comandos.sql)
    assert feito == Counter() and await _regras(db) == antes
    # O Centro de custo é o da tela: b200.20 (Celular escolhido no cadastro) e z2835.mala ficam
    # fora do Mala; o resto pela categoria.
    assert {a.chave for a in plano.gravam} == {
        "b072.14",
        "b113.20",
        "b114.20",
        "b117.20",
        "b106.24",
        "z2836.mala",
    }
    assert not any(i.codigo == "b200.20" for i in plano.itens)
    z2836 = plano.alvos["z2836.mala"]
    assert z2836.modelo_id == cena.modelos["P2 Arco"], "o P2 Arco do centro Mala"
    assert saida[0].startswith("M-513 — Produto modelo fabricante das malas: SIMULAÇÃO")
    assert saida[-1] == "\nSIMULAÇÃO — nada foi gravado. Para gravar: --gravar"


async def test_linha_de_comando_simula_por_conexao_so_leitura(
    db: AsyncSession, cena, tmp_path, capsys
):
    antes = await _regras(db)
    arquivo = tmp_path / "produtos.csv"
    arquivo.write_text(_csv_do_erp(_produtos()), encoding="utf-8")
    lista = tmp_path / "m513.csv"
    assert (
        await carga._rodar(carga._argumentos(["--produtos-csv", str(arquivo), "--csv", str(lista)]))
        == 0
    )
    fora = capsys.readouterr().out
    assert "SIMULAÇÃO, nada é gravado" in fora
    assert "  b114.20 | OM - PPB012 - Champagne | gravar" in fora
    assert await _regras(db) == antes
    linhas = lista.read_text(encoding="utf-8-sig").splitlines()
    assert linhas[0] == "Código;Nome;Campo;Valor novo;Situação;Detalhe"
    assert any(x.startswith("b117.20;") and ";LAP-DT2588 - Black;gravar;" in x for x in linhas)
    engine = carga._engine_so_leitura()
    try:
        async with engine.connect() as conn:
            with pytest.raises(Exception, match="read-only"):
                await conn.execute(
                    text(f'UPDATE "{SCHEMA}".produto_regras SET produto_modelo_fabricante = NULL')
                )
    finally:
        await engine.dispose()
    with pytest.raises(SystemExit):
        carga._argumentos(["--simular", "--gravar"])
    # Sem cópia, o desfazer não tem o que fazer.
    assert await carga._rodar(carga._argumentos(["--desfazer"])) == 0
    assert "Nada a desfazer: não achei nenhuma cópia desta carga." in capsys.readouterr().out


async def test_gravar_cria_e_preenche_guarda_a_copia_e_o_historico(db: AsyncSession, cena):
    antes = await _regras(db)
    saida: list[str] = []
    plano, feito = await carga.rodar(db, _produtos(), gravar=True, saida=saida.append, dia=DIA)
    depois = await _regras(db)
    p2 = cena.modelos["P2 Arco"]
    assert {b: v[:2] for b, v in depois.items()} == {
        "b072.14": ("DT - PPDT804 - DT07", None),
        "b113.20": ("OM - PPB012 - Black", None),
        "b114.20": ("OM - PPB012 - Champagne", None),
        "b117.20": ("LAP-DT2588 - Black", None),
        "b106.24": ("OM - PPB106 - Sakura Pollen", None),
        "z2836.mala": ("DT - PPDT804 - DT07", p2),
        # Não mudam: valor próprio, centro Celular, Produto modelo já escolhido.
        "b056.8": ("PP-DT056 próprio", None),
        "b200.20": (None, None),
        "z2835.mala": (None, None),
        "z2834.mala": (None, cena.modelos["M1 Listrada"]),
    }
    assert "b072.14.20" not in depois, "o kit fica em branco"
    # O resto da linha não muda; sem pessoa (a carga é do sistema).
    assert depois["b113.20"][2] == Decimal("0.1000") and depois["b113.20"][3] is None
    assert feito["linhas gravadas"] == 6 and feito["  (linhas novas)"] == 5
    assert feito["Produto modelo gravado (salvados)"] == 1
    assert feito["linhas na cópia"] == 6 and feito[carga.ROTULO_MUDARAM] == 0
    copia = (
        await db.execute(
            text(
                "SELECT sku_base, linha_criada, produto_modelo_fabricante, atualizado_por, "
                "produto_modelo_fabricante_novo, produto_modelo_id_novo, linha_deixada "
                f'FROM "{SCHEMA}"."{COPIA}" ORDER BY sku_base'
            )
        )
    ).all()
    assert [tuple(r[:6]) for r in copia] == [
        ("b072.14", True, None, None, "DT - PPDT804 - DT07", None),
        ("b106.24", True, None, None, "OM - PPB106 - Sakura Pollen", None),
        ("b113.20", False, None, cena.pessoa, "OM - PPB012 - Black", None),
        ("b114.20", True, None, None, "OM - PPB012 - Champagne", None),
        ("b117.20", True, None, None, "LAP-DT2588 - Black", None),
        ("z2836.mala", True, None, None, "DT - PPDT804 - DT07", p2),
    ]
    deixada = copia[-1][6]
    deixada = json.loads(deixada) if isinstance(deixada, str) else deixada
    assert deixada["produto_modelo_id"] == str(p2) and "atualizado_em" not in deixada
    assert f"\nGravado. Cópia das linhas em {COPIA} (6 linhas)." in saida
    # Histórico: um evento do sistema, com o motivo da Prévia 100 e as 6 linhas.
    eventos = (await db.execute(select(HistoricoEvento))).scalars().all()
    assert [(e.acao, e.ator_nome, e.ator_id, e.n_alteracoes) for e in eventos] == [
        (carga.MOTIVO, NOME_SISTEMA, None, 6)
    ]
    assert carga.MOTIVO == "Prévia 100: fabricante tirado do parêntese do Nome"
    alteracoes = (
        (
            await db.execute(
                select(HistoricoAlteracao).where(HistoricoAlteracao.req_id == eventos[0].req_id)
            )
        )
        .scalars()
        .all()
    )
    assert {(a.tabela, a.operacao, a.ator_id) for a in alteracoes} == {
        ("produto_regras", "I", ATOR_SISTEMA),
        ("produto_regras", "U", ATOR_SISTEMA),
    }
    assert sorted(a.rotulo for a in alteracoes) == sorted(
        ["b072.14", "b106.24", "b113.20", "b114.20", "b117.20", "z2836.mala"]
    )
    # De novo: nada muda e nenhuma cópia nova (tudo "já tinha").
    saida2: list[str] = []
    plano2, feito2 = await carga.rodar(db, _produtos(), gravar=True, saida=saida2.append, dia=DIA)
    assert plano2.gravam == [] and feito2 == Counter()
    assert saida2[-1] == "\nNada a gravar (nenhuma chave muda): nenhuma cópia criada."
    assert len(plano2.com(carga.JA_TINHA)) == 9
    assert await _regras(db) == depois
    n = (await db.execute(text(f'SELECT count(*) FROM "{SCHEMA}"."{COPIA}"'))).scalar_one()
    assert n == 6
    del antes


async def test_historico_em_partes_de_ate_200_linhas(db: AsyncSession, cena, monkeypatch):
    monkeypatch.setattr(carga, "POR_EVENTO", 4)
    await carga.rodar(db, _produtos(), gravar=True, saida=lambda _: None, dia=DIA)
    eventos = (
        (await db.execute(select(HistoricoEvento).order_by(HistoricoEvento.id))).scalars().all()
    )
    assert [(e.acao, e.n_alteracoes) for e in eventos] == [
        (f"{carga.MOTIVO} (parte 1 de 2)", 4),
        (f"{carga.MOTIVO} (parte 2 de 2)", 2),
    ]


async def test_desfazer_volta_tudo_e_apaga_as_linhas_criadas(db: AsyncSession, cena):
    antes = await _regras(db)
    await carga.rodar(db, _produtos(), gravar=True, saida=lambda _: None, dia=DIA)
    # Simular o desfazer não muda nada.
    gravado = await _regras(db)
    saida: list[str] = []
    voltas, feito = await carga.desfazer(db, gravar=False, saida=saida.append)
    assert feito == Counter() and await _regras(db) == gravado
    assert Counter(v.acao for v in voltas) == Counter({carga.APAGAR: 5, carga.DEVOLVER: 1})
    assert saida[0] == (
        f"M-513 — DESFAZER pela cópia {COPIA}: SIMULAÇÃO, nada é gravado (para desfazer, "
        "--desfazer --gravar)"
    )
    # Desfazer de verdade: volta ao que era (os campos, quem e quando), as 5 linhas criadas somem.
    voltas, feito = await carga.desfazer(db, gravar=True, saida=lambda _: None)
    assert feito[carga.APAGAR] == 5 and feito[carga.DEVOLVER] == 1
    assert await _regras(db) == antes
    eventos = (
        (await db.execute(select(HistoricoEvento).order_by(HistoricoEvento.id))).scalars().all()
    )
    assert [e.acao for e in eventos] == [carga.MOTIVO, carga.MOTIVO_DESFAZER]
    assert eventos[1].n_alteracoes == 6
    # De novo: nada mais a desfazer (as linhas da cópia ficam marcadas).
    voltas2, feito2 = await carga.desfazer(db, gravar=True, saida=lambda _: None)
    assert voltas2 == [] and feito2 == Counter()
    pendentes = (
        await db.execute(
            text(f'SELECT count(*) FROM "{SCHEMA}"."{COPIA}" WHERE desfeito_em IS NULL')
        )
    ).scalar_one()
    assert pendentes == 0


async def test_desfazer_nao_mexe_no_que_alguem_mudou_depois(db: AsyncSession, cena):
    await carga.rodar(db, _produtos(), gravar=True, saida=lambda _: None, dia=DIA)
    async with _db.SessionLocal() as outra:
        # Alguém trocou o fabricante que a carga pôs (fica).
        (await outra.get(ProdutoRegra, "b072.14")).produto_modelo_fabricante = "DT - OUTRO"
        # Alguém preencheu outro campo numa linha criada pela carga (a linha fica; o campo volta).
        (await outra.get(ProdutoRegra, "z2836.mala")).margem_min = Decimal("0.2")
        # Alguém apagou uma linha criada pela carga (nada a fazer).
        await outra.delete(await outra.get(ProdutoRegra, "b117.20"))
        # Alguém mudou outro campo numa linha que já existia (o campo volta; quem/quando ficam).
        (await outra.get(ProdutoRegra, "b113.20")).margem_min = Decimal("0.3")
        await outra.commit()
    saida: list[str] = []
    voltas, feito = await carga.desfazer(db, gravar=True, saida=saida.append)
    acoes = {v.chave: v.acao for v in voltas}
    assert acoes == {
        "b072.14": "",
        "z2836.mala": carga.ESVAZIAR,
        "b117.20": carga.JA_FOI,
        "b113.20": carga.DEVOLVER,
        "b114.20": carga.APAGAR,
        "b106.24": carga.APAGAR,
    }
    r = await _regras(db)
    assert r["b072.14"][0] == "DT - OUTRO"
    assert r["z2836.mala"][:3] == (None, None, Decimal("0.2000"))
    assert "b117.20" not in r and "b114.20" not in r and "b106.24" not in r
    assert r["b113.20"][0] is None and r["b113.20"][2] == Decimal("0.3000")
    assert any(
        x.startswith(
            "  b072.14 | fabricante “DT - PPDT804 - DT07” → “” | NÃO mexo — o campo foi trocado"
        )
        for x in saida
    )
    # O que não foi mexido continua pendente na cópia (aparece de novo no próximo desfazer).
    pendentes = (
        (
            await db.execute(
                text(f'SELECT sku_base FROM "{SCHEMA}"."{COPIA}" WHERE desfeito_em IS NULL')
            )
        )
        .scalars()
        .all()
    )
    assert list(pendentes) == ["b072.14"]


async def test_gravar_nao_mexe_no_que_mudou_entre_o_plano_e_a_trava(
    db: AsyncSession, cena, monkeypatch
):
    carregar = carga.carregar_plano

    async def carregar_e_alguem_grava(session: AsyncSession, produtos) -> carga.Plano:
        plano = await carregar(session, produtos)
        async with _db.SessionLocal() as outra:
            # Alguém digitou o fabricante numa linha que existia…
            (await outra.get(ProdutoRegra, "b113.20")).produto_modelo_fabricante = "OM - DIGITADO"
            # …e criou a linha de outra chave (o plano viu "sem linha").
            outra.add(ProdutoRegra(sku_base="b114.20", margem_min=Decimal("0.05")))
            await outra.commit()
        return plano

    monkeypatch.setattr(carga, "carregar_plano", carregar_e_alguem_grava)
    saida: list[str] = []
    plano, feito = await carga.rodar(db, _produtos(), gravar=True, saida=saida.append, dia=DIA)
    r = await _regras(db)
    assert r["b113.20"][0] == "OM - DIGITADO", "o que a pessoa digitou fica"
    assert r["b114.20"][0] is None and r["b114.20"][2] == Decimal("0.0500")
    assert r["b072.14"][0] == "DT - PPDT804 - DT07"
    assert [a.chave for a in plano.mudaram] == ["b113.20", "b114.20"]
    assert feito[carga.ROTULO_MUDARAM] == 2 and feito["linhas gravadas"] == 4
    assert any(t.startswith("\nMudaram durante a carga — NÃO mexi") for t in saida)
    assert (
        "  b114.20: o plano viu sem linha; na hora de gravar, “” (Produto modelo —, Centro de "
        "custo —)" in saida
    )
    copia = (
        await db.execute(text(f'SELECT sku_base FROM "{SCHEMA}"."{COPIA}" ORDER BY sku_base'))
    ).scalars()
    assert list(copia) == ["b072.14", "b106.24", "b117.20", "z2836.mala"]
