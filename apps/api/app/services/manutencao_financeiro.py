"""M-865 (Prévia 153, parte D, aprovada pelo dono em 14/12/2026): o Financeiro da Pedidos ›
Manutenção — uma conta a pagar, para quem ADMINISTRA as manutenções, com o total das peças marcadas.

A conta de cada peça (`calcular`, PURA):
- dias = os dias inteiros (24 h) entre a ENTRADA em Manutenção (M-862, `manutencao_entrou_em`; a
  linha sem ela, o created_at, a mesma regra da carga da M-862) e o FINALIZADO (a data da coluna da
  lista, com a hora);
- até o prazo (30 dias) = + R$ 10,00; passou = − R$ 10,00 (a regra é editável:
  services/financeiro_regras, tabela "manutencao");
- peça sem Finalizado não entra. O valor dos serviços do técnico não entra nesta conta.
O total pode dar zero ou negativo.

A peça entra em UMA conta só: `devolutions.financeiro_conta_id`, conferido e gravado com a linha
travada (FOR UPDATE), na mesma transação que cria a conta. A ordem das travas está em
services/financeiro_lancar. Excluir a conta em Financeiro › Contas chama `soltar`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Devolution
from app.models.centro_custo import CentroCusto
from app.models.devolution import SITUACAO_MANUTENCAO
from app.services import devolucao_pecas
from app.services import manutencao_finalizar as mf
from app.services import pedido_manutencao as pm
from app.services.financeiro_lancar import recusa

TABELA = "manutencao"  # a regra (financeiro_regras) e a origem da conta
NO_PRAZO, FORA_DO_PRAZO = "No prazo", "Fora do prazo"
MSG_SEM_PECA = "Marque as peças finalizadas na coluna Financeiro."
MSG_LANCADA = "Peça já lançada no Financeiro."
MSG_NAO_FINALIZADA = "Só peça finalizada entra na conta: o serviço ainda não foi feito."
MSG_FORA = "Esta peça não está mais na Manutenção."
MSG_NAO_ENCONTRADA = "Peça não encontrada: atualize a lista."


# --------------------------------------------------------------- as contas (PURAS)


@dataclass(frozen=True)
class Calculo:
    dias: int
    situacao: str
    valor: Decimal


def dias_inteiros(entrada: datetime, finalizado: datetime) -> int:
    """Quantos dias de 24 h cabem entre a entrada e o Finalizado (nunca negativo)."""
    return max(0, (finalizado - entrada) // timedelta(days=1))


def calcular(entrada: datetime, finalizado: datetime, regra: Mapping[str, Any]) -> Calculo:
    dias = dias_inteiros(entrada, finalizado)
    if dias <= regra["prazo_dias"]:
        return Calculo(dias, NO_PRAZO, regra["no_prazo"])
    return Calculo(dias, FORA_DO_PRAZO, -regra["fora_prazo"])


# --------------------------------------------------------------- a peça


def entrada_em(d: Devolution) -> datetime:
    """Quando a peça entrou em Manutenção (M-862); a linha sem o registro, o created_at."""
    return d.manutencao_entrou_em or d.created_at


def finalizado_em(d: Devolution) -> datetime | None:
    """O momento da data da coluna Finalizado: None quando a coluna mostra "—" e também na peça que
    voltou para o técnico (a situação dela é Manutenção de novo; a data da primeira vez fica)."""
    from app.routers.devolucoes_painel import _conta_lanc, _fechado_em

    if d.peca_situacao_id == SITUACAO_MANUTENCAO or mf.dia_finalizado(d) is None:
        return None
    return d.manutencao_finalizada_em or _fechado_em(d, _conta_lanc(d))


def lancado_em(d: Devolution) -> datetime | None:
    """A data da coluna Financeiro. Só a peça com a conta está lançada; a data sozinha não vale."""
    return d.financeiro_lancado_em if d.financeiro_conta_id is not None else None


def pode_lancar(d: Devolution) -> bool:
    """A peça tem a caixinha da coluna Financeiro: finalizada e ainda sem conta."""
    return d.financeiro_conta_id is None and pm.na_lista(d) and finalizado_em(d) is not None


def _pedido(d: Devolution) -> str:
    return (d.pedido_marketplace or "").strip() or (d.pedido_bling or "").strip()


def _recusa_da_peca(d: Devolution, code: str, mensagem: str):
    pedido = _pedido(d)
    return recusa(code, f"{mensagem} Pedido {pedido}." if pedido else mensagem)


def conferir(d: Devolution) -> None:
    """A peça pode entrar numa conta agora? Senão a recusa, com o pedido dela."""
    if d.financeiro_conta_id is not None:
        raise _recusa_da_peca(d, "ja_lancada", MSG_LANCADA)
    if not pm.na_lista(d):
        raise _recusa_da_peca(d, "fora_da_manutencao", MSG_FORA)
    if finalizado_em(d) is None:
        raise _recusa_da_peca(d, "nao_finalizada", MSG_NAO_FINALIZADA)


# --------------------------------------------------------------- ler e travar


async def ler(session: AsyncSession, ids: Sequence[UUID], *, travar: bool) -> list[Devolution]:
    """As peças marcadas, na ordem em que vieram, conferidas. `travar` (o lançar): a trava de cada
    pedido, A–Z, e depois as linhas na ordem do id, até o commit: de dois lançamentos ao mesmo
    tempo, o 2º espera o 1º e já vê a conta (409). A prévia só lê."""
    ids = list(dict.fromkeys(ids))
    if not ids:
        raise recusa("sem_peca", MSG_SEM_PECA, 422)
    if travar:
        await _travar_pedidos(session, Devolution.id.in_(ids))
    consulta = (
        select(Devolution)
        .where(Devolution.id.in_(ids))
        .order_by(Devolution.id)
        .execution_options(populate_existing=True)
    )
    if travar:
        consulta = consulta.with_for_update()
    achadas = {d.id: d for d in (await session.scalars(consulta)).all()}
    if len(achadas) != len(ids):
        raise recusa("peca_nao_encontrada", MSG_NAO_ENCONTRADA, 404)
    pecas = [achadas[i] for i in ids]
    for d in pecas:
        conferir(d)
    return pecas


async def _travar_pedidos(session: AsyncSession, filtro: Any) -> None:
    """A trava do pedido de cada linha (a mesma do Salvar da janela, do Finalizar e dos serviços),
    na ordem dos números, antes da trava das linhas."""
    numeros = (
        await session.scalars(
            select(func.btrim(Devolution.pedido_bling)).where(
                filtro, func.btrim(Devolution.pedido_bling) != ""
            )
        )
    ).all()
    for numero in sorted(set(numeros)):
        await devolucao_pecas._lock(session, numero)


def somar(pecas: Sequence[Devolution], regra: Mapping[str, Any]) -> list[Calculo]:
    """A conta de cada peça (já conferida), na mesma ordem."""
    out = []
    for d in pecas:
        fim = finalizado_em(d)
        assert fim is not None  # `conferir` já recusou
        out.append(calcular(entrada_em(d), fim, regra))
    return out


async def centro_das_pecas(
    session: AsyncSession, pecas: Sequence[Devolution]
) -> CentroCusto | None:
    """O centro de custo da conta: o das peças, se for um só; senão (ou sem centro), vazio."""
    skus = [(d.sku or "").strip() for d in pecas]
    centros = await pm.centros_das_pecas(session, skus)
    nomes = {(centros.get(s) or "").strip().lower() for s in skus}
    if len(nomes) != 1 or "" in nomes:
        return None
    return (
        await session.scalars(
            select(CentroCusto).where(func.lower(CentroCusto.nome) == nomes.pop()).limit(1)
        )
    ).first()


# --------------------------------------------------------------- ligar e soltar


def ligar(pecas: Sequence[Devolution], conta_id: UUID, quando: datetime) -> None:
    for d in pecas:
        d.financeiro_conta_id = conta_id
        d.financeiro_lancado_em = quando


async def soltar(session: AsyncSession, conta_id: UUID) -> int:
    """A conta vai ser excluída em Financeiro › Contas: as peças dela voltam a poder ser lançadas
    (a ligação e a data saem, com o Histórico pelo gatilho). Sem commit: sai junto com a conta."""
    da_conta = Devolution.financeiro_conta_id == conta_id
    await _travar_pedidos(session, da_conta)
    ids = (
        await session.scalars(
            select(Devolution.id).where(da_conta).order_by(Devolution.id).with_for_update()
        )
    ).all()
    if ids:
        await session.execute(
            update(Devolution)
            .where(Devolution.id.in_(ids))
            .values(financeiro_conta_id=None, financeiro_lancado_em=None)
        )
    return len(ids)
