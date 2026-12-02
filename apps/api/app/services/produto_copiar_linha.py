"""Produtos 2 › Copiar produto: código que só existe excluído (M-244, 02/12/2026).

Pedido do dono (complementa a M-230): perguntado se a cópia devia recusar um código que já existiu
e foi excluído no cadastro, respondeu "Criar mesmo assim". O cadastro aceita outro produto com o
código de um excluído; o DaVinci e o ERP guardam UMA linha por código (P-234). Então:

1. O código novo é sempre conferido no cadastro (`produtos_com_codigo`: A ativo, I inativo, E
   excluído) na conferência com tag e no POST. Nenhum ou só E: cria um produto novo, com número
   novo. O excluído fica como está no cadastro (nada é restaurado, alterado, apagado ou juntado).
2. Recusa, mesmo havendo excluído: algum A, "Já existe a001.us."; sem A e com I, "Já existe
   a001.us (inativo)."; erro, "Não consegui conferir agora. Tente de novo." (`avaliar`).
3. A linha do DaVinci com o código (lower(btrim(sku))) é a linha antiga do excluído, e não recusa,
   se está E ou se o número dela veio como E. As outras recusam como no item 2 (vazia = A).
5. Prévia sem tag (`situacao_das_tags`): sem linha ou só linha E, "livre"; linha A, "já existe"
   (sem consultar); linha I ou vazia, conferida no cadastro (até 6 códigos, numa consulta só se
   der, até 5 s): recusa = "já existe", senão "livre"; sem resposta, "livre" (a conferência com a
   tag decide).
6. A linha antiga (produto, kit ou peça) vira a da cópia numa gravação só, depois de criar
   (`reaproveitar`): número e vínculo do cadastro novos (um só), ativa, nome e dados da origem,
   custo manual vazio (como em produto novo), estoque e reserva 0 (a próxima leitura do número
   novo traz o dele), sem imagem e observações antigas. O código da cópia é o da linha, como está
   gravado (maiúscula conta). Até lá, kit, Transferir e entrada de estoque não a usam
   (`models.produto_copia.fora_de_copia`); se o robô de estoque trocar o número antes ou se a
   cópia parar no meio, a limpeza termina sozinha (`produto_copiar.terminar_limpezas`), uma vez
   só.
7. Os anúncios antigos da linha ficam com o vínculo (sem ele o robô do Flex desliga o Flex, P-119),
   sem voltar à venda (linha ativa soma o estoque dos outros lotes, P-155): estoque virtual 0
   (M-159) ligado no "enviando" (`zerar_vinculos`), até alguém mudar; se a cópia não nascer, volta
   como estava (`restaurar_vinculos`).
9. O "enviando" guarda como a linha estava (`foto`) e os números que o código já tinha.

Os textos de recusa são os do pedido; nenhum cita o Bling.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import IntegrationPlatform, Product, ProductLink

logger = structlog.get_logger()

# Item 5: a prévia sem tag confere no cadastro até 6 códigos e espera até 5 s.
PREVIA_MAX_CODIGOS = 6
PREVIA_ESPERA_S = 5.0


def norm(v: Any) -> str:
    return str(v or "").strip().lower()


def letra(v: Any) -> str:
    return str(v or "").strip().upper()[:1]


def _int(v: Any) -> int | None:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _decimal(v: Any) -> Decimal | None:
    if v in (None, "") or isinstance(v, bool):
        return None
    try:
        d = Decimal(str(v))
    except (InvalidOperation, ValueError, TypeError):
        return None
    return d if d.is_finite() else None


def _iso(v: Any) -> str | None:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.isoformat()
    return str(v)


# ── Linhas do DaVinci e o que o cadastro respondeu (itens 1 a 3) ─────────


@dataclass
class Linha:
    """Uma linha de `products` com o código: como está gravado, a situação ("A", "I", "E" ou ""
    = vazia) e o número do cadastro."""

    id: UUID
    sku: str
    situacao: str
    bling_id: int | None


async def linhas_dos_codigos(session: AsyncSession, codigos: set[str]) -> dict[str, list[Linha]]:
    chaves = {norm(c) for c in codigos if norm(c)}
    if not chaves:
        return {}
    rows = (
        await session.execute(
            select(Product.id, Product.sku, Product.situacao, Product.bling_product_id)
            .where(func.lower(func.btrim(Product.sku)).in_(chaves))
            .order_by(Product.created_at, Product.id)
        )
    ).all()
    out: dict[str, list[Linha]] = {}
    for r in rows:
        out.setdefault(norm(r.sku), []).append(
            Linha(
                id=r.id,
                sku=str(r.sku or ""),
                situacao=letra(r.situacao),
                bling_id=_int(r.bling_product_id),
            )
        )
    return out


async def linhas_do_codigo(session: AsyncSession, codigo: str) -> list[Linha]:
    return (await linhas_dos_codigos(session, {codigo})).get(norm(codigo), [])


@dataclass
class Avaliacao:
    # (grafia, "A" | "I") do que recusa; None = pode criar.
    recusa: tuple[str, str] | None
    # As linhas do DaVinci que são do excluído (viram a da cópia).
    antigas: list[Linha] = field(default_factory=list)
    # As que não são do excluído.
    outras: list[Linha] = field(default_factory=list)
    # Os números que o cadastro deu como E.
    excluidos: set[int] = field(default_factory=set)


def para_recusa(v: str) -> str:
    """Para recusar: I é inativo, E é excluído, o resto (A, vazia, outra letra) é ativo."""
    return v if v in ("I", "E") else "A"


def avaliar(codigo: str, linhas: list[Linha], achados: list[dict]) -> Avaliacao:
    """Itens 1 a 3: o que recusa (algum A; sem A, algum I) e quais linhas são do excluído (E, ou
    com o número que veio como E)."""
    excluidos = {i for a in achados if letra(a.get("situacao")) == "E" and (i := _int(a.get("id")))}
    antigas = [
        ln for ln in linhas if ln.situacao == "E" or (ln.bling_id and ln.bling_id in excluidos)
    ]
    ids = {ln.id for ln in antigas}
    outras = [ln for ln in linhas if ln.id not in ids]
    candidatos = [(ln.sku.strip() or codigo, para_recusa(ln.situacao)) for ln in outras] + [
        (str(a.get("codigo") or codigo).strip(), para_recusa(letra(a.get("situacao"))))
        for a in achados
    ]
    recusa = None
    for alvo in ("A", "I"):
        grafias = [g for g, s in candidatos if s == alvo]
        if grafias:
            recusa = (grafias[0], alvo)
            break
    return Avaliacao(recusa=recusa, antigas=antigas, outras=outras, excluidos=excluidos)


def mensagem_ja_existe(recusa: tuple[str, str]) -> str:
    grafia, sit = recusa
    return f"Já existe {grafia} (inativo)." if sit == "I" else f"Já existe {grafia}."


def escolher(codigo: str, antigas: list[Linha], excluidos: set[int]) -> Linha:
    """A linha que vira a da cópia (havendo mais de uma, só muda maiúscula): a com a grafia do
    código, depois a do número excluído."""
    return sorted(
        antigas,
        key=lambda ln: (
            ln.sku.strip() != codigo.strip(),
            not (ln.bling_id and ln.bling_id in excluidos),
            str(ln.id),
        ),
    )[0]


# ── Prévia sem tag (item 5) ───────────────────────────────────────────────


async def _consultar(client: Any, codigos: list[str]) -> dict[str, list[dict] | None]:
    """Numa consulta só, se der (`produtos_com_codigos`); senão, um por um. Código que não deu
    para conferir = None."""
    out: dict[str, list[dict] | None] = {norm(c): None for c in codigos}
    varios = getattr(client, "produtos_com_codigos", None)
    if varios is not None:
        try:
            achados = await varios(codigos)
            for c in codigos:
                out[norm(c)] = list(achados.get(norm(c)) or [])
            return out
        except Exception as exc:  # noqa: BLE001 — cai para um por um
            logger.info("produto_copiar_previa_consulta_unica", erro=str(exc)[:200])
    for c in codigos:
        try:
            out[norm(c)] = list(await client.produtos_com_codigo(c))
        except Exception as exc:  # noqa: BLE001 — sem resposta = "livre"
            logger.info("produto_copiar_previa_consulta", codigo=c, erro=str(exc)[:200])
    return out


async def situacao_das_tags(
    session: AsyncSession,
    codigos: dict[str, str],
    hoje: str,
    cliente: Callable[[], Awaitable[Any]] | None,
) -> dict[str, str]:
    """{tag: "tag de hoje" | "já existe" | "livre"} para {tag: código novo} (item 5)."""
    linhas = await linhas_dos_codigos(session, set(codigos.values()))
    out: dict[str, str] = {}
    conferir: list[str] = []
    for t, c in codigos.items():
        if norm(c) == norm(hoje):
            out[t] = "tag de hoje"
            continue
        letras = {ln.situacao for ln in linhas.get(norm(c), [])}
        if not letras or letras == {"E"}:
            out[t] = "livre"
        elif "A" in letras:
            out[t] = "já existe"
        else:
            out[t] = "livre"  # se o cadastro não responder, a conferência com a tag decide
            conferir.append(t)
    conferir = sorted(conferir)[:PREVIA_MAX_CODIGOS]
    if not conferir or cliente is None:
        return out
    # O cliente (a leitura da integração no banco) fica FORA do teto de 5 s: o teto corta só a
    # consulta, nunca uma leitura do banco no meio.
    try:
        client = await cliente()
    except Exception as exc:  # noqa: BLE001 — sem conexão: "livre"
        logger.info("produto_copiar_previa_sem_conexao", erro=type(exc).__name__)
        return out
    try:
        respostas = await asyncio.wait_for(
            _consultar(client, [codigos[t] for t in conferir]), PREVIA_ESPERA_S
        )
    except Exception as exc:  # noqa: BLE001 — sem resposta (ou demorou): "livre"
        logger.info("produto_copiar_previa_sem_resposta", erro=type(exc).__name__)
        return out
    for t in conferir:
        c = codigos[t]
        achados = respostas.get(norm(c))
        if achados is None:
            continue
        if avaliar(c, linhas.get(norm(c), []), achados).recusa:
            out[t] = "já existe"
    return out


# ── "Como a linha estava" (item 9) ────────────────────────────────────────


def foto(p: Product) -> dict:
    """A linha antes da cópia (guardada no "enviando")."""
    return {
        "id": str(p.id),
        "sku": p.sku,
        "name": p.name,
        "situacao": p.situacao,
        "formato": p.formato,
        "bling_product_id": p.bling_product_id,
        "price": str(p.price) if p.price is not None else None,
        "cost_price": str(p.cost_price) if p.cost_price is not None else None,
        "bling_cost_price": str(p.bling_cost_price) if p.bling_cost_price is not None else None,
        "stock": p.stock,
        "reserved_stock": p.reserved_stock,
        "saldo_fisico": p.saldo_fisico,
        "saldo_virtual_total": p.saldo_virtual_total,
        "min_stock": p.min_stock,
        "category": p.category,
        "categoria_nome": p.categoria_nome,
        "segment_id": str(p.segment_id) if p.segment_id else None,
        "integration_id": str(p.integration_id) if p.integration_id else None,
        "image_url": p.image_url,
        "observation": p.observation,
        "observation2": p.observation2,
        "observation3": p.observation3,
    }


# ── Anúncios antigos da linha (item 7) ────────────────────────────────────


async def _anuncios(session: AsyncSession, linha_id: UUID) -> list[ProductLink]:
    """Os vínculos de anúncio da linha (o do cadastro não é anúncio: vira o do número novo)."""
    return list(
        (
            await session.execute(
                select(ProductLink)
                .where(
                    ProductLink.product_id == linha_id,
                    ProductLink.platform != IntegrationPlatform.BLING,
                )
                .order_by(ProductLink.created_at, ProductLink.id)
                .with_for_update()
            )
        )
        .scalars()
        .all()
    )


async def zerar_vinculos(
    session: AsyncSession,
    linha_id: UUID,
    *,
    registros: list[dict],
    por: UUID | None,
    em: datetime,
) -> list[dict]:
    """Estoque virtual 0 ligado em cada anúncio da linha; guarda como estava (o primeiro registro
    de cada vínculo vale: é o de antes da cópia). Devolve os registros."""
    regs = [dict(r) for r in registros]
    vistos = {r["id"] for r in regs}
    for ln in await _anuncios(session, linha_id):
        if str(ln.id) not in vistos:
            regs.append(
                {
                    "id": str(ln.id),
                    "ligado": bool(ln.estoque_virtual_ligado),
                    "numero": ln.estoque_virtual,
                    "por": str(ln.estoque_virtual_por) if ln.estoque_virtual_por else None,
                    "em": _iso(ln.estoque_virtual_em),
                }
            )
        ln.estoque_virtual_ligado = True
        ln.estoque_virtual = 0
        ln.estoque_virtual_por = por
        ln.estoque_virtual_em = em
    return regs


async def restaurar_vinculos(
    session: AsyncSession, registros: list[dict], *, por: UUID | None, em: datetime | None
) -> int:
    """A cópia não nasceu: cada anúncio volta como estava — se ninguém mudou o virtual depois."""
    voltaram = 0
    for r in registros:
        ln = await session.get(ProductLink, UUID(r["id"]), with_for_update=True)
        if ln is None:
            continue
        if not (
            ln.estoque_virtual_ligado
            and ln.estoque_virtual == 0
            and ln.estoque_virtual_por == por
            and ln.estoque_virtual_em == em
        ):
            continue  # alguém mudou: fica como a pessoa deixou
        ln.estoque_virtual_ligado = bool(r.get("ligado"))
        ln.estoque_virtual = r.get("numero")
        ln.estoque_virtual_por = UUID(r["por"]) if r.get("por") else None
        ln.estoque_virtual_em = datetime.fromisoformat(r["em"]) if r.get("em") else None
        voltaram += 1
    return voltaram


# ── A gravação única (item 6) ─────────────────────────────────────────────


async def reaproveitar(
    session: AsyncSession,
    linha_id: UUID,
    *,
    bling_id: int,
    corpo: dict,
    custo: Any,
    segment_id: str | None,
    integration_id: UUID | None,
) -> Product | None:
    """A linha antiga vira a da cópia (dentro da transação de quem chama). None = a linha sumiu."""
    p = await session.get(Product, linha_id, with_for_update=True)
    if p is None:
        return None
    # Número igual não prova releitura: o robô de estoque que troca o número pelo código ou só
    # troca o número (refresh_bling_stock) ou troca o número e o estoque (sync_orchestrator);
    # nenhum relê reserva e saldos. Então estoque e reserva vão a 0 sempre; a próxima leitura do
    # número novo traz o valor certo (a cópia nasce com 0 no cadastro).
    numero_ja_trocado = p.bling_product_id == bling_id
    p.bling_product_id = bling_id
    p.situacao = "A"
    p.formato = corpo.get("formato") or "S"
    p.name = str(corpo.get("nome") or p.name)
    p.price = _decimal(corpo.get("preco"))
    p.bling_cost_price = _decimal(custo)
    p.bling_cost_synced_at = None
    p.cost_price = None  # custo manual como em produto novo
    cat = (corpo.get("categoria") or {}).get("id")
    p.category = str(cat) if cat else None
    p.categoria_nome = None
    p.segment_id = UUID(segment_id) if segment_id else None
    if integration_id is not None:
        p.integration_id = integration_id
    p.stock = 0
    p.reserved_stock = 0
    p.saldo_fisico = None
    p.saldo_virtual_total = None
    p.min_stock = 0
    p.image_url = None
    p.observation = None
    p.observation2 = None
    p.observation3 = None
    p.last_imported_at = None
    # O vínculo do cadastro: um só, com o número novo.
    do_cadastro = list(
        (
            await session.execute(
                select(ProductLink)
                .where(
                    ProductLink.product_id == p.id,
                    ProductLink.platform == IntegrationPlatform.BLING,
                )
                .order_by(ProductLink.created_at, ProductLink.id)
                .with_for_update()
            )
        )
        .scalars()
        .all()
    )
    if do_cadastro:
        fica = next((ln for ln in do_cadastro if ln.external_id == str(bling_id)), do_cadastro[0])
        for ln in do_cadastro:
            if ln is not fica:
                await session.delete(ln)
        fica.external_id = str(bling_id)
        fica.variation_id = None
        fica.external_sku = p.sku
        fica.listing_title = p.name
        fica.price = p.price
        fica.morto_desde = None
        fica.morto_motivo = None
        fica.stock = 0
    logger.info(
        "produto_copiar_linha_reaproveitada",
        product_id=str(p.id),
        sku=p.sku,
        bling_id=bling_id,
        numero_ja_trocado=numero_ja_trocado,
        vinculos_do_cadastro=len(do_cadastro),
    )
    return p
