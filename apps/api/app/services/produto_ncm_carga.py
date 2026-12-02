"""M-273 parte B — carga ÚNICA: o NCM e a DUIMP da Importação vão para o produto do Estoque, com o
relatório em Excel para o contador. Rodada pela equipe, em dois passos: CONFERIR e GRAVAR.

Pedido do dono (02/12/2026, Prévias 74 e 75): "Todas as informações referentes a [DUIMP] e NCM
transfira para os campos dentro da tabela de produto".

DE ONDE VEM:
* a Importação: cada linha de `import_products` (445 em 02/12; `ncm` e `duimp`, texto livre);
* o produto: `produto_regras` pelo código sem a tag (`sku_base`: dg053.ci → dg053), as colunas
  `ncm` (M-273, migration 0550) e `duimp_padrao` (M-74);
* o Estoque e o cadastro fiscal: o CSV de produtos do ERP (GET /api/erp-local/products.csv; colunas
  Código, Descrição, Situação e NCM), pedido ao serviço `erp` pela rede interna
  (`settings.erp_interno_url`, como services/produto_cadastros), ou um arquivo com esse CSV
  (`--cadastro-fiscal`). Sem ele, a carga PARA (nada é lido nem gravado): o relatório sem o
  cadastro fiscal diria "Sem NCM no cadastro fiscal" em tudo.

REGRAS (item 5 a 7 do pedido):
1. Cada linha da Importação vai para o código sem a tag. Só preenche `ncm` e `duimp_padrao`
   VAZIOS, pelas regras do PUT /api/produto-regras/{sku} (services/produto_ncm.limpar e
   schemas/segments._limpar_duimp_padrao: o que fica gravado é o mesmo que o PUT gravaria). Nunca
   troca nem apaga valor; a Importação fica igual. Código sem registro em `produto_regras`: a
   linha nasce, como no PUT.
2. Não grava, e o relatório diz o motivo:
   - "NCM inválido": a Importação não tem 8 algarismos (ou é todo zero);
   - "DUIMP inválida": o PUT recusaria (mais de 75 letras, "|", caractere que a etiqueta não
     imprime);
   - "Valores diferentes entre tags": duas linhas da Importação com o mesmo código sem a tag e
     valores (válidos) diferentes — vale para o NCM e para a DUIMP, cada um por si;
   - "Código fora do Estoque": nenhum produto do Estoque (não excluído) tem o mesmo código sem a
     tag (dg087.pi vale, pelo dg087.ci).
3. CONFERIR só lê (conexão com `default_transaction_read_only=on`: o banco recusa qualquer
   escrita) e escreve o Excel. GRAVAR relê tudo, trava as linhas de `produto_regras` dos códigos
   (`FOR UPDATE`), grava numa transação só e escreve o outro Excel; erro no meio = nada gravado.
   Rodar de novo só preenche o vazio (duas vezes = uma).
4. NOTA IGUAL: a nota e a etiqueta leem a DUIMP da Importação antes da do produto
   (nf_emissao_gerar._duimp_por_sku), e o NCM do produto não é lido por ninguém. O GRAVAR confere
   isso: calcula a DUIMP da nota/etiqueta de todos os códigos do Estoque com o código sem a tag
   (ou uma peça) carregado, antes e depois de gravar, na mesma transação; qualquer diferença
   desfaz tudo e diz quais códigos mudariam.
O Histórico (Sistema › Histórico) não mostra a carga: ele registra pedidos de pessoas (como as
cargas de Cor/Condição e da M-210). `atualizado_por` fica vazio e `atualizado_em` = agora.

RELATÓRIO (item 8): uma linha por linha da Importação, A–Z pelo código: Código | Descrição (a do
Estoque) | NCM da Importação | NCM já no produto | NCM do cadastro fiscal | DUIMP da Importação |
DUIMP já no produto | Situação. NCM como 8517.13.00 e a DUIMP como fica no produto (o inválido
sai como foi digitado); vazio "—". O Excel não aceita caractere de controle (o que a etiqueta não
imprime, numa DUIMP inválida, ou um que veio na Descrição): no relatório ele vira "�".
"Já no produto" é o que o produto tinha ANTES deste passo. A Situação junta com " · " os motivos
acima e "NCM carregado", "NCM já no produto", "Sem NCM na Importação", "Sem NCM no cadastro
fiscal", "NCM diferente do cadastro fiscal" (o NCM do produto — o que já estava, senão o desta
linha da Importação — diferente do cadastro fiscal do MESMO código), "DUIMP carregada", "DUIMP já
no produto" e "Sem DUIMP na Importação"; no CONFERIR, "NCM a carregar" e "DUIMP a carregar". Uma
segunda aba ("Resumo") traz o passo, a hora e as contas.

DESFAZER (só com o OK do dono): o Excel do GRAVAR lista o que entrou ("NCM carregado", "DUIMP
carregada"); no banco, por código, `UPDATE produto_regras SET ncm = NULL WHERE sku_base = '…' AND
ncm = '…'` (e o mesmo para `duimp_padrao`).

Uso (dentro do container da API, DEPOIS do deploy com a migration 0550):
    docker compose -f docker-compose.yml -f docker-compose.prod.yml exec -T api \\
        uv run --no-sync python -m app.services.produto_ncm_carga --conferir \\
        --saida /data/uploads/m273_ncm_conferir.xlsx
    docker compose -f docker-compose.yml -f docker-compose.prod.yml exec -T api \\
        uv run --no-sync python -m app.services.produto_ncm_carga --gravar \\
        --saida /data/uploads/m273_ncm_gravado.xlsx

  --conferir                 só o relatório (nada é gravado)
  --gravar                   grava (só com o OK do dono) e escreve o relatório do que entrou
  --saida ARQUIVO.xlsx       onde escrever o Excel (não pode existir)
  --cadastro-fiscal ARQUIVO  o CSV de produtos do ERP, em vez de pedir ao serviço erp
"""

# ruff: noqa: T201

from __future__ import annotations

import argparse
import asyncio
import contextlib
import csv
import io
import os
import re
import sys
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet
from sqlalchemy import ColumnElement, case, func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.config import get_settings
from app.models import ImportProduct, Product, ProdutoRegra
from app.schemas.segments import _limpar_duimp_padrao
from app.services import produto_ncm as pncm
from app.services.produto_regras import base_valida, sku_base
from app.services.rentabilidade_xlsx import _header
from app.services.sku_tag_envio import tags_de_envio

_SP = ZoneInfo("America/Sao_Paulo")

# Os textos do relatório (item 6 e item 8 do pedido).
FORA_DO_ESTOQUE = "Código fora do Estoque"
DIFERENTES = "Valores diferentes entre tags"
NCM_INVALIDO = "NCM inválido"
DUIMP_INVALIDA = "DUIMP inválida"
NCM_CARREGADO = "NCM carregado"
NCM_A_CARREGAR = "NCM a carregar"
NCM_JA = "NCM já no produto"
SEM_NCM = "Sem NCM na Importação"
SEM_NCM_FISCAL = "Sem NCM no cadastro fiscal"
NCM_DIFERENTE_FISCAL = "NCM diferente do cadastro fiscal"
DUIMP_CARREGADA = "DUIMP carregada"
DUIMP_A_CARREGAR = "DUIMP a carregar"
DUIMP_JA = "DUIMP já no produto"
SEM_DUIMP = "Sem DUIMP na Importação"
SEPARADOR = " · "
VAZIO = "—"
# O caractere de controle (\x00–\x08, \x0b, \x0c, \x0e–\x1f), que o Excel não aceita, no relatório.
CONTROLE = "�"  # "�"
COLUNAS = (
    "Código",
    "Descrição",
    "NCM da Importação",
    "NCM já no produto",
    "NCM do cadastro fiscal",
    "DUIMP da Importação",
    "DUIMP já no produto",
    "Situação",
)
LARGURAS = (16, 60, 18, 18, 22, 60, 60, 70)

# O serviço erp, pela rede interna (como services/produto_cadastros): a API se apresenta como uma
# pessoa comum (papel "user"), que só lê. Cabeçalho HTTP: só ASCII.
ROTA_CSV = "/api/erp-local/products.csv"
ATOR_ERP = "davinci-api/carga-ncm"
TIMEOUT_ERP = 120.0
EXCLUIDO = "deleted"
# O GRAVAR espera no máximo isto por uma linha de `produto_regras` travada por outra gravação.
ESPERA_TRAVA = "10s"


class CargaError(Exception):
    """A carga parou antes de gravar (ou desfez tudo): a mensagem vai para a tela como veio."""


class NotaMudariaError(CargaError):
    """Gravar mudaria a DUIMP da nota/etiqueta de algum código: nada foi gravado."""


# --------------------------------------------------------------- o cadastro do ERP


@dataclass(frozen=True)
class ProdutoErp:
    sku: str  # como veio, sem os espaços das pontas
    descricao: str
    situacao: str  # active / inactive / deleted ("" = o CSV não tem a coluna)
    ncm: str  # só os algarismos ("" = sem NCM no cadastro fiscal)


@dataclass
class CadastroErp:
    """Os produtos do CSV do ERP, pelo código em minúsculas."""

    por_sku: dict[str, ProdutoErp] = field(default_factory=dict)

    def fiscal(self, sku: str) -> str | None:
        """O NCM do cadastro fiscal do MESMO código (qualquer situação), ou None."""
        p = self.por_sku.get(_chave(sku))
        return p.ncm if p is not None and p.ncm else None


def _chave(sku: str | None) -> str:
    return (sku or "").strip().lower()


def _sem_protecao(v: str) -> str:
    """O CSV do ERP põe um apóstrofo na frente do valor que começa com =, +, - ou @ (para o
    Excel não ler como fórmula): tira."""
    if v.startswith("'") and v[1:].lstrip().startswith(("=", "+", "-", "@")):
        return v[1:]
    return v


def ler_csv(texto: str) -> CadastroErp:
    """O CSV de produtos do ERP (separado por ";", UTF-8, com ou sem BOM) → `CadastroErp`. Precisa
    das colunas Código e NCM; Descrição e Situação, se houver. O mesmo código duas vezes: vale o
    não excluído."""
    leitor = csv.reader(io.StringIO(texto.lstrip("﻿")), delimiter=";")
    cabecalho = next(leitor, None) or []
    indice = {c.strip().casefold(): i for i, c in enumerate(cabecalho)}
    i_cod, i_ncm = indice.get("código"), indice.get("ncm")
    if i_cod is None or i_ncm is None:
        raise CargaError(
            "O CSV do cadastro fiscal não tem as colunas Código e NCM (é o CSV de produtos do "
            "ERP, separado por ponto e vírgula)."
        )
    i_desc, i_sit = indice.get("descrição"), indice.get("situação")

    def _col(linha: list[str], i: int | None) -> str:
        return _sem_protecao(linha[i]).strip() if i is not None and i < len(linha) else ""

    cad = CadastroErp()
    for linha in leitor:
        sku = _col(linha, i_cod)
        if not sku:
            continue
        p = ProdutoErp(
            sku=sku,
            descricao=_col(linha, i_desc),
            situacao=_col(linha, i_sit).casefold(),
            ncm=re.sub(r"[^0-9]", "", _col(linha, i_ncm)),
        )
        atual = cad.por_sku.get(_chave(sku))
        if atual is None or (atual.situacao == EXCLUIDO and p.situacao != EXCLUIDO):
            cad.por_sku[_chave(sku)] = p
    return cad


async def buscar_csv_do_erp(transport: httpx.AsyncBaseTransport | None = None) -> str:
    """O CSV de produtos do serviço erp, pela rede interna. Sem resposta boa: `CargaError`."""
    url = get_settings().erp_interno_url.rstrip("/") + ROTA_CSV
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_ERP, transport=transport) as client:
            r = await client.get(url, headers={"X-ERP-Actor": ATOR_ERP, "X-ERP-Role": "user"})
    except httpx.HTTPError as e:
        raise CargaError(
            f"Não consegui ler o cadastro fiscal do ERP ({type(e).__name__}). Rode de novo ou "
            "passe --cadastro-fiscal com o CSV de produtos do ERP. Nada foi gravado."
        ) from e
    if r.status_code != 200:
        raise CargaError(
            f"O ERP respondeu {r.status_code} ao CSV de produtos. Rode de novo ou passe "
            "--cadastro-fiscal com o CSV de produtos do ERP. Nada foi gravado."
        )
    return r.content.decode("utf-8-sig")


# --------------------------------------------------------------- o plano


@dataclass(frozen=True)
class ItemImportacao:
    categoria: str
    sku: str
    ncm: str | None
    duimp: str | None


@dataclass(frozen=True)
class NoProduto:
    """O que o produto (sku_base) já tem."""

    ncm: str | None = None
    duimp: str | None = None


@dataclass
class Linha:
    """Uma linha do relatório (uma linha da Importação)."""

    item: ItemImportacao
    base: str | None
    no_estoque: bool
    descricao: str | None
    ncm_limpo: str | None  # os 8 algarismos, se válido
    ncm_invalido: bool
    duimp_limpa: str | None  # como o PUT gravaria, se válida
    duimp_invalida: bool
    ncm_produto: str | None  # o que o produto tinha antes deste passo
    duimp_produto: str | None
    ncm_fiscal: str | None
    situacao: list[str] = field(default_factory=list)

    @property
    def codigo(self) -> str:
        return self.item.sku.strip()

    def celulas(self) -> tuple[str, ...]:
        ncm_imp = (
            pncm.formatar(self.ncm_limpo)
            if self.ncm_limpo
            else (self.item.ncm or "").strip() or None
        )
        return (
            self.codigo,
            self.descricao or VAZIO,
            ncm_imp or VAZIO,
            pncm.formatar(self.ncm_produto) or VAZIO,
            pncm.formatar(self.ncm_fiscal) or VAZIO,
            # A válida como o produto recebe (o PUT junta os espaços: um \x1c no meio vira espaço).
            self.duimp_limpa or (self.item.duimp or "").strip() or VAZIO,
            self.duimp_produto or VAZIO,
            SEPARADOR.join(self.situacao),
        )


@dataclass
class Plano:
    linhas: list[Linha]
    ncm: dict[str, str]  # sku_base → NCM a gravar
    duimp: dict[str, str]  # sku_base → DUIMP a gravar
    departamento: dict[tuple[str, str], str]  # (campo, sku_base) → categoria de onde veio
    gravado: bool

    @property
    def bases(self) -> set[str]:
        return set(self.ncm) | set(self.duimp)

    def totais(self) -> Counter:
        t: Counter = Counter()
        t["Linhas da Importação"] = len(self.linhas)
        t["Produtos (código sem a tag)"] = len({ln.base for ln in self.linhas if ln.base})
        verbo_ncm = NCM_CARREGADO if self.gravado else NCM_A_CARREGAR
        verbo_duimp = DUIMP_CARREGADA if self.gravado else DUIMP_A_CARREGAR
        t[f"{verbo_ncm} (produtos)"] = len(self.ncm)
        for cat, n in sorted(Counter(self.departamento[("ncm", b)] for b in self.ncm).items()):
            t[f"{verbo_ncm} (produtos) — {cat}"] = n
        t[f"{verbo_duimp} (produtos)"] = len(self.duimp)
        for cat, n in sorted(Counter(self.departamento[("duimp", b)] for b in self.duimp).items()):
            t[f"{verbo_duimp} (produtos) — {cat}"] = n
        for ln in self.linhas:
            for parte in ln.situacao:
                t[f"Linhas: {parte}"] += 1
        return t


def _duimp(v: str | None) -> tuple[str | None, bool]:
    """(a DUIMP como o PUT gravaria, inválida?) — vazia = (None, False)."""
    try:
        return _limpar_duimp_padrao(v), False
    except ValueError:
        return None, True


def _descricao(sku: str, base: str | None, estoque: Mapping[str, list[ProdutoErp]]) -> str | None:
    """A Descrição do Estoque: a do mesmo código; sem ele, a de outra tag do mesmo produto (a
    ativa primeiro, depois A–Z pelo código)."""
    if base is None or base not in estoque:
        return None
    candidatos = estoque[base]
    mesmo = [p for p in candidatos if _chave(p.sku) == _chave(sku)]
    if mesmo and mesmo[0].descricao:
        return mesmo[0].descricao
    for p in sorted(candidatos, key=lambda p: (p.situacao != "active", _chave(p.sku))):
        if p.descricao:
            return p.descricao
    return None


def _unico(valores: Iterable[str | None]) -> tuple[str | None, bool]:
    """(o valor, se for um só; tem valores diferentes?) — vazios não contam."""
    distintos = sorted({v for v in valores if v})
    if len(distintos) == 1:
        return distintos[0], False
    return None, len(distintos) > 1


def planejar(
    itens: Sequence[ItemImportacao],
    regras: Mapping[str, NoProduto],
    cadastro: CadastroErp,
    tags: Sequence[str],
    *,
    gravado: bool,
) -> Plano:
    """O que a carga grava e o relatório, sem tocar no banco. `regras` = o que cada sku_base já
    tem; `gravado` = os textos do GRAVAR ("carregado") em vez dos do CONFERIR ("a carregar")."""
    estoque: dict[str, list[ProdutoErp]] = {}
    for p in cadastro.por_sku.values():
        if p.situacao == EXCLUIDO:
            continue
        if (b := base_valida(p.sku, tags)) is not None:
            estoque.setdefault(b, []).append(p)

    linhas: list[Linha] = []
    for item in itens:
        base = base_valida(item.sku, tags)
        ncm_limpo = pncm.valido(item.ncm)
        duimp_limpa, duimp_invalida = _duimp(item.duimp)
        tem = regras.get(base, NoProduto()) if base is not None else NoProduto()
        linhas.append(
            Linha(
                item=item,
                base=base,
                no_estoque=base is not None and base in estoque,
                descricao=_descricao(item.sku, base, estoque),
                ncm_limpo=ncm_limpo,
                ncm_invalido=bool((item.ncm or "").strip()) and ncm_limpo is None,
                duimp_limpa=duimp_limpa,
                duimp_invalida=duimp_invalida,
                ncm_produto=tem.ncm or None,
                # Só espaços conta como vazio (o mesmo btrim do comando que grava).
                duimp_produto=(tem.duimp or "").strip(" ") or None,
                ncm_fiscal=cadastro.fiscal(item.sku),
            )
        )
    linhas.sort(key=lambda ln: (ln.codigo.casefold(), ln.codigo, ln.item.categoria))

    por_base: dict[str, list[Linha]] = {}
    for ln in linhas:
        if ln.base is not None and ln.no_estoque:
            por_base.setdefault(ln.base, []).append(ln)
    ncm: dict[str, str] = {}
    duimp: dict[str, str] = {}
    departamento: dict[tuple[str, str], str] = {}
    ncm_divergente: set[str] = set()
    duimp_divergente: set[str] = set()
    for base, ls in por_base.items():
        valor, divergente = _unico(ln.ncm_limpo for ln in ls)
        if divergente:
            ncm_divergente.add(base)
        elif valor is not None and not ls[0].ncm_produto:
            ncm[base] = valor
            departamento[("ncm", base)] = next(
                ln.item.categoria for ln in ls if ln.ncm_limpo == valor
            )
        valor, divergente = _unico(ln.duimp_limpa for ln in ls)
        if divergente:
            duimp_divergente.add(base)
        elif valor is not None and not ls[0].duimp_produto:
            duimp[base] = valor
            departamento[("duimp", base)] = next(
                ln.item.categoria for ln in ls if ln.duimp_limpa == valor
            )

    for ln in linhas:
        base = ln.base or ""
        ln.situacao = _situacao(
            ln,
            carrega_ncm=ln.ncm_limpo is not None and ncm.get(base) == ln.ncm_limpo,
            carrega_duimp=ln.duimp_limpa is not None and duimp.get(base) == ln.duimp_limpa,
            ncm_divergente=ln.base in ncm_divergente,
            duimp_divergente=ln.base in duimp_divergente,
            gravado=gravado,
        )
    return Plano(linhas, ncm, duimp, departamento, gravado)


def _situacao(
    ln: Linha,
    *,
    carrega_ncm: bool,
    carrega_duimp: bool,
    ncm_divergente: bool,
    duimp_divergente: bool,
    gravado: bool,
) -> list[str]:
    partes: list[str] = []
    if not ln.no_estoque:
        partes.append(FORA_DO_ESTOQUE)
    # NCM
    if not (ln.item.ncm or "").strip():
        partes.append(SEM_NCM)
    elif ln.ncm_invalido:
        partes.append(NCM_INVALIDO)
    if ln.ncm_produto:
        partes.append(NCM_JA)
    elif ln.no_estoque and ln.ncm_limpo:
        if ncm_divergente:
            partes.append(DIFERENTES)
        elif carrega_ncm:
            partes.append(NCM_CARREGADO if gravado else NCM_A_CARREGAR)
    if not ln.ncm_fiscal:
        partes.append(SEM_NCM_FISCAL)
    else:
        referencia = ln.ncm_produto or ln.ncm_limpo
        if referencia and referencia != ln.ncm_fiscal:
            partes.append(NCM_DIFERENTE_FISCAL)
    # DUIMP
    if not (ln.item.duimp or "").strip():
        partes.append(SEM_DUIMP)
    elif ln.duimp_invalida:
        partes.append(DUIMP_INVALIDA)
    if ln.duimp_produto:
        partes.append(DUIMP_JA)
    elif ln.no_estoque and ln.duimp_limpa:
        if duimp_divergente:
            partes.append(DIFERENTES)
        elif carrega_duimp:
            partes.append(DUIMP_CARREGADA if gravado else DUIMP_A_CARREGAR)
    return list(dict.fromkeys(partes))


# --------------------------------------------------------------- o banco


async def ler_importacao(session: AsyncSession) -> list[ItemImportacao]:
    rows = (
        await session.execute(
            select(
                ImportProduct.categoria, ImportProduct.sku, ImportProduct.ncm, ImportProduct.duimp
            ).order_by(ImportProduct.sku, ImportProduct.categoria, ImportProduct.id)
        )
    ).all()
    return [ItemImportacao(c or "", s or "", n, d) for c, s, n, d in rows]


async def ler_regras(
    session: AsyncSession, bases: Iterable[str], *, travar: bool = False
) -> dict[str, NoProduto]:
    """O NCM e a DUIMP que cada código sem a tag já tem. `travar`: `FOR UPDATE` (o PUT do mesmo
    código espera o commit), na ordem da chave."""
    lista = sorted(set(bases))
    if not lista:
        return {}
    q = (
        select(ProdutoRegra.sku_base, ProdutoRegra.ncm, ProdutoRegra.duimp_padrao)
        .where(ProdutoRegra.sku_base.in_(lista))
        .order_by(ProdutoRegra.sku_base)
    )
    if travar:
        q = q.with_for_update()
    return {b: NoProduto(n, d) for b, n, d in (await session.execute(q)).all()}


def _vazio(coluna: ColumnElement) -> ColumnElement[bool]:
    """A coluna de texto vazia: NULL ou só espaços."""
    return func.nullif(func.btrim(coluna), "").is_(None)


async def gravar_base(session: AsyncSession, base: str, ncm: str | None, duimp: str | None) -> None:
    """Um comando só: cria a linha do produto ou preenche o NCM/DUIMP VAZIOS (nunca troca o que
    já tem). NÃO faz commit."""
    novo = pg_insert(ProdutoRegra).values(
        sku_base=base, ncm=ncm, duimp_padrao=duimp, atualizado_por=None
    )
    vem = novo.excluded
    await session.execute(
        novo.on_conflict_do_update(
            index_elements=[ProdutoRegra.sku_base],
            set_={
                "ncm": case((ProdutoRegra.ncm.is_(None), vem.ncm), else_=ProdutoRegra.ncm),
                "duimp_padrao": case(
                    (
                        _vazio(ProdutoRegra.duimp_padrao) & vem.duimp_padrao.is_not(None),
                        vem.duimp_padrao,
                    ),
                    else_=ProdutoRegra.duimp_padrao,
                ),
                "atualizado_por": None,
                "atualizado_em": func.now(),
            },
            where=(ProdutoRegra.ncm.is_(None) & vem.ncm.is_not(None))
            | (_vazio(ProdutoRegra.duimp_padrao) & vem.duimp_padrao.is_not(None)),
        )
    )


def skus_da_nota(plano: Plano, codigos: Iterable[str], tags: Sequence[str]) -> set[str]:
    """Os códigos (minúsculos) cuja DUIMP da nota/etiqueta a carga poderia mexer: os da Importação
    e os `codigos` (o Estoque e os produtos do DaVinci) com o código sem a tag carregado, e os kits
    com uma peça carregada."""
    bases = plano.bases
    out = {_chave(ln.item.sku) for ln in plano.linhas if ln.base in bases}
    for chave in {_chave(c) for c in codigos}:
        pecas = [p for p in chave.split("+") if p.strip()]
        if sku_base(chave, tags) in bases or any(sku_base(p, tags) in bases for p in pecas):
            out.add(chave)
    return {s for s in out if s}


async def duimp_da_nota(session: AsyncSession, skus: set[str]) -> dict[str, str]:
    """A DUIMP que a nota e a etiqueta levam hoje para cada código (a mesma função das duas)."""
    from app.services import nf_emissao_gerar as nf

    return await nf._duimp_por_sku(session, skus)


async def gravar(
    session: AsyncSession, itens: Sequence[ItemImportacao], cadastro: CadastroErp
) -> Plano:
    """O GRAVAR, sem o commit: trava, planeja com o que está no banco travado, grava e confere
    (o que ficou no produto e a nota igual). Qualquer problema: `CargaError` (quem chama desfaz).

    `produto_regras` é tabela quente: a trava de cada linha espera no máximo `ESPERA_TRAVA`
    (alguém gravando o mesmo produto no cadastro); passou disso, o banco desiste e nada fica."""
    await session.execute(text(f"SET LOCAL lock_timeout = '{ESPERA_TRAVA}'"))
    tags = await tags_de_envio(session)
    bases = {b for it in itens if (b := base_valida(it.sku, tags)) is not None}
    plano = planejar(
        itens, await ler_regras(session, bases, travar=True), cadastro, tags, gravado=True
    )
    davinci = (await session.execute(select(Product.sku).where(Product.sku.is_not(None)))).scalars()
    skus = skus_da_nota(plano, [*cadastro.por_sku, *davinci], tags)
    antes = await duimp_da_nota(session, skus)
    for base in sorted(plano.bases):
        await gravar_base(session, base, plano.ncm.get(base), plano.duimp.get(base))
    depois = await ler_regras(session, plano.bases)
    mudaram = sorted(
        b
        for b in plano.bases
        if (b in plano.ncm and depois.get(b, NoProduto()).ncm != plano.ncm[b])
        or (b in plano.duimp and depois.get(b, NoProduto()).duimp != plano.duimp[b])
    )
    if mudaram:
        raise CargaError(
            "Alguém gravou nestes produtos durante a carga: "
            + ", ".join(mudaram)
            + ". Nada foi gravado. Rode de novo."
        )
    nota = await duimp_da_nota(session, skus)
    diferentes = sorted(s for s in skus if antes.get(s) != nota.get(s))
    if diferentes:
        raise NotaMudariaError(
            "A carga mudaria a DUIMP da nota/etiqueta de: "
            + ", ".join(diferentes)
            + ". Nada foi gravado."
        )
    return plano


# --------------------------------------------------------------- o Excel


def _texto(ws: Worksheet, linha: int, coluna: int, valor: str) -> None:
    """Sempre texto: um valor que começa com "=" não vira fórmula. O caractere de controle (o
    openpyxl recusa a célula inteira) vira `CONTROLE`, para a pessoa ver onde ele está."""
    cell = ws.cell(linha, coluna, ILLEGAL_CHARACTERS_RE.sub(CONTROLE, valor))
    cell.data_type = "s"


def montar_planilha(plano: Plano, quando: datetime) -> Workbook:
    wb = Workbook()
    ws = wb.active
    ws.title = "NCM e DUIMP"
    _header(ws, 1, COLUNAS)
    for i, ln in enumerate(plano.linhas, start=2):
        for j, valor in enumerate(ln.celulas(), start=1):
            _texto(ws, i, j, valor)
    for j, largura in enumerate(LARGURAS, start=1):
        ws.column_dimensions[get_column_letter(j)].width = largura
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(COLUNAS))}{max(1, len(plano.linhas) + 1)}"

    resumo = wb.create_sheet("Resumo")
    passo = "GRAVAR — o que entrou no produto" if plano.gravado else "CONFERIR — nada foi gravado"
    _texto(resumo, 1, 1, "Carga do NCM e da DUIMP da Importação para o produto (M-273)")
    _texto(resumo, 2, 1, passo)
    _texto(resumo, 3, 1, quando.astimezone(_SP).strftime("%d/%m/%Y %H:%M"))
    for i, (nome, n) in enumerate(plano.totais().items(), start=5):
        _texto(resumo, i, 1, nome)
        resumo.cell(i, 2, n)
    resumo.column_dimensions["A"].width = 60
    return wb


def salvar_planilha(plano: Plano, quando: datetime, destino: Path) -> None:
    """Monta e escreve o Excel ANTES de qualquer commit (o CONFERIR não grava; o GRAVAR escreve
    antes do commit). Não deu (disco cheio, valor que o Excel recusa…): `CargaError` com "Nada foi
    gravado" e o arquivo pela metade é apagado."""
    try:
        montar_planilha(plano, quando).save(destino)
    except Exception as e:
        with contextlib.suppress(OSError):
            destino.unlink()
        motivo = ILLEGAL_CHARACTERS_RE.sub(CONTROLE, str(e))
        raise CargaError(
            f"Não consegui escrever o Excel ({type(e).__name__}: {motivo}). Nada foi gravado."
        ) from e


# --------------------------------------------------------------- rodar


def _engine_so_leitura() -> AsyncEngine:
    """A conexão do CONFERIR: o banco recusa qualquer escrita (default_transaction_read_only)."""
    s = get_settings()
    return create_async_engine(
        s.database_url,
        pool_size=1,
        max_overflow=0,
        connect_args={
            "server_settings": {
                "application_name": f"{s.app_name}-m273-conferir",
                "default_transaction_read_only": "on",
            }
        },
    )


def conferir_saida(saida: Path) -> None:
    """O Excel vai para um arquivo novo .xlsx numa pasta que existe (antes de ler ou gravar)."""
    if saida.suffix.lower() != ".xlsx":
        raise CargaError("--saida precisa terminar em .xlsx.")
    if saida.exists():
        raise CargaError(f"O arquivo {saida} já existe: escolha outro nome.")
    if not saida.parent.is_dir():
        raise CargaError(f"A pasta {saida.parent} não existe.")


def imprimir(plano: Plano, saida: Path, escrever: Callable[[str], None] = print) -> None:
    escrever(
        "GRAVADO: NCM e DUIMP da Importação no produto"
        if plano.gravado
        else "CONFERIR: nada foi gravado (para gravar, --gravar com o OK do dono)"
    )
    for nome, n in plano.totais().items():
        escrever(f"  {nome}: {n}")
    escrever(f"Relatório: {saida}")


async def rodar(
    session: AsyncSession,
    *,
    gravar_agora: bool,
    cadastro: CadastroErp,
    saida: Path,
    escrever: Callable[[str], None] = print,
    quando: datetime | None = None,
) -> Plano:
    """CONFERIR (só lê e escreve o Excel) ou GRAVAR (uma transação só; o Excel é escrito antes do
    commit, num arquivo de passagem, e só ganha o nome final depois dele). Erro: desfaz tudo."""
    conferir_saida(saida)
    quando = quando or datetime.now(_SP)
    itens = await ler_importacao(session)
    if not gravar_agora:
        tags = await tags_de_envio(session)
        bases = {b for it in itens if (b := base_valida(it.sku, tags)) is not None}
        plano = planejar(itens, await ler_regras(session, bases), cadastro, tags, gravado=False)
        await session.rollback()
        salvar_planilha(plano, quando, saida)
        imprimir(plano, saida, escrever)
        return plano
    passagem = saida.with_name(saida.name + ".parcial")
    try:
        plano = await gravar(session, itens, cadastro)
        salvar_planilha(plano, quando, passagem)
        await session.commit()
    except BaseException:
        await session.rollback()
        with contextlib.suppress(OSError):
            passagem.unlink()
        raise
    os.replace(passagem, saida)
    imprimir(plano, saida, escrever)
    return plano


def _argumentos(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="produto_ncm_carga",
        description="M-273: o NCM e a DUIMP da Importação vão para o produto (conferir/gravar).",
    )
    modo = p.add_mutually_exclusive_group(required=True)
    modo.add_argument("--conferir", action="store_true", help="só o relatório (nada é gravado)")
    modo.add_argument("--gravar", action="store_true", help="grava (só com o OK do dono)")
    p.add_argument("--saida", required=True, metavar="ARQUIVO.xlsx", help="o Excel (arquivo novo)")
    p.add_argument(
        "--cadastro-fiscal",
        metavar="ARQUIVO.csv",
        help="o CSV de produtos do ERP, em vez de pedir ao serviço erp",
    )
    return p.parse_args(argv)


async def _rodar(args: argparse.Namespace) -> int:
    import app.db as _db

    saida = Path(args.saida)
    try:
        conferir_saida(saida)
        if args.cadastro_fiscal:
            try:
                texto = Path(args.cadastro_fiscal).read_bytes().decode("utf-8-sig")
            except (OSError, UnicodeDecodeError) as e:
                raise CargaError(f"Não consegui ler {args.cadastro_fiscal}: {e}") from e
        else:
            texto = await buscar_csv_do_erp()
        cadastro = ler_csv(texto)
        if args.gravar:
            async with _db.SessionLocal() as session:
                await rodar(session, gravar_agora=True, cadastro=cadastro, saida=saida)
            return 0
        engine = _engine_so_leitura()
        try:
            async with async_sessionmaker(engine, expire_on_commit=False)() as session:
                await rodar(session, gravar_agora=False, cadastro=cadastro, saida=saida)
        finally:
            await engine.dispose()
    except CargaError as e:
        print(str(e), file=sys.stderr)
        return 1
    except DBAPIError as e:
        print(
            f"O banco recusou ({type(e.orig).__name__}: {e.orig}). Nada foi gravado. Rode de novo.",
            file=sys.stderr,
        )
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    return asyncio.run(_rodar(_argumentos(argv)))


if __name__ == "__main__":
    sys.exit(main())
