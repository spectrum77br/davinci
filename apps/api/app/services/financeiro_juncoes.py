"""M-1105 (Financeiro fase 3, 18/12/2026): a Regra de lançamento (`financeiro_juncoes`).

As 7 junções (models/financeiro_juncoes.JUNCOES), cada uma com a regra do valor (só Devolução,
Manutenção e Conferência), a empresa, a categoria, o centro de custo e (só DUIMP) o parceiro.

- A tabela é a FONTE da regra do valor: services/financeiro_regras (Devolução e Manutenção) e
  services/conferencia_financeiro (Conferência) leem e gravam a coluna `regra` por aqui
  (`regra_guardada`, `gravar_regra`, `travar`). Sem a tabela no banco (o código sobe antes da
  migration 0703), `regra_guardada` devolve None e elas leem como antes (`configuracoes_seguras`).
- Sem a linha (o banco de teste, criado vazio), ler dá a regra vazia (o padrão) e nada grava; quem
  grava cria a linha com o nome e a empresa_origem fixos.
- `listar` e `editar` são as rotas /api/financeiro/juncoes (só administrador, routers/financeiro_
  juncoes). Editar manda só o que mudou; a regra do valor vai inteira (as conferências de hoje:
  financeiro_regras e conferencia_financeiro.valor_de_envio). A empresa, o centro, a categoria
  (inativa também; desde a M-1115, a de pagar de um tipo que aparece em Pagar, a de receber de um
  tipo que aparece em Receber) e o parceiro (inativo também) precisam existir. Cada campo só vale
  onde a junção tem.
- A M-1105 não mudou as junções nem as rotas de regra de antes.
- M-1107 (18/12/2026): as junções lançam pela porta única (services/financeiro_lancar
  .criar_conta) com o que `da_juncao` lê daqui: a categoria, o centro, a empresa (Devolução e
  Manutenção) e, na DUIMP (M-1109), o parceiro sugerido da janela.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Company, User
from app.models.centro_custo import CentroCusto
from app.models.financeiro_contas import FinanceiroAgente
from app.models.financeiro_juncoes import (
    COM_CATEGORIA_RECEBER,
    COM_EMPRESA_PADRAO,
    COM_PARCEIRO,
    JUNCOES,
    FinanceiroJuncao,
)
from app.services.pedido_transicoes import chave_az
from app.services.quem_fez import nome_do_usuario

# As junções com regra do valor (a regra das outras é sempre {}).
COM_REGRA = ("conferencia", "devolucao", "manutencao")
# O nome de cada campo na recusa "a junção X não tem ...".
ROTULOS = {
    "regra": "regra do valor",
    "empresa_padrao_id": "empresa para escolher",
    "categoria_receber_id": "categoria de receber",
    "parceiro_id": "parceiro",
}
TAG_MAX = 20
MSG_NAO_ENCONTRADA = "Regra de lançamento não encontrada."
MSG_VALOR_ENVIO = "Valor de envio inválido: use um valor maior que zero, com até 2 casas."


def recusa(codigo: str, mensagem: str, status: int = 422) -> HTTPException:
    return HTTPException(status, detail={"code": codigo, "mensagem": mensagem})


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


@dataclass(frozen=True)
class Regra:
    """M-1107: o que a junção põe na conta que ela lança (vazio sem a tabela ou sem a linha)."""

    empresa_padrao_id: UUID | None = None
    categoria_id: UUID | None = None
    categoria_receber_id: UUID | None = None
    centro_custo_id: UUID | None = None
    parceiro_id: UUID | None = None


async def da_juncao(session: AsyncSession, chave: str) -> Regra:
    """M-1107 (Financeiro passo 3): a empresa (só Devolução e Manutenção), as categorias, o centro e
    (só DUIMP) o parceiro da Regra de lançamento, para o lançamento das junções. Só lê."""
    if not await tabela_existe(session):
        return Regra()
    linha = (
        await session.execute(select(FinanceiroJuncao).where(FinanceiroJuncao.chave == chave))
    ).scalar_one_or_none()
    if linha is None:
        return Regra()
    return Regra(
        empresa_padrao_id=linha.empresa_padrao_id,
        categoria_id=linha.categoria_id,
        categoria_receber_id=linha.categoria_receber_id,
        centro_custo_id=linha.centro_custo_id,
        parceiro_id=linha.parceiro_id,
    )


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


# ---------------------------------------------------------------- a saída das rotas


class JuncaoOut(BaseModel):
    chave: str
    nome: str
    # A regra do valor como vale agora (o dinheiro como número; na Devolução e na Manutenção, o
    # padrão no campo que faltar); {} nas junções sem regra.
    regra: dict[str, Any]
    empresa_origem: str
    empresa_padrao_id: UUID | None = None
    empresa_padrao: str | None = None  # o apelido
    categoria_id: UUID | None = None
    categoria: str | None = None  # "Grupo › Nome"
    categoria_receber_id: UUID | None = None
    categoria_receber: str | None = None
    centro_custo_id: UUID | None = None
    centro_custo: str | None = None
    parceiro_id: UUID | None = None
    parceiro: str | None = None  # só o nome (sem dados de pagamento)
    atualizado_por: str | None = None
    updated_at: datetime | None = None


class JuncaoPatch(BaseModel):
    """O PATCH manda só o que mudou; null tira (a regra do valor não se tira: vai inteira)."""

    model_config = ConfigDict(extra="forbid")

    regra: Any = None
    empresa_padrao_id: UUID | None = None
    categoria_id: UUID | None = None
    categoria_receber_id: UUID | None = None
    centro_custo_id: UUID | None = None
    parceiro_id: UUID | None = None


def _regra_para_tela(chave: str, guardada: Mapping | None) -> dict:
    from app.services import conferencia_financeiro, financeiro_regras

    if chave in financeiro_regras.TABELAS:
        return financeiro_regras.para_tela(financeiro_regras.de_guardada(chave, guardada or {}))
    if chave == "conferencia":
        valores = conferencia_financeiro.valores_da_regra(guardada or {})
        return {t: float(v) for t, v in sorted(valores.items())}
    return {}


async def _nomes(session: AsyncSession, col_id, col_nome, ids: set) -> dict:
    ids = {i for i in ids if i is not None}
    if not ids:
        return {}
    return dict((await session.execute(select(col_id, col_nome).where(col_id.in_(ids)))).all())


async def _saidas(
    session: AsyncSession, linhas: list[FinanceiroJuncao], *, as_7: bool = True
) -> list[JuncaoOut]:
    """A saída das linhas, em A–Z pelo nome. `as_7`: as 7 junções (a linha que falta sai vazia,
    como a carga deixaria sem categoria); senão, só as linhas dadas."""
    from app.services.financeiro_contas import categorias_com_grupo

    por_chave = {linha.chave: linha for linha in linhas if linha is not None}
    todas = list(por_chave.values())
    empresas = await _nomes(
        session, Company.id, Company.apelido, {j.empresa_padrao_id for j in todas}
    )
    categorias = await categorias_com_grupo(
        session,
        {c for j in todas for c in (j.categoria_id, j.categoria_receber_id) if c is not None},
    )
    centros = await _nomes(
        session, CentroCusto.id, CentroCusto.nome, {j.centro_custo_id for j in todas}
    )
    parceiros = await _nomes(
        session, FinanceiroAgente.id, FinanceiroAgente.nome, {j.parceiro_id for j in todas}
    )
    saida = []
    for chave, (nome, origem) in JUNCOES.items():
        if not as_7 and chave not in por_chave:
            continue
        j = por_chave.get(chave)
        if j is None:
            saida.append(
                JuncaoOut(
                    chave=chave,
                    nome=nome,
                    regra=_regra_para_tela(chave, None),
                    empresa_origem=origem,
                )
            )
            continue
        saida.append(
            JuncaoOut(
                chave=chave,
                nome=j.nome,
                regra=_regra_para_tela(chave, j.regra),
                empresa_origem=j.empresa_origem,
                empresa_padrao_id=j.empresa_padrao_id,
                empresa_padrao=empresas.get(j.empresa_padrao_id),
                categoria_id=j.categoria_id,
                categoria=categorias.get(j.categoria_id),
                categoria_receber_id=j.categoria_receber_id,
                categoria_receber=categorias.get(j.categoria_receber_id),
                centro_custo_id=j.centro_custo_id,
                centro_custo=centros.get(j.centro_custo_id),
                parceiro_id=j.parceiro_id,
                parceiro=parceiros.get(j.parceiro_id),
                atualizado_por=j.atualizado_por,
                updated_at=j.updated_at,
            )
        )
    return sorted(saida, key=lambda s: chave_az(s.nome))


async def listar(session: AsyncSession) -> list[JuncaoOut]:
    """As 7, em A–Z pelo nome (ler não grava: a que falta sai vazia)."""
    linhas = (await session.execute(select(FinanceiroJuncao))).scalars().all()
    return await _saidas(session, list(linhas))


# ---------------------------------------------------------------- editar


def _nao_tem(nome: str, campo: str) -> HTTPException:
    return recusa("campo_fora_da_juncao", f"A junção {nome} não tem {ROTULOS[campo]}.")


def _regra_conferencia(corpo: Any) -> dict[str, float]:
    """A regra inteira da Conferência: {armazém: valor de envio}; vazio ou null tira o armazém."""
    from app.services.conferencia_financeiro import valor_de_envio

    if not isinstance(corpo, Mapping):
        raise recusa("regra_invalida", "Mande os valores de envio por armazém.")
    regra: dict[str, float] = {}
    for tag, v in corpo.items():
        nome = str(tag).strip()
        if not nome or len(nome) > TAG_MAX:
            raise recusa("regra_invalida", MSG_VALOR_ENVIO)
        try:
            valor = valor_de_envio(v)
        except ValueError:
            raise recusa("regra_invalida", MSG_VALOR_ENVIO) from None
        if valor is not None:
            regra[nome] = float(valor)
    return dict(sorted(regra.items()))


def _regra(chave: str, corpo: Any) -> dict[str, Any]:
    """A regra do valor conferida, como fica gravada (inteira)."""
    from app.services import financeiro_regras

    if chave == "conferencia":
        return _regra_conferencia(corpo)
    try:
        return financeiro_regras.para_guardar(financeiro_regras.conferir(chave, corpo))
    except HTTPException as e:
        detalhe = e.detail if isinstance(e.detail, Mapping) else {}
        raise recusa(
            str(detalhe.get("code") or "regra_invalida"), str(detalhe.get("message") or "")
        ) from None


async def editar(session: AsyncSession, chave: str, body: JuncaoPatch, quem: User) -> JuncaoOut:
    """Confere tudo o que veio e grava só o que mudou, com a linha travada. Com commit."""
    from app.services import financeiro_contas as contas

    if chave not in JUNCOES:
        raise recusa("juncao_nao_encontrada", MSG_NAO_ENCONTRADA, 404)
    nome = JUNCOES[chave][0]
    veio = body.model_fields_set
    # Onde cada campo vale (antes de qualquer leitura).
    for campo, onde in (
        ("regra", COM_REGRA),
        ("empresa_padrao_id", COM_EMPRESA_PADRAO),
        ("categoria_receber_id", COM_CATEGORIA_RECEBER),
        ("parceiro_id", COM_PARCEIRO),
    ):
        if campo in veio and chave not in onde:
            raise _nao_tem(nome, campo)
    novo: dict[str, Any] = {}
    if "regra" in veio:
        novo["regra"] = _regra(chave, body.regra)
    if "empresa_padrao_id" in veio:
        await contas.conferir_empresa(session, body.empresa_padrao_id)
        novo["empresa_padrao_id"] = body.empresa_padrao_id
    if "categoria_id" in veio:
        await contas.conferir_categoria(session, "pagar", body.categoria_id, exigir_ativa=False)
        novo["categoria_id"] = body.categoria_id
    if "categoria_receber_id" in veio:
        await contas.conferir_categoria(
            session, "receber", body.categoria_receber_id, exigir_ativa=False
        )
        novo["categoria_receber_id"] = body.categoria_receber_id
    if "centro_custo_id" in veio:
        await contas.conferir_centro(session, body.centro_custo_id)
        novo["centro_custo_id"] = body.centro_custo_id
    if "parceiro_id" in veio:
        if body.parceiro_id is not None:
            await contas.conferir_agente(session, "pagar", body.parceiro_id)
        novo["parceiro_id"] = body.parceiro_id
    linha = await travar(session, chave)
    mudou = False
    for campo, valor in novo.items():
        if getattr(linha, campo) != valor:
            setattr(linha, campo, valor)
            mudou = True
    if mudou:
        linha.atualizado_por = nome_do_usuario(quem)
    await session.commit()
    linha = await session.get(FinanceiroJuncao, chave, populate_existing=True)
    assert linha is not None
    (saida,) = await _saidas(session, [linha], as_7=False)
    return saida
