"""M-540 (06/12/2026, D22): o estorno da Devolução (a saída do z no ERP) recusado por saldo porque a
unidade está reservada pelos pedidos espera a reserva sair, em vez de ser descartado.

O ERP é o de verdade (SQLite, atrás do portão como na produção); o Bling e o Redis são de mentira.
Com a chave desligada, tudo como antes (o 409 "saldo" é descartado); "idempotency_conflict", sempre.
"""

from __future__ import annotations

import json
import time
from urllib.parse import urlsplit

import httpx
import pytest

import app.redis_client as rc
from app.config import get_settings
from app.erp_local.api import create_app
from app.services import devolucao_erp

pytestmark = pytest.mark.asyncio

G = "20261207T090000-teste1"


class _Redis(dict):
    """O hash das pendências da Devolução; `gravados` = cada hset (campo, operação)."""

    def __init__(self):
        super().__init__()
        self.gravados: list[tuple[str, dict]] = []
        self.chaves: dict[str, str] = {}  # as chaves simples (a última chave vista da M-540)

    async def get(self, chave):
        return self.chaves.get(chave)

    async def hset(self, _chave, campo, valor):
        self[campo] = valor
        self.gravados.append((campo, json.loads(valor)))

    async def hgetall(self, _chave):
        return dict(self)

    async def hdel(self, _chave, campo):
        self.pop(campo, None)

    def op(self, campo: str) -> dict:
        return json.loads(self[campo])

    def vencer(self, campo: str) -> None:
        """O relógio andou 1 h: a pendência já pode ser tentada."""
        op = self.op(campo)
        op["a_partir_de"] = 0
        self[campo] = json.dumps(op)


@pytest.fixture
def redis(monkeypatch):
    falso = _Redis()
    monkeypatch.setattr(rc, "redis", falso)
    return falso


@pytest.fixture
def bling(monkeypatch):
    """O saldo no Bling de cada código (a devolução já tirou a unidade de lá)."""
    saldos: dict[str, int] = {}

    async def _no_bling(sku):
        return saldos.get(sku, 0)

    monkeypatch.setattr(devolucao_erp, "_no_bling", _no_bling)
    return saldos


@pytest.fixture
def erp(tmp_path, monkeypatch):
    monkeypatch.setenv("ERP_ALLOWED_HOSTS", urlsplit(get_settings().erp_interno_url).hostname or "")
    monkeypatch.setenv("ERP_TRUST_PROXY", "1")
    monkeypatch.setenv("ERP_ESTOQUE_PONTE", "0")
    app = create_app(tmp_path / "erp.sqlite3")
    base = app.state.erp
    base.command("seed", "demo.seed", {})
    monkeypatch.setattr(devolucao_erp, "_TRANSPORTE_ERP", httpx.ASGITransport(app=app))
    return base


def _z(erp, sku, fisico, reservado=0):
    """O z no ERP com o Estoque e, pela correção (chave desligada), o Reservado de um pedido."""
    erp.command(f"{sku}-p", "product.create", {"sku": sku, "name": "Devolução " + sku})
    entrada = {"sku": sku, "type": "E", "quantity": fisico, "note": None}
    erp.command(f"{sku}-e", "stock.own.post", entrada)
    if reservado:
        erp.command(
            f"m540:{G}:{sku}:77",
            "stock.reserva.correcao",
            {
                "sku": sku,
                "bling_id": 77,
                "numero": "312635",
                "quantidade": str(reservado),
                "gravacao": G,
                "nasceu_troca": "partida: Em aberto",
            },
        )


def _chave(erp, estado):
    with erp.connection() as db:
        db.execute(
            "UPDATE reserva_pedidos_meta SET estado=?,gravacao=?,mudou_em='2026-12-07T09:00:00Z',"
            "mudou_por='teste' WHERE id=1",
            (estado, G),
        )


def _saldo(erp, sku):
    with erp.connection() as db:
        fisico, reservado = erp.balance(db, sku, "geral")[:2]
    return int(fisico), int(reservado)


@pytest.mark.parametrize("estado", ["ligada", "pausada"])
async def test_com_a_reserva_ligada_o_estorno_espera_a_reserva_sair(erp, redis, bling, estado):
    _z(erp, "z2900", 1, reservado=1)
    _chave(erp, estado)
    antes = time.time()
    await devolucao_erp.saida("z2900", 1, "Estorno da devolução 1")

    (campo,) = redis
    op = redis.op(campo)
    assert campo.startswith("z2900:saida:")
    assert antes <= op["esperando_reserva"] <= time.time()
    assert op["a_partir_de"] >= antes + devolucao_erp.ESPERA_RESERVA
    assert _saldo(erp, "z2900") == (1, 1), "a saída não foi feita"
    assert await devolucao_erp.esperando_reserva() == 1

    # O worker (a cada 2 min) não tenta antes da 1 h.
    gravados = len(redis.gravados)
    assert await devolucao_erp.completar_pendentes() == 0
    assert len(redis.gravados) == gravados and redis.op(campo) == op

    # Venceu a 1 h e a reserva continua: espera mais 1 h, com o "desde quando" de antes.
    redis.vencer(campo)
    assert await devolucao_erp.completar_pendentes() == 0
    de_novo = redis.op(campo)
    assert de_novo["esperando_reserva"] == op["esperando_reserva"]
    assert de_novo["a_partir_de"] >= time.time() + devolucao_erp.ESPERA_RESERVA - 5
    assert _saldo(erp, "z2900") == (1, 1)

    # A reserva saiu (o pedido andou): na tentativa seguinte, a saída é feita e a pendência some.
    _chave(erp, "desligada")
    erp.command(
        f"m540:{G}:z2900:zera",
        "stock.reserva.ajuste",
        {"sku": "z2900", "alvo": "0", "motivo": "teste: a reserva saiu", "gravacao": G},
    )
    _chave(erp, estado)
    redis.vencer(campo)
    assert await devolucao_erp.completar_pendentes() == 1
    assert _saldo(erp, "z2900") == (0, 0)
    assert dict(redis) == {} and await devolucao_erp.esperando_reserva() == 0


async def test_a_quantidade_e_recalculada_na_tentativa_seguinte(erp, redis, bling):
    """Enquanto espera, o Bling e o ERP podem ter andado: tira só o que ainda sobra no ERP."""
    _z(erp, "z2903", 2, reservado=2)
    _chave(erp, "ligada")
    await devolucao_erp.saida("z2903", 2, "Estorno da devolução 3")
    (campo,) = redis
    _chave(erp, "desligada")
    erp.command(
        f"m540:{G}:z2903:zera",
        "stock.reserva.ajuste",
        {"sku": "z2903", "alvo": "0", "motivo": "teste: a reserva saiu", "gravacao": G},
    )
    _chave(erp, "ligada")
    bling["z2903"] = 1  # uma unidade voltou ao Bling enquanto esperava
    redis.vencer(campo)
    assert await devolucao_erp.completar_pendentes() == 1
    assert _saldo(erp, "z2903") == (1, 0)


async def test_com_a_chave_desligada_o_409_saldo_e_descartado_como_antes(erp, redis, bling):
    _z(erp, "z2901", 1, reservado=1)  # o Reservado antigo (do espelho, por exemplo)
    await devolucao_erp.saida("z2901", 1, "Estorno da devolução 2")
    assert dict(redis) == {}
    assert all("esperando_reserva" not in op for _c, op in redis.gravados)
    assert _saldo(erp, "z2901") == (1, 1)
    assert await devolucao_erp.esperando_reserva() == 0


async def test_erp_sem_a_rota_da_m540_descarta_como_antes(erp, redis, bling, monkeypatch):
    """Uma imagem do ERP de antes da M-540 (sem a rota do resumo) não deixa a pendência presa."""
    _z(erp, "z2904", 1, reservado=1)
    _chave(erp, "ligada")
    from app.services import reserva_pedidos_alerta

    async def _sem_rota(_erp):
        return None

    monkeypatch.setattr(reserva_pedidos_alerta, "chave_no_erp", _sem_rota)
    await devolucao_erp.saida("z2904", 1, "Estorno da devolução 4")
    assert dict(redis) == {}
    assert _saldo(erp, "z2904") == (1, 1)


@pytest.mark.parametrize(
    ("ultima", "espera"),
    [("ligada", True), ("pausada", True), ("desligada", False), (None, False)],
)
async def test_sem_resposta_na_leitura_da_chave_vale_a_ultima_vista(
    erp, redis, bling, monkeypatch, ultima, espera
):
    """Revisão (06/12): o ERP recusa a saída por saldo e a leitura da chave cai (rede ou tempo).
    Vale a última chave vista (Redis, lida a cada 10 min): ligada ou pausada, espera; desligada ou
    nenhuma, descarta como antes da M-540. E a pendência seguinte não fica para depois."""
    from app.services import reserva_pedidos_alerta

    async def _caiu(_erp):
        raise httpx.ReadTimeout("sem resposta")

    monkeypatch.setattr(reserva_pedidos_alerta, "chave_no_erp", _caiu)
    if ultima:
        redis.chaves[reserva_pedidos_alerta.CHAVE_REDIS] = ultima
    _z(erp, "z2906", 1, reservado=1)
    _z(erp, "z2907", 1)
    bling["z2907"] = 2  # a devolução seguinte já está no Bling: a entrada no ERP
    saida = {"quantidade": 1, "observacao": "Estorno da devolução 6", "a_partir_de": 0}
    entrada = {"quantidade": 1, "observacao": "Devolução 7", "custo": None, "a_partir_de": 0}
    redis["z2906:saida:a"] = json.dumps(saida)
    redis["z2907:entrada:b"] = json.dumps(entrada)
    assert await devolucao_erp.completar_pendentes() == (1 if espera else 2)
    assert _saldo(erp, "z2906") == (1, 1) and _saldo(erp, "z2907") == (2, 0)
    if espera:
        assert list(redis) == ["z2906:saida:a"]
        assert redis.op("z2906:saida:a")["esperando_reserva"]
    else:
        assert dict(redis) == {}


async def test_idempotency_conflict_e_descartado_mesmo_com_a_chave_ligada(erp, redis, bling):
    _z(erp, "z2902", 3)
    bling["z2902"] = 1
    _chave(erp, "ligada")
    campo = "z2902:saida:fixo"
    # A mesma chave da operação já usada com outros dados.
    async with devolucao_erp._erp() as cliente:
        r = await cliente.post(
            "/api/erp-local/estoque/saidas",
            headers={"Idempotency-Key": f"devolucao:{campo}"},
            json={"sku": "z2902", "quantidade": 1, "observacao": "outra"},
        )
    assert r.status_code == 200, r.text
    redis[campo] = json.dumps({"quantidade": 1, "observacao": "Estorno", "a_partir_de": 0})
    assert await devolucao_erp.completar_pendentes() == 1
    assert dict(redis) == {} and redis.gravados == []
    assert _saldo(erp, "z2902") == (2, 0)


async def test_a_entrada_nunca_espera_a_reserva(erp, redis, bling):
    """Só a saída espera: a entrada não é recusada por saldo."""
    _z(erp, "z2905", 1, reservado=1)
    _chave(erp, "ligada")
    bling["z2905"] = 2
    await devolucao_erp.entrada("z2905", 1, "Devolução 5")
    assert dict(redis) == {}
    assert _saldo(erp, "z2905") == (2, 1)
