"""Leitura do caso na TELA da plataforma pelo robô (Vinicius, 22/09/2026).

O buraco: quando não há caminho pela API, o robô abre o chamado no Seller Center
(ou no Portal de Atendimento ao Vendedor da Shopee) e devolve o protocolo. A
partir dali o caso fica órfão — a plataforma responde na tela e nada traz essa
fala pro painel. Medido no 292592: o Agente Shopee respondeu em 19/09 às 21:42 e
três dias depois a aba Chamados não sabia. O contrato do robô só tinha metade:
`POST /agent/lease` entrega o que TEMOS A DIZER (sempre com um texto pra postar),
e nada nunca disse ao robô QUAIS casos reler.

Este módulo é a metade que faltava, em duas funções:

  `fila`      — quais casos reler agora (e marca a entrega, pra não repetir);
  `registrar` — o que o robô leu: falas da plataforma, a página inteira, e se o
                caso fechou.

## Por que fila própria, e não um tipo novo no `/agent/lease`

Hoje vale um invariante simples do lado do robô: *tudo que o lease te dá, você
POSTA* — `AgentTarefaOut` exige `mensagem_id` e `texto`, e o texto sai de uma
mensagem nossa pendente. Enfiar leitura ali obrigaria a afrouxar os dois campos,
e um robô que implementasse errado postaria um texto vazio na conversa com o
cliente. Fila separada mantém o invariante e não pede nenhuma linha de mudança no
robô que já consome o lease.

## A diferença que o robô precisa entender (é a única)

`falas[]` CONTA como resposta da plataforma: vira mensagem `recebida`, mexe na
coluna "Últ. resposta" e no Status da aba. `historico` é SÓ CONTEXTO: uma
mensagem `historico` por chamado, atualizada quando muda, fora do cálculo de
status. Na dúvida sobre o que é fala deles, o robô manda — o guarda de eco daqui
descarta a nossa própria fala voltando da página, e o dedupe por texto deixa
reler a mesma página de 3 em 3 h sem sujar o histórico.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Chamado, ChamadoMensagem
from app.services import chamados as chamados_svc
from app.services.texto_html import limpar_html

logger = structlog.get_logger()

# Cadência. Caso com fala recente merece browser de 3 em 3 h; caso frio (ninguém
# falou há mais de duas semanas) uma vez por dia — cada leitura é uma sessão de
# navegador logada no Seller Center, e acesso demais é risco de bloqueio da conta.
INTERVALO = timedelta(hours=3)
INTERVALO_FRIO = timedelta(hours=24)
FRIO = timedelta(days=15)
# Entrega em curso: mesmo número do `_LEASE_STALE` das tarefas de envio.
CLAIM_STALE = timedelta(minutes=30)

AUTOR_ROBO_LEITURA = "página do caso"
TIPO_HISTORICO = "historico"
# Data de tela ilegível (parse errado, relógio do robô torto) não derruba a
# leitura inteira — é clampada e deixa rastro no histórico.
FUTURO_TOLERADO = timedelta(days=1)
PASSADO_TOLERADO = timedelta(days=90)


@dataclass(slots=True)
class FalaLida:
    """Uma fala da plataforma lida na tela. `quando` é a hora que a TELA mostra —
    é ela que vai pro histórico, não a hora do POST: era isso que se perdia."""

    texto: str
    quando: datetime
    autor: str | None = None
    # 30/09 (ML): a tela só mostra o DIA ("24 de setembro"). `quando` vale pela
    # data; a hora gravada é o fim desse dia (ou a hora da leitura, se for hoje)
    # e a repetida se reconhece por (texto, dia) — ver `registrar`.
    so_dia: bool = False


@dataclass(slots=True)
class Resultado:
    falas_novas: int = 0
    ecos: int = 0
    duplicadas: int = 0
    historico_alterado: bool = False
    encerrado: bool = False
    pendencias_novas: int = 0


# ------------------------------------------------------------------ a fila


def _ultima_fala_at():
    """Quando alguém (nós ou a plataforma) falou por último neste chamado."""
    return (
        select(func.max(func.coalesce(ChamadoMensagem.enviada_at, ChamadoMensagem.created_at)))
        .where(
            ChamadoMensagem.chamado_id == Chamado.id,
            ChamadoMensagem.direcao.in_(("enviada", "recebida")),
        )
        .correlate(Chamado)
        .scalar_subquery()
    )


async def fila(
    session: AsyncSession,
    *,
    plataformas: list[str],
    limite: int = 10,
    conta: str | None = None,
    agora: datetime | None = None,
) -> list[Chamado]:
    """Casos que o robô deve reler AGORA, e marca a entrega na mesma transação.

    Entra: caso aberto na TELA (`CASO_DE_TELA_SQL`), vivo, sem decisão final, com
    protocolo, da plataforma que o robô declarou atender, fora do claim e fora da
    cadência.

    NÃO exige `chamado_url`. A primeira versão exigia, e isso abria um buraco:
    `chamado_url` é opcional no `/agent/resultado`, e o caso sem URL tinha saído da
    varredura por API e era recusado pela fila — ficava sem ninguém lendo, em
    silêncio. O protocolo basta: o robô sabe em que plataforma está e acha a página
    por ele.

    Não entra: caso aberto pela API (esse o `sync_respostas` lê de hora em hora),
    Encerrado (a plataforma já decidiu — falta pessoa), Concluído.

    `ORDER BY leitura_robo_at NULLS FIRST` drena do mais atrasado: o caso que
    nunca foi lido vem primeiro e nenhum morre de fome. `SKIP LOCKED` cobre dois
    polls simultâneos do mesmo robô."""
    agora = agora or datetime.now(UTC)
    aceitas: set[str] = set()
    for p in plataformas:
        aceitas.update(chamados_svc.apelidos_da_plataforma(p))
    if not aceitas:
        return []
    ultima_fala = _ultima_fala_at()
    conds = [
        Chamado.resolvido.is_(False),
        chamados_svc.NAO_ENCERRADO_SQL,
        chamados_svc.CASO_DE_TELA_SQL,
        func.coalesce(func.trim(Chamado.chamado), "") != "",
        func.lower(func.trim(func.coalesce(Chamado.plataforma, ""))).in_(sorted(aceitas)),
        or_(
            Chamado.leitura_robo_claim_at.is_(None),
            Chamado.leitura_robo_claim_at < agora - CLAIM_STALE,
        ),
        or_(
            Chamado.leitura_robo_at.is_(None),
            and_(
                ultima_fala >= agora - FRIO,
                Chamado.leitura_robo_at < agora - INTERVALO,
            ),
            and_(
                or_(ultima_fala.is_(None), ultima_fala < agora - FRIO),
                Chamado.leitura_robo_at < agora - INTERVALO_FRIO,
            ),
        ),
    ]
    if conta and conta.strip():
        conds.append(
            func.lower(func.trim(func.coalesce(Chamado.conta, ""))) == conta.strip().lower()
        )
    rows = (
        (
            await session.execute(
                select(Chamado)
                .where(*conds)
                .order_by(Chamado.leitura_robo_at.asc().nulls_first(), Chamado.created_at)
                .limit(limite)
                .with_for_update(skip_locked=True)
            )
        )
        .scalars()
        .all()
    )
    for ch in rows:
        ch.leitura_robo_claim_at = agora
    await session.commit()
    logger.info(
        "chamados_leitura_fila",
        casos=len(rows),
        plataformas=sorted(aceitas),
        conta=conta or None,
    )
    return list(rows)


def decidido_sql():
    """Devolução com decisão da plataforma (ganhamos/perdemos/encerrado) que
    ninguém ligou a uma consulta do Portal — a consulta ligada segue na cadência
    normal (294571: é ela que pode virar o jogo). Nunca NULL: entra em `~`."""
    return and_(
        func.coalesce(Chamado.status_plataforma, "").in_(sorted(chamados_svc.STATUS_FINAIS)),
        func.coalesce(func.trim(Chamado.consulta_portal), "") == "",
    )


def decidido(ch: Chamado) -> bool:
    return ch.status_plataforma in chamados_svc.STATUS_FINAIS and not (
        (ch.consulta_portal or "").strip()
    )


def condicoes_devolucao_shopee(agora: datetime | None = None) -> list:
    """Quem É da fila do executor de leitura, sem cadência nem claim: devolução
    da Shopee contestada pela API (o mesmo conjunto que o
    `chamados_devolucao_sync` acompanha), que nenhuma pessoa concluiu. O Vigia
    Robô Leitura de Chamados (Ouvidoria) usa a mesma régua pra cobrar caso
    que ficou sem leitura.

    28/09 (Vinicius, 290730): caso DECIDIDO continua na fila por até `FRIO`
    depois da decisão. A disputa saiu sábado 09:11 com o Mac Santiago desligado;
    domingo a API disse "encerrou sem compensação" → "perdemos" → o caso saiu da
    fila, e a fala do Agente da Shopee ("Programa Devolução Fácil…") nunca entrou.
    Nem o Atualizar trazia: ele fura a fila, mas a fila recusava caso decidido."""
    from app.services import chamados_devolucao_sync as acompanhamento

    agora = agora or datetime.now(UTC)

    abertura_acompanhada = (
        select(ChamadoMensagem.id)
        .where(
            ChamadoMensagem.chamado_id == Chamado.id,
            ChamadoMensagem.tipo == "abertura",
            or_(
                ChamadoMensagem.status == "enviada",
                and_(
                    ChamadoMensagem.status == "falhou",
                    ChamadoMensagem.erro.in_(acompanhamento.ABERTURA_FALHOU_ACOMPANHA),
                ),
            ),
        )
        .correlate(Chamado)
        .exists()
    )
    return [
        Chamado.origem == "devolucao",
        Chamado.canal == "api",
        Chamado.resolvido.is_(False),
        or_(
            chamados_svc.NAO_ENCERRADO_SQL,
            Chamado.status_plataforma_at >= agora - FRIO,
        ),
        ~chamados_svc.CASO_DE_TELA_SQL,
        func.coalesce(func.trim(Chamado.chamado), "") != "",
        func.coalesce(func.trim(Chamado.pedido_marketplace), "") != "",
        func.lower(func.trim(func.coalesce(Chamado.plataforma, ""))).in_(
            sorted(chamados_svc.apelidos_da_plataforma("shopee"))
        ),
        abertura_acompanhada,
    ]


# 25/09 (Vinicius, 292592): chamado da Shopee aberto NA TELA pelo Portal de
# Atendimento ao Vendedor — `chamado` é o ID da consulta (só dígitos) e a página
# é seller-service.cs.shopee.com.br/detail/<ID>. Nem a API nem a leitura do
# Seller Center chegavam nele: o Agente Shopee respondeu em 19/09 e em 23/09
# (compensação em análise) e o chamado seguia "Aguard. Plataforma" desde 19/09.
PORTAL_SHOPEE_URL = "https://seller-service.cs.shopee.com.br/detail/{}"
_CONSULTA_PORTAL = r"^\d{15,}$"


def condicoes_portal_shopee() -> list:
    """Consulta do Portal de Atendimento ao Vendedor da Shopee que o executor de
    leitura relê: caso aberto na tela, Shopee, vivo, sem decisão final, com o ID
    da consulta no `chamado`."""
    return [
        Chamado.resolvido.is_(False),
        chamados_svc.NAO_ENCERRADO_SQL,
        chamados_svc.CASO_DE_TELA_SQL,
        func.trim(func.coalesce(Chamado.chamado, "")).op("~")(_CONSULTA_PORTAL),
        func.lower(func.trim(func.coalesce(Chamado.plataforma, ""))).in_(
            sorted(chamados_svc.apelidos_da_plataforma("shopee"))
        ),
    ]


# 30/09 (Vinicius, 298394): a parte de chamados do ML sai do computador do
# Eduardo pro Mac Santiago. A consulta aberta pelo formulário de ajuda do ML
# (`chamado` = nº da consulta, só dígitos; página mercadolivre.com.br/cases/
# detail/<N>) era lida pelo monitor do e-mail do Tuta, do lado dele. A página
# mostra a conversa inteira — inclusive o que o ML responde por e-mail — e o
# ML marca a consulta "Finalizou" ~15 min depois da 1ª resposta, mas a conversa
# continua (479763421: falas nossas e dele de 02/09 a 23/09).
CONSULTA_ML_URL = "https://www.mercadolivre.com.br/cases/detail/{}"
_CONSULTA_ML = r"^\d{6,12}$"
# "ML Forpaper", "forpaper", "Mercado Livre Aguiar 2" → "forpaper", "aguiar2" —
# a mesma chave que o executor tira do nome do perfil ("Aguiar 2 - Mercado Livre").
_PLAT_ML_PREFIXO = r"^(mercado ?livre|meli|ml)[^a-z0-9]+"
_PLAT_ML_SUFIXO = r"[^a-z0-9]+(mercado ?livre|meli|ml)$"


def loja_ml(conta: str | None) -> str:
    t = (conta or "").strip().lower()
    t = re.sub(_PLAT_ML_PREFIXO, "", t)
    t = re.sub(_PLAT_ML_SUFIXO, "", t)
    return re.sub(r"[^a-z0-9]+", "", t)


def loja_ml_sql():
    t = func.lower(func.trim(func.coalesce(Chamado.conta, "")))
    t = func.regexp_replace(t, _PLAT_ML_PREFIXO, "")
    t = func.regexp_replace(t, _PLAT_ML_SUFIXO, "")
    return func.regexp_replace(t, "[^a-z0-9]+", "", "g")


def consulta_ml_sql():
    """O chamado É uma consulta do formulário de ajuda do ML (caso de tela, ML,
    `chamado` só dígitos) — vivo ou não. Serve à leitura e às mãos do ML."""
    return and_(
        chamados_svc.CASO_DE_TELA_SQL,
        func.trim(func.coalesce(Chamado.chamado, "")).op("~")(_CONSULTA_ML),
        func.lower(func.trim(func.coalesce(Chamado.plataforma, ""))).in_(
            sorted(chamados_svc.PLATAFORMA_ML)
        ),
    )


def condicoes_consulta_ml() -> list:
    """Consulta do formulário de ajuda do ML que o executor de leitura relê: caso
    aberto na tela, ML, vivo, sem decisão final, com o nº da consulta no `chamado`."""
    return [
        Chamado.resolvido.is_(False),
        chamados_svc.NAO_ENCERRADO_SQL,
        consulta_ml_sql(),
    ]


def e_consulta_ml(ch: Chamado) -> bool:
    return (
        bool(ch.chamado_de_tela)
        and (ch.plataforma or "").strip().lower() in chamados_svc.PLATAFORMA_ML
        and re.match(_CONSULTA_ML, (ch.chamado or "").strip()) is not None
    )


def url_da_consulta_ml(ch: Chamado) -> str:
    ligada = consulta_ml_ligada(ch)
    if ligada:
        return CONSULTA_ML_URL.format(ligada)
    url = (ch.chamado_url or "").strip()
    if "mercadolivre.com.br/cases/" in url:
        return url
    return CONSULTA_ML_URL.format((ch.chamado or "").strip())


# 11/11/2026 (Vinicius, 297650): a mediação 5584853622 é lida pela API, mas a
# conversa que importava (Paulo, Carlos, Flavio, e as nossas cobranças) estava na
# consulta 489678080, aberta pelo Fale conosco pra pedir revisão. Nada ligava a
# consulta ao chamado: a coluna da conversa parava em 16/10 e só a IA, na tela,
# sabia o que o ML dizia. Agora o chamado do ML guarda a consulta em
# `consulta_portal` (o mesmo campo da Shopee) e o executor de leitura lê a página
# dela como lê a consulta aberta na tela (`ml_consulta`).
_LINK_CONSULTA_ML = re.compile(r"mercadolivre\.com\.br/cases/detail/(\d{6,12})")
_ID_CONSULTA_ML = re.compile(
    r"consulta\s+(?:n[º°o]\.?\s*|n[úu]mero\s*:?\s*)?(\d{6,12})\b", re.IGNORECASE
)


def e_ml(ch: Chamado) -> bool:
    return (ch.plataforma or "").strip().lower() in chamados_svc.PLATAFORMA_ML


def consulta_ml_ligada(ch: Chamado) -> str | None:
    """A consulta do formulário de ajuda do ML ligada a um chamado do ML que NÃO é,
    ele mesmo, essa consulta (mediação/reclamação pela API, 297650)."""
    if not e_ml(ch) or e_consulta_ml(ch):
        return None
    v = (ch.consulta_portal or "").strip()
    return v if re.match(_CONSULTA_ML, v) else None


def le_consulta_ml(ch: Chamado) -> bool:
    """O executor de leitura lê uma consulta do ML neste chamado (a própria ou a ligada)."""
    return e_consulta_ml(ch) or consulta_ml_ligada(ch) is not None


def numero_da_consulta_ml(ch: Chamado) -> str:
    return consulta_ml_ligada(ch) or (ch.chamado or "").strip()


def condicoes_consulta_ml_ligada() -> list:
    """Chamado do ML com consulta ligada e sem pessoa ter concluído. Lida mesmo com
    a mediação decidida: a consulta é o caminho da revisão depois do "perdemos"."""
    return [
        Chamado.resolvido.is_(False),
        ~consulta_ml_sql(),
        func.trim(func.coalesce(Chamado.consulta_portal, "")).op("~")(_CONSULTA_ML),
        func.lower(func.trim(func.coalesce(Chamado.plataforma, ""))).in_(
            sorted(chamados_svc.PLATAFORMA_ML)
        ),
    ]


def extrair_consulta_ml(texto: str | None) -> str | None:
    t = texto or ""
    m = _LINK_CONSULTA_ML.search(t) or _ID_CONSULTA_ML.search(t)
    return m.group(1) if m else None


# ---------------------------------------------- caso do suporte da Amazon (05/11)
# 288967 (caso 23057891781, KFA): a resposta do suporte ao vendedor só existe no
# Seller Central e no e-mail principal do caso, e nada trazia pro chamado. A
# pessoa (ou a IA) abre o caso e grava o nº no `chamado`, então NÃO se exige caso
# de tela: o 288967 é canal manual. Protocolo com traço ("52020-49750-0878840")
# é SAFE-T ou outra coisa, não é caso, e fica de fora pelo formato.
CASO_AMAZON_URL = "https://sellercentral.amazon.com.br/cu/case-dashboard/view-case?caseID={}"
_CASO_AMAZON = r"^\d{9,14}$"
# "Amazon KFA", "kfa" → "kfa": a mesma chave que o executor tira do nome do
# perfil ("KFA - Amazon").
_PLAT_AMAZON_PREFIXO = r"^(amazon|amz)[^a-z0-9]+"
_PLAT_AMAZON_SUFIXO = r"[^a-z0-9]+(amazon|amz)$"


def loja_amazon(conta: str | None) -> str:
    t = (conta or "").strip().lower()
    t = re.sub(_PLAT_AMAZON_PREFIXO, "", t)
    t = re.sub(_PLAT_AMAZON_SUFIXO, "", t)
    return re.sub(r"[^a-z0-9]+", "", t)


def loja_amazon_sql():
    t = func.lower(func.trim(func.coalesce(Chamado.conta, "")))
    t = func.regexp_replace(t, _PLAT_AMAZON_PREFIXO, "")
    t = func.regexp_replace(t, _PLAT_AMAZON_SUFIXO, "")
    return func.regexp_replace(t, "[^a-z0-9]+", "", "g")


def condicoes_caso_amazon() -> list:
    """Caso do suporte da Amazon que o executor relê: Amazon, vivo, sem decisão
    final, com o nº do caso (só dígitos) no `chamado`."""
    return [
        Chamado.resolvido.is_(False),
        chamados_svc.NAO_ENCERRADO_SQL,
        func.trim(func.coalesce(Chamado.chamado, "")).op("~")(_CASO_AMAZON),
        func.lower(func.trim(func.coalesce(Chamado.plataforma, ""))).in_(
            chamados_svc.apelidos_da_plataforma("amazon")
        ),
    ]


def e_caso_amazon(ch: Chamado) -> bool:
    return (
        (ch.plataforma or "").strip().lower() in chamados_svc.apelidos_da_plataforma("amazon")
        and re.match(_CASO_AMAZON, (ch.chamado or "").strip()) is not None
    )


def url_do_caso_amazon(ch: Chamado) -> str:
    return CASO_AMAZON_URL.format((ch.chamado or "").strip())


def condicoes_do_leitor(
    *,
    portal: bool = True,
    consultas: bool = True,
    ml: bool = False,
    amazon: bool = False,
    agora: datetime | None = None,
) -> list:
    """Tudo que é da fila do executor de leitura: devolução contestada pela API
    (Seller Center), com `portal` o caso aberto na tela pelo Portal, com
    `consultas` o chamado com consulta do Portal ligada (294571), com `ml` a
    consulta do formulário de ajuda do ML (30/09) e com `amazon` o caso do
    suporte da Amazon (05/11)."""
    ramos = [and_(*condicoes_devolucao_shopee(agora))]
    if portal:
        ramos.append(and_(*condicoes_portal_shopee()))
    if consultas:
        ramos.append(and_(*condicoes_consulta_ligada()))
    if ml:
        ramos.append(and_(*condicoes_consulta_ml()))
        ramos.append(and_(*condicoes_consulta_ml_ligada()))
    if amazon:
        ramos.append(and_(*condicoes_caso_amazon()))
    return [or_(*ramos)]


def e_portal_shopee(ch: Chamado) -> bool:
    """Caso aberto NA TELA pelo Portal (o `chamado` é o ID da consulta)."""
    return (
        bool(ch.chamado_de_tela)
        and (ch.plataforma or "").strip().lower() in chamados_svc.apelidos_da_plataforma("shopee")
        and re.match(_CONSULTA_PORTAL, (ch.chamado or "").strip()) is not None
    )


def consulta_do_portal(ch: Chamado) -> str | None:
    """A consulta do Portal a ler neste chamado: a ligada à mão (`consulta_portal`,
    294571) ou, no caso aberto na tela pelo Portal, o próprio `chamado`."""
    ligada = (ch.consulta_portal or "").strip()
    if ligada:
        return ligada
    return (ch.chamado or "").strip() if e_portal_shopee(ch) else None


def url_do_portal(ch: Chamado) -> str:
    return PORTAL_SHOPEE_URL.format(consulta_do_portal(ch) or "")


# 25/09 (294571): "abri na mão, tem que consultar por https://seller-service…
# id da consulta 2103108212314644514" — a pessoa escreve assim na Observação ou
# numa instrução; o chamado guarda o ID em `consulta_portal`.
_LINK_PORTAL = re.compile(r"seller-service\.cs\.shopee\.com\.br/detail/(\d{15,})")
_ID_PORTAL = re.compile(r"consulta\D{0,40}?(\d{19})", re.IGNORECASE)


def extrair_consulta_portal(texto: str | None) -> str | None:
    t = texto or ""
    m = _LINK_PORTAL.search(t) or _ID_PORTAL.search(t)
    return m.group(1) if m else None


def ligar_consulta_do_texto(ch: Chamado, texto: str | None) -> bool:
    """Preenche `consulta_portal` a partir do texto (Observação/instrução) se o
    chamado é da Shopee, ainda não tem consulta e o texto traz uma. 11/11/2026:
    vale também pro chamado do ML ("consulta 489678080" ou o link da consulta),
    menos quando o próprio chamado já é a consulta ou o número é o do chamado."""
    if (ch.consulta_portal or "").strip() or e_portal_shopee(ch):
        return False
    if e_ml(ch):
        if e_consulta_ml(ch):
            return False
        achada = extrair_consulta_ml(texto)
        if not achada or achada == (ch.chamado or "").strip():
            return False
        ch.consulta_portal = achada
        # lê no próximo poll do robô, sem esperar a cadência
        ch.leitura_robo_at = None
        return True
    if (ch.plataforma or "").strip().lower() not in chamados_svc.apelidos_da_plataforma("shopee"):
        return False
    achada = extrair_consulta_portal(texto)
    if not achada:
        return False
    ch.consulta_portal = achada
    return True


def condicoes_consulta_ligada() -> list:
    """Chamado da Shopee com consulta do Portal ligada e sem pessoa ter concluído —
    lida mesmo com a devolução já decidida (294571: "perdemos" na disputa e a
    consulta seguia aberta; é ela que pode virar o jogo)."""
    return [
        Chamado.resolvido.is_(False),
        func.coalesce(func.trim(Chamado.consulta_portal), "") != "",
        func.lower(func.trim(func.coalesce(Chamado.plataforma, ""))).in_(
            sorted(chamados_svc.apelidos_da_plataforma("shopee"))
        ),
    ]


def tipo_de_leitura(ch: Chamado) -> str:
    """O que o executor lê neste caso: `devolucao` (Seller Center), `portal` ou
    `ambos`. Com consulta do Portal ligada, a devolução é lida MESMO decidida
    (25/09, 294571: "perdemos" na API e a 2ª disputa aberta pelo atendente pedindo
    evidência até 26/09 — só a tela do Seller Center mostrava). Consulta do
    formulário do ML: `ml_consulta` (30/09)."""
    if e_consulta_ml(ch):
        return "ml_consulta"
    portal = consulta_do_portal(ch) is not None
    devolucao = e_devolucao_shopee_da_api(ch) and (
        portal or not (ch.resolvido or ch.status_plataforma in chamados_svc.STATUS_FINAIS)
    )
    if devolucao and portal:
        return "ambos"
    return "portal" if portal else "devolucao"


async def fila_devolucao_shopee(
    session: AsyncSession,
    *,
    limite: int = 10,
    contas: list[str] | None = None,
    espiar: bool = False,
    portal: bool = False,
    consultas: bool = False,
    ml_lojas: list[str] | None = None,
    amazon_lojas: list[str] | None = None,
    agora: datetime | None = None,
) -> list[Chamado]:
    """Devoluções da Shopee contestadas PELA API que o executor de leitura deve
    reler no Seller Center — a fila do `/agent/leitor/fila`. Com `ml_lojas`
    (30/09) entram também as consultas do formulário de ajuda do ML dessas lojas
    (chave de `loja_ml`: "forpaper", "aguiar2") — a lista é das lojas em que o
    robô tem perfil do ML, pelo mesmo motivo de `contas`. `amazon_lojas` (05/11)
    faz o mesmo com os casos do suporte da Amazon (chave de `loja_amazon`).

    Vinicius 24/09 (296012): a API da Shopee só dá códigos; a fala do agente
    ("não será possível aprovar sua solicitação…") mora no "Histórico da
    Solicitação" da tela. Às 16:09 a API ainda dizia "aguardando análise" de uma
    recusa das 15:59, e a IA de Chamado mandou aguardar. A `fila` acima NÃO
    serve: ela entrega só caso aberto NA TELA (protocolo de tela), e estes têm o
    `return_sn` da API — o robô acha a devolução pelo número do PEDIDO.

    Entra o mesmo conjunto que o `chamados_devolucao_sync` acompanha pela API
    (abertura enviada, ou falhada porque a disputa já existia/fechou), só Shopee,
    vivo e sem decisão final. Cadência e claim são os da `fila`.

    `contas`: só as lojas que o robô tem perfil pra abrir — sem isso, caso de
    loja sem perfil voltaria sempre primeiro (NULLS FIRST) e tomaria o lugar
    dos outros. `espiar`: devolve sem marcar a entrega (modo seco do robô, e a
    conferência de quais casos entrariam). `portal` (25/09): entrega também as
    consultas do Portal de Atendimento — só quando o executor pede, pra versão
    antiga dele (que só sabe buscar o pedido no Seller Center) não ler o lugar
    errado."""
    agora = agora or datetime.now(UTC)
    ultima_fala = _ultima_fala_at()
    ja_decidido = decidido_sql()
    ramos = []
    shopee = condicoes_do_leitor(portal=portal, consultas=consultas, agora=agora)
    if contas is None:
        ramos.append(and_(*shopee))
    else:
        nomes = sorted({c.strip().lower() for c in contas if (c or "").strip()})
        if nomes:
            ramos.append(
                and_(*shopee, func.lower(func.trim(func.coalesce(Chamado.conta, ""))).in_(nomes))
            )
    lojas = sorted({loja_ml(x) for x in ml_lojas or []} - {""})
    if lojas:
        ramos.append(and_(*condicoes_consulta_ml(), loja_ml_sql().in_(lojas)))
        ramos.append(and_(*condicoes_consulta_ml_ligada(), loja_ml_sql().in_(lojas)))
    lojas_amazon = sorted({loja_amazon(x) for x in amazon_lojas or []} - {""})
    if lojas_amazon:
        ramos.append(and_(*condicoes_caso_amazon(), loja_amazon_sql().in_(lojas_amazon)))
    if not ramos:
        return []
    conds = [
        or_(*ramos),
        or_(
            Chamado.leitura_robo_claim_at.is_(None),
            Chamado.leitura_robo_claim_at < agora - CLAIM_STALE,
        ),
        or_(
            Chamado.leitura_robo_at.is_(None),
            # decidido (28/09, 290730): uma leitura logo depois da decisão — a
            # fala final da Shopee sai junto com ela — e depois 1×/dia
            and_(
                ja_decidido,
                or_(
                    Chamado.leitura_robo_at < Chamado.status_plataforma_at,
                    Chamado.leitura_robo_at < agora - INTERVALO_FRIO,
                ),
            ),
            and_(
                ~ja_decidido,
                ultima_fala >= agora - FRIO,
                Chamado.leitura_robo_at < agora - INTERVALO,
            ),
            and_(
                ~ja_decidido,
                or_(ultima_fala.is_(None), ultima_fala < agora - FRIO),
                Chamado.leitura_robo_at < agora - INTERVALO_FRIO,
            ),
        ),
    ]
    q = (
        select(Chamado)
        .where(*conds)
        .order_by(Chamado.leitura_robo_at.asc().nulls_first(), Chamado.created_at)
        .limit(limite)
    )
    if espiar:
        return list((await session.execute(q)).scalars().all())
    rows = (await session.execute(q.with_for_update(skip_locked=True))).scalars().all()
    for ch in rows:
        ch.leitura_robo_claim_at = agora
    await session.commit()
    logger.info(
        "chamados_leitor_fila",
        casos=len(rows),
        contas=len(contas or []),
        ml_lojas=len(lojas),
        amazon_lojas=len(lojas_amazon),
    )
    return list(rows)


def e_devolucao_shopee_da_api(ch: Chamado) -> bool:
    """O chamado é do tipo que o executor de leitura atende — o `/agent/leitor/
    resultado` recusa o resto (a senha dele não escreve em qualquer chamado)."""
    return (
        (ch.origem or "") == "devolucao"
        and (ch.canal or "") == "api"
        and not bool(ch.chamado_de_tela)
        and (ch.plataforma or "").strip().lower() in chamados_svc.apelidos_da_plataforma("shopee")
    )


async def proxima_leitura(
    session: AsyncSession, ch: Chamado, *, ok: bool, agora: datetime | None = None
) -> datetime:
    """Quando a fila devolve este caso — pelos MESMOS ramos que a `fila` usa
    (decidido: 1×/dia, 28/09).

    Antes isto era sempre "+3 h", e mentia em dois dos três casos documentados: o
    caso frio volta em 24 h, e a leitura que falhou volta pelo vencimento do claim,
    em 30 min. Campo informativo que mente é pior que campo ausente: o robô se
    organiza por ele."""
    agora = agora or datetime.now(UTC)
    if not ok:
        return agora + CLAIM_STALE
    if decidido(ch):
        return agora + INTERVALO_FRIO
    ultima = (
        await session.execute(
            select(func.max(func.coalesce(ChamadoMensagem.enviada_at, ChamadoMensagem.created_at)))
            .where(
                ChamadoMensagem.chamado_id == ch.id,
                ChamadoMensagem.direcao.in_(("enviada", "recebida")),
            )
        )
    ).scalar_one_or_none()
    if ultima is not None and ultima.tzinfo is None:
        ultima = ultima.replace(tzinfo=UTC)
    frio = ultima is None or ultima < agora - FRIO
    return agora + (INTERVALO_FRIO if frio else INTERVALO)


# ------------------------------------------------- o que o robô leu de volta


async def _nossas_falas(session: AsyncSession, ch: Chamado) -> set[str]:
    """Textos que NÓS mandamos neste chamado — o guarda de eco compara com eles."""
    textos = (
        (
            await session.execute(
                select(ChamadoMensagem.texto).where(
                    ChamadoMensagem.chamado_id == ch.id,
                    ChamadoMensagem.direcao == "enviada",
                )
            )
        )
        .scalars()
        .all()
    )
    return {_chave(t) for t in textos if (t or "").strip()}


async def _ja_recebidas(session: AsyncSession, ch: Chamado) -> set[tuple[str, datetime | None]]:
    """(texto, quando) das falas da plataforma que já estão no histórico.

    A chave inclui a HORA de propósito. Só pelo texto, uma fala NOVA com texto
    idêntico a uma antiga sumia em silêncio — e as plataformas respondem com frase
    padronizada o tempo todo ("Estamos analisando sua solicitação"). Como reler a
    mesma página devolve o mesmo `quando`, a proteção contra o texto refluído
    continua valendo."""
    linhas = (
        await session.execute(
            select(ChamadoMensagem.texto, ChamadoMensagem.enviada_at, ChamadoMensagem.created_at)
            .where(
                ChamadoMensagem.chamado_id == ch.id,
                ChamadoMensagem.direcao == "recebida",
            )
        )
    ).all()
    return {
        (_chave(t), (enviada or criada))
        for t, enviada, criada in linhas
        if (t or "").strip()
    }


def _chave(texto: str | None) -> str:
    """Chave de comparação: sem HTML e com os espaços normalizados. A página do
    Seller Center reflui o texto entre uma leitura e outra — comparar cru faria a
    MESMA resposta entrar de novo a cada 3 h e o caso ficaria preso em
    "plataforma respondeu"."""
    return " ".join(limpar_html(texto or "").split()).strip().lower()


def _dia_sp(quando: datetime):
    if quando.tzinfo is None:
        quando = quando.replace(tzinfo=chamados_svc.SAO_PAULO)
    return quando.astimezone(chamados_svc.SAO_PAULO).date()


def _quando_do_dia(quando: datetime, agora: datetime) -> datetime:
    """Fala só com o dia: grava no FIM do dia (23:59:59 de São Paulo), ou na hora
    da leitura se o dia é hoje. Puxar pra tarde é de propósito: se nós e eles
    falamos no mesmo dia, a fala deles não pode cair antes da nossa e sumir da
    coluna "Últ. resposta" — o pior que acontece é a linha pedir uma olhada a mais."""
    fim = datetime.combine(_dia_sp(quando), datetime.max.time(), chamados_svc.SAO_PAULO)
    return min(fim.replace(microsecond=0), agora)


def _ja_vista_no_dia(
    chave: str, dia, vistas: set[tuple[str, datetime | None]]
) -> bool:
    """Mesma fala no mesmo dia, ou (texto longo) já contida numa recebida — o
    monitor do e-mail gravava a resposta do ML com cabeçalho e rodapé da página
    ("Mercado Livre 24 de setembro … Retomar consulta … CNPJ"), e a releitura não
    pode duplicar o que ele já trouxe."""
    for c, q in vistas:
        if c == chave and q is not None and _dia_sp(q) == dia:
            return True
        if len(chave) >= 80 and chave != c and chave in c:
            return True
    return False


def _quando_valido(ch: Chamado, quando: datetime, agora: datetime) -> tuple[datetime, bool]:
    """A hora da tela, com tolerância dos DOIS lados. Data ingênua é lida como
    horário de São Paulo (é o fuso das telas que o robô abre).

    O futuro é óbvio (relógio torto). O passado é o perigoso: "19/09" lido com o ano
    errado enterra a fala no fundo do histórico, a linha não reage, e como o dedupe
    guarda (texto, hora) a releitura seguinte não conserta — o erro fica. Por isso
    qualquer data absurdamente anterior ao nascimento do chamado também é clampada,
    com o mesmo aviso. A folga é generosa (`PASSADO_TOLERADO`): caso da plataforma
    pode ser legitimamente mais velho que a linha do DaVinci."""
    if quando.tzinfo is None:
        quando = quando.replace(tzinfo=chamados_svc.SAO_PAULO)
    if quando > agora + FUTURO_TOLERADO:
        return agora, True
    nascimento = ch.created_at
    if nascimento is not None:
        if nascimento.tzinfo is None:
            nascimento = nascimento.replace(tzinfo=UTC)
        if quando < nascimento - PASSADO_TOLERADO:
            return nascimento, True
    return quando, False


async def gravar_historico(session: AsyncSession, ch: Chamado, texto: str) -> bool:
    """A conversa COMPLETA da página numa mensagem só por chamado, atualizada
    quando muda. `direcao=sistema`: é contexto pra quem analisa, não resposta —
    o cérebro, a fila de envio e o cálculo do Status não a enxergam."""
    texto = limpar_html(texto or "").strip()
    if not texto:
        return False
    m = (
        await session.execute(
            select(ChamadoMensagem)
            .where(
                ChamadoMensagem.chamado_id == ch.id,
                ChamadoMensagem.tipo == TIPO_HISTORICO,
                # M-822: as falas da loja copiadas do Atendimento também são `historico`
                # (enviadas); a página inteira do caso é só a de sistema.
                ChamadoMensagem.direcao == "sistema",
            )
            .order_by(ChamadoMensagem.created_at)
            .limit(1)
        )
    ).scalar_one_or_none()
    if m is not None:
        if (m.texto or "").strip() == texto:
            return False
        m.texto = texto
        return True
    session.add(
        chamados_svc.nova_mensagem(
            ch,
            texto=texto,
            tipo=TIPO_HISTORICO,
            direcao="sistema",
            autor_nome=AUTOR_ROBO_LEITURA,
            status="registrada",
        )
    )
    return True


async def registrar(
    session: AsyncSession,
    ch: Chamado,
    *,
    ok: bool = True,
    erro: str | None = None,
    falas: list[FalaLida] | None = None,
    historico: str | None = None,
    encerrado: bool = False,
    pendencias: list[str] | None = None,
    agora: datetime | None = None,
) -> Resultado:
    """O robô voltou da tela. Commita.

    `pendencias` (25/09, 296012): o que a tela PEDE de nós com prazo ("A Shopee
    pede evidência até 26/09/2026 …"). Entra UMA vez por texto como fala da
    plataforma — a linha sai de "Aguard. Plataforma", a IA de Chamado lê e a
    pessoa vê o prazo antes de vencer.

    `ok=False`: nada é gravado e `leitura_robo_at` NÃO avança (o caso continua
    "não lido"); o claim de 30 min vira o backoff natural. Leitura que para de
    funcionar tem que ser vista — foi o silêncio que criou este problema: quem
    cobra é o Vigia Robô Leitura de Chamados (caso que não avança)."""
    agora = agora or datetime.now(UTC)
    plat = (ch.plataforma or "").strip().lower() or None
    if not ok:
        ch.leitura_robo_claim_at = agora
        await session.commit()
        logger.warning(
            "chamados_leitura_falhou", chamado_id=str(ch.id), plat=plat, err=(erro or "")[:200]
        )
        return Resultado()

    out = Resultado()
    nossas = await _nossas_falas(session, ch)
    vistas = await _ja_recebidas(session, ch)
    lista = list(falas or [])
    for pos, fala in enumerate(lista):
        texto = limpar_html(fala.texto or "").strip()
        if not texto:
            continue
        chave = _chave(texto)
        if chave in nossas:
            # A nossa própria fala voltando da página. Deixá-la entrar como
            # `recebida` jogaria a coluna "Últ. resposta" pro lado errado e a
            # linha pediria gente à toa.
            out.ecos += 1
            continue
        if fala.so_dia:
            if _ja_vista_no_dia(chave, _dia_sp(fala.quando), vistas):
                out.duplicadas += 1
                continue
            # duas falas no mesmo dia ficam na ordem da página: 1 s entre elas
            quando = _quando_do_dia(fala.quando, agora) - timedelta(seconds=len(lista) - 1 - pos)
            quando, clampada = _quando_valido(ch, quando, agora)
        else:
            quando, clampada = _quando_valido(ch, fala.quando, agora)
        if (chave, quando) in vistas:
            out.duplicadas += 1
            continue
        m = chamados_svc.nova_mensagem(
            ch,
            texto=texto,
            tipo="resposta",
            direcao="recebida",
            autor_nome=(fala.autor or "").strip() or AUTOR_ROBO_LEITURA,
            status="registrada",
        )
        m.canal = "robo"
        m.created_at = quando
        m.enviada_at = quando
        session.add(m)
        vistas.add((chave, quando))
        out.falas_novas += 1
        if clampada:
            session.add(
                chamados_svc.registrar_sistema(
                    ch,
                    "Hora da fala ilegível na tela da plataforma — gravada com a hora da leitura.",
                )
            )
    if pendencias:
        ja = {
            _chave(t)
            for t in (
                await session.execute(
                    select(ChamadoMensagem.texto).where(
                        ChamadoMensagem.chamado_id == ch.id,
                        ChamadoMensagem.direcao == "recebida",
                    )
                )
            ).scalars()
        }
        for p in pendencias:
            texto = (p or "").strip()
            if not texto or _chave(texto) in ja:
                continue
            m = chamados_svc.nova_mensagem(
                ch,
                texto=texto,
                tipo="resposta",
                direcao="recebida",
                autor_nome="Shopee (pedido na tela)",
                status="registrada",
            )
            m.canal = "robo"
            m.created_at = m.enviada_at = agora
            session.add(m)
            ja.add(_chave(texto))
            out.pendencias_novas += 1
    if historico:
        out.historico_alterado = await gravar_historico(session, ch, historico)
    if encerrado:
        chamados_svc.encerrado_pelo_robo(session, ch)
    out.encerrado = bool(ch.resolvido or ch.status_plataforma in chamados_svc.STATUS_FINAIS)
    ch.leitura_robo_at = agora
    ch.leitura_robo_claim_at = None
    await session.commit()
    logger.info(
        "chamados_leitura_registrada",
        chamado_id=str(ch.id),
        plat=plat,
        falas_novas=out.falas_novas,
        ecos=out.ecos,
        duplicadas=out.duplicadas,
        historico=out.historico_alterado,
        encerrado=out.encerrado,
    )
    return out


# 13/11/2026 (Vinicius, 296423: "a tela do chamado está em branco"): a IA de Chamado
# conversa NA TELA com a atendente da Shopee (Assistente do Vendedor) e o protocolo
# desse chat não é consulta do Portal — conferido na KFA: /detail/<nº> abre vazio e
# a busca "ID da Consulta" diz "Sem consulta". Nenhum robô de leitura traz essa
# conversa; quem tem o texto é a IA, que manda as falas junto da decisão.
JANELA_FALA_TELA = timedelta(minutes=5)


async def gravar_conversa_da_tela(
    session: AsyncSession,
    ch: Chamado,
    falas: list,
    *,
    autor_nosso: str,
    agora: datetime,
) -> int:
    """Grava as falas que a IA viu na tela (`AgentFalaTelaIn`: quem, texto, quando,
    autor) como conversa do chamado. A nossa vira réplica JÁ ENVIADA (nenhuma fila
    manda de novo); a da plataforma vira resposta. As duas aparecem na "Conversa
    com a plataforma" com a hora da tela.

    Ficam de fora a repetida (mesmo lado, mesmo texto, até 5 min de diferença — a
    IA pode mandar de novo numa rodada seguinte) e a nossa fala mandada como se
    fosse deles. Todas ficam ANTES de `agora`, inclusive o `updated_at`: a análise
    que vem junto é gravada em `agora` e tem de ser a mais nova, senão a IA
    acordaria pra ler a resposta que ela mesma acabou de gravar. Não commita."""
    existentes = (
        await session.execute(
            select(
                ChamadoMensagem.direcao,
                ChamadoMensagem.texto,
                ChamadoMensagem.enviada_at,
                ChamadoMensagem.created_at,
            ).where(
                ChamadoMensagem.chamado_id == ch.id,
                ChamadoMensagem.direcao.in_(("enviada", "recebida")),
            )
        )
    ).all()
    vistas = [(d, _chave(t), e or c) for d, t, e, c in existentes if (t or "").strip()]
    nossas = {k for d, k, _q in vistas if d == "enviada"}
    plat = (ch.plataforma or "").strip().capitalize() or "Plataforma"
    novas = 0
    total = len(falas)
    for pos, fala in enumerate(falas):
        texto = limpar_html(fala.texto or "").strip()
        if not texto:
            continue
        direcao = "enviada" if fala.quem == "nos" else "recebida"
        chave = _chave(texto)
        if direcao == "recebida" and chave in nossas:
            continue
        quando, _clampada = _quando_valido(ch, fala.quando, agora)
        # A tela mostra só HH:MM: falas do mesmo minuto ficam na ordem em que vieram.
        quando = min(
            quando + timedelta(milliseconds=pos),
            agora - timedelta(seconds=total - pos),
        )
        if any(
            d == direcao and k == chave and q is not None and abs(q - quando) <= JANELA_FALA_TELA
            for d, k, q in vistas
        ):
            continue
        nossa = direcao == "enviada"
        m = chamados_svc.nova_mensagem(
            ch,
            texto=texto,
            tipo="replica" if nossa else "resposta",
            direcao=direcao,
            autor_nome=autor_nosso if nossa else (fala.autor or f"{plat} · na tela"),
            status="enviada" if nossa else "registrada",
        )
        m.canal = "robo"
        m.created_at = m.enviada_at = m.updated_at = quando
        session.add(m)
        vistas.append((direcao, chave, quando))
        if nossa:
            nossas.add(chave)
        novas += 1
    return novas


NOTA_CONVERSA_MAX = 8000


def nota_da_conversa_da_tela(falas: list, *, titulo: str) -> str | None:
    """A conversa da tela como NOTA (texto de sistema), uma linha por fala com dia e
    hora de Brasília. 13/11/2026 (297587): na abertura do ML a conversa é com o
    assistente, antes de existir consulta, e a abertura pode ter falhado pedindo
    gente — gravada como fala, ela viraria a "última fala" e tiraria o chamado de
    Análise Humano. Nota aparece na coluna da conversa e não mexe no Status."""
    linhas = []
    for f in falas:
        texto = limpar_html(f.texto or "").strip()
        if not texto:
            continue
        quando = f.quando if f.quando.tzinfo else f.quando.replace(tzinfo=chamados_svc.SAO_PAULO)
        hora = quando.astimezone(chamados_svc.SAO_PAULO).strftime("%d/%m %H:%M")
        quem = "nós" if f.quem == "nos" else (f.autor or "plataforma")
        linhas.append(f"{hora} · {quem}: {texto}")
    if not linhas:
        return None
    nota = f"{titulo}\n" + "\n".join(linhas)
    if len(nota) > NOTA_CONVERSA_MAX:
        nota = nota[: NOTA_CONVERSA_MAX - 1].rstrip() + "…"
    return nota


async def furar_a_fila(session: AsyncSession, ch: Chamado) -> None:
    """Botão Atualizar num caso de tela: não há API pra consultar, então o que
    "atualizar" pode significar é "lê este antes dos outros" — zera a âncora e o
    caso vai pro topo da fila (NULLS FIRST) no próximo poll do robô."""
    ch.leitura_robo_at = None
    ch.leitura_robo_claim_at = None
    await session.commit()


async def e_caso_de_tela(session: AsyncSession, ch: Chamado) -> bool:
    """Este chamado foi aberto na TELA? (a abertura saiu pelo robô, o número em
    `chamado` é protocolo de tela e nenhuma API sabe responder por ele)"""
    achou = (
        await session.execute(
            select(ChamadoMensagem.id)
            .where(
                ChamadoMensagem.chamado_id == ch.id,
                ChamadoMensagem.tipo == "abertura",
                ChamadoMensagem.canal == "robo",
                ChamadoMensagem.status == "enviada",
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    return achou is not None
