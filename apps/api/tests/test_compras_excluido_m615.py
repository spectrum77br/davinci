# ruff: noqa: F811 — a cena (fixture) vem de tests/test_importacao_estoque_m270.py
"""M-615 (07/12/2026): produto excluído no Estoque › Produtos sai da Compras na hora.

Pedido do dono: "Toda vez que um produto é apagado da tabela de produtos, ele deve automaticamente
ser apagado da tabela de compras". A situação "deleted" vem do cadastro do ERP pela mesma leitura do
acerto da Vendas (o CSV de produtos); o resto continua vindo da cópia `products`.

- O número com todos os códigos excluídos no cadastro sai da lista e da contagem logo depois da
  exclusão (z2815; b031.20; b777.20, que só estava excluído na cópia); o número com outro código
  ativo fica, mostrando o ativo (dg088.ci → dg088.pi); código que o cadastro não traz fica (dg089).
- Com quantidade em lote aberto fica até o lote fechar (b030.20).
- Nada é apagado (linhas e quantidades); voltou a ficar ativo no cadastro, volta a MESMA linha;
  leitura do cadastro que falha: tudo como antes.
- A regra pura (`excluidos_do_erp`, `fica_na_resposta`) e a leitura do CSV (`situacoes_do_erp`).
- A prévia da lixeira (POST /api/importacao/previa-exclusao): só quem exclui produto no ERP; só
  leitura; Nome, Código, Estoque do cadastro, Vendas 30 dias, quantidade em lote e o resultado
  ("Sai da tabela", "Continua com …", "Continua até o lote fechar").
Só dados FALSOS; nenhuma rede.
"""

from __future__ import annotations

import asyncio
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.config import get_settings
from app.models import HistoricoEvento, ImportLote, ImportLoteItem, ImportProduct, UserRole
from app.routers import importacao as rota_importacao
from app.services import disponivel_erp
from app.services import importacao_estoque as est
from app.services.pricing import linhas_do_cadastro_leitura as leitura
from tests.test_importacao_estoque_m270 import (  # noqa: F401 — a cena é fixture
    API,
    _compras,
    _contar,
    _gravadas,
    _linha,
    _listar,
    _produto,
    cena,
)

PREVIA = f"{API}/previa-exclusao"
# A função de verdade (o teste dela não usa o cadastro falso da fixture automática).
_SITUACOES_DE_VERDADE = est.situacoes_do_erp


def _erp(*pares: tuple[str, str]) -> list[leitura.ProdutoErp]:
    """O cadastro do ERP como o CSV de produtos chega: (código, situação)."""
    return [
        leitura.ProdutoErp(sku=sku, nome=f"Produto {sku}", tipo="simple", situacao=situacao)
        for sku, situacao in pares
    ]


class _Cadastro:
    """O cadastro do ERP que a vista lê (`situacoes_do_erp`); None = a leitura falhou."""

    def __init__(self) -> None:
        self.produtos: list[leitura.ProdutoErp] | None = None
        self.leituras = 0

    async def __call__(self) -> list[leitura.ProdutoErp] | None:
        self.leituras += 1
        return self.produtos


@pytest.fixture(autouse=True)
def cadastro(monkeypatch: pytest.MonkeyPatch) -> _Cadastro:
    c = _Cadastro()
    monkeypatch.setattr(est, "situacoes_do_erp", c)
    return c


# ─── a lista e a contagem ─────────────────────────────────────────────────────


async def test_excluido_no_cadastro_sai_da_compras_na_hora(client, auth_as, cena, cadastro):
    db = cena.db
    aberto = ImportLote(nome="AG300", categoria="mala", abertura=date(2026, 12, 1))
    no_lote = ImportProduct(categoria="mala", sku="b030.20", modelo_bling="Mala 30 tamanho 20")
    so_na_copia = ImportProduct(categoria="mala", sku="b777.20", modelo_bling="Mala 777")
    db.add_all([aberto, no_lote, so_na_copia])
    await db.flush()
    db.add_all(
        [
            ImportLoteItem(lote_id=aberto.id, product_id=no_lote.id, quantidade=4),
            # Celular: z2815 (um código só), dg088 (dois códigos) e dg089 (o cadastro não traz).
            _produto(cena, "z2815", "Uranyx Z2815 - Preto", categoria=111),
            _compras("z2815"),
            _produto(cena, "dg088.ci", categoria=111),
            _produto(cena, "dg088.pi", categoria=111),
            _compras("dg088"),
            _produto(cena, "dg089.ci", categoria=111),
            _compras("dg089"),
            # Mala: b030.20 (4 no lote aberto), b031.20 (sem lote) e b777.20 (só excluído na cópia).
            _produto(cena, "b030.20"),
            _produto(cena, "b031.20"),
            _linha(cena, "b030.20,b031.20", "Mala"),
            _compras("b030.20"),
            _compras("b031.20"),
            _produto(cena, "b777.20", situacao="E"),
            _compras("b777.20"),
        ]
    )
    await db.commit()
    auth_as(cena.leitor)

    # Sem o cadastro do ERP (como antes da M-615): a cópia manda; o só excluído na cópia fica.
    celular = await _listar(client, "celular")
    assert set(celular) == {"z2815", "dg088.ci", "dg089.ci"}
    assert set(await _listar(client, "mala")) == {"b030.20", "b031.20", "b777.20"}
    assert await _contar(client) == {"mala": 3, "eletro": 0, "celular": 3}
    id_z2815 = celular["z2815"]["id"]

    # Excluídos no Estoque › Produtos: o cadastro já diz "deleted"; a cópia ainda diz ativo.
    cadastro.produtos = _erp(
        ("z2815", "deleted"),
        ("dg088.ci", "deleted"),
        ("dg088.pi", "active"),
        ("b030.20", "deleted"),
        ("b031.20", "deleted"),
        ("b777.20", "deleted"),
    )
    est.limpar_cache()  # a próxima leitura (até 60 s depois)
    celular = await _listar(client, "celular")
    assert set(celular) == {"dg088.ci", "dg089.ci"}
    # O número com outro código ativo fica, mostrando o ativo.
    assert celular["dg088.ci"]["codigo_estoque"] == "dg088.pi"
    # b030.20 fica pelo lote aberto; b031.20 e o só excluído b777.20 saem.
    assert set(await _listar(client, "mala")) == {"b030.20"}
    assert await _contar(client) == {"mala": 1, "eletro": 0, "celular": 2}

    # Nada foi apagado: as linhas e a quantidade do lote continuam gravadas.
    gravadas = await _gravadas(db)
    assert set(gravadas) == {
        "celular:z2815",
        "celular:dg088.ci",
        "celular:dg089.ci",
        "mala:b030.20",
        "mala:b031.20",
        "mala:b777.20",
    }
    assert (await db.execute(select(func.count()).select_from(ImportLoteItem))).scalar_one() == 1

    # O lote fechou: b030.20 sai também.
    aberto = await db.get(ImportLote, aberto.id)
    aberto.fechamento = date(2026, 12, 7)
    await db.commit()
    assert set(await _listar(client, "mala")) == set()
    assert (await _contar(client))["mala"] == 0

    # Ativo de novo no cadastro (com o Compras = Sim): volta a MESMA linha, sem nascer outra.
    cadastro.produtos = _erp(
        ("z2815", "active"),
        ("dg088.ci", "deleted"),
        ("dg088.pi", "active"),
        ("b030.20", "deleted"),
        ("b031.20", "deleted"),
        ("b777.20", "deleted"),
    )
    est.limpar_cache()
    celular = await _listar(client, "celular")
    assert celular["z2815"]["id"] == id_z2815
    assert (await _contar(client))["celular"] == 3
    assert len([k for k in await _gravadas(db) if k.endswith(":z2815")]) == 1

    # Leitura do cadastro que falha: tudo como antes (vale a cópia).
    cadastro.produtos = None
    est.limpar_cache()
    assert set(await _listar(client, "mala")) == {"b030.20", "b031.20", "b777.20"}
    assert len(await _gravadas(db)) == 6


# ─── a regra pura e a leitura do cadastro ─────────────────────────────────────


def test_excluidos_do_erp_por_codigo_e_por_numero():
    tags = [".ci", ".pi", ".sp"]
    cadastro = _erp(
        ("z2815", "deleted"),
        (" Z2815.SP ", "deleted"),
        ("dg088.ci", "deleted"),
        ("dg088.pi", "active"),
        ("x1", "deleted"),
        ("x1", "inactive"),  # o mesmo código não excluído em outro registro: não é excluído
        ("b030.20", "deleted"),
    )
    copia = ["z2815", "dg088.ci", "dg088.pi", "b777.20", "b030.20", "b030.20.sp"]
    codigos, numeros = est.excluidos_do_erp(cadastro, copia, tags)
    assert codigos == {"z2815", "z2815.sp", "dg088.ci", "b030.20"}
    # dg088: o .pi ativo; x1: não excluído; b030.20: o .sp da cópia não vem no cadastro;
    # b777.20: o cadastro não traz.
    assert numeros == {"z2815"}
    assert est.excluidos_do_erp(None, copia, tags) == (frozenset(), frozenset())
    assert est.excluidos_do_erp([], copia, tags) == (frozenset(), frozenset())


def test_numero_excluido_sai_menos_com_lote_aberto():
    vista = est.VistaEstoque(
        tags=[".ci", ".sp"],
        bases={},
        existentes=frozenset(),
        fabricantes={},
        lida=True,
        compras=frozenset({"z2815", "z2816"}),
        numeros_excluidos=frozenset({"z2815"}),
    )
    assert not est.fica_na_resposta(vista, "celular", "z2815", False)
    assert not est.fica_na_resposta(vista, "celular", "Z2815.SP", False)
    assert est.fica_na_resposta(vista, "celular", "z2815", True)  # lote aberto
    # Não achado (nem na cópia nem excluído no cadastro): fica, como antes.
    assert est.fica_na_resposta(vista, "celular", "z2816", False)


async def test_situacao_vem_do_csv_do_acerto_da_vendas(monkeypatch):
    async def _csv() -> str:
        return (
            "Código;Descrição;Tipo;Situação;Custo inicial\n"
            "z2815;Uranyx Z2815;simple;deleted;10\n"
            "dg088.pi;Uranyx 88;simple;active;20\n"
        )

    monkeypatch.setattr(leitura, "buscar_produtos_do_erp", _csv)
    produtos = await _SITUACOES_DE_VERDADE()
    assert [(p.sku, p.situacao) for p in produtos] == [
        ("z2815", "deleted"),
        ("dg088.pi", "active"),
    ]

    async def _fora() -> str:
        raise leitura.CadastroErpError("O ERP respondeu 502 ao CSV de produtos.")

    monkeypatch.setattr(leitura, "buscar_produtos_do_erp", _fora)
    assert await _SITUACOES_DE_VERDADE() is None

    async def _lento() -> str:
        await asyncio.sleep(5)
        return ""

    monkeypatch.setattr(leitura, "buscar_produtos_do_erp", _lento)
    monkeypatch.setattr(est, "TIMEOUT_SITUACAO_ERP", 0.01)
    assert await _SITUACOES_DE_VERDADE() is None


# ─── a prévia da lixeira ──────────────────────────────────────────────────────


async def test_previa_da_lixeira(client, auth_as, cena, make_user, monkeypatch):
    db = cena.db
    lote = ImportLote(nome="AG299", categoria="celular", abertura=date(2026, 11, 1))
    no_lote = ImportProduct(categoria="celular", sku="dg053.ci", modelo_bling="A53")
    db.add_all(
        [
            lote,
            no_lote,
            ImportProduct(
                categoria="celular", sku="dg1021.pi", modelo_bling="Uranyx WP32 4+128 Preto"
            ),
            ImportProduct(categoria="celular", sku="dg060.ci", modelo_bling="Uranyx 60"),
        ]
    )
    await db.flush()
    db.add_all(
        [
            ImportLoteItem(lote_id=lote.id, product_id=no_lote.id, quantidade=93),
            _produto(cena, "dg053.ci", "Uranyx 53 - Azul", categoria=111),
            _compras("dg053"),
            _produto(cena, "dg1021.pi", "Uranyx WP32 4+128 Preto", categoria=111),
            _compras("dg1021"),
            _produto(cena, "dg060.ci", "Uranyx 60 - Preto", categoria=111),
            _produto(cena, "dg060.pi", "Uranyx 60 - Preto", categoria=111),
            _compras("dg060"),
            _produto(cena, "x999.ci", categoria=111),  # Compras = Não: não está na Compras
        ]
    )
    await db.commit()

    async def _vendas(session, janelas):
        return {"dg1021.pi": [22] * len(janelas), "dg060.ci": [5] * len(janelas)}

    async def _saldos():
        return [
            disponivel_erp.SaldoCodigo("dg1021.pi", False, True, Decimal("0")),
            disponivel_erp.SaldoCodigo("dg060.ci", False, True, Decimal("3")),
            disponivel_erp.SaldoCodigo("dg053.ci", False, True, Decimal("12")),
        ]

    monkeypatch.setattr(rota_importacao, "vendas_por_chave", _vendas)
    monkeypatch.setattr(disponivel_erp, "ler_saldos", _saldos)
    monkeypatch.setattr(get_settings(), "erp_usuarios", cena.dono.email)
    corpo = {
        # Como a lixeira manda ao product.delete, com a tag; o repetido conta uma vez.
        "items": [
            {"sku": "dg1021.pi", "version": 3},
            {"sku": "dg060.ci", "version": 0},
            {"sku": "dg053.ci", "version": 1},
            {"sku": "x999.ci", "version": 0},
        ],
        "skus": ["DG1021.PI"],
    }

    # Só quem exclui produto no ERP (o administrador liberado no ERP).
    auth_as(cena.leitor)
    assert (await client.post(PREVIA, json=corpo)).status_code == 403
    outro_admin = await make_user(role=UserRole.ADMIN)
    auth_as(outro_admin)
    assert (await client.post(PREVIA, json=corpo)).status_code == 403

    auth_as(cena.dono)
    r = await client.post(PREVIA, json=corpo)
    assert r.status_code == 200, r.text
    assert r.json() == [
        {
            "codigo": "dg1021.pi",
            "nome": "Uranyx WP32 4+128 Preto",
            "estoque": 0,
            "vendas_30d": 22,
            "quantidade_em_lote": 0,
            "categoria": "celular",
            "codigo_compras": "dg1021.pi",
            "resultado": "Sai da tabela",
        },
        {
            "codigo": "dg060.ci",
            "nome": "Uranyx 60 - Preto",
            "estoque": 3,
            "vendas_30d": 5,
            "quantidade_em_lote": 0,
            "categoria": "celular",
            "codigo_compras": "dg060.ci",
            "resultado": "Continua com dg060.pi",
        },
        {
            "codigo": "dg053.ci",
            "nome": "Uranyx 53 - Azul",
            "estoque": 12,
            "vendas_30d": 0,
            "quantidade_em_lote": 93,
            "categoria": "celular",
            "codigo_compras": "dg053.ci",
            "resultado": "Continua até o lote fechar",
        },
    ]

    # Só leitura: nenhuma linha nasceu, nada mudou, nada no Histórico.
    gravadas = await _gravadas(db)
    assert set(gravadas) == {"celular:dg053.ci", "celular:dg1021.pi", "celular:dg060.ci"}
    assert gravadas["celular:dg060.ci"].sku == "dg060.ci"
    assert (await db.execute(select(func.count()).select_from(HistoricoEvento))).scalar_one() == 0

    # Nada pedido, ou nada na Compras: lista vazia.
    assert (await client.post(PREVIA, json={})).json() == []
    assert (await client.post(PREVIA, json={"skus": ["x999.ci"]})).json() == []

    # ERP sem o Estoque: a prévia sai com o Estoque em branco.
    async def _sem_estoque():
        raise disponivel_erp.ErpSemRespostaError("O ERP não respondeu.")

    monkeypatch.setattr(disponivel_erp, "ler_saldos", _sem_estoque)
    r = await client.post(PREVIA, json={"skus": ["dg1021.pi"]})
    assert [(x["codigo"], x["estoque"], x["resultado"]) for x in r.json()] == [
        ("dg1021.pi", None, "Sai da tabela")
    ]

    # Leitura do Estoque da Compras que falha: 503, nada decidido.
    async def _falha(session):
        raise RuntimeError("banco fora")

    monkeypatch.setattr(est, "_montar_vista", _falha)
    est.limpar_cache()
    r = await client.post(PREVIA, json={"skus": ["dg1021.pi"]})
    assert r.status_code == 503
    assert r.json()["detail"]["code"] == "compras_sem_leitura"
