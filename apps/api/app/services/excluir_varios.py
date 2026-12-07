"""Excluir vários de uma vez (M-550): o jeito comum das telas que usam a peça de seleção da
tela (components/SelecaoLoteBarra.vue, o padrão de Estoque › Produtos).

Cada tela ganha a sua rota de lote (POST …/excluir-varios, ou o reverso: arquivar, inativar…) e
chama `excluir_varios` com a exclusão de UM item que ela já tem hoje — as MESMAS conferências de
uso, as travas, a permissão e o registro no Histórico/Auditoria (só onde hoje registra). O lote
não confia na tela: cada id passa por essa conferência de novo.

O contrato:
- até 1.000 ids (`LIMITE`); acima disso recusa TODOS, sem tentar nenhum;
- não é tudo ou nada: cada item vai sozinho (o `fazer_um` grava o seu); a recusa de um não para
  os outros;
- recusa = o `fazer_um` levanta HTTPException (404, 403, 409…): o motivo é a frase de hoje;
- erro inesperado num item: recusado com uma frase simples; `ao_falhar` (ex.: rollback da sessão)
  deixa a sessão pronta para o próximo;
- a resposta: {"excluidos": [ids], "recusados": [{"id", "nome", "motivo"}]} (a chave dos que
  passaram muda nos extras: "arquivados", "inativados"…).

Exemplo numa rota:

    @router.post("/cores/excluir-varios")
    async def excluir_cores(body: LoteIn, session=..., user=Depends(require_permission("cores", "delete"))):
        nomes = await nomes_das_cores(session, body.ids_texto())
        return await excluir_varios(
            body.ids_texto(), lambda id_: _excluir_uma_cor(session, user, id_),
            nomes=nomes, ao_falhar=session.rollback,
        )
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable, Mapping
from typing import Any

import structlog
from fastapi import HTTPException
from pydantic import BaseModel, Field

logger = structlog.get_logger()

LIMITE = 1000
MOTIVO_LIMITE = "Mais de 1.000 de uma vez. Marque menos e tente de novo."
MOTIVO_FALHA = "Não deu para concluir agora. Tente de novo."


class LoteIn(BaseModel):
    """O corpo das rotas de lote: os ids marcados (texto ou número, como a tela tiver)."""

    ids: list[int | str] = Field(default_factory=list)

    def ids_texto(self) -> list[str]:
        return [str(i) for i in self.ids]


def motivo_de(e: BaseException) -> str:
    """A frase da recusa: a mesma que a exclusão de um item mostra hoje."""
    if isinstance(e, HTTPException):
        d = e.detail
        if isinstance(d, dict):
            texto = d.get("message") or d.get("mensagem") or d.get("code")
            if texto:
                return str(texto)
        elif isinstance(d, str) and d.strip():
            return d
    return MOTIVO_FALHA


def ids_sem_repetir(ids: Iterable[Any]) -> list[str]:
    """Os ids em texto, sem vazios nem repetidos, na ordem em que vieram."""
    vistos: dict[str, None] = {}
    for i in ids:
        s = str(i).strip() if i is not None else ""
        if s:
            vistos.setdefault(s, None)
    return list(vistos)


async def excluir_varios(
    ids: Iterable[Any],
    fazer_um: Callable[[str], Awaitable[Any]],
    *,
    nomes: Mapping[str, str] | None = None,
    ao_falhar: Callable[[], Awaitable[Any]] | None = None,
    chave: str = "excluidos",
) -> dict[str, list]:
    """Roda `fazer_um(id)` para cada id (até `LIMITE`) e junta quem passou e quem foi recusado."""
    lista = ids_sem_repetir(ids)
    nomes = nomes or {}
    nome = lambda id_: nomes.get(id_) or id_  # noqa: E731
    if len(lista) > LIMITE:
        return {
            chave: [],
            "recusados": [{"id": i, "nome": nome(i), "motivo": MOTIVO_LIMITE} for i in lista],
        }
    feitos: list[str] = []
    recusados: list[dict[str, str]] = []
    for id_ in lista:
        try:
            await fazer_um(id_)
        except HTTPException as e:
            recusados.append({"id": id_, "nome": nome(id_), "motivo": motivo_de(e)})
        except Exception as e:  # noqa: BLE001 — um item com problema não derruba o lote
            logger.warning("excluir_varios_falha_item", id=id_, erro=str(e)[:200])
            if ao_falhar is not None:
                try:
                    await ao_falhar()
                except Exception:  # noqa: BLE001
                    logger.warning("excluir_varios_falha_ao_desfazer", id=id_)
            recusados.append({"id": id_, "nome": nome(id_), "motivo": MOTIVO_FALHA})
        else:
            feitos.append(id_)
    return {chave: feitos, "recusados": recusados}
