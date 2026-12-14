"""A foto do perfil do WhatsApp Business na Meta (M-861, Harry 13/12/2026; Prévia 152).

O símbolo do número do Zap (o "Trocar" da coluna Símbolo) vira a foto do perfil daquele número na
Meta; no número de marca (o `sac_fone` dela: 0710 charlots, 7003 uranyx, 0005 locagil, 0970 7buyers)
a imagem é o LOGO PRÓPRIO da marca. Sem imagem própria: "Sem símbolo", nada vai.

- Só número ligado à Meta (o que tem o botão Testar conexão); o resto ("—") nunca chama a Meta.
- Chave `zap_foto_perfil_ativo` (ZAP_FOTO_PERFIL_ATIVO), DESLIGADA ao subir: desligada, nada chama a
  Meta e a coluna mostra "Desligado".
- A imagem: o desenho inteiro, centralizado, num quadrado 640×640 de fundo branco (transparente vira
  branco), PNG; cabe no círculo que a Meta corta (sem cortar nem esticar).
- O envio: o mesmo token, número e App da Meta do Testar conexão — o upload da Meta
  (`/{app-id}/uploads` → "h") e `/{pnid}/whatsapp_business_profile` só com o
  `profile_picture_handle` (descrição, site e e-mail do perfil ficam).
- Quando: no "Reenviar" (administrador) e, sozinho, depois de gravar um Trocar do símbolo de número
  ligado ou do logo de marca cujo fone é número ligado. Tirar, mudar a Conta ou o Fone não envia.
- O resultado fica na linha do número (`atendimento_zap_linhas.foto_*`): enviada (com a hora), erro
  (com a frase), enviando. Erro da Meta não trava nada: o Trocar já gravou no DaVinci.
- Dois cliques: só um envio (a linha vira "enviando" por um UPDATE condicional antes de chamar).
"""

from __future__ import annotations

import asyncio
import hashlib
import math
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import db as _db
from app.config import get_settings
from app.models import AtendimentoZapNumero, Marca
from app.models.atendimento_zap_linha import (
    FOTO_ENVIADA,
    FOTO_ENVIANDO,
    FOTO_ERRO,
    AtendimentoZapLinha,
)
from app.services.atendimento import zap_api, zap_cadastro, zap_linhas

logger = structlog.get_logger()

LADO = 640
# O desenho cabe no círculo inscrito (raio 320) com folga: a diagonal dele ≤ 92% do diâmetro.
_DIAGONAL = 2 * (LADO / 2) * 0.92
MAX_BYTES = 5 * 1024 * 1024
# "Enviando" que passou disso (o processo caiu no meio) não segura o próximo envio.
ENVIANDO_VALE = timedelta(minutes=5)

SEM_PERMISSAO = "Erro: sem permissão na Meta"
SEM_APP = "Erro: número sem App da Meta"
NAO_CONFIRMOU = "Erro: a Meta não confirmou a foto"
# Os códigos de "permissão" da Graph (token sem o whatsapp_business_management).
_CODIGOS_PERMISSAO = {3, 10, 200, 294}


def ligado() -> bool:
    """A chave da foto E a do cadastro do Zap (o que fala com a Meta pelo cadastro exige ela)."""
    return bool(get_settings().zap_foto_perfil_ativo) and zap_cadastro.cadastro_ligado()


# ---------------------------------------------------------------- a imagem


def caixa(largura: float, altura: float) -> tuple[float, float, float, float]:
    """O retângulo (x0, y0, x1, y1) do desenho no quadrado: proporção mantida, centralizado, a
    diagonal dentro do círculo. PURA."""
    largura, altura = max(float(largura), 1.0), max(float(altura), 1.0)
    a = largura / altura
    h = _DIAGONAL / math.sqrt(a * a + 1)
    w = h * a
    x0, y0 = (LADO - w) / 2, (LADO - h) / 2
    return x0, y0, x0 + w, y0 + h


def preparar(raw: bytes, mime: str) -> bytes:
    """PNG/JPG/GIF/SVG → PNG 640×640, fundo branco, o desenho inteiro no meio. Pelo PyMuPDF
    (já é dependência). Imagem que não abre: ValueError. WebP o PyMuPDF não lê: frase própria."""
    import fitz  # PyMuPDF

    if mime == "image/webp":
        raise ValueError("WebP não vai para a Meta: troque por PNG ou JPG")

    try:
        doc = fitz.open()
        page = doc.new_page(width=LADO, height=LADO)
        if mime == "image/svg+xml":
            svg = fitz.open(stream=raw, filetype="svg")
            pdf = fitz.open("pdf", svg.convert_to_pdf())
            r = pdf[0].rect
            page.show_pdf_page(fitz.Rect(*caixa(r.width, r.height)), pdf, 0)
        else:
            pix = fitz.Pixmap(raw)
            page.insert_image(fitz.Rect(*caixa(pix.width, pix.height)), stream=raw)
        png = page.get_pixmap(alpha=False).tobytes("png")
    except Exception as exc:  # noqa: BLE001 — qualquer imagem que o PyMuPDF não lê
        raise ValueError("a imagem não abriu") from exc
    if len(png) > MAX_BYTES:
        raise ValueError("a imagem passou de 5 MB")
    return png


# ---------------------------------------------------------------- o estado da coluna


def estado(
    linha: AtendimentoZapLinha,
    *,
    tem_meta: bool,
    tem_imagem: bool,
    imagem_em: datetime | None = None,
    agora: datetime | None = None,
) -> dict[str, Any]:
    """{estado, em, mensagem} da coluna "Foto no WhatsApp". PURA.

    sem_meta ("—") · desligado · enviando · sem_simbolo · erro · enviada · nao_enviada (ligado, com
    imagem, nunca enviado: "—" e o Reenviar)."""
    agora = agora or datetime.now(UTC)
    if not tem_meta:
        return {"estado": "sem_meta", "em": None, "mensagem": None}
    if not ligado():
        return {"estado": "desligado", "em": None, "mensagem": None}
    if linha.foto_status == FOTO_ENVIANDO and _enviando_vale(linha, agora):
        return {"estado": "enviando", "em": linha.foto_tentativa_em, "mensagem": None}
    if not tem_imagem:
        return {"estado": "sem_simbolo", "em": None, "mensagem": None}
    if linha.foto_status == FOTO_ERRO:
        return {"estado": "erro", "em": linha.foto_tentativa_em, "mensagem": linha.foto_mensagem}
    if linha.foto_status == FOTO_ENVIADA and linha.foto_enviada_em is not None:
        # A imagem trocou depois do envio (ex.: com a chave desligada): a Meta está com a velha.
        tentativa = linha.foto_tentativa_em or linha.foto_enviada_em
        if imagem_em is None or imagem_em <= tentativa:
            return {"estado": "enviada", "em": linha.foto_enviada_em, "mensagem": None}
    return {"estado": "nao_enviada", "em": None, "mensagem": None}


def _enviando_vale(linha: AtendimentoZapLinha, agora: datetime) -> bool:
    quando = linha.foto_tentativa_em
    return quando is not None and agora - quando < ENVIANDO_VALE


# ---------------------------------------------------------------- o envio


async def numero_ligado(
    session: AsyncSession, linha: AtendimentoZapLinha
) -> AtendimentoZapNumero | None:
    for n in (await session.execute(select(AtendimentoZapNumero))).scalars():
        if zap_linhas.digitos(n.display_phone_number) == linha.telefone:
            return n
    return None


async def imagem(session: AsyncSession, linha: AtendimentoZapLinha) -> tuple[bytes, str] | None:
    """A imagem que vai: o logo próprio da marca (número de marca) ou o símbolo do número."""
    marca = await zap_linhas.numero_de_marca(session, linha)
    if marca is not None:
        if not marca.logo_mime:
            return None
        raw = await session.scalar(select(Marca.logo).where(Marca.id == marca.id))
        return (bytes(raw), marca.logo_mime) if raw else None
    if not linha.simbolo_mime:
        return None
    raw = await session.scalar(
        select(AtendimentoZapLinha.simbolo).where(AtendimentoZapLinha.id == linha.id)
    )
    return (bytes(raw), linha.simbolo_mime) if raw else None


def frase_do_erro(exc: zap_api.ZapApiErro) -> str:
    """Frase NOSSA (o texto cru da Meta não vai para a célula)."""
    if exc.code in _CODIGOS_PERMISSAO:
        return SEM_PERMISSAO
    if exc.code:
        return f"Erro: a Meta recusou a foto (código {exc.code})"
    return "Erro: a Meta não respondeu"


class _NaoConfirmou(Exception):  # noqa: N818 — o whatsapp_business_profile sem "success": true
    pass


def _assinatura(img: tuple[bytes, str]) -> str:
    return hashlib.sha256(img[0]).hexdigest()


async def enviar(session: AsyncSession, linha_id: UUID | str) -> None:
    """Envia a foto de UM número (o Reenviar e o disparo do Trocar). As recusas de antes de chamar
    a Meta saem como `zap_linhas.Recusa` (nada gravado); o resultado da Meta fica na linha."""
    if not ligado():
        raise zap_linhas.Recusa(
            "foto_desligada", "Desligado: a foto no WhatsApp ainda não está ligada."
        )
    linha = await zap_linhas.obter(session, str(linha_id))
    numero = await numero_ligado(session, linha)
    if numero is None:
        raise zap_linhas.Recusa("sem_meta", "Este número não está ligado à Meta.")
    img = await imagem(session, linha)
    if img is None:
        raise zap_linhas.Recusa("sem_simbolo", "Sem símbolo: nada a enviar.")
    agora = datetime.now(UTC)
    # A trava dos dois cliques: só marca "enviando" quem não está enviando (ou ficou preso).
    pegou = (
        await session.execute(
            update(AtendimentoZapLinha)
            .where(
                AtendimentoZapLinha.id == linha.id,
                or_(
                    AtendimentoZapLinha.foto_status.is_(None),
                    AtendimentoZapLinha.foto_status != FOTO_ENVIANDO,
                    AtendimentoZapLinha.foto_tentativa_em.is_(None),
                    AtendimentoZapLinha.foto_tentativa_em < agora - ENVIANDO_VALE,
                ),
            )
            .values(foto_status=FOTO_ENVIANDO, foto_tentativa_em=agora)
            .returning(AtendimentoZapLinha.id)
            .execution_options(synchronize_session=False)
        )
    ).scalar_one_or_none()
    if pegou is None:
        raise zap_linhas.Recusa("foto_enviando", "Já está enviando.")
    linha_uid = linha.id  # depois do commit/rollback o objeto expira (async: nada de lazy load)
    await session.commit()

    status, mensagem, enviada_em = FOTO_ERRO, None, None
    try:
        # Conta, App e token ANTES de chamar a Meta; a transação fecha antes das chamadas.
        conta = await zap_cadastro.conta_por_ref(session, numero.conta_ref)
        try:
            app = await zap_cadastro.app_por_ref(session, conta.app_ref)
        except zap_cadastro.Recusa:
            app = None
        app_id = app.app_id if app is not None else None
        token = zap_cadastro._token_ou_recusa(conta) if app_id else None  # noqa: SLF001 — o do Testar
        pnid = numero.phone_number_id
        await session.commit()  # fecha a leitura (expire_on_commit=False: nada expira)
        if not app_id:
            mensagem = SEM_APP
        else:
            for _ in range(2):  # a imagem trocou no meio (outro Trocar): manda a nova uma vez
                status, enviada_em = FOTO_ERRO, None
                png = await asyncio.to_thread(preparar, *img)
                async with zap_api.novo_cliente() as http:
                    h = await zap_api.subir_foto_perfil(app_id, token, png, cliente=http)
                    if not await zap_api.gravar_foto_perfil(pnid, token, h, cliente=http):
                        raise _NaoConfirmou
                status, enviada_em = FOTO_ENVIADA, datetime.now(UTC)
                atual = await session.get(AtendimentoZapLinha, linha_uid, populate_existing=True)
                agora_img = await imagem(session, atual) if atual is not None else None
                await session.commit()
                if agora_img is None or _assinatura(agora_img) == _assinatura(img):
                    break
                img = agora_img
    except zap_api.ZapApiErro as exc:
        mensagem = frase_do_erro(exc)
    except _NaoConfirmou:
        mensagem = NAO_CONFIRMOU
    except zap_cadastro.Recusa as exc:
        mensagem = f"Erro: {exc.frase}"[:300]
    except ValueError as exc:
        mensagem = f"Erro: {exc}"[:300]
    except Exception as exc:  # noqa: BLE001 — o erro fica na célula; nada trava
        logger.warning("zap_foto_falhou", linha=str(linha_uid), erro=type(exc).__name__)
        mensagem = "Erro: o envio falhou"
        await session.rollback()  # um erro de banco no meio não segura o "enviando"
    if status == FOTO_ENVIADA:
        mensagem = None
    valores: dict[str, Any] = {"foto_status": status, "foto_mensagem": mensagem}
    if enviada_em is not None:
        valores["foto_enviada_em"] = enviada_em
    await session.execute(
        update(AtendimentoZapLinha)
        .where(AtendimentoZapLinha.id == linha_uid)
        .values(**valores)
        .execution_options(synchronize_session=False)
    )
    await session.commit()
    evento = "zap_foto_enviada" if status == FOTO_ENVIADA else "zap_foto_erro"
    logger.info(evento, linha=str(linha_uid))


async def enviar_em_segundo_plano(linha_id: UUID) -> None:
    """O disparo do Trocar (depois da resposta): sessão própria; recusa e erro só no log/linha."""
    if not ligado():
        return
    try:
        async with _db.SessionLocal() as session:
            await enviar(session, linha_id)
    except zap_linhas.Recusa as exc:
        logger.info("zap_foto_nao_enviada", linha=str(linha_id), motivo=exc.code)
    except Exception as exc:  # noqa: BLE001 — fundo: nunca derruba nada
        logger.warning("zap_foto_fundo_falhou", linha=str(linha_id), erro=type(exc).__name__)


async def linha_da_marca(session: AsyncSession, marca: Marca) -> UUID | None:
    """A linha do número da marca (o `sac_fone`), só se ligado à Meta — o disparo do Trocar logo."""
    tel = zap_linhas.digitos(marca.sac_fone)
    if not tel:
        return None
    linha = (
        await session.execute(
            select(AtendimentoZapLinha).where(AtendimentoZapLinha.telefone == tel)
        )
    ).scalar_one_or_none()
    if linha is None or await numero_ligado(session, linha) is None:
        return None
    return linha.id
