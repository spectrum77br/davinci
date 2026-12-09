#!/usr/bin/env python3
"""Perfil novo do AdsPower vira servidor no DaVinci sozinho.

Dono (09/12/2026): "criamos as contas no AdsPower, porém na hora de adicionar no servidor não
aparece" — e "tem que deixar automático também, para quando cair aparecer lá".

A lista "selecione um servidor disponível" (Empresas › nova conta) sai de Cadastros › Contas
servidor. A API do AdsPower só responde neste Mac, então este serviço lê aqui a lista de perfis e
manda ao DaVinci (POST /api/agent/adspower/servidores-novos), que cadastra o perfil NOVO de loja.
Quem decide o que entra é o DaVinci: perfil criado a partir de 09/12/2026, fora dos grupos
Contabilidade e Administrativo, que ainda não tem cadastro e que o robô nunca viu (servidor
apagado por uma pessoa não volta).

O que sai deste Mac: número, user_id (k1...), nome, grupo e data de criação de cada perfil.
NUNCA o proxy (nem IP, nem usuário, nem senha). Nada é mudado no AdsPower: só leitura.

Uso:
  adspower_servidores_sync.py               uma passada
  adspower_servidores_sync.py --loop        fica rodando: uma passada a cada 2 minutos
  adspower_servidores_sync.py --simular     mostra o que entraria, sem gravar nada
"""

from __future__ import annotations

import argparse
import http.client
import json
import logging
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

DAVINCI = os.environ.get("DAVINCI_URL", "https://app.hadken.com").rstrip("/")
ADSPOWER = os.environ.get("ADSPOWER_URL", "http://127.0.0.1:50325").rstrip("/")
TOKEN_FILE = Path(
    os.environ.get(
        "ADSPOWER_AGENT_TOKEN_FILE", str(Path.home() / ".davinci" / "adspower_agent_token")
    )
)
ROTA = "/api/agent/adspower/servidores-novos"
# A API local do AdsPower recusa rajadas, e outros robôs deste Mac usam a mesma API: uma chamada
# por vez, com folga, e novas tentativas se recusar.
PAUSA_ADSPOWER = 1.1
TENTATIVAS_ADSPOWER = 4
POR_PAGINA = 100
MAX_PAGINAS = 30  # 3.000 perfis: hoje são ~160
INTERVALO = 120

# As mesmas regras da rota do DaVinci (um perfil fora delas recusaria a lista inteira).
_USER_ID = re.compile(r"^[a-z0-9]{4,40}$")
_NUMERO = re.compile(r"^[0-9]{1,9}$")

log = logging.getLogger("adspower_servidores")


class Falha(Exception):
    """Erro já explicado em português para o log."""


class _SemRedirecionar(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D102
        raise urllib.error.HTTPError(req.full_url, code, "redirecionamento recusado", headers, fp)


# Sem proxy do sistema (ProxyHandler vazio) e sem seguir redirecionamento.
_ABRIR = urllib.request.build_opener(urllib.request.ProxyHandler({}), _SemRedirecionar())


# --- DaVinci -----------------------------------------------------------------


def _token() -> str:
    try:
        t = TOKEN_FILE.read_text().strip()
    except FileNotFoundError:
        raise Falha(f"arquivo de token não encontrado em {TOKEN_FILE}") from None
    if not t:
        raise Falha("arquivo de token vazio")
    return t


def davinci(corpo: dict) -> dict:
    req = urllib.request.Request(
        DAVINCI + ROTA,
        method="POST",
        data=json.dumps(corpo).encode(),
        headers={"X-Agent-Token": _token(), "Content-Type": "application/json"},
    )
    with _ABRIR.open(req, timeout=60) as r:
        return json.loads(r.read() or b"null") or {}


# --- AdsPower (só leitura) ---------------------------------------------------


def adspower(caminho: str) -> dict | None:
    espera = 2.0
    for tentativa in range(1, TENTATIVAS_ADSPOWER + 1):
        time.sleep(PAUSA_ADSPOWER)
        req = urllib.request.Request(ADSPOWER + caminho, method="GET")
        try:
            with _ABRIR.open(req, timeout=30) as r:
                d = json.loads(r.read())
        # OSError cobre URLError, ConnectionError e o socket.timeout da LEITURA, que no Python 3.9
        # do macOS não é TimeoutError (o urllib só converte o erro da conexão).
        except (OSError, http.client.HTTPException, ValueError):
            if tentativa == TENTATIVAS_ADSPOWER:
                raise Falha("o AdsPower deste Mac não respondeu (está aberto?)") from None
        else:
            if d.get("code") == 0:
                return d.get("data")
            msg = str(d.get("msg") or "")[:160]
            if "too many" not in msg.lower():
                raise Falha("o AdsPower recusou: " + msg)
            if tentativa == TENTATIVAS_ADSPOWER:
                raise Falha("o AdsPower está recusando por excesso de chamadas")
        time.sleep(espera)
        espera *= 2
    raise Falha("o AdsPower não respondeu")  # pragma: no cover


def so_o_necessario(p: dict) -> dict:
    """Do perfil do AdsPower, só o que o DaVinci precisa. NADA do proxy."""
    criado = p.get("created_time")
    try:
        criado = int(str(criado).strip()) if criado not in (None, "") else None
    except ValueError:
        criado = None
    return {
        "user_id": str(p.get("user_id") or "").strip(),
        "profile_no": str(p.get("serial_number") or "").strip(),
        "nome": str(p.get("name") or "")[:300],
        "grupo": str(p.get("group_name") or "")[:300],
        "criado_em": criado if criado is not None and 0 <= criado <= 10**11 else None,
    }


def listar_perfis() -> list[dict]:
    perfis: list[dict] = []
    vistos: set[str] = set()
    for pagina in range(1, MAX_PAGINAS + 1):
        d = adspower(
            "/api/v1/user/list?" + urllib.parse.urlencode({"page": pagina, "page_size": POR_PAGINA})
        )
        lista = (d or {}).get("list") or []
        for bruto in lista:
            p = so_o_necessario(bruto)
            if p["user_id"] and p["user_id"] not in vistos:
                vistos.add(p["user_id"])
                perfis.append(p)
        if len(lista) < POR_PAGINA:
            break
    return perfis


def valido(p: dict) -> bool:
    return bool(_USER_ID.match(p["user_id"]) and _NUMERO.match(p["profile_no"]))


# --- execução ----------------------------------------------------------------


def passada(simular: bool) -> int:
    try:
        perfis = listar_perfis()
    except Falha as e:
        log.warning("AdsPower: %s", e)
        return 1
    if not perfis:
        log.warning("o AdsPower devolveu a lista vazia; nada foi mandado")
        return 1
    bons = [p for p in perfis if valido(p)]
    if len(bons) < len(perfis):
        log.warning("%d perfil(s) com número ou user_id estranho ficaram de fora", len(perfis) - len(bons))
    try:
        r = davinci({"perfis": bons, "simular": simular})
    except urllib.error.HTTPError as e:
        log.warning("o DaVinci recusou (HTTP %s)%s", e.code, " — token?" if e.code == 401 else "")
        return 1
    except (OSError, http.client.HTTPException, ValueError) as e:
        log.warning("DaVinci indisponível (%s)", type(e).__name__)
        return 1
    except Falha as e:
        log.error("%s", e)
        return 1
    criados = r.get("criados") or []
    conflitos = r.get("conflitos") or []
    for c in criados:
        log.info(
            "%s servidor %s (%s) %s",
            "ENTRARIA" if simular else "CADASTRADO",
            c.get("codigo"),
            c.get("user_id"),
            c.get("nome"),
        )
    for c in conflitos:
        log.warning(
            "NÃO cadastrado %s (%s) %s: %s",
            c.get("codigo"),
            c.get("user_id"),
            c.get("nome"),
            c.get("motivo"),
        )
    if not criados and not conflitos:
        log.info("nada novo (%d perfis no AdsPower)", len(bons))
    return 0


def em_loop(simular: bool, intervalo: int = INTERVALO) -> int:
    log.info("serviço de servidores novos no ar (a cada %d s)", intervalo)
    while True:
        inicio = time.monotonic()
        try:
            passada(simular)
        except Exception:  # noqa: BLE001 - o serviço não pode morrer por uma passada
            log.exception("passada falhou")
        time.sleep(max(5.0, intervalo - (time.monotonic() - inicio)))


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--loop", action="store_true", help="fica rodando: uma passada a cada 2 min")
    ap.add_argument("--simular", action="store_true", help="mostra o que entraria, sem gravar")
    ap.add_argument("--intervalo", type=int, default=INTERVALO, help="segundos entre passadas")
    a = ap.parse_args()
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout
    )
    if a.loop:
        return em_loop(a.simular, max(30, a.intervalo))
    return passada(a.simular)


if __name__ == "__main__":
    sys.exit(main())
