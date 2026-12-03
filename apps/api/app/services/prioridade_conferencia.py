"""M-364 (03/12/2026): a conferência das regras de prioridade por dia e horário — SÓ LEITURA.

O que as regras de cada produto mudariam nos pedidos, para o dono olhar antes de elas valerem. Quem
escreve `prioridade_regras_registro` é o robô da prioridade (M-360); aqui nada é gravado. Quem usa:
GET /api/produto-regras/prioridade-regras/conferencia (routers/prioridade_conferencia).

* O DIA é o da entrada do pedido, em São Paulo.
* MUDA quando as duas tags do registro (onde a conta de hoje e a das regras deixariam o item) estão
  preenchidas e são diferentes. Linha incompleta, com uma tag vazia, conta nos pedidos vistos e
  nunca como mudança: só aparece com so_mudanca desligado, com "—".
* O RESUMO conta tudo do período (e do produto), feito no banco; só tem os dias com registro.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from datetime import date, datetime, timedelta
from io import BytesIO
from itertools import groupby
from typing import Any
from zoneinfo import ZoneInfo

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.utils import get_column_letter
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Base, PrioridadeRegraRegistro, ProdutoPrioridadeRegra, ProdutoRegra
from app.services import produto_prioridade_regras as pregras
from app.services.prioridade_estoque import _base_de
from app.services.rentabilidade_xlsx import _header

_SCHEMA = get_settings().database_schema
_SP = ZoneInfo("America/Sao_Paulo")

DIAS_PADRAO = 7
DIAS_MAX = 60
POR_PAGINA = 500
VAZIO = "—"

# As colunas de cada linha, na ordem (a chave da resposta → o título no Excel).
COLUNAS = {
    "entrada": "Entrada",
    "pedido": "Pedido",
    "pedido_marketplace": "Pedido Marketplace",
    "plataforma": "Plataforma",
    "conta": "Conta",
    "produto": "Produto",
    "qtd": "Qtd",
    "hoje": "Hoje",
    "com_regras": "Com as regras",
    "regra": "Regra",
}
COLUNAS_RESUMO = (
    "Dia",
    "Pedidos vistos",
    "Pedidos que mudariam",
    "Itens que mudariam",
    "Mudanças",
)
COLUNAS_REGRAS = ("Código", "Geral", "Específicas")


def _tag_sql(coluna: str) -> str:
    """A tag como se lê: o robô grava "sp" (ou "sp, ci") e a pessoa vê ".sp" (".sp, .ci")."""
    return rf"regexp_replace(NULLIF({coluna}, ''), '(^|, )\.?', '\1.', 'g')"


# O registro do período e do produto, uma linha por pedido e produto; `mudanca` é NULL se não muda.
_REGISTRO = f"""
    WITH lidas AS (
        SELECT bling_id, sku_base, numero, sku, quantidade, regra, entrada_em,
               date_trunc('minute', entrada_em AT TIME ZONE 'America/Sao_Paulo') AS entrada,
               {_tag_sql("tag_hoje")} AS hoje,
               {_tag_sql("tag_regras")} AS com_regras
        FROM "{_SCHEMA}".prioridade_regras_registro
        WHERE entrada_em >= CAST(:de AS date)::timestamp AT TIME ZONE 'America/Sao_Paulo'
          AND entrada_em < (CAST(:ate AS date) + 1)::timestamp AT TIME ZONE 'America/Sao_Paulo'
          AND (:produto = '' OR sku_base = :produto)
    ), r AS (
        SELECT *, entrada::date AS dia,
               CASE WHEN hoje <> com_regras THEN hoje || ' → ' || com_regras END AS mudanca
        FROM lidas
    )
"""  # noqa: S608 — só o schema das settings

# Numa consulta só, o robô não escreve no meio: o período (dia NULL), cada dia e as mudanças deles.
_RESUMO_SQL = text(
    f"""{_REGISTRO}
    SELECT dia, mudanca, GROUPING(mudanca) = 1 AS geral,
           count(DISTINCT bling_id) AS pedidos_vistos,
           count(DISTINCT bling_id) FILTER (WHERE mudanca IS NOT NULL) AS pedidos_que_mudariam,
           count(mudanca) AS itens_que_mudariam,
           sum(quantidade) AS unidades
    FROM r
    GROUP BY GROUPING SETS ((), (dia), (mudanca), (dia, mudanca))
    ORDER BY geral DESC, dia DESC, itens_que_mudariam DESC, unidades DESC, mudanca
    """  # noqa: S608
)

_TOTAL_SQL = text(
    f"{_REGISTRO} SELECT count(*) FROM r WHERE mudanca IS NOT NULL OR NOT :so_mudanca"  # noqa: S608
)

# O pedido tem uma linha por item em bling_orders e a loja pode repetir (a arquivada): uma de cada.
_LINHAS_SQL = text(
    f"""{_REGISTRO}
    SELECT r.entrada,
           r.numero       AS pedido,
           o.numeroloja   AS pedido_marketplace,
           COALESCE(pl.label, initcap(si.platform)) AS plataforma,
           si.account_name AS conta,
           r.sku          AS produto,
           r.quantidade   AS qtd,
           r.hoje,
           r.com_regras,
           r.regra
    FROM r
    LEFT JOIN LATERAL (
        SELECT bo.numeroloja, bo.loja
        FROM "{_SCHEMA}".bling_orders bo
        WHERE bo.bling_id = r.bling_id
        ORDER BY bo.item_index
        LIMIT 1
    ) o ON TRUE
    LEFT JOIN LATERAL (
        SELECT s.platform, s.account_name
        FROM "{_SCHEMA}".store_info s
        WHERE s.bling_store_id::text = o.loja
        ORDER BY (s.archived_at IS NULL) DESC
        LIMIT 1
    ) si ON TRUE
    LEFT JOIN (VALUES
        ('ml', 'Mercado Livre'), ('shopee', 'Shopee'), ('amazon', 'Amazon'),
        ('tiktok', 'TikTok'), ('magalu', 'Magalu'), ('aliexpress', 'AliExpress'),
        ('shein', 'Shein'), ('temu', 'Temu')
    ) AS pl(code, label) ON pl.code = lower(si.platform)
    WHERE r.mudanca IS NOT NULL OR NOT :so_mudanca
    ORDER BY r.entrada_em DESC, r.bling_id DESC, r.sku_base
    LIMIT CAST(:limite AS int) OFFSET :pular
    """  # noqa: S608
)


def hoje() -> date:
    return datetime.now(_SP).date()


def _dia(valor: str) -> date:
    dia = date.fromisoformat(valor)
    if dia.isoformat() != valor:  # "20261203" também é ISO
        raise ValueError(valor)
    return dia


def periodo(de: str | None, ate: str | None) -> tuple[date, date]:
    """Os dois dias do período, que contam; sem eles, os últimos 7 com hoje. Data inválida, fim
    antes do início ou mais de 60 dias: ValueError (OverflowError na beira do calendário)."""
    fim = _dia(ate) if ate else hoje()
    inicio = _dia(de) if de else fim - timedelta(days=DIAS_PADRAO - 1)
    if not 0 <= (fim - inicio).days < DIAS_MAX:
        raise ValueError("periodo")
    return inicio, fim


async def _existe(session: AsyncSession, tabela: type[Base]) -> bool:
    achada = await session.scalar(select(func.to_regclass(str(tabela.__table__))))
    return achada is not None


async def conferir(
    session: AsyncSession,
    de: date,
    ate: date,
    *,
    so_mudanca: bool,
    produto: str,
    pagina: int | None = None,
) -> dict[str, Any]:
    """A resposta da rota. `produto`: o código, com ou sem a tag (o kit, inteiro); vazio = todos.
    `pagina` None traz todas as linhas (o Excel). Sem a tabela no banco, como sem registro."""
    saida: dict[str, Any] = {
        # O do GET das regras; a chave chega com a M-360, antes ou depois desta conferência.
        "modo": getattr(get_settings(), "prioridade_regras", "desligado"),
        "periodo": {"de": de, "ate": ate},
        # Do registro inteiro: desde quando há pedido visto e se o robô continua vendo.
        "entrada_mais_antiga": None,
        "ultimo_visto_em": None,
        "resumo": {
            "pedidos_vistos": 0,
            "pedidos_que_mudariam": 0,
            "itens_que_mudariam": 0,
            "mudancas": [],
        },
        "dias": [],
        "total": 0,
        "linhas": [],
    }
    if not await _existe(session, PrioridadeRegraRegistro):
        return saida
    r = PrioridadeRegraRegistro
    saida["entrada_mais_antiga"], saida["ultimo_visto_em"] = (
        await session.execute(
            select(
                func.timezone(_SP.key, func.min(r.entrada_em)),
                func.timezone(_SP.key, func.max(r.visto_em)),
            )
        )
    ).one()
    # Cada peça sem a tag pela regra do robô, que grava o registro. No endereço, o "+" do kit chega
    # como espaço.
    codigo = "+".join(_base_de(p) for p in re.split(r"[\s+]+", produto.strip()))
    filtro = {"de": de, "ate": ate, "produto": codigo}

    resumos: dict[date | None, dict[str, Any]] = {}
    for linha in (await session.execute(_RESUMO_SQL, filtro)).mappings():
        if linha["geral"]:
            resumos[linha["dia"]] = {
                "pedidos_vistos": linha["pedidos_vistos"],
                "pedidos_que_mudariam": linha["pedidos_que_mudariam"],
                "itens_que_mudariam": linha["itens_que_mudariam"],
                "mudancas": [],
            }
        elif linha["mudanca"] is not None:
            resumos[linha["dia"]]["mudancas"].append(
                {
                    "mudanca": linha["mudanca"],
                    "itens": linha["itens_que_mudariam"],
                    "unidades": linha["unidades"],
                }
            )
    saida["resumo"] = resumos.pop(None)
    saida["dias"] = [{"dia": dia, **valores} for dia, valores in resumos.items()]

    filtro["so_mudanca"] = so_mudanca
    saida["total"] = await session.scalar(_TOTAL_SQL, filtro)
    filtro["limite"] = POR_PAGINA if pagina else None
    filtro["pular"] = (pagina - 1) * POR_PAGINA if pagina else 0
    saida["linhas"] = [
        {k: VAZIO if v is None or v == "" else v for k, v in linha.items()}
        for linha in (await session.execute(_LINHAS_SQL, filtro)).mappings()
    ]
    return saida


# ---------------------------------------------------------------- o Excel


async def regras(session: AsyncSession) -> list[tuple[str, str, str]]:
    """A aba Regras: todos os números com 2º na geral ou com específica, A–Z."""
    if not await _existe(session, ProdutoPrioridadeRegra):
        return []
    linhas = await session.execute(
        select(ProdutoPrioridadeRegra, ProdutoRegra.prioridade_estoque)
        .outerjoin(ProdutoRegra, ProdutoRegra.sku_base == ProdutoPrioridadeRegra.sku_base)
        .order_by(ProdutoPrioridadeRegra.sku_base)
    )
    saida = []
    for base, grupo in groupby(linhas, key=lambda x: x[0].sku_base):
        do_numero = list(grupo)
        r = pregras._de_linhas(do_numero[0][1], [x[0] for x in do_numero])
        if len(r.geral) > 1 or r.especificas:
            geral = " · ".join(f"{i}º {tag}" for i, tag in enumerate(r.geral, 1))
            especificas = "; ".join(f"{e.texto()} {e.tag}" for e in r.especificas)
            saida.append((base, geral or VAZIO, especificas or VAZIO))
    return saida


def _mudancas(resumo: dict[str, Any]) -> str:
    """ ".sp → .ci: 12 itens, 14 un." """
    return (
        "; ".join(
            f"{m['mudanca']}: {m['itens']} {'item' if m['itens'] == 1 else 'itens'}, "
            f"{m['unidades']} un."
            for m in resumo["mudancas"]
        )
        or VAZIO
    )


_FORMATOS = {date: "DD/MM/YYYY", datetime: "DD/MM/YYYY HH:MM"}


def _aba(
    wb: Workbook,
    titulo: str,
    colunas: Sequence[str],
    larguras: Sequence[int],
    linhas: Iterable[Iterable[Any]],
) -> None:
    ws = wb.create_sheet(titulo)
    _header(ws, 1, colunas)
    for i, valores in enumerate(linhas, start=2):
        for j, valor in enumerate(valores, start=1):
            if isinstance(valor, str):  # sempre texto: "=..." não vira fórmula
                ws.cell(i, j, ILLEGAL_CHARACTERS_RE.sub("", valor)).data_type = "s"
            else:
                ws.cell(i, j, valor).number_format = _FORMATOS.get(type(valor), "General")
    for j, largura in enumerate(larguras, start=1):
        ws.column_dimensions[get_column_letter(j)].width = largura
    ws.freeze_panes = "A2"


def planilha(dados: dict[str, Any], das_regras: Iterable[tuple[str, str, str]]) -> bytes:
    """As três abas. Sem registro, só os cabeçalhos (a aba Regras mostra as que houver)."""
    dias = dados["dias"]
    total = [{"dia": "Total", **dados["resumo"]}] if dias else []
    wb = Workbook()
    wb.remove(wb.active)
    _aba(
        wb,
        "Resumo",
        COLUNAS_RESUMO,
        (12, 16, 22, 20, 70),
        ([*list(d.values())[:-1], _mudancas(d)] for d in [*dias, *total]),
    )
    _aba(
        wb,
        "Pedidos",
        list(COLUNAS.values()),
        (17, 12, 26, 16, 22, 26, 6, 10, 15, 30),
        (linha.values() for linha in dados["linhas"]),
    )
    _aba(wb, "Regras", COLUNAS_REGRAS, (16, 40, 90), das_regras)
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
