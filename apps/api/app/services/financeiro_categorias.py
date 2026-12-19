"""M-1093 (Financeiro fase 2, 17/12/2026): as regras de Cadastros › Financeiro › Categoria.

- M-1115 (19/12/2026): o Grupo e o Tipo são cadastros próprios (services/financeiro_categoria_
  cadastros): `grupo_id` (opcional) e `tipo_id` (obrigatório). O escolhido agora tem que estar
  ativo (o que a categoria já tem continua valendo, mesmo inativo). A conferência trava a linha do
  grupo/tipo (FOR KEY SHARE) até o fim da gravação: a exclusão dele ao mesmo tempo espera.
- Até a tela nova (M-1116), a tela de antes manda o `parent_id` (uma categoria) e o `tipo` da lista
  fixa: o grupo é o do mesmo nome da categoria escolhida (criado se faltar) e o tipo, o do mesmo
  "Aparece em" (o que a categoria já tem, se bater; senão o primeiro ativo). E a saída continua
  com os campos de antes (`parent_id`, `tipo`, `filhas`), tirados do grupo e do tipo.
- Nome único dentro do mesmo grupo, sem diferenciar maiúscula (o índice único segura a corrida; a
  resposta é a mesma recusa, 409).
- Excluir só quando nada usa a categoria. O recusado vem com o motivo, e a tela oferece desativar.
  Desde a M-1115, ser "grupo" não segura mais: o grupo é outro cadastro.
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
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.financeiro_contas import (
    TIPO_ANTIGO,
    FinanceiroAgenteModelo,
    FinanceiroCategoria,
    FinanceiroCategoriaGrupo,
    FinanceiroCategoriaTipo,
)
from app.models.financeiro_juncoes import FinanceiroJuncao
from app.schemas.financeiro_categorias import CategoriaOut
from app.services.financeiro_contas import contas_da_categoria
from app.services.pedido_transicoes import chave_az

MSG_NAO_ENCONTRADA = "Categoria não encontrada."
MSG_REPETIDA = "Já existe uma categoria com este nome neste grupo."
MSG_GRUPO_NAO_ENCONTRADO = "Grupo não encontrado."
MSG_GRUPO_INATIVO = "Este grupo está inativo: escolha outro."
MSG_GRUPO_ELA_MESMA = "A categoria não pode ser o grupo dela mesma."
MSG_TIPO_NAO_ENCONTRADO = "Tipo não encontrado."
MSG_TIPO_INATIVO = "Este tipo está inativo: escolha outro."
# O "Aparece em" de cada tipo da lista fixa de antes (o contrário de TIPO_ANTIGO).
APARECE_DO_ANTIGO = {antigo: aparece for aparece, antigo in TIPO_ANTIGO.items()}
_TRAVA_LEVE = {"read": True, "key_share": True}


def recusa(codigo: str, mensagem: str, status: int = 422) -> HTTPException:
    return HTTPException(status, detail={"code": codigo, "mensagem": mensagem})


def nao_encontrada() -> HTTPException:
    return recusa("categoria_nao_encontrada", MSG_NAO_ENCONTRADA, 404)


def repetida() -> HTTPException:
    return recusa("categoria_repetida", MSG_REPETIDA, 409)


async def obter(
    session: AsyncSession, categoria_id: UUID, *, travar: bool = False
) -> FinanceiroCategoria:
    c = await session.get(FinanceiroCategoria, categoria_id, with_for_update=travar or None)
    if c is None:
        raise nao_encontrada()
    return c


async def conferir_grupo(
    session: AsyncSession, grupo_id: UUID | None, *, atual: UUID | None = None
) -> None:
    """O grupo escolhido existe e está ativo (o que a categoria já tem, `atual`, vale inativo)."""
    if grupo_id is None:
        return
    g = await session.get(FinanceiroCategoriaGrupo, grupo_id, with_for_update=_TRAVA_LEVE)
    if g is None:
        raise recusa("grupo_nao_encontrado", MSG_GRUPO_NAO_ENCONTRADO)
    if not g.ativo and grupo_id != atual:
        raise recusa("grupo_inativo", MSG_GRUPO_INATIVO)


async def conferir_tipo(session: AsyncSession, tipo_id: UUID, *, atual: UUID | None = None) -> None:
    """O tipo escolhido existe e está ativo (o que a categoria já tem, `atual`, vale inativo)."""
    t = await session.get(FinanceiroCategoriaTipo, tipo_id, with_for_update=_TRAVA_LEVE)
    if t is None:
        raise recusa("tipo_nao_encontrado", MSG_TIPO_NAO_ENCONTRADO)
    if not t.ativo and tipo_id != atual:
        raise recusa("tipo_inativo", MSG_TIPO_INATIVO)


async def grupo_da_categoria_pai(
    session: AsyncSession, parent_id: UUID | None, *, categoria_id: UUID | None = None
) -> UUID | None:
    """A tela de antes escolhe uma categoria como grupo: o grupo é o do MESMO nome (sem diferenciar
    maiúscula), criado (ativo) se ainda não houver."""
    if parent_id is None:
        return None
    if parent_id == categoria_id:
        raise recusa("grupo_ela_mesma", MSG_GRUPO_ELA_MESMA)
    pai = await session.get(FinanceiroCategoria, parent_id)
    if pai is None:
        raise recusa("grupo_nao_encontrado", MSG_GRUPO_NAO_ENCONTRADO)
    q = select(FinanceiroCategoriaGrupo.id).where(
        func.lower(FinanceiroCategoriaGrupo.nome) == pai.nome.lower()
    )
    achado = await session.scalar(q)
    if achado is not None:
        return achado
    g = FinanceiroCategoriaGrupo(nome=pai.nome)
    try:
        async with session.begin_nested():
            session.add(g)
            await session.flush()
    except IntegrityError:
        # Outro salvamento criou o mesmo grupo agora: vale o dele.
        achado = await session.scalar(q)
        if achado is None:
            raise
        return achado
    return g.id


async def tipo_do_antigo(session: AsyncSession, antigo: str, *, atual: UUID | None = None) -> UUID:
    """A tela de antes manda 'despesa' | 'receita' | 'fora_resultado': o tipo do mesmo "Aparece em"
    (só Pagar, só Receber, os dois). Fica o que a categoria já tem, se bater; senão o primeiro
    ativo (o mais antigo)."""
    aparece = APARECE_DO_ANTIGO[antigo]
    if atual is not None:
        t = await session.get(FinanceiroCategoriaTipo, atual)
        if t is not None and t.aparece_em == aparece:
            return atual
    achado = await session.scalar(
        select(FinanceiroCategoriaTipo.id)
        .where(FinanceiroCategoriaTipo.aparece_em == aparece)
        .order_by(
            FinanceiroCategoriaTipo.ativo.desc(),
            FinanceiroCategoriaTipo.created_at,
            FinanceiroCategoriaTipo.nome,
        )
        .limit(1)
    )
    if achado is None:
        raise recusa("tipo_nao_encontrado", MSG_TIPO_NAO_ENCONTRADO)
    return achado


async def ja_existe(
    session: AsyncSession, nome: str, grupo_id: UUID | None, *, menos: UUID | None = None
) -> bool:
    q = select(FinanceiroCategoria.id).where(
        func.lower(FinanceiroCategoria.nome) == nome.lower(),
        FinanceiroCategoria.grupo_id.is_(None)
        if grupo_id is None
        else FinanceiroCategoria.grupo_id == grupo_id,
    )
    if menos is not None:
        q = q.where(FinanceiroCategoria.id != menos)
    return (await session.execute(q.limit(1))).scalar_one_or_none() is not None


@dataclass(frozen=True)
class Uso:
    """O que segura a categoria: os Parceiros modelo que a têm como Categoria sugerida (M-1100), as
    contas a pagar/receber com ela (M-1101) e as Regras de lançamento com ela (M-1105). Falso = pode
    sair. (Até a M-1115 o grupo com categorias dentro também segurava: o grupo virou cadastro.)"""

    modelos: int = 0
    contas: int = 0
    juncoes: int = 0

    def __bool__(self) -> bool:
        return bool(self.modelos or self.contas or self.juncoes)


# M-1117 (19/12/2026): o Parceiro modelo virou, na tela, a "categoria de parceiro"; e a Categoria
# sugerida dele, a "Categoria de contas sugerida" (para não confundir as duas categorias).
def _modelos(n: int) -> str:
    return f"{n} categoria{'' if n == 1 else 's'} de parceiro"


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
    """O que segura a categoria (falso = pode sair): desde a M-1100 os Parceiros modelo com ela de
    Categoria sugerida, desde a M-1101 as contas a pagar/receber com ela e, desde a M-1105, as
    Regras de lançamento com ela."""
    return Uso(
        await modelos_de(session, categoria_id),
        await contas_da_categoria(session, categoria_id),
        await juncoes_de(session, categoria_id),
    )


def frase_em_uso(u: Uso) -> str:
    """A recusa do Excluir (a tela mostra e oferece desativar)."""
    sugerida = f"Categoria de contas sugerida de {_modelos(u.modelos)}"
    if u.contas or u.juncoes:
        # M-1101: a conta a pagar/receber não troca de categoria por aqui: só desativar. M-1105: a
        # Regra de lançamento também não.
        partes = [f"é a {sugerida}"] if u.modelos else []
        em = [_contas(u.contas)] if u.contas else []
        if u.juncoes:
            em.append(_juncoes(u.juncoes))
        partes.append("está em " + " e em ".join(em))
        texto = _juntar(partes)
        return f"{texto[:1].upper()}{texto[1:]}; desative em vez de excluir."
    dela = "dela" if u.modelos == 1 else "delas"
    return f"É a {sugerida}; troque a categoria de contas sugerida {dela} antes ou desative."


def texto_de_uso(u: Uso) -> str:
    """O detalhe da janela da lixeira ("só conferir"): "categoria de contas sugerida de 1
    categoria de parceiro",
    "em 3 contas a pagar/receber" (juntos com " · ") ou "sem uso"."""
    partes = []
    if u.modelos:
        partes.append(f"categoria de contas sugerida de {_modelos(u.modelos)}")
    if u.contas:
        partes.append(f"em {_contas(u.contas)}")
    if u.juncoes:
        partes.append(f"em {_juncoes(u.juncoes)}")
    return " · ".join(partes) or "sem uso"


# ------------------------------------------------------------------ a saída


def _saida(
    c: FinanceiroCategoria,
    grupo: FinanceiroCategoriaGrupo | None,
    tipo: FinanceiroCategoriaTipo,
    espelho: UUID | None,
    filhas: int,
) -> CategoriaOut:
    return CategoriaOut(
        id=c.id,
        nome=c.nome,
        grupo_id=c.grupo_id,
        grupo=grupo.nome if grupo is not None else None,
        tipo_id=c.tipo_id,
        tipo_nome=tipo.nome,
        aparece_em=tipo.aparece_em,
        efeito=tipo.efeito,
        ativa=c.ativa,
        bling_id=c.bling_id,
        created_at=c.created_at,
        updated_at=c.updated_at,
        parent_id=espelho,
        tipo=TIPO_ANTIGO[tipo.aparece_em],
        filhas=filhas,
    )


async def listar(session: AsyncSession) -> list[CategoriaOut]:
    """Todas, em A–Z pelo nome (sem acento e sem maiúscula), com o grupo e o tipo (e os campos de
    antes: a tela de antes agrupa pelo tipo e acha o grupo pelo `parent_id`)."""
    linhas = (await session.scalars(select(FinanceiroCategoria))).all()
    grupos = {g.id: g for g in (await session.scalars(select(FinanceiroCategoriaGrupo))).all()}
    tipos = {t.id: t for t in (await session.scalars(select(FinanceiroCategoriaTipo))).all()}
    # A categoria sem grupo com o nome do grupo ("o espelho" = a categoria-grupo de antes).
    sem_grupo = {c.nome.lower(): c.id for c in linhas if c.grupo_id is None}
    espelho = {gid: sem_grupo.get(g.nome.lower()) for gid, g in grupos.items()}
    por_grupo: dict[UUID, int] = {}
    for c in linhas:
        if c.grupo_id is not None:
            por_grupo[c.grupo_id] = por_grupo.get(c.grupo_id, 0) + 1
    filhas = {e: por_grupo.get(gid, 0) for gid, e in espelho.items() if e is not None}
    saida = [
        _saida(
            c,
            grupos.get(c.grupo_id) if c.grupo_id else None,
            tipos[c.tipo_id],
            espelho.get(c.grupo_id) if c.grupo_id else None,
            filhas.get(c.id, 0),
        )
        for c in linhas
    ]
    # O mesmo nome em grupos diferentes ("Frete" e "FRETE"): a sem grupo primeiro.
    saida.sort(key=lambda c: (chave_az(c.nome), c.grupo is not None, chave_az(c.grupo), str(c.id)))
    return saida


async def uma(session: AsyncSession, c: FinanceiroCategoria) -> CategoriaOut:
    grupo = await session.get(FinanceiroCategoriaGrupo, c.grupo_id) if c.grupo_id else None
    tipo = await session.get(FinanceiroCategoriaTipo, c.tipo_id)
    assert tipo is not None  # FK
    espelho = None
    if grupo is not None:
        espelho = await session.scalar(
            select(FinanceiroCategoria.id).where(
                FinanceiroCategoria.grupo_id.is_(None),
                func.lower(FinanceiroCategoria.nome) == grupo.nome.lower(),
            )
        )
    filhas = 0
    if c.grupo_id is None:
        filhas = int(
            await session.scalar(
                select(func.count())
                .select_from(FinanceiroCategoria)
                .join(
                    FinanceiroCategoriaGrupo,
                    FinanceiroCategoriaGrupo.id == FinanceiroCategoria.grupo_id,
                )
                .where(func.lower(FinanceiroCategoriaGrupo.nome) == c.nome.lower())
            )
            or 0
        )
    return _saida(c, grupo, tipo, espelho, filhas)
