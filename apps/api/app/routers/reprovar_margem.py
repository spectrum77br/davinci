"""Reprovar pelo celular — página pública do link do aviso da Margem.

02/12/2026 — decisão do dono: "precisamos remover essas regra de reprovar
automaticamente" + "segura para analise, mas manda mensagem no threema
perguntando se é para reprovar ou aprovar igual já faz". O robô da Margem
(services/margem_auto_hold) agora só SEGURA o pedido com margem abaixo da
mínima (83955 + pino 'Pendente', fica na aba Pendentes) e o aviso do Threema
pergunta, com dois links: o de aprovar de sempre (routers/aprovar_margem.py)
e este.

GET /api/reprovar/{token} mostra a confirmação (pedido, conta, o que acontece)
e um botão; o POST reprova usando O MESMO fluxo do botão Reprovar da aba
Margem (routers/margens._apply_bling_decision_by_pedido com 'Reprovado'): o
pedido segurado já está em Aguardando Cancelamento, então o Bling não é
tocado — grava o pino 'Reprovado', o autor e `verificado` em bling_orders e
no snapshot, e a linha sai da aba Pendentes (como no clique).

Só reprova o pedido AINDA segurado pelo robô sem decisão: pino 'Pendente',
situação 83955 e `aprovado_por` vazio. Qualquer outra coisa (alguém já
aprovou ou reprovou — pela aba ou por um dos links —, ou o pedido andou:
voltou pra Em aberto, foi cancelado...) a página só diz quem/o quê e NADA
muda. Repetir o POST num pedido já reprovado só informa (idempotente). O
check é feito com as linhas do pedido travadas (verificar_margem.
travar_pedido, FOR UPDATE até o commit): dois toques ao mesmo tempo não
decidem duas vezes, e como o link de aprovar, o Aprovar/Reprovar/Pendente da
aba e a revisão de hora em hora do robô travam igual (02/12/2026), quem chega
depois espera e lê a decisão de quem chegou antes — nenhum grava por cima.

Sem login: o gate é o token assinado de services/aprovar_link.py, que é POR
AÇÃO — o token de aprovar não reprova aqui e o de reprovar não aprova lá —,
vale 7 dias e só circula no Threema pra quem está em Cadastros › Envios
Threema (`margem.pedido_segurado`). A reprovação fica atribuída ao
usuário-sistema "Reprovação via Threema" (criado na primeira vez, sem
migração — mesmo esquema do "Aprovação via Threema"), e o Histórico
identifica o ator como a rota de aprovar faz.
"""

from __future__ import annotations

from typing import Annotated

import structlog
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.historico.contexto import identificar
from app.models import SituacaoBling
from app.routers.aprovar_margem import (
    SISTEMA_REPROVACAO,
    _dados_pedido,
    _e,
    _nome_de,
    _pagina,
    _usuario_sistema,
)
from app.services import aprovar_link
from app.services.verificar_margem import espelhar_decisao_silent, travar_pedido

logger = structlog.get_logger()

router = APIRouter(prefix="/api/reprovar", tags=["reprovar-margem"])

# Aguardando Cancelamento: onde o robô deixa o pedido segurado.
_SITUACAO_AGUARDANDO = "83955"

# O usuário-sistema que assina as reprovações feitas por este link
# (SISTEMA_REPROVACAO, "Reprovação via Threema") mora em aprovar_margem: o
# link de aprovar precisa reconhecê-lo (a primeira resposta ao aviso vale).

_PAGINA_LINK_INVALIDO = (
    "<p class='erro'>Link inválido ou vencido.</p>"
    "<p>Peça um aviso novo ou reprove pela aba Margem do DaVinci.</p>"
)

# Botão vermelho: a ação é a de cancelar (o _pagina padrão é verde).
_ESTILO_BOTAO_REPROVAR = "<style>button { background: #dc2626 !important; }</style>"


def segurado_sem_decisao(dados: dict) -> bool:
    """O pedido ainda está como o robô deixou: 83955 + 'Pendente' + sem autor."""
    return (
        dados["status"] == "Pendente"
        and dados["situacao"] == _SITUACAO_AGUARDANDO
        and dados["aprovado_por"] is None
    )


async def _pagina_sem_acao(session: AsyncSession, pedido: str, dados: dict) -> HTMLResponse:
    """Já decidido ou o pedido andou: diz quem/o quê e não muda nada."""
    quem = await _nome_de(session, dados["aprovado_por"])
    por = f" por {_e(quem)}" if quem else ""
    if dados["status"] == "Reprovado":
        if quem is None:
            # Regra antiga (até 02/12/2026): o robô reprovava sozinho.
            por = " pelo robô da Margem"
        return _pagina(
            "Já reprovado",
            f"<p class='ok'>Pedido {_e(pedido)} já está reprovado{por}. Nada a fazer.</p>",
        )
    if dados["status"] == "Aprovado":
        return _pagina(
            "Já aprovado",
            f"<p class='erro'>Pedido {_e(pedido)} já foi aprovado{por}.</p>"
            "<p>Nada foi alterado. Para mudar a decisão, use a aba Margem do DaVinci.</p>",
        )
    if dados["status"] == "Pendente" and dados["situacao"] == _SITUACAO_AGUARDANDO:
        # Segurado, mas com autor: uma PESSOA devolveu pra análise na aba
        # (ex.: Reprovou e depois escolheu 'Pendente' no seletor). Não é mais o
        # pino do robô sem decisão — a página não diz "não está mais
        # segurado", diz o que houve (02/12/2026).
        return _pagina(
            "Voltou para análise",
            f"<p class='erro'>Pedido {_e(pedido)} foi devolvido para análise{por} na aba "
            "Margem e continua em Aguardando Cancelamento.</p>"
            "<p>Nada foi alterado. Decida pela aba Margem do DaVinci.</p>",
        )
    situacao = dados["situacao"] or "?"
    if situacao.isdigit():
        sit = await session.get(SituacaoBling, int(situacao))
        situacao = sit.nome if sit is not None and sit.nome else situacao
    return _pagina(
        "Pedido não está mais segurado",
        f"<p class='erro'>Pedido {_e(pedido)} não está mais segurado pelo robô da Margem"
        f" (situação: {_e(situacao)}).</p>"
        "<p>Nada foi alterado. Confira o pedido na aba Margem do DaVinci.</p>",
    )


@router.get("/{token}")
async def confirmar_reprovacao(
    token: str,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> HTMLResponse:
    pedido = aprovar_link.validar_token(token, acao="reprovar")
    if pedido is None:
        return _pagina("Link inválido", _PAGINA_LINK_INVALIDO, status_code=404)
    dados = await _dados_pedido(session, pedido)
    if dados is None:
        return _pagina(
            "Pedido não encontrado",
            f"<p class='erro'>Não achei o pedido {_e(pedido)}.</p>",
            status_code=404,
        )
    if not segurado_sem_decisao(dados):
        return await _pagina_sem_acao(session, pedido, dados)
    quem = f"Pedido {_e(pedido)}" + (f" — {_e(dados['loja'])}" if dados["loja"] else "")
    corpo = (
        _ESTILO_BOTAO_REPROVAR + f"<p>{quem}</p>"
        "<p>Segurado para análise por margem abaixo da mínima. Reprovar confirma o "
        "cancelamento: o pedido continua em Aguardando Cancelamento no Bling e sai da "
        "aba Pendentes da Margem.</p>"
        f"<form method='post' action='/api/reprovar/{_e(token)}'>"
        "<button type='submit'>Reprovar pedido</button></form>"
    )
    return _pagina("Reprovar pedido", corpo)


@router.post("/{token}")
async def reprovar(
    token: str,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> HTMLResponse:
    # Import tardio: evita ciclo e reusa a decisão canônica da aba Margem.
    from app.routers.margens import _apply_bling_decision_by_pedido

    pedido = aprovar_link.validar_token(token, acao="reprovar")
    if pedido is None:
        return _pagina("Link inválido", _PAGINA_LINK_INVALIDO, status_code=404)
    # Trava as linhas do pedido ANTES de conferir: dois toques simultâneos, o
    # link de aprovar, a aba ou a revisão do robô no mesmo instante esperam
    # (todos travam por verificar_margem.travar_pedido) — ninguém decide em
    # cima de leitura velha.
    await travar_pedido(session, pedido_bling=pedido)
    dados = await _dados_pedido(session, pedido)
    if dados is None:
        return _pagina(
            "Pedido não encontrado",
            f"<p class='erro'>Não achei o pedido {_e(pedido)}.</p>",
            status_code=404,
        )
    if not segurado_sem_decisao(dados):
        logger.info(
            "reprovar_link_sem_acao",
            pedido_bling=pedido,
            status=dados["status"],
            situacao=dados["situacao"],
        )
        resposta = await _pagina_sem_acao(session, pedido, dados)
        await session.rollback()  # solta a trava; nada foi escrito
        return resposta

    usuario = await _usuario_sistema(session, SISTEMA_REPROVACAO)
    # Histórico: quem reprovou pelo celular aparece como "Reprovação via
    # Threema" (o link não diz qual pessoa tocou no botão).
    await identificar(session, usuario, via="threema")
    try:
        # O MESMO caminho do Reprovar da aba: em 83955 o Bling não é tocado
        # (só "Em aberto" muda de situação ao reprovar), então não há fallback
        # local a tentar — erro aqui é erro de verdade.
        await _apply_bling_decision_by_pedido(
            session,
            usuario.id,
            pedido_bling=pedido,
            sku=None,
            new_status="Reprovado",
            update_bling=True,
        )
    except HTTPException as e:
        await session.rollback()
        logger.warning("reprovar_link_falhou", pedido_bling=pedido, detail=e.detail)
        return _pagina(
            "Falha ao reprovar",
            f"<p class='erro'>Não consegui reprovar o pedido {_e(pedido)} agora.</p>"
            "<p>Tente de novo em instantes ou reprove pela aba Margem.</p>",
            status_code=502,
        )
    await session.commit()
    await espelhar_decisao_silent(session, pedido_bling=pedido)
    logger.info("reprovar_link_ok", pedido_bling=pedido)
    return _pagina(
        "Pedido reprovado",
        f"<p class='ok'>Pedido {_e(pedido)} reprovado ✓</p>"
        "<p>Ele continua em Aguardando Cancelamento no Bling e saiu da aba Pendentes "
        "da Margem. Pode fechar esta página.</p>",
    )
