"""M-562 (07/12/2026): Marketing › Lives — excluir várias de uma vez
(POST /api/marketing/lives/excluir-varios, a peça comum da M-550) e a trava do DELETE de uma só.

Só no banco descartável, com lives de teste criadas aqui ("TESTE"): nunca live real.
- (f) gravada + gravando + aguardando (+ erro): só aguardando e erro saem; gravada e gravando
  voltam recusadas com o motivo ("Live gravada não sai.") e ficam como estavam (arquivo, métricas);
  a recusa no meio não para as seguintes; o DELETE de uma gravada (ou gravando) é recusado;
- o "só conferir" (a mesma URL) não tem detalhe nesta tela: recusado sem apagar nada;
- (g) sem a permissão de hoje (`edit` de Lives ou de Criativos) a rota recusa e nada sai; quem
  tem a permissão sem ser administrador consegue;
- 1.001 ids: recusa todos sem apagar nenhum; id que não existe e id que nem é id: recusados;
- (e) o Histórico: a exclusão de hoje registra (o gatilho da tabela), então o lote também, só as
  que saíram; o "só conferir" e o lote todo recusado não registram nada.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.models import HistoricoAlteracao, HistoricoEvento, MarketingLive
from app.services.excluir_varios import LIMITE, MOTIVO_LIMITE, MOTIVO_NAO_ENCONTRADO
from tests.test_historico import _liberar, _logar

API = "/api/marketing/lives"
LOTE = f"{API}/excluir-varios"
EDITA_LIVES = {"marketing_lives": {"view": True, "edit": True}}


@pytest.fixture(scope="module", autouse=True)
def _monta_router():
    """O main.py só inclui os routers de Marketing com `enable_marketing`."""
    from app.main import app
    from app.routers import marketing_lives as router_mod

    if not any(getattr(r, "path", "").startswith(API) for r in app.routes):
        app.include_router(router_mod.router)


async def _live(db, status: str, n: int, **extra) -> str:
    """Uma live de teste direto no banco (o status é do robô; a tela não muda)."""
    campos: dict = {
        "plataforma": "tiktok",
        "link": f"https://www.tiktok.com/@teste-m562-{n}/live",
        "status": status,
        "observacao": "TESTE",
    }
    if status in ("gravando", "gravada"):
        campos |= {
            "titulo": f"TESTE {status} {n}",
            "inicio_em": datetime(2026, 12, 7, 20, 0, tzinfo=UTC),
            "arquivo": f"/Users/teste/lives/teste-{n}.ts",
            "metricas": {"espectadores_pico": 10 + n},
        }
    campos |= extra
    live = MarketingLive(**campos)
    db.add(live)
    await db.commit()
    return str(live.id)


async def _existem(db) -> dict[str, tuple[str, str | None, dict | None]]:
    q = select(MarketingLive).execution_options(populate_existing=True)
    return {str(x.id): (x.status, x.arquivo, x.metricas) for x in (await db.execute(q)).scalars()}


async def _lote(client, ids: list, **extra):
    return await client.post(LOTE, json={"ids": ids, **extra})


# ================================================================ (f) a trava em cada live


async def test_f_so_aguardando_e_erro_saem(db, make_user, auth_as, client):
    auth_as(await make_user(permissions=EDITA_LIVES))
    gravada = await _live(db, "gravada", 1)
    aguardando = await _live(db, "aguardando", 2)
    gravando = await _live(db, "gravando", 3)
    erro = await _live(db, "erro", 4, erro="a live não começou")
    antes = await _existem(db)

    # A ordem mistura recusadas e as que saem: a recusa no meio não para as seguintes.
    r = await _lote(client, [gravada, aguardando, gravando, erro])
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["excluidos"] == [aguardando, erro]
    assert corpo["recusados"] == [
        {"id": gravada, "nome": "TESTE gravada 1 (tiktok)", "motivo": "Live gravada não sai."},
        {"id": gravando, "nome": "TESTE gravando 3 (tiktok)", "motivo": "Live gravando não sai."},
    ]
    assert corpo["notas"] == []
    # As recusadas ficam como estavam: status, arquivo e métricas (a base do pagamento).
    depois = await _existem(db)
    assert depois == {gravada: antes[gravada], gravando: antes[gravando]}


async def test_f_delete_de_uma_so_recusa_gravada_e_gravando(db, make_user, auth_as, client):
    auth_as(await make_user(permissions=EDITA_LIVES))
    gravada = await _live(db, "gravada", 1)
    gravando = await _live(db, "gravando", 2)
    for live_id, status in ((gravada, "gravada"), (gravando, "gravando")):
        r = await client.delete(f"{API}/{live_id}")
        assert r.status_code == 409, r.text
        assert r.json()["detail"] == {
            "code": "live_nao_apagavel",
            "mensagem": f"Live {status} não sai.",
        }
    assert set(await _existem(db)) == {gravada, gravando}
    # Aguardando e erro continuam saindo pelo DELETE, como hoje.
    for status, n in (("aguardando", 3), ("erro", 4)):
        live_id = await _live(db, status, n)
        assert (await client.delete(f"{API}/{live_id}")).status_code == 204
    assert set(await _existem(db)) == {gravada, gravando}
    # A que não existe: 404 com o código de hoje.
    r = await client.delete(f"{API}/{uuid.uuid4()}")
    assert r.status_code == 404 and r.json()["detail"]["code"] == "live_nao_encontrada"


async def test_inexistente_e_id_que_nao_e_id_recusados(db, make_user, auth_as, client):
    auth_as(await make_user(permissions=EDITA_LIVES))
    aguardando = await _live(db, "aguardando", 1)
    sumiu = str(uuid.uuid4())
    r = await _lote(client, [sumiu, "nao-e-id", aguardando, aguardando])
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["excluidos"] == [aguardando], "repetida conta uma vez"
    assert corpo["recusados"] == [
        {"id": sumiu, "nome": sumiu, "motivo": "Live não encontrada."},
        {"id": "nao-e-id", "nome": "nao-e-id", "motivo": MOTIVO_NAO_ENCONTRADO},
    ]
    assert await _existem(db) == {}


async def test_status_mudou_depois_da_tela_vale_o_de_agora(db, make_user, auth_as, client):
    """A tela mostrou "aguardando", mas o robô já começou a gravar: o servidor confere o status
    de agora, não o da tela, e recusa."""
    auth_as(await make_user(permissions=EDITA_LIVES))
    live_id = await _live(db, "aguardando", 1)
    live = await db.get(MarketingLive, uuid.UUID(live_id))
    live.status = "gravando"
    live.arquivo = "/Users/teste/lives/parte1.ts"
    await db.commit()
    r = await _lote(client, [live_id], confirmados=[live_id], vistos={live_id: "aguardando"})
    assert r.json()["excluidos"] == []
    assert r.json()["recusados"][0]["motivo"] == "Live gravando não sai."
    assert set(await _existem(db)) == {live_id}


# ================================================================ o "só conferir" não apaga


async def test_so_conferir_recusado_sem_apagar_nada(db, make_user, auth_as, client):
    """A tela não pede detalhe por item (o Excluir liga logo); se alguém mandar o "só
    conferir" para a mesma URL, a rota recusa (400) e nada sai — nem com `confirmados`."""
    auth_as(await make_user(permissions=EDITA_LIVES))
    aguardando = await _live(db, "aguardando", 1)
    erro = await _live(db, "erro", 2)
    r = await _lote(client, [aguardando, erro], so_conferir=True, confirmados=[aguardando])
    assert r.status_code == 400, r.text
    assert r.json()["detail"] == "Esta tela não tem a conferência por item."
    assert set(await _existem(db)) == {aguardando, erro}


# ================================================================ (g) a permissão de hoje


async def test_g_sem_permissao_recusa_e_nada_sai(db, make_user, auth_as, client):
    aguardando = await _live(db, "aguardando", 1)
    for permissoes in (
        {},
        {"marketing_lives": {"view": True}},
        {"marketing_criativos": {"view": True}},
    ):
        auth_as(await make_user(permissions=permissoes))
        for corpo in ({"ids": [aguardando]}, {"ids": [aguardando], "so_conferir": True}):
            r = await client.post(LOTE, json=corpo)
            assert r.status_code == 403, (permissoes, r.text)
        assert (await client.delete(f"{API}/{aguardando}")).status_code == 403
    assert set(await _existem(db)) == {aguardando}


async def test_g_equipe_com_permissao_consegue_sem_ser_administrador(
    db, make_user, auth_as, client
):
    """Não é "só administrador": quem edita Lives ou Criativos exclui, como hoje."""
    for n, permissoes in enumerate(
        (EDITA_LIVES, {"marketing_criativos": {"view": True, "edit": True}}), start=1
    ):
        auth_as(await make_user(permissions=permissoes))
        live_id = await _live(db, "aguardando", n)
        r = await _lote(client, [live_id])
        assert r.status_code == 200 and r.json()["excluidos"] == [live_id], r.text
    assert await _existem(db) == {}


# ================================================================ até 1.000


async def test_mil_e_uma_recusa_todas_sem_apagar(db, make_user, auth_as, client):
    auth_as(await make_user(permissions=EDITA_LIVES))
    aguardando = await _live(db, "aguardando", 1)
    ids = [aguardando] + [str(uuid.uuid4()) for _ in range(LIMITE)]
    r = await _lote(client, ids)
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["excluidos"] == []
    assert len(corpo["recusados"]) == LIMITE + 1
    assert {x["motivo"] for x in corpo["recusados"]} == {MOTIVO_LIMITE}
    assert set(await _existem(db)) == {aguardando}


# ================================================================ (e) o Histórico


async def _eventos(db, rota: str) -> list[HistoricoEvento]:
    q = select(HistoricoEvento).where(HistoricoEvento.rota == rota).order_by(HistoricoEvento.id)
    return list((await db.execute(q.execution_options(populate_existing=True))).scalars())


async def _apagadas(db) -> list[str]:
    q = (
        select(HistoricoAlteracao.registro_id)
        .where(HistoricoAlteracao.tabela == "marketing_lives", HistoricoAlteracao.operacao == "D")
        .order_by(HistoricoAlteracao.id)
    )
    return list((await db.execute(q)).scalars())


async def test_e_historico_como_o_do_delete(db, make_user, client):
    """A exclusão de hoje registra (o gatilho da tabela marca a linha que saiu); o lote registra
    igual, só as que saíram. O "só conferir" e o lote todo recusado não registram nada."""
    eu = await make_user(permissions=EDITA_LIVES)
    await _liberar(db, eu)
    _logar(client, eu)
    um = await _live(db, "aguardando", 1)
    dois = await _live(db, "erro", 2)
    tres = await _live(db, "aguardando", 3)
    gravada = await _live(db, "gravada", 4)

    # Hoje: o DELETE de uma só vira um evento com a linha que saiu.
    assert (await client.delete(f"{API}/{um}")).status_code == 204
    assert await _apagadas(db) == [um]
    assert len(await _eventos(db, "/api/marketing/lives/{live_id}")) == 1

    assert (await _lote(client, [dois, tres], so_conferir=True)).status_code == 400
    r = await _lote(client, [gravada])
    assert r.json()["excluidos"] == []
    assert await _eventos(db, "/api/marketing/lives/excluir-varios") == []
    assert await _apagadas(db) == [um], "conferir e o lote todo recusado não registram"

    r = await _lote(client, [dois, gravada, tres])
    assert r.json()["excluidos"] == [dois, tres]
    [evento] = await _eventos(db, "/api/marketing/lives/excluir-varios")
    assert (evento.n_alteracoes, str(evento.ator_id)) == (2, str(eu.id))
    assert await _apagadas(db) == [um, dois, tres], "só as que saíram"
    assert set(await _existem(db)) == {gravada}
