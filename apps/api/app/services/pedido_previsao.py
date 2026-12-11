"""Pedidos › a ampulheta e o caminhão ao lado do número do pedido (11/12/2026, Eduardo).

Pedido do dono: "em controle de estoque tinha previsão em que o pessoal tinha a prévia do que era
para enviar no dia (...) poderíamos colocar também, igual em pedidos de vendas do Bling, onde
aparece a ampulheta, para quando está em previsão, o famoso buffering, e a previsão dos que é para
liberar no dia de hoje que fica liberado". No Bling: ampulheta no pedido que o Mercado Livre ainda
segura ("prevista até 14/12") e caminhão verde no que já foi liberado ("prevista até 11/12").

A REGRA (`classificar`, função pura; decidida depois da medição na produção em 11/12/2026):

  * só pedido "Em aberto" (`bling_orders.situacao = '6'`) com o prazo de despacho da plataforma
    (`marketplace_ship_deadline`); um prazo por pedido, o menor. Prazo vencido há mais de
    `ATRASO_MAX_DIAS` dias (o dia de Brasília) = sem ícone (o anti-zumbi do Controle de Estoque);
  * MERCADO LIVRE com a linha da agenda (`ml_prazo_agenda`, pelo `bling_id`): o SLA do ML "sem
    hora" (23:59 em Brasília, `ml_agenda_envio.sla_tem_hora`) = o ML ainda SEGURA a etiqueta =
    "previsao" (ampulheta); com hora (15:00, 16:00…) = o ML já liberou = "liberado" (caminhão).
    Medido: 134 pedidos com 23:59, todos com prazo em dia futuro; 44 com hora, todos de hoje (o ML
    libera na noite da véspera). Não se usa só o DIA do prazo (a venda da tarde já nasce liberada
    com prazo amanhã) nem `logistica.meli_status` (medido: fica velho, "buffered" desde 08/12 em
    pedido já liberado);
  * Mercado Livre SEM a linha da agenda (ou com ela sem o SLA): "liberado" só com o dia do prazo
    hoje ou vencido (até o anti-zumbi); prazo em dia futuro = sem ícone (o banco não distingue
    "sai hoje" de "segurado até amanhã": não se aplica a folga "amanhã 23:59 = hoje");
  * Shopee, TikTok e Amazon (não seguram etiqueta): com prazo = "liberado". Plataforma sem prazo
    (Magalu, Temu…) = sem ícone;
  * pedido com a etiqueta já guardada (`nf_etiqueta_arquivo` com arquivo) nunca é "previsao".

A plataforma sai de `bling_orders.loja` → `stores.bling_store_id` → `stores.marketplace` (o caminho
de services/marketplace_shipment_check); loja não achada = não é Mercado Livre, a não ser que o
pedido tenha a linha da agenda (que só o ML de agência tem).

LEITURA (`do_momento`): uma consulta por todos os "Em aberto" (13 ms na produção, pelo índice
`ix_bling_orders_situacao`), guardada `GUARDA_S` segundos por processo, com o dia de Brasília na
chave (a guarda não atravessa a meia-noite). O que fica guardado é a leitura GLOBAL; a cerca é de
cada pessoa e é aplicada em memória a cada pedido (`para_a_pessoa`): a resposta de uma pessoa nunca
serve a outra. SÓ LEITURA, SÓ BANCO: nenhuma chamada a marketplace, nada gravado, sem migração.
"""

from __future__ import annotations

import asyncio
import time as _relogio
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import BlingOrder, MlPrazoAgenda, NfEtiquetaArquivo, Store
from app.services import ml_agenda_envio, pedido_armazem
from app.services.bling_situacoes import SITUACAO_EM_ABERTO
from app.services.sku_tags import classify_sku_tag, z_do_centro

BRT = ZoneInfo("America/Sao_Paulo")
LIBERADO = "liberado"
PREVISAO = "previsao"
GRUPOS: tuple[str, ...] = (LIBERADO, PREVISAO)
EM_ABERTO = str(SITUACAO_EM_ABERTO)
ML = "ml"
# O anti-zumbi do Controle de Estoque (routers/estoque._PREVISAO_CORTE_ATRASO_MAX_DIAS): o "Em
# aberto" com o prazo vencido há mais dias que isto é pedido esquecido, não trabalho de hoje.
ATRASO_MAX_DIAS = 2
GUARDA_S = 60.0


def classificar(
    *,
    situacao: str | int | None,
    prazo: datetime | None,
    plataforma: str | None,
    tem_agenda: bool,
    prazo_sla: datetime | None,
    tem_etiqueta: bool,
    agora: datetime,
) -> str | None:
    """ "liberado" (caminhão), "previsao" (ampulheta) ou None (sem ícone). `plataforma` é o
    `stores.marketplace` da loja do pedido ("ml", "shopee"…; None = loja não achada); `tem_agenda`
    e `prazo_sla`, a linha do pedido em `ml_prazo_agenda`; `agora` com fuso (o dia é o de Brasília).
    """
    if str(situacao if situacao is not None else "").strip() != EM_ABERTO or prazo is None:
        return None
    hoje = agora.astimezone(BRT).date()
    dia = prazo.astimezone(BRT).date()
    if dia < hoje - timedelta(days=ATRASO_MAX_DIAS):
        return None
    if (plataforma or "").strip().lower() != ML and not tem_agenda:
        return LIBERADO
    if tem_agenda and prazo_sla is not None:
        if ml_agenda_envio.sla_tem_hora(prazo_sla) or tem_etiqueta:
            return LIBERADO
        return PREVISAO
    return LIBERADO if dia <= hoje else None


@dataclass(frozen=True)
class Pedido:
    numero: str
    grupo: str | None
    prazo: datetime | None
    # (loja, tag de estoque) de cada item: é por eles que a cerca da pessoa decide.
    itens: tuple[tuple[str | None, str | None], ...]

    def na_cerca(self, tags: list[str] | None, lojas: set[str] | None) -> bool:
        """A regra de routers/estoque._pedidos_na_cerca: ALGUM item de loja da equipe (None = sem
        cerca de equipe) e de tag da pessoa (None = todas)."""
        return any(
            (lojas is None or loja in lojas) and (tags is None or tag in tags)
            for loja, tag in self.itens
        )


@dataclass(frozen=True)
class Leitura:
    lido_em: datetime
    pedidos: tuple[Pedido, ...]


def _agora() -> datetime:
    return datetime.now(UTC)


def _ordem(numero: str) -> tuple[int, str]:
    return (len(numero), numero)


async def ler(session: AsyncSession, agora: datetime) -> Leitura:
    """Todos os pedidos "Em aberto" do espelho, cada um com o grupo dele (ou None)."""
    linhas = (
        await session.execute(
            select(
                BlingOrder.numero,
                BlingOrder.bling_id,
                BlingOrder.loja,
                BlingOrder.marketplace_ship_deadline,
                # com o armazém que a reserva escolheu para o item que chegou sem ele no código
                pedido_armazem.codigo_de_saida_sql(),
            )
            .where(BlingOrder.situacao == EM_ABERTO, BlingOrder.numero.is_not(None))
            .order_by(BlingOrder.numero, BlingOrder.item_index)
        )
    ).all()
    por_numero: dict[str, dict[str, Any]] = {}
    for numero, bling_id, loja, prazo, codigo in linhas:
        numero = str(numero).strip()
        if not numero:
            continue
        p = por_numero.setdefault(
            numero, {"ids": set(), "lojas": [], "prazo": None, "itens": []}
        )
        if bling_id is not None:
            p["ids"].add(int(bling_id))
        loja = str(loja).strip() if loja is not None else None
        if loja and loja not in p["lojas"]:
            p["lojas"].append(loja)
        if prazo is not None and (p["prazo"] is None or prazo < p["prazo"]):
            p["prazo"] = prazo
        p["itens"].append((loja, codigo))
    if not por_numero:
        return Leitura(lido_em=agora, pedidos=())

    ids = sorted({i for p in por_numero.values() for i in p["ids"]})
    # {bling_id: o SLA do ML} dos pedidos com a linha da agenda (o SLA pode faltar na linha).
    agenda: dict[int, datetime | None] = {}
    if ids:
        agenda = {
            int(b): sla
            for b, sla in await session.execute(
                select(MlPrazoAgenda.bling_id, MlPrazoAgenda.prazo_sla).where(
                    MlPrazoAgenda.bling_id.in_(ids)
                )
            )
        }
    com_etiqueta = set(
        await session.scalars(
            select(NfEtiquetaArquivo.pedido_bling).where(
                NfEtiquetaArquivo.pedido_bling.in_(sorted(por_numero)),
                # a linha só com a nota (arquivo vazio) não é etiqueta
                func.length(NfEtiquetaArquivo.blob) > 0,
            )
        )
    )
    lojas_int: set[int] = set()
    for p in por_numero.values():
        for loja in p["lojas"]:
            if loja.isdigit():
                lojas_int.add(int(loja))
    plataformas: dict[str, str] = {}
    if lojas_int:
        for loja_id, marketplace in await session.execute(
            select(Store.bling_store_id, Store.marketplace)
            .where(Store.bling_store_id.in_(sorted(lojas_int)))
            .order_by(Store.id)
        ):
            plataformas.setdefault(str(loja_id), getattr(marketplace, "value", str(marketplace)))
    do_centro = await z_do_centro(session)

    pedidos: list[Pedido] = []
    for numero in sorted(por_numero, key=_ordem):
        p = por_numero[numero]
        slas = [agenda[i] for i in p["ids"] if i in agenda]
        com_hora = [s for s in slas if s is not None]
        plataforma = next((plataformas[x] for x in p["lojas"] if x in plataformas), None)
        grupo = classificar(
            situacao=EM_ABERTO,
            prazo=p["prazo"],
            plataforma=plataforma,
            tem_agenda=bool(slas),
            prazo_sla=min(com_hora) if com_hora else None,
            tem_etiqueta=numero in com_etiqueta,
            agora=agora,
        )
        pedidos.append(
            Pedido(
                numero=numero,
                grupo=grupo,
                prazo=p["prazo"],
                itens=tuple(
                    (loja, classify_sku_tag(codigo, do_centro)) for loja, codigo in p["itens"]
                ),
            )
        )
    return Leitura(lido_em=agora, pedidos=tuple(pedidos))


# ─── a guarda de GUARDA_S por processo (só a leitura global; a cerca é de cada pessoa) ───────
_guarda: dict[str, Any] = {"em": 0.0, "dia": None, "dados": None}
_trava = asyncio.Lock()


def esquecer() -> None:
    """Larga a leitura guardada (os testes, entre um caso e outro)."""
    _guarda.update(em=0.0, dia=None, dados=None)


def _vale(dia: date) -> bool:
    return (
        _guarda["dados"] is not None
        and _guarda["dia"] == dia
        and _relogio.monotonic() - _guarda["em"] < GUARDA_S
    )


async def do_momento(session: AsyncSession) -> Leitura:
    """A leitura global de agora: a guardada, se tem menos de `GUARDA_S` e é do mesmo dia de
    Brasília; senão, lida de novo (uma de cada vez)."""
    dia = _agora().astimezone(BRT).date()
    if _vale(dia):
        return _guarda["dados"]
    async with _trava:
        agora = _agora()
        dia = agora.astimezone(BRT).date()
        if not _vale(dia):
            _guarda.update(dados=await ler(session, agora), dia=dia, em=_relogio.monotonic())
        return _guarda["dados"]


def vazio(lido_em: datetime, *, com_grupos: bool = True) -> dict[str, Any]:
    """A resposta de quem não tem o que ver. `com_grupos` False = nem os botões (o grupo da pessoa
    fechou a coluna "Horário de corte")."""
    return {
        "grupos": [{"chave": g, "pedidos": 0, "numeros": []} for g in GRUPOS] if com_grupos else [],
        "itens": {},
        "sem_icone": 0,
        "lido_em": lido_em.isoformat(),
    }


def para_a_pessoa(
    leitura: Leitura, tags: list[str] | None, lojas: set[str] | None
) -> dict[str, Any]:
    """A resposta da rota para UMA pessoa: só os pedidos da cerca dela (`tags` e `lojas` None =
    sem cerca). Montada do zero a cada chamada: nada daqui é guardado.

    `sem_icone` = os "Em aberto" da cerca dela que ficaram sem ícone (sem prazo da plataforma,
    prazo vencido há mais de 2 dias, Mercado Livre sem agenda com prazo futuro): só a contagem,
    para ninguém achar que os dois números somam tudo."""
    numeros: dict[str, list[str]] = {g: [] for g in GRUPOS}
    itens: dict[str, dict[str, Any]] = {}
    sem_icone = 0
    for p in leitura.pedidos:
        if not p.na_cerca(tags, lojas):
            continue
        if p.grupo is None or p.prazo is None:
            sem_icone += 1
            continue
        numeros[p.grupo].append(p.numero)
        itens[p.numero] = {"grupo": p.grupo, "prazo": p.prazo.isoformat()}
    return {
        "grupos": [{"chave": g, "pedidos": len(numeros[g]), "numeros": numeros[g]} for g in GRUPOS],
        "itens": itens,
        "sem_icone": sem_icone,
        "lido_em": leitura.lido_em.isoformat(),
    }
