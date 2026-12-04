"""A Shopee por DIA: o que o robô do Mac lê e vai para o histórico (M-434, 04/12/2026).

O robô manda, de cada dia pedido, os totais da conta e os números de cada produto e anúncio. Aqui o
dia é dividido entre os centros de custo pela mesma regra do relatório (calculo.py) e gravado em
`conferencia_dia` (historico.py). Os dias vêm de:

  • toda rodada (segunda, quarta e Atualizar): os da semana do relatório e o dia anterior;
  • a leitura diária, nos outros dias às 13:30: só o dia anterior;
  • a carga do passado (scripts/conferencia_shopee_carga.py).

As duas últimas são uma execução sem relatório (fila.SO_DIAS). As duas primeiras também pedem o que
faltou desde domingo (loja deslogada, afiliados que não saíram, leitura que não aconteceu). Tudo
depende da chave CONFERENCIA_SHOPEE_DIARIA e de um robô que sabe ler por dia.

O que a Shopee não deu não é gravado: o dia fica como estava, e o motivo vai no `erro` da coleta.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import date, datetime, time, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    ConferenciaDia,
    ConferenciaShopeeColeta,
    ConferenciaShopeeConta,
    ConferenciaShopeeExecucao,
)
from app.services.conferencia_shopee import (
    calculo,
    centros,
    classificacao,
    fila,
    historico,
    periodos,
)
from app.services.conferencia_shopee.contas_tabela import Centro, contas_com_tabela
from app.services.conferencia_shopee.historico import ADS, AFILIADOS, PERIODO
from app.services.departamento import departamento_do_centro

FONTE = "shopee_robo"
CANAIS = (ADS, AFILIADOS, PERIODO)
# Métrica do relatório → (canal, métrica) do histórico. Impressões de afiliados a Shopee não dá.
_MEDIDAS = {
    "vendas_afiliados": (AFILIADOS, "vendas"),
    "invest_afiliados": (AFILIADOS, "investimento"),
    "cliques_afiliados": (AFILIADOS, "cliques"),
    "pedidos_afiliados": (AFILIADOS, "pedidos"),
    "vendas_ads": (ADS, "vendas"),
    "invest_ads": (ADS, "investimento"),
    "impressoes": (ADS, "impressoes"),
    "cliques_ads": (ADS, "cliques"),
    "pedidos_ads": (ADS, "pedidos"),
    "vendas": (PERIODO, "vendas"),
}
CLIQUES = "cliques_afiliados"
_DO_GRUPO = {"mala": ("mala",), "celular": ("celular", "eletro")}

# A carga: desde quando há número de cada canal, quantos dias por vez e a que horas. Depois das
# 22:00 o robô de horários do Ads já largou os perfis; às 06:00 outro robô usa o da KFA. Antes da
# hora nem se pede: com a Shopee na fila, as outras plataformas não leem nada.
ADS_DESDE = date(2026, 8, 1)
AFILIADOS_DESDE = date(2026, 9, 1)
VENDAS_DIAS = 30
DIAS_POR_PARTE = 15
_CARGA_ABRE = time(22, 30)
_CARGA_FECHA = time(5)

# métrica → centro → número de um dia (ou de uma semana); None = não veio
Numeros = dict[str, dict[UUID, Any]]


def _dias(inicio: date, fim: date) -> list[date]:
    return [inicio + timedelta(days=i) for i in range((fim - inicio).days + 1)]


# ───────────────────────────────────────────────────────────── o que pedir ao robô


async def _centros_da_conta(
    session: AsyncSession, coleta: ConferenciaShopeeColeta
) -> Sequence[Centro]:
    """Os centros da conta na aba Contas; fora dela, os do grupo."""
    for tabela in await contas_com_tabela(session, "shopee"):
        if tabela.conta is not None and tabela.conta.id == coleta.conta_id:
            return tabela.centros
    return [
        Centro(UUID(raiz), slug)
        for raiz, slug in (await centros.raizes_aceitas(session)).items()
        if slug in _DO_GRUPO.get(coleta.grupo, ())
    ]


async def _faltam(
    session: AsyncSession, conta_id: UUID | None, desde: Mapping[str, date], ate: date
) -> list[dict[str, Any]]:
    """Os dias que o histórico da conta não tem, do mais novo para o mais antigo, com os canais que
    faltam em cada um. `desde`: o primeiro dia de cada canal."""
    d = ConferenciaDia
    tem = set(
        (
            await session.execute(
                select(d.dia, d.canal)
                .where(d.plataforma == "shopee", d.conta_id == conta_id)
                .distinct()
            )
        ).tuples()
    )
    saida = []
    for dia in reversed(_dias(min(desde.values()), ate)):
        canais = [k for k in CANAIS if dia >= desde[k] and (dia, k) not in tem]
        if canais:
            saida.append({"dia": dia.isoformat(), "canais": canais})
    return saida


async def pedido(
    session: AsyncSession, coleta: ConferenciaShopeeColeta, execucao: ConferenciaShopeeExecucao
) -> dict[str, Any]:
    """O que o job leva a mais: os dias, do mais novo para o mais antigo, e se é preciso ler os
    produtos (a conta de um centro só não divide nada)."""
    dias = (coleta.dados or {}).get("pedido")  # da carga
    if dias is None:
        semana = execucao.semanas[0]
        da_semana = _dias(date.fromisoformat(semana["inicio"]), date.fromisoformat(semana["fim"]))
        ontem = periodos.no_fuso(execucao.criado_em).date() - timedelta(days=1)
        desde = dict.fromkeys(CANAIS, periodos.domingo_da_semana(ontem))
        por_dia = {f["dia"]: f for f in await _faltam(session, coleta.conta_id, desde, ontem)}
        for dia in {*da_semana, ontem}:
            por_dia[dia.isoformat()] = {"dia": dia.isoformat(), "canais": CANAIS}
        dias = [por_dia[d] for d in sorted(por_dia, reverse=True)]
    extra = {"por_dia": dias, "por_item": len(await _centros_da_conta(session, coleta)) > 1}
    return extra | {"semanas": []} if fila.so_dias(execucao) else extra


# ───────────────────────────────────────────────────────────── gravar o que veio


def _com_regra(da_conta: Sequence[Centro]) -> tuple[UUID, ...]:
    """Os centros que dá para separar: o único da conta, ou (Celular, Eletro)."""
    if len(da_conta) == 1:
        return (da_conta[0].id,)
    por_nome = {departamento_do_centro(c.nome): c.id for c in da_conta}
    if "celular" in por_nome and "eletro" in por_nome:
        return (por_nome["celular"], por_nome["eletro"])
    return ()


def _dividir(
    parte: Mapping[str, Any],
    classificador: calculo._Classificador | None,
    separados: Sequence[UUID],
) -> Numeros:
    """Os números de um dia (ou da semana) em cada centro, como no relatório: Celular = total −
    Eletro. None = não veio, ou não deu para dividir."""
    total, eletro, _, _ = calculo._total_e_eletro(parte, classificador)
    saida: Numeros = {}
    for m in _MEDIDAS:
        valores: list[float | None] = [total[m]]
        if len(separados) == 2:
            valores = [None, None]
            if total[m] is not None and eletro[m] is not None:
                # As fontes da Shopee às vezes não batem: Eletro nunca passa do total da conta.
                do_eletro = min(eletro[m], total[m])
                valores = [total[m] - do_eletro, do_eletro]
        arredondados = [calculo._arred(m, v) for v in valores]
        saida[m] = dict(zip(separados, arredondados, strict=True))
    return saida


def _repartir(total: int, pesos: Sequence[int]) -> list[int]:
    """`total` na proporção dos pesos, pelos maiores restos: as partes somam o total e nenhuma fica
    negativa."""
    soma = sum(pesos)
    partes = [total * p // soma for p in pesos]
    maiores = sorted(range(len(pesos)), key=lambda i: total * pesos[i] % soma, reverse=True)
    for i in maiores[: total - sum(partes)]:
        partes[i] += 1
    return partes


def _fechar_com_a_semana(dias: Sequence[Numeros], semana: Numeros) -> None:
    """Acerta os dias para a soma deles dar o número da semana no relatório (os centavos que a
    Shopee arredonda por dia). Os cliques de conta de dois centros são com `_dividir_cliques`."""
    for m, por_centro in semana.items():
        if m == CLIQUES and len(por_centro) == 2:
            continue
        escala = 1 if calculo.METRICA[m]["tipo"] == "inteiro" else 100
        for centro, alvo in por_centro.items():
            valores = [dia[m][centro] for dia in dias]
            if alvo is None or None in valores:
                continue
            pesos = [round(v * escala) for v in valores]
            if not sum(pesos):
                continue
            for dia, parte in zip(dias, _repartir(round(alvo * escala), pesos), strict=True):
                dia[m][centro] = parte / escala


def _dividir_cliques(dias: Sequence[Numeros], proporcao: Sequence[int], somar: bool) -> None:
    """Os cliques de afiliados de cada dia, todos na mesma proporção (Celular, Eletro). Os produtos
    do próprio dia não servem: a Shopee só lista os que tiveram PEDIDO, e um pedido só levaria os
    cliques do dia inteiro. `somar`: a proporção é a semana do relatório, e os dias somam ela."""
    lidos = [dia[CLIQUES] for dia in dias if None not in dia[CLIQUES].values()]
    totais = [sum(cliques.values()) for cliques in lidos]
    if not any(totais) or not any(proporcao):
        return
    if somar and len(lidos) == len(dias):
        totais = _repartir(sum(proporcao), totais)
    do_eletro = _repartir(_repartir(sum(totais), proporcao)[1], totais)
    for cliques, total, eletro in zip(lidos, totais, do_eletro, strict=True):
        cliques.update(zip(cliques, (total - eletro, eletro), strict=True))


async def _proporcao_gravada(
    session: AsyncSession, conta_id: UUID | None, separados: Sequence[UUID], antes_de: date
) -> list[int]:
    """(Celular, Eletro) dos cliques que a conta já tem gravados nas 4 semanas antes do dia."""
    d = ConferenciaDia
    por_centro = dict(
        (
            await session.execute(
                select(d.centro, func.sum(d.cliques))
                .where(
                    d.plataforma == "shopee",
                    d.conta_id == conta_id,
                    d.canal == AFILIADOS,
                    d.dia >= antes_de - timedelta(days=28),
                    d.dia < antes_de,
                )
                .group_by(d.centro)
            )
        )
        .tuples()
        .all()
    )
    return [int(por_centro.get(str(centro)) or 0) for centro in separados]


def _proporcao_dos_produtos(
    partes: Sequence[Mapping[str, Any]],
    lidos: Mapping[date, Numeros],
    classificador: calculo._Classificador,
    separados: Sequence[UUID],
) -> list[int]:
    """(Celular, Eletro) pelos produtos de todos estes dias juntos: a conta do relatório."""
    com_cliques = [
        parte
        for parte in partes
        if any(lidos[date.fromisoformat(parte["inicio"])][CLIQUES].values())
    ]
    juntos = {
        "afiliados": {"cliques": sum(p["afiliados"]["cliques"] for p in com_cliques)},
        "afiliados_itens": [item for p in com_cliques for item in p["afiliados_itens"]],
    }
    return list(_dividir(juntos, classificador, separados)[CLIQUES].values())


async def _classificadores(
    session: AsyncSession,
    coleta: ConferenciaShopeeColeta,
    dados: Mapping[str, Any],
    dias: Sequence[Mapping[str, Any]],
) -> tuple[calculo._Classificador, calculo._Classificador]:
    """O que é Eletro: na semana, igual ao relatório; nos dias, também com os produtos deles."""
    tudo = {"semanas": [*calculo._semanas(dados), *dias]}
    conta = await session.get(ConferenciaShopeeConta, coleta.conta_id)
    mapas = await classificacao.carregar_mapa_davinci(
        session, {conta.conta_key if conta else None}, item_ids=fila._itens(tudo)
    )
    mapa = next(iter(mapas.values()), {})
    return calculo._Classificador(dados, mapa), calculo._Classificador(tudo, mapa)


async def guardar(
    session: AsyncSession,
    coleta: ConferenciaShopeeColeta,
    execucao: ConferenciaShopeeExecucao,
    dados: Mapping[str, Any],
    dias: Sequence[Mapping[str, Any]],
    agora: datetime,
) -> str | None:
    """Grava os dias que o robô mandou. Volta por que algum número ficou de fora (None = nada).

    Centro sem regra fica sem linha (não lido); os outros vão sempre, com 0 no que não vendeu."""
    da_conta = await _centros_da_conta(session, coleta)
    separados = _com_regra(da_conta)
    motivos = [f"sem regra para separar {c.nome}" for c in da_conta if c.id not in separados]
    if not separados:
        return " · ".join(motivos) or "a conta não tem centro de custo"
    da_semana = do_dia = None
    if len(separados) == 2:
        da_semana, do_dia = await _classificadores(session, coleta, dados, dias)

    lidos: dict[date, Numeros] = {}
    for parte in dias:
        dia = date.fromisoformat(parte["inicio"])
        lidos[dia] = _dividir(parte, do_dia, separados)
        motivos += [f"{dia:%d/%m}, {aviso}" for aviso in parte["avisos"]]

    periodo = execucao.semanas[0]
    semana = calculo._semana_dos_dados(dados, periodo)
    datas = _dias(date.fromisoformat(periodo["inicio"]), date.fromisoformat(periodo["fim"]))
    na_semana = [lidos[d] for d in datas if d in lidos]
    do_relatorio = None if semana is None else _dividir(semana, da_semana, separados)
    inteira = len(na_semana) == len(datas)
    if do_relatorio and inteira:
        _fechar_com_a_semana(na_semana, do_relatorio)
    if do_dia is not None:
        proporcao = list(do_relatorio[CLIQUES].values()) if do_relatorio else []
        somar = inteira and any(proporcao)
        if not any(proporcao):
            proporcao = await _proporcao_gravada(session, coleta.conta_id, separados, min(lidos))
        if not any(proporcao):
            proporcao = _proporcao_dos_produtos(dias, lidos, do_dia, separados)
        _dividir_cliques(na_semana, proporcao, somar)
        _dividir_cliques([n for d, n in lidos.items() if d not in datas], proporcao, False)

    linhas: dict[tuple[date, UUID, str], dict[str, Any]] = defaultdict(dict)
    for dia, numeros in lidos.items():
        for m, (canal, medida) in _MEDIDAS.items():
            for centro, valor in numeros[m].items():
                linhas[(dia, centro, canal)][medida] = valor
    # Conta que mudou de centro na aba Contas: o dia relido não pode somar também no centro antigo.
    relidos = {
        (dia, canal)
        for (dia, _, canal), valores in linhas.items()
        if any(v is not None for v in valores.values())
    }
    await session.execute(
        delete(ConferenciaDia)
        .where(
            ConferenciaDia.plataforma == "shopee",
            ConferenciaDia.conta_id == coleta.conta_id,
            tuple_(ConferenciaDia.dia, ConferenciaDia.canal).in_(relidos),
            ConferenciaDia.centro.not_in([str(centro) for centro in separados]),
        )
        .execution_options(synchronize_session=False)
    )
    await historico.gravar(
        session,
        [
            historico.Linha(
                plataforma="shopee",
                conta_id=coleta.conta_id,
                dia=dia,
                centro=centro,
                canal=canal,
                lido_em=agora,
                fonte=FONTE,
                **valores,
            )
            for (dia, centro, canal), valores in linhas.items()
        ],
    )
    return " · ".join(motivos) or None


# ───────────────────────────────────────────────────────────── as leituras só dos dias


def _plano(inicio: date, fim: date, prazos: Mapping[str, datetime]) -> dict[str, Any]:
    return {
        "tipo": "parcial",
        "semanas": [{"inicio": inicio.isoformat(), "fim": fim.isoformat()}],
        "afiliados_ate": fim,
        **prazos,
    }


async def abrir_diaria(session: AsyncSession, agora: datetime) -> ConferenciaShopeeExecucao:
    """A leitura do dia anterior, com os prazos da rodada. `conferencia_em_andamento` se a Shopee
    já está coletando."""
    ontem = periodos.no_fuso(agora).date() - timedelta(days=1)
    plano = _plano(ontem, ontem, periodos.prazos(agora))
    return await fila.criar_execucao(session, "parcial", "agenda", None, agora, plano=plano)


async def abrir_carga(session: AsyncSession, agora: datetime) -> int:
    """Põe na fila, em partes, os dias do passado que o histórico não tem; volta quantas partes.

    Só das 22:30 às 05:00. O que não der tempo fica para outra noite: é pedir de novo."""
    local = periodos.no_fuso(agora)
    if _CARGA_FECHA <= local.time() < _CARGA_ABRE:
        raise fila.FilaError("carga_so_de_noite")
    noite = local.date()
    if local.time() < _CARGA_FECHA:
        noite -= timedelta(days=1)
    corte = datetime.combine(noite + timedelta(days=1), _CARGA_FECHA, tzinfo=periodos.FUSO)
    ontem = noite - timedelta(days=1)
    plano = _plano(
        ADS_DESDE,
        ontem,
        {
            "esperar_afiliados_ate": agora,
            "corte": corte,
            "prazo": corte + timedelta(minutes=30),
        },
    )
    execucao = await fila.criar_execucao(session, "parcial", "agenda", None, agora, plano=plano)

    desde = {
        ADS: ADS_DESDE,
        AFILIADOS: AFILIADOS_DESDE,
        PERIODO: noite - timedelta(days=VENDAS_DIAS),
    }
    c = ConferenciaShopeeColeta
    n = 0
    for coleta in (
        await session.execute(select(c).where(c.execucao_id == execucao.id))
    ).scalars().all():
        faltam = await _faltam(session, coleta.conta_id, desde, ontem)
        for i in range(0, len(faltam), DIAS_POR_PARTE):
            session.add(
                ConferenciaShopeeColeta(
                    execucao_id=execucao.id,
                    conta_id=coleta.conta_id,
                    adspower_user_id=coleta.adspower_user_id,
                    nome=coleta.nome,
                    grupo=coleta.grupo,
                    dados={"pedido": faltam[i : i + DIAS_POR_PARTE]},
                    # A parte mais nova de todas as contas antes da seguinte.
                    criado_em=coleta.criado_em + timedelta(seconds=i),
                )
            )
            n += 1
        await session.delete(coleta)
    await session.flush()
    return n
