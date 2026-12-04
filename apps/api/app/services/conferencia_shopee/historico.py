"""O histórico por dia da Conferência (M-433, 04/12/2026, migration 0561).

Uma linha por plataforma × conta × dia × centro de custo × canal, na tabela
`conferencia_dia`. Gravam aqui o robô da Shopee, o coletor do TikTok, o Ads da
Amazon e os afiliados do Mercado Livre; lê o Resumo. O Ads do Mercado Livre NÃO
vem para cá (marketing_metrics e marketing_gasto_dia): nunca em dois lugares.

Gravar:

    await historico.gravar(session, [
        historico.Linha(
            plataforma="tiktok", conta_id=conta.id, dia=date(2026, 12, 2),
            centro=raiz.id, canal=historico.AFILIADOS,
            vendas=19427.96, investimento=888.53,
            lido_em=agora, fonte="tiktok_afiliados",
        ),
    ])

Ler (de e até inclusive):

    linhas = await historico.ler(session, "tiktok", [conta.id], de, ate)

None = não lido (a tela mostra "—"); 0 = lido e zero. Dia que nunca foi lido
fica sem linha.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ConferenciaDia
from app.services.conferencia_shopee import centros

# Centros que não são o id de um centro de custo.
CENTRO_SO_CONTA = "0"  # número que só existe para a conta inteira
CENTRO_FORA = "-1"  # venda fora dos centros ("outros" do TikTok): nunca no Geral

AFILIADOS = "afiliados"
ADS = "ads"
PERIODO = "periodo"  # Vendas no período da Shopee

METRICAS = ("vendas", "impressoes", "cliques", "pedidos", "unidades", "investimento")
_EM_REAIS = ("vendas", "investimento")
_CHAVE = ("plataforma", "conta_id", "dia", "centro", "canal")
# Linhas por INSERT (o Postgres aceita até 32.767 valores num comando).
_LOTE = 1000


@dataclass(frozen=True, slots=True, kw_only=True)
class Linha:
    plataforma: str
    conta_id: UUID  # conferencia_shopee_conta.id
    dia: date
    # O id da raiz do centro de custo (segments.id), CENTRO_SO_CONTA ou
    # CENTRO_FORA. Conta de um centro só grava tudo nele. `ler` devolve em texto.
    centro: str | UUID
    canal: str  # AFILIADOS, ADS ou PERIODO
    lido_em: datetime
    fonte: str  # quem leu ("shopee_robo", "amazon_ads_api"…)
    vendas: Decimal | float | None = None  # R$
    impressoes: int | None = None
    cliques: int | None = None
    pedidos: int | None = None
    unidades: int | None = None
    investimento: Decimal | float | None = None  # R$


def _numero(metrica: str, valor: Decimal | float | None) -> Decimal | int | None:
    """R$ com 2 casas, contagem inteira; None (e NaN) = não lido, nunca 0."""
    if valor is None:
        return None
    d = Decimal(str(valor))
    if not d.is_finite():
        return None
    if metrica in _EM_REAIS:
        return d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return int(d.quantize(Decimal(1), rounding=ROUND_HALF_UP))


async def gravar(
    session: AsyncSession, linhas: Iterable[Linha], *, so_lidas: bool = False
) -> int:
    """Grava as linhas em lote e devolve quantas. Não faz commit.

    Linha que já existe (mesma plataforma, conta, dia, centro e canal) é
    substituída, nunca duplicada: as 6 métricas passam a ser as que vieram, e a
    que veio None fica None.

    `so_lidas=True`: regrava SÓ as métricas que vieram com número; a que veio
    None fica como estava (releitura só do gasto não apaga as vendas). Linha sem
    número nenhum não grava nada.

    Linha que não veio não é mexida: quem relê o dia manda 0 para o centro que
    ficou sem movimento.

    ValueError, sem gravar nada: a mesma chave duas vezes, ou centro que não é
    CENTRO_SO_CONTA, CENTRO_FORA nem um centro aceito (centros.raizes_aceitas)."""
    aceitos = {CENTRO_SO_CONTA, CENTRO_FORA, *await centros.raizes_aceitas(session)}
    valores: dict[tuple, dict] = {}
    for linha in linhas:
        numeros = {m: _numero(m, getattr(linha, m)) for m in METRICAS}
        if so_lidas and all(n is None for n in numeros.values()):
            continue
        centro = str(linha.centro)
        if centro not in aceitos:
            raise ValueError(f"centro de custo não aceito na Conferência: {centro}")
        chave = (linha.plataforma, linha.conta_id, linha.dia, centro, linha.canal)
        if chave in valores:
            raise ValueError(f"linha repetida no histórico da Conferência: {chave}")
        valores[chave] = {
            **dict(zip(_CHAVE, chave, strict=True)),
            **numeros,
            "lido_em": linha.lido_em,
            "fonte": linha.fonte,
        }
    # Na ordem da chave: dois gravando ao mesmo tempo não se travam.
    prontas = [valores[c] for c in sorted(valores)]
    for i in range(0, len(prontas), _LOTE):
        stmt = pg_insert(ConferenciaDia).values(prontas[i : i + _LOTE])
        novos = {
            m: func.coalesce(stmt.excluded[m], getattr(ConferenciaDia, m))
            if so_lidas
            else stmt.excluded[m]
            for m in METRICAS
        }
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=list(_CHAVE),
                set_={
                    **novos,
                    "lido_em": stmt.excluded.lido_em,
                    "fonte": stmt.excluded.fonte,
                },
            )
        )
    return len(prontas)


async def ler(
    session: AsyncSession, plataforma: str, contas: Collection[UUID], de: date, ate: date
) -> list[Linha]:
    """As linhas da plataforma nessas contas, de `de` até `ate` (inclusive), por
    dia. R$ em Decimal. Quem soma é quem chama: CENTRO_FORA nunca entra no
    Geral."""
    colunas = [getattr(ConferenciaDia, c) for c in (*_CHAVE, *METRICAS, "lido_em", "fonte")]
    resultado = await session.execute(
        select(*colunas)
        .where(
            ConferenciaDia.plataforma == plataforma,
            ConferenciaDia.conta_id.in_(contas),
            ConferenciaDia.dia.between(de, ate),
        )
        .order_by(
            ConferenciaDia.dia,
            ConferenciaDia.conta_id,
            ConferenciaDia.centro,
            ConferenciaDia.canal,
        )
    )
    return [Linha(**linha) for linha in resultado.mappings()]
