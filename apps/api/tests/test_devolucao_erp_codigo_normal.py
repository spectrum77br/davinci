"""10/12/2026 (dia da troca do estoque): a peça que volta no código do próprio pedido (não z)
também entra no Estoque do ERP.

Até aqui só o z entrava. Com o Físico pelos pedidos ligado a venda sai do ERP; a volta não entrava
e o ERP ficava 1 abaixo a cada devolução (o pedido seguinte do código ficava segurado sem saldo).
No código normal entra a quantidade inteira, sem olhar o saldo do Bling; o estorno tira a mesma
quantidade. O ERP é o de verdade (SQLite, atrás do portão como na produção); o Bling e o Redis são
de mentira.
"""

from __future__ import annotations

import json
from urllib.parse import urlsplit

import httpx
import pytest

import app.redis_client as rc
from app.config import get_settings
from app.erp_local.api import create_app
from app.services import devolucao_erp

pytestmark = pytest.mark.asyncio

G = "20261210T090000-teste1"


class _Redis(dict):
    """O hash das pendências da Devolução; `gravados` = cada hset (campo, operação)."""

    def __init__(self):
        super().__init__()
        self.gravados: list[tuple[str, dict]] = []

    async def get(self, _chave):
        return None

    async def hset(self, _chave, campo, valor):
        self[campo] = valor
        self.gravados.append((campo, json.loads(valor)))

    async def hgetall(self, _chave):
        return dict(self)

    async def hdel(self, _chave, campo):
        self.pop(campo, None)

    def op(self, campo: str) -> dict:
        return json.loads(self[campo])


@pytest.fixture
def redis(monkeypatch):
    falso = _Redis()
    monkeypatch.setattr(rc, "redis", falso)
    return falso


class _Bling:
    """O saldo de cada código no Bling e os códigos que foram lidos lá."""

    def __init__(self):
        self.saldos: dict[str, int] = {}
        self.lidos: list[str] = []


@pytest.fixture
def bling(monkeypatch):
    falso = _Bling()

    async def _no_bling(sku):
        falso.lidos.append(sku)
        return falso.saldos.get(sku, 0)

    monkeypatch.setattr(devolucao_erp, "_no_bling", _no_bling)
    return falso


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


def _produto(erp, sku, fisico=0, reservado=0):
    """O produto no ERP com o Físico e, pela correção, o Reservado de um pedido."""
    erp.command(f"{sku}-p", "product.create", {"sku": sku, "name": "Produto " + sku})
    if fisico:
        entrada = {"sku": sku, "type": "E", "quantity": fisico, "note": None}
        erp.command(f"{sku}-e", "stock.own.post", entrada)
    if reservado:
        erp.command(
            f"m540:{G}:{sku}:77",
            "stock.reserva.correcao",
            {
                "sku": sku,
                "bling_id": 77,
                "numero": "313000",
                "quantidade": str(reservado),
                "gravacao": G,
                "nasceu_troca": "partida: Em aberto",
            },
        )


def _reserva_ligada(erp):
    with erp.connection() as db:
        db.execute(
            "UPDATE reserva_pedidos_meta SET estado='ligada',gravacao=?,"
            "mudou_em='2026-12-10T09:00:00Z',mudou_por='teste' WHERE id=1",
            (G,),
        )


def _saldo(erp, sku):
    with erp.connection() as db:
        fisico, reservado = erp.balance(db, sku, "geral")[:2]
    return int(fisico), int(reservado)


def _existe(erp, sku):
    with erp.connection() as db:
        return bool(db.execute("SELECT 1 FROM products WHERE sku=?", (sku,)).fetchone())


async def test_a_volta_no_codigo_do_pedido_entra_inteira_sem_olhar_o_bling(erp, redis, bling):
    """O Bling já pode estar abaixo do ERP (entrada feita só no Estoque do DaVinci): entra igual."""
    _produto(erp, "dg053.ci", 5)
    bling.saldos["dg053.ci"] = 1
    await devolucao_erp.entrada("DG053.ci", 2, "Devolução pedido 313001")
    assert _saldo(erp, "dg053.ci") == (7, 0)
    assert dict(redis) == {}, "nada fica guardado"
    assert bling.lidos == [], "o saldo do Bling não é a régua do código normal"
    with erp.connection() as db:
        lancados = db.execute(
            "SELECT COUNT(*) FROM events WHERE kind='stock.own.post' AND payload LIKE ?",
            ("%pedido 313001%",),
        ).fetchone()[0]
    assert lancados == 1, "um lançamento, com a observação da devolução"


async def test_a_mesma_operacao_repetida_entra_uma_vez_so(erp, redis, bling):
    """A resposta do ERP se perdeu e o worker repetiu: a chave é a mesma."""
    _produto(erp, "a001.pi", 1)
    campo = "a001.pi:entrada:0123456789abcdef"
    op = {"quantidade": 1, "observacao": "Devolução pedido 313002", "custo": None}
    await devolucao_erp._fazer(campo, op)
    await devolucao_erp._fazer(campo, op)
    assert _saldo(erp, "a001.pi") == (2, 0)


async def test_o_codigo_que_o_erp_nao_tem_nao_nasce_pela_devolucao(erp, redis, bling):
    await devolucao_erp.entrada("x022.ci", 1, "Devolução pedido 313003", custo=10.0)
    assert not _existe(erp, "x022.ci"), "só o z nasce pela Devolução"
    assert dict(redis) == {}, "não fica tentando para sempre"


async def test_o_codigo_que_e_kit_no_erp_fica_de_fora(erp, redis, bling):
    _produto(erp, "a075", 4)
    erp.command(
        "kit-p",
        "product.create",
        {
            "sku": "a075+a076",
            "name": "Kit",
            "kind": "kit",
            "components": [{"sku": "a075", "quantity": 1}],
        },
    )
    await devolucao_erp.entrada("a075+a076", 1, "Devolução pedido 313004")
    assert _saldo(erp, "a075") == (4, 0)
    assert dict(redis) == {}


async def test_o_estorno_tira_a_mesma_quantidade(erp, redis, bling):
    _produto(erp, "b059.20", 3)
    await devolucao_erp.saida("b059.20", 1, "Estorno devolução pedido 313005")
    assert _saldo(erp, "b059.20") == (2, 0)
    assert dict(redis) == {} and bling.lidos == []


async def test_o_estorno_da_entrada_que_nao_chegou_ao_erp_nao_fica_preso(erp, redis, bling):
    """A devolução de antes de 10/12 entrou só no Bling: no ERP não há a unidade para tirar."""
    _produto(erp, "uaf001m1.110")
    _reserva_ligada(erp)
    await devolucao_erp.saida("uaf001m1.110", 1, "Estorno devolução pedido 313006")
    assert _saldo(erp, "uaf001m1.110") == (0, 0)
    assert dict(redis) == {} and await devolucao_erp.esperando_reserva() == 0


async def test_o_estorno_da_unidade_reservada_espera_a_reserva_sair(erp, redis, bling):
    _produto(erp, "a003.pi", 1, reservado=1)
    _reserva_ligada(erp)
    await devolucao_erp.saida("a003.pi", 1, "Estorno devolução pedido 313007")
    (campo,) = redis
    assert campo.startswith("a003.pi:saida:") and redis.op(campo)["esperando_reserva"]
    assert _saldo(erp, "a003.pi") == (1, 1), "a saída não foi feita"
    assert await devolucao_erp.esperando_reserva() == 1


async def test_a_entrada_com_resposta_incerta_do_bling_nao_lanca_no_codigo_normal(
    erp, redis, bling
):
    _produto(erp, "a004.pi", 1)
    bling.saldos["a004.pi"] = 9
    await devolucao_erp.entrada("a004.pi", 1, "Correção", espera=600)
    assert redis.gravados == [] and _saldo(erp, "a004.pi") == (1, 0)


async def test_com_o_erp_fora_do_ar_a_entrada_fica_guardada_e_o_worker_completa(
    erp, redis, bling, monkeypatch
):
    _produto(erp, "b013.12", 2)
    de_verdade = devolucao_erp._TRANSPORTE_ERP

    def _fora(request):
        raise httpx.ConnectError("fora do ar", request=request)

    monkeypatch.setattr(devolucao_erp, "_TRANSPORTE_ERP", httpx.MockTransport(_fora))
    await devolucao_erp.entrada("b013.12", 1, "Devolução pedido 313008")
    assert len(redis) == 1 and _saldo(erp, "b013.12") == (2, 0)

    monkeypatch.setattr(devolucao_erp, "_TRANSPORTE_ERP", de_verdade)
    assert await devolucao_erp.completar_pendentes() == 1
    assert _saldo(erp, "b013.12") == (3, 0) and dict(redis) == {}


async def test_com_o_erp_no_lugar_do_bling_nada_e_lancado_aqui(erp, redis, bling, monkeypatch):
    """No dia em que o ERP responde no lugar do Bling, a entrada do Bling já é a do ERP."""
    _produto(erp, "b070.20", 1)
    monkeypatch.setattr(get_settings(), "bling_api_base", "http://erp:8765/bling")
    await devolucao_erp.entrada("b070.20", 1, "Devolução pedido 313009")
    await devolucao_erp.saida("b070.20", 1, "Estorno devolução pedido 313009")
    assert redis.gravados == [] and _saldo(erp, "b070.20") == (1, 0)


async def test_o_z_continua_na_direcao_do_saldo_do_bling(erp, redis, bling):
    """A regra do z não mudou: o ERP anda até o saldo do Bling, sem passar dele."""
    _produto(erp, "z2950", 1)
    bling.saldos["z2950"] = 1  # a unidade que voltou já é a que o ERP conta
    await devolucao_erp.entrada("z2950", 1, "Devolução pedido 313010")
    assert _saldo(erp, "z2950") == (1, 0) and bling.lidos == ["z2950"]

    bling.saldos["z2950"] = 3
    await devolucao_erp.entrada("z2950", 5, "Devolução pedido 313011")
    assert _saldo(erp, "z2950") == (3, 0)
