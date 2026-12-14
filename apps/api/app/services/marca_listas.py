"""As listas da marca (M-855 S, itens 3 e 5): e-mails (sem o login) e domínios; o logo da tela.

- `emails` da marca = a lista gravada + o `sac_email` + as caixas SAC e Admin (marca_emails), em
  minúsculas, A–Z, sem repetir. O `email` da marca (o login do INPI) NÃO entra (a não ser que alguém
  o inclua de propósito na lista). As caixas e o sac_email nunca saem: a lista sem eles é recusada.
- `dominios` = a lista gravada (a carga juntou "Domínio .br" e "Domínio", que ficam como estão).
- `logo_url` = o logo que a assinatura usa: o próprio (endereço público) ou o fixo de hoje
  (services/assinatura_email.VISUAL); `logo_fundo` = a faixa colorida do fixo (7buyers).
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import MarcaEmail
from app.models.enums import MarcaEmailTipo
from app.services import assinatura_email, imagens_publicas

CAIXA_SAC = str(MarcaEmailTipo.SAC)
CAIXA_ADMIN = str(MarcaEmailTipo.ADMIN)


def _limpo(v: str | None) -> str:
    return (v or "").strip().lower()


async def caixas_por_marca(
    session: AsyncSession, marca_ids: list[UUID] | None = None
) -> dict[UUID, dict[str, str]]:
    """{marca_id: {"sac": e-mail, "admin": e-mail}} das caixas de /api/marca-emails."""
    stmt = select(MarcaEmail.marca_id, MarcaEmail.tipo, MarcaEmail.email)
    if marca_ids is not None:
        if not marca_ids:
            return {}
        stmt = stmt.where(MarcaEmail.marca_id.in_(marca_ids))
    out: dict[UUID, dict[str, str]] = {}
    for marca_id, tipo, email in (await session.execute(stmt)).all():
        if tipo in (CAIXA_SAC, CAIXA_ADMIN) and _limpo(email):
            out.setdefault(marca_id, {})[tipo] = _limpo(email)
    return out


def protegidos(m: Any, caixas: dict[str, str]) -> dict[str, str]:
    """Os e-mails que não saem da lista e a caixa de cada um (sac_email conta como SAC)."""
    out: dict[str, str] = {}
    if _limpo(getattr(m, "sac_email", None)):
        out[_limpo(m.sac_email)] = CAIXA_SAC
    if caixas.get(CAIXA_ADMIN):
        out[caixas[CAIXA_ADMIN]] = CAIXA_ADMIN
    if caixas.get(CAIXA_SAC):
        out[caixas[CAIXA_SAC]] = CAIXA_SAC
    return out


def emails_da_marca(m: Any, caixas: dict[str, str]) -> list[str]:
    todos = {_limpo(e) for e in (getattr(m, "emails", None) or []) if _limpo(e)}
    todos |= set(protegidos(m, caixas))
    return sorted(todos)


def emails_caixa(m: Any, caixas: dict[str, str]) -> list[dict[str, str | None]]:
    prot = protegidos(m, caixas)
    return [{"email": e, "caixa": prot.get(e)} for e in emails_da_marca(m, caixas)]


def caixa_do_email(m: Any, caixas: dict[str, str], email: str) -> str | None:
    """ "sac" / "admin" quando o e-mail é a caixa (ou o sac_email); None em outro."""
    return protegidos(m, caixas).get(_limpo(email))


def faltando_na_lista(m: Any, caixas: dict[str, str], nova: list[str]) -> list[str]:
    """Os protegidos que a lista nova deixou de fora (a recusa do PATCH)."""
    tem = {_limpo(e) for e in nova}
    return sorted(e for e in protegidos(m, caixas) if e not in tem)


def normalizar_lista(valores: list[str]) -> list[str]:
    return sorted({_limpo(v) for v in valores if _limpo(v)})


def logo_da_tela(m: Any) -> tuple[str | None, str | None]:
    """(logo_url, logo_fundo): o próprio (público) ou o fixo da assinatura; (None, None) sem logo."""
    proprio = imagens_publicas.caminho_logo_marca(m)
    if proprio:
        return proprio, None
    fixo = assinatura_email.visual_de(getattr(m, "slug", "") or "").logo
    if fixo is not None:
        return fixo.src, fixo.bg
    return None, None
