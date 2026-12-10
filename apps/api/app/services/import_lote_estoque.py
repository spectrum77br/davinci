"""M-679 (Harry 09/12/2026): fechar o lote da Compras lança a Entrada no Estoque do DaVinci.

Pedido do dono: "todos os lotes fechados sobem o estoque automatico, inclusive eletro"; "Coloque
dentro do lote para qual estoque (tag) será direcionado os produtos"; "o estoque nao ira para o
bling, ira apenas para a tabela estoque". Substitui o push ao Bling (import_lote_bling_stock),
em TODO departamento, e só para lote com Tag (`import_lotes.tag`, migration 0599): nada
retroativo.

Para cada item com quantidade > 0 ainda sem marca (`bling_stock_pushed_at`):
- DESTINO = o número do item (o código sem a tag do fim — só tags de Cadastros › Tag de envio)
  na coluna da Tag do lote, como o Estoque › Produtos mostra: o código Simples, não excluído,
  daquele número cuja tag (a escrita no fim; sem ela, a Tag de envio do cadastro; mala/eletro
  sem tag, ".cd") é a do lote — `estoque_movimentacao.tag_do_codigo`, o porte do numeroLer da
  tela. Empate: o que traz a tag escrita, depois o ativo, depois A–Z. Coluna vazia ("—"): o
  código é criado pela cópia do Estoque (POST /api/erp-local/estoque/copiar: só a peça Simples,
  só no Estoque) a partir do código do item. Cópia recusada (código já usado ou excluído,
  fonte inativa ou fora do Estoque): não força — conta em erros. Código do item sem tag e sem
  Tag de envio: lança nele mesmo, sem cópia.
- ENTRADA pela rota do Estoque (POST /api/erp-local/estoque/entradas: a mesma função da tela
  Movimentação › Entrada), observação "Lote AG299", quem = quem fechou (o retomar automático
  vai como "compras"). Sem custo (a rota não recebe: o Estoque usa o custo médio), depósito o
  de sempre do Estoque.

POR QUE HTTP: o pedido falava em chamar a função "sem HTTP", mas o banco do Estoque só existe
nos serviços erp/erp_worker; a API e o worker do DaVinci chegam nele pela rede interna, como a
Devolução (services/devolucao_erp). Sem passar pelo navegador e sem exigir permissão do Estoque
de quem fechou (vai como administrador, como a Devolução).

SEM DOBRO: a chave de idempotência da Entrada é por lote + código do item (não pelo id da
linha): reabrir e fechar, dois fechamentos juntos, o retomar e uma queda entre a Entrada e a
marca repetem a MESMA chave, e o Estoque devolve a primeira resposta (ou recusa com
`idempotency_conflict` quando o pedido mudou: quantidade, nome do lote ou quem — a entrada já foi
feita; conta como lançada e NÃO lança a diferença). A cópia tem chave própria (`…:copiar`).
Commit por item: a marca nunca se perde no meio do lote.

Falha num item não desfaz o fechamento nem os já lançados: erro definitivo (o Estoque recusou)
vira `error` com o motivo; Estoque fora do ar fica pendente (status NULL, com o aviso) e o
`lote_estoque_retomar_tick` tenta de novo a cada 10 min.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import httpx
import structlog
from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.erp_local.numero import numero as numero_do_codigo
from app.models import ImportLote, ImportLoteItem, ImportProduct
from app.services.estoque_movimentacao import tag_do_codigo
from app.services.produto_tag_envio import tags_gravadas
from app.services.sku_tag_envio import tags_de_envio

logger = structlog.get_logger()

# Os testes ligam aqui o próprio app do ERP; em produção, a rede.
_TRANSPORTE_ERP: httpx.AsyncBaseTransport | None = None
TIMEOUT_ERP = 20
ATOR_PADRAO = "compras"
# A marca de "Estoque fora do ar" no item pendente (status NULL): o retomar tenta de novo.
AVISO_FORA = "Estoque fora do ar: tenta de novo sozinho."


class _RecusaError(Exception):
    """O Estoque recusou (4xx): definitivo para este item até alguém mexer."""

    def __init__(self, code: str, mensagem: str) -> None:
        super().__init__(mensagem)
        self.code = code
        self.mensagem = mensagem


class _ForaError(Exception):
    """O Estoque não respondeu (rede, 5xx): o item fica pendente."""


def ator(nome: str | None) -> str:
    """O "quem" da Entrada: o nome de quem fechou, só letras simples (vai num cabeçalho)."""
    texto = unicodedata.normalize("NFKD", str(nome or "")).encode("ascii", "ignore").decode()
    texto = re.sub(r"[^A-Za-z0-9 ._-]+", "", texto).strip()[:60]
    return texto or ATOR_PADRAO


def _erp(quem: str) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=get_settings().erp_interno_url,
        timeout=TIMEOUT_ERP,
        transport=_TRANSPORTE_ERP,
        headers={"X-ERP-Local": "1", "X-ERP-Role": "admin", "X-ERP-Actor": quem},
    )


async def _resposta(chamada) -> dict[str, Any]:
    try:
        r = await chamada
    except httpx.HTTPError as e:
        raise _ForaError(type(e).__name__) from None
    if r.status_code >= 500:
        raise _ForaError(f"HTTP {r.status_code}")
    try:
        dados = r.json()
    except ValueError:
        dados = {}
    if r.status_code >= 400:
        dados = dados if isinstance(dados, dict) else {}
        detalhe = dados.get("detail") if isinstance(dados.get("detail"), dict) else dados
        code = str(detalhe.get("code") or f"http_{r.status_code}")
        raise _RecusaError(code, str(detalhe.get("message") or detalhe.get("mensagem") or code))
    return dados if isinstance(dados, dict) else {}


async def _produtos(erp: httpx.AsyncClient, skus: list[str]) -> list[dict[str, Any]]:
    """Os produtos do Estoque com esses códigos (ativos e inativos; nunca os excluídos)."""
    dados = await _resposta(
        erp.get("/api/erp-local/estoque-consulta", params={"situacao": "todas", "sku": skus})
    )
    itens = dados.get("produtos") if isinstance(dados.get("produtos"), list) else None
    if itens is None:
        itens = dados.get("items") if isinstance(dados.get("items"), list) else []
    return [p for p in itens if isinstance(p, dict) and p.get("sku")]


def escolher_destino(
    sku: str,
    tag_lote: str,
    *,
    tags: list[str],
    gravadas: dict[str, str],
    categoria: str | None,
    produtos: list[dict[str, Any]],
) -> tuple[str, str | None]:
    """(acao, codigo): ("lancar", código) — lança nele; ("copiar", None) — a coluna da Tag do
    lote está vazia: copiar o código do item para a tag. Pura (os testes usam direto).
    `produtos` = as linhas do Estoque dos códigos candidatos (`candidatos`)."""
    tag_item, _escrita = tag_do_codigo(sku, categoria, tags, gravadas)
    if tag_item is None:
        return "lancar", sku  # sem tag no fim e sem Tag de envio: nele mesmo, sem cópia
    numero = numero_do_codigo(sku, tags)
    melhor: tuple[int, str] | None = None
    for p in produtos:
        codigo = str(p.get("sku") or "").strip()
        if not codigo or p.get("kit") or numero_do_codigo(codigo, tags) != numero:
            continue
        # Sem categoria no Estoque: a do item (o mesmo número; o .cd de mala/eletro).
        tag, escrita = tag_do_codigo(codigo, p.get("categoria") or categoria, tags, gravadas)
        if tag != tag_lote:
            continue
        peso = (2 if escrita else 0) + (1 if p.get("situacao", "active") == "active" else 0)
        if melhor is None or (-peso, codigo.lower()) < (-melhor[0], melhor[1].lower()):
            melhor = (peso, codigo)
    return ("lancar", melhor[1]) if melhor else ("copiar", None)


def candidatos(sku: str, tag_lote: str, tags: list[str]) -> list[str]:
    """Os códigos que podem estar na coluna da Tag do lote para o número do item: o número com a
    tag escrita e o número sem tag (Tag de envio do cadastro ou o .cd de mala/eletro), e o
    próprio código do item (a categoria dele, para saber se tem Tag de envio)."""
    numero = numero_do_codigo(sku, tags)
    return sorted({numero + tag_lote, numero, sku.strip()})


def chave(lote_id: UUID, sku: str) -> str:
    """A chave de idempotência da Entrada: lote + código do item (não o id da linha)."""
    return f"compras:lote:{lote_id}:{sku.strip().lower()}"[:120]


async def _lancar_item(
    erp: httpx.AsyncClient,
    lote: ImportLote,
    sku: str,
    quantidade: int,
    *,
    tags: list[str],
    gravadas: dict[str, str],
) -> str:
    """Lança a Entrada de UM item; devolve o código que recebeu. Recusa e queda sobem."""
    tag_lote = str(lote.tag or "").strip().lower()
    produtos = await _produtos(erp, candidatos(sku, tag_lote, tags))
    do_item = next((p for p in produtos if str(p.get("sku")).lower() == sku.lower()), None)
    categoria = (do_item or {}).get("categoria") or lote.categoria
    acao, destino = escolher_destino(
        sku, tag_lote, tags=tags, gravadas=gravadas, categoria=categoria, produtos=produtos
    )
    if acao == "copiar":
        if do_item and do_item.get("kit"):
            # "só a peça Simples": composto não é copiado.
            raise _RecusaError("kit", f"{sku} é composto (kit): não é copiado para {tag_lote}.")
        try:
            copia = await _resposta(
                erp.post(
                    "/api/erp-local/estoque/copiar",
                    headers={"Idempotency-Key": chave(lote.id, sku) + ":copiar"},
                    json={"sku": sku, "tag": tag_lote, "tags": list(tags)},
                )
            )
        except _RecusaError as e:
            raise _RecusaError(e.code, f"Cópia para {tag_lote} recusada: {e.mensagem}") from None
        destino = str(copia.get("codigo") or "").strip()
        if not destino:
            raise _RecusaError("copia_sem_codigo", "A cópia não devolveu o código novo.")
    try:
        await _resposta(
            erp.post(
                "/api/erp-local/estoque/entradas",
                headers={"Idempotency-Key": chave(lote.id, sku)},
                json={"sku": destino, "quantidade": quantidade, "observacao": f"Lote {lote.nome}"},
            )
        )
    except _RecusaError as e:
        if e.code != "idempotency_conflict":
            raise
        # A chave já foi usada: a entrada deste item já foi feita (com outra quantidade, nome do
        # lote ou quem). Conta como lançada e não lança a diferença.
        logger.warning("import_lote_estoque_ja_lancado", lote=lote.nome, sku=sku, destino=destino)
    return destino or sku


async def lancar_lote_no_estoque(lote_id: UUID | str, quem: str | None = None) -> dict[str, Any]:
    """Lança no Estoque os itens do lote fechado com Tag. Devolve
    `{ok, total, sent, skipped, errors, pendentes}` (total = itens com quantidade > 0)."""
    lote_id = UUID(str(lote_id))
    resumo = {"ok": True, "total": 0, "sent": 0, "skipped": 0, "errors": 0, "pendentes": 0}
    async with session_scope() as session:
        lote = await session.get(ImportLote, lote_id)
        if lote is None:
            return {"ok": False, "error": "lote_not_found"}
        if lote.fechamento is None or not lote.tag:
            return {"ok": True, "pulado": "aberto" if lote.fechamento is None else "sem_tag"}
        itens = (
            await session.execute(
                select(ImportLoteItem, ImportProduct)
                .join(ImportProduct, ImportProduct.id == ImportLoteItem.product_id)
                .where(ImportLoteItem.lote_id == lote_id, ImportLoteItem.quantidade > 0)
                .order_by(ImportProduct.sku)
            )
        ).all()
        resumo["total"] = len(itens)
        if not itens:
            return resumo
        tags = await tags_de_envio(session)
        gravadas = await tags_gravadas(session)
        async with _erp(ator(quem)) as erp:
            for item, produto in itens:
                if item.bling_stock_pushed_at is not None:
                    resumo["sent"] += 1
                    continue
                sku = str(produto.sku or "").strip()
                try:
                    destino = await _lancar_item(
                        erp, lote, sku, int(item.quantidade), tags=tags, gravadas=gravadas
                    )
                except _ForaError as e:
                    item.bling_stock_status = None
                    item.bling_stock_error = AVISO_FORA
                    resumo["pendentes"] += 1
                    resumo["ok"] = False
                    logger.warning("import_lote_estoque_fora", lote=lote.nome, sku=sku, erro=str(e))
                except _RecusaError as e:
                    item.bling_stock_status = "error"
                    item.bling_stock_error = e.mensagem[:1000]
                    resumo["errors"] += 1
                    resumo["ok"] = False
                    logger.warning(
                        "import_lote_estoque_recusa", lote=lote.nome, sku=sku, code=e.code
                    )
                else:
                    item.bling_stock_status = "sent"
                    item.bling_stock_error = None
                    item.bling_stock_pushed_at = datetime.now(UTC)
                    resumo["sent"] += 1
                    logger.info(
                        "import_lote_estoque_lancado",
                        lote=lote.nome,
                        sku=sku,
                        destino=destino,
                        qtd=int(item.quantidade),
                    )
                # Commit POR ITEM: a entrada já foi feita; a marca não pode se perder.
                await session.commit()
    logger.info("import_lote_estoque_fim", lote_id=str(lote_id), **resumo)
    return resumo


async def lancar_lote_no_estoque_job(ctx: dict, lote_id: str, quem: str | None = None) -> dict:
    """ARQ (fila UI): o fechamento do lote (PATCH /lotes/{id})."""
    return await lancar_lote_no_estoque(lote_id, quem)


async def retomar_pendentes() -> list[str]:
    """Os lotes fechados com Tag que têm item com quantidade > 0 ainda pendente (sem marca e sem
    erro: o job caiu ou o Estoque estava fora do ar): lança de novo, como "compras". Devolve os
    nomes. A chave de idempotência garante que nada sai em dobro."""
    async with session_scope() as session:
        lotes = (
            await session.execute(
                select(ImportLote.id, ImportLote.nome)
                .where(
                    ImportLote.fechamento.is_not(None),
                    ImportLote.tag.is_not(None),
                    ImportLote.id.in_(
                        select(ImportLoteItem.lote_id).where(
                            ImportLoteItem.quantidade > 0,
                            ImportLoteItem.bling_stock_pushed_at.is_(None),
                            ImportLoteItem.bling_stock_status.is_(None),
                        )
                    ),
                )
                .order_by(ImportLote.nome)
            )
        ).all()
    feitos = []
    for lote_id, nome in lotes:
        await lancar_lote_no_estoque(lote_id, None)
        feitos.append(nome)
    return feitos
