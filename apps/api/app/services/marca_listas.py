"""As listas da marca (M-855 S, itens 3 e 5): e-mails (sem o login) e domínios; o logo da tela.

- `emails` da marca = a lista gravada + o `sac_email` + as caixas SAC e Admin (marca_emails), em
  minúsculas, A–Z, sem repetir. O `email` da marca (o login do INPI) NÃO entra (a não ser que alguém
  o inclua de propósito na lista).
- M-874: tirar da lista o e-mail que é a caixa SAC/Admin TIRA a caixa da marca (`tirar_caixas`: a
  linha de marca_emails sai e o `sac_email` fica vazio, na mesma gravação da lista). Antes o PATCH
  recusava (409 email_da_caixa).
- `dominios` = a lista gravada: o campo "Domínio" do Editar marca (M-874). As colunas antigas
  ("Domínio .br" e "Domínio") ficam no banco como estão, sem tela.
- `logo_url` = o logo que a assinatura usa: o próprio (endereço público) ou o fixo de hoje
  (services/assinatura_email.VISUAL); `logo_fundo` = a faixa colorida do fixo (7buyers).
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Marca, MarcaEmail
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
    """Os e-mails que são caixa da marca, e qual (o sac_email conta como SAC)."""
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


def emails_caixa(m: Any, caixas: dict[str, str]) -> list[dict[str, Any]]:
    """A lista dizendo o que cada e-mail é: `caixa` ("sac" | "admin" | None, o sac_email conta como
    SAC); `envio` = as caixas de envio de verdade (as linhas de marca_emails) naquele endereço;
    `redes` = é o e-mail do SAC da Marcas x redes sociais. Os dois últimos são da M-874: a tela
    avisa o que sai junto quando a pessoa tira o e-mail."""
    prot = protegidos(m, caixas)
    das_redes = _limpo(getattr(m, "sac_email", None))
    return [
        {
            "email": e,
            "caixa": prot.get(e),
            "envio": [t for t in (CAIXA_SAC, CAIXA_ADMIN) if caixas.get(t) == e],
            "redes": e == das_redes,
        }
        for e in emails_da_marca(m, caixas)
    ]


def caixa_do_email(m: Any, caixas: dict[str, str], email: str) -> str | None:
    """ "sac" / "admin" quando o e-mail é a caixa (ou o sac_email); None em outro."""
    return protegidos(m, caixas).get(_limpo(email))


async def tirar_caixas(session: AsyncSession, m: Marca, nova: list[str]) -> list[str]:
    """A caixa que a lista nova não tem mais sai da marca (M-874): apaga a linha SAC/Admin de
    marca_emails e esvazia o sac_email. Devolve o que saiu ("admin", "sac", "sac_email"). Não faz
    commit: vai na mesma gravação da lista, e o Histórico anota as duas."""
    tem = {_limpo(e) for e in nova}
    # A comparação é a mesma do resto (_limpo: sem espaço, tab ou quebra de linha, minúsculo): uma
    # caixa antiga gravada com sobra em volta não sai por engano.
    linhas = (
        await session.execute(
            select(MarcaEmail.id, MarcaEmail.tipo, MarcaEmail.email).where(
                MarcaEmail.marca_id == m.id, MarcaEmail.tipo.in_((CAIXA_SAC, CAIXA_ADMIN))
            )
        )
    ).all()
    sairam = [(i, t) for i, t, e in linhas if _limpo(e) not in tem]
    if sairam:
        await session.execute(
            delete(MarcaEmail)
            .where(MarcaEmail.id.in_([i for i, _ in sairam]))
            .execution_options(synchronize_session=False)
        )
    out = sorted(str(t) for _, t in sairam)
    if _limpo(m.sac_email) and _limpo(m.sac_email) not in tem:
        m.sac_email = None
        out.append("sac_email")
    return out


def normalizar_lista(valores: list[str]) -> list[str]:
    return sorted({_limpo(v) for v in valores if _limpo(v)})


def logo_da_tela(m: Any) -> tuple[str | None, str | None]:
    """(logo_url, logo_fundo): o próprio (público) ou o fixo da assinatura; (None, None) sem."""
    proprio = imagens_publicas.caminho_logo_marca(m)
    if proprio:
        return proprio, None
    fixo = assinatura_email.visual_de(getattr(m, "slug", "") or "").logo
    if fixo is not None:
        return fixo.src, fixo.bg
    return None, None
