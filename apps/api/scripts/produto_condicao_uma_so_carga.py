"""M-201 item 1 — Condição com um valor só: a carga única (30/11/2026). SIMULA por padrão.

Pedido do dono (Prévia 63, 30/11/2026): "Não existe condição avulso salvado, A condição que existe
é avulso ou salvado ou novo". A Condição do Produtos 2 (`produto_regra_condicoes`, pela chave
`sku_base`) passa a aceitar UMA só (services/produto_condicao.gravar_condicoes); esta carga
deixa uma só nos produtos que ficaram com duas ou mais de antes:

  1. AVULSO e SALVADO/AVARIAD* no NOME e as duas condições (Avulso e Salvado) gravadas → fica só
     Salvado (sai o Avulso; se houver outra a mais, sai também).
  2. Fora disso, produto com 2+ condições gravadas: se a regra pelo nome
     (`produto_condicao.condicao_pelo_nome`: SALVADO/AVARIAD* = Salvado, mesmo com AVULSO; só
     AVULSO = Avulso; "Novo" nunca pelo nome) dá UMA das gravadas, fica só ela; senão NÃO MEXE
     e o produto sai na lista "Ficam como estão" (para o dono decidir no cadastro).
  3. Produto com 0 ou 1 condição: não é olhado.

IDEMPOTENTE: depois de gravar, rodar de novo não acha nada para mudar (os que não mudaram
continuam na lista "Ficam como estão").

O NOME de cada chave: o dos produtos do DaVinci (`products`, todas as situações; o sku_base pelas
tags de Cadastros › Produtos); a chave sem produto na tabela (o Bling excluiu e o DaVinci apagou)
usa o último nome guardado em `products_audit`. Tags da mesma chave com nomes que dão condições
diferentes → não mexe (lista). A situação mostrada é a do DaVinci (situação do Bling): A = ativo,
I = inativo, E = excluído no Bling, "-" = fora da tabela de produtos.

SIMULAR (o padrão): só lê. A conexão é aberta com `default_transaction_read_only=on` — o banco
recusa qualquer escrita, mesmo por engano —, e nada é gravado.

GRAVAR (`--gravar`): numa transação só (ou entra tudo, ou nada):
  a) TRAVA e CONFERE: cada produto que vai mudar é travado com a MESMA trava do PUT
     (`produto_condicao.travar_condicoes`, até o commit) e as condições dele são lidas de novo, já
     travado. Só segue o produto que está como o plano viu (as mesmas linhas: condição, quem e
     quando marcou). O que mudou entre a leitura do plano e a trava (uma pessoa trocou no cadastro,
     a Devolução marcou) NÃO é mexido nem copiado e sai na lista "Mudaram durante a carga" — rodar
     de novo olha esse produto outra vez. Depois da trava, quem grava no mesmo produto (o PUT, a
     Devolução) espera o commit da carga;
  b) a CÓPIA das linhas dos produtos conferidos (as que saem e a que fica, como estão no banco
     travado) vai para a tabela `produto_regra_condicoes_backup_m201_<AAAAMMDD>` (criada se não
     existe; "backup" no nome = fora do gatilho do Histórico), com o nome da condição, quem/quando
     marcou e `acao` ("sai" ou "fica");
  c) cada produto conferido grava pelo MESMO caminho do PUT /api/produto-regras/{sku}
     (`produto_condicao.gravar_condicoes`, lista = a que fica): a mesma trava por produto e a
     mesma regra de uma só;
  d) commit no fim.
  O Histórico (Sistema › Histórico) NÃO mostra a carga: ele registra pedidos de pessoas, e a
  carga não é um (o mesmo da carga de Cor/Condição de 30/11). "Atualizado por": a Condição não tem
  esse campo; a linha que fica continua com o `criado_por`/`criado_em` de quando foi marcada; a que
  sai fica só na cópia. `produto_regras.atualizado_por` (Cor, Margem…) não muda.
  Para desfazer (com o OK do dono), no banco:
    INSERT INTO produto_regra_condicoes (sku_base, condicao_id, criado_por, criado_em)
    SELECT sku_base, condicao_id, criado_por, criado_em
      FROM produto_regra_condicoes_backup_m201_<AAAAMMDD> WHERE acao = 'sai'
    ON CONFLICT DO NOTHING;

Uso (dentro do container da API):
    docker compose ... exec -T api python -m scripts.produto_condicao_uma_so_carga
    docker compose ... exec -T api python -m scripts.produto_condicao_uma_so_carga --gravar

  --simular   só mostra (o padrão)
  --gravar    grava (com a cópia antes)
"""

# ruff: noqa: T201

from __future__ import annotations

import argparse
import asyncio
import re
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.db as _db
from app.config import get_settings
from app.models import Product, ProdutoCadastro, ProdutoCadastroTipo, ProdutoRegraCondicao
from app.models.produto_cadastro import CHAVE_CONDICAO
from app.services import produto_condicao as pcond
from app.services.produto_regras import sku_base

ROTULO = pcond.NOMES_FIXOS
REGRA_AVULSO_SALVADO = "AVULSO e SALVADO no nome + Avulso e Salvado gravados → só Salvado"
REGRA_NOME = "a regra pelo nome dá uma das gravadas → só ela"
SITUACOES = {
    "A": "ativo",
    "I": "inativo",
    "E": "excluído no Bling",
    "?": "sem situação",
    "-": "fora da tabela",
}
PREFIXO_COPIA = "produto_regra_condicoes_backup_m201_"
ROTULO_MUDARAM = "mudaram durante a carga (não mexi)"


@dataclass(frozen=True)
class Condicao:
    """Uma linha gravada de `produto_regra_condicoes` (com o nome e a chave fixa, se tem)."""

    id: UUID
    nome: str
    chave: str | None
    criado_por: UUID | None
    criado_em: datetime | None


@dataclass
class Produto:
    """Um código (chave sku_base) com 2+ condições gravadas e o que a carga faz com ele."""

    base: str
    condicoes: list[Condicao]
    # (sku, nome, situação: A/I/E ou "-" = fora da tabela de produtos)
    nomes: list[tuple[str, str, str]] = field(default_factory=list)
    fica: Condicao | None = None
    regra: str = ""
    motivo: str = ""
    # GRAVAR: as linhas lidas JÁ com a trava, quando não são as que o plano viu (alguém gravou no
    # meio): o produto não é mexido (travar_e_conferir). None = conferido (ou ainda não travado).
    agora: list[Condicao] | None = None

    @property
    def muda(self) -> bool:
        return self.fica is not None and self.agora is None

    @property
    def mudou_no_meio(self) -> bool:
        return self.agora is not None

    @property
    def situacao(self) -> str:
        """A do produto: ativo se alguma tag está ativa; senão inativo; senão excluído; senão
        fora da tabela (só o nome do products_audit) — ou "sem nome"."""
        vistas = {s for _, _, s in self.nomes}
        for s in SITUACOES:
            if s in vistas:
                return s
        return ""

    def gravadas(self) -> str:
        return ", ".join(c.nome for c in self.condicoes)

    def nome(self) -> str:
        return " | ".join(dict.fromkeys(n for _, n, _ in self.nomes)) or "(sem nome)"


@dataclass
class Plano:
    produtos: list[Produto]
    totais: Counter

    @property
    def mudam(self) -> list[Produto]:
        return [p for p in self.produtos if p.muda]

    @property
    def ficam(self) -> list[Produto]:
        return [p for p in self.produtos if p.fica is None]

    @property
    def mudaram(self) -> list[Produto]:
        """Os que o plano mudaria, mas que alguém gravou entre a leitura do plano e a trava."""
        return [p for p in self.produtos if p.mudou_no_meio]


def _q(nome: str) -> str:
    """Um identificador entre aspas (o schema e a tabela da cópia)."""
    return '"' + nome.replace('"', '""') + '"'


def tabela_da_copia(dia: date | None = None) -> str:
    """O nome da tabela da cópia: produto_regra_condicoes_backup_m201_<AAAAMMDD>."""
    nome = PREFIXO_COPIA + (dia or date.today()).strftime("%Y%m%d")
    assert re.fullmatch(r"[a-z0-9_]+", nome)
    return nome


def _decidir(p: Produto) -> None:
    """As regras 1 e 2 do pedido: preenche `fica` e `regra`, ou `motivo` (não mexe)."""
    nomes = [n for _, n, _ in p.nomes]
    if not nomes:
        p.motivo = "sem nome no DaVinci (nem em products nem em products_audit): não mexo"
        return
    pelo_nome = {pcond.condicao_pelo_nome(n) for n in nomes}
    if len(pelo_nome) > 1:
        p.motivo = "tags do mesmo código com nomes que dizem condições diferentes: não mexo"
        return
    regra = pelo_nome.pop()
    if regra is None:
        p.motivo = "o nome não diz AVULSO nem SALVADO/AVARIADO: não mexo"
        return
    achada = next((c for c in p.condicoes if c.chave == regra), None)
    if achada is None:
        p.motivo = f"o nome diz {ROTULO[regra]}, que não está entre as gravadas: não mexo"
        return
    chaves = {c.chave for c in p.condicoes}
    dois_no_nome = all(pcond.nome_tem_avulso(n) and pcond.nome_diz_salvado(n) for n in nomes)
    p.fica = achada
    p.regra = (
        REGRA_AVULSO_SALVADO
        if dois_no_nome and {pcond.CHAVE_AVULSO, pcond.CHAVE_SALVADO} <= chaves
        else REGRA_NOME
    )


async def _tem_tabela(session: AsyncSession, schema: str, tabela: str) -> bool:
    r = await session.execute(
        text("SELECT to_regclass(:nome) IS NOT NULL"), {"nome": f"{_q(schema)}.{_q(tabela)}"}
    )
    return bool(r.scalar())


async def _condicoes_gravadas(
    session: AsyncSession, bases: list[str] | None = None
) -> dict[str, list[Condicao]]:
    """As linhas de `produto_regra_condicoes` por chave, com o nome (A–Z): todas, ou só as das
    `bases`. Uma consulta."""
    consulta = (
        select(
            ProdutoRegraCondicao.sku_base,
            ProdutoRegraCondicao.condicao_id,
            ProdutoCadastro.nome,
            ProdutoCadastroTipo.chave,
            ProdutoRegraCondicao.criado_por,
            ProdutoRegraCondicao.criado_em,
        )
        .join(ProdutoCadastro, ProdutoCadastro.id == ProdutoRegraCondicao.condicao_id)
        .join(ProdutoCadastroTipo, ProdutoCadastroTipo.id == ProdutoCadastro.tipo_id)
        .order_by(ProdutoRegraCondicao.sku_base, ProdutoCadastro.nome)
    )
    if bases is not None:
        consulta = consulta.where(ProdutoRegraCondicao.sku_base.in_(bases))
    por_base: dict[str, list[Condicao]] = {}
    for base, cid, nome, tipo, criado_por, criado_em in (await session.execute(consulta)).all():
        chave = pcond.chave_da_condicao(nome) if tipo == CHAVE_CONDICAO else None
        por_base.setdefault(base, []).append(Condicao(cid, nome, chave, criado_por, criado_em))
    return por_base


def _mesmas_linhas(a: list[Condicao], b: list[Condicao]) -> bool:
    """As mesmas linhas gravadas: a mesma condição, marcada pela mesma pessoa na mesma hora."""
    return {(c.id, c.criado_por, c.criado_em) for c in a} == {
        (c.id, c.criado_por, c.criado_em) for c in b
    }


async def planejar(session: AsyncSession) -> Plano:
    """Só LEITURA: o que a carga faria. Número fixo de consultas (as tags, as condições gravadas,
    os produtos e, se existir, o products_audit), não importa quantos produtos."""
    cad = await pcond.carregar_cadastros(session)
    schema = get_settings().database_schema

    por_base = await _condicoes_gravadas(session)

    totais: Counter = Counter()
    totais["produtos (chaves) com condição gravada"] = len(por_base)
    multiplas = {b: cs for b, cs in por_base.items() if len(cs) > 1}
    totais["com 2 ou mais condições gravadas"] = len(multiplas)
    produtos = {b: Produto(b, cs) for b, cs in sorted(multiplas.items())}

    # Os nomes: os produtos do DaVinci (todas as situações), pela chave.
    for sku, nome, situacao in (
        await session.execute(
            select(Product.sku, Product.name, Product.situacao).order_by(Product.sku, Product.id)
        )
    ).all():
        b = sku_base(sku, cad.tags)
        if b in produtos:
            produtos[b].nomes.append((sku, nome or "", (situacao or "").strip() or "?"))
    # Sem produto na tabela: o último nome guardado quando o DaVinci apagou o produto.
    faltam = {b for b, p in produtos.items() if not p.nomes}
    if faltam and await _tem_tabela(session, schema, "products_audit"):
        for sku, nome in (
            await session.execute(
                # O schema vem da configuração (não do usuário), entre aspas.
                text(
                    f"SELECT DISTINCT ON (lower(sku)) sku, name FROM {_q(schema)}.products_audit "  # noqa: S608
                    "WHERE sku IS NOT NULL ORDER BY lower(sku), deleted_at DESC, id DESC"
                )
            )
        ).all():
            b = sku_base(sku, cad.tags)
            if b in faltam:
                produtos[b].nomes.append((sku, nome or "", "-"))

    for p in produtos.values():
        _decidir(p)
        if p.muda:
            totais[f"mudam — {SITUACOES.get(p.situacao, 'sem nome')}"] += 1
            totais[f"mudam — {p.regra}"] += 1
        else:
            totais["ficam como estão (lista para o dono)"] += 1
    totais["mudam (total)"] = sum(1 for p in produtos.values() if p.muda)
    return Plano(list(produtos.values()), totais)


async def travar_e_conferir(session: AsyncSession, plano: Plano) -> list[Produto]:
    """(a) Trava cada produto que vai mudar com a MESMA trava do PUT (`travar_condicoes`, até o
    commit; na ordem da chave) e relê as condições deles JÁ travados (uma consulta). Quem não está
    como o plano viu (`_mesmas_linhas`) ganha `agora` (o que tem no banco) e sai de `plano.mudam`:
    não é copiado nem gravado. Devolve esses. NÃO faz commit."""
    alvo = sorted(plano.mudam, key=lambda p: p.base)
    for p in alvo:
        await pcond.travar_condicoes(session, p.base)
    agora = await _condicoes_gravadas(session, [p.base for p in alvo]) if alvo else {}
    mudaram: list[Produto] = []
    for p in alvo:
        atuais = agora.get(p.base, [])
        if not _mesmas_linhas(atuais, p.condicoes):
            p.agora = atuais
            mudaram.append(p)
    return mudaram


async def guardar_copia(session: AsyncSession, plano: Plano, tabela: str) -> int:
    """(b) Cria (se preciso) a tabela da cópia e guarda nela TODAS as linhas dos produtos que vão
    mudar, com `acao` 'sai' ou 'fica'. Devolve quantas linhas guardou. NÃO faz commit."""
    schema = get_settings().database_schema
    alvo = f"{_q(schema)}.{_q(tabela)}"
    await session.execute(
        text(
            f"CREATE TABLE IF NOT EXISTS {alvo} ("
            "sku_base text NOT NULL, condicao_id uuid NOT NULL, condicao_nome text, "
            "criado_por uuid, criado_em timestamptz, acao text NOT NULL, "
            "guardado_em timestamptz NOT NULL DEFAULT now())"
        )
    )
    linhas = [
        {
            "sku_base": p.base,
            "condicao_id": c.id,
            "condicao_nome": c.nome,
            "criado_por": c.criado_por,
            "criado_em": c.criado_em,
            "acao": "fica" if p.fica is not None and c.id == p.fica.id else "sai",
        }
        for p in plano.mudam
        for c in p.condicoes
    ]
    if linhas:
        # A tabela: o schema da configuração e o nome fixo com a data (tabela_da_copia).
        await session.execute(
            text(
                f"INSERT INTO {alvo} (sku_base, condicao_id, condicao_nome, criado_por, "  # noqa: S608
                "criado_em, acao) VALUES (:sku_base, :condicao_id, :condicao_nome, :criado_por, "
                ":criado_em, :acao)"
            ),
            linhas,
        )
    return len(linhas)


async def aplicar(session: AsyncSession, plano: Plano) -> Counter:
    """(c) Cada produto pelo caminho do PUT (`gravar_condicoes`, lista = a que fica), sem pessoa.
    NÃO faz commit. Devolve o que mudou de verdade."""
    feito: Counter = Counter()
    for p in plano.mudam:
        assert p.fica is not None
        if await pcond.gravar_condicoes(session, p.base, ator=None, lista={p.fica.id}):
            feito["produtos gravados"] += 1
            feito[f"produtos gravados — {SITUACOES.get(p.situacao, 'sem nome')}"] += 1
        else:
            feito["já estavam com uma só (nada gravado)"] += 1
    return feito


def _linha(p: Produto) -> str:
    sit = SITUACOES.get(p.situacao, "sem nome")
    destino = f"→ {p.fica.nome}" if p.fica is not None else "→ não mexo"
    return f"  {p.base} ({sit}): {p.gravadas()} {destino} — {p.nome()}"


def _linha_mudou(p: Produto) -> str:
    sit = SITUACOES.get(p.situacao, "sem nome")
    agora = ", ".join(c.nome for c in p.agora or []) or "nenhuma"
    return (
        f"  {p.base} ({sit}): o plano viu {p.gravadas()}; na hora de gravar, {agora} — {p.nome()}"
    )


def imprimir_mudaram(plano: Plano, saida: Callable[[str], None] = print) -> None:
    if plano.mudaram:
        saida(
            "\nMudaram durante a carga — NÃO mexi (alguém gravou entre a leitura e a trava; "
            f"rodar de novo olha outra vez) ({len(plano.mudaram)}):"
        )
        for p in plano.mudaram:
            saida(_linha_mudou(p))


def imprimir(plano: Plano, *, gravar: bool, saida: Callable[[str], None] = print) -> None:
    saida(
        "M-201 — Condição com um valor só: GRAVANDO (com a cópia antes)"
        if gravar
        else "M-201 — Condição com um valor só: SIMULAÇÃO, nada é gravado (para gravar, --gravar)"
    )
    for regra in (REGRA_AVULSO_SALVADO, REGRA_NOME):
        grupo = [p for p in plano.mudam if p.regra == regra]
        saida(f"\nMudam [{regra}] ({len(grupo)}):")
        for p in sorted(grupo, key=lambda p: (p.situacao != "A", p.base)):
            saida(_linha(p))
    saida(f"\nFicam como estão — para o dono decidir no cadastro ({len(plano.ficam)}):")
    for p in plano.ficam:
        saida(f"{_linha(p)} [{p.motivo}]")
    saida("\nTotais:")
    for nome, n in plano.totais.items():
        saida(f"  {nome}: {n}")


def _engine_so_leitura():
    """A conexão da SIMULAÇÃO: o banco recusa qualquer escrita (default_transaction_read_only)."""
    s = get_settings()
    return create_async_engine(
        s.database_url,
        pool_size=1,
        max_overflow=0,
        connect_args={
            "server_settings": {
                "application_name": f"{s.app_name}-m201-simular",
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
    (um só, no fim). Devolve (o plano, o que foi gravado de verdade)."""
    plano = await planejar(session)
    imprimir(plano, gravar=gravar, saida=saida)
    feito: Counter = Counter()
    if not gravar:
        await session.rollback()
        saida("\nSIMULAÇÃO — nada foi gravado. Para gravar: --gravar")
        return plano, feito
    if not plano.mudam:
        await session.rollback()
        saida("\nNada a gravar (nenhum produto muda): nenhuma cópia criada.")
        return plano, feito
    tabela = tabela_da_copia(dia)
    mudaram = await travar_e_conferir(session, plano)
    if not plano.mudam:
        await session.rollback()
        imprimir_mudaram(plano, saida)
        saida("\nNada gravado: todos mudaram durante a carga; nenhuma cópia criada.")
        feito[ROTULO_MUDARAM] = len(mudaram)
        return plano, feito
    feito["linhas na cópia"] = await guardar_copia(session, plano, tabela)
    feito.update(await aplicar(session, plano))
    if mudaram:
        feito[ROTULO_MUDARAM] = len(mudaram)
    await session.commit()
    saida(f"\nGravado. Cópia das linhas em {tabela} ({feito['linhas na cópia']} linhas).")
    for nome, n in feito.items():
        saida(f"  {nome}: {n}")
    imprimir_mudaram(plano, saida)
    return plano, feito


def _argumentos(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="produto_condicao_uma_so_carga",
        description="M-201: uma Condição só nos produtos com duas ou mais (simula por padrão).",
    )
    modo = p.add_mutually_exclusive_group()
    modo.add_argument("--simular", action="store_true", help="só mostra (o padrão)")
    modo.add_argument("--gravar", action="store_true", help="grava, com a cópia das linhas antes")
    return p.parse_args(argv)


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
