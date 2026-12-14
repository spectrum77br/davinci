"""A conferência do arquivo do "Trocar" de um símbolo (M-855: redes e Zap), a MESMA do símbolo da
Plataforma (M-783, routers/plataformas.py): PNG, JPG ou SVG até 200 KB, o tipo pelos primeiros bytes,
o SVG filtrado. As mesmas frases de recusa."""

from __future__ import annotations

from fastapi import HTTPException, Response, UploadFile, status

from app.routers.plataformas import SIMBOLO_MAX_BYTES, _parece_svg, tipo_do_simbolo


async def ler_simbolo(file: UploadFile) -> tuple[bytes, str]:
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
    return raw, mime


def resposta_imagem(conteudo: bytes, mime: str, *, publica: bool = False) -> Response:
    """A imagem com nosniff + CSP sandbox (nem um SVG aberto direto roda nada). O endereço muda a cada
    troca (?v=), então pode guardar por um dia."""
    return Response(
        content=conteudo,
        media_type=mime,
        headers={
            "Cache-Control": ("public" if publica else "private") + ", max-age=86400",
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": "inline",
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox",
        },
    )
