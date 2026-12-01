"""Composição e Produto modelo de Cadastros › Produtos (M-208, 01/12/2026).

Pedido do dono (Prévia 65, 01/12/2026): "Em produto composição, você deve escolher o centro de
custo, nomear a composição e falar qual a estrutura da composição. Exemplo, composição kit 1 no
centro de custo de celular. A estrutura vai ser sempre mais 001."

Os cadastros moram em Cadastros › Produtos (models/produto_cadastro.py): o tipo "Composição"
(chave 'composicao', com a `estrutura`, ex.: "+a001") e o tipo "Modelo" (chave 'modelo'), cada
nome num centro de custo (`centro_custo_id`, obrigatório nesses dois tipos).

* `ordem_natural`: a ordem dos menus e da aba (A–Z com o número na ordem: Kit 2 antes de Kit 10).
* `carregar`: todas as Composições e todos os Modelos, com o nome do centro, numa consulta.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CentroCusto, ProdutoCadastro, ProdutoCadastroTipo
from app.models.produto_cadastro import CHAVE_COMPOSICAO, CHAVE_MODELO


def ordem_natural(nome: str | None) -> tuple:
    """A–Z de gente (sem acento e sem maiúsculas) com o NÚMERO na ordem: Kit 1, Kit 2 … Kit 10;
    M1 … M6, ME1, ME2, P1 … P8. As partes alternam sempre texto e número (o re.split com o grupo
    começa por texto), então duas chaves nunca comparam texto com número; o nome como está só
    desempata."""
    sem_acento = "".join(
        c for c in unicodedata.normalize("NFKD", str(nome or "")) if not unicodedata.combining(c)
    ).casefold()
    partes = tuple(int(p) if i % 2 else p for i, p in enumerate(re.split(r"(\d+)", sem_acento)))
    return (partes, str(nome or ""))


@dataclass(frozen=True)
class CadastroCentro:
    """Uma Composição ou um Modelo de Cadastros › Produtos, com o centro de custo dele."""

    id: UUID
    nome: str
    chave: str
    centro_custo_id: UUID | None
    centro_custo: str | None
    estrutura: str | None  # como foi gravada (só na Composição)


@dataclass(frozen=True)
class Catalogo:
    """As Composições e os Modelos, lidos de uma vez (uma consulta)."""

    composicoes: dict[UUID, CadastroCentro]
    modelos: dict[UUID, CadastroCentro]
    tags: tuple[str, ...] = ()


def ordenados(cadastros: Sequence[CadastroCentro]) -> list[CadastroCentro]:
    """Por centro de custo e nome, em A–Z com o número na ordem (o menu e a aba de Cadastros)."""
    return sorted(cadastros, key=lambda c: (ordem_natural(c.centro_custo), ordem_natural(c.nome)))


async def carregar(session: AsyncSession, tags: Sequence[str] = ()) -> Catalogo:
    """Todas as Composições e todos os Modelos, com o nome do centro, numa consulta."""
    linhas = (
        await session.execute(
            select(
                ProdutoCadastro.id,
                ProdutoCadastro.nome,
                ProdutoCadastroTipo.chave,
                ProdutoCadastro.centro_custo_id,
                CentroCusto.nome,
                ProdutoCadastro.estrutura,
            )
            .join(ProdutoCadastroTipo, ProdutoCadastroTipo.id == ProdutoCadastro.tipo_id)
            .outerjoin(CentroCusto, CentroCusto.id == ProdutoCadastro.centro_custo_id)
            .where(ProdutoCadastroTipo.chave.in_((CHAVE_COMPOSICAO, CHAVE_MODELO)))
        )
    ).all()
    composicoes: dict[UUID, CadastroCentro] = {}
    modelos: dict[UUID, CadastroCentro] = {}
    for cid, nome, chave, centro_id, centro_nome, estrutura in linhas:
        c = CadastroCentro(cid, nome, chave, centro_id, centro_nome, estrutura)
        (composicoes if chave == CHAVE_COMPOSICAO else modelos)[cid] = c
    return Catalogo(composicoes, modelos, tuple(tags))
