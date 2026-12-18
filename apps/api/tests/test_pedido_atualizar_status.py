"""M-1095 (18/12/2026): o Atualizar da Pedidos consulta as plataformas, por pedido
(`POST /api/pedidos-venda/{numero}/atualizar-status`, o botão do painel "Envio do pedido") e em
lote (`POST /api/pedidos-venda/atualizar-status`, o Atualizar da barra, com o serviço novo da fila
marketplace e o `GET /api/pedidos-venda/atualizar-status/{job_id}` do andamento).

Nada sai daqui: as plataformas, o Bling, o redis e a fila são de mentira (cada teste troca o
`enrich_row`/`enrich_recent` das plataformas, o `sync_status_bling_row` e o pool do arq).
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from types import SimpleNamespace

import pytest
from arq.jobs import JobStatus
from sqlalchemy import select

from app import worker
from app.models import BlingOrder, Logistica, StoreInfo, User, UserRole, UserStatus
from app.routers import pedido_logistica
from app.services import (
    erp_acesso,
    gerente_rotas,
    logistica_amazon,
    logistica_amazon_bling,
    logistica_bling,
    logistica_chamados_robo,
    logistica_meli,
    logistica_shopee,
    logistica_temu,
    logistica_tiktok,
    pedido_atualizar_status,
)
from app.worker_pool import ARQ_MARKETPLACE_QUEUE

ROTA = "/api/pedidos-venda"
# O meli_status antes e depois da consulta de cada plataforma (a chave da coluna Status muda).
ANTES = {
    "Mercado Livre": {"order_status": "paid", "ship_status": "ready_to_ship"},
    "Shopee": {"order_status": "READY_TO_SHIP"},
    "TikTok": {"order_status": "AWAITING_SHIPMENT"},
    "Amazon": {"order_status": "Unshipped"},
    "Temu": {"order_status": "PENDING"},
}
DEPOIS = {
    "Mercado Livre": {"order_status": "paid", "ship_status": "shipped"},
    "Shopee": {"order_status": "SHIPPED"},
    "TikTok": {"order_status": "IN_TRANSIT"},
    "Amazon": {"order_status": "Shipped"},
    "Temu": {"order_status": "SHIPPED"},
}
MODULOS = {
    "Mercado Livre": (logistica_meli, logistica_meli.MeliEnrichError, "logistica_meli_erro"),
    "Shopee": (logistica_shopee, logistica_shopee.ShopeeEnrichError, "logistica_shopee_erro"),
    "TikTok": (logistica_tiktok, logistica_tiktok.TikTokEnrichError, "logistica_tiktok_erro"),
    "Amazon": (logistica_amazon, logistica_amazon.AmazonEnrichError, "logistica_amazon_erro"),
    "Temu": (logistica_temu, logistica_temu.TemuEnrichError, "logistica_temu_erro"),
}


async def _pessoa(db, *, role=UserRole.USER, permissions=None, sales_teams=None) -> User:
    email = f"u-{uuid.uuid4().hex[:8]}@davinci-test.com"
    u = User(
        open_id=f"email:{email}",
        email=email,
        name=f"Pessoa {email[2:10]}",
        role=role,
        status=UserStatus.ACTIVE,
        permissions=permissions or {},
        sales_teams=sales_teams or [],
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


@pytest.fixture
async def harry(db, auth_as, monkeypatch):
    """Administrador liberado no ERP: o Pedidos inteiro (sem a Logística "editar")."""
    u = await _pessoa(db, role=UserRole.ADMIN)
    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({u.email}))
    auth_as(u)
    pedido_logistica.esquecer_urgentes()
    return u


async def _caso(db, numero: str, plataforma: str = "Mercado Livre", **kw) -> Logistica:
    base = {
        "data": date(2026, 12, 17),
        "pedido_bling": numero,
        "pedido_marketplace": f"MKT-{numero}",
        "plataforma": plataforma,
        "conta": "marquezini",
        "meli_status": ANTES.get(plataforma, {}),
        "status_bling": "Em aberto",
    }
    base.update(kw)
    row = Logistica(**base)
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return row


class _Pool:
    """O pool do arq da fila marketplace, de mentira: a trava (`exists`) e o enfileirar."""

    def __init__(self, *, ocupada: bool = False):
        self.ocupada = ocupada
        self.perguntas: list[str] = []
        self.jobs: list[tuple[str, tuple, dict]] = []

    async def exists(self, chave):
        self.perguntas.append(chave)
        return 1 if self.ocupada else 0

    async def enqueue_job(self, nome, *args, **kw):
        self.jobs.append((nome, args, kw))
        return SimpleNamespace(job_id=f"job-{len(self.jobs)}")


def _pool(monkeypatch, **kw) -> _Pool:
    pool = _Pool(**kw)

    async def _get():
        return pool

    monkeypatch.setattr(pedido_logistica, "get_arq_marketplace_pool", _get)
    return pool


def _plataformas_de_mentira(monkeypatch, *, erro: Exception | None = None):
    """O enrich_row de cada plataforma: grava o meli_status "depois" (ou levanta `erro`) e anota
    quem foi chamado; e o sync da situação, que anota e passa a situação a "Em andamento"."""
    chamadas: list[tuple[str, dict]] = []
    for nome, (modulo, _erro, _codigo) in MODULOS.items():

        async def _enrich(session, row, *, _nome=nome, **kw):
            chamadas.append((_nome, kw))
            if erro is not None:
                raise erro
            row.meli_status = DEPOIS[_nome]
            return True

        monkeypatch.setattr(modulo, "enrich_row", _enrich)

    async def _sync(session, row):
        chamadas.append(("sync", {"id": row.id}))
        row.status_bling = "Em andamento"
        return "Em andamento"

    monkeypatch.setattr(logistica_bling, "sync_status_bling_row", _sync)
    return chamadas


# ── Quem pode ────────────────────────────────────────────────────────────────────────────────


async def test_quem_so_consulta_ou_nao_e_liberado_recebe_403_e_nada_e_consultado(
    client, db, auth_as, monkeypatch
):
    chamadas = _plataformas_de_mentira(monkeypatch)
    pool = _pool(monkeypatch)
    await _caso(db, "311214")
    consulta = {"erp_pedidos": {"view": True}, "controle_estoque_pedidos_todas_tags": True}
    edita = {**consulta, "logistica": {"view": True, "edit": True}}
    pessoas = [
        await _pessoa(db, permissions=consulta),
        await _pessoa(db, permissions=edita),
        await _pessoa(db, role=UserRole.ADMIN),  # administrador fora da lista do ERP
    ]
    assert erp_acesso.ve_pedidos(pessoas[0]) is True  # é mesmo quem só consulta
    for pessoa in pessoas:
        auth_as(pessoa)
        for r in (
            await client.post(f"{ROTA}/311214/atualizar-status"),
            await client.post(f"{ROTA}/atualizar-status", json={"numeros": ["311214"]}),
            await client.get(f"{ROTA}/atualizar-status/job-1"),
        ):
            assert r.status_code == 403, r.text
            assert r.json()["detail"] == {"code": "erp_sem_acesso"}
    assert chamadas == [] and pool.jobs == []


async def test_numero_com_letra_e_422_e_sem_caso_e_404(client, db, harry, monkeypatch):
    chamadas = _plataformas_de_mentira(monkeypatch)
    assert (await client.post(f"{ROTA}/31a214/atualizar-status")).status_code == 422
    r = await client.post(f"{ROTA}/311214/atualizar-status")
    assert r.status_code == 404 and r.json()["detail"] == {"code": "logistica_not_found"}
    assert chamadas == []


@pytest.fixture
async def equipes(db):
    """Uma loja da equipe 101 (Shopee vortan, pelo nome) e uma da 102 (ML atv, pelo pedido)."""
    dono = await _pessoa(db, role=UserRole.ADMIN)
    db.add_all(
        [
            StoreInfo(
                user_id=dono.id,
                platform="shopee",
                account_name="vortan",
                bling_store_id="b-lon",
                sales_team=101,
            ),
            StoreInfo(
                user_id=dono.id,
                platform="ml",
                account_name="atv",
                bling_store_id="b-isr",
                sales_team=102,
            ),
            BlingOrder(numero="910102", numeroloja="MKT-910102", loja="b-isr"),
        ]
    )
    await db.commit()
    return {
        "lon": await _caso(db, "910101", "Shopee", conta="vortan"),
        "isr": await _caso(db, "910102", "Mercado Livre", conta="atv"),
    }


async def _da_equipe(db, auth_as, monkeypatch, equipe: int) -> User:
    """Se a régua do Pedidos inteiro abrir a quem não é administrador, a cerca da equipe vale."""
    monkeypatch.setattr(erp_acesso, "liberado", lambda user: True)
    u = await _pessoa(db, sales_teams=[equipe])
    auth_as(u)
    return u


async def test_de_outra_equipe_e_404_e_a_da_propria_passa(
    client, db, auth_as, monkeypatch, equipes
):
    chamadas = _plataformas_de_mentira(monkeypatch)
    await _da_equipe(db, auth_as, monkeypatch, 101)
    r = await client.post(f"{ROTA}/910102/atualizar-status")
    assert r.status_code == 404 and r.json()["detail"] == {"code": "logistica_not_found"}
    assert chamadas == []
    # Sem a Logística "editar": a própria equipe atualiza.
    r = await client.post(f"{ROTA}/910101/atualizar-status")
    assert r.status_code == 200, r.text
    assert [c[0] for c in chamadas] == ["Shopee", "sync"]


# ── Um pedido ────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("plataforma", list(MODULOS))
async def test_cada_plataforma_chama_o_seu_enrich_row_e_o_sync(
    client, db, harry, monkeypatch, plataforma
):
    chamadas = _plataformas_de_mentira(monkeypatch)
    caso = await _caso(db, "311214", plataforma)
    r = await client.post(f"{ROTA}/311214/atualizar-status")
    assert r.status_code == 200, r.text
    d = r.json()
    extra = {"reler_devolucao": True} if plataforma == "TikTok" else {}
    assert chamadas == [(plataforma, extra), ("sync", {"id": caso.id})]
    assert d["numero"] == "311214"
    assert d["antes"] and d["caso"]["status"] and d["antes"] != d["caso"]["status"]
    assert d["caso"]["plataforma"] == plataforma and d["caso"]["situacao"] == "Em andamento"
    # Gravado: o GET do painel lê o mesmo.
    g = (await client.get(f"{ROTA}/311214/logistica")).json()["caso"]
    assert g["status"] == d["caso"]["status"]
    linha = (
        await db.execute(select(Logistica.meli_status).where(Logistica.id == caso.id))
    ).scalar_one()
    assert linha == DEPOIS[plataforma]


async def test_status_que_nao_mudou_volta_igual_no_antes(client, db, harry, monkeypatch):
    async def _igual(session, row, **kw):
        return False

    monkeypatch.setattr(logistica_shopee, "enrich_row", _igual)
    _sync = []

    async def _sync_falha(session, row):
        _sync.append(row.id)
        raise RuntimeError("Bling fora")

    monkeypatch.setattr(logistica_bling, "sync_status_bling_row", _sync_falha)
    await _caso(db, "311299", "Shopee")
    r = await client.post(f"{ROTA}/311299/atualizar-status")
    assert r.status_code == 200, r.text  # a situação que não deu para ler não derruba a consulta
    d = r.json()
    assert d["antes"] == d["caso"]["status"] and d["caso"]["situacao"] == "Em aberto"
    assert len(_sync) == 1


async def test_outra_plataforma_e_422(client, db, harry, monkeypatch):
    chamadas = _plataformas_de_mentira(monkeypatch)
    await _caso(db, "311214", "Magalu")
    r = await client.post(f"{ROTA}/311214/atualizar-status")
    assert r.status_code == 422 and r.json()["detail"] == {"code": "plataforma_sem_atualizar"}
    assert chamadas == []


@pytest.mark.parametrize("plataforma", list(MODULOS))
async def test_erro_da_plataforma_e_422_com_o_codigo_e_fora_do_ar_e_502(
    client, db, harry, monkeypatch, plataforma
):
    modulo, erro, codigo = MODULOS[plataforma]
    caso = await _caso(db, "311214", plataforma)
    for code in ("logistica_sem_pedido", "logistica_sem_integracao"):
        chamadas = _plataformas_de_mentira(monkeypatch, erro=erro(code))
        r = await client.post(f"{ROTA}/311214/atualizar-status")
        assert r.status_code == 422 and r.json()["detail"] == {"code": code}
        assert [c[0] for c in chamadas] == [plataforma]  # sem o sync
    chamadas = _plataformas_de_mentira(monkeypatch, erro=TimeoutError("plataforma lenta"))
    r = await client.post(f"{ROTA}/311214/atualizar-status")
    assert r.status_code == 502 and r.json()["detail"] == {"code": codigo}
    assert [c[0] for c in chamadas] == [plataforma]
    linha = (
        await db.execute(select(Logistica.meli_status).where(Logistica.id == caso.id))
    ).scalar_one()
    assert linha == ANTES[plataforma]


# ── O lote da barra ──────────────────────────────────────────────────────────────────────────


async def test_lote_com_201_numeros_e_422(client, db, harry, monkeypatch):
    pool = _pool(monkeypatch)
    numeros = [str(300000 + i) for i in range(201)]
    r = await client.post(f"{ROTA}/atualizar-status", json={"numeros": numeros})
    assert r.status_code == 422
    assert pool.jobs == []


async def test_lote_conta_por_plataforma_sem_a_temu_e_manda_so_os_ids(
    client, db, harry, monkeypatch
):
    pool = _pool(monkeypatch)
    casos = {
        "311001": await _caso(db, "311001", "Mercado Livre"),
        "311002": await _caso(db, "311002", "Shopee"),
        "311003": await _caso(db, "311003", "shopee "),
        "311004": await _caso(db, "311004", "TikTok Shop"),
        "311005": await _caso(db, "311005", "Amazon"),
        "311006": await _caso(db, "311006", "Temu"),
        "311007": await _caso(db, "311007", "Magalu"),
    }
    numeros = [*casos, "399999", "31a001", " 311001 "]
    r = await client.post(f"{ROTA}/atualizar-status", json={"numeros": numeros})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d == {
        "job_id": "job-1",
        "pedidos": 5,
        "por_plataforma": {"ml": 1, "shopee": 2, "tiktok": 1, "amazon": 1},
        "temu": 1,
    }
    [(nome, args, kw)] = pool.jobs
    assert nome == "pedidos_atualizar_status" and kw == {}
    alvo, temu = args
    assert temu == 1
    ids = lambda *ns: sorted(str(casos[n].id) for n in ns)  # noqa: E731
    assert {k: sorted(v) for k, v in alvo.items()} == {
        "ml": ids("311001"),
        "shopee": ids("311002", "311003"),
        "tiktok": ids("311004"),
        "amazon": ids("311005"),
    }
    assert pool.perguntas == [pedido_atualizar_status.LOCK_KEY]


async def test_lote_id_fora_da_cerca_nao_chega_ao_servico(
    client, db, auth_as, monkeypatch, equipes
):
    pool = _pool(monkeypatch)
    await _da_equipe(db, auth_as, monkeypatch, 101)
    r = await client.post(f"{ROTA}/atualizar-status", json={"numeros": ["910101", "910102"]})
    assert r.status_code == 200, r.text
    assert r.json()["pedidos"] == 1 and r.json()["por_plataforma"]["shopee"] == 1
    [(_nome, (alvo, _temu), _kw)] = pool.jobs
    assert alvo == {"ml": [], "shopee": [str(equipes["lon"].id)], "tiktok": [], "amazon": []}
    assert str(equipes["isr"].id) not in str(pool.jobs)
    # Equipe sem nenhum dos pedidos: nada vai à fila, sem erro.
    await _da_equipe(db, auth_as, monkeypatch, 104)
    r = await client.post(f"{ROTA}/atualizar-status", json={"numeros": ["910101", "910102"]})
    assert r.status_code == 200, r.text
    assert r.json() == {
        "job_id": None,
        "pedidos": 0,
        "por_plataforma": {"ml": 0, "shopee": 0, "tiktok": 0, "amazon": 0},
        "temu": 0,
    }
    assert len(pool.jobs) == 1


async def test_lote_com_a_chave_ocupada_e_409(client, db, harry, monkeypatch):
    pool = _pool(monkeypatch, ocupada=True)
    await _caso(db, "311001")
    r = await client.post(f"{ROTA}/atualizar-status", json={"numeros": ["311001"]})
    assert r.status_code == 409 and r.json()["detail"] == {"code": "ja_atualizando"}
    assert pool.jobs == []


# ── O serviço da fila marketplace ────────────────────────────────────────────────────────────


def test_o_servico_mora_na_fila_marketplace_sem_retentativa():
    [f] = [
        f
        for f in worker.WorkerSettingsMarketplace.functions
        if getattr(f, "name", None) == "pedidos_atualizar_status"
    ]
    assert f.timeout_s == 900 and f.max_tries == 1
    assert pedido_atualizar_status.JOB == "pedidos_atualizar_status"
    # A trava é a nova, não a do robô.
    assert pedido_atualizar_status.LOCK_KEY != worker._LOGISTICA_RECARREGAR_LOCK_KEY


async def test_trava_ocupada_e_pulado_ja_rodando(monkeypatch):
    class _Redis:
        async def set(self, key, val, *, nx=False, ex=None):
            assert key == pedido_atualizar_status.LOCK_KEY
            return None  # outro já está com ela

    rodou = []

    async def _lote(*a, **k):
        rodou.append(a)

    monkeypatch.setattr(pedido_atualizar_status, "atualizar_lote", _lote)
    r = await worker.pedidos_atualizar_status({"redis": _Redis()}, {"ml": ["x"]}, 0)
    assert r == {"pulado_ja_rodando": 1} and rodou == []


def _proibidos(monkeypatch) -> list[str]:
    """O que o lote NÃO pode chamar (logistica_ingest._enriquecer_e_aplicar depois das
    leituras): os dois abrir chamados, Threema, mensagem, troca de situação, Amazon × Bling e a
    Temu."""
    chamados: list[str] = []
    alvos = [
        (logistica_meli, "abrir_chamados_em_lote"),
        (logistica_chamados_robo, "abrir_chamados_em_lote"),
        (logistica_bling, "enviar_threema_em_lote"),
        (logistica_bling, "escrever_mensagem_bling_em_lote"),
        (logistica_bling, "aplicar_status_em_lote"),
        (logistica_amazon_bling, "enrich_pendentes"),
        (logistica_temu, "enrich_recent"),
        (logistica_temu, "enrich_row"),
    ]
    for modulo, nome in alvos:

        async def _nao(*a, _n=f"{modulo.__name__}.{nome}", **k):
            chamados.append(_n)
            raise AssertionError(_n)

        monkeypatch.setattr(modulo, nome, _nao)
    return chamados


async def test_o_lote_le_so_os_ids_dados_espelha_a_situacao_e_conta(db, monkeypatch):
    proibidos = _proibidos(monkeypatch)
    ml = await _caso(db, "311001", "Mercado Livre")
    shopee = await _caso(db, "311002", "Shopee")
    tiktok = await _caso(db, "311003", "TikTok")
    amazon = await _caso(db, "311004", "Amazon")
    quieto = await _caso(db, "311005", "Amazon")  # a plataforma diz o mesmo
    await _caso(db, "311006", "Mercado Livre")  # não está no lote: ninguém o lê
    lidos: dict[str, list] = {}
    for nome, modulo in (
        ("Mercado Livre", logistica_meli),
        ("Shopee", logistica_shopee),
        ("TikTok", logistica_tiktok),
        ("Amazon", logistica_amazon),
    ):

        async def _recent(session, *, ids=None, only_empty=True, limit=100, _nome=nome):
            assert ids is not None and only_empty is False
            lidos[_nome] = sorted(str(i) for i in ids)
            for row in (
                (await session.execute(select(Logistica).where(Logistica.id.in_(ids))))
                .scalars()
                .all()
            ):
                # A plataforma respondeu por todos (o 311005 diz o mesmo): o enrich_row carimba.
                row.status_lido_em = datetime.now(UTC)
                if row.pedido_bling != "311005":
                    row.meli_status = DEPOIS[_nome]
            await session.commit()
            return {"seen": len(ids), "updated": len(ids), "skipped": 0, "failed": 0}

        monkeypatch.setattr(modulo, "enrich_recent", _recent)
    sincronizados = []

    async def _sync(session, row):
        sincronizados.append(row.pedido_bling)
        if row.pedido_bling == "311002":
            raise RuntimeError("Bling fora do ar")  # estoura: conta em falharam e o lote segue
        if row.pedido_bling == "311003":
            row.status_bling = "Em andamento"
        return row.status_bling

    monkeypatch.setattr(logistica_bling, "sync_status_bling_row", _sync)
    alvo = {
        "ml": [str(ml.id)],
        "shopee": [str(shopee.id)],
        "tiktok": [str(tiktok.id)],
        "amazon": [str(amazon.id), str(quieto.id)],
    }
    resumo = await worker.pedidos_atualizar_status({"redis": None}, alvo, 2)
    assert resumo == {"conferidos": 5, "mudaram": 4, "falharam": 1, "temu": 2}
    assert lidos == {
        "Mercado Livre": [str(ml.id)],
        "Shopee": [str(shopee.id)],
        "TikTok": [str(tiktok.id)],
        "Amazon": sorted([str(amazon.id), str(quieto.id)]),
    }
    assert sorted(sincronizados) == ["311001", "311002", "311003", "311004", "311005"]
    assert proibidos == []
    situacao = (
        await db.execute(select(Logistica.status_bling).where(Logistica.id == tiktok.id))
    ).scalar_one()
    assert situacao == "Em andamento"


async def test_plataforma_que_estoura_nao_para_o_lote(db, monkeypatch):
    proibidos = _proibidos(monkeypatch)
    ml = await _caso(db, "311001", "Mercado Livre")
    shopee = await _caso(db, "311002", "Shopee")

    async def _fora(session, **kw):
        raise RuntimeError("ML fora do ar")

    async def _shopee(session, *, ids=None, only_empty=True, limit=100):
        row = (await session.execute(select(Logistica).where(Logistica.id.in_(ids)))).scalar_one()
        row.meli_status = DEPOIS["Shopee"]
        row.status_lido_em = datetime.now(UTC)
        await session.commit()
        return {"seen": 1, "updated": 1, "skipped": 0, "failed": 0}

    async def _sync(session, row):
        return row.status_bling

    monkeypatch.setattr(logistica_meli, "enrich_recent", _fora)
    monkeypatch.setattr(logistica_shopee, "enrich_recent", _shopee)
    monkeypatch.setattr(logistica_bling, "sync_status_bling_row", _sync)
    resumo = await pedido_atualizar_status.atualizar_lote(
        db, {"ml": [str(ml.id)], "shopee": [str(shopee.id)]}
    )
    # O ML estourou: o caso dele não foi consultado, então não é "conferido" (conta em falharam).
    assert resumo == {"conferidos": 1, "mudaram": 1, "falharam": 1, "temu": 0}
    assert proibidos == []


async def test_conferidos_nao_conta_o_que_a_plataforma_nao_respondeu(db, monkeypatch):
    """Revisão 18/12: o "N pedidos conferidos" do aviso não conta o caso que o enrich_recent
    pulou (conta sem integração, erro de negócio) nem o que falhou: esses não foram consultados e
    o enrich_row não carimbou o `status_lido_em`. O que mudou pela situação do Bling entra (foi
    lido), para o aviso nunca dizer mais "mudaram" que "conferidos"; e um carimbo antigo, de
    antes do lote, não conta."""
    proibidos = _proibidos(monkeypatch)
    lido_ontem = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
    ml_ok = await _caso(db, "311001", "Mercado Livre")
    ml_sem_conta = await _caso(
        db, "311002", "Mercado Livre", conta="conta-sem-integracao", status_lido_em=lido_ontem
    )
    ml_sem_conta_bling = await _caso(db, "311003", "Mercado Livre", conta="conta-sem-integracao")
    shopee_ok = await _caso(db, "311004", "Shopee")
    shopee_falhou = await _caso(db, "311005", "Shopee")

    def _recent_de(nome, pulados, falhos):
        async def _recent(session, *, ids=None, only_empty=True, limit=100):
            linhas = (
                (await session.execute(select(Logistica).where(Logistica.id.in_(ids))))
                .scalars()
                .all()
            )
            for row in linhas:
                if row.id not in pulados and row.id not in falhos:
                    row.meli_status = DEPOIS[nome]
                    row.status_lido_em = datetime.now(UTC)
            await session.commit()
            return {
                "seen": len(linhas),
                "updated": len(linhas) - len(pulados) - len(falhos),
                "skipped": len(pulados),
                "failed": len(falhos),
            }

        return _recent

    async def _sync(session, row):
        if row.id == ml_sem_conta_bling.id:
            row.status_bling = "Cancelado"  # a situação mudou no Bling
        return row.status_bling

    monkeypatch.setattr(
        logistica_meli,
        "enrich_recent",
        _recent_de("Mercado Livre", {ml_sem_conta.id, ml_sem_conta_bling.id}, set()),
    )
    monkeypatch.setattr(
        logistica_shopee, "enrich_recent", _recent_de("Shopee", set(), {shopee_falhou.id})
    )
    monkeypatch.setattr(logistica_bling, "sync_status_bling_row", _sync)
    resumo = await pedido_atualizar_status.atualizar_lote(
        db,
        {
            "ml": [str(ml_ok.id), str(ml_sem_conta.id), str(ml_sem_conta_bling.id)],
            "shopee": [str(shopee_ok.id), str(shopee_falhou.id)],
        },
    )
    # Conferidos: 311001 e 311004 (a plataforma respondeu) e 311003 (mudou no Bling). Fora: 311002
    # (pulado; o carimbo é de ontem) e 311005 (falhou, conta em falharam).
    assert resumo == {"conferidos": 3, "mudaram": 3, "falharam": 1, "temu": 0}
    assert proibidos == []


async def test_lote_vazio_nao_le_nada(db, monkeypatch):
    proibidos = _proibidos(monkeypatch)
    for modulo in (logistica_meli, logistica_shopee, logistica_tiktok, logistica_amazon):

        async def _nao(*a, **k):
            raise AssertionError("não era para ler")

        monkeypatch.setattr(modulo, "enrich_recent", _nao)
    resumo = await pedido_atualizar_status.atualizar_lote(db, {}, temu=3)
    assert resumo == {"conferidos": 0, "mudaram": 0, "falharam": 0, "temu": 3}
    assert proibidos == []


# ── O andamento ──────────────────────────────────────────────────────────────────────────────


class _Job:
    """O Job do arq, de mentira: `JOBS[job_id]` = (função, status, resultado)."""

    JOBS: dict[str, tuple[str, JobStatus, SimpleNamespace | None]] = {}
    filas: list[str] = []

    def __init__(self, job_id, redis, _queue_name=None):
        self.job_id = job_id
        _Job.filas.append(_queue_name)

    async def info(self):
        j = _Job.JOBS.get(self.job_id)
        return SimpleNamespace(function=j[0]) if j else None

    async def status(self):
        j = _Job.JOBS.get(self.job_id)
        return j[1] if j else JobStatus.not_found

    async def result_info(self):
        j = _Job.JOBS.get(self.job_id)
        return j[2] if j else None


async def test_get_entrega_o_resumo_so_do_servico_novo(client, db, harry, monkeypatch):
    _pool(monkeypatch)
    _Job.filas = []
    _Job.JOBS = {
        "fim": (
            "pedidos_atualizar_status",
            JobStatus.complete,
            SimpleNamespace(
                success=True,
                result={"conferidos": 12, "mudaram": 3, "falharam": 1, "temu": 2, "x": "y"},
            ),
        ),
        "rodando": ("pedidos_atualizar_status", JobStatus.in_progress, None),
        "fila": ("pedidos_atualizar_status", JobStatus.queued, None),
        "estourou": (
            "pedidos_atualizar_status",
            JobStatus.complete,
            SimpleNamespace(success=False, result=RuntimeError("x")),
        ),
        "pulado": (
            "pedidos_atualizar_status",
            JobStatus.complete,
            SimpleNamespace(success=True, result={"pulado_ja_rodando": 1}),
        ),
        "robo": (
            "logistica_recarregar",
            JobStatus.complete,
            SimpleNamespace(success=True, result={"enrich_updated": 9}),
        ),
    }
    monkeypatch.setattr(pedido_logistica, "Job", _Job)
    respostas = {
        j: (await client.get(f"{ROTA}/atualizar-status/{j}")).json()
        for j in ("fim", "rodando", "fila", "estourou", "pulado", "robo", "sumiu")
    }
    assert respostas == {
        "fim": {
            "status": "complete",
            "resumo": {"conferidos": 12, "mudaram": 3, "falharam": 1, "temu": 2},
        },
        "rodando": {"status": "in_progress", "resumo": None},
        "fila": {"status": "queued", "resumo": None},
        "estourou": {"status": "failed", "resumo": None},
        "pulado": {"status": "complete", "resumo": {"pulado_ja_rodando": 1}},
        # O id do recarregar da Logística (outro serviço) não é deste andamento.
        "robo": {"status": "not_found", "resumo": None},
        "sumiu": {"status": "not_found", "resumo": None},
    }
    assert set(_Job.filas) == {ARQ_MARKETPLACE_QUEUE}


# ── A IA do Gerente ──────────────────────────────────────────────────────────────────────────


def test_o_lote_esta_nos_cuidados_da_ia_do_gerente():
    aviso = (
        "Consulta as plataformas de até 200 pedidos; não rode repetido, o robô já relê a cada"
        " 5 minutos."
    )
    assert gerente_rotas.CUIDADOS["POST /api/pedidos-venda/atualizar-status"] == ("massa", aviso)
    chaves = list(gerente_rotas.CUIDADOS)
    i = chaves.index("POST /api/pedidos-venda/atualizar-status")
    assert chaves[i + 1] == "POST /api/pedidos-venda/devolucoes/financeiro"
