"""Excluir vários de uma vez (M-550): o contrato comum das rotas de lote das telas que usam a peça
de seleção (apps/web/composables/useSelecaoLote.ts, o padrão de Estoque › Produtos; como usar:
apps/web/components/SelecaoLote.LEIAME.md).

Cada tela ganha a sua rota de lote (POST …/excluir-varios; os extras: …/arquivar-varios,
…/inativar-varios…) e chama `responder_lote` com a exclusão de UM item que ela já tem hoje — as
MESMAS conferências de uso, as travas, a permissão e os efeitos; o registro no Histórico/Auditoria
fica onde hoje já fica (o gatilho do banco marca cada transação da pessoa, também depois de cada
commit). O lote não confia na tela: cada id passa por essa conferência de novo.

O contrato:
- o corpo (`LoteIn`): `ids` (até 1.000; acima, recusa TODOS sem tentar nenhum), `confirmados`
  (os ids cujo detalhe a janela mostrou: só eles valem como a confirmação extra por item de hoje —
  nunca por padrão), `vistos` (id → o texto do detalhe que a janela mostrou: com
  `body.confirmado(id, detalhe=<o detalhe de agora>)`, a confirmação só vale se o detalhe não
  mudou — ex. a MESMA contagem da tag em uso) e `so_conferir` (o detalhe por item: só lê, nunca
  apaga);
- não é tudo ou nada: cada item vai sozinho e sai inteiro ou não sai — com `sessao`, um commit
  depois de cada item que passou e um rollback depois de cada recusa ou erro (o pedaço que o item
  já tinha gravado volta); a recusa de um não para os outros;
- recusa = o `fazer_um` levanta HTTPException (404, 403, 409…): o motivo é a frase de hoje
  (`detail.mensagem`/`detail.message`, o texto do detail, ou a frase do código);
- `fazer_um` que devolve um texto: o item conta como feito (sai da seleção) e o texto vai junto,
  como nota ("já estava inativa", "não encontrada: já tinha saído");
- erro inesperado num item: recusado com uma frase simples (o erro vai para o log);
- a resposta: {"excluidos": [ids], "recusados": [{"id", "nome", "motivo"}], "notas": [{"id",
  "nome", "motivo"}]} — a chave dos que passaram muda nos extras ("arquivados", "inativados"…);
  no modo "só conferir": {"detalhes": {id: texto ou objeto}, "recusados": [...]};
- `conferir_um` só lê e nunca faz commit (o rollback do fim do "só conferir" não desfaz commit); a
  rota recebe `LoteIn` (ou um filho dele): corpo próprio que ignore `so_conferir` apagaria ao abrir
  a janela.

Exemplo (a rota de uma tela, só administrador, com o detalhe "em uso em N produtos"):

    @router.post("/excluir-varios")
    async def excluir_varios_cores(
        body: LoteIn,
        _admin: Annotated[User, Depends(require_admin)],
        session: Annotated[AsyncSession, Depends(get_session)],
    ) -> dict:
        async def conferir_um(id_: str) -> str:
            cor = await _cor(session, id_uuid(id_))          # 404 "Não encontrado." se não existe
            n = await produtos_com_cor(session, cor.id)
            return f"em uso em {n} produtos" if n else "sem uso"

        async def fazer_um(id_: str) -> None:
            # a confirmação extra só com o MESMO detalhe que a janela mostrou
            confirmar = body.confirmado(id_, detalhe=await conferir_um(id_))
            await _excluir_uma_cor(session, id_uuid(id_), confirmar=confirmar)

        return await responder_lote(
            body, fazer_um=fazer_um, conferir_um=conferir_um,
            nomes=lambda ids: nomes_das_cores(session, ids), sessao=session,
        )
"""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable, Iterable, Mapping
from typing import Any
from uuid import UUID

import structlog
from fastapi import HTTPException, status
from pydantic import BaseModel, Field, PrivateAttr

logger = structlog.get_logger()

LIMITE = 1000
MOTIVO_LIMITE = "Mais de 1.000 de uma vez. Marque menos e tente de novo."
MOTIVO_FALHA = "Não deu para concluir agora. Tente de novo."
MOTIVO_NAO_ENCONTRADO = "Não encontrado."
MOTIVO_SEM_CONFERENCIA = "Esta tela não tem a conferência por item."

# A frase das recusas que vêm só com o código (as dependências de permissão de app/deps/auth.py e
# os "não encontrado" de hoje). Mesmas frases em apps/web/composables/useSelecaoLote.ts.
FRASES_CODIGO: dict[str, str] = {
    "admin_only": "Só administrador.",
    "owner_only": "Só o dono da conta.",
    "forbidden": "Sem permissão.",
    "unauthenticated": "A sessão acabou. Entre de novo.",
    "not_active": "Usuário sem acesso.",
    "not_found": MOTIVO_NAO_ENCONTRADO,
}

Nomes = Mapping[str, str] | Callable[[list[str]], Awaitable[Mapping[str, str]]] | None


class LoteIn(BaseModel):
    """O corpo das rotas de lote: os ids marcados (texto ou número, como a tela tiver)."""

    ids: list[int | str] = Field(default_factory=list)
    # Os ids cujo detalhe a janela mostrou (ex.: "em uso em 3 produtos"): só nestes a exclusão
    # vale como a confirmação extra por item de hoje. Vazio = nenhum confirmado.
    confirmados: list[int | str] = Field(default_factory=list)
    # id → o texto do detalhe que a janela mostrou ("em uso em 3 produtos").
    vistos: dict[str, str] = Field(default_factory=dict)
    # O detalhe por item, para a janela: só confere, nunca apaga.
    so_conferir: bool = False
    _confirmados: set[str] = PrivateAttr(default_factory=set)
    _vistos: dict[str, str] = PrivateAttr(default_factory=dict)

    def model_post_init(self, __context: Any) -> None:
        self._confirmados = set(ids_sem_repetir(self.confirmados)) & set(ids_sem_repetir(self.ids))
        self._vistos = {_texto(k): v for k, v in self.vistos.items()}

    def ids_texto(self) -> list[str]:
        return ids_sem_repetir(self.ids)

    def confirmado(self, id_: Any, *, detalhe: Any = None) -> bool:
        """O id está entre os marcados E a janela mostrou o detalhe dele.

        Com `detalhe` (o de agora, do mesmo `conferir_um` da janela: texto ou objeto com
        `texto`), só confirma se for o MESMO texto que a janela mostrou: o uso que mudou entre a
        janela e o Excluir não vale como confirmado (o item volta recusado e segue marcado)."""
        chave = _texto(id_)
        if chave not in self._confirmados:
            return False
        if detalhe is None:
            return True
        visto = self._vistos.get(chave)
        return visto is not None and visto == texto_do_detalhe(detalhe)


def texto_do_detalhe(detalhe: Any) -> str:
    """O texto que a janela mostra de um detalhe (o próprio texto, ou o `texto` do objeto)."""
    if isinstance(detalhe, Mapping):
        t = detalhe.get("texto")
        return t if isinstance(t, str) else ""
    return detalhe if isinstance(detalhe, str) else ""


def _texto(i: Any) -> str:
    return str(i).strip() if i is not None else ""


def ids_sem_repetir(ids: Iterable[Any]) -> list[str]:
    """Os ids em texto, sem vazios nem repetidos, na ordem em que vieram."""
    vistos: dict[str, None] = {}
    for i in ids:
        s = _texto(i)
        if s:
            vistos.setdefault(s, None)
    return list(vistos)


def motivo_de(e: BaseException) -> str:
    """A frase da recusa: a mesma que a exclusão de um item mostra hoje."""
    if isinstance(e, HTTPException):
        d = e.detail
        if isinstance(d, dict):
            texto = d.get("mensagem") or d.get("message")
            if texto:
                return str(texto)
            code = d.get("code")
            if code:
                return FRASES_CODIGO.get(str(code), str(code))
        elif isinstance(d, str) and d.strip():
            return FRASES_CODIGO.get(d, d)
    return MOTIVO_FALHA


def id_uuid(id_: str) -> UUID:
    """O id da tela como UUID; o que não é UUID não existe (404, "Não encontrado.")."""
    try:
        return UUID(str(id_))
    except (ValueError, TypeError, AttributeError) as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=MOTIVO_NAO_ENCONTRADO) from e


def id_inteiro(id_: str) -> int:
    """O id da tela como número inteiro; o que não é número não existe (404)."""
    try:
        return int(str(id_).strip())
    except (ValueError, TypeError) as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=MOTIVO_NAO_ENCONTRADO) from e


async def _nomes(nomes: Nomes, lista: list[str]) -> Mapping[str, str]:
    if nomes is None:
        return {}
    if callable(nomes):
        r = nomes(lista)
        if inspect.isawaitable(r):
            r = await r
        return {str(k): str(v) for k, v in (r or {}).items()}
    return {str(k): str(v) for k, v in nomes.items()}


def _recusa(id_: str, nomes: Mapping[str, str], motivo: str) -> dict[str, str]:
    return {"id": id_, "nome": nomes.get(id_) or id_, "motivo": motivo}


def _ja_carregados(sessao: Any) -> list[Any]:
    """Os objetos que a rota já tinha na sessão antes do lote (a pessoa do `get_current_user`, o
    tipo da sub-aba…). O rollback de um item os expira; sem recarregar, o item seguinte que lê um
    campo deles (`user.id`, `user.role`) cai em erro de IO fora do greenlet e é recusado à toa."""
    mapa = getattr(sessao, "identity_map", None)
    if mapa is None:
        return []
    try:
        return list(mapa.values())
    except Exception:  # noqa: BLE001
        return []


async def _desfazer(
    sessao: Any,
    ao_falhar: Callable[[], Awaitable[Any]] | None,
    id_: str,
    recarregar: Iterable[Any] = (),
) -> None:
    for passo in (getattr(sessao, "rollback", None), ao_falhar):
        if passo is None:
            continue
        try:
            await passo()
        except Exception:  # noqa: BLE001 — desfazer não pode derrubar o lote
            logger.warning("excluir_varios_falha_ao_desfazer", id=id_)
    for obj in recarregar:
        try:
            if obj in sessao:
                await sessao.refresh(obj)
        except Exception:  # noqa: BLE001 — o que já saiu da sessão fica como está
            logger.warning("excluir_varios_falha_ao_recarregar", id=id_)


async def excluir_varios(
    ids: Iterable[Any],
    fazer_um: Callable[[str], Awaitable[Any]],
    *,
    nomes: Nomes = None,
    sessao: Any = None,
    ao_falhar: Callable[[], Awaitable[Any]] | None = None,
    chave: str = "excluidos",
) -> dict[str, list]:
    """Roda `fazer_um(id)` para cada id (até `LIMITE`) e junta quem passou e quem foi recusado.

    Com `sessao` (a AsyncSession da rota): commit depois de cada item que passou (o `fazer_um` que
    já faz o seu não perde nada: o segundo commit não grava de novo) e rollback depois de cada
    recusa ou erro — o que o item já tinha gravado volta, os anteriores ficam. Depois do rollback,
    os objetos que a rota já tinha carregado (a pessoa) são recarregados para o item seguinte."""
    lista = ids_sem_repetir(ids)
    if len(lista) > LIMITE:
        return {chave: [], "recusados": [_recusa(i, {}, MOTIVO_LIMITE) for i in lista], "notas": []}
    guardados = _ja_carregados(sessao)
    try:
        mapa = await _nomes(nomes, lista)
    except Exception as e:  # noqa: BLE001 — sem os nomes, a recusa mostra o id
        logger.warning("excluir_varios_falha_nomes", erro=str(e)[:200])
        await _desfazer(sessao, None, "", guardados)
        mapa = {}
    feitos: list[str] = []
    recusados: list[dict[str, str]] = []
    notas: list[dict[str, str]] = []
    for id_ in lista:
        try:
            nota = await fazer_um(id_)
            if sessao is not None:
                await sessao.commit()
        except HTTPException as e:
            await _desfazer(sessao, ao_falhar, id_, guardados)
            recusados.append(_recusa(id_, mapa, motivo_de(e)))
        except Exception as e:  # noqa: BLE001 — um item com problema não derruba o lote
            logger.warning("excluir_varios_falha_item", id=id_, erro=str(e)[:200])
            await _desfazer(sessao, ao_falhar, id_, guardados)
            recusados.append(_recusa(id_, mapa, MOTIVO_FALHA))
        else:
            feitos.append(id_)
            if isinstance(nota, str) and nota.strip():
                notas.append(_recusa(id_, mapa, nota.strip()))
    return {chave: feitos, "recusados": recusados, "notas": notas}


async def conferir_varios(
    ids: Iterable[Any],
    conferir_um: Callable[[str], Awaitable[Any]],
    *,
    nomes: Nomes = None,
    sessao: Any = None,
) -> dict[str, Any]:
    """O modo "só conferir": o detalhe de cada id (texto ou objeto) para a janela, sem apagar nada.

    `conferir_um` só lê; o que ele levanta (404, 403, "fixo, não pode sair"…) vai em `recusados`
    com o motivo. Com `sessao`, um rollback no fim: mesmo uma conferência que escrevesse sem querer
    não deixa nada gravado."""
    lista = ids_sem_repetir(ids)
    if len(lista) > LIMITE:
        return {"detalhes": {}, "recusados": [_recusa(i, {}, MOTIVO_LIMITE) for i in lista]}
    detalhes: dict[str, Any] = {}
    recusados: list[dict[str, str]] = []
    guardados = _ja_carregados(sessao)
    try:
        try:
            mapa = await _nomes(nomes, lista)
        except Exception as e:  # noqa: BLE001
            logger.warning("conferir_varios_falha_nomes", erro=str(e)[:200])
            await _desfazer(sessao, None, "", guardados)
            mapa = {}
        for id_ in lista:
            try:
                detalhes[id_] = await conferir_um(id_)
            except HTTPException as e:
                recusados.append(_recusa(id_, mapa, motivo_de(e)))
            except Exception as e:  # noqa: BLE001
                logger.warning("conferir_varios_falha_item", id=id_, erro=str(e)[:200])
                # Erro do banco (tempo esgotado…) trava a transação: sem o rollback, os
                # seguintes também cairiam.
                await _desfazer(sessao, None, id_, guardados)
                recusados.append(_recusa(id_, mapa, MOTIVO_FALHA))
    finally:
        if sessao is not None:
            try:
                await sessao.rollback()
            except Exception:  # noqa: BLE001
                logger.warning("conferir_varios_falha_ao_desfazer")
    return {"detalhes": detalhes, "recusados": recusados}


async def responder_lote(
    body: LoteIn,
    *,
    fazer_um: Callable[[str], Awaitable[Any]],
    sessao: Any,
    conferir_um: Callable[[str], Awaitable[Any]] | None = None,
    nomes: Nomes = None,
    ao_falhar: Callable[[], Awaitable[Any]] | None = None,
    chave: str = "excluidos",
) -> dict[str, Any]:
    """A rota de lote inteira: `so_conferir` → `conferir_varios`; senão → `excluir_varios`.

    `sessao` é obrigatória de propósito: sem ela, o que um item recusado já gravou (antes de
    levantar a recusa) entra no commit do item seguinte. `sessao=None` só para a rota cujo
    `fazer_um` não grava no banco."""
    if body.so_conferir:
        if conferir_um is None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=MOTIVO_SEM_CONFERENCIA)
        return await conferir_varios(body.ids, conferir_um, nomes=nomes, sessao=sessao)
    return await excluir_varios(
        body.ids, fazer_um, nomes=nomes, sessao=sessao, ao_falhar=ao_falhar, chave=chave
    )
