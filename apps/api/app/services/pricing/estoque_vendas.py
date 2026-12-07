"""Coluna Estoque da tela Vendas (M-548, pedido do dono, 06/12/2026): o mesmo Disponível do
Estoque › Produtos.

Antes a coluna lia `products.stock` do Postgres (GET /api/pricing/stock-map,
services/pricing/estoque_linha.py), uma cópia que só muda com os avisos estoque.alteracao e que
parou de acompanhar o ERP em 03/12 (z2832 mostrava 0 com 1 peça no Estoque). O /stock-map e a
Importação continuam como estavam; só a Vendas lê daqui (GET /api/pricing/estoque-vendas).

Regras:
  * O número de cada código é o Disponível do ERP (Físico − Reservado dos depósitos que contam
    no total; erp_local/core.available_total), o mesmo da coluna Estoque da lista Produtos, lido
    de GET /api/erp-local/estoque-consulta numa leitura só para a aba inteira (nunca uma por
    código). Kit: o Disponível do kit (a peça com menos). Negativo (reserva da M-540) entra como
    está. Só produtos e kits ativos (é o que a rota devolve).
  * Cada peça da linha (vírgula = cores) soma os códigos do mesmo NÚMERO: o código sem a tag de
    envio de Cadastros › Produtos (erp_local/numero.py, a mesma ligação de
    produto_regras.sku_base, do interruptor Vendas e do painel do produto). a001 soma a001.cd,
    .ci, .pi, .ra, .sa, .sp e as outras tags cadastradas. Tamanho, voltagem ou kit depois do
    ponto não é tag: b001 não soma b001.12; uaf001m1.110 não soma uaf001m1.220. O kit nunca entra
    no grupo do produto simples, mesmo com o mesmo número (product-number.js).
  * A linha é a soma das peças; cada código entra uma vez (fica na 1ª peça que o trouxe).
  * Saldo que o ERP não sabe (None) deixa a linha sem número ("—"), como o Total do painel.
  * `conjunto`: a linha tem partes e todas são kit — a compra é pelos avulsos e a Reposição
    fica "—" (a mesma regra do /stock-map).
  * ERP sem resposta: ErpForaError (a rota devolve 503 e a tela mostra "—"; nunca número velho).
Nada é gravado.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from app.erp_local.numero import numero as numero_do_codigo
from app.services import estoque_movimentacao as mov
from app.services.pricing.estoque_linha import pecas_da_linha

ROTA_ERP = "/api/erp-local/estoque-consulta"
_SEPARADOR_KIT = "+"


@dataclass(frozen=True)
class CodigoDoEstoque:
    """Um código do Estoque › Produtos com o Disponível dele (None = o ERP não sabe)."""

    sku: str
    kit: bool
    disponivel: Decimal | None


@dataclass
class IndiceDoEstoque:
    """`por_codigo`: código em minúsculas → código; `por_numero`: (kit, número) → códigos do
    número, em ordem de código; `tags`: as tags de envio, a mais longa primeiro."""

    tags: tuple[str, ...] = ()
    por_codigo: dict[str, CodigoDoEstoque] = field(default_factory=dict)
    por_numero: dict[tuple[bool, str], list[CodigoDoEstoque]] = field(default_factory=dict)


def _tags_em_ordem(tags: Sequence[str]) -> tuple[str, ...]:
    """Como erp_local/numero.tags_da_lista: minúsculas, sem vazias nem "+", a mais longa
    primeiro."""
    limpas = {(t or "").strip().lower() for t in tags}
    validas = (t for t in limpas if t and _SEPARADOR_KIT not in t)
    return tuple(sorted(validas, key=lambda t: (-len(t), t)))


def montar_indice(produtos: Iterable[Mapping[str, Any]], tags: Sequence[str]) -> IndiceDoEstoque:
    """Índice a partir dos produtos da rota do ERP ({"sku", "kit", "disponivel"}).

    ErpForaError quando um Disponível não é número (a resposta não dá para ler)."""
    indice = IndiceDoEstoque(tags=_tags_em_ordem(tags))
    for p in produtos:
        sku = str(p.get("sku") or "").strip()
        chave = sku.lower()
        if not chave or chave in indice.por_codigo:
            continue
        saldo = p.get("disponivel")
        codigo = CodigoDoEstoque(
            sku=sku,
            kit=bool(p.get("kit")),
            disponivel=None if saldo is None else mov._dec(saldo),
        )
        indice.por_codigo[chave] = codigo
        numero = numero_do_codigo(chave, indice.tags)
        indice.por_numero.setdefault((codigo.kit, numero), []).append(codigo)
    for codigos in indice.por_numero.values():
        codigos.sort(key=lambda c: c.sku.lower())
    return indice


def codigos_da_peca(indice: IndiceDoEstoque, peca: str) -> list[CodigoDoEstoque]:
    """Os códigos do número da peça. O código da peça no Estoque decide se é o grupo do kit ou
    do simples; sem ele, o "+" decide (e, sem nada no grupo, tenta o outro)."""
    chave = (peca or "").strip().lower()
    if not chave:
        return []
    numero = numero_do_codigo(chave, indice.tags)
    exato = indice.por_codigo.get(chave)
    if exato is not None:
        ordem: tuple[bool, ...] = (exato.kit,)
    else:
        kit = _SEPARADOR_KIT in chave
        ordem = (kit, not kit)
    for kit in ordem:
        grupo = indice.por_numero.get((kit, numero))
        if grupo:
            return grupo
    return []


def _numero(valor: Decimal | None) -> int | float | None:
    return None if valor is None else mov._num(valor)


def estoque_da_linha(indice: IndiceDoEstoque, sku_linha: str | None) -> dict[str, Any]:
    """{"total", "partes": [{"sku", "estoque", "peca"}], "conjunto"} de uma linha da Vendas —
    o mesmo formato do /stock-map?detalhe=1. `total` None = algum saldo desconhecido ("—")."""
    partes: dict[str, tuple[CodigoDoEstoque, str]] = {}
    for peca in pecas_da_linha(sku_linha):
        for codigo in codigos_da_peca(indice, peca):
            partes.setdefault(codigo.sku.lower(), (codigo, peca))
    lista = list(partes.values())
    if any(c.disponivel is None for c, _ in lista):
        total = None
    else:
        total = _numero(sum((c.disponivel or Decimal(0) for c, _ in lista), Decimal(0)))
    return {
        "total": total,
        "partes": [
            {"sku": c.sku, "estoque": _numero(c.disponivel), "peca": peca} for c, peca in lista
        ],
        "conjunto": bool(lista) and all(c.kit for c, _ in lista),
    }


async def ler_indice(tags: Sequence[str]) -> IndiceDoEstoque:
    """Uma leitura do Estoque › Produtos no ERP (rede interna, só leitura) para a aba inteira.
    ErpForaError: o ERP não respondeu ou respondeu algo que não dá para ler."""
    dados = await mov.ler_erp(ROTA_ERP, {})
    produtos = dados.get("produtos")
    if not isinstance(produtos, list) or not all(
        isinstance(p, dict) and isinstance(p.get("sku"), str) for p in produtos
    ):
        raise mov.ErpForaError
    return montar_indice(produtos, tags)
