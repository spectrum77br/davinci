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

ESTOQUE DE VENDA (M-705, 10/12/2026; pedido do dono: "O estoque de vendas deve ser a soma de todos
os estoques"). A chave do ERP vira "Estoque de venda", com três posições (erp_local/saldo_lojas):

  * Desligado (a de fábrica): tudo como antes da M-705, letra por letra — o ERP manda os saldos
    vazios, nada é guardado e o número segue o do Bling.
  * Observar: tudo como em Desligado e, além disso, a rodada guarda, por anúncio, o que mandaria e
    a hora (`MANDARIA`, no Redis, sem prazo; não é a stock_publish_preview). Nada vai à loja.
  * Ligado: o número de cada código fica guardado sem prazo (o espelho products.stock passa ao
    Disponível do próprio código, como a chave "valendo" de 07/12) e todo anúncio do produto
    recebe o Estoque de venda do número (a soma do Disponível de todos os registros,
    erp_local/estoque_venda), pelo ponto único (estoque_familia.saldo_publicavel →
    `venda_do_anuncio`). Regra nova (10/12, produto sem tag): o anúncio acha o NÚMERO tirando a tag
    do código (dg054 e dg054.ci → dg054; `Saldos.alvo`, `POR_NUMERO`), não pelo código exato; o
    código com tag inativo ou excluído no Estoque não zera o anúncio (soma dos outros registros).
    Toda diferença vai à loja (não só a que subiu, zerou ou ficou com 5 ou menos): a rodada
    compara, por produto, o número com o último que mandou (`ENVIADO`) e enfileira o envio de quem
    mudou, 200 por rodada, zerados primeiro. Nenhum registro do número no Estoque: não envia (fica
    o último).
    11/12/2026 (Marco: "fazer o anúncio receber saldo"): o VÍNCULO NOVO (Vincular, Atualizar por
    conta, a varredura das 10h) nasce com o número que a loja mostrava e só receberia o Estoque de
    venda quando o número do produto mudasse ou na sincronização das 03:00 — por isso o vendedor
    clicava Sincronizar logo depois do Vincular. A rodada manda a ele o número do produto, uma vez
    (`_primeiro_envio`): só ao vínculo criado nas últimas 24 h cujo número difere do que
    receberia, só a ele (e ao vínculo do Bling do produto, como o vínculo manual faz).
  * Observar e Ligado só valem com a reserva e o Físico pelos pedidos ligados: o ERP diz a posição
    que vale (`efetivo`); com um motor parado tudo age como Desligado e avisa no sino.
  * Leitura incompleta (`Leitura.completa`): ERP sem resposta, leitura com erro, sem códigos, ou com
    menos códigos que a última completa (queda acima de `QUEDA_MAXIMA`, 1%): nada é enviado nem
    anotado, fica o último número (em Ligado nunca volta ao Bling) e o sino avisa, no máximo um
    por hora: "Estoque de venda: leitura incompleta, N de M produtos. Nada foi enviado."
  * Saindo de Ligado (para Desligado ou Observar, pela chave ou por um motor parado): o número de
    hoje é reenviado a todos os anúncios, sem esperar mudar, 200 produtos por rodada (em até 15
    min), começando pelos que estavam com 0 (`REENVIO`).
`ler_saldos` é a leitura que a Prioridade, o Flex e a trava da NF usam (M-706 a M-708): uma por
volta, com a mesma trava de leitura incompleta.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

import httpx
import structlog
from redis.exceptions import RedisError
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.erp_local.numero import numero as _numero_sem_tag
from app.erp_local.numero import tags_da_lista
from app.models import (
    AlertSeverity,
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
# Regra nova (10/12): {número: Estoque de venda} e a lista de Tag de envio da leitura — o anúncio
# acha o NÚMERO tirando a tag do código (dg054 e dg054.ci → dg054), não pelo código exato.
POR_NUMERO = "saldo_lojas:erp:numero"
TAGS = "saldo_lojas:erp:tags"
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

# M-705: as três posições da chave "Estoque de venda" (os valores gravados no ERP).
DESLIGADO, OBSERVAR, LIGADO = "desligada", "observar", "ligada"
POSICOES = (DESLIGADO, OBSERVAR, LIGADO)
# A posição que valeu na última leitura (sem prazo: com o ERP fora, fica a última).
ESTADO = "saldo_lojas:erp:estado"
# Quantos códigos veio na última leitura completa: a régua da leitura incompleta.
CONTAGEM = "saldo_lojas:erp:contagem"
# Ligado: {id do produto: o número que a rodada mandou aos anúncios dele}.
ENVIADO = "saldo_lojas:erp:venda"
# Saindo de Ligado: os produtos que ainda vão receber o número de hoje (zset: 0 = estava com 0).
REENVIO = "saldo_lojas:erp:reenvio"
# Observar: {id do vínculo: "mandaria|hora"}.
MANDARIA = "saldo_lojas:erp:mandaria"
MANDARIA_LIDA = "saldo_lojas:erp:mandaria:lida_em"
# Leitura com menos códigos que a última completa, além disto, é incompleta.
QUEDA_MAXIMA = 0.01
# Saindo de Ligado: produtos reenviados por rodada (a rodada é a cada minuto: ~1.800 em 9 min).
REENVIO_POR_RODADA = 200
# Ligado: os vínculos novos que já tiveram o primeiro envio pedido (zset: id do vínculo → hora).
NOVO = "saldo_lojas:erp:novo"
# O vínculo é "novo" por este tempo; depois disso segue a regra de todos (o número mudou).
NOVO_JANELA_S = 24 * 3600
# Produtos com vínculo novo atendidos por rodada.
NOVO_POR_RODADA = 200


@dataclass(frozen=True)
class Numero:
    """O saldo de um código no ERP e se ele está ativo lá. Kit não tem Físico nem Reservado
    próprios (None). Inativo ou excluído no ERP: `ativo` False e o Disponível já vem 0."""

    disponivel: int
    fisico: int | None = None
    reservado: int | None = None
    ativo: bool = True
    # M-705: o Estoque de venda do número deste código (a soma dos registros, sem piso; também
    # com este código inativo ou excluído). None: leitura de antes da M-705.
    venda: int | None = None

    @property
    def alvo(self) -> int | None:
        """M-705, Ligado: o que todo anúncio deste código recebe (antes do estoque virtual): o
        Estoque de venda do número com piso 0 no total. Regra nova (10/12): o código com tag
        inativo ou excluído no Estoque NÃO zera o anúncio — vale a soma dos outros registros do
        número. None = não sabe (fica o último)."""
        return alvo_da_soma(self.venda)

    @property
    def publicar(self) -> int:
        """O que vai ao espelho e às lojas: nunca negativo (o Reservado pode passar do Físico)."""
        return max(0, self.disponivel)

    @property
    def reserva_do_espelho(self) -> int | None:
        """`products.reserved_stock`: espelho + reserva = Físico. Kit: None (não mexe)."""
        return None if self.fisico is None else self.fisico - self.publicar

    def texto(self) -> str:
        """Como fica guardado no Redis: disponível|físico|reservado|ativo (1 ou 0), e |venda com o
        Estoque de venda (M-705)."""
        campos = (self.disponivel, self.fisico, self.reservado, int(self.ativo))
        texto = "|".join("" if v is None else str(v) for v in campos)
        return texto if self.venda is None else f"{texto}|{self.venda}"

    @staticmethod
    def de_texto(bruto: Any) -> Numero | None:
        """None para o que não dá para ler. Sem o quarto campo (número guardado pela versão
        anterior, durante um deploy) o produto conta como ativo; sem o quinto, sem venda."""
        try:
            d, f, r, *resto = str(bruto).split("|")
            if len(resto) > 2 or (resto and resto[0] not in ("0", "1")):
                return None
            return Numero(
                int(d),
                int(f) if f else None,
                int(r) if r else None,
                not resto or resto[0] == "1",
                int(resto[1]) if len(resto) == 2 and resto[1] != "" else None,
            )
        except (TypeError, ValueError):
            return None


def alvo_da_soma(venda: int | None) -> int | None:
    """A soma do número com o piso 0 do total (None = não sabe)."""
    return None if venda is None else max(0, venda)


def numero_do_codigo(sku: str | None, tags: tuple[str, ...]) -> str:
    """O número do produto (erp_local/numero, M-359): o código sem a Tag de envio de cada peça, em
    minúsculas (dg054.ci → dg054; dg054 e b030.18 ficam como estão). Sem lista: o código."""
    return _numero_sem_tag(sku, tags)


class Saldos:
    """Os números de uma leitura, casados como a prévia: id do Bling primeiro, depois o código.
    Regra nova (10/12): `por_numero` ({número: Estoque de venda}) e `tags` (a lista de Tag de
    envio da leitura) — o anúncio sem código igual no Estoque acha o número tirando a tag."""

    def __init__(
        self,
        por_sku: dict[str, Numero],
        por_bling: dict[str, Numero],
        por_numero: dict[str, int] | None = None,
        tags: tuple[str, ...] = (),
    ) -> None:
        self.por_sku = por_sku
        self.por_bling = por_bling
        self.por_numero = por_numero or {}
        self.tags = tuple(tags)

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

    def alvo(self, sku: str | None, bling_id: Any = None) -> int | None:
        """M-705, Ligado: o que todo anúncio deste produto recebe (antes do estoque virtual). O
        código igual no Estoque (pelo id do Bling, depois pelo código) dá o número dele; senão o
        NÚMERO do código, tirando a tag (dg054 → a soma de dg054.ci, dg054.sp…). None = nenhum
        registro do número no Estoque."""
        n = self.de(sku, bling_id)
        if n is not None and n.venda is not None:
            return n.alvo
        if not sku:
            return None
        return alvo_da_soma(self.por_numero.get(numero_do_codigo(sku, self.tags)))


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
            _inteiro(item.get("venda")),
        )
        por_sku[sku.lower()] = numero
        if item.get("bling_id"):
            por_bling[str(item["bling_id"])] = numero
    return Saldos(por_sku, por_bling, *_numeros_da_leitura(corpo))


def _numeros_da_leitura(corpo: dict) -> tuple[dict[str, int], tuple[str, ...]]:
    """({número: Estoque de venda}, a lista de Tag de envio) da leitura. ERP de antes: vazios."""
    por_numero: dict[str, int] = {}
    brutos = corpo.get("numeros")
    for n, venda in (brutos.items() if isinstance(brutos, dict) else ()):
        valor = _inteiro(venda)
        if isinstance(n, str) and n and valor is not None:
            por_numero[n.strip().lower()] = valor
    lista = corpo.get("tags")
    nomes = [t for t in lista if isinstance(t, str)] if isinstance(lista, list) else []
    return por_numero, tags_da_lista(",".join(nomes))


async def _guardar(saldos: Saldos, *, prazo: int | None = VALIDADE_S) -> None:
    """Troca os números guardados de uma vez (vazio = apaga: a chave não vale). `prazo` None
    (Ligado, M-705): sem validade — com o ERP fora fica o último número, nunca o do Bling."""
    from app.redis_client import redis

    async with redis.pipeline(transaction=True) as pipe:
        pipe.delete(POR_SKU, POR_BLING, POR_NUMERO, TAGS)
        if saldos.por_sku:
            pipe.hset(POR_SKU, mapping={k: v.texto() for k, v in saldos.por_sku.items()})
            if prazo is not None:
                pipe.expire(POR_SKU, prazo)
        if saldos.por_bling:
            pipe.hset(POR_BLING, mapping={k: v.texto() for k, v in saldos.por_bling.items()})
            if prazo is not None:
                pipe.expire(POR_BLING, prazo)
        if saldos.por_numero:
            pipe.hset(POR_NUMERO, mapping={k: str(v) for k, v in saldos.por_numero.items()})
            pipe.set(TAGS, ",".join(saldos.tags))
            if prazo is not None:
                pipe.expire(POR_NUMERO, prazo)
                pipe.expire(TAGS, prazo)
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


async def alvo_do_produto(sku: str | None, bling_id: Any = None) -> int | None:
    """M-705, Ligado: o Estoque de venda guardado para os anúncios deste produto (`Saldos.alvo`,
    lido do Redis): o código igual no Estoque e, sem ele, o NÚMERO tirando a tag. None = nenhum
    registro do número."""
    from app.redis_client import redis

    n = await numero(sku, bling_id)
    if n is not None and n.venda is not None:
        return n.alvo
    if not sku:
        return None
    try:
        tags = tags_da_lista(_texto(await redis.get(TAGS)))
        bruto = await redis.hget(POR_NUMERO, numero_do_codigo(sku, tags))
    except RedisError as exc:
        logger.warning("saldo_lojas_erp_sem_redis", erro=type(exc).__name__)
        return None
    try:
        return alvo_da_soma(int(bruto)) if bruto not in (None, b"", "") else None
    except (TypeError, ValueError):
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


@dataclass
class _Envio:
    """Um envio às lojas gravado na sessão (BackgroundJob) que só entra na fila do arq depois do
    commit (`_enfileirar`)."""

    job: BackgroundJob
    produto: str
    user_id: str
    link_ids: list[str]


async def _mandar_as_lojas(
    session: AsyncSession,
    linha: Any,
    anterior: int | None,
    novo: int,
    gatilho: str = "saldo_erp",
    *,
    so: set[Any] | None = None,
    envios: list[_Envio],
) -> bool:
    """O mesmo envio do aviso do Bling: um job SYNC_PRODUCT na fila de sync. Produto sem anúncio
    vivo fora do Bling não tem o que mandar. `so` = só estes anúncios (ids de vínculo) e o
    vínculo do Bling do produto, como o envio do vínculo manual.

    11/12/2026 (perda de envios): aqui o job só é GRAVADO na sessão e vai para `envios`; quem chama
    faz o commit e depois `_enfileirar`. Antes o job ia para a fila do arq antes do commit e o
    worker_sync às vezes o pegava antes de ele existir no banco (`sync_product_run_missing`): o
    envio se perdia e o produto ficava marcado como enviado (115 de 1435 em 11/12)."""
    vinculos = (
        await session.execute(
            select(ProductLink.id, ProductLink.platform).where(
                ProductLink.product_id == linha.id,
                ProductLink.last_sync_status != LinkSyncStatus.FATAL,
                ProductLink.morto_desde.is_(None),
            )
        )
    ).all()
    if so is not None:
        vinculos = [v for v in vinculos if v.platform == IntegrationPlatform.BLING or v.id in so]
    if not any(v.platform != IntegrationPlatform.BLING for v in vinculos):
        return False
    link_ids = [str(v.id) for v in vinculos]
    job = BackgroundJob(
        type=BackgroundJobType.SYNC_PRODUCT,
        status=BackgroundJobStatus.PENDING,
        created_by=linha.user_id,
        total=len(link_ids),
        payload={
            "trigger": gatilho,
            "product_id": str(linha.id),
            "link_ids": link_ids,
            "stock": novo,
            "anterior": anterior,
        },
    )
    session.add(job)
    await session.flush()
    envios.append(_Envio(job, str(linha.id), str(linha.user_id), link_ids))
    return True


ERRO_FILA = "não entrou na fila de envio às lojas (vai de novo na próxima rodada)"


async def _enfileirar(session: AsyncSession, envios: list[_Envio]) -> set[str]:
    """Depois do commit que gravou os jobs: põe cada um na fila do arq (o worker_sync já acha o
    job no banco). Devolve os ids dos produtos cujo envio NÃO entrou na fila: o job fica FAILED,
    o produto não é marcado como enviado (vai de novo na rodada seguinte) e o sino avisa."""
    if not envios:
        return set()
    from app.worker_pool import get_arq_sync_pool

    perdidos: set[str] = set()
    try:
        pool = await get_arq_sync_pool()
    except Exception as exc:  # noqa: BLE001 — sem a fila, nenhum envio entrou
        logger.warning("estoque_venda_fila_fora", erro=str(exc)[:200], envios=len(envios))
        pool = None
    for envio in envios:
        arq = None
        if pool is not None:
            try:
                arq = await pool.enqueue_job(
                    "sync_product_run",
                    str(envio.job.id),
                    envio.user_id,
                    envio.produto,
                    envio.link_ids,
                )
            except Exception as exc:  # noqa: BLE001 — um envio que falhou não para os outros
                logger.warning(
                    "estoque_venda_envio_fora_da_fila", produto=envio.produto, erro=str(exc)[:200]
                )
        if arq is None:
            perdidos.add(envio.produto)
            envio.job.status = BackgroundJobStatus.FAILED
            envio.job.error = ERRO_FILA
            envio.job.finished_at = datetime.now(UTC)
        else:
            envio.job.arq_job_id = arq.job_id
    await session.commit()
    if perdidos:
        logger.warning("estoque_venda_envios_perdidos", perdidos=len(perdidos), total=len(envios))
        texto = (
            f"Estoque de venda: {len(perdidos)} de {len(envios)} envios às lojas não entraram "
            "na fila. Eles vão de novo na próxima rodada."
        )
        await _avisar(texto, texto, "estoque_venda_envios_perdidos")
    return perdidos


# --------------------------------------------------------------------------- Estoque de venda


class SemRegistroNoEstoqueError(Exception):
    """M-705, Ligado: o código do anúncio não tem registro no Estoque (ou o ERP não sabe o saldo
    do número dele): o anúncio não recebe nada e fica com o último número enviado."""


def _texto(bruto: Any) -> str:
    return (bruto.decode() if isinstance(bruto, bytes) else str(bruto or "")).strip().lower()


async def estado() -> str:
    """A posição do Estoque de venda que valeu na última leitura completa do ERP (Redis, sem
    prazo). Nunca lida ou sem Redis: Desligado."""
    from app.redis_client import redis

    try:
        lido = _texto(await redis.get(ESTADO))
    except (RedisError, OSError, RuntimeError) as exc:
        # RuntimeError: o cliente do Redis é de outro laço (asyncio.run fora do app). Sem ler a
        # chave, Desligado — o número de sempre.
        logger.warning("saldo_lojas_erp_sem_redis", erro=type(exc).__name__)
        return DESLIGADO
    return lido if lido in POSICOES else DESLIGADO


async def ligado() -> bool:
    return await estado() == LIGADO


async def venda_do_anuncio(product: Any) -> int | None:
    """M-705: o número que TODO anúncio deste produto recebe com o Estoque de venda em Ligado
    (antes do estoque virtual, que continua por cima: o menor dos dois). None = a chave não está em
    Ligado: o número de sempre (soma por família etc.), letra por letra.

    Ligado: o Estoque de venda do número (a soma de todos os registros, piso 0 no total), qualquer
    que seja o armazém do código do anúncio. Regra nova (10/12): o número sai do código tirando a
    tag (dg054 e dg054.ci → dg054), e o código com tag inativo ou excluído no Estoque não zera o
    anúncio. Excluído aqui ('E'): 0, como sempre. Nenhum registro do número no Estoque:
    SemRegistroNoEstoqueError (não envia)."""
    if await estado() != LIGADO:
        return None
    if getattr(product, "situacao", None) == "E":
        return 0
    alvo = await alvo_do_produto(
        getattr(product, "sku", None), getattr(product, "bling_product_id", None)
    )
    if alvo is None:
        raise SemRegistroNoEstoqueError(getattr(product, "sku", None) or "")
    return alvo


@dataclass(frozen=True)
class CodigoVenda:
    """Um código na leitura do Estoque de venda: o Disponível dele, o número do produto, o armazém
    (erp_local/estoque_venda.armazem_do_registro: hoje a tag do fim, enquanto existir) e o Estoque
    de venda do número."""

    sku: str
    numero: str
    armazem: str | None
    kit: bool
    ativo: bool
    disponivel: int
    venda: int


@dataclass
class Leitura:
    """Uma leitura do Estoque (M-705). `estado` = a posição que vale (com um motor parado,
    Desligado). `completa` False = a trava: ninguém decide nada com ela."""

    estado: str
    chave: str = DESLIGADO
    completa: bool = False
    motivo: str | None = None
    produtos: int = 0
    anterior: int | None = None
    em: str | None = None
    saldos: Saldos = field(default_factory=lambda: VAZIO)
    codigos: dict[str, CodigoVenda] = field(default_factory=dict)
    por_bling: dict[str, str] = field(default_factory=dict)
    # Regra nova (10/12): {número: Estoque de venda (a soma, sem piso)} e a lista de Tag de envio.
    numeros: dict[str, int] = field(default_factory=dict)
    tags: tuple[str, ...] = ()
    _indice: dict[str, list[CodigoVenda]] | None = field(default=None, repr=False, compare=False)

    def _do_numero(self) -> dict[str, list[CodigoVenda]]:
        if self._indice is None:
            indice: dict[str, list[CodigoVenda]] = {}
            for c in sorted(self.codigos.values(), key=lambda c: c.sku):
                indice.setdefault(c.numero, []).append(c)
            self._indice = indice
        return self._indice

    @property
    def ligado(self) -> bool:
        return self.estado == LIGADO

    @property
    def observar(self) -> bool:
        return self.estado == OBSERVAR

    def codigo(self, sku: str | None, bling_id: Any = None) -> CodigoVenda | None:
        """O código do ERP deste produto: pelo id do Bling, depois pelo código sem caixa."""
        if bling_id and str(bling_id) in self.por_bling:
            return self.codigos.get(self.por_bling[str(bling_id)])
        return self.codigos.get((sku or "").strip().lower()) if sku else None

    def numero_de(self, sku: str | None) -> str:
        """O número do código: o do código igual no Estoque; senão o código tirando a tag
        (dg054.ci e dg054 → dg054)."""
        c = self.codigo(sku)
        return c.numero if c is not None else numero_do_codigo(sku, self.tags)

    def venda_do_numero(self, numero: str | None) -> int | None:
        """O Estoque de venda do número (a soma do Disponível de todos os registros dele, sem
        piso); None = nenhum registro do número no Estoque ("não sei")."""
        n = (numero or "").strip().lower()
        if n in self.numeros:
            return self.numeros[n]
        # ERP de antes da soma por número: a de qualquer código do número.
        return next((c.venda for c in self._do_numero().get(n, ())), None)

    def disponivel(self, sku: str | None) -> int | None:
        """Regra nova (10/12): o Disponível do NÚMERO do código — a soma de todos os registros
        (dg054, dg054.ci, dg054.sp…), sem piso; o código sem tag acha o número sozinho. None =
        nenhum registro do número no Estoque ("não sei")."""
        if not sku:
            return None
        return self.venda_do_numero(self.numero_de(sku))

    def kit_do_numero(self, numero: str) -> bool:
        """Algum registro do número é kit."""
        return any(c.kit for c in self.do_numero(numero))

    def do_numero(self, numero: str) -> list[CodigoVenda]:
        """Os códigos do número no Estoque (com e sem tag), em ordem."""
        return list(self._do_numero().get((numero or "").strip().lower(), ()))

    def no_armazem(self, numero: str, armazem: str) -> CodigoVenda | None:
        """O código do número neste armazém (dg054 + .sp → dg054.sp), ou None."""
        alvo = (armazem or "").strip().lower()
        return next((c for c in self.do_numero(numero) if c.armazem == alvo), None)


def _posicao(corpo: dict) -> tuple[str, str]:
    """(a chave gravada, a posição que vale). ERP de antes da M-705: só `valendo`."""
    chave = _texto(corpo.get("chave"))
    chave = chave if chave in POSICOES else DESLIGADO
    if "efetivo" in corpo:
        efetivo = _texto(corpo.get("efetivo"))
        return chave, efetivo if efetivo in POSICOES else DESLIGADO
    return chave, LIGADO if corpo.get("valendo") is True else DESLIGADO


def _codigos_da_leitura(corpo: dict) -> tuple[dict[str, CodigoVenda], dict[str, str]]:
    codigos: dict[str, CodigoVenda] = {}
    por_bling: dict[str, str] = {}
    for sku, item in (corpo.get("saldos") or {}).items():
        if not isinstance(sku, str) or not sku or not isinstance(item, dict):
            continue
        disponivel, venda = _inteiro(item.get("disponivel")), _inteiro(item.get("venda"))
        if disponivel is None or venda is None or not isinstance(item.get("numero"), str):
            continue
        chave = sku.lower()
        armazem = item.get("armazem")
        codigos[chave] = CodigoVenda(
            sku=chave,
            numero=item["numero"].lower(),
            armazem=armazem.lower() if isinstance(armazem, str) else None,
            kit=item.get("kit") is True,
            ativo=item.get("ativo") is not False,
            disponivel=disponivel,
            venda=venda,
        )
        if item.get("bling_id"):
            por_bling[str(item["bling_id"])] = chave
    return codigos, por_bling


async def _contagem_anterior() -> int | None:
    from app.redis_client import redis

    try:
        bruto = await redis.get(CONTAGEM)
        return int(bruto) if bruto else None
    except (RedisError, ValueError):
        return None


def montar_leitura(corpo: dict | None, anterior: int | None, guardado: str = DESLIGADO) -> Leitura:
    """A leitura e a trava. PURA. Sem resposta: incompleta, na posição que valeu por último."""
    if corpo is None:
        return Leitura(estado=guardado, chave=guardado, motivo="sem resposta", anterior=anterior)
    chave, efetivo = _posicao(corpo)
    leitura = Leitura(estado=efetivo, chave=chave, anterior=anterior, em=corpo.get("em"))
    if efetivo == DESLIGADO:
        leitura.completa = True
        return leitura
    if corpo.get("erro"):
        leitura.motivo = f"erro {corpo.get('erro')}"
        return leitura
    leitura.saldos = saldos_da_leitura(corpo)
    leitura.codigos, leitura.por_bling = _codigos_da_leitura(corpo)
    leitura.numeros, leitura.tags = leitura.saldos.por_numero, leitura.saldos.tags
    vieram = _inteiro(corpo.get("produtos"))
    leitura.produtos = len(leitura.codigos) if vieram is None else min(vieram, len(leitura.codigos))
    if leitura.produtos == 0:
        leitura.motivo = "nenhum produto"
    elif anterior and leitura.produtos < anterior * (1 - QUEDA_MAXIMA):
        leitura.motivo = "menos produtos"
    else:
        leitura.completa = True
    return leitura


# M-706/M-707 (11/12/2026): a trava das regras novas da Prioridade e do Flex (config
# `estoque_venda_prioridade_flex`). O Estoque de venda já estava Ligado quando as duas foram
# publicadas: elas só valem com esta chave também ligada.
REGRAS_DESLIGADO, REGRAS_OBSERVAR, REGRAS_LIGADO = "desligado", "observar", "ligado"


def chave_regras() -> str:
    """A chave das regras novas (M-706/M-707): "desligado" (o padrão e qualquer valor errado),
    "observar" ou "ligado"."""
    valor = (getattr(get_settings(), "estoque_venda_prioridade_flex", "") or "").strip().lower()
    return valor if valor in (REGRAS_OBSERVAR, REGRAS_LIGADO) else REGRAS_DESLIGADO


def com_regras(posicao: str) -> str:
    """A posição do Estoque de venda que vale para a Prioridade e o Flex (M-706/M-707): a do ERP
    limitada pela chave das regras novas. Desligada: Desligado (tudo como antes). Observar: no
    máximo Observar (só anotam). Ligada: a do ERP."""
    chave = chave_regras()
    if chave == REGRAS_DESLIGADO or posicao not in (OBSERVAR, LIGADO):
        return DESLIGADO
    if chave == REGRAS_OBSERVAR:
        return OBSERVAR
    return posicao


async def estado_regras() -> str:
    """`estado()` para a Prioridade e o Flex (M-706/M-707): limitada pela chave das regras. Com a
    chave desligada, nem lê o Redis."""
    if chave_regras() == REGRAS_DESLIGADO:
        return DESLIGADO
    return com_regras(await estado())


def leitura_com_regras(leitura: Leitura) -> Leitura:
    """A leitura com a posição limitada pela chave das regras (para a Prioridade e o Flex; a
    trava da NF, M-708, segue com a leitura como veio)."""
    posicao = com_regras(leitura.estado)
    return leitura if posicao == leitura.estado else replace(leitura, estado=posicao)


async def ler_saldos_regras() -> Leitura:
    """`ler_saldos()` para a Prioridade e o Flex (M-706/M-707). Com a chave das regras
    desligada, nem lê o ERP: uma leitura vazia em Desligado."""
    if chave_regras() == REGRAS_DESLIGADO:
        return Leitura(estado=DESLIGADO, motivo="regras novas desligadas")
    return leitura_com_regras(await ler_saldos())


# M-1110 (18/12/2026): o Flex com chave própria (config `flex_pelo_estoque`, FLEX_PELO_ESTOQUE,
# nasce LIGADA). Ligada, o Flex usa a posição do Estoque de venda como o ERP diz, sem a trava das
# regras novas — que segue valendo para a Prioridade, o brinde e a Troca do Atendimento.
# Desligada, o Flex volta a passar pela trava (`com_regras`), como antes.


def flex_pelo_estoque() -> bool:
    """A chave do Flex pelo Estoque (M-1110) está ligada?"""
    return bool(getattr(get_settings(), "flex_pelo_estoque", False))


def posicao_flex(posicao: str) -> str:
    """A posição do Estoque de venda que vale para o Flex: com a chave dele ligada, a do ERP; sem
    ela, a limitada pela chave das regras novas (`com_regras`)."""
    if flex_pelo_estoque():
        return posicao if posicao in (OBSERVAR, LIGADO) else DESLIGADO
    return com_regras(posicao)


async def estado_flex() -> str:
    """`estado()` para o Flex (M-1110)."""
    if flex_pelo_estoque():
        return posicao_flex(await estado())
    return await estado_regras()


def leitura_flex(leitura: Leitura) -> Leitura:
    """A leitura com a posição que vale para o Flex (M-1110)."""
    posicao = posicao_flex(leitura.estado)
    return leitura if posicao == leitura.estado else replace(leitura, estado=posicao)


async def ler_saldos_flex() -> Leitura:
    """`ler_saldos()` para o Flex (M-1110): com a chave dele ligada, a leitura como veio do ERP;
    sem ela, a das regras novas (`ler_saldos_regras`)."""
    if flex_pelo_estoque():
        return leitura_flex(await ler_saldos())
    return await ler_saldos_regras()


async def ler_saldos() -> Leitura:
    """A leitura do Estoque de venda (M-705) para quem decide pelo Estoque (Prioridade, Flex,
    trava da NF): uma por volta, fresca do ERP, com a trava de leitura incompleta. Não grava
    nada (quem guarda a régua da trava é a rodada de cada minuto)."""
    corpo = await ler_erp()
    return montar_leitura(corpo, await _contagem_anterior(), await estado())


async def _avisar(titulo: str, mensagem: str, chave: str) -> None:
    """Sino dos administradores, no máximo um por hora por assunto."""
    from app.services import alerts

    hora = datetime.now(UTC).strftime("%Y-%m-%dT%H")
    await alerts.avisar_administradores(
        titulo, mensagem, severity=AlertSeverity.WARNING, dedupe_key=f"{chave}:{hora}"
    )


async def _avisar_incompleta(leitura: Leitura) -> None:
    m = leitura.anterior if leitura.anterior is not None else leitura.produtos
    texto = (
        f"Estoque de venda: leitura incompleta, {leitura.produtos} de {m} produtos. "
        "Nada foi enviado."
    )
    await _avisar(texto, texto, "estoque_venda_incompleta")


async def _avisar_motores(corpo: dict) -> None:
    parados = [
        {"reserva": "reserva pelos pedidos", "fisico": "Físico pelos pedidos"}.get(k, k)
        for k, v in (corpo.get("motores") or {}).items()
        if v != "ligada"
    ]
    texto = (
        "Estoque de venda: " + " e ".join(parados or ["um motor"])
        + " parado. Tudo segue como em Desligado."
    )
    await _avisar(texto, texto, "estoque_venda_motores")


async def _vinculos_vivos(session: AsyncSession) -> dict[Any, bool]:
    """{id do produto: tem anúncio vivo fora do Bling} dos produtos com algum vínculo vivo, numa
    consulta (o mesmo filtro de `_mandar_as_lojas`)."""
    linhas = (
        await session.execute(
            select(ProductLink.product_id, ProductLink.platform).where(
                ProductLink.last_sync_status != LinkSyncStatus.FATAL,
                ProductLink.morto_desde.is_(None),
            )
        )
    ).all()
    vivos: dict[Any, bool] = {}
    for pid, plataforma in linhas:
        vivos[pid] = vivos.get(pid, False) or plataforma != IntegrationPlatform.BLING
    return vivos


async def _mudou_de_posicao(session: AsyncSession, antes: str, agora: str) -> None:
    """Grava a posição nova. Saindo de Ligado: prepara o reenvio do número de hoje a todo produto
    com anúncio (os que estavam com 0 primeiro). Entrando em Ligado: começa do zero (tudo o que
    for diferente vai)."""
    from app.redis_client import redis

    if antes == agora:
        await redis.set(ESTADO, agora)
        return
    if antes == LIGADO:
        enviado = await redis.hgetall(ENVIADO)
        vivos = await _vinculos_vivos(session)
        ids = (
            await session.execute(
                select(Product.id).where(Product.situacao.is_distinct_from("E"))
            )
        ).scalars().all()
        fila = {
            str(pid): (0 if enviado.get(str(pid)) == "0" else 1) for pid in ids if vivos.get(pid)
        }
        async with redis.pipeline(transaction=True) as pipe:
            pipe.delete(REENVIO, ENVIADO)
            if fila:
                pipe.zadd(REENVIO, fila)
            pipe.set(ESTADO, agora)
            await pipe.execute()
        logger.info("estoque_venda_saiu_de_ligado", agora=agora, reenviar=len(fila))
        return
    if agora == LIGADO:
        await redis.delete(REENVIO, ENVIADO)
    await redis.set(ESTADO, agora)
    logger.info("estoque_venda_posicao", antes=antes, agora=agora)


async def _reenviar(session: AsyncSession) -> int:
    """Saindo de Ligado: manda o número de hoje a até 200 produtos da fila (os que estavam com 0
    primeiro). Tira da fila depois que o envio entrou na fila do arq (o que não entrou fica)."""
    from app.redis_client import redis

    ids = await redis.zrange(REENVIO, 0, REENVIO_POR_RODADA - 1)
    if not ids:
        return 0
    from uuid import UUID

    linhas = (
        await session.execute(
            select(Product.id, Product.user_id, Product.stock).where(
                Product.id.in_([UUID(i) for i in ids])
            )
        )
    ).all()
    enviados = 0
    envios: list[_Envio] = []
    for linha in linhas:
        atual = int(linha.stock or 0)
        if await _mandar_as_lojas(
            session, linha, None, atual, "estoque_venda_desligado", envios=envios
        ):
            enviados += 1
    await session.commit()
    perdidos = await _enfileirar(session, envios)
    # O envio que não entrou na fila fica no REENVIO: vai de novo na rodada seguinte.
    tirar = [i for i in ids if i not in perdidos]
    if tirar:
        await redis.zrem(REENVIO, *tirar)
    return enviados - len(perdidos)


async def _observar(session: AsyncSession, saldos: Saldos) -> dict[str, int]:
    """Observar: o que cada anúncio vivo receberia em Ligado (com o estoque virtual por cima),
    guardado com a hora em que passou a ser esse número. Nada vai à loja e nada muda no espelho."""
    from app.redis_client import redis
    from app.services import estoque_virtual

    agora = datetime.now(UTC).isoformat(timespec="seconds")
    linhas = (
        await session.execute(
            select(
                ProductLink.id,
                ProductLink.estoque_virtual_ligado,
                ProductLink.estoque_virtual,
                Product.sku,
                Product.bling_product_id,
                Product.situacao,
            )
            .join(Product, Product.id == ProductLink.product_id)
            .where(
                ProductLink.platform != IntegrationPlatform.BLING,
                ProductLink.last_sync_status != LinkSyncStatus.FATAL,
                ProductLink.morto_desde.is_(None),
            )
        )
    ).all()
    guardado = await redis.hgetall(MANDARIA)
    novos: dict[str, str] = {}
    sem_registro = 0
    for linha in linhas:
        if linha.situacao == "E":
            alvo: int | None = 0
        else:
            alvo = saldos.alvo(linha.sku, linha.bling_product_id)
        if alvo is None:
            sem_registro += 1
            valor = "sem registro"
        else:
            valor = str(estoque_virtual.limitar(alvo, linha))
        antes = guardado.get(str(linha.id), "")
        if antes.split("|", 1)[0] != valor:
            novos[str(linha.id)] = f"{valor}|{agora}"
    async with redis.pipeline(transaction=True) as pipe:
        if novos:
            pipe.hset(MANDARIA, mapping=novos)
        pipe.set(MANDARIA_LIDA, agora)
        await pipe.execute()
    return {"anuncios": len(linhas), "mudaram": len(novos), "sem_registro": sem_registro}


async def _ja_na_loja(session: AsyncSession, alvos: dict[Any, int]) -> set[Any]:
    """Dos produtos em `alvos` ({id: Estoque de venda}), os que têm anúncio vivo fora do Bling e
    TODOS já com o número que receberiam (com o estoque virtual por cima, M-159)."""
    from app.services import estoque_virtual

    certos: dict[Any, bool] = {}
    ids = list(alvos)
    for i in range(0, len(ids), 5000):
        linhas = (
            await session.execute(
                select(
                    ProductLink.product_id,
                    ProductLink.stock,
                    ProductLink.estoque_virtual_ligado,
                    ProductLink.estoque_virtual,
                ).where(
                    ProductLink.product_id.in_(ids[i : i + 5000]),
                    ProductLink.platform != IntegrationPlatform.BLING,
                    ProductLink.last_sync_status != LinkSyncStatus.FATAL,
                    ProductLink.morto_desde.is_(None),
                )
            )
        ).all()
        for linha in linhas:
            esperado = estoque_virtual.limitar(alvos[linha.product_id], linha)
            certo = linha.stock is not None and int(linha.stock) == esperado
            certos[linha.product_id] = certos.get(linha.product_id, True) and certo
    return {pid for pid, certo in certos.items() if certo}


async def _primeiro_envio(
    session: AsyncSession,
    saldos: Saldos,
    linhas: list[Any],
    fora: set[Any],
    envios: list[_Envio],
) -> tuple[int, dict[str, list[str]]]:
    """O vínculo novo recebe o número do produto sem esperar o número mudar (ver o alto do
    arquivo). `linhas` = os produtos da rodada; `fora` = os que esta rodada já tratou (o envio
    deles leva todos os anúncios). Devolve (produtos enfileirados, {id do produto: ids de vínculo a
    marcar depois do commit}): cada vínculo é pedido uma vez; se o envio falhar, ele segue a regra
    de todos; se não entrar na fila do arq, não é marcado (vai de novo na rodada seguinte)."""
    from app.redis_client import redis
    from app.services import estoque_virtual

    agora = datetime.now(UTC)
    desde = datetime.fromtimestamp(agora.timestamp() - NOVO_JANELA_S, UTC)
    novos = (
        await session.execute(
            select(
                ProductLink.id,
                ProductLink.product_id,
                ProductLink.stock,
                ProductLink.estoque_virtual_ligado,
                ProductLink.estoque_virtual,
            ).where(
                ProductLink.created_at >= desde,
                ProductLink.platform != IntegrationPlatform.BLING,
                ProductLink.last_sync_status != LinkSyncStatus.FATAL,
                ProductLink.morto_desde.is_(None),
            )
        )
    ).all()
    await redis.zremrangebyscore(NOVO, 0, agora.timestamp() - NOVO_JANELA_S)
    if not novos:
        return 0, {}
    pedidos = set(await redis.zrange(NOVO, 0, -1))
    produtos = {linha.id: linha for linha in linhas}
    por_produto: dict[Any, tuple[int, set[Any]]] = {}
    marcar: dict[str, list[str]] = {}
    for v in novos:
        linha = produtos.get(v.product_id)
        if linha is None or str(v.id) in pedidos:
            continue
        if v.product_id in fora:
            # o envio do produto já leva este anúncio
            marcar.setdefault(str(v.product_id), []).append(str(v.id))
            continue
        alvo = saldos.alvo(linha.sku, linha.bling_product_id)
        if alvo is None:
            continue  # nenhum registro do número no Estoque: nada a mandar
        if v.stock is not None and int(v.stock) == estoque_virtual.limitar(alvo, v):
            continue  # a loja já mostra o número que receberia
        por_produto.setdefault(v.product_id, (alvo, set()))[1].add(v.id)
    enviados = 0
    for pid, (alvo, ids) in por_produto.items():
        if enviados >= NOVO_POR_RODADA:
            break  # o resto fica para a rodada seguinte (sem marca)
        if await _mandar_as_lojas(
            session, produtos[pid], None, alvo, "vinculo_novo", so=ids, envios=envios
        ):
            enviados += 1
        marcar.setdefault(str(pid), []).extend(str(i) for i in ids)
    return enviados, marcar


def _urgencia_venda(mudanca: tuple) -> tuple[int, int]:
    """Zerados primeiro, depois os que desceram, depois os que subiram (ou nunca foram)."""
    _linha, anterior, novo = mudanca
    if novo == 0:
        return (0, novo)
    return (1 if anterior is not None and novo < anterior else 2, novo)


async def _ligado(session: AsyncSession, saldos: Saldos) -> dict[str, Any]:
    """Ligado: acerta o espelho (o Disponível de cada código, como a chave de 07/12) e manda aos
    anúncios de cada produto cujo Estoque de venda mudou desde o último envio."""
    from app.redis_client import redis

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
    enviado = await redis.hgetall(ENVIADO)
    vivos = await _vinculos_vivos(session)
    espelho = 0
    fila: list[tuple[Any, int | None, int]] = []
    for linha in linhas:
        n = saldos.de(linha.sku, linha.bling_product_id)
        if n is not None:
            # O espelho é o Disponível do próprio código (só com o código igual no Estoque).
            valores: dict[str, int] = {}
            if n.publicar != int(linha.stock or 0):
                valores["stock"] = n.publicar
            reserva = n.reserva_do_espelho
            if reserva is not None and reserva != int(linha.reserved_stock or 0):
                valores["reserved_stock"] = reserva
            if valores:
                espelho += 1
                await session.execute(
                    update(Product).where(Product.id == linha.id).values(**valores)
                )
        alvo = saldos.alvo(linha.sku, linha.bling_product_id)
        if alvo is None:
            continue  # nenhum registro do número no Estoque: fica o último número
        antes = enviado.get(str(linha.id))
        anterior = int(antes) if antes not in (None, "") else None
        if anterior != alvo:
            fila.append((linha, anterior, alvo))
    marcar: dict[str, str] = {}
    # Sem marca (a primeira rodada em Ligado, ou o Redis perdeu a marca): a régua é o último número
    # que cada anúncio recebeu (product_links.stock). Todos já com o número certo: só marca.
    sem_marca = {linha.id: alvo for linha, anterior, alvo in fila if anterior is None}
    ja_na_loja = await _ja_na_loja(session, sem_marca) if sem_marca else set()
    if ja_na_loja:
        for linha, _anterior, alvo in fila:
            if linha.id in ja_na_loja:
                marcar[str(linha.id)] = str(alvo)
        fila = [m for m in fila if m[0].id not in ja_na_loja]
    mudancas = len(fila)
    fila.sort(key=_urgencia_venda)
    enviados = sem_anuncio = ficou = 0
    envios: list[_Envio] = []
    for linha, anterior, alvo in fila:
        if not vivos.get(linha.id):
            sem_anuncio += 1
            marcar[str(linha.id)] = str(alvo)
            continue
        if enviados >= MAX_POR_RODADA:
            ficou += 1  # fica para a rodada seguinte (a marca não muda)
            continue
        if await _mandar_as_lojas(session, linha, anterior, alvo, "estoque_venda", envios=envios):
            enviados += 1
        else:
            sem_anuncio += 1
        marcar[str(linha.id)] = str(alvo)
    # O vínculo novo de quem não mudou nesta rodada (quem mudou já leva todos os anúncios).
    novos, novos_por_produto = await _primeiro_envio(
        session, saldos, linhas, {m[0].id for m in fila}, envios
    )
    await session.commit()
    # Só depois do commit o job entra na fila; o que não entrou não é marcado (vai de novo).
    perdidos = await _enfileirar(session, envios)
    for pid in perdidos:
        marcar.pop(pid, None)
    novos_ids = [
        i for pid, ids in novos_por_produto.items() if pid not in perdidos for i in ids
    ]
    if marcar:
        await redis.hset(ENVIADO, mapping=marcar)
    if novos_ids:
        hora = datetime.now(UTC).timestamp()
        await redis.zadd(NOVO, dict.fromkeys(novos_ids, hora))
    return {
        "estado": LIGADO,
        "codigos": len(saldos),
        "espelho": espelho,
        "mudaram": mudancas,
        "ja_na_loja": len(ja_na_loja),
        "enviados": enviados,
        "sem_anuncio": sem_anuncio,
        "para_a_proxima": ficou,
        "novos": novos,
        "fora_da_fila": len(perdidos),
    }


async def rodada(session: AsyncSession) -> dict[str, Any]:
    """Uma passada do worker (a cada minuto). Devolve o resumo (vai para o log quando algo
    mudou)."""
    from app.redis_client import redis

    antes = await estado()
    corpo = await ler_erp()
    leitura = montar_leitura(corpo, await _contagem_anterior(), antes)
    if corpo is None:
        # Não apaga: os números guardados valem até vencer (em Ligado, sem prazo).
        if antes != DESLIGADO:
            await _avisar_incompleta(leitura)
        return {"erp": "sem resposta"}
    if leitura.chave != DESLIGADO and leitura.estado == DESLIGADO:
        await _avisar_motores(corpo)
    if leitura.estado == DESLIGADO:
        await _guardar(VAZIO)
        await _mudou_de_posicao(session, antes, DESLIGADO)
        resumo: dict[str, Any] = {"valendo": False, "chave": corpo.get("chave")}
        reenviados = await _reenviar(session)
        if reenviados:
            resumo["reenviados"] = reenviados
        return resumo
    if not leitura.completa:
        logger.warning(
            "estoque_venda_leitura_incompleta",
            motivo=leitura.motivo,
            produtos=leitura.produtos,
            anterior=leitura.anterior,
        )
        await _avisar_incompleta(leitura)
        return {"estado": leitura.estado, "incompleta": leitura.motivo}
    await redis.set(CONTAGEM, leitura.produtos)
    if posicao_flex(leitura.estado) != DESLIGADO:
        from app.services import flex_motor  # M-707 item 5: o Flex na hora, por esta mesma leitura

        # M-1110: a posição que vale para o Flex (a chave dele, ou a das regras novas).
        await flex_motor.estoque_no_minuto(leitura_flex(leitura))
    if leitura.estado == OBSERVAR:
        await _guardar(VAZIO)
        await _mudou_de_posicao(session, antes, OBSERVAR)
        resumo = {"estado": OBSERVAR, **await _observar(session, leitura.saldos)}
        reenviados = await _reenviar(session)
        if reenviados:
            resumo["reenviados"] = reenviados
        return resumo
    await _guardar(leitura.saldos, prazo=None)
    await _mudou_de_posicao(session, antes, LIGADO)
    return await _ligado(session, leitura.saldos)
