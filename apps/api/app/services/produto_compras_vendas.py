"""Produtos 2: os interruptores Compras e Vendas e a Garantia do produto (M-518, M-525, M-530 —
06/12/2026).

Pedidos do dono (05/12/2026): "coloque uma flag com o nome de compras [...] Essa flag serve apenas
para produtos de composição simples" (M-518); "coloque uma flag com o nome de vendas [...] vai ter
que aparecer os produtos com composição" e a Garantia e a Categoria de venda digitadas no produto
(M-525); "Produto novo já nasce na tabela de vendas" (M-530, 06/12/2026).

REGRAS:
* Os dois interruptores ficam em `produto_regras` (chave sku_base): todas as tags do número ligam e
  desligam juntas (b113.20.ci e b113.20.sp são o mesmo b113.20); o kit tem a chave dele
  (b113.16.20.24, dg019+a020) e não herda do número simples.
* Produto sem linha em `produto_regras` = os padrões: Compras Não, Vendas Sim (M-530). A coluna
  também nasce assim, então todo NÚMERO novo (Incluir, o cadastro do ERP, o código que aparece na
  leitura do estoque) já nasce com Vendas Sim e Compras Não, sem passo a mais.
* M-530, revisão (06/12/2026): o Copiar produto NÃO cria número novo — a cópia é a mesma numeração
  com outra tag (services/produto_copiar.codigo_novo: b113.20.ci + .pi = b113.20.pi, chave
  b113.20).
  Ela lê o registro do número e herda o Vendas dele: com o original desligado à mão, a cópia
  nasce Não. A M-530 (item 1) pede a cópia em Sim mesmo com o original em Não, o que bate de
  frente com "todas as tags do número ligam e desligam juntas" (M-518/M-525, item 1): fica a
  regra do número até o dono decidir.
* KIT = código com "+" OU número que é Composto no cadastro (`products.formato` 'E' num código do
  número que não está excluído; se todos estão excluídos, qualquer um) OU número que é kit no
  Produtos 2 (o ERP; revisão de 06/12/2026: o kit de malas criado lá depois de 03/12/2026, como o
  b026.12.24, não está em `products`). O ERP responde pela rede interna (GET
  /api/erp-local/catalog/tipos, só leitura, `tipos_do_erp`), com a mesma regra dos excluídos.
  Compras não liga no kit (MSG_COMPRAS_SO_SIMPLES, o mesmo jeito da Prioridade da M-292); desligar
  sempre pode. Para LIGAR, o ERP tem de responder: sem resposta, 409 (MSG_COMPRAS_SEM_ERP), nada
  gravado. Para mostrar (`compras_kit` do GET e da lista), ERP sem resposta = só o cadastro.
* A Garantia (meses) e a Categoria de venda do produto só passam a valer DEPOIS da carga da M-525
  gravada (`carga_vendas_gravada`: a linha `CARGA_VENDAS_M525` em `produto_regras_cargas`, que a
  carga grava e o --desfazer tira na mesma transação dos dados). Antes, ou com a carga desfeita,
  as duas são lidas da linha da Tabela de Preços, como hoje. Foi o jeito mais simples e seguro de
  saber: uma consulta de uma linha por pedido, sem chave no .env para esquecer, e "gravada" nunca
  fica diferente do que está gravado.
"""

from __future__ import annotations

import time
from collections.abc import Iterable
from typing import Any

import httpx
import structlog
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models.produto_regras import (
    CARGA_VENDAS_M525,
    GARANTIA_MESES_MAX,
    ProdutoRegraCarga,
)
from app.services.sku_tag_envio import tags_de_envio

logger = structlog.get_logger()

MSG_COMPRAS_SO_SIMPLES = "Compras só vale para produto Simples."
MSG_COMPRAS_SEM_ERP = (
    "Não deu para conferir no Produtos 2 se o produto é kit. Nada foi gravado. Tente de novo daqui "
    "a pouco."
)
MSG_GARANTIA = f"Garantia (meses): um número inteiro de 0 a {GARANTIA_MESES_MAX}."
MSG_GARANTIA_ANTES_DA_CARGA = (
    "A Garantia ainda vem da linha da tela Vendas. Ela passa a ser digitada no produto depois "
    "da carga inicial do interruptor Vendas."
)
MSG_INTERRUPTOR = "{nome}: mande Sim (true) ou Não (false)."
# Revisão M-518 (06/12/2026): a pergunta ao ERP pela rede interna (davinci_net,
# `settings.erp_interno_url`), como services/produto_cadastros: a API se apresenta como pessoa comum
# (papel "user"), que só lê. Cabeçalho HTTP: só ASCII. Para mostrar, pouca espera (a ficha e a lista
# não ficam presas num ERP lento); para ligar Compras, a de sempre.
ROTA_TIPOS_ERP = "/api/erp-local/catalog/tipos"
ATOR_ERP = "davinci-api/compras-kit"
TIMEOUT_LEITURA = 3.0
# Para MOSTRAR (lista do Produtos 2, Pedidos 2, tela Compras), a resposta certa do ERP vale 60 s:
# a lista pede em pedaços e cada pedaço perguntaria de novo. Para LIGAR Compras, sempre pergunta.
CACHE_LEITURA_SEGUNDOS = 60.0
_cache_leitura: dict[str, Any] = {"em": 0.0, "produtos": None}
TIMEOUT_GRAVAR = 8.0


class CompraVendaRecusadaError(Exception):
    """O PUT do cadastro não grava (a rota devolve `status`, 400 por padrão, no formato `_erro`)."""

    def __init__(self, code: str, mensagem: str, status: int = 400):
        super().__init__(mensagem)
        self.code = code
        self.mensagem = mensagem
        self.status = status


async def carga_vendas_gravada(session: AsyncSession) -> bool:
    """Se a carga da M-525 está gravada (a Garantia e a Categoria de venda já são as do produto)."""
    return (
        await session.execute(
            select(ProdutoRegraCarga.nome).where(ProdutoRegraCarga.nome == CARGA_VENDAS_M525)
        )
    ).first() is not None


def _kits_sql(schema: str) -> str:
    # Lazy: o services/produto_regras importa este módulo.
    from app.services.produto_regras import sku_base_sql

    return (
        "SELECT x.b FROM ("  # noqa: S608 — só o schema das settings; as chaves vão como parâmetro
        f" SELECT {sku_base_sql('p.sku', schema)} AS b,"
        " upper(btrim(coalesce(p.formato, ''))) AS f,"
        " upper(btrim(coalesce(p.situacao, ''))) AS s"
        f' FROM "{schema}".products p) x'
        " WHERE x.b = ANY(:bases)"
        " GROUP BY x.b"
        " HAVING bool_or(x.f = 'E' AND x.s <> 'E')"
        " OR (NOT bool_or(x.s <> 'E') AND bool_or(x.f = 'E'))"
    )


async def _kits_do_cadastro(session: AsyncSession, todas: list[str]) -> set[str]:
    """As chaves com "+" e as Compostas no cadastro do DaVinci (`products`): UMA consulta."""
    saida = {b for b in todas if "+" in b}
    resto = [b for b in todas if "+" not in b]
    if resto:
        schema = get_settings().database_schema
        saida |= {
            r[0] for r in (await session.execute(text(_kits_sql(schema)), {"bases": resto})).all()
        }
    return saida


async def tipos_do_erp(timeout: float) -> list[dict] | None:
    """Revisão M-518 (06/12/2026): [{"sku", "kit", "excluido"}] de cada código sem "+" do Produtos 2
    (app/erp_local/produtos_numeros_m518.tipos), ou None sem resposta certa do ERP (fora do ar,
    outro status, resposta sem a lista: o ERP de antes do deploy dele)."""
    url = get_settings().erp_interno_url.rstrip("/") + ROTA_TIPOS_ERP
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            r = await client.get(url, headers={"X-ERP-Actor": ATOR_ERP, "X-ERP-Role": "user"})
        if r.status_code != 200:
            logger.warning("produto_compras_vendas.erp_resposta", status=r.status_code)
            return None
        dados = r.json()
    except (httpx.HTTPError, ValueError) as e:
        logger.warning("produto_compras_vendas.erp_fora", erro=type(e).__name__)
        return None
    produtos = dados.get("produtos") if isinstance(dados, dict) else None
    if not isinstance(produtos, list):
        return None
    return [
        {"sku": p["sku"], "kit": p.get("kit") is True, "excluido": p.get("excluido") is True}
        for p in produtos
        if isinstance(p, dict) and isinstance(p.get("sku"), str)
    ]


def limpar_cache_leitura() -> None:
    _cache_leitura.update(em=0.0, produtos=None)


async def _tipos(timeout: float, *, guardado: bool) -> list[dict] | None:
    agora = time.monotonic()
    if (
        guardado
        and _cache_leitura["produtos"] is not None
        and agora - _cache_leitura["em"] < CACHE_LEITURA_SEGUNDOS
    ):
        return _cache_leitura["produtos"]
    produtos = await tipos_do_erp(timeout)
    if produtos is not None:
        _cache_leitura.update(em=agora, produtos=produtos)
    return produtos


async def kits_do_erp(
    session: AsyncSession, timeout: float, *, guardado: bool = False
) -> set[str] | None:
    """Os números (sku_base, com as tags de Cadastros daqui) que são kit no Produtos 2, com a regra
    do cadastro: kit num código não excluído; se todos os códigos do número estão excluídos, kit
    em qualquer um. None = o ERP não respondeu. `guardado`: aceita a resposta dos últimos 60 s
    (só para mostrar)."""
    from app.services.produto_regras import sku_base  # lazy: produto_regras importa este módulo

    produtos = await _tipos(timeout, guardado=guardado)
    if produtos is None:
        return None
    tags = await tags_de_envio(session)
    # número → [kit não excluído, algum não excluído, algum kit]
    por_numero: dict[str, list[bool]] = {}
    for p in produtos:
        base = sku_base(p["sku"], tags)
        if not base:
            continue
        ativo = not p["excluido"]
        marca = por_numero.setdefault(base, [False, False, False])
        marca[0] = marca[0] or (p["kit"] and ativo)
        marca[1] = marca[1] or ativo
        marca[2] = marca[2] or p["kit"]
    return {
        b
        for b, (kit_ativo, algum_ativo, algum_kit) in por_numero.items()
        if kit_ativo or (not algum_ativo and algum_kit)
    }


async def kits(
    session: AsyncSession, bases: Iterable[str], *, timeout: float = TIMEOUT_LEITURA
) -> set[str]:
    """As chaves (sku_base) que são kit: com "+", Compostas no cadastro (UMA consulta para a lista
    inteira, os ~3 mil códigos de `products`) ou kit no Produtos 2 (UMA pergunta ao ERP, só se
    sobrar chave). Para mostrar: ERP sem resposta = só o cadastro daqui."""
    todas = sorted({b for b in bases if b})
    saida = await _kits_do_cadastro(session, todas)
    resto = {b for b in todas if b not in saida}
    if resto:
        do_erp = await kits_do_erp(session, timeout, guardado=True)
        if do_erp:
            saida |= resto & do_erp
    return saida


async def eh_kit(session: AsyncSession, base: str) -> bool:
    return base in await kits(session, [base])


async def conferir_ligar_compras(session: AsyncSession, base: str) -> None:
    """O PUT que LIGA Compras: kit (aqui ou no Produtos 2) é 400 `compras_so_simples`; o ERP sem
    resposta é 409 `compras_sem_conferir` (não liga sem conferir). Levanta
    CompraVendaRecusadaError."""
    if base in await _kits_do_cadastro(session, [base]):
        raise CompraVendaRecusadaError("compras_so_simples", MSG_COMPRAS_SO_SIMPLES)
    do_erp = await kits_do_erp(session, TIMEOUT_GRAVAR)
    if do_erp is None:
        raise CompraVendaRecusadaError("compras_sem_conferir", MSG_COMPRAS_SEM_ERP, 409)
    if base in do_erp:
        raise CompraVendaRecusadaError("compras_so_simples", MSG_COMPRAS_SO_SIMPLES)


def interruptor(v: Any, nome: str) -> bool:
    """O valor de um interruptor no PUT: só true ou false (nada de "sim", 1 ou vazio)."""
    if not isinstance(v, bool):
        raise CompraVendaRecusadaError(
            f"{nome.lower()}_invalido", MSG_INTERRUPTOR.format(nome=nome)
        )
    return v


def garantia(v: Any) -> int | None:
    """A Garantia (meses) digitada: inteiro de 0 a 120 (o texto "12" também); vazio apaga."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if isinstance(v, bool):
        raise CompraVendaRecusadaError("garantia_invalida", MSG_GARANTIA)
    if isinstance(v, str):
        t = v.strip()
        if not t.isdigit():
            raise CompraVendaRecusadaError("garantia_invalida", MSG_GARANTIA)
        v = int(t)
    if isinstance(v, float):
        if not v.is_integer():
            raise CompraVendaRecusadaError("garantia_invalida", MSG_GARANTIA)
        v = int(v)
    if not isinstance(v, int) or not 0 <= v <= GARANTIA_MESES_MAX:
        raise CompraVendaRecusadaError("garantia_invalida", MSG_GARANTIA)
    return v
