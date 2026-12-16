"""Margem mín, Condição especial e DUIMP padrão POR PRODUTO (M-74, migration 0516).

Tudo o que o resto do sistema precisa saber das tabelas `produto_regras` e
`produto_condicoes_especiais` (models/produto_regras.py):

* `sku_base(sku, tags)` — a chave do produto: cada peça do código (separada por "+"), em
  minúsculas e sem espaços em volta, SEM A TAG DE ENVIO do fim. Tag de envio = a lista "Tag de
  envio" de Cadastros › Produtos (migration 0508; hoje .cd .ci .pi .ra .sa .sp). Só uma tag sai, e
  só se for o fim da peça: a mesma regra base/tag da M-44 e da M-46
  (services/sku_tag_envio.numeracao_do_sku), peça a peça. dg019.ra → dg019;
  dg019.ra+a020.ra → dg019+a020; b001.12.sp → b001.12; b001.12 → b001.12; uaf001m1.110 →
  uaf001m1.110; uaf001m1.2l → uaf001m1.2l; z2821 → z2821. Assim tamanhos de mala e capacidades e
  voltagens do Eletro NÃO se juntam (correção do coordenador, 26/11: a 1ª versão cortava tudo
  depois do ponto). O que não está na lista fica no código: ".us", ".mala", ".kit2", ".usado"…
  A mesma regra em SQL (`sku_base_sql`, que lê a lista por subconsulta NÃO correlacionada) é
  usada pela Margem; a view vw_bling_pedidos tem uma cópia congelada dela na migration 0516.
  Python × SQL conferidos com os SKUs reais (tests/test_produto_regras.py).
* M-537 (06/12/2026): a "margem herdada" (o que valia com o campo do produto em branco:
  categoria de venda → "Queima de estoque" para SKU "z" → 9%) saiu. A Margem Mín do segmento
  (`segments.min_margin`) deixou de decidir a margem do pedido na M-506 e sai do banco na
  migration 0582; o GET e o PUT do produto e a lista continuam com as chaves
  `margem_min_herdada`/`margem_min_origem`, sempre vazias (null): sem número, sem origem e sem 9%.
* `condicoes` / `resumo_condicao` — a Condição especial do produto para a tela.
* `duimp_padrao_dos_produtos` — o texto do produto para a nota (nf_emissao_gerar).
* M-73: `linha_da_tabela` (a linha da Tabela de Preços do produto, a categoria de venda dela e as
  opções do menu) e `centro_herdado` (o Centro de custo de um produto em branco: o departamento,
  calculado e não copiado — o da linha; sem linha, o da categoria).

* M-107: `cor_id` (a Cor do produto, um nome do tipo "Cor" de Cadastros › Produtos).
* M-122: a Condição do produto (`produto_regra_condicoes`, nomes do tipo "Condição" de
  Cadastros › Produtos; desde a M-201, uma condição só por produto) — a lista devolve
  `condicao_ids`/`condicao_nomes` (A–Z; continua lista: o produto que ainda tem duas, de antes,
  mostra as duas).
* M-128: a lista devolve também `videos_count` (os vídeos da pasta da linha, para o selo e a dica
  da coluna Fotos).
* M-142/M-143: a lista devolve também o Modelo e o Certificado que o cadastro mostra
  (services/produto_certificado) e, no produto SEM linha, a Categoria de venda guardada nele
  (services/produto_categoria_venda), com as mesmas regras do GET de um produto.
* Modelo da mala (30/11/2026): a lista devolve também `modelo_linha` (o modelo da linha da Tabela
  de Preços, o que a coluna Modelo mostrava para a mala) e `china` (modelo, cor e fornecedor da
  China, da Importação: do próprio código ou herdado da família; services/produto_modelo_mala).
* M-210: a lista devolve também a Composição (a escolhida, senão a reconhecida pelo código) e o
  Produto modelo (services/produto_composicao), com os mesmos campos do GET de um produto; o
  `modelo` é o do certificado (vazio sem certificado).
* M-228: a lista devolve também `garantia_meses` (a da linha da Tabela de Preços), `duimp_tem`
  (tem DUIMP padrão, a própria ou a herdada da categoria de venda, como o cadastro) e as medidas
  do Anúncio, para as colunas e os filtros do Layout.
* M-292: a lista devolve também `prioridade_estoque` (a Prioridade de estoque guardada, pela regra
  do cadastro — services/produto_prioridade — e null no produto inativo), com no máximo UMA
  leitura de `products` a mais para a lista inteira.
* M-487: a lista devolve também o que o Excel do Produtos 2 leva da ficha: `ean_efetivo`, `ncm`,
  `duimp_padrao`, `duimp_herdada` (o cinza do cadastro), `produto_modelo_fabricante`,
  `videos_medidas_url` e as fotos dos quadros Fotos salvado e Fotos medidas
  (`fotos_salvado_count`, `fotos_medidas_count`), com os mesmos valores do GET de um produto e uma
  leitura de `produto_midias` a mais para a lista inteira.
* M-529: com a carga do EAN da linha gravada (services/produto_ean.carga_gravada, uma consulta para
  a lista inteira), `ean_efetivo` é só o digitado (o EAN da linha deixa de ser a reserva).
* M-532: a lista devolve também a Origem fiscal (`origem_fiscal`, o Código como texto, e
  `origem_fiscal_texto`, "0 - Nacional, exceto…"), com a regra do GET de um produto
  (services/produto_origem_fiscal): a gravada; sem ela, a 0 depois da carga da M-532. Duas consultas
  a mais para a lista inteira (a carga e o cadastro).
* M-114…M-116: `lista` — o que a LISTA do Produtos 2 mostra de cada produto (Cor, Centro de
  custo, Categoria de venda, Margem mínima, Condição especial, Foto e Embalagem), para todos os
  produtos numa consulta só (sem uma chamada por produto), com as MESMAS regras do cadastro:
  `centro_herdado` sobre linhas lidas de uma vez (`_herdado`) e o resumo da condição (a margem
  herdada vem vazia desde a M-537).

Com as duas tabelas vazias (o dia em que for ao ar) nada daqui muda o que a Margem, o robô que
segura pedido e a nota já fazem.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import ColumnElement, func, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import (
    CentroCusto,
    PricingProduct,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoCondicaoEspecial,
    ProdutoMidia,
    ProdutoRegra,
    ProdutoRegraCondicao,
    Segment,
)
from app.models.produto_cadastro import CHAVE_CATEGORIA
from app.models.produto_regras import MEDIDAS_ANUNCIO
from app.services import categorias_venda
from app.services.produto_cadastros import ordem as ordem_nome
from app.services.sku_tag_envio import numeracao_do_sku, tags_de_envio

logger = structlog.get_logger()

_SCHEMA = get_settings().database_schema
_T = f'"{_SCHEMA}"'

SKU_MAX = 120


def sku_base(sku: str | None, tags: Sequence[str]) -> str:
    """A chave do produto: cada peça do código sem a tag de envio do fim, em minúsculas.

    `tags` = a lista "Tag de envio" de Cadastros › Produtos (`tags_de_envio`). Peça a peça, a
    regra base/tag da M-44/M-46 (`numeracao_do_sku`): tira a tag da lista em que a peça termina
    (a mais longa, se mais de uma casar), uma só, e só se sobrar numeração.
    dg019.ra → dg019; dg019.ra+a020.ra → dg019+a020; b001.12.sp → b001.12; uaf001m1.110 →
    uaf001m1.110; z2821 → z2821."""
    lista = list(tags)
    return "+".join(numeracao_do_sku(p, lista) for p in str(sku or "").split("+"))


def base_valida(sku: str | None, tags: Sequence[str]) -> str | None:
    """A chave do produto, ou None quando o código não serve de chave: vazio, longo demais, com
    peça vazia ("a++b") ou com peça que é só a tag (".ra"). A rota de um produto recusa (400); a
    lista pula."""
    texto = (sku or "").strip()
    base = sku_base(texto, tags)
    lista_tags = list(tags)
    if (
        not texto
        or len(texto) > SKU_MAX
        or not base
        or any(not p or p in lista_tags for p in base.split("+"))
    ):
        return None
    return base


async def sku_base_de(session: AsyncSession, sku: str | None) -> str:
    """`sku_base` com a lista de tags lida do banco agora."""
    return sku_base(sku, await tags_de_envio(session))


def tags_padrao_sql(schema: str = _SCHEMA) -> str:
    """Subconsulta NÃO correlacionada (o banco avalia uma vez por consulta): a lista "Tag de
    envio" como padrão de regex que casa UMA tag no fim de cada peça, com numeração antes dela.

    Cada tag como em `tags_de_envio` (sem espaços em volta, minúscula; vazias fora). Tag com "+"
    nunca casa uma peça em Python, então fica fora. Cada caractere que não é 0-9/a-z vai com uma
    barra invertida na frente (no regex do Postgres, barra + caractere que não é letra/dígito
    ASCII = o próprio caractere). O "olhar para trás" exige um caractere da peça antes da tag
    (sobra numeração); o "olhar para frente" exige o "+" ou o fim (a tag é o fim da peça). Entre
    tags que casam no fim da mesma peça, o regex fica com a que começa mais à esquerda, ou seja a
    MAIS LONGA, como `tag_do_sku`. Lista vazia → NULL (quem usa cai no código sem tirar nada)."""
    return (
        "(SELECT '(?<=[^+])(?:'"  # noqa: S608 — só o schema das settings, sem dado da pessoa
        r" || string_agg(regexp_replace(t.tag, '([^0-9a-z])', '\\\1', 'g'),"
        r" '|' ORDER BY length(t.tag) DESC, t.tag) || ')(?=\+|$)'"
        r" FROM (SELECT DISTINCT lower(regexp_replace(c.nome, '^\s+|\s+$', '', 'g')) AS tag"
        f' FROM "{schema}".produto_cadastros c'
        f' JOIN "{schema}".produto_cadastro_tipos tp ON tp.id = c.tipo_id'
        " WHERE tp.chave = 'tag_envio') t"
        " WHERE t.tag <> '' AND strpos(t.tag, '+') = 0)"
    )


def sku_base_sql(coluna: str, schema: str = _SCHEMA) -> str:
    """A mesma regra de `sku_base`, em SQL, para a coluna dada (ex.: 'v.sku').

    1º minúsculas; 2º tira os espaços em volta do "+"; 3º tira os espaços do começo e do fim
    (= cada peça sem espaços em volta); 4º tira a tag do fim de cada peça pelo padrão de
    `tags_padrao_sql` (lista vazia → o código do 3º passo). Conferido contra `sku_base` com os
    SKUs reais (tests/test_produto_regras.py). A view vw_bling_pedidos tem uma cópia congelada
    (migration 0516)."""
    n = (
        "regexp_replace(regexp_replace(lower(" + coluna + r"), '\s*\+\s*', '+', 'g'),"
        r" '^\s+|\s+$', '', 'g')"
    )
    return f"COALESCE(regexp_replace({n}, {tags_padrao_sql(schema)}, '', 'g'), {n})"


# --------------------------------------------------------------- margem herdada

# M-537 (06/12/2026): não há mais margem herdada. A leitura da Margem Mín da categoria de venda e
# da "Queima de estoque" (`segments.min_margin`) e o 9% padrão saíram daqui: o GET e o PUT do
# produto e a lista devolvem `margem_min_herdada` (e o GET, `margem_min_origem`) vazios. A Margem
# do pedido usa a Margem mínima da conta (routers/margens._MARGEM_MINIMA_SQL, M-497/M-506).


# --------------------------------------------------------------- condição especial


def _pct(fracao: Decimal | None) -> str:
    """0.05 → "5%"; -0.125 → "-12,5%"."""
    if fracao is None:
        return ""
    n = (Decimal(fracao) * 100).quantize(Decimal("0.01")).normalize()
    txt = format(n, "f")
    return txt.replace(".", ",") + "%"


def _dm(d: date) -> str:
    return d.strftime("%d/%m")


def condicao_out(c: ProdutoCondicaoEspecial, hoje: date) -> dict:
    return {
        "id": str(c.id),
        "pedido_de": c.pedido_de.isoformat(),
        "pedido_ate": c.pedido_ate.isoformat(),
        "piso": None if c.piso is None else str(c.piso),
        "vigente": c.pedido_ate >= hoje,
    }


def resumo_condicao(condicoes: list[ProdutoCondicaoEspecial], hoje: date) -> str:
    """ "—" sem condição vigente; "até 30/11 · piso 5%"; "01/12 a 05/12 · sem piso"; "… +1"."""
    vigentes = sorted(
        (c for c in condicoes if c.pedido_ate >= hoje), key=lambda c: (c.pedido_de, c.pedido_ate)
    )
    if not vigentes:
        return "—"
    c = vigentes[0]
    periodo = (
        f"até {_dm(c.pedido_ate)}"
        if c.pedido_de <= hoje
        else (f"{_dm(c.pedido_de)} a {_dm(c.pedido_ate)}")
    )
    piso = "sem piso" if c.piso is None else f"piso {_pct(c.piso)}"
    mais = f" +{len(vigentes) - 1}" if len(vigentes) > 1 else ""
    return f"{periodo} · {piso}{mais}"


async def condicoes(session: AsyncSession, base: str) -> list[ProdutoCondicaoEspecial]:
    return list(
        (
            await session.execute(
                select(ProdutoCondicaoEspecial)
                .where(ProdutoCondicaoEspecial.sku_base == base)
                .order_by(ProdutoCondicaoEspecial.pedido_de, ProdutoCondicaoEspecial.pedido_ate)
            )
        )
        .scalars()
        .all()
    )


# --------------------------------------------------------------- DUIMP padrão (nota)


async def duimp_padrao_dos_produtos(session: AsyncSession, skus: set[str]) -> dict[str, str]:
    """Mapa SKU (como veio) → DUIMP padrão do PRODUTO (pelo sku_base). SKU sem texto fica de
    fora. Tabela vazia → {} (duas consultas pequenas, a lista de tags e a tabela; sem efeito)."""
    if not any(skus):
        return {}
    tags = await tags_de_envio(session)
    por_base: dict[str, set[str]] = {}
    for s in skus:
        if s and (b := sku_base(s, tags)):
            por_base.setdefault(b, set()).add(s)
    if not por_base:
        return {}
    rows = (
        await session.execute(
            select(ProdutoRegra.sku_base, ProdutoRegra.duimp_padrao).where(
                ProdutoRegra.sku_base.in_(sorted(por_base)),
                ProdutoRegra.duimp_padrao.is_not(None),
            )
        )
    ).all()
    out: dict[str, str] = {}
    for base, texto in rows:
        if texto and texto.strip():
            for s in por_base[base]:
                out[s] = texto.strip()
    return out


async def algum_produto_com_duimp(session: AsyncSession) -> bool:
    """Algum produto tem DUIMP padrão no banco inteiro? (Uma consulta; só espaço não conta.)"""
    tem = select(ProdutoRegra.sku_base).where(func.btrim(ProdutoRegra.duimp_padrao) != "")
    return bool(await session.scalar(select(tem.exists())))


async def regra(session: AsyncSession, base: str) -> ProdutoRegra | None:
    return await session.get(ProdutoRegra, base)


def gravar_campos(
    session: AsyncSession,
    base: str,
    regra: ProdutoRegra | None,
    novos: dict[str, Any],
    ator: UUID,
) -> bool:
    """Os campos do produto em `produto_regras` (o PUT do cadastro e o 1º da regra geral de
    prioridade): cria a linha só com valor de verdade e muda só o que mudou. Devolve se gravou;
    NÃO faz commit."""
    if regra is None:
        # Linha nova só com valor de verdade: apagar o que não existe não cria nada.
        if all(v is None for v in novos.values()):
            return False
        session.add(ProdutoRegra(sku_base=base, atualizado_por=ator, **novos))
        return True
    mudou = {k: v for k, v in novos.items() if getattr(regra, k) != v}
    if not mudou:
        return False
    for k, v in mudou.items():
        setattr(regra, k, v)
    regra.atualizado_por = ator
    regra.atualizado_em = func.now()
    return True


def uuid_ou_none(v: object) -> UUID | None:
    try:
        return UUID(str(v))
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------- M-73: linha e centro de custo


@dataclass(frozen=True)
class LinhaTabela:
    """A linha da Tabela de Preços do produto, como o menu "Categoria de venda" precisa.

    `raiz` = o departamento da linha (Celular, Eletro, Mala… ou o Catálogo); `centro` = o
    Centro de custo dessa raiz (None quando a raiz não é centro, como o Catálogo); `opcoes` = as
    categorias de venda ATIVAS da raiz, na ordem das colunas de margem/frete."""

    produto: PricingProduct
    segmento: Segment | None
    raiz: Segment | None
    centro: CentroCusto | None
    opcoes: list[Segment]


def codigos_da_linha(sku: str | None) -> list[str]:
    """ "dg052,dg053, dg054" → ["dg052", "dg053", "dg054"]."""
    return [c.strip() for c in str(sku or "").split(",") if c.strip()]


async def linha_da_tabela(session: AsyncSession, linha_id: UUID | None) -> LinhaTabela | None:
    """A linha `linha_id` (o `pricing_id` que o ERP acha para o SKU, a mesma linha das Fotos e da
    Embalagem da M-72), lida AGORA do banco. Não existe mais → None."""
    if linha_id is None:
        return None
    produto = await session.get(PricingProduct, linha_id)
    if produto is None:
        return None
    seg = await session.get(Segment, produto.segment_id) if produto.segment_id else None
    if seg is not None and seg.parent_id is None:
        raiz: Segment | None = seg  # linha apontando para a própria raiz (não deveria)
    else:
        raiz = await categorias_venda.raiz_de(session, seg) if seg is not None else None
    centro = None
    opcoes: list[Segment] = []
    if raiz is not None:
        centro = (
            await session.execute(select(CentroCusto).where(CentroCusto.segment_id == raiz.id))
        ).scalar_one_or_none()
        opcoes = [f for f in await categorias_venda.filhas(session, raiz.id) if f.active]
    return LinhaTabela(produto, seg, raiz, centro, opcoes)


def linha_out(linha: LinhaTabela | None) -> dict | None:
    if linha is None:
        return None
    seg, raiz = linha.segmento, linha.raiz
    folha = seg is not None and raiz is not None and seg.id != raiz.id
    return {
        "id": str(linha.produto.id),
        "nome": linha.produto.name,
        "codigos": codigos_da_linha(linha.produto.sku),
        "departamento": raiz.name if raiz is not None else None,
        "centro_custo_id": str(linha.centro.id) if linha.centro is not None else None,
        "centro_custo": linha.centro.nome if linha.centro is not None else None,
        "segment_id": str(seg.id) if seg is not None else None,
        "categoria_venda": seg.name if folha else None,
        "categoria_venda_ativa": bool(seg.active) if folha else None,
        # A posição na raiz (1 a 10 desde a M-93): é o que a coluna "Tabela" da Tabela de Preços
        # manda (o Produtos 2 troca a categoria de venda mandando este número no PATCH).
        "product_type": int(seg.sort_order) + 1 if folha else None,
        # M-187: a Garantia (meses) da linha (0 a 120; 0 = sem garantia; None = não cadastrada),
        # a que o módulo Garantias usa no prazo das vendas. O cadastro do Produtos 2 só mostra.
        "garantia_meses": linha.produto.garantia_meses,
        "opcoes": [
            {"segment_id": str(o.id), "nome": o.name, "product_type": int(o.sort_order) + 1}
            for o in linha.opcoes
        ],
    }


def _sem_acento(texto: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn"
    )


def _chave_nome(texto: str | None) -> str:
    return " ".join(_sem_acento(str(texto or "")).casefold().split())


def _chave_categoria(nome: str | None) -> str:
    """M-203: a chave para achar a Categoria de Cadastros › Produtos pelo nome do ERP — a mesma
    regra do índice único e da contagem de uso (sem olhar maiúsculas nem espaços sobrando)."""
    return " ".join(str(nome or "").split()).casefold()


async def centros_gravados_nas_categorias(session: AsyncSession) -> dict[str, CentroCusto]:
    """M-203: {chave do nome da categoria: centro gravado nela} — as Categorias de
    Cadastros › Produtos (tipo de chave 'categoria') que têm centro de custo."""
    linhas = (
        await session.execute(
            select(ProdutoCadastro.nome, CentroCusto)
            .join(ProdutoCadastroTipo, ProdutoCadastroTipo.id == ProdutoCadastro.tipo_id)
            .join(CentroCusto, CentroCusto.id == ProdutoCadastro.centro_custo_id)
            .where(ProdutoCadastroTipo.chave == CHAVE_CATEGORIA)
        )
    ).all()
    return {_chave_categoria(nome): centro for nome, centro in linhas}


def centro_por_categoria(
    centros: Sequence[CentroCusto],
    categoria: str | None,
    gravados: dict[str, CentroCusto] | None = None,
) -> CentroCusto | None:
    """`centro_da_categoria` sobre os centros já lidos (a lista do Produtos 2 lê uma vez só).
    M-203: `gravados` = `centros_gravados_nas_categorias` — o centro gravado na categoria de
    mesmo nome vence; sem ele, a regra pelo nome (abaixo)."""
    if gravados:
        gravado = gravados.get(_chave_categoria(categoria))
        if gravado is not None:
            return gravado
    cat = _chave_nome(categoria)
    if not cat:
        return None
    achados = [
        c
        for c in centros
        if (nome := _chave_nome(c.nome)) and (cat == nome or cat.startswith(nome + " "))
    ]
    return max(achados, key=lambda c: len(_chave_nome(c.nome)), default=None)


async def centro_da_categoria(session: AsyncSession, categoria: str | None) -> CentroCusto | None:
    """O centro de custo de uma CATEGORIA do produto (Cadastros › Produtos). M-203: primeiro o
    centro GRAVADO na categoria de mesmo nome (Cadastros › Produtos categoria: "Acessórios" →
    Celular); sem ele, o centro cujo nome é a categoria ou o começo dela ("Celular Kit" → Celular,
    "Mala" → Mala; "Acessórios" e "Insumos" sem centro gravado → nenhum). Lido agora: um centro
    criado em Cadastros › Centro de custo vale na hora. Se dois servirem, o de nome mais longo."""
    if not _chave_nome(categoria):
        return None
    centros = list((await session.execute(select(CentroCusto))).scalars())
    gravados = await centros_gravados_nas_categorias(session)
    return centro_por_categoria(centros, categoria, gravados)


@dataclass(frozen=True)
class CentroHerdado:
    centro: CentroCusto | None
    origem: str | None


async def centro_herdado(
    session: AsyncSession, linha: LinhaTabela | None, categoria: str | None
) -> CentroHerdado:
    """O Centro de custo de um produto que está em branco: o departamento que ele já tem,
    CALCULADO na hora e nunca copiado para `produto_regras`.

    1. Com linha na Tabela de Preços: o departamento da linha (a raiz da categoria de venda).
       Raiz que não é centro de custo (o Catálogo) → nenhum.
    2. Sem linha: o da categoria do produto (`centro_da_categoria`)."""
    centro = None if linha is not None else await centro_da_categoria(session, categoria)
    return _herdado(linha, centro, categoria)


def _herdado(
    linha: LinhaTabela | None, centro_da_cat: CentroCusto | None, categoria: str | None
) -> CentroHerdado:
    """A regra de `centro_herdado`, com o centro da categoria já achado (a lista lê tudo de uma
    vez e chama esta mesma função)."""
    if linha is not None:
        if linha.centro is not None:
            return CentroHerdado(linha.centro, "do departamento da linha da tela Vendas")
        if linha.raiz is not None:
            return CentroHerdado(
                None,
                f"a linha da tela Vendas é do {linha.raiz.name}, que não é centro de custo",
            )
        return CentroHerdado(None, "a linha da tela Vendas não tem departamento")
    if centro_da_cat is not None:
        return CentroHerdado(centro_da_cat, f"da categoria {str(categoria).strip()}")
    return CentroHerdado(None, None)


# --------------------------------------------------------------- M-114…M-116: a lista do Produtos 2


@dataclass(frozen=True)
class ItemLista:
    """Um produto da lista do Produtos 2, como o ERP o conhece: o código, a linha da Tabela de
    Preços que o ERP acha para ele (`pricing_id`, texto; o que não é uuid vale como sem linha) e
    a categoria dele no ERP (o nome). Os mesmos `linha` e `categoria` do GET de um produto."""

    sku: str
    linha: str | None = None
    categoria: str | None = None


def _f(d: Decimal | None) -> float | None:
    return None if d is None else float(d)


def _linhas_em_memoria(
    produtos: Sequence[PricingProduct],
    segmentos: dict[UUID, Segment],
    centro_da_raiz: dict[UUID, CentroCusto],
) -> dict[UUID, LinhaTabela]:
    """`linha_da_tabela` para várias linhas lidas de uma vez (sem as opções do menu, que a lista
    não usa): o mesmo segmento, a mesma raiz (`categorias_venda.raiz_de`: o pai, se ele é raiz) e
    o mesmo centro."""
    out: dict[UUID, LinhaTabela] = {}
    for pp in produtos:
        seg = segmentos.get(pp.segment_id) if pp.segment_id else None
        raiz: Segment | None
        if seg is None:
            raiz = None
        elif seg.parent_id is None:
            raiz = seg  # linha apontando para a própria raiz (não deveria)
        else:
            pai = segmentos.get(seg.parent_id)
            raiz = pai if pai is not None and pai.parent_id is None else None
        centro = centro_da_raiz.get(raiz.id) if raiz is not None else None
        out[pp.id] = LinhaTabela(pp, seg, raiz, centro, [])
    return out


async def centros_da_lista(
    session: AsyncSession, itens: Sequence[ItemLista]
) -> dict[str, CentroCusto | None]:
    """M-982 (16/12/2026): SÓ o Centro de custo de cada produto, com a MESMA regra e as mesmas
    peças da `lista` (o `centro_custo` dela; vazio, o `centro_custo_herdado`), sem ler o resto
    (DUIMP, China, fotos…): {SKU como veio: centro} — o escolhido no produto
    (`produto_regras.centro_custo_id`, pela sku_base); vazio, o da linha da tela Vendas (a raiz =
    `centros_custo.segment_id`); sem linha, o da categoria (M-203). Código que não serve de chave
    fica de fora (como os ignorados da lista). Quem chama: services/centro_custo_acesso."""
    tags = await tags_de_envio(session)
    validos = [(item, base) for item in itens if (base := base_valida(item.sku, tags))]
    if not validos:
        return {}
    bases = sorted({b for _, b in validos})
    escolhidos = dict(
        (
            await session.execute(
                select(ProdutoRegra.sku_base, ProdutoRegra.centro_custo_id).where(
                    ProdutoRegra.sku_base.in_(bases), ProdutoRegra.centro_custo_id.is_not(None)
                )
            )
        ).all()
    )
    centros = list((await session.execute(select(CentroCusto))).scalars())
    centro_por_id = {c.id: c for c in centros}
    centro_da_raiz = {c.segment_id: c for c in centros if c.segment_id is not None}
    gravados = await centros_gravados_nas_categorias(session)
    linha_ids = sorted(
        {u for item, _ in validos if item.linha and (u := uuid_ou_none(item.linha))}, key=str
    )
    linhas: dict[UUID, LinhaTabela] = {}
    if linha_ids:
        segmentos = {s.id: s for s in (await session.execute(select(Segment))).scalars()}
        produtos = list(
            (
                await session.execute(
                    select(PricingProduct).where(PricingProduct.id.in_(linha_ids))
                )
            ).scalars()
        )
        linhas = _linhas_em_memoria(produtos, segmentos, centro_da_raiz)
    out: dict[str, CentroCusto | None] = {}
    for item, base in validos:
        escolhido = centro_por_id.get(escolhidos.get(base))
        if escolhido is not None:
            out[item.sku] = escolhido
            continue
        linha = linhas.get(uuid_ou_none(item.linha)) if item.linha else None
        da_categoria = (
            None if linha is not None else centro_por_categoria(centros, item.categoria, gravados)
        )
        out[item.sku] = _herdado(linha, da_categoria, item.categoria).centro
    return out


def _piso_vigente(condicoes: list[ProdutoCondicaoEspecial], hoje: date) -> Decimal | None:
    """O piso da condição que o resumo mostra (a primeira vigente); None = sem condição vigente
    ou condição "sem piso"."""
    vigentes = sorted(
        (c for c in condicoes if c.pedido_ate >= hoje), key=lambda c: (c.pedido_de, c.pedido_ate)
    )
    return vigentes[0].piso if vigentes else None


async def _duimps_herdadas(session: AsyncSession, skus: Sequence[str]) -> dict[str, str] | None:
    """M-228: a DUIMP herdada (o texto da categoria de venda) de todos os códigos numa chamada só,
    a MESMA do GET de um produto (`duimp_herdada`): {SKU minúsculo: texto}. O kit é aberto lá
    dentro, peça a peça, juntando com " | ". Lida num savepoint: se falhar, o erro vai para o
    registro, as outras leituras da lista continuam e a resposta é None (não deu para ler).
    M-277: pela regra das chaves do faturador (`duimp_herdada_da_lista`; desligadas, o texto do
    segmento como antes; com a "Kit pelas peças", o kit herda também a DUIMP padrão das peças).
    A da Importação continua sem contar, mesmo com a "Produto primeiro" ligada, quando o cinza do
    GET passa a mostrá-la (o texto que a nota usa com o campo em branco)."""
    from app.services import nf_emissao_gerar as nf

    try:
        async with session.begin_nested():
            return await nf.duimp_herdada_da_lista(
                session, {s.strip().lower() for s in skus if s and s.strip()}
            )
    except Exception as e:  # noqa: BLE001 — a DUIMP herdada nunca derruba a lista
        logger.warning("produto_lista_duimp_herdada_falhou", err=type(e).__name__, msg=str(e)[:200])
        return None


async def _duimps_do_cadastro(
    session: AsyncSession, skus: Sequence[str], herdadas: dict[str, str] | None
) -> dict[str, str] | None:
    """M-487: o cinza da DUIMP do cadastro (`duimp_herdada` do GET) de todos numa chamada só:
    {SKU minúsculo: texto}. Com as chaves da DUIMP desligadas é o texto que a lista já leu
    (`herdadas`); ligadas, lido à parte num savepoint. None = não deu para ler."""
    from app.services import nf_emissao_gerar as nf

    regra = nf.regra_duimp_em_vigor()
    if not regra.produto_primeiro and not regra.so_produto:
        return herdadas
    try:
        async with session.begin_nested():
            return await nf.duimp_herdada_do_cadastro_lista(
                session, {s.strip().lower() for s in skus if s and s.strip()}
            )
    except Exception as e:  # noqa: BLE001 — o cinza da DUIMP nunca derruba a lista
        logger.warning(
            "produto_lista_duimp_cadastro_falhou", err=type(e).__name__, msg=str(e)[:200]
        )
        return None


def _duimp_tem(
    regra: ProdutoRegra | None, herdadas: dict[str, str] | None, sku: str
) -> bool | None:
    """M-228: tem DUIMP padrão — a do produto (`duimp_padrao`; no kit, só a do kit) ou a herdada,
    como o cadastro (`duimp_padrao` ou `duimp_herdada` com texto). A da Importação não conta.
    None = sem a própria e a herdada não pôde ser lida."""
    if regra is not None and regra.duimp_padrao:
        return True
    if herdadas is None:
        return None
    return bool(herdadas.get(sku.strip().lower()))


async def lista(
    session: AsyncSession,
    itens: Sequence[ItemLista],
    hoje: date,
    escopo_linhas: ColumnElement[bool] | None = None,
) -> tuple[dict[str, dict], list[str]]:
    """O que a lista do Produtos 2 mostra de cada produto, com as regras do cadastro, para todos
    de uma vez: ({SKU como veio: dados}, [SKUs que não servem de chave]).

    Consultas fixas (não crescem com a lista): a lista de tags, `produto_regras` + os nomes das
    cores, as condições do produto (M-122), as condições especiais, os centros de custo, os
    segmentos, as linhas da Tabela de Preços pedidas, (M-142) as
    certificações com a coluna SKU e os "nenhum" e os dados da China da Importação; (M-228) a
    DUIMP herdada, até 3 consultas para a lista inteira, num savepoint; (M-292) a Prioridade de
    estoque, uma consulta de `products` (nenhuma sem prioridade guardada); (M-487) as fotos dos
    quadros Fotos salvado e Fotos medidas, uma consulta, e o cinza da DUIMP do cadastro (com as
    chaves da DUIMP ligadas, até 3 consultas num savepoint; desligadas, o mesmo texto da M-228);
    (M-518/M-525) os kits da lista e se a carga de Vendas está gravada, duas consultas; (M-532) se
    a carga da Origem fiscal está gravada e o cadastro das origens, duas consultas; (M-529) se a
    carga do EAN da linha está gravada, uma consulta.
    `escopo_linhas` = o filtro de quem pede nas linhas (`user_scope`, o mesmo da rota de
    Fotos/Embalagem)."""
    from app.services import produto_certificado as pc
    from app.services import produto_composicao as pcomp
    from app.services import produto_compras_vendas as pcv
    from app.services import produto_ean as pe
    from app.services import produto_modelo_mala as pmm
    from app.services import produto_origem_fiscal as pof
    from app.services import produto_prioridade
    from app.services.certificacao_produto import carregar_ligacoes

    tags = await tags_de_envio(session)
    validos: list[tuple[ItemLista, str]] = []
    ignorados: list[str] = []
    for item in itens:
        base = base_valida(item.sku, tags)
        if base is None:
            ignorados.append(item.sku)
        else:
            validos.append((item, base))
    if not validos:
        return {}, ignorados
    bases = sorted({b for _, b in validos})

    regras = {
        r.sku_base: r
        for r in (
            await session.execute(select(ProdutoRegra).where(ProdutoRegra.sku_base.in_(bases)))
        ).scalars()
    }
    # M-518/M-525 (06/12/2026): os kits da lista (uma consulta) e se a carga da M-525 já está
    # gravada (a Garantia e a Categoria de venda passam a ser as do produto; uma consulta).
    os_kits = await pcv.kits(session, bases)
    carga = await pcv.carga_vendas_gravada(session)
    # M-532: a Origem fiscal (uma consulta para a carga e uma para o cadastro, a lista inteira).
    carga_origem = await pof.carga_gravada(session)
    # M-529: com a carga do EAN gravada, o EAN da linha deixa de ser a reserva (uma consulta).
    carga_ean = await pe.carga_gravada(session)
    origens = await pof.cadastro(session)
    cor_ids = sorted({r.cor_id for r in regras.values() if r.cor_id is not None}, key=str)
    cores = (
        dict(
            (
                await session.execute(
                    select(ProdutoCadastro.id, ProdutoCadastro.nome).where(
                        ProdutoCadastro.id.in_(cor_ids)
                    )
                )
            ).all()
        )
        if cor_ids
        else {}
    )
    # M-122: as condições marcadas de todos (uma consulta), cada produto em ordem A–Z do nome.
    marcadas: dict[str, list[tuple[UUID, str]]] = {}
    for b, cid, nome in (
        await session.execute(
            select(ProdutoRegraCondicao.sku_base, ProdutoCadastro.id, ProdutoCadastro.nome)
            .join(ProdutoCadastro, ProdutoCadastro.id == ProdutoRegraCondicao.condicao_id)
            .where(ProdutoRegraCondicao.sku_base.in_(bases))
        )
    ).all():
        marcadas.setdefault(b, []).append((cid, nome))
    for lista_b in marcadas.values():
        lista_b.sort(key=lambda r: ordem_nome(r[1]))
    conds: dict[str, list[ProdutoCondicaoEspecial]] = {}
    for c in (
        await session.execute(
            select(ProdutoCondicaoEspecial).where(ProdutoCondicaoEspecial.sku_base.in_(bases))
        )
    ).scalars():
        conds.setdefault(c.sku_base, []).append(c)
    centros = list((await session.execute(select(CentroCusto))).scalars())
    centro_por_id = {c.id: c for c in centros}
    centro_da_raiz = {c.segment_id: c for c in centros if c.segment_id is not None}
    # M-203: o centro gravado em cada Categoria (uma consulta para a lista inteira).
    gravados = await centros_gravados_nas_categorias(session)

    linha_ids = sorted(
        {u for item, _ in validos if item.linha and (u := uuid_ou_none(item.linha))}, key=str
    )
    linhas: dict[UUID, LinhaTabela] = {}
    # Os segmentos de uma vez: as linhas (M-115) e a categoria de venda guardada no produto sem
    # linha (M-143).
    segmentos = {s.id: s for s in (await session.execute(select(Segment))).scalars()}
    if linha_ids:
        produtos = list(
            (
                await session.execute(
                    select(PricingProduct).where(
                        PricingProduct.id.in_(linha_ids),
                        escopo_linhas if escopo_linhas is not None else true(),
                    )
                )
            ).scalars()
        )
        linhas = _linhas_em_memoria(produtos, segmentos, centro_da_raiz)
    ligacoes = await carregar_ligacoes(session)  # M-142
    china = await pmm.carregar_china(session)  # uma consulta para a lista inteira
    catalogo = await pcomp.carregar(session, tags)  # M-210: uma consulta para a lista inteira
    # M-228: a DUIMP herdada de todos numa chamada só (até 3 consultas, não cresce com a lista).
    duimps = await _duimps_herdadas(session, [item.sku for item, _ in validos])
    # M-487: o cinza da DUIMP do cadastro e as fotos dos quadros (uma consulta para a lista toda).
    cinzas = await _duimps_do_cadastro(session, [item.sku for item, _ in validos], duimps)
    quadros = {
        (b, q): n
        for b, q, n in (
            await session.execute(
                select(ProdutoMidia.sku_base, ProdutoMidia.quadro, ProdutoMidia.fotos_count).where(
                    ProdutoMidia.sku_base.in_(bases)
                )
            )
        ).all()
    }

    # M-292: a Prioridade de estoque de todos (no máximo uma consulta; nenhuma sem nada guardado).
    prioridades = await produto_prioridade.da_lista(
        session,
        [
            (item.sku, r.prioridade_estoque if (r := regras.get(base)) is not None else None)
            for item, base in validos
        ],
        tags,
    )
    out: dict[str, dict] = {}
    for item, base in validos:
        regra = regras.get(base)
        linha = linhas.get(uuid_ou_none(item.linha)) if item.linha else None
        herdado = _herdado(
            linha,
            None if linha is not None else centro_por_categoria(centros, item.categoria, gravados),
            item.categoria,
        )
        escolhido = (
            centro_por_id.get(regra.centro_custo_id)
            if regra is not None and regra.centro_custo_id is not None
            else None
        )
        seg, raiz = (linha.segmento, linha.raiz) if linha is not None else (None, None)
        folha = seg is not None and raiz is not None and seg.id != raiz.id
        pp = linha.produto if linha is not None else None
        # M-143: sem linha, a categoria guardada no produto, se for da tabela de contas do centro
        # que vale (o escolhido ou o herdado); de outra tabela conta como vazia. M-525: com a carga
        # gravada, sempre a do produto (com linha também; o centro herdado é o da linha).
        venda: Segment | None = seg if folha and not carga else None
        venda_origem = "linha" if venda is not None else None
        if (linha is None or carga) and regra is not None and regra.categoria_venda_id is not None:
            centro_vale = escolhido if escolhido is not None else herdado.centro
            raiz_vale = (
                segmentos.get(centro_vale.segment_id)
                if centro_vale is not None and centro_vale.segment_id is not None
                else None
            )
            guardada = segmentos.get(regra.categoria_venda_id)
            if (
                guardada is not None
                and raiz_vale is not None
                and guardada.parent_id == raiz_vale.id
            ):
                venda, venda_origem = guardada, "produto"
        # M-142: o certificado (pela família) e o modelo, como o cadastro.
        cert = pc.certificado_do_produto(
            item.sku, pp.certificacao_id if pp is not None else None, ligacoes
        ).cert
        modelo = pc.modelo_do_produto(
            cert, regra.modelo if regra is not None else None, pp.model if pp is not None else None
        )
        # M-210: a Composição (a escolhida; senão a reconhecida pelo código no centro que vale) e
        # o Produto modelo, como o GET de um produto.
        centro_vale = escolhido if escolhido is not None else herdado.centro
        composicao = pcomp.composicao_do_produto(
            item.sku,
            base,
            regra.composicao_id if regra is not None else None,
            centro_vale.id if centro_vale is not None else None,
            catalogo,
        )
        produto_modelo = (
            catalogo.modelos.get(regra.produto_modelo_id)
            if regra is not None and regra.produto_modelo_id is not None
            else None
        )
        do_produto = conds.get(base, [])
        piso = _piso_vigente(do_produto, hoje)
        resumo = resumo_condicao(do_produto, hoje)
        condicoes_produto = marcadas.get(base, [])
        out[item.sku] = {
            "sku_base": base,
            "cor_id": str(regra.cor_id) if regra is not None and regra.cor_id else None,
            "cor": cores.get(regra.cor_id) if regra is not None and regra.cor_id else None,
            # M-122: as condições do produto (Avulso, Novo, Salvado…), A–Z; [] = nenhuma.
            "condicao_ids": [str(i) for i, _ in condicoes_produto],
            "condicao_nomes": [n for _, n in condicoes_produto],
            "margem_min": _f(regra.margem_min) if regra is not None else None,
            # M-537: sem margem herdada (a chave fica, sempre vazia).
            "margem_min_herdada": None,
            "centro_custo": escolhido.nome if escolhido is not None else None,
            "centro_custo_herdado": herdado.centro.nome if herdado.centro is not None else None,
            "tem_linha": linha is not None,
            # M-143: com linha, a da linha; sem linha, a guardada no produto (origem "produto").
            "categoria_venda": venda.name if venda is not None else None,
            "categoria_venda_ativa": bool(venda.active) if venda is not None else None,
            "categoria_venda_origem": venda_origem,
            # M-210: a Composição e o Produto modelo (os mesmos campos do GET de um produto).
            **pcomp.campos(composicao, produto_modelo),
            # M-142: o que as caixas Modelo, Certificado, Número e Validade do cadastro mostram.
            # M-210 item 5: é o "Modelo do certificado" — vazio sem certificado.
            "modelo": modelo.valor,
            "modelo_origem": modelo.origem,
            # Modelo da mala (30/11/2026): o modelo da linha da Tabela de Preços (o que
            # `modelo_do_produto` recebe) e os dados da China — {"modelo", "cor", "fornecedor"} ou
            # None quando a Importação não sabe.
            "modelo_linha": pc.modelo_linha(pp),
            "china": china.do_produto(item.sku).out(),
            "certificado": (pc.tipo(cert) or None) if cert is not None else None,
            "certificado_numero": ((cert.numero or "").strip() or None) if cert else None,
            "certificado_validade": pc.validade(cert) if cert is not None else None,
            "condicao_resumo": resumo,
            "condicao_vigente": resumo != "—",
            "condicao_piso": _f(piso),
            "fotos_count": pp.fotos_count if pp is not None else None,
            # M-128 (28/11/2026): os vídeos da mesma pasta, para o selo "2 vídeos" (só vídeo) e a
            # dica "Abrir as fotos: 3 fotos e 4 vídeos". Só leitura; `foto` não muda (vídeo não
            # conta nele).
            "videos_count": pp.videos_count if pp is not None else None,
            "foto": bool(pp is not None and (pp.fotos_count or 0) > 0),
            # M-529 (06/12/2026): a linha tem pasta de fotos no MEGA (o caminho ou o link), para o
            # "Sem pasta" do filtro Fotos do Layout do Produtos 2 (o filtro Mídias da sub-aba
            # Produtos da tela Vendas, que sai). A mesma regra da sub-aba e do cadastro: sem linha,
            # False.
            "fotos_pasta": bool(
                pp is not None and ((pp.fotos_path or "").strip() or (pp.fotos_url or "").strip())
            ),
            "embalagem": bool(pp is not None and (pp.embalagens_path or "").strip()),
            "embalagens_count": pp.embalagens_count if pp is not None else None,
            # M-228 (02/12/2026), para as colunas e os filtros do Layout: a Garantia (meses) da
            # linha da Tabela de Preços (0 é 0; sem linha ou sem prazo = None); se tem DUIMP padrão
            # (a própria ou a herdada, como o cadastro; None = a herdada não pôde ser lida); e as
            # medidas do Anúncio (cm e kg; None = vazio), como o GET de um produto.
            # M-525 (06/12/2026): com a carga de Vendas gravada, a digitada no produto
            # (`garantia_origem` "produto"); antes, a da linha ("linha"; None sem linha).
            "garantia_meses": (
                (regra.garantia_meses if regra is not None else None)
                if carga
                else (pp.garantia_meses if pp is not None else None)
            ),
            "garantia_origem": "produto" if carga else ("linha" if pp is not None else None),
            # M-518/M-525/M-530 (06/12/2026): os interruptores (sem registro = os padrões: Compras
            # Não, Vendas Sim) e se o número é kit (Compras não liga; o Excel mostra "—").
            "compras": bool(regra.compras) if regra is not None else False,
            "compras_kit": base in os_kits,
            "vendas": bool(regra.vendas) if regra is not None else True,
            "duimp_tem": _duimp_tem(regra, duimps, item.sku),
            **{c: _f(getattr(regra, c)) if regra is not None else None for c in MEDIDAS_ANUNCIO},
            # M-292 (02/12/2026): a Prioridade de estoque ("sp"), pela regra do cadastro; None sem
            # prioridade, no kit, no produto que já é da tag e no inativo.
            "prioridade_estoque": prioridades.get(item.sku),
            # M-487 (05/12/2026), para o Excel: os mesmos do GET de um produto. `duimp_herdada` =
            # o cinza (None sem cinza ou sem leitura); as fotos dos quadros, None sem pasta ou
            # nunca contadas.
            "ean_efetivo": pe.efetivo(
                regra.ean if regra is not None else None,
                None if carga_ean else pe.ean_da_linha(pp, item.sku),
            ).valor,
            "ncm": regra.ncm if regra is not None else None,
            "duimp_padrao": regra.duimp_padrao if regra is not None else None,
            "duimp_herdada": cinzas.get(item.sku.strip().lower()) if cinzas is not None else None,
            "produto_modelo_fabricante": (
                regra.produto_modelo_fabricante if regra is not None else None
            ),
            "videos_medidas_url": regra.videos_medidas_url if regra is not None else None,
            "fotos_salvado_count": quadros.get((base, "salvado")),
            "fotos_medidas_count": quadros.get((base, "medidas")),
            # M-532 (06/12/2026): a Origem fiscal, como o GET de um produto.
            **pof.campos(regra.origem_fiscal if regra is not None else None, carga_origem, origens),
        }
    return out, ignorados


async def bases_com_composicao_reconhecida(
    session: AsyncSession, itens: Sequence[ItemLista], composicao_id: UUID
) -> set[str]:
    """M-208/M-210 (01/12/2026): os códigos (sem a tag de envio) dos kits que MOSTRAM esta
    composição RECONHECIDA pelo código — a mesma conta da `lista` e do GET de um produto: sem
    composição escolhida no código, a do centro que vale (o escolhido; senão o herdado — a linha da
    Tabela de Preços ou a categoria) cuja estrutura é igual a tudo o que vem depois do produto
    principal, sem as tags (services/produto_composicao.composicao_do_produto). `itens` = os kits do
    ERP com a linha e a categoria de cada um, como a lista do Produtos 2 manda. Sem escopo de quem
    pede: é a lixeira de Cadastros (só administrador), que olha todos os produtos."""
    from app.services import produto_composicao as pcomp

    tags = await tags_de_envio(session)
    catalogo = await pcomp.carregar(session, tags)
    alvo = catalogo.composicoes.get(composicao_id)
    estrutura = pcomp.normalizar_estrutura(alvo.estrutura, tags) if alvo is not None else None
    if alvo is None or alvo.centro_custo_id is None or estrutura is None:
        return set()
    # Só os kits cujo código termina, depois do produto principal, exatamente nesta estrutura.
    candidatos = [
        (item, base)
        for item in itens
        if (base := base_valida(item.sku, tags)) is not None
        and pcomp.resto_do_codigo(base) == estrutura
    ]
    if not candidatos:
        return set()
    bases = sorted({b for _, b in candidatos})
    regras = {
        r.sku_base: r
        for r in (
            await session.execute(select(ProdutoRegra).where(ProdutoRegra.sku_base.in_(bases)))
        ).scalars()
    }
    centros = list((await session.execute(select(CentroCusto))).scalars())
    centro_por_id = {c.id: c for c in centros}
    centro_da_raiz = {c.segment_id: c for c in centros if c.segment_id is not None}
    gravados = await centros_gravados_nas_categorias(session)
    linha_ids = sorted(
        {u for item, _ in candidatos if item.linha and (u := uuid_ou_none(item.linha))}, key=str
    )
    linhas: dict[UUID, LinhaTabela] = {}
    if linha_ids:
        segmentos = {s.id: s for s in (await session.execute(select(Segment))).scalars()}
        produtos = list(
            (
                await session.execute(
                    select(PricingProduct).where(PricingProduct.id.in_(linha_ids))
                )
            ).scalars()
        )
        linhas = _linhas_em_memoria(produtos, segmentos, centro_da_raiz)
    achados: set[str] = set()
    for item, base in candidatos:
        regra = regras.get(base)
        linha = linhas.get(uuid_ou_none(item.linha)) if item.linha else None
        herdado = _herdado(
            linha,
            None if linha is not None else centro_por_categoria(centros, item.categoria, gravados),
            item.categoria,
        )
        escolhido = (
            centro_por_id.get(regra.centro_custo_id)
            if regra is not None and regra.centro_custo_id is not None
            else None
        )
        centro_vale = escolhido if escolhido is not None else herdado.centro
        composicao = pcomp.composicao_do_produto(
            item.sku,
            base,
            regra.composicao_id if regra is not None else None,
            centro_vale.id if centro_vale is not None else None,
            catalogo,
        )
        if (
            composicao.origem == pcomp.ORIGEM_RECONHECIDA
            and composicao.cadastro is not None
            and composicao.cadastro.id == composicao_id
        ):
            achados.add(base)
    return achados
