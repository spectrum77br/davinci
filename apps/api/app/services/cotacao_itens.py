"""M-988 (Prévia 157, Parte B; 16/12/2026): a Cotação de Compras em lista.

Uma tabela só (`cotacao_itens`, migration 0681) para Celular, Eletro e Mala: cada linha é um
produto de um fornecedor (Cadastros › Financeiro › Fornecedor). O preço base (`valor_brl`) é o
digitado; o `fator` só muda no "Usar fator", que refaz a conta pelo Simulador da Parte A
(services/compras_simulador) com o que o produto mudou só para ele (`simulador_proprio`).

Excluir tira da lista (`excluido_em`); nada é apagado de vez. A matriz antiga (cotacao_produtos,
cotacao_fabricantes, cotacao_valores) e a Cotação antiga do Celular ficam guardadas, sem uso na
tela.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CotacaoItem, User
from app.models.financeiro_contas import FinanceiroAgente
from app.services import compras_simulador, cotacao_fotos

# A coluna do fator é Numeric(10,4).
FATOR_MAX = 1_000_000


def recusa(code: str, message: str, status: int = 422) -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message})


async def contagem_de_arquivos(session: AsyncSession, ids: list[UUID]) -> dict[UUID, int]:
    """Quantos arquivos (fotos e PDFs) cada linha tem: o número da coluna Fotos (Parte C)."""
    return await cotacao_fotos.contagem(session, ids)


def _out(
    row: CotacaoItem,
    fornecedor_nome: str | None,
    criado_por_nome: str | None,
    arquivos: int,
) -> dict[str, Any]:
    return {
        "id": row.id,
        "categoria": row.categoria,
        "produto": row.produto,
        "descricao": row.descricao,
        "moq": row.moq,
        "valor_usd": row.valor_usd,
        "valor_brl": row.valor_brl,
        "fator": row.fator,
        "fornecedor_id": row.fornecedor_id,
        "fornecedor_nome": fornecedor_nome if row.fornecedor_id is not None else None,
        "simulador_proprio": row.simulador_proprio or {},
        "arquivos": arquivos,
        "criado_por_nome": criado_por_nome,
        "criado_em": row.created_at,
        "atualizado_em": row.updated_at,
    }


def _consulta():
    return (
        select(CotacaoItem, FinanceiroAgente.nome, User.name)
        .outerjoin(FinanceiroAgente, FinanceiroAgente.id == CotacaoItem.fornecedor_id)
        .outerjoin(User, User.id == CotacaoItem.criado_por)
        .where(CotacaoItem.excluido_em.is_(None))
    )


async def listar(session: AsyncSession, categoria: str) -> list[dict[str, Any]]:
    """As linhas do departamento, na ordem da lista (as copiadas da matriz primeiro, na ordem
    dela; as novas no fim), com o nome do fornecedor e a quantidade de arquivos."""
    linhas = (
        await session.execute(
            _consulta()
            .where(CotacaoItem.categoria == categoria)
            .order_by(CotacaoItem.ordem, CotacaoItem.created_at, CotacaoItem.id)
        )
    ).all()
    arquivos = await contagem_de_arquivos(session, [r.id for r, _, _ in linhas])
    return [_out(r, forn, quem, arquivos.get(r.id, 0)) for r, forn, quem in linhas]


async def uma(session: AsyncSession, item_id: UUID) -> dict[str, Any]:
    linha = (await session.execute(_consulta().where(CotacaoItem.id == item_id))).one_or_none()
    if linha is None:
        raise nao_achada()
    r, forn, quem = linha
    arquivos = await contagem_de_arquivos(session, [r.id])
    return _out(r, forn, quem, arquivos.get(r.id, 0))


def nao_achada() -> HTTPException:
    return recusa("cotacao_item_nao_encontrado", "Produto da cotação não encontrado.", 404)


async def da_lista(session: AsyncSession, item_id: UUID) -> CotacaoItem:
    """A linha que está na lista (a excluída responde 404)."""
    row = await session.get(CotacaoItem, item_id)
    if row is None or row.excluido_em is not None:
        raise nao_achada()
    return row


async def conferir_fornecedor(session: AsyncSession, fornecedor_id: UUID | None) -> None:
    """O fornecedor tem de ser um cadastro de Cadastros › Financeiro › Parceiro (M-1099: qualquer
    parceiro, sem papel; basta existir)."""
    if fornecedor_id is None:
        return
    existe = (
        await session.execute(
            select(FinanceiroAgente.id).where(FinanceiroAgente.id == fornecedor_id)
        )
    ).scalar_one_or_none()
    if existe is None:
        raise recusa("fornecedor_invalido", "Escolha um parceiro do cadastro.")


async def proxima_ordem(session: AsyncSession, categoria: str) -> int:
    return int(
        (
            await session.execute(
                select(func.coalesce(func.max(CotacaoItem.ordem), -1) + 1).where(
                    CotacaoItem.categoria == categoria
                )
            )
        ).scalar_one()
    )


def excluir(row: CotacaoItem, user: User) -> None:
    row.excluido_em = datetime.now(UTC)
    row.excluido_por = user.id


def fator_gravado(fator: float) -> Decimal:
    return Decimal(str(fator)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


@dataclass
class FatorUsado:
    """O que o "Usar fator" usou: a conta (a resposta) e os números do PDF (Parte C)."""

    conta: dict[str, Any]
    valores: dict[str, Decimal]
    cambio: Decimal
    cambio_do_produto: bool
    data_cambio: date | None
    valor_usd: Decimal
    quantidade: int


async def usar_fator(
    session: AsyncSession,
    row: CotacaoItem,
    *,
    quantidade: int,
    valor_usd: Decimal | None,
    proprio: dict[str, Any] | None,
) -> FatorUsado:
    """Refaz a conta pelo Simulador (com o que o produto mudou por cima) e grava na linha: o
    fator, o `simulador_proprio` (só o que difere do Simulador), o MOQ (a quantidade da conta) e
    o Valor USD usado. O preço base (`valor_brl`) não muda. Sem commit.
    Erros: ValorInvalidoError / SemCambioError (de compras_simulador) e 422 sem_valor_usd."""
    usd = valor_usd if valor_usd is not None else row.valor_usd
    if usd is None or Decimal(usd) <= 0:
        raise recusa("sem_valor_usd", "Digite o Valor USD do produto para simular.")
    usd = Decimal(usd)
    limpo = compras_simulador.proprio_limpo(proprio)
    sim = await compras_simulador.ler(session)
    valores, cambio, do_produto = compras_simulador.valores_que_valem(sim, limpo)
    conta = compras_simulador.calculo(sim, usd, Decimal(quantidade), limpo)
    if not math.isfinite(conta["fator"]) or not 0 <= conta["fator"] < FATOR_MAX:
        raise recusa(
            "fator_fora",
            "A conta deu um fator fora do normal: confira o Valor USD e a quantidade.",
        )
    row.fator = fator_gravado(conta["fator"])
    row.simulador_proprio = compras_simulador.so_o_que_difere(sim, limpo)
    row.moq = quantidade
    row.valor_usd = usd
    return FatorUsado(
        conta=conta,
        valores=valores,
        cambio=cambio,
        cambio_do_produto=do_produto,
        data_cambio=sim.data_cambio,
        valor_usd=usd,
        quantidade=quantidade,
    )


async def nome_do_fornecedor(session: AsyncSession, row: CotacaoItem) -> str | None:
    if row.fornecedor_id is None:
        return None
    return (
        await session.execute(
            select(FinanceiroAgente.nome).where(FinanceiroAgente.id == row.fornecedor_id)
        )
    ).scalar_one_or_none()
