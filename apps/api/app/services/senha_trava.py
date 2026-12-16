"""A senha de 4 números e a trava das tentativas (M-948, 15/12/2026).

Pedido do dono: "senha de 4 dígitos só números". São só 10 mil combinações, então a regra vem com
a trava, POR PESSOA (o id do usuário: entrar pelo nome ou pelo e-mail conta junto):

- 5 erros seguidos: 15 minutos sem entrar, nem com a senha certa;
- 10 erros em 24 horas: travado até um administrador pôr senha nova, com aviso no sino de todos os
  administradores;
- acertar zera os erros seguidos; senha nova (do administrador ou da própria pessoa) zera tudo,
  inclusive o limite por hora (`zerar_limites`, depois do commit).

A trava é SÓ da senha. O código por e-mail (/api/auth/request e /verify) não passa por aqui: é a
saída do administrador travado, porque um administrador não põe senha em outro.

Nome que não existe conta pelo nome digitado, no Redis, com os mesmos 5 e 10: errar 5 vezes seguidas
não diz se o nome existe. Não é segredo total: a contagem do Redis vence em 24 horas e a do banco
não, e muitas tentativas no mesmo instante também respondem diferente.

A senha de antes (8 letras ou mais) continua entrando até alguém trocar: a regra dos 4 números só
vale para senha NOVA. A do administrador pode continuar longa: `senha_longa_do_administrador`.
"""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime, timedelta
from math import ceil
from uuid import UUID

import structlog
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import AlertSeverity, SenhaTrava, User, UserRole
from app.security.password import hash_password
from app.services.alerts import avisar_administradores

logger = structlog.get_logger()

ERROS_SEGUIDOS = 5
BLOQUEIO = timedelta(minutes=15)
ERROS_NO_DIA = 10
JANELA = timedelta(hours=24)
# No Trocar senha quem está travado pode tentar (é a saída dele), mas não sem fim: com 4 números, um
# computador deixado aberto daria 480 tentativas por dia.
TROCAS_NO_DIA = 20

# [0-9], e não \d: o \d do Python aceita algarismo de outros alfabetos.
_QUATRO_NUMEROS = re.compile(r"[0-9]{4}")
SENHA_LONGA_MIN = 8
SENHAS_OBVIAS = frozenset(
    [str(n) * 4 for n in range(10)]
    + ["0123", "1234", "2345", "3456", "4567", "5678", "6789"]
    + ["9876", "8765", "7654", "6543", "5432", "4321", "3210"]
)


# ---------------------------------------------------------------- a senha nova


def pedir_senha_nova(user: User) -> bool:
    """O site abre a telinha da senha nova? Quem continua com a longa não muda de senha."""
    return user.pedir_senha_nova and user.password_hash is not None and not senha_longa(user)


def senha_longa(user: User) -> bool:
    """A senha nova desta pessoa é a longa (só administrador, e só com a chave ligada)?"""
    return get_settings().senha_longa_do_administrador and user.role == UserRole.ADMIN


def conferir_senha_nova(senha: str, *, longa: bool = False) -> None:
    """Levanta 422 se a senha nova não tem 4 números ou é fácil demais (a longa: 8 letras)."""
    if longa:
        if len(senha) < SENHA_LONGA_MIN:
            raise HTTPException(
                422,
                detail={
                    "code": "senha_curta",
                    "mensagem": "A senha de administrador tem 8 letras ou mais.",
                },
            )
        return
    if not _QUATRO_NUMEROS.fullmatch(senha):
        raise HTTPException(
            422, detail={"code": "senha_4_digitos", "mensagem": "A senha tem 4 números."}
        )
    if senha in SENHAS_OBVIAS:
        raise HTTPException(
            422, detail={"code": "senha_obvia", "mensagem": "Senha fácil demais. Escolha outra."}
        )


async def por_senha(session: AsyncSession, user: User, senha: str) -> None:
    """Confere e põe a senha nova na pessoa, e destrava. Não faz commit."""
    conferir_senha_nova(senha, longa=senha_longa(user))
    trava = await segurar(session, user)
    user.password_hash = hash_password(senha)
    user.pedir_senha_nova = False
    destravar(trava)


def chave_por_hora(user_id: UUID) -> str:
    """O limite por hora da tela Entrar, por pessoa (Redis)."""
    return f"login:rl:pessoa:{user_id}"


def chave_das_trocas(user_id: UUID) -> str:
    return f"senha:rl:trocar:{user_id}"


async def zerar_limites(user_id: UUID) -> None:
    """Depois do commit da senha nova: sem isto, quem errou 8 vezes na hora continuava de fora com a
    senha que o administrador acabou de pôr. O Redis fora do ar não desfaz a troca."""
    from app.redis_client import redis

    try:
        await redis.delete(chave_por_hora(user_id), chave_das_trocas(user_id))
    except Exception as e:  # noqa: BLE001
        logger.warning("senha_limites_nao_zerados", user_id=str(user_id), erro=type(e).__name__)


# ---------------------------------------------------------------- a trava da pessoa


def _agora() -> datetime:
    return datetime.now(UTC)


async def segurar(session: AsyncSession, user: User) -> SenhaTrava:
    """A linha da pessoa, presa até o fim da transação: quem tenta ao mesmo tempo espera a vez, e
    cada erro conta. A senha da pessoa é relida depois da espera (um administrador pode ter acabado
    de trocar)."""
    await session.execute(pg_insert(SenhaTrava).values(user_id=user.id).on_conflict_do_nothing())
    trava = (
        await session.execute(
            select(SenhaTrava)
            .where(SenhaTrava.user_id == user.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    await session.refresh(user)
    return trava


def _travado() -> HTTPException:
    return HTTPException(
        status.HTTP_403_FORBIDDEN,
        detail={"code": "acesso_travado", "mensagem": "Acesso travado. Procure um administrador."},
    )


def muitas_tentativas(segundos: int) -> HTTPException:
    """O 429 de sempre (`rate_limited`, com o tempo que falta), para o limite por hora e para os 15
    minutos: a tela mostra os minutos."""
    return HTTPException(
        status.HTTP_429_TOO_MANY_REQUESTS,
        detail={"code": "rate_limited", "retry_after": segundos},
        headers={"Retry-After": str(segundos)},
    )


def _falta(trava: SenhaTrava) -> int:
    if trava.bloqueado_ate is None:
        return 0
    return max(0, ceil((trava.bloqueado_ate - _agora()).total_seconds()))


def barrar(trava: SenhaTrava, *, olhar_travado: bool = True) -> None:
    """Recusa ANTES de conferir a senha (nem a certa entra) e sem contar: quem está bloqueado e
    insiste não empurra o fim dos 15 minutos.

    `olhar_travado=False` é a pessoa já dentro, no Trocar senha: ela destrava trocando a própria
    senha, mas os 15 minutos continuam valendo."""
    if olhar_travado and trava.travado_em is not None:
        raise _travado()
    if falta := _falta(trava):
        raise muitas_tentativas(falta)


async def errou(session: AsyncSession, trava: SenhaTrava, user: User) -> None:
    """Conta o erro e GRAVA (commit: a resposta de erro não pode desfazer a contagem)."""
    agora = _agora()
    trava.erros_em = [*(e for e in trava.erros_em if e > agora - JANELA), agora]
    trava.erros_seguidos += 1
    if trava.erros_seguidos >= ERROS_SEGUIDOS:
        # Os próximos 5 contam de novo, depois dos 15 minutos.
        trava.erros_seguidos = 0
        trava.bloqueado_ate = agora + BLOQUEIO
    travou = trava.travado_em is None and len(trava.erros_em) >= ERROS_NO_DIA
    if travou:
        trava.travado_em = agora
        nome = (user.name or "").strip() or "Um usuário sem nome"
        await avisar_administradores(
            f"{nome} errou a senha {ERROS_NO_DIA} vezes em 24 horas",
            "Acesso travado até um administrador pôr senha nova.",
            severity=AlertSeverity.WARNING,
            payload={"origem": "senha_travada", "user_id": str(user.id)},
            session=session,
        )
    await session.commit()
    logger.info("senha_errada", user_id=str(user.id), travou=travou)


def acertou(trava: SenhaTrava) -> None:
    """Zera os seguidos. Os das 24 horas ficam: só a senha nova zera tudo."""
    trava.erros_seguidos = 0
    trava.bloqueado_ate = None


def destravar(trava: SenhaTrava) -> None:
    acertou(trava)
    trava.erros_em = []
    trava.travado_em = None


# ---------------------------------------------------------------- o nome que não existe


async def nome_desconhecido(digitado: str) -> None:
    """A mesma resposta da pessoa que existe: levanta o bloqueio de 15 minutos no 5º erro e o
    travado no 10º. Quem chama já gastou o bcrypt de mentira e devolve o erro genérico."""
    from app.redis_client import redis

    chave = chave_do_nome(digitado)
    dia = int(await redis.incr(f"{chave}:dia"))
    await redis.expire(f"{chave}:dia", int(JANELA.total_seconds()), nx=True)
    if dia >= ERROS_NO_DIA:
        raise _travado()
    if dia % ERROS_SEGUIDOS == 0:
        segundos = int(BLOQUEIO.total_seconds())
        await redis.set(f"{chave}:bloqueado", "1", ex=segundos)
        raise muitas_tentativas(segundos)


async def barrar_nome_desconhecido(digitado: str) -> None:
    from app.redis_client import redis

    chave = chave_do_nome(digitado)
    if int(await redis.get(f"{chave}:dia") or 0) >= ERROS_NO_DIA:
        raise _travado()
    falta = int(await redis.ttl(f"{chave}:bloqueado"))
    if falta > 0:
        raise muitas_tentativas(falta)


def chave_do_nome(digitado: str) -> str:
    """O nome digitado vai em resumo: às vezes a pessoa digita a senha no campo errado."""
    return f"login:nome:{hashlib.sha256(digitado.encode()).hexdigest()[:32]}"
