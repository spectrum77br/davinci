"""Testes da ponte de São Paulo (ponte_sp.py, nesta pasta).

DE de mentira (aiohttp, com as cinco rotas /api/celulares-sp/*) e "celular" de
mentira (servidor TCP que manda o cumprimento "RFB 003.008"; o CelularRoteiro
manda o que o teste quiser, quando quiser). Rodar num venv com aiohttp, pytest e
pytest-aiohttp (o comando com a fila está no ../README.md), desta pasta:

    python -m pytest -o asyncio_default_fixture_loop_scope=function test_ponte_sp.py

O que se confere:
- recusas ANTES de aceitar (o ticket fica intacto para a DE): origem, id, ticket,
  endereço com ?ticket=, não é WebSocket, limite por IP, aberturas ao mesmo
  tempo (no total e por IP) e sem túnel (503 sem chamar a DE);
- a sonda do cumprimento VNC: sem tela (a porta fecha, fica calada, responde
  outra coisa, cai com RST) → 503 sem chamar a DE, soltando a vaga e fechando o
  TCP; cumprimento em 2 pedaços (dentro e fora do prazo); cumprimento colado a
  mais bytes (nada perdido, nada repetido); o navegador que vai embora durante
  a sonda, com o aiohttp da produção (sem cancelar a rota: 499) e o de teste
  (cancela) → a DE não é chamada e a vaga volta;
- castigo: 4401 seguidos da DE (ticket inventado) → o IP (IPv6: o /64) leva 429
  sem TCP nem DE; abertura boa zera a conta; reincidente volta no 1º erro; o
  503 sem_tela por EOF ou cumprimento que não é VNC também conta (ticket
  inventado contra a tela parada) e soma com o 4401; o celular calado, o RST e
  o sem túnel, não;
- DE fora ou lenta → 502 e solta o celular; DE recusa → aceita e fecha com o
  código e o texto dela, sem /fim;
- a bomba passa os bytes nos dois sentidos (o cumprimento uma vez só); o /fim
  leva o motivo (3 tentativas);
- pulso: parar → o código daquele motivo; DE calada por `pulso_tolera_s` → erro;
- tempo máximo; sem uso (pedido de quadro não conta); celular caiu; o Encerrar
  vence o "celular caiu";
- laço de chaves: grava a linha boa (0644, só se mudou), recusa o arquivo com
  linha estranha e mantém o velho;
- relato à DE a cada volta (mesmo com a busca falhando): o authorized_keys do
  disco (null sem arquivo) e o fim do arquivo de avisos da vigia (no máximo o
  limite da DE, sem a linha cortada); sem a pasta dos avisos, não relata;
- desligar a ponte fecha as sessões com "erro" e avisa o /fim;
- o log não tem ticket nem token.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import os
import socket
import stat
import struct
import time
from pathlib import Path

import aiohttp
import pytest
import pytest_asyncio
from aiohttp import WSMsgType, web
from ponte_sp import (
    ALERTAS_MAX,
    DE,
    ESTADO,
    Castigo,
    ChavesInvalidasError,
    Config,
    ConfigInvalidaError,
    DEError,
    Limite,
    chave_do_ip,
    criar_app,
    eh_uso,
    ler_alertas,
    relatar_estado,
    sincronizar_chaves,
    validar_chaves,
)

TOKEN = "segredo-de-teste-" + "k" * 32
ORIGEM = "https://app.hadken.com"
CID = 7
TICKET = "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789_-abcde"
IP = "200.1.2.3"
SID = "sid-de-teste-1"
BANNER = b"RFB 003.008\n"
PEDIDO_DE_QUADRO = bytes([3, 1, 0, 0, 0, 0, 1, 0, 1, 0])
TECLA = bytes([4, 1, 0, 0, 0, 0, 0, 0x61])
CABECALHO = (
    "# Gerado pelo DaVinci (Admin > Celulares). Nao editar a mao: a api reescreve o arquivo\n"
    "# inteiro a cada cadastro/edicao. Uma linha por celular ativo com chave.\n"
)
PREFIXO = b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20"

asincrono = pytest.mark.asyncio


def chave_pub(n: int) -> str:
    return base64.b64encode(PREFIXO + bytes([n % 256]) * 32).decode()


def linha(cid: int, porta: int | None = None, chave: str | None = None) -> str:
    porta = 15900 + cid if porta is None else porta
    chave = chave_pub(cid) if chave is None else chave
    return (
        f'restrict,port-forwarding,permitlisten="0.0.0.0:{porta}" '
        f"ssh-ed25519 {chave} davinci-celular-{cid}"
    )


# ── De mentira ──────────────────────────────────────────────────────────────


class DeFalso:
    def __init__(self) -> None:
        self.chamadas: list[tuple[str, dict | None, str | None]] = []
        self.entrar_status = 200
        self.entrar_resp: dict = {"ok": True, "sid": SID, "max_s": 60, "ocioso_s": 60}
        self.entrar_espera = 0.0
        self.pulso_status = 200
        self.pulso_resp: dict = {"parar": None}
        self.fim_status = 200
        self.chaves_status = 200
        self.chaves_texto: object = CABECALHO + linha(CID) + "\n"
        self.estado_status = 200
        self.url = ""

    def rota(self, nome: str) -> list[dict | None]:
        return [corpo for r, corpo, _ in self.chamadas if r == nome]

    def app(self) -> web.Application:
        async def tratar(request: web.Request) -> web.StreamResponse:
            nome = request.match_info["nome"]
            auth = request.headers.get("Authorization")
            corpo = await request.json() if request.method == "POST" else None
            self.chamadas.append((nome, corpo, auth))
            if auth != f"Bearer {TOKEN}":
                return web.Response(status=404)
            if nome == "entrar":
                if self.entrar_espera:
                    await asyncio.sleep(self.entrar_espera)
                return web.json_response(self.entrar_resp, status=self.entrar_status)
            if nome == "pulso":
                return web.json_response(self.pulso_resp, status=self.pulso_status)
            if nome == "fim":
                return web.json_response({"ok": True}, status=self.fim_status)
            if nome == "chaves":
                return web.json_response(
                    {"authorized_keys": self.chaves_texto}, status=self.chaves_status
                )
            if nome == "estado":
                return web.json_response({"ok": True}, status=self.estado_status)
            return web.Response(status=404)

        app = web.Application()
        app.router.add_route("*", "/api/celulares-sp/{nome}", tratar)
        return app


class CelularFalso:
    """modo "rfb": manda o cumprimento e guarda o que chegar; "fecha_ja": aceita
    e fecha sem mandar nada (a tela não abriu); "mudo": aceita e não manda
    nada (porta presa pela sessão SSH morta do celular que reiniciou);
    "lixo": manda 12 bytes que não são o cumprimento; "cai_depois": manda o
    cumprimento e fecha (o celular caiu)."""

    def __init__(self) -> None:
        self.modo = "rfb"
        self.recebido = bytearray()
        self.conexoes = 0
        self.fechadas = 0
        self.porta = 0
        self._escritores: set[asyncio.StreamWriter] = set()
        self._servidor: asyncio.Server | None = None

    async def iniciar(self) -> None:
        self._servidor = await asyncio.start_server(self._atender, "127.0.0.1", 0)
        self.porta = self._servidor.sockets[0].getsockname()[1]

    async def parar(self) -> None:
        assert self._servidor is not None
        self._servidor.close()
        for e in list(self._escritores):
            e.close()
        await asyncio.sleep(0.01)

    async def _atender(self, leitor: asyncio.StreamReader, escritor: asyncio.StreamWriter) -> None:
        self.conexoes += 1
        self._escritores.add(escritor)
        try:
            if self.modo == "fecha_ja":
                return
            if self.modo == "mudo":
                await leitor.read(1)  # até a ponte desistir e fechar
                return
            if self.modo == "lixo":
                escritor.write(b"HTTP/1.1 200")
                await escritor.drain()
                return
            escritor.write(BANNER)
            await escritor.drain()
            if self.modo == "cai_depois":
                return
            while dados := await leitor.read(65536):
                self.recebido += dados
        except OSError:
            pass
        finally:
            self.fechadas += 1
            self._escritores.discard(escritor)
            escritor.close()


class CelularRoteiro:
    """Celular de mentira com roteiro: (atraso_s, bytes) mandados em ordem ao
    conectar; depois `rst` (derruba com RST), `fechar` (fecha) ou guarda o que
    chegar até a ponte fechar."""

    def __init__(self, roteiro, *, rst: bool = False, fechar: bool = False) -> None:
        self.roteiro = roteiro
        self.rst = rst
        self.fechar = fechar
        self.recebido = bytearray()
        self.conexoes = 0
        self.fechadas = 0
        self.porta = 0
        self._servidor: asyncio.Server | None = None
        self._tarefas: set[asyncio.Task] = set()

    async def iniciar(self) -> CelularRoteiro:
        self._servidor = await asyncio.start_server(self._atender, "127.0.0.1", 0)
        self.porta = self._servidor.sockets[0].getsockname()[1]
        return self

    async def parar(self) -> None:
        assert self._servidor is not None
        self._servidor.close()
        for t in list(self._tarefas):
            t.cancel()
        await asyncio.sleep(0.01)

    async def _atender(self, leitor: asyncio.StreamReader, escritor: asyncio.StreamWriter) -> None:
        self.conexoes += 1
        tarefa = asyncio.current_task()
        if tarefa is not None:
            self._tarefas.add(tarefa)
        try:
            for atraso, dados in self.roteiro:
                if atraso:
                    await asyncio.sleep(atraso)
                escritor.write(dados)
                await escritor.drain()
            if self.rst:
                sock = escritor.get_extra_info("socket")
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
                escritor.transport.abort()
                return
            if self.fechar:
                return
            while dados := await leitor.read(65536):
                self.recebido += dados
        except OSError:
            pass
        finally:
            self.fechadas += 1
            self._tarefas.discard(tarefa)
            escritor.close()


def porta_livre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def esperar(condicao, limite: float = 5.0) -> None:
    fim = time.monotonic() + limite
    while not condicao():
        if time.monotonic() > fim:
            raise AssertionError("a condição não chegou a tempo")
        await asyncio.sleep(0.01)


async def conectar(
    cli,
    *,
    caminho: str = f"/tela/{CID}",
    protocolos: tuple[str, ...] = ("binary", f"tkt.{TICKET}"),
    origem: str | None = ORIGEM,
    ip: str = IP,
):
    cabecalhos = {"X-Forwarded-For": ip}
    if origem:
        cabecalhos["Origin"] = origem
    return await cli.ws_connect(caminho, protocols=protocolos, headers=cabecalhos)


async def fechamento(ws, limite: float = 5.0) -> tuple[int | None, str]:
    """Lê até o fechamento; devolve (código, texto)."""
    while True:
        msg = await ws.receive(timeout=limite)
        if msg.type == WSMsgType.CLOSE:
            return msg.data, msg.extra or ""
        if msg.type in (WSMsgType.CLOSED, WSMsgType.ERROR):
            return ws.close_code, ""


async def recusa(cli, **kw) -> int:
    with pytest.raises(aiohttp.WSServerHandshakeError) as e:
        await conectar(cli, **kw)
    return e.value.status


async def ler_tudo(ws, ate: float = 0.4) -> list[bytes]:
    """As mensagens binárias que chegarem até `ate` s de silêncio."""
    msgs: list[bytes] = []
    while True:
        try:
            msgs.append(await ws.receive_bytes(timeout=ate))
        except (TimeoutError, TypeError):
            return msgs


def vagas_soltas(app: web.Application) -> bool:
    estado = app[ESTADO]
    return estado["abrindo"] == 0 and estado["abrindo_ip"] == {}


def eventos_do_log(saida: str) -> list[dict]:
    return [json.loads(x) for x in saida.splitlines() if x.startswith("{")]


async def pedido_ws_cru(porta: int) -> asyncio.StreamWriter:
    """Um pedido de WebSocket à mão (o navegador pode ir embora no meio)."""
    _, escritor = await asyncio.open_connection("127.0.0.1", porta)
    chave = base64.b64encode(os.urandom(16)).decode()
    escritor.write(
        (
            f"GET /tela/{CID} HTTP/1.1\r\nHost: 127.0.0.1:{porta}\r\nUpgrade: websocket\r\n"
            f"Connection: Upgrade\r\nSec-WebSocket-Key: {chave}\r\nSec-WebSocket-Version: 13\r\n"
            f"Sec-WebSocket-Protocol: binary, tkt.{TICKET}\r\nOrigin: {ORIGEM}\r\n"
            f"X-Forwarded-For: {IP}\r\n\r\n"
        ).encode()
    )
    await escritor.drain()
    return escritor


# ── Fixtures ────────────────────────────────────────────────────────────────


@pytest_asyncio.fixture
async def de(aiohttp_server):
    falso = DeFalso()
    servidor = await aiohttp_server(falso.app())
    falso.url = str(servidor.make_url("")).rstrip("/")
    return falso


@pytest_asyncio.fixture
async def celular():
    c = CelularFalso()
    await c.iniciar()
    yield c
    await c.parar()


@pytest.fixture
def publico(tmp_path_factory):
    """A pasta "publico" do túnel SP (os avisos da vigia), fora da das chaves."""
    return tmp_path_factory.mktemp("publico")


@pytest.fixture
def config(de, celular, tmp_path, publico):
    def montar(**mudar) -> Config:
        base = {
            "de_url": de.url,
            "sp_token": TOKEN,
            "origens": frozenset({ORIGEM}),
            "tunel_host": "127.0.0.1",
            "chaves_dir": tmp_path,
            "publico_dir": publico,
            "porta_base": celular.porta - CID,
            "vigia_s": 0.02,
            "pulso_s": 0.05,
            "pulso_timeout_s": 0.5,
            "pulso_tolera_s": 0.4,
            "conferir_s": 0.5,
            "fim_timeout_s": 0.5,
            "fim_espera_s": 0.01,
            "chaves_s": 3600.0,
            "heartbeat_s": None,
            "fechar_s": 0.5,
        }
        base.update(mudar)
        return Config(**base)

    return montar


@pytest.fixture
def ponte(aiohttp_client, config):
    async def abrir(**mudar):
        return await aiohttp_client(criar_app(config(**mudar)))

    return abrir


# ── Recusas antes de aceitar ────────────────────────────────────────────────


@asincrono
async def test_origem_errada_ou_sem_origem_403_sem_tocar_em_nada(ponte, de, celular):
    cli = await ponte()
    assert await recusa(cli, origem="https://outro.site") == 403
    assert await recusa(cli, origem=None) == 403
    assert await recusa(cli, origem="https://app.hadken.com.outro.site") == 403
    assert de.rota("entrar") == []
    assert celular.conexoes == 0


@asincrono
async def test_id_fora_de_1_a_999(ponte, de, celular):
    cli = await ponte()
    assert await recusa(cli, caminho="/tela/0") == 403
    assert await recusa(cli, caminho="/tela/1000") == 403
    assert await recusa(cli, caminho="/tela/abc") == 404
    assert await recusa(cli, caminho="/outra/7") == 404
    assert de.rota("entrar") == []
    assert celular.conexoes == 0


@asincrono
async def test_ticket_so_no_subprotocolo(ponte, de, celular):
    cli = await ponte()
    assert await recusa(cli, protocolos=("binary",)) == 403
    assert await recusa(cli, protocolos=("binary", "tkt.curto")) == 403
    assert await recusa(cli, protocolos=("binary", f"tkt.{TICKET[:-1]}!")) == 403
    assert await recusa(cli, protocolos=("binary", f"tkt.{TICKET}", f"tkt.{TICKET}x")) == 403
    # No endereço, nunca (vai para os logs), nem junto com o subprotocolo.
    assert await recusa(cli, caminho=f"/tela/{CID}?ticket={TICKET}") == 403
    assert de.rota("entrar") == []
    assert celular.conexoes == 0


@asincrono
async def test_nao_e_websocket_400(ponte, de):
    cli = await ponte()
    r = await cli.get(
        f"/tela/{CID}",
        headers={"Origin": ORIGEM, "Sec-WebSocket-Protocol": f"binary, tkt.{TICKET}"},
    )
    assert r.status == 400
    assert de.rota("entrar") == []


@asincrono
async def test_limite_de_aberturas_por_ip(ponte, de):
    de.entrar_resp = {"ok": False, "ws_code": 4401, "texto": "Ticket inválido"}
    cli = await ponte(limite_por_min=2)
    for _ in range(2):
        ws = await conectar(cli)
        assert (await fechamento(ws))[0] == 4401
    assert await recusa(cli) == 429
    # Outro IP tem a sua conta.
    ws = await conectar(cli, ip="200.9.9.9")
    assert (await fechamento(ws))[0] == 4401
    assert len(de.rota("entrar")) == 3


def test_limite_janela():
    lim = Limite(2, janela=60)
    assert lim.permitir("a", 0) and lim.permitir("a", 1)
    assert not lim.permitir("a", 2)
    assert lim.permitir("b", 2)
    assert lim.permitir("a", 60.5)


@asincrono
async def test_aberturas_ao_mesmo_tempo_tem_teto(ponte, de, celular):
    de.entrar_espera = 0.5
    cli = await ponte(max_abrindo=1)
    primeira = asyncio.create_task(conectar(cli))
    await esperar(lambda: de.rota("entrar") != [])
    assert await recusa(cli, ip="200.9.9.9") == 503
    ws = await primeira
    assert await ws.receive_bytes(timeout=5) == BANNER
    # Terminou de abrir: libera a vaga, mesmo com a sessão aberta.
    de.entrar_resp = {"ok": False, "ws_code": 4401, "texto": "Ticket inválido"}
    de.entrar_espera = 0
    ws2 = await conectar(cli, ip="200.9.9.9")
    assert (await fechamento(ws2))[0] == 4401
    await ws.close()


@asincrono
async def test_aberturas_ao_mesmo_tempo_do_mesmo_ip(ponte, de, celular):
    de.entrar_espera = 0.5
    cli = await ponte(max_abrindo_ip=1)
    primeira = asyncio.create_task(conectar(cli))
    await esperar(lambda: de.rota("entrar") != [])
    # O mesmo IP espera a dele terminar; outro IP, não.
    assert await recusa(cli) == 429
    outra = asyncio.create_task(conectar(cli, ip="200.9.9.9"))
    ws, ws2 = await primeira, await outra
    assert await ws.receive_bytes(timeout=5) == BANNER
    assert await ws2.receive_bytes(timeout=5) == BANNER
    assert len(de.rota("entrar")) == 2
    await ws.close()
    await ws2.close()
    # Terminou de abrir: o IP volta a abrir.
    de.entrar_espera = 0
    ws = await conectar(cli)
    assert await ws.receive_bytes(timeout=5) == BANNER
    await ws.close()


# ── Castigo (ticket inventado) ──────────────────────────────────────────────


def test_chave_do_ip():
    assert chave_do_ip("200.1.2.3") == "200.1.2.3"
    assert chave_do_ip("2804:14c:1:2:aaaa::1") == "2804:14c:1:2::/64"
    assert chave_do_ip("2804:14c:1:2:bbbb:cccc:dddd:eeee") == "2804:14c:1:2::/64"
    assert chave_do_ip("2804:14c:1:3::1") == "2804:14c:1:3::/64"
    assert chave_do_ip("::ffff:200.1.2.3") == "200.1.2.3"
    assert chave_do_ip(None) == chave_do_ip("lixo") == "?"


def test_castigo_conta_seguidas_e_reincidente():
    c = Castigo(3, duracao=600)
    assert not c.errou("a", 0) and not c.errou("a", 10)
    assert not c.castigado("a", 10)
    assert c.errou("a", 20)  # o 3º seguido: começou agora
    assert c.castigado("a", 20) and c.castigado("a", 619)
    assert not c.castigado("b", 20)
    assert not c.castigado("a", 620)
    # Reincidente (até 600 s depois do fim do castigo): de volta no 1º erro.
    assert c.errou("a", 700)
    assert c.castigado("a", 1299)
    # Quieto por 600 s depois do fim: a conta recomeça.
    assert not c.errou("a", 1300 + 600)
    assert not c.castigado("a", 1900)


def test_castigo_abertura_boa_zera_e_erros_espacados_nao_somam():
    c = Castigo(3, duracao=600)
    c.errou("a", 0)
    c.errou("a", 1)
    c.acertou("a")
    assert not c.errou("a", 2) and not c.errou("a", 3)
    assert not c.castigado("a", 3)
    # Mais de 600 s entre um erro e o outro: não são "seguidos".
    d = Castigo(2, duracao=600)
    assert not d.errou("a", 0)
    assert not d.errou("a", 600)
    assert d.errou("a", 601)


def test_castigo_erro_que_chega_durante_o_castigo_nao_encurta_a_reincidencia():
    c = Castigo(2, duracao=600)
    c.errou("a", 0)
    assert c.errou("a", 1)  # castigado até 601
    assert not c.errou("a", 2)  # um pedido que já estava na DE
    assert c.castigado("a", 600)
    # 1000 s depois do 4401 atrasado, mas só 399 s depois do fim do castigo.
    assert c.errou("a", 1000)


@asincrono
async def test_ticket_inventado_seguido_castiga_o_ip(ponte, de, celular, capsys):
    de.entrar_resp = {"ok": False, "ws_code": 4401, "texto": "Ticket inválido"}
    cli = await ponte(castigo_apos=3)
    for _ in range(3):
        ws = await conectar(cli)
        assert await fechamento(ws) == (4401, "Ticket inválido")
    conexoes = celular.conexoes
    # Castigado: 429 antes de tudo (nem TCP até o celular, nem pedido à DE).
    for _ in range(5):
        assert await recusa(cli) == 429
    assert len(de.rota("entrar")) == 3
    assert celular.conexoes == conexoes
    # Outro IP não paga pelo castigado; o mesmo /64 do IPv6, sim.
    ws = await conectar(cli, ip="200.9.9.9")
    assert (await fechamento(ws))[0] == 4401
    for n in range(3):
        ws = await conectar(cli, ip=f"2804:14c:1:2::{n + 1}")
        assert (await fechamento(ws))[0] == 4401
    assert await recusa(cli, ip="2804:14c:1:2::99") == 429
    eventos = [json.loads(x) for x in capsys.readouterr().out.splitlines() if x.startswith("{")]
    castigos = [e for e in eventos if e["evento"] == "ip_castigado"]
    assert [e["conta"] for e in castigos] == [IP, "2804:14c:1:2::/64"]
    assert TICKET not in json.dumps(eventos)


@asincrono
async def test_castigo_das_recusas_da_de_so_conta_4401_e_abertura_boa_zera(ponte, de, celular):
    cli = await ponte(castigo_apos=2)
    invalido = {"ok": False, "ws_code": 4401, "texto": "Ticket inválido"}
    # Outras recusas da DE vêm de ticket que vale: não contam.
    for codigo, texto in ((4409, "Sessão não está mais reservada"), (4404, "Celular desativado")):
        de.entrar_resp = {"ok": False, "ws_code": codigo, "texto": texto}
        ws = await conectar(cli)
        assert (await fechamento(ws))[0] == codigo
    de.entrar_resp = invalido
    ws = await conectar(cli)
    assert (await fechamento(ws))[0] == 4401
    # Uma abertura boa no meio: o 4401 de antes não soma.
    de.entrar_resp = {"ok": True, "sid": SID, "max_s": 60, "ocioso_s": 60}
    ws = await conectar(cli)
    assert await ws.receive_bytes(timeout=5) == BANNER
    await ws.close()
    de.entrar_resp = invalido
    ws = await conectar(cli)
    assert (await fechamento(ws))[0] == 4401
    ws = await conectar(cli)
    assert (await fechamento(ws))[0] == 4401
    assert await recusa(cli) == 429


@asincrono
async def test_sem_tunel_503_sem_chamar_a_de_e_sem_castigo(ponte, de, celular, capsys):
    # Sem túnel SP é do celular (ou da SP), não de quem pede: não castiga.
    cli = await ponte(porta_base=porta_livre() - CID, castigo_apos=2)
    for _ in range(4):
        assert await recusa(cli) == 503
    assert de.rota("entrar") == []
    eventos = eventos_do_log(capsys.readouterr().out)
    assert [e["motivo"] for e in eventos if e["evento"] == "tela_recusada"] == ["sem_tunel"] * 4
    assert not [e for e in eventos if e["evento"] == "ip_castigado"]


# ── Entrar na DE ────────────────────────────────────────────────────────────


@asincrono
async def test_de_fora_502_e_solta_o_celular(ponte, de, celular):
    de.entrar_status = 500
    cli = await ponte()
    assert await recusa(cli) == 502
    await esperar(lambda: celular.fechadas == 1)
    assert de.rota("fim") == []


@asincrono
async def test_de_lenta_ou_inalcancavel_502(ponte, de, celular):
    de.entrar_espera = 1.0
    cli = await ponte(entrar_s=0.2)
    assert await recusa(cli) == 502
    cli2 = await ponte(de_url=f"http://127.0.0.1:{porta_livre()}")
    assert await recusa(cli2) == 502
    await esperar(lambda: celular.fechadas == 2)


@asincrono
async def test_de_recusa_aceita_e_fecha_com_o_codigo_da_de(ponte, de, celular):
    de.entrar_resp = {"ok": False, "ws_code": 4409, "texto": "Sessão não está mais reservada"}
    cli = await ponte()
    ws = await conectar(cli)
    assert await fechamento(ws) == (4409, "Sessão não está mais reservada")
    # (o relato do boot pode chegar à DE depois do entrar)
    corpo, auth = [(c, a) for n, c, a in de.chamadas if n == "entrar"][-1]
    assert corpo == {"ticket": TICKET, "celular_id": CID, "ip": IP, "origem": ORIGEM}
    assert auth == f"Bearer {TOKEN}"
    await esperar(lambda: celular.fechadas == 1)
    assert de.rota("fim") == []


@asincrono
async def test_de_recusa_com_codigo_torto_vira_erro_na_ponte(ponte, de):
    de.entrar_resp = {"ok": False, "ws_code": 1006, "texto": "x"}
    cli = await ponte()
    ws = await conectar(cli)
    assert await fechamento(ws) == (4500, "Erro na ponte")
    de.entrar_resp = {"ok": False, "ws_code": 1008, "texto": "Origem"}
    ws = await conectar(cli)
    assert await fechamento(ws) == (1008, "Origem")


@asincrono
async def test_de_diz_ok_com_resposta_torta(ponte, de, celular):
    de.entrar_resp = {"ok": True, "sid": SID, "max_s": "muito", "ocioso_s": 60}
    cli = await ponte()
    ws = await conectar(cli)
    assert await fechamento(ws) == (4500, "Erro na ponte")
    await esperar(lambda: de.rota("fim") == [{"sid": SID, "celular_id": CID, "motivo": "erro"}])


# ── A bomba ─────────────────────────────────────────────────────────────────


@asincrono
async def test_bomba_nos_dois_sentidos_e_fim_fechou(ponte, de, celular):
    cli = await ponte()
    ws = await conectar(cli)
    assert ws.protocol == "binary"
    assert await ws.receive_bytes(timeout=5) == BANNER
    await ws.send_bytes(BANNER)
    await ws.send_bytes(bytes(range(256)))
    await esperar(lambda: bytes(celular.recebido) == BANNER + bytes(range(256)))
    await ws.close()
    await esperar(lambda: de.rota("fim") != [])
    assert de.rota("fim") == [{"sid": SID, "celular_id": CID, "motivo": "fechou"}]
    await esperar(lambda: celular.fechadas == 1)
    # O pulso leva o sid e o celular.
    assert all(c == {"sid": SID, "celular_id": CID} for c in de.rota("pulso"))


@asincrono
async def test_ping_do_websocket_nao_derruba_e_o_navegador_sumido_fecha(ponte, de, celular):
    cli = await ponte(heartbeat_s=0.1)
    ws = await conectar(cli)
    assert await ws.receive_bytes(timeout=5) == BANNER

    async def ler() -> None:  # o cliente do aiohttp só responde ao ping lendo
        async for _ in ws:
            pass

    lendo = asyncio.create_task(ler())
    await asyncio.sleep(0.6)
    assert de.rota("fim") == []
    await ws.close()
    await lendo
    await esperar(lambda: de.rota("fim") != [])
    assert de.rota("fim")[0]["motivo"] == "fechou"
    # Navegador que não responde mais (Wi-Fi caiu sem fechar): fecha como "fechou".
    ws = await cli.ws_connect(
        f"/tela/{CID}",
        protocols=("binary", f"tkt.{TICKET}"),
        headers={"Origin": ORIGEM, "X-Forwarded-For": IP},
        autoping=False,
    )
    await esperar(lambda: len(de.rota("fim")) == 2)
    assert de.rota("fim")[1]["motivo"] == "fechou"
    await ws.close()


@asincrono
async def test_mensagem_grande_demais(ponte, de, celular):
    cli = await ponte()
    ws = await conectar(cli)
    assert await ws.receive_bytes(timeout=5) == BANNER
    await ws.send_bytes(b"\x04" * (1 << 20))  # 1 MiB passa
    # O aiohttp recusa pelo cabeçalho do quadro e fecha sozinho (1009) antes de
    # o resto chegar: o envio pode nem terminar.
    with contextlib.suppress(ConnectionError):
        await ws.send_bytes(b"\x04" * ((1 << 20) + 1))
    await esperar(lambda: de.rota("fim") != [])
    assert de.rota("fim")[0]["motivo"] == "grande"
    # O 1 MiB passou inteiro ao celular.
    await esperar(lambda: celular.fechadas == 1)
    assert len(celular.recebido) == 1 << 20


@asincrono
async def test_fim_tenta_tres_vezes(ponte, de, celular):
    de.fim_status = 500
    cli = await ponte()
    ws = await conectar(cli)
    await ws.receive_bytes(timeout=5)
    await ws.close()
    await esperar(lambda: len(de.rota("fim")) == 3)
    await asyncio.sleep(0.1)
    assert len(de.rota("fim")) == 3


@asincrono
@pytest.mark.parametrize(
    ("parar", "codigo", "texto"),
    [
        ("botao", 4001, "Sessão encerrada"),
        ("desativado", 4001, "Sessão encerrada"),
        ("substituida", 4004, "Aberta de novo em outra aba"),
        ("sumiu", 4005, "Encerrada em outra tela"),
        ("coisa_nova", 4500, "Erro na ponte"),
    ],
)
async def test_pulso_manda_parar(ponte, de, celular, parar, codigo, texto):
    cli = await ponte()
    ws = await conectar(cli)
    assert await ws.receive_bytes(timeout=5) == BANNER
    de.pulso_resp = {"parar": parar}
    assert await fechamento(ws) == (codigo, texto)
    motivo = parar if parar != "coisa_nova" else "erro"
    await esperar(lambda: de.rota("fim") != [])
    assert de.rota("fim")[0]["motivo"] == motivo
    await esperar(lambda: celular.fechadas == 1)


@asincrono
async def test_de_calada_no_pulso_fecha_com_erro(ponte, de, celular):
    de.pulso_status = 500
    cli = await ponte()
    t0 = time.monotonic()
    ws = await conectar(cli)
    assert await fechamento(ws) == (4500, "Erro na ponte")
    assert time.monotonic() - t0 >= 0.4  # tolera as falhas por pulso_tolera_s
    assert len(de.rota("pulso")) >= 3
    await esperar(lambda: de.rota("fim") != [])
    assert de.rota("fim")[0]["motivo"] == "erro"


@asincrono
async def test_pulso_que_volta_nao_fecha(ponte, de, celular):
    de.pulso_status = 500
    cli = await ponte()
    ws = await conectar(cli)
    await ws.receive_bytes(timeout=5)
    await asyncio.sleep(0.25)
    de.pulso_status = 200
    await asyncio.sleep(0.5)
    assert de.rota("fim") == []
    await ws.close()


@asincrono
async def test_tempo_maximo(ponte, de):
    de.entrar_resp = {"ok": True, "sid": SID, "max_s": 0.3, "ocioso_s": 60}
    cli = await ponte()
    ws = await conectar(cli)
    assert await fechamento(ws) == (4002, "Tempo máximo")
    await esperar(lambda: de.rota("fim") != [])
    assert de.rota("fim")[0]["motivo"] == "tempo_maximo"


def test_eh_uso():
    assert not eh_uso(PEDIDO_DE_QUADRO)
    assert not eh_uso(PEDIDO_DE_QUADRO * 2)
    assert eh_uso(TECLA)
    assert eh_uso(PEDIDO_DE_QUADRO + TECLA)
    assert eh_uso(b"")


@asincrono
async def test_sem_uso_pedido_de_quadro_nao_conta(ponte, de, celular):
    de.entrar_resp = {"ok": True, "sid": SID, "max_s": 60, "ocioso_s": 0.4}
    cli = await ponte()
    ws = await conectar(cli)
    await ws.receive_bytes(timeout=5)

    async def mandar(dados: bytes, por: float) -> None:
        fim = time.monotonic() + por
        while time.monotonic() < fim and not ws.closed:
            try:
                await ws.send_bytes(dados)
            except ConnectionError:
                return
            await asyncio.sleep(0.05)

    # Mexendo (tecla) por mais que o limite: continua aberta.
    await mandar(TECLA, 0.8)
    assert de.rota("fim") == []
    # Só olhando (pedido de quadro): fecha por sem uso.
    olhar = asyncio.create_task(mandar(PEDIDO_DE_QUADRO, 3.0))
    assert await fechamento(ws) == (4003, "Sem uso")
    olhar.cancel()
    await esperar(lambda: de.rota("fim") != [])
    assert de.rota("fim")[0]["motivo"] == "ocioso"


@asincrono
async def test_sem_tela_503_sem_gastar_o_ticket(ponte, de, celular):
    # A porta do túnel abre, mas o VNC não cumprimenta: 503 ANTES de ir à DE
    # (o ticket fica intacto e o navegador cai para a Alemanha).
    celular.modo = "fecha_ja"
    cli = await ponte()
    assert await recusa(cli) == 503
    assert de.rota("entrar") == []
    assert de.rota("fim") == []
    await esperar(lambda: celular.fechadas == 1)


@asincrono
async def test_porta_presa_pela_sessao_morta_503_no_prazo(ponte, de, celular):
    # Celular reiniciou: o sshd ainda segura a porta da sessão morta e aceita o
    # TCP sem resposta. A ponte desiste em conectar_s, sem gastar o ticket.
    celular.modo = "mudo"
    cli = await ponte(conectar_s=0.3)
    t0 = time.monotonic()
    assert await recusa(cli) == 503
    assert time.monotonic() - t0 < 2.0
    assert de.rota("entrar") == []
    assert celular.conexoes == 1


@asincrono
async def test_cumprimento_que_nao_e_vnc_503(ponte, de, celular):
    celular.modo = "lixo"
    cli = await ponte()
    assert await recusa(cli) == 503
    assert de.rota("entrar") == []


@asincrono
async def test_cumprimento_lido_chega_ao_navegador_uma_vez_so(ponte, de, celular):
    cli = await ponte()
    ws = await conectar(cli)
    assert await ws.receive_bytes(timeout=5) == BANNER
    await ws.send_bytes(PEDIDO_DE_QUADRO)
    await esperar(lambda: bytes(celular.recebido) == PEDIDO_DE_QUADRO)
    with pytest.raises(asyncio.TimeoutError):
        await ws.receive_bytes(timeout=0.3)
    await ws.close()


# ── A sonda do cumprimento (antes de gastar o ticket) ───────────────────────


@asincrono
async def test_cumprimento_em_dois_pedacos_dentro_do_prazo(ponte, de):
    cel = await CelularRoteiro([(0, b"RFB 00"), (0.3, b"3.008\n")]).iniciar()
    try:
        cli = await ponte(porta_base=cel.porta - CID, conectar_s=1.0)
        ws = await conectar(cli)
        msgs = await ler_tudo(ws)
        # Juntado e inteiro na 1ª mensagem.
        assert msgs == [BANNER]
        assert len(de.rota("entrar")) == 1
        await ws.send_bytes(PEDIDO_DE_QUADRO)
        await esperar(lambda: bytes(cel.recebido) == PEDIDO_DE_QUADRO)
        await ws.close()
        await esperar(lambda: de.rota("fim") != [])
        assert de.rota("fim")[0]["motivo"] == "fechou"
        assert vagas_soltas(cli.app)
    finally:
        await cel.parar()


@asincrono
async def test_cumprimento_em_dois_pedacos_passando_do_prazo_503(ponte, de):
    # conectar_s vale para o TCP e o cumprimento juntos.
    cel = await CelularRoteiro([(0, b"RFB 00"), (0.6, b"3.008\n")]).iniciar()
    try:
        cli = await ponte(porta_base=cel.porta - CID, conectar_s=0.3)
        t0 = time.monotonic()
        assert await recusa(cli) == 503
        assert time.monotonic() - t0 < 0.6
        assert de.rota("entrar") == []
        await esperar(lambda: cel.fechadas == 1)
        assert vagas_soltas(cli.app)
    finally:
        await cel.parar()


@asincrono
async def test_cumprimento_e_mais_bytes_no_mesmo_envio_sem_perder_nem_duplicar(ponte, de):
    extra = b"\x01\x02" + b"Z" * 5000  # colado no mesmo envio
    cel = await CelularRoteiro([(0, BANNER + extra)]).iniciar()
    try:
        cli = await ponte(porta_base=cel.porta - CID)
        ws = await conectar(cli)
        msgs = await ler_tudo(ws)
        assert msgs[0] == BANNER
        assert b"".join(msgs) == BANNER + extra
        await ws.close()
    finally:
        await cel.parar()


@pytest.mark.parametrize(
    ("roteiro", "rst", "fechar", "conectar_s", "erro"),
    [
        ([], False, True, 1.0, "IncompleteReadError"),  # aceita e fecha
        ([(0, b"RFB 003")], False, True, 1.0, "IncompleteReadError"),  # metade e fecha
        ([(0, b"RFB 003.00")], True, False, 1.0, "ConnectionResetError"),  # metade e RST
        ([(0, b"SSH-2.0-xyz\n")], False, False, 1.0, "ValueError"),  # 12 bytes que não são VNC
        ([(5.0, BANNER)], False, False, 0.2, "TimeoutError"),  # calado
    ],
    ids=["eof", "metade_eof", "metade_rst", "lixo", "mudo"],
)
@asincrono
async def test_erros_da_sonda_soltam_a_vaga_e_fecham(
    ponte, de, capsys, roteiro, rst, fechar, conectar_s, erro
):
    cel = await CelularRoteiro(roteiro, rst=rst, fechar=fechar).iniciar()
    try:
        cli = await ponte(porta_base=cel.porta - CID, conectar_s=conectar_s, max_abrindo_ip=1)
        assert await recusa(cli) == 503
        assert de.rota("entrar") == []
        assert vagas_soltas(cli.app)
        await esperar(lambda: cel.fechadas == cel.conexoes == 1)
        # A vaga do IP voltou: a próxima chega à sonda de novo (não 429 ocupada_ip).
        assert await recusa(cli) == 503
        assert cel.conexoes == 2
        recusas = [
            e for e in eventos_do_log(capsys.readouterr().out) if e["evento"] == "tela_recusada"
        ]
        assert [(e["motivo"], e["erro"]) for e in recusas] == [("sem_tela", erro)] * 2
    finally:
        await cel.parar()


@asincrono
@pytest.mark.parametrize(
    ("modo", "erro"), [("fecha_ja", "IncompleteReadError"), ("lixo", "ValueError")]
)
async def test_ticket_inventado_contra_tela_parada_leva_castigo(
    ponte, de, celular, capsys, modo, erro
):
    # Fora de sessão o celular não escuta a tela: o sshd aceita e fecha (EOF).
    # O ticket inventado nunca chegaria ao 4401 da DE; o sem_tela conta como ele.
    celular.modo = modo
    cli = await ponte(castigo_apos=3)
    for _ in range(3):
        assert await recusa(cli) == 503
    assert celular.conexoes == 3
    # Castigado: 429 antes de tudo (nem TCP até o celular, nem DE).
    assert await recusa(cli) == 429
    assert celular.conexoes == 3
    assert de.rota("entrar") == []
    # Outro IP não paga pelo castigado.
    assert await recusa(cli, ip="200.9.9.9") == 503
    eventos = eventos_do_log(capsys.readouterr().out)
    assert [e["conta"] for e in eventos if e["evento"] == "ip_castigado"] == [IP]
    assert {e["erro"] for e in eventos if e.get("motivo") == "sem_tela"} == {erro}


@asincrono
async def test_sem_tela_e_4401_somam_no_mesmo_castigo(ponte, de, celular):
    cli = await ponte(castigo_apos=2)
    celular.modo = "fecha_ja"
    assert await recusa(cli) == 503
    celular.modo = "rfb"
    de.entrar_resp = {"ok": False, "ws_code": 4401, "texto": "Ticket inválido"}
    ws = await conectar(cli)
    assert (await fechamento(ws))[0] == 4401
    assert await recusa(cli) == 429
    assert len(de.rota("entrar")) == 1


@asincrono
async def test_celular_mudo_ou_rst_nao_castiga(ponte, de, celular, capsys):
    # Calado = a sessão SSH morta logo depois de o celular reiniciar; RST = a
    # rede. São do celular, não de quem pede: não contam para o castigo.
    celular.modo = "mudo"
    cli = await ponte(conectar_s=0.2, castigo_apos=2)
    for _ in range(4):
        assert await recusa(cli) == 503
    assert celular.conexoes == 4
    cel = await CelularRoteiro([(0, b"RFB 003.00")], rst=True).iniciar()
    try:
        cli = await ponte(porta_base=cel.porta - CID, castigo_apos=2)
        for _ in range(4):
            assert await recusa(cli) == 503
        assert cel.conexoes == 4
    finally:
        await cel.parar()
    eventos = eventos_do_log(capsys.readouterr().out)
    assert [e["erro"] for e in eventos if e.get("motivo") == "sem_tela"] == (
        ["TimeoutError"] * 4 + ["ConnectionResetError"] * 4
    )
    assert not [e for e in eventos if e["evento"] == "ip_castigado"]
    assert de.rota("entrar") == []


@asincrono
@pytest.mark.parametrize("cancela", [False, True], ids=["producao", "servidor_de_teste"])
async def test_navegador_sai_durante_a_sonda_nao_gasta_o_ticket(config, de, capsys, cancela):
    # Na produção (web.run_app) o aiohttp NÃO cancela a rota quando a conexão
    # cai (handler_cancellation=False, o padrão): a sonda termina e a ponte tem
    # de notar sozinha que o navegador foi embora. No servidor de teste do
    # aiohttp (handler_cancellation=True) a rota é cancelada no meio da sonda.
    cel = await CelularRoteiro([(0.5, BANNER)]).iniciar()
    app = criar_app(config(porta_base=cel.porta - CID, conectar_s=2.0))
    # "producao" = o AppRunner sem mexer no padrão (o mesmo do web.run_app).
    extra = {"handler_cancellation": True} if cancela else {}
    runner = web.AppRunner(app, access_log=None, **extra)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    try:
        navegador = await pedido_ws_cru(runner.addresses[0][1])
        await esperar(lambda: cel.conexoes == 1)
        navegador.close()  # foi embora no meio da sonda
        await esperar(lambda: cel.fechadas == 1)
        await asyncio.sleep(0.7)  # o cumprimento já teria chegado
        assert de.rota("entrar") == [] and de.rota("fim") == []
        assert vagas_soltas(app)
        recusas = [
            (e["status"], e["motivo"])
            for e in eventos_do_log(capsys.readouterr().out)
            if e["evento"] == "tela_recusada"
        ]
        assert recusas == ([] if cancela else [(499, "navegador_saiu")])
    finally:
        await runner.cleanup()
        await cel.parar()


@asincrono
async def test_navegador_que_sai_durante_a_sonda_conta_no_castigo(config, de, capsys):
    # A sonda já abriu o TCP (e o cliente VNC) no celular: quem fecha logo depois
    # do pedido não pode sondar um celular de tela ligada sem nunca ser castigado.
    cel = await CelularRoteiro([(0.5, BANNER)]).iniciar()
    app = criar_app(config(porta_base=cel.porta - CID, conectar_s=2.0, castigo_apos=2))
    runner = web.AppRunner(app, access_log=None)  # o padrão da produção
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    try:
        for n in (1, 2):
            navegador = await pedido_ws_cru(runner.addresses[0][1])
            await esperar(lambda n=n: cel.conexoes == n)
            navegador.close()
            await esperar(lambda n=n: cel.fechadas == n)
        await asyncio.sleep(0.7)
        eventos = eventos_do_log(capsys.readouterr().out)
        assert [e["motivo"] for e in eventos if e["evento"] == "tela_recusada"] == [
            "navegador_saiu",
            "navegador_saiu",
        ]
        assert [e for e in eventos if e["evento"] == "ip_castigado"]
        assert de.rota("entrar") == []
    finally:
        await runner.cleanup()
        await cel.parar()


@asincrono
async def test_celular_caiu(ponte, de, celular):
    celular.modo = "cai_depois"
    cli = await ponte()
    ws = await conectar(cli)
    assert await ws.receive_bytes(timeout=5) == BANNER
    assert await fechamento(ws) == (4503, "O celular caiu")
    await esperar(lambda: de.rota("fim") != [])
    assert de.rota("fim")[0]["motivo"] == "celular_caiu"


@asincrono
async def test_encerrar_vence_o_celular_caiu(ponte, de, celular):
    # O Encerrar manda o stop: o celular cai antes do próximo pulso.
    celular.modo = "cai_depois"
    de.pulso_resp = {"parar": "botao"}
    cli = await ponte(pulso_s=60.0)
    ws = await conectar(cli)
    assert await fechamento(ws) == (4001, "Sessão encerrada")
    await esperar(lambda: de.rota("fim") != [])
    assert de.rota("fim")[0]["motivo"] == "botao"
    assert len(de.rota("pulso")) == 1


@asincrono
async def test_desligar_a_ponte_fecha_as_sessoes_e_avisa_o_fim(aiohttp_server, config, de):
    servidor = await aiohttp_server(criar_app(config()))
    async with aiohttp.ClientSession() as s:
        ws = await s.ws_connect(
            servidor.make_url(f"/tela/{CID}"),
            protocols=("binary", f"tkt.{TICKET}"),
            headers={"Origin": ORIGEM, "X-Forwarded-For": IP},
        )
        assert await ws.receive_bytes(timeout=5) == BANNER
        lendo = asyncio.create_task(fechamento(ws))
        await servidor.close()
        assert await lendo == (4500, "Erro na ponte")
    assert de.rota("fim") == [{"sid": SID, "celular_id": CID, "motivo": "erro"}]


# ── Chaves ──────────────────────────────────────────────────────────────────


def test_validar_chaves_aceita_o_formato_da_de():
    texto = CABECALHO + linha(1) + "\n" + linha(999) + "\n"
    assert validar_chaves(texto) == texto
    assert validar_chaves(CABECALHO) == CABECALHO
    assert validar_chaves("") == ""
    # Sem a última quebra de linha: completa.
    assert validar_chaves(CABECALHO + linha(7)) == CABECALHO + linha(7) + "\n"


@pytest.mark.parametrize(
    "estranha",
    [
        # A linha da DE (tela + controle): a SP só tem a tela.
        linha(7).replace('" ssh', '",permitlisten="0.0.0.0:16907" ssh'),
        linha(7, porta=15908),
        linha(0, porta=15900),
        linha(1000, porta=16900),
        linha(7).replace("restrict,", 'command="/bin/sh",restrict,'),
        linha(7).replace("0.0.0.0", "127.0.0.1"),  # noqa: S104
        linha(7, chave=chave_pub(7)[:-1] + "!"),
        linha(7, chave=base64.b64encode(b"\x00\x00\x00\x07ssh-rsa" + b"x" * 40).decode()),
        linha(7) + " extra",
        " " + linha(7),
        linha(7) + "\r",
        "\t# comentário com tab",
        "ssh-ed25519 " + chave_pub(7),
        linha(7) + "\n" + linha(7),
    ],
)
def test_validar_chaves_recusa_linha_estranha(estranha):
    with pytest.raises(ChavesInvalidasError):
        validar_chaves(CABECALHO + linha(1) + "\n" + estranha + "\n")


def test_validar_chaves_recusa_o_que_nao_e_texto():
    for coisa in (None, 1, ["a"], {"a": 1}):
        with pytest.raises(ChavesInvalidasError):
            validar_chaves(coisa)
    with pytest.raises(ChavesInvalidasError):
        validar_chaves("#" * (1 << 21))


@asincrono
async def test_laco_de_chaves_grava_a_linha_boa(ponte, de, tmp_path):
    arquivo = tmp_path / "authorized_keys"
    await ponte()  # o laço roda no boot
    await esperar(arquivo.exists)
    assert arquivo.read_text() == CABECALHO + linha(CID) + "\n"
    assert stat.S_IMODE(arquivo.stat().st_mode) == 0o644
    assert de.chamadas[0][2] == f"Bearer {TOKEN}"


@asincrono
async def test_chaves_so_regrava_se_mudou_e_recusa_o_estranho(config, de, tmp_path):
    arquivo = tmp_path / "authorized_keys"
    async with aiohttp.ClientSession(headers={"Authorization": f"Bearer {TOKEN}"}) as http:
        cliente_de = DE(config(), http)
        assert await sincronizar_chaves(cliente_de, tmp_path) is True
        inode = arquivo.stat().st_ino
        assert await sincronizar_chaves(cliente_de, tmp_path) is False
        assert arquivo.stat().st_ino == inode
        bom = arquivo.read_text()

        # Linha estranha: o arquivo velho fica.
        de.chaves_texto = CABECALHO + linha(CID) + "\nssh-ed25519 " + chave_pub(9) + " intruso\n"
        with pytest.raises(ChavesInvalidasError):
            await sincronizar_chaves(cliente_de, tmp_path)
        assert arquivo.read_text() == bom

        # DE fora / sem o campo: o arquivo velho fica.
        de.chaves_status = 500
        with pytest.raises(DEError):
            await sincronizar_chaves(cliente_de, tmp_path)
        de.chaves_status = 200
        de.chaves_texto = None
        with pytest.raises(ChavesInvalidasError):
            await sincronizar_chaves(cliente_de, tmp_path)
        assert arquivo.read_text() == bom

        # Celular novo e um que saiu: grava.
        de.chaves_texto = CABECALHO + linha(8) + "\n"
        assert await sincronizar_chaves(cliente_de, tmp_path) is True
        assert arquivo.read_text() == CABECALHO + linha(8) + "\n"
    # Nenhum temporário sobrando.
    assert sorted(p.name for p in tmp_path.iterdir()) == ["authorized_keys"]


@asincrono
async def test_token_errado_a_de_responde_404(config, de, tmp_path):
    async with aiohttp.ClientSession(headers={"Authorization": "Bearer outro"}) as http:
        with pytest.raises(DEError) as e:
            await sincronizar_chaves(DE(config(), http), tmp_path)
    assert e.value.motivo == "http_404"
    assert not (tmp_path / "authorized_keys").exists()


# ── Relato à DE ─────────────────────────────────────────────────────────────

AVISO = "1765400000 SHA256:" + "A" * 43 + " duas_conexoes\n"


@asincrono
async def test_relato_no_boot_depois_da_busca_com_o_arquivo_e_os_avisos(ponte, de, publico):
    (publico / "alertas").write_text(AVISO)
    cli = await ponte()
    await esperar(lambda: cli.app[ESTADO]["relato"] == "ok")
    assert de.rota("estado") == [
        {"authorized_keys": CABECALHO + linha(CID) + "\n", "alertas": AVISO}
    ]
    nomes = [n for n, _, _ in de.chamadas]
    assert nomes.index("chaves") < nomes.index("estado")
    assert de.chamadas[nomes.index("estado")][2] == f"Bearer {TOKEN}"


@asincrono
async def test_relato_vai_mesmo_com_a_busca_falhando(ponte, de, tmp_path):
    # O arquivo velho fica no disco e vale no sshd: a DE tem de saber.
    velho = CABECALHO + linha(8) + "\n"
    (tmp_path / "authorized_keys").write_text(velho)
    de.chaves_status = 500
    cli = await ponte()
    await esperar(lambda: cli.app[ESTADO]["relato"] == "ok")
    assert cli.app[ESTADO]["chaves"] == "falhou"
    assert de.rota("estado") == [{"authorized_keys": velho, "alertas": ""}]
    r = await cli.get("/saude")
    assert (await r.json())["relato"] == "ok"


@asincrono
async def test_sem_a_pasta_dos_avisos_nao_relata(ponte, de, tmp_path, capsys):
    # Volume sem montar: "nenhum aviso" seria mentira; sem relato, a DE não oferece a SP.
    cli = await ponte(publico_dir=tmp_path / "sem_montar")
    await esperar(lambda: cli.app[ESTADO]["relato"] != "nunca")
    assert cli.app[ESTADO]["relato"] == "sem_avisos"
    assert de.rota("chaves") != [] and de.rota("estado") == []
    assert '"evento": "relato_sem_avisos"' in capsys.readouterr().out


@asincrono
async def test_relatar_estado_le_o_disco(config, de, tmp_path):
    arquivo = tmp_path / "authorized_keys"
    async with aiohttp.ClientSession(headers={"Authorization": f"Bearer {TOKEN}"}) as http:
        cfg = config()
        cliente_de = DE(cfg, http)
        # Sem arquivo: null.
        await relatar_estado(cliente_de, cfg)
        assert de.rota("estado")[-1] == {"authorized_keys": None, "alertas": ""}
        # O que está no disco (não o que a DE mandaria agora).
        velho = CABECALHO + linha(8) + "\n"
        arquivo.write_text(velho)
        await relatar_estado(cliente_de, cfg)
        assert de.rota("estado")[-1] == {"authorized_keys": velho, "alertas": ""}
        # Fora do ASCII ou grande demais: null (a DE trata como "não bate").
        arquivo.write_bytes(b"\xff\n")
        await relatar_estado(cliente_de, cfg)
        assert de.rota("estado")[-1]["authorized_keys"] is None
        arquivo.write_text("#" * ((1 << 20) + 1))
        await relatar_estado(cliente_de, cfg)
        assert de.rota("estado")[-1]["authorized_keys"] is None
        # A DE recusou o relato.
        de.estado_status = 422
        with pytest.raises(DEError) as e:
            await relatar_estado(cliente_de, cfg)
        assert e.value.motivo == "http_422"


def test_ler_alertas_cabe_no_limite_da_de_sem_linha_cortada(tmp_path):
    assert ler_alertas(tmp_path) == ""  # sem arquivo = nenhum aviso
    aviso = AVISO.replace("duas_conexoes", "disputa")
    vezes = ALERTAS_MAX // len(aviso) + 10
    assert ALERTAS_MAX % len(aviso)  # o corte cai no meio de uma linha
    (tmp_path / "alertas").write_text(aviso * vezes)
    texto = ler_alertas(tmp_path)
    assert 0 < len(texto) <= ALERTAS_MAX
    assert texto.endswith("\n") and set(texto.splitlines()) == {aviso.strip()}
    # Um caractere por byte (o que não é ASCII vira "?"): o limite da DE é em caracteres.
    (tmp_path / "alertas").write_bytes(b"\xc3\xa9x\n")
    assert ler_alertas(tmp_path) == "??x\n"
    # Sem a pasta: erro, não "nenhum aviso".
    with pytest.raises(OSError):
        ler_alertas(tmp_path / "nao_existe")


# ── Saúde, configuração e log ───────────────────────────────────────────────


@asincrono
async def test_saude_so_de_dentro(ponte):
    cli = await ponte()
    r = await cli.get("/saude")
    assert r.status == 200
    assert (await r.json())["ok"] is True
    r = await cli.get("/saude", headers={"X-Forwarded-For": IP})
    assert r.status == 404


def test_config_do_ambiente():
    env = {
        "DE_URL": "https://app.hadken.com/",
        "SP_TOKEN": TOKEN,
        "ORIGENS": "https://App.Hadken.com/, https://outra.hadken.com",
        "TUNEL_HOST": "tunel_sp",
    }
    cfg = Config.do_ambiente(env)
    assert cfg.de_url == "https://app.hadken.com"
    assert cfg.origens == {"https://app.hadken.com", "https://outra.hadken.com"}
    assert cfg.tunel_host == "tunel_sp"
    assert cfg.chaves_dir == Path("/chaves") and cfg.publico_dir == Path("/publico")
    assert TOKEN not in repr(cfg)
    for chave, ruim in (
        ("SP_TOKEN", "curto"),
        ("SP_TOKEN", "x" * 20 + " " + "y" * 20),
        ("SP_TOKEN", ""),
        ("DE_URL", "http://app.hadken.com"),
        ("DE_URL", "https://app.hadken.com/api"),
        ("DE_URL", "https://u:s@app.hadken.com"),
        ("ORIGENS", ""),
        ("TUNEL_HOST", "tunel sp"),
    ):
        with pytest.raises(ConfigInvalidaError) as e:
            Config.do_ambiente({**env, chave: ruim})
        assert TOKEN not in str(e.value)


@asincrono
async def test_log_sem_ticket_nem_token(ponte, de, celular, capsys):
    cli = await ponte()
    assert await recusa(cli, origem="https://outro.site") == 403
    ws = await conectar(cli)
    await ws.receive_bytes(timeout=5)
    await ws.close()
    await esperar(lambda: de.rota("fim") != [])
    saida = capsys.readouterr().out
    eventos = [json.loads(x)["evento"] for x in saida.splitlines() if x.startswith("{")]
    assert "tela_recusada" in eventos and "tela_aberta" in eventos and "tela_fechou" in eventos
    assert TICKET not in saida
    assert TOKEN not in saida
