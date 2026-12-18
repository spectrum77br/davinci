"""M-1111 (18/12/2026): a varredura de 1 hora do Flex, o teto de LIGAR por conta e o "Não
autorizado" para a loja que recusa sempre. Só com a chave do Flex pelo Estoque (M-1110) ligada.

- Desligado na conta volta em até 1 h: o que a regra quer ligado e está há mais de 1 h sem
  leitura vem antes dos que só precisam de releitura, é lido e ligado na MESMA rodada; a religada
  fica no flex_log com "religado: desligado fora do DaVinci".
- Mais de 50 para ligar numa rodada (o teto geral não vale mais para ligar); 429 para só a conta.
- 409 repetido vira Não autorizado na 3ª com 24 h; tenta 1 por dia e para depois do 7º dia; lido
  ligado limpa; 5xx nunca vira Não autorizado. Os de antes (409 gravado) entram na 1ª rodada.
Nenhuma chamada externa: os clientes falsos de tests/test_flex_motor.
"""

# ruff: noqa: F811
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from app.config import get_settings
from app.models import FlexAnuncioEstado, FlexLog
from app.services import flex_config, flex_motor
from app.services.flex_motor import Anuncio, Decisao, _Estado
from app.services.marketplaces import flex_api
from app.services.marketplaces.flex_api import ResultadoFlex
from tests.test_estoque_venda_flex_m707 import (  # noqa: F401 — fixtures
    LIGADA,
    _leitura,
    _rodadas,
    _sem_bling_nem_products,
    estoque,
)
from tests.test_flex_motor import FakeML
from tests.test_flex_tag_conta_m365 import c  # noqa: F401 — a fixture

pytestmark = pytest.mark.flex_pelo_estoque

R409 = ResultadoFlex(flex_api.REPETIR, status_http=409, detalhe="can't activate item")
R503 = ResultadoFlex(flex_api.REPETIR, status_http=503, detalhe="service unavailable")
R429 = ResultadoFlex(flex_api.REPETIR, status_http=429, detalhe="too_many_requests")


@pytest.fixture(autouse=True)
def _chaves(monkeypatch):
    monkeypatch.setattr(get_settings(), "estoque_venda_prioridade_flex", "desligado")
    monkeypatch.setattr(get_settings(), "flex_pelo_estoque", True)
    flex_config.limpar_cache()


class Relogio:
    """O `agora` do robô, que o teste adianta."""

    def __init__(self, mp):
        self.t = datetime.now(UTC)
        mp.setattr(flex_motor, "_agora", lambda: self.t)

    def passa(self, **kw) -> None:
        self.t += timedelta(**kw)


# ---- Puras ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("res", "conta"),
    [
        (R409, True),
        (ResultadoFlex(flex_api.ERRO, status_http=400, detalhe="bad"), True),
        (ResultadoFlex(flex_api.INELEGIVEL, status_http=403, detalhe="item down"), True),
        (R429, False),
        (R503, False),
        (ResultadoFlex(flex_api.REPETIR, detalhe="rede: timeout"), False),
        (ResultadoFlex(flex_api.SEM_PERMISSAO, status_http=401), False),
        (ResultadoFlex(flex_api.REPETIR, detalhe="o Estoque mostra só 0 peça(s)"), False),
        (ResultadoFlex(flex_api.OK, has_flex=True, status_http=204), False),
    ],
)
def test_so_o_erro_que_nao_e_passageiro_conta(res, conta):
    assert flex_motor.recusa_da_loja(res) is conta


def test_nao_autorizado_tenta_uma_vez_por_dia_por_7_dias():
    t = datetime(2026, 12, 18, 10, tzinfo=UTC)
    tenta = flex_motor.nao_autorizado_tenta_hoje
    assert not tenta(None, None, t)
    assert not tenta(t, t + timedelta(days=1), t + timedelta(hours=23))
    assert tenta(t, t + timedelta(days=1), t + timedelta(days=1))
    assert tenta(t, None, t + timedelta(days=6, hours=23))
    assert not tenta(t, None, t + timedelta(days=7))  # depois do 7º dia, para


def test_na_fila_quem_quer_ligado_ha_mais_de_1_hora_vem_antes():
    agora = datetime(2026, 12, 18, 10, tzinfo=UTC)
    iid = uuid.uuid4()

    def ad(ext):
        return Anuncio(iid, ext, "ml")

    anuncios = [ad("VELHO"), ad("QUER"), ad("NOVO"), ad("DIFERENTE")]
    quer = ("QUER", "NOVO", "DIFERENTE")
    decisoes = {
        a.chave: Decisao("ligado" if a.external_id in quer else "desligado", "teste")
        for a in anuncios
    }

    def est(obs, horas):
        quando = agora - timedelta(hours=horas)
        return _Estado("ml", "ligado", obs, quando, None, leitura_em=quando)

    estados = {
        (iid, "VELHO"): est("desligado", 7),  # só precisa de releitura (6 h)
        (iid, "QUER"): est("ligado", 1.1),  # a regra quer ligado: 1 h
        (iid, "NOVO"): est("ligado", 0.5),
        (iid, "DIFERENTE"): est("desligado", 0.2),  # o Flex diferente do que a regra quer
    }
    fila = flex_motor._escolher_leituras(anuncios, decisoes, estados, None, agora, varredura=True)
    assert [a.external_id for a in fila] == ["DIFERENTE", "QUER", "VELHO", "NOVO"]
    antes = flex_motor._escolher_leituras(anuncios, decisoes, estados, None, agora)
    assert [a.external_id for a in antes][:2] == ["VELHO", "DIFERENTE"]  # sem a varredura
    assert flex_motor._leituras_da_varredura(fila, decisoes, estados, agora) == 2
    assert flex_motor.varredura_atrasados(anuncios, decisoes, estados, set(), agora) == (3, 1)
    lido = flex_motor.varredura_atrasados(anuncios, decisoes, estados, {(iid, "QUER")}, agora)
    assert lido == (3, 0)


# ---- No banco ------------------------------------------------------------------------------


async def _atlas(c, *exts: str, sku: str = "dg010.ci") -> None:
    if "dg010.ci" not in c.produtos:
        for s, n in (("dg010.sp", 0), ("dg010.ci", 9), ("dg020.sp", 0), ("dg020.ci", 9)):
            await c.produto(s, n)
    if "atlas" not in c.iid:
        await c.conta("atlas", ".sp")
    for ext in exts:
        await c.anuncio("atlas", ext, sku, flex=False)


async def _estado(db, ext: str) -> FlexAnuncioEstado:
    await db.rollback()
    q = select(FlexAnuncioEstado).where(FlexAnuncioEstado.external_id == ext)
    return (await db.execute(q.execution_options(populate_existing=True))).scalar_one()


async def _logs(db, ext: str, acao: str = "ligar") -> list[FlexLog]:
    await db.rollback()
    q = select(FlexLog).where(FlexLog.external_id == ext, FlexLog.acao == acao)
    return list((await db.execute(q.order_by(FlexLog.id))).scalars())


async def test_desligado_na_conta_volta_na_mesma_rodada_em_ate_1_hora(c, db, estoque, monkeypatch):
    relogio = Relogio(monkeypatch)
    await _atlas(c, "MLBA1")
    await _atlas(c, "MLBA2", sku="dg020.ci")  # sem peça: a regra quer desligado
    await db.commit()
    estoque.posicao, estoque.leitura = LIGADA, _leitura({"dg010.sp": 2, "dg020.sp": 0})
    _sem_bling_nem_products(c)
    await _rodadas()
    assert c.ml.estado == {"MLBA1": True, "MLBA2": False}

    # Alguém desliga na conta. MLBA2 foi lido há 7 h (só precisa de releitura); MLBA1 há 61 min.
    c.ml.estado["MLBA1"] = False
    relogio.passa(hours=7)
    await db.execute(
        update(FlexAnuncioEstado)
        .where(FlexAnuncioEstado.external_id == "MLBA1")
        .values(leitura_em=relogio.t - timedelta(minutes=61))
    )
    await db.commit()
    monkeypatch.setattr(flex_motor, "_TETO_LEITURAS_ML", 1)  # uma leitura só: a da varredura
    c.ml.chamadas.clear()
    r = await flex_motor.rodar_motor()
    assert c.ml.leituras == ["MLBA1"]
    assert ("ligar", "MLBA1") in c.ml.escritas and c.ml.estado["MLBA1"] is True
    assert r["varredura_atrasados"] == 0 and r["varredura_quer_ligado"] == 1
    logs = await _logs(db, "MLBA1")
    assert logs[-1].resultado == "ok"
    assert logs[-1].motivo.startswith(flex_motor.MOTIVO_RELIGADO)
    est = await _estado(db, "MLBA1")
    assert est.desligado_fora_em is None and est.desligado_mao_em is None

    # Persistente: desligou de novo, religa de novo (sem limite de vezes).
    for _ in range(2):
        c.ml.estado["MLBA1"] = False
        relogio.passa(minutes=61)
        await flex_motor.rodar_motor()
        assert c.ml.estado["MLBA1"] is True
    religados = [x for x in await _logs(db, "MLBA1") if (x.motivo or "").startswith("religado")]
    assert len(religados) == 3

    # A Shopee/ML ligado pelo DaVinci e a regra mudando (saldo 0): desliga, sem marca de "fora".
    estoque.leitura = _leitura({"dg010.sp": 0, "dg020.sp": 0})
    relogio.passa(minutes=61)
    await flex_motor.rodar_motor()
    assert c.ml.estado["MLBA1"] is False
    assert (await _estado(db, "MLBA1")).desligado_fora_em is None


async def test_mais_de_50_para_ligar_numa_rodada(c, db, estoque):
    assert get_settings().flex_teto_escritas_por_rodada == 50
    exts = [f"MLBX{i:03d}" for i in range(60)]
    await _atlas(c, *exts)
    await db.commit()
    estoque.posicao, estoque.leitura = LIGADA, _leitura({"dg010.sp": 2})
    _sem_bling_nem_products(c)
    r = await _rodadas()
    assert sorted(e for a, e in c.ml.escritas if a == "ligar") == exts
    assert "adiados_teto" not in r


async def test_429_para_so_aquela_conta(c, db, estoque, monkeypatch):
    await _atlas(c, *[f"MLBA{i}" for i in range(10)])
    await c.conta("fiore", ".sp")
    for i in range(10):
        await c.anuncio("fiore", f"MLBF{i}", "dg010.ci", flex=False)
    await db.commit()
    estoque.posicao, estoque.leitura = LIGADA, _leitura({"dg010.sp": 2})
    _sem_bling_nem_products(c)
    atlas = FakeML({f"MLBA{i}": False for i in range(10)})
    atlas.ligar_resposta = {f"MLBA{i}": R429 for i in range(10)}
    de_sempre = flex_motor.montar_cliente

    async def cliente(integ):
        return atlas if integ.name == "atlas" else await de_sempre(integ)

    monkeypatch.setattr(flex_motor, "montar_cliente", cliente)
    r = await _rodadas()
    ligar_atlas = [e for a, e in atlas.escritas if a == "ligar"]
    assert 1 <= len(ligar_atlas) <= flex_motor._LIGAR_PARALELO
    assert r.get("adiados_limite", 0) >= 10 - len(ligar_atlas)
    assert sorted(e for a, e in c.ml.escritas if a == "ligar") == [f"MLBF{i}" for i in range(10)]
    assert (await _estado(db, "MLBA0")).nao_autorizado_em is None  # 429 é passageiro


async def test_409_vira_nao_autorizado_tenta_1_por_dia_e_para(c, db, estoque, monkeypatch):
    relogio = Relogio(monkeypatch)
    await _atlas(c, "MLBA1")
    await db.commit()
    estoque.posicao, estoque.leitura = LIGADA, _leitura({"dg010.sp": 2})
    _sem_bling_nem_products(c)
    c.ml.ligar_resposta["MLBA1"] = R409

    def tentativas() -> int:
        return sum(1 for a, e in c.ml.escritas if (a, e) == ("ligar", "MLBA1"))

    await _rodadas()  # 1ª recusa
    assert tentativas() == 1
    est = await _estado(db, "MLBA1")
    assert (est.recusas, est.nao_autorizado_em) == (1, None)
    assert est.proxima_tentativa - relogio.t <= timedelta(hours=1)
    relogio.passa(hours=1, minutes=1)
    await flex_motor.rodar_motor()  # 2ª
    relogio.passa(hours=1, minutes=1)
    await flex_motor.rodar_motor()  # 3ª, mas sem 24 h desde a 1ª: ainda não
    est = await _estado(db, "MLBA1")
    assert est.recusas == 3 and est.nao_autorizado_em is None and tentativas() == 3
    relogio.passa(hours=22)
    await flex_motor.rodar_motor()  # 4ª, com 24 h: Não autorizado
    est = await _estado(db, "MLBA1")
    assert est.nao_autorizado_em == relogio.t
    assert est.desejado == "inelegivel"
    assert est.motivo == "Não autorizado: 409 can't activate item — 4 tentativas"
    assert est.proxima_tentativa == relogio.t + timedelta(days=1)

    # Não autorizado: 1 tentativa por dia por 7 dias, e para.
    for dia in range(1, 9):
        antes = tentativas()
        relogio.passa(hours=12)
        await flex_motor.rodar_motor()
        assert tentativas() == antes  # meio dia: nada
        relogio.passa(hours=12, minutes=1)
        await flex_motor.rodar_motor()
        assert tentativas() == antes + (1 if dia < 7 else 0), dia
    est = await _estado(db, "MLBA1")
    assert est.desejado == "inelegivel" and est.motivo.startswith("Não autorizado: 409")

    # Lido ligado (alguém ligou na conta): sai sozinho.
    c.ml.estado["MLBA1"] = True
    relogio.passa(hours=7)
    await flex_motor.rodar_motor()
    est = await _estado(db, "MLBA1")
    assert (est.recusa, est.recusas, est.nao_autorizado_em) == (None, 0, None)
    assert est.desejado == "ligado"


async def test_5xx_nunca_vira_nao_autorizado(c, db, estoque, monkeypatch):
    relogio = Relogio(monkeypatch)
    await _atlas(c, "MLBA1")
    await db.commit()
    estoque.posicao, estoque.leitura = LIGADA, _leitura({"dg010.sp": 2})
    _sem_bling_nem_products(c)
    c.ml.ligar_resposta["MLBA1"] = R503
    await _rodadas()
    for _ in range(30):
        relogio.passa(hours=1, minutes=1)
        await flex_motor.rodar_motor()
    est = await _estado(db, "MLBA1")
    assert est.tentativas >= 30
    assert (est.recusas, est.nao_autorizado_em, est.desejado) == (0, None, "ligado")
    assert est.proxima_tentativa - relogio.t <= timedelta(hours=1)


async def test_voltar_a_ativo_na_loja_tira_o_nao_autorizado(c, db, estoque, monkeypatch):
    relogio = Relogio(monkeypatch)
    await _atlas(c, "MLBA1")
    await db.commit()
    estoque.posicao, estoque.leitura = LIGADA, _leitura({"dg010.sp": 2})
    _sem_bling_nem_products(c)
    c.ml.ligar_resposta["MLBA1"] = ResultadoFlex(
        flex_api.INELEGIVEL, status_http=403, detalhe="item down"
    )
    await _rodadas()
    est = await _estado(db, "MLBA1")
    assert est.nao_autorizado_em is not None  # recusa definitiva: Não autorizado já
    await db.execute(
        update(FlexAnuncioEstado)
        .where(FlexAnuncioEstado.external_id == "MLBA1")
        .values(status_anuncio="paused", status_em=relogio.t - timedelta(days=1))
    )
    await db.commit()
    del c.ml.ligar_resposta["MLBA1"]
    c.ml.conta_itens = {"MLBA1": "active"}  # a descoberta vê o anúncio ativo de novo
    relogio.passa(days=2)
    await db.execute(
        update(flex_motor.FlexConta).values(descoberta_em=relogio.t - timedelta(days=3))
    )
    await db.commit()
    await _rodadas()
    est = await _estado(db, "MLBA1")
    assert est.nao_autorizado_em is None and est.recusa is None
    assert c.ml.estado["MLBA1"] is True


async def test_os_409_gravados_viram_nao_autorizado_na_1a_rodada(c, db, estoque, monkeypatch):
    """Os 10 do ar (ultimo_erro "ligar: 409 …", 88 a 134 tentativas) entram já na 1ª rodada; o
    barrado pelo Bling (dg091) perde a espera e liga pelo Estoque."""
    relogio = Relogio(monkeypatch)
    await _atlas(c, "MLBA1", "MLBA2")
    await db.commit()
    iid = c.iid["atlas"]
    for ext, erro, n in (
        ("MLBA1", "ligar: 409 can't activate item", 89),
        ("MLBA2", "ligar: o Bling mostra só 0 peça(s) livre(s) em dg010.sp — precisa de 3", 32),
    ):
        db.add(
            FlexAnuncioEstado(
                integration_id=iid, external_id=ext, plataforma="ml", desejado="ligado",
                observado="desligado", observado_em=relogio.t - timedelta(hours=2),
                tentativas=n, ultimo_erro=erro, aguardando_aprovacao=False, leitura_falhas=0,
                proxima_tentativa=relogio.t + timedelta(hours=5),
            )
        )  # fmt: skip
    db.add(
        FlexLog(
            integration_id=iid, external_id="MLBA1", plataforma="ml", acao="ligar",
            modo="ativo", resultado="erro", erro="409 can't activate item",
            criado_em=relogio.t - timedelta(days=9),
        )
    )  # fmt: skip
    await db.commit()
    estoque.posicao, estoque.leitura = LIGADA, _leitura({"dg010.sp": 2})
    _sem_bling_nem_products(c)
    r = await flex_motor.rodar_motor()
    assert r["nao_autorizado_herdados"] == 1 and r["esperas_do_bling_soltas"] == 1
    est = await _estado(db, "MLBA1")
    assert est.nao_autorizado_em == relogio.t
    assert est.recusas == 89 and est.recusa_desde == relogio.t - timedelta(days=9)
    assert est.motivo == "Não autorizado: 409 can't activate item — 89 tentativas"
    assert ("ligar", "MLBA1") not in c.ml.escritas
    assert ("ligar", "MLBA2") in c.ml.escritas and c.ml.estado["MLBA2"] is True


async def test_chave_do_flex_desligada_o_robo_de_antes(c, db, estoque, monkeypatch):
    """Sem a chave do Flex: sem varredura nem Não autorizado (o 409 segue tentando)."""
    monkeypatch.setattr(get_settings(), "flex_pelo_estoque", False)
    monkeypatch.setattr(get_settings(), "estoque_venda_prioridade_flex", "ligado")
    flex_config.limpar_cache()
    relogio = Relogio(monkeypatch)
    await _atlas(c, "MLBA1")
    await db.commit()
    estoque.posicao, estoque.leitura = LIGADA, _leitura({"dg010.sp": 2})
    _sem_bling_nem_products(c)
    c.ml.ligar_resposta["MLBA1"] = R409
    r = await _rodadas()
    assert "varredura_atrasados" not in r
    for _ in range(4):
        relogio.passa(hours=13)
        await flex_motor.rodar_motor()
    est = await _estado(db, "MLBA1")
    assert est.nao_autorizado_em is None and est.recusas == 0 and est.desejado == "ligado"
