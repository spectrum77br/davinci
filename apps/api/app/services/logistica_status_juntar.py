"""Regras da aba Status: juntar sozinho ao gravar e barrar a que contradiz
outra (M-793, Harry 11/12/2026).

Até aqui o POST/PATCH gravava qualquer regra, até uma cópia, e as repetidas só
sumiam pelo botão "Juntar repetidas" (que saiu). Agora, ao gravar:

1. Bloqueio — mesma chave (plataforma + status da plataforma + condição na
   Localização, normalizadas como em `logistica_match.regras_repetidas`),
   alguma Situação em comum e ações diferentes (`_acoes_da_regra`: nova
   situação, monitorar, chamado, reembolso, as 3 mensagens, quem recebe em
   Cadastros › Envios Threema e as imagens) = não grava (409). No PATCH só
   barra quando a edição mexe na chave, na Situação ou nas ações e a regra
   fica contradizendo outra: editar sem mudar nada disso uma regra de um par
   que já estava em contradição passa.
2. Junção — mesma chave e mesmas ações de outra(s) com Situação = vira uma só,
   pela MESMA regra do botão de antes (`regras_repetidas`: fica a mais antiga,
   com as Situações de todas; grupo em "conflito" não se junta, porque
   juntar poderia trocar qual regra vale) e com o mesmo log
   (`logistica_status_juntada`, com as linhas apagadas por inteiro). A junção
   também roda depois de pôr ou tirar imagem e quando muda quem recebe a
   regra em Envios Threema — esses dados contam nas ações.

Regra sem Situação (vale de qualquer uma) nunca entra em nenhum dos dois, como
antes. Threema enviado, chamado e troca de status ficam na linha da Logística,
sem o id da regra. A exceção é a Mensagem Bling: o pedido guarda o id da regra
que escreveu (`Logistica.mensagem_bling_regra_id`) — na junção, quem apontava
para uma regra que sai passa a apontar para a que fica (a mensagem é a mesma,
as ações são iguais). Sem isso o motor escreveria outra linha no Bling e o
pedido voltaria ao painel (revisão da M-793).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from uuid import UUID

import structlog
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import Logistica, LogisticaStatus, LogisticaStatusAnexo
from app.schemas.logistica import LogisticaStatusOut
from app.services import logistica_match, threema_envios
from app.services.threema_catalogo import K

logger = structlog.get_logger()

EVENTO_JUNTADA = "logistica_status_juntada"
CODIGO_CONTRADIZ = "logistica_status_contradiz"

# Os campos de `LogisticaStatusOut` que vêm da linha (o log da junção guarda a
# linha apagada por inteiro, no mesmo formato de antes).
_FORA_DO_LOG = {"anexos", "avisos", "removidas"}


@dataclass
class Retrato:
    """As regras como estão na transação (já com a edição em andamento), com o
    hash das imagens de cada uma e quem recebe a Mensagem Threema no Cadastro
    (`threema_envios.escopo_das_regras`; None = o envio ainda segue o 👤)."""

    rows: list[LogisticaStatus]
    anexos: dict[UUID, list[str]]
    escopos: dict[UUID, tuple[str, ...]] | None

    def escopo(self, r: LogisticaStatus) -> tuple[str, ...] | None:
        return self.escopos.get(r.id, ()) if self.escopos is not None else None

    def acoes(self, r: LogisticaStatus) -> tuple:
        return logistica_match._acoes_da_regra(r, self.anexos.get(r.id, ()), self.escopo(r))


async def retrato(session: AsyncSession) -> Retrato:
    """Lê todas as regras (o autoflush põe a edição pendente na conta). O hash
    das imagens sai do banco (`sha256` do Postgres = `hashlib.sha256`), sem
    trazer os arquivos: os anexos vêm sem o `blob` (só para o apagar em cascata
    da regra que sai)."""
    rows = (
        await session.execute(
            select(LogisticaStatus).options(
                selectinload(LogisticaStatus.anexos).defer(LogisticaStatusAnexo.blob)
            )
        )
    ).scalars().all()
    anexos: dict[UUID, list[str]] = {}
    for status_id, h in await session.execute(
        select(
            LogisticaStatusAnexo.status_id,
            func.encode(func.sha256(LogisticaStatusAnexo.blob), "hex"),
        )
    ):
        anexos.setdefault(status_id, []).append(h)
    escopos = await threema_envios.escopo_das_regras(session, K.LOGISTICA_MENSAGEM_REGRA)
    return Retrato(list(rows), anexos, escopos)


def chave(r: LogisticaStatus) -> tuple[str, str, tuple[str, ...]] | None:
    """Plataforma + status da plataforma + condição na Localização, como
    `regras_repetidas` agrupa. None = regra sem status da plataforma (não casa
    com pedido nenhum: fica fora)."""
    if not logistica_match._norm(r.status_plataforma):
        return None
    condicao = tuple(
        sorted(
            {
                logistica_match._norm_texto(p)
                for p in logistica_match.palavras_localizacao(r.localizacao_contem)
            }
        )
    )
    return (
        logistica_match._norm(r.plataforma),
        logistica_match._norm(r.status_plataforma),
        condicao,
    )


@dataclass(frozen=True)
class Foto:
    """O que conta para o bloqueio, de uma regra num momento."""

    chave: tuple | None
    estados: frozenset[str]
    acoes: tuple


def foto(r: LogisticaStatus, ret: Retrato) -> Foto:
    return Foto(chave(r), frozenset(logistica_match._estados(r)), ret.acoes(r))


@dataclass
class Contradicao:
    outra: LogisticaStatus
    situacoes: list[str]  # como gravadas na outra regra


def contradicoes(r: LogisticaStatus, ret: Retrato) -> list[Contradicao]:
    """As outras regras da mesma chave com alguma Situação em comum e ações
    diferentes (a mais antiga primeiro)."""
    k = chave(r)
    estados = logistica_match._estados(r)
    if k is None or not estados:
        return []
    acoes = ret.acoes(r)
    out: list[Contradicao] = []
    for o in ret.rows:
        if o.id == r.id or chave(o) != k:
            continue
        comuns = estados & logistica_match._estados(o)
        if not comuns or ret.acoes(o) == acoes:
            continue
        out.append(
            Contradicao(
                outra=o,
                situacoes=[
                    s
                    for s in logistica_match.status_atuais(o.status_atual)
                    if logistica_match._norm_situacao(s) in comuns
                ],
            )
        )
    out.sort(key=lambda c: (_quando(c.outra), str(c.outra.id)))
    return out


def _quando(r: LogisticaStatus) -> float:
    return r.created_at.timestamp() if r.created_at else float("inf")


def _plataforma_txt(r: LogisticaStatus) -> str:
    return (r.plataforma or "").strip() or "qualquer plataforma"


def mensagem_contradicao(c: Contradicao) -> str:
    o = c.outra
    situacao = ", ".join(c.situacoes) or "(a mesma)"
    return (
        f"Já existe regra para {_plataforma_txt(o)} · {(o.status_plataforma or '').strip()} · "
        f"Situação {situacao} que faz outra coisa. Ajuste a existente."
    )


class RegraContradizError(Exception):
    """A regra gravada contradiz outra: o router devolve 409 com `detail()`."""

    def __init__(self, c: Contradicao) -> None:
        super().__init__(mensagem_contradicao(c))
        self.contradicao = c

    def detail(self) -> dict:
        return {
            "code": CODIGO_CONTRADIZ,
            "message": mensagem_contradicao(self.contradicao),
            "id": str(self.contradicao.outra.id),
            "situacoes": self.contradicao.situacoes,
        }


def conferir(r: LogisticaStatus, ret: Retrato, antes: Foto | None = None) -> None:
    """Levanta `RegraContradizError` quando a regra gravada contradiz outra.

    `antes` = a regra antes da edição (PATCH): se a edição não mudou chave,
    Situação nem ações, não barra (o par já estava assim). POST = sem `antes`."""
    lista = contradicoes(r, ret)
    if not lista:
        return
    if antes is not None and antes == foto(r, ret):
        return
    raise RegraContradizError(lista[0])


def contar_pares_em_contradicao(
    ret: Retrato,
) -> list[tuple[LogisticaStatus, LogisticaStatus, list[str]]]:
    """Todos os pares (a mais antiga primeiro) de regras da mesma chave com
    Situação em comum e ações diferentes. Só leitura (resumo e limpeza)."""
    pares = []
    vistos: set[frozenset[UUID]] = set()
    for r in sorted(ret.rows, key=lambda x: (_quando(x), str(x.id))):
        for c in contradicoes(r, ret):
            par = frozenset({r.id, c.outra.id})
            if par in vistos:
                continue
            vistos.add(par)
            pares.append((r, c.outra, c.situacoes))
    return pares


# ---- Junção ----


@dataclass
class Juntada:
    """O que a junção fez: a regra que ficou, os ids que saíram e o aviso."""

    manter: LogisticaStatus
    removidas: list[UUID] = field(default_factory=list)
    avisos: list[str] = field(default_factory=list)


def _escopo_log(ret: Retrato, r: LogisticaStatus) -> object:
    """Quem recebe a Mensagem Threema da regra, para o log (refazer à mão): a
    lista própria no Cadastro (`tipo:id`), "padrao" ou, antes da semente, "👤"
    (o `threema_recipients` já vai na linha)."""
    if ret.escopos is None:
        return "👤"
    return list(ret.escopos.get(r.id, ())) or "padrao"


def linha_do_log(r: LogisticaStatus) -> dict:
    """A linha inteira, no formato de `LogisticaStatusOut` (sem imagens e
    avisos), como o botão de antes gravava no log."""
    campos = {
        nome: getattr(r, nome)
        for nome in LogisticaStatusOut.model_fields
        if nome not in _FORA_DO_LOG
    }
    return LogisticaStatusOut(**campos).model_dump(mode="json", exclude=_FORA_DO_LOG)


def aviso_juntada(manter: LogisticaStatus, antes: str | None) -> str:
    """ "Situação X acrescentada na regra existente (Plataforma · Status)"."""
    ja = {logistica_match._norm_situacao(s) for s in logistica_match.status_atuais(antes)}
    novas = [
        s
        for s in logistica_match.status_atuais(manter.status_atual)
        if logistica_match._norm_situacao(s) not in ja
    ]
    onde = f"({_plataforma_txt(manter)} · {(manter.status_plataforma or '').strip()})"
    if not novas:
        return f"Já havia regra igual {onde}: ficou só a existente."
    if len(novas) == 1:
        return f"Situação {novas[0]} acrescentada na regra existente {onde}"
    return f"Situações {', '.join(novas)} acrescentadas na regra existente {onde}"


async def aplicar_grupo(
    session: AsyncSession,
    g: logistica_match.GrupoRepetido,
    ret: Retrato,
    *,
    usuario: str,
    origem: str,
) -> list[UUID]:
    """Junta um grupo (sem commit): a mais antiga fica com as Situações de
    todas, as outras saem. Log `logistica_status_juntada` com as apagadas por
    inteiro — dá pra refazer à mão. A Mensagem Bling já escrita por uma que sai
    passa a contar como da que fica (não escreve de novo no Bling)."""
    saem = [r.id for r in g.apagar]
    reapontados = (
        await session.execute(
            update(Logistica)
            .where(Logistica.mensagem_bling_regra_id.in_(saem))
            .values(mensagem_bling_regra_id=g.manter.id)
            .execution_options(synchronize_session="fetch")
        )
    ).rowcount
    logger.info(
        EVENTO_JUNTADA,
        usuario=usuario,
        origem=origem,
        manter=str(g.manter.id),
        status_atual_antes=g.manter.status_atual,
        status_atual_depois=g.status_atual,
        # O mesmo em todas: só junta regras com o mesmo escopo no Cadastro.
        escopo_threema=_escopo_log(ret, g.manter),
        apagadas=[{**linha_do_log(r), "escopo_threema": _escopo_log(ret, r)} for r in g.apagar],
        # Pedidos cuja Mensagem Bling era de uma regra que saiu: agora da que ficou.
        pedidos_mensagem_bling_reapontados=reapontados,
    )
    g.manter.status_atual = g.status_atual
    for r in g.apagar:
        await session.delete(r)
    await session.flush()
    return saem


async def juntar_iguais(
    session: AsyncSession,
    regra_id: UUID,
    *,
    usuario: str,
    origem: str,
    ret: Retrato | None = None,
) -> Juntada | None:
    """Depois de gravar `regra_id`: se ela ficou igual (mesma chave e mesmas
    ações) a outra(s) com Situação, junta o grupo (sem commit; quem chama faz).
    None = nada a juntar (a regra não está num grupo, ou o grupo é conflito).
    `ret` = o retrato já lido na conferência (nada mudou desde então)."""
    if ret is None:
        ret = await retrato(session)
    grupos, _conflitos = logistica_match.regras_repetidas(
        ret.rows, anexos=ret.anexos, escopos=ret.escopos
    )
    for g in grupos:
        if regra_id in {g.manter.id, *(r.id for r in g.apagar)}:
            antes = g.manter.status_atual
            removidas = await aplicar_grupo(session, g, ret, usuario=usuario, origem=origem)
            return Juntada(
                manter=g.manter, removidas=removidas, avisos=[aviso_juntada(g.manter, antes)]
            )
    return None


async def juntar_todas(
    session: AsyncSession, *, usuario: str, origem: str
) -> list[tuple[logistica_match.GrupoRepetido, str | None]]:
    """A limpeza de uma vez (M-793, passo 4): junta TODOS os grupos que o
    botão de antes juntaria, sem commit. Devolve (grupo, Situação antes)."""
    ret = await retrato(session)
    grupos, _ = logistica_match.regras_repetidas(ret.rows, anexos=ret.anexos, escopos=ret.escopos)
    feitos = []
    for g in grupos:
        antes = g.manter.status_atual
        await aplicar_grupo(session, g, ret, usuario=usuario, origem=origem)
        feitos.append((g, antes))
    return feitos


def avisos_sem_repetir(*listas: Sequence[str]) -> list[str]:
    out: list[str] = []
    for lista in listas:
        for a in lista:
            if a not in out:
                out.append(a)
    return out
