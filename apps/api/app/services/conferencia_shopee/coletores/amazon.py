"""Coletor da Amazon da Conferência (07/10/2026) — no servidor, sem AdsPower.

Interface: coletores/__init__.py.

VENDAS: os pedidos do Bling da loja (coletores/vendas_bling.py — pela data e pelo
valor do pedido, como na aba Faturamento; eletro pelo SKU). As lojas do Bling da
Amazon foram conferidas no dossiê de 07/10/2026: KFA 204438129, Kia 204713113,
Poofy 206099015 (Nexus 206064394, desativada).

ADS (M-436, 04/12/2026): a soma dos dias do histórico, que o robô do Mac lê no
console de anúncios todo dia (leituras.py). A rodada não abre a Amazon nem espera
a leitura. Semana com um dia sem leitura fica "—", e a coleta vira `parcial` com o
motivo no `erro`. Conta sem Ads na Amazon (VR) não é erro: `sem_ads: true`.

Afiliados e Saldo Ads: "não se aplica" (perfil da plataforma).

Sem loja do Bling ligada: ColetorError (a coleta vira `erro`, com a mensagem). O
mesmo quando nenhuma semana tem Vendas confiáveis (loja que o espelho do Bling não
conhece, espelho parado — vendas_bling) nem Ads.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.conferencia_shopee import leituras
from app.services.conferencia_shopee.coletores import (
    ColetaDados,
    ColetorError,
    ContaColeta,
    Semana,
    vendas_bling,
)

logger = structlog.get_logger()

SEM_LOJA = (
    "a conta não tem loja do Bling ligada — as Vendas da Amazon saem dos pedidos do Bling "
    "(ligar em Contas)"
)
SEM_LEITURA = "falta dia lido na semana"
METRICAS = ("gasto", "vendas", "impressoes", "cliques", "pedidos")


async def _ads(
    session: AsyncSession, conta: ContaColeta, semanas: Sequence[Semana]
) -> tuple[dict[Semana, dict[str, Any]], bool]:
    """({semana: as seções e os avisos do Ads}, a conta não tem Ads na Amazon?)."""
    lidas = await leituras.semanas_do_historico(session, "amazon", conta.conta_id, semanas)
    ultima = await leituras.ultima_diaria(session, conta.conta_id)
    sem_ads = await leituras.conta_sem_ads(session, conta.conta_id)
    for semana, secoes in lidas.items():
        ads = secoes.get("ads") or {}
        faltou = any(ads.get(m) is None for m in METRICAS)
        secoes["avisos"] = []
        if faltou and not sem_ads:
            # A leitura relê 14 dias: ela só explica as semanas mais novas.
            motivo = ultima.erro if ultima and semana.fim >= ultima.de else None
            secoes["avisos"].append(f"Ads: {motivo or SEM_LEITURA}"[:200])
    return lidas, sem_ads


async def collect(
    conta: ContaColeta, semanas: Sequence[Semana], *, session: AsyncSession
) -> ColetaDados:
    if not conta.bling_loja_id:
        raise ColetorError(SEM_LOJA)
    t0 = time.monotonic()
    avisos: list[str] = []
    vendas = await vendas_bling.vendas_por_semana(
        session,
        conta.bling_loja_id,
        semanas,
        marcar_eletro=conta.grupo == "celular",
        avisos_loja=avisos,
    )
    ads, sem_ads = await _ads(session, conta, semanas)
    saida: list[dict[str, Any]] = []
    for s in semanas:
        v = vendas[s]
        semana: dict[str, Any] = dict(s.chave())
        # Sem "vendas" = o zero não seria confiável (espelho do Bling parado):
        # a semana fica "—" e a coleta, `parcial`.
        if "vendas" in v:
            semana["vendas"] = v["vendas"]
            semana["vendas_itens"] = v["vendas_itens"]
        semana |= ads[s]
        semana["avisos"] = [*v["avisos"], *ads[s]["avisos"]]
        saida.append(semana)
    if not any("vendas" in s or "ads" in s for s in saida):
        motivos = avisos or [a for s in saida for a in s["avisos"]][:1]
        raise ColetorError("; ".join(motivos) or "Vendas não coletadas")
    sem_numero = [a for s in semanas for a in ads[s]["avisos"]]
    duracao = round(time.monotonic() - t0, 1)
    logger.info("conferencia_amazon_conta", conta=conta.nome, duracao_s=duracao)
    return {
        "versao": 1,
        "duracao_s": duracao,
        "chamadas": 0,
        "semanas": saida,
        "avisos": avisos,
        **({"sem_ads": True} if sem_ads else {}),
        **({"parcial": sem_numero[0]} if sem_numero else {}),
    }
