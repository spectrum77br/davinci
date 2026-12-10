"""Anúncios inativos: apagar da base e não trazer de volta na leitura (M-465).

Pedido do dono (04/12/2026): "Anúncios inativos pode excluir da base do sistema." Inativo = linha de
`listings` com status inactive ou closed; pausado e em revisão não entram.

`avaliar` (só leitura) diz o que pode sair e o que fica, com o motivo. Fica sempre o anúncio de
produto ativo no Bling: na Amazon e no Carrefour "inativo" quer dizer sem estoque, e é o vínculo que
manda o estoque novo e o reativa. `apagar` apaga em lotes a linha de `listings`, as variações e os
vínculos (o estoque virtual e a fila de envio do Carrefour vão junto; `sync_logs`, pedidos e o
estado do Flex ficam) e guarda a chave e uma cópia em `anuncios_excluidos`. Enquanto a loja disser
que o anúncio está inativo ou encerrado, as leituras o pulam (`ChavesExcluidas`); se ele voltar a
ficar vivo lá, volta normalmente.

Desfazer: cada item de `dados` é {"tabela", "linha"}; `jsonb_populate_record` devolve a linha à
tabela, e `voltou_em = now()` tira o anúncio da lista.

A chave é a das leituras e do vínculo. Na Amazon a `listings` guarda o ASIN (lista lida de março a
maio, sem leitor hoje), e o resto do sistema usa o SKU da loja: lá a chave é o SKU. O ASIN muda
quando o anúncio é refeito, e o velho parece inativo com o SKU vendendo.
"""

from __future__ import annotations

import asyncio
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import delete, func, select, text, tuple_, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from app.config import get_settings
from app.db import session_scope
from app.models import (
    AnuncioExcluido,
    BackgroundJob,
    BackgroundJobStatus,
    BackgroundJobType,
    BlingOrder,
    FlexAnuncioEstado,
    Integration,
    IntegrationPlatform,
    LinkSyncStatus,
    Listing,
    ListingStatus,
    ListingVariation,
    Product,
    ProductLink,
    SyncLog,
)
from app.models.enums import SyncLogAction
from app.services import estoque_familia, saldo_lojas_erp
from app.services.bling_situacoes import (
    SITUACAO_AGUARDANDO_CANCELAMENTO_STR,
    SITUACAO_EM_ABERTO,
    SITUACOES_ENVIADO_ETIQUETA_STR,
)
from app.services.vinculo_manual import eh_manual

logger = structlog.get_logger()

INATIVOS = (ListingStatus.INACTIVE, ListingStatus.CLOSED)
VIVOS = frozenset({"active", "paused", "under_review"})
# Nestas lojas o anúncio zerado aparece como inativo e volta quando recebe estoque.
ZERADO_FICA_INATIVO = (IntegrationPlatform.AMAZON, IntegrationPlatform.CARREFOUR)
LOTE_APAGAR = 100
DIAS_ENVIO_CERTO = 7
# Pedido que ainda não saiu. Mais velho que 30 dias é fantasma do espelho do Bling (routers/nf).
SITUACOES_ABERTAS = (
    str(SITUACAO_EM_ABERTO),
    *SITUACOES_ENVIADO_ETIQUETA_STR,
    SITUACAO_AGUARDANDO_CANCELAMENTO_STR,
)
DIAS_PEDIDO_ABERTO = 30

FICA_PEDIDO = "tem pedido em aberto"
FICA_FLEX = "Flex ligado com saldo"
FICA_VIVO = "a última leitura da loja diz que está ativo, pausado ou em revisão"
FICA_MANUAL = "tem vínculo escolhido à mão"
FICA_ATIVO = "é de produto ativo no Bling"
FICA_ESTOQUE = "tem vínculo com estoque no produto ou na loja"
FICA_ENVIO = f"recebeu envio de estoque nos últimos {DIAS_ENVIO_CERTO} dias"
FICA_EM_USO = "em uso por outra rotina: fica para a próxima rodada"


@dataclass
class Avaliado:
    listing: Listing
    conta: str
    chave: str
    vinculos: list[ProductLink]
    variacoes: list[ListingVariation]
    motivo: str | None  # por que fica; None = pode ser apagado


# --------------------------------------------------------------------------- leituras


async def _tem_tabela(session: AsyncSession) -> bool:
    """A migration 0568 já rodou? Sem ela, ninguém está excluído e as leituras seguem."""
    nome = f'"{get_settings().database_schema}".anuncios_excluidos'
    return (
        await session.execute(text("SELECT to_regclass(:t) IS NOT NULL"), {"t": nome})
    ).scalar_one()


def _skus_ativos():
    """Os SKUs (em minúsculas) dos produtos ativos no Bling; situação desconhecida conta."""
    return select(func.lower(Product.sku)).where(func.coalesce(Product.situacao, "A") == "A")


class ChavesExcluidas:
    """Os anúncios apagados de UMA conta, lidos uma vez por leitura. O valor da chave diz se o
    anúncio volta mesmo inativo: loja em que inativo é falta de estoque, e o SKU voltou a ser de
    produto ativo (sem o vínculo ninguém manda estoque, e ele nunca ficaria vivo)."""

    def __init__(self, integration_id: UUID, chaves: dict[str, bool]) -> None:
        self.integration_id = integration_id
        self.chaves = chaves

    async def pular(self, external_id: str, status: str | None) -> bool:
        """A leitura deve pular este anúncio? Vivo na loja (basta uma variação), ele sai da lista e
        volta; inativo, encerrado ou sem situação, continua de fora."""
        if external_id not in self.chaves:
            return False
        if (status or "").strip().lower() not in VIVOS and not self.chaves[external_id]:
            return True
        del self.chaves[external_id]
        try:
            async with session_scope() as s:
                await s.execute(text("SET LOCAL lock_timeout = '5s'"))
                await s.execute(
                    update(AnuncioExcluido)
                    .where(
                        AnuncioExcluido.integration_id == self.integration_id,
                        AnuncioExcluido.external_id == external_id,
                    )
                    .values(voltou_em=func.now())
                )
        except Exception:  # noqa: BLE001 — a próxima leitura tira da lista
            logger.exception("anuncio_excluido_voltar_falhou", external_id=external_id)
        return False


async def chaves_excluidas(session: AsyncSession, integration_id: UUID) -> ChavesExcluidas:
    chaves: dict[str, bool] = {}
    if await _tem_tabela(session):
        for external_id, platform, de_ativo in await session.execute(
            select(
                AnuncioExcluido.external_id,
                AnuncioExcluido.platform,
                func.lower(AnuncioExcluido.sku).in_(_skus_ativos()),
            ).where(
                AnuncioExcluido.integration_id == integration_id,
                AnuncioExcluido.voltou_em.is_(None),
            )
        ):
            chaves[external_id] = bool(de_ativo) and platform in ZERADO_FICA_INATIVO
    return ChavesExcluidas(integration_id, chaves)


async def tem_excluidos(session: AsyncSession) -> bool:
    return await _tem_tabela(session) and bool(
        (
            await session.execute(
                select(AnuncioExcluido.external_id)
                .where(AnuncioExcluido.voltou_em.is_(None))
                .limit(1)
            )
        ).first()
    )


# --------------------------------------------------------------------------- avaliar


def _chave(listing: Listing) -> str:
    if listing.platform == IntegrationPlatform.AMAZON:
        return (listing.sku or "").strip() or listing.external_id
    return listing.external_id


def _candidatos():
    return (
        select(Listing)
        .options(
            load_only(
                Listing.user_id,
                Listing.integration_id,
                Listing.platform,
                Listing.external_id,
                Listing.sku,
                Listing.title,
                Listing.status,
                Listing.imported_at,
            )
        )
        .where(Listing.status.in_(INATIVOS))
        .order_by(Listing.id)
    )


def _sku(sku: str | None) -> str:
    """O SKU sem o lote: o robô da prioridade troca o lote do item (dg053.ci → dg053.sp)."""
    return estoque_familia.familia_do_pedido(sku) or (sku or "").strip().lower()


async def _pedidos_abertos(
    session: AsyncSession, contas: dict[UUID, Integration]
) -> dict[UUID, set[str]]:
    """Os SKUs com pedido em aberto, por conta. O pedido não guarda o anúncio, só o SKU e a loja;
    conta sem loja do Bling ligada conta o pedido de qualquer loja."""
    from app.services.conciliacao_extrato import bling_store_ids_da_loja

    por_loja: dict[str | None, set[str]] = defaultdict(set)
    for loja, sku in await session.execute(
        select(BlingOrder.loja, BlingOrder.item_codigo)
        .where(
            BlingOrder.situacao.in_(SITUACOES_ABERTAS),
            BlingOrder.data >= datetime.now(UTC) - timedelta(days=DIAS_PEDIDO_ABERTO),
            BlingOrder.item_codigo.is_not(None),
        )
        .distinct()
    ):
        por_loja[loja].add(_sku(sku))
    abertos = {}
    for iid, conta in contas.items():
        lojas = await bling_store_ids_da_loja(session, conta) or set(por_loja)
        abertos[iid] = {sku for loja in lojas for sku in por_loja.get(loja, ())}
    return abertos


async def _publicavel(session: AsyncSession, produto: Product, cache: dict[str, int]) -> int:
    """O número que o anúncio receberia. M-705 (Ligado): código sem registro no Estoque = saldo
    desconhecido — conta como "tem estoque" (o anúncio fica; nada é apagado no escuro)."""
    try:
        return await estoque_familia.saldo_publicavel(session, produto, cache=cache)
    except saldo_lojas_erp.SemRegistroNoEstoqueError:
        return 1


def _vivo_na_loja(a: Avaliado) -> bool:
    """Leitura mais nova que a da lista diz que o anúncio está vivo?"""
    lido = a.listing.imported_at
    return any(
        v.status in VIVOS and v.sumiu_em is None and v.visto_em >= lido for v in a.variacoes
    ) or any(
        v.anuncio_status in VIVOS and (v.catalogo_lido_em is None or v.catalogo_lido_em >= lido)
        for v in a.vinculos
    )


async def avaliar(
    session: AsyncSession, listings: list[Listing] | None = None
) -> list[Avaliado]:
    """Só leitura: cada anúncio inativo (ou os de `listings`) e, se ele fica, o motivo."""
    if listings is None:
        listings = list((await session.execute(_candidatos())).scalars())
    if not listings:
        return []
    chaves = {(x.integration_id, _chave(x)) for x in listings}
    contas = {
        i.id: i
        for i in (
            await session.execute(
                select(Integration).where(Integration.id.in_({iid for iid, _ in chaves}))
            )
        ).scalars()
    }

    vinculos: dict[tuple[UUID, str], list[ProductLink]] = defaultdict(list)
    produtos: dict[UUID, Product] = {}
    for link, produto in await session.execute(
        select(ProductLink, Product)
        .join(Product, Product.id == ProductLink.product_id)
        .where(tuple_(ProductLink.integration_id, ProductLink.external_id).in_(chaves))
    ):
        vinculos[link.integration_id, link.external_id].append(link)
        produtos[produto.id] = produto
    variacoes: dict[tuple[UUID, str], list[ListingVariation]] = defaultdict(list)
    for v in (
        await session.execute(
            select(ListingVariation).where(
                tuple_(ListingVariation.integration_id, ListingVariation.external_id).in_(chaves)
            )
        )
    ).scalars():
        variacoes[v.integration_id, v.external_id].append(v)
    flex = set(
        (
            await session.execute(
                select(FlexAnuncioEstado.integration_id, FlexAnuncioEstado.external_id).where(
                    tuple_(FlexAnuncioEstado.integration_id, FlexAnuncioEstado.external_id).in_(
                        chaves
                    ),
                    FlexAnuncioEstado.observado == "ligado",
                    FlexAnuncioEstado.saldo_sp > 0,
                )
            )
        ).tuples()
    )
    desde = datetime.now(UTC) - timedelta(days=DIAS_ENVIO_CERTO)
    enviados = set(
        (
            await session.execute(
                select(SyncLog.product_link_id)
                .where(
                    SyncLog.product_link_id.in_([x.id for v in vinculos.values() for x in v]),
                    SyncLog.action == SyncLogAction.UPDATE_STOCK,
                    SyncLog.status == LinkSyncStatus.OK,
                    SyncLog.created_at >= desde,
                )
                .distinct()
            )
        ).scalars()
    )
    abertos = await _pedidos_abertos(session, contas)
    ativos = set((await session.execute(_skus_ativos())).scalars())
    cache: dict[str, int] = {}

    async def _motivo(a: Avaliado) -> str | None:
        iid = a.listing.integration_id
        skus = {a.listing.sku, *(v.sku_loja for v in a.variacoes)}
        for link in a.vinculos:
            skus |= {link.external_sku, produtos[link.product_id].sku}
        if {_sku(s) for s in skus if s} & abertos[iid]:
            return FICA_PEDIDO
        if (iid, a.chave) in flex:
            return FICA_FLEX
        if _vivo_na_loja(a):
            return FICA_VIVO
        if any(eh_manual(v) for v in a.vinculos):
            return FICA_MANUAL
        vivos = [v for v in a.vinculos if v.morto_desde is None]
        do_anuncio = {produtos[v.product_id].sku for v in vivos}
        if a.listing.platform in ZERADO_FICA_INATIVO:
            do_anuncio.add(a.listing.sku)
        if {(s or "").lower() for s in do_anuncio} & ativos:
            return FICA_ATIVO
        for link in vivos:
            # O saldo do próprio produto também segura: SKU excluído no Bling publica 0. E o da
            # loja (último envio): a situação da lista pode ser velha, com o anúncio já vendendo.
            produto = produtos[link.product_id]
            if max(produto.stock or 0, link.stock or 0) > 0 or (
                await _publicavel(session, produto, cache) > 0
            ):
                return FICA_ESTOQUE
        for link in vivos:
            if link.id in enviados or (
                link.last_sync_status == LinkSyncStatus.OK
                and link.last_sync_at is not None
                and link.last_sync_at >= desde
            ):
                return FICA_ENVIO
        return None

    avaliados = []
    for x in listings:
        chave = _chave(x)
        a = Avaliado(
            listing=x,
            conta=(contas[x.integration_id].name or "").strip(),
            chave=chave,
            vinculos=vinculos[x.integration_id, chave],
            variacoes=variacoes[x.integration_id, chave],
            motivo=None,
        )
        a.motivo = await _motivo(a)
        avaliados.append(a)
    return avaliados


async def so_nas_variacoes(session: AsyncSession) -> int:
    """Quantos anúncios inativos só existem em `listing_variations` (não são apagados)."""
    s = get_settings().database_schema
    return (
        await session.execute(
            text(
                f"""
                SELECT count(*) FROM (
                    SELECT integration_id, external_id FROM "{s}".listing_variations
                    GROUP BY 1, 2 HAVING bool_and(status IN ('inactive', 'closed'))
                ) v
                WHERE NOT EXISTS (
                    SELECT 1 FROM "{s}".listings l
                    WHERE l.integration_id = v.integration_id
                      AND v.external_id = CASE WHEN l.platform = 'amazon' AND btrim(l.sku) <> ''
                                               THEN btrim(l.sku) ELSE l.external_id END
                )
                """  # noqa: S608 — schema vem da configuração
            )
        )
    ).scalar_one()


def resumir(avaliados: list[Avaliado]) -> dict[str, Any]:
    """Apagados (ou que sairiam) e os que ficam: por loja e conta, e por motivo."""
    por_conta: dict[tuple[str, str], Counter] = defaultdict(Counter)
    for a in avaliados:
        por_conta[a.listing.platform.value, a.conta]["ficaram" if a.motivo else "apagados"] += 1
    return {
        "apagados": sum(1 for a in avaliados if not a.motivo),
        "ficaram": sum(1 for a in avaliados if a.motivo),
        "por_conta": [
            {"loja": loja, "conta": conta, "apagados": n["apagados"], "ficaram": n["ficaram"]}
            for (loja, conta), n in sorted(por_conta.items())
        ],
        "por_motivo": dict(Counter(a.motivo for a in avaliados if a.motivo).most_common()),
    }


# --------------------------------------------------------------------------- apagar


async def _apagar_avaliados(s: AsyncSession, avaliados: list[Avaliado]) -> None:
    """Apaga os do lote que podem sair (a transação é de quem chama)."""
    saem = [a for a in avaliados if a.motivo is None]
    ids_vinculos = {v.id for a in saem for v in a.vinculos}
    # SKIP LOCKED: vínculo em uso (envio de estoque, Vincular) não espera nem é apagado. Nem o que
    # mudou depois de avaliado (updated_at).
    travados = set(
        (
            await s.execute(
                select(ProductLink.id, ProductLink.updated_at)
                .where(ProductLink.id.in_(ids_vinculos))
                .with_for_update(skip_locked=True)
            )
        ).tuples()
    )
    for a in saem:
        if any((v.id, v.updated_at) not in travados for v in a.vinculos):
            a.motivo = FICA_EM_USO
    saem = [a for a in saem if a.motivo is None]
    if not saem:
        return

    ids = {
        Listing: {a.listing.id for a in saem},
        ListingVariation: {v.id for a in saem for v in a.variacoes},
        ProductLink: {v.id for a in saem for v in a.vinculos},
    }
    copias: dict[UUID, dict[str, Any]] = {}
    for modelo, quais in ids.items():
        linha = func.to_jsonb(modelo.__table__.table_valued(), type_=JSONB)
        for id_, dados in await s.execute(select(modelo.id, linha).where(modelo.id.in_(quais))):
            copias[id_] = {"tabela": modelo.__tablename__, "linha": dados}

    # Na Amazon dois anúncios (ASINs) podem ter o mesmo SKU: uma chave só.
    por_chave: dict[tuple[UUID, str], list[Avaliado]] = defaultdict(list)
    for a in saem:
        por_chave[a.listing.integration_id, a.chave].append(a)
    for (integration_id, chave), grupo in sorted(por_chave.items()):
        a = grupo[0]
        novo = pg_insert(AnuncioExcluido).values(
            integration_id=integration_id,
            external_id=chave,
            platform=a.listing.platform,
            sku=a.listing.sku,
            titulo=a.listing.title,
            dados=[
                copias[x.id]
                for x in (*(g.listing for g in grupo), *a.variacoes, *a.vinculos)
                if x.id in copias
            ],
        )
        await s.execute(
            novo.on_conflict_do_update(
                index_elements=["integration_id", "external_id"],
                set_={
                    "sku": novo.excluded.sku,
                    "titulo": novo.excluded.titulo,
                    "excluido_em": func.now(),
                    "voltou_em": None,
                    "dados": AnuncioExcluido.dados.op("||")(novo.excluded.dados),
                },
            )
        )
    for modelo in (ProductLink, ListingVariation, Listing):
        await s.execute(
            delete(modelo)
            .where(modelo.id.in_(ids[modelo]))
            .execution_options(synchronize_session=False)
        )


async def apagar(*, pausa: float = 0.2) -> dict[str, Any]:
    """Uma rodada de verdade: em lotes curtos, reavaliando cada lote na hora de apagar. Devolve o
    resumo e o grava no histórico (`background_jobs`, a tela Sincronizações)."""
    inicio = datetime.now(UTC)
    async with session_scope() as s:
        if not await _tem_tabela(s):
            raise RuntimeError("Falta a migration 0568 (anuncios_excluidos): nada foi apagado.")
        fila = (
            await s.execute(
                select(Listing.id).where(Listing.status.in_(INATIVOS)).order_by(Listing.id)
            )
        ).scalars().all()

    feitos: list[Avaliado] = []
    falhas = 0
    for n in range(0, len(fila), LOTE_APAGAR):
        ids = fila[n : n + LOTE_APAGAR]
        try:
            async with session_scope() as s:
                await s.execute(text("SET LOCAL lock_timeout = '5s'"))
                lote = list(
                    (
                        await s.execute(
                            _candidatos()
                            .where(Listing.id.in_(ids))
                            .with_for_update(skip_locked=True)
                        )
                    ).scalars()
                )
                avaliados = await avaliar(s, lote)
                await _apagar_avaliados(s, avaliados)
            feitos += avaliados
        except Exception:  # noqa: BLE001 — um lote com erro não segura os outros
            falhas += len(ids)
            logger.exception("anuncios_inativos_lote_falhou", anuncios=len(ids))
        await asyncio.sleep(pausa)

    resumo = resumir(feitos)
    if falhas:
        resumo["falhas"] = falhas
    if feitos:
        async with session_scope() as s:
            s.add(
                BackgroundJob(
                    type=BackgroundJobType.AUTO_LINK,
                    status=BackgroundJobStatus.SUCCEEDED,
                    created_by=feitos[0].listing.user_id,
                    total=len(feitos),
                    processed=resumo["apagados"],
                    payload={"trigger": "anuncios_inativos"},
                    result=resumo,
                    started_at=inicio,
                    finished_at=datetime.now(UTC),
                )
            )
    return resumo
