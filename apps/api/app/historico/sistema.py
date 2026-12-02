"""O SISTEMA gravando no Histórico (M-270, 02/12/2026).

O Histórico registra o que PESSOAS mudam (robô não marca a transação, então o gatilho não grava
nada — ver __init__.py). A M-270 pediu que as linhas que a Importação cria sozinha a partir do
Estoque (e os códigos que ela troca) fiquem no Histórico "como sistema": nem escondidas, nem em
nome de quem abriu a tela.

Como: a transação do robô é marcada com o ator `ATOR_SISTEMA` (o uuid zero, que não é de ninguém;
`historico_alteracao.ator_id` não tem chave estrangeira) e um `req_id` próprio. O gatilho de sempre
grava cada linha mudada com o antes e o depois; no fim, `registrar` grava o evento com o nome
"Sistema", sem pessoa (`ator_id` vazio, então não entra no filtro de pessoas da tela) e via
"sistema". Leitura (GET) da pessoa continua sem marcar nada: só o trecho do robô é marcado, e a
marca vale só até o fim da transação (`set_config(..., true)`).
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.historico import nomes
from app.historico.contexto import DESMARCAR_TRANSACAO, MARCAR_TRANSACAO
from app.historico.leitura import congelar

ATOR_SISTEMA = UUID(int=0)
NOME_SISTEMA = "Sistema"
VIA_SISTEMA = "sistema"


async def marcar(session: AsyncSession, req_id: UUID) -> None:
    """Daqui até o fim da transação, o gatilho grava as mudanças como do sistema (`req_id`)."""
    await session.execute(MARCAR_TRANSACAO, {"ator": str(ATOR_SISTEMA), "req": str(req_id)})


async def desmarcar(session: AsyncSession) -> None:
    """Tira a marca (o resto da transação não vai para o Histórico em nome de ninguém)."""
    await session.execute(DESMARCAR_TRANSACAO)


async def registrar(
    session: AsyncSession, req_id: UUID, *, metodo: str, rota: str, acao: str
) -> int:
    """Grava o evento do sistema com as alterações que o gatilho guardou para `req_id` (na mesma
    transação; quem chama faz o commit). Sem alteração, nada é gravado. Devolve quantas."""
    from app.models import HistoricoAlteracao, HistoricoEvento

    n = (
        await session.execute(
            select(func.count())
            .select_from(HistoricoAlteracao)
            .where(HistoricoAlteracao.req_id == req_id)
        )
    ).scalar_one()
    if not n:
        return 0
    itens = await congelar(session, req_id)
    session.add(
        HistoricoEvento(
            req_id=req_id,
            ator_id=None,
            ator_nome=NOME_SISTEMA,
            via=VIA_SISTEMA,
            metodo=metodo,
            rota=rota,
            caminho=rota,
            tela=nomes.tela_da_api(rota),
            acao=acao,
            status=200,
            n_alteracoes=int(n),
            itens_texto=itens or None,
        )
    )
    await session.flush()
    return int(n)
