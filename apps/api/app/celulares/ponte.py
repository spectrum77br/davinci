"""A sessão de tela: WebSocket do navegador ⇄ TCP da tela do celular.

Os bytes passam sem mexer (o noVNC fala RFB direto com o droidVNC-NG; esta
ponte é como o websockify). Em volta:
- tempo máximo (CELULARES_SESSAO_MAX_MIN) e sem uso (CELULARES_OCIOSO_MIN):
  "uso" é qualquer mensagem do navegador que não seja só pedido de quadro
  (FramebufferUpdateRequest, tipo 3, 10 bytes), ou seja: toque, movimento do
  mouse, tecla, colar texto. Só olhar, sem mexer, também conta como sem uso;
- a vigia renova a trava no Redis e fecha a sessão quando: alguém clicou em
  "Encerrar" (registro deste processo), a trava sumiu ou virou de outra
  sessão (a mesma pessoa abriu de novo);
- no fim: solta a trava, manda "stop" ao controle (a captura para — menos
  quando a própria pessoa abriu de novo, que precisa da tela ligada, ou
  quando o "Encerrar" já mandou) e grava o fim no Histórico.

Códigos de fechamento do WebSocket (o navegador mostra o texto):
  4001 Sessão encerrada · 4002 Tempo máximo · 4003 Sem uso · 4004 Aberta de
  novo em outra aba · 4005 Encerrada em outra tela · 4502 A tela do celular não
  abriu · 4503 O celular caiu · 4500 Erro na ponte.

4502 × 4503 atrás do sshd do túnel: com o túnel de pé, a porta 15900+id é do
sshd, que ACEITA a conexão e só então pede ao celular; se o droidVNC-NG não
está servindo, o celular recusa e o sshd fecha sem mandar nada. Então:
- conexão recusada ou sem resposta = ninguém segura a porta = o túnel do
  celular caiu (4503);
- aceitou e fechou antes do 1º byte (o cumprimento "RFB 003.008") = o túnel
  está de pé, mas a tela não abriu (4502);
- fechou depois de já ter passado tela = o celular caiu (4503).
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import Awaitable, Callable

import structlog
from fastapi import WebSocket
from starlette.websockets import WebSocketState

from app.celulares import controle, sessao
from app.config import get_settings

logger = structlog.get_logger()

# A vigia olha a cada VIGIA_S e renova a trava a cada RENOVAR_S (os testes encurtam).
VIGIA_S = 0.5
RENOVAR_S = 10.0
LEITURA = 65536
# Nenhuma mensagem do noVNC chega perto disto (o "Colar texto" é a maior).
MENSAGEM_MAX = 1 << 20

FECHAMENTO: dict[str, tuple[int, str]] = {
    "botao": (4001, "Sessão encerrada"),
    "desativado": (4001, "Sessão encerrada"),
    "tempo_maximo": (4002, "Tempo máximo"),
    "ocioso": (4003, "Sem uso"),
    "substituida": (4004, "Aberta de novo em outra aba"),
    "sumiu": (4005, "Encerrada em outra tela"),
    "sem_tela": (4502, "A tela do celular não abriu"),
    "celular_caiu": (4503, "O celular caiu"),
    "erro": (4500, "Erro na ponte"),
    "grande": (4500, "Erro na ponte"),
}


def eh_uso(dados: bytes) -> bool:
    """Falso só quando a mensagem é inteira de pedidos de quadro (tipo 3)."""
    if not dados or len(dados) % 10:
        return True
    return any(dados[i] != 3 for i in range(0, len(dados), 10))


def limites() -> tuple[float, float]:
    """(tempo máximo, sem uso) em segundos."""
    s = get_settings()
    return max(1, s.celulares_sessao_max_min) * 60.0, max(1, s.celulares_ocioso_min) * 60.0


async def rodar(
    ws: WebSocket,
    *,
    viva: sessao.SessaoViva,
    ao_terminar: Callable[[str], Awaitable[None]],
) -> str:
    """Roda a sessão até acabar; devolve o motivo. `ws` já aceito."""
    max_s, ocioso_s = limites()
    cid = viva.celular_id
    host, porta = controle.endereco_vnc(cid)
    try:
        leitor, escritor = await asyncio.wait_for(asyncio.open_connection(host, porta), 5)
    except (OSError, TimeoutError):
        motivo = "celular_caiu"
        await _fechar(ws, motivo)
        await _finalizar(viva, motivo, ao_terminar)
        return motivo

    sessao.registrar(viva)
    t0 = time.monotonic()
    ultimo_uso = [t0]

    async def do_navegador() -> str:
        while True:
            msg = await ws.receive()
            if msg["type"] == "websocket.disconnect":
                return "fechou"
            dados = msg.get("bytes")
            if dados is None:
                continue  # texto: o noVNC só manda binário
            if len(dados) > MENSAGEM_MAX:
                return "grande"
            if eh_uso(dados):
                ultimo_uso[0] = time.monotonic()
            escritor.write(dados)
            await escritor.drain()

    async def do_celular() -> str:
        recebeu = False
        while True:
            dados = await leitor.read(LEITURA)
            if not dados:
                return "celular_caiu" if recebeu else "sem_tela"
            recebeu = True
            await ws.send_bytes(dados)

    async def vigia() -> str:
        renovado = time.monotonic()
        while True:
            await asyncio.sleep(VIGIA_S)
            if viva.parar_motivo:
                return viva.parar_motivo
            agora = time.monotonic()
            if agora - t0 >= max_s:
                return "tempo_maximo"
            if agora - ultimo_uso[0] >= ocioso_s:
                return "ocioso"
            if agora - renovado >= RENOVAR_S:
                renovado = agora
                try:
                    estado = await sessao.renovar(cid, viva.sid)
                except Exception:  # noqa: BLE001 - Redis piscou: tenta na próxima
                    logger.warning("celulares_trava_renovar_falhou", celular_id=cid)
                    continue
                if estado != "ok":
                    return estado

    tarefas = [
        asyncio.create_task(do_navegador()),
        asyncio.create_task(do_celular()),
        asyncio.create_task(vigia()),
    ]
    motivo = "erro"
    try:
        feitas, _ = await asyncio.wait(tarefas, return_when=asyncio.FIRST_COMPLETED)
        primeira = next(iter(feitas))
        if primeira.cancelled() or primeira.exception() is not None:
            exc = None if primeira.cancelled() else primeira.exception()
            # O navegador sumir no meio de um envio também é "aba fechada".
            motivo = "fechou" if _eh_desconexao(exc) else "erro"
            if motivo == "erro":
                logger.warning("celulares_ponte_erro", celular_id=cid, erro=type(exc).__name__)
        else:
            motivo = primeira.result()
    finally:
        for t in tarefas:
            t.cancel()
        await asyncio.gather(*tarefas, return_exceptions=True)
        escritor.close()
        with contextlib.suppress(Exception):
            await asyncio.wait_for(escritor.wait_closed(), 2)
        # O "Encerrar" marca a sessão ANTES de mandar o stop: se o celular
        # caiu por causa do stop, o motivo continua sendo o botão.
        if viva.parar_motivo:
            motivo = viva.parar_motivo
        sessao.desregistrar(viva)
    if motivo != "fechou":
        await _fechar(ws, motivo)
    await _finalizar(viva, motivo, ao_terminar)
    return motivo


def _eh_desconexao(exc: BaseException | None) -> bool:
    from starlette.websockets import WebSocketDisconnect

    return isinstance(exc, (WebSocketDisconnect, ConnectionError))


async def _fechar(ws: WebSocket, motivo: str) -> None:
    codigo, texto = FECHAMENTO.get(motivo, (4500, "Erro na ponte"))
    if ws.application_state == WebSocketState.DISCONNECTED:
        return
    with contextlib.suppress(Exception):
        await ws.close(code=codigo, reason=texto)


async def _finalizar(viva, motivo: str, ao_terminar) -> None:
    # A trava: só a desta sessão (a substituta é de outra).
    with contextlib.suppress(Exception):
        await sessao.soltar(viva.celular_id, viva.sid)
    try:
        await ao_terminar(motivo)
    except Exception as e:  # noqa: BLE001
        logger.warning("celulares_fim_falhou", celular_id=viva.celular_id, erro=type(e).__name__)
