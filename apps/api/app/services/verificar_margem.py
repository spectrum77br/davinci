# ruff: noqa: S608
"""Refresh helpers for davinci.verificar_margem snapshot table.

The table mirrors vw_conciliacao_margens_marketplace. Reads (margens page)
hit the table; writes happen via:

  - worker cron `verificar_margem_snapshot` every 30 min (insert new only,
    fallback for cases not covered by hooks)
  - this module's `refresh_silent`, called from the services that mutate
    upstream tables (bling_orders, marketplace financials) and from the
    margens router after user-facing PATCHes.

Every helper finishes with `session.commit()` so callers don't have to
worry about flushing pending writes — the commit also exposes any
in-flight upstream changes to the next reader.
"""

from __future__ import annotations

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings

logger = structlog.get_logger()
SCHEMA = get_settings().database_schema


def _ident(name: str) -> str:
    return f'"{name.replace(chr(34), chr(34) + chr(34))}"'


def qualified_table(name: str) -> str:
    return f"{_ident(SCHEMA)}.{_ident(name)}"


SNAPSHOT_TABLE = qualified_table("verificar_margem")
VIEW_TABLE = qualified_table("vw_conciliacao_margens_marketplace")
BLING_ORDERS_TABLE = qualified_table("bling_orders")
SITUACAO_BLING_TABLE = qualified_table("situacao_bling")

# Serializa TODO refresh do snapshot (rebuild_all + targeted) num único lock
# de transação. Cada refresh roda `INSERT ... SELECT * FROM
# conciliacao_margens_for_bling_id(...)`/da view — computação cara que, rodando
# em N jobs concorrentes, satura o Postgres e cada uma passa de ~2s pra 40s+
# (thundering herd). Em pico isso CONGELAVA a fila do worker (incidente 30/06).
# O advisory xact lock garante 1 refresh por vez no banco: cada um volta a ~2s,
# o DB não satura, e o resto do job (API Bling etc.) segue concorrente. Auto-
# liberado no commit/rollback de cada função.
_REFRESH_LOCK_KEY = 0x7665726D  # "verm"

_ACQUIRE_REFRESH_LOCK = "SELECT pg_advisory_xact_lock(:k)"


# 16/10 (Vinicius): "a Margem lê uma vez, decidimos, e não relê o pedido — se der
# problema a gente vê na Conciliação". Linha DECIDIDA — Aprovado (pessoa ou robô) ou
# Reprovado por pessoa — fica com os números do momento da decisão: o rebuild e os
# refreshes do robô não a tocam; só situação e pino acompanham o Bling
# (_espelhar_decididas). Reprovado pelo robô (hold) segue vivo até alguém decidir ou o
# robô liberar (reavaliar_reprovados). Pessoa que pede "atualizar este pedido" força.
# 14/12 (M-889): o pedido que teve produto mexido (Incluir, Alterar, Tirar e o brinde)
# também força: os números são os dos produtos de agora; o pino de cada linha fica.
# COALESCE (19/10): pedido que ninguém decidiu tem bling_status_margem NULL, e
# NULL = 'Aprovado' dá NULL, não falso — o `NOT _decidida` do rebuild virava NULL e a
# linha nunca era apagada nem reinserida. De 16/10 ~17h a 19/10, 434 pedidos de
# ML/Shopee/TikTok ficaram com os números da 1ª leitura (sem o líquido da plataforma,
# "Em aberto" pra sempre) e o robô não via margem baixa neles.
def _decidida(alias: str) -> str:
    return (
        f"COALESCE({alias}.bling_status_margem = 'Aprovado' "
        f"OR ({alias}.bling_status_margem = 'Reprovado' AND {alias}.aprovado_por IS NOT NULL), "
        "FALSE)"
    )


def _filtro_alvo(pedido_bling: str | None, bling_id: int | None) -> tuple[str, dict]:
    if pedido_bling is not None:
        return " AND s.pedido_bling = :p", {"p": pedido_bling}
    if bling_id is not None:
        return " AND s.bling_id = :b", {"b": bling_id}
    return "", {}


async def _tem_decidida(
    session: AsyncSession, *, pedido_bling: str | None = None, bling_id: int | None = None
) -> bool:
    filtro, params = _filtro_alvo(pedido_bling, bling_id)
    row = await session.execute(
        text(f"SELECT 1 FROM {SNAPSHOT_TABLE} s WHERE {_decidida('s')}{filtro} LIMIT 1"),
        params,
    )
    return row.first() is not None


async def _espelhar_decididas(
    session: AsyncSession, *, pedido_bling: str | None = None, bling_id: int | None = None
) -> int:
    """Linha decidida: situação, nome da situação, pino e quem decidiu acompanham
    bling_orders; os números ficam como estavam."""
    filtro, params = _filtro_alvo(pedido_bling, bling_id)
    result = await session.execute(
        text(
            f"UPDATE {SNAPSHOT_TABLE} s "
            "SET situacao = bo.situacao, "
            "    situacao_nome = COALESCE("
            f"       (SELECT sb.nome FROM {SITUACAO_BLING_TABLE} sb"
            "         WHERE sb.id::text = bo.situacao::text), s.situacao_nome), "
            "    bling_status_margem = bo.status, "
            "    aprovado_por = bo.aprovado_por "
            f"FROM {BLING_ORDERS_TABLE} bo "
            f"WHERE bo.id = s.bling_order_item_id AND {_decidida('s')}{filtro}"
        ),
        params,
    )
    return result.rowcount or 0


async def _delete_orphans(session: AsyncSession) -> int:
    """Apaga linhas do snapshot cujo bling_order_item_id (PK) não existe mais
    em bling_orders.

    O id de um item churna a cada re-ingest (upsert gera uuid4 novo, ver
    bling_orders.upsert_order), então um pedido re-sincronizado deixa para trás
    a linha antiga. Os refresh direcionados só apagam por `pedido_bling`/
    `bling_id`, e quando o próprio `bling_id` muda nenhum deles toca a linha
    velha — ela vira órfã e o mesmo pedido/SKU passa a aparecer com custos
    divergentes na página Margem. Anti-join pela PK (bling_order_item_id),
    barato o suficiente para rodar em todo refresh. Devolve quantas removeu.
    """
    result = await session.execute(
        text(
            f"DELETE FROM {SNAPSHOT_TABLE} v "
            f"WHERE NOT EXISTS ("
            f"  SELECT 1 FROM {BLING_ORDERS_TABLE} bo "
            f"  WHERE bo.id = v.bling_order_item_id"
            f")"
        )
    )
    return result.rowcount or 0


async def rebuild_all(session: AsyncSession) -> int:
    """Full rebuild dentro da janela de 20d (escopo da view base).

    Apaga somente as linhas cujo bling_order_item_id aparece na view base
    (janela de 20d) e re-insere a partir dela. Linhas de pedidos antigos
    inseridos por outros caminhos — tipicamente refunds manuais — ficam
    preservadas para que o usuario consiga aprovar o saldo final na
    pagina de margens mesmo apos um rebuild manual.

    MVCC keeps concurrent SELECT readers on the pre-commit snapshot,
    so the ~17s rebuild does not block the margens page.
    """
    await session.execute(text(_ACQUIRE_REFRESH_LOCK), {"k": _REFRESH_LOCK_KEY})
    # Remove rows whose bling_order_item_id is about to be refreshed from the view —
    # menos as decididas (16/10): essas ficam com os números da decisão.
    await session.execute(
        text(
            f"DELETE FROM {SNAPSHOT_TABLE} v "
            "WHERE v.bling_order_item_id IN ("
            "  SELECT bling_order_item_id "
            f"  FROM {VIEW_TABLE}"
            f") AND NOT {_decidida('v')}"
        )
    )
    # Remove orphan rows: snapshot entries whose UUID no longer exists in
    # bling_orders (e.g. order re-synced with a new UUID).
    await _delete_orphans(session)
    result = await session.execute(
        text(
            f"INSERT INTO {SNAPSHOT_TABLE} "
            f"SELECT v.* FROM {VIEW_TABLE} v "
            f"WHERE NOT EXISTS (SELECT 1 FROM {SNAPSHOT_TABLE} s "
            "  WHERE s.bling_order_item_id = v.bling_order_item_id)"
        )
    )
    await _espelhar_decididas(session)
    await session.commit()
    return result.rowcount or 0


FN_FOR_BLING_ID = f"{_ident(SCHEMA)}.conciliacao_margens_for_bling_id"


async def refresh_for_pedido(
    session: AsyncSession, pedido_bling: str, *, forcar: bool = False
) -> int:
    """Targeted refresh of one order by its Bling `numero`. Pedido decidido não é
    relido (16/10) — só com `forcar` (pessoa pediu "atualizar este pedido" ou, M-889, o
    pedido teve produto incluído, alterado, tirado ou o brinde).

    Caminho rápido: em vez de varrer a view `_all` (que recalcula a
    `pricing_match` de todo o histórico — ~3 min, ver migration 0148), resolve
    os `bling_id` do numero e chama a função `conciliacao_margens_for_bling_id`,
    que injeta o filtro `bling_id` dentro da view e roda em ~2 s. Sem janela de
    20d, então pedidos antigos (referenciados em refunds, fora da janela)
    aparecem no snapshot e ficam disponiveis na pagina de margens.
    """
    await session.execute(text(_ACQUIRE_REFRESH_LOCK), {"k": _REFRESH_LOCK_KEY})
    if not forcar and await _tem_decidida(session, pedido_bling=pedido_bling):
        await _espelhar_decididas(session, pedido_bling=pedido_bling)
        await session.commit()
        return 0
    await session.execute(
        text(f"DELETE FROM {SNAPSHOT_TABLE} WHERE pedido_bling = :p"),
        {"p": pedido_bling},
    )
    result = await session.execute(
        text(
            f"INSERT INTO {SNAPSHOT_TABLE} "
            f"SELECT f.* FROM ("
            f"  SELECT DISTINCT bling_id FROM {BLING_ORDERS_TABLE} "
            f"  WHERE numero = :p AND bling_id IS NOT NULL"
            f") b, LATERAL {FN_FOR_BLING_ID}(b.bling_id) f"
        ),
        {"p": pedido_bling},
    )
    await _delete_orphans(session)
    await session.commit()
    return result.rowcount or 0


async def refresh_for_bling_id(
    session: AsyncSession, bling_id: int, *, forcar: bool = False
) -> int:
    """Targeted refresh of one order by its internal Bling id. Pedido decidido não é
    relido (16/10) — só com `forcar`.

    Usa a função `conciliacao_margens_for_bling_id` (caminho rápido, ~2 s, sem
    janela de 20d) — mesmo motivo de refresh_for_pedido (migration 0148).
    """
    await session.execute(text(_ACQUIRE_REFRESH_LOCK), {"k": _REFRESH_LOCK_KEY})
    if not forcar and await _tem_decidida(session, bling_id=bling_id):
        await _espelhar_decididas(session, bling_id=bling_id)
        await session.commit()
        return 0
    await session.execute(
        text(f"DELETE FROM {SNAPSHOT_TABLE} WHERE bling_id = :b"),
        {"b": bling_id},
    )
    result = await session.execute(
        text(f"INSERT INTO {SNAPSHOT_TABLE} SELECT * FROM {FN_FOR_BLING_ID}(:b)"),
        {"b": bling_id},
    )
    await _delete_orphans(session)
    await session.commit()
    return result.rowcount or 0


async def refresh_silent(
    session: AsyncSession,
    *,
    pedido_bling: str | None = None,
    bling_id: int | None = None,
    forcar: bool = False,
) -> None:
    """Best-effort wrapper for use in non-router code paths.

    Picks the most specific filter available (pedido_bling > bling_id >
    full rebuild). Swallows exceptions — a refresh failure must never
    break the upstream service that triggered it.

    `forcar` (M-889): relê também o pedido com linha decidida; não vale no full rebuild.
    """
    try:
        if pedido_bling is not None:
            await refresh_for_pedido(session, pedido_bling, forcar=forcar)
        elif bling_id is not None:
            await refresh_for_bling_id(session, bling_id, forcar=forcar)
        else:
            await rebuild_all(session)
    except Exception as e:  # noqa: BLE001
        # Um statement que falha no meio do refresh (deadlock, função da view
        # que estoura etc.) deixa a transação ABORTADA. Como este wrapper
        # engole a exceção e devolve o controle ao chamador (ex.: o ingest de
        # pedido em bling_orders.run_ingest_bling_order, que segue usando a
        # MESMA session), o próximo statement do chamador morria com
        # InFailedSQLTransactionError ("current transaction is aborted") e o
        # job inteiro falhava → retry 3× → vazão do worker despencava. O
        # rollback aqui descontamina a session antes de retornar. O pedido em
        # si já foi commitado ANTES deste refresh, então nada de útil se perde.
        try:
            await session.rollback()
        except Exception as rb_err:  # noqa: BLE001
            logger.debug("verificar_margem_rollback_failed", error=str(rb_err)[:200])
        logger.warning(
            "verificar_margem_refresh_failed",
            pedido_bling=pedido_bling,
            bling_id=bling_id,
            error=str(e)[:200],
        )


async def travar_pedido(
    session: AsyncSession, *, pedido_bling: str, bling_id: int | None = None
) -> None:
    """Trava as linhas do pedido em bling_orders (SELECT … FOR UPDATE) até o
    fim da transação de quem chama.

    02/12/2026 — o robô da Margem deixou de reprovar sozinho: o pedido
    segurado fica 'Pendente', o MESMO aviso do Threema leva Aprovar e Reprovar
    pra várias pessoas e a revisão de hora em hora também pode soltá-lo. Quem
    DECIDE sobre o pedido (os dois links do celular, o Aprovar/Reprovar/
    Pendente da aba, a revisão do robô) trava aqui ANTES de ler o estado e só
    solta no commit — inclusive durante as chamadas ao Bling. Assim o segundo
    espera o primeiro terminar e lê a decisão dele, em vez de decidir em cima
    de leitura velha e gravar por cima (ex.: o robô gravar 'Aprovado' sobre um
    'Reprovado' feito pelo link no meio da liberação). `numero` OU `bling_id`:
    o robô chega pelo bling_id, as rotas pelo número. ORDER BY id: todos pegam
    as linhas na mesma ordem (sem deadlock entre eles)."""
    await session.execute(
        text(
            f"SELECT id FROM {BLING_ORDERS_TABLE} "
            "WHERE numero = :pedido OR bling_id = :bling_id "
            "ORDER BY id FOR UPDATE"
        ),
        {"pedido": str(pedido_bling), "bling_id": bling_id},
    )


async def patch_status_for_pedido(
    session: AsyncSession,
    *,
    pedido_bling: str,
    status: str,
    aprovado_por: str | None = None,
    verificado: bool | None = None,
    situacao: str | None = None,
) -> int:
    """Patch user-facing approval status in the snapshot without rebuilding it.

    `situacao` (opcional) espelha a situação Bling recém-patcheada — sem isso o
    snapshot fica defasado até o próximo rebuild e a listagem pode esconder a
    linha (ex.: Aprovar um pedido auto-segurado em 83955 precisa voltar a '6'
    na hora, senão o filtro base a trata como reprovada/segurada por 30min).
    """
    result = await session.execute(
        text(
            f"""
            UPDATE {SNAPSHOT_TABLE}
            SET bling_status_margem = :status,
                aprovado_por = COALESCE(CAST(:aprovado_por AS uuid), aprovado_por),
                verificado = COALESCE(CAST(:verificado AS boolean), verificado),
                situacao = COALESCE(CAST(:situacao AS text), situacao),
                situacao_nome = COALESCE(
                    (SELECT s.nome FROM {SITUACAO_BLING_TABLE} s
                     WHERE s.id::text = CAST(:situacao AS text)),
                    situacao_nome)
            WHERE pedido_bling = :pedido_bling
            """
        ),
        {
            "pedido_bling": pedido_bling,
            "status": status,
            "aprovado_por": aprovado_por,
            "verificado": verificado,
            "situacao": situacao,
        },
    )
    return result.rowcount or 0


async def patch_status_for_pedido_silent(
    session: AsyncSession,
    *,
    pedido_bling: str,
    status: str,
    aprovado_por: str | None = None,
    verificado: bool | None = None,
    situacao: str | None = None,
) -> None:
    try:
        await patch_status_for_pedido(
            session,
            pedido_bling=pedido_bling,
            status=status,
            aprovado_por=aprovado_por,
            verificado=verificado,
            situacao=situacao,
        )
    except Exception as e:  # noqa: BLE001
        logger.warning(
            "verificar_margem_status_patch_failed",
            pedido_bling=pedido_bling,
            status=status,
            error=str(e)[:200],
        )


async def espelhar_decisao_silent(session: AsyncSession, *, pedido_bling: str) -> None:
    """Depois do COMMIT de uma decisão de pessoa (Aprovar/Reprovar da aba e dos links): a cópia
    do pedido fica com a situação, o pino e quem decidiu que estão no pedido (bling_orders).

    11/12/2026 — pedidos 313844, 313860, 313873 e 313915: aprovados às 11:58, voltaram a Em
    aberto na hora (é o que a tela Pedidos mostrava), e a aba Margem seguiu com eles em
    "Pendente / Aguardando Cancelamento" até o rebuild das 12:15. O `patch_status_for_pedido`
    de dentro da transação tinha caído no vazio: um rebuild em curso (cron ou o abrir da aba)
    já tinha apagado as linhas não decididas e as reinseria com a leitura de ANTES da
    aprovação; o UPDATE da aprovação espera esse commit, não acha mais as linhas antigas e
    não enxerga as novas. Aqui, já com tudo commitado, as linhas que o rebuild deixou são
    acertadas pelo pedido. Só linha diferente é tocada; nunca levanta."""
    try:
        await session.execute(
            text(
                f"UPDATE {SNAPSHOT_TABLE} s "
                "SET situacao = bo.situacao, "
                "    situacao_nome = COALESCE("
                f"       (SELECT sb.nome FROM {SITUACAO_BLING_TABLE} sb"
                "         WHERE sb.id::text = bo.situacao::text), s.situacao_nome), "
                "    bling_status_margem = bo.status, "
                "    aprovado_por = bo.aprovado_por "
                f"FROM {BLING_ORDERS_TABLE} bo "
                "WHERE bo.id = s.bling_order_item_id AND s.pedido_bling = :p "
                "  AND bo.status IN ('Aprovado', 'Reprovado') AND bo.aprovado_por IS NOT NULL "
                "  AND (s.bling_status_margem IS DISTINCT FROM bo.status "
                "       OR s.situacao IS DISTINCT FROM bo.situacao "
                "       OR s.aprovado_por IS DISTINCT FROM bo.aprovado_por)"
            ),
            {"p": str(pedido_bling)},
        )
        await session.commit()
    except Exception as e:  # noqa: BLE001 — a decisão já está gravada; o rebuild acerta depois
        try:
            await session.rollback()
        except Exception as rb_err:  # noqa: BLE001
            logger.debug("verificar_margem_rollback_failed", error=str(rb_err)[:200])
        logger.warning(
            "verificar_margem_espelhar_decisao_failed",
            pedido_bling=pedido_bling,
            error=str(e)[:200],
        )


async def patch_financials_for_item(
    session: AsyncSession,
    *,
    bling_order_item_id: str,
    valorbase: object,
    taxacomissao: object,
    custofrete: object,
) -> int:
    """Patch Bling-derived money columns in the snapshot after an inline sync."""
    result = await session.execute(
        text(
            f"""
            UPDATE {SNAPSHOT_TABLE}
            SET bling_valorbase_item = CAST(:valorbase AS numeric),
                bling_taxacomissao_item = CAST(:taxacomissao AS numeric),
                bling_custofrete_item = CAST(:custofrete AS numeric),
                bling_lucro_calculado = CASE
                    WHEN CAST(:valorbase AS numeric) IS NOT NULL
                         AND COALESCE(bling_custo_produtos, 0::numeric) > 0::numeric
                    THEN CASE
                        -- Perdimento (83956): saldo já É o prejuízo, não desconta custo de novo.
                        -- Espelha vw_conciliacao_margens_marketplace (migration 0142).
                        WHEN situacao::text = '83956'
                        THEN (
                            CAST(:valorbase AS numeric)
                            - COALESCE(CAST(:custofrete AS numeric), 0::numeric)
                            - COALESCE(CAST(:taxacomissao AS numeric), 0::numeric)
                        )
                        ELSE (
                            CAST(:valorbase AS numeric)
                            - COALESCE(CAST(:custofrete AS numeric), 0::numeric)
                            - COALESCE(CAST(:taxacomissao AS numeric), 0::numeric)
                        ) - bling_custo_produtos
                    END
                    ELSE NULL::numeric
                END,
                bling_margem_calculado = CASE
                    WHEN CAST(:valorbase AS numeric) IS NOT NULL
                         AND COALESCE(bling_custo_produtos, 0::numeric) > 0::numeric
                    THEN CASE
                        WHEN situacao::text = '83956'
                        THEN (
                            CAST(:valorbase AS numeric)
                            - COALESCE(CAST(:custofrete AS numeric), 0::numeric)
                            - COALESCE(CAST(:taxacomissao AS numeric), 0::numeric)
                        ) / bling_custo_produtos
                        ELSE (
                            (
                                CAST(:valorbase AS numeric)
                                - COALESCE(CAST(:custofrete AS numeric), 0::numeric)
                                - COALESCE(CAST(:taxacomissao AS numeric), 0::numeric)
                            ) - bling_custo_produtos
                        ) / bling_custo_produtos
                    END
                    ELSE NULL::numeric
                END
            WHERE bling_order_item_id = CAST(:bling_order_item_id AS uuid)
            """
        ),
        {
            "bling_order_item_id": bling_order_item_id,
            "valorbase": valorbase,
            "taxacomissao": taxacomissao,
            "custofrete": custofrete,
        },
    )
    return result.rowcount or 0


async def patch_financials_for_item_silent(
    session: AsyncSession,
    *,
    bling_order_item_id: str,
    valorbase: object,
    taxacomissao: object,
    custofrete: object,
) -> None:
    try:
        await patch_financials_for_item(
            session,
            bling_order_item_id=bling_order_item_id,
            valorbase=valorbase,
            taxacomissao=taxacomissao,
            custofrete=custofrete,
        )
    except Exception as e:  # noqa: BLE001
        logger.warning(
            "verificar_margem_financials_patch_failed",
            bling_order_item_id=bling_order_item_id,
            error=str(e)[:200],
        )
