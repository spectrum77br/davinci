"""Produtos 2 › cadastro do produto: quadros "Fotos medidas" e "Fotos salvado" (M-126).

Pedido M-126 do Harry (28/11/2026). Dois quadros novos de fotos POR PRODUTO, pelo código sem a tag
de envio (`sku_base`: dg115.ci e dg115.sp dividem as mesmas fotos), guardados em `produto_midias`
(migration 0524) e no MEGA em pasta própria do produto, uma por quadro
(services/produto_midias.pasta_padrao). Não dependem da linha da Tabela de Preços: funcionam em
produto sem linha. Os quadros Fotos e Embalagem continuam nas rotas da linha
(/api/pricing/mega/products/{id}/…), sem mudança.

Quem chama é a tela do ERP (Produtos 2) e a janela de arquivos da moldura do DaVinci
(MidiasProdutoDrawer), com o login da pessoa (`credentials: 'same-origin'`). São rotas do DaVinci:
não passam pela trava do modo Consulta do ERP (as fotos não são dados do Bling).

Mesmas regras do quadro Fotos (sem permissão nova): ver/abrir/baixar = ver a Tabela de Preços ›
Produtos (`tabela_precos_produtos` view); enviar e recontar = editar (`edit`); `pode_editar` = a
regra da tela ("—" no lugar do "+ Adicionar" para quem só vê). Imagens e vídeos, até 60 por envio.

- GET  /api/produto-midias/{sku}                       → os dois quadros (os selos do cadastro).
- GET  /api/produto-midias/{sku}/{quadro}              → um quadro (o que a janela abre).
- POST /api/produto-midias/{sku}/{quadro}/upload       → envia (cria a pasta no 1º envio).
- POST /api/produto-midias/{sku}/{quadro}/recontar     → reconta a pasta do quadro.
- GET  /api/produto-midias/{sku}/{quadro}/midias?tipo= → os arquivos (fotos ou vídeos).
- GET  /api/produto-midias/{sku}/{quadro}/midias/arquivo?nome= → os bytes (miniatura/baixar).
- GET  /api/produto-midias/{sku}/{quadro}/midias/video?nome=   → o vídeo para tocar.

`quadro` = "medidas" ("Fotos medidas") ou "salvado" ("Fotos salvado"). Não há trocar nem desligar
pasta (nada no MEGA é movido, renomeado ou apagado por aqui).
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

import structlog
from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_permission
from app.models import ProdutoMidia, User, UserRole
from app.models.produto_regras import QUADROS_FOTOS
from app.routers.pricing_mega import (
    _TIPO_FILES,
    _nome_invalido,
    _sidecar_http_error,
    arquivos_do_tipo,
    entregar_arquivo,
    entregar_video,
)
from app.services import produto_midias as svc
from app.services import produto_regras as regras
from app.services.mega_fotos import MegaError
from app.services.mega_midias import EXT_VIDEO, extensao, extensao_aceita
from app.services.sku_tag_envio import tags_de_envio

logger = structlog.get_logger()
router = APIRouter(prefix="/api/produto-midias", tags=["produto_midias"])

Quadro = Literal["medidas", "salvado"]
# O mesmo limite do envio do quadro Fotos (routers/pricing_mega.upload_product_midias).
ARQUIVOS_POR_ENVIO = 60

Ver = Annotated[User, Depends(require_permission("tabela_precos_produtos", "view"))]
Editar = Annotated[User, Depends(require_permission("tabela_precos_produtos", "edit"))]
Sessao = Annotated[AsyncSession, Depends(get_session)]


def _erro(code: str, message: str, status_code: int = 400) -> HTTPException:
    return HTTPException(status_code, detail={"code": code, "message": message})


async def _base(session: AsyncSession, sku: str) -> str:
    """O sku_base do produto (a mesma regra do /api/produto-regras). Recusa código que não serve
    de chave ou de nome de pasta no MEGA."""
    base = regras.base_valida(sku, await tags_de_envio(session))
    if base is None or not svc.serve_de_pasta(base):
        raise _erro("sku_invalido", "Código do produto inválido.")
    return base


def _pode_editar(user: User) -> bool:
    """A mesma regra da rota da linha (/api/pricing/mega/products/{id})."""
    return user.role == UserRole.ADMIN or bool(
        ((user.permissions or {}).get("tabela_precos_produtos") or {}).get("edit")
    )


async def _linha(session: AsyncSession, base: str, quadro: str) -> ProdutoMidia | None:
    return await session.get(ProdutoMidia, (base, quadro), populate_existing=True)


@router.get("/{sku}")
async def os_dois_quadros(sku: str, session: Sessao, user: Ver) -> dict[str, Any]:
    """Os dois quadros do produto, para os selos do cadastro ("+ Adicionar", "2 fotos"…)."""
    base = await _base(session, sku)
    linhas = {
        r.quadro: r
        for r in (
            await session.execute(select(ProdutoMidia).where(ProdutoMidia.sku_base == base))
        ).scalars()
    }
    return {
        "sku": sku.strip(),
        "sku_base": base,
        "quadros": {q: svc.quadro_out(base, q, linhas.get(q)) for q in QUADROS_FOTOS},
        "pode_editar": _pode_editar(user),
    }


@router.get("/{sku}/{quadro}")
async def um_quadro(sku: str, quadro: Quadro, session: Sessao, user: Ver) -> dict[str, Any]:
    """Um quadro, no formato que a janela de arquivos abre."""
    base = await _base(session, sku)
    return {
        "sku": sku.strip(),
        **svc.quadro_out(base, quadro, await _linha(session, base, quadro)),
        "pode_editar": _pode_editar(user),
    }


@router.post("/{sku}/{quadro}/upload")
async def enviar(
    sku: str,
    quadro: Quadro,
    files: Annotated[list[UploadFile], File(...)],
    session: Sessao,
    user: Editar,
) -> dict[str, Any]:
    """Sobe fotos e vídeos para a pasta do quadro (criada no primeiro envio), grava o link e a
    contagem. Mesmas travas do quadro Fotos: sem arquivo → 400 `no_files`; mais de 60 → 400
    `too_many_files`; extensão que não é imagem nem vídeo → 400 `tipo_nao_aceito` com a lista
    (o lote inteiro é recusado)."""
    base = await _base(session, sku)
    if not files:
        raise HTTPException(400, detail={"code": "no_files"})
    if len(files) > ARQUIVOS_POR_ENVIO:
        raise HTTPException(400, detail={"code": "too_many_files"})
    recusados = [
        f.filename or "(sem nome)" for f in files if not extensao_aceita("fotos", f.filename)
    ]
    if recusados:
        raise HTTPException(400, detail={"code": "tipo_nao_aceito", "arquivos": recusados[:60]})

    atual = await _linha(session, base, quadro)
    dest = (atual.pasta_mega if atual is not None else None) or svc.pasta_padrao(base, quadro)
    files_payload = [
        ("files", (f.filename or "arquivo", f.file, f.content_type or "application/octet-stream"))
        for f in files
    ]
    try:
        # O /upload do sidecar faz `mega-mkdir -p`: a pasta do produto e a do quadro nascem
        # juntas no primeiro envio.
        up = await svc.sidecar_request(
            "POST", "/upload", data={"dest": dest}, files=files_payload, timeout=3600.0
        )
        exp = await svc.sidecar_request("POST", "/export", json={"path": dest}, timeout=120.0)
    except MegaError as exc:
        raise _sidecar_http_error(exc) from exc

    # Dois envios ao mesmo tempo no quadro novo: a linha é uma só (PK sku_base + quadro).
    await session.execute(
        pg_insert(ProdutoMidia)
        .values(
            sku_base=base,
            quadro=quadro,
            pasta_mega=dest,
            link_mega=str(exp["url"]),
            atualizado_por=user.id,
        )
        .on_conflict_do_update(
            index_elements=[ProdutoMidia.sku_base, ProdutoMidia.quadro],
            set_={
                "pasta_mega": dest,
                "link_mega": str(exp["url"]),
                "atualizado_por": user.id,
                "atualizado_em": func.now(),
            },
        )
    )
    row = await _linha(session, base, quadro)
    assert row is not None  # acabou de ser gravada, na mesma transação
    await svc.recontar_sem_falhar(row, sku_base=base, quadro=quadro)
    await session.commit()
    logger.info(
        "produto_midias_upload",
        quadro=quadro,
        sku_base=base,
        uploaded=up.get("uploaded"),
        dest=dest,
        user_id=str(user.id),
    )
    return {
        "sku": sku.strip(),
        "uploaded": up.get("uploaded", len(files)),
        **svc.quadro_out(base, quadro, row),
    }


@router.post("/{sku}/{quadro}/recontar")
async def recontar(sku: str, quadro: Quadro, session: Sessao, user: Editar) -> dict[str, Any]:
    """Reconta a pasta do quadro (quem mexeu direto no MEGA). Sem pasta → 400 `sem_pasta`."""
    base = await _base(session, sku)
    row = await _linha(session, base, quadro)
    if row is None or not row.pasta_mega:
        raise HTTPException(400, detail={"code": "sem_pasta"})
    try:
        await svc.recontar(row)
    except MegaError as exc:
        raise _sidecar_http_error(exc) from exc
    await session.commit()
    return {"sku": sku.strip(), **svc.quadro_out(base, quadro, row)}


@router.get("/{sku}/{quadro}/midias")
async def listar(
    sku: str,
    quadro: Quadro,
    session: Sessao,
    user: Ver,
    tipo: Literal["fotos", "videos"] = "fotos",
) -> dict[str, Any]:
    """Os arquivos de um tipo do quadro, como /api/pricing/mega/products/{id}/midias: `nome`
    RELATIVO à pasta do quadro (é ele que volta no /midias/arquivo) e `imagem` = o navegador
    desenha. Sem pasta ainda → lista vazia."""
    base = await _base(session, sku)
    row = await _linha(session, base, quadro)
    pasta = row.pasta_mega if row is not None else None
    if not pasta:
        return {"pasta": None, "url": None, "arquivos": []}
    url = row.link_mega
    await session.close()  # o MEGA pode demorar: a conexão do banco volta antes
    try:
        resp = await svc.sidecar_request(
            "GET", "/files", params={"path": pasta, "tipo": _TIPO_FILES[tipo]}, timeout=300.0
        )
    except MegaError as exc:
        raise _sidecar_http_error(exc) from exc
    if resp.get("rc") not in (0, None):
        raise HTTPException(
            502,
            detail={
                "code": "mega_sidecar",
                "message": f"o MEGA não abriu a pasta {pasta}: "
                + str(resp.get("out") or "")[-300:],
            },
        )
    return {"pasta": pasta, "url": url, "arquivos": arquivos_do_tipo(resp, tipo)}


async def _pasta_para_ler(session: AsyncSession, sku: str, quadro: str) -> str:
    base = await _base(session, sku)
    row = await _linha(session, base, quadro)
    if row is None or not row.pasta_mega:
        raise HTTPException(404, detail={"code": "sem_pasta"})
    return row.pasta_mega


@router.get("/{sku}/{quadro}/midias/arquivo")
async def baixar(
    sku: str,
    quadro: Quadro,
    session: Sessao,
    user: Ver,
    nome: Annotated[str, Query(max_length=1000)],
    baixar: bool = False,
    miniatura: bool = False,
    grande: bool = False,
) -> Response:
    """Os bytes de UM arquivo do quadro, com as regras do /midias/arquivo da linha (miniatura de
    320 px, `grande` = 1600 px, `baixar` = download; o original de vídeo não sai por aqui)."""
    if _nome_invalido(nome):
        raise HTTPException(400, detail={"code": "nome_invalido"})
    pasta = await _pasta_para_ler(session, sku, quadro)
    await session.close()
    return await entregar_arquivo(pasta, nome, baixar=baixar, miniatura=miniatura, grande=grande)


@router.get("/{sku}/{quadro}/midias/video")
async def ver_video(
    sku: str,
    quadro: Quadro,
    request: Request,
    session: Sessao,
    user: Ver,
    nome: Annotated[str, Query(max_length=1000)],
) -> Response:
    """O vídeo do quadro para tocar na janela (o MP4 convertido pelo sidecar, com Range)."""
    if _nome_invalido(nome) or extensao(nome) not in EXT_VIDEO:
        raise HTTPException(400, detail={"code": "nome_invalido"})
    pasta = await _pasta_para_ler(session, sku, quadro)
    await session.close()
    return await entregar_video(f"{pasta}/{nome}", request)
