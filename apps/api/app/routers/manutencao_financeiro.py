"""M-865 (Prévia 153, parte D, 14/12/2026): o botão Financeiro da Pedidos › Manutenção.

- POST /api/pedidos-venda/manutencao/financeiro/previa  {ids}
    → {"linhas": [{id, pedido, descricao, tecnico, entrada, finalizado, dias, situacao, valor}],
       "total", "centro_custo", "regra"}. Não grava.
- POST /api/pedidos-venda/manutencao/financeiro  {ids, agente_id, vencimento, total?}, com a
    Idempotency-Key → 201 {"conta_id", "lancado_em", "total", "linhas"}: UMA conta em Financeiro ›
    Contas › Pagar com o total (pode ser negativo). A mesma chave devolve a mesma conta. `total` = o
    que a pessoa viu.

Só administrador (403 admin_only). Recusas com `message`, nada gravado: 404 peca_nao_encontrada;
409 ja_lancada, nao_finalizada, fora_da_manutencao, total_mudou, idempotency_conflito; 422
sem_peca, agente_invalido, vencimento, idempotency_key. A regra (GET/PUT) é a rota comum
/api/financeiro/regras/manutencao. O cálculo e as travas: services/manutencao_financeiro.

M-1107 (Financeiro passo 3, 18/12/2026): a conta sai pela porta única (financeiro_lancar
.criar_conta) com a empresa e a categoria da Regra de lançamento e o centro de custo das peças."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, Header, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_admin
from app.models import Devolution, User
from app.models.financeiro_contas import FinanceiroConta
from app.routers.pedido_manutencao import _pedidos
from app.services import financeiro_juncoes, financeiro_regras, pedido_manutencao
from app.services import financeiro_lancar as lancar
from app.services import manutencao_financeiro as svc

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/pedidos-venda/manutencao/financeiro", tags=["pedidos"])
Sessao = Annotated[AsyncSession, Depends(get_session)]
Admin = Annotated[User, Depends(require_admin)]
PECAS_MAX = 1000


class PecasIn(BaseModel):
    ids: list[UUID] = Field(max_length=PECAS_MAX)


class LancarIn(PecasIn):
    agente_id: UUID
    vencimento: date
    # O total que a janela mostrou (confere com o de agora; ver financeiro_lancar.conferir_total).
    total: Decimal | None = None


def _iso(v: datetime) -> str:
    return v.isoformat()


async def _numeros(session: AsyncSession, pecas: list[Devolution]) -> list[str]:
    """O Pedido de cada peça como na lista: o da plataforma (o da peça; sem ele, o do pedido) e, sem
    nenhum, o do sistema."""
    pedidos = await _pedidos(session, {n for d in pecas if (n := (d.pedido_bling or "").strip())})
    return [
        (d.pedido_marketplace or "").strip()
        or str((pedidos.get((d.pedido_bling or "").strip()) or {}).get("numeroloja") or "").strip()
        or (d.pedido_bling or "").strip()
        for d in pecas
    ]


@router.post("/previa")
async def previa(corpo: PecasIn, session: Sessao, _admin: Admin) -> dict[str, Any]:
    from app.services.sku_tag_envio import tags_de_envio

    pecas = await svc.ler(session, corpo.ids, travar=False)
    regra = await financeiro_regras.ler(session, svc.TABELA)
    contas = svc.somar(pecas, regra)
    numeros = await _numeros(session, pecas)
    centro = await svc.centro_das_pecas(session, pecas)
    tags = await tags_de_envio(session)
    estoque = await pedido_manutencao.ler_estoque()
    return {
        "linhas": [
            {
                "id": str(d.id),
                "pedido": numero or None,
                "descricao": pedido_manutencao.descricao_do_estoque(d.sku, estoque, tags)
                or (d.produtos or "").strip()
                or None,
                "tecnico": (d.tecnico or "").strip() or None,
                "entrada": _iso(svc.entrada_em(d)),
                "finalizado": _iso(svc.finalizado_em(d)),  # type: ignore[arg-type]
                "dias": c.dias,
                "situacao": c.situacao,
                "valor": float(c.valor),
            }
            for d, c, numero in zip(pecas, contas, numeros, strict=True)
        ],
        "total": float(sum((c.valor for c in contas), Decimal("0"))),
        "centro_custo": centro.nome if centro is not None else None,
        "regra": financeiro_regras.para_tela(regra),
    }


def _resposta(conta: FinanceiroConta, linhas: int) -> dict[str, Any]:
    return {
        "conta_id": str(conta.id),
        "lancado_em": _iso(conta.created_at),
        "total": float(conta.valor or 0),
        "linhas": linhas,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
async def lancar_conta(
    corpo: LancarIn,
    session: Sessao,
    admin: Admin,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, Any]:
    # A ordem das travas (services/financeiro_lancar): a chave, os pedidos, as linhas.
    chave = lancar.chave_da_tela(idempotency_key)
    # O `total` fica fora da impressão: é conferência, não muda o que é lançado.
    impressao = lancar.assinatura(
        svc.TABELA, [corpo.ids, corpo.agente_id, corpo.vencimento.isoformat()]
    )
    user_id = admin.id
    conta = await lancar.conta_da_chave(session, chave, impressao)
    if conta is not None:
        n = await session.scalar(
            select(func.count()).where(Devolution.financeiro_conta_id == conta.id)
        )
        return _resposta(conta, int(n or 0))
    pecas = await svc.ler(session, corpo.ids, travar=True)
    regra = await financeiro_regras.ler(session, svc.TABELA)
    total = sum((c.valor for c in svc.somar(pecas, regra)), Decimal("0"))
    lancar.conferir_total(corpo.total, total)
    centro = await svc.centro_das_pecas(session, pecas)
    n = len(pecas)
    # M-1107: pela porta única — a empresa e a categoria da Regra de lançamento, o centro das peças.
    regra_da_juncao = await financeiro_juncoes.da_juncao(session, svc.TABELA)
    (conta,) = await lancar.criar_conta(
        session,
        tipo="pagar",
        agente_id=corpo.agente_id,
        parcelas=[(corpo.vencimento, total)],
        observacao=lancar.observacao(
            f"Manutenção · {n} {'peça' if n == 1 else 'peças'}", await _numeros(session, pecas)
        ),
        origem=svc.TABELA,
        company_id=regra_da_juncao.empresa_padrao_id,
        categoria_id=regra_da_juncao.categoria_id,
        centro_custo_id=centro.id if centro is not None else None,
        user_id=user_id,
        chave=chave,
        assinatura=impressao,
    )
    await session.refresh(conta)
    svc.ligar(pecas, conta.id, conta.created_at)
    await session.flush()
    saida = _resposta(conta, n)
    await session.commit()
    logger.info("manutencao_financeiro.lancada", conta=saida["conta_id"], pecas=n)
    return saida
