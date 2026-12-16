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

M-975 (Prévia 172, decisão do dono em 16/12/2026): o GRUPO pode ver a lista
(a caixinha `celulares` Ver, em Cadastros › Usuários › Grupos); abrir e
configurar continuam só do dono e do admin de confiança (`liberado`). Quem só
vê (`ve_a_lista` sem `liberado`) lê a lista e a ficha de um celular SEM a
configuração (chave, portas, senha da tela, avisos do túnel:
routers/celulares._saida) e não passa no cadastrar, editar, servidor, abrir,
encerrar nem na tela (WebSocket). A chave `celulares_ver` do `/me` é esta
função.
"""

from collections.abc import Mapping
from uuid import UUID

import structlog

from app.config import get_settings
from app.models import User, UserRole
from app.models.enums import UserStatus
from app.models.user import LOGIN_DE_GERENTE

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


def ve_a_lista(user: User | None) -> bool:
    """Vê a lista (M-975): quem abre (`liberado`) ou a pessoa ativa com a caixinha `celulares` Ver
    do grupo. Vale a caixinha mesmo: o administrador fora da lista do dono também só vê com ela
    (hoje ele nem vê a tela). A IA do Gerentão nunca (não é pessoa e não abre os celulares)."""
    if liberado(user):
        return True
    if user is None or getattr(user, "status", None) != UserStatus.ACTIVE:
        return False
    if (getattr(user, "open_id", None) or "").startswith(LOGIN_DE_GERENTE):
        return False
    permissoes = getattr(user, "permissions", None)
    p = permissoes.get("celulares") if isinstance(permissoes, Mapping) else None
    return isinstance(p, Mapping) and p.get("view") is True
