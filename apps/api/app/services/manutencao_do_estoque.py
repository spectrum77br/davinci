"""Estoque › Produtos › quadro do estoque › botão "Manutenção" (Eduardo, 16/12/2026: "preciso tirar
uma b007.18 do estoque e colocar na manutenção" / "precisamos dar entrada na manutenção").

A peça sai do Estoque do DaVinci (a mesma Saída do quadro: até o disponível, kit recusado) e entra
em Pedidos › Manutenção SEM pedido. Daí em diante é uma peça da Manutenção como as outras:
Serviço, Valor e o "Finalizar manutenção" (Novo volta ao próprio código; Salvado e Sucata, um z
novo).

A linha é uma peça da parte B (`devolutions.peca_situacao_id` = Manutenção) sem `pedido_bling`,
com a conta "Estoque" e sem condição: nenhum pedido muda de situação, nenhum chamado abre e nada
entra em Reembolsos. Nada vai ao Bling.

A ORDEM: a linha é gravada na transação (ainda sem commit); a Saída vai ao Estoque com a chave da
tela; só com a Saída aceita a linha vale (commit). Recusa = nada gravado. Sem resposta = nada
gravado aqui, e o mesmo envio, repetido, leva a MESMA chave: o Estoque não tira a peça 2 vezes.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx
import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Devolution, Product, User
from app.services import devolucao_pecas
from app.services import manutencao_finalizar as mf
from app.services.pedido_manutencao import SITUACAO_MANUTENCAO

logger = structlog.get_logger()

# A coluna Conta (obrigatória na tabela) da peça sem pedido.
CONTA = "Estoque"
# Cada linha da Manutenção é finalizada inteira: muitas peças juntas são várias linhas.
QUANTIDADE_MAX = 100
OBSERVACAO_MAX = 300
SKU_MAX = 120

MSG_PRODUTO = "Informe o produto."
MSG_QUANTIDADE = f"Quantidade precisa ser um número inteiro de 1 a {QUANTIDADE_MAX}."
MSG_OBSERVACAO = f"O defeito pode ter até {OBSERVACAO_MAX} letras."
MSG_CHAVE_USADA = "Este envio já foi usado para outra peça: feche a janela e abra de novo."
MSG_SEM_RESPOSTA = (
    "Sem resposta do Estoque. Tente de novo sem mudar nada: a peça não sai duas vezes."
)


def do_estoque(d: Devolution) -> bool:
    """A peça veio do Estoque por este botão (não de um pedido)."""
    return (d.peca_chave or "").startswith("estoque:")


def _resposta(d: Devolution) -> dict[str, Any]:
    return {
        "id": str(d.id),
        "sku": d.sku,
        "quantidade": d.quantidade,
        "estado": "ok",
        "texto": f"{d.sku} saiu do estoque e está em Pedidos › Manutenção.",
    }


async def mandar(
    session: AsyncSession,
    user: User,
    *,
    chave: str,
    sku: Any,
    quantidade: Any,
    observacao: Any,
) -> dict[str, Any]:
    codigo = sku.strip() if isinstance(sku, str) else ""
    if not codigo or len(codigo) > SKU_MAX:
        raise mf.RecusaError(422, "produto", MSG_PRODUTO)
    if (
        isinstance(quantidade, bool)
        or not isinstance(quantidade, int)
        or not 1 <= quantidade <= QUANTIDADE_MAX
    ):
        raise mf.RecusaError(422, "quantidade", MSG_QUANTIDADE)
    obs = observacao.strip() if isinstance(observacao, str) else ""
    if len(obs) > OBSERVACAO_MAX:
        raise mf.RecusaError(422, "observacao", MSG_OBSERVACAO)

    marca = f"estoque:{chave}"
    # Dois cliques ou duas abas com a mesma chave: o segundo espera e vê a linha do primeiro.
    await devolucao_pecas._lock(session, marca)
    ja = await session.scalar(select(Devolution).where(Devolution.peca_chave == marca))
    if ja is not None:
        if (ja.sku, ja.quantidade) != (codigo, quantidade):
            raise mf.RecusaError(409, "idempotency_conflito", MSG_CHAVE_USADA)
        return _resposta(ja)

    nome = await session.scalar(
        select(Product.name).where(func.lower(Product.sku) == codigo.lower()).limit(1)
    )
    agora = datetime.now(UTC)
    row = Devolution(
        data=agora,
        conta=CONTA,
        sku=codigo,
        produtos=nome,
        quantidade=quantidade,
        observacao=obs or None,
        peca_situacao_id=SITUACAO_MANUTENCAO,
        peca_chegou=True,
        peca_chave=marca,
        peca_salva_em=agora,
        peca_salva_por=user.id,
    )
    session.add(row)
    await session.flush()
    try:
        async with mf._erp(user) as erp:
            r = await erp.post(
                "/api/erp-local/estoque/saidas",
                headers={"Idempotency-Key": f"manutencao-saida:{chave}"},
                json={
                    "sku": codigo,
                    "quantidade": quantidade,
                    "observacao": f"Manutenção · {obs}" if obs else "Manutenção",
                },
            )
    except httpx.HTTPError as exc:
        logger.warning("manutencao_do_estoque.sem_resposta", sku=codigo, erro=type(exc).__name__)
        raise mf.RecusaError(503, "estoque_fora", MSG_SEM_RESPOSTA) from exc
    if r.status_code >= 500:
        logger.warning("manutencao_do_estoque.erro", sku=codigo, status=r.status_code)
        raise mf.RecusaError(503, "estoque_fora", MSG_SEM_RESPOSTA)
    if r.is_error:
        raise mf.RecusaError(422, "estoque_recusou", mf._recusa_do_erp(r))
    await session.commit()
    logger.info("manutencao_do_estoque.ok", id=str(row.id), sku=codigo, qtd=quantidade)
    return _resposta(row)
