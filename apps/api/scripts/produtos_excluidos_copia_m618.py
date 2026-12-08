"""M-618 — limpeza única: o produto excluído no cadastro do ERP fica "E" na cópia products.
SIMULA por padrão (07/12/2026).

Pedido do dono (Prévia 113): "Não pode acontecer de apagar um produto na tabela de produto e eles
continuarem ativos em outras tabelas, pois as tabelas são reflexo da tabela de produto." Daqui em
diante quem marca é a parte da M-617 (services/produto_excluido_copia.marcar_na_copia, atrás da
chave `copia_marca_excluido_do_erp`); este roteiro acerta UMA vez os que já estão excluídos:
todos os códigos marcados "deleted" no cadastro do ERP (Estoque › Produtos) que não estão "E" na
cópia passam para "E". Nada é apagado.

O "deleted" é a leitura da Compras (M-615): o CSV de produtos do ERP pela rede interna
(GET /api/erp-local/products.csv, settings.erp_interno_url) ou --produtos-csv, com a regra
`importacao_estoque.excluidos_do_erp` (código com a tag, sem diferenciar maiúscula).

SIMULAR (o padrão): conexão com default_transaction_read_only=on (o banco recusa qualquer escrita).
Mostra quantos códigos estão "deleted", quantos já são "E", quantos nem têm linha na cópia e as
linhas que passariam para "E" (por situação), com o efeito nas lojas: "E" publica 0 em todos os
anúncios do produto (estoque_familia.saldo_publicavel). Anúncio vivo = vínculo fora do Bling, não
encerrado (morto_desde vazio), de conta não arquivada. "Vão a 0" = os que hoje mostram mais que 0
(o número do envio: o do produto, o total da família quando a soma vale para ele, limitado pelo
estoque virtual do vínculo); "último número na loja" = o último que o DaVinci sabe em cada anúncio
vivo. E, com o estoque somado por família, quantas unidades deixam de somar nos anúncios dos
outros lotes.

GRAVAR (--gravar): numa transação, "E" só nas linhas que ainda não são "E" (rodar de novo não muda
nada), com o Histórico como do sistema (tela Produtos); depois põe na fila o envio do estoque (0)
dos produtos marcados que têm anúncio vivo — sem isso, as lojas só recebem o 0 na próxima
sincronização (--sem-envio). Grava com a chave desligada também: é a decisão de quem roda.
A trava que impede a leitura diária e a sincronização de trazer o "E" de volta já vale sempre.

07/12/2026 (M-618, revisão): com a chave LIGADA, a rede de segurança (cron de 1 h no worker
default) faz esta mesma limpeza sozinha — ligar a chave já marca, na 1ª volta, tudo o que esta
simulação mostra. Os excluídos DEPOIS de um --gravar e ANTES de ligar a chave a rede pega quando a
chave for ligada (com a chave desligada, ninguém marca).

Uso (contêiner avulso da API, que aguenta publicação):
    cd /opt/davinci && docker compose -f docker-compose.yml -f docker-compose.prod.yml \\
      run --rm --no-deps -T api python -m scripts.produtos_excluidos_copia_m618
  --simular             só mostra (o padrão)
  --gravar              grava o "E" e põe o envio do 0 na fila
  --sem-envio           com --gravar: não põe o envio na fila (as lojas recebem na sincronização)
  --produtos-csv ARQ    o CSV de produtos do ERP (sem ele, pede ao serviço erp)
  --tudo                a lista inteira no terminal (sem ele, as primeiras)
"""

# ruff: noqa: T201 — a saída é o terminal.

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Callable
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.db as _db
from app.config import get_settings
from app.services import importacao_estoque as est
from app.services import produto_excluido_copia as copia
from app.services.pricing import linhas_do_cadastro_leitura as leitura

MOSTRAR = 40  # linhas da lista no terminal (sem --tudo)


def _engine_so_leitura():
    """A conexão da SIMULAÇÃO: o banco recusa qualquer escrita (default_transaction_read_only).
    O search_path é o schema do DaVinci (o tipo do enum `integration_platform` da consulta dos
    anúncios é procurado por ele)."""
    s = get_settings()
    return create_async_engine(
        s.database_url,
        pool_size=1,
        max_overflow=0,
        connect_args={
            "server_settings": {
                "application_name": f"{s.app_name}-m618-simular",
                "default_transaction_read_only": "on",
                "search_path": f"{s.database_schema},public",
            }
        },
    )


def relatorio(plano: copia.Plano, *, gravar: bool, tudo: bool = False) -> list[str]:
    """O que a limpeza faz (ou faria), em linhas para o terminal."""
    ligada = get_settings().copia_marca_excluido_do_erp
    out = [
        "Limpeza única da M-618: produto excluído no cadastro do ERP fica Excluído (E) na cópia",
        "GRAVANDO" if gravar else "SIMULAÇÃO, nada é gravado (para gravar: --gravar)",
        "Chave copia_marca_excluido_do_erp (a marcação logo depois de cada exclusão): "
        + (
            "ligada (a rede de segurança de 1 h também marca o que faltar)"
            if ligada
            else "desligada (só simula e escreve no log; ligada, a rede de segurança de 1 h"
            " faz esta mesma limpeza sozinha)"
        ),
        "",
        f'Códigos "deleted" no cadastro do ERP: {len(plano.excluidos)}',
        f'  já "E" na cópia: {len(plano.ja_e)}',
        f"  sem linha na cópia: {len(plano.sem_copia)}",
        f'  passam para "E": {len(plano.marcar)} linhas'
        + (
            " (" + ", ".join(f"{s}: {n}" for s, n in plano.por_situacao().items()) + ")"
            if plano.marcar
            else ""
        ),
        "",
        "Efeito nas lojas (E publica 0 em todos os anúncios do produto):",
        f"  anúncios vivos desses produtos: {plano.anuncios}",
        f"  mostram hoje mais que 0 e vão a 0: {plano.anuncios_a_zero} anúncios,"
        f" {plano.unidades_a_zero} unidades",
        f"  último número que o DaVinci sabe nesses anúncios, somado: {plano.ultimo_na_loja}",
        f"  estoque somado por família: {plano.familia_unidades} unidades deixam de somar em"
        f" {plano.familia_anuncios} anúncios de outros lotes",
    ]
    if plano.marcar:
        out += ["", "Código; situação hoje; estoque; anúncios vivos; vão a 0; unidades"]
        linhas = sorted(plano.marcar, key=lambda ln: (-ln.unidades, -ln.anuncios, ln.sku.lower()))
        for ln in linhas if tudo else linhas[:MOSTRAR]:
            out.append(
                f"  {ln.sku}; {ln.situacao or 'vazia'}; {ln.estoque}; {ln.anuncios};"
                f" {ln.a_zero}; {ln.unidades}"
            )
        if not tudo and len(linhas) > MOSTRAR:
            out.append(f"  … e mais {len(linhas) - MOSTRAR} (--tudo mostra todas)")
    return out


async def rodar(
    session: AsyncSession,
    cadastro: list,
    *,
    gravar: bool,
    enviar: bool = True,
    tudo: bool = False,
    saida: Callable[[str], object] = print,
) -> tuple[copia.Plano, list[tuple]]:
    """Planeja (e com `gravar`, grava) a limpeza sobre o `cadastro` do ERP. Devolve o plano e
    (id, dono, código) dos que mudaram agora."""
    excluidos = est.excluidos_do_erp(cadastro, (), ())[0]
    plano = await copia.planejar(session, sorted(excluidos), excluidos)
    for linha in relatorio(plano, gravar=gravar, tudo=tudo):
        saida(linha)
    feitos: list[tuple] = []
    if gravar and plano.marcar:
        feitos = await copia.aplicar(session, plano, enviar=enviar)
        saida("")
        saida(
            f'Gravado: {len(feitos)} linhas passaram para "E"'
            + ("" if enviar else " (sem envio: as lojas recebem o 0 na próxima sincronização)")
        )
    elif not gravar:
        saida("")
        saida("SIMULAÇÃO — nada foi gravado. Para gravar: --gravar")
    return plano, feitos


def _argumentos(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="python -m scripts.produtos_excluidos_copia_m618",
        description='M-618: produto excluído no cadastro do ERP fica "E" na cópia (limpeza única)',
    )
    modo = p.add_mutually_exclusive_group()
    modo.add_argument("--simular", action="store_true", help="só mostra (o padrão)")
    modo.add_argument(
        "--gravar", action="store_true", help='grava o "E" e põe o envio do 0 na fila'
    )
    p.add_argument("--sem-envio", action="store_true", help="com --gravar: sem o envio na fila")
    p.add_argument("--produtos-csv", help="o CSV de produtos do ERP (sem ele, pede ao serviço erp)")
    p.add_argument("--tudo", action="store_true", help="a lista inteira no terminal")
    return p.parse_args(argv)


async def _cadastro(args: argparse.Namespace) -> list:
    if args.produtos_csv:
        texto = Path(args.produtos_csv).read_bytes().decode("utf-8-sig")
    else:
        texto = await leitura.buscar_produtos_do_erp()
    return leitura.ler_produtos_csv(texto)


async def _rodar(args: argparse.Namespace) -> int:
    try:
        cadastro = await _cadastro(args)
    except leitura.CadastroErpError as e:
        print(str(e), file=sys.stderr)
        return 2
    if args.gravar:
        async with _db.SessionLocal() as session:
            await rodar(session, cadastro, gravar=True, enviar=not args.sem_envio, tudo=args.tudo)
        return 0
    engine = _engine_so_leitura()
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as session:
            await rodar(session, cadastro, gravar=False, tudo=args.tudo)
    finally:
        await engine.dispose()
    return 0


def main(argv: list[str] | None = None) -> int:
    return asyncio.run(_rodar(_argumentos(argv)))


if __name__ == "__main__":
    sys.exit(main())
