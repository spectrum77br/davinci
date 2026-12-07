# ruff: noqa: S608 — o schema de rascunho é o do teste (conftest), não do usuário.
"""M-549 (06/12/2026): queima de estoque — o número de categoria de venda que não obedece à margem
mínima com o Disponível do ERP ≤ 0 tem o Vendas desligado pelo sistema (com a marca) e religado
quando volta peça; só o que a regra desligou volta (services/vendas_queima).

Os testes do pedido, com dados FALSOS (a cena da M-526 com a carga gravada, mais uma categoria
"Avulso" que não obedece à margem mínima; o ERP é texto e lista, ou o ERP de verdade numa base
SQLite temporária — nenhuma rede):
  (1) Disponível 0 → Vendas Não, com a marca e o Histórico do "Sistema"; a linha sai da tela Vendas;
  (2) Disponível > 0 → nada muda (mesmo com um código em 0 e outro em 1, ou só o inativo com peça);
  (3) volta peça → religa e a MESMA linha volta, com o preço fixado e o cartão;
  (4) desligado à mão (sem a marca) → nunca religa;
  (5) Disponível negativo → desliga;
  (6) ERP sem resposta (ou o ERP de antes da M-549) → a rodada não faz nada;
  (7) categoria que obedece → fora da regra;
  (8) código sem movimentação nenhuma = 0; desconhecido → não mexe;
mais: categorias que divergem não mexe; desconhecido com conhecidos > 0 conta > 0; mexer no Vendas à
mão (o PUT do Produtos 2 ou SQL direto) apaga a marca; chave desligada não faz nada; linha
protegida sai; troca de tag do mesmo número não muda a soma; o ciclo do worker e o cron; a
migration 0586; o roteiro de simulação (só leitura).
"""

from __future__ import annotations

import importlib.util
import json
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import httpx
import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app import worker
from app.config import get_settings
from app.erp_local.api import create_app
from app.historico.sistema import NOME_SISTEMA
from app.models import (
    Base,
    CentroCusto,
    HistoricoEvento,
    PricingOverride,
    ProdutoRegra,
    ProdutoRegraCondicao,
    Segment,
    User,
)
from app.models import produto_regras as modelo_regras
from app.models.enums import CellStatus
from app.services import disponivel_erp as derp
from app.services import estoque_movimentacao as mov
from app.services import vendas_queima as queima
from app.services.pricing import linhas_do_cadastro as ldc
from app.services.pricing import linhas_do_cadastro_acerto as acerto
from app.services.pricing import linhas_do_cadastro_leitura as leitura
from scripts import vendas_queima_m549 as roteiro
from tests import test_vendas_linhas_acerto_m526 as p2
from tests import test_vendas_linhas_carga_m526 as p1

# As fixtures das partes 1 e 2 da M-526 (só elas: os testes de lá não rodam aqui).
cena, carregada, redis_falso, fila = p1.cena, p2.carregada, p2.redis_falso, p2.fila

TAGS = p1.TAGS
_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0586_produto_regras_vendas_queima.py"


def _s(sku: str, disp, *, kit: bool = False, ativo: bool = True) -> derp.SaldoCodigo:
    return derp.SaldoCodigo(sku, kit, ativo, None if disp is None else Decimal(str(disp)))


def _n(numero: str, *obedece, vendas: bool = True, marcado: bool = False):
    return queima.NumeroCadastro(numero, vendas, marcado, tuple(obedece), ("Avulso",))


def _disp(*saldos: derp.SaldoCodigo) -> dict[str, derp.DisponivelNumero]:
    return derp.por_numero(saldos, TAGS)


# ================================================================ o Disponível do número (puro)


def test_numero_soma_as_tags_e_os_inativos_e_kit_so_quando_nao_ha_simples():
    d = _disp(
        _s("z2832.ci", 0),
        _s("z2832.sp", 1),
        _s("z2832", 2, ativo=False),  # inativo conta
        _s("dg052+a001.ci", 4, kit=True),  # número só de kit: o kit
        _s("z3000.ci", 0),
        _s("z3000.sp", 5, kit=True),  # kit e peça no mesmo número: nunca somados
        _s("z3001.ci", -1),
        _s(".ra", 9),  # não serve de número: fora
    )
    assert d["z2832"].total == 3 and d["z2832"].kit is False
    assert d["z2832"].texto == "z2832 2 + z2832.ci 0 + z2832.sp 1 = 3"
    assert (d["dg052+a001"].total, d["dg052+a001"].kit) == (4, True)
    assert d["dg052+a001"].texto == "dg052+a001.ci 4"
    assert d["z3000"].total == 0 and d["z3000"].partes == (("z3000.ci", Decimal(0)),)
    assert d["z3001"].total == -1
    assert set(d) == {"z2832", "dg052+a001", "z3000", "z3001"}


def test_desconhecido_so_vale_quando_os_conhecidos_nao_passam_de_zero():
    d = _disp(
        _s("z2870.ci", None),
        _s("z2871.ci", None),
        _s("z2871.sp", 2),
        _s("z2872.ci", None),
        _s("z2872.sp", 0),
    )
    assert d["z2870"].total is None and d["z2870"].texto == "z2870.ci —"
    assert d["z2871"].total == 2, "desconhecido com conhecidos > 0 conta > 0"
    assert d["z2872"].total is None and d["z2872"].texto == "z2872.ci — + z2872.sp 0 = —"


def test_troca_de_tag_do_mesmo_numero_nao_muda_a_soma():
    antes = _disp(_s("a001.cd", 3), _s("a001.pi", 0))
    depois = _disp(_s("a001.cd", 0), _s("a001.pi", 3))
    assert antes["a001"].total == depois["a001"].total == 3


def test_resposta_do_erp_antigo_ou_ruim_nao_vale():
    with pytest.raises(derp.ErpSemRespostaError, match="antes da M-549"):
        derp.ler_resposta({"produtos": []})
    with pytest.raises(derp.ErpSemRespostaError, match="sem a lista"):
        derp.ler_resposta({"situacoes": "todas"})
    with pytest.raises(derp.ErpSemRespostaError, match="não é número"):
        derp.ler_resposta(
            {
                "situacoes": "todas",
                "produtos": [{"sku": "z1", "situacao": "active", "disponivel": "x"}],
            }
        )
    saldos = derp.ler_resposta(
        {
            "situacoes": "todas",
            "produtos": [
                {"sku": "z1.ci", "situacao": "active", "kit": False, "disponivel": "1.5"},
                {"sku": "z1.sp", "situacao": "inactive", "kit": False, "disponivel": None},
                {"sku": "z2.ci", "situacao": "deleted", "kit": False, "disponivel": "1"},
            ],
        }
    )
    assert saldos == [
        derp.SaldoCodigo("z1.ci", False, True, Decimal("1.5")),
        derp.SaldoCodigo("z1.sp", False, False, None),
    ]
    assert derp.numero_texto(Decimal("1.5")) == "1,5" and derp.numero_texto(Decimal("-2")) == "-2"


# ================================================================ a regra (pura)


def test_decidir_os_casos_do_pedido():
    d = _disp(
        _s("z2815.ci", 0),
        _s("z2832.ci", 0),
        _s("z2832.sp", 1),
        _s("z2900.ci", -1),
        _s("z2870.ci", None),
        _s("z2871.ci", None),
        _s("z2871.sp", 2),
        _s("dg1029.ci", 0),
        _s("z2860.ci", 3),
        _s("z2861.ci", 2),
        _s("z2862.ci", 0),
        _s("z2863.ci", 0),
        _s("z2864.ci", 4),
        _s("z2865.ci", 0),
        _s("z2866.ci", 1),
    )
    plano = queima.decidir(
        [
            _n("z2815", False),  # (1) 0 → desliga
            _n("z2832", False),  # (2) 0 + 1 → fica
            _n("z2900", False),  # (5) negativo → desliga
            _n("z2870", False),  # (8) desconhecido → não mexe
            _n("z2871", False),  # desconhecido + 2 → 2 > 0: fica
            _n("dg1029", True),  # (7) obedece → fora
            _n("z2860", False, vendas=False),  # (4) desligado à mão: nunca religa
            _n("z2861", False, vendas=False, marcado=True),  # (3) volta peça → religa
            _n("z2862", False, vendas=False, marcado=True),  # ainda 0 → fica desligado
            _n("z2863", False, True),  # categorias que divergem → não mexe
            _n("z2864", True, vendas=False, marcado=True),  # a categoria mudou: religa igual
            _n("z2865", None),  # sem categoria → fora
            _n("z2866", False, False),  # dois códigos, a mesma categoria → na regra
            _n("z2867", False),  # sem código no ERP → desconhecido
            _n("z2868", False, vendas=False, marcado=False),  # à mão, sem peça → nada
        ],
        d,
    )
    assert [(t.numero, t.acao) for t in plano.trocas] == [
        ("z2815", queima.DESLIGAR),
        ("z2861", queima.RELIGAR),
        ("z2864", queima.RELIGAR),
        ("z2900", queima.DESLIGAR),
    ]
    assert plano.divergentes == ["z2863: categorias de venda que divergem (Avulso)"]
    assert plano.desconhecidos == [
        "z2867: Disponível desconhecido (sem código no ERP)",
        "z2870: Disponível desconhecido (z2870.ci —)",
    ]
    assert plano.trocas[0].texto == "z2815 (Disponível: z2815.ci 0)"


def test_numeros_do_cadastro_pela_categoria_de_cada_codigo_ativo():
    av, reg = UUID(int=1), UUID(int=2)
    obedece = {av: False, reg: True}
    codigos = [
        ldc.Codigo("z2815.sp", "z2815", categoria_id=av, categoria="Avulso"),
        ldc.Codigo("z2815.ci", "z2815", categoria_id=av, categoria="Avulso"),
        ldc.Codigo("z2863.ci", "z2863", categoria_id=av, categoria="Avulso"),
        ldc.Codigo("z2863.sp", "z2863", categoria_id=reg, categoria="Regular"),
        ldc.Codigo("z2864.ci", "z2864", categoria_id=None),
        ldc.Codigo("z2869.ci", "z2869", ativo=False, categoria_id=av),  # sem código ativo: fora
        ldc.Codigo("z2860.ci", "z2860", vendas=False, categoria_id=av, categoria="Avulso"),
    ]
    out = {n.numero: n for n in queima.numeros_do_cadastro(codigos, obedece, ["z2860"])}
    assert set(out) == {"z2815", "z2863", "z2864", "z2860"}
    assert out["z2815"] == queima.NumeroCadastro("z2815", True, False, (False, False), ("Avulso",))
    assert out["z2863"].obedece == (False, True)
    assert out["z2863"].categorias == ("Avulso", "Regular")
    assert out["z2864"].obedece == (None,) and out["z2864"].categorias == ("sem categoria",)
    assert (out["z2860"].vendas, out["z2860"].marcado) == (False, True)
    plano = queima.decidir(out.values(), _disp(_s("z2863.ci", 0)))
    assert plano.divergentes == ["z2863: categorias de venda que divergem (Avulso, Regular)"]


def test_linha_da_queima_sai_mesmo_protegida_a_outra_fica():
    """Item 7, a regra pura: a linha cujos números TODOS saíram pela queima é desativada mesmo com
    anúncio ativo; a que tem um número que saiu por outro motivo segue protegida."""
    cods = [
        p1._c("z2815.ci", "Uranyx Q15", 300, vendas=False),
        p1._c("z2816.ci", "Uranyx Q16", 300, vendas=False),
        p1._c("z2817.ci", "Uranyx Q17", 300, vendas=False),
    ]
    linhas = [p1._l(10, "z2815", "Uranyx Q15"), p1._l(11, "z2816,z2817", "Uranyx Q16")]
    resultado = ldc.agrupar(cods)
    protecoes = {UUID(int=10): ["anúncio ativo (2)"], UUID(int=11): ["anúncio ativo (1)"]}
    plano = ldc.planejar(resultado, linhas, protecoes=protecoes, reativar=True)
    assert {m.acao for m in plano.mudancas if m.linha is not None} == {ldc.PROTEGIDA}
    liberadas = ldc.linhas_da_queima(plano, {"z2815", "z2816"})
    assert liberadas == {UUID(int=10)}, "a do z2816,z2817: o z2817 saiu à mão"
    plano = ldc.planejar(resultado, linhas, protecoes=protecoes, reativar=True, liberadas=liberadas)
    por_id = {m.linha.id: m for m in plano.mudancas if m.linha is not None}
    assert por_id[UUID(int=10)].acao == ldc.DESATIVAR
    assert por_id[UUID(int=10)].motivos == ["anúncio ativo (2)", ldc.MOTIVO_QUEIMA]
    assert por_id[UUID(int=11)].acao == ldc.PROTEGIDA
    assert ldc.linhas_da_queima(plano, set()) == set()


# ================================================================ com banco: a cena

# O CSV do ERP: os números da categoria Avulso (não obedece à margem mínima).
EXTRA = (
    ("z2815.ci", "Uranyx Q15 6.128 - Preto", "simple", "active", "Celular", "300.00"),
    ("z2832.ci", "Uranyx Q32 6.128 - Preto", "simple", "active", "Celular", "320.00"),
    ("z2832.sp", "Uranyx Q32 6.128 - Preto", "simple", "active", "Celular", "320.00"),
    ("z2826.ci", "Uranyx Q26 6.128 - Preto", "simple", "active", "Celular", "260.00"),
    ("z2826.pi", "Uranyx Q26 6.128 - Preto", "simple", "inactive", "Celular", "260.00"),
    ("z2900.ci", "Uranyx Q90 6.128 - Preto", "simple", "active", "Celular", "290.00"),
    ("z2870.ci", "Uranyx Q70 6.128 - Preto", "simple", "active", "Celular", "270.00"),
    ("z2860.ci", "Uranyx Q60 6.128 - Preto", "simple", "active", "Celular", "250.00"),
)
AVULSOS = ("z2815", "z2832", "z2826", "z2900", "z2870", "z2860")
PRODUTOS = p1._produtos(EXTRA)
# O Disponível do ERP: z2815 0; z2832 0 + 1; z2826 0 + o inativo 1; z2900 -1; z2870 desconhecido;
# z2860 3 (desligado à mão); dg1029 0 (Regular, obedece).
SALDOS = [
    _s("z2815.ci", 0),
    _s("z2832.ci", 0),
    _s("z2832.sp", 1),
    _s("z2826.ci", 0),
    _s("z2826.pi", 1, ativo=False),
    _s("z2900.ci", -1),
    _s("z2870.ci", None),
    _s("z2860.ci", 3),
    _s("dg1029.ci", 0),
]


def _com(saldos: list, troca: dict) -> list:
    """Os saldos com o Disponível de alguns códigos trocado."""
    return [_s(s.sku, troca[s.sku], ativo=s.ativo) if s.sku in troca else s for s in saldos]


@pytest_asyncio.fixture
async def queima_cena(db: AsyncSession, carregada):
    """A cena da M-526 com a carga gravada + a categoria Avulso (não obedece à margem mínima) com
    os números da queima; as linhas deles nascem pelo acerto. A do z2815 tem preço fixado e um
    cartão vermelho da Conferência (protegida)."""
    celular_raiz = (
        await db.execute(select(Segment.parent_id).where(Segment.id == carregada.folha["Regular"]))
    ).scalar_one()
    avulso = Segment(
        parent_id=celular_raiz,
        name="Avulso",
        slug="avulso-m549",
        sort_order=9,
        obedece_margem_minima=False,
    )
    db.add(avulso)
    celular = (
        await db.execute(select(CentroCusto.id).where(CentroCusto.nome == "Celular"))
    ).scalar_one()
    preto = await p2._id_do_cadastro(db, "Preto")
    novo = await p2._id_do_cadastro(db, "Novo")
    await db.flush()
    for base in AVULSOS:
        db.add(
            ProdutoRegra(
                sku_base=base,
                centro_custo_id=celular,
                categoria_venda_id=avulso.id,
                garantia_meses=3,
                cor_id=preto,
                vendas=base != "z2860",
            )
        )
        db.add(ProdutoRegraCondicao(sku_base=base, condicao_id=novo))
    await db.commit()
    r = await acerto.acertar(db, PRODUTOS)
    assert r.situacao == acerto.ACERTADO, r
    linhas = p1._por_sku(await p1._linhas(db))
    assert {"z2815", "z2832", "z2826", "z2900", "z2870"} <= set(linhas)
    assert "z2860" not in linhas
    linha = {k: UUID(linhas[k]["id"]) for k in ("z2815", "z2832", "z2900")}
    db.add_all(
        [
            PricingOverride(
                user_id=carregada.admin,
                pricing_product_id=linha["z2815"],
                pricing_account_id=carregada.conta["k1"],
                price_override=Decimal("999"),
            ),
            PricingOverride(
                user_id=carregada.admin,
                pricing_product_id=linha["z2815"],
                pricing_account_id=carregada.conta["k3"],
                cell_status=CellStatus.ERROR,
            ),
        ]
    )
    await db.commit()
    carregada.avulso = avulso.id
    carregada.linha.update(linha)
    return carregada


async def _regras(db: AsyncSession) -> dict[str, tuple[bool, bool]]:
    """Número → (Vendas, tem a marca)."""
    await db.commit()
    rows = await db.execute(
        select(
            ProdutoRegra.sku_base,
            ProdutoRegra.vendas,
            ProdutoRegra.vendas_desligado_pelo_sistema_em.is_not(None),
        )
    )
    return {b: (v, m) for b, v, m in rows.all()}


async def _eventos_da_queima(db: AsyncSession) -> list[HistoricoEvento]:
    await db.commit()
    return list(
        (
            await db.execute(
                select(HistoricoEvento)
                .where(HistoricoEvento.acao.like("Sistema: %M-549%"))
                .order_by(HistoricoEvento.id)
            )
        )
        .scalars()
        .all()
    )


async def _overrides(db: AsyncSession, linha: UUID) -> list[tuple]:
    rows = await db.execute(
        select(
            PricingOverride.pricing_account_id,
            PricingOverride.price_override,
            PricingOverride.cell_status,
        )
        .where(PricingOverride.pricing_product_id == linha)
        .order_by(PricingOverride.price_override)
    )
    return [tuple(r) for r in rows.all()]


# ================================================================ a rodada


async def test_desliga_a_linha_sai_mesmo_protegida_e_volta_a_mesma_com_a_peca(
    db: AsyncSession, queima_cena, fila
):
    z2815, z2900 = queima_cena.linha["z2815"], queima_cena.linha["z2900"]
    fixados = await _overrides(db, z2815)
    antes = await p1._linhas(db)
    fila.jobs.clear()

    # (1) e (5): Disponível 0 e -1 → Vendas Não, com a marca. (2), (4), (7), (8): o resto fica.
    r = await queima.rodar(db, produtos=PRODUTOS, saldos=SALDOS)
    assert (r.situacao, r.desligados, r.religados) == (queima.GRAVOU, ["z2815", "z2900"], [])
    assert r.plano.desconhecidos == ["z2870: Disponível desconhecido (z2870.ci —)"]
    assert r.plano.divergentes == []
    regras = await _regras(db)
    assert {b: regras[b] for b in (*AVULSOS, "dg1029")} == {
        "z2815": (False, True),
        "z2832": (True, False),
        "z2826": (True, False),
        "z2900": (False, True),
        "z2870": (True, False),
        "z2860": (False, False),
        "dg1029": (True, False),
    }
    # O Histórico: o "Sistema", com o motivo e o Disponível.
    eventos = await _eventos_da_queima(db)
    assert [(e.ator_nome, e.metodo, e.rota, e.acao) for e in eventos] == [
        (
            NOME_SISTEMA,
            "PUT",
            "/api/produto-regras/z2815",
            "Sistema: queima de estoque sem Disponível (M-549; Disponível no Estoque: z2815.ci 0)",
        ),
        (
            NOME_SISTEMA,
            "PUT",
            "/api/produto-regras/z2900",
            "Sistema: queima de estoque sem Disponível (M-549; Disponível no Estoque: z2900.ci -1)",
        ),
    ]
    assert [e.n_alteracoes for e in eventos] == [1, 1], "o registro de cada número"
    # Pede o acerto das linhas.
    assert [nome for nome, _ in fila.jobs] == [acerto.JOB]
    # De novo, com o mesmo Disponível: nada muda.
    r = await queima.rodar(db, produtos=PRODUTOS, saldos=SALDOS)
    assert (r.situacao, r.desligados, r.religados) == (queima.EM_DIA, [], [])

    # Item 7: o acerto tira as duas linhas — a do z2815 mesmo com preço fixado e cartão vermelho.
    ra, depois = await p2._acertar(db, PRODUTOS)
    assert depois[z2815]["is_active"] is False and depois[z2900]["is_active"] is False
    assert {i for i in antes if antes[i] != depois[i]} == {z2815, z2900}
    assert ra.pendencias == [f"{ldc.P_PROTEGIDA}: “Fixado” [dg901] — preço fixado (1 contas)"], (
        "a da queima não vira pendência"
    )
    acoes = sorted(e.acao for e in await p2._eventos(db) if ldc.MOTIVO_QUEIMA in (e.acao or ""))
    assert acoes == [
        f"{acerto.MOTIVO}: linha desativada ({ldc.MOTIVO_QUEIMA})",
        f"{acerto.MOTIVO}: linha desativada ({ldc.MOTIVO_QUEIMA}; mesmo com preço fixado (1 "
        "contas); cartão da Conferência (1 cartões vermelhos))",
    ]
    assert await _overrides(db, z2815) == fixados, "desativada, nunca apagada: o preço fica"

    # (3) volta peça no z2815 (devolução): religa; o z2900 segue -1; o z2860 (à mão) nunca.
    fila.jobs.clear()
    volta = _com(SALDOS, {"z2815.ci": 2})
    r = await queima.rodar(db, produtos=PRODUTOS, saldos=volta)
    assert (r.situacao, r.desligados, r.religados) == (queima.GRAVOU, [], ["z2815"])
    regras = await _regras(db)
    assert (regras["z2815"], regras["z2900"], regras["z2860"]) == (
        (True, False),
        (False, True),
        (False, False),
    )
    assert (await _eventos_da_queima(db))[-1].acao == (
        "Sistema: voltou estoque (M-549; Disponível no Estoque: z2815.ci 2)"
    )
    assert [nome for nome, _ in fila.jobs] == [acerto.JOB]
    # Item 5: a MESMA linha volta, com os preços, o preço fixado e o cartão.
    _, de_volta = await p2._acertar(db, PRODUTOS)
    assert de_volta[z2815] == {**antes[z2815], "is_active": True}
    assert de_volta[z2900]["is_active"] is False
    assert await _overrides(db, z2815) == fixados


async def test_mexer_no_vendas_a_mao_apaga_a_marca(
    db: AsyncSession, queima_cena, client: AsyncClient, auth_as
):
    await queima.rodar(db, produtos=PRODUTOS, saldos=SALDOS)
    assert (await _regras(db))["z2815"] == (False, True)
    # O Produtos 2 (PUT): a pessoa religou. A marca some; a regra desliga de novo (Disponível 0).
    auth_as(await db.get(User, queima_cena.admin))
    r = await client.put("/api/produto-regras/z2815.ci", json={"vendas": True})
    assert r.status_code == 200, r.text
    assert (await _regras(db))["z2815"] == (True, False)
    r = await queima.rodar(db, produtos=PRODUTOS, saldos=SALDOS)
    assert r.desligados == ["z2815"]
    # Desligou à mão por cima (SQL direto, um roteiro, outro robô): Sim e depois Não sem a marca.
    await p2._regra(db, "z2815", vendas=True)
    await p2._regra(db, "z2815", vendas=False)
    assert (await _regras(db))["z2815"] == (False, False)
    # Com peça: não religa (a pessoa decidiu).
    r = await queima.rodar(db, produtos=PRODUTOS, saldos=_com(SALDOS, {"z2815.ci": 5}))
    assert r.religados == [] and (await _regras(db))["z2815"] == (False, False)
    # Mexer em outro campo (ou gravar o mesmo Vendas) não apaga a marca.
    await p2._regra(db, "z2900", compras=False)
    await p2._regra(db, "z2900", vendas=False)
    assert (await _regras(db))["z2900"] == (False, True)


async def test_chave_desligada_nao_le_nem_grava(db: AsyncSession, queima_cena, monkeypatch):
    monkeypatch.setattr(get_settings(), "vendas_queima_estoque", False)

    async def _proibido():
        raise AssertionError("não lê o ERP com a chave desligada")

    monkeypatch.setattr(derp, "ler_saldos", _proibido)
    antes = await _regras(db)
    r = await queima.rodar(db, produtos=PRODUTOS)
    assert r.situacao == queima.DESLIGADA and await _regras(db) == antes
    # A simulação mostra o que faria com ela ligada.
    r = await queima.rodar(db, simular=True, produtos=PRODUTOS, saldos=SALDOS)
    assert r.situacao == queima.SIMULADA
    assert [t.numero for t in r.plano.trocas] == ["z2815", "z2900"]
    assert await _regras(db) == antes


async def test_erp_sem_resposta_a_rodada_nao_faz_nada(db: AsyncSession, queima_cena, monkeypatch):
    antes = await _regras(db)

    async def _fora():
        raise derp.ErpSemRespostaError("O ERP não respondeu ao Disponível dos produtos.")

    monkeypatch.setattr(derp, "ler_saldos", _fora)
    r = await queima.rodar(db, produtos=PRODUTOS)
    assert (r.situacao, r.erro) == (
        queima.ERP_FORA,
        "O ERP não respondeu ao Disponível dos produtos.",
    )

    async def _cadastro_fora():
        raise leitura.CadastroErpError("o serviço erp não respondeu (ConnectError)")

    monkeypatch.setattr(leitura, "buscar_produtos_do_erp", _cadastro_fora)
    r = await queima.rodar(db, saldos=SALDOS)
    assert r.situacao == queima.ERP_FORA
    assert await _regras(db) == antes


async def test_pessoa_mexeu_no_meio_vence(db: AsyncSession, queima_cena):
    """Entre a leitura e a gravação uma pessoa mexeu no Vendas: a regra não grava por cima."""
    plano = queima.decidir(
        [_n("z2815", False), _n("z2900", False, vendas=False, marcado=True)],
        derp.por_numero(_com(SALDOS, {"z2900.ci": 1}), TAGS),
    )
    assert [(t.numero, t.acao) for t in plano.trocas] == [
        ("z2815", queima.DESLIGAR),
        ("z2900", queima.RELIGAR),
    ]
    # O z2815 foi desligado à mão; o z2900 não tem a marca (ninguém o desligou pela regra).
    await p2._regra(db, "z2815", vendas=False)
    await p2._regra(db, "z2900", vendas=False)
    assert await queima._gravar(db, plano.trocas) == ([], [])
    await db.commit()
    regras = await _regras(db)
    assert (regras["z2815"], regras["z2900"]) == ((False, False), (False, False))
    assert await _eventos_da_queima(db) == []


# ================================================================ o ERP de verdade


@pytest.fixture
def erp_real(tmp_path, monkeypatch):
    """O ERP de verdade (base SQLite temporária), atrás do portão como na produção."""
    from urllib.parse import urlsplit

    monkeypatch.setenv("ERP_ALLOWED_HOSTS", urlsplit(get_settings().erp_interno_url).hostname or "")
    monkeypatch.setenv("ERP_TRUST_PROXY", "1")
    app = create_app(tmp_path / "erp.sqlite3")
    base = app.state.erp
    base.command("seed", "demo.seed", {})
    for sku in ("z2815.ci", "z2832.ci", "z2832.sp", "z2826.pi", "z2870.ci", "z2899.ci"):
        base.command("c-" + sku, "product.create", {"sku": sku, "name": sku, "kind": "simple"})
    with base.connection() as db:
        for sku, fisico, reservado in (("z2832.sp", "1", "0"), ("z2826.pi", "1", "0")):
            db.execute(
                "INSERT OR REPLACE INTO balances(sku,depot,physical,reserved) VALUES (?,?,?,?)",
                (sku, "geral", fisico, reservado),
            )
        for sku, situacao in (("z2826.pi", "inactive"), ("z2899.ci", "deleted")):
            db.execute(
                "INSERT OR REPLACE INTO product_details VALUES (?,1,?,'x')",
                (sku, json.dumps({"status": situacao})),
            )
        db.execute(
            "INSERT OR REPLACE INTO catalog_origin VALUES (?,?)",
            ("z2870.ci", json.dumps({"stock_state": "unknown", "sellable": True})),
        )
        db.commit()
    monkeypatch.setattr(mov, "_TRANSPORTE_ERP", httpx.ASGITransport(app=app))
    return base


async def test_le_o_disponivel_do_erp_de_verdade(erp_real):
    saldos = {s.sku: s for s in await derp.ler_saldos()}
    # (8) sem movimentação nenhuma = 0 (conhecido); o inativo vem; o excluído não; desconhecido.
    assert saldos["z2815.ci"] == derp.SaldoCodigo("z2815.ci", False, True, Decimal(0))
    assert saldos["z2826.pi"] == derp.SaldoCodigo("z2826.pi", False, False, Decimal(1))
    assert saldos["z2870.ci"].disponivel is None
    assert "z2899.ci" not in saldos
    numeros = derp.por_numero(saldos.values(), TAGS)
    assert (numeros["z2815"].total, numeros["z2832"].total, numeros["z2826"].total) == (0, 1, 1)
    assert numeros["z2870"].total is None


async def test_erp_fora_ou_antigo_levanta(monkeypatch):
    monkeypatch.setattr(mov, "_TRANSPORTE_ERP", httpx.MockTransport(lambda _: httpx.Response(503)))
    with pytest.raises(derp.ErpSemRespostaError, match="não respondeu"):
        await derp.ler_saldos()
    # O ERP de antes da M-549 ignora o ?situacao=todas e manda só os ativos.
    monkeypatch.setattr(
        mov,
        "_TRANSPORTE_ERP",
        httpx.MockTransport(lambda _: httpx.Response(200, json={"produtos": []})),
    )
    with pytest.raises(derp.ErpSemRespostaError, match="antes da M-549"):
        await derp.ler_saldos()


# ================================================================ o worker


async def test_ciclo_do_worker_desliga_e_tira_a_linha_na_mesma_volta(
    db: AsyncSession, queima_cena, monkeypatch
):
    async def _saldos():
        return SALDOS

    async def _csv():
        return p1._csv_do_erp(EXTRA)

    monkeypatch.setattr(derp, "ler_saldos", _saldos)
    monkeypatch.setattr(leitura, "buscar_produtos_do_erp", _csv)
    out = await worker.vendas_linhas_ciclo({})
    assert out["queima"]["situacao"] == queima.GRAVOU
    assert out["queima"]["desligou"] == ["z2815", "z2900"]
    assert out["acerto"]["situacao"] == acerto.ACERTADO
    linhas = await p1._linhas(db)
    assert linhas[queima_cena.linha["z2815"]]["is_active"] is False
    assert linhas[queima_cena.linha["z2832"]]["is_active"] is True
    # A queima que quebra não impede o acerto.

    async def _quebra(*a, **k):
        raise RuntimeError("quebrou")

    monkeypatch.setattr(queima, "rodar", _quebra)
    out = await worker.vendas_linhas_ciclo({})
    assert out["queima"] == {"situacao": "erro"}
    assert out["acerto"]["situacao"] == acerto.EM_DIA


def test_cron_roda_a_queima_antes_do_acerto_a_cada_5_minutos():
    [c] = [c for c in worker.WorkerSettings.cron_jobs if c.coroutine is worker.vendas_linhas_ciclo]
    assert c.minute == set(range(1, 60, 5)) and c.run_at_startup is False
    corotinas = {c.coroutine for c in worker.WorkerSettings.cron_jobs}
    assert worker.vendas_linhas_acerto not in corotinas
    assert worker.vendas_queima_estoque not in corotinas


# ================================================================ a migration 0586


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0586", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_0586_e_a_ponta_unica_e_bate_com_o_model():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    mod = _carregar()
    assert (mod.revision, mod.down_revision) == (
        "0586_produto_regras_vendas_queima",
        "0585_pedido_transicoes_reserva",
    )
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    # Uma ponta só (o deploy recusa duas) e a 0586 no caminho até ela: as 0582–0584 da M-537
    # (DROPs, com o OK do dono) vêm depois dela.
    script = ScriptDirectory.from_config(cfg)
    (ponta,) = script.get_heads()
    assert mod.revision in {r.revision for r in script.walk_revisions("base", ponta)}
    assert mod.GATILHO == modelo_regras.GATILHO_VENDAS_MARCA
    assert mod.sql_gatilho("s") == modelo_regras.sql_gatilho_vendas_marca("s")
    coluna = ProdutoRegra.__table__.columns[mod.COLUNA]
    assert coluna.nullable is True and coluna.server_default is None


async def _colunas(db: AsyncSession, schema: str) -> list[tuple]:
    rows = await db.execute(
        text(
            "SELECT column_name, udt_name, is_nullable, column_default"
            " FROM information_schema.columns WHERE table_schema = :s"
            " AND table_name = 'produto_regras' ORDER BY column_name"
        ),
        {"s": schema},
    )
    return [tuple(r) for r in rows.all()]


async def test_0586_sobe_igual_ao_model_o_gatilho_vale_e_desce(db: AsyncSession):
    mod = _carregar()
    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0586"

    async def passo(nome: str) -> None:
        from alembic.migration import MigrationContext
        from alembic.operations import Operations

        def rodar(conn) -> None:
            with Operations.context(MigrationContext.configure(conn)):
                getattr(mod, nome)()

        await (await db.connection()).run_sync(rodar)
        await db.commit()

    t = f'"{rascunho}".produto_regras'
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    await db.execute(text(f'CREATE TABLE {t} (LIKE "{modelo}".produto_regras INCLUDING ALL)'))
    await db.execute(text(f"ALTER TABLE {t} DROP COLUMN {mod.COLUNA}"))
    await db.execute(text(f"INSERT INTO {t} (sku_base, vendas) VALUES ('z1', true), ('z2', false)"))
    await db.commit()
    antes = await _colunas(db, rascunho)
    do_model = await _colunas(db, modelo)
    original = mod.SCHEMA
    mod.SCHEMA = rascunho
    try:
        await passo("upgrade")
        assert await _colunas(db, rascunho) == do_model != antes
        assert await db.scalar(text(f"SELECT count(*) FROM {t} WHERE {mod.COLUNA} IS NULL")) == 2
        # O gatilho: a regra grava as duas juntas (fica); a pessoa mexe só no Vendas (some).
        await db.execute(
            text(f"UPDATE {t} SET vendas = false, {mod.COLUNA} = now() WHERE sku_base = 'z1'")
        )
        await db.execute(text(f"UPDATE {t} SET {mod.COLUNA} = now() WHERE sku_base = 'z2'"))
        await db.commit()
        marca = f"SELECT sku_base FROM {t} WHERE {mod.COLUNA} IS NOT NULL ORDER BY 1"
        assert list((await db.execute(text(marca))).scalars()) == ["z1", "z2"]
        await db.execute(text(f"UPDATE {t} SET vendas = true WHERE sku_base = 'z2'"))
        await db.execute(text(f"UPDATE {t} SET vendas = false WHERE sku_base = 'z1'"))
        await db.commit()
        assert list((await db.execute(text(marca))).scalars()) == ["z1"], "Vendas igual: fica"
        # Desce: recusa com marca (nada muda); sem marca, tira tudo.
        with pytest.raises(RuntimeError, match="há 1 produto"):
            await passo("downgrade")
        await db.rollback()
        assert await _colunas(db, rascunho) == do_model
        await db.execute(text(f"UPDATE {t} SET vendas = true WHERE sku_base = 'z1'"))
        await db.commit()
        await passo("downgrade")
        assert await _colunas(db, rascunho) == antes
        sem_funcao = await db.scalar(
            text(
                "SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace"
                " WHERE n.nspname = :s AND p.proname = :f"
            ),
            {"s": rascunho, "f": mod.GATILHO},
        )
        assert sem_funcao == 0
        await passo("upgrade")
        assert await _colunas(db, rascunho) == do_model
    finally:
        mod.SCHEMA = original
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()


# ================================================================ o roteiro (só leitura)


async def test_roteiro_simula_por_conexao_so_leitura(
    db: AsyncSession, queima_cena, monkeypatch, capsys
):
    async def _saldos():
        return SALDOS

    async def _csv():
        return p1._csv_do_erp(EXTRA)

    monkeypatch.setattr(derp, "ler_saldos", _saldos)
    monkeypatch.setattr(leitura, "buscar_produtos_do_erp", _csv)
    antes, linhas = await _regras(db), await p1._linhas(db)
    assert await roteiro._rodar(roteiro._argumentos(["--tudo"])) == 0
    fora = capsys.readouterr().out
    assert "NADA é gravado" in fora
    assert "Desligaria 2 números: 2 na tela Vendas e 0 fora dela." in fora
    assert "z2815 (Disponível: z2815.ci 0) [Avulso] — na Vendas: " in fora
    assert "desativada pela queima (preço fixado (1 contas); cartão da Conferência" in fora
    assert "Não mexe — Disponível desconhecido: 1" in fora
    assert await _regras(db) == antes and await p1._linhas(db) == linhas

    async def _fora():
        raise derp.ErpSemRespostaError("O ERP não respondeu ao Disponível dos produtos.")

    monkeypatch.setattr(derp, "ler_saldos", _fora)
    assert await roteiro._rodar(roteiro._argumentos([])) == 2
    assert "ERP sem resposta: a rodada não faria nada." in capsys.readouterr().out
