"""M-869 (14/12/2026): o Fornecedor de cada Tag de envio (Cadastros › Estoque › Tag de envio).

O dono: "o fornecedor vai estar cadastrado no armazém". Armazém = tag de envio. O botão Financeiro
da Conferência (M-870) lê daqui o fornecedor de cada armazém, para gerar a conta a pagar dele.
Só os fornecedores de Cadastros › Financeiro › Fornecedor (`financeiro_agentes`, papel fornecedor).
M-1099 (18/12/2026): qualquer Parceiro de Cadastros › Financeiro › Parceiro (sem papel); a lista de
escolha traz só os ativos.

A tabela vem da migration 0646, no molde da Cidade (M-361, services/tag_cidade): as rotas conferem
`tabela_existe` antes de chamar as outras funções e, sem ela, trabalham como antes, sem fornecedor.
O fornecedor excluído do cadastro deixa a tag sem fornecedor (FK ON DELETE SET NULL).

M-1105 (Financeiro fase 3, 18/12/2026): a mesma linha guarda a "Empresa pagadora" da tag
(`company_id`, de Cadastros › Empresas; RESTRICT). A linha só sai com o parceiro E a empresa vazios.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import delete, func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Company
from app.models.financeiro_contas import FinanceiroAgente
from app.models.produto_cadastro import (
    CHAVE_TAG_ENVIO,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoTagFornecedor,
)

PAPEL = "fornecedor"
# M-1099 (18/12/2026): Fornecedor e Cliente viraram o Parceiro — qualquer parceiro vale (sem papel).
FORNECEDOR_INVALIDO = "Escolha um parceiro de Cadastros › Financeiro › Parceiro."


async def tabela_existe(session: AsyncSession) -> bool:
    """A 0646 já rodou neste banco?"""
    t = ProdutoTagFornecedor.__table__
    r = await session.execute(
        text("SELECT to_regclass(:nome) IS NOT NULL"), {"nome": f'"{t.schema}".{t.name}'}
    )
    return bool(r.scalar_one())


async def fornecedores(session: AsyncSession) -> dict[UUID, tuple[UUID, str]]:
    """{id da tag: (id do fornecedor, nome)}, só das tags com fornecedor."""
    q = select(
        ProdutoTagFornecedor.produto_cadastro_id, FinanceiroAgente.id, FinanceiroAgente.nome
    ).join(FinanceiroAgente, FinanceiroAgente.id == ProdutoTagFornecedor.fornecedor_id)
    return {tag: (fid, nome) for tag, fid, nome in (await session.execute(q)).tuples().all()}


async def empresas(session: AsyncSession) -> dict[UUID, tuple[UUID, str]]:
    """M-1105: {id da tag: (id da Empresa pagadora, apelido)}, só das tags com empresa."""
    q = select(ProdutoTagFornecedor.produto_cadastro_id, Company.id, Company.apelido).join(
        Company, Company.id == ProdutoTagFornecedor.company_id
    )
    return {tag: (cid, nome) for tag, cid, nome in (await session.execute(q)).tuples().all()}


async def fornecedor_de(session: AsyncSession, cadastro_id: UUID) -> UUID | None:
    """O fornecedor de uma tag (None sem fornecedor)."""
    linha = await session.get(ProdutoTagFornecedor, cadastro_id)
    return linha.fornecedor_id if linha is not None else None


async def empresa_de(session: AsyncSession, cadastro_id: UUID) -> UUID | None:
    """M-1105: a Empresa pagadora de uma tag (None sem empresa)."""
    linha = await session.get(ProdutoTagFornecedor, cadastro_id)
    return linha.company_id if linha is not None else None


async def nome_da_empresa(session: AsyncSession, company_id: UUID | None) -> str | None:
    if company_id is None:
        return None
    empresa = await session.get(Company, company_id)
    return empresa.apelido if empresa is not None else None


async def nome_de(session: AsyncSession, fornecedor_id: UUID | None) -> str | None:
    if fornecedor_id is None:
        return None
    agente = await session.get(FinanceiroAgente, fornecedor_id)
    return agente.nome if agente is not None else None


async def existe(session: AsyncSession, fornecedor_id: UUID) -> bool:
    """É um parceiro do cadastro Financeiro (M-1099: qualquer um, mesmo inativo)? A linha fica
    travada (FOR KEY SHARE) até o fim da gravação, como na Contas: a exclusão do cadastro ao mesmo
    tempo espera."""
    agente = await session.get(
        FinanceiroAgente, fornecedor_id, with_for_update={"read": True, "key_share": True}
    )
    return agente is not None


async def gravar(
    session: AsyncSession,
    cadastro_id: UUID,
    fornecedor_id: UUID | None,
    company_id: UUID | None = None,
) -> None:
    """Põe, troca ou (None) tira o fornecedor e (M-1105) a Empresa pagadora da tag, na transação de
    quem chama (sem commit). Grava os DOIS como vierem (quem chama manda o que fica); a linha só sai
    com os dois vazios."""
    if fornecedor_id is None and company_id is None:
        await session.execute(
            delete(ProdutoTagFornecedor).where(
                ProdutoTagFornecedor.produto_cadastro_id == cadastro_id
            )
        )
        return
    await session.execute(
        insert(ProdutoTagFornecedor)
        .values(produto_cadastro_id=cadastro_id, fornecedor_id=fornecedor_id, company_id=company_id)
        .on_conflict_do_update(
            index_elements=[ProdutoTagFornecedor.produto_cadastro_id],
            set_={
                "fornecedor_id": fornecedor_id,
                "company_id": company_id,
                "updated_at": func.now(),
            },
        )
    )


async def opcoes(session: AsyncSession) -> list[tuple[UUID, str]]:
    """Os parceiros ATIVOS do cadastro Financeiro, de A a Z (a lista do campo da tela; o da tag que
    ficou inativo continua na tag, a tela o mostra pelo nome)."""
    q = (
        select(FinanceiroAgente.id, FinanceiroAgente.nome)
        .where(FinanceiroAgente.ativo.is_(True))
        .order_by(func.lower(FinanceiroAgente.nome), FinanceiroAgente.id)
    )
    return [(i, n) for i, n in (await session.execute(q)).tuples().all()]


async def por_tag(session: AsyncSession) -> dict[str, tuple[UUID, str]]:
    """{nome da tag (".cd"): (id do fornecedor, nome)} das Tags de envio com fornecedor — para a
    Conferência (M-870). Sem a tabela no banco: {}."""
    if not await tabela_existe(session):
        return {}
    q = (
        select(ProdutoCadastro.nome, FinanceiroAgente.id, FinanceiroAgente.nome)
        .join(ProdutoCadastroTipo, ProdutoCadastroTipo.id == ProdutoCadastro.tipo_id)
        .join(ProdutoTagFornecedor, ProdutoTagFornecedor.produto_cadastro_id == ProdutoCadastro.id)
        .join(FinanceiroAgente, FinanceiroAgente.id == ProdutoTagFornecedor.fornecedor_id)
        .where(ProdutoCadastroTipo.chave == CHAVE_TAG_ENVIO)
    )
    return {
        (tag or "").strip().lower(): (fid, nome)
        for tag, fid, nome in (await session.execute(q)).tuples().all()
    }


async def empresas_por_tag(session: AsyncSession) -> dict[str, UUID]:
    """M-1107: {nome da tag (".cd"): a Empresa pagadora} das Tags de envio com empresa — a empresa
    da conta da Conferência. Sem a tabela no banco: {}."""
    if not await tabela_existe(session):
        return {}
    q = (
        select(ProdutoCadastro.nome, ProdutoTagFornecedor.company_id)
        .join(ProdutoCadastroTipo, ProdutoCadastroTipo.id == ProdutoCadastro.tipo_id)
        .join(ProdutoTagFornecedor, ProdutoTagFornecedor.produto_cadastro_id == ProdutoCadastro.id)
        .where(
            ProdutoCadastroTipo.chave == CHAVE_TAG_ENVIO,
            ProdutoTagFornecedor.company_id.is_not(None),
        )
    )
    return {
        (tag or "").strip().lower(): cid for tag, cid in (await session.execute(q)).tuples().all()
    }
