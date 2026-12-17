"""Pedidos › o Corte por dia dos pedidos a enviar (M-816, 12/12/2026; a base do filtro Corte da M-817).

Pedido aprovado pelo dono com fotos em 12/12/2026: na barra da Pedidos › Pedidos, um filtro rápido
"Corte" (por dia do prazo de despacho, ou "tudo até o dia" com os atrasados). Hoje o Corte de cada
pedido só é lido para a página à vista (POST /api/pedidos-venda/expedicao, campo `corte`): não há
como filtrar a lista inteira por ele. Esta leitura diz, dia a dia, quais pedidos ainda a enviar
têm o Corte em cada dia.

A REGRA (a mesma da /expedicao, copiada de routers/pedido_expedicao.py; nada daqui importa de lá
nem da previsão de 11/12, que sai inteira na M-817):

  * quais pedidos: os que ainda não saíram, `A_ENVIAR` (o `_A_ENVIAR` da /expedicao): Em aberto (6),
    Em digitação (21) e Enviado Etiqueta (83965, o de antes). Em andamento (15) já saiu: fora;
  * o Corte do pedido: o `marketplace_ship_deadline` da primeira linha que o traz, na ordem de
    `item_index` (o `_cortes` da /expedicao); a situação é a da primeira linha do pedido, como lá.
    O DIA é o de Brasília. A agenda do Mercado Livre só dá a dica na tela (/expedicao) e não entra;
  * os atrasados entram todos (sem o limite de 2 dias da previsão); o pedido sem Corte vai para
    `sem_corte`.

LEITURA (`do_momento`): uma consulta por todos os pedidos a enviar, guardada `GUARDA_S` segundos
por processo (a guarda é DESTA rota), com o dia de Brasília na chave (não atravessa a meia-noite).
O que fica guardado é a leitura GLOBAL; a cerca é de cada pessoa e é aplicada em memória a cada
pedido (`para_a_pessoa`): a resposta de uma pessoa nunca serve a outra. SÓ LEITURA, SÓ BANCO:
nenhuma chamada a marketplace, nada gravado, sem migração.
"""

from __future__ import annotations

import asyncio
import time as _relogio
from collections.abc import Collection
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import BlingOrder
from app.services import pedido_armazem
from app.services.bling_situacoes import SITUACAO_EM_ABERTO, SITUACOES_ENVIADO_ETIQUETA_STR
from app.services.sku_tags import tags_da_cerca, z_do_centro

BRT = ZoneInfo("America/Sao_Paulo")
# Ainda não saiu: Em aberto (6) e a etiqueta pronta (21; 83965 é a de antes). O mesmo conjunto de
# routers/pedido_expedicao._A_ENVIAR (um teste prova que os dois são iguais).
A_ENVIAR: frozenset[str] = frozenset({str(SITUACAO_EM_ABERTO), *SITUACOES_ENVIADO_ETIQUETA_STR})
GUARDA_S = 60.0


@dataclass(frozen=True)
class Pedido:
    numero: str
    situacao: str
    # O dia do Corte em Brasília (None = sem Corte).
    dia: date | None
    # (loja, tags do código) de cada item: é por eles que a cerca da pessoa decide (M-949: o código
    # pode ter duas, ex. a mala `b0xx.dv`).
    itens: tuple[tuple[str | None, frozenset[str]], ...]

    def na_cerca(self, tags: list[str] | None, lojas: set[str] | None) -> bool:
        """A regra de routers/estoque._pedidos_na_cerca: ALGUM item de loja da equipe (None = sem
        cerca de equipe) e de tag da pessoa (None = todas)."""
        return any(
            (lojas is None or loja in lojas) and (tags is None or not do_item.isdisjoint(tags))
            for loja, do_item in self.itens
        )


@dataclass(frozen=True)
class Leitura:
    lido_em: datetime
    hoje: date
    pedidos: tuple[Pedido, ...]


def _agora() -> datetime:
    return datetime.now(UTC)


def _ordem(numero: str) -> tuple[int, str]:
    return (len(numero), numero)


def dia_de_brasilia(valor: datetime) -> date:
    """O dia de Brasília de uma hora do banco (sem fuso = UTC, como o banco guarda)."""
    if valor.tzinfo is None:
        valor = valor.replace(tzinfo=UTC)
    return valor.astimezone(BRT).date()


async def ler(session: AsyncSession, agora: datetime) -> Leitura:
    """Todos os pedidos a enviar do espelho, cada um com o dia do Corte dele (ou None)."""
    # Os pedidos com alguma linha a enviar; depois TODAS as linhas deles, na ordem do item, para a
    # situação e o Corte saírem exatamente como na /expedicao (primeira linha; primeiro prazo).
    a_enviar = (
        select(BlingOrder.numero)
        .where(BlingOrder.situacao.in_(sorted(A_ENVIAR)), BlingOrder.numero.is_not(None))
        .distinct()
    )
    linhas = (
        await session.execute(
            select(
                BlingOrder.numero,
                BlingOrder.situacao,
                BlingOrder.marketplace_ship_deadline,
                BlingOrder.loja,
                # com o armazém que a reserva escolheu para o item que chegou sem ele no código
                pedido_armazem.codigo_de_saida_sql(),
            )
            .where(BlingOrder.numero.in_(a_enviar))
            .order_by(BlingOrder.numero, BlingOrder.item_index)
        )
    ).all()
    hoje = dia_de_brasilia(agora)
    por_numero: dict[str, dict[str, Any]] = {}
    for numero, situacao, prazo, loja, codigo in linhas:
        numero = str(numero).strip()
        if not numero:
            continue
        p = por_numero.setdefault(numero, {"situacao": situacao, "prazo": None, "itens": []})
        if p["prazo"] is None and prazo is not None:
            p["prazo"] = prazo
        loja = str(loja).strip() if loja is not None else None
        p["itens"].append((loja or None, codigo))
    if not por_numero:
        return Leitura(lido_em=agora, hoje=hoje, pedidos=())
    do_centro = await z_do_centro(session)
    pedidos: list[Pedido] = []
    for numero in sorted(por_numero, key=_ordem):
        p = por_numero[numero]
        situacao = str(p["situacao"] or "").strip()
        if situacao not in A_ENVIAR:
            continue
        pedidos.append(
            Pedido(
                numero=numero,
                situacao=situacao,
                dia=dia_de_brasilia(p["prazo"]) if p["prazo"] is not None else None,
                itens=tuple(
                    (loja, frozenset(tags_da_cerca(codigo, do_centro)))
                    for loja, codigo in p["itens"]
                ),
            )
        )
    return Leitura(lido_em=agora, hoje=hoje, pedidos=tuple(pedidos))


# ─── a guarda de GUARDA_S por processo (só a leitura global; a cerca é de cada pessoa) ───────
_guarda: dict[str, Any] = {"em": 0.0, "dia": None, "dados": None}
_trava = asyncio.Lock()


def esquecer() -> None:
    """Larga a leitura guardada (os testes, entre um caso e outro)."""
    _guarda.update(em=0.0, dia=None, dados=None)


def _vale(dia: date) -> bool:
    return (
        _guarda["dados"] is not None
        and _guarda["dia"] == dia
        and _relogio.monotonic() - _guarda["em"] < GUARDA_S
    )


async def do_momento(session: AsyncSession) -> Leitura:
    """A leitura global de agora: a guardada, se tem menos de `GUARDA_S` e é do mesmo dia de
    Brasília; senão, lida de novo (uma de cada vez)."""
    dia = dia_de_brasilia(_agora())
    if _vale(dia):
        return _guarda["dados"]
    async with _trava:
        agora = _agora()
        dia = dia_de_brasilia(agora)
        if not _vale(dia):
            _guarda.update(dados=await ler(session, agora), dia=dia, em=_relogio.monotonic())
        return _guarda["dados"]


def vazio(agora: datetime) -> dict[str, Any]:
    """A resposta de quem não tem o que ver (sem tag, equipe sem loja) ou cujo grupo fechou a
    coluna Corte: sem dia nenhum."""
    return {
        "lido_em": agora.isoformat(),
        "hoje": dia_de_brasilia(agora).isoformat(),
        "dias": [],
        "sem_corte": {"pedidos": 0, "numeros": []},
    }


def para_a_pessoa(
    leitura: Leitura,
    tags: list[str] | None,
    lojas: set[str] | None,
    situacoes: set[str] | None = None,
    *,
    sem_tag: Collection[str] = (),
) -> dict[str, Any]:
    """A resposta da rota para UMA pessoa: só os pedidos da cerca dela (`tags` e `lojas` None =
    sem cerca; nas situações `sem_tag`, só as lojas, como a lista: pedidos_consulta.cerca) e, para
    o pessoal de armazém travado, só os das situações que a lista dele mostra (`situacoes`; None =
    todas as a enviar). Montada do zero a cada chamada: nada daqui é guardado.

    `dias` em ordem, cada um com os números do sistema em ordem; os dias antes de `hoje` são os
    atrasados (a tela os junta)."""
    por_dia: dict[date, list[str]] = {}
    sem_corte: list[str] = []
    for p in leitura.pedidos:
        if situacoes is not None and p.situacao not in situacoes:
            continue
        if not p.na_cerca(None if p.situacao in sem_tag else tags, lojas):
            continue
        if p.dia is None:
            sem_corte.append(p.numero)
        else:
            por_dia.setdefault(p.dia, []).append(p.numero)
    return {
        "lido_em": leitura.lido_em.isoformat(),
        "hoje": leitura.hoje.isoformat(),
        "dias": [
            {"dia": dia.isoformat(), "pedidos": len(por_dia[dia]), "numeros": por_dia[dia]}
            for dia in sorted(por_dia)
        ],
        "sem_corte": {"pedidos": len(sem_corte), "numeros": sem_corte},
    }
