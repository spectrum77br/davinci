"""M-870 (14/12/2026, Prévia 155): o Financeiro da Estoque › Conferência.

O dono paga o estoque de terceiros pelos PEDIDOS CONFERIDOS: cada armazém (tag de envio) tem um
VALOR DE ENVIO, e o botão Financeiro gera UMA conta a pagar por armazém, do fornecedor da tag
(Cadastros › Estoque › Tag de envio, M-869), no valor de pedidos × valor de envio.

- A REGRA (o valor de envio de cada armazém) fica em `configuracoes_seguras`, na linha
  `financeiro_regras:conferencia`: `detalhe` = {".cd": 4.5, ".sp": 3.0} (nada cifrado em `valor`).
- O QUE FOI PAGO fica em `conferencia_pagamentos` (models/conferencia_pagamento.py), por armazém ×
  pedido: o dia de cada pedido na tabela muda com o período escolhido, o par não. Linha com conta =
  paga; linha sem conta (a conta foi excluída em Financeiro › Contas) = NÃO paga, e o lançamento
  seguinte a aproveita. Um pedido nunca é pago duas vezes no mesmo armazém (chave única + trava).
- Este módulo não lê o Estoque: recebe a conta da Conferência pronta (`primeiro`: (armazém, pedido)
  → o 1º dia do período em que o pedido valeu ali; services/estoque_movimentacao.conferencia_base).

Sem a tabela no banco (o código sobe antes da migration 0647): nada pago, e o lançamento recusa.

M-1105 (Financeiro fase 3, 18/12/2026): a regra mora na Regra de lançamento (`financeiro_juncoes`,
a coluna `regra` da junção "conferencia"; services/financeiro_juncoes). As rotas de antes respondem
igual. Sem a tabela no banco (o código sobe antes da migration 0703), como antes.

M-1107 (18/12/2026): as contas saem pela porta única (services/financeiro_lancar.criar_conta) com a
Empresa pagadora da Tag de envio do armazém e a categoria e o centro da Regra de lançamento.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy import any_, bindparam, select, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.types import Text

from app.models import ConferenciaPagamento, ConfiguracaoSegura, User
from app.models.financeiro_contas import FinanceiroConta
from app.services import financeiro_juncoes, financeiro_lancar, tag_fornecedor
from app.services.quem_fez import nome_do_usuario

logger = structlog.get_logger(__name__)

BRT = ZoneInfo("America/Sao_Paulo")
CHAVE_REGRA = "financeiro_regras:conferencia"
ORIGEM = "conferencia"
VALOR_MAXIMO = Decimal("99999.99")
CENTAVO = Decimal("0.01")
LOTE = 1000  # linhas por INSERT (6 valores cada: longe do teto de parâmetros do Postgres)

Primeiro = Mapping[tuple[str, str], date]


class Recusa(Exception):  # noqa: N818 — o nome que as rotas usam
    """O que a rota devolve: código, frase de gente e o status HTTP."""

    def __init__(self, code: str, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


def hoje() -> date:
    return datetime.now(BRT).date()


def _dia_de_brasilia(momento: datetime) -> date:
    return momento.astimezone(BRT).date()


def _dm(d: date) -> str:
    return f"{d.day:02d}/{d.month:02d}"


async def tabela_existe(session: AsyncSession) -> bool:
    """A tabela `conferencia_pagamentos` já está no banco? (o código sobe antes da migration)"""
    nome = f'"{ConferenciaPagamento.__table__.schema}".conferencia_pagamentos'
    achada = (await session.execute(select(text("to_regclass(:n)")), {"n": nome})).scalar()
    return achada is not None


# ------------------------------------------------------------------ o que já foi pago


async def pagos(session: AsyncSession, numeros: Iterable[str]) -> dict[tuple[str, str], date]:
    """{(armazém, pedido): o dia de Brasília em que a Conferência gerou o pagamento}, só dos
    pedidos pedidos e só das linhas COM conta (excluída a conta, o pedido volta a não pago)."""
    lista = sorted({str(n) for n in numeros if n is not None and str(n)})
    if not lista or not await tabela_existe(session):
        return {}
    cp = ConferenciaPagamento
    q = select(cp.tag, cp.pedido_numero, cp.lancado_em).where(
        ConferenciaPagamento.financeiro_conta_id.is_not(None),
        ConferenciaPagamento.pedido_numero == any_(bindparam("ns", lista, type_=ARRAY(Text))),
    )
    return {
        (tag, numero): _dia_de_brasilia(quando)
        for tag, numero, quando in (await session.execute(q)).tuples().all()
    }


def do_dia(primeiro: Primeiro, ja_pagos: Mapping[tuple[str, str], date]) -> dict[date, dict]:
    """Por dia da Conferência: {"financeiro": {armazém: dia do lançamento mais novo dos pedidos
    pagos daquele dia}, "a_pagar": {armazém: quantos pedidos do dia ainda NÃO foram pagos},
    "lancado": o dia do lançamento mais novo quando TODOS os pedidos do dia estão pagos (senão
    None), "lancados": os dias de lançamento do dia, em ordem}. Dia sem pedido não entra."""
    por_dia: dict[date, dict[str, Any]] = {}
    for chave, dia in primeiro.items():
        casa = por_dia.setdefault(dia, {"financeiro": {}, "a_pagar": {}, "datas": set()})
        tag = chave[0]
        pago_em = ja_pagos.get(chave)
        if pago_em is None:
            casa["a_pagar"][tag] = casa["a_pagar"].get(tag, 0) + 1
            continue
        casa["datas"].add(pago_em)
        if tag not in casa["financeiro"] or pago_em > casa["financeiro"][tag]:
            casa["financeiro"][tag] = pago_em
    return {
        dia: {
            "financeiro": {t: d.isoformat() for t, d in sorted(casa["financeiro"].items())},
            "a_pagar": dict(sorted(casa["a_pagar"].items())),
            "lancado": (
                max(casa["datas"]).isoformat() if casa["datas"] and not casa["a_pagar"] else None
            ),
            "lancados": [d.isoformat() for d in sorted(casa["datas"])],
        }
        for dia, casa in por_dia.items()
    }


def da_linha(
    tag: str | None, numeros: Iterable[str], ja_pagos: Mapping[tuple[str, str], date]
) -> dict[str, Any]:
    """M-872: o Financeiro de uma linha da Movimentação — dos pedidos conferidos do código, os que
    a Conferência já pagou no armazém dele: {"financeiro": o dia mais novo (ou None),
    "financeiro_datas": todos os dias, em ordem, "financeiro_pagos": quantos pedidos}."""
    datas = [ja_pagos[(tag, n)] for n in numeros if tag and (tag, n) in ja_pagos]
    dias = sorted(set(datas))
    return {
        "financeiro": dias[-1].isoformat() if dias else None,
        "financeiro_datas": [d.isoformat() for d in dias],
        "financeiro_pagos": len(datas),
    }


# ------------------------------------------------------------------ a regra (valor de envio)


def valor_de_envio(v: Any) -> Decimal | None:
    """O valor de envio digitado: None vazio; ValueError se não for um valor em reais maior que
    zero, com até 2 casas, até 99.999,99."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if isinstance(v, bool):
        raise ValueError("valor")
    try:
        d = Decimal(str(v).strip().replace(",", ".")) if isinstance(v, str) else Decimal(str(v))
    except InvalidOperation:
        raise ValueError("valor") from None
    if not d.is_finite() or d <= 0 or d > VALOR_MAXIMO or d != d.quantize(CENTAVO):
        raise ValueError("valor")
    return d.quantize(CENTAVO)


def valores_da_regra(guardada: Mapping[str, Any]) -> dict[str, Decimal]:
    """{armazém: valor de envio} da regra guardada (o valor torto fica de fora)."""
    out: dict[str, Decimal] = {}
    for tag, v in guardada.items():
        try:
            d = valor_de_envio(v)
        except ValueError:
            continue
        if d is not None:
            out[str(tag)] = d
    return out


async def regra(session: AsyncSession) -> dict[str, Decimal]:
    """{armazém: valor de envio} da regra da Conferência ({} sem a linha). M-1105: a da Regra de
    lançamento (sem a tabela no banco, a de `configuracoes_seguras`)."""
    guardada = await financeiro_juncoes.regra_guardada(session, ORIGEM)
    if guardada is None:
        row = await session.get(ConfiguracaoSegura, CHAVE_REGRA)
        guardada = (row.detalhe or {}) if row is not None else {}
    return valores_da_regra(guardada)


async def gravar_regra(
    session: AsyncSession, user: User, valores: Mapping[str, Decimal | None]
) -> dict[str, Decimal]:
    """Grava os valores de envio mandados por cima dos que já existem (None tira o do armazém; os
    armazéns não mandados ficam como estão) e devolve a regra inteira."""

    if await financeiro_juncoes.tabela_existe(session):
        # M-1105: na Regra de lançamento, com a linha travada (duas gravações: uma espera a outra).
        linha = await financeiro_juncoes.travar(session, ORIGEM)
        atual = valores_da_regra(linha.regra or {})
        for tag, v in valores.items():
            if v is None:
                atual.pop(tag, None)
            else:
                atual[tag] = v
        linha.regra = {t: float(v) for t, v in sorted(atual.items())}
        linha.atualizado_por = nome_do_usuario(user)
        await session.commit()
        return atual

    async def gravar() -> dict[str, Decimal]:
        row = await session.get(ConfiguracaoSegura, CHAVE_REGRA)
        if row is None:
            row = ConfiguracaoSegura(chave=CHAVE_REGRA, valor=b"", detalhe={})
            session.add(row)
        atual = await regra(session) if row.detalhe else {}
        for tag, v in valores.items():
            if v is None:
                atual.pop(tag, None)
            else:
                atual[tag] = v
        row.detalhe = {t: float(v) for t, v in sorted(atual.items())}
        row.atualizado_por = nome_do_usuario(user)
        await session.commit()
        return atual

    try:
        return await gravar()
    except IntegrityError:
        # Os dois primeiros PUTs ao mesmo tempo: o outro criou a linha antes. Grava por cima dela.
        await session.rollback()
        return await gravar()


# ------------------------------------------------------------------ prévia e lançamento


def _dias_marcados(dias: Iterable[date], de: date, ate: date) -> list[date]:
    marcados = sorted({d for d in dias if de <= d <= ate})
    if not marcados:
        raise Recusa("dias", "Marque pelo menos um dia do período.")
    return marcados


def a_pagar(
    primeiro: Primeiro,
    ja_pagos: Mapping[tuple[str, str], date],
    marcados: Iterable[date],
    tags: Iterable[str] | None = None,
) -> dict[str, list[tuple[str, date]]]:
    """{armazém: [(pedido, dia)]} dos pedidos dos dias marcados que ainda NÃO foram pagos (só os
    armazéns de `tags`, se vier), armazéns e pedidos em ordem."""
    dias = set(marcados)
    so = set(tags) if tags is not None else None
    out: dict[str, list[tuple[str, date]]] = {}
    for (tag, numero), dia in primeiro.items():
        if dia not in dias or (tag, numero) in ja_pagos or (so is not None and tag not in so):
            continue
        out.setdefault(tag, []).append((numero, dia))
    return {tag: sorted(out[tag]) for tag in sorted(out)}


async def previa(
    session: AsyncSession,
    primeiro: Primeiro,
    de: date,
    ate: date,
    dias: Iterable[date],
    tags: Iterable[str] | None = None,
) -> dict[str, Any]:
    """O que o Lançar faria: uma linha por armazém com pedido ainda não pago nos dias marcados —
    tag, fornecedor (o da Tag de envio; None sem ele), quantidade, valor_envio (o da regra; None
    sem ele) e valor = quantidade × valor_envio (None sem o valor de envio)."""
    marcados = _dias_marcados(dias, de, ate)
    ja_pagos = await pagos(session, {n for _, n in primeiro})
    por_tag = a_pagar(primeiro, ja_pagos, marcados, tags)
    fornecedores = await tag_fornecedor.por_tag(session)
    valores = await regra(session)
    armazens = []
    for tag, pedidos in por_tag.items():
        fornecedor = fornecedores.get(tag)
        envio = valores.get(tag)
        armazens.append(
            {
                "tag": tag,
                "fornecedor_id": str(fornecedor[0]) if fornecedor else None,
                "fornecedor": fornecedor[1] if fornecedor else None,
                "quantidade": len(pedidos),
                "valor_envio": float(envio) if envio is not None else None,
                "valor": float((envio * len(pedidos)).quantize(CENTAVO)) if envio else None,
            }
        )
    return {
        "de": de.isoformat(),
        "ate": ate.isoformat(),
        "dias": [d.isoformat() for d in marcados],
        "disponivel": await tabela_existe(session),
        "armazens": armazens,
        "pedidos": sum(a["quantidade"] for a in armazens),
        "valores_envio": {t: float(v) for t, v in sorted(valores.items())},
    }


def _lista(tags: Iterable[str]) -> str:
    nomes = sorted(tags)
    return nomes[0] if len(nomes) == 1 else ", ".join(nomes[:-1]) + " e " + nomes[-1]


def observacao(marcados: list[date], tag: str, quantidade: int) -> str:
    """ "Conferência 08/12 a 12/12 · .cd · 317 pedidos" (um dia só: "Conferência 12/12 · …")."""
    periodo = _dm(marcados[0])
    if marcados[-1] != marcados[0]:
        periodo += f" a {_dm(marcados[-1])}"
    return f"Conferência {periodo} · {tag} · {quantidade} pedido{'' if quantidade == 1 else 's'}"


async def lancar(
    session: AsyncSession,
    user: User,
    primeiro: Primeiro,
    de: date,
    ate: date,
    dias: Iterable[date],
    vencimento: date,
    valores_envio: Mapping[str, Decimal] | None = None,
    quantidades: Mapping[str, int] | None = None,
    tags: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Gera UMA conta a pagar por armazém (Financeiro › Contas) com os pedidos ainda não pagos dos
    dias marcados e guarda cada armazém × pedido como pago, tudo numa transação só.
    `valores_envio`: os da janela (por cima dos da regra, só para este lançamento).
    `quantidades`: quantos pedidos por armazém a janela mostrou — diferente do que há agora, recusa
    (ninguém paga um valor que não viu).
    Recusa (nada grava): armazém sem fornecedor, sem valor de envio, pedidos já pagos."""
    marcados = _dias_marcados(dias, de, ate)
    if not await tabela_existe(session):
        raise Recusa("financeiro_indisponivel", "O Financeiro da Conferência não está no ar.", 503)
    # Um lançamento de cada vez: o segundo espera o primeiro gravar e já lê os pedidos dele pagos.
    await session.execute(text("SELECT pg_advisory_xact_lock(hashtext('conferencia_pagamentos'))"))
    ja_pagos = await pagos(session, {n for _, n in primeiro})
    por_tag = a_pagar(primeiro, ja_pagos, marcados, tags)
    if not por_tag:
        raise Recusa("ja_pago", "Os pedidos destes dias já foram pagos.", 409)
    if quantidades is not None and {t: len(p) for t, p in por_tag.items()} != dict(quantidades):
        raise Recusa("mudou", "Os pedidos destes dias mudaram. Abra o Financeiro de novo.", 409)

    fornecedores = await tag_fornecedor.por_tag(session)
    sem_fornecedor = [t for t in por_tag if t not in fornecedores]
    if sem_fornecedor:
        raise Recusa(
            "sem_fornecedor",
            f"Falta o fornecedor de {_lista(sem_fornecedor)}: escolha em Cadastros › Estoque › Tag"
            " de envio, coluna Fornecedor.",
        )
    valores = {**await regra(session), **(valores_envio or {})}
    sem_valor = [t for t in por_tag if valores.get(t) is None]
    if sem_valor:
        raise Recusa("sem_valor_envio", f"Falta o valor de envio de {_lista(sem_valor)}.")

    agora = datetime.now(UTC)
    # M-1107: pela porta única, com a Empresa pagadora da Tag de envio e a categoria e o centro da
    # Regra de lançamento (a origem segue pela `conferencia_pagamentos`, sem origem_id).
    empresas = await tag_fornecedor.empresas_por_tag(session)
    regra_da_juncao = await financeiro_juncoes.da_juncao(session, ORIGEM)
    contas: dict[str, FinanceiroConta] = {}
    for tag, pedidos in por_tag.items():
        (contas[tag],) = await financeiro_lancar.criar_conta(
            session,
            tipo="pagar",
            agente_id=fornecedores[tag][0],
            parcelas=[(vencimento, (valores[tag] * len(pedidos)).quantize(CENTAVO))],
            observacao=observacao(marcados, tag, len(pedidos)),
            origem=ORIGEM,
            emissao=hoje(),
            company_id=empresas.get(tag),
            categoria_id=regra_da_juncao.categoria_id,
            centro_custo_id=regra_da_juncao.centro_custo_id,
            user_id=user.id,
        )

    linhas = [
        {
            "id": uuid4(),
            "tag": tag,
            "pedido_numero": numero,
            "dia": dia,
            "financeiro_conta_id": contas[tag].id,
            "lancado_em": agora,
            "user_id": user.id,
        }
        for tag, pedidos in por_tag.items()
        for numero, dia in pedidos
    ]
    gravadas = 0
    for i in range(0, len(linhas), LOTE):
        novo = pg_insert(ConferenciaPagamento).values(linhas[i : i + LOTE])
        # A linha que já existe sem conta é de uma conta excluída: o pedido voltou a não pago e
        # este lançamento a aproveita. Com conta, não mexe (e a contagem abaixo acusa).
        q = novo.on_conflict_do_update(
            index_elements=["pedido_numero", "tag"],
            set_={
                "dia": novo.excluded.dia,
                "financeiro_conta_id": novo.excluded.financeiro_conta_id,
                "lancado_em": novo.excluded.lancado_em,
                "user_id": novo.excluded.user_id,
            },
            where=ConferenciaPagamento.financeiro_conta_id.is_(None),
        ).returning(ConferenciaPagamento.id)
        gravadas += len((await session.execute(q)).all())
    if gravadas != len(linhas):
        await session.rollback()
        raise Recusa("ja_pago", "Parte destes pedidos já foi paga. Abra o Financeiro de novo.", 409)
    saida = [
        {
            "tag": tag,
            "conta_id": str(contas[tag].id),
            "fornecedor": fornecedores[tag][1],
            "quantidade": len(pedidos),
            "valor_envio": float(valores[tag]),
            "valor": float(contas[tag].valor),
            "observacao": contas[tag].observacao,
        }
        for tag, pedidos in por_tag.items()
    ]
    await session.commit()
    logger.info(
        "conferencia_financeiro_lancado",
        contas=len(saida),
        pedidos=len(linhas),
        de=marcados[0].isoformat(),
        ate=marcados[-1].isoformat(),
    )
    return {
        "lancado_em": _dia_de_brasilia(agora).isoformat(),
        "vencimento": vencimento.isoformat(),
        "dias": [d.isoformat() for d in marcados],
        "contas": saida,
        "pedidos": len(linhas),
    }
