"""Pedidos 2 › Status do pedido na plataforma, com o envio e a localização (01/12/2026).

Pedido do dono: "na parte que temos em logística, mostrarmos em pedidos também um campo status e,
ao clicar, abre as infos do pedido ali como em logística, bota a localização lá dentro: a ideia é
tirar essas infos de logística e botar dentro do pedido". E, no mesmo dia: "por enquanto deixe
mostrando nas duas". A Logística segue como está; o Pedidos 2 só LÊ o que ela já guarda (a tabela
`logistica`: um caso para praticamente todo pedido não cancelado, 4.148 de 4.686 em 30 dias).

  POST /api/pedidos-venda/logistica   {"numeros": ["311431", …]}   (até 200)
       a coluna Status de uma página da lista → 200 {"pedidos": {numero: {"status",
       "localizacao"}}} só com os números que têm caso. `status` é a mesma chave da coluna
       "Status Plataforma" da Logística (`logistica_rules.assinatura_para`).
       02/12/2026: e `"envios": {numero: {"modo", "nome", "detalhe", "fonte"}}`, a coluna
       "Envio" (pedido do dono: "terá uma nova coluna envio e nela estará se é flex ou se é
       agência ou envio próprio ou correios"). O modo é o que a plataforma disse (o caso da
       Logística: `services/envio_modo`) e, onde ela não diz, a Impressão cadastrada na conta do
       pedido (`fonte` = "cadastro"). Pedido sem um nem outro não entra.
  GET  /api/pedidos-venda/{numero}/logistica
       o painel "Status do pedido" → 200 {"numero", "caso": {…} | null}: o que o Raio-X da
       Logística mostra, montado pelo MESMO código dela (`routers/logistica._to_out`, a regra da
       aba Status, o chamado, o pacote de volta), sem o nome nem o e-mail do comprador.
       M-1035 (17/12/2026): e `"suspensao": {"status", "em", "por", "motivo", "pode"}`, a linha
       Suspensão do grupo Envio do painel "Envio do pedido".
       M-1097 (18/12/2026): e `"chamado_me": {"pode", "motivo"}`, o botão "Abrir chamado no
       Melhor Envio" do painel (só lê o banco).
  POST /api/pedidos-venda/{numero}/suspender-entrega
       M-1035 (17/12/2026, a tela Logística vai sair do menu): o botão "Suspender entrega"
       (Melhor Envio) do painel, com a regra, a permissão (Logística "editar") e a cerca da equipe
       da rota antiga da Logística (que fica) → 200 {"numero", "caso"} relido. Grava e chama
       fora (o Melhor Envio).
  POST /api/pedidos-venda/{numero}/atualizar-status
       M-1095 (18/12/2026, aprovado com as fotos da Logística): o "Atualizar status" do painel
       "Envio do pedido". Consulta AGORA a plataforma do caso (ML, Shopee, TikTok, Amazon ou
       Temu, o `enrich_row` de cada uma, como as rotas atualizar-* da Logística) e espelha a
       situação (`sync_status_bling_row`) → 200 {"numero", "antes", "caso"}: `antes` = o status
       na plataforma de antes da consulta, `caso` = o painel relido. Pedidos inteiro
       (`require_erp_pedidos`) e a cerca da equipe do Suspender entrega (sem caso ou de outra
       equipe = 404); não pede a Logística "editar". Outra plataforma = 422
       plataforma_sem_atualizar; o erro de negócio da plataforma = 422 com o código dele; a
       plataforma fora do ar = 502 logistica_<plataforma>_erro.
  POST /api/pedidos-venda/atualizar-status   {"numeros": ["311431", …]}   (até 200)
       M-1095: o Atualizar da barra com os pedidos da página. A rota acha os casos e aplica a
       mesma cerca; só os casos que passam vão ao serviço novo da fila marketplace
       (worker.pedidos_atualizar_status, services/pedido_atualizar_status), por plataforma. Sem
       caso e de fora saem sem erro; a Temu só é contada. Já rodando (a trava do serviço no
       redis) = 409 ja_atualizando → 200 {"job_id", "pedidos", "por_plataforma", "temu"}
       (`job_id` null quando nenhum pedido passou).
  GET  /api/pedidos-venda/atualizar-status/{job_id}
       M-1095: o andamento do lote → 200 {"status", "resumo"} (resumo: "conferidos", "mudaram",
       "falharam", "temu"), só para o serviço novo; outro job = {"status": "not_found"}.
  GET  /api/pedidos-venda/{numero}/chamado-melhor-envio
  GET  /api/pedidos-venda/{numero}/chamado-melhor-envio/consulta?tipo=
  POST /api/pedidos-venda/{numero}/chamado-melhor-envio   (multipart: tipo, descricao,
       recebedor, files)
       M-1097 (18/12/2026, a tela Logística vai sair do menu): a janela "Abrir chamado no Melhor
       Envio" do painel, pelo número do pedido, com a regra de
       `services/chamados_melhor_envio_abrir` (a mesma das rotas antigas da Logística, que ficam).
       Os dois GETs leem o Melhor Envio (o envio e os motivos; a consulta do motivo); o POST abre
       o atendimento lá de verdade e cria o chamado da aba Chamados → 200 {"numero", "chamado",
       "caso"} relido. Porta: o Pedidos inteiro, a Logística "editar" e a cerca da equipe.

  GET  /api/pedidos-venda/logistica/urgentes
       o filtro "Logística" da barra, ao lado de Situação (pedido do dono, 01/12/2026: "tem
       alguns que estão em problemas e tem que ter algo pra filtrar eles, por serem urgentes")
       → 200 {"grupos": [{
       "chave", "nome", "dica", "grave", "pedidos", "numeros"}], "lido_em"}. Os mesmos critérios
       dos cartões e do "Onde agir hoje" da Logística (`web/pages/logistica.vue`, `noCartao` e
       `escondido`), com as funções dela (`logistica_match`), para todas as plataformas juntas:
         problemas_sem_chamado  situação "Problemas" e nenhum chamado aberto (ninguém olhando)
         problemas              todos na situação "Problemas"
         sem_regra              combinação de status sem regra na aba Status (decidir lá)
         divergencia            a plataforma e o rastreio dizem coisas diferentes
         correios_parado        Correios sem movimento há mais de 3 dias, sem entrega
         monitorar              a regra da aba Status pede acompanhar
       Divergência e Correios parados deixam de fora o que a Logística esconde em "A acompanhar"
       (chegou ao fim da cadeia e ninguém pediu para monitorar). `numeros` = o número do pedido
       no sistema (ou o da plataforma, quando o caso não tem o do sistema): a tela os manda à
       lista do ERP (`numeros`). `pedidos` conta pedidos da plataforma, não linhas. A conta passa
       por todos os casos, então fica guardada por URGENTES_TTL segundos em cada processo.
       02/12/2026: e `"flex": {"pedidos", "numeros"}`, os pedidos que saem pelo Flex (os mesmos
       da lista "Pedidos Flex": casos com `envio_flex`), para o filtro "Envio › Flex" da barra.
       Só para quem vê o Flex (`flex_config.pode_ver`).
       15/12/2026 (M-910): com `?status=1`, também `"status": {texto: [números do sistema]}`, o
       texto da coluna Status na plataforma de TODOS os casos, para o Filtrar dela: um texto por
       pedido, o do caso mais novo, como a célula. Fica de fora o caso sem o número do sistema e
       o sem status na plataforma (a célula mostra o da conta). Sem o pedido, ou para quem tem a
       coluna fechada, a resposta é a de antes.

10/12/2026: o POST /logistica (as colunas Status na plataforma e Envio) abre também para o pessoal
do estoque na tela Pedidos (Pedidos de consulta + Controle de Estoque "ver"), só com os números da
cerca da pessoa (services/pedidos_consulta.numeros_na_cerca); os outros saem da resposta como pedido
sem caso. O painel segue só para o Pedidos inteiro.
14/12/2026: e para quem consulta os pedidos com a linha "Pedidos — Envios Melhor Envio" dos grupos,
só com os `envios`: a etiqueta do envio próprio se faz no painel que abre na coluna Envio.
17/12/2026 (Eduardo: "isso tem que se basear na configuração de grupo / porque eu marquei todos e
mesmo assim nao apareceu", "se marcar que e para ver e para ver", "não pode ter uma trava"): a trava
de 10/12 e 14/12 saiu. O POST /logistica é de todo mundo que lê os pedidos
(`deps.erp.require_pedidos_ler`) e cada coluna (Status na plataforma, Localização e Envio) vai só
aberta no grupo da pessoa (`pedidos_consulta.coluna_aberta`), sempre na cerca dela. E quem só
consulta ganha nos urgentes o filtro "Envio" da barra (`_para_a_consulta`) e, na rota da lista
dela, o Filtrar do Status na plataforma (services/pedidos_consulta.lista, com os casos daqui:
`urgentes_guardados`).
Quem pode: quem vê o Pedidos 2 (`deps.erp.require_erp_pedidos`). SÓ LEITURA, SÓ BANCO: nenhuma
chamada de fora, menos o Suspender entrega da M-1035, o Atualizar status da M-1095 (18/12/2026:
por pedido e em lote, as consultas às plataformas e a leitura da situação, que gravam aqui o que
a Logística grava) e as três rotas do chamado no Melhor Envio da M-1097 (os dois GETs só leem lá,
o POST abre o atendimento). Atualizar localização, editar o caso e as ações da regra continuam na
Logística; o lote não roda as ações da aba Status (o robô dela segue fazendo isso a cada 5 min).
O número é o do pedido no sistema (`bling_orders.numero`, só dígitos).
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any
from uuid import UUID
from zoneinfo import ZoneInfo

import structlog
from arq.jobs import Job, JobStatus
from fastapi import APIRouter, Depends, File, Form, HTTPException, Path, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_permission
from app.deps.erp import (
    require_erp_pedidos,
    require_pedidos_ler,
)
from app.deps.team_scope import resolve_team_scope
from app.models import (
    BlingOrder,
    Logistica,
    LogisticaStatus,
    NfImpressao,
    StoreInfo,
    User,
    UserRole,
)
from app.routers import logistica as tela
from app.schemas.logistica import LogisticaOut
from app.services import (
    acesso_colunas,
    chamados_melhor_envio_abrir,
    envio_modo,
    erp_acesso,
    flex_config,
    logistica_bling,
    logistica_match,
    logistica_robo,
    logistica_rules,
    logistica_suspensao_me,
    pedido_atualizar_status,
    pedidos_consulta,
)
from app.services.quem_fez import nome_do_usuario
from app.worker_pool import ARQ_MARKETPLACE_QUEUE, get_arq_marketplace_pool

logger = structlog.get_logger()
router = APIRouter(prefix="/api/pedidos-venda", tags=["pedidos"])

Sessao = Annotated[AsyncSession, Depends(get_session)]
Quem = Annotated[User, Depends(require_erp_pedidos)]
QuemLe = Annotated[User, Depends(require_pedidos_ler)]
Numero = Annotated[str, Path(pattern=r"^[0-9]{1,20}$")]
MAX_NUMEROS = 200
_NUMERO = re.compile(r"[0-9]{1,20}")
# M-835: o nº do pedido no marketplace (ML 2000015873341921, Shopee 2612041TSXF7J8, Amazon
# 702-9728815-7495414).
_MARKETPLACE = re.compile(r"[0-9A-Za-z][0-9A-Za-z._-]{0,59}")
_BRT = ZoneInfo("America/Sao_Paulo")
# Campo extra do Mercado Livre que a Logística mostra com outro nome (a tela dela faz o mesmo).
_ROTULOS = {"return_destino": "Destino da devolução"}
_VALORES = {"return_destino": {"seller_address": "endereço da conta", "warehouse": "galpão do ML"}}


# Os grupos do filtro "Logística", na ordem em que a tela os mostra (o mais grave primeiro).
CORREIOS_PARADO_DIAS = 3  # o LEITURA_VELHA_DIAS da tela da Logística
GRUPOS = (
    (
        "problemas_sem_chamado",
        "Problemas sem chamado",
        'Situação "Problemas" e nenhum chamado aberto: ninguém está olhando.',
        True,
    ),
    ("problemas", "Problemas", 'Todos os pedidos na situação "Problemas".', False),
    (
        "sem_regra",
        "Sem regra",
        "Combinação de status que nenhuma regra da aba Status da Logística cobre: decidir lá.",
        False,
    ),
    ("divergencia", "Divergência", "A plataforma e o rastreio dizem coisas diferentes.", False),
    (
        "correios_parado",
        "Correios parados",
        f"Sem movimento nos Correios há mais de {CORREIOS_PARADO_DIAS} dias e ainda sem entrega.",
        False,
    ),
    ("monitorar", "Monitorar", "A regra da aba Status da Logística pede acompanhar.", False),
)
URGENTES_TTL = 60.0
_urgentes: dict[str, Any] = {"em": 0.0, "dados": None}
_urgentes_trava = asyncio.Lock()
# Só as colunas que as regras e os grupos olham: são todos os casos, sem montar cada linha.
_COLUNAS = (
    Logistica.pedido_bling,
    Logistica.pedido_marketplace,
    Logistica.plataforma,
    Logistica.envio_flex,
    Logistica.envio_tipo,
    Logistica.amazon_canal,
    Logistica.servico_envio,
    Logistica.localizacao,
    Logistica.localizacao_tracken,
    Logistica.localizacao_at,
    Logistica.meli_status,
    Logistica.status_bling,
    Logistica.chamado,
    Logistica.threema_enviado_at,
    Logistica.mensagem_bling_regra_id,
    Logistica.divergencia,
    Logistica.rastreio,
    Logistica.entregue_em,
    Logistica.created_at,
)


class StatusIn(BaseModel):
    numeros: list[str] = Field(..., max_length=MAX_NUMEROS)


def _hora(valor: datetime | str | None) -> str | None:
    """dd/mm/aaaa HH:MM de Brasília, ou None."""
    if not valor:
        return None
    if isinstance(valor, str):
        try:
            valor = datetime.fromisoformat(valor.replace("Z", "+00:00"))
        except ValueError:
            return None
    if valor.tzinfo is None:
        valor = valor.replace(tzinfo=ZoneInfo("UTC"))
    return valor.astimezone(_BRT).strftime("%d/%m/%Y %H:%M")


def _dia(valor: date | None) -> str | None:
    return valor.strftime("%d/%m/%Y") if valor else None


def eh_correios(rastreio: str | None) -> bool:
    """O mesmo teste da tela da Logística: código que termina em BR."""
    r = (rastreio or "").strip().upper()
    return len(r) >= 4 and r.endswith("BR")


def status_linhas(out: LogisticaOut) -> list[dict[str, Any]]:
    """O status aberto campo a campo, do mais antigo para o mais novo (sem data vai para o fim),
    como no Raio-X. `aprox` = a plataforma não informa a hora exata daquele campo."""
    linhas = sorted(
        enumerate(out.status_detalhe), key=lambda p: (p[1].em is None, p[1].em or "", p[0])
    )
    return [
        {
            "quando": _hora(linha.em),
            "aprox": bool(linha.em and linha.fonte and linha.fonte != "plataforma"),
            "rotulo": _ROTULOS.get(linha.campo, linha.rotulo),
            "valor": _VALORES.get(linha.campo, {}).get(linha.valor, linha.valor),
        }
        for _, linha in linhas
    ]


def _suspensao_detalhe(detalhe: str | None) -> dict[str, Any]:
    """O JSON que o Melhor Envio (ou o robô) deixou em `suspensao_detalhe`; texto solto vira o
    motivo."""
    if not detalhe:
        return {}
    try:
        d = json.loads(detalhe)
    except ValueError:
        return {"reason": detalhe}
    return d if isinstance(d, dict) else {"reason": detalhe}


def suspensao_out(out: LogisticaOut, *, pode: bool = False) -> dict[str, Any]:
    """M-1035 (17/12/2026): a linha Suspensão do grupo Envio, com o botão "Suspender entrega"
    (Melhor Envio). `pode` = `logistica_robo.pode_suspender` deixa e quem lê tem a Logística
    "editar". `motivo` só quando falhou (a mensagem do Melhor Envio ou do robô)."""
    d = _suspensao_detalhe(out.suspensao_detalhe)
    status = out.suspensao_status or None
    motivo = None
    if status == logistica_robo.STATUS_FALHOU:
        # Como a Logística mostrava (resumoDetalheRobo): sem "reason" nem "detail", o texto gravado.
        bruto = d.get("reason") or d.get("detail") or out.suspensao_detalhe or ""
        motivo = str(bruto).strip()[:300] or None
    por = d.get("por")
    return {
        "status": status,
        "em": _hora(out.suspensao_em),
        "por": str(por).strip() or None if por else None,
        "motivo": motivo,
        "pode": bool(pode),
    }


def chamado_me_out(
    chamado: dict[str, Any] | None, problema: str | None, *, edita: bool
) -> dict[str, Any]:
    """M-1097 (18/12/2026): o botão "Abrir chamado no Melhor Envio" do painel "Envio do pedido".
    `pode` = a linha serve ao Melhor Envio (`chamados_melhor_envio_abrir.problema_da_linha` é
    None: Amazon Envio próprio com o rastreio dos Correios), o pedido não tem chamado nenhum (de
    qualquer origem, nem só o protocolo: o bloco "chamado", como a coluna Chamado da Logística) e
    quem lê tem a Logística "editar". `motivo` = a frase do `problema_da_linha` quando ela barra e
    não há chamado; senão None. Só lê o banco: o Melhor Envio só é chamado quando a janela abre."""
    sem_chamado = chamado is None
    return {
        "pode": bool(problema is None and sem_chamado and edita),
        "motivo": problema if problema and sem_chamado else None,
    }


def caso_out(
    out: LogisticaOut,
    *,
    pode_suspender: bool = False,
    problema_me: str | None = None,
    edita_me: bool = False,
) -> dict[str, Any]:
    """O que o painel mostra. Nada do comprador (nome, e-mail, mensagens) sai daqui.
    M-1097: `problema_me` e `edita_me` dão o bloco "chamado_me" (`chamado_me_out`)."""
    aba = out.chamado_aba
    protocolo = (out.chamado or "").strip() or ((aba.chamado or "").strip() if aba else "")
    chamado = (
        {
            "protocolo": protocolo or None,
            "resolvido": bool(aba.resolvido) if aba else None,
            "origem": aba.origem if aba else None,
        }
        if protocolo or aba
        else None
    )
    volta = None
    if out.volta_rastreio or out.volta_localizacao:
        volta = {
            "rastreio": out.volta_rastreio,
            "localizacao": out.volta_localizacao,
            "em": _hora(out.volta_localizacao_em),
            "grave": bool(out.volta_grave),
        }
    return {
        "plataforma": out.plataforma,
        "conta": out.conta,
        "status": out.status_plataforma,
        "status_linhas": status_linhas(out),
        "status_lido_em": _hora(out.status_lido_em),
        "rastreio": (out.rastreio or "").strip() or None,
        "localizacao": (out.localizacao or "").strip() or None,
        # Só quando a localização veio dos Correios: sem isto ela é o que a plataforma diz.
        "correios": eh_correios(out.rastreio),
        "localizacao_em": _hora(out.localizacao_at),
        "rastreio_lido_em": _hora(out.rastreio_lido_em or out.localizacao_at),
        "servico_envio": out.servico_envio,
        "postagem": _dia(out.postagem_data),
        "previsao_transportadora": _dia(out.previsao_correios),
        "entregar_ate": _dia(out.prazo_entrega_amazon),
        "entregue_em": _hora(out.entregue_em),
        "problema": (out.problema_correios or "").strip() or None,
        "volta": volta,
        "situacao": out.status_bling,
        "divergencia": out.divergencia,
        "regra": {
            "casou": bool(out.acao_match),
            "resumo": list(out.acao_resumo),
            "monitorar": bool(out.acao_monitorar),
            # Fim da cadeia de status (nada a fazer): sem regra casada, não é "combinação nova".
            "resolvido": bool(out.acao_resolvido),
        },
        "chamado": chamado,
        "suspensao": suspensao_out(out, pode=pode_suspender),
        "chamado_me": chamado_me_out(chamado, problema_me, edita=edita_me),
    }


async def _casos(session: AsyncSession, numeros: list[str]) -> dict[str, Logistica]:
    """O caso de cada pedido (o mais novo, se houver mais de um)."""
    if not numeros:
        return {}
    linhas = (
        (
            await session.execute(
                select(Logistica)
                .where(Logistica.pedido_bling.in_(numeros))
                .order_by(Logistica.created_at)
            )
        )
        .scalars()
        .all()
    )
    return {(c.pedido_bling or "").strip(): c for c in linhas}


def esquecer_urgentes() -> None:
    """Joga fora a conta guardada (os testes, e quem precisar reler já)."""
    _urgentes.update(em=0.0, dados=None)


def _fuso(valor: datetime) -> datetime:
    return valor if valor.tzinfo else valor.replace(tzinfo=UTC)


def marcas(c: Any, candidatas: list[LogisticaStatus]) -> tuple[bool, bool, bool]:
    """(casou, monitorar, resolvido) de um caso, como `routers/logistica._to_out` calcula
    `acao_match`, `acao_monitorar` e `acao_resolvido`."""
    casou = logistica_match.regra_ativa(candidatas, c.status_bling) is not None
    monitorar = logistica_match.deve_monitorar(candidatas, c.status_bling)
    resolvido = logistica_match.estado_resolvido(
        candidatas,
        c.status_bling,
        threema_enviado=c.threema_enviado_at is not None,
        chamado_aberto=bool((c.chamado or "").strip()),
        mensagem_bling_regra_id=c.mensagem_bling_regra_id,
    ) and not logistica_match.devolucao_travada(
        candidatas,
        plataforma=c.plataforma,
        meli_status=c.meli_status or {},
        status_bling=c.status_bling,
    )
    return casou, monitorar, resolvido


async def _urgentes_agora(session: AsyncSession) -> dict[str, Any]:
    # Do mais antigo para o mais novo: o status do pedido é o do último caso dele, como `_casos`.
    linhas = (await session.execute(select(*_COLUNAS).order_by(Logistica.created_at))).all()
    regras = list((await session.execute(select(LogisticaStatus))).scalars().all())
    # As regras por chave de status: cada caso só olha as da sua (o resultado é o mesmo de
    # passar todas a `find_matching_rules`, que descarta as de outra chave).
    por_chave: dict[str, list[LogisticaStatus]] = {}
    for regra in regras:
        chave = (regra.status_plataforma or "").strip().lower()
        por_chave.setdefault(chave, []).append(regra)
    problemas = [c for c in linhas if (c.status_bling or "").strip().lower() == "problemas"]
    abas = await tela._chamados_aba_map(
        session, {(c.pedido_bling or "").strip() for c in problemas} - {""}
    )
    limite = datetime.now(UTC) - timedelta(days=CORREIOS_PARADO_DIAS)
    grupos: dict[str, dict[str, set[str]]] = {
        chave: {"numeros": set(), "pedidos": set()} for chave, *_ in GRUPOS
    }
    flex: dict[str, set[str]] = {"numeros": set(), "pedidos": set()}
    # O filtro "Envio": os números de cada modo que a plataforma disse, menos a Agência (o resto).
    por_modo: dict[str, set[str]] = {}
    # O texto da coluna Status na plataforma de cada pedido do sistema ("" = o caso não diz).
    status_do_pedido: dict[str, str] = {}
    # 17/12/2026 (revisão): os números que entram pelo da plataforma (o caso sem o do sistema).
    # Só o servidor os usa (pedidos_consulta.numeros_na_lista: quem consulta os recebe pelos
    # pedidos do espelho na cerca dela); não saem na resposta.
    do_sistema_vistos: set[str] = set()
    so_plataforma: set[str] = set()

    def entra(chave: str, c: Any, numero: str) -> None:
        grupos[chave]["numeros"].add(numero)
        grupos[chave]["pedidos"].add((c.pedido_marketplace or "").strip() or numero)

    for c in linhas:
        numero = (c.pedido_bling or "").strip() or (c.pedido_marketplace or "").strip()
        if not numero:
            continue
        if (c.pedido_bling or "").strip():
            do_sistema_vistos.add(numero)
        else:
            so_plataforma.add(numero)
        if c.envio_flex is True:
            flex["numeros"].add(numero)
            flex["pedidos"].add((c.pedido_marketplace or "").strip() or numero)
        modo, _detalhe = envio_modo.modo_da_plataforma(
            c.plataforma,
            envio_tipo=c.envio_tipo,
            envio_flex=c.envio_flex,
            amazon_canal=c.amazon_canal,
            meli_status=c.meli_status,
            servico_envio=c.servico_envio,
        )
        if modo and modo != envio_modo.AGENCIA:
            por_modo.setdefault(modo, set()).add(numero)
        assinatura = logistica_rules.assinatura_para(c.plataforma, c.meli_status or {})
        if _NUMERO.fullmatch(do_sistema := (c.pedido_bling or "").strip()):
            status_do_pedido[do_sistema] = assinatura
        candidatas = logistica_match.find_matching_rules(
            por_chave.get(assinatura.strip().lower(), []),
            assinatura=assinatura,
            plataforma=logistica_match.plataforma_regra_da_linha(c),
            localizacao=logistica_match.localizacao_da_linha(c),
        )
        casou, monitorar, resolvido = marcas(c, candidatas)
        em_problemas = (c.status_bling or "").strip().lower() == "problemas"
        sem_chamado = False
        if em_problemas:
            aba = abas.get((c.pedido_bling or "").strip())
            aberto = (not aba.resolvido) if aba else bool((c.chamado or "").strip())
            sem_chamado = not aberto
            entra("problemas", c, numero)
            if sem_chamado:
                entra("problemas_sem_chamado", c, numero)
        if assinatura.strip() and not casou and not resolvido:
            entra("sem_regra", c, numero)
        if monitorar:
            entra("monitorar", c, numero)
        # O que a Logística esconde em "A acompanhar": chegou ao fim e ninguém pediu monitorar.
        if resolvido and not monitorar and not sem_chamado:
            continue
        if (c.divergencia or "").strip():
            entra("divergencia", c, numero)
        if (
            eh_correios(c.rastreio)
            and c.entregue_em is None
            and c.localizacao_at is not None
            and _fuso(c.localizacao_at) < limite
        ):
            entra("correios_parado", c, numero)
    por_status: dict[str, list[str]] = {}
    for numero in sorted(status_do_pedido):
        if (texto := status_do_pedido[numero]).strip():
            por_status.setdefault(texto, []).append(numero)
    return {
        "grupos": [
            {
                "chave": chave,
                "nome": nome,
                "dica": dica,
                "grave": grave,
                "pedidos": len(grupos[chave]["pedidos"]),
                "numeros": sorted(grupos[chave]["numeros"]),
            }
            for chave, nome, dica, grave in GRUPOS
        ],
        "flex": {"pedidos": len(flex["pedidos"]), "numeros": sorted(flex["numeros"])},
        "envio_modos": {modo: sorted(numeros) for modo, numeros in por_modo.items()},
        "status": por_status,
        "so_marketplace": sorted(so_plataforma - do_sistema_vistos),
        "lido_em": datetime.now(UTC).replace(microsecond=0).isoformat(),
    }


def _para(user: User, dados: dict[str, Any], *, com_status: bool = False) -> dict[str, Any]:
    """A conta guardada serve a todos; os pedidos Flex só vão a quem vê o Flex. `envio` são as
    opções do filtro "Envio" para esta pessoa (`envio_modo.filtro_out`); `flex` fica para a tela
    de antes, que só conhecia essa opção. `status` (M-910) só vai com o pedido (a tela lê isto a
    cada minuto e ele leva todos os casos) e nunca a quem tem a coluna fechada."""
    ver_flex = flex_config.pode_ver(user)
    saida = {
        k: v
        for k, v in dados.items()
        if k not in ("flex", "envio_modos", "status", "so_marketplace")
    }
    if com_status and "status" not in acesso_colunas.ocultas(user, "pedidos"):
        saida["status"] = dados["status"]
    saida["envio"] = envio_modo.filtro_out(dados.get("envio_modos") or {}, ver_flex=ver_flex)
    if ver_flex:
        saida["flex"] = dados["flex"]
    return saida


async def _para_a_consulta(
    session: AsyncSession, user: User, dados: dict[str, Any]
) -> dict[str, Any]:
    """16/12/2026 (Eduardo: o Monitorar também nos grupos): quem só consulta (o Pedidos dos
    grupos) recebe os grupos do Monitorar, cada um só com os pedidos da cerca dela e a conta
    refeita por eles. Coluna Monitorar fechada pelo grupo: nenhum grupo.

    17/12/2026 (Eduardo: "se marcar que e para ver e para ver", "não pode ter uma trava"): e o
    filtro "Envio" da barra (`envio`, o formato do administrador: `envio_modo.filtro_out`), com a
    coluna Envio aberta no grupo dela; sem ela, a chave não vem. Os números de cada modo também só
    da cerca. O Flex só para quem vê o Flex (`flex_config.pode_ver`); para quem não vê, os números
    dele nem vão em `fora` (diriam quais pedidos dela são Flex, o que a célula não mostra:
    `_envios`): para ela o pedido Flex fica na Agência, o resto. Monitorar e Envio passam por UMA
    leitura da cerca, com as situações da pessoa (`pedidos_consulta.numeros_na_lista`: o armazém
    não recebe o número de um pedido Cancelado ou Entregue que a lista dele nunca mostra). O
    Status e o `flex` não vão: o Status de quem consulta é posto no servidor
    (services/pedidos_consulta.lista). 17/12/2026 (revisão): o caso só com o nº da plataforma
    entra pelos pedidos dele (o espelho) na cerca dela; a cerca é lida na HORA, a cada leitura
    (a conta guardada pode estar até um minuto atrás; a cerca, não), e a situação do armazém é a da
    lista dele, no ERP (`numeros_da_lista_do_erp`: o ERP fora do ar dá 503, nunca os números sem
    a cerca)."""
    abertos: list[dict[str, Any]] = []
    if pedidos_consulta.coluna_aberta(user, "logistica"):
        # 16/12/2026: as opções do Filtrar do Monitorar que o grupo desliga não vêm (nem na célula).
        fora = acesso_colunas.opcoes_fechadas(user, "pedidos", "logistica")
        abertos = [g for g in dados["grupos"] if g["chave"] not in fora]
    ver_flex = flex_config.pode_ver(user)
    modos: dict[str, list[str]] | None = None
    if pedidos_consulta.coluna_aberta(user, "envio"):
        modos = {
            modo: numeros
            for modo, numeros in (dados.get("envio_modos") or {}).items()
            if ver_flex or modo != envio_modo.FLEX
        }
    todos = {n for g in abertos for n in g["numeros"]}
    todos |= {n for numeros in (modos or {}).values() for n in numeros}
    # 17/12/2026 (revisão): a cerca lida na hora, o armazém só com os pedidos que a lista dele
    # mostra (as situações pelo espelho do ERP), e o caso só com o nº da plataforma pelos pedidos
    # dele na cerca (pedidos_consulta.numeros_na_lista).
    dentro = (
        await pedidos_consulta.numeros_na_lista(session, user, dados, todos) if todos else set()
    )
    grupos = []
    for g in abertos:
        numeros = [n for n in g["numeros"] if n in dentro]
        grupos.append({**g, "numeros": numeros, "pedidos": len(numeros)})
    saida: dict[str, Any] = {"grupos": grupos, "lido_em": dados.get("lido_em")}
    if modos is not None:
        saida["envio"] = envio_modo.filtro_out(
            {modo: [n for n in numeros if n in dentro] for modo, numeros in modos.items()},
            ver_flex=ver_flex,
        )
    return saida


async def urgentes_guardados(session: AsyncSession) -> dict[str, Any]:
    """A conta de todos os casos (`_urgentes_agora`), guardada por URGENTES_TTL segundos neste
    processo. 17/12/2026: também a rota da lista de quem consulta lê daqui o `status` (o Filtrar
    do Status na plataforma: services/pedidos_consulta.lista); os casos não saem do servidor."""
    if _urgentes["dados"] is None or time.monotonic() - _urgentes["em"] >= URGENTES_TTL:
        async with _urgentes_trava:
            if _urgentes["dados"] is None or time.monotonic() - _urgentes["em"] >= URGENTES_TTL:
                _urgentes.update(dados=await _urgentes_agora(session), em=time.monotonic())
    return _urgentes["dados"]


@router.get("/logistica/urgentes")
async def urgentes(
    session: Sessao, user: QuemLe, com_status: Annotated[bool, Query(alias="status")] = False
) -> dict[str, Any]:
    dados = await urgentes_guardados(session)
    # 16/12/2026: antes só o Pedidos inteiro (`require_erp_pedidos`) lia esta rota.
    if not erp_acesso.liberado(user):
        try:
            return await _para_a_consulta(session, user, dados)
        except (pedidos_consulta.ErpForaError, pedidos_consulta.FiltroInvalidoError):
            # 17/12/2026 (revisão): o armazém lê a cerca da lista no ERP; sem ela, nada (a tela diz
            # que não deu para ler, como a lista), nunca os números sem a cerca.
            raise HTTPException(
                503,
                detail={"code": "pedidos_indisponiveis", "message": pedidos_consulta.ERP_FORA},
            ) from None
    return _para(user, dados, com_status=com_status)


async def _envios(
    session: AsyncSession, numeros: list[str], casos: dict[str, Logistica], *, ver_flex: bool
) -> dict[str, dict[str, Any]]:
    """O modo de envio de cada pedido: o que a plataforma disse (o caso da Logística) e, sem
    isso, a Impressão cadastrada na conta do pedido. Quem não vê o Flex não recebe "Flex"."""
    out: dict[str, dict[str, Any]] = {}
    for numero, c in casos.items():
        modo, detalhe = envio_modo.modo_da_plataforma(
            c.plataforma,
            envio_tipo=c.envio_tipo,
            envio_flex=c.envio_flex,
            amazon_canal=c.amazon_canal,
            meli_status=c.meli_status,
            servico_envio=c.servico_envio,
        )
        if modo and (ver_flex or modo != envio_modo.FLEX):
            out[numero] = envio_modo.envio_out(modo, detalhe, envio_modo.FONTE_PLATAFORMA)
    faltam = [n for n in numeros if n not in out]
    if faltam:
        linhas = (
            await session.execute(
                select(BlingOrder.numero, NfImpressao.tipo)
                .join(StoreInfo, StoreInfo.bling_store_id == BlingOrder.loja)
                .join(NfImpressao, NfImpressao.id == StoreInfo.nf_impressao_id)
                .where(BlingOrder.numero.in_(faltam))
                # A conta arquivada primeiro: a ativa, lida depois, é a que fica.
                .order_by(StoreInfo.archived_at.is_(None))
            )
        ).all()
        for numero, tipo in linhas:
            modo = envio_modo.modo_do_cadastro(tipo)
            if modo:
                out[str(numero).strip()] = envio_modo.envio_out(
                    modo, None, envio_modo.FONTE_CADASTRO
                )
    return out


@router.post("/logistica")
async def status_dos_pedidos(body: StatusIn, session: Sessao, user: QuemLe) -> dict[str, Any]:
    numeros = sorted({n.strip() for n in body.numeros if _NUMERO.fullmatch(n.strip())})
    # 17/12/2026: só lê (Status, Localização e Envio da lista): quem faz a devolução pelos grupos,
    # com a tag só no envio. A etiqueta do envio próprio (o painel do Melhor Envio) segue com a tag.
    numeros = await pedidos_consulta.numeros_na_cerca(
        session, user, numeros, sem_tag_de_quem_devolve=True
    )
    # 10/12/2026 (revisão): a coluna que a trava do estoque ou o grupo fecha não sai do servidor.
    # 17/12/2026 (Eduardo: "se marcar que e para ver e para ver", "não pode ter uma trava"): só o
    # grupo decide (`pedidos_consulta.coluna_aberta`, a mesma régua dos filtros). Saiu a trava de
    # 14/12 e 16/12 que fechava o Status e a Localização de quem não tinha o Controle de Estoque.
    fechadas = {
        c for c in ("status", "localizacao", "envio") if not pedidos_consulta.coluna_aberta(user, c)
    }
    casos = await _casos(session, numeros)

    def _do_pedido(c: Logistica) -> dict[str, Any]:
        # 16/12/2026: Status e Localização são colunas separadas nos grupos: cada uma só vai aberta.
        saida: dict[str, Any] = {}
        if "status" not in fechadas:
            saida["status"] = logistica_rules.assinatura_para(c.plataforma, c.meli_status or {})
        if "localizacao" not in fechadas:
            saida["localizacao"] = (c.localizacao or "").strip() or None
        return saida

    return {
        "envios": {}
        if "envio" in fechadas
        else await _envios(session, numeros, casos, ver_flex=flex_config.pode_ver(user)),
        "pedidos": {}
        if {"status", "localizacao"} <= fechadas
        else {numero: _do_pedido(c) for numero, c in casos.items()},
    }


class ChamadoParIn(BaseModel):
    # O do sistema (bling_orders.numero). M-835 (13/12/2026): pode vir vazio — o pedido só com o
    # nº do marketplace (o chamado da devolução por peça é pelo nº do marketplace).
    numero: str | None = Field(default=None, max_length=20)
    marketplace: str | None = Field(default=None, max_length=60)


class ChamadosIn(BaseModel):
    pedidos: list[ChamadoParIn] = Field(..., max_length=MAX_NUMEROS)


@router.post("/chamados")
async def chamados_dos_pedidos(body: ChamadosIn, session: Sessao, user: QuemLe) -> dict[str, Any]:
    """10/12/2026: a coluna Chamado da tela Pedidos para o pessoal do estoque (que não tem a
    permissão dos Chamados): o mesmo resultado de POST /api/chamados/por-pedidos (aberto vence, com
    a cerca da equipe de lá), só para os pedidos da página que estão na cerca da pessoa, pelo número
    do sistema e pelo da plataforma. O da plataforma vem do espelho do pedido (`numeroloja`), nunca
    do corpo: um número de fora da cerca não entra por ali.

    17/12/2026 (Eduardo: "isso tem que se basear na configuração de grupo", "se marcar que e para
    ver e para ver", "não pode ter uma trava"): para todo mundo que lê os pedidos
    (`require_pedidos_ler`), não mais só para quem tem o Controle de Estoque "ver" (a decisão de
    10/12, "só o pessoal do estoque", saiu): quem decide é a caixinha Chamado do grupo (`ocultas`,
    abaixo)."""
    from app.routers.chamados import ChamadosPorPedidosIn, chamados_por_pedidos

    if "chamado" in acesso_colunas.ocultas(user, "pedidos"):
        # A trava do estoque fecha o Chamado (o Eduardo: não é usado); o grupo também pode fechar.
        return {"pedidos": {}}
    pedidos = sorted({n for p in body.pedidos if _NUMERO.fullmatch(n := (p.numero or "").strip())})
    so_marketplace = sorted(
        {
            m
            for p in body.pedidos
            if not (p.numero or "").strip()
            and _MARKETPLACE.fullmatch(m := (p.marketplace or "").strip())
        }
    )
    # 17/12/2026: só lê (a coluna Chamado): quem faz a devolução pelos grupos, com a tag só no
    # envio, como os só com o nº da plataforma (`_marketplaces_na_cerca`).
    dentro = (
        await pedidos_consulta.numeros_na_cerca(
            session, user, pedidos, sem_tag_de_quem_devolve=True
        )
        if pedidos
        else []
    )
    aceitos, do_sistema, livre = await _marketplaces_na_cerca(session, user, so_marketplace)
    if not dentro and not aceitos:
        return {"pedidos": {}}
    lojas = await session.execute(
        select(BlingOrder.numero, BlingOrder.numeroloja).where(BlingOrder.numero.in_(dentro))
    )
    numeros = sorted({*dentro, *((loja or "").strip() for _, loja in lojas), *aceitos} - {""})
    saida = await chamados_por_pedidos(ChamadosPorPedidosIn(numeros=numeros), session, user)
    # O número da plataforma pode ser o de OUTRO pedido (pedido em dobro, outra loja): só fica o
    # chamado sem pedido do sistema ou de um pedido da cerca.
    # `livre` (administrador / sem cerca) vale só para os pedidos só com o nº do marketplace.
    dentro_set = set(dentro) | do_sistema
    livres = set(aceitos) if livre else set()
    saida["pedidos"] = {
        k: v
        for k, v in (saida.get("pedidos") or {}).items()
        if isinstance(v, dict)
        and (k in livres or not v.get("pedido_bling") or str(v["pedido_bling"]) in dentro_set)
    }
    return saida


async def _marketplaces_na_cerca(
    session: AsyncSession, user: User, numeros: list[str]
) -> tuple[list[str], set[str], bool]:
    """M-835: dos pedidos só com o nº do marketplace, os que a pessoa vê. Administrador ou quem
    não tem cerca: todos (`livre`). Com cerca: só os que o espelho do pedido (`numeroloja`) prova
    que estão nela — o pedido sem espelho fica de fora (lado seguro). Devolve (os aceitos, os
    números do sistema deles, livre)."""
    if not numeros:
        return [], set(), False
    from app.routers.estoque import _lojas_da_equipe

    espelho = (
        await session.execute(
            select(BlingOrder.numero, BlingOrder.numeroloja).where(
                BlingOrder.numeroloja.in_(numeros)
            )
        )
    ).all()
    if user.role == UserRole.ADMIN:
        return numeros, {n for n, _ in espelho if n}, True
    # 17/12/2026 (Eduardo: "ela tem que ver para poder fazer os processos"): a coluna Chamado é dos
    # PEDIDOS da página e só lê: a mesma cerca de `numeros_na_cerca` com `sem_tag_de_quem_devolve`
    # (quem faz a devolução pelos grupos: a tag só corta nas situações do envio,
    # `tags_dos_pedidos`).
    tags, livres = await pedidos_consulta.tags_dos_pedidos(session, user)
    lojas = await _lojas_da_equipe(session, user)
    if tags is None and lojas is None:
        return numeros, {n for n, _ in espelho if n}, True
    do_espelho = sorted({n for n, _ in espelho if n})
    dentro = await pedidos_consulta.dentro_da_cerca(session, do_espelho, tags, lojas, livres)
    aceitos = sorted({(loja or "").strip() for n, loja in espelho if n in dentro} - {""})
    return aceitos, set(dentro), False


def _logistica_edita(user: User) -> bool:
    """A Logística "editar": a do botão da rota antiga (`require_permission`)."""
    if user.role == UserRole.ADMIN:
        return True
    return bool(((user.permissions or {}).get("logistica") or {}).get("edit"))


async def _painel(session: AsyncSession, caso: Logistica, user: User) -> dict[str, Any]:
    numero = (caso.pedido_bling or "").strip()
    regras = list((await session.execute(select(LogisticaStatus))).scalars().all())
    candidatas = logistica_match.find_matching_rules(
        regras,
        assinatura=logistica_rules.assinatura_para(caso.plataforma, caso.meli_status or {}),
        plataforma=logistica_match.plataforma_regra_da_linha(caso),
        localizacao=logistica_match.localizacao_da_linha(caso),
    )
    out = tela._to_out(
        caso,
        candidatas,
        chamado_aba=(await tela._chamados_aba_map(session, {numero})).get(numero),
        volta=(await tela._voltas_map(session, {numero})).get(numero),
    )
    edita = _logistica_edita(user)
    pode = logistica_robo.pode_suspender(caso) is None and edita
    return caso_out(
        out,
        pode_suspender=pode,
        problema_me=chamados_melhor_envio_abrir.problema_da_linha(caso),
        edita_me=edita,
    )


@router.get("/{numero}/logistica")
async def logistica_do_pedido(numero: Numero, session: Sessao, user: Quem) -> dict[str, Any]:
    caso = (await _casos(session, [numero])).get(numero)
    if caso is None:
        return {"numero": numero, "caso": None}
    return {"numero": numero, "caso": await _painel(session, caso, user)}


@router.post("/{numero}/suspender-entrega")
async def suspender_entrega(
    numero: Numero,
    session: Sessao,
    user: Annotated[User, Depends(require_permission("logistica", "edit"))],
) -> dict[str, Any]:
    """M-1035 (17/12/2026, a tela Logística vai sair do menu): o botão "Suspender entrega"
    (Melhor Envio) no painel "Envio do pedido" da Pedidos. A MESMA regra e a mesma porta da rota
    antiga (`routers/logistica.suspender_entrega`, que fica): Logística "editar", a cerca da
    equipe (o caso de outra equipe é 404), `logistica_robo.pode_suspender` e
    `logistica_suspensao_me.suspender` (direto na API do Melhor Envio; sem o token, a fila do
    robô). Irreversível lá; o frete não volta. Devolve o painel relido."""
    caso = (await _casos(session, [numero])).get(numero)
    if caso is None:
        raise HTTPException(404, detail={"code": "logistica_not_found"})
    clausula = tela._team_scope_clause(await resolve_team_scope(session, user))
    if clausula is not None:
        linha = await session.execute(select(Logistica.id).where(Logistica.id == caso.id, clausula))
        if linha.first() is None:
            raise HTTPException(404, detail={"code": "logistica_not_found"})
    try:
        await logistica_suspensao_me.suspender(session, caso, user_id=user.id)
    except logistica_robo.RoboError as e:
        raise HTTPException(422, detail={"code": e.code}) from e
    await session.refresh(caso)
    # Quem pediu, para a linha "solicitada em … · nome" (o JSON do Melhor Envio não traz).
    d = _suspensao_detalhe(caso.suspensao_detalhe)
    if caso.suspensao_detalhe and "por" not in d and d.get("via") == "api":
        novo = json.dumps({**d, "por": nome_do_usuario(user)}, ensure_ascii=False)
        if len(novo) <= 2000:  # o mesmo limite do serviço; maior, fica sem o nome
            caso.suspensao_detalhe = novo
            await session.commit()
            await session.refresh(caso)
    return {"numero": numero, "caso": await _painel(session, caso, user)}


# ─── Atualizar status (M-1095, 18/12/2026) ───────────────────────────────────────────────────────


async def _ids_da_equipe(session: AsyncSession, user: User, ids: list[UUID]) -> set[UUID]:
    """Dos casos dados, os que passam na cerca da equipe (a do Suspender entrega e da Logística,
    `tela._team_scope_clause`). Administrador e quem não tem equipe: todos."""
    if not ids:
        return set()
    clausula = tela._team_scope_clause(await resolve_team_scope(session, user))
    if clausula is None:
        return set(ids)
    linhas = await session.execute(select(Logistica.id).where(Logistica.id.in_(ids), clausula))
    return {i for (i,) in linhas.all()}


@router.post("/atualizar-status")
async def atualizar_status_da_pagina(body: StatusIn, session: Sessao, user: Quem) -> dict[str, Any]:
    """M-1095: o Atualizar da barra da Pedidos, com os pedidos da página à vista (até 200). Acha
    os casos, passa pela cerca e manda só os que passam ao serviço da fila marketplace, por
    plataforma (ML, Shopee, TikTok e Amazon); a Temu só é contada. A consulta leva de 30 s a
    2 min: a tela acompanha pelo GET /atualizar-status/{job_id}."""
    pool = await get_arq_marketplace_pool()
    if await pool.exists(pedido_atualizar_status.LOCK_KEY):
        raise HTTPException(409, detail={"code": "ja_atualizando"})
    numeros = sorted({n.strip() for n in body.numeros if _NUMERO.fullmatch(n.strip())})
    casos = await _casos(session, numeros)
    dentro = await _ids_da_equipe(session, user, [c.id for c in casos.values()])
    alvo: dict[str, list[str]] = {k: [] for k in pedido_atualizar_status.DO_LOTE}
    temu = 0
    for caso in casos.values():
        if caso.id not in dentro:
            continue
        chave = pedido_atualizar_status.chave_da_plataforma(caso.plataforma)
        if chave == "temu":
            temu += 1
        elif chave in alvo:
            alvo[chave].append(str(caso.id))
    pedidos = sum(len(ids) for ids in alvo.values())
    job_id = None
    if pedidos:
        job = await pool.enqueue_job(pedido_atualizar_status.JOB, alvo, temu)
        job_id = job.job_id if job else None
        logger.info("pedidos_atualizar_status_enfileirado", job_id=job_id, pedidos=pedidos)
    return {
        "job_id": job_id,
        "pedidos": pedidos,
        "por_plataforma": {k: len(ids) for k, ids in alvo.items()},
        "temu": temu,
    }


@router.get("/atualizar-status/{job_id}")
async def atualizar_status_andamento(
    job_id: Annotated[str, Path(pattern=r"^[0-9A-Za-z:_-]{1,100}$")], user: Quem
) -> dict[str, Any]:
    """M-1095: o andamento do lote, como o GET /api/logistica/recarregar/{job_id}, só para o
    serviço do Atualizar da Pedidos (o job de outro serviço, o do robô inclusive, é not_found)."""
    pool = await get_arq_marketplace_pool()
    job = Job(job_id, pool, _queue_name=ARQ_MARKETPLACE_QUEUE)
    info = await job.info()
    if info is None or info.function != pedido_atualizar_status.JOB:
        return {"status": "not_found", "resumo": None}
    st = await job.status()
    if st != JobStatus.complete:
        return {"status": st.value, "resumo": None}
    resultado = await job.result_info()
    if resultado is None:
        return {"status": "not_found", "resumo": None}
    if not resultado.success:
        return {"status": "failed", "resumo": None}
    resumo = (
        {k: v for k, v in resultado.result.items() if isinstance(v, int)}
        if isinstance(resultado.result, dict)
        else None
    )
    return {"status": "complete", "resumo": resumo}


@router.post("/{numero}/atualizar-status")
async def atualizar_status_do_pedido(numero: Numero, session: Sessao, user: Quem) -> dict[str, Any]:
    """M-1095: o "Atualizar status" do painel "Envio do pedido": consulta agora a plataforma do
    caso e espelha a situação, como as rotas atualizar-* da Logística (que ficam), e devolve o
    painel relido com o status de antes (`antes`). Pedidos inteiro e a cerca da equipe do
    Suspender entrega; não pede a Logística "editar"."""
    caso = (await _casos(session, [numero])).get(numero)
    if caso is None or caso.id not in await _ids_da_equipe(session, user, [caso.id]):
        raise HTTPException(404, detail={"code": "logistica_not_found"})
    chave = pedido_atualizar_status.chave_da_plataforma(caso.plataforma)
    if chave is None:
        raise HTTPException(422, detail={"code": "plataforma_sem_atualizar"})
    antes = logistica_rules.assinatura_para(caso.plataforma, caso.meli_status or {})
    consulta = pedido_atualizar_status.CONSULTA[chave]
    try:
        await pedido_atualizar_status.consultar_um(session, caso, chave)
    except consulta.erro as e:
        raise HTTPException(422, detail={"code": e.code}) from e
    except Exception as e:  # noqa: BLE001
        logger.warning("pedido_atualizar_status_falhou", numero=numero, err=str(e)[:200])
        raise HTTPException(502, detail={"code": consulta.codigo_502}) from e
    try:
        await logistica_bling.sync_status_bling_row(session, caso)
    except Exception as e:  # noqa: BLE001
        logger.warning("pedido_atualizar_situacao_falhou", numero=numero, err=str(e)[:200])
    await session.commit()
    await session.refresh(caso)
    return {"numero": numero, "antes": antes, "caso": await _painel(session, caso, user)}


# ---- Abrir chamado no Melhor Envio (M-1097, 18/12/2026) ----
# A tela Logística vai sair do menu: a janela "Abrir chamado no Melhor Envio" dela (Amazon Envio
# próprio, Correios) passa a abrir também no painel "Envio do pedido" da Pedidos. A regra mora em
# services/chamados_melhor_envio_abrir (a mesma das rotas antigas da Logística, que ficam); aqui
# só a porta, pelo número do pedido: o Pedidos inteiro (`require_erp_pedidos`), a Logística
# "editar" e a cerca da equipe do Suspender entrega (o caso de outra equipe é 404).
EditaLogistica = Annotated[User, Depends(require_permission("logistica", "edit"))]
_DO_PEDIDOS = [Depends(require_erp_pedidos)]


async def _caso_do_chamado_me(session: AsyncSession, user: User, numero: str) -> Logistica:
    """O caso do pedido (o mais novo, `_casos`), na cerca da equipe de quem pede."""
    caso = (await _casos(session, [numero])).get(numero)
    if caso is None:
        raise HTTPException(404, detail={"code": "logistica_not_found"})
    clausula = tela._team_scope_clause(await resolve_team_scope(session, user))
    if clausula is not None:
        linha = await session.execute(select(Logistica.id).where(Logistica.id == caso.id, clausula))
        if linha.first() is None:
            raise HTTPException(404, detail={"code": "logistica_not_found"})
    return caso


@router.get("/{numero}/chamado-melhor-envio", dependencies=_DO_PEDIDOS)
async def chamado_melhor_envio_preparar(
    numero: Numero, session: Sessao, user: EditaLogistica
) -> dict[str, Any]:
    """A janela: o envio no Melhor Envio e os motivos do site dele (`preparar`, que lê lá) e o
    pedido (conta, nº da plataforma, rastreio, localização, entrega e produtos), sem o
    comprador."""
    caso = await _caso_do_chamado_me(session, user, numero)
    try:
        dados = await chamados_melhor_envio_abrir.preparar(session, caso)
    except chamados_melhor_envio_abrir.AberturaRecusadaError as e:
        raise tela._recusa_me(e) from e
    produtos = await tela._produtos_for(session, caso)
    return {
        **dados,
        "pedido": {
            "conta": caso.conta,
            "pedido_marketplace": (caso.pedido_marketplace or "").strip() or None,
            "rastreio": (caso.rastreio or "").strip() or None,
            "localizacao": (caso.localizacao or "").strip() or None,
            "entregue_em": _hora(caso.entregue_em),
            "produtos": [p.model_dump() for p in produtos],
        },
    }


@router.get("/{numero}/chamado-melhor-envio/consulta", dependencies=_DO_PEDIDOS)
async def chamado_melhor_envio_consulta(
    numero: Numero,
    session: Sessao,
    user: EditaLogistica,
    tipo: Annotated[str, Query(pattern=r"^[a-z_]{1,48}$")],
) -> dict[str, Any]:
    """O que o Melhor Envio diz do envio nesse motivo (prazo, 48 h, se libera): só leitura."""
    caso = await _caso_do_chamado_me(session, user, numero)
    try:
        return await chamados_melhor_envio_abrir.consultar(session, caso, tipo)
    except chamados_melhor_envio_abrir.AberturaRecusadaError as e:
        raise tela._recusa_me(e) from e


@router.post("/{numero}/chamado-melhor-envio", dependencies=_DO_PEDIDOS)
async def chamado_melhor_envio_abrir(
    numero: Numero,
    session: Sessao,
    user: EditaLogistica,
    tipo: Annotated[str, Form(pattern=r"^[a-z_]{1,48}$")],
    descricao: Annotated[str, Form()] = "",
    recebedor: Annotated[str, Form()] = "",
    files: Annotated[list[UploadFile], File()] = [],  # noqa: B006 — FastAPI lê o default por request
) -> dict[str, Any]:
    """Abre o atendimento no Melhor Envio de verdade e cria o chamado da aba Chamados (origem
    `melhor_envio`, ligado ao pedido; o histórico diz "pela Pedidos"). Recusado, nada fica.
    Devolve o nº do atendimento e o painel relido."""
    caso = await _caso_do_chamado_me(session, user, numero)
    anexos: list[tuple[str, bytes, str]] = []
    for f in files or []:
        raw = await f.read()
        nome = (f.filename or "").strip() or "arquivo"
        anexos.append((nome, raw, (f.content_type or "").lower()))
    try:
        ch = await chamados_melhor_envio_abrir.abrir(
            session,
            caso,
            slug=tipo,
            descricao=descricao,
            recebedor=recebedor,
            anexos=anexos,
            por=nome_do_usuario(user),
            origem="Pedidos",
        )
    except chamados_melhor_envio_abrir.AberturaRecusadaError as e:
        await session.rollback()
        raise tela._recusa_me(e) from e
    protocolo = (ch.chamado or "").strip() or None
    await session.commit()
    await session.refresh(caso)
    return {"numero": numero, "chamado": protocolo, "caso": await _painel(session, caso, user)}
