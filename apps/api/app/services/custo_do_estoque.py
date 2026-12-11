"""O custo carimbado no pedido (Margem, Conciliação) segue o Custo do Estoque › Produtos.

Marco (11/12/2026), depois de ligar o Custo do Estoque à Compras: "já arruma em margem e
conciliação então também, para quando atualizar, atualizar lá também".

Antes: o custo de cada item do pedido (`bling_orders.preco_custo`, o que a Margem e a Conciliação
leem) era só o do Bling (`products.bling_cost_price`, relido do Bling na entrada do pedido). O
Custo mudado no Estoque nunca chegava: o Bling só é consultado.

Agora, na hora de carimbar:
- produto SIMPLES: o Custo do cadastro do Estoque, pelo código exato (o CSV de produtos do ERP, a
  mesma leitura da Vendas e da Compras);
- KIT: a soma das peças (a composição de `bling_kit_components`), cada uma pelo Custo dela no
  Estoque. NÃO o custo guardado no próprio kit lá: é um número à parte, que não acompanha as
  peças (em 11/12, 506 kits com ele diferente da soma; a soma é igual ao custo do Bling em todos
  os 1.574 kits com composição);
- código que o Estoque não traz, kit sem composição ou com peça sem custo lá, ou cadastro não
  lido: fica o custo do Bling, como antes.

Vale para o pedido que entra e para a troca de item (services/pedido_alteracoes). O pedido já
carimbado fica com o custo do dia da venda, como sempre foi.

O CÓDIGO SEM O ARMAZÉM (11/12/2026, à tarde). Desde 10/12 os anúncios mandam o código só com o
número (dg113+a001, sem .pi): o Bling não acha esse produto ("Produto não cadastrado") e a cópia
dos produtos também não, então o pedido entrava SEM custo (81 de 93 itens assim em 10 e 11/12 —
os 19 pedidos que o Marco trouxe, todos). O que o código exato não resolve vai pelo NÚMERO: o
código sem a tag de envio de cada peça (erp_local/numero, as tags de Cadastros › Tag de envio).
No Estoque o produto é um por número e o custo é dele; o kit sai do CSV já com a soma das peças
(erp_local/custo_kit). Número cujos códigos tragam custos diferentes fica sem resolver.
E os pedidos que já entraram sem custo são preenchidos pelo mesmo caminho na rodada que já
preenchia o custo que faltava (product_cost_sync.run_restamp_order_costs).

Simulado em produção (11/12, só leitura): nos 463 itens de pedidos de três dias, nenhum carimbo
muda; nos produtos, mudam só os três simples com o custo mexido no Estoque e o kit de um deles.
"""

from __future__ import annotations

import asyncio
import time
from collections import defaultdict
from collections.abc import Iterable
from decimal import Decimal

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.erp_local.numero import numero as numero_do_codigo
from app.models import Product
from app.models.bling_kit_component import BlingKitComponent
from app.services import sku_tag_envio

logger = structlog.get_logger()

# O cadastro lido vale cinco minutos (a Vendas também se acerta de 5 em 5); a leitura que falhou,
# meio minuto, para o pedido que entra não esperar o ERP a cada item.
VALIDADE_S = 300.0
VALIDADE_DA_FALHA_S = 30.0
TIMEOUT_S = 15.0
_TETO = Decimal("10000000")

# (validade, simples por código, todos os custos por código — simples e kits) da última leitura.
_cache: tuple[float, dict[str, Decimal] | None, dict[str, Decimal]] | None = None
_trava = asyncio.Lock()


# {código minúsculo: nome} dos produtos não excluídos, da mesma leitura (nomes_dos_codigos).
_nomes: dict[str, str] = {}


def limpar_cache() -> None:
    global _cache, _nomes
    _cache = None
    _nomes = {}


def simples_do_cadastro(cadastro: Iterable | None) -> dict[str, Decimal] | None:
    """{código minúsculo: Custo} dos produtos simples não excluídos do cadastro do ERP que têm
    custo. None = cadastro não lido."""
    if cadastro is None:
        return None
    custos: dict[str, Decimal] = {}
    for p in cadastro:
        chave = str(p.sku or "").strip().lower()
        custo = getattr(p, "custo", None)
        if not chave or p.tipo != "simple" or p.excluido or custo is None:
            continue
        valor = Decimal(custo)
        if Decimal(0) <= valor < _TETO:
            custos.setdefault(chave, valor)
    return custos


async def _ler_cadastro() -> list | None:
    from app.services.pricing import linhas_do_cadastro_leitura as leitura

    try:
        texto = await asyncio.wait_for(leitura.buscar_produtos_do_erp(), TIMEOUT_S)
        return leitura.ler_produtos_csv(texto)
    except Exception as e:  # noqa: BLE001 — sem o cadastro: o custo fica o do Bling
        logger.warning("custo_do_estoque_leitura_falhou", err=type(e).__name__, msg=str(e)[:200])
        return None


def todos_do_cadastro(cadastro: Iterable | None) -> dict[str, Decimal]:
    """{código minúsculo: Custo} de todo produto não excluído do cadastro que tem custo, simples
    ou kit (o do kit já é a soma das peças, erp_local/custo_kit). Para a procura pelo número."""
    custos: dict[str, Decimal] = {}
    for p in cadastro or ():
        chave = str(p.sku or "").strip().lower()
        custo = getattr(p, "custo", None)
        if not chave or p.tipo not in ("simple", "kit") or p.excluido or custo is None:
            continue
        valor = Decimal(custo)
        if Decimal(0) <= valor < _TETO:
            custos.setdefault(chave, valor)
    return custos


def por_numero(todos: dict[str, Decimal], tags: Iterable[str]) -> dict[str, Decimal]:
    """{número: Custo}: o código sem a tag de envio de cada peça (dg113.pi+a001 → dg113+a001).
    `tags`: as de Cadastros › Tag de envio, a mais longa primeiro. Número cujos códigos trazem
    custos diferentes fica de fora (não há como saber qual vale)."""
    tags = tuple(tags)
    custos: dict[str, Decimal] = {}
    divergentes: set[str] = set()
    for codigo, custo in todos.items():
        numero = numero_do_codigo(codigo, tags)
        if numero in divergentes:
            continue
        if numero in custos and custos[numero] != custo:
            divergentes.add(numero)
            del custos[numero]
            continue
        custos[numero] = custo
    return custos


async def _lido() -> tuple[dict[str, Decimal] | None, dict[str, Decimal]]:
    """(simples, todos) do cadastro, com a validade acima. simples None = não deu para ler."""
    global _cache
    agora = time.monotonic()
    if _cache is not None and agora < _cache[0]:
        return _cache[1], _cache[2]
    async with _trava:
        agora = time.monotonic()
        if _cache is not None and agora < _cache[0]:
            return _cache[1], _cache[2]
        cadastro = await _ler_cadastro()
        global _nomes
        _nomes = nomes_do_cadastro(cadastro)
        simples = simples_do_cadastro(cadastro)
        validade = VALIDADE_S if simples is not None else VALIDADE_DA_FALHA_S
        _cache = (time.monotonic() + validade, simples, todos_do_cadastro(cadastro))
        return _cache[1], _cache[2]


def nomes_do_cadastro(cadastro: Iterable | None) -> dict[str, str]:
    """{código minúsculo: nome} de todo produto não excluído do cadastro do ERP que tem nome."""
    nomes: dict[str, str] = {}
    for p in cadastro or ():
        chave = str(p.sku or "").strip().lower()
        nome = str(getattr(p, "nome", "") or "").strip()
        if chave and nome and not p.excluido:
            nomes.setdefault(chave, nome)
    return nomes


def nomes_por_numero(nomes: dict[str, str], tags: Iterable[str]) -> dict[str, str]:
    """{número: nome}, como `por_numero` faz com o custo: o número cujos códigos trazem nomes
    diferentes fica de fora (não há como saber qual vale)."""
    tags = tuple(tags)
    saida: dict[str, str] = {}
    divergentes: set[str] = set()
    for codigo, nome in nomes.items():
        numero = numero_do_codigo(codigo, tags)
        if numero in divergentes:
            continue
        if numero in saida and saida[numero] != nome:
            divergentes.add(numero)
            del saida[numero]
            continue
        saida[numero] = nome
    return saida


async def nomes_dos_codigos(session: AsyncSession, skus: Iterable[str]) -> dict[str, str]:
    """{código, como veio: nome do produto no Estoque} — 11/12/2026 (Marco: "até os nomes do
    produto aqui [na Margem] deveria usar os de estoque"). Pelo código exato; o que sobrar, pelo
    número (o código sem a tag de envio de cada peça: o item do pedido ainda traz o armazém e o
    cadastro do Estoque não). Quem não está aqui fica com o nome que o pedido trouxe. Nunca
    levanta: a tela abre de qualquer jeito."""
    pedidos = {s for s in skus if s and str(s).strip()}
    if not pedidos:
        return {}
    try:
        await _lido()
        nomes = _nomes
        if not nomes:
            return {}
        saida: dict[str, str] = {}
        resto: set[str] = set()
        for sku in pedidos:
            nome = nomes.get(str(sku).strip().lower())
            if nome:
                saida[sku] = nome
            else:
                resto.add(sku)
        if resto:
            tags = await sku_tag_envio.tags_de_envio(session)
            numeros = nomes_por_numero(nomes, tags)
            for sku in resto:
                nome = numeros.get(numero_do_codigo(sku, tags))
                if nome:
                    saida[sku] = nome
        return saida
    except Exception as e:  # noqa: BLE001 — sem o nome do Estoque: fica o do pedido
        logger.warning("nome_do_estoque_falhou", err=type(e).__name__, msg=str(e)[:200])
        return {}


async def custos_dos_simples() -> dict[str, Decimal] | None:
    """O Custo do Estoque de cada produto simples, com a validade acima. None = não deu para ler."""
    return (await _lido())[0]


def custo_do_kit(
    pecas: Iterable[tuple[str | None, Decimal]], simples: dict[str, Decimal]
) -> Decimal | None:
    """A soma das peças (código, quantidade) pelo Custo de cada uma no Estoque. None quando não
    há peça ou alguma não tem custo lá: aí fica o custo do Bling."""
    total = Decimal(0)
    alguma = False
    for sku, quantidade in pecas:
        custo = simples.get(str(sku or "").strip().lower())
        if custo is None:
            return None
        total += custo * Decimal(quantidade)
        alguma = True
    return total if alguma and Decimal(0) <= total < _TETO else None


async def custos_dos_codigos(session: AsyncSession, skus: Iterable[str]) -> dict[str, Decimal]:
    """{código, como veio: custo pelo Estoque} dos códigos que o Estoque resolve (simples pelo
    custo dele; kit pela soma das peças; o que sobrar, pelo número — o código sem o armazém).
    Quem não está aqui fica com o custo do Bling. Nunca levanta: o pedido entra de qualquer
    jeito."""
    pedidos = {s for s in skus if s and str(s).strip()}
    if not pedidos:
        return {}
    try:
        simples = await custos_dos_simples()
        if not simples:
            return {}
        saida: dict[str, Decimal] = {}
        resto: set[str] = set()
        for sku in pedidos:
            custo = simples.get(str(sku).strip().lower())
            if custo is not None:
                saida[sku] = custo
            else:
                resto.add(sku)
        if resto:
            saida.update(await _custos_dos_kits(session, resto, simples))
            resto -= set(saida)
        if resto:
            saida.update(await _custos_pelo_numero(session, resto))
        return saida
    except Exception as e:  # noqa: BLE001 — sem o custo do Estoque: fica o do Bling
        logger.warning("custo_do_estoque_falhou", err=type(e).__name__, msg=str(e)[:200])
        return {}


async def _custos_pelo_numero(session: AsyncSession, skus: set[str]) -> dict[str, Decimal]:
    """O que o código exato não resolveu, pelo número (o código sem a tag de envio de cada peça):
    o pedido do anúncio que manda só o número."""
    todos = (await _lido())[1]
    if not todos:
        return {}
    tags = await sku_tag_envio.tags_de_envio(session)
    numeros = por_numero(todos, tags)
    saida: dict[str, Decimal] = {}
    for sku in skus:
        custo = numeros.get(numero_do_codigo(sku, tags))
        if custo is not None:
            saida[sku] = custo
    return saida


async def _custos_dos_kits(
    session: AsyncSession, skus: set[str], simples: dict[str, Decimal]
) -> dict[str, Decimal]:
    kits = (
        await session.execute(
            select(Product.sku, Product.bling_product_id).where(
                Product.sku.in_(skus), Product.bling_product_id.is_not(None)
            )
        )
    ).all()
    id_do_kit: dict[str, int] = {}
    for sku, bling_id in kits:
        id_do_kit.setdefault(sku, int(bling_id))
    if not id_do_kit:
        return {}
    linhas = (
        await session.execute(
            select(
                BlingKitComponent.kit_bling_product_id,
                BlingKitComponent.component_bling_product_id,
                BlingKitComponent.quantidade,
            ).where(BlingKitComponent.kit_bling_product_id.in_(set(id_do_kit.values())))
        )
    ).all()
    if not linhas:
        return {}
    ids_das_pecas = {int(peca) for _, peca, _ in linhas}
    sku_da_peca: dict[int, str] = {}
    for bling_id, sku in (
        await session.execute(
            select(Product.bling_product_id, Product.sku)
            .where(Product.bling_product_id.in_(ids_das_pecas))
            .order_by(Product.situacao.is_distinct_from("A"), Product.sku)
        )
    ).all():
        sku_da_peca.setdefault(int(bling_id), sku)
    pecas: dict[int, list[tuple[str | None, Decimal]]] = defaultdict(list)
    for kit, peca, quantidade in linhas:
        pecas[int(kit)].append((sku_da_peca.get(int(peca)), Decimal(quantidade)))
    saida: dict[str, Decimal] = {}
    for sku, bling_id in id_do_kit.items():
        custo = custo_do_kit(pecas.get(bling_id, ()), simples)
        if custo is not None:
            saida[sku] = custo
    return saida
