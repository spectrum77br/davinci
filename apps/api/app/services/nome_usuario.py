"""O nome da pessoa: é com ele que ela entra (M-950, 15/12/2026).

Pedido do dono: "Usuários vão começar a entrar com nome e senha." Então o nome é obrigatório e não
repete, sem diferenciar maiúscula nem espaço nas pontas (o índice `uq_users_nome`). O e-mail
continua no banco, como identidade e nas listas de liberação.
"""

from __future__ import annotations

import unicodedata
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User

INDICE = "uq_users_nome"


def arrumar(nome: str | None) -> str:
    """Sem espaço nas pontas, um só no meio, e o acento sempre escrito do mesmo jeito (o teclado do
    iPhone e o do Windows podem mandar "ã" de formas diferentes)."""
    # O NUL o banco não aceita nem para procurar.
    return " ".join(unicodedata.normalize("NFC", nome or "").replace("\0", "").split())


def _mesmo(nome: str):
    # O lower é o do banco nos dois lados, o mesmo do índice.
    return func.lower(func.btrim(User.name)) == func.lower(nome)


async def achar(session: AsyncSession, digitado: str, *, aceita_email: bool) -> User | None:
    """A pessoa do nome digitado na tela Entrar. Com `aceita_email` (a transição), o que tem "@" é
    procurado primeiro como e-mail."""
    nome = arrumar(digitado)
    if not nome:
        return None
    if aceita_email and "@" in nome:
        u = await session.scalar(select(User).where(User.email == nome.lower()))
        if u is not None:
            return u
    return await session.scalar(select(User).where(_mesmo(nome)))


def _repetido(*, desabilitado: bool = False) -> HTTPException:
    # A lista de Usuários não traz os desabilitados: sem dizer, o nome parece livre.
    frase = (
        "Este nome é de um usuário desabilitado. Use outro."
        if desabilitado
        else "Já existe um usuário com este nome."
    )
    return HTTPException(409, detail={"code": "nome_repetido", "mensagem": frase})


async def conferir(session: AsyncSession, nome: str | None, *, menos: UUID | None = None) -> str:
    """O nome arrumado, pronto para gravar. `menos` é a própria pessoa, no Editar."""
    limpo = arrumar(nome)
    if not limpo:
        raise HTTPException(
            422, detail={"code": "nome_obrigatorio", "mensagem": "Preencha o nome."}
        )
    busca = select(User.disabled_at.is_not(None)).where(_mesmo(limpo))
    if menos is not None:
        busca = busca.where(User.id != menos)
    if (desabilitado := await session.scalar(busca.limit(1))) is not None:
        raise _repetido(desabilitado=desabilitado)
    return limpo


async def gravar(session: AsyncSession) -> None:
    """O commit do Incluir e do Editar: dois administradores com o mesmo nome ao mesmo tempo, o
    segundo recebe a frase certa, e não um erro do servidor."""
    try:
        await session.commit()
    except IntegrityError as e:
        await session.rollback()
        if INDICE in str(e.orig):
            raise _repetido() from None
        raise
