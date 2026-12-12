"""Cadastros › Contas › Plataforma (M-756, Prévia 144, 11/12/2026; migration 0617).

- GET /api/plataformas: [{codigo, nome, ordem, simbolo}] na ordem do cadastro, para todo usuário
  logado (é a lista que as telas usam: composables/usePlataformas.ts). `simbolo` = endereço da
  imagem enviada (M-783) ou "" (vale o desenho de hoje).
- Incluir, renomear, mudar a ordem e excluir: só administrador (require_admin).
  - Incluir: só o nome; o código sai do nome (minúsculo, sem acento nem espaço) e nunca muda. Nome e
    código não repetem. Entra no fim da ordem. O código passa a valer nos enums do banco
    (services/plataformas.aceitar_codigo_nos_enums), na mesma transação.
  - Renomear: só o nome (o código fica).
  - Mudar a ordem: POST /{codigo}/mover {"direcao": "subir"|"descer"} troca com a vizinha.
  - Excluir (um, DELETE, ou vários, POST /excluir-varios): bloqueado enquanto alguma conta, empresa,
    número de celular ou pedido usar a plataforma; a mensagem diz quais
    (services/plataformas.uso_da_plataforma).
- Símbolo (M-783, Prévia 144, 11/12/2026): GET /{codigo}/simbolo devolve a imagem enviada (todo
  usuário logado: é o que aparece na frente do nome em Cadastros › Contas); PUT /{codigo}/simbolo
  (arquivo, só administrador) troca: PNG, JPG ou SVG até 200 KB, o tipo pelos primeiros bytes (não
  pelo que o navegador diz), o SVG filtrado (ver _SVG_PROIBIDO); DELETE
  /{codigo}/simbolo (só administrador) tira e volta ao desenho de hoje. A imagem sai com
  nosniff + Content-Security-Policy "sandbox": mesmo aberta direto no navegador, nada nela roda.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Annotated, Literal

import structlog
from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session, is_unique_violation
from app.deps.auth import require_active_user, require_admin
from app.models import Plataforma, User
from app.services import plataformas as svc
from app.services.excluir_varios import LoteIn, responder_lote

router = APIRouter(prefix="/api/plataformas", tags=["plataformas"])
logger = structlog.get_logger()

# M-783: o símbolo da plataforma (bytes no banco, como o logo das Marcas).
SIMBOLO_MAX_BYTES = 200 * 1024
_MAGIC_SIMBOLO = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
)
# O SVG enviado é servido com Content-Security-Policy "sandbox" + default-src 'none' e nosniff
# (ver_simbolo): essa é a proteção de verdade. Nada nele roda nem busca fora, mesmo aberto direto,
# e no <img> o navegador nunca roda script. O filtro abaixo é a segunda camada: recusa o que não
# tem por que estar num logo:
# - o que roda ou embute (com ou sem prefixo, <x:script>), folha XSLT, entidade e atributo do DTD;
# - evento (onload=…), caractere por número (&#106;… esconde "javascript:"), escape de CSS
#   (\68ttps), javascript:/vbscript:, @import, data: que não seja imagem comum;
# - link que não seja para dentro do próprio SVG (href="#id", url(#id)), <set>/<animate> no href;
# - codificação que não seja UTF-8 e caractere de controle.
# Logo comum (Figma com <use href="#a">, Illustrator, Inkscape com sodipodi:/inkscape:) passa.
_SVG_PROIBIDO = re.compile(
    rb"<\s*(?:[\w.-]+:)?(?:script|foreignobject|iframe|frame|embed|object|handler|listener)\b"
    rb"|<\?xml-stylesheet|<!entity|<!attlist"
    rb"|\s(?:[\w.-]+:)?on[a-z]+\s*="
    rb"|&#|\\[0-9a-f]"
    rb"|(?:java|vb)script\s*:|@import"
    rb"|data\s*:(?!\s*image/(?:png|jpe?g|gif|webp)[;,])"
    rb"|\b(?:href|src)\s*=\s*(?![\"']?\s*(?:#|data\s*:))"
    rb"|url\s*\(\s*(?![\"']?\s*#)"
    rb"|<\s*(?:[\w.-]+:)?(?:set|animate)\b[^>]*\battributename\s*=\s*[\"']?\s*(?:[\w.-]+:)?href"
    rb"|<\?xml[^>]*\bencoding\s*=\s*(?![\"']?\s*utf-?8[\"'\s?])"
    rb"|[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]",
    re.IGNORECASE,
)
_SVG_INICIO = re.compile(
    rb"^(?:\xef\xbb\xbf)?\s*(?:<\?xml[^>]*\?>\s*)?(?:<!--.*?-->\s*)*(?:<!doctype[^>]*>\s*)?(?:<!--.*?-->\s*)*<svg[\s>]",
    re.IGNORECASE | re.DOTALL,
)


def _parece_svg(raw: bytes) -> bool:
    return bool(_SVG_INICIO.match(raw))


def tipo_do_simbolo(raw: bytes) -> str | None:
    """PNG, JPG ou SVG pelos primeiros bytes; SVG só se começar como SVG, for UTF-8 e não tiver nada
    da lista de _SVG_PROIBIDO. None = recusado."""
    for magic, mime in _MAGIC_SIMBOLO:
        if raw.startswith(magic):
            return mime
    if not _parece_svg(raw) or _SVG_PROIBIDO.search(raw):
        return None
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    return "image/svg+xml"


class PlataformaOut(BaseModel):
    codigo: str
    nome: str
    ordem: int
    simbolo: str = ""


class PlataformaIn(BaseModel):
    nome: str


class MoverIn(BaseModel):
    direcao: Literal["subir", "descer"]


class UsoOut(BaseModel):
    contas: int
    empresas: int
    celulares: int
    pedidos: int
    bloqueia: bool
    mensagem: str | None = None


def _out(p: Plataforma) -> PlataformaOut:
    return PlataformaOut(
        codigo=p.codigo,
        nome=p.nome,
        ordem=p.ordem,
        simbolo=svc.endereco_do_simbolo(p.codigo, p.simbolo_mime, p.simbolo_em),
    )


def _repetido() -> HTTPException:
    return HTTPException(
        status.HTTP_409_CONFLICT,
        detail={"code": "nome_repetido", "mensagem": "Já existe uma plataforma com esse nome."},
    )


async def _obter(session: AsyncSession, codigo: str, *, travar: bool = False) -> Plataforma:
    stmt = select(Plataforma).where(Plataforma.codigo == codigo)
    if travar:
        stmt = stmt.with_for_update()
    p = (await session.execute(stmt)).scalar_one_or_none()
    if p is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail={"code": "plataforma_nao_encontrada", "mensagem": "Plataforma não encontrada."},
        )
    return p


def _mensagem_uso(p: Plataforma, uso: svc.UsoPlataforma) -> str:
    return f"A plataforma {p.nome} está em uso em {uso.texto()}: não pode ser excluída."


@router.get("", response_model=list[PlataformaOut])
async def listar(
    _user: Annotated[User, Depends(require_active_user)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[PlataformaOut]:
    return [PlataformaOut(**p) for p in await svc.plataformas_do_cadastro(session)]


@router.post("", response_model=PlataformaOut, status_code=status.HTTP_201_CREATED)
async def incluir(
    body: PlataformaIn,
    _admin: Annotated[User, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> PlataformaOut:
    nome = svc.conferir_nome(body.nome)
    codigo = svc.codigo_do_nome(nome)
    if not codigo:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "nome_sem_codigo",
                "mensagem": "O nome precisa ter letras ou números (o código sai dele).",
            },
        )
    # "mercadolivre" é apelido do ml: não vira outra plataforma.
    if codigo in svc.APELIDOS or await session.get(Plataforma, codigo) is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": "codigo_repetido",
                "mensagem": f"Já existe uma plataforma com o código {svc.APELIDOS.get(codigo, codigo)}.",
            },
        )
    if await svc.nome_repetido(session, nome):
        raise _repetido()
    ultima = (await session.execute(select(func.max(Plataforma.ordem)))).scalar() or 0
    p = Plataforma(codigo=codigo, nome=nome, ordem=ultima + 1)
    session.add(p)
    try:
        await session.flush()
        await svc.aceitar_codigo_nos_enums(session, codigo)
        await svc.liberar_nas_empresas(session, codigo)
        await session.commit()
    except IntegrityError as e:
        await session.rollback()
        if is_unique_violation(e):
            raise _repetido() from e
        raise
    await session.refresh(p)
    return _out(p)


@router.patch("/{codigo}", response_model=PlataformaOut)
async def renomear(
    codigo: str,
    body: PlataformaIn,
    _admin: Annotated[User, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> PlataformaOut:
    p = await _obter(session, codigo, travar=True)
    nome = svc.conferir_nome(body.nome)
    if nome == p.nome:
        return _out(p)
    if await svc.nome_repetido(session, nome, menos=p.codigo):
        raise _repetido()
    p.nome = nome
    try:
        await session.commit()
    except IntegrityError as e:
        await session.rollback()
        if is_unique_violation(e):
            raise _repetido() from e
        raise
    await session.refresh(p)
    return _out(p)


@router.post("/{codigo}/mover", response_model=list[PlataformaOut])
async def mover(
    codigo: str,
    body: MoverIn,
    _admin: Annotated[User, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[PlataformaOut]:
    """Troca a ordem com a vizinha de cima (subir) ou de baixo (descer); na ponta, nada muda.
    Devolve a lista inteira na ordem nova."""
    todas = list(
        (
            await session.execute(
                select(Plataforma).order_by(Plataforma.ordem, Plataforma.codigo).with_for_update()
            )
        ).scalars()
    )
    pos = next((i for i, p in enumerate(todas) if p.codigo == codigo), None)
    if pos is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail={"code": "plataforma_nao_encontrada", "mensagem": "Plataforma não encontrada."},
        )
    alvo = pos - 1 if body.direcao == "subir" else pos + 1
    if 0 <= alvo < len(todas):
        todas[pos], todas[alvo] = todas[alvo], todas[pos]
        # Renumera 1..N na ordem nova (corrige também ordens repetidas).
        for i, p in enumerate(todas, 1):
            if p.ordem != i:
                p.ordem = i
        await session.commit()
    return [PlataformaOut(**p) for p in await svc.plataformas_do_cadastro(session)]


@router.get("/{codigo}/uso", response_model=UsoOut)
async def uso(
    codigo: str,
    _admin: Annotated[User, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> UsoOut:
    """Para a lixeira avisar antes: quem usa e se a exclusão é barrada."""
    p = await _obter(session, codigo)
    u = await svc.uso_da_plataforma(session, p.codigo)
    return UsoOut(
        contas=u.contas,
        empresas=u.empresas,
        celulares=u.celulares,
        pedidos=u.pedidos,
        bloqueia=u.em_uso,
        mensagem=_mensagem_uso(p, u) if u.em_uso else None,
    )


async def _excluir(session: AsyncSession, codigo: str) -> None:
    """Trava a linha, confere o uso e apaga (só descarrega; quem chama faz o commit)."""
    p = await _obter(session, codigo, travar=True)
    u = await svc.uso_da_plataforma(session, p.codigo)
    if u.em_uso:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": "plataforma_em_uso",
                "mensagem": _mensagem_uso(p, u),
                "contas": u.contas,
                "empresas": u.empresas,
                "celulares": u.celulares,
                "pedidos": u.pedidos,
            },
        )
    await session.delete(p)
    await session.flush()


# ---------------------------------------------------------------- símbolo (M-783)


@router.get("/{codigo}/simbolo")
async def ver_simbolo(
    codigo: str,
    _user: Annotated[User, Depends(require_active_user)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    p = (
        await session.execute(
            select(Plataforma.simbolo, Plataforma.simbolo_mime).where(Plataforma.codigo == codigo)
        )
    ).one_or_none()
    if p is None or not p.simbolo or not p.simbolo_mime:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail={"code": "sem_simbolo", "mensagem": "Esta plataforma não tem símbolo enviado."},
        )
    # O endereço muda a cada troca (?v=), então pode guardar por um dia. nosniff + sandbox: nem um
    # SVG aberto direto no navegador roda alguma coisa.
    return Response(
        content=p.simbolo,
        media_type=p.simbolo_mime,
        headers={
            "Cache-Control": "private, max-age=86400",
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": "inline",
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox",
        },
    )


@router.put("/{codigo}/simbolo", response_model=PlataformaOut)
async def trocar_simbolo(
    codigo: str,
    file: Annotated[UploadFile, File(...)],
    admin: Annotated[User, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> PlataformaOut:
    p = await _obter(session, codigo, travar=True)
    raw = await file.read(SIMBOLO_MAX_BYTES + 1)
    if len(raw) > SIMBOLO_MAX_BYTES:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE,
            detail={
                "code": "simbolo_grande",
                "mensagem": "A imagem passa de 200 KB. Envie uma menor.",
            },
        )
    mime = tipo_do_simbolo(raw) if raw else None
    if mime is None and raw and _parece_svg(raw):
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail={
                "code": "simbolo_svg",
                "mensagem": "Este SVG tem partes que o sistema não aceita (script, link para fora "
                "ou código embutido). Exporte de novo como SVG simples ou envie em PNG.",
            },
        )
    if mime is None:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail={"code": "simbolo_tipo", "mensagem": "Envie uma imagem PNG, JPG ou SVG."},
        )
    p.simbolo = raw
    p.simbolo_mime = mime
    p.simbolo_em = datetime.now(UTC)
    await session.commit()
    await session.refresh(p)
    logger.info(
        "plataforma_simbolo_trocado",
        codigo=codigo,
        mime=mime,
        bytes=len(raw),
        user_id=str(admin.id),
    )
    return _out(p)


@router.delete("/{codigo}/simbolo", response_model=PlataformaOut)
async def tirar_simbolo(
    codigo: str,
    admin: Annotated[User, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> PlataformaOut:
    p = await _obter(session, codigo, travar=True)
    p.simbolo = None
    p.simbolo_mime = None
    p.simbolo_em = datetime.now(UTC)
    await session.commit()
    await session.refresh(p)
    logger.info("plataforma_simbolo_tirado", codigo=codigo, user_id=str(admin.id))
    return _out(p)


@router.delete("/{codigo}", status_code=status.HTTP_204_NO_CONTENT)
async def excluir(
    codigo: str,
    _admin: Annotated[User, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    await _excluir(session, codigo)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/excluir-varios")
async def excluir_varios(
    body: LoteIn,
    _admin: Annotated[User, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict:
    """As marcadas (os códigos), cada uma pela MESMA trava do DELETE de uma só: em uso não sai (o
    motivo diz onde); as outras saem. Com `so_conferir`, só o detalhe de cada uma (nada sai)."""

    async def conferir_um(id_: str) -> str:
        p = await _obter(session, str(id_))
        u = await svc.uso_da_plataforma(session, p.codigo)
        return f"em uso em {u.texto()}" if u.em_uso else "sem uso"

    async def fazer_um(id_: str) -> None:
        await _excluir(session, str(id_))

    async def nomes(ids: list[str]) -> dict[str, str]:
        linhas = (
            await session.execute(
                select(Plataforma.codigo, Plataforma.nome).where(
                    Plataforma.codigo.in_([str(i) for i in ids])
                )
            )
        ).all()
        return {c: n for c, n in linhas}

    return await responder_lote(
        body, fazer_um=fazer_um, conferir_um=conferir_um, sessao=session, nomes=nomes
    )
