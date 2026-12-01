"""Carga do Modelo NOSSO das malas (Lisa M2…) no Produtos 2 — EM SECO por padrão (30/11/2026).

Pedido do Eduardo (prévia aprovada em 30/11/2026): a coluna Modelo da lista do Produtos 2 passa a
mostrar, para a mala, o modelo NOSSO — a linha que o nome do produto já diz ("Mala Lisa M2 tamanho
18 - Roxa (DT - DTLG014 - DT17)" → Lisa M2). Hoje ela mostra o modelo da linha da Tabela de Preços
(ABS, PP…), porque o Modelo DIGITADO (`produto_regras.modelo`, migration 0525) está vazio em todas
as malas. Este script propõe (e, com `--commit`, grava) o modelo nosso no Modelo digitado: a regra
de sempre (services/produto_certificado.modelo_do_produto) passa a mostrá-lo com origem "digitado"
e a pessoa continua podendo trocar no cadastro. O modelo da linha não se perde: a caixinha da
lista o mostra em "Linha da tabela".

Regras:
  (a) só produto cujo NOME dá a linha (services/produto_modelo_mala.linha_da_mala): "Mala Lisa M2
      tamanho…", "Kit Malas Lisa M2 tamanho…", "Kit 6 Malas Lisa M2 - …". Celular, eletro e
      acessório ficam de fora.
  (a2) a mala cujo nome NÃO diz a linha — só o código do modelo ("Kit 4 Malas M4 tamanho
      10.12.20.24 Polegadas - Preto") ou só o nome ("Mala Chanfrada tamanho 26 - Coral") — recebe
      a linha da FAMÍLIA dela (o código cortado no primeiro "+" e no primeiro ".": b039.20,
      b039.10.12.20.24 e b039.10.12.20.24+a075+bp003+a076 são da família b039) quando TODOS os
      outros produtos não excluídos da família que dizem a linha no nome dizem a mesma
      (b039.* → Losangulo M4). A linha nunca é adivinhada pelo código sozinho. A família diz
      linhas diferentes: não grava e sai em "Dúvidas". Ninguém da família diz a linha: fica como
      está, na lista "Malas sem a linha no nome".
  (b) só onde o Modelo digitado está VAZIO: nunca troca o que alguém digitou (se o digitado é
      diferente do que o nome diz, o digitado fica e a linha sai em "Dúvidas").
  (c) nunca para o produto cujo CERTIFICADO manda no modelo (certificado com número e modelo: o
      cadastro trava o campo). O certificado é o do cadastro (`certificado_do_produto`: a coluna
      SKU de Importação › Certificações pela família; senão o gravado na linha da Tabela de Preços
      que lista o código, achada como o ERP acha — o código inteiro, o código antes do "+", a
      família). Dois gravados possíveis para o mesmo código: basta um mandar para não gravar.
      Como o modelo é da chave (regra e), basta o certificado mandar em UMA tag para nenhuma tag
      daquela chave gravar: todas saem em "Dúvidas".
  (d) nunca para produto EXCLUÍDO (situação E no Bling). Ativo e inativo entram (a lista do
      Produtos 2 mostra os dois).
  (e) o modelo é da CHAVE do produto (`sku_base`, o código sem a tag de envio: vale para todas as
      tags). Tags da mesma chave cujos nomes dizem linhas diferentes: NENHUMA grava e todas saem
      em "Dúvidas". Tags que concordam: uma gravação só.
  (f) `--so <arquivo>` restringe aos códigos listados (um por linha; linha vazia e "#" são
      ignorados).

Idempotente: rodar de novo depois de gravar não grava nada (a regra b).

O PLANO é uma função pura (`planejar`: recebe os produtos, os modelos digitados, as tags e quem o
certificado trava; não toca no banco) — `carregar` lê o banco, `aplicar` grava. A gravação é um
comando por produto que só preenche o Modelo VAZIO (duas gravações ao mesmo tempo não se
atropelam e um modelo digitado no meio do caminho não é trocado).

SECO POR PADRÃO: sem `--commit` só lê o banco e mostra o que mudaria — nenhum comando de escrita
é mandado. Gravar em produção só com o OK do Eduardo. Como na carga da Cor, não há pedido de
pessoa: a gravação fica sem `atualizado_por`.

Uso (dentro do container da API):
    docker compose ... exec -T api python -m scripts.produto_modelo_mala_carga
    docker compose ... exec -T api python -m scripts.produto_modelo_mala_carga --commit

  --commit        grava (sem ele, nada é gravado).
  --so ARQUIVO    só os códigos do arquivo (um por linha).
"""

# ruff: noqa: T201

from __future__ import annotations

import argparse
import asyncio
import sys
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as _db
from app.models import PricingProduct, Product, ProdutoRegra
from app.services import produto_certificado as pc
from app.services import produto_modelo_mala as pmm
from app.services.certificacao_produto import Ligacoes, carregar_ligacoes, familia
from app.services.produto_regras import base_valida, codigos_da_linha
from app.services.sku_tag_envio import tags_de_envio

EXCLUIDO = "E"
ORIGEM_NOME = "nome"
ORIGEM_FAMILIA = "familia"

DUVIDA_DIGITADO_DIFERENTE = "modelo digitado diferente do que o nome diz: o digitado fica"
DUVIDA_CERTIFICADO = "o certificado manda no modelo (campo travado): não gravei"
DUVIDA_CERTIFICADO_DA_CHAVE = "o certificado manda no modelo de outra tag do produto: não gravei"
DUVIDA_FAMILIA = "o nome não diz a linha e a família diz linhas diferentes: não gravei"
DUVIDA_ENTRE_TAGS = "tags do mesmo produto com linhas diferentes no nome: não gravei"

TOTAL_GRAVAR = "modelo a gravar"
TOTAL_PELA_FAMILIA = "malas com a linha pela família (o nome não diz a linha)"
TOTAL_FAMILIA_DIVERGE = "nome sem a linha e família com linhas diferentes (nada gravado)"
TOTAL_JA_TEM = "já tem modelo digitado (fica como está)"
TOTAL_CERTIFICADO = "o certificado manda no modelo (nada gravado)"
TOTAL_ENTRE_TAGS = "tags do mesmo produto com linhas diferentes no nome (nada gravado)"
TOTAL_MESMA_CHAVE = "mesma chave de outra tag do produto (uma gravação só)"
TOTAL_EXCLUIDO = "com a linha no nome, mas excluído (nada gravado)"
TOTAL_SEM_CHAVE = "código que não serve de chave (pulado)"


@dataclass(frozen=True)
class Produto:
    sku: str
    nome: str
    situacao: str | None = None


@dataclass(frozen=True)
class Linha:
    """Uma gravação do plano: o Modelo digitado da chave `base` passa a ser `modelo`."""

    sku: str
    base: str
    nome: str
    modelo: str
    # De onde veio a linha: o NOME do produto ou a FAMÍLIA dele (regra a2).
    origem: str = ORIGEM_NOME


@dataclass(frozen=True)
class Duvida:
    sku: str
    motivo: str
    nome: str


@dataclass
class Plano:
    linhas: list[Linha]
    totais: Counter
    # {modelo nosso: quantos produtos o recebem agora}
    por_modelo: Counter = field(default_factory=Counter)
    # Malas (pelo nome) não excluídas cujo nome não diz a linha e que ninguém da família diz:
    # ficam como estão.
    sem_linha: list[Produto] = field(default_factory=list)
    duvidas: list[Duvida] = field(default_factory=list)
    # Códigos do --so que não são produto.
    nao_achados: list[str] = field(default_factory=list)


def _codigo(sku: str | None) -> str:
    return (sku or "").strip().lower()


def ler_lista(caminho: str | Path) -> set[str]:
    """Os códigos do arquivo do `--so`: um por linha, sem olhar maiúsculas; linha vazia e
    comentário ("#") ficam de fora."""
    codigos: set[str] = set()
    for linha in Path(caminho).read_text(encoding="utf-8").splitlines():
        codigo = _codigo(linha.split("#", 1)[0])
        if codigo:
            codigos.add(codigo)
    return codigos


def _excluido(p: Produto) -> bool:
    return (p.situacao or "").strip().upper() == EXCLUIDO


def planejar(
    produtos: Iterable[Produto],
    digitados: Mapping[str, str | None],
    tags: Sequence[str],
    *,
    trava: Callable[[str], bool] | None = None,
    so: Iterable[str] | None = None,
) -> Plano:
    """O que a carga gravaria. Função PURA: nada de banco.

    `produtos` = os produtos (código, nome, situação do Bling; o mesmo código duas vezes vale o
    que não está excluído); `digitados` = {sku_base: Modelo digitado} de `produto_regras`; `tags`
    = a lista "Tag de envio" (para a chave); `trava(sku)` = o certificado manda no modelo desse
    código (sem ela, ninguém é travado); `so` = só estes códigos.

    A linha de cada produto é a do NOME; a mala cujo nome não a diz fica com a da FAMÍLIA quando
    os outros produtos não excluídos da família que a dizem concordam (regra a2). A família, as
    tags da chave e a trava do certificado são decididas com TODOS os produtos, não só os do
    `so`."""
    lista_tags = list(tags)
    so_set = None if so is None else {_codigo(c) for c in so if _codigo(c)}
    totais: Counter = Counter()

    # Um produto por código: o que não está excluído vence o excluído de mesmo código.
    por_codigo: dict[str, Produto] = {}
    for p in sorted(produtos, key=lambda p: (_codigo(p.sku), _excluido(p), p.nome or "")):
        if _codigo(p.sku):
            por_codigo.setdefault(_codigo(p.sku), p)
    totais["produtos"] = len(por_codigo)

    nao_achados: list[str] = []
    if so_set is not None:
        nao_achados = sorted(so_set - set(por_codigo))
        totais["códigos na lista (--so)"] = len(so_set)

    # A linha que o NOME de cada produto diz e, por família, as linhas ditas pelos NÃO excluídos
    # (a2: decidido com TODOS os produtos, também os de fora do --so).
    do_nome = {codigo: pmm.linha_da_mala(p.nome) for codigo, p in por_codigo.items()}
    da_familia: dict[str, Counter] = {}
    for codigo, p in por_codigo.items():
        if do_nome[codigo] is not None and not _excluido(p) and familia(codigo):
            da_familia.setdefault(familia(codigo), Counter())[do_nome[codigo]] += 1

    candidatos: list[tuple[Produto, str, str, str]] = []  # (produto, chave, linha, origem)
    sem_linha: list[Produto] = []
    duvidas: list[Duvida] = []
    for codigo, p in por_codigo.items():
        dentro = so_set is None or codigo in so_set
        linha, origem = do_nome[codigo], ORIGEM_NOME
        if linha is None:
            # (a2) A mala cujo nome não diz a linha: a da família, se a família diz uma só.
            if _excluido(p) or not pmm.parece_mala(p.nome):
                continue
            ditas = da_familia.get(familia(codigo)) or Counter()
            if len(ditas) != 1:
                if dentro and ditas:
                    totais[TOTAL_FAMILIA_DIVERGE] += 1
                    entre = "; ".join(f"{m}: {n}" for m, n in sorted(ditas.items()))
                    duvidas.append(Duvida(p.sku.strip(), f"{DUVIDA_FAMILIA} ({entre})", p.nome))
                elif dentro:
                    sem_linha.append(p)
                continue
            linha, origem = next(iter(ditas)), ORIGEM_FAMILIA
            totais[TOTAL_PELA_FAMILIA] += 1
        else:
            totais["produtos com a linha no nome"] += 1
            if _excluido(p):
                totais[TOTAL_EXCLUIDO] += 1
                continue
        base = base_valida(p.sku, lista_tags)
        if base is None:
            totais[TOTAL_SEM_CHAVE] += 1
            continue
        candidatos.append((p, base, linha, origem))

    # (e) O modelo é da CHAVE: decidido com TODAS as tags (também as de fora do --so).
    linhas_da_base: dict[str, dict[str, str]] = {}
    for p, base, linha, _ in candidatos:
        linhas_da_base.setdefault(base, {})[p.sku.strip()] = linha
    divergentes = {b: por for b, por in linhas_da_base.items() if len(set(por.values())) > 1}
    # (c) Também da chave: o certificado que manda em UMA tag trava todas as tags dela (só é
    # perguntado onde o Modelo digitado está vazio: a regra b vem antes).
    travadas: dict[str, list[str]] = {}
    if trava is not None:
        for p, base, _, _ in candidatos:
            if not (digitados.get(base) or "").strip() and trava(p.sku):
                travadas.setdefault(base, []).append(p.sku.strip())

    plano = Plano([], totais, sem_linha=sem_linha, duvidas=duvidas, nao_achados=nao_achados)
    ja_propostas: set[str] = set()
    for p, base, linha, origem in candidatos:
        if so_set is not None and _codigo(p.sku) not in so_set:
            continue
        sku = p.sku.strip()
        digitado = (digitados.get(base) or "").strip()
        if digitado:  # (b)
            totais[TOTAL_JA_TEM] += 1
            if digitado != linha:
                de_onde = "nome" if origem == ORIGEM_NOME else "família"
                plano.duvidas.append(
                    Duvida(
                        sku,
                        f"{DUVIDA_DIGITADO_DIFERENTE} (digitado: {digitado}; {de_onde}: {linha})",
                        p.nome,
                    )
                )
        elif base in travadas:  # (c)
            totais[TOTAL_CERTIFICADO] += 1
            motivo = DUVIDA_CERTIFICADO
            if sku not in travadas[base]:
                motivo = f"{DUVIDA_CERTIFICADO_DA_CHAVE} ({', '.join(sorted(travadas[base]))})"
            plano.duvidas.append(Duvida(sku, motivo, p.nome))
        elif base in divergentes:  # (e)
            totais[TOTAL_ENTRE_TAGS] += 1
            entre = "; ".join(f"{s}: {m}" for s, m in sorted(divergentes[base].items()))
            plano.duvidas.append(Duvida(sku, f"{DUVIDA_ENTRE_TAGS} ({entre})", p.nome))
        elif base in ja_propostas:
            totais[TOTAL_MESMA_CHAVE] += 1
        else:
            ja_propostas.add(base)
            plano.linhas.append(Linha(sku, base, p.nome, linha, origem))
            plano.por_modelo[linha] += 1
            totais[TOTAL_GRAVAR] += 1
    plano.duvidas.sort(key=lambda d: _codigo(d.sku))  # na ordem dos códigos, como as propostas
    totais["malas sem a linha no nome (ficam como estão)"] = len(sem_linha)
    totais["linhas com dúvida"] = len(plano.duvidas)
    return plano


# --------------------------------------------------------------- o banco


def trava_do_certificado(
    ligacoes: Ligacoes, linhas: Iterable[tuple[str | None, UUID | None]]
) -> Callable[[str], bool]:
    """`trava(sku)`: o certificado do produto tem número e modelo (o cadastro trava o Modelo).

    `linhas` = (os códigos, o certificado gravado) de cada linha da Tabela de Preços. A linha do
    produto é achada como o ERP acha (erp_local/price_table._line_code): o código inteiro, o
    código antes do "+" e, por fim, a família."""
    gravados: dict[str, set[UUID | None]] = {}
    for codigos, certificacao_id in linhas:
        for codigo in codigos_da_linha(codigos):
            gravados.setdefault(codigo.lower(), set()).add(certificacao_id)

    def trava(sku: str) -> bool:
        inteiro = _codigo(sku)
        da_linha: set[UUID | None] = {None}
        for codigo in (inteiro, inteiro.split("+")[0].strip(), familia(inteiro)):
            if codigo in gravados:
                da_linha = gravados[codigo]
                break
        return any(
            pc.tem_numero_e_modelo(pc.certificado_do_produto(sku, g, ligacoes).cert)
            for g in da_linha
        )

    return trava


@dataclass(frozen=True)
class Dados:
    """O que `planejar` precisa, lido do banco de uma vez."""

    produtos: list[Produto]
    digitados: dict[str, str | None]
    tags: list[str]
    trava: Callable[[str], bool]


async def carregar(session: AsyncSession) -> Dados:
    """Só LEITURA, com número fixo de consultas: as tags, os produtos, os modelos digitados, as
    certificações (com a coluna SKU e os "nenhum") e as linhas da Tabela de Preços."""
    tags = await tags_de_envio(session)
    produtos = [
        Produto(sku, nome or "", situacao)
        for sku, nome, situacao in (
            await session.execute(
                select(Product.sku, Product.name, Product.situacao)
                .where(Product.sku.is_not(None))
                .order_by(Product.sku, Product.id)
            )
        ).all()
    ]
    digitados = dict(
        (await session.execute(select(ProdutoRegra.sku_base, ProdutoRegra.modelo))).all()
    )
    ligacoes = await carregar_ligacoes(session)
    linhas = (
        await session.execute(select(PricingProduct.sku, PricingProduct.certificacao_id))
    ).all()
    return Dados(
        produtos, digitados, tags, trava_do_certificado(ligacoes, [(s, c) for s, c in linhas])
    )


async def aplicar(session: AsyncSession, plano: Plano) -> Counter:
    """Grava o plano: um comando por produto, que cria a linha de `produto_regras` ou preenche o
    Modelo VAZIO (modelo que alguém digitou no meio do caminho não é trocado). NÃO faz commit.
    Devolve o que entrou de verdade agora."""
    feito: Counter = Counter()
    for linha in plano.linhas:
        modelo = pc.limpar_modelo(linha.modelo)
        r = await session.execute(
            pg_insert(ProdutoRegra)
            .values(sku_base=linha.base, modelo=modelo, atualizado_por=None)
            .on_conflict_do_update(
                index_elements=[ProdutoRegra.sku_base],
                set_={"modelo": modelo, "atualizado_por": None, "atualizado_em": func.now()},
                where=func.btrim(func.coalesce(ProdutoRegra.modelo, "")) == "",
            )
        )
        feito["modelo gravado"] += r.rowcount
    return feito


def imprimir(plano: Plano, *, commit: bool, saida: Callable[[str], None] = print) -> None:
    saida(
        "CARGA (--commit): gravando o Modelo das malas no Produtos 2"
        if commit
        else "CARGA EM SECO: só mostra — NADA é gravado (para gravar, --commit)"
    )
    saida(f"\nPropostas ({len(plano.linhas)}):")
    for linha in plano.linhas:
        de_onde = f" (pela família {familia(linha.sku)})" if linha.origem == ORIGEM_FAMILIA else ""
        saida(f"  {linha.sku}: Modelo +{linha.modelo}{de_onde} — {linha.nome}")
    saida("\nPor modelo:")
    for modelo, n in sorted(plano.por_modelo.items()):
        saida(f"  {modelo}: {n}")
    saida("\nTotais:")
    for nome, n in plano.totais.items():
        saida(f"  {nome}: {n}")
    saida(f"\nMalas sem a linha no nome ({len(plano.sem_linha)}):")
    for p in plano.sem_linha:
        saida(f"  {p.sku.strip()}: {p.nome}")
    saida(f"\nDúvidas ({len(plano.duvidas)}):")
    for d in plano.duvidas:
        saida(f"  {d.sku}: {d.motivo} — {d.nome}")
    if plano.nao_achados:
        saida(
            f"\nNa lista (--so) e não achados ({len(plano.nao_achados)}): "
            + ", ".join(plano.nao_achados)
        )


async def rodar(
    session: AsyncSession,
    *,
    commit: bool,
    so: Iterable[str] | None = None,
    saida: Callable[[str], None] = print,
) -> tuple[Plano, Counter]:
    """Lê, planeja, mostra e — só com `commit` — grava e faz o commit (um só, no fim: ou entra
    tudo ou nada). Devolve (o plano, o que foi gravado de verdade)."""
    dados = await carregar(session)
    plano = planejar(dados.produtos, dados.digitados, dados.tags, trava=dados.trava, so=so)
    imprimir(plano, commit=commit, saida=saida)
    feito: Counter = Counter()
    if commit:
        feito = await aplicar(session, plano)
        await session.commit()
        saida(f"\nGravado:\n  modelo gravado: {feito['modelo gravado']}")
    else:
        saida("\nEM SECO — nada foi gravado. Passe --commit para gravar.")
    return plano, feito


def _argumentos(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="produto_modelo_mala_carga",
        description="Carga do Modelo nosso das malas (Lisa M2…) no Produtos 2 (seco por padrão).",
    )
    p.add_argument("--commit", action="store_true", help="grava (sem ele, nada é gravado)")
    p.add_argument("--so", metavar="ARQUIVO", help="só os códigos do arquivo (um por linha)")
    return p.parse_args(argv)


async def _rodar(args: argparse.Namespace) -> int:
    so = None
    if args.so:
        try:
            so = ler_lista(args.so)
        except OSError as e:
            print(f"Não consegui ler a lista do --so, nada gravado: {e}", file=sys.stderr)
            return 1
        if not so:
            print("A lista do --so está vazia: nada a fazer.", file=sys.stderr)
            return 1
    # Sessão sem commit automático: no seco nada é gravado nem por engano.
    async with _db.SessionLocal() as session:
        await rodar(session, commit=args.commit, so=so)
    return 0


def main(argv: list[str] | None = None) -> int:
    return asyncio.run(_rodar(_argumentos(argv)))


if __name__ == "__main__":
    sys.exit(main())
