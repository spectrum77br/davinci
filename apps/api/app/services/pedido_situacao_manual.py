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

DE AGUARDANDO CANCELAMENTO PARA EM ABERTO (14/12/2026, o Marco: "tem que seguir aquele padrão"): o
sistema de pedidos quase sempre recusa essa ida direta ("Não há transições definidas para esta
entidade", como no 313791) e a tela só devolvia a recusa. O padrão medido no histórico (29/11 a
14/12/2026): das 322 saídas de Aguardando Cancelamento por Atendido, 319 foram para Em aberto logo
em seguida (mediana de 6 s), pelo DaVinci e à mão; só 3 pedidos foram direto. Depois o robô da nota
leva o pedido para Em digitação — o que já tinha nota (313348) voltou sem nota nova. Então este
destino usa a função única da liberação (services/liberacao_em_aberto, M-174), a mesma do Robô da
Margem, do Aprovar e da troca do Atendimento: a direta e, recusada, Atendido e logo Em aberto, cada
troca com a linha do histórico no nome de quem clicou. Se a volta para Em aberto falhar, o espelho
fica em Atendido e a frase manda terminar (Atendido → Em aberto é uma troca comum da lista).

NADA DISTO FOI USADO NUM PEDIDO DE VERDADE (30/11/2026): os testes usam um falso.

M-304 (02/12/2026, pedido do dono: "Bloqueie o faturamento e a troca de situação e avise ao emissor
que está faltando o número da [DUIMP] para cadastrar no produto" e o mesmo "Se estiver sem um NCM"):
o pedido que a REGRA ÚNICA (services/nf_falta_duimp_ncm.avaliar, M-301) dá como bloqueado — falta
numa chave em "ativo", Em aberto (6), sem nota, sem etiqueta e fora da fila; Flex também — não SEGUE
EM FRENTE por aqui. Só os destinos da lista única `SEGUIR_EM_FRENTE` (e, se existirem na tabela de
situações, Verificado e Venda Agenciada) prendem; o resto (Cancelado, Verificar Cancelamento,
devoluções, Problemas…) fica livre — por isso a trava não está em `_motivo`, que vale para todos os
destinos. O GET marca o destino preso (`bloqueado`, `motivo_bloqueio`, `produto_bloqueio`) e o
"Salvar" confere de novo, antes da 1ª chamada externa: 409 `falta_duimp_ncm` com a mesma frase,
nada gravado. Chaves em "desligado" (como nascem) ou "observar": tudo como antes, sem consulta a
mais. A regra lê num savepoint: se falhar, ninguém é preso (o "Salvar" manda o aviso por hora da
regra; o GET, não). A trava NÃO está em `update_order_situacao`: robô da nota, envio confirmado,
logística, margem, Atendimento, Chamados e devolução seguem como antes.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import NfFaturamento, SituacaoBling
from app.models.pedido_situacao import PedidoTransicao
from app.services import espelho_situacao, pedido_transicoes
from app.services import nf_falta_duimp_ncm as regra
from app.services import pedido_alteracoes as svc
from app.services import pedido_situacao_historico as historico
from app.services.atendimento import troca
from app.services.bling_situacoes import SITUACAO_AGUARDANDO_CANCELAMENTO
from app.services.liberacao_em_aberto import (
    SITUACAO_ATENDIDO,
    Andamento,
    liberar_para_em_aberto,
)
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

# M-304: a LISTA ÚNICA dos destinos de seguir em frente — 15 Em andamento, 21 Em digitação, 83965
# Enviado Etiqueta, 9 Atendido e 83953 Entregue — e, se existirem na tabela de situações (pelo nome,
# sem acento e sem maiúscula), Verificado e Venda Agenciada. Só estes prendem o pedido sem DUIMP ou
# sem NCM; o resto (12 Cancelado, 83962 Verificar Cancelamento, devoluções, Problemas, Verificar
# Margem, Erro no Envio…) fica livre.
SEGUIR_EM_FRENTE: frozenset[int] = frozenset({15, 21, 83965, 9, 83953})
SEGUIR_EM_FRENTE_NOMES: frozenset[str] = frozenset({"verificado", "venda agenciada"})
SITUACAO_EM_ABERTO = 6
CODIGO_FALTA_DUIMP_NCM = "falta_duimp_ncm"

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
    "parou_em_atendido": (
        "O pedido saiu de Aguardando Cancelamento e parou em Atendido: a volta para Em aberto não "
        "passou. Mude para Em aberto de novo."
    ),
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


# ── M-304: o pedido sem DUIMP ou sem NCM não segue em frente ─────────────────────────────────────


def segue_em_frente(sid: int, nome: str | None = None) -> bool:
    """O destino está na lista única de seguir em frente (pelo id, ou pelo nome da tabela de
    situações: Verificado e Venda Agenciada)."""
    if int(sid) in SEGUIR_EM_FRENTE:
        return True
    return pedido_transicoes.chave_az(nome) in SEGUIR_EM_FRENTE_NOMES


def _modos_que_prendem() -> regra.Modos | None:
    """As chaves da regra, só as em "ativo" (só elas prendem). Nenhuma em "ativo" ("desligado",
    como nascem, ou "observar"): None — e nada é consultado."""
    m = regra.modos_em_vigor()
    so_ativas = regra.Modos(
        duimp=m.duimp if m.duimp == regra.ATIVO else regra.DESLIGADO,
        ncm=m.ncm if m.ncm == regra.ATIVO else regra.DESLIGADO,
    )
    return None if so_ativas.desligadas else so_ativas


def frase_do_bloqueio(b: regra.Bloqueio) -> str:
    """ "Falta o NCM do produto dg1021.pi. Cadastre no Estoque para faturar e mudar a situação." —
    o texto longo da regra com maiúscula (o motivo do destino preso e da recusa; a tela põe o
    "Abrir produto" depois)."""
    longo = b.texto_longo
    return f"{longo[:1].upper()}{longo[1:]}. Cadastre no Estoque para faturar e mudar a situação."


async def _bloqueio_ativo(
    session: AsyncSession, numero: str, modos: regra.Modos, *, avisar: bool
) -> regra.Bloqueio | None:
    """O bloqueio em "ativo" do pedido pela regra única (num savepoint; falhou = ninguém preso)."""
    av = await regra.avaliar(session, [numero], modos=modos, avisar=avisar)
    b = av.bloqueio(numero)
    return b if b is not None and b.modo == regra.ATIVO and b.faltas else None


async def _marcar_presos(
    session: AsyncSession, numero: str, de: int | None, destinos: list[dict[str, Any]]
) -> None:
    """GET: o destino de seguir em frente do pedido bloqueado ganha `bloqueado`, `motivo_bloqueio`
    e `produto_bloqueio` (o 1º código). A lista continua inteira. Só lê (o sino não é avisado)."""
    if de != SITUACAO_EM_ABERTO or (modos := _modos_que_prendem()) is None:
        return
    frente = [d for d in destinos if segue_em_frente(d["id"], d.get("nome"))]
    if not frente:
        return
    b = await _bloqueio_ativo(session, numero, modos, avisar=False)
    if b is None:
        return
    for d in frente:
        d.update(
            bloqueado=True,
            motivo_bloqueio=frase_do_bloqueio(b),
            produto_bloqueio=b.skus[0] if b.skus else None,
        )


async def _conferir_duimp_ncm(session: AsyncSession, p: svc.PedidoNoSistema, para: int) -> None:
    """O "Salvar": o destino de seguir em frente do pedido bloqueado recusa (409, a mesma frase do
    GET), antes de qualquer chamada para fora e sem gravar nada. Falha ao ler: passa, com o aviso
    por hora da regra."""
    if _int(p.situacao) != SITUACAO_EM_ABERTO or (modos := _modos_que_prendem()) is None:
        return
    if int(para) not in SEGUIR_EM_FRENTE:
        nome = (
            await session.execute(select(SituacaoBling.nome).where(SituacaoBling.id == int(para)))
        ).scalar_one_or_none()
        if not segue_em_frente(int(para), nome):
            return
    b = await _bloqueio_ativo(session, p.numero, modos, avisar=True)
    if b is not None:
        logger.info(
            "pedido_situacao_manual_falta_duimp_ncm", numero=p.numero, para=int(para), skus=b.skus
        )
        raise MudancaRecusada(CODIGO_FALTA_DUIMP_NCM, frase_do_bloqueio(b))


async def consultar(session: AsyncSession, numero: str, *, pode: bool) -> dict[str, Any]:
    """O que a tela precisa para o "Mudar situação": a situação do espelho, os destinos e, se não
    pode, o motivo. SÓ BANCO (a leitura ao vivo é do clique)."""
    p = await svc.pedido_no_sistema(session, numero)
    de = _int(p.situacao) if p is not None else None
    motivo = await _motivo(session, p, pode=pode)
    destinos = await destinos_de(session, de) if motivo is None else []
    if motivo is None and not destinos:
        motivo = ("sem_destino", TEXTOS["sem_destino"])
    if motivo is None:
        await _marcar_presos(session, numero, de, destinos)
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
    # M-304: o pedido sem DUIMP ou sem NCM não segue em frente (antes da 1ª chamada para fora).
    await _conferir_duimp_ncm(session, p, int(para))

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

    if int(de) == SITUACAO_AGUARDANDO_CANCELAMENTO and int(para) == SITUACAO_EM_ABERTO:
        # O caminho de sempre de quem sai do cancelamento (ver o texto de abertura).
        await _liberar(
            session, cliente, p, numero, obs=obs, usuario_id=usuario_id, usuario_nome=usuario_nome
        )
    else:
        # UM PATCH. Nunca repete.
        try:
            with historico.quem_fez(
                usuario_id=usuario_id, usuario_nome=usuario_nome, observacao=obs
            ):
                await cliente.update_order_situacao(int(p.bling_id), int(para), observacao=obs)
        except httpx.HTTPStatusError as e:
            st = e.response.status_code
            if 400 <= st < 500 and st != 429:
                logger.info("pedido_situacao_manual_recusada", numero=numero, status=st)
                raise _recusada(e) from e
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


def _recusada(e: httpx.HTTPStatusError) -> MudancaRecusada:
    motivos = _motivo_do_bling(e)
    return MudancaRecusada(
        "recusada",
        f"A mudança foi recusada: {motivos}. Nada mudou no pedido." if motivos else None,
    )


async def _liberar(
    session: AsyncSession,
    cliente,
    p: svc.PedidoNoSistema,
    numero: str,
    *,
    obs: str | None,
    usuario_id: UUID | None,
    usuario_nome: str,
) -> None:
    """Aguardando Cancelamento → Em aberto pela função única da liberação (M-174): a direta e,
    recusada, Atendido e logo Em aberto. Volta só com o pedido em Em aberto. Erro no meio = um GET
    diz onde o pedido ficou: Em aberto = feito; Atendido = o espelho acompanha e a frase manda
    terminar; ainda no cancelamento = recusada (4xx, com o motivo) ou indisponível; sem leitura =
    incerto. Nenhuma troca é repetida."""
    andamento = Andamento()
    try:
        with historico.quem_fez(usuario_id=usuario_id, usuario_nome=usuario_nome, observacao=obs):
            liberacao = await liberar_para_em_aberto(
                cliente,
                int(p.bling_id),
                pedido=numero,
                origem=ORIGEM_AUDITORIA,
                andamento=andamento,
            )
    except Exception as e:  # noqa: BLE001 — recusa, 429/5xx, timeout, rede
        try:
            order = await cliente.get_order(int(p.bling_id))
            viva = _int(troca._id_situacao(order if isinstance(order, dict) else {}))
        except Exception:  # noqa: BLE001
            viva = None
        if viva == SITUACAO_EM_ABERTO:
            logger.info("pedido_situacao_manual_conferida", numero=numero, err=type(e).__name__)
            return
        if viva is None:
            logger.warning("pedido_situacao_manual_incerta", numero=numero, err=type(e).__name__)
            raise MudancaRecusada("incerto") from e
        if viva != SITUACAO_AGUARDANDO_CANCELAMENTO:
            # Parou no meio (ou alguém mexeu): o espelho acompanha e a tela reabre com ela.
            await espelho_situacao.adiantar_situacao(session, int(p.bling_id), viva)
            await session.commit()
            parou = viva == SITUACAO_ATENDIDO
            logger.warning(
                "pedido_situacao_manual_parou",
                numero=numero,
                situacao=viva,
                passo=andamento.passo,
                err=type(e).__name__,
            )
            raise MudancaRecusada("parou_em_atendido" if parou else "situacao_mudou") from e
        st = e.response.status_code if isinstance(e, httpx.HTTPStatusError) else None
        if st is not None and 400 <= st < 500 and st != 429:
            logger.info("pedido_situacao_manual_recusada", numero=numero, status=st)
            raise _recusada(e) from e
        logger.info("pedido_situacao_manual_nao_aplicada", numero=numero, err=type(e).__name__)
        raise MudancaRecusada("indisponivel") from e
    if not liberacao.ok:
        # A direta deu erro e a releitura achou outra situação: nada foi mexido por aqui.
        viva = _int(liberacao.situacao_lida)
        if viva is not None:
            await espelho_situacao.adiantar_situacao(session, int(p.bling_id), viva)
            await session.commit()
        raise MudancaRecusada("situacao_mudou")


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
