"""Departamento de produto e de anúncio (Organização do DaVinci, 13/11/2026, item 2).

Produtos (e os Anúncios, que viraram aba de Produtos) se dividem como a Tabela
de Preços: Celular · Mala · Eletro, mais o "Sem departamento" — a lista do que
falta classificar.

1. Manda o SEGMENTO. O departamento sai da RAIZ do segmento do produto, pelo
   slug (que não muda quando a raiz é renomeada na tela):

       Celular / …   → celular
       Catálogo / …  → celular   (decidido em 12/11: Catálogo entra em Celular)
       Mala / …      → mala
       Eletro / …    → eletro

   Segmento desativado continua no departamento da raiz (a Mala "Queima de
   estoque" desativada é Mala). O reserva abaixo nunca passa por cima de um
   segmento de raiz conhecida.

2. RESERVA (15/11/2026). Produto SEM segmento, ou com raiz fora dessas quatro,
   tem o departamento deduzido pela regra que o DaVinci já usa no Resumo da
   Garantia — sem ela, os ~1.500 celulares que nenhuma regra põe numa folha e
   todo produto novo do Bling (que nasce sem segmento) iam para "Sem
   departamento". Em ordem:

   a. a categoria do Bling: `products.categoria_nome`; se ela não decide, a do
      cadastro (`product_categories.name` pelo `products.category`). Começa com
      Celular ou Acessório → celular, Eletro → eletro, Mala → mala
      (garantia_resumo.departamento_da_categoria / PREFIXOS_DA_CATEGORIA);
   b. senão, a família do SKU:
      - o SKU exato que o sku_tags manda para a mala (a006, a015, a073–a080,
        bp001–bp003, b000.us…: `_SKU_TAG_OVERRIDES`) — o a0NN seria Celular;
      - o componente z… terminado em .mala / .eletro (regra 0 do sku_tags);
      - `dg` + dígito e `a0NN` → celular, `u` → eletro, `b`/`bp` + dígito →
        mala (garantia_resumo.FAMILIAS_DO_SKU);
      - `i` + dígito (iPhone, a família Apple do troca_sugestoes) → celular;
   c. nada disso → "sem".

A regra existe em Python (`departamento_do_produto`) e em SQL
(`expressao_departamento`, um CASE com `~`/`~*`), que é o que filtra a lista
de Produtos, conta os departamentos (/api/products/departamentos), filtra os
Anúncios pelo produto vinculado (`condicao_anuncio`) e o "Remover os N
mortos" (`condicao_vinculo`). tests/test_produtos_departamento.py confere as
duas, lado a lado, em SKUs e categorias reais. Única diferença conhecida: o
Python tira o acento da categoria por NFKD; o SQL, pela tabela de acentos do
português (a do garantia.sem_acento_sql, mais as maiúsculas).

O anúncio não tem segmento: vale o departamento do produto vinculado
(listings.product_id); anúncio sem produto vinculado vai para "sem".

O ITEM VENDIDO (17/11/2026, Faturamento por departamento — "se eu colocar
faturamento só de celular, é para aparecer só o que vendeu de celular nas
contas"): a linha de `bling_orders` vale pelo produto do SKU dela
(`departamento_do_item`): o segmento de raiz conhecida, senão as categorias do
Bling (a do produto, a do cadastro e, a mais, a do item no pedido), senão a
família do SKU, senão "sem". SKU sem produto cadastrado: a categoria do item
no pedido e a família do SKU. Só a categoria do pedido ERRA: SKU novo de
Eletro (uaf002m1.110) e o composto dg090.pi+a004.pi vêm sem categoria.

O SALVADO COM TAG NO FIM (M-310, 02/12/2026 — "poderemos colocar no produto
salvado da devolução o final .cd, quando for eletro e mala […] Quando for
celular salvado, vamos colocar .us no final"). Para `z` + número com `.cd` ou
`.us` no fim e `zABS-NN`/`zPP-NN` com `.cd` (maiúscula ou minúscula; o código
inteiro, não peça de kit — `salvado_com_tag`), o fim .cd/.us não diz o
departamento. Vale o primeiro que der Celular, Eletro ou Mala:
  a. o Centro de custo GRAVADO no produto (`produto_regras.centro_custo_id`,
     pela chave do cadastro — o código sem a tag de envio; nunca o herdado),
     lido UMA vez por requisição em `indice_departamentos` (`Indice.centros`),
     num savepoint: sem ele ou com erro, segue para a categoria;
  b. a categoria do produto (a do Bling, a do cadastro e, no item vendido, a
     do pedido), pela mesma conta de sempre — nunca a Categoria de venda;
  c. as regras de sempre (o segmento, a família do SKU), com a exceção dos
     lotes zABS/zPP (`_SKU_EXATO`) valendo também com o .cd no fim.
Outro centro (ex.: "Usado") passa para o próximo. Os outros códigos (z….mala,
z….eletro, z sem tag, b….cd…) seguem como antes. A tag do Controle de Estoque
(services/sku_tags.py) não muda: z….cd é "cd", z….us é "us".
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import structlog
from fastapi import HTTPException
from sqlalchemy import Text, case, cast, func, literal, or_, select
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    BlingOrder,
    CentroCusto,
    Listing,
    Product,
    ProductCategory,
    ProductLink,
    ProdutoRegra,
)
from app.services.garantia import _ACENTOS, _SEM_ACENTO
from app.services.garantia_resumo import (
    FAMILIAS_DO_SKU,
    PREFIXOS_DA_CATEGORIA,
    departamento_da_categoria,
    departamento_da_familia,
)
from app.services.pricing.audit import _load_segment_roots
from app.services.sku_tag_envio import numeracao_do_sku, tags_de_envio
from app.services.sku_tags import _SKU_TAG_OVERRIDES

logger = structlog.get_logger()

DEPARTAMENTOS: tuple[str, ...] = ("celular", "mala", "eletro", "sem")
SEM = "sem"
RAIZ_PARA_DEPARTAMENTO: dict[str, str] = {
    "celular": "celular",
    "catalogo": "celular",
    "mala": "mala",
    "eletro": "eletro",
}

# Família do SKU, além da tabela do garantia_resumo (a ordem é a do reserva):
# o SKU exato do sku_tags que aponta para um departamento (hoje, só mala).
_SKU_EXATO: dict[str, str] = {
    sku: tag for sku, tag in _SKU_TAG_OVERRIDES.items() if tag in DEPARTAMENTOS
}
# A regra 0 do sku_tags (AVULSO SALVADO): componente z… com esse fim.
_Z_SUFIXOS: tuple[str, ...] = ("mala", "eletro")
# iPhone: `i` + dígito (troca_sugestoes._familia, a família Apple) é Celular.
_RX_APPLE = re.compile(r"^i\d", re.I)
# O que o str.strip() do Python tira das pontas do SKU, no btrim do SQL.
_ESPACOS = " \t\r\n"
# A tabela de acentos do garantia.sem_acento_sql mais as maiúsculas: o lower()
# do Postgres não baixa a maiúscula acentuada em todo locale.
_COM_ACENTO_SQL = _ACENTOS + _ACENTOS.upper()
_SEM_ACENTO_SQL = _SEM_ACENTO * 2

# M-310: o salvado com tag no fim — z + número com .cd ou .us; zABS-NN e zPP-NN com .cd. O
# código inteiro, já em minúsculas e sem espaços nas pontas. O mesmo padrão no Python e no SQL.
_PADRAO_SALVADO_COM_TAG = r"^z([0-9]+\.(cd|us)|(abs|pp)-[0-9]+\.cd)$"
_RX_SALVADO_COM_TAG = re.compile(_PADRAO_SALVADO_COM_TAG)
# A exceção dos lotes zABS/zPP (as linhas zabs-NN/zpp-NN de `_SKU_EXATO`) também com o .cd no
# fim: zabs-07.cd → mala, como zabs-07. Só nesta regra (o reserva sozinho não muda).
_RX_LOTE_SALVADO = re.compile(r"^z(abs|pp)-[0-9]+$")
_EXCECAO_CD: dict[str, str] = {
    f"{sku}.cd": dep for sku, dep in _SKU_EXATO.items() if _RX_LOTE_SALVADO.match(sku)
}
# O Centro de custo que diz o departamento (pelo nome, sem acento nem maiúsculas); outro centro
# (ex.: "Usado") não diz nada.
_CENTRO_PARA_DEPARTAMENTO: dict[str, str] = {
    "celular": "celular",
    "eletro": "eletro",
    "mala": "mala",
}


class Indice(dict[UUID, str]):
    """O {segment_id: departamento} de `indice_departamentos` e, a mais (M-310), `centros`: o
    {código do salvado com tag (minúsculo): departamento do Centro de custo GRAVADO}. Um dict
    comum (sem `centros`) continua servindo: vale como nenhum centro gravado."""

    def __init__(self, raizes: dict[UUID, str], centros: dict[str, str] | None = None):
        super().__init__(raizes)
        self.centros: dict[str, str] = dict(centros or {})


def _normal(sku: str | None) -> str:
    return (sku or "").strip().lower()


def salvado_com_tag(sku: str | None) -> bool:
    """M-310: z2817.cd, Z2825.US, zABS-07.cd, zPP-05.cd → True; z2817.mala, z2817, zABS-07.us,
    b001.24.cd, kit → False. PURA."""
    return _RX_SALVADO_COM_TAG.match(_normal(sku)) is not None


def departamento_do_centro(nome: str | None) -> str | None:
    """'Mala' → 'mala'; ' ELETRO ' → 'eletro'; 'Usado' ou vazio → None. PURA."""
    sem_acento = "".join(
        c for c in unicodedata.normalize("NFKD", nome or "") if not unicodedata.combining(c)
    )
    return _CENTRO_PARA_DEPARTAMENTO.get(" ".join(sem_acento.casefold().split()))


def _centros(idx: dict[UUID, str]) -> dict[str, str]:
    return getattr(idx, "centros", None) or {}


def centros_por_codigo(
    linhas: Iterable[tuple[str, str | None]], tags: list[str]
) -> dict[str, str]:
    """{código do salvado com tag: departamento} a partir das linhas (chave do cadastro, nome do
    Centro de custo gravado). O código de uma chave é ela mesma ou ela + uma tag de envio, desde
    que tirar a tag dele dê de volta a chave (z2817 + .cd → z2817.cd; z2825.us, sem .us na lista,
    é a própria chave). PURA."""
    out: dict[str, str] = {}
    for base, nome in linhas:
        dep = departamento_do_centro(nome)
        if dep is None or not base:
            continue
        for codigo in {base, *(base + t for t in tags)}:
            if salvado_com_tag(codigo) and numeracao_do_sku(codigo, tags) == base:
                out[codigo] = dep
    return out


async def _centros_gravados(session: AsyncSession) -> dict[str, str]:
    """M-310: o Centro de custo GRAVADO dos salvados com tag, UMA leitura para a requisição
    inteira (a lista de tags e `produto_regras` com centro, só as chaves que começam com z). Num
    savepoint: com erro, vai para o registro e a resposta é {} — a regra segue para a categoria
    sem derrubar quem chamou."""
    try:
        async with session.begin_nested():
            tags = await tags_de_envio(session)
            linhas = (
                await session.execute(
                    select(ProdutoRegra.sku_base, CentroCusto.nome)
                    .join(CentroCusto, CentroCusto.id == ProdutoRegra.centro_custo_id)
                    .where(ProdutoRegra.sku_base.like("z%"))
                )
            ).all()
    except Exception as e:  # noqa: BLE001 — o centro gravado nunca derruba a lista
        logger.warning("departamento_centro_gravado_falhou", err=type(e).__name__)
        return {}
    return centros_por_codigo([(b, n) for b, n in linhas], tags)


def validar(departamento: str | None) -> str | None:
    """None (sem filtro) ou um dos DEPARTAMENTOS; outro valor → 400."""
    if departamento is None or departamento == "":
        return None
    if departamento not in DEPARTAMENTOS:
        raise HTTPException(400, detail={"code": "invalid_departamento"})
    return departamento


async def indice_departamentos(session: AsyncSession) -> Indice:
    """{segment_id: departamento} dos segmentos com raiz conhecida (os outros
    ficam de fora e, por isso, caem no reserva). M-310: leva junto (`centros`)
    o Centro de custo gravado dos salvados com tag, lido uma vez aqui."""
    raizes = await _load_segment_roots(session)
    return Indice(
        {
            sid: RAIZ_PARA_DEPARTAMENTO[slug]
            for sid, slug in raizes.items()
            if slug in RAIZ_PARA_DEPARTAMENTO
        },
        await _centros_gravados(session),
    )


# ── Python (PURAS) ────────────────────────────────────────────────────────────


def departamento_do_sku(sku: str | None) -> str | None:
    """A família do SKU (item b do docstring do módulo); None quando nenhuma
    regra decide. PURA."""
    s = (sku or "").strip().lower()
    if not s:
        return None
    if (dep := _SKU_EXATO.get(s)) is not None:
        return dep
    partes = [p.strip() for p in s.split("+")]
    for sufixo in _Z_SUFIXOS:
        if any(p.startswith("z") and p.endswith(f".{sufixo}") for p in partes):
            return sufixo
    if (dep := departamento_da_familia(s)) is not None:
        return dep
    return "celular" if _RX_APPLE.match(s) else None


def departamento_reserva(
    sku: str | None,
    categoria_nome: str | None = None,
    categoria_cadastro: str | None = None,
) -> str:
    """O departamento do produto sem segmento de raiz conhecida: a categoria
    do Bling, a do cadastro, a família do SKU; nada disso → "sem". PURA."""
    return (
        departamento_da_categoria(categoria_nome)
        or departamento_da_categoria(categoria_cadastro)
        or departamento_do_sku(sku)
        or SEM
    )


def departamento_do_produto(
    segment_id: UUID | None,
    idx: dict[UUID, str],
    sku: str | None,
    categoria_nome: str | None = None,
    categoria_cadastro: str | None = None,
) -> str:
    """O segmento de raiz conhecida manda; sem ele, o reserva. A gêmea em SQL
    é `expressao_departamento`. PURA.

    M-310: o salvado com tag (`salvado_com_tag`) vai pelo Centro de custo
    gravado (`idx.centros`), depois a categoria, depois a regra de sempre."""
    do_segmento = idx.get(segment_id) if segment_id is not None else None
    if salvado_com_tag(sku):
        s = _normal(sku)
        return (
            _centros(idx).get(s)
            or departamento_da_categoria(categoria_nome)
            or departamento_da_categoria(categoria_cadastro)
            or do_segmento
            or _EXCECAO_CD.get(s)
            or departamento_do_sku(s)
            or SEM
        )
    if do_segmento is not None:
        return do_segmento
    return departamento_reserva(sku, categoria_nome, categoria_cadastro)


def somar(linhas: Iterable[tuple[str | None, int]]) -> dict[str, int]:
    """[(departamento, quantidade)] → {celular, mala, eletro, sem}."""
    out = dict.fromkeys(DEPARTAMENTOS, 0)
    for departamento, quantidade in linhas:
        out[departamento if departamento in out else SEM] += int(quantidade or 0)
    return out


# ── SQL ───────────────────────────────────────────────────────────────────────


def _sql_da_categoria(nome: Any):
    """departamento_da_categoria em SQL: NULL quando não decide."""
    plano = func.lower(func.translate(nome, _COM_ACENTO_SQL, _SEM_ACENTO_SQL))
    return case(
        *((plano.op("~")(rf"^\s*{prefixo}"), dep) for prefixo, dep in PREFIXOS_DA_CATEGORIA),
        else_=None,
    )


def _sql_do_sku(sku: Any):
    """departamento_do_sku em SQL: NULL quando não decide."""
    s = func.lower(func.btrim(sku, _ESPACOS))
    ramos: list[tuple[Any, str]] = []
    for dep in DEPARTAMENTOS:
        exatos = sorted(k for k, v in _SKU_EXATO.items() if v == dep)
        if exatos:
            ramos.append((s.in_(exatos), dep))
    ramos += [(s.op("~")(rf"(^|\+)\s*z[^+]*\.{suf}\s*(\+|$)"), suf) for suf in _Z_SUFIXOS]
    ramos += [(s.op("~*")(rx.pattern), dep) for rx, dep in FAMILIAS_DO_SKU]
    ramos.append((s.op("~*")(_RX_APPLE.pattern), "celular"))
    return case(*ramos, else_=None)


def _sql_da_categoria_do_cadastro():
    """O departamento da categoria do cadastro: product_categories.name pelo
    products.category (o id do Bling), junta igual à do garantia_resumo;
    correlacionada ao Product da consulta de fora."""
    return (
        select(_sql_da_categoria(ProductCategory.name))
        .where(cast(ProductCategory.bling_category_id, Text) == func.btrim(Product.category))
        .limit(1)
        .scalar_subquery()
    )


def expressao_reserva():
    """departamento_reserva em SQL (sempre um dos DEPARTAMENTOS)."""
    return func.coalesce(
        _sql_da_categoria(Product.categoria_nome),
        _sql_da_categoria_do_cadastro(),
        _sql_do_sku(Product.sku),
        literal(SEM),
    )


def expressao_departamento(idx: dict[UUID, str]):
    """departamento_do_produto em SQL, sobre o Product da consulta: o
    segmento de raiz conhecida, senão o reserva. Com o Product de um OUTER
    JOIN vazio (anúncio sem produto), dá "sem".

    M-310: o salvado com tag vai pelo Centro de custo gravado (os códigos de
    `idx.centros`, já lidos: nenhuma consulta a mais por linha), depois a
    categoria, depois a regra de sempre."""
    por_dep: dict[str, list[UUID]] = {}
    for sid, dep in idx.items():
        por_dep.setdefault(dep, []).append(sid)
    reserva = expressao_reserva()
    do_segmento = (
        case(*((Product.segment_id.in_(ids), dep) for dep, ids in por_dep.items()), else_=None)
        if por_dep
        else None
    )
    hoje = (
        case(
            *((Product.segment_id.in_(ids), dep) for dep, ids in por_dep.items()),
            else_=reserva,
        )
        if por_dep
        else reserva
    )
    return case(
        (_sql_salvado_com_tag(Product.sku), _sql_do_salvado(idx, do_segmento)),
        else_=hoje,
    )


def _sql_salvado_com_tag(sku: Any):
    """salvado_com_tag em SQL."""
    return func.lower(func.btrim(sku, _ESPACOS)).op("~")(_PADRAO_SALVADO_COM_TAG)


def _sql_do_salvado(idx: dict[UUID, str], do_segmento: Any):
    """O departamento do salvado com tag (M-310) em SQL, sobre o Product da
    consulta: o centro gravado, a categoria do Bling, a do cadastro, o
    segmento, a exceção zABS/zPP com .cd, a família do SKU; nada → "sem"."""
    s = func.lower(func.btrim(Product.sku, _ESPACOS))
    ramos: list[Any] = []
    por_centro: dict[str, list[str]] = {}
    for codigo, dep in _centros(idx).items():
        por_centro.setdefault(dep, []).append(codigo)
    if por_centro:
        ramos.append(
            case(*((s.in_(sorted(cods)), dep) for dep, cods in por_centro.items()), else_=None)
        )
    ramos += [_sql_da_categoria(Product.categoria_nome), _sql_da_categoria_do_cadastro()]
    if do_segmento is not None:
        ramos.append(do_segmento)
    por_excecao: dict[str, list[str]] = {}
    for codigo, dep in _EXCECAO_CD.items():
        por_excecao.setdefault(dep, []).append(codigo)
    if por_excecao:
        ramos.append(
            case(*((s.in_(sorted(cods)), dep) for dep, cods in por_excecao.items()), else_=None)
        )
    ramos += [_sql_do_sku(Product.sku), literal(SEM)]
    return func.coalesce(*ramos)


def condicao_produto(departamento: str, idx: dict[UUID, str]):
    """Predicado SQL para Product: o produto cai no departamento."""
    return expressao_departamento(idx) == departamento


def condicao_anuncio(departamento: str, idx: dict[UUID, str]):
    """Predicado SQL para Listing: pelo departamento do produto vinculado; o
    anúncio sem produto vinculado é "sem"."""
    do_produto = (
        select(Product.id)
        .where(Product.id == Listing.product_id, condicao_produto(departamento, idx))
        .exists()
    )
    if departamento == SEM:
        return or_(Listing.product_id.is_(None), do_produto)
    return do_produto


def condicao_vinculo(departamento: str, idx: dict[UUID, str]):
    """Predicado SQL para ProductLink: pelo departamento do produto do vínculo
    (o "Remover os N mortos" da tela de Produtos, por departamento)."""
    return ProductLink.product_id.in_(select(Product.id).where(condicao_produto(departamento, idx)))


# ── Item vendido (Faturamento por departamento, 17/11/2026) ──────────────────


@dataclass(frozen=True)
class ProdutoDoItem:
    """O que o departamento precisa do produto cadastrado com o SKU do item."""

    segment_id: UUID | None
    categoria_nome: str | None = None
    categoria_cadastro: str | None = None


def departamento_do_item(
    sku: str | None,
    categoria_do_pedido: str | None,
    idx: dict[UUID, str],
    produto: ProdutoDoItem | None = None,
) -> str:
    """O departamento de UMA linha de `bling_orders` (o item vendido). PURA.

    O produto do SKU manda, pela mesma regra de `departamento_do_produto`: o
    segmento de raiz conhecida; senão as categorias do Bling — a do produto, a
    do cadastro e, por último, a do item no pedido (o `categoria_nome` do
    pedido sai da mesma categoria do produto no Bling, mas vem até para SKU
    sem produto aqui) —; senão a família do SKU (`dg090.pi+a004.pi` → celular,
    `uaf002m1.110` → eletro); nada disso → "sem".

    M-310: o salvado com tag vai pelo Centro de custo gravado, depois as três
    categorias, depois a regra de sempre (como `departamento_do_produto`)."""
    do_segmento = (
        idx.get(produto.segment_id)
        if produto is not None and produto.segment_id is not None
        else None
    )
    if salvado_com_tag(sku):
        s = _normal(sku)
        return (
            _centros(idx).get(s)
            or departamento_da_categoria(produto.categoria_nome if produto else None)
            or departamento_da_categoria(produto.categoria_cadastro if produto else None)
            or departamento_da_categoria(categoria_do_pedido)
            or do_segmento
            or _EXCECAO_CD.get(s)
            or departamento_do_sku(s)
            or SEM
        )
    if do_segmento is not None:
        return do_segmento
    return (
        departamento_da_categoria(produto.categoria_nome if produto else None)
        or departamento_da_categoria(produto.categoria_cadastro if produto else None)
        or departamento_da_categoria(categoria_do_pedido)
        or departamento_do_sku(sku)
        or SEM
    )


def chave_do_item():
    """A chave do mapa de departamentos de cada linha de `bling_orders`: o SKU
    (minúsculo, sem espaço nas pontas) + a categoria do item, separados pelo
    chr(31); NULL vira vazio. Sai sempre do SQL (no mapa e na soma), então as
    duas pontas casam sem depender do lower()/strip() do Python."""
    return func.concat(
        func.lower(func.btrim(BlingOrder.item_codigo, _ESPACOS)),
        func.chr(31),
        BlingOrder.categoria_nome,
    )


def _prioridade_do_produto(r: Any) -> tuple[bool, float]:
    return (r.segment_id is None, -(r.updated_at.timestamp() if r.updated_at else 0.0))


async def mapa_dos_itens(
    session: AsyncSession, idx: dict[UUID, str], *filtros: Any
) -> dict[str, str]:
    """{chave_do_item: departamento} das linhas de `bling_orders` que passam
    em `filtros`, calculado UMA vez por requisição: uma consulta para os pares
    (SKU, categoria) distintos e outra para os produtos desses SKUs. SKU em
    mais de um produto (um por usuário): vale o que tem segmento, depois o
    mais recente (a mesma escolha do nf_emissao_gerar)."""
    pares = (
        await session.execute(
            select(
                chave_do_item().label("chave"),
                func.lower(func.btrim(BlingOrder.item_codigo, _ESPACOS)).label("sku"),
                BlingOrder.categoria_nome.label("categoria"),
            )
            .where(*filtros)
            .distinct()
        )
    ).all()
    skus = sorted({p.sku for p in pares if p.sku})
    produtos: dict[str, ProdutoDoItem] = {}
    if skus:
        sku_do_produto = func.lower(func.btrim(Product.sku, _ESPACOS))
        linhas = (
            await session.execute(
                select(
                    sku_do_produto.label("sku"),
                    Product.segment_id,
                    Product.categoria_nome,
                    ProductCategory.name.label("categoria_cadastro"),
                    Product.updated_at,
                )
                .outerjoin(
                    ProductCategory,
                    cast(ProductCategory.bling_category_id, Text) == func.btrim(Product.category),
                )
                # IN (SELECT unnest) faz hash da lista (ANY compararia cada
                # produto com todos os SKUs do período).
                .where(sku_do_produto.in_(select(func.unnest(literal(skus, ARRAY(Text))))))
            )
        ).all()
        # O com segmento primeiro, depois o mais recente; o 1º de cada SKU fica.
        for r in sorted(linhas, key=_prioridade_do_produto):
            produtos.setdefault(
                r.sku, ProdutoDoItem(r.segment_id, r.categoria_nome, r.categoria_cadastro)
            )
    return {
        p.chave: departamento_do_item(p.sku, p.categoria, idx, produtos.get(p.sku)) for p in pares
    }
