"""O Ads do Mercado Livre por dia, dividido entre os centros de custo (M-426, migration 0564).

Mora em marketing_gasto_dia, nunca em conferencia_dia (M-433). O total do dia é da coleta do
Marketing (ml_sync, de 30 em 30 min). Aqui ele se divide entre os centros da conta, em `por_centro`:

    {"<id da raiz do centro>": {"gasto_ads": 10.5, "vendas_ads": 99.9, "impressoes": 900,
                                "cliques": 9, "unidades": 1}, "0": {"cliques": 2}}

  • Só conta com mais de um centro e dia fechado, com número. O ML revê a venda do dia por duas
    semanas: se o total muda, a divisão deixa de fechar, não vale mais e é refeita.
  • Pelo produto de cada anúncio, com a busca da Conferência semanal (coletores/ml.py).
  • A soma é o total do dia: o que os anúncios não somam fica em "0" (só da conta).
  • Falhou: o dia fica sem divisão. O total não é tocado.
"""

from __future__ import annotations

import time
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import select
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import session_scope
from app.models import Integration, MarketingAccount, MarketingGastoDia
from app.services import faturamento_contas
from app.services.conferencia_shopee import classificacao, vendas
from app.services.conferencia_shopee.coletores import Semana
from app.services.conferencia_shopee.coletores import ml as coletor_ml
from app.services.conferencia_shopee.contas_tabela import ContaTabela, contas_com_tabela
from app.services.conferencia_shopee.historico import CENTRO_SO_CONTA
from app.services.marketing import ml_sync
from app.services.marketing.gasto_dia import ads_do_dia, completar_dias
from app.services.ml_ads import ML_ADS_MAX_DIAS, MLAdsClient, MLAdsSemPermissaoError, hoje_brt

logger = structlog.get_logger()

# Coluna de marketing_gasto_dia → o nome dela no anúncio (coletores/ml.py).
METRICAS = {
    "gasto_ads": "gasto",
    "vendas_ads": "vendas",
    "impressoes": "impressoes",
    "cliques": "cliques",
    "unidades": "pedidos",
}
_EM_REAIS = ("gasto_ads", "vendas_ads")
# Os dias fechados que a coleta de 30 em 30 min relê.
DIAS_DA_RODADA = 6


@dataclass(frozen=True)
class Dia:
    total: dict[str, Any]  # só as métricas lidas
    por_centro: dict[str, dict[str, Any]] | None

    def partes(self, metrica: str) -> dict[str, Decimal] | None:
        """O total em cada centro. None: dia sem divisão, ou o total mudou depois dela."""
        if not self.por_centro:
            return None
        partes = {c: Decimal(str(n.get(metrica, 0))) for c, n in self.por_centro.items()}
        return partes if sum(partes.values()) == self.total.get(metrica) else None

    @property
    def falta_dividir(self) -> bool:
        return (
            self.total.keys() == METRICAS.keys()
            and any(self.total.values())
            and any(self.partes(m) is None for m in METRICAS)
        )


async def contas_de_ads(
    session: AsyncSession, contas: Iterable[ContaTabela]
) -> dict[UUID, ContaTabela]:
    """{conta de Ads do Marketing: a conta da Conferência dela}."""
    das_lojas = await faturamento_contas.contas_ads_das_lojas(
        session, await faturamento_contas.integracoes_das_lojas(session)
    )
    return {ads: conta for conta in contas for ads in das_lojas.get(conta.store_info_id, [])}


async def ler(
    session: AsyncSession, contas: Collection[UUID], de: date, ate: date
) -> dict[tuple[UUID, date], Dia]:
    """Os dias gravados destas contas de Ads. Banco sem a 0564: nenhum."""
    g = MarketingGastoDia
    try:
        async with session.begin_nested():
            linhas = (
                await session.execute(
                    select(
                        g.marketing_account_id,
                        g.dia,
                        g.por_centro,
                        *(getattr(g, metrica) for metrica in METRICAS),
                    ).where(g.marketing_account_id.in_(contas), g.dia.between(de, ate))
                )
            ).all()
    except ProgrammingError as e:
        logger.warning("ads_ml_dia_sem_colunas", erro=str(e)[:300])
        return {}
    return {
        (linha.marketing_account_id, linha.dia): Dia(
            {m: v for m in METRICAS if (v := getattr(linha, m)) is not None}, linha.por_centro
        )
        for linha in linhas
    }


def dividir(
    conta: ContaTabela, anuncios: Sequence[Mapping[str, Any]], total: Mapping[str, Any]
) -> dict[str, dict[str, float | int]]:
    """O `por_centro` de um dia, pelos anúncios dele. PURA."""
    centros = {str(c.id): dict.fromkeys(METRICAS, Decimal(0)) for c in conta.centros}
    for anuncio in anuncios:
        sku = anuncio.get("sku")
        # Sem SKU: pelo título, como na semana.
        eletro = (
            anuncio["eletro"]
            if sku
            else classificacao.classificar(anuncio["item_id"], anuncio["nome"], {}, {})[0]
        )
        centro = centros[str(vendas._centro_do_item(conta, sku, eletro))]
        for metrica, campo in METRICAS.items():
            centro[metrica] += Decimal(str(round(anuncio[campo], 2)))
    so_da_conta: dict[str, Decimal] = {}
    for metrica in METRICAS:
        sobra = total[metrica] - sum(c[metrica] for c in centros.values())
        if not sobra:
            continue
        # Cada anúncio vem arredondado ao centavo: até meio centavo por anúncio é arredondamento.
        if metrica in _EM_REAIS and abs(sobra) <= Decimal("0.005") * (len(anuncios) + 1):
            max(centros.values(), key=lambda c: c[metrica])[metrica] += sobra
        elif sobra > 0:
            so_da_conta[metrica] = sobra
        else:
            # Os anúncios somam mais que o dia: nenhuma parte é certa.
            for centro in centros.values():
                centro[metrica] = Decimal(0)
            so_da_conta[metrica] = total[metrica]
    return {
        centro: {m: float(v) if m in _EM_REAIS else int(v) for m, v in numeros.items()}
        for centro, numeros in {**centros, CENTRO_SO_CONTA: so_da_conta}.items()
        if numeros
    }


async def _dividir_dias(
    session: AsyncSession,
    client: MLAdsClient,
    conta: ContaTabela,
    dias: Mapping[date, Dia],
    prazo: float,
) -> dict[date, dict[str, Any]]:
    """As colunas da divisão de cada dia, para gravar; o que falhou volta a nulo."""
    semanas = {d: Semana(d, d) for d in sorted(dias)}
    saida: dict[Semana, dict[str, Any]] = {s: {"avisos": []} for s in semanas.values()}
    avisos: list[str] = []
    # Da conta, a busca só usa o nome e a integração.
    anuncios = await coletor_ml._ads_por_item(
        client, session, conta, list(saida), saida, avisos, prazo
    )
    avisos += [f"{s.inicio:%d/%m}: {a}" for s, dela in saida.items() for a in dela["avisos"]]
    if avisos:
        logger.warning("ads_ml_divisao_avisos", conta=conta.nome, avisos=avisos[:20])
    agora = datetime.now(UTC)
    return {
        dia: {"por_centro": dividir(conta, anuncios[s], dias[dia].total), "separado_em": agora}
        if s in anuncios
        else {"por_centro": None, "separado_em": None}
        for dia, s in semanas.items()
    }


async def _atualizar_conta(
    session: AsyncSession,
    ads_id: UUID,
    conta: ContaTabela,
    de: date,
    hoje: date,
    *,
    reler: bool,
    gravar: bool,
) -> dict[str, Any]:
    ate = hoje - timedelta(days=1)
    integ = (
        await session.execute(
            select(Integration)
            .join(MarketingAccount, MarketingAccount.integration_id == Integration.id)
            .where(MarketingAccount.id == ads_id, Integration.archived_at.is_(None))
        )
    ).scalar_one_or_none()
    if integ is None:
        return {"erro": "conta de Ads sem integração no ar"}
    dias = {dia: gravado for (_, dia), gravado in (await ler(session, [ads_id], de, ate)).items()}
    await session.commit()  # nenhuma transação aberta durante as chamadas ao ML
    # Na simulação o cliente não renova o token.
    client = ml_sync._client(session, integ, simular=not gravar)
    chamadas = [0]
    coletor_ml._contar_chamadas(client, chamadas)

    mudar: dict[date, dict[str, Any]] = {}
    if reler:
        lidos = await client.fetch_daily_metrics(date_from=de, date_to=ate, hoje=hoje)
        for dia in dias.keys() & lidos.keys():
            mudar[dia] = ads_do_dia(lidos[dia])
            dias[dia] = replace(dias[dia], total=dias[dia].total | mudar[dia])
    faltam = {dia: d for dia, d in dias.items() if len(conta.centros) > 1 and d.falta_dividir}
    if faltam:
        prazo = float("inf") if reler else time.monotonic() + coletor_ml.PRAZO_ITENS_S
        da_conta = replace(conta, integration_id=integ.id)
        divididos = await _dividir_dias(session, client, da_conta, faltam, prazo)
        for dia, colunas in divididos.items():
            mudar[dia] = mudar.get(dia, {}) | colunas
    if gravar and mudar:
        await completar_dias(session, ads_id, mudar)
    por_centro = [p for m in mudar.values() if (p := m.get("por_centro"))]
    return {
        "dias": len(dias),
        "faltavam": len(faltam),
        "divididos": len(por_centro),
        "chamadas": chamadas[0],
        # O gasto que os anúncios não explicam: no Resumo, o dia fica sem Celular e Eletro.
        "so_da_conta": sum(p.get(CENTRO_SO_CONTA, {}).get("gasto_ads", 0) for p in por_centro),
        "gasto_dividido": sum(n.get("gasto_ads", 0) for p in por_centro for n in p.values()),
    }


async def atualizar(
    dias: int = DIAS_DA_RODADA,
    *,
    reler: bool = False,
    gravar: bool = True,
    agora: datetime | None = None,
) -> list[dict[str, Any]]:
    """Divide o que falta nos últimos `dias` fechados (o que já está dividido não chama o ML).

    `reler` é a carga do que passou (scripts/ads_ml_dia_carga.py): relê antes, em todas as contas, a
    venda, as impressões, os cliques e as unidades. O `gasto_ads` nunca muda."""
    hoje = hoje_brt(agora)
    de = hoje - timedelta(days=min(dias, ML_ADS_MAX_DIAS - 1))
    async with session_scope() as s:
        contas = [c for c in await contas_com_tabela(s, "ml") if c.marcada]
        das_contas = await contas_de_ads(s, [c for c in contas if reler or len(c.centros) > 1])
    saida = []
    for ads_id, conta in das_contas.items():
        try:
            async with session_scope() as s:
                r = await _atualizar_conta(s, ads_id, conta, de, hoje, reler=reler, gravar=gravar)
        except MLAdsSemPermissaoError:
            r = {"sem_ads": True}
        except Exception as e:  # noqa: BLE001 — uma conta não para as outras
            logger.warning("ads_ml_divisao_falhou", conta=conta.nome, erro=coletor_ml._motivo(e))
            r = {"erro": coletor_ml._motivo(e)}
        saida.append({"conta": conta.nome, **r})
    return saida
