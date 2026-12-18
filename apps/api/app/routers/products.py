from typing import Annotated
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_permission, user_scope
from app.deps.team_scope import resolve_team_scope
from app.models import (
    Integration,
    LinkSyncStatus,
    Product,
    ProductLink,
    Segment,
    User,
)
from app.schemas.products import (
    BulkLinkDeleteIn,
    ProductCreate,
    ProductLinkOut,
    ProductOut,
    ProductPage,
    ProductPatch,
    SaudeVinculos,
)
from app.schemas.vinculos import EstoqueVirtualIn, EstoqueVirtualOut
from app.services import centros_custo as centros_svc
from app.services import departamento as dep_svc
from app.services import estoque_virtual as virtual_svc
from app.services import vinculo_saude
from app.services.excluir_varios import LoteIn, id_uuid, responder_lote
from app.services.relink_hook import trigger_user_relink

logger = structlog.get_logger()
router = APIRouter(prefix="/api", tags=["products"])


# ------------------------------------------------------------------ helpers

def _to_link_out(link: ProductLink) -> ProductLinkOut:
    return ProductLinkOut.model_validate(link)


async def _segment_lookup(
    session: AsyncSession, segment_ids: list[UUID]
) -> dict[UUID, tuple[str, str]]:
    """Returns {segment_id: (name, path)} for the given ids. Path joins
    ancestors as "Root / Child / Leaf" using cached segment rows."""
    if not segment_ids:
        return {}
    ids = list({sid for sid in segment_ids if sid is not None})
    if not ids:
        return {}
    # Load all segments — table is small (taxonomy) so a full read is fine and
    # avoids recursive CTEs when assembling paths.
    rows = (await session.execute(select(Segment))).scalars().all()
    by_id = {s.id: s for s in rows}
    out: dict[UUID, tuple[str, str]] = {}
    for sid in ids:
        s = by_id.get(sid)
        if s is None:
            continue
        chain: list[str] = []
        cur: Segment | None = s
        seen: set[UUID] = set()
        while cur is not None and cur.id not in seen:
            seen.add(cur.id)
            chain.append(cur.name)
            cur = by_id.get(cur.parent_id) if cur.parent_id else None
        chain.reverse()
        out[sid] = (s.name, " / ".join(chain))
    return out


def _to_product_out(
    p: Product,
    links: list[ProductLink],
    segments: dict[UUID, tuple[str, str]] | None = None,
) -> ProductOut:
    out = ProductOut.model_validate(p)
    out.links = [_to_link_out(link) for link in links]
    if segments and p.segment_id and p.segment_id in segments:
        name, path = segments[p.segment_id]
        out.segment_name = name
        out.segment_path = path
    return out


# ------------------------------------------------------------------ products

@router.get("/products", response_model=ProductPage)
async def list_products(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("produtos", "view"))],
    search: str | None = Query(None),
    integration_id: UUID | None = Query(None),
    low_stock: bool = Query(False),
    zero_stock: bool = Query(False),
    vinculos: str | None = Query(
        None, description="mortos | sku (SKU do anúncio ≠ produto) | erro (falha no envio)"
    ),
    departamento: str | None = Query(
        None,
        description="celular (inclui Catálogo) | mala | eletro | sem — pela raiz do "
        "segmento do produto (13/11/2026); sem segmento, pela categoria do Bling ou a "
        "família do SKU (15/11/2026)",
    ),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
) -> ProductPage:
    departamento = dep_svc.validar(departamento)
    stmt = select(Product).where(user_scope(Product, user))
    count_stmt = select(func.count()).select_from(Product).where(user_scope(Product, user))
    # Departamento (Organização do DaVinci, item 2): Produtos se divide como a
    # Tabela de Preços. Sem o parâmetro, nada muda.
    cond_dep = None
    if departamento:
        idx = await dep_svc.indice_departamentos(session)
        cond_dep = dep_svc.condicao_produto(departamento, idx)
        stmt = stmt.where(cond_dep)
        count_stmt = count_stmt.where(cond_dep)
    # Escopo por equipe: usuário não-admin com equipe(s) só vê os produtos que
    # têm vínculo com uma integração das lojas da sua equipe (admin / sem-equipe
    # = irrestrito). Casamos via EXISTS pra não duplicar linhas.
    scope = await resolve_team_scope(session, user)
    if not scope.unrestricted:
        team_link = select(ProductLink.id).where(
            and_(
                ProductLink.product_id == Product.id,
                ProductLink.integration_id.in_(scope.integration_ids),
            )
        ).exists()
        stmt = stmt.where(team_link)
        count_stmt = count_stmt.where(team_link)
    if search:
        like = f"%{search}%"
        cond = or_(Product.sku.ilike(like), Product.name.ilike(like))
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)
    if integration_id:
        # Filter products that have at least one ProductLink to this
        # integration. Previously this matched `Product.integration_id` —
        # but that column only stores the *source* (Bling) integration, so
        # selecting a marketplace account in the filter dropdown returned
        # an empty list. Subquery via EXISTS keeps the statement composable
        # with the other filters and avoids row duplication a JOIN would
        # introduce when a product has multiple links to the same account.
        link_match = select(ProductLink.id).where(
            and_(
                ProductLink.product_id == Product.id,
                ProductLink.integration_id == integration_id,
            )
        ).exists()
        stmt = stmt.where(link_match)
        count_stmt = count_stmt.where(link_match)
    if low_stock:
        cond = Product.stock < Product.min_stock
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)
    if zero_stock:
        cond = Product.stock == 0
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)
    if vinculos in _FILTROS_VINCULO:
        cond_vinc = [
            ProductLink.product_id == Product.id,
            _vinculo_visivel(),
            _FILTROS_VINCULO[vinculos](),
        ]
        cond = select(ProductLink.id).where(*cond_vinc).exists()
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)

    total = (await session.execute(count_stmt)).scalar_one()
    rows = (
        await session.execute(
            stmt.order_by(Product.updated_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()

    # Batch-load links to avoid N+1. Links de integrações arquivadas (loja
    # suspensa) são omitidos — a conta some das colunas/badges de Produtos.
    if rows:
        ids = [p.id for p in rows]
        archived_integs = select(Integration.id).where(
            Integration.archived_at.is_not(None)
        )
        cond_links = [
            ProductLink.product_id.in_(ids),
            or_(
                ProductLink.integration_id.is_(None),
                ProductLink.integration_id.not_in(archived_integs),
            ),
        ]
        links = (
            await session.execute(select(ProductLink).where(*cond_links))
        ).scalars().all()
    else:
        links = []
    by_pid: dict[UUID, list[ProductLink]] = {}
    for link in links:
        by_pid.setdefault(link.product_id, []).append(link)

    seg_map = await _segment_lookup(session, [p.segment_id for p in rows if p.segment_id])
    items = [_to_product_out(p, by_pid.get(p.id, []), seg_map) for p in rows]
    # Uma consulta só, no mesmo escopo da listagem (equipe incluída).
    escopo_links = [user_scope(Product, user), _vinculo_visivel()]
    if not scope.unrestricted:
        escopo_links.append(ProductLink.integration_id.in_(scope.integration_ids))
    # Com o departamento, a saúde é só dele — a faixa "Vínculos: N mortos…" e
    # o filtro batem com a lista da tela, e o "Remover os N mortos" (que recebe
    # o mesmo departamento) apaga exatamente esses N.
    if cond_dep is not None:
        escopo_links.append(cond_dep)
    contagem = (
        await session.execute(
            select(
                func.count().filter(_FILTROS_VINCULO["mortos"]()),
                func.count().filter(_FILTROS_VINCULO["sku"]()),
                func.count().filter(_FILTROS_VINCULO["erro"]()),
            )
            .select_from(ProductLink)
            .join(Product, Product.id == ProductLink.product_id)
            .where(*escopo_links)
        )
    ).one()
    saude = SaudeVinculos(mortos=contagem[0], sku_divergente=contagem[1], erro=contagem[2])
    return ProductPage(items=items, total=total, page=page, page_size=page_size, saude=saude)


def _vinculo_visivel():
    """Vínculo de marketplace de conta não arquivada (o que a tela mostra)."""
    return vinculo_saude.condicao_visivel()


_FILTROS_VINCULO = {
    "mortos": lambda: ProductLink.morto_desde.is_not(None),
    # O anúncio está com outro SKU e ficou onde estava (SKU sem produto, ou em
    # 2+ produtos): o envio continua do produto do vínculo, mas alguém precisa
    # olhar. (O que tinha para onde ir já foi movido sozinho.)
    "sku": lambda: and_(
        ProductLink.morto_desde.is_(None),
        func.coalesce(func.btrim(ProductLink.external_sku), "") != "",
        func.lower(func.regexp_replace(ProductLink.external_sku, r"\s+", "", "g"))
        != func.lower(func.regexp_replace(Product.sku, r"\s+", "", "g")),
    ),
    "erro": lambda: and_(
        ProductLink.morto_desde.is_(None),
        ProductLink.last_sync_status.in_([LinkSyncStatus.FATAL, LinkSyncStatus.REQUIRES_REVIEW]),
    ),
}


@router.get("/products/{product_id}", response_model=ProductOut)
async def get_product(
    product_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("produtos", "view"))],
) -> ProductOut:
    p = (
        await session.execute(
            select(Product).where(and_(Product.id == product_id, user_scope(Product, user)))
        )
    ).scalar_one_or_none()
    if p is None:
        raise HTTPException(404, detail={"code": "product_not_found"})
    links = (
        await session.execute(select(ProductLink).where(ProductLink.product_id == p.id))
    ).scalars().all()
    seg_map = await _segment_lookup(session, [p.segment_id]) if p.segment_id else {}
    return _to_product_out(p, list(links), seg_map)


@router.post("/products", response_model=ProductOut, status_code=status.HTTP_201_CREATED)
async def create_product(
    body: ProductCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("produtos", "edit"))],
) -> ProductOut:
    p = Product(
        user_id=user.id,
        sku=body.sku,
        name=body.name,
        category=body.category,
        cost_price=body.cost_price,
        price=body.price,
        stock=body.stock,
        min_stock=body.min_stock,
        integration_id=body.integration_id,
        image_url=body.image_url,
        observation=body.observation,
    )
    session.add(p)
    try:
        await session.flush()
    except IntegrityError as e:
        await session.rollback()
        if "uq_products_user_id_sku" in str(e.orig):
            raise HTTPException(409, detail={"code": "sku_already_exists", "sku": body.sku}) from e
        raise
    await session.commit()
    await session.refresh(p)
    await trigger_user_relink(user.id)
    return _to_product_out(p, [])


@router.patch("/products/{product_id}", response_model=ProductOut)
async def patch_product(
    product_id: UUID,
    body: ProductPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("produtos", "edit"))],
) -> ProductOut:
    p = (
        await session.execute(
            select(Product).where(and_(Product.id == product_id, user_scope(Product, user)))
        )
    ).scalar_one_or_none()
    if p is None:
        raise HTTPException(404, detail={"code": "product_not_found"})
    data = body.model_dump(exclude_unset=True)
    if "segment_id" in data and data["segment_id"] is not None:
        seg = (
            await session.execute(select(Segment).where(Segment.id == data["segment_id"]))
        ).scalar_one_or_none()
        if seg is None:
            raise HTTPException(400, detail={"code": "segment_not_found"})
        # M-153, etapa 1: a raiz de centro de custo novo e os filhos dela não vão para o produto.
        await centros_svc.recusar_fora_do_produto(session, data["segment_id"], linha=False)
    sku_changed = "sku" in data and data["sku"] != p.sku
    for k, v in data.items():
        setattr(p, k, v)
    await session.commit()
    await session.refresh(p)
    if sku_changed:
        await trigger_user_relink(user.id)
    links = (
        await session.execute(select(ProductLink).where(ProductLink.product_id == p.id))
    ).scalars().all()
    seg_map = await _segment_lookup(session, [p.segment_id]) if p.segment_id else {}
    return _to_product_out(p, list(links), seg_map)


def _audit_request_ctx(request: Request) -> dict:
    return {
        "client_ip": (request.client.host if request.client else None),
        "user_agent": request.headers.get("user-agent", "")[:200],
        "referer": request.headers.get("referer", "")[:200],
    }


# M-577 (Harry 06/12/2026, pedido do dono; regra 18, a peça da M-550): Operação › Produtos exclui
# os marcados pela peça comum (apps/web/composables/useSelecaoLote.ts), que chama o bulk-delete de
# hoje no contrato da M-550 (services/excluir_varios.py). Cada id passa pela MESMA exclusão de UM
# produto do DELETE de hoje (`_excluir_um_produto`): a mesma permissão (produtos › excluir), o
# mesmo escopo, apaga os vínculos com os anúncios e recusa o que hoje é recusado (não encontrado;
# dependência que impede a exclusão) — o item sai inteiro ou não sai e os outros seguem. O
# Histórico e a auditoria do banco (gatilhos de products/product_links) e a linha
# "product_deleted" do log ficam como na exclusão de um item de hoje.
MOTIVO_PRODUTO_NAO_ENCONTRADO = "Produto não encontrado (já foi excluído?)."


def _produto_nao_encontrado() -> HTTPException:
    return HTTPException(
        404, detail={"code": "product_not_found", "message": MOTIVO_PRODUTO_NAO_ENCONTRADO}
    )


async def _excluir_um_produto(
    session: AsyncSession, product_id: UUID, user: User, request: Request
) -> None:
    """A exclusão de UM produto de hoje (DELETE /api/products/{id}), com o commit no fim.

    Apaga os vínculos com os anúncios e o produto, na mesma transação. Recusa (sem apagar nada):
    404 se o produto não existe (ou está fora do escopo da pessoa); 409 se outra tabela segura o
    produto (dependência que impede a exclusão)."""
    target = (
        await session.execute(
            select(Product.sku, Product.name, Product.bling_product_id).where(
                and_(Product.id == product_id, user_scope(Product, user))
            )
        )
    ).one_or_none()
    if target is None:
        raise _produto_nao_encontrado()

    cascade_links = (
        await session.execute(
            select(func.count(ProductLink.id)).where(ProductLink.product_id == product_id)
        )
    ).scalar() or 0

    # Belt and suspenders: the FK on product_links is ON DELETE CASCADE, but
    # we delete explicitly first so an IntegrityError surfacing below is
    # unambiguously some OTHER table holding a reference (not product_links).
    await session.execute(
        delete(ProductLink).where(ProductLink.product_id == product_id)
    )

    try:
        res = await session.execute(
            delete(Product).where(and_(Product.id == product_id, user_scope(Product, user)))
        )
        if res.rowcount == 0:
            raise _produto_nao_encontrado()
        await session.commit()
    except IntegrityError as e:
        await session.rollback()
        logger.error(
            "product_delete_integrity_error",
            product_id=str(product_id),
            sku=target.sku,
            error=str(e.orig),
        )
        raise HTTPException(
            409,
            detail={
                "code": "product_has_dependencies",
                "message": (
                    f"Produto '{target.sku}' possui dependências que impedem exclusão. "
                    f"Erro: {str(e.orig)[:200]}"
                ),
            },
        ) from e

    logger.info(
        "product_deleted",
        actor_user_id=str(user.id),
        actor_email=user.email,
        product_id=str(product_id),
        sku=target.sku,
        name=target.name,
        bling_product_id=target.bling_product_id,
        cascade_product_links=cascade_links,
        **_audit_request_ctx(request),
    )


def _texto_vinculos(n: int) -> str:
    """O detalhe do produto na janela "Excluir selecionados" (M-577)."""
    if n <= 0:
        return "sem vínculos"
    return "1 vínculo com anúncio" if n == 1 else f"{n} vínculos com anúncios"


async def _nomes_produtos(session: AsyncSession, ids: list[str]) -> dict[str, str]:
    """"SKU · nome" de cada id (o nome dos recusados na resposta do lote)."""
    uuids: list[UUID] = []
    for i in ids:
        try:
            uuids.append(UUID(str(i)))
        except (ValueError, TypeError):
            continue
    if not uuids:
        return {}
    linhas = (
        await session.execute(
            select(Product.id, Product.sku, Product.name).where(Product.id.in_(uuids))
        )
    ).all()
    return {str(r.id): f"{r.sku} · {r.name}" if r.name else str(r.sku) for r in linhas}


@router.delete("/products/{product_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_product(
    product_id: UUID,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("produtos", "delete"))],
) -> None:
    await _excluir_um_produto(session, product_id, user, request)
    return None


@router.post("/products/bulk-delete")
async def bulk_delete_products(
    body: LoteIn,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("produtos", "delete"))],
) -> dict:
    """Excluir os produtos marcados (M-577; o contrato da peça M-550).

    A mesma permissão do DELETE de hoje (produtos › excluir) e, em CADA id, a mesma exclusão de um
    produto (`_excluir_um_produto`). Até 1.000 de uma vez (acima, recusa todos sem apagar nenhum).
    `so_conferir` (a janela, na mesma URL): só lê e devolve, por id, quantos vínculos com anúncios
    o produto tem ("2 vínculos com anúncios" ou "sem vínculos") — nunca apaga. Resposta:
    {"excluidos": [ids], "recusados": [{id, nome, motivo}], "notas": []}."""

    async def conferir_um(id_: str) -> str:
        pid = id_uuid(id_)
        existe = (
            await session.execute(
                select(Product.id).where(and_(Product.id == pid, user_scope(Product, user)))
            )
        ).scalar_one_or_none()
        if existe is None:
            raise _produto_nao_encontrado()
        n = (
            await session.execute(
                select(func.count(ProductLink.id)).where(ProductLink.product_id == pid)
            )
        ).scalar() or 0
        return _texto_vinculos(int(n))

    async def fazer_um(id_: str) -> None:
        await _excluir_um_produto(session, id_uuid(id_), user, request)

    return await responder_lote(
        body,
        fazer_um=fazer_um,
        conferir_um=conferir_um,
        sessao=session,
        nomes=lambda ids: _nomes_produtos(session, ids),
    )


# --------------------------------------------------------------- product_links

@router.get("/product-links", response_model=list[ProductLinkOut])
async def list_product_links(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("produtos", "view"))],
    integration_id: UUID | None = Query(None),
    product_id: UUID | None = Query(None),
) -> list[ProductLinkOut]:
    stmt = select(ProductLink).where(user_scope(ProductLink, user))
    if integration_id:
        stmt = stmt.where(ProductLink.integration_id == integration_id)
    if product_id:
        stmt = stmt.where(ProductLink.product_id == product_id)
    rows = (
        await session.execute(stmt.order_by(ProductLink.updated_at.desc()))
    ).scalars().all()
    return [_to_link_out(link) for link in rows]


def _http_virtual(e: virtual_svc.EstoqueVirtualError) -> HTTPException:
    return HTTPException(e.status, detail={"code": e.code, "message": e.message})


@router.get("/product-links/{link_id}/estoque-virtual", response_model=EstoqueVirtualOut)
async def ver_estoque_virtual(
    link_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("produtos", "view"))],
) -> dict:
    """M-159: o estoque virtual de UM vínculo e o X da nota ("Sem o virtual o anúncio recebe X;
    com ele, recebe Y") com o saldo guardado agora — não envia nada nem lê o Bling. Cerca da
    equipe: vínculo de conta fora dela responde 404."""
    try:
        return await virtual_svc.consultar(session, user, link_id)
    except virtual_svc.EstoqueVirtualError as e:
        raise _http_virtual(e) from e


@router.api_route(
    "/product-links/{link_id}/estoque-virtual",
    methods=["POST", "PATCH"],
    response_model=EstoqueVirtualOut,
)
async def mudar_estoque_virtual(
    link_id: UUID,
    body: EstoqueVirtualIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("produtos", "edit"))],
) -> dict:
    """M-159: liga, desliga ou muda o número do estoque virtual de UM vínculo
    (`{ligado: bool, numero: int|null}`). Ligado, o anúncio recebe o menor entre o que receberia e
    o número. Grava quem e quando e envia na hora o estoque desse vínculo como o sincronizar
    individual (modo férias segue congelado; envio pulado ou com erro vale no próximo). POST e
    PATCH são o mesmo (o `davinciPost` do ERP só faz POST). Recusa (422 `estoque_virtual_invalido`,
    com o motivo em português): número negativo, fracionado, não-número, ligar sem número."""
    try:
        return await virtual_svc.definir(
            session, user, link_id, ligado=body.ligado, numero=body.numero
        )
    except virtual_svc.EstoqueVirtualError as e:
        raise _http_virtual(e) from e


@router.delete("/product-links/{link_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_product_link(
    link_id: UUID,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("produtos", "delete"))],
) -> None:
    target = (
        await session.execute(
            select(
                ProductLink.product_id, ProductLink.platform,
                ProductLink.external_id, ProductLink.variation_id,
                ProductLink.integration_id, ProductLink.external_sku,
            ).where(and_(ProductLink.id == link_id, user_scope(ProductLink, user)))
        )
    ).one_or_none()
    res = await session.execute(
        delete(ProductLink).where(
            and_(ProductLink.id == link_id, user_scope(ProductLink, user))
        )
    )
    if res.rowcount == 0:
        raise HTTPException(404, detail={"code": "product_link_not_found"})
    await session.commit()
    logger.info(
        "product_link_deleted",
        actor_user_id=str(user.id),
        actor_email=user.email,
        link_id=str(link_id),
        product_id=str(target.product_id) if target else None,
        platform=target.platform.value if target else None,
        external_id=target.external_id if target else None,
        variation_id=target.variation_id if target else None,
        integration_id=str(target.integration_id) if target else None,
        external_sku=target.external_sku if target else None,
        **_audit_request_ctx(request),
    )
    return None


@router.post("/product-links/bulk-delete")
async def bulk_delete_product_links(
    body: BulkLinkDeleteIn,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("produtos", "delete"))],
) -> dict:
    """Delete many product_links in ONE statement, scoped to the caller (same
    user-scoping as the single-link delete). The front sends the checked link
    ids from a product's expanded row and removes them from local state on
    success — no full-grid refetch. `sync_logs.product_link_id` is ON DELETE
    SET NULL and now indexed (migration 0168), so the cascade is cheap."""
    # Snapshot for the audit trail (which links, scoped to this user).
    snapshot = (
        await session.execute(
            select(
                ProductLink.id, ProductLink.product_id, ProductLink.platform,
                ProductLink.external_id, ProductLink.integration_id,
            ).where(
                and_(ProductLink.id.in_(body.link_ids), user_scope(ProductLink, user))
            )
        )
    ).all()

    res = await session.execute(
        delete(ProductLink).where(
            and_(ProductLink.id.in_(body.link_ids), user_scope(ProductLink, user))
        )
    )
    await session.commit()

    deleted_ids = [str(r.id) for r in snapshot]
    logger.info(
        "product_links_bulk_deleted",
        actor_user_id=str(user.id),
        actor_email=user.email,
        requested=len(body.link_ids),
        deleted=res.rowcount or 0,
        deleted_link_ids=deleted_ids[:50],
        **_audit_request_ctx(request),
    )
    return {"deleted": res.rowcount or 0, "deleted_ids": deleted_ids}
