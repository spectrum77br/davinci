"""O período, os filtros e a busca da lista do Histórico, para a tela e para o Excel (M-966).

O Layout da tela guarda os DESMARCADOS: os filtros dizem o que NÃO mostrar. Cada opção tem um código
curto tirado do nome (`codigo`): "Limpar" com um só marcado manda mais de 300, e com os nomes o
endereço não caberia.
"""

from __future__ import annotations

import hashlib
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.historico import leitura, nomes
from app.historico.sistema import NOME_SISTEMA
from app.models import HistoricoAlteracao as A
from app.models import HistoricoEvento as E
from app.models import User
from app.services.quem_fez import nome_ou_traco

BRT = ZoneInfo("America/Sao_Paulo")
MAXIMO_DIAS = 366
SISTEMA = "sistema"  # sem pessoa (`ator_id` vazio)
# Quem saiu do cadastro (M-976: a lixeira apaga; o `ator_id` vira NULL e o nome fica gravado):
# uma opção pelo nome, "nome:<código>", e não o "Sistema" (revisão da junção, 16/12/2026).
EXCLUIDO = "nome:"
EM_BRANCO = "em_branco"  # sem Local


# --- período ----------------------------------------------------------------------


@dataclass(frozen=True)
class Periodo:
    de: date
    ate: date
    aberto: bool = False  # vai até agora (o `dias` de sempre)

    @property
    def inicio(self) -> datetime:
        return datetime(self.de.year, self.de.month, self.de.day, tzinfo=BRT)

    def filtro(self) -> list:
        onde = [E.criado_em >= self.inicio]
        if not self.aberto:
            fim = self.ate + timedelta(days=1)
            onde.append(E.criado_em < datetime(fim.year, fim.month, fim.day, tzinfo=BRT))
        return onde


def _dia(texto: str) -> date:
    try:
        dia = datetime.strptime(texto.strip(), "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(400, detail="Data inválida.") from None
    if not 2000 <= dia.year <= 2100:
        raise HTTPException(400, detail="Data inválida.")
    return dia


def periodo(dias: int, de: str | None, ate: str | None) -> Periodo:
    """`de` e `ate` (AAAA-MM-DD, dias de Brasília, os dois inclusos) valem no lugar de `dias`. Só
    `de`: até hoje. Só `ate`: os 366 dias até ele."""
    hoje = datetime.now(BRT).date()
    if not de and not ate:
        return Periodo(hoje - timedelta(days=dias - 1), hoje, aberto=True)
    fim = _dia(ate) if ate else hoje
    inicio = _dia(de) if de else fim - timedelta(days=MAXIMO_DIAS - 1)
    if fim < inicio:
        raise HTTPException(400, detail="O Até vem antes do De.")
    if (fim - inicio).days >= MAXIMO_DIAS:
        raise HTTPException(400, detail=f"No máximo {MAXIMO_DIAS} dias.")
    return Periodo(inicio, fim)


# --- as opções dos filtros ----------------------------------------------------------


def codigo(nome: str) -> str:
    return hashlib.blake2s(nome.encode(), digest_size=5).hexdigest()


# A frase do Sistema traz detalhes entre parênteses: o tipo dela é o começo. É pela `via`: o evento de uma
# pessoa já excluída também fica sem `ator_id`, e a frase dela vale inteira.
_FRASE = case((E.via == "sistema", func.split_part(E.acao, " (", 1)), else_=E.acao)
# A primeira alteração de um evento sem frase ("U:products"; ":" = nenhuma).
_PRIMEIRA = func.coalesce(
    select(A.operacao + ":" + A.tabela)
    .where(A.req_id == E.req_id)
    .order_by(A.id)
    .limit(1)
    .correlate(E)
    .scalar_subquery(),
    ":",
)


@dataclass(frozen=True)
class Opcoes:
    """O que existe no período, como está gravado."""

    atores: dict[UUID | None, str | None]  # quem → o nome do cadastro
    telas: list[str | None]
    frases: list[str]
    primeiras: list[str]  # a primeira alteração dos eventos sem frase ("U:products")
    # Sem `ator_id`, com o nome gravado que não é o do sistema: quem foi excluído do cadastro.
    excluidos: tuple[str, ...] = ()

    def tipos(self) -> set[str]:
        return {*map(tipo_da_frase, self.frases), *map(tipo_da_primeira, self.primeiras)}

    def para_a_tela(self) -> dict[str, list[dict[str, str]]]:
        atores = [
            {"id": str(uid or SISTEMA), "nome": nome_ou_traco(nome) if uid else "Sistema"}
            for uid, nome in self.atores.items()
        ]
        atores += [{"id": EXCLUIDO + codigo(n), "nome": n} for n in self.excluidos]
        locais = _com_codigo({nomes.tela_de_hoje(t) for t in self.telas if t})
        if None in self.telas:
            locais.append({"id": EM_BRANCO, "nome": "(em branco)"})
        return {
            "atores": sorted(atores, key=lambda a: (_ordem(a["nome"]), a["id"])),
            "locais": locais,
            "acoes": _com_codigo(self.tipos()),
        }


def tipo_da_frase(frase: str) -> str:
    return leitura.o_que_fez(frase, None, None)


def tipo_da_primeira(primeira: str) -> str:
    operacao, _, tabela = primeira.partition(":")
    return leitura.o_que_fez(None, operacao, tabela)


def _ordem(nome: str) -> str:
    """A–Z sem diferenciar maiúscula nem acento."""
    partido = unicodedata.normalize("NFD", nome)
    return "".join(c for c in partido if not unicodedata.combining(c)).casefold()


def _com_codigo(quais: Iterable[str]) -> list[dict[str, str]]:
    return [{"id": codigo(n), "nome": n} for n in sorted(quais, key=lambda n: (_ordem(n), n))]


async def opcoes(session: AsyncSession, p: Periodo) -> Opcoes:
    onde = p.filtro()
    atores = await session.execute(
        select(E.ator_id, func.max(User.name))
        .outerjoin(User, User.id == E.ator_id)
        .where(*onde)
        .group_by(E.ator_id)
    )
    excluidos = await session.execute(
        select(E.ator_nome)
        .where(*onde, E.ator_id.is_(None), E.ator_nome.is_not(None), E.ator_nome != NOME_SISTEMA)
        .distinct()
    )
    telas = await session.execute(select(E.tela).where(*onde).distinct())
    frases = await session.execute(select(_FRASE).where(*onde, E.acao.is_not(None)).distinct())
    primeira = (
        select(func.coalesce(A.operacao + ":" + A.tabela, ":").label("gravado"))
        .select_from(E)
        .outerjoin(A, A.req_id == E.req_id)
        .where(*onde, E.acao.is_(None))
        .distinct(E.req_id)
        .order_by(E.req_id, A.id)
        .subquery()
    )
    primeiras = await session.execute(select(primeira.c.gravado).distinct())
    return Opcoes(
        atores=dict(atores.tuples().all()),
        telas=list(telas.scalars()),
        frases=list(frases.scalars()),
        primeiras=list(primeiras.scalars()),
        excluidos=tuple(sorted(excluidos.scalars(), key=lambda n: (_ordem(n), n))),
    )


async def quantas(session: AsyncSession, onde: list) -> int:
    return await session.scalar(select(func.count()).select_from(E).where(*onde)) or 0


# --- filtros ----------------------------------------------------------------------


def _pedidos(valores: Iterable[str] | None) -> set[str]:
    """Os valores do parâmetro: repetido (`?sem_acao=a&sem_acao=b`) ou com vírgula (`a,b`)."""
    saida: set[str] = set()
    for v in valores or ():
        saida.update((v, *v.split(",")))
    return saida


def _marcada(nome: str, fora: set[str]) -> bool:
    return nome in fora or codigo(nome) in fora


def sem(
    o: Opcoes,
    sem_ator: Iterable[str] | None,
    sem_tela: Iterable[str] | None,
    sem_acao: Iterable[str] | None,
) -> list:
    """As condições dos três filtros: cada opção desmarcada sai. Valem o código e o nome de hoje; o
    que não existe no período é ignorado."""
    onde = []

    fora = _pedidos(sem_ator)
    if SISTEMA in fora:
        # Só o sistema sai: quem foi excluído (sem `ator_id`, com o nome) tem a opção dele.
        if o.excluidos:
            onde.append(or_(E.ator_id.is_not(None), E.ator_nome.in_(o.excluidos)))
        else:
            onde.append(E.ator_id.is_not(None))
    if nomes_fora := [n for n in o.excluidos if EXCLUIDO + codigo(n) in fora]:
        onde.append(
            or_(E.ator_id.is_not(None), E.ator_nome.is_(None), E.ator_nome.not_in(nomes_fora))
        )
    if pessoas := [uid for uid in o.atores if uid is not None and str(uid) in fora]:
        onde.append(or_(E.ator_id.is_(None), E.ator_id.not_in(pessoas)))

    fora = _pedidos(sem_tela)
    if EM_BRANCO in fora:
        onde.append(E.tela.is_not(None))
    if telas := [t for t in o.telas if t and _marcada(nomes.tela_de_hoje(t), fora)]:
        onde.append(or_(E.tela.is_(None), E.tela.not_in(telas)))

    fora = _pedidos(sem_acao)
    if frases := [f for f in o.frases if _marcada(tipo_da_frase(f), fora)]:
        onde.append(or_(E.acao.is_(None), _FRASE.not_in(frases)))
    if primeiras := [g for g in o.primeiras if _marcada(tipo_da_primeira(g), fora)]:
        onde.append(or_(E.acao.is_not(None), _PRIMEIRA.not_in(primeiras)))
    return onde


def ator_tem(termo: str):
    """A busca acha pelo que a tela mostra: o nome do cadastro ou, sem `ator_id`, o gravado."""
    return or_(
        E.ator_id.in_(select(User.id).where(User.name.ilike(termo, escape="\\"))),
        and_(E.ator_id.is_(None), E.ator_nome.ilike(termo, escape="\\")),
    )


def busca(o: Opcoes, texto: str | None) -> list:
    """O que a linha mostra (nome, Local, ação, item) e o endereço do pedido."""
    texto = (texto or "").strip()
    if not texto:
        return []
    # % e _ digitados valem como texto, não como curinga
    b = "%" + texto.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    t = texto.lower()
    telas = [x for x in o.telas if x and (t in x.lower() or t in nomes.tela_de_hoje(x).lower())]
    trocadas = nomes.FRASES_RENOMEADAS
    primeiras = [g for g in o.primeiras if t in tipo_da_primeira(g).lower()]
    ou = [
        E.itens_texto.ilike(b, escape="\\"),
        ator_tem(b),
        E.tela.in_(telas),
        and_(E.acao.ilike(b, escape="\\"), E.acao.not_in(trocadas)),
        E.acao.in_([antes for antes, hoje in trocadas.items() if t in hoje.lower()]),
        E.caminho.ilike(b, escape="\\"),
    ]
    if t in leitura.COM_ERRO:
        ou.append(E.status >= 400)
    if primeiras:
        ou.append(and_(E.acao.is_(None), _PRIMEIRA.in_(primeiras)))
    return [or_(*ou)]
