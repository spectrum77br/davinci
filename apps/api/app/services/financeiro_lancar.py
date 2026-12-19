"""M-865 (Prévia 153, parte D, 14/12/2026): lançar UMA conta a pagar a partir de outra tabela.

O pedaço comum das telas com o botão Financeiro (Pedidos › Manutenção, M-865; Pedidos ›
Devolução, M-867): a chave da tela (um envio = uma conta), a conta em Financeiro › Contas › Pagar e
as frases de recusa no formato que a tela do ERP lê (`message`; a `financeiro_contas.recusa` manda
`mensagem`).

Quem chama fecha a transação, e a ordem das travas é a MESMA nas duas rotas (em ordens diferentes
uma travaria a outra):
  1) `conta_da_chave` (a chave da tela); 2) o pedido de cada linha (`devolucao_pecas._lock`), os
  números de A a Z; 3) as linhas, FOR UPDATE na ordem do id; 4) conferir; 5) `criar_conta`;
  6) ligar as linhas à conta; 7) um commit só. Recusa = rollback: nada gravado.

A chave fica na própria conta (`lancar_chave`, única) com a impressão do corpo
(`lancar_assinatura`): a repetição do MESMO envio devolve a mesma conta, mesmo que alguém já tenha
mudado o Valor dela em Financeiro › Contas. Conta excluída lá = a chave fica livre de novo.

M-1107 (Financeiro passo 3, 18/12/2026): `criar_conta` é a PORTA ÚNICA das junções — Comissão,
Conferência, Devolução, Manutenção, Compras (Fechar lote), Reembolsos e (M-1108/M-1109) a DUIMP —
com a empresa, a categoria e o centro que cada uma manda e a origem + `origem_id` (o id do que
gerou a conta; o 2º lançamento do mesmo par é recusado). A chave da tela fica opcional:
Conferência, Compras e DUIMP não têm. M-1121 (19/12/2026): saiu a Regra de lançamento (de onde
vinham a categoria, o centro e a empresa das junções); as 7 lançam sem categoria, e a empresa e o
centro só onde a origem tem (a equipe, o lote, a tag de envio, a loja do pedido, as peças, o
reembolso).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4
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


# ---------------------------------------------------------------- M-1107: a porta única


# O texto da recusa do 2º lançamento do mesmo origem + origem_id.
MSG_JA_LANCADO = "Isto já foi lançado em Financeiro › Contas: atualize a tela."
NUMERO_DOCUMENTO_MAX = 60  # o do banco (models/financeiro_contas.NUMERO_DOCUMENTO_MAX)


def _conferido(e: HTTPException, padrao: str) -> HTTPException:
    """A recusa de services/financeiro_contas (`mensagem`) no formato daqui (`message`)."""
    detalhe = e.detail if isinstance(e.detail, dict) else {}
    return recusa(
        str(detalhe.get("code") or "cadastro_invalido"),
        str(detalhe.get("mensagem") or detalhe.get("message") or padrao),
        e.status_code,
    )


def _numero_documento(base: str | None, i: int, n: int) -> str | None:
    """O Nº do documento de cada parcela: o mesmo numa conta só; com mais de uma, "<base>/<i>" (o
    padrão do dono: mala04/1, mala04/2…). Cabe nas 60 letras do campo (a base encolhe)."""
    texto = (base or "").strip()
    if not texto:
        return None
    fim = f"/{i}" if n > 1 else ""
    return texto[: NUMERO_DOCUMENTO_MAX - len(fim)] + fim


async def ja_lancado(session: AsyncSession, origem: str, origem_id: UUID) -> bool:
    """Já há conta (de qualquer tipo, paga ou não) deste origem + origem_id?"""
    q = select(FinanceiroConta.id).where(
        FinanceiroConta.origem == origem, FinanceiroConta.origem_id == origem_id
    )
    return (await session.execute(q.limit(1))).first() is not None


async def criar_conta(
    session: AsyncSession,
    *,
    tipo: str,
    agente_id: UUID,
    parcelas: Sequence[tuple[date, Decimal | None]],
    observacao: str,
    origem: str,
    user_id: UUID | None,
    parcela_tipo: str | None = None,
    frequencia: str | None = None,
    emissao: date | None = None,
    company_id: UUID | None = None,
    categoria_id: UUID | None = None,
    centro_custo_id: UUID | None = None,
    numero_documento: str | None = None,
    competencia: date | None = None,
    origem_id: UUID | None = None,
    reembolso_id: UUID | None = None,
    chave: str | None = None,
    assinatura: str | None = None,
) -> list[FinanceiroConta]:
    """M-1107 (Financeiro passo 3, 18/12/2026): a PORTA ÚNICA das junções (Comissão, Compras,
    Conferência, Devolução, DUIMP, Manutenção e Reembolsos) para Financeiro › Contas.

    - `tipo` 'pagar' | 'receber'; `parcelas` = a lista pronta [(vencimento, valor)], na ordem.
      `parcela_tipo` vazio: uma = 'so_conta', mais = 'parcelamento' (a 'frequencia' pede a
      `frequencia`). Com mais de uma: número/total e o mesmo `grupo_id`.
    - `emissao`: a de quem chama (vazia = hoje, em Brasília). `competencia` (o Mês de referência):
      vazia = o mês da emissão; sempre o dia 1.
    - Confere (sem exigir ativo): o parceiro existe, o centro, a empresa e a categoria do tipo
      (desde a M-1115, pelo "Aparece em" do tipo da categoria: a pagar, tipo que aparece em
      Pagar; a receber, em Receber). Empresa, categoria e centro vazios são gravados vazios, sem
      recusa.
    - Não duplica (só com `origem_id`): o 2º lançamento do mesmo origem + origem_id é recusado (as
      parcelas de um lançamento contam como um); o índice único parcial do banco (migration 0704)
      é a última trava.
    - `chave`/`assinatura`: a chave do envio da tela (`conta_da_chave`), na 1ª conta; opcionais.

    Flush sem commit: quem chama liga as linhas dele e fecha a transação."""
    n = len(parcelas)
    if n < 1:
        raise recusa("sem_parcela", "Nada para lançar.", 422)
    tipo_parcela = parcela_tipo or ("so_conta" if n == 1 else "parcelamento")
    if (tipo_parcela == "so_conta") != (n == 1) or (tipo_parcela == "frequencia") != bool(
        frequencia
    ):
        raise recusa("parcelas_invalidas", "Confira as parcelas.", 422)
    for vencimento, _valor in parcelas:
        if not 2000 <= vencimento.year <= 2100:
            raise recusa("vencimento", MSG_VENCIMENTO, 422)
    try:
        await financeiro_contas.conferir_agente(session, tipo, agente_id)
        await financeiro_contas.conferir_centro(session, centro_custo_id)
        await financeiro_contas.conferir_empresa(session, company_id)
        await financeiro_contas.conferir_categoria(session, tipo, categoria_id, exigir_ativa=False)
    except HTTPException as e:
        raise _conferido(e, "Confira o parceiro.") from e
    if origem_id is not None:
        # Dois lançamentos da mesma origem ao mesmo tempo: o 2º espera o 1º e vê a conta dele.
        await session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:k))"),
            {"k": f"financeiro_origem:{origem}:{origem_id}"},
        )
        if await ja_lancado(session, origem, origem_id):
            raise recusa("ja_lancado", MSG_JA_LANCADO)
    dia = emissao or hoje()
    mes = financeiro_contas.mes_de(competencia or dia)
    grupo = uuid4() if n > 1 else None
    contas = [
        FinanceiroConta(
            tipo=tipo,
            agente_id=agente_id,
            centro_custo_id=centro_custo_id,
            company_id=company_id,
            categoria_id=categoria_id,
            numero_documento=_numero_documento(numero_documento, i, n),
            observacao=observacao[:OBSERVACAO_MAX],
            emissao=dia,
            competencia=mes,
            vencimento=vencimento,
            valor=valor.quantize(CENTAVO) if valor is not None else None,
            parcela_tipo=tipo_parcela,
            parcela_numero=i if n > 1 else None,
            parcela_total=n if n > 1 else None,
            frequencia=frequencia if tipo_parcela == "frequencia" else None,
            grupo_id=grupo,
            origem=origem,
            origem_id=origem_id,
            reembolso_id=reembolso_id,
            created_by=user_id,
            lancar_chave=chave if i == 1 else None,
            lancar_assinatura=assinatura if i == 1 else None,
        )
        for i, (vencimento, valor) in enumerate(parcelas, start=1)
    ]
    session.add_all(contas)
    await session.flush()
    return contas
