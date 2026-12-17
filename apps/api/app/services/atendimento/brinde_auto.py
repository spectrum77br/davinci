"""O BRINDE AUTOMÁTICO do pedido não pago que foi pago (o dono, 07/12/2026).

"Se a compra foi feita daí já altera no pedidos aqui do DaVinci e Bling adicionando já o
chaveiro … alteração agora é automática pelo sistema caso a compra daquele pedido tenha
sido feita." A oferta do brinde sai 3 h depois do pedido criado e não pago
(`automacoes_catalogo`); quando ESSE pedido chega pago ao espelho do Bling, este módulo
põe o brinde nele sem ninguém clicar. Medido em produção nos 30 dias até 07/12/2026: de
12 pedidos pagos depois da oferta, 4 ganharam o brinde pelo botão (em média 3,2 h
depois) e 8 expiraram sem ele porque ninguém clicou em 12 h.

Este módulo só ESCOLHE os pedidos e chama `brinde.adicionar(..., user=None)`: os passos,
as travas (NF, Margem em análise, rastreio, situação, saldo ao vivo, um PUT só) e o
estado são os do botão (`services/atendimento/brinde.py`), que continua na tela para o
que o sistema não conseguir.

A CHAVE: `atendimento_brinde_auto` (ligada de fábrica: é o pedido do dono). Desligada,
nada aqui toca o banco, e o brinde volta a depender só do botão. Desligar no meio da
rodada para antes do pedido seguinte.

A ESCOLHA (`pedidos_da_rodada`, só banco): a oferta enviada (`ESTADOS_OFERTA_BRINDE`) nos
últimos `JANELA_DA_OFERTA` de um pedido que está no espelho em Em aberto (6), que entrou
há mais de `IDADE_MINIMA` (o robô da prioridade de estoque passa nele primeiro) e há
menos de 12 h (a mesma conta da
trava da NF em `brinde.segurados_pela_oferta`: depois disso a NF segue e o
`expirar_vencidos` registra), sem linha em `atendimento_brindes` ou com o `incerto` que
passa sozinho (`brinde.ERROS_QUE_PASSAM`: o Bling não respondeu). O `incerto` do aviso
de valores (total ou parcelas diferentes) é da pessoa: repetir o clique aceitaria a
diferença. O mais antigo primeiro.

A MEMÓRIA DE CADA PEDIDO (Redis, por schema, some sozinha em `MEMORIA_S`):
  • a recusa que PASSA (`ESPERAS`: Bling fora do ar, Margem em análise, sem saldo…)
    deixa o pedido descansar o tempo dela e a rodada volta a ele;
  • a que NÃO passa (NF emitida, rastreio, desconto em percentual, o Bling recusou…)
    fica para a pessoa: UMA nota interna na conversa e o robô não volta ao pedido;
  • o PUT sem resposta clara (`incerto`) tenta de novo até `MAX_INCERTOS` vezes (cada
    tentativa começa pelo GET e nunca repete o PUT às cegas), depois é da pessoa.
    O total e as parcelas de antes desse PUT ficam guardados (`antes`): se a tentativa
    seguinte achar o brinde já no pedido, compara com eles, e a diferença é da pessoa.
  Sem Redis o pedido não é tocado (sem memória o robô repetiria nota e tentativa a
  cada 2 minutos): fica o botão, e a NF espera as mesmas 12 h.

UMA RODADA POR VEZ (trava no Redis, por schema) e CADA PEDIDO NA SUA SESSÃO: a recusa
ou o erro de um vai para o log e a rodada segue. No máximo `MAX_POR_RODADA` pedidos, e
nenhum começa depois de `ORCAMENTO_S`: o cron roda no segundo 30 dos minutos pares, e o
robô da prioridade de estoque (que reescreve o pedido inteiro em Em aberto) começa no
segundo 0 dos ímpares. Além do relógio, o `adicionar` sem pessoa segura o lock da volta
desse robô (`brinde._sem_o_robo_do_estoque`).

REGISTRO NO WORKER: `atendimento_brinde_auto` em `cron_jobs` e em `functions`.

O log leva só números de pedido, SKUs, códigos e contagens — nada do comprador.
"""

from __future__ import annotations

import json
import time
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import structlog
from sqlalchemy import String, and_, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as _db
from app.config import get_settings
from app.models import AtendimentoAutomacaoRegistro, BlingOrder
from app.models.atendimento_brinde import AtendimentoBrinde
from app.redis_client import redis
from app.services.atendimento import brinde
from app.services.atendimento.automacoes_catalogo import ESTADOS_OFERTA_BRINDE
from app.services.atendimento.constantes import AUTOMACOES_BRINDE

logger = structlog.get_logger()

# As ofertas que a escolha olha (pela hora marcada da oferta): a plataforma cancela o pedido
# não pago em cerca de 1 dia, e o pago chega ao espelho em minutos. A mesma janela de quem
# expira e de quem aparece na lista (`brinde.JANELA`).
JANELA_DA_OFERTA = brinde.JANELA
# O pedido entrou no espelho há pelo menos isto: o robô da prioridade de estoque (minutos
# ímpares) já passou nele uma vez.
IDADE_MINIMA = timedelta(minutes=3)
# Chamadas ao `adicionar` por rodada (cada uma: uns 4 GETs e 1 PUT no Bling).
MAX_POR_RODADA = 5
# Nenhum pedido começa depois disto (s): a rodada começa no segundo 30 do minuto par e o
# robô da prioridade de estoque, no segundo 0 do ímpar.
ORCAMENTO_S = 15.0
# Trava da rodada (por schema) == o `timeout` do cron no worker.
RODADA_TTL_S = 300
_CHAVE_RODADA = "atendimento:brinde_auto:rodada:{}"
# A memória de cada pedido dura mais que a janela de 12 h da trava da NF.
MEMORIA_S = 14 * 3600
# O PUT sem resposta clara: quantas vezes o robô volta ao pedido antes de deixar à pessoa.
MAX_INCERTOS = 3

ERRO_INTERNO = "erro_interno"
INCERTO_PASSAGEIRO = "incerto"
VALORES_DIVERGEM = "valores_divergem"

# A recusa que passa sozinha: quanto o pedido descansa (s). 0 = a rodada seguinte.
ESPERAS: dict[str, int] = {
    "robo_ocupado": 0,
    "bling_indisponivel": 5 * 60,
    "estoque_indisponivel": 5 * 60,
    "ainda_nao_pago": 5 * 60,
    "espere_incerto": 3 * 60,
    INCERTO_PASSAGEIRO: 4 * 60,
    "situacao_mudou": 30 * 60,
    "margem_em_analise": 30 * 60,
    "sem_saldo": 60 * 60,
    ERRO_INTERNO: 30 * 60,
}
# Passa sozinha, mas a equipe pode resolver antes (repor o brinde, pôr outro pelo botão):
# uma nota, uma vez.
AVISAM_UMA_VEZ = frozenset({"sem_saldo"})
# Deixados à pessoa por um motivo que era só do PUT no pedido do Bling: com o brinde entrando
# pelo DaVinci (11/12/2026) o robô volta a esses pedidos, uma vez (`_caducou`).
CADUCAM_SEM_O_BLING = frozenset({"bling_recusou", "incerto_esgotado", "desconto_percentual"})
# Não passa e não precisa de nota: alguém já decidiu, ou não há o que dizer.
SEM_NOTA = frozenset({"sem_oferta", "dispensado"})

# ── O que houve com cada pedido (as chaves do resumo) ─────────────────────
ADICIONADOS = "adicionados"
ESPERAM = "esperam"
DEIXADOS = "deixados"
FALHAS = "falhas"
# ── Por que o pedido ficou fora da rodada (`pulados`) ─────────────────────
DESCANSANDO = "descansando"
DA_PESSOA = "da_pessoa"
SEM_MEMORIA = "sem_memoria"


@dataclass(frozen=True)
class Candidato:
    """Um pedido pago com a oferta enviada e sem o brinde."""

    integration_id: UUID
    pedido: str
    numero: str | None
    conversa_id: UUID | None


def _agora() -> datetime:
    return datetime.now(UTC)


def ligado() -> bool:
    """A chave `atendimento_brinde_auto`. Desligado, nada aqui toca o banco."""
    return bool(get_settings().atendimento_brinde_auto)


# ── A escolha (só banco) ──────────────────────────────────────────────────


async def pedidos_da_rodada(
    session: AsyncSession, *, agora: datetime | None = None
) -> list[Candidato]:
    """Os pedidos pagos com a oferta enviada e sem o brinde, o mais antigo primeiro.

    Só banco — nenhum GET no Bling. A janela é a da trava da NF: pela primeira vez que o
    espelho viu o pedido (`min(created_at)` de todas as linhas dele).
    """
    agora = agora or _agora()
    r = AtendimentoAutomacaoRegistro
    entrou = func.min(BlingOrder.created_at)
    linhas = (
        await session.execute(
            select(
                r.integration_id,
                r.pedido,
                BlingOrder.numero.label("numero"),
                func.max(cast(r.conversa_id, String)).label("conversa"),
                entrou.label("entrou"),
            )
            .join(BlingOrder, BlingOrder.numeroloja == r.pedido)
            .outerjoin(
                AtendimentoBrinde,
                and_(
                    AtendimentoBrinde.integration_id == r.integration_id,
                    AtendimentoBrinde.pedido == r.pedido,
                ),
            )
            .where(
                r.automacao.in_(AUTOMACOES_BRINDE),
                r.estado.in_(ESTADOS_OFERTA_BRINDE),
                # Só as ofertas recentes: a plataforma cancela o não pago em cerca de 1 dia,
                # e a consulta (a cada 2 min) não cresce com o histórico das ofertas.
                r.devido_em >= agora - JANELA_DA_OFERTA,
                or_(
                    AtendimentoBrinde.id.is_(None),
                    and_(
                        AtendimentoBrinde.estado == brinde.INCERTO,
                        AtendimentoBrinde.erro.in_(brinde.ERROS_QUE_PASSAM),
                    ),
                ),
            )
            # Por pedido do Bling, como a trava da NF: o cancelado antigo com o mesmo nº da
            # loja não envelhece o pedido vivo.
            .group_by(r.integration_id, r.pedido, BlingOrder.numero)
            .having(
                entrou > agora - brinde._prazo(),
                entrou <= agora - IDADE_MINIMA,
                func.bool_and(BlingOrder.situacao == brinde.SITUACAO_EM_ABERTO),
            )
            .order_by(entrou, r.pedido)
        )
    ).all()
    saida: list[Candidato] = []
    vistos: set[tuple[UUID, str]] = set()
    for x in linhas:
        # Dois pedidos vivos com o mesmo nº da loja: uma chamada só (ela ouve `pedido_em_dobro`).
        if (x.integration_id, x.pedido) in vistos:
            continue
        vistos.add((x.integration_id, x.pedido))
        saida.append(
            Candidato(
                integration_id=x.integration_id,
                pedido=x.pedido,
                numero=x.numero,
                conversa_id=UUID(x.conversa) if x.conversa else None,
            )
        )
    return saida


# ── A memória de cada pedido (Redis) ──────────────────────────────────────


def _caducou(fim: Any) -> bool:
    """O pedido foi deixado à pessoa por um motivo que só existia no PUT do Bling, e o brinde
    agora entra pelo DaVinci (11/12/2026): a marca não vale mais. PURA (lê só a chave)."""
    if brinde._pelo_bling():
        return False
    code = fim.decode() if isinstance(fim, bytes) else str(fim)
    return code in CADUCAM_SEM_O_BLING


def _chave(tipo: str, c: Candidato) -> str:
    schema = get_settings().database_schema
    return f"atendimento:brinde_auto:{schema}:{tipo}:{c.integration_id}:{c.pedido}"


async def _fora_da_rodada(c: Candidato) -> str | None:
    """Por que a rodada não toca este pedido agora (None = pode tentar)."""
    try:
        fim = await redis.get(_chave("fim", c))
        if fim is not None and _caducou(fim):
            # O motivo era do pedido do Bling, e o brinde não passa mais por lá: tenta de novo. A
            # marca sai (a próxima, se houver, é a de agora, com a nota dela).
            await redis.delete(_chave("fim", c))
            logger.info("atendimento_brinde_auto_volta_ao_pedido", pedido=c.pedido)
            fim = None
        if fim is not None:
            return DA_PESSOA
        if await redis.get(_chave("espera", c)) is not None:
            return DESCANSANDO
    except Exception as e:  # noqa: BLE001 — sem memória, não toca
        logger.warning("atendimento_brinde_auto_memoria_indisponivel", err=type(e).__name__)
        return SEM_MEMORIA
    return None


async def _descansar(c: Candidato, code: str) -> None:
    segundos = ESPERAS.get(code, ESPERAS[ERRO_INTERNO])
    if segundos <= 0:
        return
    try:
        await redis.set(_chave("espera", c), code, ex=segundos)
    except Exception as e:  # noqa: BLE001 — a rodada seguinte tenta de novo
        logger.warning("atendimento_brinde_auto_memoria_indisponivel", err=type(e).__name__)


async def _primeira_vez(tipo: str, c: Candidato, code: str) -> bool:
    """SET NX: True só na primeira vez (a nota sai uma vez). Redis fora = False (sem nota)."""
    try:
        return bool(await redis.set(_chave(tipo, c), code, nx=True, ex=MEMORIA_S))
    except Exception as e:  # noqa: BLE001
        logger.warning("atendimento_brinde_auto_memoria_indisponivel", err=type(e).__name__)
        return False


async def _contar_incerto(c: Candidato) -> int:
    """Quantas vezes o PUT deste pedido ficou sem resposta (contando esta)."""
    chave = _chave("incertos", c)
    try:
        n = int(await redis.incr(chave))
        await redis.expire(chave, MEMORIA_S)
    except Exception as e:  # noqa: BLE001 — sem a conta, deixa à pessoa
        logger.warning("atendimento_brinde_auto_memoria_indisponivel", err=type(e).__name__)
        return MAX_INCERTOS
    return n


async def _retrato_guardado(c: Candidato) -> dict[str, Any] | None:
    """O total e as parcelas de antes do PUT que ficou sem resposta (None = não há)."""
    try:
        bruto = await redis.get(_chave("antes", c))
        retrato = json.loads(bruto) if bruto else None
    except Exception as e:  # noqa: BLE001 — sem o retrato vale a conferência da soma
        logger.warning("atendimento_brinde_auto_memoria_indisponivel", err=type(e).__name__)
        return None
    return retrato if isinstance(retrato, dict) else None


async def _guardar_retrato(c: Candidato, retrato: Any) -> None:
    """O retrato mais novo vale: é o de antes do último PUT tentado."""
    if not isinstance(retrato, dict):
        return
    try:
        await redis.set(_chave("antes", c), json.dumps(retrato), ex=MEMORIA_S)
    except Exception as e:  # noqa: BLE001
        logger.warning("atendimento_brinde_auto_memoria_indisponivel", err=type(e).__name__)


async def _anotar(c: Candidato, texto: str) -> None:
    """Uma nota interna na conversa do pedido, na sessão dela. Nunca levanta."""
    try:
        async with _db.SessionLocal() as session:
            await brinde._nota(session, c.integration_id, c.pedido, c.conversa_id, texto, None)
            await session.commit()
    except Exception as e:  # noqa: BLE001
        logger.warning("atendimento_brinde_auto_nota_falhou", pedido=c.pedido, err=type(e).__name__)


async def _deixar_para_a_pessoa(c: Candidato, code: str, detalhe: str) -> None:
    """O robô não volta a este pedido: a marca e, na primeira vez, a nota na conversa."""
    primeira = await _primeira_vez("fim", c, code)
    logger.warning("atendimento_brinde_auto_deixado", pedido=c.pedido, code=code)
    if primeira and code not in SEM_NOTA:
        # O nº da plataforma (M-1027, 17/12/2026): a nota é lida na conversa, não no Bling.
        await _anotar(
            c, f"Brinde: o sistema não conseguiu pôr sozinho no pedido {c.pedido}. {detalhe}"
        )


# ── A rodada ──────────────────────────────────────────────────────────────


async def _adicionar(c: Candidato) -> tuple[str, str | None, str]:
    """Um pedido, na sessão dele → (o que houve, o código, o texto). Nunca levanta."""
    antes = await _retrato_guardado(c)
    # `_db.SessionLocal` lido na hora da chamada (os testes trocam o engine).
    async with _db.SessionLocal() as session:
        try:
            saida = await brinde.adicionar(session, c.integration_id, c.pedido, None, antes=antes)
        except brinde.BrindeRecusado as e:
            await session.rollback()
            return ESPERAM if e.code in ESPERAS else DEIXADOS, e.code, e.detail
        except Exception as e:  # noqa: BLE001 — um pedido nunca para a rodada
            await session.rollback()
            # Só o tipo: a mensagem de erro de cliente HTTP pode trazer URL.
            logger.warning(
                "atendimento_brinde_auto_pedido_falhou", pedido=c.pedido, err=type(e).__name__
            )
            return FALHAS, ERRO_INTERNO, ""
    if saida.get("ok"):
        return ADICIONADOS, None, str(saida.get("mensagem") or "")
    mensagem = str(saida.get("mensagem") or "")
    if mensagem in brinde.ERROS_QUE_PASSAM:
        # O PUT pode ter valido: a tentativa seguinte compara os valores com o de antes dele.
        await _guardar_retrato(c, saida.get("antes"))
        return ESPERAM, INCERTO_PASSAGEIRO, mensagem
    # O brinde está no pedido, mas o total ou as parcelas mudaram: só a pessoa aceita.
    return DEIXADOS, VALORES_DIVERGEM, mensagem


async def _resolver(c: Candidato) -> tuple[str, str | None]:
    """Chama o `adicionar` e guarda a memória do pedido → (o que houve, o código)."""
    resultado, code, texto = await _adicionar(c)
    if resultado == ADICIONADOS:
        logger.info("atendimento_brinde_auto_adicionou", pedido=c.pedido, numero=c.numero)
        return resultado, None
    code = code or ERRO_INTERNO
    if resultado == DEIXADOS:
        await _deixar_para_a_pessoa(c, code, texto)
        return resultado, code
    if code == INCERTO_PASSAGEIRO and await _contar_incerto(c) >= MAX_INCERTOS:
        await _deixar_para_a_pessoa(
            c,
            "incerto_esgotado",
            f"O sistema de pedidos não confirmou a inclusão depois de {MAX_INCERTOS} "
            "tentativas: confira o pedido e use o botão do brinde.",
        )
        return DEIXADOS, "incerto_esgotado"
    await _descansar(c, code)
    if code in AVISAM_UMA_VEZ and await _primeira_vez(f"aviso:{code}", c, code):
        await _anotar(
            c,
            f"Brinde: {texto} O sistema tenta de novo de hora em hora no pedido {c.pedido}, "
            "até as 12 h dele.",
        )
    logger.info("atendimento_brinde_auto_espera", pedido=c.pedido, code=code)
    return resultado, code


async def rodada(
    *,
    agora: datetime | None = None,
    limite: int = MAX_POR_RODADA,
    orcamento_s: float = ORCAMENTO_S,
) -> dict[str, Any] | None:
    """Uma rodada: escolhe os pedidos (`pedidos_da_rodada`) e põe o brinde um por um.

    None com a chave desligada (nem o banco é lido). O resumo leva só contagens.
    """
    if not ligado():
        return None
    inicio = time.monotonic()
    async with _db.SessionLocal() as session:
        candidatos = await pedidos_da_rodada(session, agora=agora)
        await session.rollback()  # só leitura
    resumo: dict[str, Any] = {
        "candidatos": len(candidatos),
        "tentados": 0,
        ADICIONADOS: 0,
        ESPERAM: 0,
        DEIXADOS: 0,
        FALHAS: 0,
        "cortados": 0,
    }
    pulados: Counter[str] = Counter()
    codigos: Counter[str] = Counter()
    for i, c in enumerate(candidatos):
        fim = (
            resumo["tentados"] >= limite
            or time.monotonic() - inicio >= orcamento_s
            # Desligar é o freio: vale a partir do pedido seguinte.
            or not ligado()
        )
        if fim:
            resumo["cortados"] = len(candidatos) - i
            break
        motivo = await _fora_da_rodada(c)
        if motivo is not None:
            pulados[motivo] += 1
            continue
        resumo["tentados"] += 1
        resultado, code = await _resolver(c)
        resumo[resultado] += 1
        if code:
            codigos[code] += 1
        if code == "robo_ocupado":
            # O robô do estoque está na volta dele: os outros pedidos ouviriam o mesmo.
            resumo["cortados"] = len(candidatos) - i - 1
            break
    resumo["pulados"] = dict(pulados)
    resumo["codigos"] = dict(codigos)
    return resumo


# ── O cron ────────────────────────────────────────────────────────────────


async def _trava_da_rodada() -> tuple[bool, str | None]:
    """SET NX da rodada (por schema) → (pegou, token). Redis fora do ar = não roda:
    sem a memória dos pedidos a rodada não tocaria em nenhum."""
    chave = _CHAVE_RODADA.format(get_settings().database_schema)
    token = uuid4().hex
    try:
        pegou = await redis.set(chave, token, nx=True, ex=RODADA_TTL_S)
    except Exception as e:  # noqa: BLE001
        logger.warning("atendimento_brinde_auto_trava_indisponivel", err=type(e).__name__)
        return False, None
    return bool(pegou), token


async def _soltar_rodada(token: str | None) -> None:
    if token is None:
        return
    chave = _CHAVE_RODADA.format(get_settings().database_schema)
    try:
        await redis.eval(
            "if redis.call('get', KEYS[1]) == ARGV[1] then "
            "return redis.call('del', KEYS[1]) else return 0 end",
            1,
            chave,
            token,
        )
    except Exception:  # noqa: BLE001 — o TTL solta sozinho
        logger.warning("atendimento_brinde_auto_trava_soltar_falhou")


async def atendimento_brinde_auto(ctx: dict) -> dict[str, Any] | None:
    """A cada 2 min: o brinde nos pedidos pagos depois da oferta. Nunca levanta."""
    if not ligado():
        return None
    pegou, token = await _trava_da_rodada()
    if not pegou:
        if token is not None:
            logger.info("atendimento_brinde_auto_rodada_ocupada")
        return None
    try:
        resumo = await rodada()
    except Exception as e:  # noqa: BLE001
        logger.error("atendimento_brinde_auto_falhou", err=type(e).__name__)
        return None
    finally:
        await _soltar_rodada(token)
    if resumo is None:
        return None
    if resumo["tentados"] or resumo["cortados"]:
        logger.info("atendimento_brinde_auto_tick", **resumo)
    else:
        logger.debug("atendimento_brinde_auto_tick", **resumo)
    return resumo
