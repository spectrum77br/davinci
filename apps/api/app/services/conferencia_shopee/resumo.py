"""O Resumo da Conferência: 10 linhas nos 4 últimos períodos fechados (M-426, 04/12/2026).

`montar` devolve pronto o que a tela e o Excel mostram, por centro de custo e no Geral (só os
centros pedidos). De onde vem cada número:

  • Vendas no período: ML, Amazon e TikTok = os pedidos (vendas.py); Shopee = só o robô do Mac.
  • Shopee e Ads do ML no modo semanal: o relatório semanal, conta a conta (o mais novo que tem o
    número da semana).
  • Ads do ML nos outros modos: o Ads por dia do Marketing (só investimento, impressões e cliques).
  • Todo o resto: o histórico por dia (historico.py). Sem linha lá, sem número aqui.

Quando não há número (null, a tela mostra "—"):

  • conta sem leitura nos 4 períodos: fora de todas as linhas (lista `fora`);
  • número que a conta tem em alguns períodos e não em outros: onde faltou, null no centro dela e no
    Geral. Período com parte dos dias é período sem número;
  • número que a conta não tem em período nenhum (afiliados da Amazon, conta sem Ads): ela não entra
    na linha e não trava o Geral. No Ads do ML a falta é de leitura e trava, menos a conta sem
    Mercado Ads, que vale 0;
  • centro com conta e nenhuma lida: null no Geral;
  • número só da conta inteira, em conta de dois centros: null nos dois, e no Geral só com os dois
    pedidos.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    ConferenciaShopeeExecucao,
    MarketingAccount,
    MarketingMetric,
    Segment,
)
from app.services import faturamento_contas
from app.services.conferencia_shopee import calculo, historico, plataformas, vendas
from app.services.conferencia_shopee.classificacao import sem_acento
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
_ADS_ML_POR_DIA = {"investimento": "spend", "impressoes": "impressions", "cliques": "clicks"}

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
# Uma parte da soma; None = devia haver número e não há.
Parte = tuple[Donos, Decimal | None]
# (conta, medida) → dia → partes do dia.
PorDia = dict[tuple[UUID, Medida], dict[date, dict[Donos, Decimal]]]
# (conta, medida) → as partes de cada período; None = período sem número.
Numeros = dict[tuple[UUID, Medida], Sequence[Mapping[Donos, Decimal] | None]]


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


def _fechar(por_dia: PorDia, exigidos: Sequence[Sequence[date]]) -> Numeros:
    """Soma os dias de cada período; faltou um dos `exigidos`, o período fica sem número."""
    saida: Numeros = {}
    for chave, dias in por_dia.items():
        periodos: list[dict[Donos, Decimal] | None] = []
        for exigido in exigidos:
            if any(d not in dias for d in exigido):
                periodos.append(None)
                continue
            soma: dict[Donos, Decimal] = defaultdict(Decimal)
            for d in exigido:
                for donos, valor in dias[d].items():
                    soma[donos] += valor
            periodos.append(_separar_zeros(soma))
        saida[chave] = periodos
    return saida


def _partes_da_linha(conta: ContaTabela, grupos: Mapping[str, Decimal]) -> dict[Donos, Decimal]:
    """Os grupos do relatório (mala, celular, eletro) nos centros da conta. Só a conta de Celular e
    Eletro vem separada; sem a linha Celular, o relatório não separou."""
    centros = {departamento_do_centro(c.nome): c.id for c in conta.centros}
    if "celular" in grupos and "celular" in centros and "eletro" in centros:
        return {
            frozenset({centros["celular"]}): grupos["celular"],
            # Sem a linha Eletro: a conta não teve nada de eletro.
            frozenset({centros["eletro"]}): grupos.get("eletro", Decimal(0)),
        }
    return {_conhecidos(conta): sum(grupos.values(), Decimal(0))}


async def _dos_relatorios(
    session: AsyncSession,
    plataforma: str,
    contas: Mapping[UUID, ContaTabela],
    semanas: Sequence[Periodo],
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
            achados: dict[tuple[UUID, Medida], dict[str, Decimal]] = defaultdict(dict)
            for grupo in rel["grupos"]:
                for linha in grupo["linhas"]:
                    conta_id = UUID(linha["conta_id"]) if linha["conta_id"] else None
                    if conta_id not in contas or linha["status"] not in calculo.STATUS_COM_DADOS:
                        continue
                    for chave, medida in _DO_RELATORIO.items():
                        valor = linha["semanas"][i].get(chave)
                        if valor is not None:
                            achados[(conta_id, medida)][grupo["chave"]] = Decimal(str(valor))
            for (conta_id, medida), grupos in achados.items():
                # O relatório mais novo vem primeiro: o que ele não tem sai do anterior.
                por_semana[(conta_id, medida)].setdefault(
                    semana.inicio, _partes_da_linha(contas[conta_id], grupos)
                )
    return _fechar(por_semana, [[s.inicio] for s in semanas])


async def _do_historico(
    session: AsyncSession,
    plataforma: str,
    contas: Mapping[UUID, ContaTabela],
    periodos: Sequence[Periodo],
) -> tuple[Numeros, list[datetime]]:
    """Os números do histórico por dia e as horas em que foram lidos."""
    por_dia: PorDia = defaultdict(lambda: defaultdict(lambda: defaultdict(Decimal)))
    # Os centros que vieram sem número no dia.
    vazios: dict[tuple[UUID, Medida, date], set[UUID]] = defaultdict(set)
    lidos = []
    for linha in await historico.ler(
        session, plataforma, list(contas), periodos[0].inicio, periodos[-1].fim
    ):
        lidos.append(linha.lido_em)
        if linha.centro == historico.CENTRO_SO_CONTA:
            donos = _todos(contas[linha.conta_id])
        elif linha.centro == historico.CENTRO_FORA:
            donos = frozenset()
        else:
            donos = frozenset({UUID(str(linha.centro))})
        for metrica in historico.METRICAS:
            medida = (linha.canal, metrica)
            valor = getattr(linha, metrica)
            if valor is not None:
                por_dia[(linha.conta_id, medida)][linha.dia][donos] += valor
            elif linha.centro != historico.CENTRO_SO_CONTA:
                vazios[(linha.conta_id, medida, linha.dia)] |= donos
    for (conta_id, medida), dias in por_dia.items():
        for dia, partes in list(dias.items()):
            # Dia lido: o centro sem linha não teve movimento; com a linha vazia, não foi lido.
            faltam = _todos(contas[conta_id]).difference(*partes)
            if faltam & vazios[(conta_id, medida, dia)]:
                del dias[dia]
                continue
            partes.pop(frozenset(), None)  # fora dos centros: nunca no Geral
            partes |= {frozenset({c}): Decimal(0) for c in faltam}
    return _fechar(por_dia, [p.dias for p in periodos]), lidos


async def _ads_ml_por_dia(
    session: AsyncSession, contas: Mapping[UUID, ContaTabela], periodos: Sequence[Periodo]
) -> tuple[Numeros, list[datetime]]:
    """O Ads por dia do ML (só o total da conta) e a hora da última coleta dele."""
    das_lojas = await faturamento_contas.contas_ads_das_lojas(
        session, await faturamento_contas.integracoes_das_lojas(session)
    )
    dona = {
        ads: conta_id
        for conta_id, conta in contas.items()
        for ads in das_lojas.get(conta.store_info_id, [])
    }
    m = MarketingMetric
    por_dia: PorDia = defaultdict(lambda: defaultdict(lambda: defaultdict(Decimal)))
    for linha in (
        await session.execute(
            select(m.account_id, m.timestamp, m.spend, m.impressions, m.clicks).where(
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
        conta_id = dona[linha.account_id]
        for metrica, coluna in _ADS_ML_POR_DIA.items():
            por_dia[(conta_id, (ADS, metrica))][dia][_conhecidos(contas[conta_id])] += Decimal(
                str(getattr(linha, coluna))
            )
    lido_em = (
        await session.execute(
            select(func.max(MarketingAccount.sync_ok_em)).where(MarketingAccount.id.in_(dona))
        )
    ).scalar_one()
    return _fechar(por_dia, [p.dias for p in periodos]), [lido_em] if lido_em else []


async def _dos_pedidos(
    session: AsyncSession, plataforma: str, contas: Sequence[ContaTabela], periodo: Periodo
) -> list[Parte]:
    """Vendas no período pelos pedidos (ML, Amazon e TikTok)."""
    por_centro = await vendas.vendas_por_centro(
        session, plataforma, contas, periodo.inicio, periodo.fim
    )
    departamento = {c.id: departamento_do_centro(c.nome) for conta in contas for c in conta.centros}
    juntos: Donos = frozenset()
    if periodo.inicio < VENDA_SEPARADA_DESDE:
        juntos = frozenset(c for c, dep in departamento.items() if dep in ("celular", "eletro"))
    partes: dict[Donos, Decimal] = defaultdict(Decimal)
    for centro, valor in por_centro.items():
        # Centro novo em conta de outro centro sai zerado: a divisão dos itens não o conhece.
        if valor or departamento[centro]:
            partes[juntos if centro in juntos else frozenset({centro})] += valor
    return list(_separar_zeros(partes).items())


# ───────────────────────────────────────────────────────────── contas


def _soma(partes: Iterable[Parte], centros: Donos) -> Decimal | None:
    """A soma do que é destes centros. None: nada é deles, faltou número, ou há número que também é
    de um centro que ficou de fora."""
    total = None
    for donos, valor in partes:
        if donos.isdisjoint(centros):
            continue
        if valor is None or not donos <= centros:
            return None
        total = (total or Decimal(0)) + valor
    return total


def _partes_do_periodo(
    numeros: Numeros, contas: Mapping[UUID, ContaTabela], i: int
) -> dict[Medida, list[Parte]]:
    """medida → as partes do período `i`, com os pedidos e cliques da conversão à parte: só de quem
    tem os dois e cliques > 0."""
    saida: dict[Medida, list[Parte]] = defaultdict(list)
    for (conta_id, medida), periodos in numeros.items():
        partes = periodos[i]
        saida[medida] += [(_todos(contas[conta_id]), None)] if partes is None else partes.items()
        canal, metrica = medida
        cliques = numeros.get((conta_id, (canal, "cliques")))
        if metrica != "pedidos" or cliques is None:
            continue
        if partes is None or cliques[i] is None:
            saida[(canal, "conversao")].append((_todos(contas[conta_id]), None))
            continue
        for donos, n in cliques[i].items():
            pedidos = _soma(partes.items(), donos)
            if n > 0 and pedidos is not None:
                saida[(canal, "conversao")].append((donos, n))
                saida[(canal, "conversao_pedidos")].append((donos, pedidos))
    return saida


def _valor(medida: Medida, partes: Mapping[Medida, list[Parte]], centros: Donos) -> Decimal | None:
    """O número de uma linha nestes centros, sem arredondar."""
    canal, metrica = medida
    if metrica == "conversao":
        return calculo.conversao_de(
            _soma(partes.get((canal, "conversao_pedidos"), []), centros),
            _soma(partes.get(medida, []), centros),
        )
    if metrica == "pct":
        invest = [
            *partes.get((AFILIADOS, "investimento"), []),
            *partes.get((ADS, "investimento"), []),
        ]
        com_invest = frozenset(c for c in centros if any(c in donos for donos, _ in invest))
        return calculo.pct_de(_soma(invest, centros), _soma(partes.get(VENDAS, []), com_invest))
    return _soma(partes.get(medida, []), centros)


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
    session: AsyncSession, plataforma: str, modo: str, centros: str | None, agora: datetime
) -> dict[str, Any]:
    """O Resumo pronto. `centros`: os ids pedidos, separados por vírgula (None = todos)."""
    hoje = no_fuso(agora).date()
    periodos = periodos_fechados(modo, hoje)
    # Os centros da barra da Tabela de Preços: "Catálogo" não é um deles.
    raizes = (
        await session.execute(
            select(Segment.id, Segment.name).where(
                Segment.parent_id.is_(None), Segment.active.is_(True), Segment.slug != "catalogo"
            )
        )
    ).all()
    marcados = None if centros is None else centros.split(",")
    pedidos = sorted(
        (r for r in raizes if marcados is None or str(r.id) in marcados),
        key=lambda r: sem_acento(r.name),
    )
    todos: Donos = frozenset(r.id for r in pedidos)

    contas = [
        c
        for c in await contas_com_tabela(session, plataforma)
        if c.marcada and not todos.isdisjoint(_todos(c))
    ]
    por_id = {c.conta.id: c for c in contas if c.conta is not None}
    situacoes = await situacao_das_contas(session, plataforma, list(por_id), hoje)
    numeros: Numeros = {}
    horas: list[datetime] = []
    if modo == "semanal" and plataforma in ("shopee", "ml"):
        numeros |= await _dos_relatorios(session, plataforma, por_id, periodos)
    elif plataforma == "ml":
        ads, horas = await _ads_ml_por_dia(session, por_id, periodos)
        numeros |= ads
    if (plataforma, modo) != ("shopee", "semanal"):
        do_dia, lidos = await _do_historico(session, plataforma, por_id, periodos)
        numeros |= do_dia
        horas += lidos

    lidas = {conta_id for conta_id, _ in numeros}
    if plataforma != "shopee":
        # A venda sai dos pedidos, de qualquer dia: basta a conta estar sendo lida.
        lidas |= {
            conta_id
            for conta_id, s in situacoes.items()
            if s.em_dia
            or any(i <= periodos[-1].fim and f >= periodos[0].inicio for i, f in s.semanas)
        }
    if plataforma == "ml":
        metricas = ("vendas", "impressoes", "cliques", "pedidos", "investimento")
        for conta_id in lidas:
            sem_ads = conta_id in situacoes and situacoes[conta_id].sem_ads
            partes = (
                _separar_zeros({_conhecidos(por_id[conta_id]): Decimal(0)}) if sem_ads else None
            )
            for metrica in metricas if modo == "semanal" else _ADS_ML_POR_DIA:
                numeros.setdefault((conta_id, (ADS, metrica)), [partes] * N_PERIODOS)

    contas_lidas = [por_id[i] for i in lidas]
    lidos_em = [*horas, *(s.lida_em for i, s in situacoes.items() if i in lidas and s.lida_em)]
    atualizado_em = no_fuso(max(lidos_em)) if lidos_em else None
    sem_leitura = frozenset().union(*map(_todos, contas)) - frozenset().union(
        *map(_todos, contas_lidas)
    )
    colunas = {**{str(r.id): frozenset({r.id}) for r in pedidos}, GERAL: todos}
    partes_por_periodo = []
    for i, periodo in enumerate(periodos):
        do_periodo = _partes_do_periodo(numeros, por_id, i)
        if plataforma != "shopee":
            do_periodo[VENDAS] = await _dos_pedidos(session, plataforma, contas_lidas, periodo)
        partes_por_periodo.append(do_periodo)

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
        "plataforma_nome": {**plataformas.ROTULO, "tiktok": "TikTok"}[plataforma],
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
