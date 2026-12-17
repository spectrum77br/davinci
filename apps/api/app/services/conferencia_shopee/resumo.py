"""O Resumo da Conferência: 10 linhas nos 4 últimos períodos fechados (M-426, 04/12/2026).

`montar` devolve pronto o que a tela e o Excel mostram, por centro de custo e no Geral (só os
centros pedidos). De onde vem cada número:

  • Vendas no período: ML, Amazon e TikTok = os pedidos (vendas.py); Shopee = só o robô do Mac.
  • Shopee e Ads do ML no modo semanal: o relatório semanal, conta a conta (o mais novo que tem o
    número da semana).
  • Ads do ML nos outros modos: o Ads por dia do Marketing, dividido entre os centros (ads_ml.py).
  • Todo o resto: o histórico por dia (historico.py). Sem linha lá, sem número aqui.

Quando não há número (null, a tela mostra "—"):

  • conta sem leitura nos 4 períodos: fora de todas as linhas (lista `fora`);
  • número que faltou numa conta lida naquele canal (afiliados ou Ads): onde faltou, null no centro
    dela e no Geral. Período com parte dos dias é período sem número;
  • conta sem número nenhum do canal nos 4 períodos (afiliados da Amazon): não entra nas linhas dele
    e não trava o Geral. No Ads do ML a falta é de leitura e trava, menos a conta sem Mercado Ads,
    que vale 0;
  • venda dos pedidos: conta sem loja do Bling e período que acaba depois do último pedido do Bling;
  • centro não lido em conta lida: null nele; o Geral, com a conta inteira, segue;
  • centro com conta e nenhuma lida: null no Geral;
  • número só da conta inteira, em conta de dois centros: null nos dois, e no Geral só com os dois
    pedidos.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from itertools import chain
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    ConferenciaShopeeExecucao,
    MarketingAccount,
    MarketingMetric,
    Segment,
    StoreInfo,
)
from app.services import centro_custo_acesso
from app.services.conferencia_shopee import ads_ml, calculo, historico, plataformas, vendas
from app.services.conferencia_shopee.classificacao import sem_acento
from app.services.conferencia_shopee.coletores import vendas_bling
from app.services.conferencia_shopee.contas_lidas import situacao_das_contas
from app.services.conferencia_shopee.contas_tabela import ContaTabela, contas_com_tabela
from app.services.conferencia_shopee.historico import ADS, AFILIADOS, PERIODO
from app.services.conferencia_shopee.periodos import FUSO, domingo_da_semana, no_fuso
from app.services.departamento import departamento_do_centro

MODOS = {
    "diario": "Diário",
    "semanal": "Semanal",
    "quinzenal": "Quinzenal",
    "mensal": "Mensal",
}
_MESES = ("jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez")
N_PERIODOS = 4
GERAL = "geral"

# Período que começa antes daqui: a venda dos pedidos não se separa em Celular e Eletro.
VENDA_SEPARADA_DESDE = date(2026, 10, 24)
# O Ads por dia do ML foi relido até aqui (os 90 dias que ele guarda); antes, não vale.
ADS_ML_DESDE = date(2026, 9, 5)
# Como o Ads por dia do ML (ads_ml.METRICAS) se chama aqui: a conversão dele é unidades ÷ cliques.
_ADS_ML_POR_DIA = {
    "gasto_ads": "investimento",
    "vendas_ads": "vendas",
    "impressoes": "impressoes",
    "cliques": "cliques",
    "unidades": "pedidos",
}

# (canal, métrica), como no histórico.
Medida = tuple[str, str]
VENDAS = (PERIODO, "vendas")
_DO_RELATORIO: dict[str, Medida] = {
    "vendas_afiliados": (AFILIADOS, "vendas"),
    "invest_afiliados": (AFILIADOS, "investimento"),
    "cliques_afiliados": (AFILIADOS, "cliques"),
    "pedidos_afiliados": (AFILIADOS, "pedidos"),
    "vendas_ads": (ADS, "vendas"),
    "invest_ads": (ADS, "investimento"),
    "impressoes": (ADS, "impressoes"),
    "cliques_ads": (ADS, "cliques"),
    "pedidos_ads": (ADS, "pedidos"),
    "vendas": VENDAS,
}
# (chave, rótulo, tipo, para onde é bom a variação ir, de onde sai)
LINHAS: tuple[tuple[str, str, str, str, Medida], ...] = (
    ("vendas_afiliados", "Vendas afiliados (R$)", "dinheiro", "sobe", (AFILIADOS, "vendas")),
    ("vendas_ads", "Vendas Ads (R$)", "dinheiro", "sobe", (ADS, "vendas")),
    ("impressoes_afiliados", "Impressões afiliados", "inteiro", "sobe", (AFILIADOS, "impressoes")),
    ("impressoes_ads", "Impressões Ads", "inteiro", "sobe", (ADS, "impressoes")),
    ("conversao_afiliados", "Conversão afiliados", "porcentagem", "sobe", (AFILIADOS, "conversao")),
    ("conversao_ads", "Conversão Ads", "porcentagem", "sobe", (ADS, "conversao")),
    (
        "invest_afiliados",
        "Investimento afiliados (R$)",
        "dinheiro",
        "neutro",
        (AFILIADOS, "investimento"),
    ),
    ("invest_ads", "Investimento Ads (R$)", "dinheiro", "neutro", (ADS, "investimento")),
    ("pct_investimento", "% investimento / vendas", "porcentagem", "desce", (PERIODO, "pct")),
    ("vendas_periodo", "Vendas no período (R$)", "dinheiro", "sobe", VENDAS),
)

# De quem é um número: um centro, ou todos os da conta quando ele só existe para ela inteira.
Donos = frozenset[UUID]
# Uma parte do número de uma conta; None = devia haver número e não há.
Parte = tuple[Donos, Decimal | None]
# (conta, medida) → dia → partes do dia.
PorDia = dict[tuple[UUID, Medida], dict[date, dict[Donos, Decimal | None]]]
# (conta, medida) → as partes de cada período.
Numeros = dict[tuple[UUID, Medida], list[list[Parte]]]
# Um período: medida → conta → partes. A venda dos pedidos vem somada, sem conta.
DoPeriodo = dict[Medida, dict[UUID | None, list[Parte]]]


# ───────────────────────────────────────────────────────────── períodos


@dataclass(frozen=True)
class Periodo:
    inicio: date
    fim: date
    rotulo: str

    @property
    def dias(self) -> list[date]:
        return [self.inicio + timedelta(days=i) for i in range((self.fim - self.inicio).days + 1)]


def _abertura(modo: str, dia: date) -> date:
    """O primeiro dia do período que contém `dia`."""
    if modo == "diario":
        return dia
    if modo == "semanal":
        return domingo_da_semana(dia)
    return dia.replace(day=16 if modo == "quinzenal" and dia.day > 15 else 1)


def periodos_fechados(modo: str, hoje: date) -> list[Periodo]:
    """Os 4 últimos períodos fechados antes de `hoje`, do mais antigo ao mais novo. PURA."""
    saida: list[Periodo] = []
    inicio = _abertura(modo, hoje)
    for _ in range(N_PERIODOS):
        fim = inicio - timedelta(days=1)
        inicio = _abertura(modo, fim)
        if modo == "diario":
            rotulo = f"{fim:%d/%m}"
        elif modo == "mensal":
            rotulo = f"{_MESES[fim.month - 1]}/{fim.year}"
        else:
            rotulo = f"{inicio:%d/%m} a {fim:%d/%m}"
        saida.insert(0, Periodo(inicio, fim, rotulo))
    return saida


# ───────────────────────────────────────────────────────────── leituras


def _todos(conta: ContaTabela) -> Donos:
    return frozenset(c.id for c in conta.centros)


def _conhecidos(conta: ContaTabela) -> Donos:
    """Os centros da conta de antes do histórico por dia. O centro novo só tem número por ele; até
    lá, o que é da conta fica nos outros centros dela."""
    return frozenset(c.id for c in conta.centros if departamento_do_centro(c.nome)) or _todos(conta)


def _separar_zeros(partes: Mapping[Donos, Decimal]) -> dict[Donos, Decimal]:
    """Zero na conta inteira é zero em cada centro dela."""
    saida: dict[Donos, Decimal] = defaultdict(Decimal)
    for donos, valor in partes.items():
        for d in [donos] if valor else [frozenset({c}) for c in donos]:
            saida[d] += valor
    return dict(saida)


def _fechar(
    por_dia: PorDia,
    contas: Mapping[UUID, ContaTabela],
    exigidos: Sequence[Sequence[date]],
    sem_ads: Iterable[UUID] = (),
) -> Numeros:
    """Soma os dias de cada período; faltou um dos `exigidos`, o período fica sem número. A conta de
    `sem_ads` vale 0 no Ads depois do último dia em que teve algum."""
    for conta_id in sem_ads:
        do_ads = [por_dia[(conta_id, (ADS, metrica))] for metrica in historico.METRICAS]
        ultimo = max(
            (d for dias in do_ads for d, partes in dias.items() if any(partes.values())),
            default=date.min,
        )
        for dias in do_ads:
            for d in chain(*exigidos):
                if d > ultimo:
                    dias.setdefault(d, {_conhecidos(contas[conta_id]): Decimal(0)})
    saida: Numeros = {}
    for (conta_id, medida), dias in por_dia.items():
        periodos: list[list[Parte]] = []
        for exigido in exigidos:
            if any(d not in dias for d in exigido):
                periodos.append([(_todos(contas[conta_id]), None)])
                continue
            soma: dict[Donos, Decimal] = defaultdict(Decimal)
            faltam: set[Donos] = set()
            for d in exigido:
                for donos, valor in dias[d].items():
                    if valor is None:
                        faltam.add(donos)
                    else:
                        soma[donos] += valor
            periodos.append([*_separar_zeros(soma).items(), *((donos, None) for donos in faltam)])
        saida[(conta_id, medida)] = periodos
    return saida


def _partes_da_linha(
    conta: ContaTabela, grupos: Mapping[str, Decimal | None]
) -> dict[Donos, Decimal]:
    """Os grupos do relatório (mala, celular, eletro) nos centros da conta. Ele só separa o eletro;
    o resto é de Celular e, se a conta tiver, de Mala. Sem um dos dois números, não separou."""
    centros = {departamento_do_centro(c.nome): c.id for c in conta.centros}
    celular = grupos.get("celular")
    # Sem a linha Eletro: a conta não teve nada de eletro.
    eletro = grupos.get("eletro", Decimal(0))
    if {"celular", "eletro"} <= centros.keys() and celular is not None and eletro is not None:
        do_eletro = frozenset({centros["eletro"]})
        return {_conhecidos(conta) - do_eletro: celular, do_eletro: eletro}
    return {_conhecidos(conta): sum((v for v in grupos.values() if v is not None), Decimal(0))}


async def _dos_relatorios(
    session: AsyncSession,
    plataforma: str,
    contas: Mapping[UUID, ContaTabela],
    semanas: Sequence[Periodo],
    sem_ads: Iterable[UUID],
) -> Numeros:
    """Os números das semanas, conta a conta, dos relatórios semanais prontos."""
    e = ConferenciaShopeeExecucao
    relatorios = (
        await session.execute(
            select(e.relatorio)
            .where(
                e.plataforma == plataforma,
                e.tipo == "semanal",
                e.status == "pronto",
                e.relatorio.is_not(None),
                e.criado_em > datetime.combine(semanas[0].fim, time.max, tzinfo=FUSO),
            )
            .order_by(e.criado_em.desc())
        )
    ).scalars()
    por_semana: PorDia = defaultdict(dict)
    for rel in relatorios:
        posicao = {(s["inicio"], s["fim"]): i for i, s in enumerate(rel["semanas"])}
        for semana in semanas:
            i = posicao.get((semana.inicio.isoformat(), semana.fim.isoformat()))
            if i is None:
                continue
            achados: dict[tuple[UUID, Medida], dict[str, Decimal | None]] = defaultdict(dict)
            for grupo in rel["grupos"]:
                for linha in grupo["linhas"]:
                    conta_id = UUID(linha["conta_id"]) if linha["conta_id"] else None
                    if conta_id not in contas or linha["status"] not in calculo.STATUS_COM_DADOS:
                        continue
                    for chave, medida in _DO_RELATORIO.items():
                        valor = linha["semanas"][i].get(chave)
                        grupos = achados[(conta_id, medida)]
                        grupos[grupo["chave"]] = None if valor is None else Decimal(str(valor))
                        # A conta pode não ter a linha Eletro e ter eletro que não se separou.
                        itens = calculo._NOME_SECAO[calculo._SECOES[chave][2]]
                        aviso = f"{rel['semanas'][i]['rotulo']}: sem os itens de {itens} "
                        if any(a.startswith(aviso) for a in linha["avisos"]):
                            grupos["eletro"] = None
            for (conta_id, medida), grupos in achados.items():
                # O relatório mais novo vem primeiro: o que ele não tem sai do anterior.
                if any(v is not None for v in grupos.values()):
                    por_semana[(conta_id, medida)].setdefault(
                        semana.inicio, _partes_da_linha(contas[conta_id], grupos)
                    )
    return _fechar(por_semana, contas, [[s.inicio] for s in semanas], sem_ads)


async def _do_historico(
    session: AsyncSession,
    plataforma: str,
    contas: Mapping[UUID, ContaTabela],
    periodos: Sequence[Periodo],
) -> tuple[Numeros, list[datetime]]:
    """Os números do histórico por dia e as horas em que foram lidos."""
    por_dia: PorDia = defaultdict(lambda: defaultdict(lambda: defaultdict(Decimal)))
    lidos = []
    for linha in await historico.ler(
        session, plataforma, list(contas), periodos[0].inicio, periodos[-1].fim
    ):
        lidos.append(linha.lido_em)
        if linha.centro == historico.CENTRO_FORA:  # nunca no Geral
            continue
        if linha.centro == historico.CENTRO_SO_CONTA:
            donos = _todos(contas[linha.conta_id])
        else:
            donos = frozenset({UUID(str(linha.centro))})
        for metrica in historico.METRICAS:
            valor = getattr(linha, metrica)
            if valor is not None:
                por_dia[(linha.conta_id, (linha.canal, metrica))][linha.dia][donos] += valor
    for (conta_id, _), dias in por_dia.items():
        for partes in dias.values():
            # Quem grava manda 0 no centro sem movimento: centro sem número não foi lido.
            com_numero = frozenset().union(*(donos for donos in partes if len(donos) == 1))
            if com_numero:
                faltam = _todos(contas[conta_id]) - com_numero
                partes |= {frozenset({c}): None for c in faltam}
    return _fechar(por_dia, contas, [p.dias for p in periodos]), lidos


async def _ads_ml_por_dia(
    session: AsyncSession,
    contas: Mapping[UUID, ContaTabela],
    periodos: Sequence[Periodo],
    sem_ads: Iterable[UUID],
) -> tuple[Numeros, list[datetime]]:
    """O Ads por dia do ML e a hora da última coleta dele."""
    dona = await ads_ml.contas_de_ads(session, contas.values())
    gravados = await ads_ml.ler(session, dona, periodos[0].inicio, periodos[-1].fim)
    m = MarketingMetric
    por_dia: PorDia = defaultdict(lambda: defaultdict(lambda: defaultdict(Decimal)))
    for linha in (
        await session.execute(
            select(
                m.account_id,
                m.timestamp,
                m.spend.label("gasto_ads"),
                m.impressions.label("impressoes"),
                m.clicks.label("cliques"),
            ).where(
                m.account_id.in_(dona),
                # A linha do dia: 12:00 UTC, intensity 0.
                m.intensity == 0,
                m.timestamp >= datetime.combine(periodos[0].inicio, time(0), tzinfo=UTC),
                m.timestamp <= datetime.combine(periodos[-1].fim, time.max, tzinfo=UTC),
            )
        )
    ).all():
        dia = linha.timestamp.astimezone(UTC).date()
        if dia < ADS_ML_DESDE:
            continue
        conta = dona[linha.account_id]
        gravado = gravados.get((linha.account_id, dia), ads_ml.Dia({}, None))
        # Impressões e cliques são os de marketing_metrics, que toda coleta grava; a divisão só vale
        # se fecha com eles.
        total = {
            "gasto_ads": linha.gasto_ads,
            **gravado.total,
            "impressoes": linha.impressoes,
            "cliques": linha.cliques,
        }
        gravado = replace(gravado, total=total)
        for coluna, valor in total.items():
            partes = gravado.partes(coluna) if len(conta.centros) > 1 else None
            do_dia = por_dia[(conta.conta.id, (ADS, _ADS_ML_POR_DIA[coluna]))][dia]
            for centro, parte in (partes or {historico.CENTRO_SO_CONTA: valor}).items():
                so_conta = centro == historico.CENTRO_SO_CONTA
                donos = _conhecidos(conta) if so_conta else frozenset({UUID(centro)})
                do_dia[donos] += Decimal(str(parte))
    lido_em = (
        await session.execute(
            select(func.max(MarketingAccount.sync_ok_em)).where(MarketingAccount.id.in_(dona))
        )
    ).scalar_one()
    numeros = _fechar(por_dia, contas, [p.dias for p in periodos], sem_ads)
    return numeros, [lido_em] if lido_em else []


async def _dos_pedidos(
    session: AsyncSession,
    plataforma: str,
    contas: Sequence[ContaTabela],
    periodos: Sequence[Periodo],
    celular_e_eletro: Donos,
) -> list[dict[UUID | None, list[Parte]]]:
    """Vendas no período pelos pedidos (ML, Amazon e TikTok), de cada período."""
    ultimo_pedido = await vendas_bling.ultimo_dia_do_espelho(session)
    com_loja = set(
        (
            await session.execute(
                select(StoreInfo.id).where(
                    StoreInfo.id.in_([c.store_info_id for c in contas]),
                    StoreInfo.bling_store_id.is_not(None),
                )
            )
        ).scalars()
    )
    sem_loja = {c.conta.id: [(_todos(c), None)] for c in contas if c.store_info_id not in com_loja}
    departamento = {c.id: departamento_do_centro(c.nome) for conta in contas for c in conta.centros}
    saida: list[dict[UUID | None, list[Parte]]] = []
    for periodo in periodos:
        if ultimo_pedido is None or periodo.fim > ultimo_pedido:
            saida.append({None: [(frozenset(departamento), None)]})
            continue
        juntos = celular_e_eletro if periodo.inicio < VENDA_SEPARADA_DESDE else frozenset()
        por_centro = await vendas.vendas_por_centro(
            session, plataforma, contas, periodo.inicio, periodo.fim
        )
        partes: list[Parte] = [
            (juntos if centro in juntos else frozenset({centro}), valor)
            for centro, valor in por_centro.items()
            # Centro novo em conta de outro centro sai zerado: a divisão dos itens não o conhece.
            if valor or departamento[centro]
        ]
        saida.append({None: partes, **sem_loja})
    return saida


# ───────────────────────────────────────────────────────────── contas


def _da_conta(partes: Sequence[Parte], centros: Donos) -> Decimal | None:
    """O número de uma conta nestes centros (0 se nada é deles). None: faltou número, ou há número
    que também é de um centro que ficou de fora."""
    dentro = [(donos, valor) for donos, valor in partes if not donos.isdisjoint(centros)]
    valores = [valor for _, valor in dentro if valor is not None]
    # Com a conta inteira dentro, o centro não lido não falta: o que é dele está nos outros dela.
    inteira = valores and len(dentro) == len(partes)
    if any(not donos <= centros or (valor is None and not inteira) for donos, valor in dentro):
        return None
    return sum(valores, Decimal(0))


def _soma(contas: Iterable[Sequence[Parte]], centros: Donos) -> Decimal | None:
    """A soma das contas que têm algo destes centros. None: nenhuma tem, ou faltou número."""
    valores = [
        _da_conta(partes, centros)
        for partes in contas
        if any(not donos.isdisjoint(centros) for donos, _ in partes)
    ]
    return None if not valores or None in valores else sum(valores, Decimal(0))


def _valor(medida: Medida, partes: DoPeriodo, centros: Donos) -> Decimal | None:
    """O número de uma linha nestes centros, sem arredondar."""
    canal, metrica = medida
    if metrica == "conversao":
        # Só entra a conta com clique nestes centros.
        cliques = {
            conta: dela
            for conta, dela in partes[(canal, "cliques")].items()
            if _da_conta(dela, centros) != 0
        }
        pedidos = [partes[(canal, "pedidos")][conta] for conta in cliques]
        return calculo.conversao_de(_soma(pedidos, centros), _soma(cliques.values(), centros))
    if metrica == "pct":
        invest = [
            *partes[(AFILIADOS, "investimento")].values(),
            *partes[(ADS, "investimento")].values(),
        ]
        com_invest = centros & frozenset(chain(*(donos for dela in invest for donos, _ in dela)))
        return calculo.pct_de(_soma(invest, centros), _soma(partes[VENDAS].values(), com_invest))
    return _soma(partes[medida].values(), centros)


def variacao(ultimo: Decimal | None, anterior: Decimal | None, tipo: str) -> float | None:
    """Do período anterior para o último: p.p. nas porcentagens, % no resto. PURA."""
    if ultimo is None or anterior is None:
        return None
    if tipo == "porcentagem":
        v = calculo.meio_para_cima(ultimo - anterior, 2)
    elif anterior == 0:
        return None
    else:
        v = calculo.meio_para_cima((ultimo - anterior) / abs(anterior) * 100, 1)
    return float(v) + 0.0  # -0,0 vira 0


def _arredondar(valor: Decimal | None, tipo: str) -> float | int | None:
    if valor is None:
        return None
    if tipo == "inteiro":
        return int(calculo.meio_para_cima(valor, 0))
    return float(calculo.meio_para_cima(valor, 2))


# ───────────────────────────────────────────────────────────── a resposta


async def montar(
    session: AsyncSession,
    plataforma: str,
    modo: str,
    centros: str | None,
    agora: datetime,
    departamentos: Collection[str] | None = None,
) -> dict[str, Any]:
    """O Resumo pronto. `centros`: os pedidos, separados por vírgula, pelo id da raiz ou pelo slug
    do departamento (M-1000: a tela manda o slug, que todo mundo tem; None = todos; vazio, nenhum).
    `departamentos` (M-1000): os slugs da cerca dos centros de custo da pessoa
    (centro_custo_acesso.da_pessoa; None = sem cerca): só eles entram, também no Geral; o pedido de
    fora é ignorado e, se de tudo o que foi pedido nada é dela, 403 centro_nao_permitido."""
    hoje = no_fuso(agora).date()
    periodos = periodos_fechados(modo, hoje)
    # Os centros da barra da Tabela de Preços: "Catálogo" não é um deles.
    raizes = (
        await session.execute(
            select(Segment.id, Segment.name, Segment.slug).where(
                Segment.parent_id.is_(None), Segment.active.is_(True), Segment.slug != "catalogo"
            )
        )
    ).all()
    marcados = None if centros is None else centros.split(",")
    pedidos = sorted(
        (
            r
            for r in raizes
            if (marcados is None or str(r.id) in marcados or r.slug in marcados)
            and (departamentos is None or r.slug in departamentos)
        ),
        key=lambda r: sem_acento(r.name),
    )
    if departamentos is not None and not pedidos and any(m.strip() for m in marcados or ()):
        raise centro_custo_acesso.recusa()
    todos: Donos = frozenset(r.id for r in pedidos)

    contas = [
        c
        for c in await contas_com_tabela(session, plataforma)
        if c.marcada and not todos.isdisjoint(_todos(c))
    ]
    por_id = {c.conta.id: c for c in contas if c.conta is not None}
    situacoes = await situacao_das_contas(session, plataforma, list(por_id), hoje)
    lidas: set[UUID] = set()
    if plataforma != "shopee":
        # A venda sai dos pedidos, de qualquer dia: basta a conta estar sendo lida.
        lidas = {
            conta_id
            for conta_id, s in situacoes.items()
            if s.na_rodada
            or any(i <= periodos[-1].fim and f >= periodos[0].inicio for i, f in s.semanas)
        }
    sem_ads = [i for i in lidas if situacoes[i].sem_ads]
    numeros: Numeros = {}
    horas: list[datetime] = []
    if modo == "semanal" and plataforma in ("shopee", "ml"):
        numeros |= await _dos_relatorios(session, plataforma, por_id, periodos, sem_ads)
    elif plataforma == "ml":
        ads, horas = await _ads_ml_por_dia(session, por_id, periodos, sem_ads)
        numeros |= ads
    if (plataforma, modo) != ("shopee", "semanal"):
        do_dia, lidos = await _do_historico(session, plataforma, por_id, periodos)
        numeros |= do_dia
        horas += lidos

    canais = {(conta_id, canal) for conta_id, (canal, _) in numeros}
    lidas |= {conta_id for conta_id, _ in canais}
    # O que toda conta lida tem de ter: a venda e, no ML, o Ads.
    sempre = (PERIODO, ADS) if plataforma == "ml" else (PERIODO,)
    canais |= {(conta_id, canal) for conta_id in lidas for canal in sempre}
    for conta_id, canal in canais:
        for metrica in historico.METRICAS:
            numeros.setdefault(
                (conta_id, (canal, metrica)), [[(_todos(por_id[conta_id]), None)]] * N_PERIODOS
            )

    contas_lidas = [por_id[i] for i in lidas]
    lidos_em = [*horas, *(s.rodada_em for i, s in situacoes.items() if i in lidas and s.rodada_em)]
    atualizado_em = no_fuso(max(lidos_em)) if lidos_em else None
    sem_leitura = frozenset().union(*map(_todos, contas)) - frozenset().union(
        *map(_todos, contas_lidas)
    )
    colunas = {**{str(r.id): frozenset({r.id}) for r in pedidos}, GERAL: todos}
    partes_por_periodo: list[DoPeriodo] = []
    for i in range(N_PERIODOS):
        do_periodo: DoPeriodo = defaultdict(dict)
        for (conta_id, medida), dela in numeros.items():
            do_periodo[medida][conta_id] = dela[i]
        partes_por_periodo.append(do_periodo)
    if plataforma != "shopee":
        celular_e_eletro = frozenset(r.id for r in raizes if r.slug in ("celular", "eletro"))
        dos_pedidos = await _dos_pedidos(
            session, plataforma, contas_lidas, periodos, celular_e_eletro
        )
        for do_periodo, venda in zip(partes_por_periodo, dos_pedidos, strict=True):
            do_periodo[VENDAS] = venda

    linhas = []
    for chave, rotulo, tipo, bom, medida in LINHAS:
        valores = [
            {
                coluna: _valor(medida, p, ids) if ids.isdisjoint(sem_leitura) else None
                for coluna, ids in colunas.items()
            }
            for p in partes_por_periodo
        ]
        linhas.append(
            {
                "chave": chave,
                "rotulo": rotulo,
                "tipo": tipo,
                "bom": bom,
                "valores": [{c: _arredondar(v, tipo) for c, v in p.items()} for p in valores],
                "variacao": {
                    "unidade": "p.p." if tipo == "porcentagem" else "%",
                    "valores": {c: variacao(valores[-1][c], valores[-2][c], tipo) for c in colunas},
                },
            }
        )
    motivos = {conta_id: s.motivo for conta_id, s in situacoes.items()}
    anterior, ultimo = (p.rotulo.replace(" a ", "–") for p in periodos[-2:])
    return {
        "plataforma": plataforma,
        "plataforma_nome": plataformas.ROTULO[plataforma],
        "modo": modo,
        "modo_nome": MODOS[modo],
        "atualizado_em": atualizado_em.isoformat() if atualizado_em else None,
        "atualizado_texto": "Atualizado em "
        + (f"{atualizado_em:%d/%m/%Y às %H:%M}" if atualizado_em else "—"),
        "centros": [{"id": str(r.id), "nome": r.name} for r in pedidos],
        "periodos": [
            {"inicio": p.inicio.isoformat(), "fim": p.fim.isoformat(), "rotulo": p.rotulo}
            for p in periodos
        ],
        "variacao_rotulo": f"Variação ({ultimo} × {anterior})",
        "linhas": linhas,
        "fora": [
            {"conta": c.nome, "motivo": motivos.get(c.conta.id) if c.conta else None}
            for c in contas
            if c.conta is None or c.conta.id not in lidas
        ],
    }
