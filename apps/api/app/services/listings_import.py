# ruff: noqa: S608 — schema interpolado vem de DATABASE_SCHEMA (config
# confiável, nunca input de usuário); mesmo padrão do job_details.
"""Listings import + auto-link by SKU (Fase 8).

Two entry points:
- `run_import_listings`: marketplace-scoped fetch via the marketplace client's
  `list_listings()` async iterator, upsert into `davinci.listings` keyed by
  `(integration_id, external_id)`.
- `run_auto_import_link`: scan listings with `product_id IS NULL` and a
  non-blank SKU, attach the product whose `(user_id, sku)` matches.

Both are designed to be idempotent — re-running a recent import refreshes
title/price/stock/status without orphaning rows; auto-link ignores listings
already linked.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import and_, func, select, update
from sqlalchemy import text as sa_text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import (
    BackgroundJob,
    BackgroundJobStatus,
    Integration,
    IntegrationPlatform,
    Listing,
    ListingStatus,
    Product,
    ProductLink,
)
from app.security.cipher import decrypt_json, encrypt_json
from app.services.anuncios_inativos import ChavesExcluidas, chaves_excluidas, tem_excluidos
from app.services.anuncios_lixeira import (
    Lixeira,
    lixeira_da_conta,
    sql_fora_da_lixeira,
    tem_na_lixeira,
)
from app.services.anuncios_variacoes import coletor_de_leitura, leitura_inteira
from app.services.auto_link import _magalu_sku_key, _SkuIndex
from app.services.marketplaces.carrefour import CarrefourClient
from app.services.marketplaces.magalu import MagaluClient
from app.services.marketplaces.ml import MercadoLivreClient
from app.services.marketplaces.shopee import ShopeeClient
from app.services.marketplaces.temu import TemuClient, TemuListaPorProduto
from app.services.marketplaces.tiktok import TikTokClient
from app.services.vinculo_manual import codigos_fora_do_automatico, sem_os_excluidos

logger = structlog.get_logger()


def _now() -> datetime:
    return datetime.now(UTC)


async def _heartbeat(session: AsyncSession, job: BackgroundJob) -> None:
    job.last_heartbeat_at = _now()
    await session.commit()


def _coerce_status(raw: str | None) -> ListingStatus:
    if not raw:
        return ListingStatus.ACTIVE
    try:
        return ListingStatus(raw)
    except ValueError:
        return ListingStatus.INACTIVE


def _client_for_listings(session: AsyncSession, integ: Integration):
    """Returns a marketplace client that supports `list_listings` or None.

    Bling and Amazon are intentionally not wired here — Bling listings are
    materialized from the `products` table, and Amazon SP-API listings retrieval
    is out of scope for this phase.

    TikTok entra em 17/11/2026 (botão Atualizar): o `list_listings` dele só lê
    (a busca de produtos é um POST de consulta). O token renovado do TikTok
    vem em `token_expires_at`, não em `expires_at`: o on_refresh grava as
    credenciais e não mexe na coluna."""
    creds = decrypt_json(integ.credentials)

    async def on_refresh(new_creds: dict) -> None:
        integ.credentials = encrypt_json(new_creds)
        exp = new_creds.get("expires_at")
        if exp:
            integ.token_expires_at = datetime.fromtimestamp(int(exp), tz=UTC)
        await session.commit()

    if integ.platform == IntegrationPlatform.SHOPEE:
        return ShopeeClient(creds, on_token_refresh=on_refresh)
    if integ.platform == IntegrationPlatform.ML:
        return MercadoLivreClient(creds, on_token_refresh=on_refresh)
    if integ.platform == IntegrationPlatform.MAGALU:
        return MagaluClient(creds, on_token_refresh=on_refresh, integration_id=integ.id)
    if integ.platform == IntegrationPlatform.CARREFOUR:
        return CarrefourClient(creds, on_token_refresh=on_refresh, integration_id=integ.id)
    if integ.platform == IntegrationPlatform.TIKTOK:
        return TikTokClient(creds, on_token_refresh=on_refresh)
    if integ.platform == IntegrationPlatform.TEMU:
        # 24/11/2026 (loja local BR): só lê (temu.local.sku.list.retrieve).
        # A lista guarda uma linha por produto (goodsId): o leitor junta os
        # SKUs do produto (senão o último SKU lido, o excluído, mandava na
        # linha). O vínculo por SKU (goodsId, skuId) é do Vincular (auto_link),
        # não da promoção abaixo.
        return TemuListaPorProduto(TemuClient(creds))
    return None


async def _upsert_listing(
    session: AsyncSession,
    *,
    user_id: UUID,
    integ: Integration,
    norm: dict[str, Any],
    criar_encerrado: bool = True,
    manter_tipo_ml: bool = False,
    excluidos: ChavesExcluidas | None = None,
    lixeira: Lixeira | None = None,
) -> str:
    """Returns 'created' | 'updated' | 'skipped'.

    `criar_encerrado=False` (botão Atualizar e a rodada da Shopee): anúncio
    encerrado/excluído que o DaVinci ainda não conhecia não vira linha nova
    ('skipped'); o que já existe é atualizado normalmente.

    `manter_tipo_ml=True` (botão Atualizar, decisão do dono 17/11/2026): o
    tipo do anúncio do ML (premium/clássico) não muda — a view da Margem
    (vw_conciliacao_margens_marketplace) escolhe a conta de preço por ele. Na
    linha que já existe fica o gravado; na linha NOVA do ML fica NULL.
    A view escolhe a linha do SKU por `updated_at DESC LIMIT 1` (o LATERAL
    listing_match, por integration_id+sku+platform): por isso, no ML, a linha
    que já existe NÃO ganha updated_at novo (senão a ordem da leitura, que no
    ML não é garantida, trocava premium ↔ clássico a cada clique) e a linha
    nova entra MAIS VELHA que as outras do mesmo SKU (a de tipo NULL nunca
    passa na frente). A Flex e a vigia usam `imported_at`, que continua
    mudando.

    `excluidos` (M-465): o anúncio apagado da base fica de fora ('skipped')
    enquanto a loja disser que está inativo ou encerrado.

    `lixeira` (M-813): o anúncio na lixeira do Estoque › Anúncios fica de fora
    ('skipped') até alguém restaurar — a variação que está lá, ou o anúncio
    inteiro quando a linha da lista saiu com ele."""
    external_id = (norm.get("external_id") or "").strip()
    if not external_id:
        return "skipped"
    if lixeira and lixeira.fora_da_lista(integ.platform, external_id, norm.get("variation_id")):
        return "skipped"
    if excluidos and await excluidos.pular(external_id, norm.get("status")):
        return "skipped"

    existing = (
        await session.execute(
            select(Listing).where(
                and_(
                    Listing.integration_id == integ.id,
                    Listing.external_id == external_id,
                )
            )
        )
    ).scalar_one_or_none()

    sku = norm.get("sku")
    title = (norm.get("title") or "").strip() or external_id
    status = _coerce_status(norm.get("status"))
    tipo_fixo = manter_tipo_ml and integ.platform == IntegrationPlatform.ML

    if existing is None:
        if not criar_encerrado and status == ListingStatus.CLOSED:
            return "skipped"
        if lixeira is not None:
            # M-813: a linha NOVA (a que voltaria um anúncio excluído) confere a lixeira de novo
            # — quem excluiu no meio desta leitura não vê a linha voltar. No máximo a cada 5 s.
            await lixeira.recarregar(session)
            if lixeira.fora_da_lista(integ.platform, external_id, norm.get("variation_id")):
                return "skipped"
        extra: dict[str, Any] = {}
        if tipo_fixo and sku:
            mais_velha = (
                await session.execute(
                    select(func.min(Listing.updated_at)).where(
                        Listing.integration_id == integ.id,
                        Listing.sku == sku,
                        Listing.platform == integ.platform,
                    )
                )
            ).scalar()
            if mais_velha is not None:
                extra["updated_at"] = mais_velha - timedelta(seconds=1)
        row = Listing(
            user_id=user_id,
            integration_id=integ.id,
            platform=integ.platform,
            external_id=external_id,
            sku=sku,
            listing_type=None if tipo_fixo else norm.get("listing_type"),
            title=title,
            description=norm.get("description"),
            price=norm.get("price"),
            stock=norm.get("stock"),
            status=status,
            category=norm.get("category"),
            thumbnail_url=norm.get("thumbnail_url"),
            raw_data=norm.get("raw") or {},
            imported_at=_now(),
            **extra,
        )
        session.add(row)
        return "created"

    existing.sku = sku
    if not tipo_fixo:
        existing.listing_type = norm.get("listing_type")
    existing.title = title
    existing.description = norm.get("description")
    existing.price = norm.get("price")
    existing.stock = norm.get("stock")
    existing.status = status
    existing.category = norm.get("category")
    existing.thumbnail_url = norm.get("thumbnail_url")
    existing.raw_data = norm.get("raw") or {}
    existing.imported_at = _now()
    if tipo_fixo:
        # SET updated_at = listings.updated_at: o onupdate do TimestampMixin
        # não dispara (a linha escolhida pela Margem não muda).
        existing.updated_at = Listing.updated_at
    return "updated"


def _ler_id_sql(obj: str, chave: str) -> str:
    """SQL que lê `obj -> chave` como a `_marca_catalogo_ml` (auto_link) lê um
    id — `str(valor or "").strip()`. Devolve 'v' + o texto lido, 'p' (valor
    "falso" no Python: a função pula / grava NULL) ou 'r' (não dá para ler
    igual à função: o vínculo nasce sem marca nenhuma).

    Cada tipo é testado com CASE antes de abrir o JSON (um anúncio ruim não
    derruba o INSERT dos outros). Só se lê o que não deixa dúvida: texto com as
    pontas em ASCII visível depois de tirar os espaços (o strip do Python tira
    também tab, quebra de linha…) e número inteiro de até 16 caracteres (float
    grande sai em notação científica no Python)."""
    j = f"({obj} -> '{chave}')"
    t = f"({obj} ->> '{chave}')"
    return f"""(CASE
            WHEN {j} IS NULL OR jsonb_typeof({j}) = 'null' THEN 'p'
            WHEN jsonb_typeof({j}) = 'boolean' THEN
                CASE WHEN {j} = CAST('false' AS jsonb) THEN 'p' ELSE 'r' END
            WHEN jsonb_typeof({j}) = 'string' THEN
                CASE WHEN {t} = '' THEN 'p'
                     WHEN btrim({t}, ' ') = '' THEN 'v'
                     WHEN btrim({t}, ' ') ~ '^[!-~]' AND btrim({t}, ' ') ~ '[!-~]$'
                         THEN 'v' || btrim({t}, ' ')
                     ELSE 'r' END
            WHEN jsonb_typeof({j}) = 'number' THEN
                CASE WHEN CAST({t} AS numeric) = 0 THEN 'p'
                     WHEN {t} ~ '^-?[0-9]+$' AND length({t}) <= 16 THEN 'v' || {t}
                     ELSE 'r' END
            WHEN {j} IN (jsonb_build_object(), jsonb_build_array()) THEN 'p'
            ELSE 'r'
        END)"""


# M-343 (03/12/2026): a marca de catálogo do ML no vínculo que nasce da lista.
# Antes só o Vincular Automático gravava a marca (`_marca_catalogo_ml`); o
# vínculo da promoção nascia sem ela e a coluna ML Catálogo mostrava "Sem
# anúncio vinculado nesta conta" (e o anúncio caía na conferência da coluna de
# Kit). Os valores são os que a função gravaria com o mesmo item cru:
# - só ML, só item cru que é objeto e tem a chave catalog_listing;
# - catalog_listing: só o booleano true (o texto "true" vira false);
# - catalog_product_id: sem espaço nas pontas, vazio vira NULL;
# - catalogo_relacionado: os ids de item_relations, na ordem, por vírgula;
# - anuncio_status: o status como o leitor do ML normaliza (ausente/vazio →
#   active; fora de active/paused/closed/under_review/inactive → inactive);
# - catalogo_lido_em: a hora em que a linha da lista foi lida (imported_at).
# Tudo ou nada: item_relations que não é lista/null/ausente, item que não dá
# para ler igual à função, catalog_listing true sem item_relations (não dá
# para saber se é sincronizado) ou status de tipo estranho → as cinco ficam
# NULL e o vínculo nasce como antes. As colunas são TEXT (sem tamanho máximo).
_MARCA_CATALOGO_SQL = f"""
            LEFT JOIN LATERAL (
                SELECT
                    CASE WHEN m.ok THEN m.catalogo END AS catalog_listing,
                    CASE WHEN m.ok THEN NULLIF(substr(m.produto, 2), '') END
                        AS catalog_product_id,
                    CASE WHEN m.ok THEN NULLIF(substr(m.relacionados, 2), '') END
                        AS catalogo_relacionado,
                    CASE WHEN m.ok THEN l.imported_at END AS catalogo_lido_em,
                    CASE WHEN m.ok THEN m.status END AS anuncio_status
                FROM (
                    SELECT lido.*,
                           COALESCE(lido.tem_chave
                                    AND l.imported_at IS NOT NULL
                                    AND left(lido.produto, 1) <> 'r'
                                    AND lido.status IS NOT NULL
                                    AND left(lido.relacionados, 1) = 'v', false) AS ok
                    FROM (
                        SELECT
                            COALESCE(base.r ? 'catalog_listing', false) AS tem_chave,
                            COALESCE((base.r -> 'catalog_listing') = CAST('true' AS jsonb),
                                     false) AS catalogo,
                            {_ler_id_sql('base.r', 'catalog_product_id')} AS produto,
                            CASE
                                WHEN base.r IS NULL THEN NULL
                                WHEN (base.r -> 'status') IS NULL
                                     OR jsonb_typeof(base.r -> 'status') = 'null'
                                    THEN 'active'
                                WHEN jsonb_typeof(base.r -> 'status') = 'string' THEN
                                    -- COLLATE "C": só A–Z viram minúsculas, como no
                                    -- .lower() do Python para estas palavras (o
                                    -- "İ" do turco não vira "i").
                                    CASE WHEN lower((base.r ->> 'status') COLLATE "C") IN (
                                              'active', 'paused', 'closed',
                                              'under_review', 'inactive')
                                             THEN lower((base.r ->> 'status') COLLATE "C")
                                         WHEN (base.r ->> 'status') = '' THEN 'active'
                                         ELSE 'inactive' END
                                WHEN (base.r -> 'status') IN (
                                         CAST('false' AS jsonb), jsonb_build_object(),
                                         jsonb_build_array())
                                    THEN 'active'
                                WHEN jsonb_typeof(base.r -> 'status') = 'number' THEN
                                    CASE WHEN CAST(base.r ->> 'status' AS numeric) = 0
                                         THEN 'active' END
                                ELSE NULL
                            END AS status,
                            CASE
                                WHEN base.r IS NULL THEN NULL
                                WHEN NOT (base.r ? 'item_relations') THEN
                                    CASE WHEN (base.r -> 'catalog_listing')
                                              = CAST('true' AS jsonb)
                                         THEN 'r' ELSE 'v' END
                                WHEN jsonb_typeof(base.r -> 'item_relations') = 'null'
                                    THEN 'v'
                                WHEN jsonb_typeof(base.r -> 'item_relations') <> 'array'
                                    THEN 'r'
                                ELSE (
                                    SELECT CASE
                                        WHEN bool_or(x.lido = 'r') THEN 'r'
                                        ELSE 'v' || COALESCE(
                                            string_agg(substr(x.lido, 2), ',' ORDER BY x.n)
                                                FILTER (WHERE left(x.lido, 1) = 'v'),
                                            '')
                                    END
                                    FROM (
                                        SELECT e.n,
                                               CASE WHEN jsonb_typeof(e.v) = 'object'
                                                    THEN {_ler_id_sql('e.v', 'id')}
                                                    ELSE 'p' END AS lido
                                        FROM jsonb_array_elements(
                                            CASE WHEN jsonb_typeof(
                                                     base.r -> 'item_relations') = 'array'
                                                 THEN base.r -> 'item_relations'
                                                 ELSE CAST('[]' AS jsonb) END
                                        ) WITH ORDINALITY AS e(v, n)
                                    ) x
                                )
                            END AS relacionados
                        FROM (
                            -- (raw_data - ''): uma cópia já descomprimida (tira só
                            -- a chave '', que nada lê). Os OFFSET 0 impedem o
                            -- Postgres de achatar as subconsultas e repetir o
                            -- item_relations e a leitura do item em cada coluna
                            -- (03/12: 30 s → 0,5 s com toda a lista fresca).
                            SELECT CASE WHEN l.platform = 'ml'
                                             AND jsonb_typeof(l.raw_data) = 'object'
                                        THEN (l.raw_data - '') END AS r
                            OFFSET 0
                        ) base
                        OFFSET 0
                    ) lido
                    OFFSET 0
                ) m
            ) mc ON true"""


async def _create_product_links_for_matched(
    session: AsyncSession, integration_ids: list[UUID] | None = None
) -> int:
    """Promote matched `listings` into `product_links` rows.

    `integration_ids` (M-160, Atualizar por conta): só as linhas dessas contas.
    Sem ele (a rotina das 02h/14h e a importação), todas — o SQL é o de antes.

    A listing carries the (product, integration, external_id, sku, title,
    stock) tuple. The orchestrator only pushes stock per `product_link`, so
    a listing matched via `_link_by_sku` is invisible to sync_all until a
    corresponding row exists in `product_links`. Skip rows that already
    exist for (integration_id, platform, external_id).

    Shopee: `listings` não tem coluna de variação, então o model_id vem
    embutido no external_id ("item_model"). O link canônico — o formato que
    o auto_link grava direto da API — é (external_id=item, variation_id=
    model). Promover o id composto cru criava um SEGUNDO link pro mesmo
    anúncio (estoque 2x na tela de produtos); decompomos aqui e checamos
    existência nos dois formatos.

    Schema vem de DATABASE_SCHEMA (config confiável, nunca input de usuário):
    o "davinci." hardcoded ignorava o search_path do engine de teste e fazia
    os TESTES gravarem product_links em PRODUÇÃO.

    Filtro de 17/11/2026 (pré-requisito do botão Atualizar, que deixa a lista
    do ML fresca): a linha da lista é UMA por anúncio, mas o vínculo é por
    VARIAÇÃO. Só se promove o que a linha diz sem adivinhar — anúncio sem
    variação (ML sem `variations`, Shopee sem `model`), ainda vivo, de conta
    não arquivada, das plataformas que a lista representa bem (ML, Shopee,
    Magalu e Carrefour) e, no ML/Shopee/Carrefour, com o SKU da linha igual
    ao do produto (o product_id da linha pode ser velho). TikTok e Amazon
    ficam com o Vincular, que lê a conta ao vivo. A Shopee sem modelo usa a
    variação '0', a chave que o Vincular grava. O Carrefour NÃO tem leitor no
    Vincular (cai em 'deferred_to_listings_cron'): esta promoção é o único
    caminho que cria o vínculo dele — a oferta do Mirakl não tem variação
    (variation_id NULL, external_id = o da linha).

    M-343 (03/12/2026): o vínculo NOVO do ML nasce com a marca de catálogo
    lida no item cru da linha (`_MARCA_CATALOGO_SQL`, os mesmos valores da
    `_marca_catalogo_ml`); o vínculo que já existe não muda.
    """
    schema = get_settings().database_schema
    so_contas = ""
    params: dict[str, Any] = {}
    if integration_ids is not None:
        so_contas = "AND l.integration_id = ANY(CAST(:so_contas AS uuid[]))"
        params["so_contas"] = [str(i) for i in integration_ids]
    sem_excluidos = ""
    if await tem_excluidos(session):
        # M-465: anúncio apagado da base e ainda inativo não ganha vínculo.
        sem_excluidos = f"""AND NOT (l.status IN ('inactive', 'closed') AND EXISTS (
                  SELECT 1 FROM "{schema}".anuncios_excluidos ae
                  WHERE ae.integration_id = l.integration_id
                    AND ae.external_id = l.external_id
                    AND ae.voltou_em IS NULL))"""
    fora_da_lixeira = ""
    if await tem_na_lixeira(session):
        # M-813: anúncio na lixeira do Estoque › Anúncios não ganha vínculo até ser restaurado.
        fora_da_lixeira = sql_fora_da_lixeira(
            schema,
            conta="l.integration_id",
            anuncio="""CASE WHEN l.platform = 'shopee' AND l.external_id ~ '^[0-9]+_[0-9]+$'
                     THEN split_part(l.external_id, '_', 1) ELSE l.external_id END""",
            variacao="""CASE WHEN l.platform = 'shopee' AND l.external_id ~ '^[0-9]+_[0-9]+$'
                     THEN split_part(l.external_id, '_', 2)
                     WHEN l.platform = 'shopee' THEN '0' END""",
        )
    sql = sa_text(
        f"""
        WITH src AS (
            SELECT
                l.user_id, l.product_id, l.integration_id, i.store_id,
                l.platform, l.external_id AS raw_external_id, l.sku, l.title,
                l.listing_type, l.stock,
                CASE WHEN l.platform = 'shopee' AND l.external_id ~ '^[0-9]+_[0-9]+$'
                     THEN split_part(l.external_id, '_', 1)
                     ELSE l.external_id END AS link_external_id,
                CASE WHEN l.platform = 'shopee' AND l.external_id ~ '^[0-9]+_[0-9]+$'
                     THEN split_part(l.external_id, '_', 2)
                     WHEN l.platform = 'shopee' THEN '0'
                     ELSE NULL END AS link_variation_id,
                -- M-343: a marca de catálogo do ML (NULL fora do ML / sem a chave)
                mc.catalog_listing AS marca_catalog_listing,
                mc.catalog_product_id AS marca_catalog_product_id,
                mc.catalogo_relacionado AS marca_catalogo_relacionado,
                mc.catalogo_lido_em AS marca_catalogo_lido_em,
                mc.anuncio_status AS marca_anuncio_status
            FROM "{schema}".listings l
            JOIN "{schema}".integrations i ON i.id = l.integration_id
            JOIN "{schema}".products p ON p.id = l.product_id
            {_MARCA_CATALOGO_SQL}
            WHERE l.product_id IS NOT NULL
              AND i.archived_at IS NULL
              AND l.platform IN ('ml', 'shopee', 'magalu', 'carrefour')
              AND l.status <> 'closed'
              -- ML: só item SEM variações (o vínculo de variação é do Vincular)
              AND (l.platform <> 'ml' OR COALESCE(jsonb_array_length(
                    CASE WHEN jsonb_typeof(l.raw_data -> 'variations') = 'array'
                         THEN l.raw_data -> 'variations' END), 0) = 0)
              -- Shopee: só linha sem modelo
              AND (l.platform <> 'shopee' OR NOT (l.raw_data ? 'model'))
              -- ML/Shopee/Carrefour: o SKU da linha é o do produto (minúsculas,
              -- espaços juntados — a régua do _norm_sku do Vincular)
              AND (l.platform NOT IN ('ml', 'shopee', 'carrefour') OR
                   lower(btrim(regexp_replace(COALESCE(l.sku, ''), '\\s+', ' ', 'g')))
                   = lower(btrim(regexp_replace(COALESCE(p.sku, ''), '\\s+', ' ', 'g'))))
              -- Manual mappings can target any status; automatic promotion
              -- must not recreate an unpublished Magalu predecessor.
              AND (l.platform <> 'magalu' OR (
                  l.status = 'active'
                  AND UPPER(BTRIM(l.raw_data ->> 'status')) = 'PUBLISHED'
              ))
              -- Só anúncio lido há pouco. A tabela `listings` parou em
              -- 19/05/2026: promover a foto velha RESSUSCITAVA vínculo que
              -- alguém tinha apagado (1.106 da Amazon voltaram em 03/07) e
              -- religava anúncio no produto de maio. Hoje quem cria e move
              -- vínculo é a varredura diária (auto_link), lendo a conta ao vivo.
              AND l.imported_at >= NOW() - INTERVAL '2 days'
              {so_contas}
              {sem_excluidos}
              {fora_da_lixeira}
        )
        INSERT INTO "{schema}".product_links (
            id, user_id, product_id, integration_id, store_id, platform,
            external_id, variation_id, external_sku, listing_title,
            listing_type, stock, price,
            last_sync_status, last_sync_at, created_at, updated_at,
            catalog_listing, catalog_product_id, catalogo_relacionado,
            catalogo_lido_em, anuncio_status
        )
        SELECT
            gen_random_uuid(), src.user_id, src.product_id, src.integration_id,
            src.store_id, src.platform, src.link_external_id,
            src.link_variation_id, src.sku, src.title,
            src.listing_type, src.stock, NULL, 'pending', NULL, NOW(), NOW(),
            src.marca_catalog_listing, src.marca_catalog_product_id,
            src.marca_catalogo_relacionado, src.marca_catalogo_lido_em,
            src.marca_anuncio_status
        FROM src
        WHERE NOT EXISTS (
              -- formato cru do listing já linkado (qualquer variação)
              SELECT 1 FROM "{schema}".product_links pl
              WHERE pl.integration_id = src.integration_id
                AND pl.platform = src.platform
                AND pl.external_id = src.raw_external_id
          )
          AND NOT EXISTS (
              -- formato canônico (item, model) já linkado
              SELECT 1 FROM "{schema}".product_links pl
              WHERE pl.integration_id = src.integration_id
                AND pl.platform = src.platform
                AND pl.external_id = src.link_external_id
                AND COALESCE(pl.variation_id, '') = COALESCE(src.link_variation_id, '')
          )
          AND NOT EXISTS (
              -- M-158: chave desfeita à mão (só volta se alguém escolher o produto)
              SELECT 1 FROM "{schema}".vinculo_desfeito vd
              WHERE vd.integration_id = src.integration_id
                AND vd.platform = src.platform
                AND vd.external_id = src.link_external_id
                AND COALESCE(vd.variation_id, '') = COALESCE(src.link_variation_id, '')
          )
        """
    )
    if integration_ids is not None and not integration_ids:
        return 0
    r = await session.execute(sql, params) if params else await session.execute(sql)
    return r.rowcount or 0


async def _link_magalu_by_sku(
    session: AsyncSession, integration_ids: list[UUID] | None = None
) -> int:
    """Resolve o SKU cru pelo catálogo codificado, sem adivinhar '+' de kits.
    `integration_ids` (M-160): só a lista dessas contas."""
    if integration_ids is not None and not integration_ids:
        return 0
    filtros = [
        Listing.platform == IntegrationPlatform.MAGALU,
        Listing.product_id.is_(None),
        Listing.status == ListingStatus.ACTIVE,
        func.upper(func.btrim(Listing.raw_data["status"].astext)) == "PUBLISHED",
    ]
    if integration_ids is not None:
        filtros.append(Listing.integration_id.in_(list(integration_ids)))
    listings = (await session.execute(select(Listing).where(*filtros))).scalars().all()
    if not listings:
        return 0
    products = (await session.execute(select(Product))).scalars().all()
    # M-616: a lista não liga anúncio a produto "deleted" no cadastro do ERP.
    sku_index = _SkuIndex(
        sem_os_excluidos(products, await codigos_fora_do_automatico()),
        normalize=_magalu_sku_key,
    )
    products_by_id = {product.id: product for product in products}
    # A manually corrected ProductLink is authoritative even if the remote
    # SKU has an unrelated suffix, or a different product later uses that SKU.
    existing = {
        (link.integration_id, link.external_id): products_by_id.get(link.product_id)
        for link in (await session.execute(
            select(ProductLink).where(
                ProductLink.platform == IntegrationPlatform.MAGALU,
                ProductLink.variation_id.is_(None),
            )
        )).scalars().all()
    }
    linked = 0
    for listing in listings:
        product = existing.get((listing.integration_id, listing.external_id))
        if product is None:
            product, _reason = sku_index.resolve(listing.external_id)
        if product is None:
            continue
        listing.product_id = product.id
        listing.sku = product.sku
        linked += 1
    if linked:
        # A promoção seguinte usa SQL textual, que não faz autoflush das
        # alterações ORM. Os vínculos precisam ficar visíveis nesta transação.
        await session.flush()
    return linked


# M-616: o teto de códigos excluídos no filtro do UPDATE (o asyncpg aceita 32.767 parâmetros).
_FORA_MAX = 30000


async def _link_by_sku(
    session: AsyncSession, integration_ids: list[UUID] | None = None
) -> int:
    """Single-pass auto-link: set listings.product_id where sku matches.

    Uses a single UPDATE gated by an EXISTS so the rowcount only counts
    listings that actually got linked (otherwise listings with no matching
    product would be counted as updated too, even though `product_id` ends
    up unchanged). Magalu usa o índice de SKU codificado para preservar kits
    e recusar colisões, como o adapter direto de auto_link.

    `integration_ids` (M-160, Atualizar por conta): só a lista dessas contas.
    Sem ele, todas (a rotina das 02h/14h e a importação), como antes."""
    if integration_ids is not None and not integration_ids:
        return 0
    matching_product_subq = (
        select(Product.id)
        .where(Product.sku == Listing.sku)
        .correlate(Listing)
    )
    # SKU de MAIS de um produto não se adivinha (12/11/2026: dois produtos com
    # o mesmo SKU faziam a subquery escalar devolver 2 linhas e a importação
    # inteira caía no fim — "more than one row returned by a subquery"). Igual
    # ao `_SkuIndex` do auto_link, que recusa colisão: fica sem vínculo.
    quantos = (
        select(func.count(Product.id))
        .where(Product.sku == Listing.sku)
        .correlate(Listing)
        .scalar_subquery()
    )
    filtros = [
        Listing.platform != IntegrationPlatform.MAGALU,
        Listing.product_id.is_(None),
        Listing.sku.is_not(None),
        func.length(func.trim(Listing.sku)) > 0,
        quantos == 1,
    ]
    if integration_ids is not None:
        filtros.append(Listing.integration_id.in_(list(integration_ids)))
    # M-616: o SKU de produto "deleted" no cadastro do ERP não liga (o casamento é por SKU igual,
    # então o SKU do anúncio é o código do produto).
    fora = await codigos_fora_do_automatico()
    if fora:
        filtros.append(func.lower(func.btrim(Listing.sku)).not_in(sorted(fora)[:_FORA_MAX]))
    res = await session.execute(
        update(Listing)
        .where(and_(*filtros))
        .values(product_id=matching_product_subq.limit(1).scalar_subquery())
    )
    return (res.rowcount or 0) + await _link_magalu_by_sku(session, integration_ids)


async def run_import_listings(
    session: AsyncSession,
    *,
    job_id: UUID,
    user_id: UUID,
    integration_id: UUID,
    max_pages: int | None = None,
) -> None:
    job = await session.get(BackgroundJob, job_id)
    if job is None:
        logger.error("import_listings_job_missing", job_id=str(job_id))
        return

    job.status = BackgroundJobStatus.RUNNING
    job.started_at = _now()
    job.last_heartbeat_at = _now()
    await session.commit()

    integ = await session.get(Integration, integration_id)
    if integ is None:
        job.status = BackgroundJobStatus.FAILED
        job.error = "integration_not_found"
        job.finished_at = _now()
        await session.commit()
        return

    client = _client_for_listings(session, integ)
    if client is None:
        job.status = BackgroundJobStatus.FAILED
        job.error = f"platform_not_supported:{integ.platform.value}"
        job.finished_at = _now()
        await session.commit()
        return

    summary = {"created": 0, "updated": 0, "skipped": 0, "linked": 0, "product_links": 0}
    try:
        kwargs: dict[str, Any] = {}
        if max_pages is not None:
            kwargs["max_pages"] = max_pages
        # M-157: o coletor das variações ouve esta leitura (sessão própria; o
        # que sai do list_listings e o que se grava aqui não mudam).
        async with coletor_de_leitura(
            integ.id, integ.platform, origem="importar", job_id=job_id
        ) as coletor:
            lendo = coletor.espelhar(client)
            excluidos = await chaves_excluidas(session, integ.id)
            lixeira = await lixeira_da_conta(session, integ.id)
            async for norm in lendo.list_listings(**kwargs):
                outcome = await _upsert_listing(
                    session,
                    user_id=user_id,
                    integ=integ,
                    norm=norm,
                    excluidos=excluidos,
                    lixeira=lixeira,
                )
                summary[outcome] += 1
                job.processed = (job.processed or 0) + 1
                if job.processed % 25 == 0:
                    await _heartbeat(session, job)
            # Os anúncios lidos ficam gravados mesmo se o vínculo abaixo falhar
            # (12/11/2026: a falha no fim desfazia as últimas leituras).
            await session.commit()
            coletor.terminar(
                completa=max_pages is None and leitura_inteira(lendo),
                motivo="importação com limite de páginas" if max_pages is not None else None,
            )

        # Auto-link in the same job so the user sees linked counts up-front.
        summary["linked"] = await _link_by_sku(session)
        summary["product_links"] = await _create_product_links_for_matched(session)

        job.total = (
            summary["created"] + summary["updated"] + summary["skipped"]
        )
        job.status = BackgroundJobStatus.SUCCEEDED
        job.result = summary
    except Exception as e:  # noqa: BLE001
        logger.exception("import_listings_failed", job_id=str(job_id))
        # A transação abortada não aceita mais nada: sem o rollback o commit do
        # `finally` também falhava e a tarefa ficava "rodando" para sempre.
        await session.rollback()
        await session.refresh(job)
        job.status = BackgroundJobStatus.FAILED
        job.error = f"{type(e).__name__}: {e}"[:1000]
    finally:
        job.finished_at = _now()
        await session.commit()


async def run_auto_import_link(session: AsyncSession) -> dict[str, int]:
    """Cron entrypoint: single-tenant CRM — one global pass over all
    unlinked listings."""
    total_linked = await _link_by_sku(session)
    total_product_links = await _create_product_links_for_matched(session)
    await session.commit()
    return {
        "linked": total_linked,
        "product_links": total_product_links,
    }


# ---- Lista de anúncios da Shopee, sozinha, a cada 1h30 (12/11/2026) -----------
#
# Vinicius, 12/11/2026: a lista de anúncios da Shopee no DaVinci parou em
# maio, e o robô do Flex só confere o anúncio que o DaVinci CONHECE — o
# anúncio criado depois, sem vínculo, ficava invisível (25 com Entrega Direta
# ligada sem peça só apareceram depois de importar à mão). "Vamos colocar a
# cada 1h30." Aqui é SÓ a lista: nada de `_link_by_sku` nem
# `_create_product_links_for_matched` — promover a lista em vínculo
# ressuscitava vínculo apagado de propósito (ver o comentário acima); quem
# cria vínculo continua sendo a varredura das 10h (auto_link).

_SHOPEE_SWEEP_LOCK_KEY = 0x6C73686F  # ascii "lsho"


async def importar_anuncios_conta(
    session: AsyncSession,
    integ: Integration,
    *,
    origem: str = "atualizar",
    job_id: UUID | None = None,
    leitura: dict[str, Any] | None = None,
) -> dict[str, int]:
    """Lê TODOS os anúncios da conta pela API (ativos, pausados e banidos) e
    atualiza a lista (`listings`). Grava de 25 em 25 — uma falha no meio
    não perde o que já foi lido.

    Desde 17/11/2026 (botão Atualizar): encerrado que o DaVinci não conhecia
    não vira linha ('skipped'), o tipo do anúncio do ML não muda (Margem) e
    cada anúncio conta UMA vez — o leitor manda uma linha por variação, todas
    na mesma linha da lista. `leitura_completa` só vem quando o cliente diz
    (o ML marca buraco na paginação).

    M-157 (29/11/2026): a mesma leitura grava, à parte, uma linha por
    variação em `listing_variations` (services/anuncios_variacoes, sessão
    própria). `origem` diz quem leu (Atualizar, rodada da Shopee de 1h30…);
    o que se grava na `listings` e o resumo devolvido não mudam. Quem quer
    saber como a leitura terminou passa `leitura` (um dict): recebe o
    `ColetorVariacoes.resumo()` (lida inteira/incompleta/erro, lidas, sumiram…).
    `job_id`/`origem` vão para a `listing_leituras` (o Atualizar por conta, M-160,
    passa `origem="atualizar_por_conta"`)."""
    client = _client_for_listings(session, integ)
    if client is None:
        return {"created": 0, "updated": 0, "skipped": 0}
    resumo: dict[str, Any] = {"created": 0, "updated": 0, "skipped": 0}
    vistos: set[str] = set()
    n = 0
    async with coletor_de_leitura(
        integ.id, integ.platform, origem=origem, job_id=job_id
    ) as coletor:
        lendo = coletor.espelhar(client)
        excluidos = await chaves_excluidas(session, integ.id)
        lixeira = await lixeira_da_conta(session, integ.id)
        async for norm in lendo.list_listings():
            resultado = await _upsert_listing(
                session,
                user_id=integ.user_id,
                integ=integ,
                norm=norm,
                criar_encerrado=False,
                manter_tipo_ml=True,
                excluidos=excluidos,
                lixeira=lixeira,
            )
            ext = (norm.get("external_id") or "").strip()
            if not ext or ext not in vistos:
                resumo[resultado] += 1
                if ext:
                    vistos.add(ext)
            n += 1
            if n % 25 == 0:
                await session.commit()
        await session.commit()
        coletor.terminar(completa=leitura_inteira(lendo))
    if leitura is not None:
        # Plataforma que ainda não guarda as variações também diz como a
        # leitura terminou (`leitura_id` None, resultado em memória — M-160).
        leitura.update(coletor.resumo())
    completa = getattr(client, "listagem_completa", None)
    if completa is not None:
        resumo["leitura_completa"] = bool(completa)
    return resumo


async def importar_anuncios_shopee_sweep() -> dict[str, Any]:
    """Tick do worker: todas as lojas Shopee não arquivadas, uma por vez, cada
    uma na sua sessão (loja com erro não derruba as outras). Uma rodada por
    vez (trava no banco)."""
    from app.db import session_scope
    from app.services.advisory_lock import SYNC_NAMESPACE

    async with session_scope() as trava:
        got = (
            await trava.execute(
                sa_text("SELECT pg_try_advisory_xact_lock(:ns, :key)"),
                {"ns": SYNC_NAMESPACE, "key": _SHOPEE_SWEEP_LOCK_KEY},
            )
        ).scalar()
        if not got:
            return {"skipped": "lock_busy"}
        async with session_scope() as s:
            ids = [
                i
                for (i,) in (
                    await s.execute(
                        select(Integration.id).where(
                            Integration.platform == IntegrationPlatform.SHOPEE,
                            Integration.archived_at.is_(None),
                        )
                    )
                ).all()
            ]
        out: dict[str, Any] = {"lojas": len(ids), "ok": 0, "falhas": 0, "anuncios": 0}
        for iid in ids:
            async with session_scope() as s:
                integ = await s.get(Integration, iid)
                if integ is None:
                    continue
                try:
                    r = await importar_anuncios_conta(s, integ, origem="shopee_1h30")
                except Exception as e:  # noqa: BLE001 — uma loja não derruba as outras
                    await s.rollback()
                    out["falhas"] += 1
                    logger.warning(
                        "shopee_anuncios_import_falhou",
                        integration_id=str(iid),
                        conta=integ.name,
                        erro=f"{type(e).__name__}: {e}"[:300],
                    )
                    continue
                out["ok"] += 1
                out["anuncios"] += r["created"] + r["updated"]
                logger.info(
                    "shopee_anuncios_import_conta", integration_id=str(iid), conta=integ.name, **r
                )
        return out
