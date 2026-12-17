"""Fotos de produtos via MEGA — endpoints da Tabela de Preços (aba Produtos).

Fluxo do operador:
  * GET  /status  → sidecar no ar? conta logada?
  * POST /login   → login na conta MEGA (senha vai direto pro sidecar e não
                    é armazenada; a sessão persiste no volume do container).
  * POST /sync    → casa pastas de fotos ↔ produtos pelo nome (2 níveis:
                    marca/modelo); dry_run devolve a prévia, apply gera
                    link público (mega-export) e grava fotos_url/fotos_path.
  * POST /scaffold → cria a estrutura marca/modelo no MEGA a partir de uma
                    lista de nomes e já preenche os links dos produtos.
  * POST /counts/refresh → reconta fotos/vídeos/embalagens por pasta
                    (mega-find no sidecar) e grava nos produtos. O worker roda
                    a mesma recontagem toda madrugada.
  * POST /products/{id}/{fotos|embalagens}/upload → sobe pro MEGA na pasta
                    do produto (ou na subpasta "Embalagens" dela; cria se não
                    existir), salva o link e atualiza a contagem de todos os
                    produtos que dividem a pasta.
  * POST /products/{id}/recontar → reconta só a pasta daquele produto.
  * GET  /products/{id}/midias(?tipo=) e /midias/arquivo → a tela vê e baixa
                    fotos/embalagens sem sair do DaVinci.
  * GET  /products/{id}/midias/video → toca o vídeo (MP4 convertido pelo
                    sidecar, com Range); a capa sai do /midias/arquivo.
  * GET  /pastas, PUT/DELETE /products/{id}/pasta → trocar ou desligar a
                    pasta de UM produto, escolhendo da lista real do MEGA.

Embalagens (29/09/2026): subpasta "Embalagens" dentro da pasta de fotos — ver
services/mega_midias.py.
"""
from __future__ import annotations

from typing import Annotated, Any, Literal
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.background import BackgroundTask

from app.db import get_session
from app.deps.auth import (
    centros_marcados,
    require_permission,
    require_permission_any,
    user_scope,
)
from app.models import PricingProduct, ProdutoRegra, User, UserRole
from app.services import centro_custo_acesso
from app.services.marketing.anexos import _EXT_IMAGEM, MIMES_IMAGEM, disposicao_segura, mime_seguro
from app.services.mega_fotos import (
    PASTA_EMBALAGEM_PADRAO,
    MegaError,
    eh_de_embalagens,
    match_products_to_folders,
    norm_name,
    sidecar_bytes,
    sidecar_request,
    sidecar_stream,
    sidecar_stream_repasse,
)
from app.services.mega_midias import (
    EXT_COM_PREVIA,
    EXT_IMAGEM,
    EXT_VIDEO,
    RAIZ_POR_DEPARTAMENTO,
    extensao,
    extensao_aceita,
    pasta_nova_do_produto,
    raiz_da_conta,
    recontar_pasta,
    recontar_todas,
)

logger = structlog.get_logger()
router = APIRouter(prefix="/api/pricing/mega", tags=["pricing"])

# Ver os arquivos de UMA linha (a janela de fotos): a Tabela de Preços ou, desde 05/12/2026, quem
# consulta os produtos no Estoque (estoque_produtos). Enviar, recontar e trocar a pasta: só `edit`
# da Tabela de Preços, como sempre. M-982: as 4 leituras com esta permissão acham a linha por
# `_produto_para_ver` (a cerca da linha OU o centro do produto, a régua do Estoque); as gravações
# continuam só com a cerca da linha (`_produto`).
_VER_MIDIAS = require_permission_any(("tabela_precos_produtos", "estoque_produtos"), "view")


def _root() -> str:
    return raiz_da_conta()


def _sidecar_http_error(exc: MegaError) -> HTTPException:
    # 503 = sidecar fora do ar; o resto (inclusive o status cru que o
    # download repassa) vira 502 — a tela só precisa saber que foi o MEGA.
    return HTTPException(
        status_code=503 if exc.status_code == 503 else 502,
        detail={"code": "mega_sidecar", "message": exc.message},
    )


@router.get("/status")
async def mega_status(
    user: Annotated[
        User, Depends(require_permission("tabela_precos_produtos", "view"))
    ],
) -> dict[str, Any]:
    try:
        health = await sidecar_request("GET", "/health", timeout=20.0)
    except MegaError as exc:
        return {
            "available": False,
            "logged_in": False,
            "email": None,
            "error": exc.message,
        }
    return {
        "available": True,
        "logged_in": bool(health.get("logged_in")),
        "email": health.get("email"),
        "root": _root(),
    }


class MegaLoginIn(BaseModel):
    email: str
    password: str
    code: str | None = None


@router.post("/login")
async def mega_login(
    body: MegaLoginIn,
    user: Annotated[
        User, Depends(require_permission("tabela_precos_produtos", "edit"))
    ],
) -> dict[str, Any]:
    try:
        res = await sidecar_request(
            "POST", "/login", json=body.model_dump(), timeout=180.0
        )
    except MegaError as exc:
        raise _sidecar_http_error(exc) from exc
    logger.info("mega_login", ok=bool(res.get("ok")), user_id=str(user.id))
    return res


class MegaSyncIn(BaseModel):
    dry_run: bool = True
    # only_missing: não sobrescreve fotos_url já preenchido (ex.: link
    # colado à mão) — só completa os produtos sem link.
    only_missing: bool = True
    root: str | None = None


@router.post("/sync")
async def mega_sync(
    body: MegaSyncIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[
        User, Depends(require_permission("tabela_precos_produtos", "edit"))
    ],
) -> dict[str, Any]:
    root = (body.root or _root()).strip() or "/"
    try:
        listing = await sidecar_request(
            "GET", "/folders", params={"root": root, "depth": 2}, timeout=600.0
        )
    except MegaError as exc:
        raise _sidecar_http_error(exc) from exc

    # Containers de marca (pastas com subpastas, ex.: /Uranyx) ficam fora do
    # matching — os modelos são as subpastas deles.
    folder_items = [
        f for f in listing.get("items", []) if not f.get("has_children")
    ]

    products = (
        (
            await session.execute(
                select(PricingProduct)
                .where(user_scope(PricingProduct, user))
                .order_by(PricingProduct.sku)
            )
        )
        .scalars()
        .all()
    )
    rep = match_products_to_folders(list(products), folder_items)

    applied = 0
    errors: list[str] = []
    if not body.dry_run:
        url_by_path: dict[str, str] = {}
        for p, f in rep["matches"]:
            if body.only_missing and p.fotos_url:
                # Não mexe no link. O caminho só é preenchido quando está
                # VAZIO (link colado à mão, sem pasta conhecida). Quem já tem
                # pasta fica como está: o casamento é por NOME, e trocar o
                # caminho aqui mandava o próximo envio para outra pasta sem
                # trocar o link — medido em 29/09/2026, 3 malas "PP premium"
                # mudariam de pasta. Trocar pasta é pela tela (PUT /pasta).
                if not p.fotos_path:
                    p.fotos_path = f["path"]
                continue
            path = f["path"]
            url = url_by_path.get(path)
            if url is None:
                try:
                    exp = await sidecar_request(
                        "POST", "/export", json={"path": path}, timeout=120.0
                    )
                    url = str(exp["url"])
                    url_by_path[path] = url
                except MegaError as exc:
                    errors.append(f"{f['name']}: {exc.message}")
                    continue
            p.fotos_url = url
            p.fotos_path = path
            applied += 1
        await session.commit()
        logger.info(
            "mega_fotos_sync",
            applied=applied,
            matched=len(rep["matches"]),
            errors=len(errors),
            user_id=str(user.id),
        )

    to_apply = sum(
        1
        for p, _f in rep["matches"]
        if not (body.only_missing and p.fotos_url)
    )
    return {
        "dry_run": body.dry_run,
        "root": root,
        "folders_total": rep["folders_total"],
        "matched_total": len(rep["matches"]),
        "to_apply": to_apply,
        "applied": applied,
        "matched": [
            {
                "sku": p.sku,
                "name": p.name,
                "folder": f["name"],
                "has_url": bool(p.fotos_url),
            }
            for p, f in rep["matches"][:800]
        ],
        "ambiguous": [
            {
                "sku": a["product"].sku,
                "name": a["product"].name,
                "candidates": a["candidates"][:6],
            }
            for a in rep["ambiguous"][:200]
        ],
        "unmatched_products": [
            {"sku": p.sku, "name": p.name}
            for p in rep["unmatched_products"][:500]
        ],
        "unmatched_folders": [
            f.get("path", f["name"]) for f in rep["unmatched_folders"][:500]
        ],
        "errors": errors[:50],
    }


class MegaCountsIn(BaseModel):
    root: str | None = None


@router.post("/counts/refresh")
async def mega_counts_refresh(
    body: MegaCountsIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[
        User, Depends(require_permission("tabela_precos_produtos", "edit"))
    ],
) -> dict[str, Any]:
    """Reconta as mídias de cada pasta-folha e espelha nos produtos que
    apontam pra ela (mesma pasta ⇒ mesma contagem em todas as linhas).
    Agora também embalagens e a data da contagem; a lógica mora em
    services/mega_midias.py porque o cron da madrugada faz o mesmo."""
    try:
        res = await recontar_todas(
            session, root=body.root, filtro=user_scope(PricingProduct, user)
        )
    except MegaError as exc:
        raise _sidecar_http_error(exc) from exc
    await session.commit()
    logger.info("mega_fotos_counts_refresh", user_id=str(user.id), **res)
    return res


class MegaScaffoldIn(BaseModel):
    # Cria <root>/<brand>/<name> pra cada nome (uma pasta por modelo) e já
    # preenche fotos_url/fotos_path dos produtos que casarem pelo nome —
    # links de pasta valem mesmo vazias, as fotos entram depois.
    brand: str
    names: list[str]
    only_missing: bool = True


@router.post("/scaffold")
async def mega_scaffold(
    body: MegaScaffoldIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[
        User, Depends(require_permission("tabela_precos_produtos", "edit"))
    ],
) -> dict[str, Any]:
    brand = body.brand.strip().strip("/").replace("/", "-")
    if not brand:
        raise HTTPException(400, detail={"code": "brand_required"})
    seen: set[str] = set()
    names: list[str] = []
    for raw in body.names:
        n = (raw or "").strip()
        if n and n.lower() not in seen:
            seen.add(n.lower())
            names.append(n)
    if not names:
        raise HTTPException(400, detail={"code": "names_required"})
    if len(names) > 300:
        raise HTTPException(400, detail={"code": "too_many_folders"})

    brand_path = f"{_root().rstrip('/')}/{brand}"
    try:
        res = await sidecar_request(
            "POST",
            "/scaffold",
            json={"root": brand_path, "names": names},
            timeout=1800.0,
        )
    except MegaError as exc:
        raise _sidecar_http_error(exc) from exc
    results = res.get("results", [])
    created = [r for r in results if r.get("url")]
    errors = [f"{r['name']}: {r['error']}" for r in results if r.get("error")]

    products = (
        (
            await session.execute(
                select(PricingProduct)
                .where(user_scope(PricingProduct, user))
                .order_by(PricingProduct.sku)
            )
        )
        .scalars()
        .all()
    )
    folder_items = [
        {"name": r["name"], "path": r["path"], "is_folder": True}
        for r in created
    ]
    rep = match_products_to_folders(list(products), folder_items)
    url_by_path = {r["path"]: r["url"] for r in created}
    applied = 0
    for p, f in rep["matches"]:
        url = url_by_path.get(f["path"])
        if not url:
            continue
        if body.only_missing and p.fotos_url:
            # Mesma regra do /sync: só completa caminho vazio.
            if not p.fotos_path:
                p.fotos_path = f["path"]
            continue
        p.fotos_url = url
        p.fotos_path = f["path"]
        applied += 1
    await session.commit()
    logger.info(
        "mega_fotos_scaffold",
        brand_path=brand_path,
        folders=len(created),
        applied=applied,
        errors=len(errors),
        user_id=str(user.id),
    )
    return {
        "brand_path": brand_path,
        "folders_created": len(created),
        "applied": applied,
        "matched": [
            {"sku": p.sku, "name": p.name, "folder": f["name"]}
            for p, f in rep["matches"][:800]
        ],
        "ambiguous": [
            {
                "sku": a["product"].sku,
                "name": a["product"].name,
                "candidates": a["candidates"][:6],
            }
            for a in rep["ambiguous"][:200]
        ],
        "unmatched_products": [
            {"sku": p.sku, "name": p.name}
            for p in rep["unmatched_products"][:500]
        ],
        "unmatched_folders": [
            f.get("path", f["name"]) for f in rep["unmatched_folders"][:500]
        ],
        "errors": errors[:50],
    }


# ─────────────── mídias de UM produto: fotos, vídeos e embalagens ───────────────


async def _linha(
    session: AsyncSession, user: User, product_id: UUID, *, centros_de_custo: bool = True
) -> PricingProduct | None:
    return (
        await session.execute(
            select(PricingProduct).where(
                PricingProduct.id == product_id,
                user_scope(PricingProduct, user, centros_de_custo=centros_de_custo),
            )
        )
    ).scalar_one_or_none()


async def _produto(
    session: AsyncSession, user: User, product_id: UUID
) -> PricingProduct:
    """A linha com a cerca da Vendas (`user_scope`; M-982: a raiz da linha). Toda gravação passa
    por aqui (enviar, recontar, trocar/desligar a pasta)."""
    row = await _linha(session, user, product_id)
    if row is None:
        raise HTTPException(404, detail={"code": "not_found"})
    return row


async def _produto_para_ver(
    session: AsyncSession, user: User, product_id: UUID
) -> tuple[PricingProduct, bool]:
    """(linha, pela_linha) para as 4 leituras com `_VER_MIDIAS` (GET /products/{id}, /midias,
    /midias/arquivo e /midias/video): `pela_linha` = passou pela cerca da linha (`_produto`);
    False = só pelo centro do PRODUTO (`_de_um_centro_da_pessoa`).

    M-982 (revisão, 16/12/2026): o Estoque › Produtos cerca pelo centro do PRODUTO (o escolhido;
    vazio, o da linha; sem linha, o da categoria — services/centro_custo_acesso) e mostra o selo
    "3 fotos" da linha do produto (estoque_consulta._fotos, sem a cerca da Vendas). A cerca da
    linha (a raiz) dava 404 na janela para quem só tem Mala, no produto de centro escolhido Mala
    com a linha numa raiz do Celular. Agora, com a linha fora da cerca e centros marcados, vale a
    linha de um produto da pessoa pela régua do Estoque. Sem centro escolhido, a régua cai na
    própria linha: a linha de outro centro continua 404. Administrador e NULL: como antes (a
    cerca da linha já deixa tudo)."""
    row = await _linha(session, user, product_id)
    if row is not None:
        return row, True
    if centros_marcados(user):
        row = await _linha(session, user, product_id, centros_de_custo=False)
        if row is not None and await _de_um_centro_da_pessoa(session, user, row):
            return row, False
    raise HTTPException(404, detail={"code": "not_found"})


async def _de_um_centro_da_pessoa(session: AsyncSession, user: User, row: PricingProduct) -> bool:
    """Se algum produto desta linha é de um centro de `user` pela régua do Estoque
    (`centro_custo_acesso.codigos_permitidos`; a leitura que falha vira 503, nunca "tudo").

    Os produtos da linha são os códigos que caem nela pela regra do ERP
    (`importacao_estoque.linha_do_codigo`, a mesma do selo do Estoque): os da própria linha
    (dg900 → escolhido no dg900) e as variações com o centro escolhido num dos centros da pessoa
    (`produto_regras.sku_base`: b005.20 numa linha b005; dg900.12 numa linha dg900). Só elas
    podem dar a uma linha fora da cerca um centro da pessoa: sem escolhido, o centro é o da
    própria linha, que a cerca já recusou."""
    from app.services.importacao_estoque import ler_indice_de_linhas, linha_do_codigo

    cerca = await centro_custo_acesso.da_pessoa(session, user)
    if cerca is None:
        return True  # todos os centros (a lista gravada tem todos): a régua não cerca
    codigos = sorted({c.strip().lower() for c in (row.sku or "").split(",") if c.strip()})
    if not cerca.ids or not codigos:
        return False
    peca = func.split_part(ProdutoRegra.sku_base, "+", 1)
    variacoes = (
        await session.execute(
            select(ProdutoRegra.sku_base).where(
                ProdutoRegra.centro_custo_id.in_(sorted(cerca.ids, key=str)),
                or_(
                    ProdutoRegra.sku_base.in_(codigos),
                    peca.in_(codigos),
                    func.split_part(peca, ".", 1).in_(codigos),
                ),
            )
        )
    ).scalars().all()
    indice = await ler_indice_de_linhas(session)
    da_linha = sorted(
        c for c in {*codigos, *variacoes} if linha_do_codigo(indice, c) == str(row.id)
    )
    return bool(
        da_linha and await centro_custo_acesso.codigos_permitidos(session, cerca, da_linha)
    )


def _midias_out(row: PricingProduct) -> dict[str, Any]:
    """O que a linha da tabela precisa redesenhar depois de mexer na pasta —
    a mesma forma para enviar, recontar, ligar e desligar."""
    return {
        "fotos_url": row.fotos_url,
        "fotos_path": row.fotos_path,
        "embalagens_url": row.embalagens_url,
        "embalagens_path": row.embalagens_path,
        "fotos_count": row.fotos_count,
        "videos_count": row.videos_count,
        "embalagens_count": row.embalagens_count,
        "midias_contadas_em": row.midias_contadas_em,
    }


async def _recontar_sem_falhar(session: AsyncSession, fotos_path: str, **log: Any) -> None:
    """Depois de enviar ou ligar pasta, a contagem é o de menos: o arquivo já
    está no MEGA e o link já foi gravado. Se a contagem falhar, o cron da
    madrugada (ou o botão Recontar) acerta depois."""
    try:
        await recontar_pasta(session, fotos_path)
    except (MegaError, KeyError, TypeError, ValueError) as exc:
        logger.warning("mega_midias_recontagem_falhou", pasta=fotos_path, erro=str(exc), **log)


@router.post("/products/{product_id}/{tipo}/upload")
async def upload_product_midias(
    product_id: UUID,
    tipo: Literal["fotos", "embalagens"],
    files: Annotated[list[UploadFile], File(...)],
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[
        User, Depends(require_permission("tabela_precos_produtos", "edit"))
    ],
) -> dict[str, Any]:
    """Sobe arquivos para a pasta do produto (`fotos`) ou para a subpasta
    "Embalagens" dela (`embalagens`). `/fotos/upload` é a URL antiga e
    continua valendo.

    Produto sem pasta ganha uma na raiz do departamento (/Celular, /Malas,
    /uranyx). Embalagem em produto sem pasta cria as DUAS (a caixa mora
    dentro da pasta de fotos) e grava os dois links.
    """
    row = await _produto(session, user, product_id)
    if not files:
        raise HTTPException(400, detail={"code": "no_files"})
    if len(files) > 60:
        raise HTTPException(400, detail={"code": "too_many_files"})
    # Trava no servidor: o `accept` do <input> é sugestão do navegador, e
    # arrastar arquivo passa por cima dele. Recusa o lote inteiro e diz quais.
    recusados = [f.filename or "(sem nome)" for f in files if not extensao_aceita(tipo, f.filename)]
    if recusados:
        raise HTTPException(
            400, detail={"code": "tipo_nao_aceito", "arquivos": recusados[:60]}
        )

    pasta_fotos = row.fotos_path or await pasta_nova_do_produto(session, row)
    pasta_fotos_nova = not row.fotos_path
    if tipo == "fotos":
        dest = pasta_fotos
    else:
        dest = row.embalagens_path
        if not dest and not pasta_fotos_nova:
            # A subpasta pode ter sido criada à mão ("embalagem", "EMBALAGENS")
            # e a contagem ainda não passou por ela. Sem esta pergunta o envio
            # criaria uma SEGUNDA pasta "Embalagens" ao lado.
            try:
                cnt = await sidecar_request(
                    "GET", "/media_counts", params={"path": pasta_fotos}, timeout=300.0
                )
                dest = cnt.get("embalagens_pasta") or None
            except MegaError:
                dest = None
        dest = dest or f"{pasta_fotos.rstrip('/')}/{PASTA_EMBALAGEM_PADRAO}"

    files_payload = [
        (
            "files",
            (
                f.filename or "arquivo",
                f.file,
                f.content_type or "application/octet-stream",
            ),
        )
        for f in files
    ]
    link_fotos: str | None = None
    try:
        # O /upload do sidecar faz `mega-mkdir -p`: a pasta de fotos nasce
        # junto com a de embalagens quando o produto não tinha nenhuma.
        up = await sidecar_request(
            "POST",
            "/upload",
            data={"dest": dest},
            files=files_payload,
            timeout=3600.0,
        )
        exp = await sidecar_request(
            "POST", "/export", json={"path": dest}, timeout=120.0
        )
        if tipo == "embalagens" and (pasta_fotos_nova or not row.fotos_url):
            exp_fotos = await sidecar_request(
                "POST", "/export", json={"path": pasta_fotos}, timeout=120.0
            )
            link_fotos = str(exp_fotos["url"])
    except MegaError as exc:
        raise _sidecar_http_error(exc) from exc

    if tipo == "fotos":
        row.fotos_path = dest
        row.fotos_url = str(exp["url"])
    else:
        if link_fotos:
            row.fotos_path = pasta_fotos
            row.fotos_url = link_fotos
        # A caixa é da LINHA: todo produto com a mesma pasta de fotos ganha o
        # link da mesma subpasta.
        irmaos = (
            (
                await session.execute(
                    select(PricingProduct).where(PricingProduct.fotos_path == pasta_fotos)
                )
            )
            .scalars()
            .all()
        )
        for p in {*irmaos, row}:
            p.embalagens_path = dest
            p.embalagens_url = str(exp["url"])
    await session.flush()
    await _recontar_sem_falhar(session, pasta_fotos, sku=row.sku)

    await session.commit()
    logger.info(
        "mega_midias_upload",
        tipo=tipo,
        sku=row.sku,
        uploaded=up.get("uploaded"),
        dest=dest,
        user_id=str(user.id),
    )
    return {"tipo": tipo, "uploaded": up.get("uploaded", len(files)), **_midias_out(row)}


@router.post("/products/{product_id}/recontar")
async def recontar_produto(
    product_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[
        User, Depends(require_permission("tabela_precos_produtos", "edit"))
    ],
) -> dict[str, Any]:
    """Reconta só a pasta deste produto (e grava nos que dividem a pasta).
    Para quem mexeu direto no MEGA e não quer esperar a madrugada."""
    row = await _produto(session, user, product_id)
    if not row.fotos_path:
        raise HTTPException(400, detail={"code": "sem_pasta"})
    try:
        await recontar_pasta(session, row.fotos_path)
    except MegaError as exc:
        raise _sidecar_http_error(exc) from exc
    await session.commit()
    return _midias_out(row)


@router.get("/products/{product_id}")
async def midias_do_produto(
    product_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_VER_MIDIAS)],
) -> dict[str, Any]:
    """As colunas Fotos e Embalagens de UMA linha da Tabela de Preços (M-72, 26/11/2026).

    O cadastro do produto no Produtos 2 (o ERP dentro do DaVinci) mostra o mesmo selo da
    tabela ("+ Adicionar", "3 fotos", "Pasta vazia"…) e a moldura abre a mesma janela
    (MidiasProdutoDrawer) com estes dados. Só leitura; quem envia e troca a pasta continua
    sendo o resto desta rota, com a permissão de editar. `irmaos` = as linhas que dividem a
    pasta (a janela avisa que o envio aparece nelas também); `pode_editar` = a mesma regra
    que a tela usa para mostrar "—" no lugar do "+ Adicionar" (M-982: False na linha aberta só
    pelo centro do produto — enviar e trocar a pasta continuam com a cerca da linha).
    """
    row, pela_linha = await _produto_para_ver(session, user, product_id)
    irmaos: list[dict[str, str]] = []
    if row.fotos_path:
        outros = (
            await session.execute(
                select(PricingProduct.id, PricingProduct.sku, PricingProduct.name)
                .where(
                    PricingProduct.fotos_path == row.fotos_path,
                    PricingProduct.id != row.id,
                    user_scope(PricingProduct, user),
                )
                .order_by(PricingProduct.sku)
            )
        ).all()
        irmaos = [{"id": str(i), "sku": sku, "name": name} for i, sku, name in outros]
    edita = pela_linha and (
        user.role == UserRole.ADMIN
        or bool(((user.permissions or {}).get("tabela_precos_produtos") or {}).get("edit"))
    )
    return {
        "id": str(row.id),
        "sku": row.sku,
        "name": row.name,
        "department": row.department.value if row.department else "",
        **_midias_out(row),
        "irmaos": irmaos,
        "pode_editar": edita,
    }


# tipo da tela → tipo do /files do sidecar, e a extensão que cada um aceita.
# A extensão é conferida de novo AQUI porque o sidecar antigo (antes do
# rebuild do deploy) ignora `tipo` e devolve só imagens, com embalagem junto.
_TIPO_FILES = {"fotos": "imagens", "videos": "videos", "embalagens": "embalagens"}


def arquivos_do_tipo(resp: dict[str, Any], tipo: str) -> list[dict[str, Any]]:
    """Os arquivos de um tipo ("fotos", "videos" ou "embalagens") na resposta do /files do
    sidecar, conferindo a extensão de novo (o sidecar antigo ignora `tipo`). Também usada pelos
    quadros "Fotos medidas"/"Fotos salvado" do Produtos 2 (routers/produto_midias.py)."""
    arquivos: list[dict[str, Any]] = []
    for a in resp.get("arquivos") or []:
        nome = str(a.get("nome") or "")
        if not nome:
            continue
        ext = str(a.get("ext") or extensao(nome)).lower()
        de_embalagem = eh_de_embalagens(nome)
        if tipo == "embalagens":
            if not de_embalagem:
                continue
        elif de_embalagem or ext not in (EXT_IMAGEM if tipo == "fotos" else EXT_VIDEO):
            continue
        arquivos.append({"nome": nome, "ext": ext, "imagem": f".{ext}" in _EXT_IMAGEM})
    return arquivos


@router.get("/products/{product_id}/midias")
async def listar_midias(
    product_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_VER_MIDIAS)],
    tipo: Literal["fotos", "videos", "embalagens"] = "fotos",
) -> dict[str, Any]:
    """Os arquivos de um tipo, para a tela mostrar sem abrir o MEGA.

    `nome` é RELATIVO à pasta do produto ("M1 listrada/b005.jpg",
    "Embalagens/caixa.pdf") — é ele que volta no /midias/arquivo. `imagem`
    diz se o navegador DESENHA o arquivo (jpg/png/webp/gif): heic, tiff e PDF
    viram ícone com download, não miniatura quebrada.
    """
    row, _ = await _produto_para_ver(session, user, product_id)
    if not row.fotos_path:
        return {"pasta": None, "url": None, "arquivos": []}
    try:
        resp = await sidecar_request(
            "GET",
            "/files",
            params={"path": row.fotos_path, "tipo": _TIPO_FILES[tipo]},
            timeout=300.0,
        )
    except MegaError as exc:
        raise _sidecar_http_error(exc) from exc
    if resp.get("rc") not in (0, None):
        # O /files devolve 200 com rc≠0 quando o mega-find falha — quase
        # sempre pasta apagada ou renomeada direto no MEGA.
        raise HTTPException(
            502,
            detail={
                "code": "mega_sidecar",
                "message": f"o MEGA não abriu a pasta {row.fotos_path}: "
                + str(resp.get("out") or "")[-300:],
            },
        )

    arquivos = arquivos_do_tipo(resp, tipo)

    if tipo == "embalagens":
        pasta, url = row.embalagens_path, row.embalagens_url
        if pasta is None and arquivos:
            # Pasta criada à mão que a contagem ainda não ligou: o caminho sai
            # da própria listagem; o link só depois de Recontar.
            pasta = f"{row.fotos_path.rstrip('/')}/{arquivos[0]['nome'].split('/', 1)[0]}"
    else:
        pasta, url = row.fotos_path, row.fotos_url
    return {"pasta": pasta, "url": url, "arquivos": arquivos}


def _nome_invalido(nome: str) -> bool:
    # Subpasta é legítima (as malas têm uma por modelo, a caixa mora em
    # "Embalagens/"). Subir de nível não é, e barra no começo viraria caminho
    # absoluto lá do outro lado. Byte de controle trunca caminho no syscall.
    #
    # O /file do sidecar roda `mega-get`, que é RECURSIVO: com nome de pasta
    # ("M1 listrada", "Embalagens", ".", "a//b", "sub/.") ou curinga ("*",
    # "clip.mp?", que o MEGAcmd trata como padrão) ele baixava a pasta
    # inteira da linha — fotos e MP4 — para o disco do servidor, e só depois
    # devolvia 404. Nome que vem da listagem (/files) é sempre arquivo, com
    # extensão, sem trecho vazio ou "." e sem curinga; nada legítimo é barrado.
    # Resta a subpasta com ponto no nome ("M2 v1.5"), que tem "extensão" —
    # essa só se fecha no sidecar, conferindo se o caminho é pasta.
    # ".." vale como TRECHO ("../x", "a/../b"), não dentro do nome: o arquivo
    # real "manual-uranyx-p01..af" (29/09) não abria nem baixava.
    return (
        not nome.strip()
        or nome.startswith("/")
        or any(ord(c) < 32 for c in nome)
        or any(s.strip() in ("", ".", "..") for s in nome.split("/"))
        or any(c in nome for c in "*?")
        or not extensao(nome)
    )


@router.get("/products/{product_id}/midias/arquivo")
async def baixar_midia(
    product_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_VER_MIDIAS)],
    nome: Annotated[str, Query(max_length=1000)],
    baixar: bool = False,
    miniatura: bool = False,
    grande: bool = False,
) -> Response:
    """Os bytes de UM arquivo da pasta do produto.

    Imagem que o navegador desenha sai inline (miniatura); PDF, AI, PSD, ZIP e
    o resto saem SEMPRE como download (`octet-stream` + `attachment`), que o
    navegador não executa — SVG incluso, porque SVG carrega <script>.
    O original de vídeo não passa por aqui: são centenas de MB, e o MEGA
    entrega melhor (o que a tela toca vem de /midias/video).

    `miniatura=1` devolve um JPEG gerado pelo sidecar (320 px; `grande=1`,
    1600 px para o visor): de foto, a PRÉVIA de PDF/AI/Affinity/PSD
    (EXT_COM_PREVIA) e a CAPA de vídeo — o arquivo em si continua só como
    download (ou, no vídeo, só no MEGA).
    """
    row, _ = await _produto_para_ver(session, user, product_id)
    if _nome_invalido(nome):
        raise HTTPException(400, detail={"code": "nome_invalido"})
    pasta = row.fotos_path
    if not pasta:
        raise HTTPException(404, detail={"code": "sem_pasta"})
    # Devolve a conexão do banco ANTES do sidecar (revisão de 29/09): a grade
    # pede 24 miniaturas de uma vez e um download de arte grande leva
    # segundos — com a sessão aberta, cada pedido segurava uma conexão do
    # pool parada, e uma aba cheia esgotava o pool da API inteira.
    await session.close()
    return await entregar_arquivo(pasta, nome, baixar=baixar, miniatura=miniatura, grande=grande)


async def entregar_arquivo(
    pasta: str, nome: str, *, baixar: bool, miniatura: bool, grande: bool
) -> Response:
    """Os bytes de `{pasta}/{nome}` com as regras do /midias/arquivo (nome já conferido por
    `_nome_invalido`, sessão do banco já devolvida). Também usada pelos quadros "Fotos medidas"/
    "Fotos salvado" do Produtos 2 (routers/produto_midias.py)."""
    ext = extensao(nome)
    video = ext in EXT_VIDEO
    if video and (baixar or not miniatura):
        # O ORIGINAL do vídeo continua não passando pelo DaVinci (centenas de
        # MB, e o MEGA entrega melhor). O que a tela toca é o MP4 convertido,
        # em /midias/video; aqui só sai a capa (miniatura).
        raise HTTPException(400, detail={"code": "video_abre_no_mega"})
    # O MIME sai da EXTENSÃO, nunca do que o MEGA disser (mesma regra do
    # portal e dos anexos do Marketing).
    media, disposicao = mime_seguro(_EXT_IMAGEM.get(f".{ext}"), permitidos=MIMES_IMAGEM)
    # Capa de vídeo segue o caminho da prévia de arte: se não sair, 404
    # sem_previa (a tela volta ao ícone de filme) — nunca o arquivo inteiro.
    previa_de_arte = ext in EXT_COM_PREVIA or video
    if baixar:
        disposicao = "attachment"
    elif miniatura and (disposicao == "inline" or previa_de_arte):
        # A grade do painel pede a miniatura: 24 fotos do fornecedor eram
        # ~25 MB por aba (medido 29/09/2026 no Fossibot S7). O sidecar reduz
        # para JPEG de 320 px. Sidecar antigo (sem /thumb, 404) ou imagem que
        # não abre (422) → segue para o arquivo inteiro, como antes. Arte
        # (PDF/.af…) que não gera prévia NUNCA cai no arquivo inteiro inline:
        # 404 sem_previa, e a tela mostra o ícone com o Baixar.
        try:
            menor = await sidecar_bytes(
                "/thumb",
                params={
                    "path": f"{pasta}/{nome}",
                    "lado": 1600 if grande else 320,
                    # Capa de vídeo: só a que já existe (o sidecar responde
                    # 404 na hora). Converter é do play e do pré-aquecimento.
                    "preparar": 0 if video else 1,
                },
                timeout=600.0,
            )
        except MegaError as exc:
            if exc.status_code == 400:
                raise HTTPException(400, detail={"code": "nome_invalido"}) from exc
            if exc.status_code not in (404, 422):
                raise _sidecar_http_error(exc) from exc
            if previa_de_arte:
                raise HTTPException(404, detail={"code": "sem_previa"}) from exc
        else:
            return Response(
                content=menor,
                media_type="image/jpeg",
                headers={
                    # Nome .jpg: é um JPEG — "Salvar imagem como…" da prévia de
                    # "caixa.pdf" gravava um JPEG chamado .pdf.
                    "Content-Disposition": disposicao_segura(
                        "inline", f"{nome.rsplit('.', 1)[0]}.jpg"
                    ),
                    "X-Content-Type-Options": "nosniff",
                    "Cache-Control": "private, max-age=86400",
                },
            )
    try:
        pedacos, fechar = await sidecar_stream(
            "/file", params={"path": f"{pasta}/{nome}"}
        )
    except MegaError as exc:
        if exc.status_code == 404:
            raise HTTPException(404, detail={"code": "arquivo_nao_encontrado"}) from exc
        if exc.status_code == 400:
            raise HTTPException(400, detail={"code": "nome_invalido"}) from exc
        raise _sidecar_http_error(exc) from exc
    return StreamingResponse(
        pedacos,
        media_type=media,
        headers={
            "Content-Disposition": disposicao_segura(disposicao, nome),
            "X-Content-Type-Options": "nosniff",
            # Conteúdo de catálogo muda pouco e a volta ao MEGA é cara.
            "Cache-Control": "private, max-age=86400",
        },
        background=BackgroundTask(fechar),
    )


# Headers do sidecar que o <video> precisa ver: tamanho e trecho (206), e os
# validadores — com eles o navegador manda If-Range e nunca emenda pedaços de
# duas versões do vídeo (arquivo trocado no MEGA com o mesmo nome).
_HEADERS_DO_VIDEO = {
    "content-length": "Content-Length",
    "content-range": "Content-Range",
    "etag": "ETag",
    "last-modified": "Last-Modified",
}


@router.get("/products/{product_id}/midias/video")
async def ver_video(
    product_id: UUID,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_VER_MIDIAS)],
    nome: Annotated[str, Query(max_length=1000)],
) -> Response:
    """O vídeo para tocar no painel de mídias, sem abrir o MEGA.

    Eduardo, 29/09/2026, com o print da aba Vídeos só com "Abrir no MEGA":
    "não tem como eles aparecerem aqui também?". Sai o MP4 que o sidecar
    converteu (H.264, lado maior até 1280 px: 149 MB viraram 18 MB), não o
    original — há vídeo HEVC no acervo, que o Chrome nem toca.

    O header Range vai e volta (206 + Content-Range): é assim que o <video>
    começa a tocar antes de baixar tudo e pula para o meio. A 1ª vez de um
    vídeo converte antes de responder (segundos; minuto e meio no maior) —
    o pré-aquecimento da madrugada faz isso antes de alguém abrir.
    """
    row, _ = await _produto_para_ver(session, user, product_id)
    if _nome_invalido(nome) or extensao(nome) not in EXT_VIDEO:
        raise HTTPException(400, detail={"code": "nome_invalido"})
    if not row.fotos_path:
        raise HTTPException(404, detail={"code": "sem_pasta"})
    caminho = f"{row.fotos_path}/{nome}"
    # Devolve a conexão do banco ANTES de esperar o sidecar: a 1ª conversão
    # leva minutos e o vídeo fica tocando (streaming) o tempo que a pessoa
    # assistir — com a sessão aberta, cada vídeo na tela segurava uma conexão
    # do pool (10+20) parada "idle in transaction".
    await session.close()
    return await entregar_video(caminho, request)


async def entregar_video(caminho: str, request: Request) -> Response:
    """O MP4 de `caminho` com as regras do /midias/video (nome já conferido, sessão do banco já
    devolvida). Também usada pelos quadros "Fotos medidas"/"Fotos salvado" do Produtos 2
    (routers/produto_midias.py)."""
    entrada = {
        k: v
        for k, v in (("Range", request.headers.get("range")),
                     ("If-Range", request.headers.get("if-range")))
        if v
    }
    try:
        status, cabecalhos, pedacos, fechar = await sidecar_stream_repasse(
            "/video", params={"path": caminho}, headers=entrada, timeout=1800.0
        )
    except MegaError as exc:
        if exc.status_code == 404:
            raise HTTPException(404, detail={"code": "arquivo_nao_encontrado"}) from exc
        if exc.status_code == 400:
            raise HTTPException(400, detail={"code": "nome_invalido"}) from exc
        if exc.status_code == 422:
            # O ffmpeg não leu o arquivo (corrompido, só áudio): fica anotado
            # no sidecar; a tela mostra "Abrir no MEGA".
            raise HTTPException(404, detail={"code": "sem_previa"}) from exc
        if exc.status_code == 416:
            # Trecho fora do arquivo (o vídeo foi reconvertido e ficou menor):
            # o navegador pede de novo sem Range.
            raise HTTPException(416, detail={"code": "trecho_invalido"}) from exc
        raise _sidecar_http_error(exc) from exc
    saida = {
        nome_saida: cabecalhos[chave]
        for chave, nome_saida in _HEADERS_DO_VIDEO.items()
        if chave in cabecalhos
    }
    return StreamingResponse(
        pedacos,
        status_code=status,
        media_type="video/mp4",
        headers={
            **saida,
            "Accept-Ranges": "bytes",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, max-age=86400",
        },
        background=BackgroundTask(fechar),
    )


# ─────────────── trocar / desligar a pasta de UM produto ───────────────


# Só pasta DENTRO destas raízes vira pasta de produto. Com a raiz "/" de
# produção, a listagem de 2 níveis traz também /_geral/CONTABIL - servidor,
# /_geral/URANYX AUTORIZACAO, /_geral/Anatel, /Eletro, /charlots park… — e
# elas apareciam PRIMEIRO no seletor ("_" vem antes de "c"). Ligar um produto
# a uma delas gera link PÚBLICO da pasta (mega-export), abre os arquivos dela
# para quem só vê a tabela (/midias/arquivo) e põe a pasta na recontagem da
# madrugada. As raízes são as mesmas onde o 1º envio cria a pasta.
_RAIZES_DE_PRODUTO = tuple(RAIZ_POR_DEPARTAMENTO.values())


def _dentro_das_raizes(path: str) -> bool:
    # Estritamente dentro: a própria /Celular vazia não é pasta de produto.
    return any(path.startswith(f"{r}/") for r in _RAIZES_DE_PRODUTO)


# M-989: as fotos da Cotação de Compras ficam em <raiz>/Cotação/<produto cotado>
# (services/cotacao_fotos.PASTA_COTACAO), nas mesmas raízes. A listagem de 2
# níveis a partir de "/" vê a "Cotação" como folha; ela (e o que está dentro)
# nunca é pasta de produto da Tabela de Preços.
_PASTA_COTACAO = norm_name("Cotação")


def _da_cotacao(path: str) -> bool:
    return any(norm_name(seg) == _PASTA_COTACAO for seg in path.split("/") if seg)


def _pastas_folha(listing: dict[str, Any]) -> list[dict[str, str]]:
    """As pastas que podem ser pasta de produto: as mesmas folhas que a
    sincronização casa por nome (container de marca fica fora), só dentro de
    /Celular, /Malas e /uranyx. Uma pasta "Embalagens" nunca é pasta de
    produto — é subpasta de uma. Nem a "Cotação" das fotos da Cotação (M-989)."""
    pastas = [
        {"path": str(f["path"]), "name": str(f["name"])}
        for f in listing.get("items", [])
        if f.get("is_folder", True)
        and not f.get("has_children")
        and not eh_de_embalagens(str(f.get("name") or ""))
        and _dentro_das_raizes(str(f.get("path") or ""))
        and not _da_cotacao(str(f.get("path") or ""))
    ]
    pastas.sort(key=lambda p: p["path"].casefold())
    return pastas


async def _listar_pastas() -> list[dict[str, str]]:
    try:
        listing = await sidecar_request(
            "GET", "/folders", params={"root": _root(), "depth": 2}, timeout=600.0
        )
    except MegaError as exc:
        raise _sidecar_http_error(exc) from exc
    return _pastas_folha(listing)


@router.get("/pastas")
async def listar_pastas(
    user: Annotated[
        User, Depends(require_permission("tabela_precos_produtos", "edit"))
    ],
) -> dict[str, Any]:
    """As pastas de produto da conta MEGA, para escolher numa lista em vez de
    digitar caminho."""
    return {"pastas": await _listar_pastas()}


class PastaIn(BaseModel):
    path: str


@router.put("/products/{product_id}/pasta")
async def ligar_pasta(
    product_id: UUID,
    body: PastaIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[
        User, Depends(require_permission("tabela_precos_produtos", "edit"))
    ],
) -> dict[str, Any]:
    """Liga ESTE produto a uma pasta que já existe no MEGA.

    Gera o link, esquece a embalagem da pasta antiga (a nova pode ter a
    dela, e a contagem logo abaixo acha) e reconta. Só esta linha muda — os
    irmãos da pasta antiga continuam onde estão.
    """
    row = await _produto(session, user, product_id)
    path = body.path.rstrip("/")
    # O caminho TEM de ser um da lista do /pastas: sem isso, um PUT à mão
    # ligaria o produto a qualquer pasta da conta (ou criaria link público de
    # uma pasta que não é de produto).
    if not path.startswith("/") or ".." in path or not path.strip("/").strip():
        raise HTTPException(400, detail={"code": "pasta_invalida"})
    if path not in {p["path"] for p in await _listar_pastas()}:
        raise HTTPException(400, detail={"code": "pasta_invalida"})
    try:
        exp = await sidecar_request("POST", "/export", json={"path": path}, timeout=120.0)
    except MegaError as exc:
        raise _sidecar_http_error(exc) from exc

    row.fotos_path = path
    row.fotos_url = str(exp["url"])
    row.embalagens_url = row.embalagens_path = None
    # Números da pasta antiga não valem para a nova; se a contagem abaixo
    # falhar, a tela mostra "não contado" em vez de um número errado.
    row.fotos_count = row.videos_count = row.embalagens_count = None
    row.midias_contadas_em = None
    await session.flush()
    await _recontar_sem_falhar(session, path, sku=row.sku)
    await session.commit()
    logger.info("mega_pasta_ligada", sku=row.sku, pasta=path, user_id=str(user.id))
    return _midias_out(row)


@router.delete("/products/{product_id}/pasta")
async def desligar_pasta(
    product_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[
        User, Depends(require_permission("tabela_precos_produtos", "edit"))
    ],
) -> dict[str, Any]:
    """Desliga a pasta SÓ desta linha. Nada é apagado no MEGA — os arquivos
    continuam lá, e os irmãos que dividem a pasta continuam ligados."""
    row = await _produto(session, user, product_id)
    antiga = row.fotos_path
    row.fotos_url = row.fotos_path = None
    row.embalagens_url = row.embalagens_path = None
    row.fotos_count = row.videos_count = row.embalagens_count = None
    row.midias_contadas_em = None
    await session.commit()
    logger.info("mega_pasta_desligada", sku=row.sku, pasta=antiga, user_id=str(user.id))
    return _midias_out(row)
