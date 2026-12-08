"""M-636 (08/12/2026): o número sem margem mínima que zerou é excluído sozinho do Estoque ›
Produtos (o comando da lixeira), e o excluído em que entra peça volta sozinho
(services/estoque_queima_excluir).

Os testes do pedido, com dados FALSOS (a cena da queima M-549; o ERP é uma lista de produtos e um
transporte que guarda os comandos, ou o ERP de verdade numa base SQLite temporária — nenhuma rede):
  (1) Físico 1 com Reservado 1 fica;
  (2) número com .dv 1 e .cd 0: nada sai;
  (3) categoria vazia ou diferente fica (e vai para os pulados);
  (4) volta: o excluído que recebe entrada → restaurado e Ativo (no ERP de verdade, temporário);
  (5) leitura com menos de 95% dos produtos da rodada anterior → nada;
  (6) peça de kit ativo fica;
  (7) lote aberto fica;
  (8) 25 prontos: saem 20;
mais: Vendas = Sim ou sem registro fica; o desligado nesta rodada espera a próxima; anúncio com
estoque fica; o recusado só volta quando a versão muda; a recusa passageira dos lotes não fica
guardada; a primeira rodada só guarda a contagem; as chaves; o ciclo do worker.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date
from decimal import Decimal
from uuid import UUID

import httpx
import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import worker
from app.config import get_settings
from app.erp_local import lotes_abertos
from app.erp_local.api import create_app
from app.historico.sistema import NOME_SISTEMA
from app.models import (
    HistoricoEvento,
    ImportLote,
    ImportLoteItem,
    ImportProduct,
    PricingProduct,
    ProdutoRegra,
    Segment,
)
from app.services import disponivel_erp as derp
from app.services import estoque_queima_excluir as ex
from app.services import vendas_queima as queima
from app.services import vinculo_manual
from app.services.pricing import linhas_do_cadastro_leitura as leitura
from tests import test_vendas_linhas_acerto_m526 as p2
from tests import test_vendas_linhas_carga_m526 as p1
from tests import test_vendas_queima_m549 as q

# As fixtures da cena (só elas: os testes de lá não rodam aqui).
cena, carregada, redis_falso, fila = p1.cena, p2.carregada, p2.redis_falso, p2.fila
queima_cena = q.queima_cena

TAGS = p1.TAGS
AV, REG, SALV = UUID(int=1), UUID(int=2), UUID(int=3)
OBEDECE = {AV: False, REG: True, SALV: False}
NOMES = {AV: "Avulso", REG: "Robusto", SALV: "Salvado"}


@pytest.fixture(autouse=True)
def _memoria_limpa():
    ex.MEMORIA.contagem = None
    ex.MEMORIA.recusados.clear()
    yield
    ex.MEMORIA.contagem = None
    ex.MEMORIA.recusados.clear()


def _p(
    sku: str,
    fisico=0,
    reservado=0,
    *,
    situacao: str = "active",
    tipo: str = "simple",
    versao: int | None = 1,
    pecas: tuple[str, ...] = (),
    depositos: tuple | None = None,
) -> ex.ProdutoEstado:
    if depositos is None:
        depositos = (("geral", fisico, reservado), ("retornos", 0, 0))
    saldos = tuple(
        (d, None if f is None else Decimal(str(f)), None if r is None else Decimal(str(r)))
        for d, f, r in depositos
    )
    return ex.ProdutoEstado(sku, tipo, situacao, versao, saldos, pecas)


def _lt(produtos, *, vendas=None, cat=None, **mais) -> ex.Leituras:
    """As leituras do DaVinci: por padrão todo número com Vendas = Não e todo código Avulso na
    linha e no cadastro."""
    grupos = ex.por_numero(produtos, TAGS)
    categorias = {p.sku: ex.Categoria(AV, AV) for p in produtos}
    categorias.update(cat or {})
    return ex.Leituras(
        vendas=dict.fromkeys(grupos, False) | (vendas or {}),
        obedece=OBEDECE,
        nome=NOMES,
        categorias=categorias,
        **mais,
    )


def _plano(produtos, **k) -> ex.Plano:
    recusados = k.pop("recusados", None)
    limite = k.pop("limite", ex.LIMITE)
    return ex.planejar(produtos, TAGS, _lt(produtos, **k), recusados=recusados, limite=limite)


def _saem(plano: ex.Plano) -> list[str]:
    return [sku for sku, _ in plano.codigos]


# ================================================================ a regra (pura)


def test_1_fisico_1_com_reservado_1_fica():
    produtos = [_p("z2815.ci", 1, 1), _p("z2816.ci", 0, 0), _p("z2817.ci", 0, 1)]
    plano = _plano(produtos)
    assert _saem(plano) == ["z2816.ci"]
    assert plano.pulados == [], "quem tem peça ou reserva não é da regra: nem aviso"


def test_2_numero_com_dv_1_e_cd_0_nada_sai():
    produtos = [_p("z2832.cd", 0), _p("z2832.dv", 1), _p("z2833.cd", 0), _p("z2833.dv", 0)]
    plano = _plano(produtos)
    assert [(s.numero, s.codigos) for s in plano.excluir] == [
        ("z2833", (("z2833.cd", 1), ("z2833.dv", 1)))
    ]
    # O excluído do mesmo número com peça também segura (e ele é quem volta).
    produtos = [_p("z2834.cd", 0), _p("z2834.dv", 2, situacao="deleted")]
    plano = _plano(produtos)
    assert plano.excluir == [] and plano.restaurar == [("z2834.dv", 1)]
    # Saldo desconhecido ("—") ou depósito sem leitura: não sai.
    produtos = [_p("z2835.ci", None, None), _p("z2836.ci", depositos=())]
    assert _plano(produtos).excluir == []


def test_3_categoria_vazia_ou_diferente_fica_e_vai_para_os_pulados():
    produtos = [_p(f"z28{n}.ci") for n in (37, 29, 40, 41, 42, 43)]
    plano = _plano(
        produtos,
        cat={
            "z2837.ci": ex.Categoria(None, None),  # "—"
            "z2829.ci": ex.Categoria(REG, AV),  # robusto × avulso
            "z2840.ci": ex.Categoria(None, AV),  # sem linha
            "z2841.ci": ex.Categoria(AV, None),
            "z2842.ci": ex.Categoria(REG, REG),  # obedece: fora da regra, sem aviso
            "z2843.ci": ex.Categoria(SALV, SALV),  # salvado: sai
        },
    )
    assert _saem(plano) == ["z2843.ci"]
    assert plano.pulados == [
        "z2829: z2829.ci: categorias de venda diferentes (Robusto × Avulso)",
        "z2837: z2837.ci: sem categoria de venda",
        "z2840: z2840.ci: sem categoria de venda na linha da Vendas",
        "z2841: z2841.ci: sem categoria de venda no Estoque › Produtos",
    ]
    # Um código do número fora da regra segura o número inteiro.
    produtos = [_p("z2850.ci"), _p("z2850.sp")]
    plano = _plano(produtos, cat={"z2850.sp": ex.Categoria(AV, SALV)})
    assert plano.excluir == [] and len(plano.pulados) == 1


def test_vendas_sim_sem_registro_e_o_desligado_nesta_rodada_ficam():
    produtos = [_p("z2815.ci"), _p("z2816.ci"), _p("z2817.ci"), _p("z2818.ci")]
    lt = ex.Leituras(
        vendas={"z2815": True, "z2817": False, "z2818": False},  # z2816: sem produto_regras
        obedece=OBEDECE,
        nome=NOMES,
        categorias={p.sku: ex.Categoria(AV, AV) for p in produtos},
        acabou_de_desligar=frozenset({"z2817"}),
    )
    plano = ex.planejar(produtos, TAGS, lt)
    assert _saem(plano) == ["z2818.ci"]
    assert plano.pulados == ["z2817: o Vendas foi desligado nesta rodada (sai na próxima)"]


def test_situacao_so_ativo_ou_inativo_sai_e_o_excluido_do_numero_fica_como_esta():
    produtos = [
        _p("z2815.ci", situacao="inactive"),
        _p("z2815.sp", situacao="deleted"),  # já saiu: não vai de novo
        _p("z2816.ci", situacao="deleted"),  # número todo excluído: nada
        _p("z2817.ci", situacao="estranha"),  # situação que não conhecemos: não sai
        _p("z2818.ci", versao=None),
        _p("z2819+a001.ci", tipo="kit", pecas=("z2819.ci", "a001.ci")),  # kit nunca
        _p("s001", tipo="service", depositos=()),
    ]
    plano = _plano(produtos)
    assert _saem(plano) == ["z2815.ci"]
    assert plano.pulados == ["z2818: z2818.ci: sem a versão do cadastro"]
    assert plano.restaurar == []


def test_6_peca_de_kit_ativo_fica_e_de_kit_excluido_sai():
    produtos = [
        _p("z2815.ci"),
        _p("z2816.ci"),
        _p("Z2815.ci+a001.ci", tipo="kit", pecas=("z2815.ci", "a001.ci")),
        _p("z2816.ci+a001.ci", tipo="kit", pecas=("z2816.ci", "a001.ci"), situacao="deleted"),
        _p("a001.ci", 9),
    ]
    plano = _plano(produtos)
    assert _saem(plano) == ["z2816.ci"]
    assert plano.pulados == ["z2815: z2815.ci é peça de Z2815.ci+a001.ci"]


def test_7_lote_aberto_e_anuncio_com_estoque_ficam():
    produtos = [_p("z2815.ci"), _p("z2816.ci"), _p("z2817.ci")]
    plano = _plano(produtos, em_lote=frozenset({"z2815"}), com_anuncio=frozenset({"z2816.ci"}))
    assert _saem(plano) == ["z2817.ci"]
    assert plano.pulados == [
        "z2815: tem quantidade em lote aberto da Compras",
        "z2816: z2816.ci tem anúncio vinculado com estoque",
    ]


def test_8_com_25_prontos_saem_20_e_o_numero_vai_inteiro():
    produtos = [_p(f"z29{n:02d}.ci") for n in range(25)]
    plano = _plano(produtos)
    assert _saem(plano) == [f"z29{n:02d}.ci" for n in range(20)]
    assert len(plano.pulados) == 5 and plano.pulados[0] == (
        "z2920: passou de 20 na rodada (sai na próxima)"
    )
    # O número de dois códigos que não cabe inteiro espera; o de um, depois dele, entra.
    produtos = [_p("z2901.ci"), _p("z2902.ci"), _p("z2902.sp"), _p("z2903.ci")]
    plano = _plano(produtos, limite=2)
    assert _saem(plano) == ["z2901.ci", "z2903.ci"]


def test_recusado_pelo_erp_so_volta_quando_a_versao_muda():
    produtos = [_p("z2815.ci", versao=3), _p("z2816.ci", versao=3)]
    plano = _plano(produtos, recusados={"z2815.ci": 3, "z2816.ci": 2})
    assert _saem(plano) == ["z2816.ci"]
    assert plano.pulados == [
        "z2815: z2815.ci: o ERP recusou (tenta de novo quando o cadastro mudar)"
    ]


def test_volta_so_o_simples_excluido_com_peca_e_categoria_sem_margem():
    produtos = [
        _p("z2815.ci", 2, situacao="deleted", versao=4),
        _p("z2816.ci", 0, situacao="deleted"),  # sem peça: fica excluído
        _p("z2817.ci", 1, situacao="deleted"),  # obedece: não é desta regra
        _p("z2818.ci", 1, situacao="deleted"),  # sem categoria: fica, com aviso
        _p("z2819.ci", depositos=(("geral", 0, 0), ("retornos", 3, 0)), situacao="deleted"),
        _p("z2820.ci+a001.ci", 1, tipo="kit", situacao="deleted"),
    ]
    plano = _plano(
        produtos,
        cat={"z2817.ci": ex.Categoria(REG, REG), "z2818.ci": ex.Categoria(None, None)},
    )
    assert plano.restaurar == [("z2815.ci", 4), ("z2819.ci", 1)]
    assert plano.pulados == ["z2818.ci (excluído com peça): sem categoria de venda"]
    assert plano.excluir == []


def test_le_o_estado_do_erp():
    estado = ex.ler_estado(
        {
            "categories": [{"id": "c1", "name": "Celular"}],
            "products": [
                {
                    "sku": " z2815.ci ",
                    "kind": "simple",
                    "components": [],
                    "details": {"version": 2, "status": "active"},
                    "category": {"id": "c1", "version": 1},
                    "balances": [
                        {"depot": "geral", "physical": "0.000", "reserved": "0"},
                        {"depot": "retornos", "physical": None, "reserved": None},
                    ],
                },
                {
                    "sku": "z2815.ci+a001.ci",
                    "kind": "kit",
                    "components": [{"sku": "Z2815.ci", "quantity": "1"}, {"sku": "a001.ci"}],
                    "details": {"status": "deleted"},
                    "balances": [],
                },
            ],
        }
    )
    assert estado[0] == ex.ProdutoEstado(
        "z2815.ci",
        "simple",
        "active",
        2,
        (("geral", Decimal(0), Decimal(0)), ("retornos", None, None)),
        (),
        "Celular",
    )
    assert estado[0].zerado is False and estado[0].saldo_texto == "saldo desconhecido"
    assert (estado[1].versao, estado[1].pecas) == (None, ("z2815.ci", "a001.ci"))
    for ruim in ({}, {"products": [{"kind": "simple"}]}, []):
        with pytest.raises(ex.EstadoErpError):
            ex.ler_estado(ruim)
    with pytest.raises(ex.EstadoErpError, match="não é número"):
        ex.ler_estado({"products": [{"sku": "a", "balances": [{"physical": "x"}]}]})


# ================================================================ com banco: a rodada


class ErpFalso:
    """O ERP simulado: guarda os comandos e responde o que o teste mandar."""

    def __init__(self, monkeypatch, recusas: dict[str, tuple[str, str]] | None = None):
        self.comandos: list[dict] = []
        self.recusas = recusas or {}
        monkeypatch.setattr(ex, "_TRANSPORTE_ERP", httpx.MockTransport(self._responde))

    def _responde(self, request: httpx.Request) -> httpx.Response:
        assert request.url.path == ex.ROTA_COMANDOS
        assert request.headers["x-erp-role"] == "admin"
        corpo = json.loads(request.content)
        self.comandos.append(corpo)
        sku = corpo["payload"]["items"][0]["sku"]
        if (corpo["kind"], sku) in self.recusas or sku in self.recusas:
            codigo, texto = self.recusas.get((corpo["kind"], sku)) or self.recusas[sku]
            return httpx.Response(409, json={"code": codigo, "message": texto})
        return httpx.Response(200, json={"count": 1, "external_writes": False})

    @property
    def feitos(self) -> list[tuple[str, str, int]]:
        return [
            (c["kind"], c["payload"]["items"][0]["sku"], c["payload"]["items"][0]["version"])
            for c in self.comandos
        ]


async def _vendas_nao(db: AsyncSession, *numeros: str) -> None:
    await db.execute(
        update(ProdutoRegra).where(ProdutoRegra.sku_base.in_(numeros)).values(vendas=False)
    )
    await db.commit()


async def _historico(db: AsyncSession) -> list[tuple[str, str, str | None]]:
    linhas = await db.execute(
        select(HistoricoEvento.acao, HistoricoEvento.itens_texto, HistoricoEvento.ator_nome)
        .where(HistoricoEvento.acao.like("%M-636%"))
        .order_by(HistoricoEvento.id)
    )
    return [tuple(r) for r in linhas.all()]


# O estado do ERP da cena: z2815 zerado; z2832 com .sp 1; z2826 zerado (.pi inativo); z2900 com
# reserva; z2860 zerado e sem linha na Vendas (desligado à mão antes de a linha nascer).
ESTADO = [
    _p("z2815.ci", versao=7),
    _p("z2832.ci"),
    _p("z2832.sp", 1),
    _p("z2826.ci", versao=2),
    _p("z2826.pi", situacao="inactive", versao=3),
    _p("z2900.ci", 0, 1),
    _p("z2870.ci", None, None),
    _p("z2860.ci"),
    _p("dg1029.ci"),
]


async def test_rodada_exclui_o_zerado_com_vendas_nao_e_grava_o_historico(
    db: AsyncSession, queima_cena, monkeypatch
):
    erp = ErpFalso(monkeypatch)
    await _vendas_nao(db, "z2815", "z2826", "z2832", "z2900")
    # A primeira rodada do worker só guarda a contagem.
    r = await ex.rodar(db, estado=ESTADO)
    assert (r.situacao, r.produtos, erp.comandos) == (ex.GUARDOU, len(ESTADO), [])
    # A segunda exclui: um código por comando, o número inteiro, com a versão lida.
    r = await ex.rodar(db, estado=ESTADO)
    assert r.situacao == ex.GRAVOU, r
    assert r.excluidos == ["z2815.ci", "z2826.ci", "z2826.pi"]
    assert erp.feitos == [
        ("product.delete", "z2815.ci", 7),
        ("product.delete", "z2826.ci", 2),
        ("product.delete", "z2826.pi", 3),
    ]
    assert all(c["operation_key"].startswith("estoque-queima:") for c in erp.comandos)
    assert len({c["operation_key"] for c in erp.comandos}) == 3
    # z2860: Vendas = Não à mão, mas a linha da Vendas nunca nasceu → fica, com o aviso.
    assert r.pulados == ["z2860: z2860.ci: sem categoria de venda na linha da Vendas"]
    assert await _historico(db) == [
        (ex.ACAO_EXCLUIU, sku, NOME_SISTEMA) for sku in ("z2815.ci", "z2826.ci", "z2826.pi")
    ]
    # Nada mexeu no Vendas, na linha nem na categoria do cadastro.
    regra = (
        await db.execute(select(ProdutoRegra).where(ProdutoRegra.sku_base == "z2815"))
    ).scalar_one()
    assert regra.vendas is False and regra.categoria_venda_id is not None


async def test_rodada_categoria_diferente_da_linha_fica(db: AsyncSession, queima_cena, monkeypatch):
    """O z2829 de hoje: a linha da Vendas numa categoria (obedece) e o cadastro em outra."""
    erp = ErpFalso(monkeypatch)
    await _vendas_nao(db, "z2815")
    await db.execute(
        update(PricingProduct)
        .where(PricingProduct.id == queima_cena.linha["z2815"])
        .values(segment_id=queima_cena.folha["Regular"], is_active=False)
    )
    await db.commit()
    ex.MEMORIA.contagem = len(ESTADO)
    r = await ex.rodar(db, estado=ESTADO)
    assert (r.situacao, erp.comandos) == (ex.EM_DIA, [])
    assert r.pulados[0] == "z2815: z2815.ci: categorias de venda diferentes (Regular × Avulso)"
    # Sem categoria no cadastro ("—"): fica.
    avulso = (await db.execute(select(Segment.id).where(Segment.name == "Avulso"))).scalar_one()
    await db.execute(
        update(PricingProduct)
        .where(PricingProduct.id == queima_cena.linha["z2815"])
        .values(segment_id=avulso)
    )
    await db.execute(
        update(ProdutoRegra).where(ProdutoRegra.sku_base == "z2815").values(categoria_venda_id=None)
    )
    await db.commit()
    r = await ex.rodar(db, estado=ESTADO)
    assert erp.comandos == []
    assert r.pulados[0] == "z2815: z2815.ci: sem categoria de venda no Estoque › Produtos"


async def test_5_leitura_com_menos_de_95_por_cento_nao_faz_nada(
    db: AsyncSession, queima_cena, monkeypatch
):
    erp = ErpFalso(monkeypatch)
    await _vendas_nao(db, "z2815")
    ex.MEMORIA.contagem = 100
    r = await ex.rodar(db, estado=ESTADO)  # 9 produtos de 100
    assert (r.situacao, erp.comandos, r.excluidos) == (ex.INCOMPLETA, [], [])
    assert "9 produtos" in r.erro and ex.MEMORIA.contagem == 100
    # 95% em ponto vale; a contagem guardada passa a ser a nova.
    ex.MEMORIA.contagem = 9
    r = await ex.rodar(db, estado=ESTADO)
    assert r.excluidos == ["z2815.ci"] and ex.MEMORIA.contagem == len(ESTADO)


async def test_7_lote_aberto_da_compras_segura_o_numero(db: AsyncSession, queima_cena, monkeypatch):
    erp = ErpFalso(monkeypatch)
    await _vendas_nao(db, "z2815", "z2826")
    aberto = ImportLote(nome="AG300", categoria="celular", abertura=date(2026, 12, 1))
    fechado = ImportLote(
        nome="AG200", categoria="celular", abertura=date(2026, 11, 1), fechamento=date(2026, 11, 9)
    )
    do_15 = ImportProduct(categoria="celular", sku="Z2815.ci ", modelo_bling="Uranyx Q15")
    do_26 = ImportProduct(categoria="celular", sku="z2826.ci", modelo_bling="Uranyx Q26")
    db.add_all([aberto, fechado, do_15, do_26])
    await db.flush()
    db.add_all(
        [
            ImportLoteItem(lote_id=aberto.id, product_id=do_15.id, quantidade=4),
            ImportLoteItem(lote_id=aberto.id, product_id=do_26.id, quantidade=0),
            ImportLoteItem(lote_id=fechado.id, product_id=do_26.id, quantidade=9),
        ]
    )
    await db.commit()
    ex.MEMORIA.contagem = len(ESTADO)
    r = await ex.rodar(db, estado=ESTADO)
    assert r.excluidos == ["z2826.ci", "z2826.pi"]
    assert "z2815: tem quantidade em lote aberto da Compras" in r.pulados
    assert [sku for _k, sku, _v in erp.feitos] == ["z2826.ci", "z2826.pi"]


async def test_anuncio_vinculado_com_estoque_segura_pelo_plano_da_m616(
    db: AsyncSession, queima_cena, monkeypatch
):
    erp = ErpFalso(monkeypatch)
    await _vendas_nao(db, "z2815")
    pedidos = []

    class _Produto:
        sku = "Z2815.ci"

    async def _plano_falso(session, codigos, fora):
        pedidos.append((codigos, fora))
        return [
            (None, _Produto(), None, None, {"acao": vinculo_manual.ACAO_P_ZERAR}),
        ]

    monkeypatch.setattr(vinculo_manual, "_plano_por_produtos", _plano_falso)
    ex.MEMORIA.contagem = len(ESTADO)
    r = await ex.rodar(db, estado=ESTADO)
    assert (r.excluidos, erp.comandos) == ([], [])
    assert r.pulados[0] == "z2815: z2815.ci tem anúncio vinculado com estoque"
    # Pergunta de uma vez por todos os candidatos (o z2860 também está zerado com Vendas = Não).
    assert pedidos == [(["z2815.ci", "z2860.ci"], {"z2815.ci", "z2860.ci"})]

    # Vínculo sem estoque (só "desfazer"): não segura.
    async def _sem_estoque(session, codigos, fora):
        return [(None, _Produto(), None, None, {"acao": vinculo_manual.ACAO_P_DESFAZER})]

    monkeypatch.setattr(vinculo_manual, "_plano_por_produtos", _sem_estoque)
    r = await ex.rodar(db, estado=ESTADO)
    assert r.excluidos == ["z2815.ci"]


async def test_recusa_do_erp_fica_guardada_e_o_resto_do_numero_espera(
    db: AsyncSession, queima_cena, monkeypatch
):
    erp = ErpFalso(
        monkeypatch,
        {"z2826.ci": ("product_has_stock", "Para excluir, z2826.ci ainda tem estoque.")},
    )
    await _vendas_nao(db, "z2815", "z2826")
    ex.MEMORIA.contagem = len(ESTADO)
    r = await ex.rodar(db, estado=ESTADO)
    assert r.excluidos == ["z2815.ci"]
    assert r.recusados == ["z2826.ci: Para excluir, z2826.ci ainda tem estoque."]
    assert [sku for _k, sku, _v in erp.feitos] == ["z2815.ci", "z2826.ci"], "o .pi nem foi"
    assert ex.MEMORIA.recusados == {"z2826.ci": 2}
    # Na rodada seguinte, com a mesma versão, o ERP nem é chamado para ele.
    erp.comandos.clear()
    depois = [replace(p, situacao="deleted") if p.sku == "z2815.ci" else p for p in ESTADO]
    r = await ex.rodar(db, estado=depois)
    assert erp.comandos == []
    assert "z2826: z2826.ci: o ERP recusou (tenta de novo quando o cadastro mudar)" in r.pulados
    # A recusa passageira (a cópia dos lotes do ERP fora de dia) não fica guardada.
    ex.MEMORIA.recusados.clear()
    erp.recusas = {"z2826.ci": ("compras_lotes", lotes_abertos.AVISO)}
    r = await ex.rodar(db, estado=depois)
    assert r.recusados == [f"z2826.ci: {lotes_abertos.AVISO}"] and ex.MEMORIA.recusados == {}


async def test_chaves_desligadas_e_erp_fora_nao_fazem_nada(
    db: AsyncSession, queima_cena, monkeypatch
):
    erp = ErpFalso(monkeypatch)
    await _vendas_nao(db, "z2815")
    ex.MEMORIA.contagem = len(ESTADO)
    for chave in ("estoque_queima_excluir", "vendas_queima_estoque"):
        monkeypatch.setattr(get_settings(), chave, False)
        r = await ex.rodar(db, estado=ESTADO)
        assert (r.situacao, erp.comandos) == (ex.DESLIGADA, [])
        monkeypatch.setattr(get_settings(), chave, True)
    # Simular: as contas, sem comando, Histórico nem memória (nem as chaves são olhadas).
    monkeypatch.setattr(get_settings(), "estoque_queima_excluir", False)
    ex.MEMORIA.contagem = None
    r = await ex.rodar(db, estado=ESTADO, simular=True)
    assert r.situacao == ex.SIMULADA and [c for c, _ in r.plano.codigos] == ["z2815.ci"]
    assert (erp.comandos, ex.MEMORIA.contagem, await _historico(db)) == ([], None, [])
    monkeypatch.setattr(get_settings(), "estoque_queima_excluir", True)
    # O estado do ERP que não vem: nada.
    monkeypatch.setattr(ex, "_TRANSPORTE_ERP", httpx.MockTransport(lambda _: httpx.Response(503)))
    r = await ex.rodar(db)
    assert r.situacao == ex.ERP_FORA and ex.MEMORIA.contagem is None


# ================================================================ o ERP de verdade (temporário)


@pytest.fixture
def erp_real(tmp_path, monkeypatch):
    """O ERP de verdade (base SQLite temporária), atrás do portão como na produção."""
    from urllib.parse import urlsplit

    monkeypatch.setenv("ERP_ALLOWED_HOSTS", urlsplit(get_settings().erp_interno_url).hostname or "")
    monkeypatch.setenv("ERP_TRUST_PROXY", "1")
    app = create_app(tmp_path / "erp.sqlite3")
    base = app.state.erp
    base.command("seed", "demo.seed", {})
    for sku in ("z2815.ci", "z2832.ci", "z2832.sp"):
        base.command("c-" + sku, "product.create", {"sku": sku, "name": sku, "kind": "simple"})
    with base.connection() as db:
        db.execute(
            "INSERT OR REPLACE INTO balances(sku,depot,physical,reserved) VALUES (?,?,?,?)",
            ("z2832.sp", "geral", "1", "0"),
        )
        db.commit()
    monkeypatch.setattr(ex, "_TRANSPORTE_ERP", httpx.ASGITransport(app=app))
    return base


def _situacao(base, sku: str) -> str:
    from app.erp_local import product_details

    with base.connection() as db:
        return product_details.details(db, sku)["status"]


async def test_4_no_erp_de_verdade_exclui_e_o_excluido_que_recebe_entrada_volta_ativo(
    db: AsyncSession, queima_cena, erp_real
):
    await _vendas_nao(db, "z2815", "z2832")
    r = await ex.rodar(db)
    assert r.situacao == ex.GUARDOU and r.produtos > 3
    # Sem a cópia dos lotes da Compras em dia o ERP recusa tudo: nada sai e nada fica guardado.
    r = await ex.rodar(db)
    assert r.excluidos == [] and r.recusados == [f"z2815.ci: {lotes_abertos.AVISO}"]
    assert ex.MEMORIA.recusados == {} and _situacao(erp_real, "z2815.ci") == "active"
    # Com a cópia em dia: o z2815 sai pelo comando da lixeira; o z2832 (.sp com 1) fica.
    lotes_abertos.guardar(erp_real, [])
    r = await ex.rodar(db)
    assert (r.situacao, r.excluidos, r.recusados) == (ex.GRAVOU, ["z2815.ci"], [])
    assert _situacao(erp_real, "z2815.ci") == "deleted"
    assert _situacao(erp_real, "z2832.ci") == "active"
    # Rodada seguinte: nada a fazer (o excluído sem peça fica excluído).
    r = await ex.rodar(db)
    assert (r.situacao, r.excluidos, r.restaurados) == (ex.EM_DIA, [], [])
    # Entra peça no excluído (uma devolução): volta sozinho, Ativo.
    with erp_real.connection() as banco:
        banco.execute(
            "INSERT OR REPLACE INTO balances(sku,depot,physical,reserved) VALUES (?,?,?,?)",
            ("z2815.ci", "geral", "2", "0"),
        )
        banco.commit()
    r = await ex.rodar(db)
    assert (r.situacao, r.restaurados, r.recusados) == (ex.GRAVOU, ["z2815.ci"], [])
    assert _situacao(erp_real, "z2815.ci") == "active"
    assert [(a, s) for a, s, _ in await _historico(db)] == [
        (ex.ACAO_EXCLUIU, "z2815.ci"),
        (ex.ACAO_VOLTOU, "z2815.ci"),
    ]
    # E não sai de novo: tem peça.
    r = await ex.rodar(db)
    assert (r.situacao, r.excluidos, r.restaurados) == (ex.EM_DIA, [], [])
    regra = (
        await db.execute(select(ProdutoRegra).where(ProdutoRegra.sku_base == "z2815"))
    ).scalar_one()
    assert regra.vendas is False, "o Vendas não é desta regra"


# ================================================================ o ciclo do worker


async def test_ciclo_do_worker_roda_depois_da_queima_e_so_com_ela_inteira(
    db: AsyncSession, queima_cena, monkeypatch
):
    erp = ErpFalso(monkeypatch)
    chamadas = []

    async def _saldos():
        return q.SALDOS

    async def _csv():
        return p1._csv_do_erp(q.EXTRA)

    async def _estado():
        chamadas.append("estado")
        return ESTADO

    monkeypatch.setattr(derp, "ler_saldos", _saldos)
    monkeypatch.setattr(leitura, "buscar_produtos_do_erp", _csv)
    monkeypatch.setattr(ex, "ler_estado_do_erp", _estado)
    # 1ª volta: a queima desliga o z2815 e o z2900; esta regra só guarda a contagem.
    out = await worker.vendas_linhas_ciclo({})
    assert out["queima"]["desligou"] == ["z2815", "z2900"]
    assert out["excluir"]["situacao"] == ex.GUARDOU and erp.comandos == []
    # 2ª volta: o z2815 já estava com Vendas = Não antes da rodada → sai.
    out = await worker.vendas_linhas_ciclo({})
    assert out["queima"]["situacao"] == queima.EM_DIA
    assert out["excluir"]["excluidos"] == ["z2815.ci"]
    assert [sku for _k, sku, _v in erp.feitos] == ["z2815.ci"]
    assert "acerto" in out
    # O que a queima desliga nesta volta espera a próxima.
    ex.MEMORIA.recusados.clear()
    erp.comandos.clear()
    r = await ex.rodar(db, estado=ESTADO, acabou_de_desligar=["z2815"])
    assert erp.comandos == []
    assert r.pulados[0] == "z2815: o Vendas foi desligado nesta rodada (sai na próxima)"

    # A queima que não rodou inteira (ERP fora, erro ou chave): esta regra nem lê o estado.
    async def _quebra(*a, **k):
        raise RuntimeError("quebrou")

    chamadas.clear()
    monkeypatch.setattr(queima, "rodar", _quebra)
    out = await worker.vendas_linhas_ciclo({})
    assert out["queima"] == {"situacao": "erro"}
    assert out["excluir"] == {"situacao": ex.QUEIMA_PARADA} and chamadas == []
