"""Cadastros › Marcas — CRUD, logo e senha do registro (15/09/2026).

Recurso de permissão `marcas` (view/edit/delete). A senha do registro
(`senha_enc`) nunca sai na listagem: `has_senha` diz se existe e
GET /{id}/senha (edit) devolve o valor sob demanda, com log de quem pediu —
mesmo desenho do nf_faturador e do store_info. A senha das redes/SAC
(`sac_senha_enc`) tem UM dono: a aba Redes Sociais (routers/redes_sociais.py,
gate redes_sociais:edit) — aqui ela só aparece como `has_sac_senha`. O logo
(bytes no banco) alimenta a assinatura dos e-mails (services/email_marca.py)
e é servido pra quem vê qualquer uma das três abas.
"""

from typing import Annotated
from uuid import UUID

import structlog
from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from app.db import get_session, is_unique_violation
from app.deps.auth import require_permission, require_permission_any
from app.models import Company, Marca, MarcaEmail, MarcaEmailPadrao, RedeSocial, User
from app.schemas.marcas import (
    EmailCaixaOut,
    EmpresaRef,
    MarcaCreate,
    MarcaOut,
    MarcaPatch,
    SenhaOut,
)
from app.schemas.segments import _slugify
from app.security.cipher import decrypt, encrypt
from app.services import marca_listas
from app.services.atendimento import zap_foto
from app.services.excluir_varios import LoteIn, responder_lote

logger = structlog.get_logger()
router = APIRouter(prefix="/api/marcas", tags=["marcas"])

# M-152: `classes_inpi` é NOT NULL — null no PATCH = "não mexe" ([] é que limpa).
_NAO_NULOS = ("nome", "slug", "inpi_status", "ativo", "classes_inpi")

# Logo: ≤ 1 MB no upload, tipo pelos MAGIC BYTES (o content-type do upload é
# do cliente). Só png/jpeg/gif: WebP não abre no Outlook desktop e SVG viraria
# HTML. Depois de reduzido (≤ 480 px de largura, PyMuPDF) tem que caber em
# LOGO_MAX_GUARDADO — ele vai em base64 dentro de cada e-mail/assinatura.
LOGO_MAX_BYTES = 1_048_576
LOGO_MAX_GUARDADO = 300 * 1024
LOGO_MAX_LARGURA = 480
_MAGIC = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
)

_view = require_permission("marcas", "view")
_edit = require_permission("marcas", "edit")
_delete = require_permission("marcas", "delete")
# Miniatura do logo aparece nos grids das três abas.
_view_logo = require_permission_any(("marcas", "redes_sociais", "email_padroes"), "view")


def marca_out(
    m: Marca, razao_social: str | None = None, caixas: dict[str, str] | None = None
) -> MarcaOut:
    out = MarcaOut.model_validate(m)
    out.has_senha = bool(m.senha_enc)
    out.has_sac_senha = bool(m.sac_senha_enc)
    out.has_logo = bool(m.logo_mime)
    out.empresa_razao_social = razao_social
    # M-855: as listas (sempre com o sac_email e as caixas SAC/Admin) e o logo da tela.
    cx = caixas or {}
    out.emails = marca_listas.emails_da_marca(m, cx)
    out.emails_caixa = [EmailCaixaOut(**e) for e in marca_listas.emails_caixa(m, cx)]
    out.dominios = marca_listas.normalizar_lista(list(m.dominios or []))
    out.logo_url, out.logo_fundo = marca_listas.logo_da_tela(m)
    return out


async def _out(session: AsyncSession, m: Marca) -> MarcaOut:
    caixas = await marca_listas.caixas_por_marca(session, [m.id])
    return marca_out(m, await _razao_social(session, m.company_id), caixas.get(m.id, {}))


async def _razao_social(session: AsyncSession, company_id: UUID | None) -> str | None:
    if company_id is None:
        return None
    return (
        await session.execute(select(Company.razao_social).where(Company.id == company_id))
    ).scalar_one_or_none()


async def _get_or_404(session: AsyncSession, marca_id: UUID) -> Marca:
    m = (await session.execute(select(Marca).where(Marca.id == marca_id))).scalar_one_or_none()
    if m is None:
        raise HTTPException(404, detail={"code": "marca_not_found"})
    return m


async def _company_or_404(session: AsyncSession, company_id: UUID) -> None:
    ok = (
        await session.execute(select(Company.id).where(Company.id == company_id))
    ).scalar_one_or_none()
    if ok is None:
        raise HTTPException(404, detail={"code": "company_not_found"})


async def _slug_em_uso(session: AsyncSession, slug: str, *, exceto: UUID | None = None) -> bool:
    stmt = select(Marca.id).where(Marca.slug == slug)
    if exceto is not None:
        stmt = stmt.where(Marca.id != exceto)
    return (await session.execute(stmt)).scalar_one_or_none() is not None


def _tipo_imagem(raw: bytes) -> str | None:
    for magic, mime in _MAGIC:
        if raw.startswith(magic):
            return mime
    return None


def _reduzir_logo(raw: bytes, mime: str) -> tuple[bytes, str]:
    """Encolhe o logo pra ≤ LOGO_MAX_LARGURA px (metade a cada passo) e
    reencoda em PNG. Se o PyMuPDF não decodificar (GIF animado etc.), devolve
    o original — o teto LOGO_MAX_GUARDADO ainda vale."""
    try:
        import fitz  # PyMuPDF (já é dependência: certificações em PDF)

        pix = fitz.Pixmap(raw)
        if pix.width <= LOGO_MAX_LARGURA:
            return raw, mime
        while pix.width > LOGO_MAX_LARGURA:
            pix.shrink(1)
        return pix.tobytes("png"), "image/png"
    except Exception:  # noqa: BLE001 — imagem exótica: guarda como veio
        return raw, mime


def _revela(valor_enc: str | None, *, log_evento: str, **log_kw: str) -> SenhaOut:
    if not valor_enc:
        return SenhaOut(senha="")
    try:
        senha = decrypt(valor_enc)
    except Exception as e:
        # Chave rotacionada ou blob corrompido: não deixa virar traceback
        # com bytes no log/Sentry.
        logger.error(f"{log_evento}_decrypt_failed", **log_kw)
        raise HTTPException(500, detail={"code": "decrypt_failed"}) from e
    logger.info(log_evento, **log_kw)
    return SenhaOut(senha=senha)


@router.get("", response_model=list[MarcaOut])
async def list_marcas(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_view)],
    search: str | None = Query(None),
    ativo: bool | None = Query(None),
) -> list[MarcaOut]:
    stmt = select(Marca, Company.razao_social).outerjoin(Company, Company.id == Marca.company_id)
    if search:
        termo = search.strip()
        like = f"%{termo.lower()}%"
        filtros = [
            Marca.nome.ilike(like),
            Marca.slug.ilike(like),
            Marca.dominio_br.ilike(like),
            Marca.dominio.ilike(like),
            # O texto antigo da Classe (M-152: guardado, fora da tela) continua sendo achado.
            Marca.classe.ilike(like),
            # M-855: a lista de domínios e a de e-mails também são achadas.
            func.array_to_string(Marca.dominios, " ").ilike(like),
            func.array_to_string(Marca.emails, " ").ilike(like),
        ]
        # M-152: pelo número INTEIRO da classe do INPI ("18" acha quem tem a 18; "1" não acha
        # ninguém pela 18).
        if termo.isdecimal() and len(termo) <= 3:
            filtros.append(Marca.classes_inpi.any(int(termo)))
        stmt = stmt.where(or_(*filtros))
    if ativo is not None:
        stmt = stmt.where(Marca.ativo == ativo)
    rows = (await session.execute(stmt.order_by(Marca.nome))).all()
    caixas = await marca_listas.caixas_por_marca(session, [m.id for m, _r in rows])
    return [marca_out(m, razao, caixas.get(m.id, {})) for m, razao in rows]


@router.get("/empresas", response_model=list[EmpresaRef])
async def list_empresas_para_marca(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_view)],
) -> list[EmpresaRef]:
    """Empresas pro select "Empresa da assinatura" do modal de Marcas — sob
    `marcas:view`, pra não exigir `empresa:view` de quem cadastra marca."""
    rows = (await session.execute(select(Company).order_by(Company.apelido))).scalars().all()
    return [EmpresaRef.model_validate(c) for c in rows]


@router.get("/{marca_id}", response_model=MarcaOut)
async def get_marca(
    marca_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_view)],
) -> MarcaOut:
    m = await _get_or_404(session, marca_id)
    return await _out(session, m)


@router.post("", response_model=MarcaOut, status_code=status.HTTP_201_CREATED)
async def create_marca(
    body: MarcaCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_edit)],
) -> MarcaOut:
    slug = body.slug or _slugify(body.nome)
    if not slug:
        raise HTTPException(400, detail={"code": "slug_invalid"})
    if await _slug_em_uso(session, slug):
        raise HTTPException(409, detail={"code": "marca_slug_conflict"})
    if body.company_id is not None:
        await _company_or_404(session, body.company_id)
    data = body.model_dump(exclude={"senha", "slug"})
    m = Marca(slug=slug, senha_enc=encrypt(body.senha) if body.senha else None, **data)
    session.add(m)
    try:
        await session.commit()
    except IntegrityError as e:
        await session.rollback()
        if not is_unique_violation(e):
            raise
        raise HTTPException(409, detail={"code": "marca_slug_conflict"}) from e
    await session.refresh(m)
    logger.info("marca_created", marca_id=str(m.id), slug=m.slug)
    return await _out(session, m)


@router.patch("/{marca_id}", response_model=MarcaOut)
async def patch_marca(
    marca_id: UUID,
    body: MarcaPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_edit)],
) -> MarcaOut:
    m = await _get_or_404(session, marca_id)
    data = body.model_dump(exclude_unset=True)
    if "senha" in data:
        # Ausente = mantém; ""/null = limpa; texto = cifra (schemas/marcas.py).
        pwd = data.pop("senha")
        m.senha_enc = encrypt(pwd) if pwd else None
    for k in _NAO_NULOS:
        # Colunas NOT NULL: null no body = "não mexe" (slug: renomear a marca
        # não troca o slug sozinho — ele é a chave estável pras outras telas).
        if k in data and data[k] is None:
            data.pop(k)
    if "slug" in data and await _slug_em_uso(session, data["slug"], exceto=m.id):
        raise HTTPException(409, detail={"code": "marca_slug_conflict"})
    if data.get("company_id") is not None:
        await _company_or_404(session, data["company_id"])
    # M-855: null = não mexe na flag nem nas listas (as colunas são NOT NULL).
    for k in ("atendimento_sites", "emails", "dominios"):
        if k in data and data[k] is None:
            data.pop(k)
    if "emails" in data:
        caixas = (await marca_listas.caixas_por_marca(session, [m.id])).get(m.id, {})
        faltam = marca_listas.faltando_na_lista(m, caixas, data["emails"])
        if faltam:
            raise HTTPException(
                409,
                detail={
                    "code": "email_da_caixa",
                    "mensagem": f"{faltam[0]} não sai da lista: é a caixa SAC/Admin da marca "
                    "(troque-a no Editar da caixa).",
                },
            )
    for k, v in data.items():
        setattr(m, k, v)
    try:
        await session.commit()
    except IntegrityError as e:
        await session.rollback()
        if not is_unique_violation(e):
            raise
        raise HTTPException(409, detail={"code": "marca_slug_conflict"}) from e
    await session.refresh(m)
    return await _out(session, m)


async def _excluir_marca(session: AsyncSession, m: Marca) -> None:
    """A exclusão de UMA marca, a do DELETE de hoje e a de cada marcada (M-556). As redes sociais
    (com usuário e senha), os e-mails e os padrões de e-mail da marca vão junto — e o que mais o
    banco cascateia (FK ON DELETE CASCADE). Quem chama faz o commit."""
    await session.delete(m)
    await session.flush()


@router.delete("/{marca_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_marca(
    marca_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_delete)],
) -> None:
    m = await _get_or_404(session, marca_id)
    # As redes sociais e os padrões de e-mail da marca vão junto (FK CASCADE).
    await _excluir_marca(session, m)
    await session.commit()
    logger.info("marca_deleted", marca_id=str(marca_id))
    return None


# ============================================================ as marcadas (M-556)
# M-556 (Harry 06/12/2026, pedido do dono; regra 18, a peça da M-550 —
# app/services/excluir_varios.py): a tela Marcas exclui, inativa e ativa as marcas MARCADAS de uma
# vez. Cada marca passa pela mesma conferência da ação de uma marca de hoje: a permissão (excluir =
# `marcas:delete`, como a lixeira; inativar e ativar = `marcas:edit`, como o botão da coluna Ativo),
# a marca existir e os mesmos efeitos (a exclusão leva junto as redes sociais e os padrões de
# e-mail; inativar grava `ativo = false` fixo, nunca alterna). O Histórico fica onde a ação de hoje
# já fica (o gatilho das tabelas, por marca). A marca que já não existe (excluída em outra aba)
# conta como feita, com a nota; a que já estava no estado pedido não muda e conta como feita, com
# "já estava inativa"/"já estava ativa". Só a recusada (erro no meio) segue marcada na tela.

NOTA_NAO_ENCONTRADA = "não encontrada (já tinha sido excluída)"
NOTA_JA_INATIVA = "já estava inativa"
NOTA_JA_ATIVA = "já estava ativa"
MOTIVO_NAO_ENCONTRADA = "Marca não encontrada (já tinha sido excluída)."


async def _marca_do_lote(session: AsyncSession, id_: str) -> Marca | None:
    """A marca de um id da tela; o que não é UUID não existe."""
    try:
        marca_id = UUID(str(id_))
    except (ValueError, TypeError, AttributeError):
        return None
    return (await session.execute(select(Marca).where(Marca.id == marca_id))).scalar_one_or_none()


def _nomes_das_marcas(session: AsyncSession):
    async def nomes(ids: list[str]) -> dict[str, str]:
        uuids = []
        for i in ids:
            try:
                uuids.append(UUID(str(i)))
            except (ValueError, TypeError, AttributeError):
                continue
        if not uuids:
            return {}
        rows = (
            await session.execute(select(Marca.id, Marca.nome).where(Marca.id.in_(uuids)))
        ).all()
        return {str(i): n for i, n in rows}

    return nomes


def _quantos(n: int, um: str, varios: str, nenhum: str) -> str:
    if not n:
        return nenhum
    return f"{n:,}".replace(",", ".") + f" {um if n == 1 else varios}"


async def _levados_na_exclusao(session: AsyncSession, marca_id: UUID) -> str:
    """O que a exclusão leva junto da marca, para a janela: as redes sociais (todas as linhas da
    marca em Redes sociais) e os padrões de e-mail (os endereços de "E-mails das marcas" e os
    modelos de e-mail da marca). Só lê."""

    async def conta(modelo) -> int:
        return int(
            (
                await session.execute(
                    select(func.count()).select_from(modelo).where(modelo.marca_id == marca_id)
                )
            ).scalar_one()
        )

    redes = await conta(RedeSocial)
    padroes = await conta(MarcaEmail) + await conta(MarcaEmailPadrao)
    return ", ".join(
        (
            _quantos(redes, "rede social", "redes sociais", "nenhuma rede social"),
            _quantos(padroes, "padrão de e-mail", "padrões de e-mail", "nenhum padrão de e-mail"),
        )
    )


@router.post("/excluir-varios")
async def excluir_varias_marcas(
    body: LoteIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_delete)],
) -> dict:
    """Exclui as marcas marcadas, cada uma pela exclusão de hoje. No "só conferir" (a janela),
    o detalhe de cada uma: quantas redes sociais e padrões de e-mail ela leva."""

    async def conferir_um(id_: str) -> str:
        m = await _marca_do_lote(session, id_)
        if m is None:
            raise HTTPException(
                404, detail={"code": "marca_not_found", "mensagem": MOTIVO_NAO_ENCONTRADA}
            )
        return await _levados_na_exclusao(session, m.id)

    async def fazer_um(id_: str) -> str | None:
        m = await _marca_do_lote(session, id_)
        if m is None:
            return NOTA_NAO_ENCONTRADA
        await _excluir_marca(session, m)
        return None

    r = await responder_lote(
        body,
        fazer_um=fazer_um,
        conferir_um=conferir_um,
        sessao=session,
        nomes=_nomes_das_marcas(session),
    )
    if not body.so_conferir and r.get("excluidos"):
        logger.info("marcas_deleted", marca_ids=r["excluidos"])
    return r


async def _gravar_ativo_varias(body: LoteIn, session: AsyncSession, *, ativo: bool) -> dict:
    """Inativar (ativo=False) ou ativar (ativo=True) as marcadas: grava o estado pedido, fixo —
    a que já estava nele não muda e volta com a nota."""

    async def fazer_um(id_: str) -> str | None:
        m = await _marca_do_lote(session, id_)
        if m is None:
            return NOTA_NAO_ENCONTRADA
        if m.ativo == ativo:
            return NOTA_JA_ATIVA if ativo else NOTA_JA_INATIVA
        m.ativo = ativo
        await session.flush()
        return None

    # Sem `conferir_um`: a janela do Inativar/Ativar não tem detalhe; o "só conferir" é recusado
    # sem ler nem gravar nada.
    return await responder_lote(
        body,
        fazer_um=fazer_um,
        sessao=session,
        nomes=_nomes_das_marcas(session),
        chave="ativados" if ativo else "inativados",
    )


@router.post("/inativar-varios")
async def inativar_varias_marcas(
    body: LoteIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_edit)],
) -> dict:
    return await _gravar_ativo_varias(body, session, ativo=False)


@router.post("/ativar-varios")
async def ativar_varias_marcas(
    body: LoteIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_edit)],
) -> dict:
    return await _gravar_ativo_varias(body, session, ativo=True)


@router.get("/{marca_id}/senha", response_model=SenhaOut)
async def reveal_marca_senha(
    marca_id: UUID,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_edit)],
) -> SenhaOut:
    """Senha do registro (aba `marcas`) descriptografada sob demanda (só quem
    tem edit). "" quando não há. Resposta sem cache e com log de quem revelou."""
    m = await _get_or_404(session, marca_id)
    response.headers["Cache-Control"] = "no-store"
    return _revela(
        m.senha_enc, log_evento="marca_senha_revelada", user_id=str(user.id), marca_id=str(marca_id)
    )


# ============================================================================ logo


@router.get("/{marca_id}/logo")
async def get_marca_logo(
    marca_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_view_logo)],
) -> Response:
    m = (
        await session.execute(
            select(Marca).options(undefer(Marca.logo)).where(Marca.id == marca_id)
        )
    ).scalar_one_or_none()
    if m is None:
        raise HTTPException(404, detail={"code": "marca_not_found"})
    if not m.logo or not m.logo_mime:
        raise HTTPException(404, detail={"code": "marca_sem_logo"})
    # nosniff + inline: um GIF/PNG "poliglota" nunca vira HTML no navegador.
    return Response(
        content=m.logo,
        media_type=m.logo_mime,
        headers={
            "Cache-Control": "private, max-age=300",
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": "inline",
        },
    )


@router.put("/{marca_id}/logo", response_model=MarcaOut)
@router.post("/{marca_id}/logo", response_model=MarcaOut)  # M-855: o "Trocar" (igual ao PUT)
async def put_marca_logo(
    marca_id: UUID,
    file: Annotated[UploadFile, File(...)],
    session: Annotated[AsyncSession, Depends(get_session)],
    background: BackgroundTasks,
    _u: Annotated[User, Depends(_edit)],
) -> MarcaOut:
    """Sobe/troca o logo (png/jpeg/webp/gif, ≤ 1 MB). O tipo vem dos magic
    bytes, não do content-type do navegador; SVG não entra (vira HTML)."""
    m = await _get_or_404(session, marca_id)
    raw = await file.read(LOGO_MAX_BYTES + 1)
    if len(raw) > LOGO_MAX_BYTES:
        raise HTTPException(413, detail={"code": "logo_too_large"})
    mime = _tipo_imagem(raw)
    if not raw or mime is None:
        raise HTTPException(415, detail={"code": "logo_tipo_invalido"})
    raw, mime = _reduzir_logo(raw, mime)
    if len(raw) > LOGO_MAX_GUARDADO:
        raise HTTPException(413, detail={"code": "logo_too_large"})
    m.logo = raw
    m.logo_mime = mime
    await session.commit()
    await session.refresh(m)
    logger.info("marca_logo_atualizado", marca_id=str(marca_id), mime=mime, bytes=len(raw))
    # M-861: o fone da marca é número ligado → a foto do perfil vai sozinha depois da resposta.
    if zap_foto.ligado():
        linha_id = await zap_foto.linha_da_marca(session, m)
        if linha_id is not None:
            background.add_task(zap_foto.enviar_em_segundo_plano, linha_id)
    return await _out(session, m)


@router.delete("/{marca_id}/logo", response_model=MarcaOut)
async def delete_marca_logo(
    marca_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_edit)],
) -> MarcaOut:
    m = await _get_or_404(session, marca_id)
    m.logo = None
    m.logo_mime = None
    await session.commit()
    await session.refresh(m)
    logger.info("marca_logo_removido", marca_id=str(marca_id))
    return await _out(session, m)
