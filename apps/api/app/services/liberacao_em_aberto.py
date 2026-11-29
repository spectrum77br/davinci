"""Liberar o pedido segurado DIRETO para Em aberto (M-174, 29/11/2026).

Até aqui, soltar um pedido de Aguardando Cancelamento (83955) passava SEMPRE por Atendido (9) e
depois Em aberto (6), porque o código supunha que o Bling recusa a direta — e no quadro do Bling a
ida a Atendido lança o estoque e a volta estorna logo depois (455 voltas em 436 pedidos de 15/10 a
29/11/2026; o 306636 ficou 5 dias preso em Atendido). O 306736 passou direto pela API em 02/11: a
direta pode já passar. O dono não decidiu criar a transição no quadro do Bling, então:

1. tenta 83955 → 6 direto ("A venda possui a mesma situação" ao pedir 6 = feito);
2. se a direta der erro, RELÊ a situação do pedido:
   - já em 6: terminou;
   - ainda em 83955: faz 9 e 6, como antes ("dois passos");
   - outra situação: não mexe e registra (quem chama decide o resto);
3. `PEDIDO_LIBERACAO_DIRETA=false` (settings.pedido_liberacao_direta) desliga a tentativa direta:
   sempre os dois passos.

Uma função só para os três lugares que liberam: o Robô da Margem (`margem_auto_hold._liberar_one`),
o Aprovar da aba Margem quando a situação é 83955 (`routers/margens`; o do celular usa o da aba) e a
troca de produto do Atendimento (`atendimento/troca._voltar_para_em_aberto`). O tratamento dos que
já estão parados em Atendido continua em cada um (lá a situação é 9 e o passo é só o 6).

LOG de cada liberação: o evento `pedido_liberacao_em_aberto` (um por liberação) com o pedido, quem
liberou (`origem`), o `caminho` ("direto" | "dois passos"), o `resultado` ("liberado",
"ja_em_aberto", "outra_situacao", "erro") e, quando a direta foi recusada, o código HTTP e o texto
da recusa (`error.fields[0].msg`, senão `description`/`message`). Contar por dia: pelo log
(`grep pedido_liberacao_em_aberto` agrupando por dia e `caminho`) ou, de forma durável, pelo
histórico de situação (M-173): `de_id = 83955 AND para_id = 6` × `de_id = 83955 AND para_id = 9`
por `date(quando AT TIME ZONE 'America/Sao_Paulo')`.

As trocas de situação passam por `update_order_situacao`, que grava o histórico (quem fez = a marca
`pedido_situacao_historico.quem_fez(...)` de quem chama).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import httpx
import structlog

from app.config import get_settings

logger = structlog.get_logger()

SITUACAO_EM_ABERTO = 6
SITUACAO_ATENDIDO = 9
SITUACAO_AGUARDANDO_CANCELAMENTO = 83955

CAMINHO_DIRETO = "direto"
CAMINHO_DOIS_PASSOS = "dois passos"

RESULTADO_LIBERADO = "liberado"
RESULTADO_JA_EM_ABERTO = "ja_em_aberto"
RESULTADO_OUTRA_SITUACAO = "outra_situacao"
RESULTADO_ERRO = "erro"


@dataclass
class Andamento:
    """O que já foi feito (quem chama lê depois de um erro): o PATCH em curso e se o pedido já
    passou por Atendido."""

    passo: int | None = None
    passou_por_atendido: bool = False
    feitos: list[int] = field(default_factory=list)


@dataclass(frozen=True)
class Liberacao:
    ok: bool  # o pedido está em Em aberto (liberado agora ou já estava)
    caminho: str  # "direto" | "dois passos"
    resultado: str
    situacao_lida: str | None = None  # a releitura, quando a direta deu erro
    recusa_http: int | None = None
    recusa_texto: str | None = None


def texto_da_recusa(exc: BaseException) -> tuple[int | None, str | None]:
    """(código HTTP, texto) do erro da direta: `error.fields[0].msg`, senão `description` /
    `message` (como routers/margens._bling_error_message)."""
    resp = getattr(exc, "response", None)
    if not isinstance(exc, httpx.HTTPStatusError) or resp is None:
        return None, (str(exc) or type(exc).__name__)[:300]
    code = resp.status_code
    try:
        body = resp.json()
    except ValueError:
        return code, (resp.text or "")[:300] or None
    error = body.get("error") if isinstance(body, dict) else None
    if isinstance(error, dict):
        fields = error.get("fields")
        if isinstance(fields, list) and fields:
            first = fields[0]
            if isinstance(first, dict) and first.get("msg"):
                return code, str(first["msg"])[:300]
        for key in ("description", "message"):
            if error.get(key):
                return code, str(error[key])[:300]
    return code, (resp.text or "")[:300] or None


def _situacao(order: dict[str, Any] | None) -> str:
    return str(((order or {}).get("situacao") or {}).get("id") or "").strip()


def passos_previstos() -> str:
    """O caminho, para os textos (prévia da troca, docstrings de tela)."""
    if get_settings().pedido_liberacao_direta:
        return "83955 → 6 (recusada a direta: 83955 → 9 → 6)"
    return "83955 → 9 → 6"


async def liberar_para_em_aberto(
    client: Any,
    bling_id: int,
    *,
    pedido: str | None = None,
    origem: str,
    andamento: Andamento | None = None,
    ao_passar_por_atendido: Callable[[], Awaitable[None]] | None = None,
) -> Liberacao:
    """Leva o pedido de Aguardando Cancelamento para Em aberto (direta e, recusada, dois passos).

    Erro do Bling no meio (na releitura ou nos dois passos) PROPAGA, como antes: quem chama não
    muda nada local (`andamento.passo` diz em qual PATCH foi; `passou_por_atendido` se o 9 já
    passou). `ao_passar_por_atendido` roda logo depois do PATCH 9 aceito (a troca do Atendimento
    grava o estado `em_atendido` ali)."""
    and_ = andamento if andamento is not None else Andamento()
    base = {"pedido": pedido, "bling_id": int(bling_id), "origem": origem}

    async def _patch(alvo: int) -> bool:
        and_.passo = alvo
        mudou = await client.update_order_situacao(int(bling_id), alvo)
        and_.feitos.append(alvo)
        if alvo == SITUACAO_ATENDIDO:
            and_.passou_por_atendido = True
            if ao_passar_por_atendido is not None:
                await ao_passar_por_atendido()
        return mudou is not False

    async def _dois_passos(**extra: Any) -> Liberacao:
        try:
            await _patch(SITUACAO_ATENDIDO)
            await _patch(SITUACAO_EM_ABERTO)
        except Exception as exc:
            http, texto = texto_da_recusa(exc)
            logger.warning(
                "pedido_liberacao_em_aberto",
                **base,
                caminho=CAMINHO_DOIS_PASSOS,
                resultado=RESULTADO_ERRO,
                passo=and_.passo,
                erro_http=http,
                erro=texto,
                **extra,
            )
            raise
        logger.info(
            "pedido_liberacao_em_aberto",
            **base,
            caminho=CAMINHO_DOIS_PASSOS,
            resultado=RESULTADO_LIBERADO,
            **extra,
        )
        return Liberacao(
            ok=True,
            caminho=CAMINHO_DOIS_PASSOS,
            resultado=RESULTADO_LIBERADO,
            situacao_lida=extra.get("situacao_lida"),
            recusa_http=extra.get("http"),
            recusa_texto=extra.get("bling"),
        )

    if not get_settings().pedido_liberacao_direta:
        return await _dois_passos(motivo="chave desligada")

    try:
        mudou = await _patch(SITUACAO_EM_ABERTO)
    except Exception as exc:  # a direta deu erro: relê antes de qualquer outro passo
        http, texto = texto_da_recusa(exc)
        try:
            vivo = await client.get_order(int(bling_id))
        except Exception as exc_leitura:
            logger.warning(
                "pedido_liberacao_em_aberto",
                **base,
                caminho=CAMINHO_DIRETO,
                resultado=RESULTADO_ERRO,
                passo=SITUACAO_EM_ABERTO,
                http=http,
                bling=texto,
                releitura=type(exc_leitura).__name__,
            )
            raise exc from exc_leitura
        sit = _situacao(vivo)
        if sit == str(SITUACAO_EM_ABERTO):
            logger.info(
                "pedido_liberacao_em_aberto",
                **base,
                caminho=CAMINHO_DIRETO,
                resultado=RESULTADO_LIBERADO,
                http=http,
                bling=texto,
                situacao_lida=sit,
            )
            return Liberacao(
                ok=True,
                caminho=CAMINHO_DIRETO,
                resultado=RESULTADO_LIBERADO,
                situacao_lida=sit,
                recusa_http=http,
                recusa_texto=texto,
            )
        if sit == str(SITUACAO_AGUARDANDO_CANCELAMENTO):
            return await _dois_passos(http=http, bling=texto, situacao_lida=sit)
        logger.warning(
            "pedido_liberacao_em_aberto",
            **base,
            caminho=CAMINHO_DIRETO,
            resultado=RESULTADO_OUTRA_SITUACAO,
            http=http,
            bling=texto,
            situacao_lida=sit or None,
        )
        return Liberacao(
            ok=False,
            caminho=CAMINHO_DIRETO,
            resultado=RESULTADO_OUTRA_SITUACAO,
            situacao_lida=sit or None,
            recusa_http=http,
            recusa_texto=texto,
        )

    resultado = RESULTADO_LIBERADO if mudou else RESULTADO_JA_EM_ABERTO
    logger.info("pedido_liberacao_em_aberto", **base, caminho=CAMINHO_DIRETO, resultado=resultado)
    return Liberacao(ok=True, caminho=CAMINHO_DIRETO, resultado=resultado)
