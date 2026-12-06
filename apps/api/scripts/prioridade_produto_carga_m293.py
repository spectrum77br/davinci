"""M-293 item 5 — carga ÚNICA: a Prioridade da Tabela de Preços passa para o PRODUTO (Estoque).
CONFERE por padrão (02/12/2026).

================================================================ DESFAZER (com o OK do dono)
A carga guarda, antes de gravar, cada número que ela toca em
`produto_regras_backup_m293_<AAAAMMDD>` (o dia em que gravou): a chave (`sku_base`), se a linha
já existia (`existia`), a prioridade de antes (`prioridade_antes`, sempre vazia: a carga só grava
onde não havia), a que ela gravou (`prioridade_nova`) e quem/quando da linha. No banco:
  1. volta a prioridade de antes, só onde ainda está a que a carga gravou (o que alguém escolheu
     depois no Estoque fica):
       UPDATE produto_regras r SET prioridade_estoque = b.prioridade_antes,
              atualizado_por = b.atualizado_por,
              atualizado_em = coalesce(b.atualizado_em, r.atualizado_em)
         FROM produto_regras_backup_m293_<AAAAMMDD> b
        WHERE b.sku_base = r.sku_base
          AND r.prioridade_estoque IS NOT DISTINCT FROM b.prioridade_nova;
  2. (opcional) apaga as linhas que a carga CRIOU e que ficaram sem nada (como se nunca tivessem
     existido; a que ganhou outro campo depois fica):
       DELETE FROM produto_regras r USING produto_regras_backup_m293_<AAAAMMDD> b
        WHERE b.sku_base = r.sku_base AND NOT b.existia
          AND NOT EXISTS (SELECT 1 FROM jsonb_each(to_jsonb(r) - 'sku_base' - 'sku'
                          - 'atualizado_por' - 'atualizado_em') c WHERE c.value <> 'null'::jsonb
                          AND (c.key, c.value) NOT IN (('compras', 'false'), ('vendas', 'true')));
  (M-518/M-525, 06/12/2026, migration 0580: os interruptores Compras e Vendas nunca são vazios; com
  o padrão, Compras Não e Vendas Sim, a linha conta como "sem nada".)
  (`atualizado_em` não aceita vazio: na linha que a carga criou, a cópia não tem data e fica a
  que está — o passo 2 apaga a linha. Sem o prefixo davinci.: o search_path do usuário davinci
  é "$user". Só alguns números: acrescente `AND r.sku_base IN (...)`.) ATENÇÃO: com o código
  da M-293 no ar, desfazer a carga tira a prioridade dos números da lista — o robô para de
  trocar para eles (é a do produto que vale). Para voltar ao robô antigo, PRIMEIRO volta o
  código (deploy de antes da M-293), DEPOIS desfaz (a coluna da Tabela de Preços nunca foi
  apagada: o robô antigo volta a lê-la). A cópia é uma tabela à parte ("backup" no nome = fora do
  Histórico): apague-a só quando o dono disser.

================================================================ O PEDIDO
M-293 ("Robô da prioridade (servidor)", 02/12/2026; aprovado com fotos na Prévia 78: "manda o
produto; as da Tabela migram para ele"): o robô passa a ler a prioridade DO PRODUTO
(`produto_regras.prioridade_estoque`, pelo número sem a tag), e a da linha da Tabela de Preços
(`pricing_products.prioridade_estoque`) deixa de valer. Sem esta carga, os números que hoje têm
prioridade na Tabela a perderiam no dia da publicação.

ORDEM (NÃO MUDAR): coluna do produto no banco (migration 0551, M-292) → "conferir" (este script,
o padrão: só lista; se diferir do EXEMPLO, o dono vê) → "gravar" → o código da M-293 entra no main
(API, worker e ERP juntos) → "conferir" de novo: "Diferenças: 0". Da carga à publicação, ninguém
mexe na Prioridade da Tabela de Preços. Depois de publicar, só "conferir". No "conferir" de antes
da publicação, o dono olha também "Começam a trocar pedidos quando a M-293 for publicada … (só no
produto)": no EXEMPLO, 0 (a prioridade gravada no produto pelo PUT da M-292 e fora da Tabela não
entra nas Diferenças, mas passa a trocar pedidos na publicação).

COMO PUBLICAR (revisão de 02/12/2026; a M-292 e a M-293 estão no mesmo ramo):
  (1) O MELHOR — a M-292 sobe sozinha, num commit e num deploy antes (o padrão serve: a 0551 cria
      a coluna vazia e o robô de hoje continua lendo a Tabela). Com a imagem da M-292 no ar:
      "conferir" e "gravar" pela entrada padrão (Uso, "ANTES da publicação", abaixo). Só então a
      M-293 sobe (deploy padrão) e, depois, "conferir": "Diferenças: 0".
  (2) NUM DEPLOY SÓ (M-292 e M-293 juntas): NÃO usar o `davinci-deploy` — ele faz o alembic e o
      `up -d` sem parar no meio, e o worker subiria lendo o produto ainda vazio: dg052, dg053,
      dg054 e dg115 perderiam a prioridade até alguém rodar o "gravar". À mão, com a trava do deploy
      (/run/davinci/deploy.lock), cada comando docker com `</dev/null` (compose = docker compose -f
      docker-compose.yml -f docker-compose.prod.yml):
        compose build
        compose run --rm -T api uv run --no-sync alembic upgrade head
        conferir NO BANCO (a saída do alembic não basta): SELECT version_num FROM
          davinci.alembic_version (0551 ou depois) e a coluna prioridade_estoque de produto_regras
          em information_schema.columns — sem ela, PARAR (o robô novo não acha prioridade nenhuma)
        compose run --rm -T api python -m scripts.prioridade_produto_carga_m293 conferir
          (o dono vê: os 4 números = sp, nada mais; "Começam a trocar … (só no produto): 0")
        compose run --rm -T api python -m scripts.prioridade_produto_carga_m293 gravar
        compose up -d   (pelado, sem nomes de serviço)
        compose exec -T api python -m scripts.prioridade_produto_carga_m293   → "Diferenças: 0"
      Os containers antigos (o robô de hoje, que lê a Tabela) seguem no ar até o `up -d`: nenhum
      pedido fica sem a prioridade no meio.

EXEMPLO (02/12/2026): das 94 linhas, só a A17 Pro Max 12.128 (dg052,dg053,dg054,dg115) tem
prioridade (sp). A carga grava os 4 números = sp, nada mais.

A LEITURA é a do mapa do robô de HOJE (services/prioridade_estoque._mapa_prioridades até a M-293),
copiada aqui e congelada (este script NÃO importa o código novo — roda antes dele):
  * as linhas de `pricing_products` com prioridade preenchida (todas: de todos os usuários, ativas
    ou não, como o mapa lia);
  * cada código da coluna SKU (separados por vírgula, com ou sem a tag; do kit, a 1ª peça) vira o
    número: minúsculo, sem a tag do fim (ci/pi/ra/sa/sp/us/cd; dg053.ci → dg053);
  * o mesmo número com tags diferentes (em linhas diferentes ou na mesma) é CONFLITO: o mapa de
    hoje descarta (o robô não troca), então a carga também não grava.

O QUE GRAVA: `produto_regras.prioridade_estoque` = a tag sem o ponto ("sp"), pela chave
`sku_base` = o número. Sem registro, cria (como o PUT do Estoque: a linha só com a chave e a
prioridade). `atualizado_por` vazio e `atualizado_em` = agora: a carga não é pedido de pessoa, e o
Histórico (Sistema › Histórico) não a mostra (como as cargas M-210, Cor e Condição).

NÃO GRAVA e LISTA (para o dono):
  * ".us ou .cd" — a tag da linha não é de venda (.us usado, .cd CD): o robô novo nunca a usa e o
    banco nem aceita;
  * "Conflito entre linhas" — o número aparece com tags diferentes;
  * "Já tinha no produto" — o produto já tem prioridade (escolhida no Estoque): fica a dele. Com a
    mesma tag, nada a fazer (é o que a carga já gravada mostra na 2ª rodada); com outra, conta como
    diferença para o dono ver.
GRAVA e AVISA: "Tag sem produto ativo" — não há <número>.<tag> simples e ativo no Estoque (o PUT do
Estoque recusaria). Grava para o robô seguir como hoje: ele já não troca sem o produto e o saldo
no destino.

CONFERIR (o padrão): só lê. A conexão é aberta com `default_transaction_read_only=on` — o banco
recusa qualquer escrita, mesmo por engano.

GRAVAR (`--gravar` ou `gravar`): numa transação só (ou entra tudo, ou nada — erro no meio, nada
gravado, nem a cópia):
  a) TRAVA e CONFERE: as linhas de `produto_regras` dos números relidas com `FOR UPDATE` (o PUT do
     Estoque no mesmo número espera o commit). Número que ganhou prioridade entre a leitura e a
     trava NÃO é mexido e sai em "Já tinha no produto";
  b) a CÓPIA (ver DESFAZER) vai para `produto_regras_backup_m293_<AAAAMMDD>` (criada se não
     existe);
  c) cada número: INSERT … ON CONFLICT … DO UPDATE só onde a prioridade AINDA está vazia (a
     condição vai no próprio comando);
  d) commit no fim.
IDEMPOTENTE: rodar de novo não grava nada (os números já têm a prioridade: "Já tinha no produto",
a mesma tag) e não cria cópia nova. E "gravar" com uma cópia de carga anterior no banco
(`produto_regras_backup_m293_*`) RECUSA, sem gravar nada: depois da carga, só "conferir" — senão,
com o código da M-293 no ar, a carga devolveria a prioridade que alguém tirou no Estoque.

Uso (dentro do container da API). ANTES da publicação da M-293 (a carga vem antes; o arquivo ainda
não está na imagem), pela entrada padrão, a partir da pasta da API no checkout com a M-293:
    docker compose ... exec -T api python - < scripts/prioridade_produto_carga_m293.py
    docker compose ... exec -T api python - --gravar < scripts/prioridade_produto_carga_m293.py
DEPOIS da publicação (só conferir):
    docker compose ... exec -T api python -m scripts.prioridade_produto_carga_m293

  conferir | --conferir   só lista (o padrão)
  gravar   | --gravar     grava (com a cópia antes)
"""

# ruff: noqa: T201

from __future__ import annotations

import argparse
import asyncio
import re
import sys
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import func, literal_column, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.db as _db
from app.config import get_settings
from app.models import PricingProduct, ProdutoRegra
from app.services import produto_prioridade
from app.services.estoque_familia import LOTES_DE_VENDA
from app.services.sku_tags import SUFFIX_TAGS

PREFIXO_COPIA = "produto_regras_backup_m293_"

MOTIVO_US_CD = ".us ou .cd"
MOTIVO_CONFLITO = "Conflito entre linhas"
MOTIVO_JA_TINHA = "Já tinha no produto"
MOTIVOS = (MOTIVO_US_CD, MOTIVO_CONFLITO, MOTIVO_JA_TINHA)
ROTULO_MUDARAM = "ganharam prioridade durante a carga (não mexi)"


# --------------------------------------------------------------- a leitura de hoje (congelada)


def _tag_de(pedaco: str) -> str | None:
    """A tag do fim de UM pedaço (dg053.ci → ci), ou None: a do mapa de hoje
    (prioridade_estoque._tag_de) — último segmento depois do "." em SUFFIX_TAGS."""
    if "." in pedaco:
        tail = pedaco.rsplit(".", 1)[1].strip().lower()
        if tail in SUFFIX_TAGS:
            return tail
    return None


def numero_de(entrada: str) -> str:
    """O número do código como o mapa de hoje lê: a 1ª peça do kit, minúscula, sem a tag do fim
    (" DG053.CI+a001.ci " → "dg053"; "b001.12" → "b001.12")."""
    p = (entrada or "").strip().lower().split("+")[0].strip()
    tag = _tag_de(p)
    return p[: -(len(tag) + 1)] if tag else p


def _tag_da_linha(valor: str | None) -> str:
    """A prioridade gravada na linha, sem o ponto e minúscula ("SP", ".sp" → "sp")."""
    return (valor or "").strip().lower().lstrip(".")


@dataclass(frozen=True)
class Linha:
    """Uma linha da Tabela de Preços com prioridade (o que a carga lê)."""

    id: str
    sku: str  # a coluna SKU, como está ("dg052,dg053,dg054,dg115")
    nome: str
    prioridade: str  # como está na linha


@dataclass(frozen=True)
class Alvo:
    """O <número>.<tag> no Estoque: simples e ativo (a regra de services/produto_prioridade)."""

    sku: str
    ativo: bool
    estoque: int | None = None


@dataclass
class Numero:
    """Um número (a chave `sku_base`) com o que a Tabela diz e o que a carga faz com ele."""

    base: str
    tags: dict[str, list[Linha]] = field(default_factory=dict)  # tag → as linhas que a dizem
    no_produto: str | None = None  # a prioridade que o produto já tem (produto_regras)
    alvo: Alvo | None = None
    motivo: str = ""  # por que não grava (vazio = grava)
    # GRAVAR: a prioridade que o produto ganhou entre a leitura e a trava (não mexe).
    agora: str | None = None

    @property
    def tag(self) -> str | None:
        """A tag da Tabela (None no conflito)."""
        return next(iter(self.tags)) if len(self.tags) == 1 else None

    @property
    def grava(self) -> bool:
        return not self.motivo and self.agora is None

    @property
    def sem_ativo(self) -> bool:
        """Grava e avisa: não há <número>.<tag> simples e ativo no Estoque."""
        return self.alvo is None or not self.alvo.ativo

    @property
    def diferente(self) -> bool:
        """Diferença entre a Tabela e o produto: a carga grava, ou o produto tem outra tag."""
        if self.agora is not None:
            return self.agora != self.tag
        if self.grava:
            return True
        return self.motivo == MOTIVO_JA_TINHA and self.no_produto != self.tag


@dataclass
class Plano:
    linhas: list[Linha]
    numeros: list[Numero]
    so_no_produto: dict[str, str]  # número → tag: escolhida no Estoque, fora da Tabela

    @property
    def gravam(self) -> list[Numero]:
        return [n for n in self.numeros if n.grava]

    def com_motivo(self, motivo: str) -> list[Numero]:
        return [n for n in self.numeros if n.motivo == motivo]

    @property
    def mudaram(self) -> list[Numero]:
        return [n for n in self.numeros if n.agora is not None]

    @property
    def sem_ativo(self) -> list[Numero]:
        return [n for n in self.gravam if n.sem_ativo]

    @property
    def diferencas(self) -> int:
        return sum(1 for n in self.numeros if n.diferente)


def ler_tabela(linhas: Iterable[Linha]) -> dict[str, Numero]:
    """Os números que a Tabela de Preços diz, com as tags e as linhas de cada um — a leitura do mapa
    de hoje, sem descartar nada (o conflito e o .us/.cd ficam marcados no plano)."""
    numeros: dict[str, Numero] = {}
    for linha in linhas:
        tag = _tag_da_linha(linha.prioridade)
        if not tag:
            continue
        for entrada in (linha.sku or "").split(","):
            if not entrada.strip():
                continue
            base = numero_de(entrada)
            if not base:
                continue
            n = numeros.setdefault(base, Numero(base))
            vistas = n.tags.setdefault(tag, [])
            if linha not in vistas:
                vistas.append(linha)
    return numeros


def planejar(
    linhas: Iterable[Linha],
    no_produto: Mapping[str, str],
    alvos: Mapping[str, Alvo],
) -> Plano:
    """O que a carga faria. Função PURA (nada de banco).

    `linhas` = as linhas da Tabela de Preços com prioridade; `no_produto` = {sku_base: tag} das
    prioridades que os produtos já têm (`produto_regras`); `alvos` = {"dg054.sp": Alvo} dos
    <número>.<tag> procurados no Estoque (o que não veio = não existe)."""
    lista = list(linhas)
    numeros = ler_tabela(lista)
    for n in numeros.values():
        n.no_produto = no_produto.get(n.base) or None
        if len(n.tags) > 1:
            n.motivo = MOTIVO_CONFLITO
        elif n.tag not in LOTES_DE_VENDA:
            n.motivo = MOTIVO_US_CD
        elif n.no_produto is not None:
            n.motivo = MOTIVO_JA_TINHA
        else:
            codigo = f"{n.base}.{n.tag}"
            n.alvo = alvos.get(codigo) or Alvo(codigo, ativo=False)
    so_no_produto = {b: t for b, t in sorted(no_produto.items()) if t and b not in numeros}
    return Plano(lista, sorted(numeros.values(), key=lambda n: n.base), so_no_produto)


# --------------------------------------------------------------- o banco


def _q(nome: str) -> str:
    """Um identificador entre aspas (o schema e a tabela da cópia)."""
    return '"' + nome.replace('"', '""') + '"'


def tabela_da_copia(dia: date | None = None) -> str:
    """O nome da tabela da cópia: produto_regras_backup_m293_<AAAAMMDD>."""
    nome = PREFIXO_COPIA + (dia or date.today()).strftime("%Y%m%d")
    assert re.fullmatch(r"[a-z0-9_]+", nome)
    return nome


async def copias_anteriores(session: AsyncSession) -> list[str]:
    """As cópias de uma carga já gravada (`produto_regras_backup_m293_*`, no schema do banco)."""
    return list(
        (
            await session.execute(
                text(
                    "SELECT table_name FROM information_schema.tables WHERE table_schema = :s "
                    "AND left(table_name, :n) = :p ORDER BY table_name"
                ),
                {"s": get_settings().database_schema, "n": len(PREFIXO_COPIA), "p": PREFIXO_COPIA},
            )
        ).scalars()
    )


async def carregar_plano(session: AsyncSession) -> Plano:
    """Só LEITURA, número fixo de consultas: as linhas da Tabela com prioridade, as prioridades dos
    produtos e (uma leitura de `products`) os <número>.<tag> procurados."""
    linhas = [
        Linha(str(r.id), r.sku or "", r.name or "", r.prioridade_estoque or "")
        for r in (
            await session.execute(
                select(
                    PricingProduct.id,
                    PricingProduct.sku,
                    PricingProduct.name,
                    PricingProduct.prioridade_estoque,
                )
                .where(PricingProduct.prioridade_estoque.is_not(None))
                .order_by(PricingProduct.sku, PricingProduct.id)
            )
        ).all()
    ]
    no_produto: dict[str, str] = dict(
        (
            await session.execute(
                select(ProdutoRegra.sku_base, ProdutoRegra.prioridade_estoque).where(
                    ProdutoRegra.prioridade_estoque.is_not(None)
                )
            )
        ).all()
    )
    procurados = {
        f"{n.base}.{n.tag}"
        for n in ler_tabela(linhas).values()
        if n.tag in LOTES_DE_VENDA and n.base not in no_produto
    }
    # A regra do Estoque (M-292): simples (formato S ou vazio) e ativo (situação A ou vazia); o
    # código repetido vale pela linha simples e ativa.
    cadastro = await produto_prioridade._do_cadastro(session, procurados)
    alvos = {
        codigo: Alvo(linha.sku, ativo=linha.opcao, estoque=linha.estoque)
        for codigo, linha in cadastro.items()
    }
    return planejar(linhas, no_produto, alvos)


async def travar_e_conferir(session: AsyncSession, plano: Plano) -> dict[str, tuple]:
    """(a) Relê com `FOR UPDATE` as linhas de `produto_regras` dos números que gravam (na ordem da
    chave). O número que ganhou prioridade depois da leitura sai do plano (`agora`). Devolve
    {sku_base: (atualizado_por, atualizado_em)} das linhas que existem. NÃO faz commit."""
    alvo = sorted(n.base for n in plano.gravam)
    if not alvo:
        return {}
    linhas = (
        await session.execute(
            select(
                ProdutoRegra.sku_base,
                ProdutoRegra.prioridade_estoque,
                ProdutoRegra.atualizado_por,
                ProdutoRegra.atualizado_em,
            )
            .where(ProdutoRegra.sku_base.in_(alvo))
            .order_by(ProdutoRegra.sku_base)
            .with_for_update()
        )
    ).all()
    existem: dict[str, tuple] = {}
    for base, prio, por, em in linhas:
        existem[base] = (por, em)
        if prio is not None:
            n = next(n for n in plano.numeros if n.base == base)
            n.agora = prio
    return existem


async def guardar_copia(
    session: AsyncSession, plano: Plano, existem: Mapping[str, tuple], tabela: str
) -> int:
    """(b) Cria (se preciso) a tabela da cópia e guarda nela os números que gravam, como estão.
    Devolve quantos. NÃO faz commit."""
    schema = get_settings().database_schema
    alvo = f"{_q(schema)}.{_q(tabela)}"
    await session.execute(
        text(
            f"CREATE TABLE IF NOT EXISTS {alvo} ("
            "sku_base text NOT NULL, existia boolean NOT NULL, prioridade_antes text, "
            "prioridade_nova text NOT NULL, atualizado_por uuid, atualizado_em timestamptz, "
            "guardado_em timestamptz NOT NULL DEFAULT now())"
        )
    )
    linhas: list[dict] = []
    for n in plano.gravam:
        por, em = existem.get(n.base, (None, None))
        linhas.append(
            {
                "sku_base": n.base,
                "existia": n.base in existem,
                "prioridade_antes": None,
                "prioridade_nova": n.tag,
                "atualizado_por": por,
                "atualizado_em": em,
            }
        )
    if linhas:
        # A tabela: o schema da configuração e o nome fixo com a data (tabela_da_copia).
        await session.execute(
            text(
                f"INSERT INTO {alvo} (sku_base, existia, prioridade_antes, "  # noqa: S608
                "prioridade_nova, atualizado_por, atualizado_em) VALUES (:sku_base, :existia, "
                ":prioridade_antes, :prioridade_nova, :atualizado_por, :atualizado_em)"
            ),
            linhas,
        )
    return len(linhas)


async def aplicar(session: AsyncSession, plano: Plano) -> Counter:
    """(c) Um comando por número: cria a linha (como o PUT) ou grava na que existe, só onde a
    prioridade AINDA está vazia. NÃO faz commit. Devolve o que mudou de verdade."""
    feito: Counter = Counter()
    for n in plano.gravam:
        stmt = pg_insert(ProdutoRegra).values(
            sku_base=n.base, prioridade_estoque=n.tag, atualizado_por=None
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=[ProdutoRegra.sku_base],
            set_={
                "prioridade_estoque": stmt.excluded.prioridade_estoque,
                "atualizado_por": None,
                "atualizado_em": func.now(),
            },
            where=ProdutoRegra.prioridade_estoque.is_(None),
        ).returning(literal_column("(xmax = 0)").label("criada"))
        criada = (await session.execute(stmt)).scalar_one_or_none()
        if criada is None:
            continue  # ganhou prioridade no meio (a condição do comando segurou)
        feito["números gravados"] += 1
        feito["  (linha criada, como o PUT)" if criada else "  (linha que já existia)"] += 1
        feito[f"números gravados — .{n.tag}"] += 1
        if n.sem_ativo:
            feito["números gravados sem o produto da tag ativo (aviso)"] += 1
    return feito


# --------------------------------------------------------------- a saída


def _linhas_de(n: Numero, tag: str) -> str:
    return "; ".join(f"“{x.sku}” ({x.nome or 'sem nome'})" for x in n.tags[tag])


def _numero(n: Numero) -> str:
    if n.motivo == MOTIVO_CONFLITO:
        tags = " × ".join(f".{t} em {_linhas_de(n, t)}" for t in sorted(n.tags))
        return f"  {n.base}: {tags}"
    tag = n.tag or ""
    texto = f"  {n.base} → .{tag} — {_linhas_de(n, tag)}"
    if n.motivo == MOTIVO_JA_TINHA:
        tem = n.agora or n.no_produto
        texto += " — o produto já tem " + (
            f".{tem}: a mesma (nada a fazer)" if tem == tag else f".{tem}: fica a dele"
        )
    elif not n.motivo and n.alvo is not None:
        if n.sem_ativo:
            texto += f" — AVISO: não há {n.alvo.sku} simples e ativo no Estoque (gravo assim mesmo)"
        else:
            texto += f" — {n.alvo.sku}: {n.alvo.estoque} em estoque"
    return texto


def imprimir(plano: Plano, *, gravar: bool, saida: Callable[[str], None] = print) -> None:
    saida(
        "M-293 — Prioridade da Tabela de Preços → produto (Estoque): GRAVANDO (com a cópia antes)"
        if gravar
        else "M-293 — Prioridade da Tabela de Preços → produto (Estoque): CONFERIR, nada é "
        "gravado (para gravar: --gravar)"
    )
    saida(f"\nLinhas da Tabela de Preços com Prioridade ({len(plano.linhas)}):")
    for x in plano.linhas:
        saida(f"  “{x.sku}” ({x.nome or 'sem nome'}): {x.prioridade}")
    grava = plano.gravam
    saida(f"\nA gravar no produto ({len(grava)}) — número → tag:")
    for n in grava:
        saida(_numero(n))
    for motivo in MOTIVOS:
        grupo = plano.com_motivo(motivo)
        saida(f"\nNão gravo — {motivo} ({len(grupo)}):")
        for n in grupo:
            saida(_numero(n))
    aviso = plano.sem_ativo
    saida(f"\nTag sem produto ativo — gravo e aviso ({len(aviso)}):")
    for n in aviso:
        saida(_numero(n))
    saida(
        f"\nSó no produto — escolhida no Estoque, fora da Tabela; a carga não mexe "
        f"({len(plano.so_no_produto)}):"
    )
    for base, tag in plano.so_no_produto.items():
        saida(f"  {base} → .{tag}")
    saida(
        f"\nDiferenças entre a Tabela e o produto: {plano.diferencas} "
        "(o que a carga grava + o produto com outra tag)"
    )
    # Revisão da M-293 (02/12/2026): a prioridade que já está no produto e não na Tabela (gravada
    # pelo PUT da M-292) não entra nas Diferenças, mas passa a trocar pedidos no dia em que a M-293
    # for publicada — o dono confere este número junto do total.
    saida(
        f"Começam a trocar pedidos quando a M-293 for publicada, sem estar na Tabela (só no "
        f"produto): {len(plano.so_no_produto)} — no EXEMPLO de 02/12, 0"
    )


def imprimir_mudaram(plano: Plano, saida: Callable[[str], None] = print) -> None:
    if plano.mudaram:
        saida(
            "\nGanharam prioridade durante a carga — NÃO mexi (alguém escolheu no Estoque entre a "
            f"leitura e a trava) ({len(plano.mudaram)}):"
        )
        for n in plano.mudaram:
            saida(f"  {n.base}: a Tabela diz .{n.tag}; o produto ficou com .{n.agora}")


def _engine_so_leitura():
    """A conexão do CONFERIR: o banco recusa qualquer escrita (default_transaction_read_only)."""
    s = get_settings()
    return create_async_engine(
        s.database_url,
        pool_size=1,
        max_overflow=0,
        connect_args={
            "server_settings": {
                "application_name": f"{s.app_name}-m293-conferir",
                "default_transaction_read_only": "on",
            }
        },
    )


async def rodar(
    session: AsyncSession,
    *,
    gravar: bool,
    saida: Callable[[str], None] = print,
    dia: date | None = None,
) -> tuple[Plano, Counter]:
    """Planeja, mostra e — só com `gravar` — trava e confere, guarda a cópia, grava e faz o commit
    (um só, no fim; qualquer erro desfaz tudo). Devolve (o plano, o que foi gravado de verdade)."""
    plano = await carregar_plano(session)
    imprimir(plano, gravar=gravar, saida=saida)
    feito: Counter = Counter()
    if not gravar:
        await session.rollback()
        saida("\nCONFERIR — nada foi gravado. Para gravar: --gravar")
        return plano, feito
    anteriores = await copias_anteriores(session)
    if anteriores:
        await session.rollback()
        saida(
            f"\nRECUSADO — a carga já foi gravada (cópia em {', '.join(anteriores)}): depois da "
            "carga, só conferir. Nada foi gravado."
        )
        return plano, feito
    if not plano.gravam:
        await session.rollback()
        saida("\nNada a gravar (nenhum número muda): nenhuma cópia criada.")
        return plano, feito
    tabela = tabela_da_copia(dia)
    try:
        existem = await travar_e_conferir(session, plano)
        if not plano.gravam:
            await session.rollback()
            imprimir_mudaram(plano, saida)
            saida("\nNada gravado: todos ganharam prioridade durante a carga; nenhuma cópia.")
            feito[ROTULO_MUDARAM] = len(plano.mudaram)
            return plano, feito
        feito["linhas na cópia"] = await guardar_copia(session, plano, existem, tabela)
        feito.update(await aplicar(session, plano))
        if plano.mudaram:
            feito[ROTULO_MUDARAM] = len(plano.mudaram)
        await session.commit()
    except BaseException:
        await session.rollback()
        saida("\nERRO — nada foi gravado (nem a cópia).")
        raise
    saida(f"\nGravado. Cópia das linhas em {tabela} ({feito['linhas na cópia']} linhas).")
    for nome, n in feito.items():
        saida(f"  {nome}: {n}")
    imprimir_mudaram(plano, saida)
    return plano, feito


def _argumentos(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="prioridade_produto_carga_m293",
        description="M-293: a Prioridade da Tabela de Preços passa para o produto (confere por "
        "padrão).",
    )
    p.add_argument(
        "modo",
        nargs="?",
        choices=("conferir", "gravar"),
        default=None,
        help="conferir (o padrão) ou gravar",
    )
    bandeira = p.add_mutually_exclusive_group()
    bandeira.add_argument("--conferir", action="store_true", help="só lista (o padrão)")
    bandeira.add_argument("--gravar", action="store_true", help="grava, com a cópia antes")
    args = p.parse_args(argv)
    if (args.modo == "conferir" and args.gravar) or (args.modo == "gravar" and args.conferir):
        p.error("escolha um modo só: conferir ou gravar")
    args.gravar = args.gravar or args.modo == "gravar"
    return args


async def _rodar(args: argparse.Namespace) -> int:
    if args.gravar:
        async with _db.SessionLocal() as session:
            await rodar(session, gravar=True)
        return 0
    engine = _engine_so_leitura()
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as session:
            await rodar(session, gravar=False)
    finally:
        await engine.dispose()
    return 0


def main(argv: list[str] | None = None) -> int:
    return asyncio.run(_rodar(_argumentos(argv)))


if __name__ == "__main__":
    sys.exit(main())
