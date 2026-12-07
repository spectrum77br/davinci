"""M-549 — queima de estoque: mostra o que a rodada faria AGORA, sem gravar nada (06/12/2026).

A regra (services/vendas_queima) roda sozinha a cada 5 min no worker, logo antes do acerto das
linhas da tela Vendas. Este roteiro faz as MESMAS contas (o Disponível do ERP, o cadastro, a
categoria de venda e a marca) por uma conexão SÓ LEITURA (default_transaction_read_only: o banco
recusa qualquer escrita) e mostra:
  * os números que a rodada DESLIGARIA (Vendas = Não, queima de estoque sem Disponível), com o
    Disponível de cada código e se estão hoje na tela Vendas (em qual linha);
  * os que ela RELIGARIA (desligados por ela, com peça de volta);
  * as linhas que o acerto da M-526 desativaria por isso — também as protegidas (anúncio ativo,
    preço fixado, cartão da Conferência), que a queima tira mesmo assim (item 7);
  * os que ela NÃO mexe: categorias de venda que divergem e Disponível desconhecido.
A chave (VENDAS_QUEIMA_ESTOQUE) não é olhada: mostra o que a rodada faria com ela ligada.

Uso (contêiner avulso da API, que aguenta publicação):
    cd /opt/davinci && docker compose -f docker-compose.yml -f docker-compose.prod.yml \\
      run --rm --no-deps -T api python -m scripts.vendas_queima_m549
  --tudo    listas inteiras (sem ele, as primeiras 60 de cada)
Só roda com a migration 0586 aplicada (o modelo lê a coluna da marca) e o contêiner erp refeito
(sem o ?situacao=todas da M-549 a resposta é "ERP sem resposta"). Como a chave nasce LIGADA, para
simular ANTES da primeira rodada de verdade publique com VENDAS_QUEIMA_ESTOQUE=false no .env.
"""

# ruff: noqa: T201 — a saída é o terminal

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import sys
from collections.abc import Sequence

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import get_settings
from app.services import vendas_queima as queima
from app.services.pricing import linhas_do_cadastro as ldc
from app.services.pricing import linhas_do_cadastro_acerto as acerto
from app.services.pricing import linhas_do_cadastro_leitura as leitura

MOSTRAR = 60


def _engine_so_leitura():
    """A conexão da simulação: o banco recusa qualquer escrita."""
    s = get_settings()
    return create_async_engine(
        s.database_url,
        pool_size=1,
        max_overflow=0,
        connect_args={
            "server_settings": {
                "application_name": f"{s.app_name}-m549-simular",
                "default_transaction_read_only": "on",
            }
        },
    )


def _lista(titulo: str, itens: Sequence[str], tudo: bool) -> None:
    print(f"\n{titulo}: {len(itens)}")
    for item in itens if tudo else itens[:MOSTRAR]:
        print(f"  {item}")
    if not tudo and len(itens) > MOSTRAR:
        print(f"  … e mais {len(itens) - MOSTRAR} (--tudo mostra todos)")


async def _linhas_de_hoje(session: AsyncSession) -> dict[str, list[ldc.LinhaHoje]]:
    """Número → as linhas ATIVAS da tela Vendas que o têm (o corte de sku_match do acerto)."""
    raiz_de, _, _ = await leitura.segmentos(session)
    linhas, _ = await leitura.ler_linhas(session, raiz_de)
    ativas = [x for x in linhas if x.ativa and x.departamento in ldc.DEPARTAMENTOS]
    return {d: [x for x in ativas if x.departamento == d] for d in ldc.DEPARTAMENTOS}


def _onde(numero: str, por_dept: dict[str, list[ldc.LinhaHoje]]) -> list[ldc.LinhaHoje]:
    out: list[ldc.LinhaHoje] = []
    for d, linhas in por_dept.items():
        indice = ldc.IndiceLinhas(d, [(str(x.id), x.codigos) for x in linhas])
        por_id = {str(x.id): x for x in linhas}
        out += [por_id[k] for k in indice.numeros(numero)]
    return out


async def _linhas_que_saem(
    session: AsyncSession, produtos, desligar: set[str], religar: set[str]
) -> list[str]:
    """As linhas que o acerto desativaria depois da rodada (o cadastro com os Vendas trocados), com
    a proteção que a queima não deixa segurar."""
    codigos = [
        dataclasses.replace(c, vendas=False)
        if c.numero in desligar
        else dataclasses.replace(c, vendas=True)
        if c.numero in religar
        else c
        for c in await leitura.carregar_codigos(session, produtos)
    ]
    raiz_de, _, _ = await leitura.segmentos(session)
    linhas, _ = await leitura.ler_linhas(session, raiz_de)
    resultado = ldc.agrupar(codigos)
    plano = ldc.planejar(resultado, linhas, reativar=True)
    sem_grupo = [m.linha for m in plano.com(ldc.DESATIVAR) if m.linha is not None]
    if not sem_grupo:
        return []
    protecoes = await acerto._protecoes(session, sem_grupo)
    marcados = (await acerto.numeros_da_queima(session) - religar) | desligar
    liberadas = ldc.linhas_da_queima(plano, marcados)
    out = []
    for linha in sem_grupo:
        motivo = "; ".join(protecoes.get(linha.id, ())) or "sem proteção"
        if linha.id in liberadas:
            out.append(f"{linha.rotulo} — desativada pela queima ({motivo})")
        elif protecoes.get(linha.id):
            out.append(f"{linha.rotulo} — protegida, FICA (pendência): {motivo}")
        else:
            out.append(f"{linha.rotulo} — desativada (não é da queima)")
    return out


async def simular(session: AsyncSession, *, tudo: bool = False) -> queima.Rodada:
    r = await queima.rodar(session, simular=True)
    print("M-549 — queima de estoque: o que a rodada faria agora (NADA é gravado)")
    print(f"Chave VENDAS_QUEIMA_ESTOQUE: {'ligada' if queima.ligada() else 'DESLIGADA'}")
    if r.situacao == queima.ERP_FORA:
        print(f"\nERP sem resposta: a rodada não faria nada. {r.erro}")
        return r
    por_dept = await _linhas_de_hoje(session)
    desligar = r.plano.com(queima.DESLIGAR)
    religar = r.plano.com(queima.RELIGAR)
    na_vendas, fora = [], []
    for t in desligar:
        onde = _onde(t.numero, por_dept)
        texto = f"{t.texto} [{', '.join(t.categorias)}]"
        if onde:
            na_vendas.append(f"{texto} — na Vendas: {', '.join(x.rotulo for x in onde)}")
        else:
            fora.append(texto)
    print(
        f"\nDesligaria {len(desligar)} números: {len(na_vendas)} na tela Vendas e {len(fora)} "
        "fora dela."
    )
    _lista("Desligaria — na tela Vendas", na_vendas, tudo)
    _lista("Desligaria — fora da tela Vendas", fora, tudo)
    _lista("Religaria (voltou estoque)", [t.texto for t in religar], tudo)
    _lista(
        "Linhas que o acerto desativaria depois",
        await _linhas_que_saem(
            session,
            r.produtos,
            {t.numero for t in desligar},
            {t.numero for t in religar},
        ),
        tudo,
    )
    _lista("Não mexe — categorias que divergem", r.plano.divergentes, tudo)
    _lista("Não mexe — Disponível desconhecido", r.plano.desconhecidos, tudo)
    return r


def _argumentos(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="vendas_queima_m549",
        description="M-549: o que a queima de estoque faria agora (só leitura).",
    )
    p.add_argument("--tudo", action="store_true", help="listas inteiras no terminal")
    return p.parse_args(argv)


async def _rodar(args: argparse.Namespace) -> int:
    engine = _engine_so_leitura()
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as session:
            r = await simular(session, tudo=args.tudo)
    finally:
        await engine.dispose()
    return 2 if r.situacao == queima.ERP_FORA else 0


def main(argv: list[str] | None = None) -> int:
    return asyncio.run(_rodar(_argumentos(argv)))


if __name__ == "__main__":
    sys.exit(main())
