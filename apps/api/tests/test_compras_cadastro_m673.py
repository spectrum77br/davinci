# ruff: noqa: F811 — a cena (fixture) vem de tests/test_importacao_estoque_m270.py
"""M-673 (09/12/2026): a Compras mostra Descrição, Código e Cor como o Estoque › Produtos.

Pedido do dono: "porque esse nome esta diferente da tabela de estoque? corrigir" e "nao existe na
tabela de estoque codigo com tag no final". GET /api/importacao/products devolve, em cada produto:

- `descricao`: o `products.name` do cadastro do ERP do código exato com a tag (a leitura do CSV de
  produtos que a M-615 já faz), como gravado — não o nome da cópia `products`;
- `codigo`: o código sem a tag de envio do fim, pelas tags de Cadastros › Tag de envio (a019.cd →
  a019; b007.8, uaf002m1.110 e o fim que não é tag ficam iguais);
- `cor_cadastro`: a Cor do cadastro (`produto_regras.cor_id`); sem cor, "".
Leitura que falha ou código que o cadastro não traz: o campo vem null e a rota responde como antes.
Só dados FALSOS; nenhuma rede.
"""

from __future__ import annotations

import pytest

from app.services import importacao_estoque as est
from app.services.pricing import linhas_do_cadastro_leitura as leitura
from tests.test_importacao_estoque_m270 import (  # noqa: F401 — a cena é fixture
    _compras,
    _linha,
    _listar,
    _produto,
    cena,
)

# As tags de Cadastros › Tag de envio em produção (09/12/2026); o .ra não é uma delas.
TAGS_DE_HOJE = [".cd", ".ci", ".dv", ".pi", ".sp"]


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


def _erp(sku: str, nome: str, situacao: str = "active") -> leitura.ProdutoErp:
    return leitura.ProdutoErp(sku=sku, nome=nome, tipo="simple", situacao=situacao)


# ─── as regras puras ──────────────────────────────────────────


@pytest.mark.parametrize(
    ("codigo", "esperado"),
    [
        ("a019.cd", "a019"),
        ("dg112.pi", "dg112"),
        ("dg1021.pi", "dg1021"),
        ("b007.8", "b007.8"),  # mala sem tag: fica igual
        ("uaf002m1.110", "uaf002m1.110"),  # eletro sem tag: fica igual
        ("dg019.ra", "dg019.ra"),  # o .ra não é tag de envio
        ("z2827.us", "z2827.us"),
        ("b001.12.sp", "b001.12"),
        ("zABS-01.SP", "zABS-01"),  # as letras como o código escreve
        ("  a019.cd  ", "a019"),
        ("dg054.ci+a003.ci", "dg054+a003"),
        (".cd", ".cd"),  # só a tag: não sobra numeração, fica
        ("", ""),
        (None, ""),
    ],
)
def test_codigo_sem_a_tag_de_envio(codigo, esperado):
    assert est.codigo_sem_tag(codigo, TAGS_DE_HOJE) == esperado


def test_codigo_sem_lista_de_tags_fica_igual():
    assert est.codigo_sem_tag("a019.cd", []) == "a019.cd"
    # A lista manda, não uma lista fixa: com o .ra cadastrado, ele sai.
    assert est.codigo_sem_tag("dg019.ra", [".ra"]) == "dg019"


def test_nomes_do_erp_por_codigo_e_o_nao_excluido_vale():
    assert est.nomes_do_erp(None) is None  # o cadastro não foi lido
    assert est.nomes_do_erp([]) == {}
    nomes = est.nomes_do_erp(
        [
            _erp("A019.cd ", "Uranyx Tag"),
            _erp("dg112.pi", "Antigo", "deleted"),
            _erp("dg112.pi", "Uranyx WP60 4G 24.512"),
            _erp("b031.20", "Mala que saiu", "deleted"),
            _erp("", "sem código"),
        ]
    )
    assert nomes == {
        "a019.cd": "Uranyx Tag",
        "dg112.pi": "Uranyx WP60 4G 24.512",
        "b031.20": "Mala que saiu",
    }


def _vista(**outros) -> est.VistaEstoque:
    return est.VistaEstoque(TAGS_DE_HOJE, {}, frozenset(), {}, True, **outros)


def test_campos_do_cadastro_pela_vista():
    vista = _vista(
        nomes_erp={"a019.cd": "Uranyx Tag", "b007.8": "Frasqueira ABS 8"},
        cores={"a019": "Preto"},
    )
    assert est.campos_do_cadastro(vista, "a019.cd") == {
        "descricao": "Uranyx Tag",
        "codigo": "a019",
        "cor_cadastro": "Preto",
    }
    # Maiúsculas e espaços em volta não mudam quem é o produto.
    assert est.campos_do_cadastro(vista, " A019.CD ")["descricao"] == "Uranyx Tag"
    assert est.campos_do_cadastro(vista, " A019.CD ")["cor_cadastro"] == "Preto"
    # Cadastro sem cor: ""; código sem tag fica igual.
    assert est.campos_do_cadastro(vista, "b007.8") == {
        "descricao": "Frasqueira ABS 8",
        "codigo": "b007.8",
        "cor_cadastro": "",
    }
    # Código que o cadastro do ERP não traz: a Descrição vem null (a tela mostra a de antes).
    assert est.campos_do_cadastro(vista, "dg999.pi") == {
        "descricao": None,
        "codigo": "dg999",
        "cor_cadastro": "",
    }


def test_campos_do_cadastro_sem_leitura_vem_null():
    nada = {"descricao": None, "codigo": None, "cor_cadastro": None}
    assert est.campos_do_cadastro(None, "a019.cd") == nada  # a vista não foi lida
    assert est.campos_do_cadastro(_vista(nomes_erp={}, cores={}), None) == nada  # sem código
    assert est.campos_do_cadastro(_vista(nomes_erp={}, cores={}), "  ") == nada
    # O cadastro do ERP fora e as cores sem leitura: só esses dois campos ficam null.
    assert est.campos_do_cadastro(_vista(), "a019.cd") == {
        "descricao": None,
        "codigo": "a019",
        "cor_cadastro": None,
    }


# ─── a rota ───────────────────────────────────────────────────


async def test_products_devolve_descricao_codigo_e_cor_do_cadastro(client, auth_as, cena, cadastro):
    db = cena.db
    db.add_all(
        [
            # Celular: a cópia guarda o nome antigo; o cadastro do ERP, a Descrição de hoje.
            _produto(cena, "a019.cd", "Uranyx Tag UAT001", categoria=111),
            _compras("a019", cor_id=cena.preto.id),
            _produto(cena, "dg112.pi", "Uranyx WP60 4G 24.512 Verde", categoria=111),
            _compras("dg112"),
            # Mala: o código sem tag fica igual.
            _produto(cena, "b007.8", "Frasqueira ABS 8 (DT - DTLG014)"),
            _linha(cena, "b007.8", "Mala"),
            _compras("b007.8"),
        ]
    )
    await db.commit()
    cadastro.produtos = [
        _erp("a019.cd", "Uranyx Tag"),
        _erp("dg112.pi", "Uranyx WP60 4G 24.512"),
        _erp("b007.8", "Frasqueira ABS 8"),
    ]
    est.limpar_cache()
    auth_as(cena.leitor)

    celular = await _listar(client, "celular")
    a019 = celular["a019.cd"]
    assert (a019["descricao"], a019["codigo"], a019["cor_cadastro"]) == (
        "Uranyx Tag",
        "a019",
        "Preto",
    )
    # A cópia continua na resposta (a busca e o que roda por dentro usam o código com a tag).
    assert (a019["codigo_estoque"], a019["nome_estoque"]) == ("a019.cd", "Uranyx Tag UAT001")
    dg112 = celular["dg112.pi"]
    assert (dg112["descricao"], dg112["codigo"], dg112["cor_cadastro"]) == (
        "Uranyx WP60 4G 24.512",
        "dg112",
        "",
    )
    b007 = (await _listar(client, "mala"))["b007.8"]
    assert (b007["descricao"], b007["codigo"], b007["cor_cadastro"]) == (
        "Frasqueira ABS 8",
        "b007.8",
        "",
    )


async def test_cadastro_do_erp_fora_a_rota_responde_como_antes(client, auth_as, cena, cadastro):
    db = cena.db
    db.add_all(
        [
            _produto(cena, "a019.cd", "Uranyx Tag UAT001", categoria=111),
            _compras("a019", cor_id=cena.preto.id),
            _produto(cena, "dg113.pi", "Uranyx novo", categoria=111),
            _compras("dg113"),
        ]
    )
    await db.commit()
    auth_as(cena.leitor)

    # A leitura do ERP falhou (None): a Descrição vem null; o Código e a Cor não dependem dela.
    est.limpar_cache()
    a019 = (await _listar(client, "celular"))["a019.cd"]
    assert a019["descricao"] is None
    assert (a019["codigo"], a019["cor_cadastro"]) == ("a019", "Preto")
    assert (a019["codigo_estoque"], a019["nome_estoque"]) == ("a019.cd", "Uranyx Tag UAT001")

    # O cadastro voltou, mas sem o dg113.pi: só a Descrição dele vem null.
    cadastro.produtos = [_erp("a019.cd", "Uranyx Tag")]
    est.limpar_cache()
    celular = await _listar(client, "celular")
    assert celular["a019.cd"]["descricao"] == "Uranyx Tag"
    assert celular["dg113.pi"]["descricao"] is None
    assert celular["dg113.pi"]["codigo"] == "dg113"


async def test_leitura_das_cores_que_falha_nao_derruba_a_rota(
    client, auth_as, cena, cadastro, monkeypatch
):
    db = cena.db
    db.add_all(
        [
            _produto(cena, "a019.cd", "Uranyx Tag UAT001", categoria=111),
            _compras("a019", cor_id=cena.preto.id),
        ]
    )
    await db.commit()
    cadastro.produtos = [_erp("a019.cd", "Uranyx Tag")]

    async def _fora(_session) -> None:
        return None

    monkeypatch.setattr(est, "cores_do_cadastro", _fora)
    est.limpar_cache()
    auth_as(cena.leitor)
    a019 = (await _listar(client, "celular"))["a019.cd"]
    assert a019["cor_cadastro"] is None  # a tela mostra a Cor de antes
    assert a019["cor"] == "Preto"
    assert (a019["descricao"], a019["codigo"]) == ("Uranyx Tag", "a019")
