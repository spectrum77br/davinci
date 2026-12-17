"""M-987 (Prévia 157, Parte A; 16/12/2026): o Simulador de importação de Compras.

- Um Simulador só (`compras_simulador`, migration 0680), o MESMO para Celular, Eletro e Mala, com
  os valores da planilha 67why AF2 do dono.
- A conta é a de services/simulacao_pdf.calcular (sem cópia): frete nacional em R$ (÷ câmbio) e
  inspeção em US$ (× câmbio); o AFRMM lido do Simulador (a Simulação do Financeiro continua 8%).
- O câmbio do dia é o PTAX de venda do Banco Central: aqui ele é SEMPRE de mentira (a função que
  fala com o BCB é trocada; nenhum teste chama o BCB).
- O câmbio do Simulador nunca mexe no de Compras (import_cotacao_params, Taxa do lote).
"""

from __future__ import annotations

import asyncio
import importlib.util
import time
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text

from app.models import ComprasSimulador, ImportCotacaoParams, ImportLote, UserRole
from app.models.base import Base
from app.services import compras_simulador as cs
from app.services import simulacao_pdf
from tests.conftest import _test_session
from tests.test_centros_custo_usuario_m982 import _ids, _pessoa, cena  # noqa: F401 (fixture)

pytestmark = pytest.mark.asyncio

COMPRAS_VER = {"importacao": {"view": True}}
COMPRAS_EDITAR = {"importacao": {"view": True, "edit": True}}
HOJE = date(2026, 12, 16)


class _BcbDeMentira:
    """O lugar do Banco Central: conta as chamadas e responde o que o teste mandar."""

    def __init__(self) -> None:
        self.chamadas = 0
        self.resposta: tuple[Decimal, date] | None = (Decimal("5.7691"), HOJE)
        self.erro: Exception | None = None

    async def __call__(self, dia: date) -> tuple[Decimal, date] | None:
        self.chamadas += 1
        if self.erro is not None:
            raise self.erro
        return self.resposta


@pytest_asyncio.fixture
async def bcb(monkeypatch):
    falso = _BcbDeMentira()
    monkeypatch.setattr(cs, "baixar_ptax", falso)
    monkeypatch.setattr(cs, "hoje", lambda: HOJE)
    return falso


async def _com_cambio(db, valor: str, dia: date = HOJE) -> ComprasSimulador:
    row = await cs.ler(db)
    row.cambio_dia, row.data_cambio = Decimal(valor), dia
    row.cambio_buscado_em = datetime.now(UTC)
    await db.commit()
    return row


# ─────────────────────────────────────────────── a conta (números do texto)


async def test_conta_bate_com_os_exemplos_do_texto(db, bcb):
    """Câmbio 5,70: US$ 20,38 × 2.050 → fator 2,05; a airfryer vidro (US$ 19,30 × 2.270) → fator
    2,03, chega por R$ 223,84. Com o PTAX 5,7691: fator 2,05.

    O texto fala em TOTAL US$ 85.716,71 e US$ 41,81 (R$ 238,33) para os 20,38 × 2.050 a 5,70; a
    conta do calcular() com os valores do Simulador dá US$ 85.731,20 e US$ 41,82 (R$ 238,37), e a
    5,7691 R$ 241,13 (texto: 241,09). O fator 2,05 e o exemplo da airfryer batem exatos; a
    diferença de US$ 14,49 no total vem de algum número da planilha AF2 que não está no texto
    (pergunta no relatório)."""
    row = await cs.ler(db)
    a = cs.calculo(row, Decimal("20.38"), Decimal(2050), {"cambio": Decimal("5.70")})
    assert round(a["fator"], 2) == 2.05
    assert a["total_processo_usd"] == 85731.2
    assert (a["valor_unidade_usd"], a["valor_unidade_brl"]) == (41.82, 238.37)
    assert a["cambio"] == 5.70 and a["cambio_proprio"] is True

    air = cs.calculo(row, Decimal("19.30"), Decimal(2270), {"cambio": Decimal("5.70")})
    assert round(air["fator"], 2) == 2.03
    assert air["valor_unidade_brl"] == 223.84

    await _com_cambio(db, "5.7691")
    p = cs.calculo(row, Decimal("20.38"), Decimal(2050))
    assert round(p["fator"], 2) == 2.05
    assert (p["valor_unidade_usd"], p["valor_unidade_brl"]) == (41.80, 241.13)
    assert p["cambio"] == 5.7691 and p["cambio_proprio"] is False


async def test_linhas_da_conta_com_frete_em_reais_e_inspecao_em_dolar(db, bcb):
    row = await cs.ler(db)
    a = cs.calculo(row, Decimal("20.38"), Decimal(2050), {"cambio": Decimal("5.70")})
    linhas = {ln["label"]: ln for ln in a["linhas"]}
    # Frete nacional guardado em R$ 6.500: em US$ = 6.500 ÷ 5,70.
    assert linhas["Frete Nacional"]["brl"] == 6500.0
    assert linhas["Frete Nacional"]["usd"] == round(6500 / 5.70, 2)
    # Inspeção guardada em US$ 200: em R$ = 200 × 5,70.
    assert (linhas["Inspeção (pré-embarque)"]["usd"], linhas["Inspeção (pré-embarque)"]["brl"]) == (
        200.0,
        1140.0,
    )
    assert linhas["AFRMM (8% Frete+Seguro)"]["usd"] == 520.0
    # O Simulador não tem "Outras Taxas"; o fator sai à parte.
    assert "Outras Taxas" not in linhas and "FATOR DE MULTIPLICAÇÃO" not in linhas
    assert linhas["TOTAL DO PROCESSO"]["destaque"] is True


async def test_afrmm_do_simulador_e_o_da_simulacao_antiga(db, bcb):
    """O AFRMM lido do Simulador; a Simulação do Financeiro (sem o atributo) continua 8%."""
    row = await cs.ler(db)
    row.aliquota_afrmm = Decimal("0.1")
    a = cs.calculo(row, Decimal("10"), Decimal(100), {"cambio": Decimal("5")})
    assert {ln["label"]: ln["usd"] for ln in a["linhas"]}["AFRMM (10% Frete+Seguro)"] == 650.0

    antiga = SimpleNamespace(
        taxa_cambio=5, frete_seguro_usd=1000, valor_unitario_usd=1, quantidade=1
    )
    d = simulacao_pdf.calcular(antiga)
    assert d["afrmm"] == 80.0
    assert [ln.label for ln in d["linhas"] if ln.label.startswith("AFRMM")] == [
        "AFRMM (8% Frete+Seguro)"
    ]


# ─────────────────────────────────────────────── o câmbio do dia (PTAX de mentira)


async def test_ultimo_dia_da_resposta_do_bcb():
    dados = {
        "value": [
            {"cotacaoVenda": 5.7012, "dataHoraCotacao": "2026-12-14 13:06:20.123"},
            {"cotacaoVenda": 5.7691, "dataHoraCotacao": "2026-12-16 13:04:25.555"},
            {"cotacaoVenda": 5.7400, "dataHoraCotacao": "2026-12-15 13:05:00.000"},
            {"cotacaoVenda": None, "dataHoraCotacao": "2026-12-17 13:00:00"},
            {"lixo": 1},
        ]
    }
    assert cs.ultimo_ptax(dados) == (Decimal("5.7691"), date(2026, 12, 16))
    assert cs.ultimo_ptax({"value": []}) is None
    assert cs.ultimo_ptax(None) is None
    # Resposta que não é a do BCB (proxy, página de erro com status 200): nada, sem erro.
    for estranha in ([1, 2], "<html>", {"value": "x"}, {"value": [1, "a", None]}):
        assert cs.ultimo_ptax(estranha) is None, estranha


async def test_url_do_ptax_de_venda_sem_chamar_o_bcb(monkeypatch):
    """A busca monta o período dos últimos dias (fim de semana = último dia útil) no formato
    MM-DD-AAAA; o transporte é de mentira."""
    pedidos: list[httpx.Request] = []

    def responder(req: httpx.Request) -> httpx.Response:
        pedidos.append(req)
        return httpx.Response(
            200, json={"value": [{"cotacaoVenda": 5.7691, "dataHoraCotacao": "2026-12-11 13:04"}]}
        )

    transporte = httpx.MockTransport(responder)
    original = httpx.AsyncClient

    def cliente(*a, **kw):
        kw["transport"] = transporte
        return original(*a, **kw)

    monkeypatch.setattr(cs.httpx, "AsyncClient", cliente)
    assert await cs.baixar_ptax(date(2026, 12, 13)) == (Decimal("5.7691"), date(2026, 12, 11))
    (req,) = pedidos
    assert req.url.host == "olinda.bcb.gov.br"
    assert "CotacaoDolarPeriodo" in req.url.path
    assert req.url.params["@dataInicial"] == "'12-03-2026'"
    assert req.url.params["@dataFinalCotacao"] == "'12-13-2026'"
    assert req.url.params["$format"] == "json"


async def test_get_busca_o_ptax_uma_vez_e_guarda(db, client, make_user, auth_as, bcb):
    u = await make_user(permissions=COMPRAS_VER)
    auth_as(u)
    r = await client.get("/api/importacao/simulador")
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert (corpo["cambio_dia"], corpo["data_cambio"]) == (5.7691, "2026-12-16")
    assert corpo["frete_seguro_usd"] == 6500.0 and corpo["aliquota_cofins"] == 0.0965
    assert corpo["taxa_siscomex_brl"] == 154.23 and corpo["aliquota_intermediacao"] == 0.16
    assert corpo["pode_editar"] is False
    # O guardado já é do dia: não busca de novo.
    await client.get("/api/importacao/simulador")
    assert bcb.chamadas == 1


async def test_falhou_fica_o_ultimo_com_a_data_dele_e_espera_30_min(
    db, client, make_user, auth_as, bcb
):
    await _com_cambio(db, "5.7012", date(2026, 12, 14))
    row = await cs.ler(db)
    row.cambio_buscado_em = None
    await db.commit()
    u = await make_user(permissions=COMPRAS_VER)
    auth_as(u)
    bcb.erro = httpx.ConnectError("fora do ar")
    r = await client.get("/api/importacao/simulador")
    assert (r.json()["cambio_dia"], r.json()["data_cambio"]) == (5.7012, "2026-12-14")
    assert bcb.chamadas == 1
    # Logo depois: não tenta de novo (no fim de semana o PTAX do dia nem existe).
    bcb.erro = None
    await client.get("/api/importacao/simulador")
    assert bcb.chamadas == 1
    # Passados 30 minutos, tenta e pega o novo.
    await db.execute(
        text("UPDATE compras_simulador SET cambio_buscado_em = :t"),
        {"t": datetime.now(UTC) - timedelta(minutes=31)},
    )
    await db.commit()
    r = await client.get("/api/importacao/simulador")
    assert (r.json()["cambio_dia"], r.json()["data_cambio"]) == (5.7691, "2026-12-16")
    assert bcb.chamadas == 2


async def test_bcb_com_dia_mais_velho_nao_volta_o_cambio(db, bcb):
    await _com_cambio(db, "5.7691", HOJE)
    bcb.resposta = (Decimal("5.70"), date(2026, 12, 12))
    assert await cs.atualizar_cambio(db, forcar=True) is False
    row = await cs.ler(db)
    assert (row.cambio_dia, row.data_cambio) == (Decimal("5.7691"), HOJE)


async def test_resposta_estranha_ou_lenta_do_bcb_nao_derruba_a_tela(
    db, client, make_user, auth_as, bcb, monkeypatch
):
    await _com_cambio(db, "5.7012", date(2026, 12, 14))
    auth_as(await make_user(permissions=COMPRAS_VER))
    for erro in (AttributeError("'list' object has no attribute 'get'"), RuntimeError("x")):
        await db.execute(text("UPDATE compras_simulador SET cambio_buscado_em = NULL"))
        await db.commit()
        bcb.erro = erro
        r = await client.get("/api/importacao/simulador")
        assert r.status_code == 200, r.text
        assert (r.json()["cambio_dia"], r.json()["data_cambio"]) == (5.7012, "2026-12-14")

    # Lento: o prazo é da busca inteira (o do httpx é por etapa).
    async def lento(dia):
        await asyncio.sleep(5)
        return (Decimal("5.7691"), HOJE)

    monkeypatch.setattr(cs, "baixar_ptax", lento)
    monkeypatch.setattr(cs, "TIMEOUT_TOTAL_PTAX_S", 0.05)
    await db.execute(text("UPDATE compras_simulador SET cambio_buscado_em = NULL"))
    await db.commit()
    inicio = time.monotonic()
    r = await client.get("/api/importacao/simulador")
    assert r.status_code == 200 and r.json()["cambio_dia"] == 5.7012
    assert time.monotonic() - inicio < 3


async def test_so_um_pedido_espera_o_bcb(db, bcb, monkeypatch):
    """A tentativa é gravada ANTES de chamar o BCB: quem chega durante a espera não chama de
    novo (segue com o guardado)."""
    await _com_cambio(db, "5.7012", date(2026, 12, 14))
    await db.execute(text("UPDATE compras_simulador SET cambio_buscado_em = NULL"))
    await db.commit()
    dos_outros: list[bool] = []

    async def enquanto_espera(dia):
        bcb.chamadas += 1
        async with _test_session() as outra:
            dos_outros.append(await cs.atualizar_cambio(outra))
        return (Decimal("5.7691"), HOJE)

    monkeypatch.setattr(cs, "baixar_ptax", enquanto_espera)
    assert await cs.atualizar_cambio(db) is True
    assert (bcb.chamadas, dos_outros) == (1, [False])


async def test_cambio_velho_nao_passa_por_cima_do_novo_gravado_durante_a_espera(
    db, bcb, monkeypatch
):
    """Uma leitura busca o PTAX de ontem enquanto o robô grava o de hoje: o de hoje fica."""
    await _com_cambio(db, "5.7012", date(2026, 12, 14))
    await db.execute(text("UPDATE compras_simulador SET cambio_buscado_em = NULL"))
    await db.commit()

    async def robo_grava_no_meio(dia):
        async with _test_session() as outra:
            await outra.execute(
                text("UPDATE compras_simulador SET cambio_dia = 5.8000, data_cambio = :d"),
                {"d": HOJE},
            )
            await outra.commit()
        return (Decimal("5.7400"), date(2026, 12, 15))

    monkeypatch.setattr(cs, "baixar_ptax", robo_grava_no_meio)
    assert await cs.atualizar_cambio(db) is False
    row = await cs.ler(db)
    assert (row.cambio_dia, row.data_cambio) == (Decimal("5.8000"), HOJE)


async def test_robo_do_dia_busca_mesmo_com_o_de_hoje(db, bcb):
    from app.worker import simulador_cambio_diario

    await _com_cambio(db, "5.7600", HOJE)
    await simulador_cambio_diario({})
    assert bcb.chamadas == 1
    await db.rollback()
    row = await db.get(ComprasSimulador, 1, populate_existing=True)
    assert row.cambio_dia == Decimal("5.7691")


# ─────────────────────────────────────────────── as rotas


async def test_patch_so_quem_edita_e_confere(db, client, make_user, auth_as, bcb):
    ve = await make_user(permissions=COMPRAS_VER)
    auth_as(ve)
    r = await client.patch("/api/importacao/simulador", json={"frete_seguro_usd": 7000})
    assert r.status_code == 403

    edita = await make_user(permissions=COMPRAS_EDITAR)
    auth_as(edita)
    r = await client.patch(
        "/api/importacao/simulador", json={"frete_seguro_usd": "7000", "aliquota_icms": 0.045}
    )
    assert r.status_code == 200, r.text
    assert (r.json()["frete_seguro_usd"], r.json()["aliquota_icms"]) == (7000.0, 0.045)
    assert r.json()["pode_editar"] is True
    row = await db.get(ComprasSimulador, 1, populate_existing=True)
    assert row.atualizado_por == edita.id
    for corpo in (
        {"aliquota_ii": 1.5},
        {"taxa_bl_brl": -1},
        {"cambio_dia": 6},
        {"aliquota_ii": "x"},
        {"taxa_bl_brl": 1e11},  # maior que a coluna (Numeric 12,2): 422, não 500
    ):
        r = await client.patch("/api/importacao/simulador", json=corpo)
        assert r.status_code == 422, corpo
    row = await db.get(ComprasSimulador, 1, populate_existing=True)
    assert row.aliquota_ii == Decimal("0.18")


async def test_calcular_com_o_proprio_do_produto(db, client, make_user, auth_as, bcb):
    await _com_cambio(db, "5.7691")
    u = await make_user(permissions=COMPRAS_VER)
    auth_as(u)
    r = await client.post(
        "/api/importacao/simulador/calcular",
        json={"valor_unitario_usd": 19.30, "quantidade": 2270, "proprio": {"cambio": 5.70}},
    )
    assert r.status_code == 200, r.text
    c = r.json()
    assert (round(c["fator"], 2), c["valor_unidade_brl"], c["cambio_proprio"]) == (
        2.03,
        223.84,
        True,
    )
    assert c["data_cambio"] == "2026-12-16"
    # Um item mudado só para o produto vale por cima do Simulador.
    r2 = await client.post(
        "/api/importacao/simulador/calcular",
        json={
            "valor_unitario_usd": 19.30,
            "quantidade": 2270,
            "proprio": {"cambio": 5.70, "frete_seguro_usd": 8000},
        },
    )
    assert r2.json()["total_processo_usd"] > c["total_processo_usd"]
    # Sem proprio: o câmbio do dia.
    r3 = await client.post(
        "/api/importacao/simulador/calcular", json={"valor_unitario_usd": 20.38, "quantidade": 2050}
    )
    assert (r3.json()["cambio"], r3.json()["cambio_proprio"]) == (5.7691, False)
    for corpo in (
        {"valor_unitario_usd": 0, "quantidade": 10},
        {"valor_unitario_usd": 1, "quantidade": 0},
        {"valor_unitario_usd": 1, "quantidade": 10, "proprio": {"nao_existe": 1}},
        {"valor_unitario_usd": 1, "quantidade": 10, "proprio": {"cambio": 0}},
        {"valor_unitario_usd": 1, "quantidade": 10, "proprio": {"cambio": 1e-320}},
        {"valor_unitario_usd": 1, "quantidade": 10, "proprio": {"cambio": 5000}},
        {"valor_unitario_usd": 1, "quantidade": 10, "proprio": {"aliquota_ii": 2}},
        # Correção da revisão da junção: true/false não viram 1/0.
        {"valor_unitario_usd": 1, "quantidade": 10, "proprio": {"cambio": True}},
        {"valor_unitario_usd": 1, "quantidade": 10, "proprio": {"aliquota_ii": False}},
    ):
        r = await client.post("/api/importacao/simulador/calcular", json=corpo)
        assert r.status_code == 422, corpo


async def test_sem_cambio_nenhum_pede_o_cambio(db, client, make_user, auth_as, bcb):
    bcb.resposta = None
    u = await make_user(permissions=COMPRAS_VER)
    auth_as(u)
    r = await client.get("/api/importacao/simulador")
    assert (r.json()["cambio_dia"], r.json()["data_cambio"]) == (None, None)
    r = await client.post(
        "/api/importacao/simulador/calcular", json={"valor_unitario_usd": 10, "quantidade": 10}
    )
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "sem_cambio")


async def test_cambio_do_simulador_nao_mexe_no_de_compras(db, client, make_user, auth_as, bcb):
    """Regra do dono: o câmbio do Simulador NUNCA se mistura com o de Compras."""
    params = ImportCotacaoParams(categoria="celular", taxa_cambio=Decimal("5.10"))
    lote = ImportLote(
        categoria="celular", nome="AG299", abertura=date(2026, 12, 1), taxa=Decimal("5.55")
    )
    db.add_all([params, lote])
    await db.commit()
    admin = await make_user(role=UserRole.ADMIN)
    auth_as(admin)
    await client.get("/api/importacao/simulador")
    await client.patch("/api/importacao/simulador", json={"frete_seguro_usd": 7000})
    await client.post(
        "/api/importacao/simulador/calcular",
        json={"valor_unitario_usd": 10, "quantidade": 10, "proprio": {"cambio": 6}},
    )
    await db.refresh(params)
    await db.refresh(lote)
    assert params.taxa_cambio == Decimal("5.10")
    assert lote.taxa == Decimal("5.55")


async def test_o_mesmo_simulador_para_quem_tem_um_centro_so(
    db,
    client,
    make_user,
    auth_as,
    bcb,
    cena,  # noqa: F811
):
    """O Simulador é o mesmo dos três departamentos: a cerca de centros (M-982) não o tranca (a
    marrocos, só com Mala, lê e simula)."""
    marrocos = await _pessoa(db, make_user, _ids(cena, "mala"), COMPRAS_VER)
    auth_as(marrocos)
    assert (await client.get("/api/importacao/simulador")).status_code == 200
    r = await client.post(
        "/api/importacao/simulador/calcular",
        json={"valor_unitario_usd": 10, "quantidade": 10, "proprio": {"cambio": 5}},
    )
    assert r.status_code == 200, r.text


# ─────────────────────────────────────────────── a migration 0680


ARQUIVO_0680 = Path(__file__).parents[1] / "alembic/versions/0680_compras_simulador.py"


def _carregar(arquivo: Path, nome: str):
    spec = importlib.util.spec_from_file_location(nome, arquivo)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _rodar(db, mod, passo: str) -> None:
    def rodar(conexao):
        with Operations.context(MigrationContext.configure(conexao)):
            getattr(mod, passo)()

    await (await db.connection()).run_sync(rodar)
    await db.commit()


async def test_migration_0680_sobe_e_desce_com_os_valores_da_planilha(db):
    mod = _carregar(ARQUIVO_0680, "m0680")
    assert (mod.revision, mod.down_revision) == (
        "0680_compras_simulador",
        "0679_usuario_centros_custo",
    )
    mod.SCHEMA = Base.metadata.schema
    assert {c for c, *_ in mod.VALORES} == set(cs.PADRAO)
    assert {c: Decimal(v) for c, _, _, v in mod.VALORES} == cs.PADRAO
    colunas = text(
        "SELECT column_name, data_type, numeric_precision, numeric_scale, is_nullable"
        " FROM information_schema.columns WHERE table_schema = :s"
        " AND table_name = 'compras_simulador' ORDER BY column_name"
    )
    do_model = (await db.execute(colunas, {"s": Base.metadata.schema})).all()
    restricoes = text(
        "SELECT c.conname, c.contype::text FROM pg_constraint c"
        " JOIN pg_class t ON t.oid = c.conrelid JOIN pg_namespace n ON n.oid = t.relnamespace"
        " WHERE n.nspname = :s AND t.relname = 'compras_simulador' ORDER BY 1"
    )
    do_model_r = (await db.execute(restricoes, {"s": Base.metadata.schema})).all()
    assert ("ck_compras_simulador_uma_linha", "c") in do_model_r
    await _rodar(db, mod, "downgrade")
    try:
        assert (await db.execute(colunas, {"s": Base.metadata.schema})).all() == []
    finally:
        await _rodar(db, mod, "upgrade")
    assert (await db.execute(colunas, {"s": Base.metadata.schema})).all() == do_model
    assert (await db.execute(restricoes, {"s": Base.metadata.schema})).all() == do_model_r
    row = await db.get(ComprasSimulador, 1, populate_existing=True)
    assert {c: getattr(row, c) for c in cs.CAMPOS} == cs.PADRAO
    assert (row.cambio_dia, row.data_cambio) == (None, None)
