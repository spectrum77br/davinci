"""M-210 item 6 — carga das malas: o Modelo digitado (16 nomes) vira o Produto modelo. SIMULA por
padrão (01/12/2026).

Pedido do dono (Prévia 65, aprovada em 01/12/2026; "sim" sobre as malas): "em todo produto, ativo
ou inativo, cujo modelo digitado é um dos 16 nomes de hoje, gravar o produto modelo do cadastro
correspondente (classificação na frente: Listrada M1 → M1 Listrada) e esvaziar o digitado.
Digitado fora dos 16: não mexer e listar para o dono. Rodar antes em seco e gravar num commit só,
esvaziando o digitado só se ainda for igual ao nome antigo. Grava-se por código sem a tag:
responder quantos códigos e quantos produtos mudaram, por modelo."

O de-para (DE_PARA) é o do pedido: Listrada M1 → M1 Listrada; Lisa M2 → M2 Lisa; Chanfrada M3 →
M3 Chanfrada; Losangulo M4 → M4 Losangulo; Mista M5 → M5 Mista; Sorriso M6 → M6 Sorriso;
Executivo ME1 → ME1 Executivo; Executivo ME2 → ME2 Executivo; Brilho Listrada P1 → P1 Brilho
Listrada; Arco P2 → P2 Arco; Fashion P3 → P3 Fashion; Escudo P4 → P4 Escudo; Seta P5 → P5 Seta;
Minecraft P6 → P6 Minecraft; Onda P7 → P7 Onda; Sinal P8 → P8 Sinal. O destino é o cadastro do
tipo "Modelo" (chave 'modelo') NO CENTRO DE CUSTO Mala com esse nome (a carga da migration 0538);
sem ele, o código não muda e sai na lista "Sem o cadastro".

REGRAS (por CÓDIGO, a chave `sku_base` de `produto_regras` — o código sem a tag de envio, que vale
para todas as tags; os produtos de cada código são os de `products`, todas as situações, só para
contar e mostrar):
  1. O digitado (`produto_regras.modelo`) é um dos 16 nomes (sem olhar maiúsculas nem espaços
     sobrando) e o Produto modelo está vazio → grava o Produto modelo do cadastro e esvazia o
     digitado.
  2. O Produto modelo já é o do cadastro e o digitado ainda é o nome antigo → só esvazia o
     digitado (o resto da carga de antes).
  3. O Produto modelo já é OUTRO (alguém escolheu no cadastro) → não mexe; sai na lista
     "Produto modelo já escolhido" (para o dono).
  4. O digitado não é um dos 16 → não mexe; sai na lista "Fora dos 16" (para o dono).
  5. Sem digitado → não é olhado (idempotente: depois da carga, nada mais muda).
  Ativo, inativo, excluído no Bling e código sem produto entram (o digitado é do código); a conta
  por modelo separa cada situação.

SIMULAR (o padrão): só lê. A conexão é aberta com `default_transaction_read_only=on` — o banco
recusa qualquer escrita, mesmo por engano —, e nada é gravado.

GRAVAR (`--gravar`): numa transação só (ou entra tudo, ou nada):
  a) TRAVA e CONFERE: as linhas de `produto_regras` dos códigos que mudam são relidas com
     `FOR UPDATE` (o PUT do cadastro no mesmo código espera o commit). Só segue o código que está
     como o plano viu (o mesmo digitado, o mesmo Produto modelo); o que mudou entre a leitura e a
     trava NÃO é mexido e sai em "Mudaram durante a carga" — rodar de novo olha outra vez;
  b) a CÓPIA das linhas conferidas (como estão no banco travado: digitado, Produto modelo, quem e
     quando) vai para a tabela `produto_regras_backup_m210_<AAAAMMDD>` (criada se não existe;
     "backup" no nome = fora do gatilho do Histórico);
  c) cada código conferido: `produto_modelo_id` = o do cadastro, `modelo` = NULL, só onde o
     digitado AINDA é o nome antigo (a condição vai no próprio UPDATE);
  d) commit no fim.
  O Histórico (Sistema › Histórico) não mostra a carga: ele registra pedidos de pessoas (o mesmo
  das cargas de Cor/Condição). `atualizado_por` fica vazio e `atualizado_em` = agora, como a carga
  de 30/11 (scripts/produto_modelo_mala_carga, aposentada).
  Para desfazer (com o OK do dono), no banco:
    UPDATE produto_regras r SET modelo = b.modelo, produto_modelo_id = b.produto_modelo_id,
           atualizado_por = b.atualizado_por, atualizado_em = b.atualizado_em
      FROM produto_regras_backup_m210_<AAAAMMDD> b WHERE b.sku_base = r.sku_base;
  (Sem o prefixo davinci.: o search_path do usuário davinci é "$user". Para desfazer só alguns
  códigos, acrescente `AND r.sku_base IN (...)`.)

VOLTA DO CÓDIGO (revisão de 01/12/2026) — a carga GRAVOU na produção em 01/12/2026 (cópia em
produto_regras_backup_m210_20261201: 932 códigos, o digitado esvaziado em todos). A ORDEM importa:
  1. PRIMEIRO o UPDATE de desfazer acima (com a cópia de 20261201): volta o digitado ("Listrada
     M1"…) e tira o Produto modelo;
  2. SÓ DEPOIS voltar o código (revert dos commits da M-208…M-213, ou um deploy de antes, como o
     dd576717) e, se for o caso, descer a migration 0539 (`alembic downgrade` até a 0538) — a 0539
     apaga a coluna `produto_modelo_id`.
  Na ordem inversa, a tela antiga (que lê o Modelo DIGITADO) mostra as 920 malas ativas sem
  modelo, e depois da 0539 descida só a cópia guarda o que havia. A cópia não sai com o downgrade
  (é uma tabela à parte): apague-a só quando o dono disser que não vai mais voltar.

Uso (dentro do container da API, DEPOIS do deploy com as migrations 0538 e 0539):
    docker compose ... exec -T api python -m scripts.produto_modelo_carga_m210
    docker compose ... exec -T api python -m scripts.produto_modelo_carga_m210 --gravar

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
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.db as _db
from app.config import get_settings
from app.models import CentroCusto, Product, ProdutoCadastro, ProdutoCadastroTipo, ProdutoRegra
from app.models.produto_cadastro import CHAVE_MODELO
from app.services.produto_composicao import ordem_natural
from app.services.produto_regras import sku_base
from app.services.sku_tag_envio import tags_de_envio

# O de-para do pedido (item 6): o nome digitado de hoje → o nome do cadastro (classificação na
# frente). A ordem é a do pedido.
DE_PARA: tuple[tuple[str, str], ...] = (
    ("Listrada M1", "M1 Listrada"),
    ("Lisa M2", "M2 Lisa"),
    ("Chanfrada M3", "M3 Chanfrada"),
    ("Losangulo M4", "M4 Losangulo"),
    ("Mista M5", "M5 Mista"),
    ("Sorriso M6", "M6 Sorriso"),
    ("Executivo ME1", "ME1 Executivo"),
    ("Executivo ME2", "ME2 Executivo"),
    ("Brilho Listrada P1", "P1 Brilho Listrada"),
    ("Arco P2", "P2 Arco"),
    ("Fashion P3", "P3 Fashion"),
    ("Escudo P4", "P4 Escudo"),
    ("Seta P5", "P5 Seta"),
    ("Minecraft P6", "P6 Minecraft"),
    ("Onda P7", "P7 Onda"),
    ("Sinal P8", "P8 Sinal"),
)
CENTRO = "Mala"
SITUACOES = {"A": "ativo", "I": "inativo", "E": "excluído no Bling", "-": "sem produto"}
PREFIXO_COPIA = "produto_regras_backup_m210_"


def chave_nome(nome: str | None) -> str:
    """Sem maiúsculas nem espaços sobrando: " lisa  M2 " → "lisa m2"."""
    return " ".join(str(nome or "").split()).casefold()


DESTINO_DO_DIGITADO: dict[str, str] = {chave_nome(de): para for de, para in DE_PARA}


@dataclass(frozen=True)
class Regra:
    """Uma linha de `produto_regras` com digitado (o que a carga lê e confere na trava)."""

    sku_base: str
    modelo: str | None
    produto_modelo_id: UUID | None
    atualizado_por: UUID | None = None
    atualizado_em: datetime | None = None


@dataclass(frozen=True)
class Produto:
    sku: str
    nome: str
    situacao: str  # A, I, E ou "-" (código sem produto)


@dataclass
class Codigo:
    """Um código (sku_base) com digitado e o que a carga faz com ele."""

    regra: Regra
    produtos: list[Produto] = field(default_factory=list)
    destino_nome: str | None = None  # o nome do cadastro (M1 Listrada…)
    destino_id: UUID | None = None
    motivo: str = ""  # por que não muda (vazio = muda)
    so_limpa: bool = False  # regra 2: o Produto modelo já é o do cadastro
    # GRAVAR: a linha relida com a trava, quando não é a que o plano viu (não mexe).
    agora: Regra | None = None

    @property
    def base(self) -> str:
        return self.regra.sku_base

    @property
    def muda(self) -> bool:
        return self.destino_id is not None and not self.motivo and self.agora is None

    def situacoes(self) -> Counter:
        return Counter(p.situacao for p in self.produtos) if self.produtos else Counter({"-": 1})

    def nomes(self) -> str:
        return " | ".join(dict.fromkeys(p.nome for p in self.produtos)) or "(sem produto)"


MOTIVO_FORA = "o digitado não é um dos 16: não mexo"
MOTIVO_OUTRO = "o Produto modelo já é outro (escolhido no cadastro): não mexo"
MOTIVO_SEM_CADASTRO = "sem o cadastro do Produto modelo no centro Mala: não mexo"
ROTULO_MUDARAM = "mudaram durante a carga (não mexi)"


@dataclass
class Plano:
    codigos: list[Codigo]
    totais: Counter

    @property
    def mudam(self) -> list[Codigo]:
        return [c for c in self.codigos if c.muda]

    def com_motivo(self, motivo: str) -> list[Codigo]:
        return [c for c in self.codigos if c.motivo == motivo]

    @property
    def mudaram(self) -> list[Codigo]:
        return [c for c in self.codigos if c.agora is not None]

    def por_modelo(self) -> dict[str, tuple[int, Counter]]:
        """{nome do cadastro: (códigos que mudam, produtos por situação)} — na ordem do pedido."""
        out: dict[str, tuple[int, Counter]] = {para: (0, Counter()) for _, para in DE_PARA}
        for c in self.mudam:
            assert c.destino_nome is not None
            n, sit = out[c.destino_nome]
            sit.update(c.situacoes())
            out[c.destino_nome] = (n + 1, sit)
        return out


def planejar(
    regras: Iterable[Regra],
    produtos: Iterable[tuple[str, str, str | None]],
    destinos: Mapping[str, UUID],
    tags: Sequence[str],
) -> Plano:
    """O que a carga faria. Função PURA (nada de banco).

    `regras` = as linhas de `produto_regras` com digitado; `produtos` = (sku, nome, situação) de
    `products` (todas as situações); `destinos` = {nome do cadastro (M1 Listrada…): id} — os
    Modelos do centro Mala; `tags` = a lista "Tag de envio" (para a chave dos produtos)."""
    destino_por_chave = {chave_nome(n): i for n, i in destinos.items()}
    codigos = {r.sku_base: Codigo(r) for r in regras if (r.modelo or "").strip()}
    for sku, nome, situacao in produtos:
        b = sku_base(sku, tags)
        if b in codigos:
            sit = (situacao or "").strip().upper() or "-"
            codigos[b].produtos.append(Produto(sku.strip(), nome or "", sit))
    totais: Counter = Counter()
    totais["códigos com modelo digitado"] = len(codigos)
    for c in codigos.values():
        para = DESTINO_DO_DIGITADO.get(chave_nome(c.regra.modelo))
        if para is None:
            c.motivo = MOTIVO_FORA
            continue
        c.destino_nome = para
        c.destino_id = destino_por_chave.get(chave_nome(para))
        if c.destino_id is None:
            c.motivo = MOTIVO_SEM_CADASTRO
        elif c.regra.produto_modelo_id is not None and c.regra.produto_modelo_id != c.destino_id:
            c.motivo = MOTIVO_OUTRO
        elif c.regra.produto_modelo_id == c.destino_id:
            c.so_limpa = True
    lista = sorted(codigos.values(), key=lambda c: c.base)
    plano = Plano(lista, totais)
    mudam = plano.mudam
    totais["códigos que mudam"] = len(mudam)
    totais["  (só esvaziam o digitado: o Produto modelo já é o do cadastro)"] = sum(
        1 for c in mudam if c.so_limpa
    )
    for sit, rotulo in SITUACOES.items():
        n = sum(c.situacoes()[sit] for c in mudam)
        if n:
            totais[f"produtos que mudam — {rotulo}"] = n
    totais["produtos que mudam (total)"] = sum(len(c.produtos) for c in mudam)
    for motivo in (MOTIVO_FORA, MOTIVO_OUTRO, MOTIVO_SEM_CADASTRO):
        totais[f"não mudam — {motivo}"] = len(plano.com_motivo(motivo))
    return plano


# --------------------------------------------------------------- o banco


def _q(nome: str) -> str:
    """Um identificador entre aspas (o schema e a tabela da cópia)."""
    return '"' + nome.replace('"', '""') + '"'


def tabela_da_copia(dia: date | None = None) -> str:
    """O nome da tabela da cópia: produto_regras_backup_m210_<AAAAMMDD>."""
    nome = PREFIXO_COPIA + (dia or date.today()).strftime("%Y%m%d")
    assert re.fullmatch(r"[a-z0-9_]+", nome)
    return nome


async def destinos_do_banco(session: AsyncSession) -> dict[str, UUID]:
    """{nome: id} dos Modelos (tipo de chave 'modelo') do centro de custo Mala."""
    linhas = (
        await session.execute(
            select(ProdutoCadastro.nome, ProdutoCadastro.id)
            .join(ProdutoCadastroTipo, ProdutoCadastroTipo.id == ProdutoCadastro.tipo_id)
            .join(CentroCusto, CentroCusto.id == ProdutoCadastro.centro_custo_id)
            .where(ProdutoCadastroTipo.chave == CHAVE_MODELO, CentroCusto.nome == CENTRO)
        )
    ).all()
    return dict(linhas)


def _regra(r) -> Regra:
    return Regra(r.sku_base, r.modelo, r.produto_modelo_id, r.atualizado_por, r.atualizado_em)


_COLUNAS = (
    ProdutoRegra.sku_base,
    ProdutoRegra.modelo,
    ProdutoRegra.produto_modelo_id,
    ProdutoRegra.atualizado_por,
    ProdutoRegra.atualizado_em,
)


async def carregar_plano(session: AsyncSession) -> Plano:
    """Só LEITURA, número fixo de consultas: as tags, os Modelos de Mala, as linhas com digitado e
    os produtos."""
    tags = await tags_de_envio(session)
    destinos = await destinos_do_banco(session)
    regras = [
        _regra(r)
        for r in (
            await session.execute(
                select(*_COLUNAS).where(func.btrim(func.coalesce(ProdutoRegra.modelo, "")) != "")
            )
        ).all()
    ]
    produtos = (
        await session.execute(
            select(Product.sku, Product.name, Product.situacao).order_by(Product.sku, Product.id)
        )
    ).all()
    return planejar(regras, [tuple(p) for p in produtos], destinos, tags)


async def travar_e_conferir(session: AsyncSession, plano: Plano) -> list[Codigo]:
    """(a) Relê com `FOR UPDATE` as linhas dos códigos que mudam (na ordem da chave) e tira do
    plano as que não estão como ele viu (o mesmo digitado e o mesmo Produto modelo). Devolve essas.
    NÃO faz commit."""
    alvo = sorted(plano.mudam, key=lambda c: c.base)
    if not alvo:
        return []
    agora = {
        r.sku_base: _regra(r)
        for r in (
            await session.execute(
                select(*_COLUNAS)
                .where(ProdutoRegra.sku_base.in_([c.base for c in alvo]))
                .order_by(ProdutoRegra.sku_base)
                .with_for_update()
            )
        ).all()
    }
    mudaram: list[Codigo] = []
    for c in alvo:
        atual = agora.get(c.base) or Regra(c.base, None, None)
        if (atual.modelo, atual.produto_modelo_id) != (c.regra.modelo, c.regra.produto_modelo_id):
            c.agora = atual
            mudaram.append(c)
        else:
            c.regra = atual  # a cópia guarda o que está no banco travado
    return mudaram


async def guardar_copia(session: AsyncSession, plano: Plano, tabela: str) -> int:
    """(b) Cria (se preciso) a tabela da cópia e guarda nela as linhas conferidas, como estão.
    Devolve quantas. NÃO faz commit."""
    schema = get_settings().database_schema
    alvo = f"{_q(schema)}.{_q(tabela)}"
    await session.execute(
        text(
            f"CREATE TABLE IF NOT EXISTS {alvo} ("
            "sku_base text NOT NULL, modelo text, produto_modelo_id uuid, "
            "produto_modelo_novo_id uuid, atualizado_por uuid, atualizado_em timestamptz, "
            "guardado_em timestamptz NOT NULL DEFAULT now())"
        )
    )
    linhas = [
        {
            "sku_base": c.base,
            "modelo": c.regra.modelo,
            "produto_modelo_id": c.regra.produto_modelo_id,
            "produto_modelo_novo_id": c.destino_id,
            "atualizado_por": c.regra.atualizado_por,
            "atualizado_em": c.regra.atualizado_em,
        }
        for c in plano.mudam
    ]
    if linhas:
        # A tabela: o schema da configuração e o nome fixo com a data (tabela_da_copia).
        await session.execute(
            text(
                f"INSERT INTO {alvo} (sku_base, modelo, produto_modelo_id, "  # noqa: S608
                "produto_modelo_novo_id, atualizado_por, atualizado_em) VALUES (:sku_base, "
                ":modelo, :produto_modelo_id, :produto_modelo_novo_id, :atualizado_por, "
                ":atualizado_em)"
            ),
            linhas,
        )
    return len(linhas)


async def aplicar(session: AsyncSession, plano: Plano) -> Counter:
    """(c) Um UPDATE por código conferido, só onde o digitado AINDA é o nome antigo. NÃO faz
    commit. Devolve o que mudou de verdade (códigos e produtos, por modelo)."""
    feito: Counter = Counter()
    for c in plano.mudam:
        r = await session.execute(
            ProdutoRegra.__table__.update()
            .where(
                ProdutoRegra.sku_base == c.base,
                ProdutoRegra.modelo == c.regra.modelo,
            )
            .values(
                produto_modelo_id=c.destino_id,
                modelo=None,
                atualizado_por=None,
                atualizado_em=func.now(),
            )
        )
        if r.rowcount:
            feito["códigos gravados"] += 1
            feito["produtos (todas as tags) desses códigos"] += len(c.produtos)
            feito[f"códigos gravados — {c.destino_nome}"] += 1
    return feito


# --------------------------------------------------------------- a saída


def _situacoes(sit: Counter) -> str:
    partes = [f"{sit[s]} {SITUACOES[s]}" for s in SITUACOES if sit[s]]
    return ", ".join(partes) if partes else "0"


def _linha(c: Codigo) -> str:
    tags = ", ".join(p.sku for p in c.produtos) or "(sem produto)"
    return f"  {c.base}: “{c.regra.modelo}” — {tags} — {c.nomes()}"


def imprimir(plano: Plano, *, gravar: bool, saida: Callable[[str], None] = print) -> None:
    saida(
        "M-210 — Produto modelo das malas: GRAVANDO (com a cópia antes)"
        if gravar
        else "M-210 — Produto modelo das malas: SIMULAÇÃO, nada é gravado (para gravar, --gravar)"
    )
    saida("\nPor modelo (códigos que mudam; produtos deles por situação):")
    for nome, (n, sit) in plano.por_modelo().items():
        de = next(d for d, p in DE_PARA if p == nome)
        saida(f"  {de} → {nome}: {n} código(s); produtos: {_situacoes(sit)}")
    for motivo, titulo in (
        (MOTIVO_FORA, "Fora dos 16 — para o dono (não mexo)"),
        (MOTIVO_OUTRO, "Produto modelo já escolhido — para o dono (não mexo)"),
        (MOTIVO_SEM_CADASTRO, "Sem o cadastro do Produto modelo no centro Mala (não mexo)"),
    ):
        grupo = plano.com_motivo(motivo)
        saida(f"\n{titulo} ({len(grupo)}):")
        for c in sorted(grupo, key=lambda c: (ordem_natural(c.regra.modelo), c.base)):
            saida(_linha(c))
    saida("\nTotais:")
    for nome, n in plano.totais.items():
        saida(f"  {nome}: {n}")


def imprimir_mudaram(plano: Plano, saida: Callable[[str], None] = print) -> None:
    if plano.mudaram:
        saida(
            "\nMudaram durante a carga — NÃO mexi (alguém gravou entre a leitura e a trava; "
            f"rodar de novo olha outra vez) ({len(plano.mudaram)}):"
        )
        for c in plano.mudaram:
            assert c.agora is not None
            saida(
                f"  {c.base}: o plano viu “{c.regra.modelo}”; na hora de gravar, "
                f"“{c.agora.modelo or ''}” (Produto modelo {c.agora.produto_modelo_id or '—'})"
            )


def _engine_so_leitura():
    """A conexão da SIMULAÇÃO: o banco recusa qualquer escrita (default_transaction_read_only)."""
    s = get_settings()
    return create_async_engine(
        s.database_url,
        pool_size=1,
        max_overflow=0,
        connect_args={
            "server_settings": {
                "application_name": f"{s.app_name}-m210-simular",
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
    plano = await carregar_plano(session)
    imprimir(plano, gravar=gravar, saida=saida)
    feito: Counter = Counter()
    if not gravar:
        await session.rollback()
        saida("\nSIMULAÇÃO — nada foi gravado. Para gravar: --gravar")
        return plano, feito
    if not plano.mudam:
        await session.rollback()
        saida("\nNada a gravar (nenhum código muda): nenhuma cópia criada.")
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
        prog="produto_modelo_carga_m210",
        description="M-210: o Modelo digitado das malas vira o Produto modelo (simula por padrão).",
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
