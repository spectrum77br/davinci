"""O "stop" que não chegou ao celular (10/12/2026).

O caso: 14:21 a sessão da tela (via São Paulo) caiu porque o celular perdeu a
internet. O fim da sessão mandou o "stop", mas o celular estava sem túnel
(celular_offline): o Histórico ganhou "desligar falhou" e parou aí. 14:28 o
túnel voltou e a captura continuou LIGADA, sem ninguém vendo, até alguém
desligar pelo cabo. Sozinho, o celular só para depois de 30 min (a vigia do
Termux). Com a captura ligada, a facial do titular pode falhar.

Agora o "stop" que falha deixa uma marca no Redis principal e a vigia daqui
manda de novo quando o celular voltar:

- Marca `davinci:celulares:stop_pendente` (hash: id do celular → JSON com
  "desde" (epoch), "motivo", "erro" e "nome"). Vale VALIDADE_S (2 h): depois
  disso a vigia do Termux já parou a tela e a marca só sai.
  - motivo "stop_falhou": um "stop" deu ControleError (o fim da tela, o
    Encerrar, a reserva que não conectou, a desativação com a trava só
    reservada, o "stop" insistente depois de um start calado). "celular_erro"
    também marca: "erro ocupado" (outro start/stop rodando lá) e "erro
    nao_desligou" querem dizer que o celular NÃO confirmou que parou. Marca a
    mais custa um "stop" a mais (o celular aceita repetido); marca a menos
    custa até 30 min de captura ligada.
  - motivo "captura_sem_sessao": a rede de segurança da lista (e da varredura
    do boot). A sonda viu a tela LIGADA sem trava nenhuma (ex.: a api
    reiniciou no meio de uma sessão e ninguém mandou o "stop"). Também a
    sessão pela SP que a api reiniciada não conhece: o pulso ou o /fim dela
    solta a trava e marca (routers/celulares_sp.py). Não renova a marca que
    já existe (HSETNX): senão a lista, que recarrega a cada poucos segundos,
    nunca a deixaria ficar velha (nem zeraria as tentativas).
  Marca de "stop" que o celular recusou (ver a vigia) guarda também
  "tentativas" e "proxima" (epoch da próxima tentativa).
- A vigia (uma por processo, como a da SP): liga quando há marca e roda
  enquanto houver. A cada VIGIA_S, para cada celular marcado:
  - marca nova (menos de IDADE_MIN_S): espera a próxima volta;
  - há trava ou sessão viva aqui (alguém abriu): tira a marca sem "stop". A
    sessão nova é dona da captura, e o fim dela manda o "stop" de novo;
  - antes da "proxima" tentativa: espera;
  - pergunta o "status" antes, para todo motivo. Já desligada ("ok
    desligado") = tira a marca sem "stop" nem Histórico, só o log (a vigia do
    Termux pode ter parado a tela; a sonda da lista pode ter visto a tela
    ligada no meio de um Encerrar normal: o "stop" leva até ~9 s e a resposta
    fica guardada 10 s). Celular fora: a marca fica para a próxima volta;
  - confere a trava de novo e manda o "stop" com espera curta. Deu certo:
    tira a marca e grava no Histórico, como "Sistema" (sem pessoa, como os
    robôs: app/historico/sistema.py); a pessoa da sessão que falhou vai nos
    itens. Celular fora (celular_offline): tenta de novo na próxima volta.
    Celular respondeu e não parou ("erro nao_desligou", "erro ocupado",
    calado, resposta estranha): adia, dobrando o intervalo a cada falha
    (ADIAR_PRIMEIRO_S, 40, 80 s… até ADIAR_MAX_S), em vez de um "stop" a cada
    20 s por 2 h. A rede de segurança da lista não zera isso (HSETNX).
- Depois de reiniciar a api, o lifespan (app/main.py) liga a vigia direto,
  sem ler o Redis (sem marca, ela desliga na 1ª volta), e uma varredura única
  marca a tela que ficou ligada sem sessão (routers/celulares.py
  `ligar_no_boot`).

A corrida que ainda sobra: entre a última leitura da trava e o "stop" chegar
ao celular (a ida até o Brasil, fração de segundo), alguém pode clicar em
Abrir. Se o "start" dele rodar lá antes do nosso "stop", a captura que ele
acabou de ligar para: a tela dele fecha com "A tela do celular não abriu" (ou
"O celular caiu") e ele abre de novo. Não é silencioso e não deixa nada ligado.
Fechar de vez pediria a vigia segurar a trava durante o "stop" (o Abrir veria
"em uso" por alguns segundos).

A api roda num processo só. Com mais de um, cada um teria a sua vigia: o
"stop" é repetível, só o Histórico poderia sair dobrado.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import structlog

import app.db as _db
from app.celulares import controle, historico, sessao
from app.historico.sistema import VIA_SISTEMA

logger = structlog.get_logger()

K_PENDENTES = f"{sessao.PREFIXO}stop_pendente"
VALIDADE_S = 2 * 3600
VIGIA_S = 20.0
# Um pouco menos que VIGIA_S: a marca nova é tratada já na 1ª volta da vigia.
IDADE_MIN_S = 18.0
# O "stop" leva até ~9 s lá (~4 s esperando outro comando). Passou disto, a
# marca fica e a volta seguinte pega o "ok desligado" rápido.
ESPERA_STOP_S = 10.0
# O "stop" que o celular recebe e não confirma: a próxima tentativa depois
# disto, dobrando a cada falha, até o teto.
ADIAR_PRIMEIRO_S = 20.0
ADIAR_MAX_S = 600.0

STOP_FALHOU = "stop_falhou"
CAPTURA_SEM_SESSAO = "captura_sem_sessao"
# Todos os códigos do ControleError marcam (ver o começo: "celular_erro" também).
ERROS_QUE_MARCAM = frozenset(
    {"celular_offline", "celular_sem_resposta", "celular_resposta_invalida", "celular_erro"}
)

# O evento do Histórico não vem de rota nenhuma: este caminho só diz de onde.
ROTA = "/api/celulares/{celular_id}/stop-pendente"


def _agora() -> float:
    # Relógio de parede: a marca sobrevive à api reiniciando (os testes trocam).
    return time.time()


def _ler_marca(bruto: Any) -> dict:
    """A marca guardada; ilegível = {} (sem "desde": a vigia a tira como vencida)."""
    try:
        d = json.loads(bruto)
    except (TypeError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


async def ler() -> dict[int, dict]:
    """As marcas: id do celular → marca. Campo que não é id fica de fora (sai
    com o hash, VALIDADE_S depois da última marca). Um await só: a vigia
    decide parar logo depois desta leitura (ver vigiar_pendentes)."""
    r = await sessao._redis()
    marcas: dict[int, dict] = {}
    for campo, bruto in (await r.hgetall(K_PENDENTES) or {}).items():
        try:
            cid = int(campo)
        except (TypeError, ValueError):
            continue
        marcas[cid] = _ler_marca(bruto)
    return marcas


async def marcar(
    celular_id: int, *, motivo: str, erro: str | None = None, nome: str | None = None
) -> bool:
    """Grava a marca. "stop_falhou" substitui a que houver (a falha mais nova,
    com a pessoa dela); "captura_sem_sessao" não mexe na que já existe.
    Devolve se há marca agora (Redis fora = False, só o log)."""
    marca = {"desde": _agora(), "motivo": motivo, "erro": erro, "nome": nome}
    texto = json.dumps(marca)
    try:
        r = await sessao._redis()
        if motivo == CAPTURA_SEM_SESSAO:
            nova = bool(await r.hsetnx(K_PENDENTES, str(int(celular_id)), texto))
        else:
            await r.hset(K_PENDENTES, str(int(celular_id)), texto)
            nova = True
        await r.expire(K_PENDENTES, VALIDADE_S)
    except Exception as e:  # noqa: BLE001 - quem chama segue (o fim da tela, a lista)
        logger.warning(
            "celulares_stop_pendente_nao_gravado", celular_id=celular_id, erro=type(e).__name__
        )
        return False
    if nova:
        logger.warning("celulares_stop_pendente", celular_id=celular_id, motivo=motivo, erro=erro)
    return True


async def stop_falhou(celular_id: int, erro: str | None, *, nome: str | None) -> bool:
    """Um "stop" deu ControleError `erro`: marca. Devolve se ficou marcado."""
    if erro not in ERROS_QUE_MARCAM:
        return False
    return await marcar(celular_id, motivo=STOP_FALHOU, erro=erro, nome=nome)


async def captura_sem_sessao(celular_id: int) -> bool:
    """A lista viu a tela ligada sem trava: marca (se ainda não houver)."""
    return await marcar(celular_id, motivo=CAPTURA_SEM_SESSAO)


async def tirar(celular_id: int, marca: dict) -> bool:
    """Tira a marca, só se ainda for a mesma que a vigia leu: uma falha nova
    no meio da volta fica para a próxima. Ler e apagar não é atômico: uma
    falha gravada entre os dois (milissegundos; uma sessão inteira teria de
    abrir e fechar ali) se perderia, e sobraria a rede de segurança da lista."""
    r = await sessao._redis()
    campo = str(int(celular_id))
    bruto = await r.hget(K_PENDENTES, campo)
    if bruto is not None and _ler_marca(bruto) != marca:
        return False
    await r.hdel(K_PENDENTES, campo)
    return True


def _numero(v: Any) -> bool:
    return not isinstance(v, bool) and isinstance(v, int | float)


async def adiar(celular_id: int, marca: dict, agora: float) -> dict | None:
    """O celular recebeu o "stop" e não confirmou: grava na marca mais uma
    tentativa e quando vem a próxima (ADIAR_PRIMEIRO_S, dobrando, até
    ADIAR_MAX_S). Como `tirar`, só se a marca ainda for a que a vigia leu.
    Devolve a marca nova (None = mudou no meio, a próxima volta lê a nova)."""
    feitas = marca.get("tentativas")
    n = (feitas if isinstance(feitas, int) and not isinstance(feitas, bool) else 0) + 1
    n = max(n, 1)
    espera = min(ADIAR_PRIMEIRO_S * 2 ** min(n - 1, 16), ADIAR_MAX_S)
    nova = {**marca, "tentativas": n, "proxima": agora + espera}
    r = await sessao._redis()
    campo = str(int(celular_id))
    bruto = await r.hget(K_PENDENTES, campo)
    if bruto is None or _ler_marca(bruto) != marca:
        return None
    await r.hset(K_PENDENTES, campo, json.dumps(nova))
    return nova


async def _tem_dono(celular_id: int) -> bool:
    """Alguém abriu o celular (trava no Redis ou sessão viva aqui)?"""
    if celular_id in sessao.VIVAS:
        return True
    return await sessao.ler_trava(celular_id) is not None


async def _celular(celular_id: int):
    """O nome e o titular para o Histórico (o banco fora não segura o registro)."""
    try:
        from app.models.celular import Celular

        async with _db.SessionLocal() as s:
            c = await s.get(Celular, celular_id)
        if c is not None:
            return SimpleNamespace(id=c.id, nome=c.nome, titular=c.titular)
    except Exception as e:  # noqa: BLE001
        logger.warning(
            "celulares_stop_pendente_sem_cadastro", celular_id=celular_id, erro=type(e).__name__
        )
    return SimpleNamespace(id=celular_id, nome=f"celular {celular_id}", titular=None)


async def _registrar(celular_id: int, marca: dict) -> None:
    fim = datetime.now(UTC)
    if marca.get("motivo") == CAPTURA_SEM_SESSAO:
        itens = [historico.MOTIVOS["captura_sem_sessao"]]
    else:
        erro = marca.get("erro")
        desde = datetime.fromtimestamp(float(marca["desde"]), UTC)
        itens = [
            f"o desligar de {historico.hora(desde)} falhou ({historico.MOTIVOS.get(erro, erro)})"
        ]
        if marca.get("nome"):
            itens.append(f"sessão de {marca['nome']}")
    itens.append(f"parada {historico.hora(fim)}")
    await historico.registrar(
        user=historico.SISTEMA,
        acao=historico.PAROU_PENDENTE,
        celular=await _celular(celular_id),
        status=200,
        itens=itens,
        rota=ROTA,
        caminho=ROTA.format(celular_id=celular_id),
        via=VIA_SISTEMA,
    )


async def _tratar(celular_id: int, marca: dict, agora: float) -> str:
    """Uma marca, numa volta da vigia. Devolve o que fez (vai ao log e aos testes):
    vencida | nova | dono | espera | fora | ja_parada | adiada | parou."""
    desde = marca.get("desde")
    if not _numero(desde) or agora - desde > VALIDADE_S:
        await tirar(celular_id, marca)
        logger.warning("celulares_stop_pendente_vencido", celular_id=celular_id)
        return "vencida"
    if agora - desde < IDADE_MIN_S:
        return "nova"
    if await _tem_dono(celular_id):
        await tirar(celular_id, marca)
        logger.info("celulares_stop_pendente_dono", celular_id=celular_id)
        return "dono"
    proxima = marca.get("proxima")
    if _numero(proxima) and agora < proxima:
        return "espera"
    # O "status" antes do "stop", qualquer que seja o motivo da marca.
    try:
        resposta = await controle.comando(celular_id, "status")
    except controle.ControleError as e:
        logger.info("celulares_stop_pendente_segue", celular_id=celular_id, erro=e.code)
        return "fora"
    finally:
        # A resposta que a lista guardou (até 10 s) pode estar velha.
        controle.esquecer(celular_id)
    if resposta == "ok desligado":
        await tirar(celular_id, marca)
        logger.info(
            "celulares_stop_pendente_ja_parada", celular_id=celular_id, motivo=marca.get("motivo")
        )
        return "ja_parada"
    # O "status" levou ida e volta: confere a trava de novo, logo antes do "stop".
    if await _tem_dono(celular_id):
        await tirar(celular_id, marca)
        logger.info("celulares_stop_pendente_dono", celular_id=celular_id)
        return "dono"
    try:
        await controle.comando(celular_id, "stop", espera=ESPERA_STOP_S)
    except controle.ControleError as e:
        if e.code == "celular_offline":
            logger.info("celulares_stop_pendente_segue", celular_id=celular_id, erro=e.code)
            return "fora"
        nova = await adiar(celular_id, marca, agora)
        logger.warning(
            "celulares_stop_pendente_adiado",
            celular_id=celular_id,
            erro=e.code,
            tentativas=(nova or {}).get("tentativas"),
        )
        return "adiada"
    finally:
        controle.esquecer(celular_id)
    await tirar(celular_id, marca)
    logger.warning(
        "celulares_stop_pendente_entregue", celular_id=celular_id, motivo=marca.get("motivo")
    )
    await _registrar(celular_id, marca)
    return "parou"


async def rodada(agora: float | None = None) -> dict[int, str]:
    """Uma volta da vigia em todas as marcas. Devolve id → o que fez."""
    agora = _agora() if agora is None else agora
    feito: dict[int, str] = {}
    for cid, marca in (await ler()).items():
        try:
            feito[cid] = await _tratar(cid, marca, agora)
        except Exception as e:  # noqa: BLE001 - uma marca com erro não segura as outras
            logger.warning("celulares_stop_pendente_falhou", celular_id=cid, erro=type(e).__name__)
            feito[cid] = "erro"
    return feito


_vigia_ligada = False


async def vigiar_pendentes() -> None:
    """Roda enquanto houver marca (uma vigia por processo). Redis fora: tenta
    na volta seguinte (a marca não se perde)."""
    global _vigia_ligada
    try:
        while True:
            await asyncio.sleep(VIGIA_S)
            try:
                await rodada()
                # Sem await entre esta leitura e o fim: uma marca gravada
                # depois dela encontra a vigia desligada e liga outra.
                if not await ler():
                    return
            except Exception as e:  # noqa: BLE001
                logger.warning("celulares_stop_pendente_vigia_falhou", erro=type(e).__name__)
    finally:
        _vigia_ligada = False


def ligar_vigia(agendar: Callable[[Coroutine[Any, Any, None]], None]) -> None:
    """Liga a vigia, se ainda não estiver rodando. `agendar` = o
    _em_segundo_plano do roteador (os testes o trocam)."""
    global _vigia_ligada
    if _vigia_ligada:
        return
    _vigia_ligada = True
    agendar(vigiar_pendentes())
