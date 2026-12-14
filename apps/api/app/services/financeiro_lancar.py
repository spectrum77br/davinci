"""M-865 (Prévia 153, parte D, 14/12/2026): lançar UMA conta a pagar a partir de outra tabela.

O pedaço comum das telas com o botão Financeiro (Pedidos › Manutenção, M-865; Pedidos ›
Devolução, M-867): a chave da tela (um envio = uma conta), a conta em Financeiro › Contas › Pagar e
as frases de recusa no formato que a tela do ERP lê (`message`; a `financeiro_contas.recusa` manda
`mensagem`).

Quem chama fecha a transação, e a ordem das travas é a MESMA nas duas rotas (em ordens diferentes
uma travaria a outra):
  1) `conta_da_chave` (a chave da tela); 2) o pedido de cada linha (`devolucao_pecas._lock`), os
  números de A a Z; 3) as linhas, FOR UPDATE na ordem do id; 4) conferir; 5) `criar_conta_pagar`;
  6) ligar as linhas à conta; 7) um commit só. Recusa = rollback: nada gravado.

A chave fica na própria conta (`lancar_chave`, única) com a impressão do corpo
(`lancar_assinatura`): a repetição do MESMO envio devolve a mesma conta, mesmo que alguém já tenha
mudado o Valor dela em Financeiro › Contas. Conta excluída lá = a chave fica livre de novo.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.financeiro_contas import FinanceiroConta
from app.services import financeiro_contas

BRASILIA = ZoneInfo("America/Sao_Paulo")
CENTAVO = Decimal("0.01")
OBSERVACAO_MAX = 2000  # a da janela de Financeiro › Contas
MSG_CHAVE = "Chave da tela ausente."
MSG_CONFLITO = "Este envio já foi usado para outro lançamento. Feche a janela e abra de novo."
MSG_TOTAL = "O total mudou enquanto a janela estava aberta. Confira o novo total e lance de novo."
MSG_VENCIMENTO = "Confira o vencimento: o ano não parece certo."


def recusa(code: str, message: str, status: int = 409) -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message})


def hoje() -> date:
    return datetime.now(BRASILIA).date()


def chave_da_tela(idempotency_key: str | None) -> str:
    """O cabeçalho Idempotency-Key (8 a 100 letras), como nas alterações do pedido."""
    chave = (idempotency_key or "").strip()
    if not 8 <= len(chave) <= 100:
        raise recusa("idempotency_key", MSG_CHAVE, 422)
    return chave


def assinatura(tabela: str, corpo: Any) -> str:
    """A impressão do envio: a mesma tabela e o mesmo corpo dão o mesmo texto."""
    texto = json.dumps([tabela, corpo], sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(texto.encode()).hexdigest()


async def conta_da_chave(
    session: AsyncSession, chave: str, assinatura: str
) -> FinanceiroConta | None:
    """A conta que este mesmo envio já lançou (None = é a primeira vez). Trava a chave até o fim da
    transação: o 2º clique espera o 1º terminar e recebe a conta dele."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"financeiro_lancar:{chave}"}
    )
    conta = (
        await session.execute(select(FinanceiroConta).where(FinanceiroConta.lancar_chave == chave))
    ).scalar_one_or_none()
    if conta is not None and conta.lancar_assinatura != assinatura:
        raise recusa("idempotency_conflito", MSG_CONFLITO)
    return conta


def observacao(prefixo: str, pedidos: list[str]) -> str:
    """"Manutenção · 3 peças · pedidos A, B, C" (o `prefixo` já com a contagem): cada pedido uma
    vez, na ordem da tela. O que passa do limite da Observação vira "e mais N": a conta continua
    editável em Financeiro › Contas, que não aceita texto maior."""
    nomes = list(dict.fromkeys(p for p in (x.strip() for x in pedidos) if p))
    if not nomes:
        return prefixo[:OBSERVACAO_MAX]
    comeco = f"{prefixo} · {'pedido' if len(nomes) == 1 else 'pedidos'} "
    for n in range(len(nomes), 0, -1):
        fim = f" e mais {len(nomes) - n}" if n < len(nomes) else ""
        texto = comeco + ", ".join(nomes[:n]) + fim
        if len(texto) <= OBSERVACAO_MAX:
            return texto
    return prefixo[:OBSERVACAO_MAX]


def conferir_total(visto: Decimal | None, total: Decimal) -> None:
    """O total que a pessoa viu na janela é o que vai ser lançado? A regra ou as linhas podem ter
    mudado enquanto ela estava aberta: ninguém lança um valor que não viu."""
    if visto is not None and Decimal(visto) != total:
        raise recusa("total_mudou", MSG_TOTAL)


async def criar_conta_pagar(
    session: AsyncSession,
    *,
    agente_id: UUID,
    vencimento: date,
    valor: Decimal,
    observacao: str,
    origem: str,
    centro_custo_id: UUID | None = None,
    user_id: UUID,
    chave: str,
    assinatura: str,
) -> FinanceiroConta:
    """UMA conta em Financeiro › Contas › Pagar, com a emissão de hoje (Brasília) e uma parcela só.
    O valor pode ser zero ou negativo. Flush sem commit: quem chama liga as linhas e fecha."""
    if not 2000 <= vencimento.year <= 2100:
        raise recusa("vencimento", MSG_VENCIMENTO, 422)
    try:
        await financeiro_contas.conferir_agente(session, "pagar", agente_id)
        await financeiro_contas.conferir_centro(session, centro_custo_id)
    except HTTPException as e:
        detalhe = e.detail if isinstance(e.detail, dict) else {}
        raise recusa(
            str(detalhe.get("code") or "cadastro_invalido"),
            str(detalhe.get("mensagem") or "Confira o fornecedor."),
            e.status_code,
        ) from e
    conta = FinanceiroConta(
        tipo="pagar",
        agente_id=agente_id,
        centro_custo_id=centro_custo_id,
        observacao=observacao[:OBSERVACAO_MAX],
        emissao=hoje(),
        vencimento=vencimento,
        valor=valor.quantize(CENTAVO),
        origem=origem,
        created_by=user_id,
        lancar_chave=chave,
        lancar_assinatura=assinatura,
    )
    session.add(conta)
    await session.flush()
    return conta
