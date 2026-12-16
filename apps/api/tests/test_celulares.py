"""Admin › Celulares (09/12/2026): a tela do celular de prontidão.

O que estes testes seguram (plano do dono em relatorios/celulares_prontidao/plano.md):
- só o dono e os admins de CELULARES_USUARIOS (pelo id) entram (todo admin
  NÃO); trocar e-mail não dá a ninguém o lugar do dono nem o do admin da lista;
- M-975 (16/12/2026): a caixinha `celulares` Ver do grupo dá só a LISTA e a
  ficha, sem a configuração (campo por campo); o resto continua recusado;
- "Abrir" pede o segundo código (a senha extra), conta os erros e freia; gravar
  chave/senha da tela, reativar e liberar o aviso também pedem;
- o ticket é de uso único, vence em 60 s e só vale para a pessoa e o celular;
- uma sessão por celular; a mesma pessoa abrindo de novo substitui a velha;
- a ponte passa os bytes nos dois sentidos (servidor RFB de mentira);
- "start" no Abrir, "stop" no Encerrar e ao fechar a tela (controle de mentira);
- tempo máximo, sem uso, celular caindo e desativação fecham a sessão;
- o "stop" que não chega (celular fora do ar) fica pendente no Redis e a vigia
  o manda de novo quando o celular volta, menos se alguém abriu; a lista marca
  a tela ligada sem sessão; a marca vence em 2 h e volta no boot da api;
- o authorized_keys: só "restrict,port-forwarding" + as DUAS portas do celular,
  desativado sai, chave com opções/quebra de linha é recusada;
- o Histórico: abrir, falhas, encerrar e o fim da sessão, com quem e qual celular;
- o túnel pela VPN (10/12/2026): o aviso do intermediário do "IP no celular"
  aparece só no celular ativo, com chave, sem sessão e sem sinal, e só se veio
  depois do último sinal; Redis do recurso fora = sem aviso; o Abrir fora do ar
  diz a causa provável (resposta e Histórico);
- a vigia do túnel (vigia.sh) com /proc, log e relógio de mentira: derruba a
  conexão sem túnel, avisa a mesma chave em dois lugares e a disputa, e o aviso
  bloqueia o Abrir até alguém liberar.

Nada de banco ou Redis de verdade: o Redis é de mentira (com relógio), e o
controle e a tela do celular são servidores TCP de mentira em 127.0.0.1.
"""

# ruff: noqa: S105, S106  (senhas e chaves de teste, nada real)

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import socket
import struct
import subprocess
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from starlette.websockets import WebSocketDisconnect

from app.celulares import acesso, chaves, controle, historico, pendentes, ponte, sessao, vpn
from app.config import get_settings
from app.ip_celular import servico as ipcel
from app.main import app
from app.models import HistoricoAlteracao, HistoricoEvento, UserRole, UserStatus
from app.routers import celulares as rota
from app.security import senha_extra
from app.security.jwt import issue_session_token

SENHA = "codigo-de-teste-9"
ORIGEM = "http://localhost:3000"
BANNER = b"RFB 003.008\n"


def _chave_pub(semente: int, comentario: str = "u0_a1@localhost") -> str:
    blob = struct.pack(">I", 11) + b"ssh-ed25519" + struct.pack(">I", 32) + bytes([semente]) * 32
    return f"ssh-ed25519 {base64.b64encode(blob).decode()} {comentario}"


# --------------------------------------------------------------- de mentira


class RedisFalso:
    """O pedaço do Redis que a tela usa, com prazo e um relógio que o teste anda."""

    def __init__(self):
        self.d: dict[str, str] = {}
        self.venc: dict[str, float] = {}
        self.agora = 1000.0

    def _vivo(self, k):
        v = self.venc.get(k)
        if v is not None and self.agora >= v:
            self.d.pop(k, None)
            self.venc.pop(k, None)
        return k in self.d

    async def get(self, k):
        return self.d.get(k) if self._vivo(k) else None

    async def set(self, k, v, ex=None, nx=False):
        if nx and self._vivo(k):
            return None
        self.d[k] = v
        if ex:
            self.venc[k] = self.agora + ex
        else:
            self.venc.pop(k, None)
        return True

    async def getdel(self, k):
        v = await self.get(k)
        self.d.pop(k, None)
        self.venc.pop(k, None)
        return v

    async def delete(self, *ks):
        n = 0
        for k in ks:
            if self._vivo(k):
                n += 1
            self.d.pop(k, None)
            self.venc.pop(k, None)
        return n

    async def expire(self, k, s, nx=False):
        if not self._vivo(k):
            return False
        if nx and k in self.venc:
            return False
        self.venc[k] = self.agora + s
        return True

    async def incr(self, k):
        v = int(await self.get(k) or 0) + 1
        self.d[k] = str(v)
        return v

    # Hash (a marca do stop pendente, app/celulares/pendentes.py).
    def _hash(self, k, criar=False) -> dict:
        if not self._vivo(k):
            if not criar:
                return {}
            self.d[k] = {}
        return self.d[k]

    async def hset(self, k, campo, v):
        h = self._hash(k, criar=True)
        novo = campo not in h
        h[campo] = v
        return int(novo)

    async def hsetnx(self, k, campo, v):
        h = self._hash(k, criar=True)
        if campo in h:
            return 0
        h[campo] = v
        return 1

    async def hget(self, k, campo):
        return self._hash(k).get(campo)

    async def hgetall(self, k):
        return dict(self._hash(k))

    async def hdel(self, k, *campos):
        h = self._hash(k)
        n = sum(1 for c in campos if h.pop(c, None) is not None)
        if k in self.d and not h:  # o Redis apaga o hash que fica vazio
            self.d.pop(k, None)
            self.venc.pop(k, None)
        return n

    # Lista (os avisos do túnel pela VPN que o intermediário grava, app/celulares/vpn.py).
    async def lpush(self, k, *vs):
        if not self._vivo(k):
            self.d[k] = []
        for v in vs:
            self.d[k].insert(0, v)
        return len(self.d[k])

    async def lrange(self, k, ini, fim):
        if not self._vivo(k):
            return []
        lst = self.d[k]
        return list(lst[ini : (len(lst) if fim == -1 else fim + 1)])


class Servidor:
    """Servidor TCP de mentira numa thread (o controle ou a tela do celular)."""

    def __init__(self, tratar):
        self.tratar = tratar
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(16)
        self.porta = self.sock.getsockname()[1]
        self.comandos: list[str] = []
        self.respostas: dict[str, str | None] = {
            "start": "ok ligado",
            "stop": "ok desligado",
            "status": "ok desligado",
        }
        self.recebido = bytearray()
        self.conexoes: list[socket.socket] = []
        self.parado = False
        threading.Thread(target=self._aceitar, daemon=True).start()

    def _aceitar(self):
        while not self.parado:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            self.conexoes.append(c)
            threading.Thread(target=self.tratar, args=(self, c), daemon=True).start()

    def derrubar_conexoes(self):
        for c in self.conexoes:
            try:
                c.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            c.close()

    def fechar(self):
        self.parado = True
        self.sock.close()
        self.derrubar_conexoes()


def _tratar_controle(srv: Servidor, c: socket.socket):
    c.settimeout(5)
    linha = b""
    try:
        while not linha.endswith(b"\n"):
            parte = c.recv(64)
            if not parte:
                break
            linha += parte
        cmd = linha.decode().strip()
        srv.comandos.append(cmd)
        resposta = srv.respostas.get(cmd, "erro comando")
        if resposta is not None:  # None = o controle aceitou e ficou calado
            c.sendall(resposta.encode() + b"\n")
    except OSError:
        pass
    finally:
        c.close()


def _tratar_tela(srv: Servidor, c: socket.socket):
    try:
        c.sendall(BANNER)
        while True:
            dados = c.recv(65536)
            if not dados:
                break
            srv.recebido.extend(dados)
            c.sendall(dados)
    except OSError:
        pass
    finally:
        c.close()


# --------------------------------------------------------------- ambiente


@pytest.fixture(autouse=True)
async def _limpa_celulares(db):
    await db.execute(text("DELETE FROM celulares"))
    await db.commit()
    yield
    await db.execute(text("DELETE FROM celulares"))
    await db.commit()


@pytest.fixture
def amb(monkeypatch, tmp_path):
    r = RedisFalso()

    async def _r():
        return r

    monkeypatch.setattr(sessao, "_redis", _r)
    monkeypatch.setattr(senha_extra, "_redis", _r)
    # O Redis do recurso "IP no celular" (os avisos do túnel pela VPN): o mesmo de mentira.
    monkeypatch.setattr(vpn, "_redis", _r)
    monkeypatch.setattr(vpn, "_fora_ate", 0.0)
    cfg = SimpleNamespace(
        valuation_password=SENHA,
        jwt_secret="segredo-de-teste",
        valuation_unlock_ttl_seconds=900,
        nfse_unlock_ttl_seconds=1800,
    )
    monkeypatch.setattr(senha_extra, "get_settings", lambda: cfg)
    s = get_settings()
    monkeypatch.setattr(s, "celulares_chaves_dir", str(tmp_path / "chaves"))
    monkeypatch.setattr(s, "celulares_publico_dir", str(tmp_path / "publico"))
    ctl = Servidor(_tratar_controle)
    tela = Servidor(_tratar_tela)
    monkeypatch.setattr(controle, "endereco_ctl", lambda cid: ("127.0.0.1", ctl.porta))
    monkeypatch.setattr(controle, "endereco_vnc", lambda cid: ("127.0.0.1", tela.porta))
    monkeypatch.setattr(ponte, "VIGIA_S", 0.05)
    monkeypatch.setattr(ponte, "RENOVAR_S", 0.2)
    monkeypatch.setattr(ponte, "limites", lambda: (60.0, 60.0))
    controle._cache.clear()
    sessao.VIVAS.clear()
    pendentes._vigia_ligada = False
    yield SimpleNamespace(
        redis=r, ctl=ctl, tela=tela, cfg=cfg, pasta=tmp_path / "chaves", tmp=tmp_path
    )
    ctl.fechar()
    tela.fechar()
    controle._cache.clear()
    sessao.VIVAS.clear()
    pendentes._vigia_ligada = False


@pytest.fixture
async def gente(make_user, monkeypatch):
    g = SimpleNamespace(
        dono=await make_user(email="owner@davinci-test.com", role=UserRole.ADMIN),
        confianca=await make_user(email="confianca@davinci-test.com", role=UserRole.ADMIN),
        admin=await make_user(role=UserRole.ADMIN),
        comum=await make_user(
            role=UserRole.USER, permissions={"celulares": {"view": True, "edit": True}}
        ),
    )
    # A lista leva o ID (o e-mail se troca na tela de Usuários).
    monkeypatch.setattr(get_settings(), "celulares_usuarios", f" {str(g.confianca.id).upper()} ")
    return g


def _tc(user=None) -> TestClient:
    tc = TestClient(app, base_url="http://testserver")
    if user is not None:
        token, _, _ = issue_session_token(sub=user.open_id, role=user.role.value)
        tc.cookies.set(get_settings().cookie_name, token)
    return tc


def _cadastrar(tc: TestClient, nome="Atlas 1", semente=7, **extra) -> dict:
    corpo = {"nome": nome, "titular": "Maria", "senha_vnc": "Ab3dE5gH", **extra}
    if semente is not None:
        corpo.setdefault("chave_publica", _chave_pub(semente))
    if corpo.get("senha_vnc") is None:
        corpo.pop("senha_vnc")
    corpo.setdefault("password", SENHA)
    r = tc.post("/api/celulares", json=corpo)
    assert r.status_code == 201, r.text
    return r.json()


def _abrir(tc: TestClient, cid: int, senha: str = SENHA):
    return tc.post(f"/api/celulares/{cid}/abrir", json={"password": senha})


def _ws(tc: TestClient, cid: int, ticket: str | None, *, origem=ORIGEM, protocolos=None):
    headers = {"origin": origem} if origem else {}
    if protocolos is None:
        protocolos = ["binary", f"tkt.{ticket}"] if ticket else ["binary"]
    return tc.websocket_connect(
        f"/api/celulares/{cid}/tela", subprotocols=protocolos, headers=headers
    )


async def _esperar(cond, segundos=5.0):
    fim = time.monotonic() + segundos
    while time.monotonic() < fim:
        if cond():
            return True
        await asyncio.sleep(0.03)
    return cond()


async def _eventos(db, acao=None) -> list[HistoricoEvento]:
    q = (
        select(HistoricoEvento)
        .where(HistoricoEvento.tela == historico.TELA)
        .execution_options(populate_existing=True)
    )
    if acao:
        q = q.where(HistoricoEvento.acao == acao)
    return list((await db.execute(q.order_by(HistoricoEvento.id))).scalars())


async def _esperar_evento(db, acao, n=1, segundos=5.0) -> list[HistoricoEvento]:
    fim = time.monotonic() + segundos
    while time.monotonic() < fim:
        evs = await _eventos(db, acao)
        if len(evs) >= n:
            return evs
        await asyncio.sleep(0.05)
    return await _eventos(db, acao)


def _receber_ate_fechar(ws, limite=200) -> WebSocketDisconnect:
    for _ in range(limite):
        try:
            ws.receive_bytes()
        except WebSocketDisconnect as e:
            return e
    raise AssertionError("a tela não fechou")


# --------------------------------------------------------------- quem pode


def test_regra_de_acesso(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "celulares_usuarios", "")
    dono = SimpleNamespace(
        id="1", open_id=s.owner_open_id, email="x@y", role=UserRole.ADMIN, status=UserStatus.ACTIVE
    )
    outro = SimpleNamespace(
        id="2", open_id="email:o@y", email="o@y", role=UserRole.ADMIN, status=UserStatus.ACTIVE
    )
    assert acesso.liberado(dono) and not acesso.liberado(outro)  # lista vazia = só o dono
    # E-mail na lista NÃO vale (se troca na tela de Usuários); só o id.
    monkeypatch.setattr(s, "celulares_usuarios", " O@Y , 3 ")
    assert not acesso.liberado(outro)
    uid = "3f1c0a5e-7d22-4f7b-9a63-0c1d2e3f4a5b"
    pelo_id = SimpleNamespace(
        id=uid, open_id="email:z@y", email="z@y", role=UserRole.ADMIN, status=UserStatus.ACTIVE
    )
    assert not acesso.liberado(pelo_id)
    monkeypatch.setattr(s, "celulares_usuarios", f"o@y, {uid.upper()}")
    assert acesso.liberado(pelo_id) and not acesso.liberado(outro)
    comum = SimpleNamespace(**{**vars(outro), "role": UserRole.USER})
    suspenso = SimpleNamespace(**{**vars(outro), "status": UserStatus.SUSPENDED})
    dono_suspenso = SimpleNamespace(**{**vars(dono), "status": UserStatus.SUSPENDED})
    assert not acesso.liberado(comum)
    assert not acesso.liberado(suspenso)
    assert not acesso.liberado(dono_suspenso)
    assert not acesso.liberado(None)


async def test_rotas_so_para_o_dono_e_a_lista(amb, gente, make_user):
    assert _tc().get("/api/celulares").status_code == 401
    r = _tc(gente.admin).get("/api/celulares")
    assert r.status_code == 403 and r.json()["detail"]["code"] == "celulares_restrito"
    # M-975: sem a caixinha Ver do grupo, nada (como antes). `gente.comum` tem a caixinha: só VÊ
    # (test_grupo_so_ve_a_lista_sem_a_configuracao).
    sem = await make_user(role=UserRole.USER, permissions={"celulares": {"view": False}})
    r = _tc(sem).get("/api/celulares")
    assert r.status_code == 403 and r.json()["detail"]["code"] == "celulares_restrito"
    for p in (gente.dono, gente.confianca):
        r = _tc(p).get("/api/celulares")
        assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    # O menu lê a mesma regra no /me (vem sempre, true ou false): `celulares` = abre;
    # `celulares_ver` = vê a lista (M-975).
    me = {
        nome: _tc(p).get("/api/auth/me").json()
        for nome, p in (("dono", gente.dono), ("admin", gente.admin), ("comum", gente.comum))
    }
    me["sem"] = _tc(sem).get("/api/auth/me").json()
    assert {n: (m["celulares"], m["celulares_ver"]) for n, m in me.items()} == {
        "dono": (True, True),
        "admin": (False, False),
        "comum": (False, True),
        "sem": (False, False),
    }
    # Nem o Abrir nem a tela passam para quem não está na lista.
    c = _cadastrar(_tc(gente.dono))
    r = _abrir(_tc(gente.admin), c["id"])
    assert r.status_code == 403 and r.json()["detail"]["code"] == "celulares_restrito"
    assert amb.ctl.comandos == []


def test_quem_ve_a_lista(monkeypatch):
    """M-975: `ve_a_lista` = quem abre OU a pessoa ativa com a caixinha `celulares` Ver. A IA do
    Gerentão (administradora, com a caixinha que fosse) nunca."""
    s = get_settings()
    monkeypatch.setattr(s, "celulares_usuarios", "")
    ver = {"celulares": {"view": True, "edit": False, "delete": False}}

    def gente_(**kw):
        base = {
            "id": "9",
            "open_id": "email:p@y",
            "role": UserRole.USER,
            "status": UserStatus.ACTIVE,
            "permissions": {},
        }
        return SimpleNamespace(**{**base, **kw})

    dono = gente_(open_id=s.owner_open_id, role=UserRole.ADMIN)
    assert acesso.ve_a_lista(dono) and acesso.liberado(dono)
    comum = gente_(permissions=ver)
    assert acesso.ve_a_lista(comum) and not acesso.liberado(comum)
    assert acesso.ve_a_lista(gente_(role=UserRole.ADMIN, permissions=ver))
    # Sem a caixinha, nem o administrador fora da lista do dono (como hoje).
    assert not acesso.ve_a_lista(gente_(role=UserRole.ADMIN))
    assert not acesso.ve_a_lista(gente_())
    assert not acesso.ve_a_lista(gente_(permissions={"celulares": {"edit": True}}))
    assert not acesso.ve_a_lista(gente_(permissions={"celulares": True}))
    assert not acesso.ve_a_lista(gente_(permissions=None))
    assert not acesso.ve_a_lista(gente_(permissions=ver, status=UserStatus.SUSPENDED))
    ia = gente_(open_id="gerente:7", role=UserRole.ADMIN, permissions=ver)
    assert not acesso.ve_a_lista(ia) and not acesso.liberado(ia)
    assert not acesso.ve_a_lista(None)


# O que quem só vê recebe de cada celular (fora `CONFIGURACAO`, que vem vazia).
LIVRES = {
    "id",
    "nome",
    "titular",
    "lojas",
    "observacao",
    "ativo",
    "estado",
    "online",
    "tela_ligada",
    "ultimo_sinal_em",
    "sessao",
    "criado_em",
    "atualizado_em",
}


async def test_grupo_so_ve_a_lista_sem_a_configuracao(amb, gente, make_user, monkeypatch):
    """M-975 (dono, 16/12/2026): a caixinha `celulares` Ver dá a lista e a ficha SEM a
    configuração. Conferido campo por campo, com o aviso da chave em dois lugares e o da VPN
    ligados (os dois somem para quem só vê). Abrir, cadastrar, editar, /servidor, encerrar e a tela
    continuam recusados; o dono segue vendo tudo."""
    dono = _tc(gente.dono)
    c = _cadastrar(dono, lojas="Loja A", observacao="na casa da Maria")
    agora = datetime.now(UTC)
    monkeypatch.setattr(
        rota,
        "_alerta",
        lambda cel, avisos: rota.AlertaOut(quando=agora, motivo="dois_lugares", texto="x"),
    )

    async def suspeitas(cels, **kw):
        return {x.id: vpn.Suspeita(quando=agora, loja="Loja VPN") for x in cels}

    monkeypatch.setattr(rota.vpn, "suspeitas", suspeitas)
    monkeypatch.setattr(rota.vpn, "candidato", lambda cel, **kw: True)

    completo = dono.get("/api/celulares").json()[0]
    # O dono vê a configuração (o teste só vale se ela existe).
    assert completo["tem_chave"] is True and completo["tem_senha_vnc"] is True
    assert completo["impressao_chave"] and completo["porta_vnc"] and completo["porta_ctl"]
    assert completo["alerta"] and completo["vpn_suspeita"]
    assert set(completo) == LIVRES | rota.CONFIGURACAO

    for p in (
        gente.comum,
        await make_user(role=UserRole.ADMIN, permissions={"celulares": {"view": True}}),
    ):
        ve = _tc(p)
        for url in ("/api/celulares", f"/api/celulares/{c['id']}"):
            r = ve.get(url)
            assert r.status_code == 200, (url, r.text)
            assert r.headers["cache-control"] == "no-store"
            item = r.json()[0] if url == "/api/celulares" else r.json()
            assert set(item) == LIVRES | rota.CONFIGURACAO, url
            for campo in rota.CONFIGURACAO:
                assert item[campo] is None, (url, campo)
            for campo in ("id", "nome", "titular", "lojas", "observacao", "ativo", "estado"):
                assert item[campo] == completo[campo], (url, campo)
            # Nada da chave, da impressão, da senha da tela nem do segundo código no texto.
            for segredo in (
                "Ab3dE5gH",
                SENHA,
                completo["impressao_chave"],
                _chave_pub(7).split(" ")[1],
                "Loja VPN",
                "dois_lugares",
            ):
                assert segredo not in r.text, (url, segredo)

        # O resto continua só de quem abre.
        for metodo, url, corpo in (
            ("GET", "/api/celulares/servidor", None),
            ("POST", "/api/celulares", {"nome": "Novo", "titular": "Ana"}),
            ("PATCH", f"/api/celulares/{c['id']}", {"nome": "Trocado"}),
            ("POST", f"/api/celulares/{c['id']}/abrir", {"password": SENHA}),
            ("POST", f"/api/celulares/{c['id']}/encerrar", None),
        ):
            r = ve.request(metodo, url, json=corpo)
            assert r.status_code == 403, (metodo, url, r.status_code)
            assert r.json()["detail"]["code"] in ("admin_only", "celulares_restrito")
        # A tela (WebSocket) também: nem com um ticket do dono.
        d = _abrir(dono, c["id"]).json()
        with pytest.raises(WebSocketDisconnect) as e:
            with _ws(ve, c["id"], d["ticket"]):
                pass
        assert e.value.code == 1008
        dono.post(f"/api/celulares/{c['id']}/encerrar")
    assert dono.get(f"/api/celulares/{c['id']}").json()["nome"] == "Atlas 1"
    assert amb.ctl.comandos.count("start") == 2  # só os dois Abrir do dono


# --------------------------------------------------------------- chaves


def test_chave_normaliza_e_recusa_injecao():
    boa = _chave_pub(5, 'comentario com "aspas" e espacos')
    n = chaves.normalizar("  " + boa + "  ")
    assert n == " ".join(_chave_pub(5).split(" ")[:2])
    ruins = [
        f'command="/bin/sh" {_chave_pub(5)}',
        f"restrict {_chave_pub(5)}",
        _chave_pub(5) + '\nrestrict,permitlisten="0.0.0.0:22" ' + _chave_pub(6),
        _chave_pub(5).replace(" ", "\t", 1),
        _chave_pub(5)[:30] + "\r" + _chave_pub(5)[30:],
        _chave_pub(5) + "\x00",
        "ssh-rsa " + _chave_pub(5).split(" ")[1],
        "ssh-ed25519 nao-e-base64!",
        _chave_pub(5, "comentário"),
        "ssh-ed25519 " + base64.b64encode(b"x" * 51).decode(),
        "ssh-ed25519 "
        + base64.b64encode(
            struct.pack(">I", 11) + b"ssh-ed25519" + struct.pack(">I", 31) + b"x" * 31
        ).decode(),
        "ssh-ed25519",
        "",
        None,
    ]
    for t in ruins:
        with pytest.raises(chaves.ChaveInvalidaError):
            chaves.normalizar(t)
    assert chaves.impressao(n).startswith("SHA256:")
    # Colada do terminal, com a quebra de linha do fim: aceita (a linha é remontada).
    assert chaves.normalizar(_chave_pub(5) + "\r\n") == n


def test_linha_do_authorized_keys_so_abre_as_portas_do_celular():
    c = [
        SimpleNamespace(id=7, ativo=True, chave_publica=_chave_pub(7, "qualquer coisa")),
        SimpleNamespace(id=3, ativo=True, chave_publica=_chave_pub(3)),
        SimpleNamespace(id=9, ativo=False, chave_publica=_chave_pub(9)),
        SimpleNamespace(id=4, ativo=True, chave_publica=None),
    ]
    texto = chaves.conteudo(c)
    linhas = [x for x in texto.splitlines() if not x.startswith("#")]
    b64_7 = _chave_pub(7).split(" ")[1]
    assert linhas == [
        f'restrict,port-forwarding,permitlisten="0.0.0.0:15903",permitlisten="0.0.0.0:16903" '
        f"ssh-ed25519 {_chave_pub(3).split(' ')[1]} davinci-celular-3",
        f'restrict,port-forwarding,permitlisten="0.0.0.0:15907",permitlisten="0.0.0.0:16907" '
        f"ssh-ed25519 {b64_7} davinci-celular-7",
    ]
    assert texto.isascii() and texto.endswith("\n")


async def test_cadastro_edicao_e_desativacao_reescrevem_o_arquivo(amb, gente, db):
    tc = _tc(gente.dono)
    a = _cadastrar(tc, "Atlas 1", 7)
    b = _cadastrar(tc, "Fiore 2", None)  # ainda sem chave: fica fora
    arq = amb.pasta / "authorized_keys"
    assert oct(arq.stat().st_mode & 0o777) == "0o644"
    assert [p.name for p in amb.pasta.iterdir()] == ["authorized_keys"]  # sem temporário

    def linhas():
        return [x for x in arq.read_text().splitlines() if not x.startswith("#")]

    assert len(linhas()) == 1
    assert f'permitlisten="0.0.0.0:{15900 + a["id"]}"' in linhas()[0]
    assert f'permitlisten="0.0.0.0:{16900 + a["id"]}"' in linhas()[0]
    assert linhas()[0].endswith(f"davinci-celular-{a['id']}")
    assert a["porta_vnc"] == 15900 + a["id"] and a["porta_ctl"] == 16900 + a["id"]

    r = tc.patch(f"/api/celulares/{b['id']}", json={"chave_publica": _chave_pub(8)})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "codigo_obrigatorio"
    assert len(linhas()) == 1  # sem o segundo código, nada muda
    r = tc.patch(
        f"/api/celulares/{b['id']}", json={"chave_publica": _chave_pub(8), "password": SENHA}
    )
    assert r.status_code == 200 and r.json()["tem_chave"] is True
    assert r.json()["chaves_gravadas"] is True
    assert len(linhas()) == 2
    r = tc.patch(f"/api/celulares/{a['id']}", json={"ativo": False})
    assert r.status_code == 200 and r.json()["estado"] == "inativo"
    assert len(linhas()) == 1 and linhas()[0].endswith(f"davinci-celular-{b['id']}")
    r = tc.patch(f"/api/celulares/{b['id']}", json={"chave_publica": ""})
    assert r.status_code == 200 and r.json()["tem_chave"] is False
    assert linhas() == []
    r = tc.patch(f"/api/celulares/{a['id']}", json={"ativo": True})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "codigo_obrigatorio"
    r = tc.patch(f"/api/celulares/{a['id']}", json={"ativo": True, "password": SENHA})
    assert r.status_code == 200 and len(linhas()) == 1

    # Recusas: chave com opção/injeção, chave repetida, nome repetido, senha da tela.
    r = tc.post(
        "/api/celulares",
        json={"nome": "X", "titular": "Y", "chave_publica": f'command="x" {_chave_pub(1)}'},
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "chave_invalida"
    r = tc.post(
        "/api/celulares",
        json={"nome": "X", "titular": "Y", "chave_publica": _chave_pub(1) + "\n" + _chave_pub(2)},
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "chave_invalida"
    r = tc.post(
        "/api/celulares",
        json={"nome": "X", "titular": "Y", "chave_publica": _chave_pub(7, "outro-comentario")},
    )
    # O código vem antes: sem ele, nem se diz se a chave já existe.
    assert r.status_code == 403 and r.json()["detail"]["code"] == "codigo_obrigatorio"
    r = tc.post(
        "/api/celulares",
        json={
            "nome": "X",
            "titular": "Y",
            "chave_publica": _chave_pub(7, "outro-comentario"),
            "password": SENHA,
        },
    )
    assert r.status_code == 409 and r.json()["detail"]["code"] == "chave_repetida"
    r = tc.post("/api/celulares", json={"nome": "atlas 1", "titular": "Y"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "nome_repetido"
    r = tc.post("/api/celulares", json={"nome": "X", "titular": "Y", "senha_vnc": "123456789"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "senha_vnc_invalida"
    # A chave de acesso do droidVNC-NG fica só no celular: o campo nem existe.
    assert "chave_acesso" not in rota.CelularIn.model_fields
    assert "chave_acesso" not in rota.CelularEditar.model_fields
    # Chave ou senha da tela no cadastro também pedem o segundo código.
    r = tc.post(
        "/api/celulares", json={"nome": "X", "titular": "Y", "chave_publica": _chave_pub(9)}
    )
    assert r.status_code == 403 and r.json()["detail"]["code"] == "codigo_obrigatorio"
    r = tc.post(
        "/api/celulares",
        json={"nome": "X", "titular": "Y", "senha_vnc": "Ab3dE5gH", "password": "errado"},
    )
    assert r.status_code == 403 and r.json()["detail"]["code"] == "wrong_password"
    assert len(linhas()) == 1


async def test_lista_nao_mostra_segredo_e_le_o_controle(amb, gente, db):
    tc = _tc(gente.dono)
    a = _cadastrar(tc)
    r = tc.get("/api/celulares")
    assert r.status_code == 200
    assert "Ab3dE5gH" not in r.text and SENHA not in r.text
    item = r.json()[0]
    assert item["tem_senha_vnc"] and item["tem_chave"] and "tem_chave_acesso" not in item
    assert item["alerta"] is None
    assert item["estado"] == "pronto" and item["online"] is True and item["tela_ligada"] is False
    assert item["ultimo_sinal_em"] is not None
    assert amb.ctl.comandos == ["status"]
    # Guardado por alguns segundos: a tela recarrega sem martelar o celular.
    tc.get("/api/celulares")
    assert amb.ctl.comandos == ["status"]

    controle._cache.clear()
    amb.ctl.respostas["status"] = None  # túnel de pé, controle calado
    assert tc.get(f"/api/celulares/{a['id']}").json()["estado"] == "sem_resposta"
    controle._cache.clear()
    amb.ctl.fechar()  # nada no túnel
    item = tc.get(f"/api/celulares/{a['id']}").json()
    assert item["estado"] == "offline" and item["online"] is False

    # O cadastro fica no Histórico pelo gatilho, sem o corpo e com a senha mascarada.
    evs = await _eventos(db)
    cad = [e for e in evs if e.metodo == "POST" and e.rota == "/api/celulares"]
    assert cad and cad[0].corpo is None and cad[0].n_alteracoes >= 1
    alt = (
        (
            await db.execute(
                select(HistoricoAlteracao).where(HistoricoAlteracao.req_id == cad[0].req_id)
            )
        )
        .scalars()
        .all()
    )
    texto = repr([(x.antes, x.depois) for x in alt])
    assert "Ab3dE5gH" not in texto and SENHA not in texto


async def test_servidor_mostra_a_chave_do_tunel(amb, gente):
    tc = _tc(gente.dono)
    r = tc.get("/api/celulares/servidor").json()
    assert r["porta"] == 2222 and r["usuario"] == "tunel" and r["chave_servidor"] is None
    assert r["arquivo_chaves"] == "sem_arquivo"
    (amb.tmp / "publico").mkdir()
    (amb.tmp / "publico" / "ssh_host_ed25519_key.pub").write_text(
        _chave_pub(42, "davinci-tunel") + "\n"
    )
    _cadastrar(tc)
    r = tc.get("/api/celulares/servidor").json()
    chave = " ".join(_chave_pub(42).split(" ")[:2])
    assert r["chave_servidor"] == chave
    assert r["known_hosts"] == f"davinci-tunel {chave}" and r["host_key_alias"] == "davinci-tunel"
    assert r["host"] == "localhost" and r["arquivo_chaves"] == "ok"


# --------------------------------------------------------------- abrir


async def test_abrir_pede_o_segundo_codigo(amb, gente, db):
    tc = _tc(gente.dono)
    c = _cadastrar(tc)
    r = _abrir(tc, c["id"], "errado")
    assert r.status_code == 403 and r.json()["detail"]["code"] == "wrong_password"
    assert amb.ctl.comandos == []
    (ev,) = await _eventos(db, historico.NAO_ABRIU)
    assert ev.ator_id == gente.dono.id and "Atlas 1 (Maria)" in ev.itens_texto
    assert "código errado" in ev.itens_texto and ev.corpo is None
    for _ in range(4):
        _abrir(tc, c["id"], "errado")
    r = _abrir(tc, c["id"])  # 6ª tentativa: travado mesmo com o código certo
    assert r.status_code == 429 and r.json()["detail"]["code"] == "muitas_tentativas"
    assert amb.ctl.comandos == []

    amb.redis.d.clear()
    amb.cfg.valuation_password = ""
    r = _abrir(tc, c["id"])
    assert r.status_code == 403 and r.json()["detail"]["code"] == "senha_nao_configurada"


async def test_abrir_liga_a_tela_e_devolve_o_ticket(amb, gente, db):
    tc = _tc(gente.dono)
    c = _cadastrar(tc)
    r = _abrir(tc, c["id"])
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    d = r.json()
    assert d["senha_vnc"] == "Ab3dE5gH"
    assert d["ws_path"] == f"/api/celulares/{c['id']}/tela"
    assert d["subprotocolos"] == ["binary", f"tkt.{d['ticket']}"]
    assert d["ticket_expira_s"] == 60 and d["substituiu"] is False
    assert amb.ctl.comandos == ["start"]
    (ev,) = await _eventos(db, historico.ABRIU)
    assert ev.ator_id == gente.dono.id and ev.status == 200
    assert ev.itens_texto.startswith("Atlas 1 (Maria) · início")
    assert ev.rota == "/api/celulares/{celular_id}/abrir"
    # A lista mostra a sessão.
    item = tc.get("/api/celulares").json()[0]
    assert item["estado"] == "em_uso" and item["sessao"]["minha"] is True


async def test_abrir_com_celular_fora_do_ar(amb, gente, db):
    tc = _tc(gente.dono)
    c = _cadastrar(tc)
    amb.ctl.fechar()
    r = _abrir(tc, c["id"])
    assert r.status_code == 502 and r.json()["detail"]["code"] == "celular_offline"
    # A trava saiu: a mesma resposta de novo, nunca "em uso".
    r = _abrir(_tc(gente.confianca), c["id"])
    assert r.json()["detail"]["code"] == "celular_offline"
    evs = await _eventos(db, historico.NAO_ABRIU)
    assert len(evs) == 2 and "celular fora do ar" in evs[0].itens_texto


async def test_abrir_controle_calado_e_erro(amb, gente):
    tc = _tc(gente.dono)
    c = _cadastrar(tc)
    amb.ctl.respostas["start"] = "erro sem_tela"
    r = _abrir(tc, c["id"])
    assert r.status_code == 502 and r.json()["detail"] == {
        "code": "celular_erro",
        "detalhe": "sem_tela",
    }
    amb.ctl.respostas["start"] = None
    r = _abrir(tc, c["id"])
    assert r.status_code == 504 and r.json()["detail"]["code"] == "celular_sem_resposta"


async def test_abrir_recusa_celular_sem_preparo_e_freia(amb, gente):
    tc = _tc(gente.dono)
    sem_chave = _cadastrar(tc, "Sem chave", None)
    sem_senha = _cadastrar(tc, "Sem senha", 3, senha_vnc=None)
    inativo = _cadastrar(tc, "Inativo", 4)
    tc.patch(f"/api/celulares/{inativo['id']}", json={"ativo": False})
    assert _abrir(tc, sem_chave["id"]).json()["detail"]["code"] == "sem_chave"
    assert _abrir(tc, sem_senha["id"]).json()["detail"]["code"] == "sem_senha_vnc"
    assert _abrir(tc, inativo["id"]).json()["detail"]["code"] == "inativo"
    assert _abrir(tc, 999).json()["detail"]["code"] == "celular_nao_encontrado"
    for _ in range(7):
        assert _abrir(tc, sem_chave["id"]).status_code == 409
    r = _abrir(tc, sem_chave["id"])  # 11ª em 10 min
    assert r.status_code == 429 and r.json()["detail"]["code"] == "muitas_aberturas"
    assert amb.ctl.comandos == []


# --------------------------------------------------------------- a tela


async def test_ponte_passa_os_bytes_e_ao_fechar_para_a_tela(amb, gente, db):
    tc = _tc(gente.dono)
    c = _cadastrar(tc)
    d = _abrir(tc, c["id"]).json()
    with _ws(tc, c["id"], d["ticket"]) as ws:
        assert ws.accepted_subprotocol == "binary"
        assert ws.receive_bytes() == BANNER
        ws.send_bytes(b"RFB 003.008\n")
        assert ws.receive_bytes() == b"RFB 003.008\n"
        ws.send_bytes(bytes(range(256)))
        recebido = b""
        while len(recebido) < 256:
            recebido += ws.receive_bytes()
        assert recebido == bytes(range(256))
        assert bytes(amb.tela.recebido) == b"RFB 003.008\n" + bytes(range(256))
        trava = await sessao.ler_trava(c["id"])
        assert trava["estado"] == "ativa" and sessao.VIVAS[c["id"]].user_id == str(gente.dono.id)
        ws.close()  # a pessoa fechou a aba
        assert await _esperar(lambda: amb.ctl.comandos == ["start", "stop"])
        evs = await _esperar_evento(db, historico.FECHOU)
    assert len(evs) == 1 and "aba fechada" in evs[0].itens_texto
    assert evs[0].ator_id == gente.dono.id and evs[0].metodo == "GET"
    assert await sessao.ler_trava(c["id"]) is None
    assert c["id"] not in sessao.VIVAS


async def test_ticket_e_de_uso_unico(amb, gente, db):
    tc = _tc(gente.dono)
    c = _cadastrar(tc)
    d = _abrir(tc, c["id"]).json()
    with _ws(tc, c["id"], d["ticket"]) as ws:
        assert ws.receive_bytes() == BANNER
        # O mesmo ticket numa segunda aba: recusado (a primeira segue).
        with _ws(tc, c["id"], d["ticket"]) as ws2:
            e = _receber_ate_fechar(ws2)
        assert e.code == 4401
        ws.send_bytes(b"x")
        assert ws.receive_bytes() == b"x"
        ws.close()
        assert await _esperar(lambda: "stop" in amb.ctl.comandos)
        await _esperar_evento(db, historico.FECHOU)
    evs = await _eventos(db, historico.NAO_ABRIU)
    assert len(evs) == 1 and "ticket inválido" in evs[0].itens_texto


async def test_ticket_vence_em_60_segundos(amb, gente):
    tc = _tc(gente.dono)
    c = _cadastrar(tc)
    d = _abrir(tc, c["id"]).json()
    amb.redis.agora += 61
    with _ws(tc, c["id"], d["ticket"]) as ws:
        assert _receber_ate_fechar(ws).code == 4401
    assert amb.tela.recebido == bytearray()


async def test_ticket_preso_a_pessoa_e_ao_celular(amb, gente):
    dono, confianca = _tc(gente.dono), _tc(gente.confianca)
    a = _cadastrar(dono, "A", 7)
    b = _cadastrar(dono, "B", 8)
    d = _abrir(dono, a["id"]).json()
    # Outra pessoa (também liberada) com o ticket do dono: recusado e gasto.
    with _ws(confianca, a["id"], d["ticket"]) as ws:
        assert _receber_ate_fechar(ws).code == 4401
    with _ws(dono, a["id"], d["ticket"]) as ws:
        assert _receber_ate_fechar(ws).code == 4401
    # Ticket do celular A no celular B: recusado.
    d = _abrir(dono, a["id"]).json()
    with _ws(dono, b["id"], d["ticket"]) as ws:
        assert _receber_ate_fechar(ws).code == 4401
    assert amb.tela.recebido == bytearray()


async def test_tela_sem_origem_sem_login_ou_fora_da_lista(amb, gente):
    dono = _tc(gente.dono)
    c = _cadastrar(dono)
    casos = [
        (dono, None),
        (dono, "https://site-malvado.example"),
        (_tc(), ORIGEM),
        (_tc(gente.admin), ORIGEM),
        (_tc(gente.comum), ORIGEM),
    ]
    for tc, origem in casos:
        d = _abrir(dono, c["id"]).json()
        with pytest.raises(WebSocketDisconnect) as e:
            with _ws(tc, c["id"], d["ticket"], origem=origem):
                pass
        assert e.value.code == 1008
        # Toda recusa gasta o ticket: o que o Caddy grava no log (o cabeçalho
        # do subprotocolo) já está morto.
        with _ws(dono, c["id"], d["ticket"]) as ws:
            assert _receber_ate_fechar(ws).code == 4401
    d = _abrir(dono, c["id"]).json()
    with _ws(dono, c["id"], d["ticket"]) as ws:
        assert ws.receive_bytes() == BANNER
        ws.close()
        assert await _esperar(lambda: "stop" in amb.ctl.comandos)


async def test_ticket_pelo_endereco_e_gasto_e_some_do_log(amb, gente, db):
    tc = _tc(gente.dono)
    c = _cadastrar(tc)
    d = _abrir(tc, c["id"]).json()
    with tc.websocket_connect(
        f"/api/celulares/{c['id']}/tela?ticket={d['ticket']}", headers={"origin": ORIGEM}
    ) as ws:
        assert _receber_ate_fechar(ws).code == 4401
    # Gasto: nem pelo subprotocolo vale mais.
    with _ws(tc, c["id"], d["ticket"]) as ws:
        assert _receber_ate_fechar(ws).code == 4401
    assert amb.tela.recebido == bytearray()

    rota.mascarar_ticket_no_log()
    rota.mascarar_ticket_no_log()  # duas vezes não duplica
    lg = logging.getLogger("uvicorn.error")
    assert sum(1 for f in lg.filters if getattr(f, "_celulares", False)) == 1
    rec = logging.LogRecord(
        "uvicorn.error",
        logging.INFO,
        __file__,
        1,
        '%s - "WebSocket %s" [accepted]',
        ("1.2.3.4:5", f"/api/celulares/1/tela?ticket={d['ticket']}"),
        None,
    )
    for f in lg.filters:
        f.filter(rec)
    assert d["ticket"] not in rec.getMessage() and "ticket=***" in rec.getMessage()


async def test_uma_sessao_por_celular(amb, gente, db):
    dono, confianca = _tc(gente.dono), _tc(gente.confianca)
    c = _cadastrar(dono)
    d = _abrir(dono, c["id"]).json()
    r = _abrir(confianca, c["id"])
    assert r.status_code == 409
    det = r.json()["detail"]
    assert det["code"] == "em_uso" and det["por"] == "—" and det["desde"]
    item = confianca.get("/api/celulares").json()[0]
    assert item["estado"] == "em_uso" and item["sessao"]["minha"] is False
    with _ws(dono, c["id"], d["ticket"]) as ws:
        assert ws.receive_bytes() == BANNER
        assert _abrir(confianca, c["id"]).json()["detail"]["code"] == "em_uso"
        ws.close()
        assert await _esperar(lambda: "stop" in amb.ctl.comandos)
        await _esperar_evento(db, historico.FECHOU)
    # Livre: a outra pessoa abre.
    r = _abrir(confianca, c["id"])
    assert r.status_code == 200, r.text


async def test_a_mesma_pessoa_abrindo_de_novo_substitui(amb, gente, db):
    tc = _tc(gente.dono)
    c = _cadastrar(tc)
    d1 = _abrir(tc, c["id"]).json()
    with _ws(tc, c["id"], d1["ticket"]) as ws1:
        assert ws1.receive_bytes() == BANNER
        d2 = _abrir(tc, c["id"]).json()
        assert d2["substituiu"] is True and d2["sessao_id"] != d1["sessao_id"]
        assert _receber_ate_fechar(ws1).code == 4004
        evs = await _esperar_evento(db, historico.FECHOU)
        assert "aberta de novo em outra aba" in evs[0].itens_texto
    # A velha não parou a captura que a nova usa.
    assert amb.ctl.comandos == ["start", "start"]
    with _ws(tc, c["id"], d2["ticket"]) as ws2:
        assert ws2.receive_bytes() == BANNER
        ws2.close()
        assert await _esperar(lambda: amb.ctl.comandos[-1:] == ["stop"])
        await _esperar_evento(db, historico.FECHOU, n=2)


async def test_encerrar_para_a_captura_e_fecha_a_tela(amb, gente, db):
    dono, confianca = _tc(gente.dono), _tc(gente.confianca)
    c = _cadastrar(dono)
    d = _abrir(dono, c["id"]).json()
    with _ws(dono, c["id"], d["ticket"]) as ws:
        assert ws.receive_bytes() == BANNER
        r = confianca.post(f"/api/celulares/{c['id']}/encerrar")
        assert r.status_code == 200
        assert r.json() == {"ok": True, "parou": True, "erro": None, "havia_sessao": True}
        e = _receber_ate_fechar(ws)
        assert e.code == 4001 and e.reason == "Sessão encerrada"
        await asyncio.sleep(0.3)
    assert amb.ctl.comandos == ["start", "stop"]  # um stop só
    (ev,) = await _eventos(db, historico.ENCERROU)
    assert ev.ator_id == gente.confianca.id
    assert "sessão de —" in ev.itens_texto
    assert await _eventos(db, historico.FECHOU) == []
    assert await sessao.ler_trava(c["id"]) is None
    # Encerrar sem sessão ainda manda o stop (e fica no Histórico).
    r = dono.post(f"/api/celulares/{c['id']}/encerrar").json()
    assert r["havia_sessao"] is False and amb.ctl.comandos[-1] == "stop"
    evs = await _eventos(db, historico.ENCERROU)
    assert len(evs) == 2 and "sem sessão aberta" in evs[1].itens_texto


async def test_tempo_maximo_e_sem_uso(amb, gente, db, monkeypatch):
    tc = _tc(gente.dono)
    c = _cadastrar(tc)
    monkeypatch.setattr(ponte, "limites", lambda: (0.6, 60.0))
    d = _abrir(tc, c["id"]).json()
    with _ws(tc, c["id"], d["ticket"]) as ws:
        e = _receber_ate_fechar(ws)
        assert e.code == 4002 and e.reason == "Tempo máximo"
        assert await _esperar(lambda: amb.ctl.comandos == ["start", "stop"])
        evs = await _esperar_evento(db, historico.FECHOU)
    assert "tempo máximo" in evs[0].itens_texto

    # Sem uso: só pedidos de quadro (tipo 3) não contam; um toque conta.
    monkeypatch.setattr(ponte, "limites", lambda: (60.0, 0.5))
    d = _abrir(tc, c["id"]).json()
    with _ws(tc, c["id"], d["ticket"]) as ws:
        assert ws.receive_bytes() == BANNER
        t0 = time.monotonic()
        pedido_de_quadro = bytes([3, 1, 0, 0, 0, 0, 1, 0, 1, 0])
        fechou = None
        while fechou is None and time.monotonic() - t0 < 5:
            ws.send_bytes(pedido_de_quadro)
            try:
                ws.receive_bytes()
            except WebSocketDisconnect as e:
                fechou = e
        assert fechou is not None and fechou.code == 4003
        assert await _esperar(lambda: amb.ctl.comandos.count("stop") == 2)
        evs = await _esperar_evento(db, historico.FECHOU, n=2)
    assert "sem uso" in evs[1].itens_texto
    assert ponte.eh_uso(bytes([5, 1, 0, 10, 0, 20]))  # toque (PointerEvent)
    assert ponte.eh_uso(bytes([4, 1, 0, 0, 0, 0, 0, 0x61]))  # tecla
    assert not ponte.eh_uso(pedido_de_quadro * 3)
    assert ponte.eh_uso(pedido_de_quadro + bytes([5, 0, 0, 1, 0, 1]))


async def test_celular_caiu_fecha_a_tela(amb, gente, db):
    tc = _tc(gente.dono)
    c = _cadastrar(tc)
    d = _abrir(tc, c["id"]).json()
    with _ws(tc, c["id"], d["ticket"]) as ws:
        assert ws.receive_bytes() == BANNER
        amb.tela.derrubar_conexoes()
        e = _receber_ate_fechar(ws)
        assert e.code == 4503 and e.reason == "O celular caiu"
        evs = await _esperar_evento(db, historico.FECHOU)
        assert await _esperar(lambda: amb.ctl.comandos == ["start", "stop"])
    assert "o celular caiu" in evs[0].itens_texto


def _tratar_sshd_sem_tela(srv: Servidor, c: socket.socket):
    """Como o sshd do túnel quando o droidVNC-NG não serve: aceita e fecha sem byte."""
    c.close()


async def test_tela_do_celular_nao_abre(amb, gente, db, monkeypatch):
    """Túnel de pé (o sshd aceita) e a tela do celular não serve: 4502."""
    tc = _tc(gente.dono)
    c = _cadastrar(tc)
    d = _abrir(tc, c["id"]).json()
    sshd = Servidor(_tratar_sshd_sem_tela)
    monkeypatch.setattr(controle, "endereco_vnc", lambda cid: ("127.0.0.1", sshd.porta))
    try:
        with _ws(tc, c["id"], d["ticket"]) as ws:
            e = _receber_ate_fechar(ws)
            assert e.code == 4502 and e.reason == "A tela do celular não abriu"
            assert await _esperar(lambda: amb.ctl.comandos == ["start", "stop"])
            evs = await _esperar_evento(db, historico.FECHOU)
    finally:
        sshd.fechar()
    assert "a tela do celular não abriu" in evs[0].itens_texto


async def test_porta_da_tela_recusada_e_o_celular_caido(amb, gente, db):
    """Ninguém segura a porta 15900+id (o ssh do celular caiu): 4503, não 4502."""
    tc = _tc(gente.dono)
    c = _cadastrar(tc)
    d = _abrir(tc, c["id"]).json()
    amb.tela.fechar()
    with _ws(tc, c["id"], d["ticket"]) as ws:
        e = _receber_ate_fechar(ws)
        assert e.code == 4503 and e.reason == "O celular caiu"
        assert await _esperar(lambda: amb.ctl.comandos == ["start", "stop"])
        evs = await _esperar_evento(db, historico.FECHOU)
    assert "o celular caiu" in evs[0].itens_texto


async def test_desativar_derruba_a_sessao(amb, gente, db):
    tc = _tc(gente.dono)
    c = _cadastrar(tc)
    d = _abrir(tc, c["id"]).json()
    with _ws(tc, c["id"], d["ticket"]) as ws:
        assert ws.receive_bytes() == BANNER
        assert tc.patch(f"/api/celulares/{c['id']}", json={"ativo": False}).status_code == 200
        assert _receber_ate_fechar(ws).code == 4001
        assert await _esperar(lambda: amb.ctl.comandos == ["start", "stop"])
        evs = await _esperar_evento(db, historico.FECHOU)
    assert "celular desativado" in evs[0].itens_texto
    linhas = [
        x for x in (amb.pasta / "authorized_keys").read_text().splitlines() if not x.startswith("#")
    ]
    assert linhas == []
    # E com a trava só reservada (sem tela aberta), a desativação manda o stop.
    tc.patch(f"/api/celulares/{c['id']}", json={"ativo": True, "password": SENHA})
    _abrir(tc, c["id"])
    tc.patch(f"/api/celulares/{c['id']}", json={"ativo": False})
    assert amb.ctl.comandos == ["start", "stop", "start", "stop"]
    assert await sessao.ler_trava(c["id"]) is None


async def test_controle_fala_o_protocolo(amb):
    assert await controle.comando(5, "start") == "ok ligado"
    assert await controle.comando(5, "status") == "ok desligado"
    amb.ctl.respostas["stop"] = "qualquer coisa"
    with pytest.raises(controle.ControleError) as e:
        await controle.comando(5, "stop")
    assert e.value.code == "celular_resposta_invalida"
    assert amb.ctl.comandos == ["start", "status", "stop"]
    with pytest.raises(ValueError):
        await controle.comando(5, "reboot")  # type: ignore[arg-type]
    assert controle.porta_vnc(12) == 15912 and controle.porta_ctl(12) == 16912


def test_portas_nao_se_cruzam():
    portas_vnc = {controle.porta_vnc(i) for i in range(1, controle.ID_MAX + 1)}
    portas_ctl = {controle.porta_ctl(i) for i in range(1, controle.ID_MAX + 1)}
    assert not portas_vnc & portas_ctl
    assert max(portas_vnc) < min(portas_ctl) and 2222 not in portas_vnc | portas_ctl


def test_vigia_e_sshd_do_tunel_seguem_o_contrato():
    """O sshd_config do contêiner: só -R, sem sessão, GatewayPorts clientspecified,
    o arquivo que a api escreve; e o compose publica só a 2222."""
    raiz = os.path.join(os.path.dirname(__file__), "..", "..", "..")
    conf = open(os.path.join(raiz, "infra/celulares-prontidao/tunel/sshd_config")).read()
    linhas = {
        x.split()[0]: " ".join(x.split()[1:])
        for x in conf.splitlines()
        if x.strip() and not x.startswith("#")
    }
    assert linhas["AllowTcpForwarding"] == "remote"
    assert linhas["GatewayPorts"] == "clientspecified"
    assert linhas["PermitOpen"] == "none"
    assert linhas["MaxSessions"] == "0" and linhas["PermitTTY"] == "no"
    assert linhas["PasswordAuthentication"] == "no"
    assert linhas["AuthorizedKeysFile"] == "/etc/celulares-tunel/chaves/authorized_keys"
    assert linhas["Port"] == "2222" and linhas["AllowUsers"] == "tunel"
    assert "PermitListen" not in linhas  # quem limita é o permitlisten de cada chave
    prod = open(os.path.join(raiz, "docker-compose.prod.yml")).read()
    assert '"0.0.0.0:2222:2222"' in prod


# --------------------------------------------------------------- revisão (09/12/2026)


async def test_trocar_email_nao_vira_dono_nem_confianca(amb, gente, monkeypatch):
    """Um admin fora da lista não vira o dono nem o admin de confiança trocando e-mails."""
    m = _tc(gente.admin)
    # O e-mail de OUTRO administrador só ele mesmo troca (como a senha).
    r = m.patch(f"/api/users/{gente.confianca.id}", json={"email": "livre@davinci-test.com"})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "cannot_edit_admin_email"
    r = m.patch(f"/api/users/{gente.dono.id}", json={"email": "livre@davinci-test.com"})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "cannot_edit_admin_email"
    # O e-mail do dono ninguém toma (nem para si mesmo, nem para um usuário comum).
    r = m.patch(f"/api/users/{gente.admin.id}", json={"email": "owner@davinci-test.com"})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "email_reservado"
    r = m.patch(f"/api/users/{gente.comum.id}", json={"email": "owner@davinci-test.com"})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "email_reservado"
    # O e-mail de um usuário comum o admin continua trocando.
    r = m.patch(f"/api/users/{gente.comum.id}", json={"email": "comum2@davinci-test.com"})
    assert r.status_code == 200
    # Pôr em si o e-mail do admin de confiança não adianta: a lista é por id.
    r = m.patch(f"/api/users/{gente.admin.id}", json={"email": "confianca2@davinci-test.com"})
    assert r.status_code == 200
    eu = SimpleNamespace(
        id=gente.admin.id,
        open_id="email:confianca2@davinci-test.com",
        email="confianca2@davinci-test.com",
        role=UserRole.ADMIN,
        status=UserStatus.ACTIVE,
    )
    monkeypatch.setattr(get_settings(), "celulares_usuarios", "confianca2@davinci-test.com")
    assert not acesso.liberado(eu)
    # O próprio administrador continua trocando o dele (e continua liberado: é o id).
    monkeypatch.setattr(get_settings(), "celulares_usuarios", str(gente.confianca.id))
    r = _tc(gente.confianca).patch(
        f"/api/users/{gente.confianca.id}", json={"email": "confianca3@davinci-test.com"}
    )
    assert r.status_code == 200 and acesso.liberado(gente.confianca)


async def test_editar_com_nome_ou_chave_de_outro_da_409(amb, gente):
    """O PATCH confere os repetidos antes de mexer no objeto (sem autoflush → sem 500)."""
    tc = _tc(gente.dono)
    a = _cadastrar(tc, "Atlas 1", 7)
    b = _cadastrar(tc, "Fiore 2", 8)
    r = tc.patch(f"/api/celulares/{b['id']}", json={"nome": "ATLAS 1"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "nome_repetido"
    r = tc.patch(
        f"/api/celulares/{b['id']}",
        json={"chave_publica": _chave_pub(7, "colada-errada"), "password": SENHA},
    )
    assert r.status_code == 409 and r.json()["detail"]["code"] == "chave_repetida"
    # Nada mudou; e o próprio nome (outra caixa) passa.
    assert tc.get(f"/api/celulares/{b['id']}").json()["nome"] == "Fiore 2"
    r = tc.patch(f"/api/celulares/{a['id']}", json={"nome": "atlas 1"})
    assert r.status_code == 200 and r.json()["nome"] == "atlas 1"
    # Só nome/lojas/observação: sem o segundo código.
    r = tc.patch(f"/api/celulares/{a['id']}", json={"lojas": "Atlas", "observacao": "sala"})
    assert r.status_code == 200 and r.json()["chaves_gravadas"] is None


async def test_arquivo_de_chaves_nao_gravado_avisa_e_trava_o_abrir(amb, gente, monkeypatch):
    tc = _tc(gente.dono)
    c = _cadastrar(tc)
    arq = amb.pasta / "authorized_keys"
    antes = arq.read_text()

    def _disco_cheio(texto, pasta):
        raise OSError(28, "No space left on device")

    gravar_de_verdade = chaves.gravar
    monkeypatch.setattr(chaves, "gravar", _disco_cheio)
    r = tc.patch(
        f"/api/celulares/{c['id']}", json={"chave_publica": _chave_pub(9), "password": SENHA}
    )
    assert r.status_code == 200 and r.json()["chaves_gravadas"] is False
    assert arq.read_text() == antes  # a chave velha continua no arquivo
    r = _abrir(tc, c["id"])
    assert r.status_code == 409 and r.json()["detail"]["code"] == "chaves_desatualizadas"
    assert amb.ctl.comandos == []
    # O disco voltou: o Abrir regrava o arquivo e abre.
    monkeypatch.setattr(chaves, "gravar", gravar_de_verdade)
    r = _abrir(tc, c["id"])
    assert r.status_code == 200, r.text
    assert _chave_pub(9).split(" ")[1] in arq.read_text()


def _escrever_aviso(amb, chave: str, quando: datetime, motivo="disputa") -> None:
    pasta = amb.tmp / "publico"
    pasta.mkdir(exist_ok=True)
    imp = chaves.impressao(chaves.normalizar(chave))
    with open(pasta / "alertas", "a") as f:
        f.write(f"{int(quando.timestamp())} {imp} {motivo}\n")


async def test_aviso_de_chave_em_dois_lugares_trava_o_abrir(amb, gente, db):
    tc = _tc(gente.dono)
    c = _cadastrar(tc)
    outro = _cadastrar(tc, "Fiore 2", 8)
    _escrever_aviso(amb, _chave_pub(7), datetime.now(UTC) - timedelta(minutes=2))
    with open(amb.tmp / "publico" / "alertas", "a") as f:
        f.write("lixo qualquer\n1 SHA256:x disputa\n")
    lista = {x["id"]: x for x in tc.get("/api/celulares").json()}
    assert lista[c["id"]]["alerta"]["motivo"] == "disputa"
    assert "outro lugar" in lista[c["id"]]["alerta"]["texto"]
    assert lista[outro["id"]]["alerta"] is None
    r = _abrir(tc, c["id"])
    assert r.status_code == 409 and r.json()["detail"]["code"] == "chave_em_dois_lugares"
    assert "start" not in amb.ctl.comandos
    (ev,) = await _eventos(db, historico.NAO_ABRIU)
    assert "dois lugares" in ev.itens_texto
    # Liberar pede o segundo código.
    r = tc.patch(f"/api/celulares/{c['id']}", json={"liberar_alerta": True})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "codigo_obrigatorio"
    r = tc.patch(f"/api/celulares/{c['id']}", json={"liberar_alerta": True, "password": SENHA})
    assert r.status_code == 200 and r.json()["alerta"] is None
    assert _abrir(tc, c["id"]).status_code == 200
    tc.post(f"/api/celulares/{c['id']}/encerrar")
    # Aviso novo depois do "liberar": trava de novo. Chave nova (preparo de novo): sai.
    _escrever_aviso(amb, _chave_pub(7), datetime.now(UTC) + timedelta(seconds=5), "duas_conexoes")
    assert tc.get(f"/api/celulares/{c['id']}").json()["alerta"]["motivo"] == "duas_conexoes"
    r = tc.patch(
        f"/api/celulares/{c['id']}", json={"chave_publica": _chave_pub(17), "password": SENHA}
    )
    assert r.status_code == 200 and r.json()["alerta"] is None


async def test_abrir_sem_a_tela_conectar_para_a_captura(amb, gente, db, monkeypatch):
    """O Abrir ligou a captura e o WebSocket nunca chegou: o servidor manda o stop."""
    fundo = []
    monkeypatch.setattr(rota, "_em_segundo_plano", fundo.append)
    monkeypatch.setattr(rota, "NAO_CONECTOU_S", 0)
    tc = _tc(gente.dono)
    c = _cadastrar(tc)
    assert _abrir(tc, c["id"]).status_code == 200
    assert len(fundo) == 1 and amb.ctl.comandos == ["start"]
    await fundo.pop()
    assert amb.ctl.comandos == ["start", "stop"]
    assert await sessao.ler_trava(c["id"]) is None
    (ev,) = await _eventos(db, historico.FECHOU)
    assert "não conectou" in ev.itens_texto and ev.ator_id == gente.dono.id

    # Com a tela aberta (trava "ativa"), a conferência não mexe em nada.
    d = _abrir(tc, c["id"]).json()
    with _ws(tc, c["id"], d["ticket"]) as ws:
        assert ws.receive_bytes() == BANNER
        await fundo.pop()
        assert amb.ctl.comandos == ["start", "stop", "start"]
        ws.close()
        assert await _esperar(lambda: amb.ctl.comandos[-1:] == ["stop"])
        await _esperar_evento(db, historico.FECHOU, n=2)
    # Reaberta pela mesma pessoa (outra sessão): a conferência da velha também não mexe.
    _abrir(tc, c["id"])
    _abrir(tc, c["id"])
    assert len(fundo) == 2
    velha = fundo.pop(0)
    await velha
    assert amb.ctl.comandos.count("stop") == 2 and await sessao.ler_trava(c["id"]) is not None
    for coro in fundo:
        coro.close()


async def test_start_sem_resposta_manda_stop_depois(amb, gente, monkeypatch):
    fundo = []
    monkeypatch.setattr(rota, "_em_segundo_plano", fundo.append)
    monkeypatch.setattr(rota, "PARAR_PAUSA_S", 0)
    tc = _tc(gente.dono)
    c = _cadastrar(tc)
    amb.ctl.respostas["start"] = None
    assert _abrir(tc, c["id"]).status_code == 504
    assert len(fundo) == 1 and amb.ctl.comandos == ["start"]
    await fundo.pop()
    assert amb.ctl.comandos == ["start", "stop"]
    # O celular ocupado (o start ainda rodando lá): tenta de novo.
    amb.ctl.respostas["stop"] = "erro ocupado"
    _abrir(tc, c["id"])
    await fundo.pop()
    assert amb.ctl.comandos.count("stop") == 4
    # Desistiu sem o celular confirmar: o stop fica pendente, com quem clicou
    # em Abrir, e a vigia liga (test_stop_que_falhou_vai_de_novo_quando_o_celular_volta).
    marca = (await pendentes.ler())[c["id"]]
    assert marca["erro"] == "celular_erro" and marca["nome"] == rota._nome(gente.dono)
    (vigia,) = _vigias_pendentes(fundo)
    fundo.remove(vigia)
    vigia.close()
    amb.redis.d.pop(pendentes.K_PENDENTES)
    # Alguém abriu nesse meio tempo: não mexe (nem marca: a sessão nova é dona da captura).
    amb.ctl.respostas["stop"] = "ok desligado"
    _abrir(tc, c["id"])
    amb.ctl.respostas["start"] = "ok ligado"
    assert _abrir(tc, c["id"]).status_code == 200
    antes = list(amb.ctl.comandos)
    await fundo.pop(0)
    assert amb.ctl.comandos == antes
    assert await pendentes.ler() == {}
    for coro in fundo:
        coro.close()
    assert controle.ESPERA_S["start"] == 30.0 and controle.ESPERA_S["stop"] == 15.0


# --------------------------------------------------------------- túnel pela VPN

LINK = "a1b2c3d4e5f6"


def _aviso_vpn(amb, quando: float, *, link: str = LINK, empresa_id: str = "") -> None:
    """Um aviso como o intermediário grava (LPUSH: o mais novo na frente)."""
    ev = {
        "quando": int(quando),
        "link": link,
        "ip": "189.1.2.3",
        "destino": "app.hadken.com",
        "porta": 2222,
        "motivo": "nome_aponta_para_o_servidor",
        "empresa_id": empresa_id,
    }
    amb.redis.d.setdefault(ipcel.chaves().tunel_pela_vpn, []).insert(
        0, json.dumps(ev, separators=(",", ":"))
    )


def _cartao_link(amb, *, link: str = LINK, empresa: str = "Atlas", nome: str | None = None):
    """O cartão do link do "Usar este IP no celular" (com usuário e código, que nunca saem)."""
    amb.redis.d[ipcel.chaves().link(link)] = json.dumps(
        {
            "empresa_id": "",
            "empresa": empresa,
            "nome": nome if nome is not None else f"{empresa} · até 14:30",
            "usuario": "UsuarioSecreto1",
            "codigo": "CodigoSecretoDoLink123",
        }
    )


def _limpar_avisos(amb) -> None:
    amb.redis.d.pop(ipcel.chaves().tunel_pela_vpn, None)


async def _ultimo_sinal(db, cid: int, quando: datetime | None) -> None:
    await db.execute(
        text("UPDATE celulares SET ultimo_sinal_em = :q WHERE id = :i"), {"q": quando, "i": cid}
    )
    await db.commit()


def _por_id(tc: TestClient, **query) -> dict[int, dict]:
    controle._cache.clear()
    r = tc.get("/api/celulares", params=query)
    assert r.status_code == 200, r.text
    return {x["id"]: x for x in r.json()}


async def test_lista_avisa_o_tunel_pela_vpn_so_no_celular_sem_sinal(amb, gente, db):
    tc = _tc(gente.dono)
    a = _cadastrar(tc, "Atlas 1", 7)
    b = _cadastrar(tc, "Atlas 2", 8)
    _cartao_link(amb)
    agora = time.time()

    # No ar (pronto): nada, mesmo com aviso recente. A lista grava o último sinal.
    _aviso_vpn(amb, agora - 60)
    lista = _por_id(tc)
    assert lista[a["id"]]["estado"] == "pronto" and lista[a["id"]]["vpn_suspeita"] is None
    assert lista[b["id"]]["ultimo_sinal_em"] is not None

    # Caiu, mas o aviso é de ANTES do último sinal: não explica o sumiço.
    amb.ctl.fechar()
    lista = _por_id(tc)
    assert lista[a["id"]]["estado"] == "offline" and lista[a["id"]]["vpn_suspeita"] is None

    # Aviso depois do último sinal: os DOIS sem sinal ganham (não dá para saber qual foi).
    depois = int(time.time()) + 2
    _aviso_vpn(amb, depois)
    lista = _por_id(tc)
    for cid in (a["id"], b["id"]):
        v = lista[cid]["vpn_suspeita"]
        assert v is not None and v["loja"] == "Atlas", lista[cid]
        assert datetime.fromisoformat(v["quando"]).timestamp() == depois
    texto = tc.get("/api/celulares").text
    assert "UsuarioSecreto1" not in texto and "CodigoSecretoDoLink123" not in texto
    assert "189.1.2.3" not in texto, "o IP de casa do titular não vai para a tela"
    # O GET de um celular também traz.
    controle._cache.clear()
    assert tc.get(f"/api/celulares/{a['id']}").json()["vpn_suspeita"]["loja"] == "Atlas"
    # Sem sondar (estado "nao_sondado"): nada.
    assert all(x["vpn_suspeita"] is None for x in _por_id(tc, sondar="false").values())

    # A VPN derruba o celular logo que liga: o aviso só vale para quem deu sinal
    # até 2 h antes dele. Sem último sinal (nunca deu), nenhum.
    _limpar_avisos(amb)
    aviso = agora - 10 * 60
    _aviso_vpn(amb, aviso)
    await _ultimo_sinal(db, b["id"], None)
    await _ultimo_sinal(db, a["id"], datetime.now(UTC) - timedelta(minutes=5))
    lista = _por_id(tc)
    assert lista[b["id"]]["vpn_suspeita"] is None, "sem último sinal"
    assert lista[a["id"]]["vpn_suspeita"] is None, "aviso de antes do último sinal"
    antes_2h = datetime.fromtimestamp(aviso - vpn.SINAL_ANTES_S, UTC)
    await _ultimo_sinal(db, b["id"], antes_2h - timedelta(minutes=1))
    assert _por_id(tc)[b["id"]]["vpn_suspeita"] is None, "desligado mais de 2 h antes do aviso"
    await _ultimo_sinal(db, b["id"], antes_2h + timedelta(minutes=1))
    assert _por_id(tc)[b["id"]]["vpn_suspeita"] is not None, "até 2 h antes do aviso"
    _limpar_avisos(amb)
    _aviso_vpn(amb, agora - 31 * 60)
    assert _por_id(tc)[b["id"]]["vpn_suspeita"] is None, "aviso velho (mais de 30 min)"

    # Desativado: nada (nem é sondado).
    _limpar_avisos(amb)
    await _ultimo_sinal(db, b["id"], datetime.now(UTC) - timedelta(minutes=5))
    _aviso_vpn(amb, time.time())
    tc.patch(f"/api/celulares/{a['id']}", json={"ativo": False})
    lista = _por_id(tc)
    assert lista[a["id"]]["estado"] == "inativo" and lista[a["id"]]["vpn_suspeita"] is None
    assert lista[b["id"]]["vpn_suspeita"] is not None


async def test_aviso_vpn_sem_resposta_sim_em_uso_nao(amb, gente, db):
    tc = _tc(gente.dono)
    c = _cadastrar(tc)
    await _ultimo_sinal(db, c["id"], datetime.now(UTC) - timedelta(minutes=1))
    _aviso_vpn(amb, time.time() + 1)
    # Não responde (túnel de pé, controle calado): também é "sem sinal".
    amb.ctl.respostas["status"] = None
    item = _por_id(tc)[c["id"]]
    assert item["estado"] == "sem_resposta" and item["vpn_suspeita"] is not None
    assert item["vpn_suspeita"]["loja"] is None, "sem cartão nem empresa: sem o nome da loja"
    # Com sessão aberta (em uso): nada, mesmo com o celular caindo depois.
    amb.ctl.respostas["status"] = "ok desligado"
    assert _abrir(tc, c["id"]).status_code == 200
    amb.ctl.fechar()
    item = _por_id(tc)[c["id"]]
    assert item["estado"] == "em_uso" and item["vpn_suspeita"] is None


async def test_nome_da_loja_do_aviso(amb, db):
    from app.models import Company

    empresa = Company(razao_social="EMPRESA VPN TESTE LTDA", apelido="Fiore Teste")
    db.add(empresa)
    await db.commit()
    try:
        ev = {"link": LINK, "empresa_id": str(empresa.id)}
        # Cartão vivo: o apelido da empresa.
        _cartao_link(amb, empresa="Atlas")
        assert await vpn.loja(ev) == "Atlas"
        # Cartão sem a empresa (veio pela tela Lojas): o nome do proxy sem o "· até".
        _cartao_link(amb, empresa="", nome="ML Atlas · até 14:30")
        assert await vpn.loja(ev) == "ML Atlas"
        # Cartão vencido (dura o link + 1 h): o apelido pelo id da empresa do aviso.
        amb.redis.d.pop(ipcel.chaves().link(LINK))
        assert await vpn.loja(ev) == "Fiore Teste"
        assert await vpn.loja({"link": LINK, "empresa_id": ""}) is None
        assert await vpn.loja({"link": LINK, "empresa_id": "nao-e-uuid"}) is None
        assert await vpn.loja({"link": "../x", "empresa_id": ""}) is None
    finally:
        await db.delete(empresa)
        await db.commit()
    s = vpn.Suspeita(quando=datetime(2026, 12, 10, 17, 5, tzinfo=UTC), loja="Atlas")
    assert vpn.texto_historico(s) == (
        "provável causa: a VPN do Hiddify levando o túnel do DaVinci pela loja Atlas, "
        "aviso às 10/12 14:05"
    )
    assert "pelo IP de uma loja" in vpn.texto_historico(vpn.Suspeita(quando=s.quando, loja=None))


async def test_redis_do_recurso_fora_ou_lento_fica_sem_aviso(amb, gente, db, monkeypatch):
    tc = _tc(gente.dono)
    c = _cadastrar(tc)
    amb.ctl.fechar()
    await _ultimo_sinal(db, c["id"], datetime.now(UTC) - timedelta(minutes=1))
    _aviso_vpn(amb, time.time())
    chamadas = []

    async def fora():
        chamadas.append(1)
        raise ConnectionError("ipcel_redis fora")

    monkeypatch.setattr(vpn, "_redis", fora)
    item = _por_id(tc)[c["id"]]
    assert item["estado"] == "offline" and item["vpn_suspeita"] is None
    # Depois da falha, fica um tempo sem tentar (a lista é recarregada a cada 15 s).
    _por_id(tc)
    r = _abrir(tc, c["id"])
    assert len(chamadas) == 1
    assert r.status_code == 502
    assert r.json()["detail"] == {"code": "celular_offline", "detalhe": None}

    # Lento: desiste em ESPERA_S e segue sem aviso.
    class Lento:
        async def lrange(self, *_):
            await asyncio.sleep(5)
            return []

    async def lento():
        return Lento()

    monkeypatch.setattr(vpn, "_redis", lento)
    monkeypatch.setattr(vpn, "_fora_ate", 0.0)
    monkeypatch.setattr(vpn, "ESPERA_S", 0.05)
    inicio = time.monotonic()
    assert _por_id(tc)[c["id"]]["vpn_suspeita"] is None
    assert time.monotonic() - inicio < 3


async def test_aviso_estragado_ou_do_futuro_nao_derruba_a_lista(amb, gente, db):
    tc = _tc(gente.dono)
    c = _cadastrar(tc)
    amb.ctl.fechar()
    await _ultimo_sinal(db, c["id"], datetime.now(UTC) - timedelta(minutes=1))
    amb.redis.d[ipcel.chaves().tunel_pela_vpn] = [
        "nao e json",
        json.dumps({"quando": 10**13, "link": LINK}),
        json.dumps({"link": LINK}),
    ]
    item = _por_id(tc)[c["id"]]
    assert item["estado"] == "offline" and item["vpn_suspeita"] is None
    # "quando" infinito ou NaN (OverflowError/ValueError) é pulado: o aviso bom fica.
    bom = int(time.time()) - 30
    _aviso_vpn(amb, bom)
    amb.redis.d[ipcel.chaves().tunel_pela_vpn][:0] = [
        '{"quando": Infinity, "link": "x"}',
        '{"quando": -Infinity, "link": "x"}',
        '{"quando": NaN, "link": "x"}',
    ]
    v = _por_id(tc)[c["id"]]["vpn_suspeita"]
    assert v is not None and datetime.fromisoformat(v["quando"]).timestamp() == bom
    assert vpn._fora_ate == 0.0, "a leitura não ficou pausada"


async def test_cartao_do_link_estragado_nao_derruba_a_lista(amb, gente, db, monkeypatch):
    """O cartão do link com "empresa" que não é texto derrubava a lista (500)."""
    tc = _tc(gente.dono)
    c = _cadastrar(tc)
    amb.ctl.fechar()
    await _ultimo_sinal(db, c["id"], datetime.now(UTC) - timedelta(minutes=1))
    _aviso_vpn(amb, time.time() - 30)
    amb.redis.d[ipcel.chaves().link(LINK)] = json.dumps({"empresa": 123, "nome": ["x"]})
    v = _por_id(tc)[c["id"]]["vpn_suspeita"]
    assert v is not None and v["loja"] == "123"
    amb.redis.d[ipcel.chaves().link(LINK)] = json.dumps({"empresa": None, "nome": 7})
    assert _por_id(tc)[c["id"]]["vpn_suspeita"]["loja"] == "7"

    # Qualquer outro estrago no caminho do nome da loja: o aviso sai sem a loja.
    async def estragado(*_a):
        return {"empresa": 123, "nome": None}

    monkeypatch.setattr(vpn, "nome_do_link", estragado)
    assert await vpn.loja({"link": LINK, "empresa_id": ""}) is None
    v = _por_id(tc)[c["id"]]["vpn_suspeita"]
    assert v is not None and v["loja"] is None


async def test_abrir_fora_do_ar_diz_a_causa_provavel(amb, gente, db, monkeypatch):
    tc = _tc(gente.dono)
    c = _cadastrar(tc)
    _cartao_link(amb)
    amb.ctl.fechar()
    await _ultimo_sinal(db, c["id"], datetime.now(UTC) - timedelta(minutes=1))
    # Sem aviso: a resposta de sempre.
    r = _abrir(tc, c["id"])
    assert r.status_code == 502
    assert r.json()["detail"] == {"code": "celular_offline", "detalhe": None}

    quando = int(time.time())
    _aviso_vpn(amb, quando)
    r = _abrir(tc, c["id"])
    assert r.status_code == 502
    d = r.json()["detail"]
    assert d["code"] == "celular_offline" and d["detalhe"] == "vpn"
    assert d["vpn"]["loja"] == "Atlas"
    assert datetime.fromisoformat(d["vpn"]["quando"]).timestamp() == quando
    assert "UsuarioSecreto1" not in r.text and "CodigoSecretoDoLink123" not in r.text
    evs = await _eventos(db, historico.NAO_ABRIU)
    assert len(evs) == 2
    assert "provável causa" not in evs[0].itens_texto
    assert (
        "celular fora do ar (provável causa: a VPN do Hiddify levando o túnel do DaVinci "
        "pela loja Atlas, aviso às "
    ) in evs[1].itens_texto
    assert "(vpn)" not in evs[1].itens_texto

    # Celular que deu sinal DEPOIS do aviso (caiu por outro motivo): sem a causa.
    await _ultimo_sinal(db, c["id"], datetime.now(UTC) + timedelta(seconds=5))
    r = _abrir(tc, c["id"])
    assert r.json()["detail"] == {"code": "celular_offline", "detalhe": None}
    # Desligado mais de 2 h antes do aviso: também sem a causa.
    await _ultimo_sinal(db, c["id"], datetime.fromtimestamp(quando - vpn.SINAL_ANTES_S - 60, UTC))
    r = _abrir(tc, c["id"])
    assert r.json()["detail"] == {"code": "celular_offline", "detalhe": None}

    # Outro erro (o celular respondeu "erro") com aviso: a causa só vale para o fora do ar.
    await _ultimo_sinal(db, c["id"], None)
    srv = Servidor(_tratar_controle)
    srv.respostas["start"] = "erro nao_ligou"
    monkeypatch.setattr(controle, "endereco_ctl", lambda cid: ("127.0.0.1", srv.porta))
    try:
        r = _abrir(tc, c["id"])
        assert r.json()["detail"] == {"code": "celular_erro", "detalhe": "nao_ligou"}
    finally:
        srv.fechar()


# --------------------------------------------------------------- stop pendente


def _vigias_pendentes(fundo: list) -> list:
    return [c for c in fundo if c.cr_code.co_name == "vigiar_pendentes"]


def _controle_fora(monkeypatch, amb, fora: bool) -> None:
    """O túnel do controle cai (nada escuta na porta: celular_offline) ou volta."""
    if fora:
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        porta = s.getsockname()[1]
        s.close()
    else:
        porta = amb.ctl.porta
    monkeypatch.setattr(controle, "endereco_ctl", lambda cid: ("127.0.0.1", porta))


@pytest.fixture
def pend(monkeypatch):
    """Tarefas de fundo na lista (o teste roda) e o relógio da marca na mão."""
    fundo: list = []
    monkeypatch.setattr(rota, "_em_segundo_plano", fundo.append)
    relogio = [1_000_000.0]
    monkeypatch.setattr(pendentes, "_agora", lambda: relogio[0])
    yield SimpleNamespace(fundo=fundo, relogio=relogio)
    for coro in fundo:
        coro.close()


async def test_stop_que_falhou_vai_de_novo_quando_o_celular_volta(
    amb, gente, db, monkeypatch, pend
):
    """O caso de 10/12: a tela cai porque o celular perdeu a internet, o "stop"
    não chega e a captura ficaria ligada quando ele voltasse."""
    tc = _tc(gente.dono)
    c = _cadastrar(tc)
    cid = c["id"]
    d = _abrir(tc, cid).json()
    with _ws(tc, cid, d["ticket"]) as ws:
        assert ws.receive_bytes() == BANNER
        _controle_fora(monkeypatch, amb, True)
        amb.tela.derrubar_conexoes()
        assert _receber_ate_fechar(ws).code == 4503
        (ev,) = await _esperar_evento(db, historico.FECHOU)
    assert amb.ctl.comandos == ["start"]
    assert f"{historico.MOTIVOS['desligar_falhou']} (celular fora do ar)" in ev.itens_texto
    assert ev.itens_texto.endswith(" · " + historico.MOTIVOS["stop_pendente"])
    marcas = await pendentes.ler()
    assert list(marcas) == [cid]
    assert marcas[cid]["motivo"] == "stop_falhou" and marcas[cid]["erro"] == "celular_offline"
    assert marcas[cid]["nome"] == rota._nome(gente.dono)
    (vigia,) = _vigias_pendentes(pend.fundo)
    # Marca nova: espera a próxima volta.
    assert await pendentes.rodada() == {cid: "nova"}
    # ~20 s depois, o celular ainda fora: tenta, não chega, a marca fica.
    pend.relogio[0] += pendentes.IDADE_MIN_S
    assert await pendentes.rodada() == {cid: "fora"}
    assert amb.ctl.comandos == ["start"] and cid in await pendentes.ler()
    # O túnel volta com a tela ainda ligada: a vigia de verdade pergunta o
    # status, manda o stop, tira a marca e desliga sozinha.
    _controle_fora(monkeypatch, amb, False)
    amb.ctl.respostas["status"] = "ok ligado"
    monkeypatch.setattr(pendentes, "VIGIA_S", 0.01)
    pend.fundo.remove(vigia)
    await asyncio.wait_for(vigia, 5)
    assert amb.ctl.comandos == ["start", "status", "stop"]
    assert await pendentes.ler() == {} and pendentes._vigia_ligada is False
    (ev,) = await _eventos(db, historico.PAROU_PENDENTE)
    # Sem pessoa, como os robôs: fora do filtro de pessoas do Histórico.
    assert ev.ator_id is None and ev.ator_nome == "Sistema" and ev.via == "sistema"
    assert ev.itens_texto.startswith("Atlas 1 (Maria) · o desligar de ")
    assert " falhou (celular fora do ar) · " in ev.itens_texto
    assert f" · sessão de {rota._nome(gente.dono)} · parada " in ev.itens_texto
    # Marca nova depois disso liga outra vigia.
    assert _vigias_pendentes(pend.fundo) == []
    _controle_fora(monkeypatch, amb, True)
    r = tc.post(f"/api/celulares/{cid}/encerrar").json()
    assert r["parou"] is False and r["erro"] == "celular_offline"
    assert len(_vigias_pendentes(pend.fundo)) == 1


async def test_stop_pendente_some_sem_stop_quando_alguem_abre(amb, gente, db, monkeypatch, pend):
    dono, confianca = _tc(gente.dono), _tc(gente.confianca)
    c = _cadastrar(dono)
    cid = c["id"]
    _abrir(dono, cid)
    # O Encerrar não chega ao celular: marca (com a pessoa da sessão) e avisa no Histórico.
    _controle_fora(monkeypatch, amb, True)
    r = dono.post(f"/api/celulares/{cid}/encerrar").json()
    assert r["parou"] is False and r["erro"] == "celular_offline"
    (ev,) = await _eventos(db, historico.ENCERROU)
    assert ev.itens_texto.endswith(" · " + historico.MOTIVOS["stop_pendente"])
    assert (await pendentes.ler())[cid]["nome"] == rota._nome(gente.dono)
    # O celular volta e outra pessoa abre antes da volta da vigia: a captura é
    # dela (o fim da sessão dela manda o stop). A marca sai sem stop nenhum.
    _controle_fora(monkeypatch, amb, False)
    d = _abrir(confianca, cid).json()
    pend.relogio[0] += pendentes.IDADE_MIN_S
    assert await pendentes.rodada() == {cid: "dono"}
    assert amb.ctl.comandos == ["start", "start"]
    assert await pendentes.ler() == {}
    assert (await sessao.ler_trava(cid))["sid"] == d["sessao_id"]
    assert await _eventos(db, historico.PAROU_PENDENTE) == []
    # A sessão viva aqui também é dona (a trava pode ter piscado no Redis).
    confianca.post(f"/api/celulares/{cid}/encerrar")
    assert await pendentes.stop_falhou(cid, "celular_sem_resposta", nome="x")
    sessao.registrar(
        sessao.SessaoViva(celular_id=cid, sid="s", user_id="u", nome="x", inicio=datetime.now(UTC))
    )
    pend.relogio[0] += pendentes.IDADE_MIN_S
    antes = list(amb.ctl.comandos)
    assert await pendentes.rodada() == {cid: "dono"}
    assert amb.ctl.comandos == antes and await pendentes.ler() == {}


async def test_todo_caminho_do_stop_que_falha_marca(amb, gente, db, monkeypatch, pend):
    """A reserva que não conectou, a desativação com a trava só reservada e o
    stop insistente depois de um start calado também marcam (uma vigia só)."""
    tc = _tc(gente.dono)
    c = _cadastrar(tc)
    cid = c["id"]
    nome = rota._nome(gente.dono)

    async def marca_e_limpa() -> dict | None:
        m = (await pendentes.ler()).get(cid)
        amb.redis.d.pop(pendentes.K_PENDENTES, None)
        return m

    # A tela nunca conectou (_conferir_reserva).
    monkeypatch.setattr(rota, "NAO_CONECTOU_S", 0)
    assert _abrir(tc, cid).status_code == 200
    conferir = pend.fundo.pop()
    _controle_fora(monkeypatch, amb, True)
    await conferir
    (ev,) = await _eventos(db, historico.FECHOU)
    assert "não conectou" in ev.itens_texto
    assert ev.itens_texto.endswith(" · " + historico.MOTIVOS["stop_pendente"])
    m = await marca_e_limpa()
    assert m["erro"] == "celular_offline" and m["nome"] == nome
    # Desativado com a trava só reservada (_encerrar_sessao).
    _controle_fora(monkeypatch, amb, False)
    assert _abrir(tc, cid).status_code == 200
    pend.fundo.pop().close()
    _controle_fora(monkeypatch, amb, True)
    assert tc.patch(f"/api/celulares/{cid}", json={"ativo": False}).status_code == 200
    m = await marca_e_limpa()
    assert m["erro"] == "celular_offline" and m["nome"] == nome
    tc.patch(f"/api/celulares/{cid}", json={"ativo": True, "password": SENHA})
    # Start calado e o stop insistente sem o celular (_parar_com_insistencia).
    _controle_fora(monkeypatch, amb, False)
    amb.ctl.respostas["start"] = None
    assert _abrir(tc, cid).status_code == 504
    insiste = pend.fundo.pop()
    _controle_fora(monkeypatch, amb, True)
    await insiste
    m = await marca_e_limpa()
    assert m["erro"] == "celular_offline" and m["nome"] == nome
    assert len(_vigias_pendentes(pend.fundo)) == 1


async def test_rede_de_seguranca_da_lista(amb, gente, db, pend):
    """A sonda vê a tela LIGADA sem trava nenhuma (ex.: a api reiniciou no meio
    da sessão e ninguém mandou o stop): marca e a vigia para."""
    tc = _tc(gente.dono)
    c = _cadastrar(tc)
    cid = c["id"]
    amb.ctl.respostas["status"] = "ok ligado"
    item = tc.get("/api/celulares").json()[0]
    assert item["estado"] == "pronto" and item["tela_ligada"] is True
    marca = (await pendentes.ler())[cid]
    assert marca["motivo"] == "captura_sem_sessao" and marca["nome"] is None
    assert len(_vigias_pendentes(pend.fundo)) == 1
    # A lista recarrega: a marca não renova (senão nunca ficaria velha).
    pend.relogio[0] += 5
    controle._cache.clear()
    tc.get("/api/celulares")
    assert (await pendentes.ler())[cid] == marca
    assert await pendentes.rodada() == {cid: "nova"}
    # ~20 s depois: o status confirma a tela ligada, a vigia para e grava.
    pend.relogio[0] += pendentes.IDADE_MIN_S
    antes = len(amb.ctl.comandos)
    assert await pendentes.rodada() == {cid: "parou"}
    assert amb.ctl.comandos[antes:] == ["status", "stop"]
    assert await pendentes.ler() == {}
    (ev,) = await _eventos(db, historico.PAROU_PENDENTE)
    assert ev.ator_nome == "Sistema" and ev.ator_id is None
    assert ev.itens_texto.startswith(
        f"Atlas 1 (Maria) · {historico.MOTIVOS['captura_sem_sessao']} · parada "
    )
    # A sonda viu a tela no meio de um Encerrar (o stop ainda rodando lá): na
    # volta da vigia ela já está desligada. Sai sem stop e sem Histórico.
    controle._cache.clear()
    tc.get("/api/celulares")
    assert cid in await pendentes.ler()
    amb.ctl.respostas["status"] = "ok desligado"
    pend.relogio[0] += pendentes.IDADE_MIN_S
    antes = len(amb.ctl.comandos)
    assert await pendentes.rodada() == {cid: "ja_parada"}
    assert amb.ctl.comandos[antes:] == ["status"]
    assert await pendentes.ler() == {}
    assert len(await _eventos(db, historico.PAROU_PENDENTE)) == 1
    # Com a tela aberta (trava), a lista nem sonda: nada marca.
    amb.ctl.respostas["status"] = "ok ligado"
    assert _abrir(tc, cid).status_code == 200
    controle._cache.clear()
    assert tc.get("/api/celulares").json()[0]["estado"] == "em_uso"
    assert await pendentes.ler() == {}


async def test_marca_vencida_some(amb, pend):
    """Passadas 2 h a vigia do Termux já parou a tela: a marca sai sem stop."""
    assert await pendentes.stop_falhou(5, "celular_offline", nome="Fulano")
    pend.relogio[0] += pendentes.VALIDADE_S + 1
    assert await pendentes.stop_falhou(6, "celular_sem_resposta", nome=None)
    await amb.redis.hset(pendentes.K_PENDENTES, "7", "lixo")  # ilegível: sai como vencida
    await amb.redis.hset(pendentes.K_PENDENTES, "x", "{}")  # campo que não é id: ignorado
    assert await pendentes.rodada() == {5: "vencida", 6: "nova", 7: "vencida"}
    assert list(await pendentes.ler()) == [6]
    assert amb.ctl.comandos == []
    # Código que não é de falha do controle não marca.
    assert await pendentes.stop_falhou(8, None, nome=None) is False
    assert await pendentes.stop_falhou(8, "outra_coisa", nome=None) is False
    # E o próprio Redis esquece o hash 2 h depois da última marca.
    amb.redis.agora += pendentes.VALIDADE_S + 1
    assert await pendentes.ler() == {}


async def test_stop_pendente_pergunta_o_status_antes(amb, gente, db, pend):
    """Todo motivo pergunta o "status" antes do "stop". Já desligada (ex.: a
    vigia do Termux parou a tela enquanto o celular estava fora): a marca sai
    sem "stop" e sem linha no Histórico (só o log)."""
    tc = _tc(gente.dono)
    c = _cadastrar(tc)
    cid = c["id"]
    assert amb.ctl.respostas["status"] == "ok desligado"
    for erro in ("celular_offline", "celular_sem_resposta", "celular_erro"):
        assert await pendentes.stop_falhou(cid, erro, nome="Fulano")
        pend.relogio[0] += pendentes.IDADE_MIN_S
        antes = len(amb.ctl.comandos)
        assert await pendentes.rodada() == {cid: "ja_parada"}
        assert amb.ctl.comandos[antes:] == ["status"]
        assert await pendentes.ler() == {}
    assert await _eventos(db, historico.PAROU_PENDENTE) == []


async def test_stop_que_o_celular_nao_confirma_espaca_as_tentativas(
    amb, gente, db, monkeypatch, pend
):
    """O celular recebe o "stop" e não confirma ("erro nao_desligou"): em vez
    de um "stop" a cada 20 s por 2 h, o intervalo dobra a cada falha (20, 40,
    80 s… até 10 min). A lista (rede de segurança) não zera a contagem. Fora
    do ar continua a cada volta."""
    tc = _tc(gente.dono)
    c = _cadastrar(tc)
    cid = c["id"]
    amb.ctl.respostas["status"] = "ok ligado"
    amb.ctl.respostas["stop"] = "erro nao_desligou"
    assert await pendentes.stop_falhou(cid, "celular_erro", nome="Fulano")
    inicio = pend.relogio[0]
    pend.relogio[0] += pendentes.IDADE_MIN_S
    stops: list[float] = []
    while pend.relogio[0] - inicio <= pendentes.VALIDADE_S:
        antes = amb.ctl.comandos.count("stop")
        feito = await pendentes.rodada()
        if amb.ctl.comandos.count("stop") > antes:
            assert feito == {cid: "adiada"}
            stops.append(pend.relogio[0])
        else:
            assert feito == {cid: "espera"}
        if len(stops) == 3 and stops[-1] == pend.relogio[0]:
            # A lista recarrega com a tela ligada: a marca (e as tentativas) não muda.
            marca = (await pendentes.ler())[cid]
            assert marca["tentativas"] == 3 and marca["proxima"] == pend.relogio[0] + 80
            controle._cache.clear()
            tc.get("/api/celulares")
            assert (await pendentes.ler())[cid] == marca
        pend.relogio[0] += pendentes.VIGIA_S
    intervalos = [b - a for a, b in zip(stops, stops[1:], strict=False)]
    assert intervalos[:6] == [20, 40, 80, 160, 320, 600]
    assert set(intervalos[6:]) == {600}
    assert len(stops) <= 20, len(stops)  # antes: um a cada volta (360)
    assert await _eventos(db, historico.PAROU_PENDENTE) == []

    # Fora do ar no "stop": tenta de novo a cada volta, sem espaçar.
    amb.redis.d.pop(pendentes.K_PENDENTES, None)
    assert await pendentes.stop_falhou(cid, "celular_offline", nome="Fulano")
    pend.relogio[0] += pendentes.IDADE_MIN_S
    original = controle.comando

    async def stop_fora(celular_id, cmd, **kw):
        if cmd == "stop":
            raise controle.ControleError("celular_offline")
        return await original(celular_id, cmd, **kw)

    monkeypatch.setattr(controle, "comando", stop_fora)
    for _ in range(3):
        assert await pendentes.rodada() == {cid: "fora"}
        pend.relogio[0] += pendentes.VIGIA_S
    assert "proxima" not in (await pendentes.ler())[cid]
    # O celular volta e para: sai e grava.
    monkeypatch.setattr(controle, "comando", original)
    amb.ctl.respostas["stop"] = "ok desligado"
    assert await pendentes.rodada() == {cid: "parou"}
    assert await pendentes.ler() == {}


async def test_boot_liga_a_vigia_sem_ler_o_redis_e_agenda_a_varredura(amb, monkeypatch, pend):
    """A api reiniciou com stop pendente no Redis: o lifespan liga a vigia sem
    ler o Redis antes (fora não segura a subida); a vigia tenta de novo a cada
    volta e, sem marca, desliga sozinha. E agenda a varredura única."""
    import app.main as principal

    async def nada(*_a, **_k):
        return None

    monkeypatch.setattr(principal, "promote_owner_if_needed", nada)
    monkeypatch.setattr(principal, "close_arq_pool", nada)
    monkeypatch.setattr(principal, "engine", SimpleNamespace(dispose=nada))
    monkeypatch.setattr(principal, "redis", SimpleNamespace(aclose=nada))
    # Marca de antes de reiniciar; o Redis fora nas 3 primeiras leituras.
    assert await pendentes.stop_falhou(3, "celular_offline", nome="Fulano")
    pend.relogio[0] += pendentes.IDADE_MIN_S
    falhas = [3]

    async def pisca():
        if falhas[0]:
            falhas[0] -= 1
            raise ConnectionError("fora")
        return amb.redis

    monkeypatch.setattr(sessao, "_redis", pisca)
    async with principal.lifespan(principal.app):
        pass
    assert falhas == [3], "a subida não lê o Redis"
    (vigia,) = _vigias_pendentes(pend.fundo)
    (varredura,) = [x for x in pend.fundo if x.cr_code.co_name == "_depois"]
    assert varredura.cr_frame.f_locals["segundos"] == sessao.RESERVA_S + 5
    # Subir de novo não liga outra vigia.
    async with principal.lifespan(principal.app):
        pass
    assert len(_vigias_pendentes(pend.fundo)) == 1
    monkeypatch.setattr(pendentes, "VIGIA_S", 0.01)
    pend.fundo.remove(vigia)
    await asyncio.wait_for(vigia, 5)
    assert falhas == [0]
    # A tela já estava desligada: a marca sai sem stop e a vigia desliga sozinha.
    assert amb.ctl.comandos == ["status"]
    assert await pendentes.ler() == {} and pendentes._vigia_ligada is False


async def test_varredura_do_boot_marca_a_tela_ligada_sem_sessao(amb, gente, db, pend):
    """A api reiniciou com a reserva de um Abrir (a tela ainda não tinha
    conectado): a conferência da reserva morreu com o processo. Vencida a
    trava, a varredura única marca a tela ligada sem ninguém abrir a lista.
    Celular com trava, desativado ou sem chave: nem é sondado."""
    tc = _tc(gente.dono)
    a = _cadastrar(tc, "A", 7)
    b = _cadastrar(tc, "B", 8)
    inativo = _cadastrar(tc, "C", 9)
    _cadastrar(tc, "D", None)  # sem chave
    assert tc.patch(f"/api/celulares/{inativo['id']}", json={"ativo": False}).status_code == 200
    assert _abrir(tc, a["id"]).status_code == 200
    # A api reinicia: a conferência da reserva (tarefa deste processo) some.
    for coro in pend.fundo:
        coro.close()
    pend.fundo.clear()
    amb.redis.agora += sessao.RESERVA_S + 1
    assert await sessao.ler_trava(a["id"]) is None
    # Alguém abre o B depois de subir: tem trava.
    assert _abrir(tc, b["id"]).status_code == 200
    pend.fundo.pop().close()
    amb.ctl.respostas["status"] = "ok ligado"
    controle._cache.clear()
    antes = len(amb.ctl.comandos)
    assert await rota.varrer_no_boot() == [a["id"]]
    assert amb.ctl.comandos[antes:] == ["status"], "só o A é sondado"
    marcas = await pendentes.ler()
    assert list(marcas) == [a["id"]] and marcas[a["id"]]["motivo"] == "captura_sem_sessao"
    assert len(_vigias_pendentes(pend.fundo)) == 1
    # Tela desligada: nada marca.
    amb.redis.d.pop(pendentes.K_PENDENTES)
    amb.ctl.respostas["status"] = "ok desligado"
    controle._cache.clear()
    assert await rota.varrer_no_boot() == []
    assert await pendentes.ler() == {}


# --------------------------------------------------------------- vigia do túnel

VIGIA = Path(__file__).resolve().parents[3] / "infra/celulares-prontidao/tunel/vigia.sh"
FP = "SHA256:ApwGLCIJIJEmXH5JF1iPWPMWVMorez3xijHsmIbM+oA"
FP2 = "SHA256:Bpw" + "x" * 40


def _ip_hex(ip: str) -> str:
    return "".join(f"{int(x):02X}" for x in reversed(ip.split(".")))


class Tunel:
    """/proc, log do sshd e relógio de mentira para UMA volta da vigia.sh."""

    def __init__(self, raiz: Path):
        self.raiz = raiz
        self.tcp: list[str] = []
        self.socks: dict[int, list[int]] = {}
        for p in ("tmp", "publico"):
            (raiz / p).mkdir(parents=True, exist_ok=True)
        (raiz / "ak").write_text("")
        (raiz / "sshd.log").write_text("")

    def escuta(self, porta: int, inode: int, pid: int):
        todas = "0.0.0.0"  # noqa: S104 - texto do /proc/net/tcp de mentira
        self.tcp.append(self._linha(todas, porta, todas, 0, "0A", inode))
        self.socks.setdefault(pid, []).append(inode)

    def conexao(self, ip: str, porta: int, inode: int, *pids: int):
        self.tcp.append(self._linha("172.18.0.2", 2222, ip, porta, "01", inode))
        for p in pids:
            self.socks.setdefault(p, []).append(inode)

    @staticmethod
    def _linha(lip, lp, rip, rp, st, inode):
        return (
            f"   0: {_ip_hex(lip)}:{lp:04X} {_ip_hex(rip)}:{rp:04X} {st} 00000000:00000000 "
            f"00:00000000 00000000 10022        0 {inode} 1 0000000000000000 100 0 0 10 0"
        )

    def entrou(self, ip: str, porta: int, fp: str = FP):
        with open(self.raiz / "sshd.log", "a") as f:
            f.write(f"Accepted publickey for tunel from {ip} port {porta} ssh2: ED25519 {fp}\r\n")

    def volta(self, agora: int, ak: str | None = None) -> SimpleNamespace:
        proc = self.raiz / f"proc{agora}"
        (proc / "net").mkdir(parents=True)
        cab = "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt"
        (proc / "net" / "tcp").write_text(cab + "\n" + "\n".join(self.tcp) + "\n")
        for pid, inodes in self.socks.items():
            fd = proc / str(pid) / "fd"
            fd.mkdir(parents=True)
            os.symlink("/dev/null", fd / "0")
            for n, i in enumerate(inodes):
                os.symlink(f"socket:[{i}]", fd / str(n + 3))
        if ak is not None:
            (self.raiz / "ak").write_text(ak)
        mortos = self.raiz / "mortos"
        mortos.unlink(missing_ok=True)
        env = {
            "PATH": "/usr/bin:/bin",
            "VIGIA_PROC": str(proc),
            "VIGIA_TMP": str(self.raiz / "tmp"),
            "VIGIA_LOG": str(self.raiz / "sshd.log"),
            "VIGIA_ALERTAS": str(self.raiz / "publico" / "alertas"),
            "VIGIA_ARQ": str(self.raiz / "ak"),
            "VIGIA_AGORA": str(agora),
            "VIGIA_UMA_VEZ": "1",
            "VIGIA_MATAR": str(mortos),
        }
        r = subprocess.run(  # noqa: S603 - o script do repositório
            ["/bin/sh", str(VIGIA)], env=env, capture_output=True, text=True, timeout=60
        )
        assert r.returncode == 0, r.stderr
        alertas_arq = self.raiz / "publico" / "alertas"
        return SimpleNamespace(
            log=r.stderr,
            mortos=sorted(int(x) for x in mortos.read_text().split()) if mortos.exists() else [],
            alertas=alertas_arq.read_text().splitlines() if alertas_arq.exists() else [],
        )


def test_vigia_duas_conexoes_da_mesma_chave(tmp_path):
    t = Tunel(tmp_path)
    t.escuta(2222, 100, 10)
    t.escuta(15907, 201, 21)
    t.escuta(16907, 202, 21)
    t.conexao("1.2.3.4", 40000, 300, 20, 21)  # o celular, segurando as portas
    t.conexao("5.6.7.8", 50000, 400, 30, 31)  # a cópia da chave, parada
    t.entrou("1.2.3.4", 40000)
    t.entrou("5.6.7.8", 50000)
    with open(tmp_path / "sshd.log", "a") as f:
        f.write("linha que o sshd ainda escreve")  # sem o fim: fica para a próxima
    v = t.volta(1000)
    assert v.mortos == [] and v.alertas == []  # uma volta só não basta
    assert "Accepted publickey for tunel from 5.6.7.8" in v.log and "\r" not in v.log
    assert "linha que o sshd" not in v.log
    v = t.volta(1006)
    assert v.alertas == [f"1006 {FP} duas_conexoes"]
    assert v.mortos == [20, 21, 30, 31]
    # O aviso não se repete a cada volta.
    v = t.volta(1012)
    assert v.alertas == [f"1006 {FP} duas_conexoes"]


def test_vigia_derruba_conexao_parada_sem_tunel(tmp_path):
    t = Tunel(tmp_path)
    t.escuta(15907, 201, 21)
    t.escuta(16907, 202, 21)
    t.conexao("1.2.3.4", 40000, 300, 20, 21)
    t.conexao("9.9.9.9", 50000, 500, 40, 41)  # autenticou e não pediu porta nenhuma
    t.entrou("1.2.3.4", 40000)
    assert t.volta(1000).mortos == []
    assert t.volta(1029).mortos == []
    v = t.volta(1031)
    assert v.mortos == [40, 41] and v.alertas == []
    assert "9.9.9.9:50000 autenticada sem túnel" in v.log


def test_vigia_disputa_e_a_queda_normal(tmp_path):
    # Queda normal: o celular volta por outra rede enquanto a conexão velha ainda
    # segura as portas; o sshd a solta em ≤ 60 s e o celular entra. Sem aviso.
    t = Tunel(tmp_path / "normal")
    t.escuta(15907, 201, 21)
    t.conexao("1.2.3.4", 40000, 300, 20, 21)
    t.entrou("1.2.3.4", 40000)
    t.volta(1000)
    for i, agora in enumerate((1100, 1105, 1115, 1135)):
        t.entrou("7.7.7.7", 41000 + i)  # tentativa que falha (porta ocupada) e sai na hora
        v = t.volta(agora)
    t.tcp.clear()
    t.socks.clear()
    t.escuta(15907, 202, 51)
    t.conexao("7.7.7.7", 41009, 600, 50, 51)
    t.entrou("7.7.7.7", 41009)
    v = t.volta(1175)
    assert v.alertas == [] and v.mortos == []

    # Disputa: outra conexão da mesma chave segura as portas e não solta.
    t = Tunel(tmp_path / "disputa")
    t.escuta(15907, 201, 21)
    t.conexao("5.6.7.8", 50000, 400, 20, 21)
    t.entrou("5.6.7.8", 50000)
    t.volta(1000)
    for i, agora in enumerate((1100, 1105, 1115, 1135, 1175)):
        t.entrou("1.2.3.4", 41000 + i)
        v = t.volta(agora)
        assert v.alertas == []
    t.entrou("1.2.3.4", 41010)
    v = t.volta(1255)
    assert v.alertas == [f"1255 {FP} disputa"] and v.mortos == []
    assert "segura as portas" in v.log


def test_vigia_derruba_quem_saiu_do_arquivo(tmp_path):
    t = Tunel(tmp_path)
    t.escuta(15907, 201, 21)
    t.escuta(16907, 202, 21)
    t.escuta(15903, 211, 61)
    t.conexao("1.2.3.4", 40000, 300, 20, 21)
    t.conexao("3.3.3.3", 40001, 310, 60, 61)
    t.entrou("1.2.3.4", 40000)
    t.entrou("3.3.3.3", 40001, FP2)
    l7 = 'restrict,port-forwarding,permitlisten="0.0.0.0:15907",permitlisten="0.0.0.0:16907" k 7'
    l3 = 'restrict,port-forwarding,permitlisten="0.0.0.0:15903",permitlisten="0.0.0.0:16903" k 3'
    (tmp_path / "ak").write_text(f"# cabeçalho\n{l3}\n{l7}\n")
    t.volta(1000)
    v = t.volta(1005, ak=f"# cabeçalho\n{l3}\n")
    assert v.mortos == [21] and "a porta 15907 saiu" in v.log
    v = t.volta(1010, ak="# cabeçalho\n")
    assert v.mortos == [61]
