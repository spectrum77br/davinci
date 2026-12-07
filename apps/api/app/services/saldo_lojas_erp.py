"""Saldo das lojas pelo ERP (07/12/2026, Marco: "constrói a chave então pra sinalizarmos o saldo
corretamente… se chega pedido a partir de agora já desconta no estoque").

Quem manda o número a cada anúncio continua sendo o DaVinci (sync_product_run → update_stock de
cada loja). O que muda com a chave é DE ONDE vem o número: em vez do saldoVirtualTotal do Bling, o
Disponível do ERP (Físico − Reservado; kit = a peça mais curta; inativo = 0), que já desconta o
pedido quando ele chega (a reserva pelos pedidos, M-540) e quando sai (o Físico pelos pedidos).

A chave mora no ERP (erp_local/saldo_lojas.py: nasce desligada, liga e desliga na hora, sem
deploy, e só vale com os dois motores ligados). Aqui:

  * `rodada` (o worker, a cada minuto) lê GET /api/erp-local/estoque/saldo-lojas, guarda os números
    no Redis com validade curta, acerta `products.stock` de quem mudou e manda às lojas com a mesma
    regra do aviso do Bling (subiu: sempre; zerou: sempre; desceu: só com 5 ou menos; o resto fica
    para a sincronização do dia);
  * `numero` / `todos` devolvem o número do ERP para um produto a quem ainda lê o Bling (o aviso
    de estoque, a leitura do produto no sync_orchestrator, o refresh em lote, o "Atualizar Bling"):
    com a chave valendo eles usam este número no lugar do que o Bling disse.

Sem o Bling no envio (07/12/2026, Marco: "o Bling não pode fazer mais nada pós troca… estoque
aqui, pedidos aqui, baixas aqui, o saldo pras lojas já vem daqui"): junto do número o ERP diz se o
produto está ativo lá (`Numero.ativo`). Com a chave valendo e o ERP sabendo o código, o envio às
lojas não consulta mais o produto no Bling (sync_orchestrator._ler_erp, carrefour_stock_source):
manda o número do ERP, e inativo no ERP é 0. O Bling só é consultado quando o próprio Bling avisa
que o cadastro do produto mudou (aviso product.*), e mesmo aí, se ele não responder, o envio
segue com o ERP. Produto excluído no DaVinci ('E') segue a reconferência de sempre.

À prova de falha: chave desligada, motor pausado, ERP fora do ar por mais de 5 min, Redis fora ou
código de que o ERP não sabe o saldo → `numero` devolve None e tudo segue com o número do Bling,
como sempre foi. Nada aqui grava no Bling nem no ERP.

O casamento produto ↔ código do ERP é o da prévia (erp_local/stock_publish_preview.compare):
primeiro pelo id do produto no Bling, depois pelo código sem olhar a caixa.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx
import structlog
from redis.exceptions import RedisError
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import (
    BackgroundJob,
    BackgroundJobStatus,
    BackgroundJobType,
    IntegrationPlatform,
    LinkSyncStatus,
    Product,
    ProductLink,
)

logger = structlog.get_logger()

ROTA = "/api/erp-local/estoque/saldo-lojas"
POR_SKU = "saldo_lojas:erp:sku"
POR_BLING = "saldo_lojas:erp:bling"
# O worker regrava a cada minuto. Sem regravar (ERP ou worker parados), em 5 min os números
# somem e o DaVinci volta sozinho ao número do Bling.
VALIDADE_S = 300
# Venda com saldo ainda alto não vai à loja na hora: igual a routers/webhooks
# (WEBHOOK_LOW_STOCK_LIMIT; o teste confere que os dois andam juntos).
LIMITE_VENDA = 5
# Teto de envios por rodada: o dia de ligar a chave não despeja tudo de uma vez na fila. O que
# passar do teto fica para a rodada seguinte (zerados e saldo baixo primeiro).
MAX_POR_RODADA = 200
# Os testes ligam aqui o próprio app do ERP; em produção, a rede.
_TRANSPORTE_ERP: httpx.AsyncBaseTransport | None = None


@dataclass(frozen=True)
class Numero:
    """O saldo de um código no ERP e se ele está ativo lá. Kit não tem Físico nem Reservado
    próprios (None). Inativo ou excluído no ERP: `ativo` False e o Disponível já vem 0."""

    disponivel: int
    fisico: int | None = None
    reservado: int | None = None
    ativo: bool = True

    @property
    def publicar(self) -> int:
        """O que vai ao espelho e às lojas: nunca negativo (o Reservado pode passar do Físico)."""
        return max(0, self.disponivel)

    @property
    def reserva_do_espelho(self) -> int | None:
        """`products.reserved_stock`: espelho + reserva = Físico. Kit: None (não mexe)."""
        return None if self.fisico is None else self.fisico - self.publicar

    def texto(self) -> str:
        """Como fica guardado no Redis: disponível|físico|reservado|ativo (1 ou 0)."""
        campos = (self.disponivel, self.fisico, self.reservado, int(self.ativo))
        return "|".join("" if v is None else str(v) for v in campos)

    @staticmethod
    def de_texto(bruto: Any) -> Numero | None:
        """None para o que não dá para ler. Sem o quarto campo (número guardado pela versão
        anterior, durante um deploy) o produto conta como ativo."""
        try:
            d, f, r, *resto = str(bruto).split("|")
            if len(resto) > 1 or (resto and resto[0] not in ("0", "1")):
                return None
            return Numero(
                int(d),
                int(f) if f else None,
                int(r) if r else None,
                not resto or resto[0] == "1",
            )
        except (TypeError, ValueError):
            return None


class Saldos:
    """Os números de uma leitura, casados como a prévia: id do Bling primeiro, depois o código."""

    def __init__(self, por_sku: dict[str, Numero], por_bling: dict[str, Numero]) -> None:
        self.por_sku = por_sku
        self.por_bling = por_bling

    def __bool__(self) -> bool:
        return bool(self.por_sku)

    def __len__(self) -> int:
        return len(self.por_sku)

    def de(self, sku: str | None, bling_id: Any = None) -> Numero | None:
        if bling_id:
            achado = self.por_bling.get(str(bling_id))
            if achado is not None:
                return achado
        return self.por_sku.get((sku or "").strip().lower()) if sku else None


VAZIO = Saldos({}, {})


def _erp() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=get_settings().erp_interno_url,
        timeout=20,
        transport=_TRANSPORTE_ERP,
        headers={
            "X-ERP-Local": "1",
            "X-ERP-Role": "admin",
            "X-ERP-Actor": "saldo das lojas",  # só letras simples
        },
    )


def _inteiro(valor: Any) -> int | None:
    if isinstance(valor, bool) or not isinstance(valor, int | float):
        return None
    return int(valor)


async def ler_erp() -> dict | None:
    """A leitura do ERP (a chave e os saldos). None: sem resposta ou resposta que não dá para ler
    — quem chama não mexe em nada com uma leitura pela metade."""
    try:
        async with _erp() as erp:
            r = await erp.get(ROTA)
    except httpx.HTTPError as exc:
        logger.warning("saldo_lojas_erp_sem_resposta", erro=type(exc).__name__)
        return None
    if r.status_code != 200:
        logger.warning("saldo_lojas_erp_resposta", status=r.status_code)
        return None
    try:
        corpo = r.json()
    except ValueError:
        return None
    if not isinstance(corpo, dict) or not isinstance(corpo.get("saldos"), dict):
        return None
    return corpo


def saldos_da_leitura(corpo: dict) -> Saldos:
    """Só o que veio inteiro: código sem Disponível numérico fica de fora (segue o Bling)."""
    por_sku: dict[str, Numero] = {}
    por_bling: dict[str, Numero] = {}
    for sku, item in corpo["saldos"].items():
        if not isinstance(sku, str) or not sku or not isinstance(item, dict):
            continue
        disponivel = _inteiro(item.get("disponivel"))
        if disponivel is None:
            continue
        numero = Numero(
            disponivel,
            _inteiro(item.get("fisico")),
            _inteiro(item.get("reservado")),
            item.get("ativo") is not False,
        )
        por_sku[sku.lower()] = numero
        if item.get("bling_id"):
            por_bling[str(item["bling_id"])] = numero
    return Saldos(por_sku, por_bling)


async def _guardar(saldos: Saldos) -> None:
    """Troca os números guardados de uma vez (vazio = apaga: a chave não vale)."""
    from app.redis_client import redis

    async with redis.pipeline(transaction=True) as pipe:
        pipe.delete(POR_SKU, POR_BLING)
        if saldos.por_sku:
            pipe.hset(POR_SKU, mapping={k: v.texto() for k, v in saldos.por_sku.items()})
            pipe.expire(POR_SKU, VALIDADE_S)
        if saldos.por_bling:
            pipe.hset(POR_BLING, mapping={k: v.texto() for k, v in saldos.por_bling.items()})
            pipe.expire(POR_BLING, VALIDADE_S)
        await pipe.execute()


async def numero(sku: str | None, bling_id: Any = None) -> Numero | None:
    """O número do ERP para este produto, ou None para seguir com o do Bling (chave que não vale,
    código de que o ERP não sabe o saldo, Redis fora)."""
    from app.redis_client import redis

    try:
        if bling_id:
            achado = Numero.de_texto(await redis.hget(POR_BLING, str(bling_id)))
            if achado is not None:
                return achado
        chave = (sku or "").strip().lower()
        return Numero.de_texto(await redis.hget(POR_SKU, chave)) if chave else None
    except RedisError as exc:
        logger.warning("saldo_lojas_erp_sem_redis", erro=type(exc).__name__)
        return None


async def todos() -> Saldos:
    """Todos os números guardados de uma vez (para quem acerta muitos produtos na mesma passada).
    Vazio = a chave não vale: segue o Bling."""
    from app.redis_client import redis

    try:
        por_sku = await redis.hgetall(POR_SKU)
        por_bling = await redis.hgetall(POR_BLING) if por_sku else {}
    except RedisError as exc:
        logger.warning("saldo_lojas_erp_sem_redis", erro=type(exc).__name__)
        return VAZIO

    def lidos(mapa: dict) -> dict[str, Numero]:
        return {k: n for k, v in mapa.items() if (n := Numero.de_texto(v)) is not None}

    return Saldos(lidos(por_sku), lidos(por_bling))


def propaga(anterior: int, novo: int) -> bool:
    """A regra do aviso de estoque do Bling (routers/webhooks), para a mudança vinda do ERP: zerou
    ou subiu vai à loja na hora; desceu só vai com saldo baixo; igual não vai."""
    if novo == anterior:
        return False
    if novo == 0 or novo > anterior:
        return True
    return novo <= LIMITE_VENDA


def _urgencia(mudanca: tuple) -> tuple[int, int]:
    """Zerados primeiro, depois as vendas de saldo baixo, depois as reposições."""
    _linha, anterior, novo, _reserva = mudanca
    return (0 if novo == 0 else 1 if novo < anterior else 2, novo)


async def _mandar_as_lojas(session: AsyncSession, linha: Any, anterior: int, novo: int) -> bool:
    """O mesmo envio do aviso do Bling: um job SYNC_PRODUCT na fila de sync. Produto sem anúncio
    vivo fora do Bling não tem o que mandar."""
    from app.worker_pool import get_arq_sync_pool

    vinculos = (
        await session.execute(
            select(ProductLink.id, ProductLink.platform).where(
                ProductLink.product_id == linha.id,
                ProductLink.last_sync_status != LinkSyncStatus.FATAL,
                ProductLink.morto_desde.is_(None),
            )
        )
    ).all()
    if not any(v.platform != IntegrationPlatform.BLING for v in vinculos):
        return False
    link_ids = [str(v.id) for v in vinculos]
    job = BackgroundJob(
        type=BackgroundJobType.SYNC_PRODUCT,
        status=BackgroundJobStatus.PENDING,
        created_by=linha.user_id,
        total=len(link_ids),
        payload={
            "trigger": "saldo_erp",
            "product_id": str(linha.id),
            "link_ids": link_ids,
            "stock": novo,
            "anterior": anterior,
        },
    )
    session.add(job)
    await session.flush()
    pool = await get_arq_sync_pool()
    arq = await pool.enqueue_job(
        "sync_product_run", str(job.id), str(linha.user_id), str(linha.id), link_ids
    )
    if arq is not None:
        job.arq_job_id = arq.job_id
    return True


async def rodada(session: AsyncSession) -> dict[str, Any]:
    """Uma passada do worker. Devolve o resumo (vai para o log quando algo mudou)."""
    corpo = await ler_erp()
    if corpo is None:
        # Não apaga: os números guardados valem até vencer (o ERP reinicia em menos de 5 min).
        return {"erp": "sem resposta"}
    if not corpo.get("valendo"):
        await _guardar(VAZIO)
        return {"valendo": False, "chave": corpo.get("chave")}
    saldos = saldos_da_leitura(corpo)
    await _guardar(saldos)
    linhas = (
        await session.execute(
            select(
                Product.id,
                Product.user_id,
                Product.sku,
                Product.bling_product_id,
                Product.stock,
                Product.reserved_stock,
            ).where(Product.situacao.is_distinct_from("E"))
        )
    ).all()
    mudou, so_reserva = [], []
    for linha in linhas:
        n = saldos.de(linha.sku, linha.bling_product_id)
        if n is None:
            continue
        anterior, novo = int(linha.stock or 0), n.publicar
        reserva = n.reserva_do_espelho
        if novo != anterior:
            mudou.append((linha, anterior, novo, reserva))
        elif reserva is not None and reserva != int(linha.reserved_stock or 0):
            so_reserva.append((linha, reserva))
    mudou.sort(key=_urgencia)
    enviados = adiados = sem_anuncio = ficou = 0
    for linha, anterior, novo, reserva in mudou:
        vai = propaga(anterior, novo)
        if vai and enviados >= MAX_POR_RODADA:
            ficou += 1  # o espelho fica como está: a rodada seguinte vê a mesma mudança
            continue
        valores: dict[str, int] = {"stock": novo}
        if reserva is not None:
            valores["reserved_stock"] = reserva
        await session.execute(update(Product).where(Product.id == linha.id).values(**valores))
        if not vai:
            adiados += 1
        elif await _mandar_as_lojas(session, linha, anterior, novo):
            enviados += 1
        else:
            sem_anuncio += 1
    for linha, reserva in so_reserva:
        await session.execute(
            update(Product).where(Product.id == linha.id).values(reserved_stock=reserva)
        )
    await session.commit()
    return {
        "valendo": True,
        "codigos": len(saldos),
        "mudaram": len(mudou),
        "enviados": enviados,
        "adiados": adiados,
        "sem_anuncio": sem_anuncio,
        "para_a_proxima": ficou,
        "so_reserva": len(so_reserva),
    }
