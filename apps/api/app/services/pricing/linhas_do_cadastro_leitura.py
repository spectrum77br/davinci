"""M-526 (06/12/2026) — a LEITURA das linhas da tela Vendas pelo cadastro (Produtos 2).

O que a carga (scripts/vendas_linhas_carga_m526) e o acerto sozinho da linha
(services/pricing/linhas_do_cadastro_acerto, item 7) leem do banco e do ERP antes de aplicar a
mesma regra (services/pricing/linhas_do_cadastro). Só LEITURA: nada aqui grava.

DE ONDE VEM CADA CAMPO (o que o Produtos 2 mostra):
  * Código, Nome, Formato (Tipo kit = Composto), Situação, Categoria e Custo: o CSV de produtos do
    ERP, pedido ao serviço erp pela rede interna (GET /api/erp-local/products.csv,
    settings.erp_interno_url — a mesma leitura da M-513). Custo = a coluna "Custo inicial" (o
    cost_price, o que a coluna Custo da lista mostra).
  * Centro de custo, Cor, Condição, Produto modelo, Composição, Categoria de venda, Garantia e
    Vendas: produto_regras.lista (a função da lista do Produtos 2), com a linha achada como o ERP
    acha (importacao_estoque.linha_do_codigo).
  * Descrição: o texto gravado no cadastro, como está (`descricao_do_cadastro`). Até 09/12/2026
    era o título limpo (estoque_movimentacao.titulo_limpo); desde a M-646/M-647 o Nome do cadastro
    É a Descrição e as telas do Estoque a mostram sem limpar de novo — a Vendas também.
"Anúncio ativo" = vínculo vivo (sem morto_desde) e não encerrado nem inativo.
"""

from __future__ import annotations

import csv
import io
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation
from uuid import UUID
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.historico import sistema as historico_sistema
from app.models import (
    CentroCusto,
    FinanceiroSuprimentos,
    HistoricoEvento,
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
from app.models.pricing_ads import PricingAdsProduto
from app.models.pricing_conferencia import SITUACAO_CONFERIDA
from app.services import produto_compras_vendas as pcv
from app.services import produto_regras as pregras
from app.services.estoque_movimentacao import titulo_norm
from app.services.importacao_estoque import (
    centro_do_produto,
    ler_indice_de_linhas,
    linha_do_codigo,
)
from app.services.pricing import linhas_do_cadastro as ldc
from app.services.pricing.condicao_linha import condicao_da_linha, linha_salvado, pecas_da_grade
from app.services.produto_condicao import carregar_leitor
from app.services.produto_ncm_carga import _sem_protecao
from app.services.sku_tag_envio import tags_de_envio

_SP = ZoneInfo("America/Sao_Paulo")
STATUS_MORTO = ("closed", "inactive")
# O serviço erp, pela rede interna (como services/produto_ncm_carga): a API/o worker se apresenta
# como uma pessoa comum (papel "user"), que só lê. Cabeçalho HTTP: só ASCII.
ROTA_CSV = "/api/erp-local/products.csv"
ATOR_ERP = "davinci-api/vendas-linhas"
TIMEOUT_ERP = 120.0


class CadastroErpError(Exception):
    """O cadastro do ERP não pôde ser lido (fora do ar, resposta ruim, CSV sem as colunas)."""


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

    @property
    def excluido(self) -> bool:
        """M-617: excluído na tabela de produtos (a lixeira do Estoque › Produtos ou a API)."""
        return self.situacao == "deleted"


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
    leitor = csv.reader(io.StringIO(texto.lstrip("﻿")), delimiter=";")
    cabecalho = next(leitor, None) or []
    indice = {c.strip().casefold(): i for i, c in enumerate(cabecalho)}
    faltam = [c for c in ("código", "descrição", "tipo", "situação") if c not in indice]
    if faltam:
        raise CadastroErpError(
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


async def buscar_produtos_do_erp(transport: httpx.AsyncBaseTransport | None = None) -> str:
    """O CSV de produtos do serviço erp, pela rede interna. Sem resposta boa: `CadastroErpError`
    (quem chama decide: o acerto sozinho só registra e tenta na próxima volta)."""
    url = get_settings().erp_interno_url.rstrip("/") + ROTA_CSV
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_ERP, transport=transport) as client:
            r = await client.get(url, headers={"X-ERP-Actor": ATOR_ERP, "X-ERP-Role": "user"})
    except httpx.HTTPError as e:
        raise CadastroErpError(f"Não consegui ler os produtos do ERP ({type(e).__name__}).") from e
    if r.status_code != 200:
        raise CadastroErpError(f"O ERP respondeu {r.status_code} ao CSV de produtos.")
    return r.content.decode("utf-8-sig")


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


def descricao_do_cadastro(nome: str | None) -> str:
    """A Descrição da linha da Vendas: o texto gravado no cadastro, como está (só sem espaço
    sobrando). 09/12/2026: antes passava pelo título limpo, que tira do texto o que a coluna
    Produto modelo já diz — o dono escreveu "Mala ME1 20" e "Mala ME2 20" para separar as duas
    (custos diferentes, duas linhas) e a Vendas mostrava "Mala 20" nas duas. Depois da M-646 o
    cadastro já guarda a Descrição pronta (a limpeza não muda mais nenhum outro produto ativo) e a
    M-647 fez as telas do Estoque mostrarem o texto gravado; aqui é a mesma coisa."""
    return " ".join(str(nome or "").split())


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
    # M-617: o Composto excluído também vai à lista, só para saber se é um "Kit N" (a coluna
    # cost_kitN que esvazia na linha do aparelho).
    kits_excluidos = [(p, b) for p, b in validos if p.excluido and (p.tipo == "kit" or "+" in b)]
    itens = [
        pregras.ItemLista(p.sku, linha_do_codigo(indice, p.sku), p.categoria or None)
        for p, _ in [*ativos, *kits_excluidos]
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
            out.append(
                ldc.Codigo(
                    p.sku,
                    b,
                    ativo=False,
                    kit=kit,
                    descricao=p.nome,
                    custo=p.custo,
                    composicao=(dados.get(p.sku) or {}).get("composicao") if p.excluido else None,
                    excluido=p.excluido,
                )
            )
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
        descricao = descricao_do_cadastro(p.nome)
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
    # certificado gravado nas linhas → o nome curto (o de-para da linha nova diz o que ela herda)
    certificados: dict[UUID, str] = field(default_factory=dict)

    def linha(self, lid: UUID) -> ldc.LinhaHoje:
        return next(x for x in self.linhas if x.id == lid)


async def segmentos(session: AsyncSession) -> tuple[dict[UUID, str], dict[UUID, int], dict]:
    """(segmento → slug da raiz, folha → posição 1..10, segmento → nome)."""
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


async def ler_linhas(
    session: AsyncSession, raiz_de: Mapping[UUID, str], *, travar: bool = False
) -> tuple[list[ldc.LinhaHoje], dict[UUID, Decimal | None]]:
    """Todas as linhas de pricing_products (ativas e inativas), na ordem do id; `travar` = FOR
    UPDATE (quem chama põe o lock_timeout)."""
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
        *(t.c[c] for c in ldc.HERDADOS),
        t.c.created_at,
    ).order_by(t.c.id)
    if travar:
        q = q.with_for_update()
    linhas: list[ldc.LinhaHoje] = []
    catalogo: dict[UUID, Decimal | None] = {}
    juntadas = await _linhas_juntadas(session)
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
                preco_catalogo=r.preco_catalogo,
                certificacao_id=r.certificacao_id,
                in_catalog=bool(r.in_catalog),
                prioridade_estoque=r.prioridade_estoque,
                ean=r.ean,
                fotos_url=r.fotos_url,
                fotos_path=r.fotos_path,
                fotos_count=r.fotos_count,
                videos_count=r.videos_count,
                embalagens_url=r.embalagens_url,
                embalagens_path=r.embalagens_path,
                embalagens_count=r.embalagens_count,
                criada_em=r.created_at,
                juntada=r.id in juntadas,
            )
        )
        catalogo[r.id] = r.preco_catalogo
    return linhas, catalogo


# A rota do evento do sistema que desativou a linha juntada (M-584): PATCH da linha.
_ROTA_LINHA = "/api/pricing/products/"


async def _linhas_juntadas(session: AsyncSession) -> set[UUID]:
    """M-584 item 9: as linhas que o acerto desativou juntando (evento do sistema no Histórico com
    "juntada em … (Produto modelo saiu da regra)"). É a marca do desempate da volta."""
    ev = HistoricoEvento
    rotas = (
        await session.execute(
            select(ev.rota).where(
                ev.via == historico_sistema.VIA_SISTEMA,
                ev.metodo == "PATCH",
                ev.rota.startswith(_ROTA_LINHA),
                ev.acao.contains("juntada em "),
                ev.acao.contains(f"({ldc.MOTIVO_JUNTADA})"),
            )
        )
    ).scalars()
    out: set[UUID] = set()
    for rota in rotas:
        try:
            out.add(UUID(rota[len(_ROTA_LINHA) :]))
        except ValueError:
            continue
    return out


async def _contas(session: AsyncSession, raiz_de: Mapping[UUID, str]) -> list[PricingAccount]:
    """As colunas da grade de cada departamento (sem loja/integração arquivada; a coluna de
    catálogo só com a base): a régua do /grid (routers/pricing)."""
    from app.routers.pricing import _exclude_archived_accounts, _so_filhas_com_base

    stmt = _exclude_archived_accounts(select(PricingAccount)).order_by(
        PricingAccount.sort_order, PricingAccount.name
    )
    return list(_so_filhas_com_base((await session.execute(stmt)).scalars().all()))


async def ler_tudo(session: AsyncSession) -> Leitura:
    raiz_de, tipo_de, nome_seg = await segmentos(session)
    linhas, catalogo = await ler_linhas(session, raiz_de)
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
    certs = {x.certificacao_id for x in linhas if x.certificacao_id is not None}
    if certs:
        leitura.certificados = {
            i: nome_do_certificado(cert, numero, modelo)
            for i, cert, numero, modelo in (
                await session.execute(
                    select(
                        FinanceiroSuprimentos.id,
                        FinanceiroSuprimentos.certificado,
                        FinanceiroSuprimentos.numero,
                        FinanceiroSuprimentos.modelo,
                    ).where(FinanceiroSuprimentos.id.in_(certs))
                )
            ).all()
        }
    return leitura


def nome_do_certificado(certificado: str | None, numero: str | None, modelo: str | None) -> str:
    """O nome curto do certificado: "Anatel 01234-22" (sem número: o modelo)."""
    tipo = str(certificado or "").strip().capitalize()
    resto = str(numero or "").strip() or str(modelo or "").strip()
    return " ".join(x for x in (tipo, resto) if x) or "sem nome"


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


def _desmarcada_salvado(leitura: Leitura, conta_id: UUID) -> bool:
    """M-586: a conta (na coluna de catálogo, a base) está com a caixinha Salvado desmarcada?
    Conta que a leitura não tem (arquivada) ou sem a base: False — conta como antes."""
    conta = leitura.contas_por_id.get(conta_id)
    if conta is not None and conta.conta_base_id is not None:
        conta = leitura.contas_por_id.get(conta.conta_base_id)
    return conta is not None and not conta.exige_anuncio_salvado


async def linhas_salvado(session: AsyncSession, leitura: Leitura, ids: set[UUID]) -> set[UUID]:
    """M-586: quais destas linhas são Salvado (todos os códigos com a Condição Salvado do
    Produtos 2 — o mesmo leitor da coluna Condição do /grid). Uma leitura só, das peças delas."""
    linhas = [x for x in leitura.linhas if x.id in ids]
    if not linhas:
        return set()
    leitor = await carregar_leitor(session, pecas_da_grade([x.sku for x in linhas]))
    return {x.id for x in linhas if linha_salvado(condicao_da_linha(leitor, x.sku).codigos)}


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
    # M-586: o "sem anúncio" (no_link) de conta com a caixinha Salvado desmarcada só conta se a
    # linha não for Salvado — a mesma regra do cartão da tela (lib/cartaoVermelho.ts).
    sem_anuncio_desmarcada: list[UUID] = []
    for (pid, aid), o in leitura.overrides.items():
        status = _texto_enum(o.cell_status)
        if o.price_override is not None or status in ("manual", "locked"):
            fixado[pid] += 1
        if status == "no_link" and _desmarcada_salvado(leitura, aid):
            sem_anuncio_desmarcada.append(pid)
        elif status in ("error", "no_link"):
            vermelho[pid] += 1
    if sem_anuncio_desmarcada:
        salvado = await linhas_salvado(session, leitura, set(sem_anuncio_desmarcada))
        vermelho.update(pid for pid in sem_anuncio_desmarcada if pid not in salvado)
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


# --------------------------------------------------------------- M-584 item 5


def _fixado(o: PricingOverride | None) -> str | None:
    """O preço fixado de uma célula (o valor; sem valor, a célula manual/travada), ou nada."""
    if o is None:
        return None
    if o.price_override is not None:
        return f"{Decimal(o.price_override):.2f}".replace(".", ",")
    status = _texto_enum(o.cell_status)
    return f"célula {status}" if status in ("manual", "locked") else None


def _pct(v: Decimal | None) -> str:
    return "—" if v is None else f"{Decimal(v):.2f}".replace(".", ",")


async def preencher_diferencas(session: AsyncSession, plano: ldc.Plano) -> None:
    """M-584 item 5: em cada linha juntada (`ldc.pares_da_juntada`), o que ficou guardado nela
    diferente da que fica, por conta — preço fixado, margem própria, Ads (% e gasto por dia) —
    em `Mudanca.diferencas` (o catálogo, a pasta do MEGA, a garantia e o certificado:
    `ldc.diferencas_da_juntada`). Só leitura."""
    pares = ldc.pares_da_juntada(plano)
    if not pares:
        return
    ids = {sai.linha.id for sai, _ in pares if sai.linha is not None} | {
        fica.linha.id for _, fica in pares if fica.linha is not None
    }
    fixados: dict[UUID, dict[UUID, str]] = defaultdict(dict)
    for o in (
        await session.execute(
            select(PricingOverride).where(PricingOverride.pricing_product_id.in_(ids))
        )
    ).scalars():
        valor = _fixado(o)
        if valor is not None:
            fixados[o.pricing_product_id][o.pricing_account_id] = valor
    margens = dict(
        (
            await session.execute(
                select(
                    PricingConferenciaMargemProduto.pricing_product_id,
                    PricingConferenciaMargemProduto.margem_pct,
                ).where(PricingConferenciaMargemProduto.pricing_product_id.in_(ids))
            )
        ).all()
    )
    ads: dict[UUID, dict[UUID, tuple[str, str]]] = defaultdict(dict)
    for pid, conta, pct, gasto in (
        await session.execute(
            select(
                PricingAdsProduto.pricing_product_id,
                PricingAdsProduto.pricing_account_id,
                PricingAdsProduto.pode_gastar_pct,
                PricingAdsProduto.gasto_dia,
            ).where(PricingAdsProduto.pricing_product_id.in_(ids))
        )
    ).all():
        ads[pid][conta] = (_pct(pct), _pct(gasto))
    contas = {c for d in (*fixados.values(), *ads.values()) for c in d}
    nome_conta = (
        dict(
            (
                await session.execute(
                    select(PricingAccount.id, PricingAccount.name).where(
                        PricingAccount.id.in_(contas)
                    )
                )
            ).all()
        )
        if contas
        else {}
    )
    for sai, fica in pares:
        assert sai.linha is not None
        a = sai.linha.id
        b = fica.linha.id if fica.linha is not None else None
        difs: list[str] = []
        fa, fb = fixados.get(a, {}), fixados.get(b, {}) if b else {}
        for conta in sorted(set(fa) | set(fb), key=lambda c: nome_conta.get(c, str(c))):
            if fa.get(conta) != fb.get(conta):
                difs.append(
                    f"preço fixado {nome_conta.get(conta, conta)}: {fa.get(conta) or '—'} × "
                    f"{fb.get(conta) or '—'}"
                )
        ma, mb = margens.get(a), margens.get(b) if b else None
        if ma != mb:
            difs.append(f"margem própria: {_pct(ma)} × {_pct(mb)}")
        aa, ab = ads.get(a, {}), ads.get(b, {}) if b else {}
        for conta in sorted(set(aa) | set(ab), key=lambda c: nome_conta.get(c, str(c))):
            if aa.get(conta) != ab.get(conta):
                x, y = aa.get(conta, ("—", "—")), ab.get(conta, ("—", "—"))
                difs.append(
                    f"Ads {nome_conta.get(conta, conta)}: {x[0]}% / {x[1]} por dia × "
                    f"{y[0]}% / {y[1]} por dia"
                )
        sai.diferencas = difs
