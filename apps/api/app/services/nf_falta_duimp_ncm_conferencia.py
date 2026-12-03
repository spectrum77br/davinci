"""M-301, item 11 (02/12/2026): a conferência da falta de DUIMP e de NCM — SÓ LEITURA.

Antes de ligar uma chave (config.py: NF_EXIGIR_DUIMP e NF_EXIGIR_NCM; services/nf_falta_duimp_ncm),
a equipe roda esta conferência e o dono dá o ok nela. Ela conta como se as duas estivessem em
"ativo" (a regra inteira, sem olhar o modo das chaves) e diz o modo de cada chave:

* quantos pedidos parariam pela DUIMP, pelo NCM e no total — os do item 6 (Em aberto, sem nota,
  sem etiqueta e fora da fila) e, à parte, os dos últimos 7 dias em qualquer situação;
* o Excel de duas abas:
    "Pedidos"   Data | Pedido | Pedido Marketplace | Plataforma | Conta | Situação | Falta
                (os pedidos com falta das duas contas; a Falta é o texto curto, com as duas);
    "Produtos"  Código | Descrição | Condição | DUIMP | NCM — os produtos ATIVOS com falta,
                simples e kit que não abriu em peças, A–Z; NCM com "Ok", "Falta" ou "—"; DUIMP com
                "Ok", "Falta", "Falta (está na Importação)" ou "—" (a DUIMP só vale para a
                condição Novo: nas outras, "—").
  No alto de cada aba, uma linha com o resumo; o cabeçalho na 2ª.

M-308 (02/12/2026): a DUIMP só conta se está no PRODUTO (a da Importação e a do segmento não). A
marca "Falta (está na Importação)" diz que a Importação tem uma DUIMP para o mesmo código sem a
tag (como a carga da M-273 casa as linhas); ela é só informação: Importação vazia ou com erro
só tira a marca ("Falta"), nunca a falta.

Com menos de 300 produtos com NCM a chave do NCM vale "desligado" (item 8), e com menos de 300
códigos com DUIMP no produto a da DUIMP também (M-308): a conferência conta assim mesmo, com a
regra nova, e diz "Só N produtos com DUIMP (mínimo 300)." / "Só N produtos com NCM (mínimo
300)."; com a composição toda vazia (item 9) ela diz — com a chave ligada, ninguém seria segurado.

Quem usa: GET /api/nf-cadastro/duimp-ncm/conferencia (o resumo) e
GET /api/nf-cadastro/duimp-ncm/conferencia.xlsx (o Excel), só administrador, em transação
somente-leitura desfeita no fim. Nada é gravado e nada vai ao sino.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from io import BytesIO
from typing import Any
from zoneinfo import ZoneInfo

import structlog
from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.services import nf_falta_duimp_ncm as regra
from app.services.produto_regras import base_valida
from app.services.rentabilidade_xlsx import _header

logger = structlog.get_logger()
_SCHEMA = get_settings().database_schema
_BRT = ZoneInfo("America/Sao_Paulo")

JANELA = timedelta(days=7)
ENDERECO = "/api/nf-cadastro/duimp-ncm/conferencia"
ENDERECO_EXCEL = f"{ENDERECO}.xlsx"
XLSX_MEDIA = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

OK = "Ok"
FALTA = "Falta"
FALTA_NA_IMPORTACAO = "Falta (está na Importação)"  # M-308: só a DUIMP
VAZIO = "—"

ABA_PEDIDOS = "Pedidos"
ABA_PRODUTOS = "Produtos"
COLUNAS_PEDIDOS = (
    "Data",
    "Pedido",
    "Pedido Marketplace",
    "Plataforma",
    "Conta",
    "Situação",
    "Falta",
)
COLUNAS_PRODUTOS = ("Código", "Descrição", "Condição", "DUIMP", "NCM")
_LARGURAS_PEDIDOS = (12, 12, 26, 16, 22, 26, 70)
_LARGURAS_PRODUTOS = (26, 60, 20, 28, 10)

_EM_ABERTO_SQL = text(
    f"""
    SELECT DISTINCT numero FROM "{_SCHEMA}".bling_orders
    WHERE situacao = :em_aberto AND numero IS NOT NULL
    """  # noqa: S608 — o schema vem de DATABASE_SCHEMA (config)
)

_ULTIMOS_SQL = text(
    f"""
    SELECT DISTINCT numero FROM "{_SCHEMA}".bling_orders
    WHERE data >= :corte AND numero IS NOT NULL AND situacao IS DISTINCT FROM 'excluido'
    """  # noqa: S608 — o schema vem de DATABASE_SCHEMA (config)
)

# Uma linha por item, com o cabeçalho do pedido (a loja: uma só, mesmo se repetir).
_PEDIDOS_SQL = text(
    f"""
    SELECT
        bo.numero        AS numero,
        bo.data          AS data,
        bo.numeroloja    AS numeroloja,
        bo.item_codigo   AS sku,
        bo.situacao      AS situacao,
        sb.nome          AS situacao_nome,
        COALESCE(pl.label, initcap(si.platform)) AS plataforma,
        si.account_name  AS conta
    FROM "{_SCHEMA}".bling_orders bo
    LEFT JOIN LATERAL (
        SELECT s.platform, s.account_name
        FROM "{_SCHEMA}".store_info s
        WHERE s.bling_store_id::text = bo.loja
        ORDER BY (s.archived_at IS NULL) DESC
        LIMIT 1
    ) si ON TRUE
    LEFT JOIN "{_SCHEMA}".situacao_bling sb ON sb.id::text = bo.situacao
    LEFT JOIN (VALUES
        ('ml', 'Mercado Livre'), ('shopee', 'Shopee'), ('amazon', 'Amazon'),
        ('tiktok', 'TikTok'), ('magalu', 'Magalu'), ('aliexpress', 'AliExpress'),
        ('shein', 'Shein'), ('temu', 'Temu')
    ) AS pl(code, label) ON pl.code = lower(si.platform)
    WHERE bo.numero = ANY(:numeros)
      AND bo.situacao IS DISTINCT FROM 'excluido'
    ORDER BY bo.numero, bo.item_index
    """  # noqa: S608 — o schema vem de DATABASE_SCHEMA (config)
)

# M-308: os códigos da Importação com DUIMP (só para a marca "Falta (está na Importação)"; a regra
# não lê a Importação). Uma consulta; o código sem a tag é calculado em Python, como na carga.
_IMPORTACAO_SQL = text(
    f"""
    SELECT DISTINCT lower(btrim(sku)) AS sku
    FROM "{_SCHEMA}".import_products
    WHERE btrim(coalesce(sku, '')) <> ''
      AND btrim(coalesce(duimp, '')) <> ''
    """  # noqa: S608 — o schema vem de DATABASE_SCHEMA (config)
)

# Os produtos ATIVOS do Estoque (situação 'A' ou vazia), um por código (o cadastro pode repetir o
# SKU): a grafia e o nome do mais recente — a mesma regra de services/nf_duimp_conferencia.
_PRODUTOS_SQL = text(
    f"""
    SELECT DISTINCT ON (lower(btrim(sku)))
        lower(btrim(sku)) AS chave,
        btrim(sku)        AS sku,
        name              AS nome
    FROM "{_SCHEMA}".products
    WHERE btrim(coalesce(sku, '')) <> ''
      AND upper(btrim(coalesce(situacao, ''))) IN ('', 'A')
    ORDER BY lower(btrim(sku)), updated_at DESC
    """  # noqa: S608 — o schema vem de DATABASE_SCHEMA (config)
)


@dataclass(frozen=True)
class Contagem:
    conferidos: int
    duimp: int
    ncm: int
    total: int

    def como_dict(self) -> dict[str, int]:
        return {
            "conferidos": self.conferidos,
            "duimp": self.duimp,
            "ncm": self.ncm,
            "total": self.total,
        }

    def frase(self) -> str:
        return (
            f"{_milhar(self.conferidos)} pedidos: {_milhar(self.duimp)} pela DUIMP, "
            f"{_milhar(self.ncm)} pelo NCM, {_milhar(self.total)} no total"
        )


@dataclass(frozen=True)
class LinhaPedido:
    data: date | None
    pedido: str
    pedido_marketplace: str
    plataforma: str
    conta: str
    situacao: str
    falta: str


@dataclass(frozen=True)
class LinhaProduto:
    codigo: str
    descricao: str
    condicao: str
    duimp: str
    ncm: str


@dataclass(frozen=True)
class Conferencia:
    modos: regra.Modos
    produtos_com_ncm: int
    fontes_vazias: tuple[str, ...]
    em_aberto_todos: int
    em_aberto: Contagem
    ultimos_7_dias: Contagem
    pedidos: tuple[LinhaPedido, ...]
    produtos: tuple[LinhaProduto, ...]
    produtos_com_duimp: int = 0  # M-308: códigos (sku_base) com DUIMP no produto

    @property
    def aviso_duimp(self) -> str | None:
        if self.produtos_com_duimp < regra.MINIMO_PRODUTOS_COM_DUIMP:
            return regra.texto_minimo_duimp(self.produtos_com_duimp)
        return None

    @property
    def aviso_ncm(self) -> str | None:
        if self.produtos_com_ncm < regra.MINIMO_PRODUTOS_COM_NCM:
            return regra.texto_minimo_ncm(self.produtos_com_ncm)
        return None

    @property
    def modos_que_valem(self) -> regra.Modos:
        """As chaves como a regra as usa agora (a chave abaixo do seu mínimo vale "desligado")."""
        return regra.Modos(
            duimp=regra.DESLIGADO if self.aviso_duimp else self.modos.duimp,
            ncm=regra.DESLIGADO if self.aviso_ncm else self.modos.ncm,
        )

    def produtos_sem(self, coluna: str) -> int:
        """Quantos produtos com falta na `coluna` (na DUIMP, com ou sem a marca da Importação)."""
        return sum(1 for p in self.produtos if getattr(p, coluna) in (FALTA, FALTA_NA_IMPORTACAO))

    @property
    def sem_duimp_na_importacao(self) -> int:
        return sum(1 for p in self.produtos if p.duimp == FALTA_NA_IMPORTACAO)

    def resumo(self) -> dict[str, Any]:
        """O que a rota de leitura devolve (o Excel tem o mesmo no alto de cada aba)."""
        return {
            "modos": self.modos.como_dict(),
            "modos_que_valem": self.modos_que_valem.como_dict(),
            "como_se_ativas": True,
            "produtos_com_duimp": self.produtos_com_duimp,
            "minimo_duimp": regra.MINIMO_PRODUTOS_COM_DUIMP,
            "aviso_duimp": self.aviso_duimp,
            "produtos_com_ncm": self.produtos_com_ncm,
            "minimo_ncm": regra.MINIMO_PRODUTOS_COM_NCM,
            "aviso_ncm": self.aviso_ncm,
            "fontes_vazias": list(self.fontes_vazias),
            "em_aberto_todos": self.em_aberto_todos,
            "em_aberto": self.em_aberto.como_dict(),
            "ultimos_7_dias": self.ultimos_7_dias.como_dict(),
            "produtos": {
                "com_falta": len(self.produtos),
                "sem_duimp": self.produtos_sem("duimp"),
                "sem_duimp_na_importacao": self.sem_duimp_na_importacao,
                "sem_ncm": self.produtos_sem("ncm"),
            },
            "excel": ENDERECO_EXCEL,
        }

    def resumo_pedidos(self) -> str:
        partes = [
            f"Chave da DUIMP: {self.modos.duimp} · Chave do NCM: {self.modos.ncm}"
            " · Contado como se as duas estivessem em ativo",
            f"Em aberto (sem nota, sem etiqueta e fora da fila): {self.em_aberto.frase()}",
            f"Últimos 7 dias, qualquer situação: {self.ultimos_7_dias.frase()}",
        ]
        partes.extend(self._avisos())
        return " · ".join(partes)

    def resumo_produtos(self) -> str:
        # Sem texto novo no resumo (M-308 só define a coluna): quantos estão na Importação vai na
        # coluna DUIMP ("Falta (está na Importação)") e no JSON (produtos.sem_duimp_na_importacao).
        partes = [
            f"{_milhar(len(self.produtos))} produtos ativos com falta: "
            f"{_milhar(self.produtos_sem('duimp'))} Novo sem DUIMP, "
            f"{_milhar(self.produtos_sem('ncm'))} sem NCM"
        ]
        partes.extend(self._avisos())
        return " · ".join(partes)

    def _avisos(self) -> list[str]:
        out: list[str] = []
        if self.aviso_duimp:
            out.append(self.aviso_duimp)
        if self.aviso_ncm:
            out.append(self.aviso_ncm)
        if self.fontes_vazias:
            out.append(
                f"Fonte vazia no banco ({', '.join(self.fontes_vazias)}): com a chave ligada, "
                "a conferência falharia e nenhum pedido seria segurado"
            )
        return out


def _milhar(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def _contar(numeros: Iterable[str], faltas: Mapping[str, tuple[regra.Falta, ...]]) -> Contagem:
    nums = set(numeros)
    com = {n: faltas[n] for n in nums if n in faltas}
    return Contagem(
        conferidos=len(nums),
        duimp=sum(1 for fs in com.values() if any(f.tipo == regra.TIPO_DUIMP for f in fs)),
        ncm=sum(1 for fs in com.values() if any(f.tipo == regra.TIPO_NCM for f in fs)),
        total=len(com),
    )


def _dia(valor: object) -> date | None:
    if isinstance(valor, datetime):
        if valor.tzinfo is None:
            valor = valor.replace(tzinfo=UTC)
        return valor.astimezone(_BRT).date()
    if isinstance(valor, date):
        return valor
    return None


def _num(numero: str) -> tuple[int, str]:
    return (int(numero), numero) if numero.isdigit() else (-1, numero)


async def _na_importacao(session: AsyncSession, tags: Iterable[str]) -> frozenset[str]:
    """M-308: os códigos sem a tag (como a carga da M-273: `base_valida`) que têm DUIMP na
    Importação — só para a marca da conferência. Vazia ou com erro: nenhuma marca (a leitura roda
    num savepoint; o erro não derruba a conferência)."""
    tags = list(tags)
    try:
        async with session.begin_nested():
            skus = (await session.execute(_IMPORTACAO_SQL)).scalars().all()
    except Exception:  # noqa: BLE001 — a Importação só dá a marca
        logger.exception("nf_falta_duimp_ncm_conferencia_importacao_falhou")
        return frozenset()
    return frozenset(b for s in skus if (b := base_valida(s, tags)) is not None)


async def _produtos(session: AsyncSession) -> list[LinhaProduto]:
    """A aba Produtos: ativos com falta, simples e kit que não abriu em peças, A–Z."""
    rows = (await session.execute(_PRODUTOS_SQL)).mappings().all()
    if not rows:
        return []
    leitura = await regra.ler(session, (r["chave"] for r in rows), regra.TIPOS)
    na_importacao = await _na_importacao(session, leitura.tags)
    linhas: list[tuple[tuple, LinhaProduto]] = []
    for r in rows:
        chave = r["chave"]
        abriu, _pecas = leitura.abrir(chave)
        if abriu:
            continue  # o kit que abre em peças não entra: as peças entram por si
        if not leitura.novo(chave):
            duimp = VAZIO
        elif leitura.tem_duimp(chave):
            duimp = OK
        else:
            duimp = FALTA_NA_IMPORTACAO if leitura.base(chave) in na_importacao else FALTA
        ncm = OK if leitura.tem_ncm(chave) else FALTA
        if duimp in (OK, VAZIO) and ncm == OK:
            continue
        nomes = leitura.leitor.nomes(chave) if leitura.leitor is not None else ()
        linhas.append(
            (
                regra._ordem(chave),
                LinhaProduto(
                    codigo=r["sku"],
                    descricao=(r["nome"] or "").strip() or VAZIO,
                    condicao=", ".join(nomes) or VAZIO,
                    duimp=duimp,
                    ncm=ncm,
                ),
            )
        )
    return [ln for _k, ln in sorted(linhas, key=lambda x: x[0])]


async def conferir(session: AsyncSession) -> Conferencia:
    """A conferência inteira. Só lê (o chamador abre a transação somente-leitura). Conta com a
    regra nova (M-308) como se as duas chaves estivessem em "ativo", mesmo abaixo dos mínimos."""
    modos = regra.modos_em_vigor()
    fts = await regra.fontes(session)
    todos_em_aberto = set(
        (await session.execute(_EM_ABERTO_SQL, {"em_aberto": regra.SITUACAO_EM_ABERTO}))
        .scalars()
        .all()
    )
    em_aberto = await regra.elegiveis(session, todos_em_aberto)
    corte = datetime.now(UTC) - JANELA
    ultimos = set((await session.execute(_ULTIMOS_SQL, {"corte": corte})).scalars().all())
    numeros = sorted(em_aberto | ultimos)
    cabecalho: dict[str, Mapping[str, Any]] = {}
    itens: dict[str, list[str | None]] = {}
    if numeros:
        for r in (await session.execute(_PEDIDOS_SQL, {"numeros": numeros})).mappings().all():
            cabecalho.setdefault(r["numero"], r)
            itens.setdefault(r["numero"], []).append(r["sku"])
    faltas = await regra.faltas_por_pedido(session, itens, tipos=regra.TIPOS)
    linhas_pedidos: list[LinhaPedido] = []
    for numero, fs in faltas.items():
        cab = cabecalho[numero]
        t = regra.textos(fs)
        linhas_pedidos.append(
            LinhaPedido(
                data=_dia(cab["data"]),
                pedido=numero,
                pedido_marketplace=(cab["numeroloja"] or "").strip() or VAZIO,
                plataforma=(cab["plataforma"] or "").strip() or VAZIO,
                conta=(cab["conta"] or "").strip() or VAZIO,
                situacao=(cab["situacao_nome"] or cab["situacao"] or "").strip() or VAZIO,
                falta=t.curto if t else VAZIO,
            )
        )
    linhas_pedidos.sort(key=lambda ln: (ln.data or date.min, _num(ln.pedido)), reverse=True)
    return Conferencia(
        modos=modos,
        produtos_com_ncm=fts.produtos_com_ncm or 0,
        fontes_vazias=fts.vazias(),
        em_aberto_todos=len(todos_em_aberto),
        em_aberto=_contar(em_aberto, faltas),
        ultimos_7_dias=_contar(ultimos, faltas),
        pedidos=tuple(linhas_pedidos),
        produtos=tuple(await _produtos(session)),
        produtos_com_duimp=fts.produtos_com_duimp or 0,
    )


# ---------------------------------------------------------------- o Excel


def _texto(ws, linha: int, coluna: int, valor: str) -> None:
    """Sempre texto (um valor com "=" não vira fórmula); caractere de controle sai."""
    cell = ws.cell(linha, coluna, ILLEGAL_CHARACTERS_RE.sub("", valor))
    cell.data_type = "s"
    cell.alignment = Alignment(vertical="top", wrap_text=True)


def _aba(wb: Workbook, titulo: str, resumo: str, colunas, larguras, linhas) -> None:
    ws = wb.create_sheet(titulo)
    ws.cell(1, 1, resumo).font = Font(bold=True)
    _header(ws, 2, colunas)
    for i, valores in enumerate(linhas, start=3):
        for j, valor in enumerate(valores, start=1):
            if isinstance(valor, date):
                cell = ws.cell(i, j, valor)
                cell.number_format = "DD/MM/YYYY"
                cell.alignment = Alignment(vertical="top")
            else:
                _texto(ws, i, j, str(valor) if valor is not None else VAZIO)
    for j, largura in enumerate(larguras, start=1):
        ws.column_dimensions[get_column_letter(j)].width = largura
    ws.freeze_panes = "A3"


def planilha(conf: Conferencia) -> BytesIO:
    """O Excel de duas abas (Pedidos e Produtos)."""
    wb = Workbook()
    wb.remove(wb.active)
    _aba(
        wb,
        ABA_PEDIDOS,
        conf.resumo_pedidos(),
        COLUNAS_PEDIDOS,
        _LARGURAS_PEDIDOS,
        (
            (
                p.data if p.data is not None else VAZIO,
                p.pedido,
                p.pedido_marketplace,
                p.plataforma,
                p.conta,
                p.situacao,
                p.falta,
            )
            for p in conf.pedidos
        ),
    )
    _aba(
        wb,
        ABA_PRODUTOS,
        conf.resumo_produtos(),
        COLUNAS_PRODUTOS,
        _LARGURAS_PRODUTOS,
        ((p.codigo, p.descricao, p.condicao, p.duimp, p.ncm) for p in conf.produtos),
    )
    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def nome_arquivo(agora: datetime | None = None) -> str:
    agora = (agora or datetime.now(UTC)).astimezone(_BRT)
    return f"duimp_ncm_conferencia_{agora.strftime('%Y-%m-%d_%H%M')}.xlsx"
