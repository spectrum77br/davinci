"""M-1114 (18/12/2026): a Logística › Flex perde a sub-aba "Anúncios Flex" — o Flex do anúncio
mora em Estoque › Anúncios (o botão Flex da M-1113).

- Saem POST /api/flex/anuncios/{conta}/{anúncio}/aprovar e /desligar, com o que só elas usavam
  (flex_motor.aprovar, aplicar_aprovado, desligar e o job flex_aprovado_run): respondem 404.
- A emergência (POST /api/flex/emergencia) passa a ser só do administrador e desliga TODAS as tags
  com a marca do botão Flex: a rodada seguinte não religa nada. Quem não é administrador leva 403.
Nenhuma chamada externa: os clientes falsos de tests/test_flex_motor.
"""

# ruff: noqa: F811
from __future__ import annotations

import pytest
from sqlalchemy import delete, func, select

from app import worker
from app.models import FlexEmergencia, FlexTagDesligada, UserRole
from app.services import flex_motor, gerente_rotas
from tests.test_estoque_venda_flex_m707 import (  # noqa: F401 — fixtures
    LIGADA,
    _leitura,
    _rodadas,
    _sem_bling_nem_products,
    estoque,
)
from tests.test_flex_botao_tags_m1112 import (  # noqa: F401 — fixtures e o cenário
    CD,
    Relogio,
    _admin,
    _cenario,
    _chaves,
    _tag_flex,
    _trabalhos,
)
from tests.test_flex_tag_conta_m365 import c  # noqa: F401 — a fixture

pytestmark = pytest.mark.flex_pelo_estoque

EDITA = {"logistica": {"view": True, "edit": True}}


def test_o_que_saiu_nao_existe_mais():
    for nome in ("aprovar", "aplicar_aprovado", "desligar"):
        assert not hasattr(flex_motor, nome), nome
    assert not hasattr(worker, "flex_aprovado_run")
    registrados = {getattr(f, "name", None) for f in worker.WorkerSettings.functions}
    assert "flex_aprovado_run" not in registrados
    assert "flex_emergencia_run" in registrados
    rotas = gerente_rotas.CUIDADOS
    assert not [k for k in rotas if k.endswith("/aprovar") and "/api/flex/" in k]
    assert not [k for k in rotas if k.endswith("/desligar") and "/api/flex/" in k]
    tipo, aviso = rotas["POST /api/flex/emergencia"]
    assert tipo == "loja" and aviso.startswith("Só administrador.")
    assert "Estoque › Anúncios › Flex" in aviso


async def test_rotas_tiradas_respondem_404(c, db, client, make_user, auth_as, estoque):
    await _cenario(c)
    await db.commit()
    await _admin(db, make_user, auth_as)
    for acao in ("aprovar", "desligar"):
        r = await client.post(f"/api/flex/anuncios/{c.iid['atlas']}/MLBatlas1/{acao}")
        assert r.status_code == 404, (acao, r.text)
    # A lista do Flex por anúncio continua (o Gerentão e a Ouvidoria leem).
    assert (await client.get("/api/flex/anuncios")).status_code == 200
    assert c.ml.escritas == [] and estoque.jobs == []


async def test_emergencia_de_administrador_desliga_as_tags_e_a_rodada_nao_religa(
    c, db, client, make_user, auth_as, estoque, monkeypatch
):
    relogio = Relogio(monkeypatch)
    await _cenario(c)
    await db.commit()
    estoque.posicao, estoque.leitura = LIGADA, _leitura({"dg010.sp": 2, "b025.cd": 5})
    _sem_bling_nem_products(c)
    await _rodadas()
    # .sp ligou pelo saldo; a .cd está ligada na loja (esperando liberação).
    assert {e for _a, e in c.ml.escritas} == {"MLBatlas1", "MLBfiore1"}
    assert c.shopee.canais["9001"][0]["enabled"] is True

    admin = await _admin(db, make_user, auth_as)
    admin_id = admin.id
    c.ml.chamadas.clear()
    r = await client.post("/api/flex/emergencia")
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert (corpo["status"], corpo["ja_em_andamento"]) == ("na_fila", False)
    (job,) = await _trabalhos(db)
    assert (job.id, job.tag_id, job.acao) == (corpo["id"], None, "desligar")
    assert ("flex_emergencia_run", f"flex_emergencia:{job.id}") in estoque.jobs
    # As contas das duas tags (a .cd também, esperando liberação).
    todas = {"atlas", "fiore", "loja0", *CD}
    assert set(job.escopo) == {str(c.iid[n]) for n in todas}
    # As duas tags ficam desligadas, com quem apertou, como no botão Flex.
    desligadas = (await db.execute(select(FlexTagDesligada))).scalars().all()
    assert {d.tag_id for d in desligadas} == {c.tags[".sp"], c.tags[".cd"]}
    assert {d.desligada_por for d in desligadas} == {admin_id}
    trilha = await _tag_flex(db)
    assert len(trilha) == 2 and all("joana desligou o Flex da tag" in t for t in trilha)

    await worker.flex_emergencia_run({}, corpo["id"])
    ligados_antes = {"MLBatlas1", "MLBfiore1", *(f"MLB{n}1" for n in CD)}
    assert {e for a, e in c.ml.escritas if a == "desligar"} == ligados_antes
    assert not any(c.ml.estado[e] for e in ligados_antes)
    assert c.shopee.canais["9001"][0]["enabled"] is False
    (job,) = await _trabalhos(db)
    assert job.status == "concluida" and job.resumo["restantes"] == 0

    # A rodada seguinte (e a de 1 hora depois) não religa nada: as tags estão desligadas.
    c.ml.chamadas.clear()
    await _rodadas()
    relogio.passa(minutes=61)
    await _rodadas()
    assert not [e for a, e in c.ml.escritas if a == "ligar"]
    assert c.shopee.canais["9001"][0]["enabled"] is False

    # A janela Flex de Estoque › Anúncios mostra as duas desligadas por quem apertou.
    await db.refresh(admin)  # o rollback de _trabalhos expirou o usuário
    tags = (await client.get("/api/flex/tags")).json()["tags"]
    assert [(t["tag"], t["ligado"], t["desligada_por"]) for t in tags] == [
        (".cd", False, "joana"),
        (".sp", False, "joana"),
    ]
    ultima = (await client.get("/api/flex/emergencia/ultima")).json()
    assert (ultima["id"], ultima["status"]) == (job.id, "concluida")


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
async def test_quem_nao_e_administrador_leva_403(c, db, client, make_user, auth_as, estoque,
                                                 nome, email):  # fmt: skip
    await _cenario(c)
    await db.commit()
    u = await make_user(role=UserRole.USER, email=email, permissions=EDITA)
    u.name = nome
    await db.commit()
    await db.refresh(u)
    auth_as(u)
    r = await client.post("/api/flex/emergencia")
    assert (r.status_code, r.json()["detail"]["code"]) == (403, "so_admin")
    assert await _trabalhos(db) == [] and await _tag_flex(db) == []
    assert (await db.execute(select(func.count()).select_from(FlexTagDesligada))).scalar() == 0
    assert estoque.jobs == []


async def test_emergencia_rodando_so_desliga_as_tags_de_novo(
    c, db, client, make_user, auth_as, estoque
):
    """Um 2º clique com a emergência ainda na fila não cria outra: devolve a mesma e só põe de
    novo a marca nas tags (a tag sem a marca — por exemplo a que entrou no cadastro depois — fica
    desligada). Revisão de 18/12/2026: ligar uma tag com a emergência rodando leva 409."""
    await _cenario(c)
    await db.commit()
    admin = await _admin(db, make_user, auth_as)
    r1 = (await client.post("/api/flex/emergencia")).json()
    await db.refresh(admin)
    r = await client.put(f"/api/flex/tags/{c.tags['.sp']}", json={"ligado": True})
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "desligando"), r.text
    assert "espere o desligamento terminar" in r.json()["detail"]["detalhe"]
    await db.rollback()
    assert await db.get(FlexTagDesligada, c.tags[".sp"], populate_existing=True) is not None
    # A marca some por fora (a tag nova no cadastro): o 2º clique põe de novo.
    await db.execute(delete(FlexTagDesligada).where(FlexTagDesligada.tag_id == c.tags[".sp"]))
    await db.commit()

    await db.refresh(admin)
    r2 = (await client.post("/api/flex/emergencia")).json()
    assert (r2["id"], r2["ja_em_andamento"]) == (r1["id"], True)
    await db.rollback()
    assert await db.get(FlexTagDesligada, c.tags[".sp"], populate_existing=True) is not None
    emergencias = [t for t in await _trabalhos(db) if t.tag_id is None]
    assert [e.id for e in emergencias] == [r1["id"]]
    assert [nome for nome, _ in estoque.jobs].count("flex_emergencia_run") == 1  # só a emergência
    assert isinstance(emergencias[0], FlexEmergencia)
