"""Vínculo manual por variação (M-158, 29/11/2026).

Pedido do Harry (aprovado na Prévia 58): "quando o sistema não encontrar o SKU do produto anunciado,
vai poder vincular manualmente". UMA variação (ou o anúncio sem variação) de qualquer plataforma,
menos Bling, é ligada a um produto ATIVO escolhido à mão, mesmo com SKU diferente. O vínculo fica
"manual" e nenhum caminho automático o move nem o apaga; desfeito à mão, a chave fica marcada
(`vinculo_desfeito`) e o automático não a refaz.

Regras (itens do pedido):
  2. Registro na chave (ex.: de produto excluído) → MOVE mantendo o id, como o repoint
     (`auto_link._repoint_link`); senão cria. Só produto 'A'.
  3. Guarda o automático de antes (produto ou nenhum); escolhido de novo esse produto, a origem
     volta a "automatico".
  4. Desfazer: automático de antes de produto EXCLUÍDO → o registro volta a ele (envia 0 na hora);
     nenhum → apaga; ativo/inativo (ou o próprio automático) → apaga e marca a chave como desfeita
     à mão até escolherem um produto.
  6. Ao vincular, trocar ou voltar ao excluído, envia na hora pelo envio normal
     (`SyncOrchestrator`, o do sincronizar individual: force, Bling relido, inclui morto), e a
     resposta traz o vínculo como ficou — a tela não espera a cópia.
  7. Sem a trava do automático para Magalu não publicada (`auto_link._link_via_listings`): o
     `MagaluClient.update_stock` não olha o status do SKU; manda o PATCH como para qualquer anúncio
     e o resultado (aceito ou recusado pela Magalu) volta em `envio` e fica no vínculo.

Os caminhos automáticos usam `eh_manual` e `chaves_desfeitas` daqui (item 5).

Nada aqui chama marketplace por conta própria: o único envio é o do `SyncOrchestrator`.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    BackgroundJob,
    BackgroundJobStatus,
    BackgroundJobType,
    Integration,
    IntegrationPlatform,
    LinkSyncStatus,
    Listing,
    ListingVariation,
    Product,
    ProductLink,
    SyncLog,
    User,
    VinculoDesfeito,
)
from app.models.product import ORIGEM_AUTOMATICO, ORIGEM_MANUAL
from app.services.estoque_virtual import apagar_da_linha as apagar_virtual_da_linha
from app.services.quem_fez import nome_do_usuario

logger = structlog.get_logger()

AVISO_DESFEITO = "Para voltar, marque o produto de novo."
AVISO_FLEX = (
    "Sem vínculo vivo nesta variação, o robô do Flex pode desligar o Flex do anúncio, e ele não "
    "religa sozinho."
)
_PLATAFORMAS_FLEX = {IntegrationPlatform.ML, IntegrationPlatform.SHOPEE}
_SITUACAO = {"A": "ativo", "I": "inativo", "E": "excluído"}

# Resultado de `desfazer` (campo `acao` da resposta).
ACAO_VOLTOU_AO_EXCLUIDO = "voltou_ao_excluido"
ACAO_APAGADO = "apagado"
ACAO_DESFEITO_A_MAO = "desfeito_a_mao"
ACAO_JA_SEM_VINCULO = "ja_sem_vinculo"


class VinculoError(Exception):
    """Recusa com o motivo em português (a rota vira HTTPException com `code` e `message`)."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def _agora() -> datetime:
    return datetime.now(UTC)


# --------------------------------------------------------------------------- guardas (item 5)


def eh_manual(link: ProductLink | None) -> bool:
    """O vínculo foi escolhido à mão? (o automático não move nem apaga)."""
    return link is not None and (link.origem or ORIGEM_AUTOMATICO) == ORIGEM_MANUAL


async def chaves_desfeitas(session: AsyncSession, integration_id: UUID) -> set[tuple[str, str]]:
    """As chaves (external_id, variation_id ou '') desfeitas à mão nesta conta — o automático não
    cria vínculo nelas. Carregadas uma vez por conta, como o `existing_by_key` dos adaptadores."""
    rows = await session.execute(
        select(VinculoDesfeito.external_id, VinculoDesfeito.variation_id).where(
            VinculoDesfeito.integration_id == integration_id
        )
    )
    return {(ext or "", var or "") for ext, var in rows.all()}


# --------------------------------------------------------------------------- chave


def normalizar_chave(
    platform: IntegrationPlatform, external_id: str | None, variation_id: str | None
) -> tuple[str, str | None]:
    """A chave como o DaVinci grava: espaços fora; variação vazia = sem variação. Shopee: o formato
    legado "item_model" vira (item, model) e o anúncio sem modelo é a variação '0' (P-103) — é a
    chave que o Vincular grava."""
    ext = (external_id or "").strip()
    var = (variation_id or "").strip() or None
    if platform == IntegrationPlatform.SHOPEE:
        if var is None and "_" in ext:
            base, _, model = ext.partition("_")
            if base.isdigit() and model.isdigit():
                ext, var = base, model
        if var is None:
            var = "0"
    return ext, var


def _condicao_chave(modelo, platform: IntegrationPlatform, ext: str, var: str | None):
    """WHERE da chave em `product_links`/`listing_variations`/`vinculo_desfeito`, com os apelidos
    da Shopee: (item, model) também casa "item_model" sem variação; (item, '0') também casa (item,
    sem variação) — o envio da Shopee trata os dois como o modelo 0."""
    exata = and_(modelo.external_id == ext, func.coalesce(modelo.variation_id, "") == (var or ""))
    if platform != IntegrationPlatform.SHOPEE or var is None:
        return exata
    if var == "0":
        return or_(exata, and_(modelo.external_id == ext, modelo.variation_id.is_(None)))
    return or_(
        exata,
        and_(modelo.external_id == f"{ext}_{var}", func.coalesce(modelo.variation_id, "") == ""),
    )


async def _vinculo_na_chave(
    session: AsyncSession, integ: Integration, ext: str, var: str | None
) -> ProductLink | None:
    rows = (
        (
            await session.execute(
                select(ProductLink).where(
                    ProductLink.integration_id == integ.id,
                    ProductLink.platform == integ.platform,
                    _condicao_chave(ProductLink, integ.platform, ext, var),
                )
            )
        )
        .scalars()
        .all()
    )
    if not rows:
        return None
    # O índice único inclui o user_id: com mais de um (não acontece hoje), vale o do dono da conta
    # e, entre iguais, o de chave exata.
    rows.sort(
        key=lambda pl: (
            pl.user_id != integ.user_id,
            not (pl.external_id == ext and (pl.variation_id or "") == (var or "")),
        )
    )
    return rows[0]


async def _desfeito_na_chave(
    session: AsyncSession, integ: Integration, ext: str, var: str | None
) -> VinculoDesfeito | None:
    return (
        await session.execute(
            select(VinculoDesfeito).where(
                VinculoDesfeito.integration_id == integ.id,
                VinculoDesfeito.platform == integ.platform,
                VinculoDesfeito.external_id == ext,
                func.coalesce(VinculoDesfeito.variation_id, "") == (var or ""),
            )
        )
    ).scalar_one_or_none()


async def _o_que_a_loja_mostra(
    session: AsyncSession,
    integ: Integration,
    ext: str,
    var: str | None,
    *,
    link: ProductLink | None,
    pediu_sem_variacao: bool,
) -> dict[str, Any]:
    """O que se sabe do anúncio na chave: SKU da loja, nome, tipo, estoque e status lidos.

    A chave tem de existir (evita vínculo de digitação): na `listing_variations` (M-157), na
    `listings` (o anúncio; antes da 1ª leitura da conta por variação) ou já como vínculo. Quando a
    `listing_variations` conhece o anúncio por variação, a variação tem de estar lá."""
    linhas = (
        (
            await session.execute(
                select(ListingVariation).where(
                    ListingVariation.integration_id == integ.id,
                    ListingVariation.platform == integ.platform,
                    ListingVariation.external_id == ext,
                )
            )
        )
        .scalars()
        .all()
    )
    lv = next((r for r in linhas if (r.variation_id or "") == (var or "")), None)
    if lv is None and integ.platform == IntegrationPlatform.SHOPEE and var == "0":
        lv = next((r for r in linhas if r.variation_id is None and not r.variacoes_nao_lidas), None)
    if lv is None and linhas and link is None:
        if any(r.variacoes_nao_lidas for r in linhas) and (
            pediu_sem_variacao or not any(r.variation_id for r in linhas)
        ):
            raise VinculoError(
                409,
                "variacoes_nao_lidas",
                "As variações deste anúncio ainda não foram lidas: atualize a conta e escolha a "
                "variação.",
            )
        raise VinculoError(
            404,
            "variacao_nao_encontrada",
            f"A variação {var or '(sem variação)'} não existe no anúncio {ext} desta conta.",
        )
    listing = None
    if lv is None:
        candidatos = [ext]
        if integ.platform == IntegrationPlatform.SHOPEE and var and var != "0":
            candidatos.append(f"{ext}_{var}")
        listing = (
            (
                await session.execute(
                    select(Listing)
                    .where(Listing.integration_id == integ.id, Listing.external_id.in_(candidatos))
                    .order_by(Listing.imported_at.desc())
                )
            )
            .scalars()
            .first()
        )
    if lv is None and listing is None and link is None:
        raise VinculoError(
            404,
            "anuncio_nao_encontrado",
            f"O anúncio {ext} não foi encontrado nesta conta (nem na lista lida da loja, nem nos "
            "vínculos).",
        )
    if lv is not None:
        return {
            "sku_loja": lv.sku_loja,
            "titulo": lv.titulo,
            "listing_type": lv.listing_type,
            "estoque_loja": lv.estoque_loja,
            "status_loja": lv.status_loja,
            "sumiu_em": lv.sumiu_em,
        }
    if listing is not None:
        return {
            "sku_loja": listing.sku,
            "titulo": listing.title,
            "listing_type": listing.listing_type,
            "estoque_loja": listing.stock,
            "status_loja": str((listing.raw_data or {}).get("status") or "") or None,
            "sumiu_em": None,
        }
    return {
        "sku_loja": link.external_sku if link else None,
        "titulo": link.listing_title if link else None,
        "listing_type": link.listing_type if link else None,
        "estoque_loja": link.stock if link else None,
        "status_loja": link.anuncio_status if link else None,
        "sumiu_em": None,
    }


# --------------------------------------------------------------------------- conta e produto


async def _conta(session: AsyncSession, user: User, integration_id: UUID) -> Integration:
    """A conta da chave: existe, não é Bling, não está arquivada e está na cerca da equipe de quem
    pede (fora da cerca responde 404, como se não existisse)."""
    from app.deps.team_scope import resolve_team_scope

    integ = await session.get(Integration, integration_id)
    if integ is not None:
        scope = await resolve_team_scope(session, user)
        if not scope.unrestricted and integ.id not in scope.integration_ids:
            integ = None
    if integ is None:
        raise VinculoError(404, "conta_nao_encontrada", "Conta não encontrada.")
    if integ.platform == IntegrationPlatform.BLING:
        raise VinculoError(
            409, "conta_bling", "O Bling não tem anúncio: vínculo manual é só de marketplace."
        )
    if integ.archived_at is not None:
        raise VinculoError(
            409,
            "conta_arquivada",
            f"A conta {integ.name} está arquivada: o DaVinci não envia estoque para ela.",
        )
    return integ


def _rotulo_situacao(situacao: str | None) -> str:
    return _SITUACAO.get((situacao or "").upper(), "com situação desconhecida")


async def _produto_ativo(session: AsyncSession, product_id: UUID) -> Product:
    product = await session.get(Product, product_id)
    if product is None:
        raise VinculoError(404, "produto_nao_encontrado", "Produto não encontrado.")
    if (product.situacao or "") != "A":
        raise VinculoError(
            409,
            "produto_nao_ativo",
            f"{product.sku} está {_rotulo_situacao(product.situacao)} "
            f"({product.situacao or '—'}): só produto ativo pode ser vinculado.",
        )
    return product


def _sku_do_vinculo(integ: Integration, product: Product, loja: dict[str, Any], atual: str | None):
    """`external_sku` do vínculo: na Magalu, o SKU do produto (é o que o Vincular grava, com os '+'
    do kit — o envio usa o `external_id`); nas outras, o SKU que a loja mostra (o ML re-resolve a
    variação por ele; no Carrefour é o `shop_sku` da oferta, pelo qual a carga e a conferência
    OF22 acham a oferta — o envio do Carrefour aceita esse SKU diferente do produto só no vínculo
    manual: `carrefour_offer_write.sku_do_vinculo_vale`)."""
    if integ.platform == IntegrationPlatform.MAGALU:
        return product.sku
    return (loja.get("sku_loja") or "").strip() or atual


# --------------------------------------------------------------------------- envio (item 6)


async def enviar_estoque(
    session: AsyncSession,
    user: User,
    product: Product,
    link: ProductLink,
    *,
    trigger: str,
    zerar: bool = False,
) -> dict[str, Any]:
    """Envia na hora o estoque do vínculo pelo envio normal — o mesmo do sincronizar individual
    (`routers/sync.py:sync_product`): job SYNC_PRODUCT, `force`, Bling relido antes, vínculo morto
    incluído (se der certo, revive). Só o vínculo e o vínculo do Bling do produto entram.

    `zerar` (M-616): o anúncio recebe 0 seja qual for o saldo do produto, sem reler o Bling (só
    este vínculo entra). De `user` só o id é usado.

    Devolve o resultado do envio deste vínculo (o SyncLog que ele gravou)."""
    from app.services.sync_orchestrator import SyncOrchestrator

    job = BackgroundJob(
        type=BackgroundJobType.SYNC_PRODUCT,
        status=BackgroundJobStatus.PENDING,
        created_by=user.id,
        payload={
            "product_id": str(product.id),
            "integration_ids": [str(link.integration_id)],
            "trigger": trigger,
            "link_id": str(link.id),
        },
    )
    session.add(job)
    await session.flush()
    bling_ids = (
        []
        if zerar
        else (
            await session.execute(
                select(ProductLink.id).where(
                    ProductLink.product_id == product.id,
                    ProductLink.platform == IntegrationPlatform.BLING,
                )
            )
        )
        .scalars()
        .all()
    )
    link_id = link.id
    job_id = job.id
    try:
        orch = SyncOrchestrator(
            session,
            user_id=user.id,
            job=job,
            force=True,
            force_bling_refresh=not zerar,
            incluir_mortos=True,
            zerar=zerar,
        )
        await orch.run([product], only_link_ids=[link_id, *bling_ids])
    except Exception as e:  # noqa: BLE001 — o vínculo já está gravado; a resposta diz que o envio falhou
        logger.warning("vinculo_manual_envio_falhou", link_id=str(link_id), err=str(e)[:300])
        await session.rollback()
        return {
            "job_id": str(job_id),
            "status": "falhou",
            "error_code": "envio_falhou",
            "detalhe": f"O vínculo foi gravado, mas o envio do estoque falhou: {str(e)[:200]}",
            "enviado": None,
            "estoque_antes": None,
            "estoque_depois": None,
        }
    log = (
        await session.execute(
            select(SyncLog)
            .where(SyncLog.job_id == job_id, SyncLog.product_link_id == link_id)
            .order_by(SyncLog.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if log is None:
        return {
            "job_id": str(job_id),
            "status": "nao_enviado",
            "error_code": None,
            "detalhe": "O envio não passou por este vínculo.",
            "enviado": None,
            "estoque_antes": None,
            "estoque_depois": None,
        }
    status = log.status.value if hasattr(log.status, "value") else str(log.status)
    return {
        "job_id": str(job_id),
        "status": status,
        "error_code": log.error_code,
        "detalhe": log.error_detail,
        "enviado": (log.payload or {}).get("requested_stock"),
        "estoque_antes": log.qty_before,
        "estoque_depois": log.qty_after,
    }


# --------------------------------------------------------------------------- resposta


async def vinculo_out(session: AsyncSession, link: ProductLink) -> dict[str, Any]:
    """O vínculo como ficou, com o produto, a origem e quem a definiu (a linha da tela muda com
    isto, sem esperar a cópia)."""
    await session.refresh(link)
    product = await session.get(Product, link.product_id)
    anterior = (
        await session.get(Product, link.auto_anterior_product_id)
        if link.auto_anterior_product_id
        else None
    )
    quem = await session.get(User, link.origem_por) if link.origem_por else None
    quem_virtual = (
        await session.get(User, link.estoque_virtual_por) if link.estoque_virtual_por else None
    )
    return {
        "id": link.id,
        "product_id": link.product_id,
        "integration_id": link.integration_id,
        "store_id": link.store_id,
        "platform": link.platform.value,
        "external_id": link.external_id,
        "variation_id": link.variation_id,
        "external_sku": link.external_sku,
        "listing_title": link.listing_title,
        "listing_type": link.listing_type,
        "stock": link.stock,
        "price": link.price,
        "last_sync_status": link.last_sync_status.value,
        "last_sync_at": link.last_sync_at,
        "last_error": link.last_error,
        "morto_desde": link.morto_desde,
        "morto_motivo": link.morto_motivo,
        "created_at": link.created_at,
        "updated_at": link.updated_at,
        "origem": link.origem,
        "origem_por": link.origem_por,
        "origem_por_nome": nome_do_usuario(quem) if quem else None,
        "origem_em": link.origem_em,
        "auto_anterior_product_id": link.auto_anterior_product_id,
        "auto_anterior_sku": anterior.sku if anterior else None,
        # M-159: o estoque virtual da linha (o número só vale com `estoque_virtual_ligado`).
        "estoque_virtual_ligado": bool(link.estoque_virtual_ligado),
        "estoque_virtual": link.estoque_virtual,
        "estoque_virtual_por": link.estoque_virtual_por,
        "estoque_virtual_por_nome": nome_do_usuario(quem_virtual) if quem_virtual else None,
        "estoque_virtual_em": link.estoque_virtual_em,
        "produto_sku": product.sku if product else None,
        "produto_nome": product.name if product else None,
        "produto_situacao": product.situacao if product else None,
        "situacao": "Vinculado" if product and product.situacao != "E" else "Sem vínculo",
    }


def _juntar(avisos: list[str]) -> str | None:
    return " ".join(avisos) if avisos else None


# ----------------------------------------------------------------- vincular (itens 2, 3, 6, 7)


async def vincular(
    session: AsyncSession,
    user: User,
    *,
    integration_id: UUID,
    external_id: str,
    variation_id: str | None,
    product_id: UUID,
) -> dict[str, Any]:
    integ = await _conta(session, user, integration_id)
    ext, var = normalizar_chave(integ.platform, external_id, variation_id)
    if not ext:
        raise VinculoError(422, "anuncio_vazio", "Informe o anúncio.")
    product = await _produto_ativo(session, product_id)
    # M-813: o anúncio na lixeira do Estoque › Anúncios só volta restaurado (o vínculo o traria de
    # volta à aba com a lixeira ainda dizendo que ele saiu).
    from app.services.anuncios_lixeira import lixeira_da_conta

    if (await lixeira_da_conta(session, integ.id)).tem(integ.platform, ext, var):
        raise VinculoError(
            409,
            "na_lixeira",
            "Este anúncio está na lixeira do Estoque › Anúncios: restaure-o antes de vincular.",
        )
    link = await _vinculo_na_chave(session, integ, ext, var)
    loja = await _o_que_a_loja_mostra(
        session, integ, ext, var, link=link, pediu_sem_variacao=not (variation_id or "").strip()
    )
    desfeito = await _desfeito_na_chave(session, integ, ext, var)

    # Item 3: o automático de antes (produto ou nenhum).
    if link is not None:
        auto_antes = link.auto_anterior_product_id if eh_manual(link) else link.product_id
    else:
        auto_antes = desfeito.auto_anterior_product_id if desfeito is not None else None
    if auto_antes is not None and auto_antes == product.id:
        origem, auto_anterior = ORIGEM_AUTOMATICO, None
    else:
        origem, auto_anterior = ORIGEM_MANUAL, auto_antes

    agora = _agora()
    if link is not None:
        de_product_id = link.product_id
        acao = "mantido" if link.product_id == product.id else "movido"
        # MOVE o mesmo registro (id, chave, estoque já enviado e o resto ficam), como o repoint.
        link.product_id = product.id
        link.external_sku = _sku_do_vinculo(integ, product, loja, link.external_sku)
        if loja.get("titulo"):
            link.listing_title = loja["titulo"]
        if loja.get("listing_type"):
            link.listing_type = loja["listing_type"]
        link.last_sync_status = LinkSyncStatus.PENDING
        link.last_error = None
    else:
        de_product_id = None
        acao = "criado"
        link = ProductLink(
            user_id=integ.user_id,
            product_id=product.id,
            integration_id=integ.id,
            store_id=integ.store_id,
            platform=integ.platform,
            external_id=ext,
            variation_id=var,
            external_sku=_sku_do_vinculo(integ, product, loja, None),
            listing_title=loja.get("titulo"),
            listing_type=loja.get("listing_type"),
            # O número lido da loja, como os adaptadores do Vincular; o envio de agora o atualiza.
            stock=loja.get("estoque_loja"),
            last_sync_status=LinkSyncStatus.PENDING,
        )
        session.add(link)
    link.origem = origem
    link.auto_anterior_product_id = auto_anterior
    link.origem_por = user.id
    link.origem_em = agora
    if desfeito is not None:
        await session.delete(desfeito)
    await session.commit()
    logger.info(
        "vinculo_manual_gravado",
        link_id=str(link.id),
        acao=acao,
        origem=origem,
        integration_id=str(integ.id),
        external_id=ext,
        variation_id=var,
        de=str(de_product_id) if de_product_id else None,
        para=str(product.id),
        actor_user_id=str(user.id),
    )

    avisos: list[str] = []
    status_loja = (loja.get("status_loja") or "").strip()
    nao_publicado = status_loja.upper() not in ("", "PUBLISHED")
    if integ.platform == IntegrationPlatform.MAGALU and nao_publicado:
        # Item 7: sem a trava do automático para Magalu não publicada.
        avisos.append(
            f"Na Magalu este anúncio está {status_loja} (não publicado): o estoque é enviado mesmo "
            "assim, como a qualquer anúncio; a Magalu aceita ou recusa, e o resultado está no "
            "envio."
        )
    if loja.get("sumiu_em") is not None:
        avisos.append(
            "Este anúncio não apareceu na última leitura completa da loja (sumiu da loja): confira "
            "se ele ainda existe."
        )
    envio = await enviar_estoque(session, user, product, link, trigger="vinculo_manual")
    return {
        "acao": acao,
        "vinculo": await vinculo_out(session, link),
        "envio": envio,
        "aviso": _juntar(avisos),
        "avisos": avisos,
    }


# --------------------------------------------------------------------------- desfazer (item 4)


async def _limpar_produto_da_lista(
    session: AsyncSession, integ: Integration, ext: str, product_id: UUID
) -> None:
    """Magalu (um anúncio = um SKU = uma chave): o `listings.product_id` que ainda aponta para o
    produto do vínculo apagado sai — senão a promoção da lista (`_create_product_links_for_matched`,
    que na Magalu não exige SKU igual) recriaria o vínculo desfeito no próximo importar."""
    if integ.platform != IntegrationPlatform.MAGALU:
        return
    await session.execute(
        update(Listing)
        .where(
            Listing.integration_id == integ.id,
            Listing.external_id == ext,
            Listing.product_id == product_id,
        )
        .values(product_id=None)
    )


async def desfazer(
    session: AsyncSession,
    user: User,
    *,
    integration_id: UUID,
    external_id: str,
    variation_id: str | None,
) -> dict[str, Any]:
    integ = await _conta(session, user, integration_id)
    ext, var = normalizar_chave(integ.platform, external_id, variation_id)
    if not ext:
        raise VinculoError(422, "anuncio_vazio", "Informe o anúncio.")
    link = await _vinculo_na_chave(session, integ, ext, var)
    desfeito = await _desfeito_na_chave(session, integ, ext, var)
    flex = [AVISO_FLEX] if integ.platform in _PLATAFORMAS_FLEX else []

    def _resposta(acao, *, vinculo=None, envio=None, desfeito_a_mao=False, avisos=(), estoque=None):
        avisos = list(avisos)
        return {
            "acao": acao,
            "vinculo": vinculo,
            "situacao": (vinculo or {}).get("situacao") or "Sem vínculo",
            "desfeito_a_mao": desfeito_a_mao,
            "envio": envio,
            "estoque_no_anuncio": estoque,
            "aviso": _juntar(avisos),
            "avisos": avisos,
        }

    if link is None:
        return _resposta(
            ACAO_JA_SEM_VINCULO,
            desfeito_a_mao=desfeito is not None,
            avisos=[AVISO_DESFEITO] if desfeito is not None else [],
        )

    atual = await session.get(Product, link.product_id)
    if not eh_manual(link) and atual is not None and atual.situacao == "E":
        # Automático de produto excluído: a linha já é "Sem vínculo"; nada muda.
        return _resposta(
            ACAO_JA_SEM_VINCULO, vinculo=await vinculo_out(session, link), estoque=link.stock
        )

    anterior: Product | None = None
    if eh_manual(link):
        if link.auto_anterior_product_id is not None:
            anterior = await session.get(Product, link.auto_anterior_product_id)
    else:
        anterior = atual  # o próprio automático

    agora = _agora()
    if eh_manual(link) and anterior is not None and anterior.situacao == "E":
        # Volta o registro ao automático de antes (produto excluído) e envia 0 na hora.
        link.product_id = anterior.id
        if integ.platform == IntegrationPlatform.MAGALU:
            link.external_sku = anterior.sku
        link.origem = ORIGEM_AUTOMATICO
        link.auto_anterior_product_id = None
        link.origem_por = user.id
        link.origem_em = agora
        link.last_sync_status = LinkSyncStatus.PENDING
        link.last_error = None
        # M-159 item 5: desfazer o vínculo apaga o estoque virtual dele (aqui o registro fica,
        # voltando ao automático de produto excluído; nos outros caminhos a linha é apagada).
        apagar_virtual_da_linha(link, user)
        await session.commit()
        logger.info(
            "vinculo_manual_desfeito",
            link_id=str(link.id),
            acao=ACAO_VOLTOU_AO_EXCLUIDO,
            para=str(anterior.id),
            actor_user_id=str(user.id),
        )
        envio = await enviar_estoque(
            session, user, anterior, link, trigger="vinculo_manual_desfazer"
        )
        return _resposta(
            ACAO_VOLTOU_AO_EXCLUIDO,
            vinculo=await vinculo_out(session, link),
            envio=envio,
            avisos=flex,
            estoque=link.stock,
        )

    # Apaga o vínculo; o anúncio fica com o último número enviado.
    ultimo_produto = link.product_id
    estoque = link.stock
    link_id = link.id
    await session.delete(link)
    marca = anterior is not None
    if marca:
        if desfeito is None:
            desfeito = VinculoDesfeito(
                integration_id=integ.id,
                platform=integ.platform,
                external_id=ext,
                variation_id=var,
            )
            session.add(desfeito)
        desfeito.auto_anterior_product_id = anterior.id
        desfeito.ultimo_product_id = ultimo_produto
        desfeito.desfeito_por = user.id
        desfeito.desfeito_em = agora
    await _limpar_produto_da_lista(session, integ, ext, ultimo_produto)
    await session.commit()
    acao = ACAO_DESFEITO_A_MAO if marca else ACAO_APAGADO
    logger.info(
        "vinculo_manual_desfeito",
        link_id=str(link_id),
        acao=acao,
        integration_id=str(integ.id),
        external_id=ext,
        variation_id=var,
        product_id=str(ultimo_produto),
        actor_user_id=str(user.id),
    )
    avisos = [
        f"O anúncio fica com o último estoque enviado ({estoque if estoque is not None else '—'})."
    ]
    if marca:
        avisos.insert(0, AVISO_DESFEITO)
    return _resposta(acao, desfeito_a_mao=marca, avisos=[*avisos, *flex], estoque=estoque)


# ------------------------------------------------- produto excluído no cadastro (M-616)
#
# 08/12/2026 (M-616, Prévia 113; pedido do dono em 07/12: "Se o produto for excluído e ele estiver
# atrelado a um anúncio, você tira o vínculo do anúncio porque o produto não existe mais").
#
# `desfazer_por_produtos` recebe os códigos com a tag, como no cadastro (dg1021.pi,
# dg1021.pi+a001.pi, z2817.mala), acha os produtos do DaVinci com EXATAMENTE esses códigos (sem
# diferenciar maiúscula; outra tag do mesmo número é outro produto) e, para cada vínculo deles que
# não é do Bling:
#   - o anúncio com estoque na loja (ou último enviado) acima de 0 recebe 0 antes;
#   - o vínculo é apagado, sem voltar ao automático anterior, e a chave fica marcada em
#     `vinculo_desfeito` (sempre: também o manual sem automático anterior e o automático de produto
#     "E"), para o automático não religar;
#   - exceção: o SKU do anúncio na loja é o código de OUTRO produto ativo → sem 0 e sem marca, o
#     vínculo vai na hora para esse produto (o que o automático faria) e o estoque dele é enviado;
#   - a loja recusou o 0 (ex.: ML em revisão): o vínculo fica e volta "falhou", com o motivo.
# Gravando (`simular=False`), só entra código que já está "deleted" no cadastro do ERP — a mesma
# leitura da M-615/M-618 (produto_excluido_copia.excluidos_no_cadastro); os outros voltam em
# `ignorados`. Simulando, lista o que aconteceria com os códigos dados (a janela da lixeira
# pergunta ANTES de excluir).
#
# Quem chama: o servidor, logo depois de cada exclusão (produtos_excluidos.vinculos, pelo vigia);
# a rota POST /api/vinculos/desfazer-por-produtos; a rede de segurança (`rede_produto_excluido`,
# depois da varredura das 10h, atrás da chave `vinculos_rede_produto_excluido`); e a limpeza única
# (scripts/vinculos_excluidos_limpeza_m616). Vale para todas as contas.

ACAO_P_ZERAR = "zerar_e_desfazer"
ACAO_P_DESFAZER = "desfazer"
ACAO_P_REVINCULAR = "revincular"
RESULTADO_SIMULADO = "simulado"
RESULTADO_DESFEITO = "desfeito"
RESULTADO_REVINCULADO = "revinculado"
RESULTADO_FALHOU = "falhou"
SITUACAO_ERP_FORA = "erp_fora"
# Outra gravação (a janela da lixeira ou o vigia) não terminou no prazo: nada mudou, mande de novo
# (o mesmo texto de linhas_do_cadastro_acerto.OCUPADO, que o vigia já entende).
SITUACAO_OCUPADO = "ocupado"
_TRAVA = "vinculos:produto_excluido:gravando"
_TRAVA_VALE_S = 900
_TRAVA_ESPERA_S = 150.0
_TRAVA_PASSO_S = 1.0
TRIGGER_PRODUTO_EXCLUIDO = "produto_excluido_vinculo"
ATOR_ERP_RELEITURA = "vinculos"
_ROTA_RELEITURA = "/api/erp-local/anuncios/releitura"
_PEDACO_CODIGOS = 1000
# Os testes ligam aqui o próprio app do ERP (ou um de mentira); em produção, a rede interna.
_TRANSPORTE_ERP: Any = None


class _Quem:
    """Quem assina o envio (o SyncOrchestrator e o job só usam o id)."""

    def __init__(self, id_: UUID) -> None:
        self.id = id_


def _chave_codigo(codigo: object) -> str:
    return str(codigo or "").strip().lower()


def _codigos_unicos(codigos) -> list[str]:
    out: dict[str, None] = {}
    for c in codigos or ():
        k = _chave_codigo(c)
        if k:
            out.setdefault(k, None)
    return list(out)


async def _produtos_dos_codigos(session: AsyncSession, codigos: list[str]) -> list[Product]:
    achados: list[Product] = []
    for i in range(0, len(codigos), _PEDACO_CODIGOS):
        pedaco = codigos[i : i + _PEDACO_CODIGOS]
        achados.extend(
            (
                await session.execute(
                    select(Product).where(func.lower(func.btrim(Product.sku)).in_(pedaco))
                )
            )
            .scalars()
            .all()
        )
    return achados


async def _o_que_a_loja_diz(session: AsyncSession, links: list[ProductLink]) -> dict[UUID, Any]:
    """{id do vínculo: a linha da `listing_variations` da chave dele} (o SKU, o estoque e a
    situação que a aba Anúncios mostra). Sem linha lida, vale o que o vínculo guarda."""
    por_conta: dict[UUID, set[str]] = {}
    for link in links:
        ext = (link.external_id or "").strip()
        por_conta.setdefault(link.integration_id, set()).add(ext)
        if link.platform == IntegrationPlatform.SHOPEE and "_" in ext:
            por_conta[link.integration_id].add(ext.partition("_")[0])
    lidas: dict[tuple[UUID, str, str], Any] = {}
    for conta, exts in por_conta.items():
        lista = sorted(exts)
        for i in range(0, len(lista), _PEDACO_CODIGOS):
            for lv in (
                (
                    await session.execute(
                        select(ListingVariation).where(
                            ListingVariation.integration_id == conta,
                            ListingVariation.external_id.in_(lista[i : i + _PEDACO_CODIGOS]),
                        )
                    )
                )
                .scalars()
                .all()
            ):
                lidas[(conta, lv.external_id or "", lv.variation_id or "")] = lv
    out: dict[UUID, Any] = {}
    for link in links:
        ext, var = normalizar_chave(link.platform, link.external_id, link.variation_id)
        tentativas = [(ext, var or "")]
        if link.platform == IntegrationPlatform.SHOPEE and var == "0":
            tentativas.append((ext, ""))
        for e, v in tentativas:
            lv = lidas.get((link.integration_id, e, v))
            if lv is not None:
                out[link.id] = lv
                break
    return out


def _positivo(valor: object) -> bool:
    try:
        return valor is not None and int(valor) > 0
    except (TypeError, ValueError):
        return False


async def _outros_ativos(
    session: AsyncSession, skus_loja: set[str], fora: set[str]
) -> dict[str, Product]:
    """{SKU da loja (minúsculo): o ÚNICO produto ativo ("A") do DaVinci com esse código}, sem os
    códigos de `fora` (os que estão sendo ou já foram excluídos no cadastro). Dois produtos com o
    mesmo código: nenhum (como o automático, que não liga SKU ambíguo)."""
    quer = sorted(s for s in skus_loja if s and s not in fora)
    por_sku: dict[str, list[Product]] = {}
    for p in await _produtos_dos_codigos(session, quer):
        if (p.situacao or "") == "A":
            por_sku.setdefault(_chave_codigo(p.sku), []).append(p)
    return {k: v[0] for k, v in por_sku.items() if len(v) == 1}


def _linha_do_anuncio(
    link: ProductLink, produto: Product, conta: Integration | None, loja: Any, outro: Product | None
) -> dict[str, Any]:
    estoque_loja = getattr(loja, "estoque_loja", None) if loja is not None else None
    sku_loja = (getattr(loja, "sku_loja", None) if loja is not None else None) or link.external_sku
    status = (
        getattr(loja, "status_loja", None) if loja is not None else None
    ) or link.anuncio_status
    if outro is not None:
        acao = ACAO_P_REVINCULAR
    elif link.morto_desde is None and (_positivo(estoque_loja) or _positivo(link.stock)):
        acao = ACAO_P_ZERAR
    else:
        acao = ACAO_P_DESFAZER
    return {
        "vinculo_id": str(link.id),
        "plataforma": link.platform.value,
        "integration_id": str(link.integration_id),
        "conta": conta.name if conta is not None else None,
        "conta_arquivada": bool(conta is not None and conta.archived_at is not None),
        "anuncio": link.external_id,
        "variacao": link.variation_id,
        "titulo": (getattr(loja, "titulo", None) if loja is not None else None)
        or link.listing_title,
        "sku_loja": sku_loja,
        "codigo_produto": produto.sku,
        "situacao_loja": status,
        "origem": link.origem or ORIGEM_AUTOMATICO,
        "estoque": estoque_loja if estoque_loja is not None else link.stock,
        "ultimo_enviado": link.stock,
        "acao": acao,
        "vai_para": outro.sku if outro is not None else None,
        "resultado": RESULTADO_SIMULADO,
        "motivo": None,
    }


async def _plano_por_produtos(
    session: AsyncSession, codigos: list[str], fora: set[str]
) -> list[tuple[ProductLink, Product, Integration | None, Product | None, dict[str, Any]]]:
    produtos = await _produtos_dos_codigos(session, codigos)
    if not produtos:
        return []
    por_id = {p.id: p for p in produtos}
    ids = list(por_id)
    links: list[ProductLink] = []
    for i in range(0, len(ids), _PEDACO_CODIGOS):
        links.extend(
            (
                await session.execute(
                    select(ProductLink)
                    .where(
                        ProductLink.product_id.in_(ids[i : i + _PEDACO_CODIGOS]),
                        ProductLink.platform != IntegrationPlatform.BLING,
                    )
                    .order_by(
                        ProductLink.platform,
                        ProductLink.integration_id,
                        ProductLink.external_id,
                        ProductLink.variation_id,
                    )
                )
            )
            .scalars()
            .all()
        )
    if not links:
        return []
    contas = {
        c.id: c
        for c in (
            await session.execute(
                select(Integration).where(
                    Integration.id.in_({link.integration_id for link in links})
                )
            )
        )
        .scalars()
        .all()
    }
    loja = await _o_que_a_loja_diz(session, links)

    def _sku_loja(link: ProductLink) -> str:
        if link.platform == IntegrationPlatform.MAGALU:
            return ""  # na Magalu o SKU do vínculo é o do próprio produto (`_sku_do_vinculo`)
        lv = loja.get(link.id)
        return _chave_codigo((getattr(lv, "sku_loja", None) if lv is not None else None) or "") or (
            _chave_codigo(link.external_sku)
        )

    outros = await _outros_ativos(session, {_sku_loja(link) for link in links}, fora)
    plano = []
    for link in links:
        produto = por_id[link.product_id]
        outro = outros.get(_sku_loja(link))
        if outro is not None and outro.id == produto.id:
            outro = None
        conta = contas.get(link.integration_id)
        plano.append(
            (
                link,
                produto,
                conta,
                outro,
                _linha_do_anuncio(link, produto, conta, loja.get(link.id), outro),
            )
        )
    return plano


def _motivo_do_envio(envio: dict[str, Any]) -> str:
    partes = [str(envio.get(k)) for k in ("error_code", "detalhe") if envio.get(k)]
    return (": ".join(partes) or f"envio {envio.get('status') or 'sem resposta'}")[:300]


async def _desfazer_um(
    session: AsyncSession,
    link: ProductLink,
    produto: Product,
    conta: Integration,
    outro: Product | None,
    linha: dict[str, Any],
    ator_id: UUID | None,
) -> None:
    """Grava UM vínculo do plano (cada um na sua transação); o resultado fica em `linha`."""
    quem = _Quem(ator_id or link.user_id)
    link_id = link.id
    if outro is not None:
        # O SKU da loja é o código de outro produto ativo: o vínculo vai para ele, automático.
        link.product_id = outro.id
        link.origem = ORIGEM_AUTOMATICO
        link.auto_anterior_product_id = None
        link.origem_por = ator_id
        link.origem_em = _agora()
        link.last_sync_status = LinkSyncStatus.PENDING
        link.last_error = None
        apagar_virtual_da_linha(link, quem)
        await session.commit()
        envio = await enviar_estoque(session, quem, outro, link, trigger=TRIGGER_PRODUTO_EXCLUIDO)
        linha.update(resultado=RESULTADO_REVINCULADO, envio=envio.get("status"))
        logger.info(
            "vinculo_produto_excluido",
            acao=ACAO_P_REVINCULAR,
            link_id=str(link_id),
            de=produto.sku,
            para=outro.sku,
        )
        return
    zerou = False
    if linha["acao"] == ACAO_P_ZERAR and conta.archived_at is None:
        envio = await enviar_estoque(
            session, quem, produto, link, trigger=TRIGGER_PRODUTO_EXCLUIDO, zerar=True
        )
        if envio.get("status") != LinkSyncStatus.OK.value:
            linha.update(resultado=RESULTADO_FALHOU, motivo=_motivo_do_envio(envio))
            logger.warning(
                "vinculo_produto_excluido_zero_recusado",
                link_id=str(link_id),
                codigo=produto.sku,
                motivo=linha["motivo"],
            )
            return
        zerou = True
        link = await session.get(ProductLink, link_id)
        if link is None:
            linha.update(resultado=RESULTADO_DESFEITO, zerou=True)
            return
    ext, var = normalizar_chave(conta.platform, link.external_id, link.variation_id)
    anterior_id = link.auto_anterior_product_id if eh_manual(link) else link.product_id
    ultimo = link.product_id
    desfeito = await _desfeito_na_chave(session, conta, ext, var)
    if desfeito is None:
        desfeito = VinculoDesfeito(
            integration_id=conta.id, platform=conta.platform, external_id=ext, variation_id=var
        )
        session.add(desfeito)
    desfeito.auto_anterior_product_id = anterior_id
    desfeito.ultimo_product_id = ultimo
    desfeito.desfeito_por = ator_id
    desfeito.desfeito_em = _agora()
    await session.delete(link)
    await _limpar_produto_da_lista(session, conta, ext, ultimo)
    await session.commit()
    linha.update(resultado=RESULTADO_DESFEITO, zerou=zerou)
    if linha["acao"] == ACAO_P_ZERAR and not zerou:
        linha["motivo"] = "conta arquivada: o DaVinci não envia estoque para ela"
    logger.info(
        "vinculo_produto_excluido",
        acao=linha["acao"],
        link_id=str(link_id),
        codigo=produto.sku,
        integration_id=str(conta.id),
        external_id=ext,
        variation_id=var,
        zerou=zerou,
    )


async def pedir_releitura_da_copia() -> bool:
    """Pede ao ERP a cópia que a aba Anúncios lê (links e desfeitos), para ela mostrar "Vincular"
    logo — o mesmo pedido do botão Atualizar (erp_local/reference.request_refresh). Não deu: a
    cópia de hora em hora mostra."""
    import httpx

    from app.config import get_settings

    try:
        async with httpx.AsyncClient(
            base_url=get_settings().erp_interno_url,
            timeout=10,
            transport=_TRANSPORTE_ERP,
            headers={"X-ERP-Local": "1", "X-ERP-Role": "admin", "X-ERP-Actor": ATOR_ERP_RELEITURA},
        ) as erp:
            r = await erp.post(_ROTA_RELEITURA)
        return r.status_code < 300
    except Exception as e:  # noqa: BLE001 — a cópia de hora em hora mostra
        logger.warning("vinculo_produto_excluido_releitura_falhou", erro=type(e).__name__)
        return False


async def desfazer_por_produtos(
    session: AsyncSession,
    skus,
    *,
    simular: bool = True,
    ator_id: UUID | None = None,
    excluidos: frozenset[str] | None = None,
) -> dict[str, Any]:
    """M-616: os vínculos (menos os do Bling) dos produtos com exatamente os códigos `skus`.
    `simular` (o padrão) só lista; gravando, só entra código "deleted" no cadastro do ERP
    (`excluidos` = a leitura já feita por quem chama; None = lê agora).

    Devolve {"situacao": "vazio" | "erp_fora" (o cadastro não respondeu: nada mudou) | "simulado"
    | "ocupado" (outra gravação não terminou: nada mudou, mande de novo) | "nada_a_fazer" |
    "feito" | "parcial" (algum "falhou"), "codigos", "ignorados", "anuncios":
    [linhas], "total", "com_estoque", "desfeitos", "zerados", "revinculados", "falharam"}."""
    codigos = _codigos_unicos(skus)
    out: dict[str, Any] = {
        "situacao": "vazio",
        "simular": bool(simular),
        "codigos": codigos,
        "ignorados": [],
        "anuncios": [],
        "total": 0,
        "com_estoque": 0,
        "desfeitos": 0,
        "zerados": 0,
        "revinculados": 0,
        "falharam": 0,
    }
    if not codigos:
        return out
    if excluidos is None:
        from app.services import produto_excluido_copia

        excluidos = await produto_excluido_copia.excluidos_no_cadastro(idade_maxima=0)
    if excluidos is None and not simular:
        out["situacao"] = SITUACAO_ERP_FORA
        logger.warning("vinculo_produto_excluido_erp_fora", codigos=codigos[:20])
        return out
    excluidos = excluidos or frozenset()
    if not simular:
        out["ignorados"] = [c for c in codigos if c not in excluidos]
        codigos = [c for c in codigos if c in excluidos]
    if simular:
        plano = await _plano_por_produtos(session, codigos, set(excluidos) | set(codigos))
        out["anuncios"] = [linha for *_resto, linha in plano]
        out["total"] = len(plano)
        out["com_estoque"] = sum(1 for x in out["anuncios"] if x["acao"] == ACAO_P_ZERAR)
        out["situacao"] = "simulado"
        return out
    if not codigos or not await _plano_por_produtos(session, codigos, set(excluidos)):
        out["situacao"] = "nada_a_fazer"
        return out
    # Gravando, um de cada vez: a janela da lixeira e o vigia de exclusões chegam quase juntos
    # para o mesmo produto. Quem chega depois espera e encontra os vínculos já desfeitos.
    trava = await _pegar_trava()
    if trava is None:
        out["situacao"] = SITUACAO_OCUPADO
        logger.warning("vinculo_produto_excluido_ocupado", codigos=codigos[:20])
        return out
    try:
        return await _gravar_por_produtos(session, codigos, excluidos, out, ator_id)
    finally:
        await _soltar_trava(trava)


async def _pegar_trava() -> str | None:
    """A trava da gravação (Redis, vale _TRAVA_VALE_S): devolve a marca de quem pegou, None
    depois de esperar _TRAVA_ESPERA_S por quem está gravando, ou "" se o Redis não respondeu
    (segue sem trava)."""
    import asyncio
    from uuid import uuid4

    from app.redis_client import redis

    marca = uuid4().hex
    esperado = 0.0
    while True:
        try:
            if await redis.set(_TRAVA, marca, nx=True, ex=_TRAVA_VALE_S):
                return marca
        except Exception as e:  # noqa: BLE001 — sem o Redis não há outra gravação a esperar
            logger.warning("vinculo_produto_excluido_sem_trava", erro=type(e).__name__)
            return ""
        if esperado >= _TRAVA_ESPERA_S:
            return None
        await asyncio.sleep(_TRAVA_PASSO_S)
        esperado += _TRAVA_PASSO_S


async def _soltar_trava(marca: str) -> None:
    from app.redis_client import redis

    if not marca:
        return
    try:
        atual = await redis.get(_TRAVA)
        if (atual.decode() if isinstance(atual, bytes) else atual) == marca:
            await redis.delete(_TRAVA)
    except Exception:  # noqa: BLE001 — a trava vence sozinha
        logger.warning("vinculo_produto_excluido_trava_nao_solta")


async def _gravar_por_produtos(
    session: AsyncSession,
    codigos: list[str],
    excluidos: frozenset[str],
    out: dict[str, Any],
    ator_id: UUID | None,
) -> dict[str, Any]:
    """A parte que grava de `desfazer_por_produtos`, já com a trava: o plano é lido aqui, depois
    de quem estava gravando antes."""
    plano = await _plano_por_produtos(session, codigos, set(excluidos) | set(codigos))
    out["anuncios"] = [linha for *_resto, linha in plano]
    out["total"] = len(plano)
    out["com_estoque"] = sum(1 for x in out["anuncios"] if x["acao"] == ACAO_P_ZERAR)
    if not plano:
        out["situacao"] = "nada_a_fazer"
        return out
    ids = [(link.id, produto, conta, outro, linha) for link, produto, conta, outro, linha in plano]
    for link_id, produto, conta, outro, linha in ids:
        try:
            # Relido do banco: outra gravação pode ter desfeito ou mudado este vínculo.
            link = await session.get(ProductLink, link_id, populate_existing=True)
            if link is None or link.product_id != produto.id:
                linha.update(resultado=RESULTADO_DESFEITO, motivo="o vínculo já tinha mudado")
                continue
            if conta is None:
                linha.update(resultado=RESULTADO_FALHOU, motivo="conta não encontrada")
                continue
            await _desfazer_um(session, link, produto, conta, outro, linha, ator_id)
        except Exception as e:  # noqa: BLE001 — um vínculo não segura os outros
            await session.rollback()
            linha.update(resultado=RESULTADO_FALHOU, motivo=f"{type(e).__name__}: {str(e)[:200]}")
            logger.exception("vinculo_produto_excluido_falhou", link_id=str(link_id))
    linhas = out["anuncios"]
    out["desfeitos"] = sum(1 for x in linhas if x["resultado"] == RESULTADO_DESFEITO)
    out["zerados"] = sum(1 for x in linhas if x.get("zerou"))
    out["revinculados"] = sum(1 for x in linhas if x["resultado"] == RESULTADO_REVINCULADO)
    out["falharam"] = sum(1 for x in linhas if x["resultado"] == RESULTADO_FALHOU)
    out["situacao"] = "parcial" if out["falharam"] else "feito"
    if out["desfeitos"] or out["revinculados"]:
        out["releitura"] = await pedir_releitura_da_copia()
    logger.info(
        "vinculo_produto_excluido_resumo",
        **{k: out[k] for k in ("situacao", "total", "desfeitos", "zerados", "revinculados")},
        falharam=out["falharam"],
        ignorados=len(out["ignorados"]),
    )
    return out


async def codigos_excluidos_com_vinculo(
    session: AsyncSession, excluidos: frozenset[str]
) -> list[str]:
    """Os códigos "deleted" no cadastro que ainda têm vínculo de marketplace (o que a rede de
    segurança e a limpeza única tratam)."""
    if not excluidos:
        return []
    skus = (
        (
            await session.execute(
                select(Product.sku)
                .where(
                    Product.id.in_(
                        select(ProductLink.product_id).where(
                            ProductLink.platform != IntegrationPlatform.BLING
                        )
                    )
                )
                .distinct()
            )
        )
        .scalars()
        .all()
    )
    return sorted({_chave_codigo(s) for s in skus} & set(excluidos))


async def rede_produto_excluido(*, simular: bool | None = None) -> dict[str, Any]:
    """M-616 item 7, a rede de segurança (depois da varredura das 10h): a mesma função para todo
    vínculo que ainda aponte para produto "deleted" no cadastro; o que falhar fica para a
    seguinte. Só grava com a chave `vinculos_rede_produto_excluido` ligada (`simular=None` = o que
    a chave disser; True = só lista, com a chave ligada ou não)."""
    from app.config import get_settings
    from app.db import session_scope
    from app.services import produto_excluido_copia

    ligada = bool(get_settings().vinculos_rede_produto_excluido)
    if simular is None:
        if not ligada:
            return {"situacao": "desligada", "chave": False}
        simular = False
    excluidos = await produto_excluido_copia.excluidos_no_cadastro(idade_maxima=0)
    if excluidos is None:
        logger.warning("vinculo_produto_excluido_rede_erp_fora")
        return {"situacao": SITUACAO_ERP_FORA, "chave": ligada}
    async with session_scope() as session:
        codigos = await codigos_excluidos_com_vinculo(session, excluidos)
        r = await desfazer_por_produtos(session, codigos, simular=simular, excluidos=excluidos)
    r["chave"] = ligada
    return r


async def codigos_fora_do_automatico() -> frozenset[str]:
    """M-616 item 6: os códigos "deleted" no cadastro do ERP — o vínculo automático (Vincular,
    Atualizar, varredura das 10h, promoção da lista, Sincronizar anúncio) não liga anúncio a eles.
    Leitura guardada por até 60 s; se o cadastro não responde, vale a última boa (até 1 h); sem
    ela, nenhum (como antes)."""
    from app.services import produto_excluido_copia as copia

    lidos = await copia.excluidos_no_cadastro()
    return lidos if lidos is not None else copia._ultima_valida()


def sem_os_excluidos(products, fora: frozenset[str]) -> list:
    """Os produtos que o automático pode ligar: sem os de código "deleted" no cadastro."""
    if not fora:
        return list(products)
    return [p for p in products if _chave_codigo(p.sku) not in fora]
