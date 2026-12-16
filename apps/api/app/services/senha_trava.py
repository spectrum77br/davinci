"""A regra da senha nova (M-978, 16/12/2026) e a trava das tentativas (M-948, 15/12/2026).

A senha (M-978, pedido do dono: "obrigar usuário a ter senha alfanumérica, mínimo de 2 letras e 2
números"): de 4 a 128 caracteres, só letras (A–Z, a–z) e algarismos (0–9), com pelo menos 2 de cada.
Sem espaço nem acento. As fracas da lista e a senha igual ao nome da pessoa são recusadas. Vale
para todos, administrador inclusive (a "senha longa do administrador" saiu), e para as três portas:
a senha que o administrador põe, a de quem cria o usuário e a que a própria pessoa troca.

A trava vem desde os 4 números (M-948), POR PESSOA (o id do usuário: entrar pelo nome ou pelo
e-mail conta junto):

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

A senha de antes continua entrando: a regra só vale para senha NOVA. Quem tem senha troca no próximo
acesso (a migration 0677 marca `pedir_senha_nova` em todos, e a janela não tem "Agora não").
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

from app.models import AlertSeverity, SenhaTrava, User
from app.security.password import hash_password
from app.services.alerts import avisar_administradores

logger = structlog.get_logger()

ERROS_SEGUIDOS = 5
BLOQUEIO = timedelta(minutes=15)
ERROS_NO_DIA = 10
JANELA = timedelta(hours=24)

# [A-Za-z0-9], e não \w nem \d: os do Python aceitam acento e algarismo de outros alfabetos.
_SO_LETRAS_E_NUMEROS = re.compile(r"[A-Za-z0-9]{4,128}")
_LETRA = re.compile(r"[A-Za-z]")
_NUMERO = re.compile(r"[0-9]")
SENHA_FRACA = {
    "code": "senha_fraca",
    "mensagem": "A senha precisa ter pelo menos 2 letras e 2 números (ex.: ab12).",
}
# As fracas que passam na regra (maiúscula ou minúscula, tanto faz). O "ab12" do exemplo fica fora.
SENHAS_FRACAS = frozenset(
    "abc123 abcd12 abcd1234 123abc 1234ab 1234abcd a1b2c3 a1b2c3d4 qwe123 qwerty12 qwerty123 "
    "senha123 senha1234 senha12 admin123 admin1234 davinci123 davinci12".split()
)
SENHA_OBVIA = {"code": "senha_obvia", "mensagem": "Senha fácil demais. Escolha outra."}
SENHA_E_O_NOME = {"code": "senha_obvia", "mensagem": "A senha não pode ser o seu nome."}


# ---------------------------------------------------------------- a senha nova


def pedir_senha_nova(user: User) -> bool:
    """O site abre a telinha da senha nova? Só para quem tem senha (quem entra pelo código do
    e-mail não tem o que trocar)."""
    return user.pedir_senha_nova and user.password_hash is not None


def conferir_senha_nova(senha: str, *, nome: str | None = None) -> None:
    """Levanta 422 se a senha nova não segue a regra (`senha_fraca`), é uma das fracas da lista ou é
    o nome da pessoa (`senha_obvia`). O nome é comparado sem espaços e sem olhar maiúscula."""
    if not (
        _SO_LETRAS_E_NUMEROS.fullmatch(senha)
        and len(_LETRA.findall(senha)) >= 2
        and len(_NUMERO.findall(senha)) >= 2
    ):
        raise HTTPException(422, detail=SENHA_FRACA)
    if senha.lower() in SENHAS_FRACAS:
        raise HTTPException(422, detail=SENHA_OBVIA)
    if nome and senha.lower() == "".join(nome.split()).lower():
        raise HTTPException(422, detail=SENHA_E_O_NOME)


async def por_senha(session: AsyncSession, user: User, senha: str) -> None:
    """Confere e põe a senha nova na pessoa, e destrava. Não faz commit."""
    conferir_senha_nova(senha, nome=user.name)
    trava = await segurar(session, user)
    user.password_hash = hash_password(senha)
    user.pedir_senha_nova = False
    destravar(trava)


def chave_por_hora(user_id: UUID) -> str:
    """O limite por hora da tela Entrar, por pessoa (Redis)."""
    return f"login:rl:pessoa:{user_id}"


async def zerar_limites(user_id: UUID) -> None:
    """Depois do commit da senha nova: sem isto, quem errou 8 vezes na hora continuava de fora com a
    senha que o administrador acabou de pôr. O Redis fora do ar não desfaz a troca."""
    from app.redis_client import redis

    try:
        await redis.delete(chave_por_hora(user_id))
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


def barrar(trava: SenhaTrava) -> None:
    """Recusa ANTES de conferir a senha (nem a certa entra) e sem contar: quem está bloqueado e
    insiste não empurra o fim dos 15 minutos."""
    if trava.travado_em is not None:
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
