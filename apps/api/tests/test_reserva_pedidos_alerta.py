"""M-540 (06/12/2026): o aviso das 08:15 da reserva pelos pedidos (services/reserva_pedidos_alerta).

O ERP é o de verdade (SQLite, atrás do portão como na produção), com o resumo do dia montado pela
função do próprio ERP (`relatorio_do_dia`); o Redis é de mentira; o sino é o de verdade (Postgres).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from urllib.parse import urlsplit

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import app.redis_client as rc
from app.config import get_settings
from app.erp_local import reserva_pedidos as rp
from app.erp_local.api import create_app
from app.models import Alert, AlertSeverity
from app.models.alert import ESCOPO_ADM
from app.services import devolucao_erp
from app.services import reserva_pedidos_alerta as svc

DIA = "2026-12-07"
G = "20261207T090000-teste1"
AS_0815 = datetime(2026, 12, 7, 11, 15, tzinfo=UTC)


class _Redis(dict):
    """O Redis de mentira: as chaves simples e o hash das pendências da Devolução."""

    def __init__(self):
        super().__init__()
        self.pendentes: dict[str, str] = {}

    async def get(self, chave):
        return self.get_(chave)

    def get_(self, chave):
        return dict.get(self, chave)

    async def set(self, chave, valor):
        self[chave] = valor

    async def hset(self, _chave, campo, valor):
        self.pendentes[campo] = valor

    async def hgetall(self, _chave):
        return dict(self.pendentes)

    async def hdel(self, _chave, campo):
        self.pendentes.pop(campo, None)


@pytest.fixture
def redis(monkeypatch):
    falso = _Redis()
    monkeypatch.setattr(rc, "redis", falso)
    return falso


@pytest.fixture
def erp(tmp_path, monkeypatch):
    monkeypatch.setenv("ERP_ALLOWED_HOSTS", urlsplit(get_settings().erp_interno_url).hostname or "")
    monkeypatch.setenv("ERP_TRUST_PROXY", "1")
    monkeypatch.setenv("ERP_ESTOQUE_PONTE", "0")
    app = create_app(tmp_path / "erp.sqlite3")
    base = app.state.erp
    base.command("seed", "demo.seed", {})
    monkeypatch.setattr(svc, "_TRANSPORTE_ERP", httpx.ASGITransport(app=app))
    return base


def _ligar(erp, estado="ligada"):
    with erp.connection() as db:
        db.execute(
            "UPDATE reserva_pedidos_meta SET estado=?,gravacao=?,mudou_em=?,mudou_por='teste' "
            "WHERE id=1",
            (estado, G, "2026-12-07T09:00:00+00:00"),
        )
        db.execute(
            "INSERT OR IGNORE INTO reserva_pedidos_copia_m540(gravacao,feito_em,quem,estado,"
            "calculo,antes,alvo) VALUES (?,?,'teste','gravada','{}',?,'{}')",
            (G, "2026-12-07T09:00:00+00:00", json.dumps({"a1": ["1", "0"]})),
        )


def _resumo_do_dia(erp, tmp_path, estado="ligada"):
    """Um pedido em Em aberto que reserva 2 a1 (com 1 no Estoque: Disponível −1) e um código que
    não existe, gravado pela correção; depois a chave liga e o ERP monta o resumo das 07:50."""
    erp.command("a1", "product.create", {"sku": "a1", "name": "Peça a1"})
    erp.command("a1-e", "stock.own.post", {"sku": "a1", "type": "E", "quantity": 1, "note": None})
    erp.command(
        f"m540:{G}:a1:77",
        "stock.reserva.correcao",
        {
            "sku": "a1",
            "bling_id": 77,
            "numero": "312635",
            "quantidade": "2",
            "gravacao": G,
            "nasceu_troca": "partida: Em aberto",
        },
    )
    itens = [
        {"codigo": "a1", "quantidade": "2", "resultado": "pecas", "tipo": "simples",
         "pecas": [{"sku": "a1", "quantidade": "2"}]},
        {"codigo": "a043.us", "quantidade": "1", "resultado": "nao_encontrado", "dica": None},
    ]  # fmt: skip
    with erp.connection() as db:
        db.execute(
            "INSERT INTO reserva_pedidos(bling_id,numero,estado,versao,situacao,itens,"
            "atualizado_em) VALUES (77,'312635','viva',1,'6',?,?)",
            (json.dumps(itens), "2026-12-07T09:00:00+00:00"),
        )
        db.execute("INSERT INTO reserva_pedidos_pecas VALUES (77,'a1','2')")
    _ligar(erp, estado)
    rp.relatorio_do_dia(erp, DIA, agora=datetime(2026, 12, 7, 10, 55, tzinfo=UTC), pasta=tmp_path)


async def _alertas(db: AsyncSession, chave: str) -> list[Alert]:
    return list((await db.execute(select(Alert).where(Alert.dedupe_key == chave))).scalars())


# ================================================================ o resumo do dia


@pytest.mark.asyncio
async def test_resumo_do_dia_vai_ao_sino_uma_vez_com_as_listas(db, erp, redis, tmp_path):
    _resumo_do_dia(erp, tmp_path)
    assert (await svc.alerta_diario(AS_0815))["resultado"] == "avisou"
    (a,) = await _alertas(db, f"m540_reserva:{DIA}")
    assert a.title == (
        "Reserva pelos pedidos (ERP) 07/12: Reservado 0 → 2, 1 produtos mudaram, "
        "1 com Disponível negativo, 1 códigos não encontrados"
    )
    assert a.escopo == ESCOPO_ADM and a.severity == AlertSeverity.WARNING
    linhas = a.message.split("\n")
    assert linhas[0] == (
        "Reservado: 0 (antes da correção) → 2 agora, 1 pedido, 2 unidades nas peças."
    )
    for esperado in (
        "Pedidos que reservam: Em aberto 1 (3 un.).",
        "Produtos que mudaram (1), as maiores diferenças: a1 0 → 2 (+2).",
        "Disponível negativo: a1 (Estoque 1, Reservado 2, Disponível -1).",
        "Códigos não encontrados: a043.us (pedidos 312635; 1 un.).",
        "Relatório completo no ERP: reserva-pedidos-2026-12-07.json (pasta do banco do ERP).",
    ):
        assert esperado in linhas, (esperado, linhas)
    assert "<" not in a.message, "o sino não lê HTML"
    assert a.payload["chave"] == "ligada" and a.payload["gravacao"] == G
    assert a.payload["disponivel_negativo"][0]["codigo"] == "a1"
    assert "foto" not in a.payload and a.payload["estornos_esperando"] == 0
    assert redis.get_(svc.CHAVE_REDIS) == "ligada"
    # O cron de novo no mesmo dia (ou o worker reiniciado): um alerta só.
    await svc.alerta_diario(AS_0815)
    assert len(await _alertas(db, f"m540_reserva:{DIA}")) == 1


@pytest.mark.asyncio
async def test_resumo_conta_os_estornos_de_devolucao_esperando_a_reserva(db, erp, redis, tmp_path):
    _resumo_do_dia(erp, tmp_path, estado="pausada")
    redis.pendentes["z2900:saida:abc"] = json.dumps(
        {"quantidade": 1, "observacao": "x", "a_partir_de": 0, "esperando_reserva": 1.0}
    )
    redis.pendentes["z2901:entrada:def"] = json.dumps(
        {"quantidade": 1, "observacao": "y", "a_partir_de": 0}
    )
    assert await devolucao_erp.esperando_reserva() == 1
    await svc.alerta_diario(AS_0815)
    (a,) = await _alertas(db, f"m540_reserva:{DIA}")
    assert a.title.endswith(
        "motor pausado desde 2026-12-07T09:00:00+00:00, "
        "1 estornos de devolução esperando a reserva sair"
    )
    assert "Estornos de devolução esperando a reserva sair: 1." in a.message.split("\n")
    assert "Motor pausado desde 07/12 06:00." in a.message.split("\n")
    assert a.payload["estornos_esperando"] == 1 and a.payload["chave"] == "pausada"
    assert redis.get_(svc.CHAVE_REDIS) == "pausada"


@pytest.mark.asyncio
async def test_sem_problema_o_aviso_e_so_informativo(db, erp, redis, tmp_path):
    erp.command("a1", "product.create", {"sku": "a1", "name": "Peça a1"})
    _ligar(erp)
    rp.relatorio_do_dia(erp, DIA, agora=datetime(2026, 12, 7, 10, 55, tzinfo=UTC), pasta=tmp_path)
    await svc.alerta_diario(AS_0815)
    (a,) = await _alertas(db, f"m540_reserva:{DIA}")
    assert a.severity == AlertSeverity.INFO
    assert a.message.split("\n")[0].startswith("Reservado: 0 (antes da correção) → 0 agora")


def test_a_mensagem_leva_as_20_maiores_diferencas_e_10_das_outras_listas():
    """Revisão (06/12): o dono pediu as "20 maiores diferenças" (bruto_540): vão as 20 no sino; as
    outras listas seguem com 10 e "e mais N"."""
    maiores = [
        {"codigo": f"c{i:02}", "antes": "0", "depois": str(30 - i), "diferenca": str(30 - i)}
        for i in range(rp.MAIORES)
    ]
    nao = [{"codigo": f"x{i:02}", "pedidos": ["1"], "unidades": "1"} for i in range(15)]
    texto = svc._mensagem(
        {"maiores": maiores, "mudaram_total": 30, "nao_encontrados": nao, "dia": DIA}, 0
    )
    (linha,) = [x for x in texto.split("\n") if x.startswith("Produtos que mudaram")]
    assert linha.count(" → ") == 20 and "c19 0 → 11 (+11)" in linha
    assert linha.endswith("; e mais 10.")
    (linha,) = [x for x in texto.split("\n") if x.startswith("Códigos não encontrados")]
    assert linha.count("(pedidos") == 10 and linha.endswith("; e mais 5.")


# ================================================================ quando NÃO avisa / "não saiu"


@pytest.mark.asyncio
async def test_chave_desligada_nao_avisa_e_guarda_a_chave(db, erp, redis):
    resultado = await svc.alerta_diario(AS_0815)
    assert (resultado["resultado"], resultado["chave"]) == ("desligada", "desligada")
    assert redis.get_(svc.CHAVE_REDIS) == "desligada"
    assert await db.scalar(select(Alert.id).where(Alert.dedupe_key.like("m540%"))) is None


@pytest.mark.asyncio
async def test_chave_ligada_sem_o_resumo_do_dia_avisa_que_nao_saiu(db, erp, redis):
    _ligar(erp)
    assert (await svc.alerta_diario(AS_0815))["resultado"] == "faltou"
    (a,) = await _alertas(db, f"m540_reserva_falta:{DIA}")
    assert a.title == "Reserva pelos pedidos (ERP) 07/12: o resumo do dia não saiu"
    assert "está ligada no ERP" in a.message and a.severity == AlertSeverity.WARNING
    assert await _alertas(db, f"m540_reserva:{DIA}") == []
    assert redis.get_(svc.CHAVE_REDIS) == "ligada"


def _fora(request):
    raise httpx.ConnectError("fora do ar", request=request)


def _sem_a_rota(request):
    return httpx.Response(404, json={"detail": "Not Found"})


@pytest.mark.parametrize(("transporte", "motivo"), [(_fora, "ConnectError"), (_sem_a_rota, "404")])
@pytest.mark.asyncio
async def test_erp_sem_resposta_ou_sem_a_rota_com_a_ultima_chave_ligada_avisa(
    db, redis, monkeypatch, transporte, motivo
):
    monkeypatch.setattr(svc, "_TRANSPORTE_ERP", httpx.MockTransport(transporte))
    redis[svc.CHAVE_REDIS] = "ligada"
    resultado = await svc.alerta_diario(AS_0815)
    assert resultado["resultado"] == "nao_saiu" and motivo in resultado["motivo"]
    (a,) = await _alertas(db, f"m540_reserva_falta:{DIA}")
    assert a.title == (
        "Reserva pelos pedidos (ERP) 07/12: o resumo do dia não saiu "
        "(ERP sem resposta ou sem a M-540)"
    )
    assert "estava ligada" in a.message and "--desfazer --gravar" in a.message
    assert a.severity == AlertSeverity.ERROR
    # A resposta sem chave não apaga a última vista: amanhã avisa de novo.
    assert redis.get_(svc.CHAVE_REDIS) == "ligada"


@pytest.mark.asyncio
async def test_a_chave_lida_a_cada_10_min_pega_a_volta_da_imagem_no_dia_do_gravar(
    db, erp, redis, monkeypatch
):
    """Revisão (06/12): às 08:15 a chave estava desligada; o --gravar liga às 14:00 e a imagem do
    ERP volta para uma de antes da M-540 antes das 08:15 seguintes. O cron de 10 min viu a chave
    ligada no meio: no dia seguinte o aviso diz "não saiu"."""
    assert (await svc.alerta_diario(AS_0815))["resultado"] == "desligada"
    assert redis.get_(svc.CHAVE_REDIS) == "desligada"
    _ligar(erp)  # o --gravar
    assert await svc.lembrar_chave() == "ligada"
    assert redis.get_(svc.CHAVE_REDIS) == "ligada"
    # A imagem volta (a rota some) e o ERP cai: nada é guardado; a última vista continua.
    for transporte in (_sem_a_rota, _fora):
        monkeypatch.setattr(svc, "_TRANSPORTE_ERP", httpx.MockTransport(transporte))
        assert await svc.lembrar_chave() is None
        assert redis.get_(svc.CHAVE_REDIS) == "ligada"
    monkeypatch.setattr(svc, "_TRANSPORTE_ERP", httpx.MockTransport(_sem_a_rota))
    resultado = await svc.alerta_diario(datetime(2026, 12, 8, 11, 15, tzinfo=UTC))
    assert resultado["resultado"] == "nao_saiu" and resultado["chave"] == "ligada"
    assert len(await _alertas(db, "m540_reserva_falta:2026-12-08")) == 1


class _Anotando(httpx.AsyncBaseTransport):
    """O transporte de verdade, anotando (rota, parâmetros, status) de cada pedido."""

    def __init__(self, dentro: httpx.AsyncBaseTransport):
        self.dentro, self.vistos = dentro, []

    async def handle_async_request(self, request):
        r = await self.dentro.handle_async_request(request)
        self.vistos.append((request.url.path, dict(request.url.params), r.status_code))
        return r


@pytest.mark.asyncio
async def test_a_chave_vem_do_404_leve_sem_baixar_o_resumo_do_dia(
    db, erp, redis, tmp_path, monkeypatch
):
    """Revisão (06/12): o cron de 10 min pede um dia sem resumo (o 404 já traz a chave) em vez de
    baixar o resumo do dia inteiro só para ler a chave; o aviso das 08:15 continua pedindo o do
    dia."""
    _resumo_do_dia(erp, tmp_path)
    anotando = _Anotando(svc._TRANSPORTE_ERP)
    monkeypatch.setattr(svc, "_TRANSPORTE_ERP", anotando)
    assert await svc.lembrar_chave() == "ligada"
    assert anotando.vistos == [(svc.ROTA, {"dia": "2000-01-01"}, 404)]
    assert redis.get_(svc.CHAVE_REDIS) == "ligada"
    assert (await svc.alerta_diario(AS_0815))["resultado"] == "avisou"
    assert anotando.vistos[-1] == (svc.ROTA, {"dia": DIA}, 200)


@pytest.mark.parametrize("ultima", [None, "desligada"])
@pytest.mark.asyncio
async def test_erp_sem_resposta_com_a_chave_desligada_so_registra(db, redis, monkeypatch, ultima):
    monkeypatch.setattr(svc, "_TRANSPORTE_ERP", httpx.MockTransport(_fora))
    if ultima:
        redis[svc.CHAVE_REDIS] = ultima
    assert (await svc.alerta_diario(AS_0815))["resultado"] == "so_log"
    assert await db.scalar(select(Alert.id).where(Alert.dedupe_key.like("m540%"))) is None


# ================================================================ a agenda


def test_agendado_as_08_15_de_brasilia():
    from app.worker import WorkerSettings

    crons = {c.name: c for c in WorkerSettings.cron_jobs}
    cron = crons["cron:reserva_pedidos_alerta_tick"]
    assert (cron.hour, cron.minute, cron.run_at_startup) == (11, 15, False)


def test_a_chave_e_lida_a_cada_10_minutos():
    from app.worker import WorkerSettings

    crons = {c.name: c for c in WorkerSettings.cron_jobs}
    cron = crons["cron:reserva_pedidos_chave_tick"]
    assert (cron.minute, cron.run_at_startup) == ({0, 10, 20, 30, 40, 50}, False)


@pytest.mark.asyncio
async def test_o_tick_do_worker_nunca_levanta(db, redis, monkeypatch):
    from app import worker

    async def _caiu(*_a, **_k):
        raise RuntimeError("caiu")

    monkeypatch.setattr(svc, "alerta_diario", _caiu)
    monkeypatch.setattr(svc, "lembrar_chave", _caiu)
    await worker.reserva_pedidos_alerta_tick({})
    await worker.reserva_pedidos_chave_tick({})
