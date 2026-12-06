"""M-513 — carga das malas: o "Produto modelo fabricante" dos produtos Simples do centro Mala sai
do parêntese do Nome, e 4 salvados recebem o Produto modelo. SIMULA por padrão (06/12/2026).

Pedido do dono (05/12/2026, Prévia 100 aprovada): "Em produto modelo fábrica, toda informação que
pertence ao fabricante chinês deve estar nessa coluna. No centro de custos mala." Ex.: b072.14
"Mala Arco P2 tamanho 14 - Roxo Escuro (DT - PPDT804 - DT07)" → "DT - PPDT804 - DT07". Kit: em
branco. Base: P-510 item 5.3 e P-511 item 4.

OS CAMPOS (produto_regras, pela chave `sku_base` — o código sem a Tag de envio, a mesma da tela,
services/produto_regras.sku_base; não corta ".14", ".8" nem ".mala"):
  * Produto modelo fabricante = `produto_regras.produto_modelo_fabricante` (M-250, migration 0546,
    texto livre até 60 letras; o Excel/ficha mostram o Modelo China no lugar quando está vazio —
    isso NÃO conta como preenchido);
  * Produto modelo = `produto_regras.produto_modelo_id` (M-210, migration 0539: um nome do tipo
    "Modelo" de Cadastros › Produtos, os de Mala criados pela migration 0538).

DE ONDE VEM CADA PRODUTO (a mesma fonte da lista e do Excel do Produtos 2):
  * Código, Nome, Formato (Tipo: kit = Composto, service = serviço, o resto = Simples), Situação e
    Categoria: o cadastro do ERP próprio (o banco SQLite do contêiner erp). O roteiro roda no
    contêiner da API e pede o CSV de produtos ao serviço `erp` pela rede interna (GET
    /api/erp-local/products.csv, `settings.erp_interno_url`, como services/produto_ncm_carga), ou
    lê esse CSV de um arquivo (`--produtos-csv`). Nada é gravado no ERP.
  * Centro de custo: o mesmo da tela — `produto_regras.lista` (a função do POST
    /api/produto-regras/lista que a lista do Produtos 2 chama), com a linha da Tabela de Preços
    achada como o ERP acha (services/importacao_estoque.linha_do_codigo) e a categoria do ERP; vale
    o escolhido, senão o herdado (importacao_estoque.centro_do_produto).
  * O Excel do Produtos 2 abre só com os Ativos e leva uma linha por número (o 1º código ativo):
    aqui, uma linha por chave, com o 1º código ativo dela.

QUEM ENTRA: chave com produto ativo, Centro de custo Mala, Formato Simples, código sem "+". Com
parêntese no Nome → o valor; sem parêntese → "sem parêntese" (fica vazio; o pedido lista 35).
Kits e Simples com "+" ficam de fora (só contados; os com "+" listados).

O VALOR (`valor_do_nome`): só o texto de dentro do parêntese (o que vem depois do ")" não entra:
b117.20–b120.20 têm " tamanho 20" ali), sem os espaços das pontas, cortado no primeiro " - Premium",
" - Trava Tripla" ou " - Duplo" (sem olhar maiúsculas nem acento); depois do corte, completa a cor
chinesa cortada no fim: "Champagn" → "Champagne", "Sakura Pol" → "Sakura Pollen" (como vem na
Importação). Parêntese que não fecha (Nome cortado no fim) vale até o fim do Nome, com aviso.

REGRAS:
  1. "Vazio" = vazio em produto_regras. Já preenchido → "já tinha": não troca e lista.
  2. Chave que acha mais de um produto → "exceção", não grava: a que cortaria ".14"/".8"/".mala"
     de algum código, a que junta Formatos diferentes (kit e Simples) ou a cujos códigos ativos
     dão valores diferentes. As tags de envio do mesmo número (b001.12 e b001.12.sp, ativas ou
     inativas) são um produto só — a mesma linha do Produtos 2 e do Excel, de onde saíram os 353
     — e gravam, com "mesmo número: …" na lista. Sem linha em produto_regras → a linha é criada.
  3. Produto modelo dos 4 salvados (SALVADOS): o nome do cadastro tipo Modelo no centro Mala.
     Centro de custo do salvado diferente de Mala → exceção. Já com Produto modelo → "já tinha".
  4. Mais de um parêntese, parêntese vazio, só característica ("(Premium …)") ou mais de 60 letras
     → exceção.
  5. Não mexe no Nome, na Cor, nos kits, na Importação nem no ERP.

SIMULAR (o padrão): conexão com `default_transaction_read_only=on` (o banco recusa qualquer
escrita). Mostra "Código | Valor novo | Situação" e as contagens; `--csv` grava a mesma lista.

GRAVAR (`--gravar`), numa transação só (ou entra tudo, ou nada):
  a) TRAVA e CONFERE: as linhas de produto_regras das chaves que mudam são relidas com FOR UPDATE
     (o PUT do cadastro no mesmo código espera o commit). Só segue a chave que está como o plano
     viu (o mesmo fabricante, Produto modelo e Centro de custo; sem linha continua sem linha); o
     que mudou entre a leitura e a trava NÃO é mexido e sai em "Mudaram durante a carga";
  b) a CÓPIA vai para `produto_regras_backup_m513_<AAAAMMDD>` (criada se não existe; "backup" no
     nome = fora do gatilho do Histórico): o antes de cada linha, `linha_criada` (a carga criou a
     linha), os valores novos e, depois de gravar, a linha como a carga a deixou (`linha_deixada`);
  c) grava: linha nova (INSERT … ON CONFLICT DO NOTHING) ou UPDATE só onde o campo AINDA está
     vazio; `atualizado_por` vazio e `atualizado_em` = agora, como a carga da M-210;
  d) Histórico: a transação é marcada como do SISTEMA (app/historico/sistema, M-270): o gatilho
     de sempre guarda o antes e o depois de cada linha e o evento sai com o nome "Sistema" e a
     ação "Prévia 100: fabricante tirado do parêntese do Nome" (até 200 linhas por evento, o teto
     do Histórico: mais que isso vira "parte 1 de 2"…);
  e) commit no fim.

DESFAZER (`--desfazer`; simula por padrão, `--desfazer --gravar` desfaz), pela cópia (a única
`produto_regras_backup_m513_*`, ou a de `--copia`), da mais nova para a mais velha:
  * linha que a carga CRIOU e continua como ela deixou → apagada; com outro campo preenchido
    depois → só o fabricante/Produto modelo voltam a vazio (a linha fica);
  * linha que já existia → o fabricante/Produto modelo voltam ao que eram (e quem/quando mudou,
    se ninguém mexeu na linha depois);
  * campo que alguém trocou depois da carga, ou linha que sumiu → NÃO mexe e lista;
  * no Histórico, como sistema, com a ação "Desfeito — Prévia 100: …".

Uso (contêiner avulso da API, que aguenta publicação; scripts/ está na imagem, em /app):
    cd /opt/davinci && docker compose -f docker-compose.yml -f docker-compose.prod.yml \\
      run --rm --no-deps -T api python -m scripts.produto_fabricante_carga_m513
  --simular              só mostra (o padrão)
  --gravar               grava (com a cópia antes)
  --desfazer             mostra o que voltaria; com --gravar, desfaz
  --copia NOME           a cópia do desfazer (sem ela, a única que existe)
  --produtos-csv ARQ     o CSV de produtos do ERP (sem ele, pede ao serviço erp)
  --csv ARQ              grava também a lista em CSV (";", para o Excel)
"""

# ruff: noqa: T201, S608 — a saída é o terminal; o SQL montado só usa o schema da configuração e
# o nome fixo da cópia (conferido por regex), nunca texto de fora.

from __future__ import annotations

import argparse
import asyncio
import csv
import io
import json
import re
import sys
import unicodedata
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.db as _db
from app.config import get_settings
from app.historico import sistema as historico_sistema
from app.historico.sql import TETO_POR_PEDIDO
from app.models import CentroCusto, ProdutoCadastro, ProdutoCadastroTipo, ProdutoRegra
from app.models.produto_cadastro import CHAVE_MODELO
from app.models.produto_regras import PRODUTO_MODELO_FABRICANTE_MAX
from app.services import produto_regras as pregras
from app.services.importacao_estoque import (
    centro_do_produto,
    ler_indice_de_linhas,
    linha_do_codigo,
)
from app.services.produto_composicao import ordem_natural
from app.services.sku_tag_envio import tags_de_envio

CENTRO = "Mala"
MOTIVO = "Prévia 100: fabricante tirado do parêntese do Nome"
MOTIVO_DESFAZER = f"Desfeito — {MOTIVO}"
# O Histórico: a rota que grava estes campos pela tela (a tela do evento sai dela).
HISTORICO_METODO, HISTORICO_ROTA = "PUT", "/api/produto-regras/{sku}"
POR_EVENTO = TETO_POR_PEDIDO  # linhas detalhadas por evento do Histórico
PREFIXO_COPIA = "produto_regras_backup_m513_"
MAIOR_DA_PREVIA = 29  # o maior valor da Prévia 100 (só um aviso se passar)
ESPERA_TRAVA = "10s"
_SP = ZoneInfo("America/Sao_Paulo")

# O serviço erp, pela rede interna (como services/produto_ncm_carga): a API se apresenta como uma
# pessoa comum (papel "user"), que só lê. Cabeçalho HTTP: só ASCII.
ROTA_CSV = "/api/erp-local/products.csv"
ATOR_ERP = "davinci-api/carga-m513"
TIMEOUT_ERP = 120.0

# Item 3 do pedido: o Produto modelo dos 4 salvados (Cadastros tipo Modelo, centro Mala).
SALVADOS: dict[str, str] = {
    "z2836.mala": "P2 Arco",
    "z2835.mala": "P1 Brilho Listrada",
    "z2834.mala": "M4 Losangulo",
    "z2833.mala": "M2 Lisa",
}

# "FORA" do pedido: os 35 Simples sem "+" e sem parêntese (ficam vazios). Só para conferir a
# simulação (a mais / faltando); a regra é a do Nome, não esta lista.
SEM_PARENTESE_DO_PEDIDO: frozenset[str] = frozenset(
    [f"b0{n}.12" for n in (25, 26, 27, 29, 30, 31, 32, 33, 37)]
    + ["z2817.mala"]
    + [f"zabs-0{n}" for n in range(1, 8)]
    + [f"zpp-0{n}" for n in range(1, 6)]
    + ["bp001", "bp002", "bp003", "a006", "a015"]
    + [f"a0{n}" for n in range(73, 81)]
)

GRAVAR = "gravar"
PRODUTO_MODELO = "produto modelo"
JA_TINHA = "já tinha"
EXCECAO = "exceção"
SEM_PARENTESE = "sem parêntese"
SITUACOES = (GRAVAR, PRODUTO_MODELO, JA_TINHA, EXCECAO, SEM_PARENTESE)
CAMPO_FABRICANTE, CAMPO_MODELO = "fabricante", "modelo"
ROTULO_MUDARAM = "mudaram durante a carga (não mexi)"


class CargaError(Exception):
    """A carga parou antes de gravar: a mensagem vai para o terminal como veio."""


# --------------------------------------------------------------- o valor


_CORTE = re.compile(r"(?:^|\s+[-–—]\s+)(?:premium|trava\s+tripla|duplo)\b")
_COMPLETAR = (
    (re.compile(r"\bchampagn$", re.IGNORECASE), "Champagne"),
    (re.compile(r"\bsakura\s+pol$", re.IGNORECASE), "Sakura Pollen"),
)
_CONTROLE = re.compile(r"[\x00-\x1f\x7f]")


def _sem_acento(texto: str) -> tuple[str, list[int]]:
    """O texto sem acento e em minúsculas, e de que letra do original veio cada letra dele."""
    letras: list[str] = []
    mapa: list[int] = []
    for i, c in enumerate(texto):
        base = "".join(
            x for x in unicodedata.normalize("NFD", c) if not unicodedata.combining(x)
        ).lower()
        letras.append(base)
        mapa.extend([i] * len(base))
    return "".join(letras), mapa


@dataclass(frozen=True)
class Valor:
    texto: str | None  # o valor novo (None = nenhum)
    sem_parentese: bool = False
    erro: str = ""  # por que é exceção
    aviso: str = ""


def valor_do_nome(nome: str | None) -> Valor:
    """O Produto modelo fabricante tirado do Nome (a regra do pedido; função PURA)."""
    n = str(nome or "")
    abre, fecha = n.count("("), n.count(")")
    if abre == 0:
        return Valor(None, sem_parentese=True)
    if abre > 1 or fecha > 1:
        return Valor(None, erro="mais de um parêntese no Nome")
    i, j = n.index("("), n.find(")")
    if 0 <= j < i:
        return Valor(None, erro="o parêntese do Nome fecha antes de abrir")
    dentro = (n[i + 1 : j] if j >= 0 else n[i + 1 :]).strip()
    aviso = "" if j >= 0 else "o parêntese não fecha no Nome (Nome cortado no fim)"
    norm, mapa = _sem_acento(dentro)
    corte = _CORTE.search(norm)
    if corte is not None:
        dentro = dentro[: mapa[corte.start()]].rstrip()
    for padrao, certo in _COMPLETAR:
        dentro = padrao.sub(certo, dentro)
    if not dentro:
        motivo = "só característica no parêntese" if corte is not None else "parêntese vazio"
        return Valor(None, erro=motivo)
    if _CONTROLE.search(dentro):
        return Valor(dentro, erro="o texto tem quebra de linha ou tabulação")
    if len(dentro) > PRODUTO_MODELO_FABRICANTE_MAX:
        return Valor(dentro, erro=f"passa de {PRODUTO_MODELO_FABRICANTE_MAX} letras")
    return Valor(dentro, aviso=aviso)


# --------------------------------------------------------------- o cadastro do ERP


@dataclass(frozen=True)
class ProdutoErp:
    sku: str  # como veio, sem os espaços das pontas
    nome: str
    tipo: str  # simple / kit / service
    situacao: str  # active / inactive / deleted ("" = ativo, como a tela)
    categoria: str = ""  # o nome da categoria (o último da hierarquia)

    @property
    def ativo(self) -> bool:
        return self.situacao in ("", "active")

    @property
    def excluido(self) -> bool:
        return self.situacao == "deleted"


def _sem_protecao(v: str) -> str:
    """O CSV do ERP põe um apóstrofo na frente do valor que começa com =, +, - ou @: tira."""
    if v.startswith("'") and v[1:].lstrip().startswith(("=", "+", "-", "@")):
        return v[1:]
    return v


def ler_produtos_csv(texto: str) -> list[ProdutoErp]:
    """O CSV de produtos do ERP (";", UTF-8, com ou sem BOM) → os produtos. Precisa das colunas
    Código, Descrição (o Nome), Tipo e Situação; Categoria, se houver (a hierarquia "A > B": vale
    o último nome, o da categoria do produto)."""
    leitor = csv.reader(io.StringIO(texto.lstrip("\ufeff")), delimiter=";")
    cabecalho = next(leitor, None) or []
    indice = {c.strip().casefold(): i for i, c in enumerate(cabecalho)}
    faltam = [c for c in ("código", "descrição", "tipo", "situação") if c not in indice]
    if faltam:
        raise CargaError(
            "O CSV não tem as colunas Código, Descrição, Tipo e Situação (é o CSV de produtos do "
            "ERP, separado por ponto e vírgula). Nada foi gravado."
        )

    def _col(linha: list[str], nome: str) -> str:
        i = indice.get(nome)
        return _sem_protecao(linha[i]).strip() if i is not None and i < len(linha) else ""

    out: list[ProdutoErp] = []
    for linha in leitor:
        sku = _col(linha, "código")
        if not sku:
            continue
        out.append(
            ProdutoErp(
                sku=sku,
                nome=_col(linha, "descrição"),
                tipo=_col(linha, "tipo").casefold(),
                situacao=_col(linha, "situação").casefold(),
                categoria=_col(linha, "categoria").split(" > ")[-1].strip(),
            )
        )
    return out


async def buscar_produtos_do_erp(transport: httpx.AsyncBaseTransport | None = None) -> str:
    """O CSV de produtos do serviço erp, pela rede interna. Sem resposta boa: `CargaError`."""
    url = get_settings().erp_interno_url.rstrip("/") + ROTA_CSV
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_ERP, transport=transport) as client:
            r = await client.get(url, headers={"X-ERP-Actor": ATOR_ERP, "X-ERP-Role": "user"})
    except httpx.HTTPError as e:
        raise CargaError(
            f"Não consegui ler os produtos do ERP ({type(e).__name__}). Rode de novo ou passe "
            "--produtos-csv com o CSV de produtos do ERP. Nada foi gravado."
        ) from e
    if r.status_code != 200:
        raise CargaError(
            f"O ERP respondeu {r.status_code} ao CSV de produtos. Rode de novo ou passe "
            "--produtos-csv com o CSV de produtos do ERP. Nada foi gravado."
        )
    return r.content.decode("utf-8-sig")


# --------------------------------------------------------------- o plano


@dataclass(frozen=True)
class Regra:
    """Uma linha de produto_regras: o que a carga lê, confere na trava e guarda na cópia."""

    sku_base: str
    produto_modelo_fabricante: str | None = None
    produto_modelo_id: UUID | None = None
    centro_custo_id: UUID | None = None
    atualizado_por: UUID | None = None
    atualizado_em: datetime | None = None

    def conferencia(self) -> tuple:
        return (self.produto_modelo_fabricante, self.produto_modelo_id, self.centro_custo_id)


def _conferencia(r: Regra | None) -> tuple | None:
    return None if r is None else r.conferencia()


@dataclass
class Item:
    """Uma linha da lista: um código e o que a carga faz com um campo dele."""

    codigo: str
    chave: str
    nome: str
    campo: str  # CAMPO_FABRICANTE ou CAMPO_MODELO
    situacao: str
    valor: str | None = None
    detalhe: str = ""


@dataclass
class Alvo:
    """Uma chave que a carga grava (uma linha de produto_regras; z2836.mala leva os dois campos)."""

    chave: str
    codigo: str
    regra: Regra | None  # como o plano viu (None = sem linha: a carga cria)
    fabricante: str | None = None
    modelo_id: UUID | None = None
    modelo_nome: str | None = None
    # GRAVAR: a linha relida com a trava, quando não é a que o plano viu (não mexe).
    agora: Regra | None = None
    mudou: bool = False

    @property
    def criar(self) -> bool:
        return self.regra is None


@dataclass
class Plano:
    itens: list[Item]
    alvos: dict[str, Alvo]
    com_mais: list[str] = field(default_factory=list)  # Simples com "+" do centro Mala (fora)
    kits: int = 0  # kits (Composto) do centro Mala (fora)
    lidos: int = 0  # produtos lidos do ERP

    def com(self, situacao: str) -> list[Item]:
        return [i for i in self.itens if i.situacao == situacao]

    @property
    def gravam(self) -> list[Alvo]:
        return sorted((a for a in self.alvos.values() if not a.mudou), key=lambda a: a.chave)

    @property
    def mudaram(self) -> list[Alvo]:
        return sorted((a for a in self.alvos.values() if a.mudou), key=lambda a: a.chave)

    def contagens(self) -> Counter:
        c: Counter = Counter()
        for s in SITUACOES:
            c[s] = len(self.com(s))
        c["linhas novas em produto_regras (a carga cria)"] = sum(
            1 for a in self.alvos.values() if a.criar
        )
        c["fora — kits (Composto) do centro Mala"] = self.kits
        c["fora — Simples com “+” do centro Mala"] = len(self.com_mais)
        return c

    def sem_parentese_diferente(self) -> tuple[list[str], list[str]]:
        """(a mais, faltando) contra os 35 do pedido, pela chave (o pedido lista números: zABS-01
        vale também para zABS-01.sp)."""
        achados = {i.chave for i in self.com(SEM_PARENTESE)}
        a_mais = sorted(
            (i.codigo for i in self.com(SEM_PARENTESE) if i.chave not in SEM_PARENTESE_DO_PEDIDO),
            key=ordem_natural,
        )
        faltando = sorted(SEM_PARENTESE_DO_PEDIDO - achados, key=ordem_natural)
        return a_mais, faltando


def _chave_nome(nome: str | None) -> str:
    return " ".join(str(nome or "").split()).casefold()


def agrupar(produtos: Iterable[ProdutoErp], tags: Sequence[str]) -> dict[str, list[ProdutoErp]]:
    """{chave: produtos (não excluídos) com essa chave}, o 1º ativo na frente (A–Z de gente)."""
    grupos: dict[str, list[ProdutoErp]] = {}
    for p in produtos:
        if p.excluido or not p.sku.strip():
            continue
        grupos.setdefault(pregras.sku_base(p.sku, tags), []).append(p)
    for g in grupos.values():
        g.sort(key=lambda p: (not p.ativo, ordem_natural(p.sku.strip().lower())))
    return grupos


def _formato(p: ProdutoErp) -> str:
    """O Formato da lista do Produtos 2 (kit = Composto)."""
    return {"kit": "Composto", "service": "serviço"}.get(p.tipo, "Simples")


def _problema_da_chave(chave: str, grupo: Sequence[ProdutoErp], tags: Sequence[str]) -> str:
    """Por que a chave não serve para gravar (vazio = serve). Os códigos da chave são as tags de
    envio do mesmo número (b001.12 e b001.12.sp): um produto só, uma linha no Produtos 2 e no
    Excel, e não é exceção. Exceção é a chave que junta produtos diferentes: um código que ela
    cortaria (".14", ".8", ".mala") ou Formatos diferentes (o Produtos 2 separa o kit do Simples
    do mesmo número, mas a linha de produto_regras é uma só)."""
    for p in grupo:
        codigo = p.sku.strip().lower()
        if pregras.base_valida(codigo, tags) is None:
            return f"o código {p.sku} não serve de chave"
        if chave != codigo:
            cortado = codigo[len(chave) :] if codigo.startswith(chave) else codigo
            if not codigo.startswith(chave) or re.fullmatch(r"\.(\d+|mala)", cortado):
                return f"a Tag de envio cortaria “{cortado}” do código ({codigo} → {chave})"
    if len({_formato(p) for p in grupo}) > 1:
        return f"a chave {chave} junta produtos de Formato diferente: " + ", ".join(
            f"{p.sku} ({_formato(p)})" for p in grupo
        )
    return ""


def _valores_diferentes(chave: str, grupo: Sequence[ProdutoErp]) -> str:
    """Os códigos ATIVOS da chave tiram valores diferentes do Nome: exceção (vazio = não)."""
    ativos = [(p, valor_do_nome(p.nome)) for p in grupo if p.ativo]
    if len({(v.texto, v.sem_parentese, v.erro) for _, v in ativos}) <= 1:
        return ""
    return f"os códigos ativos da chave {chave} dão valores diferentes: " + ", ".join(
        f"{p.sku} “{v.texto or ''}”" for p, v in ativos
    )


def _mesmo_numero(grupo: Sequence[ProdutoErp]) -> str:
    """Os outros códigos do número (as outras tags), para a lista."""
    return "mesmo número: " + ", ".join(p.sku for p in grupo[1:]) if len(grupo) > 1 else ""


def planejar(
    produtos: Iterable[ProdutoErp],
    centros: Mapping[str, str | None],
    regras: Mapping[str, Regra],
    modelos_mala: Mapping[str, UUID],
    nomes_modelos: Mapping[UUID, str],
    tags: Sequence[str],
) -> Plano:
    """O que a carga faria. Função PURA (nada de banco).

    `produtos` = o cadastro do ERP; `centros` = {código: Centro de custo, como a tela}; `regras` =
    as linhas de produto_regras por chave; `modelos_mala` = {nome: id} dos Modelos do centro Mala;
    `nomes_modelos` = {id: nome} de todos os Modelos; `tags` = a lista "Tag de envio"."""
    lista = list(produtos)
    grupos = agrupar(lista, tags)
    mala = _chave_nome(CENTRO)
    itens: list[Item] = []
    alvos: dict[str, Alvo] = {}
    plano = Plano(itens, alvos, lidos=len(lista))

    def _alvo(chave: str, codigo: str) -> Alvo:
        return alvos.setdefault(chave, Alvo(chave, codigo, regras.get(chave)))

    for chave, grupo in grupos.items():
        p = grupo[0]
        if not p.ativo or _chave_nome(centros.get(p.sku)) != mala or p.tipo == "service":
            continue
        if p.tipo == "kit":
            plano.kits += 1
            continue
        if "+" in p.sku:
            plano.com_mais.append(p.sku)
            continue
        v = valor_do_nome(p.nome)
        detalhe = "; ".join(x for x in (v.aviso, _mesmo_numero(grupo)) if x)
        item = Item(p.sku, chave, p.nome, CAMPO_FABRICANTE, GRAVAR, v.texto, detalhe)
        regra = regras.get(chave)
        problema = (
            _problema_da_chave(chave, grupo, tags) or _valores_diferentes(chave, grupo)
            if not v.sem_parentese
            else ""
        )
        if v.sem_parentese:
            item.situacao = SEM_PARENTESE
        elif problema or v.erro:
            item.situacao, item.detalhe = EXCECAO, problema or v.erro
        elif regra is not None and (regra.produto_modelo_fabricante or "").strip():
            atual = regra.produto_modelo_fabricante.strip()
            item.situacao = JA_TINHA
            item.detalhe = "igual" if atual == v.texto else f"hoje: “{atual}” (não troco)"
        else:
            _alvo(chave, p.sku).fabricante = v.texto
        itens.append(item)

    por_nome = {_chave_nome(n): (n, i) for n, i in modelos_mala.items()}
    for codigo, nome_modelo in SALVADOS.items():
        chave = pregras.sku_base(codigo, tags)
        grupo = grupos.get(chave) or []
        item = Item(
            grupo[0].sku if grupo else codigo,
            chave,
            grupo[0].nome if grupo else "",
            CAMPO_MODELO,
            PRODUTO_MODELO,
            nome_modelo,
        )
        itens.append(item)
        if not grupo:
            item.situacao, item.detalhe = EXCECAO, "não achei o produto no ERP"
            continue
        problema = _problema_da_chave(chave, grupo, tags)
        centro = centros.get(grupo[0].sku)
        destino = por_nome.get(_chave_nome(nome_modelo))
        regra = regras.get(chave)
        if problema:
            item.situacao, item.detalhe = EXCECAO, problema
        elif _chave_nome(centro) != mala:
            item.situacao = EXCECAO
            item.detalhe = f"o Centro de custo do salvado é {centro or 'vazio'}, não Mala"
        elif destino is None:
            item.situacao = EXCECAO
            item.detalhe = f"“{nome_modelo}” não está em Cadastros (tipo Modelo, centro Mala)"
        elif regra is not None and regra.produto_modelo_id is not None:
            item.situacao = JA_TINHA
            atual = nomes_modelos.get(regra.produto_modelo_id, str(regra.produto_modelo_id))
            item.detalhe = (
                "igual" if regra.produto_modelo_id == destino[1] else f"hoje: “{atual}” (não troco)"
            )
        else:
            a = _alvo(chave, grupo[0].sku)
            a.modelo_id, a.modelo_nome = destino[1], destino[0]
    ordem = {s: n for n, s in enumerate(SITUACOES)}
    itens.sort(key=lambda i: (ordem[i.situacao], ordem_natural(i.codigo.strip().lower())))
    plano.com_mais.sort(key=lambda s: ordem_natural(s.lower()))
    return plano


# --------------------------------------------------------------- o banco


def _q(nome: str) -> str:
    """Um identificador entre aspas (o schema e a tabela da cópia)."""
    return '"' + nome.replace('"', '""') + '"'


def tabela_da_copia(dia: date | None = None) -> str:
    """O nome da tabela da cópia: produto_regras_backup_m513_<AAAAMMDD>."""
    nome = PREFIXO_COPIA + (dia or date.today()).strftime("%Y%m%d")
    assert re.fullmatch(r"[a-z0-9_]+", nome)
    return nome


def _copia_sql(tabela: str) -> str:
    if not re.fullmatch(re.escape(PREFIXO_COPIA) + r"\d{8}", tabela):
        raise CargaError(f"“{tabela}” não é uma cópia desta carga ({PREFIXO_COPIA}AAAAMMDD).")
    return f"{_q(get_settings().database_schema)}.{_q(tabela)}"


_COLUNAS = (
    ProdutoRegra.sku_base,
    ProdutoRegra.produto_modelo_fabricante,
    ProdutoRegra.produto_modelo_id,
    ProdutoRegra.centro_custo_id,
    ProdutoRegra.atualizado_por,
    ProdutoRegra.atualizado_em,
)


def _regra(r) -> Regra:
    return Regra(
        r.sku_base,
        r.produto_modelo_fabricante,
        r.produto_modelo_id,
        r.centro_custo_id,
        r.atualizado_por,
        r.atualizado_em,
    )


async def _modelos(session: AsyncSession) -> tuple[dict[str, UUID], dict[UUID, str]]:
    """({nome: id} dos Modelos do centro Mala, {id: nome} de todos os Modelos)."""
    linhas = (
        await session.execute(
            select(ProdutoCadastro.id, ProdutoCadastro.nome, CentroCusto.nome)
            .join(ProdutoCadastroTipo, ProdutoCadastroTipo.id == ProdutoCadastro.tipo_id)
            .outerjoin(CentroCusto, CentroCusto.id == ProdutoCadastro.centro_custo_id)
            .where(ProdutoCadastroTipo.chave == CHAVE_MODELO)
        )
    ).all()
    mala = {n: i for i, n, c in linhas if _chave_nome(c) == _chave_nome(CENTRO)}
    return mala, {i: n for i, n, _ in linhas}


async def carregar_plano(session: AsyncSession, produtos: Sequence[ProdutoErp]) -> Plano:
    """Só LEITURA, número fixo de consultas (não cresce com a lista): as tags, a lista da tela
    (o Centro de custo de cada produto), as linhas de produto_regras e os Modelos."""
    tags = await tags_de_envio(session)
    grupos = agrupar(produtos, tags)
    indice = await ler_indice_de_linhas(session)
    itens = [
        pregras.ItemLista(g[0].sku, linha_do_codigo(indice, g[0].sku), g[0].categoria or None)
        for g in grupos.values()
    ]
    dados, _ = await pregras.lista(session, itens, datetime.now(_SP).date())
    centros = {i.sku: centro_do_produto(dados.get(i.sku)) for i in itens}
    mala = _chave_nome(CENTRO)
    chaves = sorted(
        {c for c, g in grupos.items() if _chave_nome(centros.get(g[0].sku)) == mala}
        | {pregras.sku_base(s, tags) for s in SALVADOS}
    )
    regras = {
        r.sku_base: _regra(r)
        for r in (
            await session.execute(select(*_COLUNAS).where(ProdutoRegra.sku_base.in_(chaves)))
        ).all()
    }
    modelos_mala, nomes = await _modelos(session)
    return planejar(produtos, centros, regras, modelos_mala, nomes, tags)


async def travar_e_conferir(session: AsyncSession, plano: Plano) -> list[Alvo]:
    """(a) Relê com FOR UPDATE as linhas das chaves que mudam (na ordem da chave) e tira do plano
    as que não estão como ele viu. Devolve essas. NÃO faz commit."""
    alvo = plano.gravam
    if not alvo:
        return []
    await session.execute(text(f"SET LOCAL lock_timeout = '{ESPERA_TRAVA}'"))
    agora = {
        r.sku_base: _regra(r)
        for r in (
            await session.execute(
                select(*_COLUNAS)
                .where(ProdutoRegra.sku_base.in_([a.chave for a in alvo]))
                .order_by(ProdutoRegra.sku_base)
                .with_for_update()
            )
        ).all()
    }
    mudaram: list[Alvo] = []
    for a in alvo:
        atual = agora.get(a.chave)
        if _conferencia(atual) != _conferencia(a.regra):
            a.agora, a.mudou = atual, True
            mudaram.append(a)
        else:
            a.regra = atual  # a cópia guarda o que está no banco travado
    return mudaram


_CRIAR_COPIA = (
    "CREATE TABLE IF NOT EXISTS {alvo} ("
    "id bigserial PRIMARY KEY, sku_base text NOT NULL, linha_criada boolean NOT NULL, "
    "produto_modelo_fabricante text, produto_modelo_id uuid, atualizado_por uuid, "
    "atualizado_em timestamptz, produto_modelo_fabricante_novo text, "
    "produto_modelo_id_novo uuid, linha_deixada jsonb, "
    "guardado_em timestamptz NOT NULL DEFAULT now(), desfeito_em timestamptz)"
)


async def guardar_copia(session: AsyncSession, alvos: Sequence[Alvo], tabela: str) -> None:
    """(b) Cria (se preciso) a tabela da cópia e guarda nela o antes de cada chave conferida.
    NÃO faz commit."""
    alvo = _copia_sql(tabela)
    await session.execute(text(_CRIAR_COPIA.format(alvo=alvo)))
    await session.execute(
        text(
            f"INSERT INTO {alvo} (sku_base, linha_criada, produto_modelo_fabricante, "
            "produto_modelo_id, atualizado_por, atualizado_em, produto_modelo_fabricante_novo, "
            "produto_modelo_id_novo) VALUES (:sku_base, :linha_criada, :fabricante, :modelo, "
            ":atualizado_por, :atualizado_em, :fabricante_novo, :modelo_novo)"
        ),
        [
            {
                "sku_base": a.chave,
                "linha_criada": a.criar,
                "fabricante": a.regra.produto_modelo_fabricante if a.regra else None,
                "modelo": a.regra.produto_modelo_id if a.regra else None,
                "atualizado_por": a.regra.atualizado_por if a.regra else None,
                "atualizado_em": a.regra.atualizado_em if a.regra else None,
                "fabricante_novo": a.fabricante,
                "modelo_novo": a.modelo_id,
            }
            for a in alvos
        ],
    )


_T = ProdutoRegra.__table__


async def _aplicar(session: AsyncSession, a: Alvo) -> bool:
    """(c) Grava uma chave: linha nova, ou só onde o campo ainda está vazio. True = gravou."""
    valores: dict = {"atualizado_por": None, "atualizado_em": func.now()}
    if a.fabricante is not None:
        valores["produto_modelo_fabricante"] = a.fabricante
    if a.modelo_id is not None:
        valores["produto_modelo_id"] = a.modelo_id
    if a.criar:
        r = await session.execute(
            pg_insert(_T)
            .values(sku_base=a.chave, **valores)
            .on_conflict_do_nothing(index_elements=[_T.c.sku_base])
            .returning(_T.c.sku_base)
        )
        return r.first() is not None
    condicoes = [_T.c.sku_base == a.chave]
    if a.fabricante is not None:
        condicoes.append(func.coalesce(func.btrim(_T.c.produto_modelo_fabricante), "") == "")
    if a.modelo_id is not None:
        condicoes.append(_T.c.produto_modelo_id.is_(None))
    r = await session.execute(_T.update().where(*condicoes).values(**valores))
    return bool(r.rowcount)


def _partes(alvos: Sequence, tamanho: int) -> list[Sequence]:
    return [alvos[i : i + tamanho] for i in range(0, len(alvos), max(1, tamanho))]


def _acao(motivo: str, i: int, n: int) -> str:
    return motivo if n == 1 else f"{motivo} (parte {i} de {n})"


async def aplicar(session: AsyncSession, alvos: Sequence[Alvo], tabela: str) -> Counter:
    """(c)+(d) Grava as chaves conferidas, com o Histórico como sistema (um evento a cada
    POR_EVENTO linhas). A que não gravou (alguém criou a linha no meio) sai da cópia e vai para
    "mudaram". NÃO faz commit."""
    copia = _copia_sql(tabela)
    feito: Counter = Counter()
    partes = _partes(list(alvos), POR_EVENTO)
    for n, parte in enumerate(partes, start=1):
        req_id = uuid4()
        await historico_sistema.marcar(session, req_id)
        for a in parte:
            if not await _aplicar(session, a):
                a.mudou = True
                await session.execute(
                    text(
                        f"DELETE FROM {copia} WHERE sku_base = :b AND guardado_em = now() "
                        "AND desfeito_em IS NULL"
                    ),
                    {"b": a.chave},
                )
                feito[ROTULO_MUDARAM] += 1
                continue
            feito["linhas gravadas"] += 1
            if a.criar:
                feito["  (linhas novas)"] += 1
            if a.fabricante is not None:
                feito["Produto modelo fabricante gravado"] += 1
            if a.modelo_id is not None:
                feito["Produto modelo gravado (salvados)"] += 1
        feito["eventos no Histórico"] += bool(
            await historico_sistema.registrar(
                session,
                req_id,
                metodo=HISTORICO_METODO,
                rota=HISTORICO_ROTA,
                acao=_acao(MOTIVO, n, len(partes)),
            )
        )
    await historico_sistema.desmarcar(session)
    # A linha como a carga a deixou (sem o carimbo de horário): o desfazer só apaga a linha criada
    # que continua assim.
    await session.execute(
        text(
            f"UPDATE {copia} c SET linha_deixada = to_jsonb(r) - 'atualizado_em' "
            f"FROM {_q(get_settings().database_schema)}.produto_regras r "
            "WHERE r.sku_base = c.sku_base AND c.guardado_em = now() AND c.desfeito_em IS NULL"
        )
    )
    return feito


# --------------------------------------------------------------- a saída


def _linha(i: Item) -> str:
    valor = i.valor or "—"
    if i.campo == CAMPO_MODELO:
        valor = f"Produto modelo: {valor}"
    return f"  {i.codigo} | {valor} | {i.situacao}" + (f" — {i.detalhe}" if i.detalhe else "")


def imprimir(plano: Plano, *, gravar: bool, saida: Callable[[str], None] = print) -> None:
    saida(
        "M-513 — Produto modelo fabricante das malas: GRAVANDO (com a cópia antes)"
        if gravar
        else "M-513 — Produto modelo fabricante das malas: SIMULAÇÃO, nada é gravado "
        "(para gravar, --gravar)"
    )
    saida(f"Produtos lidos do ERP: {plano.lidos}")
    saida("\nCódigo | Valor novo | Situação")
    for i in plano.itens:
        saida(_linha(i))
    if plano.com_mais:
        saida(
            f"\nFora — Simples com “+” do centro Mala ({len(plano.com_mais)}): "
            + ", ".join(plano.com_mais)
        )
    a_mais, faltando = plano.sem_parentese_diferente()
    if a_mais:
        saida(
            "\nSem parêntese que NÃO estão na lista do pedido ("
            + str(len(a_mais))
            + "): "
            + ", ".join(a_mais)
        )
    if faltando:
        saida(
            "\nDa lista “sem parêntese” do pedido, NÃO estão aqui como sem parêntese ("
            + str(len(faltando))
            + "): "
            + ", ".join(faltando)
        )
    valores = [i for i in plano.com(GRAVAR) if i.valor]
    if valores:
        maior = max(valores, key=lambda i: len(i.valor or ""))
        saida(f"\nMaior valor novo: {len(maior.valor or '')} letras ({maior.codigo})")
        longos = [i.codigo for i in valores if len(i.valor or "") > MAIOR_DA_PREVIA]
        if longos:
            saida(
                f"Atenção: {len(longos)} valor(es) com mais de {MAIOR_DA_PREVIA} letras (o maior "
                "da Prévia 100): " + ", ".join(longos)
            )
    saida("\nContagens:")
    for nome, n in plano.contagens().items():
        extra = " (o pedido lista 35)" if nome == SEM_PARENTESE else ""
        saida(f"  {nome}: {n}{extra}")


def imprimir_mudaram(plano: Plano, saida: Callable[[str], None] = print) -> None:
    if not plano.mudaram:
        return
    saida(
        "\nMudaram durante a carga — NÃO mexi (alguém gravou entre a leitura e a trava; rodar de "
        f"novo olha outra vez) ({len(plano.mudaram)}):"
    )
    for a in plano.mudaram:
        if a.agora is None and a.regra is None:
            saida(f"  {a.chave}: a linha foi criada por outra pessoa na hora de gravar")
            continue
        viu = "sem linha" if a.regra is None else f"“{a.regra.produto_modelo_fabricante or ''}”"
        agora = (
            "sem linha"
            if a.agora is None
            else f"“{a.agora.produto_modelo_fabricante or ''}” (Produto modelo "
            f"{a.agora.produto_modelo_id or '—'}, Centro de custo {a.agora.centro_custo_id or '—'})"
        )
        saida(f"  {a.chave}: o plano viu {viu}; na hora de gravar, {agora}")


def escrever_csv(plano: Plano, caminho: str) -> None:
    """A lista em CSV (";", UTF-8 com BOM, para o Excel). Valor que começa com =, +, - ou @ leva um
    apóstrofo na frente (o Excel não lê como fórmula)."""

    def _cel(v: str | None) -> str:
        t = "" if v is None else str(v)
        return "'" + t if t.lstrip().startswith(("=", "+", "-", "@")) else t

    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["Código", "Nome", "Campo", "Valor novo", "Situação", "Detalhe"])
    for i in plano.itens:
        campo = "Produto modelo" if i.campo == CAMPO_MODELO else "Produto modelo fabricante"
        w.writerow([_cel(x) for x in (i.codigo, i.nome, campo, i.valor, i.situacao, i.detalhe)])
    Path(caminho).write_text(buf.getvalue(), encoding="utf-8-sig")


# --------------------------------------------------------------- simular / gravar


def _engine_so_leitura(nome: str = "simular"):
    """A conexão da SIMULAÇÃO: o banco recusa qualquer escrita (default_transaction_read_only)."""
    s = get_settings()
    return create_async_engine(
        s.database_url,
        pool_size=1,
        max_overflow=0,
        connect_args={
            "server_settings": {
                "application_name": f"{s.app_name}-m513-{nome}",
                "default_transaction_read_only": "on",
            }
        },
    )


async def rodar(
    session: AsyncSession,
    produtos: Sequence[ProdutoErp],
    *,
    gravar: bool,
    saida: Callable[[str], None] = print,
    dia: date | None = None,
    csv_saida: str | None = None,
) -> tuple[Plano, Counter]:
    """Planeja, mostra e — só com `gravar` — trava e confere, guarda a cópia, grava (com o
    Histórico) e faz o commit (um só, no fim). Devolve (o plano, o que foi gravado de verdade)."""
    plano = await carregar_plano(session, produtos)
    imprimir(plano, gravar=gravar, saida=saida)
    if csv_saida:
        escrever_csv(plano, csv_saida)
        saida(f"\nLista em CSV: {csv_saida}")
    feito: Counter = Counter()
    if not gravar:
        await session.rollback()
        saida("\nSIMULAÇÃO — nada foi gravado. Para gravar: --gravar")
        return plano, feito
    if not plano.gravam:
        await session.rollback()
        saida("\nNada a gravar (nenhuma chave muda): nenhuma cópia criada.")
        return plano, feito
    tabela = tabela_da_copia(dia)
    await travar_e_conferir(session, plano)
    conferidos = plano.gravam
    if not conferidos:
        await session.rollback()
        imprimir_mudaram(plano, saida)
        saida("\nNada gravado: todas mudaram durante a carga; nenhuma cópia criada.")
        feito[ROTULO_MUDARAM] = len(plano.mudaram)
        return plano, feito
    await guardar_copia(session, conferidos, tabela)
    feito.update(await aplicar(session, conferidos, tabela))
    feito[ROTULO_MUDARAM] = len(plano.mudaram)
    feito["linhas na cópia"] = len(plano.gravam)
    await session.commit()
    saida(f"\nGravado. Cópia das linhas em {tabela} ({feito['linhas na cópia']} linhas).")
    for nome, n in feito.items():
        if n or nome == ROTULO_MUDARAM:
            saida(f"  {nome}: {n}")
    imprimir_mudaram(plano, saida)
    return plano, feito


# --------------------------------------------------------------- desfazer


@dataclass
class Volta:
    """Uma linha da cópia e o que o desfazer faz com ela."""

    id: int
    chave: str
    criada: bool
    fabricante_antes: str | None
    modelo_antes: UUID | None
    por_antes: UUID | None
    em_antes: datetime | None
    fabricante_novo: str | None
    modelo_novo: UUID | None
    deixada: dict | None
    acao: str = ""  # APAGAR, DEVOLVER, ESVAZIAR, JA_FOI ou "" (não mexe)
    detalhe: str = ""
    com_carimbo: bool = False  # devolve também quem/quando mudou


APAGAR, DEVOLVER, ESVAZIAR, JA_FOI = "apagar", "devolver", "esvaziar", "já foi"


async def copias_existentes(session: AsyncSession) -> list[str]:
    nomes = (
        await session.execute(
            text(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = :s "
                "AND table_name LIKE :p ORDER BY table_name"
            ),
            {"s": get_settings().database_schema, "p": PREFIXO_COPIA + "%"},
        )
    ).scalars()
    return [n for n in nomes if re.fullmatch(re.escape(PREFIXO_COPIA) + r"\d{8}", n)]


def _uuid(v) -> UUID | None:
    return None if v is None else UUID(str(v))


def planejar_desfazer(voltas: Sequence[Volta], atuais: Mapping[str, dict | None]) -> None:
    """Decide o que fazer com cada linha da cópia (da mais nova para a mais velha), sobre o estado
    de agora (`atuais`: {chave: a linha como jsonb sem atualizado_em, ou None}), atualizando esse
    estado a cada passo. Função PURA (só mexe nos objetos dados)."""
    estado = dict(atuais)
    for v in voltas:
        atual = estado.get(v.chave)
        if atual is None:
            if v.criada:
                v.acao, v.detalhe = JA_FOI, "a linha que a carga criou já não existe: nada a fazer"
            else:
                v.detalhe = "a linha não existe mais: não mexo"
            continue
        campos_ok = (
            v.fabricante_novo is None or atual.get("produto_modelo_fabricante") == v.fabricante_novo
        ) and (v.modelo_novo is None or _uuid(atual.get("produto_modelo_id")) == v.modelo_novo)
        if not campos_ok:
            v.detalhe = "o campo foi trocado depois da carga: não mexo"
            continue
        intacta = v.deixada is not None and atual == v.deixada
        if v.criada and intacta:
            v.acao = APAGAR
            estado[v.chave] = None
            continue
        novo = dict(atual)
        if v.fabricante_novo is not None:
            novo["produto_modelo_fabricante"] = v.fabricante_antes
        if v.modelo_novo is not None:
            novo["produto_modelo_id"] = None if v.modelo_antes is None else str(v.modelo_antes)
        if v.criada:
            v.acao = ESVAZIAR
            v.detalhe = "a linha tem outros campos preenchidos depois da carga: não apago a linha"
        else:
            v.acao = DEVOLVER
            v.com_carimbo = intacta
            if intacta:
                novo["atualizado_por"] = None if v.por_antes is None else str(v.por_antes)
        estado[v.chave] = novo


async def _atuais(session: AsyncSession, chaves: Sequence[str], travar: bool) -> dict[str, dict]:
    if not chaves:
        return {}
    if travar:
        await session.execute(text(f"SET LOCAL lock_timeout = '{ESPERA_TRAVA}'"))
        await session.execute(
            select(ProdutoRegra.sku_base)
            .where(ProdutoRegra.sku_base.in_(chaves))
            .order_by(ProdutoRegra.sku_base)
            .with_for_update()
        )
    schema = _q(get_settings().database_schema)
    linhas = await session.execute(
        text(
            "SELECT r.sku_base, (to_jsonb(r) - 'atualizado_em')::text "
            f"FROM {schema}.produto_regras r WHERE r.sku_base = ANY(CAST(:chaves AS text[]))"
        ),
        {"chaves": list(chaves)},
    )
    return {b: json.loads(j) for b, j in linhas.all()}


def _rotulo_volta(v: Volta) -> str:
    partes = []
    if v.fabricante_novo is not None:
        partes.append(f"fabricante “{v.fabricante_novo}” → “{v.fabricante_antes or ''}”")
    if v.modelo_novo is not None:
        partes.append(
            "Produto modelo volta a " + ("vazio" if v.modelo_antes is None else "o de antes")
        )
    texto = {
        APAGAR: "apagar a linha (a carga criou)",
        DEVOLVER: "devolver",
        ESVAZIAR: "devolver o campo",
        JA_FOI: "nada a fazer",
        "": "NÃO mexo",
    }[v.acao]
    return f"  {v.chave} | {'; '.join(partes)} | {texto}" + (f" — {v.detalhe}" if v.detalhe else "")


async def desfazer(
    session: AsyncSession,
    *,
    gravar: bool,
    copia: str | None = None,
    saida: Callable[[str], None] = print,
) -> tuple[list[Volta], Counter]:
    """Desfaz a carga pela cópia (sem `gravar`, só mostra). Um commit só, no fim."""
    feito: Counter = Counter()
    if copia is None:
        existentes = await copias_existentes(session)
        if not existentes:
            await session.rollback()
            saida("Nada a desfazer: não achei nenhuma cópia desta carga.")
            return [], feito
        if len(existentes) > 1:
            await session.rollback()
            saida(
                "Há mais de uma cópia desta carga; escolha uma com --copia: "
                + ", ".join(existentes)
            )
            return [], feito
        copia = existentes[0]
    elif copia not in await copias_existentes(session):
        await session.rollback()
        saida(f"Nada a desfazer: não achei a cópia {copia}.")
        return [], feito
    alvo = _copia_sql(copia)
    saida(
        f"M-513 — DESFAZER pela cópia {copia}: "
        + (
            "DESFAZENDO"
            if gravar
            else "SIMULAÇÃO, nada é gravado (para desfazer, --desfazer --gravar)"
        )
    )
    linhas = (
        await session.execute(
            text(
                f"SELECT id, sku_base, linha_criada, produto_modelo_fabricante, produto_modelo_id, "
                "atualizado_por, atualizado_em, produto_modelo_fabricante_novo, "
                f"produto_modelo_id_novo, linha_deixada::text FROM {alvo} "
                "WHERE desfeito_em IS NULL ORDER BY guardado_em DESC, id DESC"
            )
        )
    ).all()
    voltas = [
        Volta(
            i,
            b,
            cri,
            fa,
            _uuid(mo),
            _uuid(por),
            em,
            fn,
            _uuid(mn),
            json.loads(dj) if dj is not None else None,
        )
        for i, b, cri, fa, mo, por, em, fn, mn, dj in linhas
    ]
    atuais = await _atuais(session, sorted({v.chave for v in voltas}), travar=gravar)
    planejar_desfazer(voltas, atuais)
    saida("\nCódigo | O que volta | Situação")
    for v in sorted(voltas, key=lambda v: (v.acao == "", ordem_natural(v.chave))):
        saida(_rotulo_volta(v))
    acoes = Counter(v.acao for v in voltas)
    saida("\nContagens:")
    for chave_acao, nome in (
        (APAGAR, "linhas criadas pela carga a apagar"),
        (DEVOLVER, "linhas que já existiam a devolver"),
        (ESVAZIAR, "linhas criadas pela carga com outros campos (só o campo volta)"),
        (JA_FOI, "linhas criadas pela carga que já não existem"),
        ("", "NÃO mexo (alguém mexeu depois)"),
    ):
        saida(f"  {nome}: {acoes[chave_acao]}")
    if not gravar:
        await session.rollback()
        saida("\nSIMULAÇÃO — nada foi desfeito. Para desfazer: --desfazer --gravar")
        return voltas, feito
    feitas = [v for v in voltas if v.acao]
    partes = _partes(feitas, POR_EVENTO)
    for n, parte in enumerate(partes, start=1):
        req_id = uuid4()
        await historico_sistema.marcar(session, req_id)
        for v in parte:
            if v.acao == APAGAR:
                await session.execute(_T.delete().where(_T.c.sku_base == v.chave))
            elif v.acao in (DEVOLVER, ESVAZIAR):
                valores: dict = {}
                if v.fabricante_novo is not None:
                    valores["produto_modelo_fabricante"] = v.fabricante_antes
                if v.modelo_novo is not None:
                    valores["produto_modelo_id"] = v.modelo_antes
                if v.com_carimbo:
                    valores["atualizado_por"] = v.por_antes
                    valores["atualizado_em"] = v.em_antes if v.em_antes is not None else func.now()
                await session.execute(_T.update().where(_T.c.sku_base == v.chave).values(**valores))
            await session.execute(
                text(f"UPDATE {alvo} SET desfeito_em = now() WHERE id = :id"), {"id": v.id}
            )
            feito[v.acao] += 1
        feito["eventos no Histórico"] += bool(
            await historico_sistema.registrar(
                session,
                req_id,
                metodo=HISTORICO_METODO,
                rota=HISTORICO_ROTA,
                acao=_acao(MOTIVO_DESFAZER, n, len(partes)),
            )
        )
    await historico_sistema.desmarcar(session)
    await session.commit()
    saida(
        f"\nDesfeito ({len(feitas)} linhas). A cópia {copia} fica, com essas linhas marcadas "
        "como desfeitas."
    )
    return voltas, feito


# --------------------------------------------------------------- linha de comando


def _argumentos(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="produto_fabricante_carga_m513",
        description=(
            "M-513: o Produto modelo fabricante das malas sai do parêntese do Nome (simula por "
            "padrão)."
        ),
    )
    modo = p.add_mutually_exclusive_group()
    modo.add_argument("--simular", action="store_true", help="só mostra (o padrão)")
    modo.add_argument("--gravar", action="store_true", help="grava, com a cópia das linhas antes")
    p.add_argument("--desfazer", action="store_true", help="desfaz pela cópia (com --gravar)")
    p.add_argument("--copia", help="a tabela da cópia do desfazer (produto_regras_backup_m513_…)")
    p.add_argument("--produtos-csv", help="o CSV de produtos do ERP (sem ele, pede ao serviço erp)")
    p.add_argument("--csv", help="grava também a lista em CSV neste arquivo")
    return p.parse_args(argv)


async def _produtos(args: argparse.Namespace) -> list[ProdutoErp]:
    if args.produtos_csv:
        texto = Path(args.produtos_csv).read_bytes().decode("utf-8-sig")
    else:
        texto = await buscar_produtos_do_erp()
    return ler_produtos_csv(texto)


async def _rodar(args: argparse.Namespace) -> int:
    try:
        if args.desfazer:
            if args.gravar:
                async with _db.SessionLocal() as session:
                    await desfazer(session, gravar=True, copia=args.copia)
                return 0
            engine = _engine_so_leitura("desfazer")
            try:
                async with async_sessionmaker(engine, expire_on_commit=False)() as session:
                    await desfazer(session, gravar=False, copia=args.copia)
            finally:
                await engine.dispose()
            return 0
        produtos = await _produtos(args)
        if args.gravar:
            async with _db.SessionLocal() as session:
                await rodar(session, produtos, gravar=True, csv_saida=args.csv)
            return 0
        engine = _engine_so_leitura()
        try:
            async with async_sessionmaker(engine, expire_on_commit=False)() as session:
                await rodar(session, produtos, gravar=False, csv_saida=args.csv)
        finally:
            await engine.dispose()
        return 0
    except CargaError as e:
        print(str(e), file=sys.stderr)
        return 2


def main(argv: list[str] | None = None) -> int:
    return asyncio.run(_rodar(_argumentos(argv)))


if __name__ == "__main__":
    sys.exit(main())
