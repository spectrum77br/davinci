"""M-820 (12/12/2026) — o Encerrado parado há 30 dias fecha de vez pelo sistema (chave
CHAMADOS_FECHAR_ENCERRADO_ATIVO, nasce DESLIGADA) e o /resolver encerra sem valor e sem
situação."""

from __future__ import annotations

import inspect
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select
from structlog.testing import capture_logs

from app.config import get_settings
from app.models import BlingOrder, Chamado, ChamadoMensagem
from app.routers import chamados as rt
from app.services import chamados as svc

pytestmark = pytest.mark.asyncio

AGORA = datetime.now(UTC).replace(microsecond=0)


def _dias(n: float) -> datetime:
    return AGORA - timedelta(days=n)


def _perms() -> dict:
    return {"chamados": {"view": True, "edit": True, "delete": True}}


async def _encerrado(
    db,
    *,
    status: str = svc.STATUS_GANHAMOS,
    status_dias: float = 40,
    criado_dias: float = 45,
    valor_sugerido: Decimal | None = Decimal("12.50"),
    **kw,
) -> Chamado:
    base = dict(
        origem="devolucao",
        canal="api",
        plataforma="shopee",
        conta="mega",
        pedido_bling=f"9{uuid4().int % 10**6:06d}",
        status_plataforma=status,
        status_plataforma_at=_dias(status_dias),
        valor_sugerido=valor_sugerido,
    )
    base.update(kw)
    ch = Chamado(**base)
    ch.created_at = ch.updated_at = _dias(criado_dias)
    db.add(ch)
    await db.flush()
    return ch


def _msg(ch: Chamado, dias: float, **kw) -> ChamadoMensagem:
    base = dict(
        chamado_id=ch.id,
        direcao="enviada",
        tipo="replica",
        texto=f"fala {dias}",
        canal=ch.canal,
        status="enviada",
        autor_nome="cérebro",
    )
    base.update(kw)
    m = ChamadoMensagem(**base)
    m.created_at = m.updated_at = _dias(dias)
    return m


async def _rodar(db, *, ativo: bool, **kw) -> dict:
    return await rt.fechar_encerrados_parados(db, ativo=ativo, agora=AGORA, **kw)


async def _resolvido(db, ch: Chamado) -> bool:
    return (await db.get(Chamado, ch.id, populate_existing=True)).resolvido


async def test_encerrado_parado_30_dias_fecha_com_o_valor_sugerido(db):
    ch = await _encerrado(db)
    await db.commit()
    r = await _rodar(db, ativo=True)
    assert (r["total"], r["fechados"], r["falhas"]) == (1, 1, 0)
    row = await db.get(Chamado, ch.id, populate_existing=True)
    assert row.resolvido is True and row.resolvido_at is not None
    assert row.valor_recuperado == Decimal("12.50")
    ev = (
        await db.execute(
            select(ChamadoMensagem.texto).where(
                ChamadoMensagem.chamado_id == ch.id, ChamadoMensagem.tipo == "sistema"
            )
        )
    ).scalars().all()
    assert ev == [
        "Chamado marcado como resolvido por sistema — lucro de R$ 12,50"
        "\nObs.: Encerrado sem novidade há 30 dias"
    ]
    # sem valor sugerido: fecha sem valor
    sem = await _encerrado(db, valor_sugerido=None)
    await db.commit()
    await _rodar(db, ativo=True)
    row = await db.get(Chamado, sem.id, populate_existing=True)
    assert row.resolvido is True and row.valor_recuperado is None


async def test_29_dias_e_reaberto_recente_nao_fecham(db):
    novo = await _encerrado(db, status_dias=29, criado_dias=45)
    criado_recente = await _encerrado(db, status_dias=40, criado_dias=20)
    reaberto = await _encerrado(db)
    db.add(_msg(reaberto, 10, direcao="sistema", tipo="sistema", status="registrada",
                texto="Chamado reaberto por Ana", autor_nome="sistema"))
    velho_reaberto = await _encerrado(db)
    db.add(_msg(velho_reaberto, 35, direcao="sistema", tipo="sistema", status="registrada",
                texto="Chamado reaberto por Ana", autor_nome="sistema"))
    await db.commit()
    r = await _rodar(db, ativo=True)
    assert r["fechados"] == 1
    assert not await _resolvido(db, novo)
    assert not await _resolvido(db, criado_recente)
    assert not await _resolvido(db, reaberto)
    assert await _resolvido(db, velho_reaberto)


async def test_fala_nossa_na_fila_segura(db):
    pend = await _encerrado(db)
    db.add(_msg(pend, 35, status="pendente"))
    env = await _encerrado(db)
    db.add(_msg(env, 35, status="enviando"))
    falhou = await _encerrado(db)
    db.add(_msg(falhou, 35, status="falhou"))
    await db.commit()
    r = await _rodar(db, ativo=True)
    assert r["fechados"] == 1
    assert not await _resolvido(db, pend)
    assert not await _resolvido(db, env)
    assert await _resolvido(db, falhou)


async def test_fala_na_fila_da_irma_aberta_segura_a_da_fechada_nao(db):
    """Revisão 13/12: o caso é o grupo (mesmo protocolo e conta). Réplica na fila numa
    irmã ABERTA segura; numa irmã já fechada não (o lease não a entrega)."""
    a = await _encerrado(db, chamado="555000111", conta="mega")
    irma_aberta = await _encerrado(db, chamado="555000111", conta="mega", status_dias=1)
    irma_aberta.status_plataforma = None
    db.add(_msg(irma_aberta, 40, status="pendente"))
    b = await _encerrado(db, chamado="555000222", conta="mega")
    irma_fechada = await _encerrado(db, chamado="555000222", conta="mega", resolvido=True)
    db.add(_msg(irma_fechada, 40, status="pendente"))
    await db.commit()
    await _rodar(db, ativo=True)
    assert not await _resolvido(db, a)
    assert await _resolvido(db, b)


async def test_encerrado_que_seguiu_e_instrucao_pendente_nao_fecham(db):
    # Encerrado SEM decisão em que nós falamos depois: o caso seguiu (não é Encerrado)
    seguiu = await _encerrado(db, status=svc.STATUS_ENCERRADO)
    db.add(_msg(seguiu, 35))
    # instrução de pessoa ainda não lida pela IA: Análise Robô
    instr = await _encerrado(db)
    db.add(_msg(instr, 35, direcao="sistema", tipo="instrucao", status="registrada",
                autor_nome="Ana"))
    # o Encerrado sem decisão parado fecha
    parado = await _encerrado(db, status=svc.STATUS_ENCERRADO)
    await db.commit()
    r = await _rodar(db, ativo=True)
    assert r["total"] == 1
    assert not await _resolvido(db, seguiu)
    assert not await _resolvido(db, instr)
    assert await _resolvido(db, parado)


async def test_o_que_zera_o_relogio(db, make_user):
    pessoa = await make_user()
    # lembrete automático (consumido pela análise) e réplica da IA NÃO zeram
    lembrete = await _encerrado(db)
    db.add_all([
        _msg(lembrete, 10, direcao="sistema", tipo="instrucao", status="registrada",
             autor_nome="sistema"),
        _msg(lembrete, 9.9, direcao="sistema", tipo="analise", status="registrada",
             autor_nome="Hermes", texto="Análise da Hermes [x]: nada novo → aguardar a plataforma"),
    ])
    replica_ia = await _encerrado(db)
    db.add(_msg(replica_ia, 10, autor_nome="Hermes"))
    # recebida excluída NÃO zera
    excluida = await _encerrado(db)
    db.add(_msg(excluida, 10, direcao="recebida", tipo="resposta", status="registrada",
                excluida_at=_dias(9)))
    # recebida, fala de pessoa e instrução de pessoa ZERAM
    recebida = await _encerrado(db)
    db.add(_msg(recebida, 10, direcao="recebida", tipo="resposta", status="registrada"))
    fala = await _encerrado(db)
    db.add(_msg(fala, 10, autor_nome="Ana", autor_id=pessoa.id))
    instr = await _encerrado(db)
    db.add_all([
        _msg(instr, 10, direcao="sistema", tipo="instrucao", status="registrada",
             autor_nome="Ana", autor_id=pessoa.id),
        _msg(instr, 9.9, direcao="sistema", tipo="analise", status="registrada",
             autor_nome="Hermes", texto="Análise da Hermes [x]: feito → aguardar a plataforma"),
    ])
    await db.commit()
    await _rodar(db, ativo=True)
    assert await _resolvido(db, lembrete)
    assert await _resolvido(db, replica_ia)
    assert await _resolvido(db, excluida)
    assert not await _resolvido(db, recebida)
    assert not await _resolvido(db, fala)
    assert not await _resolvido(db, instr)


async def test_linha_irma_com_novidade_segura_o_caso(db):
    a = await _encerrado(db, chamado="5199999999", plataforma="ml")
    b = await _encerrado(db, chamado="5199999999", plataforma="ml")
    db.add(_msg(b, 5, direcao="recebida", tipo="resposta", status="registrada"))
    await db.commit()
    await _rodar(db, ativo=True)
    assert not await _resolvido(db, a)
    assert not await _resolvido(db, b)


async def test_chave_desligada_so_conta_e_limite(db, monkeypatch):
    assert get_settings().chamados_fechar_encerrado_ativo is False  # nasce desligada
    chs = [await _encerrado(db, status_dias=40 + k) for k in range(5)]
    await _encerrado(db, status_dias=10)  # não entra
    await db.commit()
    antes = (await db.execute(select(ChamadoMensagem.id))).scalars().all()
    with capture_logs() as logs:
        r = await rt.fechar_encerrados_parados(db, agora=AGORA)  # lê a chave: desligada
    assert r == {"ativo": False, "total": 5, "rodada": 5, "fechados": 0, "falhas": 0}
    [ev] = [x for x in logs if x["event"] == "chamados_fechar_encerrado_previa"]
    assert ev["total"] == 5
    # o parado há mais tempo primeiro
    assert [x["id"] for x in ev["lista"]] == [str(c.id) for c in reversed(chs)]
    assert ev["lista"][0]["dias_parado"] == 44 and ev["lista"][0]["valor_sugerido"] == 12.5
    assert set(ev["lista"][0]) == {"id", "pedido", "origem", "plataforma", "dias_parado", "valor_sugerido"}
    for c in chs:
        assert not await _resolvido(db, c)
    assert (await db.execute(select(ChamadoMensagem.id))).scalars().all() == antes

    # limite por rodada (200 de fábrica): o parado há mais tempo primeiro
    assert rt.FECHAR_ENCERRADO_LIMITE == 200
    assert inspect.signature(rt.fechar_encerrados_parados).parameters["limite"].default == 200
    r = await _rodar(db, ativo=True, limite=3)
    assert (r["total"], r["rodada"], r["fechados"]) == (5, 3, 3)
    assert [await _resolvido(db, c) for c in chs] == [False, False, True, True, True]

    # ligada pela chave
    monkeypatch.setattr(get_settings(), "chamados_fechar_encerrado_ativo", True)
    r = await rt.fechar_encerrados_parados(db, agora=AGORA)
    assert r["fechados"] == 2


async def test_fechado_pelo_sistema_nao_volta_para_a_ia(db):
    pelo_sistema = await _encerrado(db)
    await db.commit()
    await _rodar(db, ativo=True)
    assert await _resolvido(db, pelo_sistema)
    # o monitor antigo fechava cedo demais: esse a IA ainda reabre (controle)
    pelo_monitor = await _encerrado(db, resolvido=True, resolvido_at=_dias(35))
    db.add(_msg(pelo_monitor, 35, direcao="sistema", tipo="sistema", status="registrada",
                texto="Chamado marcado como resolvido por monitor", autor_nome="monitor"))
    # a plataforma fala de novo nos dois
    for ch in (pelo_sistema, pelo_monitor):
        db.add(_msg(ch, 1, direcao="recebida", tipo="resposta", status="registrada"))
    await db.commit()
    ids = set(
        (await db.execute(rt._trabalho_do_cerebro(None, ["api", "robo", "manual"]))).scalars().all()
    )
    ids = {c.id for c in ids}
    assert pelo_monitor.id in ids
    assert pelo_sistema.id not in ids


# ------------------------------------------------------------------ /resolver


async def test_resolver_sem_valor_e_sem_situacao(client, make_user, auth_as, db, monkeypatch):
    user = await make_user(permissions=_perms())
    auth_as(user)

    async def _nao_toca_no_bling(*_a, **_kw):
        raise AssertionError("sem situação, o pedido não é tocado")

    monkeypatch.setattr(svc, "aplicar_status_bling", _nao_toca_no_bling)
    db.add(BlingOrder(id=uuid4(), numero="610001", numeroloja="X", bling_id=1, situacao="1",
                      loja="55", item_index=0, item_codigo="a", item_quantidade=1))
    await db.commit()
    r = await client.post("/api/chamados", json={"origem": "devolucao", "pedido_bling": "610001"})
    cid = r.json()["id"]
    r = await client.post(f"/api/chamados/{cid}/resolver", json={"resolvido": True})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["resolvido"] is True and body["valor_recuperado"] is None
    assert body["status_aba"] == "concluido"
    ev = [m["texto"] for m in (await client.get(f"/api/chamados/{cid}/mensagens")).json()
          if m["tipo"] == "sistema"]
    assert any(t.startswith("Chamado marcado como resolvido por ") for t in ev)
