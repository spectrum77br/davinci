"""O botão Atualizar da Conferência (M-424): uma plataforma ou Geral (todas).

Põe na fila a mesma rodada do "Gerar agora" (fila.criar_execucao: mesmas
contas, trava e prazos), só que o Tipo sai sozinho (`tipo_do_clique`). No Geral
cada plataforma tem o seu commit: a que já está coletando, ou a que deu erro,
não segura as outras.

O TikTok responde `sem_leitura`, sem criar rodada, enquanto a leitura dele não
tem hora em CONFERENCIA_LEITURAS.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ConferenciaShopeeExecucao
from app.services.conferencia_shopee import fila, periodos, plataformas, servidor

logger = structlog.get_logger()

GERAL = "geral"
# As plataformas do menu, de A a Z, com o artigo das mensagens.
NOMES = {
    "amazon": ("a", "Amazon"),
    "ml": ("o", "Mercado Livre"),
    "shopee": ("a", "Shopee"),
    "tiktok": ("o", "TikTok"),
}


def _linha(
    plataforma: str, situacao: str, mensagem: str, execucao_id: UUID | None = None
) -> dict[str, Any]:
    return {
        "plataforma": plataforma,
        "situacao": situacao,
        "execucao_id": execucao_id,
        "mensagem": mensagem,
    }


async def tipo_do_clique(session: AsyncSession, plataforma: str, agora: datetime) -> str:
    """`semanal` enquanto a última semana fechada (domingo a sábado) não tem
    rodada pronta da plataforma; depois `parcial` (domingo até ontem), que num
    domingo não tem dia nenhum e também é `semanal`."""
    ex = ConferenciaShopeeExecucao
    pronta = (
        await session.execute(
            select(ex.id)
            .where(
                ex.plataforma == plataforma,
                ex.tipo == "semanal",
                ex.status == "pronto",
                # O sábado da semana fechada: o mesmo que a rodada nova guardaria.
                ex.afiliados_ate == periodos.planejar("semanal", agora)["afiliados_ate"],
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    if pronta is None:
        return "semanal"
    return periodos.tipo_efetivo("parcial", periodos.no_fuso(agora).date())


async def _coletando(session: AsyncSession, plataforma: str) -> UUID | None:
    ex = ConferenciaShopeeExecucao
    return (
        await session.execute(
            select(ex.id).where(ex.plataforma == plataforma, ex.status == "coletando").limit(1)
        )
    ).scalar_one_or_none()


async def _atualizar_uma(
    session: AsyncSession, plataforma: str, criado_por: str | None, agora: datetime
) -> dict[str, Any]:
    artigo, nome = NOMES[plataforma]
    try:
        tipo = await tipo_do_clique(session, plataforma, agora)
        ex = await fila.criar_execucao(
            session, tipo, "manual", criado_por, agora, plataforma=plataforma
        )
        await session.commit()
    except fila.FilaError as e:
        andando = await _coletando(session, plataforma)
        await session.rollback()  # solta a trava da criação
        if e.code == "conferencia_em_andamento":
            return _linha(
                plataforma,
                "ja_atualizando",
                f"{artigo.upper()} {nome} já está atualizando.",
                andando,
            )
        if e.code == "conferencia_sem_leitura":
            return _linha(
                plataforma, "sem_leitura", f"{artigo.upper()} {nome} ainda não tem leitura."
            )
        # conferencia_sem_contas: a outra recusa possível aqui.
        return _linha(
            plataforma, "erro", f"{artigo.upper()} {nome} não tem conta ativa na Conferência."
        )
    except Exception:  # as outras plataformas do Geral seguem
        await session.rollback()
        logger.exception("conferencia_atualizar_falhou", plataforma=plataforma)
        return _linha(plataforma, "erro", f"Não deu para atualizar {artigo} {nome}. Tente de novo.")
    if plataformas.do_servidor(plataforma):
        await servidor.enfileirar(ex.id, agora)
    return _linha(plataforma, "iniciada", f"Atualização d{artigo} {nome} iniciada.", ex.id)


async def atualizar(
    session: AsyncSession, plataforma: str, criado_por: str | None, agora: datetime
) -> list[dict[str, Any]]:
    """Uma linha por plataforma pedida (`geral` = todas, de A a Z)."""
    pedidas = tuple(NOMES) if plataforma == GERAL else (plataforma,)
    return [await _atualizar_uma(session, p, criado_por, agora) for p in pedidas]


async def situacao(session: AsyncSession) -> list[dict[str, Any]]:
    """Das plataformas do menu: se está coletando agora e o fim da última
    rodada pronta, de qualquer Tipo (None = nunca). A leitura só dos dias não é
    rodada."""
    ex = ConferenciaShopeeExecucao
    linhas = await session.execute(
        select(
            ex.plataforma,
            func.bool_or(ex.status == "coletando"),
            func.max(ex.finalizado_em).filter(ex.status == "pronto"),
        )
        .where(~fila.SO_DIAS)
        .group_by(ex.plataforma)
    )
    por_plataforma = {p: (andando, fim) for p, andando, fim in linhas}
    saida = []
    for p in NOMES:
        andando, fim = por_plataforma.get(p, (False, None))
        saida.append({"plataforma": p, "em_andamento": andando, "atualizado_em": fim})
    return saida
