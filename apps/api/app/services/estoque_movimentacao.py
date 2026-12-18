"""Estoque (antigo Produtos 2) › aba Movimentação (M-253, dono 02/12/2026) — o servidor.

"Cada tag vai poder ver apenas a sua movimentação": entrada (quem inseriu, data e hora) e saída
(todos os pedidos) por produto e período, só produtos simples.

De onde vem cada coisa:
  * Os produtos: os simples ativos do Controle de Estoque (as mesmas cláusulas do GET
    /api/estoque/produtos, routers/estoque.py), menos os que o ERP diz que são serviço.
  * Nome, categoria e situação: os do ERP, como a lista Produtos mostra; Cor, Produto modelo,
    Condição e os dados da China: os do cadastro do DaVinci (os mesmos de POST
    /api/produto-regras/lista, sem pedir a permissão da Tabela de Preços).
  * Entrada e saída: os lançamentos FÍSICOS do ERP (o espelho do Bling), nos dias de Brasília;
    fora a reserva (físico 0) e o "saldo e reserva de abertura" (05/11). O banco do ERP é outro:
    o servidor pergunta ao serviço `erp` pela rede interna (settings.erp_interno_url, como
    services/produto_cadastros.py), em rotas só de leitura (erp_local/movement_report.py).
    Uma pergunta para a lista inteira (mais uma para os pedidos, M-380), nunca uma por produto.
  * Saldo (físico) e reserva: os de agora do Controle de Estoque (products.stock + reserva).
  * Conferido: a marca mais nova do período em stock_checks (aba Estoque), com a mesma regra de
    quem vê do Controle de Estoque; basta um dia.
  * Número, tag de envio e Condição (M-379): o número é o código sem a tag de Cadastros › Tag de
    envio (erp_local/numero.py); a tag de envio é a coluna de tag em que o código aparece na aba
    Produtos (a regra de erp_local/static/product-number.js, aqui no servidor); a Condição é a
    do cadastro. Sem os cadastros: número = o código, sem tag e sem Condição.
  * Pedidos enviados (M-380): os números de pedido, sem repetir, das saídas do código no período
    (os mesmos que /saidas mostra em "pedido"; kit: em cada peça), numa terceira rota só de
    leitura do ERP, uma para todos os códigos. Saída manual, transferência e "Ajuste automático"
    não entram. O dia de cada pedido (o do lançamento da saída, em Brasília) fica no servidor.
  * Pedidos conferidos (M-381): dos enviados, os que saíram num dia com a marca de Conferido do
    código feita no próprio dia (em Brasília); marca feita depois não conta. Servem para pagar o
    estoque de terceiros. Exceção do dono (12/12/2026): nos dias de TOLERANCIA_M381 (05/12 a
    13/12/2026) a marca vale feita no dia ou depois, até segunda 14/12 (PRAZO_M381).
  * Aba Conferência (M-633): os mesmos pedidos conferidos, por dia e por armazém (a tag de envio
    do código), cada pedido uma vez por armazém, no primeiro dia em que valeu (`conferencia`).
  * O detalhe de um produto: cada venda é uma linha por pedido (hora em que saiu, quem vazio);
    entrada/saída manual (E3/S7, M-252) e transferência (T12, M-245) ligadas pelo espelho
    trazem a hora, o nome e a observação delas; o resto do lançamento é "Ajuste automático".
    A soma é sempre a da lista.
  * Financeiro (M-870, M-872, 14/12/2026): o que a Conferência já pagou (uma conta a pagar por
    armazém, services/conferencia_financeiro.py). A Conferência devolve, em cada dia, o dia do
    lançamento por armazém e o dia "lançado"; cada linha da Movimentação, o dia em que os pedidos
    conferidos do código foram pagos. Sem a tabela dos pagamentos no banco: tudo vazio.
  * Plataforma do pedido (M-1017, Prévia 178, 17/12/2026): cada saída de venda leva o canal e o
    número do pedido na plataforma (o `numeroloja` de bling_orders, o mesmo da coluna Número da
    Pedidos), numa leitura em lote; "pedido" continua o nº do Bling (a chave do clique).
  * O código que só o ERP tem (17/12/2026): três devoluções deram Entrada no armazém .pi de
    celulares que nunca tinham existido lá (dg053.pi, dg054.pi, dg087.pi). O ERP abriu o armazém e
    tem 1 de cada, mas a cópia do Bling (davinci.products) não tem esses códigos, e a lista os
    perdia. Agora a lista, o ✓ (`na_lista`) e o detalhe (`_produto_da_lista`) também aceitam o
    código ativo na estoque-consulta do ERP (a leitura de pedidos_estoque_catalogo.da_equipe:
    ativo, sem serviço), simples (sem kit e sem "+"), dentro das tags da pessoa
    (sku_tags.na_cerca), fora das exclusões de sempre (`_baseline_sku_exclusions`) e SEM NENHUMA
    linha na cópia (comparando lower(btrim)): o que a cópia tira de propósito (inativo, kit,
    excluído) continua fora. Saldo e reserva: os do ERP (desconhecido = null, nunca 0). Os
    códigos da cópia não mudam. ERP fora nessa leitura: a lista fica só com a cópia, como antes.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import structlog
from sqlalchemy import Text, and_, func, literal, or_, select
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.erp_local.numero import numero as numero_do_codigo
from app.erp_local.product_title import titulo_limpo as titulo_limpo
from app.erp_local.product_title import titulo_norm as titulo_norm
from app.models import (
    BlingOrder,
    EstoqueTransferencia,
    Product,
    ProdutoCadastro,
    ProdutoRegra,
    ProdutoRegraCondicao,
    Store,
    User,
    UserRole,
)
from app.models.stock_check import StockCheck
from app.services import conferencia_financeiro as cfin
from app.services import produto_composicao as pcomp
from app.services import produto_modelo_mala as pmm
from app.services.produto_cadastros import ordem as ordem_nome
from app.services.produto_regras import base_valida
from app.services.produto_tag_envio import tag_de_envio, tag_gravada, tags_gravadas
from app.services.quem_fez import nome_ou_traco, nomes_por_chave, traduzir
from app.services.sku_tag_envio import tag_do_sku, tags_de_envio
from app.services.sku_tags import na_cerca, sql_clause_for_tag, z_do_centro

logger = structlog.get_logger()

BRT = ZoneInfo("America/Sao_Paulo")

# Ligada em 03/12/2026 com o ok do Eduardo ("258 ok"). Em True: só administrador (403 admin_only). A
# cerca por tag já vale por baixo: com isto em False, quem tem stock_tags vê só as suas.
# M-258: é a ÚNICA chave do acesso por tag — o portão da tela (/api/erp-gate/authorize-tela), a
# chave `erp_movimentacao` do /api/auth/me (menu e página) e estas leituras leem daqui
# (services/erp_acesso.so_movimentacao). Ligar = trocar para False, junto com o Caddy.
SO_ADMINISTRADOR = False

# M-381 com tolerância (12/12/2026). O pessoal do armazém não tinha sido avisado de que a marca de
# Conferido tem de ser feita no próprio dia, e o .pi marcou o dia 07/12 só em 08/12. O dono, no
# sábado 12/12: "a semana passada ali, dos últimos 7 dias atrás, pode liberar para eles marcar e
# aparecer os pedidos corretos ali. Mas a partir de segunda-feira pode deixar essa trava e a gente
# tem que comunicar eles". Para os dias deste intervalo (inclusive), a marca vale feita no dia ou
# depois (antes do dia, não), até o fim do PRAZO_M381 (dono: "Até segunda 14/12"); de segunda
# 14/12/2026 em diante, só a feita no próprio dia, como sempre foi a M-381.
TOLERANCIA_M381: tuple[date, date] | None = (date(2026, 12, 5), date(2026, 12, 13))
PRAZO_M381 = date(2026, 12, 14)

PERIODO_INVALIDO = "Período inválido."
ERP_FORA = "Não foi possível ler a movimentação."
NAO_ENCONTRADO = "Produto não encontrado."
AJUSTE = "Ajuste automático"

ATOR_ERP = "davinci-api/movimentacao"  # cabeçalho HTTP: só ASCII
TIMEOUT_ERP = 25.0
ROTA_LISTA = "/api/erp-local/movimentacao"
ROTA_LANCAMENTOS = "/api/erp-local/movimentacao/lancamentos"
ROTA_PEDIDOS = "/api/erp-local/movimentacao/pedidos"  # M-380
# 17/12/2026: o código que só o ERP tem (`_so_no_erp`). A mesma rota de services/estoque_consulta
# (ROTA), com os saldos, como pedidos_estoque_catalogo.da_equipe a lê.
ROTA_CONSULTA = "/api/erp-local/estoque-consulta"
# Até este tamanho de endereço os códigos vão no `sku` da consulta (o ERP só calcula o saldo
# deles); acima, uma leitura de todos (a regra de pedidos_estoque_catalogo.por_sku).
URL_CODIGOS_MAX = 3500

# Origem de cada ligação no espelho (erp_local/bling_mirror.py).
VENDA, TRANSFERENCIA, MANUAIS = "envio", "transferencia", ("entrada", "saida")

_DIA = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# Os testes ligam aqui o próprio app do ERP (httpx.ASGITransport); em produção, a rede.
_TRANSPORTE_ERP: httpx.AsyncBaseTransport | None = None


class ErpForaError(Exception):
    """O ERP não respondeu, ou respondeu algo que não dá para ler: a tela recebe 503, nunca 0."""


def periodo(de: str | None, ate: str | None) -> tuple[date, date] | None:
    """(de, ate) ou None: vazio, data que não existe, fora de AAAA-MM-DD ou invertido."""
    dias = []
    for valor in (de, ate):
        texto = (valor or "").strip()
        if not _DIA.match(texto):
            return None
        try:
            dias.append(date.fromisoformat(texto))
        except ValueError:
            return None
    if dias[0] > dias[1]:
        return None
    return dias[0], dias[1]


async def ler_erp(rota: str, params: dict[str, str | list[str]]) -> dict:
    """GET numa rota só de leitura do ERP, pela rede interna. Como services/produto_cadastros.py:
    o ERP confia em X-ERP-Actor/X-ERP-Role só porque o Caddy os apaga do navegador; aqui a API
    se apresenta como uma pessoa comum (papel "user"), que só lê."""
    url = get_settings().erp_interno_url.rstrip("/") + rota
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_ERP, transport=_TRANSPORTE_ERP) as client:
            r = await client.get(
                url, params=params, headers={"X-ERP-Actor": ATOR_ERP, "X-ERP-Role": "user"}
            )
        if r.status_code != 200:
            logger.warning("estoque_movimentacao.erp_resposta", rota=rota, status=r.status_code)
            raise ErpForaError
        dados = r.json()
    except (httpx.HTTPError, ValueError) as e:
        logger.warning("estoque_movimentacao.erp_fora", rota=rota, erro=type(e).__name__)
        raise ErpForaError from None
    if not isinstance(dados, dict):
        raise ErpForaError
    return dados


def _dec(v: Any) -> Decimal:
    try:
        d = Decimal(str(v))
    except (InvalidOperation, TypeError, ValueError):
        raise ErpForaError from None
    if not d.is_finite():
        raise ErpForaError
    return d


def _num(d: Decimal) -> int | float:
    """Número da resposta: inteiro quando é inteiro (o normal), senão decimal."""
    return int(d) if d == d.to_integral_value() else float(d)


def _iso(momento: datetime) -> str:
    """Hora ISO com fuso, no de Brasília."""
    return momento.astimezone(BRT).isoformat(timespec="seconds")


def _momento(v: Any) -> datetime | None:
    try:
        m = datetime.fromisoformat(str(v))
    except (TypeError, ValueError):
        return None
    return m.astimezone(UTC) if m.tzinfo else None


# ------------------------------------------------------------------ cerca e produtos


def tags_do_usuario(user: User) -> list[str] | None:
    """A cerca do Controle de Estoque, sem parâmetro de tag: None = administrador (tudo); senão
    as stock_tags dele (sem nenhuma: 403 no_stock_tag)."""
    from app.routers.estoque import _resolve_tags

    return _resolve_tags(user, None)


def _onde_produtos(tags: list[str] | None) -> list:
    """As cláusulas do GET /api/estoque/produtos (simples ativos, sem "+", sem os números de
    caixa), com a cerca por tag; sem o filtro com/sem estoque."""
    from app.routers.estoque import _active_simple_product_clauses, _baseline_sku_exclusions

    onde = [
        *_active_simple_product_clauses(),
        Product.sku.notlike("%+%"),
        *_baseline_sku_exclusions(Product.sku),
    ]
    if tags is not None:
        onde.append(or_(*[sql_clause_for_tag(Product.sku, t) for t in tags]))
    return onde


async def _no_centro(session: AsyncSession, user: User, itens: list, codigo) -> list:
    """M-982 (16/12/2026): os itens (`codigo(item)` = o código) cujo produto é de um centro de
    custo da pessoa (services/centro_custo_acesso), na mesma ordem. Sem cerca, todos."""
    from app.services import centro_custo_acesso

    cerca = await centro_custo_acesso.da_pessoa(session, user)
    if cerca is None:
        return itens
    meus = await centro_custo_acesso.codigos_permitidos(session, cerca, [codigo(i) for i in itens])
    return [i for i in itens if codigo(i) in meus]


# ------------------------------------------------------------------ o código que só o ERP tem
# 17/12/2026: dg053.pi, dg054.pi e dg087.pi (devoluções que abriram o armazém .pi no ERP) não estão
# na cópia do Bling, e a lista os perdia. As regras estão no começo do arquivo.


@dataclass(frozen=True)
class SoNoErp:
    """Um código que só o ERP tem, no lugar da linha da cópia (os mesmos nomes de campo): o
    disponível (`stock`) e a reserva do ERP; None = o ERP não sabe (nunca 0)."""

    sku: str
    name: str | None
    stock: Decimal | None
    reserved_stock: Decimal | None


def _da_consulta(dados: dict) -> list[dict]:
    """Os produtos da estoque-consulta com os saldos (só os ativos, sem serviço), validados como
    pedidos_estoque_catalogo.da_equipe os valida. Resposta que não dá para ler: ErpForaError."""
    from app.services.estoque_consulta import _produtos_do_erp

    out = []
    for p in _produtos_do_erp(dados):
        if not isinstance(p.get("nome"), str) or not {"disponivel", "reserva"} <= p.keys():
            raise ErpForaError
        out.append(
            {
                "sku": p["sku"],
                "nome": p["nome"],
                "kit": bool(p.get("kit")),
                "disponivel": None if p["disponivel"] is None else _dec(p["disponivel"]),
                "reserva": None if p["reserva"] is None else _dec(p["reserva"]),
            }
        )
    return out


async def _consulta(codigos: list[str] | None = None) -> list[dict] | None:
    """A estoque-consulta do ERP com os saldos: de todos, ou só a destes códigos (o ERP os acha
    sem olhar maiúsculas nem espaços). ERP fora ou resposta que não dá para ler: None (quem chama
    fica como antes, só com a cópia)."""
    params: dict[str, str | list[str]] = {"saldos": "1"}
    if codigos is not None:
        from urllib.parse import urlencode

        if len(urlencode({"sku": codigos}, doseq=True)) <= URL_CODIGOS_MAX:
            params["sku"] = codigos
    try:
        return _da_consulta(await ler_erp(ROTA_CONSULTA, params))
    except ErpForaError:
        logger.warning("estoque_movimentacao.consulta_fora")
        return None


async def _fora_da_copia(session: AsyncSession, codigos: Iterable[str]) -> set[str]:
    """Dos `codigos`, os que passam nas exclusões de sempre do Controle de Estoque
    (`_baseline_sku_exclusions`, a mesma cláusula) e não têm NENHUMA linha na cópia (nem inativa,
    nem kit, nem de outra tag), comparando lower(btrim). Uma consulta só."""
    from app.routers.estoque import _baseline_sku_exclusions

    lista = sorted({c for c in codigos if c})
    if not lista:
        return set()
    erp = func.unnest(literal(lista, ARRAY(Text))).table_valued("codigo").render_derived(name="erp")
    codigo = erp.c.codigo
    na_copia = (
        select(Product.id)
        .where(func.lower(func.btrim(Product.sku)) == func.lower(func.btrim(codigo)))
        .exists()
    )
    return set(
        (
            await session.execute(
                select(codigo).select_from(erp).where(*_baseline_sku_exclusions(codigo), ~na_copia)
            )
        ).scalars()
    )


async def _so_no_erp(
    session: AsyncSession, tags: list[str] | None, produtos_erp: list[dict]
) -> list[SoNoErp]:
    """Dos produtos da estoque-consulta (`_da_consulta`), os que a lista mostra sem a cópia, na
    ordem em que vieram: simples (sem kit e sem "+"), dentro das tags de quem pede
    (`sku_tags.na_cerca`; tags None = administrador, todas) e fora da cópia (`_fora_da_copia`)."""
    candidatos = [p for p in produtos_erp if not p["kit"] and "+" not in p["sku"]]
    if tags is not None and candidatos:
        centros = await z_do_centro(session)
        candidatos = [p for p in candidatos if na_cerca(p["sku"], tags, centros)]
    if not candidatos:
        return []
    livres = await _fora_da_copia(session, (p["sku"] for p in candidatos))
    return [
        SoNoErp(p["sku"], p["nome"] or None, p["disponivel"], p["reserva"])
        for p in candidatos
        if p["sku"] in livres
    ]


def _saldo_e_reserva(p: Any) -> tuple[int | float | None, int | float | None]:
    """(Saldo, Reserva) da linha da lista. Da cópia: disponível + reserva e a reserva, como sempre
    (vazio = 0). Só no ERP: os do ERP; qualquer um desconhecido deixa o Saldo null (nunca 0)."""
    if isinstance(p, SoNoErp):
        reserva = p.reserved_stock
        saldo = None if p.stock is None or reserva is None else p.stock + reserva
        return (
            None if saldo is None else _num(saldo),
            None if reserva is None else _num(reserva),
        )
    reserva = int(p.reserved_stock or 0)
    return int(p.stock or 0) + reserva, reserva


def _inteiro_ou_none(valor: Decimal | None) -> int | None:
    """O número para as colunas inteiras da marca (stock_checks.saldo_virtual e reserved): o
    inteiro que cabe nelas; decimal, grande demais ou desconhecido, None (nunca 0)."""
    if valor is None or valor != valor.to_integral_value():
        return None
    inteiro = int(valor)
    return inteiro if -(2**31) <= inteiro < 2**31 else None


async def na_lista(
    session: AsyncSession, user: User, skus
) -> dict[str, tuple[int | None, int | None]]:
    """Os códigos de `skus` (o código exato, como a lista os manda) que a lista desta aba mostra
    a `user` — a mesma cerca de `_produtos_e_pedidos` (`_onde_produtos` com as tags dele): {sku:
    (saldo disponível, reserva)}, os do Controle de Estoque, que a lista mostra (Saldo = a soma
    dos dois, Reserva = a reserva). Fora da lista, fica de fora (o chamador recusa).
    12/12/2026 (Eduardo: "o pessoal dos armazéns não está conseguindo conferir o estoque em
    Movimentação"): o Conferido de HOJE só aceitava o que o catálogo do ERP devolve; a lista mostra
    também o que o ERP não tem ativo (excluído, sem armazém) ou nem tem. O serviço que a lista
    esconde (só o ERP sabe o tipo) passa aqui, dentro das tags da pessoa: não é visto, não pesa.
    17/12/2026: e o código que só o ERP tem (`_so_no_erp`, o mesmo código exato), com o
    disponível e a reserva do ERP; o que não cabe na marca (decimal, desconhecido) vai None."""
    codigos = sorted({s for s in skus if isinstance(s, str) and s})
    if not codigos:
        return {}
    tags = tags_do_usuario(user)  # sem tag: 403 no_stock_tag, como a lista
    out: dict[str, tuple[int | None, int | None]] = {}
    for inicio in range(0, len(codigos), 1000):  # o lote vai até 20 mil códigos
        linhas = await session.execute(
            select(Product.sku, Product.stock, Product.reserved_stock)
            .where(and_(*_onde_produtos(tags)), Product.sku.in_(codigos[inicio : inicio + 1000]))
            .order_by(Product.sku)
        )
        for p in linhas:
            out.setdefault(p.sku, (int(p.stock or 0), int(p.reserved_stock or 0)))
    faltam = [c for c in codigos if c not in out]
    if faltam and (produtos_erp := await _consulta(faltam)):
        procurados = set(faltam)
        for p in await _so_no_erp(
            session, tags, [p for p in produtos_erp if p["sku"] in procurados]
        ):
            out.setdefault(p.sku, (_inteiro_ou_none(p.stock), _inteiro_ou_none(p.reserved_stock)))
    # M-982: o ✓ só nos produtos que a lista mostra (os centros de custo da pessoa).
    return dict(await _no_centro(session, user, list(out.items()), lambda e: e[0]))


def _no_erp(sku: str, erp: dict[str, dict], minusculos: dict[str, list[str]]) -> dict | None:
    """O produto como o ERP o guarda: o mesmo código, ou o único que só muda nas maiúsculas
    (a mesma regra de erp_local/movement_report.code)."""
    if sku in erp:
        return erp[sku]
    achados = minusculos.get(sku.lower(), [])
    return erp[achados[0]] if len(achados) == 1 else None


@dataclass
class Cadastro:
    cor: str | None
    produto_modelo: str | None
    condicoes: list[str]
    china: dict | None
    # M-515: o Centro de custo que vale no produto (o escolhido; vazio, o herdado); None = não lido.
    centro: str | None = None
    # M-643: o Produto modelo fabricante digitado no cadastro (M-250, o mesmo da lista Produtos);
    # vazio = "". Só para a busca: não entra na Descrição.
    produto_modelo_fabricante: str = ""

    def produto(self, composto: bool) -> dict:
        """O 5º argumento de `titulo_limpo` (a regra da mala, só no centro Mala)."""
        return {"modelo": self.produto_modelo, "centro": self.centro, "composto": composto}


async def _cadastros(
    session: AsyncSession, skus: list[str], *, strict_centers: bool = False, so_textos: bool = False
) -> tuple[dict[str, Cadastro], list]:
    """Cor, Produto modelo, Condições e dados da China de cada código, como a lista Produtos os
    recebe de POST /api/produto-regras/lista — uma consulta para a lista inteira por tabela.
    `so_textos` (M-897): sem ler os dados da China nem o Centro de custo (ficam None)."""
    tags = await tags_de_envio(session)
    bases = {sku: b for sku in skus if (b := base_valida(sku, tags))}
    unicas = sorted(set(bases.values()))
    regras: dict[str, ProdutoRegra] = {}
    marcadas: dict[str, list[str]] = {}
    nomes: dict[Any, str] = {}
    if unicas:
        regras = {
            r.sku_base: r
            for r in (
                await session.execute(select(ProdutoRegra).where(ProdutoRegra.sku_base.in_(unicas)))
            ).scalars()
        }
        cor_ids = sorted({r.cor_id for r in regras.values() if r.cor_id}, key=str)
        if cor_ids:
            nomes = dict(
                (
                    await session.execute(
                        select(ProdutoCadastro.id, ProdutoCadastro.nome).where(
                            ProdutoCadastro.id.in_(cor_ids)
                        )
                    )
                ).all()
            )
        lidas: dict[str, list[str]] = {}
        for b, nome in (
            await session.execute(
                select(ProdutoRegraCondicao.sku_base, ProdutoCadastro.nome)
                .join(ProdutoCadastro, ProdutoCadastro.id == ProdutoRegraCondicao.condicao_id)
                .where(ProdutoRegraCondicao.sku_base.in_(unicas))
            )
        ).all():
            lidas.setdefault(b, []).append(nome)
        marcadas = {b: sorted(v, key=ordem_nome) for b, v in lidas.items()}
    catalogo = await pcomp.carregar(session, tags)
    china = None if so_textos else await pmm.carregar_china(session)
    if so_textos:
        centros = {}
    elif strict_centers:
        # Documento do cliente: falha de leitura nunca vira centro vazio silenciosamente.
        from app.services.importacao_estoque import centros_de_custo

        centros = await centros_de_custo(session, skus)
    else:
        centros = await _centros(session, skus)
    out: dict[str, Cadastro] = {}
    for sku in skus:
        base = bases.get(sku)
        regra = regras.get(base) if base else None
        modelo = (
            catalogo.modelos.get(regra.produto_modelo_id)
            if regra is not None and regra.produto_modelo_id is not None
            else None
        )
        out[sku] = Cadastro(
            cor=nomes.get(regra.cor_id) if regra is not None and regra.cor_id else None,
            produto_modelo=((modelo.nome or "").strip() or None) if modelo is not None else None,
            condicoes=marcadas.get(base, []) if base else [],
            china=china.do_produto(sku).out() if china is not None else None,
            centro=centros.get(sku.strip()),
            # M-643: da mesma regra já lida acima (nenhuma consulta a mais).
            produto_modelo_fabricante=(
                (regra.produto_modelo_fabricante or "").strip() if regra is not None else ""
            ),
        )
    return out, tags


async def cadastros_dos_codigos(session: AsyncSession, skus: Iterable[str]) -> dict[str, Cadastro]:
    """{código, como veio: a Cor, o Produto modelo e as Condições do cadastro} (M-897, a aba
    Garantia do Atendimento), numa leitura só. `china` e `centro` não são lidos (None)."""
    codigos = sorted({s for s in skus if s})
    return (await _cadastros(session, codigos, so_textos=True))[0] if codigos else {}


async def _centros(session: AsyncSession, skus: list[str]) -> dict[str, str | None]:
    """M-515: o Centro de custo de cada código, pela conta única da Importação (o escolhido;
    vazio, o herdado da linha da Tabela de Preços ou da categoria), numa leitura só. Com erro: {}
    — a Descrição fica a de hoje (sem a regra da mala), nada cai."""
    from app.services.importacao_estoque import centros_de_custo

    try:
        async with session.begin_nested():
            return await centros_de_custo(session, skus)
    except Exception as e:  # noqa: BLE001 — sem o centro, a Descrição é a de antes
        logger.warning("estoque_movimentacao.centro_falhou", erro=type(e).__name__)
        return {}


# ------------------------------------------------------------------ número e tag de envio (M-379)
# Porte de numeroLer e numeroAgrupar de erp_local/static/product-number.js (a função única da aba
# Produtos). A aba não usa aquela função porque ela depende de leituras que a Movimentação não faz
# (cadastros e produtos do ERP); a regra é a mesma. O número é o de erp_local/numero.py (os casos
# de erp_local_tests/numero_casos.json).

TAG_PADRAO = ".cd"  # NUMERO_TAG_PADRAO: mala e eletro sem tag no código
_FIM_FORA = re.compile(r".(\.[a-z]{2})\Z")  # fim fora do cadastro (ponto e duas letras: .us)
_CATEGORIA_PADRAO = re.compile(r"(?:mala|eletro)", re.IGNORECASE | re.ASCII)


def tag_do_codigo(
    sku: str | None,
    categoria: Any,
    tags: list[str],
    gravadas: Mapping[str, str] | None = None,
) -> tuple[str | None, bool]:
    """numeroLer: (tag, escrita). A tag de Cadastros que TODAS as peças têm no fim (escrita); sem
    ela, a Tag de envio do cadastro do produto (`gravadas`, M-463); sem tag nenhuma e sem fim fora
    do cadastro (como .us), mala ou eletro (a categoria começa por Mala ou Eletro) vão para ".cd",
    se ele está no cadastro; o resto (tags diferentes entre as peças, celular sem tag, fim fora do
    cadastro): None, só no Total."""
    lista = [t for t in tags if t and "+" not in t]
    pecas: list[tuple[str, str]] = []
    for parte in str(sku or "").lower().split("+"):
        peca = parte.strip()
        tag = tag_do_sku(peca, lista) or ""
        fim = None if tag else _FIM_FORA.search(peca)
        pecas.append((tag, fim.group(1) if fim else ""))
    escrita = pecas[0][0] if all(t == pecas[0][0] for t, _ in pecas) else ""
    if escrita:
        return escrita, True
    gravada = tag_gravada(sku, lista, gravadas or {})
    if gravada:
        return gravada, False
    padrao = (
        not any(t for t, _ in pecas)
        and not any(f for _, f in pecas)
        and _CATEGORIA_PADRAO.match(str(categoria or "").strip()) is not None
        and TAG_PADRAO in lista
    )
    return (TAG_PADRAO if padrao else None), False


def tags_no_numero(codigos: list[tuple[str, str | None, bool]]) -> list[str | None]:
    """numeroAgrupar: (número, tag, escrita) de cada linha, na ordem da lista → a tag em que cada
    uma aparece. Dois códigos do mesmo número na mesma tag: fica o que traz a tag escrita; empate,
    o 1º da lista; o outro fica None (só no Total)."""
    dono: dict[tuple[str, str], int] = {}
    for i, (numero, tag, escrita) in enumerate(codigos):
        if tag is None:
            continue
        j = dono.get((numero, tag))
        if j is None or (escrita and not codigos[j][2]):
            dono[(numero, tag)] = i
    ficam = set(dono.values())
    return [tag if i in ficam else None for i, (_, tag, _) in enumerate(codigos)]


def _dia_de_brasilia(momento: datetime) -> date:
    return momento.astimezone(BRT).date()


async def _conferidos(
    session: AsyncSession, user: User, skus: list[str], de: date, ate: date
) -> dict[str, tuple[str | None, datetime, set[date]]]:
    """A marca de conferido mais nova do período por código (aba Estoque): {sku: (quem, quando,
    dias)}. Quem vê as de todos (administrador ou controle_estoque_see_all) vê a de qualquer
    pessoa; os outros, só as suas (a regra de routers/estoque.py).
    M-381 (03/12/2026): dias = os que têm marca feita no próprio dia, por qualquer das pessoas que
    quem pede vê: a linha da marca nasceu ou foi mexida por último nele, em Brasília (a hora exata
    da 1ª marca não fica guardada)."""
    from app.routers.estoque import _user_sees_all_checks

    if not skus:
        return {}
    onde = [
        StockCheck.section == "estoque",
        StockCheck.reference_date >= de,
        StockCheck.reference_date <= ate,
        StockCheck.conferido.is_(True),
        StockCheck.reference_id.in_(skus),
    ]
    if not _user_sees_all_checks(user):
        onde.append(StockCheck.user_id == user.id)
    linhas = (
        await session.execute(
            select(
                StockCheck.reference_id,
                StockCheck.reference_date,
                StockCheck.created_at,
                StockCheck.updated_at,
                User.name,
            )
            .join(User, User.id == StockCheck.user_id)
            .where(and_(*onde))
            .order_by(StockCheck.reference_id, StockCheck.updated_at.desc())
        )
    ).all()
    out: dict[str, tuple[str | None, datetime, set[date]]] = {}
    for r in linhas:
        if r.reference_id not in out:  # a 1ª linha de cada código é a marca mais nova
            quem = nome_ou_traco(r.name)
            out[r.reference_id] = (quem, r.updated_at, set())
        if r.reference_date in (
            _dia_de_brasilia(r.created_at),
            _dia_de_brasilia(r.updated_at),
        ) or _feita_depois_na_tolerancia(r.reference_date, r.created_at, r.updated_at):
            out[r.reference_id][2].add(r.reference_date)
    return out


def _feita_depois_na_tolerancia(dia: date, criada: datetime, mexida: datetime) -> bool:
    """O dia está no intervalo de TOLERANCIA_M381 e a linha da marca nasceu ou foi mexida por
    último entre o próprio dia e o fim do PRAZO_M381 (em Brasília). Marca feita ANTES do dia (ex.:
    no sábado para o domingo) não vale — ninguém conferiu —, nem a feita depois do prazo."""
    if TOLERANCIA_M381 is None:
        return False
    de, ate = TOLERANCIA_M381
    if not de <= dia <= ate:
        return False
    return any(dia <= _dia_de_brasilia(m) <= PRAZO_M381 for m in (criada, mexida))


def _dia_do_erp(v: Any) -> date:
    texto = v if isinstance(v, str) else ""
    if not _DIA.match(texto):
        raise ErpForaError
    try:
        return date.fromisoformat(texto)
    except ValueError:
        raise ErpForaError from None


async def pedidos_enviados(de: date, ate: date) -> dict[str, dict[str, list[date]]]:
    """M-380: os pedidos das saídas de cada código no período, numa leitura só do ERP (para
    todos os códigos): {código do ERP: {pedido: [dias]}}, os pedidos na ordem do ERP (o
    lançamento mais antigo primeiro), sem repetir. O dia é o do lançamento da saída em Brasília
    (o que põe a peça na Saída do dia), nunca o shipped_at do pedido; fica aqui no servidor.
    Resposta que não dá para ler: ErpForaError (503), nunca pedidos zerados."""
    dados = await ler_erp(ROTA_PEDIDOS, {"de": de.isoformat(), "ate": ate.isoformat()})
    produtos = dados.get("produtos")
    if not isinstance(produtos, list):
        raise ErpForaError
    out: dict[str, dict[str, list[date]]] = {}
    for item in produtos:
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("sku"), str)
            or not isinstance(item.get("pedidos"), list)
        ):
            raise ErpForaError
        pedidos = out.setdefault(item["sku"], {})
        for pedido in item["pedidos"]:
            if (
                not isinstance(pedido, dict)
                or not isinstance(pedido.get("numero"), str)
                or not pedido["numero"]
                or not isinstance(pedido.get("dias"), list)
            ):
                raise ErpForaError
            dias = pedidos.setdefault(pedido["numero"], [])
            for valor in pedido["dias"]:
                dia = _dia_do_erp(valor)
                if dia not in dias:
                    dias.append(dia)
            dias.sort()
    return out


async def _produtos_e_pedidos(
    session: AsyncSession, tags: list[str] | None, de: date, ate: date
) -> tuple[list[tuple[Any, dict | None]], dict[str, dict[str, list[date]]]]:
    """Os produtos da lista de quem pede, cada um com a sua linha do ERP (ou None), menos os que
    o ERP diz que são serviço: os da cópia em ordem de código e, depois deles, os que só o ERP
    tem (`SoNoErp`, 17/12/2026); e os pedidos das saídas (M-380). A mesma leitura da
    Movimentação e da Conferência (M-633). ERP fora: ErpForaError (a estoque-consulta fora não:
    a lista fica só com a cópia, como antes)."""
    produtos: list[Any] = list(
        (
            await session.execute(
                select(Product.sku, Product.name, Product.stock, Product.reserved_stock)
                .where(and_(*_onde_produtos(tags)))
                .order_by(Product.sku)
            )
        ).all()
    )
    # As somas, (M-380) os pedidos das saídas e (17/12/2026) a estoque-consulta: três leituras do
    # ERP ao mesmo tempo, cada uma para todos os códigos. Somas ou pedidos que falhem: 503, nunca
    # zero; a consulta que falhe (`_consulta` = None): só os da cópia, como antes.
    dados, pedidos_erp, produtos_erp = await asyncio.gather(
        ler_erp(ROTA_LISTA, {"de": de.isoformat(), "ate": ate.isoformat()}),
        pedidos_enviados(de, ate),
        _consulta(),
        return_exceptions=True,
    )
    if isinstance(dados, BaseException):
        raise dados
    if isinstance(pedidos_erp, BaseException):
        raise pedidos_erp
    if isinstance(produtos_erp, BaseException):
        raise produtos_erp
    linhas_erp = dados.get("produtos")
    if not isinstance(linhas_erp, list):
        raise ErpForaError
    erp: dict[str, dict] = {}
    minusculos: dict[str, list[str]] = {}
    for item in linhas_erp:
        if not isinstance(item, dict) or not isinstance(item.get("sku"), str):
            raise ErpForaError
        erp[item["sku"]] = item
        minusculos.setdefault(item["sku"].lower(), []).append(item["sku"])
    if produtos_erp:
        produtos.extend(await _so_no_erp(session, tags, produtos_erp))

    escolhidos = []
    for p in produtos:
        if not p.sku:
            continue
        no_erp = _no_erp(p.sku, erp, minusculos)
        if no_erp is not None and no_erp.get("tipo") == "service":
            continue  # serviço não tem estoque (kind do ERP)
        escolhidos.append((p, no_erp))
    return escolhidos, pedidos_erp


async def lista(
    session: AsyncSession, user: User, de: date, ate: date
) -> tuple[list[dict], list[str]]:
    """(linhas, tags_envio). Uma linha por produto (mesmo sem movimento), só os campos do pedido
    (vazio null, número 0), em ordem de código (os que só o ERP tem, depois; a tela ordena; o
    saldo que o ERP não sabe vai null). tags_envio: as de Cadastros › Tag de envio, A–Z;
    quem só vê algumas tags recebe só as tag_envio das suas linhas; sem os cadastros, []."""
    tags = tags_do_usuario(user)
    escolhidos, pedidos_erp = await _produtos_e_pedidos(session, tags, de, ate)
    # M-982 (16/12/2026): depois das tags, só os produtos dos centros de custo da pessoa.
    escolhidos = await _no_centro(session, user, escolhidos, lambda e: e[0].sku)
    skus = [p.sku for p, _ in escolhidos]

    cadastros: dict[str, Cadastro] = {}
    tags_envio: list[str] = []
    gravadas: dict[str, str] = {}
    lidos = False
    try:
        async with session.begin_nested():
            cadastros, tags_envio = await _cadastros(session, skus)
            gravadas = await tags_gravadas(session)  # M-463
        lidos = True
    except Exception as e:  # noqa: BLE001 — sem o cadastro, a Descrição é o nome (em dúvida)
        logger.warning("estoque_movimentacao.cadastro_falhou", erro=type(e).__name__)
        cadastros, tags_envio = {}, []
    conferidos = await _conferidos(session, user, skus, de, ate)

    # M-379: número e tag de envio de cada linha (sem os cadastros: o código, sem tag). Dois
    # códigos do mesmo número na mesma tag: olha só as linhas desta resposta (sem kits: a lista
    # não tem código com "+").
    leituras: list[tuple[str, str | None, bool]] = []
    for p, no_erp in escolhidos:
        if not lidos:
            leituras.append((p.sku, None, False))
            continue
        tag, escrita = tag_do_codigo(p.sku, (no_erp or {}).get("categoria"), tags_envio, gravadas)
        leituras.append((numero_do_codigo(p.sku, tags_envio), tag, escrita))
    na_tag = tags_no_numero(leituras)
    if not lidos:
        tags_resposta: list[str] = []
    elif tags is None:
        tags_resposta = sorted({t for t in tags_envio if t and "+" not in t})
    else:
        tags_resposta = sorted({t for t in na_tag if t})

    # M-872: o que a Conferência já pagou (armazém × pedido), lido uma vez para todas as linhas.
    # O armazém é o da Conferência (a tag do código, `tag_do_codigo`), não a coluna em que o
    # código aparece.
    conferidos_de: list[list[str]] = []
    for p, no_erp in escolhidos:
        marca = conferidos.get(p.sku)
        dias_marca: set[date] = marca[2] if marca else set()
        pedidos = pedidos_erp.get(no_erp["sku"], {}) if no_erp else {}
        conferidos_de.append([n for n, dias in pedidos.items() if not dias_marca.isdisjoint(dias)])
    pagos = await cfin.pagos(session, {n for ns in conferidos_de for n in ns})

    out: list[dict] = []
    for (p, no_erp), (numero, tag_codigo, _), tag_envio, pedidos_conferidos in zip(
        escolhidos, leituras, na_tag, conferidos_de, strict=True
    ):
        nome = (no_erp or {}).get("nome") or p.name or None
        c = cadastros.get(p.sku)
        # M-639 (dono, 08/12/2026: "tem que ser igual"): a Descrição é o nome como está gravado no
        # cadastro, o mesmo texto da lista Produtos (M-647), sem limpar de novo. O título limpo de
        # antes vai à parte, em "titulo_limpo", só para a busca da tela achar tudo o que achava
        # (item 4): p2TituloOf com Cor e Produto modelo à vista, sem Condição; em dúvida, só sem
        # o AVULSO. M-515: com o Produto modelo e o Centro de custo (a regra da mala); kit = o
        # tipo do ERP.
        composto = (no_erp or {}).get("tipo") == "kit"
        limpo = titulo_limpo(
            nome,
            c.cor if c else None,
            [],
            c.china if c else None,
            c.produto(composto) if c else None,
        )
        marca = conferidos.get(p.sku)
        saldo, reserva = _saldo_e_reserva(p)  # 17/12/2026: só no ERP, os saldos do ERP
        # M-380: pelo código como o ERP o guarda (o mesmo das somas); sem ele, nenhum.
        pedidos = pedidos_erp.get(no_erp["sku"], {}) if no_erp else {}
        # M-381: a marca é pelo código do DaVinci (p.sku); o pedido vale se saiu num dia conferido
        # (`conferidos_de`, acima).
        out.append(
            {
                "sku": p.sku,
                "numero": numero,
                "tag_envio": tag_envio,
                "nome": nome,
                "produto_modelo": c.produto_modelo if c else None,
                "cor": c.cor if c else None,
                # M-643: para a busca da tela (vazio = ""); a Descrição não muda.
                "produto_modelo_fabricante": c.produto_modelo_fabricante if c else "",
                "condicao": ", ".join(c.condicoes) if c and c.condicoes else None,
                "categoria": (no_erp or {}).get("categoria") or None,
                # M-626: o Centro de custo da Descrição (M-515, `_centros`); sem ele, null.
                "centro_custo": (c.centro or None) if c else None,
                "situacao": (no_erp or {}).get("situacao") or "Ativo",
                "tag": tag_de_envio(p.sku, tags_envio, gravadas) if c else None,
                "descricao": nome,
                "titulo_limpo": limpo or None,  # M-639: só para a busca (o que a tela mostrava)
                "entrada": _num(_dec(no_erp.get("entrada", 0))) if no_erp else 0,
                "saida": _num(_dec(no_erp.get("saida", 0))) if no_erp else 0,
                "saldo": saldo,
                "reserva": reserva,
                "pedidos_enviados": list(pedidos),
                "pedidos_conferidos": pedidos_conferidos,
                "conferido": marca is not None,
                "conferido_por": marca[0] if marca else None,
                "conferido_em": _iso(marca[1]) if marca else None,
                # M-872: financeiro (o dia mais novo, ou null), financeiro_datas, financeiro_pagos.
                **cfin.da_linha(tag_codigo, pedidos_conferidos, pagos),
            }
        )
    return out, tags_resposta


# ------------------------------------------------------------------ aba Conferência (M-633)
# Pedido do dono (07/12/2026): uma tabela como a do Excel — os dias nas linhas, os armazéns (as tags
# de envio) nas colunas e, em cada casa, os pedidos conferidos no dia. Sem regra nova: os mesmos
# produtos, pedidos e marcas da Movimentação (`_produtos_e_pedidos`, `_conferidos`); o armazém é a
# tag do código (`tag_do_codigo`, direto, sem a regra dos dois códigos do mesmo número).


def _centro_chave(nome: Any) -> str:
    """O Centro de custo para comparar (sem espaços em volta, sem maiúsculas)."""
    return str(nome or "").strip().casefold()


def _ordem_pedido(numero: str) -> tuple[int, str]:
    """Os números de pedido em ordem de número (os mais curtos antes: 9999 vem antes de 10000)."""
    return len(numero), numero


async def conferencia_base(
    session: AsyncSession, user: User, de: date, ate: date, centros_pedidos: list[str]
) -> tuple[list[str], list[str], dict[tuple[str, str], date]]:
    """A conta da Conferência: (tags, centros, primeiro), com `primeiro` = (armazém, pedido) → o
    primeiro dia do período em que o pedido valeu ali. É o que a tabela mostra e o que o Financeiro
    paga (M-870).
      * Conferido: o pedido saiu (lançamento da venda, dia de Brasília) num dia em que o código tem
        marca de Conferido feita no próprio dia — a regra de "pedidos_conferidos" da lista, com a
        mesma cerca das marcas (quem não vê as de todos conta só as suas).
      * Armazém: a tag do código (`tag_do_codigo`); pedido com itens em dois armazéns conta em
        cada um, no mesmo armazém uma vez só, no PRIMEIRO dia em que valeu (a soma da coluna é o
        total sem repetir). Código sem tag, ou com tag fora de `tags`, fica de fora.
      * tags: administrador, as de Cadastros › Tag de envio (A–Z, mesmo zeradas); os outros, as
        dos códigos que vê. centros: os Centros de custo (`_centros`) dos códigos que a pessoa vê,
        A–Z, sem o filtro (o menu não encolhe); `centros_pedidos` vazio = todos.
    ERP fora: ErpForaError (503), nunca zero."""
    tags = tags_do_usuario(user)
    escolhidos, pedidos_erp = await _produtos_e_pedidos(session, tags, de, ate)
    skus = [p.sku for p, _ in escolhidos]
    tags_envio = await tags_de_envio(session)
    gravadas = await tags_gravadas(session)  # M-463
    centros = await _centros(session, skus)
    conferidos = await _conferidos(session, user, skus, de, ate)

    tag_de: dict[str, str] = {}
    for p, no_erp in escolhidos:
        tag, _ = tag_do_codigo(p.sku, (no_erp or {}).get("categoria"), tags_envio, gravadas)
        if tag:
            tag_de[p.sku] = tag
    if tags is None:
        colunas = sorted({t for t in tags_envio if t and "+" not in t})
    else:
        colunas = sorted(set(tag_de.values()))
    centros_lista = sorted(
        {c.strip() for c in (centros.get(s.strip()) for s in skus) if c and c.strip()},
        key=ordem_nome,
    )
    filtro = {_centro_chave(c) for c in centros_pedidos if _centro_chave(c)}

    # (armazém, pedido) → o primeiro dia do período em que ele valeu ali.
    primeiro: dict[tuple[str, str], date] = {}
    for p, no_erp in escolhidos:
        tag = tag_de.get(p.sku)
        marca = conferidos.get(p.sku)
        if tag is None or tag not in colunas or marca is None or no_erp is None:
            continue
        if filtro and _centro_chave(centros.get(p.sku.strip())) not in filtro:
            continue
        for numero, dias in pedidos_erp.get(no_erp["sku"], {}).items():
            valem = [d for d in dias if d in marca[2] and de <= d <= ate]
            if not valem:
                continue
            chave = (tag, numero)
            dia = min(valem)
            if chave not in primeiro or dia < primeiro[chave]:
                primeiro[chave] = dia
    return colunas, centros_lista, primeiro


async def conferencia(
    session: AsyncSession, user: User, de: date, ate: date, centros_pedidos: list[str]
) -> dict[str, Any]:
    """{de, ate, tags, centros, financeiro_ativo, dias: [{data, pedidos: {tag: [números]},
    financeiro: {tag: dia do lançamento}, a_pagar: {tag: n}, lancado, lancados}]}, todos os dias
    do período (sem pedidos: listas vazias). As regras estão em `conferencia_base`; o Financeiro
    (M-870), em services/conferencia_financeiro.py (`do_dia`)."""
    colunas, centros_lista, primeiro = await conferencia_base(
        session, user, de, ate, centros_pedidos
    )
    por_dia: dict[date, dict[str, list[str]]] = {
        de + timedelta(days=n): {t: [] for t in colunas} for n in range((ate - de).days + 1)
    }
    for (tag, numero), dia in primeiro.items():
        por_dia[dia][tag].append(numero)
    for casas in por_dia.values():
        for numeros in casas.values():
            numeros.sort(key=_ordem_pedido)
    # M-870: o que já foi pago. `financeiro_ativo`: a tabela dos pagamentos já está no banco (a
    # tela só mostra a coluna e o botão Financeiro com true).
    do_dia = cfin.do_dia(primeiro, await cfin.pagos(session, {n for _, n in primeiro}))
    vazio = {"financeiro": {}, "a_pagar": {}, "lancado": None, "lancados": []}
    return {
        "de": de.isoformat(),
        "ate": ate.isoformat(),
        "tags": colunas,
        "centros": centros_lista,
        "financeiro_ativo": await cfin.tabela_existe(session),
        "dias": [
            {"data": dia.isoformat(), "pedidos": casas, **do_dia.get(dia, vazio)}
            for dia, casas in por_dia.items()
        ],
    }


# ------------------------------------------------------------------ detalhe de um produto


class ForaDaListaError(Exception):
    """O código não está na lista de quem pede (exista ou não)."""


async def _produto_da_lista(session: AsyncSession, tags: list[str] | None, sku: str) -> str:
    """O código como o Controle de Estoque o guarda, se ele está na lista de quem pede. Sem ele
    na cópia (17/12/2026): o código como o ERP o guarda (o mesmo, ou o único que só muda nas
    maiúsculas), se só o ERP o tem e a lista o mostra (`_so_no_erp`)."""
    texto = (sku or "").strip()
    if not texto or len(texto) > 120:
        raise ForaDaListaError
    achados = (
        (
            await session.execute(
                select(Product.sku).where(
                    and_(*_onde_produtos(tags), func.lower(Product.sku) == texto.lower())
                )
            )
        )
        .scalars()
        .all()
    )
    if texto in achados:
        return texto
    if len(achados) == 1:
        return achados[0]
    if not achados and (produtos_erp := await _consulta([texto])):
        from app.erp_local.stock_consult import por_codigo

        achado = por_codigo(produtos_erp, [texto]).get(texto)
        if achado is not None and await _so_no_erp(session, tags, [achado]):
            return achado["sku"]
    raise ForaDaListaError


async def _nomes_das_transferencias(session: AsyncSession, numeros: set[int]) -> dict[int, str]:
    if not numeros:
        return {}
    return {
        n: nome
        for n, nome in (
            await session.execute(
                select(EstoqueTransferencia.numero, EstoqueTransferencia.criado_por_nome).where(
                    EstoqueTransferencia.numero.in_(sorted(numeros))
                )
            )
        ).all()
        if nome
    }


# M-1017 (Prévia 178, 17/12/2026): a plataforma e o número do pedido nela, nas Saídas. Os números
# do Bling vão em pedaços deste tamanho (um produto com muitas vendas no período).
PEDACO_PEDIDOS = 500


def _txt_ou_none(valor: Any) -> str | None:
    texto = str(valor).strip() if valor is not None else ""
    return texto or None


async def _plataformas_dos_pedidos(
    session: AsyncSession, numeros: Iterable[str]
) -> dict[str, tuple[str | None, str | None]]:
    """M-1017: {nº do Bling: (canal, número do pedido na plataforma)}, uma leitura por pedaço de
    números (nunca uma por linha). O número é o `numeroloja` do Bling, o mesmo que o espelho do ERP
    copia como store_number (erp_local/bling_mirror.py) e que a coluna Número da Pedidos mostra; a
    linha de maior bling_id de cada número (bling_orders tem uma linha por item), fora as
    excluídas. A loja é a do pedido; sem ela, a de mesmo id no Bling (como
    devolucao_financeiro.lojas_dos_pedidos). Sem loja e número "PO-…": Temu (a regra de
    erp_local/store_sales._copy_channel). Número vazio ou igual ao do Bling: None. Número que não
    está em bling_orders fica fora do mapa."""
    pedidos = sorted({n for n in numeros if n})
    if not pedidos:
        return {}
    linhas: dict[str, Any] = {}
    for i in range(0, len(pedidos), PEDACO_PEDIDOS):
        for r in (
            await session.execute(
                select(
                    BlingOrder.numero,
                    BlingOrder.numeroloja,
                    BlingOrder.store_id,
                    BlingOrder.loja,
                    BlingOrder.bling_id,
                ).where(
                    BlingOrder.numero.in_(pedidos[i : i + PEDACO_PEDIDOS]),
                    BlingOrder.situacao.is_distinct_from("excluido"),
                )
            )
        ).all():
            antes = linhas.get(r.numero)
            if antes is None or (r.bling_id or -1) > (antes.bling_id or -1):
                linhas[r.numero] = r
    if not linhas:
        return {}
    lojas = (await session.execute(select(Store.id, Store.bling_store_id, Store.marketplace))).all()
    por_id = {x.id: x.marketplace for x in lojas}
    por_codigo: dict[str, Any] = {}
    for x in lojas:
        if x.bling_store_id is not None:
            por_codigo.setdefault(str(x.bling_store_id), x.marketplace)
    out: dict[str, tuple[str | None, str | None]] = {}
    for numero, r in linhas.items():
        numero_loja = _txt_ou_none(r.numeroloja)
        if numero_loja == numero:
            numero_loja = None
        if r.store_id is not None and r.store_id in por_id:
            marketplace = por_id[r.store_id]
        else:
            marketplace = por_codigo.get(_txt_ou_none(r.loja) or "")
        canal = _txt_ou_none(getattr(marketplace, "value", marketplace))
        if canal is None and numero_loja and numero_loja.startswith("PO-"):
            canal = "temu"
        out[numero] = (canal.lower() if canal else None, numero_loja)
    return out


async def _plataformas_ou_vazio(
    session: AsyncSession, numeros: Iterable[str]
) -> dict[str, tuple[str | None, str | None]]:
    """_plataformas_dos_pedidos num savepoint: se a leitura falhar, {} (o quadro mostra o "V" de
    hoje) e a sessão continua usável. O quadro nunca cai por isso."""
    try:
        async with session.begin_nested():
            return await _plataformas_dos_pedidos(session, numeros)
    except SQLAlchemyError as e:
        logger.warning("estoque_movimentacao.plataformas_falhou", erro=type(e).__name__)
        return {}


async def lancamentos(
    session: AsyncSession, user: User, sku: str, de: date, ate: date, sinal: int
) -> list[dict]:
    """As entradas (sinal 1) ou as saídas (-1) de um produto no período, mais nova primeiro:
    [{data_hora, quem, quantidade, observacao}] (+ pedido, canal e numero_loja nas saídas; os dois
    últimos só na saída de venda achada, M-1017). Levanta ForaDaListaError."""
    tags = tags_do_usuario(user)
    codigo = await _produto_da_lista(session, tags, sku)
    if not await _no_centro(session, user, [codigo], lambda c: c):
        raise ForaDaListaError  # M-982: de outro centro de custo, como fora da lista
    dados = await ler_erp(
        ROTA_LANCAMENTOS, {"sku": codigo, "de": de.isoformat(), "ate": ate.isoformat()}
    )
    postados = dados.get("lancamentos")
    if not isinstance(postados, list):
        raise ErpForaError
    if dados.get("tipo") == "service":
        raise ForaDaListaError

    linhas: list[dict] = []
    vendas: dict[str, dict] = {}
    transferencias: list[tuple[dict, int]] = []
    for lanc in postados:
        if not isinstance(lanc, dict):
            raise ErpForaError
        fisico = _dec(lanc.get("fisico"))
        criado = _momento(lanc.get("criado_em"))
        if criado is None:
            raise ErpForaError
        if (fisico > 0) != (sinal > 0):
            continue
        total, usado = abs(fisico), Decimal(0)
        for v in lanc.get("vinculos") or []:
            if not isinstance(v, dict):
                raise ErpForaError
            origem = v.get("origem")
            if origem not in (VENDA, TRANSFERENCIA, *MANUAIS):
                continue  # o que não se sabe explicar fica no "Ajuste automático"
            qtd = _dec(v.get("quantidade"))
            usado += qtd
            hora = _momento(v.get("hora")) or criado
            if origem == VENDA:
                pedido = str(v.get("numero") or "")
                venda = vendas.setdefault(
                    pedido, {"momento": hora, "quantidade": Decimal(0), "pedido": pedido}
                )
                venda["quantidade"] += qtd
                venda["momento"] = max(venda["momento"], hora)
                # M-1017: o pedido próprio do ERP, quando um dia trouxer a plataforma no vínculo
                # (canal E número nela), vale por ela mesma; hoje não traz e os dois vêm de
                # bling_orders. Só um deles: como se não tivesse (bling_orders completa).
                canal_v, loja_v = _txt_ou_none(v.get("canal")), _txt_ou_none(v.get("numero_loja"))
                if canal_v and loja_v and "numero_loja" not in venda:
                    venda["canal"] = canal_v.lower()
                    venda["numero_loja"] = loja_v
                continue
            linha = {
                "momento": hora,
                "quem": (v.get("quem") or "").strip() or None,
                "quantidade": qtd,
                "observacao": (v.get("observacao") or "").strip() or None,
            }
            linhas.append(linha)
            numero = str(v.get("numero") or "")
            if origem == TRANSFERENCIA and numero[1:].isdigit():
                transferencias.append((linha, int(numero[1:])))
        resto = total - usado
        if resto > 0:
            linhas.append(
                {"momento": criado, "quem": None, "quantidade": resto, "observacao": AJUSTE}
            )

    # Transferência ligada (M-245): o nome de quem a lançou (T12: da transferência 12).
    nomes = await _nomes_das_transferencias(session, {n for _, n in transferencias})
    for linha, numero in transferencias:
        linha["quem"] = nomes.get(numero)
    # M-953: o ERP guarda quem lançou pelo e-mail (X-ERP-Actor); a tela mostra o nome.
    das_pessoas = await nomes_por_chave(session, (linha["quem"] for linha in linhas))
    for linha in linhas:
        linha["quem"] = traduzir(linha["quem"], das_pessoas)

    # M-1017: a plataforma e o número nela, numa leitura só para as vendas do quadro.
    plataformas = (
        await _plataformas_ou_vazio(
            session, (p for p, venda in vendas.items() if "numero_loja" not in venda)
        )
        if sinal < 0
        else {}
    )
    for pedido, venda in vendas.items():
        canal, numero_loja = (
            (venda["canal"], venda["numero_loja"])
            if "numero_loja" in venda
            else plataformas.get(pedido, (None, None))
        )
        linhas.append(
            {
                "momento": venda["momento"],
                "quem": None,
                "quantidade": venda["quantidade"],
                "observacao": None,
                "pedido": venda["pedido"] or None,
                "canal": canal,
                "numero_loja": numero_loja,
            }
        )
    linhas.sort(key=lambda linha: linha["momento"], reverse=True)
    out = []
    for linha in linhas:
        item = {
            "data_hora": _iso(linha["momento"]),
            "quem": linha["quem"],
            "quantidade": _num(linha["quantidade"]),
            "observacao": linha["observacao"],
        }
        if sinal < 0:
            item["pedido"] = linha.get("pedido")
            item["canal"] = linha.get("canal")
            item["numero_loja"] = linha.get("numero_loja")
        out.append(item)
    return out


def admin(user: User) -> bool:
    return user.role == UserRole.ADMIN
