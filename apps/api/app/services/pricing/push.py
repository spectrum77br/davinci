"""Pricing push service (Fase 9b).

Resolves an `(account, product)` pair to a target ML listing, computes the
price via `pricing.calc.calculate`, and dispatches `update_price` on the
right marketplace client. Handles `Idempotency-Key` deduplication backed by
the `pricing_push_idempotency` table (resolves B13).

Phase 9b implements ML only. Shopee/Amazon arrive in 9c; until then any push
to a non-ML account returns HTTP 501 (mapped from this service's outcome).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any
from uuid import UUID

import structlog
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    CellStatus,
    Integration,
    IntegrationPlatform,
    Listing,
    PricingAccount,
    PricingOverride,
    PricingProduct,
    PricingPushIdempotency,
    Product,
    ProductLink,
    Segment,
    UserRole,
)
from app.deps.auth import user_scope
from app.security.cipher import decrypt_json, encrypt_json
from app.services.marketplaces.base import SyncResult, SyncStatus
from app.services.marketplaces.factory import client_for
from app.services.marketplaces.ml import MercadoLivreClient
from app.services.marketplaces.shopee import ShopeeClient
from app.services.marketplaces.amazon import AmazonClient
from app.services.marketplaces.tiktok import MOTIVO_PROMOCAO_ANUNCIO_INTEIRO, TikTokClient
from app.services.marketplaces.temu import TemuClient
from app.services.pricing import preco_variacao
from app.services.pricing.anuncios import (
    BLOQUEIO_SO_CATALOGO,
    CANAL_CATALOGO,
    CANAL_KIT,
    TEXTO_BLOQUEIO,
    LinhasDoDepartamento,
    Resolucao,
    celula_manda_preco,
    kit_pula_catalogo,
    resolver_anuncios,
    separar_anuncios_disputados,
    texto_bloqueio_envio,
)
from app.services.pricing.calc import FONTE_SUCATA, CalcOutcome, calculate
from app.services.pricing.conferencia_shopee import (
    INTERVALO_MODELOS_S,
    _com_novas_tentativas,
    _Folga,
    _modelos_por_id,
)
from app.services.pricing.linha_sucata import TEXTO_SUCATA, eh_linha_sucata, linhas_sucata
from app.services.pricing.sku_match import (  # noqa: F401 — reexporta p/ os testes
    ml_listing_type_for_account,
    sku_casa_no_departamento,
    variants_of,
)

if TYPE_CHECKING:
    from app.models import User

logger = structlog.get_logger()

IDEMPOTENCY_TTL = timedelta(hours=24)


@dataclass(slots=True)
class PushOutcome:
    ok: bool
    code: str
    detail: str | None = None
    price: Decimal | None = None
    item_id: str | None = None
    variation_id: str | None = None
    cached: bool = False
    payload: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "code": self.code,
            "detail": self.detail,
            "price": str(self.price) if self.price is not None else None,
            "item_id": self.item_id,
            "variation_id": self.variation_id,
            "cached": self.cached,
            "payload": self.payload,
        }


# M-10 (18/11/2026): kit, comissão, margem e frete da conta são só do ADM.
# As entradas do cálculo ("inputs" no bloqueio, "calc" no envio) não saem na
# resposta de quem não é; preço, código, detalhe e anúncios seguem.
_PAYLOAD_SO_ADMIN = ("inputs", "calc")


def payload_para(user: User, payload: dict | None) -> dict | None:
    if not payload or user.role == UserRole.ADMIN:
        return payload
    return {k: v for k, v in payload.items() if k not in _PAYLOAD_SO_ADMIN}


def resultado_para(user: User, outcome: PushOutcome) -> dict:
    """`outcome.to_dict()` como esta pessoa pode ver (`payload_para`)."""
    resultado = outcome.to_dict()
    resultado["payload"] = payload_para(user, resultado["payload"])
    return resultado


def _hash_request(
    account_id: UUID,
    product_id: UUID,
    price: Decimal | None,
    alvos: Mapping[UUID, Any] | None = None,
) -> str:
    """M-333 (03/12/2026): `alvos` (só a célula com anúncio misto/trava) = o preço que o
    módulo dá a cada vínculo (None = não vai); entra na chave como a lista ordenada
    (link.id, preço ou vazio) — só o projetado mudar já é outro pedido. Sem `alvos`, os bytes
    de sempre."""
    dados: dict[str, Any] = {
        "a": str(account_id),
        "p": str(product_id),
        "v": str(price) if price is not None else None,
    }
    if alvos is not None:
        dados["l"] = sorted(
            [str(link_id), "" if preco is None else str(preco)]
            for link_id, preco in alvos.items()
        )
    payload = json.dumps(dados, sort_keys=True).encode()
    return hashlib.sha256(payload).hexdigest()


async def _lookup_idempotent(
    session: AsyncSession,
    key: str,
    user_id: UUID,
    request_hash: str,
) -> dict | None:
    row = (
        await session.execute(
            select(PricingPushIdempotency).where(
                PricingPushIdempotency.key == key
            )
        )
    ).scalar_one_or_none()
    if row is None:
        return None
    now = datetime.now(UTC)
    if row.expires_at <= now:
        await session.delete(row)
        await session.flush()
        return None
    if row.user_id != user_id:
        # Same key, different tenant — refuse implicitly via "code mismatch" up the stack.
        return {"_conflict": "user_mismatch"}
    if row.request_hash != request_hash:
        return {"_conflict": "request_mismatch"}
    return row.response


async def _resposta_guardada(
    session: AsyncSession, key: str, user_id: UUID, request_hash: str
) -> PushOutcome | None:
    """A resposta já dada a esta chave (ou o conflito), como o envio devolve; None = enviar."""
    cached = await _lookup_idempotent(session, key, user_id, request_hash)
    if cached is None:
        return None
    if "_conflict" in cached:
        return PushOutcome(
            ok=False,
            code="idempotency_conflict",
            detail=cached["_conflict"],
        )
    return PushOutcome(
        ok=bool(cached.get("ok")),
        code=str(cached.get("code") or "ok"),
        detail=cached.get("detail"),
        price=Decimal(cached["price"]) if cached.get("price") else None,
        item_id=cached.get("item_id"),
        variation_id=cached.get("variation_id"),
        cached=True,
        payload=cached.get("payload") or {},
    )


async def _store_idempotent(
    session: AsyncSession,
    key: str,
    user_id: UUID,
    request_hash: str,
    response: dict,
) -> None:
    now = datetime.now(UTC)
    session.add(
        PricingPushIdempotency(
            key=key,
            user_id=user_id,
            request_hash=request_hash,
            response=response,
            created_at=now,
            expires_at=now + IDEMPOTENCY_TTL,
        )
    )
    await session.flush()


async def _resolve_product_type(
    session: AsyncSession, product: PricingProduct
) -> int | None:
    """Returns the product_type (1..10, M-93) for a pricing_product by looking up
    the leaf segment's sort_order under its root department. None if the
    segment chain doesn't resolve.
    """
    leaf = (
        await session.execute(
            select(Segment).where(Segment.id == product.segment_id)
        )
    ).scalar_one_or_none()
    if leaf is None or leaf.parent_id is None:
        return None
    return int(leaf.sort_order or 0) + 1


def preco_zerado(preco: Decimal | float | None) -> bool:
    """M-864 (14/12/2026): vazio, zero, negativo ou que vira zero no arredondamento (ML, Shopee e
    Amazon recebem real inteiro: R$ 0,50 iria como 0). Nunca vai para uma loja."""
    return preco is None or round(float(preco)) <= 0


async def enviar_preco_para_links(
    client: Any,
    platform: Any,
    links: list[ProductLink],
    preco: float,
    *,
    sku_by_product: dict[UUID, str],
    canal_esperado: str | None = None,
    tipo_esperado: str | None = None,
    precos_por_link: Mapping[UUID, Any] | None = None,
    motivos_por_link: Mapping[UUID, str] | None = None,
    por_sku: Collection[UUID] = (),
) -> dict[UUID, Any]:
    """Manda o preço para cada anúncio e INSISTE no que recusou por limite de
    taxa, em rodadas com espera crescente.

    M-333 (03/12/2026): com `precos_por_link` (link.id → preço; a célula com
    anúncio misto/trava do Celular), cada vínculo vai com O SEU preço, em toda
    rodada. Fora do mapa, None ou 0: não vai — nunca cai no `preco` da célula —
    e volta pulado com o motivo (`motivos_por_link`; sem ele, "Preço não
    calculado"): "{motivo}: não enviado". `por_sku`: os vínculos cujo preço tem
    de ir só na variação (TikTok: promoção VARIATION; Shopee: a recusa dentro
    do 200 conta). Sem o mapa, igual a antes — e, desde a M-864 (14/12/2026),
    o `preco` vazio ou zerado (`preco_zerado`) também não vai.

    Antes era uma passada só: um envio de 136 variações voltava "96/136 ok;
    last error: http_429" e as 40 restantes ficavam com o preço velho, caladas.
    Eduardo, 16/09/2026: "não pode ser parcial, tem que ser completamente".

    Depois do primeiro 429 o envio passa a ser espaçado — insistir no mesmo
    ritmo que estourou o limite só gera mais 429. O espaçamento é adaptativo de
    propósito: enquanto o marketplace aceita, vai rápido.

    Só o limite de taxa volta pra fila. Erro de verdade (preço inválido,
    anúncio encerrado, credencial recusada) não é retentado.
    """
    resultados: dict[UUID, Any] = {}
    # Só passa o canal/tipo quando há um (o despacho de quem não confere
    # segue com a assinatura de antes).
    canal_kw = {"canal_esperado": canal_esperado} if canal_esperado else {}
    if tipo_esperado:
        canal_kw["tipo_esperado"] = tipo_esperado
    pendentes = list(links)
    intervalo = 0.0
    for rodada, espera in enumerate((0.0, *_ESPERAS_LIMITE_S)):
        if not pendentes:
            break
        ultima_rodada = rodada == len(_ESPERAS_LIMITE_S)
        if espera:
            logger.info(
                "pricing_push_limite_taxa_esperando",
                rodada=rodada,
                segundos=espera,
                faltam=len(pendentes),
            )
            await asyncio.sleep(espera)
        ainda: list[ProductLink] = []
        for link in pendentes:
            alvo = preco if precos_por_link is None else precos_por_link.get(link.id)
            if preco_zerado(alvo):
                motivo = (motivos_por_link or {}).get(link.id) or (
                    preco_variacao.MOTIVO_NAO_CALCULADO
                )
                resultados[link.id] = SyncResult(
                    status=SyncStatus.SKIPPED,
                    error_code=motivo,
                    error_detail=f"{motivo}: não enviado",
                )
                continue
            preco_do_link = preco if precos_por_link is None else float(alvo)
            if intervalo:
                await asyncio.sleep(intervalo)
            kw = {**canal_kw, "por_variacao": True} if link.id in por_sku else canal_kw
            result = _reclassify_skipped(
                await _dispatch_price_update_link(
                    client, platform, link, preco_do_link,
                    product_sku=sku_by_product.get(link.product_id),
                    **kw,
                )
            )
            resultados[link.id] = result
            if result.status == SyncStatus.RETRYABLE:
                intervalo = intervalo or _INTERVALO_APOS_LIMITE_S
                if not ultima_rodada:
                    ainda.append(link)
        pendentes = ainda
    return resultados


# Esperas entre as rodadas de reenvio quando o marketplace recusa por limite de
# taxa. Quatro rodadas, ~76s no pior caso — cabe no clique do operador e dá
# tempo do teto da Amazon (algumas req/s em Listings) se abrir.
_ESPERAS_LIMITE_S = (3.0, 8.0, 20.0, 45.0)
# Ritmo entre anúncios DEPOIS do primeiro 429, para não estourar de novo.
_INTERVALO_APOS_LIMITE_S = 0.25


async def bases_com_catalogo_ligado(
    session: AsyncSession, ids: Iterable[UUID | None]
) -> set[UUID]:
    """Das contas de Kit `ids`, as que têm a coluna Catálogo ligada (existe a
    filha canal='catalogo'). É o que decide se a D3 vale na conta."""
    ids = [i for i in ids if i is not None]
    if not ids:
        return set()
    return set(
        (
            await session.execute(
                select(PricingAccount.conta_base_id).where(
                    PricingAccount.canal == CANAL_CATALOGO,
                    PricingAccount.conta_base_id.in_(ids),
                )
            )
        ).scalars()
    )


async def integracoes_com_marca_lida(
    session: AsyncSession, ids: Iterable[UUID | None]
) -> set[UUID]:
    """Das integrações `ids`, as que já tiveram a marca de catálogo lida em
    algum vínculo (catalogo_lido_em preenchido pela varredura)."""
    ids = [i for i in ids if i is not None]
    if not ids:
        return set()
    return set(
        (
            await session.execute(
                select(ProductLink.integration_id)
                .where(
                    ProductLink.integration_id.in_(ids),
                    ProductLink.catalogo_lido_em.is_not(None),
                )
                .distinct()
            )
        ).scalars()
    )


async def resolver_para_envio(
    session: AsyncSession,
    *,
    account: PricingAccount,
    pricing_product: PricingProduct,
    department: str | None,
    platform_str: str,
    conta_base: PricingAccount | None = None,
    pula_catalogo: bool | None = None,
    linhas: LinhasDoDepartamento | None = None,
) -> Resolucao:
    """Resolução SSH-style: busca TODOS os product_links da integração
    primeiro e só depois filtra pelos SKUs do pricing_product.

    Espelha findProductLinksForPricingPush (SSH server/db.ts ~708-850). A
    abordagem antiga (prefix_index -> filtro por departamento -> IN
    product_ids) sumia silenciosamente quando o prefix_index não pegava
    SKUs longos de mala (ex. "b005.12.18"); essa versão garante que
    nenhum link válido é descartado antes do filtro de SKU.

    A regra em si (canal kit × catálogo) é a do resolvedor único
    (`services/pricing/anuncios.py`), o mesmo do /grid e do /actual-prices.
    No canal catálogo os vínculos são os da integração da conta BASE.
    `pula_catalogo` (canal kit): a D3 vale? None = descobre aqui (a conta tem
    a coluna Catálogo ligada?). `linhas`: as linhas da Tabela por departamento
    (None = carrega aqui) — no celular/eletro o anúncio que outra linha tem
    pelo SKU inteiro é dela (`sku_match.casa_pelo_codigo`).
    """
    if not pricing_product.sku or not variants_of(pricing_product.sku):
        return Resolucao()
    canal = account.canal or CANAL_KIT
    if canal == CANAL_CATALOGO and ml_listing_type_for_account(account.listing_type) is None:
        return Resolucao(sem_tipo=True)
    dona = conta_base if canal == CANAL_CATALOGO else account
    if dona is None or dona.integration_id is None:
        return Resolucao()

    # 1. todos os links da integração — sem filtrar por produto ainda
    links_q = select(ProductLink).where(ProductLink.integration_id == dona.integration_id)
    if canal == CANAL_CATALOGO:
        links_q = links_q.where(ProductLink.catalog_listing.is_(True))
    all_links = list((await session.execute(links_q)).scalars().all())
    if not all_links:
        return Resolucao()

    # 2. mapa product_id -> SKU para a regra de departamento
    product_ids_in_links = list({lk.product_id for lk in all_links})
    sku_rows = (
        await session.execute(
            select(Product.id, Product.sku).where(Product.id.in_(product_ids_in_links))
        )
    ).all()
    product_map: dict[UUID, str] = {pid: sku for pid, sku in sku_rows if sku}

    if canal == CANAL_KIT and pula_catalogo is None:
        pula_catalogo = kit_pula_catalogo(
            account.id in await bases_com_catalogo_ligado(session, [account.id])
        )
    if linhas is None:
        linhas = await linhas_do_departamento(session)
    resolucao = resolver_anuncios(
        all_links,
        product_map,
        pricing_sku=pricing_product.sku,
        dept=department,
        plataforma=platform_str,
        canal=canal,
        listing_type_conta=account.listing_type,
        pula_catalogo=bool(pula_catalogo),
        skus_outras_linhas=linhas.outras(department, pricing_product.id),
    )
    if canal == CANAL_CATALOGO and resolucao.links:
        await _separar_disputados(
            session,
            account=account,
            conta_base=conta_base,
            pricing_product=pricing_product,
            department=department,
            resolucao=resolucao,
            all_links=all_links,
            product_map=product_map,
            linhas_dept=linhas,
        )
    return resolucao


async def linhas_do_departamento(session: AsyncSession) -> LinhasDoDepartamento:
    """Todas as linhas ATIVAS da Tabela de Preços (id, departamento, SKU), para
    o resolvedor saber o que é de OUTRA linha. Uma consulta de segmentos e uma
    de linhas (são poucas dezenas). M-526 item 5: a linha inativa (ficou sem
    produto do cadastro) não casa com anúncio — nem tira o anúncio de outra."""
    segs = {
        s.id: s for s in (await session.execute(select(Segment))).scalars().all()
    }

    def _raiz(seg_id: UUID | None) -> str | None:
        seg = segs.get(seg_id) if seg_id else None
        if seg is None:
            return None
        if seg.parent_id is None:
            return seg.slug
        pai = segs.get(seg.parent_id)
        return pai.slug if pai is not None and pai.parent_id is None else None

    rows = (
        await session.execute(
            select(PricingProduct.id, PricingProduct.segment_id, PricingProduct.sku).where(
                PricingProduct.is_active.is_(True)
            )
        )
    ).all()
    return LinhasDoDepartamento.de((pid, _raiz(seg), sku) for pid, seg, sku in rows)


async def _separar_disputados(
    session: AsyncSession,
    *,
    account: PricingAccount,
    conta_base: PricingAccount | None,
    pricing_product: PricingProduct,
    department: str | None,
    resolucao: Resolucao,
    all_links: list[ProductLink],
    product_map: dict[UUID, str],
    linhas_dept: LinhasDoDepartamento | None = None,
) -> None:
    """Mesma trava do /grid ('mesmo_anuncio'), aqui no servidor para não
    depender da tela: as outras linhas do departamento que mandam preço nesta
    coluna de catálogo e casam com o mesmo anúncio tiram ele desta célula.

    Candidatas: SKU contendo algum código base da linha (superconjunto — quem
    decide é o resolvedor, com os mesmos vínculos já carregados)."""
    if not department or conta_base is None:
        return
    raiz = (
        await session.execute(
            select(Segment).where(
                Segment.slug == department, Segment.parent_id.is_(None)
            )
        )
    ).scalars().first()
    if raiz is None:
        return
    folhas = {
        f.id: f
        for f in (
            await session.execute(select(Segment).where(Segment.parent_id == raiz.id))
        ).scalars().all()
    }
    bases = {v.split(".", 1)[0].lower() for v in variants_of(pricing_product.sku)}
    if not folhas or not bases:
        return
    outras = (
        await session.execute(
            select(PricingProduct).where(
                PricingProduct.id != pricing_product.id,
                # M-526 item 5: a linha inativa não casa com anúncio (não disputa o de catálogo).
                PricingProduct.is_active.is_(True),
                PricingProduct.segment_id.in_(list(folhas)),
                or_(
                    *[
                        func.lower(PricingProduct.sku).contains(b, autoescape=True)
                        for b in bases
                    ]
                ),
            )
        )
    ).scalars().all()
    meus = {lk.external_id for lk in resolucao.links}
    disputa: dict[UUID, Resolucao] = {pricing_product.id: resolucao}
    linhas: dict[UUID, str] = {pricing_product.id: pricing_product.sku or "?"}
    # M-864: a linha SUCATA não tem preço — não disputa o anúncio de ninguém.
    sucatas = await linhas_sucata(session, outras)
    for outra in outras:
        res = resolver_anuncios(
            all_links,
            product_map,
            pricing_sku=outra.sku,
            dept=department,
            plataforma="ml",
            canal=CANAL_CATALOGO,
            listing_type_conta=account.listing_type,
            skus_outras_linhas=(
                linhas_dept.outras(department, outra.id) if linhas_dept else ()
            ),
        )
        if not meus & {lk.external_id for lk in res.links}:
            continue
        ovr = (
            await session.execute(
                select(PricingOverride).where(
                    PricingOverride.pricing_account_id == account.id,
                    PricingOverride.pricing_product_id == outra.id,
                )
            )
        ).scalar_one_or_none()
        folha = folhas.get(outra.segment_id)
        tipo = int(folha.sort_order or 0) + 1 if folha is not None else None
        outcome = calculate(
            account, outra, ovr, tipo, conta_base=conta_base, sucata=outra.id in sucatas
        )
        if celula_manda_preco(outcome, ovr):
            disputa[outra.id] = res
            linhas[outra.id] = outra.sku or "?"
    if len(disputa) > 1:
        separar_anuncios_disputados(disputa, linhas)


async def _resolve_product_links_for_push(
    session: AsyncSession,
    *,
    account: PricingAccount,
    pricing_product: PricingProduct,
    department: str | None,
    platform_str: str,
    conta_base: PricingAccount | None = None,
) -> list[ProductLink]:
    """Só os anúncios que recebem o preço (ver `resolver_para_envio`)."""
    res = await resolver_para_envio(
        session,
        account=account,
        pricing_product=pricing_product,
        department=department,
        platform_str=platform_str,
        conta_base=conta_base,
    )
    return res.links


async def _persist_cell_status(
    session: AsyncSession,
    *,
    user_id: UUID,
    account_id: UUID,
    product_id: UUID,
    new_status: CellStatus,
    existing_override: PricingOverride | None,
) -> None:
    """Write the post-push cell_status to pricing_overrides.

    Skip writes when the cell carries a user-explicit state (manual / locked /
    NA / disabled) — those win over auto/error/no_link from a push.

    SV and NO_LINK are *transient* "no product_link found" markers — push
    success clears them automatically so a cell that recovered a link
    (e.g. after auto-link) stops showing SV without manual intervention.
    """
    USER_EXPLICIT = {
        CellStatus.MANUAL,
        CellStatus.LOCKED,
        CellStatus.DISABLED,
        CellStatus.NA,
    }
    if existing_override is not None and existing_override.cell_status in USER_EXPLICIT:
        return
    if existing_override is None:
        # Only create a row when there's a non-auto state to persist; a fresh
        # cell with status='auto' doesn't need an override entry.
        if new_status == CellStatus.AUTO:
            return
        session.add(
            PricingOverride(
                user_id=user_id,
                pricing_product_id=product_id,
                pricing_account_id=account_id,
                price_override=None,
                cell_status=new_status,
            )
        )
    else:
        if existing_override.cell_status == new_status:
            if new_status != CellStatus.ERROR:
                return
            # 23/11/2026 (revisão do item 7): um envio que falha de novo
            # renova a hora da marca. A conferência só tira o `error` gravado
            # ATÉ a montagem das células (`tirar_erro_de_envio_vencido`); sem
            # isto, a célula com erro desde 10/09 cujo envio de um preço NOVO
            # falhou agora continuava com a hora de 10/09, e a leitura do
            # preço velho (igual ao da montagem) apagava o erro de agora.
            # 03/12/2026 (revisão da conferência automática): o cell_status
            # TAMBÉM é regravado no banco. O `error` daqui é o que este envio
            # leu no começo (sem trava); enquanto o marketplace respondia, a
            # conferência pode ter trocado a marca por `auto` (a leitura do
            # preço velho conferia) — sem regravar, o envio que acabou de
            # falhar ficava sem marca. Só volta de `auto`/`error`: o estado
            # que a pessoa pôs no meio (NA, travada, manual...) fica.
            await session.execute(
                update(PricingOverride)
                .where(
                    PricingOverride.id == existing_override.id,
                    PricingOverride.cell_status.in_((CellStatus.ERROR, CellStatus.AUTO)),
                )
                .values(cell_status=CellStatus.ERROR, updated_at=func.now())
                .execution_options(synchronize_session=False)
            )
            return
        else:
            existing_override.cell_status = new_status
    await session.flush()


async def _account_department(
    session: AsyncSession, account: PricingAccount
) -> str | None:
    """Return the root segment slug for an account ("celular"/"mala"/...).
    pricing_accounts.segment_id is pinned to the root segment by the
    importer, so a single fetch is enough."""
    if account.segment_id is None:
        return None
    seg = (
        await session.execute(
            select(Segment).where(Segment.id == account.segment_id)
        )
    ).scalar_one_or_none()
    if seg is None:
        return None
    if seg.parent_id is None:
        return seg.slug
    parent = (
        await session.execute(
            select(Segment).where(Segment.id == seg.parent_id)
        )
    ).scalar_one_or_none()
    return parent.slug if parent and parent.parent_id is None else None


async def push_one(
    session: AsyncSession,
    *,
    user: User,
    account_id: UUID,
    product_id: UUID,
    idempotency_key: str | None = None,
    contas_permitidas: set[UUID] | None = None,
) -> PushOutcome:
    # Cerca de equipe (revisão M-7, 18/11/2026): quem chama passa as colunas
    # da grade da pessoa (`routers.pricing._contas_que_envia`); fora delas a
    # conta "não existe". None = sem cerca (ADM, auditoria).
    if contas_permitidas is not None and account_id not in contas_permitidas:
        return PushOutcome(ok=False, code="account_not_found")
    account = (
        await session.execute(
            select(PricingAccount).where(
                and_(
                    PricingAccount.id == account_id,
                    user_scope(PricingAccount, user),
                )
            )
        )
    ).scalar_one_or_none()
    if account is None:
        return PushOutcome(ok=False, code="account_not_found")

    product = (
        await session.execute(
            select(PricingProduct).where(
                and_(
                    PricingProduct.id == product_id,
                    user_scope(PricingProduct, user),
                    # M-526 item 5: linha inativa (ficou sem produto do cadastro) não casa com
                    # anúncio — não manda preço (a tela Vendas também não a mostra).
                    PricingProduct.is_active.is_(True),
                )
            )
        )
    ).scalar_one_or_none()
    if product is None:
        return PushOutcome(ok=False, code="product_not_found")

    # M-864 (14/12/2026): a linha SUCATA não tem preço em conta nenhuma. Recusa antes de tudo
    # (preço gravado à mão, resposta guardada, anúncio) e não mexe no status da célula: é o
    # estado normal dela, não erro. Vale para todo envio — a tela, o lote e a Auditoria.
    if await eh_linha_sucata(session, product):
        return PushOutcome(
            ok=False,
            code="bloqueado",
            detail=TEXTO_SUCATA,
            payload={"bloqueio": FONTE_SUCATA},
        )

    # Coluna de catálogo: os números e a integração são os da conta base.
    canal = account.canal or CANAL_KIT
    conta_base: PricingAccount | None = None
    if canal == CANAL_CATALOGO:
        conta_base = (
            await session.execute(
                select(PricingAccount).where(
                    and_(
                        PricingAccount.id == account.conta_base_id,
                        user_scope(PricingAccount, user),
                    )
                )
            )
        ).scalar_one_or_none()
        if conta_base is None:
            return PushOutcome(ok=False, code="conta_base_nao_encontrada")
    dona = conta_base or account

    override = (
        await session.execute(
            select(PricingOverride).where(
                and_(
                    PricingOverride.pricing_account_id == account_id,
                    PricingOverride.pricing_product_id == product_id,
                    user_scope(PricingOverride, user),
                )
            )
        )
    ).scalar_one_or_none()

    # NA still BLOCKS push (user said "não anunciar"). SV is now transient —
    # we still let the push proceed; if no link exists the resolver below
    # will return no_link and the override updates accordingly. If a link
    # exists (auto-link recreated it), push succeeds and clears SV.
    if override is not None and override.cell_status == CellStatus.NA:
        return PushOutcome(
            ok=False,
            code="cell_na",
            detail="cell_status=NA blocks push",
            price=None,
        )

    product_type = await _resolve_product_type(session, product)
    outcome: CalcOutcome = calculate(
        account, product, override, product_type, conta_base=conta_base
    )
    if outcome.source in {"disabled", "locked"} and (
        outcome.source == "disabled" or outcome.price is None
    ):
        return PushOutcome(
            ok=False,
            code=f"cell_{outcome.source}",
            detail=outcome.detail,
            price=outcome.price,
        )
    if outcome.price is None:
        if outcome.detail == "sem_preco_catalogo":
            return PushOutcome(
                ok=False,
                code="bloqueado",
                detail="Produto sem preço de catálogo (coluna Catálogo em Vendas)",
                payload={"bloqueio": "sem_preco_catalogo", "inputs": outcome.inputs or {}},
            )
        return PushOutcome(
            ok=False,
            code="missing_inputs",
            detail=outcome.detail,
            payload={"inputs": outcome.inputs or {}},
        )
    if preco_zerado(outcome.price):
        # M-864: preço zero ou negativo nunca vai para uma loja, de linha nenhuma.
        return PushOutcome(
            ok=False,
            code="missing_inputs",
            detail="preço zerado: nada enviado",
            price=outcome.price,
            payload={"inputs": outcome.inputs or {}},
        )

    request_hash = _hash_request(account_id, product_id, outcome.price)
    # M-333 (03/12/2026): a conta que pode ter envio por variação (Shopee/TikTok do
    # Celular, canal de kit, kit 1 a 8) consulta a idempotência DEPOIS do módulo — a
    # chave leva o preço de cada vínculo quando há anúncio misto/trava. As outras
    # (Mala, Eletro, ML...), aqui, como sempre. Revisão M-333: o departamento (só o
    # segmento da própria conta, sem ler a integração) é lido já aqui para isso.
    department = await _account_department(session, dona)
    candidata = preco_variacao.conta_candidata(account, department)
    if idempotency_key and not candidata:
        guardada = await _resposta_guardada(
            session, idempotency_key, user.id, request_hash
        )
        if guardada is not None:
            return guardada

    if dona.integration_id is None:
        return PushOutcome(
            ok=False,
            code="account_not_linked",
            detail="pricing_account.integration_id is null",
            price=outcome.price,
        )

    integration = (
        await session.execute(
            select(Integration).where(
                and_(
                    Integration.id == dona.integration_id,
                    user_scope(Integration, user),
                )
            )
        )
    ).scalar_one_or_none()
    if integration is None:
        return PushOutcome(
            ok=False,
            code="integration_not_found",
            price=outcome.price,
        )
    if integration.archived_at is not None:
        # Conta arquivada (loja suspensa): push de preço pausado, igual ao
        # push de estoque no sync orchestrator.
        return PushOutcome(
            ok=False,
            code="integration_archived",
            detail="conta arquivada — push de preço pausado",
            price=outcome.price,
        )
    # All platforms are now supported
    _SUPPORTED_PLATFORMS = {
        IntegrationPlatform.ML,
        IntegrationPlatform.SHOPEE,
        IntegrationPlatform.AMAZON,
        IntegrationPlatform.TIKTOK,
        IntegrationPlatform.TEMU,
        IntegrationPlatform.MAGALU,
        IntegrationPlatform.CARREFOUR,
    }
    if integration.platform not in _SUPPORTED_PLATFORMS:
        return PushOutcome(
            ok=False,
            code="platform_not_implemented",
            detail=f"platform {integration.platform.value} not supported for pricing push",
            price=outcome.price,
        )

    # D3 (a coluna de Kit não manda para anúncio de catálogo) só na conta de
    # Kit com a coluna Catálogo ligada — decide o resolvedor E a conferência
    # do item vivo (canal_esperado).
    pula_catalogo = (
        canal == CANAL_KIT
        and integration.platform == IntegrationPlatform.ML
        and kit_pula_catalogo(
            account.id in await bases_com_catalogo_ligado(session, [account.id])
        )
    )
    resolucao = await resolver_para_envio(
        session,
        account=account,
        pricing_product=product,
        department=department,
        platform_str=integration.platform.value,
        conta_base=conta_base,
        pula_catalogo=pula_catalogo,
    )
    links = resolucao.links
    if canal == CANAL_CATALOGO and not links:
        # Célula de catálogo bloqueada (sem tipo, sem anúncio de catálogo, ou
        # todos sincronizados/pausados): recusa ANTES de chamar o ML e não
        # mexe no status da célula — é o estado normal dela, não erro.
        marca_nao_lida = dona.integration_id not in await integracoes_com_marca_lida(
            session, [dona.integration_id]
        )
        bloqueio, texto = texto_bloqueio_envio(
            resolucao, marca_nao_lida=marca_nao_lida
        ) or ("sem_anuncio", "")
        return PushOutcome(
            ok=False,
            code="bloqueado",
            detail=texto,
            price=outcome.price,
            payload={
                "bloqueio": bloqueio,
                "links": [_entrada_bloqueada(b) for b in resolucao.bloqueados],
            },
        )
    if not links and resolucao.so_catalogo:
        # Kit com o catálogo ligado e só anúncio de catálogo casando: o vínculo
        # existe e está certo — não é "sem vínculo" (nada de NO_LINK); o preço
        # vai pela coluna Catálogo.
        ids = ", ".join(lk.external_id for lk in resolucao.so_catalogo)
        return PushOutcome(
            ok=False,
            code="bloqueado",
            detail=f"{TEXTO_BLOQUEIO[BLOQUEIO_SO_CATALOGO]} ({ids})",
            price=outcome.price,
            payload={
                "bloqueio": BLOQUEIO_SO_CATALOGO,
                "links": [
                    _entrada_pulada(lk, BLOQUEIO_SO_CATALOGO) for lk in resolucao.so_catalogo
                ],
            },
        )
    if not links:
        await _persist_cell_status(
            session,
            user_id=user.id,
            account_id=account_id,
            product_id=product_id,
            new_status=CellStatus.NO_LINK,
            existing_override=override,
        )
        return PushOutcome(
            ok=False,
            code="no_link",
            detail=(
                f"no product_links for sku={product.sku} on integration="
                f"{integration.id} (dept={department!r}, listing_type="
                f"{account.listing_type!r})"
            ),
            price=outcome.price,
        )

    # M-333 (03/12/2026): Shopee/TikTok, Celular, kit 1 a 8 — o envio não decide:
    # pergunta ao módulo da leitura (M-331) o preço de cada vínculo, com o ajuste
    # e o tipo do `calculate` acima, e obedece. None = como hoje (todo anúncio
    # comum, ou não se aplica). Erro ou tags vazias: nada vai.
    plano: preco_variacao.PlanoDoEnvio | None = None
    if candidata and integration.platform in preco_variacao.PLATAFORMAS:
        plano = await preco_variacao.plano_do_envio(
            session,
            conta=account,
            linha=product,
            ajuste=override,
            tipo=product_type,
            links=links,
            preco_celula=outcome.price,
        )
    if candidata and idempotency_key and not (plano is not None and plano.erro):
        if plano is not None:
            request_hash = _hash_request(
                account_id, product_id, outcome.price, alvos=plano.alvos
            )
        guardada = await _resposta_guardada(
            session, idempotency_key, user.id, request_hash
        )
        if guardada is not None:
            return guardada

    client: Any = None
    if plano is None or plano.algum_vai():
        creds = decrypt_json(integration.credentials)

        async def _persist_refresh(new_creds: dict) -> None:
            integration.credentials = encrypt_json(new_creds)
            # TikTok stores `token_expires_at`; Shopee/ML use `expires_at`.
            exp = new_creds.get("token_expires_at") or new_creds.get("expires_at")
            if exp:
                integration.token_expires_at = datetime.fromtimestamp(int(exp), tz=UTC)
            await session.commit()

        client = client_for(
            integration.platform, creds, on_token_refresh=_persist_refresh,
            integration_id=integration.id,
        )
    if plano is not None and plano.algum_vai():
        # Antes de gravar: o SKU (e o nome) que a loja tem agora em cada variação
        # do anúncio misto/trava; no TikTok, o nível da promoção.
        await _conferir_na_loja(client, integration.platform, plano, links)

    # Pre-load the davinci.products.sku for every link so Amazon (which
    # addresses listings by seller SKU, not external_id) can use the real
    # value. SSH-imported links carry external_sku=NULL, hence the lookup.
    product_ids_in_links = list({lk.product_id for lk in links})
    sku_by_product: dict[UUID, str] = {}
    if product_ids_in_links:
        sku_rows = (
            await session.execute(
                select(Product.id, Product.sku).where(
                    Product.id.in_(product_ids_in_links)
                )
            )
        ).all()
        sku_by_product = {pid: sku for pid, sku in sku_rows if sku}

    # Push to every variation/link. Aggregate the outcome: ok if all ok,
    # partial if some ok some not, fail if none ok. Item/variation id of
    # the response is the first successful (or first attempted) link.
    per_link: list[dict] = []
    ok_count = 0
    skipped_count = 0
    pending_count = 0
    fail_count = 0
    first_item: str | None = None
    first_variation: str | None = None
    last_error_code: str | None = None
    last_error_detail: str | None = None
    # "MLBx (motivo)" de cada anúncio pulado — para o detalhe do all_skipped.
    pulados_txt: list[str] = []
    resultados = await enviar_preco_para_links(
        client,
        integration.platform,
        links,
        float(outcome.price),
        sku_by_product=sku_by_product,
        # Só o ML confere o canal e o tipo no item vivo (o catálogo é só do
        # ML; clássico/premium também). Conta sem tipo → None (não confere).
        # Kit sem a coluna Catálogo ligada não confere o canal (sem D3).
        canal_esperado=(
            canal
            if integration.platform == IntegrationPlatform.ML
            and (canal == CANAL_CATALOGO or pula_catalogo)
            else None
        ),
        tipo_esperado=(
            ml_listing_type_for_account(account.listing_type)
            if integration.platform == IntegrationPlatform.ML
            else None
        ),
        **(
            {
                "precos_por_link": plano.precos,
                "motivos_por_link": plano.motivos,
                "por_sku": plano.envio_por_sku(),
            }
            if plano is not None
            else {}
        ),
    )
    repausa_falhou: list[str] = []

    for link in links:
        if first_item is None:
            first_item = link.external_id
            first_variation = link.variation_id
        result = resultados[link.id]
        pending = (
            integration.platform == IntegrationPlatform.CARREFOUR
            and result.status == SyncStatus.REQUIRES_REVIEW
            and result.error_code == "carrefour_write_pending"
        )
        # SSH-style per-link entry (externalId/success/skipped/message) plus
        # the original status/error_code fields kept for back-compat. UI
        # surfaces `message` directly and uses `skipped` to bucket
        # "encerrado/moderação"-like outcomes as warnings, not errors.
        # M-333: o preço deste vínculo (na célula com anúncio misto/trava, cada
        # um tem o seu); quem não foi traz o motivo no error_detail.
        preco_do_link = plano.precos.get(link.id) if plano is not None else outcome.price
        if result.status == SyncStatus.OK:
            link_message = f"R${int(preco_do_link)}"
            if (result.payload or {}).get("repausa_falhou"):
                repausa_falhou.append(link.external_id)
                link_message += " — ATENÇÃO: o anúncio ficou ATIVO (a pausa não voltou)"
        elif result.error_detail:
            link_message = result.error_detail[:300]
        elif result.error_code:
            link_message = result.error_code
        else:
            link_message = result.status.value
        entrada = {
            "externalId": link.external_id,
            "variationId": link.variation_id,
            "success": result.status == SyncStatus.OK,
            "skipped": result.status == SyncStatus.SKIPPED,
            "message": link_message,
            # back-compat
            "external_id": link.external_id,
            "variation_id": link.variation_id,
            "status": result.status.value,
            "error_code": result.error_code,
            **({"pending": True} if pending else {}),
        }
        if plano is not None and plano.por_variacao(link.id):
            # M-333: o esperado do módulo (null = o da célula) e o que a loja
            # aceitou (null = não foi). Nunca o kit (a equipe vê este payload).
            entrada["preco_esperado"] = plano.esperados.get(link.id)
            entrada["preco_enviado"] = (
                int(preco_do_link) if result.status == SyncStatus.OK else None
            )
        per_link.append(entrada)
        if result.status == SyncStatus.OK:
            ok_count += 1
            if first_item != link.external_id:
                # If a later link succeeded but earlier failed, surface a
                # working item_id back to the UI.
                first_item = link.external_id
                first_variation = link.variation_id
        elif result.status == SyncStatus.SKIPPED:
            skipped_count += 1
            pulados_txt.append(f"{link.external_id} ({result.error_code or 'pulado'})")
        elif pending:
            pending_count += 1
        else:
            fail_count += 1
            last_error_code = result.error_code or result.status.value
            last_error_detail = result.error_detail

    if pending_count:
        # Carrefour accepts an asynchronous import before confirming its
        # application. Keep the cell unchanged, including mixed batches: an
        # accepted import is neither an error nor an applied price.
        agg_ok = False
        agg_code = "carrefour_write_pending"
        agg_detail = (
            f"{pending_count}/{len(links)} envio(s) aguardando confirmação do Carrefour"
            + (f"; {ok_count} confirmado(s)" if ok_count else "")
            + (f"; {skipped_count} pulado(s)" if skipped_count else "")
            + (f"; {fail_count} falha(s): {last_error_code}" if fail_count else "")
        )
        post_status = None
    elif ok_count == len(links):
        agg_ok = True
        agg_code = "ok"
        # Amazon aceita o envio e decide depois se aplica: "ok" aqui é "aceito",
        # não "valendo na loja". O conferente (pricing_confirmacao_amazon) lê o
        # preço vivo minutos depois e avisa se divergir.
        agg_detail = (
            "aceito pela Amazon — o preço vivo é conferido em ~10 min (aviso se divergir)"
            if integration.platform == IntegrationPlatform.AMAZON
            else None
        )
        post_status = CellStatus.AUTO
    elif ok_count > 0:
        agg_ok = True
        agg_code = "partial"
        agg_detail = (
            f"{ok_count}/{len(links)} variations ok"
            + (f"; {skipped_count} pulado(s)" if skipped_count else "")
            + (f"; last error: {last_error_code}" if last_error_code else "")
        )
        # Partial: at least one variation got the new price. Treat the cell
        # as good ("auto"); the per-link payload still carries the failures
        # for the UI to surface.
        post_status = CellStatus.AUTO
    elif fail_count == 0 and skipped_count > 0:
        # All links were "encerrado/moderação" — not a hard failure. Keep
        # the cell as-is (no state change) and surface a warning code so
        # the UI can show it differently from an error.
        agg_ok = False
        agg_code = "all_skipped"
        # O motivo de cada um (encerrado, moderação, canal_errado…) — antes
        # dizia sempre "encerrado/moderação".
        agg_detail = f"{skipped_count} anúncio(s) pulado(s): " + ", ".join(pulados_txt)
        # M-333: na célula com anúncio misto/trava, nada foi enviado — o
        # cell_status fica como estava (o ERROR/NO_LINK de antes não some).
        post_status = CellStatus.AUTO if plano is None else None
    else:
        agg_ok = False
        agg_code = last_error_code or "push_failed"
        agg_detail = last_error_detail
        post_status = CellStatus.ERROR

    # Catálogo: os anúncios que casaram mas não recebem (sincronizado/pausado…)
    # aparecem no resultado como pulados, com o motivo.
    for b in resolucao.bloqueados:
        per_link.append(_entrada_bloqueada(b))
    if resolucao.bloqueados:
        pulados = ", ".join(f"{b.link.external_id} ({b.motivo})" for b in resolucao.bloqueados)
        agg_detail = "; ".join(p for p in (agg_detail, f"pulou {pulados}") if p)
    if repausa_falhou:
        aviso = (
            "ATENÇÃO: a pausa não voltou e o anúncio ficou ATIVO: "
            + ", ".join(repausa_falhou)
        )
        agg_detail = "; ".join(p for p in (agg_detail, aviso) if p)

    if post_status is not None:
        await _persist_cell_status(
            session,
            user_id=user.id,
            account_id=account_id,
            product_id=product_id,
            new_status=post_status,
            existing_override=override,
        )

    response = PushOutcome(
        ok=agg_ok,
        code=agg_code,
        detail=agg_detail,
        price=outcome.price,
        item_id=first_item,
        variation_id=first_variation,
        cached=False,
        payload={
            "calc": outcome.inputs or {}, "links": per_link,
            **({"pending": True, "pending_count": pending_count} if pending_count else {}),
        },
    )

    # M-333: com anúncio misto/trava, a resposta parcial ou só de pulados não é
    # guardada (reenviar com a mesma chave manda o que ficou); "Preço não
    # calculado" também não.
    guardar = plano is None or not (plano.erro or agg_code in ("partial", "all_skipped"))
    if idempotency_key and guardar:
        await _store_idempotent(
            session,
            idempotency_key,
            user.id,
            request_hash,
            response.to_dict(),
        )
    return response


# ------------------------------------------------------------ M-333: a loja antes de gravar


async def _conferir_na_loja(
    client: Any,
    platform: IntegrationPlatform,
    plano: preco_variacao.PlanoDoEnvio,
    links: list[ProductLink],
) -> None:
    """M-333 (03/12/2026): antes de gravar preços diferentes nas variações do
    anúncio misto/trava, lê na loja (SÓ LEITURA) o SKU e o nome de cada uma
    (`PlanoDoEnvio.conferir_na_loja`: vazio, não lido ou de outra linha/kit =
    "Vínculo em dúvida"). TikTok, antes: o nível da promoção — fora do VARIATION
    nada vai no anúncio (`MOTIVO_PROMOCAO_ANUNCIO_INTEIRO`). Falha na leitura =
    não lido (na dúvida, não envia)."""
    por_id = {lk.id: lk for lk in links}
    if platform == IntegrationPlatform.TIKTOK:
        await _conferir_tiktok(client, plano, por_id)
    elif platform == IntegrationPlatform.SHOPEE:
        await _conferir_shopee(client, plano, por_id)


async def _conferir_tiktok(
    client: Any, plano: preco_variacao.PlanoDoEnvio, por_id: dict[UUID, ProductLink]
) -> None:
    anuncios = sorted(
        ext
        for ext in plano.tiktok
        if any(plano.vai(lid) for lid, e in plano.anuncio_dos_links.items() if e == ext)
    )
    if anuncios:
        try:
            niveis = await client.promocao_por_sku(anuncios)
        except Exception as e:  # noqa: BLE001 — nível não lido: nada vai
            niveis = dict.fromkeys(anuncios, f"{type(e).__name__}: {e}")
        for ext in anuncios:
            porque = niveis.get(ext, "nível não lido")
            if porque is not None:
                logger.info(
                    "pricing_push_tiktok_promocao_no_anuncio",
                    product_id=ext,
                    porque=str(porque)[:200],
                )
                plano.segurar_anuncio(ext, MOTIVO_PROMOCAO_ANUNCIO_INTEIRO)
    for ext, ids in plano.a_conferir().items():
        dados = await client.get_product(ext)
        skus = {
            str(s.get("id") or "").strip(): s
            for s in (dados or {}).get("skus") or []
            if isinstance(s, dict)
        }
        for link_id in ids:
            sku = skus.get((por_id[link_id].variation_id or "").strip())
            plano.conferir_na_loja(
                link_id,
                lido=sku is not None,
                sku_loja=(sku or {}).get("seller_sku"),
                nome_loja=_nome_tiktok(sku),
            )


def _nome_tiktok(sku: dict | None) -> str | None:
    """O nome da opção do SKU (os `sales_attributes[].value_name`, como o
    atendimento lê)."""
    if not sku:
        return None
    partes = [
        str(a.get("value_name")).strip()
        for a in sku.get("sales_attributes") or []
        if isinstance(a, dict) and str(a.get("value_name") or "").strip()
    ]
    return ", ".join(partes) or None


async def _conferir_shopee(
    client: Any, plano: preco_variacao.PlanoDoEnvio, por_id: dict[UUID, ProductLink]
) -> None:
    """Um get_model_list por anúncio (como a conferência: nova tentativa no
    limite de chamadas e folga entre anúncios). O vínculo cujo anúncio ou
    modelo não é número > 0 é dúvida — o envio gravaria no anúncio inteiro."""
    por_item: dict[int, list[UUID]] = {}
    for ids in plano.a_conferir().values():
        for link_id in ids:
            lk = por_id[link_id]
            ext = (lk.external_id or "").strip()
            var = (lk.variation_id or "").strip()
            if not ext.isdigit() or not var.isdigit() or int(var) <= 0:
                plano.conferir_na_loja(link_id, lido=False, sku_loja=None, nome_loja=None)
                continue
            por_item.setdefault(int(ext), []).append(link_id)
    folga = _Folga(INTERVALO_MODELOS_S)
    for item_id, ids in por_item.items():
        await folga.esperar_a_vez()
        try:
            resposta = await _com_novas_tentativas(client.get_model_list, item_id)
        except Exception as e:  # noqa: BLE001 — não lido: dúvida
            logger.info(
                "pricing_push_shopee_modelos_nao_lidos",
                item_id=item_id,
                erro=f"{type(e).__name__}: {e}"[:200],
            )
            resposta = None
        modelos = _modelos_por_id(resposta) if isinstance(resposta, dict) else {}
        for link_id in ids:
            modelo = modelos.get(int(por_id[link_id].variation_id.strip()))
            plano.conferir_na_loja(
                link_id,
                lido=modelo is not None,
                sku_loja=(modelo or {}).get("model_sku"),
                nome_loja=_nome_shopee(resposta, modelo),
            )


def _nome_shopee(resposta: Any, modelo: dict | None) -> str | None:
    """O nome do modelo (`model_name`, o mesmo que listing_variations guarda);
    sem ele, as opções do `tier_variation` pelo `tier_index`."""
    if not modelo:
        return None
    nome = str(modelo.get("model_name") or "").strip()
    if nome:
        return nome
    niveis = (resposta or {}).get("tier_variation") or []
    partes: list[str] = []
    for nivel, i in enumerate(modelo.get("tier_index") or []):
        if not isinstance(i, int) or nivel >= len(niveis) or not isinstance(niveis[nivel], dict):
            continue
        opcoes = niveis[nivel].get("option_list") or []
        if 0 <= i < len(opcoes) and isinstance(opcoes[i], dict):
            if opcao := str(opcoes[i].get("option") or "").strip():
                partes.append(opcao)
    return ", ".join(partes) or None


def _entrada_bloqueada(b) -> dict:  # b: anuncios.AnuncioBloqueado
    """Linha do resultado por anúncio para um anúncio de catálogo que o
    resolvedor bloqueou (não foi chamado no ML)."""
    return _entrada_pulada(b.link, b.motivo)


def _entrada_pulada(link: ProductLink, motivo: str) -> dict:
    return {
        "externalId": link.external_id,
        "variationId": link.variation_id,
        "success": False,
        "skipped": True,
        "message": f"não enviado: {motivo}",
        "external_id": link.external_id,
        "variation_id": link.variation_id,
        "status": SyncStatus.SKIPPED.value,
        "error_code": motivo,
    }


# SSH parity: marketplaces sometimes reject price changes because the listing
# is closed/under moderation/ended. SSH classifies those outcomes as "pulado"
# (skipped) rather than hard errors so the UI summary doesn't paint the whole
# push red over inactive listings. We match the same Portuguese substrings the
# SSH router uses, plus the canonical ML error codes.
_SKIPPED_HINTS = (
    "encerrado",
    "encerrada",
    "moderação",
    "moderacao",
    "under_review",
    "listing_closed",
    "item.status.closed",
    "item_closed",
)


def _reclassify_skipped(result: SyncResult) -> SyncResult:
    if result.status != SyncStatus.FATAL:
        return result
    haystack = " ".join(
        str(part).lower()
        for part in (result.error_code, result.error_detail)
        if part
    )
    if not haystack:
        return result
    if any(h in haystack for h in _SKIPPED_HINTS):
        return SyncResult(
            status=SyncStatus.SKIPPED,
            error_code=result.error_code or "listing_closed_or_moderation",
            error_detail=result.error_detail,
            qty_before=result.qty_before,
            qty_after=result.qty_after,
            payload=result.payload,
        )
    return result


async def _dispatch_price_update_link(
    client,
    platform: IntegrationPlatform,
    link: "ProductLink",
    price: float,
    *,
    product_sku: str | None = None,
    canal_esperado: str | None = None,
    tipo_esperado: str | None = None,
    por_variacao: bool = False,
) -> SyncResult:
    """Route price update to the correct client method based on platform,
    using ProductLink as the source of (external_id, variation_id) and
    `product_sku` (the linked davinci.products.sku) for Amazon — which
    addresses listings by seller SKU, NOT external_id.

    `canal_esperado`/`tipo_esperado` (só ML): o update_price confere no item
    vivo se o anúncio é do canal (kit × catálogo) e do tipo (clássico ×
    premium) da coluna antes do PUT.

    `por_variacao` (M-333, só o vínculo de anúncio misto/trava): Shopee conta a
    recusa dentro do 200; TikTok só grava em promoção de nível VARIATION. Só
    vai ao cliente quando ligado (a chamada de sempre não muda)."""
    so_variacao = {"recusa_por_variacao": True} if por_variacao else {}
    so_sku = {"exigir_sku": True} if por_variacao else {}
    try:
        if platform == IntegrationPlatform.ML:
            return await client.update_price(
                item_id=link.external_id,
                price=price,
                variation_id=link.variation_id,
                canal_esperado=canal_esperado,
                tipo_esperado=tipo_esperado,
            )
        elif platform == IntegrationPlatform.SHOPEE:
            return await client.update_price(
                item_id=link.external_id,
                price=price,
                variation_id=link.variation_id,
                **so_variacao,
            )
        elif platform == IntegrationPlatform.MAGALU:
            # Magalu endereça o anúncio pelo SKU (versão com hífen), que é
            # exatamente o external_id gravado no link. update_price converte
            # o preço em reais p/ centavos (normalizer=100) internamente.
            return await client.update_price(
                item_id=link.external_id,
                price=price,
                variation_id=link.variation_id,
            )
        elif platform == IntegrationPlatform.CARREFOUR:
            # The client verifies the linked shop, offer ID and exact seller
            # SKU; its queue confirms the price import and OF22 readback.
            return await client.update_price(link=link, price=price)
        elif platform == IntegrationPlatform.AMAZON:
            # SSH spec: Amazon addresses listings by seller SKU. Prefer the
            # actual product SKU; fall back to external_sku then external_id
            # only when the join didn't resolve.
            sku = product_sku or link.external_sku or link.external_id
            return await client.update_price(sku=sku, price=price)
        elif platform == IntegrationPlatform.TIKTOK:
            # Parity with Shopee: never write the base price. Push the deal
            # price into the active Fixed-Price promotion (activity) instead.
            return await client.update_discount_price(
                product_id=link.external_id,
                sku_id=link.variation_id or "",
                price=price,
                **so_sku,
            )
        elif platform == IntegrationPlatform.TEMU:
            # Preço da Temu ainda não é enviado (a API de preço base exige
            # whitelist): o cliente devolve SKIPPED sem chamar a Temu. Antes
            # isto mandava centavos para uma API que a loja local não tem,
            # com o skuId errado (variation_id era o armazém).
            return await client.update_price(link=link, price=price)
        else:
            return SyncResult(
                status=SyncStatus.FATAL,
                error_code="platform_not_implemented",
                error_detail=f"No price push for {platform.value}",
            )
    except Exception as e:  # noqa: BLE001
        logger.error(
            "pricing_push_dispatch_error",
            platform=platform.value,
            link_id=str(link.id),
            external_id=link.external_id,
            error=str(e)[:500],
        )
        return SyncResult(
            status=SyncStatus.FATAL,
            error_code="push_dispatch_error",
            error_detail=str(e)[:500],
        )
