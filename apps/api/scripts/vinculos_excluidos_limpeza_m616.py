"""M-616 — limpeza única: os anúncios vinculados a produto excluído no cadastro do ERP perdem o
vínculo. SIMULA por padrão (08/12/2026).

Pedido do dono (Prévia 113, 07/12): "Se o produto for excluído e ele estiver atrelado a um anúncio,
você tira o vínculo do anúncio porque o produto não existe mais." Daqui em diante quem desfaz é o
servidor, logo depois de cada exclusão (services/produtos_excluidos.vinculos); este roteiro acerta
UMA vez os que já estavam excluídos (130 anúncios de 32 produtos em 07/12), pela MESMA função
(services/vinculo_manual.desfazer_por_produtos):

  - o anúncio com estoque na loja (ou último enviado) acima de 0 recebe 0 antes;
  - o vínculo é apagado e a chave fica marcada (vinculo_desfeito), para o automático não religar;
  - o anúncio cujo SKU na loja é o código de OUTRO produto ativo vai para esse produto;
  - se a loja recusar o 0, o vínculo fica e a linha sai como "falhou", com o motivo.

O "deleted" é a leitura da M-615/M-618: o CSV de produtos do ERP pela rede interna.

SIMULAR (o padrão): conexão com default_transaction_read_only=on (o banco recusa qualquer escrita)
e nenhuma chamada às lojas. Lista cada anúncio: plataforma, conta, anúncio, variação, SKU na loja,
código do produto, situação na loja, manual ou automático, estoque e a ação prevista.

GRAVAR (--gravar): envia o 0 às lojas (de verdade) e desfaz os vínculos. Rodar de novo só acha o
que tiver falhado. Depois de gravar, ligar a rede de segurança (VINCULOS_REDE_PRODUTO_EXCLUIDO).

Uso (contêiner avulso da API):
    cd /opt/davinci && docker compose -f docker-compose.yml -f docker-compose.prod.yml \\
      run --rm --no-deps -T api python -m scripts.vinculos_excluidos_limpeza_m616
  --simular    só mostra (o padrão)
  --gravar     envia o 0 e desfaz os vínculos
  --tudo       a lista inteira no terminal (sem ele, as 60 primeiras linhas)
"""

# ruff: noqa: T201 — a saída é o terminal.

from __future__ import annotations

import argparse
import asyncio
from collections import Counter

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.db as _db
from app.config import get_settings
from app.services import produto_excluido_copia, vinculo_manual

_ACOES = {
    vinculo_manual.ACAO_P_ZERAR: "recebe 0 e perde o vínculo",
    vinculo_manual.ACAO_P_DESFAZER: "perde o vínculo",
    vinculo_manual.ACAO_P_REVINCULAR: "vai para o produto",
}


def _engine_so_leitura():
    s = get_settings()
    return create_async_engine(
        s.database_url,
        connect_args={
            "server_settings": {
                "search_path": f"{s.database_schema},public",
                "default_transaction_read_only": "on",
            }
        },
    )


def _mostrar(r: dict, tudo: bool) -> None:
    linhas = r.get("anuncios") or []
    produtos = {a["codigo_produto"].lower() for a in linhas}
    print(f"situação: {r['situacao']}")
    print(f"anúncios vinculados a produto excluído: {len(linhas)} ({len(produtos)} produtos)")
    print(f"com estoque (recebem 0 antes): {r.get('com_estoque', 0)}")
    por_acao = Counter(a["acao"] for a in linhas)
    for acao, n in sorted(por_acao.items()):
        print(f"  {_ACOES.get(acao, acao)}: {n}")
    por_conta = Counter((a["plataforma"], a["conta"] or "—") for a in linhas)
    for (plataforma, conta), n in sorted(por_conta.items()):
        print(f"  {plataforma} · {conta}: {n}")
    if not r.get("simular"):
        print(
            f"desfeitos: {r['desfeitos']} · receberam 0: {r['zerados']} · "
            f"foram para outro produto: {r['revinculados']} · falharam: {r['falharam']}"
        )
        if r.get("ignorados"):
            print(f"ignorados (não estão excluídos no cadastro): {len(r['ignorados'])}")
    cabecalho = (
        "plataforma | conta | anúncio | variação | SKU na loja | código do produto | "
        "situação na loja | origem | estoque | ação | resultado"
    )
    print(cabecalho)
    for a in linhas if tudo else linhas[:60]:
        acao = _ACOES.get(a["acao"], a["acao"])
        if a.get("vai_para"):
            acao = f"{acao} {a['vai_para']}"
        resultado = a["resultado"] + (f" ({a['motivo']})" if a.get("motivo") else "")
        print(
            " | ".join(
                str(x if x not in (None, "") else "—")
                for x in (
                    a["plataforma"],
                    a["conta"],
                    a["anuncio"],
                    a["variacao"],
                    a["sku_loja"],
                    a["codigo_produto"],
                    a["situacao_loja"],
                    a["origem"],
                    a["estoque"],
                    acao,
                    resultado,
                )
            )
        )
    if not tudo and len(linhas) > 60:
        print(f"… mais {len(linhas) - 60} linhas (--tudo mostra todas)")


async def _rodar(args: argparse.Namespace) -> int:
    excluidos = await produto_excluido_copia.excluidos_no_cadastro(idade_maxima=0)
    if excluidos is None:
        print("O cadastro do ERP não respondeu: nada foi lido nem mudado.")
        return 2
    print(f"códigos excluídos no cadastro do ERP: {len(excluidos)}")
    if args.gravar:
        async with _db.session_scope() as session:
            codigos = await vinculo_manual.codigos_excluidos_com_vinculo(session, excluidos)
            r = await vinculo_manual.desfazer_por_produtos(
                session, codigos, simular=False, excluidos=excluidos
            )
        _mostrar(r, args.tudo)
        return 1 if r.get("falharam") else 0
    engine = _engine_so_leitura()
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as session:
            codigos = await vinculo_manual.codigos_excluidos_com_vinculo(session, excluidos)
            r = await vinculo_manual.desfazer_por_produtos(
                session, codigos, simular=True, excluidos=excluidos
            )
    finally:
        await engine.dispose()
    _mostrar(r, args.tudo)
    print("SIMULAÇÃO: nada foi enviado às lojas nem gravado (--gravar grava).")
    return 0


def _argumentos(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="M-616: limpeza única dos vínculos de excluídos.")
    modo = p.add_mutually_exclusive_group()
    modo.add_argument("--simular", action="store_true", help="só mostra (o padrão)")
    modo.add_argument("--gravar", action="store_true", help="envia o 0 e desfaz os vínculos")
    p.add_argument("--tudo", action="store_true", help="a lista inteira no terminal")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    return asyncio.run(_rodar(_argumentos(argv)))


if __name__ == "__main__":
    raise SystemExit(main())
