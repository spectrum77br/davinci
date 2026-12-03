"""M-306 (02/12/2026): a consulta do robô da nota do Mercado Livre — SÓ LEITURA.

A nota do ML sai por um robô do Eduardo, FORA da fila do DaVinci (nf_auto_enfileirar, trava do
ML; cep_loja.nf_automatica_segura). O bloqueio da falta de DUIMP ou de NCM (M-301/M-302) só segura
o que passa pela fila — então o robô pergunta aqui, antes de emitir, quais dos pedidos que vai
emitir estão bloqueados, e pula esses (sem mudar a situação nem escrever no pedido; o robô em si
não é deste repositório).

QUEM PERGUNTA: POST /api/nf-bloqueio-robo/consultar (routers/nf_bloqueio_robo), com o token
próprio do robô (NF_BLOQUEIO_ROBO_TOKEN, nasce vazio = a rota recusa). Até 50 números por vez.

O QUE RESPONDE, por número recebido (na ordem em que veio, repetido se veio repetido):
  numero     o que veio (como veio);
  achado     algum pedido do DaVinci tem esse número (bling_orders.numero, o 311870) ou esse
             número do marketplace (bling_orders.numeroloja, o 2000019939025126);
  bloqueado  a regra única da M-301 (`nf_falta_duimp_ncm.avaliar`, sem sino) segura AGORA algum
             desses pedidos — Em aberto (6), sem nota, sem etiqueta, fora da fila e com falta numa
             chave em "ativo". Dois pedidos no mesmo número: true se um deles estiver;
  texto      o texto curto da regra ("Falta o NCM: dg1021.pi"); null quando não bloqueado.

FALSE SEMPRE QUE A REGRA NÃO SEGURA: chave em "desligado" (como nasce) ou em "observar" (essa só
mostra no Painel), o mínimo de produtos da M-301 (e o da DUIMP, M-308, quando estiver em
`avaliar`), pedido não achado, erro ao ler a regra. Com as duas chaves fora de "ativo" a regra
NEM é consultada: só a busca dos números (uma consulta).

Não grava nada (quem chama abre a transação somente-leitura), não manda nada ao sino e não devolve
dado de cliente — só o número que veio, os dois booleanos e o texto do produto.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

import structlog
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import BlingOrder
from app.services import nf_falta_duimp_ncm as regra

logger = structlog.get_logger()

MAX_PEDIDOS = 50
MAX_TAMANHO_NUMERO = 64


def modos_que_seguram(modos: regra.Modos) -> regra.Modos:
    """Só a chave em "ativo" conta; "observar" (só mostra no Painel) e "desligado" valem
    desligado — a regra nem lê a falta dessa chave."""
    return regra.Modos(
        duimp=regra.ATIVO if modos.duimp == regra.ATIVO else regra.DESLIGADO,
        ncm=regra.ATIVO if modos.ncm == regra.ATIVO else regra.DESLIGADO,
    )


def _limpo(numero: object) -> str:
    return str(numero if numero is not None else "").strip()


async def numeros_do_davinci(
    session: AsyncSession, recebidos: Iterable[str]
) -> dict[str, set[str]]:
    """Número recebido (já limpo) → os números dos pedidos do DaVinci (`bling_orders.numero`)
    que têm esse número OU esse número do marketplace (`numeroloja`). Uma consulta (os dois
    campos têm índice); o pedido excluído não conta. Recebido sem pedido: conjunto vazio."""
    lista = sorted({r for r in recebidos if r})
    out: dict[str, set[str]] = {r: set() for r in lista}
    if not lista:
        return out
    rows = (
        await session.execute(
            select(BlingOrder.numero, BlingOrder.numeroloja)
            .where(
                or_(BlingOrder.numero.in_(lista), BlingOrder.numeroloja.in_(lista)),
                BlingOrder.numero.is_not(None),
                BlingOrder.situacao.is_distinct_from("excluido"),
            )
            .distinct()
        )
    ).all()
    for numero, numeroloja in rows:
        for chave in (numero, numeroloja):
            if chave in out:
                out[chave].add(numero)
    return out


async def consultar(session: AsyncSession, recebidos: Sequence[object]) -> list[dict[str, Any]]:
    """A resposta do robô, um item por número recebido (na ordem em que veio):
    {numero, achado, bloqueado, texto}. Ver o cabeçalho do módulo."""
    limpos = [_limpo(r) for r in recebidos]
    achados = await numeros_do_davinci(session, limpos)
    modos = modos_que_seguram(regra.modos_em_vigor())
    bloqueios: dict[str, regra.Bloqueio] = {}
    falhou = False
    if not modos.desligadas:
        todos = sorted({n for ns in achados.values() for n in ns})
        if todos:
            # Sem sino (`avisar=False`): esta leitura não grava nada. Erro ao ler a regra:
            # `falhou`, nenhum bloqueio — ninguém é segurado.
            av = await regra.avaliar(session, todos, modos=modos, avisar=False)
            falhou = av.falhou
            bloqueios = {n: b for n, b in av.bloqueios.items() if b.modo == regra.ATIVO}
    out: list[dict[str, Any]] = []
    for original, limpo in zip(recebidos, limpos, strict=True):
        nums = achados.get(limpo, set())
        faltas = [f for n in sorted(nums) if (b := bloqueios.get(n)) for f in b.faltas]
        textos = regra.textos(faltas) if faltas else None
        out.append(
            {
                "numero": original if isinstance(original, str) else limpo,
                "achado": bool(nums),
                "bloqueado": textos is not None,
                "texto": textos.curto if textos else None,
            }
        )
    logger.info(
        "nf_bloqueio_robo_consulta",
        recebidos=len(out),
        achados=sum(1 for x in out if x["achado"]),
        bloqueados=sum(1 for x in out if x["bloqueado"]),
        modos=modos.como_dict(),
        regra_falhou=falhou,
    )
    return out
