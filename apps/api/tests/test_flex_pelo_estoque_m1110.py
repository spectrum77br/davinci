"""M-1110 (18/12/2026): o Flex pelo Estoque do DaVinci com chave própria (FLEX_PELO_ESTOQUE).

- A chave nasce LIGADA e é separada da ESTOQUE_VENDA_PRIORIDADE_FLEX, que segue desligada e só
  governa a Prioridade, o brinde e a Troca (a M-706 não liga por causa desta).
- Com ela ligada, o Flex usa a posição do Estoque de venda como o ERP diz: liga com Disponível 1
  ou mais no armazém da conta, desliga com 0, religa o que foi desligado na conta, sem Bling nem
  products.stock e sem aprovação. As contas .cd (mala) não entram: nenhuma escrita.
- Com ela desligada, o Flex é o de antes (a trava das regras novas).
Nenhuma chamada externa: os clientes falsos de tests/test_flex_motor.
"""

# ruff: noqa: F811
from __future__ import annotations

import inspect

import pytest
from sqlalchemy import select

from app.config import Settings, get_settings
from app.models import FlexAnuncioEstado
from app.services import flex_config, saldo_lojas_erp
from tests.test_estoque_venda_flex_m707 import (  # noqa: F401 — fixtures e o cenário
    DESLIGADA,
    DISPONIVEL,
    LIGADA,
    OBSERVAR,
    _cenario,
    _em_uso,
    _leitura,
    _rodadas,
    _sem_bling_nem_products,
    estoque,
)
from tests.test_flex_tag_conta_m365 import c  # noqa: F401 — a fixture

pytestmark = pytest.mark.flex_pelo_estoque


@pytest.fixture(autouse=True)
def _chaves(monkeypatch):
    """A chave das regras novas no padrão do ar (desligada) e a do Flex ligada."""
    monkeypatch.setattr(get_settings(), "estoque_venda_prioridade_flex", "desligado")
    monkeypatch.setattr(get_settings(), "flex_pelo_estoque", True)
    flex_config.limpar_cache()


def test_a_chave_do_flex_nasce_ligada_e_a_das_regras_desligada():
    campos = Settings.model_fields
    assert campos["flex_pelo_estoque"].default is True
    assert campos["estoque_venda_prioridade_flex"].default == "desligado"


@pytest.mark.parametrize(
    ("chave_flex", "posicao", "flex", "prioridade"),
    [
        (True, LIGADA, LIGADA, DESLIGADA),
        (True, OBSERVAR, OBSERVAR, DESLIGADA),
        (True, DESLIGADA, DESLIGADA, DESLIGADA),
        (True, "lixo", DESLIGADA, DESLIGADA),
        (False, LIGADA, DESLIGADA, DESLIGADA),
        (False, OBSERVAR, DESLIGADA, DESLIGADA),
    ],
)
def test_a_posicao_do_flex_e_a_da_prioridade(monkeypatch, chave_flex, posicao, flex, prioridade):
    monkeypatch.setattr(get_settings(), "flex_pelo_estoque", chave_flex)
    assert saldo_lojas_erp.posicao_flex(posicao) == flex
    # A Prioridade (e o brinde, e a Troca) seguem pela chave das regras: nada muda para elas.
    assert saldo_lojas_erp.com_regras(posicao) == prioridade


def test_sem_aprovacao_e_a_chave_do_flex(monkeypatch):
    assert flex_config.sem_aprovacao() is True
    monkeypatch.setattr(get_settings(), "flex_pelo_estoque", False)
    assert flex_config.sem_aprovacao() is False
    monkeypatch.setattr(get_settings(), "estoque_venda_prioridade_flex", "ligado")
    assert flex_config.sem_aprovacao() is True  # sem a do Flex, a regra de antes


async def test_a_posicao_do_flex_vem_do_erp_sem_a_trava_das_regras(monkeypatch):
    async def ligada():
        return LIGADA

    monkeypatch.setattr(saldo_lojas_erp, "estado", ligada)
    assert await flex_config.carregar_estoque_venda() == LIGADA
    assert flex_config.tag_por_conta() == flex_config.TAG_ATIVO
    assert await saldo_lojas_erp.estado_regras() == DESLIGADA  # a Prioridade, como antes
    monkeypatch.setattr(get_settings(), "flex_pelo_estoque", False)
    assert await flex_config.carregar_estoque_venda() == DESLIGADA


def test_o_gancho_do_minuto_usa_a_posicao_do_flex():
    fonte = inspect.getsource(saldo_lojas_erp.rodada)
    gancho = fonte.index("flex_motor.estoque_no_minuto(leitura_flex(leitura))")
    assert fonte.index("if posicao_flex(leitura.estado) != DESLIGADO:") < gancho
    assert fonte.index("if not leitura.completa:") < gancho < fonte.index("== OBSERVAR:")


async def _mais_contas_cd(c) -> None:
    """As 4 contas de mala do ML (.cd, Saltinho), como no ar: nenhuma entra."""
    for nome, ext in (("forpaper", "MLBF1"), ("kfa", "MLBK1"), ("poofy", "MLBP1")):
        await c.conta(nome, ".cd", origem="SALTINHO - SP")
        await c.anuncio(nome, ext, "b025.12", flex=False)


async def test_liga_e_desliga_pelo_estoque_sem_a_chave_das_regras(c, db, estoque):
    """A chave do Flex ligada com a das regras desligada (o ar): decide pelo Estoque, liga com 1,
    desliga com 0, nada de Bling nem products.stock, as .cd sem escrita, a Prioridade igual."""
    await _cenario(c)
    await _mais_contas_cd(c)
    await db.commit()
    estoque.posicao, estoque.leitura = LIGADA, _leitura(DISPONIVEL)
    _sem_bling_nem_products(c)
    r = await _rodadas()
    assert r["rodou"] and r["estoque_venda"] == LIGADA, r
    em_uso = await _em_uso(db)
    assert em_uso["atlas"] == ".sp"
    assert {em_uso[n] for n in ("forpaper", "kfa", "marquezini", "poofy")} == {None}
    assert sorted(c.ml.escritas) == [
        ("desligar", "MLBA2"),
        ("desligar", "MLBA3"),
        ("ligar", "MLBA1"),
        ("ligar", "MLBA4"),
    ]
    escritos = {e for _a, e in c.ml.escritas}
    assert not escritos & {"MLBF1", "MLBK1", "MLBM1", "MLBP1"}  # .cd: nada
    assert flex_config.sem_aprovacao()

    # A peça acaba (Disponível 0): desliga; volta a 1: liga de novo.
    c.ml.chamadas.clear()
    estoque.leitura = _leitura({**DISPONIVEL, "dg010.sp": 0})
    await _rodadas()
    assert ("desligar", "MLBA1") in c.ml.escritas
    c.ml.chamadas.clear()
    estoque.leitura = _leitura({**DISPONIVEL, "dg010.sp": 1})
    await _rodadas()
    assert ("ligar", "MLBA1") in c.ml.escritas

    # Desligado na conta (fora do DaVinci): volta pela regra, sem aprovação.
    c.ml.estado["MLBA1"] = False
    c.ml.chamadas.clear()
    await _rodadas()
    assert c.ml.estado["MLBA1"] is True
    await db.rollback()
    est = await db.get(FlexAnuncioEstado, (c.iid["atlas"], "MLBA1"), populate_existing=True)
    assert (est.aguardando_aprovacao, est.desligado_mao_em) == (False, None)
    escritos = {e for _a, e in c.ml.escritas}
    assert not escritos & {"MLBF1", "MLBK1", "MLBM1", "MLBP1"}

    # A Prioridade não lê o Estoque por causa disto (a chave das regras segue desligada).
    lidas = estoque.lidas
    vazia = await saldo_lojas_erp.ler_saldos_regras()
    assert vazia.estado == DESLIGADA and estoque.lidas == lidas


async def test_sem_leitura_que_valha_nada_muda(c, db, estoque):
    await _cenario(c)
    await db.commit()
    estoque.posicao = LIGADA
    estoque.leitura = _leitura(DISPONIVEL, completa=False, motivo="menos produtos")
    r = await _rodadas()
    assert "nada ligado nem desligado" in r["motivo"] and c.ml.chamadas == []


async def test_chave_do_flex_desligada_e_o_flex_de_antes(c, db, estoque, monkeypatch):
    """Sem a chave do Flex (e com a das regras desligada): o robô de antes — products.stock, 3
    para ligar, o Estoque nem é lido."""
    monkeypatch.setattr(get_settings(), "flex_pelo_estoque", False)
    flex_config.limpar_cache()
    await c.produto("dg010.sp", 5)
    await c.produto("dg010.ci", 1)
    await c.produto("dg020.sp", 2)
    await c.produto("dg020.ci", 1)
    await c.conta("atlas", ".sp")
    await c.anuncio("atlas", "MLB1", "dg010.ci", flex=False)
    await c.anuncio("atlas", "MLB2", "dg020.ci", flex=False)  # 2 < 3: não liga
    await db.commit()
    estoque.posicao, estoque.leitura = LIGADA, _leitura({"dg010.sp": 0, "dg020.sp": 9})
    r = await _rodadas()
    assert "estoque_venda" not in r
    assert estoque.lidas == 0
    assert flex_config.estoque_venda() == DESLIGADA
    await db.rollback()
    est = {e.external_id: e for e in (await db.execute(select(FlexAnuncioEstado))).scalars()}
    assert est["MLB1"].desejado == "ligado" and est["MLB2"].desejado == "desligado"
    assert not flex_config.sem_aprovacao()
