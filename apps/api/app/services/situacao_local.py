"""A situação do pedido dona no DaVinci (M-1011, Prévia 177, Fase 1, item 7; migration 0684).

O dono, 17/12/2026: a situação mudada no DaVinci não pode ser desfeita pelo Bling. Nesta fase só a
base: NINGUÉM chama `mudar`, a tabela `pedido_situacao_local` fica vazia e todo pedido segue o
Bling como hoje.

`mudar(session, bling_id, alvo, quem, obs)` grava, juntas, três coisas:
1. a MARCA (`pedido_situacao_local`, uma linha por pedido: upsert);
2. o ESPELHO (`bling_orders.situacao` e as datas de transição, com as regras de
   `espelho_situacao.adiantar_situacao`, mas o erro sobe);
3. a linha do HISTÓRICO de situação com origem DaVinci (`pedido_situacao_historico.
   registrar_troca_local`: na sessão recebida, sem o disjuntor; o `de` é lido ANTES de mexer no
   espelho — o último `para` do histórico ou, sem ele, a situação do espelho).
Tudo na sessão de quem chama, sem commit, dentro de um SAVEPOINT que NÃO engole erro (ele só
desfaz as três e o erro sobe): se uma falhar, nada fica, mesmo que quem chama siga a transação.
Antes, a trava do pedido (`pg_advisory_xact_lock`, a mesma `_TRAVA` do histórico), esperando no
máximo 2 s; ela fica até o fim da transação de quem chama.

Com a marca, a releitura do pedido (`bling_orders.upsert_order`) mantém a situação do DaVinci, sem
linha "Fora do DaVinci"; Cancelado (12) e Verificar Cancelamento (83962) do Bling vencem e apagam a
marca (`apagar`). As peças da devolução (M-834) vencem a marca. A varredura diária compara com a
marca; a rede de segurança pula o pedido com marca.

NÃO chama o BlingClient e nunca é chamada de dentro dele.

CUIDADO para quem for chamar (a fase da troca): depois do `mudar`, NA MESMA TRANSAÇÃO, não chame
`BlingClient.update_order_situacao` nem `upsert_order` de um pedido em 12/83962. Os dois gravam o
histórico numa sessão própria, que esperaria a trava do pedido presa por esta transação, estouraria
o prazo e abriria o disjuntor do histórico (60 s sem linha nenhuma, em todos os pedidos).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import delete, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import BlingOrder
from app.models.pedido_situacao import PedidoSituacaoLocal
from app.services import pedido_situacao_historico as historico
from app.services.espelho_situacao import valores_da_troca

logger = structlog.get_logger()

# Quanto `mudar` espera pela trava do pedido (as sessões curtas do histórico a seguram até ~2 s).
ESPERA_TRAVA = "2s"


@dataclass(frozen=True)
class Troca:
    bling_id: int
    de: int | None
    para: int
    usuario_id: UUID | None
    usuario_nome: str
    observacao: str | None
    # A linha do histórico (False = `de` igual ao alvo: só a marca, sem linha de X para X).
    gravou_historico: bool
    # Fora do quadro de Cadastros › Pedidos transições: o alerta é de quem chama, depois do commit.
    fora_da_tabela: bool


async def _travar(session: AsyncSession, bling_id: int) -> None:
    """A trava do pedido, esperando no máximo ESPERA_TRAVA; o `lock_timeout` de quem chama volta
    a ser o de antes logo depois (a trava fica até o fim da transação)."""
    antes = await session.scalar(text("SELECT current_setting('lock_timeout')"))
    await session.execute(text("SELECT set_config('lock_timeout', :v, true)"), {"v": ESPERA_TRAVA})
    await session.execute(historico._TRAVA, {"k": f"pedido_situacao:{int(bling_id)}"})
    await session.execute(text("SELECT set_config('lock_timeout', :v, true)"), {"v": antes})


async def mudar(
    session: AsyncSession,
    bling_id: int,
    alvo: int,
    quem: str | UUID | None = None,
    obs: str | None = None,
) -> Troca:
    """Muda a situação do pedido `bling_id` para `alvo` SÓ no DaVinci (marca + espelho +
    histórico). `quem` = o nome do robô (str) ou o id da pessoa (UUID); sem ele, vale o de sempre
    do histórico (a marca `quem_fez`, a pessoa do clique e, sem nada, "DaVinci"). Não faz commit.
    Levanta LookupError se o pedido não está no espelho e ValueError com alvo inválido; qualquer
    erro do banco sobe, com as três gravações desfeitas."""
    bling_id = int(bling_id)
    if isinstance(alvo, bool) or not isinstance(alvo, int) or alvo <= 0:
        raise ValueError("situação inválida")
    await _travar(session, bling_id)
    linhas = (
        await session.execute(
            select(
                BlingOrder.situacao,
                BlingOrder.em_andamento_data,
                BlingOrder.aguardando_devolucao_data,
                BlingOrder.numero,
            ).where(BlingOrder.bling_id == bling_id)
        )
    ).all()
    if not linhas:
        raise LookupError("pedido fora do espelho")
    # O "de" ANTES de mexer no espelho (sem histórico, o espelho de agora é o de antes).
    de = await historico.situacao_de_antes(session, bling_id, linhas[0][0])
    robo = quem if isinstance(quem, str) else None
    with historico.quem_fez(usuario_id=quem if isinstance(quem, UUID) else None):
        uid, nome, observacao = await historico.quem_da_troca(session, robo=robo, observacao=obs)
    agora = datetime.now(UTC)
    async with session.begin_nested():
        await session.execute(
            pg_insert(PedidoSituacaoLocal)
            .values(
                bling_id=bling_id,
                situacao=alvo,
                usuario_id=uid,
                usuario_nome=nome,
                quando=agora,
                observacao=observacao,
            )
            .on_conflict_do_update(
                index_elements=[PedidoSituacaoLocal.bling_id],
                set_={
                    "situacao": alvo,
                    "usuario_id": uid,
                    "usuario_nome": nome,
                    "quando": agora,
                    "observacao": observacao,
                },
            )
        )
        await session.execute(
            update(BlingOrder)
            .where(BlingOrder.bling_id == bling_id)
            .values(**valores_da_troca(linhas, alvo, agora))
        )
        gravou = de != alvo
        fora = False
        if gravou:
            fora = await historico.registrar_troca_local(
                session,
                bling_id=bling_id,
                numero=linhas[0][3],
                de=de,
                para=alvo,
                usuario_id=uid,
                usuario_nome=nome,
                observacao=observacao,
            )
    logger.info("situacao_local_mudada", bling_id=bling_id, de=de, para=alvo)
    return Troca(bling_id, de, alvo, uid, nome, observacao, gravou, fora)


async def ler(session: AsyncSession, bling_id: Any) -> dict | None:
    """A marca do pedido (situação, quem, quando, observação) ou None (o pedido segue o Bling)."""
    try:
        chave = int(bling_id)
    except (TypeError, ValueError):
        return None
    m = PedidoSituacaoLocal
    row = (
        await session.execute(
            select(m.situacao, m.usuario_id, m.usuario_nome, m.quando, m.observacao).where(
                m.bling_id == chave
            )
        )
    ).first()
    if row is None:
        return None
    return {
        "situacao": int(row[0]),
        "usuario_id": row[1],
        "usuario_nome": row[2],
        "quando": row[3],
        "observacao": row[4],
    }


async def apagar(session: AsyncSession, bling_id: int) -> None:
    """Tira a marca (o Bling venceu: 12 ou 83962). Na sessão de quem chama (a releitura)."""
    await session.execute(
        delete(PedidoSituacaoLocal).where(PedidoSituacaoLocal.bling_id == int(bling_id))
    )
