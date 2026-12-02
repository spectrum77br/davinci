"""COALESCE no UPDATE de `marketplace_shipment_check`.

Cobre o fix do segundo caminho de drift de data: o serviço sempre promove
`situacao` pra 15 (Atendido), mas só carimba `em_andamento_data` quando
ainda está NULL — nunca sobrescreve uma data já correta (ex.: Shopee/ML
reportando D+1/D+2 por delay de processamento, que antes re-carimbava).

Testa o SQL exato do bloco "Local stamp" (linhas ~258-268).
"""
from __future__ import annotations

from datetime import UTC, date, datetime

import pytest
from sqlalchemy import func, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import BlingOrder

_SHIPPED_SITUACAO = "15"
# Etiqueta enviada: 21 = Em digitação (canônico desde 03/09/2026); 83965 =
# Enviado Etiqueta (legado). O sweep trata as duas igual.
_ETIQUETA = pytest.mark.parametrize(
    "etiqueta", ["21", "83965"], ids=["21-canonico", "83965-legado"],
)


async def _make_order(
    db: AsyncSession, *, bling_id: int, situacao: str,
    em_andamento_data: date | None,
) -> BlingOrder:
    o = BlingOrder(
        bling_id=bling_id,
        numero=str(bling_id),
        item_codigo="sku-test",
        item_index=0,
        situacao=situacao,
        em_andamento_data=em_andamento_data,
    )
    db.add(o)
    await db.commit()
    await db.refresh(o)
    return o


def _stamp_update(bling_id: int, ship_date: date):
    """SQL idêntico ao que o serviço roda (bloco Local stamp)."""
    return (
        update(BlingOrder)
        .where(BlingOrder.bling_id == bling_id)
        .values(
            em_andamento_data=func.coalesce(
                BlingOrder.em_andamento_data, ship_date,
            ),
            situacao=_SHIPPED_SITUACAO,
        )
    )


@pytest.mark.asyncio
@_ETIQUETA
async def test_preserva_em_andamento_data_ja_preenchida(db: AsyncSession, etiqueta: str):
    """Marketplace reporta D+1 mas o pedido já tem ship-date correto:
    preserva data, mas atualiza situacao."""
    o = await _make_order(
        db, bling_id=900001, situacao=etiqueta,
        em_andamento_data=date(2026, 5, 30),
    )
    # Marketplace reporta um dia depois (D+1)
    await db.execute(_stamp_update(900001, date(2026, 6, 1)))
    await db.commit()
    await db.refresh(o)
    assert o.em_andamento_data == date(2026, 5, 30)  # preservada
    assert o.situacao == "15"  # promovida


@pytest.mark.asyncio
async def test_carimba_quando_em_andamento_data_nula(db: AsyncSession):
    """Pedido sem ship-date (situacao=6, 21 ou 83965-legado sem data): carimba
    com a data real do marketplace E promove situacao."""
    o = await _make_order(
        db, bling_id=900002, situacao="6",
        em_andamento_data=None,
    )
    await db.execute(_stamp_update(900002, date(2026, 5, 30)))
    await db.commit()
    await db.refresh(o)
    assert o.em_andamento_data == date(2026, 5, 30)  # carimbada
    assert o.situacao == "15"


@pytest.mark.asyncio
@_ETIQUETA
async def test_carimba_com_fallback_quando_marketplace_sem_data(
    db: AsyncSession, etiqueta: str,
):
    """Quando marketplace não devolve real_ship_date, o caller passa
    _operational_ship_date(now()) como ship_date. COALESCE preserva
    em_andamento existente do mesmo jeito."""
    fallback = date(2026, 6, 1)
    # cenário (a): data já preenchida — fallback é descartado
    o_a = await _make_order(
        db, bling_id=900003, situacao=etiqueta,
        em_andamento_data=date(2026, 5, 28),
    )
    await db.execute(_stamp_update(900003, fallback))
    await db.commit()
    await db.refresh(o_a)
    assert o_a.em_andamento_data == date(2026, 5, 28)
    assert o_a.situacao == "15"

    # cenário (b): data NULL — fallback aplica
    o_b = await _make_order(
        db, bling_id=900004, situacao=etiqueta,
        em_andamento_data=None,
    )
    await db.execute(_stamp_update(900004, fallback))
    await db.commit()
    await db.refresh(o_b)
    assert o_b.em_andamento_data == fallback
    assert o_b.situacao == "15"


@pytest.mark.asyncio
@_ETIQUETA
async def test_situacao_promovida_mesmo_sem_mudanca_de_data(
    db: AsyncSession, etiqueta: str,
):
    """Garantia explícita: o serviço NUNCA deixa de promover situacao=15
    por causa do COALESCE. Filtrar `em_andamento.is_(None)` no WHERE
    teria quebrado esse caso — por isso usa COALESCE."""
    o = await _make_order(
        db, bling_id=900005, situacao=etiqueta,
        em_andamento_data=date(2026, 5, 25),
    )
    await db.execute(_stamp_update(900005, date(2026, 6, 1)))
    await db.commit()
    await db.refresh(o)
    assert o.situacao == "15"
    assert o.em_andamento_data == date(2026, 5, 25)


# ─── _load_candidates: critério de seleção ───────────────────────────


async def _make_candidate(
    db: AsyncSession,
    *,
    bling_id: int,
    situacao: str,
    em_andamento_data: date | None,
    numeroloja: str = "MP-1",
    loja: str = "100",
) -> BlingOrder:
    """Candidato precisa de numeroloja + loja preenchidos pra entrar
    no filtro do _load_candidates."""
    o = BlingOrder(
        bling_id=bling_id,
        numero=str(bling_id),
        numeroloja=numeroloja,
        loja=loja,
        item_codigo="sku-test",
        item_index=0,
        situacao=situacao,
        em_andamento_data=em_andamento_data,
    )
    db.add(o)
    await db.commit()
    await db.refresh(o)
    return o


@pytest.mark.asyncio
@_ETIQUETA
async def test_load_candidates_inclui_etiqueta_com_data(db: AsyncSession, etiqueta: str):
    """Regressão guard: pedido com etiqueta enviada (21 canônico; 83965
    legado) COM em_andamento_data deve entrar como candidato. Antes o filtro
    `IS NULL` o bloqueava, e o fix e081e0d carimba data já na etiqueta —
    então TODOS os novos pedidos com etiqueta tinham data e nenhum entrava."""
    from app.services.marketplace_shipment_check import _load_candidates

    await _make_candidate(
        db, bling_id=901001, situacao=etiqueta,
        em_andamento_data=date(2026, 6, 2),
    )
    rows = await _load_candidates(db)
    assert any(r.bling_id == 901001 for r in rows)


@pytest.mark.asyncio
@_ETIQUETA
async def test_load_candidates_inclui_etiqueta_sem_data(db: AsyncSession, etiqueta: str):
    """Pedidos antigos (pré-e081e0d) sem data continuam entrando."""
    from app.services.marketplace_shipment_check import _load_candidates

    await _make_candidate(
        db, bling_id=901002, situacao=etiqueta, em_andamento_data=None,
    )
    rows = await _load_candidates(db)
    assert any(r.bling_id == 901002 for r in rows)


@pytest.mark.asyncio
async def test_load_candidates_inclui_6_em_aberto(db: AsyncSession):
    """Situação 6 (Em aberto) é destinada a virar 21 (Em digitação; ex-83965)
    + 15 — entra."""
    from app.services.marketplace_shipment_check import _load_candidates

    await _make_candidate(
        db, bling_id=901003, situacao="6", em_andamento_data=None,
    )
    rows = await _load_candidates(db)
    assert any(r.bling_id == 901003 for r in rows)


@pytest.mark.asyncio
async def test_load_candidates_exclui_situacao_15(db: AsyncSession):
    """Pedido já promovido a 15 NÃO precisa de nova checagem."""
    from app.services.marketplace_shipment_check import _load_candidates

    await _make_candidate(
        db, bling_id=901004, situacao="15",
        em_andamento_data=date(2026, 6, 2),
    )
    rows = await _load_candidates(db)
    assert all(r.bling_id != 901004 for r in rows)


@pytest.mark.asyncio
async def test_load_candidates_exclui_83953_entregue(db: AsyncSession):
    """83953 (Entregue) já passou pelo fluxo — excluído."""
    from app.services.marketplace_shipment_check import _load_candidates

    await _make_candidate(
        db, bling_id=901005, situacao="83953",
        em_andamento_data=date(2026, 6, 2),
    )
    rows = await _load_candidates(db)
    assert all(r.bling_id != 901005 for r in rows)


@pytest.mark.asyncio
async def test_load_candidates_exclui_fora_da_janela(db: AsyncSession):
    """`created_at` muito antigo (fora de _CANDIDATE_WINDOW) é excluído.
    Cria sem `created_at` (server_default=now()), depois UPDATE manual
    pra empurrar pra 1 ano atrás — fora de qualquer janela razoável."""
    from datetime import UTC, datetime, timedelta

    from app.services.marketplace_shipment_check import _load_candidates

    o = await _make_candidate(
        db, bling_id=901006, situacao="83965", em_andamento_data=None,
    )
    old_ts = datetime.now(UTC) - timedelta(days=365)
    await db.execute(
        update(BlingOrder).where(BlingOrder.bling_id == 901006).values(created_at=old_ts)
    )
    await db.commit()
    await db.refresh(o)
    rows = await _load_candidates(db)
    assert all(r.bling_id != 901006 for r in rows)


@pytest.mark.asyncio
@_ETIQUETA
async def test_load_candidates_inclui_pedido_retido_20_dias(db: AsyncSession, etiqueta: str):
    """Pedido RETIDO — criado 20 dias atrás e ainda na etiqueta (21; 83965
    legado) — ENTRA no pool. Guarda de regressão da janela 7→30 dias
    (ago/2026): o 290728 entrou 16/08 e só foi postado 25/08 (9º dia); com
    janela de 7 o robô desistia dele na véspera do despacho e o pedido
    travava pra sempre."""
    from datetime import UTC, datetime, timedelta

    from app.services.marketplace_shipment_check import _load_candidates

    o = await _make_candidate(
        db, bling_id=901007, situacao=etiqueta, em_andamento_data=None,
    )
    old_ts = datetime.now(UTC) - timedelta(days=20)
    await db.execute(
        update(BlingOrder).where(BlingOrder.bling_id == 901007).values(created_at=old_ts)
    )
    await db.commit()
    await db.refresh(o)
    rows = await _load_candidates(db)
    assert any(r.bling_id == 901007 for r in rows)


# ─── _operational_ship_date: sem cutoff ──────────────────────────────


def test_operational_ship_date_meia_manha_brt_mantem_dia():
    """12:30 UTC = 9:30 BRT do dia 03/06. Antes o cutoff de 10h jogava
    pra 02/06. Agora retorna 03/06 — dia em que a etiqueta foi gerada
    (regressão guard do bug reproduzido com 91 pedidos)."""
    from datetime import UTC, datetime

    from app.services.marketplace_shipment_check import _operational_ship_date

    dt = datetime(2026, 6, 3, 12, 30, tzinfo=UTC)
    assert _operational_ship_date(dt) == date(2026, 6, 3)


def test_operational_ship_date_madrugada_brt_mantem_dia():
    """5:00 UTC = 2:00 BRT do dia 03/06. Antes voltava pra 02/06."""
    from datetime import UTC, datetime

    from app.services.marketplace_shipment_check import _operational_ship_date

    dt = datetime(2026, 6, 3, 5, 0, tzinfo=UTC)
    assert _operational_ship_date(dt) == date(2026, 6, 3)


def test_operational_ship_date_noite_brt_dia_anterior():
    """2:30 UTC do dia 03/06 = 23:30 BRT do dia 02/06. Naturalmente
    é 02/06 BRT — confirma que conversão de fuso (não cutoff) preserva
    a semântica de noite virando dia anterior por convenção de tz."""
    from datetime import UTC, datetime

    from app.services.marketplace_shipment_check import _operational_ship_date

    dt = datetime(2026, 6, 3, 2, 30, tzinfo=UTC)
    assert _operational_ship_date(dt) == date(2026, 6, 2)


def test_operational_ship_date_apos_10h_brt_inalterado():
    """13:30 UTC = 10:30 BRT do dia 03/06. Caso que sempre funcionou —
    garantia de que a remoção do cutoff não regrediu eventos > 10h."""
    from datetime import UTC, datetime

    from app.services.marketplace_shipment_check import _operational_ship_date

    dt = datetime(2026, 6, 3, 13, 30, tzinfo=UTC)
    assert _operational_ship_date(dt) == date(2026, 6, 3)


# ---------------------------------------------------------------------------
# ML pack (compra de carrinho): numeroloja é PACK id, /orders/{pack} dá 404.
# O sweep resolve via /packs/{id} e re-checa com o pedido real. Em 06/08
# eram 12/18 pedidos ML "não enviados" do dia presos pra sempre nesse 404.
# ---------------------------------------------------------------------------

_PACK_ID = "2000014000000001"
_REAL_ID = "2000017000000009"


def _http_404() -> "httpx.HTTPStatusError":
    import httpx

    req = httpx.Request("GET", "https://api.mercadolibre.com/orders/x")
    return httpx.HTTPStatusError(
        "404", request=req, response=httpx.Response(404, request=req)
    )


class _FakeMLPackClient:
    """404 no pack id; resolve /packs; pedido real vem shipped."""

    def __init__(self):
        self.calls: list[tuple[str, str]] = []

    async def get_order(self, order_id: str) -> dict:
        self.calls.append(("order", order_id))
        if order_id == _PACK_ID:
            raise _http_404()
        return {
            "status": "paid",
            "shipping": {"status": "shipped", "id": 47679786004},
            "last_updated": "2026-08-05T14:00:00.000-03:00",
        }

    async def get_pack(self, pack_id: str) -> dict:
        self.calls.append(("pack", pack_id))
        return {"id": pack_id, "orders": [{"id": int(_REAL_ID)}]}


class _FakeMLNotMineClient:
    """404 tanto em /orders quanto em /packs — pedido de outra conta."""

    async def get_order(self, order_id: str) -> dict:
        raise _http_404()

    async def get_pack(self, pack_id: str) -> dict:
        raise _http_404()


def _fake_order(numeroloja: str, bling_id: int = 999):
    from types import SimpleNamespace

    return SimpleNamespace(numeroloja=numeroloja, bling_id=bling_id)


@pytest.mark.asyncio
async def test_ml_pack_id_resolve_e_confirma_envio():
    from app.services import marketplace_shipment_check as m

    m._ml_pack_real_order.clear()
    m._not_found_until.clear()
    client = _FakeMLPackClient()
    res = await m._ml_shipped_for(client, _fake_order(_PACK_ID))
    assert res == (999, date(2026, 8, 5))
    # Mapeamento pack→pedido real ficou em cache…
    assert m._ml_pack_real_order[_PACK_ID] == _REAL_ID
    # …e o pedido NÃO entrou em backoff de 404.
    assert not m._skip_not_found(f"ml:{_PACK_ID}")
    # Segunda rodada usa o cache: nada de /packs de novo.
    client.calls.clear()
    res2 = await m._ml_shipped_for(client, _fake_order(_PACK_ID))
    assert res2 == (999, date(2026, 8, 5))
    assert client.calls == [("order", _REAL_ID)]


@pytest.mark.asyncio
async def test_ml_404_sem_pack_entra_em_backoff():
    from app.services import marketplace_shipment_check as m

    m._ml_pack_real_order.clear()
    m._not_found_until.clear()
    res = await m._ml_shipped_for(_FakeMLNotMineClient(), _fake_order("123456"))
    assert res is None
    assert m._skip_not_found("ml:123456")


# ---------------------------------------------------------------------------
# Horário de corte ("despachar até") — captura do prazo de despacho que cada
# marketplace promete ao comprador, feita de carona nas MESMAS consultas do
# sweep. Persistido em bling_orders.marketplace_ship_deadline (migration
# 0210) e mostrado na aba Pedidos do Controle de Estoque.
# ---------------------------------------------------------------------------

def _fake_pending_order(numeroloja: str, bling_id: int = 999):
    """Pedido fake AINDA sem prazo capturado (deadline NULL no banco)."""
    from types import SimpleNamespace

    return SimpleNamespace(
        numeroloja=numeroloja, bling_id=bling_id,
        marketplace_ship_deadline=None,
    )


def test_epoch_to_utc_dt():
    from datetime import UTC, datetime

    from app.services.marketplace_shipment_check import _epoch_to_utc_dt

    # Shopee ship_by_date / TikTok rts_sla_time: epoch segundos (UTC).
    assert _epoch_to_utc_dt(86400) == datetime(1970, 1, 2, tzinfo=UTC)
    assert _epoch_to_utc_dt("86400") == datetime(1970, 1, 2, tzinfo=UTC)
    # 0 = "sem prazo" (alguns marketplaces mandam 0 em vez de null).
    assert _epoch_to_utc_dt(0) is None
    assert _epoch_to_utc_dt(None) is None
    assert _epoch_to_utc_dt("") is None
    assert _epoch_to_utc_dt("abc") is None


def test_iso_to_utc_dt():
    from datetime import UTC, datetime

    from app.services.marketplace_shipment_check import _iso_to_utc_dt

    # ML /sla expected_date vem com offset explícito (ex.: -04:00) —
    # o que importa aqui é só a normalização pra UTC tz-aware.
    assert _iso_to_utc_dt("2026-08-06T13:00:00.000-04:00") == datetime(
        2026, 8, 6, 17, 0, tzinfo=UTC,
    )
    # Amazon LatestShipDate vem com Z.
    assert _iso_to_utc_dt("2026-08-07T02:59:59Z") == datetime(
        2026, 8, 7, 2, 59, 59, tzinfo=UTC,
    )
    # Naive → assume UTC; lixo → None.
    assert _iso_to_utc_dt("2026-08-06T13:00:00") == datetime(
        2026, 8, 6, 13, 0, tzinfo=UTC,
    )
    assert _iso_to_utc_dt(None) is None
    assert _iso_to_utc_dt("n/a") is None


class _FakeMLPendingClient:
    """Pedido pago mas NÃO enviado (substatus printed) — com /sla."""

    def __init__(self, expected_date: str | None = "2026-08-06T13:00:00.000-04:00"):
        self.expected_date = expected_date
        self.sla_calls = 0

    async def get_order(self, order_id: str) -> dict:
        return {
            "status": "paid",
            "shipping": {"status": "to_be_agreed", "id": 44444},
        }

    async def get_shipment(self, shipment_id: str) -> dict:
        return {"status": "ready_to_ship", "substatus": "printed"}

    async def get_shipment_sla(self, shipment_id: str) -> dict:
        self.sla_calls += 1
        if self.expected_date is None:
            raise RuntimeError("sla indisponível")
        return {"expected_date": self.expected_date}


@pytest.mark.asyncio
async def test_ml_nao_enviado_captura_sla():
    from datetime import UTC, datetime

    from app.services import marketplace_shipment_check as m

    m._ml_pack_real_order.clear()
    m._not_found_until.clear()
    client = _FakeMLPendingClient()
    deadlines: dict[int, datetime] = {}
    res = await m._ml_shipped_for(client, _fake_pending_order("111"), deadlines)
    assert res is None  # continua não-enviado
    assert deadlines == {999: datetime(2026, 8, 6, 17, 0, tzinfo=UTC)}
    assert client.sla_calls == 1


@pytest.mark.asyncio
async def test_ml_sla_agencia_2359_hoje_ganha_um_dia():
    """Agência (Itu/Sumaré): SLA 23:59 BRT de HOJE → corte vira amanhã.

    A operação só leva os pacotes às agências na manhã seguinte ao dia
    em que o pedido cai; postar no outro dia não é atraso, então o corte
    não pode estourar no próprio dia."""
    from datetime import UTC, datetime, timedelta

    from app.services import marketplace_shipment_check as m

    m._ml_pack_real_order.clear()
    m._not_found_until.clear()
    hoje_2359 = datetime.now(tz=m._BRT).replace(
        hour=23, minute=59, second=59, microsecond=0,
    )
    client = _FakeMLPendingClient(expected_date=hoje_2359.isoformat())
    deadlines: dict[int, datetime] = {}
    res = await m._ml_shipped_for(client, _fake_pending_order("111"), deadlines)
    assert res is None
    assert deadlines == {999: (hoje_2359 + timedelta(days=1)).astimezone(UTC)}


def test_ml_corte_agencia_futuro_e_coleta_ficam_como_estao():
    from datetime import UTC, datetime, timedelta

    from app.services import marketplace_shipment_check as m

    # Coleta/cross-docking: hora real → intocado.
    coleta = datetime(2026, 8, 6, 17, 0, tzinfo=UTC)  # 14:00 BRT
    assert m._ml_corte_agencia(coleta) == coleta
    # Agência com data FUTURA: o ML já deu a folga → intocado.
    fut = (datetime.now(tz=m._BRT) + timedelta(days=2)).replace(
        hour=23, minute=59, second=59, microsecond=0,
    )
    assert m._ml_corte_agencia(fut) == fut
    # Agência caindo HOJE → +1 dia.
    hoje = datetime.now(tz=m._BRT).replace(
        hour=23, minute=59, second=59, microsecond=0,
    )
    assert m._ml_corte_agencia(hoje) == hoje + timedelta(days=1)


@pytest.mark.asyncio
async def test_ml_sla_pulado_quando_ja_tem_prazo_no_banco():
    """Prazo já capturado → NÃO gasta o request extra de /sla de novo."""
    from types import SimpleNamespace
    from datetime import UTC, datetime

    from app.services import marketplace_shipment_check as m

    m._ml_pack_real_order.clear()
    m._not_found_until.clear()
    client = _FakeMLPendingClient()
    o = SimpleNamespace(
        numeroloja="111", bling_id=999,
        marketplace_ship_deadline=datetime(2026, 8, 6, 17, 0, tzinfo=UTC),
    )
    deadlines: dict[int, datetime] = {}
    res = await m._ml_shipped_for(client, o, deadlines)
    assert res is None
    assert deadlines == {}
    assert client.sla_calls == 0


@pytest.mark.asyncio
async def test_ml_sla_falha_nao_derruba_sweep():
    from app.services import marketplace_shipment_check as m

    m._ml_pack_real_order.clear()
    m._not_found_until.clear()
    client = _FakeMLPendingClient(expected_date=None)  # /sla explode
    deadlines: dict[int, datetime] = {}
    res = await m._ml_shipped_for(client, _fake_pending_order("111"), deadlines)
    assert res is None
    assert deadlines == {}


@pytest.mark.asyncio
async def test_ml_sem_deadlines_mantem_comportamento_antigo():
    """Chamada legada (sem dict) não toca /sla nem exige o atributo novo."""
    from app.services import marketplace_shipment_check as m

    m._ml_pack_real_order.clear()
    m._not_found_until.clear()
    client = _FakeMLPendingClient()
    res = await m._ml_shipped_for(client, _fake_order("111"))
    assert res is None
    assert client.sla_calls == 0


class _FakeAmazonClient:
    def __init__(self, payload: dict | None):
        self.payload = payload

    async def get_order_status(self, order_id: str) -> dict | None:
        return self.payload


@pytest.mark.asyncio
async def test_amazon_captura_latest_ship_date_mesmo_nao_enviado():
    from datetime import UTC, datetime

    from app.services import marketplace_shipment_check as m

    client = _FakeAmazonClient({
        "order_status": "Unshipped",
        "easyship_status": None,
        "last_update_date": "2026-08-06T12:00:00Z",
        "latest_ship_date": "2026-08-07T02:59:59Z",  # 06/08 23:59 BRT
    })
    deadlines: dict[int, datetime] = {}
    res = await m._amazon_shipped_for(
        client, _fake_pending_order("701-1"), deadlines,
    )
    assert res is None  # Unshipped continua não-enviado
    assert deadlines == {999: datetime(2026, 8, 7, 2, 59, 59, tzinfo=UTC)}


@pytest.mark.asyncio
async def test_amazon_enviado_tambem_carimba_prazo():
    """Mesmo Shipped o prazo vem junto — inofensivo e mantém histórico."""
    from datetime import UTC, datetime

    from app.services import marketplace_shipment_check as m

    client = _FakeAmazonClient({
        "order_status": "Shipped",
        "easyship_status": "PickedUp",
        "last_update_date": "2026-08-06T12:00:00Z",
        "latest_ship_date": "2026-08-07T02:59:59Z",
    })
    deadlines: dict[int, datetime] = {}
    res = await m._amazon_shipped_for(
        client, _fake_pending_order("701-1"), deadlines,
    )
    assert res == (999, date(2026, 8, 6))
    assert deadlines == {999: datetime(2026, 8, 7, 2, 59, 59, tzinfo=UTC)}


# ---- Amazon DBA: entregar até 14:00 (Vinicius, 27/10/2026) ----
# "tudo que eu vender até 11 horas eu preciso postar até 14:00" — o
# LatestShipDate continua 23:59, o horário real é o fim da janela da
# etiqueta (Easy Ship) ou, sem ela, 14:00 do dia do envio.

_LATEST_2359 = "2026-10-28T02:59:59Z"  # 27/10 23:59 BRT
_CORTE_14H = datetime(2026, 10, 27, 17, 0, tzinfo=UTC)  # 27/10 14:00 BRT


class _FakeAmazonDBA(_FakeAmazonClient):
    def __init__(self, payload, *, janela=None, negado=False, seller="S1"):
        super().__init__(payload)
        self.janela = janela
        self.negado = negado
        self.seller_id = seller
        self.marketplace_id = "A2Q3Y263D00KWC"
        self.easyship_negado = False
        self.easyship_calls = 0

    async def get_easyship_janela_fim(self, order_id):
        self.easyship_calls += 1
        if self.negado:
            self.easyship_negado = True
            return None
        return self.janela


def _dba(easyship, compra="2026-10-27T11:30:00Z"):  # 08:30 BRT
    return {
        "order_status": "Unshipped",
        "easyship_status": easyship,
        "last_update_date": "2026-10-27T11:30:00Z",
        "latest_ship_date": _LATEST_2359,
        "purchase_date": compra,
    }


@pytest.fixture
def _easyship_limpo():
    from app.services import marketplace_shipment_check as m

    m._easyship_janela.clear()
    m._easyship_negado_ate.clear()
    yield
    m._easyship_janela.clear()
    m._easyship_negado_ate.clear()


@pytest.mark.asyncio
async def test_amazon_dba_usa_fim_da_janela_da_etiqueta(_easyship_limpo):
    """Pedido 306103 (702-9099596-5829863): Seller Central "Entrega: até
    14:00 BRT", DaVinci mostrava "envio 27/10 23:59"."""
    from app.services import marketplace_shipment_check as m

    cli = _FakeAmazonDBA(_dba("PendingPickUp"), janela="2026-10-27T16:30:00Z")
    deadlines: dict[int, datetime] = {}
    assert await m._amazon_shipped_for(cli, _fake_pending_order("702-1"), deadlines) is None
    assert deadlines == {999: datetime(2026, 10, 27, 16, 30, tzinfo=UTC)}
    # A janela fica guardada: o tick seguinte não pergunta de novo.
    await m._amazon_shipped_for(cli, _fake_pending_order("702-1"), deadlines)
    assert cli.easyship_calls == 1


@pytest.mark.asyncio
async def test_amazon_dba_sem_permissao_vale_14h_e_para_de_perguntar(_easyship_limpo):
    from app.services import marketplace_shipment_check as m

    cli = _FakeAmazonDBA(_dba("PendingDropOff"), negado=True)
    deadlines: dict[int, datetime] = {}
    await m._amazon_shipped_for(cli, _fake_pending_order("702-1", 1), deadlines)
    await m._amazon_shipped_for(cli, _fake_pending_order("702-2", 2), deadlines)
    assert deadlines == {1: _CORTE_14H, 2: _CORTE_14H}
    assert cli.easyship_calls == 1  # 403 na loja: o 2º pedido nem pergunta


@pytest.mark.asyncio
async def test_amazon_dba_sem_etiqueta_vale_14h(_easyship_limpo):
    """Sem etiqueta comprada não há janela: nem pergunta à Easy Ship."""
    from app.services import marketplace_shipment_check as m

    cli = _FakeAmazonDBA(_dba("PendingSchedule"))
    deadlines: dict[int, datetime] = {}
    await m._amazon_shipped_for(cli, _fake_pending_order("702-1"), deadlines)
    assert deadlines == {999: _CORTE_14H}
    assert cli.easyship_calls == 0


@pytest.mark.asyncio
async def test_amazon_dba_venda_de_ontem_tambem_vale_14h(_easyship_limpo):
    from app.services import marketplace_shipment_check as m

    cli = _FakeAmazonDBA(_dba("PendingSchedule", compra="2026-10-26T20:00:00Z"))
    deadlines: dict[int, datetime] = {}
    await m._amazon_shipped_for(cli, _fake_pending_order("702-1"), deadlines)
    assert deadlines == {999: _CORTE_14H}


@pytest.mark.asyncio
async def test_amazon_dba_venda_depois_das_11h_e_hoje_14h_quando_a_amazon_diz_hoje(_easyship_limpo):
    """Antes (306219, 27/10): venda depois das 11:00 ia para "amanhã 14:00"
    mesmo com o LatestShipDate de hoje. Desde 02/12 (o dono): o dia é o da
    Amazon (corte dela é meio-dia) e a hora é 14:00 — hoje 14:00."""
    from app.services import marketplace_shipment_check as m

    cli = _FakeAmazonDBA(_dba("PendingSchedule", compra="2026-10-27T14:30:00Z"))  # 11:30
    deadlines: dict[int, datetime] = {}
    await m._amazon_shipped_for(cli, _fake_pending_order("702-1"), deadlines)
    assert deadlines == {999: _CORTE_14H}


@pytest.mark.asyncio
async def test_amazon_dba_pedido_311877_vendido_11h04_e_hoje_14h(_easyship_limpo):
    """702-1486176-0865033 (Bling 311877, kfa, 02/12/2026): vendido 11:04:05,
    LatestShipDate 02/12 23:59:59, etiqueta PendingDropOff e Easy Ship 403.
    A Amazon pedia "envie hoje"; o DaVinci punha 03/12 14:00. Agora: 02/12 14:00."""
    from app.services import marketplace_shipment_check as m

    payload = _dba("PendingDropOff", compra="2026-12-02T14:04:05Z")
    payload["latest_ship_date"] = "2026-12-03T02:59:59Z"
    cli = _FakeAmazonDBA(payload, negado=True)
    deadlines: dict[int, datetime] = {}
    await m._amazon_shipped_for(cli, _fake_pending_order("702-1"), deadlines)
    assert deadlines == {999: datetime(2026, 12, 2, 17, 0, tzinfo=UTC)}


@pytest.mark.asyncio
async def test_amazon_dba_depois_do_meio_dia_a_amazon_da_amanha_e_vale_amanha_14h(_easyship_limpo):
    """Venda 12:30 (depois do corte da Amazon): LatestShipDate de amanhã 23:59
    → amanhã 14:00. Quem decide o dia é a Amazon, não a hora da venda."""
    from app.services import marketplace_shipment_check as m

    payload = _dba("PendingSchedule", compra="2026-10-27T15:30:00Z")  # 12:30
    payload["latest_ship_date"] = "2026-10-29T02:59:59Z"  # 28/10 23:59
    cli = _FakeAmazonDBA(payload)
    deadlines: dict[int, datetime] = {}
    await m._amazon_shipped_for(cli, _fake_pending_order("702-1"), deadlines)
    assert deadlines == {999: datetime(2026, 10, 28, 17, 0, tzinfo=UTC)}


@pytest.mark.asyncio
async def test_amazon_dba_prazo_e_14h_do_dia_da_amazon_e_nunca_depois(_easyship_limpo):
    """Para qualquer LatestShipDate: 14:00 BRT do dia dele (domingo → segunda
    pelo _corte_14h), e nunca depois do LatestShipDate."""
    from app.services import marketplace_shipment_check as m

    latests = [
        datetime(2026, 12, 3, 2, 59, 59, tzinfo=UTC),  # qua 02/12 23:59
        datetime(2026, 12, 2, 13, 0, tzinfo=UTC),  # qua 02/12 10:00 (antes das 14:00)
        datetime(2026, 12, 4, 2, 59, 59, tzinfo=UTC),  # qui 03/12 23:59
        datetime(2026, 12, 6, 2, 59, 59, tzinfo=UTC),  # sáb 05/12 23:59
        datetime(2026, 12, 7, 2, 59, 59, tzinfo=UTC),  # dom 06/12 23:59
    ]
    for latest in latests:
        prazo = m._corte_dba(latest)
        assert prazo <= latest, (latest, prazo)
    assert m._corte_dba(latests[0]) == datetime(2026, 12, 2, 17, 0, tzinfo=UTC)
    assert m._corte_dba(latests[1]) == latests[1]  # 10:00 < 14:00: vale o da Amazon
    assert m._corte_dba(latests[3]) == datetime(2026, 12, 5, 17, 0, tzinfo=UTC)  # sáb 14:00
    assert m._corte_dba(latests[4]) == latests[4]  # domingo: 14:00 viraria segunda > Amazon


@pytest.mark.asyncio
async def test_amazon_dba_11h_em_ponto_ainda_e_hoje(_easyship_limpo):
    from app.services import marketplace_shipment_check as m

    cli = _FakeAmazonDBA(_dba("PendingSchedule", compra="2026-10-27T14:00:00Z"))
    deadlines: dict[int, datetime] = {}
    await m._amazon_shipped_for(cli, _fake_pending_order("702-1"), deadlines)
    assert deadlines == {999: _CORTE_14H}


@pytest.mark.asyncio
async def test_amazon_dba_sabado_com_prazo_de_sabado_e_sabado_14h(_easyship_limpo):
    """Antes ia para segunda 14:00 pela hora da venda. Agora o dia é o da Amazon
    (sábado) e a hora 14:00."""
    from app.services import marketplace_shipment_check as m

    payload = _dba("PendingSchedule", compra="2026-10-24T18:00:00Z")  # sáb 15:00
    payload["latest_ship_date"] = "2026-10-25T02:59:59Z"  # sáb 23:59
    cli = _FakeAmazonDBA(payload)
    deadlines: dict[int, datetime] = {}
    await m._amazon_shipped_for(cli, _fake_pending_order("702-1"), deadlines)
    assert deadlines == {999: datetime(2026, 10, 24, 17, 0, tzinfo=UTC)}  # sáb 14:00


@pytest.mark.asyncio
async def test_amazon_dba_sabado_com_prazo_de_segunda_vale_segunda_14h(_easyship_limpo):
    """Quando a Amazon dá segunda, vale segunda 14:00."""
    from app.services import marketplace_shipment_check as m

    payload = _dba("PendingSchedule", compra="2026-10-24T18:00:00Z")  # sáb 15:00
    payload["latest_ship_date"] = "2026-10-27T02:59:59Z"  # seg 23:59
    cli = _FakeAmazonDBA(payload)
    deadlines: dict[int, datetime] = {}
    await m._amazon_shipped_for(cli, _fake_pending_order("702-1"), deadlines)
    assert deadlines == {999: datetime(2026, 10, 26, 17, 0, tzinfo=UTC)}  # seg 14:00


@pytest.mark.asyncio
async def test_amazon_dba_sem_hora_da_venda_usa_dia_do_latest_ship(_easyship_limpo):
    from app.services import marketplace_shipment_check as m

    cli = _FakeAmazonDBA(_dba("PendingSchedule", compra=None))
    deadlines: dict[int, datetime] = {}
    await m._amazon_shipped_for(cli, _fake_pending_order("702-1"), deadlines)
    assert deadlines == {999: _CORTE_14H}


@pytest.mark.asyncio
async def test_amazon_dba_janela_da_etiqueta_vale_mesmo_depois_do_latest_ship(_easyship_limpo):
    """Etiqueta de venda das 12:00 agendada pra amanhã: a janela manda."""
    from app.services import marketplace_shipment_check as m

    cli = _FakeAmazonDBA(
        _dba("PendingPickUp", compra="2026-10-27T15:00:00Z"),
        janela="2026-10-28T17:00:00Z",
    )
    deadlines: dict[int, datetime] = {}
    await m._amazon_shipped_for(cli, _fake_pending_order("702-1"), deadlines)
    assert deadlines == {999: datetime(2026, 10, 28, 17, 0, tzinfo=UTC)}


@pytest.mark.asyncio
async def test_amazon_envio_proprio_e_dba_que_saiu_mantem_latest_ship(_easyship_limpo):
    from app.services import marketplace_shipment_check as m

    latest = datetime(2026, 10, 28, 2, 59, 59, tzinfo=UTC)
    for easy in (None, "PickedUp"):
        cli = _FakeAmazonDBA(_dba(easy) | {"order_status": "Shipped"})
        deadlines: dict[int, datetime] = {}
        await m._amazon_shipped_for(cli, _fake_pending_order("702-1"), deadlines)
        assert deadlines == {999: latest}, easy
        assert cli.easyship_calls == 0


# ---- Amazon: EasyShip manda mais que o order_status ----


def _amazon_cli(order_status: str, easyship: str | None):
    """Payload da SP-API no formato que `_amazon_shipped_for` consome."""
    return _FakeAmazonClient({
        "order_status": order_status,
        "easyship_status": easyship,
        "last_update_date": "2026-09-04T13:00:00Z",
    })


@pytest.mark.asyncio
async def test_amazon_pending_dropoff_nao_conta_como_enviado():
    """Eduardo 04/09: "ele ta jogando todos os pedidos para em andamento antes
    de ser enviado realmente". A Amazon marca order_status=Shipped quando a NF
    sai; em PendingDropOff o pacote ainda está AQUI esperando alguém levar ao
    ponto de entrega. Eram 3 pedidos marcados como enviados sem ter saído
    (294343, 294149, 293599) — a checagem antiga só barrava PendingPickUp."""
    from app.services import marketplace_shipment_check as m

    for parado in ("PendingDropOff", "PendingPickUp", "LabelCanceled"):
        cli = _amazon_cli("Shipped", parado)
        assert await m._amazon_shipped_for(cli, _fake_order("701-0000000-0000000")) is None, parado


@pytest.mark.asyncio
async def test_amazon_estados_que_confirmam_a_saida():
    from app.services import marketplace_shipment_check as m

    for saiu in ("PickedUp", "DroppedOff", "OutForDelivery", "Delivered", "RejectedByBuyer"):
        cli = _amazon_cli("Shipped", saiu)
        res = await m._amazon_shipped_for(cli, _fake_order("701-0000000-0000000"))
        assert res == (999, date(2026, 9, 4)), saiu


@pytest.mark.asyncio
async def test_amazon_estado_desconhecido_nao_conta_como_enviado():
    """Lista de INCLUSÃO: estado novo da Amazon não pode virar envio sozinho —
    melhor o pedido esperar do que constar enviado sem ter saído."""
    from app.services import marketplace_shipment_check as m

    cli = _amazon_cli("Shipped", "EstadoQueAAmazonInventouAmanha")
    assert await m._amazon_shipped_for(cli, _fake_order("701-0000000-0000000")) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("vazio", [None, "", "   "])
@pytest.mark.parametrize("canal", [None, "", "MFN", "UNKNOWN"])
async def test_amazon_sem_easyship_nao_confirma_envio(vazio, canal):
    """296762: Shipped sem EasyShip não provava que o pacote tinha saído."""
    from app.services import marketplace_shipment_check as m

    cli = _amazon_cli("Shipped", vazio)
    cli.payload["fulfillment_channel"] = canal
    assert await m._amazon_shipped_for(cli, _fake_order("701-3967231-6921832")) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("easyship", [None, "", "PickedUp"])
async def test_amazon_afn_explicito_confirma_envio(easyship):
    from app.services import marketplace_shipment_check as m

    cli = _amazon_cli("Shipped", easyship)
    cli.payload["fulfillment_channel"] = "AFN"
    assert await m._amazon_shipped_for(cli, _fake_order("701-0000000-0000000")) == (
        999, date(2026, 9, 4),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("easyship", ["PendingDropOff", "PendingPickUp", "UNKNOWN"])
async def test_amazon_afn_nao_ignora_easyship_contraditorio(easyship):
    from app.services import marketplace_shipment_check as m

    cli = _amazon_cli("Shipped", easyship)
    cli.payload["fulfillment_channel"] = "AFN"
    assert await m._amazon_shipped_for(cli, _fake_order("701-0000000-0000000")) is None


@pytest.mark.asyncio
async def test_amazon_unshipped_nao_confirma_envio():
    from app.services import marketplace_shipment_check as m

    cli = _amazon_cli("Unshipped", "PickedUp")
    assert await m._amazon_shipped_for(cli, _fake_order("701-0000000-0000000")) is None


# ---- financeiro Amazon na hora do envio ---------------------------------------


@pytest.mark.asyncio
async def test_envio_amazon_enfileira_financeiro(monkeypatch):
    """A Amazon só publica as taxas depois que o pedido sai; quem descobre o
    envio (este job) já pede o financeiro — senão a Margem espera dias pela
    esteira de retry (Eduardo 08/09, kia 294149/294343 presos)."""
    from app import worker_pool
    from app.services import marketplace_shipment_check as svc

    enfileirados: list[tuple] = []

    class _Pool:
        async def enqueue_job(self, fn, *args):
            enfileirados.append((fn, *args))

    async def _pool():
        return _Pool()

    monkeypatch.setattr(worker_pool, "get_arq_financials_pool", _pool)
    await svc._enfileirar_financeiro_amazon(26783497989)
    assert enfileirados == [("sync_marketplace_financials_for_order_run", 26783497989, "shipped")]


@pytest.mark.asyncio
async def test_envio_amazon_fila_fora_do_ar_nao_derruba(monkeypatch):
    from app import worker_pool
    from app.services import marketplace_shipment_check as svc

    async def _boom():
        raise RuntimeError("redis fora do ar")

    monkeypatch.setattr(worker_pool, "get_arq_financials_pool", _boom)
    await svc._enfileirar_financeiro_amazon(1)  # não levanta
