"""Controle de Estoque router.

3 tabs on the front-end, each backed by one GET here:
  * /api/estoque/produtos    — Estoque tab: per-SKU summary of the day's
                               movements + current stock + reserve.
  * /api/estoque/pedidos     — Pedidos tab: bling_orders em "etiqueta
                               enviada" (situacao 21 Em digitação —
                               canônica; 83965 Enviado Etiqueta — legado)
                               ou já confirmados (15 e pós-envio),
                               filtered by the operator's stock_tag.
  * /api/estoque/envios      — Envios tab: per-day shipment count for
                               orders whose `em_andamento_data` falls
                               inside the window.
  * POST /api/estoque/check  — upserts the conferido checkbox for any
                               of the three sections.
  * POST /api/estoque/movement/{id}/obs — operator inline-edit of the
                               movement observação (webhook doesn't
                               carry it; this is the manual hook).

Scoping:
  * Admin (UserRole.ADMIN) sees everything; can pass `?tag=` (one tag
    or several comma-separated, e.g. `mala,fake`) to narrow the view.
  * Operator (stock_tag set, role != admin) sees ONLY products /
    orders whose SKU ends with `.{stock_tag}` and `situacao = 'A'`,
    `formato = 'S'` (simples — kits aren't operated by warehouse).
  * Anyone without role=admin AND without stock_tag → 403.
  * Equipe de vendas (30/10/2026): quem tem equipe (users.sales_teams) só vê
    os PEDIDOS das lojas dela (BlingOrder.loja), POR CIMA da tag — lista,
    atrasados, envios, vídeos, etiquetas e chamados. Estoque não muda.
"""
from __future__ import annotations

import re
from datetime import UTC, date, datetime, time, timedelta
from html import escape as _escape_html
from typing import Annotated, Any
from uuid import UUID
from zoneinfo import ZoneInfo

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import (
    Date,
    Text,
    and_,
    any_,
    bindparam,
    case,
    cast,
    exists,
    false,
    func,
    or_,
    select,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY as PG_ARRAY
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_permission
from app.deps.team_scope import nome_da_equipe, resolve_team_scope
from app.models import (
    BlingEnvioEvento,
    BlingOrder,
    DevolucaoRastreio,
    EstoquePedidoVideo,
    PrevisaoImpressa,
    Product,
    User,
    UserRole,
)
from app.models.company import Store
from app.models.integration import Integration
from app.models.logistica import Logistica
from app.models.nf import NfEtiquetaArquivo
from app.models.stock_check import StockCheck
from app.models.stock_movement import StockMovement
from app.services import (
    acesso_colunas,
    erp_acesso,
    estoque_movimentacao,
    pdf_para_baixar,
    pedido_armazem,
    pedidos_estoque_catalogo,
)
from app.services.bling_situacoes import (
    SITUACOES_ENVIADO_ETIQUETA_STR as _SITUACOES_ENVIADO_ETIQUETA,
)
from app.services.bling_situacoes import SITUACOES_SEM_IMPRESSAO
from app.services.equipes import equipes_do_cadastro
from app.services.estoque_relatorio_pdf import relatorio_pedidos_pdf
from app.services.link_mega import com_https, erro_link_mega
from app.services.nf_etiqueta_declaracao import ItemDeclaracao, reescrever_declaracao
from app.services.nf_etiqueta_itens import itens_para_declaracao, plataformas_dos_pedidos
from app.services.nf_etiqueta_juntar import (
    EtiquetaJuntarError,
    juntar_etiqueta_nf,
    juntar_varios,
    redimensionar_para_etiqueta,
)
from app.services.nf_etiqueta_picking import (
    PLATAFORMAS_LIVRES,
    escrever_picking,
    escrever_picking_livre,
    ler_picking,
)
from app.services.nf_etiqueta_temu import PedidoTemu, acrescentar_declaracao, pedidos_temu
from app.services.quem_fez import nome_do_usuario, nome_ou_traco
from app.services.sku_tags import TAGS_DO_FILTRO, na_cerca, tags_da_pessoa, z_do_centro
from app.services.sku_tags import classify_sku_tag as _classify_sku_tag
from app.services.sku_tags import sql_clause_for_tag as _sql_clause_for_tag

logger = structlog.get_logger()
router = APIRouter(prefix="/api/estoque", tags=["estoque"])

# Operator is in Brazil — "hoje" no contexto da aba Controle de Estoque
# significa hoje em São Paulo, não em UTC. Sem isso, das 21h às 24h locais
# (00h–03h UTC do dia seguinte) o filtro de data mostra o dia errado:
# pedidos lançados em 26/05 (BRT) caíam em 27/05 (UTC) e sumiam quando o
# operador seleciona "26/05" no date-picker. Mesmo padrão usado em
# bling_orders.py + marketplace_shipment_check.py + worker.py.
_BRT = ZoneInfo("America/Sao_Paulo")

# Classificação SKU → tag (constantes + clause SQL) vive em
# app.services.sku_tags, fonte única compartilhada com Devoluções —
# importada acima (`?tag=`: TAGS_DO_FILTRO; a cerca: tags_da_pessoa / na_cerca).

# Universal junk-SKU exclusions — applied to every produtos/sync-stocks
# view regardless of tag. These SKUs (numeric labels 1-30, `n9`
# placeholder) are caixa/embalagem identifiers, never real products the
# operator needs to track. They were leaking into the admin "todas"
# view because the mala-specific filter only runs when tag=mala.
_BASELINE_NUMERIC_SKUS = tuple(str(n) for n in range(1, 31))

# Situações "etiqueta enviada" (etiqueta gerada, esperando a agência/
# marketplace confirmar o envio) — fonte única em services/bling_situacoes:
# 21 = Em digitação (nativa Bling, canônica desde 03/09/2026); 83965 =
# Enviado Etiqueta (custom do shop, legado — pedidos antigos seguem nela).
# Strings porque bling_orders.situacao é text. id=15 é Em andamento
# (envio confirmado); id=12 cancelado; 83953/83957 são customs do shop.

# Regra de "enviado" (decidida pelo dono): enviado = em_andamento_data
# preenchida E situacao NOT IN (cancelamento/pré-envio). Em vez de uma
# allowlist (que silenciosamente derruba pedidos quando avançam pra uma
# situação pós-envio nova — Entregue, Resolvido, Manutenção, Problemas,
# Perdimento…), usamos uma BLOCKLIST: tudo com data de envio conta, menos
# o que claramente não saiu. À prova de novas situações pós-envio.
# 21 (Em digitação) NÃO entra aqui: desde 03/09/2026 é a etiqueta enviada
# (provisória), não rascunho — fica vermelha via _SITUACAO_NAO_VERDE.
_SITUACAO_NAO_ENVIADO = (
    "6",      # Em aberto
    "12",     # Cancelado
    "83955",  # Aguardando Cancelamento
    "83962",  # Verificar Cancelamento
    "83966",  # Erro no Envio
    "84686",  # Golpe
    "545901", # Sucata
)
# Badge VERDE (enviado confirmado) = enviado E não é a etiqueta provisória
# (21 = Em digitação, canônica; 83965 = Enviado Etiqueta, legado), que
# segue vermelha até a agência confirmar.
_SITUACAO_NAO_VERDE = _SITUACAO_NAO_ENVIADO + _SITUACOES_ENVIADO_ETIQUETA

# Pedidos pendentes mais antigos que isso = zumbis (webhook perdido) —
# ficam escondidos da aba.
_PENDENTE_MAX_AGE_DIAS = 14

# Situação Bling "Em aberto" — pedido entrou, NF ainda não emitida e
# etiqueta ainda não gerada. Vira o badge AMARELO "previsão" da aba
# Pedidos (Eduardo, 2026-08-24): o pessoal do envio separa o produto de
# manhã e, quando a etiqueta liberar (ML solta ~meio-dia), é só colar.
# O pedido troca de badge sozinho conforme avança no Bling.
# Conta como previsão quem é para enviar HOJE ou AMANHÃ (Eduardo, 2026-08-24
# "previsao somente dos que e para enviar no dia"; ampliado em 2026-08-26
# "aparecer as previsoes do dia de amanha tbm" — o pessoal já separa hoje o
# que sai amanhã): marketplace_ship_deadline (o "despachar até" prometido ao
# marketplace) até amanhã BRT. Pedido com corte depois de amanhã fica fora
# até chegar a vez dele; sem deadline capturado também fica fora (não dá
# pra afirmar quando sai).
# ⚠️ A janela é pelo CORTE, não pela data de criação: pedido de
# terça–sexta com corte segunda (fim de semana rola pro próximo dia
# útil) é previsão legítima — janela por criação escondia 15 malas
# reais com corte no dia (bug pego pelo Eduardo em 2026-08-24).
_SITUACAO_EM_ABERTO = "6"
# Corte pode estar atrasado até isso e o pedido ainda conta como previsão
# (precisa sair MESMO ASSIM). Mais atrasado que isso = zumbi/problema,
# some da previsão pra não poluir a aba pra sempre.
_PREVISAO_CORTE_ATRASO_MAX_DIAS = 2
# Quantos dias de corte FUTURO entram na previsão: 1 = mostra também os de
# corte amanhã (Eduardo, 2026-08-26 "aparecer as previsoes do dia de amanha
# tbm... os de amanha pra ja ir adiantando"). O front marca cada linha com
# hoje/amanhã pelo ship_deadline, então o pessoal sabe o que sai já e o que
# é adiantamento. 0 = volta a ser só o dia.
_PREVISAO_CORTE_FUTURO_MAX_DIAS = 1


def _baseline_sku_exclusions(column):
    """Universal exclusions applied to every produtos/sync-stocks view.
    Returns a list of clauses to extend the WHERE with. Keep narrow —
    only patterns that are NEVER tracked products under ANY tag belong
    here (numeric labels, `n9`)."""
    return [
        column.op("!~")("^[0-9]+$"),
        column.notin_(_BASELINE_NUMERIC_SKUS),
        func.lower(column) != "n9",
    ]


def _active_simple_product_clauses() -> list:
    """situacao/formato NULL contam como ativo/simples — mesma convenção
    do resto do app (devoluções, importação, estoque negativo já usam
    `or_(== , is_(None))`). Produtos recém-importados do Bling entram com
    esses campos NULL (o importer nem sempre popula) e não podem sumir do
    Controle de Estoque só por isso — o próximo refresh do Bling backfilla
    situacao/formato. Kits ainda são barrados: formato='E' não casa e o
    filtro de SKU com '+' pega os compostos."""
    return [
        or_(Product.situacao == "A", Product.situacao.is_(None)),
        or_(Product.formato == "S", Product.formato.is_(None)),
    ]


def _user_sees_all_checks(user: User) -> bool:
    """True se o user pode ver conferências (StockCheck) agregadas de
    TODOS os usuários — admins por padrão, e qualquer user com a flag
    permissions['controle_estoque_see_all']=true (papel de gerente).

    Esta função controla SÓ a visualização agregada (bool_or em
    StockCheck). NÃO concede outros poderes de admin (tag override em
    _resolve_tags, ticar section='envio' em toggle_estoque_check) —
    esses continuam gated por user.role == UserRole.ADMIN."""
    if user.role == UserRole.ADMIN:
        return True
    perms = user.permissions or {}
    return bool(perms.get("controle_estoque_see_all", False))


def _pedidos_todas_tags(user: User) -> bool:
    """True se o user enxerga TODAS as tags no GET /pedidos — papel de
    "gerente de etiquetas" (cairo SA): é ele quem imprime e despacha as
    etiquetas do time inteiro, então a aba Pedidos precisa listar tudo.

    Flag: permissions['controle_estoque_pedidos_todas_tags']=true.
    Vale para pedidos e suas etiquetas. Estoque, Envios e
    conferências continuam cercados pelas stock_tags do usuário."""
    perms = user.permissions or {}
    return perms.get("controle_estoque_pedidos_todas_tags") is True


def _parse_tag_override(override: str | None) -> list[str]:
    """`?tag=` da tela: uma tag (`mala`) ou várias separadas por vírgula
    (`mala,fake` — caixinhas do filtro de Tag, 30/09). Vazio = []."""
    tags: list[str] = []
    for parte in (override or "").split(","):
        t = parte.strip().lower()
        if not t:
            continue
        if t not in TAGS_DO_FILTRO:
            raise HTTPException(400, detail={"code": "invalid_tag"})
        if t not in tags:
            tags.append(t)
    return tags


def _resolve_tags(user: User, override: str | None) -> list[str] | None:
    """Returns the list of tags to OR-filter products by. `None` means
    "no tag filter" (admin viewing all). Empty list also collapses to
    None — UI sends "" for "todas" no dropdown.

    Admin: honra `override` se vier; senão None (vê tudo).
    Non-admin: as tags de código que as tags de envio dele abrem (M-949:
    cd → cd + mala + eletro; dv → dv + us). Se vier `override` E todas as
    tags dele estiverem entre essas, restringe ao override (sub-seleção — ex.
    churchill tem todas e marca uma ou mais na UI). Segurança preservada:
    usuário não consegue ver tag fora do seu set."""
    pedidas = _parse_tag_override(override)
    if user.role == UserRole.ADMIN:
        return pedidas or None

    allowed = tags_da_pessoa(user.stock_tags)
    if not allowed:
        raise HTTPException(403, detail={"code": "no_stock_tag"})

    if pedidas:
        if any(t not in allowed for t in pedidas):
            raise HTTPException(403, detail={"code": "tag_not_allowed"})
        return pedidas

    return allowed


def _tags_pedidos(user: User, tag: str | None) -> list[str] | None:
    """Tags que o chamador enxerga na aba Pedidos (None = todas).

    Gerente de etiquetas não tem cerca aqui (vê o time inteiro), mas o
    filtro de tag continua valendo como sub-seleção."""
    if user.role != UserRole.ADMIN and _pedidos_todas_tags(user):
        return _parse_tag_override(tag) or None
    return _resolve_tags(user, tag)


# Equipe de vendas (Eduardo, 30/10/2026: 101 Londres, 102 Israel, 103
# Marrocos — cada uma só enxerga as lojas dela). Aqui a equipe cerca os
# PEDIDOS pela loja do Bling, por cima da tag (interseção, nunca no lugar
# dela). Estoque fica de fora: o saldo é do galpão, não da loja. Admin e quem
# não tem equipe (o pessoal do galpão) seguem vendo como sempre.


async def _lojas_da_equipe(session: AsyncSession, user: User) -> set[str] | None:
    """Lojas do Bling (`BlingOrder.loja`) que o chamador enxerga. None = sem
    cerca de equipe. Vazio = equipe sem loja cadastrada: não vê pedido
    nenhum (nunca "tudo")."""
    await equipes_do_cadastro(session)  # M-917: os nomes e os números de agora
    scope = await resolve_team_scope(session, user)
    if scope.unrestricted:
        return None
    return set(scope.bling_store_ids)


def _na_equipe(coluna, lojas: set[str] | None):
    """WHERE da cerca de equipe numa coluna de loja; None = sem cerca."""
    if lojas is None:
        return None
    if not lojas:
        return false()
    return coluna.in_(sorted(lojas))


def _equipe_out(user: User, lojas: set[str] | None) -> dict[str, Any] | None:
    """Pra tela avisar que a lista está cercada pela equipe (None = não está)."""
    if lojas is None:
        return None
    numeros: set[int] = set()
    for t in user.sales_teams or []:
        try:
            numeros.add(int(t))
        except (TypeError, ValueError):
            continue
    return {
        "numeros": sorted(numeros),
        "nomes": [nome_da_equipe(n) for n in sorted(numeros)],
    }


async def _exigir_pedido_da_equipe(session: AsyncSession, user: User, pedidos: list[str]) -> None:
    """403 `pedido_de_outra_equipe` se algum dos `pedidos` não é de loja da
    equipe do chamador. Pedido que nem está no espelho do Bling também barra:
    não dá pra provar que é da equipe. Roda ANTES de olhar etiqueta/vídeo/
    chamado, pra resposta não contar o que existe no pedido de outra equipe."""
    lojas = await _lojas_da_equipe(session, user)
    if lojas is None:
        return
    da_equipe = await _pedidos_na_cerca(session, pedidos, None, lojas=lojas)
    fora = [p for p in pedidos if p not in da_equipe]
    if fora:
        raise HTTPException(403, detail={"code": "pedido_de_outra_equipe", "pedidos": fora})


async def _numeros_visiveis_operacao(
    session: AsyncSession, user: User, pedidos: list[str],
) -> set[str]:
    """Combina as lojas e as tags para ações operacionais; preserva o gerente de etiquetas."""
    lojas = await _lojas_da_equipe(session, user)
    tags = _tags_pedidos(user, None)
    if lojas is None and tags is None:
        return set(pedidos)
    return await _pedidos_na_cerca(session, pedidos, tags, lojas=lojas)


async def _exigir_pedidos_visiveis(session: AsyncSession, user: User, pedidos: list[str]) -> None:
    dentro = await _numeros_visiveis_operacao(session, user, pedidos)
    fora = [p for p in pedidos if p not in dentro]
    if fora:
        raise HTTPException(403, detail={"code": "pedido_de_outra_equipe", "pedidos": fora})


async def _filtro_itens_de_pedido(session: AsyncSession, coluna, tags, condicoes):
    """Filtra agregados em SQL usando o classificador do estoque para os kits no período."""
    # `coluna` costuma ser `pedido_armazem.codigo_de_saida_sql()` (CASE com subconsulta), repetida
    # aqui para cada tag: com as 10 tags o custo estimado passa do limite do JIT e o Postgres
    # compila ~840 funções a cada leitura (8,4 s de 8,5 s; sem JIT, 86 ms; auditoria de 10/12).
    # Só nesta transação da leitura: nada muda na configuração do banco. Por isso a consulta que
    # usa este filtro tem de rodar nesta mesma sessão e transação, sem commit no meio.
    await session.execute(text("SET LOCAL jit = off"))
    codigos = (await session.scalars(
        select(coluna).where(*condicoes, coluna.contains("+")).distinct()
    )).all()
    centros = await z_do_centro(session) if codigos else {}
    kits = [sku for sku in codigos if na_cerca(sku, tags, centros)]
    simples = and_(~coluna.contains("+"), or_(*[_sql_clause_for_tag(coluna, t) for t in tags]))
    return or_(simples, coluna.in_(kits)) if kits else simples


def _foto_na_cerca(foto: dict, tags: list[str] | None, centros: dict[str, str]) -> bool:
    """A fotografia do dia entra pela tag gravada nela ou pelo código (a mala `.dv` é das duas)."""
    return tags is None or foto["tag"] in tags or na_cerca(foto["sku"], tags, centros)


async def _so_do_erp_na_cerca(session: AsyncSession, sku: str, tags: list[str]) -> bool:
    """18/12/2026: o ✓ de um dia passado (sem fotografia anterior) num código que a cópia do Bling
    (`products`) não tem e o ERP tem — o armazém que o ERP abre para um produto (dg053.pi de uma
    devolução, o kit dg0xx.pi+a00x.pi). Entra pela régua da observação (`na_cerca`, as tags da
    pessoa) e só se o ERP tem este código, exato. O que a cópia tem segue a régua de sempre (a
    consulta de quem chama); ERP fora ou que não dá para ler = como antes (recusa), sem erro novo.
    Só lê: nada se grava no ERP, na cópia nem no Bling."""
    if not na_cerca(sku, tags, await z_do_centro(session)):
        return False
    # O que a cópia tem, em qualquer grafia (lower/btrim, como `_fora_da_copia` da Movimentação),
    # segue a régua da cópia: o inativo "DG012.PI " da cópia não entra como dg012.pi pelo ERP.
    na_copia = select(Product.id).where(
        func.lower(func.btrim(Product.sku)) == func.lower(func.btrim(sku))
    )
    if await session.scalar(na_copia.limit(1)) is not None:
        return False
    try:
        achado = (await pedidos_estoque_catalogo.por_sku([sku])).get(sku)
    except estoque_movimentacao.ErpForaError:
        return False
    return achado is not None and achado["sku"] == sku


def _item_na_operacao(
    sku: str | None, loja: str | None, tags: list[str] | None,
    lojas: set[str] | None, centros: dict[str, str],
) -> bool:
    return (lojas is None or loja in lojas) and (
        tags is None or na_cerca(sku, tags, centros)
    )


async def _exigir_pacotes_visiveis(
    session: AsyncSession, user: User, numeros: list[str], *, consulta_fiscal: bool = False,
) -> None:
    """O PDF é indivisível: etiqueta, declaração e NF podem identificar qualquer item do pacote."""
    fora = await pacotes_fora_da_cerca(session, user, numeros, consulta_fiscal=consulta_fiscal)
    if fora:
        raise HTTPException(403, detail={"code": "pedido_de_outra_equipe", "pedidos": fora})


async def pacotes_fora_da_cerca(
    session: AsyncSession, user: User, numeros: list[str], *, consulta_fiscal: bool = False,
) -> list[str]:
    """Os pedidos cuja etiqueta a pessoa NÃO imprime: algum item fora das tags ou das lojas dela
    (ou o pedido não achado). 10/12/2026: também a tela Pedidos, para esconder o Imprimir do pedido
    dividido entre armazéns (routers/pedido_expedicao, `restrita`), como o Controle de Estoque."""
    lojas = await _lojas_da_equipe(session, user)
    # O auditor fiscal sem atribuição de galpão já consulta a etiqueta via Notas Fiscais.
    # É um direito independente, apenas de leitura. Um operador mantém a própria cerca.
    fiscal = ((user.permissions or {}).get("notas_fiscais") or {}).get("view") is True
    if consulta_fiscal and fiscal and not tags_da_pessoa(user.stock_tags):
        tags = None
    else:
        tags = _tags_pedidos(user, None)
    if tags is None and lojas is None:
        return []
    itens = (await session.execute(
        select(BlingOrder.numero, pedido_armazem.codigo_de_saida_sql(), BlingOrder.loja)
        .where(BlingOrder.numero.in_(numeros)).distinct()
    )).all()
    centros = await z_do_centro(session) if tags is not None else {}
    encontrados = set()
    impedidos = set()
    for numero, sku, loja in itens:
        encontrados.add(numero)
        if not _item_na_operacao(sku, loja, tags, lojas, centros):
            impedidos.add(numero)
    return [n for n in numeros if n not in encontrados or n in impedidos]


async def pedidos_que_nao_imprimem(
    session: AsyncSession, numeros: list[str],
) -> dict[str, dict[str, str]]:
    """Os pedidos cuja etiqueta NÃO imprime pela situação no espelho do Bling, lida na hora:
    Aguardando cancelamento (83955) ou Cancelado (12). Eduardo, 11/12/2026: "quando o pedido
    estiver em aguardando cancelamento, não pode aparecer para imprimir etiqueta".

    {numero: {"code", "situacao", "nome"}} (bling_situacoes.SITUACOES_SEM_IMPRESSAO). Basta uma
    linha do pedido numa dessas situações (os itens andam juntos no Bling). Pedido fora do
    espelho imprime como antes. Vale para todo mundo, administrador também; a cerca de equipe e
    de tags continua sendo a de `pacotes_fora_da_cerca`. Também a tela Pedidos
    (routers/pedido_expedicao, `nao_imprime`), para trocar o Imprimir pelo nome da situação."""
    if not numeros:
        return {}
    linhas = (await session.execute(
        select(BlingOrder.numero, BlingOrder.situacao)
        .where(
            BlingOrder.numero.in_(numeros),
            BlingOrder.situacao.in_(tuple(SITUACOES_SEM_IMPRESSAO)),
        )
        .distinct()
        .order_by(BlingOrder.numero, BlingOrder.situacao)
    )).all()
    presos: dict[str, dict[str, str]] = {}
    for numero, situacao in linhas:
        code, nome = SITUACOES_SEM_IMPRESSAO[situacao]
        presos.setdefault(numero, {"code": code, "situacao": situacao, "nome": nome})
    return presos


def _tem_a_aba_notas_fiscais(user: User) -> bool:
    """Quem ainda CONSULTA (`carimbar=false`) a etiqueta do pedido em Aguardando cancelamento ou
    Cancelado: só quem abre a aba Notas Fiscais, a auditoria de onde essa consulta sai (permissão
    Notas Fiscais "ver", a mesma de routers/notas_fiscais; administrador sempre). Para o operador
    do armazém a consulta desses pedidos recusa como a impressão: senão bastava escrever
    `?carimbar=false` no endereço para imprimir sem carimbo (revisão de 11/12/2026)."""
    if user.role == UserRole.ADMIN:
        return True
    return ((user.permissions or {}).get("notas_fiscais") or {}).get("view") is True


def _frase_nao_imprime(numero: str, preso: dict[str, str]) -> str:
    if preso["code"] == "pedido_cancelado":
        return f"O pedido {numero} está cancelado: a etiqueta não pode ser impressa."
    return f"O pedido {numero} está em Aguardando cancelamento: a etiqueta não pode ser impressa."


def _pagina_da_recusa(frase: str) -> Response:
    """A recusa no lugar do PDF, para quem abriu a etiqueta numa aba (o botão Imprimir das duas
    telas é um link): a frase numa página, e não o JSON. Mesmo 409, nada carimbado."""
    corpo = (
        '<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">'
        "<title>Etiqueta não impressa</title></head>"
        '<body style="font-family:system-ui,sans-serif;margin:48px;color:#1f2937">'
        '<h1 style="font-size:20px">Etiqueta não impressa</h1>'
        f'<p style="font-size:16px" data-recusa>{_escape_html(frase)}</p>'
        "<p>Nada foi marcado como impresso. Feche esta aba e atualize a lista.</p>"
        "</body></html>"
    )
    return Response(
        content=corpo,
        status_code=409,
        media_type="text/html; charset=utf-8",
        headers={"Cache-Control": "no-store, must-revalidate"},
    )


def _resolve_dates(
    data_inicio: date | None, data_fim: date | None
) -> tuple[date, date]:
    """Both default to today. Caller already received `date` objects."""
    today = datetime.now(_BRT).date()
    return (data_inicio or today, data_fim or today)


# ─── SEÇÃO 1: ESTOQUE ────────────────────────────────────────────────────


def _stock_filter_clause(estoque_filter: str | None):
    """Returns a SQLAlchemy clause against Product.stock for the
    'com' / 'sem' modes. None = no filter (the 'all'/default mode).

    "com estoque" = Product.stock > 0 (virtual; what's available to sell)
    "sem estoque" = Product.stock == 0 OR NULL (out of stock OR never synced)
    """
    if estoque_filter == "com":
        return Product.stock > 0
    if estoque_filter == "sem":
        return or_(Product.stock == 0, Product.stock.is_(None))
    return None  # 'all' or unset


async def _produtos_do_espelho(session, tags, estoque_filter, is_historical):
    where: list = [
        *_active_simple_product_clauses(),
        Product.sku.notlike("%+%"),
        *_baseline_sku_exclusions(Product.sku),
    ]
    if tags is not None:
        # OR across each tag's pattern — operator with [ci, ra] sees
        # products ending in .ci OR .ra.
        where.append(or_(*[_sql_clause_for_tag(Product.sku, t) for t in tags]))
    # Em dia passado o saldo efetivo vem do congelado, então o filtro
    # com/sem-estoque roda em Python (abaixo), sobre o saldo congelado — não
    # no SQL sobre products.stock (ao vivo). Hoje: filtra no SQL, ao vivo.
    stock_clause = _stock_filter_clause(estoque_filter)
    if stock_clause is not None and not is_historical:
        where.append(stock_clause)

    produtos = (
        await session.execute(
            select(
                Product.sku, Product.name,
                Product.stock, Product.reserved_stock,
            )
            .where(and_(*where))
            .order_by(Product.sku)
        )
    ).all()
    return [
        {
            "sku": p.sku, "produto": p.name, "disponivel": int(p.stock or 0),
            "reserva": int(p.reserved_stock or 0),
            "fisico": int(p.stock or 0) + int(p.reserved_stock or 0),
        }
        for p in produtos
    ]


# 11/12/2026 (Eduardo: "para ele está aparecendo Controle de Estoque, era para estar aparecendo
# Pedidos... corrigir urgente"): a tela Controle de Estoque saiu para o pessoal de estoque em 10/12,
# mas a página que já estava aberta no navegador (uma delas desde antes de 08/12) não recarrega
# sozinha e continuou pedindo as listas de lá. Para quem já trabalha na tela Pedidos
# (erp_acesso.operador_de_estoque), as três listas que só a tela antiga pede respondem 409 com o
# aviso: a tela antiga mostra o `code` em vermelho no lugar da lista, e o F5 abre a tela Pedidos. O
# administrador segue com o Controle de Estoque; a etiqueta, o ✓ e o resto (que a tela Pedidos e o
# Estoque também usam) não mudam.
TELA_MUDOU = "A tela mudou: aperte F5 (atualizar a página) para abrir a tela Pedidos."


def _ja_trabalha_na_tela_pedidos(user: User) -> bool:
    return user.role != UserRole.ADMIN and erp_acesso.operador_de_estoque(user)


async def da_tela_antiga(
    user: Annotated[User, Depends(require_permission("controle_estoque", "view"))],
) -> User:
    if _ja_trabalha_na_tela_pedidos(user):
        raise HTTPException(
            409, detail={"code": TELA_MUDOU, "message": TELA_MUDOU, "recarregar": True}
        )
    return user


@router.get("/produtos")
async def list_estoque_produtos(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(da_tela_antiga)],
    data_inicio: date | None = Query(None),
    data_fim: date | None = Query(None),
    tag: str | None = Query(None),  # admin-only override
    estoque_filter: str | None = Query(None, pattern="^(all|com|sem)$"),
) -> dict[str, Any]:
    tags = _resolve_tags(user, tag)
    data_inicio, data_fim = _resolve_dates(data_inicio, data_fim)
    window_start = datetime.combine(data_inicio, time.min, tzinfo=UTC)
    window_end = datetime.combine(data_fim, time.max, tzinfo=UTC)
    # Dia PASSADO (data_fim < hoje SP): a coluna Saldo vem do valor
    # CONGELADO na conferência (stock_checks.saldo_virtual/reserved), não do
    # products.stock ao vivo. Hoje/futuro segue ao vivo. A aba manda
    # data_inicio == data_fim (dia único), então data_fim é o "dia" olhado.
    today = datetime.now(_BRT).date()
    is_historical = data_fim < today

    migrado = pedidos_estoque_catalogo.usa_catalogo(user)
    if migrado and data_fim == today:
        products = await pedidos_estoque_catalogo.da_equipe(
            session, user, tags=tags, estoque_filter=estoque_filter,
        )
    else:
        products = await _produtos_do_espelho(session, tags, estoque_filter, is_historical)

    # Um SKU exclusivo do novo catálogo pode nunca ter existido no espelho do Bling.
    # A fotografia contém o nome, a tag e os saldos do dia, inclusive nulos e decimais.
    fotografias = {}
    if migrado and is_historical:
        stmt = select(StockCheck.estoque_catalogo).where(
            StockCheck.section == "estoque", StockCheck.reference_date == data_fim,
            StockCheck.conferido.is_(True), StockCheck.estoque_catalogo.is_not(None),
        ).order_by(StockCheck.updated_at)
        if not _user_sees_all_checks(user):
            stmt = stmt.where(StockCheck.user_id == user.id)
        centros = await z_do_centro(session) if tags is not None else {}
        for foto in await session.scalars(stmt):
            if _foto_na_cerca(foto, tags, centros):
                fotografias[foto["sku"]] = foto
        if fotografias:
            products = sorted(
                [p for p in products if p["sku"] not in fotografias] + list(fotografias.values()),
                key=lambda p: p["sku"] or "",
            )
    if not products:
        return {
            "data": [],
            "periodo": {"inicio": str(data_inicio), "fim": str(data_fim)},
        }

    skus = [p["sku"] for p in products if p["sku"]]

    # Dia passado: puxa o saldo CONGELADO na conferência daquele dia. Só
    # existe pros SKUs que foram ticados conferido (a rotina confere tudo
    # todo dia → cobertura total). `updated_at` asc: a conferência mais
    # recente sobrescreve no dict (relevante quando o admin/gerente vê as
    # conferências de vários operadores agregadas). Não-admin: só as suas.
    frozen: dict[str, tuple[int, int]] = {}
    if is_historical and skus:
        frozen_where = [
            StockCheck.section == "estoque",
            StockCheck.reference_date == data_fim,
            StockCheck.conferido.is_(True),
            StockCheck.saldo_virtual.isnot(None),
            StockCheck.reference_id.in_(skus),
        ]
        if not _user_sees_all_checks(user):
            frozen_where.append(StockCheck.user_id == user.id)
        frozen_rows = (
            await session.execute(
                select(
                    StockCheck.reference_id,
                    StockCheck.saldo_virtual,
                    StockCheck.reserved,
                )
                .where(and_(*frozen_where))
                .order_by(StockCheck.updated_at.asc())
            )
        ).all()
        frozen = {
            r.reference_id: (int(r.saldo_virtual or 0), int(r.reserved or 0))
            for r in frozen_rows
        }

    movements = (
        await session.execute(
            select(
                StockMovement.id,
                StockMovement.sku,
                StockMovement.tipo,
                StockMovement.quantidade,
                StockMovement.observacao,
                StockMovement.date,
            )
            .where(
                and_(
                    StockMovement.sku.in_(skus),
                    StockMovement.date >= window_start,
                    StockMovement.date <= window_end,
                )
            )
            .order_by(StockMovement.date.asc())
        )
    ).all()

    # Per-SKU buckets of individual entradas and saídas. We expose the
    # full lists so the front-end can render one "{qty} - {obs}" row per
    # entrada (matches what the operator sees in the Bling planilha).
    # `saida_qty_total` is a convenience sum — operators still want the
    # day's total for the saída column.
    by_sku: dict[str, dict[str, Any]] = {}
    for m in movements:
        slot = by_sku.setdefault(
            m.sku,
            {"entradas": [], "saidas": [], "saida_qty_total": 0},
        )
        if m.tipo == "E":
            slot["entradas"].append({
                "movement_id": str(m.id),
                "qty": int(m.quantidade or 0),
                "obs": m.observacao or "",
            })
        elif m.tipo == "S":
            slot["saidas"].append({
                "movement_id": str(m.id),
                "qty": int(m.quantidade or 0),
            })
            slot["saida_qty_total"] += int(m.quantidade or 0)

    check_where = [
        StockCheck.section == "estoque",
        StockCheck.reference_date >= data_inicio,
        StockCheck.reference_date <= data_fim,
    ]
    if migrado and data_fim == today:
        check_where.append(StockCheck.reference_date == today)
    if _user_sees_all_checks(user):
        # Admin: dia conferido se QUALQUER usuário marcou conferido.
        checks_rows = (await session.execute(
            select(
                StockCheck.reference_id,
                func.bool_or(StockCheck.conferido).label("any_conf"),
            )
            .where(and_(*check_where))
            .group_by(StockCheck.reference_id)
        )).all()
        checks = {r.reference_id: bool(r.any_conf) for r in checks_rows}
    else:
        check_where.append(StockCheck.user_id == user.id)
        checks_rows = (await session.execute(
            select(StockCheck.reference_id, StockCheck.conferido).where(and_(*check_where))
        )).all()
        checks = {r.reference_id: bool(r.conferido) for r in checks_rows}

    result: list[dict[str, Any]] = []
    for p in products:
        sku = p["sku"]
        slot = by_sku.get(sku, {})
        congelado = sku in fotografias or sku in frozen
        if sku in frozen and sku not in fotografias:
            virtual, reserved = frozen[sku]
            saldo_fisico = virtual + reserved
        else:
            virtual, reserved, saldo_fisico = p["disponivel"], p["reserva"], p["fisico"]
        if is_historical:
            com_saldo = virtual is not None and virtual > 0
            if (estoque_filter == "com" and not com_saldo) or (estoque_filter == "sem" and com_saldo):
                continue
        result.append({
            "sku": sku,
            "nome": p["produto"],
            "entradas": slot.get("entradas") or [],
            "saidas": slot.get("saidas") or [],
            "saida_qty_total": int(slot.get("saida_qty_total", 0)),
            "saldo_fisico": saldo_fisico,
            "saldo_virtual": virtual,
            "reserva": reserved,
            "conferido": checks.get(sku, False),
            "saldo_congelado": congelado,
        })

    return {
        "data": result,
        "periodo": {"inicio": str(data_inicio), "fim": str(data_fim)},
    }


# ─── SEÇÃO 2: PEDIDOS ────────────────────────────────────────────────────


@router.get("/pedidos")
async def list_estoque_pedidos(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(da_tela_antiga)],
    data_inicio: date | None = Query(None),
    data_fim: date | None = Query(None),
    status_filter: str | None = Query(None, alias="status"),  # enviado | nao_enviado | previsao
    tag: str | None = Query(None),
) -> dict[str, Any]:
    resultado = await itens_do_estoque(session, user, data_inicio, data_fim, status_filter, tag)
    cortados = acesso_colunas.campos_fechados_na_operacao(user)
    if cortados:
        for item in resultado["data"]:
            for campo in cortados:
                item.pop(campo, None)
    return resultado


async def itens_do_estoque(
    session: AsyncSession, user: User, data_inicio: date | None, data_fim: date | None,
    status_filter: str | None, tag: str | None,
) -> dict[str, Any]:
    """Lista pedidos da aba via 3 caminhos paralelos:
      * PREVISÃO: situacao=6 (Em aberto) + corte até AMANHÃ (inclui
        atrasado recente) → badge amarelo. Ainda sem NF/etiqueta; entra na
        lista pra equipe separar o produto antes de a etiqueta liberar
        (ML ~meio-dia); os de corte amanhã são adiantamento.
      * PENDENTE: situacao IN (21, 83965) (Em digitação = etiqueta enviada,
        canônica; 83965 Enviado Etiqueta = legado custom) + sem
        em_andamento_data + criado nos últimos 14 dias (anti-zumbi) → badge
        vermelho.
      * ENVIADO:  situacao IN (21, 83965, 15, 83953, 83957, 545902) +
        em_andamento_data preenchida → badge verde (exceto 21/83965, que
        ficam vermelhos mesmo com data). 83957=Aguardando Devolução e
        545902=Resolvido continuam visíveis: pedido já saiu do estoque,
        fluxo de devolução é tratado em outra aba.
    Qualquer outra combinação fica escondida: `15` sem em_andamento_data
    é anomalia (já atendido, não é "não enviado"); 21/83965 com >14 dias é
    zumbi de webhook perdido; "Em aberto" com >2 dias é pedido-problema;
    outras situações custom não pertencem ao fluxo. Data de referência:
    ship date se confirmado, senão HOJE (BRT) — pendente e previsão
    "fixam" no dia atual e aparecem todo dia até avançar."""
    # Gerente de etiquetas: sem cerca de tag AQUI (e só aqui — o /produtos
    # e o /envios continuam passando por _resolve_tags).
    tags = _tags_pedidos(user, tag)
    # Equipe de vendas (30/10/2026): só as lojas da equipe, por cima da tag.
    lojas = await _lojas_da_equipe(session, user)
    cerca_equipe = _na_equipe(BlingOrder.loja, lojas)
    data_inicio, data_fim = _resolve_dates(data_inicio, data_fim)

    # HOJE em BRT — usado tanto no corte anti-zumbi quanto no "pin" da
    # data efetiva dos pendentes. BRT explícito (não func.now()::date,
    # que daria a data UTC e divergiria do filtro à noite).
    today_brt = datetime.now(_BRT).date()

    pendente_clause = and_(
        BlingOrder.situacao.in_(_SITUACOES_ENVIADO_ETIQUETA),
        BlingOrder.em_andamento_data.is_(None),
        cast(BlingOrder.data, Date) >= today_brt - timedelta(days=_PENDENTE_MAX_AGE_DIAS),
    )
    enviado_clause = and_(
        # Blocklist: visível se tem data de envio e não é cancelamento/
        # pré-envio. 21/83965 (etiqueta provisória) seguem visíveis aqui,
        # badge vermelho.
        BlingOrder.situacao.notin_(_SITUACAO_NAO_ENVIADO),
        BlingOrder.em_andamento_data.isnot(None),
    )
    # Janela do corte em BRT: [hoje - atraso_max 00:00, hoje + 1 + futuro_max
    # 00:00) — pega atrasado recente, HOJE e AMANHÃ.
    # Comparação direta timestamptz vs literal tz-aware: NULL fica fora.
    _fim_janela_brt = datetime.combine(
        today_brt + timedelta(days=1 + _PREVISAO_CORTE_FUTURO_MAX_DIAS),
        time.min,
        tzinfo=_BRT,
    )
    _corte_min_brt = datetime.combine(
        today_brt - timedelta(days=_PREVISAO_CORTE_ATRASO_MAX_DIAS), time.min, tzinfo=_BRT
    )
    previsao_clause = and_(
        # Em aberto = previsão do dia (badge amarelo). Sem exigir
        # em_andamento_data (situação 6 é pré-emissão, o campo é nulo).
        BlingOrder.situacao == _SITUACAO_EM_ABERTO,
        # Corte de despacho até AMANHÃ ("despachar até" do marketplace) —
        # inclui atrasado recente, hoje e amanhã (adiantamento); corte
        # depois de amanhã ou sem deadline capturado → fora. Janela pelo
        # CORTE, não pela criação (pedido de sexta com corte segunda é
        # previsão legítima).
        BlingOrder.marketplace_ship_deadline >= _corte_min_brt,
        BlingOrder.marketplace_ship_deadline < _fim_janela_brt,
    )
    where: list = [or_(pendente_clause, enviado_clause, previsao_clause)]
    if cerca_equipe is not None:
        where.append(cerca_equipe)

    # Data de referência: ship date se confirmado, senão HOJE (BRT).
    effective_date = func.coalesce(BlingOrder.em_andamento_data, today_brt)
    where.append(effective_date >= data_inicio)
    where.append(effective_date <= data_fim)

    # Filtros por status — alinhado com o `status` do payload (que é por
    # situacao, não por em_andamento_data). `nao_enviado` = badge vermelho =
    # situacao IN (21, 83965) (Em digitação = etiqueta enviada; 83965 legado
    # — agência ainda não confirmou), INDEPENDENTE de ter ou não
    # em_andamento_data carimbada (o sync de etiqueta já carimba a data
    # provisória). Filtrar por em_andamento_data IS NULL aqui escondia os
    # 21/83965 com data — operador via 108 no
    # contador mas tabela vazia no filtro "não enviado".
    # Etiqueta já no sistema (nf_etiqueta_arquivo, por numero)? Um "Em
    # aberto" estagnado pode JÁ ter etiqueta: o sync da situação roda a
    # cada ~2h e o Bling anda na frente (caso 291919 — badge "Previsão"
    # com botão Imprimir do lado, Eduardo 2026-08-24). A etiqueta é prova
    # de que a fase de previsão acabou → conta como vermelho.
    # length(blob) > 0: a linha pode existir SÓ com a NF (o /agent/nf cria
    # placeholder com blob vazio quando a NF chega antes da etiqueta — caso
    # cairo 2026-08-31, 9 pedidos ML de 29/08). Etiqueta vazia NÃO conta:
    # sem o filtro a tela promete etiqueta, e o lote/impressão devolve 404.
    tem_etiqueta = (
        select(NfEtiquetaArquivo.pedido_bling)
        .where(
            NfEtiquetaArquivo.pedido_bling == BlingOrder.numero,
            func.length(NfEtiquetaArquivo.blob) > 0,
        )
        .exists()
    )
    if status_filter == "previsao":
        # Amarelo = Em aberto AINDA SEM etiqueta.
        where.append(BlingOrder.situacao == _SITUACAO_EM_ABERTO)
        where.append(~tem_etiqueta)
        order_by = effective_date.desc()
    elif status_filter == "nao_enviado":
        # Vermelho = 21/83965 OU o 6 estagnado cuja etiqueta já chegou.
        where.append(
            or_(
                BlingOrder.situacao.in_(_SITUACOES_ENVIADO_ETIQUETA),
                and_(BlingOrder.situacao == _SITUACAO_EM_ABERTO, tem_etiqueta),
            )
        )
        order_by = effective_date.desc()
    elif status_filter == "enviado":
        # Verde = enviado confirmado (exclui cancelamento/pré-envio E a
        # etiqueta provisória 21/83965).
        where.append(BlingOrder.situacao.notin_(_SITUACAO_NAO_VERDE))
        order_by = BlingOrder.em_andamento_data.desc()
    else:
        # status='todos' ou None → mostra ambos, sort por effective_date.
        order_by = effective_date.desc()

    if tags is not None:
        where.append(
            await _filtro_itens_de_pedido(
                session, pedido_armazem.codigo_de_saida_sql(), tags, where
            )
        )

    orders = (
        await session.execute(
            select(BlingOrder).where(and_(*where)).order_by(order_by)
        )
    ).scalars().all()
    # O item que chegou sem o armazém no código: o armazém que a reserva escolheu para ele.
    escolhas = await pedido_armazem.mapa(session, {o.bling_id for o in orders})

    # Build a bling_store_id → "Plataforma loja" map for every store
    # referenced by the result set. One query, no N+1. Falls back to the
    # raw ID string when the lookup misses (rare — manual data, etc).
    store_ids: set[int] = set()
    for o in orders:
        try:
            store_ids.add(int(o.loja))
        except (TypeError, ValueError):
            continue
    store_name_by_id: dict[int, str] = {}
    if store_ids:
        rows = (
            await session.execute(
                select(Store.bling_store_id, Integration.name, Integration.platform)
                .join(Integration, Integration.id == Store.integration_id, isouter=True)
                .where(Store.bling_store_id.in_(store_ids))
            )
        ).all()
        for r in rows:
            try:
                bsid = int(r.bling_store_id)
            except (TypeError, ValueError):
                continue
            plat = (r.platform.value if hasattr(r.platform, "value") else str(r.platform or "")).strip()
            label = (r.name or "").strip()
            if plat and label:
                store_name_by_id[bsid] = f"{plat.upper()} {label}"
            elif label:
                store_name_by_id[bsid] = label

    order_ids = [str(o.id) for o in orders]
    checks_map: dict[str, dict[str, Any]] = {}
    if order_ids:
        check_where = [
            StockCheck.section == "pedido",
            StockCheck.reference_id.in_(order_ids),
        ]
        if _user_sees_all_checks(user):
            # Admin: conferido se QUALQUER usuário marcou; observações
            # de todos concatenadas.
            checks_rows = (await session.execute(
                select(
                    StockCheck.reference_id,
                    func.bool_or(StockCheck.conferido).label("any_conf"),
                    func.string_agg(StockCheck.observacao, " | ").label("observacao"),
                )
                .where(and_(*check_where))
                .group_by(StockCheck.reference_id)
            )).all()
            for r in checks_rows:
                checks_map[r.reference_id] = {
                    "conferido": bool(r.any_conf),
                    "observacao": r.observacao,
                }
        else:
            check_where.append(StockCheck.user_id == user.id)
            checks_rows = (await session.execute(
                select(StockCheck.reference_id, StockCheck.conferido, StockCheck.observacao)
                .where(and_(*check_where))
            )).all()
            for r in checks_rows:
                checks_map[r.reference_id] = {
                    "conferido": bool(r.conferido),
                    "observacao": r.observacao,
                }

    # Etiqueta transformada disponível? (landing zone da NF automática — a
    # etapa de visualização grava o blob em nf_etiqueta_arquivo por pedido).
    # Uma query, chaveada por pedido_bling (= o.numero). O botão "Imprimir
    # Etiqueta" só aparece/habilita quando existe blob pro pedido.
    # `created_at` = quando a etiqueta chegou (a linha nasce com o blob). A tela
    # mostra a hora pra o operador saber há quanto tempo está pronta pra imprimir.
    numeros = {o.numero for o in orders if o.numero}
    etiquetas_por_pedido: dict[str, datetime] = {}
    # Quando a etiqueta já foi impressa (NULL = nunca). É o que segura a
    # duplicidade na impressão em lote: a tela marca "Impressa" e o operador
    # deixa de selecionar de novo sem querer.
    impressa_por_pedido: dict[str, datetime] = {}
    # Pedidos que também levam a NF de 100% DENTRO DA CAIXA (28/09/2026): a
    # tela avisa ao lado do Imprimir qual página é a da caixa.
    com_nf_caixa: set[str] = set()
    if numeros:
        et_rows = (
            await session.execute(
                select(
                    NfEtiquetaArquivo.pedido_bling,
                    NfEtiquetaArquivo.created_at,
                    NfEtiquetaArquivo.impressa_em,
                    (func.coalesce(func.length(NfEtiquetaArquivo.nf_caixa_pdf), 0) > 0).label("tem_nf_caixa"),
                ).where(
                    NfEtiquetaArquivo.pedido_bling.in_(numeros),
                    # Placeholder só-NF (blob vazio) não é etiqueta: sem esse
                    # filtro a coluna Etiqueta mostrava hora e o Imprimir
                    # devolvia 404 ("Não foi possível gerar o lote").
                    func.length(NfEtiquetaArquivo.blob) > 0,
                )
            )
        ).all()
        etiquetas_por_pedido = {r.pedido_bling: r.created_at for r in et_rows}
        impressa_por_pedido = {
            r.pedido_bling: r.impressa_em for r in et_rows if r.impressa_em
        }
        com_nf_caixa = {r.pedido_bling for r in et_rows if r.tem_nf_caixa}

    # Papel de PREVISÃO já impresso? (previsao_impressa, por numero — o 🖨
    # da aba carimba via POST /pedidos/previsoes/impressas). A tela mostra a
    # hora ao lado do selo amarelo: quem já saiu no papel não é separado de
    # novo (Eduardo, 2026-08-26).
    previsao_impressa_por_pedido: dict[str, datetime] = {}
    if numeros:
        pi_rows = (
            await session.execute(
                select(
                    PrevisaoImpressa.pedido_bling, PrevisaoImpressa.impressa_em
                ).where(PrevisaoImpressa.pedido_bling.in_(numeros))
            )
        ).all()
        previsao_impressa_por_pedido = {r.pedido_bling: r.impressa_em for r in pi_rows}

    # Pedido que sai de 2+ armazéns (itens com tags de armazém diferentes).
    # A tela avisa "Atenção: estoque compartilhado" ao clicar em imprimir a
    # etiqueta. Consulta SEM a cerca de tag de propósito: o operador cercado
    # só vê o próprio item na listagem, mas o aviso precisa considerar o
    # pedido inteiro.
    compartilhado_por_pedido: set[str] = set()
    etiquetas_restritas: set[str] = set()
    if numeros:
        sku_rows = (
            await session.execute(
                select(BlingOrder.numero, pedido_armazem.codigo_de_saida_sql(), BlingOrder.loja)
                .where(BlingOrder.numero.in_(numeros))
                .distinct()
            )
        ).all()
        tags_por_pedido: dict[str, set[str]] = {}
        do_centro = await z_do_centro(session)
        tags_autorizadas = _tags_pedidos(user, None)
        for num, sku, loja in sku_rows:
            if not _item_na_operacao(sku, loja, tags_autorizadas, lojas, do_centro):
                etiquetas_restritas.add(num)
            t = _classify_sku_tag(sku, do_centro)
            if t:
                tags_por_pedido.setdefault(num, set()).add(t)
        compartilhado_por_pedido = {
            n for n, ts in tags_por_pedido.items() if len(ts) >= 2
        }

    # Vídeo da embalagem: pedido com MAIS DE 1 APARELHO pede vídeo — soma
    # dos itens do pedido INTEIRO (2 do mesmo SKU ou 2 produtos diferentes na
    # mesma caixa), sem a cerca de tag, como o compartilhado. Acessório
    # (fone/brinde do kit) não conta: ver `unidades_de_aparelho`.
    # O link salvo pelo botão "Vídeo" da aba fica em estoque_pedido_video.
    unidades_por_pedido: dict[str, int] = {}
    video_por_pedido: dict[str, dict[str, Any]] = {}
    if numeros:
        un_rows = (
            await session.execute(
                select(
                    BlingOrder.numero,
                    unidades_de_aparelho(),
                )
                .where(BlingOrder.numero.in_(numeros))
                .group_by(BlingOrder.numero)
            )
        ).all()
        unidades_por_pedido = {n: int(u or 0) for n, u in un_rows}
        video_por_pedido = await _videos_por_pedido(session, numeros)

    # Hora do ENVIO (coluna "Envio" da tela): instante em que o pedido entrou
    # na situação 15 ("em andamento"), lido do ledger bling_envio_evento
    # (trigger de banco — migration 0156). Pedido antigo (pré-ledger) não tem
    # evento → enviado_em fica null e a tela cai no rótulo "Enviado" de
    # sempre. MIN() porque o ledger tem grão de item; todos os itens do
    # pedido entram em 15 no mesmo instante.
    enviado_em_por_bling_id: dict[int, datetime] = {}
    bling_ids = {o.bling_id for o in orders if o.bling_id}
    if bling_ids:
        ev_rows = (
            await session.execute(
                select(
                    BlingEnvioEvento.bling_id,
                    func.min(BlingEnvioEvento.occurred_at).label("occurred_at"),
                )
                .where(BlingEnvioEvento.bling_id.in_(bling_ids))
                .group_by(BlingEnvioEvento.bling_id)
            )
        ).all()
        enviado_em_por_bling_id = {r.bling_id: r.occurred_at for r in ev_rows}

    # Chamado de atraso na postagem (lote) por pedido — coluna "Chamado".
    from app.services import chamados_atraso as _chamados_atraso

    chamado_atraso_por_pedido = await _chamados_atraso.chamados_por_pedido(
        session, [o.numero for o in orders if o.numero]
    )
    # Pedido Flex (projeto Flex, 02/10/2026): sai de São Bernardo (.sp) e é
    # entregue no mesmo dia ou no seguinte — a tela põe o selo "Flex" para a
    # separação não pegar a peça de outro lugar. Uma consulta por fonte, por
    # bling_id (grão de pedido: todas as linhas do pedido mostram igual).
    # Só para quem vê o Flex (`flex_config.pode_ver`); os outros não veem o selo.
    from app.services import flex_config as _flex_config
    from app.services import flex_envio as _flex_envio
    from app.services import flex_pedido_tag as _flex_pedido_tag

    flex_bling_ids = (
        await _flex_envio.bling_ids_flex(
            session, {o.bling_id: o.numero for o in orders if o.bling_id}
        )
        if _flex_config.pode_ver(user)
        else set()
    )
    flex_saidas = await _flex_pedido_tag.saidas(
        session, {o.numero for o in orders if o.bling_id in flex_bling_ids}
    )
    # Prazo do ML de agência que saiu da AGENDA DA CONTA (dono, 30/11/2026):
    # o "vendido até / envie até" do dia vira a dica do "envio dd/mm hh:mm".
    # Só quando o prazo gravado no pedido é o mesmo que a agenda deu. A dica é
    # só texto: num SAVEPOINT, e qualquer falha (a 0536 que não subiu, o banco
    # ocupado) fica sem dica — nunca derruba a aba Pedidos.
    from app.services import ml_agenda_envio as _ml_agenda

    agenda_por_bling_id: dict[int, dict[str, str]] = {}
    try:
        async with session.begin_nested():
            agenda_por_bling_id = await _ml_agenda.dicas_dos_prazos(
                session,
                {o.bling_id: o.marketplace_ship_deadline for o in orders if o.bling_id},
            )
    except Exception as e:  # noqa: BLE001
        logger.warning("estoque_pedidos_dica_agenda_falhou", err=type(e).__name__)
        agenda_por_bling_id = {}
    result: list[dict[str, Any]] = []
    for o in orders:
        check = checks_map.get(str(o.id), {"conferido": False, "observacao": None})
        bling_store_id: int | None = None
        try:
            bling_store_id = int(o.loja) if o.loja else None
        except (TypeError, ValueError):
            bling_store_id = None
        loja_name = (
            store_name_by_id.get(bling_store_id) if bling_store_id is not None else None
        ) or (o.loja or "")
        # Coluna "DATA ENVIO" na tela: SEMPRE a data de criação do pedido
        # (= quando o cliente comprou no marketplace). NÃO confundir com a
        # data em que o pedido aparece no filtro — isso é `effective_date`
        # na query (COALESCE(em_andamento_data, hoje)). `data_envio`
        # continua no JSON pra quem quiser o ship date confirmado.
        data_criacao = o.data.date() if o.data else None
        result.append({
            "id": str(o.id),
            "data": data_criacao.isoformat() if data_criacao else None,
            "data_pedido": o.data.isoformat() if o.data else None,
            "data_envio": o.em_andamento_data.isoformat() if o.em_andamento_data else None,
            "pedido_bling": o.numero,
            "pedido_marketplace": o.numeroloja,
            "loja": loja_name,
            # Nome de quem comprou (destinatário do pedido no Bling). Usado
            # na coluna Cliente da aba Pedidos e no relatório imprimível.
            "cliente": o.nome_destinatario,
            "sku": o.item_codigo,
            # O código com o armazém de onde o item sai (igual ao `sku` quando ele já traz).
            "sku_saida": pedido_armazem.codigo_de_saida(escolhas, o.bling_id, o.item_codigo),
            "produto": o.item_descricao,
            "quantidade": quantidade_da_linha(o),
            # Badge por situacao (não por em_andamento_data), via blocklist:
            #   - amarelo: 6 (Em aberto — previsão do dia) E SEM etiqueta
            #     no sistema. Se a etiqueta já chegou, o Bling está na
            #     frente do sync (~2h) e o pedido cai no vermelho — não
            #     pode ter "Previsão" com botão Imprimir do lado (291919).
            #   - vermelho: 21 (Em digitação = etiqueta gerada, agência não
            #     confirmou; 83965 = legado) e situações de cancelamento/
            #     pré-envio (_SITUACAO_NAO_VERDE).
            #   - verde: todo o resto que tem data de envio — inclui
            #     Entregue, Resolvido, Aguardando Devolução, Manutenção,
            #     Problemas, Perdimento (foram enviados no dia).
            "status": "previsao"
            if (
                o.situacao == _SITUACAO_EM_ABERTO
                and o.numero not in etiquetas_por_pedido
            )
            else "nao_enviado"
            if o.situacao in _SITUACAO_NAO_VERDE
            else "enviado",
            "conferido": check["conferido"],
            "observacao": check["observacao"],
            "bling_id": o.bling_id,
            "etiqueta_disponivel": o.numero in etiquetas_por_pedido and o.numero not in etiquetas_restritas,
            "etiqueta_restrita": o.numero in etiquetas_restritas,
            # A impressão leva também a NF de 100% (última página) que vai
            # dentro da caixa — a tela avisa; o papel não tem marca.
            "nf_caixa": bool(o.numero) and o.numero in com_nf_caixa,
            # Pedido dividido entre armazéns — a tela pede confirmação
            # ("Atenção: estoque compartilhado") antes de imprimir.
            "estoque_compartilhado": (
                bool(o.numero) and o.numero in compartilhado_por_pedido
            ),
            # Envio Flex (ML Envios Flex / Shopee Entrega Direta): selo na tela.
            "flex": bool(o.bling_id) and o.bling_id in flex_bling_ids,
            **({"flex_saida": flex_saidas[o.numero]} if o.numero in flex_saidas else {}),
            # Pede vídeo da embalagem (mais de 1 unidade no pedido) e o link
            # já salvo (null = ainda sem vídeo). Grão de pedido: todas as
            # linhas do mesmo pedido mostram o mesmo.
            "pede_video": pede_video(
                unidades_por_pedido[o.numero]
                if o.numero in unidades_por_pedido
                else 0
                if eh_acessorio(o.item_codigo, o.item_descricao)
                else quantidade_da_linha(o)
            ),
            "video": video_por_pedido.get(o.numero) if o.numero else None,
            "etiqueta_em": (
                etiquetas_por_pedido[o.numero].isoformat()
                if o.numero in etiquetas_por_pedido
                else None
            ),
            "etiqueta_impressa_em": (
                impressa_por_pedido[o.numero].isoformat()
                if o.numero in impressa_por_pedido
                else None
            ),
            # Instante em que o envio confirmou (entrada na situação 15,
            # via ledger). Null: pedido não enviado ou anterior ao ledger.
            "enviado_em": (
                enviado_em_por_bling_id[o.bling_id].isoformat()
                if o.bling_id and o.bling_id in enviado_em_por_bling_id
                else None
            ),
            # "Despachar até" prometido ao marketplace (horário de corte do
            # pedido), capturado pelo sweep de envio direto da API de cada
            # plataforma. ISO tz-aware (UTC) ou null. A tela só mostra
            # quando status != enviado.
            # Chamado de atraso na postagem aberto em lote pela própria aba
            # (services/chamados_atraso): nº/protocolo, canal e status da abertura.
            "chamado_atraso": chamado_atraso_por_pedido.get(o.numero) if o.numero else None,
            "ship_deadline": (
                o.marketplace_ship_deadline.isoformat()
                if o.marketplace_ship_deadline
                else None
            ),
            # {"vendido_ate": "08:00", "envie_ate": "13:00"} quando o prazo saiu
            # da agenda de envio da conta no ML; null nos outros (SLA, outras
            # plataformas). A tela põe na dica e não aplica a folga do 23:59.
            "ship_deadline_agenda": (
                agenda_por_bling_id.get(int(o.bling_id)) if o.bling_id else None
            ),
            # Quando o papel de previsão deste pedido saiu na impressora
            # (null = nunca). A tela mostra "🖨 HH:MM" sob o selo amarelo.
            "previsao_impressa_em": (
                previsao_impressa_por_pedido[o.numero].isoformat()
                if o.numero and o.numero in previsao_impressa_por_pedido
                else None
            ),
        })

    # Atrasados (INDEPENDENTE do filtro de data): pedidos com etiqueta
    # gerada em dia PASSADO e ainda não confirmados pela agência
    # (situacao IN (21, 83965) + em_andamento_data preenchida < hoje). O
    # effective_date desses é a própria em_andamento_data (passada), então
    # eles NÃO aparecem no filtro de hoje — por isso a contagem vem à
    # parte. O chip "atrasados" no topo da aba os mostra quando o operador
    # está no dia de hoje. Respeita o filtro de tag e a equipe (mesma regra
    # da lista).
    atr_where: list = [
        BlingOrder.situacao.in_(_SITUACOES_ENVIADO_ETIQUETA),
        BlingOrder.em_andamento_data.isnot(None),
        BlingOrder.em_andamento_data < today_brt,
        BlingOrder.bling_id.isnot(None),
    ]
    if cerca_equipe is not None:
        atr_where.append(cerca_equipe)
    if tags is not None:
        atr_where.append(
            await _filtro_itens_de_pedido(
                session, pedido_armazem.codigo_de_saida_sql(), tags, atr_where
            )
        )
    atrasados_rows = (await session.execute(
        select(
            BlingOrder.em_andamento_data,
            func.count(func.distinct(BlingOrder.bling_id)),
        )
        .where(and_(*atr_where))
        .group_by(BlingOrder.em_andamento_data)
    )).all()
    atrasados = sorted(
        ({"date": d.isoformat(), "count": int(n)} for d, n in atrasados_rows if d),
        key=lambda x: x["date"],
    )

    return {
        "data": result,
        "periodo": {"inicio": str(data_inicio), "fim": str(data_fim)},
        "atrasados": atrasados,
        # Lista cercada pela equipe de vendas? (None = não; a tela avisa.)
        "equipe": _equipe_out(user, lojas),
    }


def _picking_para_impressao(
    pdf: bytes,
    pedido: str,
    itens: list[ItemDeclaracao],
    *,
    shopee: bool,
    plataforma: str | None = None,
) -> bytes:
    """Rodapé de picking da cópia impressa com os itens ATUAIS do Bling
    (09/11/2026): o rodapé que já está no blob é realinhado (troca depois da
    subida) e, em pedido da Shopee, a etiqueta antiga sem rodapé (subida entre
    04/08 e hoje, quando o transform só apagava) ganha um — sem #ref/Deadline,
    só onde o transform apagou um rodapé (layout da Shopee que nunca teve,
    como o de DANFE no pé, fica sem) e se a faixa de baixo da etiqueta
    estiver vazia. Qualquer falha imprime como estava.

    12/11/2026: Amazon (e o SEDEX do Melhor Envio do pedido Amazon), TikTok e
    Carrefour ganham o rodapé na faixa em branco do pé
    (`escrever_picking_livre`, sem Deadline). ML e o resto: nada muda."""
    try:
        rodape = ler_picking(pdf)
        if rodape is None and not shopee:
            if plataforma not in PLATAFORMAS_LIVRES:
                return pdf  # ML/Temu/Magalu: nada a fazer
            novo, status, detalhe = escrever_picking_livre(pdf, itens, plataforma=plataforma)
        else:
            novo, status, detalhe = escrever_picking(
                pdf, itens, rodape, criar_se_faltar=shopee
            )
    except Exception as exc:  # noqa: BLE001 — nunca trava a impressão
        novo, status, detalhe = pdf, "erro", f"{type(exc).__name__}: {exc}"[:300]
    # 'igual' (blob já alinhado) e 'sem_rodape' (TikTok, ML, Amazon, Shopee
    # sem rastro do rodapé apagado ou com a faixa ocupada) são o normal e não
    # logam.
    log = {"pedido": pedido, "status": status, "detalhe": detalhe, "origem": "impressao"}
    if status == "erro":
        logger.warning("nf_etiqueta_picking", **log)
    elif status not in ("igual", "sem_rodape"):
        logger.info("nf_etiqueta_picking", **log)
    return novo


def _declaracao_temu_impressao(
    pdf: bytes, pedido: str, temu: PedidoTemu, itens: list[ItemDeclaracao]
) -> bytes:
    """Etiqueta da Temu (Anjun) gravada SEM a declaração de conteúdo — a
    consulta dos itens falhou ou voltou vazia na subida (18/11/2026): a cópia
    impressa ganha a página com os itens de agora (o blob não é regravado).
    `acrescentar_declaracao` só mexe na etiqueta da Anjun e nunca levanta."""
    novo, status, detalhe = acrescentar_declaracao(pdf, temu, itens)
    log = {"pedido": pedido, "status": status, "detalhe": detalhe, "origem": "impressao"}
    if status == "erro":
        logger.warning("nf_etiqueta_declaracao_temu", **log)
    elif status == "ok":
        logger.info("nf_etiqueta_declaracao_temu", **log)
    return novo


def _pdf_para_impressao(
    row: NfEtiquetaArquivo,
    itens: list[ItemDeclaracao] | None = None,
    *,
    shopee: bool = False,
    plataforma: str | None = None,
    temu: PedidoTemu | None = None,
) -> bytes:
    """PDF final de UM pedido: etiqueta, ou etiqueta + NF quando é correios.

    06/11/2026: antes de tudo, a DECLARAÇÃO DE CONTEÚDO do blob guardado é
    alinhada com os `itens` atuais do pedido no Bling (troca feita depois da
    subida). Só a cópia que vai pra impressora muda — o blob NÃO é regravado —
    e só a página da etiqueta: as NFs juntadas são documento fiscal e ficam
    como estão. Qualquer falha imprime o blob como está.

    09/11/2026: depois da declaração, o RODAPÉ DE PICKING da etiqueta (Shopee)
    sai com o SKU/quantidade dos mesmos `itens` (`_picking_para_impressao`;
    `shopee` = o pedido é da Shopee e pode ganhar rodapé se o blob não tem).

    A presença de `nf_pdf` é o sinal do fluxo correios/ML (não aceita declaração
    de conteúdo, vai a NF junto). Falha na junção degrada pra só a etiqueta —
    melhor imprimir a etiqueta sozinha do que travar o despacho. SÓ a etiqueta é
    redimensionada pro tamanho térmico (104,23×152,4mm); a NF fica no tamanho
    original (pedido do usuário, 28/08). Falha no resize degrada pro blob cru.

    28/09/2026: depois da NF de 1% vem a de 100% que vai DENTRO DA CAIXA
    (`nf_caixa_pdf`), sem nenhuma marca no papel — quem avisa é a tela. Cada
    junção degrada sozinha: falhar a da caixa não tira a de 1%.

    18/11/2026: pedido TEMU (`temu`) cuja etiqueta da Anjun foi gravada sem a
    declaração (`sem_declaracao`) ganha a página na cópia impressa
    (`_declaracao_temu_impressao`) — exceto no fluxo com NF juntada.
    """
    base = row.blob
    if itens:
        try:
            base, status, detalhe = reescrever_declaracao(row.blob, itens)
        except Exception as exc:  # noqa: BLE001 — nunca trava a impressão
            base, status, detalhe = row.blob, "erro", f"{type(exc).__name__}: {exc}"[:300]
        # 'igual' (blob já alinhado) e 'sem_declaracao' (Amazon, SEDEX) são o
        # normal e não logam. 'ok' aqui = o blob guardado estava com item velho
        # (troca depois da subida, ou etiqueta de antes desta regra).
        log = {
            "pedido": row.pedido_bling, "status": status,
            "detalhe": detalhe, "origem": "impressao",
        }
        if status == "erro":
            logger.warning("nf_etiqueta_declaracao", **log)
        elif status not in ("igual", "sem_declaracao"):
            logger.info("nf_etiqueta_declaracao", **log)
        if status == "sem_declaracao" and temu is not None and not row.nf_pdf:
            base = _declaracao_temu_impressao(base, row.pedido_bling, temu, itens)
        base = _picking_para_impressao(
            base, row.pedido_bling, itens, shopee=shopee, plataforma=plataforma
        )
    try:
        pdf = redimensionar_para_etiqueta(base)
    except EtiquetaJuntarError:
        logger.warning(
            "nf_etiqueta_redimensionar_falhou", pedido_bling=row.pedido_bling
        )
        pdf = base
    for evento, nota in (
        ("nf_etiqueta_juntar_falhou", row.nf_pdf),
        ("nf_etiqueta_juntar_caixa_falhou", row.nf_caixa_pdf),
    ):
        if not nota:
            continue
        try:
            pdf = juntar_etiqueta_nf(pdf, nota)
        except EtiquetaJuntarError:
            logger.warning(evento, pedido_bling=row.pedido_bling)
    return pdf


class PrevisoesImpressasIn(BaseModel):
    """Pedidos cujo papel de previsão acabou de sair na impressora."""

    pedidos: list[str] = Field(min_length=1)


@router.post("/pedidos/previsoes/impressas")
async def marcar_previsoes_impressas(
    payload: PrevisoesImpressasIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("controle_estoque", "view"))],
) -> dict[str, Any]:
    """Carimba "papel de previsão impresso" nos pedidos (upsert por numero).

    Chamado pelo front logo depois do 🖨 do relatório de previsões abrir o
    diálogo de impressão. Reimpressão re-carimba `impressa_em` (a tela mostra
    sempre a última). Permissão "view" de propósito: quem consegue ver e
    imprimir o papel pode carimbar — não é edição de dado de negócio.
    """
    numeros = sorted({(n or "").strip() for n in payload.pedidos} - {""})
    # O papel já saiu: carimbe só os pedidos que ainda estão no escopo da pessoa.
    dentro = await _numeros_visiveis_operacao(session, user, numeros)
    numeros = [n for n in numeros if n in dentro]
    if not numeros:
        return {"marcados": 0}
    stmt = (
        pg_insert(PrevisaoImpressa)
        .values([{"pedido_bling": n} for n in numeros])
        .on_conflict_do_update(
            index_elements=["pedido_bling"],
            set_={"impressa_em": func.now()},
        )
    )
    await session.execute(stmt)
    await session.commit()
    return {"marcados": len(numeros)}


class EtiquetasLoteIn(BaseModel):
    """Pedidos selecionados na aba Pedidos pra imprimir de uma vez."""

    pedidos: list[str] = Field(min_length=1)
    # Anexa o relatório de conferência como últimas páginas do PDF
    # (etiquetas em cima, relatório embaixo — um documento só).
    incluir_relatorio: bool = False
    # 16/12/2026: em vez do PDF, a resposta é o endereço para baixá-lo (services/pdf_para_baixar).
    guardar: bool = False


async def _linhas_relatorio(
    session: AsyncSession, pedidos: list[str], user: User,
) -> list[dict[str, Any]]:
    """Monta as linhas do relatório dos pedidos (1 linha por item).

    Reconsulta o banco em vez de confiar na tela: o PDF impresso é o
    documento de conferência, então tem que refletir o que está gravado.
    Ordena por cliente (é assim que o operador separa os pacotes).
    """
    orders = (
        await session.execute(
            select(BlingOrder)
            .where(BlingOrder.numero.in_(pedidos))
            .order_by(
                BlingOrder.nome_destinatario,
                BlingOrder.numero,
                BlingOrder.item_index,
            )
        )
    ).scalars().all()
    tags = _tags_pedidos(user, None)
    lojas = await _lojas_da_equipe(session, user)
    if tags is not None or lojas is not None:
        centros = await z_do_centro(session) if tags is not None else {}
        escolhas = await pedido_armazem.mapa(session, {o.bling_id for o in orders})
        orders = [
            o for o in orders
            if _item_na_operacao(
                pedido_armazem.codigo_de_saida(escolhas, o.bling_id, o.item_codigo),
                o.loja, tags, lojas, centros,
            )
        ]
    if not orders:
        return []

    store_ids: set[int] = set()
    for o in orders:
        try:
            store_ids.add(int(o.loja))
        except (TypeError, ValueError):
            continue
    store_name_by_id: dict[int, str] = {}
    if store_ids:
        for r in (
            await session.execute(
                select(Store.bling_store_id, Integration.name, Integration.platform)
                .join(Integration, Integration.id == Store.integration_id, isouter=True)
                .where(Store.bling_store_id.in_(store_ids))
            )
        ).all():
            try:
                bsid = int(r.bling_store_id)
            except (TypeError, ValueError):
                continue
            plat = (
                r.platform.value if hasattr(r.platform, "value") else str(r.platform or "")
            ).strip()
            label = (r.name or "").strip()
            if plat and label:
                store_name_by_id[bsid] = f"{plat.upper()} {label}"
            elif label:
                store_name_by_id[bsid] = label

    linhas: list[dict[str, Any]] = []
    for o in orders:
        try:
            bsid = int(o.loja) if o.loja else None
        except (TypeError, ValueError):
            bsid = None
        # Corte só interessa em pedido ainda não enviado — igual à tela.
        corte = ""
        if o.marketplace_ship_deadline and o.situacao in _SITUACAO_NAO_VERDE:
            dl = o.marketplace_ship_deadline.astimezone(_BRT)
            corte = f"corte {dl.strftime('%d/%m %H:%M')}"
        linhas.append({
            "data_envio": o.em_andamento_data.isoformat() if o.em_andamento_data else "",
            "loja": (store_name_by_id.get(bsid) if bsid is not None else None) or (o.loja or ""),
            "corte": corte,
            # O nº da plataforma; sem ele (balcão, pedido interno), o nº que a venda já tem.
            "pedido_marketplace": o.numeroloja or o.numero or "",
            "cliente": o.nome_destinatario or "",
            "sku": o.item_codigo or "",
            "quantidade": quantidade_da_linha(o),
            "produto": o.item_descricao or "",
        })
    return linhas


@router.post("/pedidos/etiquetas")
async def get_pedidos_etiquetas_lote(
    payload: EtiquetasLoteIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("controle_estoque", "view"))],
) -> Response:
    """Junta as etiquetas dos pedidos selecionados num PDF só (impressão em lote).

    A ordem segue a da seleção que veio da tela. Pedidos sem etiqueta são
    IGNORADOS (o operador seleciona um bloco e imprime o que está pronto) —
    404 só quando nenhum dos selecionados tem etiqueta. Carimba `impressa_em`
    nos que entraram no PDF, pra tela marcar "Impressa" e evitar duplicidade.

    Equipe (30/10/2026): pedido de loja de outra equipe RECUSA o lote inteiro
    (403 `pedido_de_outra_equipe`, com a lista) em vez de ser pulado. A tela
    da equipe só mostra os pedidos dela, então isso só acontece com seleção
    velha ou forjada; pular entregaria um PDF faltando etiqueta sem ninguém
    perceber. Recusando, nada sai na impressora e nada é carimbado.

    Cancelamento (11/12/2026, Eduardo: "quando o pedido estiver em aguardando
    cancelamento, não pode aparecer para imprimir etiqueta"): pedido em
    Aguardando cancelamento (83955) ou Cancelado (12), pela situação lida
    AGORA no espelho do Bling, recusa o lote inteiro do mesmo jeito (409
    `pedidos_nao_imprimem`, com os números e a situação de cada um). As telas
    já tiram esses pedidos da seleção; a recusa pega o que mudou de situação
    depois que a lista carregou.

    `guardar` (16/12/2026): responde `{baixar, total}`, e a tela baixa o PDF por esse endereço
    (GET /pedidos/etiquetas/baixar/{chave}); montado na página, ele não baixava no Safari.
    """
    # dict.fromkeys: dedupe preservando a ordem da seleção.
    pedidos = [p for p in dict.fromkeys(payload.pedidos) if p]
    await _exigir_pacotes_visiveis(session, user, pedidos)
    sem_impressao = await pedidos_que_nao_imprimem(session, pedidos)
    if sem_impressao:
        presos = [p for p in pedidos if p in sem_impressao]
        lista = ", ".join(f"{p} ({sem_impressao[p]['nome']})" for p in presos)
        raise HTTPException(
            status_code=409,
            detail={
                "code": "pedidos_nao_imprimem",
                "message": (
                    "Nada foi impresso. Pedido cancelado ou aguardando cancelamento não "
                    f"imprime etiqueta: {lista}. Tire da seleção e imprima de novo."
                ),
                "pedidos": presos,
                "situacoes": [{"pedido": p, **sem_impressao[p]} for p in presos],
            },
        )
    rows = (
        await session.execute(
            select(NfEtiquetaArquivo).where(
                NfEtiquetaArquivo.pedido_bling.in_(pedidos)
            )
        )
    ).scalars().all()
    por_pedido = {r.pedido_bling: r for r in rows if r.blob}
    ordenados = [por_pedido[p] for p in pedidos if p in por_pedido]
    if not ordenados:
        raise HTTPException(status_code=404, detail="nf_etiqueta_nao_encontrada")

    # Itens do Bling de todos os pedidos do lote numa consulta só, SEM a cerca
    # de tag (a declaração vai inteira na caixa). Falha na consulta = imprime
    # a declaração como está (nunca derruba o lote).
    itens_por_pedido = await itens_para_declaracao(
        session, [r.pedido_bling for r in ordenados], origem="impressao_lote"
    )
    # Plataforma de cada pedido (rodapé de picking: Shopee nas etiquetas
    # antigas sem ele; Amazon/TikTok/Carrefour na faixa livre do pé).
    plataformas = await plataformas_dos_pedidos(
        session, [r.pedido_bling for r in ordenados], origem="impressao_lote"
    )
    # Pedidos Temu (declaração da etiqueta da Anjun gravada sem a página).
    temus = await pedidos_temu(
        session,
        [n for n, p in plataformas.items() if p == "temu"],
        origem="impressao_lote",
    )
    try:
        partes = [
            _pdf_para_impressao(
                r,
                itens_por_pedido.get(r.pedido_bling),
                shopee=plataformas.get(r.pedido_bling) == "shopee",
                plataforma=plataformas.get(r.pedido_bling),
                temu=temus.get(r.pedido_bling),
            )
            for r in ordenados
        ]
        if payload.incluir_relatorio:
            impressos = [r.pedido_bling for r in ordenados]
            linhas = await _linhas_relatorio(session, impressos, user)
            if linhas:
                hoje = datetime.now(_BRT).strftime("%d/%m/%Y")
                partes.append(relatorio_pedidos_pdf(
                    linhas,
                    f"Relatório de pedidos — {hoje} — "
                    f"{len(impressos)} pedido(s), {len(linhas)} item(ns)",
                ))
        conteudo = juntar_varios(partes)
    except EtiquetaJuntarError as exc:
        logger.warning("nf_etiqueta_lote_falhou", erro=str(exc))
        raise HTTPException(status_code=422, detail="nf_etiqueta_lote_invalido") from exc

    agora = datetime.now(UTC)
    for r in ordenados:
        # Só a PRIMEIRA impressão carimba — reimprimir não reescreve a data,
        # senão o operador perde a referência de quando aquilo já saiu.
        if r.impressa_em is None:
            r.impressa_em = agora
    await session.commit()

    if payload.guardar:
        qual = "relatorio" if payload.incluir_relatorio else "lote"
        chave = pdf_para_baixar.guardar(
            user.id, f"etiquetas_{qual}_{len(ordenados)}.pdf", conteudo
        )
        return JSONResponse(
            {"baixar": f"/api/estoque/pedidos/etiquetas/baixar/{chave}", "total": len(ordenados)},
            headers={"Cache-Control": "no-store"},
        )
    return Response(
        content=conteudo,
        media_type="application/pdf",
        headers={
            "Content-Disposition": 'inline; filename="etiquetas_lote.pdf"',
            "Cache-Control": "no-store, must-revalidate",
            "X-Etiquetas-Total": str(len(ordenados)),
            "Access-Control-Expose-Headers": "X-Etiquetas-Total",
        },
    )


@router.get("/pedidos/etiquetas/baixar/{chave}")
async def baixar_pedidos_etiquetas_lote(
    chave: str,
    user: Annotated[User, Depends(require_permission("controle_estoque", "view"))],
) -> Response:
    """O PDF do lote que a própria pessoa acabou de gerar. Não gera de novo nem carimba."""
    pdf = pdf_para_baixar.pegar(user.id, chave)
    if pdf is None:
        raise HTTPException(status_code=404, detail="etiquetas_nao_estao_mais_guardadas")
    return Response(
        content=pdf.conteudo,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{pdf.nome}"',
            "Cache-Control": "no-store, must-revalidate",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/pedidos/{pedido_bling}/etiqueta")
async def get_pedido_etiqueta(
    pedido_bling: str,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("controle_estoque", "view"))],
    carimbar: bool = Query(
        True,
        description=(
            "false = só consultar (não marca como impressa). A aba Notas "
            "Fiscais é auditoria de pedido JÁ enviado: abrir de lá não pode "
            "carimbar 'primeira impressão' na coluna ao lado. Pedido em "
            "Aguardando cancelamento ou Cancelado: só consulta quem tem a "
            "aba Notas Fiscais."
        ),
    ),
) -> Response:
    """Serve a etiqueta transformada do pedido (blob em nf_etiqueta_arquivo).

    Autenticado por cookie — o botão "Imprimir Etiqueta" abre a URL numa aba
    nova e o browser manda o cookie sozinho. 404 se ainda não há etiqueta
    (a etapa de visualização da NF automática não rodou pra este pedido).
    Quem tem equipe só abre etiqueta de pedido das lojas dela (403).

    Cancelamento (11/12/2026): pedido em Aguardando cancelamento (83955) ou
    Cancelado (12), pela situação lida agora no espelho do Bling, não imprime:
    409 `pedido_aguardando_cancelamento` / `pedido_cancelado` com a frase, sem
    carimbar. Aberto numa aba (Accept text/html: o link das telas), a mesma
    frase vem numa página. `carimbar=false` (consulta da aba Notas Fiscais)
    continua abrindo esses pedidos só para quem tem a aba Notas Fiscais
    (`_tem_a_aba_notas_fiscais`), e a consulta fica no log da API
    (`etiqueta_consulta_pedido_sem_impressao`); para os outros recusa igual:
    o PDF da consulta é o mesmo que imprime."""
    await _exigir_pacotes_visiveis(session, user, [pedido_bling], consulta_fiscal=not carimbar)
    preso = (await pedidos_que_nao_imprimem(session, [pedido_bling])).get(pedido_bling)
    if preso and (carimbar or not _tem_a_aba_notas_fiscais(user)):
        frase = _frase_nao_imprime(pedido_bling, preso)
        if "text/html" in (request.headers.get("accept") or ""):
            return _pagina_da_recusa(frase)
        raise HTTPException(
            status_code=409,
            detail={
                "code": preso["code"],
                "message": frase,
                "pedido": pedido_bling,
                "situacao": preso["situacao"],
            },
        )
    if preso:
        # A consulta de auditoria abre o pedido que não imprime. A rota não grava nada (sem
        # carimbo), então o Histórico não tem o que registrar: o rastro de quem abriu fica aqui.
        logger.info(
            "etiqueta_consulta_pedido_sem_impressao",
            pedido=pedido_bling,
            situacao=preso["situacao"],
            user_id=str(user.id),
        )
    row = (
        await session.execute(
            select(NfEtiquetaArquivo).where(
                NfEtiquetaArquivo.pedido_bling == pedido_bling
            )
        )
    ).scalar_one_or_none()
    if row is None or not row.blob:
        # Sem etiqueta ainda (a NF pode ter chegado antes, mas não há o que
        # imprimir sem a etiqueta que cola no volume).
        raise HTTPException(status_code=404, detail="nf_etiqueta_nao_encontrada")
    itens_por_pedido = await itens_para_declaracao(
        session, [row.pedido_bling], origem="impressao"
    )
    plataforma = (
        await plataformas_dos_pedidos(session, [row.pedido_bling], origem="impressao")
    ).get(row.pedido_bling)
    temu = (
        (await pedidos_temu(session, [row.pedido_bling], origem="impressao")).get(
            row.pedido_bling
        )
        if plataforma == "temu"
        else None
    )
    conteudo = _pdf_para_impressao(
        row,
        itens_por_pedido.get(row.pedido_bling),
        shopee=plataforma == "shopee",
        plataforma=plataforma,
        temu=temu,
    )
    if row.impressa_em is None and carimbar:
        # Abrir a etiqueta é imprimir — carimba pra tela marcar "Impressa"
        # (mesma regra do lote: só a primeira vez).
        row.impressa_em = datetime.now(UTC)
        await session.commit()
    return Response(
        content=conteudo,
        media_type=row.content_type or "application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{row.filename}"',
            # Sem cache: a etiqueta é REGRAVADA (recaptura, regra de visualização
            # nova) sob a mesma URL — cachear serviria a versão velha por horas.
            "Cache-Control": "no-store, must-revalidate",
        },
    )


# Texto que o robô digita no formulário de ajuda do Mercado Livre quando a
# equipe aperta "Abrir chamado" num pedido parado na aba Pedidos (Eduardo,
# 09/09/2026: "um botão de abrir chamado para os pedidos atrasados"). Fala do
# que o vendedor precisa: a coleta/postagem que não andou. O nº do pedido na
# plataforma entra no lugar do {pedido}.
def _eh_ml_plataforma(valor: str | None) -> bool:
    """A linha da Logística guarda o nome da plataforma como texto livre
    ("Mercado Livre", "ml"). Mesma lista que o motor da Logística usa."""
    from app.services.logistica_meli import _ML_PLATAFORMAS

    return (valor or "").strip().lower() in _ML_PLATAFORMAS


TEXTO_CHAMADO_ATRASO = (
    "Olá! O pedido {pedido} está com o prazo de envio vencido e a movimentação "
    "não avançou: a etiqueta já foi gerada, mas a coleta/postagem não foi "
    "confirmada. Por favor, verifiquem o que houve com esse envio e orientem "
    "como proceder para não prejudicar o comprador. Obrigado."
)


@router.post("/pedidos/{pedido_bling}/abrir-chamado")
async def abrir_chamado_pedido(
    pedido_bling: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("controle_estoque", "view"))],
    _pode_chamado: Annotated[User, Depends(require_permission("chamados", "edit"))] = None,
) -> dict[str, Any]:
    """Abre chamado no Mercado Livre pro pedido que empacou, direto da aba
    Pedidos — a pessoa escolhe a linha e clica (Eduardo, 09/09/2026).

    DUAS permissões: `controle_estoque` view (está nessa tela) e `chamados`
    edit (é quem responde pelo que a empresa fala no marketplace).
    `controle_estoque` edit sozinho não serve — é a permissão de ticar
    conferido no galpão, e 13 pessoas a têm.

    Mesmo caminho do botão da aba Logística SEM reclamação do comprador: o
    chamado nasce na aba Chamados com a abertura `pendente` no canal `robo` e
    o robô do formulário de ajuda do ML a executa. Sem claim do comprador a
    API do ML não deixa abrir nada, então é o formulário ou nada.

    Só ML: as outras plataformas não têm como abrir chamado por fora de uma
    reclamação do comprador — nelas o botão devolve o motivo em vez de criar
    uma linha que ninguém vai enviar."""
    pedido = (pedido_bling or "").strip()
    # Equipe (30/10/2026): não fala com o marketplace por loja de outra equipe.
    await _exigir_pedido_da_equipe(session, user, [pedido])
    itens = list(
        (
            await session.execute(select(BlingOrder).where(BlingOrder.numero == pedido))
        )
        .scalars()
        .all()
    )
    if not itens:
        raise HTTPException(404, detail={"code": "pedido_nao_encontrado"})
    # Mesma cerca de tag da listagem: quem só enxerga a própria operação não
    # abre chamado de pedido de outro time só por saber o número.
    tags = _tags_pedidos(user, None)
    do_centro = await z_do_centro(session)
    escolhas = await pedido_armazem.mapa(session, {i.bling_id for i in itens})
    if tags is not None and not any(
        na_cerca(
            pedido_armazem.codigo_de_saida(escolhas, i.bling_id, i.item_codigo), tags, do_centro
        )
        for i in itens
    ):
        raise HTTPException(403, detail={"code": "pedido_fora_da_sua_tag"})
    # O texto AFIRMA duas coisas ao Mercado Livre — "prazo vencido" e
    # "etiqueta já gerada". Afirmar isso sem conferir seria mentir em nome da
    # empresa: pedido em Previsão (situação 6, sem etiqueta, corte amanhã)
    # aparece na mesma tela e estaria a um clique. Então o endpoint prova as
    # duas antes de montar a mensagem.
    cabeca = itens[0]
    if cabeca.em_andamento_data is not None:
        raise HTTPException(422, detail={"code": "pedido_ja_enviado"})
    if cabeca.situacao not in _SITUACOES_ENVIADO_ETIQUETA:
        raise HTTPException(422, detail={"code": "pedido_sem_etiqueta"})
    prazo = cabeca.marketplace_ship_deadline
    if prazo is None or prazo > datetime.now(UTC):
        raise HTTPException(422, detail={"code": "pedido_no_prazo"})

    row = (
        await session.execute(
            select(Logistica)
            .where(Logistica.pedido_bling == pedido)
            .order_by(Logistica.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if row is None:
        # Sem linha na Logística o pedido ainda não tem etiqueta/rastreio —
        # não há envio pra cobrar, e o robô precisa do pedido da plataforma.
        raise HTTPException(422, detail={"code": "pedido_sem_logistica"})
    if not _eh_ml_plataforma(row.plataforma):
        raise HTTPException(422, detail={"code": "pedido_nao_ml"})
    if not (row.pedido_marketplace or "").strip():
        raise HTTPException(422, detail={"code": "pedido_sem_numero_marketplace"})

    from app.services import chamados as chamados_svc

    # Chamado que já tem protocolo (aberto na mão, ou já respondido) NÃO pode
    # ser reaproveitado: o robô leria a tarefa como "responder dentro do
    # protocolo" em vez de abrir um novo, e o protocolo pode até ser texto
    # livre digitado por alguém. Nesses casos a conversa segue na aba Chamados.
    existente = await chamados_svc.chamado_da_logistica(session, row)
    if existente is not None and (existente.chamado or "").strip():
        raise HTTPException(
            422,
            detail={"code": "pedido_ja_tem_chamado", "chamado": existente.chamado},
        )

    texto = TEXTO_CHAMADO_ATRASO.format(pedido=row.pedido_marketplace)
    ch = await chamados_svc.abrir_chamado_logistica(
        session,
        row,
        mensagem=texto,
        claim_id=None,
        regra="pedido parado (Controle de Estoque)",
        autor_nome=nome_do_usuario(user),
    )
    await session.commit()
    logger.info(
        "estoque_chamado_aberto",
        pedido_bling=pedido,
        chamado_id=str(ch.id),
        por=user.email,
    )
    return {"chamado_id": str(ch.id), "chamado": ch.chamado, "canal": ch.canal}


# ──────────────────────── chamados de ATRASO NA POSTAGEM em lote (15/09) ────
# Eduardo: "um botão onde eu vou selecionar todos os pedidos e o sistema abre
# um chamado em cada loja — pode juntar: todos ML Aguiar num único chamado".
# Regras, textos e a ligação pedido→chamado ficam em services/chamados_atraso.


class ChamadosAtrasoPreviewIn(BaseModel):
    pedidos: list[str] = Field(min_length=1, max_length=500)
    # Escolhas da tela, que vencem o cálculo quando permitidas: motivo por
    # pedido (fila | energia | etiqueta | outro), marcado/desmarcado por pedido
    # e o texto livre do motivo "outro" por loja (chave).
    motivos: dict[str, str] = Field(default_factory=dict)
    incluir: dict[str, bool] = Field(default_factory=dict)
    motivo_outro: dict[str, str] = Field(default_factory=dict)


class ChamadoAtrasoPedidoIn(BaseModel):
    pedido_bling: str = Field(min_length=1)
    motivo: str | None = None
    incluir: bool = True


class ChamadoAtrasoGrupoIn(BaseModel):
    chave: str
    texto: str | None = None
    motivo_outro: str | None = None
    pedidos: list[ChamadoAtrasoPedidoIn] = Field(min_length=1, max_length=500)


class ChamadosAtrasoAbrirIn(BaseModel):
    grupos: list[ChamadoAtrasoGrupoIn] = Field(min_length=1, max_length=50)


@router.post("/pedidos/chamados-atraso/preview")
async def chamados_atraso_preview(
    body: ChamadosAtrasoPreviewIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("controle_estoque", "view"))],
    _pode_chamado: Annotated[User, Depends(require_permission("chamados", "edit"))] = None,
) -> dict[str, Any]:
    """Conferência antes de abrir: por loja, os pedidos selecionados com o
    atraso calculado, o motivo (fila até 60 min depois do corte, senão queda
    de energia) e o texto pronto; e o que ficou de fora, com o porquê. Não
    grava nada. Mesmas DUAS permissões do botão de pedido parado."""
    from app.services import chamados_atraso

    tags = _tags_pedidos(user, None)
    return await chamados_atraso.montar(
        session,
        body.pedidos,
        tags=tags,
        lojas_equipe=await _lojas_da_equipe(session, user),
        motivos=body.motivos,
        incluir=body.incluir,
        motivo_outro=body.motivo_outro,
    )


@router.post("/pedidos/chamados-atraso")
async def chamados_atraso_abrir(
    body: ChamadosAtrasoAbrirIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("controle_estoque", "view"))],
    _pode_chamado: Annotated[User, Depends(require_permission("chamados", "edit"))] = None,
) -> dict[str, Any]:
    """Abre UM chamado por loja com os pedidos conferidos na tela (texto
    editável). Mercado Livre: canal robô — o robô do formulário de ajuda abre
    e devolve o protocolo. Shopee/TikTok/Amazon: canal manual com o texto
    pronto pra abrir no Seller Center. Cada pedido fica ligado ao chamado."""
    from app.services import chamados_atraso

    tags = _tags_pedidos(user, None)
    lojas = await _lojas_da_equipe(session, user)
    try:
        abertos = await chamados_atraso.abrir(
            session,
            [g.model_dump() for g in body.grupos],
            user=user,
            tags=tags,
            lojas_equipe=lojas,
        )
    except chamados_atraso.AtrasoError as e:
        await session.rollback()
        raise HTTPException(422, detail={"code": e.code, "chave": e.chave}) from e
    await session.commit()
    logger.info(
        "estoque_chamados_atraso",
        por=user.email,
        grupos=len(body.grupos),
        abertos=sum(1 for a in abertos if a.get("chamado_id")),
    )
    return {"abertos": abertos}


# ─── SEÇÃO 3: ENVIOS ─────────────────────────────────────────────────────


@router.get("/envios")
async def list_estoque_envios(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(da_tela_antiga)],
    data_inicio: date | None = Query(None),
    data_fim: date | None = Query(None),
    tag: str | None = Query(None),
    estoque_filter: str | None = Query(None, pattern="^(all|com|sem)$"),
    conferido_filter: str | None = Query(
        None,
        alias="conferido",
        pattern="^(all|conferidos|nao_conferidos)$",
    ),
) -> dict[str, Any]:
    tags = _resolve_tags(user, tag)
    lojas = await _lojas_da_equipe(session, user)
    # Envios tab defaults to last 7 days when no window is set, matching
    # the page's date-picker default.
    today = datetime.now(_BRT).date()
    if data_inicio is None and data_fim is None:
        data_inicio = today - timedelta(days=6)
        data_fim = today
    else:
        data_inicio, data_fim = _resolve_dates(data_inicio, data_fim)

    catalogo_hoje = None
    if data_inicio <= today <= data_fim and erp_acesso.ve_pedidos_estoque(user):
        catalogo_hoje = await _conferencia_catalogo_hoje(session, user, today, tags, estoque_filter)
        total, conferidos = catalogo_hoje
        if user.email != "maconer06@tuta.com" and (not total or conferidos != total):
            raise HTTPException(409, detail={"code": "conferencia_estoque_pendente"})

    # Contagem de envios pelo ledger de eventos (oficial desde o cutover):
    # conta o EVENTO de entrada na situação 15, bucketizado por `shipping_day`
    # (corte 10:00 BRT — migrations 0156/0158), imune ao recarimbo de
    # `em_andamento_data`. Tag resolvida via `sql_clause_for_tag`.
    ledger_where: list = [
        BlingEnvioEvento.shipping_day >= data_inicio,
        BlingEnvioEvento.shipping_day <= data_fim,
    ]
    if lojas is not None:
        # Equipe (30/10/2026): o ledger não guarda a loja — o evento é da
        # equipe quando o pedido dele (mesmo bling_id) é de loja dela. Vale
        # também pros vídeos do dia, que reusam este `ledger_where`.
        ledger_where.append(
            exists().where(
                BlingOrder.bling_id == BlingEnvioEvento.bling_id,
                _na_equipe(BlingOrder.loja, lojas),
            )
        )
    if tags is not None:
        ledger_where.append(
            await _filtro_itens_de_pedido(
                session, pedido_armazem.codigo_de_saida_sql(BlingEnvioEvento), tags, ledger_where
            )
        )
    ledger_rows = (
        await session.execute(
            select(
                BlingEnvioEvento.shipping_day.label("dia"),
                func.count(func.distinct(BlingEnvioEvento.bling_id)).label("envios"),
            )
            .where(and_(*ledger_where))
            .group_by(BlingEnvioEvento.shipping_day)
        )
    ).all()
    ledger_by_day = {r.dia.isoformat(): int(r.envios or 0) for r in ledger_rows if r.dia}

    check_where = [
        StockCheck.section == "envio",
        StockCheck.reference_date >= data_inicio,
        StockCheck.reference_date <= data_fim,
    ]
    if _user_sees_all_checks(user):
        # Admin: dia conferido se QUALQUER usuário marcou conferido.
        checks_rows = (await session.execute(
            select(
                StockCheck.reference_id,
                func.bool_or(StockCheck.conferido).label("any_conf"),
            )
            .where(and_(*check_where))
            .group_by(StockCheck.reference_id)
        )).all()
        checks = {r.reference_id: bool(r.any_conf) for r in checks_rows}
    else:
        check_where.append(StockCheck.user_id == user.id)
        checks_rows = (await session.execute(
            select(StockCheck.reference_id, StockCheck.conferido).where(and_(*check_where))
        )).all()
        checks = {r.reference_id: bool(r.conferido) for r in checks_rows}

    # Per-day stock conferência aggregate. O denominador (total de
    # produtos) é calculado POR DIA — um produto só conta a partir do
    # seu dia de criação (BRT), senão produto novo no Bling regride dias
    # já conferidos pra 'parcial'. Conferidos vem por reference_date a
    # partir da seção 'estoque'. O front exibe Total/Parcial/Não conferido.
    denom_by_day = await _active_products_denominator_by_day(
        session, tags, data_inicio, data_fim,
    )
    estoque_checks_by_day = await _count_estoque_checks_by_day(
        session, user_id=user.id, data_inicio=data_inicio, data_fim=data_fim,
        tags=tags, is_admin=_user_sees_all_checks(user),
    )
    if catalogo_hoje is not None:
        denom_by_day[today.isoformat()], estoque_checks_by_day[today.isoformat()] = catalogo_hoje
    # Dias "total" pelo próprio ✓ do envio: dia com stock_checks section='envio' e
    # conferido=true conta como conferido, sem olhar os produtos (senão produto novo na tag
    # regredia o dia para "parcial"). Sem cruzar com users: o /check só aceita ✓ de envio de
    # administrador. Tirar o ✓ faz o dia voltar a ser contado pelos produtos (M-1038).
    locks = {row.reference_date for row in (await session.execute(
        select(StockCheck.reference_date).where(
            StockCheck.section == "envio",
            StockCheck.conferido.is_(True),
            StockCheck.reference_date.between(data_inicio, data_fim),
        ).distinct()
    )).all()}

    locks_str = {d.isoformat() for d in locks}
    dia_hoje = today.isoformat()
    sem_catalogo_hoje = False
    if (user.role == UserRole.ADMIN and dia_hoje in ledger_by_day and dia_hoje not in locks_str
            and pedidos_estoque_catalogo.usa_catalogo(user)):
        # O admin consulta Envios mesmo quando o ERP estiver fora; só o indicador depende dele.
        try:
            denom_by_day[dia_hoje], estoque_checks_by_day[dia_hoje] = await _conferencia_catalogo_hoje(
                session, user, today, tags, estoque_filter,
            )
        except HTTPException as exc:
            if exc.status_code != 503:
                raise
            sem_catalogo_hoje = True
    # Vídeos da embalagem por dia (18/09): pedidos do dia com mais de 1
    # unidade × link salvo. Mesma cerca de tag dos envios.
    videos_by_day = await _videos_por_dia(session, ledger_where)
    all_days = sorted(ledger_by_day, reverse=True)

    items: list[dict[str, Any]] = []
    total_envios = 0
    total_conferido = 0
    for dia_str in all_days:
        # `envios` = contagem oficial pelo ledger de evento (shipping_day,
        # corte 10:00 — migrations 0156/0158).
        envios_n = ledger_by_day.get(dia_str, 0)
        conf = checks.get(dia_str, False)
        # `conferido_filter` is applied client-of-the-loop so totals
        # reflect the visible set only. `all` (or None) shows everything;
        # the other two narrow to one bucket.
        if conferido_filter == "conferidos" and not conf:
            continue
        if conferido_filter == "nao_conferidos" and conf:
            continue
        estoque_conferidos = estoque_checks_by_day.get(dia_str, 0)
        # Denominador do DIA: só produtos criados até esse dia.
        denom_dia = denom_by_day.get(dia_str, 0)
        if dia_str in locks_str:
            # Dia travado: ignora o count de produtos.
            conferencia_estoque = "total"
        elif dia_str == dia_hoje and sem_catalogo_hoje:
            conferencia_estoque = "indisponivel"
        elif denom_dia == 0:
            conferencia_estoque = "nenhuma"
        elif estoque_conferidos >= denom_dia:
            conferencia_estoque = "total"
        elif estoque_conferidos > 0:
            conferencia_estoque = "parcial"
        else:
            conferencia_estoque = "nenhuma"
        items.append({
            "data": dia_str,
            "envios": envios_n,
            "conferido": conf,
            "conferencia_estoque": conferencia_estoque,
            "videos": videos_by_day.get(dia_str) or _VIDEOS_DIA_VAZIO,
        })
        total_envios += envios_n
        if conf:
            total_conferido += envios_n

    return {
        "data": items,
        # Spec: rodapé "Total" conta SÓ os conferidos. `total_envios`
        # mantido pra "Total geral" se a UI quiser exibir.
        "total": total_conferido,
        "total_envios": total_envios,
        "total_conferido": total_conferido,
        "periodo": {"inicio": str(data_inicio), "fim": str(data_fim)},
        # Contagem cercada pela equipe de vendas? (None = não; a tela avisa.)
        "equipe": _equipe_out(user, lojas),
    }


async def _count_active_products(
    session: AsyncSession,
    tags: list[str] | None,
    estoque_filter: str | None = None,
) -> int:
    """Total de produtos visíveis na aba Estoque pro usuário (mesmo
    filtro de situacao/formato/SKU+/baseline da list_estoque_produtos).
    Usado pra calcular % de conferência por dia. `estoque_filter` é
    forwardado pra manter o denominador alinhado com o que o operador
    vê na tela quando filtra por com/sem estoque."""
    where: list = [
        *_active_simple_product_clauses(),
        Product.sku.notlike("%+%"),
        *_baseline_sku_exclusions(Product.sku),
    ]
    if tags is not None:
        where.append(or_(*[_sql_clause_for_tag(Product.sku, t) for t in tags]))
    stock_clause = _stock_filter_clause(estoque_filter)
    if stock_clause is not None:
        where.append(stock_clause)
    # DISTINCT sku: a conferência é keyed por SKU (StockCheck.reference_id =
    # SKU), então o denominador tem que contar SKUs, não linhas de Product.
    # SKUs duplicados (2 produtos com o mesmo SKU) inflavam o total e o dia
    # nunca fechava 100% mesmo com todos os checks ticados.
    n = (
        await session.execute(
            select(func.count(func.distinct(Product.sku)))
            .select_from(Product)
            .where(and_(*where))
        )
    ).scalar_one()
    return int(n or 0)


async def _active_products_denominator_by_day(
    session: AsyncSession,
    tags: list[str] | None,
    data_inicio: date,
    data_fim: date,
    estoque_filter: str | None = None,
) -> dict[str, int]:
    """Denominador de conferência POR DIA. Um produto só entra no
    denominador a partir do seu dia de CRIAÇÃO (BRT). Sem isso, um
    produto novo no Bling inflava o total de TODOS os dias anteriores
    (o denominador era o count atual, fixo), fazendo dias já conferidos
    regredirem de 'total' pra 'parcial'. Produtos criados depois de um
    dia não contam naquele dia — só do dia da criação pra frente.

    Retorna {iso_day: denominador_acumulado} pra cada dia do período.
    Mesmo filtro de situacao/formato/SKU+/baseline/tag do
    _count_active_products, pra ficar 1:1 com o numerador."""
    where: list = [
        *_active_simple_product_clauses(),
        Product.sku.notlike("%+%"),
        *_baseline_sku_exclusions(Product.sku),
    ]
    if tags is not None:
        where.append(or_(*[_sql_clause_for_tag(Product.sku, t) for t in tags]))
    stock_clause = _stock_filter_clause(estoque_filter)
    if stock_clause is not None:
        where.append(stock_clause)

    # created_at é timestamptz (UTC); converte pra BRT antes de extrair a
    # data, igual o resto do app (AT TIME ZONE 'America/Sao_Paulo').
    created_brt = func.date(func.timezone("America/Sao_Paulo", Product.created_at))

    # Dedupe por SKU: a conferência é keyed por SKU (StockCheck.reference_id),
    # então o denominador conta cada SKU UMA vez — no dia de criação do seu
    # PRIMEIRO produto (min). Sem isso, SKUs duplicados (2 linhas de Product
    # com o mesmo SKU) inflavam o total e o dia ficava "parcial" pra sempre,
    # mesmo com todos os checks ticados na aba Estoque.
    first_seen = (
        select(
            Product.sku.label("sku"),
            func.min(created_brt).label("d"),
        )
        .where(and_(*where))
        .group_by(Product.sku)
        .subquery()
    )

    # SKUs vistos ANTES do início do período: contam em todos os dias.
    baseline = (
        await session.execute(
            select(func.count())
            .select_from(first_seen)
            .where(first_seen.c.d < data_inicio)
        )
    ).scalar_one()

    # SKUs vistos pela 1ª vez DENTRO do período, agrupados pelo dia (BRT).
    rows = (
        await session.execute(
            select(first_seen.c.d.label("d"), func.count().label("n"))
            .where(first_seen.c.d >= data_inicio, first_seen.c.d <= data_fim)
            .group_by(first_seen.c.d)
        )
    ).all()
    per_create: dict[str, int] = {
        r.d.isoformat(): int(r.n or 0) for r in rows if r.d is not None
    }

    # Denominador acumulado dia a dia. Criados DEPOIS de data_fim ficam de
    # fora (não entram em nenhum dia visível), o que é o comportamento certo.
    result: dict[str, int] = {}
    running = int(baseline or 0)
    d = data_inicio
    while d <= data_fim:
        iso = d.isoformat()
        running += per_create.get(iso, 0)
        result[iso] = running
        d += timedelta(days=1)
    return result


async def _count_estoque_checks_by_day(
    session: AsyncSession,
    *,
    user_id,
    data_inicio: date,
    data_fim: date,
    tags: list[str] | None,
    estoque_filter: str | None = None,
    is_admin: bool = False,
) -> dict[str, int]:
    """{reference_date_iso: count_conferido_true} pra section='estoque'
    do usuário, no período. `tags` mirrors _count_active_products —
    sem isso, contar todos os checks do usuário cruzava tags (operador
    confere malas, troca pra SP e o dia aparecia 'Total' porque o
    numerador era o count global e o denominador era só SP).

    Filtro: StockCheck.reference_id é o SKU; aplicamos as mesmas
    regras de SKU usadas pelo tag-resolver + baseline exclusions pra
    ficar 1:1 com o COUNT de produtos ativos.

    `estoque_filter` é aplicado via JOIN em products — só quando
    requisitado (caso default não paga o custo do JOIN)."""
    where: list = [
        StockCheck.section == "estoque",
        StockCheck.conferido.is_(True),
        StockCheck.reference_date >= data_inicio,
        StockCheck.reference_date <= data_fim,
        *_baseline_sku_exclusions(StockCheck.reference_id),
    ]
    if not is_admin:
        where.append(StockCheck.user_id == user_id)
    if tags is not None:
        where.append(
            or_(*[_sql_clause_for_tag(StockCheck.reference_id, t) for t in tags])
        )

    # Conta SKUs DISTINTOS por dia (reference_id = SKU) — 1:1 com o
    # denominador, que também dedupa por SKU. Admin agrega vários usuários
    # (evita duplicar quando 2 operadores conferem o mesmo SKU no mesmo dia);
    # non-admin normalmente já tem 1 check por SKU, mas o distinct blinda
    # contra qualquer linha duplicada.
    n_expr = func.count(func.distinct(StockCheck.reference_id))
    stmt = (
        select(StockCheck.reference_date, n_expr.label("n"))
        .group_by(StockCheck.reference_date)
    )
    stock_clause = _stock_filter_clause(estoque_filter)
    if stock_clause is not None:
        # JOIN matches SKU exactly; checks for SKUs that no longer exist
        # in products silently drop, which is the right behaviour here
        # (stale checks shouldn't inflate the numerator).
        stmt = stmt.join(Product, Product.sku == StockCheck.reference_id).where(stock_clause)
    rows = (await session.execute(stmt.where(and_(*where)))).all()
    return {str(r.reference_date): int(r.n or 0) for r in rows}


async def _conferencia_catalogo_hoje(session, user, hoje, tags, estoque_filter):
    produtos = await pedidos_estoque_catalogo.da_equipe(
        session, user, tags=tags, estoque_filter=estoque_filter,
    )
    skus = {p["sku"] for p in produtos}
    if not skus:
        return 0, 0
    stmt = select(func.count(func.distinct(StockCheck.reference_id))).where(
        StockCheck.section == "estoque", StockCheck.reference_date == hoje,
        StockCheck.conferido.is_(True), StockCheck.reference_id.in_(skus),
    )
    if not _user_sees_all_checks(user):
        stmt = stmt.where(StockCheck.user_id == user.id)
    return len(skus), int(await session.scalar(stmt) or 0)


@router.get("/conferencia-hoje")
async def conferencia_estoque_hoje(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("controle_estoque", "view"))],
    tag: str | None = Query(None),
    estoque_filter: str | None = Query(None, pattern="^(all|com|sem)$"),
) -> dict[str, Any]:
    """Foto da conferência da aba Estoque para HOJE — independente do
    dia que o operador está visualizando. Usado pelo bloqueio da aba
    Envios (só libera quando o dia atual está 100%)."""
    tags = _resolve_tags(user, tag)
    today = datetime.now(_BRT).date()
    migrado = pedidos_estoque_catalogo.usa_catalogo(user)
    if migrado:
        total, conferido = await _conferencia_catalogo_hoje(
            session, user, today, tags, estoque_filter,
        )
    else:
        total = await _count_active_products(session, tags, estoque_filter=estoque_filter)
        by_day = await _count_estoque_checks_by_day(
            session, user_id=user.id, data_inicio=today, data_fim=today,
            tags=tags, estoque_filter=estoque_filter,
        )
        conferido = by_day.get(today.isoformat(), 0)
    if total == 0:
        percent = 0
    else:
        percent = min(100, int(round(100 * conferido / total)))
        if migrado and conferido < total:
            percent = min(99, percent)
    return {
        "data": today.isoformat(),
        "total": total,
        "conferido": conferido,
        "percent": percent,
    }


# ─── TOGGLE CONFERIDO ────────────────────────────────────────────────────


class ConferenciaLote(BaseModel):
    model_config = ConfigDict(extra="forbid")
    skus: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field(
        min_length=1, max_length=20000,
    )
    reference_date: date


def _inteiro_legado(valor):
    # A fotografia conserva inclusive decimais ou desconhecidos; os campos legados são int4.
    return valor if isinstance(valor, int) and -(2**31) <= valor < 2**31 else None


@router.post("/check/lote")
async def conferir_estoque_lote(
    body: ConferenciaLote,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("controle_estoque", "edit"))],
) -> dict:
    if not pedidos_estoque_catalogo.usa_catalogo(user):
        raise HTTPException(403, detail={"code": "pedidos_estoque_sem_acesso"})
    if body.reference_date != datetime.now(_BRT).date():
        raise HTTPException(422, detail={"code": "conferencia_lote_somente_hoje"})
    skus = set(body.skus)
    fotos = {p["sku"]: p for p in await pedidos_estoque_catalogo.da_equipe(session, user)}
    # 12/12/2026: e o que só a lista da Movimentação mostra (a mesma regra do ✓ de um código),
    # com o saldo que ela mostra e sem fotografia do catálogo.
    da_lista = await estoque_movimentacao.na_lista(session, user, skus - fotos.keys())
    if not skus <= fotos.keys() | da_lista.keys():
        raise HTTPException(403, detail={"code": "tag_not_allowed"})

    def _linha(sku: str) -> dict:
        foto = fotos.get(sku)
        if foto is not None:
            saldo, reserva = _inteiro_legado(foto["disponivel"]), _inteiro_legado(foto["reserva"])
        else:
            saldo, reserva = da_lista[sku]
        return {
            "user_id": user.id, "section": "estoque", "reference_date": body.reference_date,
            "reference_id": sku, "conferido": True, "estoque_catalogo": foto,
            "saldo_virtual": saldo, "reserved": reserva,
        }

    # Ordem estável para lotes concorrentes. Um commit único, inclusive acima do limite
    # de parâmetros por comando do Postgres. Repetir o lote preserva o primeiro ✓.
    linhas = [_linha(sku) for sku in sorted(skus)]
    for inicio in range(0, len(linhas), 1000):
        stmt = pg_insert(StockCheck).values(linhas[inicio:inicio + 1000])
        await session.execute(stmt.on_conflict_do_update(
            constraint="uq_stock_checks_user_section_ref_date",
            set_={"conferido": True, "updated_at": func.now(),
                  "estoque_catalogo": stmt.excluded.estoque_catalogo,
                  "saldo_virtual": stmt.excluded.saldo_virtual, "reserved": stmt.excluded.reserved},
            where=StockCheck.conferido.is_(False),
        ))
    await session.commit()
    return {"ok": True, "total": len(skus)}


@router.post("/check")
async def toggle_estoque_check(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("controle_estoque", "edit"))],
    section: str = Query(..., pattern="^(estoque|pedido|envio)$"),
    reference_id: str = Query(...),
    reference_date: date = Query(...),
    conferido: bool = Query(...),
    observacao: str | None = Query(None),
) -> dict[str, Any]:
    # Envios tab is an admin-only triage view — operators see read-only
    # ✓/✗ but can't toggle. The other two sections are operator-editable.
    if section == "envio" and user.role != UserRole.ADMIN:
        raise HTTPException(403, detail={"code": "admin_only"})
    # M-258: quem não é administrador só confere SKU das SUAS tags na aba Estoque — a mesma cláusula
    # da lista (list_estoque_produtos). Antes o ✓ aceitava qualquer reference_id.
    fotografia = None
    migrado = pedidos_estoque_catalogo.usa_catalogo(user)
    if section == "estoque" and migrado and reference_date == datetime.now(_BRT).date():
        fotos = await pedidos_estoque_catalogo.da_equipe(session, user, sku=reference_id)
        if fotos:
            fotografia = fotos[0]
        elif reference_id not in await estoque_movimentacao.na_lista(session, user, [reference_id]):
            raise HTTPException(403, detail={"code": "tag_not_allowed"})
        # 12/12/2026: o que só a lista da Movimentação mostra (excluído no ERP, sem armazém ou fora
        # do ERP) também se confere, com o saldo que a lista mostra (o do Controle de Estoque, como
        # antes do catálogo, logo abaixo) e sem fotografia do catálogo: nada de saldo inventado.
    elif section == "estoque" and (migrado or user.role != UserRole.ADMIN):
        tags = _resolve_tags(user, None)
        if migrado:
            # Para um registro histórico novo, preserva o saldo da conferência original.
            stmt = select(StockCheck.estoque_catalogo).where(
                StockCheck.user_id == user.id, StockCheck.section == "estoque",
                StockCheck.reference_date == reference_date,
                StockCheck.reference_id == reference_id,
            )
            foto_anterior = await session.scalar(stmt)
            if foto_anterior is not None and _foto_na_cerca(
                foto_anterior, tags, await z_do_centro(session)
            ):
                fotografia = foto_anterior
        if fotografia is None and tags is not None:
            dentro = await session.scalar(
                select(Product.id).where(
                    Product.sku == reference_id,
                    or_(*[_sql_clause_for_tag(Product.sku, t) for t in tags]),
                ).limit(1)
            )
            # 18/12/2026: o código que só o ERP tem (o armazém novo que ele abriu; dg053.pi das
            # devoluções de 17/12) não está na cópia. No dia passado ele se confere por uma das
            # duas réguas, e só é recusado quando nenhuma aceita:
            # * a da observação (`na_cerca`, as tags da pessoa), para quem usa o catálogo do ERP,
            #   com o ERP tendo aquele código exato — inclusive o kit dg0xx.pi+a00x.pi;
            # * a da lista da Movimentação (`na_lista`, a régua do ✓ de hoje), que a mostra em
            #   qualquer período: código simples, dentro das tags e dos centros de custo.
            # O saldo congelado fica vazio (abaixo: não há linha na cópia), nunca 0. O que a
            # cópia tem: como antes.
            if dentro is None and not (
                migrado and await _so_do_erp_na_cerca(session, reference_id, tags)
            ) and reference_id not in await estoque_movimentacao.na_lista(
                session, user, [reference_id]
            ):
                raise HTTPException(403, detail={"code": "tag_not_allowed"})

    if section == "pedido" and user.role != UserRole.ADMIN:
        # Observação e conferência são do ITEM. Poder ver outro item do mesmo pedido não basta.
        try:
            item_id = UUID(reference_id)
        except ValueError:
            raise HTTPException(403, detail={"code": "pedido_fora_da_sua_tag"}) from None
        lojas = await _lojas_da_equipe(session, user)
        stmt = select(pedido_armazem.codigo_de_saida_sql().label("item_codigo")).where(
            BlingOrder.id == item_id
        )
        if lojas is not None:
            stmt = stmt.where(BlingOrder.loja.in_(lojas))
        item = (await session.execute(stmt)).first()
        tags = _tags_pedidos(user, None)
        if item is None or (
            tags is not None
            and not na_cerca(item.item_codigo, tags, await z_do_centro(session))
        ):
            raise HTTPException(403, detail={"code": "pedido_fora_da_sua_tag"})

    # Congela o saldo no ato da conferência da aba Estoque: products.stock /
    # reserved_stock são AO VIVO, então sem isto um dia passado mostraria o
    # saldo de hoje. Gravamos o saldo do instante do ✓ (reference_id = SKU).
    # Ao destickar (conferido=False), limpamos → volta ao comportamento ao
    # vivo. Só section='estoque' (pedido/envio não têm coluna de saldo).
    frozen_virtual: int | None = None
    frozen_reserved: int | None = None
    if fotografia is not None and conferido:
        # As colunas antigas são inteiras; o valor exato está na fotografia.
        frozen_virtual = _inteiro_legado(fotografia["disponivel"])
        frozen_reserved = _inteiro_legado(fotografia["reserva"])
    elif section == "estoque" and conferido:
        prod = (
            await session.execute(
                select(Product.stock, Product.reserved_stock).where(
                    Product.sku == reference_id
                )
            )
        ).first()
        if prod is not None:
            frozen_virtual = int(prod.stock or 0)
            frozen_reserved = int(prod.reserved_stock or 0)

    valores = {
        "user_id": user.id, "section": section, "reference_id": reference_id,
        "reference_date": reference_date, "conferido": conferido, "observacao": observacao or None,
    }
    if section == "estoque":
        saldos = {"saldo_virtual": frozen_virtual, "reserved": frozen_reserved,
                  "estoque_catalogo": fotografia}
        valores.update(saldos)
    stmt = pg_insert(StockCheck).values(**valores)
    atualizar = {"conferido": stmt.excluded.conferido, "updated_at": func.now()}
    if observacao is not None:
        atualizar["observacao"] = stmt.excluded.observacao
    if section == "estoque":
        for campo in saldos:
            novo = stmt.excluded[campo]
            # A observação pode mudar depois da conferência. Mesmo em duas requisições
            # simultâneas, só um novo ✓ captura saldo. O mesmo vale para o saldo
            # legado das conferências anteriores à coluna estoque_catalogo.
            if conferido:
                novo = case(
                    (StockCheck.conferido.is_(True), getattr(StockCheck, campo)), else_=novo
                )
            atualizar[campo] = novo
    mudou = [
        getattr(StockCheck, campo).is_distinct_from(valor)
        for campo, valor in atualizar.items() if campo != "updated_at"
    ]
    await session.execute(stmt.on_conflict_do_update(
        constraint="uq_stock_checks_user_section_ref_date", set_=atualizar, where=or_(*mudou),
    ))

    await session.commit()
    return {"ok": True}


# ─── SYNC STOCKS (manual reload from Bling) ──────────────────────────────


@router.post("/sync-stocks")
async def sync_stocks(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("controle_estoque", "edit"))],
    tag: str | None = Query(None),
) -> dict[str, Any]:
    """Forces a fresh GET /estoques/saldos call on Bling for every
    product matching the current user/tag filter, then updates
    `Product.stock` + `Product.reserved_stock` in-place.

    Bling's webhook is reliable for most stock changes, but virtual
    balance updates triggered by reservas occasionally don't fire — the
    operator's "Reload" button calls this endpoint so they can force a
    fresh read after spotting a discrepancy.

    Batched in 50-id chunks (Bling allows up to 100 per call; 50 is
    a comfortable rate-limit safety margin). Soft-fails per chunk;
    returns the count of products it managed to refresh."""
    import asyncio

    from app.services.devolution_stock_return import _get_bling_client

    tags = _resolve_tags(user, tag)

    where: list = [
        *_active_simple_product_clauses(),
        Product.sku.notlike("%+%"),
        Product.bling_product_id.isnot(None),
        *_baseline_sku_exclusions(Product.sku),
    ]
    if tags is not None:
        where.append(or_(*[_sql_clause_for_tag(Product.sku, t) for t in tags]))

    products = (
        await session.execute(
            select(Product).where(and_(*where))
        )
    ).scalars().all()
    if not products:
        return {"updated": 0, "missing_bling_data": 0, "total_products": 0}

    client = await _get_bling_client(session)
    if client is None:
        raise HTTPException(503, detail={"code": "bling_not_connected"})

    by_bling_id: dict[int, Product] = {
        int(p.bling_product_id): p for p in products if p.bling_product_id
    }
    bling_ids = list(by_bling_id.keys())

    # Saldo das lojas pelo ERP (07/12/2026): com a chave valendo, o espelho recebe o número do
    # ERP; vazio = segue o que o Bling respondeu, como sempre.
    from app.services import saldo_lojas_erp

    do_erp = await saldo_lojas_erp.todos()

    updated = 0
    missing = 0
    chunk_size = 50
    for i in range(0, len(bling_ids), chunk_size):
        chunk = bling_ids[i : i + chunk_size]
        params: list[tuple[str, str]] = [("idsProdutos[]", str(bid)) for bid in chunk]
        try:
            r = await client._request("GET", "/estoques/saldos", params=params)
            r.raise_for_status()
            data = (r.json() or {}).get("data") or []
        except Exception as e:  # noqa: BLE001
            logger.warning(
                "estoque_sync_bling_chunk_failed",
                err=str(e)[:200], chunk_start=i, chunk_len=len(chunk),
            )
            continue
        for row in data:
            prod_obj = (row.get("produto") or {})
            try:
                bid = int(prod_obj.get("id") or 0)
            except (TypeError, ValueError):
                continue
            p = by_bling_id.get(bid)
            if p is None:
                continue
            fisico = row.get("saldoFisicoTotal")
            virtual = row.get("saldoVirtualTotal")
            if virtual is None and fisico is None:
                missing += 1
                continue
            try:
                v = int(float(virtual)) if virtual is not None else int(p.stock or 0)
                f = int(float(fisico)) if fisico is not None else v
            except (TypeError, ValueError):
                missing += 1
                continue
            n_erp = do_erp.de(p.sku, bid)
            if n_erp is not None:
                p.stock = n_erp.publicar
                if n_erp.reserva_do_espelho is not None:
                    p.reserved_stock = n_erp.reserva_do_espelho
                updated += 1
                continue
            p.stock = v
            # Pode ser negativa (pedido em aberto com quantidade negativa);
            # ver o webhook do Bling — virtual + reserva tem que dar o físico.
            p.reserved_stock = f - v
            updated += 1
        # Polite pacing between chunks — Bling's documented ceiling is
        # 3 req/s but bursts close to that have tripped us before.
        if i + chunk_size < len(bling_ids):
            await asyncio.sleep(0.4)

    await session.commit()
    logger.info(
        "estoque_sync_stocks", user_id=str(user.id), tags=tags,
        total_products=len(products), updated=updated, missing=missing,
    )
    return {
        "updated": updated,
        "missing_bling_data": missing,
        "total_products": len(products),
        "synced_at": datetime.now(UTC).isoformat(),
    }


# ─── SKU NOTE UPSERT (operator obs on no-movement day) ───────────────────


async def _exigir_tag_da_observacao(session: AsyncSession, user: User, sku: str | None) -> None:
    tags = _resolve_tags(user, None)
    if tags is not None and not na_cerca(sku, tags, await z_do_centro(session)):
        raise HTTPException(403, detail={"code": "tag_not_allowed"})


@router.post("/sku-obs")
async def upsert_sku_obs(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("controle_estoque", "edit"))],
    sku: str = Query(...),
    reference_date: date = Query(...),
    observacao: str | None = Query(None),
) -> dict[str, Any]:
    """Writes an obs against a SKU on `reference_date` even when no
    Bling-emitted entrada movement exists for that day. Used by the
    Estoque tab so the operator can leave a note ("Reposição prevista
    quarta", "Aguardando fornecedor") on any SKU regardless of the
    day's actual movements.

    Behavior:
      * If an entrada movement (`tipo='E'`) exists for the SKU within
        the day's UTC window, updates its observacao.
      * Otherwise inserts a placeholder movement (`tipo='E'`,
        `quantidade=0`) carrying the obs. The next produtos GET surfaces
        it as a regular entrada with qty=0.

    Returns the resolved movement_id so the FE can reuse the
    movement-level PATCH endpoint on subsequent edits."""
    await _exigir_tag_da_observacao(session, user, sku)
    obs = (observacao or "").strip() or None
    window_start = datetime.combine(reference_date, time.min, tzinfo=UTC)
    window_end = datetime.combine(reference_date, time.max, tzinfo=UTC)

    existing = (
        await session.execute(
            select(StockMovement).where(
                StockMovement.sku == sku,
                StockMovement.tipo == "E",
                StockMovement.date >= window_start,
                StockMovement.date <= window_end,
            ).order_by(StockMovement.date.desc())
        )
    ).scalars().first()

    if existing is not None:
        existing.observacao = obs
        await session.commit()
        return {
            "ok": True,
            "movement_id": str(existing.id),
            "observacao": existing.observacao,
            "created": False,
        }

    # Need bling_product_id (NOT NULL on the movement) — look up via SKU.
    bling_product_id = (
        await session.execute(
            select(Product.bling_product_id).where(Product.sku == sku)
        )
    ).scalar_one_or_none()
    if bling_product_id is None:
        raise HTTPException(404, detail={"code": "sku_not_found"})

    m = StockMovement(
        bling_product_id=int(bling_product_id),
        sku=sku,
        tipo="E",
        quantidade=0,
        observacao=obs,
        date=datetime.now(UTC),
    )
    session.add(m)
    await session.commit()
    await session.refresh(m)
    return {
        "ok": True,
        "movement_id": str(m.id),
        "observacao": m.observacao,
        "created": True,
    }


# ─── MOVEMENT OBS PATCH (operator inline-edit) ───────────────────────────


@router.patch("/movement/{movement_id}/obs")
async def patch_movement_obs(
    movement_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("controle_estoque", "edit"))],
    observacao: str | None = Query(None),
) -> dict[str, Any]:
    """Bling's estoque webhook doesn't carry the 'observação' field that
    the operator's planilha shows in the 'Responsável' column. This
    endpoint lets the warehouse team update a movement within its assigned stock tags."""
    m = await session.get(StockMovement, movement_id)
    if m is None:
        raise HTTPException(404, detail={"code": "movement_not_found"})
    await _exigir_tag_da_observacao(session, user, m.sku)
    m.observacao = (observacao or "").strip() or None
    await session.commit()
    return {"ok": True, "movement_id": str(m.id), "observacao": m.observacao}


# ─── ESTOQUE NEGATIVO / SUFIXOS / REFRESH BLING ───────────────────────────
#
# Migration from the standalone xml-up container into the DaVinci API.
# Reads from products.saldo_fisico / saldo_virtual_total — both populated
# by /atualizar-bling (which hits Bling's GET /estoques/saldos directly),
# distinct from products.stock / reserved_stock (which come from
# webhooks and may lag). The operator uses these views to spot
# inventory drift before printing shipping labels.


def _negativos_base_where() -> list:
    """Shared filter: ativos OR situacao desconhecido, sem kits (+)."""
    return [
        or_(Product.situacao == "A", Product.situacao.is_(None)),
        Product.sku.notlike("%+%"),
    ]


_ESTOQUE_NEGATIVO_EMAILS = frozenset({"sa.geral@tutamail.com"})
_ESTOQUE_NEGATIVO_NAMES = frozenset({"churchill"})


def _require_estoque_negativo_access(user: User) -> None:
    """Acesso à aba "Estoque Negativo" restrito a admin, gerente (churchill)
    e cairo SA (sa.geral@tutamail.com). Demais operadores recebem 403 —
    a tab nem aparece no frontend, mas garantimos no backend também."""
    if user.role == UserRole.ADMIN:
        return
    if (user.email or "").lower() in _ESTOQUE_NEGATIVO_EMAILS:
        return
    if (getattr(user, "name", None) or "").lower() in _ESTOQUE_NEGATIVO_NAMES:
        return
    raise HTTPException(403, detail={"code": "estoque_negativo_forbidden"})


@router.get("/negativos")
async def list_estoque_negativos(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("controle_estoque", "view"))],
    search: str | None = Query(None),
) -> dict[str, Any]:
    """Produtos com saldo_virtual_total < 0 — visão global, sem tag.
    Acesso restrito (admin/churchill/cairo SA).
    Operador remove esses da fila de etiquetas antes do envio."""
    _require_estoque_negativo_access(user)
    where = _negativos_base_where()
    where.append(Product.saldo_virtual_total < 0)
    if search:
        where.append(Product.sku.ilike(f"%{search.strip()}%"))

    rows = (
        await session.execute(
            select(Product.sku, Product.saldo_fisico, Product.saldo_virtual_total)
            .where(and_(*where))
            .order_by(Product.saldo_fisico.desc().nulls_last(), Product.sku.asc())
        )
    ).all()
    items = [
        {
            "codigo": r.sku,
            "saldo_fisico": int(r.saldo_fisico or 0),
            "saldo_virtual_total": int(r.saldo_virtual_total or 0),
        }
        for r in rows
    ]
    return {"success": True, "items": items, "total": len(items)}


@router.get("/sufixos")
async def list_estoque_sufixos(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("controle_estoque", "view"))],
    suffixes: str = Query(default=".us,.sa"),
) -> dict[str, Any]:
    """Produtos cujo SKU termina nos sufixos passados (comma-separated).
    Apenas saldo_fisico > 0, ordenado por saldo desc.
    Acesso restrito (admin/churchill/cairo SA) — anexo à aba Estoque Negativo."""
    _require_estoque_negativo_access(user)
    sufs = [s.strip() for s in suffixes.split(",") if s.strip()]
    if not sufs:
        return {"success": True, "items": [], "total": 0, "suffixes": []}
    where = _negativos_base_where()
    where.append(Product.saldo_fisico > 0)
    where.append(or_(*[Product.sku.ilike(f"%{s}") for s in sufs]))
    rows = (
        await session.execute(
            select(Product.sku, Product.saldo_fisico, Product.saldo_virtual_total)
            .where(and_(*where))
            .order_by(Product.saldo_fisico.desc().nulls_last(), Product.sku.asc())
        )
    ).all()
    items = [
        {
            "codigo": r.sku,
            "saldo_fisico": int(r.saldo_fisico or 0),
            "saldo_virtual_total": int(r.saldo_virtual_total or 0),
        }
        for r in rows
    ]
    return {"success": True, "items": items, "total": len(items), "suffixes": sufs}


@router.get("/sufixos.csv")
async def export_estoque_sufixos_csv(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("controle_estoque", "view"))],
    suffixes: str = Query(default=".us,.sa"),
) -> Response:
    """CSV exportável (separador `;` + BOM UTF-8 pra abrir limpo no Excel BR).
    Acesso restrito (admin/churchill/cairo SA)."""
    _require_estoque_negativo_access(user)
    import csv as _csv
    import io as _io
    sufs = [s.strip() for s in suffixes.split(",") if s.strip()]
    where = _negativos_base_where()
    where.append(Product.saldo_fisico > 0)
    if sufs:
        where.append(or_(*[Product.sku.ilike(f"%{s}") for s in sufs]))
    rows = (
        await session.execute(
            select(Product.sku, Product.saldo_fisico, Product.saldo_virtual_total)
            .where(and_(*where))
            .order_by(Product.saldo_fisico.desc().nulls_last(), Product.sku.asc())
        )
    ).all()
    buf = _io.StringIO()
    w = _csv.writer(buf, delimiter=";")
    w.writerow(["codigo", "saldo_fisico", "saldo_virtual_total"])
    for r in rows:
        w.writerow([r.sku, int(r.saldo_fisico or 0), int(r.saldo_virtual_total or 0)])
    fname = f"estoque_sufixos_{datetime.now(UTC).strftime('%Y%m%d_%H%M')}.csv"
    return Response(
        content="﻿" + buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


# Process-local lock for the refresh. Single-process deploy on prod
# (uvicorn workers=1 per container) so an in-memory flag is enough.
# Persisted in a dict so the status endpoint can read it without
# importing private state.
_refresh_state: dict[str, Any] = {"running": False, "started_at": None}


@router.get("/atualizar/status")
async def estoque_atualizar_status(
    _u: Annotated[User, Depends(require_permission("controle_estoque", "view"))],
) -> dict[str, Any]:
    return {
        "running": _refresh_state["running"],
        "started_at": _refresh_state["started_at"],
    }


@router.post("/atualizar-bling")
async def estoque_atualizar_bling(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("controle_estoque", "edit"))],
) -> dict[str, Any]:
    """Pull fresh saldoFisico / saldoVirtual from Bling for every active
    simples SKU, write to products.saldo_fisico + saldo_virtual_total.
    Distinct from /sync-stocks which writes to stock + reserved_stock
    (the webhook-target fields). Use this one when the operator suspects
    webhook drift before generating shipping labels.

    Batched 50/call, 0.8s sleep between batches to stay under Bling's
    3 req/s ceiling. Single-flight via _refresh_state — returns 409 if
    another caller already started it."""
    import asyncio

    from app.services.devolution_stock_return import _get_bling_client

    if _refresh_state["running"]:
        raise HTTPException(409, detail={
            "code": "refresh_already_running",
            "started_at": _refresh_state["started_at"],
        })

    _refresh_state["running"] = True
    _refresh_state["started_at"] = datetime.now(UTC).isoformat()
    try:
        where = [
            or_(Product.situacao == "A", Product.situacao.is_(None)),
            Product.sku.notlike("%+%"),
            Product.bling_product_id.isnot(None),
        ]
        products = (
            await session.execute(select(Product).where(and_(*where)))
        ).scalars().all()
        if not products:
            return {"success": True, "updated": 0, "total_products": 0}

        client = await _get_bling_client(session)
        if client is None:
            raise HTTPException(503, detail={"code": "bling_not_connected"})

        by_bling_id: dict[int, Product] = {
            int(p.bling_product_id): p for p in products if p.bling_product_id
        }
        bling_ids = list(by_bling_id.keys())
        updated = 0
        missing = 0
        chunk_size = 50
        for i in range(0, len(bling_ids), chunk_size):
            chunk = bling_ids[i : i + chunk_size]
            params: list[tuple[str, str]] = [("idsProdutos[]", str(bid)) for bid in chunk]
            try:
                r = await client._request("GET", "/estoques/saldos", params=params)
                r.raise_for_status()
                data = (r.json() or {}).get("data") or []
            except Exception as e:  # noqa: BLE001
                logger.warning(
                    "estoque_atualizar_bling_chunk_failed",
                    err=str(e)[:200], chunk_start=i, chunk_len=len(chunk),
                )
                continue
            for row in data:
                prod_obj = (row.get("produto") or {})
                try:
                    bid = int(prod_obj.get("id") or 0)
                except (TypeError, ValueError):
                    continue
                p = by_bling_id.get(bid)
                if p is None:
                    continue
                depositos = row.get("depositos") or []
                if depositos:
                    fisico = sum(int(d.get("saldoFisico") or 0) for d in depositos)
                    virtual = sum(int(d.get("saldoVirtual") or 0) for d in depositos)
                else:
                    fisico_raw = row.get("saldoFisicoTotal")
                    virtual_raw = row.get("saldoVirtualTotal")
                    if fisico_raw is None and virtual_raw is None:
                        missing += 1
                        continue
                    fisico = int(float(fisico_raw)) if fisico_raw is not None else 0
                    virtual = int(float(virtual_raw)) if virtual_raw is not None else 0
                p.saldo_fisico = fisico
                p.saldo_virtual_total = virtual
                updated += 1
            if i + chunk_size < len(bling_ids):
                await asyncio.sleep(0.8)
        await session.commit()
        logger.info(
            "estoque_atualizar_bling_done",
            user_id=str(user.id), total_products=len(products),
            updated=updated, missing=missing,
        )
        return {
            "success": True,
            "requested": len(bling_ids),
            "updated": updated,
            "missing_bling_data": missing,
            "total_products": len(products),
        }
    finally:
        _refresh_state["running"] = False
        _refresh_state["started_at"] = None


# ─── VÍDEO DA EXPEDIÇÃO (solicitado pela tela Devoluções) ─────────────────
# Vinicius, 17/09: quem acompanha a devolução aperta "solicitar" na coluna
# Vídeo (routers/devolutions.py: /acompanhamento/{pedido}/video/solicitar).
# A equipe do SKU — mesma cerca de tag da aba Pedidos (_tags_pedidos) — vê a
# solicitação aqui e responde: cola o link do vídeo, ou "não tenho o vídeo" com
# motivo. É só aviso: a "Trava de vídeo" por pessoa saiu em 16/12/2026 (M-949)
# e a aba Pedidos não tranca mais. A etiqueta pra reimprimir é a mesma da aba
# Pedidos (GET /pedidos/{pedido}/etiqueta?carimbar=false).


class VideoRespostaIn(BaseModel):
    """Exatamente UM dos dois: `link` (vídeo encontrado) ou
    `sem_video_motivo` ("não tenho o vídeo" — por quê)."""

    link: str | None = Field(default=None, max_length=2000)
    sem_video_motivo: str | None = Field(default=None, max_length=500)


def _videos_pendentes_where():
    return and_(
        DevolucaoRastreio.video_solicitado_em.isnot(None),
        DevolucaoRastreio.video_enviado_em.is_(None),
    )


async def _pedidos_na_cerca(
    session: AsyncSession,
    pedidos: list[str],
    tags: list[str] | None,
    *,
    lojas: set[str] | None = None,
) -> set[str]:
    """Dentre `pedidos`, os que têm ALGUM item cujo SKU cai nas `tags` do
    chamador (None = sem cerca) e, se `lojas` vier, de loja da equipe dele
    (None = sem cerca de equipe). Mesmas clauses da aba Pedidos."""
    if not pedidos:
        return set()
    # 17/12/2026: os números vão numa lista só (`= ANY`), não um parâmetro por número, e cada
    # código é classificado uma vez: o Monitorar, o Envio e o Status de quem só consulta passam
    # por aqui, a cada leitura, a história inteira dos casos da Logística
    # (services/pedidos_consulta._na_cerca_da_celula), e montar a consulta com milhares de
    # parâmetros custava mais que lê-la (15 mil números: ~0,6 s -> ~0,1 s). Mesma régua.
    numeros = sorted({str(p) for p in pedidos if p is not None})
    where = [
        BlingOrder.numero
        == any_(bindparam("pedidos_na_cerca", numeros, type_=PG_ARRAY(Text), unique=True))
    ]
    cerca_equipe = _na_equipe(BlingOrder.loja, lojas)
    if cerca_equipe is not None:
        where.append(cerca_equipe)
    if tags is not None:
        # O lote de números já é limitado pelo chamador. Classificar o código inteiro
        # também nos kits mistos mantém a mesma tag que a lista e o saldo do Estoque.
        itens = (await session.execute(
            select(BlingOrder.numero, pedido_armazem.codigo_de_saida_sql())
            .where(and_(*where))
            .distinct()
        )).all()
        centros = await z_do_centro(session)
        cabe: dict[str | None, bool] = {}
        dentro: set[str] = set()
        for n, sku in itens:
            if not n or n in dentro:
                continue
            if sku not in cabe:
                cabe[sku] = na_cerca(sku, tags, centros)
            if cabe[sku]:
                dentro.add(n)
        return dentro
    rows = (
        await session.execute(select(BlingOrder.numero).where(and_(*where)).distinct())
    ).scalars().all()
    return {r for r in rows if r}


@router.get("/videos-pendentes")
async def list_videos_pendentes(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("controle_estoque", "view"))],
    tag: str | None = Query(None),
) -> dict[str, Any]:
    """Solicitações de vídeo ainda sem resposta, só dos pedidos que o chamador
    enxerga na aba Pedidos (cerca de tag pelo SKU). Independe do filtro de
    dia: o aviso vale enquanto houver pendência. Uma entrada por PEDIDO, com
    os itens dentro (a tela mostra pedido, cliente, SKU, qtd e etiqueta).
    Quem tem equipe de vendas só vê pedido das lojas dela."""
    tags = _tags_pedidos(user, tag)
    lojas = await _lojas_da_equipe(session, user)
    pendentes = (
        await session.execute(
            select(DevolucaoRastreio)
            .where(_videos_pendentes_where())
            .order_by(DevolucaoRastreio.video_solicitado_em.asc())
        )
    ).scalars().all()
    if not pendentes:
        return {"data": [], "total": 0}
    visiveis = await _pedidos_na_cerca(
        session, [r.pedido_bling for r in pendentes], tags, lojas=lojas
    )
    pendentes = [r for r in pendentes if r.pedido_bling in visiveis]
    if not pendentes:
        return {"data": [], "total": 0}
    pedidos = [r.pedido_bling for r in pendentes]

    orders = (
        await session.execute(
            select(BlingOrder)
            .where(BlingOrder.numero.in_(pedidos))
            .order_by(BlingOrder.numero, BlingOrder.item_index)
        )
    ).scalars().all()
    centros = await z_do_centro(session)
    tags_autorizadas = _tags_pedidos(user, None)
    escolhas = await pedido_armazem.mapa(session, {o.bling_id for o in orders})
    saida = {
        o.id: pedido_armazem.codigo_de_saida(escolhas, o.bling_id, o.item_codigo) for o in orders
    }
    etiquetas_restritas = {
        o.numero for o in orders
        if not _item_na_operacao(saida[o.id], o.loja, tags_autorizadas, lojas, centros)
    }
    orders = [o for o in orders if _item_na_operacao(saida[o.id], o.loja, tags, lojas, centros)]
    store_ids: set[int] = set()
    for o in orders:
        try:
            store_ids.add(int(o.loja))
        except (TypeError, ValueError):
            continue
    store_name_by_id: dict[int, str] = {}
    if store_ids:
        for r in (
            await session.execute(
                select(Store.bling_store_id, Integration.name, Integration.platform)
                .join(Integration, Integration.id == Store.integration_id, isouter=True)
                .where(Store.bling_store_id.in_(store_ids))
            )
        ).all():
            try:
                bsid = int(r.bling_store_id)
            except (TypeError, ValueError):
                continue
            store_name_by_id[bsid] = (
                f"{r.platform} {r.name}".strip() if r.platform else (r.name or str(bsid))
            )
    com_etiqueta = set(
        (
            await session.execute(
                select(NfEtiquetaArquivo.pedido_bling).where(
                    NfEtiquetaArquivo.pedido_bling.in_(pedidos),
                    func.length(NfEtiquetaArquivo.blob) > 0,
                )
            )
        ).scalars().all()
    )
    solicitantes: dict[UUID, str | None] = {}
    ids = {r.video_solicitado_por for r in pendentes if r.video_solicitado_por}
    if ids:
        solicitantes = dict(
            (await session.execute(select(User.id, User.name).where(User.id.in_(ids)))).all()
        )

    itens_por_pedido: dict[str, list[dict[str, Any]]] = {}
    cabecalho: dict[str, dict[str, Any]] = {}
    for o in orders:
        numero = o.numero or ""
        itens_por_pedido.setdefault(numero, []).append({
            "sku": o.item_codigo or "",
            "sku_saida": saida[o.id] or "",
            "produto": o.item_descricao or "",
            "quantidade": quantidade_da_linha(o),
        })
        if numero not in cabecalho:
            try:
                bsid: int | None = int(o.loja)
            except (TypeError, ValueError):
                bsid = None
            cabecalho[numero] = {
                "pedido_marketplace": o.numeroloja or "",
                "cliente": o.nome_destinatario or "",
                "loja": (store_name_by_id.get(bsid) if bsid is not None else None)
                or (o.loja or ""),
            }
    data = []
    for r in pendentes:
        cab = cabecalho.get(r.pedido_bling, {})
        data.append({
            "pedido_bling": r.pedido_bling,
            "pedido_marketplace": cab.get("pedido_marketplace", ""),
            "loja": cab.get("loja", ""),
            "cliente": cab.get("cliente", ""),
            "itens": itens_por_pedido.get(r.pedido_bling, []),
            "solicitado_em": r.video_solicitado_em.isoformat() if r.video_solicitado_em else None,
            "solicitado_por": (
                solicitantes.get(r.video_solicitado_por) if r.video_solicitado_por else None
            ),
            "refazer_motivo": r.video_refazer_motivo,
            "etiqueta_disponivel": r.pedido_bling in com_etiqueta and r.pedido_bling not in etiquetas_restritas,
            "etiqueta_restrita": r.pedido_bling in etiquetas_restritas,
        })
    return {"data": data, "total": len(data)}


@router.post("/videos-pendentes/{pedido_bling}")
async def responder_video_pendente(
    pedido_bling: str,
    body: VideoRespostaIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("controle_estoque", "edit"))],
) -> dict[str, Any]:
    """Responde a solicitação: cola o link do vídeo OU "não tenho o vídeo" com
    motivo. Só pedidos pendentes e dentro da cerca de tag do chamador. O
    resultado aparece na coluna Vídeo da tela Devoluções."""
    pedido_bling = pedido_bling.strip()
    link = (body.link or "").strip()
    motivo = (body.sem_video_motivo or "").strip()
    if bool(link) == bool(motivo):
        raise HTTPException(
            422,
            detail={
                "code": "video_resposta_invalida",
                "message": "Informe o link do vídeo OU o motivo de não ter o vídeo",
            },
        )
    if link:
        link = normalizar_link_mega(link)
    elif len(motivo) < 3:
        raise HTTPException(
            422, detail={"code": "motivo_curto", "message": "Explique por que não tem o vídeo"}
        )

    # Equipe (30/10/2026): antes de olhar a pendência, pra não contar o que
    # existe no pedido de outra equipe.
    await _exigir_pedido_da_equipe(session, user, [pedido_bling])
    row = await session.get(DevolucaoRastreio, pedido_bling)
    if row is None or row.video_solicitado_em is None or row.video_enviado_em is not None:
        raise HTTPException(404, detail={"code": "video_nao_pendente"})
    tags = _tags_pedidos(user, None)
    if pedido_bling not in await _pedidos_na_cerca(session, [pedido_bling], tags):
        raise HTTPException(403, detail={"code": "pedido_fora_da_sua_tag"})

    row.video_enviado_em = datetime.now(UTC)
    row.video_enviado_por = user.id
    row.video_link = link or None
    row.video_sem_motivo = motivo or None
    row.video_refazer_motivo = None
    row.updated_by = user.id
    await session.commit()
    logger.info(
        "devolucao_video_respondido",
        pedido_bling=pedido_bling,
        com_link=bool(link),
        sem_video=bool(motivo),
        user_id=str(user.id),
    )
    return {
        "ok": True,
        "pedido_bling": pedido_bling,
        "video_status": "enviado" if link else "sem_video",
    }


# ---------------------------------------------------------------------------
# Vídeo da embalagem por pedido (Vinicius, 18/09/2026)
#
# "Todo pedido que a quantidade for mais de 1 pede vídeo (ex.: 2 Apple Watch
# no mesmo pedido)". Botão "Vídeo" antes de Obs na aba Pedidos salva o link
# (só MEGA desde 23/09 — era Google Drive) em estoque_pedido_video; a aba Envios mostra por dia
# Feito / Parcial / Não feito contando só os pedidos que pedem vídeo. É a
# prova pra disputa "chegou vazio / veio só um" — a mesma coisa que a
# Devoluções pede depois pelo `videos-pendentes`.
# ---------------------------------------------------------------------------

# Quantidade mínima de APARELHOS no pedido (soma dos itens) pra exigir vídeo.
VIDEO_MIN_UNIDADES = 2

# Joana (02/12/2026): "o vídeo deve ser solicitado apenas quando for mais de
# 1 un de aparelho". O kit celular + fone chega em 2 linhas (dg054.sp e
# a001.sp a R$ 1) e contava como 2 unidades — 108 pedidos em 10 dias pediam
# vídeo só por causa do brinde. Acessório não conta: SKU da família "a"
# (a001 fone, a003 fone bluetooth, a004 relógio do kit, a006 rodinhas, a019
# tag…) e o fone avulso da família "z" (z0217/z0218 "Fone … AVULSO", R$ 1).
# Kit numa linha só ("dg054.sp+a001.sp") conta pelo começo do SKU (o
# aparelho). Malas, celulares, eletro e o resto continuam contando.
_SKU_ACESSORIO = r"^a[0-9]"
_SKU_AVULSO = r"^z[0-9]"


def eh_acessorio(sku: str | None, descricao: str | None = None) -> bool:
    s = (sku or "").strip().lower()
    if re.match(_SKU_ACESSORIO, s):
        return True
    return bool(re.match(_SKU_AVULSO, s)) and (descricao or "").strip().lower().startswith("fone")


def quantidade_da_linha(o: Any) -> int:
    """As unidades de uma linha do pedido (vazia = 1). A linha sem código é a do pedido sem item
    (17/12/2026: o pedido fake que a lixeira deixou sem produto): 0, não há peça a separar."""
    if not (o.item_codigo or "").strip():
        return 0
    return o.item_quantidade or 1


def unidades_de_aparelho():
    """SUM das unidades que contam para o vídeo (acessório = 0; a linha sem código, do pedido sem
    item, também: `quantidade_da_linha`)."""
    sku = func.lower(func.trim(func.coalesce(BlingOrder.item_codigo, "")))
    acessorio = or_(
        sku.op("~")(_SKU_ACESSORIO),
        and_(
            sku.op("~")(_SKU_AVULSO),
            func.lower(func.trim(func.coalesce(BlingOrder.item_descricao, ""))).like("fone%"),
        ),
    )
    return func.sum(
        case((sku == "", 0), (acessorio, 0), else_=func.coalesce(BlingOrder.item_quantidade, 1))
    )
_VIDEOS_DIA_VAZIO: dict[str, Any] = {
    "necessarios": 0, "feitos": 0, "pendentes": [], "status": "nenhum",
}
# O vídeo mora na MEGA (services/link_mega): qualquer outra coisa colada no
# campo ("ok", "feito", link do WhatsApp, link da MEGA sem a chave) não é
# prova e não conta.


def pede_video(unidades: int) -> bool:
    return unidades >= VIDEO_MIN_UNIDADES


def normalizar_link_mega(link: str) -> str:
    """Link da MEGA (com a chave) com https; levanta 422 pra qualquer outra coisa."""
    erro = erro_link_mega(link)
    if erro is not None:
        raise HTTPException(422, detail={"code": erro[0], "message": erro[1]})
    return com_https(link)


class PedidoVideoIn(BaseModel):
    link: str = Field(..., max_length=2000)


def _video_out(row: EstoquePedidoVideo, salvo_por_nome: str | None) -> dict[str, Any]:
    return {
        "link": row.link,
        "salvo_em": row.updated_at.isoformat() if row.updated_at else None,
        "salvo_por": salvo_por_nome,
    }


async def _videos_por_pedido(
    session: AsyncSession, numeros: set[str]
) -> dict[str, dict[str, Any]]:
    """{pedido_bling: {link, salvo_em, salvo_por}} dos pedidos com vídeo salvo."""
    if not numeros:
        return {}
    rows = (
        await session.execute(
            select(EstoquePedidoVideo, User.id, User.name)
            .join(User, User.id == EstoquePedidoVideo.salvo_por, isouter=True)
            .where(EstoquePedidoVideo.pedido_bling.in_(numeros))
        )
    ).all()
    return {
        v.pedido_bling: _video_out(v, nome_ou_traco(nome) if quem else None)
        for v, quem, nome in rows
    }


async def _videos_por_dia(session: AsyncSession, ledger_where: list) -> dict[str, dict[str, Any]]:
    """Por shipping_day: quantos pedidos pedem vídeo (mais de 1 aparelho,
    somando os itens do pedido INTEIRO; acessório não conta), quantos já têm link e quais faltam.
    `ledger_where` = a mesma janela/cerca de tag da contagem de envios."""
    ev = (
        select(BlingEnvioEvento.shipping_day, BlingEnvioEvento.bling_id)
        .where(and_(*ledger_where))
        .distinct()
        .subquery("ev")
    )
    unidades = unidades_de_aparelho()
    ped = (
        select(ev.c.shipping_day.label("dia"), BlingOrder.numero.label("numero"))
        .join(BlingOrder, BlingOrder.bling_id == ev.c.bling_id)
        .where(BlingOrder.numero.isnot(None))
        .group_by(ev.c.shipping_day, BlingOrder.numero)
        .having(unidades >= VIDEO_MIN_UNIDADES)
        .subquery("ped")
    )
    rows = (
        await session.execute(
            select(ped.c.dia, ped.c.numero, EstoquePedidoVideo.link)
            .join(EstoquePedidoVideo, EstoquePedidoVideo.pedido_bling == ped.c.numero, isouter=True)
        )
    ).all()
    out: dict[str, dict[str, Any]] = {}
    for dia, numero, link in rows:
        d = out.setdefault(
            dia.isoformat(), {"necessarios": 0, "feitos": 0, "pendentes": []}
        )
        d["necessarios"] += 1
        if link:
            d["feitos"] += 1
        else:
            d["pendentes"].append(numero)
    for d in out.values():
        d["pendentes"].sort()
        d["status"] = (
            "feito" if d["feitos"] >= d["necessarios"]
            else "parcial" if d["feitos"] > 0
            else "nao_feito"
        )
    return out


@router.put("/pedidos/{pedido_bling}/video")
async def salvar_video_pedido(
    pedido_bling: str,
    body: PedidoVideoIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("controle_estoque", "edit"))],
) -> dict[str, Any]:
    """Salva (ou troca) o link do vídeo da embalagem do pedido. Quem tem
    equipe de vendas só mexe em pedido das lojas dela (403)."""
    pedido_bling = pedido_bling.strip()
    link = normalizar_link_mega(body.link)
    await _exigir_pedidos_visiveis(session, user, [pedido_bling])
    existe = (
        await session.execute(
            select(BlingOrder.numero).where(BlingOrder.numero == pedido_bling).limit(1)
        )
    ).scalar_one_or_none()
    if existe is None:
        raise HTTPException(404, detail={"code": "pedido_nao_encontrado"})
    agora = datetime.now(UTC)
    await session.execute(
        pg_insert(EstoquePedidoVideo)
        .values(pedido_bling=pedido_bling, link=link, salvo_por=user.id, updated_at=agora)
        .on_conflict_do_update(
            index_elements=[EstoquePedidoVideo.pedido_bling],
            set_={"link": link, "salvo_por": user.id, "updated_at": agora},
        )
    )
    await session.commit()
    row = await session.get(EstoquePedidoVideo, pedido_bling)
    assert row is not None
    logger.info(
        "estoque_pedido_video_salvo", pedido_bling=pedido_bling, user_id=str(user.id)
    )
    return {"pedido_bling": pedido_bling, **_video_out(row, nome_do_usuario(user))}


@router.delete("/pedidos/{pedido_bling}/video", status_code=204)
async def remover_video_pedido(
    pedido_bling: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("controle_estoque", "edit"))],
) -> Response:
    """Tira o link (colado no pedido errado, por exemplo). Equipe: só de
    pedido das lojas dela (403), checado antes de dizer se há vídeo."""
    await _exigir_pedidos_visiveis(session, user, [pedido_bling.strip()])
    row = await session.get(EstoquePedidoVideo, pedido_bling.strip())
    if row is None:
        raise HTTPException(404, detail={"code": "video_nao_encontrado"})
    await session.delete(row)
    await session.commit()
    logger.info(
        "estoque_pedido_video_removido", pedido_bling=pedido_bling, user_id=str(user.id)
    )
    return Response(status_code=204)
