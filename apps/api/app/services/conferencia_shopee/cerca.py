"""A cerca dos centros de custo em Vendas › Ads (M-1000, Prévia 179; 17/12/2026).

O dono: "esse usuario tem acesso apenas ao centro de custo eletro, e esta vendo todos os centro de
custo em ads. corrigir". As rotas do Ads olham `centro_custo_acesso.da_pessoa` (a mesma régua da
Vendas, M-982): None (administrador, NULL ou todos os centros) = como antes. Com cerca:

  • Resumo e Excel: só as raízes de `cerca.departamentos` (resumo.montar, `departamentos=`);
  • as contas (/contas, /contas/integracoes, o Horário e os horários de cada conta): só as que têm
    tabela em Cadastros › Contas num centro dela (`tabela_dela`). A conta sem tabela (a Shopee que
    não casou com Contas) não tem centro: só quem não tem cerca a vê, como o produto sem centro;
  • as rodadas: o placar e as coletas só dessas contas, e o relatório (o da tela e os arquivos) só
    com os grupos dela (Celular, Eletro, Mala) e as linhas dessas contas, com os totais e o Geral
    refeitos sobre elas (`relatorio_da_cerca`).

O centro de uma conta é a raiz em Segmentos (`centros_custo.segment_id`), como em contas_tabela.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Segment
from app.services.centro_custo_acesso import CercaCentros
from app.services.conferencia_shopee import calculo
from app.services.conferencia_shopee.contas_tabela import ContaTabela, contas_com_tabela


async def raizes(session: AsyncSession, cerca: CercaCentros) -> frozenset[UUID]:
    """As raízes (o `segment_id` das contas) dos centros da pessoa."""
    if not cerca.departamentos:
        return frozenset()
    return frozenset(
        (
            await session.execute(
                select(Segment.id).where(
                    Segment.parent_id.is_(None), Segment.slug.in_(cerca.departamentos)
                )
            )
        ).scalars()
    )


def tabela_dela(tabela: ContaTabela, dela: Collection[UUID]) -> bool:
    """A conta tem tabela em Contas num dos centros (raízes) `dela`."""
    return any(c.id in dela for c in tabela.centros)


async def contas_dela(
    session: AsyncSession, plataforma: str, cerca: CercaCentros | None
) -> frozenset[UUID] | None:
    """Os id de `conferencia_shopee_conta` da plataforma que a cerca deixa ver; None = sem cerca."""
    if cerca is None:
        return None
    dela = await raizes(session, cerca)
    return frozenset(
        t.conta.id
        for t in await contas_com_tabela(session, plataforma)
        if t.conta is not None and tabela_dela(t, dela)
    )


def relatorio_da_cerca(
    rel: Mapping[str, Any], contas: Collection[str], departamentos: Collection[str]
) -> dict[str, Any]:
    """O relatório congelado de uma rodada só com as `contas` (os id, em texto) e os grupos dos
    `departamentos` (os slugs: celular | eletro | mala). Os totais dos grupos e o Geral são
    refeitos só com elas, pela mesma conta do relatório (calculo.semanas_do_geral); os avisos
    (contas sem dados, afiliados incompletos, divergências, Ads sem item) ficam só os delas; o
    Ads sem item, que é do Celular, só para quem tem o Celular.
    PURA: o relatório guardado não muda."""
    n = len(rel.get("semanas") or [])
    estados = rel.get("estados") or {}
    nomes: set[str] = set()
    vistas: dict[str, bool] = {}
    grupos: list[dict[str, Any]] = []
    for g in rel.get("grupos") or []:
        if not isinstance(g, Mapping):
            continue
        linhas = [
            lin
            for lin in g.get("linhas") or []
            if isinstance(lin, Mapping) and lin.get("conta_id") in contas
        ]
        for lin in linhas:
            nomes.add(lin.get("conta"))
            vistas[lin["conta_id"]] = vistas.get(lin["conta_id"], False) or (
                lin.get("status") in calculo.STATUS_COM_DADOS
            )
        if g.get("chave") in departamentos:
            grupos.append({**g, "linhas": linhas, "total": calculo.total_do_grupo(linhas, n)})
    geral_semanas = calculo.semanas_do_geral(grupos, n)
    calculo.limpar_estados(
        [*(g["total"]["semanas"] for g in grupos), geral_semanas], estados
    )

    def delas(chave: str) -> list:
        return [
            d for d in rel.get(chave) or [] if isinstance(d, Mapping) and d.get("conta") in nomes
        ]

    return {
        **rel,
        "grupos": grupos,
        "geral": {
            "contas": len(vistas),
            "sem_dados": sum(1 for tem in vistas.values() if not tem),
            "semanas": geral_semanas,
        },
        "contas_sem_dados": delas("contas_sem_dados"),
        "afiliados_incompletos": delas("afiliados_incompletos"),
        "divergencias": delas("divergencias"),
        # O gasto de Ads sem produto fica no Celular (calculo.py): só para quem tem o Celular.
        "nao_atribuido_ads": delas("nao_atribuido_ads") if "celular" in departamentos else [],
    }
