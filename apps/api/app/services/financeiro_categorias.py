"""M-1093 (Financeiro fase 2, 17/12/2026): as regras de Cadastros › Financeiro › Categoria.

- O grupo (`parent_id`) é outra categoria SEM grupo: um nível só. Nem ela mesma, nem uma categoria
  que já está dentro de outra; e a categoria que tem categorias dentro não entra em grupo nenhum.
  A conferência trava as linhas envolvidas (a categoria e o grupo) antes de contar: duas mudanças
  ao mesmo tempo não fazem dois níveis.
- Nome único dentro do mesmo grupo, sem diferenciar maiúscula (o índice único da migration 0699
  segura a corrida; a resposta é a mesma recusa, 409).
- Excluir só quando nada usa a categoria: o grupo com categorias dentro segura. O recusado vem com
  o motivo, e a tela oferece desativar.
- M-1100 (Financeiro passo 3, 18/12/2026): a Categoria sugerida de um Parceiro modelo também
  segura (a FK é RESTRICT): conta como "em uso" (só desativar).
- M-1101 (Financeiro passo 3, 18/12/2026): a categoria de uma conta a pagar/receber também segura
  (FK RESTRICT): "em uso em N contas a pagar/receber" (só desativar).
- M-1105 (Financeiro fase 3, 18/12/2026): a categoria de uma Regra de lançamento (a de pagar ou a
  de receber) também segura (FK RESTRICT): "em N regras de lançamento" (só desativar).
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.financeiro_contas import FinanceiroAgenteModelo, FinanceiroCategoria
from app.models.financeiro_juncoes import FinanceiroJuncao
from app.schemas.financeiro_categorias import CategoriaOut
from app.services.financeiro_contas import contas_da_categoria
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


@dataclass(frozen=True)
class Uso:
    """O que segura a categoria: as categorias dentro dela (o grupo), os Parceiros modelo que a têm
    como Categoria sugerida (M-1100), as contas a pagar/receber com ela (M-1101) e as Regras de
    lançamento com ela (M-1105). Falso = pode sair."""

    filhas: int = 0
    modelos: int = 0
    contas: int = 0
    juncoes: int = 0

    def __bool__(self) -> bool:
        return bool(self.filhas or self.modelos or self.contas or self.juncoes)


def _modelos(n: int) -> str:
    return f"{n} parceiro{'' if n == 1 else 's'} modelo"


def _contas(n: int) -> str:
    return f"{n} conta{'' if n == 1 else 's'} a pagar/receber"


def _juncoes(n: int) -> str:
    return f"{n} regra{'' if n == 1 else 's'} de lançamento"


def _juntar(partes: list[str]) -> str:
    if len(partes) <= 1:
        return "".join(partes)
    return f"{', '.join(partes[:-1])} e {partes[-1]}"


async def modelos_de(session: AsyncSession, categoria_id: UUID) -> int:
    return int(
        await session.scalar(
            select(func.count())
            .select_from(FinanceiroAgenteModelo)
            .where(FinanceiroAgenteModelo.categoria_id == categoria_id)
        )
        or 0
    )


async def juncoes_de(session: AsyncSession, categoria_id: UUID) -> int:
    """M-1105: em quantas Regras de lançamento a categoria está (a de pagar ou a de receber)."""
    from app.services.financeiro_juncoes import tabela_existe

    if not await tabela_existe(session):
        return 0
    return int(
        await session.scalar(
            select(func.count())
            .select_from(FinanceiroJuncao)
            .where(
                (FinanceiroJuncao.categoria_id == categoria_id)
                | (FinanceiroJuncao.categoria_receber_id == categoria_id)
            )
        )
        or 0
    )


async def uso(session: AsyncSession, categoria_id: UUID) -> Uso:
    """O que segura a categoria (falso = pode sair): as categorias dentro dela (o grupo), desde a
    M-1100 os Parceiros modelo com ela de Categoria sugerida, desde a M-1101 as contas a
    pagar/receber com ela e, desde a M-1105, as Regras de lançamento com ela."""
    return Uso(
        await filhas_de(session, categoria_id),
        await modelos_de(session, categoria_id),
        await contas_da_categoria(session, categoria_id),
        await juncoes_de(session, categoria_id),
    )


def frase_em_uso(u: Uso) -> str:
    """A recusa do Excluir (a tela mostra e oferece desativar)."""
    if u.contas or u.juncoes:
        # M-1101: a conta a pagar/receber não troca de categoria por aqui: só desativar. M-1105: a
        # Regra de lançamento também não.
        partes = []
        if u.filhas:
            partes.append(f"é grupo de {_categorias(u.filhas)}")
        if u.modelos:
            partes.append(f"é a Categoria sugerida de {_modelos(u.modelos)}")
        em = [_contas(u.contas)] if u.contas else []
        if u.juncoes:
            em.append(_juncoes(u.juncoes))
        partes.append("está em " + " e em ".join(em))
        texto = _juntar(partes)
        return f"{texto[:1].upper()}{texto[1:]}; desative em vez de excluir."
    if not u.modelos:
        return f"É grupo de {_categorias(max(u.filhas, 1))}; tire-as do grupo antes ou desative."
    sugerida = f"Categoria sugerida de {_modelos(u.modelos)}"
    if not u.filhas:
        return f"É a {sugerida}; troque a categoria do modelo antes ou desative."
    return (
        f"É grupo de {_categorias(u.filhas)} e {sugerida}; tire-as do grupo e troque a categoria"
        " do modelo antes, ou desative."
    )


def texto_de_uso(u: Uso) -> str:
    """O detalhe da janela da lixeira ("só conferir"): "grupo de 4 categorias", "categoria sugerida
    de 1 parceiro modelo", "em 3 contas a pagar/receber" (juntos com " · ") ou "sem uso"."""
    partes = []
    if u.filhas:
        partes.append(f"grupo de {_categorias(u.filhas)}")
    if u.modelos:
        partes.append(f"categoria sugerida de {_modelos(u.modelos)}")
    if u.contas:
        partes.append(f"em {_contas(u.contas)}")
    if u.juncoes:
        partes.append(f"em {_juncoes(u.juncoes)}")
    return " · ".join(partes) or "sem uso"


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
