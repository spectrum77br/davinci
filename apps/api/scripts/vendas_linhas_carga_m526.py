"""M-526 — as linhas da tela Vendas passam a nascer do cadastro (Produtos 2), mantendo o id das
linhas de hoje. Migração das linhas: SIMULA por padrão (06/12/2026).

Pedido do dono (05/12/2026): "Se o produto tiver a mesma descrição, o mesmo custo, a mesma condição
e a mesma categoria de venda, ele mostra um único produto (só muda a cor)." Base: P-522 e P-524.

A REGRA (itens 1–4) e o CASAMENTO (item 5) estão em services/pricing/linhas_do_cadastro (funções
puras: `agrupar` e `planejar`). Aqui: ler o cadastro e as linhas, mostrar o que muda (item 6) e, com
--gravar, gravar.

DE ONDE VEM CADA CAMPO (o que o Produtos 2 mostra):
  * Código, Nome, Formato (Tipo kit = Composto), Situação, Categoria e Custo: o CSV de produtos do
    ERP, pedido ao serviço erp pela rede interna (GET /api/erp-local/products.csv,
    settings.erp_interno_url — a mesma leitura da M-513) ou lido de --produtos-csv. Custo = a
    coluna "Custo inicial" (o cost_price, o que a coluna Custo da lista mostra).
  * Centro de custo, Cor, Condição, Produto modelo, Composição, Categoria de venda, Garantia e
    Vendas: produto_regras.lista (a função da lista do Produtos 2), com a linha achada como o ERP
    acha (importacao_estoque.linha_do_codigo). A Categoria de venda e a Garantia são as do produto
    desde a carga da M-525: sem ela gravada o roteiro PARA.
  * Descrição: o título limpo da lista e do Excel (estoque_movimentacao.titulo_limpo, com a Cor, a
    Condição, os dados da China e a regra da mala da M-515).

SIMULAR (o padrão): conexão com default_transaction_read_only=on (o banco recusa qualquer escrita).
Por departamento: linhas antes/depois (com o que o Excel de 05/12 esperava), o de-para, os códigos
que mudam de linha, os cost_kit que mudam, os códigos em duas linhas, o preço por código e conta
antes × depois (toda diferença), os anúncios ativos que ficam sem linha ou trocam de linha e, à
parte, as linhas que seriam desativadas COM anúncio ativo, preço fixado ou cartão da Conferência —
essas NÃO são desativadas sem --desativar-protegidas. Número com mais de uma Descrição: PARADO
(lista; nada é gravado). --csv grava tudo (uma linha por diferença, ";", para o Excel).
"Anúncio ativo" = vínculo vivo (sem morto_desde) e não encerrado nem inativo.

GRAVAR (--gravar), numa transação só (ou entra tudo, ou nada):
  a) trava TODAS as linhas de pricing_products (FOR UPDATE, na ordem do id) e relê: se alguma mudou
     desde a leitura, para (nada gravado; rode de novo);
  b) CÓPIA COMPLETA de pricing_products em pricing_products_backup_m526_<AAAAMMDD> (cada linha
     inteira em jsonb e o que a carga fez com ela; "backup" no nome = fora do gatilho do Histórico);
  c) grava: reaproveitada (o mesmo id: troca sku, name, segment_id, garantia_meses, cost_kit*), nova
     (dono = o mais comum das linhas do departamento; department vazio, como o POST da tela) e
     desativada (is_active falso; nunca apaga);
  d) Histórico como sistema, um evento por linha, com a ação "Carga das linhas de Vendas pelo
     cadastro (M-526)" e, quando um código muda de linha, de onde ele veio;
  e) commit.

DESFAZER (--desfazer; com --gravar desfaz), pela cópia, da mais nova para a mais velha: a linha
que está como a carga deixou volta ao que era (sku, name, segment_id, garantia_meses, cost_kit*,
is_active); a linha que a carga criou é apagada se nada pendurou nela (senão, desativada e listada);
a que alguém mexeu depois NÃO é mexida (listada). Histórico: "Desfeito — …".

Uso (contêiner avulso da API, que aguenta publicação):
    cd /opt/davinci && docker compose -f docker-compose.yml -f docker-compose.prod.yml \\
      run --rm --no-deps -T api python -m scripts.vendas_linhas_carga_m526
  --simular                  só mostra (o padrão)
  --gravar                   grava (com a cópia antes)
  --desativar-protegidas     desativa também as linhas com anúncio/preço fixado/Conferência
  --desfazer                 mostra o que voltaria; com --gravar, desfaz
  --copia NOME               a cópia do desfazer (sem ela, a única que existe)
  --produtos-csv ARQ         o CSV de produtos do ERP (sem ele, pede ao serviço erp)
  --csv ARQ                  grava também tudo em CSV (";", para o Excel)
  --tudo                     mostra as listas inteiras no terminal (sem ele, as primeiras)
"""

# ruff: noqa: T201, S608 — a saída é o terminal; o SQL montado só usa o schema da configuração e
# o nome fixo da cópia (conferido por regex), nunca texto de fora.

from __future__ import annotations

import argparse
import asyncio
import csv
import io
import json
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.db as _db
from app.config import get_settings
from app.historico import sistema as historico_sistema
from app.historico.sql import TETO_POR_PEDIDO
from app.models import (
    CentroCusto,
    PricingAccount,
    PricingConferencia,
    PricingConferenciaMargemProduto,
    PricingOverride,
    PricingProduct,
    Product,
    ProductLink,
    ProdutoRegra,
    Segment,
)
from app.models.pricing import CANAL_CATALOGO
from app.models.pricing_conferencia import SITUACAO_CONFERIDA
from app.services import produto_compras_vendas as pcv
from app.services import produto_regras as pregras
from app.services.estoque_movimentacao import titulo_limpo, titulo_norm
from app.services.importacao_estoque import (
    centro_do_produto,
    ler_indice_de_linhas,
    linha_do_codigo,
)
from app.services.pricing import linhas_do_cadastro as ldc
from app.services.pricing.calc import calculate
from app.services.pricing.estoque_linha import pecas_da_linha
from app.services.produto_composicao import ordem_natural
from app.services.sku_tag_envio import tags_de_envio
from scripts.produto_fabricante_carga_m513 import (
    CargaError,
    _sem_protecao,
    buscar_produtos_do_erp,
)

MOTIVO = "Carga das linhas de Vendas pelo cadastro (M-526)"
MOTIVO_DESFAZER = f"Desfeito — {MOTIVO}"
POR_EVENTO = TETO_POR_PEDIDO  # linhas por evento do Histórico no desfazer
PREFIXO_COPIA = "pricing_products_backup_m526_"
ESPERA_TRAVA = "10s"
_SP = ZoneInfo("America/Sao_Paulo")
# O Excel de 05/12 (Prévia 102), para comparar com o "depois".
ESPERADO = {"celular": "60 (+1)", "mala": "177", "eletro": "14"}
NOMES = {"celular": "Celular", "mala": "Mala", "eletro": "Eletro"}
MOSTRAR = 40  # itens por lista no terminal (sem --tudo)
STATUS_MORTO = ("closed", "inactive")

# As seções da saída (também a coluna "Seção" do CSV).
S_DEPARA = "de-para"
S_MUDAM = "código muda de linha"
S_SAEM = "código sai da tela Vendas"
S_DUAS = "código em duas linhas hoje"
S_CUSTO_KIT = "cost_kit muda"
S_PRECO = "preço muda"
S_ANUNCIO_SEM = "anúncio ativo fica sem linha"
S_ANUNCIO_TROCA = "anúncio ativo troca de linha"
S_PROTEGIDA = "linha protegida (não desativo sem ok)"
S_LISTA = "lista"
S_FORA = "fora da tela Vendas"
S_PARADA = "PARADA"


# --------------------------------------------------------------- o cadastro do ERP


@dataclass(frozen=True)
class ProdutoErp:
    sku: str
    nome: str
    tipo: str  # simple / kit / service
    situacao: str  # active / inactive / deleted ("" = ativo, como a tela)
    categoria: str = ""
    custo: Decimal | None = None

    @property
    def ativo(self) -> bool:
        return self.situacao in ("", "active")


def _decimal(v: str) -> Decimal | None:
    t = v.strip()
    if not t:
        return None
    if "," in t and "." not in t:
        t = t.replace(",", ".")
    try:
        return Decimal(t)
    except InvalidOperation:
        return None


def ler_produtos_csv(texto: str) -> list[ProdutoErp]:
    """O CSV de produtos do ERP (";", UTF-8, com ou sem BOM) → os produtos, com o Custo ("Custo
    inicial"). Precisa das colunas Código, Descrição, Tipo e Situação."""
    leitor = csv.reader(io.StringIO(texto.lstrip("\ufeff")), delimiter=";")
    cabecalho = next(leitor, None) or []
    indice = {c.strip().casefold(): i for i, c in enumerate(cabecalho)}
    faltam = [c for c in ("código", "descrição", "tipo", "situação") if c not in indice]
    if faltam:
        raise CargaError(
            "O CSV não tem as colunas Código, Descrição, Tipo e Situação (é o CSV de produtos do "
            "ERP, separado por ponto e vírgula). Nada foi gravado."
        )

    def _col(linha: list[str], nome: str) -> str:
        i = indice.get(nome)
        return _sem_protecao(linha[i]).strip() if i is not None and i < len(linha) else ""

    out: list[ProdutoErp] = []
    for linha in leitor:
        sku = _col(linha, "código")
        if not sku:
            continue
        out.append(
            ProdutoErp(
                sku=sku,
                nome=_col(linha, "descrição"),
                tipo=_col(linha, "tipo").casefold(),
                situacao=_col(linha, "situação").casefold(),
                categoria=_col(linha, "categoria").split(" > ")[-1].strip(),
                custo=_decimal(_col(linha, "custo inicial")),
            )
        )
    return out


async def _raizes_dos_centros(session: AsyncSession) -> dict[str, str]:
    """{nome do centro (titulo_norm): slug da raiz dele}."""
    linhas = (
        await session.execute(
            select(CentroCusto.nome, Segment.slug).outerjoin(
                Segment, Segment.id == CentroCusto.segment_id
            )
        )
    ).all()
    return {titulo_norm(n): s for n, s in linhas if s}


async def carregar_codigos(
    session: AsyncSession, produtos: Sequence[ProdutoErp]
) -> list[ldc.Codigo]:
    """Cada código do ERP com o que a regra olha. Só LEITURA, número fixo de consultas."""
    tags = await tags_de_envio(session)
    indice = await ler_indice_de_linhas(session)
    validos: list[tuple[ProdutoErp, str]] = []
    for p in produtos:
        if p.tipo == "service":
            continue
        base = pregras.base_valida(p.sku, tags)
        if base:
            validos.append((p, base))
    ativos = [(p, b) for p, b in validos if p.ativo]
    itens = [
        pregras.ItemLista(p.sku, linha_do_codigo(indice, p.sku), p.categoria or None)
        for p, _ in ativos
    ]
    dados, _ = await pregras.lista(session, itens, datetime.now(_SP).date())
    bases = sorted({b for _, b in ativos})
    categorias: dict[str, UUID | None] = (
        dict(
            (
                await session.execute(
                    select(ProdutoRegra.sku_base, ProdutoRegra.categoria_venda_id).where(
                        ProdutoRegra.sku_base.in_(bases)
                    )
                )
            ).all()
        )
        if bases
        else {}
    )
    seg_da_linha = {
        str(i): s
        for i, s in (await session.execute(select(PricingProduct.id, PricingProduct.segment_id)))
    }
    raizes = await _raizes_dos_centros(session)
    out: list[ldc.Codigo] = []
    for p, b in validos:
        kit = p.tipo == "kit"
        if not p.ativo:
            out.append(ldc.Codigo(p.sku, b, ativo=False, kit=kit, descricao=p.nome, custo=p.custo))
            continue
        d = dados.get(p.sku) or {}
        centro = centro_do_produto(d)
        origem = d.get("categoria_venda_origem")
        if origem == "produto":
            categoria_id = categorias.get(b)
        elif origem == "linha":
            categoria_id = seg_da_linha.get(linha_do_codigo(indice, p.sku) or "")
        else:
            categoria_id = None
        condicoes = list(d.get("condicao_nomes") or [])
        descricao = titulo_limpo(
            p.nome,
            d.get("cor"),
            condicoes,
            d.get("china"),
            {"modelo": d.get("produto_modelo"), "centro": centro, "composto": kit},
        )
        out.append(
            ldc.Codigo(
                codigo=p.sku,
                numero=b,
                ativo=True,
                kit=kit,
                vendas=bool(d.get("vendas", True)),
                centro=centro,
                departamento=ldc.departamento_do_centro(centro, raizes.get(titulo_norm(centro))),
                descricao=descricao,
                produto_modelo=d.get("produto_modelo"),
                custo=p.custo,
                condicao=tuple(condicoes),
                categoria_id=categoria_id,
                categoria=d.get("categoria_venda"),
                composicao=d.get("composicao"),
                garantia_meses=d.get("garantia_meses"),
            )
        )
    return out


# --------------------------------------------------------------- as linhas e o que pendura nelas


@dataclass
class Leitura:
    """O que o plano leu do banco (fora o cadastro)."""

    linhas: list[ldc.LinhaHoje]
    preco_catalogo: dict[UUID, Decimal | None]
    raiz_de: dict[UUID, str]  # segmento → slug da raiz
    tipo_de: dict[UUID, int]  # folha → posição (product_type 1..10)
    nome_seg: dict[UUID, str]
    contas: dict[str, list[PricingAccount]] = field(default_factory=dict)
    contas_por_id: dict[UUID, PricingAccount] = field(default_factory=dict)
    overrides: dict[tuple[UUID, UUID], PricingOverride] = field(default_factory=dict)
    # (integração, anúncio, variação, sku) dos anúncios ativos
    anuncios: list[tuple[UUID, str, str | None, str]] = field(default_factory=list)
    carga_m525: bool = True

    def linha(self, lid: UUID) -> ldc.LinhaHoje:
        return next(x for x in self.linhas if x.id == lid)


async def _segmentos(session: AsyncSession) -> tuple[dict[UUID, str], dict[UUID, int], dict]:
    segs = {s.id: s for s in (await session.execute(select(Segment))).scalars()}
    raiz_de: dict[UUID, str] = {}
    tipo_de: dict[UUID, int] = {}
    for s in segs.values():
        if s.parent_id is None:
            raiz_de[s.id] = s.slug
            continue
        pai = segs.get(s.parent_id)
        if pai is not None and pai.parent_id is None:
            raiz_de[s.id] = pai.slug
            tipo_de[s.id] = int(s.sort_order) + 1
    return raiz_de, tipo_de, {i: s.name for i, s in segs.items()}


def _texto_enum(v) -> str | None:
    if v is None:
        return None
    return getattr(v, "value", v)


async def _ler_linhas(
    session: AsyncSession, raiz_de: Mapping[UUID, str], *, travar: bool = False
) -> tuple[list[ldc.LinhaHoje], dict[UUID, Decimal | None]]:
    t = PricingProduct.__table__
    q = select(
        t.c.id,
        t.c.user_id,
        t.c.sku,
        t.c.name,
        t.c.segment_id,
        t.c.department,
        t.c.garantia_meses,
        *(t.c[f"cost_kit{k}"] for k in ldc.KITS),
        t.c.is_active,
        t.c.preco_catalogo,
    ).order_by(t.c.id)
    if travar:
        q = q.with_for_update()
    linhas: list[ldc.LinhaHoje] = []
    catalogo: dict[UUID, Decimal | None] = {}
    for r in (await session.execute(q)).all():
        linhas.append(
            ldc.LinhaHoje(
                id=r.id,
                departamento=raiz_de.get(r.segment_id) if r.segment_id else None,
                sku=r.sku,
                name=r.name,
                segment_id=r.segment_id,
                garantia_meses=r.garantia_meses,
                custos=tuple(r._mapping[f"cost_kit{k}"] for k in ldc.KITS),
                ativa=bool(r.is_active),
                user_id=r.user_id,
                department=_texto_enum(r.department),
            )
        )
        catalogo[r.id] = r.preco_catalogo
    return linhas, catalogo


async def _contas(session: AsyncSession, raiz_de: Mapping[UUID, str]) -> list[PricingAccount]:
    """As colunas da grade de cada departamento (sem loja/integração arquivada; a coluna de
    catálogo só com a base): a régua do /grid (routers/pricing)."""
    from app.routers.pricing import _exclude_archived_accounts, _so_filhas_com_base

    stmt = _exclude_archived_accounts(select(PricingAccount)).order_by(
        PricingAccount.sort_order, PricingAccount.name
    )
    return list(_so_filhas_com_base((await session.execute(stmt)).scalars().all()))


async def ler_tudo(session: AsyncSession) -> Leitura:
    raiz_de, tipo_de, nome_seg = await _segmentos(session)
    linhas, catalogo = await _ler_linhas(session, raiz_de)
    leitura = Leitura(linhas, catalogo, raiz_de, tipo_de, nome_seg)
    for conta in await _contas(session, raiz_de):
        leitura.contas_por_id[conta.id] = conta
        d = raiz_de.get(conta.segment_id)
        if d in ldc.DEPARTAMENTOS:
            leitura.contas.setdefault(d, []).append(conta)
    leitura.overrides = {
        (o.pricing_product_id, o.pricing_account_id): o
        for o in (await session.execute(select(PricingOverride))).scalars()
    }
    leitura.anuncios = [
        (i, e, v, s)
        for i, e, v, s in (
            await session.execute(
                select(
                    ProductLink.integration_id,
                    ProductLink.external_id,
                    ProductLink.variation_id,
                    Product.sku,
                )
                .join(Product, Product.id == ProductLink.product_id)
                .where(
                    ProductLink.morto_desde.is_(None),
                    func.coalesce(ProductLink.anuncio_status, "").not_in(STATUS_MORTO),
                )
            )
        ).all()
        if s
    ]
    leitura.carga_m525 = await pcv.carga_vendas_gravada(session)
    return leitura


def _integracoes(leitura: Leitura, dept: str) -> set[UUID]:
    return {c.integration_id for c in leitura.contas.get(dept, ()) if c.integration_id}


def anuncios_antes(leitura: Leitura) -> dict[str, list[tuple[int, list[str]]]]:
    """Por departamento: (índice do anúncio, linhas de hoje que mandam preço para ele)."""
    out: dict[str, list[tuple[int, list[str]]]] = {}
    for d in ldc.DEPARTAMENTOS:
        indice = ldc.IndiceLinhas(
            d,
            [
                (str(linha.id), linha.codigos)
                for linha in leitura.linhas
                if linha.ativa and linha.departamento == d
            ],
        )
        integs = _integracoes(leitura, d)
        out[d] = [
            (n, indice.anuncio(sku))
            for n, (integ, _, _, sku) in enumerate(leitura.anuncios)
            if integ in integs
        ]
    return out


async def ler_protecoes(
    session: AsyncSession, leitura: Leitura, antes: Mapping[str, list[tuple[int, list[str]]]]
) -> dict[UUID, list[str]]:
    """Linha → por que não desativar sem ok: anúncio ativo, preço fixado, cartão da Conferência."""
    motivos: dict[UUID, list[str]] = defaultdict(list)
    com_anuncio: Counter = Counter()
    for pares in antes.values():
        for _, linhas in pares:
            com_anuncio.update(linhas)
    for lid, n in com_anuncio.items():
        motivos[UUID(lid)].append(f"anúncio ativo ({n})")
    fixado: Counter = Counter()
    vermelho: Counter = Counter()
    for (pid, _), o in leitura.overrides.items():
        status = _texto_enum(o.cell_status)
        if o.price_override is not None or status in ("manual", "locked"):
            fixado[pid] += 1
        if status in ("error", "no_link"):
            vermelho[pid] += 1
    for pid, n in fixado.items():
        motivos[pid].append(f"preço fixado ({n} contas)")
    conferidas = dict(
        (
            await session.execute(
                select(PricingConferencia.pricing_product_id, func.count())
                .where(PricingConferencia.situacao == SITUACAO_CONFERIDA)
                .group_by(PricingConferencia.pricing_product_id)
            )
        ).all()
    )
    margem = set(
        (
            await session.execute(select(PricingConferenciaMargemProduto.pricing_product_id))
        ).scalars()
    )
    for linha in leitura.linhas:
        partes = []
        if conferidas.get(linha.id):
            partes.append(f"{conferidas[linha.id]} conferidas")
        if vermelho.get(linha.id):
            partes.append(f"{vermelho[linha.id]} cartões vermelhos")
        if linha.id in margem:
            partes.append("margem própria")
        if partes:
            motivos[linha.id].append(f"cartão da Conferência ({', '.join(partes)})")
    return dict(motivos)


# --------------------------------------------------------------- o que muda (item 6)


@dataclass
class Item:
    """Uma linha da saída e do CSV."""

    departamento: str
    secao: str
    codigos: str = ""
    antes: str = ""
    depois: str = ""
    conta: str = ""
    valor_antes: str = ""
    valor_depois: str = ""
    detalhe: str = ""

    def texto(self) -> str:
        partes = [p for p in (self.codigos, self.conta) if p]
        miolo = f"{self.antes} → {self.depois}" if (self.antes or self.depois) else ""
        valores = (
            f"{self.valor_antes} → {self.valor_depois}"
            if (self.valor_antes or self.valor_depois)
            else ""
        )
        return "  " + " | ".join([*partes, *(x for x in (miolo, valores, self.detalhe) if x)])


@dataclass
class Relatorio:
    plano: ldc.Plano
    itens: list[Item] = field(default_factory=list)
    contagens: dict[str, dict[str, int]] = field(default_factory=dict)

    def de(self, dept: str, secao: str) -> list[Item]:
        return [i for i in self.itens if i.departamento == dept and i.secao == secao]


def _brl(v: Decimal | None) -> str:
    return "—" if v is None else f"{Decimal(v):.2f}".replace(".", ",")


def _nome_hoje(leitura: Leitura, lid: UUID) -> str:
    """O nome da linha como está hoje."""
    return f"“{leitura.linha(lid).name}”"


def _nome(leitura: Leitura, plano: ldc.Plano, chave: str | None) -> str:
    """O nome da linha depois da carga (a nova, com "(nova)")."""
    if chave is None:
        return "(sem linha)"
    m = plano.da_chave().get(chave)
    if m is not None and m.acao in (ldc.REAPROVEITAR, ldc.CRIAR):
        return f"“{m.valor('name')}”" + (" (nova)" if m.acao == ldc.CRIAR else "")
    try:
        return f"“{leitura.linha(UUID(chave)).name}”"
    except (ValueError, StopIteration):
        return chave


def _rotulo_conta(c: PricingAccount) -> str:
    return f"{c.name} (kit {c.kit_number or 1}{', catálogo' if c.canal == CANAL_CATALOGO else ''})"


def _produto_depois(m: ldc.Mudanca, leitura: Leitura) -> SimpleNamespace:
    return SimpleNamespace(
        **{f"cost_kit{k}": m.valor(f"cost_kit{k}") for k in ldc.KITS},
        preco_catalogo=leitura.preco_catalogo.get(m.linha.id) if m.linha is not None else None,
    )


def _produto_antes(linha: ldc.LinhaHoje, leitura: Leitura) -> SimpleNamespace:
    return SimpleNamespace(
        **{f"cost_kit{k}": linha.custos[k - 1] for k in ldc.KITS},
        preco_catalogo=leitura.preco_catalogo.get(linha.id),
    )


def _preco(conta: PricingAccount, produto, override, tipo, leitura: Leitura) -> Decimal | None:
    base = leitura.contas_por_id.get(conta.conta_base_id) if conta.canal == CANAL_CATALOGO else None
    return calculate(conta, produto, override, tipo, conta_base=base).price


def montar_relatorio(
    plano: ldc.Plano, leitura: Leitura, antes_anuncios: Mapping[str, list[tuple[int, list[str]]]]
) -> Relatorio:
    rel = Relatorio(plano)
    res = plano.resultado
    add = rel.itens.append
    por_id = {linha.id: linha for linha in leitura.linhas}
    for p in plano.paradas:
        add(Item("", S_PARADA, detalhe=p))
    for rotulo, linhas in res.listas.items():
        for t in linhas:
            add(Item("", S_LISTA, antes=rotulo, detalhe=t))
    fora_por_motivo: dict[str, list[str]] = defaultdict(list)
    for numero, motivo in res.fora.items():
        if motivo != ldc.FORA_INATIVO:
            fora_por_motivo[motivo].append(numero)
    for motivo, nums in sorted(fora_por_motivo.items()):
        nums.sort(key=ordem_natural)
        add(Item("", S_FORA, codigos=", ".join(nums), detalhe=f"{motivo} ({len(nums)})"))

    for d in ldc.DEPARTAMENTOS:
        muds = [m for m in plano.mudancas if m.departamento == d]
        conta = Counter(m.acao for m in muds)
        antes_n = sum(1 for linha in leitura.linhas if linha.ativa and linha.departamento == d)
        depois_n = sum(conta[a] for a in (ldc.REAPROVEITAR, ldc.CRIAR, ldc.PROTEGIDA, ldc.SEGURADA))
        rel.contagens[d] = {"antes": antes_n, "depois": depois_n, **conta}
        # De-para.
        for m in sorted(muds, key=lambda m: (m.acao, m.valor("name") or "")):
            if m.acao == ldc.REAPROVEITAR:
                partes = []
                for col in ldc.COLUNAS:
                    if col in m.novos and col not in ("is_active",):
                        partes.append(_mudou(col, m, leitura))
                add(
                    Item(
                        d,
                        S_DEPARA,
                        antes=f"[{ldc.REAPROVEITAR}] {m.linha.id} {m.linha.rotulo}",
                        depois=f"“{m.valor('name')}” [{m.valor('sku')}]",
                        detalhe="; ".join(p for p in partes if p) or "sem mudança",
                    )
                )
            elif m.acao == ldc.CRIAR:
                origem = f"origem {m.origem.id} {m.origem.rotulo}" if m.origem else "sem origem"
                add(
                    Item(
                        d,
                        S_DEPARA,
                        antes=f"[{ldc.CRIAR}]",
                        depois=f"“{m.valor('name')}” [{m.valor('sku')}]",
                        detalhe=(
                            f"{leitura.nome_seg.get(m.valor('segment_id'), '?')}; custo "
                            f"{_brl(m.valor('cost_kit1'))}; garantia {m.valor('garantia_meses')}; "
                            f"{origem}"
                        ),
                    )
                )
            else:
                add(
                    Item(
                        d,
                        S_PROTEGIDA if m.acao == ldc.PROTEGIDA else S_DEPARA,
                        antes=f"[{m.acao}] {m.linha.id} {m.linha.rotulo}",
                        detalhe="; ".join(m.motivos),
                    )
                )
            if m.acao == ldc.REAPROVEITAR:
                for k in ldc.KITS:
                    col = f"cost_kit{k}"
                    if col in m.novos:
                        add(
                            Item(
                                d,
                                S_CUSTO_KIT,
                                antes=f"“{m.linha.name}”",
                                depois=f"“{m.valor('name')}”",
                                conta=f"kit {k}",
                                valor_antes=_brl(m.linha.custos[k - 1]),
                                valor_depois=_brl(m.novos[col]),
                            )
                        )
        # Códigos que mudam de linha / saem / em duas linhas.
        for numero in sorted(plano.antes, key=ordem_natural):
            ids = plano.antes[numero]
            if not any(por_id[i].departamento == d for i in ids):
                continue
            depois = plano.depois.get(numero)
            antes_txt = " e ".join(_nome_hoje(leitura, i) for i in ids)
            if len(ids) > 1:
                add(
                    Item(
                        d,
                        S_DUAS,
                        codigos=numero,
                        antes=antes_txt,
                        depois=_nome(leitura, plano, depois),
                    )
                )
            if depois is None:
                add(
                    Item(
                        d,
                        S_SAEM,
                        codigos=numero,
                        antes=antes_txt,
                        depois="(sem linha)",
                        detalhe=res.fora.get(numero, ""),
                    )
                )
            elif {str(i) for i in ids} != {depois}:
                add(
                    Item(
                        d,
                        S_MUDAM,
                        codigos=numero,
                        antes=antes_txt,
                        depois=_nome(leitura, plano, depois),
                    )
                )
        for m in muds:
            if m.acao != ldc.REAPROVEITAR and m.acao != ldc.DESATIVAR:
                continue
            fica = set(pecas_da_linha(m.valor("sku"))) if m.acao == ldc.REAPROVEITAR else set()
            for c in sorted(m.linha.codigos - fica, key=ordem_natural):
                if c in plano.antes or c in plano.depois:
                    continue  # número do cadastro: já saiu acima
                add(
                    Item(
                        d,
                        S_SAEM,
                        codigos=c,
                        antes=f"“{m.linha.name}”",
                        depois="(sem linha)",
                        detalhe="código da linha que não está no cadastro",
                    )
                )
        for numero in sorted(plano.depois, key=ordem_natural):
            if numero in plano.antes or numero not in res.numeros:
                continue
            if res.numeros[numero].principal.departamento != d:
                continue
            if numero in res.kit_do_aparelho:
                continue
            add(
                Item(
                    d,
                    S_MUDAM,
                    codigos=numero,
                    antes="(sem linha)",
                    depois=_nome(leitura, plano, plano.depois[numero]),
                )
            )
        _precos(rel, d, leitura)
        _anuncios(rel, d, leitura, antes_anuncios.get(d, []))
    return rel


def _mudou(col: str, m: ldc.Mudanca, leitura: Leitura) -> str:
    antes = ldc._valor_hoje(m.linha, col)
    depois = m.novos[col]
    if col == "segment_id":
        return (
            f"Categoria de venda {leitura.nome_seg.get(antes, '—')} → "
            f"{leitura.nome_seg.get(depois, '—')}"
        )
    if col.startswith("cost_kit"):
        return f"{col} {_brl(antes)} → {_brl(depois)}"
    if col == "garantia_meses":
        return f"garantia {antes} → {depois}"
    if col == "sku":
        a, b = set(pecas_da_linha(antes)), set(pecas_da_linha(depois))
        sai, entra = sorted(a - b, key=ordem_natural), sorted(b - a, key=ordem_natural)
        if not sai and not entra:
            return "sku só no formato"
        return "sku " + "; ".join(
            x
            for x in (
                f"entram {', '.join(entra)}" if entra else "",
                f"saem {', '.join(sai)}" if sai else "",
            )
            if x
        )
    if col == "name":
        return f"nome “{antes}” → “{depois}”"
    return f"{col} {antes} → {depois}"


def _precos(rel: Relatorio, d: str, leitura: Leitura) -> None:
    """Preço por código e conta antes × depois: os números que andam juntos (mesma linha antes e
    mesma depois) num item por conta com diferença."""
    plano = rel.plano
    mud = plano.da_chave()
    pares: dict[tuple[UUID | None, str], list[str]] = defaultdict(list)
    for m in plano.mudancas:
        if m.grupo is None or m.departamento != d:
            continue
        for numero in m.grupo.numeros:
            for b in plano.antes.get(numero) or [None]:
                pares[(b, m.chave)].append(numero)
    contas = leitura.contas.get(d, [])
    for (b, chave), nums in sorted(pares.items(), key=lambda kv: ordem_natural(kv[1][0])):
        m = mud[chave]
        depois = _produto_depois(m, leitura)
        tipo_depois = leitura.tipo_de.get(m.valor("segment_id"))
        linha_antes = leitura.linha(b) if b is not None else None
        antes = _produto_antes(linha_antes, leitura) if linha_antes is not None else None
        tipo_antes = leitura.tipo_de.get(linha_antes.segment_id) if linha_antes else None
        for conta in contas:
            pa = (
                _preco(conta, antes, leitura.overrides.get((b, conta.id)), tipo_antes, leitura)
                if antes is not None
                else None
            )
            ovr = leitura.overrides.get((m.linha.id, conta.id)) if m.linha is not None else None
            pd = _preco(conta, depois, ovr, tipo_depois, leitura)
            if pa != pd:
                rel.itens.append(
                    Item(
                        d,
                        S_PRECO,
                        codigos=", ".join(nums),
                        antes=_nome_hoje(leitura, b) if b else "(sem linha)",
                        depois=_nome(leitura, plano, chave),
                        conta=_rotulo_conta(conta),
                        valor_antes=_brl(pa),
                        valor_depois=_brl(pd),
                    )
                )


def _anuncios(
    rel: Relatorio, d: str, leitura: Leitura, antes: Sequence[tuple[int, list[str]]]
) -> None:
    plano = rel.plano
    depois_idx = ldc.IndiceLinhas(
        d,
        [
            (m.chave, pecas_da_linha(m.valor("sku")))
            for m in plano.mudancas
            if m.departamento == d and m.acao != ldc.DESATIVAR
        ],
    )
    conta_da_integ: dict[UUID, str] = {}
    for c in leitura.contas.get(d, []):
        if c.integration_id is not None:
            conta_da_integ.setdefault(c.integration_id, c.name)
    for n, linhas_antes in antes:
        if not linhas_antes:
            continue
        integ, anuncio, variacao, sku = leitura.anuncios[n]
        linhas_depois = depois_idx.anuncio(sku)
        if set(linhas_antes) == set(linhas_depois):
            continue
        rel.itens.append(
            Item(
                d,
                S_ANUNCIO_SEM if not linhas_depois else S_ANUNCIO_TROCA,
                codigos=sku,
                conta=f"{conta_da_integ.get(integ, integ)} {anuncio}"
                + (f"/{variacao}" if variacao else ""),
                antes=" e ".join(_nome_hoje(leitura, UUID(k)) for k in linhas_antes),
                depois=" e ".join(_nome(leitura, plano, k) for k in linhas_depois) or "(sem linha)",
            )
        )


def _mostrar(itens: Sequence[Item], tudo: bool, saida: Callable[[str], None]) -> None:
    for i in itens if tudo else itens[:MOSTRAR]:
        saida(i.texto())
    if not tudo and len(itens) > MOSTRAR:
        saida(f"  … e mais {len(itens) - MOSTRAR} (todas com --tudo ou no --csv)")


# As seções longas saem juntas no terminal: um item por par "linha antes → linha depois" (com as
# contas/anúncios de exemplo); o CSV leva uma linha por diferença.
_JUNTAR: dict[str, tuple[Callable[[Item], str], Callable[[Item], str]]] = {
    S_PRECO: (
        lambda i: f"{i.codigos} | {i.antes} → {i.depois}",
        lambda i: f"{i.conta} {i.valor_antes} → {i.valor_depois}",
    ),
    S_ANUNCIO_SEM: (lambda i: f"{i.antes} → {i.depois}", lambda i: f"{i.codigos} ({i.conta})"),
    S_ANUNCIO_TROCA: (lambda i: f"{i.antes} → {i.depois}", lambda i: f"{i.codigos} ({i.conta})"),
}
EXEMPLOS = 3


def _juntar(secao: str, itens: Sequence[Item], tudo: bool) -> list[Item]:
    chave, exemplo = _JUNTAR[secao]
    grupos: dict[str, list[Item]] = {}
    for i in itens:
        grupos.setdefault(chave(i), []).append(i)
    out = []
    for k, its in grupos.items():
        mostra = its if tudo else its[:EXEMPLOS]
        texto = "; ".join(exemplo(i) for i in mostra) + (" …" if len(its) > len(mostra) else "")
        out.append(Item("", secao, codigos=k, detalhe=f"{len(its)}: {texto}"))
    return out


def imprimir(
    rel: Relatorio,
    *,
    gravar: bool,
    desativar_protegidas: bool = False,
    tudo: bool = False,
    saida: Callable[[str], None] = print,
) -> None:
    saida(
        "M-526 — linhas da tela Vendas pelo cadastro: GRAVANDO (com a cópia antes)"
        if gravar
        else "M-526 — linhas da tela Vendas pelo cadastro: SIMULAÇÃO, nada é gravado "
        "(para gravar, --gravar)"
    )
    if desativar_protegidas:
        saida("  (--desativar-protegidas: as linhas com anúncio/preço fixado/Conferência também)")
    paradas = [i for i in rel.itens if i.secao == S_PARADA]
    if paradas:
        saida(f"\nPARADO — {len(paradas)} caso(s); nada pode ser gravado até resolver:")
        _mostrar(paradas, True, saida)
    saida("\nResumo (linhas ativas):")
    for d in ldc.DEPARTAMENTOS:
        c = rel.contagens.get(d, {})
        saida(
            f"  {NOMES[d]}: hoje {c.get('antes', 0)} → depois {c.get('depois', 0)} (o Excel de "
            f"05/12 esperava {ESPERADO[d]}) — reaproveitadas {c.get(ldc.REAPROVEITAR, 0)}, novas "
            f"{c.get(ldc.CRIAR, 0)}, desativadas {c.get(ldc.DESATIVAR, 0)}, protegidas "
            f"{c.get(ldc.PROTEGIDA, 0)}, seguras {c.get(ldc.SEGURADA, 0)}"
        )
    secoes = (
        (S_DEPARA, "De-para das linhas"),
        (S_MUDAM, "Códigos que mudam de linha"),
        (S_SAEM, "Códigos que saem da tela Vendas"),
        (S_CUSTO_KIT, "cost_kit que mudam"),
        (S_DUAS, "Códigos em duas linhas hoje (ficam só na do grupo)"),
        (S_PRECO, "Preço por código e conta, antes × depois (só as diferenças)"),
        (S_ANUNCIO_SEM, "Anúncios ativos que ficam sem linha"),
        (S_ANUNCIO_TROCA, "Anúncios ativos que trocam de linha"),
        (
            S_PROTEGIDA,
            "Linhas que seriam desativadas COM anúncio ativo, preço fixado ou cartão da "
            "Conferência (NÃO desativo sem --desativar-protegidas)",
        ),
    )
    for d in ldc.DEPARTAMENTOS:
        saida(f"\n==================== {NOMES[d]} ====================")
        for secao, titulo in secoes:
            itens = rel.de(d, secao)
            if secao in _JUNTAR and itens:
                juntos = _juntar(secao, itens, tudo)
                saida(f"\n{titulo}: {len(itens)} (em {len(juntos)} grupos)")
                _mostrar(juntos, tudo, saida)
                continue
            saida(f"\n{titulo}: {len(itens)}")
            _mostrar(itens, tudo, saida)
    listas = [i for i in rel.itens if i.secao == S_LISTA]
    saida("\n==================== Listas (todos os departamentos) ====================")
    for rotulo in dict.fromkeys(i.antes for i in listas):
        doms = [Item("", S_LISTA, detalhe=i.detalhe) for i in listas if i.antes == rotulo]
        saida(f"\n{rotulo}: {len(doms)}")
        _mostrar(doms, tudo, saida)
    fora = [i for i in rel.itens if i.secao == S_FORA]
    saida("\nFora da tela Vendas (não criam nem desativam linha):")
    for i in fora:
        saida(f"  {i.detalhe}: {i.codigos}")


def escrever_csv(rel: Relatorio, caminho: str) -> None:
    with open(caminho, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(
            [
                "Departamento",
                "Seção",
                "Códigos",
                "Antes",
                "Depois",
                "Conta",
                "Valor antes",
                "Valor depois",
                "Detalhe",
            ]
        )
        for i in rel.itens:
            w.writerow(
                [
                    NOMES.get(i.departamento, ""),
                    i.secao,
                    i.codigos,
                    i.antes,
                    i.depois,
                    i.conta,
                    i.valor_antes,
                    i.valor_depois,
                    i.detalhe,
                ]
            )


# --------------------------------------------------------------- simular / gravar


def _engine_so_leitura(nome: str = "simular"):
    """A conexão da SIMULAÇÃO: o banco recusa qualquer escrita (default_transaction_read_only)."""
    s = get_settings()
    return create_async_engine(
        s.database_url,
        pool_size=1,
        max_overflow=0,
        connect_args={
            "server_settings": {
                "application_name": f"{s.app_name}-m526-{nome}",
                "default_transaction_read_only": "on",
            }
        },
    )


def _q(nome: str) -> str:
    return '"' + nome.replace('"', '""') + '"'


def tabela_da_copia(dia: date | None = None) -> str:
    nome = PREFIXO_COPIA + (dia or date.today()).strftime("%Y%m%d")
    assert re.fullmatch(r"[a-z0-9_]+", nome)
    return nome


def _copia_sql(tabela: str) -> str:
    if not re.fullmatch(re.escape(PREFIXO_COPIA) + r"\d{8}", tabela):
        raise CargaError(f"“{tabela}” não é uma cópia desta carga ({PREFIXO_COPIA}AAAAMMDD).")
    return f"{_q(get_settings().database_schema)}.{_q(tabela)}"


def _tabela_linhas() -> str:
    return f"{_q(get_settings().database_schema)}.pricing_products"


_CRIAR_COPIA = (
    "CREATE TABLE IF NOT EXISTS {alvo} ("
    "id bigserial PRIMARY KEY, linha_id uuid NOT NULL, acao text NOT NULL, grupo text, "
    "linha_antes jsonb, linha_deixada jsonb, "
    "guardado_em timestamptz NOT NULL DEFAULT now(), desfeito_em timestamptz)"
)
_T = PricingProduct.__table__


async def planejar_tudo(
    session: AsyncSession,
    produtos: Sequence[ProdutoErp],
    *,
    desativar_protegidas: bool = False,
) -> tuple[ldc.Plano, Leitura, Relatorio]:
    """Lê (só leitura), aplica a regra e monta o que mostrar."""
    leitura = await ler_tudo(session)
    codigos = await carregar_codigos(session, produtos)
    resultado = ldc.agrupar(codigos)
    antes = anuncios_antes(leitura)
    protecoes = await ler_protecoes(session, leitura, antes)
    plano = ldc.planejar(
        resultado, leitura.linhas, protecoes=protecoes, desativar_protegidas=desativar_protegidas
    )
    if not leitura.carga_m525:
        plano.paradas.append(
            "a carga de Vendas da M-525 não está gravada: a Categoria de venda e a Garantia ainda "
            "não são as do produto"
        )
    try:
        ldc.ordem_de_gravar(plano)
    except ValueError as e:
        plano.paradas.append(str(e))
    return plano, leitura, montar_relatorio(plano, leitura, antes)


def _acao_historico(m: ldc.Mudanca) -> str:
    veio = ldc.texto_veio_de(m)
    if m.acao == ldc.CRIAR:
        return f"{MOTIVO}: linha nova" + (f"; {veio}" if veio else "")
    if m.acao == ldc.DESATIVAR:
        return f"{MOTIVO}: linha desativada (nenhum produto do cadastro ficou nela)"
    return f"{MOTIVO}: {veio}" if veio else MOTIVO


async def gravar(
    session: AsyncSession, plano: ldc.Plano, leitura: Leitura, *, dia: date | None = None
) -> Counter:
    """(a)…(d): trava e confere, guarda a cópia completa, grava com o Histórico. NÃO faz commit."""
    await session.execute(text(f"SET LOCAL lock_timeout = '{ESPERA_TRAVA}'"))
    agora, _ = await _ler_linhas(session, leitura.raiz_de, travar=True)
    if {x.id: x for x in agora} != {x.id: x for x in leitura.linhas}:
        raise CargaError(
            "As linhas da tela Vendas mudaram entre a leitura e a trava. Nada foi gravado: rode de "
            "novo."
        )
    tabela = tabela_da_copia(dia)
    copia = _copia_sql(tabela)
    await session.execute(text(_CRIAR_COPIA.format(alvo=copia)))
    da_linha = {m.linha.id: m for m in plano.gravam if m.linha is not None}
    todas = (
        await session.execute(
            text(f"SELECT p.id, to_jsonb(p)::text FROM {_tabela_linhas()} p ORDER BY p.id")
        )
    ).all()
    await session.execute(
        text(
            f"INSERT INTO {copia} (linha_id, acao, grupo, linha_antes) "
            "VALUES (:linha_id, :acao, :grupo, CAST(:antes AS jsonb))"
        ),
        [
            {
                "linha_id": lid,
                "acao": da_linha[lid].acao if lid in da_linha else "",
                "grupo": (
                    da_linha[lid].grupo.sku
                    if lid in da_linha and da_linha[lid].grupo is not None
                    else None
                ),
                "antes": antes,
            }
            for lid, antes in todas
        ],
    )
    donos = ldc.dono_por_departamento(leitura.linhas)
    feito: Counter = Counter()
    for m in ldc.ordem_de_gravar(plano):
        req_id = uuid4()
        await historico_sistema.marcar(session, req_id)
        if m.acao == ldc.CRIAR:
            dono = donos.get(m.departamento)
            if dono is None:
                raise CargaError(f"Sem dono para a linha nova de {m.departamento}. Nada gravado.")
            novo_id = uuid4()
            # department fica vazio (NULL, como o POST da tela): sem citar a coluna, nem o tipo.
            await session.execute(_T.insert().values(id=novo_id, user_id=dono, **m.novos))
            await session.execute(
                text(
                    f"INSERT INTO {copia} (linha_id, acao, grupo) VALUES (:linha_id, :acao, :grupo)"
                ),
                {"linha_id": novo_id, "acao": ldc.CRIAR, "grupo": m.grupo.sku if m.grupo else None},
            )
            m.chave_nova = str(novo_id)
            metodo, rota = "POST", "/api/pricing/products"
        else:
            assert m.linha is not None
            await session.execute(
                _T.update().where(_T.c.id == m.linha.id).values(**m.novos, updated_at=func.now())
            )
            metodo, rota = "PATCH", f"/api/pricing/products/{m.linha.id}"
        feito[m.acao] += 1
        feito["eventos no Histórico"] += bool(
            await historico_sistema.registrar(
                session, req_id, metodo=metodo, rota=rota, acao=_acao_historico(m)
            )
        )
    await historico_sistema.desmarcar(session)
    await session.execute(
        text(
            f"UPDATE {copia} c SET linha_deixada = to_jsonb(p) - 'updated_at' "
            f"FROM {_tabela_linhas()} p WHERE p.id = c.linha_id AND c.guardado_em = now() "
            "AND c.acao <> '' AND c.desfeito_em IS NULL"
        )
    )
    feito["linhas na cópia"] = len(todas)
    return feito


async def rodar(
    session: AsyncSession,
    produtos: Sequence[ProdutoErp],
    *,
    gravar_: bool,
    desativar_protegidas: bool = False,
    saida: Callable[[str], None] = print,
    dia: date | None = None,
    csv_saida: str | None = None,
    tudo: bool = False,
) -> tuple[ldc.Plano, Counter]:
    """Planeja, mostra e — só com `gravar_` e sem parada — grava num commit só."""
    plano, leitura, rel = await planejar_tudo(
        session, produtos, desativar_protegidas=desativar_protegidas
    )
    imprimir(rel, gravar=gravar_, desativar_protegidas=desativar_protegidas, tudo=tudo, saida=saida)
    if csv_saida:
        escrever_csv(rel, csv_saida)
        saida(f"\nTudo em CSV: {csv_saida}")
    feito: Counter = Counter()
    if not gravar_:
        await session.rollback()
        if plano.paradas:
            fim = "PARADO: resolva os casos acima antes de gravar."
        elif not plano.gravam:
            fim = "As linhas já estão como o cadastro: nada a gravar."
        else:
            fim = "Para gravar: --gravar"
        saida(f"\nSIMULAÇÃO — nada foi gravado. {fim}")
        return plano, feito
    if plano.paradas:
        await session.rollback()
        saida("\nPARADO — nada foi gravado: resolva os casos acima e rode de novo.")
        return plano, feito
    if not plano.gravam:
        await session.rollback()
        saida("\nNada a gravar (as linhas já estão como o cadastro): nenhuma cópia criada.")
        return plano, feito
    try:
        feito = await gravar(session, plano, leitura, dia=dia)
    except Exception:
        await session.rollback()
        raise
    await session.commit()
    saida(f"\nGravado. Cópia completa das linhas em {tabela_da_copia(dia)}.")
    for nome, n in feito.items():
        saida(f"  {nome}: {n}")
    return plano, feito


# --------------------------------------------------------------- desfazer


APAGAR, DEVOLVER, DESLIGAR, JA_FOI = (
    "apagar",
    "devolver",
    "desativar (tem coisa pendurada)",
    "já foi",
)
_VOLTAM = ("sku", "name", "segment_id", "garantia_meses", *(f"cost_kit{k}" for k in ldc.KITS))


@dataclass
class Volta:
    id: int
    linha_id: UUID
    acao_carga: str
    antes: dict | None
    deixada: dict | None
    acao: str = ""
    detalhe: str = ""
    nome: str = ""


async def copias_existentes(session: AsyncSession) -> list[str]:
    nomes = (
        await session.execute(
            text(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = :s "
                "AND table_name LIKE :p ORDER BY table_name"
            ),
            {"s": get_settings().database_schema, "p": PREFIXO_COPIA + "%"},
        )
    ).scalars()
    return [n for n in nomes if re.fullmatch(re.escape(PREFIXO_COPIA) + r"\d{8}", n)]


def planejar_desfazer(
    voltas: Sequence[Volta], atuais: Mapping[UUID, dict | None], penduradas: set[UUID]
) -> None:
    """O que fazer com cada linha da cópia (da mais nova para a mais velha), sobre o estado de
    agora (`atuais`: linha → to_jsonb sem updated_at, ou None), atualizando-o a cada passo. PURA."""
    estado = dict(atuais)
    for v in voltas:
        atual = estado.get(v.linha_id)
        v.nome = (atual or v.deixada or {}).get("name", "")
        if atual is None:
            if v.acao_carga == ldc.CRIAR:
                v.acao, v.detalhe = JA_FOI, "a linha que a carga criou já não existe"
            else:
                v.detalhe = "a linha não existe mais: não mexo"
            continue
        if v.deixada is None or atual != v.deixada:
            v.detalhe = "alguém mexeu na linha depois da carga: não mexo"
            continue
        if v.acao_carga == ldc.CRIAR:
            if v.linha_id in penduradas or atual.get("fotos_path"):
                v.acao = DESLIGAR
                v.detalhe = "a linha nova já tem preço/conferência/Ads/fotos: desativo, não apago"
                estado[v.linha_id] = {**atual, "is_active": False}
            else:
                v.acao = APAGAR
                estado[v.linha_id] = None
            continue
        v.acao = DEVOLVER
        novo = dict(atual)
        for col in (*_VOLTAM, "is_active"):
            novo[col] = (v.antes or {}).get(col)
        estado[v.linha_id] = novo


async def _penduradas(session: AsyncSession, ids: Sequence[UUID]) -> set[UUID]:
    """As linhas com alguma coisa pendurada (qualquer tabela com chave para pricing_products)."""
    if not ids:
        return set()
    schema = get_settings().database_schema
    fks = (
        await session.execute(
            text(
                "SELECT n.nspname, r.relname, a.attname FROM pg_constraint c "
                "JOIN pg_class r ON r.oid = c.conrelid "
                "JOIN pg_namespace n ON n.oid = r.relnamespace "
                "JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1] "
                "WHERE c.contype = 'f' AND c.confrelid = CAST(:alvo AS regclass)"
            ),
            {"alvo": f"{_q(schema)}.pricing_products"},
        )
    ).all()
    out: set[UUID] = set()
    for esquema, tabela, coluna in fks:
        achados = await session.execute(
            text(
                f"SELECT DISTINCT {_q(coluna)} FROM {_q(esquema)}.{_q(tabela)} "
                f"WHERE {_q(coluna)} = ANY(CAST(:ids AS uuid[]))"
            ),
            {"ids": [str(i) for i in ids]},
        )
        out |= {UUID(str(x)) for x in achados.scalars() if x is not None}
    return out


async def _atuais(session: AsyncSession, ids: Sequence[UUID], travar: bool) -> dict[UUID, dict]:
    if not ids:
        return {}
    if travar:
        await session.execute(text(f"SET LOCAL lock_timeout = '{ESPERA_TRAVA}'"))
        await session.execute(
            select(_T.c.id).where(_T.c.id.in_(ids)).order_by(_T.c.id).with_for_update()
        )
    linhas = await session.execute(
        text(
            f"SELECT p.id, (to_jsonb(p) - 'updated_at')::text FROM {_tabela_linhas()} p "
            "WHERE p.id = ANY(CAST(:ids AS uuid[]))"
        ),
        {"ids": [str(i) for i in ids]},
    )
    return {UUID(str(i)): json.loads(j) for i, j in linhas.all()}


def _valor_coluna(col: str, v):
    if v is None:
        return None
    if col.startswith("cost_kit"):
        return Decimal(str(v))
    if col == "segment_id":
        return UUID(str(v))
    return v


async def desfazer(
    session: AsyncSession,
    *,
    gravar_: bool,
    copia: str | None = None,
    saida: Callable[[str], None] = print,
) -> tuple[list[Volta], Counter]:
    """Desfaz a carga pela cópia (sem `gravar_`, só mostra). Um commit só, no fim."""
    feito: Counter = Counter()
    existentes = await copias_existentes(session)
    if copia is None:
        if len(existentes) != 1:
            await session.rollback()
            saida(
                "Nada a desfazer: não achei nenhuma cópia desta carga."
                if not existentes
                else "Há mais de uma cópia desta carga; escolha uma com --copia: "
                + ", ".join(existentes)
            )
            return [], feito
        copia = existentes[0]
    elif copia not in existentes:
        await session.rollback()
        saida(f"Nada a desfazer: não achei a cópia {copia}.")
        return [], feito
    alvo = _copia_sql(copia)
    saida(
        f"M-526 — DESFAZER pela cópia {copia}: "
        + (
            "DESFAZENDO"
            if gravar_
            else "SIMULAÇÃO, nada é gravado (para desfazer, --desfazer --gravar)"
        )
    )
    linhas = (
        await session.execute(
            text(
                f"SELECT id, linha_id, acao, linha_antes::text, linha_deixada::text FROM {alvo} "
                "WHERE desfeito_em IS NULL AND acao <> '' ORDER BY guardado_em DESC, id DESC"
            )
        )
    ).all()
    voltas = [
        Volta(
            i,
            UUID(str(lid)),
            acao,
            json.loads(a) if a is not None else None,
            json.loads(dj) if dj is not None else None,
        )
        for i, lid, acao, a, dj in linhas
    ]
    ids = sorted({v.linha_id for v in voltas}, key=str)
    atuais = await _atuais(session, ids, travar=gravar_)
    criadas = [v.linha_id for v in voltas if v.acao_carga == ldc.CRIAR]
    planejar_desfazer(voltas, atuais, await _penduradas(session, criadas))
    saida("\nLinha | O que a carga fez | O que volta")
    for v in voltas:
        saida(
            f"  {v.linha_id} “{v.nome}” | {v.acao_carga} | {v.acao or 'NÃO mexo'}"
            + (f" — {v.detalhe}" if v.detalhe else "")
        )
    acoes = Counter(v.acao for v in voltas)
    saida("\nContagens:")
    for chave_acao, nome in (
        (DEVOLVER, "linhas que voltam ao que eram"),
        (APAGAR, "linhas novas apagadas"),
        (DESLIGAR, "linhas novas com coisa pendurada (desativadas)"),
        (JA_FOI, "linhas novas que já não existem"),
        ("", "NÃO mexo (alguém mexeu depois)"),
    ):
        saida(f"  {nome}: {acoes[chave_acao]}")
    if not gravar_:
        await session.rollback()
        saida("\nSIMULAÇÃO — nada foi desfeito. Para desfazer: --desfazer --gravar")
        return voltas, feito
    feitas = [v for v in voltas if v.acao]
    # A chave única: as devolvidas na ordem que não bate no meio do caminho.
    devolver = {str(v.linha_id): v for v in feitas if v.acao == DEVOLVER}
    try:
        ordem = ldc.ordenar_trocas(
            [
                (
                    k,
                    (atuais.get(v.linha_id) or {}).get("user_id"),
                    (atuais.get(v.linha_id) or {}).get("department"),
                    (atuais.get(v.linha_id) or {}).get("sku"),
                    (v.antes or {}).get("sku"),
                )
                for k, v in devolver.items()
            ]
        )
    except ValueError as e:
        await session.rollback()
        raise CargaError(f"Não dá para desfazer em ordem: {e}. Nada foi desfeito.") from e
    em_ordem = [v for v in feitas if v.acao != DEVOLVER] + [devolver[k] for k in ordem]
    partes = [em_ordem[i : i + POR_EVENTO] for i in range(0, len(em_ordem), max(1, POR_EVENTO))]
    for n, parte in enumerate(partes, start=1):
        req_id = uuid4()
        await historico_sistema.marcar(session, req_id)
        for v in parte:
            if v.acao == APAGAR:
                await session.execute(_T.delete().where(_T.c.id == v.linha_id))
            elif v.acao == DESLIGAR:
                await session.execute(
                    _T.update()
                    .where(_T.c.id == v.linha_id)
                    .values(is_active=False, updated_at=func.now())
                )
            elif v.acao == DEVOLVER:
                antes = v.antes or {}
                valores = {c: _valor_coluna(c, antes.get(c)) for c in _VOLTAM}
                valores["is_active"] = bool(antes.get("is_active", True))
                await session.execute(
                    _T.update()
                    .where(_T.c.id == v.linha_id)
                    .values(**valores, updated_at=func.now())
                )
            await session.execute(
                text(f"UPDATE {alvo} SET desfeito_em = now() WHERE id = :id"), {"id": v.id}
            )
            feito[v.acao] += 1
        feito["eventos no Histórico"] += bool(
            await historico_sistema.registrar(
                session,
                req_id,
                metodo="PATCH",
                rota="/api/pricing/products",
                acao=MOTIVO_DESFAZER
                if len(partes) == 1
                else f"{MOTIVO_DESFAZER} (parte {n} de {len(partes)})",
            )
        )
    await historico_sistema.desmarcar(session)
    await session.commit()
    saida(
        f"\nDesfeito ({len(feitas)} linhas). A cópia {copia} fica, com essas linhas marcadas como "
        "desfeitas."
    )
    return voltas, feito


# --------------------------------------------------------------- linha de comando


def _argumentos(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="vendas_linhas_carga_m526",
        description="M-526: as linhas da tela Vendas pelo cadastro (simula por padrão).",
    )
    modo = p.add_mutually_exclusive_group()
    modo.add_argument("--simular", action="store_true", help="só mostra (o padrão)")
    modo.add_argument("--gravar", action="store_true", help="grava, com a cópia completa antes")
    p.add_argument(
        "--desativar-protegidas",
        action="store_true",
        help="desativa também as linhas com anúncio ativo, preço fixado ou cartão da Conferência",
    )
    p.add_argument("--desfazer", action="store_true", help="desfaz pela cópia (com --gravar)")
    p.add_argument("--copia", help="a tabela da cópia do desfazer (pricing_products_backup_m526_…)")
    p.add_argument("--produtos-csv", help="o CSV de produtos do ERP (sem ele, pede ao serviço erp)")
    p.add_argument("--csv", help="grava também tudo em CSV neste arquivo")
    p.add_argument("--tudo", action="store_true", help="listas inteiras no terminal")
    return p.parse_args(argv)


async def _produtos(args: argparse.Namespace) -> list[ProdutoErp]:
    if args.produtos_csv:
        texto = Path(args.produtos_csv).read_bytes().decode("utf-8-sig")
    else:
        texto = await buscar_produtos_do_erp()
    return ler_produtos_csv(texto)


async def _rodar(args: argparse.Namespace) -> int:
    try:
        if args.desfazer:
            if args.gravar:
                async with _db.SessionLocal() as session:
                    await desfazer(session, gravar_=True, copia=args.copia)
                return 0
            engine = _engine_so_leitura("desfazer")
            try:
                async with async_sessionmaker(engine, expire_on_commit=False)() as session:
                    await desfazer(session, gravar_=False, copia=args.copia)
            finally:
                await engine.dispose()
            return 0
        produtos = await _produtos(args)
        opcoes = {
            "desativar_protegidas": args.desativar_protegidas,
            "csv_saida": args.csv,
            "tudo": args.tudo,
        }
        if args.gravar:
            async with _db.SessionLocal() as session:
                plano, _ = await rodar(session, produtos, gravar_=True, **opcoes)
            return 3 if plano.paradas else 0
        engine = _engine_so_leitura()
        try:
            async with async_sessionmaker(engine, expire_on_commit=False)() as session:
                plano, _ = await rodar(session, produtos, gravar_=False, **opcoes)
        finally:
            await engine.dispose()
        return 3 if plano.paradas else 0
    except CargaError as e:
        print(str(e), file=sys.stderr)
        return 2


def main(argv: list[str] | None = None) -> int:
    return asyncio.run(_rodar(_argumentos(argv)))


if __name__ == "__main__":
    sys.exit(main())
