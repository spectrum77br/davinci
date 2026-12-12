"""Classificação das lojas usada em Lojas e Faturamento.

Tipos de contas de preço respeitam o vínculo explícito; somente contas sem
vínculo usam a correspondência legada de plataforma e nome da loja.
"""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.deps.auth import user_scope
from app.models import PricingAccount, Segment, StoreInfo, User
from app.services.plataformas import (
    RESERVA_PLATAFORMAS,
    nome_da_plataforma,
    plataformas_do_cadastro,
)

STORE_TO_PRICING_PLATFORM = {
    "ml": "mercadolivre",
    "mercadolivre": "mercadolivre",
    "shopee": "shopee",
    "amazon": "amazon",
    "tiktok": "tiktok",
    "temu": "temu",
    "aliexpress": "aliexpress",
    "magalu": "magalu",
    "shein": "shein",
    "carrefour": "carrefour",
    "netshoes": "netshoes",
}

# These platforms support registration without a price table. Choosing a
# product type must not create pricing accounts or invented fee rules.
MANUAL_DEPARTMENT_PLATFORMS = frozenset({"site"})


# M-769 (11/12/2026): a Vendas segue o cadastro de Plataforma (M-756). O código gravado continua
# o da Vendas: o "ml" do cadastro é "mercadolivre" aqui (STORE_TO_PRICING_PLATFORM) e código novo
# passa como ele mesmo; o Site fica fora (MANUAL_DEPARTMENT_PLATFORMS). Só o NOME vem do cadastro
# (a mesma troca da tela: apps/web/lib/plataformasVendas.ts). Quem monta tela, mensagem ou valida
# chama `ler_plataformas_da_vendas` UMA vez por chamada (rota ou passada do worker); depois os
# síncronos (`plataformas_da_vendas`, `nome_na_vendas`) usam essa leitura, sem banco por linha.
_cadastro_lido: list[dict] | None = None


def codigo_na_vendas(codigo: object) -> str:
    """O código do cadastro como a Vendas grava: 'ml' → 'mercadolivre'; o resto igual."""
    valor = str(getattr(codigo, "value", codigo) or "").strip().lower()
    return STORE_TO_PRICING_PLATFORM.get(valor, valor)


def plataformas_da_vendas() -> list[str]:
    """Os códigos da Vendas na ordem do cadastro, sem o Site (a última leitura deste processo;
    sem nenhuma, a reserva da M-756)."""
    fonte = _cadastro_lido if _cadastro_lido is not None else RESERVA_PLATAFORMAS
    saida: list[str] = []
    for p in fonte:
        codigo = codigo_na_vendas(p["codigo"] if isinstance(p, dict) else getattr(p, "codigo", p))
        if codigo and codigo not in MANUAL_DEPARTMENT_PLATFORMS and codigo not in saida:
            saida.append(codigo)
    return saida


async def ler_plataformas_da_vendas(session: AsyncSession | None = None) -> list[str]:
    """Lê o cadastro (uma vez por rota ou passada) e devolve `plataformas_da_vendas()`. Leitura que
    falha: a M-756 devolve a última lida ou a reserva."""
    global _cadastro_lido
    lista = await (
        plataformas_do_cadastro(session) if session is not None else plataformas_do_cadastro()
    )
    # Leitura vazia (cadastro sem nenhuma) não apaga a Vendas: fica a reserva.
    _cadastro_lido = list(lista or ()) or None
    return plataformas_da_vendas()


def nome_na_vendas(valor: object) -> str:
    """O Nome do cadastro para o código da Vendas ('mercadolivre' → o do ml); fora do cadastro, o
    próprio código. Síncrono: usa a última leitura."""
    codigo = str(getattr(valor, "value", valor) or "")
    if not codigo:
        return ""
    if _cadastro_lido is not None:
        return nome_da_plataforma(codigo, _cadastro_lido)
    return nome_da_plataforma(codigo)


def manual_store_departments(row: StoreInfo) -> set[str]:
    if (row.platform or "").strip().lower() not in MANUAL_DEPARTMENT_PLATFORMS:
        return set()
    return set(row.manual_departments or [])


@dataclass(frozen=True)
class StoreDepartments:
    departments: list[str]
    has_pricing: bool


async def resolve_store_departments(
    session: AsyncSession, user: User, stores: Sequence[StoreInfo]
) -> dict[UUID, StoreDepartments]:
    """Resolve all supplied stores in one query, keeping caller's store scope.

    A pricing account contributes only to the store referenced by its FK,
    regardless of name/platform. Accounts without an FK use the same platform
    and an exact name or a name followed by a space (e.g. ``kfa classico``).
    Child segments do not classify stores; only root segments count.
    """
    if not stores:
        return {}
    accounts = (
        await session.execute(
            select(
                PricingAccount.name,
                PricingAccount.platform,
                PricingAccount.store_info_id,
                Segment.slug,
            )
            .join(Segment, Segment.id == PricingAccount.segment_id)
            .where(
                Segment.parent_id.is_(None),
                user_scope(PricingAccount, user),
                # A coluna de catálogo (06/10/2026) tem o nome da conta de kit e
                # nenhuma loja: não classifica loja (a base já classifica).
                PricingAccount.canal == "kit",
            )
        )
    ).all()
    linked: dict[UUID, set[str]] = defaultdict(set)
    legacy: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for name, platform, store_info_id, slug in accounts:
        if not slug:
            continue
        if store_info_id is not None:
            linked[store_info_id].add(slug)
            continue
        normalized_name = (name or "").strip().lower()
        if normalized_name:
            platform_value = platform.value if hasattr(platform, "value") else str(platform)
            legacy[platform_value.lower()].append((normalized_name, slug))

    result: dict[UUID, StoreDepartments] = {}
    for store in stores:
        pricing_departments = set(linked.get(store.id, ()))
        name = (store.account_name or "").strip().lower()
        platform = (store.platform or "").strip().lower()
        pricing_platform = STORE_TO_PRICING_PLATFORM.get(platform, platform)
        if name:
            pricing_departments.update(
                slug for account_name, slug in legacy.get(pricing_platform, ())
                if account_name == name or account_name.startswith(name + " ")
            )
        result[store.id] = StoreDepartments(
            departments=sorted(pricing_departments | manual_store_departments(store)),
            has_pricing=bool(pricing_departments),
        )
    return result
