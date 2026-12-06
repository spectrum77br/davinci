"""M-540 (06/12/2026): o aviso das 08:15 da reserva pelos pedidos (o Reservado do ERP calculado
pelos pedidos do DaVinci e pelas caixinhas Lançar/Retornar reserva de Pedidos transições).

O ERP monta o resumo do dia na rodada da reserva, depois das 07:50 (`relatorio_do_dia`, no
erp_worker); o DaVinci só lê esse resumo pela rede interna (GET
/api/erp-local/estoque/reserva-pedidos/relatorio, só leitura) e avisa os administradores no sino
(`alerts.avisar_administradores`, um alerta por dia: `m540_reserva:{dia}`). Dividido assim porque o
ERP não tem canal de alerta e o DaVinci não lê o SQLite dele.

Quando avisa (D11 do desenho):
  * resumo do dia (200, chave ligada ou pausada): o texto do ERP ("Reserva pelos pedidos (ERP)
    07/12: Reservado 855 → 861, …") e as listas, mais os estornos de devolução esperando a reserva
    sair (devolucao_erp, D22);
  * chave desligada: nada;
  * 404 com a chave ligada ou pausada: "o resumo do dia não saiu" (`m540_reserva_falta:{dia}`);
  * ERP sem resposta, sem a rota (o 404 sem "chave" de uma imagem de antes da M-540) ou com erro:
    "não saiu" quando a última chave vista era ligada ou pausada; senão só o log.

A última chave vista fica no Redis (`m540:reserva:ultima_chave`, sem prazo): é ela que pega a volta
da imagem do ERP com a chave ligada (item 11 do desenho). Uma resposta sem chave não a apaga. Ela é
lida também a cada 10 min (`lembrar_chave`, cron leve do worker), e não só às 08:15: assim a volta
da imagem no mesmo dia do --gravar (antes do primeiro aviso com a chave ligada) também avisa.
Nada aqui escreve no ERP nem no Bling.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import structlog
from redis.exceptions import RedisError

from app.config import get_settings
from app.models import AlertSeverity
from app.models.pedido_situacao import SITUACOES_DA_CARGA
from app.services import alerts

logger = structlog.get_logger()

ROTA = "/api/erp-local/estoque/reserva-pedidos/relatorio"
# Um dia que nunca tem resumo (antes da M-540): a rota responde o 404 com a chave, sem o resumo.
DIA_SEM_RESUMO = "2000-01-01"
CHAVE_REDIS = "m540:reserva:ultima_chave"
CHAVES = ("desligada", "ligada", "pausada")
LIGADA = ("ligada", "pausada")
NA_MENSAGEM = 10  # itens de cada lista no texto do sino (o payload leva mais)
# As maiores diferenças vão inteiras: o dono pediu as "20 maiores diferenças" (bruto_540; igual a
# reserva_pedidos.MAIORES, o tamanho da lista que o ERP manda).
MAIORES_NA_MENSAGEM = 20
NO_PAYLOAD = 50
BRASILIA = ZoneInfo("America/Sao_Paulo")
# Os testes ligam aqui o próprio app do ERP; em produção, a rede.
_TRANSPORTE_ERP: httpx.AsyncBaseTransport | None = None


def _erp() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=get_settings().erp_interno_url,
        timeout=15,
        transport=_TRANSPORTE_ERP,
        headers={
            "X-ERP-Local": "1",
            "X-ERP-Role": "admin",
            "X-ERP-Actor": "reserva",  # só letras simples
        },
    )


async def ler_relatorio(dia: str) -> tuple[int | None, Any, str | None]:
    """(status, corpo, erro) da rota do ERP. Sem resposta: (None, None, motivo)."""
    try:
        async with _erp() as erp:
            r = await erp.get(ROTA, params={"dia": dia})
    except httpx.HTTPError as exc:
        return None, None, type(exc).__name__
    try:
        return r.status_code, r.json(), None
    except ValueError:
        return r.status_code, None, "resposta sem JSON"


async def chave_no_erp(erp: httpx.AsyncClient) -> str | None:
    """A chave da reserva pelos pedidos agora ('desligada', 'ligada', 'pausada'), pela mesma rota
    (ela diz a chave também no 404), pedindo um dia sem resumo (DIA_SEM_RESUMO): o 404 leve, sem
    baixar o resumo do dia inteiro a cada 10 min. None: o ERP não tem a rota (imagem de antes da
    M-540) ou respondeu outra coisa. Sem resposta, levanta (httpx.TransportError)."""
    r = await erp.get(ROTA, params={"dia": DIA_SEM_RESUMO})
    try:
        chave = r.json().get("chave")
    except (ValueError, AttributeError):
        return None
    return chave if chave in CHAVES else None


async def _ultima_chave() -> str | None:
    from app.redis_client import redis

    try:
        chave = await redis.get(CHAVE_REDIS)
    except RedisError as exc:
        logger.warning("reserva_pedidos_alerta_sem_redis", error=str(exc))
        return None
    return chave if chave in CHAVES else None


async def _guardar_chave(chave: str) -> None:
    from app.redis_client import redis

    try:
        await redis.set(CHAVE_REDIS, chave)
    except RedisError as exc:
        logger.warning("reserva_pedidos_alerta_sem_redis", error=str(exc))


async def lembrar_chave() -> str | None:
    """A chave de agora no ERP, guardada como a última vista (cron a cada 10 min). Sem resposta,
    sem a rota (imagem de antes da M-540) ou resposta torta: não guarda nada, e a última vista
    continua. Nunca levanta."""
    try:
        async with _erp() as erp:
            chave = await chave_no_erp(erp)
    except httpx.HTTPError:
        return None
    if chave:
        await _guardar_chave(chave)
    return chave


def _dia_curto(dia: str) -> str:
    return f"{dia[8:10]}/{dia[5:7]}" if len(dia) == 10 else dia


def _hora(valor: Any) -> str:
    """'2026-12-07T13:05:00+00:00' → '07/12 10:05' (Brasília); o que não for data, como veio."""
    try:
        momento = datetime.fromisoformat(str(valor))
    except ValueError:
        return str(valor or "")
    if momento.tzinfo is None:
        momento = momento.replace(tzinfo=UTC)
    return momento.astimezone(BRASILIA).strftime("%d/%m %H:%M")


def _nome(sit: Any) -> str:
    """O nome da situação ('6' → 'Em aberto'); a que não é da carga, pelo número."""
    try:
        return SITUACOES_DA_CARGA.get(int(sit)) or str(sit)
    except (TypeError, ValueError):
        return str(sit or "?")


def _viva_fora(m: dict) -> str:
    texto = f"pedido {m['pedido']} em {m.get('nome') or _nome(m.get('situacao'))}"
    if m.get("troca"):
        quando = f", {_hora(m['quando'])}" if m.get("quando") else ""
        texto += f" ({m['troca']}{quando})"
    return texto


def _lista(
    nome: str, itens: list, fmt, total: int | None = None, limite: int = NA_MENSAGEM
) -> str | None:
    if not itens:
        return None
    total = len(itens) if total is None else total
    partes = [fmt(i) for i in itens[:limite]]
    resto = total - len(partes)
    return f"{nome}: " + "; ".join(partes) + (f"; e mais {resto}" if resto > 0 else "") + "."


def _n(qtd: Any, um: str, varios: str) -> str:
    return f"{qtd} {um if str(qtd) == '1' else varios}"


def _sinal(texto: Any) -> str:
    s = str(texto)
    return s if s.startswith("-") else f"+{s}"


def _mensagem(rel: dict, esperando: int) -> str:
    """O texto do sino (simples, sem HTML): as listas do resumo, até 10 itens cada (as maiores
    diferenças, até 20)."""
    r = rel.get("reservado") or {}
    antes_de = str(rel.get("antes_de") or "ontem")
    if len(antes_de) == 10 and antes_de[4] == "-":  # o dia do resumo anterior
        antes_de = _dia_curto(antes_de)
    linhas = [
        f"Reservado: {r.get('antes', '0')} ({antes_de}) → {r.get('depois', '0')} agora, "
        f"{_n(r.get('pedidos', 0), 'pedido', 'pedidos')}, "
        f"{_n(r.get('unidades', '0'), 'unidade', 'unidades')} nas peças."
    ]
    situacoes = rel.get("por_situacao") or {}
    if situacoes:
        linhas.append(
            "Pedidos que reservam: "
            + "; ".join(
                f"{s.get('nome') or sit} {s.get('pedidos', 0)} ({s.get('unidades', '0')} un.)"
                for sit, s in situacoes.items()
            )
            + "."
        )
    linhas += [
        _lista(
            f"Produtos que mudaram ({rel.get('mudaram_total', 0)}), as maiores diferenças",
            rel.get("maiores") or [],
            lambda m: f"{m['codigo']} {m['antes']} → {m['depois']} ({_sinal(m['diferenca'])})",
            rel.get("mudaram_total"),
            MAIORES_NA_MENSAGEM,
        ),
        _lista(
            "Disponível negativo",
            rel.get("disponivel_negativo") or [],
            lambda m: (
                f"{m['codigo']} (Estoque {m['estoque']}, Reservado {m['reservado']}, "
                f"Disponível {m['disponivel']})"
            ),
        ),
        _lista(
            "Códigos não encontrados",
            rel.get("nao_encontrados") or [],
            lambda m: (
                f"{m['codigo']} (pedidos {', '.join(m.get('pedidos') or [])}; "
                f"{m.get('unidades', '0')} un." + (f"; {m['dica']}" if m.get("dica") else "") + ")"
            ),
        ),
        _lista(
            "Reserva fora de Em aberto, Em digitação e Verificar Cancelamento",
            rel.get("vivas_fora") or [],
            _viva_fora,
        ),
        _lista(
            "Trocas fora do quadro (a reserva continua)",
            rel.get("trocas_alerta") or [],
            lambda m: f"pedido {m.get('numero')} {_nome(m.get('de'))} → {_nome(m.get('para'))}",
        ),
        _lista(
            "Pedidos esperando refazer",
            rel.get("esperando_refazer") or [],
            lambda m: (
                f"{m.get('numero')} ({m.get('tentativas')} tentativas"
                + (f"; erro: {m['ultimo_erro']}" if m.get("ultimo_erro") else "")
                + ")"
            ),
        ),
        _lista(
            "Produtos com o Reservado fora do livro",
            rel.get("livro_x_saldo") or [],
            lambda m: f"{m['codigo']} (livro {m['livro']}, Reservado {m['reservado']})",
        ),
    ]
    if rel.get("quadro_sem_lancar"):
        linhas.append(
            "Pedidos transições sem nenhuma linha com Lançar reserva: só o pedido novo em Em "
            "aberto reserva."
        )
    if rel.get("chave") == "pausada":
        linhas.append(f"Motor pausado desde {_hora(rel.get('pausada_desde'))}.")
    if rel.get("espelho"):
        linhas.append(str(rel["espelho"]).capitalize() + ".")
    if esperando:
        linhas.append(f"Estornos de devolução esperando a reserva sair: {esperando}.")
    linhas.append(
        f"Relatório completo no ERP: reserva-pedidos-{rel.get('dia') or ''}.json "
        "(pasta do banco do ERP)."
    )
    return "\n".join(x for x in linhas if x)


def _payload(dia: str, chave: str, rel: dict, esperando: int) -> dict[str, Any]:
    """O resumo que fica no alerta (sem a foto do Reservado de cada código: ela é do ERP)."""
    corta = {
        k: (rel.get(k) or [])[:NO_PAYLOAD]
        for k in (
            "maiores",
            "nao_encontrados",
            "disponivel_negativo",
            "vivas_fora",
            "trocas_alerta",
            "esperando_refazer",
            "livro_x_saldo",
        )
    }
    return {
        "dia": dia,
        "chave": chave,
        "gravacao": rel.get("gravacao"),
        "texto": rel.get("texto"),
        "reservado": rel.get("reservado"),
        "antes_de": rel.get("antes_de"),
        "mudaram_total": rel.get("mudaram_total"),
        "por_situacao": rel.get("por_situacao"),
        **corta,
        "quadro_sem_lancar": bool(rel.get("quadro_sem_lancar")),
        "motor": rel.get("motor"),
        "espelho": rel.get("espelho"),
        "estornos_esperando": esperando,
    }


def _tem_problema(rel: dict, esperando: int) -> bool:
    listas = (
        "disponivel_negativo",
        "nao_encontrados",
        "vivas_fora",
        "trocas_alerta",
        "esperando_refazer",
        "livro_x_saldo",
    )
    return (
        any(rel.get(k) for k in listas)
        or bool(rel.get("quadro_sem_lancar"))
        or rel.get("chave") == "pausada"
        or esperando > 0
    )


async def _avisar(titulo: str, mensagem: str, **kw: Any) -> bool:
    ok = await alerts.avisar_administradores(titulo, mensagem, **kw)
    if not ok:
        logger.warning("reserva_pedidos_alerta_nao_gravou", titulo=titulo[:80])
    return ok


async def alerta_diario(agora: datetime | None = None) -> dict[str, Any]:
    """O aviso do dia (cron 11:15 UTC = 08:15 BRT). Nunca levanta. Devolve o que aconteceu:
    {dia, resultado ('avisou' | 'desligada' | 'faltou' | 'nao_saiu' | 'so_log'), chave, ...}."""
    from app.services import devolucao_erp

    dia = (agora or datetime.now(UTC)).astimezone(UTC).date().isoformat()
    curto = _dia_curto(dia)
    status, corpo, erro = await ler_relatorio(dia)
    chave = corpo.get("chave") if isinstance(corpo, dict) else None
    chave = chave if chave in CHAVES else None
    relatorio = corpo.get("relatorio") if isinstance(corpo, dict) else None

    if chave == "desligada" and status in (200, 404):
        await _guardar_chave(chave)
        return {"dia": dia, "resultado": "desligada", "chave": chave}

    if status == 200 and chave and isinstance(relatorio, dict):
        await _guardar_chave(chave)
        esperando = await devolucao_erp.esperando_reserva()
        rel = {**relatorio, "chave": relatorio.get("chave") or chave}
        titulo = str(rel.get("texto") or f"Reserva pelos pedidos (ERP) {curto}")
        problema = _tem_problema(rel, esperando)
        if esperando and "estornos" not in titulo:
            titulo += f", {esperando} estornos de devolução esperando a reserva sair"
        await _avisar(
            titulo,
            _mensagem(rel, esperando),
            severity=AlertSeverity.WARNING if problema else AlertSeverity.INFO,
            payload=_payload(dia, chave, rel, esperando),
            dedupe_key=f"m540_reserva:{dia}",
        )
        return {"dia": dia, "resultado": "avisou", "chave": chave, "estornos": esperando}

    if status == 404 and chave:
        await _guardar_chave(chave)
        await _avisar(
            f"Reserva pelos pedidos (ERP) {curto}: o resumo do dia não saiu",
            f"A reserva pelos pedidos está {chave} no ERP, mas o resumo de hoje não foi feito "
            "(ele sai depois das 07:50, na rodada de reserva do erp_worker). Confira o log do "
            "erp_worker: o Reservado pode não estar acompanhando os pedidos.",
            severity=AlertSeverity.WARNING,
            payload={"dia": dia, "chave": chave, "status": status},
            dedupe_key=f"m540_reserva_falta:{dia}",
        )
        return {"dia": dia, "resultado": "faltou", "chave": chave}

    # Sem resposta, sem a rota (404 sem chave: imagem de antes da M-540), erro ou resposta torta.
    motivo = erro or f"resposta {status}"
    ultima = await _ultima_chave()
    if ultima in LIGADA:
        await _avisar(
            f"Reserva pelos pedidos (ERP) {curto}: o resumo do dia não saiu "
            "(ERP sem resposta ou sem a M-540)",
            f"Na última leitura a reserva pelos pedidos estava {ultima}, e hoje o ERP não "
            f"respondeu o resumo ({motivo}). Se a imagem do ERP voltou para uma de antes da M-540, "
            "o Reservado parou de acompanhar os pedidos: desfaça a M-540 antes de voltar a imagem "
            "(reserva_pedidos_m540 --desfazer --gravar).",
            severity=AlertSeverity.ERROR,
            payload={"dia": dia, "ultima_chave": ultima, "status": status, "erro": erro},
            dedupe_key=f"m540_reserva_falta:{dia}",
        )
        return {"dia": dia, "resultado": "nao_saiu", "chave": ultima, "motivo": motivo}
    logger.info("reserva_pedidos_alerta_sem_resumo", dia=dia, motivo=motivo, ultima=ultima)
    return {"dia": dia, "resultado": "so_log", "chave": ultima, "motivo": motivo}
