"""M-1105 (Financeiro fase 3, 18/12/2026): a tabela `financeiro_juncoes`, a FONTE da regra do valor.

As 7 junções (models/financeiro_juncoes.JUNCOES) têm a coluna `regra`: a regra do valor da
Devolução (R$ por pedido), da Manutenção (prazo e R$ por peça) e da Conferência (envio por armazém);
as outras ficam com {}.

- services/financeiro_regras (Devolução e Manutenção) e services/conferencia_financeiro
  (Conferência) leem e gravam a coluna `regra` por aqui (`regra_guardada`, `gravar_regra`,
  `travar`), pelas rotas /api/financeiro/regras/{tabela} e /api/estoque/conferencia/financeiro/
  regra: os valores mudam nas janelas Financeiro dessas telas. Sem a tabela no banco (o código sobe
  antes da migration 0703), `regra_guardada` devolve None e elas leem como antes
  (`configuracoes_seguras`).
- Sem a linha (o banco de teste, criado vazio), ler dá a regra vazia (o padrão) e nada grava; quem
  grava cria a linha com o nome e a empresa_origem fixos.

M-1121 (Prévia 204, 19/12/2026, dono: "Vamos excluir essa tabela de regras. Vai ficar muito
genérico."): saiu a aba Cadastros › Financeiro › Regra de lançamento (as rotas GET e PATCH
/api/financeiro/juncoes, `listar` e `editar`) e as 7 junções deixaram de ler daqui a empresa, a
categoria, o centro de custo e o parceiro (`da_juncao` saiu): quem cobra o que falta é a Contas ›
Pagar (M-1120). A tabela e a coluna `regra` ficam; as colunas da empresa, das categorias, do centro
e do parceiro ficam vazias (migration 0713).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.financeiro_juncoes import JUNCOES, FinanceiroJuncao

# ---------------------------------------------------------------- a tabela e a regra do valor


async def tabela_existe(session: AsyncSession) -> bool:
    """A migration 0703 já rodou neste banco?"""
    t = FinanceiroJuncao.__table__
    r = await session.execute(
        text("SELECT to_regclass(:nome) IS NOT NULL"), {"nome": f'"{t.schema}".{t.name}'}
    )
    return bool(r.scalar_one())


async def regra_guardada(session: AsyncSession, chave: str) -> dict[str, Any] | None:
    """A regra do valor guardada na junção ({} sem a linha); None sem a tabela no banco (quem
    chama lê como antes)."""
    if not await tabela_existe(session):
        return None
    q = select(FinanceiroJuncao.regra).where(FinanceiroJuncao.chave == chave)
    regra = (await session.execute(q)).scalar_one_or_none()
    return dict(regra) if isinstance(regra, Mapping) else {}


def _nova(chave: str):
    nome, origem = JUNCOES[chave]
    return insert(FinanceiroJuncao).values(chave=chave, nome=nome, empresa_origem=origem)


async def gravar_regra(session: AsyncSession, chave: str, regra: dict[str, Any], quem: str) -> None:
    """Grava a regra do valor inteira na junção (cria a linha se faltar). SEM commit. Duas pessoas
    ao mesmo tempo: uma espera a outra e vale a última (ON CONFLICT)."""
    await session.execute(
        _nova(chave)
        .values(regra=regra, atualizado_por=quem)
        .on_conflict_do_update(
            index_elements=[FinanceiroJuncao.chave],
            set_={"regra": regra, "atualizado_por": quem, "updated_at": func.now()},
        )
    )


async def travar(session: AsyncSession, chave: str) -> FinanceiroJuncao:
    """A linha da junção travada para gravar (criada antes, se faltar). SEM commit."""
    await session.execute(_nova(chave).on_conflict_do_nothing(index_elements=["chave"]))
    linha = await session.get(FinanceiroJuncao, chave, with_for_update=True, populate_existing=True)
    assert linha is not None  # acabou de ser criada (ou já estava)
    return linha
