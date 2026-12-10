"""Ponte de São Paulo (10/12/2026): as rotas de máquina /api/celulares-sp.

Os bytes da tela passam pela SP; a regra continua na api (app/celulares/sp.py).
O que estes testes seguram:
- sem o segredo certo, de outro IP, ou com o segredo vazio/curto na api = o
  mesmo 404 de endereço que não existe, antes de ler o corpo (o ticket fica
  intacto); método errado e barra no fim também (sem 405/307); respostas sem
  cache;
- o authorized_keys da SP: só a porta da TELA de cada celular ativo com chave;
- a SP só é oferecida (e o "entrar" só gasta o ticket) com o relato dela em
  dia: recente, com a linha do celular igual à do cadastro; o aviso da vigia
  do túnel de lá trava o Abrir como o daqui;
- o "entrar" faz o que a rota WebSocket da tela faz: gasta o ticket, confere
  pessoa, origem, celular e trava, com os mesmos códigos e o mesmo Histórico;
- o pulso: segue; Encerrar → botao; aberta de novo → substituida; trava de
  outra sessão → substituida; trava sumida → sumiu; Redis fora → segue;
- o fim: o Encerrar vence, manda o stop, grava o FECHOU "via São Paulo" e,
  repetido, não faz nada;
- a vigia fecha a sessão sem pulso há mais de 30 s, sem parar a captura de
  quem abriu o celular depois que a trava venceu (e o /fim atrasado também),
  e a que nunca pulsou em 25 s, como "não conectou";
- a api reiniciada não conhece a sessão: o 1º pulso (ou o /fim) solta a
  trava dela e marca a captura para a vigia do stop pendente; nunca a trava
  da sessão que a tela daqui assumiu;
- o Abrir devolve `ws_url_sp` só com o endereço e o segredo;
- a SP desistiu do "entrar": antes de registrar, o ticket volta (nunca além
  do vencimento dele); depois, a tela daqui assume a sessão que nunca pulsou
  (só a mesma pessoa, no mesmo celular), em silêncio, e espera um pouco o
  "entrar" que ainda corre. A trava e o celular são conferidos ANTES de tirar
  a sessão da SP: o que não bate (Redis piscou, Abrir de novo no meio) fica
  para a vigia, com "stop" e FECHOU.

Mesmo ambiente de test_celulares.py: Redis de mentira e controle/tela do
celular como servidores TCP de mentira (a SP aqui é o próprio TestClient).
"""

# ruff: noqa: S105, S106  (segredos de teste, nada real)

from __future__ import annotations

import asyncio
import json
import re
import time
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from starlette.requests import Request

from app.celulares import alertas, chaves, historico, pendentes, ponte, sessao, sp
from app.config import get_settings
from app.main import app
from app.models import HistoricoEvento
from app.routers import celulares as rota
from tests import test_celulares as base
from tests.test_celulares import (
    BANNER,
    ORIGEM,
    SENHA,
    _abrir,
    _cadastrar,
    _chave_pub,
    _esperar,
    _esperar_evento,
    _eventos,
    _receber_ate_fechar,
    _tc,
    _vigias_pendentes,
    _ws,
)

# As fixtures de test_celulares.py: Redis de mentira, controle e tela do celular
# de mentira, as pessoas (o _limpa_celulares é autouse).
amb = base.amb
gente = base.gente
_limpa_celulares = base._limpa_celulares

TOKEN = "segredo-de-teste-da-sp-0123456789abcdef"
URL = "wss://tela-sp.example/tela"
IP_SP = "216.238.120.147"
IP_NAVEGADOR = "200.1.2.3"
_RX_LINHA_SP = re.compile(
    r'^restrict,port-forwarding,permitlisten="0\.0\.0\.0:(\d+)" '
    r"ssh-ed25519 [A-Za-z0-9+/]+=* davinci-celular-(\d+)$"
)


@pytest.fixture
def spa(amb, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "celulares_sp_token", TOKEN)
    monkeypatch.setattr(s, "celulares_sp_ws_url", URL + "/")
    monkeypatch.setattr(s, "celulares_sp_ips", "")
    # Tarefas de fundo (a vigia da SP, a conferência da reserva do Abrir): o teste as roda.
    fundo: list = []
    monkeypatch.setattr(rota, "_em_segundo_plano", fundo.append)
    sp.SESSOES.clear()
    sp.RETOMADAS.clear()
    sp._vigia_ligada = False
    # Sem relato da SP até o teste mandar um (_relatar).
    monkeypatch.setattr(sp, "ESTADO", None)
    monkeypatch.setattr(alertas, "_DA_SP", {})
    yield SimpleNamespace(amb=amb, fundo=fundo)
    for coro in fundo:
        coro.close()
    sp.SESSOES.clear()
    sp.RETOMADAS.clear()
    sp._vigia_ligada = False


def _maquina(token: str | None = TOKEN, ip: str | None = None) -> TestClient:
    """A ponte da SP: sem cookie, com o Bearer."""
    tc = TestClient(app, base_url="http://testserver")
    if token is not None:
        tc.headers["authorization"] = f"Bearer {token}"
    if ip is not None:
        tc.headers["x-forwarded-for"] = f"{ip}, 10.0.0.9"
    return tc


def _entrar(d: dict, cid: int, *, origem: str | None = ORIGEM, tc: TestClient | None = None):
    corpo = {"ticket": d["ticket"], "celular_id": cid, "ip": IP_NAVEGADOR, "origem": origem}
    return (tc or _maquina()).post("/api/celulares-sp/entrar", json=corpo)


def _pulso(sid: str, cid: int) -> str | None:
    r = _maquina().post("/api/celulares-sp/pulso", json={"sid": sid, "celular_id": cid})
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    return r.json()["parar"]


def _fim(sid: str, cid: int, motivo: str) -> None:
    r = _maquina().post(
        "/api/celulares-sp/fim", json={"sid": sid, "celular_id": cid, "motivo": motivo}
    )
    assert r.status_code == 200 and r.json() == {"ok": True}, r.text


def _relatar(avisos: str = "", **extra) -> None:
    """A SP relata o estado; o authorized_keys, por padrão, é o que a api manda agora."""
    if "authorized_keys" not in extra:
        r = _maquina().get("/api/celulares-sp/chaves")
        extra["authorized_keys"] = r.json()["authorized_keys"]
    r = _maquina().post("/api/celulares-sp/estado", json={"alertas": avisos, **extra})
    assert r.status_code == 200 and r.json() == {"ok": True}, r.text
    assert r.headers["cache-control"] == "no-store"


def _abriu_pela_sp(tc: TestClient, cid: int) -> tuple[dict, str]:
    _relatar()
    d = _abrir(tc, cid).json()
    assert d["ws_url_sp"] == f"{URL}/{cid}", d
    r = _entrar(d, cid)
    assert r.status_code == 200 and r.json()["ok"] is True, r.text
    return d, r.json()["sid"]


def _vigias(fundo: list) -> list:
    return [c for c in fundo if c.cr_code.co_name == "vigiar"]


def _registrar_como_o_entrar(cid: int, trava: dict, user) -> str:
    """O fim do "entrar" da SP (routers/celulares_sp.py), com a trava que ele
    leu no começo (antes do que o teste faz no meio)."""
    viva = rota._sessao_viva(cid, trava, user)
    quem = SimpleNamespace(id=user.id, name=user.name, email=user.email)
    qual = SimpleNamespace(id=cid, nome="Atlas 1", titular="Maria")
    sessao.registrar(viva)
    sp.SESSOES[viva.sid] = sp.SessaoSP(
        viva=viva,
        user=quem,
        celular=qual,
        ip=None,
        max_s=60.0,
        ao_terminar=rota._fim_da_tela(viva, user=quem, celular=qual, ip=None, via_sp=True),
    )
    return viva.sid


def _reiniciar(spa) -> None:
    """A api reinicia (publicação): tudo que é deste processo some."""
    sp.SESSOES.clear()
    sp.RETOMADAS.clear()
    sessao.VIVAS.clear()
    sp._vigia_ligada = False
    pendentes._vigia_ligada = False
    for coro in spa.fundo:
        coro.close()
    spa.fundo.clear()


# --------------------------------------------------------------- a porta


async def test_sem_o_segredo_certo_e_o_404_de_rota_que_nao_existe(spa, gente, monkeypatch):
    dono = _tc(gente.dono)
    c = _cadastrar(dono)
    d = _abrir(dono, c["id"]).json()
    inexistente = _maquina(None).get("/api/celulares-sp/nao-existe")
    assert inexistente.status_code == 404
    corpo_entrar = {"ticket": d["ticket"], "celular_id": c["id"], "origem": ORIGEM}
    pedidos = [
        ("GET", "/api/celulares-sp/chaves", None),
        ("POST", "/api/celulares-sp/entrar", corpo_entrar),
        ("POST", "/api/celulares-sp/pulso", {"sid": d["sessao_id"], "celular_id": c["id"]}),
        (
            "POST",
            "/api/celulares-sp/fim",
            {"sid": d["sessao_id"], "celular_id": c["id"], "motivo": "fechou"},
        ),
        ("POST", "/api/celulares-sp/estado", {"alertas": "", "authorized_keys": ""}),
    ]
    ruins = [
        _maquina(None),
        _maquina("x" * 40),
        _maquina(TOKEN + "x"),
        _maquina(TOKEN[:-1]),
        _maquina(""),
    ]
    basic = _maquina(None)
    basic.headers["authorization"] = f"Basic {TOKEN}"
    ruins.append(basic)
    for tc in ruins:
        for metodo, caminho, corpo in pedidos:
            r = tc.request(metodo, caminho, json=corpo)
            assert r.status_code == 404 and r.json() == inexistente.json(), (caminho, r.text)
            assert "cache-control" not in r.headers
        # Corpo quebrado sem o segredo: 404, não o 422 (que diria que a rota existe).
        r = tc.post("/api/celulares-sp/entrar", content=b"{nao e json")
        assert r.status_code == 404

    # Segredo vazio ou curto na api = desligada, mesmo com o mesmo texto no pedido.
    s = get_settings()
    monkeypatch.setattr(s, "celulares_sp_token", "")
    assert _maquina("").get("/api/celulares-sp/chaves").status_code == 404
    monkeypatch.setattr(s, "celulares_sp_token", "curto-demais")
    assert _maquina("curto-demais").get("/api/celulares-sp/chaves").status_code == 404
    monkeypatch.setattr(s, "celulares_sp_token", TOKEN)

    # Só os IPs da lista (o 1º do X-Forwarded-For do Caddy).
    monkeypatch.setattr(s, "celulares_sp_ips", f" {IP_SP} , lixo")
    assert _maquina().get("/api/celulares-sp/chaves").status_code == 404
    assert _maquina(ip="1.2.3.4").get("/api/celulares-sp/chaves").status_code == 404
    assert _maquina(ip=IP_SP).get("/api/celulares-sp/chaves").status_code == 200
    assert _maquina(ip=f"::ffff:{IP_SP}").get("/api/celulares-sp/chaves").status_code == 200
    # Lista só com lixo: ninguém passa (erro de digitação não desliga a conferência).
    monkeypatch.setattr(s, "celulares_sp_ips", "216.238.120.1477")
    assert _maquina(ip=IP_SP).get("/api/celulares-sp/chaves").status_code == 404
    monkeypatch.setattr(s, "celulares_sp_ips", "")

    # Segredo certo e corpo quebrado: 422 sem devolver o que veio.
    r = _maquina().post("/api/celulares-sp/entrar", json={"ticket": d["ticket"]})
    assert r.status_code == 422 and r.json() == {"detail": {"code": "corpo_invalido"}}
    assert d["ticket"] not in r.text and r.headers["cache-control"] == "no-store"

    # Nada disso gastou o ticket nem mexeu na sessão (nem fez relato): abre agora.
    assert sp.ESTADO is None
    _relatar()
    r = _entrar(d, c["id"])
    assert r.status_code == 200 and r.json()["ok"] is True
    assert r.headers["cache-control"] == "no-store"
    assert spa.amb.ctl.comandos == ["start"]


async def test_chaves_da_sp_so_com_a_porta_da_tela(spa, gente):
    r = _maquina().get("/api/celulares-sp/chaves")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    assert r.json() == {"authorized_keys": chaves.CABECALHO}  # sem celulares, só o cabeçalho
    dono = _tc(gente.dono)
    a = _cadastrar(dono, "Atlas 1", 7)
    _cadastrar(dono, "Sem chave", None)
    inativo = _cadastrar(dono, "Inativo", 9)
    dono.patch(f"/api/celulares/{inativo['id']}", json={"ativo": False})
    b = _cadastrar(dono, "Fiore 2", 8)
    texto = _maquina().get("/api/celulares-sp/chaves").json()["authorized_keys"]
    assert texto.startswith(chaves.CABECALHO) and texto.isascii() and texto.endswith("\n")
    linhas = [x for x in texto.splitlines() if not x.startswith("#")]
    assert len(linhas) == 2
    for linha, cel in zip(linhas, (a, b), strict=True):
        m = _RX_LINHA_SP.match(linha)
        assert m, linha
        assert int(m.group(1)) == 15900 + cel["id"] and int(m.group(2)) == cel["id"]
    assert all(f":{16900 + x['id']}" not in texto for x in (a, b))
    # A mesma montagem do arquivo da Alemanha, só sem a porta do controle.
    de = (spa.amb.pasta / "authorized_keys").read_text()
    assert (
        de.replace(f',permitlisten="0.0.0.0:{16900 + a["id"]}"', "").replace(
            f',permitlisten="0.0.0.0:{16900 + b["id"]}"', ""
        )
        == texto
    )


async def test_metodo_errado_e_barra_no_fim_sao_o_404_de_rota_que_nao_existe(spa):
    """Sem o 405 (com `Allow`) nem o 307 da barra no fim: os dois diriam que a
    rota existe, antes de qualquer conferência do segredo."""
    inexistente = _maquina(None).get("/api/celulares-sp/nao-existe")
    assert inexistente.status_code == 404
    pedidos = [
        ("GET", "/api/celulares-sp/entrar"),
        ("GET", "/api/celulares-sp/pulso"),
        ("GET", "/api/celulares-sp/fim"),
        ("GET", "/api/celulares-sp/estado"),
        ("POST", "/api/celulares-sp/chaves"),
        ("PUT", "/api/celulares-sp/entrar"),
        ("PATCH", "/api/celulares-sp/fim"),
        ("DELETE", "/api/celulares-sp/chaves"),
        ("OPTIONS", "/api/celulares-sp/pulso"),
        ("PROPFIND", "/api/celulares-sp/entrar"),
        ("POST", "/api/celulares-sp/entrar/"),
        ("GET", "/api/celulares-sp/chaves/"),
        ("GET", "/api/celulares-sp"),
        ("GET", "/api/celulares-sp/"),
        ("POST", "/api/celulares-sp/entrar/x"),
    ]
    for tc in (_maquina(None), _maquina()):
        tc.follow_redirects = False
        for metodo, caminho in pedidos:
            r = tc.request(metodo, caminho)
            assert r.status_code == 404, (metodo, caminho, r.status_code)
            assert r.json() == inexistente.json(), (metodo, caminho)
            assert "allow" not in r.headers and "location" not in r.headers
        r = tc.head("/api/celulares-sp/pulso")
        assert r.status_code == 404 and "allow" not in r.headers
    # O método certo, com o segredo, continua respondendo.
    assert _maquina().get("/api/celulares-sp/chaves").status_code == 200


# --------------------------------------------------------------- entrar / fim


async def test_entrar_abre_e_o_fim_grava_via_sao_paulo(spa, gente, db):
    dono = _tc(gente.dono)
    c = _cadastrar(dono)
    _relatar()
    d = _abrir(dono, c["id"]).json()
    assert d["ws_url_sp"] == f"{URL}/{c['id']}"
    assert d["subprotocolos"] == ["binary", f"tkt.{d['ticket']}"]
    r = _entrar(d, c["id"])
    assert r.status_code == 200
    max_s, ocioso_s = ponte.limites()
    assert r.json() == {
        "ok": True,
        "sid": d["sessao_id"],
        "max_s": int(max_s),
        "ocioso_s": int(ocioso_s),
    }
    sid = d["sessao_id"]
    trava = await sessao.ler_trava(c["id"])
    assert trava["sid"] == sid and trava["estado"] == "ativa"
    assert sessao.VIVAS[c["id"]] is sp.SESSOES[sid].viva
    assert sp.SESSOES[sid].viva.user_id == str(gente.dono.id)
    assert len(_vigias(spa.fundo)) == 1
    # O ticket é de uso único: a 2ª vez não abre. Não se sabe quem era (pode
    # ser qualquer um na internet, pela SP): fica fora do Histórico.
    r = _entrar(d, c["id"])
    assert r.json() == {"ok": False, "ws_code": 4401, "texto": "Ticket inválido"}
    assert await _eventos(db, historico.NAO_ABRIU) == []
    r = _entrar({**d, "ticket": "x" * 43}, c["id"])
    assert r.json() == {"ok": False, "ws_code": 4401, "texto": "Ticket inválido"}
    assert await _eventos(db, historico.NAO_ABRIU) == []

    assert _pulso(sid, c["id"]) is None
    _fim(sid, c["id"], "fechou")
    assert spa.amb.ctl.comandos == ["start", "stop"]
    assert await sessao.ler_trava(c["id"]) is None
    assert c["id"] not in sessao.VIVAS and sid not in sp.SESSOES
    (ev,) = await _eventos(db, historico.FECHOU)
    assert ev.ator_id == gente.dono.id and ev.status == 200 and ev.metodo == "GET"
    assert ev.rota == "/api/celulares/{celular_id}/tela" and ev.ip == IP_NAVEGADOR
    partes = ev.itens_texto.split(" · ")
    assert partes[0] == "Atlas 1 (Maria)" and partes[3:] == ["aba fechada", "via São Paulo"]
    # Repetido (a SP tentou de novo): nada muda.
    _fim(sid, c["id"], "fechou")
    assert spa.amb.ctl.comandos == ["start", "stop"]
    assert len(await _eventos(db, historico.FECHOU)) == 1
    assert _pulso(sid, c["id"]) == "sumiu"
    # A rota de máquina não vira evento de pessoa no Histórico.
    evs = (
        (
            await db.execute(
                select(HistoricoEvento).where(HistoricoEvento.caminho.like("/api/celulares-sp%"))
            )
        )
        .scalars()
        .all()
    )
    assert evs == []


async def test_entrar_recusa_como_a_tela(spa, gente, db, monkeypatch):
    dono, confianca = _tc(gente.dono), _tc(gente.confianca)
    a = _cadastrar(dono, "A", 7)
    b = _cadastrar(dono, "B", 8)
    _relatar()

    # Ticket do celular A no celular B: recusado e gasto.
    d = _abrir(dono, a["id"]).json()
    assert _entrar(d, b["id"]).json() == {"ok": False, "ws_code": 4401, "texto": "Ticket inválido"}
    assert _entrar(d, a["id"]).json()["ws_code"] == 4401
    evs = await _eventos(db, historico.NAO_ABRIU)
    assert [e.ator_id for e in evs] == [gente.dono.id]  # o 2º (ticket já gasto) fica fora
    assert evs[0].itens_texto == "B (Maria) · ticket inválido, vencido ou já usado"

    # A mesma pessoa abriu de novo: o 1º ticket aponta para a sessão velha.
    d1 = _abrir(dono, a["id"]).json()
    _abrir(dono, a["id"])
    r = _entrar(d1, a["id"]).json()
    assert r == {"ok": False, "ws_code": 4409, "texto": "Sessão não está mais reservada"}

    # Origem de outro site ou id fora da faixa: 1008, gasta o ticket, sem Histórico.
    n = len(await _eventos(db, historico.NAO_ABRIU))
    d = _abrir(dono, a["id"]).json()
    r = _entrar(d, a["id"], origem="https://site-malvado.example").json()
    assert r == {"ok": False, "ws_code": 1008, "texto": "Acesso recusado"}
    assert _entrar(d, a["id"]).json()["ws_code"] == 4401
    d = _abrir(dono, a["id"]).json()
    assert _entrar(d, 0).json()["ws_code"] == 1008
    assert _entrar(d, a["id"]).json()["ws_code"] == 4401
    assert _entrar(d, 1000).json()["ws_code"] == 1008
    assert len(await _eventos(db, historico.NAO_ABRIU)) == n  # 1008 e ticket gasto: fora

    # Redis fora: 4500.
    d = _abrir(dono, a["id"]).json()

    async def _sem_redis():
        raise ConnectionError("redis fora")

    redis_certo = sessao._redis
    monkeypatch.setattr(sessao, "_redis", _sem_redis)
    assert _entrar(d, a["id"]).json() == {"ok": False, "ws_code": 4500, "texto": "Erro na ponte"}
    monkeypatch.setattr(sessao, "_redis", redis_certo)

    # Pessoa que saiu da lista entre o Abrir e a tela: 1008, ticket gasto.
    dono.post(f"/api/celulares/{a['id']}/encerrar")
    d = _abrir(confianca, a["id"]).json()
    monkeypatch.setattr(get_settings(), "celulares_usuarios", "")
    assert _entrar(d, a["id"]).json()["ws_code"] == 1008
    monkeypatch.setattr(get_settings(), "celulares_usuarios", str(gente.confianca.id))
    assert _entrar(d, a["id"]).json()["ws_code"] == 4401

    # Celular desativado entre o Abrir e a tela: 4404.
    d = _abrir(dono, b["id"]).json()
    dono.patch(f"/api/celulares/{b['id']}", json={"ativo": False})
    r = _entrar(d, b["id"]).json()
    assert r == {"ok": False, "ws_code": 4404, "texto": "Celular desativado"}

    evs = await _eventos(db, historico.NAO_ABRIU)
    textos = [e.itens_texto.split(" · ", 1)[1] for e in evs]
    # Só as recusas de ticket que vale (sabe-se quem): o já gasto fica fora.
    assert textos == [
        "ticket inválido, vencido ou já usado",
        "a sessão não está mais reservada",
        "celular desativado",
    ]
    assert all(e.ip == IP_NAVEGADOR and e.metodo == "GET" for e in evs)
    assert sp.SESSOES == {} and sessao.VIVAS == {}
    # Recusa não mexe na captura: os dois stops são do Encerrar e da desativação.
    assert spa.amb.ctl.comandos.count("stop") == 2


# --------------------------------------------------------------- pulso


async def test_encerrar_vence_e_manda_um_stop_so(spa, gente, db):
    dono, confianca = _tc(gente.dono), _tc(gente.confianca)
    c = _cadastrar(dono)
    _, sid = _abriu_pela_sp(dono, c["id"])
    r = confianca.post(f"/api/celulares/{c['id']}/encerrar").json()
    assert r == {"ok": True, "parou": True, "erro": None, "havia_sessao": True}
    assert _pulso(sid, c["id"]) == "botao"
    # A SP fecha o WebSocket (o navegador some) e manda "fechou": o botão vence.
    _fim(sid, c["id"], "fechou")
    assert spa.amb.ctl.comandos == ["start", "stop"]
    assert await _eventos(db, historico.FECHOU) == []
    (ev,) = await _eventos(db, historico.ENCERROU)
    assert ev.ator_id == gente.confianca.id and f"sessão de {gente.dono.email}" in ev.itens_texto
    assert sp.SESSOES == {} and sessao.VIVAS == {}


async def test_pulso_aberta_de_novo_trava_trocada_e_sumida(spa, gente, db, monkeypatch):
    dono = _tc(gente.dono)
    c = _cadastrar(dono)
    cid = c["id"]
    _, sid1 = _abriu_pela_sp(dono, cid)
    d2 = _abrir(dono, cid).json()
    assert d2["substituiu"] is True
    assert _pulso(sid1, cid) == "substituida"
    _fim(sid1, cid, "substituida")
    # A velha não parou a captura que a nova usa, e não soltou a trava dela.
    assert spa.amb.ctl.comandos == ["start", "start"]
    assert (await sessao.ler_trava(cid))["sid"] == d2["sessao_id"]
    (ev,) = await _eventos(db, historico.FECHOU)
    assert ev.itens_texto.endswith(
        f"aberta de novo em outra aba por {gente.dono.email} · via São Paulo"
    )

    r = _entrar(d2, cid)
    sid2 = r.json()["sid"]
    assert _pulso(sid2, cid) is None
    # O prazo da trava só é renovado a cada RENOVAR_S; a trava é conferida a cada pulso.
    k = sessao.k_trava(cid)
    monkeypatch.setattr(ponte, "RENOVAR_S", 1000.0)
    venc = spa.amb.redis.venc[k]
    spa.amb.redis.agora += 10
    assert _pulso(sid2, cid) is None and spa.amb.redis.venc[k] == venc
    monkeypatch.setattr(ponte, "RENOVAR_S", 0.0)
    assert _pulso(sid2, cid) is None
    assert spa.amb.redis.venc[k] == spa.amb.redis.agora + sessao.TRAVA_S
    monkeypatch.setattr(ponte, "RENOVAR_S", 1000.0)
    # A trava virou de outra sessão (outro processo): substituída já no pulso seguinte.
    original = spa.amb.redis.d[k]
    spa.amb.redis.d[k] = json.dumps({**json.loads(original), "sid": "outra-sessao"})
    assert _pulso(sid2, cid) == "substituida"
    spa.amb.redis.d[k] = original
    # A trava sumiu (encerrada em outra tela): sumiu.
    del spa.amb.redis.d[k]
    assert _pulso(sid2, cid) == "sumiu"
    spa.amb.redis.d[k] = original

    # Redis fora: segue (como a ponte daqui).
    async def _sem_redis():
        raise ConnectionError("redis fora")

    redis_certo = sessao._redis
    monkeypatch.setattr(sessao, "_redis", _sem_redis)
    assert _pulso(sid2, cid) is None
    monkeypatch.setattr(sessao, "_redis", redis_certo)
    # Sessão que esta api não conhece (reiniciou) ou de outro celular: sumiu.
    assert _pulso("nao-existe", cid) == "sumiu"
    assert _pulso(sid2, cid + 1) == "sumiu"
    _fim(sid2, cid + 1, "fechou")  # de outro celular: não mexe
    assert sid2 in sp.SESSOES
    _fim(sid2, cid, "fechou")
    assert spa.amb.ctl.comandos == ["start", "start", "stop"]


async def test_tempo_maximo_pela_api_se_a_sp_nao_fechar(spa, gente, db, monkeypatch):
    dono = _tc(gente.dono)
    c = _cadastrar(dono)
    monkeypatch.setattr(ponte, "limites", lambda: (0.05, 60.0))
    monkeypatch.setattr(sp, "FOLGA_MAX_S", 0.0)
    _, sid = _abriu_pela_sp(dono, c["id"])
    await asyncio.sleep(0.1)
    assert _pulso(sid, c["id"]) == "tempo_maximo"
    _fim(sid, c["id"], "tempo_maximo")
    (ev,) = await _eventos(db, historico.FECHOU)
    assert "tempo máximo (20 min) · via São Paulo" in ev.itens_texto
    assert spa.amb.ctl.comandos == ["start", "stop"]


async def test_fim_com_motivo_estranho_vira_erro(spa, gente, db):
    dono = _tc(gente.dono)
    c = _cadastrar(dono)
    _, sid = _abriu_pela_sp(dono, c["id"])
    # "ponte_sp_parou" é só da vigia daqui: da SP, vira "erro".
    _fim(sid, c["id"], "ponte_sp_parou")
    (ev,) = await _eventos(db, historico.FECHOU)
    assert ev.itens_texto.endswith(" · erro na ponte · via São Paulo")
    _, sid = _abriu_pela_sp(dono, c["id"])
    _fim(sid, c["id"], "sem_tela")
    evs = await _eventos(db, historico.FECHOU)
    assert evs[1].itens_texto.endswith(" · a tela do celular não abriu · via São Paulo")
    assert spa.amb.ctl.comandos == ["start", "stop", "start", "stop"]


# --------------------------------------------------------------- vigia


async def test_vigia_fecha_a_sessao_sem_pulso(spa, gente, db, monkeypatch):
    dono = _tc(gente.dono)
    a = _cadastrar(dono, "A", 7)
    b = _cadastrar(dono, "B", 8)
    _, sid_a = _abriu_pela_sp(dono, a["id"])
    _, sid_b = _abriu_pela_sp(dono, b["id"])
    # A SP pulsa logo depois de abrir (a que nunca pulsa fecha antes: ver o
    # teste do "não conectou").
    assert _pulso(sid_a, a["id"]) is None and _pulso(sid_b, b["id"]) is None
    (vigia,) = _vigias(spa.fundo)  # uma vigia só, para as duas sessões
    assert await sp.varrer() == []
    # 30 s sem pulso não basta; passou disso, fecha (só a parada).
    sp.SESSOES[sid_a].ultimo_pulso -= 29
    assert await sp.varrer() == []
    sp.SESSOES[sid_a].ultimo_pulso -= 2
    assert await sp.varrer() == [sid_a]
    assert list(sp.SESSOES) == [sid_b] and sessao.VIVAS[b["id"]].sid == sid_b
    assert spa.amb.ctl.comandos == ["start", "start", "stop"]
    assert await sessao.ler_trava(a["id"]) is None
    (ev,) = await _eventos(db, historico.FECHOU)
    assert ev.itens_texto.startswith("A (Maria) · ")
    assert ev.itens_texto.endswith(" · a ponte de São Paulo parou de responder · via São Paulo")
    assert _pulso(sid_a, a["id"]) == "sumiu"

    # A vigia de verdade: roda enquanto houver sessão e desliga sozinha.
    monkeypatch.setattr(sp, "VIGIA_S", 0.01)
    sp.SESSOES[sid_b].ultimo_pulso -= 31
    spa.fundo.remove(vigia)
    await asyncio.wait_for(vigia, 5)
    assert sp.SESSOES == {} and sp._vigia_ligada is False
    assert len(await _eventos(db, historico.FECHOU)) == 2
    # Sessão nova liga outra vigia.
    _abriu_pela_sp(dono, a["id"])
    assert len(_vigias(spa.fundo)) == 1


async def test_vigia_nao_para_a_captura_de_quem_abriu_depois(spa, gente, db):
    """A SP ficou muda: a trava (30 s desde a última renovação) vence antes da
    vigia (mais de 30 s sem pulso) e outra pessoa abre o celular. A vigia fecha
    a sessão velha sem mandar o "stop": a captura é da sessão nova."""
    dono, confianca = _tc(gente.dono), _tc(gente.confianca)
    c = _cadastrar(dono)
    cid = c["id"]
    _, sid1 = _abriu_pela_sp(dono, cid)
    assert _pulso(sid1, cid) is None
    spa.amb.redis.agora += sessao.TRAVA_S + 1
    assert await sessao.ler_trava(cid) is None
    d2 = _abrir(confianca, cid).json()
    assert d2["substituiu"] is False and spa.amb.ctl.comandos == ["start", "start"]
    sp.SESSOES[sid1].ultimo_pulso -= sp.SEM_PULSO_S + 1
    assert await sp.varrer() == [sid1]
    assert spa.amb.ctl.comandos == ["start", "start"]
    assert (await sessao.ler_trava(cid))["sid"] == d2["sessao_id"]
    (ev,) = await _eventos(db, historico.FECHOU)
    assert ev.ator_id == gente.dono.id
    assert ev.itens_texto.endswith(
        " · a ponte de São Paulo parou de responder · via São Paulo · "
        + historico.MOTIVOS["captura_de_outra_sessao"]
    )
    # A sessão nova abre e segue; o /fim atrasado da velha não faz nada.
    r = _entrar(d2, cid).json()
    assert r["ok"] is True
    _fim(sid1, cid, "erro")
    assert _pulso(r["sid"], cid) is None
    # O fim da nova (a trava é dela) manda o stop como sempre.
    _fim(r["sid"], cid, "fechou")
    assert spa.amb.ctl.comandos == ["start", "start", "stop"]


async def test_fim_atrasado_da_sp_nao_para_a_captura_da_sessao_nova(spa, gente, db):
    """A mesma pessoa reabre depois que a trava venceu (o Abrir não vê a sessão
    velha, que não é marcada como substituída) e o /fim da velha chega depois."""
    dono = _tc(gente.dono)
    c = _cadastrar(dono)
    cid = c["id"]
    _, sid1 = _abriu_pela_sp(dono, cid)
    spa.amb.redis.agora += sessao.TRAVA_S + 1
    d2 = _abrir(dono, cid).json()
    assert d2["substituiu"] is False and sp.SESSOES[sid1].viva.parar_motivo is None
    _fim(sid1, cid, "erro")
    assert spa.amb.ctl.comandos == ["start", "start"]
    assert (await sessao.ler_trava(cid))["sid"] == d2["sessao_id"]
    (ev,) = await _eventos(db, historico.FECHOU)
    assert " · erro na ponte · via São Paulo · a tela não foi parada" in ev.itens_texto
    # A trava venceu e ninguém abriu: o fim manda o stop (a captura não fica ligada).
    r = _entrar(d2, cid).json()
    assert r["ok"] is True
    spa.amb.redis.agora += sessao.TRAVA_S + 1
    _fim(r["sid"], cid, "erro")
    assert spa.amb.ctl.comandos == ["start", "start", "stop"]
    evs = await _eventos(db, historico.FECHOU)
    assert len(evs) == 2 and "a tela não foi parada" not in evs[1].itens_texto


async def test_vigia_fecha_a_sessao_que_nunca_pulsou_como_nao_conectou(spa, gente, db):
    """A ponte desistiu do "entrar" depois da conferência daqui e o navegador
    não veio pela Alemanha (aba fechada): a sessão da SP nunca pulsa. A vigia a
    fecha em NUNCA_PULSOU_S com "não conectou" (não "a ponte de São Paulo
    parou", que é de quem pulsava) e manda o stop. A que pulsou segue até os 30 s."""
    assert sp.NUNCA_PULSOU_S < sp.SEM_PULSO_S
    assert "nao_conectou" in historico.MOTIVOS
    dono = _tc(gente.dono)
    a = _cadastrar(dono, "A", 7)
    b = _cadastrar(dono, "B", 8)
    _, sid_a = _abriu_pela_sp(dono, a["id"])
    _, sid_b = _abriu_pela_sp(dono, b["id"])
    assert _pulso(sid_b, b["id"]) is None
    for sid in (sid_a, sid_b):
        sp.SESSOES[sid].ultimo_pulso -= sp.NUNCA_PULSOU_S - 1
    assert await sp.varrer() == []
    for sid in (sid_a, sid_b):
        sp.SESSOES[sid].ultimo_pulso -= 2
    assert await sp.varrer() == [sid_a]
    assert list(sp.SESSOES) == [sid_b] and a["id"] not in sessao.VIVAS
    assert spa.amb.ctl.comandos == ["start", "start", "stop"]
    assert await sessao.ler_trava(a["id"]) is None
    (ev,) = await _eventos(db, historico.FECHOU)
    assert ev.itens_texto.startswith("A (Maria) · ")
    assert ev.itens_texto.endswith(f" · {historico.MOTIVOS['nao_conectou']} · via São Paulo")
    assert historico.MOTIVOS["ponte_sp_parou"] not in ev.itens_texto
    # A SP acordou atrasada: a sessão já não existe.
    assert _pulso(sid_a, a["id"]) == "sumiu"


# --------------------------------------------------------------- Abrir


async def test_abrir_devolve_ws_url_sp_so_com_endereco_e_segredo(spa, gente, monkeypatch):
    dono = _tc(gente.dono)
    c = _cadastrar(dono)
    _relatar()
    assert _abrir(dono, c["id"]).json()["ws_url_sp"] == f"{URL}/{c['id']}"
    s = get_settings()
    monkeypatch.setattr(s, "celulares_sp_token", "")
    d = _abrir(dono, c["id"]).json()
    assert d["ws_url_sp"] is None and d["ws_path"] == f"/api/celulares/{c['id']}/tela"
    casos = [
        ("", TOKEN, None),
        (URL, "", None),
        (URL, "curto-demais", None),
        ("https://tela-sp.example/tela", TOKEN, None),
        (" ws://localhost:8080/tela/ ", TOKEN, "ws://localhost:8080/tela/7"),
        (URL, TOKEN, f"{URL}/7"),
    ]
    for url, token, esperado in casos:
        monkeypatch.setattr(s, "celulares_sp_ws_url", url)
        monkeypatch.setattr(s, "celulares_sp_token", token)
        assert sp.endereco(7) == esperado, (url, token)


async def test_sp_so_e_oferecida_em_dia_com_o_celular(spa, gente, db, monkeypatch):
    """Sem relato recente da SP, com a linha do celular diferente no
    authorized_keys de lá, ou com aviso da vigia do túnel de lá: o Abrir não
    oferece a SP e o "entrar" responde 503 sem gastar o ticket (a SP devolve
    502 e o navegador cai na Alemanha com ele)."""
    monkeypatch.setattr(rota, "ABRIR_LIMITE", 100)
    dono = _tc(gente.dono)
    c = _cadastrar(dono)
    cid = c["id"]
    url = f"{URL}/{cid}"

    def oferecida() -> str | None:
        r = _abrir(dono, cid)
        assert r.status_code == 200, r.text
        return r.json()["ws_url_sp"]

    # Sem relato (a api reiniciou, ou a SP não relata): só a Alemanha.
    d = _abrir(dono, cid).json()
    assert d["ws_url_sp"] is None
    r = _entrar(d, cid)
    assert r.status_code == 503 and r.headers["cache-control"] == "no-store"
    assert d["ticket"] not in r.text and sp.SESSOES == {}
    _relatar()
    r = _entrar(d, cid).json()  # o ticket estava intacto
    assert r["ok"] is True
    _fim(r["sid"], cid, "fechou")
    assert oferecida() == url

    # Relato velho (a SP parou de relatar).
    sp.ESTADO.recebido -= sp.ESTADO_PRAZO_S + 1
    assert oferecida() is None
    _relatar()
    assert oferecida() == url

    # Chave trocada aqui: até a SP relatar o arquivo novo, a velha pode valer lá.
    velho = sp.ESTADO.authorized_keys
    r = dono.patch(
        f"/api/celulares/{cid}", json={"chave_publica": _chave_pub(17), "password": SENHA}
    )
    assert r.status_code == 200, r.text
    assert oferecida() is None
    _relatar(authorized_keys=velho)  # a busca de lá falhando: o arquivo velho fica
    assert oferecida() is None
    _relatar(authorized_keys=None)  # sem arquivo lá
    assert oferecida() is None
    # O arquivo daqui (com a porta do controle) não é o de lá.
    _relatar(authorized_keys=(spa.amb.pasta / "authorized_keys").read_text())
    assert oferecida() is None
    _relatar()
    assert oferecida() == url

    # Aviso da vigia do túnel de lá: trava o Abrir inteiro (como o daqui) e aparece na lista.
    imp = chaves.impressao(chaves.normalizar(_chave_pub(17)))
    antes = int((datetime.now(UTC) - timedelta(minutes=2)).timestamp())
    _relatar(f"lixo\n{antes} {imp} disputa\n")
    assert dono.get(f"/api/celulares/{cid}").json()["alerta"]["motivo"] == "disputa"
    r = _abrir(dono, cid)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "chave_em_dois_lugares"
    evs = await _eventos(db, historico.NAO_ABRIU)
    assert "dois lugares" in evs[-1].itens_texto
    # Liberar (com o segundo código) solta; o próximo relato sem o aviso também.
    r = dono.patch(f"/api/celulares/{cid}", json={"liberar_alerta": True, "password": SENHA})
    assert r.status_code == 200 and r.json()["alerta"] is None
    d = _abrir(dono, cid).json()
    assert d["ws_url_sp"] == url
    # Aviso novo depois do Abrir: o "entrar" não gasta o ticket; pela Alemanha abre.
    depois = int((datetime.now(UTC) + timedelta(seconds=5)).timestamp())
    _relatar(f"{depois} {imp} duas_conexoes\n")
    assert _entrar(d, cid).status_code == 503
    n = len(await _eventos(db, historico.FECHOU))
    with _ws(dono, cid, d["ticket"]) as ws:
        assert ws.receive_bytes() == BANNER
        ws.close()
        evs = await _esperar_evento(db, historico.FECHOU, n + 1)
    assert evs[-1].itens_texto.endswith(" · aba fechada")
    _relatar()
    assert dono.get(f"/api/celulares/{cid}").json()["alerta"] is None


async def test_sp_desistiu_do_entrar_devolve_o_ticket_para_a_alemanha(spa, gente, db, monkeypatch):
    """A DE demorou e a ponte da SP desistiu (fechou a conexão) antes da
    resposta: nada de sessão órfã segurando a trava, e o MESMO ticket abre a
    tela daqui (a queda do navegador)."""
    dono = _tc(gente.dono)
    c = _cadastrar(dono)
    _relatar()
    d = _abrir(dono, c["id"]).json()

    async def foi_embora(self) -> bool:
        return True

    with monkeypatch.context() as m:
        m.setattr(Request, "is_disconnected", foi_embora)
        r = _entrar(d, c["id"])
    assert r.json() == {"ok": False, "ws_code": 4500, "texto": "Erro na ponte"}
    assert sp.SESSOES == {} and c["id"] not in sessao.VIVAS
    assert _vigias(spa.fundo) == []
    assert await _eventos(db, historico.NAO_ABRIU) == []
    trava = await sessao.ler_trava(c["id"])
    assert trava["sid"] == d["sessao_id"]
    with _ws(dono, c["id"], d["ticket"]) as ws:
        assert ws.receive_bytes() == BANNER
        ws.close()
        assert await _esperar(lambda: spa.amb.ctl.comandos == ["start", "stop"])
        (ev,) = await _esperar_evento(db, historico.FECHOU)
    assert historico.VIA_SP not in ev.itens_texto
    # Devolvido uma vez só: gasto pela Alemanha, não volta.
    assert await sessao.usar_ticket(d["ticket"]) is None


async def test_pela_alemanha_continua_igual(spa, gente, db):
    """Com a SP ligada, o navegador que cai na tela daqui (a SP não abriu) usa o
    mesmo ticket e o fim sai como sempre, sem "via São Paulo"."""
    dono = _tc(gente.dono)
    c = _cadastrar(dono)
    _relatar()
    d = _abrir(dono, c["id"]).json()
    assert d["ws_url_sp"] == f"{URL}/{c['id']}"
    with _ws(dono, c["id"], d["ticket"]) as ws:
        assert ws.receive_bytes() == BANNER
        assert sp.SESSOES == {}
        ws.close()
        assert await _esperar(lambda: spa.amb.ctl.comandos == ["start", "stop"])
        (ev,) = await _esperar_evento(db, historico.FECHOU)
    assert ev.itens_texto.endswith(" · aba fechada")
    assert historico.VIA_SP not in ev.itens_texto


# --------------------------------------------------------------- a SP desistiu do entrar


async def test_sp_desistiu_depois_da_conferencia_a_alemanha_assume(spa, gente, db):
    """A ponte da SP desistiu do "entrar" DEPOIS que a DE registrou a sessão (a
    resposta chegou depois dos 4 s): a sessão da SP nunca pulsa. O navegador
    cai para a tela daqui com o MESMO ticket, já gasto, e o marcador deixa a
    tela daqui assumir: a sessão da SP some em silêncio (nem stop, nem FECHOU)
    e a trava e a captura passam para cá."""
    dono = _tc(gente.dono)
    c = _cadastrar(dono)
    cid = c["id"]
    d, sid = _abriu_pela_sp(dono, cid)
    velha = sp.SESSOES[sid].viva
    with _ws(dono, cid, d["ticket"]) as ws:
        assert ws.receive_bytes() == BANNER
        assert sp.SESSOES == {}
        assert sessao.VIVAS[cid].sid == sid and sessao.VIVAS[cid] is not velha
        assert (await sessao.ler_trava(cid))["sid"] == sid
        assert spa.amb.ctl.comandos == ["start"]
        assert await _eventos(db, historico.FECHOU) == []
        assert await _eventos(db, historico.NAO_ABRIU) == []
        ws.send_bytes(b"x")
        assert ws.receive_bytes() == b"x"
        # Pulso ou /fim atrasado da SP com o sid: a trava é da tela daqui, não mexe.
        assert _pulso(sid, cid) == "sumiu"
        assert (await sessao.ler_trava(cid))["sid"] == sid
        # Nem antes de a ponte daqui registrar a sessão (só as retomadas sabem).
        viva = sessao.VIVAS.pop(cid)
        _fim(sid, cid, "fechou")
        sessao.VIVAS[cid] = viva
        assert (await sessao.ler_trava(cid))["sid"] == sid
        assert await pendentes.ler() == {} and spa.amb.ctl.comandos == ["start"]
        ws.close()
        assert await _esperar(lambda: spa.amb.ctl.comandos == ["start", "stop"])
        (ev,) = await _esperar_evento(db, historico.FECHOU)
    assert ev.itens_texto.endswith(" · aba fechada")
    assert historico.VIA_SP not in ev.itens_texto
    # A vigia da SP não tem o que fechar; pulso e /fim atrasados da SP não mexem.
    assert await sp.varrer(time.monotonic() + 3600) == []
    assert _pulso(sid, cid) == "sumiu"
    _fim(sid, cid, "fechou")
    assert spa.amb.ctl.comandos == ["start", "stop"]
    assert len(await _eventos(db, historico.FECHOU)) == 1
    assert await pendentes.ler() == {}
    # O marcador é de uso único: o mesmo ticket não abre de novo.
    with _ws(dono, cid, d["ticket"]) as ws:
        assert _receber_ate_fechar(ws).code == 4401


async def test_sessao_da_sp_que_ja_pulsou_nao_e_retomada(spa, gente, db):
    """Com pulso, a SP está passando a tela: o mesmo ticket aqui é recusado
    como sempre (4401) e a sessão da SP segue."""
    dono = _tc(gente.dono)
    c = _cadastrar(dono)
    cid = c["id"]
    d, sid = _abriu_pela_sp(dono, cid)
    assert _pulso(sid, cid) is None
    with _ws(dono, cid, d["ticket"]) as ws:
        assert _receber_ate_fechar(ws).code == 4401
    assert sessao.VIVAS[cid] is sp.SESSOES[sid].viva
    assert _pulso(sid, cid) is None
    assert spa.amb.ctl.comandos == ["start"]
    (ev,) = await _eventos(db, historico.NAO_ABRIU)
    assert "ticket inválido" in ev.itens_texto
    assert await _eventos(db, historico.FECHOU) == []


async def test_retomada_so_da_mesma_pessoa_e_do_mesmo_celular(spa, gente, db):
    dono, confianca = _tc(gente.dono), _tc(gente.confianca)
    a = _cadastrar(dono, "A", 7)
    b = _cadastrar(dono, "B", 8)
    # Outra pessoa (também liberada) com o ticket do dono: 4401, e o marcador
    # se gasta (uso único): o dono, depois, também não assume.
    d, sid = _abriu_pela_sp(dono, a["id"])
    with _ws(confianca, a["id"], d["ticket"]) as ws:
        assert _receber_ate_fechar(ws).code == 4401
    assert sid in sp.SESSOES
    with _ws(dono, a["id"], d["ticket"]) as ws:
        assert _receber_ate_fechar(ws).code == 4401
    assert sessao.VIVAS[a["id"]] is sp.SESSOES[sid].viva
    _fim(sid, a["id"], "fechou")
    # Ticket do celular A na tela do celular B: 4401.
    d, sid = _abriu_pela_sp(dono, a["id"])
    with _ws(dono, b["id"], d["ticket"]) as ws:
        assert _receber_ate_fechar(ws).code == 4401
    assert sessao.VIVAS[a["id"]] is sp.SESSOES[sid].viva
    assert b["id"] not in sessao.VIVAS
    # Nenhuma recusa mexeu na captura: o stop é do /fim da 1ª sessão.
    assert spa.amb.ctl.comandos == ["start", "stop", "start"]
    assert len(await _eventos(db, historico.NAO_ABRIU)) == 3


async def test_retomada_espera_o_entrar_que_ainda_corre(spa, gente, db, monkeypatch):
    """O navegador chegou aqui com o "entrar" da SP ainda no meio (ticket gasto,
    marcador gravado, nada decidido): a tela daqui espera um pouco. O "entrar"
    viu que a SP foi embora e devolveu o ticket logo depois: abre por aqui."""
    dono = _tc(gente.dono)
    c = _cadastrar(dono)
    cid = c["id"]
    _relatar()
    d = _abrir(dono, cid).json()
    # O começo do "entrar" da SP: gastou o ticket e gravou o marcador.
    dados = await sessao.usar_ticket(d["ticket"])
    assert await sessao.marcar_retomada(d["ticket"], dados)
    k_marca = sessao.k_retomada(d["ticket"])
    with _ws(dono, cid, d["ticket"]) as ws:
        # A tela daqui leu o marcador e está esperando.
        assert await _esperar(lambda: k_marca not in spa.amb.redis.d)
        await asyncio.sleep(0.3)
        assert await sessao.devolver_ticket(d["ticket"], dados)
        assert ws.receive_bytes() == BANNER
        assert sp.SESSOES == {} and sessao.VIVAS[cid].sid == d["sessao_id"]
        ws.close()
        assert await _esperar(lambda: spa.amb.ctl.comandos == ["start", "stop"])
        (ev,) = await _esperar_evento(db, historico.FECHOU)
    assert historico.VIA_SP not in ev.itens_texto
    assert await sessao.usar_ticket(d["ticket"]) is None

    # Nada aparece (o "entrar" morreu no meio): passada a espera, 4401 como sempre.
    monkeypatch.setattr(rota, "RETOMADA_ESPERA_S", 0.3)
    d = _abrir(dono, cid).json()
    dados = await sessao.usar_ticket(d["ticket"])
    assert await sessao.marcar_retomada(d["ticket"], dados)
    with _ws(dono, cid, d["ticket"]) as ws:
        assert _receber_ate_fechar(ws).code == 4401
    assert spa.amb.ctl.comandos == ["start", "stop", "start"]


async def test_retomada_com_o_redis_piscando_deixa_a_sessao_da_sp_para_a_vigia(
    spa, gente, db, monkeypatch
):
    """A tela daqui lê a trava ANTES de tirar a sessão da SP. Se essa leitura
    falha (o Redis piscou), a tela fecha com 4500 e a sessão da SP continua
    lá: a vigia a fecha como "não conectou", manda o "stop" e grava o FECHOU.
    Antes, a sessão sumia sem "stop" nem FECHOU e a captura ficava ligada."""
    dono = _tc(gente.dono)
    c = _cadastrar(dono)
    cid = c["id"]
    d, sid = _abriu_pela_sp(dono, cid)
    original = sessao.ler_trava

    async def piscou(celular_id):
        raise ConnectionError("redis piscou")

    monkeypatch.setattr(sessao, "ler_trava", piscou)
    with _ws(dono, cid, d["ticket"]) as ws:
        assert _receber_ate_fechar(ws).code == 4500
    monkeypatch.setattr(sessao, "ler_trava", original)
    assert sessao.k_retomada(d["ticket"]) not in spa.amb.redis.d
    assert sid in sp.SESSOES and sessao.VIVAS[cid] is sp.SESSOES[sid].viva
    assert (await sessao.ler_trava(cid))["sid"] == sid
    assert spa.amb.ctl.comandos == ["start"]
    assert await sp.varrer(time.monotonic() + sp.NUNCA_PULSOU_S + 1) == [sid]
    assert spa.amb.ctl.comandos == ["start", "stop"]
    assert sp.SESSOES == {} and cid not in sessao.VIVAS
    assert await sessao.ler_trava(cid) is None
    (ev,) = await _eventos(db, historico.FECHOU)
    assert ev.itens_texto.endswith(f" · {historico.MOTIVOS['nao_conectou']} · via São Paulo")


async def test_abrir_de_novo_durante_o_entrar_a_sessao_da_sp_fica_para_a_vigia(spa, gente, db):
    """O "entrar" da SP leu a trava X e ainda corre; a mesma pessoa clica
    Abrir de novo (trava Y; X ainda não está em VIVAS, ninguém a marca); o
    "entrar" termina e registra X; a tela daqui, com o ticket de X, confere a
    trava ANTES de retomar: é a Y, recusa (4409) e X fica para a vigia, que a
    fecha sem "stop" (a captura é da Y) e com o FECHOU via São Paulo. Antes,
    X sumia em silêncio: ABRIU sem FECHOU."""
    dono = _tc(gente.dono)
    c = _cadastrar(dono)
    cid = c["id"]
    _relatar()
    d = _abrir(dono, cid).json()
    # O começo do "entrar": gastou o ticket, gravou o marcador e leu a trava X.
    dados = await sessao.usar_ticket(d["ticket"])
    assert await sessao.marcar_retomada(d["ticket"], dados)
    trava_x = await sessao.ler_trava(cid)
    with _ws(dono, cid, d["ticket"]) as ws:
        assert await _esperar(lambda: sessao.k_retomada(d["ticket"]) not in spa.amb.redis.d)
        d2 = _abrir(dono, cid).json()  # Abrir de novo (mesma pessoa): trava Y
        assert d2["substituiu"] is True and d2["sessao_id"] != d["sessao_id"]
        sid_x = _registrar_como_o_entrar(cid, trava_x, gente.dono)  # o "entrar" termina
        assert _receber_ate_fechar(ws).code == 4409
    assert sid_x == d["sessao_id"] and sid_x in sp.SESSOES
    (nao,) = await _eventos(db, historico.NAO_ABRIU)
    assert historico.MOTIVOS["sessao_trocada"] in nao.itens_texto
    assert await sp.varrer(time.monotonic() + sp.NUNCA_PULSOU_S + 1) == [sid_x]
    assert spa.amb.ctl.comandos == ["start", "start"]
    assert (await sessao.ler_trava(cid))["sid"] == d2["sessao_id"]
    assert len(await _eventos(db, historico.ABRIU)) == 2
    (ev,) = await _eventos(db, historico.FECHOU)
    assert ev.itens_texto.endswith(
        f" · {historico.MOTIVOS['nao_conectou']} · via São Paulo · "
        + historico.MOTIVOS["captura_de_outra_sessao"]
    )


# --------------------------------------------------------------- a api reiniciou


async def test_api_reiniciada_o_1o_pulso_solta_a_trava_e_marca_a_captura(
    spa, gente, db, monkeypatch
):
    """A api reiniciou (publicação) com a sessão pela SP aberta: sp.SESSOES é
    do processo e some. O 1º pulso (sid que a api nova não conhece) responde
    "sumiu", solta a trava daquela sessão e marca a captura para a vigia do
    stop pendente. O pulso seguinte e o /fim não remarcam."""
    relogio = [1_000_000.0]
    monkeypatch.setattr(pendentes, "_agora", lambda: relogio[0])
    dono = _tc(gente.dono)
    c = _cadastrar(dono)
    cid = c["id"]
    _, sid = _abriu_pela_sp(dono, cid)
    assert _pulso(sid, cid) is None
    _reiniciar(spa)
    assert _pulso(sid, cid) == "sumiu"
    assert await sessao.ler_trava(cid) is None
    marca = (await pendentes.ler())[cid]
    assert marca["motivo"] == "captura_sem_sessao"
    assert len(_vigias_pendentes(spa.fundo)) == 1
    relogio[0] += 5
    assert _pulso(sid, cid) == "sumiu"
    _fim(sid, cid, "sumiu")
    assert (await pendentes.ler())[cid] == marca
    assert len(_vigias_pendentes(spa.fundo)) == 1
    assert spa.amb.ctl.comandos == ["start"]
    # A vigia: a tela continua ligada; manda o stop e grava como Sistema.
    spa.amb.ctl.respostas["status"] = "ok ligado"
    relogio[0] += pendentes.IDADE_MIN_S
    assert await pendentes.rodada() == {cid: "parou"}
    assert spa.amb.ctl.comandos == ["start", "status", "stop"]
    (ev,) = await _eventos(db, historico.PAROU_PENDENTE)
    assert historico.MOTIVOS["captura_sem_sessao"] in ev.itens_texto


async def test_api_reiniciada_o_fim_solta_a_trava_e_marca_a_captura(spa, gente, db, monkeypatch):
    """Sem pulso antes (a SP fechou durante a reinicialização): o /fim com o
    sid desconhecido faz o mesmo. Trava de outra sessão (alguém abriu depois)
    ou Redis fora: não solta nem marca."""
    dono = _tc(gente.dono)
    c = _cadastrar(dono)
    cid = c["id"]
    _, sid = _abriu_pela_sp(dono, cid)
    _reiniciar(spa)
    _fim(sid, cid, "fechou")
    assert await sessao.ler_trava(cid) is None
    assert (await pendentes.ler())[cid]["motivo"] == "captura_sem_sessao"
    assert len(_vigias_pendentes(spa.fundo)) == 1
    assert spa.amb.ctl.comandos == ["start"]

    spa.amb.redis.d.pop(pendentes.K_PENDENTES)
    _, sid2 = _abriu_pela_sp(dono, cid)
    _reiniciar(spa)
    d3 = _abrir(dono, cid).json()  # depois de subir: trava nova
    assert _pulso(sid2, cid) == "sumiu"
    _fim(sid2, cid, "erro")
    assert (await sessao.ler_trava(cid))["sid"] == d3["sessao_id"]
    assert await pendentes.ler() == {}

    async def _sem_redis():
        raise ConnectionError("redis fora")

    redis_certo = sessao._redis
    monkeypatch.setattr(sessao, "_redis", _sem_redis)
    assert _pulso(sid, cid) == "sumiu"
    _fim(sid, cid, "erro")
    monkeypatch.setattr(sessao, "_redis", redis_certo)
    assert (await sessao.ler_trava(cid))["sid"] == d3["sessao_id"]
    assert await pendentes.ler() == {}


async def test_ticket_devolvido_nao_passa_do_vencimento_original(spa, gente):
    dono = _tc(gente.dono)
    c = _cadastrar(dono)
    d = _abrir(dono, c["id"]).json()
    r = spa.amb.redis
    t = d["ticket"]
    k = sessao.k_ticket(t)
    dados = json.loads(r.d[k])
    # O vencimento vai no ticket, nunca depois do prazo do Redis.
    assert sessao.TICKET_S - 5 < dados["exp"] - time.time() <= sessao.TICKET_S
    assert await sessao.usar_ticket(t) == dados
    # Com folga: os 20 s de sempre (não os 60 de novo).
    assert await sessao.devolver_ticket(t, dados)
    assert r.venc[k] == r.agora + sessao.TICKET_DEVOLVIDO_S
    assert await sessao.usar_ticket(t) == dados
    # Faltando 7 s e pouco: só os 7.
    perto = {**dados, "exp": time.time() + 7.5}
    assert await sessao.devolver_ticket(t, perto)
    assert r.venc[k] == r.agora + 7
    await sessao.usar_ticket(t)
    # Já vencido: não volta, nem o marcador nasce.
    vencido = {**dados, "exp": time.time() - 1}
    assert not await sessao.devolver_ticket(t, vencido)
    assert not await sessao.marcar_retomada(t, vencido)
    assert k not in r.d and sessao.k_retomada(t) not in r.d
    # Ticket de antes da publicação (sem "exp"): 20 s.
    velho = {x: v for x, v in dados.items() if x != "exp"}
    assert await sessao.devolver_ticket(t, velho)
    assert r.venc[k] == r.agora + sessao.TICKET_DEVOLVIDO_S
    # O marcador: chave com o sha256 (nunca o ticket puro), {u, c, s}, até 20 s
    # e nunca além do ticket.
    km = sessao.k_retomada(t)
    assert t not in km
    assert await sessao.marcar_retomada(t, dados)
    assert r.venc[km] == r.agora + sessao.RETOMADA_S
    assert json.loads(r.d[km]) == {"u": dados["u"], "c": dados["c"], "s": dados["s"]}
    assert await sessao.marcar_retomada(t, perto)
    assert r.venc[km] == r.agora + 7
    assert all(t not in chave and t not in v for chave, v in r.d.items() if chave != k)
