"""Coletor do TikTok da Conferência (M-435, 04/12/2026) — no servidor, sem AdsPower.

Interface: coletores/__init__.py.

AFILIADOS e ADS: a soma dos dias do histórico, que o robô do Mac lê no painel da loja
(leituras.py). A rodada nasce junto com a leitura e espera por ela: a loja volta para a fila de 10
em 10 min. Faltando 30 min para o corte, usa o que o histórico tem. Semana com um dia sem leitura
fica "—", com o motivo nos avisos. Conta sem Ads no TikTok (Jlas, Poofy) não é erro: `sem_ads`.

VENDAS: os pedidos do Bling da loja (coletores/vendas_bling.py), como nas outras.

Conta sem número nenhum do TikTok (deslogada no perfil): ColetorError com o motivo da leitura.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ConferenciaShopeeColeta, ConferenciaShopeeExecucao
from app.services.conferencia_shopee import fila, leituras
from app.services.conferencia_shopee.coletores import (
    ColetaDados,
    ColetorError,
    ContaColeta,
    Semana,
    vendas_bling,
)

logger = structlog.get_logger()

# A volta para a fila é de 10 em 10 min: com 30, a loja ainda fecha antes do corte.
FOLGA_DO_CORTE = timedelta(minutes=30)
ESPERANDO = "esperando a leitura do TikTok pelo robô do Mac"
SEM_LEITURA = "falta dia lido na semana"
# Os afiliados de ontem só saem no painel amanhã: é o caso do Atualizar no meio da semana.
SEM_ONTEM = "o TikTok ainda não fechou o último dia"
SEM_LOJA = "Vendas: a conta não tem loja do Bling ligada (ligar em Contas)"
# Seção → o nome dela nos avisos e o do investimento.
SECOES = {"afiliados": ("Afiliados", "comissao"), "ads": ("Ads", "gasto")}
METRICAS = ("vendas", "impressoes", "cliques", "pedidos")


def _agora() -> datetime:
    return datetime.now(UTC)


async def _esperar_leitura(session: AsyncSession, conta: ContaColeta) -> None:
    execucao = await session.get_one(ConferenciaShopeeExecucao, conta.execucao_id)
    if _agora() >= execucao.corte - FOLGA_DO_CORTE:
        return
    c = ConferenciaShopeeColeta
    na_fila = exists().where(
        c.conta_id == conta.conta_id, c.leitura == "diaria", c.status.in_(fila.NA_FILA)
    )
    if (await session.execute(select(na_fila))).scalar_one():
        raise ColetorError(ESPERANDO, status="aguardando_afiliados")


async def collect(
    conta: ContaColeta, semanas: Sequence[Semana], *, session: AsyncSession
) -> ColetaDados:
    t0 = time.monotonic()
    await _esperar_leitura(session, conta)
    lidas = await leituras.semanas_do_historico(session, "tiktok", conta.conta_id, semanas)
    ultima = await leituras.ultima_diaria(session, conta.conta_id)
    if not any(lidas.values()):
        raise ColetorError((ultima.erro if ultima else None) or "nenhum dia lido no TikTok")
    sem_ads = await leituras.conta_sem_ads(session, conta.conta_id)

    avisos: list[str] = []
    vendas: dict[Semana, dict[str, Any]] = {}
    if conta.bling_loja_id:
        vendas = await vendas_bling.vendas_por_semana(
            session,
            conta.bling_loja_id,
            semanas,
            marcar_eletro=conta.grupo == "celular",
            avisos_loja=avisos,
        )
    else:
        avisos.append(SEM_LOJA)

    saida: list[dict[str, Any]] = []
    for s in semanas:
        semana = {**s.chave(), **lidas[s], **vendas.get(s, {})}
        semana["avisos"] = list(semana.get("avisos") or ())
        for secao, (nome, investimento) in SECOES.items():
            numeros = semana.get(secao) or {}
            faltou = any(numeros.get(m) is None for m in (*METRICAS, investimento))
            if faltou and not (secao == "ads" and sem_ads):
                # A leitura relê 31 dias: ela só explica as semanas mais novas.
                motivo = ultima.erro if ultima and s.fim >= ultima.de else None
                if not motivo and secao == "afiliados" and ultima and s.fim >= ultima.ate:
                    motivo = SEM_ONTEM
                semana["avisos"].append(f"{nome}: {motivo or SEM_LEITURA}"[:200])
        saida.append(semana)
    duracao = round(time.monotonic() - t0, 1)
    logger.info("conferencia_tiktok_conta", conta=conta.nome, duracao_s=duracao)
    return {
        "versao": 1,
        "duracao_s": duracao,
        "chamadas": 0,
        "semanas": saida,
        "avisos": avisos,
        **({"sem_ads": True} if sem_ads else {}),
    }
