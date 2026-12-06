"""EAN digitado no cadastro do produto (M-186, migration 0533).

Pedido M-186 do dono (30/11/2026, aprovado na Prévia 60): o EAN do cadastro do Produtos 2 passa a
ser digitado pelo administrador, como o Modelo (M-142), guardado em `produto_regras.ean` pelo
código sem a tag de envio (`sku_base`): vale em todas as tags; o kit tem o seu. Em branco, vale o
da linha da Tabela de Preços, pela regra de hoje do ERP (erp_local/price_table.py: `_line_code` e
`_ean_for`).

* `limpar` — a validação (a mesma da tela): tira espaços e hífens; só algarismos; 8, 12, 13 ou 14
  dígitos; dígito verificador GS1 (`flex_gtin.valido`, que também recusa tudo zero). Devolve só os
  algarismos, ou None para vazio (apaga o digitado).
* `ean_da_linha` — o EAN que a linha da Tabela de Preços dá ao código (a linha guarda um EAN só ou
  "dg052: 7908…, dg053: 7908…").
* `efetivo` — o que a caixa mostra: o digitado, senão o da linha; e a origem ("digitado", "linha"
  ou None).
* `repetidos` / `aviso_repetido` — os OUTROS códigos (por `sku_base`, ativos, inativos ou excluídos
  no Bling: toda a tabela `products`) cujo EAN que vale é o mesmo: o digitado deles ou, sem
  digitado, o da linha que o ERP acha para o código. O PUT grava assim mesmo e avisa (o salvado
  z… pode ter o EAN da mala normal).

Nada daqui vai para a nota (o GTIN do ERP), para a Tabela de Preços ou para os anúncios.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import PricingProduct, Product, ProdutoRegra
from app.services.flex_gtin import valido as gtin_valido
from app.services.produto_regras import sku_base

MSG_FORMATO = "EAN inválido: use só números, com 8, 12, 13 ou 14 dígitos. Nada foi gravado."
MSG_DIGITO = "EAN inválido: o último número (dígito verificador) não confere. Nada foi gravado."
# Quantos códigos o aviso de repetido cita (depois, " e mais N").
AVISO_MAX = 3

_TIRAR = re.compile(r"[\s-]+")
_DIGITOS = re.compile(r"[0-9]+")


class EanInvalidoError(ValueError):
    """O EAN digitado não serve; a mensagem é a da tela."""


def so_digitos(texto: Any) -> str:
    """O texto sem espaços e sem hífens ("7908 8559-04746" → "790885904746")."""
    return _TIRAR.sub("", str(texto or ""))


def limpar(v: Any) -> str | None:
    """O EAN como a pessoa digitou → só os algarismos; vazio (None, "" ou só espaços) → None.

    Recusa (EanInvalidoError com a mensagem exata da tela): o que não é só algarismos depois de
    tirar espaços e hífens, ou não tem 8, 12, 13 ou 14 dígitos (MSG_FORMATO); o dígito verificador
    GS1 que não confere ou tudo zero (MSG_DIGITO)."""
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, (str, int)):
        raise EanInvalidoError(MSG_FORMATO)
    texto = str(v)
    if not texto.strip():
        return None
    limpo = so_digitos(texto)
    if not _DIGITOS.fullmatch(limpo) or len(limpo) not in (8, 12, 13, 14):
        raise EanInvalidoError(MSG_FORMATO)
    if not gtin_valido(limpo):
        raise EanInvalidoError(MSG_DIGITO)
    return limpo


# --------------------------------------------------------------- o EAN da linha (regra do ERP)


def _familia(sku: Any) -> str:
    """erp_local/price_table.family: dg053.sp → dg053; b005.20+a075 → b005."""
    return str(sku or "").split("+")[0].split(".")[0].strip().lower()


def codigos(valor: Any) -> list[str]:
    """erp_local/price_table._codes: "dg052,dg053, DG054" → ["dg052", "dg053", "dg054"]."""
    return [c.strip().lower() for c in str(valor or "").split(",") if c.strip()]


def _candidatos(sku: Any) -> tuple[str, str]:
    inteiro = str(sku or "").strip().lower()
    return inteiro, inteiro.split("+")[0].strip()


def codigo_na_linha(codigos_da_linha: Sequence[str], sku: Any) -> str:
    """O código mais específico do SKU que a linha lista (erp_local/price_table._line_code numa
    linha só): o SKU inteiro (linha de kit), o SKU antes do "+" (tamanho da Mala "b005.20",
    voltagem do Eletro "uaf001m1.110") ou a família (dg053.sp → dg053)."""
    lista = set(codigos_da_linha)
    for c in _candidatos(sku):
        if c in lista:
            return c
    return _familia(sku)


def ean_do_codigo(bruto: Any, codigo: str) -> str:
    """erp_local/price_table._ean_for: o campo EAN da linha guarda um EAN só ou
    "dg052: 7908…, dg053: 7908…"."""
    texto = str(bruto or "").strip()
    if ":" not in texto:
        return texto
    for parte in texto.split(","):
        nome, _, valor = parte.partition(":")
        if nome.strip().lower() == codigo:
            return valor.strip()
    return ""


def ean_da_linha(linha: PricingProduct | None, sku: Any) -> str:
    """O EAN que a linha da Tabela de Preços (a que o ERP acha para o SKU) dá ao código; "" sem
    linha ou sem EAN para ele."""
    if linha is None:
        return ""
    return ean_do_codigo(linha.ean, codigo_na_linha(codigos(linha.sku), sku))


@dataclass(frozen=True)
class Efetivo:
    valor: str | None
    origem: str | None  # "digitado" | "linha" | None


def efetivo(digitado: str | None, da_linha: str | None) -> Efetivo:
    """O que a caixa EAN mostra: o digitado, senão o da linha, senão nada."""
    if digitado:
        return Efetivo(digitado, "digitado")
    if da_linha and da_linha.strip():
        return Efetivo(da_linha.strip(), "linha")
    return Efetivo(None, None)


# --------------------------------------------------------------- repetido


@dataclass(frozen=True)
class Repetido:
    sku_base: str
    nome: str | None


async def repetidos(
    session: AsyncSession, base: str, ean: str, tags: Sequence[str]
) -> list[Repetido]:
    """Os OUTROS códigos (um por `sku_base`, A–Z) cujo EAN que vale é `ean`.

    O EAN que vale de cada código: o digitado do `sku_base` dele; sem digitado, o da linha da
    Tabela de Preços que o ERP acha para o SKU (todas as linhas, como a cópia do ERP; a mesma
    regra de `codigo_na_linha`, sobre todas elas, e, para um código listado em duas linhas, a
    escolha do índice do ERP: a ativa antes da inativa — M-526 — e, entre elas, a última pelo id;
    importacao_estoque.indice_de_linhas). Os códigos são os da tabela `products` (o Bling: ativos,
    inativos e excluídos) e os `sku_base` com EAN digitado. O nome é o do produto do código (o
    ativo primeiro, depois A–Z pelo SKU); sem produto, None."""
    alvo = so_digitos(ean)
    if not alvo:
        return []
    digitados: dict[str, str] = {
        b: so_digitos(e)
        for b, e in (
            await session.execute(
                select(ProdutoRegra.sku_base, ProdutoRegra.ean).where(ProdutoRegra.ean.is_not(None))
            )
        ).all()
    }
    # código → o campo EAN da linha que o lista (a que o índice do ERP escolhe).
    from app.services.importacao_estoque import indice_de_linhas

    linhas = (
        await session.execute(
            select(
                PricingProduct.id, PricingProduct.sku, PricingProduct.is_active, PricingProduct.ean
            ).order_by(PricingProduct.id)
        )
    ).all()
    ean_da: dict[str, str | None] = {str(i): e for i, _, _, e in linhas}
    indice: dict[str, str | None] = {
        c: ean_da[i] for c, i in indice_de_linhas((i, s, a) for i, s, a, _ in linhas).items()
    }
    achados: dict[str, list[tuple[bool, str, str]]] = {}
    lista_tags = list(tags)
    for sku, nome, situacao in (
        await session.execute(select(Product.sku, Product.name, Product.situacao))
    ).all():
        b = sku_base(sku, lista_tags)
        if not b or b == base:
            continue
        if b in digitados:
            vale = digitados[b]
        else:
            inteiro, antes_do_mais = _candidatos(sku)
            codigo = next((c for c in (inteiro, antes_do_mais) if c in indice), _familia(sku))
            vale = so_digitos(ean_do_codigo(indice[codigo], codigo)) if codigo in indice else ""
        if vale == alvo:
            achados.setdefault(b, []).append((situacao != "A", str(sku).lower(), nome or ""))
    for b, e in digitados.items():
        if b != base and e == alvo:
            achados.setdefault(b, [])
    out: list[Repetido] = []
    for b in sorted(achados):
        produtos = sorted(achados[b])
        nome = produtos[0][2].strip() if produtos and produtos[0][2].strip() else None
        out.append(Repetido(b, nome))
    return out


def aviso_repetido(lista: Sequence[Repetido]) -> str | None:
    """ "Atenção: o mesmo EAN está em b026.24 (Mala Chanfrada M3 tamanho 24 - Prata)." Até 3
    códigos (A–Z); depois, " e mais N". Sem repetido, None."""
    if not lista:
        return None
    nomes = [f"{r.sku_base} ({r.nome})" if r.nome else r.sku_base for r in lista[:AVISO_MAX]]
    resto = len(lista) - len(nomes)
    if resto:
        texto = ", ".join(nomes) + f" e mais {resto}"
    elif len(nomes) == 1:
        texto = nomes[0]
    else:
        texto = ", ".join(nomes[:-1]) + " e " + nomes[-1]
    return f"Atenção: o mesmo EAN está em {texto}."
