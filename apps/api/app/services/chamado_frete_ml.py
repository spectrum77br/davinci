"""Chamado de frete do ML (robô da Ouvidoria, 17/11/2026).

Vinicius: "parou de abrir chamado cobrando ML do frete" — "pode fazer então no servidor".

O painel Reembolso recebe sozinho a diferença de frete do Mercado Livre (frete cobrado
maior que o frete do anúncio, ≥ R$ 5): `refunds_freight_sync` lança a linha tipo
`Logistica` (sem `created_by`). Até 27/09 quem cobrava o ML era o "runner de frete" do
computador do Eduardo, FORA deste repositório: abria no formulário de ajuda e registrava
o chamado pelo `/api/chamados/agent/registrar`. Em 30/09 os chamados do ML saíram do
Eduardo e a IA de Chamado (Mac mini) passou a abrir as consultas — mas ela só abre o que
já está na fila `abrir-ml`; ninguém criava o chamado a partir do Reembolso. De 27/09 a
17/11 nenhum chamado de frete nasceu (72 linhas do ML, R$ 1.183).

Este robô roda de hora em hora e faz duas coisas:

1. **Cria o chamado** de cada linha de frete do ML sem chamado com VENDA nos últimos
   `janela_dias` (o ML nega a diferença de frete depois de 30 dias da venda — 287893,
   10/11) e nunca de antes de 17/11/2026 (`INICIO`, pedido dele): origem `margem`, canal
   robô, abertura `pendente` com o mesmo texto que o robô do Eduardo mandava (frete do
   anúncio, frete cobrado, link do anúncio, medidas e peso).
   A IA de Chamado pega pela fila `abrir-ml` e abre pelo Fale conosco; o nº da consulta
   volta pra linha do Reembolso (`chamados.agent_resultado`). No máximo `por_rodada`
   chamados novos por rodada, das vendas mais velhas pras mais novas (a IA abre uma por
   rodada dela; criar tudo de uma vez só empurraria o resto da fila pra trás).
   Pula (sem criar): conta na lista `contas_fora` (conta do ML bloqueada), pedido
   cancelado no Bling, pedido sem nº da venda, venda abaixo de R$ 79 (o ML nega: a
   cotação do anúncio é mais ou menos metade do que ele cobra nessas vendas — ver
   `refunds_freight_sync.ML_VENDA_MINIMA`; protege as linhas lançadas antes da trava) e
   linha cujo frete, relido agora na conciliação, já não passa de R$ 5 (a linha do
   Reembolso nunca é atualizada depois de lançada — o chamado não pode cobrar o que o
   próprio DaVinci já não vê).
   18/12/2026 (36 aberturas paradas, 35 cobradas como as outras vendas da época):
   - **confere a cobrança antes** (`frete_ml_conferencia`): a que bate com a tabela do ML e
     o desconto da conta no dia da venda não vira chamado. A linha do Reembolso fica com
     "Chamado resolvido" e o porquê na observação, e não volta na rodada seguinte;
   - **um chamado por causa** (regra 9 do gerente): a diferença que sobra costuma ser da
     medida do anúncio — um chamado por anúncio — ou, se o ML cobrou a conta inteira acima da
     cotação, um por conta. As outras vendas entram no chamado aberto (`chamado_pedidos`,
     motivo `frete MLB…` ou `frete conta …`): no texto, se a abertura ainda não saiu e couber;
     senão no histórico. Não gastam a cota de `por_rodada`. O nº da consulta volta pra linha
     de cada venda.
2. **Vigia**: linha de frete do ML ainda no prazo cuja consulta não abriu — a IA desistiu
   (`falhou`) ou o chamado está parado há mais de `horas_parado` sem nº de consulta —
   vira ocorrência na Ouvidoria (Threema no modo ligado). Fecha sozinha quando a
   consulta abre.

Modos: `desligado` não cria nada (nem pelo "Rodar agora": aí só vigia); `silencioso` cria
e registra, sem Threema; `ligado` cria, registra e avisa. Nasce `silencioso`.

Pra uma linha NÃO ganhar chamado: Conferido ou Chamado resolvido no Reembolso. Apagar o
chamado criado por este robô (aba Chamados) marca "Chamado resolvido" nas linhas dele
(`ao_apagar_chamado`) — senão a rodada seguinte criaria outro.
"""

from __future__ import annotations

import re
import unicodedata
from collections import OrderedDict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy import Text, and_, cast, exists, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import session_scope
from app.models import (
    BlingOrder,
    Chamado,
    ChamadoMensagem,
    ChamadoPedido,
    OuvidoriaRobo,
    Refund,
)
from app.models.enums import IntegrationPlatform
from app.models.marketplace_financial import (
    MarketplaceOrderFinancial,
    MarketplaceOrderFreightReconciliation,
)
from app.services import chamados as chamados_svc
from app.services import frete_ml_conferencia, ouvidoria
from app.services.advisory_lock import SYNC_NAMESPACE
from app.services.logistica_meli import _ML_PLATAFORMAS
from app.services.pedido_texto import pedido_rotulo
from app.services.plataformas import plataformas_do_cadastro
from app.services.refunds_freight_sync import _MIN_PREJUIZO, ML_VENDA_MINIMA

logger = structlog.get_logger()

ROBO = "chamado_frete_ml"
_SWEEP_LOCK_KEY = 0x63666D6C  # ascii "cfml"
ORIGEM = "margem"
TIPO_REFUND = "Logistica"
_JANELA_DIAS = 30
_POR_RODADA = 5
_HORAS_PARADO = 24
SP = ZoneInfo("America/Sao_Paulo")
# Vinicius 17/11/2026, ao ligar o robô: "ele tenta todas [as contas] que cair pedido de
# hoje para frente" — as linhas antigas (a fila parada desde 27/09) ficam de fora; só
# venda a partir deste dia ganha chamado.
INICIO = datetime(2026, 11, 17, tzinfo=SP)
# Teto de linhas lidas por rodada (as puladas não gastam a cota de `por_rodada`).
_MAX_CANDIDATAS = 500
_MINIMO = Decimal(str(_MIN_PREJUIZO))
_VENDA_MINIMA = Decimal(str(ML_VENDA_MINIMA))

# Motivos de pular uma linha (contadores da rodada).
PULA_CONTA_FORA = "conta_fora"
PULA_CANCELADO = "cancelado"
PULA_SEM_VENDA = "sem_venda"
PULA_VENDA_BAIXA = "venda_abaixo_79"
PULA_SEM_DIFERENCA = "sem_diferenca"
PULA_COBRANCA_CERTA = "cobranca_certa"
PULA_REPETIDO = "repetido"
_PULOS = (
    PULA_CONTA_FORA,
    PULA_CANCELADO,
    PULA_SEM_VENDA,
    PULA_VENDA_BAIXA,
    PULA_SEM_DIFERENCA,
    PULA_COBRANCA_CERTA,
    PULA_REPETIDO,
)
# O que mais pode acontecer com a linha que tem o que cobrar e não ganha chamado novo.
JUNTADO = "juntados"  # entrou no chamado aberto da mesma causa
NA_FILA = "na_fila"  # a cota da rodada acabou
# O gerente e a IA de Chamado leem (e mandam) a abertura até aqui.
_TEXTO_MAX = 4000

LINK_ANUNCIO = "https://produto.mercadolivre.com.br/{}"
OBSERVACAO = "Aberto automaticamente: diferença de frete do ML (painel Reembolso)"
OBS_OUTRAS_VENDAS = "Outras vendas neste chamado: "
CABECALHO = (
    "Solicito revisão e reembolso da diferença de frete do pedido abaixo. "
    "O frete cobrado foi maior que a cotação do anúncio."
)
CABECALHO_VARIOS = (
    "Solicito revisão e reembolso da diferença de frete dos pedidos abaixo. "
    "O frete cobrado foi maior que a cotação do anúncio."
)


# ─── texto da abertura ─────────────────────────────────────────────────────


def _moeda(v: Decimal | float | None) -> str:
    if v is None:
        return "?"
    s = f"{Decimal(str(v)).quantize(Decimal('0.01')):,.2f}"
    return "R$ " + s.replace(",", "X").replace(".", ",").replace("X", ".")


def _num(v: Decimal | None) -> str:
    """30.0000 → "30"; 27.5 → "27,5"."""
    if v is None:
        return "?"
    s = f"{Decimal(str(v)).normalize():f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s.replace(".", ",")


def link_anuncio(item_id: str | None) -> str | None:
    """MLB4803162551 → https://produto.mercadolivre.com.br/MLB-4803162551."""
    item = (item_id or "").strip().upper()
    if not item:
        return None
    if item[:3].isalpha() and item[3:].isdigit():
        item = f"{item[:3]}-{item[3:]}"
    return LINK_ANUNCIO.format(item)


def _medidas(fr: MarketplaceOrderFreightReconciliation) -> str | None:
    """Medidas do pacote como o anúncio declara pro ML (`/shipments/{id}/items`:
    cm e peso em gramas): "30×27×27 cm (C×L×A), 4 kg"."""
    partes: list[str] = []
    if None not in (fr.dimension_length, fr.dimension_width, fr.dimension_height):
        partes.append(
            f"{_num(fr.dimension_length)}×{_num(fr.dimension_width)}×"
            f"{_num(fr.dimension_height)} cm (C×L×A)"
        )
    elif (fr.dimensions_text or "").strip():
        partes.append(fr.dimensions_text.strip())
    if fr.dimension_weight is not None and fr.dimension_weight > 0:
        partes.append(f"{_num(Decimal(fr.dimension_weight) / 1000)} kg")
    return ", ".join(partes) or None


@dataclass
class EnvioCobrado:
    """Um ENVIO do pedido: o frete cobrado é do envio (`MAX` por envio, como a view da
    Margem), o do anúncio é a soma dos itens."""

    itens: list[MarketplaceOrderFreightReconciliation]
    anuncio: Decimal
    cobrado: Decimal

    @property
    def diferenca(self) -> Decimal:
        return self.cobrado - self.anuncio


def envios_com_frete(
    fretes: list[MarketplaceOrderFreightReconciliation],
) -> list[EnvioCobrado]:
    """Os envios com os dois valores lidos (cobrado e anúncio)."""
    envios: OrderedDict[str, list[MarketplaceOrderFreightReconciliation]] = OrderedDict()
    for fr in fretes:
        envios.setdefault(fr.shipping_id or fr.external_order_id, []).append(fr)
    out: list[EnvioCobrado] = []
    for itens in envios.values():
        anuncio = [
            i.freight_promised_amount for i in itens if i.freight_promised_amount is not None
        ]
        cobrado = [i.freight_actual_amount for i in itens if i.freight_actual_amount is not None]
        if anuncio and cobrado:
            out.append(EnvioCobrado(itens, sum(anuncio, Decimal("0")), max(cobrado)))
    return out


def _total(envios: Iterable[EnvioCobrado]) -> Decimal:
    return sum((e.diferenca for e in envios), Decimal("0"))


def linha_do_envio(e: EnvioCobrado) -> str:
    """O item do envio no texto que a IA cola no formulário do Fale conosco — o mesmo
    formato do robô do Eduardo (297991)."""
    pedidos = list(OrderedDict.fromkeys(i.external_order_id for i in e.itens))
    rotulo = (
        f"Pedido {pedidos[0]}"
        if len(pedidos) == 1
        else f"Pedidos {', '.join(pedidos)} (mesmo envio)"
    )
    linha = (
        f"- {rotulo}: frete anúncio {_moeda(e.anuncio)}; frete cobrado {_moeda(e.cobrado)}; "
        f"diferença {_moeda(e.diferenca)}"
    )
    vistos: set[str] = set()
    for i in e.itens:
        link = link_anuncio(i.marketplace_item_id)
        if link is None or link in vistos:
            continue
        vistos.add(link)
        medidas = _medidas(i)
        linha += f"\n  link anúncio {link}" + (f", dimensões {medidas}" if medidas else "")
    return linha


def com_mais_uma_venda(texto: str, linhas: list[str]) -> str:
    """Outra venda na abertura que ainda não saiu. O link e as medidas só entram de novo
    quando o anúncio muda."""
    texto = texto.replace(CABECALHO, CABECALHO_VARIOS, 1)
    for linha in linhas:
        venda, _, anuncio = linha.partition("\n")
        ultimo = texto[texto.rfind("\n  link anúncio") :]
        texto += "\n" + (venda if anuncio and anuncio in ultimo else linha)
    return texto


async def fretes_do_pedido(
    session: AsyncSession, pedido_bling: str
) -> list[MarketplaceOrderFreightReconciliation]:
    """Itens da conciliação de frete do ML do pedido Bling (pelo `bling_id` do espelho)."""
    ids = select(BlingOrder.bling_id).where(
        BlingOrder.numero == pedido_bling, BlingOrder.bling_id.is_not(None)
    )
    fr = MarketplaceOrderFreightReconciliation
    return list(
        (
            await session.execute(
                select(fr)
                .where(fr.bling_id.in_(ids), fr.platform == IntegrationPlatform.ML)
                .order_by(fr.external_order_id, fr.item_index)
            )
        )
        .scalars()
        .all()
    )


async def bruto_da_venda(session: AsyncSession, pedido_bling: str) -> Decimal | None:
    """Valor bruto da venda do ML (todas as unidades) lido no financeiro do pedido Bling.
    None = financeiro ainda não lido. Com mais de uma leitura, vale a maior — na dúvida o
    chamado nasce."""
    ids = select(BlingOrder.bling_id).where(
        BlingOrder.numero == pedido_bling, BlingOrder.bling_id.is_not(None)
    )
    fin = MarketplaceOrderFinancial
    return (
        await session.execute(
            select(func.max(fin.gross_amount)).where(
                fin.bling_id.in_(ids), fin.platform == IntegrationPlatform.ML
            )
        )
    ).scalar_one_or_none()


# ─── quais linhas ──────────────────────────────────────────────────────────


def _ml_sql():
    return func.lower(func.trim(func.coalesce(Refund.plataforma, ""))).in_(sorted(_ML_PLATAFORMAS))


def _vendas_desde(agora: datetime, janela_dias: int) -> datetime:
    return max(agora - timedelta(days=janela_dias), INICIO)


def _no_prazo_sql(agora: datetime, janela_dias: int):
    """Pela data da VENDA: o ML conta os 30 dias da venda. Linha lançada tarde (o ML
    fechou a cobrança semanas depois; o backfill de 90 dias acha) com venda velha fica
    de fora — o ML negaria. E nunca venda de antes de `INICIO`."""
    return func.coalesce(Refund.data, Refund.created_at) >= _vendas_desde(agora, janela_dias)


def _chamado_do_refund_sql():
    """Chamado de frete (origem margem) já existente pra linha — o deste robô (pelo id),
    um do robô antigo / aberto à mão (pelo pedido Bling ou pelo nº da venda) ou o de outra
    venda em que esta entrou (`chamado_pedidos`)."""
    return and_(
        Chamado.origem == ORIGEM,
        or_(
            Chamado.origem_ref == cast(Refund.id, Text),
            and_(Refund.pedido_bling.is_not(None), Chamado.pedido_bling == Refund.pedido_bling),
            and_(
                Refund.pedido_marketplace.is_not(None),
                func.trim(Refund.pedido_marketplace) != "",
                Chamado.pedido_marketplace == Refund.pedido_marketplace,
            ),
            exists()
            .where(
                ChamadoPedido.chamado_id == Chamado.id,
                ChamadoPedido.pedido_bling == Refund.pedido_bling,
            )
            .correlate(Chamado, Refund),
        ),
    )


def _base_sql(agora: datetime, janela_dias: int) -> list:
    """Linha de frete do ML lançada pelo robô do Reembolso (sem `created_by`), sem nº de
    chamado, que ninguém conferiu, reembolsou ou deu por resolvida, ≥ R$ 5, no prazo."""
    return [
        Refund.tipo == TIPO_REFUND,
        Refund.created_by.is_(None),
        _ml_sql(),
        or_(Refund.chamado.is_(None), func.trim(Refund.chamado) == ""),
        or_(Refund.chamado_url.is_(None), func.trim(Refund.chamado_url) == ""),
        Refund.chamado_resolvido.is_(False),
        Refund.conferido.is_(False),
        Refund.reembolso.is_(None),
        Refund.prejuizo >= _MIN_PREJUIZO,
        Refund.pedido_bling.is_not(None),
        func.trim(Refund.pedido_bling) != "",
        _no_prazo_sql(agora, janela_dias),
    ]


async def linhas_sem_chamado(
    session: AsyncSession, *, agora: datetime, janela_dias: int, limite: int = _MAX_CANDIDATAS
) -> list[Refund]:
    q = (
        select(Refund)
        .where(*_base_sql(agora, janela_dias), ~exists().where(_chamado_do_refund_sql()))
        .order_by(Refund.data.asc().nulls_last(), Refund.created_at.asc(), Refund.id)
        .limit(limite)
    )
    return list((await session.execute(q)).scalars().all())


def _norm_conta(s: str | None) -> str:
    """"ML Velasco" / "velasco" / "Mercado Livre - Velasco" → "velasco"."""
    t = unicodedata.normalize("NFD", s or "")
    t = "".join(c for c in t if unicodedata.category(c) != "Mn").lower()
    t = re.sub(r"[^a-z0-9]+", " ", t).strip()
    t = re.sub(r"^(mercado ?livre|ml)\s+", "", t)
    return t


def contas_fora(cfg: dict) -> set[str]:
    """Lista da tela ("ML Injox, ML Inova; KFA 2") → nomes normalizados."""
    bruto = str(cfg.get("contas_fora") or "")
    return {n for n in (_norm_conta(p) for p in re.split(r"[,;\n]+", bruto)) if n}


# ─── criar ─────────────────────────────────────────────────────────────────


def _anotar(refund: Refund, nota: str) -> None:
    antes = (refund.observacao or "").strip()
    refund.observacao = f"{antes}\n{nota}" if antes else nota


def _causa(cobrar: list[tuple[EnvioCobrado, frete_ml_conferencia.Conferencia]]) -> str | None:
    """O que junta as vendas num chamado só: a conta, se ela inteira foi cobrada assim, ou o
    anúncio. None = venda sem dado do frete ou de mais de um anúncio: chamado próprio."""
    itens = [i for e, _ in cobrar for i in e.itens]
    if cobrar and all(c.conta_inteira for _, c in cobrar) and itens[0].seller_id:
        return f"frete conta {itens[0].seller_id}"
    anuncios = {i.marketplace_item_id for i in itens}
    return f"frete {anuncios.pop()}" if len(anuncios) == 1 and all(anuncios) else None


async def _chamado_da_causa(session: AsyncSession, causa: str) -> Chamado | None:
    """O chamado ainda vivo das vendas com esta causa."""
    return (
        await session.execute(
            select(Chamado)
            .join(ChamadoPedido, ChamadoPedido.chamado_id == Chamado.id)
            .where(
                ChamadoPedido.motivo == causa,
                Chamado.origem == ORIGEM,
                Chamado.resolvido.is_(False),
                chamados_svc.NAO_ENCERRADO_SQL,
            )
            .order_by(Chamado.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def _juntar(
    session: AsyncSession, ch: Chamado, refund: Refund, pedido: ChamadoPedido, linhas: list[str]
) -> str:
    """Mais uma venda no chamado da mesma causa. Devolve onde ela entrou, pro histórico."""
    onde = "Falta cobrar esta na mesma consulta:\n" + "\n".join(linhas)
    abertura = await chamados_svc.abertura_do_chamado(session, ch)
    if abertura is not None:
        # a IA pode estar pegando esta abertura agora (`abrir-ml/pegar` trava a mensagem)
        await session.refresh(abertura, with_for_update=True)
        texto = com_mais_uma_venda(abertura.texto, linhas)
        if abertura.status in ("pendente", "falhou") and len(texto) <= _TEXTO_MAX:
            abertura.texto = texto
            onde = "Entrou no texto da abertura."
    pedido.chamado_id = ch.id
    session.add(pedido)
    obs = (ch.observacao or OBSERVACAO).split("\n")
    if obs[-1].startswith(OBS_OUTRAS_VENDAS):
        obs[-1] += f", {pedido.pedido_bling}"
    else:
        obs.append(f"{OBS_OUTRAS_VENDAS}{pedido.pedido_bling}")
    ch.observacao = "\n".join(obs)
    if (ch.chamado or "").strip():
        refund.chamado = ch.chamado
        refund.chamado_url = ch.chamado_url or refund.chamado_url
    return onde


async def abrir_chamado_frete(
    session: AsyncSession,
    refund: Refund,
    conferidor: frete_ml_conferencia.Conferidor,
    *,
    com_cota: bool = True,
) -> Chamado | str:
    """Registra o chamado (canal robô) com a abertura `pendente` na fila da IA e o devolve.
    Sem chamado novo, devolve o contador da rodada: o motivo de pular (`PULA_*`), `JUNTADO`
    (entrou no chamado aberto da mesma causa) ou `NA_FILA` (tem o que cobrar, mas a rodada
    está sem cota). Não commita."""
    ch = Chamado(
        data=datetime.now(chamados_svc.SAO_PAULO).date(),
        pedido_bling=(refund.pedido_bling or "").strip() or None,
        pedido_marketplace=(refund.pedido_marketplace or "").strip() or None,
        plataforma="ml",
        conta=(refund.conta or "").strip() or None,
        origem=ORIGEM,
        origem_ref=str(refund.id),
        canal="robo",
        observacao=OBSERVACAO,
    )
    await chamados_svc.preencher_do_pedido(session, ch)
    if "cancel" in (ch.status_bling or "").lower():
        return PULA_CANCELADO
    venda = (ch.pedido_marketplace or "").strip()
    if not venda:
        return PULA_SEM_VENDA  # a IA abre pela página da venda
    bruto = await bruto_da_venda(session, ch.pedido_bling or "")
    if bruto is not None and bruto < _VENDA_MINIMA:
        return PULA_VENDA_BAIXA

    envios = envios_com_frete(await fretes_do_pedido(session, ch.pedido_bling or ""))
    acima = [e for e in envios if e.diferenca > 0]
    if envios and _total(acima) < _MINIMO:
        return PULA_SEM_DIFERENCA
    conferidos = [(e, conferidor.conferir(e.itens[0].shipping_id)) for e in acima]
    cobrar = [(e, c) for e, c in conferidos if not c.bate]
    valor = _total(e for e, _ in cobrar)
    if envios and valor < _MINIMO:
        porques = dict.fromkeys(c.porque for _, c in conferidos if c.bate)
        refund.chamado_resolvido = True
        hoje = datetime.now(SP).strftime("%d/%m/%Y")
        _anotar(refund, f"Frete conferido em {hoje}, sem chamado: {'; '.join(porques)}")
        return PULA_COBRANCA_CERTA

    if cobrar:
        linhas = [linha_do_envio(e) for e, _ in cobrar]
        conferencia = f". Conferência: {'; '.join(dict.fromkeys(c.porque for _, c in cobrar))}"
    else:  # sem conciliação de frete: vale a diferença do Reembolso
        valor = refund.prejuizo
        linhas = [
            f"- Pedido {venda}: o frete cobrado foi {_moeda(valor)} maior que o frete do anúncio"
        ]
        conferencia = ""
    causa = _causa(cobrar)
    pedido = ChamadoPedido(pedido_bling=ch.pedido_bling, pedido_marketplace=venda, motivo=causa)
    aberto = await _chamado_da_causa(session, causa) if causa else None
    if aberto is not None:
        onde = await _juntar(session, aberto, refund, pedido, linhas)
        session.add(
            chamados_svc.registrar_sistema(
                aberto,
                f"Mais uma venda com a mesma diferença de frete: pedido {venda} "
                f"({_moeda(valor)}){conferencia}. {onde}",
            )
        )
        await session.flush()
        logger.info(
            "chamado_frete_ml_juntado",
            chamado_id=str(aberto.id),
            refund_id=str(refund.id),
            pedido_bling=ch.pedido_bling,
            diferenca=str(valor),
        )
        return JUNTADO
    if not com_cota:
        return NA_FILA

    session.add(ch)
    await session.flush()
    if causa:
        pedido.chamado_id = ch.id
        session.add(pedido)
    session.add(
        chamados_svc.registrar_sistema(
            ch,
            f"Diferença de frete do ML de {_moeda(valor)} lançada no Reembolso — "
            "chamado encaminhado à IA de Chamado pra abrir a consulta no Fale conosco"
            f"{conferencia}",
        )
    )
    abertura = chamados_svc.nova_mensagem(
        ch,
        texto=CABECALHO + "\n\n" + "\n".join(linhas),
        tipo="abertura",
        direcao="enviada",
        autor_nome=chamados_svc.AUTOR_SISTEMA,
        status="pendente",
    )
    abertura.canal = "robo"
    session.add(abertura)
    await session.flush()
    logger.info(
        "chamado_frete_ml_criado",
        chamado_id=str(ch.id),
        refund_id=str(refund.id),
        pedido_bling=ch.pedido_bling,
        diferenca=str(valor),
    )
    return ch


# ─── vigia ─────────────────────────────────────────────────────────────────


async def _parados(
    session: AsyncSession, *, agora: datetime, janela_dias: int, horas_parado: int
) -> list[tuple[Refund, Chamado, ChamadoMensagem | None]]:
    """Linhas no prazo com chamado de frete aberto e SEM nº de consulta: a abertura
    falhou, ou está na fila há mais de `horas_parado`. Das vendas de um chamado só, a mais
    velha."""
    rows = (
        await session.execute(
            select(Refund, Chamado)
            .join(Chamado, _chamado_do_refund_sql())
            .where(
                *_base_sql(agora, janela_dias),
                Chamado.resolvido.is_(False),
                or_(Chamado.chamado.is_(None), func.trim(Chamado.chamado) == ""),
                Chamado.created_at < agora - timedelta(hours=horas_parado),
            )
            .order_by(Refund.data.asc().nulls_last())
        )
    ).all()
    out: list[tuple[Refund, Chamado, ChamadoMensagem | None]] = []
    vistos: set[UUID] = set()
    for refund, ch in rows:
        if refund.id in vistos or ch.id in vistos:
            continue
        vistos |= {refund.id, ch.id}
        out.append((refund, ch, await chamados_svc.abertura_do_chamado(session, ch)))
    return out


def _por_que(ch: Chamado, abertura: ChamadoMensagem | None, agora: datetime) -> str:
    if abertura is not None and abertura.status == "falhou":
        return f"a IA de Chamado não conseguiu abrir: {(abertura.erro or 'sem motivo')[:300]}"
    horas = int((agora - ch.created_at).total_seconds() // 3600)
    if abertura is not None and abertura.status in ("pendente", "enviando"):
        tentativas = f" ({abertura.tentativas} tentativa(s))" if abertura.tentativas else ""
        return f"na fila da IA de Chamado há {horas} h sem abrir{tentativas}"
    return f"chamado registrado há {horas} h e sem nº de consulta"


async def chamado_frete_ml_run(session: AsyncSession, *, agora: datetime | None = None) -> dict:
    agora = agora or datetime.now(UTC)
    async with ouvidoria.Rodada(session, ROBO) as r:
        for k in ("criados", JUNTADO, "erros", NA_FILA, "parados", "novas", "persistem", *_PULOS):
            r.contadores[k] = 0
        robo = await session.get(OuvidoriaRobo, ROBO)
        cfg = ouvidoria.config_do_robo(robo, ROBO)
        janela = int(cfg.get("janela_dias") or _JANELA_DIAS)
        por_rodada = int(cfg.get("por_rodada") or _POR_RODADA)
        horas_parado = int(cfg.get("horas_parado") or _HORAS_PARADO)
        fora = contas_fora(cfg)
        # "Rodar agora" roda até desligado (routers/ouvidoria): aí só vigia, não cria.
        pode_criar = await ouvidoria.modo_efetivo(session, ROBO) != "desligado"

        # 1) criar os chamados que faltam (das vendas mais velhas pras mais novas)
        vistos: set[str] = set()
        conferidor: frete_ml_conferencia.Conferidor | None = None  # só lê se houver linha
        for refund in await linhas_sem_chamado(session, agora=agora, janela_dias=janela):
            pedido = (refund.pedido_bling or "").strip()
            if pedido in vistos:
                # duas linhas do mesmo pedido (ex.: conta renomeada): um chamado só
                r.contadores[PULA_REPETIDO] += 1
                continue
            vistos.add(pedido)
            if _norm_conta(refund.conta) in fora:
                r.contadores[PULA_CONTA_FORA] += 1
                continue
            if not pode_criar:
                r.contadores[NA_FILA] += 1
                continue
            if conferidor is None:
                conferidor = await frete_ml_conferencia.carregar(
                    session, vendas_desde=_vendas_desde(agora, janela)
                )
            # Sem cota, a linha ainda é conferida: a cobrança certa sai da fila e a venda com
            # chamado aberto da mesma causa entra nele.
            com_cota = r.contadores["criados"] < por_rodada
            try:
                async with session.begin_nested():
                    feito = await abrir_chamado_frete(
                        session, refund, conferidor, com_cota=com_cota
                    )
            except Exception:  # noqa: BLE001 — uma linha ruim não segura as outras
                logger.exception("chamado_frete_ml_falhou", refund_id=str(refund.id))
                r.contadores["erros"] += 1
                continue
            if isinstance(feito, str):
                r.contadores[feito] += 1
            else:
                r.contadores["criados"] += 1

        # 2) vigia: consulta que não abriu
        parados = await _parados(
            session, agora=agora, janela_dias=janela, horas_parado=horas_parado
        )
        # Prévia 185 (M-1078): o pedido no texto com o Nome do ml no cadastro + nº da venda; sem
        # ele, o nº de hoje. A chave e o link seguem pelo pedido_bling.
        plataformas = await plataformas_do_cadastro(session) if parados else None
        for refund, ch, abertura in parados:
            r.contadores["parados"] += 1
            motivo = _por_que(ch, abertura, agora)
            pedido = pedido_rotulo(
                "ml", refund.pedido_marketplace, refund.pedido_bling, plataformas
            )
            row = await r.registrar(
                chave=f"refund:{refund.id}",
                titulo=(
                    f"Frete do ML sem consulta aberta: pedido {pedido} "
                    f"({refund.conta}, {_moeda(refund.prejuizo)})"
                )[:200],
                plataforma="ml",
                conta=refund.conta,
                detalhe=(
                    f"Diferença de frete de {_moeda(refund.prejuizo)} no pedido "
                    f"{pedido}: {motivo}. "
                    f"O ML não aceita a cobrança depois de 30 dias da venda."
                ),
                acao=(
                    "abrir o chamado na aba Chamados, ver o que a IA anotou e abrir a consulta "
                    "no Fale conosco do ML (ou mandar o texto de novo pro robô)"
                ),
                link=f"/chamados?search={refund.pedido_bling}",
                severidade="pessoa",
                precisa_pessoa=True,
                dados={
                    "refund_id": str(refund.id),
                    "chamado_id": str(ch.id),
                    "pedido_bling": refund.pedido_bling,
                    "prejuizo": refund.prejuizo,
                },
                agora=agora,
            )
            if row.fechada_em is None:
                r.contadores["novas" if row.aberta_em == agora else "persistem"] += 1
        r.contadores["sumiram"] = await r.fechar_nao_vistas()

        c = r.contadores
        partes = [
            f"{c['criados']} chamado(s) criado(s)" if pode_criar else "desligado: não cria"
        ]
        if c[JUNTADO]:
            partes.append(f"{c[JUNTADO]} venda(s) em chamado já aberto pela mesma causa")
        if c[PULA_COBRANCA_CERTA]:
            partes.append(
                f"{c[PULA_COBRANCA_CERTA]} com o frete que valia no dia da venda, sem chamado"
            )
        if c[NA_FILA]:
            partes.append(f"{c[NA_FILA]} esperando a próxima rodada")
        if c[PULA_CONTA_FORA]:
            partes.append(f"{c[PULA_CONTA_FORA]} de conta fora")
        if c[PULA_CANCELADO]:
            partes.append(f"{c[PULA_CANCELADO]} cancelado(s) no Bling")
        if c[PULA_VENDA_BAIXA]:
            partes.append(f"{c[PULA_VENDA_BAIXA]} de venda abaixo de R$ 79")
        if c[PULA_SEM_DIFERENCA]:
            partes.append(f"{c[PULA_SEM_DIFERENCA]} sem diferença no frete relido")
        if c[PULA_SEM_VENDA]:
            partes.append(f"{c[PULA_SEM_VENDA]} sem nº da venda")
        if c["erros"]:
            partes.append(f"{c['erros']} com erro ao criar (ver log)")
        if c["parados"]:
            partes.append(f"{c['parados']} sem consulta aberta")
        r.resumo = " · ".join(partes)
    aviso = await ouvidoria.avisar_pendentes(session, ROBO, agora=agora)
    return {**dict(r.contadores), "avisadas": aviso.get("avisadas", 0), "resumo": r.resumo}


async def chamado_frete_ml_sweep() -> dict[str, Any]:
    """Tick do worker (de hora em hora) e "Rodar agora": sessão própria, serializado por
    advisory lock."""
    async with session_scope() as trava:
        got = (
            await trava.execute(
                text("SELECT pg_try_advisory_xact_lock(:ns, :key)"),
                {"ns": SYNC_NAMESPACE, "key": _SWEEP_LOCK_KEY},
            )
        ).scalar()
        if not got:
            return {"skipped": "lock_busy"}
        async with session_scope() as session:
            return await chamado_frete_ml_run(session)


# ─── ganchos da aba Chamados ───────────────────────────────────────────────


async def refunds_do_chamado(session: AsyncSession, ch: Chamado) -> list[Refund]:
    """Linhas do Reembolso que o chamado de frete cobra: a que o originou (origem margem +
    id) e as das outras vendas que entraram nele (`chamado_pedidos`)."""
    if ch.origem != ORIGEM:
        return []
    pedidos = select(ChamadoPedido.pedido_bling).where(ChamadoPedido.chamado_id == ch.id)
    dele = [
        and_(
            Refund.tipo == TIPO_REFUND,
            Refund.created_by.is_(None),
            _ml_sql(),
            Refund.pedido_bling.in_(pedidos),
        )
    ]
    try:
        dele.append(Refund.id == UUID(str(ch.origem_ref or "").strip()))
    except ValueError:
        pass
    q = select(Refund).where(or_(*dele)).order_by(Refund.data.asc().nulls_last(), Refund.id)
    return list((await session.execute(q)).scalars().all())


async def ao_apagar_chamado(session: AsyncSession, ch: Chamado, autor: str) -> None:
    """Chamado de frete apagado na aba Chamados (lixeira ou Excluir): marca "Chamado
    resolvido" nas linhas do Reembolso dele e anota quem apagou — senão a rodada seguinte
    do robô criaria outro chamado pra mesma linha. Não commita."""
    quando = datetime.now(chamados_svc.SAO_PAULO).strftime("%d/%m/%Y")
    for refund in await refunds_do_chamado(session, ch):
        if (refund.chamado or "").strip() or refund.chamado_resolvido:
            continue
        refund.chamado_resolvido = True
        _anotar(refund, f"Chamado de frete apagado na aba Chamados por {autor} em {quando}")
