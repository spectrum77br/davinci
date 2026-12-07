"""Pedido Flex sem peça no local: desliga o Flex do anúncio na hora e avisa uma
pessoa pelo Threema (07/12/2026).

O caso: pedido Shopee 26120798GXWGPP (Victor Mei, Entrega Direta) vendeu o
dg1032.pi+a003.pi com o anúncio já fora da regra do Flex — a Shopee mostrou a
Entrega Direta ligada umas 3 h depois do nosso desligar. O robô de prioridade
viu que o .sp não cobria e só acendeu o sino (15 vezes, trocando entre dois
avisos). Eduardo: "isso não pode acontecer".

Agora, a cada passada do robô de prioridade (minutos ímpares, worker
`prioridade_estoque_tick`), para cada pedido Flex com o aviso "o .sp não cobre"
(`flex_pedido.alerta`), UMA vez por pedido:

  A) o Flex / a Entrega Direta dos anúncios do pedido — os que a plataforma
     disse que venderam (`flex_pedido.anuncios`) e, de reserva, os da conta que
     vendem os SKUs por vínculo vivo — é desligado na hora
     (`flex_motor.desligar_pela_venda`, pela escrita do motor: trava por
     anúncio, trilha `desligar` com o pedido, modo e escrita da Shopee do
     flex_ajuste — em observar só registra). Nunca liga nada;
  B) um aviso curto no Threema (Cadastros › Envios Threema, "Flex: pedido sem
     peça no local" — quem recebe hoje é o grupo Estoque e NF), com a loja, o
     pedido, o SKU, o porquê, o prazo e o que decidir.

"Uma vez" vem da trilha (`flex_log` com o `bling_id`): o desligar deixa linha
`desligar` POR ANÚNCIO; o aviso deixa linha `pedido_sem_sp` com o motivo
começando por `MOTIVO_AVISO`. Sem Redis: a trilha da tela mostra o que foi
feito. Revisão de 07/12/2026: a conta é por anúncio (`resolvidos`) — o
anúncio que ficou "ocupado" (sem linha) ou só com erro é tentado de novo na
passada seguinte, mesmo que outro do mesmo pedido já tenha desligado.

O aviso "reconhecido depois de entrar na fila da NF" (a peça TEM no local; a NF
saiu com o lote antigo) não desliga nem manda Threema — fica o sino de sempre.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy import select, text
from sqlalchemy.orm import undefer

from app.db import session_scope
from app.models import BlingOrder, FlexLog, FlexPedido, Integration
from app.services import flex_config, flex_envio, flex_local, flex_motor, threema, threema_envios
from app.services.advisory_lock import SYNC_NAMESPACE
from app.services.prioridade_estoque import ALERTA_FLEX_NA_FILA_DA_NF
from app.services.threema_catalogo import K

logger = structlog.get_logger()

_BRT = ZoneInfo("America/Sao_Paulo")
# Só o pedido detectado há no máximo isso (o primeiro deploy não manda os
# pedidos antigos; o robô de prioridade grava o aviso minutos depois).
JANELA = timedelta(hours=24)
# Desligar que deu erro em todos os anúncios: tenta de novo nas passadas
# seguintes, até isso (o motor também refaz, sem espera crescente).
TENTATIVAS_DESLIGAR = 5
# Começo do motivo da linha da trilha que marca "avisado no Threema".
MOTIVO_AVISO = "aviso no Threema"
# Uma passada de cada vez ("flsp", namespace SYNC).
_LOCK_KEY = 0x666C7370
_ROTULO = {flex_envio.PLATAFORMA_ML: "Mercado Livre", flex_envio.PLATAFORMA_SHOPEE: "Shopee"}
_PREFIXO_FALTA = "NÃO foi trocado de lote: "


@dataclass(frozen=True)
class PedidoSemPeca:
    bling_id: int
    numero: str | None  # número do pedido no Bling
    plataforma: str
    integration_id: UUID | None
    conta: str | None  # nome da conta (Integration.name)
    numeroloja: str | None
    skus: tuple[str, ...]
    alerta: str
    prazo: datetime | None
    # Os anúncios que venderam o pedido, como a plataforma disse (vazio = não lidos).
    anuncios: tuple[str, ...] = ()


@dataclass(frozen=True)
class Desligar:
    """Uma linha `desligar` da trilha do pedido (a mais nova de cada anúncio),
    ou o anúncio "ocupado" desta passada (sem linha: tenta de novo)."""

    external_id: str | None
    resultado: str  # ok | pendente | erro | simulado | ignorado | ocupado
    motivo: str | None = None
    erro: str | None = None


# ---- textos (puros) ---------------------------------------------------------------------


def eh_sem_peca(alerta: str | None) -> bool:
    """O aviso do robô de prioridade é o "o .sp não cobre" (não o da fila da NF)?"""
    return bool(alerta) and not alerta.startswith(ALERTA_FLEX_NA_FILA_DA_NF)


def por_que(alerta: str) -> str:
    """O porquê do aviso, sem o começo fixo ("O .sp não cobre este pedido Flex
    e ele NÃO foi trocado de lote: ")."""
    _antes, achou, resto = alerta.partition(_PREFIXO_FALTA)
    return (resto if achou else alerta).strip()


def prazo_txt(prazo: datetime | None, agora: datetime) -> str:
    """O prazo de despacho em horário de Brasília: "hoje até 23:59",
    "amanhã até 14:00" ou "09/12 até 23:59"."""
    if prazo is None:
        return "não lido"
    p = prazo.astimezone(_BRT)
    dias = (p.date() - agora.astimezone(_BRT).date()).days
    quando = {0: "hoje", 1: "amanhã", -1: "ontem (vencido)"}.get(dias, p.strftime("%d/%m"))
    if dias < -1:
        quando += " (vencido)"
    return f"{quando} até {p:%H:%M}"


def anuncios_txt(linhas: Sequence[Desligar]) -> str:
    """O que o sistema fez com o Flex dos anúncios do pedido."""
    if not linhas:
        return "o sistema ainda não mexeu no Flex do anúncio — confira à mão"
    partes = []
    for d in linhas:
        if d.external_id is None:
            porque = (d.motivo or "").partition(": ")[2] or "sem anúncio"
            partes.append(f"o sistema não desligou ({porque}) — desligue o Flex à mão")
            continue
        anuncio = f"anúncio {d.external_id}"
        if d.resultado == "ok":
            partes.append(f"Flex do {anuncio} desligado agora")
        elif d.resultado == "pendente":
            # Revisão de 07/12/2026: a Shopee aceitou, mas a leitura ainda mostra
            # ligado — no caso de hoje ficou 3 h vendendo. Nunca "desligado".
            partes.append(
                f"pedimos para desligar o Flex do {anuncio}, mas a Shopee AINDA MOSTRA "
                "LIGADO — confira no Seller Center e desligue à mão"
            )
        elif d.resultado == "ocupado":
            partes.append(
                f"o sistema ainda está tentando desligar o Flex do {anuncio} — confira em "
                "alguns minutos; se continuar ligado, desligue à mão"
            )
        elif d.resultado == "erro":
            erro = (d.erro or "").strip()[:80]
            partes.append(
                f"NÃO deu para desligar o Flex do {anuncio}"
                + (f" ({erro})" if erro else "")
                + " — o sistema tenta de novo; se continuar, desligue à mão"
            )
        else:
            porque = (d.motivo or "").partition(": ")[2] or d.resultado
            partes.append(f"o sistema não desligou o {anuncio} ({porque}) — desligue à mão")
    return "; ".join(partes)


def texto_aviso(
    p: PedidoSemPeca, linhas: Sequence[Desligar], *, local: flex_local.LocalFlex, agora: datetime
) -> str:
    """O aviso do Threema, curto e em português simples."""
    rotulo = _ROTULO.get(p.plataforma, p.plataforma)
    loja = " ".join(x for x in (rotulo, p.conta) if x)
    onde = "SP" if local.lote == "sp" else local.cidade
    pedido = f"Pedido {p.numero}" if p.numero else f"Pedido (Bling {p.bling_id})"
    return "\n".join(
        [
            f"DaVinci — Flex: pedido SEM peça em {onde}",
            f"{pedido} · {loja}" + (f" {p.numeroloja}" if p.numeroloja else ""),
            f"SKU: {', '.join(p.skus) or '?'}",
            f"Por quê: {por_que(p.alerta)}",
            f"Prazo: {prazo_txt(p.prazo, agora)}",
            f"O aparelho não está em {onde}: decidir enviar de outro estoque ou cancelar.",
            f"Anúncio: {anuncios_txt(linhas)}.",
        ]
    )


# ---- banco ------------------------------------------------------------------------------


async def pedidos_sem_peca(agora: datetime) -> list[PedidoSemPeca]:
    """Os pedidos Flex com o aviso "o .sp não cobre", detectados há no máximo
    `JANELA`, ainda em aberto no Bling (não saíram, não cancelaram) e sem
    acerto de estoque."""
    async with session_scope() as s:
        linhas = (
            (
                await s.execute(
                    select(FlexPedido)
                    .options(undefer(FlexPedido.anuncios))
                    .where(
                        FlexPedido.alerta.is_not(None),
                        FlexPedido.no_sp.is_(False),
                        FlexPedido.acertado_em.is_(None),
                        FlexPedido.detectado_em >= agora - JANELA,
                    )
                )
            )
            .scalars()
            .all()
        )
        linhas = [pf for pf in linhas if eh_sem_peca(pf.alerta)]
        if not linhas:
            return []
        ids = [pf.bling_id for pf in linhas]
        itens: dict[int, list[str]] = defaultdict(list)
        numeros: dict[int, str] = {}
        situacoes: dict[int, set[str]] = defaultdict(set)
        rows = await s.execute(
            select(
                BlingOrder.bling_id, BlingOrder.numero, BlingOrder.item_codigo, BlingOrder.situacao
            )
            .where(BlingOrder.bling_id.in_(ids))
            .order_by(BlingOrder.bling_id, BlingOrder.item_index)
        )
        for bid, numero, codigo, situacao in rows.all():
            bid = int(bid)
            numeros.setdefault(bid, numero)
            if codigo and codigo not in itens[bid]:
                itens[bid].append(codigo)
            situacoes[bid].add(str(situacao or ""))
        contas = {
            i.id: i.name
            for i in (
                await s.execute(
                    select(Integration).where(
                        Integration.id.in_({pf.integration_id for pf in linhas} - {None})
                    )
                )
            )
            .scalars()
            .all()
        }
    out = []
    for pf in linhas:
        if pf.bling_id not in numeros:
            continue  # o espelho do Bling ainda não chegou
        if situacoes[pf.bling_id] & set(flex_motor.SITUACOES_FECHADAS):
            continue
        out.append(
            PedidoSemPeca(
                bling_id=pf.bling_id,
                numero=numeros[pf.bling_id],
                plataforma=pf.plataforma,
                integration_id=pf.integration_id,
                conta=contas.get(pf.integration_id),
                numeroloja=pf.numeroloja,
                skus=tuple(itens[pf.bling_id]),
                alerta=pf.alerta or "",
                prazo=pf.prazo,
                anuncios=tuple(pf.anuncios or ()),
            )
        )
    return out


async def _trilha(bling_ids: Sequence[int]) -> tuple[dict[int, list[FlexLog]], set[int]]:
    """As linhas `desligar` de cada pedido (mais velha primeiro) e os pedidos
    já avisados no Threema."""
    desligar: dict[int, list[FlexLog]] = defaultdict(list)
    avisados: set[int] = set()
    if not bling_ids:
        return desligar, avisados
    async with session_scope() as s:
        rows = await s.execute(
            select(FlexLog)
            .where(
                FlexLog.bling_id.in_(list(bling_ids)),
                FlexLog.acao.in_(("desligar", "pedido_sem_sp")),
            )
            .order_by(FlexLog.id)
        )
        for r in rows.scalars().all():
            if r.acao == "desligar":
                desligar[int(r.bling_id)].append(r)
            elif (r.motivo or "").startswith(MOTIVO_AVISO):
                avisados.add(int(r.bling_id))
    return desligar, avisados


def resolvidos(linhas: Sequence[FlexLog]) -> set[str | None]:
    """Os anúncios do pedido que não precisam de outra tentativa (revisão de
    07/12/2026 — antes a conta era do pedido inteiro, e o "ok" de um anúncio
    encerrava o pedido com outro sem tentar): os que têm linha que não é erro
    (ok, pendente, simulado, ignorado) e os que já erraram
    `TENTATIVAS_DESLIGAR` vezes. None = o "nenhum anúncio" já registrado. O
    anúncio sem linha (ficou "ocupado", ou a passada caiu antes dele) e o só
    com erro voltam na passada seguinte."""
    erros: Counter[str | None] = Counter()
    feitos: set[str | None] = set()
    for r in linhas:
        if r.resultado == "erro":
            erros[r.external_id] += 1
        else:
            feitos.add(r.external_id)
    return feitos | {ext for ext, n in erros.items() if n >= TENTATIVAS_DESLIGAR}


def resumo_dos_anuncios(linhas: Sequence[FlexLog]) -> list[Desligar]:
    """A linha mais nova de cada anúncio, na ordem em que apareceram."""
    por: dict[str | None, Desligar] = {}
    for r in linhas:
        por[r.external_id] = Desligar(r.external_id, r.resultado, r.motivo, r.erro)
    return list(por.values())


async def _registrar_aviso(p: PedidoSemPeca, resultado: str, motivo: str) -> None:
    async with session_scope() as s:
        s.add(
            FlexLog(
                integration_id=p.integration_id,
                plataforma=p.plataforma,
                bling_id=p.bling_id,
                sku=", ".join(p.skus) or None,
                acao="pedido_sem_sp",
                modo=flex_config.modo(),
                resultado=resultado,
                motivo=f"{MOTIVO_AVISO}: {motivo}"[:500],
            )
        )


async def _avisar(p: PedidoSemPeca, texto: str) -> bool:
    """Manda pelo Cadastro e deixa a marca na trilha. False = falhou de
    passagem (rede): sem marca, a próxima passada tenta de novo."""
    try:
        res = await threema_envios.enviar(K.LOGISTICA_FLEX_SEM_SP, texto)
    except threema.ThreemaConfigError as exc:
        await _registrar_aviso(p, "erro", f"canal sem configuração ({str(exc)[:200]})")
        return True
    except Exception as exc:  # noqa: BLE001 — aviso é best-effort; tenta na próxima
        logger.warning("flex_sem_peca_threema_falhou", pedido=p.numero, erro=str(exc)[:200])
        return False
    motivo = res.get("motivo")
    if motivo == threema_envios.DESLIGADO:
        await _registrar_aviso(p, "ignorado", "desligado em Cadastros › Envios Threema")
    elif motivo == "sem_destinatarios":
        await _registrar_aviso(p, "erro", "ninguém para receber")
    elif res.get("sent"):
        n = len(res["sent"])
        await _registrar_aviso(p, "ok", f"enviado a {n} pessoa(s)")
    else:
        logger.warning("flex_sem_peca_threema_nao_saiu", pedido=p.numero, falhou=res.get("failed"))
        return False
    return True


# ---- a passada --------------------------------------------------------------------------


async def tratar(*, agora: datetime | None = None) -> dict:
    """A passada: desliga (A) e avisa (B) cada pedido Flex sem peça no local,
    uma vez por pedido. Uma passada de cada vez; best-effort por pedido."""
    agora = agora or datetime.now(UTC)
    resumo = {"pedidos": 0, "desligar": 0, "avisados": 0}
    await flex_config.carregar()
    async with session_scope() as trava:
        livre = (
            await trava.execute(
                text("SELECT pg_try_advisory_xact_lock(:ns, :k)"),
                {"ns": SYNC_NAMESPACE, "k": _LOCK_KEY},
            )
        ).scalar()
        if not livre:
            resumo["ocupado"] = 1
            return resumo
        pedidos = await pedidos_sem_peca(agora)
        resumo["pedidos"] = len(pedidos)
        if not pedidos:
            return resumo
        desligar, avisados = await _trilha([p.bling_id for p in pedidos])
        local = await flex_local.carregar()
        for p in pedidos:
            try:
                # Por anúncio (revisão de 07/12/2026): só os que ainda não foram
                # tratados. Sem nada a fazer, o motor sai sem trilha nova.
                ocupados: list[str] = []
                try:
                    feito = await flex_motor.desligar_pela_venda(
                        bling_id=p.bling_id,
                        numero=p.numero,
                        integration_id=p.integration_id,
                        plataforma=p.plataforma,
                        codigos=p.skus,
                        anuncios=p.anuncios,
                        pular=resolvidos(desligar[p.bling_id]),
                    )
                except Exception:  # noqa: BLE001 — o aviso sai mesmo assim
                    logger.exception("flex_sem_peca_desligar_falhou", pedido=p.numero)
                else:
                    if feito["resultado"] != flex_motor.VENDA_NADA:
                        resumo["desligar"] += 1
                    ocupados = [e for e, t in feito["anuncios"] if t == "ocupado"]
                if p.bling_id in avisados:
                    continue
                # O aviso sai já nesta passada: o anúncio "ocupado" (outro
                # processo nele) entra como "ainda tentando" e é refeito na
                # passada seguinte.
                linhas, _ = await _trilha([p.bling_id])
                por_anuncio = {d.external_id: d for d in resumo_dos_anuncios(linhas[p.bling_id])}
                por_anuncio.update({e: Desligar(e, "ocupado") for e in ocupados})
                texto = texto_aviso(p, list(por_anuncio.values()), local=local, agora=agora)
                if await _avisar(p, texto):
                    resumo["avisados"] += 1
            except Exception:  # noqa: BLE001 — um pedido não segura os outros
                logger.exception("flex_sem_peca_pedido_falhou", pedido=p.numero)
    if resumo["desligar"] or resumo["avisados"]:
        logger.info("flex_sem_peca", **resumo)
    return resumo
