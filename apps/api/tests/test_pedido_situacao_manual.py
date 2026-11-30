"""30/11/2026 — Pedidos 2: MUDAR A SITUAÇÃO pela tela (servidor).

`services/pedido_situacao_manual.py` e a rota `POST /api/pedidos-venda/{numero}/situacao` (com o GET
de `routers/pedido_situacoes.py`). O Bling é FALSO (o mesmo do "Alterar",
`tests/test_pedido_alteracoes.py`): nada sai daqui. O pedido é o 310854 (Em aberto, 2 kits).

O que estes testes seguram: só os destinos ATIVOS do quadro, sem Aguardando Cancelamento; a situação
lida na hora; UM PATCH; a linha do histórico com o login e a observação; o espelho acompanha; a nota
em emissão (só a recente) segura.

(O Incluir e o Tirar de 30/11/2026 ficaram com a versão da equipe, M-188/M-189:
`tests/test_pedido_alteracoes_incluir_tirar.py`.)
"""

# ruff: noqa: F811 — `harry` é fixture importada do teste do "Alterar"
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import delete, select, text, update

from app.models import BlingOrder, NfFaturamento, SituacaoBling
from app.models.pedido_situacao import (
    SITUACOES_DA_CARGA,
    TRANSICOES_INICIAIS,
    PedidoSituacaoHistorico,
    PedidoTransicao,
)
from app.services import pedido_situacao_historico as psh
from app.services import pedido_situacao_manual as manual
from tests.test_pedido_alteracoes import (  # noqa: F401 — `harry` é fixture
    BLING_ID,
    ESPELHO_ANTES,
    NUMERO,
    URL,
    BlingFalso,
    _espelho,
    _http,
    _ligar,
    _pedido,
    _produtos,
    _sem_bling_no_texto,
    harry,
)


class Bling(BlingFalso):
    """O falso do "Alterar" mais a troca de situação: `falha_patch` None | "4xx" | "timeout"
    (não aplicou) | "timeout_aplica". A troca aceita grava o histórico, como o cliente real."""

    falha_patch: str | None = None

    async def update_order_situacao(self, bling_id, situacao_id, *, robo=None, observacao=None):
        self.chamadas.append(("PATCH", situacao_id))
        if self.falha_patch == "4xx":
            raise _http(
                400,
                '{"error":{"type":"VALIDATION_ERROR","fields":[{"code":3,'
                '"msg":"Estoque insuficiente para lançar"}]}}',
            )
        if self.falha_patch == "timeout":
            raise httpx.ReadTimeout("sem resposta")
        self.order["situacao"] = {**self.order["situacao"], "id": int(situacao_id)}
        await psh.registrar_troca_davinci(
            int(bling_id), int(situacao_id), robo=robo, observacao=observacao
        )
        if self.falha_patch == "timeout_aplica":
            raise httpx.ReadTimeout("sem resposta")
        return True


@pytest_asyncio.fixture(autouse=True)
async def _limpo(db):
    psh.limpar_memoria()
    await db.execute(
        text(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_bling_orders_bling_id_item_index "
            "ON bling_orders (bling_id, item_index)"
        )
    )
    await db.commit()
    yield
    psh.limpar_memoria()
    await db.rollback()
    await db.execute(delete(BlingOrder).where(BlingOrder.bling_id == BLING_ID))
    await db.commit()


@pytest_asyncio.fixture
async def quadro(db):
    """As situações e as transições da carga (o conftest não tem a carga)."""
    for sid, nome in SITUACOES_DA_CARGA.items():
        await db.merge(SituacaoBling(id=sid, nome=nome, ativo=True))
    await db.commit()
    for o, d, ec, ee, le, at in TRANSICOES_INICIAIS:
        db.add(
            PedidoTransicao(
                origem_situacao_id=o,
                destino_situacao_id=d,
                estornar_contas=ec,
                estornar_estoque=ee,
                lancar_estoque=le,
                ativa=at,
            )
        )
    await db.commit()


async def _cenario(db, monkeypatch, dono, *, situacao="6", bling_situacao=6, nota=0) -> Bling:
    await _pedido(db, situacao=situacao)
    await _produtos(db, dono)
    return _ligar(monkeypatch, Bling(situacao=bling_situacao, nota=nota))


async def _mudar(client, *, de=6, para=15, observacao=None):
    return await client.post(
        f"{URL}/situacao", json={"de": de, "para": para, "observacao": observacao}
    )


# ─────────────── mudar a situação ───────────────


async def test_o_get_diz_para_onde_o_pedido_pode_ir(client, db, harry, monkeypatch, quadro):
    bling = await _cenario(db, monkeypatch, harry)

    g = (await client.get(f"{URL}/situacoes")).json()

    assert g["situacao"] == {"id": 6, "nome": "Em aberto"}
    assert g["pode_mudar"] is True and g["motivo"] is None
    ids = [d["id"] for d in g["destinos"]]
    # Do quadro: só as ATIVAS a partir de Em aberto (6 → 9 está desligada), sem Aguardando
    # Cancelamento (só o dono), A–Z.
    assert set(ids) == {12, 15, 21, 83953, 83962}
    assert [d["nome"] for d in g["destinos"]] == sorted(d["nome"] for d in g["destinos"])
    assert bling.chamadas == []  # só banco


async def test_mudar_ok_um_patch_o_historico_e_o_espelho(client, db, harry, monkeypatch, quadro):
    bling = await _cenario(db, monkeypatch, harry)

    r = await _mudar(client, para=83962, observacao="  cliente pediu para esperar  ")

    assert r.status_code == 200, r.text
    assert [c for c in bling.chamadas if c[0] != "GET"] == [("PATCH", 83962)]
    corpo = r.json()
    assert corpo["situacao"] == {"id": 83962, "nome": "Verificar Cancelamento"}
    assert [d["id"] for d in corpo["destinos"]] == [12]  # 83962 → Cancelado
    (t,) = corpo["trocas"]
    assert (t["de"]["id"], t["para"]["id"]) == (6, 83962)
    assert t["usuario"] == "harry potter"
    assert t["observacao"] == "cliente pediu para esperar"
    assert {x[1] for x in await _espelho(db)} == {"83962"}
    (h,) = (await db.execute(select(PedidoSituacaoHistorico))).scalars().all()
    assert h.usuario_id == harry.id and h.origem == "davinci" and h.fora_da_tabela is False


@pytest.mark.parametrize("para", [9, 83955, 6, 545902])
async def test_destino_fora_do_quadro_recusa_sem_patch(
    client, db, harry, monkeypatch, quadro, para
):
    """6 → 9 está desligada; 83955 é só do dono; 6 → 6 não é troca; 6 → 545902 não existe."""
    bling = await _cenario(db, monkeypatch, harry)
    r = await _mudar(client, para=para)
    assert r.status_code == 409
    assert r.json()["detail"] == {
        "code": "destino_invalido",
        "message": manual.TEXTOS["destino_invalido"],
    }
    assert bling.chamadas == []
    assert await _espelho(db) == ESPELHO_ANTES


async def test_situacao_que_mudou_desde_que_a_tela_abriu_recusa(
    client, db, harry, monkeypatch, quadro
):
    """A tela mostrava Em aberto; o pedido já está em Em digitação: recusa e o espelho acompanha."""
    bling = await _cenario(db, monkeypatch, harry, bling_situacao=21)
    r = await _mudar(client, de=6, para=15)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "situacao_mudou"
    assert [c[0] for c in bling.chamadas] == ["GET"]
    assert {x[1] for x in await _espelho(db)} == {"21"}


async def test_recusa_do_patch_diz_o_motivo_e_nada_muda(client, db, harry, monkeypatch, quadro):
    bling = await _cenario(db, monkeypatch, harry)
    bling.falha_patch = "4xx"
    r = await _mudar(client, para=15)
    assert r.status_code == 409
    d = r.json()["detail"]
    assert d["code"] == "recusada" and "Estoque insuficiente para lançar" in d["message"]
    _sem_bling_no_texto(r)
    assert await _espelho(db) == ESPELHO_ANTES
    assert (await db.execute(select(PedidoSituacaoHistorico))).scalars().all() == []


async def test_patch_sem_resposta_um_get_decide(client, db, harry, monkeypatch, quadro):
    bling = await _cenario(db, monkeypatch, harry)
    bling.falha_patch = "timeout"
    r = await _mudar(client, para=15)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "indisponivel"
    assert await _espelho(db) == ESPELHO_ANTES

    bling.falha_patch = "timeout_aplica"
    r = await _mudar(client, para=15)
    assert r.status_code == 200, r.text
    assert [c for c in bling.chamadas if c[0] == "PATCH"] == [("PATCH", 15), ("PATCH", 15)]
    assert {x[1] for x in await _espelho(db)} == {"15"}


async def test_nota_em_emissao_nao_muda_a_situacao(client, db, harry, monkeypatch, quadro):
    bling = await _cenario(db, monkeypatch, harry)
    db.add(NfFaturamento(pedido_bling=NUMERO, status_faturamento="processando"))
    await db.commit()
    g = (await client.get(f"{URL}/situacoes")).json()
    assert g["pode_mudar"] is False and g["destinos"] == []
    assert g["motivo"] == manual.TEXTOS["nota_em_emissao"]
    r = await _mudar(client, para=15)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "nota_em_emissao"
    assert bling.chamadas == []


async def test_nota_parada_em_processando_ha_horas_nao_segura_a_situacao(
    client, db, harry, monkeypatch, quadro
):
    """Linha esquecida em "processando" (5 em produção em 30/11/2026, de pedidos entregues há mais
    de 40 dias) não é emissão: depois de 30 min parada, a troca passa."""
    bling = await _cenario(db, monkeypatch, harry)
    db.add(NfFaturamento(pedido_bling=NUMERO, status_faturamento="processando"))
    await db.commit()
    await db.execute(
        update(NfFaturamento)
        .where(NfFaturamento.pedido_bling == NUMERO)
        .values(updated_at=datetime.now(UTC) - timedelta(minutes=31))
    )
    await db.commit()
    g = (await client.get(f"{URL}/situacoes")).json()
    assert g["pode_mudar"] is True and g["motivo"] is None
    r = await _mudar(client, para=83962)
    assert r.status_code == 200, r.text
    assert [c for c in bling.chamadas if c[0] == "PATCH"] == [("PATCH", 83962)]


async def test_sem_destino_no_quadro_a_tela_nao_oferece(client, db, harry, monkeypatch):
    """Sem o quadro (nenhuma transição): nada a oferecer, com a frase."""
    await _cenario(db, monkeypatch, harry)
    g = (await client.get(f"{URL}/situacoes")).json()
    assert g["pode_mudar"] is False and g["destinos"] == []
    assert g["motivo"] == manual.TEXTOS["sem_destino"]


async def test_observacao_longa_da_422(client, db, harry, monkeypatch, quadro):
    bling = await _cenario(db, monkeypatch, harry)
    r = await _mudar(client, para=15, observacao="x" * 501)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "observacao_longa"
    assert bling.chamadas == []
