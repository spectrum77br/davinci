"""O armazém do item do pedido que chega sem o armazém no código (10/12/2026, pedido do Marco).

O armazém não faz parte do código do produto: o anúncio leva o número (dg019+a001) e a reserva do
Estoque (o ERP) escolhe de qual armazém o item sai — o de maior quantidade; o pedido Flex, o Flex
da conta; celular nunca do .cd nem do .dv. A separação, a etiqueta e a cerca por equipe do DaVinci
decidem pela tag no fim do código do item (`sku_tags.classify_sku_tag`): sem ela, o pedido ficava
fora da lista de toda equipe.

Aqui:
  * `sincronizar`: o worker, a cada minuto, pergunta ao ERP pela rede interna o que a reserva
    escolheu desde a última leitura (GET /api/erp-local/estoque/reserva-pedidos/saidas, só
    leitura) e guarda em `pedido_item_armazem`. Nada é escrito no ERP, no Bling nem em
    `bling_orders`.
  * `codigo_com_armazem`: dg019+a001 no ".sp" → dg019.sp+a001.sp. É esse código que quem decide
    pela tag deve classificar; o código que já traz armazém volta igual.
  * `codigo_de_saida_sql`: o mesmo, numa expressão SQL sobre `bling_orders`, para as consultas.
  * `mapa` / `codigo_de_saida`: o mesmo para quem já tem as linhas do pedido na mão.

Sem escolha guardada (pedido que a reserva ainda não leu, ERP fora do ar) o código volta como
veio: o pedido fica sem tag, como antes.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from typing import Any

import httpx
import structlog
from sqlalchemy import and_, case, delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import BlingOrder, PedidoItemArmazem, PedidoItemArmazemLeitura

logger = structlog.get_logger()

ROTA = "/api/erp-local/estoque/reserva-pedidos/saidas"
# Fim de duas letras depois de um ponto (.sp, .ra, .us): a peça já diz de onde sai.
_FIM = re.compile(r"\.[a-z]{2}$")
_FIM_SQL = r"\.[a-z]{2}(\+|$)"
_ARMAZEM = re.compile(r"^\.[a-z0-9]{1,8}$")
# Só para os testes: o transporte do httpx.
_TRANSPORTE_ERP: httpx.AsyncBaseTransport | None = None


def chave(codigo: str | None) -> str:
    """O código do item como a tabela guarda: sem espaços em volta, em minúsculas."""
    return (codigo or "").strip().lower()


def codigo_com_armazem(codigo: str | None, armazem: str | None) -> str | None:
    """O código com o armazém em cada peça (dg019+a001, ".sp" → dg019.sp+a001.sp). Volta igual o
    código vazio, sem armazém escolhido, ou em que alguma peça já termina em ponto e duas letras
    (dg019.ra, z10.us): esse já diz de onde sai."""
    texto, tag = (codigo or "").strip(), (armazem or "").strip().lower()
    if not texto or not _ARMAZEM.match(tag):
        return codigo
    pecas = [p.strip() for p in texto.split("+")]
    if any(not p or _FIM.search(p.lower()) for p in pecas):
        return codigo
    return "+".join(p + tag for p in pecas)


def codigo_de_saida_sql(modelo: Any = BlingOrder) -> Any:
    """Expressão SQL: o `item_codigo` de `modelo` (bling_orders ou o ledger de envios) com o
    armazém que a reserva escolheu; o próprio código quando não há escolha ou ele já traz armazém.
    Mesma regra de `codigo_com_armazem`."""
    codigo = modelo.item_codigo
    armazem = (
        select(PedidoItemArmazem.armazem)
        .where(
            PedidoItemArmazem.bling_id == modelo.bling_id,
            PedidoItemArmazem.item_codigo == func.lower(func.btrim(codigo)),
        )
        .correlate(modelo)
        .scalar_subquery()
    )
    return case(
        (
            and_(armazem.isnot(None), ~func.lower(codigo).op("~")(_FIM_SQL)),
            func.regexp_replace(
                func.btrim(codigo), r"\s*(\+|$)\s*", func.concat(armazem, r"\1"), "g"
            ),
        ),
        else_=codigo,
    )


async def mapa(
    session: AsyncSession, bling_ids: Iterable[int | None]
) -> dict[tuple[int, str], str]:
    """{(bling_id, código do item): armazém} dos pedidos dados."""
    ids = sorted({int(i) for i in bling_ids if i is not None})
    if not ids:
        return {}
    rows = await session.execute(
        select(
            PedidoItemArmazem.bling_id, PedidoItemArmazem.item_codigo, PedidoItemArmazem.armazem
        ).where(PedidoItemArmazem.bling_id.in_(ids))
    )
    return {(b, c): a for b, c, a in rows}


def codigo_de_saida(
    escolhas: Mapping[tuple[int, str], str], bling_id: int | None, codigo: str | None
) -> str | None:
    """O código do item com o armazém que a reserva escolheu para ele neste pedido (`mapa`)."""
    if bling_id is None:
        return codigo
    return codigo_com_armazem(codigo, escolhas.get((int(bling_id), chave(codigo))))


def _erp() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=get_settings().erp_interno_url,
        timeout=20,
        transport=_TRANSPORTE_ERP,
        headers={"X-ERP-Local": "1", "X-ERP-Role": "user", "X-ERP-Actor": "davinci"},
    )


def _lidos(corpo: Any) -> tuple[str, list[tuple[int, dict[str, str]]]] | None:
    """(ate, [(bling_id, {código: armazém})]) da resposta do ERP; None se ela não é a esperada."""
    if not isinstance(corpo, dict) or not isinstance(corpo.get("pedidos"), list):
        return None
    pedidos = []
    for pedido in corpo["pedidos"]:
        try:
            bling_id = int(pedido["bling_id"])
            itens = {chave(i["codigo"]): str(i["armazem"]).strip().lower() for i in pedido["itens"]}
        except (KeyError, TypeError, ValueError):
            return None
        pedidos.append((bling_id, {c: a for c, a in itens.items() if c and _ARMAZEM.match(a)}))
    return str(corpo.get("ate") or ""), pedidos


async def sincronizar(session: AsyncSession) -> dict[str, Any]:
    """Copia do ERP o que a reserva escolheu desde a última leitura. Uma transação: as escolhas e
    o ponto da leitura andam juntos. ERP sem resposta ou com resposta estranha: nada muda."""
    leitura = await session.get(PedidoItemArmazemLeitura, 1, with_for_update=True)
    depois = leitura.ate if leitura else ""
    try:
        async with _erp() as erp:
            r = await erp.get(ROTA, params={"depois": depois} if depois else None)
    except httpx.HTTPError as exc:
        logger.warning("pedido_armazem_erp_fora", error=type(exc).__name__)
        return {"ok": False, "motivo": "erp_fora"}
    lidos = _lidos(r.json()) if r.status_code == 200 else None
    if lidos is None:
        logger.warning("pedido_armazem_erp_resposta", status=r.status_code)
        return {"ok": False, "motivo": f"erp_{r.status_code}"}
    ate, pedidos = lidos
    if not depois:
        # A carga inteira: o que não veio deixou de ter item sem armazém.
        await session.execute(delete(PedidoItemArmazem))
        guardado: dict[int, dict[str, str]] = {}
    else:
        guardado = {}
        for (b, c), a in (await mapa(session, [b for b, _ in pedidos])).items():
            guardado.setdefault(b, {})[c] = a
    # Só o que mudou: a leitura traz de novo os últimos pedidos já lidos (atualizado_em >= ponto).
    mudou = [(b, itens) for b, itens in pedidos if guardado.get(b, {}) != itens]
    if depois and mudou:
        await session.execute(
            delete(PedidoItemArmazem).where(PedidoItemArmazem.bling_id.in_([b for b, _ in mudou]))
        )
    linhas = [
        {"bling_id": b, "item_codigo": c, "armazem": a}
        for b, itens in mudou
        for c, a in itens.items()
    ]
    for inicio in range(0, len(linhas), 5000):
        await session.execute(pg_insert(PedidoItemArmazem).values(linhas[inicio : inicio + 5000]))
    agora = datetime.now(UTC)
    if leitura is None:
        session.add(PedidoItemArmazemLeitura(id=1, ate=ate, lida_em=agora))
    else:
        leitura.ate, leitura.lida_em = ate or leitura.ate, agora
    await session.commit()
    return {"ok": True, "pedidos": len(mudou), "itens": len(linhas), "carga_inteira": not depois}
