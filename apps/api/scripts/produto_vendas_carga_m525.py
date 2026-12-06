"""M-525/M-530 — carga inicial de Vendas, Garantia e Categoria de venda (pedidos do dono, 05/12 e
06/12/2026).

"Pode começar em sim todos os produtos simples e compostos na parte de vendas"; a Garantia e a
Categoria de venda passam a ser digitadas no produto. A leitura dos números é a de
scripts/produto_numeros_carga.py (número = código sem a tag de envio; o kit tem o seu).

a) VENDAS = Sim em todos, Simples e kit, de qualquer situação, centro e condição. Com a M-530 o
   padrão da coluna já é Sim e o produto sem registro já é lido Sim: a carga só CONTA (por centro e
   formato, ativos e inativos). Quem foi desligado à mão depois da publicação continua Não (M-530) e
   é listado.
b) GARANTIA (meses): copia para o número, se ele ainda não tem, a `garantia_meses` das linhas da
   Tabela de Preços em que ele está hoje (corte de código de services/pricing/sku_match). Linhas com
   valores diferentes, linha sem garantia ou sem linha: não grava e lista.
c) CATEGORIA DE VENDA: o número sem a sua recebe a categoria (segment_id) da linha em que está hoje,
   se for uma só e da tabela de contas do centro que vale nele. Quem já tem fica. Lista onde o
   produto e a linha discordam.

Com a carga GRAVADA (a linha `vendas_m525` em `produto_regras_cargas`, na mesma transação), a
Garantia e a Categoria de venda do Produtos 2 passam a ser as do produto (services/
produto_compras_vendas.carga_vendas_gravada). Desfeita, tudo volta a ser lido da linha.

SIMULA por padrão, numa transação só de leitura (roda na produção antes da migration 0580, sem
gravar nada). Número com mais de uma Descrição: lista e não grava (com --pular-repetidos grava sem
eles, que ficam como estão).

A lista do Produtos 2 vem do ERP, pela entrada (`--erp -`; sem ela, o cadastro do DaVinci, que em
06/12/2026 era diferente do Produtos 2 em ~80 números):

    ERP="docker exec -w /app davinci-erp_worker-1 uv run --no-sync python -m \\
      app.erp_local.produtos_numeros_m518 --database /var/lib/davinci-erp/erp.sqlite3"
    API="docker compose -f docker-compose.yml -f docker-compose.prod.yml run --rm --no-deps -T api"
    $ERP | $API python -m scripts.produto_vendas_carga_m525 --erp -            # simula
    $ERP | $API python -m scripts.produto_vendas_carga_m525 --erp - --gravar   # grava
    $API python -m scripts.produto_vendas_carga_m525 --desfazer                # desfaz

--gravar (depois da migration 0580 e do código novo): tudo ou nada. Antes de mudar, guarda a cópia
em `produto_regras_backup_m525_<AAAAMMDD>` e grava UM registro no Histórico por produto mudado, com
o motivo "Carga inicial Vendas" ("Garantia (meses): — → 12", "Categoria de venda: — → Malas").
Carga já gravada (a linha `vendas_m525`): não grava de novo.

--desfazer: volta EXATAMENTE o que a carga mudou (o valor que ainda é o da carga volta ao de antes;
o que alguém mexeu depois fica e é listado), tira a linha que a carga criou se só tem os padrões e
tira a `vendas_m525` (a leitura volta a ser a da linha). M-525, revisão (06/12/2026): "mexeu
depois" é também a ida e volta ao mesmo valor (12 → 6 → 12), pelo Histórico
(produto_numeros_carga.mexidos_no_historico); e `--copia` de outra cópia que não a da carga gravada
agora é recusado (desfazer a antiga não voltava nada e tirava a marca da carga de agora).
"""

# ruff: noqa: S608, T201 — o schema e a tabela da cópia são nomes fixos, não dado da pessoa

from __future__ import annotations

import argparse
import asyncio
import sys
from dataclasses import dataclass
from datetime import date
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as _db
from app.models import CentroCusto
from scripts import produto_numeros_carga as pn

PREFIXO = "produto_regras_backup_m525_"
ACAO = "Carga inicial Vendas"
ACAO_DESFAZER = "Desfazer carga inicial Vendas"
# FIXO: o mesmo de models/produto_regras.CARGA_VENDAS_M525 (o teste confere).
CARGA = "vendas_m525"


@dataclass
class Plano:
    """O que a carga faz num número (None = não mexe)."""

    numero: pn.Numero
    garantia: int | None = None
    categoria: UUID | None = None

    @property
    def muda(self) -> bool:
        return self.garantia is not None or self.categoria is not None


def _uuid(v) -> UUID | None:
    try:
        return UUID(str(v)) if v else None
    except ValueError:
        return None


async def planejar(session: AsyncSession, leitura: pn.Leitura):
    """Os planos e as listas do que não grava."""
    centros = {c.id: c for c in (await session.execute(select(CentroCusto))).scalars()}
    nomes_seg = {
        r[0]: r[1]
        for r in (
            await session.execute(text(f"SELECT id, name FROM {pn.tabela('segments')}"))
        ).all()
    }
    planos: list[Plano] = []
    garantia_varias, garantia_sem_valor, sem_linha, garantia_difere = [], [], [], []
    categoria_varias, categoria_difere, categoria_outro_centro, categoria_sem_folha = [], [], [], []
    for n in sorted(leitura.numeros.values(), key=lambda n: n.base):
        plano = Plano(n)
        linhas = n.linhas
        if not linhas:
            sem_linha.append(n)
        # b) Garantia
        valores = {linha["garantia_meses"] for linha in linhas}
        propria = n.valor("garantia_meses")
        if len(valores) > 1:
            garantia_varias.append((n, valores, linhas))
        elif valores == {None}:
            garantia_sem_valor.append((n, linhas))
        elif len(valores) == 1:
            valor = next(iter(valores))
            if propria is None:
                plano.garantia = int(valor)
            elif int(propria) != int(valor):
                garantia_difere.append((n, propria, valor))
        # c) Categoria de venda
        folhas = {linha["folha"] for linha in linhas}
        propria_cat = _uuid(n.valor("categoria_venda_id"))
        if len(folhas) > 1:
            categoria_varias.append((n, folhas, linhas))
        elif folhas == {None}:
            categoria_sem_folha.append((n, linhas))
        elif len(folhas) == 1:
            folha = next(iter(folhas))
            if propria_cat is None:
                escolhido = centros.get(_uuid(n.valor("centro_custo_id")) or UUID(int=0))
                pai = linhas[0]["pai"]
                if escolhido is not None and escolhido.segment_id != pai:
                    categoria_outro_centro.append((n, escolhido.nome, folha))
                else:
                    plano.categoria = folha
            elif propria_cat != folha:
                categoria_difere.append((n, propria_cat, folha))
        planos.append(plano)
    return planos, {
        "sem_linha": sem_linha,
        "garantia_varias": garantia_varias,
        "garantia_sem_valor": garantia_sem_valor,
        "garantia_difere": garantia_difere,
        "categoria_varias": categoria_varias,
        "categoria_difere": categoria_difere,
        "categoria_outro_centro": categoria_outro_centro,
        "categoria_sem_folha": categoria_sem_folha,
        "nomes_seg": nomes_seg,
    }


def _linhas_txt(linhas) -> str:
    return "; ".join(f"{linha['name']} ({linha['garantia_meses']})" for linha in linhas)


def mostrar(planos: list[Plano], listas: dict) -> None:
    seg = listas["nomes_seg"]

    def nome_seg(i) -> str:
        return seg.get(i, "—") if i else "—"

    g = [p for p in planos if p.garantia is not None]
    c = [p for p in planos if p.categoria is not None]
    print(f"\nb) GARANTIA: grava em {len(g)} números (os que não têm e estão numa linha só valor).")
    print(
        f"   NÃO grava — linhas com valores diferentes: {len(listas['garantia_varias'])};"
        f" linha sem garantia: {len(listas['garantia_sem_valor'])};"
        f" sem linha: {len(listas['sem_linha'])};"
        f" já tem outra: {len(listas['garantia_difere'])}."
    )
    for n, valores, linhas in listas["garantia_varias"]:
        vs = ", ".join("—" if v is None else str(v) for v in sorted(valores, key=lambda v: v or -1))
        print(f"   - {n.base}: valores {vs} — {_linhas_txt(linhas)}")
    for n, linhas in listas["garantia_sem_valor"]:
        print(f"   - {n.base}: linha sem garantia — {_linhas_txt(linhas)}")
    for n, propria, valor in listas["garantia_difere"]:
        print(f"   - {n.base}: produto {propria}, linha {valor} (fica a do produto)")
    # M-525, revisão (06/12/2026): o pedido (item 7b) quer na resposta TODOS os números sem
    # linha, pelo nome; antes saíam só os 60 primeiros ativos.
    sem = listas["sem_linha"]
    ativos = [n.base for n in sem if n.ativo]
    inativos = [n.base for n in sem if not n.ativo]
    print(
        f"   Sem linha na tela Vendas: {len(sem)} números ({len(ativos)} ativos,"
        f" {len(inativos)} inativos)."
    )
    print(f"   Ativos: {', '.join(ativos) or '—'}")
    print(f"   Inativos: {', '.join(inativos) or '—'}")
    print(
        f"\nc) CATEGORIA DE VENDA: grava em {len(c)} números (sem a sua, numa linha só com"
        " categoria)."
    )
    print(
        f"   NÃO grava — linhas com categorias diferentes: {len(listas['categoria_varias'])};"
        f" centro escolhido de outro departamento: {len(listas['categoria_outro_centro'])};"
        f" linha sem categoria de venda: {len(listas['categoria_sem_folha'])}."
        f" Produto e linha discordam (fica a do produto): {len(listas['categoria_difere'])}."
    )
    for n, folhas, _ in listas["categoria_varias"]:
        print(f"   - {n.base}: {', '.join(sorted(nome_seg(f) for f in folhas))}")
    for n, centro, folha in listas["categoria_outro_centro"]:
        print(f"   - {n.base}: centro escolhido {centro}, linha em {nome_seg(folha)}")
    for n, propria, folha in listas["categoria_difere"]:
        print(f"   - {n.base}: produto {nome_seg(propria)}, linha {nome_seg(folha)}")


async def rodar(
    session: AsyncSession,
    *,
    gravar: bool = False,
    dia: date | None = None,
    erp: list | None = None,
    pular_repetidos: bool = False,
) -> int:
    """Mostra e, só com `gravar`, grava. Devolve quantos números mudam."""
    if not gravar:
        await session.execute(text("SET TRANSACTION READ ONLY"))
    print("GRAVANDO" if gravar else "SIMULAÇÃO (nada é gravado)")
    leitura = await pn.carregar(session, erp)
    numeros = list(leitura.numeros.values())
    pn.cabecalho(leitura)
    pn.contagem("a) VENDAS = SIM (todos, Simples e kits, de qualquer situação):", numeros)
    desligados = sorted(n.base for n in numeros if not n.valor("vendas"))
    print(
        "   Vendas já é Sim pelo padrão (M-530): a carga não muda nenhum. Desligados à mão (ficam"
        f" Não): {len(desligados)}{': ' + ', '.join(desligados) if desligados else ''}."
    )
    planos, listas = await planejar(session, leitura)
    mostrar(planos, listas)
    pulados = {n.base for n in leitura.repetidos} if pular_repetidos else set()
    mudam = [p for p in planos if p.muda and p.numero.base not in pulados]
    print(f"\nMudam: {len(mudam)} números.")
    repetidos = pn.mostrar_repetidos(leitura)
    if not gravar:
        await session.rollback()
        print("Para gravar: --gravar (depois da migration 0580).")
        return len(mudam)
    if repetidos and not pular_repetidos:
        await session.rollback()
        raise SystemExit("Nada foi gravado: há número com mais de uma Descrição (lista acima).")
    if not await pn.tem_coluna(session, "garantia_meses"):
        await session.rollback()
        raise SystemExit("Nada foi gravado: rode antes a migration 0580 (coluna garantia_meses).")
    ja = await session.scalar(
        text(f"SELECT copia FROM {pn.tabela('produto_regras_cargas')} WHERE nome = :n"),
        {"n": CARGA},
    )
    if ja:
        await session.rollback()
        raise SystemExit(
            f"Nada foi gravado: a carga já está gravada (cópia {ja}). Para gravar de novo, desfaça"
            " antes (--desfazer)."
        )
    copia = await pn.nome_livre(session, PREFIXO, dia or date.today())
    await session.execute(
        text(
            f"CREATE TABLE {pn.tabela(copia)} (sku_base text PRIMARY KEY,"
            " existia boolean NOT NULL, garantia_antes smallint, garantia_depois smallint,"
            " categoria_antes uuid, categoria_depois uuid, mexeu_garantia boolean NOT NULL,"
            " mexeu_categoria boolean NOT NULL, gravado_em timestamptz NOT NULL DEFAULT now(),"
            " desfeito_em timestamptz)"
        )
    )
    regras = pn.tabela("produto_regras")
    for p in mudam:
        base = p.numero.base
        criou = await pn.garantir_linha(session, base)
        antes_g = p.numero.valor("garantia_meses")
        antes_c = _uuid(p.numero.valor("categoria_venda_id"))
        await session.execute(
            text(
                f"INSERT INTO {pn.tabela(copia)} (sku_base, existia, garantia_antes,"
                " garantia_depois, categoria_antes, categoria_depois, mexeu_garantia,"
                " mexeu_categoria) VALUES (:b, :existia, :ga, :gd, :ca, :cd, :mg, :mc)"
            ),
            {
                "b": base,
                "existia": not criou,
                "ga": antes_g,
                "gd": p.garantia if p.garantia is not None else antes_g,
                "ca": antes_c,
                "cd": p.categoria if p.categoria is not None else antes_c,
                "mg": p.garantia is not None,
                "mc": p.categoria is not None,
            },
        )
        sets, params = [], {"b": base}
        if p.garantia is not None:
            sets.append("garantia_meses = :g")
            params["g"] = p.garantia
        if p.categoria is not None:
            sets.append("categoria_venda_id = :c")
            params["c"] = p.categoria
        await pn.no_historico(
            session,
            base,
            ACAO,
            f"UPDATE {regras} SET {', '.join(sets)} WHERE sku_base = :b",
            params,
        )
    await session.execute(
        text(f"INSERT INTO {pn.tabela('produto_regras_cargas')} (nome, copia) VALUES (:n, :c)"),
        {"n": CARGA, "c": copia},
    )
    await session.commit()
    print(
        f"Gravados: {len(mudam)} números. Cópia em {pn.schema()}.{copia}. A Garantia e a"
        " Categoria de venda do Produtos 2 passam a ser as do produto."
    )
    return len(mudam)


async def desfazer(session: AsyncSession, *, copia: str | None = None) -> int:
    """Volta o que a carga mudou e tira a `vendas_m525`. Devolve quantos números voltaram."""
    gravada = await session.scalar(
        text(f"SELECT copia FROM {pn.tabela('produto_regras_cargas')} WHERE nome = :n"),
        {"n": CARGA},
    )
    nomes = await pn.copias(session, PREFIXO)
    copia = copia or gravada or (nomes[0] if nomes else None)
    if not copia or copia not in nomes:
        raise SystemExit(f"Nada foi desfeito: não achei a cópia {copia or PREFIXO + '<AAAAMMDD>'}.")
    if gravada and copia != gravada:
        # M-525, revisão (06/12/2026): a marca `vendas_m525` é da carga gravada agora; desfazer
        # outra cópia (já desfeita) não voltava nada e tirava a marca, deixando os dados da carga
        # de agora gravados para sempre.
        raise SystemExit(
            f"Nada foi desfeito: a carga gravada agora é a da cópia {gravada}. Desfaça essa antes"
            " (--desfazer, sem --copia)."
        )
    regras = pn.tabela("produto_regras")
    linhas = (
        await session.execute(
            text(
                "SELECT b.sku_base, b.existia, b.garantia_antes, b.garantia_depois,"
                " b.categoria_antes, b.categoria_depois, b.mexeu_garantia, b.mexeu_categoria,"
                " r.garantia_meses, r.categoria_venda_id"
                f" FROM {pn.tabela(copia)} b LEFT JOIN {regras} r ON r.sku_base = b.sku_base"
                " WHERE b.desfeito_em IS NULL ORDER BY b.sku_base"
            )
        )
    ).all()
    # M-525, revisão (06/12/2026): quem mexeu depois da carga, mesmo voltando ao valor dela.
    mexeu = await pn.mexidos_no_historico(
        session, copia, ("garantia_meses", "categoria_venda_id"), ACAO
    )
    voltaram, mexidos, apagadas = 0, [], 0
    for base, existia, ga, gd, ca, cd, mg, mc, g_agora, c_agora in linhas:
        sets, params, outro = [], {"b": base}, False
        colunas = mexeu.get(base, set())
        if mg:
            if g_agora == gd and "garantia_meses" not in colunas:
                sets.append("garantia_meses = :g")
                params["g"] = ga
            else:
                outro = True
        if mc:
            if c_agora == cd and "categoria_venda_id" not in colunas:
                sets.append("categoria_venda_id = :c")
                params["c"] = ca
            else:
                outro = True
        if sets:
            await pn.no_historico(
                session,
                base,
                ACAO_DESFAZER,
                f"UPDATE {regras} SET {', '.join(sets)} WHERE sku_base = :b",
                params,
            )
            voltaram += 1
            if not existia and await pn.apagar_se_vazia(session, base):
                apagadas += 1
        if outro:
            mexidos.append(base)
        await session.execute(
            text(f"UPDATE {pn.tabela(copia)} SET desfeito_em = now() WHERE sku_base = :b"),
            {"b": base},
        )
    await session.execute(
        text(f"DELETE FROM {pn.tabela('produto_regras_cargas')} WHERE nome = :n"), {"n": CARGA}
    )
    await session.commit()
    print(
        f"Desfeito pela cópia {copia}: {voltaram} números voltaram ({apagadas} linhas que a carga"
        " criou saíram). A Garantia e a Categoria de venda voltam a ser lidas da linha."
    )
    if mexidos:
        print(f"Mexidos depois da carga (ficaram como estão): {', '.join(mexidos)}")
    return voltaram


async def _rodar(a: argparse.Namespace) -> None:
    erp = pn.ler_erp(a.erp) if a.erp else None
    async with _db.SessionLocal() as session:
        if a.desfazer:
            await desfazer(session, copia=a.copia)
        else:
            await rodar(session, gravar=a.gravar, erp=erp, pular_repetidos=a.pular_repetidos)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        description="M-525: carga inicial de Vendas, Garantia e Categoria de venda."
    )
    g = p.add_mutually_exclusive_group()
    g.add_argument("--gravar", action="store_true", help="grava (sem isto, só mostra)")
    g.add_argument("--desfazer", action="store_true", help="volta o que a carga mudou")
    p.add_argument("--copia", help="a tabela de cópia a desfazer (padrão: a da carga gravada)")
    p.add_argument(
        "--erp", help='a lista do Produtos 2 (app.erp_local.produtos_numeros_m518; "-" = a entrada)'
    )
    p.add_argument(
        "--pular-repetidos",
        action="store_true",
        help="grava sem os números com mais de uma Descrição (eles ficam como estão)",
    )
    asyncio.run(_rodar(p.parse_args(argv)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
