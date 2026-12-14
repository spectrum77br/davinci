"""Cadastros › Marketing › Redes sociais (M-720, 10/12/2026, Prévia 133): o cadastro das redes.

Prefixo próprio (/api/redes-sociais-cadastro), nunca embaixo de /api/redes-sociais: lá o
`/{rede_id}` das contas pegaria "cadastro" como id. Permissão = a da Marcas x redes sociais
(`redes_sociais`): ver para ler; incluir e renomear com `edit`; excluir com `delete` — o mesmo
padrão do router das contas (routers/redes_sociais.py).

Regras (services/redes_sociais_cadastro.py): o código nunca muda (renomear troca só o nome); rede
nova ganha o slug do nome, sem colidir (o slug ou o nome de uma desligada a religa); excluir —
um ou vários, pela peça de seleção (POST /excluir-varios, services/excluir_varios) — só DESLIGA,
nunca apaga, e as contas das marcas não são tocadas. A janela mostra antes quantas contas usam a
rede ("2 contas usam esta rede; ela será desligada, nada é apagado").

Histórico: "Cadastros › Marketing › Redes sociais" (historico/nomes.py). Não é "Cadastros › Redes
sociais": esse nome (e "Cadastros › Redes Sociais") é o de antes da Marcas x redes sociais
(M-719, TELAS_RENOMEADAS) e o filtro por tela misturaria as duas.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session, is_unique_violation
from app.deps.auth import require_permission
from app.models import User
from app.models.rede_social_cadastro import RedeSocialCadastro
from app.schemas.redes_sociais_cadastro import RedeCadastroIn, RedeCadastroOut
from app.services import imagens_publicas
from app.services import redes_sociais_cadastro as svc
from app.services.excluir_varios import LoteIn, id_uuid, responder_lote
from app.services.simbolo_upload import ler_simbolo

logger = structlog.get_logger()
router = APIRouter(prefix="/api/redes-sociais-cadastro", tags=["redes_sociais_cadastro"])

_view = require_permission("redes_sociais", "view")
_edit = require_permission("redes_sociais", "edit")
_delete = require_permission("redes_sociais", "delete")


def _out(r: RedeSocialCadastro, contas: int = 0, *, religada: bool = False) -> RedeCadastroOut:
    # Campo a campo: o `simbolo` da tabela são os bytes (deferred); o da saída, o endereço público.
    return RedeCadastroOut(
        id=r.id,
        codigo=r.codigo,
        nome=r.nome,
        ordem=r.ordem,
        ativo=r.ativo,
        contas=contas,
        conecta=svc.conecta(r.codigo),
        religada=religada,
        simbolo=imagens_publicas.caminho_simbolo_rede(r),
    )


async def _contas_de(session: AsyncSession, codigo: str) -> int:
    return (await svc.contas_por_rede(session)).get(codigo, 0)


@router.get("", response_model=list[RedeCadastroOut])
async def listar(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_view)],
) -> list[RedeCadastroOut]:
    """As redes LIGADAS, na ordem das colunas (a desligada some do cadastro)."""
    contas = await svc.contas_por_rede(session)
    return [_out(r, contas.get(r.codigo, 0)) for r in await svc.todas(session) if r.ativo]


@router.post("", response_model=RedeCadastroOut, status_code=status.HTTP_201_CREATED)
async def incluir(
    body: RedeCadastroIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_edit)],
) -> RedeCadastroOut:
    try:
        # O `incluir` já descarrega (flush): o código repetido estoura ali, não só no commit.
        r, religada = await svc.incluir(session, body.nome)
        await session.commit()
    except IntegrityError as e:
        # Duas pessoas incluindo a mesma rede ao mesmo tempo: o código é único no banco.
        await session.rollback()
        if not is_unique_violation(e):
            raise
        # A frase leva o nome da rede que ficou (a outra pessoa pode ter digitado "Lemon8" e esta,
        # "Lemon8!": o mesmo código), não o digitado aqui.
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": "rede_ja_existe",
                "mensagem": svc.mensagem_duplicada(await svc.nome_do_conflito(session, body.nome)),
            },
        ) from e
    await session.refresh(r)
    logger.info("rede_cadastro_incluida", codigo=r.codigo, religada=religada)
    return _out(r, await _contas_de(session, r.codigo), religada=religada)


@router.patch("/{rede_id}", response_model=RedeCadastroOut)
async def renomear(
    rede_id: UUID,
    body: RedeCadastroIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_edit)],
) -> RedeCadastroOut:
    """Só o nome muda: o código, as contas das marcas e o robô ficam."""
    r = await svc.obter(session, rede_id)
    await svc.renomear(session, r, body.nome)
    await session.commit()
    await session.refresh(r)
    return _out(r, await _contas_de(session, r.codigo))


@router.delete("/{rede_id}", status_code=status.HTTP_204_NO_CONTENT)
async def excluir(
    rede_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_delete)],
) -> Response:
    """Excluir uma = desligar (nunca apaga; as contas das marcas não são tocadas)."""
    r = await svc.obter(session, rede_id)
    await svc.desligar(session, r)
    await session.commit()
    logger.info("rede_cadastro_desligada", codigo=r.codigo)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _nomes(session: AsyncSession, ids: list[str]) -> dict[str, str]:
    validos: dict[UUID, str] = {}
    for id_ in ids:
        try:
            validos[UUID(id_)] = id_
        except ValueError:
            continue
    if not validos:
        return {}
    linhas = (
        await session.execute(
            select(RedeSocialCadastro.id, RedeSocialCadastro.nome).where(
                RedeSocialCadastro.id.in_(validos)
            )
        )
    ).all()
    return {validos[i]: nome for i, nome in linhas}


@router.post("/excluir-varios")
async def excluir_varios(
    body: LoteIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_delete)],
) -> dict:
    """A lixeira (uma ou várias): cada rede marcada é DESLIGADA, nunca apagada. Com `so_conferir`,
    só o aviso de cada uma para a janela ("2 contas usam esta rede; ela será desligada, nada é
    apagado"), nada muda."""

    async def conferir_um(id_: str) -> str:
        r = await svc.obter(session, id_uuid(id_))
        return svc.frase_contas(await _contas_de(session, r.codigo))

    async def fazer_um(id_: str) -> str | None:
        r = await svc.obter(session, id_uuid(id_))
        return await svc.desligar(session, r)

    return await responder_lote(
        body,
        fazer_um=fazer_um,
        conferir_um=conferir_um,
        sessao=session,
        nomes=lambda ids: _nomes(session, ids),
    )


# ---------------------------------------------------------------- símbolo (M-855 S, item 7)
# Igual ao do cadastro Plataforma (M-783): Trocar = PUT (ou POST) multipart `file`, PNG/JPG/SVG até
# 200 KB; Tirar = DELETE. Quem pode: a permissão do Incluir (`redes_sociais:edit`). A imagem sai
# pelo
# endereço público (/api/publico/rede/{id}/simbolo).


async def _trocar_simbolo(
    rede_id: UUID, file: UploadFile, session: AsyncSession
) -> RedeCadastroOut:
    r = await svc.obter(session, rede_id)
    raw, mime = await ler_simbolo(file)
    r.simbolo = raw
    r.simbolo_mime = mime
    r.simbolo_em = datetime.now(UTC)
    await session.commit()
    await session.refresh(r)
    logger.info("rede_cadastro_simbolo_trocado", codigo=r.codigo, mime=mime, bytes=len(raw))
    return _out(r, await _contas_de(session, r.codigo))


@router.put("/{rede_id}/simbolo", response_model=RedeCadastroOut)
async def trocar_simbolo(
    rede_id: UUID,
    file: Annotated[UploadFile, File(...)],
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_edit)],
) -> RedeCadastroOut:
    return await _trocar_simbolo(rede_id, file, session)


@router.post("/{rede_id}/simbolo", response_model=RedeCadastroOut)
async def trocar_simbolo_post(
    rede_id: UUID,
    file: Annotated[UploadFile, File(...)],
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_edit)],
) -> RedeCadastroOut:
    return await _trocar_simbolo(rede_id, file, session)


@router.delete("/{rede_id}/simbolo", response_model=RedeCadastroOut)
async def tirar_simbolo(
    rede_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(_edit)],
) -> RedeCadastroOut:
    r = await svc.obter(session, rede_id)
    r.simbolo = None
    r.simbolo_mime = None
    r.simbolo_em = datetime.now(UTC)
    await session.commit()
    await session.refresh(r)
    logger.info("rede_cadastro_simbolo_tirado", codigo=r.codigo)
    return _out(r, await _contas_de(session, r.codigo))
