"""Admin › Celulares (09/12/2026): a tela do celular de prontidão.

O que estes testes seguram (plano do dono em relatorios/celulares_prontidao/plano.md):
- só o dono e os admins de CELULARES_USUARIOS entram (todo admin NÃO);
- "Abrir" pede o segundo código (a senha extra), conta os erros e freia;
- o ticket é de uso único, vence em 60 s e só vale para a pessoa e o celular;
- uma sessão por celular; a mesma pessoa abrindo de novo substitui a velha;
- a ponte passa os bytes nos dois sentidos (servidor RFB de mentira);
- "start" no Abrir, "stop" no Encerrar e ao fechar a tela (controle de mentira);
- tempo máximo, sem uso, celular caindo e desativação fecham a sessão;
- o authorized_keys: só "restrict,port-forwarding" + as DUAS portas do celular,
  desativado sai, chave com opções/quebra de linha é recusada;
- o Histórico: abrir, falhas, encerrar e o fim da sessão, com quem e qual celular.

Nada de banco ou Redis de verdade: o Redis é de mentira (com relógio), e o
controle e a tela do celular são servidores TCP de mentira em 127.0.0.1.
"""

# ruff: noqa: S105, S106  (senhas e chaves de teste, nada real)

from __future__ import annotations

import asyncio
import base64
import logging
import os
import socket
import struct
import threading
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from starlette.websockets import WebSocketDisconnect

from app.celulares import acesso, chaves, controle, historico, ponte, sessao
from app.config import get_settings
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
    cfg = SimpleNamespace(
        valuation_password=SENHA,
        jwt_secret="segredo-de-teste",
        valuation_unlock_ttl_seconds=900,
        nfse_unlock_ttl_seconds=1800,
    )
    monkeypatch.setattr(senha_extra, "get_settings", lambda: cfg)
    s = get_settings()
    monkeypatch.setattr(s, "celulares_usuarios", "Confianca@davinci-test.com")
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
    yield SimpleNamespace(
        redis=r, ctl=ctl, tela=tela, cfg=cfg, pasta=tmp_path / "chaves", tmp=tmp_path
    )
    ctl.fechar()
    tela.fechar()
    controle._cache.clear()
    sessao.VIVAS.clear()


@pytest.fixture
async def gente(make_user):
    return SimpleNamespace(
        dono=await make_user(email="owner@davinci-test.com", role=UserRole.ADMIN),
        confianca=await make_user(email="confianca@davinci-test.com", role=UserRole.ADMIN),
        admin=await make_user(role=UserRole.ADMIN),
        comum=await make_user(
            role=UserRole.USER, permissions={"celulares": {"view": True, "edit": True}}
        ),
    )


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
    monkeypatch.setattr(s, "celulares_usuarios", " O@Y , 3 ")
    assert acesso.liberado(outro)
    pelo_id = SimpleNamespace(
        id="3", open_id="email:z@y", email="z@y", role=UserRole.ADMIN, status=UserStatus.ACTIVE
    )
    assert acesso.liberado(pelo_id)
    comum = SimpleNamespace(**{**vars(outro), "role": UserRole.USER})
    suspenso = SimpleNamespace(**{**vars(outro), "status": UserStatus.SUSPENDED})
    dono_suspenso = SimpleNamespace(**{**vars(dono), "status": UserStatus.SUSPENDED})
    assert not acesso.liberado(comum)
    assert not acesso.liberado(suspenso)
    assert not acesso.liberado(dono_suspenso)
    assert not acesso.liberado(None)


async def test_rotas_so_para_o_dono_e_a_lista(amb, gente):
    assert _tc().get("/api/celulares").status_code == 401
    r = _tc(gente.admin).get("/api/celulares")
    assert r.status_code == 403 and r.json()["detail"]["code"] == "celulares_restrito"
    r = _tc(gente.comum).get("/api/celulares")
    assert r.status_code == 403 and r.json()["detail"]["code"] == "admin_only"
    for p in (gente.dono, gente.confianca):
        r = _tc(p).get("/api/celulares")
        assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    # O menu lê a mesma regra no /me (vem sempre, true ou false).
    assert _tc(gente.dono).get("/api/auth/me").json()["celulares"] is True
    assert _tc(gente.admin).get("/api/auth/me").json()["celulares"] is False
    assert _tc(gente.comum).get("/api/auth/me").json()["celulares"] is False
    # Nem o Abrir nem a tela passam para quem não está na lista.
    c = _cadastrar(_tc(gente.dono))
    r = _abrir(_tc(gente.admin), c["id"])
    assert r.status_code == 403 and r.json()["detail"]["code"] == "celulares_restrito"
    assert amb.ctl.comandos == []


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
    assert r.status_code == 200 and r.json()["tem_chave"] is True
    assert len(linhas()) == 2
    r = tc.patch(f"/api/celulares/{a['id']}", json={"ativo": False})
    assert r.status_code == 200 and r.json()["estado"] == "inativo"
    assert len(linhas()) == 1 and linhas()[0].endswith(f"davinci-celular-{b['id']}")
    r = tc.patch(f"/api/celulares/{b['id']}", json={"chave_publica": ""})
    assert r.status_code == 200 and r.json()["tem_chave"] is False
    assert linhas() == []
    r = tc.patch(f"/api/celulares/{a['id']}", json={"ativo": True})
    assert len(linhas()) == 1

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
    assert r.status_code == 409 and r.json()["detail"]["code"] == "chave_repetida"
    r = tc.post("/api/celulares", json={"nome": "atlas 1", "titular": "Y"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "nome_repetido"
    r = tc.post("/api/celulares", json={"nome": "X", "titular": "Y", "senha_vnc": "123456789"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "senha_vnc_invalida"
    r = tc.post("/api/celulares", json={"nome": "X", "titular": "Y", "chave_acesso": "a b"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "chave_acesso_invalida"
    assert len(linhas()) == 1


async def test_lista_nao_mostra_segredo_e_le_o_controle(amb, gente, db):
    tc = _tc(gente.dono)
    a = _cadastrar(tc, chave_acesso="3f1c0a5e-7d22-4f7b-9a63-0c1d2e3f4a5b")
    r = tc.get("/api/celulares")
    assert r.status_code == 200
    assert "Ab3dE5gH" not in r.text and "3f1c0a5e" not in r.text
    item = r.json()[0]
    assert item["tem_senha_vnc"] and item["tem_chave_acesso"] and item["tem_chave"]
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
    assert "Ab3dE5gH" not in texto and "3f1c0a5e" not in texto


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
    d = _abrir(dono, c["id"]).json()
    casos = [
        (dono, None),
        (dono, "https://site-malvado.example"),
        (_tc(), ORIGEM),
        (_tc(gente.admin), ORIGEM),
        (_tc(gente.comum), ORIGEM),
    ]
    for tc, origem in casos:
        with pytest.raises(WebSocketDisconnect) as e:
            with _ws(tc, c["id"], d["ticket"], origem=origem):
                pass
        assert e.value.code == 1008
    # Nenhuma recusa antes de aceitar gastou o ticket.
    with _ws(dono, c["id"], d["ticket"]) as ws:
        assert ws.receive_bytes() == BANNER
        ws.close()
        assert await _esperar(lambda: "stop" in amb.ctl.comandos)


async def test_ticket_pelo_endereco_funciona_e_some_do_log(amb, gente, db):
    tc = _tc(gente.dono)
    c = _cadastrar(tc)
    d = _abrir(tc, c["id"]).json()
    with tc.websocket_connect(
        f"/api/celulares/{c['id']}/tela?ticket={d['ticket']}", headers={"origin": ORIGEM}
    ) as ws:
        assert ws.accepted_subprotocol is None
        assert ws.receive_bytes() == BANNER
        ws.close()
        assert await _esperar(lambda: "stop" in amb.ctl.comandos)
        await _esperar_evento(db, historico.FECHOU)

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
    assert det["code"] == "em_uso" and det["por"] == gente.dono.email and det["desde"]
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
    assert f"sessão de {gente.dono.email}" in ev.itens_texto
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


async def test_tela_do_celular_nao_abre(amb, gente, db):
    tc = _tc(gente.dono)
    c = _cadastrar(tc)
    d = _abrir(tc, c["id"]).json()
    amb.tela.fechar()
    with _ws(tc, c["id"], d["ticket"]) as ws:
        assert _receber_ate_fechar(ws).code == 4502
        assert await _esperar(lambda: amb.ctl.comandos == ["start", "stop"])
        evs = await _esperar_evento(db, historico.FECHOU)
    assert "a tela do celular não abriu" in evs[0].itens_texto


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
    tc.patch(f"/api/celulares/{c['id']}", json={"ativo": True})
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
