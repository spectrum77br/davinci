"""M-726 (Prévia 137, 10/12/2026): Cadastros › Financeiro › Fornecedor e Cliente.

/api/financeiro/agentes/fornecedor e /api/financeiro/agentes/cliente: os dois cadastros são iguais
(uma tabela, `financeiro_agentes`, separada pelo papel).

Permissão: só administrador — ver, incluir, editar e excluir (decisão do Eduardo, 10/12/2026: os
valores e os documentos dos fornecedores e clientes são do Financeiro, como a Contas). Antes, ver
era a permissão dos outros Cadastros (`cadastro_produtos`).

M-747 (Prévia 142, Parte B, 11/12/2026): o Fornecedor tem os dados de pagamento (Forma, Chave PIX,
Banco, Agência, Conta), opcionais; a resposta traz `com_dados_de_pagamento` (a regra que a conta a
pagar de reembolso usa, M-750).

A lixeira (POST …/excluir-varios, a peça da M-550) tira cada um pela exclusão de um só: o
que está em uso é recusado com o motivo ("em uso em 3 contas"). M-728: também o marcado numa tarefa
da Contas › Gerente ("em uso em 1 tarefa da Contas › Gerente").

M-971 (Prévia 171, 16/12/2026): cada um tem o seu modelo (Cliente modelo / Fornecedor modelo, o
cadastro de routers/financeiro_agente_modelos.py), opcional e do MESMO papel: `modelo_id` entra e
sai; a resposta traz também `modelo_nome` (a lista, num join só).
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session, is_unique_violation
from app.deps.auth import require_active_user, require_admin
from app.models import User
from app.models.financeiro_contas import FinanceiroAgente, FinanceiroAgenteModelo
from app.schemas.financeiro_agentes import AgenteCreate, AgenteOut, AgentePatch, Papel
from app.services import contas_acesso
from app.services import financeiro_agentes as regras
from app.services.excluir_varios import LoteIn, id_uuid, responder_lote

router = APIRouter(prefix="/api/financeiro/agentes", tags=["financeiro"])
Sessao = Annotated[AsyncSession, Depends(get_session)]

CAMPOS = (
    "nome",
    "tipo_pessoa",
    "documento",
    "inscricao_estadual",
    "endereco",
    "email",
    "telefone",
    "contato",
    *regras.CAMPOS_PAGAMENTO,
    # M-971: o Cliente modelo / Fornecedor modelo.
    "modelo_id",
)


def _pagamento_so_do_fornecedor(papel: str, mandou: dict) -> None:
    """M-747: os dados de pagamento são do Fornecedor (quem recebe conta a pagar). No Cliente a
    janela não os tem; mandar algum é recusado, sem gravar."""
    if papel != "fornecedor" and any(mandou.get(c) for c in regras.CAMPOS_PAGAMENTO):
        raise regras.recusa("pagamento_so_fornecedor", "Dados de pagamento são só do Fornecedor.")


def _nao_encontrado(papel: str) -> HTTPException:
    quem = regras.NOME_DO_PAPEL[papel].capitalize()
    return regras.recusa("nao_encontrado", f"{quem} não encontrado.", 404)


def _out(agente: FinanceiroAgente, quem: User, modelo_nome: str | None = None) -> AgenteOut:
    """15/12/2026: a IA do Gerentão vê o cadastro e se ele tem os dados de pagamento, não quais.
    M-971: `modelo_nome` = o nome do modelo (`modelo_id`), lido por quem chama."""
    saida = AgenteOut.model_validate(agente)
    saida.modelo_nome = modelo_nome if agente.modelo_id is not None else None
    if quem.e_gerente_openbot:
        saida = saida.model_copy(update=dict.fromkeys(("chave_pix", "banco", "agencia", "conta")))
    return saida


async def _salvar(session: AsyncSession, agente: FinanceiroAgente, quem: User) -> AgenteOut:
    try:
        await session.flush()
    except IntegrityError as e:
        # Dois salvamentos ao mesmo tempo com o mesmo nome ou CPF / CNPJ: a conferência de antes
        # passou nos dois e o índice único barrou o segundo. A mesma recusa, em vez de erro 500.
        await session.rollback()
        if not is_unique_violation(e):
            raise
        raise regras.recusa(
            "repetido",
            "Já existe um cadastro com este nome ou CPF / CNPJ. Atualize e confira.",
            409,
        ) from e
    await session.refresh(agente)
    resposta = _out(agente, quem, await regras.nome_do_modelo(session, agente.modelo_id))
    await session.commit()
    return resposta


async def _ve_a_lista(papel: Papel, user: Annotated[User, Depends(require_active_user)]) -> User:
    """M-973 (16/12/2026): a janela de Incluir/editar conta lê esta lista. Além do administrador,
    quem VÊ a aba da Contas que lança para este cadastro (Fornecedor = Pagar, Cliente = Receber).
    Incluir, editar e excluir o cadastro continuam só do administrador."""
    return contas_acesso.exigir(user, contas_acesso.CHAVE_DO_PAPEL[papel], "view")


@router.get("/{papel}", response_model=list[AgenteOut])
async def listar(
    papel: Papel, session: Sessao, admin: Annotated[User, Depends(_ve_a_lista)]
) -> list[AgenteOut]:
    # M-971: o nome do modelo vem junto (um join, não uma consulta por linha).
    q = (
        select(FinanceiroAgente, FinanceiroAgenteModelo.nome)
        .outerjoin(FinanceiroAgenteModelo, FinanceiroAgenteModelo.id == FinanceiroAgente.modelo_id)
        .where(FinanceiroAgente.papel == papel)
        .order_by(func.lower(FinanceiroAgente.nome), FinanceiroAgente.id)
    )
    return [_out(a, admin, nome) for a, nome in (await session.execute(q)).all()]


@router.post("/{papel}", response_model=AgenteOut, status_code=status.HTTP_201_CREATED)
async def incluir(
    papel: Papel,
    body: AgenteCreate,
    session: Sessao,
    admin: Annotated[User, Depends(require_admin)],
) -> AgenteOut:
    _pagamento_so_do_fornecedor(papel, body.model_dump())
    dados = regras.conferir(body.model_dump(), set(body.model_fields_set))
    await regras.conferir_repetidos(session, papel, dados["nome"], dados["documento"], None)
    await regras.conferir_modelo(session, papel, dados.get("modelo_id"))
    agente = FinanceiroAgente(papel=papel, **{c: dados.get(c) for c in CAMPOS})
    session.add(agente)
    return await _salvar(session, agente, admin)


async def _buscar(session: AsyncSession, papel: str, id_: UUID) -> FinanceiroAgente:
    agente = await session.get(FinanceiroAgente, id_, with_for_update=True)
    if agente is None or agente.papel != papel:
        raise _nao_encontrado(papel)
    return agente


@router.patch("/{papel}/{id_}", response_model=AgenteOut)
async def editar(
    papel: Papel,
    id_: UUID,
    body: AgentePatch,
    session: Sessao,
    admin: Annotated[User, Depends(require_admin)],
) -> AgenteOut:
    agente = await _buscar(session, papel, id_)
    mudou = body.model_dump(exclude_unset=True)
    _pagamento_so_do_fornecedor(papel, mudou)
    juntos = {c: getattr(agente, c) for c in CAMPOS} | mudou
    dados = regras.conferir(juntos, set(mudou))
    await regras.conferir_repetidos(session, papel, dados["nome"], dados["documento"], agente.id)
    if "modelo_id" in mudou and dados.get("modelo_id") != agente.modelo_id:
        await regras.conferir_modelo(session, papel, dados.get("modelo_id"))
    for campo in CAMPOS:
        if getattr(agente, campo) != dados.get(campo):
            setattr(agente, campo, dados.get(campo))
    return await _salvar(session, agente, admin)


async def _remover(session: AsyncSession, papel: str, id_: UUID) -> None:
    agente = await _buscar(session, papel, id_)
    usos = await regras.usos_por_tipo(session, agente.id)
    if any(usos):
        raise regras.recusa("em_uso", regras.frase_dos_usos(*usos), 409)
    await session.delete(agente)
    await session.commit()


@router.delete("/{papel}/{id_}", status_code=status.HTTP_204_NO_CONTENT)
async def excluir(
    papel: Papel,
    id_: UUID,
    session: Sessao,
    _admin: Annotated[User, Depends(require_admin)],
) -> None:
    await _remover(session, papel, id_)


@router.post("/{papel}/excluir-varios")
async def excluir_varios(
    papel: Papel,
    body: LoteIn,
    session: Sessao,
    _admin: Annotated[User, Depends(require_admin)],
) -> dict:
    async def conferir_um(id_: str) -> str:
        agente = await session.get(FinanceiroAgente, id_uuid(id_))
        if agente is None or agente.papel != papel:
            raise _nao_encontrado(papel)
        return regras.texto_dos_usos(*await regras.usos_por_tipo(session, agente.id))

    async def fazer_um(id_: str) -> None:
        await _remover(session, papel, id_uuid(id_))

    async def nomes(ids: list[str]) -> dict[str, str]:
        uids = {}
        for i in ids:
            try:
                uids[UUID(i)] = i
            except ValueError:
                continue
        if not uids:
            return {}
        q = select(FinanceiroAgente.id, FinanceiroAgente.nome).where(
            FinanceiroAgente.id.in_(list(uids)), FinanceiroAgente.papel == papel
        )
        return {uids[i]: n for i, n in (await session.execute(q)).all()}

    return await responder_lote(
        body, fazer_um=fazer_um, conferir_um=conferir_um, nomes=nomes, sessao=session
    )
