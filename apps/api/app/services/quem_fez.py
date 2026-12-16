"""O nome de quem fez (M-953, 15/12/2026): a tela mostra o NOME do usuário, nunca o e-mail.

Vale só para o usuário do DaVinci (quem fez, alterou, lançou, é responsável). O e-mail continua
guardado (users.email) e continua sendo a chave das listas de acesso: aqui só se decide o que
aparece. Quem não tem nome aparece "—".

- `nome_do_usuario(u)`: a pessoa (ou qualquer coisa com `.name`) → o nome, ou "—".
- `nome_ou_traco(nome)`: o mesmo, quando a consulta já trouxe só o nome.
- `nomes_por_chave` + `traduzir`: para o dado que chega do ERP com a CHAVE da pessoa no lugar do
  nome (o X-ERP-Actor: o e-mail, o open_id "usuario:<uuid>" ou o id). Quem foi EXCLUÍDO do
  cadastro (M-976) continua com o nome, pela `usuarios_excluidos` (0678); quem está no cadastro
  vale primeiro.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User
from app.models.user import UsuarioExcluido

SEM_NOME = "—"
# O open_id de quem foi cadastrado sem e-mail (M-950).
OPEN_ID_SEM_EMAIL = "usuario:"
_EMAIL = re.compile(r"[^\s@]+@[^\s@]+")


def nome_ou_traco(nome: str | None) -> str:
    return (nome or "").strip() or SEM_NOME


def nome_do_usuario(u: Any) -> str:
    """users.name sem as pontas; sem nome (ou sem pessoa) = "—". Nunca o e-mail."""
    return nome_ou_traco(getattr(u, "name", None))


def _uuid(texto: str) -> UUID | None:
    try:
        return UUID(texto) if len(texto) == 36 else None
    except ValueError:
        return None


def chave_de_pessoa(quem: str | None) -> str | None:
    """`quem` como chave de pessoa (aparada, em minúscula), ou None quando ele já é para mostrar:
    nome pronto, rótulo de robô, "Base anterior". A mesma regra de erp_local/quem_fez.py (M-957)."""
    texto = (quem or "").strip().lower()
    if _EMAIL.fullmatch(texto) or _uuid(texto.removeprefix(OPEN_ID_SEM_EMAIL)) is not None:
        return texto
    return None


async def nomes_por_chave(session: AsyncSession, quem: Iterable[str | None]) -> dict[str, str]:
    """{chave: nome} das pessoas que aparecem em `quem`, numa consulta só (nenhuma sem chave)."""
    chaves = {c for c in map(chave_de_pessoa, quem) if c is not None}
    if not chaves:
        return {}
    ids = [i for i in map(_uuid, chaves) if i is not None]
    email = func.lower(func.btrim(User.email))
    open_id = func.lower(User.open_id)
    linhas = (
        await session.execute(
            select(User.id, email, open_id, User.name).where(
                or_(email.in_(chaves), open_id.in_(chaves), User.id.in_(ids))
            )
        )
    ).all()
    saida: dict[str, str] = {}
    for uid, do_email, do_open_id, nome in linhas:
        for chave in (str(uid), do_open_id, do_email):
            if chave in chaves:
                saida[chave] = nome_ou_traco(nome)
    if faltam := chaves - saida.keys():
        for chave, nome in (await _dos_excluidos(session, faltam)).items():
            saida.setdefault(chave, nome)
    return saida


async def _dos_excluidos(session: AsyncSession, chaves: set[str]) -> dict[str, str]:
    """{chave: nome} de quem foi excluído do cadastro (o mais recente vence). Antes da 0678: {}."""
    t = UsuarioExcluido.__table__
    tabela = f'"{t.schema}"."{t.name}"' if t.schema else f'"{t.name}"'
    if await session.scalar(text("SELECT to_regclass(:t)"), {"t": tabela}) is None:
        return {}
    ids = [i for i in map(_uuid, chaves) if i is not None]
    x = UsuarioExcluido
    email = func.lower(func.btrim(x.email))
    open_id = func.lower(x.open_id)
    linhas = (
        await session.execute(
            select(x.id, email, open_id, x.nome)
            .where(or_(email.in_(chaves), open_id.in_(chaves), x.id.in_(ids)))
            .order_by(x.excluido_em, x.id)
        )
    ).all()
    saida: dict[str, str] = {}
    for uid, do_email, do_open_id, nome in linhas:
        for chave in (str(uid), do_open_id, do_email):
            if chave in chaves:
                saida[chave] = nome_ou_traco(nome)
    return saida


def traduzir(quem: str | None, nomes: dict[str, str]) -> str | None:
    """`quem` para a tela: a chave vira o nome (sem pessoa = "—"); o resto passa como veio.
    Traduzir duas vezes dá o mesmo."""
    chave = chave_de_pessoa(quem)
    return quem if chave is None else nomes.get(chave, SEM_NOME)
