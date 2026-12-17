"""A nota do pedido no DaVinci (M-1012, Prévia 177, Fase 1, item 8; migration 0685).

No lugar das Observações do Bling (que continuam lá, como reserva): uma linha por registro em
`pedido_nota_linha`, pelo número da PLATAFORMA (`numeroloja`), com a conta ao lado quando a loja é
conta ligada ao DaVinci. A regra é a de `logistica_bling.compose_observacoes`: "dd/mm - texto", a
mais nova em cima, e a mesma linha do mesmo dia não entra duas vezes seguidas.

- `adicionar(...)`: grava uma linha (na sessão de quem chama, sem commit). NINGUÉM chama nesta
  fase: a nota fica vazia.
- `linhas(...)` / `texto(...)`: a nota do pedido, para o painel do Atendimento
  (`atendimento/painel`) e a ficha da Pedidos (GET /api/pedidos-venda/{numero}/nota).

Leitura pelo número da plataforma; a conta só filtra quando os DOIS lados têm conta (a linha
gravada sem conta vale para qualquer leitura daquele número, e a leitura sem conta vê todas).
Nunca cria número de pedido.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.pedido_nota import NUMEROLOJA_MAX, ORIGENS_NOTA, TEXTO_MAX, PedidoNotaLinha

BRASILIA = ZoneInfo("America/Sao_Paulo")
# Teto de linhas lidas de uma vez (um pedido tem poucas; o teto só protege a tela).
LINHAS_MAX = 200
# Uma gravação por vez por pedido (a regra "não repete a mais nova" lê e grava): trava de
# transação, solta no commit de quem chama.
_TRAVA = text("SELECT pg_advisory_xact_lock(hashtext(:k))")


def _numero(numeroloja: Any) -> str | None:
    n = str(numeroloja if numeroloja is not None else "").strip()
    return n if 0 < len(n) <= NUMEROLOJA_MAX else None


def _conta(integration_id: Any) -> UUID | None:
    if integration_id is None or isinstance(integration_id, UUID):
        return integration_id
    try:
        return UUID(str(integration_id))
    except ValueError:
        return None


def linha_de(data: date, texto: str) -> str:
    """"dd/mm - texto" (o formato de `compose_observacoes`)."""
    return f"{data:%d/%m} - {texto}"


async def _lidas(session: AsyncSession, numero: str, conta: UUID | None, limite: int):
    m = PedidoNotaLinha
    q = select(m.data, m.texto).where(m.numeroloja == numero)
    if conta is not None:
        q = q.where(or_(m.integration_id.is_(None), m.integration_id == conta))
    return (await session.execute(q.order_by(m.id.desc()).limit(limite))).all()


async def linhas(
    session: AsyncSession, numeroloja: Any, integration_id: Any = None
) -> list[str]:
    """As linhas da nota ("dd/mm - texto"), da mais nova para a mais velha. [] = nota vazia."""
    numero = _numero(numeroloja)
    if numero is None:
        return []
    return [
        linha_de(d, t)
        for d, t in await _lidas(session, numero, _conta(integration_id), LINHAS_MAX)
    ]


async def texto(
    session: AsyncSession, numeroloja: Any, integration_id: Any = None
) -> str | None:
    """A nota inteira, uma linha por registro, a mais nova em cima; None = vazia."""
    return "\n".join(await linhas(session, numeroloja, integration_id)) or None


async def adicionar(
    session: AsyncSession,
    numeroloja: Any,
    mensagem: str,
    origem: str,
    integration_id: Any = None,
    user: Any = None,
    hoje: date | None = None,
) -> bool:
    """Grava a linha "dd/mm - mensagem" no topo da nota do pedido. Não grava (False) quando a
    mesma linha do mesmo dia já é a mais nova (`compose_observacoes`). Na sessão de quem chama,
    sem commit. `user` = quem escreveu (o User ou o id; None = robô). ValueError com número,
    mensagem ou origem inválidos. NINGUÉM chama nesta fase."""
    numero = _numero(numeroloja)
    if numero is None:
        raise ValueError("número da plataforma inválido")
    mensagem = (mensagem or "").strip()
    if not mensagem or len(mensagem) > TEXTO_MAX:
        raise ValueError("mensagem inválida")
    if origem not in ORIGENS_NOTA:
        raise ValueError("origem inválida")
    conta = _conta(integration_id)
    hoje = hoje or datetime.now(BRASILIA).date()
    await session.execute(_TRAVA, {"k": f"pedido_nota:{numero}"})
    mais_nova = await _lidas(session, numero, conta, 1)
    if mais_nova and (mais_nova[0][0], mais_nova[0][1].strip()) == (hoje, mensagem):
        return False
    criado_por = getattr(user, "id", user)
    session.add(
        PedidoNotaLinha(
            numeroloja=numero,
            integration_id=conta,
            data=hoje,
            texto=mensagem,
            origem=origem,
            criado_por=criado_por if isinstance(criado_por, UUID) else None,
        )
    )
    await session.flush()
    return True
