"""Histórico de situação de cada pedido de venda, em paralelo ao Bling (M-173).

Uma linha por TROCA de situação do pedido (não por item) em `pedido_situacao_historico`
(migration 0532), gravada em dois pontos:

1. `registrar_troca_davinci` — chamada por `BlingClient.update_order_situacao` depois que o Bling
   ACEITOU a troca (o "mesma situação" e a recusa não gravam). `de` = o último `para` do histórico
   do pedido; sem histórico, a situação do espelho `bling_orders`. A volta 83955 → 9 → 6 vira duas
   linhas, como no Bling.
2. `registrar_troca_fora` — chamada por `bling_orders.upsert_order` logo depois de ler a situação
   antiga: se a situação relida for diferente do último `para` (sem histórico: da antiga), a troca
   foi feita FORA do DaVinci (pessoa na tela do Bling ou integração; não se sabe qual) e vira uma
   linha "Fora do DaVinci", na hora da leitura, sem observação. A troca do próprio DaVinci não
   duplica: ela já é o último `para` quando a releitura chega (ou, se a releitura chegou antes,
   assume a linha de fora — ver UMA POR VEZ e LEITURA ATRASADA). Pedido novo não gera linha.

QUEM FEZ (item 2 e 3), nesta ordem: a pessoa dita por quem chama (`quem_fez(usuario_id=…)`), a
pessoa do clique (`historico.contexto.ator_atual()` num pedido de ESCRITA de pessoa, enquanto ele
marca o banco — `ator.grava`, o mesmo critério do Sistema › Histórico: o que roda depois da
resposta é do robô; o login = nome ou e-mail), o nome do robô (parâmetro `robo` ou a
marca `quem_fez(ROBO_…)` em volta da chamada) e, sem nada disso, "DaVinci". Hoje todo ponto que
muda a situação tem o nome do seu robô (ROBO_*, abaixo): "DaVinci" só aparece para um ponto novo
que nasça sem nome. A marca é uma ContextVar (o mesmo desenho de `threema_registro.envio`):
atravessa as funções do meio e não muda a assinatura de ninguém — os dublês do Bling dos testes
antigos continuam valendo.

CONFERÊNCIA (item 5): procura a linha origem → destino em Cadastros › Pedidos transições.
Achou ATIVA: `acoes_previstas` = cópia das caixinhas (as seis, com `linha_ativa` true), com o
estado "não executada" (item 6; nada é executado). Achou INATIVA (M-543): `fora_da_tabela = true`
e o alerta, como sem linha, mas a cópia das caixinhas vai junto, com `linha_ativa` false (a regra
do Reservado, M-544 e, usa as caixinhas de reserva lidas na hora da troca). Não achou linha
nenhuma: `fora_da_tabela = true`, sem cópia, e um alerta para os administradores (escopo
"adm"), um por par de/para por dia. Sem situação de antes (`de` nulo: o DaVinci ainda não conhecia
o pedido) não há transição para conferir: a linha fica com `fora_da_tabela = false`, sem ações e
sem alerta. Nunca bloqueia.

REGRA DE OURO: o histórico e o alerta NUNCA fazem a troca falhar, atrasar muito nem ser repetida.
- A linha do DaVinci é gravada numa sessão própria, com commit próprio, teto de 2 s e
  `statement_timeout`/`lock_timeout` curtos; qualquer erro vira o log
  `pedido_situacao_historico_falhou` e a troca segue.
- A releitura sem troca (o caso de sempre) só lê, num SAVEPOINT da sessão de quem relê (o erro
  volta só o savepoint; o pedido é gravado igual). Com troca, a linha de fora vai numa sessão
  própria, com commit curto, como a do DaVinci — nunca na transação longa do ingest (que só faz o
  commit no fim, depois do custo e dos jobs de estoque: a gravação do DaVinci não a enxergaria e
  a mesma troca sairia duas vezes). O alerta também vai numa sessão própria.
- UMA POR VEZ: as duas gravações do mesmo pedido passam uma depois da outra
  (`pg_advisory_xact_lock` por pedido, solta no commit curto); cada uma relê a última linha já
  dentro da trava.
- LEITURA ATRASADA: o GET da releitura que SAIU antes de uma troca do DaVinci ser gravada pode
  trazer a situação de antes dela (83955 → 9 → 6: o aviso do 9 ainda lê 9 e a releitura chega
  depois da gravação do 6; PUT de Observações + PATCH: o aviso do PUT lê a de antes do PATCH).
  Quem relê diz quando o GET saiu (`lido_em`, o ingest do aviso); se a situação lida é o `de` de
  uma das últimas linhas do DaVinci gravadas DEPOIS disso, é leitura velha, não troca: não grava.
  A troca de fora feita depois (o GET dela sai depois da linha do DaVinci) grava como sempre.
- DISJUNTOR: depois de uma falha, o histórico fica pulado por 60 s no processo (o log leva
  `pausa_s`; na volta, `pedido_situacao_historico_retomado` diz quantas trocas ficaram sem linha).
"""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import insert, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.pedido_situacao import (
    ACOES_MOTIVO,
    ACOES_NAO_EXECUTADAS,
    ORIGEM_DAVINCI,
    ORIGEM_FORA,
    USUARIO_DAVINCI,
    USUARIO_FORA,
    PedidoSituacaoHistorico,
)
from app.services import pedido_transicoes

logger = structlog.get_logger()

# Os nomes dos robôs que mudam a situação (M-173 item 3: "o de cada um, a equipe define").
ROBO_MARGEM = "Robô da Margem"  # segurar/liberar pela margem, Aprovar/Reprovar sem pessoa
ROBO_TROCA = "Robô da Troca"  # troca de produto do Atendimento (nível 0 automático e o retomar)
ROBO_LOGISTICA = "Robô da Logística"  # regras da aba Status da Logística
ROBO_NF = "Robô da NF"  # etiqueta capturada (→ Em digitação) e sem estoque (→ 83955)
ROBO_CHAMADOS = "Robô dos Chamados"
ROBO_DEVOLUCOES = "Robô das Devoluções"
ROBO_ENVIO = "Robô do Envio"  # envio confirmado na plataforma (→ Em andamento)

_TIMEOUT_S = 2.0
_PAUSA_S = 60.0
# A releitura que chega ANTES da gravação da troca do DaVinci (o aviso do Bling foi mais rápido)
# grava a linha "de fora"; a gravação do DaVinci que chega logo depois, com o mesmo destino,
# assume essa linha (quem fez) em vez de gravar outra.
_JANELA_ECO = timedelta(minutes=10)
# Uma gravação por vez por pedido (a do DaVinci e a da releitura): trava de transação, solta no
# commit da sessão curta. O mesmo molde das travas do worker (hashtext de uma chave em texto).
_TRAVA = text("SELECT pg_advisory_xact_lock(hashtext(:k))")
_NUMERO = re.compile(r"^[0-9]{1,20}$")
_TAM_NOME = 120
_TAM_OBS = 2000


@dataclass(frozen=True)
class Autor:
    robo: str | None = None
    usuario_id: UUID | None = None
    usuario_nome: str | None = None
    observacao: str | None = None


_autor: ContextVar[Autor | None] = ContextVar("pedido_situacao_autor", default=None)

# Disjuntor do processo (até quando, em `_relogio()`, o histórico é pulado).
_pausado_ate = 0.0
_pulados = 0
# Alertas "fora do quadro" já dados neste processo (o dedupe do banco é a regra; isto só poupa a
# ida ao banco a cada troca repetida do mesmo par no mesmo dia).
_alertados: set[str] = set()


def _relogio() -> float:
    return time.monotonic()


def reiniciar_disjuntor() -> None:
    global _pausado_ate, _pulados
    _pausado_ate = 0.0
    _pulados = 0


def limpar_memoria() -> None:
    """Os testes chamam entre um caso e outro (disjuntor fechado e alertas esquecidos)."""
    reiniciar_disjuntor()
    _alertados.clear()


def _abrir_disjuntor(exc: BaseException, onde: str, **campos: Any) -> None:
    global _pausado_ate
    _pausado_ate = _relogio() + _PAUSA_S
    logger.warning(
        "pedido_situacao_historico_falhou",
        onde=onde,
        erro=type(exc).__name__,
        detalhe=str(exc)[:200],
        pausa_s=_PAUSA_S,
        **campos,
    )


def _pulado() -> bool:
    global _pulados
    if _relogio() < _pausado_ate:
        _pulados += 1
        return True
    if _pulados:
        logger.info("pedido_situacao_historico_retomado", pulados=_pulados)
        _pulados = 0
    return False


@contextmanager
def quem_fez(
    robo: str | None = None,
    *,
    usuario_id: UUID | None = None,
    usuario_nome: str | None = None,
    observacao: str | None = None,
) -> Iterator[Autor]:
    """Diz quem faz as trocas de situação pedidas dentro do bloco.

        with quem_fez(ROBO_NF):
            await client.update_order_situacao(bling_id, 21)

    `usuario_id` (com ou sem `usuario_nome`) = a pessoa, quando quem chama sabe quem é e o
    contexto do clique não sabe (ex.: o `actor_id` dos Chamados). Marcas aninhadas: vale o campo
    da MAIS INTERNA que veio preenchido. A marca é inerte: não muda a troca."""
    atual = _autor.get() or Autor()
    novo = Autor(
        robo=(robo or "").strip() or atual.robo,
        usuario_id=usuario_id if usuario_id is not None else atual.usuario_id,
        usuario_nome=(usuario_nome or "").strip() or atual.usuario_nome,
        observacao=observacao if observacao is not None else atual.observacao,
    )
    token = _autor.set(novo)
    try:
        yield novo
    finally:
        _autor.reset(token)


def _int(v: Any) -> int | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        s = str(v).strip()
        return int(s) if s.lstrip("-").isdigit() else None
    except (TypeError, ValueError):
        return None


def _numero(v: Any) -> str | None:
    s = str(v).strip() if v is not None else ""
    return s if _NUMERO.match(s) else None


async def _nome_do_usuario(session: AsyncSession, user_id: UUID) -> str | None:
    """None = essa pessoa não está (mais) no cadastro."""
    from app.models import User
    from app.services.quem_fez import nome_do_usuario

    row = (await session.execute(select(User.name).where(User.id == user_id))).first()
    return None if row is None else nome_do_usuario(row)


async def _quem(
    session: AsyncSession,
    *,
    robo: str | None,
    observacao: str | None,
) -> tuple[UUID | None, str, str | None]:
    """(usuario_id, usuario_nome, observacao) desta troca do DaVinci."""
    from app.historico.contexto import ator_atual

    marca = _autor.get() or Autor()
    obs = observacao if observacao is not None else marca.observacao
    obs = (obs or "").strip()[:_TAM_OBS] or None

    uid, nome = marca.usuario_id, marca.usuario_nome
    if uid is None:
        # O clique: pedido de ESCRITA de pessoa, ENQUANTO ele marca o banco (`grava`, o mesmo
        # critério do Sistema › Histórico). O robô disfarçado de pedido (o recarregar automático
        # da Margem) não é da pessoa; o que roda DEPOIS da resposta também não (o "Rodar agora"
        # da Ouvidoria roda a varredura do Robô da Margem num BackgroundTask: `grava` já é False,
        # `escrita` continua True).
        ator = ator_atual()
        if ator is not None and ator.user_id is not None and ator.grava:
            uid, nome = ator.user_id, ator.nome or nome
    if uid is not None:
        # A pessoa tem de existir (FK): o id de quem já saiu do cadastro fica só com o nome.
        do_cadastro = await _nome_do_usuario(session, uid)
        if do_cadastro is None:
            uid = None
        nome = nome or do_cadastro
    if nome:
        return uid, nome[:_TAM_NOME], obs
    robo_nome = (robo or "").strip() or marca.robo or USUARIO_DAVINCI
    return None, robo_nome[:_TAM_NOME], obs


@dataclass(frozen=True)
class _Ultima:
    id: int
    para_id: int
    origem: str
    quando: datetime


async def _ultima(session: AsyncSession, bling_id: int) -> _Ultima | None:
    h = PedidoSituacaoHistorico
    row = (
        await session.execute(
            select(h.id, h.para_id, h.origem, h.quando)
            .where(h.bling_id == int(bling_id))
            .order_by(h.quando.desc(), h.id.desc())
            .limit(1)
        )
    ).first()
    return _Ultima(int(row[0]), int(row[1]), row[2], row[3]) if row else None


async def _sessao_curta(session: AsyncSession, bling_id: int) -> None:
    """Prazos curtos e a trava do pedido (até o commit desta sessão)."""
    await session.execute(text("SET LOCAL statement_timeout = '2s'"))
    await session.execute(text("SET LOCAL lock_timeout = '1s'"))
    await session.execute(_TRAVA, {"k": f"pedido_situacao:{int(bling_id)}"})


async def _leitura_atrasada(
    session: AsyncSession, bling_id: int, nova: int, lido_em: datetime | None
) -> bool:
    """A situação relida é o `de` de uma das últimas linhas do DaVinci (as seguidas) gravadas
    depois que o GET da releitura saiu (`lido_em`): leitura velha, não troca. Sem `lido_em`
    (quem relê não sabe quando leu), nunca."""
    if lido_em is None:
        return False
    h = PedidoSituacaoHistorico
    rows = (
        await session.execute(
            select(h.de_id, h.origem)
            .where(h.bling_id == int(bling_id), h.quando > lido_em)
            .order_by(h.quando.desc(), h.id.desc())
            .limit(20)
        )
    ).all()
    for de_id, origem in rows:
        if origem != ORIGEM_DAVINCI:
            return False
        if de_id is not None and int(de_id) == int(nova):
            return True
    return False


async def _conferir(session: AsyncSession, de: int | None, para: int) -> tuple[bool, dict | None]:
    """(fora_da_tabela, acoes_previstas) pela linha de → para do quadro.

    Linha Ativa: dentro da tabela, com a cópia das caixinhas (`linha_ativa` true). Linha Inativa
    (M-543): fora da tabela e com alerta, como sempre, mas COM a cópia das caixinhas
    (`linha_ativa` false) — a regra do Reservado (M-544 e) usa as de reserva lidas no momento da
    troca, também em linha Inativa. Sem linha nenhuma: fora da tabela, sem cópia (None)."""
    if de is None:
        return False, None
    t = await pedido_transicoes.linha_de(session, de, para)
    if t is None:
        return True, None
    return not bool(t.ativa), {
        "transicao_id": str(t.id),
        "estornar_contas": bool(t.estornar_contas),
        "lancar_contas": bool(t.lancar_contas),
        "estornar_estoque": bool(t.estornar_estoque),
        "lancar_estoque": bool(t.lancar_estoque),
        "retornar_reserva": bool(t.retornar_reserva),
        "lancar_reserva": bool(t.lancar_reserva),
        "linha_ativa": bool(t.ativa),
        "estado": ACOES_NAO_EXECUTADAS,
        "motivo": ACOES_MOTIVO,
    }


def _dia_de_brasilia() -> str:
    return datetime.now(pedido_transicoes.BRASILIA).date().isoformat()


async def _alertar(de: int, para: int, numero: str | None) -> None:
    """Alerta aos administradores: troca fora do quadro (um por par de/para por dia). Sessão
    própria, trava curta; nunca levanta."""
    from app import db as _db
    from app.models.enums import AlertType
    from app.services.alerts import emit_alert

    chave = f"pedido_transicao_fora:{de}:{para}:{_dia_de_brasilia()}"
    if chave in _alertados:
        return
    try:
        async with asyncio.timeout(_TIMEOUT_S):
            async with _db.session_scope() as s:
                await s.execute(text("SET LOCAL statement_timeout = '2s'"))
                await s.execute(text("SET LOCAL lock_timeout = '1s'"))
                nomes = await pedido_transicoes.nomes_das_situacoes(s)
                nome_de = pedido_transicoes.nome_situacao(nomes, de)
                nome_para = pedido_transicoes.nome_situacao(nomes, para)
                await emit_alert(
                    s,
                    type=AlertType.GENERIC,
                    escopo="adm",
                    title=f"Troca de situação fora do quadro: {nome_de} → {nome_para}",
                    message=(
                        f"O pedido {numero or '—'} passou de {nome_de} para {nome_para}, e essa "
                        "transição não está ativa em Cadastros › Pedidos transições. Nada foi "
                        "bloqueado."
                    ),
                    dedupe_key=chave,
                    payload={
                        "origem": "pedido_transicoes",
                        "de": de,
                        "para": para,
                        "numero": numero,
                    },
                )
        _alertados.add(chave)
    except Exception as exc:  # noqa: BLE001 — o alerta nunca derruba a troca
        _alertados.add(chave)  # não insiste neste par hoje, neste processo
        logger.warning(
            "pedido_situacao_alerta_falhou",
            de=de,
            para=para,
            numero=numero,
            erro=type(exc).__name__,
            detalhe=str(exc)[:200],
        )


async def _gravar_davinci(
    bling_id: int, para: int, *, robo: str | None, observacao: str | None
) -> tuple[int | None, bool, str | None]:
    """Grava (ou assume) a linha do DaVinci. Devolve (de, fora_da_tabela, numero)."""
    from app import db as _db
    from app.models import BlingOrder

    async with _db.session_scope() as s:
        await _sessao_curta(s, bling_id)
        espelho = (
            await s.execute(
                select(BlingOrder.numero, BlingOrder.situacao)
                .where(BlingOrder.bling_id == int(bling_id))
                .limit(1)
            )
        ).first()
        numero = _numero(espelho[0]) if espelho else None
        uid, nome, obs = await _quem(s, robo=robo, observacao=observacao)
        ultima = await _ultima(s, bling_id)
        agora = datetime.now(UTC)
        if (
            ultima is not None
            and ultima.origem == ORIGEM_FORA
            and ultima.para_id == int(para)
            and ultima.quando >= agora - _JANELA_ECO
        ):
            # A releitura chegou antes (aviso do Bling mais rápido que esta gravação): a linha
            # "de fora" é esta mesma troca — fica com quem fez, sem duplicar.
            await s.execute(
                update(PedidoSituacaoHistorico)
                .where(PedidoSituacaoHistorico.id == ultima.id)
                .values(
                    origem=ORIGEM_DAVINCI,
                    usuario_id=uid,
                    usuario_nome=nome,
                    observacao=obs,
                )
            )
            return None, False, numero
        de = ultima.para_id if ultima is not None else _int(espelho[1] if espelho else None)
        fora, acoes = await _conferir(s, de, int(para))
        await s.execute(
            insert(PedidoSituacaoHistorico).values(
                bling_id=int(bling_id),
                numero=numero,
                de_id=de,
                para_id=int(para),
                quando=agora,
                usuario_id=uid,
                usuario_nome=nome,
                observacao=obs,
                fora_da_tabela=fora,
                acoes_previstas=acoes,
                origem=ORIGEM_DAVINCI,
            )
        )
    return de, fora, numero


async def registrar_troca_davinci(
    bling_id: int,
    para_id: int,
    *,
    robo: str | None = None,
    observacao: str | None = None,
) -> bool:
    """A troca que o DaVinci pediu e o Bling ACEITOU. NUNCA levanta; True = gravou."""
    try:
        if _pulado():
            return False
        async with asyncio.timeout(_TIMEOUT_S):
            de, fora, numero = await _gravar_davinci(
                int(bling_id), int(para_id), robo=robo, observacao=observacao
            )
    except Exception as exc:  # noqa: BLE001 — o histórico nunca derruba a troca
        _abrir_disjuntor(exc, "davinci", bling_id=bling_id, para=para_id)
        return False
    if fora and de is not None:
        await _alertar(de, int(para_id), numero)
    return True


async def registrar_troca_fora(
    session: AsyncSession,
    *,
    bling_id: int,
    numero: Any,
    situacao_antiga: Any,
    situacao_nova: Any,
    lido_em: datetime | None = None,
) -> bool:
    """A releitura do pedido (`upsert_order`) viu uma situação que o DaVinci não pediu.

    `situacao_antiga` = a do espelho ANTES desta releitura (None = pedido novo: não grava).
    `lido_em` = quando o GET desta releitura saiu (ver LEITURA ATRASADA; None = não se sabe).
    Sem troca (o caso de sempre), só lê, num SAVEPOINT da sessão de quem relê. Com troca, a linha
    vai numa sessão própria, com commit curto e a trava do pedido (`_gravar_fora`): a gravação do
    DaVinci a enxerga na hora, mesmo antes do commit de quem relê. NUNCA levanta; True = gravou
    uma linha."""
    if situacao_antiga is None:
        return False
    nova = _int(situacao_nova)
    if nova is None:
        return False
    try:
        if _pulado():
            return False
        async with session.begin_nested():
            ultima = await _ultima(session, int(bling_id))
        ref = ultima.para_id if ultima is not None else _int(situacao_antiga)
        if ref == nova:
            return False
        async with asyncio.timeout(_TIMEOUT_S):
            gravada = await _gravar_fora(
                int(bling_id), numero, _int(situacao_antiga), nova, lido_em
            )
    except Exception as exc:  # noqa: BLE001 — o histórico nunca derruba a releitura
        _abrir_disjuntor(exc, "fora", bling_id=bling_id, para=situacao_nova)
        return False
    if gravada is None:
        return False
    de, fora, num = gravada
    if fora and de is not None:
        await _alertar(de, nova, num)
    return True


async def _gravar_fora(
    bling_id: int, numero: Any, situacao_antiga: int | None, nova: int, lido_em: datetime | None
) -> tuple[int | None, bool, str | None] | None:
    """Grava a linha "Fora do DaVinci" (sessão curta, dentro da trava do pedido). Devolve
    (de, fora_da_tabela, numero), ou None quando, relida a última linha dentro da trava, não há
    troca (a gravação do DaVinci chegou antes) ou a leitura é atrasada."""
    from app import db as _db

    async with _db.session_scope() as s:
        await _sessao_curta(s, bling_id)
        ultima = await _ultima(s, bling_id)
        ref = ultima.para_id if ultima is not None else situacao_antiga
        if ref == nova or await _leitura_atrasada(s, bling_id, nova, lido_em):
            return None
        # `quando` ANTES de ler o quadro (como no `_gravar_davinci`): troca com `quando` igual ou
        # depois de um marco (ex.: o `gravado_em` da carga da M-543, carimbado depois do commit)
        # leu o quadro já gravado — a M-540 confia nisso para usar a cópia das caixinhas.
        quando = datetime.now(UTC)
        fora, acoes = await _conferir(s, ref, nova)
        num = _numero(numero)
        await s.execute(
            insert(PedidoSituacaoHistorico).values(
                bling_id=int(bling_id),
                numero=num,
                de_id=ref,
                para_id=nova,
                quando=quando,
                usuario_id=None,
                usuario_nome=USUARIO_FORA,
                observacao=None,
                fora_da_tabela=fora,
                acoes_previstas=acoes,
                origem=ORIGEM_FORA,
            )
        )
    return ref, fora, num


# --- a troca feita só no DaVinci (M-1011) ----------------------------------------------------


async def situacao_de_antes(
    session: AsyncSession, bling_id: int, situacao_do_espelho: Any
) -> int | None:
    """O `de` de uma troca: o último `para` do histórico do pedido; sem histórico, a do espelho
    (a mesma regra de `_gravar_davinci`). Lida na sessão de quem chama."""
    ultima = await _ultima(session, int(bling_id))
    return ultima.para_id if ultima is not None else _int(situacao_do_espelho)


async def quem_da_troca(
    session: AsyncSession, *, robo: str | None = None, observacao: str | None = None
) -> tuple[UUID | None, str, str | None]:
    """(usuario_id, usuario_nome, observacao) de uma troca do DaVinci: o mesmo `_quem` de sempre
    (a marca `quem_fez`, a pessoa do clique, o robô e, sem nada, "DaVinci")."""
    return await _quem(session, robo=robo, observacao=observacao)


async def registrar_troca_local(
    session: AsyncSession,
    *,
    bling_id: int,
    numero: Any,
    de: int | None,
    para: int,
    usuario_id: UUID | None,
    usuario_nome: str,
    observacao: str | None,
) -> bool:
    """M-1011: a linha "DaVinci" da troca feita SÓ no DaVinci (`situacao_local.mudar`), na sessão
    de quem chama. Sem sessão própria, sem commit, sem o disjuntor e sem engolir erro: se a linha
    falhar, a troca inteira volta (é a REGRA DE OURO ao contrário — aqui a linha é parte da troca,
    não um registro de uma troca que já aconteceu no Bling). Quem chama já tem a trava do pedido e
    leu o `de` (`situacao_de_antes`) antes de mexer no espelho. O quadro é conferido como sempre
    (`_conferir`); o alerta "fora do quadro" aos administradores é de quem chama, depois do commit
    (`_alertar` abre sessão própria e não pode avisar de uma troca que ainda pode voltar).
    Devolve `fora_da_tabela`."""
    fora, acoes = await _conferir(session, de, int(para))
    await session.execute(
        insert(PedidoSituacaoHistorico).values(
            bling_id=int(bling_id),
            numero=_numero(numero),
            de_id=de,
            para_id=int(para),
            quando=datetime.now(UTC),
            usuario_id=usuario_id,
            usuario_nome=usuario_nome,
            observacao=observacao,
            fora_da_tabela=fora,
            acoes_previstas=acoes,
            origem=ORIGEM_DAVINCI,
        )
    )
    return fora


# --- a leitura (rota do Pedidos 2) ------------------------------------------------------------


async def bling_id_do_numero(session: AsyncSession, numero: str) -> int | None:
    """O pedido mais recente com esse número no espelho (o número se repete entre anos)."""
    from app.models import BlingOrder

    return (
        await session.execute(
            select(BlingOrder.bling_id)
            .where(BlingOrder.numero == numero, BlingOrder.bling_id.is_not(None))
            .order_by(BlingOrder.data.desc().nullslast())
            .limit(1)
        )
    ).scalar_one_or_none()


async def listar_por_numero(session: AsyncSession, numero: str) -> list[dict[str, Any]]:
    """As trocas do pedido, da mais nova para a mais antiga (`quando DESC, id DESC`)."""
    h = PedidoSituacaoHistorico
    bling_id = await bling_id_do_numero(session, numero)
    q = select(h)
    q = (
        q.where(h.bling_id == int(bling_id))
        if bling_id is not None
        else q.where(h.numero == numero)
    )
    linhas = list((await session.execute(q.order_by(h.quando.desc(), h.id.desc()))).scalars())
    if not linhas:
        return []
    nomes = await pedido_transicoes.nomes_das_situacoes(session)
    out = []
    for r in linhas:
        local = r.quando.astimezone(pedido_transicoes.BRASILIA)
        out.append(
            {
                "id": int(r.id),
                "quando": local.isoformat(timespec="seconds"),
                "data": local.strftime("%d/%m/%Y"),
                "hora": local.strftime("%H:%M"),
                "de": (
                    None
                    if r.de_id is None
                    else {
                        "id": int(r.de_id),
                        "nome": pedido_transicoes.nome_situacao(nomes, r.de_id),
                    }
                ),
                "para": {
                    "id": int(r.para_id),
                    "nome": pedido_transicoes.nome_situacao(nomes, r.para_id),
                },
                "usuario": r.usuario_nome,
                "observacao": r.observacao,
                "fora_da_tabela": bool(r.fora_da_tabela),
            }
        )
    return out
