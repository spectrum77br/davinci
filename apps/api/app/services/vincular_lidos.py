# ruff: noqa: S608 — schema interpolado vem de DATABASE_SCHEMA (config
# confiável, nunca input de usuário); mesmo padrão do listings_import.
"""Vincular os anúncios JÁ LIDOS, sem ler a loja (M-815 "Só vincular" e M-814 "ao abrir a aba").

Pedido (Harry, 12/12/2026): "Só vincular · sem ler a loja. Roda o vínculo automático pelo código
nos anúncios já lidos. Leva segundos." E (M-814 item 2) "ao abrir a aba Estoque › Anúncios, em
segundo plano e sem travar a tela, em todos os sem vínculo".

O QUE LÊ: as variações que as leituras guardaram (`listing_variations`: ML, Shopee e Amazon —
`anuncios_variacoes.PLATAFORMAS_COLETA`), sem as que sumiram da loja, sem as que faltaram na
última leitura (`faltou_em`, ainda sem confirmar) e sem as "variações não lidas" (sem código
conhecido). Anúncio encerrado/excluído/congelado ou em revisão na loja não ganha vínculo. As
outras plataformas não guardam o que foi lido: ficam para a leitura (Atualizar).

A REGRA é a que estiver valendo, a MESMA dos leitores do auto_link:
  * chave ANUNCIOS_VINCULO_SEM_TAG desligada (a de fábrica): só o código EXATO (`_SkuIndex`, com
    os produtos excluídos no cadastro do ERP fora; código de dois produtos = ambíguo);
  * ligada: e, se o exato não achar, o código sem a tag (services/vinculo_sem_tag), só no anúncio
    ATIVO na loja.
Só cria vínculo em chave SEM vínculo nenhum (não move, não apaga, não mexe no vínculo manual), e
pula como a leitura pula: desfeito à mão (M-158), apagado da base e ainda inativo (M-465, aqui sem
gravar nada), encerrado na loja e o que está na lixeira do Estoque › Anúncios (M-813: nem
conta como visto; só volta se alguém restaurar). Não grava a lista (`listings`) nem as
variações, não envia estoque nem preço: o vínculo novo recebe o Estoque de venda na rodada do
DaVinci (como qualquer vínculo criado pela leitura). Quem chama roda dentro da trava de massa
(um job).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import and_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Integration, IntegrationPlatform, LinkSyncStatus, Product, ProductLink
from app.services.anuncios_inativos import VIVOS, chaves_excluidas
from app.services.anuncios_lixeira import lixeira_da_conta
from app.services.anuncios_variacoes import PLATAFORMAS_COLETA
from app.services.vinculo_manual import (
    chaves_desfeitas,
    codigos_fora_do_automatico,
    sem_os_excluidos,
)
from app.services.vinculo_sem_tag import anuncio_ativo, indice_sem_tag

logger = structlog.get_logger()

P = IntegrationPlatform
LOTE = 100


def _schema() -> str:
    return get_settings().database_schema


@dataclass
class Regra:
    """Os índices de produto da regra que vale agora — montados UMA vez por rodada e só lidos
    depois (as contas podem usar o mesmo objeto)."""

    exato: Any  # auto_link._SkuIndex
    sem_tag: Any | None  # vinculo_sem_tag.IndiceSemTag (None = chave desligada)
    por_id: dict[Any, Any] = field(default_factory=dict)

    def decidir(self, sku: str | None, status: str | None, *, livre: bool) -> tuple[Any, str]:
        """(produto, motivo): motivo ∈ {'match', 'sem_tag', 'not_found', 'ambiguo', 'sku_vazio'}.
        `livre` = a chave do anúncio não tem vínculo nenhum (só aí a regra nova vale)."""
        if not (sku or "").strip():
            return None, "sku_vazio"
        produto, motivo = self.exato.resolve(sku)
        if produto is not None:
            return produto, "match"
        # Só quando o exato NÃO ACHOU: código de dois produtos (ambíguo) continua sem vínculo.
        if self.sem_tag is not None and motivo == "not_found" and livre and anuncio_ativo(status):
            novo, _m = self.sem_tag.resolve(sku)
            if novo is not None:
                return novo, "sem_tag"
        return None, motivo


async def montar_regra(session: AsyncSession) -> Regra:
    from app.services.auto_link import _SkuIndex

    produtos = (await session.execute(select(Product))).scalars().all()
    fora = await codigos_fora_do_automatico()
    exato = _SkuIndex(sem_os_excluidos(produtos, fora))
    return Regra(
        exato=exato,
        sem_tag=await indice_sem_tag(session, produtos, fora),
        por_id={p.id: p for p in produtos},
    )


def _excluido_inativo(excluidos: Any, external_id: str, status: str | None) -> bool:
    """M-465 sem gravar nada: o anúncio apagado da base que segue inativo não ganha vínculo (a
    volta do vivo quem anota é a leitura)."""
    chaves = getattr(excluidos, "chaves", {}) or {}
    if external_id not in chaves:
        return False
    return (status or "").strip().lower() not in VIVOS and not chaves[external_id]


# Os status que a régua das leituras (list_listings / coletor) dá ao anúncio morto ou parado em
# revisão. O "closed" normalizado vale para TODAS as lojas: o TikTok chega aqui já normalizado
# (FREEZE, PLATFORM_DEACTIVATED e DELETED viram "closed"), e a tabela do auto_link é a do cru.
_FECHADO = "closed"
_EM_REVISAO = frozenset({"under_review", "reviewing"})


def _morto(platform: IntegrationPlatform, status: str | None) -> bool:
    from app.services.auto_link import _morto_pelo_status

    return _morto_pelo_status(platform, status) or (status or "").strip().lower() == _FECHADO


def novo_resumo() -> dict[str, Any]:
    return {
        "vistos": 0,
        "created": 0,
        "criados_sem_tag": 0,
        "already_present": 0,
        "not_found": 0,
        "sku_vazio": 0,
        "sku_ambiguo": 0,
        "desfeito_a_mao": 0,
        "mortos_nao_criados": 0,
        "skipped": 0,
        "mudancas": [],
    }


async def _chaves_existentes(session: AsyncSession, integ: Integration) -> set[tuple[str, str]]:
    existentes: set[tuple[str, str]] = set()
    for ext, var in (
        await session.execute(
            select(ProductLink.external_id, ProductLink.variation_id).where(
                and_(
                    ProductLink.integration_id == integ.id,
                    ProductLink.platform == integ.platform,
                )
            )
        )
    ).all():
        ext, var = ext or "", var or ""
        existentes.add((ext, var))
        if integ.platform == P.SHOPEE and not var:
            # Shopee: o formato legado "item_model" e o anúncio sem modelo (variação "0").
            base, _, model = ext.partition("_")
            if model and base.isdigit() and model.isdigit():
                existentes.add((base, model))
            else:
                existentes.add((ext, "0"))
    return existentes


async def vincular_linhas(
    session: AsyncSession, integ: Integration, regra: Regra, linhas: list[dict[str, Any]]
) -> dict[str, Any]:
    """O miolo: cada linha ({external_id, variation_id, sku, title, stock, status,
    listing_type}) sem vínculo nenhum → vínculo pela regra que vale. Grava e faz commit."""
    from app.services.auto_link import _MAX_MUDANCAS, _marca_catalogo_ml, _safe_flush_batch

    out = novo_resumo()
    existentes = await _chaves_existentes(session, integ)
    desfeitos = await chaves_desfeitas(session, integ.id)
    excluidos = await chaves_excluidas(session, integ.id)
    lixeira = await lixeira_da_conta(session, integ.id)

    pendentes: list[ProductLink] = []
    agora = datetime.now(UTC)
    for ln in linhas:
        ext = str(ln.get("external_id") or "").strip()
        var = str(ln.get("variation_id") or "").strip()
        if integ.platform == P.SHOPEE and not var:
            var = "0"  # a chave que o Vincular grava (P-103)
        chave = (ext, var)
        if not ext:
            continue
        if lixeira.tem(integ.platform, ext, var):
            continue  # M-813: excluído do DaVinci (lixeira): fora até alguém restaurar
        out["vistos"] += 1
        if chave in existentes:
            out["already_present"] += 1
            continue
        status = ln.get("status")
        produto, motivo = regra.decidir(ln.get("sku"), status, livre=True)
        if produto is None:
            chave_resumo = {"not_found": "not_found", "ambiguo": "sku_ambiguo"}.get(
                motivo, "sku_vazio"
            )
            out[chave_resumo] += 1
            continue
        if chave in desfeitos:
            out["desfeito_a_mao"] += 1
            continue
        if _excluido_inativo(excluidos, ext, status):
            out["mortos_nao_criados"] += 1
            continue
        if _morto(integ.platform, status):
            out["mortos_nao_criados"] += 1
            continue
        if (status or "").strip().lower() in _EM_REVISAO:
            # Em revisão na loja: a leitura do Vincular nem traz (só a passada extra do coletor
            # guarda para a aba) — fica sem vínculo, como hoje.
            out["mortos_nao_criados"] += 1
            continue
        sku = str(ln.get("sku") or "").strip()
        novo = ProductLink(
            user_id=integ.user_id,
            product_id=produto.id,
            integration_id=integ.id,
            store_id=integ.store_id,
            platform=integ.platform,
            external_id=ext,
            variation_id=var or None,
            external_sku=sku,
            listing_title=ln.get("title"),
            listing_type=ln.get("listing_type"),
            stock=ln.get("stock"),
            last_sync_status=LinkSyncStatus.OK,
            last_sync_at=agora,
        )
        if integ.platform == P.ML:
            # Como o leitor do ML: a marca de catálogo (do item cru, quando veio) e o status.
            _marca_catalogo_ml(novo, ln)
        pendentes.append(novo)
        existentes.add(chave)
        if motivo == "sem_tag":
            out["criados_sem_tag"] += 1
        if len(out["mudancas"]) < _MAX_MUDANCAS:
            item = {
                "acao": "criado",
                "conta": integ.name,
                "anuncio": ext,
                "variacao": var or None,
                "sku_anuncio": sku,
                "de": None,
                "para": produto.sku,
            }
            if motivo == "sem_tag":
                item["regra"] = "sem_tag"
            out["mudancas"].append(item)
        if len(pendentes) >= LOTE:
            c, s = await _safe_flush_batch(session, pendentes)
            out["created"] += c
            out["skipped"] += s
            pendentes = []
    if pendentes:
        c, s = await _safe_flush_batch(session, pendentes)
        out["created"] += c
        out["skipped"] += s
    if out["skipped"]:
        # O que a rodada recusou (corrida com outra leitura): não conta como criado.
        out["criados_sem_tag"] = min(out["criados_sem_tag"], out["created"])
    await session.commit()
    logger.info(
        "vincular_lidos_conta",
        integration_id=str(integ.id),
        conta=integ.name,
        vistos=out["vistos"],
        criados=out["created"],
        sem_tag=out["criados_sem_tag"],
    )
    return out


async def vincular_conta(session: AsyncSession, integ: Integration, regra: Regra) -> dict[str, Any]:
    """ "Só vincular" de uma conta: as variações guardadas dela (sem as que sumiram e sem as
    "variações não lidas") → `vincular_linhas`."""
    if integ.platform not in PLATAFORMAS_COLETA or integ.archived_at is not None:
        return novo_resumo()
    sc = _schema()
    rows = (
        await session.execute(
            text(
                "SELECT external_id, variation_id, sku_loja, titulo, estoque_loja, status,"
                f' listing_type FROM "{sc}".listing_variations'
                " WHERE integration_id = :i AND sumiu_em IS NULL AND faltou_em IS NULL"
                " AND NOT variacoes_nao_lidas"
                " ORDER BY external_id, variation_id"
            ),
            {"i": integ.id},
        )
    ).all()
    linhas = [
        {
            "external_id": r.external_id,
            "variation_id": r.variation_id,
            "sku": r.sku_loja,
            "title": r.titulo,
            "stock": r.estoque_loja,
            "status": r.status,
            "listing_type": r.listing_type,
        }
        for r in rows
    ]
    return await vincular_linhas(session, integ, regra, linhas)


async def sem_vinculo_nas_contas(session: AsyncSession, ids: list[UUID]) -> int | None:
    """Quantas variações guardadas dessas contas continuam sem vínculo (não sumiram da loja e não
    estão encerradas). None = nenhuma conta guarda as variações."""
    if not ids:
        return None
    sc = _schema()
    guardam = (
        (
            await session.execute(
                select(Integration.id).where(
                    Integration.id.in_(ids), Integration.platform.in_(tuple(PLATAFORMAS_COLETA))
                )
            )
        )
        .scalars()
        .all()
    )
    if not guardam:
        return None
    r = await session.execute(
        text(
            f'SELECT count(*) FROM "{sc}".listing_variations lv'
            " WHERE lv.integration_id = ANY(CAST(:ids AS uuid[]))"
            " AND lv.sumiu_em IS NULL AND NOT lv.variacoes_nao_lidas"
            " AND COALESCE(lv.status, '') <> 'closed'"
            f' AND NOT EXISTS (SELECT 1 FROM "{sc}".product_links pl'
            " WHERE pl.integration_id = lv.integration_id"
            " AND ((pl.external_id = lv.external_id"
            " AND COALESCE(pl.variation_id, '') = COALESCE(lv.variation_id, ''))"
            " OR (lv.platform = 'shopee' AND pl.variation_id IS NULL AND ("
            " pl.external_id = lv.external_id || '_' || lv.variation_id"
            " OR (pl.external_id = lv.external_id AND lv.variation_id = '0')))))"
        ),
        {"ids": [str(i) for i in guardam]},
    )
    return int(r.scalar() or 0)
