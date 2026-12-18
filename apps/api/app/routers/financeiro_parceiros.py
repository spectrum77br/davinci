"""M-1099 (Financeiro passo 3, 18/12/2026, prévias 189/190): Cadastros › Financeiro › Parceiro.

Fornecedor e Cliente viraram UM cadastro, o Parceiro (a mesma tabela `financeiro_agentes`, sem
separar pelo papel; a migration 0700 juntou os repetidos).

- GET    /api/financeiro/parceiros              → todos, A–Z, com o modelo (e a Categoria sugerida
                                                   dele, M-1100), a Empresa do grupo e as somas
                                                   A pagar (contas a pagar sem Pago) e A receber
                                                   (as contas a receber, todas até o passo 4).
                                                   `?ativos=1`: só os ativos (os seletores).
- POST   /api/financeiro/parceiros              → inclui (o papel fica vazio);
- PATCH  /api/financeiro/parceiros/{id}         → edita só o que veio;
- DELETE /api/financeiro/parceiros/{id}         → exclui o que não tem uso;
- POST   /api/financeiro/parceiros/excluir-varios → a lixeira (a peça da M-550).

As rotas antigas /api/financeiro/agentes/{papel} (routers/financeiro_agentes.py) ficam, sem prazo,
respondendo igual e sem filtrar pelo papel (a tela antiga aberta continua funcionando).

Quem: gravar só o administrador. Ler: quem vê Financeiro › Contas › Pagar OU › Receber (a janela da
conta). Chave PIX, Banco, Agência e Conta: só o administrador e quem vê a Pagar, nunca a IA do
Gerentão (para os demais, vazios; a Forma e o "com dados de pagamento" continuam).

Todos aceitam os dados de pagamento (o Cliente também: o Parceiro é um só). Nome e CPF/CNPJ não se
repetem na tabela. Inativo: some das listas de escolha (`?ativos=1` e as listas das outras telas);
o que já aponta para ele continua.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session, is_unique_violation
from app.deps.auth import require_active_user, require_admin
from app.models import User
from app.models.company import Company
from app.models.financeiro_contas import FinanceiroAgente, FinanceiroAgenteModelo
from app.schemas.financeiro_agentes import AgenteCreate, AgenteOut, AgentePatch
from app.services import contas_acesso
from app.services import financeiro_agentes as regras
from app.services.excluir_varios import LoteIn, id_uuid, responder_lote

router = APIRouter(prefix="/api/financeiro/parceiros", tags=["financeiro"])
Sessao = Annotated[AsyncSession, Depends(get_session)]
Admin = Annotated[User, Depends(require_admin)]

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
    # M-971: o modelo (M-1100: o Parceiro modelo).
    "modelo_id",
    # M-1099: a Empresa do grupo e o Ativo.
    "company_id",
    "ativo",
)
BANCARIOS = ("chave_pix", "banco", "agencia", "conta")


async def ve_parceiros(user: Annotated[User, Depends(require_active_user)]) -> User:
    """Ler: o administrador e quem vê a Pagar OU a Receber (a janela da conta lê esta lista)."""
    return contas_acesso.exigir_alguma(user, contas_acesso.CHAVES, "view")


Leitor = Annotated[User, Depends(ve_parceiros)]


def nao_encontrado() -> HTTPException:
    return regras.recusa("nao_encontrado", regras.MSG_NAO_ENCONTRADO, 404)


def saida(
    agente: FinanceiroAgente,
    quem: User,
    *,
    modelo: tuple[str | None, UUID | None] = (None, None),
    empresa: str | None = None,
    somas: tuple = (None, None),
) -> AgenteOut:
    """O parceiro como sai: o nome do modelo e a Categoria sugerida dele, a Empresa do grupo e as
    somas. Sem a Pagar (ou a IA): Chave PIX, Banco, Agência e Conta vazios."""
    out = AgenteOut.model_validate(agente)
    tem_modelo = agente.modelo_id is not None
    out.modelo_nome = modelo[0] if tem_modelo else None
    out.modelo_categoria_id = modelo[1] if tem_modelo else None
    out.empresa_nome = empresa if agente.company_id is not None else None
    out.a_pagar, out.a_receber = somas
    if not contas_acesso.ve_dados_bancarios(quem):
        out = out.model_copy(update=dict.fromkeys(BANCARIOS))
    return out


async def um(session: AsyncSession, agente: FinanceiroAgente, quem: User) -> AgenteOut:
    modelo = (None, None)
    if agente.modelo_id is not None:
        linha = (
            await session.execute(
                select(FinanceiroAgenteModelo.nome, FinanceiroAgenteModelo.categoria_id).where(
                    FinanceiroAgenteModelo.id == agente.modelo_id
                )
            )
        ).first()
        modelo = (linha[0], linha[1]) if linha else (None, None)
    empresa = None
    if agente.company_id is not None:
        empresa = await session.scalar(
            select(Company.apelido).where(Company.id == agente.company_id)
        )
    somas = (await regras.somas_em_aberto(session, [agente.id])).get(agente.id, (None, None))
    return saida(agente, quem, modelo=modelo, empresa=empresa, somas=somas)


async def listar_todos(session: AsyncSession, quem: User, *, ativos: bool) -> list[AgenteOut]:
    q = (
        select(
            FinanceiroAgente,
            FinanceiroAgenteModelo.nome,
            FinanceiroAgenteModelo.categoria_id,
            Company.apelido,
        )
        .outerjoin(FinanceiroAgenteModelo, FinanceiroAgenteModelo.id == FinanceiroAgente.modelo_id)
        .outerjoin(Company, Company.id == FinanceiroAgente.company_id)
        .order_by(func.lower(FinanceiroAgente.nome), FinanceiroAgente.id)
    )
    if ativos:
        q = q.where(FinanceiroAgente.ativo.is_(True))
    linhas = (await session.execute(q)).all()
    somas = await regras.somas_em_aberto(session)
    return [
        saida(a, quem, modelo=(nome, cat), empresa=emp, somas=somas.get(a.id, (None, None)))
        for a, nome, cat, emp in linhas
    ]


async def gravar(session: AsyncSession, agente: FinanceiroAgente, quem: User) -> AgenteOut:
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
            "Já existe um parceiro com este nome ou CPF / CNPJ. Atualize e confira.",
            409,
        ) from e
    await session.refresh(agente)
    resposta = await um(session, agente, quem)
    await session.commit()
    return resposta


async def incluir_um(
    session: AsyncSession, body: AgenteCreate, quem: User, *, papel: str | None
) -> AgenteOut:
    dados = regras.conferir(body.model_dump(), set(body.model_fields_set))
    await regras.conferir_repetidos(session, dados["nome"], dados["documento"], None)
    await regras.conferir_modelo(session, dados.get("modelo_id"))
    await regras.conferir_empresa(session, dados.get("company_id"))
    agente = FinanceiroAgente(papel=papel, **{c: dados.get(c) for c in CAMPOS})
    session.add(agente)
    return await gravar(session, agente, quem)


async def buscar(session: AsyncSession, id_: UUID, *, travar: bool = True) -> FinanceiroAgente:
    agente = await session.get(FinanceiroAgente, id_, with_for_update=travar or None)
    if agente is None:
        raise nao_encontrado()
    return agente


async def editar_um(session: AsyncSession, id_: UUID, body: AgentePatch, quem: User) -> AgenteOut:
    agente = await buscar(session, id_)
    mudou = body.model_dump(exclude_unset=True)
    juntos = {c: getattr(agente, c) for c in CAMPOS} | mudou
    dados = regras.conferir(juntos, set(mudou))
    await regras.conferir_repetidos(session, dados["nome"], dados["documento"], agente.id)
    if "modelo_id" in mudou and dados.get("modelo_id") != agente.modelo_id:
        await regras.conferir_modelo(session, dados.get("modelo_id"))
    if "company_id" in mudou and dados.get("company_id") != agente.company_id:
        await regras.conferir_empresa(session, dados.get("company_id"))
    for campo in CAMPOS:
        if getattr(agente, campo) != dados.get(campo):
            setattr(agente, campo, dados.get(campo))
    return await gravar(session, agente, quem)


async def remover(session: AsyncSession, id_: UUID) -> None:
    agente = await buscar(session, id_)
    usos = await regras.usos_por_tipo(session, agente.id)
    if any(usos):
        raise regras.recusa("em_uso", regras.frase_dos_usos(*usos), 409)
    await session.delete(agente)
    await session.commit()


async def excluir_lote(session: AsyncSession, body: LoteIn) -> dict:
    async def conferir_um(id_: str) -> str:
        agente = await session.get(FinanceiroAgente, id_uuid(id_))
        if agente is None:
            raise nao_encontrado()
        return regras.texto_dos_usos(*await regras.usos_por_tipo(session, agente.id))

    async def fazer_um(id_: str) -> None:
        await remover(session, id_uuid(id_))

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
            FinanceiroAgente.id.in_(list(uids))
        )
        return {uids[i]: n for i, n in (await session.execute(q)).all()}

    return await responder_lote(
        body, fazer_um=fazer_um, conferir_um=conferir_um, nomes=nomes, sessao=session
    )


@router.get("", response_model=list[AgenteOut])
async def listar_parceiros(
    session: Sessao,
    quem: Leitor,
    ativos: Annotated[bool, Query(description="Só os ativos (os seletores)")] = False,
) -> list[AgenteOut]:
    return await listar_todos(session, quem, ativos=ativos)


@router.post("", response_model=AgenteOut, status_code=status.HTTP_201_CREATED)
async def incluir_parceiro(body: AgenteCreate, session: Sessao, admin: Admin) -> AgenteOut:
    return await incluir_um(session, body, admin, papel=None)


@router.patch("/{id_}", response_model=AgenteOut)
async def editar_parceiro(id_: UUID, body: AgentePatch, session: Sessao, admin: Admin) -> AgenteOut:
    return await editar_um(session, id_, body, admin)


@router.delete("/{id_}", status_code=status.HTTP_204_NO_CONTENT)
async def excluir_parceiro(id_: UUID, session: Sessao, _admin: Admin) -> None:
    await remover(session, id_)


@router.post("/excluir-varios")
async def excluir_varios_parceiros(body: LoteIn, session: Sessao, _admin: Admin) -> dict:
    return await excluir_lote(session, body)
