"""Produto marcado nos Shorts do YouTube (Shopping afiliado) — 01/12/2026.

O canal da Charlots entrou no Programa de Afiliados do YouTube Shopping. A API
do YouTube NÃO marca produto (só o Studio, à mão, ou a marcação automática do
YouTube, que sugere concorrentes). Quem marca é o robô do Mac
(~/Desktop/youtube-produtos), num Chrome próprio logado no canal: ele pede a
vez aqui, cola o link do anúncio no Studio e devolve o resultado.

Aqui ficam as duas regras do Eduardo (01/12/2026):

- o anúncio é do MERCADO LIVRE: primeiro a loja preferida (Poofy), o anúncio
  de catálogo antes do comum; sem ela, outra loja ML só com anúncio de
  CATÁLOGO ("as ML que tiver com catálogo bom também");
- só anúncio ATIVO e com estoque: botão de compra pra anúncio pausado manda o
  cliente pra uma página sem botão de comprar.

O estado de cada postagem mora em `opcoes.youtube_produtos` (sem migração):
`{"status": marcado|ja_tinha|sem_anuncio|falhou|pego, "itens": [...],
"tentativas": n, "em": iso, "pego_em": iso, "erro": ...}`.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from app.models import MarketingCreative, ProductLink
from app.models.enums import IntegrationPlatform
from app.models.integration import Integration
from app.models.marca import RedeSocial
from app.models.marketing_postagem import MarketingPostagem
from app.services.marketing.shopee_video_anuncio import skus_do_criativo

CHAVE = "youtube_produtos"

# Não voltam pra fila: o produto está no vídeo (marcado pelo robô ou já
# estava lá antes dele).
FEITOS = frozenset({"marcado", "ja_tinha"})
# `sem_anuncio` volta depois deste prazo: o estoque pode voltar e o anúncio
# reativar (a b055.24 estava toda pausada em 01/12/2026).
REVER_SEM_ANUNCIO = timedelta(days=7)
# O robô pegou e não respondeu (Mac desligado, Chrome fechado): devolve à fila.
PRAZO_PEGO = timedelta(minutes=30)
# Falhou N vezes no Studio: para de tentar sozinho — alguém olha.
MAX_TENTATIVAS = 3


@dataclass(slots=True)
class Anuncio:
    sku: str
    external_id: str
    url: str
    loja: str
    catalogo: bool
    titulo: str | None
    estoque: int


def url_ml(external_id: str) -> str:
    """MLB1234 → https://produto.mercadolivre.com.br/MLB-1234 (o Studio aceita
    esse link na busca de produtos e acha o anúncio exato — testado 01/12)."""
    digitos = external_id.strip().upper().removeprefix("MLB").lstrip("-")
    return f"https://produto.mercadolivre.com.br/MLB-{digitos}"


def _nome(loja: str | None) -> str:
    return (loja or "").strip().lower()


async def anuncio_para_sku(
    session: AsyncSession, sku: str, *, loja_preferida: str
) -> Anuncio | None:
    """O melhor anúncio do Mercado Livre pra um SKU, ou None."""
    preferida = _nome(loja_preferida)
    linhas = (
        await session.execute(
            select(
                ProductLink.external_id,
                ProductLink.catalog_listing,
                ProductLink.listing_title,
                ProductLink.listing_type,
                ProductLink.stock,
                Integration.name,
            )
            .join(Integration, Integration.id == ProductLink.integration_id)
            .where(
                ProductLink.platform == IntegrationPlatform.ML,
                ProductLink.morto_desde.is_(None),
                Integration.archived_at.is_(None),
                func.lower(func.btrim(ProductLink.external_sku)) == sku.strip().lower(),
                ProductLink.anuncio_status == "active",
                func.coalesce(ProductLink.stock, 0) > 0,
            )
        )
    ).all()
    candidatos: list[tuple[tuple, Anuncio]] = []
    vistos: set[str] = set()
    for external_id, catalogo, titulo, tipo, estoque, loja in linhas:
        if not external_id or external_id in vistos:
            continue
        e_preferida = bool(preferida) and _nome(loja) == preferida
        if not e_preferida and not catalogo:
            # Outra loja só com anúncio de catálogo.
            continue
        vistos.add(external_id)
        anuncio = Anuncio(
            sku=sku,
            external_id=external_id,
            url=url_ml(external_id),
            loja=(loja or "").strip(),
            catalogo=bool(catalogo),
            titulo=titulo,
            estoque=int(estoque or 0),
        )
        ordem = (
            not e_preferida,
            not catalogo,
            # Premium (parcelado sem juros) converte mais que o Clássico.
            (tipo or "") != "gold_pro",
            -anuncio.estoque,
            external_id,
        )
        candidatos.append((ordem, anuncio))
    if not candidatos:
        return None
    candidatos.sort(key=lambda c: c[0])
    return candidatos[0][1]


def _estado(p: MarketingPostagem) -> dict[str, Any]:
    return dict((p.opcoes or {}).get(CHAVE) or {})


def _quando(valor: Any) -> datetime | None:
    if not valor:
        return None
    try:
        return datetime.fromisoformat(str(valor))
    except ValueError:
        return None


def precisa(p: MarketingPostagem, agora: datetime) -> bool:
    """A postagem ainda precisa do robô?"""
    e = _estado(p)
    status = e.get("status")
    if status in FEITOS:
        return False
    if status == "sem_anuncio":
        em = _quando(e.get("em"))
        return em is None or agora - em >= REVER_SEM_ANUNCIO
    if status == "pego":
        pego = _quando(e.get("pego_em"))
        return pego is None or agora - pego >= PRAZO_PEGO
    if status == "falhou":
        return int(e.get("tentativas") or 0) < MAX_TENTATIVAS
    return True


def _gravar(p: MarketingPostagem, novo: dict[str, Any]) -> None:
    opcoes = dict(p.opcoes or {})
    opcoes[CHAVE] = novo
    p.opcoes = opcoes
    flag_modified(p, "opcoes")


async def lease(
    session: AsyncSession,
    *,
    contas: list[str],
    loja_preferida: str,
    limite: int,
    agora: datetime | None = None,
) -> list[dict[str, Any]]:
    """Os próximos vídeos pro robô, do mais novo pro mais antigo.

    Postagem cujo SKU não tem anúncio que sirva sai daqui marcada como
    `sem_anuncio` (sem passar pelo robô); a que tem vai marcada `pego`, pra
    um segundo robô (ou o mesmo, reiniciado) não pegar de novo antes do
    prazo."""
    agora = agora or datetime.now(UTC)
    contas_norm = [c.strip() for c in contas if c.strip()]
    if not contas_norm:
        return []
    rows = (
        await session.execute(
            select(MarketingPostagem, MarketingCreative)
            .join(MarketingCreative, MarketingCreative.id == MarketingPostagem.creative_id)
            .join(RedeSocial, RedeSocial.id == MarketingPostagem.rede_social_id)
            .where(
                MarketingPostagem.plataforma == "youtube",
                MarketingPostagem.status == "publicado",
                MarketingPostagem.post_external_id.isnot(None),
                RedeSocial.conta.in_(contas_norm),
            )
            .order_by(
                MarketingPostagem.publicado_em.desc().nulls_last(),
                MarketingPostagem.id,
            )
            # FOR NO KEY UPDATE (key_share): a coleta noturna de métricas
            # (23:47, uma transação de ~7 min) insere marketing_postagem_metricas
            # e a FK segura FOR KEY SHARE em cada postagem até o commit. FOR
            # UPDATE colidiria com isso (o lease pulava os posts e o resultado
            # travava além do timeout do robô); aqui só mudam colunas comuns.
            .with_for_update(of=MarketingPostagem, skip_locked=True, key_share=True)
        )
    ).all()
    saida: list[dict[str, Any]] = []
    # Um SKU aparece em dezenas de Shorts (a b055.24 em 45): a busca do anúncio
    # é um seq scan de ~130 ms em product_links, então uma vez por SKU.
    cache: dict[str, Anuncio | None] = {}
    for p, c in rows:
        if len(saida) >= limite:
            break
        if not precisa(p, agora):
            continue
        e = _estado(p)
        skus = skus_do_criativo(c.sku)
        anuncios: list[Anuncio] = []
        faltam: list[str] = []
        for sku in skus:
            if sku not in cache:
                cache[sku] = await anuncio_para_sku(session, sku, loja_preferida=loja_preferida)
            a = cache[sku]
            (anuncios.append(a) if a else faltam.append(sku))
        if not anuncios:
            _gravar(
                p,
                {
                    **e,
                    "status": "sem_anuncio",
                    "skus": skus,
                    "em": agora.isoformat(),
                    "erro": None if skus else "criativo_sem_sku",
                },
            )
            continue
        _gravar(p, {**e, "status": "pego", "pego_em": agora.isoformat()})
        saida.append(
            {
                "postagem_id": str(p.id),
                "video_id": p.post_external_id,
                "post_url": p.post_url,
                "modelo": c.modelo,
                "skus": skus,
                "sem_anuncio": faltam,
                "anuncios": [asdict(a) for a in anuncios],
            }
        )
    await session.commit()
    return saida


async def resultado(
    session: AsyncSession,
    postagem_id: UUID,
    *,
    status: str,
    itens: list[str],
    erro: str | None,
    agora: datetime | None = None,
) -> MarketingPostagem | None:
    agora = agora or datetime.now(UTC)
    p = await session.get(MarketingPostagem, postagem_id, with_for_update={"key_share": True})
    if p is None or p.plataforma != "youtube":
        return None
    e = _estado(p)
    tentativas = int(e.get("tentativas") or 0) + (1 if status == "falhou" else 0)
    _gravar(
        p,
        {
            **e,
            "status": status,
            "itens": itens,
            "erro": (erro or None) and str(erro)[:500],
            "tentativas": tentativas,
            "em": agora.isoformat(),
        },
    )
    await session.commit()
    return p
