"""O CEP da ENTREGA que a loja diz × o CEP que está no Bling (dono, 30/11/2026).

O caso: pedido 311099 (Shopee 261129H3YNSY25, rastreio BR260456886286N). O
cliente mudou o endereço na Shopee DEPOIS da compra; o Bling ficou com o CEP
antigo (02730-020) e a etiqueta saiu com o novo (02849-020). A NF do Bling sai
com o endereço velho, e o Tracken — que só acha a remessa com o CEP certo —
dizia "ainda não está na transportadora" com ela lá desde as 09:48.

Três peças:

1. LER (`do_envio_ml`, `do_pedido_shopee`, `registrar`): o
   `marketplace_shipment_check` já lê, de minuto em minuto, o envio de cada
   pedido ML/Shopee em aberto (Flex e prazo de despacho). Da MESMA resposta
   sai o CEP do destinatário — nenhuma chamada a mais:
     • Mercado Livre: `GET /shipments/{id}` (o passe 2 do sweep, que já existe)
       → `receiver_address.zip_code` (formato antigo, o que o sweep recebe) ou
       `destination.shipping_address.zip_code` (formato novo, `x-format-new`);
     • Shopee: `GET /api/v2/order/get_order_detail` em lote (o mesmo
       `get_order_status_map`) com o campo opcional `recipient_address` → SÓ o
       `zipcode`. A Shopee não deixa pedir só o CEP: o cliente
       (`ShopeeClient.get_order_status_map(com_cep=True)`) tira o `zipcode` na
       hora e descarta o resto do endereço antes de devolver — nome, rua,
       telefone e CPF nunca chegam ao banco nem ao log.
   Guarda só o CEP (8 dígitos) e quando foi lido, por pedido
   (`pedido_cep_loja`), na MESMA transação em que o sweep grava o prazo de
   despacho: "tem prazo" passa a querer dizer "o CEP da loja também já foi
   lido (se a loja o deu)". CEP mascarado (a Shopee volta a esconder o
   endereço depois de PROCESSED: "*****") ou incompleto é "não sei" e nunca
   apaga um CEP bom já gravado.

2. SEGURAR A NF AUTOMÁTICA (`conferir_nf`, `avisar_segurados`): na passada do
   `nf_auto_enfileirar`, pedido cujo CEP da loja é CONHECIDO e diferente do
   CEP do Bling (`bling_orders.cep_destino`) não entra na fila da NF; sai um
   aviso no sino (um por pedido e par de CEPs). Corrigido o endereço no Bling,
   o espelho é relido (webhook de alteração do pedido) e a passada seguinte
   enfileira sozinha. CEP da loja desconhecido (não lido, Amazon, TikTok,
   conta sem API, leitura que falhou) = não segura, como antes.
   A corrida com a leitura: o pedido ML/Shopee recém-chegado ainda sem nada
   lido (sem prazo de despacho e sem CEP) espera até `espera_padrao_min()` —
   a espera PRÓPRIA da conferência do CEP (`nf_cep_loja_espera_min`, 10 min)
   ou a do tipo de envio do Flex, a maior. Própria porque a do Flex
   (`flex_config.espera_envio_min()`) vira 0 com o "pedido Flex no .sp"
   desligado na tela, e a da prioridade (`_esperando_tipo_envio`) termina
   também quando a Logística marca o Flex (sem o CEP) e não roda se o robô de
   prioridade falhar. O shipment check roda de minuto em minuto: na prática a
   espera acaba na 1ª leitura (o prazo de despacho vem junto).
   A conferência roda sobre todos os candidatos ANTES do corte das vagas do
   tick (`nf_auto_enfileirar._conferir_cep_loja`): o segurado, que pode ficar
   dias, não toma a vaga dos pedidos novos.
   Onde ver os segurados: o aviso no sino (um por pedido). A NF automática não
   marca o pedido (nem 'erro' nem 83955), então ele não aparece em lista de
   pedido parado — continua "Em aberto" no Bling até o endereço bater.

3. TRACKen (`ceps_por_numero`): a aba Flex recebe os dois CEPs; a tela busca
   primeiro com o da loja (é o da etiqueta, que a transportadora importa) e,
   não achando, com o do Bling (ver services/tracken).
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import AlertSeverity, AlertType, BlingOrder, PedidoCepLoja, StoreInfo

logger = structlog.get_logger()

# Plataformas cujo CEP da entrega o sweep lê (código de `store_info.platform`).
PLATAFORMAS_COM_CEP = ("ml", "shopee")
_SO_DIGITOS = re.compile(r"\D")


# ---- o CEP em si ---------------------------------------------------------------


def normalizar(valor: Any) -> str | None:
    """O CEP com os 8 dígitos, ou None quando não dá para confiar nele (vazio,
    mascarado com `*`, curto ou comprido demais)."""
    if valor is None or isinstance(valor, (dict, list, bool)):
        return None
    texto = str(valor).strip()
    if not texto or "*" in texto:
        return None
    digitos = _SO_DIGITOS.sub("", texto)
    return digitos if len(digitos) == 8 else None


def formatar(cep: str | None) -> str | None:
    """ "02849020" → "02849-020" (None quando não é um CEP)."""
    c = normalizar(cep)
    return f"{c[:5]}-{c[5:]}" if c else None


def do_envio_ml(envio: Mapping[str, Any] | None) -> str | None:
    """O CEP do destinatário no ENVIO do ML (`/shipments/{id}`): o formato
    antigo (`receiver_address.zip_code`, o que o sweep recebe) ou o novo
    (`destination.shipping_address.zip_code`). Só o CEP sai daqui."""
    if not isinstance(envio, Mapping):
        return None
    antigo = envio.get("receiver_address")
    if isinstance(antigo, Mapping):
        cep = normalizar(antigo.get("zip_code"))
        if cep:
            return cep
    destino = envio.get("destination")
    if isinstance(destino, Mapping):
        endereco = destino.get("shipping_address")
        if isinstance(endereco, Mapping):
            return normalizar(endereco.get("zip_code"))
    return None


def do_pedido_shopee(pedido: Mapping[str, Any] | None) -> str | None:
    """O CEP do destinatário no pedido da Shopee (`get_order_detail` com
    `recipient_address`): só o `zipcode`."""
    if not isinstance(pedido, Mapping):
        return None
    endereco = pedido.get("recipient_address")
    if not isinstance(endereco, Mapping):
        return None
    return normalizar(endereco.get("zipcode"))


# ---- gravar (marketplace_shipment_check) ------------------------------------------


@dataclass(frozen=True)
class CepLido:
    bling_id: int
    numero: str | None  # número do pedido no Bling
    cep: str  # 8 dígitos


async def registrar(session: AsyncSession, lidos: Iterable[CepLido]) -> int:
    """Upsert do CEP de cada pedido. Só escreve o que mudou (a leitura de cada
    minuto que acha o mesmo CEP não regrava a linha); `lido_em` = quando este
    CEP foi gravado. Devolve quantas linhas mudaram. Não faz commit."""
    por_pedido: dict[int, CepLido] = {}
    for c in lidos:
        cep = normalizar(c.cep)
        if cep and c.bling_id:
            por_pedido[int(c.bling_id)] = CepLido(int(c.bling_id), c.numero or None, cep)
    if not por_pedido:
        return 0
    stmt = pg_insert(PedidoCepLoja).values(
        [{"bling_id": c.bling_id, "numero": c.numero, "cep": c.cep} for c in por_pedido.values()]
    )
    novo = stmt.excluded
    stmt = stmt.on_conflict_do_update(
        index_elements=[PedidoCepLoja.bling_id],
        set_={
            "cep": novo.cep,
            "numero": func.coalesce(novo.numero, PedidoCepLoja.numero),
            "lido_em": func.now(),
        },
        where=or_(
            PedidoCepLoja.cep.is_distinct_from(novo.cep),
            PedidoCepLoja.numero.is_(None) & novo.numero.is_not(None),
        ),
    )
    res = await session.execute(stmt)
    return res.rowcount or 0


# ---- ler (NF automática e aba Flex) ------------------------------------------------


@dataclass(frozen=True)
class CepsDoPedido:
    """Os dois CEPs de um pedido (8 dígitos; None = não se sabe).
    `nf_segura`: a NF automática do DaVinci está de fato segurando o pedido
    pelo CEP (só a aba Flex preenche — `nf_automatica_segura`)."""

    bling: str | None
    loja: str | None
    nf_segura: bool = False

    @property
    def diferentes(self) -> bool:
        return bool(self.bling and self.loja and self.bling != self.loja)


async def ceps_por_numero(
    session: AsyncSession, numeros: Collection[str]
) -> dict[str, CepsDoPedido]:
    """numero do Bling → os dois CEPs: o do espelho do Bling (uma linha por
    item — vale o primeiro CEP preenchido) e o que a loja informou."""
    nums = sorted({str(n).strip() for n in numeros if n and str(n).strip()})
    if not nums:
        return {}
    bling = {
        str(n): normalizar(c)
        for n, c in (
            await session.execute(
                select(BlingOrder.numero, func.min(BlingOrder.cep_destino))
                .where(BlingOrder.numero.in_(nums), BlingOrder.cep_destino.is_not(None))
                .group_by(BlingOrder.numero)
            )
        ).all()
        if n
    }
    loja = {
        str(n): c
        for n, c in (
            await session.execute(
                select(PedidoCepLoja.numero, PedidoCepLoja.cep).where(
                    PedidoCepLoja.numero.in_(nums)
                )
            )
        ).all()
        if n
    }
    return {
        n: CepsDoPedido(bling=bling.get(n), loja=normalizar(loja.get(n)))
        for n in nums
        if bling.get(n) or loja.get(n)
    }


async def nf_automatica_segura(session: AsyncSession, numeros: Collection[str]) -> set[str]:
    """Dos pedidos dados, os que a NF automática do DaVinci confere pelo CEP da
    loja AGORA — e, com o CEP diferente, segura. A aba Flex só diz "a NF
    automática segura o pedido" quando é verdade (revisão de 30/11: com
    NF_AUTO_ML=false em produção, a nota do ML sai pelo robô do Eduardo, fora
    do `nf_auto_enfileirar`, e o aviso fazia parecer que ela estava segura).
    Verdade = as duas chaves ligadas (`nf_auto_enfileirar`,
    `nf_segurar_cep_loja`), pedido "Em aberto" no Bling dentro da janela do
    sweep, loja ativa com faturador numa plataforma que o sweep varre
    (`plataformas_do_sweep`) e nenhuma tentativa da NF já registrada — a
    mesma régua do `nf_auto_enfileirar._candidatos` (sem o horário da loja)."""
    from app.models import NfFaturamento
    from app.services.nf_auto_enfileirar import (
        _CANDIDATE_WINDOW,
        _SITUACAO_EM_ABERTO,
        plataformas_do_sweep,
    )

    s = get_settings()
    nums = sorted({str(n).strip() for n in numeros if n and str(n).strip()})
    if not nums or not s.nf_auto_enfileirar or not getattr(s, "nf_segurar_cep_loja", True):
        return set()
    plataformas = plataformas_do_sweep(s)
    if not plataformas:
        return set()
    cobertos = set(
        (
            await session.execute(
                select(BlingOrder.numero)
                .join(StoreInfo, StoreInfo.bling_store_id == BlingOrder.loja)
                .where(
                    BlingOrder.numero.in_(nums),
                    BlingOrder.situacao == _SITUACAO_EM_ABERTO,
                    BlingOrder.item_index == 0,
                    BlingOrder.data >= datetime.now(UTC) - _CANDIDATE_WINDOW,
                    func.lower(StoreInfo.platform).in_(plataformas),
                    StoreInfo.archived_at.is_(None),
                    StoreInfo.nf_faturador_id.is_not(None),
                )
                .distinct()
            )
        ).scalars().all()
    )
    if not cobertos:
        return set()
    tentados = set(
        (
            await session.execute(
                select(NfFaturamento.pedido_bling).where(
                    NfFaturamento.pedido_bling.in_(cobertos),
                    NfFaturamento.status_faturamento.is_not(None),
                )
            )
        ).scalars().all()
    )
    return {str(n) for n in cobertos - tentados}


# ---- segurar a NF automática ---------------------------------------------------------


@dataclass(frozen=True)
class Segurado:
    """Pedido que a NF automática segura: a loja diz um CEP, o Bling outro."""

    numero: str
    bling_id: int
    numeroloja: str | None
    conta: str | None
    plataforma: str | None
    integration_id: UUID | None
    cep_loja: str
    cep_bling: str


@dataclass
class ConferenciaCep:
    segurados: dict[str, Segurado] = field(default_factory=dict)
    # ML/Shopee recém-chegado sem nada lido ainda (nem prazo nem CEP): volta na
    # próxima passada, sem aviso.
    esperando: set[str] = field(default_factory=set)


@dataclass
class _Pedido:
    bling_id: int
    numeroloja: str | None = None
    cep_bling: str | None = None
    criado_em: datetime | None = None
    tem_prazo: bool = False
    plataforma: str | None = None
    conta: str | None = None
    integration_id: UUID | None = None


def espera_padrao_min() -> int:
    """Minutos que o ML/Shopee recém-chegado espera a 1ª leitura do envio
    antes da NF automática: o MAIOR entre a espera própria da conferência do
    CEP (`nf_cep_loja_espera_min`, 10) e a do tipo de envio do Flex
    (`flex_config.espera_envio_min()`). Revisão de 30/11: só a do Flex vira 0
    quando o "pedido Flex no .sp" é desligado na tela (o .env de produção não
    tem FLEX_ESPERA_ENVIO_MIN) — e a NF sairia antes de o CEP ser lido."""
    from app.services import flex_config

    propria = int(getattr(get_settings(), "nf_cep_loja_espera_min", 0) or 0)
    return max(flex_config.espera_envio_min(), propria, 0)


async def conferir_nf(
    session: AsyncSession,
    numeros: Collection[str],
    agora: datetime,
    *,
    espera_min: int | None = None,
) -> ConferenciaCep:
    """Os pedidos desta passada que a NF automática NÃO pode enfileirar agora:
    `segurados` (CEP da loja conhecido e diferente do CEP do Bling) e
    `esperando` (ML/Shopee recém-chegado que o sweep de envio ainda não leu —
    sem prazo de despacho e sem CEP — por até `espera_min`; quando não vem,
    `espera_padrao_min()`). O resto passa."""
    out = ConferenciaCep()
    nums = sorted({str(n) for n in numeros if n})
    if not nums:
        return out
    if espera_min is None:
        espera_min = espera_padrao_min()
    rows = (
        await session.execute(
            select(
                BlingOrder.numero,
                BlingOrder.bling_id,
                BlingOrder.numeroloja,
                BlingOrder.cep_destino,
                BlingOrder.created_at,
                BlingOrder.marketplace_ship_deadline,
                func.lower(func.trim(StoreInfo.platform)),
                StoreInfo.account_name,
                StoreInfo.integration_id,
            )
            .outerjoin(
                StoreInfo,
                (StoreInfo.bling_store_id == BlingOrder.loja) & StoreInfo.archived_at.is_(None),
            )
            .where(BlingOrder.numero.in_(nums), BlingOrder.bling_id.is_not(None))
            .order_by(BlingOrder.numero, BlingOrder.item_index)
        )
    ).all()
    pedidos: dict[str, _Pedido] = {}
    for numero, bid, numeroloja, cep, criado, prazo, plat, conta, integ in rows:
        p = pedidos.setdefault(str(numero), _Pedido(bling_id=int(bid)))
        p.numeroloja = p.numeroloja or numeroloja
        p.cep_bling = p.cep_bling or normalizar(cep)
        if criado is not None and (p.criado_em is None or criado < p.criado_em):
            p.criado_em = criado
        p.tem_prazo = p.tem_prazo or prazo is not None
        p.plataforma = p.plataforma or plat
        p.conta = p.conta or conta
        p.integration_id = p.integration_id or integ
    if not pedidos:
        return out
    lidos = {
        int(b): normalizar(c)
        for b, c in (
            await session.execute(
                select(PedidoCepLoja.bling_id, PedidoCepLoja.cep).where(
                    PedidoCepLoja.bling_id.in_([p.bling_id for p in pedidos.values()])
                )
            )
        ).all()
    }
    corte = agora - timedelta(minutes=max(int(espera_min or 0), 0))
    for numero, p in pedidos.items():
        cep_loja = lidos.get(p.bling_id)
        if cep_loja:
            if p.cep_bling and cep_loja != p.cep_bling:
                out.segurados[numero] = Segurado(
                    numero=numero,
                    bling_id=p.bling_id,
                    numeroloja=p.numeroloja,
                    conta=p.conta,
                    plataforma=p.plataforma,
                    integration_id=p.integration_id,
                    cep_loja=cep_loja,
                    cep_bling=p.cep_bling,
                )
            continue
        if (
            espera_min
            and p.plataforma in PLATAFORMAS_COM_CEP
            and not p.tem_prazo
            and p.criado_em is not None
            and p.criado_em >= corte
        ):
            out.esperando.add(numero)
    return out


def texto_aviso(s: Segurado) -> str:
    """O texto do aviso (dono, 30/11/2026)."""
    quem = " · ".join(x for x in (s.conta, s.numeroloja) if x) or "—"
    return (
        f"Pedido {s.numero} ({quem}): o cliente mudou o endereço na loja — CEP da entrega "
        f"{formatar(s.cep_loja)} × CEP no Bling {formatar(s.cep_bling)}. Atualize o endereço "
        "no Bling; a nota sai sozinha quando os dois baterem."
    )


def chave_aviso(s: Segurado) -> str:
    """Um aviso por pedido e PAR de CEPs: a passada de 2 em 2 min não repete;
    se alguém corrigir o Bling para outro CEP ainda diferente (ou o cliente
    mudar de novo), sai um aviso novo com os CEPs de agora."""
    return f"nf_cep_loja:{s.bling_id}:{s.cep_loja}:{s.cep_bling}"


async def avisar_segurados(session: AsyncSession, segurados: Iterable[Segurado]) -> int:
    """Um alerta no sino por pedido segurado (dedupe). Escopo "equipe" da loja:
    os administradores e quem vê a loja (a logística sem equipe vê todas).
    Cada aviso num SAVEPOINT: um que falhe não leva os outros nem a passada da
    NF. Devolve quantos avisos novos saíram."""
    from app.models.alert import ESCOPO_EQUIPE
    from app.services.alerts import emit_alert

    novos = 0
    for s in segurados:
        try:
            async with session.begin_nested():
                criado = await emit_alert(
                    session,
                    type=AlertType.GENERIC,
                    severity=AlertSeverity.WARNING,
                    title=f"NF segurada: pedido {s.numero} com CEP diferente do Bling",
                    message=texto_aviso(s),
                    payload={
                        "origem": "nf_cep_loja",
                        "pedido_bling": s.numero,
                        "bling_id": s.bling_id,
                        "numeroloja": s.numeroloja,
                        "cep_loja": s.cep_loja,
                        "cep_bling": s.cep_bling,
                    },
                    dedupe_key=chave_aviso(s),
                    escopo=ESCOPO_EQUIPE,
                    integration_id=s.integration_id,
                    plataforma=s.plataforma,
                    conta=s.conta,
                )
            novos += int(criado is not None)
        except Exception as e:  # noqa: BLE001 — o aviso nunca derruba a passada
            logger.warning("nf_cep_loja_aviso_falhou", pedido=s.numero, err=type(e).__name__)
    return novos
