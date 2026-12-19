"""M-1115 (19/12/2026, Prévia 201 aprovada pelo dono): as regras do Grupo e do Tipo da categoria
financeira (Cadastros › Financeiro › Contas › Grupo e › Tipo), que saíram do código.

- Nome único sem diferenciar maiúscula (o índice único da migration 0711 segura a corrida; a
  resposta é a mesma recusa, 409).
- O grupo ou tipo em uso (com categoria) não sai: recusa com o motivo ("Em uso em 4 categorias.") e
  a tela oferece desativar. Inativo some das listas de escolha; quem já tem continua.
- Mudar o "Aparece em" de um tipo: recusa se tirar o lado (Pagar ou Receber) em que já existe conta
  ou Regra de lançamento com categoria dele, dizendo quantas. A linha do tipo fica travada (FOR
  UPDATE) e a conta/regra que escolhe a categoria lê o tipo com FOR SHARE (financeiro_contas.
  conferir_categoria): as duas ao mesmo tempo não passam.
- `tipo_da_carga`: os três tipos da carga (Despesa, Fora do resultado, Receita) pelo tipo da lista
  fixa de antes; a tela de antes e a carga única das categorias usam.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.financeiro_contas import (
    LADOS,
    TIPO_ANTIGO,
    FinanceiroCategoria,
    FinanceiroCategoriaGrupo,
    FinanceiroCategoriaTipo,
    FinanceiroConta,
)
from app.models.financeiro_juncoes import FinanceiroJuncao
from app.services.pedido_transicoes import chave_az

# Os três tipos da carga (migration 0711): nome, aparece_em, efeito. O tipo da lista fixa de antes
# de cada um é o TIPO_ANTIGO do "Aparece em".
TIPOS_DA_CARGA: tuple[tuple[str, str, str], ...] = (
    ("Despesa", "pagar", "diminui"),
    ("Fora do resultado", "ambos", "nao_entra"),
    ("Receita", "receber", "aumenta"),
)
ROTULO_LADO = {"pagar": "Pagar", "receber": "Receber"}


@dataclass(frozen=True)
class Cadastro:
    """O Grupo ou o Tipo: o model, a coluna da categoria que aponta para ele e as palavras."""

    chave: str  # 'grupo' | 'tipo'
    modelo: Any
    coluna: Any  # FinanceiroCategoria.grupo_id | .tipo_id
    nao_encontrado: str
    repetido: str
    um: str  # "um grupo" / "um tipo"

    def recusa(self, sufixo: str, mensagem: str, status: int = 422) -> HTTPException:
        return recusa(f"{self.chave}_{sufixo}", mensagem, status)


GRUPO = Cadastro(
    "grupo",
    FinanceiroCategoriaGrupo,
    FinanceiroCategoria.grupo_id,
    "Grupo não encontrado.",
    "Já existe um grupo com este nome.",
    "um grupo",
)
TIPO = Cadastro(
    "tipo",
    FinanceiroCategoriaTipo,
    FinanceiroCategoria.tipo_id,
    "Tipo não encontrado.",
    "Já existe um tipo com este nome.",
    "um tipo",
)


def recusa(codigo: str, mensagem: str, status: int = 422) -> HTTPException:
    return HTTPException(status, detail={"code": codigo, "mensagem": mensagem})


def _categorias(n: int) -> str:
    return f"{n} categoria{'' if n == 1 else 's'}"


async def obter(session: AsyncSession, cad: Cadastro, id_: UUID, *, travar: bool = False) -> Any:
    linha = await session.get(cad.modelo, id_, with_for_update=travar or None)
    if linha is None:
        raise cad.recusa("nao_encontrado", cad.nao_encontrado, 404)
    return linha


async def ja_existe(
    session: AsyncSession, cad: Cadastro, nome: str, *, menos: UUID | None = None
) -> bool:
    q = select(cad.modelo.id).where(func.lower(cad.modelo.nome) == nome.lower())
    if menos is not None:
        q = q.where(cad.modelo.id != menos)
    return (await session.execute(q.limit(1))).scalar_one_or_none() is not None


async def categorias_de(session: AsyncSession, cad: Cadastro, id_: UUID) -> int:
    """Em quantas categorias o grupo/tipo está (o que segura o excluir)."""
    return int(
        await session.scalar(
            select(func.count()).select_from(FinanceiroCategoria).where(cad.coluna == id_)
        )
        or 0
    )


def frase_em_uso(n: int) -> str:
    """A recusa do Excluir (a tela mostra e oferece desativar)."""
    return f"Em uso em {_categorias(n)}."


def texto_de_uso(n: int) -> str:
    """O detalhe da janela da lixeira ("só conferir")."""
    return f"em uso em {_categorias(n)}" if n else "sem uso"


async def listar(session: AsyncSession, cad: Cadastro) -> list[Any]:
    """Todos (ativos e inativos), em A–Z pelo nome (sem acento e sem maiúscula)."""
    linhas = list((await session.scalars(select(cad.modelo))).all())
    linhas.sort(key=lambda x: (chave_az(x.nome), str(x.id)))
    return linhas


# ------------------------------------------------------------------ o "Aparece em" do tipo


async def _contas_no_lado(session: AsyncSession, tipo_id: UUID, lado: str) -> int:
    return int(
        await session.scalar(
            select(func.count())
            .select_from(FinanceiroConta)
            .join(FinanceiroCategoria, FinanceiroCategoria.id == FinanceiroConta.categoria_id)
            .where(FinanceiroCategoria.tipo_id == tipo_id, FinanceiroConta.tipo == lado)
        )
        or 0
    )


async def _regras_no_lado(session: AsyncSession, tipo_id: UUID, lado: str) -> int:
    from app.services.financeiro_juncoes import tabela_existe

    if not await tabela_existe(session):
        return 0
    coluna = (
        FinanceiroJuncao.categoria_id if lado == "pagar" else FinanceiroJuncao.categoria_receber_id
    )
    return int(
        await session.scalar(
            select(func.count())
            .select_from(FinanceiroJuncao)
            .join(FinanceiroCategoria, FinanceiroCategoria.id == coluna)
            .where(FinanceiroCategoria.tipo_id == tipo_id)
        )
        or 0
    )


def _quantos(n: int, um: str, varios: str) -> str:
    return f"{n} {um if n == 1 else varios}"


async def conferir_aparece_em(
    session: AsyncSession, tipo: FinanceiroCategoriaTipo, novo: str
) -> None:
    """Tirar um lado (Pagar ou Receber) do "Aparece em" só sem conta nem Regra de lançamento
    daquele lado com categoria do tipo. `tipo` vem travado pela rota."""
    for lado in LADOS[tipo.aparece_em]:
        if lado in LADOS[novo]:
            continue
        contas = await _contas_no_lado(session, tipo.id, lado)
        regras = await _regras_no_lado(session, tipo.id, lado)
        if not (contas or regras):
            continue
        partes = []
        if contas:
            partes.append(_quantos(contas, f"conta a {lado}", f"contas a {lado}"))
        if regras:
            partes.append(_quantos(regras, "regra de lançamento", "regras de lançamento"))
        usam = "usa" if contas + regras == 1 else "usam"
        raise recusa(
            "tipo_em_uso_no_lado",
            f"Não dá para tirar {ROTULO_LADO[lado]}: {' e '.join(partes)} {usam} categoria deste"
            " tipo.",
            409,
        )


# ------------------------------------------------------------------ os três tipos da carga


async def tipo_da_carga(
    session: AsyncSession, antigo: str, *, criar: bool
) -> FinanceiroCategoriaTipo | None:
    """O tipo da carga do tipo da lista fixa de antes ('despesa' = Despesa…), pelo nome; com
    `criar`, cria se faltar (a carga única das categorias num banco sem a 0711 carregada)."""
    nome, aparece_em, efeito = next(t for t in TIPOS_DA_CARGA if TIPO_ANTIGO[t[1]] == antigo)
    achado = await session.scalar(
        select(FinanceiroCategoriaTipo).where(
            func.lower(FinanceiroCategoriaTipo.nome) == nome.lower()
        )
    )
    if achado is None and criar:
        achado = FinanceiroCategoriaTipo(nome=nome, aparece_em=aparece_em, efeito=efeito)
        session.add(achado)
        await session.flush()
    return achado
