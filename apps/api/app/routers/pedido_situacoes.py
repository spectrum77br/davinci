"""Pedidos 2 › Situações do pedido (M-173 item 7): o histórico de situação pelo número do pedido.

Arquivo da frente SIT (o esqueleto e o registro em app/main.py vieram da BASE). Contrato:
~/DaVinci/relatorios/mudancas_29nov/contrato_M172_M182.md §SIT-2.

`GET /api/pedidos-venda/{numero}/situacoes` — o `numero` é o "Número" do Pedidos 2 (o número
do pedido no sistema, `bling_orders.numero`); a tela do ERP chama com o login da pessoa. Quem
pode: quem vê o Pedidos 2 (`deps/erp.require_erp_pedidos`). Da mais nova para a mais antiga: data
e hora de Brasília, de e para (id e nome), usuário, observação e `fora_da_tabela` (vai na
resposta; a tela não mostra). Número sem trocas (ou que não existe) = lista vazia — o histórico
começa no dia em que for ao ar. Só leitura.

30/11/2026 (pedido do dono): a situação também MUDA por aqui. O GET passou a dizer `situacao`
(a do espelho), `destinos` (para onde pode ir, do quadro de Cadastros › Pedidos transições),
`pode_mudar` e `motivo`. `POST /api/pedidos-venda/{numero}/situacao` {"de", "para", "observacao"}
faz a troca (regras em `services/pedido_situacao_manual.py`): quem pode é quem pode alterar o
produto; recusa → 409 {"detail": {"code", "message"}} com nada mudado.

M-304 (02/12/2026): com a chave da DUIMP ou do NCM em "ativo", o destino de seguir em frente do
pedido sem DUIMP ou sem NCM no produto vem no GET com `bloqueado: true`, `motivo_bloqueio` (a
frase) e `produto_bloqueio` (o 1º código); o POST para ele recusa com 409 `falta_duimp_ncm` e a
mesma frase, sem chamar nada fora e sem gravar. Chaves desligadas ou em "observar": como antes.

M-837 (13/12/2026, parte E de 8 da "Devolução vai para Pedidos"): o pedido com peças gravadas pela
devolução por peça (parte B, `services/devolucao_pecas.py`) tem a situação de cada peça.
- GET devolve também `pecas` [{id, chave, codigo, nome, situacao {id, nome}, detalhe, chegou,
  destinos, motivo}]: os destinos são as transições ATIVAS a partir da situação da peça, só as da
  peça (Manutenção, Perdimento, Problemas, Resolvido; Entregue é do pedido todo). A peça em
  Manutenção só sai pelo Finalizar de Pedidos › Manutenção: os destinos vêm travados
  (`bloqueado` + `motivo_bloqueio`) e `motivo` diz por quê. Pedido sem peças: `pecas` = [].
- POST aceita `peca` (id ou chave de UMA peça; `de` é a situação dela) e/ou `pecas` (os dados da
  janela "Devolução do pedido N": [{peca, fabrica, servicos, armazem, produto_veio}]). Sem
  `peca` e com `pecas` = "Peça: todas" (`de` é a situação do pedido). Cada peça grava pelo
  serviço da B (`gravar_peca`: estoque, recálculo pela pior, histórico "Devolução: a003
  Resolvido" + a observação, o gancho do chamado), sem Bling. Peça já no destino é pulada.
- Sair de Aguardando Devolução, ou mudar o pedido que tem peças para uma situação de peça, NÃO
  grava direto (409 `use_a_janela`): só pela janela (a rota Salvar da B ou `pecas` acima), que
  cuida do estoque, do chamado e do vídeo.

14/12/2026 (Marco: "tem que deixar as equipes mudar a situação"): as duas rotas deixam de ser só de
quem abre o Pedidos inteiro e passam a ser de quem mexe nos produtos do pedido
(`deps.erp.require_pedido_produtos`: o administrador liberado e as três equipes de venda, a mesma
régua do Alterar desde 11/12/2026). Quem não é administrador só alcança os pedidos da cerca dela
(as lojas da equipe e as tags de estoque, `pedidos_consulta.numeros_na_cerca`); fora dela, 404
`pedido_nao_encontrado`, como um número que não existe. Para o administrador nada muda (inclusive
o `troca.pode_escrever`). A DEVOLUÇÃO POR PEÇA continua só do administrador: para a equipe as
peças vêm sem destinos, `pela_janela` vem falso, os destinos do pedido com peças (e as saídas de
Aguardando Devolução que pedem a janela) vêm travados com a frase, e o POST com `peca`/`pecas`
recusa com 403 `sem_permissao`.

17/12/2026 (Eduardo: "ela tem que ver para poder fazer os processos"): quem faz a devolução pelos
grupos (`pedidos_consulta.faz_devolucao`) abre o painel (GET) também no pedido fora da tag de
estoque dela, fora das situações do envio, só com a cerca da equipe; nele o Mudar situação vem
fechado (`pode_mudar` falso, com a frase `_FORA_DA_TAG`) e o POST segue com a tag (404, como
antes): a troca de situação pode mexer no estoque do armazém, e o estoque segue com a tag.
"""

from __future__ import annotations

import re
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.erp import require_pedido_produtos
from app.models import BlingOrder, User, UserRole
from app.services import chamados as chamados_svc
from app.services import (
    chamados_cobranca,
    pedido_alteracoes,
    pedido_transicoes,
    pedidos_consulta,
)
from app.services import devolucao_pecas as dp
from app.services import pedido_situacao_historico as historico
from app.services import pedido_situacao_manual as manual
from app.services.atendimento import troca

router = APIRouter(prefix="/api/pedidos-venda", tags=["pedidos"])

_NUMERO = re.compile(r"^[0-9]{1,20}$")


async def _quem_abre(
    numero: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_pedido_produtos)],
) -> User:
    """Quem abre o painel das Situações (14/12/2026): o administrador liberado e as três equipes
    de venda; quem não é administrador, só nos pedidos da cerca dela.

    17/12/2026 (Eduardo: "ela tem que ver para poder fazer os processos"): o painel (GET) só lê;
    quem faz a devolução pelos grupos o abre também no pedido fora da tag do estoque, fora das
    situações do envio (`sem_tag_de_quem_devolve`), só com a cerca da equipe. Mudar a situação
    segue com a tag (`_quem_muda`)."""
    numero = _numero_valido(numero)
    if user.role != UserRole.ADMIN and numero not in await pedidos_consulta.numeros_na_cerca(
        session, user, [numero], sem_tag_de_quem_devolve=True
    ):
        raise _recusa(404, "pedido_nao_encontrado", manual.TEXTOS["pedido_nao_encontrado"])
    return user


async def _dentro_da_tag(session: AsyncSession, user: User, numero: str) -> bool:
    """O pedido está na cerca de sempre da pessoa (as lojas da equipe E as tags de estoque)?"""
    if user.role == UserRole.ADMIN:
        return True
    return numero in await pedidos_consulta.numeros_na_cerca(session, user, [numero])


async def _quem_muda(
    numero: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_pedido_produtos)],
) -> User:
    """Quem muda a situação do pedido (POST): a régua do `_quem_abre`, COM a tag do estoque para
    todos. 17/12/2026: a troca de situação pode Lançar ou Estornar o estoque do armazém (o quadro
    de Cadastros › Pedidos › Transições, pelo baixa_pedidos), e o estoque segue com a tag; quem
    faz a devolução pelos grupos vê o pedido de outra tag, mas a devolução dele é pela janela
    (o Iniciar), que tem a cerca dela. Fora da tag: 404, como antes."""
    numero = _numero_valido(numero)
    if not await _dentro_da_tag(session, user, numero):
        raise _recusa(404, "pedido_nao_encontrado", manual.TEXTOS["pedido_nao_encontrado"])
    return user


def _pode_mudar(user: User) -> bool:
    """O administrador, pela régua de sempre (quem pode alterar o produto); a equipe de venda que
    passou pelo `_quem_abre` (o GET) ou pelo `_quem_muda` (o POST), sempre (no GET, o pedido que
    ela só vê sem a tag vem sem o Mudar: `_FORA_DA_TAG`)."""
    return troca.pode_escrever(user) if user.role == UserRole.ADMIN else True


def _da_devolucao(user: User) -> bool:
    """A devolução por peça (a janela, o estoque e o chamado) é só do administrador."""
    return user.role == UserRole.ADMIN


@router.get("/{numero}/situacoes")
async def situacoes_do_pedido(
    numero: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_quem_abre)],
) -> dict:
    numero = _numero_valido(numero)
    pode = _pode_mudar(user)
    # 17/12/2026: o pedido que quem faz a devolução vê só sem a tag não muda de situação por ela
    # (`_quem_muda`): o painel mostra a situação e o histórico, com a frase no lugar do botão.
    fora_da_tag = (
        pode
        and pedidos_consulta.faz_devolucao(user)
        and not await _dentro_da_tag(session, user, numero)
    )
    resposta = await _montar(
        session, numero, pode=pode and not fora_da_tag, devolucao=_da_devolucao(user)
    )
    if fora_da_tag:
        resposta["motivo"] = _FORA_DA_TAG
    return resposta


# M-837: as situações de uma peça (Entregue é só do pedido todo, pelo Iniciar).
_DA_PECA = frozenset({dp.MANUTENCAO, dp.PERDIMENTO, dp.PROBLEMAS, dp.RESOLVIDO})
# As 5 saídas de Aguardando Devolução: só pela janela (a rota Salvar da parte B).
_SAIDAS_DA_DEVOLUCAO = frozenset({dp.ENTREGUE, *_DA_PECA})
_USE_A_JANELA = (
    "Use a janela Devolução do pedido (o botão Iniciar ou o Mudar situação deste painel): "
    "ela cuida do estoque, do chamado e do vídeo. Nada mudou."
)


_ENTREGUE_SO_DO_PEDIDO = "Entregue é só para o pedido todo, pelo Iniciar (quando nada chegou)."
# O pedido com peças tem a situação que vem delas (a pior); a B nunca escreve no Bling, então o
# caminho de sempre (que compara com o Bling) voltaria o pedido para Aguardando Devolução.
_DAS_PECAS = (
    "A situação deste pedido vem das peças da devolução: escolha Manutenção, Perdimento, "
    "Problemas ou Resolvido (uma peça ou todas)."
)


# 14/12/2026: a equipe de venda muda a situação do pedido; a devolução por peça, não.
_DEVOLUCAO_DO_ADMINISTRADOR = (
    "A devolução deste pedido (peças, estoque e chamado) é feita pelo administrador."
)
# 17/12/2026: quem faz a devolução vê o pedido de outra tag de estoque, mas não muda a situação.
_FORA_DA_TAG = (
    "Este pedido é de uma tag de estoque que não é sua: a situação é mudada por quem tem a tag. "
    "A devolução segue pelo Iniciar e o produto, pelo Alterar."
)


def _com_pecas(resposta: dict, pecas: list[dict]) -> dict:
    """M-837: o pedido que tem peças só muda pelas peças: Entregue (é do pedido todo, pelo
    Iniciar) e os destinos que não são de peça vêm travados com a frase, como os presos da M-304.
    Sem destino próprio mas com peça que tem destino: o Mudar situação aparece (para as peças)."""
    if pecas:
        resposta["destinos"] = [
            d
            if d.get("id") in _DA_PECA
            else {
                **d,
                "bloqueado": True,
                "motivo_bloqueio": _ENTREGUE_SO_DO_PEDIDO
                if d.get("id") == dp.ENTREGUE
                else _DAS_PECAS,
            }
            for d in resposta.get("destinos") or []
        ]
        if (
            resposta.get("pode_mudar") is False
            and resposta.get("motivo") == manual.TEXTOS["sem_destino"]
            and any(pc["destinos"] for pc in pecas)
        ):
            resposta = {**resposta, "pode_mudar": True, "motivo": None}
    return {**resposta, "pecas": pecas}


async def _janela_serve(session: AsyncSession, numero: str) -> bool:
    """A janela D tira este pedido (sem peças gravadas) de Aguardando Devolução? Não quando ele já
    tem linha na tela Devolução antiga (termina por lá, que cuida do estoque) nem quando não tem
    peça vendida (nada a devolver): aí fica o caminho de sempre, para o pedido não ficar preso."""
    if await dp.linhas_do_pedido(session, numero):
        return False
    return bool(await dp._pecas_vendidas(session, numero))


async def _montar(
    session: AsyncSession, numero: str, *, pode: bool, devolucao: bool = True
) -> dict:
    """`devolucao` falso = a equipe de venda (14/12/2026): vê as peças sem destinos e não sai de
    Aguardando Devolução pela janela (os destinos que dependem dela vêm travados com a frase)."""
    base = {
        "numero": numero,
        "trocas": await historico.listar_por_numero(session, numero),
        **await manual.consultar(session, numero, pode=pode),
    }
    pecas = await _pecas_do_painel(session, numero, pode=pode and devolucao)
    sid = (base.get("situacao") or {}).get("id")
    # M-837: o pedido em Aguardando Devolução sai pela janela D (o painel abre ela); False = a
    # janela não serve para ele (tela antiga / sem peça vendida) e o painel usa o caminho de sempre.
    janela = bool(not pecas and sid == dp.AGUARDANDO and await _janela_serve(session, numero))
    base["pela_janela"] = janela and devolucao
    resposta = _com_pecas(base, pecas)
    if not devolucao and (pecas or janela):
        resposta["destinos"] = [
            {**d, "bloqueado": True, "motivo_bloqueio": _DEVOLUCAO_DO_ADMINISTRADOR}
            if pecas or d.get("id") in _SAIDAS_DA_DEVOLUCAO
            else d
            for d in resposta.get("destinos") or []
        ]
    return resposta


async def _destinos_da_peca(session: AsyncSession, situacao_id: int | None) -> list[dict[str, Any]]:
    return [d for d in await manual.destinos_de(session, situacao_id) if d["id"] in _DA_PECA]


async def _tem_pecas_deste(session: AsyncSession, numero: str) -> bool:
    """O pedido de AGORA tem peças gravadas por aqui? O número se repete entre anos: as peças
    contam pelo pedido do Bling delas (`situacao_pelas_pecas` da B), não só pelo número."""
    p = await pedido_alteracoes.pedido_no_sistema(session, numero)
    bling_id = p.bling_id if p is not None else None
    return await dp.situacao_pelas_pecas(session, numero, bling_id) is not None


async def _pecas_do_painel(session: AsyncSession, numero: str, *, pode: bool) -> list[dict]:
    """As peças gravadas pela devolução por peça (parte B), com os destinos de cada uma."""
    out: list[dict] = []
    if not await _tem_pecas_deste(session, numero):
        return out
    salvas = await dp.pecas_salvas(session, numero)
    # M-837, item 1: a peça que cobra mostra o chamado da parte C ("· chamado aberto/encerrado").
    estado = None
    if any((pc.get("valor_cobrar") or 0) > 0 for pc in salvas):
        estado = await _estado_do_chamado(session, numero)
    for pc in salvas:
        detalhe = pc.get("detalhe") or ""
        if estado and (pc.get("valor_cobrar") or 0) > 0:
            detalhe = f"{detalhe} · chamado {estado}" if detalhe else f"chamado {estado}"
        sid = (pc.get("situacao") or {}).get("id")
        destinos = await _destinos_da_peca(session, sid) if pode else []
        motivo = None
        if sid == dp.MANUTENCAO:
            motivo = dp.MSG["em_manutencao"]
            destinos = [{**d, "bloqueado": True, "motivo_bloqueio": motivo} for d in destinos]
        out.append(
            {
                "id": pc.get("id"),
                "chave": pc.get("chave"),
                "codigo": pc.get("codigo"),
                "nome": pc.get("nome"),
                "situacao": pc.get("situacao"),
                "detalhe": detalhe,
                "chegou": pc.get("chegou"),
                "destinos": destinos,
                "motivo": motivo,
            }
        )
    return out


async def _estado_do_chamado(session: AsyncSession, numero: str) -> str | None:
    """ "aberto" ou "encerrado": o chamado da devolução deste pedido (o da parte C, pelo nº do
    marketplace do pedido de agora ou pelo do sistema). Sem chamado: None (o Detalhe fica como
    está)."""
    p = await pedido_alteracoes.pedido_no_sistema(session, numero)
    mkt = None
    if p is not None and p.bling_id is not None:
        mkt = (
            await session.execute(
                select(BlingOrder.numeroloja)
                .where(BlingOrder.numero == numero, BlingOrder.bling_id == p.bling_id)
                .limit(1)
            )
        ).scalar_one_or_none()
    ch = await chamados_cobranca.chamado_do_pedido(session, (mkt or "").strip(), {numero})
    if ch is None:
        return None
    if ch.resolvido or ch.status_plataforma in chamados_svc.STATUS_FINAIS:
        return "encerrado"
    return "aberto"


def _numero_valido(numero: str) -> str:
    numero = (numero or "").strip()
    if not _NUMERO.match(numero):
        raise HTTPException(
            422, detail={"code": "numero_invalido", "message": "Número do pedido inválido."}
        )
    return numero


class PecaIn(BaseModel):
    """Os dados de UMA peça vindos da janela "Devolução do pedido N" (M-837)."""

    peca: str = Field(..., min_length=1, max_length=200)
    fabrica: bool | None = None
    servicos: list[dict[str, Any]] | None = Field(None, max_length=50)
    armazem: str | None = Field(None, max_length=40)
    produto_veio: dict[str, Any] | None = None


class RetomarIn(BaseModel):
    """A Entrada que ficou em dúvida (o Estoque não respondeu): a recusa 503 devolve e a janela
    manda de volta no Salvar seguinte, para o Estoque não lançar +1 de novo."""

    chave: str = Field(..., min_length=1, max_length=200)
    sku: str = Field(..., min_length=1, max_length=80)


class MudarSituacaoIn(BaseModel):
    de: int = Field(..., ge=1)
    para: int = Field(..., ge=1)
    observacao: str | None = Field(None, max_length=2000)
    # M-837: uma peça (id ou chave; `de` é a situação dela) e/ou os dados da janela.
    peca: str | None = Field(None, max_length=200)
    pecas: list[PecaIn] | None = Field(None, max_length=100)
    retomar: RetomarIn | None = None


def _recusa(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message})


def _guardar_retomar(e: HTTPException, body: MudarSituacaoIn, numero: str) -> HTTPException:
    """A recusa da própria rota (antes da parte B, nada foi ao Estoque) devolve o `retomar` que
    veio: a Entrada em dúvida da tentativa anterior continua guardada na janela."""
    r = dp.retomar_valido(body.retomar.model_dump() if body.retomar else None, numero)
    det = e.detail if isinstance(e.detail, dict) else None
    if r is None or det is None or det.get("retomar"):
        return e
    if det.get("code") in dp.JA_MUDOU:  # o Salvar anterior pode ter gravado: sem laço
        msg = f"{str(det.get('message') or '').rstrip()} {dp.aviso_ja_mudou(r['sku'])}".strip()
        return HTTPException(e.status_code, detail={**det, "message": msg})
    msg = f"{str(det.get('message') or '').rstrip()} {dp.aviso_retomar(r['sku'])}".strip()
    return HTTPException(e.status_code, detail={**det, "message": msg, "retomar": r})


def _recusa_da_peca(e: dp.PecaRecusada) -> HTTPException:
    """A recusa da B; a da Entrada em dúvida leva `retomar` (a chave e o código) para a janela
    mandar de volta no Salvar seguinte."""
    chave, sku = getattr(e, "duvida_chave", None), getattr(e, "duvida", None)
    if not (chave and sku):
        return _recusa(e.status, e.code, e.message)
    return HTTPException(
        e.status,
        detail={
            "code": e.code,
            "message": e.message,
            "retomar": {"chave": chave, "sku": sku},
        },
    )


async def _mudar_pecas(
    session: AsyncSession, numero: str, body: MudarSituacaoIn, user: User
) -> dict | None:
    """M-837: grava a peça escolhida (ou as peças da janela) pelo serviço da parte B.

    Com `confirmar=True` (contrato v5/v6): o commit fica dentro do serviço, e um erro depois de
    mexer no Estoque desfaz as Entradas. Uma peça: `gravar_peca`; "todas": `gravar_pecas`, tudo ou
    nada (as recusas vêm antes do Estoque), um recálculo, uma linha no histórico, um gancho."""
    obs = (body.observacao or "").strip() or None
    if obs and len(obs) > manual.TAM_OBSERVACAO:
        raise _recusa(422, "observacao_longa", manual.TEXTOS["observacao_longa"])
    para = int(body.para)
    if para not in _DA_PECA:
        raise _recusa(409, "destino_invalido", manual.TEXTOS["destino_invalido"])
    # A trava do pedido (a mesma da B) antes de conferir: dois cliques/duas pessoas ao mesmo tempo
    # não passam com a situação velha.
    await dp._lock(session, numero)
    # Os mesmos motivos do caminho de sempre (nota em emissão, troca do atendimento em andamento).
    motivo = await manual._motivo(
        session, await pedido_alteracoes.pedido_no_sistema(session, numero), pode=True
    )
    if motivo is not None:
        raise _recusa(409, motivo[0], motivo[1])
    salvas = await dp.pecas_salvas(session, numero)
    if not salvas or not await _tem_pecas_deste(session, numero):
        raise _recusa(
            409, "sem_pecas", "Este pedido não tem peças gravadas. Abra o pedido de novo."
        )

    def _achar(alvo: str) -> dict:
        alvo = alvo.strip()
        for pc in salvas:
            if alvo in (str(pc.get("id") or ""), str(pc.get("chave") or "")):
                return pc
        raise _recusa(404, "peca_nao_encontrada", dp.MSG["peca_nao_encontrada"])

    dados = {_achar(x.peca)["id"]: x for x in body.pecas or []}
    if body.peca:
        pc = _achar(body.peca)
        sid = (pc.get("situacao") or {}).get("id")
        if sid != int(body.de):
            raise _recusa(409, "situacao_mudou", manual.TEXTOS["situacao_mudou"])
        if sid == dp.MANUTENCAO:
            raise _recusa(409, "em_manutencao", dp.MSG["em_manutencao"])
        if await pedido_transicoes.ativa_de(session, int(sid), para) is None:
            raise _recusa(409, "destino_invalido", manual.TEXTOS["destino_invalido"])
        if set(dados) - {pc["id"]}:
            raise _recusa(409, "pecas_mudaram", dp.MSG["pecas_mudaram"])
        alvos = [pc]
    else:
        # "Peça: todas": `de` é a situação do pedido; vão as peças da janela (nunca as em
        # Manutenção, que só saem pela F) que ainda não estão no destino.
        p = await pedido_alteracoes.pedido_no_sistema(session, numero)
        if p is None or str(p.situacao or "").strip() != str(int(body.de)):
            raise _recusa(409, "situacao_mudou", manual.TEXTOS["situacao_mudou"])
        if await pedido_transicoes.ativa_de(session, int(body.de), para) is None:
            raise _recusa(409, "destino_invalido", manual.TEXTOS["destino_invalido"])
        alvos = [pc for pc in salvas if pc["id"] in dados]
        if any((pc.get("situacao") or {}).get("id") == dp.MANUTENCAO for pc in alvos):
            raise _recusa(409, "em_manutencao", dp.MSG["em_manutencao"])
        alvos = [pc for pc in alvos if (pc.get("situacao") or {}).get("id") != para]
        if not alvos:
            raise _recusa(
                409, "nada_a_mudar", "As peças escolhidas já estão nessa situação. Nada mudou."
            )
        # Cada peça pela regra dela (Cadastros › Pedidos › Transições), como na peça sozinha.
        for pc in alvos:
            sid = (pc.get("situacao") or {}).get("id")
            if sid is None or await pedido_transicoes.ativa_de(session, int(sid), para) is None:
                de_nome = (pc.get("situacao") or {}).get("nome") or str(sid)
                raise _recusa(
                    409,
                    "destino_invalido",
                    f"{pc.get('codigo')}: a troca {de_nome} → {dp.NOMES.get(para, para)} não "
                    "está ativa em Cadastros › Pedidos › Transições. Nada mudou.",
                )
    usuario_id, usuario_nome = user.id, pedido_alteracoes.nome_de_quem(user)

    def _item(pc: dict) -> dict[str, Any]:
        x = dados.get(pc["id"])
        return {
            "situacao_id": para,
            "fabrica": x.fabrica if x else None,
            "servicos": x.servicos if x else None,
            "armazem": x.armazem if x else None,
            "produto_veio": x.produto_veio if x else None,
        }

    quem = {"usuario_id": usuario_id, "usuario_nome": usuario_nome, "user": user}
    retomar = body.retomar.model_dump() if body.retomar else None
    if body.peca:
        out = await dp.gravar_peca(
            session,
            numero,
            alvos[0]["id"],
            **_item(alvos[0]),
            observacao=obs,
            **quem,
            confirmar=True,
            retomar=retomar,
        )
    else:
        out = await dp.gravar_pecas(
            session,
            numero,
            [{"peca_id": pc["id"], **_item(pc)} for pc in alvos],
            observacao=obs,
            **quem,
            confirmar=True,
            retomar=retomar,
        )
    # O que o gancho da parte C fez (a frase dela, inclusive o "erro", vai para a tela).
    return (out or {}).get("chamado")


@router.post("/{numero}/situacao")
async def mudar_situacao(
    numero: str,
    body: MudarSituacaoIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_quem_muda)],
) -> dict:
    numero = _numero_valido(numero)
    if not _pode_mudar(user):
        raise HTTPException(
            403, detail={"code": "sem_permissao", "message": manual.TEXTOS["sem_permissao"]}
        )
    devolucao = _da_devolucao(user)
    # 14/12/2026: a equipe de venda não grava peça (a devolução por peça é do administrador).
    if (body.peca or body.pecas) and not devolucao:
        raise _recusa(403, "sem_permissao", f"{_DEVOLUCAO_DO_ADMINISTRADOR} Nada mudou.")
    # M-837: a peça (ou as peças da janela) grava pelo serviço da parte B.
    if body.peca or body.pecas:
        try:
            chamado = await _mudar_pecas(session, numero, body, user)
        except dp.PecaRecusada as e:
            await session.rollback()  # nada gravado; solta a trava do pedido
            raise _recusa_da_peca(e) from e
        except HTTPException as e:
            await session.rollback()
            raise _guardar_retomar(e, body, numero) from None
        await session.commit()
        return {**await _resposta(session, numero), "chamado": chamado}
    # M-837: o pedido com peças só muda pelas peças (o caminho de sempre compara com o Bling, onde
    # ele segue em Aguardando, e desfaria a situação das peças).
    if await _tem_pecas_deste(session, numero):
        frase = _DAS_PECAS if devolucao else _DEVOLUCAO_DO_ADMINISTRADOR
        raise _recusa(409, "situacao_das_pecas", f"{frase} Nada mudou.")
    # Sair de Aguardando Devolução só pela janela (estoque, chamado e vídeo), quando ela serve
    # para o pedido. Nada é chamado fora.
    if (
        int(body.de) == dp.AGUARDANDO
        and int(body.para) in _SAIDAS_DA_DEVOLUCAO
        and await _janela_serve(session, numero)
    ):
        raise _recusa(
            409,
            "use_a_janela",
            _USE_A_JANELA if devolucao else f"{_DEVOLUCAO_DO_ADMINISTRADOR} Nada mudou.",
        )
    # Antes do serviço: a recusa faz rollback e expira o usuário (a mesma sessão da autenticação).
    usuario_id, usuario_nome = user.id, pedido_alteracoes.nome_de_quem(user)
    try:
        await manual.mudar(
            session,
            numero=numero,
            de=body.de,
            para=body.para,
            observacao=body.observacao,
            usuario_id=usuario_id,
            usuario_nome=usuario_nome,
        )
    except manual.MudancaRecusada as e:
        await session.rollback()  # solta o lock do pedido
        raise HTTPException(e.status, detail={"code": e.code, "message": e.message}) from e
    return await _resposta(session, numero, devolucao=devolucao)


async def _resposta(session: AsyncSession, numero: str, *, devolucao: bool = True) -> dict:
    return await _montar(session, numero, pode=True, devolucao=devolucao)
