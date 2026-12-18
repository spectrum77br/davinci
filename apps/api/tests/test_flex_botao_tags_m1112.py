"""M-1112 (18/12/2026): o servidor do botão Flex de Estoque › Anúncios — ligar e desligar o Flex
por tag de armazém (.sp, .cd), só administrador.

- GET /api/flex/tags (quem vê o Flex): uma linha por tag da coluna Flex de Cadastros › Contas, A–Z,
  com as contas por plataforma, o que está na loja e se o robô controla cada conta pelo saldo.
- PUT /api/flex/tags/{tag_id}: só administrador (role ADMIN); cairo, israel, marrocos, londres e
  churchill levam 403. Desligar a .cd alcança as 4 contas (mesmo esperando liberação), começa na
  hora pelo job da emergência e nada volta a ligar com a tag desligada (o que alguém ligar na conta
  é desligado de novo); ligar de novo volta os mesmos anúncios.
- Cada troca vira "tag_flex" no flex_log; conta que troca de tag segue a tag nova na hora.
Nenhuma chamada externa: os clientes falsos de tests/test_flex_motor.
"""

# ruff: noqa: F811
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, update

from app.config import get_settings
from app.historico import sql as hsql
from app.models import (
    FlexAnuncioEstado,
    FlexEmergencia,
    FlexLog,
    FlexTagDesligada,
    FlexTagDesligou,
    StoreInfo,
    StoreInfoFlex,
    UserRole,
)
from app.services import flex_config, flex_motor, flex_tags, gerente_rotas
from app.services.flex_motor import Anuncio, Decisao
from tests.test_estoque_venda_flex_m707 import (  # noqa: F401 — fixtures
    LIGADA,
    _leitura,
    _rodadas,
    _sem_bling_nem_products,
    estoque,
)
from tests.test_flex_tag_conta_m365 import c  # noqa: F401 — a fixture

pytestmark = pytest.mark.flex_pelo_estoque

CD = ("forpaper", "kfa", "marquezini", "poofy")


@pytest.fixture(autouse=True)
def _chaves(monkeypatch):
    monkeypatch.setattr(get_settings(), "estoque_venda_prioridade_flex", "desligado")
    monkeypatch.setattr(get_settings(), "flex_pelo_estoque", True)
    flex_config.limpar_cache()


class Relogio:
    def __init__(self, mp):
        self.t = datetime.now(UTC)
        mp.setattr(flex_motor, "_agora", lambda: self.t)

    def passa(self, **kw) -> None:
        self.t += timedelta(**kw)


# ---- Puras ---------------------------------------------------------------------------------


def test_tag_desligada_quer_desligado_com_o_motivo_e_o_saldo_fica():
    a, b = uuid.uuid4(), uuid.uuid4()
    anuncios = [Anuncio(a, "1", "ml"), Anuncio(b, "2", "ml")]
    decisoes = {x.chave: Decisao("ligado", "saldo Flex 2", saldo=2) for x in anuncios}
    motivo = flex_tags.motivo_desligada("Ana", datetime(2026, 12, 18, 23, 30, tzinfo=UTC))
    assert motivo == "Desligado no botão Flex por Ana em 18/12"  # 20:30 em São Paulo
    out = flex_motor.com_tags_desligadas(decisoes, anuncios, {a: (uuid.uuid4(), motivo)})
    assert out[(a, "1")] == Decisao("desligado", motivo, saldo=2)
    assert out[(b, "2")] == decisoes[(b, "2")]
    assert flex_motor.com_tags_desligadas(decisoes, anuncios, {}) == decisoes


def test_conta_da_tag_desligada_e_relida_de_hora_em_hora():
    agora = datetime(2026, 12, 18, 10, tzinfo=UTC)
    classe = flex_motor._classe_varredura
    velho, novo = agora - timedelta(minutes=61), agora - timedelta(minutes=30)
    assert classe("desligado", velho, False, agora) == 3
    assert classe("desligado", velho, False, agora, vigiar=True) == 1
    assert classe("desligado", novo, False, agora, vigiar=True) == 3
    assert classe("ligado", novo, False, agora, vigiar=True) == 0  # alguém ligou: desliga já


def test_gerente_historico_e_textos():
    tipo, aviso = gerente_rotas.CUIDADOS["PUT /api/flex/tags/{tag_id}"]
    assert tipo == "loja" and "administrador ligar de novo" in aviso
    assert "flex_tag_desligada" in hsql.a_cobrir(["flex_tag_desligada", "flex_tag_desligou"])
    assert "flex_tag_desligou" not in hsql.a_cobrir(["flex_tag_desligou"])


# ---- No banco ------------------------------------------------------------------------------


async def _cenario(c) -> None:
    """atlas e fiore (ML) e loja0 (Shopee) em .sp; as 4 de mala do ML em .cd (Saltinho), com
    Flex ligado na loja — como no ar, esperando liberação."""
    for sku, n in (("dg010.sp", 0), ("dg010.ci", 9), ("b025.12", 9)):
        await c.produto(sku, n, "Mala" if sku[0] == "b" else "Celular")
    for nome in ("atlas", "fiore"):
        await c.conta(nome, ".sp")
        await c.anuncio(nome, f"MLB{nome}1", "dg010.ci", flex=False)
    await c.conta("loja0", ".sp", "shopee")
    await c.anuncio("loja0", "9001", "dg010.ci", flex=False)
    for nome in CD:
        await c.conta(nome, ".cd", origem="SALTINHO - SP")
        await c.anuncio(nome, f"MLB{nome}1", "b025.12", flex=True)
        await c.anuncio(nome, f"MLB{nome}2", "b025.12", flex=False)


async def _admin(db, make_user, auth_as, nome="joana", role=UserRole.ADMIN, email=None):
    u = await make_user(role=role, email=email)
    u.name = nome
    await db.commit()
    await db.refresh(u)
    auth_as(u)
    return u


async def _trabalhos(db) -> list[FlexEmergencia]:
    await db.rollback()
    q = select(FlexEmergencia).order_by(FlexEmergencia.id)
    return list((await db.execute(q.execution_options(populate_existing=True))).scalars())


async def _tag_flex(db) -> list[str]:
    await db.rollback()
    q = select(FlexLog.motivo).where(FlexLog.acao == "tag_flex").order_by(FlexLog.id)
    return list((await db.execute(q)).scalars())


async def test_administrador_desliga_a_cd_e_liga_de_novo(c, db, client, make_user, auth_as,
                                                          estoque, monkeypatch):  # fmt: skip
    relogio = Relogio(monkeypatch)
    await _cenario(c)
    await db.commit()
    estoque.posicao, estoque.leitura = LIGADA, _leitura({"dg010.sp": 2, "b025.cd": 5})
    _sem_bling_nem_products(c)
    await _rodadas()
    # .sp liga pelo saldo; .cd espera liberação: nenhuma escrita.
    assert {e for _a, e in c.ml.escritas} == {"MLBatlas1", "MLBfiore1"}
    assert c.shopee.canais["9001"][0]["enabled"] is True

    admin = await _admin(db, make_user, auth_as)
    r = await client.get("/api/flex/tags")
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["pode_mudar"] is True
    assert [t["tag"] for t in corpo["tags"]] == [".cd", ".sp"]
    cd, sp = corpo["tags"]
    assert cd["contas_por_plataforma"] == [{"plataforma": "Mercado Livre", "contas": list(CD)}]
    assert sp["contas_por_plataforma"] == [
        {"plataforma": "Mercado Livre", "contas": ["atlas", "fiore"]},
        {"plataforma": "Shopee", "contas": ["loja0"]},
    ]
    assert {x["porque"] for x in cd["contas"]} == {flex_tags.ESPERA_LIBERACAO}
    assert all(x["controla"] for x in sp["contas"])
    assert (sp["ligados"], sp["desligados_com_saldo"], sp["nao_autorizados"]) == (3, 0, 0)
    assert sp["nao_autorizados_plataformas"] == []
    assert cd["ligado"] and cd["andamento"] is None

    # Desliga a .cd: as 4 contas, na hora, pelo job da emergência.
    c.ml.chamadas.clear()
    await db.refresh(admin)  # o rollback acima expirou o usuário
    r = await client.put(f"/api/flex/tags/{c.tags['.cd']}", json={"ligado": False})
    assert r.status_code == 200, r.text
    cd = r.json()["tags"][0]
    assert cd["ligado"] is False and cd["desligada_por"] == "joana"
    assert cd["andamento"]["acao"] == "desligar"
    (job,) = await _trabalhos(db)
    assert (job.tag_id, job.acao, job.status) == (c.tags[".cd"], "desligar", "na_fila")
    assert ("flex_emergencia_run", f"flex_emergencia:{job.id}") in estoque.jobs
    assert sorted(job.escopo) == sorted(str(c.iid[n]) for n in CD)
    # O trabalho da tag mora na tabela da emergência, mas não é a emergência.
    await db.refresh(admin)
    r = await client.get("/api/flex/emergencia/ultima")
    assert (r.status_code, r.json()) == (200, None)
    resumo = await flex_motor.executar_emergencia(job.id)
    assert sorted(c.ml.escritas) == sorted(("desligar", f"MLB{n}1") for n in CD)
    assert resumo["desligados"] == 4 and resumo["restantes"] == 0
    assert all(not c.ml.estado[f"MLB{n}1"] for n in CD)
    await db.rollback()
    guardados = (await db.execute(select(FlexTagDesligou.external_id))).scalars().all()
    assert sorted(guardados) == sorted(f"MLB{n}1" for n in CD)
    est = await db.get(FlexAnuncioEstado, (c.iid["kfa"], "MLBkfa1"), populate_existing=True)
    assert est.motivo.startswith("Desligado no botão Flex por joana em ")
    assert len(await _tag_flex(db)) == 1

    # Desligada: alguém liga na conta .cd — a varredura desliga de novo; nada é religado.
    c.ml.estado["MLBkfa1"] = True
    c.ml.chamadas.clear()
    relogio.passa(minutes=61)
    await _rodadas()
    assert c.ml.escritas == [("desligar", "MLBkfa1")]

    # Liga de novo: volta exatamente os que o botão desligou (o MLB…2 já estava desligado).
    c.ml.chamadas.clear()
    await db.refresh(admin)  # o rollback acima expirou o usuário
    r = await client.put(f"/api/flex/tags/{c.tags['.cd']}", json={"ligado": True})
    assert r.status_code == 200, r.text
    assert r.json()["tags"][0]["ligado"] is True
    liga = (await _trabalhos(db))[-1]
    assert (liga.tag_id, liga.acao) == (c.tags[".cd"], "ligar")
    assert ("flex_emergencia_run", f"flex_emergencia:{liga.id}") in estoque.jobs
    assert any(nome == "flex_motor_run" for nome, _ in estoque.jobs)
    resumo = await flex_motor.executar_emergencia(liga.id)
    assert sorted(c.ml.escritas) == sorted(("ligar", f"MLB{n}1") for n in CD)
    assert resumo["ligados"] == 4
    assert all(c.ml.estado[f"MLB{n}1"] for n in CD)
    assert not any(c.ml.estado[f"MLB{n}2"] for n in CD)
    await db.rollback()
    assert (await db.execute(select(func.count()).select_from(FlexTagDesligou))).scalar() == 0
    assert await db.get(FlexTagDesligada, c.tags[".cd"]) is None
    assert len(await _tag_flex(db)) == 3  # desligou, ligou e o resumo do job de ligar


async def test_sp_desligada_nao_liga_nada_e_volta_pela_regra(c, db, client, make_user, auth_as,
                                                              estoque, monkeypatch):  # fmt: skip
    relogio = Relogio(monkeypatch)
    await _cenario(c)
    await db.commit()
    estoque.posicao, estoque.leitura = LIGADA, _leitura({"dg010.sp": 2})
    _sem_bling_nem_products(c)
    admin = await _admin(db, make_user, auth_as)
    r = await client.put(f"/api/flex/tags/{c.tags['.sp']}", json={"ligado": False})
    assert r.status_code == 200, r.text
    (job,) = await _trabalhos(db)
    await flex_motor.executar_emergencia(job.id)
    # Com saldo 2, a regra queria ligar: com a tag desligada, nada liga.
    await _rodadas()
    assert not [e for a, e in c.ml.escritas if a == "ligar"]
    assert c.shopee.canais["9001"][0]["enabled"] is False
    await db.rollback()
    est = await db.get(FlexAnuncioEstado, (c.iid["atlas"], "MLBatlas1"), populate_existing=True)
    assert (est.desejado, est.motivo.startswith("Desligado no botão Flex")) == ("desligado", True)
    # O Mercado Livre recusou ligar um anúncio da fiore ("Não autorizado"): a janela diz quem.
    await db.execute(
        update(FlexAnuncioEstado)
        .where(FlexAnuncioEstado.external_id == "MLBfiore1")
        .values(nao_autorizado_em=relogio.t)
    )
    await db.commit()
    await db.refresh(admin)  # o rollback acima expirou o usuário
    r = await client.get("/api/flex/tags")
    sp = r.json()["tags"][1]
    assert sp["ligado"] is False
    # O não autorizado sai dos "desligados com saldo" (a linha vermelha é dele).
    assert (sp["desligados_com_saldo"], sp["nao_autorizados"]) == (2, 1)
    assert sp["nao_autorizados_plataformas"] == ["Mercado Livre"]
    await db.execute(
        update(FlexAnuncioEstado)
        .where(FlexAnuncioEstado.external_id == "MLBfiore1")
        .values(nao_autorizado_em=None)
    )
    await db.commit()

    # Alguém liga na conta: desliga de novo na varredura.
    c.ml.estado["MLBatlas1"] = True
    c.ml.chamadas.clear()
    relogio.passa(minutes=61)
    await _rodadas()
    assert ("desligar", "MLBatlas1") in c.ml.escritas and not c.ml.estado["MLBatlas1"]

    # Liga a tag: tudo volta pela regra do saldo, sem aprovação.
    await db.refresh(admin)  # o rollback acima expirou o usuário
    r = await client.put(f"/api/flex/tags/{c.tags['.sp']}", json={"ligado": True})
    assert r.status_code == 200, r.text
    liga = (await _trabalhos(db))[-1]
    resumo = await flex_motor.executar_emergencia(liga.id)
    assert resumo["alvos"] == 0  # a .sp o robô controla: nada guardado para ligar à mão
    c.ml.chamadas.clear()
    relogio.passa(minutes=61)
    await _rodadas()
    assert c.ml.estado["MLBatlas1"] and c.ml.estado["MLBfiore1"]
    assert c.shopee.canais["9001"][0]["enabled"] is True


@pytest.mark.parametrize(
    ("nome", "email"),
    [
        ("cairo sa", "sa.geral@tutamail.com"),
        ("israel", None),
        ("marrocos", None),
        ("londres", None),
        ("churchill", None),
    ],
)
async def test_so_administrador_liga_ou_desliga(c, db, client, make_user, auth_as, estoque,
                                                nome, email):  # fmt: skip
    await _cenario(c)
    await db.commit()
    await _admin(db, make_user, auth_as, nome, role=UserRole.USER, email=email)
    r = await client.get("/api/flex/tags")
    assert r.status_code == 200 and r.json()["pode_mudar"] is False
    for ligado in (False, True):
        r = await client.put(f"/api/flex/tags/{c.tags['.cd']}", json={"ligado": ligado})
        assert (r.status_code, r.json()["detail"]["code"]) == (403, "so_admin")
    assert await _trabalhos(db) == [] and await _tag_flex(db) == []
    assert estoque.jobs == []


async def test_quem_nao_ve_o_flex_nem_sabe_da_rota(c, db, client, make_user, auth_as):
    await _cenario(c)
    await _admin(db, make_user, auth_as, "thorfinn", role=UserRole.USER)
    assert (await client.get("/api/flex/tags")).status_code == 404
    r = await client.put(f"/api/flex/tags/{c.tags['.cd']}", json={"ligado": False})
    assert r.status_code == 404


async def test_conta_que_troca_de_tag_segue_a_tag_nova(c, db, client, make_user, auth_as,
                                                       estoque):  # fmt: skip
    await _cenario(c)
    await db.commit()
    await _admin(db, make_user, auth_as)
    r = await client.put(f"/api/flex/tags/{c.tags['.cd']}", json={"ligado": False})
    assert r.status_code == 200, r.text
    async with flex_motor.session_scope() as s:
        antes = await flex_tags.integracoes_desligadas(s)
    assert set(antes) == {c.iid[n] for n in CD}
    loja = select(StoreInfo.id).where(StoreInfo.account_name == "atlas").scalar_subquery()
    await db.execute(
        update(StoreInfoFlex)
        .where(StoreInfoFlex.store_info_id == loja)
        .values(flex_tag_id=c.tags[".cd"])
    )
    await db.commit()
    async with flex_motor.session_scope() as s:
        depois = await flex_tags.integracoes_desligadas(s)
    assert set(depois) == {c.iid[n] for n in (*CD, "atlas")}


async def test_tag_sem_conta_ou_que_nao_existe(c, db, client, make_user, auth_as, estoque):
    await _cenario(c)
    await db.commit()
    await _admin(db, make_user, auth_as)
    r = await client.put(f"/api/flex/tags/{c.tags['.pi']}", json={"ligado": False})
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "tag_sem_conta")
    r = await client.put(f"/api/flex/tags/{uuid.uuid4()}", json={"ligado": False})
    assert (r.status_code, r.json()["detail"]["code"]) == (404, "tag_nao_encontrada")
    r = await client.put(f"/api/flex/tags/{c.tags['.cd']}", json={"ligado": False, "x": 1})
    assert r.status_code == 422
