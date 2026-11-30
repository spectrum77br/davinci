"""Pedidos 2 › resumo do pedido: INCLUIR e TIRAR produto (pedido do dono de 30/11/2026, P-185).

Segue o "Alterar" (M-180, `services/pedido_alteracoes`: de lá vêm as travas, os locks, o cliente
e o registro) e, para o item novo, o Brinde do Atendimento (`services/atendimento/brinde`):

- INCLUIR: o produto entra SEM `id` (o sistema de pedidos faz a reserva e a composição do kit), a
  R$ 0,01 por unidade, e o `desconto` do PEDIDO sobe o mesmo tanto: o total e as parcelas ficam
  como o comprador pagou. Só com estoque disponível para a quantidade (o saldo lido ao vivo). A
  linha nova ganha o pino `Aprovado` da Margem no nome de quem clicou (a de R$ 0,01 teria margem
  de -99,9% e o robô reprovaria o pedido inteiro); pedido com linha `Pendente` ou `Reprovado` é
  recusado (quem decide é a Margem). Desconto em percentual: recusa.
- TIRAR: o PUT sai sem a linha do produto (a linha inteira, qualquer que seja a quantidade). O
  sistema de pedidos solta a reserva e refaz o total, que cai; as parcelas ficam como estavam.
  Nunca tira o último produto. O total de antes e o de depois ficam no registro e, se as
  parcelas não somarem o total novo, a resposta avisa.

AS TRAVAS são as do "Alterar": o pedido em Em aberto, Aguardando Cancelamento ou Verificar
Cancelamento (no espelho e LIDO NA HORA), sem nota e fora da fila e da emissão (no banco antes de
tudo, no pedido ao vivo e logo antes do PUT), sem troca do Atendimento aberta, com os locks da
chave da tela, dos dois robôs e do pedido. UM PUT, nunca repetido: 4xx = recusado (nada mudou);
sem resposta = GETs espaçados decidem. SÓ SE DEU CERTO: o espelho (a releitura do pedido, que
põe e tira linhas), a linha em `pedido_alteracoes` (`produto_incluido` / `produto_removido`) e
o COMMIT, que solta os locks. Nenhum texto cita o sistema de pedidos.

NADA DISTO FOI TESTADO NO SISTEMA DE PEDIDOS DE VERDADE (30/11/2026): os testes usam um falso. O
primeiro uso real é do time, num pedido combinado, conferindo o total, as parcelas e a nota.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

import httpx
import structlog
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import BlingOrder
from app.models.pedido_situacao import PedidoAlteracao
from app.services import bling_orders as bling_orders_svc
from app.services import pedido_alteracoes as svc
from app.services import verificar_margem
from app.services.atendimento import troca
from app.services.logistica_bling import build_observacoes_put_body, compose_observacoes
from app.services.margem_audit import record_margem_audit

logger = structlog.get_logger()

TIPO_PRODUTO_INCLUIDO = "produto_incluido"
TIPO_PRODUTO_REMOVIDO = "produto_removido"
# O valor de cada unidade incluída (o do Brinde): o desconto do pedido sobe o mesmo tanto.
VALOR_INCLUIDO = Decimal("0.01")
QUANTIDADE_MAX = 99
PINO_APROVADO = "Aprovado"
PINOS_EM_ANALISE = frozenset({"Pendente", "Reprovado"})
ORIGEM_MARGEM = "pedidos2_incluir"

# As frases da tela. Nenhuma cita o sistema de pedidos nem diz "loja".
TEXTOS: dict[str, str] = {
    "ja_no_pedido": "Este produto já está no pedido.",
    "quantidade_invalida": "Informe uma quantidade de 1 a 99.",
    "desconto_percentual": (
        "O desconto deste pedido é em percentual: não dá para incluir produto por aqui."
    ),
    "margem_em_analise": "O pedido está em análise na Margem: decida lá primeiro.",
    "ultimo_produto": "O pedido não pode ficar sem produto.",
    "incerto": (
        "Não deu para confirmar se o pedido foi alterado. Abra o pedido de novo antes de "
        "tentar outra vez."
    ),
}


def _recusa(code: str, *, status: int = 409) -> svc.AlteracaoRecusada:
    return svc.AlteracaoRecusada(code, TEXTOS[code], status=status)


def _dec(valor: Any) -> Decimal | None:
    return troca._dec(valor)


def _soma_das_parcelas(order: Mapping[str, Any]) -> Decimal | None:
    parcelas = order.get("parcelas")
    if not isinstance(parcelas, list) or not parcelas:
        return None
    valores = [_dec(p.get("valor")) for p in parcelas if isinstance(p, Mapping)]
    return sum((v for v in valores if v is not None), Decimal(0))


def aviso_de_valores(
    depois: Mapping[str, Any] | None, antes: Mapping[str, Any], *, total_fica: bool
) -> str | None:
    """O que conferir depois da alteração, ou None. `total_fica` = o total não podia mudar (o
    incluir). No tirar o total cai: o aviso é das parcelas que deixaram de somar o total. PURA."""
    if depois is None:
        return "Não deu para reler o pedido depois da alteração: confira o total e as parcelas."
    total, total_antes = _dec(depois.get("total")), _dec(antes.get("total"))
    if total_fica and total is not None and total_antes is not None and total != total_antes:
        return f"Atenção: o total do pedido mudou de {total_antes} para {total}. Confira."
    parcelas = _soma_das_parcelas(depois)
    if total is not None and parcelas is not None and parcelas != total:
        return (
            f"Atenção: as parcelas somam {parcelas} e o total do pedido ficou em {total}. "
            "Confira as parcelas antes da nota."
        )
    return None


def compensar_desconto(body: dict[str, Any], valor: Decimal) -> None:
    """O `desconto` do pedido sobe `valor`: o total e as parcelas ficam iguais. Muda `body`."""
    atual = body.get("desconto") if isinstance(body.get("desconto"), Mapping) else {}
    unidade = str(atual.get("unidade") or "REAL").strip().upper()
    try:
        agora = Decimal(str(atual.get("valor") or 0))
    except InvalidOperation as e:
        raise _recusa("desconto_percentual") from e
    if unidade != "REAL" and agora != 0:
        raise _recusa("desconto_percentual")
    novo = (agora + valor).quantize(Decimal("0.01"))
    body["desconto"] = {**atual, "valor": float(novo), "unidade": "REAL"}


def linha_da_observacao(acao: str, sku: str, nome: str) -> str:
    """A linha no topo das Observações do pedido (`compose_observacoes` põe o "dd/mm - "). PURA."""
    return f"{acao} {sku} - {svc.ORIGEM_NA_OBSERVACAO}/{nome}"


def _repetida(a: PedidoAlteracao, numero: str, tipo: str, corpo: Mapping[str, Any]) -> None:
    """A mesma chave da tela: só vale com o MESMO pedido, a MESMA ação e o MESMO corpo."""
    pedido = (a.dados or {}).get("pedido") or {}
    igual = (
        a.numero == numero
        and a.tipo == tipo
        and {k: svc._chave(str(v)) for k, v in pedido.items()}
        == {k: svc._chave(str(v)) for k, v in corpo.items()}
    )
    if not igual:
        raise svc.AlteracaoRecusada("idempotency_conflito")


async def _pedido_que_pode(session: AsyncSession, numero: str) -> svc.PedidoNoSistema:
    p = await svc.pedido_no_sistema(session, numero)
    if p is None or p.bling_id is None:
        raise svc.AlteracaoRecusada("pedido_nao_encontrado", status=404)
    motivo = await svc.motivo_de_nao_alterar(session, p, pode=True)
    if motivo is not None:
        raise svc.AlteracaoRecusada(*motivo)
    return p


async def _pedido_ao_vivo(
    session: AsyncSession, cliente, p: svc.PedidoNoSistema, numero: str
) -> tuple[dict[str, Any], str]:
    try:
        order = await cliente.get_order(int(p.bling_id))
    except Exception as e:  # noqa: BLE001
        logger.info("pedido_itens_pedido_sem_leitura", numero=numero, err=type(e).__name__)
        raise svc.AlteracaoRecusada("indisponivel") from e
    order = order if isinstance(order, dict) else {}
    sit = troca._id_situacao(order)
    if sit not in svc._SITUACOES_STR:
        raise svc.AlteracaoRecusada(
            "situacao_nao_permite", await svc._texto_da_situacao(session, sit)
        )
    if troca._nf_no_bling(order):
        raise svc.AlteracaoRecusada("tem_nota")
    return order, sit


async def _put(
    cliente,
    p: svc.PedidoNoSistema,
    numero: str,
    body: dict[str, Any],
    feito: Callable[[Mapping[str, Any]], bool],
) -> None:
    """UM PUT. 4xx = recusado; sem resposta = os GETs dizem se aplicou (`feito`)."""
    try:
        await cliente.update_order(int(p.bling_id), body)
        return
    except httpx.HTTPStatusError as e:
        st = e.response.status_code
        if 400 <= st < 500 and st != 429:
            logger.info("pedido_itens_recusado_no_put", numero=numero, status=st)
            motivos = svc._motivos_da_recusa(e)
            raise svc.AlteracaoRecusada(
                "alteracao_recusada",
                f"A alteração foi recusada: {motivos}. Nada mudou no pedido." if motivos else None,
            ) from e
        erro: Exception = e
    except Exception as e:  # noqa: BLE001 — 429/503, timeout, rede
        erro = e
    viu_como_antes = False
    for espera in svc.ESPERAS_CONFERENCIA_S:
        if espera:
            await asyncio.sleep(espera)
        try:
            order = await cliente.get_order(int(p.bling_id))
        except Exception:  # noqa: BLE001, S112 — tenta o próximo
            continue
        if isinstance(order, Mapping) and feito(order):
            logger.info("pedido_itens_put_conferido", numero=numero, err=type(erro).__name__)
            return
        viu_como_antes = True
    if viu_como_antes:
        logger.info("pedido_itens_put_nao_aplicado", numero=numero, err=type(erro).__name__)
        raise svc.AlteracaoRecusada("indisponivel") from erro
    logger.warning("pedido_itens_put_incerto", numero=numero, err=type(erro).__name__)
    raise _recusa("incerto") from erro


async def _tirar_do_espelho(session: AsyncSession, p: svc.PedidoNoSistema, codigo: str) -> None:
    """A linha sai do espelho e as de baixo sobem uma posição, levando o que é delas (o pino da
    Margem, a observação, o reembolso). A releitura grava POR POSIÇÃO: sem isto, a linha que
    ficou herdaria o pino da que saiu."""
    linhas = (
        await session.execute(
            select(BlingOrder.id, BlingOrder.item_index, BlingOrder.item_codigo)
            .where(BlingOrder.bling_id == int(p.bling_id))
            .order_by(BlingOrder.item_index)
        )
    ).all()
    saem = {r.id for r in linhas if svc._chave(r.item_codigo) == svc._chave(codigo)}
    if not saem:
        return
    await session.execute(delete(BlingOrder).where(BlingOrder.id.in_(saem)))
    base = min(r.item_index for r in linhas)
    ficam = [r for r in linhas if r.id not in saem]
    for posicao, r in enumerate(ficam, start=base):
        if r.item_index != posicao:  # de cima para baixo: a posição de destino já está livre
            await session.execute(
                update(BlingOrder)
                .where(BlingOrder.id == r.id)
                .values(item_index=posicao)
                .execution_options(synchronize_session=False)
            )


async def _reler_e_espelhar(
    session: AsyncSession,
    cliente,
    p: svc.PedidoNoSistema,
    numero: str,
    *,
    saiu: str | None = None,
) -> dict[str, Any] | None:
    """O pedido JÁ mudou: a releitura acerta o espelho (põe a linha nova, tira a que saiu), de
    onde a nota é montada. Falha aqui não desfaz o registro (a próxima releitura acerta)."""
    if saiu:
        try:
            async with session.begin_nested():
                await _tirar_do_espelho(session, p, saiu)
        except Exception as e:  # noqa: BLE001
            logger.warning("pedido_itens_espelho_falhou", numero=numero, err=type(e).__name__)
    try:
        depois = await cliente.get_order(int(p.bling_id))
    except Exception as e:  # noqa: BLE001
        logger.warning("pedido_itens_sem_releitura", numero=numero, err=type(e).__name__)
        return None
    if not isinstance(depois, dict):
        return None
    try:
        async with session.begin_nested():
            await bling_orders_svc.upsert_order(session, depois)
    except Exception as e:  # noqa: BLE001 — só o tipo: a mensagem leva dados do comprador
        logger.warning("pedido_itens_espelho_falhou", numero=numero, err=type(e).__name__)
    return depois


async def _aprovar_linha_na_margem(
    session: AsyncSession, p: svc.PedidoNoSistema, sku: str, usuario_id: UUID | None
) -> None:
    """O pino `Aprovado` SÓ na linha incluída, no nome de quem clicou (como o Brinde)."""
    try:
        async with session.begin_nested():
            r = await session.execute(
                update(BlingOrder)
                .where(
                    BlingOrder.numero == p.numero,
                    func.lower(func.btrim(BlingOrder.item_codigo)) == svc._chave(sku),
                    BlingOrder.status.is_(None),
                )
                .values(status=PINO_APROVADO, aprovado_por=usuario_id, verificado=True)
                .execution_options(synchronize_session=False)
            )
            if r.rowcount:
                await record_margem_audit(
                    session,
                    acao="status",
                    pedido_bling=p.numero,
                    bling_id=p.bling_id,
                    sku=sku,
                    valor_antigo=None,
                    valor_novo=PINO_APROVADO,
                    origem=ORIGEM_MARGEM,
                    mudado_por=usuario_id,
                )
    except Exception as e:  # noqa: BLE001
        logger.warning("pedido_itens_pino_falhou", numero=p.numero, err=type(e).__name__)


async def _retrato_da_margem(
    session: AsyncSession, numero: str, sku: str | None, usuario_id: UUID | None
) -> None:
    """Depois do commit, de melhor esforço: o retrato da Margem com as linhas de agora (e o pino
    da incluída, como o Brinde faz)."""
    try:
        await verificar_margem.refresh_silent(session, pedido_bling=numero)
        if sku and usuario_id is not None:
            await session.execute(
                text(
                    f"UPDATE {verificar_margem.SNAPSHOT_TABLE} "  # noqa: S608 — constante
                    "SET bling_status_margem = :pino, aprovado_por = CAST(:por AS uuid), "
                    "    verificado = TRUE "
                    "WHERE pedido_bling = :numero AND lower(btrim(sku)) = :sku "
                    "  AND bling_status_margem IS NULL"
                ),
                {
                    "pino": PINO_APROVADO,
                    "por": str(usuario_id),
                    "numero": numero,
                    "sku": svc._chave(sku),
                },
            )
        await session.commit()
    except Exception as e:  # noqa: BLE001
        await session.rollback()
        logger.warning("pedido_itens_retrato_falhou", numero=numero, err=type(e).__name__)


async def _gravar(session: AsyncSession, alteracao: PedidoAlteracao, **log: Any) -> None:
    session.add(alteracao)
    try:
        await session.commit()
    except Exception as e:  # noqa: BLE001 — o pedido mudou e a linha não ficou: avisa no log
        await session.rollback()
        logger.error("pedido_itens_alterou_sem_registro", err=type(e).__name__, **log)
        if isinstance(e, IntegrityError):
            raise svc.AlteracaoRecusada("idempotency_conflito") from e
        raise _recusa("incerto") from e
    logger.info("pedido_itens_alterado", alteracao=int(alteracao.id), **log)


# ── Incluir ───────────────────────────────────────────────────────────────


async def _banco_do_incluir(session: AsyncSession, numero: str, sku: str):
    p = await _pedido_que_pode(session, numero)
    if p.item(sku) is not None:
        raise _recusa("ja_no_pedido")
    pinos = (
        (await session.execute(select(BlingOrder.status).where(BlingOrder.numero == numero)))
        .scalars()
        .all()
    )
    if any((pino or "").strip() in PINOS_EM_ANALISE for pino in pinos):
        raise _recusa("margem_em_analise")
    produto = await svc._produto_do_cadastro(session, sku)
    if produto is None:
        raise svc.AlteracaoRecusada("produto_invalido")
    return p, produto


async def incluir_produto(
    session: AsyncSession,
    *,
    numero: str,
    sku: str,
    quantidade: int,
    idem_key: str,
    usuario_id: UUID | None,
    usuario_nome: str,
) -> tuple[PedidoAlteracao, bool, str | None]:
    """O "Salvar" do Incluir. Devolve (a alteração, nova?, aviso de valores ou None)."""
    numero, alvo = numero.strip(), sku.strip()
    if not alvo:
        raise svc.AlteracaoRecusada("campos_vazios", "Escolha o produto.", status=422)
    if not 1 <= int(quantidade) <= QUANTIDADE_MAX:
        raise _recusa("quantidade_invalida", status=422)
    quantidade = int(quantidade)
    corpo = {"sku": alvo, "quantidade": quantidade}

    existente = await svc.por_idem(session, idem_key)
    if existente is not None:
        _repetida(existente, numero, TIPO_PRODUTO_INCLUIDO, corpo)
        return existente, False, None
    await _banco_do_incluir(session, numero, alvo)

    await svc._segurar(session, idem_key)
    await troca._lock_pedido(session, numero)
    existente = await svc.por_idem(session, idem_key)
    if existente is not None:
        _repetida(existente, numero, TIPO_PRODUTO_INCLUIDO, corpo)
        return existente, False, None
    p, produto = await _banco_do_incluir(session, numero, alvo)

    cliente = await svc._cliente_bling(session)
    if cliente is None:
        raise svc.AlteracaoRecusada("indisponivel")
    try:
        prod = await cliente.find_active_product_by_sku(produto.sku.strip(), estrito=True)
    except Exception as e:  # noqa: BLE001 — 429/timeout/5xx: não sei
        logger.info("pedido_itens_produto_sem_leitura", numero=numero, err=type(e).__name__)
        raise svc.AlteracaoRecusada("indisponivel") from e
    if not prod or not prod.get("id") or svc._chave(str(prod.get("sku") or "")) != svc._chave(alvo):
        raise svc.AlteracaoRecusada("produto_invalido")
    svc.conferir_estoque(prod, quantidade)
    order, sit = await _pedido_ao_vivo(session, cliente, p, numero)
    if svc._linha_viva(order, alvo) is not None:
        raise _recusa("ja_no_pedido")
    sku_novo = str(prod.get("sku") or alvo).strip()
    nome_novo = await svc._nome_no_cadastro(session, sku_novo) or (prod.get("name") or None)

    nota = await svc.conferir_nota(session, numero)
    if nota is not None:
        raise svc.AlteracaoRecusada(nota)

    hoje = datetime.now(svc._BRT).date()
    linha = linha_da_observacao("INCLUIDO", sku_novo, usuario_nome)
    body = build_observacoes_put_body(
        order, compose_observacoes(order.get("observacoes"), linha, hoje=hoje)
    )
    bruto = prod.get("raw") if isinstance(prod.get("raw"), Mapping) else {}
    body["itens"] = [
        *(body.get("itens") or []),
        {
            "codigo": sku_novo,
            "descricao": nome_novo or sku_novo,
            "unidade": bruto.get("unidade") or "UN",
            "quantidade": quantidade,
            "valor": float(VALOR_INCLUIDO),
            "produto": {"id": int(prod["id"])},
        },
    ]
    compensar_desconto(body, VALOR_INCLUIDO * quantidade)

    await _put(cliente, p, numero, body, lambda o: svc._linha_viva(o, sku_novo) is not None)

    depois = await _reler_e_espelhar(session, cliente, p, numero)
    await _aprovar_linha_na_margem(session, p, sku_novo, usuario_id)
    aviso = aviso_de_valores(depois, order, total_fica=True)
    quanto = f" × {quantidade}" if quantidade != 1 else ""
    alteracao = PedidoAlteracao(
        numero=numero,
        bling_id=int(p.bling_id),
        quando=svc._agora(),
        usuario_id=usuario_id,
        usuario_nome=usuario_nome,
        tipo=TIPO_PRODUTO_INCLUIDO,
        texto=f"Produto incluído: {svc._parte(nome_novo, sku_novo)}{quanto}",
        sku_depois=sku_novo,
        nome_depois=nome_novo,
        dados={
            "pedido": corpo,
            "produto_id_depois": int(prod["id"]),
            "quantidade": quantidade,
            "valor": float(VALOR_INCLUIDO),
            "situacao": sit,
            "observacao": linha,
            "total_antes": str(order.get("total")),
            "total_depois": str(depois.get("total")) if depois else None,
            "aviso": aviso,
        },
        idem_key=idem_key,
    )
    await _gravar(
        session,
        alteracao,
        numero=numero,
        acao="incluir",
        sku=sku_novo,
        usuario=str(usuario_id) if usuario_id else None,
    )
    if aviso:
        logger.warning("pedido_itens_valores_divergem", numero=numero, acao="incluir")
    await svc._esquecer_observacoes(int(p.bling_id))
    await _retrato_da_margem(session, numero, sku_novo, usuario_id)
    return alteracao, True, aviso


# ── Tirar ─────────────────────────────────────────────────────────────────


async def _banco_do_tirar(session: AsyncSession, numero: str, sku: str):
    p = await _pedido_que_pode(session, numero)
    item = p.item(sku)
    if item is None:
        raise svc.AlteracaoRecusada("item_nao_encontrado")
    if len(p.itens) < 2:
        raise _recusa("ultimo_produto")
    return p, item


async def remover_produto(
    session: AsyncSession,
    *,
    numero: str,
    sku: str,
    idem_key: str,
    usuario_id: UUID | None,
    usuario_nome: str,
) -> tuple[PedidoAlteracao, bool, str | None]:
    """A lixeira do produto. Devolve (a alteração, nova?, aviso de valores ou None)."""
    numero, alvo = numero.strip(), sku.strip()
    if not alvo:
        raise svc.AlteracaoRecusada("campos_vazios", "Escolha o produto.", status=422)
    corpo = {"sku": alvo}

    existente = await svc.por_idem(session, idem_key)
    if existente is not None:
        _repetida(existente, numero, TIPO_PRODUTO_REMOVIDO, corpo)
        return existente, False, None
    await _banco_do_tirar(session, numero, alvo)

    await svc._segurar(session, idem_key)
    await troca._lock_pedido(session, numero)
    existente = await svc.por_idem(session, idem_key)
    if existente is not None:
        _repetida(existente, numero, TIPO_PRODUTO_REMOVIDO, corpo)
        return existente, False, None
    p, item = await _banco_do_tirar(session, numero, alvo)

    cliente = await svc._cliente_bling(session)
    if cliente is None:
        raise svc.AlteracaoRecusada("indisponivel")
    order, sit = await _pedido_ao_vivo(session, cliente, p, numero)
    viva = svc._linha_viva(order, alvo)
    if viva is None:
        raise svc.AlteracaoRecusada("item_nao_encontrado")
    codigo = str(viva.get("codigo") or alvo).strip()
    ficam = [
        it
        for it in troca._itens_vivos(order)
        if svc._chave(str(it.get("codigo") or "")) != svc._chave(codigo)
    ]
    if not ficam:
        raise _recusa("ultimo_produto")
    nome = (
        await svc._nome_no_cadastro(session, codigo)
        or (str(viva.get("descricao") or "").strip() or None)
        or item.get("descricao")
    )

    nota = await svc.conferir_nota(session, numero)
    if nota is not None:
        raise svc.AlteracaoRecusada(nota)

    hoje = datetime.now(svc._BRT).date()
    linha = linha_da_observacao("RETIRADO", codigo, usuario_nome)
    body = build_observacoes_put_body(
        order, compose_observacoes(order.get("observacoes"), linha, hoje=hoje)
    )
    body["itens"] = [
        it
        for it in (body.get("itens") or [])
        if isinstance(it, Mapping) and svc._chave(str(it.get("codigo") or "")) != svc._chave(codigo)
    ]
    if not body["itens"]:
        raise _recusa("ultimo_produto")

    await _put(cliente, p, numero, body, lambda o: svc._linha_viva(o, codigo) is None)

    depois = await _reler_e_espelhar(session, cliente, p, numero, saiu=codigo)
    aviso = aviso_de_valores(depois, order, total_fica=False)
    alteracao = PedidoAlteracao(
        numero=numero,
        bling_id=int(p.bling_id),
        quando=svc._agora(),
        usuario_id=usuario_id,
        usuario_nome=usuario_nome,
        tipo=TIPO_PRODUTO_REMOVIDO,
        texto=f"Produto retirado: {svc._parte(nome, codigo)}",
        sku_antes=codigo,
        nome_antes=nome,
        dados={
            "pedido": corpo,
            "quantidade": viva.get("quantidade"),
            "valor": viva.get("valor"),
            "situacao": sit,
            "observacao": linha,
            "total_antes": str(order.get("total")),
            "total_depois": str(depois.get("total")) if depois else None,
            "aviso": aviso,
        },
        idem_key=idem_key,
    )
    await _gravar(
        session,
        alteracao,
        numero=numero,
        acao="tirar",
        sku=codigo,
        usuario=str(usuario_id) if usuario_id else None,
    )
    if aviso:
        logger.warning("pedido_itens_valores_divergem", numero=numero, acao="tirar")
    await svc._esquecer_observacoes(int(p.bling_id))
    await _retrato_da_margem(session, numero, None, None)
    return alteracao, True, aviso
