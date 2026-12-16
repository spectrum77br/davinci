"""Quem vê o Histórico (M-966, 16/12/2026).

Vê quem está na lista "Quem pode ver" (`historico_acesso`) OU tem a caixinha "Usuários — Histórico"
(`usuarios_historico`, Ver) pelo grupo. Ser administrador não basta (Eduardo, 25/09/2026): por isso
nunca `require_permission`, que deixa todo administrador passar.

Os envios do Threema e a própria lista ficam só para quem está na lista.
"""

from __future__ import annotations

from app.models import User

CHAVE = "usuarios_historico"


def pelo_grupo(user: User) -> bool:
    return ((user.permissions or {}).get(CHAVE) or {}).get("view") is True
