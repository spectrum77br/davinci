"""Prefill do confere-frete AUTO (impressão tipo "próprio", Amazon).

Puxa do PEDIDO os campos que hoje o operador digita à mão no modal do confere-
frete: CEP destino (`bling_orders.cep_destino`), a caixa (dimensões do produto no
Bling) e o frete projetado (Tabela de Preços: conta da loja × slot do produto).

M-1010 (Prévia 177): com a troca ligada (BLING_API_BASE, `bling_e_o_erp()`), ou sem integração
Bling, a caixa vem do cadastro de produtos do DaVinci (o ERP, `colunas_cadastro.
ler_cadastro_do_erp`), sem get_product. Hoje (desligada) a caixa segue do Bling, igual; o cadastro
só é comparado em segundo plano, fora da resposta (registro "nf_frete_medidas_divergem").

É best-effort e NUNCA chuta o frete projetado — quando o pedido não resolve com
segurança (sem PricingProduct, sem conta, ou itens de faixas diferentes) devolve
`frete_projetado=None` + um aviso; o operador informa no modal. O CEP de origem
vem do .env (`nf_origem_cep`), passado pelo chamador.
"""

from __future__ import annotations

import asyncio
import time
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

import structlog
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import PricingAccount, PricingProduct, Segment
from app.services import nf_emissao_gerar
from app.services.marketplaces.bling import bling_e_o_erp
from app.services.pricing import colunas_cadastro
from app.services.produto_regras import base_valida
from app.services.sku_tag_envio import tags_de_envio

logger = structlog.get_logger()
_SCHEMA = get_settings().database_schema

# Caixa neutra quando o produto não tem dimensões (no Bling, ou no cadastro do DaVinci depois da
# troca) — o operador revê.
_FALLBACK = {
    "width": Decimal("20"),
    "height": Decimal("15"),
    "length": Decimal("10"),
    "weight": Decimal("0.3"),
}

_PEDIDO_SQL = text(
    f"""
    SELECT
        bo.item_index          AS item_index,
        bo.item_produto_id     AS item_produto_id,
        bo.item_codigo         AS sku,
        bo.item_descricao      AS nome,
        bo.item_quantidade     AS quantidade,
        bo.cep_destino         AS cep_destino,
        bo.nome_destinatario   AS nome_destinatario,
        si.id                  AS store_info_id,
        si.account_name        AS conta,
        COALESCE(pl.label, initcap(si.platform)) AS plataforma
    FROM "{_SCHEMA}".bling_orders bo
    JOIN "{_SCHEMA}".store_info si ON si.bling_store_id::text = bo.loja
    LEFT JOIN (VALUES
        ('ml','Mercado Livre'),('shopee','Shopee'),('amazon','Amazon'),
        ('tiktok','TikTok'),('magalu','Magalu'),('aliexpress','AliExpress'),
        ('shein','Shein'),('temu','Temu')
    ) AS pl(code,label) ON pl.code = si.platform
    WHERE bo.numero = :numero
      AND bo.situacao IS DISTINCT FROM 'excluido'
    ORDER BY bo.item_index
    """
)

# M-1072 (17/12/2026): o "Puxar do pedido" aceita o nº do pedido NA PLATAFORMA.
# bling_orders tem uma linha por item: aqui sai o nº de hoje (DISTINCT), do
# pedido mais novo primeiro; os itens vêm depois, pelo `_PEDIDO_SQL`. A mesma
# ligação com a loja do `_PEDIDO_SQL`: pedido de loja sem cadastro não é achado
# (não daria para ler os itens dele).
_NUMEROS_DA_PLATAFORMA_SQL = text(
    f"""
    SELECT bo.numero AS numero
    FROM "{_SCHEMA}".bling_orders bo
    JOIN "{_SCHEMA}".store_info si ON si.bling_store_id::text = bo.loja
    WHERE bo.numeroloja = :numeroloja
      AND bo.numero IS NOT NULL
      AND bo.situacao IS DISTINCT FROM 'excluido'
    GROUP BY bo.numero
    ORDER BY max(bo.data) DESC NULLS LAST, bo.numero DESC
    """
)


@dataclass(frozen=True)
class ProdutoPrefill:
    id: str
    width: Decimal
    height: Decimal
    length: Decimal
    weight: Decimal
    quantity: int


@dataclass
class ResultadoPrefill:
    to_cep: str
    produtos: list[ProdutoPrefill]
    frete_projetado: Decimal | None
    plataforma: str | None
    conta: str | None
    nome_destinatario: str | None
    avisos: list[str] = field(default_factory=list)
    # O nº do pedido achado (o de hoje, chave interna) — o digitado pode ter
    # sido o nº da plataforma (M-1072).
    numero: str = ""


class PedidoNaoEncontrado(Exception):
    """O número do pedido não existe em bling_orders (ou loja sem store_info)."""


def _dec(v: object) -> Decimal | None:
    if v is None:
        return None
    try:
        d = Decimal(str(v).replace(",", "."))
    except (InvalidOperation, ValueError):
        return None
    return d if d > 0 else None


def _dims_from_raw(raw: dict) -> dict | None:
    """Dimensões (cm) + peso (kg) do produto cru do Bling v3 (o caminho de hoje). None se faltar
    qualquer medida — o chamador usa a caixa fallback. Com a troca, `_medidas_do_davinci`."""
    dim = raw.get("dimensoes") or {}
    w = _dec(dim.get("largura"))
    h = _dec(dim.get("altura"))
    length = _dec(dim.get("profundidade"))
    peso = _dec(raw.get("pesoBruto")) or _dec(raw.get("pesoLiquido"))
    if not (w and h and length and peso):
        return None
    return {"width": w, "height": h, "length": length, "weight": peso}


# ── M-1010: as medidas pelo cadastro do DaVinci ─────────────────────────────────────────────
# O que o cadastro do ERP chama cada medida (erp_local/vendas_cadastro.py) → a caixa do modal.
_MEDIDAS_DO_CADASTRO = {
    "width": "width_cm",
    "height": "height_cm",
    "length": "length_cm",
    "weight": "gross_weight_kg",
}
_SEM_MEDIDAS = "Sem medidas no cadastro (caixa padrão): "
_CADASTRO_FORA = "Cadastro de produtos sem resposta. Usando caixa padrão para todos os itens."
# A comparação de hoje (Bling × DaVinci): fora da resposta, no máximo 3 s, e a lista do cadastro
# lida no máximo a cada 10 min (a tentativa conta, mesmo sem resposta: não insiste no ERP fora).
_COMPARAR_LIMITE_S = 3.0
_COMPARAR_A_CADA_S = 600.0
# A lista lida para a comparação, já em índice (`_Cadastro`); None = sem resposta na última vez.
_cadastro_comparar: dict[str, Any] = {"lido_em": None, "indice": None}
# As comparações em andamento (o asyncio só guarda referência fraca da tarefa).
_EM_SEGUNDO_PLANO: set[asyncio.Task] = set()


def _sem_zeros(d: Decimal) -> Decimal:
    """20.000 → 20; 0.500 → 0.5 (o cadastro guarda 3 casas; o Bling manda "20")."""
    return d.quantize(Decimal(1)) if d == d.to_integral_value() else d.normalize()


def _dims_do_cadastro(campos: Mapping[str, Any] | None) -> dict | None:
    """A caixa de um produto do cadastro do ERP: só com as 4 medidas maiores que zero."""
    if not campos:
        return None
    dims = {k: colunas_cadastro._medida(campos.get(v)) for k, v in _MEDIDAS_DO_CADASTRO.items()}
    if not all(d is not None and d > 0 for d in dims.values()):
        return None
    return {k: _sem_zeros(d) for k, d in dims.items()}


@dataclass(frozen=True)
class _Cadastro:
    """A lista do cadastro do ERP em índice: pelo código (minúsculo) e pela chave sem a tag de
    envio. Montado UMA vez por leitura, fora do laço da API (`asyncio.to_thread`)."""

    tags: tuple[str, ...]
    exatos: dict[str, Mapping[str, Any]]
    por_base: dict[str, list[Mapping[str, Any]]]


def _indexar(produtos: Sequence[Mapping[str, Any]], tags: Sequence[str]) -> _Cadastro:
    exatos: dict[str, Mapping[str, Any]] = {}
    por_base: dict[str, list[Mapping[str, Any]]] = {}
    for p in produtos:
        sku = p.get("sku") if isinstance(p, Mapping) else None
        if not isinstance(sku, str):
            continue
        exatos[sku.strip().lower()] = p
        if base := base_valida(sku, tags):
            por_base.setdefault(base, []).append(p)
    return _Cadastro(tuple(tags), exatos, por_base)


def _medidas_do_davinci(cadastro: _Cadastro, skus: Sequence[str]) -> dict[str, dict]:
    """{código do pedido: caixa} pelo cadastro do ERP (uma leitura, `ler_cadastro_do_erp`): pelo
    código exato e, sem ele (ou com medida faltando), pela chave sem a tag de envio
    (`base_valida`), com o valor que mais aparece em cada medida (`cadastro_por_base`, só com os
    códigos daquela chave). O kit tem as medidas dele (M-660). O código sem as 4 medidas maiores
    que zero fica de fora."""
    # cadastro_por_base devolve pelo nome da linha da grade (comprimento_cm…) → nome do ERP.
    para_erp = colunas_cadastro.MEDIDAS_ERP
    out: dict[str, dict] = {}
    for sku in skus:
        dims = _dims_do_cadastro(cadastro.exatos.get(sku.strip().lower()))
        base = base_valida(sku, cadastro.tags) if dims is None else None
        if base in cadastro.por_base:
            campos = colunas_cadastro.cadastro_por_base(
                cadastro.por_base[base], cadastro.tags, {base}
            ).get(base, {})
            dims = _dims_do_cadastro({para_erp[k]: v for k, v in campos.items() if k in para_erp})
        if dims is not None:
            out[sku] = dims
    return out


async def _comparar(itens: list[tuple[str, dict | None]], tags: list[str] | None) -> None:
    """Registro, só: a caixa que o Bling deu (None = caixa padrão) × a do cadastro do DaVinci, por
    código. Nunca mexe na resposta; o erro e a demora só vão ao log."""
    try:
        async with asyncio.timeout(_COMPARAR_LIMITE_S):
            agora = time.monotonic()
            lido_em = _cadastro_comparar["lido_em"]
            if tags is not None and (lido_em is None or agora - lido_em >= _COMPARAR_A_CADA_S):
                _cadastro_comparar.update(lido_em=agora, indice=None)
                produtos = await colunas_cadastro.ler_cadastro_do_erp()
                if produtos is not None:
                    indice = await asyncio.to_thread(_indexar, produtos, tags)
                    _cadastro_comparar.update(indice=indice)
        cadastro = _cadastro_comparar["indice"]
        if cadastro is None:
            return
        davinci = _medidas_do_davinci(cadastro, [s for s, _ in itens])
        diferentes = [
            {"codigo": sku, "bling": _texto_caixa(bling), "davinci": _texto_caixa(davinci.get(sku))}
            for sku, bling in itens
            if bling != davinci.get(sku)
        ]
        if diferentes:
            logger.info("nf_frete_medidas_divergem", itens=diferentes)
    except Exception as e:  # noqa: BLE001 - a comparação nunca chega à resposta
        logger.warning("nf_frete_medidas_comparacao_falhou", erro=type(e).__name__)


def _texto_caixa(dims: dict | None) -> str | None:
    """A caixa em texto: largura x altura x comprimento (cm) e o peso (kg), como "20x15x10 cm 0.3
    kg"; None = sem medida (caixa padrão)."""
    if dims is None:
        return None
    return f"{dims['width']}x{dims['height']}x{dims['length']} cm {dims['weight']} kg"


async def _comparar_em_segundo_plano(
    session: AsyncSession, itens: list[tuple[str, dict | None]]
) -> None:
    """Põe a comparação para rodar depois da resposta (asyncio.create_task). As tags de envio são
    lidas aqui, num savepoint, só quando a lista do cadastro vai ser lida de novo (a cada 10 min);
    a tarefa não usa a session. Nada aqui atrasa ou derruba o modal."""
    if not itens:
        return
    try:
        lido_em = _cadastro_comparar["lido_em"]
        tags = None
        if lido_em is None or time.monotonic() - lido_em >= _COMPARAR_A_CADA_S:
            async with session.begin_nested():
                tags = await tags_de_envio(session)
        tarefa = asyncio.get_running_loop().create_task(_comparar(itens, tags))
        _EM_SEGUNDO_PLANO.add(tarefa)
        tarefa.add_done_callback(_EM_SEGUNDO_PLANO.discard)
    except Exception as e:  # noqa: BLE001
        logger.warning("nf_frete_medidas_comparacao_falhou", erro=type(e).__name__)


async def _resolver_frete_projetado(
    session: AsyncSession, store_info_id, skus: list[str]
) -> tuple[Decimal | None, str | None]:
    """Frete projetado = conta da loja (store_info) × slot do produto na Tabela
    de Preços. Só devolve valor quando TODOS os itens caem no MESMO valor; senão
    None + aviso (nunca chuta)."""
    segs = (await session.execute(select(Segment))).scalars().all()
    by_id = {s.id: s for s in segs}
    # leaf segment id → (root segment id, slot 1..10 — M-93)
    leaf_info: dict = {}
    for s in segs:
        if s.parent_id is not None:
            parent = by_id.get(s.parent_id)
            if parent is not None and parent.parent_id is None:
                leaf_info[s.id] = (parent.id, int(s.sort_order) + 1)

    pps = (
        await session.execute(
            select(PricingProduct.sku, PricingProduct.segment_id).where(
                PricingProduct.sku.in_(skus)
            )
        )
    ).all()
    sku_leaves: dict[str, list] = defaultdict(list)
    for sku, seg in pps:
        sku_leaves[sku].append(seg)

    accs = (
        await session.execute(
            select(PricingAccount).where(
                PricingAccount.store_info_id == store_info_id,
                # Frete projetado é o da conta de kit (a de catálogo não tem loja).
                PricingAccount.canal == "kit",
            )
        )
    ).scalars().all()
    acc_by_root = {a.segment_id: a for a in accs}

    valores: set[Decimal] = set()
    faltou = False
    for sku in skus:
        matched: Decimal | None = None
        for leaf in sku_leaves.get(sku, []):
            info = leaf_info.get(leaf)
            if info is None:
                continue
            root_id, slot = info
            acc = acc_by_root.get(root_id)
            if acc is None:
                continue
            val = _dec(getattr(acc, f"shipping{slot}", None))
            if val is not None:
                matched = val
                break
        if matched is None:
            faltou = True
        else:
            valores.add(matched)

    if len(valores) == 1 and not faltou:
        return next(iter(valores)), None
    if not valores:
        return None, "Frete projetado não encontrado na tela Vendas — informe manualmente."
    return (
        None,
        "Itens do pedido caem em faixas diferentes de frete — informe o projetado manualmente.",
    )


async def resolver_prefill(
    session: AsyncSession, pedido_bling: str
) -> ResultadoPrefill:
    """Monta o prefill do modal de confere-frete a partir do pedido.

    `pedido_bling` é o nº de hoje ou o nº do pedido NA PLATAFORMA (M-1072):
    sem pedido com esse nº de hoje, procura em `numeroloja`; mais de um pedido
    com o mesmo nº da plataforma usa o mais recente (com aviso).

    A caixa (M-1010): hoje, do produto no Bling (get_product) e, faltando medida, a caixa padrão;
    o cadastro do DaVinci só é comparado depois da resposta. Com a troca ligada (ou sem integração
    Bling), do cadastro do DaVinci, sem get_product."""
    avisos: list[str] = []
    numero = pedido_bling
    rows = (
        await session.execute(_PEDIDO_SQL, {"numero": numero})
    ).mappings().all()
    if not rows:
        achados = (
            await session.execute(_NUMEROS_DA_PLATAFORMA_SQL, {"numeroloja": pedido_bling})
        ).scalars().all()
        if achados:
            numero = achados[0]
            if len(achados) > 1:
                avisos.append(
                    f"Há {len(achados)} pedidos com esse número; usado o mais recente."
                )
            rows = (
                await session.execute(_PEDIDO_SQL, {"numero": numero})
            ).mappings().all()
    if not rows:
        raise PedidoNaoEncontrado(pedido_bling)

    head = rows[0]
    to_cep = (head["cep_destino"] or "").strip()
    if not to_cep:
        avisos.append("Pedido sem CEP de destino — informe manualmente.")

    # M-1010: com a troca ligada a caixa vem do cadastro do DaVinci (nem cria o cliente do Bling).
    client = None if bling_e_o_erp() else await nf_emissao_gerar._bling_client_opt(session)
    if client is None:
        return await _prefill_pelo_davinci(session, rows, head, to_cep, avisos, numero)

    # Dimensões por produto (1 chamada Bling por produto distinto).
    dims_cache: dict[int, dict | None] = {}

    produtos: list[ProdutoPrefill] = []
    faltou_dim: list[str] = []
    comparar: list[tuple[str, dict | None]] = []
    for r in rows:
        pid = r["item_produto_id"]
        dims: dict | None = None
        if client is not None and pid:
            if pid not in dims_cache:
                try:
                    raw = await client.get_product(int(pid))
                    dims_cache[pid] = _dims_from_raw(raw)
                except Exception as exc:  # best-effort
                    logger.warning("nf_frete_auto_get_product_falhou", pid=pid, err=str(exc))
                    dims_cache[pid] = None
            dims = dims_cache[pid]
        if r["sku"]:
            comparar.append((str(r["sku"]), dims))
        if dims is None:
            dims = _FALLBACK
            faltou_dim.append(str(r["sku"] or r["item_index"]))
        qty = int(r["quantidade"] or 1)
        produtos.append(
            ProdutoPrefill(
                id=str(r["item_index"]),
                width=dims["width"],
                height=dims["height"],
                length=dims["length"],
                weight=dims["weight"],
                quantity=max(1, qty),
            )
        )
    if faltou_dim:
        avisos.append(
            "Sem dimensões no produto (caixa padrão): " + ", ".join(faltou_dim[:20])
        )

    skus = [str(r["sku"]) for r in rows if r["sku"]]
    frete_projetado, aviso_frete = await _resolver_frete_projetado(
        session, head["store_info_id"], skus
    )
    if aviso_frete:
        avisos.append(aviso_frete)

    # M-1010: o cadastro do DaVinci comparado com o Bling, depois da resposta (só registro).
    await _comparar_em_segundo_plano(session, comparar)

    return ResultadoPrefill(
        to_cep=to_cep,
        produtos=produtos,
        frete_projetado=frete_projetado,
        plataforma=head["plataforma"],
        conta=head["conta"],
        nome_destinatario=head["nome_destinatario"],
        avisos=avisos,
        numero=numero,
    )


async def _prefill_pelo_davinci(
    session: AsyncSession,
    rows: Sequence,
    head: Mapping,
    to_cep: str,
    avisos: list[str],
    numero: str,
) -> ResultadoPrefill:
    """M-1010: o prefill com a caixa do cadastro do DaVinci (uma leitura da lista do ERP, nenhum
    get_product). Sem medida: caixa padrão naquele item; cadastro sem resposta: em todos. Os
    avisos não citam o Bling."""
    skus = [str(r["sku"]) for r in rows if r["sku"]]
    produtos_erp = await colunas_cadastro.ler_cadastro_do_erp()
    medidas: dict[str, dict] = {}
    if produtos_erp is None:
        avisos.append(_CADASTRO_FORA)
    elif skus:
        tags: list[str] = []
        try:
            async with session.begin_nested():
                tags = await tags_de_envio(session)
        except Exception as e:  # noqa: BLE001 - sem as tags, vale só o código exato
            logger.warning("nf_frete_tags_falharam", erro=type(e).__name__)
        cadastro = await asyncio.to_thread(_indexar, produtos_erp, tags)
        medidas = _medidas_do_davinci(cadastro, skus)

    produtos: list[ProdutoPrefill] = []
    faltou_dim: list[str] = []
    for r in rows:
        dims = medidas.get(str(r["sku"])) if r["sku"] else None
        if dims is None:
            dims = _FALLBACK
            faltou_dim.append(str(r["sku"] or r["item_index"]))
        produtos.append(
            ProdutoPrefill(
                id=str(r["item_index"]),
                width=dims["width"],
                height=dims["height"],
                length=dims["length"],
                weight=dims["weight"],
                quantity=max(1, int(r["quantidade"] or 1)),
            )
        )
    if faltou_dim and produtos_erp is not None:
        avisos.append(_SEM_MEDIDAS + ", ".join(faltou_dim[:20]))

    frete_projetado, aviso_frete = await _resolver_frete_projetado(
        session, head["store_info_id"], skus
    )
    if aviso_frete:
        avisos.append(aviso_frete)
    return ResultadoPrefill(
        to_cep=to_cep,
        produtos=produtos,
        frete_projetado=frete_projetado,
        plataforma=head["plataforma"],
        conta=head["conta"],
        nome_destinatario=head["nome_destinatario"],
        avisos=avisos,
        numero=numero,
    )
