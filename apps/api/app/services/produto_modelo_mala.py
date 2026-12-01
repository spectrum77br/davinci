"""O Modelo NOSSO da mala e os dados da China dela (Produtos 2, 30/11/2026).

Pedido do Eduardo (prévia aprovada em 30/11/2026). A mala traz tudo no nome: "Mala Lisa M2 tamanho
18 - Roxa (DT - DTLG014 - DT17)" = modelo NOSSO "Lisa M2", tamanho 18, cor Roxa, fornecedor DT
(dtluggage), modelo da CHINA DTLG014 e cor da CHINA DT17. A lista do Produtos 2 mostra o modelo
nosso numa coluna (desde a M-212, a "Produto modelo"; antes, a Modelo) e, clicando nele, abre a
caixinha com Modelo China, Cor China e Fornecedor.

* `linha_da_mala(nome)` — o modelo nosso (a "linha": Lisa M2, Mista M5, Seta P5…) lido do NOME do
  produto (`parece_mala` diz quem é mala pelo nome). Foi a base da carga de 30/11
  (scripts/produto_modelo_mala_carga), que gravava esse nome no Modelo DIGITADO; esse roteiro está
  APOSENTADO desde a M-210 (01/12/2026: só avisa e não grava nada). Desde então o modelo nosso da
  mala é o PRODUTO MODELO (`produto_regras.produto_modelo_id`, um nome de Cadastros › Produtos
  modelo do centro Mala, com a classificação na frente: "M2 Lisa"), gravado pela carga
  scripts/produto_modelo_carga_m210 (o digitado dos 16 nomes vira o Produto modelo e é
  esvaziado), e o Modelo da tela é o "Modelo do certificado": sem certificado fica vazio
  (services/produto_certificado.modelo_do_produto) — não mostra mais o digitado da mala.
* Os dados da China moram na Importação (`import_products`: fornecedor, modelo_china, cor_china),
  por código. `carregar_china` lê TUDO de uma vez (uma consulta, não uma por produto) e
  `DadosChina.do_produto(sku)` responde:
    1. a linha do PRÓPRIO código (sem olhar maiúsculas nem espaços em volta);
    2. senão, HERDA da família (`certificacao_produto.familia`: o código cortado no primeiro "+" e
       no primeiro "." — b002.12.18, b002.12.18+a075+bp003+a076 e o "Kit 6 Malas" b002 são da
       família b002, a das malas b002.8 … b002.24), só quando TODAS as linhas da família com dado
       da China dizem o mesmo modelo, a mesma cor e o mesmo fornecedor (sem olhar maiúsculas,
       espaços e hífens: "DT-LG014" = "dtlg014"). Se divergem, nada é herdado.
  Linha sem modelo E sem cor da China não diz nada (celular, eletro). O "acessorios" e o
  "mochila" que a Importação põe no modelo dos acessórios e das mochilas são o nome da categoria,
  não um modelo: a linha inteira não conta (acessório e mochila não ganham caixinha, mesmo com a
  cor preenchida).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ImportProduct
from app.services.certificacao_produto import familia

# --------------------------------------------------------------- o modelo nosso, pelo nome

# "Mala …", "Malas …", "Kit Malas …" ou "Kit 6 Malas …"; depois o NOME da linha (uma a quatro
# palavras só de letras; "tamanho" e "Polegadas" já são do tamanho) e o CÓDIGO do modelo, que
# fecha a linha: letras + número (M1…M6, P1…P8, ME1, ME2…).
_LINHA = re.compile(
    r"^\s*(?:kit\s+(?:\d+\s+)?)?malas?\s+"
    r"(?P<nome>(?:(?!(?:tamanho|polegadas)\b)[^\W\d_]+\s+){1,4}?)"
    r"(?P<codigo>[a-z]{1,3}\d{1,2})(?!\w)",
    re.IGNORECASE,
)
# Só o começo: o nome é de mala (ou de kit de malas), tenha ou não a linha.
_PARECE_MALA = re.compile(r"^\s*(?:kit\s+(?:\d+\s+)?)?malas?\s", re.IGNORECASE)


def parece_mala(nome: str | None) -> bool:
    """O nome começa como o de uma mala: "Mala …", "Kit Malas …", "Kit 6 Malas …" (a carga usa
    para listar as malas cujo nome não diz a linha)."""
    return _PARECE_MALA.match(str(nome or "")) is not None


def linha_da_mala(nome: str | None) -> str | None:
    """O modelo NOSSO que o nome da mala diz, ou None quando o nome não tem a linha.

    "Mala Lisa M2 tamanho 18 - Roxa (DT - DTLG014 - DT17)" → "Lisa M2";
    "Kit Malas Lisa M2 tamanho 12.18 Polegadas - Roxa" → "Lisa M2"; "Kit 6 Malas Lisa M2 - Branco"
    → "Lisa M2"; "Mala Brilho Listrada P1 tamanho 14 - Preto (…)" → "Brilho Listrada P1";
    "Kit Malas sinal P8 tamanho 16.20 Polegadas - Azul" → "Sinal P8" e "MALA LISA M2 TAMANHO 18"
    → "Lisa M2" (cada palavra com a inicial maiúscula e o resto minúsculo; o código, maiúsculo);
    "Mala dt Executivo ME2 tamanho 20 - Preto (…)" → "Executivo ME2" (o "dt" solto do começo é o
    fornecedor). Sem o código do modelo ("Mala Chanfrada tamanho 26 - Coral"), só com o código
    ("Kit 4 Malas M4 tamanho 10.12.20.24 Polegadas - Preto") ou sem ser mala ("Balança de Mala",
    "Kit 2 Rodinha Omaska", "Mochila - Bege") → None."""
    m = _LINHA.match(str(nome or ""))
    if m is None:
        return None
    palavras = m["nome"].split()
    if palavras and palavras[0].casefold() == "dt":
        palavras = palavras[1:]
    if not palavras:
        return None
    return " ".join(p[:1].upper() + p[1:].lower() for p in palavras) + " " + m["codigo"].upper()


# --------------------------------------------------------------- os dados da China

# Como a tela escreve o fornecedor (a Importação guarda "dtluggage" e "omaska").
FORNECEDORES = {"dtluggage": "DT Luggage", "omaska": "Omaska"}
# O nome da categoria no lugar do modelo (os acessórios e as mochilas na Importação): não é
# modelo, e a linha não é de mala.
_NAO_E_MODELO = frozenset({"acessorios", "acessórios", "mochila", "mochilas"})

ORIGEM_EXATO = "exato"
ORIGEM_FAMILIA = "familia"
ORIGEM_DIVERGE = "diverge"


def chave(v: object) -> str:
    """Para comparar: sem maiúsculas, sem espaços e sem hífens ("DT-LG014" = "dtlg014";
    "Grey Blue" = "grey blue")."""
    return re.sub(r"[\s\-]+", "", str(v or "")).casefold()


def _limpo(v: object) -> str | None:
    return " ".join(str(v or "").split()) or None


def nome_do_fornecedor(v: object) -> str | None:
    """dtluggage → "DT Luggage"; omaska → "Omaska"; outro fornecedor, como está guardado."""
    texto = _limpo(v)
    return None if texto is None else FORNECEDORES.get(chave(texto), texto)


@dataclass(frozen=True)
class China:
    """O que a Importação sabe da mala: como está guardado (só sem espaços sobrando)."""

    modelo: str | None
    cor: str | None
    fornecedor: str | None

    @property
    def chave(self) -> tuple[str, str, str]:
        return (chave(self.modelo), chave(self.cor), chave(self.fornecedor))

    def out(self) -> dict[str, str | None]:
        return {
            "modelo": self.modelo,
            "cor": self.cor,
            "fornecedor": nome_do_fornecedor(self.fornecedor),
        }


def china_da_linha(fornecedor: object, modelo_china: object, cor_china: object) -> China | None:
    """Uma linha de `import_products` → o dado da China dela, ou None quando ela não diz nem o
    modelo nem a cor (o fornecedor sozinho não basta) ou quando o "modelo" é o nome da categoria
    (acessório, mochila: não é mala)."""
    modelo = _limpo(modelo_china)
    if modelo is not None and chave(modelo) in _NAO_E_MODELO:
        return None
    cor = _limpo(cor_china)
    if modelo is None and cor is None:
        return None
    return China(modelo, cor, _limpo(fornecedor))


@dataclass(frozen=True)
class ChinaDoProduto:
    """`origem`: "exato" (a linha do próprio código), "familia" (herdado) ou "diverge" (as linhas
    não concordam: nada herdado); None = a Importação não tem dado da China para ele."""

    china: China | None
    origem: str | None

    def out(self) -> dict[str, str | None] | None:
        return self.china.out() if self.china is not None else None


def _a_que_concordam(dados: list[China]) -> China | None:
    """Uma só resposta (a primeira, em ordem) quando todas dizem o mesmo; senão None."""
    if len({d.chave for d in dados}) != 1:
        return None
    return min(dados, key=lambda d: (d.modelo or "", d.cor or "", d.fornecedor or ""))


@dataclass(frozen=True)
class DadosChina:
    """Os dados da China de toda a Importação, prontos para responder por código. Valor None =
    as linhas daquele código (ou daquela família) não concordam."""

    por_sku: Mapping[str, China | None]
    por_familia: Mapping[str, China | None]

    def do_produto(self, sku: str | None) -> ChinaDoProduto:
        codigo = str(sku or "").strip().lower()
        for origem, mapa, k in (
            (ORIGEM_EXATO, self.por_sku, codigo),
            (ORIGEM_FAMILIA, self.por_familia, familia(codigo)),
        ):
            if k and k in mapa:
                china = mapa[k]
                return ChinaDoProduto(china, origem if china is not None else ORIGEM_DIVERGE)
        return ChinaDoProduto(None, None)


def indexar(linhas: Iterable[tuple[object, object, object, object]]) -> DadosChina:
    """(sku, fornecedor, modelo_china, cor_china) de cada linha da Importação → `DadosChina`.
    Função pura (a carga e os testes rodam sem banco)."""
    do_sku: dict[str, list[China]] = {}
    da_familia: dict[str, list[China]] = {}
    for sku, fornecedor, modelo_china, cor_china in linhas:
        codigo = str(sku or "").strip().lower()
        china = china_da_linha(fornecedor, modelo_china, cor_china)
        if not codigo or china is None:
            continue
        do_sku.setdefault(codigo, []).append(china)
        da_familia.setdefault(familia(codigo), []).append(china)
    return DadosChina(
        {k: _a_que_concordam(v) for k, v in do_sku.items()},
        {k: _a_que_concordam(v) for k, v in da_familia.items() if k},
    )


async def carregar_china(session: AsyncSession) -> DadosChina:
    """Uma consulta só: as linhas da Importação que dizem o modelo ou a cor da China."""
    tem = [
        func.btrim(func.coalesce(coluna, "")) != ""
        for coluna in (ImportProduct.modelo_china, ImportProduct.cor_china)
    ]
    linhas = (
        await session.execute(
            select(
                ImportProduct.sku,
                ImportProduct.fornecedor,
                ImportProduct.modelo_china,
                ImportProduct.cor_china,
            ).where(or_(*tem))
        )
    ).all()
    return indexar((r[0], r[1], r[2], r[3]) for r in linhas)
