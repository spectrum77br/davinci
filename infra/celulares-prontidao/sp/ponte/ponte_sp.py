"""Ponte de São Paulo (SP) para a tela dos celulares de prontidão (10/12/2026).

Um cano com pulso. Os BYTES da tela passam navegador ⇄ esta ponte ⇄ túnel SP ⇄
celular, tudo no Brasil (~15 ms), em vez de cruzar o Atlântico duas vezes por
quadro. TODA a regra (quem pode, ticket, trava da sessão, Encerrar, Histórico,
stop da captura) continua na Alemanha (DE, a api do DaVinci), que esta ponte
consulta por HTTPS com o segredo partilhado (SP_TOKEN, cabeçalho Bearer):

  POST {DE_URL}/api/celulares-sp/entrar  gasta o ticket e registra a sessão
  POST {DE_URL}/api/celulares-sp/pulso   a cada 2 s: a DE manda parar?
  POST {DE_URL}/api/celulares-sp/fim     no fim (a DE solta a trava, manda o stop
                                         e grava o Histórico)
  GET  {DE_URL}/api/celulares-sp/chaves  a cada 60 s: o authorized_keys do túnel SP
  POST {DE_URL}/api/celulares-sp/estado  logo depois (mesmo se a busca falhou): o
                                         que está no disco daqui (ver "Relato")

`GET /tela/<id>` (WebSocket, atrás do Caddy). Tudo é conferido ANTES de aceitar,
e a recusa é uma resposta HTTP: o navegador vê 1006 e cai sozinho para a ligação
pela DE, com o ticket intacto.
  1. id 1..999 e Origin na lista ORIGENS (403);
  2. ticket só no subprotocolo "tkt.<t>" (403); nada no endereço (?ticket= → 403);
     pedido que não é WebSocket → 400;
  3. IP de castigo (429, ver abaixo); no máximo `limite_por_min` aberturas por
     minuto por IP (429), `max_abrindo` aberturas em andamento ao mesmo tempo
     (503) e `max_abrindo_ip` delas do mesmo IP (429);
  4. TCP até TUNEL_HOST:15900+id E o cumprimento do VNC ("RFB 003.008"),
     `conectar_s` (2 s) no total: sem túnel SP daquele celular → 503 sem_tunel;
     túnel sem cumprimento (a porta fecha na hora, fica calada ou responde
     outra coisa) → 503 sem_tela. Nos dois, o ticket NÃO foi gasto. O
     cumprimento lido vai ao navegador antes de tudo. O navegador que foi
     embora durante a sonda → 499 navegador_saiu, sem ir à DE (na produção o
     aiohttp não cancela a rota quando a conexão cai);
  5. entrar na DE (gasta o ticket), `entrar_s` (4 s): fora do ar/erro HTTP →
     502 (o ticket pode ter sido gasto: o navegador cai para a DE e vê "Ticket
     inválido"; aceitável). Se a DE passar dos 4 s, a ponte desiste (502) e o
     navegador cai para a DE com o mesmo ticket: a DE devolve o ticket se
     notar a desistência antes de registrar a sessão e, depois disso, a
     Alemanha retoma a sessão que nunca pulsou. Recusa da DE → aceita e fecha
     com o código e o texto que a DE mandou (os mesmos da rota WS da DE: 4401,
     4404, 4409, 1008, 4500).

Castigo: esta ponte não tem como conferir o ticket (só a DE sabe se vale), e
cada ticket inventado custa um TCP até o celular (pelo 4G) e uma consulta à DE.
Contam como erro do IP (IPv6: a rede /64): o 4401 da DE e o 503 sem_tela em que
a porta fechou sem cumprimentar (EOF: fora de sessão o celular não escuta a
tela) ou cumprimentou com outra coisa — sem este, um ticket inventado contra um
celular parado nunca chegaria à DE. O tempo esgotado (sessão SSH morta logo
depois de o celular reiniciar) e o erro de rede da sonda não contam. O IP que
erra `castigo_apos` vezes seguidas (sem nenhuma abertura boa no meio, cada uma
a menos de `castigo_s` da anterior) fica `castigo_s` levando 429 logo no passo
3 — nem TCP, nem DE. Reincidente (errou de novo até `castigo_s` depois do fim
do castigo) volta ao castigo no 1º erro. Para quem é de verdade (o escritório
divide um IP), o 429 só faz o navegador abrir pela DE.

Depois, a bomba é a mesma da ponte da DE (apps/api/app/celulares/ponte.py):
navegador → celular, celular → navegador, vigia (tempo máximo e sem uso, com os
limites que a DE mandou no entrar) e, no lugar da trava no Redis, o pulso na DE
a cada 2 s (`parar` → fecha com o código daquele motivo; 30 s seguidos sem falar
com a DE → "erro"). Mesmos códigos de fechamento:
  4001 Sessão encerrada · 4002 Tempo máximo · 4003 Sem uso · 4004 Aberta de novo
  em outra aba · 4005 Encerrada em outra tela · 4502 A tela do celular não abriu
  · 4503 O celular caiu · 4500 Erro na ponte.
4502 × 4503: como o cumprimento é lido ANTES de aceitar (passo 4), a sessão
aceita já recebeu o 1º byte do celular; fechar depois disso é, na prática,
sempre 4503 (o celular caiu). O 4502 (a tela não abriu) só vem pela Alemanha,
onde o sshd do túnel aceita a conexão e só então pede ao celular. Quando o
celular cai, uma última conferida na DE: o "Encerrar" manda o stop e a tela
cai antes do próximo pulso, mas o motivo é o botão.

No fim: fecha o TCP e o WebSocket (menos quando o navegador fechou) e avisa o
/fim (3 tentativas em ~10 s). Se nem assim, a DE fecha sozinha a sessão sem
pulso há 30 s ("A ponte de São Paulo parou de responder").

O authorized_keys do túnel SP vem da DE (laço de chaves) e só é gravado se
TODAS as linhas forem vazias, comentário ou exatamente (numa linha só)
  restrict,port-forwarding,permitlisten="0.0.0.0:<15900+id>"
      ssh-ed25519 <base64> davinci-celular-<id>
(só a porta da TELA: a SP não tem o controle). Qualquer outra coisa = mantém o
arquivo velho e avisa no log.

Relato: a cada volta do laço de chaves (no boot também, e mesmo quando a busca
ou a gravação falhou) a ponte manda à DE o authorized_keys que ESTÁ no disco (o
que o sshd daqui usa; null = sem arquivo ou ilegível) e o fim do arquivo de
avisos da vigia do túnel SP (/publico/alertas, "chave usada em dois lugares";
"" = nenhum aviso). A DE só oferece a SP a um celular com relato de menos de
150 s em que a linha dele bate com o cadastro e sem aviso: chave trocada há
pouco (ou a busca daqui falhando) e o aviso da vigia daqui não passam pela SP.
Pasta de avisos que não existe ou não se lê (volume sem montar) = NÃO relata
(a DE deixa de oferecer a SP), em vez de dizer "nenhum aviso".

Log: uma linha JSON por evento no stdout, SEM ticket, token ou senha (o access
log do aiohttp fica desligado: o endereço e os cabeçalhos não vão para o log).
`GET /saude` responde 200 só na rede interna (o Caddy só repassa /tela/*).
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import contextlib
import ipaddress
import json
import logging
import os
import re
import socket
import sys
import tempfile
import time
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

import aiohttp
from aiohttp import WSMsgType, web

ID_MAX = 999
PORTA_VNC_BASE = 15900
LEITURA = 65536
# Nenhuma mensagem do noVNC chega perto disto (o "Colar texto" é a maior).
MENSAGEM_MAX = 1 << 20
# Respostas da DE: entrar/pulso/fim são pequenas; o authorized_keys tem ~200
# bytes por celular.
RESPOSTA_MAX = 64 * 1024
CHAVES_MAX = 1 << 20
ARQUIVO_CHAVES = "authorized_keys"
# Os avisos da vigia do túnel SP (a pasta "publico" dele, montada só leitura).
# O relato leva no máximo o fim do arquivo (o mesmo limite da DE: passou disso,
# lá dá 422 e o relato inteiro se perde).
ARQUIVO_ALERTAS = "alertas"
ALERTAS_MAX = 256 * 1024

FECHAMENTO: dict[str, tuple[int, str]] = {
    "botao": (4001, "Sessão encerrada"),
    "desativado": (4001, "Sessão encerrada"),
    "tempo_maximo": (4002, "Tempo máximo"),
    "ocioso": (4003, "Sem uso"),
    "substituida": (4004, "Aberta de novo em outra aba"),
    "sumiu": (4005, "Encerrada em outra tela"),
    "sem_tela": (4502, "A tela do celular não abriu"),
    "celular_caiu": (4503, "O celular caiu"),
    "erro": (4500, "Erro na ponte"),
    "grande": (4500, "Erro na ponte"),
}
# O que o /fim da DE aceita (outro motivo vira "erro" lá).
MOTIVOS_FIM = frozenset(FECHAMENTO) | {"fechou"}
# Paradas que a DE marca na sessão (Encerrar, celular desativado, a mesma pessoa
# abriu de novo). O "Encerrar" manda o stop ao celular: a tela cai ANTES do
# próximo pulso, e o motivo certo continua sendo o da DE.
PARADAS_DA_DE = frozenset({"botao", "desativado", "substituida"})

TICKET_RE = re.compile(r"[A-Za-z0-9_-]{32,64}")
SID_RE = re.compile(r"[A-Za-z0-9_-]{8,64}")
# O cumprimento do VNC (RFC 6143 §7.1.1): 12 bytes, "RFB xxx.yyy\n".
CUMPRIMENTO_MODELO = b"RFB 003.008\n"
CUMPRIMENTO_RE = re.compile(rb"RFB \d{3}\.\d{3}\n")
# A linha do authorized_keys da SP (só a porta da tela). O base64 de uma chave
# ed25519 tem sempre 68 caracteres e começa assim (tipo "ssh-ed25519" + 32 bytes).
LINHA_CHAVE_RE = re.compile(
    r'restrict,port-forwarding,permitlisten="0\.0\.0\.0:([0-9]{5})" '
    r"ssh-ed25519 (AAAAC3NzaC1lZDI1NTE5AAAAI[A-Za-z0-9+/]{43}) davinci-celular-([1-9][0-9]{0,2})"
)
_PREFIXO_ED25519 = b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20"
_HOST_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,252}")
_TOKEN_RE = re.compile(r"[\x21-\x7e]{32,}")


# ── Log ─────────────────────────────────────────────────────────────────────


def log(evento: str, **campos: object) -> None:
    """Uma linha JSON no stdout. Nunca passar ticket, token nem senha aqui."""
    linha: dict[str, object] = {
        "ts": datetime.now(UTC).isoformat(timespec="milliseconds"),
        "evento": evento,
    }
    linha.update({k: v for k, v in campos.items() if v is not None})
    print(json.dumps(linha, ensure_ascii=False, default=str), flush=True)


class _LogJson(logging.Formatter):
    """O que o aiohttp/asyncio avisam também sai em JSON (só a mensagem e o tipo
    do erro: o rastro da pilha fica de fora)."""

    def format(self, record: logging.LogRecord) -> str:
        linha = {
            "ts": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "evento": "aviso_interno",
            "nivel": record.levelname,
            "origem": record.name,
            "texto": record.getMessage()[:500],
        }
        if record.exc_info and record.exc_info[0] is not None:
            linha["erro"] = record.exc_info[0].__name__
        return json.dumps(linha, ensure_ascii=False)


# ── Configuração ────────────────────────────────────────────────────────────


class ConfigInvalidaError(ValueError):
    pass


def _url_base(valor: str, nome: str) -> str:
    """ "https://host[:porta]" (sem caminho, usuário nem consulta), em minúsculas."""
    bruto = (valor or "").strip().rstrip("/")
    partes = urlsplit(bruto)
    if (
        partes.scheme.lower() != "https"
        or not partes.netloc
        or "@" in partes.netloc
        or partes.path
        or partes.query
        or partes.fragment
    ):
        raise ConfigInvalidaError(f"{nome}: use https://host (sem caminho)")
    return f"https://{partes.netloc.lower()}"


@dataclass(frozen=True)
class Config:
    de_url: str
    sp_token: str
    origens: frozenset[str]
    tunel_host: str
    chaves_dir: Path = Path("/chaves")
    publico_dir: Path = Path("/publico")
    porta: int = 8080
    porta_base: int = PORTA_VNC_BASE
    # Tempos (segundos). Os testes encurtam.
    # conectar_s = abrir o TCP do túnel E receber o cumprimento do VNC.
    # conectar_s + entrar_s fica abaixo dos 8 s que o navegador espera a SP
    # (apps/web/lib/celulares.ts ESPERA_SP_MS): se a DE demorar, a SP desiste
    # ANTES e o navegador cai na Alemanha com o ticket provavelmente intacto.
    # 2 s: a sonda normal leva menos de 1 s (uma ida ao 4G); com 2 + 4 sobram
    # ~2 s para o DNS, o TCP e o TLS do navegador dentro dos 8 s.
    conectar_s: float = 2.0
    entrar_s: float = 4.0
    vigia_s: float = 0.5
    pulso_s: float = 2.0
    pulso_timeout_s: float = 5.0
    pulso_tolera_s: float = 30.0
    # A última conferida antes de fechar por "celular caiu" (o Encerrar vence).
    conferir_s: float = 3.0
    fim_tentativas: int = 3
    fim_timeout_s: float = 3.0
    fim_espera_s: float = 0.5
    chaves_s: float = 60.0
    limite_por_min: int = 30
    # Aberturas em andamento (TCP + entrar na DE) ao mesmo tempo; passou = 503
    # (o navegador cai para a DE).
    max_abrindo: int = 20
    # ...e do mesmo IP (429): uma rajada não passa toda antes de o castigo
    # contar os erros dela.
    max_abrindo_ip: int = 3
    # Castigo: erros seguidos do IP (4401 da DE ou sem_tela por EOF/lixo, ver
    # "Castigo" no começo) até castigá-lo, e quanto tempo ele fica de fora.
    castigo_apos: int = 5
    castigo_s: float = 600.0
    # Ping do WebSocket: o navegador que sumiu sem fechar (Wi-Fi caiu) solta a
    # sessão em ~heartbeat_s em vez de esperar o "sem uso".
    heartbeat_s: float | None = 20.0
    # Quanto o fechamento do WebSocket espera a resposta do navegador.
    fechar_s: float = 3.0
    # A DE confere o IP de origem (CELULARES_SP_IPS = o IPv4 do servidor SP).
    de_so_ipv4: bool = True

    def __repr__(self) -> str:  # o token nunca aparece num print/traceback
        return f"Config(de_url={self.de_url!r}, tunel_host={self.tunel_host!r}, sp_token=***)"

    @classmethod
    def do_ambiente(cls, env: Mapping[str, str] | None = None) -> Config:
        env = os.environ if env is None else env
        de_url = _url_base(env.get("DE_URL", ""), "DE_URL")
        token = env.get("SP_TOKEN", "")
        if not _TOKEN_RE.fullmatch(token):
            raise ConfigInvalidaError("SP_TOKEN vazio, com menos de 32 caracteres ou com espaço")
        origens = frozenset(
            _url_base(o, "ORIGENS") for o in env.get("ORIGENS", "").split(",") if o.strip()
        )
        if not origens:
            raise ConfigInvalidaError("ORIGENS vazio")
        tunel = env.get("TUNEL_HOST", "").strip()
        if not _HOST_RE.fullmatch(tunel):
            raise ConfigInvalidaError("TUNEL_HOST inválido")
        try:
            porta = int(env.get("PORTA", "8080"))
        except ValueError as e:
            raise ConfigInvalidaError("PORTA inválida") from e
        if not 1 <= porta <= 65535:
            raise ConfigInvalidaError("PORTA inválida")
        return cls(
            de_url=de_url,
            sp_token=token,
            origens=origens,
            tunel_host=tunel,
            chaves_dir=Path(env.get("CHAVES_DIR") or "/chaves"),
            publico_dir=Path(env.get("PUBLICO_DIR") or "/publico"),
            porta=porta,
        )


# ── Regras pequenas ─────────────────────────────────────────────────────────


def eh_uso(dados: bytes) -> bool:
    """Falso só quando a mensagem é inteira de pedidos de quadro (tipo 3, 10
    bytes): só olhar, sem mexer, conta como sem uso."""
    if not dados or len(dados) % 10:
        return True
    return any(dados[i] != 3 for i in range(0, len(dados), 10))


def origem_permitida(origem: str | None, origens: frozenset[str]) -> bool:
    if not origem:
        return False
    return origem.strip().rstrip("/").lower() in origens


def ip_do_navegador(request: web.Request) -> str | None:
    """O Caddy põe o IP do navegador no X-Forwarded-For (1º item); a ponte só é
    alcançada por ele."""
    fwd = request.headers.get("X-Forwarded-For")
    bruto = fwd.split(",")[0].strip() if fwd else request.remote
    try:
        return str(ipaddress.ip_address(bruto or ""))
    except ValueError:
        return None


def chave_do_ip(ip: str | None) -> str:
    """A conta do limite e do castigo: o IPv4 inteiro; o IPv6 pela rede /64 (quem
    tem um /64 troca de endereço à vontade). Sem IP = uma conta só ("?")."""
    try:
        end = ipaddress.ip_address(ip or "")
    except ValueError:
        return "?"
    if isinstance(end, ipaddress.IPv6Address):
        if end.ipv4_mapped is not None:
            return str(end.ipv4_mapped)
        return str(ipaddress.IPv6Network((end, 64), strict=False))
    return str(end)


def _cortar(texto: str, limite: int = 123) -> str:
    """O motivo do fechamento do WebSocket cabe em 123 bytes (UTF-8)."""
    b = texto.encode()
    return texto if len(b) <= limite else b[:limite].decode("utf-8", "ignore")


def _codigo_valido(codigo: object) -> bool:
    if not isinstance(codigo, int) or isinstance(codigo, bool):
        return False
    return codigo in (1000, 1001, 1002, 1003, 1007, 1008, 1009, 1010, 1011) or (
        3000 <= codigo <= 4999
    )


class Limite:
    """Aberturas por IP numa janela de `janela` s (memória deste processo)."""

    MAX_IPS = 10000

    def __init__(self, maximo: int, janela: float = 60.0) -> None:
        self.maximo = max(1, int(maximo))
        self.janela = janela
        self._vistos: dict[str, deque[float]] = {}

    def permitir(self, chave: str, agora: float | None = None) -> bool:
        agora = time.monotonic() if agora is None else agora
        fila = self._vistos.setdefault(chave, deque())
        while fila and agora - fila[0] >= self.janela:
            fila.popleft()
        if len(fila) >= self.maximo:
            return False
        fila.append(agora)
        if len(self._vistos) > self.MAX_IPS:
            for k in [k for k, f in self._vistos.items() if not f or agora - f[-1] >= self.janela]:
                del self._vistos[k]
        return True


class Castigo:
    """IP que erra `apos` vezes seguidas (ticket que não vale: o 4401 da DE ou
    o sem_tela por EOF/lixo, ver "Castigo" no começo) fica `duracao` s de fora
    (memória deste processo).

    "Seguidas": sem abertura boa no meio (`acertou` zera) e cada erro a menos de
    `duracao` do anterior (mais que isso, a conta recomeça). O fim do castigo
    conta como o último erro: errou de novo até `duracao` depois dele = castigo
    de novo no 1º erro."""

    MAX_IPS = 10000

    def __init__(self, apos: int, duracao: float) -> None:
        self.apos = max(1, int(apos))
        self.duracao = duracao
        # chave → [erros seguidos, último erro, castigado até]
        self._ips: dict[str, list[float]] = {}

    def castigado(self, chave: str, agora: float | None = None) -> bool:
        agora = time.monotonic() if agora is None else agora
        reg = self._ips.get(chave)
        return reg is not None and agora < reg[2]

    def errou(self, chave: str, agora: float | None = None) -> bool:
        """Conta um erro do IP; True = o castigo começou agora."""
        agora = time.monotonic() if agora is None else agora
        reg = self._ips.get(chave)
        if reg is None or agora - reg[1] >= self.duracao:
            reg = self._ips[chave] = [0, agora, 0.0]
        reg[0] += 1
        # Um erro que chega durante o castigo (pedido que já estava na sonda ou
        # na DE) não puxa para trás o fim dele.
        reg[1] = max(reg[1], agora)
        comecou = False
        if reg[0] >= self.apos and agora >= reg[2]:
            fim = agora + self.duracao
            reg[0], reg[1], reg[2] = self.apos - 1, fim, fim
            comecou = True
        if len(self._ips) > self.MAX_IPS:
            for k in [
                k for k, r in self._ips.items() if agora >= r[2] and agora - r[1] >= self.duracao
            ]:
                del self._ips[k]
        return comecou

    def acertou(self, chave: str) -> None:
        self._ips.pop(chave, None)


# ── authorized_keys do túnel SP ─────────────────────────────────────────────


class ChavesInvalidasError(ValueError):
    pass


def validar_chaves(texto: object) -> str:
    """O texto a gravar (terminado em quebra de linha) ou ChavesInvalidasError. Só
    linhas vazias, comentários (#…) e a linha exata de um celular (1 a 999), com
    a porta da TELA dele e uma chave ed25519 de verdade, um celular por linha."""
    if not isinstance(texto, str):
        raise ChavesInvalidasError("formato")
    if len(texto) > CHAVES_MAX:
        raise ChavesInvalidasError("grande")
    if any(not (0x20 <= ord(c) <= 0x7E) and c != "\n" for c in texto):
        raise ChavesInvalidasError("caractere")
    vistos: set[int] = set()
    for n, linha in enumerate(texto.split("\n"), 1):
        if not linha or linha.startswith("#"):
            continue
        m = LINHA_CHAVE_RE.fullmatch(linha)
        if not m:
            raise ChavesInvalidasError(f"linha {n} fora do formato")
        porta, b64, cid = int(m[1]), m[2], int(m[3])
        if not 1 <= cid <= ID_MAX or porta != PORTA_VNC_BASE + cid:
            raise ChavesInvalidasError(f"linha {n}: porta não é a da tela do celular")
        try:
            blob = base64.b64decode(b64, validate=True)
        except (binascii.Error, ValueError) as e:
            raise ChavesInvalidasError(f"linha {n}: base64") from e
        if len(blob) != len(_PREFIXO_ED25519) + 32 or not blob.startswith(_PREFIXO_ED25519):
            raise ChavesInvalidasError(f"linha {n}: não é ed25519")
        if cid in vistos:
            raise ChavesInvalidasError(f"linha {n}: celular repetido")
        vistos.add(cid)
    if texto and not texto.endswith("\n"):
        texto += "\n"
    return texto


def gravar_chaves(texto: str, pasta: Path) -> bool:
    """Grava `pasta/authorized_keys` de uma vez (temporário + rename, 0644) só se
    mudou. Devolve se gravou. O sshd do túnel lê a cada conexão."""
    destino = pasta / ARQUIVO_CHAVES
    try:
        if destino.read_text(encoding="ascii") == texto:
            return False
    except (OSError, UnicodeDecodeError):
        pass
    fd, tmp = tempfile.mkstemp(prefix=".authorized_keys.", dir=pasta)
    try:
        with os.fdopen(fd, "w", encoding="ascii") as f:
            f.write(texto)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o644)
        os.replace(tmp, destino)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
    with contextlib.suppress(OSError):
        dfd = os.open(pasta, os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    return True


def ler_chaves_do_disco(pasta: Path) -> str | None:
    """O authorized_keys que o sshd daqui usa agora, ou None (sem arquivo,
    ilegível, grande demais ou fora do ASCII): a DE trata None como "não bate"."""
    try:
        with open(pasta / ARQUIVO_CHAVES, "rb") as f:
            bruto = f.read(CHAVES_MAX + 1)
    except OSError:
        return None
    if len(bruto) > CHAVES_MAX:
        return None
    try:
        return bruto.decode("ascii")
    except UnicodeDecodeError:
        return None


def ler_alertas(pasta: Path) -> str:
    """O fim (no máximo ALERTAS_MAX) do arquivo de avisos da vigia do túnel SP;
    "" = sem arquivo (a vigia só o cria no 1º aviso). A pasta que não existe ou
    não se lê levanta OSError: sem ela não dá para dizer que não há aviso."""
    if not os.path.isdir(pasta):
        raise FileNotFoundError("pasta dos avisos")
    try:
        with open(pasta / ARQUIVO_ALERTAS, "rb") as f:
            f.seek(0, os.SEEK_END)
            inicio = max(0, f.tell() - ALERTAS_MAX)
            f.seek(inicio)
            bruto = f.read(ALERTAS_MAX)
    except FileNotFoundError:
        return ""
    # Um byte = um caractere (o que não é ASCII vira "?"): cabe no limite da DE.
    texto = bruto.decode("ascii", "replace").replace("�", "?")
    if inicio:
        # Cortado no meio: a 1ª linha pode estar pela metade (a hora cortada
        # viraria outra data válida). Fica de fora.
        texto = texto.partition("\n")[2]
    return texto


# ── Conversa com a DE ───────────────────────────────────────────────────────


class DEError(Exception):
    """A DE não respondeu como devia. `motivo`: tempo, rede, http_<status>,
    json, grande."""

    def __init__(self, motivo: str) -> None:
        super().__init__(motivo)
        self.motivo = motivo


async def _ler_corpo(r: aiohttp.ClientResponse, limite: int) -> bytes:
    partes: list[bytes] = []
    total = 0
    async for pedaco in r.content.iter_chunked(65536):
        total += len(pedaco)
        if total > limite:
            raise DEError("grande")
        partes.append(pedaco)
    return b"".join(partes)


class DE:
    def __init__(self, cfg: Config, http: aiohttp.ClientSession) -> None:
        self.cfg = cfg
        self.http = http

    async def _pedir(
        self, metodo: str, rota: str, corpo: dict | None, tempo: float, limite: int = RESPOSTA_MAX
    ) -> object:
        url = f"{self.cfg.de_url}/api/celulares-sp/{rota}"
        try:
            async with self.http.request(
                metodo,
                url,
                json=corpo,
                timeout=aiohttp.ClientTimeout(total=tempo),
                allow_redirects=False,
            ) as r:
                if r.status != 200:
                    raise DEError(f"http_{r.status}")
                bruto = await _ler_corpo(r, limite)
        except DEError:
            raise
        except TimeoutError as e:
            raise DEError("tempo") from e
        except (aiohttp.ClientError, OSError) as e:
            raise DEError("rede") from e
        try:
            return json.loads(bruto)
        except ValueError as e:
            raise DEError("json") from e

    async def chaves(self) -> object:
        dados = await self._pedir("GET", "chaves", None, 15.0, CHAVES_MAX + RESPOSTA_MAX)
        if not isinstance(dados, dict):
            raise DEError("json")
        return dados.get("authorized_keys")

    async def entrar(
        self, *, ticket: str, celular_id: int, ip: str | None, origem: str | None
    ) -> dict:
        dados = await self._pedir(
            "POST",
            "entrar",
            {"ticket": ticket, "celular_id": celular_id, "ip": ip, "origem": origem},
            self.cfg.entrar_s,
        )
        if not isinstance(dados, dict):
            raise DEError("json")
        return dados

    async def pulso(self, sid: str, celular_id: int, tempo: float) -> str | None:
        """O motivo para parar, ou None (segue)."""
        dados = await self._pedir("POST", "pulso", {"sid": sid, "celular_id": celular_id}, tempo)
        if not isinstance(dados, dict) or "parar" not in dados:
            raise DEError("json")
        parar = dados["parar"]
        if parar is None:
            return None
        return parar if isinstance(parar, str) and parar in FECHAMENTO else "erro"

    async def fim(self, sid: str, celular_id: int, motivo: str) -> None:
        await self._pedir(
            "POST",
            "fim",
            {"sid": sid, "celular_id": celular_id, "motivo": motivo},
            self.cfg.fim_timeout_s,
        )

    async def estado(self, authorized_keys: str | None, alertas: str) -> None:
        dados = await self._pedir(
            "POST", "estado", {"authorized_keys": authorized_keys, "alertas": alertas}, 15.0
        )
        if not isinstance(dados, dict) or dados.get("ok") is not True:
            raise DEError("json")


async def sincronizar_chaves(de: DE, pasta: Path) -> bool:
    """Busca o authorized_keys na DE, confere e grava se mudou. DEError /
    ChavesInvalidasError / OSError = o arquivo velho fica."""
    texto = validar_chaves(await de.chaves())
    mudou = await asyncio.to_thread(gravar_chaves, texto, pasta)
    if mudou:
        linhas = sum(1 for x in texto.split("\n") if x and not x.startswith("#"))
        log("chaves_gravadas", celulares=linhas)
    return mudou


async def relatar_estado(de: DE, cfg: Config) -> None:
    """Manda à DE o authorized_keys do disco e os avisos da vigia daqui (ver
    "Relato" no começo). OSError (pasta dos avisos) = nada é mandado; DEError =
    a DE não recebeu. Nos dois casos a DE para de oferecer a SP quando o último
    relato fica velho."""

    def ler() -> tuple[str | None, str]:
        return ler_chaves_do_disco(cfg.chaves_dir), ler_alertas(cfg.publico_dir)

    chaves, alertas = await asyncio.to_thread(ler)
    await de.estado(chaves, alertas)


async def avisar_fim(de: DE, cfg: Config, sid: str, celular_id: int, motivo: str) -> bool:
    motivo = motivo if motivo in MOTIVOS_FIM else "erro"
    erro = ""
    for tentativa in range(1, max(1, cfg.fim_tentativas) + 1):
        try:
            await de.fim(sid, celular_id, motivo)
            return True
        except DEError as e:
            erro = e.motivo
        if tentativa < cfg.fim_tentativas:
            await asyncio.sleep(cfg.fim_espera_s)
    log("fim_falhou", celular_id=celular_id, motivo=motivo, erro=erro)
    return False


# ── A sessão ────────────────────────────────────────────────────────────────

CFG = web.AppKey("cfg", Config)
DE_K = web.AppKey("de", DE)
LIMITE = web.AppKey("limite", Limite)
CASTIGO = web.AppKey("castigo", Castigo)
SESSOES = web.AppKey("sessoes", set)
TAREFAS = web.AppKey("tarefas", set)
ESTADO = web.AppKey("estado", dict)


def _em_fundo(app: web.Application, coro) -> asyncio.Task:
    """Tarefa guardada no app: termina mesmo se a conexão do navegador cair, e o
    desligamento espera por ela antes de fechar a conversa com a DE."""
    tarefa = asyncio.create_task(coro)
    app[TAREFAS].add(tarefa)
    tarefa.add_done_callback(app[TAREFAS].discard)
    return tarefa


def _sem_atraso(escritor: asyncio.StreamWriter) -> None:
    sock = escritor.get_extra_info("socket")
    if sock is not None:
        with contextlib.suppress(OSError):
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)


async def _fechar_tcp(escritor: asyncio.StreamWriter) -> None:
    escritor.close()
    with contextlib.suppress(Exception):
        await asyncio.wait_for(escritor.wait_closed(), 2)


async def _fechar_ws(ws: web.WebSocketResponse, codigo: int, texto: str) -> None:
    if ws.closed:
        return
    with contextlib.suppress(Exception):
        await ws.close(code=codigo, message=_cortar(texto).encode())


def _motivo_do_erro(exc: object) -> str:
    """Mensagem ERROR do aiohttp: grande demais (1009), quadro inválido ou o
    navegador sumiu (conexão perdida, sem resposta ao ping)."""
    if isinstance(exc, aiohttp.WebSocketError):
        return "grande" if exc.code == aiohttp.WSCloseCode.MESSAGE_TOO_BIG else "erro"
    return "fechou"


async def bomba(
    ws: web.WebSocketResponse,
    leitor: asyncio.StreamReader,
    escritor: asyncio.StreamWriter,
    *,
    cfg: Config,
    de: DE,
    sid: str,
    celular_id: int,
    max_s: float,
    ocioso_s: float,
    desligar: asyncio.Future,
    inicio: bytes = b"",
) -> str:
    """Roda a sessão até acabar e fecha o TCP e o WebSocket; devolve o motivo.

    `inicio`: o que a rota já leu do celular (o cumprimento do VNC) e vai ao
    navegador antes de tudo."""
    cid = celular_id
    t0 = time.monotonic()
    ultimo_uso = [t0]
    # O cumprimento lido pela rota já é o 1º byte do celular: cair daqui em
    # diante é "o celular caiu", não "a tela não abriu".
    recebeu = [bool(inicio)]

    async def do_navegador() -> str:
        while True:
            msg = await ws.receive()
            if msg.type == WSMsgType.BINARY:
                dados = msg.data
                if len(dados) > MENSAGEM_MAX:
                    return "grande"
                if eh_uso(dados):
                    ultimo_uso[0] = time.monotonic()
                try:
                    escritor.write(dados)
                    await escritor.drain()
                except OSError:
                    return "celular_caiu" if recebeu[0] else "sem_tela"
            elif msg.type == WSMsgType.ERROR:
                return _motivo_do_erro(msg.data)
            elif msg.type in (WSMsgType.CLOSE, WSMsgType.CLOSING, WSMsgType.CLOSED):
                return "fechou"
            # TEXT: o noVNC só manda binário.

    async def do_celular() -> str:
        if inicio:
            try:
                await ws.send_bytes(inicio)
            except ConnectionError:
                return "fechou"
        while True:
            try:
                dados = await leitor.read(LEITURA)
            except OSError:
                dados = b""
            if not dados:
                return "celular_caiu" if recebeu[0] else "sem_tela"
            recebeu[0] = True
            try:
                await ws.send_bytes(dados)
            except ConnectionError:
                return "fechou"

    async def vigia() -> str:
        while True:
            await asyncio.sleep(cfg.vigia_s)
            agora = time.monotonic()
            if agora - t0 >= max_s:
                return "tempo_maximo"
            if agora - ultimo_uso[0] >= ocioso_s:
                return "ocioso"

    async def pulso() -> str:
        ultimo_ok = time.monotonic()
        falhando = False
        while True:
            await asyncio.sleep(cfg.pulso_s)
            try:
                parar = await de.pulso(sid, cid, cfg.pulso_timeout_s)
            except DEError as e:
                if not falhando:
                    log("pulso_falhou", celular_id=cid, erro=e.motivo)
                    falhando = True
                if time.monotonic() - ultimo_ok >= cfg.pulso_tolera_s:
                    return "erro"
                continue
            if falhando:
                log("pulso_voltou", celular_id=cid)
                falhando = False
            ultimo_ok = time.monotonic()
            if parar:
                return parar

    tarefas: list[asyncio.Future] = [
        asyncio.create_task(do_navegador()),
        asyncio.create_task(do_celular()),
        asyncio.create_task(vigia()),
        asyncio.create_task(pulso()),
        desligar,
    ]
    motivo = "erro"
    try:
        feitas, _ = await asyncio.wait(tarefas, return_when=asyncio.FIRST_COMPLETED)
        primeira = next(t for t in tarefas if t in feitas)
        if primeira.cancelled():
            motivo = "erro"
        elif (exc := primeira.exception()) is not None:
            # O navegador sumir no meio de um envio também é "aba fechada".
            motivo = "fechou" if isinstance(exc, ConnectionError) else "erro"
            if motivo == "erro":
                log("ponte_erro", celular_id=cid, erro=type(exc).__name__)
        else:
            motivo = primeira.result()
    finally:
        for t in tarefas:
            t.cancel()
        await asyncio.gather(*tarefas, return_exceptions=True)
        await _fechar_tcp(escritor)
    if motivo in ("celular_caiu", "sem_tela"):
        # O "Encerrar" manda o stop: o celular cai antes do próximo pulso. Uma
        # última conferida na DE para mostrar o motivo certo ao navegador.
        with contextlib.suppress(DEError):
            parar = await de.pulso(sid, cid, cfg.conferir_s)
            if parar in PARADAS_DA_DE:
                motivo = parar
    if motivo != "fechou":
        await _fechar_ws(ws, *FECHAMENTO.get(motivo, FECHAMENTO["erro"]))
    return motivo


async def tela(request: web.Request) -> web.StreamResponse:
    app = request.app
    cfg = app[CFG]
    cid = int(request.match_info["id"])
    ip = ip_do_navegador(request)
    origem = request.headers.get("Origin")

    def recusa(status: int, motivo: str, **extra: object) -> web.Response:
        log("tela_recusada", celular_id=cid, ip=ip, motivo=motivo, status=status, **extra)
        return web.Response(status=status, headers={"Cache-Control": "no-store"})

    # 1. Celular e origem.
    if not 1 <= cid <= ID_MAX:
        return recusa(403, "id")
    if not origem_permitida(origem, cfg.origens):
        return recusa(403, "origem")
    # 2. O ticket só vale no subprotocolo; nada no endereço (iria para os logs).
    if request.query_string:
        return recusa(403, "endereco")
    protocolos = [
        p.strip() for p in request.headers.get("Sec-WebSocket-Protocol", "").split(",") if p.strip()
    ]
    tickets = [p[4:] for p in protocolos if p.startswith("tkt.")]
    if len(tickets) != 1 or not TICKET_RE.fullmatch(tickets[0]):
        return recusa(403, "ticket")
    ticket = tickets[0]
    escolhido = "binary" if "binary" in protocolos else f"tkt.{ticket}"
    ws = web.WebSocketResponse(
        protocols=(escolhido,),
        timeout=cfg.fechar_s,
        # O aiohttp recusa a partir do tamanho dado (>=); a ponte da DE, só acima
        # de MENSAGEM_MAX. +1 = a mesma regra: até 1 MiB passa.
        max_msg_size=MENSAGEM_MAX + 1,
        compress=False,
        heartbeat=cfg.heartbeat_s,
    )
    if not ws.can_prepare(request).ok:
        return recusa(400, "nao_e_websocket")
    # 3. Castigo, limite por IP e de aberturas ao mesmo tempo (cada uma segura
    # um TCP até o celular e uma chamada à DE).
    conta = chave_do_ip(ip)
    if app[CASTIGO].castigado(conta):
        return recusa(429, "castigo")
    if not app[LIMITE].permitir(conta):
        return recusa(429, "limite")
    estado = app[ESTADO]
    por_ip: dict[str, int] = estado["abrindo_ip"]
    if estado["abrindo"] >= cfg.max_abrindo:
        return recusa(503, "ocupada")
    if por_ip.get(conta, 0) >= cfg.max_abrindo_ip:
        return recusa(429, "ocupada_ip")
    estado["abrindo"] += 1
    por_ip[conta] = por_ip.get(conta, 0) + 1
    abrindo = True

    def abriu() -> None:
        nonlocal abrindo
        if abrindo:
            abrindo = False
            estado["abrindo"] -= 1
            if por_ip.get(conta, 0) <= 1:
                por_ip.pop(conta, None)
            else:
                por_ip[conta] -= 1

    def errou() -> None:
        # Conta para o castigo do IP (ver "Castigo" no começo).
        if app[CASTIGO].errou(conta):
            log("ip_castigado", ip=ip, conta=conta, minutos=round(cfg.castigo_s / 60, 1))

    # 4. O túnel SP deste celular E a tela dele: espera o cumprimento do VNC
    # ("RFB 003.008\n") ANTES de gastar o ticket. Só conectar não basta: o sshd
    # aceita a porta mesmo com a sessão do celular morta (o celular reiniciou e
    # o ClientAlive ainda não derrubou, até ~60 s) ou sem a tela ligada; aí o
    # ticket iria embora e o navegador ficaria sem tela, sem cair para a DE.
    # Sem túnel ou sem cumprimento a tempo = 503: o navegador cai para a DE
    # com o ticket intacto. O cumprimento lido vai ao navegador primeiro (bomba).
    escritor: asyncio.StreamWriter | None = None
    try:
        async with asyncio.timeout(cfg.conectar_s):
            leitor, escritor = await asyncio.open_connection(cfg.tunel_host, cfg.porta_base + cid)
            inicio = await leitor.readexactly(len(CUMPRIMENTO_MODELO))
        if not CUMPRIMENTO_RE.fullmatch(inicio):
            raise ValueError("cumprimento")
    except (OSError, TimeoutError, EOFError, ValueError) as e:
        if escritor is not None:
            escritor.close()
        abriu()
        if escritor is None:
            return recusa(503, "sem_tunel")
        # A porta fechou sem cumprimentar (EOF: fora de sessão o celular não
        # escuta a 5900 e o sshd aceita e fecha) ou cumprimentou com outra
        # coisa: é o que um ticket inventado contra um celular parado colhe, e
        # sem isto nunca chegaria ao 4401. Conta como ele. O tempo esgotado
        # (sessão SSH morta logo depois de o celular reiniciar) e o erro de
        # rede (RST) não contam: são do celular, não de quem pede.
        if isinstance(e, (asyncio.IncompleteReadError, ValueError)):
            errou()
        return recusa(503, "sem_tela", erro=type(e).__name__)
    except BaseException:
        if escritor is not None:
            escritor.close()
        abriu()
        raise
    _sem_atraso(escritor)
    # Daqui em diante o TCP é desta rota até a sessão assumir (cancelada antes
    # disso, fecha).
    entregue = False
    try:
        # O navegador foi embora durante a sonda? Na produção (web.run_app,
        # handler_cancellation=False) o aiohttp NÃO cancela a rota quando a
        # conexão cai: sem esta conferida o ticket seria gasto na DE para
        # ninguém. Fecha o TCP e solta a vaga (finally) sem chamar a DE.
        transporte = request.transport
        if transporte is None or transporte.is_closing():
            # Conta no castigo: a sonda já abriu o TCP (e o cliente VNC) no
            # celular; sem isto, quem fecha logo depois do pedido sondaria um
            # celular de tela ligada sem nunca ser castigado (só o limite por
            # minuto seguraria). Para quem é de verdade não pesa: sair nos
            # ~0,3 s da sonda é raro e um erro sozinho não castiga.
            errou()
            return recusa(499, "navegador_saiu")
        # 5. A DE decide (gasta o ticket).
        de = app[DE_K]
        try:
            resp = await de.entrar(ticket=ticket, celular_id=cid, ip=ip, origem=origem)
        except DEError as e:
            await _fechar_tcp(escritor)
            return recusa(502, "de_fora", erro=e.motivo)

        if resp.get("ok") is not True:
            await _fechar_tcp(escritor)
            codigo, texto = resp.get("ws_code"), resp.get("texto")
            if not _codigo_valido(codigo) or not isinstance(texto, str):
                codigo, texto = FECHAMENTO["erro"]
            log("tela_nao_abriu", celular_id=cid, ip=ip, codigo=codigo)
            # 4401 = o ticket não identifica ninguém (inventado, gasto, de outro
            # celular): conta para o castigo do IP.
            if codigo == 4401:
                errou()
            with contextlib.suppress(Exception):
                await ws.prepare(request)
                await _fechar_ws(ws, codigo, texto)
            return ws

        app[CASTIGO].acertou(conta)
        sid = resp.get("sid")
        max_s, ocioso_s = resp.get("max_s"), resp.get("ocioso_s")
        if not isinstance(sid, str) or not SID_RE.fullmatch(sid):
            sid = None
        tempos_ok = all(
            isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0
            for v in (max_s, ocioso_s)
        )
        if sid is None or not tempos_ok:
            # A DE disse que sim, mas a resposta veio torta: não dá para tocar a sessão.
            await _fechar_tcp(escritor)
            log("tela_resposta_torta", celular_id=cid, ip=ip)
            with contextlib.suppress(Exception):
                await ws.prepare(request)
                await _fechar_ws(ws, *FECHAMENTO["erro"])
            if sid is not None:
                await asyncio.shield(_em_fundo(app, avisar_fim(de, cfg, sid, cid, "erro")))
            return ws

        # 6. Aceita.
        try:
            await ws.prepare(request)
        except Exception:  # noqa: BLE001 - o navegador sumiu durante o entrar
            await _fechar_tcp(escritor)
            await asyncio.shield(_em_fundo(app, avisar_fim(de, cfg, sid, cid, "fechou")))
            return ws
        log("tela_aberta", celular_id=cid, ip=ip)
        sessao = _em_fundo(
            app,
            _tocar(
                app,
                ws,
                leitor,
                escritor,
                sid=sid,
                celular_id=cid,
                ip=ip,
                max_s=float(max_s),
                ocioso_s=float(ocioso_s),
                inicio=inicio,
            ),
        )
        entregue = True
        abriu()
        await asyncio.shield(sessao)
        return ws
    finally:
        abriu()
        if not entregue:
            escritor.close()


async def _tocar(
    app: web.Application,
    ws: web.WebSocketResponse,
    leitor: asyncio.StreamReader,
    escritor: asyncio.StreamWriter,
    *,
    sid: str,
    celular_id: int,
    ip: str | None,
    max_s: float,
    ocioso_s: float,
    inicio: bytes = b"",
) -> None:
    """A sessão aceita, numa tarefa própria: se o aiohttp cancelar a tarefa da
    rota (conexão do navegador perdida), a sessão termina do mesmo jeito, com o
    motivo certo, e o fim vai para a DE."""
    cfg, de = app[CFG], app[DE_K]
    desligar: asyncio.Future = asyncio.get_running_loop().create_future()
    app[SESSOES].add(desligar)
    t0 = time.monotonic()
    motivo = "erro"
    try:
        motivo = await bomba(
            ws,
            leitor,
            escritor,
            cfg=cfg,
            de=de,
            sid=sid,
            celular_id=celular_id,
            max_s=max_s,
            ocioso_s=ocioso_s,
            desligar=desligar,
            inicio=inicio,
        )
    finally:
        app[SESSOES].discard(desligar)
        log(
            "tela_fechou",
            celular_id=celular_id,
            ip=ip,
            motivo=motivo,
            duracao_s=round(time.monotonic() - t0, 1),
        )
        await avisar_fim(de, cfg, sid, celular_id, motivo)


async def saude(request: web.Request) -> web.Response:
    # Só de dentro (healthcheck do contêiner). O que passa pelo Caddy leva
    # X-Forwarded-For (e o Caddy nem repassa este caminho).
    if "X-Forwarded-For" in request.headers:
        raise web.HTTPNotFound()
    estado = request.app[ESTADO]
    return web.json_response(
        {
            "ok": True,
            "sessoes": len(request.app[SESSOES]),
            "chaves": estado["chaves"],
            "relato": estado["relato"],
        },
        headers={"Cache-Control": "no-store"},
    )


# ── O app ───────────────────────────────────────────────────────────────────


async def _laco_chaves(app: web.Application) -> None:
    cfg, de, estado = app[CFG], app[DE_K], app[ESTADO]
    while True:
        try:
            await sincronizar_chaves(de, cfg.chaves_dir)
            estado["chaves"] = "ok"
        except DEError as e:
            estado["chaves"] = "falhou"
            log("chaves_falhou", erro=e.motivo)
        except ChavesInvalidasError as e:
            estado["chaves"] = "recusado"
            log("chaves_recusadas", motivo=str(e))
        except Exception as e:  # noqa: BLE001 - disco cheio, pasta sem permissão…
            estado["chaves"] = "nao_gravou"
            log("chaves_nao_gravou", erro=type(e).__name__)
        # Sempre, mesmo com a busca ou a gravação falhando: a DE confere o que
        # ESTÁ no disco (o arquivo velho que ficou não pode valer sem ela saber).
        try:
            await relatar_estado(de, cfg)
            if estado["relato"] != "ok":
                log("relato_enviado")
            estado["relato"] = "ok"
        except DEError as e:
            estado["relato"] = "falhou"
            log("relato_falhou", erro=e.motivo)
        except Exception as e:  # noqa: BLE001 - pasta dos avisos sem montar/sem leitura
            estado["relato"] = "sem_avisos"
            log("relato_sem_avisos", erro=type(e).__name__)
        await asyncio.sleep(cfg.chaves_s)


async def _ciclo(app: web.Application):
    cfg = app[CFG]
    conector = aiohttp.TCPConnector(
        family=socket.AF_INET if cfg.de_so_ipv4 else 0,
        limit_per_host=20,
        ttl_dns_cache=60,
    )
    http = aiohttp.ClientSession(
        connector=conector,
        headers={"Authorization": f"Bearer {cfg.sp_token}", "User-Agent": "davinci-ponte-sp"},
        timeout=aiohttp.ClientTimeout(total=15),
        trust_env=False,
    )
    app[DE_K] = DE(cfg, http)
    laco = asyncio.create_task(_laco_chaves(app))
    try:
        yield
    finally:
        laco.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await laco
        # Os avisos de fim que ainda estão saindo (ver tela()).
        if app[TAREFAS]:
            await asyncio.wait(list(app[TAREFAS]), timeout=12)
        await http.close()


async def _ao_desligar(app: web.Application) -> None:
    # Desligando (docker stop, atualização): fecha as sessões abertas com "erro"
    # e avisa a DE de cada uma.
    for desligar in list(app[SESSOES]):
        if not desligar.done():
            desligar.set_result("erro")


def criar_app(cfg: Config) -> web.Application:
    # Nenhuma rota recebe corpo.
    app = web.Application(client_max_size=1024)
    app[CFG] = cfg
    app[LIMITE] = Limite(cfg.limite_por_min)
    app[CASTIGO] = Castigo(cfg.castigo_apos, cfg.castigo_s)
    app[SESSOES] = set()
    app[TAREFAS] = set()
    app[ESTADO] = {"chaves": "nunca", "relato": "nunca", "abrindo": 0, "abrindo_ip": {}}
    app.router.add_get(r"/tela/{id:[0-9]{1,6}}", tela)
    app.router.add_get("/saude", saude)
    app.cleanup_ctx.append(_ciclo)
    app.on_shutdown.append(_ao_desligar)
    return app


def main() -> None:
    manipulador = logging.StreamHandler(sys.stdout)
    manipulador.setFormatter(_LogJson())
    logging.basicConfig(level=logging.WARNING, handlers=[manipulador], force=True)
    try:
        cfg = Config.do_ambiente()
    except ConfigInvalidaError as e:
        log("config_invalida", motivo=str(e))
        sys.exit(2)
    log(
        "ponte_sp_subiu",
        porta=cfg.porta,
        de=urlsplit(cfg.de_url).hostname,
        origens=sorted(cfg.origens),
        tunel=cfg.tunel_host,
    )
    web.run_app(
        criar_app(cfg),
        host="0.0.0.0",  # noqa: S104 - dentro do contêiner; só o Caddy alcança (rede web_net)
        port=cfg.porta,
        access_log=None,
        print=None,
        shutdown_timeout=10,
    )


if __name__ == "__main__":
    main()
