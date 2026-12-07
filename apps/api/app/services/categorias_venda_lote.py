"""Excluir várias categorias de venda de uma vez (M-579, Harry 06/12/2026).

Pedido do dono: Cadastros › Categoria de venda "igual foi feito na tabela de estoque" (regra 18):
sem a coluna Ações, caixinha por linha e a lixeira que exclui "vários de uma vez", com a peça comum
da M-550 (apps/web/composables/useSelecaoLote.ts; o contrato em services/excluir_varios.py). A
categoria em uso só sai transferindo os produtos (isso mexe em margem e frete): o lote vai com UM
destino, escolhido na janela.

A exclusão de UMA categoria de hoje (o DELETE /categorias-venda/{id} da lixeira, M-90/M-91) é
`excluir_uma`, chamada pelos dois lados: a rota de um item e o lote. Nada de regra nova: as MESMAS
travas e o mesmo uso de services/categorias_venda.py (`bloqueio_exclusao`, `contar_uso`,
`destinos`, `excluir` com `pela_lixeira`), e o Custo total das contas do centro recalculado depois
de cada uma, como hoje.

A rota de lote (POST /api/produto-cadastros/categorias-venda/excluir-varios, só administrador, a
mesma permissão do DELETE) recebe o `LoteVendaIn` (o `LoteIn` da peça + `destino_id`; null = "Não
transferir") e responde no contrato da peça:

- "só conferir" (`so_conferir`, a janela; nunca apaga): por id, o centro de custo e o uso contado
  como a exclusão de hoje (`texto`: "sem uso", "1 produto", "3 produtos e 1 conta" — produtos da
  tela Vendas, ativos e inativos, e contas que apontam direto para ela), os avisos de hoje e para
  onde dá para transferir (as outras ATIVAS do mesmo centro). A que hoje é barrada (subsegmentos,
  em uso sem nenhuma outra ativa no centro, posições antigas repetidas) volta recusada com a frase
  de hoje;
- exclusão, cada id sozinho (sai inteiro ou não sai; a recusa de um não para os outros):
  * sem uso: sai (com a confirmação de hoje, que só vale se a janela mostrou o detalhe dela —
    a que a janela não conseguiu conferir é recusada; o destino não vale para ela: os produtos da
    tela Produtos e o que o Estoque guarda dela ficam sem categoria, como hoje);
  * em uso + destino: transfere como hoje e sai — destino de outro centro, inativo, inexistente ou
    ela mesma: recusada com a frase de hoje ("Escolha outra categoria de venda ativa de …");
  * em uso + "Não transferir": recusada, "em uso: N produtos";
  * destino que também está entre os marcados: as em uso são recusadas e nada é transferido;
  * a janela e a exclusão usam o MESMO número (`texto_uso`): se o uso mudou desde a janela, a
    categoria é recusada e continua marcada; a em uso só transfere se a janela mostrou o uso dela
    (os `confirmados`/`vistos` da peça) — nunca por padrão;
- a resposta: {"excluidos", "recusados", "notas"} e, quando houve transferência, `mensagem` com
  quantos produtos foram e para onde ("1 produto foi para teste E.").

Histórico: o mesmo da exclusão de hoje (o gatilho do banco marca cada transação da pessoa; o "só
conferir" não grava nada e não deixa evento).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Segment
from app.services import categorias_venda as cv
from app.services import centros_custo
from app.services.excluir_varios import LoteIn, id_uuid, responder_lote
from app.services.pricing.custo_total import recalcular_contas_da_raiz


class LoteVendaIn(LoteIn):
    """O corpo do lote: os ids marcados e o destino dos produtos das em uso (null = "Não
    transferir")."""

    destino_id: UUID | None = None


def _qtd(n: int, um: str, varios: str) -> str:
    return f"1 {um}" if n == 1 else f"{n:,} {varios}".replace(",", ".")


def texto_uso(uso: cv.Uso) -> str:
    """O uso curto, o MESMO na janela e na exclusão: "sem uso", "1 produto", "3 produtos e 1
    conta" (produtos da tela Vendas e contas que apontam direto para ela — o que a exclusão de hoje
    confere)."""
    partes: list[str] = []
    if uso.produtos:
        partes.append(_qtd(uso.produtos, "produto", "produtos"))
    if uso.contas:
        partes.append(_qtd(uso.contas, "conta", "contas"))
    return " e ".join(partes) if partes else "sem uso"


def _recusa(code: str, mensagem: str, **extra: object) -> HTTPException:
    return HTTPException(
        status.HTTP_409_CONFLICT, detail={"code": code, "mensagem": mensagem, **extra}
    )


async def categoria(session: AsyncSession, venda_id: UUID) -> tuple[Segment, Segment]:
    """A categoria de venda (segmento filho de uma raiz) e o centro dela; 404 se não for."""
    seg = await session.get(Segment, venda_id)
    raiz = await cv.raiz_de(session, seg) if seg is not None else None
    if seg is None or raiz is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail={
                "code": "categoria_venda_nao_encontrada",
                "mensagem": "Categoria de venda não encontrada.",
            },
        )
    return seg, raiz


async def categoria_de_agora(session: AsyncSession, venda_id: UUID) -> tuple[Segment, Segment]:
    """A categoria e o centro lidos de novo do banco, já com o centro travado (a mesma trava da
    exclusão de hoje). O lote roda um item depois do outro na MESMA sessão, que não expira no
    commit (app/db.py): sem reler, a posição, o "ativa" e a margem mínima das categorias do centro
    seriam as do começo do lote — se outra pessoa excluiu ou (des)ativou uma categoria do mesmo
    centro no meio do lote, as colunas de margem/frete das contas andariam erradas. O DELETE de
    hoje (um pedido por categoria) sempre lê do banco."""
    _seg, raiz = await categoria(session, venda_id)
    await cv.travar_centro(session, raiz.id)
    await session.execute(
        select(Segment)
        .where(or_(Segment.id == raiz.id, Segment.parent_id == raiz.id))
        .execution_options(populate_existing=True)
    )
    # Saiu do banco enquanto o lote andava: "não encontrada", como o DELETE de hoje.
    if await session.get(Segment, venda_id, populate_existing=True) is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail={
                "code": "categoria_venda_nao_encontrada",
                "mensagem": "Categoria de venda não encontrada.",
            },
        )
    return await categoria(session, venda_id)


async def excluir_uma(
    session: AsyncSession, venda_id: UUID, destino_id: UUID | None
) -> Segment | None:
    """A exclusão de UMA categoria de hoje (a lixeira de Cadastros, M-90/M-91), sem commit: as
    travas e o uso de `cv.excluir` (com `pela_lixeira`), a transferência para o destino e o Custo
    total das contas do centro recalculado com as margens que ficaram. Devolve o destino (None =
    sem transferência)."""
    seg, raiz = await categoria(session, venda_id)
    destino = await cv.excluir(session, seg, raiz, destino_id, pela_lixeira=True)
    # M-86: a coluna "marg" dela sai da aba Contas; o Custo total é recalculado com as margens
    # que ficaram (já nas posições novas).
    await recalcular_contas_da_raiz(session, raiz.id)
    return destino


async def _nome_do_centro(session: AsyncSession, raiz: Segment) -> str:
    return (await centros_custo.nomes_por_raiz(session)).get(raiz.id) or raiz.name


def _uuids(ids: Iterable[str]) -> list[UUID]:
    """Os ids que são UUID (o resto não é categoria nenhuma)."""
    uuids: list[UUID] = []
    for i in ids:
        try:
            uuids.append(UUID(str(i).strip()))
        except (ValueError, TypeError):
            continue
    return uuids


async def nomes(session: AsyncSession, ids: Iterable[str]) -> dict[str, str]:
    """{id: "Celular › regular"} dos ids que são categorias de venda (o nome das recusas)."""
    uuids = _uuids(ids)
    if not uuids:
        return {}
    segs = list((await session.execute(select(Segment).where(Segment.id.in_(uuids)))).scalars())
    pais = {s.parent_id for s in segs if s.parent_id is not None}
    raizes = {
        r.id: r
        for r in (await session.execute(select(Segment).where(Segment.id.in_(pais)))).scalars()
        if r.parent_id is None
    }
    centros = await centros_custo.nomes_por_raiz(session)
    saida: dict[str, str] = {}
    for s in segs:
        raiz = raizes.get(s.parent_id) if s.parent_id is not None else None
        if raiz is not None:
            saida[str(s.id)] = f"{centros.get(raiz.id) or raiz.name} › {s.name}"
    return saida


async def conferir(session: AsyncSession, venda_id: UUID) -> dict[str, Any]:
    """O detalhe de uma categoria para a janela (só lê): o centro, o uso contado como a exclusão
    de hoje, os avisos de hoje e as outras ativas do centro. A que hoje é barrada levanta a recusa
    de hoje (a janela mostra o motivo)."""
    seg, raiz = await categoria(session, venda_id)
    uso, bloqueio = await cv.bloqueio_exclusao(session, seg, raiz, pela_lixeira=True)
    if bloqueio is not None:
        raise cv.recusa(bloqueio)
    sobem, contas_centro = await cv.previa_colunas(session, seg, raiz)
    destinos = await cv.destinos(session, seg, raiz) if uso.em_uso else []
    return {
        "texto": texto_uso(uso),
        "centro_custo": await _nome_do_centro(session, raiz),
        "centro_id": str(raiz.id),
        "em_uso": uso.em_uso,
        "produtos": uso.produtos,
        "contas": uso.contas,
        "produtos_tela_produtos": uso.produtos_cadastro,
        # O quadro vermelho de hoje (em uso) e os avisos da confirmação de hoje (nome reservado,
        # produtos da tela Produtos que ficam sem categoria).
        "mensagem": cv.mensagem_em_uso(seg, raiz, uso) if uso.em_uso else None,
        "avisos": cv.avisos_exclusao(seg, uso),
        # M-91: as que andam uma posição na aba Contas e em quantas contas a margem/frete dela
        # somem (a confirmação de hoje da do meio).
        "sobem": sobem,
        "contas_centro": contas_centro,
        "destinos": [{"id": str(s.id), "nome": s.name} for s in destinos],
    }


async def excluir_varias(session: AsyncSession, body: LoteVendaIn) -> dict[str, Any]:
    """O lote da tela (ver o topo): cada id pelas conferências da exclusão de hoje."""
    destino_id = body.destino_id
    # O destino também marcado (comparado como UUID: o mesmo id em maiúsculas ou com espaços é a
    # mesma categoria).
    destino_marcado = destino_id is not None and destino_id in _uuids(body.ids_texto())
    # id → (nome do destino, produtos, contas) das que transferiram; a frase do fim só conta as
    # que saíram de verdade (o commit do item é da peça).
    transferidas: dict[str, tuple[str, int, int]] = {}

    async def conferir_um(id_: str) -> dict[str, Any]:
        return await conferir(session, id_uuid(id_))

    async def fazer_um(id_: str) -> None:
        # Relida do banco com o centro travado: a posição de AGORA (ver categoria_de_agora).
        seg, raiz = await categoria_de_agora(session, id_uuid(id_))
        # As travas de hoje primeiro (trava o centro e conta o uso): a barrada volta com a frase
        # de hoje (subsegmentos, em uso sem outra ativa no centro, posições repetidas).
        uso, bloqueio = await cv.bloqueio_exclusao(session, seg, raiz, pela_lixeira=True)
        if bloqueio is not None:
            raise cv.recusa(bloqueio)
        agora = texto_uso(uso)
        if body.confirmado(id_) and not body.confirmado(id_, detalhe=agora):
            raise _recusa(
                "categoria_venda_uso_mudou",
                f"O uso mudou desde a conferência (agora: {agora}). Abra a janela de novo.",
            )
        if not uso.em_uso:
            if not body.confirmado(id_):
                # A confirmação de hoje da lixeira (os avisos e, na do meio, as colunas que andam e
                # a margem/frete que somem) só vale para a que a janela mostrou: a que a janela
                # não conseguiu conferir não sai.
                raise _recusa(
                    "categoria_venda_sem_conferencia",
                    "Confira antes de excluir: abra a janela de novo.",
                )
            await excluir_uma(session, seg.id, None)
            return
        if destino_id is None:
            raise _recusa(
                "categoria_venda_em_uso",
                f"em uso: {agora}",
                produtos=uso.produtos,
                contas=uso.contas,
            )
        if destino_marcado:
            raise _recusa(
                "categoria_venda_destino_marcado",
                "O destino escolhido também está marcado para sair: nada foi transferido.",
            )
        if not body.confirmado(id_, detalhe=agora):
            # A transferência mexe em margem e frete: só com o uso que a janela mostrou.
            raise _recusa(
                "categoria_venda_sem_conferencia",
                "Confira o uso antes de transferir: abra a janela de novo.",
            )
        destino = await excluir_uma(session, seg.id, destino_id)
        if destino is not None:
            transferidas[id_] = (destino.name, uso.produtos, uso.contas)

    resposta = await responder_lote(
        body,
        fazer_um=fazer_um,
        conferir_um=conferir_um,
        sessao=session,
        nomes=lambda ids: nomes(session, ids),
    )
    if body.so_conferir:
        return resposta
    saiu = [transferidas[i] for i in resposta.get("excluidos", []) if i in transferidas]
    if saiu:
        para = saiu[0][0]
        produtos = sum(p for _n, p, _c in saiu)
        contas = sum(c for _n, _p, c in saiu)
        partes = []
        if produtos:
            partes.append(_qtd(produtos, "produto", "produtos"))
        if contas:
            partes.append(_qtd(contas, "conta", "contas"))
        verbo = "foi" if produtos + contas == 1 else "foram"
        resposta["mensagem"] = f"{' e '.join(partes)} {verbo} para {para}."
    return resposta
