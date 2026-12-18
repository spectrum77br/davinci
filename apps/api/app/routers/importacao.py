"""Importação — controle de pedidos de importação de malas.

Endpoints behind the `importacao` permission. All data is org-wide
(no user_id / company_id scoping — same pattern as financeiro).

Computed fields (not stored): the GET /products endpoint enriches each
row with memoria_consumo, reposicao_estoque, saldo_reposicao based on
the manual fields (estoque_bling, consumo_diario, maior_media_30d) +
the config singleton. GET /lotes enriches with previsto, saldo, prazo.
Desde 02/11/2026 também vendas_30d (vendas reais dos últimos 30 dias) e,
no celular, estoque_partes (os lotes que somam o estoque).

Auto-trigger: when PATCH /lotes/{id} sets `fechamento` from NULL to a
date, the router inserts a row into import_resumo with the lote's
saldo. The operator can also create resumo entries manually (e.g.
devolution adjustments).

M-270 (02/12/2026): os produtos vêm do Estoque (services/importacao_estoque) —
GET /products e GET /categoria-counts criam sozinhos a linha que falta no
departamento, trocam o código que saiu do Estoque, só tiram da resposta a
linha que com certeza não é do departamento e trazem o que o Estoque diz dela
(codigo_estoque, nome_estoque, cor, china, produto_modelo,
produto_modelo_fabricante, centro_custo). O saldo do lote é previsto −
realizado só quando há realizado (services/importacao_lote_contas).

M-272 (02/12/2026): GET /lotes/resumo — os lotes de Celular, Eletro e Mala
numa resposta só, com centro de custo, produtos, quantidade e totais; as
contas do lote (as mesmas do _enrich_lote) ficam em
services/importacao_lote_contas.contas_do_lote.

M-271 (02/12/2026): PDFs do lote — POST /lotes/{id}/simulacao anexa o PDF da
Simulação (na coluna que já existia, import_lotes.simulacao_pdf) e DELETE
/lotes/{id}/simulacao-pdf e /lotes/{id}/di-pdf apagam um deles; os GET dos
PDFs saem sem cache e listar os lotes não carrega o conteúdo deles.

M-519 (06/12/2026): GET /products e GET /categoria-counts só com o número de
Compras = Sim (o interruptor da M-518 em produto_regras, sem registro = Não) e
que não é kit; a Condição "Novo" deixou de contar. O de Compras = Não com
quantidade em lote aberto fica, com `dica_compras`, até o lote fechar. Nada é
apagado de import_products (services/importacao_estoque).

M-615 (07/12/2026): o produto excluído no Estoque › Produtos sai da Compras na
hora — a situação "deleted" vem do cadastro do ERP (o CSV do acerto da Vendas);
o número com todos os códigos excluídos sai da lista e da contagem, fora a
linha com quantidade em lote aberto. POST /previa-exclusao (só leitura, quem
exclui produto no ERP): o que a lixeira faria na Compras.

M-673 (09/12/2026): GET /products devolve `descricao`, `codigo` e `cor_cadastro` — a
Descrição (o products.name do cadastro do ERP), o Código sem a tag de envio e a Cor
do cadastro, como o Estoque › Produtos mostra, pelo código exato com a tag; a
leitura do ERP é a mesma da M-615 e a das cores é uma consulta a mais, as duas na
vista guardada 60 s (services/importacao_estoque.campos_do_cadastro). Não lido = null.
"""
from __future__ import annotations

import calendar
import inspect
import re
import unicodedata
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from itertools import pairwise
from typing import Annotated
from urllib.parse import quote
from uuid import UUID

import structlog
from fastapi import (
    APIRouter,
    Body,
    Depends,
    File,
    HTTPException,
    Query,
    Request,
    UploadFile,
    status,
)
from fastapi.responses import Response
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from app.db import get_session
from app.deps.auth import get_current_user, require_permission
from app.models import (
    ComprasSimulador,
    CotacaoArquivo,
    CotacaoFabricante,
    CotacaoItem,
    CotacaoProduto,
    CotacaoValor,
    ImportConfig,
    ImportCotacaoParams,
    ImportKitBase,
    ImportKitMark,
    ImportKitVariation,
    ImportLote,
    ImportLoteItem,
    ImportProduct,
    ImportResumo,
    Product,
    User,
    UserRole,
    UserStatus,
)
from app.schemas.importacao import (
    CotacaoArquivoOut,
    CotacaoArquivosOut,
    CotacaoArquivoTiradoOut,
    CotacaoFabricanteOut,
    CotacaoItemCreate,
    CotacaoItemOut,
    CotacaoItemPatch,
    CotacaoPdfOut,
    CotacaoUsarFatorIn,
    CotacaoUsarFatorOut,
    CotacaoFabricantePatch,
    CotacaoGridOut,
    CotacaoProdutoOut,
    CotacaoProdutoPatch,
    CotacaoValorOut,
    CotacaoValorUpsert,
    DiPagamentoIn,
    EstoqueParteOut,
    ImportConfigOut,
    ImportConfigPatch,
    ImportCotacaoParamsOut,
    ImportCotacaoParamsPatch,
    ImportFreteAjusteCreate,
    ImportFreteList,
    ImportFreteRow,
    ImportKitBaseOut,
    ImportKitGridOut,
    ImportKitMarkOut,
    ImportKitMarkToggle,
    ImportKitVariationCreate,
    ImportKitVariationOut,
    ImportLoteCreate,
    ImportLoteItemPatch,
    ImportLoteItemUpsert,
    ImportLoteFechadoOut,
    ImportLoteOut,
    ImportLotePatch,
    ImportLoteResumoItemOut,
    ImportLotesResumoOut,
    ImportLotesResumoTotaisOut,
    ImportProductCotacaoPatch,
    ImportProductCreate,
    ImportProductOut,
    ImportProductPatch,
    ImportResumoCreate,
    ImportResumoList,
    ImportResumoOut,
    ImportResumoPatch,
    PreviaExclusaoIn,
    PreviaExclusaoOut,
    SimuladorCalcularIn,
    SimuladorCalculoOut,
    SimuladorOut,
    SimuladorPatch,
)
from app.deps.erp import require_erp_pedidos
from app.routers.pricing_mega import _nome_invalido, _sidecar_http_error, entregar_arquivo
from app.services import (
    centro_custo_acesso,
    compras_simulador,
    cotacao_fotos,
    cotacao_itens,
    disponivel_erp,
    importacao_estoque,
    importacao_fechar,
    importacao_lote_contas,
    importacao_lote_excel,
    importacao_pagamento,
)
from app.services.importacao_naming import generate_product_name, parse_kit_variation
from app.services.mega_fotos import MegaError
from app.services.pricing.audit import build_match_indexes, match_one_sku_to_keys
from app.services.pricing.estoque_linha import (
    IndiceEstoque,
    ParteEstoque,
    carregar_indice,
    partes_da_linha,
    total_das_partes,
)
from app.services.vendas_periodo import vendas_por_chave
from app.worker_pool import get_arq_ui_pool

logger = structlog.get_logger()


# ── M-982 (16/12/2026): a cerca dos centros de custo ─────────────────
# O dono: a pessoa "so conseguira ver os produtos do centro de custo que ele tiver acesso". Cada
# aba da Compras (Celular, Eletro, Mala) é o departamento de um centro (a raiz em Segmentos tem o
# slug da categoria). Quem tem cerca (services/centro_custo_acesso) só alcança as categorias dos
# centros dela: a de fora responde 403 centro_nao_permitido em TODAS as rotas — pelo ?categoria=
# (sem ele, o padrão da rota), pelo id no endereço (produto, lote, item do lote, linha do Resumo,
# fabricante e produto da Cotação, marca do Kit) e pelo corpo (categoria — a escrita ou, sem a
# chave, o padrão do modelo do corpo —, lote_id, product_id, fabricante_id, produto_id, base_id e
# variation_id). O /categoria-counts e o /lotes/resumo só trazem as categorias dela.
# Administrador e quem vê todos os centros: como antes.

# O id no endereço → a tabela de onde vem a categoria (a mais comprida primeiro).
_CATEGORIA_PELO_ID: tuple[tuple[str, str, type], ...] = (
    # M-988: a linha da Cotação em lista (e, na Parte C, os arquivos dela).
    ("/api/importacao/cotacao-itens/{item_id}", "item_id", CotacaoItem),
    ("/api/importacao/cotacao/fabricantes/{row_id}", "row_id", CotacaoFabricante),
    ("/api/importacao/cotacao/produtos/{row_id}", "row_id", CotacaoProduto),
    ("/api/importacao/cotacao/produto/{produto_id}", "produto_id", ImportProduct),
    # M-982 (revisão de 16/12): o /resync e o /resync-pricing da marca do Kit ficavam sem cerca.
    ("/api/importacao/kit/mark/{mark_id}", "mark_id", ImportKitMark),
    ("/api/importacao/lote_item/{item_id}", "item_id", ImportLoteItem),
    ("/api/importacao/products/{row_id}", "row_id", ImportProduct),
    ("/api/importacao/lotes/{lote_id}", "lote_id", ImportLote),
    ("/api/importacao/resumo/{row_id}", "row_id", ImportResumo),
)
# O id no corpo → a tabela de onde vem a categoria.
_CATEGORIA_PELO_CORPO: tuple[tuple[str, type], ...] = (
    ("lote_id", ImportLote),
    ("product_id", ImportProduct),
    ("fabricante_id", CotacaoFabricante),
    ("produto_id", CotacaoProduto),
    ("base_id", ImportKitBase),
    # PUT /kit/mark: a variação também (a de outra categoria respondia o 422 do cruzamento).
    ("variation_id", ImportKitVariation),
)


def _categoria_padrao_do_corpo(rota: object) -> str | None:
    """M-982 (revisão de 16/12): o padrão do campo `categoria` do modelo do corpo da rota; None = o
    corpo não tem o campo (ou ele é obrigatório).

    Sem a chave no corpo, o POST /products, /lotes e /resumo gravam em 'mala' e o /lote_ajuste em
    'celular': quem só tinha Mala gravava um ajuste de frete no Celular. A cerca confere esse
    padrão como se viesse escrito (o modelo é o que o FastAPI já leu da assinatura da rota)."""
    for campo in getattr(getattr(rota, "dependant", None), "body_params", None) or ():
        modelo = getattr(getattr(campo, "field_info", None), "annotation", None)
        definicao = (getattr(modelo, "model_fields", None) or {}).get("categoria")
        if definicao is not None and isinstance(definicao.default, str):
            return definicao.default
    return None


def _corpo_em_json(request: Request) -> bool:
    """M-982 (revisão de 16/12): os mesmos casos em que o FastAPI lê o corpo como JSON —
    application/json ou application/…+json em qualquer caixa (o `"json" in content-type` de antes
    deixava passar 'Application/JSON' sem conferir o corpo) e sem Content-Type (fora do modo
    estrito, o FastAPI lê JSON)."""
    tipo = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if not tipo:
        return True
    if tipo == "application/json":
        return True
    return tipo.startswith("application/") and tipo.endswith("+json")


async def _categoria_de(session: AsyncSession, modelo: type, valor: object) -> str | None:
    """A categoria da linha `valor` de `modelo` (o item do lote: a do lote); None = não achou."""
    try:
        chave = UUID(str(valor))
    except ValueError:
        return None
    if modelo is ImportLoteItem:
        consulta = (
            select(ImportLote.categoria)
            .join(ImportLoteItem, ImportLoteItem.lote_id == ImportLote.id)
            .where(ImportLoteItem.id == chave)
        )
    else:
        consulta = select(modelo.categoria).where(modelo.id == chave)
    return (await session.execute(consulta)).scalar_one_or_none()


async def _cerca_dos_centros(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User | None, Depends(get_current_user)],
) -> None:
    """M-982: a categoria de cada pedido à Compras tem de ser de um centro da pessoa."""
    if user is None or user.status != UserStatus.ACTIVE:
        return  # a permissão da rota responde (401/403)
    cerca = await centro_custo_acesso.da_pessoa(session, user)
    if cerca is None:
        return
    categorias: list[str | None] = []
    rota = request.scope.get("route")
    endpoint = getattr(rota, "endpoint", None)
    if endpoint is not None:
        parametro = inspect.signature(endpoint).parameters.get("categoria")
        if parametro is not None:
            padrao = parametro.default if isinstance(parametro.default, str) else None
            categorias.append(request.query_params.get("categoria", padrao))
    caminho = str(getattr(rota, "path", ""))
    for prefixo, nome, modelo in _CATEGORIA_PELO_ID:
        if caminho == prefixo or caminho.startswith(prefixo + "/"):
            categorias.append(await _categoria_de(session, modelo, request.path_params.get(nome)))
            break
    if request.method in ("POST", "PUT", "PATCH") and _corpo_em_json(request):
        try:
            corpo = await request.json()
        except ValueError:
            corpo = None  # corpo vazio ou quebrado: a rota responde o 422
        if isinstance(corpo, dict):
            # A categoria EFETIVA: a escrita ou, sem a chave, o padrão do modelo do corpo.
            categoria = corpo.get("categoria", _categoria_padrao_do_corpo(rota))
            if isinstance(categoria, str):
                categorias.append(categoria.strip().lower())
            for chave, modelo in _CATEGORIA_PELO_CORPO:
                if corpo.get(chave):
                    categorias.append(await _categoria_de(session, modelo, corpo[chave]))
    if any(c is not None and not cerca.permite_departamento(c) for c in categorias):
        raise centro_custo_acesso.recusa()


async def _categorias_da_pessoa(session: AsyncSession, user: User) -> frozenset[str] | None:
    """M-982: as categorias da Compras que a pessoa vê; None = todas."""
    cerca = await centro_custo_acesso.da_pessoa(session, user)
    return None if cerca is None else frozenset(cerca.departamentos)


router = APIRouter(
    prefix="/api/importacao", tags=["importacao"], dependencies=[Depends(_cerca_dos_centros)]
)

_ZERO = Decimal("0")

# Selector top-level: cada categoria tem seus próprios dados. Filtro
# aplicado em todos os GETs; create grava a categoria recebida.
_CATEGORIAS = ("mala", "eletro", "celular")
_CategoriaQ = Annotated[str, Query(pattern="^(mala|eletro|celular)$")]


# ── Config por categoria ─────────────────────────────────────────────


# Defaults pra auto-criar a row da categoria no 1º acesso. Os mesmos
# valores que a seed da migration 0132 grava pra 'celular'. Mala já
# tem a row carimbada da era singleton (qualquer valor que o operador
# tinha antes do split).
_CONFIG_DEFAULTS = {"tempo_reposicao": 150, "tempo_estoque": 60}


async def _get_or_create_config(session: AsyncSession, categoria: str) -> ImportConfig:
    """Busca a row de `import_config` pra categoria; cria com defaults
    se não existir. Espelha get_cotacao_params (também por categoria)."""
    row = (await session.execute(
        select(ImportConfig).where(ImportConfig.categoria == categoria)
    )).scalar_one_or_none()
    if row is None:
        row = ImportConfig(categoria=categoria, **_CONFIG_DEFAULTS)
        session.add(row)
        await session.commit()
        await session.refresh(row)
    return row


async def prazos_da_categoria(session: AsyncSession, categoria: str) -> dict[str, int] | None:
    """Prazos de reposição da categoria SEM criar a linha: os gravados ou, sem
    linha, os padrões que o GET /config criaria. None = categoria que a
    Importação não tem. A Tabela de Preços lê por aqui (GET
    /api/pricing/reposicao-config) — mesmos prazos nas duas telas."""
    if categoria not in _CATEGORIAS:
        return None
    row = (await session.execute(
        select(ImportConfig).where(ImportConfig.categoria == categoria)
    )).scalar_one_or_none()
    if row is None:
        return dict(_CONFIG_DEFAULTS)
    return {"tempo_reposicao": row.tempo_reposicao, "tempo_estoque": row.tempo_estoque}


@router.get("/config", response_model=ImportConfigOut)
async def get_config(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "view"))],
    categoria: _CategoriaQ = "celular",
) -> ImportConfigOut:
    row = await _get_or_create_config(session, categoria)
    saida = ImportConfigOut.model_validate(row, from_attributes=True)
    saida.tags_envio = await importacao_fechar.armazens(session)
    return saida


@router.patch("/config", response_model=ImportConfigOut)
async def patch_config(
    body: ImportConfigPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "edit"))],
    categoria: _CategoriaQ = "celular",
) -> ImportConfigOut:
    row = await _get_or_create_config(session, categoria)
    for k, v in body.model_dump(exclude_unset=True).items():
        if v is not None:
            setattr(row, k, v)
    await session.commit()
    await session.refresh(row)
    saida = ImportConfigOut.model_validate(row, from_attributes=True)
    saida.tags_envio = await importacao_fechar.armazens(session)
    return saida


# ── Cotação params (aba Cotação do Celular, etapa 3) ──────────────


# Defaults validados pelo operador 2026-06-02 (mesma fonte do seed da
# migration 0119): câmbio R$ 5,10, frete regular 16%, swap 6%,
# acessórios 20%, adicional R$ 12. Usados quando o GET é chamado pra
# uma categoria sem row na tabela (auto-cria com esses valores).
_COTACAO_DEFAULTS: dict[str, Decimal] = {
    "taxa_cambio": Decimal("5.10"),
    "frete_regular_pct": Decimal("0.16"),
    "frete_swap_pct": Decimal("0.06"),
    "frete_acessorios_pct": Decimal("0.20"),
    "adicional": Decimal("12.00"),
}


def _validate_cotacao_params(body: ImportCotacaoParamsPatch) -> None:
    """Limites operacionais: percentuais em [0, 1], câmbio > 0,
    adicional >= 0. Reject cedo evita gravar valores inviáveis."""
    fields = body.model_dump(exclude_unset=True)
    if (v := fields.get("taxa_cambio")) is not None and Decimal(v) <= 0:
        raise HTTPException(422, detail={"code": "taxa_cambio_must_be_positive"})
    if (v := fields.get("adicional")) is not None and Decimal(v) < 0:
        raise HTTPException(422, detail={"code": "adicional_must_be_non_negative"})
    for pct_key in ("frete_regular_pct", "frete_swap_pct", "frete_acessorios_pct"):
        v = fields.get(pct_key)
        if v is not None and not (Decimal("0") <= Decimal(v) <= Decimal("1")):
            raise HTTPException(422, detail={"code": f"{pct_key}_out_of_range"})


@router.get("/cotacao/params", response_model=ImportCotacaoParamsOut)
async def get_cotacao_params(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "view"))],
    categoria: _CategoriaQ = "celular",
) -> ImportCotacaoParamsOut:
    """Parâmetros globais da fórmula `previsto = usd*(1+frete)*câmbio + adic`.
    Auto-cria a row com defaults na primeira chamada por categoria."""
    row = (await session.execute(
        select(ImportCotacaoParams).where(ImportCotacaoParams.categoria == categoria)
    )).scalar_one_or_none()
    if row is None:
        row = ImportCotacaoParams(categoria=categoria, **_COTACAO_DEFAULTS)
        session.add(row)
        await session.commit()
        await session.refresh(row)
    return ImportCotacaoParamsOut.model_validate(row, from_attributes=True)


@router.patch("/cotacao/params", response_model=ImportCotacaoParamsOut)
async def patch_cotacao_params(
    body: ImportCotacaoParamsPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "edit"))],
    categoria: _CategoriaQ = "celular",
) -> ImportCotacaoParamsOut:
    _validate_cotacao_params(body)
    row = (await session.execute(
        select(ImportCotacaoParams).where(ImportCotacaoParams.categoria == categoria)
    )).scalar_one_or_none()
    if row is None:
        row = ImportCotacaoParams(categoria=categoria, **_COTACAO_DEFAULTS)
        session.add(row)
    for k, v in body.model_dump(exclude_unset=True).items():
        if v is not None:
            setattr(row, k, v)
    await session.commit()
    await session.refresh(row)
    return ImportCotacaoParamsOut.model_validate(row, from_attributes=True)


@router.patch("/cotacao/produto/{produto_id}", response_model=ImportProductOut)
async def patch_cotacao_import_product(
    produto_id: UUID,
    body: ImportProductCotacaoPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "edit"))],
) -> ImportProductOut:
    """Atualiza SÓ os 3 campos da cotação (valor_usd, valor_brl_realizado,
    frete_type) de um produto. Separado do PATCH /products/{id} pra
    deixar autosave isolado (aba Importação não esmaga a aba Cotação
    e vice-versa)."""
    row = await session.get(ImportProduct, produto_id)
    if row is None:
        raise HTTPException(404, detail={"code": "import_product_not_found"})
    fields = body.model_dump(exclude_unset=True)
    if "frete_type" in fields and fields["frete_type"] not in ("regular", "swap", "acessorios"):
        raise HTTPException(422, detail={"code": "invalid_frete_type"})
    for k, v in fields.items():
        setattr(row, k, v)
    await session.commit()
    await session.refresh(row)
    # Frontend não usa estes campos computados aqui (a aba Cotação é
    # uma lista plana), mas o response_model exige; preenche default 0
    # pra não custar query extra.
    return ImportProductOut(
        id=row.id,
        categoria=row.categoria,
        fornecedor=row.fornecedor,
        modelo_china=row.modelo_china,
        cor_china=row.cor_china,
        fechamento=row.fechamento,
        tsa=row.tsa,
        modelo_bling=row.modelo_bling,
        sku=row.sku,
        cor=row.cor,
        custo_bling=row.custo_bling,
        estoque_bling=row.estoque_bling,
        consumo_diario=row.consumo_diario,
        maior_media_30d=row.maior_media_30d,
        duimp=row.duimp,
        ncm=row.ncm,
        valor_usd=row.valor_usd,
        valor_brl_realizado=row.valor_brl_realizado,
        frete_type=row.frete_type,
        custo_realizado=None,
        nome_gerado=generate_product_name(row.categoria, row.modelo_bling, row.sku, row.cor),
        bling_sync_status=row.bling_sync_status,
        bling_sync_marked_at=row.bling_sync_marked_at,
        bling_product_id=row.bling_product_id,
        bling_sync_error=row.bling_sync_error,
        bling_sync_attempted_at=row.bling_sync_attempted_at,
        bling_sync_done_at=row.bling_sync_done_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


# ── Categoria counts (selector top-level) ───────────────────────────


@router.get("/categoria-counts")
async def categoria_counts(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "view"))],
) -> dict[str, int]:
    """Contagem de import_products por categoria — alimenta o selector
    top-level (Mala (N) / Eletro (M) / Celular (K)).

    M-270 (02/12/2026): conta as MESMAS linhas do GET /products — antes de
    contar, cria as linhas que faltam nos três departamentos e troca os
    códigos que saíram do Estoque; a linha que com certeza não é do
    departamento não conta (services/importacao_estoque.fica_na_resposta).
    M-519: nem a de Compras = Não (ou kit), fora a com quantidade em lote aberto."""
    vista = await importacao_estoque.vista_do_estoque(session)
    await importacao_estoque.sincronizar_linhas(session, vista, _CATEGORIAS)
    abertos = await importacao_estoque.com_quantidade_em_lote_aberto(session)
    rows = (await session.execute(
        select(ImportProduct.id, ImportProduct.categoria, ImportProduct.sku)
    )).all()
    counts: dict[str, int] = dict.fromkeys(_CATEGORIAS, 0)
    for row_id, cat, sku in rows:
        if importacao_estoque.fica_na_resposta(vista, cat, sku, row_id in abertos):
            counts[cat] = counts.get(cat, 0) + 1
    # M-982: só as categorias dos centros de custo da pessoa.
    minhas = await _categorias_da_pessoa(session, _u)
    return counts if minhas is None else {c: n for c, n in counts.items() if c in minhas}


# ── Products ─────────────────────────────────────────────────────────


def _compute_product_fields(
    p: ImportProduct,
    cfg: ImportConfig,
    pedidos_em_aberto: int,
) -> tuple[Decimal | None, int | None, int | None]:
    """Returns (memoria_consumo, reposicao_estoque, saldo_reposicao).

    Per operator spec — memoria is NOT a MAX, it's a gate on estoque:
      * estoque > 0  → memoria = consumo_diario (current rate is reliable)
      * estoque ≤ 0  → memoria = maior_media_30d (current rate is
                       distorted by stock-out; use the historical peak)

    Then:
      * reposicao_estoque = (dias_necessarios − duração_estoque) * memoria
      * saldo_reposicao = reposicao_estoque − pedidos_em_aberto

    Usar `memoria` (e não `consumo_diario` direto) garante que produtos
    em ruptura — onde consumo_diario virou ~0 porque o estoque zerou —
    ainda gerem reposição proporcional à demanda histórica.
    """
    consumo = Decimal(p.consumo_diario) if p.consumo_diario is not None else None
    media = Decimal(p.maior_media_30d) if p.maior_media_30d is not None else None
    estoque = p.estoque_bling

    # Gate on estoque, not MAX. When stock ran out the current 30-day
    # window includes the out-of-stock days, dragging consumo to ~0;
    # using maior_media_30d instead reflects real demand.
    if estoque is None or estoque <= 0:
        memoria = media
    else:
        memoria = consumo

    if memoria is None or memoria <= 0 or estoque is None or consumo is None:
        return memoria, None, None

    duracao = Decimal(estoque) / memoria  # days the current stock lasts
    necessario = Decimal(cfg.tempo_reposicao + cfg.tempo_estoque)
    saldo_dias = necessario - duracao
    # Spec do operador: usar `memoria` (que já gate por estoque) em vez
    # de consumo_diario direto. Em ruptura (estoque=0), consumo_diario
    # cai pra ~0 e a fórmula antiga zerava a reposição mesmo havendo
    # demanda histórica via maior_media_30d.
    reposicao_dec = saldo_dias * memoria
    reposicao = int(reposicao_dec)
    saldo = reposicao - pedidos_em_aberto
    return memoria, reposicao, saldo


class _Effective:
    """Lightweight stand-in for _compute_product_fields when we want to
    feed it auto-pulled values without mutating the ORM row."""
    __slots__ = ("estoque_bling", "consumo_diario", "maior_media_30d")

    def __init__(self, estoque, consumo, media):
        self.estoque_bling = estoque
        self.consumo_diario = consumo
        self.maior_media_30d = media


_CATEGORIA_CELULAR = "celular"
# Janelas de vendas (dias para trás a partir de hoje, acumuladas). A 1ª é a
# coluna "30d"; as seis, uma menos a anterior, viram os baldes mensais do
# consumo: consumo_diario = 1º balde ÷ 30, maior_media_30d = maior balde ÷ 30.
_JANELAS_VENDAS = (30, 60, 90, 120, 150, 180)
_DIAS_POR_BALDE = 30


def _chave_da_linha(categoria: str, sku: str | None) -> str:
    """O que casa estoque e vendas da linha. Celular: a base, o SKU antes do
    1º ponto (a linha a019.cd soma os lotes a019.* e as vendas de todo a019,
    inclusive as peças a019 dos kits). Mala e eletro: o próprio SKU."""
    chave = (sku or "").strip().lower()
    if categoria == _CATEGORIA_CELULAR:
        return chave.split(".", 1)[0]
    return chave


def _estoque_da_linha(
    indice: IndiceEstoque, categoria: str, produto: ImportProduct
) -> tuple[int | None, list[ParteEstoque]]:
    """Estoque da linha e as partes do Bling que o formam — a mesma regra na
    grade (GET /products) e no Excel do lote. Partes pela chave da linha
    (celular: os lotes da base; mala e eletro: o SKU exato; só produto ativo,
    services/pricing/estoque_linha); sem nenhuma, o estoque manual gravado."""
    partes = partes_da_linha(indice, _chave_da_linha(categoria, produto.sku), categoria)
    if not partes:
        return produto.estoque_bling, partes
    return total_das_partes(partes), partes


def _somar_janelas(vendas: dict[str, list[int]], chaves: Iterable[str]) -> list[int]:
    """Soma, janela a janela, as vendas das chaves casadas."""
    total = [0] * len(_JANELAS_VENDAS)
    for chave in chaves:
        for i, quantidade in enumerate(vendas.get(chave, ())):
            total[i] += quantidade
    return total


def _baldes_mensais(acumuladas: list[int]) -> list[int]:
    """Vendas acumuladas (30, 60, ... dias) → vendas de cada mês para trás:
    [0–30 dias, 30–60, 60–90, ...]."""
    return [atual - anterior for anterior, atual in pairwise([0, *acumuladas])]


def _avisar_bases_repetidas(products: Iterable[ImportProduct]) -> None:
    """Na Importação de celular cada base aparece uma vez. Se repetir, as
    linhas mostram a mesma soma de lotes e as mesmas vendas (a Reposição
    contaria duas vezes) — fica o aviso no log."""
    skus_por_base: dict[str, list[str]] = {}
    for p in products:
        if p.sku:
            skus_por_base.setdefault(_chave_da_linha(_CATEGORIA_CELULAR, p.sku), []).append(p.sku)
    repetidas = {base: skus for base, skus in skus_por_base.items() if len(skus) > 1}
    if repetidas:
        logger.warning("importacao.celular_base_repetida", bases=repetidas)


@router.get("/products", response_model=list[ImportProductOut])
async def list_products(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "view"))],
    categoria: _CategoriaQ = "mala",
) -> list[ImportProductOut]:
    # M-270 (02/12/2026): os produtos vêm do Estoque. Antes de ler as linhas,
    # a que falta no departamento nasce sozinha e o código que saiu do
    # Estoque é trocado (services/importacao_estoque; erro: registra e a
    # lista sai como estava).
    vista = await importacao_estoque.vista_do_estoque(session)
    await importacao_estoque.sincronizar_linhas(session, vista, (categoria,))

    # Ordena por modelo_bling alfabético (case-insensitive) — mesma
    # convenção que GET /kit usa pra bases (commit 298b661). Antes era
    # por sku, o que em celular punha Fossibot (sku dg*) antes de Apple
    # (sku i*). Mala já bate visualmente porque sku/modelo são alinhados
    # lá. NULLs no fim. `sku` é tiebreaker quando 2 SKUs têm o mesmo
    # modelo (i228.sp vs i228.sa pra "Macbook Air M5 Cinza").
    products = (
        await session.execute(
            select(ImportProduct)
            .where(ImportProduct.categoria == categoria)
            .order_by(
                ImportProduct.modelo_bling.is_(None),
                func.lower(ImportProduct.modelo_bling),
                ImportProduct.sku,
            )
        )
    ).scalars().all()
    # M-270 item 4: a linha gravada só sai da resposta com certeza (nada é
    # apagado; com quantidade em lote aberto, sempre fica). A mesma regra da
    # contagem (GET /categoria-counts). M-519: só fica o número com Compras =
    # Sim (e não kit); o desligado com quantidade em lote aberto fica com a dica
    # (dica_compras) até o lote fechar.
    abertos = await importacao_estoque.com_quantidade_em_lote_aberto(session)
    products = [
        p for p in products
        if importacao_estoque.fica_na_resposta(vista, categoria, p.sku, p.id in abertos)
    ]

    # Config (tempo_reposicao + tempo_estoque) agora é por categoria
    # (migration 0132). Cada cell de reposição/saldo usa esses valores
    # via _compute_product_fields — antes vazava o valor da mala pro
    # celular porque era singleton.
    cfg = await _get_or_create_config(session, categoria)

    # Open-lote items: aggregate for pedidos_em_aberto + per-(lote,product) map.
    # M-271/M-279 (02/12/2026): o lote vem uma vez por item e esta rota roda
    # sozinha a cada 60 s; os PDFs dele (Simulação e DUIMP, até 8 MB cada) não
    # são usados aqui e não são lidos (como no GET /frete).
    open_items = (
        await session.execute(
            select(ImportLoteItem, ImportLote)
            .join(ImportLote, ImportLote.id == ImportLoteItem.lote_id)
            .options(
                defer(ImportLote.simulacao_pdf, raiseload=True),
                defer(ImportLote.di_pdf, raiseload=True),
            )
        )
    ).all()
    qty_by_product_open: dict[UUID, int] = {}
    qty_by_pair: dict[UUID, dict[str, int]] = {}
    # Paralelo a qty_by_pair, valor_usd por (produto, lote) — só celular
    # usa, mas montamos pra todos sem custo extra (1 loop só).
    valor_usd_by_pair: dict[UUID, dict[str, Decimal | None]] = {}
    # Custo BRL manual por (produto, lote) — usado em lotes sem
    # taxa/frete (i48 e similares). Migration 0128.
    custo_manual_by_pair: dict[UUID, dict[str, Decimal | None]] = {}
    # Override do SKU destino da entrada de estoque no Bling, por
    # (produto, lote). Frontend usa pro dropdown da aba Celular.
    # `item_id_by_pair` pareado pra o PATCH /lote_item/{id}. Migration 0138.
    target_sku_by_pair: dict[UUID, dict[str, str | None]] = {}
    item_id_by_pair: dict[UUID, dict[str, str]] = {}
    # Acumuladores pro custo_realizado computed (média ponderada por qty
    # do custoBRL de cada lote onde o produto aparece). Σ(qty × custoBRL)
    # no numerador, Σ(qty) no denominador. Só items com valor_usd não-null
    # e qty > 0 entram — sem ambos não há "custo" pra ponderar.
    custo_realizado_num: dict[UUID, Decimal] = {}
    custo_realizado_den: dict[UUID, int] = {}
    for item, lote in open_items:
        qty_by_pair.setdefault(item.product_id, {})[str(item.lote_id)] = item.quantidade
        valor_usd_by_pair.setdefault(item.product_id, {})[str(item.lote_id)] = item.valor_usd
        custo_manual_by_pair.setdefault(item.product_id, {})[str(item.lote_id)] = item.custo_manual
        target_sku_by_pair.setdefault(item.product_id, {})[str(item.lote_id)] = item.bling_stock_target_sku
        item_id_by_pair.setdefault(item.product_id, {})[str(item.lote_id)] = str(item.id)
        if lote.fechamento is None:
            qty_by_product_open[item.product_id] = (
                qty_by_product_open.get(item.product_id, 0) + (item.quantidade or 0)
            )
        qty = int(item.quantidade or 0)
        if qty <= 0 or item.valor_usd is None:
            continue
        # custoBRL = valor_usd × taxa × (1 + frete_pct) + adicional, com
        # params do PRÓPRIO LOTE. NULLs em qualquer param → linha ignorada
        # (não dá pra calcular). Mantém celular consistente com o body.
        if lote.taxa is None or lote.frete_pct is None or lote.adicional is None:
            continue
        custo_brl = (
            Decimal(item.valor_usd) * Decimal(lote.taxa)
            * (Decimal("1") + Decimal(lote.frete_pct))
            + Decimal(lote.adicional)
        )
        custo_realizado_num[item.product_id] = (
            custo_realizado_num.get(item.product_id, Decimal("0"))
            + Decimal(qty) * custo_brl
        )
        custo_realizado_den[item.product_id] = (
            custo_realizado_den.get(item.product_id, 0) + qty
        )

    # ── Estoque e vendas do Bling (02/11/2026) ─────────────────────────
    # Estoque: no celular, a soma dos lotes da base — a linha a019.cd mostra
    # a019.ci + .pi + .ra + .sa + .sp + .cd, com as parcelas em
    # estoque_partes (mesma regra da Tabela de Preços, services/pricing/
    # estoque_linha); mala e eletro, o SKU exato. Só produto ativo. SKU que
    # não está no Bling fica com o estoque manual gravado (_estoque_da_linha,
    # o mesmo do Excel do lote).
    indice_estoque = await carregar_indice(session)
    if categoria == _CATEGORIA_CELULAR:
        _avisar_bases_repetidas(products)

    # Vendas (services/vendas_periodo): fora cancelado/excluído/devolvido e
    # as transferências entre lotes; o kit conta para cada peça. Casadas por
    # categoria via match_one_sku_to_keys (mala: exato + conjuntos com o
    # tamanho; eletro: exato; celular: a base inteira). vendas_30d é só venda
    # real; os baldes mensais seguem alimentando consumo/maior média/memória/
    # reposição/saldo, que a tela deixou de mostrar mas a API mantém.
    vendas = await vendas_por_chave(session, _JANELAS_VENDAS)
    indices_vendas = build_match_indexes(vendas.keys())

    out: list[ImportProductOut] = []
    for p in products:
        chave = _chave_da_linha(categoria, p.sku)

        eff_estoque, partes = _estoque_da_linha(indice_estoque, categoria, p)
        estoque_partes = (
            [EstoqueParteOut(sku=x.sku, estoque=x.estoque) for x in partes]
            if partes and categoria == _CATEGORIA_CELULAR
            else None
        )

        acumuladas = _somar_janelas(
            vendas, match_one_sku_to_keys(chave, categoria, *indices_vendas)
        )
        baldes = _baldes_mensais(acumuladas)
        if acumuladas[-1] > 0:
            eff_consumo = Decimal(baldes[0]) / _DIAS_POR_BALDE
            eff_media = Decimal(max(baldes)) / _DIAS_POR_BALDE
        else:
            eff_consumo = (
                Decimal(p.consumo_diario) if p.consumo_diario is not None else None
            )
            eff_media = (
                Decimal(p.maior_media_30d) if p.maior_media_30d is not None else None
            )

        pedidos = qty_by_product_open.get(p.id, 0)
        memoria, reposicao, saldo = _compute_product_fields(
            _Effective(eff_estoque, eff_consumo, eff_media), cfg, pedidos,
        )
        # M-270 item 6: o que o Estoque diz da linha; `cor` é a do Estoque
        # (só na resposta — a gravada na linha continua no nome_gerado).
        do_estoque = importacao_estoque.campos_do_estoque(vista, p.sku, p.modelo_bling)
        out.append(ImportProductOut(
            id=p.id,
            categoria=p.categoria,
            fornecedor=p.fornecedor, modelo_china=p.modelo_china, cor_china=p.cor_china,
            fechamento=p.fechamento, tsa=p.tsa, modelo_bling=p.modelo_bling,
            sku=p.sku, custo_bling=p.custo_bling,
            **do_estoque,
            estoque_bling=eff_estoque,
            estoque_partes=estoque_partes,
            vendas_30d=acumuladas[0],
            consumo_diario=eff_consumo,
            maior_media_30d=eff_media,
            duimp=p.duimp,
            ncm=p.ncm,
            memoria_consumo=memoria,
            reposicao_estoque=reposicao,
            saldo_reposicao=saldo,
            nome_gerado=generate_product_name(p.categoria, p.modelo_bling, p.sku, p.cor),
            bling_sync_status=p.bling_sync_status,
            bling_sync_marked_at=p.bling_sync_marked_at,
            bling_product_id=p.bling_product_id,
            bling_sync_error=p.bling_sync_error,
            bling_sync_attempted_at=p.bling_sync_attempted_at,
            bling_sync_done_at=p.bling_sync_done_at,
            valor_usd=p.valor_usd,
            valor_brl_realizado=p.valor_brl_realizado,
            frete_type=p.frete_type or "regular",
            custo_realizado=(
                (custo_realizado_num[p.id] / Decimal(custo_realizado_den[p.id]))
                .quantize(Decimal("0.01"))
                if custo_realizado_den.get(p.id, 0) > 0
                else None
            ),
            lote_quantidades=qty_by_pair.get(p.id, {}),
            lote_valores_usd=valor_usd_by_pair.get(p.id, {}),
            lote_custos_manuais=custo_manual_by_pair.get(p.id, {}),
            lote_target_skus=target_sku_by_pair.get(p.id, {}),
            lote_item_ids=item_id_by_pair.get(p.id, {}),
            dica_compras=importacao_estoque.dica_da_linha(vista, p.sku, p.id in abertos),
            # M-673: Descrição, Código (sem a tag) e Cor como o Estoque › Produtos mostra.
            **importacao_estoque.campos_do_cadastro(vista, do_estoque["codigo_estoque"]),
            created_at=p.created_at, updated_at=p.updated_at,
        ))
    return out


# ── M-615: prévia da lixeira do Estoque › Produtos ──────────────────


def _como_numero(d: Decimal | None) -> float | None:
    """O Disponível para a resposta (número no JSON); desconhecido = None."""
    return None if d is None else float(d)


async def _estoque_do_cadastro() -> dict[str, Decimal | None]:
    """{código minúsculo: Disponível do ERP} — a coluna Estoque do Produtos 2, numa leitura
    (services/disponivel_erp). ERP sem resposta: vazio (a prévia mostra o Estoque em branco)."""
    try:
        saldos = await disponivel_erp.ler_saldos()
    except disponivel_erp.ErpSemRespostaError as e:
        logger.warning("importacao.previa_exclusao_sem_estoque", err=str(e)[:200])
        return {}
    return {s.sku.strip().lower(): s.disponivel for s in saldos}


@router.post("/previa-exclusao", response_model=list[PreviaExclusaoOut])
async def previa_exclusao(
    body: PreviaExclusaoIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_erp_pedidos)],
) -> list[PreviaExclusaoOut]:
    """M-615 item 6: o que a lixeira do Estoque › Produtos faria na Compras — SÓ LEITURA (nada
    nasce, nada troca, nada é gravado). Quem pode: quem exclui produto no Estoque (quem entra no
    ERP inteiro, `deps.erp.require_erp_pedidos`).

    Recebe os códigos como a lixeira manda ao product.delete (com a tag, ex.: dg1021.pi) e devolve,
    para cada um que está na Compras (a linha do mesmo número que a tela mostra hoje, pela mesma
    vista: services/importacao_estoque), Nome, Código, Estoque (o Disponível do cadastro), Vendas
    30 dias e quantidade em lote aberto da linha, e o resultado: "Sai da tabela", "Continua com
    <outro código do número>" ou "Continua até o lote fechar"."""
    codigos = body.codigos()
    if not codigos:
        return []
    vista = await importacao_estoque.vista_do_estoque(session)
    if vista is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "compras_sem_leitura",
                "message": "Não consegui ler o Estoque da tela Compras. Tente de novo.",
            },
        )
    # As linhas da Compras, pelo número (o código sem a tag).
    linhas_do_numero: dict[str, list] = {}
    for linha in (
        await session.execute(
            select(
                ImportProduct.id,
                ImportProduct.categoria,
                ImportProduct.sku,
                ImportProduct.modelo_bling,
            ).order_by(ImportProduct.categoria, ImportProduct.sku)
        )
    ).all():
        if linha.sku and linha.sku.strip():
            linhas_do_numero.setdefault(vista.base_de(linha.sku), []).append(linha)
    pedidos = [(c, linhas_do_numero.get(vista.base_de(c), [])) for c in codigos]
    if not any(linhas for _, linhas in pedidos):
        return []

    # Quantidade em lote aberto (a mesma regra de com_quantidade_em_lote_aberto: item ≠ 0).
    em_lote: dict[UUID, int] = {
        pid: int(qtd or 0)
        for pid, qtd in (
            await session.execute(
                select(ImportLoteItem.product_id, func.sum(ImportLoteItem.quantidade))
                .join(ImportLote, ImportLote.id == ImportLoteItem.lote_id)
                .where(ImportLote.fechamento.is_(None), ImportLoteItem.quantidade != 0)
                .group_by(ImportLoteItem.product_id)
            )
        ).all()
    }
    vendas = await vendas_por_chave(session, _JANELAS_VENDAS[:1])
    indices_vendas = build_match_indexes(vendas.keys())
    estoque = await _estoque_do_cadastro()

    out: list[PreviaExclusaoOut] = []
    for codigo, linhas in pedidos:
        base = vista.da_linha(codigo)
        produto = (
            next((p for p in base.simples if p.chave == codigo.lower()), None)
            if base is not None
            else None
        )
        for linha in linhas:
            resultado = importacao_estoque.efeito_da_exclusao(
                vista, linha.categoria, linha.sku, codigos, linha.id in em_lote
            )
            if resultado is None:
                continue  # a linha não está na Compras hoje
            nome = (
                produto.nome
                if produto is not None and produto.nome
                else importacao_estoque.campos_do_estoque(
                    vista, linha.sku, linha.modelo_bling
                )["nome_estoque"]
            )
            chave = _chave_da_linha(linha.categoria, linha.sku)
            vendas_30d = _somar_janelas(
                vendas, match_one_sku_to_keys(chave, linha.categoria, *indices_vendas)
            )[0]
            out.append(PreviaExclusaoOut(
                codigo=codigo,
                nome=nome,
                estoque=_como_numero(estoque.get(codigo.lower())),
                vendas_30d=vendas_30d,
                quantidade_em_lote=em_lote.get(linha.id, 0),
                categoria=linha.categoria,
                codigo_compras=linha.sku,
                resultado=resultado,
            ))
    return out


# ── Auto-criação da linha na aba Kit (só Celular) ────────────────────
# Ao criar um produto de Celular na aba Importação, ele deve aparecer
# automaticamente como LINHA (base) na aba Kit — espelhando o seed 0117,
# onde cada produto celular virou 1 base pelo SKU completo.
#
# Por que SÓ celular:
#   * Mala usa 1 base por MODELO (b001). O SKU do produto carrega o
#     tamanho (b001.12, b001.20) e o tamanho é COLUNA/variação, não
#     linha — então produto novo não mapeia 1:1 pra uma base nova.
#   * Eletro não tem aba Kit.
#
# Por que acessórios ficam de fora:
#   Fone/carregador/aspirador/roteador são COMPONENTES de kit (as próprias
#   variações a001/a003/a004…), não produtos-base. Heurística robusta e
#   alinhada à estrutura "aparelho × cor" do Kit: é aparelho ⇔ modelo_bling
#   tem ' - <Cor>'. Todas as 115 bases celular existentes seguem esse
#   padrão; os únicos produtos sem ' - ' são justamente os acessórios.
def _celular_base_cor(modelo_bling: str | None) -> str | None:
    """Cor da base = trecho após o último ' - ' do modelo, 1ª letra
    maiúscula (igual ao seed 0117). 'Apple Ipad 11 128 GB - Azul' → 'Azul'.
    None quando não há ' - ' (acessório)."""
    if not modelo_bling or " - " not in modelo_bling:
        return None
    tail = modelo_bling.rsplit(" - ", 1)[-1].strip()
    if not tail:
        return None
    return tail[:1].upper() + tail[1:]


async def _maybe_create_kit_base_for_product(
    session: AsyncSession, product: ImportProduct,
) -> ImportKitBase | None:
    """Cria a linha da aba Kit correspondente a um produto de Celular
    recém-criado. Retorna a base criada, ou None quando não se aplica.

    Idempotente e defensivo:
      * Só celular; acessório (sem ' - <Cor>') não vira base.
      * `sku_base` é UNIQUE global — se já existe base com esse SKU (seed,
        produto recriado), não faz nada.
      * `ordem` = MAX+1 na categoria. O grid ordena por modelo/sku, então
        o valor só precisa ser NOT NULL — não afeta a exibição.
    """
    if (product.categoria or "").lower().strip() != "celular":
        return None
    if not product.modelo_bling or " - " not in product.modelo_bling:
        return None
    exists = (await session.execute(
        select(ImportKitBase.id)
        .where(ImportKitBase.sku_base == product.sku)
        .limit(1)
    )).scalar_one_or_none()
    if exists is not None:
        return None
    next_ordem = (await session.execute(
        select(func.coalesce(func.max(ImportKitBase.ordem), 0) + 1)
        .where(ImportKitBase.categoria == "celular")
    )).scalar() or 1
    base = ImportKitBase(
        categoria="celular",
        modelo_bling=product.modelo_bling,
        sku_base=product.sku,
        cor=_celular_base_cor(product.modelo_bling),
        ordem=int(next_ordem),
    )
    session.add(base)
    logger.info(
        "kit_base_auto_created",
        sku_base=base.sku_base, categoria="celular",
        product_id=str(product.id),
    )
    return base


@router.post("/products", response_model=ImportProductOut, status_code=status.HTTP_201_CREATED)
async def create_product(
    body: ImportProductCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "edit"))],
) -> ImportProductOut:
    row = ImportProduct(**body.model_dump())
    session.add(row)
    # Celular: cria a linha correspondente na aba Kit (import_kit_bases) na
    # MESMA transação, pro produto aparecer automaticamente na matriz. flush
    # antes garante row.id (default uuid4 é aplicado no flush) pro log.
    await session.flush()
    await _maybe_create_kit_base_for_product(session, row)
    await session.commit()
    await session.refresh(row)
    return ImportProductOut(
        id=row.id,
        categoria=row.categoria,
        fornecedor=row.fornecedor, modelo_china=row.modelo_china, cor_china=row.cor_china,
        fechamento=row.fechamento, tsa=row.tsa, modelo_bling=row.modelo_bling,
        sku=row.sku, cor=row.cor, custo_bling=row.custo_bling,
        estoque_bling=row.estoque_bling, consumo_diario=row.consumo_diario,
        maior_media_30d=row.maior_media_30d, duimp=row.duimp, ncm=row.ncm,
        memoria_consumo=None, reposicao_estoque=None, saldo_reposicao=None,
        nome_gerado=generate_product_name(row.categoria, row.modelo_bling, row.sku, row.cor),
        bling_sync_status=row.bling_sync_status,
        bling_sync_marked_at=row.bling_sync_marked_at,
        bling_product_id=row.bling_product_id,
        bling_sync_error=row.bling_sync_error,
        bling_sync_attempted_at=row.bling_sync_attempted_at,
        bling_sync_done_at=row.bling_sync_done_at,
        valor_usd=row.valor_usd,
        valor_brl_realizado=row.valor_brl_realizado,
        frete_type=row.frete_type or "regular",
        # custo_realizado NÃO computado aqui (resposta de create/patch
        # de UM produto, não tem o cross-join com lote items). Frontend
        # busca via /products?categoria=... depois pra ter o valor real.
        custo_realizado=None,
        lote_quantidades={},
        lote_valores_usd={},
        lote_custos_manuais={},
        created_at=row.created_at, updated_at=row.updated_at,
    )


@router.patch("/products/{row_id}", response_model=ImportProductOut)
async def patch_product(
    row_id: UUID,
    body: ImportProductPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "edit"))],
) -> ImportProductOut:
    row = await session.get(ImportProduct, row_id)
    if row is None:
        raise HTTPException(404, detail={"code": "product_not_found"})
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(row, k, v)
    await session.commit()
    await session.refresh(row)
    return ImportProductOut(
        id=row.id,
        categoria=row.categoria,
        fornecedor=row.fornecedor, modelo_china=row.modelo_china, cor_china=row.cor_china,
        fechamento=row.fechamento, tsa=row.tsa, modelo_bling=row.modelo_bling,
        sku=row.sku, cor=row.cor, custo_bling=row.custo_bling,
        estoque_bling=row.estoque_bling, consumo_diario=row.consumo_diario,
        maior_media_30d=row.maior_media_30d, duimp=row.duimp, ncm=row.ncm,
        memoria_consumo=None, reposicao_estoque=None, saldo_reposicao=None,
        nome_gerado=generate_product_name(row.categoria, row.modelo_bling, row.sku, row.cor),
        bling_sync_status=row.bling_sync_status,
        bling_sync_marked_at=row.bling_sync_marked_at,
        bling_product_id=row.bling_product_id,
        bling_sync_error=row.bling_sync_error,
        bling_sync_attempted_at=row.bling_sync_attempted_at,
        bling_sync_done_at=row.bling_sync_done_at,
        valor_usd=row.valor_usd,
        valor_brl_realizado=row.valor_brl_realizado,
        frete_type=row.frete_type or "regular",
        # custo_realizado NÃO computado aqui (resposta de create/patch
        # de UM produto, não tem o cross-join com lote items). Frontend
        # busca via /products?categoria=... depois pra ter o valor real.
        custo_realizado=None,
        lote_quantidades={},
        lote_valores_usd={},
        lote_custos_manuais={},
        created_at=row.created_at, updated_at=row.updated_at,
    )


@router.post(
    "/products/{row_id}/sync-bling",
    response_model=ImportProductOut,
    status_code=status.HTTP_200_OK,
)
async def sync_product_to_bling(
    row_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "edit"))],
) -> ImportProductOut:
    """Enfileira criação real do produto no Bling. Worker em
    `app.services.import_product_bling_create`:
      * nome:      generate_mala_name(modelo_bling, sku, cor)
      * categoria: 'mala' (via find_or_create_category)
      * custo:     row.custo_bling (preço de venda NÃO é enviado —
                   operador define no Bling)
      * formato:   'S' (simples)
    Após sucesso, cria Product local linkado pelo bling_product_id
    pra que kits possam usar como componente.

    Idempotente: worker pula se bling_product_id já preenchido.
    """
    row = await session.get(ImportProduct, row_id)
    if row is None:
        raise HTTPException(404, detail={"code": "product_not_found"})

    # Reseta estado de erro anterior (operador pode clicar de novo
    # após corrigir SKU inválido, falta de integration, etc).
    now = datetime.now(UTC)
    row.bling_sync_status = "pending"
    row.bling_sync_marked_at = now
    row.bling_sync_attempted_at = now
    row.bling_sync_error = None
    await session.commit()
    await session.refresh(row)

    try:
        pool = await get_arq_ui_pool()
        await pool.enqueue_job("sync_import_product_to_bling_job", str(row.id))
    except Exception as e:  # noqa: BLE001
        logger.warning(
            "import_product_enqueue_failed",
            product_id=str(row.id), err=str(e)[:200],
        )

    nome = generate_product_name(row.categoria, row.modelo_bling, row.sku, row.cor)
    return ImportProductOut(
        id=row.id,
        categoria=row.categoria,
        fornecedor=row.fornecedor, modelo_china=row.modelo_china, cor_china=row.cor_china,
        fechamento=row.fechamento, tsa=row.tsa, modelo_bling=row.modelo_bling,
        sku=row.sku, cor=row.cor, custo_bling=row.custo_bling,
        estoque_bling=row.estoque_bling, consumo_diario=row.consumo_diario,
        maior_media_30d=row.maior_media_30d, duimp=row.duimp, ncm=row.ncm,
        memoria_consumo=None, reposicao_estoque=None, saldo_reposicao=None,
        nome_gerado=nome,
        bling_sync_status=row.bling_sync_status,
        bling_sync_marked_at=row.bling_sync_marked_at,
        bling_product_id=row.bling_product_id,
        bling_sync_error=row.bling_sync_error,
        bling_sync_attempted_at=row.bling_sync_attempted_at,
        bling_sync_done_at=row.bling_sync_done_at,
        valor_usd=row.valor_usd,
        valor_brl_realizado=row.valor_brl_realizado,
        frete_type=row.frete_type or "regular",
        # custo_realizado NÃO computado aqui (resposta de create/patch
        # de UM produto, não tem o cross-join com lote items). Frontend
        # busca via /products?categoria=... depois pra ter o valor real.
        custo_realizado=None,
        lote_quantidades={},
        lote_valores_usd={},
        lote_custos_manuais={},
        created_at=row.created_at, updated_at=row.updated_at,
    )


@router.delete("/products/{row_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_product(
    row_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "delete"))],
) -> None:
    row = await session.get(ImportProduct, row_id)
    if row is None:
        raise HTTPException(404, detail={"code": "product_not_found"})
    await session.delete(row)
    await session.commit()


# ── Lotes ────────────────────────────────────────────────────────────


async def _enrich_lote(
    session: AsyncSession,
    lote: ImportLote,
    *,
    tem_pdfs: tuple[bool, bool] | None = None,
    fornecedor: str | None = None,
    empresa: str | None = None,
) -> ImportLoteOut:
    """Enrichment do lote pra resposta da UI. Convenções por categoria:

    `previsto`:
      * Se `lote.previsto_manual` setado (não null) → usa override.
        Celular usa isso pelo header de lote ativo (operador edita).
      * Senão → computed via SUM(quantidade × custo_bling) dos items.
        Mala usa isso (comportamento original preservado).

    `realizado`:
      * Mala/Eletro → lê `lote.realizado` (coluna gravada, operador edita).
      * Celular com taxa+frete_pct → SUM(custoBRL(valor_usd) × qty)
        usando params do próprio lote (fallback ImportCotacaoParams pra
        `adicional` quando não setado).
      * Celular sem taxa OU sem frete_pct (ex: i48, acessórios em
        massa) → SUM(item.custo_manual × qty). A fórmula USD×taxa não
        se aplica; operador digita o BRL direto por linha (migration
        0128).

    `saldo` = previsto - realizado, só quando há realizado: vazio ou 0 →
    0,00 (M-270, services/importacao_lote_contas.saldo_do_lote).
    `prazo` = (fechamento - abertura).days.

    M-272 (02/12/2026): a conta saiu daqui para
    services/importacao_lote_contas.contas_do_lote — a mesma função faz as
    contas do GET /lotes/resumo (todos os lotes de uma vez). Aqui fica só a
    leitura do lote: os itens com o produto numa consulta e, se o lote
    precisar, o Adicional da aba Cotação.

    M-271 (02/12/2026): `tem_pdfs` = (tem_simulacao_pdf, tem_di_pdf) já lidos
    na consulta do lote (_lotes_sem_conteudo_pdf), para quem lista não carregar
    o conteúdo dos PDFs (até 8 MB cada). Sem ele, o lote veio inteiro (rotas
    de um lote só, que gravam) e os PDFs são olhados nele.

    M-753 (11/12/2026): `fornecedor` = o nome do Fornecedor do lote, se quem chama já leu (a
    lista lê todos de uma vez); sem ele, lido aqui (só quando o lote tem Fornecedor). M-1105: a
    `empresa` (o apelido da Empresa compradora), do mesmo jeito.
    """
    itens = (await importacao_lote_contas.ler_itens_dos_lotes(session, [lote.id])).get(
        lote.id, []
    )
    adicional_padrao = (
        await importacao_lote_contas.adicional_padrao_celular(session)
        if importacao_lote_contas.precisa_do_adicional_padrao(lote)
        else None
    )
    partes = (await importacao_lote_contas.ler_partes_dos_lotes(session, [lote.id])).get(lote.id)
    contas = importacao_lote_contas.contas_do_lote(lote, itens, adicional_padrao, partes)
    if tem_pdfs is None:
        tem_pdfs = (lote.simulacao_pdf is not None, lote.di_pdf is not None)
    if fornecedor is None:
        fornecedor = await importacao_pagamento.nome_do_fornecedor(session, lote.fornecedor_id)
    if empresa is None and lote.company_id is not None:
        empresa = (
            await importacao_pagamento.nomes_das_empresas(session, {lote.company_id})
        ).get(lote.company_id)
    return _lote_out(
        lote,
        contas,
        tem_simulacao_pdf=tem_pdfs[0],
        tem_di_pdf=tem_pdfs[1],
        fornecedor=fornecedor,
        empresa=empresa,
    )


def _lotes_sem_conteudo_pdf():
    """M-271 (02/12/2026): a consulta dos lotes para LISTAR (GET /lotes, GET
    /lote-ativo e GET /lotes/resumo): o lote sem o conteúdo dos PDFs da
    Simulação e da DUIMP (até 8 MB cada; tocar neles dá erro), mais "tem ou
    não tem" de cada um, lidos no banco. Cada linha: (lote, tem_simulacao_pdf,
    tem_di_pdf)."""
    return select(
        ImportLote,
        ImportLote.simulacao_pdf.is_not(None),
        ImportLote.di_pdf.is_not(None),
    ).options(
        defer(ImportLote.simulacao_pdf, raiseload=True),
        defer(ImportLote.di_pdf, raiseload=True),
    )


def _lote_out(
    lote: ImportLote,
    contas: importacao_lote_contas.ContasDoLote,
    *,
    tem_simulacao_pdf: bool,
    tem_di_pdf: bool,
    fornecedor: str | None = None,
    empresa: str | None = None,
) -> ImportLoteOut:
    """A resposta do lote (GET /lotes e as outras rotas do lote; M-272: também
    cada item do GET /lotes/resumo, com os mesmos campos e formatos). Os PDFs
    nunca vão: só se tem ou não tem (quem chama diz, para o resumo não
    precisar ler o conteúdo)."""
    return ImportLoteOut(
        id=lote.id, categoria=lote.categoria, nome=lote.nome, abertura=lote.abertura,
        fechamento=lote.fechamento, realizado=contas.realizado,
        transportadora=lote.transportadora, obs=lote.obs,
        previsto_manual=lote.previsto_manual,
        taxa=lote.taxa, frete_pct=lote.frete_pct, adicional=lote.adicional,
        previsto=contas.previsto, saldo=contas.saldo, prazo=contas.prazo,
        is_aberto=lote.fechamento is None,
        # Migration 0138: agregados pro badge "Bling stock" no header do
        # lote (celular e mala; eletro fica zerado).
        bling_stock_total=contas.bling_stock_total,
        bling_stock_sent=contas.bling_stock_sent,
        bling_stock_skipped=contas.bling_stock_skipped,
        bling_stock_errors=contas.bling_stock_errors,
        di_numero=lote.di_numero,
        tem_simulacao_pdf=tem_simulacao_pdf,
        tem_di_pdf=tem_di_pdf,
        di_pagamento=lote.di_pagamento,
        fornecedor_id=lote.fornecedor_id,
        fornecedor=fornecedor if lote.fornecedor_id else None,
        pagamento_destino=lote.pagamento_destino,
        company_id=lote.company_id,
        empresa=empresa if lote.company_id else None,
    )


@router.get("/lote-ativo", response_model=ImportLoteOut | None)
async def get_lote_ativo(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "view"))],
    categoria: _CategoriaQ = "celular",
) -> ImportLoteOut | None:
    """Lote ativo = mais recente sem fechamento. Usado pelo header da
    aba Importação Celular como resumo. Retorna null se não houver
    lote aberto pra essa categoria — frontend mostra "Nenhum lote
    ativo" e botão pra criar.

    M-271 (02/12/2026): sem o conteúdo dos PDFs, só se tem ou não tem."""
    linha = (
        await session.execute(
            _lotes_sem_conteudo_pdf()
            .where(
                ImportLote.categoria == categoria,
                ImportLote.fechamento.is_(None),
            )
            .order_by(ImportLote.abertura.desc())
            .limit(1)
        )
    ).first()
    if linha is None:
        return None
    lote, tem_simulacao_pdf, tem_di_pdf = linha
    return await _enrich_lote(
        session, lote, tem_pdfs=(bool(tem_simulacao_pdf), bool(tem_di_pdf))
    )


@router.get("/lotes", response_model=list[ImportLoteOut])
async def list_lotes(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "view"))],
    categoria: _CategoriaQ = "mala",
) -> list[ImportLoteOut]:
    # M-271 (02/12/2026): listar não carrega o conteúdo dos PDFs (até 8 MB
    # cada, por lote): tem_simulacao_pdf/tem_di_pdf vêm da própria consulta.
    lotes = (
        await session.execute(
            # Ordem natural por nome (ML25, ML26, ML27…) — o operador
            # nomeia em sequência crescente. Ordenar por abertura.desc
            # quebrava a sequência quando um lote novo recebia data
            # mais recente que os anteriores.
            _lotes_sem_conteudo_pdf()
            .where(ImportLote.categoria == categoria)
            .order_by(ImportLote.nome)
        )
    ).all()
    # M-753: os nomes dos Fornecedores numa leitura só.
    nomes = await importacao_pagamento.nomes_dos_fornecedores(
        session, {lt.fornecedor_id for lt, _s, _d in lotes if lt.fornecedor_id}
    )
    # M-1105: os apelidos das Empresas compradoras numa leitura só (nenhuma sem empresa).
    empresas = await importacao_pagamento.nomes_das_empresas(
        session, {lt.company_id for lt, _s, _d in lotes if lt.company_id}
    )
    return [
        await _enrich_lote(
            session,
            lt,
            tem_pdfs=(bool(tem_sim), bool(tem_di)),
            fornecedor=nomes.get(lt.fornecedor_id) if lt.fornecedor_id else None,
            empresa=empresas.get(lt.company_id) if lt.company_id else None,
        )
        for lt, tem_sim, tem_di in lotes
    ]


@router.get("/fornecedores")
async def fornecedores_do_lote(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "view"))],
) -> list[dict[str, str]]:
    """M-754: a lista do campo Fornecedor do lote (painel e janela Fechar lote) — Cadastros ›
    Financeiro › Fornecedor, A–Z, só id e nome. O cadastro inteiro (documento, dados de pagamento)
    continua só do administrador (/api/financeiro/agentes); quem fecha o lote tem importacao."""
    return await importacao_pagamento.fornecedores(session)


@router.get("/empresas")
async def empresas_do_lote(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "view"))],
) -> list[dict[str, str]]:
    """M-1105: a lista do campo Empresa compradora do lote (o painel) — Cadastros › Empresas, A–Z,
    só id e apelido. O resto da empresa continua com a permissão `empresa` (/api/companies); quem
    edita o lote tem importacao."""
    return await importacao_pagamento.empresas(session)


# M-272 (02/12/2026): declarada ANTES de qualquer rota /lotes/{lote_id}, para
# "resumo" não ser lido como id. Não é a GET /resumo (linhas do Resumo).
@router.get("/lotes/resumo", response_model=ImportLotesResumoOut)
async def resumo_dos_lotes(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "view"))],
) -> ImportLotesResumoOut:
    """M-272 (02/12/2026), pedido do dono: "Em lote, do lado de mala, você vai
    fazer um resumo de todos os lotes: celular, eletro, mala. [...] Colocar o
    centro de custo dos produtos."

    Todos os lotes dos 3 departamentos, abertos e fechados (até o sem produto:
    zeros). Cada item tem os campos do GET /lotes, com as MESMAS contas
    (importacao_lote_contas.contas_do_lote, a mesma do _enrich_lote; saldo só
    com realizado), mais `centros_custo` (A–Z, sem repetir, dos produtos com
    quantidade no lote: o escolhido; vazio, o herdado — a mesma função do
    centro da M-270, importacao_estoque.centros_de_custo), `produtos` (quantos
    com quantidade maior que 0) e `quantidade` (a soma). Produto inativo ou
    fora da grade conta igual. `totais`: lotes, previsto, realizado, saldo
    (soma dos saldos) e quantidade.

    Número fixo de consultas, que não cresce com os lotes: os lotes (sem o
    conteúdo dos PDFs — só se tem ou não tem), os itens de todos com o
    produto, o Adicional da aba Cotação e UMA chamada da lista() do Estoque
    com os códigos distintos, sem o escopo de quem abriu (a linha da Tabela de
    Preços e a categoria achadas no servidor). Só leitura: nada é gravado.
    Ordem: importacao_lote_contas.ordem_do_resumo.
    """
    # Os PDFs (até 8 MB cada) nunca são lidos aqui: tocar neles dá erro
    # (M-271: a mesma consulta do GET /lotes, _lotes_sem_conteudo_pdf).
    lotes = (await session.execute(_lotes_sem_conteudo_pdf())).all()
    # M-982: só os lotes das categorias dos centros de custo da pessoa.
    minhas = await _categorias_da_pessoa(session, _u)
    if minhas is not None:
        lotes = [(lt, s, d) for lt, s, d in lotes if lt.categoria in minhas]
    # M-753: os nomes dos Fornecedores numa leitura só (nenhuma se nenhum lote tem): as consultas
    # não crescem com o número de lotes.
    fornecedores = await importacao_pagamento.nomes_dos_fornecedores(
        session, {lt.fornecedor_id for lt, _s, _d in lotes if lt.fornecedor_id}
    )
    # M-1105: as Empresas compradoras, também numa leitura só (nenhuma sem empresa).
    empresas = await importacao_pagamento.nomes_das_empresas(
        session, {lt.company_id for lt, _s, _d in lotes if lt.company_id}
    )
    itens = await importacao_lote_contas.ler_itens_dos_lotes(session)
    partes = await importacao_lote_contas.ler_partes_dos_lotes(session)
    adicional_padrao = await importacao_lote_contas.adicional_padrao_celular(session)

    codigos = sorted({
        (i.sku or "").strip()
        for lista_itens in itens.values()
        for i in importacao_lote_contas.com_quantidade(lista_itens)
        if (i.sku or "").strip()
    })
    centros: dict[str, str | None] = {}
    if codigos:
        try:
            # Savepoint: se a leitura do Estoque falhar, o resumo sai sem os
            # centros (fica no registro), com as contas iguais.
            async with session.begin_nested():
                centros = await importacao_estoque.centros_de_custo(session, codigos)
        except Exception as e:  # noqa: BLE001
            logger.warning(
                "importacao_resumo_lotes_centros_falhou",
                err=type(e).__name__, msg=str(e)[:300],
            )
            centros = {}

    saida: list[ImportLoteResumoItemOut] = []
    for lote, tem_simulacao_pdf, tem_di_pdf in lotes:
        do_lote = itens.get(lote.id, [])
        contas = importacao_lote_contas.contas_do_lote(
            lote, do_lote, adicional_padrao, partes.get(lote.id)
        )
        base = _lote_out(
            lote, contas,
            tem_simulacao_pdf=bool(tem_simulacao_pdf), tem_di_pdf=bool(tem_di_pdf),
            fornecedor=fornecedores.get(lote.fornecedor_id) if lote.fornecedor_id else None,
            empresa=empresas.get(lote.company_id) if lote.company_id else None,
        )
        com_qtd = importacao_lote_contas.com_quantidade(do_lote)
        saida.append(ImportLoteResumoItemOut(
            **base.model_dump(),
            centros_custo=importacao_lote_contas.nomes_a_z(
                centros.get((i.sku or "").strip()) for i in com_qtd
            ),
            produtos=len(com_qtd),
            quantidade=sum(int(i.quantidade or 0) for i in do_lote),
        ))
    saida.sort(key=lambda x: importacao_lote_contas.ordem_do_resumo(
        x.centros_custo, x.nome, str(x.id),
    ))

    centavo = Decimal("0.01")
    return ImportLotesResumoOut(
        items=saida,
        totais=ImportLotesResumoTotaisOut(
            lotes=len(saida),
            previsto=sum((x.previsto for x in saida), _ZERO).quantize(centavo),
            realizado=sum((x.realizado for x in saida), _ZERO).quantize(centavo),
            # A soma dos saldos (não previsto − realizado dos totais).
            saldo=sum((x.saldo for x in saida), _ZERO).quantize(centavo),
            quantidade=sum(x.quantidade for x in saida),
        ),
    )


def _custo_unitario_lote(lote: ImportLote, item: ImportLoteItem, prod: ImportProduct) -> Decimal:
    """Custo unitário do produto NAQUELE lote, espelhando o front.

    Celular: custoBRL = valor_usd × taxa × (1 + frete_pct) + adicional
    (params do próprio lote). Se faltar param/valor_usd, cai no
    custo_manual do item, senão no custo_bling do produto.
    Mala/Eletro: custo_bling do produto (com override custo_manual).
    """
    if lote.categoria == "celular" and item.valor_usd is not None \
            and lote.taxa is not None and lote.frete_pct is not None \
            and lote.adicional is not None:
        return (
            Decimal(item.valor_usd) * Decimal(lote.taxa)
            * (Decimal("1") + Decimal(lote.frete_pct))
            + Decimal(lote.adicional)
        )
    if item.custo_manual is not None:
        return Decimal(item.custo_manual)
    return Decimal(prod.custo_bling or 0)


@router.get("/lotes/{lote_id}/excel")
async def exportar_lote_excel(
    lote_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "view"))],
) -> Response:
    """Baixa o .xlsx de conferência de um lote: uma linha por produto
    DA CATEGORIA do lote (todos os SKUs da tabela, mesmo sem quantidade
    nesse lote), com o estoque da coluna Estoque da grade, quantidade e
    total = qtd × custo."""
    lote = await session.get(ImportLote, lote_id)
    if lote is None:
        raise HTTPException(404, detail={"code": "lote_not_found"})

    # TODOS os produtos da categoria do lote, na mesma ordenação da
    # tabela (modelo alfabético case-insensitive, NULLs no fim, sku de
    # tiebreaker). Antes o Excel só trazia produtos com quantidade > 0
    # no lote — pedido do operador: planilha completa pra planejar.
    products = (
        await session.execute(
            select(ImportProduct)
            .where(ImportProduct.categoria == lote.categoria)
            .order_by(
                ImportProduct.modelo_bling.is_(None),
                func.lower(ImportProduct.modelo_bling),
                ImportProduct.sku,
            )
        )
    ).scalars().all()

    items_by_pid = {
        item.product_id: item
        for item in (
            await session.execute(
                select(ImportLoteItem).where(ImportLoteItem.lote_id == lote_id)
            )
        ).scalars().all()
    }

    # Estoque: o mesmo da coluna Estoque da grade (_estoque_da_linha, como
    # no GET /products) — no celular a soma dos lotes da base (a019.cd
    # mostra a019.ci + .sp + .cd...), na mala e no eletro o SKU exato, só
    # produto ativo; sem SKU no Bling, o estoque manual. Antes era o
    # products.stock do SKU exato, em qualquer situação.
    indice_estoque = await carregar_indice(session)

    linhas = []
    for prod in products:
        item = items_by_pid.get(prod.id)
        qtd = int(item.quantidade or 0) if item is not None else 0
        if item is not None:
            custo = _custo_unitario_lote(lote, item, prod)
        else:
            custo = Decimal(prod.custo_bling or 0)
        estoque, _partes = _estoque_da_linha(indice_estoque, lote.categoria, prod)
        linhas.append(
            importacao_lote_excel.LinhaLote(
                modelo=prod.modelo_bling,
                sku=prod.sku,
                custo=custo,
                estoque=estoque,
                quantidade=qtd,
                total=custo * Decimal(qtd),
            )
        )

    conteudo = importacao_lote_excel.montar_xlsx(lote.nome, linhas)
    nome_arquivo = f"lote_{re.sub(r'[^A-Za-z0-9_-]+', '_', lote.nome or 'lote')}.xlsx"
    return Response(
        content=conteudo,
        media_type=importacao_lote_excel.LOTE_EXCEL_MEDIA,
        headers={"Content-Disposition": f'attachment; filename="{nome_arquivo}"'},
    )


# ── Simulação + DI (migration 0214) ────────────────────────────────────

_DI_PDF_MAX_BYTES = 8 * 1024 * 1024  # 8MB
# isatrading — contato fixo do pagamento da DI. É o `id` do Bling
# (o 108074 que aparece na tela é o CÓDIGO do contato, não serve na API).
_DI_CONTATO_BLING_ID = 17052389798
# Categoria "importado" das contas a pagar — mesmo id usado em todos os
# lançamentos manuais de lote do usuário (mala04, i14, I36...).
_DI_CATEGORIA_BLING_ID = 14693438796


async def _lote_or_404(session: AsyncSession, lote_id: UUID) -> ImportLote:
    lote = await session.get(ImportLote, lote_id)
    if lote is None:
        raise HTTPException(404, detail={"code": "lote_not_found"})
    return lote


async def _ler_pdf_do_lote(file: UploadFile, prefixo: str) -> bytes:
    """As conferências do PDF anexado ao lote: só PDF, não vazio, até 8 MB.

    M-271 (02/12/2026): a mesma função para a DUIMP (prefixo "di_pdf": os
    códigos di_pdf_tipo_invalido, di_pdf_vazio e di_pdf_grande não mudam) e
    para a Simulação (prefixo "simulacao_pdf": simulacao_pdf_tipo_invalido,
    simulacao_pdf_vazio e simulacao_pdf_grande). Recusado, quem chama não
    grava nada: o arquivo que estava no lote fica.
    """
    if (file.content_type or "").lower() != "application/pdf":
        raise HTTPException(400, detail={"code": f"{prefixo}_tipo_invalido"})
    # Lê no máximo 1 byte além do teto: basta para saber que passou dele.
    conteudo = await file.read(_DI_PDF_MAX_BYTES + 1)
    if not conteudo:
        raise HTTPException(400, detail={"code": f"{prefixo}_vazio"})
    if len(conteudo) > _DI_PDF_MAX_BYTES:
        raise HTTPException(413, detail={"code": f"{prefixo}_grande"})
    return conteudo


# M-271 (02/12/2026): o PDF do lote é trocado e apagado pela tela; o GET nunca
# pode sair do cache do navegador (trocado, já traz o novo; apagado, 404).
_PDF_SEM_CACHE = {"Cache-Control": "no-store"}


@router.get("/lotes/{lote_id}/simulacao-pdf")
async def baixar_simulacao_pdf(
    lote_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "view"))],
) -> Response:
    """Serve o PDF da simulação anexado ao lote: o antigo, gravado pelo
    Financeiro → Simulação (saiu em 05/11; o do ML27 continua abrindo), ou o
    anexado pela Importação desde a M-271 (POST …/simulacao)."""
    lote = await _lote_or_404(session, lote_id)
    if lote.simulacao_pdf is None:
        raise HTTPException(404, detail={"code": "simulacao_pdf_nao_encontrado"})
    nome = re.sub(r"[^A-Za-z0-9_-]+", "_", lote.nome or "lote")
    return Response(
        content=lote.simulacao_pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="simulacao_{nome}.pdf"',
            **_PDF_SEM_CACHE,
        },
    )


@router.post("/lotes/{lote_id}/simulacao", response_model=ImportLoteOut)
async def anexar_simulacao(
    lote_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "edit"))],
    file: Annotated[UploadFile, File()],
) -> ImportLoteOut:
    """M-271 (02/12/2026), pedido do dono: "Deixe o mesmo botão em simulação.
    Se tiver a simulação, o botão abre a simulação. O botão também vai servir
    para inserir a simulação."

    Anexa o PDF da Simulação ao lote, no molde do envio da DI: campo "file",
    só PDF, não vazio, até 8 MB (_ler_pdf_do_lote). Um por lote, em
    import_lotes.simulacao_pdf (a coluna que já existia; sem nome, data nem
    autor do arquivo); anexar outro troca; recusado, o que estava fica. Vale
    nos 3 departamentos, lote aberto ou fechado. Não mexe na DUIMP, no
    pagamento, no Resumo, no estoque nem na financeiro_simulacao; nada vai ao
    Bling. Responde o lote."""
    lote = await _lote_or_404(session, lote_id)
    lote.simulacao_pdf = await _ler_pdf_do_lote(file, "simulacao_pdf")
    await session.commit()
    await session.refresh(lote)
    return await _enrich_lote(session, lote)


@router.delete("/lotes/{lote_id}/simulacao-pdf", response_model=ImportLoteOut)
async def apagar_simulacao_pdf(
    lote_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "edit"))],
) -> ImportLoteOut:
    """M-271 (02/12/2026): apaga de vez o PDF da Simulação do lote (a coluna
    fica vazia; quem pergunta antes é a tela) e responde o lote. Lote sem o
    arquivo: a mesma resposta, sem erro. Não mexe no PDF da DUIMP, no
    pagamento, no Resumo, no estoque nem na financeiro_simulacao (a simulação
    do Financeiro continua lá)."""
    lote = await _lote_or_404(session, lote_id)
    if lote.simulacao_pdf is not None:
        lote.simulacao_pdf = None
        await session.commit()
        await session.refresh(lote)
    return await _enrich_lote(session, lote)


@router.post("/lotes/{lote_id}/di", response_model=ImportLoteOut)
async def anexar_di(
    lote_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "edit"))],
    file: Annotated[UploadFile, File()],
) -> ImportLoteOut:
    """Anexa o PDF da DI ao lote (upload manual)."""
    lote = await _lote_or_404(session, lote_id)
    conteudo = await _ler_pdf_do_lote(file, "di_pdf")
    lote.di_pdf = conteudo
    lote.di_pdf_filename = file.filename or "di.pdf"
    await session.commit()
    await session.refresh(lote)
    return await _enrich_lote(session, lote)


def _disposicao_do_pdf(nome: str) -> str:
    """M-275 (02/12/2026): o Content-Disposition do PDF com o nome original do
    arquivo. O cabeçalho só aceita latin-1: um nome com travessão ("DUIMP –
    EL02.pdf") ou com o acento que o Mac grava separado da letra ("ç" = "c" +
    cedilha) dava erro 500 e a janela do PDF não abria. Vai o nome em ASCII
    (acento tirado; o resto que não é letra, número, ponto, "_" ou "-" vira
    "_") em filename e o nome inteiro em filename*=UTF-8'' (o navegador usa
    este). Nada muda no banco."""
    nome = nome.replace("\\", "/").rsplit("/", 1)[-1].strip() or "di.pdf"
    sem_acento = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode("ascii")
    ascii_ = re.sub(r"[^A-Za-z0-9._-]+", "_", sem_acento).strip("_") or "di.pdf"
    return (
        f'attachment; filename="{ascii_}";'
        f" filename*=UTF-8''{quote(nome, safe='')}"
    )


@router.get("/lotes/{lote_id}/di-pdf")
async def baixar_di_pdf(
    lote_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "view"))],
) -> Response:
    """Serve o PDF da DI anexado ao lote."""
    lote = await _lote_or_404(session, lote_id)
    if lote.di_pdf is None:
        raise HTTPException(404, detail={"code": "di_pdf_nao_encontrado"})
    return Response(
        content=lote.di_pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": _disposicao_do_pdf(lote.di_pdf_filename or "di.pdf"),
            **_PDF_SEM_CACHE,
        },
    )



@router.delete("/lotes/{lote_id}/di-pdf", response_model=ImportLoteOut)
async def apagar_di_pdf(
    lote_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "edit"))],
) -> ImportLoteOut:
    """M-271 (02/12/2026), pedido do dono: "Em [DUIMP], deixe sempre o número
    da [DUIMP] e um botão ao lado para arquivar o PDF. [...] ele vai dar a
    opção de inserir ou apagar."

    Apaga de vez o PDF da DUIMP do lote (o arquivo e o nome dele; quem
    pergunta antes é a tela) e responde o lote. Lote sem o arquivo: a mesma
    resposta, sem erro. O número (di_numero), o pagamento (di_pagamento e as
    parcelas já lançadas no Bling), as datas, o Resumo, o estoque e o PDF da
    Simulação ficam como estão; nada vai ao Bling."""
    lote = await _lote_or_404(session, lote_id)
    if lote.di_pdf is not None or lote.di_pdf_filename is not None:
        lote.di_pdf = None
        lote.di_pdf_filename = None
        await session.commit()
        await session.refresh(lote)
    return await _enrich_lote(session, lote)


def _add_months(d: date, meses: int) -> date:
    """Soma meses clampando o dia no fim do mês (31/01 + 1m = 28/02)."""
    total = d.month - 1 + meses
    ano = d.year + total // 12
    mes = total % 12 + 1
    dia = min(d.day, calendar.monthrange(ano, mes)[1])
    return date(ano, mes, dia)


@router.post("/lotes/{lote_id}/di-pagamento", response_model=ImportLoteOut)
async def lancar_di_pagamento(
    lote_id: UUID,
    body: DiPagamentoIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "edit"))],
) -> ImportLoteOut:
    """Lança o pagamento da DI no Bling (contas a pagar) em N parcelas
    no nome do contato isatrading. Divide valor_total igualmente com o
    resto de centavos na última parcela; vencimentos mensais/semanais."""
    lote = await _lote_or_404(session, lote_id)
    if (lote.di_pagamento or {}).get("status") == "ok":
        raise HTTPException(422, detail={"code": "di_pagamento_ja_lancado"})
    # Sem o nº da DI o histórico sai "DI — lote X" e o financeiro não
    # consegue casar a conta a pagar com o despacho.
    if not (lote.di_numero or "").strip():
        raise HTTPException(422, detail={"code": "di_sem_numero"})

    from app.services.nf_emissao_gerar import _bling_client_opt

    client = await _bling_client_opt(session)
    if client is None:
        raise HTTPException(422, detail={"code": "bling_sem_integracao"})

    n = body.parcelas
    centavos = Decimal("0.01")
    valor_parcela = (body.valor_total / n).quantize(centavos)
    ultima = body.valor_total - valor_parcela * (n - 1)
    hoje = datetime.now(UTC).date().isoformat()
    di_ref = f"DI {lote.di_numero}" if lote.di_numero else "DI"

    ids: list[int] = []
    erro: str | None = None
    for i in range(n):
        valor = ultima if i == n - 1 else valor_parcela
        if body.periodo == "semanal":
            venc = body.primeiro_vencimento + timedelta(weeks=i)
        else:
            venc = _add_months(body.primeiro_vencimento, i)
        # nº do documento = nome do lote (padrão manual do usuário:
        # "mala04/2" por parcela quando parcelado, só o nome se única).
        numero_doc = lote.nome if n == 1 else f"{lote.nome}/{i + 1}"
        try:
            criado = await client.create_conta_pagar(
                contato_id=_DI_CONTATO_BLING_ID,
                valor=float(valor),
                vencimento=venc.isoformat(),
                data_emissao=hoje,
                historico=f"{di_ref} — lote {lote.nome} — parcela {i + 1}/{n}",
                categoria_id=_DI_CATEGORIA_BLING_ID,
                numero_documento=numero_doc,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "di_pagamento_parcela_falhou",
                lote_id=str(lote_id), parcela=i + 1, error=str(exc),
            )
            erro = str(exc)[:300]
            break
        conta_id = criado.get("id")
        if conta_id is not None:
            ids.append(conta_id)

    lote.di_pagamento = {
        "status": "ok" if erro is None else "erro",
        "erro": erro,
        "valor_total": str(body.valor_total),
        "parcelas": n,
        "periodo": body.periodo,
        "primeiro_vencimento": body.primeiro_vencimento.isoformat(),
        "lancado_em": datetime.now(UTC).isoformat(),
        "bling_ids": ids,
    }
    await session.commit()
    await session.refresh(lote)
    if erro is not None:
        raise HTTPException(
            502,
            detail={"code": "di_pagamento_parcial", "lancadas": len(ids), "erro": erro},
        )
    return await _enrich_lote(session, lote)


@router.post("/lotes", response_model=ImportLoteOut, status_code=status.HTTP_201_CREATED)
async def create_lote(
    body: ImportLoteCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "edit"))],
) -> ImportLoteOut:
    # Pra celular, prefill taxa/frete_pct/adicional da ImportCotacaoParams
    # quando o body não vier com valores explícitos. Mala ignora (campos
    # ficam NULL). Operador pode editar por lote depois via PATCH.
    taxa = body.taxa
    frete_pct = body.frete_pct
    adicional = body.adicional
    if body.categoria == "celular" and (taxa is None or frete_pct is None or adicional is None):
        cot = (await session.execute(
            select(ImportCotacaoParams).where(ImportCotacaoParams.categoria == "celular")
        )).scalar_one_or_none()
        if cot is not None:
            if taxa is None:
                taxa = cot.taxa_cambio
            if frete_pct is None:
                frete_pct = cot.frete_regular_pct
            if adicional is None:
                adicional = cot.adicional
    row = ImportLote(
        nome=body.nome, abertura=body.abertura, categoria=body.categoria,
        transportadora=body.transportadora, obs=body.obs,
        taxa=taxa, frete_pct=frete_pct, adicional=adicional,
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return await _enrich_lote(session, row)


@router.patch("/lotes/{lote_id}", response_model=ImportLoteOut)
async def patch_lote(
    lote_id: UUID,
    body: ImportLotePatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "edit"))],
) -> ImportLoteOut:
    row = await session.get(ImportLote, lote_id)
    if row is None:
        raise HTTPException(404, detail={"code": "lote_not_found"})

    was_closed = row.fechamento is not None
    data = body.model_dump(exclude_unset=True)
    # M-739 (10/12/2026): fechar é só pela janela Fechar lote (POST /lotes/{id}/fechar, com a
    # divisão entre os armazéns). O PATCH que fecharia é recusado e o lote fica aberto; trocar a
    # data de um lote já fechado e reabrir (data null) seguem aqui.
    if not was_closed and data.get("fechamento") is not None:
        raise HTTPException(
            400,
            detail={
                "code": "fechar_pela_janela",
                "message": "Feche o lote pela janela Fechar lote.",
            },
        )
    # M-753: o Fornecedor é do cadastro Financeiro (papel fornecedor); null tira. Com as contas
    # do lote já lançadas, ele não muda mais (as contas são do Fornecedor de quando fechou).
    if "fornecedor_id" in data and data["fornecedor_id"] != row.fornecedor_id:
        if await importacao_pagamento.conta_lancada(session, row.id):
            raise HTTPException(
                400,
                detail={
                    "code": "fornecedor_lancado",
                    "message": importacao_pagamento.MSG_FORNECEDOR_LANCADO,
                },
            )
    if data.get("fornecedor_id") is not None:
        try:
            await importacao_pagamento.conferir_fornecedor(session, data["fornecedor_id"])
        except importacao_fechar.RecusaError as exc:
            raise _recusa_do_fechar(exc) from None
    # M-1105: a Empresa compradora, travada como o Fornecedor (contas lançadas: não muda mais).
    if "company_id" in data and data["company_id"] != row.company_id:
        if await importacao_pagamento.conta_lancada(session, row.id):
            raise HTTPException(
                400,
                detail={
                    "code": "empresa_lancada",
                    "message": importacao_pagamento.MSG_EMPRESA_LANCADA,
                },
            )
        if data["company_id"] is not None:
            try:
                await importacao_pagamento.conferir_empresa(session, data["company_id"])
            except importacao_fechar.RecusaError as exc:
                raise _recusa_do_fechar(exc) from None
    for k, v in data.items():
        setattr(row, k, v)
    # M-753: reabrindo um lote fechado antes do pagamento no fechamento, ele fecha de novo sem
    # pedir o pagamento (services/importacao_pagamento.marcar_ao_reabrir).
    if was_closed and row.fechamento is None:
        importacao_pagamento.marcar_ao_reabrir(row)
    await session.commit()
    await session.refresh(row)

    # Transition closed → open (operador apagou a data de fechamento):
    # limpa o estado de push SÓ dos items que não completaram (skipped/
    # error, pushed_at NULL) — re-fechar retenta esses. Items 'sent'
    # ficam intocados: apagar a marca deles faria o re-fechamento
    # LANÇAR O ESTOQUE EM DOBRO no Bling (lote de 40 malas → 40 entradas
    # duplicadas). Correção de target_sku não precisa reabrir: o PATCH
    # do item já re-enfileira sozinho (patch_lote_item).
    if was_closed and row.categoria in ("celular", "mala") and row.fechamento is None:
        from sqlalchemy import update as sql_update

        await session.execute(
            sql_update(ImportLoteItem)
            .where(
                ImportLoteItem.lote_id == row.id,
                ImportLoteItem.bling_stock_pushed_at.is_(None),
            )
            .values(
                bling_stock_status=None,
                bling_stock_error=None,
            )
        )
        await session.commit()
        logger.info(
            "importacao_lote_bling_stock_reset",
            lote_id=str(row.id), nome=row.nome,
        )

    return await _enrich_lote(session, row)


# ── M-739 (10/12/2026): Fechar lote — a Entrada só no Estoque do DaVinci, dividida entre os
# armazéns escolhidos para cada produto (services/importacao_fechar.py). Nada sai do DaVinci.


def _recusa_do_fechar(exc: importacao_fechar.RecusaError) -> HTTPException:
    return HTTPException(exc.status, detail={"code": exc.code, "message": exc.message})


async def _lote_fechado_out(
    session: AsyncSession, lote: ImportLote, falhas: list[dict[str, str]]
) -> ImportLoteFechadoOut:
    base = await _enrich_lote(session, lote)
    return ImportLoteFechadoOut(**base.model_dump(), falhas=falhas)


@router.get("/lotes/{lote_id}/fechar")
async def previa_do_fechar_lote(
    lote_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "view"))],
) -> dict:
    """O que a janela "Fechar lote AG001" mostra: itens com quantidade, armazéns e o já lançado.
    M-753: e a seção Pagamento — o Fornecedor do lote, Frete %, Valor realizado, o frete e o
    total em US$ (a conta da aba Frete), o centro de custo, a observação e se já há conta."""
    row = await session.get(ImportLote, lote_id)
    if row is None:
        raise HTTPException(404, detail={"code": "lote_not_found"})
    saida = await importacao_fechar.previa(session, row)
    realizado = (await _enrich_lote(session, row)).realizado
    # Lote fechado antes da M-753 e reaberto: sem a seção (fecha como sempre fechou).
    if importacao_pagamento.pede_pagamento(row):
        saida["pagamento"] = await importacao_pagamento.previa(session, row, realizado)
    return saida


@router.post("/lotes/{lote_id}/fechar/contas-previa")
async def previa_das_contas_do_lote(
    lote_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "view"))],
    body: Annotated[dict, Body()],
) -> list[dict]:
    """M-753: "Contas que serão lançadas" da janela Fechar lote — {parcelas: 1..120, vencimento:
    "AAAA-MM-DD"} com o Valor realizado do lote, pela regra da Contas (1 = uma conta só, Parcela
    "—"). Não grava. Sem Valor realizado: 400 sem_realizado."""
    row = await session.get(ImportLote, lote_id)
    if row is None:
        raise HTTPException(404, detail={"code": "lote_not_found"})
    realizado = (await _enrich_lote(session, row)).realizado
    try:
        if Decimal(realizado or 0) <= 0:
            raise importacao_fechar.RecusaError(
                "sem_realizado", importacao_pagamento.MSG_SEM_REALIZADO
            )
        prazo = importacao_pagamento.ler_prazo(body)
        lista = importacao_pagamento.lancamentos(realizado, prazo)
    except importacao_fechar.RecusaError as exc:
        raise _recusa_do_fechar(exc) from None
    return [
        {
            "parcela": x.rotulo("pagar"),
            "vencimento": x.vencimento.isoformat(),
            "valor": str(x.valor),
        }
        for x in lista
    ]


@router.post("/lotes/{lote_id}/fechar", response_model=ImportLoteFechadoOut)
async def fechar_lote(
    lote_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("importacao", "edit"))],
    body: Annotated[dict, Body()],
) -> ImportLoteFechadoOut:
    """{fechamento: "2026-12-10", divisao: [{item_id, armazem: ".sp", quantidade: 60}],
    pagamento: {fornecedor_id, destino: "frete" | "contas", prazo: {parcelas, vencimento}}}
    (M-875: em "frete" o fornecedor_id é opcional; sem ele, o do lote fica como está).
    Confere tudo antes (um problema = 400 {code, message}, nada gravado); passou, grava a divisão,
    o fechamento (com a linha do Resumo, como sempre) e o pagamento (M-753: o Fornecedor e o
    destino no lote e, em "contas", as contas a pagar, na mesma gravação) e lança cada parte > 0
    no Estoque do DaVinci. O lote fica fechado mesmo se uma parte falhar (`falhas` diz produto,
    armazém e motivo). O lote que já lançou as contas (reaberto) não lança de novo e não muda o
    destino: o pagamento nem é pedido."""
    row = (
        await session.execute(
            select(ImportLote).where(ImportLote.id == lote_id).with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(404, detail={"code": "lote_not_found"})
    try:
        fechamento = date.fromisoformat(str(body.get("fechamento") or ""))
    except ValueError:
        raise HTTPException(
            400, detail={"code": "fechamento", "message": "Informe a data do fechamento."}
        ) from None
    tags = await importacao_fechar.armazens(session)
    itens = await importacao_fechar.itens_do_lote(session, row.id, tags)
    lancadas = [
        importacao_fechar.Parte(d.item_id, d.armazem, d.quantidade)
        for d in await importacao_fechar.divisao_do_lote(session, row.id)
        if d.situacao == importacao_fechar.LANCADA
    ]
    plano: importacao_pagamento.Plano | None = None
    try:
        partes = importacao_fechar.conferir(
            row.fechamento is not None, itens, tags, body.get("divisao"), lancadas
        )
        # M-753: o pagamento (Fornecedor; Planilha de frete ou Contas › Pagar). Já lançado
        # (lote reaberto) ou lote fechado antes da M-753 e reaberto: nada a pedir.
        pede = importacao_pagamento.pede_pagamento(row)
        if pede and not await importacao_pagamento.conta_lancada(session, row.id):
            realizado = (await _enrich_lote(session, row)).realizado
            plano = await importacao_pagamento.preparar(
                session,
                row,
                importacao_pagamento.conferir(body.get("pagamento"), row.frete_pct, realizado),
                realizado,
            )
        # O Estoque diz se cada parte nova entra (produto que não existe, kit, inativo, mala e
        # eletro fora do .cd): recusou ou não respondeu, nada é gravado e o lote fica aberto.
        await importacao_fechar.conferir_no_estoque(user, itens, partes, lancadas)
    except importacao_fechar.RecusaError as exc:
        raise _recusa_do_fechar(exc) from None

    await importacao_fechar.gravar_divisao(session, row.id, partes)
    row.fechamento = fechamento
    contas_novas = (
        importacao_pagamento.gravar(session, row, plano, fechamento, user.id) if plano else []
    )
    await session.flush()
    # A linha do Resumo com o saldo do lote na hora de fechar (como o PATCH fazia).
    enriched = await _enrich_lote(session, row)
    session.add(
        ImportResumo(
            data=row.fechamento,
            lote_id=row.id,
            lote_nome=row.nome,
            saldo=enriched.saldo,
            categoria=row.categoria,
        )
    )
    await session.commit()
    await session.refresh(row)
    logger.info(
        "importacao_lote_fechado",
        lote_id=str(row.id), nome=row.nome, saldo=str(enriched.saldo), partes=len(partes),
        pagamento=row.pagamento_destino, contas=len(contas_novas),
    )
    falhas = await importacao_fechar.lancar(session, row, user)
    await session.refresh(row)
    return await _lote_fechado_out(session, row, falhas)


@router.post("/lotes/{lote_id}/fechar/retentar", response_model=ImportLoteFechadoOut)
async def retentar_entrada_do_lote(
    lote_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("importacao", "edit"))],
) -> ImportLoteFechadoOut:
    """Lança de novo só as partes que ainda não entraram (com erro ou paradas no meio), pela
    divisão gravada. Lote fechado antes deste pedido (sem divisão): 400."""
    row = await session.get(ImportLote, lote_id)
    if row is None:
        raise HTTPException(404, detail={"code": "lote_not_found"})
    if row.fechamento is None:
        raise HTTPException(
            400, detail={"code": "lote_aberto", "message": "Feche o lote pela janela Fechar lote."}
        )
    divisao = await importacao_fechar.divisao_do_lote(session, row.id)
    if not divisao:
        tags = await importacao_fechar.armazens(session)
        itens = await importacao_fechar.itens_do_lote(session, row.id, tags)
        if any(i.quantidade > 0 for i in itens):
            raise HTTPException(
                400, detail={"code": "sem_divisao", "message": importacao_fechar.MSG_ANTES}
            )
        return await _lote_fechado_out(session, row, [])
    await importacao_fechar.lancar(session, row, user)
    await session.refresh(row)
    return await _lote_fechado_out(
        session, row, await importacao_fechar.falhas_do_lote(session, row.id)
    )


@router.delete("/lotes/{lote_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_lote(
    lote_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "delete"))],
) -> None:
    row = await session.get(ImportLote, lote_id)
    if row is None:
        raise HTTPException(404, detail={"code": "lote_not_found"})
    await session.delete(row)
    await session.commit()


# ── LoteItem (upsert per cell) ─────────────────────────────────────


@router.put("/lotes/{lote_id}/items", status_code=status.HTTP_200_OK)
async def upsert_lote_item(
    lote_id: UUID,
    body: ImportLoteItemUpsert,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "edit"))],
) -> dict:
    """Upsert (lote, product) — quantidade + valor_usd opcional. Quantidade
    0 deleta a row inteira. Body com `valor_usd=None` mantém o valor
    existente (model_dump exclude_unset não passa por aqui — `valor_usd`
    sempre é setado quando vem no body, então `None` significa "limpa".
    Pra manter, NÃO passe o campo)."""
    lote = await session.get(ImportLote, lote_id)
    if lote is None:
        raise HTTPException(404, detail={"code": "lote_not_found"})
    prod = await session.get(ImportProduct, body.product_id)
    if prod is None:
        raise HTTPException(404, detail={"code": "product_not_found"})

    existing = (
        await session.execute(
            select(ImportLoteItem).where(
                and_(
                    ImportLoteItem.lote_id == lote_id,
                    ImportLoteItem.product_id == body.product_id,
                )
            )
        )
    ).scalar_one_or_none()

    # Quantidade 0 + sem valor_usd → delete. Se vier valor_usd não-null,
    # operador pode estar setando "só o preço" antes de definir a qty —
    # nesse caso cria/atualiza a row com qty=0 e o valor.
    if body.quantidade == 0 and body.valor_usd is None:
        if existing is not None:
            await session.delete(existing)
            await session.commit()
        return {"ok": True, "quantidade": 0}

    fields = body.model_dump(exclude_unset=True)
    if existing is None:
        new_item = ImportLoteItem(
            lote_id=lote_id, product_id=body.product_id,
            quantidade=body.quantidade,
            valor_usd=body.valor_usd,
        )
        session.add(new_item)
        await session.commit()
        item_id = new_item.id
    else:
        existing.quantidade = body.quantidade
        if "valor_usd" in fields:
            existing.valor_usd = body.valor_usd
        await session.commit()
        item_id = existing.id
    return {
        "ok": True,
        "quantidade": body.quantidade,
        "valor_usd": float(body.valor_usd) if body.valor_usd is not None else None,
        # item_id retornado pra o frontend conseguir disparar um PATCH
        # subsequente em campos específicos (ex: custo_manual em lotes
        # sem taxa/frete). Migration 0128.
        "item_id": str(item_id),
    }


# ── Resumo (lançamentos financeiros) ──────────────────────────────


@router.get("/resumo", response_model=ImportResumoList)
async def list_resumo(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "view"))],
    categoria: _CategoriaQ = "mala",
) -> ImportResumoList:
    rows = (
        await session.execute(
            # ImportResumo is append-only and has no created_at — sort
            # by (data, id) so rows with the same data stay in insert
            # order (UUID v4 isn't time-ordered but the secondary sort
            # at least makes the response stable across calls).
            select(ImportResumo)
            .where(ImportResumo.categoria == categoria)
            # Ajuste manual de frete (transportadora setada) pertence só à
            # aba Frete — não é lançamento financeiro do Resumo. list_frete
            # usa o filtro simétrico (transportadora IS NOT NULL); aqui
            # ficamos só com lotes fechados + lançamentos avulsos.
            .where(ImportResumo.transportadora.is_(None))
            .order_by(ImportResumo.data, ImportResumo.id)
        )
    ).scalars().all()
    total = sum((Decimal(r.saldo) for r in rows), _ZERO)
    return ImportResumoList(
        items=[ImportResumoOut.model_validate(r, from_attributes=True) for r in rows],
        total=total,
    )


@router.post("/resumo", response_model=ImportResumoOut, status_code=status.HTTP_201_CREATED)
async def create_resumo(
    body: ImportResumoCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "edit"))],
) -> ImportResumoOut:
    row = ImportResumo(**body.model_dump())
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return ImportResumoOut.model_validate(row, from_attributes=True)


@router.delete("/resumo/{row_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_resumo(
    row_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "delete"))],
) -> None:
    row = await session.get(ImportResumo, row_id)
    if row is None:
        raise HTTPException(404, detail={"code": "resumo_not_found"})
    await session.delete(row)
    await session.commit()


@router.patch("/resumo/{row_id}", response_model=ImportResumoOut)
async def patch_resumo(
    row_id: UUID,
    body: ImportResumoPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "edit"))],
) -> ImportResumoOut:
    """Atualiza campos editáveis de uma linha do Resumo. Cobre tanto
    "anotar obs" (uso original) quanto "editar ajuste manual de frete"
    (transportadora/data/saldo/lote_nome).

    Esvaziar `transportadora` removeria a row da aba Frete (filtro é
    `transportadora IS NOT NULL` em list_frete) — bloqueado aqui pra
    evitar perda silenciosa.
    """
    row = await session.get(ImportResumo, row_id)
    if row is None:
        raise HTTPException(404, detail={"code": "resumo_not_found"})
    fields = body.model_dump(exclude_unset=True)
    if "transportadora" in fields:
        v = fields["transportadora"]
        if v is None or (isinstance(v, str) and not v.strip()):
            raise HTTPException(
                422, detail={"code": "transportadora_required"},
            )
    for k, v in fields.items():
        if v is not None:
            setattr(row, k, v)
    await session.commit()
    await session.refresh(row)
    return ImportResumoOut.model_validate(row, from_attributes=True)


# ── Frete (aba Frete do Celular, etapa 4) ──────────────────────────


@router.get("/frete", response_model=ImportFreteList)
async def list_frete(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "view"))],
    categoria: _CategoriaQ = "celular",
    transportadora: str | None = None,
    pago: bool | None = None,
) -> ImportFreteList:
    """Agregação da aba Frete. Combina (1) items dos lotes com seus
    produtos linkados + (2) ajustes manuais (linhas de ImportResumo
    com transportadora setada, na mesma categoria).

    Fórmula (em DÓLAR — Excel do operador):
    - `valor_unit`: item.valor_usd (preço unitário no lote)
    - `total`: valor_usd × quantidade
    - `frete_pct`: lote.frete_pct (frete do LOTE — não do produto)
    - `saldo`: total × frete_pct sempre que `total` existir — projeção
      pré-fechamento e débito pós-fechamento. O frontend distingue
      visualmente (vermelho só pra dívida real: lote fechado + !pago).

    Cards no topo (todos em US$):
    - `total_a_entregar`: SUM(total) de items em lotes sem fechamento
    - `saldo_a_pagar`: SUM(saldo) de items com fechamento E !pago.
      O gate "só conta no a pagar quando fechado" vive APENAS no
      acumulador abaixo (if/elif), NÃO na computação do saldo da linha.
    """
    # Items dos lotes desta categoria + produto. Filtra:
    # - `lote.frete_pct IS NOT NULL`: frete % é parte da fórmula, sem ele
    #   não há como calcular saldo.
    # - `item.custo_manual IS NULL`: lotes de custo digitado na mão (I48,
    #   acessórios em massa) ficam fora — não passam por transportadora
    #   regular. Diferente do filtro antigo (taxa IS NOT NULL), que
    #   sumia indevidamente lotes válidos sem câmbio definido (ex: AG257),
    #   porque a aba Frete é toda em USD — câmbio não entra.
    items_q = (
        select(ImportLoteItem, ImportLote, ImportProduct)
        .join(ImportLote, ImportLote.id == ImportLoteItem.lote_id)
        .join(ImportProduct, ImportProduct.id == ImportLoteItem.product_id)
        .where(ImportLote.categoria == categoria)
        .where(ImportLote.frete_pct.isnot(None))
        .where(ImportLoteItem.custo_manual.is_(None))
        # M-753: o lote pago pela Contas › Pagar sai da aba Frete (não é cobrado duas vezes).
        .where(ImportLote.pagamento_destino.is_distinct_from("contas"))
        .order_by(ImportLote.abertura.desc(), ImportLote.nome, ImportProduct.sku)
        # M-271 (02/12/2026): o lote vem uma vez por item; os PDFs dele (até
        # 8 MB cada, agora também a Simulação anexada na Importação) não são
        # usados aqui e não são lidos.
        .options(
            defer(ImportLote.simulacao_pdf, raiseload=True),
            defer(ImportLote.di_pdf, raiseload=True),
        )
    )
    if transportadora:
        items_q = items_q.where(ImportLote.transportadora == transportadora)
    if pago is not None:
        items_q = items_q.where(ImportLoteItem.pago == pago)

    item_rows = (await session.execute(items_q)).all()

    rows: list[ImportFreteRow] = []
    total_a_entregar = _ZERO
    saldo_a_pagar = _ZERO
    transportadora_set: set[str] = set()

    for item, lote, prod in item_rows:
        if lote.transportadora:
            transportadora_set.add(lote.transportadora)
        # Tudo em USD. `valor_usd` é o preço unitário do produto NAQUELE
        # lote (item.valor_usd). Quando None, a linha aparece sem
        # valor/total/saldo — operador ainda não preencheu na aba
        # Importação.
        valor_unit = Decimal(item.valor_usd) if item.valor_usd is not None else None
        qty = Decimal(item.quantidade or 0)
        total = valor_unit * qty if valor_unit is not None else None
        frete_pct = Decimal(lote.frete_pct)
        is_fechado = lote.fechamento is not None
        saldo = (
            (total * frete_pct).quantize(Decimal("0.01"))
            if total is not None
            else None
        )
        rows.append(ImportFreteRow(
            kind="item",
            id=item.id,
            transportadora=lote.transportadora,
            lote_id=lote.id,
            lote_nome=lote.nome,
            abertura=lote.abertura,
            fechamento=lote.fechamento,
            modelo_bling=prod.modelo_bling,
            sku=prod.sku,
            quantidade=item.quantidade,
            valor_unit=valor_unit,
            total=total.quantize(Decimal("0.01")) if total is not None else None,
            frete_pct=frete_pct,
            saldo=saldo,
            pago=bool(item.pago),
            obs=None,
        ))
        if not is_fechado and total is not None:
            total_a_entregar += total
        elif saldo is not None and not item.pago:
            saldo_a_pagar += saldo

    # Ajustes manuais — entries de ImportResumo com transportadora set.
    ajustes_q = (
        select(ImportResumo)
        .where(
            ImportResumo.categoria == categoria,
            ImportResumo.transportadora.isnot(None),
        )
        .order_by(ImportResumo.data.desc())
    )
    if transportadora:
        ajustes_q = ajustes_q.where(ImportResumo.transportadora == transportadora)

    for aj in (await session.execute(ajustes_q)).scalars().all():
        if aj.transportadora:
            transportadora_set.add(aj.transportadora)
        saldo_aj = Decimal(aj.saldo or 0)
        rows.append(ImportFreteRow(
            kind="ajuste",
            id=aj.id,
            transportadora=aj.transportadora,
            lote_id=None,
            lote_nome=aj.lote_nome,
            abertura=aj.data,
            fechamento=None,
            modelo_bling=None,
            sku=None,
            quantidade=None,
            valor_unit=None,
            total=None,
            frete_pct=None,
            saldo=saldo_aj,
            pago=False,
            obs=aj.obs,
        ))
        # Ajustes contam direto no "saldo a pagar" (sem conceito de
        # fechamento — operador já definiu o valor manualmente).
        saldo_a_pagar += saldo_aj

    return ImportFreteList(
        rows=rows,
        transportadoras=sorted(transportadora_set),
        total_a_entregar=total_a_entregar.quantize(Decimal("0.01")),
        saldo_a_pagar=saldo_a_pagar.quantize(Decimal("0.01")),
    )


@router.patch("/lote_item/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def patch_lote_item(
    item_id: UUID,
    body: ImportLoteItemPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "edit"))],
) -> None:
    """Atualiza `pago` (toggle da aba Frete) ou `custo_manual` (input
    do custo BRL na aba Importação quando o lote não tem taxa/frete).
    `custo_manual=None` no body limpa o campo (volta a usar fórmula,
    se aplicável)."""
    row = await session.get(ImportLoteItem, item_id)
    if row is None:
        raise HTTPException(404, detail={"code": "lote_item_not_found"})
    fields = body.model_dump(exclude_unset=True)
    # `pago` é boolean — limpar não faz sentido, manter o skip-None
    # original.
    if "pago" in fields and fields["pago"] is not None:
        row.pago = fields["pago"]
    # `custo_manual` aceita None explícito pra limpar.
    if "custo_manual" in fields:
        row.custo_manual = fields["custo_manual"]
    # `bling_stock_target_sku` aceita None explícito pra limpar (volta
    # a usar o SKU do ImportProduct na hora de mandar pro Bling).
    if "bling_stock_target_sku" in fields:
        v = fields["bling_stock_target_sku"]
        row.bling_stock_target_sku = v.strip() if isinstance(v, str) and v.strip() else None
    await session.commit()

    # M-739 (10/12/2026): trocar o destino não relança nada — o lançamento de antes (para fora do
    # DaVinci) não roda mais e `bling_stock_target_sku` deixou de valer.


# Suffixes de tag usados no SKU (.ci/.pi/.ra/.sa/.sp/.us/.cd). Espelha
# SUFFIX_TAGS em app.services.sku_tags. Usado pra calcular o "prefixo
# base" do SKU (ex.: i203.sa → i203) no endpoint de variantes.
_SKU_SUFFIX_RE = re.compile(r"\.(ci|pi|ra|sa|sp|us|cd)$", re.IGNORECASE)
_SUFIXOS_DE_SEMPRE = ("ci", "pi", "ra", "sa", "sp", "us", "cd")


async def _sufixos_de_tag(session: AsyncSession) -> str:
    """Os fins de código que valem como armazém no destino do lote, prontos para a regex: os de
    sempre mais a lista de Cadastros › Tag de envio (10/12/2026: a lista fixa deixava o .dv e
    qualquer armazém novo fora do "destino")."""
    from app.services.sku_tag_envio import tags_de_envio

    nomes = set(_SUFIXOS_DE_SEMPRE)
    for tag in await tags_de_envio(session):
        if tag.startswith(".") and len(tag) > 1:
            nomes.add(tag[1:])
    return "|".join(re.escape(n) for n in sorted(nomes))


@router.get("/lote_item/{item_id}/sku-variants")
async def list_lote_item_sku_variants(
    item_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "view"))],
) -> dict:
    """Lista os SKUs disponíveis no Bling com o mesmo prefixo base do
    SKU do item (ex.: i203.sa, i203.sp pra um item com SKU i203.sa).
    Usado pelo dropdown 'destino' na aba Importação Celular.

    Base = SKU sem o sufixo de tag (.ci/.pi/.ra/.sa/.sp/.us/.cd).
    Inclui o próprio base sem sufixo se existir como produto ativo.
    Só retorna produtos com `bling_product_id` setado (caso contrário
    o service não conseguiria enviar estoque)."""
    row = (await session.execute(
        select(ImportLoteItem.bling_stock_target_sku, ImportProduct.sku)
        .join(ImportProduct, ImportProduct.id == ImportLoteItem.product_id)
        .where(ImportLoteItem.id == item_id)
    )).one_or_none()
    if row is None:
        raise HTTPException(404, detail={"code": "lote_item_not_found"})
    target_sku, product_sku = row
    sufixos = await _sufixos_de_tag(session)
    base_sku = re.sub(rf"\.({sufixos})$", "", (product_sku or "").strip(), flags=re.IGNORECASE)
    if not base_sku:
        return {"base": "", "current": target_sku or product_sku, "variants": []}

    base_lower = base_sku.lower()
    variant_re = rf"^{re.escape(base_lower)}\.({sufixos})$"
    rows = (await session.execute(
        select(Product.sku, Product.name)
        .where(
            or_(
                func.lower(func.btrim(Product.sku)) == base_lower,
                func.lower(func.btrim(Product.sku)).op("~")(variant_re),
            ),
            Product.bling_product_id.is_not(None),
            or_(Product.situacao == "A", Product.situacao.is_(None)),
        )
    )).all()
    seen: dict[str, str | None] = {}
    for sku, name in rows:
        k = (sku or "").strip()
        if not k:
            continue
        if k.lower() not in seen:
            seen[k.lower()] = name
    variants = [
        {"sku": k, "name": v}
        for k, v in sorted(seen.items(), key=lambda kv: kv[0])
    ]
    return {
        "base": base_sku,
        "current": target_sku or product_sku,
        "variants": variants,
    }


@router.post("/lote_ajuste", response_model=ImportResumoOut, status_code=status.HTTP_201_CREATED)
async def create_lote_ajuste(
    body: ImportFreteAjusteCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "edit"))],
) -> ImportResumoOut:
    """Ajuste manual de frete — cria uma row em ImportResumo com
    transportadora setada. Aparece SÓ na aba Frete (agregação); o
    Resumo filtra `transportadora IS NULL`, então o ajuste não entra
    como lançamento financeiro."""
    row = ImportResumo(
        categoria=body.categoria,
        data=body.abertura,
        saldo=body.saldo,
        obs=body.obs,
        lote_nome=body.lote_nome,
        transportadora=body.transportadora,
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return ImportResumoOut.model_validate(row, from_attributes=True)


# ── M-987 (Prévia 157, Parte A): o Simulador de importação ──────────
# O MESMO para Celular, Eletro e Mala (uma linha só, services/compras_simulador); sem categoria,
# então a cerca dos centros (M-982) não tem o que conferir aqui. O câmbio é o PTAX do dia, que
# nunca se mistura com o de Compras (Taxa do lote, import_cotacao_params).


def _pode_editar_compras(user: User) -> bool:
    """A mesma regra do require_permission("importacao", "edit")."""
    return user.role == UserRole.ADMIN or bool(
        ((user.permissions or {}).get("importacao") or {}).get("edit")
    )


def _simulador_out(row: ComprasSimulador, user: User) -> SimuladorOut:
    out = SimuladorOut.model_validate(row, from_attributes=True)
    out.pode_editar = _pode_editar_compras(user)
    return out


def _recusa_do_simulador(exc: ValueError, code: str = "valor_invalido") -> HTTPException:
    return HTTPException(422, detail={"code": code, "message": str(exc)})


@router.get("/simulador", response_model=SimuladorOut)
async def ler_simulador(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("importacao", "view"))],
) -> SimuladorOut:
    """Os campos do Simulador com o câmbio do dia (busca o PTAX se o guardado não é de hoje, no
    máximo uma tentativa a cada 30 minutos; falhou, fica o último guardado com a data dele)."""
    await compras_simulador.atualizar_cambio(session)
    return _simulador_out(await compras_simulador.ler(session), user)


@router.patch("/simulador", response_model=SimuladorOut)
async def mudar_simulador(
    body: SimuladorPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("importacao", "edit"))],
) -> SimuladorOut:
    """Muda os campos (o câmbio não: é o do dia). Alíquota de 0 a 1, valor 0 ou mais."""
    row = await compras_simulador.ler(session)
    try:
        novos = {
            k: compras_simulador.conferir_valor(k, v)
            for k, v in body.model_dump(exclude_unset=True).items()
            if v is not None
        }
    except compras_simulador.ValorInvalidoError as exc:
        raise _recusa_do_simulador(exc) from exc
    for k, v in novos.items():
        setattr(row, k, v)
    if novos:
        row.atualizado_por = user.id
    await session.commit()
    await session.refresh(row)
    return _simulador_out(row, user)


@router.post("/simulador/calcular", response_model=SimuladorCalculoOut)
async def calcular_simulador(
    body: SimuladorCalcularIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "view"))],
) -> SimuladorCalculoOut:
    """A conta do Simulador (services/simulacao_pdf.calcular) para um valor unitário em US$ e uma
    quantidade; `proprio` = o que o produto mudou só para ele, por cima do Simulador. Como o GET,
    busca o PTAX quando o guardado não é do dia (no máximo a cada 30 minutos)."""
    await compras_simulador.atualizar_cambio(session)
    row = await compras_simulador.ler(session)
    try:
        proprio = compras_simulador.proprio_limpo(body.proprio)
        conta = compras_simulador.calculo(
            row, body.valor_unitario_usd, Decimal(body.quantidade), proprio
        )
    except compras_simulador.SemCambioError as exc:
        raise _recusa_do_simulador(exc, "sem_cambio") from exc
    except compras_simulador.ValorInvalidoError as exc:
        raise _recusa_do_simulador(exc) from exc
    return SimuladorCalculoOut.model_validate(conta)


# ── M-988 (Prévia 157, Parte B): a Cotação em lista ─────────────────
# Igual em Celular, Eletro e Mala (services/cotacao_itens). A cerca dos centros (M-982) confere a
# categoria pelo ?categoria=, pelo corpo do POST e pelo id no endereço (_CATEGORIA_PELO_ID).


@router.get("/cotacao-itens", response_model=list[CotacaoItemOut])
async def listar_cotacao_itens(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "view"))],
    categoria: _CategoriaQ = "mala",
) -> list[CotacaoItemOut]:
    """As linhas da Cotação do departamento, com o nome do fornecedor e quantos arquivos cada
    uma tem (o número da coluna Fotos)."""
    return [
        CotacaoItemOut.model_validate(x) for x in await cotacao_itens.listar(session, categoria)
    ]


@router.post(
    "/cotacao-itens", response_model=CotacaoItemOut, status_code=status.HTTP_201_CREATED
)
async def incluir_cotacao_item(
    body: CotacaoItemCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("importacao", "edit"))],
) -> CotacaoItemOut:
    """Uma linha nova no fim da lista (o produto pode nascer vazio: a pessoa digita na linha)."""
    await cotacao_itens.conferir_fornecedor(session, body.fornecedor_id)
    row = CotacaoItem(
        **body.model_dump(),
        ordem=await cotacao_itens.proxima_ordem(session, body.categoria),
        criado_por=user.id,
    )
    session.add(row)
    await session.commit()
    return CotacaoItemOut.model_validate(await cotacao_itens.uma(session, row.id))


@router.patch("/cotacao-itens/{item_id}", response_model=CotacaoItemOut)
async def mudar_cotacao_item(
    item_id: UUID,
    body: CotacaoItemPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "edit"))],
) -> CotacaoItemOut:
    """Muda um ou mais campos da linha (null limpa; o produto vazio vira ""). O fator só muda no
    Usar fator e o preço base (valor_brl) é o digitado."""
    row = await cotacao_itens.da_lista(session, item_id)
    campos = body.model_dump(exclude_unset=True)
    if "fornecedor_id" in campos:
        await cotacao_itens.conferir_fornecedor(session, campos["fornecedor_id"])
    if "produto" in campos and campos["produto"] is None:
        campos["produto"] = ""
    for k, v in campos.items():
        setattr(row, k, v)
    await session.commit()
    return CotacaoItemOut.model_validate(await cotacao_itens.uma(session, item_id))


@router.delete("/cotacao-itens/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def excluir_cotacao_item(
    item_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("importacao", "delete"))],
) -> None:
    """Sai da lista (nada é apagado de vez; os arquivos no MEGA ficam). A caixinha Excluir, como
    os outros ✕ da Compras (a tela só mostra a lixeira para quem a tem)."""
    row = await cotacao_itens.da_lista(session, item_id)
    cotacao_itens.excluir(row, user)
    await session.commit()


@router.post("/cotacao-itens/{item_id}/usar-fator", response_model=CotacaoUsarFatorOut)
async def usar_fator_da_cotacao(
    item_id: UUID,
    body: CotacaoUsarFatorIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("importacao", "edit"))],
) -> CotacaoUsarFatorOut:
    """Refaz a conta pelo Simulador (POST /simulador/calcular) com o que o produto mudou por cima
    e grava o fator, o simulador_proprio, o MOQ e o Valor USD usados. O preço base não muda.
    M-989: o PDF da simulação sobe para as Fotos da linha; MEGA fora = o fator fica e `pdf.aviso`
    diz que o PDF não subiu."""
    row = await cotacao_itens.da_lista(session, item_id)
    await compras_simulador.atualizar_cambio(session)
    try:
        usado = await cotacao_itens.usar_fator(
            session,
            row,
            quantidade=body.quantidade,
            valor_usd=body.valor_usd,
            proprio=body.proprio,
        )
    except compras_simulador.SemCambioError as exc:
        raise _recusa_do_simulador(exc, "sem_cambio") from exc
    except compras_simulador.ValorInvalidoError as exc:
        raise _recusa_do_simulador(exc) from exc
    await session.commit()  # o fator fica gravado mesmo que o MEGA falhe

    # M-989: o PDF da simulação vai para as Fotos da linha (um PDF a mais a cada simulação).
    dia = compras_simulador.hoje()
    nome = cotacao_fotos.nome_do_pdf(usado.conta["fator"], usado.valor_usd, usado.quantidade, dia)
    pdf = cotacao_fotos.pdf_da_simulacao(
        row,
        fornecedor_nome=await cotacao_itens.nome_do_fornecedor(session, row),
        valores=usado.valores,
        cambio=usado.cambio,
        cambio_do_produto=usado.cambio_do_produto,
        data_cambio=usado.data_cambio,
        valor_usd=usado.valor_usd,
        quantidade=usado.quantidade,
        fator=usado.conta["fator"],
        dia=dia,
    )
    arquivo, aviso = await cotacao_fotos.subir_pdf(session, row, nome, pdf, user)
    await session.commit()
    return CotacaoUsarFatorOut(
        item=CotacaoItemOut.model_validate(await cotacao_itens.uma(session, item_id)),
        calculo=SimuladorCalculoOut.model_validate(usado.conta),
        pdf=CotacaoPdfOut(
            ok=arquivo is not None, nome=arquivo.nome if arquivo else None, aviso=aviso
        ),
    )



# ── M-989 (Prévia 157, Parte C): as Fotos da linha da Cotação, no MEGA ──
# services/cotacao_fotos. A cerca dos centros confere a categoria pelo {item_id} do endereço.


async def _arquivo_da_linha(
    session: AsyncSession, item_id: UUID, arq_id: UUID
) -> tuple[CotacaoItem, CotacaoArquivo]:
    """A linha (na lista) e o arquivo DELA; outro id → 404."""
    row = await cotacao_itens.da_lista(session, item_id)
    arquivo = await session.get(CotacaoArquivo, arq_id)
    if arquivo is None or arquivo.item_id != row.id:
        raise HTTPException(
            404, detail={"code": "arquivo_nao_encontrado", "message": "Arquivo não encontrado."}
        )
    return row, arquivo


async def _arquivos_out(session: AsyncSession, row: CotacaoItem, user: User) -> CotacaoArquivosOut:
    return CotacaoArquivosOut(
        pasta=cotacao_fotos.pasta_do_item(row),
        arquivos=[
            CotacaoArquivoOut.model_validate(a) for a in await cotacao_fotos.listar(session, row)
        ],
        pode_editar=_pode_editar_compras(user),
    )


@router.get("/cotacao-itens/{item_id}/arquivos", response_model=CotacaoArquivosOut)
async def listar_arquivos_da_cotacao(
    item_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("importacao", "view"))],
) -> CotacaoArquivosOut:
    """As fotos e os PDFs da linha (a lista sai do banco: abre sem esperar o MEGA)."""
    row = await cotacao_itens.da_lista(session, item_id)
    return await _arquivos_out(session, row, user)


@router.post("/cotacao-itens/{item_id}/arquivos", response_model=CotacaoArquivosOut)
async def enviar_arquivos_da_cotacao(
    item_id: UUID,
    files: Annotated[list[UploadFile], File(...)],
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("importacao", "edit"))],
) -> CotacaoArquivosOut:
    """Sobe fotos e PDFs para a pasta da linha no MEGA (criada no 1º envio). Sem arquivo → 400
    `no_files`; mais de 60 → 400 `too_many_files`; o que não é imagem nem PDF → 400
    `tipo_nao_aceito` com a lista (o lote inteiro é recusado); linha sem Produto (e sem pasta) →
    422 `sem_produto`; MEGA fora → 502/503 `mega_sidecar` e nada é gravado. Responde a lista nova
    (como o GET)."""
    row = await cotacao_itens.da_lista(session, item_id)
    if not files:
        raise HTTPException(400, detail={"code": "no_files"})
    if len(files) > cotacao_fotos.ARQUIVOS_POR_ENVIO:
        raise HTTPException(400, detail={"code": "too_many_files"})
    recusados = [f.filename or "(sem nome)" for f in files if not cotacao_fotos.aceito(f.filename)]
    if recusados:
        raise HTTPException(400, detail={"code": "tipo_nao_aceito", "arquivos": recusados[:60]})
    envios = [
        cotacao_fotos.Envio(
            nome=f.filename or "arquivo",
            conteudo=f.file,
            content_type=f.content_type or "application/octet-stream",
            tamanho=f.size,
        )
        for f in files
    ]
    try:
        await cotacao_fotos.guardar(session, row, envios, user)
    except cotacao_fotos.SemProdutoError as exc:
        raise HTTPException(422, detail={"code": "sem_produto", "message": str(exc)}) from exc
    except MegaError as exc:
        raise _sidecar_http_error(exc) from exc
    await session.commit()
    return await _arquivos_out(session, row, user)


@router.get("/cotacao-itens/{item_id}/arquivos/{arq_id}")
async def abrir_arquivo_da_cotacao(
    item_id: UUID,
    arq_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "view"))],
    baixar: bool = False,
    miniatura: bool = False,
    grande: bool = False,
) -> Response:
    """Os bytes de um arquivo da linha, com as regras das Fotos do produto
    (routers/pricing_mega.entregar_arquivo): `miniatura` = JPEG de 320 px (a foto e a 1ª página
    do PDF), com `grande` = 1600 px; `baixar` = download; o PDF inteiro sai como download."""
    _row, arquivo = await _arquivo_da_linha(session, item_id, arq_id)
    pasta, nome = arquivo.caminho.rsplit("/", 1)
    if _nome_invalido(nome):
        raise HTTPException(400, detail={"code": "nome_invalido"})
    await session.close()  # o MEGA pode demorar: a conexão do banco volta antes
    return await entregar_arquivo(pasta, nome, baixar=baixar, miniatura=miniatura, grande=grande)


@router.delete("/cotacao-itens/{item_id}/arquivos/{arq_id}", response_model=CotacaoArquivoTiradoOut)
async def tirar_arquivo_da_cotacao(
    item_id: UUID,
    arq_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "edit"))],
) -> CotacaoArquivoTiradoOut:
    """O ✕: tira da lista e manda o arquivo para a LIXEIRA do MEGA (recuperável). Se o MEGA
    falhar, sai da lista do mesmo jeito e a resposta avisa (`mega: false`)."""
    _row, arquivo = await _arquivo_da_linha(session, item_id, arq_id)
    ok, aviso = await cotacao_fotos.tirar(session, arquivo)
    await session.commit()
    return CotacaoArquivoTiradoOut(ok=True, mega=ok, aviso=aviso)

# ── Cotação ────────────────────────────────────────────────────────
# Independente do resto do módulo — não puxa de import_products nem
# tem fórmulas. Tabela produto × fabricante, tudo digitado manualmente.


@router.get("/cotacao", response_model=CotacaoGridOut)
async def get_cotacao_grid(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "view"))],
    categoria: _CategoriaQ = "mala",
) -> CotacaoGridOut:
    fabricantes = (await session.execute(
        select(CotacaoFabricante)
        .where(CotacaoFabricante.categoria == categoria)
        .order_by(CotacaoFabricante.ordem, CotacaoFabricante.created_at)
    )).scalars().all()
    produtos = (await session.execute(
        select(CotacaoProduto)
        .where(CotacaoProduto.categoria == categoria)
        .order_by(CotacaoProduto.ordem, CotacaoProduto.created_at)
    )).scalars().all()
    # Valores são scoped pela categoria via os fabricantes/produtos que
    # referenciam — basta restringir aos fabricantes desta categoria
    # (cada fabricante pertence a uma só categoria).
    fab_ids = [f.id for f in fabricantes]
    valores = (
        (await session.execute(
            select(CotacaoValor).where(CotacaoValor.fabricante_id.in_(fab_ids))
        )).scalars().all()
        if fab_ids else []
    )
    return CotacaoGridOut(
        fabricantes=[CotacaoFabricanteOut.model_validate(f, from_attributes=True) for f in fabricantes],
        produtos=[CotacaoProdutoOut.model_validate(p, from_attributes=True) for p in produtos],
        valores=[CotacaoValorOut.model_validate(v, from_attributes=True) for v in valores],
    )


@router.post(
    "/cotacao/fabricantes",
    response_model=CotacaoFabricanteOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_cotacao_fabricante(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "edit"))],
    categoria: _CategoriaQ = "mala",
) -> CotacaoFabricanteOut:
    """Cria um fabricante vazio. Nome/obs são preenchidos depois via PATCH
    (autosave do frontend). `ordem` recebe MAX+1 (por categoria) para ir
    pro fim da lista."""
    next_ordem = (await session.execute(
        select(func.coalesce(func.max(CotacaoFabricante.ordem), -1) + 1)
        .where(CotacaoFabricante.categoria == categoria)
    )).scalar_one()
    row = CotacaoFabricante(nome="", ordem=int(next_ordem), categoria=categoria)
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return CotacaoFabricanteOut.model_validate(row, from_attributes=True)


@router.patch("/cotacao/fabricantes/{row_id}", response_model=CotacaoFabricanteOut)
async def patch_cotacao_fabricante(
    row_id: UUID,
    body: CotacaoFabricantePatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "edit"))],
) -> CotacaoFabricanteOut:
    row = await session.get(CotacaoFabricante, row_id)
    if row is None:
        raise HTTPException(404, detail={"code": "fabricante_not_found"})
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(row, k, v)
    await session.commit()
    await session.refresh(row)
    return CotacaoFabricanteOut.model_validate(row, from_attributes=True)


@router.delete("/cotacao/fabricantes/{row_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_cotacao_fabricante(
    row_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "delete"))],
) -> None:
    row = await session.get(CotacaoFabricante, row_id)
    if row is None:
        raise HTTPException(404, detail={"code": "fabricante_not_found"})
    # FK ON DELETE CASCADE wipes all valores in this fabricante's column.
    await session.delete(row)
    await session.commit()


@router.post(
    "/cotacao/produtos",
    response_model=CotacaoProdutoOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_cotacao_produto(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "edit"))],
    categoria: _CategoriaQ = "mala",
) -> CotacaoProdutoOut:
    next_ordem = (await session.execute(
        select(func.coalesce(func.max(CotacaoProduto.ordem), -1) + 1)
        .where(CotacaoProduto.categoria == categoria)
    )).scalar_one()
    row = CotacaoProduto(nome="", ordem=int(next_ordem), categoria=categoria)
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return CotacaoProdutoOut.model_validate(row, from_attributes=True)


@router.patch("/cotacao/produtos/{row_id}", response_model=CotacaoProdutoOut)
async def patch_cotacao_produto(
    row_id: UUID,
    body: CotacaoProdutoPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "edit"))],
) -> CotacaoProdutoOut:
    row = await session.get(CotacaoProduto, row_id)
    if row is None:
        raise HTTPException(404, detail={"code": "produto_not_found"})
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(row, k, v)
    await session.commit()
    await session.refresh(row)
    return CotacaoProdutoOut.model_validate(row, from_attributes=True)


@router.delete("/cotacao/produtos/{row_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_cotacao_produto(
    row_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "delete"))],
) -> None:
    row = await session.get(CotacaoProduto, row_id)
    if row is None:
        raise HTTPException(404, detail={"code": "produto_not_found"})
    await session.delete(row)
    await session.commit()


@router.put("/cotacao/valores", response_model=CotacaoValorOut)
async def upsert_cotacao_valor(
    body: CotacaoValorUpsert,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "edit"))],
) -> CotacaoValorOut:
    """Upsert da célula (fabricante × produto). Idempotente — frontend
    chama a cada edição inline. Quando os 3 campos (capacidade,
    valor_real, valor_usd) ficam todos nulos/vazios, a célula é
    deletada para manter a tabela limpa."""
    existing = (await session.execute(
        select(CotacaoValor).where(
            and_(
                CotacaoValor.fabricante_id == body.fabricante_id,
                CotacaoValor.produto_id == body.produto_id,
            )
        )
    )).scalar_one_or_none()

    is_empty = (
        (body.capacidade is None or body.capacidade == "")
        and body.valor_real is None
        and body.valor_usd is None
    )

    if existing is None:
        if is_empty:
            # Nothing to store; return a synthetic empty row so the
            # frontend has a stable response shape.
            return CotacaoValorOut(
                id=UUID(int=0),
                fabricante_id=body.fabricante_id,
                produto_id=body.produto_id,
            )
        row = CotacaoValor(
            fabricante_id=body.fabricante_id,
            produto_id=body.produto_id,
            capacidade=body.capacidade or None,
            valor_real=body.valor_real,
            valor_usd=body.valor_usd,
        )
        session.add(row)
        await session.commit()
        await session.refresh(row)
        return CotacaoValorOut.model_validate(row, from_attributes=True)

    if is_empty:
        await session.delete(existing)
        await session.commit()
        return CotacaoValorOut(
            id=UUID(int=0),
            fabricante_id=body.fabricante_id,
            produto_id=body.produto_id,
        )

    existing.capacidade = body.capacidade or None
    existing.valor_real = body.valor_real
    existing.valor_usd = body.valor_usd
    await session.commit()
    await session.refresh(existing)
    return CotacaoValorOut.model_validate(existing, from_attributes=True)


# ── Kit ────────────────────────────────────────────────────────────
# Aba "Kit": matriz produto × variação. Variations e bases são seeded
# fixos (migration 0099) — operador apenas toggle marks. Fase 1 só UI;
# integração com Bling/Tabela de Preços fica pras fases 2/3.


# Regex pra code de variação celular: `aXXX` ou combinação `aX+aY+...`.
# Ex válidos: a001, a003, a003+a004, a007+a012. Inválidos: 8+18 (mala),
# bp001, vazio.
_CELULAR_CODE_RE = re.compile(r"^a\d+(\+a\d+)*$")


def _validate_kit_variation_code(categoria: str, code: str) -> None:
    """Valida o `code` de uma variation de kit conforme a categoria.

    Mala: requer ao menos 1 tamanho numérico (acessórios opcionais).
      Aceita "8", "8+18", "12+20+24+a075", "12,14,16". Reusa o parser
      que o resto do pipeline já usa (parse_kit_variation).

    Celular: padrão estrito `a\\d+(\\+a\\d+)*`. Operador só usa
      acessórios standalone como variation; tamanhos numéricos não
      fazem sentido (celular não tem variação por tamanho).

    Levanta HTTPException 422 com `code: invalid_variation_code` se
    rejeitar. Mensagem específica por categoria no `message`."""
    code = (code or "").strip()
    if not code:
        raise HTTPException(422, detail={
            "code": "invalid_variation_code", "message": "code is required",
        })
    if categoria == "celular":
        if not _CELULAR_CODE_RE.match(code):
            raise HTTPException(422, detail={
                "code": "invalid_variation_code",
                "message": "celular: use formato 'aXXX' ou 'aXXX+aYYY'",
            })
        return
    # Mala: parse e exige pelo menos 1 tamanho numérico (acessórios soltos
    # podem ser na celular; mala kit precisa do tamanho como âncora).
    sizes, _accessories = parse_kit_variation(code)
    if not sizes:
        raise HTTPException(422, detail={
            "code": "invalid_variation_code",
            "message": "mala: requer pelo menos 1 tamanho numérico (ex: 8, 12+20)",
        })


@router.post(
    "/kit/variations",
    response_model=ImportKitVariationOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_kit_variation(
    body: ImportKitVariationCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "edit"))],
) -> ImportKitVariationOut:
    """Cria uma nova variação de kit. Categoria + code validados aqui;
    `ordem` calculada como MAX(ordem) + 1 dentro da categoria. Conflito
    em (categoria, code) → 409."""
    cat = (body.categoria or "").lower().strip()
    if cat not in ("mala", "celular"):
        raise HTTPException(422, detail={
            "code": "invalid_categoria",
            "message": "categoria deve ser 'mala' ou 'celular' (eletro não tem kit)",
        })
    _validate_kit_variation_code(cat, body.code)
    label = (body.label or "").strip()
    if not label:
        raise HTTPException(422, detail={"code": "label_required"})
    if len(label) > 60:
        raise HTTPException(422, detail={"code": "label_too_long", "max": 60})

    # Conflito por (categoria, code). Celular tem UNIQUE parcial no DB
    # (migration 0117) — IntegrityError viraria 500; antecipamos com
    # SELECT pra ter 409 limpo. Mala tem duplicata legítima histórica
    # (pos 19/20) então NÃO há UNIQUE de DB — só este check evita
    # criar mais duplicatas via UI.
    code = body.code.strip()
    existing = (await session.execute(
        select(ImportKitVariation).where(
            ImportKitVariation.categoria == cat,
            ImportKitVariation.code == code,
        ).limit(1)
    )).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(409, detail={
            "code": "variation_code_exists",
            "message": f"Já existe variação {cat} com esse código",
            "existing_id": str(existing.id),
        })

    # Próxima ordem na categoria. `coalesce` garante MAX+1 mesmo quando
    # a categoria não tem nenhuma variation ainda (start em 1).
    next_ordem = (await session.execute(
        select(func.coalesce(func.max(ImportKitVariation.ordem), 0) + 1)
        .where(ImportKitVariation.categoria == cat)
    )).scalar() or 1

    row = ImportKitVariation(
        categoria=cat, code=code, label=label,
        ordem=int(next_ordem), highlight=False,
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return ImportKitVariationOut.model_validate(row, from_attributes=True)


@router.get("/kit", response_model=ImportKitGridOut)
async def get_kit_grid(
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "view"))],
    categoria: _CategoriaQ = "mala",
) -> ImportKitGridOut:
    # Eletro não tem aba Kit (produtos não viram composto).
    if categoria == "eletro":
        raise HTTPException(404, detail={"code": "kit_not_available_for_categoria"})
    variations = (await session.execute(
        select(ImportKitVariation)
        .where(ImportKitVariation.categoria == categoria)
        .order_by(ImportKitVariation.ordem)
    )).scalars().all()
    # Bases ordenadas alfabeticamente por modelo_bling (case-insensitive).
    # Antes era por `ordem` (1..N do seed) — em celular o seed usou
    # row_number OVER (ORDER BY sku), então os SKUs `dg*` (Fossibot)
    # apareciam antes dos `i*` (Apple), confundindo o operador. Pra mala
    # o modelo já casa razoavelmente com o sku, então alfabético não
    # muda visualmente. Fallback (NULLs no final) via `is_(None)`.
    bases = (await session.execute(
        select(ImportKitBase)
        .where(ImportKitBase.categoria == categoria)
        .order_by(
            ImportKitBase.modelo_bling.is_(None),
            func.lower(ImportKitBase.modelo_bling),
            ImportKitBase.sku_base,
        )
    )).scalars().all()
    marks = (await session.execute(
        select(ImportKitMark).where(ImportKitMark.categoria == categoria)
    )).scalars().all()
    return ImportKitGridOut(
        variations=[ImportKitVariationOut.model_validate(v, from_attributes=True) for v in variations],
        bases=[ImportKitBaseOut.model_validate(b, from_attributes=True) for b in bases],
        marks=[ImportKitMarkOut.model_validate(m, from_attributes=True) for m in marks],
    )


@router.put("/kit/mark", response_model=ImportKitMarkOut | None)
async def toggle_kit_mark(
    body: ImportKitMarkToggle,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "edit"))],
) -> ImportKitMarkOut | None:
    """Toggle idempotente. Quando `marked=True` e a mark não existe,
    cria com `bling_sync_status='pending'` e enfileira job ARQ
    `create_bling_kit_for_mark_job` que cria o composto no Bling.
    Retorna a mark criada (com id real) — frontend usa pra atualizar
    o cache otimista, evitando drift entre placeholder 'pending' e
    o id verdadeiro do DB.

    Quando `marked=False`, deleta a mark local e retorna null. NÃO
    apaga o produto no Bling — operação destrutiva fica pra ser feita
    manualmente. A UI mostra warning antes de desmarcar rows com
    bling_product_id.

    Validações estritas (anti-silent-fallback):
      * base + variation devem existir → 404
      * base.categoria == variation.categoria → 422 (cruzamento entre
        mala/celular é bug do cliente, não recupera silenciosamente)
    """
    # Validações antes de qualquer write. Antes o código fazia
    # `categoria = base.categoria if base else 'mala'` — mascara base_id
    # inválido como mark mala, que depois falhava silenciosamente na FK
    # ou criava lixo. Rejeita explicitamente.
    base = await session.get(ImportKitBase, body.base_id)
    if base is None:
        raise HTTPException(404, detail={"code": "kit_base_not_found"})
    variation = await session.get(ImportKitVariation, body.variation_id)
    if variation is None:
        raise HTTPException(404, detail={"code": "kit_variation_not_found"})
    if (base.categoria or "").lower() != (variation.categoria or "").lower():
        raise HTTPException(422, detail={
            "code": "kit_categoria_mismatch",
            "base_categoria": base.categoria,
            "variation_categoria": variation.categoria,
        })

    existing = (await session.execute(
        select(ImportKitMark).where(
            ImportKitMark.base_id == body.base_id,
            ImportKitMark.variation_id == body.variation_id,
        )
    )).scalar_one_or_none()
    if body.marked and existing is None:
        # Mark herda a categoria da base (== da variation, já validado).
        mark = ImportKitMark(
            base_id=body.base_id,
            variation_id=body.variation_id,
            categoria=base.categoria,
            bling_sync_status="pending",
        )
        session.add(mark)
        await session.commit()
        await session.refresh(mark)
        logger.info(
            "kit_mark_created",
            mark_id=str(mark.id), categoria=mark.categoria,
            base_id=str(mark.base_id), variation_id=str(mark.variation_id),
        )
        # Enfileirar criação do composto no Bling (fire-and-forget).
        try:
            pool = await get_arq_ui_pool()
            await pool.enqueue_job("create_bling_kit_for_mark_job", str(mark.id))
        except Exception as e:  # noqa: BLE001
            # Não derruba a UI se o ARQ estiver indisponível — operador
            # pode usar resync depois.
            logger.warning("kit_enqueue_failed", mark_id=str(mark.id), err=str(e)[:200])
        return ImportKitMarkOut.model_validate(mark, from_attributes=True)
    if not body.marked and existing is not None:
        deleted_id = str(existing.id)
        await session.delete(existing)
        await session.commit()
        logger.info("kit_mark_deleted", mark_id=deleted_id, categoria=base.categoria)
        return None
    # No-op: marked=True e já existe, OU marked=False e nada a deletar.
    # Retorna a row atual (se houver) pro frontend manter consistência.
    if existing is not None:
        return ImportKitMarkOut.model_validate(existing, from_attributes=True)
    return None


@router.post(
    "/kit/mark/{mark_id}/resync",
    response_model=ImportKitMarkOut,
)
async def resync_kit_mark(
    mark_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "edit"))],
) -> ImportKitMarkOut:
    """Re-enfileira o job de criação no Bling pra uma mark — usado
    quando a primeira tentativa falhou (status='error'). Também
    reseta o estado de pricing_sync caso operador queira refazer o
    ciclo todo. Limpa error/attempt fields."""
    mark = (await session.execute(
        select(ImportKitMark).where(ImportKitMark.id == mark_id)
    )).scalar_one_or_none()
    if mark is None:
        raise HTTPException(404, detail={"code": "mark_not_found"})
    if mark.bling_product_id is not None:
        # Bling já criado — nada a fazer aqui. Pra pricing, use o
        # endpoint /resync-pricing.
        return ImportKitMarkOut.model_validate(mark, from_attributes=True)
    mark.bling_sync_status = "pending"
    mark.bling_sync_error = None
    # Reset pricing também — pricing depende do bling, então qualquer
    # estado de pricing anterior fica inconsistente.
    mark.pricing_sync_status = None
    mark.pricing_sync_error = None
    await session.commit()
    await session.refresh(mark)
    try:
        pool = await get_arq_ui_pool()
        await pool.enqueue_job("create_bling_kit_for_mark_job", str(mark.id))
    except Exception as e:  # noqa: BLE001
        logger.warning("kit_resync_enqueue_failed", mark_id=str(mark.id), err=str(e)[:200])
    return ImportKitMarkOut.model_validate(mark, from_attributes=True)


@router.post(
    "/kit/mark/{mark_id}/resync-pricing",
    response_model=ImportKitMarkOut,
)
async def resync_kit_pricing(
    mark_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_permission("importacao", "edit"))],
) -> ImportKitMarkOut:
    """Re-tenta SÓ a parte de pricing_product (assume Bling já em
    'sent'). Útil quando o Bling criou ok mas o pricing falhou e o
    operador quer re-tentar sem refazer o Bling create."""
    # Import inline pra evitar circular (router → services → router).
    from app.services.bling_kit_create import retry_pricing_sync_for_mark

    mark = (await session.execute(
        select(ImportKitMark).where(ImportKitMark.id == mark_id)
    )).scalar_one_or_none()
    if mark is None:
        raise HTTPException(404, detail={"code": "mark_not_found"})
    if mark.bling_product_id is None:
        raise HTTPException(
            409,
            detail={"code": "bling_not_synced_yet"},
        )
    # Reset pra pending e executa inline (sync rápido — só DB local).
    mark.pricing_sync_status = "pending"
    mark.pricing_sync_error = None
    await session.commit()

    result = await retry_pricing_sync_for_mark(mark_id)
    # Re-fetch após o helper commitar.
    refreshed = (await session.execute(
        select(ImportKitMark).where(ImportKitMark.id == mark_id)
    )).scalar_one_or_none()
    if refreshed is None:
        raise HTTPException(404, detail={"code": "mark_not_found"})
    if not result.get("ok"):
        # Caller pode inspecionar mark.pricing_sync_error.
        logger.info(
            "kit_pricing_resync_returned_error",
            mark_id=str(mark_id), error=result.get("error"),
        )
    return ImportKitMarkOut.model_validate(refreshed, from_attributes=True)
