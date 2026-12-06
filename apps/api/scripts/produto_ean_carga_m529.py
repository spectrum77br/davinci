"""M-529 (item 4) — carga única do EAN da linha de Vendas para o produto. SIMULA por padrão
(06/12/2026).

Pedido do dono (05/12/2026): a sub-aba Produtos de Vendas "sai de vez". Antes de tirar a coluna EAN
da linha (`pricing_products.ean`): "para cada código da linha sem EAN próprio em produto_regras.ean,
copiar o EAN da linha (formato "dg052: 7908…, dg053: …" separado por código). Linha com um EAN só e
mais de um código: não copia, lista na resposta (geraria "EAN repetido"). Depois, o Produtos 2
deixa de mostrar o EAN da linha como reserva."

QUEM ENTRA: cada código das linhas ATIVAS de Vendas (`pricing_products.sku`, códigos separados
por vírgula; depois da M-526 são os números do cadastro: "dg052,dg053", "b005.20", "uaf001m1.110",
"b005.20+a075+bp003+a076"). O produto é o NÚMERO = a chave de `produto_regras` (o código sem a tag
de envio, peça a peça — services/produto_regras.sku_base; dg052.sp e dg052 são o dg052). O EAN do
produto é `produto_regras.ean` (M-186: só os algarismos, pelo número; vale em todas as tags; o kit
tem o seu). Linha inativa não entra (nem os códigos, nem o EAN dela; em 06/12/2026 não havia).

O EAN QUE A LINHA TEM PARA O CÓDIGO (a leitura de services/produto_ean.ean_do_codigo, a do ERP):
  a) formato por código ("dg052: 7908…, dg053: 7908…"): o código pega a SUA entrada (o nome antes
     do ":" igual ao código), venha de qual linha ativa vier — depois da M-526 o mesmo texto está
     em mais de uma linha (a linha nova herdou o EAN da de origem) e a entrada de um código pode
     estar numa linha que não o lista mais. Entrada vazia ("b019.18: ") não conta. Entrada cujo
     nome não é código de nenhuma linha ativa ("a074 azul: 7908…", "b025.18: …") não é copiada:
     sai na lista "entradas que não são código".
  b) um EAN só numa linha de UM número: vale para ele.
  c) um EAN só numa linha de MAIS de um número: não é de nenhum deles (copiado, geraria "EAN
     repetido"): não copia e lista.

AS REGRAS (por número):
  * já tem EAN próprio (produto_regras.ean): não mexe (d); se for diferente do da linha, lista;
  * sem EAN na linha para ele: nada (só conta);
  * EAN da linha inválido (8, 12, 13 ou 14 dígitos e o dígito verificador GS1 — a validação do
    cadastro, produto_ean.limpar): não copia e lista (e);
  * EANs diferentes para o mesmo número (entradas de linhas diferentes, ou a entrada e o EAN único
    de uma linha de vários números): não copia e lista;
  * só o EAN único de uma linha de vários números (c): não copia e lista;
  * o mesmo EAN iria para mais de um número, ou já é o EAN próprio de outro número: não copia e
    lista (geraria "EAN repetido", como o c);
  * senão: COPIA (só os algarismos).

QUEM DEIXA DE VER O EAN DA LINHA (só mostra): o número FORA da carga (não é código de linha ativa)
que hoje, sem EAN próprio, mostra no Produtos 2 o EAN da linha que o ERP acha para ele — o kit do
Celular (dg002+a001) acha a linha do aparelho pela família e mostra o EAN do aparelho. Com a carga
gravada ele fica sem EAN (o kit tem o seu; copiar o do aparelho geraria "EAN repetido"). Os
produtos são os do cadastro do DaVinci (`products`, sem os excluídos).

SIMULAR (o padrão): conexão só de leitura (default_transaction_read_only=on) e a transação também
READ ONLY. Mostra as contagens e as listas; --csv grava toda decisão (";", para o Excel).

GRAVAR (--gravar), numa transação só (ou entra tudo, ou nada):
  a) carga já gravada (a marca `ean_m529` em `produto_regras_cargas`): recusa;
  b) TRAVA e RECONFERE: a trava das linhas de Vendas (a mesma do acerto da M-526, que espera a
     vez), as linhas de pricing_products (FOR SHARE) relidas — mudou alguma desde a leitura: para,
     nada gravado (rode de novo) — e as linhas de produto_regras dos números que mudam (FOR
     UPDATE): o que ganhou EAN entre a leitura e a trava NÃO é mexido e sai em "Mudaram durante a
     carga";
  c) a CÓPIA em `produto_regras_backup_m529_<AAAAMMDD>` (`_2`, `_3`… se já existe; "backup" no
     nome = fora do gatilho do Histórico): número, se a linha de produto_regras já existia, o EAN
     gravado, os códigos e as linhas de onde veio;
  d) grava só onde o EAN do produto AINDA está vazio (a linha de produto_regras que não existe é
     criada fora do Histórico, como nas cargas da M-525/M-532); um evento do Histórico por
     produto, como sistema, com a ação "Carga do EAN da linha de Vendas (M-529)" ("EAN: — → …");
  e) a marca `ean_m529` em `produto_regras_cargas` (na mesma transação), mesmo sem nenhum número a
     copiar: é ela que liga a etapa 2 — o Produtos 2 deixa de mostrar o EAN da linha como reserva,
     o aviso de "EAN repetido" passa a olhar só os EANs dos produtos e a cópia do ERP deixa de levar
     o EAN da linha (services/produto_ean.carga_gravada, erp_local/reference.sql);
  f) commit.

DESFAZER (--desfazer; simula por padrão, --desfazer --gravar desfaz), pela cópia da carga gravada
(ou a de --copia, que precisa ser ela enquanto houver carga gravada): o EAN que ainda é o da carga
volta a vazio (Histórico "Desfeito — …"); a linha de produto_regras que a carga criou e voltou a
ter só os padrões sai; o número que alguém mexeu depois da carga (pelo Histórico, mesmo que tenha
voltado ao mesmo EAN) fica e é listado; a marca `ean_m529` sai (o Produtos 2 volta a mostrar o EAN
da linha como reserva).

Uso (contêiner avulso da API, que aguenta publicação; scripts/ está na imagem, em /app):
    cd /opt/davinci && docker compose -f docker-compose.yml -f docker-compose.prod.yml \\
      run --rm --no-deps -T api python -m scripts.produto_ean_carga_m529
  --simular              só mostra (o padrão)
  --gravar               grava (com a cópia antes)
  --desfazer             mostra o que voltaria; com --gravar, desfaz
  --copia NOME           a cópia do desfazer (sem ela, a da carga gravada)
  --csv ARQ              grava também toda decisão em CSV (";", para o Excel)
  --tudo                 mostra no terminal a lista inteira dos que copiam (sem ele, as primeiras)
"""

# ruff: noqa: T201, S608 — a saída é o terminal; o SQL montado só usa o schema da configuração e
# o nome da cópia (prefixo fixo + data, conferido por regex), nunca texto de fora.

from __future__ import annotations

import argparse
import asyncio
import csv
import io
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.db as _db
from app.config import get_settings
from app.historico import sistema as historico_sistema
from app.services import produto_ean as pe
from app.services.pricing.linhas_do_cadastro_acerto import TRAVA as TRAVA_LINHAS
from app.services.produto_composicao import ordem_natural
from app.services.produto_regras import base_valida
from app.services.sku_tag_envio import tags_de_envio
from scripts import produto_numeros_carga as pn

PREFIXO = "produto_regras_backup_m529_"
_COPIA = re.compile(re.escape(PREFIXO) + r"\d{8}(_\d+)?")
ACAO = "Carga do EAN da linha de Vendas (M-529)"
ACAO_DESFAZER = f"Desfeito — {ACAO}"
# FIXO: o mesmo de services/produto_ean.CARGA_EAN_M529 (o teste confere).
CARGA = "ean_m529"
ESPERA_TRAVA = "10s"
MOSTRAR = 40  # os que copiam, no terminal (sem --tudo)

# As situações (também a coluna "Situação" do CSV), na ordem da saída.
COPIA = "copia"
JA_IGUAL = "já tem o mesmo EAN"
JA_OUTRO = "já tem outro EAN (fica o do produto)"
DIFERENTES = "EANs diferentes nas linhas (não copia)"
VARIOS = "EAN único numa linha com mais de um código (não copia)"
INVALIDO = "EAN inválido (não copia)"
REPETIDO = "EAN repetido em outro produto (não copia)"
SEM_EAN = "linha sem EAN para o código"
SITUACOES = (COPIA, JA_IGUAL, JA_OUTRO, DIFERENTES, VARIOS, INVALIDO, REPETIDO, SEM_EAN)
# As que vão para a resposta (as outras só contam).
LISTADAS = (JA_OUTRO, DIFERENTES, VARIOS, INVALIDO, REPETIDO)

# De onde veio o EAN do código.
ENTRADA = "entrada"  # a)
UNICO = "único"  # b)
UNICO_VARIOS = "único de vários"  # c)


class CargaError(SystemExit):
    """A carga parou antes de gravar (a mensagem vai para o terminal como veio)."""


# --------------------------------------------------------------- o plano (funções puras)


@dataclass(frozen=True)
class Linha:
    """Uma linha de Vendas como a carga lê."""

    id: str
    sku: str | None
    nome: str
    ean: str | None
    ativa: bool


@dataclass(frozen=True)
class Fonte:
    """Um EAN que uma linha dá ao código: o valor como a linha guarda, a linha e o jeito (a/b/c)."""

    valor: str
    linha: str
    tipo: str


@dataclass
class Numero:
    """Um número (a chave de produto_regras) e o que a carga faz com ele."""

    base: str
    codigos: list[str] = field(default_factory=list)
    linhas: list[str] = field(default_factory=list)
    fontes: list[Fonte] = field(default_factory=list)
    existe: bool = False  # tem linha em produto_regras
    proprio: str | None = None  # produto_regras.ean
    situacao: str = SEM_EAN
    ean: str | None = None  # o que a carga grava
    detalhe: str = ""


@dataclass
class Orfa:
    """Uma entrada do formato por código cujo nome não é código de nenhuma linha ativa."""

    nome: str
    valor: str
    linhas: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Perde:
    """Um número fora da carga que hoje mostra o EAN da linha (sem EAN próprio) e deixa de
    mostrar."""

    base: str
    sku: str  # o código que mostra (o 1º ativo, A–Z)
    ean: str
    linha: str


@dataclass
class Plano:
    numeros: list[Numero]
    orfas: list[Orfa]
    sem_chave: list[tuple[str, str]]  # (código, linha): código que não serve de chave
    linhas_ativas: int
    linhas_com_ean: int
    perdem: list[Perde] = field(default_factory=list)
    mudaram: list[tuple[Numero, str | None]] = field(default_factory=list)

    def com(self, situacao: str) -> list[Numero]:
        return [n for n in self.numeros if n.situacao == situacao]

    @property
    def gravam(self) -> list[Numero]:
        return self.com(COPIA)

    def contagens(self) -> dict[str, int]:
        c = Counter(n.situacao for n in self.numeros)
        return {s: c.get(s, 0) for s in SITUACOES}


def _digitos(valor: str | None) -> str:
    return pe.so_digitos(valor)


def _valido(valor: str) -> tuple[str | None, str | None]:
    """(o EAN só com os algarismos, None) ou (None, o motivo, a mensagem do cadastro)."""
    try:
        limpo = pe.limpar(valor)
    except pe.EanInvalidoError as e:
        return None, str(e).removesuffix(" Nada foi gravado.")
    if limpo is None:
        return None, "vazio"
    return limpo, None


def _fontes_txt(fontes: Sequence[Fonte]) -> str:
    """ "7908… (linha “A17”, “A17 nova”); 7908… (linha “X”, EAN único de vários códigos)"."""
    por: dict[tuple[str, str], list[str]] = defaultdict(list)
    for f in fontes:
        chave = (f.valor, f.tipo)
        if f.linha not in por[chave]:
            por[chave].append(f.linha)
    partes = []
    for (valor, tipo), linhas in por.items():
        nomes = ", ".join(f"“{n}”" for n in linhas)
        extra = ", EAN único de vários códigos" if tipo == UNICO_VARIOS else ""
        partes.append(f"{valor} (linha {nomes}{extra})")
    return "; ".join(partes)


def _decidir(n: Numero) -> None:
    """A situação de um número (sem olhar os outros; o repetido vem depois)."""
    if not n.fontes:
        n.situacao = SEM_EAN
        return
    if n.proprio:
        valores = {_digitos(f.valor) for f in n.fontes}
        if valores == {n.proprio}:
            n.situacao = JA_IGUAL
        else:
            n.situacao = JA_OUTRO
            n.detalhe = f"produto {n.proprio}; linha {_fontes_txt(n.fontes)}"
        return
    proprias = [f for f in n.fontes if f.tipo != UNICO_VARIOS]
    de_varios = [f for f in n.fontes if f.tipo == UNICO_VARIOS]
    invalidos = []
    limpos: set[str] = set()
    for f in proprias:
        limpo, motivo = _valido(f.valor)
        if limpo is None:
            invalidos.append(f"“{f.valor}” ({motivo}; linha “{f.linha}”)")
        else:
            limpos.add(limpo)
    if invalidos:
        n.situacao = INVALIDO
        n.detalhe = "; ".join(dict.fromkeys(invalidos))
        return
    if not limpos:
        n.situacao = VARIOS
        n.detalhe = _fontes_txt(de_varios)
        return
    if len(limpos) > 1 or {_digitos(f.valor) for f in de_varios} - limpos:
        n.situacao = DIFERENTES
        n.detalhe = _fontes_txt(n.fontes)
        return
    n.situacao, n.ean = COPIA, next(iter(limpos))


def _repetidos(numeros: Sequence[Numero], proprios: Mapping[str, str | None]) -> None:
    """O EAN que iria para mais de um número, ou que já é o próprio de outro número: não copia
    (geraria "EAN repetido"). Compara só os algarismos."""
    donos: dict[str, set[str]] = defaultdict(set)
    for base, ean in proprios.items():
        if ean:
            donos[_digitos(ean)].add(base)
    for n in numeros:
        if n.situacao == COPIA and n.ean:
            donos[n.ean].add(n.base)
    for n in numeros:
        if n.situacao != COPIA or not n.ean:
            continue
        outros = sorted(donos[n.ean] - {n.base}, key=ordem_natural)
        if outros:
            n.situacao, n.ean = REPETIDO, None
            ja = [b for b in outros if proprios.get(b)]
            n.detalhe = f"{_fontes_txt(n.fontes)}; o mesmo EAN iria também para " + ", ".join(
                f"{b} (já é o EAN dele)" if b in ja else b for b in outros
            )


def planejar(
    linhas: Sequence[Linha], proprios: Mapping[str, str | None], tags: Sequence[str]
) -> Plano:
    """O plano da carga. `proprios` = {número: EAN} de TODAS as linhas de produto_regras (None =
    a linha existe sem EAN; número fora = sem linha). Sem banco."""
    ativas = [x for x in linhas if x.ativa]
    numeros: dict[str, Numero] = {}
    base_do: dict[str, str] = {}
    sem_chave: list[tuple[str, str]] = []
    for x in ativas:
        for c in pe.codigos(x.sku):
            base = base_valida(c, tags)
            if base is None:
                sem_chave.append((c, x.nome))
                continue
            n = numeros.setdefault(base, Numero(base))
            if c not in n.codigos:
                n.codigos.append(c)
            if x.nome not in n.linhas:
                n.linhas.append(x.nome)
            base_do[c] = base
    fontes: dict[str, list[Fonte]] = defaultdict(list)
    orfas: dict[tuple[str, str], Orfa] = {}
    for x in ativas:
        texto = (x.ean or "").strip()
        if not texto:
            continue
        if ":" in texto:
            # a) formato por código (a leitura de produto_ean.ean_do_codigo, entrada a entrada).
            for parte in texto.split(","):
                nome, sep, valor = parte.partition(":")
                nome, valor = nome.strip().lower(), valor.strip()
                if sep and not valor:
                    continue  # "b019.18: " — sem EAN para ele
                if sep and nome in base_do:
                    fontes[nome].append(Fonte(valor, x.nome, ENTRADA))
                    continue
                orfa = orfas.setdefault(
                    (nome, valor) if sep else (parte.strip(), ""),
                    Orfa(nome, valor) if sep else Orfa(parte.strip(), ""),
                )
                if x.nome not in orfa.linhas:
                    orfa.linhas.append(x.nome)
            continue
        # b) / c) um EAN só para todos os códigos da linha.
        dela = [c for c in pe.codigos(x.sku) if c in base_do]
        tipo = UNICO if len({base_do[c] for c in dela}) == 1 else UNICO_VARIOS
        for c in dela:
            fontes[c].append(Fonte(texto, x.nome, tipo))
    for n in numeros.values():
        n.fontes = [f for c in n.codigos for f in fontes.get(c, [])]
        n.existe = n.base in proprios
        n.proprio = _digitos(proprios.get(n.base)) or None
        _decidir(n)
    lista = sorted(numeros.values(), key=lambda n: ordem_natural(n.base))
    _repetidos(lista, proprios)
    return Plano(
        numeros=lista,
        orfas=sorted(orfas.values(), key=lambda o: ordem_natural(o.nome)),
        sem_chave=sem_chave,
        linhas_ativas=len(ativas),
        linhas_com_ean=sum(1 for x in ativas if (x.ean or "").strip()),
    )


def perdem_a_reserva(
    linhas: Sequence[Linha],
    proprios: Mapping[str, str | None],
    produtos: Sequence[tuple[str, str | None]],
    tags: Sequence[str],
    na_carga: set[str],
) -> list[Perde]:
    """Os números FORA da carga (`na_carga` = os números das linhas ativas) que hoje mostram no
    Produtos 2 o EAN da linha que o ERP acha para eles (o índice de importacao_estoque, a ativa
    antes da inativa; produto_ean.codigo_no_indice: o SKU inteiro, antes do "+" ou a família), sem
    EAN próprio. `produtos` = (código, situação) do cadastro; o excluído (E) não conta. Um por
    número (o 1º código ativo, A–Z). Sem banco."""
    from app.services.importacao_estoque import indice_de_linhas

    por_id = {x.id: x for x in linhas}
    indice = indice_de_linhas((x.id, x.sku, x.ativa) for x in linhas)
    achados: dict[str, Perde] = {}
    for sku, situacao in sorted(produtos, key=lambda r: ((r[1] or "") != "A", str(r[0]).lower())):
        if (situacao or "") == "E":
            continue
        base = base_valida(sku, tags)
        if base is None or base in na_carga or base in achados or _digitos(proprios.get(base)):
            continue
        codigo = pe.codigo_no_indice(indice, sku)
        if codigo is None:
            continue
        linha = por_id[indice[codigo]]
        valor = pe.ean_do_codigo(linha.ean, codigo).strip()
        if valor:
            achados[base] = Perde(base, str(sku).strip(), valor, linha.nome)
    return sorted(achados.values(), key=lambda x: ordem_natural(x.base))


# --------------------------------------------------------------- a leitura


def tabela(nome: str) -> str:
    return pn.tabela(nome)


async def ler_linhas(session: AsyncSession, *, travar: bool = False) -> list[Linha]:
    """Todas as linhas de Vendas (ativas e inativas), na ordem do id. `travar`: FOR SHARE (ninguém
    muda a linha até o commit)."""
    sql = (
        f"SELECT id::text, sku, name, ean, is_active FROM {tabela('pricing_products')} ORDER BY id"
    )
    if travar:
        sql += " FOR SHARE"
    return [
        Linha(i, s, n or "", e, bool(a)) for i, s, n, e, a in (await session.execute(text(sql)))
    ]


async def ler_proprios(session: AsyncSession) -> dict[str, str | None]:
    """{número: EAN} de todas as linhas de produto_regras (None = sem EAN)."""
    return dict(
        (await session.execute(text(f"SELECT sku_base, ean FROM {tabela('produto_regras')}")))
        .tuples()
        .all()
    )


async def carga_gravada(session: AsyncSession) -> str | None:
    """A cópia da carga gravada (None = não gravada)."""
    return await session.scalar(
        text(f"SELECT copia FROM {tabela('produto_regras_cargas')} WHERE nome = :n"),
        {"n": CARGA},
    )


async def ler_produtos(session: AsyncSession) -> list[tuple[str, str | None]]:
    """(código, situação) do cadastro do DaVinci (`products`)."""
    return list(
        (await session.execute(text(f"SELECT sku, situacao FROM {tabela('products')}")))
        .tuples()
        .all()
    )


async def carregar_plano(session: AsyncSession) -> tuple[Plano, list[Linha]]:
    """Só LEITURA: as tags, as linhas de Vendas, o EAN de cada produto e o cadastro (quatro
    consultas)."""
    tags = await tags_de_envio(session)
    linhas = await ler_linhas(session)
    proprios = await ler_proprios(session)
    plano = planejar(linhas, proprios, tags)
    plano.perdem = perdem_a_reserva(
        linhas, proprios, await ler_produtos(session), tags, {n.base for n in plano.numeros}
    )
    return plano, linhas


# --------------------------------------------------------------- a saída


def _numero_txt(n: Numero) -> str:
    codigos = ", ".join(c for c in n.codigos if c != n.base)
    extra = f" (códigos {codigos})" if codigos else ""
    return f"{n.base}{extra}"


def imprimir(plano: Plano, *, gravar: bool, tudo: bool, saida: Callable[[str], None]) -> None:
    saida(
        "M-529 — EAN da linha de Vendas para o produto: GRAVANDO (com a cópia antes)"
        if gravar
        else "M-529 — EAN da linha de Vendas para o produto: SIMULAÇÃO, nada é gravado"
    )
    saida(
        f"Linhas ativas de Vendas: {plano.linhas_ativas} ({plano.linhas_com_ean} com EAN). Números"
        f" (código sem a tag de envio) nessas linhas: {len(plano.numeros)}."
    )
    contagens = plano.contagens()
    saida("\nContagens (por número):")
    for s in SITUACOES:
        saida(f"  {s}: {contagens[s]}")
    copia = plano.gravam
    if copia:
        mostrar = copia if tudo else copia[:MOSTRAR]
        saida(f"\nCOPIA ({len(copia)}): número | EAN | linha")
        for n in mostrar:
            saida(f"  {_numero_txt(n)} | {n.ean} | {', '.join(n.linhas)}")
        if len(mostrar) < len(copia):
            saida(f"  … e mais {len(copia) - len(mostrar)} (--tudo mostra todos; --csv grava)")
    for s in LISTADAS:
        lista = plano.com(s)
        if not lista:
            continue
        saida(f"\n{s.upper()} ({len(lista)}):")
        for n in lista:
            saida(f"  {_numero_txt(n)}: {n.detalhe}")
    if plano.orfas:
        saida(
            f"\nENTRADAS DO EAN QUE NÃO SÃO CÓDIGO DE NENHUMA LINHA ATIVA (não copiadas;"
            f" {len(plano.orfas)}):"
        )
        for o in plano.orfas:
            linhas = ", ".join(f"“{x}”" for x in o.linhas)
            saida(f"  “{o.nome}”: {o.valor or '—'} (linha {linhas})")
    if plano.sem_chave:
        saida(f"\nCÓDIGOS QUE NÃO SERVEM DE CHAVE (fora; {len(plano.sem_chave)}):")
        for c, linha in plano.sem_chave:
            saida(f"  “{c}” (linha “{linha}”)")
    if plano.perdem:
        kits = sum(1 for x in plano.perdem if "+" in x.base)
        saida(
            "\nDEIXAM DE MOSTRAR O EAN DA LINHA no Produtos 2 depois da carga (fora da carga, sem"
            f" EAN próprio; {len(plano.perdem)} números, {kits} kits):"
        )
        mostrar = plano.perdem if tudo else plano.perdem[:MOSTRAR]
        for x in mostrar:
            saida(f"  {x.base} ({x.sku}): hoje mostra {x.ean}, da linha “{x.linha}”")
        if len(mostrar) < len(plano.perdem):
            resto = len(plano.perdem) - len(mostrar)
            saida(f"  … e mais {resto} (--tudo mostra todos; --csv grava)")


def imprimir_mudaram(plano: Plano, saida: Callable[[str], None]) -> None:
    if not plano.mudaram:
        return
    saida(
        "\nMUDARAM DURANTE A CARGA — NÃO mexi (alguém gravou o EAN entre a leitura e a trava;"
        f" rodar de novo olha outra vez) ({len(plano.mudaram)}):"
    )
    for n, agora in plano.mudaram:
        saida(f"  {n.base}: a carga copiaria {n.ean}; na hora de gravar, o produto tinha {agora}")


def _cel(v: object) -> str:
    """Célula do CSV: o que começa com =, +, - ou @ leva um apóstrofo (o Excel não lê fórmula)."""
    t = "" if v is None else str(v)
    return "'" + t if t.lstrip().startswith(("=", "+", "-", "@")) else t


def escrever_csv(plano: Plano, caminho: str) -> None:
    """Toda decisão em CSV (";", UTF-8 com BOM, para o Excel): uma linha por número, depois as
    entradas que não são código e os códigos que não servem de chave."""
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(
        [
            "Número",
            "Códigos nas linhas",
            "Linhas",
            "Situação",
            "EAN da linha",
            "EAN do produto (antes)",
            "EAN copiado",
            "Detalhe",
        ]
    )
    for n in plano.numeros:
        w.writerow(
            [
                _cel(x)
                for x in (
                    n.base,
                    ", ".join(n.codigos),
                    " | ".join(n.linhas),
                    n.situacao,
                    _fontes_txt(n.fontes),
                    n.proprio,
                    n.ean,
                    n.detalhe,
                )
            ]
        )
    for o in plano.orfas:
        w.writerow(
            [
                _cel(x)
                for x in (
                    o.nome,
                    "",
                    " | ".join(o.linhas),
                    "entrada que não é código de linha ativa (não copia)",
                    o.valor,
                    "",
                    "",
                    "",
                )
            ]
        )
    for c, linha in plano.sem_chave:
        w.writerow(
            [_cel(x) for x in (c, c, linha, "código que não serve de chave", "", "", "", "")]
        )
    for x in plano.perdem:
        w.writerow(
            [
                _cel(v)
                for v in (
                    x.base,
                    x.sku,
                    x.linha,
                    "fora da carga: deixa de mostrar o EAN da linha",
                    x.ean,
                    "",
                    "",
                    "",
                )
            ]
        )
    Path(caminho).write_text(buf.getvalue(), encoding="utf-8-sig")


# --------------------------------------------------------------- gravar


async def _travar_e_conferir(session: AsyncSession, plano: Plano, linhas: Sequence[Linha]) -> None:
    """(b) A trava das linhas de Vendas (a do acerto da M-526), as linhas relidas com FOR SHARE —
    mudou alguma: para — e as linhas de produto_regras dos números que mudam com FOR UPDATE: o que
    ganhou EAN sai do plano (vai para `mudaram`). NÃO faz commit."""
    await session.execute(text(f"SET LOCAL lock_timeout = '{ESPERA_TRAVA}'"))
    await session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": TRAVA_LINHAS})
    if await ler_linhas(session, travar=True) != list(linhas):
        raise CargaError(
            "Nada foi gravado: as linhas de Vendas mudaram entre a leitura e a trava. Rode de novo."
        )
    bases = [n.base for n in plano.gravam]
    if not bases:
        return
    agora = dict(
        (
            await session.execute(
                text(
                    f"SELECT sku_base, ean FROM {tabela('produto_regras')}"
                    " WHERE sku_base = ANY(:b) ORDER BY sku_base FOR UPDATE"
                ),
                {"b": bases},
            )
        )
        .tuples()
        .all()
    )
    for n in plano.gravam:
        if agora.get(n.base):
            plano.mudaram.append((n, agora[n.base]))
            n.situacao = JA_IGUAL if _digitos(agora[n.base]) == n.ean else JA_OUTRO
            n.proprio, n.ean = agora[n.base], None


async def _gravar_um(session: AsyncSession, n: Numero) -> tuple[bool, bool]:
    """(d) O EAN de um número, só se ainda vazio, com um evento do Histórico como sistema. A linha
    de produto_regras que não existe é criada antes, fora do Histórico. Devolve (gravou, criou a
    linha)."""
    criou = await pn.garantir_linha(session, n.base)
    req = uuid4()
    await historico_sistema.marcar(session, req)
    r = await session.execute(
        text(f"UPDATE {tabela('produto_regras')} SET ean = :e WHERE sku_base = :b AND ean IS NULL"),
        {"b": n.base, "e": n.ean},
    )
    await historico_sistema.registrar(
        session, req, metodo="PUT", rota=f"/api/produto-regras/{n.base}", acao=ACAO
    )
    await historico_sistema.desmarcar(session)
    return bool(r.rowcount), criou


async def aplicar(
    session: AsyncSession, plano: Plano, linhas: Sequence[Linha], dia: date | None
) -> str:
    """(b)–(e) Trava e confere, grava, guarda a cópia e a marca. NÃO faz commit. Devolve o nome da
    cópia."""
    await _travar_e_conferir(session, plano, linhas)
    copia = await pn.nome_livre(session, PREFIXO, dia or date.today())
    await session.execute(
        text(
            f"CREATE TABLE {tabela(copia)} (sku_base text PRIMARY KEY, existia boolean NOT NULL,"
            " ean text NOT NULL, codigos text NOT NULL, linhas text NOT NULL,"
            " gravado_em timestamptz NOT NULL DEFAULT now(), desfeito_em timestamptz)"
        )
    )
    for n in list(plano.gravam):
        gravou, criou = await _gravar_um(session, n)
        if not gravou:
            plano.mudaram.append((n, "um EAN gravado por outra pessoa"))
            n.situacao, n.ean = JA_OUTRO, None
            continue
        n.existe = not criou
        await session.execute(
            text(
                f"INSERT INTO {tabela(copia)} (sku_base, existia, ean, codigos, linhas)"
                " VALUES (:b, :x, :e, :c, :l)"
            ),
            {
                "b": n.base,
                "x": n.existe,
                "e": n.ean,
                "c": ", ".join(n.codigos),
                "l": " | ".join(n.linhas),
            },
        )
    await session.execute(
        text(f"INSERT INTO {tabela('produto_regras_cargas')} (nome, copia) VALUES (:n, :c)"),
        {"n": CARGA, "c": copia},
    )
    return copia


async def rodar(
    session: AsyncSession,
    *,
    gravar: bool = False,
    dia: date | None = None,
    csv_saida: str | None = None,
    tudo: bool = False,
    saida: Callable[[str], None] = print,
) -> Plano:
    """Planeja, mostra e — só com `gravar` — trava, confere, grava (com a cópia e o Histórico) e
    faz o commit (um só, no fim). Devolve o plano (com o que mudou durante a carga)."""
    if not gravar:
        await session.execute(text("SET TRANSACTION READ ONLY"))
    plano, linhas = await carregar_plano(session)
    imprimir(plano, gravar=gravar, tudo=tudo, saida=saida)
    if csv_saida:
        escrever_csv(plano, csv_saida)
        saida(f"\nLista em CSV: {csv_saida}")
    gravada = await carga_gravada(session)
    if not gravar:
        await session.rollback()
        if gravada:
            saida(f"\nA carga JÁ está gravada (cópia {gravada}): o --gravar recusa.")
        saida("\nSIMULAÇÃO — nada foi gravado. Para gravar: --gravar")
        return plano
    if gravada:
        await session.rollback()
        raise CargaError(
            f"Nada foi gravado: a carga já está gravada (cópia {gravada}). Para gravar de novo,"
            " desfaça antes (--desfazer --gravar)."
        )
    try:
        copia = await aplicar(session, plano, linhas, dia)
    except BaseException:
        await session.rollback()
        raise
    await session.commit()
    saida(
        f"\nGravado: {len(plano.gravam)} números receberam o EAN da linha. Cópia em"
        f" {pn.schema()}.{copia}. O Produtos 2 deixa de mostrar o EAN da linha como reserva."
    )
    imprimir_mudaram(plano, saida)
    return plano


# --------------------------------------------------------------- desfazer


async def desfazer(
    session: AsyncSession,
    *,
    gravar: bool = False,
    copia: str | None = None,
    saida: Callable[[str], None] = print,
) -> int:
    """Mostra (ou, com `gravar`, faz) a volta pela cópia: o EAN que ainda é o da carga volta a
    vazio, a linha criada que ficou só com os padrões sai, a marca sai. Devolve quantos números
    voltam."""
    if not gravar:
        await session.execute(text("SET TRANSACTION READ ONLY"))
    gravada = await carga_gravada(session)
    nomes = await pn.copias(session, PREFIXO)
    copia = copia or gravada or (nomes[0] if nomes else None)
    if not copia or copia not in nomes or not _COPIA.fullmatch(copia):
        await session.rollback()
        raise CargaError(f"Nada foi desfeito: não achei a cópia {copia or PREFIXO + '<AAAAMMDD>'}.")
    if gravada and copia != gravada:
        # Como a M-525/M-532: a marca é da carga gravada agora; desfazer outra cópia não voltava
        # nada e tirava a marca, deixando a carga de agora gravada para sempre.
        await session.rollback()
        raise CargaError(
            f"Nada foi desfeito: a carga gravada agora é a da cópia {gravada}. Desfaça essa antes"
            " (--desfazer, sem --copia)."
        )
    regras = tabela("produto_regras")
    if gravar:
        await session.execute(text(f"SET LOCAL lock_timeout = '{ESPERA_TRAVA}'"))
    linhas = (
        await session.execute(
            text(
                f"SELECT b.sku_base, b.existia, b.ean, r.sku_base IS NOT NULL, r.ean"
                f" FROM {tabela(copia)} b LEFT JOIN {regras} r ON r.sku_base = b.sku_base"
                " WHERE b.desfeito_em IS NULL ORDER BY b.sku_base"
                + (" FOR UPDATE OF b" if gravar else "")
            )
        )
    ).all()
    # Quem mexeu no EAN depois da carga, mesmo voltando ao mesmo (A → B → A): fica.
    mexeu = await pn.mexidos_no_historico(session, copia, ("ean",), ACAO)
    voltam, ficam = [], []
    for base, existia, ean, tem, agora in sorted(linhas, key=lambda r: ordem_natural(r[0])):
        if not tem:
            ficam.append(f"{base}: a linha do produto sumiu")
        elif agora == ean and "ean" not in mexeu.get(base, set()):
            voltam.append((base, existia, ean))
        else:
            ficam.append(f"{base}: o EAN mudou depois da carga (agora {agora or 'vazio'})")
    saida(
        f"{'DESFAZENDO' if gravar else 'SIMULAÇÃO do desfazer (nada muda)'} pela cópia {copia}:"
        f" {len(voltam)} números voltam a ficar sem EAN próprio."
    )
    if ficam:
        saida(f"Mexidos depois da carga (ficam como estão; {len(ficam)}):")
        for x in ficam:
            saida(f"  {x}")
    if not gravar:
        await session.rollback()
        saida("Para desfazer: --desfazer --gravar")
        return len(voltam)
    apagadas = 0
    try:
        for base, existia, ean in voltam:
            await pn.no_historico(
                session,
                base,
                ACAO_DESFAZER,
                f"UPDATE {regras} SET ean = NULL WHERE sku_base = :b AND ean = :e",
                {"b": base, "e": ean},
            )
            if not existia and await pn.apagar_se_vazia(session, base):
                apagadas += 1
        await session.execute(
            text(f"UPDATE {tabela(copia)} SET desfeito_em = now() WHERE desfeito_em IS NULL")
        )
        await session.execute(
            text(f"DELETE FROM {tabela('produto_regras_cargas')} WHERE nome = :n"), {"n": CARGA}
        )
    except BaseException:
        await session.rollback()
        raise
    await session.commit()
    saida(
        f"Desfeito: {len(voltam)} números sem o EAN da carga ({apagadas} linhas que a carga criou"
        " saíram). O Produtos 2 volta a mostrar o EAN da linha como reserva."
    )
    return len(voltam)


# --------------------------------------------------------------- terminal


def _engine_so_leitura():
    """A conexão da SIMULAÇÃO: o banco recusa qualquer escrita (default_transaction_read_only)."""
    s = get_settings()
    return create_async_engine(
        s.database_url,
        pool_size=1,
        max_overflow=0,
        connect_args={
            "server_settings": {
                "application_name": f"{s.app_name}-m529-simular",
                "default_transaction_read_only": "on",
            }
        },
    )


async def _rodar(a: argparse.Namespace) -> None:
    engine = None
    if a.gravar:
        fabrica = _db.SessionLocal
    else:
        engine = _engine_so_leitura()
        fabrica = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    try:
        async with fabrica() as session:
            if a.desfazer:
                await desfazer(session, gravar=a.gravar, copia=a.copia)
            else:
                await rodar(session, gravar=a.gravar, csv_saida=a.csv, tudo=a.tudo)
    finally:
        if engine is not None:
            await engine.dispose()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        description="M-529: carga única do EAN da linha de Vendas para o produto."
    )
    p.add_argument("--simular", action="store_true", help="só mostra (o padrão)")
    p.add_argument("--gravar", action="store_true", help="grava (sem isto, só mostra)")
    p.add_argument("--desfazer", action="store_true", help="volta o que a carga gravou")
    p.add_argument("--copia", help="a cópia do desfazer (padrão: a da carga gravada)")
    p.add_argument("--csv", help="grava também toda decisão em CSV")
    p.add_argument("--tudo", action="store_true", help="mostra a lista inteira dos que copiam")
    a = p.parse_args(argv)
    if a.simular and a.gravar:
        p.error("use --simular OU --gravar")
    asyncio.run(_rodar(a))
    return 0


if __name__ == "__main__":
    sys.exit(main())
