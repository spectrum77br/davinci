"""M-278 (02/12/2026): o NCM do produto na nota do faturador.

Pedido do dono: "Como o faturador usa essas duas informações [DUIMP e NCM], eles devem buscar essas
informações dentro do produto." Regra dita junto: NCM no produto agora e na nota só depois do ok do
contador, faturador por faturador. Só o NCM.

A ESCOLHA "NCM da nota" (`nf_faturador.ncm_fonte`, NF › Cadastros › Faturador):
* vazio = "NCM padrão (fixo)": a nota como sempre (o `ncm` do faturador);
* 'importacao' = "NCM do produto de importação": fica como está, SEM efeito (sai o NCM padrão);
* 'produto' = "NCM do produto" (esta mudança). Nasce DESLIGADA: publicar não liga ninguém (sem
  carga e sem migration: `ncm_fonte` é texto sem trava no banco, conferido no pg18 em 02/12) e o
  faturador novo nasce em "NCM padrão (fixo)". Outro valor: 422 (routers/nf).

COM 'produto', o NCM de cada linha (`NfLinha.ncm`, services/nf_emissao):
1. o do produto vendido: `produto_regras.ncm` (M-273) pelo código do item do pedido SEM a tag
   (`sku_base`: dg053.sp e dg053.ci são o mesmo produto). Nunca pelo código fixo do faturador
   (a001, e3, m200), que só troca o SKU da linha;
2. em branco: o NCM padrão do faturador;
3. os dois em branco: vazio, como hoje.
Sai no formato do NCM padrão: 8517.13.00 (o banco guarda só os 8 algarismos).
KIT ("a+b", ou sem "+" como b002.12.18): uma linha, um NCM — o digitado no PRÓPRIO kit (a chave
`sku_base` do código inteiro, dg115+a003+a004); em branco, o NCM padrão. Nunca o da peça.

AVISOS (sem travar: o pedido segue): "[código] sem NCM no produto: saiu com o NCM padrão." e, sem
os dois, "[código] sem NCM no produto e no faturador." Saem junto dos pulados, no formato deles
({numero, motivo}: o número do pedido e o texto) e no mesmo campo dos avisos da DUIMP (M-284,
`nf_emissao_gerar.ResultadoGeracao.avisos`): headers da planilha, resposta do Enfileirar e, nos
robôs (enfileiramento automático e recuperação de órfãos), só no log.

M-305 (02/12/2026), COM O BLOQUEIO DO NCM LIGADO (chave nf_exigir_ncm em "ativo" com 300 ou mais
produtos com NCM, services/nf_falta_duimp_ncm): o pedido Em aberto com produto sem NCM (o kit: sem
NCM próprio e com peça sem NCM) é segurado ANTES de chegar aqui, pela trava da M-302
(services/nf_segurar_duimp_ncm) — sem os avisos acima; no lugar, os do bloqueio (Painel e sino).
Aqui nada muda: não há trava nova, e o kit leva o NCM dele ou o padrão com o aviso, nunca o da
peça (cadastrar a peça libera o pedido, não muda o NCM da nota do kit). Bloqueio desligado
("desligado", "observar", valor errado, abaixo do mínimo, falha ao ler) e pedido que a regra não
segura: como acima. Testes: tests/test_nf_ncm_bloqueio.py.

ATÉ ONDE CHEGA: o NCM por linha fica na transformação (`NfLinha.ncm`). As planilhas (a de 41
colunas e a do Upseller) não têm coluna de NCM e o comando ao robô da nota leva o NCM padrão do
faturador (routers/nf, /agent/lease) — sem mudança aqui. Levar o NCM de cada linha até a nota é o
item 7 do pedido (equipe: o robô está fora deste repositório). Por isso a opção fica escondida na
tela (trava NCM_PRODUTO_NA_TELA em pages/nf-cadastros.vue) até o item 7 funcionar.

LEITURA EM LOTE: a lista de tags e uma consulta em `produto_regras` para todos os códigos. Não lê
nem escreve na Importação (import_products) nem no cadastro fiscal do ERP.

CONFERÊNCIA (GET /api/nf-cadastro/faturadores/{id}/conferencia-ncm, só administrador, só leitura):
um Excel do faturador para o contador, com todos os produtos ativos (simples e kits), A–Z pelo
código: Código | Descrição | NCM padrão | NCM do produto | NCM que sairia | Situação. "NCM que
sairia" é o da regra acima (o faturador com "NCM do produto"); a Situação compara só os números:
"Igual", "Diferente" ou "Sem NCM no produto". Vazio: "—". Até o item 7, "NCM que sairia" é o que a
nota levaria com a escolha ligada; a nota de verdade ainda sai com o NCM padrão.
"""

from __future__ import annotations

import io
import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.utils import get_column_letter
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Product, ProdutoRegra
from app.services import produto_ncm as pncm
from app.services.nf_emissao import usa_ncm_do_produto
from app.services.pricing.estoque_linha import produto_ativo
from app.services.produto_regras import sku_base
from app.services.rentabilidade_xlsx import _header
from app.services.sku_tag_envio import tags_de_envio

VAZIO = "—"
XLSX_MEDIA = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

COLUNAS = ["Código", "Descrição", "NCM padrão", "NCM do produto", "NCM que sairia", "Situação"]
_LARGURAS = [26, 60, 14, 16, 16, 20]

IGUAL = "Igual"
DIFERENTE = "Diferente"
SEM_NCM = "Sem NCM no produto"

_NAO_DIGITO = re.compile(r"\D+")


def _codigo(sku: object) -> str:
    """O código do item como a nota e o aviso usam: sem espaços em volta."""
    return str(sku or "").strip()


def _digitos(ncm: str | None) -> str:
    return _NAO_DIGITO.sub("", ncm or "")


async def ncm_por_sku(session: AsyncSession, skus: Iterable[object]) -> dict[str, str]:
    """Código (sem espaços em volta) → NCM do produto (os 8 algarismos), pela chave `sku_base`.

    Em lote: a lista de tags e UMA consulta. Código sem NCM no produto (ou sem registro) fica de
    fora. O kit acha o registro do kit inteiro (nunca o da peça)."""
    por_base: dict[str, set[str]] = {}
    codigos = {c for c in (_codigo(s) for s in skus) if c}
    if not codigos:
        return {}
    tags = await tags_de_envio(session)
    for c in codigos:
        if b := sku_base(c, tags):
            por_base.setdefault(b, set()).add(c)
    if not por_base:
        return {}
    rows = (
        await session.execute(
            select(ProdutoRegra.sku_base, ProdutoRegra.ncm).where(
                ProdutoRegra.sku_base.in_(sorted(por_base)),
                ProdutoRegra.ncm.is_not(None),
            )
        )
    ).all()
    out: dict[str, str] = {}
    for base, ncm in rows:
        if oito := pncm.valido(ncm):
            for c in por_base[base]:
                out[c] = oito
    return out


# --------------------------------------------------------------- M-301: a falta de NCM

# A conferência da falta de NCM (services/nf_falta_duimp_ncm, pedido M-301) passa por esta mesma
# porta: ela só quer saber SE o produto tem NCM (e quantos têm), para segurar o pedido sem ele. O
# NCM continua fora da nota e da etiqueta.


async def ncm_por_chave(session: AsyncSession, chaves: Iterable[str]) -> dict[str, str]:
    """Chave do produto (o código sem a tag, como `sku_base` já calculou) → NCM do produto (os 8
    algarismos). UMA consulta; chave sem NCM (ou sem registro) fica de fora."""
    bases = sorted({c for c in chaves if c})
    if not bases:
        return {}
    rows = (
        await session.execute(
            select(ProdutoRegra.sku_base, ProdutoRegra.ncm).where(
                ProdutoRegra.sku_base.in_(bases),
                ProdutoRegra.ncm.is_not(None),
            )
        )
    ).all()
    return {base: oito for base, ncm in rows if (oito := pncm.valido(ncm))}


async def produtos_com_ncm(session: AsyncSession) -> int:
    """Quantos produtos (chaves) têm NCM — o CHECK do banco garante os 8 algarismos. Uma
    consulta."""
    return int(
        await session.scalar(
            select(func.count()).select_from(ProdutoRegra).where(ProdutoRegra.ncm.is_not(None))
        )
        or 0
    )


def aviso(codigo: str, padrao: str | None) -> str:
    """O aviso do item sem NCM no produto (textos do pedido M-278)."""
    codigo = codigo or VAZIO
    if (padrao or "").strip():
        return f"{codigo} sem NCM no produto: saiu com o NCM padrão."
    return f"{codigo} sem NCM no produto e no faturador."


@dataclass(frozen=True)
class NcmDoProduto:
    """O NCM do produto dos itens de uma emissão (lido uma vez, em lote)."""

    por_sku: Mapping[str, str]

    def do_item(self, regra: object, sku: object) -> str | None:
        """O NCM que o item leva ao motor (`ItemPedido.ncm`): com "NCM do produto", o do produto
        (8517.13.00) ou None; sem a escolha, None — como sempre foi."""
        if not usa_ncm_do_produto(regra):
            return None
        return pncm.formatar(self.por_sku.get(_codigo(sku)))

    def avisos(self, regra: object, skus: Iterable[object]) -> list[str]:
        """Os avisos dos itens sem NCM no produto, sem repetir e na ordem (só com a escolha)."""
        if not usa_ncm_do_produto(regra):
            return []
        padrao = getattr(regra, "ncm", None)
        out: list[str] = []
        for s in skus:
            c = _codigo(s)
            if c not in self.por_sku and (texto := aviso(c, padrao)) not in out:
                out.append(texto)
        return out


async def carregar(
    session: AsyncSession, faturadores: Iterable[object], skus: Iterable[object]
) -> NcmDoProduto:
    """O NCM do produto dos `skus`, só se algum dos `faturadores` ligou "NCM do produto". Nenhum
    ligado (o dia em que foi ao ar): nem consulta, e a nota sai igual a hoje."""
    if not any(usa_ncm_do_produto(f) for f in faturadores):
        return NcmDoProduto({})
    return NcmDoProduto(await ncm_por_sku(session, skus))


# --------------------------------------------------------------- a conferência do contador


@dataclass(frozen=True)
class LinhaConferencia:
    codigo: str
    descricao: str
    ncm_padrao: str
    ncm_produto: str
    ncm_sairia: str
    situacao: str

    def celulas(self) -> tuple[str, ...]:
        return (
            self.codigo,
            self.descricao,
            self.ncm_padrao,
            self.ncm_produto,
            self.ncm_sairia,
            self.situacao,
        )


def situacao(padrao: str | None, produto: str | None) -> str:
    """Compara só os números: "Igual", "Diferente" ou "Sem NCM no produto"."""
    if not _digitos(produto):
        return SEM_NCM
    return IGUAL if _digitos(padrao) == _digitos(produto) else DIFERENTE


def linha_conferencia(
    codigo: str, descricao: str | None, padrao: str | None, produto: str | None
) -> LinhaConferencia:
    """Uma linha do Excel. `produto` = os 8 algarismos (ou None); `padrao` = o do faturador."""
    padrao_txt = (padrao or "").strip()
    produto_txt = pncm.formatar(produto) or ""
    return LinhaConferencia(
        codigo=codigo,
        descricao=(descricao or "").strip() or VAZIO,
        ncm_padrao=padrao_txt or VAZIO,
        ncm_produto=produto_txt or VAZIO,
        ncm_sairia=produto_txt or padrao_txt or VAZIO,
        situacao=situacao(padrao_txt, produto_txt),
    )


async def conferencia(session: AsyncSession, ncm_padrao: str | None) -> list[LinhaConferencia]:
    """Todos os produtos ATIVOS do Estoque (situação 'A' ou vazia; simples e kits), um por
    código (o mais recente, se repetir), A–Z pelo código. Só lê."""
    rows = (
        await session.execute(
            select(Product.sku, Product.name, Product.situacao).order_by(
                Product.updated_at.desc()
            )
        )
    ).all()
    produtos: dict[str, tuple[str, str | None]] = {}
    for sku, nome, sit in rows:
        codigo = _codigo(sku)
        if codigo and produto_ativo(sit) and codigo.lower() not in produtos:
            produtos[codigo.lower()] = (codigo, nome)
    ncm = await ncm_por_sku(session, (c for c, _ in produtos.values()))
    linhas = [
        linha_conferencia(codigo, nome, ncm_padrao, ncm.get(codigo))
        for codigo, nome in produtos.values()
    ]
    return sorted(linhas, key=lambda ln: (ln.codigo.lower(), ln.codigo))


def _texto(ws, linha: int, coluna: int, valor: str) -> None:
    """Sempre texto (um valor com "=" não vira fórmula); caractere de controle sai."""
    cell = ws.cell(linha, coluna, ILLEGAL_CHARACTERS_RE.sub("", valor))
    cell.data_type = "s"


def planilha(linhas: list[LinhaConferencia]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Conferência NCM"
    _header(ws, 1, COLUNAS)
    for i, ln in enumerate(linhas, start=2):
        for j, valor in enumerate(ln.celulas(), start=1):
            _texto(ws, i, j, valor)
    for j, largura in enumerate(_LARGURAS, start=1):
        ws.column_dimensions[get_column_letter(j)].width = largura
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(COLUNAS))}{max(1, len(linhas) + 1)}"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def nome_arquivo(faturador: str | None) -> str:
    """conferencia_ncm_<nome do faturador sem acento>.xlsx (só letras, números e "_")."""
    texto = unicodedata.normalize("NFKD", faturador or "").encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "_", texto.lower()).strip("_") or "faturador"
    return f"conferencia_ncm_{slug}.xlsx"
