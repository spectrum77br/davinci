"""M-707 (10/12/2026): o Flex do anúncio por conta pela chave "Estoque de venda".

- A chave manda na tag por conta e nos números da regra (Desligado = o .env; Ligado = "ativo" e 1).
- Estoque Flex = o Disponível do Estoque do código no armazém da conta (kit: a menor peça; sem
  produto: 0). Liga com 1 ou mais em todas as variações, desliga com alguma em 0.
- Ligado: as contas do local entram juntas, a conta "—" fica de fora, a de mala (.cd, Saltinho)
  só depois de liberada; nada de products.stock nem de Bling; teto de escritas; leitura incompleta
  não mexe em nada.
- Sem aprovação em qualquer posição: o desligado à mão volta pela regra.
- Observar: o robô como em Desligado; a regra nova só no registro (flex_tag_conta).
- Na hora: o gancho do minuto, pela mesma leitura, e o passe só dos anúncios que mudaram.
Nenhuma chamada externa: clientes falsos.
"""

from __future__ import annotations

import inspect
import uuid
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from sqlalchemy import select, update

from app.config import get_settings
from app.models import FlexAnuncioEstado, Product, StoreInfo, StoreInfoFlex
from app.services import (
    flex_config,
    flex_local,
    flex_motor,
    flex_tag_conta,
    flex_tag_em_uso,
    saldo_lojas_erp,
)
from app.services.flex_local import TagDaConta
from app.services.flex_motor import Anuncio, ConfigFlex, EstoqueFlex, Variacao
from app.services.saldo_lojas_erp import CodigoVenda, Leitura
from tests.test_flex_motor import FakeML
from tests.test_flex_tag_conta_m365 import SBC, Cenario, c  # noqa: F401 — c é a fixture

LIGADA, OBSERVAR, DESLIGADA = "ligada", "observar", "desligada"
SP = TagDaConta(cidade=SBC, lote="sp")


@pytest.fixture(autouse=True)
def _regras_novas_ligadas(monkeypatch):
    """11/12/2026: as regras novas da M-707 só valem com a chave ESTOQUE_VENDA_PRIORIDADE_FLEX em
    "ligado" (nasce desligada); aqui ela está ligada. Desligada = os testes de sempre do Flex."""
    monkeypatch.setattr(get_settings(), "estoque_venda_prioridade_flex", "ligado")


def _codigo(sku: str, disponivel: int, *, ativo: bool = True) -> CodigoVenda:
    pecas = sku.split("+")
    numero = "+".join(p.rsplit(".", 1)[0] if p.count(".") else p for p in pecas)
    armazem = {"." + p.rsplit(".", 1)[1] for p in pecas if "." in p}
    return CodigoVenda(
        sku=sku,
        numero=numero,
        armazem=armazem.pop() if len(armazem) == 1 else None,
        kit=len(pecas) > 1,
        ativo=ativo,
        disponivel=disponivel,
        venda=disponivel,
    )


def _leitura(disponivel: dict[str, int], estado: str = LIGADA, **kw) -> Leitura:
    codigos = {s: _codigo(s, n) for s, n in disponivel.items()}
    base = {"completa": True, "produtos": len(codigos)}
    return Leitura(estado=estado, chave=estado, codigos=codigos, **{**base, **kw})


# ---- A chave -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("posicao", "env", "tag", "liga", "desliga"),
    [
        (DESLIGADA, "observar", "observar", 3, 1),
        (DESLIGADA, "desligado", "desligado", 3, 1),
        (DESLIGADA, "ativo", "ativo", 3, 1),
        (OBSERVAR, "desligado", "observar", 3, 1),
        (OBSERVAR, "observar", "observar", 3, 1),
        (LIGADA, "observar", "ativo", 1, 1),
        (LIGADA, "desligado", "ativo", 1, 1),
        ("lixo", "observar", "observar", 3, 1),
    ],
)
def test_a_chave_manda_na_tag_por_conta_e_nos_numeros(
    monkeypatch, posicao, env, tag, liga, desliga
):
    cfg = get_settings()
    monkeypatch.setattr(cfg, "flex_tag_por_conta", env)
    monkeypatch.setattr(cfg, "flex_n_liga", 3)
    monkeypatch.setattr(cfg, "flex_n_desliga", 1)
    flex_config.usar_estoque_venda(posicao)
    assert flex_config.tag_por_conta() == tag
    regra = ConfigFlex.das_configuracoes()
    assert (regra.n_liga, regra.n_desliga) == (liga, desliga)
    assert ConfigFlex.das_configuracoes(estoque=True).n_liga == 1


async def test_a_posicao_vem_do_redis_e_sem_ele_e_desligado(monkeypatch):
    async def ligada():
        return LIGADA

    async def quebra():
        raise RuntimeError("sem redis")

    monkeypatch.setattr(saldo_lojas_erp, "estado", ligada)
    assert await flex_config.carregar_estoque_venda() == LIGADA
    monkeypatch.setattr(saldo_lojas_erp, "estado", quebra)
    assert await flex_config.carregar_estoque_venda() == DESLIGADA
    flex_config.limpar_cache()
    assert flex_config.estoque_venda() == DESLIGADA


# ---- A regra pura ------------------------------------------------------------------------------


def test_estoque_flex_do_codigo_do_kit_e_do_que_falta():
    leitura = _leitura({"dg010.sp": 2, "dg030.sp": 4, "a001.sp": 1, "kit.sp+x.sp": 7, "x1": 5})
    leitura.codigos["dg099.sp"] = _codigo("dg099.sp", 9, ativo=False)
    e = EstoqueFlex.da_leitura(leitura)
    assert e.de("dg010.sp") == 2 and e.de("DG010.SP ") == 2
    assert e.de("kit.sp+x.sp") == 7  # o kit com código: o Disponível dele
    assert e.de("dg030.sp+a001.sp") == 1  # sem código: a menor peça
    assert e.de("dg030.sp+x1") == 4  # a peça sem tag conta como ela é
    assert e.de("dg030.sp+nao.sp") == 0  # peça sem produto
    assert e.de("dg040.sp") == 0 and e.de("") == 0 and e.de(None) == 0
    assert e.de("dg099.sp") == 0  # inativo no Estoque


def _ad(*skus, observado="desligado", publicado=5, tag=SP) -> Anuncio:
    return Anuncio(
        uuid.uuid4(),
        "1",
        "ml",
        variacoes=tuple(Variacao(sku=s, estoque_publicado=publicado) for s in skus),
        observado=observado,
        tag=tag,
    )


@pytest.mark.parametrize(
    ("skus", "estoque", "quer"),
    [
        (("dg010.ci",), {"dg010.sp": 1}, "ligado"),  # liga com 1
        (("dg010.ci",), {"dg010.sp": 0}, "desligado"),  # desliga com 0
        (("dg010.ci",), {"dg010.sp": -2}, "desligado"),
        (("dg010.ci",), {}, "desligado"),  # sem produto no armazém: 0
        (("dg010.ci", "dg020.ci"), {"dg010.sp": 1, "dg020.sp": 9}, "ligado"),  # todas com 1+
        (("dg010.ci", "dg020.ci"), {"dg010.sp": 0, "dg020.sp": 9}, "desligado"),  # alguma em 0
        (("dg030.ci+a001.ci",), {"dg030.sp": 4, "a001.sp": 1}, "ligado"),  # kit: menor peça
        (("dg030.ci+a001.ci",), {"dg030.sp": 4, "a001.sp": 0}, "desligado"),
    ],
)
def test_regra_nova_liga_com_1_e_desliga_com_0(skus, estoque, quer):
    cfg = ConfigFlex.das_configuracoes(estoque=True)
    cfg = replace(cfg, kits=True)
    e = EstoqueFlex(estoque)
    a = _ad(*skus)
    saldos = flex_motor.saldos_do_estoque(e, flex_motor._skus_sp([a], cfg, SP))
    assert flex_motor.decidir(a, saldos, cfg).desejado == quer
    # Ligado lá fora com 1 peça: continua (sem histerese, sem "precisa de 3").
    if quer == "ligado":
        assert flex_motor.decidir(replace(a, observado="ligado"), saldos, cfg).desejado == quer


def test_sem_vinculo_pausado_e_robo_nao_mexe_continuam():
    cfg = ConfigFlex.das_configuracoes(estoque=True)
    e = EstoqueFlex({"dg010.sp": 5})
    saldos = flex_motor.saldos_do_estoque(e, ["dg010.sp"])
    sem = replace(_ad("dg010.ci"), variacoes=())
    assert flex_motor.decidir(sem, saldos, cfg).desejado == "inelegivel"
    pausado = replace(_ad("dg010.ci"), status="paused")
    assert flex_motor.decidir(pausado, saldos, cfg).desejado == "desligado"
    nao = replace(_ad("dg010.ci", observado="desligado"), nao_mexe="pedido do dono")
    assert flex_motor.decidir(nao, saldos, cfg).desejado == "desligado"


# ---- No banco ----------------------------------------------------------------------------------


class _Pool:
    def __init__(self):
        self.jobs: list[tuple[str, str | None]] = []

    async def enqueue_job(self, nome, *args, _job_id=None, **kw):
        self.jobs.append((nome, _job_id))
        return object()


@pytest.fixture
def estoque(c, monkeypatch):  # noqa: F811
    """A chave e a leitura do Estoque (falsas), as chaves do Redis só deste teste, o robô
    escrevendo, o Bling e o products.stock proibidos em Ligado (o teste liga quando quer)."""
    marca = uuid.uuid4().hex[:8]
    monkeypatch.setattr(flex_motor, "ESTOQUE_GUARDADO", f"teste:{marca}:flex:disp")
    monkeypatch.setattr(flex_motor, "ESTOQUE_MUDOU", f"teste:{marca}:flex:mudou")
    pool = _Pool()

    async def get_pool():
        return pool

    monkeypatch.setattr("app.worker_pool.get_arq_pool", get_pool)

    class E:
        posicao = DESLIGADA
        leitura = _leitura({})
        lidas = 0
        jobs = pool.jobs

    async def posicao():
        return E.posicao

    async def ler():
        E.lidas += 1
        return E.leitura

    monkeypatch.setattr(saldo_lojas_erp, "estado", posicao)
    monkeypatch.setattr(saldo_lojas_erp, "ler_saldos", ler)
    cfg = get_settings()
    monkeypatch.setattr(cfg, "flex_modo", "ativo")
    monkeypatch.setattr(cfg, "flex_teto_escritas_por_rodada", 50)
    monkeypatch.setattr(flex_motor, "_DESLIGAR_PARALELO", 1)

    de_sempre = flex_motor.montar_cliente

    async def cliente(integ):
        cli = await de_sempre(integ)
        if integ.name == "marquezini":  # a mala do ML sai de Saltinho
            mala = FakeML()
            mala.estado, mala.chamadas = cli.estado, cli.chamadas
            mala.assinatura = replace(cli.assinatura, origem_cidade="Saltinho")
            return mala
        return cli

    async def bling(skus):
        async with flex_motor.session_scope() as s:
            q = select(Product.sku, Product.stock).where(Product.sku.in_(skus))
            return dict((await s.execute(q)).tuples().all())

    monkeypatch.setattr(flex_motor, "montar_cliente", cliente)
    monkeypatch.setattr(flex_motor, "saldos_bling", bling)
    flex_local.limpar_cache()
    return E


def _sem_bling_nem_products(c):  # noqa: F811
    def nao(*a, **k):
        raise AssertionError("em Ligado, o Estoque: nem Bling nem products.stock")

    c.mp.setattr(flex_motor, "saldos_bling", nao)
    c.mp.setattr(flex_motor, "calcular_saldos", nao)


async def _cenario(c: Cenario) -> None:  # noqa: F811
    """products.stock diz o contrário do Estoque em tudo: quem decide aparece."""
    for sku, stock, cat in [
        ("dg010.sp", 0, "Celular"), ("dg010.ci", 9, "Celular"), ("dg020.sp", 50, "Celular"),
        ("dg020.ci", 9, "Celular"), ("dg030.sp", 0, "Celular"), ("a001.sp", 0, "Celular"),
        ("dg030.ci", 9, "Celular"), ("a001.ci", 9, "Celular"), ("dg040.ci", 9, "Celular"),
        ("dg040.sp", 50, "Celular"), ("b025.12", 0, "Mala"),
    ]:  # fmt: skip
        await c.produto(sku, stock, cat)
    await c.produto("dg030.ci+a001.ci", 9, "Celular", formato="E", de=("dg030.ci", "a001.ci"))
    await c.conta("atlas", ".sp")
    await c.anuncio("atlas", "MLBA1", "dg010.ci", flex=False)  # Estoque 2: liga
    await c.anuncio("atlas", "MLBA2", "dg020.ci", flex=True)  # Estoque 0: desliga
    await c.anuncio("atlas", "MLBA3", "dg010.ci", "dg020.ci", flex=True)  # uma em 0: desliga
    await c.anuncio("atlas", "MLBA4", "dg030.ci+a001.ci", flex=False)  # kit: menor peça 1
    await c.anuncio("atlas", "MLBA5", "dg040.ci", flex=False)  # sem dg040.sp no Estoque: 0
    await c.conta("semtag", None)  # "—" na coluna Flex
    await c.anuncio("semtag", "MLBS1", "dg020.ci", flex=True)
    await c.conta("marquezini", ".cd", origem="SALTINHO - SP")
    await c.anuncio("marquezini", "MLBM1", "b025.12", flex=False)


DISPONIVEL = {
    "dg010.sp": 2, "dg010.ci": 0, "dg020.sp": 0, "dg020.ci": 9, "dg030.sp": 4, "a001.sp": 1,
    "dg040.ci": 7, "b025.12": 3,
}  # fmt: skip


async def _rodadas(n: int = 2) -> dict:
    resumo: dict = {}
    for _ in range(n):  # a 1ª lê o Flex; a 2ª relê a conta que tem o que ligar e liga
        resumo = await flex_motor.rodar_motor()
    return resumo


async def _em_uso(db) -> dict[str, str | None]:
    await db.rollback()
    q = select(StoreInfo.account_name, StoreInfoFlex.tag_em_uso).join(
        StoreInfoFlex, StoreInfoFlex.store_info_id == StoreInfo.id
    )
    return dict((await db.execute(q)).tuples().all())


async def test_ligado_pelo_estoque_no_armazem_da_conta(c, db, estoque):  # noqa: F811
    """Itens 1 a 4, 8 e 12: em Ligado, as contas .sp entram juntas e o robô liga com 1 e desliga
    com 0 pelo Estoque; a conta "—" fica de fora; a de mala, até ser liberada."""
    await _cenario(c)
    await db.commit()
    estoque.posicao, estoque.leitura = LIGADA, _leitura(DISPONIVEL)
    _sem_bling_nem_products(c)
    r = await _rodadas()
    assert r["rodou"] and r["estoque_venda"] == LIGADA
    assert await _em_uso(db) == {"atlas": ".sp", "marquezini": None}
    assert sorted(c.ml.escritas) == [
        ("desligar", "MLBA2"),
        ("desligar", "MLBA3"),
        ("ligar", "MLBA1"),
        ("ligar", "MLBA4"),
    ]
    assert estoque.lidas == 2  # uma leitura por rodada

    # Item 8: a de mala só depois de liberada (pela equipe, com o ok do dono).
    await flex_local.carregar(forcar=True)
    async with flex_motor.session_scope() as s:
        feito = await flex_tag_em_uso.liberar(
            s, c.iid["marquezini"], ".cd", confirmar=True, por=c.dono
        )
    assert feito["liberada"]
    c.ml.chamadas.clear()
    await _rodadas()
    assert c.ml.escritas == [("ligar", "MLBM1")]  # b025.12 é o produto no .cd, Saltinho
    assert "MLBS1" not in [e for _a, e in c.ml.chamadas]

    # Desligado à mão: volta pela regra (item 6).
    await db.execute(
        update(FlexAnuncioEstado)
        .where(FlexAnuncioEstado.external_id == "MLBA1")
        .values(desligado_mao_em=datetime.now(UTC), aguardando_aprovacao=True)
    )
    await db.commit()
    c.ml.estado["MLBA1"] = False
    c.ml.chamadas.clear()
    await _rodadas()
    assert c.ml.escritas == [("ligar", "MLBA1")]
    await db.rollback()
    est = await db.get(FlexAnuncioEstado, (c.iid["atlas"], "MLBA1"), populate_existing=True)
    assert (est.desligado_mao_em, est.aguardando_aprovacao) == (None, False)
    assert est.observado == "ligado"


async def test_ligado_leitura_incompleta_nao_mexe_em_nada(c, db, estoque):  # noqa: F811
    """Item 7."""
    await _cenario(c)
    await db.commit()
    estoque.posicao = LIGADA
    for leitura in (
        _leitura(DISPONIVEL, completa=False, motivo="menos produtos"),
        _leitura(DISPONIVEL, estado=OBSERVAR),  # a chave mudando no meio
    ):
        estoque.leitura = leitura
        r = await _rodadas()
        assert "nada ligado nem desligado" in r["motivo"]
        assert c.ml.chamadas == []

    async def falha():
        raise RuntimeError("ERP fora")

    c.mp.setattr(saldo_lojas_erp, "ler_saldos", falha)
    assert "falhou" in (await _rodadas(1))["motivo"] and c.ml.chamadas == []


async def test_teto_de_escritas_desligar_antes(c, db, estoque):  # noqa: F811
    await _cenario(c)
    await db.commit()
    estoque.posicao, estoque.leitura = LIGADA, _leitura(DISPONIVEL)
    c.mp.setattr(get_settings(), "flex_teto_escritas_por_rodada", 1)
    await _rodadas()
    escritas = c.ml.escritas
    assert [a for a, _e in escritas] == ["desligar", "desligar", "ligar"]
    assert sum(a == "ligar" for a, _e in escritas) == 1


async def test_desligado_sem_aprovacao_e_religa_o_desligado_a_mao(c, db, estoque):  # noqa: F811
    """Item 1 e 6: Desligado = a regra de sempre (products.stock, 3 para ligar, Bling antes), sem
    "Esperando aprovação" e sem "Desligado à mão"."""
    c.mp.setattr(get_settings(), "flex_aprovar_sozinho", False)
    await c.produto("dg010.sp", 5)
    await c.produto("dg010.ci", 1)
    await c.produto("dg020.sp", 2)
    await c.produto("dg020.ci", 1)
    await c.conta("atlas", ".sp")
    await c.anuncio("atlas", "MLB1", "dg010.ci", flex=False)
    await c.anuncio("atlas", "MLB2", "dg020.ci", flex=False)  # 2 < 3: não liga
    await db.commit()
    await flex_motor.rodar_motor()
    await db.execute(
        update(FlexAnuncioEstado).values(desligado_mao_em=datetime.now(UTC), desligado_mao_por=None)
    )
    await db.commit()
    await _rodadas()
    assert c.ml.escritas == [("ligar", "MLB1")]
    assert estoque.lidas == 0  # Desligado não lê o Estoque
    await db.rollback()
    for e in (await db.execute(select(FlexAnuncioEstado))).scalars():
        assert (e.aguardando_aprovacao, e.desligado_mao_em) == (False, None)

    # Uma pessoa desliga: a rodada seguinte religa pela regra.
    await flex_motor.desligar(c.iid["atlas"], "MLB1", por=c.dono)
    assert c.ml.estado["MLB1"] is False
    await _rodadas()
    assert c.ml.estado["MLB1"] is True


async def test_observar_age_como_desligado_e_so_registra_a_regra_nova(c, db, estoque):  # noqa: F811
    """Item 11: o robô segue a regra de sempre; o que a nova faria vai para o registro."""
    await c.produto("dg010.sp", 5)
    await c.produto("dg010.ci", 1)
    await c.conta("atlas", ".sp")
    await c.anuncio("atlas", "MLB1", "dg010.ci", flex=False)
    await db.commit()
    estoque.posicao, estoque.leitura = OBSERVAR, _leitura({"dg010.sp": 0}, estado=OBSERVAR)
    await _rodadas()
    assert c.ml.escritas == [("ligar", "MLB1")]  # products.stock 5: a regra de sempre
    assert estoque.lidas == 0
    contas = await c.calcular()
    a = contas["atlas"].anuncios[0]
    assert (a.decisao.desejado, a.decisao.saldo, a.acao) == ("desligado", 0, "desligar")
    assert estoque.lidas == 1  # o registro leu o Estoque


async def test_na_hora_pela_mesma_leitura(c, db, estoque):  # noqa: F811
    """Item 5: o gancho do minuto guarda a leitura e põe na fila só o que passou de 0 para 1 (ou
    de 1 para 0); o passe lê e escreve só os anúncios desses códigos."""
    await _cenario(c)
    await db.commit()
    estoque.posicao, estoque.leitura = LIGADA, _leitura(DISPONIVEL)
    await _rodadas()
    c.ml.chamadas.clear()

    r = await flex_motor.estoque_no_minuto(_leitura(DISPONIVEL))
    assert r == {"codigos": 8, "rodada": True}  # a 1ª leitura em Ligado: a rodada inteira
    assert [j for j, _id in estoque.jobs] == ["flex_motor_run"]
    estoque.jobs.clear()
    r = await flex_motor.estoque_no_minuto(_leitura(DISPONIVEL))
    assert r == {"codigos": 8, "mudaram": 0} and estoque.jobs == []
    novo = {**DISPONIVEL, "dg040.sp": 3, "a001.sp": 0}  # MLBA5 liga; o kit MLBA4 desliga
    r = await flex_motor.estoque_no_minuto(_leitura(novo))
    assert r["mudaram"] == 2 and [j for j, _id in estoque.jobs] == ["flex_reavaliar_run"]
    assert estoque.lidas == 2  # o gancho não lê de novo

    # O job (worker `flex_reavaliar_run`): o passe na hora, com a leitura guardada.
    r = await flex_motor.rodar_motor(ler=False, so_desligar=True, origem="evento")
    assert (r["codigos_mudaram"], r["anuncios_na_hora"]) == (2, 2)
    assert c.ml.escritas == [("desligar", "MLBA4"), ("ligar", "MLBA5")]
    assert set(c.ml.leituras) == {"MLBA4", "MLBA5"}
    assert estoque.lidas == 2
    # Nada mais na lista: o próximo passe não faz nada.
    c.ml.chamadas.clear()
    await flex_motor.rodar_motor(ler=False, so_desligar=True, origem="evento")
    assert c.ml.escritas == []


async def test_gancho_em_observar_so_guarda_e_nunca_falha(c, estoque, monkeypatch):  # noqa: F811
    leitura = _leitura({"dg010.sp": 1}, estado=OBSERVAR)
    assert await flex_motor.estoque_no_minuto(leitura) == {"codigos": 1}
    leitura = _leitura({"dg010.sp": 0}, estado=OBSERVAR)
    assert await flex_motor.estoque_no_minuto(leitura) == {"codigos": 1}
    assert estoque.jobs == []
    guardado = await flex_motor.estoque_guardado()
    assert guardado is not None and guardado.estado == OBSERVAR and guardado.de("dg010.sp") == 0
    # Incompleta ou Desligado: nada.
    assert await flex_motor.estoque_no_minuto(_leitura({}, completa=False)) == {}
    assert await flex_motor.estoque_no_minuto(_leitura({}, estado=DESLIGADA)) == {}

    async def quebra(*a, **k):
        raise RuntimeError("redis fora")

    monkeypatch.setattr(flex_motor, "estoque_guardado", quebra)
    assert await flex_motor.estoque_no_minuto(_leitura({"x.sp": 1})) == {}


def test_o_gancho_esta_na_rodada_do_minuto_depois_da_leitura_completa():
    fonte = inspect.getsource(saldo_lojas_erp.rodada)
    # 11/12: o gancho só roda com a chave das regras novas (com_regras) e leva a posição dela.
    # M-1110 (18/12): a posição que vale para o Flex (posicao_flex: a chave dele ou a das regras).
    gancho = fonte.index("flex_motor.estoque_no_minuto(leitura_flex(leitura))")
    assert fonte.index("if posicao_flex(leitura.estado) != DESLIGADO:") < gancho
    assert fonte.index("if not leitura.completa:") < gancho < fonte.index("== OBSERVAR:")


async def test_flex_tag_conta_sem_desligado_a_mao(c, db, estoque, monkeypatch):  # noqa: F811
    """Item 6 no registro: o desligado à mão entra no "ligaria" (só com a chave das regras novas
    em "ligado"; desligada, o desligado à mão continua fora, como sempre)."""
    await c.produto("dg010.sp", 5)
    await c.produto("dg010.ci", 1)
    await c.conta("atlas", ".sp")
    await c.anuncio("atlas", "MLB1", "dg010.ci", flex=False)
    await db.commit()
    await flex_motor.rodar_motor()
    await db.execute(update(FlexAnuncioEstado).values(desligado_mao_em=datetime.now(UTC)))
    await db.commit()
    assert (await c.calcular())["atlas"].ligaria == 1
    monkeypatch.setattr(get_settings(), "estoque_venda_prioridade_flex", "desligado")
    flex_config.limpar_cache()
    assert not flex_config.sem_aprovacao()
    assert (await c.calcular())["atlas"].ligaria == 0
