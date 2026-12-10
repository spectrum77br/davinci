"""Túnel do celular pela VPN (10/12/2026): a provável causa do "sem sinal".

O celular da facial usa o Hiddify (a VPN) para sair pelo IP da loja (Empresas ›
Usar este IP no celular). Se a VPN levar TODOS os aplicativos, o Termux vai
junto: o túnel SSH do DaVinci (porta 2222 de app.hadken.com ou da ponte de SP)
passa pelo intermediário do "IP no celular", que recusa e anota o aviso na
lista `tunel_pela_vpn` do Redis do recurso (app/ip_celular/relay.py). O
celular some da tela Celulares (sem sinal).

O intermediário só sabe o link (a loja) e o IP de onde o celular veio, não QUAL
celular foi. Por isso a tela fala em "provável causa" e marca todo celular sem
sinal (ativo, com chave, sem sessão, offline ou sem resposta) que tenha aviso
até SINAL_ANTES_S (2 h) DEPOIS do último sinal dele: a VPN derruba o celular
logo que liga. Celular sem último sinal, ou desligado há mais tempo que isso
antes do aviso, não ganha (não tem nada a ver com o aviso).

Falha calada: Redis do recurso fora ou lento = sem aviso. A lista nunca cai por
isso e não espera mais que ESPERA_S; depois de uma falha, fica PAUSA_S sem
tentar (a lista é recarregada a cada 15 s).
"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime

import structlog
from sqlalchemy import select

import app.db as _db
from app.celulares import historico
from app.ip_celular import servico
from app.ip_celular.comum import ler_tunel_pela_vpn, nome_do_link

logger = structlog.get_logger()

# Só avisos recentes: o celular que caiu ontem pela VPN não é o de agora.
JANELA_S = 30 * 60
# Teto de cada leitura no Redis do recurso.
ESPERA_S = 1.5
# Depois de uma falha, a leitura fica parada este tempo (sem log repetido).
PAUSA_S = 60.0
# O aviso só explica o celular que deu sinal até isto antes dele.
SINAL_ANTES_S = 2 * 3600
# Os estados de "sem sinal" que o aviso explica.
ESTADOS = frozenset({"offline", "sem_resposta"})
LOJA_MAX = 80
# Folga para o relógio do intermediário à frente do da api.
FUTURO_S = 300

_fora_ate = 0.0


@dataclass(frozen=True)
class Suspeita:
    """O aviso que vale para um celular: quando o túnel chegou pela VPN e por qual loja."""

    quando: datetime
    loja: str | None


async def _redis():
    """O Redis do recurso, o mesmo do "IP no celular" (os testes trocam esta função)."""
    return await servico._redis()


def candidato(celular, *, trava: dict | None, sinal) -> bool:
    """Celular ativo, com chave, sem sessão e que a sonda viu sem sinal."""
    return bool(
        celular.ativo
        and celular.chave_publica
        and trava is None
        and sinal is not None
        and sinal.estado in ESTADOS
    )


def aviso_do_celular(celular, eventos: Iterable[dict]) -> dict | None:
    """O aviso mais novo DEPOIS do último sinal do celular e até
    SINAL_ANTES_S depois dele. None = nenhum explica o sumiço dele (sem último
    sinal, nenhum)."""
    ultimo = getattr(celular, "ultimo_sinal_em", None)
    if ultimo is None:
        return None
    limite = ultimo.timestamp()
    validos = [ev for ev in eventos if 0 < ev["quando"] - limite <= SINAL_ANTES_S]
    return max(validos, key=lambda ev: ev["quando"]) if validos else None


def _pausado() -> bool:
    return time.monotonic() < _fora_ate


def _falhou(e: BaseException) -> None:
    global _fora_ate
    _fora_ate = time.monotonic() + PAUSA_S
    logger.warning("celulares_vpn_sem_leitura", erro=type(e).__name__)


async def _ler(desde: float) -> list[dict]:
    r = await _redis()
    return await ler_tunel_pela_vpn(r, servico.chaves(), desde=desde)


async def avisos_recentes(agora: float | None = None) -> list[dict]:
    """Os avisos do intermediário dos últimos JANELA_S, do mais novo ao mais
    velho. Redis do recurso fora, lento ou pausado = []."""
    if _pausado():
        return []
    agora = time.time() if agora is None else agora
    try:
        eventos = await asyncio.wait_for(_ler(agora - JANELA_S), ESPERA_S)
    except Exception as e:  # noqa: BLE001 - sem aviso, nunca sem lista
        _falhou(e)
        return []
    # Do "futuro" só item estragado (o intermediário roda na mesma máquina):
    # fora, que a data dele nem caberia num datetime.
    return [ev for ev in eventos if ev["quando"] <= agora + FUTURO_S]


def _corta(texto: str | None) -> str | None:
    texto = " ".join((texto or "").split())
    return texto[:LOJA_MAX] or None


async def _apelido(empresa_id: str) -> str | None:
    """O apelido da empresa pelo id do aviso (o cartão do link já venceu).
    Sessão própria: um erro aqui não estraga a sessão de quem chamou."""
    try:
        uid = uuid.UUID(empresa_id)
    except (ValueError, TypeError, AttributeError):
        return None
    try:
        from app.models import Company

        async with _db.SessionLocal() as s:
            apelido = (
                await s.execute(select(Company.apelido).where(Company.id == uid))
            ).scalar_one_or_none()
    except Exception as e:  # noqa: BLE001 - só o nome da loja fica de fora
        logger.warning("celulares_vpn_sem_empresa", erro=type(e).__name__)
        return None
    return _corta(apelido)


async def loja(evento: dict) -> str | None:
    """O nome da loja do aviso: o apelido da empresa no cartão do link (ex.:
    "Atlas"); sem ele, o nome do proxy sem o "· até 14:30"; cartão vencido
    (dura o link + 1 h), o apelido pelo `empresa_id` do aviso. Nunca o usuário
    nem o código do link. Dado estragado = None (a lista nunca cai por isso)."""
    try:
        return await _loja(evento)
    except Exception as e:  # noqa: BLE001 - só o nome da loja fica de fora
        logger.warning("celulares_vpn_sem_loja", erro=type(e).__name__)
        return None


async def _loja(evento: dict) -> str | None:
    info = None
    if not _pausado():
        try:
            r = await _redis()
            info = await asyncio.wait_for(
                nome_do_link(r, servico.chaves(), evento.get("link") or ""), ESPERA_S
            )
        except Exception as e:  # noqa: BLE001
            _falhou(e)
    if info:
        nome = _corta(info.get("empresa")) or _corta((info.get("nome") or "").split(" · ")[0])
        if nome:
            return nome
    return await _apelido(evento.get("empresa_id") or "")


async def suspeitas(celulares: Iterable, *, agora: float | None = None) -> dict[int, Suspeita]:
    """Celular (id) → o aviso que vale para ele. Passe só os candidatos
    (`candidato`): sem nenhum, nem lê o Redis."""
    celulares = list(celulares)
    if not celulares:
        return {}
    eventos = await avisos_recentes(agora)
    if not eventos:
        return {}
    escolhidos = {c.id: ev for c in celulares if (ev := aviso_do_celular(c, eventos)) is not None}
    lojas: dict[tuple[str, str], str | None] = {}
    saida: dict[int, Suspeita] = {}
    for cid, ev in escolhidos.items():
        chave = (ev["link"], ev["empresa_id"])
        if chave not in lojas:
            lojas[chave] = await loja(ev)
        saida[cid] = Suspeita(quando=datetime.fromtimestamp(ev["quando"], UTC), loja=lojas[chave])
    return saida


def texto_historico(s: Suspeita) -> str:
    """O que vai ao Histórico junto do "celular fora do ar" do Abrir."""
    pela = f"pela loja {s.loja}" if s.loja else "pelo IP de uma loja"
    return (
        f"provável causa: a VPN do Hiddify levando o túnel do DaVinci {pela}, "
        f"aviso às {historico.hora(s.quando)}"
    )
