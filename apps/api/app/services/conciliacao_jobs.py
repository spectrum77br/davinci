"""Conciliação — as rodadas (cron e botão "sincronizar agora").

Por loja ligada (`conciliacao_lojas.ativa`): lê a fatura do ML, lê/pede o
extrato do Mercado Pago e recalcula os pedidos. Serializado por advisory lock
por loja (duas rodadas da mesma loja nunca correm juntas). O token do ML vem
pelo caminho blindado do Atendimento (`cliente_da_integracao`): a renovação
grava em sessão própria, porque o refresh token do ML é de uso único.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import session_scope
from app.models import ConciliacaoDia, ConciliacaoLoja, Integration
from app.services.advisory_lock import SYNC_NAMESPACE
from app.services.atendimento.clientes import cliente_da_integracao
from app.services.conciliacao_amazon import run_amazon_sync
from app.services.conciliacao_calculo import recalcular_loja
from app.services.conciliacao_extrato import run_extrato_sync
from app.services.conciliacao_fatura import run_fatura_sync
from app.services.conciliacao_melhor_envio import run_me_sync
from app.services.conciliacao_shopee import reler_escrow_liberados, run_carteira_sync
from app.services.conciliacao_tiktok import reler_financeiro_liquidados, run_tiktok_sync

logger = structlog.get_logger()


def _lock_key(integration_id: UUID) -> int:
    h = hashlib.blake2b(b"conciliacao:" + integration_id.bytes, digest_size=4).digest()
    val = int.from_bytes(h, "big", signed=False)
    return val - 2**32 if val >= 2**31 else val


# 16/10, revisão: quanto um clique espera pela trava da loja antes de responder 409
ESPERA_TRAVA_CLIQUE = "20s"


class RodadaEmAndamentoError(Exception):
    """A loja está travada (rodada ou outro clique) e a espera pela trava estourou."""


def _trava_estourou(e: BaseException) -> bool:
    """O Postgres desistiu de esperar a trava (`lock_timeout`, SQLSTATE 55P03)?"""
    orig = getattr(e, "orig", None)
    causa = getattr(orig, "__cause__", None) or orig
    return getattr(causa, "sqlstate", None) == "55P03"


async def trava_da_loja(
    session: AsyncSession, integration_id: UUID, *, espera: str | None = None
) -> None:
    """Entra na trava da loja na transação de `session` — a MESMA trava da rodada
    (16/10, revisão: vincular/classificar e o CSV da KFA recalculavam fora dela e
    corriam junto com a rodada: 500 por uq_conciliacao_pedido_loja ou o vínculo da
    pessoa sobrescrito). Bloqueante até `espera` (padrão `ESPERA_TRAVA_CLIQUE`);
    estourou → `RodadaEmAndamentoError`. Enquanto a transação de quem chamou está aberta,
    o `pg_try_advisory_xact_lock` da rodada falha e ela pula a loja. Vale até o
    commit/rollback de quem chamou. `espera` é valor fixo do código (SET não aceita
    parâmetro). O `lock_timeout` fica valendo na transação: um recálculo que espere
    mais que isso por uma linha também desiste — melhor que a tela pendurada."""
    espera = espera or ESPERA_TRAVA_CLIQUE
    try:
        async with session.begin_nested():
            await session.execute(text(f"SET LOCAL lock_timeout = '{espera}'"))
            await session.execute(
                text("SELECT pg_advisory_xact_lock(:ns, :key)"),
                {"ns": SYNC_NAMESPACE, "key": _lock_key(integration_id)},
            )
    except DBAPIError as e:
        if _trava_estourou(e):
            raise RodadaEmAndamentoError(str(integration_id)) from e
        raise


async def lojas_ativas(session: AsyncSession) -> list[ConciliacaoLoja]:
    return list(
        (
            await session.execute(
                select(ConciliacaoLoja)
                .where(ConciliacaoLoja.ativa.is_(True))
                .order_by(ConciliacaoLoja.conta)
            )
        )
        .scalars()
        .all()
    )


async def loja_por_conta(session: AsyncSession, conta: str) -> ConciliacaoLoja | None:
    chave = (conta or "").strip().lower()
    for loja in await lojas_ativas(session):
        if loja.conta.strip().lower() == chave:
            return loja
    return None


# AS CONTAS NOVAS (03/12/2026, o Eduardo: "na conciliação está faltando lojas/contas mercado
# livre"). A 0408 ligou "todas as lojas ML, Shopee e TikTok ativas" em 15/10 e a conta conectada
# depois nunca entrava (atlas, fiore e Poofy no ML; Injox, Lucas MEI, Luno, Oliveira e VR na
# Shopee; VR na TikTok). Antes de cada leva de rodadas, a conta ativa dessas plataformas sem
# linha aqui entra com o nome da 0408 — o sufixo " (plataforma)" quando o nome existe em outra
# plataforma ou já é uma conta (a tela e os links acham a loja pelo nome) — e o início de todas
# (24/10/2026, a 0437). A conta desligada (`ativa = false`: a linha existe) não volta, a
# arquivada não entra; Amazon e Temu continuam pela mão (a Amazon nega a API da KFA; a Temu
# entra pela âncora com a loja do Bling). Mesmo nome na mesma plataforma de uma loja que já
# está (o nome da integração dela ou a conta sem o sufixo; ligada, desligada ou de integração
# arquivada) é a mesma conta reconectada: não entra de novo, senão a conciliação contaria tudo
# duas vezes (trocar a integração da loja é pela mão); duas novas com o mesmo nome na mesma
# plataforma, só a mais antiga. A conta vai na URL (/lojas/{conta}/…) e no nome do Excel: "/",
# '"' e "\" viram "-", "todas" (a opção "Todas as lojas") ganha o sufixo, até 128 letras.
PLATAFORMAS_QUE_ENTRAM_SOZINHAS = ("ml", "shopee", "tiktok")
INICIO_DAS_LOJAS = date(2026, 10, 24)

_LIGAR_NOVAS = """
WITH novas AS (
    SELECT i.id, i.platform, i.created_at,
           translate(trim(i.name), '/"' || chr(92), '---') AS nome, lower(trim(i.name)) AS chave
      FROM {s}integrations i
     WHERE i.archived_at IS NULL AND i.status = 'active'
       AND i.platform::text = ANY(CAST(:plataformas AS text[]))
       AND trim(coalesce(i.name, '')) <> ''
       AND NOT EXISTS (SELECT 1 FROM {s}conciliacao_lojas c WHERE c.integration_id = i.id)
       AND NOT EXISTS (
           SELECT 1 FROM {s}conciliacao_lojas c JOIN {s}integrations o ON o.id = c.integration_id
            WHERE c.platform = i.platform
              AND (lower(trim(o.name)) = lower(trim(i.name))
                   OR lower(trim(regexp_replace(c.conta, ' *[(][a-z]+[)] *$', '')))
                      = lower(trim(i.name))))
), propostas AS (
    SELECT n.id, n.platform, n.created_at,
           left(CASE WHEN n.chave = 'todas'
                       OR EXISTS (
                        SELECT 1 FROM {s}integrations o
                         WHERE lower(trim(o.name)) = n.chave AND o.platform <> n.platform)
                       OR EXISTS (
                        SELECT 1 FROM {s}conciliacao_lojas c WHERE lower(trim(c.conta)) = n.chave)
                     THEN n.nome || ' (' || n.platform::text || ')'
                     ELSE n.nome END, 128) AS conta
      FROM novas n
), unicas AS (
    SELECT p.*, row_number() OVER (PARTITION BY lower(p.conta) ORDER BY p.created_at, p.id) AS ordem
      FROM propostas p
)
INSERT INTO {s}conciliacao_lojas (id, integration_id, platform, conta, ativa, inicio)
SELECT gen_random_uuid(), u.id, u.platform, u.conta, true, :inicio
  FROM unicas u
 WHERE u.ordem = 1
   AND NOT EXISTS (
       SELECT 1 FROM {s}conciliacao_lojas c WHERE lower(trim(c.conta)) = lower(u.conta))
RETURNING conta, platform::text AS plataforma
"""


async def ligar_lojas_novas(session: AsyncSession) -> list[dict[str, str]]:
    """Liga as contas novas (ver acima) na transação de `session` e devolve
    `[{"conta", "plataforma"}]`. Idempotente; não faz commit."""
    schema = ConciliacaoLoja.__table__.schema
    sql = _LIGAR_NOVAS.format(s=f'"{schema}".' if schema else "")
    linhas = (
        await session.execute(
            text(sql),
            {"plataformas": list(PLATAFORMAS_QUE_ENTRAM_SOZINHAS), "inicio": INICIO_DAS_LOJAS},
        )
    ).all()
    return [{"conta": r.conta, "plataforma": r.plataforma} for r in linhas]


async def _cliente(session: AsyncSession, loja: ConciliacaoLoja) -> Any:
    integ = await session.get(Integration, loja.integration_id)
    if integ is None:
        raise RuntimeError(f"integração da loja {loja.conta} não existe mais")
    return await cliente_da_integracao(integ)


async def sincronizar_loja(
    integration_id: UUID, *, fatura: bool = True, extrato: bool = True, recalculo: bool = True
) -> dict[str, Any]:
    """Uma rodada completa (ou parcial) de uma loja, com trava por loja."""
    async with session_scope() as trava:
        got = (
            await trava.execute(
                text("SELECT pg_try_advisory_xact_lock(:ns, :key)"),
                {"ns": SYNC_NAMESPACE, "key": _lock_key(integration_id)},
            )
        ).scalar()
        if not got:
            return {"skipped": "rodada_em_andamento", "integration_id": str(integration_id)}
        resultado: dict[str, Any] = {"integration_id": str(integration_id)}
        async with session_scope() as session:
            loja = (
                await session.execute(
                    select(ConciliacaoLoja).where(ConciliacaoLoja.integration_id == integration_id)
                )
            ).scalar_one_or_none()
            if loja is None:
                return {"skipped": "loja_nao_ligada", "integration_id": str(integration_id)}
            resultado["loja"] = loja.conta
            plataforma = getattr(loja.platform, "value", str(loja.platform))
            # Temu (17/11): não há API nem credencial — a integração é só uma âncora e a
            # leitura entra pelo robô da tela (services/conciliacao_temu.py)
            cliente = (
                await _cliente(session, loja)
                if (fatura or extrato) and plataforma != "temu"
                else None
            )
            if fatura and plataforma != "ml":
                fatura = False  # só o ML tem fatura; na Shopee as tarifas já vêm na renda
            if fatura:
                try:
                    resultado["fatura"] = await _salvo(
                        session, run_fatura_sync(session, loja, cliente)
                    )
                    erros_fatura = resultado["fatura"].get("erros") or []
                    if erros_fatura:
                        # 16/10 (lucas mei, 403 PolicyAgent): período com erro não pode
                        # sumir — fica na loja e o Resumo mostra "fatura não lida"
                        primeiro = erros_fatura[0]
                        texto = primeiro.get("erro") if isinstance(primeiro, dict) else primeiro
                        loja.ultimo_erro = f"fatura: {str(texto)[:280]}"
                        resultado["fatura"]["erro"] = loja.ultimo_erro
                except Exception as e:  # noqa: BLE001
                    loja.ultimo_erro = f"fatura: {type(e).__name__}: {str(e)[:300]}"
                    resultado["fatura"] = {"erro": loja.ultimo_erro}
                    logger.exception("conciliacao_fatura_unhandled", loja=loja.conta)
                await session.commit()
            if extrato:
                try:
                    if plataforma == "amazon":
                        if loja.modo_extrato == "upload":
                            # KFA: a API nega; as transações entram pelo arquivo (16/10)
                            resultado["extrato"] = {"modo": "upload", "pulado": True}
                        else:
                            resultado["extrato"] = await _salvo(
                                session, run_amazon_sync(session, loja, cliente)
                            )
                        try:
                            resultado["melhor_envio"] = await _salvo(
                                session, run_me_sync(session, loja)
                            )
                        except Exception as e:  # noqa: BLE001 — frete pago não derruba a rodada
                            resultado["melhor_envio"] = {
                                "erro": f"{type(e).__name__}: {str(e)[:200]}"
                            }
                            logger.warning(
                                "conciliacao_melhor_envio_falhou",
                                loja=loja.conta,
                                erro=str(e)[:200],
                            )
                    elif plataforma == "temu":
                        resultado["extrato"] = {"modo": "robo", "pulado": True}
                    elif plataforma == "tiktok":
                        resultado["extrato"] = await _salvo(
                            session, run_tiktok_sync(session, loja, cliente)
                        )
                        resultado["financeiro"] = await reler_financeiro_liquidados(session, loja)
                    elif plataforma == "shopee":
                        resultado["extrato"] = await _salvo(
                            session, run_carteira_sync(session, loja, cliente)
                        )
                        # a Shopee fecha a conta da venda só na liberação (Afiliados etc.)
                        resultado["escrow"] = await _salvo(
                            session, reler_escrow_liberados(session, loja)
                        )
                    else:
                        resultado["extrato"] = await _salvo(
                            session, run_extrato_sync(session, loja, cliente)
                        )
                except Exception as e:  # noqa: BLE001
                    loja.ultimo_erro = f"extrato: {type(e).__name__}: {str(e)[:300]}"
                    resultado["extrato"] = {"erro": loja.ultimo_erro}
                    logger.exception("conciliacao_extrato_unhandled", loja=loja.conta)
                await session.commit()
            if recalculo:
                try:
                    resultado["recalculo"] = await recalcular_loja(session, loja)
                except Exception as e:  # noqa: BLE001
                    loja.ultimo_erro = f"recálculo: {type(e).__name__}: {str(e)[:300]}"
                    resultado["recalculo"] = {"erro": loja.ultimo_erro}
                    logger.exception("conciliacao_recalculo_unhandled", loja=loja.conta)
                await session.commit()
            if recalculo:
                # 15/10 (Vinicius: "ok pode fechar"): dia 100% casado e saldo batendo
                # fecha sozinho, "fechado pelo robô". Reabrir continua à mão.
                try:
                    resultado["dias"] = await fechar_dias_prontos(session, loja)
                except Exception as e:  # noqa: BLE001
                    resultado["dias"] = {"erro": f"{type(e).__name__}: {str(e)[:200]}"}
                    logger.exception("conciliacao_fechar_dias_unhandled", loja=loja.conta)
                await session.commit()
            # 16/10 (revisão): os leitores devolvem "erros" (lista) e o fim da rodada só
            # olhava "erro" — a falha sumia e o dia ficava "sem movimento" (verde).
            # 2ª rodada: cada leitura só limpa o PRÓPRIO aviso — a rodada só de fatura
            # (06:12) zerava o erro do extrato, a só de extrato zerava "fatura:", e a
            # KFA (extrato pulado) apagava o "robô: …" antes do vigia das 07:00.
            lidos = {
                k
                for k, feito in (
                    ("fatura", fatura),
                    ("extrato", extrato),
                    ("melhor_envio", extrato and plataforma == "amazon"),
                    ("recalculo", recalculo),
                )
                if feito
            }
            loja.ultimo_erro = _ultimo_erro_da_rodada(
                loja.ultimo_erro, lidos, {k: _erro_da_leitura(resultado.get(k)) for k in lidos}
            )
            await session.commit()
        resultado["quando"] = datetime.now(UTC).isoformat()
        logger.info(
            "conciliacao_rodada", **{k: v for k, v in resultado.items() if k in ("loja", "quando")}
        )
        return resultado


async def enfileirar_rodadas(
    pool: Any,
    *,
    fatura: bool,
    extrato: bool,
    recalculo: bool,
    tag: str,
    intervalo_ml_min: float = 4.0,
    intervalo_outras_seg: float = 20.0,
    so_plataformas: tuple[str, ...] | None = None,
    so_nao_lidas_hoje: bool = False,
    contas: set[str] | None = None,
    so_sem_carga: bool = False,
) -> list[dict[str, Any]]:
    """Um job por loja (15/10): loja lenta não segura as outras. ML entra em fila com
    `intervalo_ml_min` entre uma e outra (limite de 5 chamadas/min da fatura, dividido
    com a Margem); as demais entram quase juntas. `so_nao_lidas_hoje` pula a loja
    que já leu o extrato hoje (Shopee/TikTok/Amazon leem uma vez por dia; o ML repete
    porque o relatório do Mercado Pago pode ainda não estar pronto)."""
    hoje0 = datetime.now(_BRT).replace(hour=0, minute=0, second=0, microsecond=0)
    async with session_scope() as session:
        # A conta conectada depois entra sozinha (03/12/2026, ver `ligar_lojas_novas`); se
        # falhar, as rodadas das lojas que já estão seguem.
        try:
            async with session.begin_nested():
                novas = await ligar_lojas_novas(session)
            if novas:
                logger.info("conciliacao_lojas_novas_ligadas", lojas=novas)
        except Exception:
            logger.exception("conciliacao_lojas_novas_falhou")
        lojas = await lojas_ativas(session)
        alvo: list[ConciliacaoLoja] = []
        for loja in lojas:
            plataforma = getattr(loja.platform, "value", str(loja.platform))
            if so_plataformas and plataforma not in so_plataformas:
                continue
            if contas is not None and loja.conta.strip().lower() not in contas:
                continue
            if so_sem_carga and loja.ultimo_recalculo_em is not None:
                continue
            if (
                so_nao_lidas_hoje
                and plataforma != "ml"
                and loja.ultimo_extrato_em is not None
                and loja.ultimo_extrato_em >= hoje0
            ):
                continue
            alvo.append(loja)
        plano = [
            (loja.integration_id, loja.conta, getattr(loja.platform, "value", str(loja.platform)))
            for loja in alvo
        ]
    saida: list[dict[str, Any]] = []
    n_ml = 0
    n_outras = 0
    carimbo = datetime.now(UTC).strftime("%Y%m%d%H%M")
    for integration_id, conta, plataforma in plano:
        if plataforma == "ml":
            atraso = timedelta(minutes=intervalo_ml_min * n_ml)
            n_ml += 1
        else:
            atraso = timedelta(seconds=intervalo_outras_seg * n_outras)
            n_outras += 1
        job = await pool.enqueue_job(
            "conciliacao_sincronizar_loja",
            str(integration_id),
            fatura,
            extrato,
            recalculo,
            _job_id=f"conciliacao_sincronizar_loja:{integration_id}:{tag}:{carimbo}",
            _defer_by=atraso,
        )
        saida.append(
            {
                "conta": conta,
                "plataforma": plataforma,
                "em_minutos": round(atraso.total_seconds() / 60, 1),
                "enfileirado": job is not None,
            }
        )
    logger.info("conciliacao_rodadas_enfileiradas", tag=tag, lojas=len(saida), ml=n_ml)
    return saida


async def rodar_todas(*, fatura: bool, extrato: bool, recalculo: bool) -> list[dict[str, Any]]:
    async with session_scope() as session:
        lojas = await lojas_ativas(session)
        ids = [(loja.integration_id, loja.conta) for loja in lojas]
    saida: list[dict[str, Any]] = []
    for integration_id, _conta in ids:
        saida.append(
            await sincronizar_loja(
                integration_id, fatura=fatura, extrato=extrato, recalculo=recalculo
            )
        )
    return saida


FECHADO_PELO_ROBO = "robô"
_BRT = ZoneInfo("America/Sao_Paulo")


_PREFIXOS_LEITURA = {
    "fatura": ("fatura",),
    "extrato": ("extrato",),
    "melhor_envio": ("melhor_envio", "melhor envio"),
    "recalculo": ("recalculo", "recálculo"),
}


def _ultimo_erro_da_rodada(
    atual: str | None, lidos: set[str], erros: dict[str, str | None]
) -> str | None:
    """Aviso da loja depois da rodada: leitura que falhou agora grava o seu; leitura
    que deu certo limpa só o aviso dela; aviso de leitura que NÃO rodou (fatura numa
    rodada só de extrato, "robô: …" da KFA) fica como está."""
    for k in ("fatura", "extrato", "melhor_envio", "recalculo"):
        if k in lidos and erros.get(k):
            return f"{k}: {erros[k][:280]}"
    prefixo = (atual or "").split(":", 1)[0].strip().lower()
    for k in lidos:
        if any(prefixo.startswith(p) for p in _PREFIXOS_LEITURA[k]):
            return None
    return atual


async def _salvo(session: AsyncSession, coro: Any) -> Any:
    """Roda uma leitura num SAVEPOINT (16/10, 2ª rodada): um erro de banco dentro dela
    não deixa a transação abortada — o `except` grava o erro e o commit funciona."""
    async with session.begin_nested():
        return await coro


def _erro_da_leitura(res: Any) -> str | None:
    """Primeiro erro de um resultado de leitura: `erro` (texto) ou `erros` (lista)."""
    if not isinstance(res, dict):
        return None
    if res.get("erro"):
        return str(res["erro"])
    if res.get("aviso") or res.get("cortado"):
        # leitura cortada no teto de páginas (Melhor Envio 40, Amazon 30): não é falha,
        # mas o aviso tem que sobreviver à rodada
        return str(res.get("aviso") or "leitura cortada")
    erros = res.get("erros") or []
    if not erros:
        return None
    e = erros[0]
    if isinstance(e, dict):
        texto = e.get("erro") or e.get("body") or e
        prefixo = e.get("janela") or e.get("extrato") or e.get("periodo")
        return f"{prefixo}: {texto}" if prefixo else str(texto)
    return str(e)


async def fechar_dias_prontos(
    session: AsyncSession, loja: ConciliacaoLoja, *, maximo_dias: int = 31
) -> dict[str, Any]:
    """Fecha sozinho todo dia (até ontem) em que toda linha tem destino e o saldo
    bate — a mesma regra do botão "Fechar o dia", só que sem ninguém clicar.
    Dia com linha sem dono ou saldo diferente fica aberto e aparece no Resumo."""
    from app.routers.conciliacao import _movimentos_do_dia, _saldo_anterior, _totais_do_dia
    from app.services.conciliacao_tiktok import aguardando_repasse

    agora = datetime.now(UTC)
    ontem = datetime.now(_BRT).date() - timedelta(days=1)
    inicio = max(loja.inicio, ontem - timedelta(days=maximo_dias))
    rows = (
        await session.execute(
            select(ConciliacaoDia).where(
                ConciliacaoDia.integration_id == loja.integration_id,
                ConciliacaoDia.dia >= inicio,
            )
        )
    ).scalars()
    por_dia: dict[date, ConciliacaoDia] = {r.dia: r for r in rows}
    saida: dict[str, Any] = {"fechados": [], "abertos": [], "reabertos_a_mao": []}
    d = inicio
    while d <= ontem:
        existente = por_dia.get(d)
        if existente is not None and existente.fechado_em is not None:
            d += timedelta(days=1)
            continue
        if existente is not None and existente.reaberto_por not in (None, FECHADO_PELO_ROBO):
            # 16/10 (revisão, aprovado): o que a pessoa reabriu só a pessoa fecha
            saida["reabertos_a_mao"].append(d.isoformat())
            d += timedelta(days=1)
            continue
        saldo_ant = await _saldo_anterior(session, loja, d)
        movs = await _movimentos_do_dia(session, loja, d, saldo_ant)
        if movs:
            pendentes = [m for m in movs if not m.pedido_bling and not m.classificacao]
            totais = _totais_do_dia(movs, saldo_ant)
            dif = totais["diferenca"]
            # extrato da TikTok ainda não pago: o dia só fecha quando o repasse entrar
            nao_pago = any(aguardando_repasse(m) for m in movs)
            if not pendentes and not nao_pago and dif is not None and abs(dif) <= 0.05:
                row = existente
                if row is None:
                    row = ConciliacaoDia(integration_id=loja.integration_id, dia=d)
                    session.add(row)
                for k in ("saldo_inicial", "creditos", "debitos", "saldo_final", "saldo_informado"):
                    v = totais[k]
                    setattr(row, k, Decimal(str(v)) if v is not None else None)
                row.linhas = totais["linhas"]
                row.pendentes = 0
                row.fechado_em = agora
                row.fechado_por = FECHADO_PELO_ROBO
                row.fechado_motivo = None
                row.reaberto_em = row.reaberto_por = row.reaberto_motivo = None
                saida["fechados"].append(d.isoformat())
            else:
                saida["abertos"].append(d.isoformat())
        d += timedelta(days=1)
    await session.flush()
    if saida["fechados"]:
        logger.info("conciliacao_dias_fechados_pelo_robo", loja=loja.conta, dias=saida["fechados"])
    return saida
