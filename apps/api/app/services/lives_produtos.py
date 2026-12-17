"""M-997 (Prévia 177, 17/12/2026): os produtos do Estoque que a live pode ter.

O dono: "digita e escolhe o produto, descrição igual a tabela de estoque --> produtos, pode
colocar diversos produtos". A janela da live escolhe só produtos de composição Simples, ativos,
pelo código SEM a tag de armazém (dg082, não dg082.sp) e com a Descrição que o Estoque › Produtos
mostra (o nome salvo do produto, product-list.js `p2DescriptionText`).

DE ONDE VEM: o `products` do ERP local (a mesma base da tela Estoque), pedido ao serviço erp pela
rede interna como linhas_do_cadastro_leitura faz (GET /api/erp-local/products.csv, como uma pessoa
comum que só lê). NÃO a tabela Product do DaVinci (a cópia do Bling, onde o nome pode ser outro).
O CSV de produtos não diz a composição; o de estrutura (GET /api/erp-local/products-structure.csv)
lista cada produto que tem peças. Guardado por 60 s (a busca da janela pede a cada letra).

SIMPLES (como product-list.js `hasComposition` e product-number.js): Tipo "simple", sem "+" no
código e fora do CSV de estrutura; só Situação ativa (o excluído não existe para a live). Um por
número: o código sem a tag do fim (sku_tag_envio.numeracao_do_sku, a lista de Cadastros › Tag de
envio), em minúsculas; com dois códigos do mesmo número (base antes da migração do armazém), vale a
Descrição do primeiro A–Z. Só as tags que começam com ponto, como o ERP
(erp_local/tags_envio.lidas): um nome solto da lista ("4") tiraria o fim da numeração e juntaria
produtos diferentes (dg054 e dg05).

UMA LEITURA POR VEZ: com o guardado vencido, as letras que chegam enquanto o Estoque responde
esperam a mesma leitura (a trava), em vez de pedir os dois CSV de novo a cada letra. Tempo-limite
igual ao dos outros leitores do mesmo CSV (linhas_do_cadastro_leitura.TIMEOUT_ERP).
"""

from __future__ import annotations

import asyncio
import csv
import io
import time
import unicodedata
from dataclasses import dataclass

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.services.pricing.linhas_do_cadastro_leitura import (
    CadastroErpError,
    descricao_do_cadastro,
    ler_produtos_csv,
)
from app.services.produto_ncm_carga import _sem_protecao
from app.services.sku_tag_envio import numeracao_do_sku, tags_de_envio

ROTA_PRODUTOS = "/api/erp-local/products.csv"
ROTA_ESTRUTURA = "/api/erp-local/products-structure.csv"
# Cabeçalho HTTP: só ASCII.
ATOR_ERP = "davinci-api/lives"
TIMEOUT_ERP = 120.0
CACHE_S = 60.0
# Depois de uma falha, não pergunta de novo por um tempo (a janela pede a cada letra).
CACHE_FALHA_S = 15.0
LIMITE_BUSCA = 8
LIMITE_PRODUTOS = 50


class EstoqueForaError(Exception):
    """O Estoque (o serviço erp) não respondeu: não dá para buscar nem conferir produtos."""


class ProdutoRecusado(Exception):  # noqa: N818 — o nome diz o que a tela mostra
    """O código não serve para a live: `code` é produto_nao_simples ou produto_nao_encontrado."""

    def __init__(self, code: str, codigo: str) -> None:
        super().__init__(f"{code}: {codigo}")
        self.code = code
        self.codigo = codigo


@dataclass(frozen=True)
class ProdutoLive:
    codigo: str  # sem a tag, minúsculo
    descricao: str


@dataclass(frozen=True)
class Catalogo:
    tags: tuple[str, ...]
    simples: dict[str, ProdutoLive]  # número → o produto Simples ativo
    outros: frozenset[str]  # números que existem, mas não são Simples ativos (Kit, peças, inativo)

    def numero(self, codigo: str) -> str:
        return numero_do_codigo(codigo, self.tags)


def numero_do_codigo(codigo: str | None, tags: tuple[str, ...] | list[str]) -> str:
    """O código como a live guarda: cada peça sem a tag do fim, em minúsculas (dg082.SP → dg082)."""
    lista = list(tags)
    return "+".join(numeracao_do_sku(p, lista) for p in str(codigo or "").strip().split("+"))


def sem_acento(texto: str | None) -> str:
    """Para buscar e ordenar: minúsculas, sem acento, um espaço entre as palavras."""
    t = unicodedata.normalize("NFKD", str(texto or ""))
    return " ".join("".join(c for c in t if not unicodedata.combining(c)).casefold().split())


def ler_estrutura_csv(texto: str) -> set[str]:
    """Os códigos (minúsculos) que têm peças no CSV de estrutura do ERP."""
    leitor = csv.reader(io.StringIO(texto.lstrip("﻿")), delimiter=";")
    cabecalho = next(leitor, None) or []
    indice = {c.strip().casefold(): i for i, c in enumerate(cabecalho)}
    i = indice.get("código")
    if i is None:
        raise CadastroErpError("O CSV de estrutura do ERP não tem a coluna Código.")
    return {
        _sem_protecao(linha[i]).strip().lower() for linha in leitor if i < len(linha) and linha[i]
    }


def montar_catalogo(produtos_csv: str, estrutura_csv: str, tags: list[str]) -> Catalogo:
    """Os produtos do Estoque como a live os escolhe (ver o cabeçalho)."""
    com_pecas = ler_estrutura_csv(estrutura_csv)
    simples: dict[str, ProdutoLive] = {}
    outros: set[str] = set()
    for p in sorted(ler_produtos_csv(produtos_csv), key=lambda x: x.sku.lower()):
        if p.excluido:
            continue
        numero = numero_do_codigo(p.sku, tags)
        if not numero:
            continue
        e_simples = (
            p.ativo and p.tipo == "simple" and "+" not in p.sku and p.sku.lower() not in com_pecas
        )
        if e_simples:
            simples.setdefault(numero, ProdutoLive(numero, descricao_do_cadastro(p.nome)))
        else:
            outros.add(numero)
    return Catalogo(tuple(tags), simples, frozenset(outros - simples.keys()))


async def _ler_csv(client: httpx.AsyncClient, rota: str) -> str:
    url = get_settings().erp_interno_url.rstrip("/") + rota
    r = await client.get(url, headers={"X-ERP-Actor": ATOR_ERP, "X-ERP-Role": "user"})
    if r.status_code != 200:
        raise CadastroErpError(f"O ERP respondeu {r.status_code} a {rota}.")
    return r.content.decode("utf-8-sig")


async def buscar_csvs(transport: httpx.AsyncBaseTransport | None = None) -> tuple[str, str]:
    """(CSV de produtos, CSV de estrutura) do serviço erp. O teste troca esta função."""
    async with httpx.AsyncClient(timeout=TIMEOUT_ERP, transport=transport) as client:
        return await _ler_csv(client, ROTA_PRODUTOS), await _ler_csv(client, ROTA_ESTRUTURA)


_guardado: tuple[float, Catalogo] | None = None
_falhou_em: float | None = None
_trava = asyncio.Lock()


def esquecer() -> None:
    """Apaga o guardado (o teste chama; a produção espera os 60 s)."""
    global _guardado, _falhou_em, _trava
    _guardado = None
    _falhou_em = None
    _trava = asyncio.Lock()


def tags_de_armazem(tags: list[str]) -> list[str]:
    """Da lista "Tag de envio", só as que começam com ponto (as que o ERP tira do código)."""
    return [t for t in tags if t.startswith(".")]


def _do_guardado() -> Catalogo | None:
    agora = time.monotonic()
    if _guardado and agora - _guardado[0] < CACHE_S:
        return _guardado[1]
    if _falhou_em is not None and agora - _falhou_em < CACHE_FALHA_S:
        raise EstoqueForaError("O Estoque não respondeu há pouco.")
    return None


async def catalogo(session: AsyncSession) -> Catalogo:
    """Os produtos do Estoque (guardados por 60 s). Sem resposta boa: EstoqueForaError."""
    if (cat := _do_guardado()) is not None:
        return cat
    async with _trava:
        # Quem esperou a trava usa a leitura de quem a tinha.
        if (cat := _do_guardado()) is not None:
            return cat
        return await _ler_catalogo(session)


async def _ler_catalogo(session: AsyncSession) -> Catalogo:
    global _guardado, _falhou_em
    tags = tags_de_armazem(await tags_de_envio(session))
    try:
        produtos_csv, estrutura_csv = await buscar_csvs()
        cat = montar_catalogo(produtos_csv, estrutura_csv, tags)
    except (httpx.HTTPError, CadastroErpError) as e:
        _falhou_em = time.monotonic()
        raise EstoqueForaError(str(e) or type(e).__name__) from e
    _guardado = (time.monotonic(), cat)
    _falhou_em = None
    return cat


def buscar(cat: Catalogo, q: str | None, limite: int = LIMITE_BUSCA) -> list[ProdutoLive]:
    """Até `limite` produtos Simples, A–Z pela Descrição, com todas as palavras de `q` (sem
    acento) na Descrição ou no código. `q` vazio: os primeiros A–Z."""
    # Cada palavra também sem a tag (quem cola "dg082.sp" acha o dg082).
    palavras = [(w, cat.numero(w)) for w in sem_acento(q).split()]

    def acha(p: ProdutoLive) -> bool:
        texto = f"{sem_acento(p.descricao)} {p.codigo}"
        return all(w in texto or n in texto for w, n in palavras)

    achados = [p for p in cat.simples.values() if acha(p)]
    achados.sort(key=lambda p: (sem_acento(p.descricao), p.codigo))
    return achados[:limite]


async def conferir_codigos(
    session: AsyncSession, codigos: list[str], ja: dict[str, str]
) -> tuple[list[str], dict[str, str]]:
    """Os códigos escolhidos na janela → (códigos sem a tag, sem repetir, na ordem; {código:
    Descrição}). O que a live já tinha (`ja`, código → Descrição guardada) passa sem perguntar ao
    Estoque (o produto pode ter mudado ou sido excluído depois). Os novos têm de ser Simples e
    ativos: senão ProdutoRecusado; Estoque fora do ar: EstoqueForaError."""
    limpos: list[str] = []
    for c in codigos:
        t = str(c or "").strip().lower()
        if t and t not in limpos:
            limpos.append(t)
    novos = [c for c in limpos if c not in ja]
    if not novos:
        return limpos, {c: ja[c] for c in limpos}
    for c in novos:
        if "+" in c:
            raise ProdutoRecusado("produto_nao_simples", c)
    cat = await catalogo(session)
    saida: list[str] = []
    descricoes: dict[str, str] = {}
    for c in limpos:
        if c in ja:
            numero, descricao = c, ja[c]
        else:
            numero = cat.numero(c)
            achado = cat.simples.get(numero)
            if achado is None:
                code = "produto_nao_simples" if numero in cat.outros else "produto_nao_encontrado"
                raise ProdutoRecusado(code, c)
            descricao = achado.descricao
        if numero not in descricoes:
            saida.append(numero)
            descricoes[numero] = descricao
    return saida, descricoes
