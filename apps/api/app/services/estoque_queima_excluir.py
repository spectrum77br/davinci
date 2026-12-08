"""M-636 (08/12/2026) — Estoque › Produtos: o avulso e o salvado (categoria de venda que não obedece
à margem mínima) que zerou é excluído sozinho, como na lixeira; se a peça voltar, volta sozinho.

Pedido do dono (07/12/2026, Prévia 117 aprovada): "Todo produto que não obedece à margem mínima
deverá ser excluído da tabela de vendas e da tabela de estoque quando estiver zerado." A Vendas já
faz (a queima, M-549, services/vendas_queima). Esta rodada faz o Estoque › Produtos.

A RODADA (`rodar`, no ciclo de 5 min do worker — `vendas_linhas_ciclo` —, logo DEPOIS da queima e
antes do acerto das linhas; só roda se a queima rodou inteira nesta volta):
  1. Chaves: `vendas_queima_estoque` E `estoque_queima_excluir` ligadas (as duas nascem ligadas;
     ESTOQUE_QUEIMA_EXCLUIR=false no .env desliga só esta). Desligada: não lê nem grava nada.
  2. Lê o estado do ERP (GET /api/erp-local/state: todos os produtos, inclusive os excluídos, com o
     saldo por depósito, a situação, a versão e as peças dos kits). Sem resposta, ou resposta que
     não dá para ler: nada.
  3. Leitura completa: o estado com menos de 95% dos produtos (todas as situações) da rodada
     anterior não exclui nem restaura (o número fica na memória do worker, `MEMORIA`; sem número
     anterior — o worker acabou de subir — a rodada só guarda a contagem).
  4. EXCLUI (`product.delete`, o da lixeira: só marca "deleted" no cadastro do ERP; um código por
     comando) o NÚMERO cujos códigos Simples cumprem TUDO:
       a) Vendas = Não desde antes desta rodada (registro em produto_regras; o que a queima
          desligou nesta volta espera a próxima);
       b) Físico 0 e Reservado 0 em todos os depósitos e em todos os códigos do número (todas as
          tags, também os já excluídos); saldo desconhecido ("—"): não sai;
       c) Situação Ativo ou Inativo (o que já está excluído fica como está);
       d) categoria de venda preenchida, a MESMA na linha da Vendas (mesmo desativada) e na que o
          Estoque › Produtos mostra (`produto_regras.lista`, M-143), e que não obedece à margem
          mínima. Vazia, sem linha ou diferentes: não sai e vai para `pulados`;
       e) não é peça de kit não excluído; sem quantidade em lote aberto da Compras; nenhum anúncio
          vinculado com estoque > 0 (o mesmo plano da M-616);
       f) o código que o ERP recusou só é tentado de novo quando a versão dele mudar.
     No máximo `LIMITE` (20) códigos por rodada; o número inteiro ou nada; o resto na próxima.
     O ERP confere de novo o estoque, os lotes e os kits (product_actions._remove).
  5. VOLTA SOZINHO: código Simples excluído, com a categoria como no 4d e Físico > 0 em algum
     depósito → `product.restore` e Situação Ativo (`product.batch`, o comando da tela; o restore
     deixa Inativo — se o Ativo falhar, fica Inativo e vai ao log). Não mexe no Vendas: a queima
     religa só o que ela desligou.
  6. Histórico (autor Sistema), por código: "excluído do Estoque por estar zerado" e "voltou ao
     Estoque porque entrou peça".
Nada daqui mexe em produto_regras, preços, linha da Vendas, anúncios nem na origem: depois da
exclusão, o vigia de produtos excluídos (services/produtos_excluidos) faz o que faz em toda
exclusão (cópia, Vendas e vínculos).

`simular=True`: faz as contas e devolve o que a rodada faria, SEM comando, Histórico nem memória (as
chaves e os 95% não são olhados).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import httpx
import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.historico import nomes
from app.historico.sistema import NOME_SISTEMA, VIA_SISTEMA
from app.models import (
    HistoricoEvento,
    ImportLote,
    ImportLoteItem,
    ImportProduct,
    PricingProduct,
    ProdutoRegra,
    Segment,
)
from app.services import produto_regras as pregras
from app.services.importacao_estoque import ler_indice_de_linhas, linha_do_codigo
from app.services.produto_composicao import ordem_natural
from app.services.sku_tag_envio import tags_de_envio

logger = structlog.get_logger()

ROTA_ESTADO = "/api/erp-local/state"
ROTA_COMANDOS = "/api/erp-local/commands"
ATOR_ERP = "sistema"  # só letras simples
TIMEOUT_ERP = 60  # o estado inteiro (uns 3 MB): 3 s em produção
LIMITE = 20
MINIMO_DA_LEITURA = Decimal("0.95")
ACAO_EXCLUIU = "Sistema: excluído do Estoque por estar zerado (M-636)"
ACAO_VOLTOU = "Sistema: voltou ao Estoque porque entrou peça (M-636)"

ATIVO, INATIVO, EXCLUIDO = "active", "inactive", "deleted"
SIMPLES, KIT = "simple", "kit"

# Situação da rodada.
DESLIGADA = "desligada"  # uma das chaves desligada: nada lido nem gravado
QUEIMA_PARADA = "queima_parada"  # a queima não rodou inteira nesta volta: nada
ERP_FORA = "erp_fora"  # o estado do ERP não veio (ou veio ruim): nada
GUARDOU = "guardou"  # a primeira rodada do worker: só guarda a contagem
INCOMPLETA = "leitura_incompleta"  # menos de 95% dos produtos da rodada anterior: nada
EM_DIA = "em_dia"
GRAVOU = "gravou"
SIMULADA = "simulada"

_SP = ZoneInfo("America/Sao_Paulo")
# Os testes ligam aqui o próprio app do ERP; em produção, a rede.
_TRANSPORTE_ERP: httpx.AsyncBaseTransport | None = None


class EstadoErpError(Exception):
    """O estado do ERP não pôde ser lido inteiro."""


@dataclass
class Memoria:
    """O que fica de uma rodada para a outra, no processo do worker (sem tabela)."""

    contagem: int | None = None
    # {código: versão com que o ERP recusou}: só tenta de novo quando a versão mudar.
    recusados: dict[str, int] = field(default_factory=dict)


MEMORIA = Memoria()


def ligada() -> bool:
    s = get_settings()
    return bool(s.vendas_queima_estoque) and bool(s.estoque_queima_excluir)


# --------------------------------------------------------------- o estado do ERP (PURO)


@dataclass(frozen=True)
class ProdutoEstado:
    """Um produto do estado do ERP. `saldos` = (depósito, Físico, Reservado); None = o ERP não
    sabe ("—"). `pecas` = os códigos que o compõem (kit, ou Simples com composição)."""

    sku: str
    tipo: str
    situacao: str
    versao: int | None
    saldos: tuple[tuple[str, Decimal | None, Decimal | None], ...] = ()
    pecas: tuple[str, ...] = ()
    categoria: str | None = None

    @property
    def chave(self) -> str:
        return self.sku.strip().lower()

    @property
    def zerado(self) -> bool:
        """Físico 0 e Reservado 0 em todos os depósitos, todos conhecidos."""
        return bool(self.saldos) and all(f == 0 and r == 0 for _, f, r in self.saldos)

    @property
    def com_peca(self) -> bool:
        """Físico > 0 em algum depósito."""
        return any(f is not None and f > 0 for _, f, _r in self.saldos)

    @property
    def saldo_texto(self) -> str:
        if not self.saldos:
            return "sem saldo lido"
        if any(f is None or r is None for _, f, r in self.saldos):
            return "saldo desconhecido"
        fisico = sum((f for _, f, _r in self.saldos), Decimal(0))
        reservado = sum((r for _, _f, r in self.saldos), Decimal(0))
        return f"Físico {_n(fisico)}, Reservado {_n(reservado)}"


def _n(d: Decimal) -> str:
    return str(int(d)) if d == d.to_integral_value() else format(d.normalize(), "f")


def _dec(v: object) -> Decimal | None:
    if v is None:
        return None
    try:
        d = Decimal(str(v))
    except (InvalidOperation, TypeError, ValueError):
        raise EstadoErpError(f"O ERP mandou um saldo que não é número: {v!r}.") from None
    if not d.is_finite():
        raise EstadoErpError(f"O ERP mandou um saldo que não é número: {v!r}.")
    return d


def ler_estado(dados: object) -> list[ProdutoEstado]:
    """A resposta do GET /api/erp-local/state → os produtos. PURA. O que não dá para ler:
    `EstadoErpError` (a rodada não decide nada com um estado pela metade)."""
    if not isinstance(dados, dict) or not isinstance(dados.get("products"), list):
        raise EstadoErpError("O ERP respondeu o estado sem a lista de produtos.")
    nomes_cat: dict[str, str] = {}
    for c in dados.get("categories") or []:
        if isinstance(c, dict) and c.get("id"):
            nomes_cat[str(c["id"])] = str(c.get("name") or "")
    out: list[ProdutoEstado] = []
    for p in dados["products"]:
        if not isinstance(p, dict) or not isinstance(p.get("sku"), str) or not p["sku"].strip():
            raise EstadoErpError("O ERP respondeu um produto sem código.")
        detalhes = p.get("details") if isinstance(p.get("details"), dict) else {}
        versao = detalhes.get("version")
        saldos = []
        for b in p.get("balances") or []:
            if not isinstance(b, dict):
                raise EstadoErpError("O ERP respondeu um saldo fora do formato.")
            saldos.append(
                (str(b.get("depot") or ""), _dec(b.get("physical")), _dec(b.get("reserved")))
            )
        pecas = [c for c in (p.get("components") or []) if isinstance(c, dict)]
        estrutura = p.get("structure") if isinstance(p.get("structure"), dict) else {}
        pecas += [c for c in (estrutura.get("components") or []) if isinstance(c, dict)]
        categoria = p.get("category") if isinstance(p.get("category"), dict) else {}
        out.append(
            ProdutoEstado(
                sku=p["sku"].strip(),
                tipo=str(p.get("kind") or ""),
                situacao=str(detalhes.get("status") or ""),
                versao=versao if isinstance(versao, int) and not isinstance(versao, bool) else None,
                saldos=tuple(saldos),
                pecas=tuple(str(c.get("sku") or "").strip().lower() for c in pecas if c.get("sku")),
                categoria=nomes_cat.get(str(categoria.get("id") or "")) or None,
            )
        )
    return out


def pecas_de_kit_vivo(produtos: Iterable[ProdutoEstado]) -> dict[str, str]:
    """{código que é peça: o kit (não excluído) que o usa}. PURA."""
    out: dict[str, str] = {}
    for p in produtos:
        if p.situacao == EXCLUIDO:
            continue
        for peca in p.pecas:
            out.setdefault(peca, p.sku)
    return out


# --------------------------------------------------------------- a regra (PURA)


@dataclass(frozen=True)
class Categoria:
    """A categoria de venda de um código: a da linha da Vendas e a que o Estoque › Produtos mostra
    (ids de `segments`; None = vazia ou sem linha)."""

    linha: UUID | None = None
    mostrada: UUID | None = None


@dataclass(frozen=True)
class Leituras:
    """O que a regra lê no DaVinci. `vendas` = {número: Vendas Sim/Não} (só quem tem registro em
    produto_regras); `obedece`/`nome` = de cada categoria de venda; `categorias` = por código (como
    veio do ERP); `em_lote` = os números com quantidade em lote aberto; `com_anuncio` = os códigos
    (minúsculos) com anúncio vinculado com estoque > 0; `acabou_de_desligar` = os números que a
    queima desligou nesta volta."""

    vendas: Mapping[str, bool] = field(default_factory=dict)
    obedece: Mapping[UUID, bool] = field(default_factory=dict)
    nome: Mapping[UUID, str] = field(default_factory=dict)
    categorias: Mapping[str, Categoria] = field(default_factory=dict)
    em_lote: frozenset[str] = frozenset()
    com_anuncio: frozenset[str] = frozenset()
    acabou_de_desligar: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Saida:
    """Um número que sai: os códigos (código, versão) a excluir, em ordem natural."""

    numero: str
    codigos: tuple[tuple[str, int], ...]


@dataclass
class Plano:
    excluir: list[Saida] = field(default_factory=list)
    restaurar: list[tuple[str, int]] = field(default_factory=list)
    pulados: list[str] = field(default_factory=list)

    @property
    def codigos(self) -> list[tuple[str, int]]:
        return [c for s in self.excluir for c in s.codigos]


def por_numero(
    produtos: Iterable[ProdutoEstado], tags: Sequence[str]
) -> dict[str, list[ProdutoEstado]]:
    """Os códigos SIMPLES de cada número (todas as situações). PURA."""
    grupos: dict[str, list[ProdutoEstado]] = defaultdict(list)
    for p in produtos:
        if p.tipo != SIMPLES:
            continue
        base = pregras.base_valida(p.sku, tags)
        if base:
            grupos[base].append(p)
    for codigos in grupos.values():
        codigos.sort(key=lambda p: ordem_natural(p.sku))
    return grupos


def zerados(grupos: Mapping[str, Sequence[ProdutoEstado]]) -> list[str]:
    """Os números com algum código Ativo ou Inativo e TODOS os códigos (também os excluídos) com
    Físico 0 e Reservado 0 conhecidos, em situação conhecida. PURA."""
    out = []
    for numero, codigos in grupos.items():
        if not any(p.situacao in (ATIVO, INATIVO) for p in codigos):
            continue
        if all(p.zerado and p.situacao in (ATIVO, INATIVO, EXCLUIDO) for p in codigos):
            out.append(numero)
    return sorted(out, key=ordem_natural)


def com_peca_excluidos(produtos: Iterable[ProdutoEstado]) -> list[ProdutoEstado]:
    """Os códigos Simples excluídos com Físico > 0 em algum depósito. PURA."""
    achados = [p for p in produtos if p.tipo == SIMPLES and p.situacao == EXCLUIDO and p.com_peca]
    return sorted(achados, key=lambda p: ordem_natural(p.sku))


def _categoria(p: ProdutoEstado, lt: Leituras) -> tuple[bool, str]:
    """(a categoria do código cumpre a regra, o porquê quando não cumpre)."""
    c = lt.categorias.get(p.sku) or Categoria()
    if c.linha is None and c.mostrada is None:
        return False, "sem categoria de venda"
    if c.linha is None:
        return False, "sem categoria de venda na linha da Vendas"
    if c.mostrada is None:
        return False, "sem categoria de venda no Estoque › Produtos"
    if c.linha != c.mostrada:
        nomes_ = f"{lt.nome.get(c.linha) or '?'} × {lt.nome.get(c.mostrada) or '?'}"
        return False, f"categorias de venda diferentes ({nomes_})"
    if lt.obedece.get(c.linha) is not False:
        return False, ""  # obedece à margem mínima: fora da regra, sem aviso
    return True, ""


def planejar(
    produtos: Sequence[ProdutoEstado],
    tags: Sequence[str],
    lt: Leituras,
    *,
    recusados: Mapping[str, int] | None = None,
    limite: int = LIMITE,
) -> Plano:
    """A regra sobre o estado do ERP e as leituras do DaVinci. PURA."""
    recusados = recusados or {}
    plano = Plano()
    grupos = por_numero(produtos, tags)
    pecas = pecas_de_kit_vivo(produtos)
    cabem = limite
    for numero in zerados(grupos):
        if lt.vendas.get(numero) is not False:
            continue  # Vendas = Sim, ou sem registro: fora da regra
        codigos = grupos[numero]
        vivos = [p for p in codigos if p.situacao in (ATIVO, INATIVO)]
        motivo = ""
        fora = False
        for p in vivos:
            ok, porque = _categoria(p, lt)
            if not ok:
                motivo, fora = (f"{p.sku}: {porque}" if porque else ""), not porque
                break
        if fora:
            continue
        if not motivo and numero in lt.acabou_de_desligar:
            motivo = "o Vendas foi desligado nesta rodada (sai na próxima)"
        if not motivo:
            for p in vivos:
                if p.versao is None:
                    motivo = f"{p.sku}: sem a versão do cadastro"
                elif p.chave in pecas:
                    motivo = f"{p.sku} é peça de {pecas[p.chave]}"
                elif p.chave in lt.com_anuncio:
                    motivo = f"{p.sku} tem anúncio vinculado com estoque"
                elif recusados.get(p.sku) == p.versao:
                    motivo = f"{p.sku}: o ERP recusou (tenta de novo quando o cadastro mudar)"
                if motivo:
                    break
        if not motivo and numero in lt.em_lote:
            motivo = "tem quantidade em lote aberto da Compras"
        if not motivo and len(vivos) > cabem:
            motivo = f"passou de {limite} na rodada (sai na próxima)"
        if motivo:
            plano.pulados.append(f"{numero}: {motivo}")
            continue
        cabem -= len(vivos)
        plano.excluir.append(Saida(numero, tuple((p.sku, p.versao or 0) for p in vivos)))
    for p in com_peca_excluidos(produtos):
        ok, porque = _categoria(p, lt)
        if ok and p.versao is not None:
            plano.restaurar.append((p.sku, p.versao))
        elif porque or ok:
            porque = porque or "sem a versão do cadastro"
            plano.pulados.append(f"{p.sku} (excluído com peça): {porque}")
    return plano


# --------------------------------------------------------------- as leituras do DaVinci


async def _categorias(
    session: AsyncSession, produtos: Sequence[ProdutoEstado], tags: Sequence[str]
) -> dict[str, Categoria]:
    """A categoria de venda de cada código: a da linha da Vendas (a que o ERP acha para o código,
    mesmo desativada) e a que o Estoque › Produtos mostra (`produto_regras.lista`, com a mesma
    ligação do acerto das linhas: origem "produto" = a do cadastro; "linha" = a da linha)."""
    if not produtos:
        return {}
    indice = await ler_indice_de_linhas(session)
    linha_de = {p.sku: linha_do_codigo(indice, p.sku) for p in produtos}
    seg_da_linha = {
        str(i): s
        for i, s in (await session.execute(select(PricingProduct.id, PricingProduct.segment_id)))
    }
    itens = [pregras.ItemLista(p.sku, linha_de[p.sku], p.categoria) for p in produtos]
    dados, _ = await pregras.lista(session, itens, datetime.now(_SP).date())
    bases = sorted({b for p in produtos if (b := pregras.base_valida(p.sku, tags))})
    do_produto: dict[str, UUID | None] = dict(
        (
            await session.execute(
                select(ProdutoRegra.sku_base, ProdutoRegra.categoria_venda_id).where(
                    ProdutoRegra.sku_base.in_(bases)
                )
            )
        ).all()
    )
    out: dict[str, Categoria] = {}
    for p in produtos:
        na_linha = seg_da_linha.get(linha_de[p.sku] or "")
        origem = (dados.get(p.sku) or {}).get("categoria_venda_origem")
        if origem == "produto":
            mostrada = do_produto.get(pregras.base_valida(p.sku, tags) or "")
        elif origem == "linha":
            mostrada = na_linha
        else:
            mostrada = None
        out[p.sku] = Categoria(linha=na_linha, mostrada=mostrada)
    return out


async def _numeros_em_lote_aberto(session: AsyncSession, tags: Sequence[str]) -> frozenset[str]:
    """Os números com quantidade (≠ 0) em algum lote aberto da Compras (sem data de fechamento)."""
    linhas = (
        await session.execute(
            select(func.lower(func.btrim(ImportProduct.sku)))
            .join(ImportLoteItem, ImportLoteItem.product_id == ImportProduct.id)
            .join(ImportLote, ImportLote.id == ImportLoteItem.lote_id)
            .where(ImportLote.fechamento.is_(None), ImportLoteItem.quantidade != 0)
            .distinct()
        )
    ).scalars()
    return frozenset(pregras.sku_base(s, tags) for s in linhas if s)


async def _codigos_com_anuncio(session: AsyncSession, codigos: Sequence[str]) -> frozenset[str]:
    """Os códigos (minúsculos) com anúncio vinculado com estoque > 0: o plano da M-616."""
    from app.services import vinculo_manual

    chaves = sorted({c.strip().lower() for c in codigos if c and c.strip()})
    if not chaves:
        return frozenset()
    plano = await vinculo_manual._plano_por_produtos(session, chaves, set(chaves))
    return frozenset(
        (produto.sku or "").strip().lower()
        for _link, produto, _conta, _outro, linha in plano
        if linha.get("acao") == vinculo_manual.ACAO_P_ZERAR
    )


async def ler_no_davinci(
    session: AsyncSession,
    produtos: Sequence[ProdutoEstado],
    tags: Sequence[str],
    acabou_de_desligar: Iterable[str] = (),
) -> Leituras:
    """As leituras da regra, só para quem pode entrar nela (os números zerados com Vendas = Não e
    os excluídos com peça). Só LEITURA; o número de consultas não cresce com o cadastro."""
    grupos = por_numero(produtos, tags)
    numeros = zerados(grupos)
    vendas: dict[str, bool] = (
        dict(
            (
                await session.execute(
                    select(ProdutoRegra.sku_base, ProdutoRegra.vendas).where(
                        ProdutoRegra.sku_base.in_(numeros)
                    )
                )
            ).all()
        )
        if numeros
        else {}
    )
    candidatos = [
        p
        for numero in numeros
        if vendas.get(numero) is False
        for p in grupos[numero]
        if p.situacao in (ATIVO, INATIVO)
    ]
    voltam = com_peca_excluidos(produtos)
    segmentos = (
        await session.execute(select(Segment.id, Segment.obedece_margem_minima, Segment.name))
    ).all()
    return Leituras(
        vendas=vendas,
        obedece={i: bool(o) for i, o, _ in segmentos},
        nome={i: n for i, _, n in segmentos},
        categorias=await _categorias(session, [*candidatos, *voltam], tags),
        em_lote=await _numeros_em_lote_aberto(session, tags) if candidatos else frozenset(),
        com_anuncio=await _codigos_com_anuncio(session, [p.sku for p in candidatos]),
        acabou_de_desligar=frozenset(acabou_de_desligar),
    )


# --------------------------------------------------------------- o ERP (rede interna)


def _erp() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=get_settings().erp_interno_url,
        timeout=TIMEOUT_ERP,
        transport=_TRANSPORTE_ERP,
        headers={"X-ERP-Local": "1", "X-ERP-Role": "admin", "X-ERP-Actor": ATOR_ERP},
    )


async def ler_estado_do_erp() -> list[ProdutoEstado]:
    """O estado do ERP, numa leitura. `EstadoErpError`: não veio, ou veio o que não dá para usar."""
    try:
        async with _erp() as erp:
            r = await erp.get(ROTA_ESTADO)
        if r.status_code != 200:
            raise EstadoErpError(f"O ERP respondeu {r.status_code} ao estado.")
        dados = r.json()
    except (httpx.HTTPError, ValueError) as e:
        raise EstadoErpError(f"Não consegui ler o estado do ERP ({type(e).__name__}).") from None
    return ler_estado(dados)


@dataclass(frozen=True)
class Recusa:
    codigo: str
    texto: str

    @property
    def passageira(self) -> bool:
        """A cópia dos lotes da Compras no ERP não está em dia (lotes_abertos.AVISO): o ERP recusa
        tudo até o robô ler de novo. Não é do produto: tenta na próxima rodada."""
        return self.codigo == "compras_lotes"


def _recusa(r: httpx.Response) -> Recusa:
    try:
        corpo = r.json() or {}
    except ValueError:
        corpo = {}
    corpo = corpo if isinstance(corpo, dict) else {}
    texto = str(corpo.get("message") or "").strip()[:200] or f"HTTP {r.status_code}"
    return Recusa(str(corpo.get("code") or ""), texto)


async def _comando(erp: httpx.AsyncClient, tipo: str, sku: str, payload: dict) -> Recusa | None:
    """Um comando do ERP. None = feito; Recusa = o ERP recusou. Rede fora ou erro do ERP: levanta
    httpx.HTTPError (a rodada para: nada mais é mandado)."""
    r = await erp.post(
        ROTA_COMANDOS,
        json={
            "operation_key": f"estoque-queima:{tipo}:{sku}:{uuid4().hex}",
            "kind": tipo,
            "payload": payload,
        },
    )
    if r.status_code >= 500:
        r.raise_for_status()
    return _recusa(r) if r.is_error else None


async def _historico(session: AsyncSession, sku: str, numero: str, acao: str) -> None:
    """O evento do Histórico, autor Sistema (o da queima; sem alteração no banco do DaVinci)."""
    rota = f"/api/produto-regras/{numero}"
    session.add(
        HistoricoEvento(
            req_id=uuid4(),
            ator_id=None,
            ator_nome=NOME_SISTEMA,
            via=VIA_SISTEMA,
            metodo="PUT",
            rota=rota,
            caminho=rota,
            tela=nomes.tela_da_api(rota),
            acao=acao,
            status=200,
            n_alteracoes=0,
            itens_texto=sku,
        )
    )
    await session.commit()


# --------------------------------------------------------------- a rodada


@dataclass
class Rodada:
    situacao: str
    produtos: int = 0
    excluidos: list[str] = field(default_factory=list)
    restaurados: list[str] = field(default_factory=list)
    pulados: list[str] = field(default_factory=list)
    recusados: list[str] = field(default_factory=list)
    plano: Plano = field(default_factory=Plano)
    erro: str = ""

    def como_dict(self) -> dict[str, Any]:
        return {
            "situacao": self.situacao,
            "produtos": self.produtos,
            "excluidos": list(self.excluidos),
            "restaurados": list(self.restaurados),
            "pulados": list(self.pulados),
            "recusados": list(self.recusados),
            "erro": self.erro,
        }


async def _excluir(session: AsyncSession, erp: httpx.AsyncClient, saida: Saida, r: Rodada) -> None:
    for sku, versao in saida.codigos:
        recusa = await _comando(
            erp, "product.delete", sku, {"items": [{"sku": sku, "version": versao}]}
        )
        if recusa is not None:
            if not recusa.passageira:
                MEMORIA.recusados[sku] = versao
            r.recusados.append(f"{sku}: {recusa.texto}")
            return  # o resto do número espera
        MEMORIA.recusados.pop(sku, None)
        r.excluidos.append(sku)
        await _historico(session, sku, saida.numero, ACAO_EXCLUIU)


async def _restaurar(
    session: AsyncSession,
    erp: httpx.AsyncClient,
    sku: str,
    versao: int,
    tags: Sequence[str],
    r: Rodada,
) -> None:
    recusa = await _comando(
        erp, "product.restore", sku, {"items": [{"sku": sku, "version": versao}]}
    )
    if recusa is not None:
        r.recusados.append(f"{sku} (voltar): {recusa.texto}")
        return
    r.restaurados.append(sku)
    await _historico(session, sku, pregras.base_valida(sku, tags) or sku, ACAO_VOLTOU)
    # O restore deixa Inativo e sobe a versão: Ativo pelo comando da tela do cadastro.
    recusa = await _comando(
        erp,
        "product.batch",
        sku,
        {"items": [{"sku": sku, "version": versao + 1}], "status": ATIVO},
    )
    if recusa is not None:
        r.recusados.append(f"{sku} (voltou Inativo; o Ativo não entrou): {recusa.texto}")


async def rodar(
    session: AsyncSession,
    *,
    simular: bool = False,
    estado: Sequence[ProdutoEstado] | None = None,
    acabou_de_desligar: Iterable[str] = (),
) -> Rodada:
    """Uma rodada. `estado` = os produtos do ERP (sem ele, pede ao serviço erp);
    `acabou_de_desligar` = os números que a queima desligou nesta volta. Com `simular`, só lê."""
    if not simular and not ligada():
        return Rodada(DESLIGADA)
    try:
        if estado is None:
            estado = await ler_estado_do_erp()
    except EstadoErpError as e:
        return Rodada(ERP_FORA, erro=str(e))
    total = len(estado)
    if not simular:
        anterior = MEMORIA.contagem
        if anterior is None:
            MEMORIA.contagem = total
            return Rodada(GUARDOU, produtos=total)
        if total < anterior * MINIMO_DA_LEITURA:
            return Rodada(
                INCOMPLETA,
                produtos=total,
                erro=f"o estado veio com {total} produtos; a rodada anterior tinha {anterior}",
            )
        MEMORIA.contagem = total
    tags = await tags_de_envio(session)
    leituras = await ler_no_davinci(session, estado, tags, acabou_de_desligar)
    plano = planejar(estado, tags, leituras, recusados={} if simular else MEMORIA.recusados)
    await session.rollback()  # só leitura até aqui
    r = Rodada(SIMULADA if simular else EM_DIA, produtos=total, plano=plano)
    r.pulados = list(plano.pulados)
    if simular or not (plano.excluir or plano.restaurar):
        return r
    try:
        async with _erp() as erp:
            for saida in plano.excluir:
                await _excluir(session, erp, saida, r)
            for sku, versao in plano.restaurar:
                await _restaurar(session, erp, sku, versao, tags, r)
    except httpx.HTTPError as e:
        r.erro = f"o ERP parou de responder no meio da rodada ({type(e).__name__})"
    if r.excluidos or r.restaurados:
        r.situacao = GRAVOU
    return r
