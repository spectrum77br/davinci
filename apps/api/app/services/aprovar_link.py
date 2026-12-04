"""Tokens dos links "Aprovar/Reprovar pelo celular" (aviso automático da Margem).

O aviso que o auto-hold manda no Threema traz links públicos
`{APP_URL}/api/aprovar/{token}` e, desde 02/12/2026, `{APP_URL}/api/reprovar/
{token}`; abrir mostra a página de confirmação e o botão dispara o mesmo
fluxo da aba Margem (routers/aprovar_margem.py e routers/reprovar_margem.py).

Desde 04/12/2026 o aviso só leva o link de aprovar (pedido do dono); o de
reprovar continua valendo nos avisos já enviados.

O token é HMAC-SHA256 (chave = jwt_secret, truncado a 128 bits) sobre
"{ação}-margem:{pedido}:{exp}" — sem estado no banco: vale VALIDADE_S
segundos e repetir a ação num pedido já decidido só informa (idempotente).
Só circula dentro do Threema (criptografado) pra quem estiver na lista do
aviso automático.

TOKEN POR AÇÃO (02/12/2026): o robô deixou de reprovar sozinho por margem
baixa ("precisamos remover essas regra de reprovar automaticamente") e o aviso
passou a PERGUNTAR — dois links na mesma mensagem. A ação entra no texto
assinado ("aprovar-margem:" / "reprovar-margem:"), então o token de aprovar não
reprova e o de reprovar não aprova: a assinatura de um não confere na rota do
outro. O de aprovar continua com o MESMO texto assinado de antes — os links já
enviados seguem valendo até vencer.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import time
from typing import Literal

from app.config import get_settings

# 7 dias — folga pro pedido segurado ser decidido; depois o link "vence" e a
# decisão volta a ser só pela aba Margem.
VALIDADE_S = 7 * 24 * 3600

Acao = Literal["aprovar", "reprovar"]

# Prefixo do texto assinado por ação. "aprovar-margem" é o de sempre (não
# mudar: invalidaria os links de aprovar já enviados).
_PREFIXO: dict[str, str] = {
    "aprovar": "aprovar-margem",
    "reprovar": "reprovar-margem",
}


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _b64d(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _assinar(payload: str, acao: Acao = "aprovar") -> bytes:
    chave = get_settings().jwt_secret.encode()
    msg = f"{_PREFIXO[acao]}:{payload}".encode()
    return hmac.new(chave, msg, hashlib.sha256).digest()[:16]


def gerar_token(pedido: str, *, agora: int | None = None, acao: Acao = "aprovar") -> str:
    """Token "payload.assinatura" (base64url sem padding) pro pedido e a ação."""
    exp = (int(time.time()) if agora is None else agora) + VALIDADE_S
    payload = f"{pedido}:{exp}"
    return f"{_b64e(payload.encode())}.{_b64e(_assinar(payload, acao))}"


def validar_token(token: str, *, acao: Acao = "aprovar") -> str | None:
    """Devolve o pedido se o token é autêntico PARA ESTA AÇÃO e não venceu;
    senão None (token de outra ação = assinatura não confere)."""
    try:
        payload_b64, sig_b64 = token.split(".", 1)
        payload = _b64d(payload_b64).decode()
        sig = _b64d(sig_b64)
        pedido, exp_s = payload.rsplit(":", 1)
        exp = int(exp_s)
    except (ValueError, UnicodeDecodeError):
        return None
    if not hmac.compare_digest(sig, _assinar(payload, acao)):
        return None
    if time.time() > exp:
        return None
    return pedido or None


def url_aprovar(pedido: str) -> str:
    base = get_settings().app_url.rstrip("/")
    return f"{base}/api/aprovar/{gerar_token(pedido)}"


def url_reprovar(pedido: str) -> str:
    """Link "Reprovar pelo celular" (02/12/2026) — par do `url_aprovar`.
    Fora do aviso desde 04/12/2026."""
    base = get_settings().app_url.rstrip("/")
    return f"{base}/api/reprovar/{gerar_token(pedido, acao='reprovar')}"


def url_margem(pedido: str) -> str:
    """Link "Ver no DaVinci": abre a aba Margem já em "Buscar pedido" com o
    pedido (margem.vue lê `?pedido=`). Usado nos avisos do Threema que não
    têm ação de aprovar — ex.: margem fora do normal (Eduardo 03/09: "o link
    na mensagem não está chegando"). Exige login; sem token."""
    base = get_settings().app_url.rstrip("/")
    return f"{base}/margem?pedido={pedido}"
