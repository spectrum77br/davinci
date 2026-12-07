"""Cadastros › Banco: banco, agência e conta de cada empresa (M-439; a tabela é da M-438).

As recusas são frases prontas para a tela (`detail` em texto), sempre sem a agência e a conta.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import ColumnElement, func, select
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from app.db import is_unique_violation
from app.models import Banco, Company, FinanceiroConsorcio, StoreInfo
from app.services.pedido_transicoes import chave_az

TEXTOS = ("banco", "agencia", "conta")
LIMITE = 200  # letras em cada texto; a chave única não aceita texto enorme

MSG_EMPRESA = "Escolha uma empresa cadastrada"
MSG_VAZIO = "Preencha banco, agência e conta"
MSG_COMPRIDO = f"Banco, agência e conta: use até {LIMITE} letras em cada"
MSG_REPETIDO = "Esse banco já está cadastrado para essa empresa"
MSG_OUTRO_CNPJ = "Esse banco não é da empresa do CNPJ desta conta"
MSG_TROCA_CNPJ = "Tire o banco desta conta antes de trocar o CNPJ"


def ler_uuid(v: Any) -> UUID | None:
    try:
        return UUID(str(v))
    except ValueError:
        return None


def _texto(valor: Any) -> str:
    """Sem espaço nas pontas e sem o que o Postgres não grava (o \\x00 e o Unicode partido)."""
    if not isinstance(valor, str):
        return ""
    return valor.replace("\x00", "").encode("utf-8", "ignore").decode().strip()


def digitos_cnpj(cnpj: str | None) -> str:
    return re.sub(r"\D", "", cnpj or "")


async def listar(session: AsyncSession, *filtros: ColumnElement[bool]) -> list[tuple[Banco, str]]:
    """Cada banco com o apelido da empresa, A–Z por empresa e banco (empate: o mais antigo)."""
    linhas = await session.execute(
        select(Banco, Company.apelido)
        .join(Company, Company.id == Banco.company_id)
        .where(*filtros)
        .order_by(Banco.created_at, Banco.id)
    )
    return sorted(linhas.tuples(), key=lambda x: (chave_az(x[1]), chave_az(x[0].banco)))


async def bancos_do_cnpj(session: AsyncSession, cnpj: str | None) -> list[Banco]:
    """Os bancos que uma conta com este CNPJ pode usar: os da empresa com o mesmo CNPJ. Só os
    dígitos contam, dos dois lados; CNPJ sem dígito não tem banco."""
    digitos = digitos_cnpj(cnpj)
    if not digitos:
        return []
    da_empresa = func.regexp_replace(func.coalesce(Company.cnpj, ""), r"\D", "", "g") == digitos
    return [banco for banco, _ in await listar(session, da_empresa)]


async def nomes_das_contas(session: AsyncSession, store_ids: Sequence[UUID]) -> dict[UUID, str]:
    """{conta: nome do banco}, só das que têm."""
    linhas = await session.execute(
        select(StoreInfo.id, Banco.banco)
        .join(Banco, Banco.id == StoreInfo.banco_id)
        .where(StoreInfo.id.in_(store_ids))
    )
    return dict(linhas.tuples().all())


async def prender(session: AsyncSession, banco_id: UUID) -> Banco | None:
    """O banco escolhido (None = não existe). Até o commit ele não muda nem é excluído."""
    trava = {"read": True, "key_share": True}
    return await session.get(Banco, banco_id, with_for_update=trava)


async def conferir_conta(session: AsyncSession, row: StoreInfo, data: dict[str, Any]) -> None:
    """PATCH da conta: o banco tem de ser da empresa do CNPJ que fica gravado. Só confere quando o
    banco ou os números do CNPJ mudam."""
    banco_id = data.get("banco_id", row.banco_id)
    cnpj = data.get("cnpj", row.cnpj)
    trocou_banco = banco_id != row.banco_id
    if banco_id is None or not (trocou_banco or digitos_cnpj(cnpj) != digitos_cnpj(row.cnpj)):
        return
    if trocou_banco:
        await prender(session, banco_id)
    if all(b.id != banco_id for b in await bancos_do_cnpj(session, cnpj)):
        raise HTTPException(400, MSG_OUTRO_CNPJ if trocou_banco else MSG_TROCA_CNPJ)


async def obter(session: AsyncSession, banco_id: UUID) -> Banco:
    """Preso até o commit: nenhuma conta ou cota passa a usar o banco enquanto ele muda."""
    banco = await session.get(Banco, banco_id, with_for_update=True)
    if banco is None:
        raise HTTPException(404, "Banco não encontrado")
    return banco


async def _em_uso(
    session: AsyncSession, ligacao: InstrumentedAttribute[UUID | None], banco_id: UUID, nome: str
) -> str:
    """ "1 conta", "3 contas"; "" quando ninguém usa o banco."""
    n = await session.scalar(select(func.count()).where(ligacao == banco_id))
    return f"{n} {nome}{'s' if n > 1 else ''}" if n else ""


async def gravar(session: AsyncSession, banco: Banco, campos: dict[str, Any]) -> str:
    """Confere e grava o banco (novo ou não) com os campos mandados. Devolve o apelido da
    empresa."""
    empresa_id = ler_uuid(campos["company_id"]) if "company_id" in campos else banco.company_id
    # Presa até o commit: duas gravações iguais ao mesmo tempo não passam pela conferência do
    # repetido (a recusa da chave única escreveria a agência e a conta no log do banco de dados).
    apelido = await session.scalar(
        select(Company.apelido).where(Company.id == empresa_id).with_for_update(key_share=True)
    )
    if apelido is None:
        raise HTTPException(400, MSG_EMPRESA)
    textos = {campo: _texto(campos.get(campo, getattr(banco, campo))) for campo in TEXTOS}
    if not all(textos.values()):
        raise HTTPException(400, MSG_VAZIO)
    if max(map(len, textos.values())) > LIMITE:
        raise HTTPException(400, MSG_COMPRIDO)
    if banco.id and empresa_id != banco.company_id:
        contas = await _em_uso(session, StoreInfo.banco_id, banco.id, "conta")
        if contas:
            raise HTTPException(409, f"Banco em uso em {contas}; a empresa não pode mudar")
    repetido = select(Banco.id).where(
        Banco.company_id == empresa_id,
        Banco.id != banco.id,
        *(func.lower(func.btrim(getattr(Banco, c))) == func.lower(v) for c, v in textos.items()),
    )
    try:
        if await session.scalar(repetido):
            raise HTTPException(409, MSG_REPETIDO)
        for campo, valor in textos.items():
            setattr(banco, campo, valor)
        banco.company_id = empresa_id
        session.add(banco)
        await session.commit()
    except IntegrityError as e:
        await session.rollback()
        if is_unique_violation(e):
            raise HTTPException(409, MSG_REPETIDO) from None
        raise HTTPException(400, MSG_EMPRESA) from None
    except DBAPIError as e:  # o texto do erro vai para o log e levaria a agência e a conta
        e.hide_parameters = True
        raise
    return apelido


async def _onde_em_uso(session: AsyncSession, banco_id: UUID) -> str:
    """Onde o banco está em uso, como o 409 da exclusão conta: "2 contas e 1 cota do Consórcio"
    (as contas arquivadas também; a parte com zero sai); "" quando ninguém usa."""
    contas = await _em_uso(session, StoreInfo.banco_id, banco_id, "conta")
    cotas = await _em_uso(session, FinanceiroConsorcio.banco_id, banco_id, "cota")
    partes = [contas, f"{cotas} do Consórcio" if cotas else ""]
    return " e ".join(p for p in partes if p)


async def excluir(session: AsyncSession, banco_id: UUID) -> None:
    """A exclusão de UM banco (o DELETE e cada item do excluir vários da M-554): o commit é o
    último passo, e o RESTRICT das contas e das cotas segura o banco em uso."""
    await session.delete(await obter(session, banco_id))
    try:
        await session.commit()
    except IntegrityError:  # o RESTRICT das contas e das cotas (M-438)
        await session.rollback()
        onde = await _onde_em_uso(session, banco_id) or "outro cadastro"
        raise HTTPException(409, f"Banco em uso em {onde}; troque antes de excluir") from None


# ---------------------------------------------------------------- M-554: excluir vários

SEM_USO = "sem uso"


async def uso_para_excluir(session: AsyncSession, banco_id: UUID) -> str:
    """M-554: o detalhe da janela "Excluir selecionados": "em uso em 2 contas e 1 cota do
    Consórcio" (a contagem do 409, sem o "Banco" do começo) ou "sem uso". Só lê: nada sai, nada
    fica preso."""
    if await session.get(Banco, banco_id) is None:
        raise HTTPException(404, "Banco não encontrado")
    onde = await _onde_em_uso(session, banco_id)
    return f"em uso em {onde}" if onde else SEM_USO


async def nomes_para_lote(session: AsyncSession, ids: Sequence[str]) -> dict[str, str]:
    """M-554: "Itaú de alfa" (banco de empresa, como a pergunta da lixeira de hoje) de cada id que
    existe; nunca a agência nem a conta."""
    validos = {u: id_ for id_ in ids if (u := ler_uuid(id_)) is not None}
    if not validos:
        return {}
    linhas = await session.execute(
        select(Banco.id, Banco.banco, Company.apelido)
        .join(Company, Company.id == Banco.company_id)
        .where(Banco.id.in_(validos))
    )
    return {validos[i]: f"{banco} de {apelido}" for i, banco, apelido in linhas.tuples()}
