"""M-301 (02/12/2026): a regra ÚNICA da falta de DUIMP ou de NCM no produto do pedido.

Pedido do dono: "Produto novo não liberar sem número da [DUIMP] ou observação nela contida.
Bloqueie o faturamento e a troca de situação" e o mesmo "Se estiver sem um NCM" (Prévia 79). Esta
parte é só a REGRA, as duas chaves e a conferência (services/nf_falta_duimp_ncm_conferencia): quem
segura de fato (robô da NF, Enfileirar, Gerar planilha, recuperador, Painel e sino por pedido) é o
pedido M-302, que chama `avaliar`. Publicar isto não muda nota, etiqueta, situação nem tela.

AS CHAVES (config.py: NF_EXIGIR_DUIMP e NF_EXIGIR_NCM, o mesmo .env da api e dos workers), no molde
do modo do Flex (services/flex_config.modo):
  "desligado"  o padrão — e qualquer valor errado. A falta não conta e NADA é consultado;
  "observar"   a falta só aparece no Painel da NF (M-302); ninguém é segurado;
  "ativo"      a falta segura o pedido.
Bloqueado = alguma falta numa chave em "ativo" (o texto só traz essas).

A FUNÇÃO ÚNICA (`faltas_por_pedido`): recebe os pedidos e os códigos dos itens e devolve, por
pedido, as faltas {tipo: duimp | ncm, sku}, sem repetir. Lê em lote (até 9 consultas, quantos
pedidos forem), sem chamada externa.

PEÇAS (as mesmas da M-277, "Kit pelas peças"): o produto simples é ele mesmo; o kit é a
composição (o cache `bling_kit_components` que o robô de domingo regrava do cadastro; serve também
ao kit sem "+", como b002.12.18). Sem composição: as peças do "+"; sem "+": como simples (o "kit
que não abriu").

DUIMP — só da peça com a condição Novo marcada (Cadastros › Produtos; "Novo" nunca sai do nome,
services/produto_condicao). M-308 (02/12/2026; dono: "A do [DUIMP] deve estar cadastrada no
produto."): falta quando a peça Novo está sem texto no produto — `produto_regras.duimp_padrao`,
pelo código sem a tag, lido SÓ por `produto_regras.duimp_padrao_dos_produtos` (não `duimp_tem`,
nem o cinza do cadastro). A da Importação e a do segmento NÃO contam (por isso aqui não se usa
`_duimp_por_sku` nem `_duimp_da_importacao`). Vale qualquer texto gravado no produto, número ou
observação, mesmo igual ao do segmento ou ao da Importação (caso das malas); só espaço não vale.
A "Obs DUIMP" do faturador não é olhada.

NCM — de toda peça (Novo, Avulso, Salvado ou sem condição). Falta se o NCM do produto (pelo código
sem a tag) está vazio; o da Importação não conta. É lido pela porta do NCM do produto
(services/nf_ncm.ncm_por_chave e produtos_com_ncm): aqui só se pergunta SE o produto tem NCM — o
NCM não vai a nota nem a etiqueta por este caminho.

KIT com DUIMP (ou NCM) digitado nele mesmo (o `produto_regras` do código inteiro): essa não falta
em nenhuma peça dele. O kit que não abre em peças é como o simples (sem reserva da Importação).

NÃO SEGURAM: item sem código; código (simples) ou peça fora do Estoque — nenhum produto não
excluído com o mesmo código sem a tag, em nenhuma tag (dg087.pi está no Estoque pelo dg087.ci).

QUAIS PEDIDOS (`elegiveis`): só Em aberto (6), sem nota (o "ok" no faturamento conta, e a nota
casada em `nf_nota` — é por ali que o DaVinci vê a nota feita fora da fila, quando o coletor sobe o
XML; fora isso não há registro local da nota), sem etiqueta (`status_etiqueta` ou o arquivo da
etiqueta) e sem comando vivo na fila (pendente, em execução, ou falho que o recuperador ainda
devolve — como `atendimento.troca._em_fila_nf`; no Enfileirar e no Gerar planilha à mão, que
montam planilha nova, o falho não conta: o "erro" também é conferido).

MÍNIMOS: com menos de 300 produtos com NCM no banco, a chave do NCM vale "desligado"; com menos de
300 códigos (sku_base) com DUIMP no produto (M-308), a chave da DUIMP — só ela — vale "desligado".
Cada um sai no log, na conferência e, com a sua chave em "ativo", no sino (ADM, até um por hora):
"Só N produtos com NCM (mínimo 300)." e "Só N produtos com DUIMP (mínimo 300)." A contagem só é
feita com a chave dela ligada (desligada: nenhuma consulta a mais).

FALHA: erro ao ler, ou a composição toda vazia no banco — ninguém é segurado e sai um aviso no
sino (ADM, até um por hora): "Conferência da DUIMP e do NCM falhou" · "Nenhum pedido foi
segurado." Erro num pedido só: só ele passa. A DUIMP não é mais "fonte toda vazia" (M-308): com 0
produtos com DUIMP vale o mínimo dela, e o NCM segue.

TEXTOS (`textos`): curto "Falta a DUIMP: ucm001m1.110", "Falta o NCM: dg1021.pi", "Faltam a DUIMP
e o NCM: uco001m1.220"; longo "falta o NCM do produto dg1021.pi" (vários: "dos produtos"). Códigos
A–Z, até 3 e "e mais N"; um trecho por falta, com vírgula. Nenhum texto cita o Bling.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import BlingOrder, NfCommand
from app.services import nf_emissao_gerar as nf
from app.services import nf_ncm
from app.services.produto_condicao import CHAVE_NOVO, LeitorProduto, carregar_leitor
from app.services.produto_regras import duimp_padrao_dos_produtos, sku_base, sku_base_sql
from app.services.sku_tag_envio import tags_de_envio

logger = structlog.get_logger()
_SCHEMA = get_settings().database_schema
_BRT = ZoneInfo("America/Sao_Paulo")

# ---------------------------------------------------------------- tipos, modos e textos fixos

TIPO_DUIMP = "duimp"
TIPO_NCM = "ncm"
TIPOS = (TIPO_DUIMP, TIPO_NCM)

DESLIGADO = "desligado"
OBSERVAR = "observar"
ATIVO = "ativo"
MODOS = (DESLIGADO, OBSERVAR, ATIVO)

MINIMO_PRODUTOS_COM_NCM = 300
MINIMO_PRODUTOS_COM_DUIMP = 300  # M-308: códigos (sku_base) com DUIMP no produto
SITUACAO_EM_ABERTO = "6"

TITULO_FALHOU = "Conferência da DUIMP e do NCM falhou"
MENSAGEM_FALHOU = "Nenhum pedido foi segurado."

# Comando "vivo" na fila: pendente, em execução, ou falho que o recuperador ainda devolve à fila
# (services/nf_recuperar._retry_failed: menos de 3 tentativas, falhou há menos de 24 h).
_MAX_TENTATIVAS = 3
_RETRY_JANELA = timedelta(hours=24)


def texto_minimo_ncm(produtos_com_ncm: int) -> str:
    """ "Só N produtos com NCM (mínimo 300)." — o texto do pedido (M-301, item 8), sempre assim,
    sem variante no singular (textos exatos)."""
    return f"Só {produtos_com_ncm} produtos com NCM (mínimo {MINIMO_PRODUTOS_COM_NCM})."


def texto_minimo_duimp(produtos_com_duimp: int) -> str:
    """ "Só N produtos com DUIMP (mínimo 300)." — o texto do pedido (M-308, item 3), no molde do
    do NCM: sempre assim, sem variante no singular (textos exatos)."""
    return f"Só {produtos_com_duimp} produtos com DUIMP (mínimo {MINIMO_PRODUTOS_COM_DUIMP})."


def minimo(tipo: str) -> int:
    """O mínimo de produtos com DUIMP (M-308) ou com NCM (M-301, item 8) para a chave valer."""
    return MINIMO_PRODUTOS_COM_DUIMP if tipo == TIPO_DUIMP else MINIMO_PRODUTOS_COM_NCM


def texto_minimo(tipo: str, produtos: int) -> str:
    """O texto do mínimo da chave do `tipo`."""
    return texto_minimo_duimp(produtos) if tipo == TIPO_DUIMP else texto_minimo_ncm(produtos)


def modo(valor: object) -> str:
    """O modo de uma chave, normalizado: "desligado", "observar" ou "ativo" (sem diferenciar
    maiúscula e espaço das pontas). Vazio ou valor errado = "desligado" (o errado vai ao log) —
    um erro de digitação no .env não pode segurar pedido nem derrubar a api."""
    bruto = str(valor if valor is not None else "")
    m = bruto.strip().lower()
    if m in MODOS:
        return m
    if m:
        logger.warning("nf_exigir_modo_desconhecido", valor=bruto[:40])
    return DESLIGADO


@dataclass(frozen=True)
class Modos:
    """O modo das duas chaves."""

    duimp: str = DESLIGADO
    ncm: str = DESLIGADO

    def de(self, tipo: str) -> str:
        return self.duimp if tipo == TIPO_DUIMP else self.ncm

    @property
    def desligadas(self) -> bool:
        return self.duimp == DESLIGADO and self.ncm == DESLIGADO

    @property
    def tipos_ligados(self) -> tuple[str, ...]:
        """Os tipos cuja falta conta (em "observar" ou "ativo"), na ordem DUIMP, NCM."""
        return tuple(t for t in TIPOS if self.de(t) != DESLIGADO)

    def como_dict(self) -> dict[str, str]:
        return {TIPO_DUIMP: self.duimp, TIPO_NCM: self.ncm}


TODAS_ATIVAS = Modos(ATIVO, ATIVO)


def modos_em_vigor() -> Modos:
    """As chaves como estão no .env agora (lidas a cada chamada; nada do banco)."""
    s = get_settings()
    return Modos(
        duimp=modo(getattr(s, "nf_exigir_duimp", DESLIGADO)),
        ncm=modo(getattr(s, "nf_exigir_ncm", DESLIGADO)),
    )


# ---------------------------------------------------------------- a falta e os textos


@dataclass(frozen=True)
class Falta:
    """Uma falta: o tipo ("duimp" | "ncm") e o código da peça (minúsculo, como a tag)."""

    tipo: str
    sku: str

    def como_dict(self) -> dict[str, str]:
        return {"tipo": self.tipo, "sku": self.sku}


def _ordem(sku: str) -> tuple:
    """A–Z com os números em ordem (dg1011 antes de dg1021; b002.8 antes de b002.12)."""
    return nf._ordem_natural(sku.casefold())


def _ordenar(faltas: Iterable[Falta]) -> tuple[Falta, ...]:
    """Sem repetir, pelo código (A–Z) e, no mesmo código, DUIMP antes de NCM."""
    return tuple(sorted(set(faltas), key=lambda f: (_ordem(f.sku), TIPOS.index(f.tipo))))


MAX_CODIGOS = 3

# Os rótulos de cada trecho, pelos tipos que faltam no código: (curto, longo).
_ROTULOS: tuple[tuple[frozenset[str], str, str], ...] = (
    (frozenset({TIPO_DUIMP}), "Falta a DUIMP", "falta a DUIMP"),
    (frozenset({TIPO_NCM}), "Falta o NCM", "falta o NCM"),
    (frozenset({TIPO_DUIMP, TIPO_NCM}), "Faltam a DUIMP e o NCM", "faltam a DUIMP e o NCM"),
)


def _lista(codigos: list[str]) -> str:
    """Até 3 códigos ("a", "a e b", "a, b e c"); mais: "a, b, c e mais N"."""
    if len(codigos) > MAX_CODIGOS:
        return f"{', '.join(codigos[:MAX_CODIGOS])} e mais {len(codigos) - MAX_CODIGOS}"
    if len(codigos) == 1:
        return codigos[0]
    return f"{', '.join(codigos[:-1])} e {codigos[-1]}"


@dataclass(frozen=True)
class Textos:
    curto: str  # "Falta o NCM: dg1021.pi" (o Painel da NF)
    longo: str  # "falta o NCM do produto dg1021.pi" (o motivo dos pulados)


def textos(faltas: Iterable[Falta]) -> Textos | None:
    """Os dois textos das faltas, num lugar só. Um trecho por falta — os códigos que só faltam a
    DUIMP, os que só faltam o NCM e os que faltam os dois —, separados por vírgula; em cada
    trecho os códigos A–Z, até 3 e "e mais N". Nenhuma falta → None."""
    por_sku: dict[str, set[str]] = {}
    for f in faltas:
        por_sku.setdefault(f.sku, set()).add(f.tipo)
    curtos: list[str] = []
    longos: list[str] = []
    for tipos, curto, longo in _ROTULOS:
        codigos = sorted((s for s, ts in por_sku.items() if ts == tipos), key=_ordem)
        if not codigos:
            continue
        lista = _lista(codigos)
        produto = "do produto" if len(codigos) == 1 else "dos produtos"
        curtos.append(f"{curto}: {lista}" if not curtos else f"{longo}: {lista}")
        longos.append(f"{longo} {produto} {lista}")
    if not curtos:
        return None
    return Textos(curto=", ".join(curtos), longo=", ".join(longos))


# ---------------------------------------------------------------- a leitura em lote


def _codigo(sku: object) -> str:
    """O código do item como a regra usa: sem espaços em volta, minúsculo."""
    return str(sku or "").strip().lower()


# O produto não excluído cujo código sem a tag (`sku_base_sql`, a mesma regra de `sku_base`) é uma
# das chaves. O LIKE só adianta o corte: o código (minúsculo, sem espaços nas pontas) sempre começa
# pela chave da 1ª peça, então a regra das tags roda só nos candidatos.
_ESTOQUE_SQL = text(
    f"""
    SELECT DISTINCT b.base
    FROM (
        SELECT {sku_base_sql("p.sku")} AS base
        FROM "{_SCHEMA}".products p
        WHERE upper(btrim(coalesce(p.situacao, ''))) <> 'E'
          AND btrim(coalesce(p.sku, '')) <> ''
          AND lower(btrim(p.sku)) LIKE ANY(:prefixos)
    ) b
    WHERE b.base = ANY(:bases)
    """  # noqa: S608 — o schema vem de DATABASE_SCHEMA (config)
)

# As fontes da regra, numa consulta só: alguma linha de composição e — só com a chave da DUIMP
# ligada — quantos códigos (sku_base) têm DUIMP no produto (M-308: a mesma coluna que
# `produto_regras.duimp_padrao_dos_produtos` lê; só espaço não conta). Quantos produtos têm NCM vem
# da porta do NCM do produto (services/nf_ncm). A Importação não entra (M-308).
_COMPOSICAO = f'EXISTS (SELECT 1 FROM "{_SCHEMA}".bling_kit_components) AS composicao'  # noqa: S608
_FONTES_SQL = text(f"SELECT {_COMPOSICAO}")  # noqa: S608 — a chave da DUIMP desligada
_FONTES_COM_DUIMP_SQL = text(
    f"""
    SELECT
        {_COMPOSICAO},
        (SELECT count(*) FROM "{_SCHEMA}".produto_regras
         WHERE btrim(coalesce(duimp_padrao, '')) <> '')          AS produtos_com_duimp
    """  # noqa: S608 — o schema vem de DATABASE_SCHEMA (config)
)


@dataclass(frozen=True)
class Fontes:
    composicao: bool  # o cache da composição tem alguma linha
    produtos_com_duimp: int | None = None  # None = não contado (a chave da DUIMP desligada)
    produtos_com_ncm: int | None = None  # None = não contado (a chave do NCM desligada)

    @property
    def duimp_abaixo_do_minimo(self) -> bool:
        return (
            self.produtos_com_duimp is not None
            and self.produtos_com_duimp < MINIMO_PRODUTOS_COM_DUIMP
        )

    @property
    def ncm_abaixo_do_minimo(self) -> bool:
        return self.produtos_com_ncm is not None and self.produtos_com_ncm < MINIMO_PRODUTOS_COM_NCM

    def vazias(self) -> tuple[str, ...]:
        """As fontes todas vazias que derrubam a conferência (item 9): só a composição. A DUIMP
        saiu daqui (M-308): com 0 produtos com DUIMP vale o mínimo dela."""
        return () if self.composicao else ("composição",)


async def fontes(
    session: AsyncSession, *, contar_duimp: bool = True, contar_ncm: bool = True
) -> Fontes:
    """As fontes da regra (uma consulta; com `contar_duimp`, quantos códigos têm DUIMP no produto
    vêm nela) e, com `contar_ncm`, quantos produtos têm NCM (mais uma)."""
    sql = _FONTES_COM_DUIMP_SQL if contar_duimp else _FONTES_SQL
    r = (await session.execute(sql)).mappings().one()
    return Fontes(
        composicao=bool(r["composicao"]),
        produtos_com_duimp=int(r["produtos_com_duimp"] or 0) if contar_duimp else None,
        produtos_com_ncm=await nf_ncm.produtos_com_ncm(session) if contar_ncm else None,
    )


@dataclass(frozen=True)
class Leitura:
    """Tudo o que a regra precisa dos códigos de uma passada, lido de uma vez (`ler`)."""

    tags: tuple[str, ...]
    composicao: Mapping[str, list[str]]  # código → peças da composição
    no_estoque: frozenset[str]  # chaves (código sem a tag) com produto não excluído
    duimp_produto: Mapping[str, str]  # chave → DUIMP padrão do produto (não vazia)
    ncm_produto: Mapping[str, str]  # chave → NCM (8 algarismos)
    leitor: LeitorProduto | None = None  # condição (só com a DUIMP)

    def base(self, sku: str) -> str:
        return sku_base(sku, self.tags)

    def abrir(self, codigo: str) -> tuple[bool, list[str]]:
        """(abriu em peças?, as peças): a composição; sem ela, o "+"; sem "+", ele mesmo."""
        return _abrir(codigo, self.composicao)

    def no_estoque_(self, sku: str) -> bool:
        return self.base(sku) in self.no_estoque

    def novo(self, peca: str) -> bool:
        return self.leitor is not None and CHAVE_NOVO in self.leitor.condicoes(peca)

    def tem_duimp(self, peca: str) -> bool:
        """M-308: só a DUIMP do produto (a da Importação e a do segmento não contam)."""
        return self.base(peca) in self.duimp_produto

    def tem_ncm(self, sku: str) -> bool:
        return self.base(sku) in self.ncm_produto

    def faltas_do_codigo(self, codigo: str, tipos: Iterable[str]) -> list[Falta]:
        """As faltas de um item (o código já normalizado por `_codigo`)."""
        tipos = set(tipos)
        if not codigo:
            return []  # item sem código: não segura
        abriu, pecas = self.abrir(codigo)
        kit = self.base(codigo) if abriu else None
        kit_tem_duimp = kit is not None and kit in self.duimp_produto
        kit_tem_ncm = kit is not None and kit in self.ncm_produto
        out: list[Falta] = []
        for p in pecas:
            if not self.no_estoque_(p):
                continue  # código ou peça fora do Estoque: não segura
            if TIPO_DUIMP in tipos and not kit_tem_duimp and self.novo(p) and not self.tem_duimp(p):
                out.append(Falta(TIPO_DUIMP, p))
            if TIPO_NCM in tipos and not kit_tem_ncm and not self.tem_ncm(p):
                out.append(Falta(TIPO_NCM, p))
        return out


def _abrir(codigo: str, composicao: Mapping[str, list[str]]) -> tuple[bool, list[str]]:
    if pecas := composicao.get(codigo):
        return True, list(pecas)
    if "+" in codigo:
        return True, nf._pecas_do_sku(codigo)
    return False, [codigo]


async def _bases_no_estoque(session: AsyncSession, bases: set[str]) -> frozenset[str]:
    bases = {b for b in bases if b}
    if not bases:
        return frozenset()
    prefixos = sorted({_like(b.split("+", 1)[0]) + "%" for b in bases})
    rows = (
        (await session.execute(_ESTOQUE_SQL, {"bases": sorted(bases), "prefixos": prefixos}))
        .scalars()
        .all()
    )
    return frozenset(rows)


def _like(texto: str) -> str:
    """O texto literal num padrão do LIKE (o "\\" é o escape padrão do Postgres)."""
    return texto.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


async def ler(
    session: AsyncSession, codigos: Iterable[object], tipos: Iterable[str] = TIPOS
) -> Leitura:
    """A leitura em lote de uma passada: a lista de tags, a composição e o Estoque; com a DUIMP,
    a DUIMP padrão dos produtos (`produto_regras.duimp_padrao_dos_produtos`, a única fonte — M-308)
    e a condição; com o NCM, o NCM dos produtos (pela porta services/nf_ncm). Até 9 consultas,
    quantos códigos forem; nenhuma chamada externa. A Importação não é lida."""
    tipos = set(tipos)
    cods = {c for c in (_codigo(s) for s in codigos) if c}
    tags = tuple(await tags_de_envio(session))
    composicao = await nf._pecas_da_composicao(session, cods) if cods else {}
    abertos = {c: _abrir(c, composicao) for c in cods}
    pecas = {p for _abriu, ps in abertos.values() for p in ps}
    base_de = {s: sku_base(s, tags) for s in pecas | cods}
    bases_kits = {base_de[c] for c, (abriu, _ps) in abertos.items() if abriu}
    bases_pecas = {base_de[p] for p in pecas}
    no_estoque = await _bases_no_estoque(session, bases_pecas)
    ncm_produto: dict[str, str] = {}
    if TIPO_NCM in tipos:
        ncm_produto = await nf_ncm.ncm_por_chave(session, bases_pecas | bases_kits)
    duimp_produto: dict[str, str] = {}
    leitor: LeitorProduto | None = None
    if TIPO_DUIMP in tipos and pecas:
        # As peças e os kits que abriram, pelo código (a função tira a tag com a mesma lista).
        kits = {c for c, (abriu, _ps) in abertos.items() if abriu}
        por_codigo = await duimp_padrao_dos_produtos(session, pecas | kits)
        duimp_produto = {base_de[c]: t for c, t in por_codigo.items() if c in base_de}
        leitor = await carregar_leitor(session, pecas, tags=tags)
    return Leitura(
        tags=tags,
        composicao=composicao,
        no_estoque=no_estoque,
        duimp_produto=duimp_produto,
        ncm_produto=ncm_produto,
        leitor=leitor,
    )


# ---------------------------------------------------------------- 1. a função única


async def faltas_por_pedido(
    session: AsyncSession,
    itens: Mapping[str, Iterable[object]],
    *,
    tipos: Iterable[str] = TIPOS,
) -> dict[str, tuple[Falta, ...]]:
    """Recebe os pedidos e os códigos dos itens (número → códigos) e devolve, por pedido, as
    faltas {tipo, sku} dos `tipos` pedidos, sem repetir (A–Z pelo código; DUIMP antes de NCM).
    Pedido sem falta fica de fora. Uma leitura em lote (`ler`) para todos; erro num pedido só:
    só ele fica de fora (passa)."""
    tipos = tuple(t for t in TIPOS if t in set(tipos))
    codigos = {str(n): [_codigo(s) for s in skus] for n, skus in itens.items()}
    todos = {c for cs in codigos.values() for c in cs if c}
    if not tipos or not todos:
        return {}
    leitura = await ler(session, todos, tipos)
    out: dict[str, tuple[Falta, ...]] = {}
    for numero, cods in codigos.items():
        try:
            faltas = _ordenar(f for c in cods for f in leitura.faltas_do_codigo(c, tipos))
        except Exception:  # noqa: BLE001 — erro num pedido só: só ele passa
            logger.exception("nf_falta_duimp_ncm_pedido_falhou", pedido=numero)
            continue
        if faltas:
            out[numero] = faltas
    return out


async def itens_dos_pedidos(
    session: AsyncSession, numeros: Iterable[str]
) -> dict[str, list[str | None]]:
    """Número → os códigos dos itens (uma linha da `bling_orders` por item). Uma consulta."""
    nums = sorted({str(n) for n in numeros if n})
    if not nums:
        return {}
    rows = (
        await session.execute(
            select(BlingOrder.numero, BlingOrder.item_codigo).where(
                BlingOrder.numero.in_(nums),
                BlingOrder.situacao.is_distinct_from("excluido"),
            )
        )
    ).all()
    out: dict[str, list[str | None]] = {}
    for numero, sku in rows:
        out.setdefault(numero, []).append(sku)
    return out


# ---------------------------------------------------------------- 6. quais pedidos

_ELEGIVEIS_SQL = text(
    f"""
    SELECT DISTINCT bo.numero
    FROM "{_SCHEMA}".bling_orders bo
    WHERE bo.numero = ANY(:numeros)
      AND bo.situacao = :em_aberto
      AND NOT EXISTS (
          SELECT 1 FROM "{_SCHEMA}".nf_nota n WHERE n.pedido_bling = bo.numero
      )
      AND NOT EXISTS (
          SELECT 1 FROM "{_SCHEMA}".nf_faturamento f
          WHERE f.pedido_bling = bo.numero
            AND (lower(btrim(coalesce(f.status_faturamento, ''))) = 'ok'
                 OR btrim(coalesce(f.status_etiqueta, '')) <> '')
      )
      AND NOT EXISTS (
          SELECT 1 FROM "{_SCHEMA}".nf_etiqueta_arquivo e WHERE e.pedido_bling = bo.numero
      )
    """  # noqa: S608 — o schema vem de DATABASE_SCHEMA (config)
)


async def _na_fila(session: AsyncSession, *, falho_vivo: bool = True) -> set[str]:
    """Pedidos com comando vivo na fila da NF (qualquer etapa): pendente, em execução e — com
    `falho_vivo` — o falho que o recuperador ainda devolve à fila (a mesma planilha, "como hoje").
    Uma consulta (os números ficam num JSONB)."""
    vivo = NfCommand.status.in_(("pending", "claimed"))
    if falho_vivo:
        corte = datetime.now(UTC) - _RETRY_JANELA
        vivo = vivo | (
            (NfCommand.status == "failed")
            & (NfCommand.attempts < _MAX_TENTATIVAS)
            & NfCommand.completed_at.is_not(None)
            & (NfCommand.completed_at >= corte)
        )
    rows = (await session.execute(select(NfCommand.numeros).where(vivo))).scalars().all()
    return {str(n) for arr in rows for n in (arr or [])}


async def elegiveis(
    session: AsyncSession, numeros: Iterable[str], *, falho_vivo: bool = True
) -> set[str]:
    """Item 6: dos `numeros`, os que a regra pode segurar — Em aberto (6), sem nota, sem
    etiqueta e sem comando vivo na fila. Duas consultas.

    `falho_vivo=False` (Enfileirar e Gerar planilha à mão, que sempre montam planilha NOVA): só o
    comando pendente ou em execução conta como vivo. O falho com tentativa sobrando não livra o
    pedido "erro" da regra (M-302, item 3: "Vale também para o Em aberto com erro") — senão o
    clique à mão montaria a planilha nova sem a conferência até o recuperador devolver o falho."""
    nums = sorted({str(n) for n in numeros if n})
    if not nums:
        return set()
    abertos = set(
        (await session.execute(_ELEGIVEIS_SQL, {"numeros": nums, "em_aberto": SITUACAO_EM_ABERTO}))
        .scalars()
        .all()
    )
    if not abertos:
        return set()
    return abertos - await _na_fila(session, falho_vivo=falho_vivo)


# ---------------------------------------------------------------- 7. o bloqueio de cada pedido


@dataclass(frozen=True)
class Bloqueio:
    """O que a regra diz de um pedido: `modo` "ativo" (segura) ou "observar" (só mostra) e as
    faltas desse modo (no "ativo", só as das chaves em "ativo")."""

    modo: str
    faltas: tuple[Falta, ...]

    @property
    def textos(self) -> Textos:
        # Um bloqueio sempre tem falta (`bloqueio_do_pedido`); o vazio é só defesa.
        return textos(self.faltas) or Textos("", "")

    @property
    def texto(self) -> str:
        return self.textos.curto

    @property
    def texto_longo(self) -> str:
        return self.textos.longo

    @property
    def skus(self) -> list[str]:
        """Os códigos com falta, A–Z, sem repetir."""
        return sorted({f.sku for f in self.faltas}, key=_ordem)

    def painel(self) -> dict[str, Any]:
        """O campo `bloqueio` da linha do Painel da NF (M-302, item 6)."""
        return {"modo": self.modo, "texto": self.texto, "skus": self.skus}


def bloqueio_do_pedido(faltas: Iterable[Falta], modos: Modos) -> Bloqueio | None:
    """Item 7: alguma falta numa chave em "ativo" → bloqueado (o texto só traz essas); senão,
    alguma em "observar" → só mostra; senão (ou só em "desligado") → None."""
    faltas = _ordenar(faltas)
    for m in (ATIVO, OBSERVAR):
        do_modo = tuple(f for f in faltas if modos.de(f.tipo) == m)
        if do_modo:
            return Bloqueio(m, do_modo)
    return None


@dataclass(frozen=True)
class Avaliacao:
    """O resultado de `avaliar` para uma passada."""

    modos: Modos  # os que valeram (a chave abaixo do seu mínimo já vem "desligado")
    bloqueios: Mapping[str, Bloqueio] = field(default_factory=dict)
    falhou: bool = False
    # Os mínimos que desligaram uma chave, na ordem DUIMP, NCM: "Só N produtos com DUIMP (mínimo
    # 300)." (M-308) e "Só N produtos com NCM (mínimo 300)."
    avisos: tuple[str, ...] = ()
    # Os pedidos que a regra conferiu de fato (os do item 6: Em aberto, sem nota, sem etiqueta e
    # fora da fila). Vazio quando nada foi conferido (chaves desligadas, falha).
    avaliados: frozenset[str] = frozenset()

    @property
    def aviso(self) -> str | None:
        """Os avisos dos mínimos num texto só (None = nenhum). Quem não grava mais nada
        (nf_segurar_duimp_ncm.Separacao.avisou) olha este campo para gravar o sino."""
        return " ".join(self.avisos) or None

    @property
    def bloqueados(self) -> set[str]:
        """Os pedidos que a regra segura (alguma falta em "ativo")."""
        return {n for n, b in self.bloqueios.items() if b.modo == ATIVO}

    def bloqueio(self, numero: str) -> Bloqueio | None:
        return self.bloqueios.get(str(numero))


class FonteVaziaError(RuntimeError):
    """Uma fonte da regra está toda vazia no banco: ninguém pode ser segurado (item 9)."""


def _hora_brt() -> str:
    return datetime.now(UTC).astimezone(_BRT).strftime("%Y-%m-%dT%H")


async def avisar_falha(session: AsyncSession) -> bool:
    """Item 9: o aviso da falha no sino (ADM), até um por hora. Nunca levanta."""
    from app.services.alerts import avisar_administradores

    return await avisar_administradores(
        TITULO_FALHOU,
        MENSAGEM_FALHOU,
        payload={"origem": "nf_falta_duimp_ncm"},
        dedupe_key=f"nf_falta_duimp_ncm:falhou:{_hora_brt()}",
        session=session,
    )


async def _avisar_minimo(session: AsyncSession, tipo: str, produtos: int) -> bool:
    """Itens 8 (NCM) e M-308 (DUIMP): o mínimo no sino (ADM), até um por hora para cada chave."""
    from app.services.alerts import avisar_administradores

    return await avisar_administradores(
        texto_minimo(tipo, produtos),
        None,
        payload={"origem": "nf_falta_duimp_ncm", f"produtos_com_{tipo}": produtos},
        dedupe_key=f"nf_falta_duimp_ncm:minimo_{tipo}:{_hora_brt()}",
        session=session,
    )


async def avisar_minimo_ncm(session: AsyncSession, produtos_com_ncm: int) -> bool:
    """Item 8: "Só N produtos com NCM (mínimo 300)." no sino (ADM), até um por hora."""
    return await _avisar_minimo(session, TIPO_NCM, produtos_com_ncm)


async def avisar_minimo_duimp(session: AsyncSession, produtos_com_duimp: int) -> bool:
    """M-308: "Só N produtos com DUIMP (mínimo 300)." no sino (ADM), até um por hora."""
    return await _avisar_minimo(session, TIPO_DUIMP, produtos_com_duimp)


async def avaliar(
    session: AsyncSession,
    numeros: Iterable[str],
    *,
    modos: Modos | None = None,
    avisar: bool = True,
    falho_vivo: bool = True,
) -> Avaliacao:
    """A regra inteira para os `numeros` de uma passada: as chaves, os mínimos (DUIMP e NCM), as
    fontes, os pedidos do item 6, os itens e as faltas — e o bloqueio de cada pedido.

    Chaves desligadas (como nascem): devolve vazio SEM consulta nenhuma; a chave desligada não
    conta o seu mínimo. Chave abaixo do seu mínimo: vale "desligado" (log; em "ativo", o sino até
    um por hora); a outra segue. Erro ao ler, ou a composição toda vazia: ninguém é segurado
    (`falhou`) e, com `avisar`, o aviso da falha no sino (até um por hora). A leitura roda num
    SAVEPOINT da sessão de quem chama: a falha não deixa a transação dele abortada.
    `avisar=False` (o GET do Painel, que não grava): nada vai ao sino. `falho_vivo=False` (os
    caminhos à mão, que montam planilha nova): ver `elegiveis`."""
    modos = modos or modos_em_vigor()
    if modos.desligadas:
        return Avaliacao(modos)
    nums = sorted({str(n) for n in numeros if n})
    avisos: list[str] = []
    no_sino: list[tuple[str, int]] = []  # (tipo, quantos): a chave em "ativo" desligada pelo mínimo
    try:
        async with session.begin_nested():
            fts = await fontes(
                session,
                contar_duimp=modos.duimp != DESLIGADO,
                contar_ncm=modos.ncm != DESLIGADO,
            )
            abaixo = (
                (TIPO_DUIMP, fts.duimp_abaixo_do_minimo, fts.produtos_com_duimp),
                (TIPO_NCM, fts.ncm_abaixo_do_minimo, fts.produtos_com_ncm),
            )
            for tipo, abaixo_do_minimo, quantos in abaixo:
                if not abaixo_do_minimo:
                    continue
                quantos = quantos or 0
                avisos.append(texto_minimo(tipo, quantos))
                logger.warning(
                    f"nf_exigir_{tipo}_abaixo_do_minimo",
                    **{f"produtos_com_{tipo}": quantos},
                    minimo=minimo(tipo),
                    modo=modos.de(tipo),
                )
                if modos.de(tipo) == ATIVO:
                    no_sino.append((tipo, quantos))
                modos = replace(modos, **{tipo: DESLIGADO})
            if modos.desligadas:
                resultado = Avaliacao(modos, avisos=tuple(avisos))
            else:
                if vazias := fts.vazias():
                    raise FonteVaziaError(", ".join(vazias))
                alvo = await elegiveis(session, nums, falho_vivo=falho_vivo)
                itens = await itens_dos_pedidos(session, alvo)
                faltas = await faltas_por_pedido(session, itens, tipos=modos.tipos_ligados)
                bloqueios = {
                    n: b for n, fs in faltas.items() if (b := bloqueio_do_pedido(fs, modos))
                }
                resultado = Avaliacao(
                    modos, bloqueios, avisos=tuple(avisos), avaliados=frozenset(alvo)
                )
    except Exception as exc:  # noqa: BLE001 — a regra nunca segura ninguém por erro
        if isinstance(exc, FonteVaziaError):
            logger.error("nf_falta_duimp_ncm_fonte_vazia", fontes=str(exc))
        else:
            logger.exception("nf_falta_duimp_ncm_falhou")
        if avisar:
            await avisar_falha(session)
        return Avaliacao(modos, falhou=True)
    if avisar:
        for tipo, quantos in no_sino:
            await _avisar_minimo(session, tipo, quantos)
    return resultado
