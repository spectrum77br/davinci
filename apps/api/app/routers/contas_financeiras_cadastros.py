"""M-1118 (Financeiro, 19/12/2026, Prévia 202): os cadastros da conta financeira.

/api/financeiro/contas-financeiras/categorias (`router_categorias`) e
/api/financeiro/contas-financeiras/bancos (`router_bancos`), as duas só de administrador
(require_admin), como a conta financeira (/api/bancos):
- GET: todos, A–Z pelo nome (os inativos também; a tela de escolha mostra só os ativos);
- POST; PATCH /{id} (só o que veio muda); DELETE /{id}; POST /excluir-varios (a lixeira da M-550,
  com o "só conferir").
- O nome é gravado em minúsculas e não repete (sem diferenciar maiúscula): 409.
- Em uso não sai: 409 com o motivo ("Em uso em 4 contas financeiras."; na categoria contam também
  os bancos: "Em uso em 5 bancos e 4 contas financeiras."); a tela oferece desativar. Com uso, o
  que a categoria faz (`funciona_como`) e a categoria do banco não mudam.
- O banco só aceita categoria que funciona como banco ou carteira, e a escolhida agora tem de estar
  ativa. Renomear o banco troca, na mesma gravação, o texto das contas financeiras dele.

Regras em services/contas_financeiras_cadastros.py. A IA do Gerente só lê: não inclui, não altera
nem exclui (services/gerente_rotas.py, BLOQUEADAS, como /api/bancos). O Histórico grava pelo gatilho
das duas tabelas (migration 0712) e a frase de cada ação (historico/nomes.py).
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session, is_unique_violation
from app.deps.auth import require_admin
from app.models import User
from app.models.banco import ContaFinanceiraBanco, ContaFinanceiraCategoria
from app.schemas.contas_financeiras_cadastros import (
    BancoCadastroIn,
    BancoCadastroOut,
    BancoCadastroPatch,
    CategoriaContaIn,
    CategoriaContaOut,
    CategoriaContaPatch,
)
from app.services import contas_financeiras_cadastros as regras
from app.services.excluir_varios import LoteIn, id_uuid, responder_lote

logger = structlog.get_logger()
router_categorias = APIRouter(
    prefix="/api/financeiro/contas-financeiras/categorias", tags=["financeiro"]
)
router_bancos = APIRouter(prefix="/api/financeiro/contas-financeiras/bancos", tags=["financeiro"])
Sessao = Annotated[AsyncSession, Depends(get_session)]
Admin = Annotated[User, Depends(require_admin)]


async def _gravar(session: AsyncSession, repetido) -> None:
    """Flush; dois salvamentos ao mesmo tempo com o mesmo nome: o índice único barra o segundo e a
    resposta é a mesma recusa (409), em vez de erro 500."""
    try:
        await session.flush()
    except IntegrityError as e:
        await session.rollback()
        if not is_unique_violation(e):
            raise
        raise repetido from e


# ─────────────────────────────────────────────────────────── categorias


@router_categorias.get("", response_model=list[CategoriaContaOut])
async def listar_categorias_conta(session: Sessao, _admin: Admin) -> list[CategoriaContaOut]:
    return [CategoriaContaOut.model_validate(c) for c in await regras.listar_categorias(session)]


@router_categorias.post("", response_model=CategoriaContaOut, status_code=status.HTTP_201_CREATED)
async def incluir_categoria_conta(
    body: CategoriaContaIn, session: Sessao, _admin: Admin
) -> CategoriaContaOut:
    nome = regras.nome_limpo(body.nome)
    await regras.conferir_nome_categoria(session, nome)
    c = ContaFinanceiraCategoria(nome=nome, funciona_como=body.funciona_como, ativa=body.ativa)
    session.add(c)
    await _gravar(session, regras.recusa("categoria_repetida", regras.MSG_CATEGORIA_REPETIDA, 409))
    await session.refresh(c)
    saida = CategoriaContaOut.model_validate(c)
    await session.commit()
    logger.info("conta_financeira_categoria_incluida", id=str(c.id))
    return saida


@router_categorias.patch("/{categoria_id}", response_model=CategoriaContaOut)
async def editar_categoria_conta(
    categoria_id: UUID, body: CategoriaContaPatch, session: Sessao, _admin: Admin
) -> CategoriaContaOut:
    c = await regras.obter_categoria(session, categoria_id, travar=True)
    mudou = body.model_dump(exclude_unset=True)
    if "nome" in mudou:
        nome = regras.nome_limpo(mudou["nome"])
        if nome != c.nome:
            await regras.conferir_nome_categoria(session, nome, menos=c.id)
            c.nome = nome
    if "funciona_como" in mudou:
        await regras.mudar_funciona_como(session, c, mudou["funciona_como"])
    if "ativa" in mudou and mudou["ativa"] != c.ativa:
        c.ativa = mudou["ativa"]
    await _gravar(session, regras.recusa("categoria_repetida", regras.MSG_CATEGORIA_REPETIDA, 409))
    await session.refresh(c)
    saida = CategoriaContaOut.model_validate(c)
    await session.commit()
    return saida


@router_categorias.delete("/{categoria_id}", status_code=status.HTTP_204_NO_CONTENT)
async def excluir_categoria_conta(categoria_id: UUID, session: Sessao, _admin: Admin) -> Response:
    await _remover_categoria(session, categoria_id)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _remover_categoria(session: AsyncSession, categoria_id: UUID) -> None:
    try:
        await regras.remover_categoria(session, categoria_id)
    except IntegrityError as e:
        # Alguém passou a usá-la entre a conta e o apagar: a FK (RESTRICT) segura.
        await session.rollback()
        bancos, contas = await regras.uso_da_categoria(session, categoria_id)
        raise regras.recusa("categoria_em_uso", regras.frase_em_uso(bancos, contas), 409) from e
    logger.info("conta_financeira_categoria_excluida", id=str(categoria_id))


@router_categorias.post("/excluir-varios")
async def excluir_varias_categorias_conta(body: LoteIn, session: Sessao, _admin: Admin) -> dict:
    """A lixeira (uma ou várias): a sem uso sai de vez; a usada é recusada com o motivo. Com
    `so_conferir`, a janela mostra antes o uso de cada uma ("em uso em 2 bancos")."""

    async def conferir_um(id_: str) -> str:
        c = await regras.obter_categoria(session, id_uuid(id_))
        return regras.detalhe_lote(*await regras.uso_da_categoria(session, c.id))

    async def fazer_um(id_: str) -> None:
        await _remover_categoria(session, id_uuid(id_))

    async def nomes(ids: list[str]) -> dict[str, str]:
        return await regras.nomes_para_lote(session, ContaFinanceiraCategoria, ids)

    return await responder_lote(
        body, fazer_um=fazer_um, conferir_um=conferir_um, nomes=nomes, sessao=session
    )


# ─────────────────────────────────────────────────────────── bancos


def _banco_out(b: ContaFinanceiraBanco, c: ContaFinanceiraCategoria) -> BancoCadastroOut:
    out = BancoCadastroOut.model_validate(b)
    out.categoria, out.funciona_como = c.nome, c.funciona_como
    return out


@router_bancos.get("", response_model=list[BancoCadastroOut])
async def listar_bancos_conta(session: Sessao, _admin: Admin) -> list[BancoCadastroOut]:
    return [_banco_out(b, c) for b, c in await regras.listar_bancos(session)]


@router_bancos.post("", response_model=BancoCadastroOut, status_code=status.HTTP_201_CREATED)
async def incluir_banco_conta(
    body: BancoCadastroIn, session: Sessao, _admin: Admin
) -> BancoCadastroOut:
    nome = regras.nome_limpo(body.nome)
    await regras.conferir_nome_banco(session, nome)
    categoria = await regras.categoria_do_banco(session, body.categoria_id)
    b = ContaFinanceiraBanco(nome=nome, categoria_id=categoria.id, ativo=body.ativo)
    session.add(b)
    await _gravar(session, regras.recusa("banco_repetido", regras.MSG_BANCO_REPETIDO, 409))
    await session.refresh(b)
    saida = _banco_out(b, categoria)
    await session.commit()
    logger.info("conta_financeira_banco_incluido", id=str(b.id))
    return saida


@router_bancos.patch("/{banco_id}", response_model=BancoCadastroOut)
async def editar_banco_conta(
    banco_id: UUID, body: BancoCadastroPatch, session: Sessao, _admin: Admin
) -> BancoCadastroOut:
    mudou = body.model_dump(exclude_unset=True)
    # As contas financeiras do banco antes do banco (a ordem de quem grava uma delas).
    await regras.travar_contas_do_banco(session, banco_id)
    b = await regras.obter_banco(session, banco_id, travar=True)
    renomeou = False
    if "nome" in mudou:
        nome = regras.nome_limpo(mudou["nome"])
        if nome != b.nome:
            await regras.conferir_nome_banco(session, nome, menos=b.id)
            b.nome = nome
            renomeou = True
    if "categoria_id" in mudou:
        categoria = await regras.mudar_categoria_do_banco(session, b, mudou["categoria_id"])
    else:
        categoria = await regras.obter_categoria(session, b.categoria_id)
    if "ativo" in mudou and mudou["ativo"] != b.ativo:
        b.ativo = mudou["ativo"]
    await _gravar(session, regras.recusa("banco_repetido", regras.MSG_BANCO_REPETIDO, 409))
    if renomeou:
        try:
            n = await regras.renomear_nas_contas(session, b)
        except IntegrityError as e:
            # A chave única das contas financeiras (empresa, banco, agência e conta).
            await session.rollback()
            raise regras.recusa(
                "banco_repetido_na_empresa", regras.MSG_RENOMEAR_REPETIDO, 409
            ) from e
        logger.info("conta_financeira_banco_renomeado", id=str(b.id), contas=n)
    await session.refresh(b)
    saida = _banco_out(b, categoria)
    await session.commit()
    return saida


async def _remover_banco(session: AsyncSession, banco_id: UUID) -> None:
    try:
        await regras.remover_banco(session, banco_id)
    except IntegrityError as e:
        await session.rollback()
        n = await regras.uso_do_banco(session, banco_id)
        raise regras.recusa("banco_em_uso", regras.frase_em_uso(contas=n), 409) from e
    logger.info("conta_financeira_banco_excluido", id=str(banco_id))


@router_bancos.delete("/{banco_id}", status_code=status.HTTP_204_NO_CONTENT)
async def excluir_banco_conta(banco_id: UUID, session: Sessao, _admin: Admin) -> Response:
    await _remover_banco(session, banco_id)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router_bancos.post("/excluir-varios")
async def excluir_varios_bancos_conta(body: LoteIn, session: Sessao, _admin: Admin) -> dict:
    """A lixeira (um ou vários): o sem uso sai de vez; o usado é recusado com o motivo. Com
    `so_conferir`, a janela mostra antes o uso de cada um ("em uso em 4 contas financeiras")."""

    async def conferir_um(id_: str) -> str:
        b = await regras.obter_banco(session, id_uuid(id_))
        return regras.detalhe_lote(contas=await regras.uso_do_banco(session, b.id))

    async def fazer_um(id_: str) -> None:
        await _remover_banco(session, id_uuid(id_))

    async def nomes(ids: list[str]) -> dict[str, str]:
        return await regras.nomes_para_lote(session, ContaFinanceiraBanco, ids)

    return await responder_lote(
        body, fazer_um=fazer_um, conferir_um=conferir_um, nomes=nomes, sessao=session
    )
