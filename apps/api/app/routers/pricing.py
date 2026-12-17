"""Pricing router (Fase 9a) — accounts/products/overrides CRUD.

Push/Audit endpoints arrive in 9b-9d. This sub-phase ships only
the data plane. (M-20, 23/11/2026: o relatório manual do Telegram,
`POST /push-report`, saiu — o relatório do lote vai ao sino.)
"""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from typing import Annotated
from uuid import UUID, uuid4

import structlog
from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy import and_, case, delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import centros_marcados, require_admin, require_permission, user_scope
from app.deps.erp import require_erp_pedidos
from app.deps.team_scope import (
    TeamScope,
    alinhar_equipes_da_loja,
    escopo_das_equipes,
    nome_da_equipe,
    resolve_team_scope,
)
from app.models import (
    BackgroundJob,
    BackgroundJobStatus,
    BackgroundJobType,
    CellStatus,
    CodigoPlataforma,
    FinanceiroSuprimentos,
    FlexAnuncioEstado,
    Integration,
    IntegrationPlatform,
    NfImpressao,
    PricingAccount,
    PricingOverride,
    PricingPlatform,
    PricingProduct,
    Product,
    ProductLink,
    Segment,
    StoreInfo,
    StoreInfoImpressao,
    User,
    UserRole,
)
from app.schemas.importacao import PreviaExclusaoIn
from app.schemas.pricing import (
    AccountSetDepartmentIn,
    AutoMatchResult,
    CertificacaoDoProdutoOut,
    ComissaoMlIn,
    ComissaoMlOut,
    CompetitorPriceRow,
    CondicaoDoCodigoOut,
    CondicaoVendaDoCodigoOut,
    ContaCatalogoIn,
    ContaCatalogoOut,
    EquipeDaConta,
    ModeloDoCodigoOut,
    PricingAccountCreate,
    PricingAccountOut,
    PricingAccountPatch,
    PricingGridCell,
    PricingGridOut,
    PricingGridProductOut,
    PricingGridSalvado,
    PricingGridSalvadoAnuncio,
    PricingOverrideCellColor,
    PricingOverrideCellStatus,
    PricingOverrideOut,
    PricingOverrideUpsert,
    PricingProductCreate,
    PricingProductImport,
    PricingProductImportResult,
    PricingProductOut,
    PricingProductPatch,
    PricingPushBatchIn,
    PricingPushItemOut,
    PricingPushOut,
    StoreInfoCentroOut,
    StoreInfoCreate,
    StoreInfoOut,
    StoreInfoPatch,
)
from app.schemas.products import JobCreatedOut
from app.security.cipher import decrypt, encrypt
from app.services import (
    acesso_colunas,
    bancos,
    centro_custo_acesso,
    garantia_prazo,
    produto_ean,
    store_info_flex,
)
from app.services import centros_custo as centros_svc
from app.services.certificacao_produto import (
    MODELO_SO_LEITURA,
    Certificacao,
    Ligacoes,
    carregar_certificacoes,
    carregar_ligacoes,
    certificado_efetivo,
    gravar_no_certificado,
    nome_da_certificacao,
    passar_garantia_aos_produtos,
)
from app.services.equipes import conferir_equipes, equipes_do_cadastro
from app.services.excluir_varios import LoteIn, id_uuid, responder_lote
from app.services.mega_fotos import MegaError, sidecar_request
from app.services.mega_midias import RAIZ_POR_DEPARTAMENTO
from app.services.pricing import linhas_do_cadastro_acerto as linhas_acerto
from app.services.pricing import linhas_do_cadastro_leitura as linhas_leitura
from app.services.pricing.anuncios import (
    BLOQUEIO_SO_CATALOGO,
    CANAL_CATALOGO,
    CANAL_KIT,
    LinhasDoDepartamento,
    Resolucao,
    celula_manda_preco,
    info_celula_catalogo,
    info_celula_kit_so_catalogo,
    kit_pula_catalogo,
    pausados_para_estoque,
    resolver_anuncios,
    separar_anuncios_disputados,
)
from app.services.pricing.cadastro_linha import (
    LeitorCadastro,
    carregar_cadastro,
    categoria_da_linha,
)
from app.services.pricing.calc import FONTE_SUCATA, CalcOutcome, calculate
from app.services.pricing.colunas_cadastro import LeitorColunas, carregar_colunas
from app.services.pricing.competitor import search_competitors
from app.services.pricing.condicao_linha import (
    condicao_da_linha,
    cor_da_linha,
    linha_salvado,
    pecas_da_grade,
)
from app.services.pricing.custo_total import (
    CAMPOS_DA_MARGEM_MINIMA,
    EstadoAds,
    custo_total_pela_margem_minima,
    estado_ads,
    estouro,
    nao_piora,
    recalcular,
    soma_do_custo_total,
    valores_finais,
)
from app.services.pricing.linha_sucata import TEXTO_SUCATA, linhas_sucata
from app.services.pricing.posicoes import (
    CAMPOS_MARGEM,
    CAMPOS_MARGEM_FRETE,
    CAMPOS_SLOT,
    MAX_CATEGORIAS_VENDA,
    POSICOES,
)
from app.services.pricing.prioridade_linha import (
    LeitorPrioridade,
    carregar_prioridades,
    prioridade_da_linha,
)
from app.services.pricing.push import (
    bases_com_catalogo_ligado,
    integracoes_com_marca_lida,
    linhas_do_departamento,
    payload_para,
    push_one,
)
from app.services.pricing.sku_match import ml_listing_type_for_account, variants_of
from app.services.produto_condicao import LeitorProduto, carregar_leitor, nomes_das_condicoes
from app.services.produto_prioridade import CODE_PELO_ESTOQUE as PRIORIDADE_PELO_ESTOQUE
from app.services.produto_prioridade import MSG_PELO_ESTOQUE as MSG_PRIORIDADE_PELO_ESTOQUE
from app.services.store_departments import (
    MANUAL_DEPARTMENT_PLATFORMS as _MANUAL_DEPARTMENT_PLATFORMS,
)
from app.services.store_departments import (
    STORE_TO_PRICING_PLATFORM as _STORE_TO_PRICING_PLATFORM,
)
from app.services.store_departments import (
    ler_plataformas_da_vendas as _ler_plataformas_da_vendas,
)
from app.services.store_departments import (
    manual_store_departments as _manual_store_departments,
)
from app.services.store_departments import nome_na_vendas as _nome_na_vendas
from app.services.store_departments import resolve_store_departments
from app.worker_pool import get_arq_pool

logger = structlog.get_logger()
router = APIRouter(prefix="/api/pricing", tags=["pricing"])

# M-529 (06/12/2026): a Validade do certificado não é mais editada pela tela Vendas (a sub-aba
# Produtos saiu); o PATCH da linha recusa `certificado_fim` com esta frase.
VALIDADE_PELA_CERTIFICACOES = "validade_pela_certificacoes"
MSG_VALIDADE_PELA_CERTIFICACOES = (
    "Validade: muda em Compras › Certificações (vale para todos os produtos do certificado)."
)


def _coerce_platform(v: str | None) -> PricingPlatform | None:
    if v is None:
        return None
    try:
        return PricingPlatform(v)
    except ValueError as e:
        raise HTTPException(400, detail={"code": "invalid_platform"}) from e


async def _plataforma_da_conta(
    session: AsyncSession, v: str | None
) -> PricingPlatform | CodigoPlataforma | None:
    """M-768 (12/12/2026): a plataforma da conta da Vendas. As de sempre (PricingPlatform) como
    antes; plataforma incluída no cadastro de Plataforma (M-756) também vale — o enum do banco já a
    recebeu na inclusão (services/plataformas.aceitar_codigo_nos_enums) — e vem como
    CodigoPlataforma. O Site e código fora do cadastro continuam recusados (invalid_platform). O
    cadastro só é lido quando o código não é um dos de sempre."""
    try:
        return _coerce_platform(v)
    except HTTPException:
        if v and v in await _ler_plataformas_da_vendas(session):
            return CodigoPlataforma(v)
        raise


def _coerce_cell_status(v: str | None) -> CellStatus | None:
    if v is None:
        return None
    try:
        return CellStatus(v)
    except ValueError as e:
        raise HTTPException(400, detail={"code": "invalid_cell_status"}) from e


async def _resolve_root_segment_id(
    session: AsyncSession, dept_slug: str | None
) -> UUID | None:
    """Returns the root segment id whose slug matches the given department
    string. Returns None if the slug doesn't resolve to a root segment."""
    if not dept_slug:
        return None
    res = await session.execute(
        select(Segment.id).where(
            and_(Segment.parent_id.is_(None), Segment.slug == dept_slug)
        )
    )
    return res.scalar_one_or_none()


async def _resolve_leaf_segment_id(
    session: AsyncSession,
    dept_slug: str | None,
    product_type: int | None,
) -> UUID | None:
    """Returns the leaf segment id for (root slug, column-index 1..10).

    M-93: até MAX_CATEGORIAS_VENDA posições (antes 1..5; o Produtos 2 troca a
    categoria de venda mandando o `product_type` da opção escolhida)."""
    if not dept_slug or product_type is None:
        return None
    sort_order = max(0, min(MAX_CATEGORIAS_VENDA - 1, int(product_type) - 1))
    root_subq = select(Segment.id).where(
        and_(Segment.parent_id.is_(None), Segment.slug == dept_slug)
    )
    res = await session.execute(
        select(Segment.id).where(
            and_(
                Segment.sort_order == sort_order,
                Segment.parent_id.in_(root_subq),
            )
        )
    )
    return res.scalar_one_or_none()


async def _segment_index(
    session: AsyncSession,
) -> tuple[dict[UUID, str], dict[UUID, tuple[str, int]], dict[str, UUID]]:
    """Returns three indexes used to compose pricing schema outputs and
    translate department-slug filter queries:

      * `roots_by_id`     {segment_id: root_slug}      — for accounts
      * `leaves_by_id`    {segment_id: (root_slug, product_type 1..10)} — products
      * `root_id_by_slug` {slug: root_segment_id}      — for filter queries
    """
    rows = (await session.execute(select(Segment))).scalars().all()
    by_id = {s.id: s for s in rows}
    roots_by_id: dict[UUID, str] = {}
    leaves_by_id: dict[UUID, tuple[str, int]] = {}
    root_id_by_slug: dict[str, UUID] = {}
    for s in rows:
        if s.parent_id is None:
            roots_by_id[s.id] = s.slug
            root_id_by_slug[s.slug] = s.id
    for s in rows:
        if s.parent_id is not None:
            parent = by_id.get(s.parent_id)
            if parent and parent.parent_id is None:
                leaves_by_id[s.id] = (parent.slug, int(s.sort_order) + 1)
    return roots_by_id, leaves_by_id, root_id_by_slug


def _folhas_da_cerca(
    leaves_by_id: dict[UUID, tuple[str, int]], cerca: centro_custo_acesso.CercaCentros
) -> list[UUID]:
    """M-982: as folhas (tipos) das raízes dos centros de custo da pessoa: o filtro das linhas da
    Vendas sem `?department=` (linha sem segmento ou de outra raiz fica de fora)."""
    return [lid for lid, (rs, _pt) in leaves_by_id.items() if cerca.permite_departamento(rs)]


async def _exigir_folha_da_cerca(session: AsyncSession, user: User, segment_id: UUID) -> None:
    """M-982 (revisão, 16/12/2026): a linha que nasce, é importada ou muda de categoria só vai
    para uma categoria de venda das raízes dos centros de custo da pessoa; fora, 403
    centro_nao_permitido (a mesma régua do /grid). Sem cerca (administrador, NULL): nada muda."""
    cerca = await centro_custo_acesso.da_pessoa(session, user)
    if cerca is None:
        return
    _, leaves_by_id, _ = await _segment_index(session)
    if segment_id not in _folhas_da_cerca(leaves_by_id, cerca):
        raise centro_custo_acesso.recusa()


async def _linha_fora_da_cerca(session: AsyncSession, user: User, product_id: UUID) -> bool:
    """M-982 (revisão): a linha `product_id` não existe para esta pessoa (é de outro centro de
    custo, pela cerca do `user_scope`). As células (PricingOverride) não têm cerca própria: a
    gravação numa célula que já existe confere a linha por aqui. Sem centros marcados: nunca
    (nenhuma consulta a mais)."""
    if not centros_marcados(user):
        return False
    achou = (
        await session.execute(
            select(PricingProduct.id).where(
                PricingProduct.id == product_id, user_scope(PricingProduct, user)
            )
        )
    ).scalar_one_or_none()
    return achou is None


async def _default_slot_segments(
    session: AsyncSession, root_id: UUID
) -> list[UUID | None]:
    """Filhos ordenados (sort_order) do segmento-raiz da aba — mapeamento
    default coluna N ↔ N-ésimo filho. A view de margens
    (vw_conciliacao_margens_marketplace) SÓ casa o frete projetado quando
    slot{N}_segment_id está preenchido; conta salva sem vínculo = coluna
    "Projetado" vazia na página Margem (caso 293416/293418/293422 — 97
    contas backfilled em 2026-08-31). Preencher o default no create garante
    que conta nova nunca nasce sem vínculo; o popover da UI continua
    permitindo remapear depois. M-93: até MAX_CATEGORIAS_VENDA vínculos."""
    res = await session.execute(
        select(Segment.id)
        .where(Segment.parent_id == root_id)
        .order_by(Segment.sort_order)
        .limit(MAX_CATEGORIAS_VENDA)
    )
    kids = list(res.scalars().all())
    return [kids[i] if i < len(kids) else None for i in range(MAX_CATEGORIAS_VENDA)]


async def _segment_names_by_id(session: AsyncSession) -> dict[UUID, str]:
    """All segment ids → name, used to resolve slot{N}_segment_id labels for
    PricingAccountOut. Cached per-request by the caller (we expect this to
    be called once per request alongside `_segment_index`)."""
    rows = (await session.execute(select(Segment.id, Segment.name))).all()
    return {sid: name for sid, name in rows}


# O que a coluna de catálogo ("filha") herda da conta base na hora do cálculo
# e mostra no cabeçalho: os números da conta e as anotações de texto. As
# margens saem com as da base também (a tela não quebra); as próprias da filha
# vão à parte em `margens_catalogo`. M-93: margem/frete das 10 posições.
_CAMPOS_HERDADOS_DA_BASE = (
    "kit_number",
    "commission",
    *CAMPOS_MARGEM_FRETE,
    "discount", "affiliate", "ads", "coupon", "offer",
    "desconto_ate", "cupom_ate", "afiliado_pct", "oferta_limite_pct",
    "desconto_pct", "custo_total_pct",
    # M-85: a Margem mínima também é a da base (o Custo total calculado dela, M-86, idem).
    "margem_minima_pct",
    "observation", "observation2", "observation3",
    # M-586: a caixinha Salvado da coluna de catálogo é a da base (como a integração).
    "exige_anuncio_salvado",
)

# O que a filha copia da base na criação e acompanha quando a base muda.
_CAMPOS_ESPELHADOS_NA_FILHA = (
    "user_id",
    "name",
    "platform",
    "listing_type",
    "segment_id",
    *CAMPOS_SLOT,
    "sort_order",
    "kit_number",
)

# Margem própria do catálogo (07/10/2026): o único número que a filha guarda.
# Por tipo; NULL = usa a margem da conta base. M-93: as 10 posições.
_MARGENS_PROPRIAS = CAMPOS_MARGEM

# M-10 (18/11/2026): kit, comissão, margens e fretes da conta são só do
# administrador. Para os demais, o /accounts, o /grid e as respostas de uma
# conta saem com esses campos vazios (null) — inclusive os que a coluna de
# catálogo herda da base e as margens próprias dela —, e o POST/PATCH recusa
# mudá-los. O preço da grade continua calculado aqui com os números de verdade.
# M-85 (26/11/2026): a Margem mínima também (só o ADM vê e grava).
_CAMPOS_OCULTOS_DE_QUEM_NAO_E_ADMIN = (
    "kit_number",
    "commission",
    # M-93: as 10 posições (as novas também só do administrador).
    *CAMPOS_MARGEM_FRETE,
    "margem_minima_pct",
)
# O que só o administrador GRAVA: os de cima e o Custo total (M-56, 25/11/2026),
# que os outros perfis VEEM (fica fora da lista de ocultos).
_CAMPOS_SO_ADMIN = (*_CAMPOS_OCULTOS_DE_QUEM_NAO_E_ADMIN, "custo_total_pct")

# M-53 (25/11/2026): a conta ML de kit nasce com as duas linhas, Clássico e
# Premium, ligadas pelo mesmo `par_id`. Comissão inicial = a usual da
# categoria raiz (fração, como `commission`); o ADM troca depois pela janela
# da comissão (PUT /accounts/{id}/comissao-ml).
TIPO_ML_CLASSICO = "ml classico"
TIPO_ML_PREMIUM = "ml premium"
_COMISSAO_ML_PADRAO: dict[str, tuple[Decimal, Decimal]] = {
    "celular": (Decimal("0.11"), Decimal("0.16")),
    "eletro": (Decimal("0.11"), Decimal("0.16")),
    "mala": (Decimal("0.14"), Decimal("0.19")),
}
_COMISSAO_ML_OUTRA_RAIZ = (Decimal("0.11"), Decimal("0.16"))

# M-53: o que gravar numa linha do par grava também na irmã. Fora daqui:
# `commission` (cada tipo tem a sua, pela janela), `sort_order`, `listing_type`
# (fixo no par) e os campos antigos escondidos (senha, e-mail, endereços,
# discount/affiliate/ads/coupon/offer, observation2/3), que não se mexem.
_CAMPOS_DO_PAR = (
    "name",
    "segment_id",
    "kit_number",
    # M-93: as 10 posições.
    *CAMPOS_MARGEM_FRETE,
    "observation",
    "store_info_id",
    "integration_id",
    "afiliado_pct",
    "desconto_pct",
    "custo_total_pct",
    # M-85: um valor por conta (o Custo total calculado dela, M-86, é o mesmo
    # nas duas: a margem é a mesma e a comissão usada é a maior das duas).
    "margem_minima_pct",
    "desconto_ate",
    "cupom_ate",
    "oferta_limite_pct",
    # M-586: a caixinha Salvado vale para a conta (Clássico e Premium juntos).
    "exige_anuncio_salvado",
    *CAMPOS_SLOT,
)


def _e_admin(user: User) -> bool:
    return user.role == UserRole.ADMIN


def _recusar_campos_so_admin(user: User, body: PricingAccountCreate | PricingAccountPatch) -> None:
    """Quem não é ADM não muda kit, comissão, margens nem fretes (M-10): o
    pedido que traz algum deles é recusado inteiro e nada muda. Pedido sem
    eles (outro campo) não toca nesses valores."""
    if _e_admin(user):
        return
    campos = sorted(body.model_fields_set & set(_CAMPOS_SO_ADMIN))
    if campos:
        raise HTTPException(
            403,
            detail={
                "code": "campos_so_admin",
                "message": (
                    "Kit, comissão, margens, fretes, custo total e margem mínima só o "
                    "administrador altera"
                ),
                "campos": campos,
            },
        )


def _rotulo_equipe(sales_team: int) -> str:
    """O Nome do cadastro (M-917; hoje "Equipe 1/2/3"); código fora dele sai "Equipe N"."""
    return nome_da_equipe(sales_team)


def _account_out(
    row: PricingAccount,
    roots_by_id: dict[UUID, str],
    names_by_id: dict[UUID, str] | None = None,
    *,
    base: PricingAccount | None = None,
    conta_catalogo_id: UUID | None = None,
    equipes: list[int] | None = None,
    admin: bool,
) -> PricingAccountOut:
    """`base`: a conta de kit de uma coluna de catálogo — a filha sai com os
    números e anotações dela, e as margens próprias em `margens_catalogo`.
    `conta_catalogo_id`: a filha de uma conta de kit (catálogo ligado).
    `equipes`: os números das equipes que veem a conta (`_equipes_das_contas`).
    `admin`: False = sai sem kit, comissão, margens e fretes (M-10)."""
    out = PricingAccountOut.model_validate(row)
    out.equipes = [EquipeDaConta(numero=n, nome=_rotulo_equipe(n)) for n in equipes or ()]
    out.has_password = bool(row.password_enc)
    out.department = roots_by_id.get(row.segment_id)
    if names_by_id is not None:
        for n in POSICOES:
            sid = getattr(row, f"slot{n}_segment_id", None)
            if sid is not None:
                setattr(out, f"slot{n}_segment_name", names_by_id.get(sid))
    if row.canal == CANAL_CATALOGO:
        out.margens_catalogo = {
            campo.removeprefix("margin"): getattr(row, campo) for campo in _MARGENS_PROPRIAS
        }
    if row.canal == CANAL_CATALOGO and base is not None:
        for campo in _CAMPOS_HERDADOS_DA_BASE:
            setattr(out, campo, getattr(base, campo))
    if row.canal != CANAL_CATALOGO:
        out.conta_catalogo_id = conta_catalogo_id
    if not admin:
        for campo in _CAMPOS_OCULTOS_DE_QUEM_NAO_E_ADMIN:
            setattr(out, campo, None)
        out.margens_catalogo = None
    return out


def _so_filhas_com_base(rows):
    """Coluna de catálogo só aparece junto da conta base: se a base ficou de
    fora (arquivada, outra equipe, outro filtro), a filha sai também."""
    bases = {r.id for r in rows if r.canal != CANAL_CATALOGO}
    return [r for r in rows if r.canal != CANAL_CATALOGO or r.conta_base_id in bases]


async def _equipes_das_contas(session: AsyncSession, rows) -> dict[UUID, list[int]]:
    """Conta → números das equipes de vendas que a veem (coluna "Equipe" da
    aba Contas, 03/11/2026). A régua é a da cerca (`_team_scope_accounts` com
    o escopo de `escopo_das_equipes`): a conta é da equipe cuja loja ela
    aponta (`store_info_id`) ou cuja integração ela usa. Assim a coluna nunca
    diz uma equipe e a cerca mostra a conta para outra. A coluna de catálogo
    não tem loja: sai com as equipes da base. Lista vazia = sem equipe."""
    por_id = {r.id: r for r in rows}
    loja_de: dict[UUID, PricingAccount] = {}
    for r in rows:
        if r.canal != CANAL_CATALOGO:
            loja_de[r.id] = r
            continue
        if r.conta_base_id is None:
            continue
        base = por_id.get(r.conta_base_id) or await session.get(
            PricingAccount, r.conta_base_id
        )
        if base is not None:
            loja_de[r.id] = base
    if not loja_de:
        return {}
    await equipes_do_cadastro(session)  # M-917: os nomes e os números de agora
    numeros = (
        await session.execute(
            select(StoreInfo.sales_team)
            .where(StoreInfo.sales_team.is_not(None))
            .distinct()
            .order_by(StoreInfo.sales_team)
        )
    ).scalars().all()
    equipes: dict[UUID, list[int]] = {}
    for numero in numeros:
        escopo = await escopo_das_equipes(session, {numero})
        for conta_id, conta in loja_de.items():
            if (
                conta.store_info_id in escopo.store_info_ids
                or conta.integration_id in escopo.integration_ids
            ):
                equipes.setdefault(conta_id, []).append(numero)
    return equipes


def _accounts_out(
    rows,
    roots_by_id: dict[UUID, str],
    names_by_id: dict[UUID, str] | None = None,
    equipes_por_conta: dict[UUID, list[int]] | None = None,
    *,
    admin: bool,
) -> list[PricingAccountOut]:
    por_id = {r.id: r for r in rows}
    filha_de = {r.conta_base_id: r.id for r in rows if r.canal == CANAL_CATALOGO}
    equipes_por_conta = equipes_por_conta or {}
    return [
        _account_out(
            r,
            roots_by_id,
            names_by_id,
            base=por_id.get(r.conta_base_id) if r.canal == CANAL_CATALOGO else None,
            conta_catalogo_id=filha_de.get(r.id),
            equipes=equipes_por_conta.get(r.id),
            admin=admin,
        )
        for r in rows
    ]


async def _filha_de(session: AsyncSession, base_id: UUID) -> PricingAccount | None:
    return (
        await session.execute(
            select(PricingAccount).where(
                PricingAccount.conta_base_id == base_id,
                PricingAccount.canal == CANAL_CATALOGO,
            )
        )
    ).scalar_one_or_none()


async def _uma_conta_out(
    session: AsyncSession,
    row: PricingAccount,
    roots_by_id: dict[UUID, str],
    names_by_id: dict[UUID, str] | None = None,
    *,
    admin: bool,
) -> PricingAccountOut:
    """Saída de UMA conta (create/patch/department), com a base (se for
    filha) ou a filha (se for de kit) já resolvida."""
    equipes = (await _equipes_das_contas(session, [row])).get(row.id)
    if row.canal == CANAL_CATALOGO:
        base = await session.get(PricingAccount, row.conta_base_id)
        return _account_out(
            row, roots_by_id, names_by_id, base=base, equipes=equipes, admin=admin
        )
    filha = await _filha_de(session, row.id)
    return _account_out(
        row,
        roots_by_id,
        names_by_id,
        conta_catalogo_id=filha.id if filha else None,
        equipes=equipes,
        admin=admin,
    )


async def _sincronizar_filha(session: AsyncSession, base: PricingAccount) -> None:
    """A conta base mudou (nome, tipo, aba, slots, ordem…): a coluna de
    catálogo acompanha. Base que deixou de ser do ML perde o catálogo. As
    margens próprias da filha não estão na lista: nunca são sobrescritas."""
    filha = await _filha_de(session, base.id)
    if filha is None:
        return
    if base.platform != PricingPlatform.ML:
        await session.delete(filha)
        return
    for campo in _CAMPOS_ESPELHADOS_NA_FILHA:
        setattr(filha, campo, getattr(base, campo))


def _recusar_edicao_da_filha(row: PricingAccount) -> None:
    if row.canal == CANAL_CATALOGO:
        raise HTTPException(
            409,
            detail={
                "code": "conta_catalogo_herda_da_base",
                "message": (
                    "A coluna de catálogo usa os números da conta de kit (só a margem "
                    "dos tipos é dela): edite a conta base"
                ),
            },
        )


async def _irma_de(session: AsyncSession, row: PricingAccount) -> PricingAccount | None:
    """A outra linha do par (M-53): o Premium do Clássico e vice-versa. None =
    linha sem par, ou a irmã não existe mais."""
    if row.par_id is None:
        return None
    return (
        (
            await session.execute(
                select(PricingAccount)
                .where(PricingAccount.par_id == row.par_id, PricingAccount.id != row.id)
                .order_by(PricingAccount.listing_type)
            )
        )
        .scalars()
        .first()
    )


async def _comissoes_ml_padrao(session: AsyncSession, segment_id: UUID) -> tuple[Decimal, Decimal]:
    """(Clássico, Premium) da conta ML nova, pela categoria raiz (M-53)."""
    raiz = await session.get(Segment, segment_id)
    return _COMISSAO_ML_PADRAO.get(raiz.slug if raiz else "", _COMISSAO_ML_OUTRA_RAIZ)


def _novo_par_ml(
    dados: dict, comissoes: tuple[Decimal, Decimal]
) -> tuple[PricingAccount, PricingAccount]:
    """As duas linhas de uma conta ML de kit nova (M-53), com o mesmo par_id:
    tudo igual, menos o tipo e a comissão."""
    dados = {k: v for k, v in dados.items() if k not in ("listing_type", "commission", "par_id")}
    par_id = uuid4()
    classico = PricingAccount(
        **dados, listing_type=TIPO_ML_CLASSICO, commission=comissoes[0], par_id=par_id
    )
    premium = PricingAccount(
        **dados, listing_type=TIPO_ML_PREMIUM, commission=comissoes[1], par_id=par_id
    )
    return classico, premium


def _recusar_troca_de_tipo_no_par(row: PricingAccount, data: dict) -> None:
    """Linha do par (M-53) não troca de tipo nem sai do ML: o par é sempre um
    Clássico e um Premium do Mercado Livre."""
    if row.par_id is None:
        return
    muda_tipo = "listing_type" in data and data["listing_type"] != row.listing_type
    muda_plataforma = data.get("platform") is not None and data["platform"] != row.platform
    if muda_tipo or muda_plataforma:
        raise HTTPException(
            400,
            detail={
                "code": "tipo_fixo",
                "message": (
                    "Conta do Mercado Livre com Clássico e Premium juntos: o tipo e a "
                    "plataforma de cada linha não mudam"
                ),
            },
        )


def _recusar_ml_sem_tipo(row: PricingAccount, data: dict) -> None:
    """Linha ML de kit não fica sem tipo pelo PATCH (revisão da M-53).

    A conta do Mercado Livre nasce pelo "+ Incluir" (antes "+ Adicionar Conta"), já com o Clássico
    e o Premium (`_novo_par_ml`). O PATCH não vira outra plataforma em ML (a
    linha ficaria sozinha e, em geral, sem tipo) nem apaga o tipo de uma ML sem
    par (ex.: a nexus, só Premium). Editar os outros campos dessas contas
    continua valendo; o par já é barrado antes (`_recusar_troca_de_tipo_no_par`)."""
    plataforma = data.get("platform") or row.platform
    if row.canal != CANAL_KIT or plataforma != PricingPlatform.ML:
        return
    vira_ml = row.platform != PricingPlatform.ML
    apaga_tipo = (
        "listing_type" in data
        and data["listing_type"] != row.listing_type
        and ml_listing_type_for_account(data["listing_type"]) is None
    )
    if vira_ml or apaga_tipo:
        raise HTTPException(
            400,
            detail={
                "code": "tipo_obrigatorio",
                "message": (
                    "Conta do Mercado Livre se cria pelo + Incluir "
                    "(nasce com Clássico e Premium)."
                ),
            },
        )


async def _gravar_na_conta(session: AsyncSession, conta: PricingAccount, dados: dict) -> None:
    """Grava os campos numa linha de kit e acompanha a coluna de catálogo.

    Conta que muda de aba sem slots explícitos re-deriva os slots default da
    aba nova: slots da aba velha nunca casam com os leaves da nova na view de
    margens e o frete projetado sumiria (ver _default_slot_segments)."""
    dados = dict(dados)
    if (
        dados.get("segment_id") is not None
        and dados["segment_id"] != conta.segment_id
        and not any(dados.get(campo) for campo in CAMPOS_SLOT)
    ):
        slots = await _default_slot_segments(session, dados["segment_id"])
        for campo, sid in zip(CAMPOS_SLOT, slots, strict=True):
            dados[campo] = sid
    for k, v in dados.items():
        setattr(conta, k, v)
    await _sincronizar_filha(session, conta)


def _erro_custo_total(mensagem: str) -> HTTPException:
    return HTTPException(422, detail={"code": "custo_total_estourado", "mensagem": mensagem})


def _recusar_custo_total_estourado(
    conta: PricingAccount,
    ads: EstadoAds,
    novos: dict | None = None,
    ads_gravado: EstadoAds | None = None,
) -> None:
    """M-56: 422 `custo_total_estourado` se Desconto + o maior entre Afiliado e
    Ads da conta (M-94: a venda vem por um ou pelo outro) passa do Custo total,
    com os valores que FICARIAM gravados (`novos` vence
    o da conta; `ads` já é o estado novo do Ads). Nada foi gravado ainda.

    Revisão da M-86: a conta pode já estar acima do teto (o Custo total
    calculado pela Margem mínima, uma marg ou a comissão ficou abaixo da soma
    gravada). Aí a gravação que não aumenta a soma nem baixa o Custo total é
    aceita, mesmo que a soma ainda não caiba (`nao_piora`): a tela grava um
    campo por vez e precisa dar para baixar Afiliado, Desconto ou Ads até
    caber. `ads_gravado` = o Ads como está no banco (sem ele, o PATCH da conta,
    que não mexe no Ads: o mesmo `ads`); a conta ainda tem os valores gravados."""
    novos = novos or {}

    def valor(campo: str):
        return novos[campo] if campo in novos else getattr(conta, campo)

    mensagem = estouro(
        valor("afiliado_pct"), valor("desconto_pct"), ads.maximo(), valor("custo_total_pct")
    )
    if not mensagem:
        return
    antes = ads_gravado if ads_gravado is not None else ads
    soma_gravada = soma_do_custo_total(conta.afiliado_pct, conta.desconto_pct, antes.maximo())
    soma_nova = soma_do_custo_total(valor("afiliado_pct"), valor("desconto_pct"), ads.maximo())
    if nao_piora(soma_gravada, conta.custo_total_pct, soma_nova, valor("custo_total_pct")):
        logger.info(
            "pricing.custo_total_acima_sem_piorar",
            account_id=str(conta.id),
            soma_gravada=str(soma_gravada),
            soma_nova=str(soma_nova),
            custo_total_pct=str(valor("custo_total_pct")),
        )
        return
    logger.info("pricing.custo_total_estourado", account_id=str(conta.id), mensagem=mensagem)
    raise _erro_custo_total(mensagem)


# O que entra na soma do Custo total (M-56) na própria conta.
_CAMPOS_DO_CUSTO_TOTAL = frozenset({"afiliado_pct", "desconto_pct", "custo_total_pct"})


def _recusar_custo_total_digitado(conta: PricingAccount | None, data: dict) -> None:
    """M-86: com a Margem mínima preenchida (a que FICARIA gravada), o Custo
    total é calculado pelo servidor e não se digita: 409 `custo_total_calculado`
    e nada é gravado. Apagar a Margem mínima no mesmo pedido libera."""
    if "custo_total_pct" not in data:
        return
    if "margem_minima_pct" in data:
        margem = data["margem_minima_pct"]
    else:
        margem = conta.margem_minima_pct if conta is not None else None
    if margem is not None:
        raise HTTPException(
            409,
            detail={
                "code": "custo_total_calculado",
                "message": (
                    "O Custo total desta conta é calculado pela Margem mínima: apague a "
                    "Margem mínima para digitar"
                ),
            },
        )


async def _custo_total_da_margem_minima(
    session: AsyncSession,
    row: PricingAccount,
    data: dict,
    irma: PricingAccount | None,
    dados_irma: dict,
) -> None:
    """M-86: o PATCH mexe na Margem mínima, numa margem, na comissão ou no
    centro de custo de uma conta com a Margem mínima (que FICARIA gravada)
    preenchida: o Custo total recalculado entra no que vai ser gravado, na
    linha e, no par do ML, na irmã (o mesmo valor: a menor margem e a maior
    comissão das duas). Margem mínima vazia: nada muda aqui."""
    final = valores_finais(row, data)
    if final.margem_minima_pct is None:
        return
    linhas = [final] if irma is None else [final, valores_finais(irma, dados_irma)]
    valor = await custo_total_pela_margem_minima(session, linhas)
    data["custo_total_pct"] = valor
    if irma is not None:
        dados_irma["custo_total_pct"] = valor
    logger.info(
        "pricing.custo_total_calculado",
        account_id=str(row.id),
        par_id=str(row.par_id) if row.par_id else None,
        margem_minima_pct=str(final.margem_minima_pct),
        custo_total_pct=str(valor) if valor is not None else None,
    )


async def _ligar_ou_desligar_catalogo(
    session: AsyncSession, user: User, base: PricingAccount, ativo: bool
) -> PricingAccount | None:
    """Cria ou apaga a coluna de catálogo de UMA conta ML de kit (sem commit).
    Devolve a filha que fica (None = desligado)."""
    filha = await _filha_de(session, base.id)
    if ativo and filha is None:
        if ml_listing_type_for_account(base.listing_type) is None:
            raise HTTPException(
                409,
                detail={
                    "code": "tipo_obrigatorio",
                    "message": (
                        "Preencha o tipo (clássico/premium) desta conta antes de ativar o catálogo"
                    ),
                },
            )
        filha = PricingAccount(
            canal=CANAL_CATALOGO,
            conta_base_id=base.id,
            integration_id=None,
            **{campo: getattr(base, campo) for campo in _CAMPOS_ESPELHADOS_NA_FILHA},
        )
        session.add(filha)
        await session.flush()
        logger.info("pricing.catalogo_ligado", conta_base_id=str(base.id), user_id=str(user.id))
    elif not ativo and filha is not None:
        await session.delete(filha)
        await session.flush()
        filha = None
        logger.info("pricing.catalogo_desligado", conta_base_id=str(base.id), user_id=str(user.id))
    return filha


async def _patch_margens_da_filha(
    session: AsyncSession,
    user: User,
    filha: PricingAccount,
    body: PricingAccountPatch,
) -> PricingAccountOut:
    """Margem própria do catálogo (07/10/2026): na coluna de catálogo só as
    margens dos tipos (margin1..10, M-93) se editam; null volta a usar a da conta
    de kit. Qualquer outro campo → 409, como antes. Cerca de equipe: a da
    conta base (a filha não tem loja nem integração), igual ao ligar/desligar."""
    campos = body.model_fields_set
    if not campos <= set(_MARGENS_PROPRIAS):
        _recusar_edicao_da_filha(filha)
    stmt = select(PricingAccount).where(PricingAccount.id == filha.conta_base_id)
    stmt = _team_scope_accounts(stmt, await _escopo_precos(session, user))
    base = (await session.execute(stmt)).scalar_one_or_none()
    if base is None:
        raise HTTPException(404, detail={"code": "account_not_found"})
    # M-54: a margem do catálogo vale para a CONTA — base do par grava a mesma
    # margem na coluna de catálogo da irmã.
    filhas = [filha]
    irma = await _irma_de(session, base)
    if irma is not None:
        filha_irma = await _filha_de(session, irma.id)
        if filha_irma is None:
            raise HTTPException(
                409,
                detail={
                    "code": "catalogo_desencontrado",
                    "message": (
                        "O catálogo está ligado só num dos tipos (Clássico/Premium) desta "
                        "conta: desligue e ligue de novo"
                    ),
                },
            )
        filhas.append(filha_irma)
    for linha in filhas:
        for campo in campos:
            setattr(linha, campo, getattr(body, campo))
    await session.commit()
    await session.refresh(filha)
    for linha in filhas:
        logger.info(
            "pricing.catalogo_margem",
            conta_catalogo_id=str(linha.id),
            campos=sorted(campos),
            user_id=str(user.id),
        )
    roots_by_id, _, _ = await _segment_index(session)
    names_by_id = await _segment_names_by_id(session)
    equipes = (await _equipes_das_contas(session, [filha, base])).get(filha.id)
    return _account_out(
        filha, roots_by_id, names_by_id, base=base, equipes=equipes, admin=_e_admin(user)
    )


def _product_out(
    row: PricingProduct,
    leaves_by_id: dict[UUID, tuple[str, int]],
    ligacoes: Ligacoes | None = None,
    prioridades: LeitorPrioridade | None = None,
) -> PricingProductOut:
    out = PricingProductOut.model_validate(row)
    pair = leaves_by_id.get(row.segment_id)
    if pair:
        out.department, out.product_type = pair
    # M-296 (02/12/2026): a coluna Prioridade (só leitura) = a prioridade do produto no Estoque
    # para os números da linha, lida UMA vez por resposta (`carregar_prioridades`). A grade não
    # passa o leitor e fica sem (None).
    if prioridades is not None:
        out.prioridade_produto = prioridade_da_linha(prioridades, row.sku)
    # Aba Produtos (05/11/2026): Modelo / Nº do certificado / Validade vêm da
    # Certificações. Desde a M-69 (26/11/2026): pela coluna SKU da
    # Certificações; com dois ou mais certificados para os códigos da linha
    # (conflito, a tela avisa) ou nenhum, o gravado na linha. A grade não
    # passa as ligações e fica sem.
    if ligacoes is not None:
        cert, conflito = certificado_efetivo(row.certificacao_id, row.sku, ligacoes)
        if cert is not None:
            out.certificacao = _certificacao_out(cert)
        out.certificacao_conflito = [nome_da_certificacao(c) for c in conflito]
    return out


def _certificacao_out(cert: Certificacao) -> CertificacaoDoProdutoOut:
    return CertificacaoDoProdutoOut(
        id=cert.id, produto=cert.produto, modelo=cert.modelo,
        certificado=cert.certificado, numero=cert.numero, fim=cert.fim,
        garantia_meses=cert.garantia_meses,
    )


# =============================================================================
# Accounts
# =============================================================================

def _exclude_archived_accounts(stmt):
    """Tira da Tabela de Preço as contas cuja loja (store_info) OU integração
    vinculada está arquivada. FK-based: linhas legadas sem FK permanecem
    visíveis (o `or_ is_(None)` evita a armadilha `NULL NOT IN (...)` = NULL =
    exclui). Usado no `/accounts` E no `/grid` — os dois têm que esconder as
    mesmas contas, senão a arquivada some da lista mas continua como coluna no
    grid de preços."""
    archived_stores = select(StoreInfo.id).where(StoreInfo.archived_at.is_not(None))
    archived_integs = select(Integration.id).where(Integration.archived_at.is_not(None))
    return stmt.where(
        or_(
            PricingAccount.store_info_id.is_(None),
            PricingAccount.store_info_id.not_in(archived_stores),
        ),
        or_(
            PricingAccount.integration_id.is_(None),
            PricingAccount.integration_id.not_in(archived_integs),
        ),
    )


async def _escopo_precos(session: AsyncSession, user: User) -> TeamScope:
    """Escopo de equipe da Tabela de Preços, com uma saída própria.

    Eduardo, 10/09/2026: "para o usuário israel, em tabela de preços, pode
    fazer aparecer todas as contas somente na tabela de preços para ele".
    A cerca normal é por EQUIPE (user.sales_teams → lojas da equipe), e ela
    vale pro sistema inteiro; quem precisa ver todas as contas SÓ aqui ganha
    a permissão `tabela_precos_todas_contas` (view) na tela de Usuários —
    mesma ideia do "gerente de etiquetas" no Controle de Estoque. Nenhuma
    outra aba muda: fora da Tabela de Preços a equipe continua cercando.
    """
    perms = (user.permissions or {}).get("tabela_precos_todas_contas") or {}
    if isinstance(perms, dict) and perms.get("view"):
        return TeamScope(unrestricted=True)
    return await resolve_team_scope(session, user)


def _team_scope_accounts(stmt, scope):
    """Restringe as contas da Tabela de Preço às lojas da equipe do usuário
    (não-admin com equipe). A conta casa por `store_info_id` OU por
    `integration_id` da(s) loja(s) da equipe. Aplicado no `/accounts` E no
    `/grid` (as colunas do grid vêm da mesma fonte de contas)."""
    if scope.unrestricted:
        return stmt
    return stmt.where(
        or_(
            PricingAccount.store_info_id.in_(scope.store_info_ids),
            PricingAccount.integration_id.in_(scope.integration_ids),
            # Coluna de catálogo não tem loja nem integração: passa aqui e só
            # fica se a base dela ficou (_so_filhas_com_base).
            PricingAccount.canal == CANAL_CATALOGO,
        )
    )


async def _contas_da_grade(
    session: AsyncSession, user: User, root_id: UUID | None
) -> list[PricingAccount]:
    """As colunas da grade (`/grid`) que esta pessoa vê, na ordem da grade:
    do departamento (`root_id`; None = todos), sem loja/integração arquivada,
    dentro da cerca de equipe da Tabela (`_escopo_precos`) e com a coluna de
    catálogo só junto da base.

    M-3, 17/11/2026: a conferência (`GET /conferencia`) passou a valer para
    quem vê a Tabela, não só para o administrador, e devolve só as células
    destas contas — a MESMA régua da grade, sem cópia da regra."""
    stmt = select(PricingAccount).where(user_scope(PricingAccount, user))
    if root_id is not None:
        stmt = stmt.where(PricingAccount.segment_id == root_id)
    # Mesma exclusão do `/accounts`: conta de loja/integração arquivada não
    # pode virar coluna no grid de preços.
    stmt = _exclude_archived_accounts(stmt)
    # Mesmo escopo por equipe do `/accounts`: as colunas do grid não podem
    # mostrar contas de lojas fora da equipe do usuário.
    stmt = _team_scope_accounts(stmt, await _escopo_precos(session, user))
    return _so_filhas_com_base(
        (
            await session.execute(
                stmt.order_by(PricingAccount.sort_order, PricingAccount.name)
            )
        ).scalars().all()
    )


async def _contas_que_envia(session: AsyncSession, user: User) -> set[UUID] | None:
    """Contas para onde esta pessoa manda preço (Enviar e Enviar em lote): as
    colunas da grade dela (`_contas_da_grade`: cerca de equipe, catálogo só
    com a base). ADM: None = sem cerca, como antes."""
    if _e_admin(user):
        return None
    return {c.id for c in await _contas_da_grade(session, user, None)}


async def _conta_da_cerca(
    session: AsyncSession, user: User, account_id: UUID
) -> PricingAccount:
    """A conta, se está dentro da cerca de equipe da Tabela (a do `/accounts`;
    a coluna de catálogo vale pela base). Fora dela → 404, como se não
    existisse (revisão M-7, 18/11/2026: editar, mudar de aba e excluir)."""
    escopo = await _escopo_precos(session, user)
    stmt = select(PricingAccount).where(
        and_(
            PricingAccount.id == account_id,
            user_scope(PricingAccount, user),
        )
    )
    row = (await session.execute(_team_scope_accounts(stmt, escopo))).scalar_one_or_none()
    if row is not None and row.canal == CANAL_CATALOGO and not escopo.unrestricted:
        base = select(PricingAccount.id).where(PricingAccount.id == row.conta_base_id)
        if (await session.execute(_team_scope_accounts(base, escopo))).first() is None:
            row = None
    if row is None:
        raise HTTPException(404, detail={"code": "account_not_found"})
    return row


@router.get("/accounts", response_model=list[PricingAccountOut])
async def list_accounts(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[
        User, Depends(require_permission("tabela_precos_contas", "view"))
    ],
    department: str | None = Query(None),
    platform: str | None = Query(None),
) -> list[PricingAccountOut]:
    roots_by_id, _, root_id_by_slug = await _segment_index(session)
    stmt = select(PricingAccount).where(user_scope(PricingAccount, user))
    if department:
        rid = root_id_by_slug.get(department)
        if rid is None:
            raise HTTPException(400, detail={"code": "invalid_department"})
        stmt = stmt.where(PricingAccount.segment_id == rid)
    if platform:
        stmt = stmt.where(
            PricingAccount.platform == await _plataforma_da_conta(session, platform)
        )
    stmt = _exclude_archived_accounts(stmt)
    stmt = _team_scope_accounts(stmt, await _escopo_precos(session, user))
    stmt = stmt.order_by(PricingAccount.sort_order, PricingAccount.name)
    rows = _so_filhas_com_base((await session.execute(stmt)).scalars().all())
    names_by_id = await _segment_names_by_id(session)
    equipes = await _equipes_das_contas(session, rows)
    return _accounts_out(rows, roots_by_id, names_by_id, equipes, admin=_e_admin(user))


@router.post(
    "/accounts",
    response_model=PricingAccountOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_account(
    body: PricingAccountCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[
        User, Depends(require_permission("tabela_precos_contas", "edit"))
    ],
) -> PricingAccountOut:
    _recusar_campos_so_admin(user, body)
    data = body.model_dump(exclude={"password", "department"})
    data["platform"] = await _plataforma_da_conta(session, body.platform)
    # Resolve segment_id: prefer explicit, fall back to department slug, then
    # default to root "celular" for backward compatibility.
    if data.get("segment_id") is None:
        sid = await _resolve_root_segment_id(session, body.department or "celular")
        if sid is None:
            raise HTTPException(400, detail={"code": "invalid_department"})
        data["segment_id"] = sid
    # Slots default: sem vínculo slot↔segmento a página Margem não consegue
    # casar o frete projetado (ver _default_slot_segments).
    if not any(data.get(campo) for campo in CAMPOS_SLOT):
        slots = await _default_slot_segments(session, data["segment_id"])
        for campo, sid in zip(CAMPOS_SLOT, slots, strict=True):
            data[campo] = sid
    # M-86: com a Margem mínima, o Custo total é calculado (não vem no corpo) e
    # a trava do M-56 não segura a conta nova (a tela mostra o aviso).
    _recusar_custo_total_digitado(None, body.model_dump(exclude_unset=True))
    if data.get("margem_minima_pct") is None:
        # M-56: conta nova não tem Ads; a trava é Afiliado + Desconto.
        mensagem = estouro(
            data.get("afiliado_pct"),
            data.get("desconto_pct"),
            Decimal(0),
            data.get("custo_total_pct"),
        )
        if mensagem:
            raise _erro_custo_total(mensagem)
    if data["platform"] == PricingPlatform.ML:
        # M-53: a conta ML nasce com o Clássico e o Premium (mesmo par_id), com
        # a comissão usual da categoria; `listing_type` e `commission` do corpo
        # ficam de fora. A resposta é a linha do Clássico.
        comissoes = await _comissoes_ml_padrao(session, data["segment_id"])
        row, premium = _novo_par_ml({"user_id": user.id, **data}, comissoes)
        linhas = [row, premium]
    else:
        row = PricingAccount(user_id=user.id, **data)
        linhas = [row]
    for linha in linhas:
        if body.password:
            linha.password_enc = encrypt(body.password)
        session.add(linha)
    # M-86: Margem mínima já na criação → o Custo total sai dela (no ML, com a
    # maior das duas comissões usuais).
    await recalcular(session, linhas)
    await session.commit()
    await session.refresh(row)
    if row.par_id is not None:
        logger.info(
            "pricing.conta_ml_criada",
            par_id=str(row.par_id),
            ids=[str(linha.id) for linha in linhas],
            user_id=str(user.id),
        )
    roots_by_id, _, _ = await _segment_index(session)
    names_by_id = await _segment_names_by_id(session)
    return await _uma_conta_out(
        session, row, roots_by_id, names_by_id, admin=_e_admin(user)
    )


@router.patch("/accounts/{account_id}", response_model=PricingAccountOut)
async def patch_account(
    account_id: UUID,
    body: PricingAccountPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[
        User, Depends(require_permission("tabela_precos_contas", "edit"))
    ],
) -> PricingAccountOut:
    _recusar_campos_so_admin(user, body)
    row = await _conta_da_cerca(session, user, account_id)
    if row.canal == CANAL_CATALOGO:
        return await _patch_margens_da_filha(session, user, row, body)

    data = body.model_dump(exclude_unset=True)
    if "platform" in data and data["platform"] is not None:
        data["platform"] = await _plataforma_da_conta(session, data["platform"])
    _recusar_troca_de_tipo_no_par(row, data)
    _recusar_ml_sem_tipo(row, data)
    # Translate legacy department-string into segment_id; explicit segment_id
    # wins if both are present.
    dept_str = data.pop("department", None)
    if "segment_id" not in data and dept_str:
        sid = await _resolve_root_segment_id(session, dept_str)
        if sid is None:
            raise HTTPException(400, detail={"code": "invalid_department"})
        data["segment_id"] = sid
    # M-53: na linha do par, o que foi gravado vale para a irmã (menos
    # comissão, ordem e os campos escondidos — `_CAMPOS_DO_PAR`); cada linha
    # re-deriva os próprios slots se mudou de aba.
    irma = await _irma_de(session, row)
    dados_irma = {k: v for k, v in data.items() if k in _CAMPOS_DO_PAR}
    # M-86: Custo total digitado com a Margem mínima preenchida → 409; mexeu no
    # que entra no cálculo → o Custo total recalculado vai junto (linha e irmã).
    pedidos = set(data)
    _recusar_custo_total_digitado(row, data)
    if pedidos & CAMPOS_DA_MARGEM_MINIMA:
        await _custo_total_da_margem_minima(session, row, data, irma, dados_irma)
    # M-56/M-94: Desconto + o maior entre Afiliado e Ads não passa do Custo
    # total (valores novos,
    # com o Custo total recalculado acima; nas duas linhas do par). Recusa antes
    # de gravar qualquer coisa. Só segura quem mexeu em Afiliado, Desconto ou no
    # Custo total: o recálculo pela Margem mínima, margem ou comissão grava
    # mesmo abaixo da soma (M-86; a tela mostra o aviso). Conta que já está
    # acima: baixar Afiliado ou Desconto passa, mesmo sem caber ainda (revisão
    # da M-86, `nao_piora`); aumentar a soma ou baixar o teto, não.
    if pedidos & _CAMPOS_DO_CUSTO_TOTAL:
        _recusar_custo_total_estourado(row, await estado_ads(session, row.id), data)
        if irma is not None:
            _recusar_custo_total_estourado(irma, await estado_ads(session, irma.id), dados_irma)
    if "password" in data:
        pwd = data.pop("password")
        row.password_enc = encrypt(pwd) if pwd else None
    await _gravar_na_conta(session, row, data)
    if irma is not None and dados_irma:
        await _gravar_na_conta(session, irma, dados_irma)
    await session.commit()
    await session.refresh(row)
    roots_by_id, _, _ = await _segment_index(session)
    names_by_id = await _segment_names_by_id(session)
    return await _uma_conta_out(
        session, row, roots_by_id, names_by_id, admin=_e_admin(user)
    )


@router.delete(
    "/accounts/{account_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_account(
    account_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[
        User, Depends(require_permission("tabela_precos_contas", "delete"))
    ],
) -> None:
    await _excluir_uma_conta(session, user, account_id)
    await session.commit()
    return None


async def _excluir_uma_conta(session: AsyncSession, user: User, account_id: UUID) -> None:
    """A exclusão de UMA conta da aba Contas — a do DELETE de hoje e, desde a M-572, a de cada
    conta marcada na lixeira (POST /accounts/excluir-varios). A conta tem que estar dentro da
    cerca de equipe da Tabela (`_conta_da_cerca`: fora dela, 404, como se não existisse). M-53:
    excluir uma linha do par exclui as duas (as colunas de catálogo saem junto, pelo ON DELETE
    CASCADE, como sempre). Não confere uso: hoje nenhuma conta é recusada por estar em uso (o
    que aponta para ela sai junto ou fica sem a conta, pelas chaves do banco). Não faz commit: o
    DELETE faz; no lote, a peça faz um por conta."""
    row = await _conta_da_cerca(session, user, account_id)
    ids = [row.id]
    irma = await _irma_de(session, row)
    if irma is not None:
        ids.append(irma.id)
    await session.execute(delete(PricingAccount).where(PricingAccount.id.in_(ids)))


# ==================================== M-572: as marcadas de Vendas › Contas
# Harry 07/12/2026, pedido do dono (regra 18, a peça da M-550: services/excluir_varios.py): a
# lixeira da barra exclui as contas MARCADAS de uma vez. Cada conta passa pela MESMA exclusão de
# hoje (`_excluir_uma_conta`): a mesma permissão (excluir Contas; o administrador passa, como em
# toda a tela), a mesma cerca de equipe, os mesmos efeitos (na ML, o Clássico, o Premium e os
# catálogos dos dois). A tela manda 1 id por linha (o da linha; na ML, o do Clássico). Um commit
# por conta que passou; a recusada volta inteira e não para as outras. O Histórico fica como hoje
# (o gatilho da tabela marca cada transação da pessoa).
_CONTA_NAO_ENCONTRADA = {
    "code": "account_not_found",
    "mensagem": "Conta não encontrada (já foi excluída?).",
}
# M-769 (11/12/2026): o nome da plataforma é o do cadastro de Plataforma (M-756), pela troca
# da Vendas (store_departments.nome_na_vendas: 'mercadolivre' → o nome do ml), como a aba
# Contas mostra.


async def _nomes_das_contas_de_venda(
    session: AsyncSession, user: User, ids: list[str]
) -> dict[str, str]:
    """O nome de cada id como a tela mostra, "ML forpaper", só das contas dentro da cerca de
    equipe da pessoa (a de fora fica com o id, como se não existisse)."""
    uuids: list[UUID] = []
    for i in ids:
        try:
            uuids.append(UUID(str(i)))
        except (ValueError, TypeError, AttributeError):
            continue
    if not uuids:
        return {}
    stmt = select(PricingAccount.id, PricingAccount.platform, PricingAccount.name).where(
        and_(PricingAccount.id.in_(uuids), user_scope(PricingAccount, user))
    )
    linhas = (
        await session.execute(_team_scope_accounts(stmt, await _escopo_precos(session, user)))
    ).all()
    await _ler_plataformas_da_vendas(session)
    nomes: dict[str, str] = {}
    for i, plataforma, nome in linhas:
        rotulo = _nome_na_vendas(plataforma)
        nomes[str(i)] = " ".join(x for x in (rotulo, (nome or "").strip()) if x)
    return nomes


@router.post("/accounts/excluir-varios")
async def excluir_varias_contas_de_venda(
    body: LoteIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("tabela_precos_contas", "delete"))],
) -> dict:
    """Excluir as contas marcadas (cada uma como o DELETE de hoje). Até 1.000 de uma vez. Sem
    detalhe por conta (a exclusão de hoje não confere uso e a janela diz sozinha o que sai): o
    "só conferir" (a mesma URL) é recusado sem ler nem apagar nada."""

    async def fazer_um(id_: str) -> None:
        try:
            await _excluir_uma_conta(session, user, id_uuid(id_))
        except HTTPException as e:
            if e.status_code == status.HTTP_404_NOT_FOUND:
                raise HTTPException(404, detail=_CONTA_NAO_ENCONTRADA) from e
            raise

    return await responder_lote(
        body,
        fazer_um=fazer_um,
        sessao=session,
        nomes=lambda ids: _nomes_das_contas_de_venda(session, user, ids),
    )


# =============================================================================
# Products
# =============================================================================

@router.get("/certificacoes", response_model=list[CertificacaoDoProdutoOut])
async def list_certificacoes_para_produtos(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[
        User, Depends(require_permission("tabela_precos_produtos", "view"))
    ],
) -> list[CertificacaoDoProdutoOut]:
    """Opções da coluna Modelo da aba Produtos (só o que a coluna mostra:
    quem edita a Tabela de Preços não precisa ver a tela de Certificações)."""
    certs = await carregar_certificacoes(session)
    certs.sort(key=lambda c: ((c.produto or "").lower(), (c.modelo or "").lower()))
    return [_certificacao_out(c) for c in certs]


async def _recusar_linha_manual(session: AsyncSession) -> None:
    """M-526 item 8 (06/12/2026): com a carga das linhas pelo cadastro gravada, a linha de Vendas
    nasce, muda e sai só pelo cadastro do produto (o acerto sozinho, item 7): criar, importar e
    excluir linha à mão são recusados (409). Antes da carga (ou depois do --desfazer), como era."""
    if await linhas_acerto.ligadas(session):
        raise HTTPException(
            409,
            detail={
                "code": linhas_acerto.CODE_SEM_CRIACAO,
                "message": linhas_acerto.MSG_SEM_CRIACAO,
            },
        )


@router.get("/linhas-do-cadastro")
async def linhas_do_cadastro(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[
        User, Depends(require_permission("tabela_precos_produtos", "view"))
    ],
) -> dict:
    """M-526 itens 7–9: se as linhas de Vendas já nascem do cadastro (a sub-aba Produtos tira
    Incluir/Excluir e trava os kits), a mensagem e a última volta do acerto sozinho (com as
    pendências: número com mais de uma Descrição, linha protegida que não desativo)."""
    ligado = await linhas_acerto.ligadas(session)
    return {
        "ligado": ligado,
        "mensagem": linhas_acerto.MSG_SEM_CRIACAO,
        "ultimo": await linhas_acerto.ultimo() if ligado else None,
    }


@router.post("/previa-exclusao")
async def previa_exclusao(
    body: PreviaExclusaoIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_erp_pedidos)],
) -> dict:
    """M-617 item 4: o que a lixeira do Estoque › Produtos faria na tela Vendas — SÓ LEITURA.
    Quem pode: quem exclui produto no Estoque (`deps.erp.require_erp_pedidos`, como a prévia da
    Compras). O corpo é o da prévia da Compras: os códigos com a tag (ex.: dg1021.pi), em `skus`
    ou em `items` (o mesmo do product.delete). Devolve `saem`, `continuam`, `kits` e `linhas` (uma
    por código e linha, com o texto da janela) — services/pricing/linhas_do_cadastro_acerto
    .previa_exclusao."""
    codigos = body.codigos()
    try:
        return await linhas_acerto.previa_exclusao(session, codigos)
    except linhas_leitura.CadastroErpError as e:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "vendas_sem_cadastro", "message": str(e)},
        ) from e
    finally:
        await session.rollback()


@router.get("/products", response_model=list[PricingProductOut])
async def list_products(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[
        User, Depends(require_permission("tabela_precos_produtos", "view"))
    ],
    department: str | None = Query(None),
    is_active: bool | None = Query(None),
) -> list[PricingProductOut]:
    _, leaves_by_id, root_id_by_slug = await _segment_index(session)
    stmt = select(PricingProduct).where(user_scope(PricingProduct, user))
    if department:
        rid = root_id_by_slug.get(department)
        if rid is None:
            raise HTTPException(400, detail={"code": "invalid_department"})
    # M-982: só as linhas dos centros de custo da pessoa (departamento de fora: 403).
    cerca = await centro_custo_acesso.exigir_departamento(session, user, department or None)
    if department:
        leaf_ids = [lid for lid, (rs, _pt) in leaves_by_id.items() if rs == department]
        stmt = stmt.where(PricingProduct.segment_id.in_(leaf_ids))
    elif cerca is not None:
        stmt = stmt.where(PricingProduct.segment_id.in_(_folhas_da_cerca(leaves_by_id, cerca)))
    if is_active is not None:
        stmt = stmt.where(PricingProduct.is_active == is_active)
    # Acessório avulso (balança, chaveiro, encosto, rodinha, mochila) vai pro
    # FIM da lista — Eduardo 04/09: "os acessorios balança cheveiro, etc deixe
    # tudo la em baixo". O que separa é o SKU: produto principal começa com
    # letra + dígito (b005, b109…); acessório usa outro prefixo (a015, bp003).
    # Nos departamentos sem esse padrão (celular) todos caem no mesmo grupo e a
    # ordem por SKU segue igual à de antes.
    stmt = stmt.order_by(
        case((PricingProduct.sku.op("~")(r"^b[0-9]"), 0), else_=1),
        PricingProduct.sku,
    )
    rows = (await session.execute(stmt)).scalars().all()
    ligacoes = await carregar_ligacoes(session)
    prioridades = await carregar_prioridades(session, [r.sku for r in rows])
    return [_product_out(r, leaves_by_id, ligacoes, prioridades) for r in rows]


@router.post(
    "/products",
    response_model=PricingProductOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_product(
    body: PricingProductCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[
        User, Depends(require_permission("tabela_precos_produtos", "edit"))
    ],
) -> PricingProductOut:
    await _recusar_linha_manual(session)
    data = body.model_dump(exclude={"department", "product_type"})
    # M-293 (02/12/2026): a Prioridade é escolhida no Estoque, dentro do produto; a linha nova não
    # grava a coluna antiga (fica vazia, parada), sem recusar o resto do produto.
    data.pop("prioridade_estoque", None)
    if data.get("segment_id") is None:
        sid = await _resolve_leaf_segment_id(
            session, body.department or "celular", body.product_type or 2
        )
        if sid is None:
            raise HTTPException(400, detail={"code": "invalid_segment"})
        data["segment_id"] = sid
    # M-153, etapa 1: a raiz de centro de custo novo e os filhos dela não vão para a linha.
    await centros_svc.recusar_fora_do_produto(session, data["segment_id"], linha=True)
    # M-982: linha nova só num centro de custo da pessoa (de fora: 403).
    await _exigir_folha_da_cerca(session, user, data["segment_id"])
    row = PricingProduct(user_id=user.id, **data)
    # O SKU já está num certificado que tem garantia (06/11/2026; pelo SKU
    # desde a M-69): o produto nasce com o prazo dele ("ele passa a mudar de
    # acordo com o certificado").
    cert, _ = certificado_efetivo(None, row.sku, await carregar_ligacoes(session))
    if cert is not None and cert.garantia_meses is not None:
        row.garantia_meses = cert.garantia_meses
    session.add(row)
    try:
        await session.flush()
        # O produto novo já com prazo (ou com o SKU de vendas que já têm
        # garantia): a vigência e o recálculo das garantias, no mesmo commit.
        await garantia_prazo.registrar_mudancas(
            session,
            [(row, None)] if row.garantia_meses is not None else [],
            user,
            skus_mexidos=[row.sku],
        )
        await session.commit()
    except IntegrityError as e:
        await session.rollback()
        if "uq_pricing_products_user_sku" in str(e.orig):
            raise HTTPException(409, detail={"code": "sku_exists"}) from e
        raise
    await session.refresh(row)
    _, leaves_by_id, _ = await _segment_index(session)
    # M-296: a linha devolvida traz a Prioridade (só leitura) como a da lista.
    prioridades = await carregar_prioridades(session, [row.sku])
    return _product_out(row, leaves_by_id, await carregar_ligacoes(session), prioridades)


@router.patch("/products/{product_id}", response_model=PricingProductOut)
async def patch_product(
    product_id: UUID,
    body: PricingProductPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[
        User, Depends(require_permission("tabela_precos_produtos", "edit"))
    ],
) -> PricingProductOut:
    row = (
        await session.execute(
            select(PricingProduct).where(
                and_(
                    PricingProduct.id == product_id,
                    user_scope(PricingProduct, user),
                )
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(404, detail={"code": "product_not_found"})

    data = body.model_dump(exclude_unset=True)
    # M-69 (26/11/2026): a coluna Modelo é só leitura. O certificado do
    # produto é definido na coluna SKU da Importação › Certificações; o
    # gravado na linha (`certificacao_id`) fica como estava (a conversão da
    # 0512 só pôs o que já valia) e não muda mais por aqui.
    if "certificacao_id" in data:
        raise HTTPException(
            400,
            detail={
                "code": "certificado_pela_certificacoes",
                "message": f"Modelo: {MODELO_SO_LEITURA}.",
            },
        )
    # M-529 (06/12/2026), no mesmo molde: a Validade do certificado (o Fim dele) é editada só na
    # Compras › Certificações (PATCH /api/financeiro/suprimentos/{id}, campo `fim`). Antes a
    # sub-aba Produtos gravava o Fim por aqui; ela saiu. Recusa antes de gravar qualquer coisa:
    # nem o outro campo do mesmo PATCH entra.
    if "certificado_fim" in data:
        raise HTTPException(
            400,
            detail={
                "code": VALIDADE_PELA_CERTIFICACOES,
                "message": MSG_VALIDADE_PELA_CERTIFICACOES,
            },
        )
    # M-293 (02/12/2026), no mesmo molde: a Prioridade agora é escolhida no Estoque, dentro do
    # produto (`produto_regras.prioridade_estoque`), e é de lá que o robô lê. A coluna da linha
    # fica parada (não é apagada). Recusa para todos (administrador também), com qualquer valor
    # (null também), antes de gravar qualquer coisa: nem o outro campo do mesmo PATCH entra.
    if "prioridade_estoque" in data:
        raise HTTPException(
            400,
            detail={"code": PRIORIDADE_PELO_ESTOQUE, "message": MSG_PRIORIDADE_PELO_ESTOQUE},
        )
    # Apagar o link das fotos na tela = desligar a pasta do MEGA desta linha.
    # Antes só o link sumia: o fotos_path ficava, e o próximo envio continuava
    # indo para a pasta antiga que a tela já dizia não ter. Vão junto a
    # embalagem (subpasta dela) e as contagens, que eram daquela pasta.
    if "fotos_url" in data and not (data["fotos_url"] or "").strip():
        data.update(
            fotos_url=None,
            fotos_path=None,
            embalagens_url=None,
            embalagens_path=None,
            fotos_count=None,
            videos_count=None,
            embalagens_count=None,
            midias_contadas_em=None,
        )
    # Translate (department + product_type) → segment_id when the caller used
    # the legacy fields. Explicit segment_id wins if both are present.
    dept_str = data.pop("department", None)
    pt_val = data.pop("product_type", None)
    if "segment_id" not in data and (dept_str or pt_val is not None):
        # Need current values for whichever field was left out.
        _, leaves_by_id, _ = await _segment_index(session)
        cur = leaves_by_id.get(row.segment_id, ("celular", 2))
        sid = await _resolve_leaf_segment_id(
            session, dept_str or cur[0], pt_val if pt_val is not None else cur[1]
        )
        if sid is None:
            raise HTTPException(400, detail={"code": "invalid_segment"})
        data["segment_id"] = sid
    # M-526 item 9: com a carga das linhas pelo cadastro gravada, o SKU, o nome, a categoria
    # (segment_id), o ativo e os kits vêm do cadastro do produto — mudar aqui é recusado (o
    # acerto desfaria). O mesmo valor passa; o resto da linha segue livre. A marca só é lida
    # quando o PATCH muda um desses campos.
    if linhas_acerto.campos_do_cadastro_que_mudam(data, row) and await linhas_acerto.ligadas(
        session
    ):
        raise HTTPException(
            409,
            detail={
                "code": linhas_acerto.CODE_SEM_CRIACAO,
                "message": linhas_acerto.MSG_SEM_CRIACAO,
            },
        )
    # M-529 (06/12/2026), item 4, no mesmo molde: com a carga do EAN gravada (a marca `ean_m529`,
    # scripts/produto_ean_carga_m529.py), o EAN é do produto (digitado em Estoque › Produtos) e o
    # da linha deixa de valer — mudar o da linha aqui é recusado, antes de gravar qualquer coisa
    # (nem o outro campo do mesmo PATCH entra). O mesmo valor passa e a linha fica como está (só
    # espaços em volta, ou vazio no lugar de null, não é outro valor). Sem a marca, como antes. A
    # marca só é lida quando o PATCH manda um EAN diferente do gravado.
    if "ean" in data and data["ean"] != row.ean and await produto_ean.carga_gravada(session):
        if (data["ean"] or "").strip() != (row.ean or "").strip():
            raise HTTPException(
                409,
                detail={
                    "code": produto_ean.CODE_EAN_DO_PRODUTO,
                    "message": produto_ean.MSG_EAN_DO_PRODUTO,
                },
            )
        data.pop("ean")
    if data.get("segment_id") is not None:
        # M-153, etapa 1: a raiz de centro de custo novo e os filhos dela não vão para a linha
        # (por qualquer caminho: segment_id explícito ou departamento + product_type).
        await centros_svc.recusar_fora_do_produto(session, data["segment_id"], linha=True)
        # M-982: a linha (já da cerca: a de outro centro é 404 acima, pelo user_scope) também
        # não muda para a categoria de outro centro de custo (403).
        await _exigir_folha_da_cerca(session, user, data["segment_id"])
    # Garantia (meses) (06/11/2026) passa pelo certificado do produto: não é gravada direto na
    # linha (abaixo). A Validade também passava (M-529: recusada acima).
    pediu_meses = "garantia_meses" in data
    meses_pedidos = data.pop("garantia_meses", None)
    ligacoes = await carregar_ligacoes(session)
    cert_antes, _ = certificado_efetivo(row.certificacao_id, row.sku, ligacoes)
    # O certificado do produto DEPOIS desta edição (o SKU da linha pode mudar
    # nela mesma; desde a M-69 o nome não conta mais).
    cert, _ = certificado_efetivo(row.certificacao_id, data.get("sku", row.sku), ligacoes)
    # A linha da Certificações é travada ANTES de gravar a do produto: a mesma
    # ordem do PATCH da Certificações (certificado → produtos), para os dois
    # ao mesmo tempo não travarem um ao outro.
    sup = None
    if cert is not None and pediu_meses:
        sup = (
            await session.execute(
                select(FinanceiroSuprimentos)
                .where(FinanceiroSuprimentos.id == cert.id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        # A garantia deste produto é a do certificado (revisão de 06/11/2026):
        # apagar aqui tiraria o prazo do certificado de todos os produtos dele,
        # e a Tabela não conseguiria religar. Tirar o prazo de todos = apagar
        # na Certificações; 0 = sem garantia (vale para todos).
        if (
            pediu_meses
            and meses_pedidos is None
            and sup is not None
            and sup.garantia_meses is not None
        ):
            raise HTTPException(422, detail={"code": "garantia_do_certificado"})
    # Desde a M-69 a Validade não muda o certificado de ninguém (a ligação
    # pelo nome, com o desempate pela validade mais longa, saiu): só esta
    # linha pode trocar, quando o SKU dela muda.
    trocou = cert is not None and cert.id != getattr(cert_antes, "id", None)
    sku_antes = row.sku
    for k, v in data.items():
        setattr(row, k, v)
    try:
        await session.flush()
        mudancas = await _garantia_e_validade_pelo_certificado(
            session,
            row,
            sup,
            trocou_para=cert if trocou else None,
            meses=(pediu_meses, meses_pedidos),
        )
        await garantia_prazo.registrar_mudancas(
            session,
            mudancas,
            user,
            skus_mexidos=[sku_antes, row.sku] if row.sku != sku_antes else None,
        )
        await session.commit()
    except IntegrityError as e:
        await session.rollback()
        if "uq_pricing_products_user_sku" in str(e.orig):
            raise HTTPException(409, detail={"code": "sku_exists"}) from e
        raise
    await session.refresh(row)
    _, leaves_by_id, _ = await _segment_index(session)
    # M-296: a linha devolvida traz a Prioridade (só leitura) como a da lista.
    prioridades = await carregar_prioridades(session, [row.sku])
    return _product_out(row, leaves_by_id, await carregar_ligacoes(session), prioridades)


async def _garantia_e_validade_pelo_certificado(
    session: AsyncSession,
    row: PricingProduct,
    sup: FinanceiroSuprimentos | None,
    *,
    trocou_para: Certificacao | None,
    meses: tuple[bool, int | None],
) -> list[garantia_prazo.Mudanca]:
    """Garantia (meses) da aba Produtos (06/11/2026, Eduardo: "em
    certificações adicione o campo garantia, e aí ele passa a mudar de acordo
    com o certificado"; "deixe a opção de editar na tabela de preços"):

    * (M-529, 06/12/2026: a Validade, que gravava o Fim do certificado por
      aqui, saiu — o PATCH recusa `certificado_fim`; muda na Certificações.)
    * Garantia de produto cujo certificado tem garantia: grava no CERTIFICADO
      e todos os produtos dele passam a ter o prazo. Apagar (vazio) não chega
      aqui: o PATCH devolve 422 garantia_do_certificado (apaga-se na
      Certificações).
    * Produto sem certificado (ou com certificado sem garantia): o prazo é o
      da linha, como antes.
    * Trocou de certificado (o SKU da linha mudou e caiu noutro certificado
      da coluna SKU da Certificações — M-69) para um que tem garantia: o
      produto pega a garantia dele.

    `sup` = a linha da Certificações do produto, já travada (None = sem
    certificado, ou sem Garantia na edição); a decisão (o
    certificado tem garantia?) olha o valor dela, o de agora. `trocou_para` =
    o certificado novo quando a edição trocou o do produto.

    Devolve as mudanças de prazo para `garantia_prazo.registrar_mudancas`.
    NÃO commita."""
    pediu_meses, meses_pedidos = meses
    if pediu_meses:
        if sup is None or sup.garantia_meses is None:
            return garantia_prazo.trocar_prazo([row], meses_pedidos)
        gravar_no_certificado(sup, "garantia_meses", meses_pedidos)
        await session.flush()
        mudancas = await passar_garantia_aos_produtos(session, sup.id, meses_pedidos)
        if all(linha.id != row.id for linha, _ in mudancas):
            mudancas += garantia_prazo.trocar_prazo([row], meses_pedidos)
        return mudancas
    if trocou_para is not None and trocou_para.garantia_meses is not None:
        return garantia_prazo.trocar_prazo([row], trocou_para.garantia_meses)
    return []


@router.delete("/products/{product_id}")
async def delete_product(
    product_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[
        User, Depends(require_permission("tabela_precos_produtos", "delete"))
    ],
) -> dict:
    """Exclui o produto e manda a pasta dele no MEGA para a LIXEIRA do MEGA.

    Eduardo, 29/09/2026: "quando eu remover um produto, ele tem que remover do
    MEGA também". Lixeira, não exclusão definitiva — recupera pelo site do MEGA.
    A pasta FICA quando outra linha ainda usa (as variações de memória dividem
    a pasta: S7 16.128 e S7 32.256) ou quando está fora de /Celular, /Malas e
    /uranyx. O produto sai do banco ANTES: MEGA fora do ar não pode impedir a
    exclusão — a resposta diz o que aconteceu com a pasta, e a tela mostra.

    M-526 item 8: com a carga das linhas pelo cadastro gravada, recusa (a linha sai sozinha,
    desativada, quando fica sem produto do cadastro; nunca é apagada).
    """
    await _recusar_linha_manual(session)
    row = (
        await session.execute(
            select(PricingProduct).where(
                and_(
                    PricingProduct.id == product_id,
                    user_scope(PricingProduct, user),
                )
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(404, detail={"code": "product_not_found"})
    pasta = row.fotos_path
    sku = row.sku
    await session.execute(delete(PricingProduct).where(PricingProduct.id == product_id))
    await session.commit()

    out: dict = {"pasta": pasta, "mega": "sem_pasta"}
    if not (pasta or "").strip():
        return out
    # Quem mais usa a pasta — de QUALQUER usuário: a pasta é uma só no MEGA.
    outros = (
        await session.execute(
            select(PricingProduct.sku).where(PricingProduct.fotos_path == pasta).limit(10)
        )
    ).scalars().all()
    if outros:
        return {**out, "mega": "mantida", "usada_por": list(outros)}
    if not any(pasta.startswith(f"{r}/") for r in RAIZ_POR_DEPARTAMENTO.values()):
        return {**out, "mega": "fora_das_raizes"}
    try:
        res = await sidecar_request("POST", "/lixeira", json={"path": pasta}, timeout=180.0)
    except MegaError as exc:
        logger.warning("produto_excluido_pasta_mega_falhou", sku=sku, pasta=pasta, erro=exc.message)
        return {**out, "mega": "erro", "erro": exc.message}
    logger.info("produto_excluido_pasta_na_lixeira", sku=sku, pasta=pasta, user_id=str(user.id))
    return {**out, "mega": "lixeira", "lixeira": res.get("lixeira")}


@router.post("/products/import", response_model=PricingProductImportResult)
async def import_products(
    body: PricingProductImport,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[
        User, Depends(require_permission("tabela_precos_produtos", "edit"))
    ],
) -> PricingProductImportResult:
    # M-526 item 8: com a carga das linhas pelo cadastro gravada, a importação é recusada inteira.
    await _recusar_linha_manual(session)
    if not body.items:
        return PricingProductImportResult(created=0, updated=0, skipped=0)

    # M-982: quem tem cerca de centro de custo não importa por cima de linha de outro centro (o
    # código que já está numa linha de fora ficaria duplicado ou mudaria de centro) nem para a
    # categoria de outro centro (no laço): a importação inteira é recusada (403), sem gravar nada.
    cerca = await centro_custo_acesso.da_pessoa(session, user)
    folhas_dela: set[UUID] | None = None
    if cerca is not None:
        _, leaves_by_id, _ = await _segment_index(session)
        folhas_dela = set(_folhas_da_cerca(leaves_by_id, cerca))
        skus = sorted({item.sku for item in body.items if item.sku})
        de_fora = (
            await session.execute(
                select(PricingProduct.id)
                .where(
                    PricingProduct.sku.in_(skus),
                    PricingProduct.segment_id.not_in(list(folhas_dela)),
                )
                .limit(1)
            )
        ).first()
        if de_fora is not None:
            raise centro_custo_acesso.recusa()

    existing = (
        await session.execute(
            select(PricingProduct).where(user_scope(PricingProduct, user))
        )
    ).scalars().all()
    by_sku = {row.sku: row for row in existing}

    created = 0
    updated = 0
    skipped = 0
    for item in body.items:
        if not item.sku:
            skipped += 1
            continue
        data = item.model_dump(exclude={"department", "product_type"})
        # Linha de importação sem a coluna Catálogo não apaga o preço de
        # catálogo que já existe.
        if "preco_catalogo" not in item.model_fields_set:
            data.pop("preco_catalogo", None)
        if data.get("segment_id") is None:
            sid = await _resolve_leaf_segment_id(
                session,
                item.department or "celular",
                item.product_type if item.product_type is not None else 2,
            )
            if sid is None:
                skipped += 1
                continue
            data["segment_id"] = sid
        # M-153, etapa 1: nenhuma linha vai para a raiz de centro novo nem para um filho dela (a
        # importação inteira é recusada, sem gravar nada).
        await centros_svc.recusar_fora_do_produto(session, data["segment_id"], linha=True)
        if folhas_dela is not None and data["segment_id"] not in folhas_dela:
            raise centro_custo_acesso.recusa()  # M-982: categoria de outro centro de custo
        row = by_sku.get(item.sku)
        if row is None:
            session.add(PricingProduct(user_id=user.id, **data))
            created += 1
        else:
            for k, v in data.items():
                setattr(row, k, v)
            updated += 1

    await session.commit()
    return PricingProductImportResult(created=created, updated=updated, skipped=skipped)


# =============================================================================
# Overrides
# =============================================================================

@router.get("/overrides", response_model=list[PricingOverrideOut])
async def list_overrides(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[
        User, Depends(require_permission("tabela_precos", "view"))
    ],
    department: str | None = Query(None),
) -> list[PricingOverrideOut]:
    stmt = select(PricingOverride).where(user_scope(PricingOverride, user))
    rid = None
    if department:
        _, leaves_by_id, root_id_by_slug = await _segment_index(session)
        rid = root_id_by_slug.get(department)
        if rid is None:
            raise HTTPException(400, detail={"code": "invalid_department"})
    # M-982: departamento de fora dos centros de custo da pessoa, 403; e só as células das linhas
    # dos centros dela (a cerca das linhas é a do user_scope, a mesma do /grid).
    cerca = await centro_custo_acesso.exigir_departamento(session, user, department or None)
    if department:
        leaf_ids = [lid for lid, (rs, _pt) in leaves_by_id.items() if rs == department]
        stmt = stmt.join(
            PricingProduct, PricingProduct.id == PricingOverride.pricing_product_id
        ).where(PricingProduct.segment_id.in_(leaf_ids))
    if cerca is not None:
        stmt = stmt.where(
            PricingOverride.pricing_product_id.in_(
                select(PricingProduct.id)
                .where(user_scope(PricingProduct, user))
                .correlate(None)  # com ?department= a consulta de fora já tem pricing_products
            )
        )
    if not _e_admin(user):
        # Só as células das colunas da grade dela (cerca de equipe).
        contas = [a.id for a in await _contas_da_grade(session, user, rid)]
        stmt = stmt.where(PricingOverride.pricing_account_id.in_(contas))
    rows = (await session.execute(stmt)).scalars().all()
    return [PricingOverrideOut.model_validate(r) for r in rows]


@router.put("/overrides", response_model=PricingOverrideOut)
async def upsert_override(
    body: PricingOverrideUpsert,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[
        User, Depends(require_permission("tabela_precos", "edit"))
    ],
) -> PricingOverrideOut:
    # M-3, 17/11/2026 (Eduardo): "Não pode alterar o preço da tabela
    # manualmente" — o preço manual saiu da tela e o servidor não aceita preço
    # novo. O que já está gravado continua valendo no cálculo (calc.py) até a
    # limpeza do dado, feita à parte na publicação. Sem preço (null) a rota
    # segue como antes.
    if body.price_override is not None:
        raise HTTPException(
            422,
            detail={
                "code": "preco_manual_desativado",
                "message": "O preço manual foi desligado: a Tabela usa só o preço calculado.",
            },
        )
    cell_status = _coerce_cell_status(body.cell_status) or CellStatus.AUTO

    # Validate FK ownership
    prod = (
        await session.execute(
            select(PricingProduct).where(
                and_(
                    PricingProduct.id == body.pricing_product_id,
                    user_scope(PricingProduct, user),
                )
            )
        )
    ).scalar_one_or_none()
    if prod is None:
        raise HTTPException(404, detail={"code": "product_not_found"})
    acc = (
        await session.execute(
            select(PricingAccount).where(
                and_(
                    PricingAccount.id == body.pricing_account_id,
                    user_scope(PricingAccount, user),
                )
            )
        )
    ).scalar_one_or_none()
    if acc is None:
        raise HTTPException(404, detail={"code": "account_not_found"})

    row = (
        await session.execute(
            select(PricingOverride).where(
                and_(
                    PricingOverride.pricing_product_id == body.pricing_product_id,
                    PricingOverride.pricing_account_id == body.pricing_account_id,
                    user_scope(PricingOverride, user),
                )
            )
        )
    ).scalar_one_or_none()

    if row is None:
        row = PricingOverride(
            user_id=user.id,
            pricing_product_id=body.pricing_product_id,
            pricing_account_id=body.pricing_account_id,
            price_override=body.price_override,
            cell_status=cell_status,
            cell_color=body.cell_color,
        )
        session.add(row)
    else:
        row.price_override = body.price_override
        row.cell_status = cell_status
        # Only overwrite cell_color when the caller explicitly sent one;
        # the dedicated cell-color endpoint is how it's normally set, so
        # the price-edit path must not silently clear an existing highlight.
        if body.cell_color is not None:
            row.cell_color = body.cell_color

    await session.commit()
    await session.refresh(row)
    return PricingOverrideOut.model_validate(row)


@router.put("/overrides/cell-status", response_model=PricingOverrideOut)
async def set_cell_status(
    body: PricingOverrideCellStatus,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[
        User, Depends(require_permission("tabela_precos", "edit"))
    ],
) -> PricingOverrideOut:
    cell_status = _coerce_cell_status(body.cell_status) or CellStatus.AUTO
    # M-982: a célula de uma linha de outro centro de custo não existe para esta pessoa (também a
    # que já tem linha gravada: a busca abaixo não confere a linha).
    if await _linha_fora_da_cerca(session, user, body.pricing_product_id):
        raise HTTPException(404, detail={"code": "override_target_not_found"})

    # Auto-create row when toggling cell status on a cell that has no override yet.
    row = (
        await session.execute(
            select(PricingOverride).where(
                and_(
                    PricingOverride.pricing_product_id == body.pricing_product_id,
                    PricingOverride.pricing_account_id == body.pricing_account_id,
                    user_scope(PricingOverride, user),
                )
            )
        )
    ).scalar_one_or_none()

    if row is None:
        prod_owned = (
            await session.execute(
                select(PricingProduct.id).where(
                    and_(
                        PricingProduct.id == body.pricing_product_id,
                        user_scope(PricingProduct, user),
                    )
                )
            )
        ).scalar_one_or_none()
        acc_owned = (
            await session.execute(
                select(PricingAccount.id).where(
                    and_(
                        PricingAccount.id == body.pricing_account_id,
                        user_scope(PricingAccount, user),
                    )
                )
            )
        ).scalar_one_or_none()
        if prod_owned is None or acc_owned is None:
            raise HTTPException(404, detail={"code": "override_target_not_found"})
        row = PricingOverride(
            user_id=user.id,
            pricing_product_id=body.pricing_product_id,
            pricing_account_id=body.pricing_account_id,
            cell_status=cell_status,
        )
        session.add(row)
    else:
        row.cell_status = cell_status

    await session.commit()
    await session.refresh(row)
    return PricingOverrideOut.model_validate(row)


# Allowed swatch values — match the frontend palette. NULL clears the
# highlight. Adding/renaming is a 1-file change (here + the FE
# CELL_COLORS array) with no migration.
_ALLOWED_CELL_COLORS: frozenset[str] = frozenset({
    "red", "orange", "yellow", "green", "blue", "purple", "pink", "gray",
})


@router.put("/overrides/cell-color", response_model=PricingOverrideOut)
async def set_cell_color(
    body: PricingOverrideCellColor,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[
        User, Depends(require_permission("tabela_precos", "edit"))
    ],
) -> PricingOverrideOut:
    """Set or clear the Excel-style highlight color on one pricing cell.

    Auto-creates the override row with sentinel values (no price, status
    AUTO) when the cell didn't have an override yet — picking a color on
    a never-touched cell shouldn't drag any other state with it.
    """
    if body.cell_color is not None and body.cell_color not in _ALLOWED_CELL_COLORS:
        raise HTTPException(400, detail={
            "code": "invalid_color",
            "allowed": sorted(_ALLOWED_CELL_COLORS),
        })
    # M-982: como no cell-status — célula de linha de outro centro de custo, 404.
    if await _linha_fora_da_cerca(session, user, body.pricing_product_id):
        raise HTTPException(404, detail={"code": "override_target_not_found"})

    row = (
        await session.execute(
            select(PricingOverride).where(
                and_(
                    PricingOverride.pricing_product_id == body.pricing_product_id,
                    PricingOverride.pricing_account_id == body.pricing_account_id,
                    user_scope(PricingOverride, user),
                )
            )
        )
    ).scalar_one_or_none()

    if row is None:
        prod_owned = (
            await session.execute(
                select(PricingProduct.id).where(
                    and_(
                        PricingProduct.id == body.pricing_product_id,
                        user_scope(PricingProduct, user),
                    )
                )
            )
        ).scalar_one_or_none()
        acc_owned = (
            await session.execute(
                select(PricingAccount.id).where(
                    and_(
                        PricingAccount.id == body.pricing_account_id,
                        user_scope(PricingAccount, user),
                    )
                )
            )
        ).scalar_one_or_none()
        if prod_owned is None or acc_owned is None:
            raise HTTPException(404, detail={"code": "override_target_not_found"})
        row = PricingOverride(
            user_id=user.id,
            pricing_product_id=body.pricing_product_id,
            pricing_account_id=body.pricing_account_id,
            cell_status=CellStatus.AUTO,
            cell_color=body.cell_color,
        )
        session.add(row)
    else:
        row.cell_color = body.cell_color

    await session.commit()
    await session.refresh(row)
    return PricingOverrideOut.model_validate(row)


@router.delete("/overrides", status_code=status.HTTP_204_NO_CONTENT)
async def remove_override(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("tabela_precos", "delete"))],
    pricing_product_id: Annotated[UUID, Query(...)],
    pricing_account_id: Annotated[UUID, Query(...)],
) -> None:
    # M-982: a célula de uma linha de outro centro de custo não existe para esta pessoa.
    if await _linha_fora_da_cerca(session, user, pricing_product_id):
        raise HTTPException(404, detail={"code": "override_not_found"})
    res = await session.execute(
        delete(PricingOverride).where(
            and_(
                PricingOverride.pricing_product_id == pricing_product_id,
                PricingOverride.pricing_account_id == pricing_account_id,
                user_scope(PricingOverride, user),
            )
        )
    )
    if res.rowcount == 0:
        raise HTTPException(404, detail={"code": "override_not_found"})
    await session.commit()
    return None


# =============================================================================
# Push (9b) — single + batch, idempotency via header
# =============================================================================

@router.post("/push", response_model=PricingPushOut)
async def push_prices(
    body: PricingPushBatchIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[
        User, Depends(require_permission("tabela_precos", "edit"))
    ],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> PricingPushOut:
    if not body.items:
        return PricingPushOut(results=[])

    results: list[PricingPushItemOut] = []
    permitidas = await _contas_que_envia(session, user)
    for i, item in enumerate(body.items):
        # Per-item key when batch has >1 entry — keeps each (acct,prod) replay-safe.
        key = (
            f"{idempotency_key}:{i}" if idempotency_key and len(body.items) > 1
            else idempotency_key
        )
        outcome = await push_one(
            session,
            user=user,
            account_id=item.pricing_account_id,
            product_id=item.pricing_product_id,
            idempotency_key=key,
            contas_permitidas=permitidas,
        )
        results.append(
            PricingPushItemOut(
                pricing_account_id=item.pricing_account_id,
                pricing_product_id=item.pricing_product_id,
                ok=outcome.ok,
                code=outcome.code,
                detail=outcome.detail,
                price=outcome.price,
                item_id=outcome.item_id,
                variation_id=outcome.variation_id,
                cached=outcome.cached,
                payload=payload_para(user, outcome.payload) or None,
            )
        )
    await session.commit()
    return PricingPushOut(results=results)


# =============================================================================
# Grid (9b) — matrix produtos × contas com preço calculado
# =============================================================================

@router.get("/grid", response_model=PricingGridOut)
async def get_grid(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[
        User, Depends(require_permission("tabela_precos", "view"))
    ],
    department: str | None = Query(None),
) -> PricingGridOut:
    roots_by_id, leaves_by_id, root_id_by_slug = await _segment_index(session)
    # M-526 item 5: a linha inativa (ficou sem produto do cadastro; nunca é apagada) sai da
    # tela Vendas e não casa com anúncio.
    products_stmt = select(PricingProduct).where(
        user_scope(PricingProduct, user), PricingProduct.is_active.is_(True)
    )
    rid: UUID | None = None
    if department:
        rid = root_id_by_slug.get(department)
        if rid is None:
            raise HTTPException(400, detail={"code": "invalid_department"})
    # M-982: só as linhas dos centros de custo da pessoa (departamento de fora: 403).
    cerca = await centro_custo_acesso.exigir_departamento(session, user, department or None)
    if department:
        leaf_ids = [lid for lid, (rs, _pt) in leaves_by_id.items() if rs == department]
        products_stmt = products_stmt.where(PricingProduct.segment_id.in_(leaf_ids))
    elif cerca is not None:
        products_stmt = products_stmt.where(
            PricingProduct.segment_id.in_(_folhas_da_cerca(leaves_by_id, cerca))
        )
    # As colunas: departamento, sem arquivada, cerca de equipe e catálogo só
    # com a base (`_contas_da_grade`, a mesma régua da conferência).
    accounts = await _contas_da_grade(session, user, rid)
    products = (
        await session.execute(products_stmt.order_by(PricingProduct.sku))
    ).scalars().all()

    # Colunas de catálogo: a base de cada uma (números + integração) e os
    # anúncios de catálogo dessas integrações, carregados UMA vez para a grade
    # inteira (o resolvedor roda em memória por célula).
    contas_por_id = {a.id: a for a in accounts}
    # Todas as linhas por departamento (não só as da aba): no celular/eletro o
    # anúncio que outra linha tem pelo SKU inteiro é dela (25/11/2026).
    linhas = await linhas_do_departamento(session)
    filhas = [a for a in accounts if a.canal == CANAL_CATALOGO]
    links_catalogo: dict[UUID, list[ProductLink]] = defaultdict(list)
    sku_dos_links: dict[UUID, str] = {}
    integs_catalogo = {
        contas_por_id[f.conta_base_id].integration_id
        for f in filhas
        if contas_por_id[f.conta_base_id].integration_id is not None
    }
    # Colunas de Kit em que a D3 vale (a conta tem a coluna Catálogo ligada):
    # a célula cujo único anúncio que casa é de catálogo diz "só catálogo".
    kits_ml = [
        a
        for a in accounts
        if a.canal != CANAL_CATALOGO
        and a.platform == PricingPlatform.ML
        and a.integration_id is not None
    ]
    com_catalogo = await bases_com_catalogo_ligado(session, [a.id for a in kits_ml])
    kits_d3 = [a for a in kits_ml if kit_pula_catalogo(a.id in com_catalogo)]
    integs_com_links = integs_catalogo | {a.integration_id for a in kits_d3}
    # Integração sem nenhuma marca lida ainda: "sem anúncio" vira "não lida".
    marca_lida = await integracoes_com_marca_lida(session, integs_catalogo)
    if integs_com_links:
        for lk in (
            await session.execute(
                select(ProductLink).where(
                    ProductLink.integration_id.in_(integs_com_links),
                    ProductLink.catalog_listing.is_(True),
                )
            )
        ).scalars().all():
            links_catalogo[lk.integration_id].append(lk)
        ids_produtos = {lk.product_id for lks in links_catalogo.values() for lk in lks}
        if ids_produtos:
            sku_dos_links = {
                pid: sku
                for pid, sku in (
                    await session.execute(
                        select(Product.id, Product.sku).where(Product.id.in_(ids_produtos))
                    )
                ).all()
                if sku
            }

    def _dept_da_conta(acc: PricingAccount) -> str | None:
        return roots_by_id.get(acc.segment_id) or (leaves_by_id.get(acc.segment_id) or (None,))[0]

    overrides = (
        await session.execute(
            select(PricingOverride).where(user_scope(PricingOverride, user))
        )
    ).scalars().all()
    by_pair = {(o.pricing_product_id, o.pricing_account_id): o for o in overrides}

    # cell_status reflects only what's stored in pricing_overrides. NA/SV are
    # user-set flags persisted after a failed push (SSH semantics); the grid
    # never infers them. Cells without a calculable price render as "—" in
    # the UI via the cellLabel fallback, not as NA.
    # 1ª passada: preço de cada célula e, nas colunas de catálogo, os anúncios.
    outcomes: dict[tuple[UUID, UUID], CalcOutcome] = {}
    resolucoes: dict[tuple[UUID, UUID], Resolucao] = {}
    # coluna de catálogo → {linha: resolução} das linhas que mandam preço
    # (do departamento da coluna): duas delas no mesmo anúncio = disputa.
    disputa: dict[UUID, dict[UUID, Resolucao]] = defaultdict(dict)
    # M-864 (14/12/2026): a linha SUCATA não tem preço em conta nenhuma.
    sucatas = await linhas_sucata(session, products)
    for prod in products:
        pair = leaves_by_id.get(prod.segment_id)
        prod_type = pair[1] if pair else None
        for acc in accounts:
            ovr = by_pair.get((prod.id, acc.id))
            base = contas_por_id.get(acc.conta_base_id) if acc.canal == CANAL_CATALOGO else None
            outcome = calculate(
                acc, prod, ovr, prod_type, conta_base=base, sucata=prod.id in sucatas
            )
            outcomes[(prod.id, acc.id)] = outcome
            if acc.canal != CANAL_CATALOGO:
                continue
            integ_id = base.integration_id if base is not None else None
            dept_conta = _dept_da_conta(acc)
            resolucao = resolver_anuncios(
                links_catalogo.get(integ_id, ()) if integ_id else (),
                sku_dos_links,
                pricing_sku=prod.sku,
                dept=dept_conta,
                plataforma="ml",
                canal=CANAL_CATALOGO,
                listing_type_conta=acc.listing_type,
                skus_outras_linhas=linhas.outras(dept_conta, prod.id),
            )
            resolucoes[(prod.id, acc.id)] = resolucao
            if celula_manda_preco(outcome, ovr) and (pair[0] if pair else None) == dept_conta:
                disputa[acc.id][prod.id] = resolucao
    skus_das_linhas = {prod.id: prod.sku or "?" for prod in products}
    for por_linha in disputa.values():
        separar_anuncios_disputados(por_linha, skus_das_linhas)
    # M-329 (03/12/2026): o estoque do produto dos anúncios de catálogo
    # pausados — UMA leitura para a grade inteira, depois das disputas.
    estoques_pausados = await _estoques_dos_pausados(session, list(resolucoes.values()))

    so_catalogo = await _celulas_kit_so_catalogo(
        session, products, kits_d3, links_catalogo, sku_dos_links, _dept_da_conta, linhas
    )

    cells: list[PricingGridCell] = []
    for prod in products:
        for acc in accounts:
            ovr = by_pair.get((prod.id, acc.id))
            outcome = outcomes[(prod.id, acc.id)]
            catalogo = so_catalogo.get((prod.id, acc.id))
            if acc.canal == CANAL_CATALOGO:
                base = contas_por_id.get(acc.conta_base_id)
                catalogo = info_celula_catalogo(
                    resolucoes[(prod.id, acc.id)],
                    sem_preco=outcome.price is None and outcome.detail == "sem_preco_catalogo",
                    sem_integracao=base is None or base.integration_id is None,
                    marca_nao_lida=(
                        base is not None
                        and base.integration_id is not None
                        and base.integration_id not in marca_lida
                    ),
                    estoques=estoques_pausados,
                    sku_por_produto=sku_dos_links,
                )
            if outcome.source == FONTE_SUCATA and catalogo is not None:
                # M-864: a linha SUCATA nunca envia; a dica não pode dizer "Envia para …" nem "o
                # preço vai pela coluna Catálogo". O bloqueio e os anúncios (o cartão) não mudam.
                if catalogo["bloqueio"] in (None, BLOQUEIO_SO_CATALOGO):
                    catalogo = {**catalogo, "texto": TEXTO_SUCATA}
            cells.append(
                PricingGridCell(
                    pricing_account_id=acc.id,
                    pricing_product_id=prod.id,
                    price=outcome.price,
                    source=outcome.source,
                    # M-864: a linha SUCATA não cobra preço — o NA, o erro de envio e o "sem
                    # anúncio" gravados de antes não saem (a tela mostra "—" e o cartão segue os
                    # blocos `salvado` e `catalogo`).
                    cell_status=(
                        ovr.cell_status.value
                        if ovr and outcome.source != FONTE_SUCATA
                        else "auto"
                    ),
                    has_override=ovr is not None,
                    cell_color=(ovr.cell_color if ovr else None),
                    catalogo=catalogo,
                )
            )

    names_by_id = await _segment_names_by_id(session)
    # M-195 (30/11/2026): a coluna Condição — a do Produtos 2 para cada código
    # da linha, lida UMA vez para a grade (o leitor de sempre, só as peças da
    # tela) — e a lista do tipo Condição, para o filtro do Layout.
    pecas = pecas_da_grade([p.sku for p in products])
    leitor = await carregar_leitor(session, pecas)
    condicoes_cadastradas = await nomes_das_condicoes(session)
    # M-586 (07/12/2026): a célula de linha Salvado × conta de Kit com a caixinha Salvado
    # marcada diz os anúncios vivos dela, mesmo sem preço (`_celulas_salvado`).
    salvado = await _celulas_salvado(
        session, products, accounts, leitor, _dept_da_conta, linhas, com_catalogo
    )
    for cell in cells if salvado else ():
        cell.salvado = salvado.get((cell.pricing_product_id, cell.pricing_account_id))
    # M-288 (02/12/2026): Produto modelo, Condição de venda (só ADM) e as listas
    # de Cadastros do centro do departamento — até 4 consultas para a grade
    # inteira, cada uma num savepoint (services/pricing/cadastro_linha). ADM =
    # a mesma checagem da M-10 (o kit da conta): os outros não leem a Condição
    # de venda nem os kits. As tags são as que o leitor da Condição já leu.
    admin = _e_admin(user)
    cadastro = await carregar_cadastro(
        session, pecas, tags=leitor.tags, raiz_id=rid, admin=admin
    )
    # M-528 (06/12/2026): Código, Dimensões reais, Certificado, Garantia, Centro de custo e
    # Categoria — 1 leitura do ERP e até 5 consultas para a grade inteira, cada uma protegida
    # (services/pricing/colunas_cadastro), com as tags que o leitor da Condição já leu.
    colunas = await carregar_colunas(session, pecas, tags=leitor.tags)

    def _raiz(segment_id: UUID) -> UUID | None:
        if segment_id in roots_by_id:
            return segment_id
        folha = leaves_by_id.get(segment_id)
        return root_id_by_slug.get(folha[0]) if folha else None

    # Sem `equipes` aqui: só a aba Contas (/accounts) mostra a coluna, e a
    # grade é carregada a toda hora (03/11/2026).
    return PricingGridOut(
        accounts=_accounts_out(accounts, roots_by_id, names_by_id, admin=admin),
        products=[
            _produto_da_grade(
                p, leaves_by_id, leitor, cadastro, names_by_id, colunas, _raiz(p.segment_id)
            )
            for p in products
        ],
        cells=cells,
        condicoes_cadastradas=condicoes_cadastradas,
        modelos_cadastrados=list(cadastro.modelos_cadastrados),
        kits_cadastrados=list(cadastro.kits_cadastrados),
        categorias_venda_cadastradas=list(cadastro.categorias_venda_cadastradas),
        cadastro_erp_lido=colunas.erp_lido,
    )


async def _celulas_salvado(
    session: AsyncSession,
    products,
    accounts: list[PricingAccount],
    leitor,
    dept_da_conta,
    linhas: LinhasDoDepartamento,
    com_catalogo: set[UUID],
) -> dict[tuple[UUID, UUID], PricingGridSalvado]:
    """M-586 (07/12/2026): {(linha, conta): bloco} das linhas Salvado (`linha_salvado`: todos
    os códigos com a Condição Salvado) nas contas de Kit com a caixinha Salvado marcada e com
    integração — com preço ou sem. O bloco lista os vínculos VIVOS (o morto não conta) que casam
    com a linha pela régua da Conferência e do envio (`resolver_anuncios`, canal Kit, com a D3 no
    ML de catálogo ligado; o anúncio que só casa pelo catálogo também conta). Lista vazia = sem
    anúncio nesta conta. A situação (`status`) é a do vínculo (o ML grava) ou, sem ela (a Shopee
    não grava no vínculo), a última que o Flex leu (`_status_do_flex`): é assim que o anúncio
    pausado da Shopee numa linha sem preço vira "Nenhum anúncio à venda" (sem a leitura do Flex:
    null, como antes — não acende). ML pausado leva o estoque do produto (como o M-329), para o
    "só sem estoque" não acender; Shopee não (a Conferência da Shopee também não diz "sem
    estoque"). A coluna de catálogo não entra: ela já tem o bloco `catalogo`.

    Sem conta marcada ou sem linha Salvado: nada (nem consulta). Lê os vínculos das integrações
    marcadas de uma vez, num savepoint. Erro: {} — a grade responde, e a tela não acende o
    "Salvado sem anúncio" por falta do bloco."""
    marcadas = [
        a
        for a in accounts
        if a.canal != CANAL_CATALOGO and a.exige_anuncio_salvado and a.integration_id is not None
    ]
    if not marcadas:
        return {}
    salvado = [p for p in products if linha_salvado(condicao_da_linha(leitor, p.sku).codigos)]
    if not salvado:
        return {}
    try:
        from app.services.pricing import conferencia  # tardio: módulo pesado

        async with session.begin_nested():
            integs = {a.integration_id for a in marcadas}
            plataformas = {
                i: getattr(p, "value", p)
                for i, p in (
                    await session.execute(
                        select(Integration.id, Integration.platform).where(
                            Integration.id.in_(integs)
                        )
                    )
                ).all()
            }
            vinculos = await conferencia._carregar_vinculos(session, plataformas)
            achados: dict[tuple[UUID, UUID], list[ProductLink]] = {}
            for acc in marcadas:
                plataforma = plataformas.get(acc.integration_id)
                if plataforma is None:
                    continue
                fonte = vinculos[acc.integration_id]
                dept = dept_da_conta(acc)
                pula = plataforma == "ml" and kit_pula_catalogo(acc.id in com_catalogo)
                for prod in salvado:
                    res = resolver_anuncios(
                        fonte.da_linha(prod),
                        fonte.sku_por_produto,
                        pricing_sku=prod.sku,
                        dept=dept,
                        plataforma=plataforma,
                        canal=CANAL_KIT,
                        listing_type_conta=acc.listing_type,
                        pula_catalogo=pula,
                        skus_outras_linhas=linhas.outras(dept, prod.id),
                    )
                    achados[(prod.id, acc.id)] = [
                        lk
                        for lk in dict.fromkeys([*res.links, *res.so_catalogo])
                        if not conferencia._vinculo_morto(lk.morto_desde, lk.morto_motivo)
                    ]
            # A situação do anúncio: a do vínculo (o ML grava); sem ela (a Shopee não grava no
            # vínculo), a última que o Flex leu da conta + anúncio (flex_anuncio_estado).
            todos = [lk for vivos in achados.values() for lk in vivos]
            do_flex = await _status_do_flex(
                session,
                {
                    (lk.integration_id, str(lk.external_id))
                    for lk in todos
                    if not (lk.anuncio_status or "").strip()
                },
            )
            status_de = {
                lk.id: (lk.anuncio_status or "").strip()
                or do_flex.get((lk.integration_id, str(lk.external_id)))
                for lk in todos
            }
            pausados = {
                lk.id
                for lk in todos
                if getattr(lk.platform, "value", lk.platform) == "ml"
                and (status_de[lk.id] or "").lower() == "paused"
            }
            estoques = (
                await conferencia._estoques_dos_vinculos(session, pausados) if pausados else {}
            )
    except Exception as e:  # noqa: BLE001 — sem o bloco, a grade responde
        logger.warning("grid_salvado_falhou", erro=str(e)[:200])
        return {}
    return {
        chave: PricingGridSalvado(
            anuncios=[
                PricingGridSalvadoAnuncio(
                    external_id=lk.external_id,
                    variation_id=lk.variation_id,
                    status=status_de.get(lk.id) or None,
                    estoque_produto=estoques.get(lk.id),
                )
                for lk in vivos
            ]
        )
        for chave, vivos in achados.items()
    }


async def _status_do_flex(
    session: AsyncSession, chaves: set[tuple[UUID, str]]
) -> dict[tuple[UUID, str], str]:
    """M-586: {(integração, anúncio): situação} que o Flex leu por último (`status_anuncio` de
    flex_anuncio_estado: active, paused, closed…, os nomes do vínculo do ML). Só as chaves
    pedidas que têm leitura; nenhuma consulta sem chave."""
    if not chaves:
        return {}
    linhas = (
        await session.execute(
            select(
                FlexAnuncioEstado.integration_id,
                FlexAnuncioEstado.external_id,
                FlexAnuncioEstado.status_anuncio,
            ).where(
                FlexAnuncioEstado.integration_id.in_({i for i, _ in chaves}),
                FlexAnuncioEstado.external_id.in_({e for _, e in chaves}),
                FlexAnuncioEstado.status_anuncio.is_not(None),
            )
        )
    ).all()
    return {
        (i, e): st.strip().lower() for i, e, st in linhas if (i, e) in chaves and (st or "").strip()
    }


async def _estoques_dos_pausados(
    session: AsyncSession, resolucoes: list[Resolucao]
) -> dict[UUID, int]:
    """M-329: {vínculo: estoque do produto} dos anúncios de catálogo
    bloqueados 'pausado' com status 'paused', pela conta da conferência
    (`conferencia._estoques_dos_vinculos`: products.stock ou, se maior, os
    lotes de venda somados; vínculo morto ou produto inativo ficam de fora).
    No máximo 2 SELECT, num savepoint; sem anúncio desses, nada (nem o
    savepoint). Erro: {} — a grade responde com o estoque null."""
    ids = {lk.id for res in resolucoes for lk in pausados_para_estoque(res) if lk.id is not None}
    if not ids:
        return {}
    try:
        from app.services.pricing import conferencia  # tardio: módulo pesado

        async with session.begin_nested():
            return await conferencia._estoques_dos_vinculos(session, ids)
    except Exception as e:  # noqa: BLE001 — sem o número, a grade responde
        logger.warning("grid_estoque_produto_falhou", erro=str(e)[:200])
        return {}


def _produto_da_grade(
    row: PricingProduct,
    leaves_by_id: dict[UUID, tuple[str, int]],
    leitor: LeitorProduto,
    cadastro: LeitorCadastro,
    names_by_id: dict[UUID, str],
    colunas: LeitorColunas,
    raiz_id: UUID | None,
) -> PricingGridProductOut:
    """A linha da grade: a mesma do /products + a Condição (M-195) + Produto
    modelo, Categoria de venda e Condição de venda (M-288, 02/12/2026) + Código,
    Dimensões reais, Certificado, Garantia, Centro de custo e Categoria (M-528) + Cor (M-547)."""
    cond = condicao_da_linha(leitor, row.sku)
    cor = cor_da_linha(leitor, row.sku)
    cad = cadastro.linha(row.sku)
    col = colunas.linha(
        row.sku,
        raiz_id=raiz_id,
        certificacao_id=row.certificacao_id,
        modelo_linha=row.model,
        garantia_linha=row.garantia_meses,
    )
    return PricingGridProductOut(
        **_product_out(row, leaves_by_id).model_dump(),
        condicao_nomes=list(cond.nomes),
        condicao_codigos=[CondicaoDoCodigoOut(codigo=c, nomes=list(n)) for c, n in cond.codigos],
        modelo_nomes=list(cad.modelo_nomes),
        modelo_codigos=[ModeloDoCodigoOut(codigo=c, nomes=list(n)) for c, n in cad.modelo_codigos],
        categoria_venda=categoria_da_linha(row.segment_id, leaves_by_id, names_by_id),
        condicao_venda_resumos=list(cad.condicao_venda_resumos),
        condicao_venda_codigos=[
            CondicaoVendaDoCodigoOut(codigo=c, resumo=r) for c, r in cad.condicao_venda_codigos
        ],
        condicao_venda_piso=cad.condicao_venda_piso,
        **col.como_dict(),
        cores=list(cor.cores),
        cores_por_codigo=dict(cor.por_codigo),
    )


async def _celulas_kit_so_catalogo(
    session: AsyncSession,
    products,
    kits_d3: list[PricingAccount],
    links_catalogo: dict[UUID, list[ProductLink]],
    sku_dos_links: dict[UUID, str],
    dept_da_conta,
    linhas_dept: LinhasDoDepartamento | None = None,
) -> dict[tuple[UUID, UUID], dict]:
    """{(linha, conta de Kit): campo `catalogo`} das células de Kit (D3
    valendo) cujo único anúncio que casa é de catálogo — o mesmo resolvedor
    do envio, que nelas responde 'bloqueado' (so_catalogo) e não 'no_link'.

    Em lote: primeiro só com os anúncios de catálogo (poucos) acha as
    candidatas; depois, numa consulta por integração, os vínculos comuns
    das linhas candidatas (SKU começando pelo código base) decidem."""
    candidatas: list[tuple[PricingProduct, PricingAccount]] = []
    for acc in kits_d3:
        cats = links_catalogo.get(acc.integration_id) or []
        if not cats:
            continue
        for prod in products:
            pre = resolver_anuncios(
                cats,
                sku_dos_links,
                pricing_sku=prod.sku,
                dept=dept_da_conta(acc),
                plataforma="ml",
                canal=CANAL_KIT,
                listing_type_conta=acc.listing_type,
                pula_catalogo=True,
                skus_outras_linhas=(
                    linhas_dept.outras(dept_da_conta(acc), prod.id) if linhas_dept else ()
                ),
            )
            if pre.so_catalogo:
                candidatas.append((prod, acc))
    if not candidatas:
        return {}

    bases_por_integ: dict[UUID, set[str]] = defaultdict(set)
    for prod, acc in candidatas:
        bases_por_integ[acc.integration_id] |= {
            v.split(".", 1)[0].lower() for v in variants_of(prod.sku)
        }
    links_por_integ: dict[UUID, list[ProductLink]] = {}
    skus: dict[UUID, str] = dict(sku_dos_links)
    for integ_id, bases in bases_por_integ.items():
        linhas = (
            await session.execute(
                select(ProductLink, Product.sku)
                .join(Product, Product.id == ProductLink.product_id)
                .where(
                    ProductLink.integration_id == integ_id,
                    or_(
                        *[
                            func.lower(Product.sku).like(_like_prefixo(b), escape="\\")
                            for b in sorted(bases)
                        ]
                    ),
                )
            )
        ).all()
        links_por_integ[integ_id] = [lk for lk, _sku in linhas]
        skus.update({lk.product_id: sku for lk, sku in linhas if sku})

    out: dict[tuple[UUID, UUID], dict] = {}
    for prod, acc in candidatas:
        res = resolver_anuncios(
            links_por_integ.get(acc.integration_id, ()),
            skus,
            pricing_sku=prod.sku,
            dept=dept_da_conta(acc),
            plataforma="ml",
            canal=CANAL_KIT,
            listing_type_conta=acc.listing_type,
            pula_catalogo=True,
            skus_outras_linhas=(
                linhas_dept.outras(dept_da_conta(acc), prod.id) if linhas_dept else ()
            ),
        )
        info = info_celula_kit_so_catalogo(res)
        if info is not None:
            out[(prod.id, acc.id)] = info
    return out


# =============================================================================
# Bulk push job (9c) — Arq
# =============================================================================

@router.post(
    "/push-batch",
    response_model=JobCreatedOut,
    status_code=status.HTTP_201_CREATED,
)
async def enqueue_push_batch(
    body: PricingPushBatchIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[
        User, Depends(require_permission("tabela_precos", "edit"))
    ],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> JobCreatedOut:
    """O relatório do lote vai ao sino dos administradores (M-20, 23/11/2026);
    o antigo `?notify_telegram=` é ignorado."""
    if not body.items:
        raise HTTPException(400, detail={"code": "empty_batch"})

    items = [
        {
            "pricing_account_id": str(it.pricing_account_id),
            "pricing_product_id": str(it.pricing_product_id),
        }
        for it in body.items
    ]
    job = BackgroundJob(
        type=BackgroundJobType.PUSH_PRICES_BATCH,
        status=BackgroundJobStatus.PENDING,
        created_by=user.id,
        payload={
            "count": len(items),
            "idempotency_prefix": idempotency_key,
        },
        total=len(items),
    )
    session.add(job)
    await session.flush()

    pool = await get_arq_pool()
    arq = await pool.enqueue_job(
        "push_prices_batch_run",
        str(job.id),
        str(user.id),
        items,
        idempotency_key,
    )
    if arq is not None:
        job.arq_job_id = arq.job_id
    await session.commit()
    return JobCreatedOut(job_id=job.id)


# =============================================================================
# Stock + sales maps (used by the grid Bling/7d/30d columns)
# =============================================================================


@router.get("/stock-map")
async def get_stock_map(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("tabela_precos", "view"))],
    department: Annotated[str | None, Query()] = None,
    detalhe: Annotated[bool, Query()] = False,
) -> dict[str, int] | dict[str, dict]:
    """Returns {pricing_product_id: estoque da linha}.

    Regra em services/pricing/estoque_linha.py (02/11/2026, "soma de todos
    os depósitos"): no celular cada peça da linha soma os lotes (ci, pi, ra,
    sa, sp, cd) — antes era UM lote só, o SKU mais curto; mala, eletro e
    catálogo usam o SKU exato. Só produto ativo; peça sem SKU conta 0.

    `?detalhe=1` → {id: {"total": int, "partes": [{"sku", "estoque", "peca"},
    ...], "conjunto": bool}}: os SKUs que formam o número (balão da célula),
    cada um com a peça da linha a que pertence (celular: a base, dg002; mala
    e eletro: o SKU, b005.20) para a Reposição cor a cor. `conjunto` = todas
    as partes são composição do Bling (conjunto de mala, kit com '+'): a
    compra é pelos tamanhos avulsos e a tela mostra "—" na Reposição.
    """
    from app.services.pricing.audit import _dept_value, _load_segment_roots
    from app.services.pricing.estoque_linha import (
        carregar_indice,
        linha_de_conjunto,
        partes_da_linha,
        total_das_partes,
    )

    _, leaves_by_id, root_id_by_slug = await _segment_index(session)
    stmt = select(PricingProduct).where(user_scope(PricingProduct, user))
    if department:
        if root_id_by_slug.get(department) is None:
            raise HTTPException(400, detail={"code": "invalid_department"})
        # M-982: departamento de fora dos centros de custo da pessoa, 403 (como o /grid); sem
        # ?department=, o user_scope acima já deixa só as linhas dos centros dela.
        await centro_custo_acesso.exigir_departamento(session, user, department)
        leaf_ids = [lid for lid, (rs, _pt) in leaves_by_id.items() if rs == department]
        stmt = stmt.where(PricingProduct.segment_id.in_(leaf_ids))
    pricing_rows = (await session.execute(stmt)).scalars().all()
    if not pricing_rows:
        logger.info(
            "pricing.stock_map.empty",
            user_id=str(user.id),
            department=department,
            reason="no_pricing_products",
        )
        return {}

    indice = await carregar_indice(session, user_scope(Product, user))
    segment_roots = await _load_segment_roots(session)

    out: dict[str, int] = {}
    detalhado: dict[str, dict] = {}
    matched_pids = 0
    matched_skus = 0
    for pp in pricing_rows:
        partes = partes_da_linha(indice, pp.sku, _dept_value(pp, segment_roots))
        total = total_das_partes(partes)
        out[str(pp.id)] = total
        if detalhe:
            detalhado[str(pp.id)] = {
                "total": total,
                "partes": [parte.como_dict() for parte in partes],
                "conjunto": linha_de_conjunto(partes),
            }
        if partes:
            matched_pids += 1
            matched_skus += len(partes)

    logger.info(
        "pricing.stock_map",
        user_id=str(user.id),
        department=department,
        pricing_products=len(pricing_rows),
        product_skus=len(indice.exato),
        celular_bases=len(indice.lotes),
        matched_pricing_products=matched_pids,
        matched_skus=matched_skus,
    )
    return detalhado if detalhe else out


@router.get("/estoque-vendas")
async def get_estoque_vendas(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("tabela_precos", "view"))],
    department: Annotated[str | None, Query()] = None,
) -> dict[str, dict]:
    """M-548 (dono, 06/12/2026): a coluna Estoque da tela Vendas com o Disponível do Estoque ›
    Produtos (regras em services/pricing/estoque_vendas.py).

    {pricing_product_id: {"total": número ou null, "partes": [{"sku", "estoque", "peca"}, ...],
    "conjunto": bool}} — o formato do /stock-map?detalhe=1; `total` null = algum saldo que o
    ERP não sabe (a tela mostra "—"). Uma leitura do ERP para a aba inteira. ERP sem resposta:
    503 `estoque_indisponivel` (nunca um número velho). O /stock-map continua lendo
    products.stock para quem ainda o chama."""
    from app.services.estoque_movimentacao import ErpForaError
    from app.services.pricing import estoque_vendas
    from app.services.sku_tag_envio import tags_de_envio

    _, leaves_by_id, root_id_by_slug = await _segment_index(session)
    stmt = select(PricingProduct).where(user_scope(PricingProduct, user))
    if department:
        if root_id_by_slug.get(department) is None:
            raise HTTPException(400, detail={"code": "invalid_department"})
        # M-982: departamento de fora dos centros de custo da pessoa, 403 (como o /grid); sem
        # ?department=, o user_scope acima já deixa só as linhas dos centros dela.
        await centro_custo_acesso.exigir_departamento(session, user, department)
        leaf_ids = [lid for lid, (rs, _pt) in leaves_by_id.items() if rs == department]
        stmt = stmt.where(PricingProduct.segment_id.in_(leaf_ids))
    pricing_rows = (await session.execute(stmt)).scalars().all()
    if not pricing_rows:
        return {}

    tags = await tags_de_envio(session)
    try:
        indice = await estoque_vendas.ler_indice(tags)
    except ErpForaError:
        logger.warning("pricing.estoque_vendas.erp_fora", department=department)
        raise HTTPException(503, detail={"code": "estoque_indisponivel"}) from None

    out = {str(pp.id): estoque_vendas.estoque_da_linha(indice, pp.sku) for pp in pricing_rows}
    logger.info(
        "pricing.estoque_vendas",
        user_id=str(user.id),
        department=department,
        pricing_products=len(pricing_rows),
        codigos_no_estoque=len(indice.por_codigo),
        com_partes=sum(1 for linha in out.values() if linha["partes"]),
    )
    return out


@router.get("/sales-map")
async def get_sales_map(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("tabela_precos", "view"))],
    department: Annotated[str | None, Query()] = None,
    days: Annotated[int, Query(ge=1, le=365)] = 7,
    detalhe: Annotated[bool, Query()] = False,
) -> dict[str, int] | dict[str, dict]:
    """Returns {pricing_product_id: units_sold_in_last_N_days} from bling_orders.

    bling_orders is single-tenant (no user_scope). O que é venda está em
    services/vendas_periodo.py (02/11/2026): fora cancelado/excluído/devolvido
    e as transferências das lojas internas, e o kit `a+b` conta para cada
    peça. Sales sum every matched product key — see celular base-SKU rule.

    `?detalhe=1` → {id: {"total": int, "pecas": {peça: int}}}: as vendas de
    cada peça da linha (a mesma string de "peca" do /stock-map; sem venda =
    0), para a Reposição cor a cor. O total é o do formato simples, a UNIÃO
    das chaves das peças: fica menor que a soma das peças quando uma venda
    casa com duas (mala: o conjunto b005.12.20 conta em b005.12 e b005.20).
    """
    from app.services.pricing.audit import (
        _dept_value,
        _load_segment_roots,
        build_match_indexes,
        match_one_sku_to_keys,
    )
    from app.services.pricing.estoque_linha import pecas_da_linha
    from app.services.vendas_periodo import vendas_por_chave

    _, leaves_by_id, root_id_by_slug = await _segment_index(session)
    pp_stmt = select(PricingProduct).where(user_scope(PricingProduct, user))
    if department:
        if root_id_by_slug.get(department) is None:
            raise HTTPException(400, detail={"code": "invalid_department"})
        # M-982: departamento de fora dos centros de custo da pessoa, 403 (como o /grid); sem
        # ?department=, o user_scope acima já deixa só as linhas dos centros dela.
        await centro_custo_acesso.exigir_departamento(session, user, department)
        leaf_ids = [lid for lid, (rs, _pt) in leaves_by_id.items() if rs == department]
        pp_stmt = pp_stmt.where(PricingProduct.segment_id.in_(leaf_ids))
    pricing_rows = (await session.execute(pp_stmt)).scalars().all()
    if not pricing_rows:
        logger.info(
            "pricing.sales_map.empty",
            user_id=str(user.id),
            department=department,
            days=days,
            reason="no_pricing_products",
        )
        return {}

    sales_by_key = {
        chave: por_janela[0]
        for chave, por_janela in (await vendas_por_chave(session, [days])).items()
    }
    segment_roots = await _load_segment_roots(session)
    indices = build_match_indexes(sales_by_key.keys())

    def somar(chaves: set[str]) -> int:
        return sum(sales_by_key.get(chave, 0) for chave in chaves)

    out: dict[str, int] = {}
    detalhado: dict[str, dict] = {}
    matched_pids = 0
    for pp in pricing_rows:
        dept = _dept_value(pp, segment_roots)
        # Peça a peça, como match_pricing_to_product_keys faz antes de juntar.
        chaves_por_peca = {
            peca: match_one_sku_to_keys(peca, dept, *indices)
            for peca in pecas_da_linha(pp.sku)
        }
        chaves = set().union(*chaves_por_peca.values())
        total = somar(chaves)
        out[str(pp.id)] = total
        if detalhe:
            detalhado[str(pp.id)] = {
                "total": total,
                "pecas": {peca: somar(ks) for peca, ks in chaves_por_peca.items()},
            }
        if chaves:
            matched_pids += 1

    logger.info(
        "pricing.sales_map",
        user_id=str(user.id),
        department=department,
        days=days,
        pricing_products=len(pricing_rows),
        sales_keys=len(sales_by_key),
        matched_pricing_products=matched_pids,
    )
    return detalhado if detalhe else out


@router.get("/reposicao-config")
async def get_reposicao_config(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("tabela_precos", "view"))],
    department: Annotated[str | None, Query()] = None,
) -> dict[str, str | int | bool | None]:
    """Prazos da coluna Reposição: {"department", "tempo_reposicao",
    "tempo_estoque", "pode_editar"}.

    São os MESMOS da Importação (import_config, por categoria), lidos sem
    criar a linha. Quem grava é o PATCH /api/importacao/config, então
    `pode_editar` segue a edição da Importação (admin ou importacao.edit).
    Departamento sem Importação (catálogo, vazio) → prazos nulos, nada a
    editar.
    """
    from app.models import UserRole
    from app.routers.importacao import prazos_da_categoria

    departamento = (department or "").strip().lower()
    # M-982: os prazos da Compras de outro centro de custo, 403 (como o GET /api/importacao/config).
    await centro_custo_acesso.exigir_departamento(session, user, departamento or None)
    prazos = await prazos_da_categoria(session, departamento)
    if prazos is None:
        return {
            "department": departamento,
            "tempo_reposicao": None,
            "tempo_estoque": None,
            "pode_editar": False,
        }
    permissao = (user.permissions or {}).get("importacao") or {}
    return {
        "department": departamento,
        "tempo_reposicao": prazos["tempo_reposicao"],
        "tempo_estoque": prazos["tempo_estoque"],
        "pode_editar": user.role == UserRole.ADMIN or bool(permissao.get("edit", False)),
    }


# =============================================================================
# Actual marketplace prices — per-account current price for a pricing_product
# =============================================================================

@router.get("/actual-prices/{pricing_product_id}")
async def get_actual_prices(
    pricing_product_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[
        User, Depends(require_permission("tabela_precos", "view"))
    ],
    department: Annotated[str | None, Query()] = None,
) -> dict[str, float | None]:
    """Fetch the *current* listing price from each connected marketplace for
    every pricing_account that could carry this product. Frontend uses the
    response to show "real: R$ XXX" alongside the computed price so the
    seller can spot drift between the table and what's live.

    Phase 1: ML only. Other platforms return null until their `get_price`
    helper lands.

    Os anúncios lidos são os do resolvedor único (`services/pricing/anuncios`)
    — os mesmos que o envio usaria, por canal. Na coluna de catálogo entram
    também os anúncios bloqueados (sincronizado/pausado): o preço vivo deles
    é justamente o que a tela quer mostrar.
    """
    from app.services.marketplaces.factory import client_for

    product = (
        await session.execute(
            select(PricingProduct).where(
                and_(
                    PricingProduct.id == pricing_product_id,
                    user_scope(PricingProduct, user),
                    # M-526 item 5: a linha inativa não casa com anúncio (não lê preço vivo).
                    PricingProduct.is_active.is_(True),
                )
            )
        )
    ).scalar_one_or_none()
    if product is None:
        raise HTTPException(404, detail={"code": "product_not_found"})

    roots_by_id, leaves_by_id, root_id_by_slug = await _segment_index(session)
    rid = None
    if department:
        rid = root_id_by_slug.get(department)
        if rid is None:
            raise HTTPException(400, detail={"code": "invalid_department"})
        # M-982: a linha já é da cerca (user_scope acima, 404); o departamento também (403).
        await centro_custo_acesso.exigir_departamento(session, user, department)
    # As colunas da grade desta pessoa (cerca de equipe; catálogo só com a
    # base): conta de outra equipe não tem o preço vivo lido nem devolvido.
    accounts = await _contas_da_grade(session, user, rid)
    contas_por_id = {a.id: a for a in accounts}
    linhas = await linhas_do_departamento(session)

    result: dict[str, float | None] = {str(acc.id): None for acc in accounts}

    # Produtos candidatos: SKU começando por algum código base da linha. É um
    # superconjunto — quem decide de verdade é o resolvedor.
    bases = {v.split(".", 1)[0].lower() for v in variants_of(product.sku)}
    if not bases:
        return result
    sku_map: dict[UUID, str] = {
        pid: sku
        for pid, sku in (
            await session.execute(
                select(Product.id, Product.sku).where(
                    user_scope(Product, user),
                    or_(
                        *[
                            func.lower(Product.sku).like(_like_prefixo(b), escape="\\")
                            for b in bases
                        ]
                    ),
                )
            )
        ).all()
        if sku
    }
    if not sku_map:
        return result

    def _dept(acc: PricingAccount) -> str | None:
        return roots_by_id.get(acc.segment_id) or (leaves_by_id.get(acc.segment_id) or (None,))[0]

    integration_cache: dict[UUID, Integration | None] = {}
    links_cache: dict[UUID, list[ProductLink]] = {}
    client_cache: dict[UUID, object] = {}
    # D3 só nas contas de Kit com a coluna Catálogo ligada (como no envio).
    com_catalogo = await bases_com_catalogo_ligado(
        session, [a.id for a in accounts if a.canal != CANAL_CATALOGO]
    )

    for acc in accounts:
        dona = contas_por_id.get(acc.conta_base_id) if acc.canal == CANAL_CATALOGO else acc
        if dona is None or dona.integration_id is None:
            continue
        integ_id = dona.integration_id

        if integ_id not in integration_cache:
            integration_cache[integ_id] = (
                await session.execute(
                    select(Integration).where(
                        and_(
                            Integration.id == integ_id,
                            user_scope(Integration, user),
                        )
                    )
                )
            ).scalar_one_or_none()
        integ = integration_cache[integ_id]
        if integ is None:
            continue
        # Only platforms with get_listing_price implemented carry real data;
        # the rest silently leave the cell at null.
        platform_value = integ.platform.value if hasattr(integ.platform, "value") else integ.platform
        if platform_value not in ("ml", "shopee", "amazon", "tiktok"):
            continue

        if integ_id not in links_cache:
            links_cache[integ_id] = list(
                (
                    await session.execute(
                        select(ProductLink).where(
                            ProductLink.integration_id == integ_id,
                            ProductLink.product_id.in_(list(sku_map)),
                        )
                    )
                ).scalars().all()
            )
        resolucao = resolver_anuncios(
            links_cache[integ_id],
            sku_map,
            pricing_sku=product.sku,
            dept=_dept(dona),
            plataforma=platform_value,
            canal=acc.canal or CANAL_KIT,
            listing_type_conta=acc.listing_type,
            pula_catalogo=kit_pula_catalogo(acc.id in com_catalogo),
            skus_outras_linhas=linhas.outras(_dept(dona), product.id),
        )
        links = resolucao.todos
        if not links:
            continue

        if integ_id not in client_cache:
            from app.security.cipher import decrypt_json
            creds = decrypt_json(integ.credentials)
            client_cache[integ_id] = client_for(integ.platform, creds)
        client = client_cache[integ_id]

        # Try each candidate link until one returns a price — protects
        # against single-listing failures (closed/under_review) blanking
        # the whole cell.
        for link in links:
            try:
                price = await client.get_listing_price(link)  # type: ignore[attr-defined]
            except Exception:  # noqa: BLE001
                price = None
            if price is not None:
                result[str(acc.id)] = float(price)
                break

    return result


def _like_prefixo(codigo: str) -> str:
    """Padrão LIKE "começa com" para um código de SKU (escapa % e _)."""
    esc = codigo.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return esc + "%"


# =============================================================================
# SKU Audit (9d): saiu na M-529 (06/12/2026) junto com a caixa de Pendências da sub-aba
# Produtos, a única que lia GET /sku-audit e dispensava/restaurava. A tabela
# audit_dismissed_skus fica no banco (não é apagada). "Sem anúncio" continua no cartão
# vermelho da grade; "Fora da tabela" e "Custo divergente" perderam o sentido com as linhas
# e o kit 1 vindos do cadastro (M-526).
# =============================================================================


# =============================================================================
# Competitor (9d) — ML public search com cache 5min
# =============================================================================

@router.get("/competitor-prices", response_model=list[CompetitorPriceRow])
async def competitor_prices(
    user: Annotated[
        User, Depends(require_permission("tabela_precos", "view"))
    ],
    q: Annotated[str, Query(min_length=1, max_length=200)],
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> list[CompetitorPriceRow]:
    del user  # auth-only dep
    entries = await search_competitors(q, limit=limit)
    return [
        CompetitorPriceRow(
            item_id=e.item_id,
            title=e.title,
            price=e.price,
            currency=e.currency,
            permalink=e.permalink,
            seller_id=e.seller_id,
            condition=e.condition,
            sold_quantity=e.sold_quantity,
            available_quantity=e.available_quantity,
            thumbnail=e.thumbnail,
        )
        for e in entries
    ]


# =============================================================================
# Bling cost sync (9d) — Arq job
# =============================================================================

@router.post(
    "/jobs/sync-bling-costs",
    response_model=JobCreatedOut,
    status_code=status.HTTP_201_CREATED,
)
async def enqueue_sync_bling_costs(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[
        User, Depends(require_permission("tabela_precos_produtos", "edit"))
    ],
) -> JobCreatedOut:
    job = BackgroundJob(
        type=BackgroundJobType.SYNC_BLING_COSTS,
        status=BackgroundJobStatus.PENDING,
        created_by=user.id,
        payload={},
    )
    session.add(job)
    await session.flush()

    pool = await get_arq_pool()
    arq = await pool.enqueue_job(
        "sync_bling_costs_run", str(job.id), str(user.id)
    )
    if arq is not None:
        job.arq_job_id = arq.job_id
    await session.commit()
    return JobCreatedOut(job_id=job.id)


# =============================================================================
# Auto-match (9d) — link pricing_accounts to integrations by platform
# =============================================================================

PRICING_TO_INTEG_PLATFORM = {
    "mercadolivre": IntegrationPlatform.ML,
    "shopee": IntegrationPlatform.SHOPEE,
    "amazon": IntegrationPlatform.AMAZON,
    "tiktok": IntegrationPlatform.TIKTOK,
    "temu": IntegrationPlatform.TEMU,
    "magalu": IntegrationPlatform.MAGALU,
}

# Sufixos de modalidade no nome da conta de preço ("kfa classico", "kfa premium").
_SUFIXOS_MODALIDADE = {"classico", "clássico", "premium"}


def _escolher_integracao(
    nome_conta: str | None,
    integracao_da_loja: UUID | None,
    candidatas: list[Integration],
) -> Integration | None:
    """Qual integração (da mesma plataforma) é a desta conta de preço.

    25/09/2026: o casamento era por PEDAÇO do nome ("kfa" in "kfa2"), e a
    primeira que casasse ganhava — "kfa classico" e "kfa premium" foram ligadas
    à integração da kfa2. Resultado: a conta sumia da Tabela de Preços da
    equipe da KFA (a cerca por equipe olha a integração) e os preços lidos
    eram os dos anúncios da kfa2. Agora, em ordem:
      1. a integração da loja (store_info) à qual a conta já está ligada;
      2. nome exato, sem o sufixo classico/premium;
      3. TODAS as palavras do nome da integração aparecem no nome da conta
         ("kfa" em "kfa amazon"), e só se apontar para UMA integração.
    Sem prova pelo nome não liga — nem quando a plataforma tem uma integração
    só ("poofy" ia parar em "KFA Amazon"; "lucas mei" em "victor mei" pela
    palavra "mei"). Fica sem ligar, para alguém escolher na mão.
    """
    if integracao_da_loja is not None:
        for c in candidatas:
            if c.id == integracao_da_loja:
                return c
    palavras = [w for w in (nome_conta or "").lower().split() if w]
    base = " ".join(w for w in palavras if w not in _SUFIXOS_MODALIDADE)
    exatas = [c for c in candidatas if (c.name or "").strip().lower() == base]
    if len(exatas) == 1:
        return exatas[0]
    if exatas:
        return None
    palavras_base = set(base.split())
    por_nome = [
        c
        for c in candidatas
        if (c.name or "").split() and set((c.name or "").lower().split()) <= palavras_base
    ]
    if len(por_nome) == 1:
        return por_nome[0]
    return None


@router.post("/accounts/auto-match", response_model=AutoMatchResult)
async def auto_match_accounts(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[
        User, Depends(require_permission("tabela_precos_contas", "edit"))
    ],
) -> AutoMatchResult:
    """Tries to fill `pricing_accounts.integration_id` when null by matching
    pricing_account.platform → integration.platform and then the rules of
    `_escolher_integracao` (loja ligada → nome exato → palavra inteira única).
    """
    accounts = (
        await session.execute(
            select(PricingAccount).where(
                and_(
                    user_scope(PricingAccount, user),
                    PricingAccount.integration_id.is_(None),
                    # Coluna de catálogo fica SEM integração de propósito (usa
                    # a da base) — o CHECK do banco recusaria.
                    PricingAccount.canal == CANAL_KIT,
                )
            )
        )
    ).scalars().all()
    # Arquivada fica de fora: ligar nela esconde a conta da Tabela de Preços
    # (_exclude_archived_accounts).
    integrations = (
        await session.execute(
            select(Integration).where(
                and_(user_scope(Integration, user), Integration.archived_at.is_(None))
            )
        )
    ).scalars().all()

    by_platform: dict[IntegrationPlatform, list[Integration]] = {}
    for integ in integrations:
        by_platform.setdefault(integ.platform, []).append(integ)

    loja_ids = {a.store_info_id for a in accounts if a.store_info_id is not None}
    integracao_da_loja: dict[UUID, UUID | None] = {}
    if loja_ids:
        integracao_da_loja = dict(
            (
                await session.execute(
                    select(StoreInfo.id, StoreInfo.integration_id).where(
                        StoreInfo.id.in_(loja_ids)
                    )
                )
            ).all()
        )

    matched: list = []
    skipped = 0
    for acc in accounts:
        plat_val = acc.platform.value if hasattr(acc.platform, "value") else acc.platform
        target_plat = PRICING_TO_INTEG_PLATFORM.get(plat_val)
        if target_plat is None:
            skipped += 1
            continue
        candidates = by_platform.get(target_plat) or []
        if not candidates:
            skipped += 1
            continue
        chosen = _escolher_integracao(
            acc.name,
            integracao_da_loja.get(acc.store_info_id) if acc.store_info_id else None,
            candidates,
        )
        if chosen is None:
            skipped += 1
            continue
        acc.integration_id = chosen.id
        matched.append(acc.id)

    await session.commit()
    return AutoMatchResult(matched=len(matched), skipped=skipped, accounts=matched)


@router.post("/accounts/{account_id}/department", response_model=PricingAccountOut)
async def set_account_department(
    account_id: UUID,
    body: AccountSetDepartmentIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[
        User, Depends(require_permission("tabela_precos_contas", "edit"))
    ],
) -> PricingAccountOut:
    sid = await _resolve_root_segment_id(session, body.department)
    if sid is None:
        raise HTTPException(400, detail={"code": "invalid_department"})
    row = await _conta_da_cerca(session, user, account_id)
    _recusar_edicao_da_filha(row)
    # M-53: o par muda de aba junto.
    irma = await _irma_de(session, row)
    linhas = [row] if irma is None else [row, irma]
    for conta in linhas:
        conta.segment_id = sid
        await _sincronizar_filha(session, conta)
    # M-86: outro centro de custo, outras categorias de venda.
    await recalcular(session, linhas)
    await session.commit()
    await session.refresh(row)
    roots_by_id, _, _ = await _segment_index(session)
    names_by_id = await _segment_names_by_id(session)
    return await _uma_conta_out(
        session, row, roots_by_id, names_by_id, admin=_e_admin(user)
    )


@router.put("/accounts/{account_id}/comissao-ml", response_model=ComissaoMlOut)
async def gravar_comissao_ml(
    account_id: UUID,
    body: ComissaoMlIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("tabela_precos_contas", "edit"))],
) -> ComissaoMlOut:
    """Comissão da conta ML (M-53, 25/11/2026): a do Clássico e a do Premium,
    em fração (0.14 = 14%, como `commission`; null apaga), gravadas nas duas
    linhas do par na mesma transação. O id pode ser de qualquer uma das duas.
    Só o administrador (a comissão é campo só dele, M-10). Conta sem o par →
    400 `sem_par`."""
    if not _e_admin(user):
        raise HTTPException(
            403,
            detail={
                "code": "campos_so_admin",
                "message": "Comissão só o administrador altera",
                "campos": ["commission"],
            },
        )
    row = await _conta_da_cerca(session, user, account_id)
    irma = await _irma_de(session, row)
    por_tipo = {c.listing_type: c for c in (row, irma) if c is not None}
    classico, premium = por_tipo.get(TIPO_ML_CLASSICO), por_tipo.get(TIPO_ML_PREMIUM)
    if classico is None or premium is None:
        raise HTTPException(
            400,
            detail={
                "code": "sem_par",
                "message": "Esta conta não tem o Clássico e o Premium juntos",
            },
        )
    classico.commission = body.classico
    premium.commission = body.premium
    # M-86: a maior das duas entra no Custo total calculado pela Margem mínima
    # (gravado nas duas; não é recusado se ficar abaixo de Afiliado + Desconto
    # + Ads — a tela avisa).
    await recalcular(session, [classico, premium])
    await session.commit()
    await session.refresh(classico)
    await session.refresh(premium)
    logger.info(
        "pricing.comissao_ml",
        par_id=str(classico.par_id),
        classico=str(body.classico),
        premium=str(body.premium),
        user_id=str(user.id),
    )
    roots_by_id, _, _ = await _segment_index(session)
    names_by_id = await _segment_names_by_id(session)
    return ComissaoMlOut(
        classico=await _uma_conta_out(session, classico, roots_by_id, names_by_id, admin=True),
        premium=await _uma_conta_out(session, premium, roots_by_id, names_by_id, admin=True),
    )


@router.post("/accounts/{account_id}/catalogo", response_model=ContaCatalogoOut)
async def definir_catalogo_da_conta(
    account_id: UUID,
    body: ContaCatalogoIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[
        User, Depends(require_permission("tabela_precos_contas", "edit"))
    ],
) -> ContaCatalogoOut:
    """Liga/desliga o Catálogo ML de uma conta ML de kit (decisão D4: por
    conta, na aba Contas; padrão desligado).

    Ligar cria a coluna de catálogo ("filha": canal='catalogo',
    conta_base_id = esta conta, sem integração) com nome, tipo, aba, slots e
    ordem da base; os números vêm da base na hora do cálculo. Desligar apaga a
    filha, os preços fixados nela e as margens próprias dela: religar cria uma
    filha nova, sem margem própria (usa as da base). Idempotente nos dois
    sentidos.

    Mesma cerca de equipe do `/accounts`: conta de outra equipe → 404.

    M-54 (25/11/2026): na conta do par (Clássico + Premium, M-53) liga ou
    desliga nas DUAS linhas, na mesma transação; a resposta é a da linha
    pedida."""
    stmt = select(PricingAccount).where(
        and_(
            PricingAccount.id == account_id,
            user_scope(PricingAccount, user),
        )
    )
    stmt = _team_scope_accounts(stmt, await _escopo_precos(session, user))
    # Dois cliques seguidos não criam duas filhas.
    base = (await session.execute(stmt.with_for_update())).scalar_one_or_none()
    if base is None:
        raise HTTPException(404, detail={"code": "account_not_found"})
    if base.canal != CANAL_KIT or base.platform != PricingPlatform.ML:
        raise HTTPException(
            400,
            detail={
                "code": "conta_nao_ml_kit",
                "message": "O Catálogo ML só liga em conta do Mercado Livre (coluna de kit)",
            },
        )

    bases = [base]
    irma = await _irma_de(session, base)
    if irma is not None:
        bases.append(
            (
                await session.execute(
                    select(PricingAccount).where(PricingAccount.id == irma.id).with_for_update()
                )
            ).scalar_one()
        )
    filhas: dict[UUID, PricingAccount | None] = {}
    for conta in bases:
        filhas[conta.id] = await _ligar_ou_desligar_catalogo(session, user, conta, body.ativo)
    await session.commit()
    filha = filhas[base.id]
    if filha is not None:
        await session.refresh(filha)

    roots_by_id, _, _ = await _segment_index(session)
    names_by_id = await _segment_names_by_id(session)
    equipes = await _equipes_das_contas(session, [base, *([filha] if filha else [])])
    return ContaCatalogoOut(
        ativo=filha is not None,
        conta=_account_out(
            base,
            roots_by_id,
            names_by_id,
            conta_catalogo_id=filha.id if filha else None,
            equipes=equipes.get(base.id),
            admin=_e_admin(user),
        ),
        conta_catalogo=(
            _account_out(
                filha,
                roots_by_id,
                names_by_id,
                base=base,
                equipes=equipes.get(filha.id),
                admin=_e_admin(user),
            )
            if filha
            else None
        ),
    )


# =============================================================================
# Store info (9d) — CRUD com password cifrado
# =============================================================================

async def _compute_store_info_badges(
    session: AsyncSession, user: User, row: StoreInfo
) -> tuple[list[str], bool, bool]:
    """Recompute the (departments, has_pricing, has_integration) triple for a
    single StoreInfo row. Shares type resolution with Lojas/Faturamento so
    PATCH/POST responses don't return stale "Tab.Preço = Não" / "Integração
    = Não" badges when the user edits an unrelated field."""
    classification = (await resolve_store_departments(session, user, [row]))[row.id]
    sname = (row.account_name or "").strip().lower()
    splat = (row.platform or "").strip().lower()

    integ_rows = (
        await session.execute(select(Integration.name, Integration.platform))
    ).all()
    has_integ = False
    if sname:
        for iname, iplat in integ_rows:
            iplat_val = iplat.value if hasattr(iplat, "value") else str(iplat)
            if (iname or "").strip().lower() == sname and iplat_val.lower() == splat:
                has_integ = True
                break

    return classification.departments, classification.has_pricing, has_integ


async def _impressoes_extras(
    session: AsyncSession, store_ids: list[UUID]
) -> dict[UUID, list[UUID]]:
    """Os tipos de Impressão ADICIONAIS de cada conta (migration 0544), na ordem do cadastro."""
    if not store_ids:
        return {}
    linhas = (
        await session.execute(
            select(StoreInfoImpressao.store_info_id, StoreInfoImpressao.nf_impressao_id)
            .join(NfImpressao, NfImpressao.id == StoreInfoImpressao.nf_impressao_id)
            .where(StoreInfoImpressao.store_info_id.in_(store_ids))
            .order_by(NfImpressao.sort_order, NfImpressao.tipo)
        )
    ).all()
    por_conta: dict[UUID, list[UUID]] = {}
    for store_id, impressao_id in linhas:
        por_conta.setdefault(store_id, []).append(impressao_id)
    return por_conta


async def _confere_impressoes(session: AsyncSession, ids: list[UUID]) -> None:
    """Todo tipo adicional pedido tem de existir no cadastro da Impressão."""
    pedidos = set(ids)
    if not pedidos:
        return
    achados = set(
        (
            await session.execute(select(NfImpressao.id).where(NfImpressao.id.in_(pedidos)))
        ).scalars().all()
    )
    if achados != pedidos:
        raise HTTPException(404, detail={"code": "nf_impressao_not_found"})


async def _grava_impressoes_extras(
    session: AsyncSession, row: StoreInfo, ids: list[UUID]
) -> None:
    """Troca os tipos adicionais da conta pelos pedidos. O principal nunca é adicional."""
    await session.execute(
        delete(StoreInfoImpressao).where(StoreInfoImpressao.store_info_id == row.id)
    )
    for impressao_id in dict.fromkeys(ids):
        if impressao_id != row.nf_impressao_id:
            session.add(StoreInfoImpressao(store_info_id=row.id, nf_impressao_id=impressao_id))


def _store_info_out(
    row: StoreInfo,
    departments: list[str] | None = None,
    has_pricing: bool | None = None,
    integration_name_match: bool = False,
    impressoes_extras: list[UUID] | None = None,
    flex_tags: dict[UUID, str] | None = None,
    nomes_bancos: dict[UUID, str] | None = None,
) -> StoreInfoOut:
    out = StoreInfoOut.model_validate(row)
    out.banco_nome = (nomes_bancos or {}).get(row.id)
    if flex_tags is not None:  # None = não lido (ou a tabela ainda não existe): sai sem o campo
        out.flex_tag = flex_tags.get(row.id)
    out.nf_impressao_extra_ids = [
        i for i in (impressoes_extras or []) if i != row.nf_impressao_id
    ]
    out.has_password = bool(row.password_enc)
    out.departments = sorted(set(departments or []) | _manual_store_departments(row))
    # Manual tags classify a store without creating a price table. Only
    # departments derived from pricing accounts contribute to this badge.
    out.has_pricing = bool(has_pricing) if has_pricing is not None else bool(departments)
    # Older store records can still be identified by account name and platform.
    out.has_integration = row.integration_id is not None or integration_name_match
    return out


@router.get("/store-info", response_model=list[StoreInfoOut])
async def list_store_info(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[
        User, Depends(require_permission("lojas_info", "view"))
    ],
    archived: bool = Query(False),
) -> list[StoreInfoOut]:
    # Default view hides archived stores; `?archived=true` shows only the
    # archived ones (the "Arquivadas" tab). archived_at NULL = ativa.
    archived_filter = (
        StoreInfo.archived_at.is_not(None)
        if archived
        else StoreInfo.archived_at.is_(None)
    )
    rows = (
        await session.execute(
            select(StoreInfo)
            .where(user_scope(StoreInfo, user), archived_filter)
            .order_by(StoreInfo.sort_order, StoreInfo.platform)
        )
    ).scalars().all()
    classifications = await resolve_store_departments(session, user, rows)
    extras = await _impressoes_extras(session, [r.id for r in rows])
    flex_tags = await store_info_flex.tags_das_contas(session, [r.id for r in rows])
    nomes_bancos = await bancos.nomes_das_contas(session, [r.id for r in rows])

    # Legacy fallback for stores identified by account name and platform.
    # Both store_info.platform and integrations.platform use short codes (ml,
    # shopee, …) so no alias translation is needed here.
    integ_rows = (
        await session.execute(select(Integration.name, Integration.platform))
    ).all()
    integ_keys: set[tuple[str, str]] = set()
    for iname, iplat in integ_rows:
        iplat_val = iplat.value if hasattr(iplat, "value") else str(iplat)
        if iname:
            integ_keys.add((iname.strip().lower(), iplat_val.lower()))

    # As colunas que os grupos da pessoa desligam em Contas (09/12/2026): o dado nem sai daqui.
    cortados = acesso_colunas.campos_cortados(user, "contas")
    out_list: list[StoreInfoOut] = []
    for r in rows:
        sname = (r.account_name or "").strip().lower()
        splat = (r.platform or "").strip().lower()
        classification = classifications[r.id]
        has_integ = bool(sname and (sname, splat) in integ_keys)
        out_list.append(
            _store_info_out(
                r, classification.departments,
                has_pricing=classification.has_pricing, integration_name_match=has_integ,
                impressoes_extras=extras.get(r.id), flex_tags=flex_tags,
                nomes_bancos=nomes_bancos,
            )
        )
        if cortados:
            acesso_colunas.cortar(out_list[-1], cortados)
    return out_list


@router.get("/store-info-centros", response_model=list[StoreInfoCentroOut])
async def list_store_info_centros(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(require_permission("lojas_info", "view"))],
) -> list[StoreInfoCentroOut]:
    """M-979 (Eduardo 16/12/2026: "troque a coluna tipo em contas por centro de custo"): as opções
    da coluna "Centro de custo" de Cadastros › Contas › Contas.

    Os centros de Cadastros › Centro de custo que têm raiz em Segmentos (os marcados em Vendas), na
    ordem de `centros_custo.listar` (Celular, Eletro, Mala e os novos de A a Z). `slug` é o da raiz,
    o mesmo que já vem em `departments` e que o POST/DELETE `/store-info/{id}/department` grava;
    `nome` é o do centro. Centro sem raiz (Insumos) não vem: não vira coluna na Vendas.

    Pede a mesma permissão do GET /store-info (quem vê a Contas pode não ter `cadastro_produtos`,
    que o GET /api/centros-custo pede). Fica fora de `/store-info/{id}` para não brigar com as
    rotas por id."""
    return [
        StoreInfoCentroOut(slug=raiz.slug, nome=centro.nome)
        for centro, raiz in await centros_svc.listar(session)
        if raiz is not None and raiz.slug
    ]


async def _conferir_equipe_da_conta(session: AsyncSession, data: dict) -> None:
    """M-920: 422 se a equipe pedida não é do cadastro. Confere a que vale, na mesma ordem do
    `alinhar_equipes_da_loja`: o número, se veio; senão o código."""
    if "commercial_team" in data:
        await conferir_equipes(session, numero=data["commercial_team"])
    else:
        await conferir_equipes(session, codigo=data.get("sales_team"))


@router.post(
    "/store-info",
    response_model=StoreInfoOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_store_info(
    body: StoreInfoCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_admin)],
) -> StoreInfoOut:
    data = body.model_dump(exclude={"password"})
    # Equipe 1/2/3 e equipe de vendas 101/102/103 andam juntas (03/11/2026):
    # a que veio no corpo define a outra.
    recebido = {
        k: data[k] for k in ("commercial_team", "sales_team") if k in body.model_fields_set
    }
    await _conferir_equipe_da_conta(session, recebido)
    data.update(alinhar_equipes_da_loja(recebido))
    row = StoreInfo(user_id=user.id, **data)
    if body.password:
        row.password_enc = encrypt(body.password)
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return _store_info_out(
        row, flex_tags=await store_info_flex.tags_das_contas(session, [row.id])
    )


@router.patch("/store-info/{store_info_id}", response_model=StoreInfoOut)
async def patch_store_info(
    store_info_id: UUID,
    body: StoreInfoPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_admin)],
) -> StoreInfoOut:
    row = (
        await session.execute(
            select(StoreInfo).where(
                and_(
                    StoreInfo.id == store_info_id,
                    user_scope(StoreInfo, user),
                )
            ).with_for_update().execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(404, detail={"code": "store_info_not_found"})
    data = body.model_dump(exclude_unset=True)
    await _conferir_equipe_da_conta(session, data)
    # Tipos de Impressão adicionais (migration 0544): ficam em tabela à parte, fora do setattr.
    mexe_extras = "nf_impressao_extra_ids" in data
    extras_pedidos: list[UUID] = data.pop("nf_impressao_extra_ids", None) or []
    await _confere_impressoes(session, extras_pedidos)
    await bancos.conferir_conta(session, row, data)
    # A tag do Flex (M-357, migration 0557): também em tabela à parte, fora do setattr.
    await store_info_flex.aplicar_patch(session, row, data)
    if "platform" in data:
        old_platform = (row.platform or "").strip().lower()
        new_platform = (data["platform"] or "").strip().lower()
        old_pricing = _STORE_TO_PRICING_PLATFORM.get(old_platform, old_platform)
        new_pricing = _STORE_TO_PRICING_PLATFORM.get(new_platform, new_platform)
        if (
            old_pricing != new_pricing
            and {old_platform, new_platform} & {"carrefour", "netshoes"}
        ):
            linked_platforms = (
                await session.execute(
                    select(PricingAccount.platform).where(
                        user_scope(PricingAccount, user),
                        PricingAccount.store_info_id == row.id,
                    )
                )
            ).scalars().all()
            if any(platform.value != new_pricing for platform in linked_platforms):
                raise HTTPException(400, detail={
                    "code": "store_info_platform_has_pricing_accounts",
                    "message": (
                        "Retire os tipos ou desvincule as contas da tela Vendas "
                        "antes de mudar a plataforma desta loja."
                    ),
                })
    if "password" in data:
        pwd = data.pop("password")
        row.password_enc = encrypt(pwd) if pwd else None
    # A "Equipe" da tela de Lojas troca também quem vê a loja (03/11/2026).
    alinhar_equipes_da_loja(data)
    for k, v in data.items():
        setattr(row, k, v)
    if mexe_extras:
        await _grava_impressoes_extras(session, row, extras_pedidos)
    elif row.nf_impressao_id is not None and "nf_impressao_id" in data:
        # O tipo que virou principal deixa de ser adicional.
        await session.execute(
            delete(StoreInfoImpressao).where(
                StoreInfoImpressao.store_info_id == row.id,
                StoreInfoImpressao.nf_impressao_id == row.nf_impressao_id,
            )
        )
    # Types selected while the store was registration-only must remain visible
    # when moving to one of the newly supported pricing platforms. Reuse linked
    # accounts without changing their configured money or external integrations.
    if "platform" in data and (row.platform or "").strip().lower() in {"carrefour", "netshoes"}:
        remaining = set(row.manual_departments or [])
        for slug in sorted(remaining - {"catalogo"}):
            sid = await _resolve_root_segment_id(session, slug)
            if sid is not None:
                await _ensure_store_pricing_account(session, user, row, sid, slug)
                remaining.discard(slug)
        # Pricing becomes the source of truth. A later account deletion must
        # not resurrect a type from a stale manual tag on an ordinary edit.
        row.manual_departments = sorted(remaining) or None
    await session.commit()
    await session.refresh(row)
    # Recompute the Tab.Preço / Integração badges so the response doesn't
    # regress to "Não" after editing an unrelated field (UpseSeller, Duoker,
    # bling_store_id, etc).
    depts, has_pricing, has_integ = await _compute_store_info_badges(
        session, user, row
    )
    return _store_info_out(
        row,
        departments=depts,
        has_pricing=has_pricing,
        integration_name_match=has_integ,
        impressoes_extras=(await _impressoes_extras(session, [row.id])).get(row.id),
        flex_tags=await store_info_flex.tags_das_contas(session, [row.id]),
        nomes_bancos=await bancos.nomes_das_contas(session, [row.id]),
    )


async def _resolve_linked_integration(
    session: AsyncSession, user: User, row: StoreInfo
) -> Integration | None:
    """Encontra a integração vinculada à loja: prefere o FK store_info.
    integration_id; se ausente, casa por (lower(name)==lower(account_name),
    platform) — mesmo pareamento estrito do badge "Integração"."""
    if row.integration_id is not None:
        return (
            await session.execute(
                select(Integration).where(
                    and_(
                        Integration.id == row.integration_id,
                        user_scope(Integration, user),
                    )
                )
            )
        ).scalar_one_or_none()
    sname = (row.account_name or "").strip().lower()
    splat = (row.platform or "").strip().lower()
    if not sname:
        return None
    integs = (
        await session.execute(
            select(Integration).where(user_scope(Integration, user))
        )
    ).scalars().all()
    for integ in integs:
        iplat = integ.platform.value if hasattr(integ.platform, "value") else str(integ.platform)
        if (integ.name or "").strip().lower() == sname and iplat.lower() == splat:
            return integ
    return None


async def _conta_para_arquivar(
    session: AsyncSession, user: User, store_info_id: UUID
) -> StoreInfo:
    """A conta pelo id, dentro do que a pessoa vê; 404 se não existe."""
    row = (
        await session.execute(
            select(StoreInfo).where(
                and_(StoreInfo.id == store_info_id, user_scope(StoreInfo, user))
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(404, detail={"code": "store_info_not_found"})
    return row


async def _arquivar_conta(
    session: AsyncSession, user: User, store_info_id: UUID
) -> StoreInfo:
    """O arquivar de UMA conta (o /archive de hoje e o Arquivar das marcadas, M-568): as mesmas
    conferências, o mesmo efeito e o mesmo registro."""
    from datetime import UTC, datetime

    row = await _conta_para_arquivar(session, user, store_info_id)
    now = datetime.now(UTC)
    row.archived_at = now
    integ = await _resolve_linked_integration(session, user, row)
    if integ is not None:
        integ.archived_at = now
        # Backfill do FK pra desarquivar depois sem depender do name-match.
        if row.integration_id is None:
            row.integration_id = integ.id
    await session.commit()
    await session.refresh(row)
    logger.info(
        "store_info.archived",
        user_id=str(user.id),
        store_info_id=str(store_info_id),
        integration_id=str(integ.id) if integ else None,
    )
    return row


async def _desarquivar_conta(
    session: AsyncSession, user: User, store_info_id: UUID
) -> StoreInfo:
    """O desarquivar de UMA conta (o /unarchive de hoje e o Desarquivar das marcadas, M-568)."""
    row = await _conta_para_arquivar(session, user, store_info_id)
    row.archived_at = None
    integ = await _resolve_linked_integration(session, user, row)
    if integ is not None:
        integ.archived_at = None
    await session.commit()
    await session.refresh(row)
    logger.info(
        "store_info.unarchived",
        user_id=str(user.id),
        store_info_id=str(store_info_id),
        integration_id=str(integ.id) if integ else None,
    )
    return row


@router.post("/store-info/{store_info_id}/archive", response_model=StoreInfoOut)
async def archive_store_info(
    store_info_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_admin)],
) -> StoreInfoOut:
    """Arquiva uma loja suspensa: some de Lojas, da Tabela de Preço e de
    Produtos, e o sync para de empurrar estoque/preço. Propaga o
    `archived_at` pra integração vinculada. Reversível pelo /unarchive."""
    row = await _arquivar_conta(session, user, store_info_id)
    return _store_info_out(row, nomes_bancos=await bancos.nomes_das_contas(session, [row.id]))


@router.post("/store-info/{store_info_id}/unarchive", response_model=StoreInfoOut)
async def unarchive_store_info(
    store_info_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_admin)],
) -> StoreInfoOut:
    """Reativa uma loja arquivada (botão "Ativar"): volta pra Lojas, Tabela de
    Preço e Produtos, e o sync volta a mirá-la. Limpa o `archived_at` da loja
    e da integração vinculada."""
    row = await _desarquivar_conta(session, user, store_info_id)
    depts, has_pricing, has_integ = await _compute_store_info_badges(
        session, user, row
    )
    return _store_info_out(
        row, departments=depts, has_pricing=has_pricing, integration_name_match=has_integ,
        nomes_bancos=await bancos.nomes_das_contas(session, [row.id]),
    )


# ==================================== M-568: as marcadas de Cadastros › Contas
# Harry 06/12/2026, pedido do dono (regra 18, a peça da M-550: services/excluir_varios.py):
# Arquivar, Desarquivar e Excluir das contas marcadas. Cada conta passa pela MESMA função de hoje
# (a do /archive, do /unarchive e do DELETE): a mesma permissão (só administrador), o mesmo escopo
# da pessoa, os mesmos efeitos (a integração vinculada junto, o registro do log) e a mesma recusa
# (a conta que não existe mais). Um commit por conta que passou; a recusada volta inteira e não
# para as outras. O Histórico fica como hoje (o gatilho da tabela marca cada transação da pessoa).
MSG_CONTA_NAO_ENCONTRADA = "Conta não encontrada (já foi excluída?)."


async def _uma_conta_do_lote(fazer, session: AsyncSession, user: User, id_: str) -> None:
    """A ação de hoje numa conta marcada; a recusa de "não existe" com a frase da tela."""
    try:
        await fazer(session, user, id_uuid(id_))
    except HTTPException as e:
        d = e.detail
        codigo = d.get("code") if isinstance(d, dict) else d
        if e.status_code == 404 and codigo in ("store_info_not_found", "Não encontrado."):
            raise HTTPException(
                404, detail={"code": "store_info_not_found", "mensagem": MSG_CONTA_NAO_ENCONTRADA}
            ) from e
        raise


async def _nomes_das_contas(session: AsyncSession, user: User, ids: list[str]) -> dict[str, str]:
    """O "plataforma · conta" de cada id (para o recusado que a tela não conhece)."""
    uuids: list[UUID] = []
    for i in ids:
        try:
            uuids.append(UUID(str(i)))
        except (ValueError, TypeError):
            continue
    if not uuids:
        return {}
    linhas = (
        await session.execute(
            select(StoreInfo.id, StoreInfo.platform, StoreInfo.account_name).where(
                and_(StoreInfo.id.in_(uuids), user_scope(StoreInfo, user))
            )
        )
    ).all()
    return {
        str(i): " · ".join(x for x in (plat, (nome or "").strip()) if x)
        for i, plat, nome in linhas
    }


async def _lote_de_contas(
    body: LoteIn, fazer, chave: str, session: AsyncSession, user: User
) -> dict:
    async def fazer_um(id_: str) -> None:
        await _uma_conta_do_lote(fazer, session, user, id_)

    return await responder_lote(
        body,
        fazer_um=fazer_um,
        nomes=lambda ids: _nomes_das_contas(session, user, ids),
        sessao=session,
        chave=chave,
    )


@router.post("/store-info/arquivar-varios")
async def arquivar_varias_contas(
    body: LoteIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_admin)],
) -> dict:
    """Arquivar as contas marcadas (cada uma como o /archive de hoje)."""
    return await _lote_de_contas(body, _arquivar_conta, "arquivados", session, user)


@router.post("/store-info/desarquivar-varios")
async def desarquivar_varias_contas(
    body: LoteIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_admin)],
) -> dict:
    """Desarquivar as contas marcadas (cada uma como o /unarchive de hoje)."""
    return await _lote_de_contas(body, _desarquivar_conta, "desarquivados", session, user)


@router.post("/store-info/excluir-varios")
async def excluir_varias_contas(
    body: LoteIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_admin)],
) -> dict:
    """Excluir as contas marcadas (cada uma como o DELETE de hoje)."""
    return await _lote_de_contas(body, _excluir_conta, "excluidos", session, user)


@router.get("/store-info/{store_info_id}/password")
async def reveal_store_info_password(
    store_info_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[
        User, Depends(require_permission("lojas_info", "view"))
    ],
) -> dict[str, str]:
    row = (
        await session.execute(
            select(StoreInfo).where(
                and_(
                    StoreInfo.id == store_info_id,
                    user_scope(StoreInfo, user),
                )
            )
        )
    ).scalar_one_or_none()
    # A coluna Senha desligada pelos grupos da pessoa (09/12/2026): a senha não é revelada.
    if "password" in acesso_colunas.ocultas(user, "contas"):
        raise HTTPException(
            403,
            detail={
                "code": "coluna_fechada",
                "message": "A coluna Senha não está liberada para o seu grupo.",
            },
        )
    if row is None:
        raise HTTPException(404, detail={"code": "store_info_not_found"})
    if not row.password_enc:
        raise HTTPException(404, detail={"code": "no_password"})
    logger.info(
        "store_info.password_revealed",
        user_id=str(user.id),
        store_info_id=str(store_info_id),
    )
    return {"password": decrypt(row.password_enc)}


@router.post(
    "/store-info/{store_info_id}/department",
    response_model=PricingAccountOut | StoreInfoOut,
)
async def set_store_info_department(
    store_info_id: UUID,
    body: AccountSetDepartmentIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_admin)],
) -> PricingAccountOut | StoreInfoOut:
    """Bind a department to a store_info. Registration-only platforms retain
    the type on the store, independently of pricing. Existing pricing flow:
      1. Map StoreInfo.platform (short code "ml", "shein", …) into a
         PricingPlatform value via `_STORE_TO_PRICING_PLATFORM`. Direct
         `PricingPlatform(info.platform)` would crash on "ml"/"shein" because
         the enum values are "mercadolivre"/"shopee".
      2. If an account is already linked for (store_info, root_segment), reuse it.
      3. Otherwise try to LINK an existing-but-unlinked account by name
         match (exact or name-prefix), instead of always creating a duplicate.
      4. Only as a last resort, create a fresh account with sort_order placed
         AFTER existing accounts for the same (platform, segment).

    'catalogo' é recusado (06/10/2026): o Catálogo ML deixou de ser um tipo de
    loja e virou coluna de catálogo das contas ML de kit (aba Contas). Tirar
    o tipo antigo continua pelo DELETE.
    """
    if (body.department or "").strip().lower() == "catalogo":
        raise HTTPException(
            400,
            detail={
                "code": "departamento_invalido",
                "message": (
                    "Catálogo não é mais tipo de loja: ligue o Catálogo ML na conta de "
                    "kit, em Vendas › Contas"
                ),
            },
        )
    sid = await _resolve_root_segment_id(session, body.department)
    if sid is None:
        raise HTTPException(400, detail={"code": "invalid_department"})

    info = (
        await session.execute(
            select(StoreInfo).where(
                and_(
                    StoreInfo.id == store_info_id,
                    user_scope(StoreInfo, user),
                )
            ).with_for_update().execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if info is None:
        raise HTTPException(404, detail={"code": "store_info_not_found"})

    raw_platform = (info.platform or "").strip().lower()
    if raw_platform in _MANUAL_DEPARTMENT_PLATFORMS:
        info.manual_departments = sorted(
            set(info.manual_departments or []) | {body.department}
        )
        await session.commit()
        await session.refresh(info)
        depts, has_pricing, has_integ = await _compute_store_info_badges(session, user, info)
        return _store_info_out(
            info, departments=depts, has_pricing=has_pricing, integration_name_match=has_integ,
            nomes_bancos=await bancos.nomes_das_contas(session, [info.id]),
        )
    row = await _ensure_store_pricing_account(session, user, info, sid, body.department)
    await session.commit()
    await session.refresh(row)
    roots_by_id, _, _ = await _segment_index(session)
    names_by_id = await _segment_names_by_id(session)
    return await _uma_conta_out(
        session, row, roots_by_id, names_by_id, admin=_e_admin(user)
    )


async def _ensure_store_pricing_account(
    session: AsyncSession, user: User, info: StoreInfo, sid: UUID, dept_slug: str
) -> PricingAccount:
    """Caller holds the store row lock; fees remain unset on newly created accounts."""
    raw_platform = (info.platform or "").strip().lower()
    pricing_value = _STORE_TO_PRICING_PLATFORM.get(raw_platform)
    if not pricing_value:
        raise HTTPException(400, detail={"code": "store_info_platform_unsupported"})
    try:
        platform = PricingPlatform(pricing_value)
    except ValueError as e:
        raise HTTPException(
            400, detail={"code": "store_info_platform_unsupported"},
        ) from e

    existing = (
        await session.execute(
            select(PricingAccount).where(
                and_(
                    user_scope(PricingAccount, user),
                    PricingAccount.store_info_id == info.id,
                    PricingAccount.segment_id == sid,
                    PricingAccount.canal == CANAL_KIT,
                )
            )
        )
    ).scalars().first()
    if existing is not None:
        return existing

    # SSH setDepartment: try to LINK an existing unlinked account whose name
    # matches the store_info account_name (exact or "<name> <suffix>" form),
    # instead of creating a duplicate.
    account_name = (info.account_name or "").strip()
    if account_name:
        name_lower = account_name.lower()
        unlinked = (
            await session.execute(
                select(PricingAccount).where(
                    and_(
                        user_scope(PricingAccount, user),
                        PricingAccount.platform == platform,
                        PricingAccount.segment_id == sid,
                        PricingAccount.store_info_id.is_(None),
                        # A coluna de catálogo tem o nome da base e nunca é
                        # ligada a loja (ela segue a base).
                        PricingAccount.canal == CANAL_KIT,
                    )
                )
            )
        ).scalars().all()
        matches = [
            a for a in unlinked
            if (a.name or "").strip().lower() == name_lower
            or (a.name or "").strip().lower().startswith(name_lower + " ")
        ]
        if matches:
            for m in matches:
                m.store_info_id = info.id
            await session.flush()
            return matches[0]

    name = account_name or f"{raw_platform} — {dept_slug}"

    max_sort = (
        await session.execute(
            select(func.coalesce(func.max(PricingAccount.sort_order), 0)).where(
                and_(
                    user_scope(PricingAccount, user),
                    PricingAccount.platform == platform,
                    PricingAccount.segment_id == sid,
                )
            )
        )
    ).scalar() or 0

    dados = {
        "user_id": info.user_id,
        "name": name,
        "platform": platform,
        "segment_id": sid,
        "store_info_id": info.id,
        "sort_order": int(max_sort) + 1,
    }
    if platform == PricingPlatform.ML:
        # M-53 (25/11/2026): conta ML nunca mais nasce sem tipo — nasce o par
        # Clássico + Premium, com a comissão usual da categoria.
        row, premium = _novo_par_ml(dados, await _comissoes_ml_padrao(session, sid))
        session.add_all([row, premium])
    else:
        row = PricingAccount(**dados)
        session.add(row)
    await session.flush()
    return row


@router.delete(
    "/store-info/{store_info_id}/department/{slug}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def unbind_store_info_department(
    store_info_id: UUID,
    slug: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_admin)],
) -> None:
    """Removes the pricing_accounts that wire `store_info_id` to a root segment
    matching `slug`. Mirrors the FK-first badge match in `list_store_info`:
    deletes rows whose FK `store_info_id` points at THIS store_info, **plus**
    FK-less rows whose `(platform, name)` matches the store_info entry — the
    SSH-style implicit name binding. The `store_info_id IS NULL` guard on the
    name branch is critical: without it, unbinding e.g. Shein "kia" would also
    delete the Shopee "kia" account (same collapsed platform + name) even
    though it is FK-wired to a different store_info row.
    """
    sid = await _resolve_root_segment_id(session, slug)
    if sid is None:
        raise HTTPException(400, detail={"code": "invalid_department"})
    info = (
        await session.execute(
            select(StoreInfo).where(
                and_(StoreInfo.id == store_info_id, user_scope(StoreInfo, user))
            ).with_for_update().execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if info is None:
        raise HTTPException(404, detail={"code": "store_info_not_found"})

    # Clear stored manual tags as well, including a tag selected before a
    # platform change, so it cannot reappear if the platform changes back.
    if slug in (info.manual_departments or []):
        info.manual_departments = sorted(set(info.manual_departments or []) - {slug}) or None

    sname = (info.account_name or "").strip().lower()
    splat_alias = _STORE_TO_PRICING_PLATFORM.get(
        (info.platform or "").strip().lower(), (info.platform or "").strip().lower()
    )
    pricing_plat: PricingPlatform | None = None
    try:
        pricing_plat = PricingPlatform(splat_alias)
    except ValueError:
        pricing_plat = None

    # Build the delete predicate: FK match OR (FK-less + same platform + same
    # name). The `store_info_id IS NULL` guard keeps the name branch from
    # nuking an account that is FK-wired to a *different* store_info row.
    # Mercado Livre fica SÓ com o vínculo (07/10/2026): o clássico e o premium
    # passaram a se chamar como a loja ("aguiar"), e o casamento por nome
    # começaria a apagar as contas sem loja — com os preços fixados nelas —
    # que antes ficavam de fora por causa do sufixo no nome.
    cond = PricingAccount.store_info_id == store_info_id
    if sname and pricing_plat is not None and pricing_plat != PricingPlatform.ML:
        cond = or_(
            cond,
            and_(
                PricingAccount.store_info_id.is_(None),
                PricingAccount.platform == pricing_plat,
                func.lower(PricingAccount.name) == sname,
            ),
        )
    await session.execute(
        delete(PricingAccount).where(
            and_(
                user_scope(PricingAccount, user),
                PricingAccount.segment_id == sid,
                # Coluna de catálogo sai junto com a base (ON DELETE CASCADE),
                # nunca pelo casamento por nome.
                PricingAccount.canal == CANAL_KIT,
                cond,
            )
        )
    )
    await session.commit()


async def _excluir_conta(session: AsyncSession, user: User, store_info_id: UUID) -> None:
    """A exclusão de UMA conta (o DELETE de hoje e o Excluir das marcadas, M-568)."""
    res = await session.execute(
        delete(StoreInfo).where(
            and_(
                StoreInfo.id == store_info_id,
                user_scope(StoreInfo, user),
            )
        )
    )
    if res.rowcount == 0:
        raise HTTPException(404, detail={"code": "store_info_not_found"})
    await session.commit()


@router.delete("/store-info/{store_info_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_store_info(
    store_info_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_admin)],
) -> None:
    await _excluir_conta(session, user, store_info_id)
    return None
