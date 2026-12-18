"""M-1095 (18/12/2026): o Atualizar da Pedidos consulta as plataformas, por pedido e em lote.

Aprovado pelo dono em 18/12/2026 (fotos da Logística): "Os demais botões estão aprovados para barra
e painel". Até aqui a Pedidos só lia o banco: o status na plataforma vinha do robô da Logística
(worker.logistica_recarregar, a cada 5 minutos) e dos botões "Atualizar status" da tela Logística.

Daqui saem as peças que as rotas novas (routers/pedido_logistica.py) e o serviço novo da fila
marketplace (worker.pedidos_atualizar_status) usam:

  `chave_da_plataforma`  a plataforma do caso pelas listas da Logística (logistica_rules, as
                         mesmas de logistica_ingest._ids_pendentes): ml, shopee, tiktok, amazon,
                         temu; fora delas, None.
  `CONSULTA`             para o Atualizar de UM pedido: o módulo, o erro de negócio e o código 502
                         de cada plataforma, como as rotas atualizar-* da Logística.
  `atualizar_lote`       o lote da barra: só `enrich_recent(ids=…, only_empty=False)` de ML, Shopee,
                         TikTok e Amazon e, depois, `sync_status_bling_row` caso a caso. Não usa o
                         `_enriquecer_e_aplicar` do robô: sem a passada Amazon × Bling, sem a Temu
                         e sem as ações da aba Status (chamado, Threema, mensagem, troca de
                         situação). A Temu só é contada.

As consultas às plataformas e ao Bling são só leitura lá fora; aqui gravam o que a Logística grava
(o status lido e a situação espelhada), como os botões dela.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Logistica
from app.services import (
    logistica_amazon,
    logistica_bling,
    logistica_meli,
    logistica_rules,
    logistica_shopee,
    logistica_temu,
    logistica_tiktok,
)

logger = structlog.get_logger()

# A trava do lote no redis: uma consulta em lote por vez. Não é a do robô da Logística
# (worker._LOGISTICA_RECARREGAR_LOCK_KEY): o lote não espera o robô nem o robô espera o lote.
# A rota diz 409 com ela ocupada; o serviço a pega com a renovação do robô
# (worker._trava_com_heartbeat).
LOCK_KEY = "davinci:lock:pedidos_atualizar_status"
# O nome do serviço na fila marketplace (o GET do andamento só responde por ele).
JOB = "pedidos_atualizar_status"

# As listas da Logística, na ordem de logistica_ingest._ids_pendentes.
PLATAFORMAS: dict[str, set[str]] = {
    "ml": logistica_rules._ML_PLATAFORMAS,
    "shopee": logistica_rules._SHOPEE_PLATAFORMAS,
    "tiktok": logistica_rules._TIKTOK_PLATAFORMAS,
    "amazon": logistica_rules._AMAZON_PLATAFORMAS,
    "temu": logistica_rules._TEMU_PLATAFORMAS,
}
# O lote da barra: a Temu fica fora (só o Atualizar status do pedido a consulta).
DO_LOTE: tuple[str, ...] = ("ml", "shopee", "tiktok", "amazon")


def chave_da_plataforma(plataforma: str | None) -> str | None:
    """A chave da plataforma do caso (em minúsculas, sem os espaços das pontas), ou None."""
    p = (plataforma or "").strip().lower()
    return next((k for k, nomes in PLATAFORMAS.items() if p in nomes), None)


@dataclass(frozen=True)
class Consulta:
    modulo: Any
    erro: type[Exception]
    codigo_502: str
    extra: tuple[tuple[str, Any], ...] = ()


# O Atualizar de um pedido, como as rotas atualizar-* da Logística (routers/logistica.py): o
# enrich_row da plataforma (TikTok relendo a devolução), o erro de negócio (422 com o código dele)
# e o código do 502. O módulo fica guardado, não a função: o teste troca o enrich_row dele.
CONSULTA: dict[str, Consulta] = {
    "ml": Consulta(logistica_meli, logistica_meli.MeliEnrichError, "logistica_meli_erro"),
    "shopee": Consulta(
        logistica_shopee, logistica_shopee.ShopeeEnrichError, "logistica_shopee_erro"
    ),
    "tiktok": Consulta(
        logistica_tiktok,
        logistica_tiktok.TikTokEnrichError,
        "logistica_tiktok_erro",
        (("reler_devolucao", True),),
    ),
    "amazon": Consulta(
        logistica_amazon, logistica_amazon.AmazonEnrichError, "logistica_amazon_erro"
    ),
    "temu": Consulta(logistica_temu, logistica_temu.TemuEnrichError, "logistica_temu_erro"),
}


async def consultar_um(session: AsyncSession, caso: Logistica, chave: str) -> None:
    """O enrich_row da plataforma do caso. Levanta o erro de negócio dela ou o que vier."""
    c = CONSULTA[chave]
    await c.modulo.enrich_row(session, caso, **dict(c.extra))


async def _desfaz(session: AsyncSession) -> None:
    try:
        await session.rollback()
    except Exception as e:  # noqa: BLE001 — o lote segue
        logger.warning("pedidos_atualizar_status_rollback_falhou", err=str(e)[:120])


async def _fotos(session: AsyncSession, ids: list[UUID]) -> dict[UUID, tuple[str, str]]:
    """O status na plataforma (a chave da coluna Status) e a situação de cada caso, lidos do
    banco agora."""
    linhas = (
        await session.execute(
            select(
                Logistica.id, Logistica.plataforma, Logistica.meli_status, Logistica.status_bling
            ).where(Logistica.id.in_(ids))
        )
    ).all()
    return {
        i: (
            logistica_rules.assinatura_para(plataforma, meli or {}) or "",
            (situacao or "").strip(),
        )
        for i, plataforma, meli, situacao in linhas
    }


async def _lidos_desde(session: AsyncSession, ids: list[UUID], desde: datetime) -> set[UUID]:
    """Os casos que a plataforma respondeu desde `desde`. O `enrich_row` de cada plataforma
    carimba o `status_lido_em` logo depois de ler, mesmo sem mudança; conta sem integração, erro
    de negócio (os "skipped" do `enrich_recent`) e falha não carimbam."""
    return set(
        (
            await session.execute(
                select(Logistica.id).where(Logistica.id.in_(ids), Logistica.status_lido_em >= desde)
            )
        )
        .scalars()
        .all()
    )


async def atualizar_lote(
    session: AsyncSession, alvo: dict[str, list[str]], *, temu: int = 0
) -> dict[str, int]:
    """O lote da barra (`alvo` = os ids dos casos por plataforma, já na cerca de quem pediu).

    Guarda o status e a situação de cada caso, chama o `enrich_recent` de ML, Shopee, TikTok e
    Amazon só com os ids dados (nunca `ids=None`, que leria as linhas mais recentes de todo
    mundo) e, depois, o `sync_status_bling_row` caso a caso. Erro numa plataforma ou num caso
    fica no log, desfaz o que estava aberto e não para o lote. Resumo: `conferidos` (os casos que
    a plataforma respondeu durante o lote, pelo `status_lido_em`, mais os que mudaram; sem os que
    o `enrich_recent` pulou por a conta não ter integração ou por erro de negócio, nem os que
    falharam, que não foram consultados), `mudaram` (status ou situação diferente do guardado),
    `falharam` e `temu` (contada, não consultada). Quem mudou entra nos conferidos (foi lido, na
    plataforma ou no Bling): o aviso nunca diz mais "mudaram" que "conferidos"."""
    por_plataforma = {k: [UUID(str(i)) for i in (alvo.get(k) or [])] for k in DO_LOTE}
    ids = list(dict.fromkeys(i for k in DO_LOTE for i in por_plataforma[k]))
    resumo = {"conferidos": 0, "mudaram": 0, "falharam": 0, "temu": int(temu or 0)}
    if not ids:
        return resumo
    antes = await _fotos(session, ids)
    inicio = datetime.now(UTC)  # o carimbo de leitura que conta como "conferido" é deste lote
    falhas: set[UUID] = set()
    falhas_de_linha = 0
    for chave in DO_LOTE:
        lista = [i for i in por_plataforma[chave] if i in antes]
        if not lista:
            continue
        try:
            lido = await CONSULTA[chave].modulo.enrich_recent(session, ids=lista, only_empty=False)
            falhas_de_linha += int((lido or {}).get("failed") or 0)
        except Exception as e:  # noqa: BLE001 — uma plataforma fora não para o lote
            logger.warning(
                "pedidos_atualizar_status_plataforma_falhou", plataforma=chave, err=str(e)[:200]
            )
            await _desfaz(session)
            falhas.update(lista)
    for i in ids:
        if i not in antes:
            continue  # o caso saiu do banco no meio do caminho
        try:
            caso = (
                await session.execute(select(Logistica).where(Logistica.id == i))
            ).scalar_one_or_none()
            if caso is None:
                continue
            await logistica_bling.sync_status_bling_row(session, caso)
            await session.commit()
        except Exception as e:  # noqa: BLE001 — um caso não para o lote
            logger.warning("pedidos_atualizar_status_situacao_falhou", id=str(i), err=str(e)[:200])
            await _desfaz(session)
            falhas.add(i)
    depois = await _fotos(session, ids)
    mudaram = {i for i, foto in antes.items() if depois.get(i, foto) != foto}
    lidos = await _lidos_desde(session, ids, inicio)
    resumo["conferidos"] = len((lidos | mudaram) & antes.keys())
    resumo["mudaram"] = len(mudaram)
    resumo["falharam"] = min(len(antes), len(falhas) + falhas_de_linha)
    return resumo
