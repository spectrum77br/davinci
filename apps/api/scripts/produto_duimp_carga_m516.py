"""M-516 — carga da DUIMP dos 36 celulares sem DUIMP no cadastro (pedido do dono, 06/12/2026).

A M-516 liga a regra "a nota e a etiqueta leem a DUIMP só do cadastro do produto"
(`produto_regras.duimp_padrao`, pelo número: o código sem a tag de envio). A conferência de
06/12/2026 achou 36 celulares sem DUIMP no cadastro nem na Compras (import_products); para eles a
nota usa hoje o texto do segmento (a reserva): "produto importado duimp 26BR0001329175-1 e
26BR0001193241-5". Ligar a regra assim tiraria esse texto da nota de 229 kits. O dono escolheu
preencher a DUIMP desses 36 no cadastro com esse MESMO texto e então ligar.

A lista dos 36 números e o texto são FIXOS (`NUMEROS` e `TEXTO`). Só grava onde a DUIMP do
cadastro está vazia (NULL ou só espaços); o número que já tem texto fica como está e é listado.
Não lê a chave `nf_duimp_so_produto`: roda igual com ela ligada ou desligada.

SIMULA por padrão, numa transação só de leitura: para cada número, se tem linha em
`produto_regras`, a DUIMP do cadastro hoje, o que vai gravar e quantos códigos e kits ativos do
cadastro do DaVinci o usam.

    API="docker compose -f docker-compose.yml -f docker-compose.prod.yml run --rm --no-deps -T api"
    $API python -m scripts.produto_duimp_carga_m516                       # simula
    $API python -m scripts.produto_duimp_carga_m516 --gravar              # grava
    $API python -m scripts.produto_duimp_carga_m516 --desfazer            # simula o desfazer
    $API python -m scripts.produto_duimp_carga_m516 --desfazer --gravar   # desfaz

--gravar: tudo ou nada. Antes de mudar, guarda a cópia em `produto_regras_backup_m516_<AAAAMMDD>`
(número, a DUIMP de antes, se a linha já existia, quando gravou e quando foi desfeita; se a do dia
já existe, `_2`, `_3`…) e grava UM registro no Histórico por produto, com o motivo "Carga DUIMP dos
celulares (M-516)" ("DUIMP padrão: — → o texto"). A marca `duimp_celulares_m516` em
`produto_regras_cargas` entra na mesma transação: carga já gravada não grava de novo.

--desfazer: volta EXATAMENTE o que a carga mudou, pela cópia da carga gravada (ou `--copia NOME`,
que precisa ser ela): a DUIMP que ainda é o texto da carga volta à de antes (Histórico "Desfazer
carga DUIMP dos celulares (M-516)"); a linha que a carga criou e que só tem os padrões sai; a marca
sai. O número que alguém mexeu depois da carga (outro texto, ou pelo Histórico, mesmo que tenha
voltado ao texto da carga) fica e é listado. Sem --gravar, só mostra.
"""

# ruff: noqa: S608, T201 — o schema e a tabela da cópia são nomes fixos, não dado da pessoa

from __future__ import annotations

import argparse
import asyncio
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import date

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as _db
from app.services.produto_regras import base_valida
from app.services.sku_tag_envio import tags_de_envio
from scripts import produto_numeros_carga as pn

# FIXOS (pedido do dono, conferência de 06/12/2026): os 36 celulares e o texto do segmento.
NUMEROS: tuple[str, ...] = (
    "dg078",
    "dg080",
    "dg093",
    "dg1000",
    "dg1002",
    "dg1003",
    "dg1005",
    "dg1010",
    "dg1011",
    "dg1012",
    "dg1016",
    "dg1018",
    "dg1019",
    "dg1020",
    "dg1021",
    "dg1022",
    "dg1023",
    "dg1029",
    "dg1030",
    "dg1031",
    "dg1032",
    "dg1033",
    "dg1034",
    "dg1036",
    "dg1037",
    "dg1038",
    "dg1039",
    "dg1044",
    "dg1045",
    "dg1046",
    "dg1047",
    "dg1048",
    "dg1049",
    "dg1052",
    "dg1053",
    "dg1056",
)
TEXTO = "produto importado duimp 26BR0001329175-1 e 26BR0001193241-5"

PREFIXO = "produto_regras_backup_m516_"
ACAO = "Carga DUIMP dos celulares (M-516)"
ACAO_DESFAZER = "Desfazer carga DUIMP dos celulares (M-516)"
CARGA = "duimp_celulares_m516"
COLUNA = "duimp_padrao"


def vazia(valor: str | None) -> bool:
    """A DUIMP do cadastro está vazia: NULL ou só espaços."""
    return valor is None or not valor.strip()


def _mostrar(valor: str | None) -> str:
    if valor is None:
        return "—"
    return valor if valor.strip() else "(só espaços)"


@dataclass
class Linha:
    base: str
    tem_linha: bool
    duimp: str | None
    codigos: int = 0
    kits: int = 0

    @property
    def recebe(self) -> bool:
        return vazia(self.duimp)


async def _tem_tabela(session: AsyncSession, nome: str) -> bool:
    return bool(
        await session.scalar(text("SELECT to_regclass(:t) IS NOT NULL"), {"t": pn.tabela(nome)})
    )


async def _carga_gravada(session: AsyncSession) -> str | None:
    """A cópia da carga gravada (None = não gravada; antes da 0580, a tabela nem existe)."""
    if not await _tem_tabela(session, "produto_regras_cargas"):
        return None
    return await session.scalar(
        text(f"SELECT copia FROM {pn.tabela('produto_regras_cargas')} WHERE nome = :n"),
        {"n": CARGA},
    )


async def ler(session: AsyncSession, *, travar: bool = False) -> list[Linha]:
    """Os 36 números: se têm linha em produto_regras e a DUIMP de hoje. `travar` = FOR UPDATE (no
    --gravar, ninguém muda a linha entre a leitura e a gravação)."""
    trava = " FOR UPDATE" if travar else ""
    linhas = await session.execute(
        text(
            f"SELECT sku_base, {COLUNA} FROM {pn.tabela('produto_regras')}"
            f" WHERE sku_base = ANY(:bases){trava}"
        ),
        {"bases": list(NUMEROS)},
    )
    hoje = dict(linhas.tuples().all())
    return [Linha(b, b in hoje, hoje.get(b)) for b in NUMEROS]


async def contar_codigos(session: AsyncSession, linhas: list[Linha]) -> None:
    """Quantos códigos ATIVOS do cadastro do DaVinci (`products`, situação A ou vazia) são do
    número (o simples, qualquer tag) e quantos kits ativos o têm como peça: o kit com "+" (pelo
    código) e o Composto sem "+" (pela composição do Bling, `bling_kit_components`). Só mostra."""
    tags = await tags_de_envio(session)
    numeros = {n.base for n in linhas}
    codigos: dict[str, set[str]] = defaultdict(set)
    kits: dict[str, set[str]] = defaultdict(set)
    produtos = await session.execute(
        text(
            f"SELECT DISTINCT lower(btrim(sku)) FROM {pn.tabela('products')}"
            " WHERE upper(btrim(coalesce(situacao, ''))) IN ('', 'A')"
        )
    )
    for (sku,) in produtos.all():
        base = base_valida(sku, tags)
        if base is None:
            continue
        pecas = base.split("+")
        if len(pecas) == 1:
            if base in numeros:
                codigos[base].add(sku)
            continue
        for p in set(pecas) & numeros:
            kits[p].add(sku)
    composicao = await session.execute(
        text(
            "SELECT DISTINCT lower(btrim(k.sku)), lower(btrim(c.sku))"
            f" FROM {pn.tabela('bling_kit_components')} kc"
            f" JOIN {pn.tabela('products')} k ON k.bling_product_id = kc.kit_bling_product_id"
            f" JOIN {pn.tabela('products')} c ON c.bling_product_id = kc.component_bling_product_id"
            " WHERE k.formato = 'E' AND upper(btrim(coalesce(k.situacao, ''))) IN ('', 'A')"
            " AND position('+' in k.sku) = 0 AND btrim(coalesce(c.sku, '')) <> ''"
        )
    )
    for kit, peca in composicao.all():
        if (b := base_valida(peca, tags)) in numeros:
            kits[b].add(kit)
    for n in linhas:
        n.codigos = len(codigos[n.base])
        n.kits = len(kits[n.base])


def mostrar(linhas: list[Linha]) -> None:
    print(f'Texto: "{TEXTO}" ({len(TEXTO)} letras). Números da lista: {len(linhas)}.')
    print(
        f"\n  {'Número':<8} {'Linha':<6} {'DUIMP do cadastro hoje':<24} {'Vai gravar':<12}"
        f" {'Códigos ativos':>14} {'Kits ativos':>12}"
    )
    for n in linhas:
        hoje = "vazia" if n.recebe else "tem texto"
        if n.recebe and n.duimp is not None:
            hoje = "vazia (só espaços)"
        print(
            f"  {n.base:<8} {'sim' if n.tem_linha else 'não':<6} {hoje:<24}"
            f" {'o texto' if n.recebe else '— (fica)':<12} {n.codigos:>14} {n.kits:>12}"
        )
    recebem = [n for n in linhas if n.recebe]
    ja = [n for n in linhas if not n.recebe]
    com_linha = sum(n.tem_linha for n in linhas)
    print(
        f"\nCom linha em produto_regras: {com_linha} de {len(linhas)}"
        f" ({len(linhas) - com_linha} sem linha: a carga cria)."
    )
    print(
        f"DUIMP vazia no cadastro (recebem o texto): {len(recebem)}."
        f" Já têm texto (ficam como estão): {len(ja)}."
    )
    for n in ja:
        igual = " (já é o texto da carga)" if n.duimp.strip() == TEXTO else ""
        print(f'  {n.base}: "{n.duimp}"{igual}')
    print(
        f"Códigos ativos desses números: {sum(n.codigos for n in linhas)}; kits ativos com eles"
        f" como peça: {sum(n.kits for n in linhas)} (um kit com dois deles conta nos dois)."
    )


async def rodar(session: AsyncSession, *, gravar: bool = False, dia: date | None = None) -> int:
    """Mostra e, só com `gravar`, grava. Devolve quantos números recebem (ou receberam) o texto."""
    if not gravar:
        await session.execute(text("SET TRANSACTION READ ONLY"))
    print("GRAVANDO" if gravar else "SIMULAÇÃO (nada é gravado)")
    linhas = await ler(session, travar=gravar)
    await contar_codigos(session, linhas)
    mostrar(linhas)
    recebem = [n for n in linhas if n.recebe]
    gravada = await _carga_gravada(session)
    if not gravar:
        await session.rollback()
        if gravada:
            print(f"\nA carga JÁ está gravada (cópia {gravada}): o --gravar recusa.")
        print("\nPara gravar: --gravar.")
        return len(recebem)
    if not await _tem_tabela(session, "produto_regras_cargas"):
        await session.rollback()
        raise SystemExit("Nada foi gravado: rode antes a migration 0580 (produto_regras_cargas).")
    if gravada:
        await session.rollback()
        raise SystemExit(
            f"Nada foi gravado: a carga já está gravada (cópia {gravada}). Para gravar de novo,"
            " desfaça antes (--desfazer --gravar)."
        )
    copia = await pn.nome_livre(session, PREFIXO, dia or date.today())
    await session.execute(
        text(
            f"CREATE TABLE {pn.tabela(copia)} (sku_base text PRIMARY KEY, {COLUNA} text,"
            " existia boolean NOT NULL, gravado_em timestamptz NOT NULL DEFAULT now(),"
            " desfeito_em timestamptz)"
        )
    )
    regras = pn.tabela("produto_regras")
    for n in recebem:
        criou = await pn.garantir_linha(session, n.base)
        await pn.no_historico(
            session,
            n.base,
            ACAO,
            # Só se ainda é a de antes (a lida acima, com a linha travada).
            f"UPDATE {regras} SET {COLUNA} = :t WHERE sku_base = :b"
            f" AND {COLUNA} IS NOT DISTINCT FROM :d",
            {"b": n.base, "t": TEXTO, "d": n.duimp},
        )
        await session.execute(
            text(
                f"INSERT INTO {pn.tabela(copia)} (sku_base, {COLUNA}, existia) VALUES (:b, :d, :e)"
            ),
            {"b": n.base, "d": n.duimp, "e": not criou},
        )
    # Tudo ou nada: cada número da cópia tem de estar com o texto da carga.
    certos = await session.scalar(
        text(
            f"SELECT count(*) FROM {pn.tabela(copia)} b JOIN {regras} r USING (sku_base)"
            f" WHERE r.{COLUNA} = :t"
        ),
        {"t": TEXTO},
    )
    if certos != len(recebem):
        await session.rollback()
        raise SystemExit(
            f"Nada foi gravado: só {certos} de {len(recebem)} números ficariam com o texto"
            " (alguém mudou a DUIMP durante a carga). Rode de novo."
        )
    await session.execute(
        text(f"INSERT INTO {pn.tabela('produto_regras_cargas')} (nome, copia) VALUES (:n, :c)"),
        {"n": CARGA, "c": copia},
    )
    await session.commit()
    criadas = sum(not n.tem_linha for n in recebem)
    print(
        f"\nGravados: {len(recebem)} números com a DUIMP do texto ({criadas} linhas novas em"
        f" produto_regras). Cópia em {pn.schema()}.{copia}."
    )
    return len(recebem)


async def desfazer(session: AsyncSession, *, gravar: bool = False, copia: str | None = None) -> int:
    """Volta o que a carga mudou e tira a marca (só com `gravar`; sem, só mostra). Devolve quantos
    números voltam (ou voltaram) à DUIMP de antes."""
    if not gravar:
        await session.execute(text("SET TRANSACTION READ ONLY"))
    print("DESFAZENDO" if gravar else "SIMULAÇÃO DO DESFAZER (nada é gravado)")
    gravada = await _carga_gravada(session)
    nomes = await pn.copias(session, PREFIXO)
    copia = copia or gravada or (nomes[0] if nomes else None)
    if not copia or copia not in nomes:
        await session.rollback()
        raise SystemExit(f"Nada foi desfeito: não achei a cópia {copia or PREFIXO + '<AAAAMMDD>'}.")
    if gravada and copia != gravada:
        # Como a M-532: a marca é da carga gravada agora; desfazer outra cópia não voltava nada e
        # tirava a marca, deixando a carga de agora gravada para sempre.
        await session.rollback()
        raise SystemExit(
            f"Nada foi desfeito: a carga gravada agora é a da cópia {gravada}. Desfaça essa antes"
            " (--desfazer, sem --copia)."
        )
    regras = pn.tabela("produto_regras")
    if gravar:
        # Trava as linhas da carga: ninguém muda a DUIMP entre a leitura e a volta.
        await session.execute(
            text(
                f"SELECT 1 FROM {regras} WHERE sku_base IN"
                f" (SELECT sku_base FROM {pn.tabela(copia)} WHERE desfeito_em IS NULL)"
                " FOR UPDATE"
            )
        )
    linhas = (
        await session.execute(
            text(
                f"SELECT b.sku_base, b.{COLUNA}, b.existia, r.{COLUNA}"
                f" FROM {pn.tabela(copia)} b LEFT JOIN {regras} r ON r.sku_base = b.sku_base"
                " WHERE b.desfeito_em IS NULL ORDER BY b.sku_base"
            )
        )
    ).all()
    # Quem mexeu depois da carga, mesmo voltando ao texto dela (T → X → T): a escolha é da pessoa.
    mexeu = await pn.mexidos_no_historico(session, copia, (COLUNA,), ACAO)
    voltam = [
        (base, antes, existia)
        for base, antes, existia, agora in linhas
        if agora == TEXTO and COLUNA not in mexeu.get(base, set())
    ]
    mexidos = [
        (base, agora)
        for base, _antes, _existia, agora in linhas
        if not (agora == TEXTO and COLUNA not in mexeu.get(base, set()))
    ]
    if not gravar:
        await session.rollback()
        print(
            f"Pela cópia {copia}: {len(voltam)} números voltam à DUIMP de antes"
            f" ({sum(not e for _, _, e in voltam)} linhas que a carga criou podem sair)."
        )
        for base, agora in mexidos:
            print(f'  mexido depois da carga (fica como está): {base} = "{_mostrar(agora)}"')
        print("\nPara desfazer: --desfazer --gravar.")
        return len(voltam)
    apagadas = 0
    for base, antes, existia in voltam:
        await pn.no_historico(
            session,
            base,
            ACAO_DESFAZER,
            f"UPDATE {regras} SET {COLUNA} = :d WHERE sku_base = :b AND {COLUNA} = :t",
            {"b": base, "d": antes, "t": TEXTO},
        )
        if not existia and await pn.apagar_se_vazia(session, base):
            apagadas += 1
    for base, *_ in linhas:
        await session.execute(
            text(f"UPDATE {pn.tabela(copia)} SET desfeito_em = now() WHERE sku_base = :b"),
            {"b": base},
        )
    await session.execute(
        text(f"DELETE FROM {pn.tabela('produto_regras_cargas')} WHERE nome = :n"), {"n": CARGA}
    )
    await session.commit()
    print(
        f"Desfeito pela cópia {copia}: {len(voltam)} números voltaram à DUIMP de antes"
        f" ({apagadas} linhas que a carga criou saíram)."
    )
    if mexidos:
        print(
            "Mexidos depois da carga (ficaram como estão): "
            + ", ".join(f'{b} = "{_mostrar(a)}"' for b, a in mexidos)
        )
    return len(voltam)


async def _rodar(a: argparse.Namespace) -> None:
    async with _db.SessionLocal() as session:
        if a.desfazer:
            await desfazer(session, gravar=a.gravar, copia=a.copia)
        else:
            await rodar(session, gravar=a.gravar)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        description="M-516: DUIMP do segmento no cadastro dos 36 celulares sem DUIMP."
    )
    p.add_argument("--gravar", action="store_true", help="grava (sem isto, só mostra)")
    p.add_argument("--desfazer", action="store_true", help="volta o que a carga mudou")
    p.add_argument("--copia", help="a tabela de cópia a desfazer (padrão: a da carga gravada)")
    a = p.parse_args(argv)
    if a.copia and not a.desfazer:
        p.error("--copia só vale com --desfazer")
    asyncio.run(_rodar(a))
    return 0


if __name__ == "__main__":
    sys.exit(main())
