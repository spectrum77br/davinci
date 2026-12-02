"""Produto modelo, Categoria de venda e Condição de venda na Tabela de Preços (M-288, 02/12/2026).

Pedido do dono (02/12/2026): "acrescentar coluna produto modelo, categoria de venda, condição de
venda, após condição"; "O filtro por kit está vinculado à tabela de cadastro composição". Aqui é só
o SERVIDOR: o GET /api/pricing/grid GANHA campos (nada sai, nada muda de nome, preço e células
iguais); as telas vêm em outros pedidos (M-289, M-290).

Por linha, para quem vê a Tabela:
  • Produto modelo — `produto_regras.produto_modelo_id` (o menu "Produto modelo" do Produtos 2, o
    tipo 'modelo' de Cadastros › Produtos) de cada PEÇA da linha, achada como na Condição (M-195,
    services/pricing/condicao_linha): `pecas_da_linha` + `base_valida` (a chave `sku_base`, sem a
    tag de envio). NÃO é o "Produto modelo fabricante" (M-250), nem o Modelo do certificado.
  • Categoria de venda — o NOME do segmento da linha (`pricing_products.segment_id`), mesmo
    inativo, dos nomes que a grade já leu (`_segment_names_by_id` traz todos); nunca pela posição
    (`product_type`) e nunca `produto_regras.categoria_venda_id` (que só vale sem linha).
Por linha, só para o administrador (a checagem da M-10, a que esconde o kit da conta):
  • Condição de venda — `produto_condicoes_especiais` de cada peça, com o dia de São Paulo e as
    MESMAS funções do Estoque (`resumo_condicao` e `_piso_vigente`, services/produto_regras): a
    peça vale quando o resumo não é "—" (a condição futura também, como lá). O piso da linha é o
    MAIOR das peças que valem com piso, em % (0,05 → 5); 0 é piso.
Na resposta, só com departamento (o centro de custo do departamento é o que aponta para a raiz
dele, `centros_custo.segment_id`, como services/centros_custo.centro_da_raiz; sem centro, []):
  • modelos_cadastrados (todos) e kits_cadastrados (só administrador): os tipos 'modelo' e
    'composicao' de Cadastros › Produtos desse centro ("Kit 1" de outro centro não entra);
  • categorias_venda_cadastradas (todos): os filhos ATIVOS da raiz (as categorias de venda).

Todas as listas saem sem repetir e em A–Z sem olhar maiúscula nem acento, com o número na ordem
("Kit 2" antes de "Kit 10": `ordem_natural`), menos os resumos da Condição de venda, que seguem a
ordem das peças.

Leitura: até 4 consultas por chamada, qualquer que seja o número de linhas (os modelos das peças,
as condições das peças — só administrador —, os cadastros do centro e as categorias ativas), cada
uma num savepoint: a que falhar deixa os campos DELA vazios e vai para o registro (erro), sem
derrubar a grade. A lista de tags vem do leitor da Condição (já lida). Só leitura: nada é gravado.
Quem não é administrador não lê as condições nem os kits (a consulta dele pede só 'modelo').
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    CentroCusto,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoCondicaoEspecial,
    ProdutoRegra,
    Segment,
)
from app.models.produto_cadastro import CHAVE_COMPOSICAO, CHAVE_MODELO
from app.services.pricing.estoque_linha import pecas_da_linha
from app.services.produto_composicao import ordem_natural
from app.services.produto_regras import _piso_vigente, base_valida, resumo_condicao

logger = structlog.get_logger()

# O dia da Condição de venda: o mesmo do Estoque (routers/produto_regras._hoje).
_SP = ZoneInfo("America/Sao_Paulo")
# O resumo do Estoque para "sem condição que vale" (`resumo_condicao`).
SEM_CONDICAO = "—"


def hoje_sp() -> date:
    return datetime.now(_SP).date()


def ordenar(nomes: Iterable[str | None]) -> list[str]:
    """Sem repetir e sem vazio, A–Z sem olhar maiúscula nem acento, com o número na ordem."""
    return sorted({n for n in nomes if n and n.strip()}, key=ordem_natural)


def piso_em_pct(fracao: Decimal) -> float:
    """O piso (fração, como `produto_condicoes_especiais.piso`) em %, número com até 2 casas:
    0,05 → 5.0; 0,0825 → 8.25; 0 → 0.0; -0,125 → -12.5 (o mesmo arredondamento do `_pct` do
    Estoque)."""
    return float((Decimal(fracao) * 100).quantize(Decimal("0.01")))


def categoria_da_linha(
    segment_id: UUID | None,
    folhas: Mapping[UUID, object],
    nomes: Mapping[UUID, str],
) -> str | None:
    """O NOME da categoria de venda da linha, mesmo inativa; None sem categoria. Só o filho de uma
    raiz é categoria de venda (`folhas`, o `leaves_by_id` da grade — a mesma régua da lista do
    Produtos 2); a posição (`product_type`) não entra."""
    if segment_id is None or segment_id not in folhas:
        return None
    return nomes.get(segment_id)


@dataclass(frozen=True)
class CadastroDaLinha:
    """O que a linha ganha. `modelo_codigos` = cada peça, na ordem da linha (a de
    `condicao_codigos`), com o nome do modelo dela (vazio = sem modelo); `condicao_venda_codigos`
    = só as peças com condição que vale, com o resumo."""

    modelo_nomes: tuple[str, ...] = ()
    modelo_codigos: tuple[tuple[str, tuple[str, ...]], ...] = ()
    condicao_venda_resumos: tuple[str, ...] = ()
    condicao_venda_codigos: tuple[tuple[str, str], ...] = ()
    condicao_venda_piso: float | None = None


@dataclass(frozen=True)
class LeitorCadastro:
    """Lido UMA vez para a grade (`carregar_cadastro`) e perguntado por linha (`linha`)."""

    tags: tuple[str, ...]
    hoje: date
    admin: bool
    # sku_base → o nome do Produto modelo.
    modelo_por_base: Mapping[str, str] = field(default_factory=dict)
    # sku_base → as condições especiais (só administrador; vazio para os outros).
    condicoes_por_base: Mapping[str, tuple[ProdutoCondicaoEspecial, ...]] = field(
        default_factory=dict
    )
    modelos_cadastrados: tuple[str, ...] = ()
    kits_cadastrados: tuple[str, ...] = ()
    categorias_venda_cadastradas: tuple[str, ...] = ()

    def linha(self, sku_linha: str | None) -> CadastroDaLinha:
        modelo_codigos: list[tuple[str, tuple[str, ...]]] = []
        modelos: list[str] = []
        resumos: dict[str, None] = {}
        cond_codigos: list[tuple[str, str]] = []
        pisos: list[Decimal] = []
        for peca in pecas_da_linha(sku_linha):
            base = base_valida(peca, self.tags)
            nome = self.modelo_por_base.get(base) if base is not None else None
            nomes = (nome,) if nome else ()
            modelo_codigos.append((peca, nomes))
            modelos.extend(nomes)
            if not self.admin or base is None:
                continue
            conds = list(self.condicoes_por_base.get(base, ()))
            resumo = resumo_condicao(conds, self.hoje)
            if resumo == SEM_CONDICAO:
                continue
            resumos.setdefault(resumo, None)
            cond_codigos.append((peca, resumo))
            piso = _piso_vigente(conds, self.hoje)
            if piso is not None:
                pisos.append(Decimal(piso))
        return CadastroDaLinha(
            modelo_nomes=tuple(ordenar(modelos)),
            modelo_codigos=tuple(modelo_codigos),
            condicao_venda_resumos=tuple(resumos),
            condicao_venda_codigos=tuple(cond_codigos),
            condicao_venda_piso=piso_em_pct(max(pisos)) if pisos else None,
        )


async def _ler[T](
    session: AsyncSession, leitura: str, ler: Callable[[], Awaitable[T]], vazio: T
) -> T:
    """Uma leitura num savepoint: falhou, volta o savepoint, registra o erro e devolve `vazio`
    (a grade segue com as outras leituras)."""
    try:
        async with session.begin_nested():
            return await ler()
    except Exception as e:  # noqa: BLE001 — leitura nova nunca derruba o /grid
        logger.error(
            "pricing_grid_cadastro_falhou", leitura=leitura, err=type(e).__name__, msg=str(e)[:200]
        )
        return vazio


async def _modelos_das_pecas(session: AsyncSession, bases: Sequence[str]) -> dict[str, str]:
    """{sku_base: nome do Produto modelo}; só o tipo 'modelo', como o Estoque (`catalogo.modelos`
    de services/produto_composicao), de qualquer centro (o que o produto guardou)."""
    linhas = await session.execute(
        select(ProdutoRegra.sku_base, ProdutoCadastro.nome)
        .join(ProdutoCadastro, ProdutoCadastro.id == ProdutoRegra.produto_modelo_id)
        .join(ProdutoCadastroTipo, ProdutoCadastroTipo.id == ProdutoCadastro.tipo_id)
        .where(ProdutoRegra.sku_base.in_(bases), ProdutoCadastroTipo.chave == CHAVE_MODELO)
    )
    return {b: n for b, n in linhas.tuples().all() if n and n.strip()}


async def _condicoes_das_pecas(
    session: AsyncSession, bases: Sequence[str]
) -> dict[str, tuple[ProdutoCondicaoEspecial, ...]]:
    por_base: dict[str, list[ProdutoCondicaoEspecial]] = {}
    for c in (
        await session.execute(
            select(ProdutoCondicaoEspecial).where(ProdutoCondicaoEspecial.sku_base.in_(bases))
        )
    ).scalars():
        por_base.setdefault(c.sku_base, []).append(c)
    return {b: tuple(cs) for b, cs in por_base.items()}


async def _cadastros_do_centro(
    session: AsyncSession, raiz_id: UUID, chaves: Sequence[str]
) -> dict[str, list[str]]:
    """{chave do tipo: nomes} dos cadastros do centro de custo que aponta para a raiz."""
    linhas = await session.execute(
        select(ProdutoCadastroTipo.chave, ProdutoCadastro.nome)
        .join(ProdutoCadastroTipo, ProdutoCadastroTipo.id == ProdutoCadastro.tipo_id)
        .join(CentroCusto, CentroCusto.id == ProdutoCadastro.centro_custo_id)
        .where(CentroCusto.segment_id == raiz_id, ProdutoCadastroTipo.chave.in_(chaves))
    )
    por_chave: dict[str, list[str]] = {}
    for chave, nome in linhas.tuples().all():
        por_chave.setdefault(chave, []).append(nome)
    return por_chave


async def _categorias_ativas(session: AsyncSession, raiz_id: UUID) -> list[str]:
    return list(
        (
            await session.execute(
                select(Segment.name).where(Segment.parent_id == raiz_id, Segment.active.is_(True))
            )
        ).scalars()
    )


async def carregar_cadastro(
    session: AsyncSession,
    pecas: Iterable[str],
    *,
    tags: Sequence[str],
    raiz_id: UUID | None,
    admin: bool,
    hoje: date | None = None,
) -> LeitorCadastro:
    """`pecas` = as peças da grade (`pecas_da_grade`); `tags` = as do leitor da Condição (não
    consulta de novo); `raiz_id` = a raiz do departamento (None = sem departamento: as listas
    gerais saem vazias); `admin` = a checagem da M-10."""
    tags = tuple(tags)
    hoje = hoje or hoje_sp()
    bases = sorted({b for p in pecas if (b := base_valida(p, tags)) is not None})
    modelos: dict[str, str] = {}
    condicoes: dict[str, tuple[ProdutoCondicaoEspecial, ...]] = {}
    cadastros: dict[str, list[str]] = {}
    categorias: list[str] = []
    if bases:
        modelos = await _ler(
            session, "modelos_das_pecas", lambda: _modelos_das_pecas(session, bases), {}
        )
        if admin:
            condicoes = await _ler(
                session, "condicoes_das_pecas", lambda: _condicoes_das_pecas(session, bases), {}
            )
    if raiz_id is not None:
        chaves = (CHAVE_MODELO, CHAVE_COMPOSICAO) if admin else (CHAVE_MODELO,)
        cadastros = await _ler(
            session,
            "cadastros_do_centro",
            lambda: _cadastros_do_centro(session, raiz_id, chaves),
            {},
        )
        categorias = await _ler(
            session, "categorias_ativas", lambda: _categorias_ativas(session, raiz_id), []
        )
    return LeitorCadastro(
        tags=tags,
        hoje=hoje,
        admin=admin,
        modelo_por_base=modelos,
        condicoes_por_base=condicoes if admin else {},
        modelos_cadastrados=tuple(ordenar(cadastros.get(CHAVE_MODELO, ()))),
        kits_cadastrados=tuple(ordenar(cadastros.get(CHAVE_COMPOSICAO, ()))) if admin else (),
        categorias_venda_cadastradas=tuple(ordenar(categorias)),
    )
