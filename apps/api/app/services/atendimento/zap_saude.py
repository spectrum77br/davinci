"""Zap (WhatsApp Cloud API) — a SAÚDE, os ALARMES e a LIMPEZA (RF10, Onda 4).

Desenho: `docs/zap/desenho.md` §12 "Onda 4" (a lista dos alarmes), §5.1
(alarme de assinatura por proporção), §10.1 (token), §10.2 (webhook e
inscrição), §10.5 (retenção). 27/10/2026.

Três partes:

1. **Os alarmes** (`calcular`) — o retrato de AGORA, só do banco e do Redis
   (nada vai à Meta): a tela "Números do WhatsApp" mostra a mesma lista que o
   cron avisa. Um alarme quando:
     - há falha de assinatura de um app E nenhum evento válido dele no mesmo
       período (proporção: um estranho com curl gera falhas, mas não para os
       eventos verdadeiros; a URL ou a chave erradas param todos);
     - a fila de eventos está parada há mais de 10 min;
     - há mídia a menos de 24 h de expirar na Meta sem ter sido baixada;
     - o token caiu, vence em 7 dias ou a inspeção diária falhou;
     - a Meta restringiu o número (368/131048, conta restrita) ou a qualidade
       caiu (amarela/vermelha, FLAGGED/DOWNGRADE);
     - o `webhook_configuration` do número ou da WABA aponta para outro lugar,
       ou há outro app inscrito na WABA (o do Duoke que ficou lá) — ou o
       nosso não está inscrito;
     - as respostas do mês chegam a 800 e a 1.000, ou o dia chega a 70 % do
       teto do número;
     - um número `ativo` fica calado, em horário comercial, mais tempo do que
       o ritmo DELE (ou o do app inteiro) explica ("a Meta parou de mandar?"
       — `silencios`, 11/11/2026).

2. **O cron `atendimento_zap_saude`** (`rodada`, a cada 15 min, só com a
   leitura do Zap ligada): renova da Meta o que só ela sabe (`renovar_da_meta`
   — só GET: a inspeção do token uma vez por dia, os apps inscritos e a saúde
   de cada número com o `webhook_configuration`), calcula os alarmes e AVISA
   os administradores (`avisar`: o Alerta ADM do DaVinci, no sino; M-20:
   sem Telegram; um por alarme por dia). O alarme de assinatura também roda no
   `webhook_signature_alert_scan` do worker (sem a chave: falha de
   assinatura importa antes de ligar a leitura) — com a MESMA chave de
   dedupe, nunca em dobro.

3. **O cron `atendimento_zap_limpeza`** (`limpeza`, uma vez por dia, só com a
   leitura do Zap ligada): a retenção do §10.5 — a mídia passada dos 180 dias
   perde o arquivo e o balão diz "mídia expirada" (`zap_midia.apagar_vencidas`,
   registro `apagada`); os eventos PROCESSADOS com mais de 30 dias somem (o
   pendente fica: apagar o que não foi processado perderia mensagem calado —
   o alarme da fila parada avisa); as sobras de download de um worker que
   caiu (`_partes/*.parte`) com mais de 1 dia.

Nada aqui leva texto do cliente, telefone ou token para o log ou o alerta: só
o nome do número/conta/app da tela, contagens e a frase.
"""

from __future__ import annotations

import math
import time
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import (
    AlertSeverity,
    AlertType,
    AtendimentoCanal,
    AtendimentoConversa,
    AtendimentoMensagem,
    AtendimentoZapApp,
    AtendimentoZapConta,
    AtendimentoZapEvento,
    AtendimentoZapMidia,
    AtendimentoZapNumero,
)
from app.services.atendimento import (
    zap,
    zap_api,
    zap_cadastro,
    zap_contas,
    zap_entrada,
    zap_erros,
    zap_midia,
)
from app.services.atendimento.constantes import AUTOR_CLIENTE

logger = structlog.get_logger()

_SP = ZoneInfo("America/Sao_Paulo")

# ── As réguas ─────────────────────────────────────────────────────────────
# Assinatura: falhas do app (o contador do Redis vive 1 h desde a última) e
# nenhum evento válido dele na mesma hora. 3, não 1: um curl perdido à noite,
# com o número quieto, não vira alarme; a chave errada gera uma falha por
# mensagem (e a Meta reenvia).
ASSINATURA_MINIMO = 3
ASSINATURA_JANELA = timedelta(hours=1)
FILA_PARADA = timedelta(minutes=10)
MIDIA_AVISO = timedelta(hours=24)
TOKEN_AVISO = timedelta(days=7)
INSPECAO_A_CADA = timedelta(hours=24)
TETO_AVISO = 0.7
# O silêncio de estranhar (11/11/2026). Antes: número ativo com movimento em
# 24 h e 3 h sem webhook = alarme. Com 1 a 5 mensagens de cliente por dia (o
# normal dos números em 11/11), isso ficava aceso quase o dia todo — 80 h de
# aviso em 12 dias no Inova, 60 h no Site Poofy, sem falha nenhuma (o "Testar
# conexão" dava ok). Agora o limite é o RITMO do número (`limite_do_silencio`):
# `p` = a fração das horas comerciais da última semana que tiveram mensagem de
# cliente; um silêncio de `h` horas comerciais tem chance (1 − p)^h nesse
# ritmo, e só alarma abaixo de 1 % — nunca antes de 3 h (`SEM_WEBHOOK`).
# Três relógios (`silencios`): o número, o app (o webhook é do app) e TODOS os
# números somados (o webhook do DaVinci fora do ar cala todos juntos). Medido
# no histórico real de 30/10 a 11/11: 12 dias, 220 mensagens de cliente em 21
# números — a regra antiga deu ~600 h de aviso; esta, 2 h por número e 1 h no
# total, que acusaria o WhatsApp inteiro parado em 4 a 9 h comerciais.
SEM_WEBHOOK = timedelta(hours=3)
SILENCIO_CHANCE = 0.01
SILENCIO_JANELA = timedelta(days=7)
# Menos de um dia comercial de história antes do silêncio: sem base (não alarma).
SILENCIO_BASE_MINIMA_H = 12.0
# Menos de 8 horas comerciais com mensagem na história: ritmo de menos para
# julgar (com 3 ou 4 mensagens soltas o `p` sai inflado e acusa à toa — o Nexus,
# 4 mensagens desde 06/11, acusaria depois de 39 h calado).
SILENCIO_MINIMO_DE_HORAS = 8
# Horário comercial (SP): segunda a sábado, das 8 h às 20 h.
HORA_ABRE, HORA_FECHA = 8, 20
QUALIDADE_RUIM = ("YELLOW", "RED")
EVENTO_QUALIDADE_RUIM = ("FLAGGED", "DOWNGRADE")

# A rodada (uma por vez) e a retenção.
CHAVE_TRAVA = "zap:saude:trava"
TRAVA_TTL_S = 840
LIMPEZA_LOTE = 500
LIMPEZA_MAX_LOTES = 40
PARTES_IDADE = timedelta(days=1)

# Os códigos (a tela e o Alerta usam os mesmos).
A_ASSINATURA = "assinatura_falhando"
A_FILA = "fila_parada"
A_MIDIA = "midia_vai_expirar"
A_TOKEN_INVALIDO = "token_invalido"  # noqa: S105 — código do alarme, não segredo
A_TOKEN_VENCENDO = "token_vencendo"  # noqa: S105
A_TOKEN_NAO_CONFERIDO = "token_nao_conferido"  # noqa: S105
A_RESTRITO = "numero_restrito"
# A Meta devolveu a conta e o envio espera o administrador (08/12/2026).
A_DEVOLVIDA = "conta_devolvida"
A_ERRO_NUMERO = "numero_com_erro"
A_QUALIDADE = "qualidade_caiu"
A_WEBHOOK = "webhook_em_outro_lugar"
A_OUTRO_APP = "outro_app_inscrito"
A_NAO_INSCRITO = "app_nao_inscrito"
A_RESPOSTAS_800 = "respostas_800"
A_RESPOSTAS_1000 = "respostas_1000"
A_TETO = "teto_70"
A_SEM_WEBHOOK = "sem_webhook"
# O que o `GET /{pnid}` mostrou (revisão de 27/10/2026, `zap_cadastro.problemas_do_numero`).
A_NAO_REGISTRADO = "numero_nao_registrado"
A_STATUS_META = "numero_status_meta"
A_NOME_RECUSADO = "nome_recusado"
A_WEBHOOK_NAO_CONFERIDO = "webhook_nao_conferido"

ERRO = "erro"
AVISO = "aviso"


@dataclass(frozen=True)
class Alerta:
    """Um alarme do Zap (o que a tela lista e o que o cron avisa)."""

    codigo: str
    nivel: str  # "erro" | "aviso"
    frase: str
    app_ref: UUID | None = None
    conta_ref: UUID | None = None
    numero_ref: UUID | None = None

    @property
    def chave(self) -> str:
        alvo = self.numero_ref or self.conta_ref or self.app_ref or "geral"
        return f"{self.codigo}:{alvo}"


def _agora() -> datetime:
    return datetime.now(UTC)


def _utc(quando: datetime | None) -> datetime | None:
    if quando is None:
        return None
    return quando if quando.tzinfo else quando.replace(tzinfo=UTC)


def _data(bruto: object) -> datetime | None:
    if not isinstance(bruto, str) or not bruto:
        return None
    try:
        return _utc(datetime.fromisoformat(bruto))
    except ValueError:
        return None


def em_horario_comercial(agora: datetime) -> bool:
    """Segunda a sábado, das 8 h às 20 h (São Paulo). PURA."""
    local = agora.astimezone(_SP)
    return local.weekday() < 6 and HORA_ABRE <= local.hour < HORA_FECHA


def nome_do_numero(numero: AtendimentoZapNumero) -> str:
    return numero.nome_na_barra or numero.verified_name or numero.display_phone_number


def nome_da_conta(conta: AtendimentoZapConta) -> str:
    return conta.nome or f"conta {conta.waba_id}"


def nome_do_app(app: AtendimentoZapApp) -> str:
    return app.nome or f"app {app.app_id}"


def _redis(redis_cli: Any = None) -> Any:
    if redis_cli is not None:
        return redis_cli
    from app import redis_client

    return redis_client.redis


async def falhas_de_assinatura(app_refs: list[UUID], *, redis_cli: Any = None) -> dict[UUID, int]:
    """O contador de falha de assinatura de cada app (Redis). Sem Redis: zero (não alarma)."""
    cli = _redis(redis_cli)
    out: dict[UUID, int] = {}
    for ref in app_refs:
        try:
            bruto = await cli.get(zap_contas.CHAVE_FALHA_ASSINATURA_APP.format(app_ref=ref))
        except Exception as exc:  # noqa: BLE001 — o alarme é acessório
            logger.warning("zap_saude_redis_falhou", err=type(exc).__name__)
            return {}
        try:
            out[ref] = int(bruto or 0)
        except (TypeError, ValueError):
            out[ref] = 0
    return out


def assinatura_falhando(app: AtendimentoZapApp, falhas: int, agora: datetime) -> bool:
    """Falhas suficientes E nenhum evento válido do app na última hora. PURA."""
    if falhas < ASSINATURA_MINIMO:
        return False
    ultimo = _utc(app.ultimo_evento_em)
    return ultimo is None or agora - ultimo > ASSINATURA_JANELA


# ── O silêncio de estranhar (11/11/2026) ──────────────────────────────────


@dataclass(frozen=True)
class Silencio:
    """Um silêncio agora, medido no ritmo da história antes dele."""

    estranho: bool
    horas: float  # horas comerciais calado (desde o último sinal)
    limite_h: float | None  # a partir de quantas horas comerciais estranhar (None = sem base)
    ativas: int  # horas comerciais da história com mensagem de cliente
    base_h: float  # horas comerciais da história
    escopo: str = "numero"  # numero | app (o app inteiro calado) | geral (todos os números)
    desde: datetime | None = None  # o último sinal (de onde conta o silêncio)

    @property
    def pelo_app(self) -> bool:
        return self.escopo == ESCOPO_APP


ESCOPO_NUMERO, ESCOPO_APP, ESCOPO_GERAL = "numero", "app", "geral"


@dataclass(frozen=True)
class Silencios:
    """O que `silencios` devolve: o de cada número ativo e o de todos somados."""

    por_numero: dict[UUID, Silencio]
    # Todos os números ativos somados (o webhook do DaVinci fora do ar cala
    # todos juntos). None com menos de dois apps — aí o do app já cobre.
    geral: Silencio | None = None


def horas_comerciais(inicio: datetime, fim: datetime) -> float:
    """Quantas horas de [inicio, fim) caem no horário comercial (SP). PURA."""
    inicio, fim = _utc(inicio), _utc(fim)
    if inicio is None or fim is None or fim <= inicio:
        return 0.0
    total = 0.0
    dia = inicio.astimezone(_SP).date()
    ultimo = fim.astimezone(_SP).date()
    while dia <= ultimo:
        if dia.weekday() < 6:
            abre = datetime(dia.year, dia.month, dia.day, HORA_ABRE, tzinfo=_SP)
            fecha = datetime(dia.year, dia.month, dia.day, HORA_FECHA, tzinfo=_SP)
            de, ate = max(abre, inicio), min(fecha, fim)
            if ate > de:
                total += (ate - de).total_seconds() / 3600
        dia += timedelta(days=1)
    return total


def _hora_comercial(quando: datetime) -> tuple[date, int] | None:
    """A hora comercial (dia, hora em SP) em que `quando` cai; fora dela, None. PURA."""
    local = (_utc(quando) or quando).astimezone(_SP)
    if local.weekday() < 6 and HORA_ABRE <= local.hour < HORA_FECHA:
        return local.date(), local.hour
    return None


def limite_do_silencio(ativas: int, base_h: float) -> float | None:
    """A partir de quantas horas comerciais calado o silêncio é de estranhar. PURA.

    `p` = `ativas / base_h`, a fração das horas comerciais da história que
    tiveram mensagem de cliente (a hora, não a mensagem: o cliente que manda
    cinco seguidas conta uma vez). Calado `h` horas, a chance no ritmo do
    número é (1 − p)^h: o limite é o `h` em que ela cai abaixo de
    `SILENCIO_CHANCE` — nunca menos de `SEM_WEBHOOK`. História curta (menos de
    `SILENCIO_BASE_MINIMA_H`) ou com menos de `SILENCIO_MINIMO_DE_HORAS` horas
    com mensagem: None (ritmo de menos para julgar, não alarma).
    """
    if ativas < SILENCIO_MINIMO_DE_HORAS or base_h < SILENCIO_BASE_MINIMA_H:
        return None
    piso = SEM_WEBHOOK.total_seconds() / 3600
    p = ativas / base_h
    if p >= 1:
        return piso
    return max(piso, math.log(SILENCIO_CHANCE) / math.log(1 - p))


def avaliar_silencio(
    desde: datetime | None,
    agora: datetime,
    recebidas: Iterable[datetime],
    inicio: datetime | None,
    *,
    historia_ate: datetime | None = None,
) -> Silencio:
    """O silêncio desde `desde`, no ritmo da semana ANTES do último sinal real. PURA.

    `desde` é de onde conta o silêncio: o último sinal, ou o "Testar conexão"
    que deu ok depois dele. `historia_ate` é o último sinal REAL (sem o teste;
    padrão: `desde`) — a história do ritmo é a semana que termina nele
    (`SILENCIO_JANELA`, nunca antes de `inicio`, o número cadastrado). Ancorada
    no sinal e não em `agora`: o trecho calado nunca entra na conta (senão o
    próprio silêncio — ou o teste que zerou a conta — baixaria o ritmo e
    calaria o alarme), e a história não encolhe enquanto o silêncio cresce
    (encolhendo, a última mensagem pesava cada vez mais e o limite caía —
    revisão de 11/11). Sem sinal real há mais de uma semana: sem base, não alarma.
    """
    desde = _utc(desde)
    if desde is None:
        return Silencio(False, 0.0, None, 0, 0.0)
    desde = min(desde, agora)
    corte = min(_utc(historia_ate) or desde, desde)
    calado = horas_comerciais(desde, agora)
    if agora - corte > SILENCIO_JANELA:
        return Silencio(False, calado, None, 0, 0.0, desde=desde)
    ini = corte - SILENCIO_JANELA
    if inicio is not None:
        ini = max(ini, _utc(inicio) or ini)
    base = horas_comerciais(ini, corte)
    horas = set()
    for quando in recebidas:
        q = _utc(quando)
        if q is not None and ini <= q <= corte:
            hora = _hora_comercial(q)
            if hora is not None:
                horas.add(hora)
    limite = limite_do_silencio(len(horas), base)
    return Silencio(
        limite is not None and calado >= limite, calado, limite, len(horas), base, desde=desde
    )


def _mais_novo(*datas: datetime | None) -> datetime | None:
    validas = [d for d in (_utc(x) for x in datas) if d is not None]
    return max(validas) if validas else None


def teste_ok_em(numero: AtendimentoZapNumero) -> datetime | None:
    """Quando o "Testar conexão" deste número deu ok pela última vez (`zap_cadastro.testar`)."""
    return _data((numero.saude or {}).get("teste_ok_em"))


async def _recebidas(
    session: AsyncSession, canal_ids: list[UUID], agora: datetime
) -> dict[UUID, list[datetime]]:
    """Os horários das mensagens de CLIENTE de cada canal na janela (só leitura)."""
    if not canal_ids:
        return {}
    quando = func.coalesce(AtendimentoMensagem.enviada_em, AtendimentoMensagem.created_at)
    linhas = await session.execute(
        select(AtendimentoConversa.canal_id, quando)
        .join(AtendimentoConversa, AtendimentoConversa.id == AtendimentoMensagem.conversa_id)
        .where(
            AtendimentoConversa.canal_id.in_(canal_ids),
            AtendimentoMensagem.autor == AUTOR_CLIENTE,
            # Duas janelas: a história é a semana antes do último sinal, que
            # pode ter sido até uma semana atrás (`avaliar_silencio`).
            quando >= agora - 2 * SILENCIO_JANELA,
            quando <= agora,
        )
    )
    out: dict[UUID, list[datetime]] = defaultdict(list)
    for canal_id, em in linhas.all():
        out[canal_id].append(em)
    return out


async def silencios(
    session: AsyncSession, numeros: list[AtendimentoZapNumero], agora: datetime
) -> Silencios:
    """O silêncio dos números ATIVOS com canal — o alarme "nenhuma mensagem chega".

    Três relógios:
    - o do NÚMERO: desde o último sinal dele (evento da Meta, mensagem
      recebida, ou o "Testar conexão" que deu ok — o dono conferiu, a conta
      recomeça dali), no ritmo dele;
    - o do APP: o webhook é do app — se a Meta parou de mandar para ele, todos
      os números dele calam juntos. Desde o último evento de qualquer número do
      app (ou o teste ok de QUALQUER número dele: a condição é a mesma para
      todos), no ritmo SOMADO deles. Basta um dos dois estranhar;
    - o GERAL (`Silencios.geral`): todos os números somados, desde o último
      evento de qualquer um — o webhook do DaVinci fora do ar. É o que acusa
      cedo (4 a 9 h comerciais no ritmo de 11/11): número a número, o
      movimento é pouco demais para julgar. O "Testar conexão" NÃO zera este:
      ele lê a configuração na Meta e não enxerga o nosso webhook fora do ar.
    O teste só move o começo da contagem: o ritmo é sempre o da semana antes
    do último sinal REAL (`historia_ate`).
    A configuração (inscrição, webhook do número, token) o cron confere a cada
    rodada, com alarme próprio: este é só o "a Meta parou de mandar sem nada
    mudar". Não olha o horário comercial (quem chama decide). Só leitura.
    """
    ativos = [n for n in numeros if n.etapa == "ativo" and n.canal_id is not None]
    if not ativos:
        return Silencios({})
    canal_ids = [n.canal_id for n in ativos]
    canal_ok = dict(
        (
            await session.execute(
                select(AtendimentoCanal.id, AtendimentoCanal.ultimo_ok_em).where(
                    AtendimentoCanal.id.in_(canal_ids)
                )
            )
        ).all()
    )
    recebidas = await _recebidas(session, canal_ids, agora)
    conta_app = dict(
        (
            await session.execute(
                select(AtendimentoZapConta.id, AtendimentoZapConta.app_ref).where(
                    AtendimentoZapConta.id.in_({n.conta_ref for n in ativos})
                )
            )
        ).all()
    )
    evento_do_app = dict(
        (
            await session.execute(
                select(AtendimentoZapApp.id, AtendimentoZapApp.ultimo_evento_em).where(
                    AtendimentoZapApp.id.in_(set(conta_app.values()))
                )
            )
        ).all()
    )
    sinal: dict[UUID, datetime | None] = {}
    por_app: dict[UUID, list[AtendimentoZapNumero]] = defaultdict(list)
    for n in ativos:
        sinal[n.id] = _mais_novo(n.ultimo_ok_em, n.ultimo_recebido_em, canal_ok.get(n.canal_id))
        app_ref = conta_app.get(n.conta_ref)
        if app_ref is not None:
            por_app[app_ref].append(n)
    testes = {n.id: teste_ok_em(n) for n in ativos}
    out: dict[UUID, Silencio] = {}
    for n in ativos:
        silencio = avaliar_silencio(
            _mais_novo(sinal[n.id], testes[n.id]),
            agora,
            recebidas.get(n.canal_id, ()),
            n.created_at,
            historia_ate=sinal[n.id],
        )
        app_ref = conta_app.get(n.conta_ref)
        irmaos = por_app.get(app_ref, []) if app_ref is not None else []
        if not silencio.estranho and len(irmaos) > 1:
            sinal_do_app = _mais_novo(*(sinal[i.id] for i in irmaos), evento_do_app.get(app_ref))
            do_app = avaliar_silencio(
                _mais_novo(sinal_do_app, *(testes[i.id] for i in irmaos)),
                agora,
                [t for i in irmaos for t in recebidas.get(i.canal_id, ())],
                min((i.created_at for i in irmaos if i.created_at is not None), default=None),
                historia_ate=sinal_do_app,
            )
            if do_app.estranho:
                silencio = replace(do_app, escopo=ESCOPO_APP)
        out[n.id] = silencio
    geral = None
    if len(por_app) > 1:
        criados = [n.created_at for n in ativos if n.created_at is not None]
        geral = replace(
            avaliar_silencio(
                _mais_novo(*sinal.values(), *evento_do_app.values()),
                agora,
                [t for lista in recebidas.values() for t in lista],
                min(criados, default=None),
            ),
            escopo=ESCOPO_GERAL,
        )
    return Silencios(out, geral)


def ritmo_em_texto(s: Silencio) -> str:
    """A conta do alarme em linguagem de operação (sem dado de cliente). PURA."""
    quem = {
        ESCOPO_APP: "os números deste app, somados, tiveram",
        ESCOPO_GERAL: "todos os números, somados, tiveram",
    }.get(s.escopo, "teve")
    # Os dois para baixo (int): o alarme acende com `horas >= limite_h`, então o
    # texto nunca mostra um silêncio menor que o limite (revisão de 11/11).
    limite = f"alarma a partir de {int(s.limite_h)} h" if s.limite_h is not None else "sem base"
    return (
        f"Na semana antes da última mensagem, {quem} mensagem de cliente em {s.ativas} de "
        f"{int(s.base_h)} horas comerciais; calado há {int(s.horas)} h comerciais ({limite})"
    )


# ── A conexão de um número (a "pill" da tela) ─────────────────────────────


def conexao(
    numero: AtendimentoZapNumero,
    conta: AtendimentoZapConta | None,
    app: AtendimentoZapApp | None,
    falhas: int,
    agora: datetime,
) -> tuple[str, str]:
    """(código, frase) da coluna "Conexão" (§8.4), na ordem do que mais pesa. PURA."""
    if conta is not None and conta.status == "token_invalido":
        return "token_vencido", "Token vencido ou revogado"
    if conta is not None and conta.status == "sem_permissao":
        return "token_sem_permissao", "Token sem permissão"
    if app is not None and assinatura_falhando(app, falhas, agora):
        return "assinatura_falhando", "Assinatura falhando"
    if numero.saude_status == "restrito":
        return "restrito", "Restrito pela Meta"
    if numero.saude_status == "erro":
        return "erro", "Erro da Meta"
    problemas = dict(zap_cadastro.problemas_do_numero(numero))
    if zap_cadastro.P_STATUS_META in problemas:
        return "restrito", problemas[zap_cadastro.P_STATUS_META]
    if zap_cadastro.P_NAO_REGISTRADO in problemas:
        if zap_cadastro.fora_da_api_por_escolha(numero):
            # Preparando, Aguardando o Duoke, Pausado, Desligado: estar fora da
            # API é o esperado (o número está no celular de alguém) — não é
            # defeito nem pede o Registrar (Vita, 08/12/2026).
            return "fora_da_api", "Fora da API oficial do WhatsApp (no celular ou sem uso)"
        return "nao_registrado", "Não registrado na API do WhatsApp: use Registrar"
    if (numero.saude or {}).get("webhook_outro"):
        return "webhook_outro", "Mensagens indo para outro lugar"
    if zap_cadastro.P_WEBHOOK_NAO_CONFERIDO in problemas:
        return "webhook_nao_conferido", "Webhook não conferido na última leitura"
    if numero.ultimo_recebido_em is None:
        return "sem_eventos", "Sem eventos ainda"
    return "conectado", "Conectado"


# ── Os alarmes ────────────────────────────────────────────────────────────


def _alertas_do_app(
    apps: list[AtendimentoZapApp], falhas: dict[UUID, int], agora: datetime
) -> list[Alerta]:
    out: list[Alerta] = []
    for app in apps:
        n = falhas.get(app.id, 0)
        if assinatura_falhando(app, n, agora):
            out.append(
                Alerta(
                    A_ASSINATURA,
                    ERRO,
                    f"{nome_do_app(app)}: a Meta mandou {n} aviso(s) que o DaVinci recusou "
                    "(a assinatura não confere) e nenhum chegou certo na última hora. Confira "
                    "se a chave secreta do app é a mesma no DaVinci e na Meta.",
                    app_ref=app.id,
                )
            )
    return out


async def _alerta_da_fila(session: AsyncSession, agora: datetime) -> list[Alerta]:
    """O evento que JÁ devia ter sido processado há mais de 10 min (a fila parada)."""
    devido = func.coalesce(AtendimentoZapEvento.proxima_em, AtendimentoZapEvento.recebido_em)
    mais_velho = await session.scalar(
        select(func.min(devido)).where(
            AtendimentoZapEvento.processado_em.is_(None),
            AtendimentoZapEvento.tipo != zap_entrada.TIPO_IGNORADO,
        )
    )
    mais_velho = _utc(mais_velho)
    if mais_velho is None or agora - mais_velho <= FILA_PARADA:
        return []
    minutos = int((agora - mais_velho).total_seconds() // 60)
    return [
        Alerta(
            A_FILA,
            ERRO,
            f"A fila do WhatsApp está parada: há aviso da Meta esperando há {minutos} min. "
            "Veja se o worker do DaVinci está no ar (as mensagens não estão entrando).",
        )
    ]


async def _alertas_de_midia(
    session: AsyncSession, numeros: dict[UUID, AtendimentoZapNumero], agora: datetime
) -> list[Alerta]:
    linhas = (
        await session.execute(
            select(AtendimentoZapMidia.numero_ref, func.count(AtendimentoZapMidia.id))
            .where(
                AtendimentoZapMidia.direcao == "entrada",
                AtendimentoZapMidia.status.in_((zap_midia.M_PENDENTE, zap_midia.M_BAIXANDO)),
                AtendimentoZapMidia.expira_meta_em.is_not(None),
                AtendimentoZapMidia.expira_meta_em < agora + MIDIA_AVISO,
            )
            .group_by(AtendimentoZapMidia.numero_ref)
        )
    ).all()
    out: list[Alerta] = []
    for ref, n in linhas:
        numero = numeros.get(ref)
        nome = nome_do_numero(numero) if numero is not None else "um número"
        out.append(
            Alerta(
                A_MIDIA,
                AVISO,
                f"{nome}: {int(n)} foto(s)/áudio(s) do cliente vão sumir da Meta em menos de "
                "24 h sem terem sido baixados. Veja o token da conta e se o worker está no ar.",
                numero_ref=ref,
            )
        )
    return out


def _alertas_da_conta(
    conta: AtendimentoZapConta, tem_numero_vivo: bool, agora: datetime
) -> list[Alerta]:
    out: list[Alerta] = []
    nome = nome_da_conta(conta)
    saude = conta.saude or {}
    if conta.status in ("token_invalido", "sem_permissao"):
        out.append(
            Alerta(
                A_TOKEN_INVALIDO,
                ERRO,
                f"{nome}: a conexão com a Meta caiu ({conta.ultimo_erro or conta.status}). "
                "Gere um token novo na Meta e cole em Trocar token.",
                conta_ref=conta.id,
            )
        )
    elif not conta.token_nunca_vence and conta.token_expira_em is not None:
        falta = _utc(conta.token_expira_em) - agora
        if falta < TOKEN_AVISO:
            dias = max(0, falta.days)
            out.append(
                Alerta(
                    A_TOKEN_VENCENDO,
                    ERRO if falta.total_seconds() <= 0 else AVISO,
                    f"{nome}: o token "
                    + ("já venceu" if falta.total_seconds() <= 0 else f"vence em {dias} dia(s)")
                    + ". Gere outro com validade Nunca e cole em Trocar token.",
                    conta_ref=conta.id,
                )
            )
    if saude.get("inspecao_erro") and conta.status not in ("token_invalido", "sem_permissao"):
        out.append(
            Alerta(
                A_TOKEN_NAO_CONFERIDO,
                AVISO,
                f"{nome}: não deu para conferir o token na Meta hoje "
                f"({saude['inspecao_erro']}). Se repetir, use Trocar token.",
                conta_ref=conta.id,
            )
        )
    outros = saude.get("outros_apps") or []
    nosso_fora = saude.get("inscricao_em") and saude.get("nosso_inscrito") is False
    if outros:
        nomes = ", ".join(str(a.get("nome") or a.get("id")) for a in outros if isinstance(a, dict))
        out.append(
            Alerta(
                A_OUTRO_APP,
                ERRO,
                (
                    f"{nome}: o DaVinci NÃO está inscrito e {nomes} está. As mensagens dos "
                    "clientes vão só para lá — peça para removerem o app deles da conta."
                )
                if nosso_fora
                else (
                    f"{nome}: além do DaVinci, está inscrito: {nomes}. As mensagens dos "
                    "clientes também vão para lá — peça para removerem o app deles da conta."
                ),
                conta_ref=conta.id,
            )
        )
    # Independe de haver outro app: sem o nosso inscrito, nada chega ao DaVinci.
    if nosso_fora and tem_numero_vivo:
        out.append(
            Alerta(
                A_NAO_INSCRITO,
                AVISO,
                f"{nome}: o app do DaVinci não está inscrito nesta conta — sem isso nenhuma "
                "mensagem chega. Clique em Inscrever.",
                conta_ref=conta.id,
            )
        )
    return out


# O aviso da devolução fica no sino por este tanto; depois, só a nota na tela.
_DEVOLVIDA_AVISA_POR = timedelta(hours=72)


def _alerta_da_devolucao(numero: AtendimentoZapNumero, agora: datetime) -> Alerta | None:
    """A Meta devolveu a conta e o envio espera o administrador (`zap_erros`). PURA."""
    pausa = zap_erros.pausa_da_conta(numero.saude, numero.saude_status)
    if pausa is None or pausa[0] != zap_erros.PAUSA_DEVOLVIDA or numero.envio_ligado:
        return None
    em = zap_cadastro._data(pausa[1])
    if em is None or agora - em >= _DEVOLVIDA_AVISA_POR:
        return None
    quando = em.astimezone(_SP).strftime("%d/%m às %H:%M")
    return Alerta(
        A_DEVOLVIDA,
        AVISO,
        f"{nome_do_numero(numero)}: a Meta devolveu a conta deste número em {quando}. O envio "
        "continua pausado até o administrador religar (coluna Envio).",
        numero_ref=numero.id,
    )


def _alertas_do_numero(numero: AtendimentoZapNumero, agora: datetime) -> list[Alerta]:
    out: list[Alerta] = []
    nome = nome_do_numero(numero)
    saude = numero.saude or {}
    devolvida = _alerta_da_devolucao(numero, agora)
    if devolvida is not None:
        out.append(devolvida)
    if numero.saude_status == "restrito":
        out.append(
            Alerta(
                A_RESTRITO,
                ERRO,
                f"{nome}: {saude.get('restricao') or 'a Meta restringiu este número'}. "
                + (
                    "O envio continua LIGADO aqui; veja no WhatsApp Manager."
                    if numero.envio_ligado
                    else "O envio foi pausado; veja no WhatsApp Manager."
                ),
                numero_ref=numero.id,
            )
        )
    elif numero.saude_status == "erro":
        erro = saude.get("erro_meta") if isinstance(saude.get("erro_meta"), dict) else {}
        out.append(
            Alerta(
                A_ERRO_NUMERO,
                ERRO,
                f"{nome}: {erro.get('frase') or numero.ultimo_erro or 'erro da Meta no número'}",
                numero_ref=numero.id,
            )
        )
    qualidade = str(saude.get("qualidade") or "").upper()
    evento = str(saude.get("qualidade_evento") or "").upper()
    if qualidade in QUALIDADE_RUIM or evento in EVENTO_QUALIDADE_RUIM:
        cor = {"YELLOW": "amarela", "RED": "vermelha"}.get(qualidade, "em queda")
        out.append(
            Alerta(
                A_QUALIDADE,
                ERRO if qualidade == "RED" else AVISO,
                f"{nome}: a qualidade do número na Meta está {cor}. Muitos clientes bloquearam "
                "ou denunciaram — reveja as últimas respostas antes que a Meta restrinja.",
                numero_ref=numero.id,
            )
        )
    fora = saude.get("webhook_outro") or []
    if fora:
        out.append(
            Alerta(
                A_WEBHOOK,
                ERRO,
                f"{nome}: " + (zap_cadastro.frase_do_webhook(fora) or "webhook em outro lugar"),
                numero_ref=numero.id,
            )
        )
    problemas = dict(zap_cadastro.problemas_do_numero(numero))
    erro_meta = saude.get("erro_meta") if isinstance(saude.get("erro_meta"), dict) else {}
    erro_code = erro_meta.get("code")
    # Fora da API: só nas etapas que mandam (na preparação e na migração é
    # o esperado até o Registrar) e sem repetir o alarme do 131045/133010.
    if (
        zap_cadastro.P_NAO_REGISTRADO in problemas
        and numero.etapa in zap.ETAPAS_QUE_ENVIAM
        and not (
            numero.saude_status == "erro" and erro_code in zap_cadastro.CODIGOS_NAO_REGISTRADO
        )
    ):
        out.append(
            Alerta(
                A_NAO_REGISTRADO,
                ERRO,
                f"{nome}: {problemas[zap_cadastro.P_NAO_REGISTRADO]}.",
                numero_ref=numero.id,
            )
        )
    if zap_cadastro.P_STATUS_META in problemas and numero.saude_status != "restrito":
        out.append(
            Alerta(
                A_STATUS_META,
                ERRO,
                f"{nome}: {problemas[zap_cadastro.P_STATUS_META]}.",
                numero_ref=numero.id,
            )
        )
    for codigo, alarme in (
        (zap_cadastro.P_NOME_RECUSADO, A_NOME_RECUSADO),
        (zap_cadastro.P_WEBHOOK_NAO_CONFERIDO, A_WEBHOOK_NAO_CONFERIDO),
    ):
        if codigo in problemas:
            out.append(Alerta(alarme, AVISO, f"{nome}: {problemas[codigo]}.", numero_ref=numero.id))
    return out


async def _alertas_de_silencio(
    session: AsyncSession, numeros: list[AtendimentoZapNumero], agora: datetime
) -> list[Alerta]:
    """O número ativo calado além do ritmo dele (ou do app inteiro), em horário comercial."""
    if not em_horario_comercial(agora):
        return []
    calados = await silencios(session, numeros, agora)
    out: list[Alerta] = []
    g = calados.geral
    if g is not None and g.estranho:
        out.append(
            Alerta(
                A_SEM_WEBHOOK,
                ERRO,
                f"Nenhum número do WhatsApp recebe nada há {int(g.horas)} h comerciais. O "
                "webhook do DaVinci está no ar? Veja a api e o worker (o Testar conexão "
                f"lê só a Meta e não enxerga isso) ({ritmo_em_texto(g)}.)",
            )
        )
    for n in numeros:
        s = calados.por_numero.get(n.id)
        if s is None or not s.estranho:
            continue
        nome = nome_do_numero(n)
        frase = (
            f"{nome}: nenhum número do mesmo app recebe nada há {int(s.horas)} h comerciais, "
            "e somados eles costumam ter movimento. A Meta parou de mandar para o app? "
            "Use Testar conexão."
            if s.pelo_app
            else f"{nome}: nenhuma mensagem chega há {int(s.horas)} h comerciais, mais do que "
            "o ritmo do número explica. A Meta parou de mandar? Use Testar conexão."
        )
        out.append(Alerta(A_SEM_WEBHOOK, AVISO, f"{frase} ({ritmo_em_texto(s)}.)", numero_ref=n.id))
    return out


async def _alertas_de_volume(
    session: AsyncSession, numeros: list[AtendimentoZapNumero], agora: datetime
) -> list[Alerta]:
    out: list[Alerta] = []
    com_canal = [n for n in numeros if n.canal_id is not None]
    respostas = await zap_entrada.respostas_do_mes(session, [n.canal_id for n in com_canal], agora)
    for n in com_canal:
        nome = nome_do_numero(n)
        todas, cobradas = respostas.get(n.canal_id, (0, 0))
        marcos = sorted(zap_entrada.ALERTAS_RESPOSTAS_MES)
        if todas >= marcos[-1]:
            out.append(
                Alerta(
                    A_RESPOSTAS_1000,
                    ERRO,
                    f"{nome}: {todas} respostas neste mês — passou das {marcos[-1]} grátis; "
                    f"as próximas são cobradas ({cobradas} já cobradas).",
                    numero_ref=n.id,
                )
            )
        elif todas >= marcos[0]:
            out.append(
                Alerta(
                    A_RESPOSTAS_800,
                    AVISO,
                    f"{nome}: {todas} respostas neste mês — perto das {marcos[-1]} grátis.",
                    numero_ref=n.id,
                )
            )
        if n.etapa not in zap.ETAPAS_QUE_ENVIAM:
            continue
        teto = zap.teto_do_numero(n)
        if teto <= 0:
            continue
        hoje = await zap.envios_do_numero_hoje(session, n.canal_id, agora)
        if hoje >= teto * TETO_AVISO:
            out.append(
                Alerta(
                    A_TETO,
                    AVISO if hoje < teto else ERRO,
                    f"{nome}: já mandou {hoje} de {teto} mensagens hoje "
                    f"({int(100 * hoje / teto)}% do teto do dia).",
                    numero_ref=n.id,
                )
            )
    return out


async def calcular(
    session: AsyncSession, *, agora: datetime | None = None, redis_cli: Any = None
) -> list[Alerta]:
    """Os alarmes de AGORA — só banco e Redis (nada vai à Meta). Só leitura."""
    agora = agora or _agora()
    apps = list(
        (await session.execute(select(AtendimentoZapApp).where(AtendimentoZapApp.ativo.is_(True))))
        .scalars()
        .all()
    )
    contas = list((await session.execute(select(AtendimentoZapConta))).scalars().all())
    numeros = list(
        (
            await session.execute(
                select(AtendimentoZapNumero).where(AtendimentoZapNumero.etapa != "desligado")
            )
        )
        .scalars()
        .all()
    )
    falhas = await falhas_de_assinatura([a.id for a in apps], redis_cli=redis_cli)
    out = _alertas_do_app(apps, falhas, agora)
    out += await _alerta_da_fila(session, agora)
    out += await _alertas_de_midia(session, {n.id: n for n in numeros}, agora)
    vivos = {n.conta_ref for n in numeros if n.etapa in ("teste", "migrando", "ativo")}
    for conta in contas:
        out += _alertas_da_conta(conta, conta.id in vivos, agora)
    for numero in numeros:
        out += _alertas_do_numero(numero, agora)
    out += await _alertas_de_silencio(session, numeros, agora)
    out += await _alertas_de_volume(session, numeros, agora)
    return out


async def alarme_assinatura(
    session: AsyncSession, *, agora: datetime | None = None, redis_cli: Any = None
) -> list[Alerta]:
    """Só o alarme de assinatura (o `webhook_signature_alert_scan` do worker chama)."""
    agora = agora or _agora()
    apps = list(
        (await session.execute(select(AtendimentoZapApp).where(AtendimentoZapApp.ativo.is_(True))))
        .scalars()
        .all()
    )
    falhas = await falhas_de_assinatura([a.id for a in apps], redis_cli=redis_cli)
    return _alertas_do_app(apps, falhas, agora)


# ── Avisar ────────────────────────────────────────────────────────────────


_TITULOS = {
    A_ASSINATURA: "assinatura do webhook falhando",
    A_FILA: "fila de mensagens parada",
    A_MIDIA: "mídia do cliente vai expirar",
    A_TOKEN_INVALIDO: "conexão com a Meta caiu",
    A_TOKEN_VENCENDO: "token vencendo",
    A_TOKEN_NAO_CONFERIDO: "token não conferido",
    A_RESTRITO: "número restrito pela Meta",
    A_DEVOLVIDA: "a Meta devolveu a conta do número",
    A_ERRO_NUMERO: "erro da Meta no número",
    A_QUALIDADE: "qualidade do número caiu",
    A_WEBHOOK: "mensagens indo para outro lugar",
    A_OUTRO_APP: "outro app inscrito na conta",
    A_NAO_INSCRITO: "app do DaVinci não inscrito",
    A_RESPOSTAS_800: "800 respostas no mês",
    A_RESPOSTAS_1000: "passou das 1.000 respostas grátis",
    A_TETO: "perto do teto do dia",
    A_SEM_WEBHOOK: "número sem mensagens há horas",
    A_NAO_REGISTRADO: "número fora da API do WhatsApp",
    A_STATUS_META: "número marcado pela Meta",
    A_NOME_RECUSADO: "nome de exibição recusado",
    A_WEBHOOK_NAO_CONFERIDO: "webhook não conferido",
}


async def avisar(
    session: AsyncSession, alertas: list[Alerta], *, agora: datetime | None = None
) -> int:
    """Cada alarme NOVO vira um Alerta ADM do DaVinci, que todo administrador
    vê (M-19, 23/11/2026: um alerta só; antes, uma cópia por administrador).

    Um por alarme por dia (a `dedupe_key`): a tela continua mostrando enquanto
    durar (M-20, 23/11/2026: só no sino, sem Telegram). Devolve quantos
    alarmes foram avisados agora. Não commita.
    """
    if not alertas:
        return 0
    from app.models.alert import ESCOPO_ADM
    from app.services.alerts import emit_alert

    agora = agora or _agora()
    dia = agora.astimezone(_SP).date().isoformat()
    novos = 0
    for a in alertas:
        feito = await emit_alert(
            session,
            type=AlertType.GENERIC,
            severity=AlertSeverity.ERROR if a.nivel == ERRO else AlertSeverity.WARNING,
            title=f"WhatsApp: {_TITULOS.get(a.codigo, a.codigo)}",
            message=a.frase,
            payload={
                "zap": a.codigo,
                "app_ref": str(a.app_ref) if a.app_ref else None,
                "conta_ref": str(a.conta_ref) if a.conta_ref else None,
                "numero_ref": str(a.numero_ref) if a.numero_ref else None,
            },
            dedupe_key=f"zap:{a.chave}:{dia}",
            escopo=ESCOPO_ADM,
        )
        if feito is not None:
            novos += 1
            logger.error("zap_alerta", codigo=a.codigo, alvo=a.chave.split(":", 1)[1])
    return novos


# ── O que só a Meta sabe (o cron; só GET) ─────────────────────────────────


async def _conferir_token(
    session: AsyncSession,
    conta: AtendimentoZapConta,
    app: AtendimentoZapApp,
    token: str,
    *,
    cliente: Any,
    agora: datetime,
) -> None:
    """A inspeção diária ESTRITA. Recusa da Meta marca a conta; "não respondeu" é alerta."""
    try:
        insp = await zap_api.inspecionar_token(
            token, app_id=app.app_id, waba_id=conta.waba_id, cliente=cliente
        )
        if not insp.alvos_detalhados:
            await zap_api.ler_waba(conta.waba_id, token, cliente=cliente)
    except zap_api.ZapApiErro as exc:
        status = None
        if exc.motivo == "invalido":
            status = "token_invalido"
        elif exc.motivo in ("outro_app", "sem_escopo", "sem_waba"):
            status = "sem_permissao"
        elif exc.code is not None:
            efeito = zap_erros.traduzir(exc.code).efeito
            if efeito in (zap_erros.EFEITO_TOKEN_INVALIDO, zap_erros.EFEITO_SEM_PERMISSAO):
                status = efeito
        if status is not None:
            conta.status = status
            conta.ultimo_erro, conta.ultimo_erro_code, conta.ultimo_erro_em = (
                str(exc)[:300],
                exc.code,
                agora,
            )
            logger.error("zap_token_recusado_na_inspecao", conta=str(conta.id), status=status)
        else:
            conta.saude = {
                **(conta.saude or {}),
                "inspecao_erro": str(exc)[:200],
                "inspecao_erro_em": agora.isoformat(),
            }
            logger.warning("zap_inspecao_falhou", conta=str(conta.id))
        return
    zap_cadastro._aplicar_inspecao(conta, insp, agora)


async def renovar_da_meta(
    session: AsyncSession, *, agora: datetime | None = None
) -> dict[str, int]:
    """O cron: inspeção do token (1×/dia), apps inscritos e a saúde de cada número. SÓ GET.

    Um commit por conta e por número: a Meta lenta num não segura o resto.
    Conta com o token caído não vai à Meta (o alarme já diz). Nunca levanta
    pelo erro de UM item: o `rollback` expira TODOS os objetos da sessão,
    então cada volta relê o seu pelo id (`session.get`) e o log do erro usa
    só o id guardado antes — ler atributo expirado no async é MissingGreenlet,
    e a rodada inteira (alarmes inclusive) cairia no primeiro timeout.
    """
    agora = agora or _agora()
    conta_ids = list(
        (
            await session.execute(
                select(AtendimentoZapConta.id).order_by(AtendimentoZapConta.created_at)
            )
        )
        .scalars()
        .all()
    )
    apps_ativos = set(
        (
            await session.execute(
                select(AtendimentoZapApp.id).where(AtendimentoZapApp.ativo.is_(True))
            )
        )
        .scalars()
        .all()
    )
    resumo = {"contas": 0, "numeros": 0, "erros": 0}

    async def _credencial(conta_id: UUID) -> tuple[Any, Any, str] | None:
        conta = await session.get(AtendimentoZapConta, conta_id)
        if conta is None or conta.app_ref not in apps_ativos:
            return None
        app = await session.get(AtendimentoZapApp, conta.app_ref)
        token = zap.token_valido(conta)
        if app is None or token is None:
            return None
        return conta, app, token

    async with zap_api.novo_cliente() as http:
        for conta_id in conta_ids:
            try:
                achado = await _credencial(conta_id)
                if achado is None:
                    continue
                conta, app, token = achado
                conferido = _utc(conta.token_conferido_em)
                if conferido is None or agora - conferido >= INSPECAO_A_CADA:
                    await _conferir_token(session, conta, app, token, cliente=http, agora=agora)
                if zap.token_valido(conta) is not None:
                    await zap_cadastro.conferir_inscricao(
                        session, conta, app, token, cliente=http, agora=agora
                    )
                await session.commit()
                resumo["contas"] += 1
            except Exception as exc:  # noqa: BLE001 — uma conta não derruba as outras
                await session.rollback()
                resumo["erros"] += 1
                logger.warning(
                    "zap_saude_conta_falhou", conta=str(conta_id), err=type(exc).__name__
                )
        numeros = (
            await session.execute(
                select(AtendimentoZapNumero.id, AtendimentoZapNumero.conta_ref)
                .where(AtendimentoZapNumero.etapa != "desligado")
                .order_by(AtendimentoZapNumero.created_at)
            )
        ).all()
        for numero_id, conta_ref in numeros:
            try:
                achado = await _credencial(conta_ref)
                numero = await session.get(AtendimentoZapNumero, numero_id)
                if achado is None or numero is None:
                    continue
                _conta, app, token = achado
                await zap_cadastro.ler_saude_do_numero(
                    session, numero, app, token, cliente=http, agora=agora
                )
                await session.commit()
                resumo["numeros"] += 1
            except Exception as exc:  # noqa: BLE001
                await session.rollback()
                resumo["erros"] += 1
                logger.warning(
                    "zap_saude_numero_falhou", numero=str(numero_id), err=type(exc).__name__
                )
    return resumo


# ── A rodada (o cron de 15 min) ───────────────────────────────────────────


async def rodada(*, agora: datetime | None = None) -> dict | None:
    """O cron `atendimento_zap_saude`. Sai na hora com a leitura do Zap desligada. Nunca levanta."""
    if not zap_entrada.leitura_ligada():
        return None
    import app.db as _db

    cli = _redis()
    token: str | None = uuid4().hex
    try:
        pegou = await cli.set(CHAVE_TRAVA, token, nx=True, ex=TRAVA_TTL_S)
    except Exception:  # noqa: BLE001 — sem Redis, segue (o cron é de 15 min)
        pegou, token = True, None
    if not pegou:
        return {"pulado": "ocupado"}
    try:
        async with _db.SessionLocal() as session:
            meta = await renovar_da_meta(session, agora=agora)
            alertas = await calcular(session, agora=agora)
            avisados = await avisar(session, alertas, agora=agora)
            await session.commit()
    except Exception as exc:  # noqa: BLE001
        logger.error("zap_saude_falhou", err=type(exc).__name__)
        return None
    finally:
        if token is not None:
            try:
                # Só solta a trava que é DESTA rodada (a que passou do TTL não
                # apaga a da rodada seguinte).
                await cli.eval(
                    "if redis.call('get', KEYS[1]) == ARGV[1] then "
                    "return redis.call('del', KEYS[1]) else return 0 end",
                    1,
                    CHAVE_TRAVA,
                    token,
                )
            except Exception:  # noqa: BLE001, S110 — o TTL solta
                pass
    resumo = {"meta": meta, "alertas": len(alertas), "avisados": avisados}
    if alertas:
        logger.info("zap_saude", alertas=len(alertas), avisados=avisados, **meta)
    return resumo


# ── A limpeza (a retenção do §10.5) ───────────────────────────────────────


def _partes_velhas() -> int:
    """As sobras de download (`_partes/*.parte`) de um worker que caiu, com mais de 1 dia.

    Pelo relógio do DISCO (a data do arquivo), não pelo `agora` da rodada.
    """
    pasta = zap_midia.caminho_absoluto(f"{zap_midia.PASTA_TEMP}/x")
    if pasta is None:
        return 0
    pasta = pasta.parent
    if not pasta.is_dir():
        return 0
    corte = time.time() - PARTES_IDADE.total_seconds()
    n = 0
    for arq in pasta.glob(f"*{zap_midia.SUFIXO_TEMP}"):
        try:
            if arq.is_file() and arq.stat().st_mtime < corte:
                arq.unlink(missing_ok=True)
                n += 1
        except OSError as exc:
            logger.warning("zap_limpeza_parte_falhou", err=type(exc).__name__)
    return n


async def limpar(session: AsyncSession, *, agora: datetime | None = None) -> dict[str, int]:
    """A retenção: mídia (180 dias) e eventos PROCESSADOS (30 dias). Commita por lote."""
    agora = agora or _agora()
    s = get_settings()
    midias = 0
    for _ in range(LIMPEZA_MAX_LOTES):
        n = await zap_midia.apagar_vencidas(session, agora=agora, limite=LIMPEZA_LOTE)
        midias += n
        if n < LIMPEZA_LOTE:
            break
    corte = agora - timedelta(days=s.atendimento_zap_retencao_eventos_dias)
    eventos = 0
    for _ in range(LIMPEZA_MAX_LOTES):
        ids = (
            (
                await session.execute(
                    select(AtendimentoZapEvento.id)
                    .where(
                        AtendimentoZapEvento.processado_em.is_not(None),
                        AtendimentoZapEvento.recebido_em < corte,
                    )
                    .limit(LIMPEZA_LOTE * 10)
                )
            )
            .scalars()
            .all()
        )
        if not ids:
            break
        res = await session.execute(
            delete(AtendimentoZapEvento).where(AtendimentoZapEvento.id.in_(ids))
        )
        await session.commit()
        eventos += int(res.rowcount or 0)
    pendentes = int(
        await session.scalar(
            select(func.count(AtendimentoZapEvento.id)).where(
                AtendimentoZapEvento.processado_em.is_(None),
                AtendimentoZapEvento.recebido_em < corte,
            )
        )
        or 0
    )
    await session.rollback()
    if pendentes:
        # Ficam: apagar o que não foi processado perderia mensagem calado.
        logger.warning("zap_limpeza_pendentes_velhos", eventos=pendentes)
    partes = _partes_velhas()
    return {"midias": midias, "eventos": eventos, "pendentes_velhos": pendentes, "partes": partes}


async def limpeza(*, agora: datetime | None = None) -> dict | None:
    """O cron `atendimento_zap_limpeza`. Sai na hora com a leitura do Zap desligada."""
    if not zap_entrada.leitura_ligada():
        return None
    import app.db as _db

    try:
        async with _db.SessionLocal() as session:
            resumo = await limpar(session, agora=agora)
    except Exception as exc:  # noqa: BLE001
        logger.error("zap_limpeza_falhou", err=type(exc).__name__)
        return None
    if any(resumo.values()):
        logger.info("zap_limpeza", **resumo)
    return resumo


__all__ = [
    "Alerta",
    "alarme_assinatura",
    "avisar",
    "calcular",
    "conexao",
    "em_horario_comercial",
    "limpar",
    "limpeza",
    "renovar_da_meta",
    "rodada",
]
