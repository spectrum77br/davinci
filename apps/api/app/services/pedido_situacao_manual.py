"""Pedidos 2 › Situações do pedido: MUDAR A SITUAÇÃO pela tela (pedido do dono de 30/11/2026).

A pessoa escolhe o destino numa lista e a troca sai daqui, como já sai das outras telas (Margem,
Chamados, Logística): `BlingClient.update_order_situacao`, que grava a linha do histórico (M-173)
com o nome de quem clicou e a observação.

O QUE PODE:
- só os destinos que o quadro de Cadastros › Pedidos transições (M-172) tem ATIVOS a partir da
  situação de agora. Sem linha ativa, a tela não oferece e a rota recusa;
- Aguardando Cancelamento fica FORA da lista (regra do dono: só ele muda para ela);
- a situação de agora é LIDA NA HORA no sistema de pedidos (o espelho pode estar atrasado): se
  mudou desde que a tela abriu, recusa e a tela recarrega;
- não com a nota em emissão agora (a linha da nota em "processando" mexida nos últimos 30 min:
  parada há mais tempo é linha esquecida, não emissão), nem com troca de produto do Atendimento
  aberta (ela mesma move a situação);
- quem pode é quem pode alterar o produto (a mesma régua do M-180).

UM PATCH, nunca repetido. Recusa do sistema de pedidos = nada mudou, com o motivo dele na frase.
Sem resposta = um GET diz se aplicou. Depois: o espelho com as datas de transição
(`espelho_situacao.adiantar_situacao`) e a auditoria da Margem, como os Chamados fazem. As
caixinhas do quadro (estornar estoque, lançar estoque, estornar contas) não são executadas
aqui: o que a troca faz com o estoque é o que o sistema de pedidos já faz naquela situação.

NADA DISTO FOI USADO NUM PEDIDO DE VERDADE (30/11/2026): os testes usam um falso.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import NfFaturamento
from app.models.pedido_situacao import PedidoTransicao
from app.services import espelho_situacao, pedido_transicoes
from app.services import pedido_alteracoes as svc
from app.services import pedido_situacao_historico as historico
from app.services.atendimento import troca
from app.services.bling_situacoes import SITUACAO_AGUARDANDO_CANCELAMENTO
from app.services.margem_audit import record_margem_audit

logger = structlog.get_logger()

# Só o dono muda para estas (não entram na lista nem passam na rota).
SO_O_DONO = frozenset({SITUACAO_AGUARDANDO_CANCELAMENTO})
TAM_OBSERVACAO = 500
# A nota "processando" só segura a troca enquanto é recente. Em produção (30/11/2026) havia 5
# linhas paradas em "processando" há mais de 40 dias, de pedidos já entregues: sem este teto eles
# nunca mais mudariam de situação por aqui.
EMISSAO_RECENTE = timedelta(minutes=30)
ORIGEM_AUDITORIA = "pedidos2"

TEXTOS: dict[str, str] = {
    "sem_permissao": "Você não pode mudar a situação deste pedido.",
    "pedido_nao_encontrado": "Pedido não encontrado.",
    "sem_destino": "Não há situação para onde este pedido possa ir a partir da atual.",
    "destino_invalido": "Essa mudança de situação não está na tabela de transições.",
    "situacao_mudou": "A situação do pedido mudou. Abra o pedido de novo.",
    "nota_em_emissao": "A nota deste pedido está sendo emitida agora. Tente daqui a pouco.",
    "troca_em_andamento": (
        "Há uma troca de produto do Atendimento em andamento neste pedido. Espere ela terminar."
    ),
    "observacao_longa": f"A observação pode ter até {TAM_OBSERVACAO} letras.",
    "indisponivel": "Não foi possível mudar a situação agora. Tente de novo.",
    "recusada": "A mudança foi recusada. Nada mudou no pedido.",
    "incerto": (
        "Não deu para confirmar se a situação mudou. Abra o pedido de novo antes de tentar "
        "outra vez."
    ),
}


class MudancaRecusada(Exception):  # noqa: N818 — nome do domínio, como AlteracaoRecusada
    def __init__(self, code: str, message: str | None = None, *, status: int = 409) -> None:
        self.code = code
        self.message = message or TEXTOS.get(code, code)
        self.status = status
        super().__init__(code)


def _int(v: Any) -> int | None:
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return None


async def destinos_de(session: AsyncSession, de: int | None) -> list[dict[str, Any]]:
    """Para onde o pedido pode ir a partir de `de`: as linhas ATIVAS do quadro, A–Z."""
    if de is None:
        return []
    ids = (
        (
            await session.execute(
                select(PedidoTransicao.destino_situacao_id).where(
                    PedidoTransicao.origem_situacao_id == int(de),
                    PedidoTransicao.ativa.is_(True),
                )
            )
        )
        .scalars()
        .all()
    )
    nomes = await pedido_transicoes.nomes_das_situacoes(session)
    out = [
        {"id": int(i), "nome": pedido_transicoes.nome_situacao(nomes, int(i)) or f"Situação {i}"}
        for i in ids
        if int(i) not in SO_O_DONO
    ]
    out.sort(key=lambda s: (pedido_transicoes.chave_az(s["nome"]), s["id"]))
    return out


async def _nota_em_emissao(session: AsyncSession, numero: str) -> bool:
    linha = (
        await session.execute(
            select(NfFaturamento.status_faturamento, NfFaturamento.updated_at).where(
                NfFaturamento.pedido_bling == numero
            )
        )
    ).first()
    if linha is None or (linha[0] or "").strip().lower() != "processando":
        return False
    mexida = linha[1]
    if mexida is None:
        return True
    if mexida.tzinfo is None:
        mexida = mexida.replace(tzinfo=UTC)
    return datetime.now(UTC) - mexida <= EMISSAO_RECENTE


async def _motivo(
    session: AsyncSession, p: svc.PedidoNoSistema | None, *, pode: bool
) -> tuple[str, str] | None:
    """(code, frase) do porquê NÃO pode mudar agora, ou None. SÓ BANCO."""
    if not pode:
        return "sem_permissao", TEXTOS["sem_permissao"]
    if p is None or p.bling_id is None:
        return "pedido_nao_encontrado", TEXTOS["pedido_nao_encontrado"]
    if await _nota_em_emissao(session, p.numero):
        return "nota_em_emissao", TEXTOS["nota_em_emissao"]
    if await svc._troca_do_atendimento_aberta(session, p.numero):
        return "troca_em_andamento", TEXTOS["troca_em_andamento"]
    return None


async def consultar(session: AsyncSession, numero: str, *, pode: bool) -> dict[str, Any]:
    """O que a tela precisa para o "Mudar situação": a situação do espelho, os destinos e, se não
    pode, o motivo. SÓ BANCO (a leitura ao vivo é do clique)."""
    p = await svc.pedido_no_sistema(session, numero)
    de = _int(p.situacao) if p is not None else None
    motivo = await _motivo(session, p, pode=pode)
    destinos = await destinos_de(session, de) if motivo is None else []
    if motivo is None and not destinos:
        motivo = ("sem_destino", TEXTOS["sem_destino"])
    return {
        "situacao": (
            None if de is None else {"id": de, "nome": await svc.nome_da_situacao(session, de)}
        ),
        "destinos": destinos,
        "pode_mudar": motivo is None,
        "motivo": motivo[1] if motivo else None,
    }


def _motivo_do_bling(e: httpx.HTTPStatusError) -> str:
    return svc._motivos_da_recusa(e)


async def mudar(
    session: AsyncSession,
    *,
    numero: str,
    de: int,
    para: int,
    observacao: str | None,
    usuario_id: UUID | None,
    usuario_nome: str,
) -> dict[str, Any]:
    """O "Salvar" do Mudar situação. `de` = a situação que a tela mostrava: se o pedido já não
    está nela, recusa (a pessoa decide de novo com a situação certa na frente)."""
    numero = numero.strip()
    obs = (observacao or "").strip() or None
    if obs and len(obs) > TAM_OBSERVACAO:
        raise MudancaRecusada("observacao_longa", status=422)
    if int(para) in SO_O_DONO or int(para) == int(de):
        raise MudancaRecusada("destino_invalido")

    await troca._lock_pedido(session, numero)
    p = await svc.pedido_no_sistema(session, numero)
    motivo = await _motivo(session, p, pode=True)
    if motivo is not None:
        raise MudancaRecusada(*motivo, status=404 if motivo[0] == "pedido_nao_encontrado" else 409)
    if await pedido_transicoes.ativa_de(session, int(de), int(para)) is None:
        raise MudancaRecusada("destino_invalido")

    cliente = await svc._cliente_bling(session)
    if cliente is None:
        raise MudancaRecusada("indisponivel")
    try:
        order = await cliente.get_order(int(p.bling_id))
    except Exception as e:  # noqa: BLE001
        logger.info("pedido_situacao_manual_sem_leitura", numero=numero, err=type(e).__name__)
        raise MudancaRecusada("indisponivel") from e
    viva = _int(troca._id_situacao(order if isinstance(order, dict) else {}))
    if viva != int(de):
        # O espelho acompanha (a tela reabre com a situação certa).
        if viva is not None:
            await espelho_situacao.adiantar_situacao(session, int(p.bling_id), viva)
            await session.commit()
        raise MudancaRecusada("situacao_mudou")

    # UM PATCH. Nunca repete.
    try:
        with historico.quem_fez(usuario_id=usuario_id, usuario_nome=usuario_nome, observacao=obs):
            await cliente.update_order_situacao(int(p.bling_id), int(para), observacao=obs)
    except httpx.HTTPStatusError as e:
        st = e.response.status_code
        if 400 <= st < 500 and st != 429:
            logger.info("pedido_situacao_manual_recusada", numero=numero, status=st)
            motivos = _motivo_do_bling(e)
            raise MudancaRecusada(
                "recusada",
                f"A mudança foi recusada: {motivos}. Nada mudou no pedido." if motivos else None,
            ) from e
        await _sem_resposta(cliente, p, numero, int(para), e)
    except Exception as e:  # noqa: BLE001 — 429/503, timeout, rede
        await _sem_resposta(cliente, p, numero, int(para), e)

    await espelho_situacao.adiantar_situacao(session, int(p.bling_id), int(para))
    await record_margem_audit(
        session,
        acao="situacao",
        pedido_bling=numero,
        bling_id=int(p.bling_id),
        valor_antigo=int(de),
        valor_novo=int(para),
        origem=ORIGEM_AUDITORIA,
        mudado_por=usuario_id,
    )
    try:
        await session.commit()
    except Exception as e:  # noqa: BLE001 — a situação JÁ mudou: a releitura acerta o espelho
        await session.rollback()
        logger.warning("pedido_situacao_manual_espelho_falhou", numero=numero, err=type(e).__name__)
    logger.info(
        "pedido_situacao_manual_mudou",
        numero=numero,
        de=int(de),
        para=int(para),
        usuario=str(usuario_id) if usuario_id else None,
    )
    return {"numero": numero, "de": int(de), "para": int(para)}


async def _sem_resposta(cliente, p: svc.PedidoNoSistema, numero: str, para: int, e: Exception):
    """PATCH sem resposta clara: um GET diz se aplicou. Volta só com a situação nova lá."""
    try:
        order = await cliente.get_order(int(p.bling_id))
        viva = _int(troca._id_situacao(order if isinstance(order, dict) else {}))
    except Exception:  # noqa: BLE001
        viva = None
    if viva == int(para):
        logger.info("pedido_situacao_manual_conferida", numero=numero, err=type(e).__name__)
        return
    if viva is not None:
        logger.info("pedido_situacao_manual_nao_aplicada", numero=numero, err=type(e).__name__)
        raise MudancaRecusada("indisponivel") from e
    logger.warning("pedido_situacao_manual_incerta", numero=numero, err=type(e).__name__)
    raise MudancaRecusada("incerto") from e
