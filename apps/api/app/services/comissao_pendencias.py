"""M-955 (15/12/2026, Prévia 168): a foto diária das Pendências de cada equipe.

Pendências = os cartões vermelhos da tela Vendas (Celular, Eletro e Mala) nas contas da equipe, a
mesma conta que a subaba Comissão faz no navegador para o mês atual: as contas de cada loja vêm da
/api/faturamento (`contas_preco`) e os cartões, da grade e da conferência das três categorias
(services/cartao_vermelho). O mês fechado não pode ser recontado depois, então o robô das 23:40
(worker.comissao_pendencias_diaria) guarda a contagem do dia em `comissao_pendencias`, e a Comissão
lê a última do mês. Só leitura, menos a própria tabela."""

from __future__ import annotations

import asyncio
from collections import Counter
from datetime import date

import structlog
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User, UserRole, UserStatus
from app.models.comissao import ComissaoPendencias
from app.models.equipe import Equipe
from app.services import comissao, financeiro_lancar
from app.services.cartao_vermelho import cartoes_por_conta

logger = structlog.get_logger(__name__)

CATEGORIAS = ("celular", "eletro", "mala")  # ORDEM_CATEGORIAS de apps/web/lib/categorias.ts
# O que a regra do cartão lê da grade (o resto da resposta é grande e não entra na conta).
CAMPOS_DA_GRADE = {
    "accounts": {
        "__all__": {
            "id",
            "integration_id",
            "canal",
            "conta_base_id",
            "exige_anuncio_salvado",
        }
    },
    "products": {"__all__": {"id", "condicao_codigos"}},
    "cells": {
        "__all__": {
            "pricing_account_id",
            "pricing_product_id",
            "price",
            "source",
            "cell_status",
            "catalogo",
            "salvado",
        }
    },
}


async def _cartoes(session: AsyncSession, admin: User) -> Counter[str]:
    from app.routers.pricing import get_grid
    from app.routers.pricing_conferencia import ver_conferencia

    por_conta: Counter[str] = Counter()
    for categoria in CATEGORIAS:
        grade = await get_grid(session=session, user=admin, department=categoria)
        conferencia = await ver_conferencia(
            session=session, user=admin, department=categoria, celulas=True
        )
        por_conta.update(
            await asyncio.to_thread(
                cartoes_por_conta,
                grade.model_dump(mode="json", include=CAMPOS_DA_GRADE),
                conferencia.model_dump(mode="json", exclude={"job"}),
            )
        )
    return por_conta


async def contar_por_equipe(session: AsyncSession, admin: User, mes: date) -> dict[int, int]:
    """{equipe: cartões vermelhos}. Equipe sem nenhuma conta na tela Vendas não entra ("—")."""
    from app.routers.faturamento import list_faturamento

    por_conta = await _cartoes(session, admin)
    inicio, fim = comissao.periodo(mes)
    aba = await list_faturamento(
        session=session, user=admin, start=inicio, end=fim, team=None, department=None
    )
    por_equipe: dict[int, int] = {}
    for loja in aba.itens:
        if loja.equipe is None:
            continue
        for conta in loja.contas_preco or ():
            if conta in por_conta:
                por_equipe[loja.equipe] = por_equipe.get(loja.equipe, 0) + por_conta[conta]
    return por_equipe


async def fotografar(session: AsyncSession) -> dict[str, int]:
    """Grava a contagem de hoje (Brasília); rodar de novo no mesmo dia troca a do dia."""
    admin = await session.scalar(
        select(User)
        .where(User.role == UserRole.ADMIN, User.status == UserStatus.ACTIVE)
        .order_by(User.created_at, User.id)
        .limit(1)
    )
    if admin is None:  # sem quem veja todas as contas não há contagem certa
        logger.warning("comissao_pendencias_sem_admin")
        return {"equipes": 0, "cartoes": 0}
    hoje = financeiro_lancar.hoje()
    contagem = await contar_por_equipe(session, admin, hoje.replace(day=1))
    cadastro = set(await session.scalars(select(Equipe.id)))
    linhas = [
        {"equipe_id": equipe, "dia": hoje, "total": n}
        for equipe, n in sorted(contagem.items())
        if equipe in cadastro
    ]
    if linhas:
        gravar = insert(ComissaoPendencias).values(linhas)
        await session.execute(
            gravar.on_conflict_do_update(
                index_elements=["equipe_id", "dia"],
                set_={"total": gravar.excluded.total, "contado_em": func.now()},
            )
        )
        await session.flush()
    return {"equipes": len(linhas), "cartoes": sum(x["total"] for x in linhas)}
