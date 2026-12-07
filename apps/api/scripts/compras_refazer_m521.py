"""M-521 — Compras: apaga as linhas de hoje, a regra nova (M-519) recria e os itens dos 7 lotes
abertos voltam (pedido do dono, 05/12/2026, confirmado: "Apagar mesmo assim").

PEDIDO: "Os produtos cadastrados na planilha de compra deverão ser excluídos e vão ser substituídos
pelos produtos simples que estão na tabela de produtos." Os lotes NÃO são apagados (nome, datas,
taxa, frete, adicional, transportadora e PDFs ficam). Os itens dos lotes abertos voltam pelo número
do produto; os dos lotes fechados ficam sem itens (decisão do dono). Nenhum lote é fechado nem
reaberto; nenhum lançamento de estoque (nada é chamado fora do banco do DaVinci; os campos
bling_stock_* do item voltam como estavam). O dono sabe que somem também o Modelo/Cor China, a
DUIMP e o NCM digitados nas linhas e os valores da Cotação do Celular (são da linha, não do item).

O QUE FAZ (--gravar), numa transação só (tudo ou nada):
  1. Trava: a mesma trava da tela Compras quando cria linha (services/importacao_estoque, advisory
     lock) e as 3 tabelas em modo EXCLUSIVE (ninguém grava nelas até o fim; ler pode).
  2. CÓPIA COMPLETA de import_products, import_lote_items e import_lotes em
     <tabela>_backup_m521_<AAAAMMDD> (se a do dia já existe, _2, _3…; "backup" no nome = fora do
     gatilho do Histórico). A cópia dos itens ganha a coluna product_id_novo (a linha nova para onde
     o item foi; vazia nos itens que não voltam).
  3. Apaga as linhas de import_products das 3 abas (Celular, Eletro e Mala). A única tabela com
     chave para import_products é import_lote_items (ON DELETE CASCADE): os itens de TODOS os
     lotes saem junto (conferido no código e na produção em 07/12/2026).
  4. As linhas voltam pela regra da M-519 (só o Simples ativo com Compras = Sim no número, do centro
     de custo do departamento), com a MESMA função que a tela usa quando abre
     (importacao_estoque.sincronizar_na_transacao, o miolo de sincronizar_linhas), na mesma
     transação — não depende de alguém abrir a tela. A linha nova é conferida contra a prevista.
  5. Recoloca os itens dos lotes ABERTOS: cada item vai para a linha nova da mesma aba e do mesmo
     número (o código sem a tag de envio), com o MESMO id do item e todos os campos como estavam
     (quantidade, valor USD, custo manual, destino, pago, bling_stock_*, datas). Conferido campo a
     campo depois.
  6. Marca `compras_m521` em produto_regras_cargas: gravada uma vez, não grava de novo.
  Histórico, como sistema: um evento pelas linhas apagadas, o evento de sempre da tela pelas linhas
  criadas ("criou N linhas de Compras pelo Estoque") e um pelos itens recolocados.

O --gravar PARA, sem mudar nada, se: a carga já está gravada; a chave "Só o produto" da DUIMP da
nota (M-516) está desligada (sem ela a nota mudaria, porque leria a DUIMP das linhas apagadas); a
leitura do Estoque ou do centro de custo falhou (nenhuma linha nasceria); algum item de lote
aberto não tem linha nova pela regra (o item não teria onde ficar) ou a linha nova do número tem
OUTRO código (a entrada de estoque do fechamento iria para outro código). Lista cada um.

O QUE MOSTRA (sem --gravar = simulação, transação só de leitura): contagens antes/depois por tabela
e por aba; a tela antes (à vista pela regra de hoje) × depois (pela regra); os 7 lotes abertos com
os itens (código, quantidade, USD…) antes e depois; as diferenças contra a lista do pedido (vale o
que está no sistema); os itens recolocados com os valores; os códigos sem linha nova; o previsto,
o realizado e o saldo de cada lote aberto antes e depois, com a conta da tela
(services/importacao_lote_contas.contas_do_lote) — só conferir.

DESFAZER (--desfazer simula; --desfazer --gravar desfaz), pelas cópias da carga gravada: apaga as
linhas das 3 abas e reinsere as da cópia com os MESMOS ids, e os itens de TODOS os lotes
(inclusive os fechados) como estavam; tira a marca. Os lotes não são mexidos. PARA, sem mudar
nada, se: um lote da cópia sumiu ou foi fechado/reaberto depois; algum item foi mudado, criado ou
apagado depois da carga (o desfazer perderia isso); uma pessoa mexeu numa linha nova depois da
carga (Histórico). As linhas que a tela criou depois sozinha saem (e voltam pela regra).

CONFERIDO (07/12/2026, cópia local das tabelas da produção, só leitura): 520 linhas (Celular 112,
Eletro 19, Mala 389) → 518 pela regra (Celular 110: sai dg102.sp e entra dg102.ra, sem item em
lote; Eletro 19 e Mala 389 com os mesmos códigos); os 7 lotes abertos com os 24 itens (4.514
peças) iguais à lista do pedido e todos com linha nova de MESMO código; previsto, realizado e saldo
iguais antes e depois; 176 itens de 8 lotes fechados saem; o desfazer voltou as 520 linhas, os 200
itens e os 15 lotes idênticos.

    API="docker compose -f docker-compose.yml -f docker-compose.prod.yml run --rm --no-deps -T api"
    $API python -m scripts.compras_refazer_m521                       # simula
    $API python -m scripts.compras_refazer_m521 --gravar              # grava
    $API python -m scripts.compras_refazer_m521 --desfazer            # simula o desfazer
    $API python -m scripts.compras_refazer_m521 --desfazer --gravar   # desfaz
    --tudo  mostra as listas inteiras (sem ele, as primeiras 40 de cada)
"""

# ruff: noqa: S608, T201 — o schema, as tabelas e as colunas vêm das settings e do catálogo do
# banco (nunca de quem roda); a saída é o terminal.

from __future__ import annotations

import argparse
import asyncio
import re
import sys
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as _db
from app.historico import sistema as historico_sistema
from app.services import importacao_estoque as ie
from app.services import importacao_lote_contas as contas
from app.services import produto_compras_vendas as pcv
from scripts import produto_numeros_carga as pn

CARGA = "compras_m521"
SUFIXO = "_backup_m521_"
TABELAS = ("import_products", "import_lote_items", "import_lotes")
_COPIA = re.compile(r"^import_products_backup_m521_(\d{8}(?:_\d+)?)$")
DEPARTAMENTOS: tuple[str, ...] = tuple(ie.DEPARTAMENTOS)  # celular, eletro, mala
ACAO_APAGAR = "Compras refeita pela regra nova (M-521): linhas apagadas"
ACAO_ITENS = "Compras refeita pela regra nova (M-521): itens dos lotes abertos recolocados"
ACAO_DESFAZER = "Desfazer a Compras refeita pela regra nova (M-521)"
ROTA_LINHAS = ie.ROTA_LISTA
ROTA_ITENS = "/api/importacao/lotes"
ESPERA_TRAVA = "10s"
MOSTRAR = 40

# A lista do pedido (planilha do dono de 05/12/2026 18:52): lote → (código, quantidade, USD).
# "Nenhum item com custo manual, destino ou frete pago em 05/12."
PEDIDO: dict[str, tuple[tuple[str, int, Decimal | None], ...]] = {
    "AG001": (("dg090.pi", 60, Decimal("297")), ("dg091.pi", 80, Decimal("297"))),
    "AG299": (
        ("dg053.ci", 93, Decimal("90")),
        ("dg056.ci", 150, Decimal("75")),
        ("dg057.ci", 40, Decimal("75")),
        ("dg087.ci", 40, Decimal("162")),
        ("dg101.pi", 20, Decimal("99")),
        ("dg114.ci", 150, Decimal("75")),
        ("dg115.ci", 143, Decimal("90")),
    ),
    "AG300": (
        ("dg003.pi", 60, Decimal("99")),
        ("dg004.pi", 20, Decimal("99")),
        ("dg008.pi", 13, Decimal("122")),
        ("dg009.pi", 30, Decimal("122")),
        ("dg061.pi", 30, Decimal("122")),
        ("dg065.pi", 30, Decimal("152")),
        ("dg105.pi", 40, Decimal("152")),
    ),
    "i30": (("dg046.pi", 400, Decimal("128.25")), ("dg048.ra", 100, Decimal("175.5"))),
    "EL04": (("uco001m1.110", 320, None), ("uco001m1.220", 150, None)),
    "EL05": (("ucm001m1.110", 400, None), ("ucm001m1.220", 100, None)),
    "EL06": (("uaf001m1.110", 1535, None), ("uaf001m1.220", 510, None)),
}


# --------------------------------------------------------------- nomes


def t(nome: str) -> str:
    return pn.tabela(nome)


def nomes_das_copias(sufixo: str) -> dict[str, str]:
    """{tabela: a cópia dela} para o sufixo da carga (`20261207`, `20261207_2`…)."""
    return {tab: f"{tab}{SUFIXO}{sufixo}" for tab in TABELAS}


def _q(coluna: str) -> str:
    return '"' + coluna.replace('"', '""') + '"'


async def _existe(session: AsyncSession, nome: str) -> bool:
    return bool(await session.scalar(text("SELECT to_regclass(:t) IS NOT NULL"), {"t": t(nome)}))


async def _colunas(session: AsyncSession, tabela: str) -> list[tuple[str, str]]:
    """(coluna, tipo) da tabela, na ordem dela (do catálogo do banco)."""
    return [
        (r[0], r[1])
        for r in (
            await session.execute(
                text(
                    "SELECT column_name, data_type FROM information_schema.columns"
                    " WHERE table_schema = :s AND table_name = :t ORDER BY ordinal_position"
                ),
                {"s": pn.schema(), "t": tabela},
            )
        ).all()
    ]


async def _colunas_comuns(session: AsyncSession, tabela: str, copia: str) -> list[str]:
    """As colunas da tabela que a cópia também tem (uma coluna nova depois da carga fica de fora
    e volta com o padrão)."""
    da_copia = {c for c, _ in await _colunas(session, copia)}
    return [c for c, _ in await _colunas(session, tabela) if c in da_copia]


async def _sufixo_livre(session: AsyncSession, dia: date) -> str:
    """O sufixo do dia em que nenhuma das 3 cópias existe (`20261207`, senão `20261207_2`…)."""
    sufixo, n = f"{dia:%Y%m%d}", 1
    while any([await _existe(session, c) for c in nomes_das_copias(sufixo).values()]):
        n += 1
        sufixo = f"{dia:%Y%m%d}_{n}"
    return sufixo


async def _carga_gravada(session: AsyncSession) -> tuple[str, datetime] | None:
    """(cópia, quando) da carga gravada; None = não gravada (ou desfeita)."""
    if not await _existe(session, "produto_regras_cargas"):
        return None
    r = (
        await session.execute(
            text(f"SELECT copia, gravada_em FROM {t('produto_regras_cargas')} WHERE nome = :n"),
            {"n": CARGA},
        )
    ).first()
    return (r[0], r[1]) if r else None


# --------------------------------------------------------------- a leitura


@dataclass(frozen=True)
class Lote:
    """Um lote com o que a conta da tela lê (services/importacao_lote_contas.LoteComContas)."""

    id: UUID
    nome: str
    categoria: str | None
    abertura: date
    fechamento: date | None
    realizado: Decimal | None
    previsto_manual: Decimal | None
    taxa: Decimal | None
    frete_pct: Decimal | None
    adicional: Decimal | None


@dataclass(frozen=True)
class Item:
    """Um item de lote aberto, com o produto (a linha da Compras) dele."""

    id: UUID
    lote_id: UUID
    lote: str
    lote_categoria: str | None
    product_id: UUID
    categoria: str
    sku: str
    custo_bling: Decimal | None
    quantidade: int
    valor_usd: Decimal | None
    custo_manual: Decimal | None
    pago: bool
    destino: str | None  # bling_stock_target_sku
    bling_stock_status: str | None
    bling_stock_pushed_at: datetime | None

    def campos(self) -> tuple:
        return (
            self.lote_id,
            self.quantidade,
            self.valor_usd,
            self.custo_manual,
            self.pago,
            self.destino,
            self.bling_stock_status,
            self.bling_stock_pushed_at,
        )


@dataclass(frozen=True)
class LinhaNova:
    """Uma linha que a regra cria (prevista: sem id) ou criou."""

    categoria: str
    sku: str
    custo_bling: Decimal
    modelo_bling: str | None = None
    id: UUID | None = None


@dataclass
class Contagens:
    linhas: dict[str, int]  # por aba (as 3 e as outras, se houver)
    itens: int
    itens_abertos: int
    itens_fechados: int
    pecas_abertas: int
    lotes: int
    lotes_abertos: int

    @property
    def linhas_total(self) -> int:
        return sum(self.linhas.values())


@dataclass
class Resultado:
    gravado: bool = False
    copia: str | None = None
    antes: Contagens | None = None
    depois: Contagens | None = None
    lotes: list[Lote] = field(default_factory=list)
    itens: list[Item] = field(default_factory=list)
    # item → linha nova (prevista na simulação; a gravada no --gravar)
    recolocados: list[tuple[Item, LinhaNova]] = field(default_factory=list)
    sem_linha: list[tuple[Item, str]] = field(default_factory=list)
    outro_codigo: list[tuple[Item, LinhaNova]] = field(default_factory=list)
    diferencas_pedido: list[str] = field(default_factory=list)
    paradas: list[str] = field(default_factory=list)
    novas: list[LinhaNova] = field(default_factory=list)
    contas_antes: dict[UUID, contas.ContasDoLote] = field(default_factory=dict)
    contas_depois: dict[UUID, contas.ContasDoLote] = field(default_factory=dict)
    # Revisão: os lotes FECHADOS ficam sem itens e a conta da tela deles muda (aba Lote e painel:
    # previsto 0 sem o digitado, realizado do Celular 0, saldo = −realizado, Produtos e Quantidade
    # 0). Só mostrar (decisão do dono), para quem roda ver os números antes do --gravar.
    fechados: list[Lote] = field(default_factory=list)
    contas_fechados_antes: dict[UUID, contas.ContasDoLote] = field(default_factory=dict)
    contas_fechados_depois: dict[UUID, contas.ContasDoLote] = field(default_factory=dict)


async def contar(session: AsyncSession) -> Contagens:
    linhas = dict.fromkeys(DEPARTAMENTOS, 0)
    for cat, n in (
        await session.execute(
            text(f"SELECT categoria, count(*) FROM {t('import_products')} GROUP BY categoria")
        )
    ).all():
        linhas[cat] = int(n)
    itens = (
        await session.execute(
            text(
                "SELECT count(*), count(*) FILTER (WHERE l.fechamento IS NULL),"
                " count(*) FILTER (WHERE l.fechamento IS NOT NULL),"
                " coalesce(sum(i.quantidade) FILTER (WHERE l.fechamento IS NULL), 0)"
                f" FROM {t('import_lote_items')} i JOIN {t('import_lotes')} l ON l.id = i.lote_id"
            )
        )
    ).one()
    lotes = (
        await session.execute(
            text(
                "SELECT count(*), count(*) FILTER (WHERE fechamento IS NULL)"
                f" FROM {t('import_lotes')}"
            )
        )
    ).one()
    return Contagens(
        linhas, int(itens[0]), int(itens[1]), int(itens[2]), int(itens[3]), *map(int, lotes)
    )


async def lotes_abertos(session: AsyncSession, *, fechados: bool = False) -> list[Lote]:
    """Os lotes abertos (com `fechados`, os fechados), pelo nome."""
    return [
        Lote(*r)
        for r in (
            await session.execute(
                text(
                    "SELECT id, nome, categoria, abertura, fechamento, realizado, previsto_manual,"
                    f" taxa, frete_pct, adicional FROM {t('import_lotes')}"
                    f" WHERE fechamento IS {'NOT ' if fechados else ''}NULL"
                    " ORDER BY lower(nome), nome, id"
                )
            )
        ).all()
    ]


async def itens_abertos(session: AsyncSession) -> list[Item]:
    """Os itens dos lotes abertos (de produtos das 3 abas), lote a lote, código A–Z."""
    return [
        Item(*r)
        for r in (
            await session.execute(
                text(
                    "SELECT i.id, i.lote_id, l.nome, l.categoria, i.product_id, p.categoria,"
                    " p.sku, p.custo_bling, i.quantidade, i.valor_usd, i.custo_manual, i.pago,"
                    " i.bling_stock_target_sku, i.bling_stock_status, i.bling_stock_pushed_at"
                    f" FROM {t('import_lote_items')} i"
                    f" JOIN {t('import_lotes')} l ON l.id = i.lote_id"
                    f" JOIN {t('import_products')} p ON p.id = i.product_id"
                    " WHERE l.fechamento IS NULL AND p.categoria = ANY(:deps)"
                    " ORDER BY lower(l.nome), l.nome, lower(btrim(p.sku)), i.id"
                ),
                {"deps": list(DEPARTAMENTOS)},
            )
        ).all()
    ]


async def contas_dos_lotes(
    session: AsyncSession,
    lotes: Sequence[Lote],
    itens: dict[UUID, list[contas.ItemDoLote]] | None = None,
) -> dict[UUID, contas.ContasDoLote]:
    """Previsto, realizado e saldo de cada lote com a conta da tela (`contas_do_lote`); `itens`
    None = os gravados agora (`ler_itens_dos_lotes`)."""
    if itens is None:
        itens = await contas.ler_itens_dos_lotes(session, [lote.id for lote in lotes])
    adicional = await contas.adicional_padrao_celular(session)
    return {
        lote.id: contas.contas_do_lote(
            lote,
            itens.get(lote.id, []),
            adicional if contas.precisa_do_adicional_padrao(lote) else None,
        )
        for lote in lotes
    }


async def impressao_dos_lotes(session: AsyncSession) -> str:
    """Um resumo (md5) de TODOS os lotes, coluna a coluna (os PDFs pelo md5): o mesmo antes e
    depois = nenhum lote mudou."""
    cols = [
        f"md5({_q(c)})" if tipo == "bytea" else f"{_q(c)}::text"
        for c, tipo in await _colunas(session, "import_lotes")
    ]
    return await session.scalar(
        text(
            "SELECT md5(coalesce(string_agg(md5(concat_ws('|', "
            + ", ".join(f"coalesce({c}, '∅')" for c in cols)
            + f")), '' ORDER BY id::text), '')) FROM {t('import_lotes')}"
        )
    )


async def a_vista_por_aba(session: AsyncSession, vista: ie.VistaEstoque) -> dict[str, set[str]]:
    """As linhas que a tela mostra hoje em cada aba (`fica_na_resposta`, a regra da M-519)."""
    abertos = await ie.com_quantidade_em_lote_aberto(session)
    saida: dict[str, set[str]] = {c: set() for c in DEPARTAMENTOS}
    for linha_id, cat, sku in (
        await session.execute(
            text(
                f"SELECT id, categoria, sku FROM {t('import_products')}"
                " WHERE categoria = ANY(:deps)"
            ),
            {"deps": list(DEPARTAMENTOS)},
        )
    ).all():
        if ie.fica_na_resposta(vista, cat, sku, linha_id in abertos):
            saida[cat].add(sku.strip().lower())
    return saida


# --------------------------------------------------------------- as contas puras


def diferencas_do_pedido(lotes: Sequence[Lote], itens: Sequence[Item]) -> list[str]:
    """O que o sistema tem de diferente da lista do pedido (vale o sistema)."""
    out: list[str] = []
    abertos = {lote.nome: lote for lote in lotes}
    por_lote: dict[str, list[Item]] = {}
    for it in itens:
        por_lote.setdefault(it.lote, []).append(it)
    for nome, pedidos in PEDIDO.items():
        if nome not in abertos:
            parecido = [n for n in abertos if n.lower() == nome.lower()]
            out.append(
                f"lote {nome}: não está aberto no sistema"
                + (f" (aberto com outro nome: {', '.join(parecido)})" if parecido else "")
            )
            continue
        do_sistema = {it.sku.strip().lower(): it for it in por_lote.get(nome, [])}
        for codigo, qtd, usd in pedidos:
            it = do_sistema.pop(codigo, None)
            if it is None:
                out.append(f"lote {nome}: {codigo} está no pedido e não no sistema")
                continue
            if it.quantidade != qtd:
                out.append(
                    f"lote {nome}: {codigo} quantidade {qtd} no pedido, {it.quantidade} no sistema"
                )
            if (it.valor_usd is None) != (usd is None) or (
                usd is not None and Decimal(it.valor_usd) != usd
            ):
                out.append(
                    f"lote {nome}: {codigo} USD {_usd(usd)} no pedido,"
                    f" {_usd(it.valor_usd)} no sistema"
                )
        for codigo, it in sorted(do_sistema.items()):
            out.append(f"lote {nome}: {codigo} ({it.quantidade}) está no sistema e não no pedido")
    for nome in abertos:
        if nome not in PEDIDO:
            out.append(f"lote {nome}: aberto no sistema e não está no pedido")
    for it in itens:
        extras = []
        if it.custo_manual is not None:
            extras.append(f"custo manual {it.custo_manual}")
        if it.destino:
            extras.append(f"destino {it.destino}")
        if it.pago:
            extras.append("frete pago")
        if extras:
            out.append(f"lote {it.lote}: {it.sku} com {', '.join(extras)} (o pedido diz nenhum)")
        if it.lote_categoria and it.lote_categoria != it.categoria:
            out.append(
                f"lote {it.lote} ({it.lote_categoria}): {it.sku} é uma linha da aba {it.categoria}"
            )
    return out


def casar(
    itens: Sequence[Item], novas: Sequence[LinhaNova], vista: ie.VistaEstoque
) -> tuple[list[tuple[Item, LinhaNova]], list[tuple[Item, str]], list[tuple[Item, LinhaNova]]]:
    """Cada item vai para a linha nova da mesma aba e do mesmo número (o código sem a tag).
    Devolve (recolocados, sem linha nova com o motivo, linha nova com outro código)."""
    por_numero = {(n.categoria, vista.base_de(n.sku)): n for n in novas}
    certos, sem, outro = [], [], []
    for it in itens:
        nova = por_numero.get((it.categoria, vista.base_de(it.sku)))
        if nova is None:
            sem.append((it, motivo_sem_linha(vista, it)))
        elif nova.sku.strip().lower() != it.sku.strip().lower():
            outro.append((it, nova))
        else:
            certos.append((it, nova))
    return certos, sem, outro


def motivo_sem_linha(vista: ie.VistaEstoque, it: Item) -> str:
    """Por que a regra da M-519 não cria a linha do número do item."""
    numero = vista.base_de(it.sku)
    if numero not in vista.compras:
        return f"número {numero} com Compras = Não (ou sem registro) ou kit"
    base = vista.bases.get(numero)
    if base is None:
        return f"número {numero} não está no Estoque (ativo ou inativo)"
    if not base.simples:
        return f"número {numero} sem Simples ativo no Estoque"
    centros = sorted({p.centro or "sem centro" for p in base.simples})
    return (
        f"número {numero}: centro de custo {', '.join(centros)}, não"
        f" {ie.DEPARTAMENTOS.get(it.categoria, it.categoria)}"
    )


def itens_depois(
    recolocados: Sequence[tuple[Item, LinhaNova]],
) -> dict[UUID, list[contas.ItemDoLote]]:
    """Os itens como a conta os lerá depois: o item igual, o produto = a linha nova (sem o valor
    USD da Cotação, que é da linha apagada)."""
    saida: dict[UUID, list[contas.ItemDoLote]] = {}
    for it, nova in sorted(recolocados, key=lambda par: (str(par[0].lote_id), str(par[0].id))):
        saida.setdefault(it.lote_id, []).append(
            contas.ItemDoLote(
                lote_id=it.lote_id,
                sku=nova.sku,
                quantidade=it.quantidade,
                custo_bling=nova.custo_bling,
                valor_usd=it.valor_usd,
                valor_usd_produto=None,
                custo_manual=it.custo_manual,
                bling_stock_status=it.bling_stock_status,
            )
        )
    return saida


# --------------------------------------------------------------- mostrar


def _usd(v: Decimal | None) -> str:
    return "—" if v is None else f"{Decimal(v):.2f}"


def _brl(v: Decimal | None) -> str:
    if v is None:
        return "—"
    texto = f"{Decimal(v):,.2f}"
    return texto.replace(",", "_").replace(".", ",").replace("_", ".")


def _lista(nomes: Iterable[str], tudo: bool) -> str:
    nomes = sorted(nomes)
    if tudo or len(nomes) <= MOSTRAR:
        return ", ".join(nomes) or "—"
    return ", ".join(nomes[:MOSTRAR]) + f" … e mais {len(nomes) - MOSTRAR} (--tudo mostra todas)"


def mostrar_contagens(titulo: str, c: Contagens) -> None:
    abas = ", ".join(f"{cat} {n}" for cat, n in c.linhas.items())
    print(f"\n{titulo}")
    print(f"  import_products: {c.linhas_total} linhas ({abas})")
    print(
        f"  import_lote_items: {c.itens} itens ({c.itens_abertos} em lotes abertos,"
        f" {c.pecas_abertas} peças; {c.itens_fechados} em lotes fechados)"
    )
    print(f"  import_lotes: {c.lotes} lotes ({c.lotes_abertos} abertos)")


def mostrar_itens(titulo: str, lotes: Sequence[Lote], itens: Sequence[Item]) -> None:
    print(f"\n{titulo}")
    por_lote: dict[UUID, list[Item]] = {}
    for it in itens:
        por_lote.setdefault(it.lote_id, []).append(it)
    for lote in lotes:
        do_lote = por_lote.get(lote.id, [])
        pecas = sum(it.quantidade or 0 for it in do_lote)
        print(
            f"  {lote.nome} ({lote.categoria}, aberto em {lote.abertura:%d/%m/%Y}):"
            f" {len(do_lote)} itens, {pecas} peças"
        )
        for it in do_lote:
            extras = []
            if it.custo_manual is not None:
                extras.append(f"custo manual {_brl(it.custo_manual)}")
            if it.destino:
                extras.append(f"destino {it.destino}")
            if it.pago:
                extras.append("pago")
            if it.bling_stock_status or it.bling_stock_pushed_at:
                extras.append(f"estoque {it.bling_stock_status or '—'}")
            print(
                f"    {it.sku:<14} {it.quantidade:>6}  USD {_usd(it.valor_usd):>8}"
                + (f"  ({'; '.join(extras)})" if extras else "")
            )
    total = sum(it.quantidade or 0 for it in itens)
    print(f"  Total: {len(itens)} itens, {total} peças.")


def mostrar_contas(
    lotes: Sequence[Lote],
    antes: dict[UUID, contas.ContasDoLote],
    depois: dict[UUID, contas.ContasDoLote],
) -> list[str]:
    """Previsto, realizado e saldo antes → depois; devolve os lotes em que alguma conta muda."""
    print("\nContas dos lotes abertos (a conta da tela; o realizado do Celular é calculado):")
    mudaram = []
    for lote in lotes:
        a, d = antes.get(lote.id), depois.get(lote.id)
        if a is None or d is None:
            continue
        igual = (a.previsto, a.realizado, a.saldo) == (d.previsto, d.realizado, d.saldo)
        if not igual:
            mudaram.append(lote.nome)
        print(
            f"  {lote.nome:<6} previsto {_brl(a.previsto)} → {_brl(d.previsto)};"
            f" realizado {_brl(a.realizado)} → {_brl(d.realizado)};"
            f" saldo {_brl(a.saldo)} → {_brl(d.saldo)}  {'igual' if igual else 'MUDA'}"
        )
    return mudaram


def mostrar_contas_fechados(
    lotes: Sequence[Lote],
    antes: dict[UUID, contas.ContasDoLote],
    depois: dict[UUID, contas.ContasDoLote],
) -> None:
    """Revisão: os lotes fechados ficam sem itens (decisão do dono) e a conta da tela deles muda
    (aba Lote e painel do lote) — só mostrar: previsto (sem o digitado, a soma dos itens), realizado
    (o do Celular é calculado pelos itens; Eletro e Mala, o gravado no lote) e saldo."""
    if not lotes:
        return
    print(
        "\nLotes FECHADOS — ficam sem itens (decisão do dono); a conta da tela muda (aba Lote e"
        " painel do lote; o lote em si não muda):"
    )
    soma = {"pa": Decimal(0), "pd": Decimal(0), "sa": Decimal(0), "sd": Decimal(0)}
    for lote in lotes:
        a, d = antes.get(lote.id), depois.get(lote.id)
        if a is None or d is None:
            continue
        soma["pa"] += a.previsto
        soma["pd"] += d.previsto
        soma["sa"] += a.saldo
        soma["sd"] += d.saldo
        print(
            f"  {lote.nome:<6} ({lote.categoria}) previsto {_brl(a.previsto)} → {_brl(d.previsto)};"
            f" realizado {_brl(a.realizado)} → {_brl(d.realizado)};"
            f" saldo {_brl(a.saldo)} → {_brl(d.saldo)}"
        )
    print(
        f"  Total dos fechados: previsto {_brl(soma['pa'])} → {_brl(soma['pd'])};"
        f" saldo {_brl(soma['sa'])} → {_brl(soma['sd'])}"
    )


def mostrar_recolocados(pares: Sequence[tuple[Item, LinhaNova]]) -> None:
    pecas = sum(it.quantidade or 0 for it, _ in pares)
    print(
        f"\nItens recolocados: {len(pares)} ({pecas} peças), cada um com todos os campos de antes:"
    )
    for it, nova in pares:
        print(
            f"  {it.lote:<6} {it.sku:<14} qtd {it.quantidade:>5}  USD {_usd(it.valor_usd):>8}"
            f"  custo manual {_brl(it.custo_manual)}  destino {it.destino or '—'}"
            f"  pago {'sim' if it.pago else 'não'}  estoque {it.bling_stock_status or '—'}"
            f"  | item {it.id} · linha {it.product_id} → {nova.id or '(nova)'}"
        )


def mostrar_tela(
    antes: dict[str, set[str]],
    gravadas: dict[str, set[str]],
    novas: Sequence[LinhaNova],
    tudo: bool,
) -> None:
    depois: dict[str, set[str]] = {c: set() for c in DEPARTAMENTOS}
    for n in novas:
        depois.setdefault(n.categoria, set()).add(n.sku.strip().lower())
    print(
        "\nTela Compras por aba (antes: as linhas gravadas e as que a tela mostra pela regra de"
        " hoje; depois: as linhas que a regra cria — só Simples ativo com Compras = Sim):"
    )
    for cat in DEPARTAMENTOS:
        a, d = antes.get(cat, set()), depois.get(cat, set())
        print(
            f"  {ie.DEPARTAMENTOS[cat]}: antes {len(gravadas.get(cat, set()))} gravadas,"
            f" {len(a)} à vista → depois {len(d)} (mesmo código {len(a & d)};"
            f" saem da tela {len(a - d)}; entram {len(d - a)})"
        )
        if a - d:
            print(f"    saem da tela: {_lista(a - d, tudo)}")
        if d - a:
            print(f"    entram: {_lista(d - a, tudo)}")


async def _itens_fora(session: AsyncSession) -> tuple[int, int, int, int]:
    """(total, em lotes abertos, em lotes fechados, peças em abertos) dos itens de produtos FORA
    das 3 abas: não são mexidos."""
    r = (
        await session.execute(
            text(
                "SELECT count(*), count(*) FILTER (WHERE l.fechamento IS NULL),"
                " count(*) FILTER (WHERE l.fechamento IS NOT NULL),"
                " coalesce(sum(i.quantidade) FILTER (WHERE l.fechamento IS NULL), 0)"
                f" FROM {t('import_lote_items')} i JOIN {t('import_lotes')} l ON l.id = i.lote_id"
                f" JOIN {t('import_products')} p ON p.id = i.product_id"
                " WHERE NOT (p.categoria = ANY(:d))"
            ),
            {"d": list(DEPARTAMENTOS)},
        )
    ).one()
    return int(r[0]), int(r[1]), int(r[2]), int(r[3])


async def _depois_previsto(
    session: AsyncSession, res: Resultado, previstas: Sequence[LinhaNova]
) -> Contagens:
    """As contagens que o --gravar deixa (sem gravar): as linhas previstas nas 3 abas (as de fora
    ficam), os itens recolocados e os de fora das 3 abas; os lotes iguais."""
    por_aba = Counter(n.categoria for n in previstas)
    linhas = {c: por_aba.get(c, 0) for c in DEPARTAMENTOS} | {
        c: n for c, n in res.antes.linhas.items() if c not in DEPARTAMENTOS
    }
    fora, fora_abertos, fora_fechados, fora_pecas = await _itens_fora(session)
    return Contagens(
        linhas,
        fora + len(res.recolocados),
        fora_abertos + len(res.recolocados),
        fora_fechados,
        fora_pecas + sum(it.quantidade or 0 for it, _ in res.recolocados),
        res.antes.lotes,
        res.antes.lotes_abertos,
    )


# --------------------------------------------------------------- gravar


async def _travar(session: AsyncSession) -> None:
    """A trava da tela (quem cria linha espera) e as 3 tabelas em EXCLUSIVE (ninguém grava)."""
    await session.execute(text(f"SET LOCAL lock_timeout = '{ESPERA_TRAVA}'"))
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:chave))"), {"chave": ie.chave_da_trava()}
    )
    await session.execute(
        text(
            f"LOCK TABLE {t('import_lotes')}, {t('import_products')}, {t('import_lote_items')}"
            " IN EXCLUSIVE MODE"
        )
    )


async def _ler_vista(session: AsyncSession) -> ie.VistaEstoque | None:
    """O Estoque como a tela lê (lido agora, sem o guardado de 60 s)."""
    ie.limpar_cache()
    return await ie.vista_do_estoque(session)


async def _linhas_por_aba(session: AsyncSession) -> dict[str, set[str]]:
    saida: dict[str, set[str]] = {c: set() for c in DEPARTAMENTOS}
    for cat, sku in (
        await session.execute(
            text(f"SELECT categoria, sku FROM {t('import_products')} WHERE categoria = ANY(:d)"),
            {"d": list(DEPARTAMENTOS)},
        )
    ).all():
        saida[cat].add(sku.strip().lower())
    return saida


async def _linhas_gravadas(session: AsyncSession) -> list[LinhaNova]:
    return [
        LinhaNova(cat, sku, custo, modelo, linha_id)
        for linha_id, cat, sku, custo, modelo in (
            await session.execute(
                text(
                    "SELECT id, categoria, sku, custo_bling, modelo_bling"
                    f" FROM {t('import_products')} WHERE categoria = ANY(:d)"
                    " ORDER BY categoria, lower(sku)"
                ),
                {"d": list(DEPARTAMENTOS)},
            )
        ).all()
    ]


async def _historico(session: AsyncSession, acao: str, metodo: str, rota: str, sqls) -> None:
    """Roda os comandos marcados como do sistema e grava UM evento do Histórico com `acao`."""
    req = uuid4()
    await historico_sistema.marcar(session, req)
    for sql, params in sqls:
        await session.execute(text(sql), params)
    await historico_sistema.registrar(session, req, metodo=metodo, rota=rota, acao=acao)
    await historico_sistema.desmarcar(session)


async def rodar(
    session: AsyncSession, *, gravar: bool = False, dia: date | None = None, tudo: bool = False
) -> Resultado:
    """Mostra e, só com `gravar`, grava (ver o topo)."""
    res = Resultado()
    if not gravar:
        await session.execute(text("SET TRANSACTION READ ONLY"))
    print("GRAVANDO" if gravar else "SIMULAÇÃO (nada é gravado)")

    vista = await _ler_vista(session)
    # Antes da trava: a pergunta ao ERP espera até 3 s (a tela já perguntou ao ler o Estoque).
    kits_erp = await pcv.kits_do_erp(session, pcv.TIMEOUT_LEITURA, guardado=True)
    if gravar:
        await _travar(session)
    gravada = await _carga_gravada(session)
    if gravada:
        res.paradas.append(
            f"a carga já está gravada (cópia {gravada[0]}, {gravada[1]:%d/%m/%Y %H:%M})"
        )
    if not await _existe(session, "produto_regras_cargas"):
        res.paradas.append("falta a tabela produto_regras_cargas (migration 0580)")
    from app.services import nf_emissao_gerar as nf  # lazy: módulo grande, só a chave

    if not nf.regra_duimp_em_vigor().so_produto:
        res.paradas.append(
            'a chave "Só o produto" da DUIMP da nota (M-516, NF_DUIMP_SO_PRODUTO) está desligada:'
            " a nota ainda lê a DUIMP das linhas da Compras que seriam apagadas"
        )

    res.antes = await contar(session)
    mostrar_contagens("ANTES", res.antes)
    res.lotes = await lotes_abertos(session)
    res.itens = await itens_abertos(session)
    mostrar_itens("Lotes abertos e itens ANTES (código, quantidade, USD):", res.lotes, res.itens)
    res.diferencas_pedido = diferencas_do_pedido(res.lotes, res.itens)
    if res.diferencas_pedido:
        print("\nDIFERENÇAS contra a lista do pedido (vale o que está no sistema):")
        for d in res.diferencas_pedido:
            print(f"  {d}")
    else:
        print("\nContra a lista do pedido (24 itens, 4.514 peças): nenhuma diferença.")
    res.contas_antes = await contas_dos_lotes(session, res.lotes)
    res.fechados = await lotes_abertos(session, fechados=True)
    res.contas_fechados_antes = await contas_dos_lotes(session, res.fechados)

    previstas: list[LinhaNova] = []
    if vista is None or not vista.lida:
        res.paradas.append(
            "a leitura do Estoque (ou do centro de custo) falhou: nenhuma linha nasceria"
        )
    else:
        print(
            "\nKits do Produtos 2 (ERP): "
            + (
                "lidos."
                if kits_erp is not None
                else "o ERP não respondeu — vale o kit do cadastro daqui (como a tela)."
            )
        )
        a_vista = await a_vista_por_aba(session, vista)
        gravadas = await _linhas_por_aba(session)
        plano = ie.planejar(vista, [], list(DEPARTAMENTOS))
        previstas = [
            LinhaNova(c["categoria"], c["sku"], c["custo_bling"], c["modelo_bling"])
            for c in plano.criar
        ]
        mostrar_tela(a_vista, gravadas, previstas, tudo)
        res.recolocados, res.sem_linha, res.outro_codigo = casar(res.itens, previstas, vista)
    if res.sem_linha:
        res.paradas.append(
            f"{len(res.sem_linha)} itens de lote aberto sem linha nova pela regra (o item não teria"
            " onde ficar): " + "; ".join(f"{it.lote} {it.sku} ({m})" for it, m in res.sem_linha)
        )
    if res.outro_codigo:
        res.paradas.append(
            f"{len(res.outro_codigo)} itens de lote aberto cuja linha nova tem outro código (a"
            " entrada de estoque do fechamento iria para ele): "
            + "; ".join(f"{it.lote} {it.sku} → {n.sku}" for it, n in res.outro_codigo)
        )

    if not gravar:
        if previstas:
            res.novas = previstas
            res.depois = await _depois_previsto(session, res, previstas)
            mostrar_contagens("DEPOIS (previsto)", res.depois)
            mostrar_recolocados(res.recolocados)
            res.contas_depois = await contas_dos_lotes(
                session, res.lotes, itens_depois(res.recolocados)
            )
            mostrar_contas(res.lotes, res.contas_antes, res.contas_depois)
            # Fechados: o --gravar só passa com eles sem item nenhum (a conferência abaixo).
            res.contas_fechados_depois = await contas_dos_lotes(session, res.fechados, {})
            mostrar_contas_fechados(
                res.fechados, res.contas_fechados_antes, res.contas_fechados_depois
            )
        await session.rollback()
        _fim(res, gravar)
        return res

    if res.paradas or vista is None:
        await session.rollback()
        _fim(res, gravar)
        raise SystemExit("Nada foi gravado: " + " | ".join(res.paradas))

    # --- daqui em diante, grava (tudo ou nada) ---
    lotes_antes = await impressao_dos_lotes(session)
    sufixo = await _sufixo_livre(session, dia or date.today())
    copias = nomes_das_copias(sufixo)
    for tab, copia in copias.items():
        await session.execute(text(f"CREATE TABLE {t(copia)} AS SELECT * FROM {t(tab)}"))
    await session.execute(
        text(f"ALTER TABLE {t(copias['import_lote_items'])} ADD COLUMN product_id_novo uuid")
    )
    for tab, copia in copias.items():
        n_tab = await session.scalar(text(f"SELECT count(*) FROM {t(tab)}"))
        n_copia = await session.scalar(text(f"SELECT count(*) FROM {t(copia)}"))
        if n_tab != n_copia:
            await session.rollback()
            raise SystemExit(f"Nada foi gravado: a cópia de {tab} tem {n_copia} de {n_tab} linhas.")
    res.copia = copias["import_products"]

    # 3. Apaga as linhas das 3 abas (os itens de todos os lotes saem junto: ON DELETE CASCADE).
    await _historico(
        session,
        ACAO_APAGAR,
        "DELETE",
        ROTA_LINHAS,
        [
            (
                f"DELETE FROM {t('import_products')} WHERE categoria = ANY(:d)",
                {"d": list(DEPARTAMENTOS)},
            )
        ],
    )
    # 4. A regra da M-519 recria, com a função da tela, nesta transação.
    feito = await ie.sincronizar_na_transacao(session, vista, list(DEPARTAMENTOS))
    criadas = feito[0] if feito else 0
    res.novas = await _linhas_gravadas(session)
    previstas_set = {(n.categoria, n.sku.strip().lower()) for n in previstas}
    gravadas_set = {(n.categoria, n.sku.strip().lower()) for n in res.novas}
    if previstas_set != gravadas_set or criadas != len(previstas):
        await session.rollback()
        raise SystemExit(
            "Nada foi gravado: as linhas criadas não são as previstas"
            f" ({criadas} criadas, {len(previstas)} previstas; só criadas:"
            f" {sorted(gravadas_set - previstas_set)[:10]}; só previstas:"
            f" {sorted(previstas_set - gravadas_set)[:10]})."
        )
    certos, sem, outro = casar(res.itens, res.novas, vista)
    if sem or outro:
        await session.rollback()
        raise SystemExit("Nada foi gravado: item sem linha nova depois de criar (rode de novo).")
    res.recolocados = certos

    # 5. Recoloca os itens dos lotes abertos: o mesmo id e todos os campos, só o produto muda.
    cols = [c for c, _ in await _colunas(session, "import_lote_items") if c != "product_id"]
    lista_cols = ", ".join(_q(c) for c in cols)
    copia_itens = t(copias["import_lote_items"])
    comandos = []
    for it, nova in certos:
        comandos.append(
            (
                f"INSERT INTO {t('import_lote_items')} ({lista_cols}, product_id)"
                f" SELECT {lista_cols}, CAST(:novo AS uuid) FROM {copia_itens} WHERE id = :id",
                {"novo": str(nova.id), "id": it.id},
            )
        )
        comandos.append(
            (
                f"UPDATE {copia_itens} SET product_id_novo = CAST(:novo AS uuid) WHERE id = :id",
                {"novo": str(nova.id), "id": it.id},
            )
        )
    await _historico(session, ACAO_ITENS, "PUT", ROTA_ITENS, comandos)

    # Conferência campo a campo: cada item recolocado igual ao da cópia (menos o produto).
    iguais = await session.scalar(
        text(
            f"SELECT count(*) FROM {copia_itens} c JOIN {t('import_lote_items')} i ON i.id = c.id"
            " WHERE c.product_id_novo IS NOT NULL AND i.product_id = c.product_id_novo"
            f" AND ROW({', '.join('i.' + _q(c) for c in cols)})"
            f" IS NOT DISTINCT FROM ROW({', '.join('c.' + _q(c) for c in cols)})"
        )
    )
    res.depois = await contar(session)
    depois_itens = await itens_abertos(session)
    lotes_depois = await impressao_dos_lotes(session)
    erros = []
    if iguais != len(certos):
        erros.append(f"só {iguais} de {len(certos)} itens ficaram iguais à cópia")
    if res.depois.itens_fechados != 0:
        erros.append(f"{res.depois.itens_fechados} itens em lotes fechados")
    if len(depois_itens) != len(res.itens):
        erros.append(f"{len(depois_itens)} itens nos lotes abertos, eram {len(res.itens)}")
    # Pelo id do item (não pela ordem): o código da linha antiga pode ter espaço em volta ou
    # maiúscula (" DG053.CI ") e a nova vem do Estoque ("dg053.ci") — o mesmo código, como no
    # `casar`; a ordem da leitura muda com o espaço e não pode virar "mudou".
    depois_por_id = {it.id: it for it in depois_itens}
    for antes_it in res.itens:
        depois_it = depois_por_id.get(antes_it.id)
        if depois_it is None or (antes_it.sku.strip().lower(), antes_it.campos()) != (
            depois_it.sku.strip().lower(),
            depois_it.campos(),
        ):
            erros.append(f"item {antes_it.lote} {antes_it.sku.strip()} mudou")
    if lotes_antes != lotes_depois:
        erros.append("algum lote mudou")
    if erros:
        await session.rollback()
        raise SystemExit("Nada foi gravado: " + "; ".join(erros) + ".")

    await session.execute(
        text(f"INSERT INTO {t('produto_regras_cargas')} (nome, copia) VALUES (:n, :c)"),
        {"n": CARGA, "c": res.copia},
    )
    res.contas_depois = await contas_dos_lotes(session, res.lotes)
    res.contas_fechados_depois = await contas_dos_lotes(session, res.fechados)
    await session.commit()
    res.gravado = True

    mostrar_contagens("DEPOIS", res.depois)
    mostrar_itens("Lotes abertos e itens DEPOIS:", res.lotes, depois_itens)
    mostrar_recolocados(res.recolocados)
    mostrar_contas(res.lotes, res.contas_antes, res.contas_depois)
    mostrar_contas_fechados(res.fechados, res.contas_fechados_antes, res.contas_fechados_depois)
    print(
        f"\nGravado: {res.antes.linhas_total} linhas apagadas, {criadas} criadas pela regra,"
        f" {len(certos)} itens recolocados. Cópias: {', '.join(copias.values())}"
        f" (schema {pn.schema()}). Nenhum lote mudou; nada foi lançado no estoque."
    )
    return res


def _fim(res: Resultado, gravar: bool) -> None:
    if res.paradas:
        print("\nO --gravar PARA (nada é gravado):" if not gravar else "\nPAROU:")
        for p in res.paradas:
            print(f"  - {p}")
    elif not gravar:
        print("\nNada impede o --gravar. Para gravar: --gravar.")


# --------------------------------------------------------------- desfazer


async def desfazer(
    session: AsyncSession, *, gravar: bool = False, copia: str | None = None
) -> Resultado:
    """Volta tudo pelas cópias da carga gravada (só com `gravar`; sem, só mostra). Ver o topo."""
    res = Resultado()
    if not gravar:
        await session.execute(text("SET TRANSACTION READ ONLY"))
    print("DESFAZENDO" if gravar else "SIMULAÇÃO DO DESFAZER (nada é gravado)")
    if gravar:
        await _travar(session)
    gravada = await _carga_gravada(session)
    if gravada is None:
        await session.rollback()
        raise SystemExit("Nada foi desfeito: a carga da M-521 não está gravada.")
    if copia and copia != gravada[0]:
        await session.rollback()
        raise SystemExit(
            f"Nada foi desfeito: a carga gravada é a da cópia {gravada[0]}, não {copia}."
        )
    casa = _COPIA.match(gravada[0])
    if casa is None:
        await session.rollback()
        raise SystemExit(f"Nada foi desfeito: nome de cópia inesperado: {gravada[0]}.")
    copias = nomes_das_copias(casa.group(1))
    faltam = [c for c in copias.values() if not await _existe(session, c)]
    if faltam:
        await session.rollback()
        raise SystemExit(f"Nada foi desfeito: faltam as cópias {', '.join(faltam)}.")
    res.copia = gravada[0]
    desde = gravada[1]
    cp, ci, cl = (t(copias[tab]) for tab in TABELAS)

    res.antes = await contar(session)
    mostrar_contagens("AGORA", res.antes)

    # a) lotes da cópia que sumiram ou foram fechados/reabertos depois.
    lotes_mudados = [
        f"{nome} ({'sumiu' if agora_id is None else 'fechado/reaberto depois'})"
        for nome, agora_id in (
            await session.execute(
                text(
                    f"SELECT c.nome, l.id FROM {cl} c LEFT JOIN {t('import_lotes')} l"
                    " ON l.id = c.id WHERE l.id IS NULL"
                    " OR l.fechamento IS DISTINCT FROM c.fechamento ORDER BY c.nome"
                )
            )
        ).all()
    ]
    if lotes_mudados:
        res.paradas.append("lotes mudados depois da carga: " + ", ".join(lotes_mudados))

    # b) itens de agora × os que a carga deixou (a cópia com o product_id_novo).
    cols_i_lista = await _colunas_comuns(session, "import_lote_items", copias["import_lote_items"])
    cols = [c for c in cols_i_lista if c != "product_id"]
    linha_i = ", ".join("i." + _q(c) for c in cols)
    linha_c = ", ".join("c." + _q(c) for c in cols)
    mexidos = (
        await session.execute(
            text(
                "SELECT coalesce(l.nome, '?'), coalesce(p.sku, '?'),"
                " CASE WHEN c.id IS NULL THEN 'criado depois da carga'"
                "  WHEN i.id IS NULL THEN 'apagado depois da carga'"
                "  ELSE 'mudado depois da carga' END"
                f" FROM {t('import_lote_items')} i"
                f" JOIN {t('import_products')} p ON p.id = i.product_id"
                "  AND p.categoria = ANY(:d)"
                f" FULL JOIN (SELECT * FROM {ci} WHERE product_id_novo IS NOT NULL) c"
                "  ON c.id = i.id"
                f" LEFT JOIN {t('import_lotes')} l ON l.id = coalesce(i.lote_id, c.lote_id)"
                " WHERE c.id IS NULL OR i.id IS NULL"
                "  OR i.product_id IS DISTINCT FROM c.product_id_novo"
                f"  OR ROW({linha_i}) IS DISTINCT FROM ROW({linha_c})"
                " ORDER BY 1, 2"
            ),
            {"d": list(DEPARTAMENTOS)},
        )
    ).all()
    if mexidos:
        res.paradas.append(
            "itens mexidos depois da carga (o desfazer perderia): "
            + "; ".join(f"{lote} {sku} ({o_que})" for lote, sku, o_que in mexidos)
        )

    # c) linhas novas que uma PESSOA mudou (ou criou) depois da carga (Histórico). Sem corte por
    # hora (revisão): toda linha de hoje nas 3 abas tem id novo (da carga ou de depois), então
    # qualquer registro de pessoa nela é de depois da carga — e o `criado_em` é a hora em que a
    # transação da pessoa COMEÇOU: a que esperou a trava da carga fica com hora de antes da marca
    # e o corte deixaria passar (o desfazer apagaria a linha que ela criou sem avisar).
    por_pessoa = (
        await session.execute(
            text(
                f"SELECT DISTINCT p.categoria, p.sku FROM {t('historico_alteracao')} a"
                f" JOIN {t('import_products')} p ON p.id::text = a.registro_id"
                " WHERE a.tabela = 'import_products'"
                " AND a.ator_id IS NOT NULL AND a.ator_id <> :sistema"
                " AND p.categoria = ANY(:d) ORDER BY 1, 2"
            ),
            {"sistema": historico_sistema.ATOR_SISTEMA, "d": list(DEPARTAMENTOS)},
        )
    ).all()
    if por_pessoa:
        res.paradas.append(
            "linhas que uma pessoa mudou depois da carga (o desfazer apagaria): "
            + ", ".join(f"{cat}:{sku}" for cat, sku in por_pessoa)
        )

    # d) linhas que a tela criou depois, sozinha: saem (voltam pela regra).
    depois_da_carga = [
        f"{cat}:{sku}"
        for cat, sku in (
            await session.execute(
                text(
                    f"SELECT categoria, sku FROM {t('import_products')}"
                    " WHERE categoria = ANY(:d) AND created_at > :desde ORDER BY 1, 2"
                ),
                {"d": list(DEPARTAMENTOS), "desde": desde},
            )
        ).all()
    ]
    n_linhas = await session.scalar(
        text(f"SELECT count(*) FROM {cp} WHERE categoria = ANY(:d)"), {"d": list(DEPARTAMENTOS)}
    )
    n_itens = await session.scalar(
        text(
            f"SELECT count(*) FROM {ci} WHERE product_id IN"
            f" (SELECT id FROM {cp} WHERE categoria = ANY(:d))"
        ),
        {"d": list(DEPARTAMENTOS)},
    )
    print(
        f"\nPela cópia {res.copia}: voltam {n_linhas} linhas (mesmos ids) e {n_itens} itens de"
        " todos os lotes, como estavam. Os lotes não são mexidos."
    )
    if depois_da_carga:
        print(
            f"Linhas que a tela criou depois da carga (saem; voltam pela regra):"
            f" {', '.join(depois_da_carga)}"
        )

    if not gravar:
        await session.rollback()
        _fim(res, gravar)
        if not res.paradas:
            print("Para desfazer: --desfazer --gravar.")
        return res
    if res.paradas:
        await session.rollback()
        _fim(res, gravar)
        raise SystemExit("Nada foi desfeito: " + " | ".join(res.paradas))

    cols_p = ", ".join(
        _q(c) for c in await _colunas_comuns(session, "import_products", copias["import_products"])
    )
    cols_i = ", ".join(_q(c) for c in cols_i_lista)
    deps = {"d": list(DEPARTAMENTOS)}
    await _historico(
        session,
        ACAO_DESFAZER,
        "POST",
        ROTA_LINHAS,
        [
            (f"DELETE FROM {t('import_products')} WHERE categoria = ANY(:d)", deps),
            (
                f"INSERT INTO {t('import_products')} ({cols_p})"
                f" SELECT {cols_p} FROM {cp} WHERE categoria = ANY(:d)",
                deps,
            ),
            (
                f"INSERT INTO {t('import_lote_items')} ({cols_i})"
                f" SELECT {cols_i} FROM {ci}"
                f" WHERE product_id IN (SELECT id FROM {cp} WHERE categoria = ANY(:d))",
                deps,
            ),
        ],
    )
    # Conferência: as linhas e os itens iguais aos da cópia, linha a linha.
    for tab, copia_t, cols_t, onde in (
        ("import_products", cp, cols_p, "categoria = ANY(:d)"),
        (
            "import_lote_items",
            ci,
            cols_i,
            f"product_id IN (SELECT id FROM {cp} WHERE categoria = ANY(:d))",
        ),
    ):
        diferentes = await session.scalar(
            text(
                f"SELECT count(*) FROM ((SELECT {cols_t} FROM {t(tab)} WHERE {onde}"
                f" EXCEPT ALL SELECT {cols_t} FROM {copia_t} WHERE {onde})"
                f" UNION ALL (SELECT {cols_t} FROM {copia_t} WHERE {onde}"
                f" EXCEPT ALL SELECT {cols_t} FROM {t(tab)} WHERE {onde})) x"
            ),
            deps,
        )
        if diferentes:
            await session.rollback()
            raise SystemExit(
                f"Nada foi desfeito: {tab} ficaria com {diferentes} linhas diferentes da cópia."
            )
    await session.execute(
        text(f"DELETE FROM {t('produto_regras_cargas')} WHERE nome = :n"), {"n": CARGA}
    )
    await session.commit()
    res.gravado = True
    res.depois = await contar(session)
    mostrar_contagens("DEPOIS DO DESFAZER", res.depois)
    print(f"\nDesfeito pela cópia {res.copia}. As cópias ficam no banco, para conferir.")
    return res


async def _rodar(a: argparse.Namespace) -> None:
    async with _db.SessionLocal() as session:
        if a.desfazer:
            await desfazer(session, gravar=a.gravar, copia=a.copia)
        else:
            await rodar(session, gravar=a.gravar, tudo=a.tudo)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        description="M-521: Compras refeita pela regra nova e itens dos lotes abertos recolocados."
    )
    p.add_argument("--gravar", action="store_true", help="grava (sem isto, só mostra)")
    p.add_argument("--desfazer", action="store_true", help="volta tudo pelas cópias")
    p.add_argument("--copia", help="a cópia de import_products da carga a desfazer (conferência)")
    p.add_argument("--tudo", action="store_true", help="mostra as listas inteiras")
    a = p.parse_args(argv)
    if a.copia and not a.desfazer:
        p.error("--copia só vale com --desfazer")
    asyncio.run(_rodar(a))
    return 0


if __name__ == "__main__":
    sys.exit(main())
