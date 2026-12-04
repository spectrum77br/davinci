"""As contas da Conferência: as que têm tabela na aba Contas da Tabela de Preços (M-423).

Entra a conta de Contas que não está arquivada (a loja e a integração dela no ar) e que tem tabela
num centro de custo ativo com a caixinha "Tabela de Preços". Os centros da conta são os dela em
Contas (a loja com tabela de Celular e de Eletro tem os dois).

A linha de `conferencia_shopee_conta` (a caixinha "Conferência") se liga à loja pela régua do
Faturamento (faturamento_contas: a "Conta no DaVinci" — loja, conta_key ou integração). Cadastro que
a régua não liga a loja nenhuma vale pelo nome, sem olhar maiúsculas e espaços.

Aqui só se lê o banco; quem usa: a lista da tela, a coleta do ML e da Amazon e a soma das vendas
(vendas.py).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.deps.team_scope import _chave_da_conta
from app.models import (
    CentroCusto,
    ConferenciaShopeeConta,
    Integration,
    PricingAccount,
    PricingPlatform,
    StoreInfo,
)
from app.models.pricing import CANAL_CATALOGO
from app.services import faturamento_contas
from app.services.conferencia_shopee import centros, plataformas

# A plataforma da Conferência → como a aba Contas a chama.
_EM_CONTAS = {
    "shopee": PricingPlatform.SHOPEE,
    "ml": PricingPlatform.ML,
    "amazon": PricingPlatform.AMAZON,
    "tiktok": PricingPlatform.TIKTOK,
}


@dataclass(frozen=True)
class Centro:
    """Um centro de custo da conta; `id` = a raiz dele em `segments`."""

    id: UUID
    nome: str


@dataclass(frozen=True)
class ContaTabela:
    """Uma conta da aba Contas. `conta` = a linha dela na Conferência (None = sem cadastro)."""

    plataforma: str
    store_info_id: UUID | None
    nome: str
    integration_id: UUID | None
    centros: tuple[Centro, ...]
    conta: ConferenciaShopeeConta | None

    @property
    def marcada(self) -> bool:
        """A caixinha "Conferência". O TikTok ainda não tem cadastro no banco: todas contam."""
        if self.plataforma not in plataformas.PLATAFORMAS:
            return True
        return self.conta is not None and self.conta.ativo


def _escolhida(contas: list[ConferenciaShopeeConta]) -> ConferenciaShopeeConta | None:
    """Duas linhas da Conferência para a mesma loja: vale a marcada."""
    return min(contas, key=lambda c: (not c.ativo, c.ordem, c.nome), default=None)


def _pelo_nome(
    plataforma: str, nome: str, contas: Iterable[ConferenciaShopeeConta]
) -> list[ConferenciaShopeeConta]:
    """Os cadastros com esse nome: o do relatório (a tela deixa mudar) ou a conta_key."""
    chave = _chave_da_conta(plataforma, nome)
    return [
        c
        for c in contas
        if chave in (_chave_da_conta(plataforma, c.nome), _chave_da_conta(plataforma, c.conta_key))
    ]


async def contas_com_tabela(session: AsyncSession, plataforma: str) -> list[ContaTabela]:
    """As contas da plataforma (shopee | ml | amazon | tiktok) com tabela em Contas, A–Z."""
    integ_por_loja = await faturamento_contas.integracoes_das_lojas(session)
    loja_da_tabela = {
        tabela.id: loja
        for loja, tabelas in (
            await faturamento_contas.contas_preco_das_lojas(session, integ_por_loja)
        ).items()
        for tabela in tabelas
    }
    lojas_no_ar = set(
        (await session.execute(select(StoreInfo.id).where(StoreInfo.archived_at.is_(None))))
        .scalars()
        .all()
    )
    raizes = [UUID(raiz) for raiz in await centros.raizes_aceitas(session)]
    # Uma conta de Contas tem uma linha por centro de custo (e, no ML, Clássico e Premium).
    tabelas_da_conta: dict[object, list[PricingAccount]] = defaultdict(list)
    centros_da_conta: dict[object, set[Centro]] = defaultdict(set)
    for tabela, centro in (
        await session.execute(
            select(PricingAccount, CentroCusto.nome)
            .join(CentroCusto, CentroCusto.segment_id == PricingAccount.segment_id)
            .outerjoin(Integration, Integration.id == PricingAccount.integration_id)
            .where(
                PricingAccount.platform == _EM_CONTAS[plataforma],
                PricingAccount.canal != CANAL_CATALOGO,
                PricingAccount.segment_id.in_(raizes),
                Integration.archived_at.is_(None),
            )
            .order_by(PricingAccount.sort_order, PricingAccount.name)
        )
    ).all():
        loja = loja_da_tabela.get(tabela.id)
        if loja is not None and loja not in lojas_no_ar:
            continue
        chave = loja or _chave_da_conta(plataforma, tabela.name)
        tabelas_da_conta[chave].append(tabela)
        centros_da_conta[chave].add(Centro(tabela.segment_id, centro))

    # Os cadastros da plataforma: os da loja pela régua do Faturamento; o resto, pelo nome.
    sem_loja = {
        c.id: c
        for c in (
            await session.execute(
                select(ConferenciaShopeeConta).where(
                    ConferenciaShopeeConta.plataforma == plataforma
                )
            )
        ).scalars()
    }
    da_loja: dict[object, list[ConferenciaShopeeConta]] = {}
    for loja, ligadas in (
        await faturamento_contas.contas_conferencia_das_lojas(session, integ_por_loja)
    ).items():
        da_loja[loja] = [sem_loja.pop(c.id) for c in ligadas if c.id in sem_loja]

    saida = []
    for chave, tabelas in tabelas_da_conta.items():
        nome = tabelas[0].name.strip()
        conta = _escolhida(da_loja.get(chave) or _pelo_nome(plataforma, nome, sem_loja.values()))
        if conta is not None:
            sem_loja.pop(conta.id, None)  # um cadastro serve a uma conta só
        saida.append(
            ContaTabela(
                plataforma=plataforma,
                store_info_id=loja_da_tabela.get(tabelas[0].id),
                nome=nome,
                integration_id=next(
                    (t.integration_id for t in tabelas if t.integration_id is not None), None
                ),
                centros=tuple(sorted(centros_da_conta[chave], key=lambda c: c.nome.casefold())),
                conta=conta,
            )
        )
    return sorted(saida, key=lambda t: t.nome.casefold())
