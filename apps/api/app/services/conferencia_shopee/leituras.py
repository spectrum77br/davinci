"""As leituras do robô do Mac que enchem o histórico por dia (M-435 a M-437, 04/12/2026).

Ads da Amazon, afiliados do Mercado Livre e TikTok não têm API: o robô lê a página da conta pelo
perfil do AdsPower, os últimos dias de cada vez, e manda os números do dia. Aqui eles se dividem por
centro de custo (leituras_centros) e vão para o histórico (historico). A leitura não monta relatório
nem manda Threema: a rodada da Conferência é outra coisa.

Cada leitura é uma coleta SEM rodada (migration 0563), uma por conta:

  • `diaria` — a agenda abre na hora da chave CONFERENCIA_LEITURAS, e o Atualizar também
    (fila.criar_execucao). Plataforma fora da chave: nada abre e nada sai para o robô;
  • `carga`  — o passado, por conta e mês, aberta à mão (scripts/conferencia_leituras.py). Sai só de
    noite, depois das diárias, e não depende da chave.

Uma leitura por vez em todo o AdsPower, e nunca com a Shopee coletando (`lease`). A coleta guarda o
status, o erro e `dados.sem_ads`; a plataforma dela é a da conta.

O contrato com o robô está em routers/marketing_conferencia_leituras. Nada aqui faz commit.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, datetime, time, timedelta
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import and_, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import (
    ConferenciaShopeeColeta,
    ConferenciaShopeeConta,
    ConferenciaShopeeExecucao,
    Integration,
)
from app.security.cipher import decrypt_json
from app.services.conferencia_shopee import (
    calculo,
    centros,
    classificacao,
    fila,
    historico,
    leituras_centros,
    periodos,
)
from app.services.conferencia_shopee.coletores import Semana
from app.services.conferencia_shopee.coletores.ml import _skus_dos_itens
from app.services.conferencia_shopee.contas_tabela import ContaTabela, contas_com_tabela
from app.services.marketplaces.tiktok import TikTokClient
from app.services.sku_tags import z_do_centro

logger = structlog.get_logger()

# Quantos dias cada leitura diária relê, até ontem: os números ainda mudam depois.
DIAS = {"amazon": 14, "ml": 30, "tiktok": 31}
# Perto da rodada da Shopee e do robô de horários do Ads, que usam os mesmos perfis.
PAUSAS = ((time(13, 15), time(13, 35)), (time(17, 30), time(18, 30)))
CARGA_DAS, CARGA_ATE = time(19), time(5)

FONTE = "robo_mac"
ERRO_SEM_PERFIL = "conta sem perfil do AdsPower"
ERRO_FORA_DA_LISTA = "conta fora da conferência"
ERRO_OUTRA_LOJA = "o perfil abriu a loja de outra conta"
ERRO_LOJA_SEM_CONFERIR = "não deu para conferir se a loja do perfil é a da conta"


def horas() -> dict[str, time]:
    """{plataforma: hora} da chave CONFERENCIA_LEITURAS. Pedaço torto fica de fora, com aviso."""
    saida = {}
    for parte in filter(None, get_settings().conferencia_leituras.replace(" ", "").split(";")):
        plataforma, _, hora = parte.partition("=")
        try:
            if plataforma not in DIAS:
                raise ValueError(plataforma)
            saida[plataforma] = time.fromisoformat(hora)
        except ValueError:
            logger.error("conferencia_leituras_chave_torta", parte=parte)
    return saida


async def _contas(session: AsyncSession, plataforma: str) -> dict[UUID, ContaTabela]:
    """As contas lidas: marcadas na Conferência e com tabela em Contas, A–Z."""
    return {
        t.conta.id: t
        for t in await contas_com_tabela(session, plataforma)
        if t.conta is not None and t.conta.ativo
    }


async def _travar(session: AsyncSession) -> None:
    """Uma abertura ou entrega de leitura de cada vez, até o fim da transação."""
    await session.execute(text("SELECT pg_advisory_xact_lock(hashtext('conferencia_leituras'))"))


# ───────────────────────────────────────────────────────────── abrir


def _por_na_fila(
    coleta: ConferenciaShopeeColeta,
    conta: ConferenciaShopeeConta,
    de: date,
    ate: date,
    criado_em: datetime,
) -> None:
    coleta.conta_id, coleta.nome, coleta.grupo = conta.id, conta.nome, conta.grupo
    coleta.adspower_user_id = conta.adspower_user_id
    coleta.de, coleta.ate, coleta.criado_em = de, ate, criado_em
    coleta.status, coleta.erro, coleta.concluido_em = "pendente", None, None
    coleta.tentativas = coleta.adiamentos = coleta.adiamentos_perfil = 0
    coleta.disponivel_apos = coleta.claimed_at = None
    if not conta.adspower_user_id:
        coleta.status, coleta.erro, coleta.concluido_em = "erro", ERRO_SEM_PERFIL, criado_em


async def abrir(session: AsyncSession, plataforma: str, agora: datetime) -> int:
    """Uma leitura diária por conta da plataforma; devolve quantas. A que ainda está na fila é
    renovada (dois cliques = uma leitura) e a que está em andamento fica como está."""
    if plataforma not in horas():
        return 0
    await _travar(session)
    contas = await _contas(session, plataforma)
    na_fila = {
        c.conta_id: c
        for c in (
            await session.execute(
                select(ConferenciaShopeeColeta)
                .where(
                    ConferenciaShopeeColeta.leitura == "diaria",
                    ConferenciaShopeeColeta.status.in_(fila.NA_FILA),
                    ConferenciaShopeeColeta.conta_id.in_(contas),
                )
                .execution_options(populate_existing=True)
            )
        ).scalars()
    }
    ate = periodos.no_fuso(agora).date() - timedelta(days=1)
    de = ate - timedelta(days=DIAS[plataforma] - 1)
    abertas = 0
    for conta_id, tabela in contas.items():
        coleta = na_fila.get(conta_id) or ConferenciaShopeeColeta(leitura="diaria")
        if coleta.status == "coletando" and coleta.claimed_at > agora - fila.LEASE_STALE:
            continue
        # 1 µs entre uma e outra: a fila sai de A a Z.
        _por_na_fila(coleta, tabela.conta, de, ate, agora + timedelta(microseconds=abertas))
        session.add(coleta)
        abertas += 1
    await session.flush()
    if abertas:
        logger.info("conferencia_leituras_abertas", plataforma=plataforma, contas=abertas)
    return abertas


async def abrir_do_dia(session: AsyncSession, agora: datetime) -> dict[str, int]:
    """A agenda (worker, de 10 em 10 min): abre as plataformas cuja hora já passou hoje e que ainda
    não têm leitura diária criada depois dela. {plataforma: quantas contas}.

    O TikTok não tem a agenda das 13:30: segunda e quarta a rodada dele nasce aqui, antes das
    leituras que ela espera (coletores/tiktok). Quem põe o job dela na fila é o varredor."""
    hoje = periodos.no_fuso(agora).date()
    abertas = {}
    for plataforma, hora in horas().items():
        marcada = datetime.combine(hoje, hora, tzinfo=periodos.FUSO)
        if agora < marcada:
            continue
        ja_abriu = (
            await session.execute(
                select(ConferenciaShopeeColeta.id)
                .join(ConferenciaShopeeConta)
                .where(
                    ConferenciaShopeeColeta.leitura == "diaria",
                    ConferenciaShopeeColeta.criado_em >= marcada,
                    ConferenciaShopeeConta.plataforma == plataforma,
                )
                .limit(1)
            )
        ).first()
        if ja_abriu is not None:
            continue
        tipo = periodos.tipo_da_agenda(hoje)
        if plataforma == "tiktok" and tipo:
            try:
                await fila.criar_execucao(session, tipo, "agenda", None, agora, plataforma)
            except fila.FilaError as e:
                logger.info("conferencia_agenda_pulou", plataforma=plataforma, motivo=e.code)
        abertas[plataforma] = await abrir(session, plataforma, agora)
    return abertas


def _meses(de: date, ate: date) -> list[tuple[date, date]]:
    """O período em pedaços que não passam do fim do mês."""
    partes = []
    while de <= ate:
        mes_seguinte = (de.replace(day=1) + timedelta(days=32)).replace(day=1)
        partes.append((de, min(ate, mes_seguinte - timedelta(days=1))))
        de = mes_seguinte
    return partes


async def abrir_carga(
    session: AsyncSession,
    plataforma: str,
    de: date,
    ate: date,
    agora: datetime,
    refazer: bool = False,
) -> int:
    """A leitura do passado: uma por conta e mês, do mês mais antigo para o mais novo; devolve
    quantas abriu. O pedaço já na fila não repete; o que já foi lido inteiro, só com `refazer`."""
    if plataforma not in DIAS:
        raise ValueError(f"plataforma sem leitura: {plataforma}")
    if not de <= ate < periodos.no_fuso(agora).date():
        raise ValueError("o período da carga vai de um dia até outro, no máximo ontem")
    await _travar(session)
    contas = await _contas(session, plataforma)
    prontas = fila.NA_FILA if refazer else (*fila.NA_FILA, "ok")
    c = ConferenciaShopeeColeta
    existentes = {
        tuple(linha)
        for linha in await session.execute(
            select(c.conta_id, c.de, c.ate).where(
                c.leitura == "carga", c.status.in_(prontas), c.conta_id.in_(contas)
            )
        )
    }
    faltam = [
        (tabela.conta, *parte)
        for parte in _meses(de, ate)
        for tabela in contas.values()
        if (tabela.conta.id, *parte) not in existentes
    ]
    for i, (conta, inicio, fim) in enumerate(faltam):
        coleta = ConferenciaShopeeColeta(leitura="carga")
        _por_na_fila(coleta, conta, inicio, fim, agora + timedelta(microseconds=i))
        session.add(coleta)
    await session.flush()
    return len(faltam)


# ───────────────────────────────────────────────────────────── robô do Mac


async def _adspower_ocupado(session: AsyncSession, agora: datetime) -> bool:
    """Rodada da Shopee coletando, ou outra leitura em andamento."""
    ex, c = ConferenciaShopeeExecucao, ConferenciaShopeeColeta
    shopee = select(ex.id).where(ex.plataforma == "shopee", ex.status == "coletando")
    leitura = select(c.id).where(
        c.leitura.is_not(None),
        c.status == "coletando",
        c.claimed_at > agora - fila.LEASE_STALE,
    )
    return (await session.execute(select(or_(shopee.exists(), leitura.exists())))).scalar_one()


async def lease(session: AsyncSession, agente: str, agora: datetime) -> dict[str, Any] | None:
    """A próxima leitura para o robô do Mac, ou None."""
    hora = periodos.no_fuso(agora).time()
    if any(inicio <= hora < fim for inicio, fim in PAUSAS):
        return None
    await _travar(session)
    if await _adspower_ocupado(session, agora):
        return None
    c = ConferenciaShopeeColeta
    vale = and_(c.leitura == "diaria", ConferenciaShopeeConta.plataforma.in_(horas()))
    if hora >= CARGA_DAS or hora < CARGA_ATE:
        vale = or_(vale, c.leitura == "carga")
    proximas = (
        await session.execute(
            select(c, ConferenciaShopeeConta)
            .join(ConferenciaShopeeConta)
            .where(
                vale,
                # `coletando` aqui é leitura largada: ninguém está lendo (acima).
                c.status.in_(fila.NA_FILA),
                or_(c.disponivel_apos.is_(None), c.disponivel_apos <= agora),
            )
            .order_by(c.leitura == "carga", c.criado_em, c.id)
            .execution_options(populate_existing=True)
        )
    ).all()
    contas: dict[str, dict[UUID, ContaTabela]] = {}
    for coleta, conta in proximas:
        if conta.plataforma not in contas:
            contas[conta.plataforma] = await _contas(session, conta.plataforma)
        tabela = contas[conta.plataforma].get(conta.id)
        if tabela is None or coleta.tentativas >= fila.MAX_TENTATIVAS:
            coleta.status, coleta.concluido_em = "erro", agora
            coleta.erro = ERRO_FORA_DA_LISTA if tabela is None else fila.ERRO_MUITAS_TENTATIVAS
            continue
        coleta.status, coleta.claimed_at = "coletando", agora
        coleta.tentativas += 1
        coleta.agente = agente.strip()[:100] or None
        await session.flush()
        logger.info(
            "conferencia_leitura_lease",
            coleta=str(coleta.id),
            plataforma=conta.plataforma,
            conta=coleta.nome,
            tentativa=coleta.tentativas,
        )
        return {
            "coleta_id": coleta.id,
            "plataforma": conta.plataforma,
            "conta": coleta.nome,
            "adspower_user_id": coleta.adspower_user_id,
            "de": coleta.de,
            "ate": coleta.ate,
            "por_item": len(tabela.centros) > 1,
        }
    return None


async def _gravar_dias(
    session: AsyncSession, tabela: ContaTabela, dias: Sequence[Mapping[str, Any]], agora: datetime
) -> tuple[list[str], str]:
    """Divide e grava no histórico; devolve os motivos do que ficou sem número e o status: `ok`, ou
    `parcial` (`erro`, se não entrou nada) quando um dia foi recusado."""
    blocos = [
        (d["dia"], canal, d[canal])
        for d in dias
        for canal in (historico.AFILIADOS, historico.ADS)
        if d[canal] is not None and any(v is not None for v in d[canal]["total"].values())
    ]
    chaves = {i["chave"] for _, _, bloco in blocos for i in bloco["itens"] or () if i["chave"]}
    eletro = {}
    if tabela.plataforma == "amazon":
        eletro = await classificacao.eletro_por_sku(session, chaves)
    elif tabela.plataforma == "ml":
        skus = await _skus_dos_itens(session, tabela.integration_id, chaves)
        eletro = {anuncio: e_eletro for anuncio, (_, e_eletro) in skus.items()}
    z = await z_do_centro(session)
    linhas, motivos = [], {}
    for dia, canal, bloco in blocos:
        por_centro, motivo = leituras_centros.dividir(tabela, canal, bloco, eletro, z)
        if motivo:
            motivos.setdefault(motivo, []).append(f"{dia:%d/%m}")
        if por_centro:
            lidas = [m for m, v in bloco["total"].items() if v is not None]
            await historico.soltar(
                session, tabela.plataforma, tabela.conta.id, dia, canal, lidas, por_centro
            )
        linhas += [
            historico.Linha(
                plataforma=tabela.plataforma,
                conta_id=tabela.conta.id,
                dia=dia,
                centro=centro,
                canal=canal,
                lido_em=agora,
                fonte=FONTE,
                **numeros,
            )
            for centro, numeros in por_centro.items()
        ]
    await historico.gravar(session, linhas)
    status = "ok"
    if leituras_centros.SEM_ITENS in motivos:
        status = "parcial" if linhas else "erro"
    return [f"{motivo}: {', '.join(quais)}" for motivo, quais in motivos.items()], status


async def loja_da_conta(session: AsyncSession, tabela: ContaTabela) -> str | None:
    """O número da loja que o TikTok liberou na integração da conta; None = não deu para saber."""
    if tabela.integration_id is None:
        return None
    integracao = await session.get_one(Integration, tabela.integration_id)
    try:
        c = decrypt_json(integracao.credentials)
        loja = await TikTokClient.fetch_shop_info(c["access_token"], c["app_key"], c["app_secret"])
        return str(loja["id"])
    except Exception as e:  # noqa: BLE001
        # Só o tipo: a mensagem pode trazer o endereço, com o token.
        logger.warning("conferencia_loja_sem_resposta", conta=tabela.nome, erro=type(e).__name__)
        return None


async def _erro_da_loja(
    session: AsyncSession, coleta: ConferenciaShopeeColeta, tabela: ContaTabela, loja: str
) -> str | None:
    """Por que a loja que a página abriu não serve. A já conferida nesta conta (`dados.loja`) passa
    direto; a primeira tem de ser a da integração."""
    c = ConferenciaShopeeColeta
    conferida = (
        await session.execute(
            select(c.id)
            .where(
                c.leitura.is_not(None),
                c.conta_id == coleta.conta_id,
                c.dados["loja"].astext == loja,
            )
            .limit(1)
        )
    ).first()
    if conferida is not None:
        return None
    certa = await loja_da_conta(session, tabela)
    if certa is None:
        return ERRO_LOJA_SEM_CONFERIR
    if certa == loja:
        return None
    logger.warning("conferencia_loja_trocada", conta=tabela.nome, aberta=loja, certa=certa)
    return ERRO_OUTRA_LOJA


async def registrar(
    session: AsyncSession,
    coleta_id: UUID,
    status: str,
    erro: str | None,
    sem_ads: bool,
    avisos: Sequence[str],
    dias: Sequence[Mapping[str, Any]],
    agora: datetime,
    loja: str | None = None,
) -> ConferenciaShopeeColeta:
    """Grava os dias que vieram (também os de uma leitura que falhou no meio) e encerra a coleta.
    `perfil_em_uso` volta para a fila em 10 min, até 3 vezes.

    FilaError: a leitura não existe ou já terminou. ValueError: dia que não foi pedido, ou o que
    `historico.gravar` recusa (quem chama não faz commit)."""
    await _travar(session)
    linha = (
        await session.execute(
            select(ConferenciaShopeeColeta, ConferenciaShopeeConta)
            .join(ConferenciaShopeeConta)
            .where(
                ConferenciaShopeeColeta.id == coleta_id,
                ConferenciaShopeeColeta.leitura.is_not(None),
            )
            .execution_options(populate_existing=True)
        )
    ).one_or_none()
    if linha is None:
        raise fila.FilaError("coleta_nao_encontrada")
    coleta, conta = linha
    if coleta.status not in fila.NA_FILA:
        raise fila.FilaError("coleta_ja_concluida")
    if any(not coleta.de <= d["dia"] <= coleta.ate for d in dias):
        raise ValueError("dia fora do período pedido")

    tabela = (await _contas(session, conta.plataforma)).get(conta.id)
    recusa = ERRO_FORA_DA_LISTA if tabela is None else None
    if tabela is not None and loja:
        recusa = await _erro_da_loja(session, coleta, tabela, loja)
    if recusa:
        status, motivos, loja, sem_ads = "erro", [recusa], None, False
    else:
        motivos, gravou = await _gravar_dias(session, tabela, dias, agora)
        status = gravou if status == "ok" else status

    if status == "perfil_em_uso" and coleta.adiamentos_perfil < fila.MAX_ADIAMENTOS:
        coleta.status, coleta.claimed_at = "pendente", None
        coleta.disponivel_apos = agora + fila.ADIAMENTO
        coleta.adiamentos += 1
        coleta.adiamentos_perfil += 1
        coleta.tentativas = max(0, coleta.tentativas - 1)  # adiar não gasta tentativa
    else:
        coleta.status, coleta.concluido_em = status, agora
        coleta.dados = {
            "sem_ads": sem_ads,
            "avisos": list(avisos),
            **({"loja": loja} if loja else {}),
        }
    coleta.erro = "; ".join(filter(None, [(erro or "").strip(), *motivos]))[:2000] or None
    await session.flush()
    logger.info(
        "conferencia_leitura_resultado",
        coleta=str(coleta.id),
        plataforma=conta.plataforma,
        conta=coleta.nome,
        status=coleta.status,
        dias=len(dias),
    )
    return coleta


# ───────────────────────────────────────────────────────────── rodadas


async def ultima_diaria(session: AsyncSession, conta_id: UUID) -> ConferenciaShopeeColeta | None:
    """A última leitura diária que a conta terminou, para a rodada dizer por que falta número."""
    c = ConferenciaShopeeColeta
    return (
        await session.execute(
            select(c)
            .where(c.conta_id == conta_id, c.leitura == "diaria", c.status.not_in(fila.NA_FILA))
            .order_by(c.concluido_em.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


def _somar(linhas: Sequence[historico.Linha], dias: int, gasto: str) -> dict[str, float | None]:
    """A soma de cada métrica; com um dia faltando, None. `gasto` é o nome do investimento."""
    saida = {}
    for metrica in historico.METRICAS:
        lidas = [x for x in linhas if getattr(x, metrica) is not None]
        inteira = len({x.dia for x in lidas}) == dias
        saida[metrica] = float(sum(getattr(x, metrica) for x in lidas)) if inteira else None
    saida[gasto] = saida.pop("investimento")
    return saida


async def semanas_do_historico(
    session: AsyncSession, plataforma: str, conta_id: UUID, semanas: Sequence[Semana]
) -> dict[Semana, dict[str, Any]]:
    """Para os coletores da Amazon e do TikTok: as seções `afiliados` e `ads` do ColetaDados
    (coletores/__init__) de cada semana, somadas do histórico, com um item por centro de custo.
    Número com um dia sem leitura na semana é None, e seção sem número nenhum não vem."""
    linhas = await historico.ler(
        session,
        plataforma,
        [conta_id],
        min(s.inicio for s in semanas),
        max(s.fim for s in semanas),
    )
    raizes = await centros.raizes_aceitas(session)
    saida: dict[Semana, dict[str, Any]] = {}
    for semana in semanas:
        dias = (semana.fim - semana.inicio).days + 1
        secoes = saida[semana] = {}
        for canal, gasto in ((historico.AFILIADOS, "comissao"), (historico.ADS, "gasto")):
            por_centro: dict[str, list[historico.Linha]] = {}
            for x in linhas:
                if x.canal == canal and semana.inicio <= x.dia <= semana.fim:
                    por_centro.setdefault(x.centro, []).append(x)
            por_centro.pop(historico.CENTRO_FORA, None)
            total = _somar([x for lista in por_centro.values() for x in lista], dias, gasto)
            if all(v is None for v in total.values()):
                continue
            secoes[canal] = total
            itens = [
                {
                    "item_id": centro,
                    "nome": raizes[centro],
                    "eletro": raizes[centro] == "eletro",
                    **_somar(lista, dias, gasto),
                }
                for centro, lista in por_centro.items()
                if centro in raizes
            ]
            if itens:
                secoes[f"{canal}_itens"] = itens
    return saida


async def conta_sem_ads(session: AsyncSession, conta_id: UUID) -> bool:
    """A conta não tem Ads na plataforma? Quem diz é a última leitura diária que leu a conta: a que
    falhou depois não viu."""
    c = ConferenciaShopeeColeta
    return (
        await session.execute(
            select(c.dados["sem_ads"].astext == "true")
            .where(
                c.conta_id == conta_id,
                c.leitura == "diaria",
                c.status.in_(calculo.STATUS_COM_DADOS),
            )
            .order_by(c.concluido_em.desc())
            .limit(1)
        )
    ).scalar_one_or_none() is True
