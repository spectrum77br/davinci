"""Cadastros › Usuários grupos (08/12/2026): os grupos de permissão.

Pedido do Marco (08/12/2026): as permissões saem das caixinhas por pessoa e passam a ser de
grupos; a pessoa entra em um ou mais (Cadastros › Usuários, na janela dela) e abre o que a soma
deles libera. As regras e o que fica gravado: services/acesso_grupos. Tudo aqui é só administrador.

- GET   /api/acesso/grupos: os grupos em A–Z, cada um com as telas (todas as de grupo, ligadas ou
  não), quantas liga e as pessoas dele; `telas` = as telas que um grupo pode ligar e
  `fora_dos_grupos` = as que não entram em grupo (as duas do e-mail).
- POST  /api/acesso/grupos: {nome, descricao?, permissoes?, copiar_de?}. `copiar_de` = o id de uma
  pessoa: o grupo nasce com as telas que ela abre hoje (ela NÃO entra no grupo por isso).
- PATCH /api/acesso/grupos/{id}: {nome?, descricao?, permissoes?}. Mudar as telas regrava as
  permissões de cada pessoa do grupo (a soma dos grupos dela); a resposta traz `mudancas`, o que
  cada uma ganhou e perdeu. Com `?so_conferir=true`, só devolve as `mudancas` (nada é gravado),
  para a tela avisar antes.
- As colunas das tabelas (09/12/2026): `colunas` no POST e no PATCH, só o que foge do padrão —
  {"contas": {"ocultas": ["password"], "sem_layout": true}}; o GET traz `tabelas` (as tabelas, a
  tela de cada uma e as colunas, com `servidor` nas que o servidor corta). Mudar as colunas ou as
  telas regrava `users.colunas_grupo` de cada pessoa do grupo (services/acesso_colunas).
- POST  /api/acesso/grupos/excluir-varios (a peça da M-550): os grupos marcados; o que ainda tem
  pessoas é recusado ("Tem 3 pessoas…"), os outros saem. Com `so_conferir`, só o uso de cada um.

O Histórico registra pelo gatilho do banco (o grupo, quem entrou e saiu e as permissões de cada
pessoa que mudou).
"""

from __future__ import annotations

import re
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session, is_unique_violation
from app.deps.auth import require_admin
from app.models import AcessoGrupo, AcessoGrupoMembro, User, UserRole
from app.models.acesso_grupo import DESCRICAO_MAX, NOME_MAX
from app.services import acesso_colunas
from app.services import acesso_grupos as svc
from app.services.excluir_varios import LoteIn, id_inteiro, responder_lote
from app.services.quem_fez import nome_do_usuario

router = APIRouter(prefix="/api/acesso/grupos", tags=["acesso_grupos"])

MSG_SEM_PESSOAS = "Sem pessoas"


def _erro(code: str, message: str, status_code: int = 400, **extra: Any) -> HTTPException:
    return HTTPException(status_code, detail={"code": code, "message": message, **extra})


class ColunasDaTabela(BaseModel):
    ocultas: list[str] = []
    sem_layout: bool = False


class GrupoIn(BaseModel):
    nome: str
    descricao: str | None = None
    permissoes: dict[str, dict[str, bool]] | None = None
    colunas: dict[str, ColunasDaTabela] | None = None
    copiar_de: UUID | None = None


class GrupoPatch(BaseModel):
    nome: str | None = None
    descricao: str | None = None
    permissoes: dict[str, dict[str, bool]] | None = None
    colunas: dict[str, ColunasDaTabela] | None = None


def _texto(valor: str | None, maximo: int, code: str, campo: str) -> str:
    texto = re.sub(r"\s+", " ", valor or "").strip()
    if len(texto) > maximo:
        raise _erro(code, f"{campo} com até {maximo} letras.")
    return texto


def _nome(valor: str | None) -> str:
    nome = _texto(valor, NOME_MAX, "nome_longo", "Nome")
    if not nome:
        raise _erro("nome_vazio", "Dê um nome ao grupo.")
    return nome


def _descricao(valor: str | None) -> str:
    return _texto(valor, DESCRICAO_MAX, "descricao_longa", "Descrição")


def _telas(permissoes: dict | None) -> dict:
    if sobra := svc.desconhecidas(permissoes):
        raise _erro("tela_desconhecida", f"Tela que não existe: {', '.join(sobra)}.")
    return svc.limpar(permissoes)


def _colunas(colunas: dict | None, permissoes: dict) -> dict:
    """As colunas como ficam gravadas (só das tabelas das telas que o grupo abre)."""
    if sobra := acesso_colunas.desconhecidas(colunas):
        raise _erro("coluna_desconhecida", f"Tabela ou coluna que não existe: {', '.join(sobra)}.")
    return acesso_colunas.limpar(colunas, permissoes)


def _pessoas(n: int) -> str:
    return "1 pessoa" if n == 1 else f"{n} pessoas"


def _saida(g: AcessoGrupo, pessoas: list[User]) -> dict:
    return {
        "id": g.id,
        "nome": g.nome,
        "descricao": g.descricao,
        # Todas as telas de grupo, ligadas ou não (a tela desenha as caixinhas direto).
        "permissoes": svc.soma([g.permissoes]),
        "telas": svc.telas_ligadas(g.permissoes),
        # Só o que foge do padrão: {tabela: {ocultas, sem_layout}} (services/acesso_colunas).
        "colunas": acesso_colunas.limpar(g.colunas, g.permissoes),
        "pessoas": [
            {"id": str(p.id), "nome": nome_do_usuario(p), "ativo": p.disabled_at is None}
            for p in pessoas
        ],
    }


async def _achar(session: AsyncSession, grupo_id: int) -> AcessoGrupo:
    # Fora do que cabe na coluna (INTEGER) não existe; sem isto o banco responderia com erro.
    dentro = 0 < grupo_id < 2**31
    g = await session.get(AcessoGrupo, grupo_id, populate_existing=True) if dentro else None
    if g is None:
        raise _erro(
            "grupo_nao_encontrado", "Grupo não encontrado: ele pode ter sido excluído.", 404
        )
    return g


def _repetido(nome: str) -> HTTPException:
    return _erro("grupo_repetido", f'Já existe o grupo "{nome}".', 409)


async def _nome_livre(session: AsyncSession, nome: str, menos: int | None = None) -> None:
    stmt = select(AcessoGrupo.id).where(func.lower(AcessoGrupo.nome) == nome.lower())
    if menos is not None:
        stmt = stmt.where(AcessoGrupo.id != menos)
    if (await session.execute(stmt)).first() is not None:
        raise _repetido(nome)


@router.get("")
async def listar(
    session: Annotated[AsyncSession, Depends(get_session)],
    _admin: Annotated[User, Depends(require_admin)],
) -> dict:
    grupos = (
        (
            await session.execute(
                select(AcessoGrupo).order_by(func.lower(AcessoGrupo.nome), AcessoGrupo.id)
            )
        )
        .scalars()
        .all()
    )
    pessoas = await svc.pessoas_dos_grupos(session, [g.id for g in grupos])
    return {
        "grupos": [_saida(g, pessoas[g.id]) for g in grupos],
        "telas": list(svc.TELAS),
        "fora_dos_grupos": list(svc.FORA_DOS_GRUPOS),
        # As tabelas com colunas que um grupo pode desligar (cada uma na tela que a abre).
        "tabelas": acesso_colunas.para_a_tela(),
    }


@router.post("", status_code=status.HTTP_201_CREATED)
async def criar(
    corpo: GrupoIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    _admin: Annotated[User, Depends(require_admin)],
) -> dict:
    nome = _nome(corpo.nome)
    descricao = _descricao(corpo.descricao)
    permissoes = _telas(corpo.permissoes)
    if corpo.copiar_de is not None:
        pessoa = await session.get(User, corpo.copiar_de)
        if pessoa is None:
            raise _erro("user_not_found", "Pessoa não encontrada para copiar as telas.", 404)
        if pessoa.role == UserRole.ADMIN:
            raise _erro(
                "copiar_de_admin",
                "Administrador abre tudo sem grupo: escolha outra pessoa para copiar.",
            )
        permissoes = svc.limpar(pessoa.permissions)
    await _nome_livre(session, nome)
    colunas = _colunas(corpo.model_dump()["colunas"], permissoes)
    g = AcessoGrupo(nome=nome, descricao=descricao, permissoes=permissoes, colunas=colunas)
    session.add(g)
    try:
        await session.commit()
    except IntegrityError as e:  # outra pessoa criou o mesmo nome no meio
        await session.rollback()
        if is_unique_violation(e):
            raise _repetido(nome) from e
        raise
    await session.refresh(g)
    return _saida(g, [])


@router.patch("/{grupo_id}")
async def alterar(
    grupo_id: int,
    corpo: GrupoPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    _admin: Annotated[User, Depends(require_admin)],
    so_conferir: bool = False,
) -> dict:
    g = await _achar(session, grupo_id)
    dados = corpo.model_dump(exclude_unset=True)
    mudancas: list[dict] = []
    # As colunas pedidas são conferidas antes de qualquer gravação (a recusa não deixa nada).
    if "colunas" in dados and (sobra := acesso_colunas.desconhecidas(dados["colunas"])):
        raise _erro("coluna_desconhecida", f"Tabela ou coluna que não existe: {', '.join(sobra)}.")
    if "permissoes" in dados:
        permissoes = _telas(dados["permissoes"])
        mudancas = await svc.mudancas_do_grupo(session, g, permissoes, gravar=not so_conferir)
        if so_conferir:
            await session.rollback()
            return {"mudancas": mudancas}
        g.permissoes = permissoes
    elif so_conferir:
        return {"mudancas": []}
    if "permissoes" in dados or "colunas" in dados:
        # As colunas seguem as telas: a tabela de uma tela que o grupo deixou de abrir sai junto.
        # M-996 (17/12/2026): sem "colunas" no pedido, as GUARDADAS só passam pelo limpar (que
        # descarta a coluna que não existe mais, como a "bling_store_id" de Contas), sem a recusa
        # de coluna desconhecida: o que ficou guardado de antes não pode travar o grupo.
        if "colunas" in dados:
            colunas = _colunas(dados["colunas"], g.permissoes)
        else:
            colunas = acesso_colunas.limpar(g.colunas, g.permissoes)
        await svc.regravar_colunas_do_grupo(session, g, g.permissoes, colunas)
        g.colunas = colunas
    if "nome" in dados:
        nome = _nome(dados["nome"])
        if nome.lower() != g.nome.lower():
            await _nome_livre(session, nome, menos=g.id)
        g.nome = nome
    if "descricao" in dados:
        g.descricao = _descricao(dados["descricao"])
    nome_novo = g.nome
    try:
        await session.commit()
    except IntegrityError as e:
        await session.rollback()
        if is_unique_violation(e):
            raise _repetido(nome_novo) from e
        raise
    await session.refresh(g)
    pessoas = (await svc.pessoas_dos_grupos(session, [g.id]))[g.id]
    return {**_saida(g, pessoas), "mudancas": mudancas}


async def _quantas(session: AsyncSession, grupo_id: int) -> int:
    return int(
        (
            await session.execute(
                select(func.count())
                .select_from(AcessoGrupoMembro)
                .where(AcessoGrupoMembro.grupo_id == grupo_id)
            )
        ).scalar_one()
    )


@router.post("/excluir-varios")
async def excluir_varios(
    body: LoteIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    _admin: Annotated[User, Depends(require_admin)],
) -> dict:
    """Excluir os grupos marcados. O grupo que ainda tem pessoas não sai: tirá-las é em Cadastros ›
    Usuários (Editar), onde a tela mostra o que cada uma perde."""

    async def conferir_um(id_: str) -> str:
        g = await _achar(session, id_inteiro(id_))
        n = await _quantas(session, g.id)
        return _pessoas(n) if n else MSG_SEM_PESSOAS

    async def fazer_um(id_: str) -> None:
        g = await _achar(session, id_inteiro(id_))
        if n := await _quantas(session, g.id):
            raise _erro(
                "grupo_com_pessoas",
                f"Tem {_pessoas(n)}: tire do grupo antes (Cadastros › Usuários, clique na pessoa).",
                409,
                pessoas=n,
            )
        await session.delete(g)
        await session.flush()  # o commit é da peça, depois de cada grupo que passou

    async def nomes(ids: list[str]) -> dict[str, str]:
        numeros = [int(i) for i in ids if i.strip().isdigit()]
        if not numeros:
            return {}
        linhas = await session.execute(
            select(AcessoGrupo.id, AcessoGrupo.nome).where(AcessoGrupo.id.in_(numeros))
        )
        return {str(i): n for i, n in linhas.all()}

    return await responder_lote(
        body, fazer_um=fazer_um, conferir_um=conferir_um, sessao=session, nomes=nomes
    )
