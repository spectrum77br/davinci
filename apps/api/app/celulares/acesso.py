"""Quem abre os celulares (dono, 09/12/2026: "só você e mais 1 admin de confiança").

Administrador ativo E (o dono, pelo `owner_open_id`, OU o id de usuário em
`CELULARES_USUARIOS`). Lista vazia = só o dono. Não usa a permissão dos grupos
(`require_permission`): lá todo administrador passa, e aqui não pode.

Só o ID (UUID) vale na lista, nunca o e-mail: o e-mail se troca na tela de
Usuários (e a troca reescreve o `open_id`), então quem pusesse em si mesmo o
e-mail da lista passaria a abrir os celulares. O id não muda. Entrada que não
é UUID é ignorada (fica no log). O `owner_open_id` do dono vale porque
`routers/users.py` não deixa ninguém tomar o e-mail do dono nem trocar o
e-mail de outro administrador.

A trava das rotas e a chave `celulares` do `/api/auth/me` (que o menu e a tela
leem) usam esta mesma função, então nunca discordam.
"""

from uuid import UUID

import structlog

from app.config import get_settings
from app.models import User, UserRole
from app.models.enums import UserStatus

logger = structlog.get_logger()

_avisado: set[str] = set()


def usuarios_liberados() -> frozenset[str]:
    """Os ids (UUID, minúsculo) de CELULARES_USUARIOS. E-mail ou texto solto fica de fora."""
    bruto = get_settings().celulares_usuarios or ""
    ids = set()
    for e in bruto.split(","):
        e = e.strip()
        if not e:
            continue
        try:
            ids.add(str(UUID(e)))
        except ValueError:
            if e not in _avisado:
                _avisado.add(e)
                # Sem o valor no log (pode ser um e-mail).
                logger.warning("celulares_usuarios_entrada_ignorada", motivo="nao_e_id")
    return frozenset(ids)


def liberado(user: User | None) -> bool:
    if user is None:
        return False
    if getattr(user, "role", None) != UserRole.ADMIN:
        return False
    if getattr(user, "status", None) != UserStatus.ACTIVE:
        return False
    if getattr(user, "open_id", None) == get_settings().owner_open_id:
        return True
    return str(getattr(user, "id", "")).lower() in usuarios_liberados()
