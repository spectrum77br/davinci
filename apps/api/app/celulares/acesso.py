"""Quem abre os celulares (dono, 09/12/2026: "só você e mais 1 admin de confiança").

Administrador ativo E (o dono, pelo `owner_open_id`, OU e-mail/id de usuário em
`CELULARES_USUARIOS`). Lista vazia = só o dono. Não usa a permissão dos grupos
(`require_permission`): lá todo administrador passa, e aqui não pode.

A trava das rotas e a chave `celulares` do `/api/auth/me` (que o menu e a tela
leem) usam esta mesma função, então nunca discordam.
"""

from app.config import get_settings
from app.models import User, UserRole
from app.models.enums import UserStatus


def usuarios_liberados() -> frozenset[str]:
    bruto = get_settings().celulares_usuarios or ""
    return frozenset(e.strip().lower() for e in bruto.split(",") if e.strip())


def liberado(user: User | None) -> bool:
    if user is None:
        return False
    if getattr(user, "role", None) != UserRole.ADMIN:
        return False
    if getattr(user, "status", None) != UserStatus.ACTIVE:
        return False
    if getattr(user, "open_id", None) == get_settings().owner_open_id:
        return True
    lista = usuarios_liberados()
    email = (getattr(user, "email", None) or "").strip().lower()
    return (bool(email) and email in lista) or str(getattr(user, "id", "")).lower() in lista
