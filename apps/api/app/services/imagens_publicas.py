"""O endereço PÚBLICO (sem login) das imagens do Atendimento — M-855 item 13 (Prévia 152).

Só a imagem: o logo da marca, o símbolo de uma rede (cadastro das redes) e o símbolo de um número
do Zap. Nenhum outro dado sai por lá e nada lista ids (routers/publico_imagens.py). O `?v=` muda a
cada troca, então o navegador e o cliente de e-mail nunca mostram a imagem velha.

`caminho_*` devolve o caminho relativo (para o `<img>` das telas); `absoluto` põe o `app_url` na
frente (para a assinatura do e-mail, que abre fora do DaVinci).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from app.config import get_settings

PREFIXO = "/api/publico"


def _v(quando: datetime | None) -> int:
    return int(quando.timestamp()) if quando is not None else 0


def caminho_logo_marca(m: Any) -> str | None:
    """O logo PRÓPRIO da marca (o do "Escolher logo"/Trocar); None sem ele."""
    if not getattr(m, "logo_mime", None):
        return None
    return f"{PREFIXO}/marca/{m.id}/logo?v={_v(getattr(m, 'updated_at', None))}"


def caminho_simbolo_rede(r: Any) -> str | None:
    if not getattr(r, "simbolo_mime", None):
        return None
    return f"{PREFIXO}/rede/{r.id}/simbolo?v={_v(r.simbolo_em)}"


def caminho_simbolo_zap(linha: Any) -> str | None:
    if not getattr(linha, "simbolo_mime", None):
        return None
    return f"{PREFIXO}/zap/{linha.id}/simbolo?v={_v(linha.simbolo_em)}"


def absoluto(caminho: str) -> str:
    return get_settings().app_url.rstrip("/") + caminho
