"""M-1093 (Financeiro fase 2, 17/12/2026): as regras de Cadastros › Financeiro › Categoria.

- O grupo (`parent_id`) é outra categoria SEM grupo: um nível só. Nem ela mesma, nem uma categoria
  que já está dentro de outra; e a categoria que tem categorias dentro não entra em grupo nenhum.
  A conferência trava as linhas envolvidas (a categoria e o grupo) antes de contar: duas mudanças
  ao mesmo tempo não fazem dois níveis.
- Nome único dentro do mesmo grupo, sem diferenciar maiúscula (o índice único da migration 0699
  segura a corrida; a resposta é a mesma recusa, 409).
- Excluir só quando nada usa a categoria. Hoje a conta a pagar/receber ainda não tem categoria (a
  ligação é a fase 3): o que segura é o grupo com categorias dentro. O recusado vem com o motivo,
  e a tela oferece desativar.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.financeiro_contas import FinanceiroCategoria
from app.schemas.financeiro_categorias import CategoriaOut
from app.services.pedido_transicoes import chave_az

MSG_NAO_ENCONTRADA = "Categoria não encontrada."
MSG_REPETIDA = "Já existe uma categoria com este nome neste grupo."
MSG_GRUPO_NAO_ENCONTRADO = "Grupo não encontrado."
MSG_GRUPO_ELA_MESMA = "A categoria não pode ser o grupo dela mesma."
MSG_GRUPO_COM_GRUPO = "O grupo tem que ser uma categoria sem grupo."
TIPOS_ROTULO = {"despesa": "Despesa", "receita": "Receita", "fora_resultado": "Fora do resultado"}


def recusa(codigo: str, mensagem: str, status: int = 422) -> HTTPException:
    return HTTPException(status, detail={"code": codigo, "mensagem": mensagem})


def nao_encontrada() -> HTTPException:
    return recusa("categoria_nao_encontrada", MSG_NAO_ENCONTRADA, 404)


def repetida() -> HTTPException:
    return recusa("categoria_repetida", MSG_REPETIDA, 409)


def _categorias(n: int) -> str:
    return f"{n} categoria{'' if n == 1 else 's'}"


async def obter(
    session: AsyncSession, categoria_id: UUID, *, travar: bool = False
) -> FinanceiroCategoria:
    c = await session.get(FinanceiroCategoria, categoria_id, with_for_update=travar or None)
    if c is None:
        raise nao_encontrada()
    return c


async def filhas_de(session: AsyncSession, categoria_id: UUID) -> int:
    return int(
        await session.scalar(
            select(func.count())
            .select_from(FinanceiroCategoria)
            .where(FinanceiroCategoria.parent_id == categoria_id)
        )
        or 0
    )


async def conferir_grupo(
    session: AsyncSession, categoria: FinanceiroCategoria | None, parent_id: UUID | None
) -> FinanceiroCategoria | None:
    """O grupo escolhido vale? Devolve a categoria do grupo (travada) ou None (sem grupo).

    `categoria` = a que está sendo editada (None ao incluir); ela já vem travada pela rota."""
    if parent_id is None:
        return None
    if categoria is not None and parent_id == categoria.id:
        raise recusa("grupo_ela_mesma", MSG_GRUPO_ELA_MESMA)
    grupo = await session.get(FinanceiroCategoria, parent_id, with_for_update=True)
    if grupo is None:
        raise recusa("grupo_nao_encontrado", MSG_GRUPO_NAO_ENCONTRADO)
    if grupo.parent_id is not None:
        raise recusa("grupo_com_grupo", MSG_GRUPO_COM_GRUPO)
    if categoria is not None and (n := await filhas_de(session, categoria.id)):
        raise recusa(
            "categoria_com_filhas",
            f"Esta categoria é grupo de {_categorias(n)}; ela não entra em outro grupo.",
        )
    return grupo


async def ja_existe(
    session: AsyncSession, nome: str, parent_id: UUID | None, *, menos: UUID | None = None
) -> bool:
    q = select(FinanceiroCategoria.id).where(
        func.lower(FinanceiroCategoria.nome) == nome.lower(),
        FinanceiroCategoria.parent_id.is_(None)
        if parent_id is None
        else FinanceiroCategoria.parent_id == parent_id,
    )
    if menos is not None:
        q = q.where(FinanceiroCategoria.id != menos)
    return (await session.execute(q.limit(1))).scalar_one_or_none() is not None


async def uso(session: AsyncSession, categoria_id: UUID) -> int:
    """O que segura a categoria (0 = pode sair). Hoje: as categorias dentro dela (o grupo). A fase 3
    (a categoria na conta a pagar/receber) soma aqui as contas que a usam."""
    return await filhas_de(session, categoria_id)


def frase_em_uso(n: int) -> str:
    """A recusa do Excluir (a tela mostra e oferece desativar)."""
    return f"É grupo de {_categorias(n)}; tire-as do grupo antes ou desative."


def texto_de_uso(n: int) -> str:
    """O detalhe da janela da lixeira ("só conferir"): "grupo de 4 categorias" ou "sem uso"."""
    return f"grupo de {_categorias(n)}" if n else "sem uso"


async def listar(session: AsyncSession) -> list[CategoriaOut]:
    """Todas, em A–Z pelo nome (sem acento e sem maiúscula), com o nome do grupo e quantas
    categorias há dentro de cada uma. A tela agrupa pelo tipo."""
    linhas = (await session.scalars(select(FinanceiroCategoria))).all()
    por_id = {c.id: c for c in linhas}
    filhas: dict[UUID, int] = {}
    for c in linhas:
        if c.parent_id is not None:
            filhas[c.parent_id] = filhas.get(c.parent_id, 0) + 1
    saida = [
        saida_de(c, por_id[p].nome if (p := c.parent_id) in por_id else None, filhas.get(c.id, 0))
        for c in linhas
    ]
    # O mesmo nome em grupos diferentes ("Frete" e "FRETE"): a sem grupo primeiro.
    saida.sort(key=lambda c: (chave_az(c.nome), c.grupo is not None, chave_az(c.grupo), str(c.id)))
    return saida


def saida_de(c: FinanceiroCategoria, grupo: str | None, filhas: int) -> CategoriaOut:
    out = CategoriaOut.model_validate(c)
    out.grupo = grupo
    out.filhas = filhas
    return out


async def uma(session: AsyncSession, c: FinanceiroCategoria) -> CategoriaOut:
    grupo = None
    if c.parent_id is not None:
        grupo = await session.scalar(
            select(FinanceiroCategoria.nome).where(FinanceiroCategoria.id == c.parent_id)
        )
    return saida_de(c, grupo, await filhas_de(session, c.id))
