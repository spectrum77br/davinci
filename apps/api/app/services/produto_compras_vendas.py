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
  também nasce assim, então todo jeito de criar produto (Incluir, Copiar produto, o cadastro do
  ERP, o código que aparece na leitura do estoque) já nasce com Vendas Sim e Compras Não, sem
  passo a mais.
* KIT = código com "+" OU número que é Composto no cadastro (`products.formato` 'E' num código do
  número que não está excluído; se todos estão excluídos, qualquer um). Compras não liga no kit
  (MSG_COMPRAS_SO_SIMPLES, o mesmo jeito da Prioridade da M-292); desligar sempre pode.
* A Garantia (meses) e a Categoria de venda do produto só passam a valer DEPOIS da carga da M-525
  gravada (`carga_vendas_gravada`: a linha `CARGA_VENDAS_M525` em `produto_regras_cargas`, que a
  carga grava e o --desfazer tira na mesma transação dos dados). Antes, ou com a carga desfeita,
  as duas são lidas da linha da Tabela de Preços, como hoje. Foi o jeito mais simples e seguro de
  saber: uma consulta de uma linha por pedido, sem chave no .env para esquecer, e "gravada" nunca
  fica diferente do que está gravado.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models.produto_regras import (
    CARGA_VENDAS_M525,
    GARANTIA_MESES_MAX,
    ProdutoRegraCarga,
)

MSG_COMPRAS_SO_SIMPLES = "Compras só vale para produto Simples."
MSG_GARANTIA = f"Garantia (meses): um número inteiro de 0 a {GARANTIA_MESES_MAX}."
MSG_GARANTIA_ANTES_DA_CARGA = (
    "A Garantia ainda vem da linha da tela Vendas. Ela passa a ser digitada no produto depois "
    "da carga inicial do interruptor Vendas."
)
MSG_INTERRUPTOR = "{nome}: mande Sim (true) ou Não (false)."


class CompraVendaRecusadaError(Exception):
    """O PUT do cadastro não grava (a rota devolve 400 no formato `_erro`)."""

    def __init__(self, code: str, mensagem: str):
        super().__init__(mensagem)
        self.code = code
        self.mensagem = mensagem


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


async def kits(session: AsyncSession, bases: Iterable[str]) -> set[str]:
    """As chaves (sku_base) que são kit: com "+", ou Compostas no cadastro. UMA consulta para a
    lista inteira (os ~3 mil códigos de `products`)."""
    todas = sorted({b for b in bases if b})
    saida = {b for b in todas if "+" in b}
    resto = [b for b in todas if "+" not in b]
    if resto:
        schema = get_settings().database_schema
        saida |= {
            r[0] for r in (await session.execute(text(_kits_sql(schema)), {"bases": resto})).all()
        }
    return saida


async def eh_kit(session: AsyncSession, base: str) -> bool:
    return base in await kits(session, [base])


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
