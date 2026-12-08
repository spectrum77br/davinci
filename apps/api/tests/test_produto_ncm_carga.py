"""M-273 parte B (02/12/2026): a carga única do NCM e da DUIMP da Importação para o produto.

Cobre (a lista TESTES do pedido): conferir não grava; gravar só preenche o vazio e nunca troca nem
apaga (nem a Importação); duas vezes = uma; erro no meio = nada gravado; os motivos do item 6
("NCM inválido", "DUIMP inválida", "Valores diferentes entre tags", "Código fora do Estoque";
dg087.pi vale pelo dg087.ci); o relatório do item 8 (colunas, A–Z, NCM 8517.13.00, "—", os textos
da Situação, "a carregar" no conferir); NOTA IGUAL: a DUIMP da nota/etiqueta não muda (e a guarda
desfaz tudo quando mudaria); e a leitura do CSV do ERP (arquivo e rede interna). Só dados FALSOS;
nenhuma rede de verdade.

M-318 (03/12/2026): a opção `duimp_segmento` — a DUIMP do segmento só nos 16 códigos da lista
(uma vez; fora da lista nada; cada motivo; inativo; bp001 em branco e preenchido; texto trocado
entre o conferir e o gravar e durante o gravar; sem a opção; duas vezes = uma; conferir não grava;
erro no meio; a nota igual com as chaves da M-277 desligadas e ligadas).
"""

from __future__ import annotations

import re
import uuid
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import pytest_asyncio
from openpyxl import load_workbook
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import (
    ImportProduct,
    Product,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    ProdutoRegraCondicao,
    Segment,
    User,
    UserRole,
    UserStatus,
)
from app.models.produto_cadastro import CHAVE_CONDICAO, CHAVE_TAG_ENVIO
from app.services import nf_emissao_gerar as nf
from app.services import produto_ncm_carga as carga


@pytest.fixture(autouse=True)
def _duimp_com_a_importacao(monkeypatch: pytest.MonkeyPatch) -> None:
    """M-516 (06/12/2026): a "Só o produto" (NF_DUIMP_SO_PRODUTO) passou a nascer ligada. Este
    módulo foi escrito com a regra de antes (a DUIMP da Importação primeiro) e desliga a chave só
    nele (o teste que liga, liga por cima); o padrão novo e a volta estão em
    test_nf_duimp_so_produto_m406."""
    monkeypatch.setattr(get_settings(), "nf_duimp_so_produto", False)


pytestmark = pytest.mark.asyncio

TAGS = (".cd", ".ci", ".pi", ".ra", ".sa", ".sp")
DUIMP_DG053 = "produto importado duimp 26BR0001329175-1 e 26BR0001193241-5"
DUIMP_LONGA = "produto importado pela duimp " + "26BR0001329175-1 " * 6  # mais de 75 letras

# (categoria, código, NCM, DUIMP) — a Importação do cenário.
IMPORTACAO = (
    ("celular", "dg053.ci", "8517.13.00", DUIMP_DG053),
    ("celular", "dg087.pi", "85171300", "duimp 26BR2"),
    ("celular", "dg111.pi", "85171300", DUIMP_LONGA),
    ("eletro", "uaf001m1.110", "8516.60.00", None),
    ("eletro", "uaf001m1.220", "851660", "DUIMP 1 | DUIMP 2"),
    ("mala", "b001.12", "4202.12.10", "duimp mala 26BR3"),
    ("celular", "dg060.ci", "8517.13.00", "D1"),
    ("celular", "dg060.sp", "8517.12.31", "D1"),
    ("celular", "dg090.ci", None, "DA"),
    ("celular", "dg090.sp", "", "DB"),
    ("celular", "dg070.ci", "8517.13.00", "  "),
    ("celular", "x999.ci", "85171300", "D9"),
    ("celular", "z500", "8517.13.00", "D5"),
    ("mala", "bp001", None, None),
)

CSV_ERP = (
    "﻿Código;Descrição;Tipo;Situação;NCM;CEST\n"
    "dg053.ci;Celular DG053 Azul;simple;active;95030080;\n"
    "dg053.sp;Celular DG053 Azul SP;simple;active;95030080;\n"
    "dg053.sp+a001.sp;Kit DG053 + capa;kit;active;85171300;\n"
    "a001.sp;Capa A001;simple;active;39269090;\n"
    "dg087.ci;Celular DG087;simple;active;85171300;\n"
    "dg111.pi;Celular DG111;simple;active;;\n"
    "uaf001m1.110;Airfryer 110V;simple;active;85166000;\n"
    "uaf001m1.220;Airfryer 220V;simple;inactive;85166000;\n"
    "b001.12;Mala Lisa 12;simple;active;42021210;\n"
    "b001.12.sp;Mala Lisa 12 SP;simple;active;42021210;\n"
    "dg060.ci;Celular DG060;simple;active;85171300;\n"
    "dg090.ci;Celular DG090;simple;active;85171300;\n"
    "dg070.ci;Celular DG070;simple;active;85171300;\n"
    "bp001;Bolsa BP001;simple;active;;\n"
    "z500;Produto excluído;simple;deleted;85171300;\n"
)

COLUNAS = [
    "Código",
    "Descrição",
    "NCM da Importação",
    "NCM já no produto",
    "NCM do cadastro fiscal",
    "DUIMP da Importação",
    "DUIMP já no produto",
    "Situação",
]


@pytest_asyncio.fixture
async def cena(db: AsyncSession):
    """As tags de envio, a Importação e dois produtos que já têm algo: b001.12 (NCM e DUIMP, que
    a carga nunca troca) e dg070 (só a Margem mín, que fica)."""
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    db.add(tag)
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tag.id, nome=t) for t in TAGS)
    db.add_all(ImportProduct(categoria=c, sku=s, ncm=n, duimp=d) for c, s, n, d in IMPORTACAO)
    db.add(ProdutoRegra(sku_base="b001.12", ncm="42021290", duimp_padrao="DUIMP antiga"))
    db.add(ProdutoRegra(sku_base="dg070", margem_min=Decimal("0.12")))
    await db.commit()
    return SimpleNamespace(cadastro=carga.ler_csv(CSV_ERP))


async def _regras(db: AsyncSession) -> dict[str, tuple]:
    rows = (
        await db.execute(
            select(
                ProdutoRegra.sku_base,
                ProdutoRegra.ncm,
                ProdutoRegra.duimp_padrao,
                ProdutoRegra.margem_min,
                ProdutoRegra.atualizado_em,
            ).execution_options(populate_existing=True)
        )
    ).all()
    return {r[0]: tuple(r[1:]) for r in rows}


async def _importacao(db: AsyncSession) -> list[tuple]:
    rows = (
        await db.execute(
            select(
                ImportProduct.categoria,
                ImportProduct.sku,
                ImportProduct.ncm,
                ImportProduct.duimp,
                ImportProduct.updated_at,
            ).order_by(ImportProduct.sku, ImportProduct.categoria)
        )
    ).all()
    return [tuple(r) for r in rows]


def _planilha(caminho: Path) -> tuple[list[str], list[list[str]], dict[str, int]]:
    wb = load_workbook(caminho)
    ws = wb["NCM e DUIMP"]
    linhas = [[c.value for c in row] for row in ws.iter_rows()]
    resumo = {
        row[0].value: row[1].value
        for row in wb["Resumo"].iter_rows(min_row=5)
        if row[0].value is not None
    }
    return linhas[0], linhas[1:], resumo


def _situacao(linhas: list[list[str]], codigo: str) -> str:
    return next(row[7] for row in linhas if row[0] == codigo)


def _linha(linhas: list[list[str]], codigo: str) -> list[str]:
    return next(row for row in linhas if row[0] == codigo)


# ================================================================ o CSV do ERP


def test_ler_csv_do_erp():
    cad = carga.ler_csv(
        "﻿Código;Descrição;Situação;NCM\n"
        "dg053.ci;Celular;active;8517.13.00\n"
        "'-x01;Com apóstrofo;active;\n"
        "DG054.CI;Maiúsculo;deleted;85171300\n"
        "dg054.ci;O ativo vence;active;95030080\n"
        ";sem código;active;85171300\n"
    )
    assert cad.fiscal("dg053.ci") == "85171300"
    assert cad.fiscal(" DG053.CI ") == "85171300"
    assert cad.por_sku["-x01"].descricao == "Com apóstrofo"
    assert cad.fiscal("-x01") is None
    assert cad.por_sku["dg054.ci"].descricao == "O ativo vence"
    assert cad.fiscal("dg054.ci") == "95030080"
    assert len(cad.por_sku) == 3
    with pytest.raises(carga.CargaError, match="Código e NCM"):
        carga.ler_csv("Código;Descrição\nx;y\n")
    with pytest.raises(carga.CargaError):
        carga.ler_csv("")


async def test_csv_pela_rede_interna_como_pessoa_comum_e_erro_para():
    vistos: list[httpx.Request] = []

    def _responde(request: httpx.Request) -> httpx.Response:
        vistos.append(request)
        return httpx.Response(200, content=CSV_ERP.encode("utf-8"))

    texto = await carga.buscar_csv_do_erp(httpx.MockTransport(_responde))
    assert carga.ler_csv(texto).fiscal("dg053.ci") == "95030080"
    assert vistos[0].url.path == "/api/erp-local/products.csv"
    assert vistos[0].method == "GET"
    assert vistos[0].headers["X-ERP-Role"] == "user"
    assert vistos[0].headers["X-ERP-Actor"] == carga.ATOR_ERP

    for resposta in (
        lambda r: httpx.Response(503),
        lambda r: (_ for _ in ()).throw(httpx.ConnectError("fora", request=r)),
    ):
        with pytest.raises(carga.CargaError, match="Nada foi gravado"):
            await carga.buscar_csv_do_erp(httpx.MockTransport(resposta))


def _csv_do_erp_de_verdade(tmp_path: Path) -> str:
    """M-488: o CSV que o ERP de hoje exporta (GET /api/erp-local/products.csv, sem as colunas dos
    23 campos que saíram do produto), com os mesmos produtos do CSV_ERP. SQLite temporário, sem
    rede."""
    from fastapi.testclient import TestClient

    from app.erp_local import product_details
    from app.erp_local.api import create_app

    app = create_app(tmp_path / "erp_m488.sqlite3")
    erp = app.state.erp
    # 07/12/2026 (M-624): o product.delete confere os lotes abertos da Compras que o robô lê;
    # aqui, a leitura de agora, sem lote nenhum.
    from app.erp_local import lotes_abertos

    lotes_abertos.guardar(erp, [])
    linhas = [linha.split(";") for linha in CSV_ERP.lstrip("\ufeff").splitlines()[1:]]
    # Os simples primeiro; o kit depois das peças.
    for sku, nome, tipo, _situacao_erp, _ncm, _cest in sorted(linhas, key=lambda r: r[2] == "kit"):
        pedido = {"sku": sku, "name": nome, "kind": tipo}
        if tipo == "kit":
            pedido["components"] = [{"sku": peca, "quantity": "1"} for peca in sku.split("+")]
        erp.command(f"m488-{sku}", "product.create", pedido)
    for sku, _nome, _tipo, situacao, ncm, _cest in linhas:
        if ncm or situacao == "inactive":
            pedido = {
                "sku": sku,
                "version": 0,
                "data": {"status": "inactive"} if situacao == "inactive" else {},
            }
            if ncm:
                pedido["tax"] = {"version": 0, "data": {"ncm": ncm}, "reason": "teste M-488"}
            erp.command(f"m488-fiscal-{sku}", "product.update", pedido)
        if situacao == "deleted":
            with erp.connection() as banco:
                versao = product_details.details(banco, sku)["version"]
            erp.command(
                f"m488-apaga-{sku}", "product.delete", {"items": [{"sku": sku, "version": versao}]}
            )
    resposta = TestClient(app, base_url="http://127.0.0.1:8765").get("/api/erp-local/products.csv")
    assert resposta.status_code == 200
    return resposta.content.decode("utf-8")


async def test_m488_a_carga_le_o_csv_novo_do_erp_so_conferindo(cena, db: AsyncSession, tmp_path):
    """(d) da M-488 e da M-489: a carga do NCM lê o CSV novo do ERP (sem Marca, Tags, Peso
    líquido… e, desde a M-489, sem CEST; desde a M-490, sem Preço próprio) pelo nome da coluna e
    chega ao mesmo plano do CSV de antes (que tinha a coluna CEST). Só conferir: nada gravado."""
    novo = _csv_do_erp_de_verdade(tmp_path)
    cabecalho = novo.lstrip("\ufeff").splitlines()[0].split(";")
    assert {"Código", "Descrição", "Situação", "NCM", "Origem"} <= set(cabecalho)
    assert not {"Marca", "Tags", "Peso líquido", "Estoque mínimo", "DUN"} & set(cabecalho)
    assert "CEST" not in cabecalho and "CEST" in CSV_ERP.splitlines()[0]  # M-489
    assert "Preço próprio" not in cabecalho  # M-490
    cadastro = carga.ler_csv(novo)
    assert cadastro.por_sku == cena.cadastro.por_sku
    regras_antes, importacao_antes = await _regras(db), await _importacao(db)
    de_antes = await carga.rodar(
        db, gravar_agora=False, cadastro=cena.cadastro, saida=tmp_path / "antes.xlsx"
    )
    de_agora = await carga.rodar(
        db, gravar_agora=False, cadastro=cadastro, saida=tmp_path / "agora.xlsx"
    )
    assert (de_agora.ncm, de_agora.duimp) == (de_antes.ncm, de_antes.duimp)
    assert _planilha(tmp_path / "agora.xlsx")[1] == _planilha(tmp_path / "antes.xlsx")[1]
    assert await _regras(db) == regras_antes
    assert await _importacao(db) == importacao_antes


# ================================================================ CONFERIR


async def test_conferir_nao_grava_e_o_relatorio_do_item_8(cena, db: AsyncSession, tmp_path):
    regras_antes = await _regras(db)
    importacao_antes = await _importacao(db)
    saida = tmp_path / "conferir.xlsx"
    saidas: list[str] = []
    plano = await carga.rodar(
        db, gravar_agora=False, cadastro=cena.cadastro, saida=saida, escrever=saidas.append
    )
    # Nada gravado: nem o produto, nem a Importação.
    assert await _regras(db) == regras_antes
    assert await _importacao(db) == importacao_antes
    assert plano.ncm == {
        "dg053": "85171300",
        "dg087": "85171300",
        "dg111": "85171300",
        "uaf001m1.110": "85166000",
        "dg070": "85171300",
    }
    assert plano.duimp == {"dg053": DUIMP_DG053, "dg087": "duimp 26BR2", "dg060": "D1"}

    cabecalho, linhas, resumo = _planilha(saida)
    assert cabecalho == COLUNAS
    # Uma linha por linha da Importação, A–Z pelo código.
    assert [row[0] for row in linhas] == [
        "b001.12",
        "bp001",
        "dg053.ci",
        "dg060.ci",
        "dg060.sp",
        "dg070.ci",
        "dg087.pi",
        "dg090.ci",
        "dg090.sp",
        "dg111.pi",
        "uaf001m1.110",
        "uaf001m1.220",
        "x999.ci",
        "z500",
    ]
    # O exemplo do pedido: NCM 8517.13.00 (cadastro fiscal 9503.00.80) e a DUIMP longa de 2.
    assert _linha(linhas, "dg053.ci") == [
        "dg053.ci",
        "Celular DG053 Azul",
        "8517.13.00",
        "—",
        "9503.00.80",
        DUIMP_DG053,
        "—",
        "NCM a carregar · NCM diferente do cadastro fiscal · DUIMP a carregar",
    ]
    # dg087.pi vale pelo dg087.ci (a Descrição é a dele); sem o mesmo código no cadastro fiscal.
    assert _linha(linhas, "dg087.pi")[:5] == [
        "dg087.pi",
        "Celular DG087",
        "8517.13.00",
        "—",
        "—",
    ]
    assert _situacao(linhas, "dg087.pi") == (
        "NCM a carregar · Sem NCM no cadastro fiscal · DUIMP a carregar"
    )
    assert _situacao(linhas, "dg111.pi") == (
        "NCM a carregar · Sem NCM no cadastro fiscal · DUIMP inválida"
    )
    assert _situacao(linhas, "uaf001m1.110") == "NCM a carregar · Sem DUIMP na Importação"
    # O inválido sai como foi digitado.
    assert _linha(linhas, "uaf001m1.220")[2] == "851660"
    assert _situacao(linhas, "uaf001m1.220") == "NCM inválido · DUIMP inválida"
    # Já no produto: nada muda; o NCM do produto é o comparado com o cadastro fiscal.
    assert _linha(linhas, "b001.12")[2:8] == [
        "4202.12.10",
        "4202.12.90",
        "4202.12.10",
        "duimp mala 26BR3",
        "DUIMP antiga",
        "NCM já no produto · NCM diferente do cadastro fiscal · DUIMP já no produto",
    ]
    assert _situacao(linhas, "dg060.ci") == "Valores diferentes entre tags · DUIMP a carregar"
    assert _situacao(linhas, "dg060.sp") == (
        "Valores diferentes entre tags · Sem NCM no cadastro fiscal · DUIMP a carregar"
    )
    assert _situacao(linhas, "dg090.ci") == "Sem NCM na Importação · Valores diferentes entre tags"
    assert _situacao(linhas, "dg090.sp") == (
        "Sem NCM na Importação · Sem NCM no cadastro fiscal · Valores diferentes entre tags"
    )
    assert _situacao(linhas, "dg070.ci") == "NCM a carregar · Sem DUIMP na Importação"
    assert _linha(linhas, "x999.ci")[1] == "—"
    assert _situacao(linhas, "x999.ci") == "Código fora do Estoque · Sem NCM no cadastro fiscal"
    # Só excluído no Estoque = fora dele (o cadastro fiscal do mesmo código ainda vale).
    assert _situacao(linhas, "z500") == "Código fora do Estoque"
    assert _linha(linhas, "bp001")[2:8] == [
        "—",
        "—",
        "—",
        "—",
        "—",
        "Sem NCM na Importação · Sem NCM no cadastro fiscal · Sem DUIMP na Importação",
    ]
    # No conferir nada diz "carregado".
    assert not any("carregad" in row[7] for row in linhas)
    assert resumo["NCM a carregar (produtos)"] == 5
    assert resumo["NCM a carregar (produtos) — celular"] == 4
    assert resumo["NCM a carregar (produtos) — eletro"] == 1
    assert resumo["DUIMP a carregar (produtos)"] == 3
    assert resumo["Linhas da Importação"] == len(IMPORTACAO)
    assert any("nada foi gravado" in s for s in saidas)


async def test_saida_que_ja_existe_ou_sem_xlsx_para_antes(cena, db: AsyncSession, tmp_path):
    existe = tmp_path / "ja.xlsx"
    existe.write_bytes(b"x")
    for saida, motivo in (
        (existe, "já existe"),
        (tmp_path / "relatorio.csv", ".xlsx"),
        (tmp_path / "nao" / "existe.xlsx", "não existe"),
    ):
        with pytest.raises(carga.CargaError, match=motivo):
            await carga.rodar(db, gravar_agora=True, cadastro=cena.cadastro, saida=saida)
    assert await db.get(ProdutoRegra, "dg053") is None
    assert existe.read_bytes() == b"x"


# ================================================================ GRAVAR


async def test_gravar_preenche_so_o_vazio_e_nunca_troca(cena, db: AsyncSession, tmp_path):
    importacao_antes = await _importacao(db)
    b001_antes = (await _regras(db))["b001.12"]
    saida = tmp_path / "gravado.xlsx"
    await carga.rodar(db, gravar_agora=True, cadastro=cena.cadastro, saida=saida)
    regras = await _regras(db)
    assert {b: v[:3] for b, v in regras.items()} == {
        "dg053": ("85171300", DUIMP_DG053, None),
        "dg087": ("85171300", "duimp 26BR2", None),
        "dg111": ("85171300", None, None),
        "uaf001m1.110": ("85166000", None, None),
        "dg060": (None, "D1", None),
        # A Margem mín fica; só o NCM vazio foi preenchido.
        "dg070": ("85171300", None, Decimal("0.1200")),
        # Já tinha: nada muda (nem a hora).
        "b001.12": b001_antes[:3],
    }
    assert regras["b001.12"] == b001_antes
    # A Importação fica igual.
    assert await _importacao(db) == importacao_antes
    # O Histórico não registra a carga (não é pedido de pessoa): ninguém em atualizado_por.
    por = (await db.execute(select(ProdutoRegra.atualizado_por))).scalars().all()
    assert set(por) == {None}

    _, linhas, resumo = _planilha(saida)
    assert not (tmp_path / "gravado.xlsx.parcial").exists()
    assert _situacao(linhas, "dg053.ci") == (
        "NCM carregado · NCM diferente do cadastro fiscal · DUIMP carregada"
    )
    assert _situacao(linhas, "dg060.ci") == "Valores diferentes entre tags · DUIMP carregada"
    assert _situacao(linhas, "b001.12") == (
        "NCM já no produto · NCM diferente do cadastro fiscal · DUIMP já no produto"
    )
    # "Já no produto" é o que havia ANTES deste passo.
    assert _linha(linhas, "dg053.ci")[3] == "—" and _linha(linhas, "dg053.ci")[6] == "—"
    assert not any("a carregar" in row[7] for row in linhas)
    assert resumo["NCM carregado (produtos)"] == 5
    assert resumo["DUIMP carregada (produtos)"] == 3


async def test_gravar_duas_vezes_e_igual_a_uma(cena, db: AsyncSession, tmp_path):
    await carga.rodar(
        db, gravar_agora=True, cadastro=cena.cadastro, saida=tmp_path / "primeira.xlsx"
    )
    depois_da_primeira = await _regras(db)
    plano = await carga.rodar(
        db, gravar_agora=True, cadastro=cena.cadastro, saida=tmp_path / "segunda.xlsx"
    )
    assert plano.ncm == {} and plano.duimp == {}
    # Nada muda: nem os valores, nem a hora da última gravação.
    assert await _regras(db) == depois_da_primeira
    _, linhas, _ = _planilha(tmp_path / "segunda.xlsx")
    assert _situacao(linhas, "dg053.ci") == (
        "NCM já no produto · NCM diferente do cadastro fiscal · DUIMP já no produto"
    )
    assert _linha(linhas, "dg053.ci")[3] == "8517.13.00"
    assert not any("carregad" in row[7] or "a carregar" in row[7] for row in linhas)


async def test_gravar_nao_sobrescreve_o_que_alguem_digitou_depois_do_conferir(
    cena, db: AsyncSession, tmp_path
):
    """Conferir, alguém digita o NCM de dg053 no cadastro, gravar: o digitado fica."""
    await carga.rodar(db, gravar_agora=False, cadastro=cena.cadastro, saida=tmp_path / "c.xlsx")
    db.add(ProdutoRegra(sku_base="dg053", ncm="95030080"))
    await db.commit()
    plano = await carga.rodar(
        db, gravar_agora=True, cadastro=cena.cadastro, saida=tmp_path / "g.xlsx"
    )
    assert "dg053" not in plano.ncm and plano.duimp["dg053"] == DUIMP_DG053
    regra = await db.get(ProdutoRegra, "dg053", populate_existing=True)
    assert (regra.ncm, regra.duimp_padrao) == ("95030080", DUIMP_DG053)


async def test_erro_no_meio_nada_fica_gravado(cena, db: AsyncSession, tmp_path, monkeypatch):
    antes = await _regras(db)
    original = carga.gravar_base
    chamadas = {"n": 0}

    async def _quebra_na_terceira(session, base, ncm, duimp):
        chamadas["n"] += 1
        if chamadas["n"] == 3:
            raise RuntimeError("queda no meio")
        await original(session, base, ncm, duimp)

    monkeypatch.setattr(carga, "gravar_base", _quebra_na_terceira)
    saida = tmp_path / "gravado.xlsx"
    with pytest.raises(RuntimeError, match="queda no meio"):
        await carga.rodar(db, gravar_agora=True, cadastro=cena.cadastro, saida=saida)
    assert chamadas["n"] == 3
    assert await _regras(db) == antes
    assert not saida.exists() and not (tmp_path / "gravado.xlsx.parcial").exists()


async def test_produto_travado_por_outra_gravacao_nao_segura_a_carga(
    cena, db: AsyncSession, tmp_path, monkeypatch
):
    """Alguém gravando o mesmo produto (linha travada): a carga espera pouco, desiste e nada fica
    gravado (produto_regras é tabela quente)."""
    from sqlalchemy.exc import DBAPIError

    from tests.conftest import _test_session

    monkeypatch.setattr(carga, "ESPERA_TRAVA", "300ms")
    antes = await _regras(db)
    saida = tmp_path / "g.xlsx"
    async with _test_session() as outro:
        await outro.execute(
            select(ProdutoRegra.sku_base).where(ProdutoRegra.sku_base == "dg070").with_for_update()
        )
        with pytest.raises(DBAPIError, match="lock timeout"):
            await carga.rodar(db, gravar_agora=True, cadastro=cena.cadastro, saida=saida)
        await outro.rollback()
    assert await _regras(db) == antes
    assert not saida.exists()


# ================================================================ caractere de controle


async def _cena_com_controle(db: AsyncSession) -> carga.CadastroErp:
    """Texto com caractere de controle (o Excel recusa a célula): a DUIMP com \\x02 (a etiqueta
    não imprime: "DUIMP inválida"), a DUIMP com \\x1c no meio (o PUT junta como espaço e aceita),
    o NCM inválido com \\x02 e a Descrição do Estoque com \\x07."""
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    db.add(tag)
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tag.id, nome=t) for t in TAGS)
    db.add_all(
        [
            ImportProduct(
                categoria="celular", sku="dg095.ci", ncm="85171300", duimp="DUIMP 26BR\x02 1"
            ),
            ImportProduct(
                categoria="celular", sku="dg096.ci", ncm="8517\x0213", duimp="DUIMP 26BR\x1c 1"
            ),
        ]
    )
    await db.commit()
    return carga.ler_csv(
        "Código;Descrição;Situação;NCM\n"
        "dg095.ci;Celular\x07 DG095;active;85171300\n"
        "dg096.ci;Celular DG096;active;85171300\n"
    )


async def test_caractere_de_controle_nao_quebra_o_excel(db: AsyncSession, tmp_path):
    cadastro = await _cena_com_controle(db)
    # CONFERIR: o relatório sai, com "�" onde estava o caractere.
    saida = tmp_path / "conferir.xlsx"
    plano = await carga.rodar(db, gravar_agora=False, cadastro=cadastro, saida=saida)
    assert plano.ncm == {"dg095": "85171300"}
    assert plano.duimp == {"dg096": "DUIMP 26BR 1"}
    assert (await db.execute(select(ProdutoRegra))).scalars().all() == []
    _, linhas, _ = _planilha(saida)
    assert _linha(linhas, "dg095.ci") == [
        "dg095.ci",
        "Celular� DG095",
        "8517.13.00",
        "—",
        "8517.13.00",
        "DUIMP 26BR� 1",
        "—",
        "NCM a carregar · DUIMP inválida",
    ]
    # A DUIMP válida sai como o produto recebe; o NCM inválido, como foi digitado.
    assert _linha(linhas, "dg096.ci")[2:8] == [
        "8517�13",
        "—",
        "8517.13.00",
        "DUIMP 26BR 1",
        "—",
        "NCM inválido · DUIMP a carregar",
    ]

    # GRAVAR: grava e o relatório sai.
    saida = tmp_path / "gravado.xlsx"
    await carga.rodar(db, gravar_agora=True, cadastro=cadastro, saida=saida)
    assert {b: v[:2] for b, v in (await _regras(db)).items()} == {
        "dg095": ("85171300", None),
        "dg096": (None, "DUIMP 26BR 1"),
    }
    _, linhas, _ = _planilha(saida)
    assert _linha(linhas, "dg095.ci")[5] == "DUIMP 26BR� 1"
    assert _situacao(linhas, "dg095.ci") == "NCM carregado · DUIMP inválida"
    assert _situacao(linhas, "dg096.ci") == "NCM inválido · DUIMP carregada"
    assert not (tmp_path / "gravado.xlsx.parcial").exists()


async def test_excel_que_nao_sai_diz_nada_foi_gravado(
    cena, db: AsyncSession, tmp_path, monkeypatch
):
    """O Excel falhou (um valor que ele recusa, disco cheio): a carga para com "Nada foi gravado",
    no CONFERIR e no GRAVAR, e não fica arquivo pela metade."""
    from openpyxl.utils.exceptions import IllegalCharacterError

    def _recusa(plano, quando):
        raise IllegalCharacterError("DUIMP 26BR\x02 1 cannot be used in worksheets.")

    monkeypatch.setattr(carga, "montar_planilha", _recusa)
    antes = await _regras(db)
    for gravar_agora in (False, True):
        saida = tmp_path / f"{gravar_agora}.xlsx"
        with pytest.raises(carga.CargaError, match="Nada foi gravado") as erro:
            await carga.rodar(db, gravar_agora=gravar_agora, cadastro=cena.cadastro, saida=saida)
        assert "\x02" not in str(erro.value)
        assert not saida.exists() and not (tmp_path / f"{saida.name}.parcial").exists()
    assert await _regras(db) == antes


# ================================================================ NOTA IGUAL


async def test_nota_e_etiqueta_igual(cena, db: AsyncSession, tmp_path):
    """A DUIMP da nota e da etiqueta (a mesma função, nf_emissao_gerar._duimp_por_sku) não muda
    com a carga: todas as tags, o código sem tag, o kit e a peça."""
    skus = {
        "dg053.ci",
        "dg053.sp",
        "dg053.ra",
        "dg053",
        "dg053.sp+a001.sp",
        "a001.sp",
        "dg087.ci",
        "dg087.pi",
        "dg111.pi",
        "b001.12",
        "b001.12.sp",
        "uaf001m1.110",
        "dg060.ci",
        "dg060.sp",
        "dg060.ra",
        "dg070.ci",
        "x999.ci",
    }
    antes = await nf._duimp_por_sku(db, skus)
    # O teste olha algo de verdade: as outras tags já levam a DUIMP da Importação hoje.
    assert antes["dg053.sp"] == DUIMP_DG053 and antes["dg060.ra"] == "D1"
    await carga.rodar(db, gravar_agora=True, cadastro=cena.cadastro, saida=tmp_path / "g.xlsx")
    assert (await db.get(ProdutoRegra, "dg053", populate_existing=True)).duimp_padrao
    assert await nf._duimp_por_sku(db, skus) == antes


def test_nada_da_nota_le_o_ncm_do_produto():
    """O NCM do produto não entra na nota nem na etiqueta (ninguém o lê). M-278: a única porta é
    services/nf_ncm.py, só para o faturador com "NCM do produto" (desligado em todos ao publicar)
    e a conferência do contador — tests/test_nf_ncm_produto.py."""
    raiz = Path(__file__).resolve().parent.parent / "app"
    arquivos = [
        *(a for a in (raiz / "services").glob("nf_*.py") if a.name != "nf_ncm.py"),
        raiz / "routers" / "nf.py",
    ]
    assert len(arquivos) > 3
    # (`regra.ncm` em nf_emissao.py é o NCM do FATURADOR, o de sempre.)
    padrao = re.compile(r"ProdutoRegra\.ncm|produto_regras\.ncm|\bpncm\b|produto_ncm")
    for arquivo in arquivos:
        assert not padrao.search(arquivo.read_text(encoding="utf-8")), arquivo.name


async def test_a_guarda_desfaz_tudo_se_a_nota_mudasse(db: AsyncSession, tmp_path):
    """Kit da Importação cuja 1ª peça tem DUIMP própria: a DUIMP gravada no kit iria para a outra
    peça na nota de outra tag do kit. A guarda percebe e nada é gravado."""
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    db.add(tag)
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tag.id, nome=t) for t in TAGS)
    db.add_all(
        [
            ImportProduct(categoria="celular", sku="dg080.sp", ncm="85171300", duimp="DP"),
            ImportProduct(categoria="celular", sku="dg080.ci+a001.ci", ncm=None, duimp="DK"),
        ]
    )
    await db.commit()
    cadastro = carga.ler_csv(
        "Código;Descrição;Situação;NCM\n"
        "dg080.sp;Celular DG080;active;85171300\n"
        "a001.sp;Capa;active;39269090\n"
        "dg080.sp+a001.sp;Kit DG080;active;85171300\n"
    )
    saida = tmp_path / "g.xlsx"
    with pytest.raises(carga.NotaMudariaError, match="dg080.sp\\+a001.sp"):
        await carga.rodar(db, gravar_agora=True, cadastro=cadastro, saida=saida)
    assert (await db.execute(select(ProdutoRegra))).scalars().all() == []
    assert not saida.exists()


# ================================================================ M-318: a DUIMP do segmento

# O texto de outro segmento (o da Uranyx Tag, do a019): não é o da lista.
DUIMP_A019 = "produto importado duimp 26BR0001111111-1"
FORA_DA_LISTA = ("a007", "a009", "a071")


@pytest_asyncio.fixture
async def cena_seg(cena, db: AsyncSession):
    """A cena da M-273 e mais: os 16 códigos da lista e a007, a009 e a071 (o dono tirou), todos
    simples, ativos e Novo, num segmento de mala com o texto EXATO da lista; outro segmento com
    outro texto (para trocar). A raiz não tem texto: quem não tem produto não herda nada."""
    email = f"adm-{uuid.uuid4().hex[:6]}@davinci-test.com"
    admin = User(
        open_id=f"email:{email}", email=email, role=UserRole.ADMIN, status=UserStatus.ACTIVE
    )
    cond = ProdutoCadastroTipo(nome="Condição", chave=CHAVE_CONDICAO)
    db.add_all([admin, cond])
    await db.flush()
    fixas = {n: ProdutoCadastro(tipo_id=cond.id, nome=n) for n in ("Avulso", "Novo", "Salvado")}
    db.add_all(fixas.values())
    raiz = Segment(name="Mala", slug="mala")
    db.add(raiz)
    await db.flush()
    malas = Segment(
        name="Malas", slug="malas", parent_id=raiz.id, duimp_padrao=carga.TEXTO_SEGMENTO
    )
    uranyx = Segment(name="Uranyx", slug="uranyx", parent_id=raiz.id, duimp_padrao=DUIMP_A019)
    db.add_all([malas, uranyx])
    await db.flush()
    for codigo in (*carga.CODIGOS_SEGMENTO, *FORA_DA_LISTA):
        db.add(
            Product(
                user_id=admin.id,
                sku=codigo,
                name=f"Mala {codigo}",
                situacao="A",
                formato="S",
                segment_id=malas.id,
            )
        )
        db.add(ProdutoRegraCondicao(sku_base=codigo, condicao_id=fixas["Novo"].id))
    # Os ids como valores (o rollback da carga expira os objetos da sessão).
    ids = SimpleNamespace(avulso=fixas["Avulso"].id, malas=malas.id, uranyx=uranyx.id)
    await db.commit()
    return SimpleNamespace(cadastro=cena.cadastro, ids=ids)


def _aba_segmento(caminho: Path) -> list[list[str]]:
    wb = load_workbook(caminho)
    linhas = [[c.value for c in row] for row in wb[carga.ABA_SEGMENTO].iter_rows()]
    assert linhas[0] == ["Código", "Descrição", "DUIMP do segmento", "Situação"]
    return linhas[1:]


def _linha_seg(linhas: list[list[str]], codigo: str) -> list[str]:
    return next(row for row in linhas if row[0] == codigo)


def _sit_seg(linhas: list[list[str]], codigo: str) -> str:
    return _linha_seg(linhas, codigo)[3]


async def _rodar_seg(cs, db: AsyncSession, saida: Path, *, gravar: bool) -> carga.Plano:
    return await carga.rodar(
        db, gravar_agora=gravar, cadastro=cs.cadastro, saida=saida, duimp_segmento=True
    )


async def test_m318_conferir_nao_grava_e_a_aba_com_os_16(cena_seg, db: AsyncSession, tmp_path):
    regras_antes = await _regras(db)
    importacao_antes = await _importacao(db)
    sem = await carga.rodar(
        db, gravar_agora=False, cadastro=cena_seg.cadastro, saida=tmp_path / "sem.xlsx"
    )
    com = await _rodar_seg(cena_seg, db, tmp_path / "com.xlsx", gravar=False)
    # Nada gravado.
    assert await _regras(db) == regras_antes
    assert await _importacao(db) == importacao_antes
    assert com.segmento == {c: carga.TEXTO_SEGMENTO for c in carga.CODIGOS_SEGMENTO}
    # Quem passa entra em plano.duimp, junto com a Importação de sempre.
    assert com.duimp == {**sem.duimp, **com.segmento}
    assert com.ncm == sem.ncm

    linhas = _aba_segmento(tmp_path / "com.xlsx")
    # Sempre os 16, A–Z; a007, a009 e a071 nem aparecem.
    assert [row[0] for row in linhas] == sorted(carga.CODIGOS_SEGMENTO)
    assert all(row[2] == carga.TEXTO_SEGMENTO for row in linhas)
    assert {row[3] for row in linhas} == {"DUIMP a carregar"}
    assert _linha_seg(linhas, "bp001")[1] == "Bolsa BP001"  # a do Estoque
    assert _linha_seg(linhas, "a077")[1] == "Mala a077"  # sem ela, a do produto

    # A aba de hoje e as contas da Resumo não mudam: só a linha à parte.
    cab_sem, linhas_sem, resumo_sem = _planilha(tmp_path / "sem.xlsx")
    cab_com, linhas_com, resumo_com = _planilha(tmp_path / "com.xlsx")
    assert (cab_com, linhas_com) == (cab_sem, linhas_sem)
    assert resumo_com.pop("DUIMP a carregar (produtos) — Segmento") == 16
    assert resumo_com == resumo_sem
    assert carga.ABA_SEGMENTO not in load_workbook(tmp_path / "sem.xlsx").sheetnames


async def test_m318_gravar_copia_os_16_uma_vez_e_so_eles(cena_seg, db: AsyncSession, tmp_path):
    plano = await _rodar_seg(cena_seg, db, tmp_path / "g1.xlsx", gravar=True)
    assert set(plano.segmento) == set(carga.CODIGOS_SEGMENTO)
    regras = await _regras(db)
    for codigo in carga.CODIGOS_SEGMENTO:
        assert regras[codigo][:2] == (None, carga.TEXTO_SEGMENTO), codigo
    # Fora da lista nada é copiado, mesmo com o mesmo texto.
    for codigo in FORA_DA_LISTA:
        assert codigo not in regras
    # A carga da Importação segue igual.
    assert regras["dg053"][:2] == ("85171300", DUIMP_DG053)
    assert regras["dg060"][:2] == (None, "D1")
    por = (await db.execute(select(ProdutoRegra.atualizado_por))).scalars().all()
    assert set(por) == {None}

    linhas = _aba_segmento(tmp_path / "g1.xlsx")
    assert {row[3] for row in linhas} == {"DUIMP carregada"}
    assert not any(row[0] in FORA_DA_LISTA for row in linhas)
    _, _, resumo = _planilha(tmp_path / "g1.xlsx")
    assert resumo["DUIMP carregada (produtos)"] == 3
    assert resumo["DUIMP carregada (produtos) — Segmento"] == 16

    # Duas vezes = uma: nada muda (nem a hora).
    depois = await _regras(db)
    plano2 = await _rodar_seg(cena_seg, db, tmp_path / "g2.xlsx", gravar=True)
    assert plano2.segmento == {} and plano2.duimp == {}
    assert await _regras(db) == depois
    linhas = _aba_segmento(tmp_path / "g2.xlsx")
    assert [row[0] for row in linhas] == sorted(carga.CODIGOS_SEGMENTO)
    assert {row[3] for row in linhas} == {"DUIMP já no produto"}


async def test_m318_cada_motivo_fica_fora_e_os_outros_seguem(
    cena_seg, db: AsyncSession, tmp_path
):
    ids = cena_seg.ids
    db.add_all(
        [
            ProdutoRegra(sku_base="a077", duimp_padrao="DUIMP digitada a077"),
            # Em branco no produto conta como sem: copia.
            ProdutoRegra(sku_base="bp001", duimp_padrao="  "),
            # Na Importação pelo próprio código.
            ImportProduct(categoria="mala", sku="a078", ncm=None, duimp="DUIMP A078"),
            # A nota acha esta para o b025.12 (o código antes do 1º ponto).
            ImportProduct(categoria="mala", sku="b025.20", ncm=None, duimp="DUIMP B025"),
            # Linha em branco na Importação conta como sem: copia.
            ImportProduct(categoria="mala", sku="b029.12", ncm=None, duimp="   "),
        ]
    )
    await db.execute(delete(ProdutoRegraCondicao).where(ProdutoRegraCondicao.sku_base == "a079"))
    db.add(ProdutoRegraCondicao(sku_base="a079", condicao_id=ids.avulso))
    await db.execute(update(Product).where(Product.sku == "a080").values(situacao="I"))
    await db.execute(update(Product).where(Product.sku == "b026.12").values(formato="E"))
    await db.execute(
        update(Product).where(Product.sku == "b027.12").values(segment_id=ids.uranyx)
    )
    await db.commit()

    plano = await _rodar_seg(cena_seg, db, tmp_path / "g.xlsx", gravar=True)
    linhas = _aba_segmento(tmp_path / "g.xlsx")
    assert _sit_seg(linhas, "a077") == "DUIMP já no produto"
    assert _sit_seg(linhas, "a078") == "Tem DUIMP na Importação"
    assert _sit_seg(linhas, "b025.12") == "Tem DUIMP na Importação"
    assert _sit_seg(linhas, "a079") == "Não é Novo"
    assert _sit_seg(linhas, "a080") == "Inativo"
    assert _sit_seg(linhas, "b026.12") == "Inativo"
    assert _sit_seg(linhas, "b027.12") == "Texto diferente da lista"
    assert _linha_seg(linhas, "b027.12")[2] == DUIMP_A019
    assert _sit_seg(linhas, "bp001") == "DUIMP carregada"
    assert _sit_seg(linhas, "b029.12") == "DUIMP carregada"
    # Sempre os 16 na aba.
    assert len(linhas) == len(carga.CODIGOS_SEGMENTO)

    fora = {"a077", "a078", "b025.12", "a079", "a080", "b026.12", "b027.12"}
    assert set(plano.segmento) == set(carga.CODIGOS_SEGMENTO) - fora
    regras = await _regras(db)
    assert regras["a077"][1] == "DUIMP digitada a077"  # nunca troca
    assert regras["bp001"][1] == carga.TEXTO_SEGMENTO
    assert regras["b029.12"][1] == carga.TEXTO_SEGMENTO
    for codigo in fora - {"a077"}:
        assert codigo not in regras or regras[codigo][1] is None, codigo


async def test_m318_bp001_preenchido_fica_como_esta(cena_seg, db: AsyncSession, tmp_path):
    db.add(ProdutoRegra(sku_base="bp001", duimp_padrao="DUIMP da bp001"))
    await db.commit()
    plano = await _rodar_seg(cena_seg, db, tmp_path / "g.xlsx", gravar=True)
    assert "bp001" not in plano.segmento and "bp003" in plano.segmento
    assert (await _regras(db))["bp001"][1] == "DUIMP da bp001"
    assert _sit_seg(_aba_segmento(tmp_path / "g.xlsx"), "bp001") == "DUIMP já no produto"


async def test_m318_texto_trocado_entre_conferir_e_gravar_so_esse_fica_fora(
    cena_seg, db: AsyncSession, tmp_path
):
    conferido = await _rodar_seg(cena_seg, db, tmp_path / "c.xlsx", gravar=False)
    assert "b030.12" in conferido.segmento
    # Depois do conferir, o b030.12 vai para um segmento com outro texto.
    await db.execute(
        update(Product).where(Product.sku == "b030.12").values(segment_id=cena_seg.ids.uranyx)
    )
    await db.commit()
    plano = await _rodar_seg(cena_seg, db, tmp_path / "g.xlsx", gravar=True)
    assert set(plano.segmento) == set(carga.CODIGOS_SEGMENTO) - {"b030.12"}
    assert _sit_seg(_aba_segmento(tmp_path / "g.xlsx"), "b030.12") == "Texto diferente da lista"
    regras = await _regras(db)
    assert "b030.12" not in regras
    assert regras["b031.12"][1] == carga.TEXTO_SEGMENTO


async def test_m318_texto_trocado_durante_o_gravar_desfaz_tudo(
    cena_seg, db: AsyncSession, tmp_path, monkeypatch
):
    antes = await _regras(db)
    original = carga.gravar_base
    malas = cena_seg.ids.malas

    async def _troca_no_meio(session, base, ncm, duimp):
        await original(session, base, ncm, duimp)
        await session.execute(
            update(Segment)
            .where(Segment.id == malas)
            .values(duimp_padrao="produto importado duimp 26BR0001398015-9")
        )

    monkeypatch.setattr(carga, "gravar_base", _troca_no_meio)
    saida = tmp_path / "g.xlsx"
    with pytest.raises(carga.CargaError, match="texto do segmento mudou"):
        await _rodar_seg(cena_seg, db, saida, gravar=True)
    assert await _regras(db) == antes
    assert not saida.exists() and not (tmp_path / "g.xlsx.parcial").exists()
    texto = (
        await db.execute(select(Segment.duimp_padrao).where(Segment.id == malas))
    ).scalar_one()
    assert texto == carga.TEXTO_SEGMENTO


async def test_m318_sem_a_opcao_nada_do_segmento(cena_seg, db: AsyncSession, tmp_path):
    saida = tmp_path / "g.xlsx"
    plano = await carga.rodar(db, gravar_agora=True, cadastro=cena_seg.cadastro, saida=saida)
    assert plano.segmento == {} and plano.linhas_segmento is None
    regras = await _regras(db)
    for codigo in carga.CODIGOS_SEGMENTO:
        assert codigo not in regras, codigo
    assert carga.ABA_SEGMENTO not in load_workbook(saida).sheetnames
    _, _, resumo = _planilha(saida)
    assert not any("Segmento" in nome for nome in resumo)


async def test_m318_erro_no_meio_nada_fica_gravado(
    cena_seg, db: AsyncSession, tmp_path, monkeypatch
):
    antes = await _regras(db)
    original = carga.gravar_base
    chamadas = {"n": 0}

    async def _quebra_na_terceira(session, base, ncm, duimp):
        chamadas["n"] += 1
        if chamadas["n"] == 3:
            raise RuntimeError("queda no meio")
        await original(session, base, ncm, duimp)

    monkeypatch.setattr(carga, "gravar_base", _quebra_na_terceira)
    saida = tmp_path / "g.xlsx"
    with pytest.raises(RuntimeError, match="queda no meio"):
        await _rodar_seg(cena_seg, db, saida, gravar=True)
    assert chamadas["n"] == 3
    assert await _regras(db) == antes
    assert not saida.exists() and not (tmp_path / "g.xlsx.parcial").exists()


@pytest.mark.parametrize(
    ("produto_primeiro", "kit_pelas_pecas"), [(False, False), (True, False), (True, True)]
)
async def test_m318_nota_e_etiqueta_igual(
    cena_seg, db: AsyncSession, tmp_path, monkeypatch, produto_primeiro, kit_pelas_pecas
):
    """A DUIMP da nota e da etiqueta dos 16, das tags, dos kits e dos que ficaram de fora não
    muda: com as chaves da M-277 desligadas (como estão) e, só no teste, ligadas."""
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "nf_duimp_produto_primeiro", produto_primeiro)
    monkeypatch.setattr(get_settings(), "nf_duimp_kit_pelas_pecas", kit_pelas_pecas)
    skus = {
        *carga.CODIGOS_SEGMENTO,
        *FORA_DA_LISTA,
        "bp003.ci",
        "b025.12.sp",
        "a077.sp+bp001",
        "a007+bp003",
        "dg053.ci",
        "dg053.sp+a001.sp",
    }
    antes = await nf._duimp_por_sku(db, skus)
    # O teste olha algo de verdade: hoje eles já levam o texto do segmento.
    assert antes["bp003"] == carga.TEXTO_SEGMENTO
    assert antes["a007"] == carga.TEXTO_SEGMENTO
    await _rodar_seg(cena_seg, db, tmp_path / "g.xlsx", gravar=True)
    regra = await db.get(ProdutoRegra, "bp003", populate_existing=True)
    assert regra is not None and regra.duimp_padrao == carga.TEXTO_SEGMENTO
    assert await nf._duimp_por_sku(db, skus) == antes


# ================================================================ a linha de comando


def test_argumentos():
    a = carga._argumentos(["--conferir", "--saida", "/data/uploads/c.xlsx"])
    assert (a.conferir, a.gravar, a.saida, a.cadastro_fiscal) == (
        True,
        False,
        "/data/uploads/c.xlsx",
        None,
    )
    # M-318: a opção da DUIMP do segmento nasce desligada.
    assert a.duimp_do_segmento is False
    a = carga._argumentos(
        ["--gravar", "--saida", "g.xlsx", "--cadastro-fiscal", "/data/uploads/p.csv"]
    )
    assert (a.gravar, a.cadastro_fiscal) == (True, "/data/uploads/p.csv")
    a = carga._argumentos(["--conferir", "--saida", "c.xlsx", "--duimp-do-segmento"])
    assert (a.conferir, a.duimp_do_segmento) == (True, True)
    for ruim in (
        ["--saida", "x.xlsx"],  # sem o passo
        ["--conferir", "--gravar", "--saida", "x.xlsx"],
        ["--conferir"],  # sem a saída
    ):
        with pytest.raises(SystemExit):
            carga._argumentos(ruim)
