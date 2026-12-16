# ruff: noqa: F811 — a cena (fixture) vem de tests/test_importacao_estoque_m270.py
"""M-969 (16/12/2026): o produto incluído pelo Estoque › Incluir na Compras.

Pergunta do dono, com a foto da Compras › Eletro: "porque nao esta aparecendo o modelo dos
purificador?". O Incluir (M-741) grava no ERP e no `produto_regras`, nunca na cópia `products`; a
vista da Compras só lia a cópia. Agora o código que só o cadastro do ERP tem também entra nela:

- traz Produto modelo, centro e cor do cadastro, o nome e o custo do ERP, sem id do Bling, e a
  linha que falta nasce (Compras = Sim e o centro do departamento);
- excluído no cadastro, com "+", Composto, Serviço ou inativo: não entra;
- código nas duas fontes: igual a antes, pela cópia (a excluída nela também);
- cadastro não lido (None): igual a antes;
- nada é gravado na cópia `products`; a linha com o código que ainda existe no Estoque não troca.
Só dados FALSOS; nenhuma rede.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.models import (
    ImportLote,
    ImportLoteItem,
    ImportProduct,
    Product,
    ProdutoCadastro,
    ProdutoCadastroTipo,
)
from app.models.produto_cadastro import CHAVE_MODELO
from app.services import importacao_estoque as est
from app.services.pricing import linhas_do_cadastro_leitura as leitura
from tests.test_importacao_estoque_m270 import (  # noqa: F401 — a cena é fixture
    VELHA,
    _compras,
    _contar,
    _gravadas,
    _linha,
    _listar,
    _produto,
    cena,
)


class _Cadastro:
    """O cadastro do ERP que a vista lê (`situacoes_do_erp`); None = a leitura falhou."""

    def __init__(self) -> None:
        self.produtos: list[leitura.ProdutoErp] | None = None

    async def __call__(self) -> list[leitura.ProdutoErp] | None:
        return self.produtos


@pytest.fixture(autouse=True)
def cadastro(monkeypatch: pytest.MonkeyPatch) -> _Cadastro:
    c = _Cadastro()
    monkeypatch.setattr(est, "situacoes_do_erp", c)
    return c


def _erp(
    sku: str,
    nome: str = "",
    situacao: str = "active",
    *,
    tipo: str = "simple",
    categoria: str = "",
    custo: str | None = None,
) -> leitura.ProdutoErp:
    return leitura.ProdutoErp(
        sku=sku,
        nome=nome or f"Produto {sku}",
        tipo=tipo,
        situacao=situacao,
        categoria=categoria,
        custo=Decimal(custo) if custo is not None else None,
    )


OSMOSE = "purificador osmose reversa"
# Os purificadores no cadastro do Estoque, como estão em produção.
PURIFICADORES = [
    _erp("uwp001m1.110", OSMOSE, categoria="Eletro", custo="2400"),
    _erp("uwp001m1.220", OSMOSE, categoria="Eletro", custo="2400"),
    _erp("uwp001m1.pct", "purificador filtro pct", categoria="Eletro", custo="90"),
]


async def _regras_dos_purificadores(cena) -> None:
    """O que o Incluir grava em `produto_regras`: centro, cor, Compras = Sim e o Produto modelo
    (110v e 220v; o filtro está sem)."""
    tipo = ProdutoCadastroTipo(nome="Produto modelo", chave=CHAVE_MODELO)
    cena.db.add(tipo)
    await cena.db.flush()
    eletro = cena.centros["Eletro"].id
    modelos = [
        ProdutoCadastro(tipo_id=tipo.id, nome=n, centro_custo_id=eletro) for n in ("110v", "220v")
    ]
    cena.db.add_all(modelos)
    await cena.db.flush()
    comum = {"centro_custo_id": eletro, "cor_id": cena.preto.id}
    cena.db.add_all(
        [
            _compras("uwp001m1.110", produto_modelo_id=modelos[0].id, **comum),
            _compras("uwp001m1.220", produto_modelo_id=modelos[1].id, **comum),
            _compras("uwp001m1.pct", **comum),
        ]
    )
    await cena.db.commit()


async def _vista(db) -> est.VistaEstoque:
    est.limpar_cache()
    vista = await est.vista_do_estoque(db)
    assert vista is not None and vista.lida
    return vista


# ─── 1: só no cadastro do ERP e no produto_regras ────────────────────────────


async def test_so_no_cadastro_traz_modelo_centro_e_cor(client, auth_as, cena, cadastro):
    db = cena.db
    await _regras_dos_purificadores(cena)
    # A linha já estava na Compras antes de o produto ser incluído no Estoque.
    db.add(
        ImportProduct(categoria="eletro", sku="uwp001m1.110", modelo_bling="purificador antigo")
    )
    await db.commit()
    auth_as(cena.leitor)

    # Sem o cadastro lido, como antes: a linha vem sem modelo, centro e cor, e nada nasce.
    eletro = await _listar(client, "eletro")
    assert set(eletro) == {"uwp001m1.110"}
    antes = eletro["uwp001m1.110"]
    assert (antes["produto_modelo"], antes["centro_custo"], antes["cor"]) == (None, None, None)

    cadastro.produtos = PURIFICADORES
    est.limpar_cache()  # a próxima leitura (até 60 s depois)
    eletro = await _listar(client, "eletro")
    # As duas que faltavam nasceram (item 3 da M-270).
    assert set(eletro) == {"uwp001m1.110", "uwp001m1.220", "uwp001m1.pct"}
    assert eletro["uwp001m1.110"]["id"] == antes["id"]
    assert {
        sku: (p["produto_modelo"], p["centro_custo"], p["cor"], p["nome_estoque"], p["descricao"])
        for sku, p in eletro.items()
    } == {
        "uwp001m1.110": ("110v", "Eletro", "Preto", OSMOSE, OSMOSE),
        "uwp001m1.220": ("220v", "Eletro", "Preto", OSMOSE, OSMOSE),
        # Sem Produto modelo no Estoque: vazio ("—" na tela).
        "uwp001m1.pct": (
            None,
            "Eletro",
            "Preto",
            "purificador filtro pct",
            "purificador filtro pct",
        ),
    }
    assert {sku: Decimal(str(p["custo_bling"])) for sku, p in eletro.items()} == {
        "uwp001m1.110": Decimal("2400.00"),
        "uwp001m1.220": Decimal("2400.00"),
        "uwp001m1.pct": Decimal("90.00"),
    }
    assert await _contar(client) == {"mala": 0, "eletro": 3, "celular": 0}
    # Nada foi para a cópia `products` nem para o Bling.
    assert (await db.execute(select(func.count()).select_from(Product))).scalar_one() == 0
    gravadas = await _gravadas(db)
    assert {(p.bling_product_id, p.bling_sync_status) for p in gravadas.values()} == {(None, None)}

    # Trocou o Produto modelo no Estoque: a Compras segue.
    regra = await db.get(est.ProdutoRegra, "uwp001m1.110")
    outra = await db.get(est.ProdutoRegra, "uwp001m1.220")
    regra.produto_modelo_id = outra.produto_modelo_id
    await db.commit()
    est.limpar_cache()
    assert (await _listar(client, "eletro"))["uwp001m1.110"]["produto_modelo"] == "220v"


async def test_so_no_cadastro_entra_na_vista_com_nome_custo_e_categoria_do_erp(cena, cadastro):
    db = cena.db
    db.add(_compras("dg200"))
    await db.commit()
    cadastro.produtos = [
        _erp(" DG200.ci ", "  Uranyx novo ", categoria="Celular", custo="940.50"),
        _erp("dg201", categoria="Celular"),  # sem custo e sem registro em produto_regras
    ]
    vista = await _vista(db)
    produto = vista.bases["dg200"].simples[0]
    assert (produto.sku, produto.nome, produto.custo, produto.bling_id) == (
        "DG200.ci",
        "Uranyx novo",
        Decimal("940.50"),
        None,
    )
    # O centro herdado vem da categoria do cadastro do ERP, como no Estoque › Produtos.
    assert produto.centro == "Celular"
    assert (vista.bases["dg200"].compras, vista.bases["dg201"].compras) == (True, False)
    assert vista.bases["dg201"].simples[0].custo == Decimal("0")
    assert {"dg200.ci", "dg201"} <= vista.existentes
    # Só o que tem o Compras = Sim nasce.
    (nova,) = est.planejar(vista, [], tuple(est.DEPARTAMENTOS)).criar
    assert (nova["categoria"], nova["sku"], nova["modelo_bling"], nova["custo_bling"]) == (
        "celular",
        "DG200.ci",
        "Uranyx novo",
        Decimal("940.50"),
    )


# ─── 2 e 3: o que não entra ──────────────────────────────────────────────────


async def test_excluido_no_cadastro_nao_entra(client, auth_as, cena, cadastro):
    db = cena.db
    await _regras_dos_purificadores(cena)
    cadastro.produtos = PURIFICADORES
    auth_as(cena.leitor)
    assert len(await _listar(client, "eletro")) == 3

    cadastro.produtos = [replace(PURIFICADORES[0], situacao="deleted"), *PURIFICADORES[1:]]
    vista = await _vista(db)
    assert "uwp001m1.110" not in vista.bases
    assert "uwp001m1.110" not in vista.existentes
    campos = est.campos_do_estoque(vista, "uwp001m1.110", "nome da linha")
    assert (campos["nome_estoque"], campos["produto_modelo"], campos["centro_custo"]) == (
        "nome da linha",
        None,
        None,
    )
    # E a linha sai da Compras (M-615), sem ser apagada.
    assert set(await _listar(client, "eletro")) == {"uwp001m1.220", "uwp001m1.pct"}
    assert len(await _gravadas(db)) == 3


@pytest.mark.parametrize(
    "produto",
    [
        _erp("uwp001m1.110+uwp001m1.ro", tipo="kit"),
        _erp("uwp001m1.110+uwp001m1.ro"),  # com "+" vale como kit, mesmo gravado Simples
        _erp("ukit01m1", tipo="kit"),
        _erp("uservico01", tipo="service"),
        _erp("uparado01", situacao="inactive"),
        _erp("", "sem código"),
    ],
    ids=["composto_com_mais", "mais", "composto", "servico", "inativo", "sem_codigo"],
)
async def test_kit_servico_e_inativo_nao_entram(cena, cadastro, produto):
    db = cena.db
    if produto.sku:
        db.add(_compras(produto.sku, centro_custo_id=cena.centros["Eletro"].id))
        await db.commit()
    cadastro.produtos = [produto]
    vista = await _vista(db)
    assert vista.bases == {}
    assert est.planejar(vista, [], tuple(est.DEPARTAMENTOS)).vazio
    campos = est.campos_do_estoque(vista, produto.sku, None)
    assert (campos["produto_modelo"], campos["centro_custo"]) == (None, None)


def test_so_no_cadastro():
    cad = [
        _erp(" A019.DV ", "Tag"),
        _erp("a019.dv", "repetido"),  # código repetido: vale o primeiro
        _erp("a019.cd"),
        _erp("b031.20", situacao="deleted"),
        _erp("b032.20", situacao="deleted"),
        _erp("B032.20", "voltou"),  # o mesmo código, não excluído em outro registro
        _erp("c1", situacao="inactive"),
        _erp(""),
    ]
    fora = est.so_no_cadastro(cad, ["A019.cd ", None, "x"])
    assert {k: p.nome for k, p in fora.items()} == {
        "a019.dv": "Tag",
        "b032.20": "voltou",
        "c1": "Produto c1",
    }
    assert est.so_no_cadastro(None, ["a"]) == {}
    assert est.so_no_cadastro([], []) == {}


# ─── 4 e 5: o código da cópia e o cadastro não lido ficam iguais ─────────────


def _da_copia(cena) -> list:
    """Produtos da cópia `products` em cada situação, com o Compras ligado."""
    return [
        _produto(cena, "dg050.ci", "Nome da cópia", categoria=111, custo=Decimal("50"), bling_id=7),
        _compras("dg050"),
        _produto(cena, "dg051.ci", situacao="I", categoria=111),
        _compras("dg051"),
        _produto(cena, "dg052.ci", situacao="E", categoria=111),
        _compras("dg052"),
        _produto(cena, "b030.20", "Mala 30"),
        _linha(cena, "b030.20", "Mala"),
        _compras("b030.20", cor_id=cena.preto.id),
        _produto(cena, "b030.20.24", formato="E"),
        _compras("b030.20.24"),
    ]


async def test_codigo_nas_duas_fontes_fica_igual(cena, cadastro):
    db = cena.db
    db.add_all(_da_copia(cena))
    await db.commit()
    sem = await _vista(db)
    # O cadastro traz os mesmos códigos, ativos e simples, com outro nome e outra categoria.
    cadastro.produtos = [
        _erp(s, "Nome do ERP", categoria="Eletro")
        for s in (" DG050.CI", "dg051.ci", "dg052.ci", "b030.20", "b030.20.24")
    ]
    com = await _vista(db)
    assert com.bases == sem.bases  # nome, custo, categoria (centro) e id do Bling da cópia
    assert (com.existentes, com.excluidos) == (sem.existentes, sem.excluidos)
    assert (com.compras, com.numeros_excluidos) == (sem.compras, sem.numeros_excluidos)
    produto = com.bases["dg050"].simples[0]
    assert (produto.nome, produto.custo, produto.centro, produto.bling_id) == (
        "Nome da cópia",
        Decimal("50"),
        "Celular",
        7,
    )
    # Inativo e excluído na cópia continuam assim, mesmo ativos no cadastro.
    assert com.bases["dg051"].simples == []
    assert "dg052" not in com.bases
    for sku in ("dg050.ci", "dg051.ci", "dg052.ci", "b030.20", "b030.20.24"):
        assert est.campos_do_estoque(com, sku, None) == est.campos_do_estoque(sem, sku, None)


async def test_cadastro_nao_lido_fica_igual(client, auth_as, cena, cadastro):
    db = cena.db
    await _regras_dos_purificadores(cena)
    db.add_all([*_da_copia(cena), ImportProduct(categoria="eletro", sku="uwp001m1.110")])
    await db.commit()
    auth_as(cena.leitor)
    cadastro.produtos = None
    vista = await _vista(db)
    assert set(vista.bases) == {"dg050", "dg051", "b030.20", "b030.20.24"}
    assert (vista.nomes_erp, vista.custos_erp) == (None, None)
    # A linha não achada no Estoque fica, com o "—" de antes; nada nasce por causa dela.
    eletro = await _listar(client, "eletro")
    assert set(eletro) == {"uwp001m1.110"}
    assert eletro["uwp001m1.110"]["produto_modelo"] is None
    assert set(await _gravadas(db)) == {"eletro:uwp001m1.110"}


# ─── a tag nova de um número que já está na Compras e a troca de código ──────


async def test_tag_nova_no_estoque_nao_muda_a_linha_do_numero(client, auth_as, cena, cadastro):
    """Em produção (16/12/2026), 17 dos 21 códigos só do cadastro são a tag nova de um número que a
    cópia já tem, com uma linha (a019) ou duas (dg023.ra e dg023.sp): a tela fica igual."""
    db = cena.db
    db.add_all(
        [
            _produto(cena, "a019.cd", "Uranyx Tag", categoria=111),
            _produto(cena, "a019.sp", "Uranyx Tag", categoria=111),
            _compras("a019"),
            _produto(cena, "dg023.ra", "Uranyx WP53", categoria=111),
            _produto(cena, "dg023.sp", "Uranyx WP53", categoria=111),
            _compras("dg023"),
            ImportProduct(categoria="celular", sku="a019.cd", modelo_bling="Uranyx Tag"),
            ImportProduct(categoria="celular", sku="dg023.ra", modelo_bling="Uranyx WP53"),
            ImportProduct(categoria="celular", sku="dg023.sp", modelo_bling="Uranyx WP53"),
        ]
    )
    await db.commit()
    auth_as(cena.leitor)
    antes = await _listar(client, "celular")
    assert set(antes) == {"a019.cd", "dg023.ra", "dg023.sp"}

    cadastro.produtos = [
        _erp("a019.pi", "Uranyx Tag", categoria="Celular"),
        _erp("dg023.cd", "Uranyx WP53", categoria="Celular"),
    ]
    est.limpar_cache()
    assert await _listar(client, "celular") == antes
    assert len(await _gravadas(db)) == 3
    vista = await _vista(db)
    assert [p.sku for p in vista.bases["a019"].simples] == ["a019.cd", "a019.pi", "a019.sp"]


async def test_codigo_que_ainda_existe_no_estoque_nao_e_trocado(cena, cadastro):
    """Item 5 da M-270: só troca o código que não existe mais no Estoque (nem inativo). A linha
    uwp002.pi está num lote e o código dela está inativo no cadastro; o uwp002.ci entrou ativo."""
    db = cena.db
    lote = ImportLote(nome="EL99", categoria="eletro", abertura=date(2026, 12, 1))
    linha = ImportProduct(categoria="eletro", sku="uwp002.pi", **VELHA)
    db.add_all([lote, linha, _compras("uwp002", centro_custo_id=cena.centros["Eletro"].id)])
    await db.flush()
    db.add(ImportLoteItem(lote_id=lote.id, product_id=linha.id, quantidade=3))
    await db.commit()

    cadastro.produtos = [_erp("uwp002.pi", situacao="inactive"), _erp("uwp002.ci")]
    vista = await _vista(db)
    assert [p.sku for p in vista.bases["uwp002"].simples] == ["uwp002.ci"]
    assert (await est._planejar_agora(db, vista, ("eletro",))).vazio

    # Excluído no cadastro, o código saiu: a linha passa para o que ficou, como nos da cópia.
    cadastro.produtos = [_erp("uwp002.pi", situacao="deleted"), _erp("uwp002.ci")]
    plano = await est._planejar_agora(db, await _vista(db), ("eletro",))
    assert [(t.antigo, t.novo) for t in plano.trocar] == [("uwp002.pi", "uwp002.ci")]
    assert plano.criar == []
