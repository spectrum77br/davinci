"""Botões INFORMAR (admin-only) — resumo sob demanda via Threema.

Contextos:
- `logistica`: manda a lista dos pedidos ACOMPANHADOS no painel Logística
  (mesma regra de visibilidade do painel, incluindo o passe-livre de
  "Problemas"), no formato `pedido marketplace - conta - status plataforma`
  (a situação do Bling saiu na Prévia 185, M-1079).
- `controle_estoque`: manda os pedidos movidos pra Aguardando Cancelamento por
  falta de estoque (marca `sem_estoque` na nf_faturamento) que AINDA estão
  nessa situação no Bling.
- `margem`: manda os pedidos pendentes de análise na aba Pendentes da Margem
  (mesmo WHERE da listagem com status=Pendente), UMA MENSAGEM POR PEDIDO com
  conta, produto, motivo, margem vs mínima e lucro — pedido do Eduardo
  (02/09): "veio todas as margens que deram negativa juntos, tem que ser
  separado com o nome da conta, a diferença de valor"; nome do produto na
  mensagem em 03/09 ("tem que ser bem completinho").
- `devolucoes`: manda os pedidos da aba Acompanhamento de Devoluções (todos em
  Aguardando Devolução no Bling), uma linha por pedido com tempo parado e
  última localização — pedido do Eduardo (03/09): "em devoluções criar um
  botao informar igual, na margem".

Há ainda um quarto cadastro SEM envio manual: `margem_auto`, quem recebe o
aviso automático que o robô da Margem manda NA HORA em que segura (desde
02/12/2026 perguntando se aprova, com o link pelo celular — o robô não
reprova mais sozinho) ou desconfia de um pedido
(services/margem_auto_hold._avisar_threema). Ele aceita GET/PUT como os
demais, mas `/enviar` não existe pra ele — quem envia é o robô. Desde
25/09/2026 ele NÃO tem linha própria: GET/PUT leem e gravam a lista "Avisar"
do Robô da Margem em Ouvidoria › Robôs (`ouvidoria_robos.threema_recipients`
de `vigia_margem`) — uma lista só pro aviso de cada pedido e pro resumo das
pendências (migração 0325 juntou as duas). Desde a F3/C10b (tarefa 16) os
avisos que a leem (25 a 27 e o resumo do robô, 34) e o Informar da Margem
(28) leem o Cadastro: as duas listas da Margem ficam congeladas (PUT 410).

Cada contexto tem seu cadastro de destinatários (`threema_informar_config`),
editado no modal do botão. O diretório de opções vem do CADASTRO DE USUÁRIOS
(campo Threema da tela Usuários — Eduardo 02/09: "eu vou alimentar os
codigos threemas tem que aparecer no para informar das abas que tem"),
completado pelas entradas legadas do `.env` cujo ID ninguém tem no cadastro.
Tudo aqui exige admin — botão, cadastro e envio —
com UMA exceção: alguns contextos (a Margem, a aba Amazon, a IA de Chamado e
a Denúncia) também liberam o gerente por e-mail (_EMAILS_EXTRAS; pedido do
Eduardo 01/09: "pro cairo que é gerente pode aparecer informar na aba
margem"). Desde a limpeza da tarefa 16 (C12) essa exceção vale só para LER
e ENVIAR: gravar a lista é só de admin.

Cadastros › Envios Threema (tarefa 16, F2): quando TODOS os envios que leem
a lista de um contexto já leem o Cadastro (`migrado=True` no catálogo), quem
recebe passa a ser escolhido só lá, só por admin. O PUT daquele contexto
responde 410 (uma aba velha aberta não grava sem efeito; o PUT que só repete
a lista congelada — o "Enviar agora" do modal antigo salva antes de mandar —
responde 200 sem gravar, para o envio seguir), o GET continua
mostrando a lista antiga (congelada, é a reserva de emergência) e o
"Enviar agora" manda pelo núcleo do Cadastro (`threema_envios.enviar`), para
quem pode usar o botão hoje: desligado ou ninguém para receber → 422, como a
lista vazia de antes.
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

import structlog
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_active_user
from app.models import (
    BlingOrder,
    Logistica,
    NfFaturamento,
    OuvidoriaRobo,
    StoreInfo,
    ThreemaInformarConfig,
    User,
    UserRole,
)
from app.routers.nf import _SITUACAO_AGUARDANDO_CANCELAMENTO
from app.schemas.informar import InformarConfigIn, InformarConfigOut, InformarEnviarOut
from app.services import (
    aprovar_link,
    informar,
    ouvidoria,
    threema,
    threema_envios,
    threema_registro,
)
from app.services.equipes import equipes_do_cadastro, rotulo_da_loja
from app.services.logistica_ingest import _ids_pendentes
from app.services.margem_auto_hold import _motivo as _motivo_margem
from app.services.pedido_texto import pedido_rotulo
from app.services.plataformas import plataformas_do_cadastro
from app.services.threema_catalogo import CATALOGO, EnvioDef, K
from app.services.verificar_margem import SNAPSHOT_TABLE

logger = structlog.get_logger()

router = APIRouter(prefix="/api/informar", tags=["informar"])

# Contextos com cadastro (GET/PUT). `margem_auto` NÃO tem envio manual — é a
# lista do aviso automático do auto-hold (ver docstring do módulo).
# `devolucoes` (Eduardo 03/09: "em devoluções criar um botao informar igual,
# na margem"): manda a aba Acompanhamento — pedidos em Aguardando Devolução,
# com tempo parado e última localização.
# `juridico` (Eduardo 04/09): destinatários do "Encaminhar ao jurídico" da aba
# Chamados — só cadastro aqui; o envio sai de POST /api/chamados/{id}/juridico.
# Desde a F2/C9d fica congelado (reserva de emergência): quem recebe se escolhe
# em Cadastros › Envios Threema (o mesmo vale para `chamados_ia`,
# `denuncia_robo` e `denuncia_relatorio`, abaixo).
# `logistica_amazon` / `logistica_amazon_auto` (Vinicius 15/09, projeto Amazon):
# botão Informar da aba Amazon da Logística. O manual manda a lista dos
# pedidos de Envio próprio em trânsito (previsão dos Correios + data máxima
# da Amazon); o `_auto` é quem recebe os avisos do robô (3 dias antes do
# prazo, previsão vencida, prazo vencido — services/logistica_amazon_avisos).
_CONTEXTOS = (
    "logistica",
    "controle_estoque",
    "margem",
    "margem_auto",
    "devolucoes",
    "juridico",
    "logistica_amazon",
    "logistica_amazon_auto",
    # Aviso automático do prazo de resposta nas devoluções (Acompanhamento) —
    # services/devolucao_acao_avisos. Era o cadastro do modal Informar da aba;
    # desde a F2/C9c fica congelado (reserva de emergência) e quem recebe se
    # escolhe em Cadastros › Envios Threema.
    "devolucoes_auto",
    # 30/09: IA de Chamado parada em "não sou robô"/login na tela da loja —
    # services/chamados_ia_aviso. Era o cadastro da aba Chamados › IA de
    # Chamado (e a reserva do `denuncia_robo`); congelado desde a F2/C9d.
    "chamados_ia",
    # 05/10: robô de Denúncia precisando de alguém (captcha na tela, robô parado,
    # mini sem notícia, SEI pedindo código) — services/denuncia_robo_aviso.
    # Era o cadastro da aba Denúncia › Robô › Ocorrências; congelado desde a
    # F2/C9d.
    "denuncia_robo",
    # 06/10: relatório do dia do robô de Denúncia, todo dia às 7h — services/
    # denuncia_relatorio_threema. Era o cadastro da aba Denúncia › Robô ›
    # Ocorrências; congelado desde a F2/C9d.
    "denuncia_relatorio",
    # 06/10: aviso da Conferência Shopee quando a rodada fecha (resumo + link
    # do Excel) — services/conferencia_shopee/threema_aviso. A migration 0375
    # criou a linha vazia (ninguém recebia até alguém escolher); depois, a
    # mesma lista para o ML e a Amazon. Congelado desde a F2/C9e (reserva de
    # emergência): cada marketplace é um envio em Cadastros › Envios Threema.
    "conferencia_shopee",
)
_CONTEXTOS_ENVIO = ("logistica", "controle_estoque", "margem", "devolucoes", "logistica_amazon")
# O envio do catálogo (Cadastros › Envios Threema) de cada botão Informar: é a
# marca do registro de cada mensagem (`threema_registro.envio`).
_CHAVE_ENVIO = {
    "logistica": K.LOGISTICA_INFORMAR,
    "controle_estoque": K.CONTROLE_ESTOQUE_INFORMAR,
    "margem": K.MARGEM_INFORMAR,
    "devolucoes": K.DEVOLUCOES_INFORMAR,
    "logistica_amazon": K.LOGISTICA_AMAZON_INFORMAR,
}


def _envios_da_lista(contexto: str) -> list[EnvioDef]:
    """Os envios do catálogo que leem a lista deste contexto (o `Legado` de
    cada um): a linha do Informar, ou — no `margem_auto` — a lista "Avisar"
    do Robô da Margem na Ouvidoria."""
    if contexto == _CONTEXTO_ROBO_MARGEM:
        return [d for d in CATALOGO.values() if d.legado.robo == _ROBO_MARGEM]
    return [d for d in CATALOGO.values() if contexto in d.legado.informar]


def _lista_no_cadastro(contexto: str) -> list[EnvioDef]:
    """Os envios deste contexto quando TODOS já leem o Cadastro (a lista
    antiga não muda mais nada); vazio enquanto algum ainda a lê."""
    envios = _envios_da_lista(contexto)
    return envios if envios and all(d.migrado for d in envios) else []


# O modal antigo (`contextoAuto`) mostrava UMA lista com a união dos dois
# cadastros e gravava essa mesma lista nos dois (InformarThreemaModal.vue de
# antes da F2).
_PAR_DO_MODAL_ANTIGO = {
    "margem": "margem_auto",
    "margem_auto": "margem",
    "devolucoes": "devolucoes_auto",
    "devolucoes_auto": "devolucoes",
    "logistica_amazon": "logistica_amazon_auto",
    "logistica_amazon_auto": "logistica_amazon",
}


async def _lista_congelada(session: AsyncSession, contexto: str) -> list[str]:
    """A lista antiga do contexto, como o GET a mostra."""
    if contexto == _CONTEXTO_ROBO_MARGEM:
        robo = await session.get(OuvidoriaRobo, _ROBO_MARGEM)
        return threema.parse_recipients(robo.threema_recipients if robo else "")
    row = await _config_row(session, contexto)
    return threema.parse_recipients(row.recipients if row else "")


async def _resalvar_sem_mudanca(
    session: AsyncSession, contexto: str, recebidos: list[str]
) -> list[str] | None:
    """A lista congelada do contexto quando o PUT só repete o que o GET
    mostrou (None se mudou algo). É o "Enviar agora" do modal antigo — uma
    aba aberta antes da publicação —, que salva a seleção antes de mandar:
    sem mudança, responder 200 deixa ele seguir para o POST /enviar (que já
    manda pelo Cadastro) em vez de parar num 410 que ele não mostra."""
    atual = await _lista_congelada(session, contexto)
    conjuntos = [set(atual)]
    par = _PAR_DO_MODAL_ANTIGO.get(contexto)
    if par is not None:
        conjuntos.append(set(atual) | set(await _lista_congelada(session, par)))
    return atual if set(recebidos) in conjuntos else None


# Não-admins liberados POR CONTEXTO (e-mail minúsculo), só para LER (o GET e
# o "quem recebe" leve de Cadastros › Envios Threema, que usa esta mesma
# porta) e ENVIAR (o "Enviar agora"). Gravar a lista é só de admin
# (`_exige_admin_para_gravar`) — "só ADM altera quem recebe", decisão do dono
# em 23/11; nas listas que já leem o Cadastro, o PUT responde 410 para todos.
# Na Margem, o gerente (Cairo) vê e usa o botão de lá (o "Enviar agora", pela
# API, e vê quem recebe o aviso automático); Logística e Controle de Estoque
# seguem admin-only. Espelho no front: INFORMAR_MARGEM_USERS em
# components/MargemPainel.vue — mudou aqui, muda lá.
_EMAILS_MARGEM = frozenset({"sa.geral@tutamail.com"})
_EMAILS_EXTRAS: dict[str, frozenset[str]] = {
    "margem": _EMAILS_MARGEM,
    "margem_auto": _EMAILS_MARGEM,
    # Aba Amazon da Logística: "igual ao Margem" (Vinicius 15/09) — o gerente
    # também vê e cadastra. Espelho no front: INFORMAR_AMAZON_USERS em
    # pages/logistica.vue.
    "logistica_amazon": _EMAILS_MARGEM,
    "logistica_amazon_auto": _EMAILS_MARGEM,
    # IA de Chamado: o aviso de "parou no não sou robô" vai pro Cairo (30/09) —
    # ele também vê quem recebe (escolher, desde a F2/C9d, só admin, em
    # Cadastros › Envios Threema). Espelho no front: AVISO_IA_USERS em
    # components/ChamadosPainel.vue.
    "chamados_ia": _EMAILS_MARGEM,
    # Robô de Denúncia: "só o Cairo recebe, que sou eu" (05/10) — ele também
    # vê quem recebe (escolher, desde a F2/C9d, só admin). Espelho no front:
    # AVISO_ROBO_USERS em components/DenunciaRobo.vue.
    "denuncia_robo": _EMAILS_MARGEM,
    "denuncia_relatorio": _EMAILS_MARGEM,
}


def _valida_contexto(contexto: str) -> str:
    if contexto not in _CONTEXTOS:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail={"code": "contexto_desconhecido"}
        )
    return contexto


def _exige_acesso(user: User, contexto: str) -> None:
    """Ler e enviar: admin sempre; não-admin só se o e-mail estiver liberado
    pro contexto (`_EMAILS_EXTRAS`)."""
    if user.role == UserRole.ADMIN:
        return
    email = (user.email or "").strip().lower()
    if email in _EMAILS_EXTRAS.get(contexto, frozenset()):
        return
    raise HTTPException(status.HTTP_403_FORBIDDEN, detail={"code": "admin_only"})


def _exige_admin_para_gravar(user: User) -> None:
    """Gravar a lista antiga: só admin (o `_EMAILS_EXTRAS` não vale aqui)."""
    if user.role != UserRole.ADMIN:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail={"code": "admin_only"})


async def _diretorio(session: AsyncSession) -> list[dict[str, str]]:
    """Opções de destinatário `[{id, nome}]` pro seletor do modal — a lista
    mora em `threema.diretorio` (usuários ativos com Threema + `.env`), a
    mesma que a Ouvidoria › Robôs usa."""
    return await threema.diretorio(session)


async def _config_row(
    session: AsyncSession, contexto: str
) -> ThreemaInformarConfig | None:
    return (
        await session.execute(
            select(ThreemaInformarConfig).where(
                ThreemaInformarConfig.contexto == contexto
            )
        )
    ).scalar_one_or_none()


# `margem_auto` é a lista do Robô da Margem na Ouvidoria (ver docstring).
_CONTEXTO_ROBO_MARGEM = "margem_auto"
_ROBO_MARGEM = "vigia_margem"


async def _robo_margem(session: AsyncSession) -> OuvidoriaRobo:
    """A linha do Robô da Margem — criada pelo catálogo se ainda não existe
    (banco novo antes de alguém abrir a Ouvidoria)."""
    robo = await session.get(OuvidoriaRobo, _ROBO_MARGEM)
    if robo is None:
        await ouvidoria.sincronizar_catalogo(session)
        robo = await session.get(OuvidoriaRobo, _ROBO_MARGEM)
    if robo is None:  # o catálogo sempre tem o robô; defesa pro type-checker
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail={"code": "robo_desconhecido"})
    return robo


def _to_config_out(
    contexto: str,
    row: ThreemaInformarConfig | None,
    destinatarios: list[dict[str, str]],
) -> InformarConfigOut:
    return InformarConfigOut(
        contexto=contexto,
        recipients=threema.parse_recipients(row.recipients if row else ""),
        destinatarios=destinatarios,
    )


@router.get("/{contexto}", response_model=InformarConfigOut)
async def get_config(
    contexto: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_active_user)],
) -> InformarConfigOut:
    """Cadastro atual + diretório de destinatários (pro modal do botão)."""
    contexto = _valida_contexto(contexto)
    _exige_acesso(user, contexto)
    if contexto == _CONTEXTO_ROBO_MARGEM:
        robo = await _robo_margem(session)
        await session.commit()  # o catálogo pode ter acabado de criar a linha
        return InformarConfigOut(
            contexto=contexto,
            recipients=threema.parse_recipients(robo.threema_recipients or ""),
            destinatarios=await _diretorio(session),
        )
    return _to_config_out(
        contexto, await _config_row(session, contexto), await _diretorio(session)
    )


@router.put("/{contexto}", response_model=InformarConfigOut)
async def put_config(
    contexto: str,
    body: InformarConfigIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_active_user)],
) -> InformarConfigOut:
    """Salva quem recebe o relatório deste contexto. Aceita só IDs que existem
    no diretório (cadastro de usuários + `.env` legado; o modal manda os
    marcados). Contexto cujos envios já leem o Cadastro: 410 (quem recebe é
    escolhido em Cadastros › Envios Threema, só por admin) — fora o PUT que
    só repete a lista congelada (o "Enviar agora" do modal antigo salva
    antes de mandar): 200 sem gravar nada. Gravar (contexto que ainda não lê
    o Cadastro — desde a F3/C10b, nenhum): só admin."""
    contexto = _valida_contexto(contexto)
    _exige_acesso(user, contexto)
    no_cadastro = _lista_no_cadastro(contexto)
    if no_cadastro:
        recebidos = threema.parse_recipients(",".join(body.recipients))
        atual = await _resalvar_sem_mudanca(session, contexto, recebidos)
        if atual is not None:
            # Nada muda (a lista antiga fica congelada): 200 sem gravar.
            logger.info("informar_config_sem_mudanca_no_cadastro", contexto=contexto)
            return InformarConfigOut(
                contexto=contexto, recipients=atual, destinatarios=await _diretorio(session)
            )
        logger.info("informar_config_recusada_no_cadastro", contexto=contexto)
        raise HTTPException(
            status.HTTP_410_GONE,
            detail={
                "code": "quem_recebe_no_cadastro",
                "message": (
                    "Quem recebe agora é escolhido em Cadastros › Threema "
                    "(só admin). Recarregue a página."
                ),
                "envios": [d.chave for d in no_cadastro],
            },
        )
    _exige_admin_para_gravar(user)
    diretorio = await _diretorio(session)
    validos = {d["id"] for d in diretorio}
    escolhidos = [
        rid
        for rid in threema.parse_recipients(",".join(body.recipients))
        if rid in validos
    ]
    if contexto == _CONTEXTO_ROBO_MARGEM:
        # Mesmo formato que a Ouvidoria grava (resolver_destinatarios).
        robo = await _robo_margem(session)
        robo.threema_recipients = ", ".join(escolhidos)
        await session.commit()
        logger.info("informar_config_salva", contexto=contexto, robo=_ROBO_MARGEM,
                    recipients=escolhidos)
        return InformarConfigOut(
            contexto=contexto, recipients=escolhidos, destinatarios=diretorio
        )
    row = await _config_row(session, contexto)
    if row is None:
        row = ThreemaInformarConfig(contexto=contexto, recipients=",".join(escolhidos))
        session.add(row)
    else:
        row.recipients = ",".join(escolhidos)
    await session.commit()
    logger.info("informar_config_salva", contexto=contexto, recipients=escolhidos)
    return _to_config_out(contexto, row, diretorio)


async def _linhas_logistica(session: AsyncSession) -> list[str]:
    """Os pedidos que o painel Logística está MOSTRANDO agora (mesma regra de
    visibilidade das abas, com o passe-livre de "Problemas")."""
    pend = await _ids_pendentes(session)
    ids = [i for v in pend.values() for i in v]
    if not ids:
        return []
    rows = (
        (await session.execute(select(Logistica).where(Logistica.id.in_(ids))))
        .scalars()
        .all()
    )
    return informar.linhas_logistica(rows)


async def _linhas_logistica_amazon(session: AsyncSession) -> list[str]:
    """Pedidos Amazon de ENVIO PRÓPRIO em trânsito (o que a aba "Envio
    próprio" mostra), data máxima da Amazon mais próxima primeiro."""
    from app.services import logistica_amazon_avisos

    rows = await logistica_amazon_avisos.pedidos_em_transito(session)
    return logistica_amazon_avisos.linhas_informar(rows)


async def _linhas_estoque(session: AsyncSession) -> list[str]:
    """Pedidos com a marca `sem_estoque` que AINDA estão em Aguardando
    Cancelamento no Bling. Rótulo da loja igual ao aviso automático do sweep
    (`plataforma conta Nome da equipe`, M-943); SKUs saem do erro gravado na marca.
    Prévia 185 (M-1079): com o nº da plataforma, "Pedido Shopee 2612162AWPSD54 (oliveira
    Equipe 2)"; sem ele, como antes. A chave segue pelo número de hoje."""
    marcados = (
        await session.execute(
            select(NfFaturamento.pedido_bling, NfFaturamento.erro_faturamento).where(
                NfFaturamento.status_faturamento == "sem_estoque"
            )
        )
    ).all()
    if not marcados:
        return []
    numeros = [m.pedido_bling for m in marcados]
    equipes = await equipes_do_cadastro(session)
    plataformas = await plataformas_do_cadastro(session)
    # {numero: (nº mostrado, rótulo da loja)}
    lojas: dict[str, tuple[str, str]] = {}
    for numero, plataforma, conta, equipe, numeroloja in (
        await session.execute(
            select(
                BlingOrder.numero,
                func.max(func.lower(StoreInfo.platform)),
                func.max(StoreInfo.account_name),
                func.max(StoreInfo.commercial_team),
                func.max(BlingOrder.numeroloja),
            )
            .join(StoreInfo, StoreInfo.bling_store_id == BlingOrder.loja)
            .where(BlingOrder.numero.in_(numeros))
            .where(
                BlingOrder.situacao == str(_SITUACAO_AGUARDANDO_CANCELAMENTO)
            )
            .group_by(BlingOrder.numero)
        )
    ).all():
        if (numeroloja or "").strip():
            lojas[numero] = (
                pedido_rotulo(plataforma, numeroloja, numero, plataformas),
                rotulo_da_loja(None, conta, equipe, equipes),
            )
        else:
            lojas[numero] = (numero, rotulo_da_loja(plataforma, conta, equipe, equipes))
    entries: list[tuple[str, str, str]] = []
    for m in marcados:
        if m.pedido_bling not in lojas:
            continue  # já saiu de Aguardando Cancelamento — não informa
        skus = (m.erro_faturamento or "").partition("saldo negativo:")[2].strip()
        mostrado, loja = lojas[m.pedido_bling]
        entries.append((mostrado, loja, skus))
    return informar.linhas_estoque(entries)


async def _linhas_devolucoes(session: AsyncSession) -> list[str]:
    """Os pedidos que a aba Acompanhamento de Devoluções está MOSTRANDO agora
    (todos em Aguardando Devolução no Bling) — uma linha por PEDIDO com o
    tempo parado e a última localização (a mesma que a aba mostra, incluindo a
    automática vinda da Logística). Import tardio: a query canônica mora em
    routers/devolutions.acompanhamento_rows — buscar lá garante que o
    relatório mostra EXATAMENTE o que a aba mostra."""
    from app.routers.devolutions import SAO_PAULO, acompanhamento_rows

    rows = await acompanhamento_rows(session)
    hoje = datetime.now(SAO_PAULO).date()
    plataformas = await plataformas_do_cadastro(session) if rows else None
    vistos: set[str] = set()
    entries: list[tuple[str, str, int | None, str | None, str | None]] = []
    for r in rows:  # grão de ITEM → dedup por pedido, mantendo a ordem da aba
        pedido = (r.get("pedido_bling") or "").strip()
        if not pedido or pedido in vistos:
            continue
        vistos.add(pedido)
        entrada = r.get("aguardando_devolucao_data")
        # Prévia 185 (M-1079): com o nº da plataforma, "Pedido Shopee 2612162AWPSD54 (oliveira)";
        # sem ele, como antes ("Pedido 314711 (shopee oliveira)"). O dedup segue pelo pedido_bling.
        if (r.get("pedido_marketplace") or "").strip():
            mostrado = pedido_rotulo(
                r.get("plataforma"), r.get("pedido_marketplace"), pedido, plataformas
            )
            loja = (r.get("loja") or "").strip()
        else:
            mostrado = pedido
            loja = " ".join(
                p
                for p in ((r.get("plataforma") or "").strip(), (r.get("loja") or "").strip())
                if p
            )
        # Prazo de resposta da loja (16/09): a mesma coluna da aba, em BRT.
        prazo = r.get("prazo_resposta")
        prazo_txt = None
        if isinstance(prazo, datetime):
            if prazo.tzinfo is None:
                prazo = prazo.replace(tzinfo=UTC)
            prazo_txt = prazo.astimezone(SAO_PAULO).strftime("%d/%m %H:%M")
        entries.append(
            (
                mostrado,
                loja,
                (hoje - entrada).days if entrada else None,
                r.get("localizacao"),
                prazo_txt,
            )
        )
    return informar.linhas_devolucoes(entries)


async def _pedidos_margem(session: AsyncSession) -> list[informar.MargemPedido]:
    """Os pedidos que a aba Pendentes da Margem está MOSTRANDO agora — mesmo
    WHERE da listagem com status=Pendente (routers/margens.py), agregado por
    pedido. O motivo por pedido usa as mesmas palavras do recado do auto-hold
    (`margem_auto_hold._motivo`), com "aguardando saldo da plataforma"
    cobrindo tanto o líquido nulo das não-confiáveis (Magalu etc. pré-settlement
    — Amazon decide pela âncora Bling desde 15/09, ver _MARGEM_OFICIAL_SQL)
    quanto o das confiáveis (ML/Shopee/TikTok). Os números por pedido: pior
    margem entre os itens que dispararam o gatilho (e a mínima exigida deles)
    + soma do lucro real de todos os itens."""
    # Import tardio como em margem_auto_hold: a definição canônica de
    # "Pendente" mora em routers/margens.py — buscar lá garante que o relatório
    # mostra EXATAMENTE o que a aba mostra (se a regra mudar, muda junto).
    from app.routers.margens import (
        _ATTENTION_FRETE_SQL,
        _ATTENTION_MARGEM_SQL,
        _ATTENTION_SALDO_AGUARDANDO_SQL,
        _ATTENTION_SALDO_SQL,
        _LUCRO_OFICIAL_SQL,
        _MARGEM_MINIMA_SQL,
        _MARGEM_OFICIAL_SQL,
        _MOTIVO_SEM_MINIMA_FRASE_SQL,
        _SITUACAO_TRIAGEM_SQL,
        NEEDS_ATTENTION_SQL,
        SITUACAO_REPROVADO,
    )

    sql = f"""
        SELECT v.pedido_bling,
               MAX(COALESCE(v.plataforma_bling, v.plataforma_financeiro))
                                                AS plataforma,
               MAX(v.loja_nome)                 AS conta,
               BOOL_OR({_ATTENTION_MARGEM_SQL}) AS margem_baixa,
               BOOL_OR({_ATTENTION_SALDO_SQL}
                       AND v.marketplace_liquido_base_margem_item IS NOT NULL)
                                                AS saldo_divergente,
               BOOL_OR(({_ATTENTION_SALDO_SQL}
                        AND v.marketplace_liquido_base_margem_item IS NULL)
                       OR {_ATTENTION_SALDO_AGUARDANDO_SQL})
                                                AS saldo_pendente,
               -- ×100: o snapshot guarda margens como FRAÇÃO (0.069 = 6,9%);
               -- a mensagem mostra em % como a aba faz. Margem/lucro
               -- OFICIAIS: real da plataforma; Amazon sem repasse → Bling.
               -- M-506: a dos itens abaixo da mínima; sem nenhum, a dos itens
               -- sem mínima (que podem ter margem vazia) — como o robô.
               COALESCE(MIN({_MARGEM_OFICIAL_SQL})
                            FILTER (WHERE {_ATTENTION_MARGEM_SQL}
                                      AND ({_MARGEM_MINIMA_SQL}) IS NOT NULL),
                        MIN({_MARGEM_OFICIAL_SQL})
                            FILTER (WHERE {_ATTENTION_MARGEM_SQL})) * 100 AS margem,
               -- Mínima (M-497): a maior entre os itens em margem baixa (o
               -- item sem mínima, M-506, não entra: a dele é vazia).
               MAX({_MARGEM_MINIMA_SQL})
                   FILTER (WHERE {_ATTENTION_MARGEM_SQL}) * 100 AS minima,
               -- M-506: as frases dos itens em margem baixa sem mínima.
               array_agg(DISTINCT {_MOTIVO_SEM_MINIMA_FRASE_SQL})
                   FILTER (WHERE {_ATTENTION_MARGEM_SQL}
                             AND {_MOTIVO_SEM_MINIMA_FRASE_SQL} IS NOT NULL)
                                                AS frases_sem_minima,
               SUM({_LUCRO_OFICIAL_SQL})        AS lucro,
               string_agg(DISTINCT NULLIF(btrim(v.produto), ''), '; ')
                                                AS produto
        FROM {SNAPSHOT_TABLE} v
        WHERE v.situacao_nome != 'Cancelado'
          AND (v.situacao IS DISTINCT FROM '{SITUACAO_REPROVADO}'
               OR v.bling_status_margem = 'Pendente')
          AND NOT {_ATTENTION_FRETE_SQL}
          AND {_SITUACAO_TRIAGEM_SQL}
          AND (v.bling_status_margem = 'Pendente'
               OR (v.bling_status_margem IS NULL AND {NEEDS_ATTENTION_SQL}))
        GROUP BY v.pedido_bling
        ORDER BY v.pedido_bling
    """  # noqa: S608 — fragmentos fixos vindos da aba, sem input de usuário
    rows = (await session.execute(text(sql))).mappings().all()
    return [
        informar.MargemPedido(
            pedido=str(r["pedido_bling"]),
            loja=" ".join(
                p
                for p in (
                    (r["plataforma"] or "").strip(),
                    (r["conta"] or "").strip(),
                )
                if p
            ),
            motivo=_motivo_margem(
                bool(r["margem_baixa"]),
                bool(r["saldo_divergente"]),
                bool(r["saldo_pendente"]),
                # M-506 (05/12/2026): item só sem mínima → "item sem margem
                # mínima", não "margem abaixo do mínimo" (como o robô).
                abaixo_da_minima=r["minima"] is not None,
                sem_minima=bool(informar.frases_sem_minima(r["frases_sem_minima"])),
            ),
            margem=None if r["margem"] is None else float(r["margem"]),
            minima=None if r["minima"] is None else float(r["minima"]),
            lucro=None if r["lucro"] is None else float(r["lucro"]),
            produto=r["produto"],
            frases_sem_minima=informar.frases_sem_minima(r["frases_sem_minima"]),
        )
        for r in rows
    ]


_CABECALHOS = {
    "logistica": "DaVinci — Logística: pedidos acompanhados",
    "logistica_amazon": "DaVinci — Amazon Envio próprio: pedidos em trânsito",
    "controle_estoque": (
        "DaVinci — Controle de Estoque: Aguardando Cancelamento por falta de estoque"
    ),
    "margem": "DaVinci — Margem: pendente de análise",
    "devolucoes": "DaVinci — Devoluções: pedidos aguardando devolução",
}
_VAZIO = {
    "logistica": "DaVinci — Logística: nenhum pedido acompanhado no momento.",
    "logistica_amazon": "DaVinci — Amazon Envio próprio: nenhum pedido em trânsito no momento.",
    "controle_estoque": (
        "DaVinci — Controle de Estoque: nenhum pedido em Aguardando Cancelamento"
        " por falta de estoque no momento."
    ),
    "margem": "DaVinci — Margem: nenhum pedido pendente de análise no momento.",
    "devolucoes": "DaVinci — Devoluções: nenhum pedido aguardando devolução no momento.",
}

_LINHAS = {
    "logistica": _linhas_logistica,
    "logistica_amazon": _linhas_logistica_amazon,
    "controle_estoque": _linhas_estoque,
    "devolucoes": _linhas_devolucoes,
}


async def _montar_envio(contexto: str, session: AsyncSession) -> tuple[int, list[str]]:
    """(nº de pedidos, mensagens prontas) do contexto. Margem manda UMA
    mensagem por pedido; os demais juntam as linhas numa lista fatiada."""
    if contexto == "margem":
        pedidos = await _pedidos_margem(session)
        mensagens = informar.mensagens_margem(
            pedidos,
            _CABECALHOS["margem"],
            # Mesmo link do aviso automático: aprovar direto do celular.
            rodape_pedido=lambda p: f"Aprovar pelo celular: {aprovar_link.url_aprovar(p)}",
        )
        return len(pedidos), mensagens
    linhas = await _LINHAS[contexto](session)
    return len(linhas), informar.montar_mensagens(
        f"{_CABECALHOS[contexto]} ({len(linhas)})", linhas
    )


@router.post("/{contexto}/enviar", response_model=InformarEnviarOut)
async def enviar(
    contexto: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_active_user)],
) -> InformarEnviarOut:
    """Monta o relatório do contexto e manda pros destinatários cadastrados
    (envio que já lê o Cadastro: para quem está em Cadastros › Envios
    Threema)."""
    if contexto not in _CONTEXTOS_ENVIO:  # margem_auto: só o robô envia
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail={"code": "contexto_desconhecido"}
        )
    _exige_acesso(user, contexto)
    chave = _CHAVE_ENVIO[contexto]
    if CATALOGO[chave].migrado:
        return await _enviar_pelo_cadastro(contexto, chave, session)
    row = await _config_row(session, contexto)
    recipients = threema.parse_recipients(row.recipients if row else "")
    if not recipients:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "sem_destinatarios"},
        )
    total, mensagens = await _montar_envio(contexto, session)
    mensagens = mensagens or [_VAZIO[contexto]]
    client = threema.ThreemaClient(contexto=contexto)
    sent_ok: set[str] = set()
    failed: set[str] = set()
    try:
        with threema_registro.envio(_CHAVE_ENVIO[contexto]):
            for msg in mensagens:
                result = await client.send_to_all(msg, recipients)
                sent_ok.update(result.get("sent", []))
                failed.update(result.get("failed", []))
    except threema.ThreemaConfigError as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "threema_nao_configurado"},
        ) from exc
    logger.info(
        "informar_enviado",
        contexto=contexto,
        pedidos=total,
        mensagens=len(mensagens),
        sent=sorted(sent_ok - failed),
        failed=sorted(failed),
    )
    return InformarEnviarOut(
        pedidos=total,
        mensagens=len(mensagens),
        sent=sorted(sent_ok - failed),
        failed=sorted(failed),
    )


def _sem_destinatarios(*, antiga: bool = False) -> HTTPException:
    return HTTPException(
        status.HTTP_422_UNPROCESSABLE_ENTITY,
        detail={
            "code": "sem_destinatarios",
            "message": (
                "Ninguém recebe este envio pela configuração antiga (emergência)."
                if antiga
                else "Ninguém recebe este envio: escolha em Cadastros › Threema."
            ),
        },
    )


def _envio_desligado() -> HTTPException:
    return HTTPException(
        status.HTTP_422_UNPROCESSABLE_ENTITY,
        detail={
            "code": "envio_desligado",
            "message": "Este envio está desligado em Cadastros › Threema.",
        },
    )


async def _enviar_pelo_cadastro(
    contexto: str, chave: str, session: AsyncSession
) -> InformarEnviarOut:
    """O "Enviar agora" do envio que já lê o Cadastro (tarefa 16, F2): quem
    recebe vem de Cadastros › Envios Threema, pelo núcleo
    (`threema_envios.enviar`, que põe a marca do registro), com o mesmo
    remetente de antes (o do catálogo = o contexto).

    * Desligado → 422 `envio_desligado` (o `recusa` do catálogo).
    * Ninguém pela configuração antiga (emergência ou sem semente, com a
      linha vazia) → 422 `sem_destinatarios`, sem montar nada, como hoje.
    * Ninguém válido no Cadastro → o núcleo grava o registro `ok=false` e
      acende o sino dos admins; a rota responde 422 `sem_destinatarios`.

    Cada mensagem passa pelo núcleo (o relatório pode ter várias); se a lista
    mudar no meio (desligou, esvaziou), as que faltam não saem e o log diz
    quantas saíram."""
    res = await threema_envios.resolver(chave, session=session)
    if not res.ativo:
        raise _envio_desligado()
    if not res.ids and res.motivo != threema_envios.NINGUEM_VALIDO:
        raise _sem_destinatarios(antiga=True)
    total, mensagens = await _montar_envio(contexto, session)
    mensagens = mensagens or [_VAZIO[contexto]]
    sent_ok: set[str] = set()
    failed: set[str] = set()
    saiu = 0
    try:
        for msg in mensagens:
            r = await threema_envios.enviar(chave, msg, session=session)
            if r["motivo"]:
                if not saiu:
                    raise (
                        _envio_desligado()
                        if r["motivo"] == threema_envios.DESLIGADO
                        else _sem_destinatarios()
                    )
                logger.warning(
                    "informar_envio_interrompido",
                    contexto=contexto,
                    motivo=r["motivo"],
                    saiu=saiu,
                    mensagens=len(mensagens),
                )
                break
            saiu += 1
            sent_ok.update(r["sent"])
            failed.update(r["failed"])
    except threema.ThreemaConfigError as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "threema_nao_configurado"},
        ) from exc
    logger.info(
        "informar_enviado",
        contexto=contexto,
        chave=chave,
        via=res.via,
        pedidos=total,
        mensagens=saiu,
        sent=sorted(sent_ok - failed),
        failed=sorted(failed),
    )
    return InformarEnviarOut(
        pedidos=total,
        mensagens=saiu,
        sent=sorted(sent_ok - failed),
        failed=sorted(failed),
    )
