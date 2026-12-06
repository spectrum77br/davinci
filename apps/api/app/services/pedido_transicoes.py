"""Cadastros › Pedidos transições (M-172): o quadro de transições de situação dos pedidos.

Em paralelo ao Bling (M-172 item 9): o quadro NÃO recusa troca nenhuma nem mexe em estoque ou
contas — as ações (Estornar contas, Lançar contas, Estornar estoque, Lançar estoque) só valem
quando cada conta sair do Bling. Retornar reserva e Lançar reserva (M-543, migration 0585) são
lidas pela regra do Reservado (M-544). Hoje ele serve a duas coisas:

- a tela de Cadastros (o router `routers/pedido_transicoes`: listar, situações A–Z, criar, editar,
  excluir — com as recusas do pedido, item 6);
- a conferência do histórico de situação (M-173 item 5, `services/pedido_situacao_historico`):
  cada troca procura a linha origem → destino; sem ela ATIVA, a troca fica "fora da tabela" (a
  linha Inativa tem as caixinhas copiadas assim mesmo, M-543).

Ordem das listas: A–Z em português, sem olhar acento nem maiúscula (pelo nome da origem e depois
do destino; as situações pelo nome).
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import SituacaoBling
from app.models.pedido_situacao import PedidoSituacaoHistorico, PedidoTransicao

BRASILIA = ZoneInfo("America/Sao_Paulo")

# Frases da tela (M-172 item 6) — as vermelhas vêm daqui (`detail.message`); a cinza
# ("Escolha a situação de origem e a de destino.") a tela mostra antes de enviar, e o servidor
# devolve a mesma quando o campo chega vazio.
MSG_CAMPOS_VAZIOS = "Escolha a situação de origem e a de destino."
MSG_MESMA_SITUACAO = "Escolha situações diferentes."
MSG_SITUACAO_INVALIDA = "Escolha uma situação da lista."
MSG_REPETIDA = "Essa transição já existe."
MSG_NAO_ENCONTRADA = "Transição não encontrada."
# O id de situacao_bling é bigint: fora disso a situação não existe (e o banco nem aceita o valor
# na consulta — sem esta conferência, o corpo com um id enorme virava erro 500).
_BIGINT = range(-(2**63), 2**63)


class TransicaoRecusada(Exception):  # noqa: N818 — nome do domínio, como TrocaRecusada
    """Recusa com o código e a frase da tela; o router traduz em HTTP."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.message = message


def chave_az(nome: str | None) -> str:
    """A–Z em português: sem acento e sem maiúscula ("Ação" junto de "acao")."""
    s = unicodedata.normalize("NFKD", nome or "")
    return "".join(c for c in s if not unicodedata.combining(c)).casefold().strip()


def nome_situacao(nomes: dict[int, str], sid: int | None) -> str | None:
    if sid is None:
        return None
    return nomes.get(int(sid)) or f"Situação {sid}"


def iso_brasilia(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return dt.astimezone(BRASILIA).isoformat(timespec="seconds")


def data_brasilia(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return dt.astimezone(BRASILIA).strftime("%d/%m/%Y")


async def nomes_das_situacoes(session: AsyncSession) -> dict[int, str]:
    """{id: nome} de TODAS as situações (ativas e não): linha antiga precisa do nome."""
    rows = (await session.execute(select(SituacaoBling.id, SituacaoBling.nome))).all()
    return {int(r[0]): r[1] for r in rows}


async def situacoes_ativas(session: AsyncSession) -> list[dict[str, Any]]:
    """As situações ativas (`situacao_bling.ativo`), A–Z: as caixinhas de escolha única."""
    rows = (
        await session.execute(
            select(SituacaoBling.id, SituacaoBling.nome).where(SituacaoBling.ativo.is_(True))
        )
    ).all()
    out = [{"id": int(r[0]), "nome": r[1]} for r in rows]
    out.sort(key=lambda s: (chave_az(s["nome"]), s["id"]))
    return out


async def _usos(session: AsyncSession) -> dict[UUID, dict[str, Any]]:
    """Quantas vezes cada linha do quadro aconteceu no histórico (a dica "Usada N vezes de … a
    …"), com as datas de Brasília da primeira e da última."""
    h = PedidoSituacaoHistorico
    t = PedidoTransicao
    rows = (
        await session.execute(
            select(t.id, func.count(h.id), func.min(h.quando), func.max(h.quando))
            .join(
                h,
                (h.de_id == t.origem_situacao_id) & (h.para_id == t.destino_situacao_id),
            )
            .group_by(t.id)
        )
    ).all()
    return {
        r[0]: {"vezes": int(r[1]), "primeira": data_brasilia(r[2]), "ultima": data_brasilia(r[3])}
        for r in rows
        if r[1]
    }


def serializar(
    t: PedidoTransicao, nomes: dict[int, str], usos: dict[UUID, dict[str, Any]] | None = None
) -> dict[str, Any]:
    return {
        "id": str(t.id),
        "origem": {
            "id": int(t.origem_situacao_id),
            "nome": nome_situacao(nomes, t.origem_situacao_id),
        },
        "destino": {
            "id": int(t.destino_situacao_id),
            "nome": nome_situacao(nomes, t.destino_situacao_id),
        },
        "estornar_contas": bool(t.estornar_contas),
        "lancar_contas": bool(t.lancar_contas),
        "estornar_estoque": bool(t.estornar_estoque),
        "lancar_estoque": bool(t.lancar_estoque),
        "retornar_reserva": bool(t.retornar_reserva),
        "lancar_reserva": bool(t.lancar_reserva),
        "ativa": bool(t.ativa),
        "usos": (usos or {}).get(t.id),
        "criado_em": iso_brasilia(t.criado_em),
        "atualizado_em": iso_brasilia(t.atualizado_em),
    }


async def listar(session: AsyncSession) -> list[dict[str, Any]]:
    """Todas as linhas (ativas e inativas), A–Z pela origem e depois pelo destino."""
    linhas = list((await session.execute(select(PedidoTransicao))).scalars().all())
    nomes = await nomes_das_situacoes(session)
    usos = await _usos(session)
    out = [serializar(t, nomes, usos) for t in linhas]
    out.sort(
        key=lambda x: (
            chave_az(x["origem"]["nome"]),
            chave_az(x["destino"]["nome"]),
            x["origem"]["id"],
            x["destino"]["id"],
        )
    )
    return out


async def uma(session: AsyncSession, transicao_id: UUID) -> dict[str, Any]:
    t = await session.get(PedidoTransicao, transicao_id, populate_existing=True)
    if t is None:
        raise TransicaoRecusada(404, "nao_encontrada", MSG_NAO_ENCONTRADA)
    nomes = await nomes_das_situacoes(session)
    usos = await _usos(session)
    return serializar(t, nomes, usos)


@dataclass(frozen=True)
class Dados:
    origem_id: int | None
    destino_id: int | None
    estornar_contas: bool = False
    estornar_estoque: bool = False
    lancar_estoque: bool = False
    ativa: bool = True
    # M-543 (migration 0585): as três novas, com as mesmas regras das de estoque; None = no
    # editar, fica o que a linha já tem (o PUT sem elas: a tela de antes da M-543); no criar, vazia.
    lancar_contas: bool | None = False
    retornar_reserva: bool | None = False
    lancar_reserva: bool | None = False


async def _validar(
    session: AsyncSession, d: Dados, *, atual: PedidoTransicao | None = None
) -> tuple[int, int]:
    """As recusas do pedido, NESTA ordem (contrato §4.2): vazio, origem = destino, situação que
    não existe (ou inativa; no editar, a que a linha já tem vale mesmo inativa), par repetido."""
    if d.origem_id is None or d.destino_id is None:
        raise TransicaoRecusada(422, "campos_vazios", MSG_CAMPOS_VAZIOS)
    origem, destino = int(d.origem_id), int(d.destino_id)
    if origem == destino:
        raise TransicaoRecusada(409, "mesma_situacao", MSG_MESMA_SITUACAO)
    if origem not in _BIGINT or destino not in _BIGINT:
        raise TransicaoRecusada(422, "situacao_invalida", MSG_SITUACAO_INVALIDA)
    ja_da_linha: set[int] = set()
    if atual is not None:
        ja_da_linha = {int(atual.origem_situacao_id), int(atual.destino_situacao_id)}
    rows = (
        await session.execute(
            select(SituacaoBling.id, SituacaoBling.ativo).where(
                SituacaoBling.id.in_([origem, destino])
            )
        )
    ).all()
    ativo = {int(r[0]): bool(r[1]) for r in rows}
    for sid in (origem, destino):
        if sid not in ativo or (not ativo[sid] and sid not in ja_da_linha):
            raise TransicaoRecusada(422, "situacao_invalida", MSG_SITUACAO_INVALIDA)
    q = select(PedidoTransicao.id).where(
        PedidoTransicao.origem_situacao_id == origem,
        PedidoTransicao.destino_situacao_id == destino,
    )
    if atual is not None:
        q = q.where(PedidoTransicao.id != atual.id)
    if (await session.execute(q.limit(1))).scalar_one_or_none() is not None:
        raise TransicaoRecusada(409, "transicao_repetida", MSG_REPETIDA)
    return origem, destino


async def criar(session: AsyncSession, d: Dados, *, por: UUID | None) -> PedidoTransicao:
    """Valida e adiciona (flush; o commit e o par repetido da corrida ficam com o router)."""
    origem, destino = await _validar(session, d)
    t = PedidoTransicao(
        origem_situacao_id=origem,
        destino_situacao_id=destino,
        estornar_contas=bool(d.estornar_contas),
        lancar_contas=bool(d.lancar_contas),
        estornar_estoque=bool(d.estornar_estoque),
        lancar_estoque=bool(d.lancar_estoque),
        retornar_reserva=bool(d.retornar_reserva),
        lancar_reserva=bool(d.lancar_reserva),
        ativa=bool(d.ativa),
        criado_por=por,
        atualizado_por=por,
    )
    session.add(t)
    await session.flush()
    return t


async def editar(
    session: AsyncSession, transicao_id: UUID, d: Dados, *, por: UUID | None
) -> PedidoTransicao:
    t = await session.get(PedidoTransicao, transicao_id)
    if t is None:
        raise TransicaoRecusada(404, "nao_encontrada", MSG_NAO_ENCONTRADA)
    origem, destino = await _validar(session, d, atual=t)
    t.origem_situacao_id = origem
    t.destino_situacao_id = destino
    t.estornar_contas = bool(d.estornar_contas)
    t.estornar_estoque = bool(d.estornar_estoque)
    t.lancar_estoque = bool(d.lancar_estoque)
    # M-543: None = não veio no PUT → fica como a linha já tem.
    if d.lancar_contas is not None:
        t.lancar_contas = bool(d.lancar_contas)
    if d.retornar_reserva is not None:
        t.retornar_reserva = bool(d.retornar_reserva)
    if d.lancar_reserva is not None:
        t.lancar_reserva = bool(d.lancar_reserva)
    t.ativa = bool(d.ativa)
    t.atualizado_por = por
    t.atualizado_em = datetime.now(UTC)
    await session.flush()
    return t


async def excluir(session: AsyncSession, transicao_id: UUID) -> None:
    t = await session.get(PedidoTransicao, transicao_id)
    if t is None:
        raise TransicaoRecusada(404, "nao_encontrada", MSG_NAO_ENCONTRADA)
    await session.delete(t)
    await session.flush()


async def linha_de(session: AsyncSession, de: int, para: int) -> PedidoTransicao | None:
    """A linha origem → destino do quadro, Ativa ou Inativa (o par é único), ou None."""
    return (
        await session.execute(
            select(PedidoTransicao)
            .where(
                PedidoTransicao.origem_situacao_id == int(de),
                PedidoTransicao.destino_situacao_id == int(para),
            )
            .limit(1)
        )
    ).scalar_one_or_none()


async def ativa_de(session: AsyncSession, de: int, para: int) -> PedidoTransicao | None:
    """A linha ATIVA origem → destino do quadro, ou None (a troca fica fora da tabela)."""
    return (
        await session.execute(
            select(PedidoTransicao)
            .where(
                PedidoTransicao.origem_situacao_id == int(de),
                PedidoTransicao.destino_situacao_id == int(para),
                PedidoTransicao.ativa.is_(True),
            )
            .limit(1)
        )
    ).scalar_one_or_none()
