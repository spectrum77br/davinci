#!/usr/bin/env python3
"""Ajudante do preparo dos celulares de prontidão (roda no Mac, só biblioteca padrão).

Chamado pelo preparar_celular.sh e pelo baixar_apks.sh, sempre com `python3 -I`.
Compatível com o python3 do macOS (3.9).

Subcomandos:
  cert APK...                         mostra o sha256 do certificado de assinatura (v2/v3)
  conferir-apk --apk F --sha256 H --cert C
                                      confere o sha256 do arquivo E o certificado
  aleatorio --tipo senha|hex --tam N  gera um valor aleatório (secrets)
  defaults --pasta P --saida F        escreve o defaults.json do droidVNC-NG
  servir --pasta P --tempo S --arquivo-porta F
                                      entrega os segredos UMA vez ao Termux pelo cabo
                                      (adb reverse); token na variável DV_TOKEN
  linha --porta P --comando C [--tempo S]
                                      fala com o controle do celular (adb forward)
  banner --porta P [--tempo S]        lê o cumprimento "RFB 003.008" da tela
  escuta --porta N                    lê a saída de `ss -ltn`/`netstat -ltn` (stdin) e diz
                                      se a porta escuta só dentro do celular
"""

import argparse
import base64
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import socket
import string
import struct
import sys
import time

# ---------------------------------------------------------------- APK

_IDS_ESQUEMA = {0x7109871A: "v2", 0xF05368C0: "v3", 0x1B93AD61: "v3.1"}
_MAX_BLOCO = 64 * 1024 * 1024


class ApkInvalido(Exception):
    pass


def _u32(buf, pos):
    if pos + 4 > len(buf):
        raise ApkInvalido("bloco de assinatura cortado")
    return struct.unpack("<I", buf[pos:pos + 4])[0]


def _u64(buf, pos):
    if pos + 8 > len(buf):
        raise ApkInvalido("bloco de assinatura cortado")
    return struct.unpack("<Q", buf[pos:pos + 8])[0]


def _prefixado(buf, pos):
    """Lê um trecho com tamanho uint32 na frente. Devolve (conteúdo, próxima posição)."""
    n = _u32(buf, pos)
    ini = pos + 4
    fim = ini + n
    if fim > len(buf):
        raise ApkInvalido("trecho maior que o bloco")
    return buf[ini:fim], fim


def _certificados_do_esquema(valor):
    """valor = sequência de signatários. Devolve o sha256 do 1º certificado de cada um."""
    signatarios, _ = _prefixado(valor, 0)
    pos = 0
    saida = []
    while pos < len(signatarios):
        signatario, pos = _prefixado(signatarios, pos)
        dados_assinados, _ = _prefixado(signatario, 0)
        _digests, p = _prefixado(dados_assinados, 0)
        certs, _ = _prefixado(dados_assinados, p)
        primeiro, _ = _prefixado(certs, 0)
        if not primeiro:
            raise ApkInvalido("signatário sem certificado")
        saida.append(hashlib.sha256(primeiro).hexdigest())
    return saida


def certificados(caminho):
    """{esquema: [sha256 do certificado de cada signatário]} lendo só o fim do arquivo."""
    with open(caminho, "rb") as f:
        f.seek(0, os.SEEK_END)
        tamanho = f.tell()
        ler = min(tamanho, 65535 + 22)
        f.seek(tamanho - ler)
        cauda = f.read(ler)
        i = cauda.rfind(b"PK\x05\x06")
        if i < 0 or i + 22 > len(cauda):
            raise ApkInvalido("não é um arquivo zip/APK")
        cd_off = struct.unpack("<I", cauda[i + 16:i + 20])[0]
        if cd_off < 32 or cd_off > tamanho:
            raise ApkInvalido("diretório central fora do arquivo")
        f.seek(cd_off - 24)
        rodape = f.read(24)
        if rodape[8:] != b"APK Sig Block 42":
            return {}  # só assinatura v1 (JAR): não aceitamos
        tam_bloco = struct.unpack("<Q", rodape[:8])[0]
        inicio = cd_off - tam_bloco - 8
        if tam_bloco > _MAX_BLOCO or inicio < 0:
            raise ApkInvalido("bloco de assinatura com tamanho estranho")
        f.seek(inicio)
        bloco = f.read(tam_bloco + 8)
    if _u64(bloco, 0) != tam_bloco:
        raise ApkInvalido("tamanhos do bloco de assinatura não batem")
    pos = 8
    fim = len(bloco) - 24
    saida = {}
    while pos < fim:
        n = _u64(bloco, pos)
        if n < 4 or pos + 8 + n > fim:
            raise ApkInvalido("par do bloco de assinatura inválido")
        ident = _u32(bloco, pos + 8)
        valor = bloco[pos + 12:pos + 8 + n]
        pos += 8 + n
        if ident in _IDS_ESQUEMA:
            saida[_IDS_ESQUEMA[ident]] = _certificados_do_esquema(valor)
    return saida


def sha256_arquivo(caminho):
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for pedaco in iter(lambda: f.read(1024 * 1024), b""):
            h.update(pedaco)
    return h.hexdigest()


def conferir_apk(caminho, sha_esperado, cert_esperado):
    """Devolve None se está tudo certo, senão o motivo (texto curto)."""
    sha_esperado = sha_esperado.strip().lower()
    cert_esperado = cert_esperado.strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", sha_esperado) or not re.fullmatch(r"[0-9a-f]{64}", cert_esperado):
        return "manifesto com hash mal escrito"
    if not os.path.isfile(caminho):
        return "arquivo não encontrado"
    sha = sha256_arquivo(caminho)
    if not hmac.compare_digest(sha, sha_esperado):
        return "sha256 do arquivo não bate (%s)" % sha
    try:
        certs = certificados(caminho)
    except (ApkInvalido, OSError) as e:
        return "não deu para ler a assinatura: %s" % e
    if not certs:
        return "APK sem assinatura v2/v3"
    for esquema, lista in certs.items():
        if len(lista) != 1:
            return "esquema %s com %d signatários (esperado 1)" % (esquema, len(lista))
        if not hmac.compare_digest(lista[0], cert_esperado):
            return "certificado %s não bate (%s)" % (esquema, lista[0])
    return None


# ---------------------------------------------------------------- segredos

ALFABETO_SENHA = string.ascii_letters + string.digits
RE_SENHA = re.compile(r"[A-Za-z0-9]{8}")
RE_CHAVE_ACESSO = re.compile(r"[0-9a-f]{32}")
RE_PUB = re.compile(r"ssh-ed25519 AAAAC3NzaC1lZDI1NTE5[0-9A-Za-z+/]+={0,2}( [A-Za-z0-9._@-]{1,64})?")


def aleatorio(tipo, tam):
    if tipo == "senha":
        return "".join(secrets.choice(ALFABETO_SENHA) for _ in range(tam))
    if tipo == "hex":
        return secrets.token_hex((tam + 1) // 2)[:tam]
    raise ValueError(tipo)


def _ler_texto(caminho):
    with open(caminho, "r", encoding="ascii") as f:
        return f.read().strip()


def ler_segredos(pasta):
    senha = _ler_texto(os.path.join(pasta, "senha_vnc"))
    chave = _ler_texto(os.path.join(pasta, "chave_acesso"))
    pub = _ler_texto(os.path.join(pasta, "id_ed25519.pub"))
    with open(os.path.join(pasta, "id_ed25519"), "rb") as f:
        priv = f.read()
    if not RE_SENHA.fullmatch(senha):
        raise ValueError("senha_vnc inválida")
    if not RE_CHAVE_ACESSO.fullmatch(chave):
        raise ValueError("chave_acesso inválida")
    if not RE_PUB.fullmatch(pub):
        raise ValueError("id_ed25519.pub inválida")
    if b"BEGIN OPENSSH PRIVATE KEY" not in priv or len(priv) > 8192:
        raise ValueError("id_ed25519 inválida")
    return senha, chave, pub, priv


def defaults_json(senha, chave):
    # Só chaves que o droidVNC-NG 2.22.3 conhece (Defaults.kt). Uma chave desconhecida ou
    # de tipo errado faz o app IGNORAR o arquivo inteiro e voltar aos padrões perigosos
    # (todas as interfaces, sem senha, liga sozinho no boot).
    dados = {
        "interfaceName": "lo",
        "port": 5900,
        "password": senha,
        "accessKey": chave,
        "startOnBoot": False,
        "fileTransfer": False,
        "viewOnly": False,
        "showPointers": False,
    }
    return json.dumps(dados, indent=2) + "\n"


# Chaves aceitas pelo Defaults.kt da v2.22.3 (para o teste).
CHAVES_DEFAULTS_ACEITAS = {
    "interfaceName", "port", "portReverse", "portRepeater", "scaling", "viewOnly",
    "showPointers", "fileTransfer", "password", "accessKey", "startOnBoot",
    "startOnBootDelay", "chordRecents", "chordHome", "chordBack", "chordPower",
    "chordVolumeUp", "chordVolumeDown", "chordRotate",
}


def montar_pacote(pasta):
    senha, chave, pub, priv = ler_segredos(pasta)
    linhas = [
        "DV1",
        "chave_acesso=" + chave,
        "senha_vnc=" + senha,
        "chave_publica=" + pub,
        "chave_privada_b64=" + base64.b64encode(priv).decode("ascii"),
        "FIM",
    ]
    return ("\n".join(linhas) + "\n").encode("ascii")


def servir(pasta, tempo, arquivo_porta):
    """Entrega os segredos uma única vez a quem mandar 'DV1 <token>' (o Termux, pelo cabo)."""
    token = os.environ.get("DV_TOKEN", "")
    if not re.fullmatch(r"[0-9a-f]{32}", token):
        print("DV_TOKEN ausente ou inválido", file=sys.stderr)
        return 2
    pacote = montar_pacote(pasta)
    esperado = ("DV1 " + token).encode("ascii")
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    s.listen(1)
    tmp = arquivo_porta + ".tmp"
    with open(tmp, "w") as f:
        f.write(str(s.getsockname()[1]))
    os.replace(tmp, arquivo_porta)
    prazo = time.monotonic() + tempo
    erros = 0
    while erros < 5:
        resta = prazo - time.monotonic()
        if resta <= 0:
            print("ninguém buscou os segredos a tempo", file=sys.stderr)
            return 1
        s.settimeout(resta)
        try:
            conn, _ = s.accept()
        except socket.timeout:
            continue
        with conn:
            conn.settimeout(15)
            try:
                recebido = b""
                while b"\n" not in recebido and len(recebido) < 128:
                    pedaco = conn.recv(128)
                    if not pedaco:
                        break
                    recebido += pedaco
            except OSError:
                erros += 1
                continue
            linha = recebido.split(b"\n", 1)[0].rstrip(b"\r")
            if not hmac.compare_digest(linha, esperado):
                erros += 1
                continue
            conn.sendall(pacote)
            s.close()
            return 0
    print("tentativas erradas demais", file=sys.stderr)
    return 1


# ---------------------------------------------------------------- conversa com o celular

def linha(porta, comando, tempo):
    with socket.create_connection(("127.0.0.1", porta), timeout=tempo) as c:
        c.settimeout(tempo)
        c.sendall((comando + "\n").encode("ascii"))
        recebido = b""
        while b"\n" not in recebido and len(recebido) < 256:
            pedaco = c.recv(256)
            if not pedaco:
                break
            recebido += pedaco
    resposta = recebido.split(b"\n", 1)[0].decode("ascii", "replace").strip()
    print(resposta)
    return 0 if resposta else 1


def banner(porta, tempo):
    with socket.create_connection(("127.0.0.1", porta), timeout=tempo) as c:
        c.settimeout(tempo)
        recebido = b""
        while len(recebido) < 12:
            pedaco = c.recv(12 - len(recebido))
            if not pedaco:
                break
            recebido += pedaco
    texto = recebido.decode("ascii", "replace").strip()
    print(texto)
    return 0 if re.fullmatch(r"RFB \d{3}\.\d{3}", texto) else 1


def _endereco_loopback(texto):
    t = texto.strip("[]")
    t = t.split("%", 1)[0]
    if t in ("*", ""):
        return False
    try:
        ip = ipaddress.ip_address(t)
    except ValueError:
        return False
    if ip.is_loopback:
        return True
    mapeado = getattr(ip, "ipv4_mapped", None)
    return bool(mapeado and mapeado.is_loopback)


def escuta(texto, porta):
    """'nada' | 'loopback' | 'exposto <ender>' | 'desconhecido' a partir de ss/netstat."""
    if "SEM_FERRAMENTA" in texto and "LISTEN" not in texto:
        return "desconhecido"
    achou = False
    for ln in texto.splitlines():
        if "LISTEN" not in ln:
            continue
        for tok in ln.split():
            m = re.fullmatch(r"(.+):(\d+)", tok)
            if not m:
                continue
            # o 1º "ender:porta" da linha é o endereço local
            if int(m.group(2)) == porta:
                achou = True
                if not _endereco_loopback(m.group(1)):
                    return "exposto " + m.group(1)
            break
    return "loopback" if achou else "nada"


# ---------------------------------------------------------------- main

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("cert")
    s.add_argument("apks", nargs="+")

    s = sub.add_parser("conferir-apk")
    s.add_argument("--apk", required=True)
    s.add_argument("--sha256", required=True)
    s.add_argument("--cert", required=True)

    s = sub.add_parser("aleatorio")
    s.add_argument("--tipo", choices=["senha", "hex"], required=True)
    s.add_argument("--tam", type=int, required=True)

    s = sub.add_parser("defaults")
    s.add_argument("--pasta", required=True)
    s.add_argument("--saida", required=True)

    s = sub.add_parser("servir")
    s.add_argument("--pasta", required=True)
    s.add_argument("--tempo", type=int, default=1200)
    s.add_argument("--arquivo-porta", required=True)

    s = sub.add_parser("linha")
    s.add_argument("--porta", type=int, required=True)
    s.add_argument("--comando", choices=["start", "stop", "status"], required=True)
    s.add_argument("--tempo", type=float, default=10)

    s = sub.add_parser("banner")
    s.add_argument("--porta", type=int, required=True)
    s.add_argument("--tempo", type=float, default=5)

    s = sub.add_parser("escuta")
    s.add_argument("--porta", type=int, required=True)

    a = p.parse_args(argv)

    if a.cmd == "cert":
        rc = 0
        for apk in a.apks:
            try:
                certs = certificados(apk)
                partes = ["%s=%s" % (k, ",".join(v)) for k, v in sorted(certs.items())] or ["sem-v2-v3"]
                print(os.path.basename(apk), " ".join(partes))
            except (ApkInvalido, OSError) as e:
                print(os.path.basename(apk), "ERRO", e)
                rc = 2
        return rc
    if a.cmd == "conferir-apk":
        motivo = conferir_apk(a.apk, a.sha256, a.cert)
        print("ok" if motivo is None else motivo)
        return 0 if motivo is None else 1
    if a.cmd == "aleatorio":
        if not 6 <= a.tam <= 64:
            print("tamanho fora de 6..64", file=sys.stderr)
            return 2
        print(aleatorio(a.tipo, a.tam))
        return 0
    if a.cmd == "defaults":
        senha, chave, _pub, _priv = ler_segredos(a.pasta)
        tmp = a.saida + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(defaults_json(senha, chave))
        os.replace(tmp, a.saida)
        return 0
    if a.cmd == "servir":
        return servir(a.pasta, a.tempo, a.arquivo_porta)
    try:
        if a.cmd == "linha":
            return linha(a.porta, a.comando, a.tempo)
        if a.cmd == "banner":
            return banner(a.porta, a.tempo)
    except OSError as e:
        print("sem resposta (%s)" % e.__class__.__name__)
        return 1
    if a.cmd == "escuta":
        r = escuta(sys.stdin.read(), a.porta)
        print(r)
        if r.startswith("exposto"):
            return 3
        return 4 if r == "desconhecido" else 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
