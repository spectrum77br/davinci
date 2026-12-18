"""Conciliação — passo 1 (14/10/2026): sondagem só-leitura das fontes do
Mercado Livre / Mercado Pago pra uma loja.

`GET /api/conciliacao/sonda?conta=jlas2` responde, numa chamada só e sem
gravar nada, se a chave de acesso que o DaVinci já tem da loja:

* abre a **porta do extrato** no Mercado Pago (`/v1/account/release_report`
  — o "Relatório de liberações"), e o que já existe lá (configuração,
  arquivos gerados, uma amostra das linhas do último arquivo pronto);
* lê a **fatura do ML por período** (`/billing/integration/periods/key/…`:
  períodos, resumo, detalhes do mês atual e do anterior, pagamentos da
  fatura, movimentações do grupo MP).

Cada chamada volta com status, tempo e uma amostra recortada do corpo, pra
decidir por onde o extrato entra no painel (API ou importação do CSV) antes
de desenhar tabela. Avaliação completa em `docs/conciliacao-avaliacao.md`.

Só GET. O token nunca aparece na resposta. A renovação do token, se o ML
pedir, passa pelo caminho blindado do Atendimento (trava + commit próprio),
porque o refresh token do ML é de uso único.
"""

from __future__ import annotations

import asyncio
import gzip
import json
import math
import re
import time
from collections import Counter, defaultdict
from collections.abc import Awaitable, Callable, Iterable, Sequence
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any
from uuid import UUID

import httpx
import structlog
from fastapi import (
    APIRouter,
    Body,
    Depends,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    Request,
    UploadFile,
    status,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import UploadFile as UploadFileBruto

from app.db import get_session
from app.deps.auth import require_permission_any
from app.models import Integration, StoreInfo, User
from app.services import logistica_meli as lm
from app.services.atendimento.clientes import cliente_da_integracao
from app.services.conciliacao_extrato import (
    MP_API_BASE,
    baixar_relatorio,
    garantir_config,
    listar_relatorios,
    mp_get,
    pedir_relatorio,
)
from app.services.conciliacao_jobs import (
    RodadaEmAndamentoError,
    loja_por_conta,
    lojas_ativas,
    trava_da_loja,
)
from app.services.conciliacao_mp_csv import ler_csv_mp
from app.services.quem_fez import nome_do_usuario
from app.worker_pool import get_arq_pool

logger = structlog.get_logger()
router = APIRouter(prefix="/api/conciliacao", tags=["conciliacao"])

_PERM = require_permission_any(("margem", "logistica"), "view")
# 16/10, revisão: toda escrita da Conciliação é permissão de Conciliação (ou Margem) em
# editar — quem só tem Logística não mexe na config do relatório do MP pela sonda, e
# quem só tem Conciliação não toma 403 no "Sincronizar"
_PERM_PAINEL = require_permission_any(("conciliacao", "margem"), "view")
_PERM_PAINEL_EDIT = require_permission_any(("conciliacao", "margem"), "edit")
_AMOSTRA = 5
_LINHAS_CSV = 12
_MAX_TEXTO = 1500


def _chave(d: date) -> str:
    """Chave do período de faturamento do ML: sempre o primeiro dia do mês."""
    return d.strftime("%Y-%m-01")


def _mes_anterior(d: date) -> date:
    primeiro = d.replace(day=1)
    if primeiro.month == 1:
        return primeiro.replace(year=primeiro.year - 1, month=12)
    return primeiro.replace(month=primeiro.month - 1)


def _recorta(obj: Any) -> Any:
    """Amostra do corpo: listas ficam com os primeiros itens, textos encurtam."""
    if isinstance(obj, list):
        return {"total_itens": len(obj), "primeiros": [_recorta(x) for x in obj[:_AMOSTRA]]}
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        for k, v in obj.items():
            if isinstance(v, list) and len(v) > _AMOSTRA:
                out[k] = {"total_itens": len(v), "primeiros": [_recorta(x) for x in v[:_AMOSTRA]]}
            else:
                out[k] = _recorta(v)
        return out
    if isinstance(obj, str) and len(obj) > _MAX_TEXTO:
        return obj[:_MAX_TEXTO] + "…"
    return obj


def _amostra_csv(texto: str) -> dict[str, Any]:
    """Cabeçalho + primeiras linhas de um CSV do Mercado Pago (separador ; ou ,)."""
    cab, rows, sep = ler_csv_mp(texto)
    return {
        "total_linhas": len(rows),
        "separador": sep,
        "colunas": cab,
        "primeiras": rows[:_LINHAS_CSV],
    }


async def _chamada(
    nome: str, url: str, fn: Callable[[], Awaitable[httpx.Response]], *, csv_texto: bool = False
) -> dict[str, Any]:
    t0 = time.monotonic()
    item: dict[str, Any] = {"nome": nome, "url": url}
    try:
        r = await fn()
    except Exception as e:  # noqa: BLE001 — a sondagem registra e segue
        item.update(
            ok=False,
            erro=f"{type(e).__name__}: {str(e)[:300]}",
            ms=int((time.monotonic() - t0) * 1000),
        )
        return item
    item.update(
        status=r.status_code, ok=r.status_code == 200, ms=int((time.monotonic() - t0) * 1000)
    )
    ctype = r.headers.get("content-type", "")
    if csv_texto and r.status_code == 200 and "json" not in ctype:
        item["amostra"] = _amostra_csv(r.text)
        return item
    try:
        item["amostra"] = _recorta(r.json())
    except ValueError:
        item["amostra"] = (r.text or "")[:_MAX_TEXTO]
    return item


@router.get("/sonda")
async def sonda(
    conta: Annotated[
        str, Query(min_length=1, description="nome da conta ML na tela Lojas, ex. jlas2")
    ],
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_PERM)],
    mes: Annotated[
        str | None, Query(description="AAAA-MM do período a ler; padrão = mês atual")
    ] = None,
    parte: Annotated[
        int | None,
        Query(
            ge=1,
            le=3,
            description="1 = chave + fatura do mês atual; 2 = mês anterior, bonificações, "
            "grupo MP, pagamentos da fatura; 3 = extrato do Mercado Pago. Sem valor = tudo. "
            "A API de faturamento do ML aceita 5 chamadas por minuto (14/10), daí as partes.",
        ),
    ] = None,
) -> dict[str, Any]:
    integ = await lm._ml_integration_for_conta(session, conta)
    if integ is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail={"code": "conta_ml_nao_encontrada", "conta": conta}
        )
    cliente = await cliente_da_integracao(integ)

    # 16/10, revisão: mês inválido (2026-13) é 422, não 500; o padrão é o mês em BRT
    atual, _fim = _mes_range(mes)
    anterior = _mes_anterior(atual)
    k_atual, k_ant = _chave(atual), _chave(anterior)

    chamadas: list[dict[str, Any]] = []

    async def ml(nome: str, path: str, params: dict | None = None) -> dict[str, Any]:
        item = await _chamada(nome, path, lambda: cliente._request("GET", path, params=params))
        chamadas.append(item)
        return item

    async def mp(
        nome: str, path: str, params: dict | None = None, *, csv_texto: bool = False
    ) -> dict[str, Any]:
        item = await _chamada(
            nome,
            f"{MP_API_BASE}{path}",
            lambda: mp_get(cliente, path, params),
            csv_texto=csv_texto,
        )
        chamadas.append(item)
        return item

    vazio: dict[str, Any] = {}
    eu = det_atual = det_ant = cfg = lista = vazio
    arquivo: str | None = None
    pagina = {
        "document_type": "BILL",
        "limit": _AMOSTRA,
        "from_id": 0,
        "sort_by": "ID",
        "order_by": "ASC",
    }

    if parte in (None, 1):
        # 1. A chave funciona? (quem é a loja) + fatura do ML do mês atual
        eu = await ml("ml_quem_sou", "/users/me")
        await ml(
            "ml_periodos",
            "/billing/integration/monthly/periods",
            {"group": "ML", "document_type": "BILL", "limit": 3},
        )
        await ml(
            "ml_resumo_mes_atual",
            f"/billing/integration/periods/key/{k_atual}/summary/details",
            {"group": "ML", "document_type": "BILL"},
        )
        det_atual = await ml(
            "ml_detalhes_mes_atual",
            f"/billing/integration/periods/key/{k_atual}/group/ML/details",
            pagina,
        )

    if parte in (None, 2):
        # 2. Mês anterior (fechado), bonificações, grupo MP e pagamentos da fatura
        det_ant = await ml(
            "ml_detalhes_mes_anterior",
            f"/billing/integration/periods/key/{k_ant}/group/ML/details",
            pagina,
        )
        await ml(
            "ml_bonificacoes_mes_anterior",
            f"/billing/integration/periods/key/{k_ant}/group/ML/details",
            {**pagina, "detail_type": "BONUS"},
        )
        await ml(
            "mp_grupo_detalhes_mes_atual",
            f"/billing/integration/periods/key/{k_atual}/group/MP/details",
            pagina,
        )
        await ml(
            "ml_pagamentos_da_fatura_mes_anterior",
            f"/billing/integration/periods/key/{k_ant}/group/ML/payment/details",
            {"limit": 3},
        )

    if parte in (None, 3):
        # 3. Porta do extrato no Mercado Pago (a dúvida que define o desenho)
        cfg = await mp("mp_extrato_config", "/v1/account/release_report/config")
        lista = await mp("mp_extrato_lista", "/v1/account/release_report/list")
        amostra = lista.get("amostra")
        itens = (
            amostra.get("primeiros")
            if isinstance(amostra, dict)
            else (amostra if isinstance(amostra, list) else None)
        )
        if lista.get("ok") and isinstance(itens, list):
            prontos = [x for x in itens if isinstance(x, dict) and x.get("file_name")]
            if prontos:
                arquivo = str(prontos[0]["file_name"])
        if arquivo:
            await mp(
                "mp_extrato_arquivo_mais_recente",
                f"/v1/account/release_report/{arquivo}",
                csv_texto=True,
            )
        await mp("mp_todas_transacoes_lista", "/v1/account/settlement_report/list")

    def _tem_resultados(item: dict[str, Any]) -> bool:
        a = item.get("amostra")
        if not isinstance(a, dict):
            return False
        res = a.get("results")
        if isinstance(res, dict):
            return bool(res.get("total_itens"))
        return bool(res)

    conclusao = {
        "chave_da_loja_funciona": bool(eu.get("ok")),
        "extrato_mp_abre_com_a_chave_do_ml": bool(lista.get("ok")),
        "extrato_mp_tem_config": bool(cfg.get("ok")),
        "extrato_mp_tem_arquivo_pronto": bool(arquivo),
        "fatura_mes_atual_tem_detalhes": _tem_resultados(det_atual),
        "fatura_mes_anterior_tem_detalhes": _tem_resultados(det_ant),
    }
    # O log da API é o único canal que dá pra ler em produção sem login: além
    # das conclusões, deixa o status de cada chamada e as colunas do extrato.
    por_nome = {c["nome"]: c.get("status") or c.get("erro") for c in chamadas}
    arquivo_amostra = next(
        (c.get("amostra") for c in chamadas if c["nome"] == "mp_extrato_arquivo_mais_recente"),
        None,
    )
    logger.info(
        "conciliacao_sonda",
        conta=conta,
        integration_id=str(integ.id),
        chamadas=por_nome,
        colunas_extrato=(arquivo_amostra or {}).get("colunas")
        if isinstance(arquivo_amostra, dict)
        else None,
        **conclusao,
    )
    return {
        "conta": conta,
        "integration_id": str(integ.id),
        "periodos": {"atual": k_atual, "anterior": k_ant},
        "quando": datetime.now(UTC).isoformat(),
        "conclusao": conclusao,
        "chamadas": chamadas,
    }


# --- Extrato do Mercado Pago (Relatório de liberações) ----------------------
# 14/10/2026, com OK do Vinicius: duas escritas de configuração na conta da loja
# (criar a configuração do relatório e pedir um período) e a leitura do arquivo.
# A rotina diária de verdade está em `services/conciliacao_extrato.py`; estes
# endpoints são a sondagem manual e o resumo de um arquivo pronto.


def resumir_extrato(texto: str) -> dict[str, Any]:
    """Resumo de um CSV do Relatório de liberações: tipos de movimento, somas,
    quantas linhas têm número de pedido, e uma amostra por tipo. Não grava."""
    from app.services.conciliacao_mp_csv import dinheiro

    cab, rows, sep = ler_csv_mp(texto)
    if not cab:
        return {"total_linhas": 0}
    por_tipo: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "linhas": 0,
            "credito": Decimal("0"),
            "debito": Decimal("0"),
            "com_pedido": 0,
            "sem_pedido": 0,
        }
    )
    registros: Counter[str] = Counter()
    amostra: dict[str, list[dict[str, Any]]] = defaultdict(list)
    com_pedido = sem_pedido = 0
    campos = [
        c
        for c in (
            "DATE",
            "SOURCE_ID",
            "EXTERNAL_REFERENCE",
            "RECORD_TYPE",
            "DESCRIPTION",
            "GROSS_AMOUNT",
            "MP_FEE_AMOUNT",
            "FINANCING_FEE_AMOUNT",
            "SHIPPING_FEE_AMOUNT",
            "COUPON_AMOUNT",
            "NET_CREDIT_AMOUNT",
            "NET_DEBIT_AMOUNT",
            "BALANCE_AMOUNT",
            "ORDER_ID",
            "PACK_ID",
            "SHIPPING_ID",
            "INSTALLMENTS",
            "PAYMENT_METHOD",
            "PRODUCT_SKU",
            "METADATA",
        )
        if c in cab
    ]
    for r in rows:
        tipo = (r.get("DESCRIPTION") or "").strip()
        registros[(r.get("RECORD_TYPE") or "").strip()] += 1
        t = por_tipo[tipo]
        t["linhas"] += 1
        t["credito"] += dinheiro(r.get("NET_CREDIT_AMOUNT"))
        t["debito"] += dinheiro(r.get("NET_DEBIT_AMOUNT"))
        tem_pedido = bool((r.get("ORDER_ID") or "").strip() or (r.get("PACK_ID") or "").strip())
        t["com_pedido" if tem_pedido else "sem_pedido"] += 1
        if tem_pedido:
            com_pedido += 1
        else:
            sem_pedido += 1
        if len(amostra[tipo]) < 3:
            amostra[tipo].append({c: (r.get(c) or "")[:120] for c in campos})
    return {
        "total_linhas": len(rows),
        "separador": sep,
        "colunas": cab,
        "registros": dict(registros),
        "por_tipo": {
            k: {**v, "credito": str(v["credito"]), "debito": str(v["debito"])}
            for k, v in por_tipo.items()
        },
        "com_pedido": com_pedido,
        "sem_pedido": sem_pedido,
        "credito_total": str(sum((v["credito"] for v in por_tipo.values()), Decimal("0"))),
        "debito_total": str(sum((v["debito"] for v in por_tipo.values()), Decimal("0"))),
        "saldo_primeira_linha": rows[0].get("BALANCE_AMOUNT") if rows else None,
        "saldo_ultima_linha": rows[-1].get("BALANCE_AMOUNT") if rows else None,
        "amostra_por_tipo": dict(amostra),
    }


async def _cliente_da_conta(session: AsyncSession, conta: str) -> Any:
    integ = await lm._ml_integration_for_conta(session, conta)
    if integ is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail={"code": "conta_ml_nao_encontrada", "conta": conta}
        )
    return await cliente_da_integracao(integ)


@router.get("/sonda/ml-conta")
async def sonda_ml_conta(
    conta: Annotated[str, Query(min_length=1)],
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_PERM_PAINEL)],
) -> dict[str, Any]:
    """Só leitura (16/10, lucas mei 403 PolicyAgent na fatura): com quem o token do ML
    foi emitido (`/users/me`, sem dados pessoais) e o que a fatura responde."""
    from app.services.conciliacao_fatura import ler_resumo

    cliente = await _cliente_da_conta(session, conta)
    saida: dict[str, Any] = {"conta": conta}
    r = await cliente._request("GET", "/users/me")
    try:
        corpo = r.json()
    except ValueError:
        corpo = {"texto": (r.text or "")[:300]}
    if isinstance(corpo, dict):
        corpo = {
            k: corpo.get(k)
            for k in (
                "id",
                "nickname",
                "user_type",
                "tags",
                "site_status",
                "seller_experience",
                "registration_date",
                "points",
            )
        }
    saida["usuario"] = {"http": r.status_code, **({"dados": corpo})}
    try:
        resumo = await ler_resumo(cliente, "2026-10-01")
        saida["fatura_outubro"] = {"ok": True, "chaves": sorted(resumo)[:12]}
    except Exception as e:  # noqa: BLE001
        saida["fatura_outubro"] = {"ok": False, "erro": str(e)[:400]}
    return saida


@router.post("/sonda/extrato/pedir")
async def sonda_extrato_pedir(
    conta: Annotated[str, Query(min_length=1)],
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_PERM_PAINEL_EDIT)],
    de: Annotated[date, Query(description="primeiro dia (BRT)")],
    ate: Annotated[date, Query(description="último dia (BRT), inclusive")],
    _body: Annotated[dict | None, Body()] = None,
) -> dict[str, Any]:
    """Cria a configuração do Relatório de liberações se não existir e pede o
    relatório do período. Nada de dinheiro, nada de pedido, nada gravado no DaVinci."""
    cliente = await _cliente_da_conta(session, conta)
    config = await garantir_config(cliente)
    pedido = await pedir_relatorio(cliente, de, ate)
    logger.info(
        "conciliacao_sonda_extrato_pedido",
        conta=conta,
        config=config.get("status"),
        http=pedido["status"],
    )
    return {"conta": conta, "config": config, "periodo": pedido["janela"], "pedido": pedido}


@router.get("/sonda/extrato")
async def sonda_extrato_ler(
    conta: Annotated[str, Query(min_length=1)],
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_PERM)],
    bruto: Annotated[
        int, Query(ge=0, le=20, description="devolve também as N primeiras linhas cruas do CSV")
    ] = 0,
) -> dict[str, Any]:
    """Lista os relatórios da conta e, se o mais novo estiver pronto, baixa o
    CSV e devolve um resumo. Só leitura."""
    cliente = await _cliente_da_conta(session, conta)
    relatorios = await listar_relatorios(cliente)
    pronto = next((x for x in relatorios if x.get("file_name")), None)
    resumo: dict[str, Any] | None = None
    if pronto:
        texto = await baixar_relatorio(cliente, str(pronto["file_name"]))
        if texto is not None:
            resumo = resumir_extrato(texto)
            if bruto:
                linhas = texto.splitlines()
                cheia = next((x for x in linhas[1:] if '"{' in x or '"[' in x), None)
                resumo["linhas_cruas"] = linhas[: bruto + 1] + ([cheia] if cheia else [])
    logger.info(
        "conciliacao_sonda_extrato_lido",
        conta=conta,
        relatorios=len(relatorios),
        pronto=bool(pronto),
        total_linhas=(resumo or {}).get("total_linhas"),
    )
    return {"conta": conta, "relatorios": relatorios, "pronto": pronto, "resumo": resumo}


# --- Painel: status das lojas ligadas e "sincronizar agora" -------------------


@router.get("/status")
async def status_lojas(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_PERM)],
) -> dict[str, Any]:
    """Por loja ligada: últimas leituras, movimentos por origem/tipo e pedidos por
    situação e etapa. É o painel "cru" da fase 2a — a tela vem na 2b."""
    from sqlalchemy import func

    from app.models import ConciliacaoMovimento, ConciliacaoPedido, ConciliacaoSync

    saida: list[dict[str, Any]] = []
    for loja in await lojas_ativas(session):
        por_tipo = (
            await session.execute(
                select(
                    ConciliacaoMovimento.origem,
                    ConciliacaoMovimento.tipo,
                    func.count(),
                    func.sum(ConciliacaoMovimento.credito),
                    func.sum(ConciliacaoMovimento.debito),
                )
                .where(ConciliacaoMovimento.integration_id == loja.integration_id)
                .group_by(ConciliacaoMovimento.origem, ConciliacaoMovimento.tipo)
                .order_by(ConciliacaoMovimento.origem, ConciliacaoMovimento.tipo)
            )
        ).all()
        por_situacao = (
            await session.execute(
                select(ConciliacaoPedido.situacao, func.count())
                .where(ConciliacaoPedido.integration_id == loja.integration_id)
                .group_by(ConciliacaoPedido.situacao)
            )
        ).all()
        por_etapa = (
            await session.execute(
                select(ConciliacaoPedido.etapa, func.count())
                .where(ConciliacaoPedido.integration_id == loja.integration_id)
                .group_by(ConciliacaoPedido.etapa)
            )
        ).all()
        syncs = (
            (
                await session.execute(
                    select(ConciliacaoSync)
                    .where(ConciliacaoSync.integration_id == loja.integration_id)
                    .order_by(ConciliacaoSync.origem, ConciliacaoSync.chave)
                )
            )
            .scalars()
            .all()
        )
        sub_tipos = (
            await session.execute(
                select(
                    ConciliacaoMovimento.sub_tipo,
                    ConciliacaoMovimento.tipo,
                    func.count(),
                    func.sum(ConciliacaoMovimento.debito),
                    func.sum(ConciliacaoMovimento.credito),
                )
                .where(
                    ConciliacaoMovimento.integration_id == loja.integration_id,
                    ConciliacaoMovimento.origem == "ml_fatura",
                )
                .group_by(ConciliacaoMovimento.sub_tipo, ConciliacaoMovimento.tipo)
                .order_by(func.count().desc())
            )
        ).all()
        sem_dono_tipos = (
            await session.execute(
                select(ConciliacaoMovimento.origem, ConciliacaoMovimento.tipo, func.count())
                .where(
                    ConciliacaoMovimento.integration_id == loja.integration_id,
                    ConciliacaoMovimento.origem == "mp_extrato",
                    ConciliacaoMovimento.pedido_bling.is_(None),
                    ConciliacaoMovimento.classificacao.is_(None),
                )
                .group_by(ConciliacaoMovimento.origem, ConciliacaoMovimento.tipo)
            )
        ).all()
        sem_pedido = (
            await session.execute(
                select(func.count()).where(
                    ConciliacaoMovimento.integration_id == loja.integration_id,
                    ConciliacaoMovimento.origem == "mp_extrato",
                    ConciliacaoMovimento.pedido_bling.is_(None),
                    ConciliacaoMovimento.classificacao.is_(None),
                )
            )
        ).scalar()
        saida.append(
            {
                "conta": loja.conta,
                "integration_id": str(loja.integration_id),
                "inicio": loja.inicio.isoformat(),
                "ultimo_extrato_em": loja.ultimo_extrato_em,
                "ultimo_fatura_em": loja.ultimo_fatura_em,
                "ultimo_recalculo_em": loja.ultimo_recalculo_em,
                "ultimo_erro": loja.ultimo_erro,
                "movimentos": [
                    {
                        "origem": o,
                        "tipo": t,
                        "linhas": n,
                        "credito": str(c or 0),
                        "debito": str(d or 0),
                    }
                    for o, t, n, c, d in por_tipo
                ],
                "movimentos_sem_dono": sem_pedido,
                "sem_dono_por_tipo": [
                    {"origem": o, "tipo": t, "linhas": n} for o, t, n in sem_dono_tipos
                ],
                "fatura_por_sub_tipo": [
                    {
                        "sub_tipo": st,
                        "tipo": t,
                        "linhas": n,
                        "debito": str(d or 0),
                        "credito": str(c or 0),
                    }
                    for st, t, n, d, c in sub_tipos
                ],
                "pedidos_por_situacao": dict(por_situacao),
                "pedidos_por_etapa": dict(por_etapa),
                "leituras": [
                    {
                        "origem": x.origem,
                        "chave": x.chave,
                        "status": x.status,
                        "linhas": x.linhas,
                        "lido_em": x.lido_em,
                        "erro": x.erro,
                        "last_id": (x.detalhe or {}).get("last_id"),
                    }
                    for x in syncs
                ],
            }
        )
    return {"lojas": saida}


@router.post("/lojas/{conta}/sincronizar")
async def sincronizar_agora(
    conta: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_PERM_PAINEL_EDIT)],
) -> dict[str, Any]:
    """Enfileira uma rodada completa da loja (fatura + extrato + recálculo) no worker."""
    loja = await loja_por_conta(session, conta)
    if loja is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail={"code": "loja_nao_ligada", "conta": conta}
        )
    pool = await get_arq_pool()
    # O arq recusa um job com o MESMO id enquanto o resultado do anterior ainda
    # está guardado (1 h): o id leva o minuto, e a trava por loja em
    # `sincronizar_loja` é quem evita duas rodadas ao mesmo tempo.
    job = await pool.enqueue_job(
        "conciliacao_sincronizar_loja",
        str(loja.integration_id),
        _job_id=f"conciliacao_sincronizar_loja:{loja.integration_id}:{int(time.time() // 60)}",
    )
    return {
        "conta": loja.conta,
        "job_id": job.job_id if job else None,
        "enfileirado": job is not None,
    }


# --- Painel: lojas, pedidos (lista + totais), Raio-X, marcações e Excel ----------
# Passo 2b (14/10/2026, "Ok" do Vinicius): a tela. Lê `conciliacao_pedidos`
# (reconstruída pelo recálculo) e `conciliacao_movimentos`; grava só as marcas
# da pessoa (observação, conferido, finalizar à mão com motivo).

from datetime import timedelta  # noqa: E402
from io import BytesIO  # noqa: E402
from zoneinfo import ZoneInfo  # noqa: E402

from fastapi.responses import StreamingResponse  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402
from sqlalchemy import and_ as sa_and  # noqa: E402
from sqlalchemy import case as sa_case  # noqa: E402
from sqlalchemy import func, literal_column, or_  # noqa: E402

from app.models import ConciliacaoLoja, ConciliacaoMovimento, ConciliacaoPedido  # noqa: E402
from app.models.conciliacao import (  # noqa: E402
    ORIGEM_AMAZON,
    ORIGEM_EXTRATO,
    ORIGEM_FATURA,
    ORIGEM_TIKTOK,
    ORIGENS_EXTRATO,
)
from app.models.integration import IntegrationPlatform  # noqa: E402
from app.services.conciliacao_tiktok import AGUARDANDO, aguardando_repasse  # noqa: E402

_BRT = ZoneInfo("America/Sao_Paulo")

SITUACAO_LABELS = {
    "bateu": "Bateu",
    "aguardando": "Aguardando liberação",
    "vencido": "Não liberado (vencido)",
    "recebido_a_menos": "Recebido a menos",
    "recebido_a_mais": "Recebido a mais",
    "bling_diferente": "Bling ≠ venda",
    "cancelado": "Cancelado",
    "estornado_depois": "Estornado depois",
    "sem_venda": "Venda não lida",
    "falta_frete": "Falta frete (Melhor Envio)",
    "fora_da_loja": "Saiu da conta",
    "em_disputa": "Em disputa (dinheiro retido)",
}
ETAPA_LABELS = {
    "aguardando": "aguardando",
    "conciliado": "conciliado",
    "pendencia": "pendência",
    "finalizado": "finalizado",
    "reaberto": "reaberto",
}
_CAMPOS_PEDIDO = (
    "pedido_bling",
    "bling_id",
    "numeroloja",
    "pack_id",
    "conta",
    "situacao_bling",
    "bling_total",
    "bling_produtos",
    "bling_valorbase",
    "bling_custofrete",
    "bling_taxacomissao",
    "venda_valor",
    "venda_tarifa",
    "venda_frete",
    "venda_cupom",
    "venda_afiliados",
    "venda_frete_pago",
    "venda_estorno",
    "venda_liquido",
    "previsto_na_venda",
    "venda_status",
    "fatura_tarifa",
    "fatura_parcelamento",
    "fatura_frete",
    "fatura_bonificacao",
    "fatura_outros",
    "liberado_valor",
    "saidas_depois",
    "recebido",
    "custo",
    "custo_regra",
    "custo_zerado_por",
    "custo_zerado_motivo",
    "reembolso",
    "imposto",
    # 19/11 (tarefa 14): a parte do pedido nos rateios de despesa ativos
    "rateio",
    "sobrou",
    "margem",
    "dif_bling_venda",
    "dif_previsto_recebido",
    "situacao",
    "motivo",
    "etapa",
    "etapa_por",
    "etapa_motivo",
    "conferido_por",
    "conferido_motivo",
    "observacao",
)
_DATAS_PEDIDO = (
    "data_pedido",
    "previsao_liberacao",
    "liberado_em",
    "ultimo_movimento_em",
    "etapa_em",
    "bateu_em",
    "conferido_em",
    "conferido_ate",
    "recalculado_em",
    "custo_zerado_em",
)


def _num(v: Any) -> float | None:
    return None if v is None else float(v)


ROTULO_DEVOLVIDO_ANTES = "Devolvido, aguarda a liquidação"


def devolvido_antes_de_liquidar(p: ConciliacaoPedido) -> bool:
    """Aguardando com o previsto NEGATIVO e nada liberado (25/11, Poofy (tiktok) 307730):
    a plataforma devolveu o dinheiro ao comprador antes de liquidar e a liquidação vai
    descontar. O cálculo deixa "aguardando" (`conciliacao_calculo`); aqui só o rótulo."""
    return (
        p.situacao == "aguardando"
        and p.venda_liquido is not None
        and p.venda_liquido < 0
        and p.liberado_em is None
    )


def rotulo_situacao(p: ConciliacaoPedido) -> str:
    if devolvido_antes_de_liquidar(p):
        return ROTULO_DEVOLVIDO_ANTES
    return SITUACAO_LABELS.get(p.situacao, p.situacao)


def _pedido_out(p: ConciliacaoPedido) -> dict[str, Any]:
    out: dict[str, Any] = {"id": str(p.id), "integration_id": str(p.integration_id)}
    for c in _CAMPOS_PEDIDO:
        v = getattr(p, c)
        out[c] = _num(v) if isinstance(v, Decimal) else v
    for c in _DATAS_PEDIDO:
        v = getattr(p, c)
        out[c] = v.isoformat() if v else None
    out["situacao_label"] = rotulo_situacao(p)
    out["devolvido_antes_de_liquidar"] = devolvido_antes_de_liquidar(p)
    out["etapa_label"] = ETAPA_LABELS.get(p.etapa, p.etapa)
    out["conferido"] = bool(p.conferido_em)
    out["esperando"] = _esperando(p, datetime.now(_BRT).date())
    out["venda_extras"] = _extras_da_venda(p)
    return out


def _extras_da_venda(p: ConciliacaoPedido) -> float | None:
    """Tudo que a plataforma tira antes de liberar além da tarifa e do frete (cupom da
    loja, afiliados, parcelamento, outros): valor − tarifa − frete − líquido previsto.
    Com isso a linha da grade fecha sozinha (15/10, Vinicius: "Extras")."""
    if p.situacao in ("cancelado", "sem_venda"):
        return None  # sem venda com valor, "extras" seria o valor cheio
    if None in (p.venda_valor, p.venda_tarifa, p.venda_frete, p.venda_liquido):
        return None
    extras = p.venda_valor - p.venda_tarifa - p.venda_frete - p.venda_liquido
    return float(extras.quantize(Decimal("0.01")))


def _movimento_out(m: ConciliacaoMovimento) -> dict[str, Any]:
    return {
        "id": str(m.id),
        "origem": m.origem,
        "data": m.data.isoformat() if m.data else None,
        "tipo": m.tipo,
        "descricao": m.descricao,
        "sub_tipo": m.sub_tipo,
        "pagamento_id": m.pagamento_id,
        "pedido_marketplace": m.pedido_marketplace,
        "pack_id": m.pack_id,
        "pedido_bling": m.pedido_bling,
        "bruto": _num(m.bruto),
        "tarifa": _num(m.tarifa),
        "parcelamento": _num(m.parcelamento),
        "frete": _num(m.frete),
        "cupom": _num(m.cupom),
        "credito": _num(m.credito),
        "debito": _num(m.debito),
        "saldo_apos": _num(m.saldo_apos),
        "descontado_da_venda": m.descontado_da_venda,
        "sku": m.sku,
        "classificacao": m.classificacao,
        "data_aprovacao": m.data_aprovacao.isoformat() if m.data_aprovacao else None,
        # A linha ORIGINAL (a linha do relatório do Mercado Pago ou o detalhe da fatura
        # do ML), pra quem quiser conferir na fonte — 15/10, pedido do Vinicius.
        "original": _original_do_movimento(m),
    }


def _original_do_movimento(m: ConciliacaoMovimento) -> dict[str, Any]:
    raw = m.raw if isinstance(m.raw, dict) else {}
    if m.origem in ORIGENS_EXTRATO:
        # só as colunas preenchidas, na ordem do relatório
        return {k: v for k, v in raw.items() if v not in (None, "", "0.00", "0", "{}", "[]")}
    ci = raw.get("charge_info") or {}
    vendas = raw.get("sales_info") or []
    venda = vendas[0] if isinstance(vendas, list) and vendas else {}
    return {
        "detail_id": ci.get("detail_id"),
        "creation_date_time": ci.get("creation_date_time"),
        "detail_type": ci.get("detail_type"),
        "detail_sub_type": ci.get("detail_sub_type"),
        "detail_amount": ci.get("detail_amount"),
        "transaction_detail": ci.get("transaction_detail"),
        "debited_from_operation": ci.get("debited_from_operation"),
        "charge_bonified_id": ci.get("charge_bonified_id"),
        "order_id": venda.get("order_id") if isinstance(venda, dict) else None,
        "operation_id": venda.get("operation_id") if isinstance(venda, dict) else None,
        "_periodo": raw.get("_periodo"),
    }


async def _loja_ou_404(
    session: AsyncSession, conta: str | None, *, escrita: bool = False
) -> ConciliacaoLoja:
    """Loja ligada pelo nome. Leitura sem `conta` cai na primeira loja (padrão da tela);
    rota de ESCRITA exige a loja (16/10, revisão: fechar/reabrir dia, marcar pedido e o
    CSV da KFA sem `loja` iam parar na primeira loja da lista)."""
    lojas = await lojas_ativas(session)
    if not lojas:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail={"code": "nenhuma_loja_ligada"})
    if not (conta or "").strip():
        if escrita:
            raise HTTPException(
                422, detail={"code": "informe_a_loja", "mensagem": "informe a conta"}
            )
        return lojas[0]
    loja = next((x for x in lojas if x.conta.strip().lower() == conta.strip().lower()), None)
    if loja is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail={"code": "loja_nao_ligada", "conta": conta}
        )
    return loja


TODAS = "todas"


async def _lojas_do_filtro(
    session: AsyncSession, conta: str | None, plataforma: str | None
) -> list[ConciliacaoLoja]:
    """As lojas que a aba Pedidos lista: uma (pelo nome) ou, com `loja=todas`, todas as
    lojas ligadas da plataforma da aba (19/10, Vinicius: "quero selecionar e verificar
    todas as lojas"). Sem plataforma, "todas" é todas mesmo."""
    if (conta or "").strip().lower() != TODAS:
        return [await _loja_ou_404(session, conta)]
    alvo = (plataforma or "").strip().lower()
    lojas = [loja for loja in await lojas_ativas(session) if not alvo or str(loja.platform) == alvo]
    if not lojas:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail={"code": "nenhuma_loja_ligada", "plataforma": alvo or None},
        )
    return lojas


def _rotulo_das_lojas(lojas: list[ConciliacaoLoja], plataforma: str | None) -> str:
    if len(lojas) == 1:
        return lojas[0].conta
    return f"{TODAS} ({plataforma or 'todas as plataformas'}, {len(lojas)} contas)"


def _filtros(
    lojas: list[ConciliacaoLoja],
    *,
    de: date | None,
    ate: date | None,
    data: str,
    situacao: str | None,
    etapa: str | None,
    q: str | None,
) -> list[Any]:
    conds: list[Any] = [
        ConciliacaoPedido.integration_id.in_([loja.integration_id for loja in lojas])
    ]
    col = ConciliacaoPedido.liberado_em if data == "liberacao" else ConciliacaoPedido.data_pedido
    if de:
        conds.append(col >= datetime.combine(de, datetime.min.time(), tzinfo=_BRT))
    if ate:
        conds.append(
            col < datetime.combine(ate, datetime.min.time(), tzinfo=_BRT) + timedelta(days=1)
        )
    if situacao:
        conds.append(
            ConciliacaoPedido.situacao.in_([x.strip() for x in situacao.split(",") if x.strip()])
        )
    if etapa:
        conds.append(
            ConciliacaoPedido.etapa.in_([x.strip() for x in etapa.split(",") if x.strip()])
        )
    if q:
        termo = f"%{q.strip()}%"
        conds.append(
            or_(
                ConciliacaoPedido.pedido_bling.ilike(termo),
                ConciliacaoPedido.numeroloja.ilike(termo),
                ConciliacaoPedido.pack_id.ilike(termo),
            )
        )
    return conds


# M-760 (11/12/2026): o nome da conta que a Conciliação MOSTRA (menu Conta, título, coluna Conta,
# "conta X" no topo) vem de Cadastros › Contas (store_info.account_name), das ativas E das
# arquivadas, sem o "(plataforma)" no fim — a aba já diz a plataforma. Regra do dono: "o certo é
# mostrar a plataforma pela cadastro → conta"; a conta que chegou e não existe mais no DaVinci
# está arquivada, e os dados ficam. A Conta é achada pela integração da loja (nome + plataforma da
# integração = nome + plataforma da Conta, sem diferenciar maiúscula nem espaço; mercadolivre =
# ml) ou, na loja sem integração de verdade (a âncora da Temu, sem nome pra casar), pelo código da
# loja no Bling (bling_loja = bling_store_id), como na M-759. Conta ativa vale antes da arquivada;
# loja que não casa, ou que casa com duas Contas de nomes diferentes, fica com o nome de hoje (não
# se adivinha). Só muda o que se mostra: a chave (`conta`, integration_id, ?loja=, /lojas/{conta}),
# os dados, os vínculos e o recálculo ficam como estão.
_PLATAFORMA_DA_CONTA = {"mercadolivre": "ml"}


def _chave_da_conta(valor: Any) -> str:
    return "".join(str(valor or "").casefold().split())


def _plataforma_da_conta(valor: Any) -> str:
    chave = _chave_da_conta(getattr(valor, "value", valor))
    return _PLATAFORMA_DA_CONTA.get(chave, chave)


def _nome_unico(achadas: tuple[set[str], set[str]] | None) -> str | None:
    """O nome da Conta achada: a ativa antes da arquivada; duas de nomes diferentes = nenhum."""
    for nomes in achadas or ():
        if nomes:
            return next(iter(nomes)) if len(nomes) == 1 else None
    return None


async def nomes_das_contas(
    session: AsyncSession, lojas: Sequence[ConciliacaoLoja]
) -> dict[UUID, str]:
    """integration_id da loja → o nome da Conta em Cadastros › Contas (só as que casam)."""
    if not lojas:
        return {}
    integracoes = {
        iid: (nome, plat)
        for iid, nome, plat in (
            await session.execute(
                select(Integration.id, Integration.name, Integration.platform).where(
                    Integration.id.in_([loja.integration_id for loja in lojas])
                )
            )
        ).all()
    }
    por_nome: dict[tuple[str, str], tuple[set[str], set[str]]] = {}
    por_codigo: dict[tuple[str, str], tuple[set[str], set[str]]] = {}
    for nome, plat, codigo, arquivada_em in (
        await session.execute(
            select(
                StoreInfo.account_name,
                StoreInfo.platform,
                StoreInfo.bling_store_id,
                StoreInfo.archived_at,
            )
        )
    ).all():
        nome = (nome or "").strip()
        if not nome:
            continue
        plataforma = _plataforma_da_conta(plat)
        lado = 1 if arquivada_em is not None else 0
        por_nome.setdefault((plataforma, _chave_da_conta(nome)), (set(), set()))[lado].add(nome)
        if (codigo or "").strip():
            por_codigo.setdefault((plataforma, codigo.strip()), (set(), set()))[lado].add(nome)
    saida: dict[UUID, str] = {}
    for loja in lojas:
        nome_integ, plat_integ = integracoes.get(loja.integration_id, (None, None))
        achado = None
        if _chave_da_conta(nome_integ):
            achado = _nome_unico(
                por_nome.get((_plataforma_da_conta(plat_integ), _chave_da_conta(nome_integ)))
            )
        if achado is None and (loja.bling_loja or "").strip():
            achado = _nome_unico(
                por_codigo.get((_plataforma_da_conta(loja.platform), loja.bling_loja.strip()))
            )
        if achado:
            saida[loja.integration_id] = achado
    return saida


@router.get("/lojas")
async def listar_lojas(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_PERM_PAINEL)],
) -> dict[str, Any]:
    lojas = await lojas_ativas(session)
    nomes = await nomes_das_contas(session, lojas)
    return {
        "lojas": [
            {
                "conta": loja.conta,
                # M-760: o nome que a tela mostra (Cadastros › Contas); `conta` continua a chave
                "nome": nomes.get(loja.integration_id, loja.conta),
                "integration_id": str(loja.integration_id),
                "platform": getattr(loja.platform, "value", loja.platform),
                "inicio": loja.inicio.isoformat(),
                "ultimo_extrato_em": loja.ultimo_extrato_em.isoformat()
                if loja.ultimo_extrato_em
                else None,
                "ultimo_fatura_em": loja.ultimo_fatura_em.isoformat()
                if loja.ultimo_fatura_em
                else None,
                "ultimo_recalculo_em": loja.ultimo_recalculo_em.isoformat()
                if loja.ultimo_recalculo_em
                else None,
                "ultimo_erro": loja.ultimo_erro,
                "modo_extrato": loja.modo_extrato,
            }
            for loja in lojas
        ]
    }


# 16/10, revisão: tetos do envio de arquivo (bytes) — o corpo inteiro do script e o
# arquivo em si, lido em pedaços
_UPLOAD_TETO_CORPO = 20 * 1024 * 1024
_UPLOAD_TETO_ARQUIVO = 5_000_000
_UPLOAD_PEDACO = 1 << 20


async def _ler_arquivo_com_teto(arquivo: UploadFileBruto) -> bytes:
    """Lê em pedaços e desiste no teto (413) em vez de carregar tudo na memória."""
    partes: list[bytes] = []
    lido = 0
    while True:
        pedaco = await arquivo.read(_UPLOAD_PEDACO)
        if not pedaco:
            break
        lido += len(pedaco)
        if lido > _UPLOAD_TETO_ARQUIVO:
            raise HTTPException(
                status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail={"code": "arquivo_grande"}
            )
        partes.append(pedaco)
    return b"".join(partes)


async def _travar_loja(session: AsyncSession, integration_id: UUID) -> None:
    """Clique que recalcula entra na trava da loja (16/10, revisão): a rodada no meio do
    caminho responde 409 em vez de 500 ou de sobrescrever o vínculo da pessoa."""
    try:
        await trava_da_loja(session, integration_id)
    except RodadaEmAndamentoError as e:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": "rodada_em_andamento",
                "mensagem": "rodada em andamento, tente em instantes",
            },
        ) from e


async def _amazon_upload_corpo(
    session: AsyncSession, loja: str, arquivo: UploadFileBruto
) -> dict[str, Any]:
    from app.services.conciliacao_amazon_csv import ingerir_csv_amazon

    alvo = await _loja_ou_404(session, loja, escrita=True)
    plataforma = getattr(alvo.platform, "value", str(alvo.platform))
    if plataforma != "amazon" or alvo.modo_extrato != "upload":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={"code": "loja_nao_e_upload", "mensagem": "esta conta é lida pela API"},
        )
    dados = await _ler_arquivo_com_teto(arquivo)
    try:
        texto = dados.decode("utf-8-sig")
    except UnicodeDecodeError:
        texto = dados.decode("latin-1")
    await _travar_loja(session, alvo.integration_id)
    try:
        stats = await ingerir_csv_amazon(session, alvo, texto)
    except ValueError as e:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "csv_invalido", "mensagem": str(e)},
        ) from e
    recalculo = await recalcular_loja(session, alvo)
    await session.commit()
    return {"loja": alvo.conta, "arquivo": arquivo.filename, **stats, "recalculo": recalculo}


@router.post("/amazon/upload")
async def amazon_upload(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_PERM_PAINEL_EDIT)],
    loja: Annotated[str, Form()],
    arquivo: Annotated[UploadFile, File()],
) -> dict[str, Any]:
    """Transações da Amazon por arquivo (loja com `modo_extrato = upload`, 16/10: KFA).
    O CSV é o de Pagamentos › Visualizar transações › Fazer download, com "Todos os
    tipos de conta" e o período escolhido (no máximo 600 transações por arquivo)."""
    return await _amazon_upload_corpo(session, loja, arquivo)


@router.post("/amazon/upload/script")
async def amazon_upload_pelo_script(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    x_upload_chave: Annotated[str | None, Header()] = None,
    x_agent_token: Annotated[str | None, Header()] = None,
) -> dict[str, Any]:
    """O mesmo envio, feito pelo script do Mac (sem ninguém logado): a chave gerada em
    "Gerar chave pro script" vai no header X-Upload-Chave. O executor do Mac mini usa o
    X-Agent-Token dele (o mesmo da Logística).

    16/10, revisão: a chave é conferida ANTES de ler o corpo (rota sem login não lê o
    arquivo de quem não tem a chave) e o corpo tem teto (`_UPLOAD_TETO_CORPO` → 413).
    Por isso o formulário é lido à mão (`request.form()`) depois da chave."""
    import secrets as _secrets

    from app.config import get_settings
    from app.services.conciliacao_amazon_csv import chave_upload_valida

    esperado = get_settings().marketing_agent_token
    pelo_agente = bool(
        esperado and x_agent_token and _secrets.compare_digest(x_agent_token, esperado)
    )
    if not pelo_agente and not await chave_upload_valida(session, x_upload_chave):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail={"code": "chave_invalida"})
    try:
        tamanho = int(request.headers.get("content-length") or 0)
    except ValueError:
        tamanho = 0
    if tamanho > _UPLOAD_TETO_CORPO:
        raise HTTPException(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail={"code": "arquivo_grande"}
        )
    form = await request.form()
    loja = form.get("loja")
    arquivo = form.get("arquivo")
    if not isinstance(loja, str) or not isinstance(arquivo, UploadFileBruto):
        raise HTTPException(
            422, detail={"code": "formulario_invalido", "mensagem": "informe a conta e o arquivo"}
        )
    return await _amazon_upload_corpo(session, loja, arquivo)


@router.post("/lojas/{conta}/buscar-transacoes")
async def amazon_buscar_transacoes(
    conta: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_PERM_PAINEL_EDIT)],
) -> dict[str, Any]:
    """Botão ⟳ da loja por arquivo (16/10): pede ao robô do Mac mini pra baixar o CSV
    da Amazon e enviar. Fica na fila do robô da Logística (ação amazon_transacoes_csv).
    Loja da Temu (17/11): o mesmo botão pede a leitura da tela (ação temu_extrato)."""
    from app.services import logistica_robo
    from app.services.conciliacao_amazon_csv import enfileirar_busca_csv

    alvo = await _loja_ou_404(session, conta, escrita=True)
    if alvo.modo_extrato != "upload":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={"code": "loja_nao_e_upload", "mensagem": "esta conta é lida pela API"},
        )
    from app.services.conciliacao_temu import e_loja_temu_por_robo, enfileirar_leitura

    if e_loja_temu_por_robo(alvo):
        # 17/11: a Temu também entra pelo robô do mini, mas lendo a tela (não é o CSV)
        cmd, novo = await enfileirar_leitura(session, alvo, user_id=user.id)
    else:
        cmd, novo = await enfileirar_busca_csv(session, alvo, user_id=user.id)
    await session.commit()
    visto = await logistica_robo.ultimo_heartbeat(session)
    return {
        "conta": alvo.conta,
        "comando_id": str(cmd.id),
        "enfileirado": novo,
        "robo_visto_em": visto.last_seen_at.isoformat() if visto and visto.last_seen_at else None,
        # pedido que já estava na fila: desde quando e se o robô já pegou (17/11 — um
        # executor sem a ação nova nunca pega, e o aviso dizia só "já está na fila")
        "na_fila_desde": cmd.created_at.isoformat() if cmd.created_at else None,
        "comando_status": cmd.status,
    }


_TEMU_TETO_CORPO = 5 * 1024 * 1024


@router.post("/temu/leitura")
async def temu_leitura_do_robo(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    x_agent_token: Annotated[str | None, Header()] = None,
) -> dict[str, Any]:
    """Leitura da tela da Temu enviada pelo executor do Mac mini (17/11, piloto na Eron):
    saldo, linhas de Extratos, previsto de Pedidos não processados e saques, em JSON. Só
    o X-Agent-Token do executor entra (o mesmo da Logística), conferido ANTES de ler o
    corpo. Leitura incompleta (a tela tem mais linhas do que vieram) é recusada inteira:
    o saldo depois de cada linha depende de todas."""
    import json as _json
    import secrets as _secrets

    from app.config import get_settings
    from app.services.conciliacao_jobs import fechar_dias_prontos
    from app.services.conciliacao_temu import (
        LeituraInvalidaError,
        e_loja_temu_por_robo,
        ingerir_leitura,
    )

    esperado = get_settings().marketing_agent_token
    if not (esperado and x_agent_token and _secrets.compare_digest(x_agent_token, esperado)):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail={"code": "token_invalido"})
    try:
        tamanho = int(request.headers.get("content-length") or 0)
    except ValueError:
        tamanho = 0
    if tamanho > _TEMU_TETO_CORPO:
        raise HTTPException(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail={"code": "leitura_grande"}
        )
    corpo = await request.body()
    if len(corpo) > _TEMU_TETO_CORPO:
        raise HTTPException(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail={"code": "leitura_grande"}
        )
    try:
        leitura = _json.loads(corpo)
    except ValueError as e:
        raise HTTPException(
            422, detail={"code": "leitura_invalida", "mensagem": "o corpo não é JSON"}
        ) from e
    if not isinstance(leitura, dict) or not isinstance(leitura.get("loja"), str):
        raise HTTPException(
            422, detail={"code": "leitura_invalida", "mensagem": "informe a conta"}
        )
    alvo = await _loja_ou_404(session, leitura["loja"], escrita=True)
    if not e_loja_temu_por_robo(alvo):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={"code": "loja_nao_e_temu", "mensagem": "esta conta não é lida pela tela"},
        )
    await _travar_loja(session, alvo.integration_id)
    try:
        stats = await ingerir_leitura(session, alvo, leitura)
    except LeituraInvalidaError as e:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "leitura_invalida", "mensagem": str(e)},
        ) from e
    recalculo = await recalcular_loja(session, alvo)
    # a rodada da manhã corre antes de o robô chegar: sem fechar aqui, o dia de ontem só
    # fecharia na rodada de amanhã (mesma regra do botão "Fechar o dia")
    dias = await fechar_dias_prontos(session, alvo)
    await session.commit()
    return {"loja": alvo.conta, **stats, "recalculo": recalculo, "dias": dias}


@router.get("/amazon/upload/chave")
async def amazon_upload_chave_situacao(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_PERM_PAINEL_EDIT)],
) -> dict[str, Any]:
    from app.services.conciliacao_amazon_csv import situacao_chave_upload

    return await situacao_chave_upload(session)


@router.post("/amazon/upload/chave")
async def amazon_upload_chave_gerar(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_PERM_PAINEL_EDIT)],
) -> dict[str, Any]:
    """Gera (ou troca) a chave do script. Aparece UMA vez; a anterior deixa de valer."""
    from app.services.conciliacao_amazon_csv import gerar_chave_upload

    chave = await gerar_chave_upload(session, por=getattr(user, "name", None) or str(user.id))
    await session.commit()
    return {"chave": chave}


def _sem_desfeita_ml(coluna: Any) -> Any:
    """Para os totais: a venda do ML desfeita mostra a conta que tinha na linha dela, mas
    o ML devolveu tarifa e frete e nada mais vai entrar — fora da soma, como sempre foi."""
    ped = ConciliacaoPedido
    desfeita = (ped.platform == IntegrationPlatform.ML) & (ped.venda_estorno >= ped.venda_valor)
    return sa_case((desfeita, 0), else_=coluna)


@router.get("/pedidos")
async def listar_pedidos(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_PERM_PAINEL)],
    loja: str | None = None,
    plataforma: str | None = None,
    de: date | None = None,
    ate: date | None = None,
    data: Annotated[str, Query(pattern="^(pedido|liberacao)$")] = "pedido",
    situacao: str | None = None,
    etapa: str | None = None,
    q: str | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=500)] = 100,
) -> dict[str, Any]:
    """Uma linha por pedido do Bling + os totais do filtro (os cartões e o rodapé).
    `loja=todas` (+ `plataforma`) lista todas as lojas da aba de uma vez (19/10)."""
    alvos = await _lojas_do_filtro(session, loja, plataforma)
    conds = _filtros(alvos, de=de, ate=ate, data=data, situacao=situacao, etapa=etapa, q=q)
    base = select(ConciliacaoPedido).where(*conds)
    total = (await session.execute(select(func.count()).select_from(base.subquery()))).scalar() or 0
    rows = (
        (
            await session.execute(
                base.order_by(
                    ConciliacaoPedido.data_pedido.desc().nullslast(),
                    ConciliacaoPedido.pedido_bling.desc(),
                )
                .offset((page - 1) * size)
                .limit(size)
            )
        )
        .scalars()
        .all()
    )
    ped = ConciliacaoPedido
    somas = (
        await session.execute(
            select(
                func.count(),
                func.sum(ped.venda_valor),
                func.sum(_sem_desfeita_ml(ped.venda_tarifa)),
                func.sum(_sem_desfeita_ml(ped.venda_frete)),
                func.sum(_sem_desfeita_ml(ped.venda_liquido)),
                func.sum(ped.recebido),
                func.sum(ped.dif_previsto_recebido),
                func.sum(ped.custo),
                func.sum(ped.reembolso),
                func.sum(ped.sobrou),
                # "liberado" = o dinheiro saiu do ML e FICOU. No cancelado por
                # reclamação o ML libera e tira no mesmo dia: não conta aqui.
                func.count(
                    sa_case((ped.liberado_em.isnot(None) & (ped.situacao != "cancelado"), 1))
                ),
                # 19/10 (revisão): a margem dividia o "sobrou" dos pedidos LIBERADOS pelo
                # custo de TODOS (6,27% na empresa, número sem sentido) — o custo que
                # entra na margem é só o dos pedidos que já têm "sobrou"
                func.sum(sa_case((ped.sobrou.isnot(None), ped.custo), else_=0)),
                # 19/11 (tarefa 14): rateio de despesa — o total e quantos pedidos têm
                func.sum(ped.rateio),
                func.count(ped.rateio),
            ).where(*conds)
        )
    ).one()
    por_situacao = dict(
        (
            await session.execute(
                select(ped.situacao, func.count()).where(*conds).group_by(ped.situacao)
            )
        ).all()
    )
    por_etapa = dict(
        (
            await session.execute(select(ped.etapa, func.count()).where(*conds).group_by(ped.etapa))
        ).all()
    )
    custo = somas[7] or Decimal("0")
    sobrou = somas[9] or Decimal("0")
    custo_liberados = somas[11] or Decimal("0")
    return {
        "loja": _rotulo_das_lojas(alvos, plataforma),
        "lojas": [loja.conta for loja in alvos],
        "total": total,
        "page": page,
        "size": size,
        "itens": [_pedido_out(p) for p in rows],
        "resumo": {
            "pedidos": somas[0],
            "vendido": _num(somas[1] or 0),
            "tarifas_frete": _num((somas[2] or 0) + (somas[3] or 0)),
            "previsto": _num(somas[4] or 0),
            "recebido": _num(somas[5] or 0),
            "diferenca": _num(somas[6] or 0),
            "custo": _num(custo),
            "custo_liberados": _num(custo_liberados),
            "reembolso": _num(somas[8] or 0),
            "sobrou": _num(sobrou),
            "margem": _num((sobrou / custo_liberados).quantize(Decimal("0.0001")))
            if custo_liberados > 0
            else None,
            "liberados": somas[10],
            "rateio": _num(somas[12] or 0),
            "com_rateio": somas[13],
            "por_situacao": por_situacao,
            "por_etapa": por_etapa,
        },
    }


async def _pedido_ou_404(
    session: AsyncSession, loja: ConciliacaoLoja, pedido: str
) -> ConciliacaoPedido:
    p = (
        await session.execute(
            select(ConciliacaoPedido).where(
                ConciliacaoPedido.integration_id == loja.integration_id,
                ConciliacaoPedido.pedido_bling == pedido,
            )
        )
    ).scalar_one_or_none()
    if p is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail={"code": "pedido_nao_conciliado", "pedido": pedido}
        )
    return p


@router.get("/pedidos/{pedido}")
async def raio_x(
    pedido: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_PERM_PAINEL)],
    loja: str | None = None,
) -> dict[str, Any]:
    """As quatro versões do dinheiro lado a lado + cada movimento do pedido."""
    alvo = await _loja_ou_404(session, loja)
    p = await _pedido_ou_404(session, alvo, pedido)
    chaves = {x for x in (p.numeroloja, p.pack_id) if x}
    movs = (
        (
            await session.execute(
                select(ConciliacaoMovimento)
                .where(
                    ConciliacaoMovimento.integration_id == alvo.integration_id,
                    or_(
                        ConciliacaoMovimento.pedido_bling == p.pedido_bling,
                        ConciliacaoMovimento.pedido_marketplace.in_(chaves or {"-"}),
                        ConciliacaoMovimento.pack_id.in_(chaves or {"-"}),
                    ),
                )
                .order_by(ConciliacaoMovimento.data, ConciliacaoMovimento.origem)
            )
        )
        .scalars()
        .all()
    )
    liberacoes = [m for m in movs if m.origem in ORIGENS_EXTRATO and m.tipo == "venda_liberada"]

    def _soma(attr: str, lista: list[ConciliacaoMovimento]) -> float | None:
        vals = [getattr(m, attr) for m in lista if getattr(m, attr) is not None]
        return float(abs(sum(vals, Decimal("0")))) if vals else None

    # Frete do comprador: o ML põe dentro do GROSS do pagamento o que o comprador pagou
    # de frete, e desconta o frete INTEIRO (SHIPPING_FEE); a venda guarda só a parte da
    # loja. Sem isso o Raio-X mostrava 24,45 × 55,44 e parecia erro (300415, 15/10).
    # 04/11 (305862): os juros do parcelamento pagos pelo comprador também vêm no GROSS;
    # eram lidos como frete do comprador
    bruto_extrato = _soma("bruto", liberacoes)
    venda_valor = _num(p.venda_valor)
    juros_comprador = float(juros_do_comprador(p.venda_valor, p.venda_tarifa, liberacoes))
    frete_comprador = (
        round(bruto_extrato - venda_valor - juros_comprador, 2)
        if (
            bruto_extrato is not None
            and venda_valor is not None
            and bruto_extrato - venda_valor - juros_comprador > 0.005
        )
        else 0.0
    )
    frete_extrato = _soma("frete", liberacoes)
    venda_frete = _num(p.venda_frete)
    versoes = {
        "bling": {
            "valor": _num(p.bling_total),
            "tarifa": _num(p.bling_taxacomissao),
            "frete": _num(p.bling_custofrete),
            "liquido": _num(
                (p.bling_valorbase or Decimal("0"))
                - (p.bling_custofrete or Decimal("0"))
                - (p.bling_taxacomissao or Decimal("0"))
            )
            if p.bling_valorbase is not None
            else None,
        },
        "venda": {
            "valor": venda_valor,
            "frete_comprador": frete_comprador,
            "juros_comprador": juros_comprador,
            "bruto": round(venda_valor + frete_comprador + juros_comprador, 2)
            if venda_valor is not None
            else None,
            "tarifa": _num(p.venda_tarifa),
            "frete": venda_frete,
            "frete_cobrado": round(venda_frete + frete_comprador, 2)
            if venda_frete is not None
            else None,
            "cupom": _num(p.venda_cupom),
            "estorno": _num(p.venda_estorno),
            "liquido": _num(p.venda_liquido),
            "status": p.venda_status,
        },
        "fatura": {
            "tarifa": _num(p.fatura_tarifa),
            "parcelamento": _num(p.fatura_parcelamento),
            "frete": _num(p.fatura_frete),
            "bonificacao": _num(p.fatura_bonificacao),
            "outros": _num(p.fatura_outros),
        },
        "extrato": {
            "valor": bruto_extrato,
            "frete_comprador": frete_comprador if bruto_extrato is not None else None,
            "juros_comprador": juros_comprador if bruto_extrato is not None else None,
            "produtos": round(bruto_extrato - frete_comprador - juros_comprador, 2)
            if bruto_extrato is not None
            else None,
            "tarifa": _soma("tarifa", liberacoes),
            "parcelamento": _soma("parcelamento", liberacoes),
            # 19/10: a tarifa de venda do ML inclui a taxa de parcelamento (CVVFN) — é
            # com isso que o `fee_amount` da venda se compara. Os juros pagos pelo
            # comprador entram e saem: não são tarifa da loja
            "tarifa_total": (
                round(
                    (_soma("tarifa", liberacoes) or 0.0)
                    + (_soma("parcelamento", liberacoes) or 0.0)
                    - juros_comprador,
                    2,
                )
                if (
                    _soma("tarifa", liberacoes) is not None
                    or _soma("parcelamento", liberacoes) is not None
                )
                else None
            ),
            # o que a linha tirou além de tarifa, parcelamento, frete e cupom (positivo = tirou)
            "outros_descontos": (
                round(-float(outros_descontos_do_extrato(liberacoes)), 2)
                if any(m.bruto is not None and m.origem == ORIGEM_EXTRATO for m in liberacoes)
                else None
            ),
            "frete": frete_extrato,
            "frete_liquido": round(frete_extrato - frete_comprador, 2)
            if frete_extrato is not None
            else None,
            "cupom": _soma("cupom", liberacoes),
            "liquido": _num(p.liberado_valor),
            "saidas_depois": _num(p.saidas_depois),
            "recebido": _num(p.recebido),
        },
    }
    # reserva retida do pedido (19/10): saída × volta conferidas dentro dos movimentos do
    # pedido (todos os dias dele já estão aqui)
    reserva_aberta = _flags_reserva(movs, movs)
    return {
        "pedido": _pedido_out(p),
        "versoes": versoes,
        "comparativo": _comparativo(
            p,
            versoes,
            movs,
            shopee=await _conta_shopee_do_pedido(session, p),
            tiktok=await _conta_tiktok_do_pedido(session, p, movs),
            amazon=await _conta_amazon_do_pedido(session, p, movs),
        ),
        "movimentos": [
            {**_movimento_out(m), "reserva_aberta": reserva_aberta.get(m.id)} for m in movs
        ],
        "frete_pago": await _fretes_pagos_do_pedido(session, p),
        "troca": await _troca_do_pedido(session, p),
        # 19/11 (tarefa 14): os rateios de despesa que deram parte a este pedido
        "rateios": await _rateios_do_pedido(session, p),
    }


async def _troca_do_pedido(session: AsyncSession, p: ConciliacaoPedido) -> dict[str, Any] | None:
    """Troca no ML: uma tela de venda, dois pedidos no Bling (04/11, 305862 → 306420).
    A Margem guarda em `raw.ml_troca` os pedidos novos que o ML criou; aqui os dois lados
    se acham, e a pessoa vê que o resultado da venda é a soma deles."""
    from app.models import MarketplaceOrderFinancial as Fin

    if getattr(p.platform, "value", str(p.platform)) != "ml" or not p.numeroloja:
        return None
    fin = (
        await session.execute(
            select(Fin).where(
                Fin.integration_id == p.integration_id, Fin.external_order_id == p.numeroloja
            )
        )
    ).scalar_one_or_none()
    raw = fin.raw if (fin is not None and isinstance(fin.raw, dict)) else {}
    troca = raw.get("ml_troca") if isinstance(raw.get("ml_troca"), dict) else {}
    novos = [str(x) for x in troca.get("novos_pedidos") or []]
    if novos:
        papel = "antigo"
        outro_fin = select(Fin).where(
            Fin.integration_id == p.integration_id,
            or_(Fin.external_order_id.in_(novos), Fin.raw["order"]["id"].astext.in_(novos)),
        )
    else:
        order = raw.get("order") if isinstance(raw.get("order"), dict) else {}
        order_id = order.get("id")
        if not order_id:
            return None
        papel = "novo"
        outro_fin = select(Fin).where(
            Fin.integration_id == p.integration_id,
            Fin.raw["ml_troca"]["novos_pedidos"].contains([str(order_id)]),
        )
    achado = (await session.execute(outro_fin.limit(1))).scalars().first()
    outro = None
    if achado is not None and achado.pedido_bling:
        outro = (
            await session.execute(
                select(ConciliacaoPedido).where(
                    ConciliacaoPedido.integration_id == p.integration_id,
                    ConciliacaoPedido.pedido_bling == achado.pedido_bling,
                )
            )
        ).scalar_one_or_none()
    if outro is None:
        # a troca existe, mas o outro lado ainda não entrou no painel: diz isso
        return {"papel": papel, "outro": None, "venda_inteira": None} if novos else None

    def _valor(x: ConciliacaoPedido) -> Decimal:
        return x.recebido if x.recebido is not None else (x.venda_liquido or Decimal("0"))

    return {
        "papel": papel,
        "outro": _pedido_out(outro),
        # recebido onde já entrou; onde não entrou, o previsto (a tela diz qual é qual)
        "venda_inteira": _num(_valor(p) + _valor(outro)),
        "falta_liberar": p.recebido is None or outro.recebido is None,
    }


async def _fretes_pagos_do_pedido(
    session: AsyncSession, p: ConciliacaoPedido
) -> list[dict[str, Any]]:
    """Envios do Melhor Envio casados com o pedido (bloco "Frete pago fora" do Raio-X)."""
    from app.models import ConciliacaoFretePago

    rows = (
        (
            await session.execute(
                select(ConciliacaoFretePago)
                .where(
                    ConciliacaoFretePago.integration_id == p.integration_id,
                    ConciliacaoFretePago.pedido_bling == p.pedido_bling,
                )
                .order_by(ConciliacaoFretePago.pago_em)
            )
        )
        .scalars()
        .all()
    )
    return [
        {
            "fonte": f.fonte,
            "servico": f.servico,
            "status": f.status,
            "rastreio": f.rastreio,
            "preco": _num(f.preco),
            "desconto": _num(f.desconto),
            "conferencia": _num(f.conferencia),
            "frete_pago": _num(f.frete_pago),
            "pago_em": f.pago_em.isoformat() if f.pago_em else None,
            "postado_em": f.postado_em.isoformat() if f.postado_em else None,
            "cancelado_em": f.cancelado_em.isoformat() if f.cancelado_em else None,
        }
        for f in rows
    ]


async def _conta_shopee_do_pedido(
    session: AsyncSession, p: ConciliacaoPedido
) -> dict[str, Decimal] | None:
    """A conta da Shopee (como a tela deles) a partir do escrow guardado pela Margem."""
    from app.models import MarketplaceOrderFinancial
    from app.services.conciliacao_calculo import conta_shopee

    if getattr(p.platform, "value", str(p.platform)) != "shopee" or not p.numeroloja:
        return None
    fin = (
        await session.execute(
            select(MarketplaceOrderFinancial).where(
                MarketplaceOrderFinancial.integration_id == p.integration_id,
                MarketplaceOrderFinancial.external_order_id == p.numeroloja,
            )
        )
    ).scalar_one_or_none()
    return conta_shopee(fin)


async def _conta_tiktok_do_pedido(
    session: AsyncSession, p: ConciliacaoPedido, movs: list[ConciliacaoMovimento]
) -> dict[str, Any] | None:
    """TikTok: previsto = as transações do pedido que a Margem guardou; real = as
    linhas do extrato diário que o painel leu (a mesma API, lida em horas diferentes)."""
    from app.models import MarketplaceOrderFinancial
    from app.models.conciliacao import ORIGEM_TIKTOK
    from app.services.conciliacao_calculo import conta_tiktok, conta_tiktok_de_transacoes

    if getattr(p.platform, "value", str(p.platform)) != "tiktok":
        return None
    fin = None
    if p.numeroloja:
        fin = (
            await session.execute(
                select(MarketplaceOrderFinancial).where(
                    MarketplaceOrderFinancial.integration_id == p.integration_id,
                    MarketplaceOrderFinancial.external_order_id == p.numeroloja,
                )
            )
        ).scalar_one_or_none()
    previsto = conta_tiktok(fin)
    real = conta_tiktok_de_transacoes(
        [
            m.raw
            for m in movs
            if m.origem == ORIGEM_TIKTOK and m.tipo == "venda_liberada" and isinstance(m.raw, dict)
        ]
    )
    if previsto is None and real is None:
        return None
    return {"previsto": previsto, "real": real}


async def _conta_amazon_do_pedido(
    session: AsyncSession, p: ConciliacaoPedido, movs: list[ConciliacaoMovimento]
) -> dict[str, Any] | None:
    """Amazon: previsto = transações do pedido que a Margem guardou; real = as linhas
    das Transações que o painel leu (a mesma API, lida em horas diferentes)."""
    from app.models import MarketplaceOrderFinancial
    from app.models.conciliacao import ORIGEM_AMAZON
    from app.services.conciliacao_calculo import conta_amazon, conta_amazon_de_transacoes

    if getattr(p.platform, "value", str(p.platform)) != "amazon":
        return None
    fin = None
    if p.numeroloja:
        fin = (
            await session.execute(
                select(MarketplaceOrderFinancial).where(
                    MarketplaceOrderFinancial.integration_id == p.integration_id,
                    MarketplaceOrderFinancial.external_order_id == p.numeroloja,
                )
            )
        ).scalar_one_or_none()
    previsto = conta_amazon(fin)
    real = conta_amazon_de_transacoes(
        [
            m.raw
            for m in movs
            if m.origem == ORIGEM_AMAZON
            and m.tipo in ("venda_liberada", "frete")
            and isinstance(m.raw, dict)
        ]
    )
    if previsto is None and real is None:
        return None
    if previsto is None:
        # loja por arquivo (KFA, 16/10): a Margem não lê a Amazon; a venda é o que o
        # próprio arquivo diz do pedido
        previsto = real
    return {"previsto": previsto, "real": real}


def _comparativo(
    p: ConciliacaoPedido,
    versoes: dict[str, Any],
    movs: list[ConciliacaoMovimento],
    *,
    shopee: dict[str, Decimal] | None = None,
    tiktok: dict[str, Any] | None = None,
    amazon: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Previsto (venda) × Real (extrato + fatura à parte) × Diferença — a leitura de
    conciliação que o Vinicius aprovou em 15/10 no lugar das três colunas."""
    v, e = versoes["venda"], versoes["extrato"]
    tem_extrato = e.get("valor") is not None

    def n(x: Any) -> float | None:
        return float(x) if x is not None else None

    # Cobranças da fatura que NÃO foram descontadas na liberação (de verdade: a fatura
    # marca o Mercado Envios como "não descontado" mesmo quando o extrato descontou).
    a_parte = 0.0
    for m in movs:
        if m.origem != "ml_fatura" or not m.debito or m.descontado_da_venda is not False:
            continue
        if m.tipo == "fatura_frete" and (e.get("frete") or 0) > 0:
            continue
        if (
            m.tipo in ("fatura_tarifa_venda", "fatura_tarifa_cobranca")
            and (e.get("tarifa") or 0) > 0
        ):
            continue
        a_parte += float(m.debito)
    a_parte = round(a_parte, 2)
    liberado = n(p.liberado_valor)
    recebido = n(p.recebido)
    # "depois" = só estornos/ajustes depois do lançamento (frete cobrado depois, como a
    # etiqueta Easy Ship, faz parte da liquidação — ver saidas_depois no cálculo)
    # calculado das linhas (não de p.saidas_depois, que fica None no cancelado): débitos
    # depois do lançamento que não são frete nem reserva
    saidas = (
        round(
            sum(
                float(m.debito or 0)
                for m in movs
                if m.origem in ORIGENS_EXTRATO
                and p.liberado_em is not None
                and m.data > p.liberado_em
                and m.tipo not in ("frete", "venda_liberada")
                and m.tipo not in TIPOS_RESERVA_SET
            ),
            2,
        )
        if liberado is not None
        else 0.0
    )
    depois = round(-saidas, 2) if (recebido is not None and liberado is not None) else None
    # A linha final compara o que a plataforma LANÇOU com o previsto; o que ficou com a
    # loja depois de estornos vai numa linha própria (15/10, Vinicius: "759,53 em cima
    # de um x tá estranho" — comparar o previsto com o líquido pós-estorno não diz nada).
    real_liquido = round(recebido - a_parte + saidas, 2) if recebido is not None else None
    ficou = round(recebido - a_parte, 2) if recebido is not None else None
    plataforma = getattr(p.platform, "value", str(p.platform))
    if plataforma == "shopee" and recebido is not None and liberado is not None:
        # 22/10 (kfa 300588): na Shopee a liberação é UMA linha (a renda do pedido, que
        # pode ser negativa); tudo o mais — compensação, ajuste, entrou ou saiu, mesmo no
        # mesmo segundo da liberação — é "depois da liberação"
        real_liquido = round(liberado, 2)
        depois = round(recebido - liberado, 2)
    frete_fora = 0.0
    if plataforma == "ml" and recebido is not None and liberado is not None:
        # 04/11 (306037, 305862): "depois" olhava só o que veio DEPOIS da hora da liberação
        # e só os débitos; a mediação do mesmo minuto e a tarifa devolvida ficavam de fora e
        # as linhas não somavam (0,00 × −626,10). Vale toda linha que não é a liberação nem
        # reserva. Assim a coluna fecha: Líquido + estornos = Ficou com a loja.
        def _saldo(m: ConciliacaoMovimento) -> float:
            return float(m.credito or 0) - float(m.debito or 0)

        do_extrato = [
            m for m in movs if m.origem in ORIGENS_EXTRATO and m.tipo not in TIPOS_RESERVA_SET
        ]
        fora_da_liberacao = sum(
            _saldo(m) for m in do_extrato if m.tipo not in ("frete", "venda_liberada")
        )
        # frete lançado em linha própria é custo da venda: entra na linha do frete
        frete_fora = round(-sum(_saldo(m) for m in do_extrato if m.tipo == "frete"), 2)
        depois = round(fora_da_liberacao, 2)
        real_liquido = round(recebido - a_parte - fora_da_liberacao, 2)

    def _fechar(linhas_: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if depois is not None and abs(depois) > 0.005:
            linhas_.append(
                {
                    "chave": "ficou",
                    "rotulo": "= Ficou com a conta (depois de estornos e ajustes)",
                    "previsto": None,
                    "real": ficou,
                    "dif": None,
                    "estilo": "bold",
                }
            )
        # 19/10 (revisão): a plataforma mudou a conta na liberação (afiliados, taxa de
        # serviço) — o previsto de antes fica visível ao lado do de agora
        antes = n(p.previsto_na_venda)
        agora_ = n(p.venda_liquido)
        if antes is not None and agora_ is not None and abs(antes - agora_) > 0.005:
            linhas_.append(
                {
                    "chave": "previsto_na_venda",
                    "rotulo": "Previsto na venda (antes de liberar) × previsto na liberação",
                    "previsto": antes,
                    "real": agora_,
                    "dif": round(agora_ - antes, 2),
                    "estilo": "muted",
                }
            )
        return linhas_

    def linha(chave, rotulo, previsto, real, *, compara=True, estilo="") -> dict[str, Any]:
        # 22/10 (Vinicius): Dif. = real − previsto, o mesmo sinal da grade — negativo é
        # recebido a menos. Era previsto − real: perda aparecia positiva ("a mais")
        dif = (
            round(real - previsto, 2)
            if (compara and previsto is not None and real is not None)
            else None
        )
        return {
            "chave": chave,
            "rotulo": rotulo,
            "previsto": previsto,
            "real": real,
            "dif": dif,
            "estilo": estilo,
        }

    if plataforma == "temu":
        # Temu (17/11): a tela dela dá um número só por pedido — o que estima pagar, lido
        # pelo robô ANTES de pagar. Real = as linhas "Pagamento da encomenda" do extrato;
        # reembolso e o que mais vier ficam na linha de baixo.
        previsto_temu = n(p.venda_liquido)
        if recebido is not None and liberado is not None:
            depois = round(recebido - liberado, 2)
        linhas_temu = [
            linha(
                "liquido",
                "Pagamento do pedido (o que a Temu estimou × o que pagou)",
                previsto_temu,
                liberado,
                estilo="bold",
            ),
            linha(
                "depois",
                "± Reembolsos e ajustes",
                0.0 if liberado is not None else None,
                depois,
                compara=False,
                estilo="muted",
            ),
        ]
        return {
            "linhas": _fechar(linhas_temu),
            "real_rotulo": "extrato da Temu",
            "comparar": p.situacao != "cancelado" and previsto_temu is not None,
            "nota": (
                "venda desfeita: as colunas mostram o que entrou e o que saiu"
                if p.situacao == "cancelado"
                else (
                    "sem previsto: a Temu pagou antes de o robô ler este pedido"
                    if previsto_temu is None and liberado is not None
                    else (
                        None
                        if liberado is not None
                        else "a Temu paga 7 dias depois da entrega; até lá não há valor recebido"
                    )
                )
            ),
            "rodape": (
                '"Previsto" é o valor estimado em Finanças › Pagamentos › Pedidos não '
                'processados da Temu; "Real" são as linhas de Extratos'
            ),
            "frete_liquido_loja": None,
        }
    if plataforma == "amazon":
        # As linhas da tela Pagamentos › Transações da Amazon (15/10, seção 24):
        # produto, frete cobrado do cliente, tarifas (comissão, Amazon for All, retenção,
        # etiqueta Easy Ship), promoção. Previsto = Margem; real = linhas lidas.
        liberou_am = recebido is not None
        prev = (amazon or {}).get("previsto")
        real_am = (amazon or {}).get("real") if liberou_am else None

        def par_am(
            chave: str,
            rotulo: str,
            campo: str,
            *,
            sinal: int = 1,
            estilo: str = "",
            so_se_tem: bool = False,
        ) -> dict[str, Any] | None:
            pv = round(float(prev[campo]) * sinal, 2) if prev is not None else None
            rl = round(float(real_am[campo]) * sinal, 2) if real_am is not None else None
            if so_se_tem and not pv and not rl:
                return None
            return linha(chave, rotulo, pv, rl, estilo=estilo)

        if prev is not None or real_am is not None:
            candidatas = [
                par_am("produtos", "Produto (custo total do produto)", "produto", estilo="bold"),
                par_am(
                    "frete_cliente", "+ Frete cobrado do cliente", "frete_cliente", so_se_tem=True
                ),
                par_am("valor", "= Valor (o que o cliente pagou)", "valor", estilo="bold"),
                par_am(
                    "promocao",
                    "− Desconto promocional da conta",
                    "promocao",
                    sinal=-1,
                    so_se_tem=True,
                ),
                par_am("comissao", "− Comissão da Amazon", "comissao", sinal=-1),
                par_am("amazon_for_all", "− Amazon for All (1,5%)", "amazon_for_all", sinal=-1),
                par_am(
                    "retencao",
                    "− Retenção sobre o frete",
                    "retencao_frete",
                    sinal=-1,
                    so_se_tem=True,
                ),
                par_am(
                    "etiqueta", "− Etiqueta Easy Ship (DBA)", "etiqueta", sinal=-1, so_se_tem=True
                ),
                par_am(
                    "outras_tarifas", "− Outras tarifas", "outras_tarifas", sinal=-1, so_se_tem=True
                ),
                par_am("outros", "± Outros", "outros", so_se_tem=True),
                linha(
                    "depois",
                    "± Depois do lançamento (estornos, ajustes)",
                    0.0 if tem_extrato else None,
                    depois,
                    compara=False,
                    estilo="muted",
                ),
                linha(
                    "liquido",
                    "= Total do pedido (o que a Amazon paga)",
                    round(float(prev["liquido"]), 2) if prev is not None else n(v.get("liquido")),
                    real_liquido,
                    estilo="bold",
                ),
            ]
            linhas = [x for x in candidatas if x is not None]
        else:
            linhas = [
                linha("produtos", "Produto", n(v.get("valor")), None),
                linha("tarifa", "− Tarifas da Amazon", n(v.get("tarifa")), None),
                linha("frete", "± Frete (etiqueta / frete cobrado)", n(v.get("frete")), None),
                linha(
                    "depois",
                    "± Depois do lançamento (estornos, ajustes)",
                    0.0 if tem_extrato else None,
                    depois,
                    compara=False,
                    estilo="muted",
                ),
                linha(
                    "liquido", "= Total do pedido", n(v.get("liquido")), real_liquido, estilo="bold"
                ),
            ]
        return {
            "linhas": _fechar(linhas),
            "real_rotulo": "transações da Amazon",
            "comparar": p.situacao != "cancelado",
            "nota": (
                "venda desfeita: as colunas mostram o que entrou e o que saiu"
                if p.situacao == "cancelado"
                else (
                    None
                    if liberou_am
                    else "a Amazon lança o pedido 3 a 4 dias depois do envio; até lá não há valor"
                )
            ),
            "rodape": (
                "as mesmas colunas de Pagamentos › Transações da Amazon · o valor fica preso na "
                "reserva até ~7 dias depois da entrega e sai no repasse de 14 dias"
            ),
            "frete_liquido_loja": None,
        }
    if plataforma == "tiktok":
        # A TikTok fecha a conta do pedido no extrato diário em que liquida, campo a
        # campo (15/10, Mini). Previsto = as transações que a Margem guardou; real = as
        # linhas do extrato que o painel leu. Até liquidar, só a estimativa da Central.
        liberou_tt = recebido is not None
        prev = (tiktok or {}).get("previsto")
        real_tt = (tiktok or {}).get("real") if liberou_tt else None

        def par(
            chave: str,
            rotulo: str,
            campo: str,
            *,
            sinal: int = 1,
            estilo: str = "",
            so_se_tem: bool = False,
        ) -> dict[str, Any] | None:
            pv = round(float(prev[campo]) * sinal, 2) if prev is not None else None
            rl = round(float(real_tt[campo]) * sinal, 2) if real_tt is not None else None
            if so_se_tem and not pv and not rl:
                return None
            return linha(chave, rotulo, pv, rl, estilo=estilo)

        if prev is not None or real_tt is not None:
            candidatas = [
                par("vendas", "Vendas brutas (preço de tabela)", "vendas_brutas", estilo="muted"),
                par("desconto", "− Desconto da conta", "desconto_loja", sinal=-1, estilo="muted"),
                par(
                    "produtos", "= Produtos após desconto da conta", "apos_desconto", estilo="bold"
                ),
                par(
                    "subsidio",
                    "± Subsídio da TikTok e outros na receita",
                    "outros_receita",
                    estilo="muted",
                ),
                par("receita", "= Receita", "receita", estilo="bold"),
                par("comissao", "− Comissão da TikTok", "comissao", sinal=-1),
                par("taxa", "− Taxa de transação", "taxa_transacao", sinal=-1),
                par("afiliados", "− Afiliados", "afiliados", sinal=-1),
                par("outras_taxas", "− Outras taxas", "outras_taxas", sinal=-1, so_se_tem=True),
                par("frete", "± Frete (parte da conta)", "frete", sinal=-1),
                par("ajustes", "± Ajustes da TikTok", "ajustes", so_se_tem=True),
                par("outros", "± Outros", "outros", so_se_tem=True),
                linha(
                    "depois",
                    "± Depois da liquidação (estornos, ajustes)",
                    0.0 if tem_extrato else None,
                    depois,
                    compara=False,
                    estilo="muted",
                ),
                linha(
                    "liquido",
                    "= Liquidação do pedido",
                    round(float(prev["liquido"]), 2) if prev is not None else n(v.get("liquido")),
                    real_liquido,
                    estilo="bold",
                ),
            ]
            linhas = [x for x in candidatas if x is not None]
        else:
            linhas = [
                linha("produtos", "Produtos (após desconto da conta)", n(v.get("valor")), None),
                linha("tarifa", "− Taxas da TikTok", n(v.get("tarifa")), None),
                linha("frete", "± Frete (parte da conta)", n(v.get("frete")), None),
                linha(
                    "depois",
                    "± Depois da liquidação (estornos, ajustes)",
                    0.0 if tem_extrato else None,
                    depois,
                    compara=False,
                    estilo="muted",
                ),
                linha(
                    "liquido",
                    "= Liquidação do pedido",
                    n(v.get("liquido")),
                    real_liquido,
                    estilo="bold",
                ),
            ]
        return {
            "linhas": _fechar(linhas),
            "real_rotulo": "extrato diário da TikTok",
            "comparar": p.situacao != "cancelado",
            "nota": (
                "venda desfeita: as colunas mostram o que entrou e o que saiu"
                if p.situacao == "cancelado"
                else (
                    None
                    if liberou_tt
                    else (
                        "a TikTok fecha a conta do pedido no extrato do dia em que liquida; "
                        "até lá só a estimativa da Central do Vendedor"
                    )
                )
            ),
            "rodape": (
                "as linhas do extrato da TikTok por pedido (Finanças › Extratos) · "
                '"Liquidação" real é o que entrou no extrato diário e foi repassado pro banco'
            ),
            "frete_liquido_loja": None,
        }
    if plataforma == "shopee":
        # A carteira só traz o líquido. A abertura REAL (tarifa, frete, cupom) é o
        # escrow que a Shopee fecha na liberação — o robô relê na hora de liberar, e
        # é isso que a Margem guarda. Até liberar, só existe o previsto.
        liberou = recebido is not None

        def real(x: Any) -> float | None:
            return n(x) if liberou else None

        if shopee is not None:
            # As mesmas linhas de "Informações de Pagamento › Exibir Detalhes de Renda"
            # da Shopee, pra comparar linha a linha (15/10, pedido 301438).
            sh = {k: float(x) for k, x in shopee.items()}
            # 03/11 (Vinicius, vortan 306115): o Previsto é a conta como estava na venda
            # (guardada antes de liberar); o Real, a que a Shopee fechou na liberação
            na_venda = conta_de_texto(p.conta_na_venda) if liberou else None
            if na_venda is not None and not so_cobrancas_mudaram(na_venda, shopee):
                na_venda = None  # devolução/reembolso: o previsto é a conta da liberação
            pv = {k: float(x) for k, x in na_venda.items()} if na_venda else sh
            linhas = [
                linha("preco", "Preço de venda", pv.get("preco"), real(sh["preco"])),
                linha(
                    "subsidio",
                    "− Subsídio da Shopee no produto",
                    pv.get("subsidio"),
                    real(sh["subsidio"]),
                    estilo="muted",
                ),
                linha(
                    "produtos",
                    "= Subtotal dos produtos",
                    pv.get("subtotal_produtos"),
                    real(sh["subtotal_produtos"]),
                    estilo="bold",
                ),
                linha(
                    "frete",
                    "± Subtotal de frete (parte da conta)",
                    pv.get("frete_loja"),
                    real(sh["frete_loja"]),
                ),
                linha(
                    "cupom", "− Cupons e descontos da conta", pv.get("cupons"), real(sh["cupons"])
                ),
                linha(
                    "tarifa",
                    "− Taxas e encargos (comissão, serviço, transação)",
                    pv.get("taxas"),
                    real(sh["taxas"]),
                ),
                linha("afiliados", "− Afiliados", pv.get("afiliados"), real(sh["afiliados"])),
                linha(
                    "depois",
                    "± Depois da liberação (estornos, ajustes)",
                    0.0 if tem_extrato else None,
                    depois,
                    compara=False,
                    estilo="muted",
                ),
                linha("liquido", "= Renda do pedido", pv.get("renda"), real_liquido, estilo="bold"),
            ]
            return {
                "linhas": _fechar(linhas),
                "real_rotulo": "escrow na liberação + carteira",
                "comparar": p.situacao != "cancelado",
                "nota": (
                    "venda desfeita: as colunas mostram o que entrou e o que saiu"
                    if p.situacao == "cancelado"
                    else (
                        None
                        if liberou
                        else (
                            "a Shopee fecha a conta da venda na liberação; "
                            "até lá só existe o previsto"
                        )
                    )
                ),
                "rodape": (
                    'as mesmas linhas de "Informações de Pagamento › Detalhes de Renda" '
                    "da Shopee · "
                    + (
                        "previsto = a conta como estava na venda, real = a que a Shopee "
                        "fechou na liberação · "
                        if na_venda
                        else ""
                    )
                    + '"Renda do pedido" real é o que a carteira pagou'
                ),
                "frete_liquido_loja": None,
            }
        linhas = [
            linha("produtos", "Produtos (preço da venda)", n(v.get("valor")), real(v.get("valor"))),
            linha(
                "tarifa",
                "− Tarifas da Shopee (comissão, serviço, transação)",
                n(v.get("tarifa")),
                real(v.get("tarifa")),
            ),
            linha("frete", "− Frete (parte da conta)", n(v.get("frete")), real(v.get("frete"))),
            linha("cupom", "− Cupom / desconto da conta", n(v.get("cupom")), real(v.get("cupom"))),
            linha(
                "depois",
                "± Depois da liberação (estornos, ajustes)",
                0.0 if tem_extrato else None,
                depois,
                compara=False,
                estilo="muted",
            ),
            linha("liquido", "= Líquido", n(v.get("liquido")), real_liquido, estilo="bold"),
        ]
        return {
            "linhas": _fechar(linhas),
            "real_rotulo": "escrow na liberação + carteira",
            "comparar": p.situacao != "cancelado",
            "nota": (
                "venda desfeita: as colunas mostram o que entrou e o que saiu"
                if p.situacao == "cancelado"
                else (
                    None
                    if liberou
                    else "a Shopee fecha a conta da venda na liberação; até lá só existe o previsto"
                )
            ),
            "rodape": (
                "a carteira da Shopee só traz o líquido; a abertura real é o escrow que a "
                "Shopee fecha na liberação (o robô relê na hora) · o líquido real é o que a "
                "carteira pagou"
            ),
            "frete_liquido_loja": None,
        }
    fc = n(v.get("frete_comprador")) or 0.0
    juros = n(v.get("juros_comprador")) or 0.0
    juros_real = n(e.get("juros_comprador"))
    # taxa de parcelamento que a LOJA paga: o que sobra tirando os juros do comprador
    parcelamento_loja = (
        round(e["parcelamento"] - juros, 2) if e.get("parcelamento") is not None else None
    )
    frete_real = n(e.get("frete"))
    if frete_fora:
        frete_real = round((frete_real or 0.0) + frete_fora, 2)
    linhas = [
        linha("produtos", "Produtos (preço da venda)", n(v.get("valor")), n(e.get("produtos"))),
        linha(
            "frete_comprador",
            "+ Frete pago pelo comprador",
            fc,
            n(e.get("frete_comprador")),
            compara=False,
            estilo="muted",
        ),
        linha(
            "juros",
            "+ Juros do parcelamento (pagos pelo comprador)",
            juros,
            juros_real,
            compara=False,
            estilo="muted",
        ),
        linha(
            "total",
            "= Total pago pelo comprador",
            n(v.get("bruto")),
            n(e.get("valor")),
            estilo="bold",
        ),
        # 19/10 (marquezini 301744): a tarifa do ML inclui a taxa de parcelamento — comparar
        # só o MP_FEE dizia "cobrou a menos" num pedido recebido a menos
        linha(
            "tarifa",
            "− Tarifa de venda",
            n(v.get("tarifa")),
            n(e.get("tarifa_total")),
        ),
        linha(
            "parcelamento",
            "dos quais taxa de parcelamento da conta",
            None,
            parcelamento_loja,
            compara=False,
            estilo="muted",
        ),
        linha(
            "juros_saida",
            "− Juros repassados ao ML (entram e saem)",
            juros,
            juros_real,
            compara=False,
            estilo="muted",
        ),
        linha(
            "frete",
            "− Frete Mercado Envios (inteiro)",
            n(v.get("frete_cobrado")),
            frete_real,
        ),
        linha("cupom", "− Cupom da conta", n(v.get("cupom")), n(e.get("cupom"))),
        linha(
            "outros_descontos",
            "− Outros descontos no extrato (impostos, taxas avulsas — "
            "ex.: divergência de dimensões)",
            0.0 if e.get("outros_descontos") is not None else None,
            n(e.get("outros_descontos")),
        ),
        linha(
            "a_parte",
            "− Cobranças à parte na fatura",
            None,
            a_parte if tem_extrato else None,
            compara=False,
            estilo="muted",
        ),
        linha("liquido", "= Líquido", n(v.get("liquido")), real_liquido, estilo="bold"),
        # 04/11: abaixo do Líquido, pra coluna somar de cima a baixo — o Líquido é o que o
        # ML lançou; o "Ficou com a loja" vem logo depois, já com os estornos
        linha(
            "depois",
            "± Estornos e mediações",
            0.0 if tem_extrato else None,
            depois,
            compara=False,
            estilo="muted",
        ),
    ]
    if fc <= 0.005:
        linhas = [x for x in linhas if x["chave"] != "frete_comprador"]
    if juros <= 0.005:
        linhas = [x for x in linhas if x["chave"] not in ("juros", "juros_saida")]
    if fc <= 0.005 and juros <= 0.005:
        linhas = [x for x in linhas if x["chave"] != "total"]
    if plataforma != "ml":
        linhas = [x for x in linhas if x["chave"] != "a_parte"]
    if not (e.get("outros_descontos") and abs(e["outros_descontos"]) > 0.005):
        linhas = [x for x in linhas if x["chave"] != "outros_descontos"]
    if not (parcelamento_loja and abs(parcelamento_loja) > 0.005):
        linhas = [x for x in linhas if x["chave"] != "parcelamento"]
    fl = n(v.get("frete"))
    # venda desfeita: a Margem zera. Com a conta original guardada, previsto × real vale;
    # sem ela (leitura antiga) o previsto é zero e comparar só pinta tudo de vermelho
    estorno, valor_venda = n(v.get("estorno")) or 0.0, n(v.get("valor")) or 0.0
    desfeita = valor_venda > 0 and estorno >= valor_venda - 0.005
    sem_conta_original = desfeita and not n(v.get("liquido"))
    return {
        "linhas": _fechar(linhas),
        "real_rotulo": "extrato + fatura",
        "rodape": (
            (
                f"frete líquido pra conta {fl:.2f} (frete inteiro − o que o comprador pagou) · "
                if fl is not None
                else ""
            )
            + '"Real" é o extrato do Mercado Pago mais o que a fatura cobra à parte'
        ),
        "comparar": p.situacao != "cancelado" and not sem_conta_original,
        "nota": (
            "venda desfeita: as colunas mostram o que entrou e o que saiu, não há previsto a cobrar"
            if p.situacao == "cancelado" or sem_conta_original
            else (
                "venda desfeita: o previsto é a conta que ela tinha; o que voltou está em "
                "Estornos e mediações"
                if desfeita
                else None
            )
        ),
        "frete_liquido_loja": n(v.get("frete")),
    }


class PedidoPatch(BaseModel):
    loja: str | None = None
    observacao: str | None = Field(default=None, max_length=2000)
    conferido: bool | None = None
    # 23/11: com o conferido — o que está esperando (opcional) e quando olhar de novo
    # (padrão: daqui a CONFERIDO_DIAS_PADRAO dias)
    conferido_motivo: str | None = Field(default=None, max_length=300)
    conferido_ate: date | None = None
    # "finalizado" (à mão, com motivo quando teve pendência) ou "reaberto".
    etapa: str | None = Field(default=None, pattern="^(finalizado|reaberto)$")
    etapa_motivo: str | None = Field(default=None, max_length=500)
    # 22/10 (Vinicius): ao finalizar, manter ou zerar o custo do produto (produto que
    # voltou pro estoque). true zera com motivo; false desfaz (o custo volta pela regra).
    zerar_custo: bool | None = None
    custo_motivo: str | None = Field(default=None, max_length=500)


@router.patch("/pedidos/{pedido}")
async def marcar_pedido(
    pedido: str,
    body: PedidoPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_PERM_PAINEL_EDIT)],
) -> dict[str, Any]:
    alvo = await _loja_ou_404(session, body.loja, escrita=True)
    if body.zerar_custo is not None:
        # 19/11 (tarefa 14, revisão): zerar/devolver o custo grava o Sobrou com a parte do
        # rateio — fica em fila com ratear/desfazer/rodada e lê o pedido DEPOIS da trava
        # (senão um desfazer no meio deixava o Sobrou com a parte que já não existe; no
        # pedido que saiu da loja, para sempre). Observação/conferido não esperam.
        await _travar_loja(session, alvo.integration_id)
    p = await _pedido_ou_404(session, alvo, pedido)
    agora = datetime.now(UTC)
    quem = nome_do_usuario(user)[:120]
    if body.observacao is not None:
        p.observacao = body.observacao.strip() or None
    if body.conferido is not None:
        hoje = agora.astimezone(_BRT).date()
        if body.conferido and body.conferido_ate is not None and body.conferido_ate <= hoje:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={
                    "code": "data_de_volta_no_passado",
                    "mensagem": "a data de olhar de novo tem que ser depois de hoje",
                },
            )
        p.conferido_em = agora if body.conferido else None
        p.conferido_por = quem if body.conferido else None
        p.conferido_motivo = (
            ((body.conferido_motivo or "").strip() or None) if body.conferido else None
        )
        p.conferido_ate = (
            (body.conferido_ate or hoje + timedelta(days=CONFERIDO_DIAS_PADRAO))
            if body.conferido
            else None
        )
        p.conferido_foto = None  # a foto sai no fim, depois de custo e etapa desta chamada
    if body.zerar_custo is not None:
        await _zerar_custo(session, alvo, p, body, quem, agora)
    if body.etapa == "finalizado":
        if p.situacao not in ("bateu", "cancelado") and not (body.etapa_motivo or "").strip():
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={
                    "code": "motivo_obrigatorio",
                    "mensagem": "pra finalizar com pendência, diga o motivo",
                },
            )
        p.etapa = "finalizado"
        p.etapa_em = agora
        p.etapa_por = quem
        p.etapa_motivo = (body.etapa_motivo or "").strip() or None
    elif body.etapa == "reaberto":
        p.etapa = "reaberto"
        p.etapa_em = agora
        p.etapa_por = quem
        p.etapa_motivo = (body.etapa_motivo or "").strip() or "reaberto à mão"
    if body.conferido:
        p.conferido_foto = _foto_do_pedido(p)
    await session.commit()
    await session.refresh(p)
    return {"pedido": _pedido_out(p)}


async def _zerar_custo(
    session: AsyncSession,
    loja: ConciliacaoLoja,
    p: ConciliacaoPedido,
    body: PedidoPatch,
    quem: str,
    agora: datetime,
) -> None:
    """Zera (ou devolve) o custo do produto no Sobrou, na hora — o recálculo respeita."""
    from app.services.conciliacao_calculo import (
        custo_dos_itens,
        regra_do_custo,
        sobrou_e_margem,
    )

    if body.zerar_custo:
        motivo = (body.custo_motivo or "").strip()
        if not motivo:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={
                    "code": "motivo_custo_obrigatorio",
                    "mensagem": "pra zerar o custo, diga o motivo (ex.: voltou pro estoque)",
                },
            )
        p.custo_zerado_em = agora
        p.custo_zerado_por = quem
        p.custo_zerado_motivo = motivo
        p.custo_regra = "manual"
        p.custo = Decimal("0")
    else:
        p.custo_zerado_em = None
        p.custo_zerado_por = None
        p.custo_zerado_motivo = None
        lojas_bling = await bling_store_ids_da_loja(
            session, await session.get(Integration, loja.integration_id)
        )
        itens = (
            (
                await session.execute(
                    select(BlingOrder).where(
                        BlingOrder.numero == p.pedido_bling,
                        BlingOrder.loja.in_(lojas_bling or {"-"}),
                    )
                )
            )
            .scalars()
            .all()
        )
        p.custo_regra = regra_do_custo(
            situacao=p.situacao, estado_bling=p.situacao_bling, zerado_a_mao=False
        )
        p.custo = custo_dos_itens(list(itens)) if p.custo_regra == "cheio" else Decimal("0")
    p.sobrou, p.margem = sobrou_e_margem(
        p.recebido,
        p.custo,
        p.reembolso or Decimal("0"),
        p.venda_frete_pago,
        cancelado=p.situacao == "cancelado",
        imposto=p.imposto,
        # 19/11 (tarefa 14): a parte nos rateios de despesa (sem ela o Sobrou ficava
        # errado até a próxima rodada)
        rateio=p.rateio,
    )


_COLUNAS_XLSX = [
    ("Data", "data_pedido"),
    # 17/12 (M-1069): o nº do pedido na plataforma (sem ele, o nº que o pedido já tem); o
    # "Pedido Bling" e o "Status Bling" saíram da planilha
    ("Pedido na plataforma", "numeroloja"),
    ("Pack", "pack_id"),
    ("Conta", "conta"),
    ("Bling total", "bling_total"),
    ("Venda valor", "venda_valor"),
    ("Tarifa", "venda_tarifa"),
    ("Frete", "venda_frete"),
    ("Frete pago (Melhor Envio)", "venda_frete_pago"),
    ("Extras (cupom, parcelamento, outros)", "venda_extras"),
    ("Cupom", "venda_cupom"),
    ("Afiliados", "venda_afiliados"),
    ("Estorno", "venda_estorno"),
    ("Líquido previsto", "venda_liquido"),
    ("Previsto na venda (antes de liberar)", "previsto_na_venda"),
    ("Fatura tarifa", "fatura_tarifa"),
    ("Fatura parcelamento", "fatura_parcelamento"),
    ("Fatura frete", "fatura_frete"),
    ("Fatura bonificação", "fatura_bonificacao"),
    ("Liberado em", "liberado_em"),
    ("Liberado", "liberado_valor"),
    ("Saídas depois", "saidas_depois"),
    ("Recebido", "recebido"),
    ("Dif. previsto × recebido", "dif_previsto_recebido"),
    ("Dif. Bling × venda", "dif_bling_venda"),
    ("Custo", "custo"),
    ("Custo: de onde vem", "custo_regra"),
    ("Custo zerado à mão (motivo)", "custo_zerado_motivo"),
    ("Reembolso", "reembolso"),
    ("ICMS DIFAL (Shopee)", "imposto"),
    ("Rateio", "rateio"),
    ("Sobrou", "sobrou"),
    ("Margem", "margem"),
    ("Situação", "situacao_label"),
    ("Motivo", "motivo"),
    ("Etapa", "etapa_label"),
    ("Etapa em", "etapa_em"),
    ("Etapa por", "etapa_por"),
    ("Conferido por", "conferido_por"),
    ("Observação", "observacao"),
]


# 16/10, revisão: célula de texto do Excel nunca vira fórmula (texto começando com =, +,
# -, @ ia como fórmula) e caractere de controle (a openpyxl recusa com
# IllegalCharacterError → 500) sai antes de gravar. As duas exportações passam por aqui.
_PREFIXOS_FORMULA = ("=", "+", "-", "@", "\t", "\r")
_CONTROLE_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")  # o mesmo conjunto da openpyxl


def _celula_excel(v: Any) -> Any:
    return _CONTROLE_RE.sub("", v) if isinstance(v, str) else v


def _linha_excel(ws: Any, valores: list[Any]) -> None:
    valores = [_celula_excel(v) for v in valores]
    ws.append(valores)
    if not any(isinstance(v, str) and v.startswith(_PREFIXOS_FORMULA) for v in valores):
        return
    for cell in ws[ws.max_row]:
        if isinstance(cell.value, str) and cell.value.startswith(_PREFIXOS_FORMULA):
            cell.data_type = "s"  # texto, não fórmula
            cell.quotePrefix = True  # o Excel mostra o texto como está, sem interpretar


@router.post("/export.xlsx")
async def exportar_xlsx(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_PERM_PAINEL)],
    loja: str | None = None,
    plataforma: str | None = None,
    de: date | None = None,
    ate: date | None = None,
    data: Annotated[str, Query(pattern="^(pedido|liberacao)$")] = "pedido",
    situacao: str | None = None,
    etapa: str | None = None,
    q: str | None = None,
) -> StreamingResponse:
    from openpyxl import Workbook

    alvos = await _lojas_do_filtro(session, loja, plataforma)
    conds = _filtros(alvos, de=de, ate=ate, data=data, situacao=situacao, etapa=etapa, q=q)
    rows = (
        (
            await session.execute(
                select(ConciliacaoPedido)
                .where(*conds)
                .order_by(ConciliacaoPedido.data_pedido.desc().nullslast())
                .limit(20000)
            )
        )
        .scalars()
        .all()
    )
    wb = Workbook()
    ws = wb.active
    ws.title = "Conciliação"
    _linha_excel(ws, [c for c, _ in _COLUNAS_XLSX])
    for p in rows:
        out = _pedido_out(p)
        linha = []
        for _, campo in _COLUNAS_XLSX:
            v = out.get(campo)
            if campo == "numeroloja":
                v = v or out.get("pedido_bling")  # balcão: o nº que o pedido já tem
            if isinstance(v, str) and len(v) >= 19 and v[4] == "-" and "T" in v:
                try:
                    v = datetime.fromisoformat(v).astimezone(_BRT).strftime("%d/%m/%Y %H:%M")
                except ValueError:
                    pass
            linha.append(v)
        _linha_excel(ws, linha)
    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    nome_loja = alvos[0].conta if len(alvos) == 1 else f"todas-{plataforma or 'lojas'}"
    nome = f"conciliacao_{nome_loja}_{datetime.now(_BRT):%Y-%m-%d}.xlsx"
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{nome}"'},
    )


# --- Extrato do dia: movimentos, vincular/classificar, sugestões, fechar o dia -----
# Passo 2c (14/10/2026, "Ok" do Vinicius): a tela de trabalho da manhã. Cada
# linha do extrato de ontem precisa de um destino — um pedido ou uma
# classificação — e o dia só fecha com 100%. Prova dos nove no rodapé: saldo
# inicial + créditos − débitos = saldo final = saldo informado pelo Mercado Pago.

from app.models import BlingOrder, ConciliacaoDia, ConciliacaoSync  # noqa: E402
from app.services.conciliacao_calculo import (  # noqa: E402
    conta_de_texto,
    juros_do_comprador,
    outros_descontos_do_extrato,
    recalcular_loja,
    so_cobrancas_mudaram,
)
from app.services.conciliacao_extrato import TIPOS_RESERVA as TIPOS_RESERVA_SET  # noqa: E402
from app.services.conciliacao_extrato import bling_store_ids_da_loja  # noqa: E402
from app.services.conciliacao_rateio import (  # noqa: E402
    RATEADO,
    ROTULO_RATEADO,
    contar_orfaos,
    origens_ativas,
)

CLASSIFICACOES = (
    "saque",
    "fatura_ml",
    "publicidade",
    "anterior_ao_inicio",
    "reserva",
    "venda_desfeita",
    "ajuste",
    "outro",
)
CLASSIFICACAO_LABELS = {
    "saque": "Saque",
    "fatura_ml": "Fatura do ML",
    "publicidade": "Publicidade",
    "anterior_ao_inicio": "Pedido anterior ao início",
    "reserva": "Reserva (vai e volta)",
    "venda_desfeita": "Venda desfeita (sem pedido no Bling)",
    "ajuste": "Ajuste",
    "outro": "Outro",
}
TIPO_LABELS = {
    "venda_liberada": "Venda liberada",
    "mediacao": "Mediação (reclamação perdida)",
    "mediacao_cancelada": "Mediação cancelada",
    "estorno": "Estorno",
    "chargeback": "Chargeback",
    "disputa": "Disputa",
    "reserva_disputa": "Reserva por reclamação",
    "reserva_estorno": "Reserva pra estorno",
    "reserva_frete_devolucao": "Reserva do frete de devolução",
    "reserva_saque": "Reserva pro saque",
    "reserva_pagamento": "Reserva de pagamento",
    "reserva_outra": "Reserva (outra)",
    "reserva_temu": "Reserva da Temu (fica no saque e volta)",
    "fatura_cobrada": "Fatura do ML cobrada do saldo",
    "cobranca_divida": "Segurado pra pagar a fatura (dívida)",
    "saque": "Saque",
    "frete": "Frete",
    "frete_cancelado": "Frete cancelado",
    "frete_devolucao": "Frete de devolução",
    "antecipacao": "Antecipação",
    "saque_confirmado": "Saque confirmado",
    "saque_cancelado": "Saque cancelado",
    "ajuste_shopee": "Ajuste da Shopee",
    "compensacao_shopee": "Compensação da Shopee",
    "ajuste_tiktok": "Ajuste da TikTok",
    "ajuste_amazon": "Ajuste da Amazon",
    "publicidade": "Publicidade (Ads)",
    "credito": "Crédito",
    "imposto": "Imposto",
    "outro": "Outro",
}
_SITUACOES_DIVERGENTES = {
    "recebido_a_menos",
    "recebido_a_mais",
    "bling_diferente",
    "estornado_depois",
    "vencido",
    "em_disputa",
}


def _status_movimento(m: ConciliacaoMovimento, pedido: ConciliacaoPedido | None) -> str:
    if m.classificacao == "anterior_ao_inicio":
        return "anterior"
    if m.classificacao:
        return "classificado"
    if not m.pedido_bling:
        return "pendente"
    if m.vinculado_por:
        return "manual"
    if (
        pedido is not None
        and m.tipo == "venda_liberada"
        and pedido.situacao in _SITUACOES_DIVERGENTES
    ):
        return "divergente"
    # 19/10 (revisão): a reserva que prende o dinheiro do pedido "em disputa" também é a
    # linha divergente do dia
    if pedido is not None and m.tipo in TIPOS_RESERVA_SET and pedido.situacao == "em_disputa":
        return "divergente"
    return "automatico"


# reserva pro saque é o saque em andamento (classificada "saque"): não é dinheiro retido
_RESERVAS_RETIDAS = tuple(t for t in TIPOS_RESERVA_SET if t != "reserva_saque")


def _flags_reserva(
    movs: list[ConciliacaoMovimento], linhas_dos_grupos: list[ConciliacaoMovimento]
) -> dict[Any, bool]:
    """Por linha de reserva do dia: True = retida (saída que ainda não voltou, ou sem nº
    de pagamento pra provar o par) → a tela mostra; False = par fechado → pode esconder.

    Por nº de pagamento, as reservas de qualquer dia (`linhas_dos_grupos`) são casadas em
    ordem: cada volta (+X) quita a saída (−X) mais antiga ainda aberta — assim um
    pagamento com duas reclamações, uma que voltou e outra retida, só marca a retida (a
    soma do grupo marcaria as quatro linhas)."""
    por_grupo: dict[str, list[ConciliacaoMovimento]] = defaultdict(list)
    for m in linhas_dos_grupos:
        if m.tipo in _RESERVAS_RETIDAS and m.pagamento_id:
            por_grupo[str(m.pagamento_id)].append(m)
    abertas: set[Any] = set()
    for linhas in por_grupo.values():
        # no mesmo segundo (reserva e devolução juntas, kia (ml) 16/10 12:21) a saída
        # vem antes da volta — senão a volta não acha o que quitar e a saída fica "retida"
        linhas.sort(key=lambda m: (m.data, 0 if _d0(m.debito) > 0 else 1, str(m.id)))
        fila: list[list[Any]] = []  # [linha, quanto ainda falta voltar]
        for m in linhas:
            saida, volta = _d0(m.debito), _d0(m.credito)
            if saida > Decimal("0"):
                fila.append([m, saida])
            while volta > Decimal("0.005") and fila:
                quitado = min(fila[0][1], volta)
                fila[0][1] -= quitado
                volta -= quitado
                if fila[0][1] <= Decimal("0.005"):
                    fila.pop(0)
        abertas.update(item[0].id for item in fila)
    out: dict[Any, bool] = {}
    for m in movs:
        if m.tipo not in TIPOS_RESERVA_SET:
            continue
        if m.tipo == "reserva_saque":
            out[m.id] = False
            continue
        out[m.id] = (not m.pagamento_id) or (m.id in abertas)
    return out


async def _reservas_abertas(
    session: AsyncSession, loja: ConciliacaoLoja, movs: list[ConciliacaoMovimento]
) -> dict[Any, bool]:
    """19/10 (revisão): a tela escondia TODA reserva como "vão e voltam, somam zero" —
    injox (ml) 15/10 tinha uma única linha pendente (reserva +367,48 sem dono) e ela
    estava escondida. Lê todas as reservas da loja dos pagamentos do dia (qualquer dia)
    e casa saída com volta (`_flags_reserva`)."""
    mov = ConciliacaoMovimento
    pagamentos = {
        str(m.pagamento_id) for m in movs if m.tipo in _RESERVAS_RETIDAS and m.pagamento_id
    }
    linhas: list[ConciliacaoMovimento] = []
    if pagamentos:
        linhas = list(
            (
                await session.execute(
                    select(mov).where(
                        mov.integration_id == loja.integration_id,
                        mov.origem.in_(ORIGENS_EXTRATO),
                        mov.tipo.in_(_RESERVAS_RETIDAS),
                        mov.pagamento_id.in_(pagamentos),
                    )
                )
            )
            .scalars()
            .all()
        )
    return _flags_reserva(movs, linhas)


_TOL_SALDO = Decimal("0.01")
# tamanho máximo do empate de horário que a busca completa percorre (acima disso, o
# encadeamento guloso de antes — as rajadas de 60 linhas da injox)
_MAX_EMPATE_BUSCA = 8


def _d0(v: Decimal | None) -> Decimal:
    return v if v is not None else Decimal("0")


def _encadeia(
    anterior: Decimal, m: ConciliacaoMovimento, reserva_divida: Decimal
) -> tuple[bool, Decimal]:
    """A linha `m` cabe depois de um saldo `anterior`? Devolve (cabe, quanto do débito foi
    pago com o "segurado pra dívida" e por isso NÃO saiu do saldo disponível).

    19/10 (revisão): a fatura do ML cobrada do saldo (`fatura_cobrada`) vem com o valor
    inteiro no NET_DEBIT mesmo quando parte (ou tudo) foi pago com o dinheiro que o
    Mercado Pago já tinha segurado (`reserve_for_debt_payment`) — o BALANCE só cai pela
    parte que saiu do disponível. kia (ml) 16/10 18:52: +362,32 · segurado −362,32
    (saldo 0) · fatura −362,32 (saldo continua 0) — o painel somava os dois débitos e
    acusava "saldo não bate +362,32" sem linha pra classificar. A parte paga com o
    segurado só é aceita até o que foi segurado no dia (não "explica" linha faltando)."""
    esperado = anterior + _d0(m.credito) - _d0(m.debito)
    if abs(esperado - m.saldo_apos) <= _TOL_SALDO:
        return True, Decimal("0")
    if m.tipo == "fatura_cobrada" and _d0(m.debito) > 0:
        consumo = m.saldo_apos - esperado
        teto = min(_d0(m.debito), reserva_divida)
        if consumo > _TOL_SALDO and consumo <= teto + _TOL_SALDO:
            return True, min(consumo, teto)
    return False, Decimal("0")


def _reserva_apos(m: ConciliacaoMovimento, reserva_divida: Decimal, consumo: Decimal) -> Decimal:
    if m.tipo == "cobranca_divida":
        reserva_divida += _d0(m.debito) - _d0(m.credito)
    return max(reserva_divida - consumo, Decimal("0"))


def _ordem_do_empate(
    grupo: list[ConciliacaoMovimento], anterior: Decimal | None, reserva_divida: Decimal
) -> tuple[list[ConciliacaoMovimento], list[Decimal]] | None:
    """Busca completa da ordem de um empate de horário: toda linha encadeia (a fatura
    paga com o segurado pode encadear com o consumo), e entre as ordens válidas vale a
    que menos "explica" com o segurado. None quando nenhuma ordem fecha."""
    melhor: list | None = None
    # teto de nós da busca: empate de 8 linhas iguais (mesmo valor e saldo) explode em
    # permutações — acima disto a ordem volta pro encadeamento guloso
    orcamento = [20_000]

    def dfs(ordem, consumos, saldo, reserva, restantes, total) -> None:
        nonlocal melhor
        orcamento[0] -= 1
        if orcamento[0] < 0:
            return
        if melhor is not None and total >= melhor[2]:
            return
        if not restantes:
            melhor = [list(ordem), list(consumos), total]
            return
        for i, m in enumerate(restantes):
            cabe, consumo = _encadeia(saldo, m, reserva)
            if not cabe:
                continue
            dfs(
                [*ordem, m],
                [*consumos, consumo],
                m.saldo_apos,
                _reserva_apos(m, reserva, consumo),
                restantes[:i] + restantes[i + 1 :],
                total + consumo,
            )

    if anterior is not None:
        dfs([], [], anterior, reserva_divida, list(grupo), Decimal("0"))
    else:
        # sem âncora: cada linha pode ser a primeira (o saldo de antes dela é o implícito)
        for i, m in enumerate(grupo):
            dfs(
                [m],
                [Decimal("0")],
                m.saldo_apos,
                _reserva_apos(m, reserva_divida, Decimal("0")),
                grupo[:i] + grupo[i + 1 :],
                Decimal("0"),
            )
    if melhor is None:
        return None
    return melhor[0], melhor[1]


def _ordena_dia(
    movs: list[ConciliacaoMovimento], saldo_anterior: Decimal | None = None
) -> list[ConciliacaoMovimento]:
    """Ordem do dia. O relatório não traz nº de linha; em empate de horário, a
    ordem certa é a que encadeia o saldo (saldo da linha = saldo da anterior +
    crédito − débito). `saldo_anterior` (fechamento do dia anterior) ancora o
    primeiro empate do dia — sem ele, pagamento + reserva no mesmo segundo formam
    um ciclo (0 → 362,15 → 0) e a ordem saía trocada (injox 15/10).

    Cada linha sai com `pago_com_reserva` (parte do débito da fatura do ML paga com o
    segurado pra dívida, que não saiu do saldo disponível — ver `_encadeia`)."""
    movs = sorted(movs, key=lambda m: (m.data, m.id))
    for m in movs:
        m.pago_com_reserva = Decimal("0")  # type: ignore[attr-defined]
    out: list[ConciliacaoMovimento] = []
    reserva_divida = Decimal("0")  # o que o MP segurou pra dívida hoje e ainda não devolveu
    i = 0
    while i < len(movs):
        grupo = [movs[i]]
        j = i + 1
        while j < len(movs) and movs[j].data == movs[i].data:
            grupo.append(movs[j])
            j += 1
        anterior = (
            out[-1].saldo_apos
            if out and out[-1].saldo_apos is not None
            else (saldo_anterior if not out else None)
        )
        com_saldo = all(m.saldo_apos is not None for m in grupo)
        resolvido = None
        if com_saldo and len(grupo) <= _MAX_EMPATE_BUSCA:
            resolvido = _ordem_do_empate(grupo, anterior, reserva_divida)
        if resolvido is not None:
            ordenado, consumos = resolvido
            for m, consumo in zip(ordenado, consumos, strict=True):
                m.pago_com_reserva = consumo  # type: ignore[attr-defined]
                reserva_divida = _reserva_apos(m, reserva_divida, consumo)
            grupo = ordenado
        elif len(grupo) > 1 and com_saldo:
            # empate grande ou sem ordem que feche: o encadeamento guloso de antes
            resto = list(grupo)
            ordenado = []
            while resto:
                prox = None
                if anterior is not None:
                    prox = next(
                        (m for m in resto if _encadeia(anterior, m, reserva_divida)[0]), None
                    )
                if prox is None:
                    # sem âncora: o primeiro é o que não é "seguinte" de nenhum outro
                    prox = next(
                        (
                            m
                            for m in resto
                            if not any(
                                abs((o.saldo_apos + m.credito - m.debito) - m.saldo_apos)
                                <= _TOL_SALDO
                                for o in resto
                                if o is not m
                            )
                        ),
                        resto[0],
                    )
                consumo = (
                    _encadeia(anterior, prox, reserva_divida)[1]
                    if anterior is not None
                    else Decimal("0")
                )
                prox.pago_com_reserva = consumo  # type: ignore[attr-defined]
                reserva_divida = _reserva_apos(prox, reserva_divida, consumo)
                ordenado.append(prox)
                resto.remove(prox)
                anterior = prox.saldo_apos
            grupo = ordenado
        else:
            for m in grupo:
                if m.saldo_apos is not None and anterior is not None:
                    _cabe, consumo = _encadeia(anterior, m, reserva_divida)
                    m.pago_com_reserva = consumo  # type: ignore[attr-defined]
                    reserva_divida = _reserva_apos(m, reserva_divida, consumo)
                else:
                    reserva_divida = _reserva_apos(m, reserva_divida, Decimal("0"))
                if m.saldo_apos is not None:
                    anterior = m.saldo_apos
        out.extend(grupo)
        i = j
    return out


def _totais_do_dia(
    movs: list[ConciliacaoMovimento], saldo_anterior: Decimal | None = None
) -> dict[str, Any]:
    creditos = sum((m.credito or Decimal("0") for m in movs), Decimal("0"))
    debitos = sum((m.debito or Decimal("0") for m in movs), Decimal("0"))
    # fatura do ML paga com o "segurado pra dívida": está nos débitos (é cobrança de
    # verdade) mas não saiu do saldo disponível — entra como linha própria do rodapé
    pago_com_reserva = sum(
        (getattr(m, "pago_com_reserva", None) or Decimal("0") for m in movs), Decimal("0")
    )
    primeiro = next((m for m in movs if m.saldo_apos is not None), None)
    ultimo = next((m for m in reversed(movs) if m.saldo_apos is not None), None)
    # saldo inicial = fechamento do dia anterior quando existe (16/10); senão, o que a
    # primeira linha do dia diz
    if saldo_anterior is not None and movs:
        saldo_inicial: Decimal | None = saldo_anterior
    else:
        saldo_inicial = (
            (primeiro.saldo_apos - primeiro.credito + primeiro.debito) if primeiro else None
        )
    saldo_final = (
        (saldo_inicial + creditos - debitos + pago_com_reserva)
        if saldo_inicial is not None
        else None
    )
    saldo_informado = ultimo.saldo_apos if ultimo else None
    if movs and all(m.origem == ORIGEM_TIKTOK for m in movs):
        # 28/10 (atv 27/10): cada extrato da TikTok é um caixa próprio — o pago termina em
        # 0 (o repasse zera) e o que ainda não foi pago termina no total dele. Com vários
        # extratos no mesmo dia, a última linha era de um só: o ajuste de −3,18 esperando
        # o desconto acusava "saldo não bate" ao lado de um extrato pago. Tem que dar = o
        # que a TikTok ainda não pagou.
        saldo_informado = sum(
            (
                (m.credito or Decimal("0")) - (m.debito or Decimal("0"))
                for m in movs
                if aguardando_repasse(m)
            ),
            Decimal("0"),
        )
    return {
        "linhas": len(movs),
        "saldo_inicial": _num(saldo_inicial),
        "creditos": _num(creditos),
        "debitos": _num(debitos),
        "fatura_paga_com_reserva": _num(pago_com_reserva),
        "saldo_final": _num(saldo_final),
        "saldo_informado": _num(saldo_informado),
        "diferenca": _num(saldo_informado - saldo_final)
        if (saldo_informado is not None and saldo_final is not None)
        else None,
    }


def _fins_do_grupo(
    grupo: list[ConciliacaoMovimento], inicios: set[Decimal] | None
) -> set[Decimal] | None:
    """Saldos possíveis no fim de um empate de horário: cada ordem em que toda linha
    encadeia (saldo da linha = saldo de antes + crédito − débito), partindo de um dos
    `inicios` (None = saldo de antes desconhecido: a primeira linha vale como está).
    None quando a busca estoura o teto."""
    fins: set[Decimal] = set()
    orcamento = [20_000]

    def dfs(saldo: Decimal | None, restantes: list[ConciliacaoMovimento]) -> bool:
        orcamento[0] -= 1
        if orcamento[0] < 0:
            return False
        if not restantes:
            if saldo is not None:
                fins.add(saldo)
            return True
        for k, x in enumerate(restantes):
            esperado = (saldo or Decimal("0")) + _d0(x.credito) - _d0(x.debito)
            if saldo is not None and abs(esperado - x.saldo_apos) > _TOL_SALDO:
                continue
            if not dfs(x.saldo_apos, restantes[:k] + restantes[k + 1 :]):
                return False
        return True

    for inicio in inicios if inicios is not None else [None]:
        if not dfs(inicio, list(grupo)):
            return None
    return fins


def _saldo_no_fim(linhas: list[ConciliacaoMovimento], inicio: Decimal) -> Decimal | None:
    """Saldo que o próprio relatório diz no fim de `linhas`, partindo de `inicio` (o saldo
    da âncora). None quando a ordem do último empate não se decide (aí vale a soma).

    16/11 (barbosa (ml), "saldo não bate +764,64" em 14/11 sem linha errada): a fatura
    de 12/11 deixou o saldo do MP em −764,64 e na madrugada o MP cobriu o negativo com o
    dinheiro segurado pra dívida SEM LINHA no relatório — o 13/11 já começa em 0. Como
    toda linha seguinte da conta vem em par no mesmo segundo (venda + segurado), a
    âncora (última linha de horário único) ficou presa na fatura de 12/11, e a soma
    depois dela levava o −764,64 pra TODO dia seguinte, pra sempre. Aqui cada empate é
    encadeado no anterior; quando nenhuma ordem encadeia (salto sem linha), o empate
    recomeça do que o relatório diz. O salto continua aparecendo no dia em que
    aconteceu (o saldo de antes dele vem daqui) — só não se repete nos dias seguintes."""
    if any(m.saldo_apos is None for m in linhas):
        return None
    ordem = sorted(linhas, key=lambda m: (m.data, str(m.id)))
    possiveis: set[Decimal] = {inicio}
    i = 0
    while i < len(ordem):
        j = i + 1
        while j < len(ordem) and ordem[j].data == ordem[i].data:
            j += 1
        grupo = ordem[i:j]
        if len(grupo) > _MAX_EMPATE_BUSCA:
            return None
        fins = _fins_do_grupo(grupo, possiveis)
        if fins is None:
            return None
        if not fins:
            fins = _fins_do_grupo(grupo, None)
            if not fins:
                return None
        possiveis = fins
        i = j
    return next(iter(possiveis)) if len(possiveis) == 1 else None


async def _saldo_anterior(
    session: AsyncSession, loja: ConciliacaoLoja, dia: date
) -> Decimal | None:
    """Saldo informado logo antes do dia = saldo inicial de verdade do dia (prova dos
    nove independente da ordem das linhas do dia).

    Linhas no mesmo segundo têm ordem ambígua (kia (ml) 10/10: +7,04 / −7,04 / +7,04 às
    13:45:48; rajadas de 60 linhas em poucos segundos). Regra exata: âncora na última
    linha cujo horário é ÚNICO (saldo sem dúvida) + soma de tudo que veio depois dela.
    """
    if getattr(loja.platform, "value", str(loja.platform)) == "tiktok":
        # cada extrato da TikTok é um caixa próprio: começa em 0 e o repasse zera.
        # Extrato ainda não pago termina o dia no total liquidado (16/10).
        return Decimal("0")
    ini = datetime.combine(dia, datetime.min.time(), tzinfo=_BRT)
    mov = ConciliacaoMovimento
    ultimo = (
        (
            await session.execute(
                select(mov)
                .where(
                    mov.integration_id == loja.integration_id,
                    mov.origem.in_(ORIGENS_EXTRATO),
                    mov.data < ini,
                )
                .order_by(mov.data.desc())
                .limit(400)
            )
        )
        .scalars()
        .all()
    )
    if not ultimo:
        return None
    por_instante: dict[datetime, int] = {}
    for m in ultimo:
        por_instante[m.data] = por_instante.get(m.data, 0) + 1
    soma_depois = Decimal("0")
    for i, m in enumerate(ultimo):
        # a mais velha da janela pode ter gêmeas fora dela: não serve de âncora
        if por_instante[m.data] == 1 and m.saldo_apos is not None and i < len(ultimo) - 1:
            # 28/10 (kia 27/10, "saldo inicial −362,32"): a fatura do ML paga com o segurado
            # pra dívida não sai do saldo, e a soma das linhas depois da âncora contava o
            # débito dela inteiro (kia 16/10 18:52:18: venda, segurado e fatura no mesmo
            # segundo). A ordem do empate, como no próprio dia, diz quanto foi pago com o
            # segurado — só o que encadeia (linha faltando continua aparecendo).
            fim = _saldo_no_fim(ultimo[:i], Decimal(m.saldo_apos))
            if fim is not None:
                return fim
            depois = _ordena_dia(ultimo[:i], Decimal(m.saldo_apos)) if i else []
            pago = sum(
                (getattr(x, "pago_com_reserva", None) or Decimal("0") for x in depois),
                Decimal("0"),
            )
            return Decimal(m.saldo_apos) + soma_depois + pago
        soma_depois += (m.credito or Decimal("0")) - (m.debito or Decimal("0"))
    # tudo empatado: ordena o último dia pelo encadeamento (como antes)
    com_saldo = [m for m in ultimo if m.saldo_apos is not None]
    if not com_saldo:
        return None
    ultimo_dia = com_saldo[0].data.astimezone(_BRT).date()
    do_dia = [m for m in com_saldo if m.data.astimezone(_BRT).date() == ultimo_dia]
    ordenado = _ordena_dia(do_dia)
    return ordenado[-1].saldo_apos if ordenado else None


async def _movimentos_do_dia(
    session: AsyncSession,
    loja: ConciliacaoLoja,
    dia: date,
    saldo_anterior: Decimal | None = None,
) -> list[ConciliacaoMovimento]:
    ini = datetime.combine(dia, datetime.min.time(), tzinfo=_BRT)
    movs = (
        (
            await session.execute(
                select(ConciliacaoMovimento).where(
                    ConciliacaoMovimento.integration_id == loja.integration_id,
                    ConciliacaoMovimento.origem.in_(ORIGENS_EXTRATO),
                    ConciliacaoMovimento.data >= ini,
                    ConciliacaoMovimento.data < ini + timedelta(days=1),
                )
            )
        )
        .scalars()
        .all()
    )
    return _ordena_dia(list(movs), saldo_anterior)


def _ontem() -> date:
    return (datetime.now(_BRT) - timedelta(days=1)).date()


@router.get("/extrato")
async def extrato_do_dia(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_PERM_PAINEL)],
    loja: str | None = None,
    dia: date | None = None,
    mostrar: Annotated[str, Query(pattern="^(todos|pendentes|divergentes|sem_pedido)$")] = "todos",
    q: str | None = None,
) -> dict[str, Any]:
    alvo = await _loja_ou_404(session, loja)
    dia = dia or _ontem()
    saldo_ant = await _saldo_anterior(session, alvo, dia)
    movs = await _movimentos_do_dia(session, alvo, dia, saldo_ant)
    pedidos = {
        p.pedido_bling: p
        for p in (
            await session.execute(
                select(ConciliacaoPedido).where(
                    ConciliacaoPedido.integration_id == alvo.integration_id,
                    ConciliacaoPedido.pedido_bling.in_(
                        {m.pedido_bling for m in movs if m.pedido_bling} or {"-"}
                    ),
                )
            )
        ).scalars()
    }
    reserva_aberta = await _reservas_abertas(session, alvo, movs)
    # 19/11 (tarefa 14): a linha rateada mostra a caixa do rateio (entre quantos, quem,
    # quando) no lugar de Vincular/Classificar
    rateio_da_linha = await _rateio_das_linhas(
        session, [m.id for m in movs if m.classificacao == RATEADO]
    )
    linhas: list[dict[str, Any]] = []
    contagem: dict[str, int] = {
        "automatico": 0,
        "manual": 0,
        "classificado": 0,
        "anterior": 0,
        "pendente": 0,
        "divergente": 0,
    }
    for m in movs:
        st = _status_movimento(m, pedidos.get(m.pedido_bling or ""))
        contagem[st] += 1
        if mostrar == "pendentes" and st != "pendente":
            continue
        if mostrar == "divergentes" and st != "divergente":
            continue
        if mostrar == "sem_pedido" and m.pedido_bling:
            continue
        # 17/12 (M-1069): o pedido ligado entra antes da busca (o nº dele na plataforma
        # acha a linha ligada à mão) e vai na resposta
        ped = pedidos.get(m.pedido_bling or "")
        if q:
            termo = q.strip().lower()
            if (
                termo
                not in " ".join(
                    str(x or "")
                    for x in (
                        m.pedido_bling,
                        ped.numeroloja if ped else None,
                        m.pedido_marketplace,
                        m.pack_id,
                        m.pagamento_id,
                        m.descricao,
                        m.sku,
                    )
                ).lower()
            ):
                continue
        linhas.append(
            {
                **_movimento_out(m),
                "tipo_label": TIPO_LABELS.get(m.tipo, m.tipo),
                "status": st,
                "vinculado_por": m.vinculado_por,
                "vinculado_em": m.vinculado_em.isoformat() if m.vinculado_em else None,
                # "rateado" fica fora dos botões (CLASSIFICACAO_LABELS): rótulo à parte
                "classificacao_label": ROTULO_RATEADO
                if m.classificacao == RATEADO
                else CLASSIFICACAO_LABELS.get(m.classificacao or "", m.classificacao),
                "rateio": rateio_da_linha.get(m.id),
                "pedido_situacao": ped.situacao if ped else None,
                "pedido_situacao_label": rotulo_situacao(ped) if ped else None,
                "pedido_etapa": ped.etapa if ped else None,
                "pedido_numeroloja": ped.numeroloja if ped else None,
                # reserva: True = retida (aparece sempre); False = par fechado (pode esconder)
                "reserva_aberta": reserva_aberta.get(m.id),
                # fatura do ML: parte do débito paga com o segurado pra dívida (19/10)
                "pago_com_reserva": _num(getattr(m, "pago_com_reserva", None) or Decimal("0"))
                if m.tipo == "fatura_cobrada"
                else None,
            }
        )
    fechado = (
        await session.execute(
            select(ConciliacaoDia).where(
                ConciliacaoDia.integration_id == alvo.integration_id, ConciliacaoDia.dia == dia
            )
        )
    ).scalar_one_or_none()
    return {
        "loja": alvo.conta,
        "dia": dia.isoformat(),
        "inicio": alvo.inicio.isoformat(),  # 28/10: a tela não volta antes do início
        "movimentos": linhas,
        "totais": _totais_do_dia(movs, saldo_ant),
        "contagem": contagem,
        "resolvidos": len(movs) - contagem["pendente"],
        "fechado": {
            "em": fechado.fechado_em.isoformat(),
            "por": fechado.fechado_por,
            "motivo": fechado.fechado_motivo,
        }
        if fechado and fechado.fechado_em
        else None,
        "classificacoes": [{"key": k, "label": v} for k, v in CLASSIFICACAO_LABELS.items()],
    }


@router.get("/dias")
async def listar_dias(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_PERM_PAINEL)],
    loja: str | None = None,
    de: date | None = None,
    ate: date | None = None,
) -> dict[str, Any]:
    """Um resumo por dia (linhas, pendentes, fechado?) pra navegar e pro Resumo."""
    alvo = await _loja_ou_404(session, loja)
    ate = ate or _ontem()
    de = de or max(alvo.inicio, ate - timedelta(days=30))
    ini = datetime.combine(de, datetime.min.time(), tzinfo=_BRT)
    fim = datetime.combine(ate, datetime.min.time(), tzinfo=_BRT) + timedelta(days=1)
    dia_col = func.date(func.timezone(_FUSO_SQL, ConciliacaoMovimento.data))
    pend = func.sum(
        sa_case(
            (
                ConciliacaoMovimento.pedido_bling.is_(None)
                & ConciliacaoMovimento.classificacao.is_(None),
                1,
            ),
            else_=0,
        )
    )
    rows = (
        await session.execute(
            select(
                dia_col,
                func.count(),
                pend,
                func.sum(ConciliacaoMovimento.credito),
                func.sum(ConciliacaoMovimento.debito),
            )
            .where(
                ConciliacaoMovimento.integration_id == alvo.integration_id,
                ConciliacaoMovimento.origem.in_(ORIGENS_EXTRATO),
                ConciliacaoMovimento.data >= ini,
                ConciliacaoMovimento.data < fim,
            )
            .group_by(dia_col)
            .order_by(dia_col)
        )
    ).all()
    fechados = {
        d.dia: d
        for d in (
            await session.execute(
                select(ConciliacaoDia).where(
                    ConciliacaoDia.integration_id == alvo.integration_id,
                    ConciliacaoDia.dia >= de,
                    ConciliacaoDia.dia <= ate,
                )
            )
        ).scalars()
    }
    saida = []
    for d, n, p, c, deb in rows:
        f = fechados.get(d)
        saida.append(
            {
                "dia": d.isoformat(),
                "linhas": n,
                "pendentes": int(p or 0),
                "creditos": _num(c or 0),
                "debitos": _num(deb or 0),
                "fechado_em": f.fechado_em.isoformat() if f and f.fechado_em else None,
                "fechado_por": f.fechado_por if f else None,
            }
        )
    return {"loja": alvo.conta, "de": de.isoformat(), "ate": ate.isoformat(), "dias": saida}


class MovimentoPatch(BaseModel):
    loja: str | None = None
    # Vincular a um pedido do Bling (número), classificar sem pedido, ou desvincular.
    pedido_bling: str | None = Field(default=None, max_length=20)
    classificacao: str | None = Field(default=None, max_length=40)
    desvincular: bool = False


@router.get("/movimentos/{mov_id}/sugestoes")
async def sugestoes_de_vinculo(
    mov_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_PERM_PAINEL)],
) -> dict[str, Any]:
    """Pedidos candidatos pra uma linha sem dono: mesmo pagamento, mesmo nº de
    venda/pack, ou mesmo valor por perto da data."""
    m = await session.get(ConciliacaoMovimento, mov_id)
    if m is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail={"code": "movimento_nao_encontrado"})
    loja = (
        await session.execute(
            select(ConciliacaoLoja).where(ConciliacaoLoja.integration_id == m.integration_id)
        )
    ).scalar_one_or_none()
    lojas_bling = (
        await bling_store_ids_da_loja(session, await session.get(Integration, m.integration_id))
        if loja
        else set()
    )
    sugestoes: list[dict[str, Any]] = []
    vistos: set[str] = set()

    def _add(
        numero: str, numeroloja: str | None, data_pedido: Any, total: Any, motivo: str
    ) -> None:
        if numero in vistos:
            return
        vistos.add(numero)
        sugestoes.append(
            {
                "pedido_bling": numero,
                "numeroloja": numeroloja,
                "data_pedido": data_pedido.isoformat() if data_pedido else None,
                "total": _num(total),
                "motivo": motivo,
            }
        )

    if m.pagamento_id:
        irmaos = (
            await session.execute(
                select(ConciliacaoMovimento.pedido_bling, ConciliacaoMovimento.pedido_marketplace)
                .where(
                    ConciliacaoMovimento.integration_id == m.integration_id,
                    ConciliacaoMovimento.pagamento_id == m.pagamento_id,
                    ConciliacaoMovimento.pedido_bling.isnot(None),
                )
                .distinct()
            )
        ).all()
        for numero, numeroloja in irmaos:
            _add(str(numero), numeroloja, None, None, "mesmo pagamento")
    chaves = {x for x in (m.pedido_marketplace, m.pack_id) if x}
    if chaves:
        rows = (
            await session.execute(
                select(BlingOrder.numero, BlingOrder.numeroloja, BlingOrder.data, BlingOrder.total)
                .where(BlingOrder.numeroloja.in_(chaves), BlingOrder.loja.in_(lojas_bling or {"-"}))
                .distinct()
            )
        ).all()
        for numero, numeroloja, data_pedido, total in rows:
            _add(str(numero), numeroloja, data_pedido, total, "mesmo nº de venda")
    valor = (
        m.bruto.copy_abs()
        if m.bruto
        else ((m.credito or Decimal("0")) - (m.debito or Decimal("0"))).copy_abs()
    )
    if valor and valor > 0 and lojas_bling:
        rows = (
            await session.execute(
                select(BlingOrder.numero, BlingOrder.numeroloja, BlingOrder.data, BlingOrder.total)
                .where(
                    BlingOrder.loja.in_(lojas_bling),
                    BlingOrder.total.between(valor - Decimal("0.05"), valor + Decimal("0.05")),
                    BlingOrder.data >= m.data - timedelta(days=45),
                    BlingOrder.data <= m.data + timedelta(days=2),
                )
                .distinct()
                .limit(8)
            )
        ).all()
        for numero, numeroloja, data_pedido, total in rows:
            _add(str(numero), numeroloja, data_pedido, total, "mesmo valor")
    return {"movimento": _movimento_out(m), "sugestoes": sugestoes[:10]}


@router.patch("/movimentos/{mov_id}")
async def marcar_movimento(
    mov_id: UUID,
    body: MovimentoPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_PERM_PAINEL_EDIT)],
) -> dict[str, Any]:
    m = await session.get(ConciliacaoMovimento, mov_id)
    if m is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail={"code": "movimento_nao_encontrado"})
    loja = (
        await session.execute(
            select(ConciliacaoLoja).where(ConciliacaoLoja.integration_id == m.integration_id)
        )
    ).scalar_one_or_none()
    if loja is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail={"code": "loja_nao_ligada"})
    await _travar_loja(session, m.integration_id)
    # a linha foi lida antes da trava: a rodada pode ter apagado/trocado (2ª rodada)
    try:
        await session.refresh(m)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail={"code": "movimento_nao_encontrado"}
        ) from exc
    # 19/11 (tarefa 14): linha rateada entre pedidos não se classifica nem se vincula por
    # cima — a despesa contaria duas vezes (nas partes e no destino novo)
    if await origens_ativas(session, [m.id]):
        raise HTTPException(status.HTTP_409_CONFLICT, detail=_ERRO_LINHA_RATEADA)
    agora = datetime.now(UTC)
    quem = nome_do_usuario(user)[:120]
    numeroloja_achado: str | None = None
    # Dia fechado não se mexe: reabre primeiro (15/10, Vinicius).
    dia_mov = m.data.astimezone(_BRT).date()
    fechado = (
        await session.execute(
            select(ConciliacaoDia).where(
                ConciliacaoDia.integration_id == m.integration_id,
                ConciliacaoDia.dia == dia_mov,
                ConciliacaoDia.fechado_em.isnot(None),
            )
        )
    ).scalar_one_or_none()
    if fechado is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": "dia_fechado",
                "dia": dia_mov.isoformat(),
                "por": fechado.fechado_por,
                "em": fechado.fechado_em.isoformat() if fechado.fechado_em else None,
            },
        )
    if body.desvincular:
        m.pedido_bling = None
        m.bling_id = None
        m.classificacao = None
        m.vinculado_por = quem
        m.vinculado_em = agora
    elif body.pedido_bling:
        lojas_bling = await bling_store_ids_da_loja(
            session, await session.get(Integration, m.integration_id)
        )
        digitado = body.pedido_bling.strip()
        alvo = (
            await session.execute(
                select(BlingOrder.numero, BlingOrder.bling_id, BlingOrder.numeroloja)
                .where(
                    BlingOrder.numero == digitado,
                    BlingOrder.loja.in_(lojas_bling or {"-"}),
                )
                .limit(1)
            )
        ).first()
        if alvo is None and digitado:
            # 17/12 (M-1069): o nº do pedido na plataforma também vincula. Uma linha por
            # item no bling_orders: conta o nº de pedido DISTINTO (agrupa por número; um item
            # com bling_id vazio não vira "outro pedido"); pack do ML com 2 ou mais pedidos não
            # escolhe sozinho
            from sqlalchemy import func

            achados = (
                await session.execute(
                    select(
                        BlingOrder.numero,
                        func.max(BlingOrder.bling_id),
                        func.max(BlingOrder.numeroloja),
                    )
                    .where(
                        BlingOrder.numeroloja == digitado,
                        BlingOrder.numero.isnot(None),
                        BlingOrder.loja.in_(lojas_bling or {"-"}),
                    )
                    .group_by(BlingOrder.numero)
                    .order_by(BlingOrder.numero)
                )
            ).all()
            if len(achados) > 1:
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    detail={
                        "code": "pedido_ambiguo",
                        "pedido": digitado,
                        "opcoes": [
                            {"pedido_bling": str(a[0]), "numeroloja": a[2]} for a in achados
                        ],
                        "mensagem": (
                            f"o nº {digitado} é de {len(achados)} pedidos nesta conta: "
                            f"digite um destes: {', '.join(str(a[0]) for a in achados)}"
                        ),
                    },
                )
            alvo = achados[0] if achados else None
        if alvo is None:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND,
                detail={
                    "code": "pedido_bling_nao_encontrado",
                    "pedido": body.pedido_bling,
                    "loja": loja.conta,
                },
            )
        m.pedido_bling, m.bling_id = str(alvo[0]), alvo[1]
        numeroloja_achado = alvo[2]
        m.classificacao = None
        m.vinculado_por = quem
        m.vinculado_em = agora
    elif body.classificacao:
        if body.classificacao not in CLASSIFICACOES:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY, detail={"code": "classificacao_invalida"}
            )
        m.classificacao = body.classificacao
        m.pedido_bling = None
        m.bling_id = None
        m.vinculado_por = quem
        m.vinculado_em = agora
    else:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail={"code": "nada_a_fazer"})
    await session.flush()
    await recalcular_loja(session, loja)
    await session.commit()
    await session.refresh(m)
    # 17/12 (M-1069): o nº do pedido ligado na plataforma, para a tela escrever "Vinculado
    # ao pedido <nº>" (o da Conciliação; sem ele, o do pedido achado)
    pedido_numeroloja: str | None = None
    if m.pedido_bling:
        pedido_numeroloja = (
            await session.execute(
                select(ConciliacaoPedido.numeroloja).where(
                    ConciliacaoPedido.integration_id == m.integration_id,
                    ConciliacaoPedido.pedido_bling == m.pedido_bling,
                )
            )
        ).scalar_one_or_none() or numeroloja_achado
    return {
        "movimento": _movimento_out(m),
        "status": _status_movimento(m, None),
        "pedido_numeroloja": pedido_numeroloja,
    }


@router.post("/dias/{dia}/fechar")
async def fechar_dia(
    dia: date,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_PERM_PAINEL_EDIT)],
    loja: str | None = None,
    motivo: str | None = None,
) -> dict[str, Any]:
    if dia >= datetime.now(_BRT).date():
        # 16/10 (revisão, aprovado): hoje ainda recebe lançamentos; o botão fechava
        # hoje e até dias futuros
        raise HTTPException(
            422, detail={"code": "so_ate_ontem", "mensagem": "só dá pra fechar até ontem"}
        )
    alvo = await _loja_ou_404(session, loja, escrita=True)
    await _travar_loja(session, alvo.integration_id)  # fechar × vincular × robô (2ª rodada)
    saldo_ant = await _saldo_anterior(session, alvo, dia)
    movs = await _movimentos_do_dia(session, alvo, dia, saldo_ant)
    pendentes = [m for m in movs if not m.pedido_bling and not m.classificacao]
    if any(aguardando_repasse(m) for m in movs):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": "aguardando_repasse",
                "mensagem": (
                    "a TikTok ainda não pagou este extrato; o robô fecha o dia quando pagar"
                ),
            },
        )
    if pendentes:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": "dia_com_pendencias",
                "pendentes": len(pendentes),
                "mensagem": "toda linha precisa de um destino",
            },
        )
    totais = _totais_do_dia(movs, saldo_ant)
    motivo = (motivo or "").strip() or None
    dif = totais["diferenca"]
    if dif is not None and abs(dif) > 0.05 and not motivo:
        # 16/10 (revisão, aprovado): o robô só fecha com diferença ≤ 0,05; à mão, com o
        # saldo diferente, só com motivo (fica gravado no dia)
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": "saldo_nao_bate",
                "diferenca": dif,
                "mensagem": (
                    f"o saldo não bate ({dif:+.2f}); pra fechar assim mesmo, informe o motivo"
                ),
            },
        )
    agora = datetime.now(UTC)
    quem = nome_do_usuario(user)[:120]
    row = (
        await session.execute(
            select(ConciliacaoDia).where(
                ConciliacaoDia.integration_id == alvo.integration_id, ConciliacaoDia.dia == dia
            )
        )
    ).scalar_one_or_none()
    if row is None:
        row = ConciliacaoDia(integration_id=alvo.integration_id, dia=dia)
        session.add(row)
    for k in ("saldo_inicial", "creditos", "debitos", "saldo_final", "saldo_informado"):
        setattr(row, k, Decimal(str(totais[k])) if totais[k] is not None else None)
    row.linhas = totais["linhas"]
    row.pendentes = 0
    row.fechado_em = agora
    row.fechado_por = quem
    row.fechado_motivo = motivo if (dif is not None and abs(dif) > 0.05) else None
    row.reaberto_em = row.reaberto_por = row.reaberto_motivo = None
    await session.commit()
    return {
        "dia": dia.isoformat(),
        "fechado": {"em": agora.isoformat(), "por": quem, "motivo": row.fechado_motivo},
        "totais": totais,
    }


@router.post("/dias/{dia}/reabrir")
async def reabrir_dia(
    dia: date,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_PERM_PAINEL_EDIT)],
    loja: str | None = None,
    motivo: str | None = None,
) -> dict[str, Any]:
    alvo = await _loja_ou_404(session, loja, escrita=True)
    await _travar_loja(session, alvo.integration_id)
    row = (
        await session.execute(
            select(ConciliacaoDia).where(
                ConciliacaoDia.integration_id == alvo.integration_id, ConciliacaoDia.dia == dia
            )
        )
    ).scalar_one_or_none()
    quem = nome_do_usuario(user)[:120]
    reaberto = None
    if row is not None and row.fechado_em is not None:
        # 16/10 (revisão, aprovado): fica gravado quem reabriu — o robô não refecha
        # o que a pessoa reabriu
        row.fechado_em = None
        row.fechado_por = None
        row.fechado_motivo = None
        row.reaberto_em = datetime.now(UTC)
        row.reaberto_por = quem
        row.reaberto_motivo = (motivo or "").strip() or "reaberto à mão"
        reaberto = {"em": row.reaberto_em.isoformat(), "por": quem, "motivo": row.reaberto_motivo}
        await session.commit()
    return {"dia": dia.isoformat(), "fechado": None, "reaberto": reaberto}


# --- Resumo (tela de entrada) e Fechamento do mês ----------------------------------
# Passo 2d (14/10/2026, "Ok" do Vinicius). Resumo: uma linha por loja ligada com o
# dia de ontem (fechou? pendentes? saldo bate?), as pendências dos pedidos e o mês
# até ontem; "Onde agir hoje" é a mesma lista que o vigia vai mandar no Threema.
# Fechamento: o mês por loja — vendas (pela data do pedido), caixa (pela data do
# movimento, com "ajustes de meses anteriores"), a fatura do ML (resumo × detalhes)
# e os dias fechados.

_ETAPAS_PENDENTES = ("pendencia", "reaberto")
# 23/11 (Vinicius: "eu marco como conferido, não era pra sumir?", mig 0504): conferido =
# "já vi, estou esperando". O pedido em pendência sai do Onde agir (e do Threema) e vai
# pra lista "Conferidos, esperando"; volta sozinho quando muda algo do que a pessoa viu
# (situação, etapa, recebido ou custo) ou quando chega a data de olhar de novo.
CONFERIDO_DIAS_PADRAO = 7


def _valor_da_foto(v: Any) -> str | None:
    return None if v is None else str(Decimal(str(v)).quantize(Decimal("0.01")))


def _foto_do_pedido(p: ConciliacaoPedido) -> dict[str, Any]:
    """O que a pessoa viu quando marcou conferido (revisão cética 23/11: a diferença e o
    último movimento também — previsto que muda, reserva que chega atrasada)."""
    return {
        "situacao": p.situacao,
        "etapa": p.etapa,
        "recebido": _valor_da_foto(p.recebido),
        "custo": _valor_da_foto(p.custo),
        "dif": _valor_da_foto(p.dif_previsto_recebido),
        "ultimo_movimento_em": p.ultimo_movimento_em.isoformat()
        if p.ultimo_movimento_em
        else None,
    }


def _mesmo_valor(a: Any, b: Any) -> bool:
    if a is None or b is None:
        return a is None and b is None
    try:
        return Decimal(str(a)) == Decimal(str(b))
    except InvalidOperation:
        return False


def _mesma_hora(a: Any, b: datetime | None) -> bool:
    if a is None or b is None:
        return a is None and b is None
    try:
        return datetime.fromisoformat(str(a)) == b
    except ValueError:
        return False


def _esperando(p: ConciliacaoPedido, hoje: date) -> bool:
    """Conferido e nada mudou desde então: fora do Onde agir. Uma regra só (em Python):
    o Resumo carrega os conferidos em pendência da loja (poucos) e aplica esta."""
    foto = p.conferido_foto
    if not p.conferido_em or not isinstance(foto, dict) or p.etapa not in _ETAPAS_PENDENTES:
        return False
    if p.conferido_ate is not None and p.conferido_ate <= hoje:
        return False
    return (
        foto.get("situacao") == p.situacao
        and foto.get("etapa") == p.etapa
        and _mesmo_valor(foto.get("recebido"), p.recebido)
        and _mesmo_valor(foto.get("custo"), p.custo)
        and _mesmo_valor(foto.get("dif"), p.dif_previsto_recebido)
        and _mesma_hora(foto.get("ultimo_movimento_em"), p.ultimo_movimento_em)
    )


def _casa_filtro(p: ConciliacaoPedido, filtro: dict[str, str]) -> bool:
    """O pedido entraria no "Ver pedidos" deste cartão?"""
    if "situacao" in filtro and p.situacao not in filtro["situacao"].split(","):
        return False
    return "etapa" not in filtro or p.etapa in filtro["etapa"].split(",")


# 11/11: vale também pra loja por arquivo — o robô baixa o CSV todo dia às 06:00 (eram
# 7 dias, da época do envio à mão, e a KFA ficou 2 dias sem leitura contando "fechado")
_ATRASO_EXTRATO = timedelta(hours=36)
# fuso como literal: com parâmetro ligado o Postgres não acha timezone(varchar, timestamptz)
_FUSO_SQL = literal_column("'America/Sao_Paulo'")


def _extrato_nao_lido(loja: ConciliacaoLoja, dia: date, agora: datetime) -> bool:
    """O extrato de `dia` ainda falta? (11/11, Vinicius, KFA Amazon: o robô do CSV falhou
    2 dias com a Amazon pedindo login, o dia aparecia "sem movimento", contava como
    fechado e ninguém foi avisado.) Falta quando a loja nunca foi lida, a última leitura
    tem mais de 36 h ou a última tentativa do robô falhou — mas só nos dias que a última
    leitura não cobriu inteiros: dia anterior à data dela já foi lido e segue "sem
    movimento" (senão todo dia parado do mês virava "extrato não lido")."""
    ultimo = loja.ultimo_extrato_em
    if ultimo is None:
        return True
    if dia < ultimo.astimezone(_BRT).date():
        return False
    return agora - ultimo > _ATRASO_EXTRATO or (loja.ultimo_erro or "").startswith("robô:")


def _erro_legivel(erro: str | None) -> str:
    """O erro da loja pra tela. O do robô chega como JSON ('robô: {"ok":false,"reason":
    "needs_manual_login: a Amazon pediu login…"}'): sai só o motivo, e o login pedido
    diz o que fazer."""
    if not (erro or "").startswith("robô:"):
        return erro or ""
    resto = (erro or "")[len("robô:") :].strip()
    try:
        motivo = str(json.loads(resto).get("reason") or resto)
    except (ValueError, AttributeError):
        motivo = resto  # cortado em 200 ou texto puro
    if motivo.startswith("needs_manual_login"):
        motivo = (
            motivo.split(":", 1)[1].strip() if ":" in motivo else "a plataforma pediu login"
        ) + " — alguém precisa entrar no perfil e digitar o código"
    return f"robô: {motivo}"


def _mes_range(mes: str | None) -> tuple[date, date]:
    """'AAAA-MM' → (primeiro dia, primeiro dia do mês seguinte)."""
    hoje = datetime.now(_BRT).date()
    try:
        ini = date.fromisoformat(f"{mes}-01") if mes else hoje.replace(day=1)
    except ValueError as exc:
        raise HTTPException(422, "mês inválido") from exc
    fim = (
        ini.replace(year=ini.year + 1, month=1)
        if ini.month == 12
        else ini.replace(month=ini.month + 1)
    )
    return ini, fim


async def _somas_pedidos(
    session: AsyncSession, loja: ConciliacaoLoja, ini: date, fim: date
) -> dict[str, Any]:
    """Totais dos pedidos da loja vendidos em [ini, fim) — os mesmos cartões da aba Pedidos."""
    ped = ConciliacaoPedido
    conds = [
        ped.integration_id == loja.integration_id,
        ped.data_pedido >= datetime.combine(ini, datetime.min.time(), tzinfo=_BRT),
        ped.data_pedido < datetime.combine(fim, datetime.min.time(), tzinfo=_BRT),
    ]
    s = (
        await session.execute(
            select(
                func.count(),
                func.sum(ped.venda_valor),
                func.sum(_sem_desfeita_ml(ped.venda_tarifa)),
                func.sum(_sem_desfeita_ml(ped.venda_frete)),
                func.sum(ped.fatura_parcelamento),
                func.sum(_sem_desfeita_ml(ped.venda_cupom)),
                func.sum(_sem_desfeita_ml(ped.venda_liquido)),
                func.sum(ped.recebido),
                func.sum(ped.saidas_depois),
                func.sum(ped.custo),
                func.sum(ped.reembolso),
                func.sum(ped.sobrou),
                func.count(
                    sa_case((ped.liberado_em.isnot(None) & (ped.situacao != "cancelado"), 1))
                ),
                func.count(
                    sa_case((ped.liberado_em.isnot(None) & (ped.situacao == "cancelado"), 1))
                ),
                # 19/10 (revisão): custo só dos pedidos que já têm "sobrou" — a margem
                # dividia o sobrou dos liberados pelo custo de todos (6,27% na empresa)
                func.sum(sa_case((ped.sobrou.isnot(None), ped.custo), else_=0)),
                func.sum(ped.rateio),
            ).where(*conds)
        )
    ).one()
    por_situacao = dict(
        (
            await session.execute(
                select(ped.situacao, func.count()).where(*conds).group_by(ped.situacao)
            )
        ).all()
    )
    por_etapa = dict(
        (
            await session.execute(select(ped.etapa, func.count()).where(*conds).group_by(ped.etapa))
        ).all()
    )
    custo = s[9] or Decimal("0")
    sobrou = s[11] or Decimal("0")
    custo_liberados = s[14] or Decimal("0")
    return {
        "pedidos": s[0],
        "vendido": _num(s[1] or 0),
        "tarifa": _num(s[2] or 0),
        "frete": _num(s[3] or 0),
        "parcelamento": _num(s[4] or 0),
        "cupom": _num(s[5] or 0),
        "previsto": _num(s[6] or 0),
        "recebido": _num(s[7] or 0),
        "estornos": _num(s[8] or 0),
        "custo": _num(custo),
        "custo_liberados": _num(custo_liberados),
        "reembolso": _num(s[10] or 0),
        "rateio": _num(s[15] or 0),
        "sobrou": _num(sobrou),
        "margem": _num((sobrou / custo_liberados).quantize(Decimal("0.0001")))
        if custo_liberados > 0
        else None,
        "liberados": s[12],
        "liberados_cancelados": s[13],
        "finalizados": por_etapa.get("finalizado", 0),
        "por_situacao": por_situacao,
        "por_etapa": por_etapa,
    }


async def _ajustes_anteriores(
    session: AsyncSession, loja: ConciliacaoLoja, ini: date, fim: date
) -> tuple[float, int]:
    """Dinheiro do extrato em [ini, fim) que é de pedido de ANTES de `ini` (ou
    "anterior ao início"): o que o mês carrega de meses passados. (valor, linhas)"""
    mov = ConciliacaoMovimento
    ped = ConciliacaoPedido
    ini_dt = datetime.combine(ini, datetime.min.time(), tzinfo=_BRT)
    fim_dt = datetime.combine(fim, datetime.min.time(), tzinfo=_BRT)
    valor, n = (
        await session.execute(
            select(func.sum(mov.credito - mov.debito), func.count())
            .select_from(mov)
            .outerjoin(
                ped,
                (ped.integration_id == mov.integration_id) & (ped.pedido_bling == mov.pedido_bling),
            )
            .where(
                mov.integration_id == loja.integration_id,
                mov.origem.in_(ORIGENS_EXTRATO),
                mov.data >= ini_dt,
                mov.data < fim_dt,
                mov.tipo != "saque",
                mov.tipo.not_in(tuple(TIPOS_RESERVA_SET)),
                or_(mov.classificacao == "anterior_ao_inicio", ped.data_pedido < ini_dt),
            )
        )
    ).one()
    return float(valor or 0), int(n or 0)


async def _saldo_real_amazon(
    session: AsyncSession, loja: ConciliacaoLoja
) -> dict[str, Any] | None:
    """O último saldo que a Amazon informou na leitura do extrato."""
    sync = ConciliacaoSync
    detalhe = (
        await session.execute(
            select(sync.detalhe)
            .where(
                sync.integration_id == loja.integration_id,
                sync.origem == ORIGEM_AMAZON,
                sync.status == "lido",
                sync.detalhe["saldo_amazon"].has_key("disponivel"),
            )
            .order_by(sync.lido_em.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    return detalhe["saldo_amazon"] if detalhe else None


async def _saldo_real_temu(session: AsyncSession, loja: ConciliacaoLoja) -> dict[str, Any] | None:
    """O saldo que a tela da Temu mostrava na última leitura do robô (17/11)."""
    from app.models.conciliacao import ORIGEM_TEMU

    sync = ConciliacaoSync
    detalhe = (
        await session.execute(
            select(sync.detalhe)
            .where(
                sync.integration_id == loja.integration_id,
                sync.origem == ORIGEM_TEMU,
                sync.status == "lido",
                sync.detalhe["saldo_temu"].has_key("total"),
            )
            .order_by(sync.lido_em.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    return detalhe["saldo_temu"] if detalhe else None


async def _dinheiro_da_loja(session: AsyncSession, loja: ConciliacaoLoja) -> dict[str, Any]:
    """Onde o dinheiro está agora (bloco "Dinheiro nas plataformas", 15/10): na conta
    (último saldo informado pela plataforma), preso a liberar (líquido previsto das
    vendas ainda não liberadas) e reservado em disputa (só ML: reservas abertas)."""
    mov = ConciliacaoMovimento
    ultima = (
        await session.execute(
            select(mov.data)
            .where(
                mov.integration_id == loja.integration_id,
                mov.origem.in_(ORIGENS_EXTRATO),
                mov.saldo_apos.isnot(None),
            )
            .order_by(mov.data.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    na_conta = None
    saldo_em = None
    if ultima is not None:
        # 16/10, revisão: com a âncora do dia anterior a ordem das linhas do mesmo
        # segundo é a certa — e a última linha (o saldo de agora) também
        dia_ultimo = ultima.astimezone(_BRT).date()
        saldo_ant = await _saldo_anterior(session, loja, dia_ultimo)
        movs = await _movimentos_do_dia(session, loja, dia_ultimo, saldo_ant)
        na_conta = _totais_do_dia(movs, saldo_ant)["saldo_informado"]
        saldo_em = ultima.isoformat()
    ped = ConciliacaoPedido
    a_liberar, n_liberar = (
        await session.execute(
            select(func.sum(ped.venda_liquido), func.count()).where(
                ped.integration_id == loja.integration_id,
                ped.situacao.in_(("aguardando", "vencido")),
                ped.venda_liquido.isnot(None),
            )
        )
    ).one()
    # 19/10 (revisão): toda reserva retida conta (reclamação, estorno, frete de
    # devolução, pagamento) — só a reserva pro saque fica fora (é o saque em andamento).
    # 09/11 (Vinicius): o segurado pra dívida que a pessoa marcou "Reserva" (as contas
    # do ML bloqueadas, saldo inteiro segurado em 08/11) também é dinheiro retido.
    reservado = (
        await session.execute(
            select(func.sum(mov.debito - mov.credito)).where(
                mov.integration_id == loja.integration_id,
                mov.origem.in_(ORIGENS_EXTRATO),
                or_(
                    mov.tipo.in_(_RESERVAS_RETIDAS),
                    (mov.tipo == "cobranca_divida") & (mov.classificacao == "reserva"),
                ),
            )
        )
    ).scalar_one()
    plataforma = getattr(loja.platform, "value", str(loja.platform))
    a_receber = None
    nota = None
    if plataforma == "tiktok":
        # a TikTok não guarda saldo: o extrato vai pro banco; o que ela ainda não pagou
        # (extrato PROCESSING/FAILED) é "a receber"
        na_conta = saldo_em = None
        mov_tt = ConciliacaoMovimento
        v = (
            await session.execute(
                select(func.sum(mov_tt.credito - mov_tt.debito)).where(
                    mov_tt.integration_id == loja.integration_id,
                    mov_tt.origem == ORIGEM_TIKTOK,
                    mov_tt.raw["_payment_status"].astext.in_(AGUARDANDO),
                )
            )
        ).scalar()
        a_receber = _num(v or 0)
    preso = None
    if plataforma == "amazon":
        # reserva por data de entrega: lançamentos ainda DEFERRED. Na conta = liberado
        # (saldo total − preso); a liberar = o que está preso + o que ainda não lançou
        preso_v, n_preso = (
            await session.execute(
                select(func.sum(mov.credito - mov.debito), func.count()).where(
                    mov.integration_id == loja.integration_id,
                    mov.origem.in_(ORIGENS_EXTRATO),
                    mov.tipo.in_(("venda_liberada", "estorno")),
                    mov.sub_tipo == "DEFERRED",
                )
            )
        ).one()
        preso = max(_num(preso_v or 0) or 0.0, 0.0)
        real = await _saldo_real_amazon(session, loja)
        if real is not None:
            # 05/11: como a Amazon informa. O saldo somado aqui parte de zero em 24/10 e
            # não conhece o que ela já guardava antes disso
            na_conta = float(real["disponivel"])
            preso = max(float(real["retido"]), 0.0)
            n_preso = real["retido_linhas"]
            saldo_em = real["lido_em"]
        elif na_conta is not None:
            na_conta = round(na_conta - preso, 2)
            nota = "soma do painel desde o início: a Amazon não informou o saldo"
        # pedido cujo dinheiro está preso já entra pelo "preso": não soma de novo pela
        # venda (16/10 à noite: kia mostrava 151 mil, o certo ~75 mil)
        presos_sq = select(mov.pedido_bling).where(
            mov.integration_id == loja.integration_id,
            mov.sub_tipo == "DEFERRED",
            mov.pedido_bling.isnot(None),
        )
        a_liberar, n_liberar = (
            await session.execute(
                select(func.sum(ped.venda_liquido), func.count()).where(
                    ped.integration_id == loja.integration_id,
                    ped.situacao.in_(("aguardando", "vencido")),
                    ped.venda_liquido.isnot(None),
                    ped.pedido_bling.notin_(presos_sq),
                )
            )
        ).one()
        a_liberar = (a_liberar or 0) + Decimal(str(preso))
        n_liberar = (n_liberar or 0) + int(n_preso or 0)
        if loja.modo_extrato == "upload":
            # o arquivo de transações não traz os repasses pro banco: o saldo não fecha
            na_conta = saldo_em = None
            nota = "por arquivo: repasses pro banco não entram"
    if plataforma == "temu":
        # como a Temu informa (Saldo total da tela = reserva + fundos disponíveis): o
        # saldo da última linha fica velho se a Temu mexer no saldo sem linha no extrato
        real_temu = await _saldo_real_temu(session, loja)
        if real_temu is not None and real_temu.get("total") is not None:
            na_conta = float(real_temu["total"])
            saldo_em = real_temu.get("lido_em") or saldo_em
    return {
        "na_conta": na_conta,
        "saldo_em": saldo_em,
        "nota": nota,
        "a_liberar": _num(a_liberar or 0),
        "a_liberar_pedidos": int(n_liberar or 0),
        "preso": preso,
        "a_receber": a_receber,
        # reserva aberta antes do início e solta depois deixaria negativo: zero é o piso
        "reservado": max(_num(reservado or 0) or 0.0, 0.0) if plataforma == "ml" else None,
    }


def _soma_dict(destino: dict[str, Any], origem: dict[str, Any]) -> None:
    for k, v in origem.items():
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            destino[k] = (destino.get(k) or 0) + v


# 19/11 (tarefa 14): "rateado" saiu pros pedidos (o Sobrou já desconta) — sem isto o Ads
# da Amazon (tipo publicidade) caía em penalidades e contava duas vezes
_CLASSIFICACOES_QUE_NAO_SAO_COBRANCA = ("saque", "reserva", "venda_desfeita", "rateado")
_TIPOS_SEM_PEDIDO_QUE_SAO_COBRANCA = (
    "ajuste_shopee",
    "compensacao_shopee",
    "ajuste_amazon",
    "ajuste_tiktok",
    "outro",
    "credito",
    "publicidade",
    "imposto",
)


_TIPOS_PAGAMENTO_DA_FATURA = ("fatura_cobrada", "cobranca_divida")


def _balde_cobranca(tipo: str, classificacao: str | None, com_pedido: bool) -> str | None:
    """Em que balde do quadro "Cobranças da plataforma" a linha cai; None = não é cobrança
    sem pedido (venda com pedido, saque, reserva, venda desfeita).

    09/11 (Vinicius: "precisamos acabar com esse fatura ML"): o pagamento da fatura do ML
    no saldo do MP não é custo — tarifa, frete, parcelamento e devolução já saíram de cada
    venda, e o que sobra pra pagar é o Product Ads, que entra em Publicidade pelas linhas
    da própria fatura (`_filtro_cobrancas`). Contar o pagamento seria contar duas vezes.
    Pagamento/segurado SEM classificação (maior que a dívida da fatura) é sem dono."""
    if classificacao == "anterior_ao_inicio":
        return "anteriores"
    if com_pedido or classificacao in _CLASSIFICACOES_QUE_NAO_SAO_COBRANCA:
        return None
    if tipo in TIPOS_RESERVA_SET or tipo == "saque":
        return None
    if classificacao == "imposto":
        # 09/11: o DIFAL vai pro pedido; o que ficou classificado "imposto" à mão (antes
        # de a opção sair) cai junto das penalidades e ajustes
        return "penalidades"
    if classificacao == "publicidade":
        return "publicidade"
    if classificacao == "fatura_ml":
        return None
    if tipo in _TIPOS_PAGAMENTO_DA_FATURA and classificacao is None:
        return "penalidades"
    if tipo in _TIPOS_SEM_PEDIDO_QUE_SAO_COBRANCA or classificacao in ("ajuste", "outro"):
        return "penalidades"
    return None


def _saiu_da_cobranca(tipo: str, c: Any, d: Any, pago_res: Any) -> float:
    """Quanto saiu (positivo = a plataforma tirou): a fatura cobrada do saldo desconta a
    parte paga com o segurado pra dívida (que já está na linha do segurado)."""
    if tipo == "fatura_cobrada":
        return float(d or 0) - float(pago_res or 0)
    return float(d or 0) - float(c or 0)


_EXTRAS_VAZIO = {
    "total": 0.0,
    "sem_dono": 0,
    "publicidade": 0.0,
    "penalidades": 0.0,
}


def _filtro_cobrancas() -> Any:
    """Linhas que o quadro de cobranças lê: o extrato (caixa) e, do ML, o Product Ads
    linha a linha da fatura, pela data da cobrança (09/11) — no ML o Ads não sai do saldo
    à parte, vem dentro do pagamento da fatura."""
    from sqlalchemy import and_, or_

    mov = ConciliacaoMovimento
    return or_(
        mov.origem.in_(ORIGENS_EXTRATO),
        and_(mov.origem == ORIGEM_FATURA, mov.tipo == "fatura_publicidade"),
    )


async def _cobrancas_extras_por_dia(
    session: AsyncSession, lojas: list[ConciliacaoLoja], ini_dt: datetime, fim_dt: datetime
) -> dict[date, dict[str, Any]]:
    """Coluna "Cobranças extras (sem pedido)" do bloco Dias (19/10, Vinicius): por dia,
    somando as lojas, o que a plataforma tirou sem pedido — e quantas linhas ainda sem dono."""
    from sqlalchemy import Numeric, cast

    mov = ConciliacaoMovimento
    ids = [loja.integration_id for loja in lojas]
    if not ids:
        return {}
    dia_local = func.date(func.timezone(_FUSO_SQL, mov.data))
    pago = cast(func.coalesce(mov.raw["_pago_com_reserva"].astext, "0"), Numeric(14, 2))
    rows = (
        await session.execute(
            select(
                dia_local,
                mov.tipo,
                mov.classificacao,
                mov.pedido_bling.isnot(None),
                func.count(),
                func.sum(mov.credito),
                func.sum(mov.debito),
                func.sum(pago),
            )
            .where(
                mov.integration_id.in_(ids),
                _filtro_cobrancas(),
                mov.data >= ini_dt,
                mov.data < fim_dt,
            )
            .group_by(dia_local, mov.tipo, mov.classificacao, mov.pedido_bling.isnot(None))
        )
    ).all()
    por_dia: dict[date, dict[str, Any]] = {}
    for d, tipo, classificacao, com_pedido, n, c, deb, pago_res in rows:
        balde = _balde_cobranca(tipo, classificacao, com_pedido)
        if balde in (None, "anteriores"):
            continue
        e = por_dia.setdefault(d, dict(_EXTRAS_VAZIO))
        saiu = _saiu_da_cobranca(tipo, c, deb, pago_res)
        e[balde] = round(e[balde] + saiu, 2)
        e["total"] = round(e["total"] + saiu, 2)
        if balde == "penalidades" and classificacao is None:
            e["sem_dono"] += int(n or 0)
    return por_dia


async def _resultado_mes(
    session: AsyncSession, loja: ConciliacaoLoja, ini: date, fim: date
) -> dict[str, Any]:
    """Bloco "Resultado do mês" (maquete aprovada em 19/10; a tela ainda não libera):
    (1) o que entrou de pedidos do mês pela data do movimento (fora reservas, saques e
    o preso da Amazon) e os saques; (2) os pedidos vendidos desde o início que liberaram
    no mês (pela data da liberação): recebido − custo − reembolso − frete pago fora −
    rateio de despesa = sobrou (19/11: a parte no rateio dos cancelados — e de todo pedido
    que terminou sem liberar, fora aguardando/vencido — vem à parte). Cobranças sem pedido e
    "anteriores ao início" vêm de `_cobrancas_da_plataforma`."""
    from sqlalchemy import and_, or_

    mov = ConciliacaoMovimento
    ped = ConciliacaoPedido
    ini_dt = datetime.combine(ini, datetime.min.time(), tzinfo=_BRT)
    fim_dt = datetime.combine(fim, datetime.min.time(), tzinfo=_BRT)
    entrou = (
        await session.execute(
            select(func.sum(mov.credito - mov.debito))
            .select_from(mov)
            .join(
                ped,
                (ped.integration_id == mov.integration_id) & (ped.pedido_bling == mov.pedido_bling),
            )
            .where(
                mov.integration_id == loja.integration_id,
                mov.origem.in_(ORIGENS_EXTRATO),
                mov.data >= ini_dt,
                mov.data < fim_dt,
                mov.tipo.notin_(tuple(TIPOS_RESERVA_SET)),
                mov.tipo != "saque",
                or_(mov.sub_tipo.is_(None), mov.sub_tipo != "DEFERRED"),
                ped.data_pedido >= ini_dt,
            )
        )
    ).scalar()
    saques = (
        await session.execute(
            select(func.sum(mov.debito - mov.credito)).where(
                mov.integration_id == loja.integration_id,
                mov.origem.in_(ORIGENS_EXTRATO),
                mov.data >= ini_dt,
                mov.data < fim_dt,
                mov.tipo == "saque",
            )
        )
    ).scalar()
    s = (
        await session.execute(
            select(
                func.count(),
                func.sum(ped.recebido),
                func.sum(ped.custo),
                func.sum(ped.reembolso),
                func.sum(ped.venda_frete_pago),
                func.sum(ped.sobrou),
                func.sum(ped.rateio),
            ).where(
                ped.integration_id == loja.integration_id,
                ped.liberado_em >= ini_dt,
                ped.liberado_em < fim_dt,
                ped.situacao != "cancelado",
            )
        )
    ).one()
    # 19/11 (tarefa 14): o cancelado fica fora da conta acima, mas a parte dele num rateio
    # de despesa continua nele (a despesa existiu): soma à parte, pela liberação ou, sem
    # ela, pela data da venda — senão a parte sumia do mês. O mesmo para TODO pedido que
    # terminou SEM liberação e não espera mais dinheiro (saiu da loja, sem venda, "nada
    # liberou e saiu/entrou X", compensação da TikTok…: ele nunca entra nos liberados).
    # Só aguardando/vencido ainda esperam: a parte entra quando liberarem. O que já
    # liberou está na conta acima (não conta duas vezes).
    quando = func.coalesce(ped.liberado_em, ped.data_pedido)
    cancelados = (
        await session.execute(
            select(func.count(), func.sum(ped.rateio)).where(
                ped.integration_id == loja.integration_id,
                or_(
                    ped.situacao == "cancelado",
                    and_(
                        ped.liberado_em.is_(None),
                        ped.situacao.notin_(("aguardando", "vencido")),
                    ),
                ),
                ped.rateio.isnot(None),
                quando >= ini_dt,
                quando < fim_dt,
            )
        )
    ).one()
    return {
        "entrou_pedidos_mes": round(float(entrou or 0), 2),
        "saques": round(float(saques or 0), 2),
        "liberados": int(s[0] or 0),
        "liberados_recebido": round(float(s[1] or 0), 2),
        "liberados_custo": round(float(s[2] or 0), 2),
        "liberados_reembolso": round(float(s[3] or 0), 2),
        "liberados_frete_pago": round(float(s[4] or 0), 2),
        "liberados_sobrou": round(float(s[5] or 0), 2),
        # já descontado do "liberados_sobrou" (como o frete pago fora)
        "liberados_rateio": round(float(s[6] or 0), 2),
        "cancelados_rateio": round(float(cancelados[1] or 0), 2),
        "cancelados_rateio_pedidos": int(cancelados[0] or 0),
    }


def _somar_cobrancas(rows: Iterable[Sequence[Any]]) -> dict[str, Any]:
    """Soma nos baldes do quadro. Cada linha: tipo, classificação, tem pedido, quantas,
    crédito, débito e o que foi pago com o segurado."""
    out: dict[str, Any] = {
        "publicidade": 0.0,
        "penalidades": 0.0,
        "penalidades_linhas": 0,
        "sem_dono": 0,
        "sem_dono_valor": 0.0,
        "anteriores_entrou": 0.0,
        "anteriores_saiu": 0.0,
        "anteriores_linhas": 0,
        # 19/11 (tarefa 14): linha informativa "Rateado para pedidos" — NÃO soma no total
        # (a despesa já sai do Sobrou dos pedidos); o dono continua vendo quanto gastou
        "rateado": 0.0,
        "rateado_linhas": 0,
    }
    for tipo, classificacao, com_pedido, n, c, d, pago_res in rows:
        if classificacao == RATEADO and not com_pedido:
            out["rateado"] += _saiu_da_cobranca(tipo, c, d, pago_res)
            out["rateado_linhas"] += n
            continue
        balde = _balde_cobranca(tipo, classificacao, com_pedido)
        if balde is None:
            continue
        if balde == "anteriores":
            out["anteriores_entrou"] += float(c or 0)
            out["anteriores_saiu"] += float(d or 0)
            out["anteriores_linhas"] += n
            continue
        saiu = _saiu_da_cobranca(tipo, c, d, pago_res)
        out[balde] += saiu
        if balde == "penalidades":
            out["penalidades_linhas"] += n
            if classificacao is None:
                out["sem_dono"] += n
                out["sem_dono_valor"] += saiu
    return {k: (round(v, 2) if isinstance(v, float) else v) for k, v in out.items()}


async def _cobrancas_da_plataforma(
    session: AsyncSession, loja: ConciliacaoLoja, ini: date, fim: date
) -> dict[str, Any]:
    """Quadro "Cobranças da plataforma" (19/10, Vinicius): o que a plataforma tirou (ou
    devolveu) SEM pedido no período, pela data do movimento — não entra no resultado dos
    pedidos e por isso tinha que aparecer em algum lugar. Publicidade é classificada pelo
    robô (o Ads do ML vem das linhas da fatura, pela data da cobrança); penalidades e
    ajustes ficam sem dono até alguém classificar (contados à parte); o pagamento da
    fatura do ML não entra (09/11: é o Ads já contado), nem o ICMS DIFAL (09/11: vai pro
    pedido); e o que é de pedido anterior ao início aparece como entrou/saiu à parte."""
    from sqlalchemy import Numeric, cast

    mov = ConciliacaoMovimento
    ini_dt = datetime.combine(ini, datetime.min.time(), tzinfo=_BRT)
    fim_dt = datetime.combine(fim, datetime.min.time(), tzinfo=_BRT)
    pago = cast(func.coalesce(mov.raw["_pago_com_reserva"].astext, "0"), Numeric(14, 2))
    rows = (
        await session.execute(
            select(
                mov.tipo,
                mov.classificacao,
                mov.pedido_bling.isnot(None),
                func.count(),
                func.sum(mov.credito),
                func.sum(mov.debito),
                func.sum(pago),
            )
            .where(
                mov.integration_id == loja.integration_id,
                _filtro_cobrancas(),
                mov.data >= ini_dt,
                mov.data < fim_dt,
            )
            .group_by(mov.tipo, mov.classificacao, mov.pedido_bling.isnot(None))
        )
    ).all()
    return _somar_cobrancas(rows)


async def _cobrancas_por_mes(
    session: AsyncSession, lojas: list[ConciliacaoLoja], ate: date
) -> list[dict[str, Any]]:
    """Quadro "Cobranças da plataforma" por mês (Cairo 06/11/2026: "por mês igual no de
    cima"): os mesmos meses e o mesmo fim do bloco de dias, do mais novo pro mais velho.
    Cada mês traz a empresa, o marketplace e a loja, pra tela abrir um dentro do outro."""
    from sqlalchemy import Numeric, cast

    por_integracao = {loja.integration_id: loja for loja in lojas}
    if not por_integracao:
        return []
    mov = ConciliacaoMovimento
    ini_dt, _ = _janela_dia(_primeiro_dia_do_resumo(lojas, ate))
    _, fim_dt = _janela_dia(ate)
    mes_local = func.to_char(func.timezone(_FUSO_SQL, mov.data), literal_column("'YYYY-MM'"))
    com_pedido = mov.pedido_bling.isnot(None)
    pago = cast(func.coalesce(mov.raw["_pago_com_reserva"].astext, "0"), Numeric(14, 2))
    linhas: dict[tuple[str, Any], list[Sequence[Any]]] = defaultdict(list)
    for iid, mes, *resto in (
        await session.execute(
            select(
                mov.integration_id,
                mes_local,
                mov.tipo,
                mov.classificacao,
                com_pedido,
                func.count(),
                func.sum(mov.credito),
                func.sum(mov.debito),
                func.sum(pago),
            )
            .where(
                mov.integration_id.in_(por_integracao),
                _filtro_cobrancas(),
                mov.data >= ini_dt,
                mov.data < fim_dt,
            )
            .group_by(mov.integration_id, mes_local, mov.tipo, mov.classificacao, com_pedido)
        )
    ).all():
        linhas[mes, iid].append(resto)
    meses: dict[str, dict[str, Any]] = {}
    for (mes, iid), da_loja in linhas.items():
        loja = por_integracao[iid]
        plataforma = getattr(loja.platform, "value", str(loja.platform))
        cobrancas = _somar_cobrancas(da_loja)
        bloco = meses.setdefault(
            mes, {"mes": mes, "empresa": {}, "por_plataforma": {}, "lojas": {}}
        )
        bloco["lojas"][loja.conta] = cobrancas
        for soma in (bloco["empresa"], bloco["por_plataforma"].setdefault(plataforma, {})):
            _soma_dict(soma, cobrancas)
            for k, v in soma.items():
                if isinstance(v, float):
                    soma[k] = round(v, 2)
    return [meses[m] for m in sorted(meses, reverse=True)]


@router.get("/resumo")
async def resumo_geral(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_PERM_PAINEL)],
    dia: date | None = None,
) -> dict[str, Any]:
    return await montar_resumo(session, dia)


def _fatura_problema(loja: ConciliacaoLoja, plataforma: str, agora: datetime) -> str | None:
    """ML: a última rodada da fatura falhou (erro guardado na loja) ou a fatura nunca
    foi lida. Texto pronto pra tela; None quando está tudo certo."""
    if plataforma != "ml":
        return None
    erro = loja.ultimo_erro or ""
    if erro.startswith("fatura:"):
        return f"fatura não lida · {erro[len('fatura:') :].strip()[:90]}"
    return None


def _janela_dia(dia: date) -> tuple[datetime, datetime]:
    ini = datetime.combine(dia, datetime.min.time(), tzinfo=_BRT)
    return ini, ini + timedelta(days=1)


_EVENTOS_DIA = (
    # chave, coluna da data, condição
    ("estornados", "ultimo_movimento_em", ("situacao", "estornado_depois")),
    ("a_menos", "liberado_em", ("situacao", "recebido_a_menos")),
    ("falta_frete", "liberado_em", ("situacao", "falta_frete")),
    ("reabertos", "etapa_em", ("etapa", "reaberto")),
    ("pendencia", "etapa_em", ("etapa", "pendencia")),
    ("vencidos", "previsao_liberacao", ("situacao", "vencido")),
    ("em_disputa", "ultimo_movimento_em", ("situacao", "em_disputa")),
)
_ROTULO_EVENTO = {
    "estornados": "estornado(s) depois",
    "a_menos": "recebido(s) a menos",
    "falta_frete": "sem frete do Melhor Envio",
    "reabertos": "reaberto(s)",
    "pendencia": "pendência(s) aberta(s)",
    "vencidos": "vencido(s)",
    "em_disputa": "em disputa (dinheiro retido)",
}


async def _eventos_do_dia(
    session: AsyncSession, loja: ConciliacaoLoja, dia: date
) -> dict[str, int]:
    """O que aconteceu com os pedidos da loja NAQUELE dia (16/10, Vinicius: a obs do
    dia é só do dia): estorno lançado, liberado a menos, reaberto, pendência aberta,
    vencido. Pendência de outro dia não aparece no dia errado."""
    ini, fim = _janela_dia(dia)
    ped = ConciliacaoPedido
    colunas = []
    for _chave, col, (campo, valor) in _EVENTOS_DIA:
        c = getattr(ped, col)
        colunas.append(
            func.sum(sa_case((sa_and(getattr(ped, campo) == valor, c >= ini, c < fim), 1), else_=0))
        )
    row = (
        await session.execute(select(*colunas).where(ped.integration_id == loja.integration_id))
    ).one()
    return {chave: int(v or 0) for (chave, _c, _cond), v in zip(_EVENTOS_DIA, row, strict=True)}


_MESES_NO_RESUMO = 3


def _obs_de_eventos(ev: dict[str, int]) -> list[str]:
    return [f"{ev[k]} {_ROTULO_EVENTO[k]}" for k, _c, _cond in _EVENTOS_DIA if ev.get(k)]


def _primeiro_dia_do_resumo(lojas: list[ConciliacaoLoja], ate: date) -> date:
    mes_inicial = ate.year * 12 + ate.month - _MESES_NO_RESUMO
    de = date(mes_inicial // 12, mes_inicial % 12 + 1, 1)
    if lojas:
        # 28/10 (Vinicius: "deixa como se tivesse início dia 24/10"): antes do início de
        # todas as lojas não há dia — a lista não mostra "todos fechados" vazios
        de = max(de, min(loja.inicio for loja in lojas))
    return de


async def _resumo_dos_dias(
    session: AsyncSession, lojas: list[ConciliacaoLoja], ate: date
) -> list[dict[str, Any]]:
    """Bloco "Dias" do Resumo (16/10): um dia por linha, com quantas lojas fecharam,
    quantas não tiveram movimento, quantas esperam o repasse da TikTok e quantas ainda
    têm pendência (com o nome e o motivo), mais a obs do que aconteceu no dia. Desde
    05/11 a tela junta por mês: vêm os meses inteiros (`_MESES_NO_RESUMO`)."""
    de = _primeiro_dia_do_resumo(lojas, ate)
    ini_dt, _ = _janela_dia(de)
    _, fim_dt = _janela_dia(ate)
    agora = datetime.now(UTC)
    mov = ConciliacaoMovimento
    dia_local = func.date(func.timezone(_FUSO_SQL, mov.data))
    linhas_por: dict[tuple[Any, date], tuple[int, int, int, int]] = {}
    for iid, d, total, pend, aguard, falhou in (
        await session.execute(
            select(
                mov.integration_id,
                dia_local,
                func.count(),
                func.sum(
                    sa_case(
                        (sa_and(mov.pedido_bling.is_(None), mov.classificacao.is_(None)), 1),
                        else_=0,
                    )
                ),
                func.sum(sa_case((mov.raw["_payment_status"].astext.in_(AGUARDANDO), 1), else_=0)),
                func.sum(
                    sa_case(
                        (mov.raw["_payment_status"].astext.in_(["FAILED", "SEM_REPASSE"]), 1),
                        else_=0,
                    )
                ),
            )
            .where(mov.origem.in_(ORIGENS_EXTRATO), mov.data >= ini_dt, mov.data < fim_dt)
            .group_by(mov.integration_id, dia_local)
        )
    ).all():
        linhas_por[(iid, d)] = (
            int(total or 0),
            int(pend or 0),
            int(aguard or 0),
            int(falhou or 0),
        )
    fechados = {
        (iid, d)
        for iid, d in (
            await session.execute(
                select(ConciliacaoDia.integration_id, ConciliacaoDia.dia).where(
                    ConciliacaoDia.dia >= de,
                    ConciliacaoDia.dia <= ate,
                    ConciliacaoDia.fechado_em.isnot(None),
                )
            )
        ).all()
    }
    conta_por_id = {loja.integration_id: loja.conta for loja in lojas}
    extras_por_dia = await _cobrancas_extras_por_dia(session, lojas, ini_dt, fim_dt)
    ped = ConciliacaoPedido
    eventos: dict[date, dict[str, list[tuple[str, int]]]] = {}
    for chave, col, (campo, valor) in _EVENTOS_DIA:
        c = getattr(ped, col)
        for iid, d, qtd in (
            await session.execute(
                select(
                    ped.integration_id,
                    func.date(func.timezone(_FUSO_SQL, c)),
                    func.count(),
                )
                .where(getattr(ped, campo) == valor, c >= ini_dt, c < fim_dt)
                .group_by(ped.integration_id, func.date(func.timezone(_FUSO_SQL, c)))
            )
        ).all():
            nome = conta_por_id.get(iid)
            if nome:
                eventos.setdefault(d, {}).setdefault(chave, []).append((nome, int(qtd or 0)))
    saida: list[dict[str, Any]] = []
    d = ate
    while d >= de:
        fech = sem_mov = aguardando = 0
        pendentes: list[dict[str, str]] = []
        for loja in lojas:
            if d < loja.inicio:
                continue
            if (loja.integration_id, d) in fechados:
                fech += 1
                continue
            linhas = linhas_por.get((loja.integration_id, d))
            if not linhas:
                atrasado = _extrato_nao_lido(loja, d, agora)
                plat = getattr(loja.platform, "value", str(loja.platform))
                if atrasado:
                    pendentes.append({"conta": loja.conta, "motivo": "extrato não lido"})
                elif _fatura_problema(loja, plat, agora):
                    pendentes.append({"conta": loja.conta, "motivo": "fatura não lida"})
                else:
                    sem_mov += 1
                continue
            total, pend, aguard, falhou = linhas
            if pend:
                pendentes.append({"conta": loja.conta, "motivo": f"{pend} linha(s) sem dono"})
                continue
            saldo_ant = await _saldo_anterior(session, loja, d)
            movs = await _movimentos_do_dia(session, loja, d, saldo_ant)
            totais = _totais_do_dia(movs, saldo_ant)
            dif = totais["diferenca"]
            if dif is not None and abs(dif) > 0.05:
                pendentes.append({"conta": loja.conta, "motivo": f"saldo não bate ({dif:+.2f})"})
                continue
            if falhou:
                # 16/10, revisão: repasse FAILED da TikTok não é dia fechado — é pendência
                pendentes.append(
                    {"conta": loja.conta, "motivo": "repasse falhou, a TikTok tenta de novo"}
                )
                continue
            if aguard:
                aguardando += 1
                continue
            pendentes.append({"conta": loja.conta, "motivo": "pronto pra fechar"})
        obs: list[str] = []
        for chave, _c, _cond in _EVENTOS_DIA:
            lista = eventos.get(d, {}).get(chave) or []
            if lista:
                qtd = sum(q for _n, q in lista)
                nomes = [nm for nm, _q in lista]
                extra = f" (+{len(nomes) - 3})" if len(nomes) > 3 else ""
                obs.append(f"{qtd} {_ROTULO_EVENTO[chave]} ({', '.join(nomes[:3])}{extra})")
        saida.append(
            {
                "dia": d.isoformat(),
                # sem movimento (lido) e aguardando repasse contam como fechados; os dois
                # números ao lado são só o detalhe
                "fechados": fech + sem_mov + aguardando,
                "sem_movimento": sem_mov,
                "aguardando_repasse": aguardando,
                "com_pendencia": len(pendentes),
                "pendentes": pendentes,
                "obs": obs,
                # 19/10 (Vinicius): o que a plataforma tirou sem pedido naquele dia
                "cobrancas_extras": extras_por_dia.get(d, dict(_EXTRAS_VAZIO)),
            }
        )
        d -= timedelta(days=1)
    return saida


async def montar_resumo(session: AsyncSession, dia: date | None = None) -> dict[str, Any]:
    """O Resumo (tela de entrada) e a lista "Onde agir hoje" — a mesma lista que o
    Vigia de Conciliação registra na Ouvidoria e manda no Threema (15/10)."""
    dia = dia or _ontem()
    agora = datetime.now(UTC)
    mes_ini = dia.replace(day=1)
    lojas_out: list[dict[str, Any]] = []
    agir: list[dict[str, Any]] = []
    # 23/11: conferido e nada mudou = esperando, fora do Onde agir (lista à parte)
    hoje = agora.astimezone(_BRT).date()
    esperando: list[dict[str, Any]] = []
    por_plataforma: dict[str, dict[str, Any]] = {}
    empresa: dict[str, Any] = {"lojas": 0}
    lojas = await lojas_ativas(session)
    # 19/11 (tarefa 14): rateio de despesa cuja linha sumiu (ou deixou de ser "rateado")
    # e o recálculo não conseguiu religar
    orfaos_rateio = await contar_orfaos(session, [loja.integration_id for loja in lojas])
    for loja in lojas:
        plataforma = getattr(loja.platform, "value", str(loja.platform))
        saldo_ant = await _saldo_anterior(session, loja, dia)
        movs = await _movimentos_do_dia(session, loja, dia, saldo_ant)
        pedidos_do_dia = {
            p.pedido_bling: p
            for p in (
                await session.execute(
                    select(ConciliacaoPedido).where(
                        ConciliacaoPedido.integration_id == loja.integration_id,
                        ConciliacaoPedido.pedido_bling.in_(
                            {m.pedido_bling for m in movs if m.pedido_bling} or {"-"}
                        ),
                    )
                )
            ).scalars()
        }
        contagem: dict[str, int] = {
            "automatico": 0,
            "manual": 0,
            "classificado": 0,
            "anterior": 0,
            "pendente": 0,
            "divergente": 0,
        }
        for m in movs:
            contagem[_status_movimento(m, pedidos_do_dia.get(m.pedido_bling or ""))] += 1
        totais = _totais_do_dia(movs, saldo_ant)
        fechado = (
            await session.execute(
                select(ConciliacaoDia).where(
                    ConciliacaoDia.integration_id == loja.integration_id, ConciliacaoDia.dia == dia
                )
            )
        ).scalar_one_or_none()
        ped = ConciliacaoPedido
        base = [ped.integration_id == loja.integration_id]
        por_etapa = dict(
            (
                await session.execute(
                    select(ped.etapa, func.count()).where(*base).group_by(ped.etapa)
                )
            ).all()
        )
        # 16/10 (revisão): só o que ainda está em aberto — pedido finalizado com motivo
        # continuava cobrando no "Onde agir" (kia 302142)
        por_situacao: Counter[str] = Counter()
        devolvidas = 0
        for situacao, etapa, qtd in (
            await session.execute(
                select(ped.situacao, ped.etapa, func.count())
                .where(*base, ped.etapa.in_(_ETAPAS_PENDENTES))
                .group_by(ped.situacao, ped.etapa)
            )
        ).all():
            por_situacao[situacao] += qtd
            # 05/11 (ATV 305950): "bateu" em pendência só existe na venda devolvida; o
            # reaberto que bateu já aparece no cartão dos reabertos
            if situacao == "bateu" and etapa == "pendencia":
                devolvidas = qtd
        conferidos = (
            (
                await session.execute(
                    select(ped).where(
                        *base, ped.etapa.in_(_ETAPAS_PENDENTES), ped.conferido_em.isnot(None)
                    )
                )
            )
            .scalars()
            .all()
        )
        esperando_loja = [p for p in conferidos if _esperando(p, hoje)]
        for p in esperando_loja:
            # fora das contagens (cartões, "reabertos", "não liberados")
            por_etapa[p.etapa] = por_etapa.get(p.etapa, 0) - 1
            por_situacao[p.situacao] -= 1
            if p.situacao == "bateu" and p.etapa == "pendencia":
                devolvidas -= 1
        for p in esperando_loja:
            esperando.append(
                {
                    "loja": loja.conta,
                    "pedido": p.pedido_bling,
                    # 17/12 (M-1069): o nº na plataforma para a tela ("pedido" é a chave)
                    "numeroloja": p.numeroloja,
                    "situacao_label": rotulo_situacao(p),
                    "etapa": p.etapa,
                    "dif": _num(p.dif_previsto_recebido),
                    "motivo": p.conferido_motivo or p.observacao,
                    "por": p.conferido_por,
                    "em": p.conferido_em.isoformat() if p.conferido_em else None,
                    "ate": p.conferido_ate.isoformat() if p.conferido_ate else None,
                }
            )
        mes = await _somas_pedidos(session, loja, mes_ini, dia + timedelta(days=1))
        mes["ajustes_meses_anteriores"], mes["ajustes_qtd"] = await _ajustes_anteriores(
            session, loja, mes_ini, dia + timedelta(days=1)
        )
        extrato_atrasado = dia >= loja.inicio and _extrato_nao_lido(loja, dia, agora)
        saldo_bate = totais["diferenca"] is not None and abs(totais["diferenca"]) <= 0.05
        sem_movimento = totais["linhas"] == 0
        nao_pagos = [m for m in movs if aguardando_repasse(m)]
        repasse_falhou = any(
            str((m.raw or {}).get("_payment_status") or "").upper() in ("FAILED", "SEM_REPASSE")
            for m in nao_pagos
        )
        # 16/10 (Vinicius): fatura do ML com erro não pode ficar escondida atrás de um
        # "fechado" verde — a loja aparece "fatura não lida" até a leitura passar
        fatura_problema = _fatura_problema(loja, plataforma, agora)
        if fatura_problema and not (fechado and fechado.fechado_em):
            # dia já fechado continua "fechado" (2ª rodada); o aviso fica em problemas
            dia_status, dia_texto = "fatura_nao_lida", "fatura não lida"
        elif fechado and fechado.fechado_em:
            dia_status, dia_texto = "fechado", f"fechado por {fechado.fechado_por}"
        elif sem_movimento and extrato_atrasado:
            dia_status, dia_texto = "extrato_nao_lido", "extrato não lido"
        elif sem_movimento:
            dia_status, dia_texto = "sem_movimento", "sem movimento"
        elif contagem["pendente"] == 0 and saldo_bate and repasse_falhou:
            dia_status, dia_texto = "repasse_falhou", "repasse falhou, a TikTok tenta de novo"
        elif contagem["pendente"] == 0 and saldo_bate and nao_pagos:
            dia_status, dia_texto = (
                "aguardando_repasse",
                "liquidado, aguardando o repasse da TikTok",
            )
        elif contagem["pendente"] == 0 and saldo_bate:
            dia_status, dia_texto = "pronto", "100% casado, saldo bate — pode fechar"
        else:
            dia_status, dia_texto = "aberto", "não fechou"
        reabertos = por_etapa.get("reaberto", 0)
        pendencias = por_etapa.get("pendencia", 0)
        vencidos = por_situacao.get("vencido", 0)
        a_menos = por_situacao.get("recebido_a_menos", 0)
        a_mais = por_situacao.get("recebido_a_mais", 0)
        sem_venda = por_situacao.get("sem_venda", 0)
        fora_da_loja = por_situacao.get("fora_da_loja", 0)
        sem_frete = por_situacao.get("falta_frete", 0)
        estornados = por_situacao.get("estornado_depois", 0)
        em_disputa = por_situacao.get("em_disputa", 0)
        problemas: list[str] = []
        if contagem["pendente"]:
            problemas.append(f"{contagem['pendente']} linha(s) sem dono")
        if totais["diferenca"] is not None and not saldo_bate:
            problemas.append(f"saldo não bate ({totais['diferenca']:+.2f})")
        if extrato_atrasado:
            problemas.append("extrato não lido")
        if fatura_problema:
            problemas.append(fatura_problema)
        if reabertos:
            problemas.append(f"{reabertos} reaberto(s)")
        if vencidos:
            problemas.append(f"{vencidos} sem liberação vencido(s)")
        if a_menos:
            problemas.append(f"{a_menos} recebido(s) a menos")
        if a_mais:
            problemas.append(f"{a_mais} recebido(s) a mais")
        if sem_venda:
            problemas.append(f"{sem_venda} venda(s) não lida(s) com dinheiro")
        if fora_da_loja:
            problemas.append(f"{fora_da_loja} pedido(s) que saíram da conta")
        if estornados:
            problemas.append(f"{estornados} estornado(s) depois")
        if em_disputa:
            problemas.append(f"{em_disputa} em disputa (dinheiro retido)")
        if devolvidas:
            problemas.append(f"{devolvidas} venda(s) devolvida(s)")
        if loja.ultimo_erro:
            problemas.append(f"erro: {_erro_legivel(loja.ultimo_erro)[:120]}")
        # Só o dia (16/10, Vinicius): o que trava o dia e o que aconteceu nele
        problemas_dia: list[str] = []
        if contagem["pendente"]:
            problemas_dia.append(f"{contagem['pendente']} linha(s) sem dono")
        if totais["diferenca"] is not None and not saldo_bate:
            problemas_dia.append(f"saldo não bate ({totais['diferenca']:+.2f})")
        if extrato_atrasado:
            problemas_dia.append("extrato não lido")
        if fatura_problema:
            problemas_dia.append(fatura_problema)
        if loja.ultimo_erro and not (loja.ultimo_erro.startswith("fatura:") and fatura_problema):
            # 26/10 (Vinicius): inteiro — cortado em 80 sumia o "de quanto/que dia" do extrato
            problemas_dia.append(f"erro: {_erro_legivel(loja.ultimo_erro)}")
        if fechado and not fechado.fechado_em and fechado.reaberto_motivo:
            problemas_dia.append(
                f"dia reaberto por {fechado.reaberto_por}: {fechado.reaberto_motivo}"
            )
        eventos_dia = await _eventos_do_dia(session, loja, dia)
        obs_dia = _obs_de_eventos(eventos_dia)
        dinheiro = await _dinheiro_da_loja(session, loja)
        cobrancas = await _cobrancas_da_plataforma(session, loja, mes_ini, dia + timedelta(days=1))
        resultado_mes = await _resultado_mes(session, loja, mes_ini, dia + timedelta(days=1))
        linha = {
            "conta": loja.conta,
            "platform": plataforma,
            "inicio": loja.inicio.isoformat(),
            "modo_extrato": loja.modo_extrato,
            "dinheiro": dinheiro,
            "cobrancas": cobrancas,
            "resultado_mes": resultado_mes,
            "dia": {
                "status": dia_status,
                "texto": dia_texto,
                "linhas": totais["linhas"],
                "pendentes": contagem["pendente"],
                "divergentes": contagem["divergente"],
                "saldo_bate": saldo_bate if totais["linhas"] else None,
                "diferenca": totais["diferenca"],
                "fechado_em": fechado.fechado_em.isoformat()
                if fechado and fechado.fechado_em
                else None,
                "fechado_por": fechado.fechado_por if fechado else None,
            },
            "pedidos": {
                "pendencia": pendencias,
                "reabertos": reabertos,
                "esperando": len(esperando_loja),
                "aguardando": por_etapa.get("aguardando", 0),
                "finalizados": por_etapa.get("finalizado", 0),
                "conciliados": por_etapa.get("conciliado", 0),
                "vencidos": vencidos,
                "recebido_a_menos": a_menos,
                "recebido_a_mais": a_mais,
                "sem_venda": sem_venda,
                "fora_da_loja": fora_da_loja,
                "estornados": estornados,
                "em_disputa": em_disputa,
            },
            "leituras": {
                "extrato_em": loja.ultimo_extrato_em.isoformat()
                if loja.ultimo_extrato_em
                else None,
                "fatura_em": loja.ultimo_fatura_em.isoformat() if loja.ultimo_fatura_em else None,
                "recalculo_em": loja.ultimo_recalculo_em.isoformat()
                if loja.ultimo_recalculo_em
                else None,
                "extrato_atrasado": extrato_atrasado,
                "erro": loja.ultimo_erro,
            },
            "mes": mes,
            "rateio_orfao": orfaos_rateio.get(loja.integration_id, 0),
            "eventos_dia": eventos_dia,
            "obs_dia": obs_dia,
            "problemas_dia": problemas_dia,
            "situacao": " · ".join(problemas)
            if problemas
            else ("dia fechado" if dia_status == "fechado" else "tudo certo"),
            "gravidade": "bad"
            if (contagem["pendente"] or extrato_atrasado or (totais["linhas"] and not saldo_bate))
            else ("warn" if problemas else "ok"),
        }
        lojas_out.append(linha)
        agir_da_loja = len(agir)
        # Onde agir hoje
        if contagem["pendente"] or (totais["linhas"] and not saldo_bate):
            agir.append(
                {
                    "gravidade": "bad",
                    "loja": loja.conta,
                    "titulo": " · ".join(
                        [loja.conta]
                        + (
                            [f"{contagem['pendente']} linha(s) sem dono"]
                            if contagem["pendente"]
                            else []
                        )
                        + (
                            []
                            if saldo_bate or totais["diferenca"] is None
                            else [f"saldo não bate ({totais['diferenca']:+.2f})"]
                        )
                    ),
                    "detalhe": (
                        f"extrato de {dia:%d/%m}: {totais['linhas']} movimentos, "
                        f"{contagem['pendente']} pendentes"
                    ),
                    "acao": "extrato",
                    "dia": dia.isoformat(),
                }
            )
        if fatura_problema:
            agir.append(
                {
                    "gravidade": "bad",
                    "loja": loja.conta,
                    "titulo": f"{loja.conta} · fatura do ML não lida",
                    "detalhe": fatura_problema,
                    "acao": "sincronizar",
                    "dia": dia.isoformat(),
                }
            )
        if extrato_atrasado:
            agir.append(
                {
                    "gravidade": "bad",
                    "loja": loja.conta,
                    "titulo": f"{loja.conta} · extrato não lido",
                    "detalhe": (
                        f"última leitura {loja.ultimo_extrato_em.astimezone(_BRT):%d/%m %H:%M}"
                        if loja.ultimo_extrato_em
                        else "nunca lido"
                    )
                    + (f" · {_erro_legivel(loja.ultimo_erro)[:140]}" if loja.ultimo_erro else ""),
                    "acao": "sincronizar",
                    "dia": dia.isoformat(),
                }
            )
        if reabertos:
            agir.append(
                {
                    "gravidade": "warn",
                    "loja": loja.conta,
                    "titulo": f"{loja.conta} · {reabertos} pedido(s) reaberto(s)",
                    "detalhe": "chegou movimento novo depois de finalizado",
                    "acao": "pedidos",
                    "filtro": {"etapa": "reaberto"},
                }
            )
        if vencidos:
            agir.append(
                {
                    "gravidade": "warn",
                    "loja": loja.conta,
                    "titulo": f"{loja.conta} · {vencidos} venda(s) sem liberação, prazo vencido",
                    "detalhe": "abrir chamado de repasse",
                    "acao": "pedidos",
                    "filtro": {"situacao": "vencido", "etapa": "pendencia,reaberto"},
                }
            )
        if sem_frete:
            agir.append(
                {
                    "gravidade": "warn",
                    "loja": loja.conta,
                    "titulo": (
                        f"{loja.conta} · {sem_frete} envio(s) próprio(s) "
                        "sem o frete do Melhor Envio"
                    ),
                    "detalhe": "o Melhor Envio ainda não trouxe o envio (ou o token está fora)",
                    "acao": "pedidos",
                    "filtro": {"situacao": "falta_frete", "etapa": "pendencia,reaberto"},
                }
            )
        if a_menos:
            agir.append(
                {
                    "gravidade": "warn",
                    "loja": loja.conta,
                    "titulo": f"{loja.conta} · {a_menos} recebido(s) a menos",
                    "detalhe": "conferir o motivo e finalizar com motivo, ou abrir chamado",
                    "acao": "pedidos",
                    "filtro": {"situacao": "recebido_a_menos", "etapa": "pendencia,reaberto"},
                }
            )
        if estornados:
            agir.append(
                {
                    "gravidade": "warn",
                    "loja": loja.conta,
                    "titulo": f"{loja.conta} · {estornados} estornado(s) depois de liberar",
                    "detalhe": "mediação, estorno ou chargeback depois do dinheiro entrar",
                    "acao": "pedidos",
                    "filtro": {"situacao": "estornado_depois", "etapa": "pendencia,reaberto"},
                }
            )
        if em_disputa:
            agir.append(
                {
                    "gravidade": "warn",
                    "loja": loja.conta,
                    "titulo": f"{loja.conta} · {em_disputa} em disputa (dinheiro retido)",
                    "detalhe": (
                        "liberou, mas a plataforma reteve parte em reserva por reclamação/estorno; "
                        "acompanhar o chamado até a reserva voltar (ou virar mediação)"
                    ),
                    "acao": "pedidos",
                    "filtro": {"situacao": "em_disputa", "etapa": "pendencia,reaberto"},
                }
            )
        # 16/10 (revisão): "recebido a mais", "venda não lida com dinheiro" e "saiu da
        # loja" não geravam item — 8 pendências da Poofy (ml) invisíveis
        if a_mais:
            agir.append(
                {
                    "gravidade": "warn",
                    "loja": loja.conta,
                    "titulo": f"{loja.conta} · {a_mais} recebido(s) a mais",
                    "detalhe": "entrou mais que o previsto: conferir a venda, finalizar com motivo",
                    "acao": "pedidos",
                    "filtro": {"situacao": "recebido_a_mais", "etapa": "pendencia,reaberto"},
                }
            )
        if sem_venda:
            agir.append(
                {
                    "gravidade": "warn",
                    "loja": loja.conta,
                    "titulo": f"{loja.conta} · {sem_venda} venda(s) não lida(s) com dinheiro",
                    # Temu (17/11): a venda não vem da Margem — é o previsto que o robô lê
                    # na tela antes de a Temu pagar
                    "detalhe": (
                        "a Temu pagou antes de o robô ler o previsto: conferir o valor e "
                        "finalizar com motivo"
                        if getattr(loja.platform, "value", str(loja.platform)) == "temu"
                        else "entrou dinheiro, mas a Margem ainda não leu a venda"
                    ),
                    "acao": "pedidos",
                    "filtro": {"situacao": "sem_venda", "etapa": "pendencia,reaberto"},
                }
            )
        if fora_da_loja:
            agir.append(
                {
                    "gravidade": "warn",
                    "loja": loja.conta,
                    "titulo": f"{loja.conta} · {fora_da_loja} pedido(s) que saíram da conta",
                    "detalhe": "apagado ou mudou de loja no Bling: finalizar ou religar as linhas",
                    "acao": "pedidos",
                    "filtro": {"situacao": "fora_da_loja", "etapa": "pendencia,reaberto"},
                }
            )
        if devolvidas:
            agir.append(
                {
                    "gravidade": "warn",
                    "loja": loja.conta,
                    "titulo": f"{loja.conta} · {devolvidas} venda(s) devolvida(s)",
                    "detalhe": "recebeu zero ou menos: finalizar decidindo manter ou zerar o custo",
                    "acao": "pedidos",
                    "filtro": {"situacao": "bateu", "etapa": "pendencia"},
                }
            )
        if orfaos_rateio.get(loja.integration_id):
            n_orfaos = orfaos_rateio[loja.integration_id]
            agir.append(
                {
                    "gravidade": "warn",
                    "loja": loja.conta,
                    "titulo": f"{loja.conta} · {n_orfaos} rateio(s) com linha de despesa sumida",
                    "detalhe": (
                        "a linha do extrato/fatura que foi rateada sumiu ou mudou: conferir o "
                        "rateio e desfazer (ou refazer) se for o caso"
                    ),
                    "acao": "rateios",
                    "rateio_orfao": n_orfaos,
                }
            )
        if dia_status == "pronto":
            agir.append(
                {
                    "gravidade": "ok",
                    "loja": loja.conta,
                    "titulo": f"{loja.conta} · dia {dia:%d/%m} pronto pra fechar",
                    "detalhe": "100% das linhas com destino e saldo batendo",
                    "acao": "extrato",
                    "dia": dia.isoformat(),
                }
            )
        # 23/11 (revisão cética): o cartão conta sem os esperando, mas o "Ver pedidos" lista
        # todos — o cartão diz quantos a mais vão aparecer (com a etiqueta "esperando")
        for item in agir[agir_da_loja:]:
            filtro = item.get("filtro")
            if not filtro:
                continue
            n = sum(1 for p in esperando_loja if _casa_filtro(p, filtro))
            if n:
                item["detalhe"] += f" · +{n} conferido(s) esperando, na lista também"
        plat = por_plataforma.setdefault(plataforma, {"lojas": 0})
        plat["lojas"] += 1
        for bloco_d in (plat, empresa):
            d = bloco_d.setdefault(
                "dinheiro",
                {"na_conta": 0.0, "a_liberar": 0.0, "a_liberar_pedidos": 0, "reservado": 0.0},
            )
            d["na_conta"] = round(d["na_conta"] + (dinheiro["na_conta"] or 0), 2)
            d["a_liberar"] = round(d["a_liberar"] + (dinheiro["a_liberar"] or 0), 2)
            d["a_liberar_pedidos"] += dinheiro["a_liberar_pedidos"]
            d["reservado"] = round(d["reservado"] + (dinheiro["reservado"] or 0), 2)
            cob = bloco_d.setdefault("cobrancas", {})
            _soma_dict(cob, cobrancas)
            for k, v in cob.items():
                if isinstance(v, float):
                    cob[k] = round(v, 2)
            rm = bloco_d.setdefault("resultado_mes", {})
            _soma_dict(rm, resultado_mes)
            for k, v in rm.items():
                if isinstance(v, float):
                    rm[k] = round(v, 2)
        _soma_dict(
            plat, {k: v for k, v in mes.items() if k not in ("margem", "por_situacao", "por_etapa")}
        )
        empresa["lojas"] += 1
        _soma_dict(
            empresa,
            {k: v for k, v in mes.items() if k not in ("margem", "por_situacao", "por_etapa")},
        )
    for bloco in (*por_plataforma.values(), empresa):
        custo = bloco.get("custo_liberados") or 0
        bloco["margem"] = round((bloco.get("sobrou") or 0) / custo, 4) if custo else None
    ordem = {"bad": 0, "warn": 1, "ok": 2}
    agir.sort(key=lambda x: (ordem.get(x["gravidade"], 9), x["loja"]))
    return {
        "dia": dia.isoformat(),
        "mes": mes_ini.isoformat()[:7],
        # 28/10: o painel começa no início mais antigo das lojas (24/10); a tela não
        # volta antes dele
        "inicio": min(loja.inicio for loja in lojas).isoformat() if lojas else None,
        "lojas": lojas_out,
        # a lista fica fixa nos últimos 15 dias até ontem (clicar num dia só troca a
        # tabela de cima; antes cada clique empurrava a lista pro passado — 16/10)
        "dias": await _resumo_dos_dias(session, lojas, max(dia, _ontem())),
        "cobrancas_meses": await _cobrancas_por_mes(session, lojas, max(dia, _ontem())),
        "agir": agir,
        "esperando": sorted(esperando, key=lambda x: (x["ate"] or "9999", x["loja"], x["pedido"])),
        "por_plataforma": por_plataforma,
        "empresa": empresa,
        "cartoes": {
            "lojas": len(lojas_out),
            # 16/10 (Vinicius): sem movimento com extrato lido e "aguardando o repasse"
            # da TikTok contam como dia fechado (verde, com obs)
            "dias_fechados": sum(
                1
                for x in lojas_out
                if x["dia"]["status"] in ("fechado", "sem_movimento", "aguardando_repasse")
            ),
            "dias_prontos": sum(1 for x in lojas_out if x["dia"]["status"] == "pronto"),
            "pendentes": sum(x["dia"]["pendentes"] for x in lojas_out),
            "reabertos": sum(x["pedidos"]["reabertos"] for x in lojas_out),
            "vencidos": sum(x["pedidos"]["vencidos"] for x in lojas_out),
            "extrato_atrasado": sum(
                1
                for x in lojas_out
                if x["leituras"]["extrato_atrasado"] or x["dia"]["status"] == "fatura_nao_lida"
            ),
            "saldo_bate": sum(1 for x in lojas_out if x["dia"]["saldo_bate"]),
            "com_movimento": sum(1 for x in lojas_out if x["dia"]["linhas"]),
        },
    }


_TIPOS_CAIXA = {
    "venda_liberada": "liberado",
    "mediacao": "mediacoes",
    "mediacao_cancelada": "mediacoes_canceladas",
    "estorno": "estornos",
    "chargeback": "chargebacks",
    "frete": "frete",
    "frete_cancelado": "frete",
    "frete_devolucao": "frete",
    "saque": "saques",
}


@router.get("/fechamento")
async def fechamento_do_mes(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_PERM_PAINEL)],
    loja: str | None = None,
    mes: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}$")] = None,
) -> dict[str, Any]:
    alvo = await _loja_ou_404(session, loja)
    ini, fim_mes = _mes_range(mes)
    # 16/10, revisão: o mês corrente para em ontem (hoje ainda está mudando) — vendas,
    # caixa e dias no MESMO corte; antes o caixa ia até hoje contra o saldo de ontem
    fim = max(ini, min(fim_mes, _ontem() + timedelta(days=1)))
    ini_dt = datetime.combine(ini, datetime.min.time(), tzinfo=_BRT)
    fim_dt = datetime.combine(fim, datetime.min.time(), tzinfo=_BRT)

    vendas = await _somas_pedidos(session, alvo, ini, fim)

    # Caixa: pela data do movimento, reservas de fora, com "ajustes de meses anteriores".
    mov = ConciliacaoMovimento
    pedd = ConciliacaoPedido
    rows = (
        await session.execute(
            select(
                mov.tipo,
                mov.sub_tipo,
                mov.classificacao,
                pedd.data_pedido,
                pedd.situacao,
                func.count(),
                func.sum(mov.credito),
                func.sum(mov.debito),
            )
            .select_from(mov)
            .outerjoin(
                pedd,
                (pedd.integration_id == mov.integration_id)
                & (pedd.pedido_bling == mov.pedido_bling),
            )
            .where(
                mov.integration_id == alvo.integration_id,
                mov.origem.in_(ORIGENS_EXTRATO),
                mov.data >= ini_dt,
                mov.data < fim_dt,
            )
            .group_by(mov.tipo, mov.sub_tipo, mov.classificacao, pedd.data_pedido, pedd.situacao)
        )
    ).all()
    caixa: dict[str, Any] = {
        "liberado": 0.0,
        "mediacoes": 0.0,
        "mediacoes_canceladas": 0.0,
        "estornos": 0.0,
        "chargebacks": 0.0,
        "frete": 0.0,
        "saques": 0.0,
        "outros": 0.0,
        "reservas_liquido": 0.0,
        # 19/10 (revisão): lançamento da Amazon ainda preso na reserva (DEFERRED) não é
        # dinheiro que entrou — kia mostrava "liberado 79.668,97" com 76.698,72 presos
        "preso_na_reserva": 0.0,
        "ajustes_meses_anteriores": 0.0,
        "ajustes_qtd": 0,
        # Cancelado por reclamação: o ML libera a venda e tira no mesmo dia
        # (liberação + mediação + estorno da tarifa = zero). Fica à parte pra
        # não parecer dinheiro que entrou.
        "cancelados_entrou": 0.0,
        "cancelados_saiu": 0.0,
        "cancelados_liquido": 0.0,
        "cancelados_linhas": 0,
        "linhas": 0,
    }
    for tipo, sub_tipo, classificacao, data_pedido, situacao_ped, n, c, d in rows:
        c = float(c or 0)
        d = float(d or 0)
        caixa["linhas"] += n
        if tipo in TIPOS_RESERVA_SET:
            caixa["reservas_liquido"] += c - d
            continue
        if tipo in ("venda_liberada", "estorno") and sub_tipo == "DEFERRED":
            caixa["preso_na_reserva"] += c - d
            continue
        anterior = classificacao == "anterior_ao_inicio" or (
            data_pedido is not None and data_pedido < ini_dt
        )
        if anterior and tipo != "saque":
            caixa["ajustes_meses_anteriores"] += c - d
            caixa["ajustes_qtd"] += n
            continue
        if situacao_ped == "cancelado" and tipo != "saque":
            caixa["cancelados_entrou"] += c
            caixa["cancelados_saiu"] += d
            caixa["cancelados_liquido"] += c - d
            caixa["cancelados_linhas"] += n
            continue
        chave = _TIPOS_CAIXA.get(tipo, "outros")
        caixa[chave] += c - d
    caixa = {k: (round(v, 2) if isinstance(v, float) else v) for k, v in caixa.items()}
    # O que entrou de verdade no mês (antes de tirar): vendas liberadas, menos o que
    # saiu por mediação/estorno/chargeback/frete, mais ajustes de meses anteriores.
    caixa["resultado_caixa"] = round(
        caixa["liberado"]
        + caixa["mediacoes"]
        + caixa["mediacoes_canceladas"]
        + caixa["estornos"]
        + caixa["chargebacks"]
        + caixa["frete"]
        + caixa["outros"]
        + caixa["cancelados_liquido"]
        + caixa["ajustes_meses_anteriores"],
        2,
    )
    # Tudo somado (com reservas, preso e saques) tem que ser saldo final − saldo inicial.
    caixa["movimento_liquido"] = round(
        caixa["resultado_caixa"]
        + caixa["reservas_liquido"]
        + caixa["preso_na_reserva"]
        + caixa["saques"],
        2,
    )

    # Dias do mês: linhas, pendentes, fechado — e o saldo do primeiro e do último dia.
    dias_resp = await listar_dias(
        session, _user, loja=alvo.conta, de=ini, ate=fim - timedelta(days=1)
    )
    dias = dias_resp["dias"]
    saldo_inicial = saldo_final = None
    if dias:
        # 16/10, revisão: a mesma âncora do Extrato (`_saldo_anterior`) — o saldo inicial
        # é o fechamento da véspera e a ordem das linhas do mesmo segundo é a certa
        d_ini = date.fromisoformat(dias[0]["dia"])
        d_fim = date.fromisoformat(dias[-1]["dia"])
        anc_ini = await _saldo_anterior(session, alvo, d_ini)
        anc_fim = await _saldo_anterior(session, alvo, d_fim)
        primeiro = await _movimentos_do_dia(session, alvo, d_ini, anc_ini)
        ultimo = await _movimentos_do_dia(session, alvo, d_fim, anc_fim)
        saldo_inicial = _totais_do_dia(primeiro, anc_ini)["saldo_inicial"]
        saldo_final = _totais_do_dia(ultimo, anc_fim)["saldo_informado"]

    # Fatura do ML: resumo do período (chave AAAA-MM-01) × soma dos detalhes lidos.
    chave = ini.strftime("%Y-%m-01")
    sync = (
        await session.execute(
            select(ConciliacaoSync).where(
                ConciliacaoSync.integration_id == alvo.integration_id,
                ConciliacaoSync.origem == "ml_fatura",
                ConciliacaoSync.chave == f"{chave}|resumo",
            )
        )
    ).scalar_one_or_none()
    resumo_ml = ((sync.detalhe or {}).get("resumo") if sync else None) or {}
    periodo = resumo_ml.get("period") or {}
    bill = resumo_ml.get("bill_includes") or {}
    fatura: dict[str, Any] = {
        "periodo": {
            "chave": chave,
            "de": periodo.get("date_from"),
            "ate": periodo.get("date_to"),
            "expira": periodo.get("expiration_date"),
        },
        "resumo_cobrancas": [
            {"tipo": c.get("type"), "label": c.get("label"), "valor": _num(c.get("amount"))}
            for c in (bill.get("charges") or [])
            if isinstance(c, dict)
        ],
        "resumo_bonificacoes": [
            {"tipo": c.get("type"), "label": c.get("label"), "valor": _num(c.get("amount"))}
            for c in (bill.get("bonuses") or [])
            if isinstance(c, dict)
        ],
        "resumo_total": _num(bill.get("total_amount")),
        "pago": resumo_ml.get("payment_collected") or {},
        "detalhes_por_sub_tipo": [],
        "detalhes_cobrancas": 0.0,
        "detalhes_bonificacoes": 0.0,
        "bonificacoes_mesma_fatura": 0.0,
        "bonificacoes_de_faturas_anteriores": 0.0,
        "bonificacoes_anteriores_linhas": 0,
        "lido_em": sync.lido_em.isoformat() if sync and sync.lido_em else None,
    }
    if periodo.get("date_from") and periodo.get("date_to"):
        p_ini = datetime.combine(
            date.fromisoformat(periodo["date_from"]), datetime.min.time(), tzinfo=_BRT
        )
        p_fim = datetime.combine(
            date.fromisoformat(periodo["date_to"]), datetime.min.time(), tzinfo=_BRT
        ) + timedelta(days=1)
        det = (
            await session.execute(
                select(
                    mov.sub_tipo,
                    mov.tipo,
                    func.count(),
                    func.sum(mov.debito),
                    func.sum(mov.credito),
                )
                .where(
                    mov.integration_id == alvo.integration_id,
                    mov.origem == "ml_fatura",
                    mov.data >= p_ini,
                    mov.data < p_fim,
                )
                .group_by(mov.sub_tipo, mov.tipo)
                .order_by(func.sum(mov.debito).desc())
            )
        ).all()
        fatura["detalhes_por_sub_tipo"] = [
            {
                "sub_tipo": st,
                "tipo": t,
                "linhas": n,
                "cobrado": _num(d or 0),
                "bonificado": _num(c or 0),
            }
            for st, t, n, d, c in det
        ]
        fatura["detalhes_cobrancas"] = round(sum(float(d or 0) for _, _, _, d, _ in det), 2)
        fatura["detalhes_bonificacoes"] = round(sum(float(c or 0) for _, _, _, _, c in det), 2)
        # Bonificação: o resumo do ML só conta a que devolve cobrança da MESMA fatura
        # (confirmado 15/10 na jlas2: 193 linhas = 11.131,25 = resumo). A que devolve
        # cobrança de fatura anterior é crédito real, mas fica fora do resumo.
        datas_cobranca = dict(
            (
                await session.execute(
                    select(mov.id_externo, mov.data).where(
                        mov.integration_id == alvo.integration_id,
                        mov.origem == "ml_fatura",
                        mov.debito > 0,
                    )
                )
            ).all()
        )
        bonus = (
            await session.execute(
                select(mov.credito, mov.raw).where(
                    mov.integration_id == alvo.integration_id,
                    mov.origem == "ml_fatura",
                    mov.credito > 0,
                    mov.data >= p_ini,
                    mov.data < p_fim,
                )
            )
        ).all()
        mesma = anteriores = 0.0
        n_ant = 0
        for cred, raw in bonus:
            orig = str(((raw or {}).get("charge_info") or {}).get("charge_bonified_id") or "")
            dt_orig = datas_cobranca.get(orig)
            if dt_orig is not None and p_ini <= dt_orig < p_fim:
                mesma += float(cred or 0)
            else:
                anteriores += float(cred or 0)
                n_ant += 1
        fatura["bonificacoes_mesma_fatura"] = round(mesma, 2)
        fatura["bonificacoes_de_faturas_anteriores"] = round(anteriores, 2)
        fatura["bonificacoes_anteriores_linhas"] = n_ant
    soma_resumo = round(sum(x["valor"] or 0 for x in fatura["resumo_cobrancas"]), 2)
    soma_resumo_bonus = round(sum(abs(x["valor"] or 0) for x in fatura["resumo_bonificacoes"]), 2)
    fatura["bate_bonificacoes"] = (
        (abs(soma_resumo_bonus - fatura.get("bonificacoes_mesma_fatura", 0.0)) <= 1.0)
        if fatura["resumo_bonificacoes"]
        else None
    )
    fatura["bate"] = (
        (abs(soma_resumo - fatura["detalhes_cobrancas"]) <= 1.0)
        if fatura["resumo_cobrancas"]
        else None
    )

    bate = (
        abs(saldo_inicial + caixa["movimento_liquido"] - saldo_final) <= 0.05
        if (saldo_inicial is not None and saldo_final is not None)
        else None
    )
    return {
        "loja": alvo.conta,
        "mes": ini.isoformat()[:7],
        "de": ini.isoformat(),
        "ate": (fim_mes - timedelta(days=1)).isoformat(),
        # até onde as contas foram (mês corrente: ontem)
        "ate_corte": (fim - timedelta(days=1)).isoformat(),
        "vendas": vendas,
        "caixa": {
            **caixa,
            "saldo_inicial": saldo_inicial,
            "saldo_final": saldo_final,
            "bate": bate,
        },
        "dias": dias,
        "dias_fechados": sum(1 for d in dias if d["fechado_em"]),
        "fatura": fatura,
    }


@router.post("/fechamento.xlsx")
async def fechamento_xlsx(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_PERM_PAINEL)],
    loja: str | None = None,
    mes: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}$")] = None,
) -> StreamingResponse:
    """O Fechamento do mês em Excel: Vendas, Caixa, Fatura e Dias (mesmos números da tela)."""
    from openpyxl import Workbook

    f = await fechamento_do_mes(session, _user, loja=loja, mes=mes)
    wb = Workbook()
    ws = wb.active
    ws.title = "Vendas"
    _linha_excel(ws, [f"Vendas de {f['mes']} · {f['loja']} · pela data do pedido", ""])
    v = f["vendas"]
    for rotulo, chave in (
        ("Pedidos", "pedidos"),
        ("Vendido (preço da venda)", "vendido"),
        ("Tarifa de venda", "tarifa"),
        ("Frete (parte nossa)", "frete"),
        ("Parcelamento (fatura)", "parcelamento"),
        ("Cupons", "cupom"),
        ("Líquido previsto", "previsto"),
        ("Recebido", "recebido"),
        ("Liberados (e ficou)", "liberados"),
        ("Liberados e devolvidos (cancelados)", "liberados_cancelados"),
        ("Saiu depois (mediação, estorno)", "estornos"),
        ("Custo dos produtos", "custo"),
        ("Reembolsos", "reembolso"),
        ("Sobrou (pedido sem liberação entra pelo previsto)", "sobrou"),
        ("Margem sobre o custo", "margem"),
        ("Finalizados", "finalizados"),
    ):
        _linha_excel(ws, [rotulo, v.get(chave)])
    _linha_excel(ws, [])
    _linha_excel(ws, ["Por situação", "pedidos"])
    for k, n in sorted(v["por_situacao"].items()):
        _linha_excel(ws, [k, n])
    _linha_excel(ws, [])
    _linha_excel(ws, ["Por etapa", "pedidos"])
    for k, n in sorted(v["por_etapa"].items()):
        _linha_excel(ws, [k, n])

    ws = wb.create_sheet("Caixa")
    c = f["caixa"]
    _linha_excel(ws, [f"Caixa de {f['mes']} · pela data do movimento ({c['linhas']} linhas)", ""])
    for rotulo, chave in (
        ("Saldo inicial", "saldo_inicial"),
        ("Vendas liberadas", "liberado"),
        ("Mediações (reclamação perdida)", "mediacoes"),
        ("Mediações canceladas", "mediacoes_canceladas"),
        ("Estornos", "estornos"),
        ("Chargebacks", "chargebacks"),
        ("Frete (cobrado / devolvido)", "frete"),
        ("Outros", "outros"),
        ("Cancelados por reclamação: entrou", "cancelados_entrou"),
        ("Cancelados por reclamação: saiu", "cancelados_saiu"),
        ("Cancelados por reclamação: líquido", "cancelados_liquido"),
        ("Ajustes de meses anteriores", "ajustes_meses_anteriores"),
        ("Ajustes de meses anteriores (linhas)", "ajustes_qtd"),
        ("= Resultado de caixa do mês", "resultado_caixa"),
        ("Reservas (líquido)", "reservas_liquido"),
        ("Preso na reserva da Amazon (lançado, não liberado)", "preso_na_reserva"),
        ("Saques", "saques"),
        ("= Movimento líquido", "movimento_liquido"),
        ("Saldo final informado", "saldo_final"),
        ("Prova dos nove bate?", "bate"),
    ):
        _linha_excel(ws, [rotulo, c.get(chave)])

    ws = wb.create_sheet("Fatura ML")
    fa = f["fatura"]
    per = fa["periodo"]
    _linha_excel(
        ws, [f"Fatura do ML · período {per['chave']} ({per['de']} a {per['ate']})", "", ""]
    )
    _linha_excel(ws, ["O que o ML diz (resumo)", "tipo", "valor"])
    for x in fa["resumo_cobrancas"]:
        _linha_excel(ws, [x["label"], x["tipo"], -(x["valor"] or 0)])
    for x in fa["resumo_bonificacoes"]:
        _linha_excel(ws, [x["label"], x["tipo"], abs(x["valor"] or 0)])
    _linha_excel(ws, ["Total da fatura (resumo)", "", fa["resumo_total"]])
    _linha_excel(ws, [])
    _linha_excel(ws, ["O que lemos linha a linha", "sub-tipo", "linhas", "cobrado", "bonificado"])
    for d in fa["detalhes_por_sub_tipo"]:
        _linha_excel(ws, [d["tipo"], d["sub_tipo"], d["linhas"], d["cobrado"], d["bonificado"]])
    _linha_excel(ws, ["Cobranças: detalhes", "", "", fa["detalhes_cobrancas"], ""])
    _linha_excel(ws, ["Bonificações: detalhes", "", "", "", fa["detalhes_bonificacoes"]])
    _linha_excel(
        ws,
        ["  das quais devolvem cobrança desta fatura", "", "", "", fa["bonificacoes_mesma_fatura"]],
    )
    _linha_excel(
        ws,
        [
            "  das quais devolvem cobrança de fatura anterior",
            "",
            fa["bonificacoes_anteriores_linhas"],
            "",
            fa["bonificacoes_de_faturas_anteriores"],
        ],
    )
    _linha_excel(ws, ["Resumo = detalhes (cobranças)?", "", fa["bate"]])
    _linha_excel(
        ws, ["Resumo = detalhes (bonificações da mesma fatura)?", "", fa["bate_bonificacoes"]]
    )

    ws = wb.create_sheet("Dias")
    _linha_excel(
        ws, ["Dia", "Linhas", "Sem dono", "Créditos", "Débitos", "Fechado em", "Fechado por"]
    )
    for d in f["dias"]:
        _linha_excel(
            ws,
            [
                d["dia"],
                d["linhas"],
                d["pendentes"],
                d["creditos"],
                d["debitos"],
                d["fechado_em"],
                d["fechado_por"],
            ],
        )
    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    nome = f"fechamento_{f['loja']}_{f['mes']}.xlsx"
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{nome}"'},
    )


# --- Sondagens (só leitura) ---------------------------------------------------------
# 15/10/2026, madrugada ("Faz o 6 ... pode fazer a leitura começar a sondar"):
# (a) por que as bonificações do resumo do ML não batem com a soma dos detalhes;
# (b) o que a API da Shopee dá de extrato/repasse, numa conta ativa qualquer.


def _soma_por_sub(detalhes: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for det in detalhes:
        ci = det.get("charge_info") or {}
        sub = str(ci.get("detail_sub_type") or "?")
        x = out.setdefault(sub, {"linhas": 0, "valor": 0.0})
        x["linhas"] += 1
        x["valor"] = round(x["valor"] + float(ci.get("detail_amount") or 0), 2)
    return out


@router.get("/sonda/bonus")
async def sonda_bonus(
    conta: Annotated[str, Query(min_length=1)],
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_PERM)],
    periodo: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}-01$")] = None,
    so_banco: bool = False,
) -> dict[str, Any]:
    """Bonificações do período: o resumo do ML × os detalhes do ML (lidos agora) × o que
    está gravado. Duas chamadas ao ML (summary/details e a página de BONUS). Só leitura.
    `so_banco=true` não chama o ML: só cruza o gravado (bonificação × cobrança original)."""
    from app.services.conciliacao_fatura import ler_pagina, ler_resumo

    chave = periodo or datetime.now(_BRT).date().strftime("%Y-%m-01")
    if so_banco:
        return await _bonus_so_banco(session, conta, chave)
    cliente = await _cliente_da_conta(session, conta)
    # O balde de 5/min do ML é dividido com o robô da Margem (:15/:45): no 429,
    # espera um minuto e tenta de novo, como a leitura da fatura faz.
    resumo: dict[str, Any] = {}
    for tentativa in range(4):
        try:
            resumo = await ler_resumo(cliente, chave)
            break
        except RuntimeError as e:
            if "429" not in str(e) or tentativa == 3:
                raise
            await asyncio.sleep(65)
    bill = resumo.get("bill_includes") or {}
    per = resumo.get("period") or {}
    detalhes: list[dict[str, Any]] = []
    from_id = 0
    for _ in range(3):
        pagina = await ler_pagina(cliente, chave, "BONUS", from_id, 1000)
        results = [x for x in (pagina.get("results") or []) if isinstance(x, dict)]
        detalhes.extend(results)
        from_id = int(pagina.get("last_id") or 0)
        if len(results) < 1000 or not from_id:
            break
    ml_por_sub = _soma_por_sub(detalhes)
    resumo_por_tipo = {
        str(b.get("type")): round(abs(float(b.get("amount") or 0)), 2)
        for b in (bill.get("bonuses") or [])
        if isinstance(b, dict)
    }
    # campos que podem explicar a diferença
    campos: dict[str, Counter] = defaultdict(Counter)
    meses: Counter = Counter()
    for det in detalhes:
        ci = det.get("charge_info") or {}
        for k in ("document_type", "status", "debited_from_operation", "charge_bonified_id"):
            v = ci.get(k)
            campos[k][
                ("tem" if v not in (None, "") else "vazio") if k == "charge_bonified_id" else str(v)
            ] += 1
        meses[str(ci.get("creation_date_time") or "")[:7]] += 1
    # o que está gravado no mesmo período (por data)
    gravado: dict[str, dict[str, Any]] = {}
    ids_gravados: set[str] = set()
    if per.get("date_from") and per.get("date_to"):
        p_ini = datetime.combine(
            date.fromisoformat(per["date_from"]), datetime.min.time(), tzinfo=_BRT
        )
        p_fim = datetime.combine(
            date.fromisoformat(per["date_to"]), datetime.min.time(), tzinfo=_BRT
        ) + timedelta(days=1)
        loja = await _loja_ou_404(session, conta)
        mov = ConciliacaoMovimento
        linhas = (
            await session.execute(
                select(mov.id_externo, mov.sub_tipo, mov.credito, mov.raw).where(
                    mov.integration_id == loja.integration_id,
                    mov.origem == "ml_fatura",
                    mov.credito > 0,
                    mov.data >= p_ini,
                    mov.data < p_fim,
                )
            )
        ).all()
        for id_ext, sub, cred, raw in linhas:
            ids_gravados.add(str(id_ext))
            x = gravado.setdefault(
                str(sub or "?"), {"linhas": 0, "valor": 0.0, "periodos": Counter()}
            )
            x["linhas"] += 1
            x["valor"] = round(x["valor"] + float(cred or 0), 2)
            x["periodos"][str((raw or {}).get("_periodo") or "?")] += 1
        for x in gravado.values():
            x["periodos"] = dict(x["periodos"])
    ids_ml = {str((d.get("charge_info") or {}).get("detail_id")) for d in detalhes}
    so_no_ml = [
        d
        for d in detalhes
        if str((d.get("charge_info") or {}).get("detail_id")) not in ids_gravados
    ]
    so_gravado = sorted(ids_gravados - ids_ml)
    # amostras do sub-tipo com maior diferença resumo × detalhes do ML
    difs = {
        sub: round(ml_por_sub.get(sub, {}).get("valor", 0.0) - resumo_por_tipo.get(sub, 0.0), 2)
        for sub in set(ml_por_sub) | set(resumo_por_tipo)
    }
    pior = max(difs, key=lambda k: abs(difs[k])) if difs else None
    amostras = [
        _recorta(d)
        for d in detalhes
        if str((d.get("charge_info") or {}).get("detail_sub_type")) == pior
    ][:3]
    saida = {
        "conta": conta,
        "periodo": {"chave": chave, **per},
        "resumo_ml": {
            "bonificacoes": resumo_por_tipo,
            "total_bonificacoes": round(sum(resumo_por_tipo.values()), 2),
            "total_fatura": bill.get("total_amount"),
        },
        "detalhes_ml_agora": {
            "linhas": len(detalhes),
            "por_sub_tipo": ml_por_sub,
            "total": round(sum(x["valor"] for x in ml_por_sub.values()), 2),
            "campos": {k: dict(v) for k, v in campos.items()},
            "por_mes_de_criacao": dict(meses),
        },
        "gravado_no_periodo_por_data": {
            "linhas": sum(x["linhas"] for x in gravado.values()),
            "por_sub_tipo": gravado,
            "total": round(sum(x["valor"] for x in gravado.values()), 2),
        },
        "diferenca_por_sub_tipo (detalhes ML − resumo ML)": difs,
        "so_no_ml_agora": {
            "linhas": len(so_no_ml),
            "valor": round(
                sum(
                    float((d.get("charge_info") or {}).get("detail_amount") or 0) for d in so_no_ml
                ),
                2,
            ),
            "por_sub_tipo": _soma_por_sub(so_no_ml),
        },
        "so_gravado": {"linhas": len(so_gravado), "ids": so_gravado[:20]},
        "amostras_do_pior_sub_tipo": {"sub_tipo": pior, "itens": amostras},
    }
    logger.info("conciliacao_sonda_bonus", conta=conta, periodo=chave, linhas_ml=len(detalhes))
    return saida


async def _bonus_so_banco(session: AsyncSession, conta: str, chave: str) -> dict[str, Any]:
    """Hipótese: o resumo do ML só conta a bonificação cuja cobrança original está no
    MESMO período da fatura. Cruza cada bonificação gravada (charge_bonified_id) com a
    cobrança gravada e soma por 'cobrança no período' / 'de período anterior' / 'não achada'."""
    loja = await _loja_ou_404(session, conta)
    sync = (
        await session.execute(
            select(ConciliacaoSync).where(
                ConciliacaoSync.integration_id == loja.integration_id,
                ConciliacaoSync.origem == "ml_fatura",
                ConciliacaoSync.chave == f"{chave}|resumo",
            )
        )
    ).scalar_one_or_none()
    resumo_ml = ((sync.detalhe or {}).get("resumo") if sync else None) or {}
    per = resumo_ml.get("period") or {}
    if not (per.get("date_from") and per.get("date_to")):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail={"code": "resumo_nao_lido"})
    p_ini = datetime.combine(date.fromisoformat(per["date_from"]), datetime.min.time(), tzinfo=_BRT)
    p_fim = datetime.combine(
        date.fromisoformat(per["date_to"]), datetime.min.time(), tzinfo=_BRT
    ) + timedelta(days=1)
    mov = ConciliacaoMovimento
    linhas = (
        await session.execute(
            select(mov.id_externo, mov.sub_tipo, mov.credito, mov.debito, mov.data, mov.raw).where(
                mov.integration_id == loja.integration_id, mov.origem == "ml_fatura"
            )
        )
    ).all()
    por_id = {str(i): (sub, float(c or 0), float(d or 0), dt) for i, sub, c, d, dt, _ in linhas}
    classes: dict[str, dict[str, Any]] = {}
    por_sub: dict[str, dict[str, float]] = {}
    exemplos: dict[str, list[dict[str, Any]]] = {}
    for id_ext, sub, cred, _deb, dt, raw in linhas:
        if float(cred or 0) <= 0 or not (p_ini <= dt < p_fim):
            continue
        ci = (raw or {}).get("charge_info") or {}
        orig = str(ci.get("charge_bonified_id") or "")
        o = por_id.get(orig)
        if o is None:
            classe = "cobranca_nao_gravada"
        elif p_ini <= o[3] < p_fim:
            classe = "cobranca_no_mesmo_periodo"
        elif o[3] < p_ini:
            classe = "cobranca_de_periodo_anterior"
        else:
            classe = "cobranca_de_periodo_posterior"
        x = classes.setdefault(classe, {"linhas": 0, "valor": 0.0})
        x["linhas"] += 1
        x["valor"] = round(x["valor"] + float(cred), 2)
        ps = por_sub.setdefault(str(sub), {})
        ps[classe] = round(ps.get(classe, 0.0) + float(cred), 2)
        if len(exemplos.setdefault(classe, [])) < 3:
            exemplos[classe].append(
                {
                    "bonificacao": id_ext,
                    "sub_tipo": sub,
                    "valor": float(cred),
                    "data": dt.isoformat(),
                    "cobranca": orig,
                    "cobranca_data": o[3].isoformat() if o else None,
                    "cobranca_valor": o[2] if o else None,
                }
            )
    bill = resumo_ml.get("bill_includes") or {}
    resumo_por_tipo = {
        str(b.get("type")): round(abs(float(b.get("amount") or 0)), 2)
        for b in (bill.get("bonuses") or [])
        if isinstance(b, dict)
    }
    return {
        "conta": conta,
        "periodo": {"chave": chave, **per},
        "resumo_ml": {
            "bonificacoes": resumo_por_tipo,
            "total": round(sum(resumo_por_tipo.values()), 2),
        },
        "gravado_por_classe": classes,
        "gravado_por_sub_tipo_e_classe": por_sub,
        "exemplos": exemplos,
    }


def _resumo_carteira(lista: list[dict[str, Any]]) -> dict[str, Any]:
    """Resumo das transações da carteira Shopee: por tipo, fluxo, com/sem pedido."""
    por_tipo: dict[str, dict[str, Any]] = {}
    fluxo: Counter = Counter()
    com_pedido = 0
    datas: list[int] = []
    for t in lista:
        tipo = str(t.get("transaction_type") or "?")
        x = por_tipo.setdefault(tipo, {"linhas": 0, "valor": 0.0})
        x["linhas"] += 1
        x["valor"] = round(x["valor"] + float(t.get("amount") or 0), 2)
        fluxo[str(t.get("money_flow") or "?")] += 1
        if t.get("order_sn"):
            com_pedido += 1
        if isinstance(t.get("create_time"), int):
            datas.append(t["create_time"])
    return {
        "linhas": len(lista),
        "por_tipo": por_tipo,
        "por_fluxo": dict(fluxo),
        "com_pedido": com_pedido,
        "de": datetime.fromtimestamp(min(datas), tz=_BRT).isoformat() if datas else None,
        "ate": datetime.fromtimestamp(max(datas), tz=_BRT).isoformat() if datas else None,
        "campos": sorted({k for t in lista for k in t}) if lista else [],
    }


@router.get("/sonda/shopee")
async def sonda_shopee(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_PERM)],
    conta: Annotated[
        str | None, Query(description="nome da loja Shopee; sem valor = a primeira ativa")
    ] = None,
    dias: Annotated[int, Query(ge=1, le=31)] = 7,
) -> dict[str, Any]:
    """O que a API da Shopee dá de dinheiro: carteira (extrato), liberações (escrow),
    detalhe de uma liberação e repasses (payout). Só leitura, numa conta ativa."""
    from app.models.integration import IntegrationPlatform

    q = select(Integration).where(
        Integration.platform == IntegrationPlatform.SHOPEE,
        Integration.archived_at.is_(None),
        Integration.status == "active",
    )
    if conta:
        q = q.where(func.lower(func.trim(Integration.name)) == conta.strip().lower())
    integ = (
        await session.execute(q.order_by(Integration.created_at).limit(1))
    ).scalar_one_or_none()
    if integ is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail={"code": "conta_shopee_nao_encontrada", "conta": conta},
        )
    cliente = await cliente_da_integracao(integ)
    agora = int(time.time())
    t_de = agora - dias * 86400
    chamadas: list[dict[str, Any]] = []

    async def chama(
        nome: str, metodo: str, path: str, *, params=None, json=None
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Uma chamada registrada: status, tempo, erro da Shopee e uma amostra do corpo.
        Devolve também o corpo inteiro, pra resumir listas sem cortar."""
        t0 = time.monotonic()
        item: dict[str, Any] = {"nome": f"{nome} ({metodo})", "url": path}
        try:
            r = await cliente._request(metodo, path, params=params, json=json)
        except Exception as e:  # noqa: BLE001 — a sondagem registra e segue
            item.update(ok=False, erro=f"{type(e).__name__}: {str(e)[:300]}")
            item["ms"] = int((time.monotonic() - t0) * 1000)
            chamadas.append(item)
            return item, {}
        item.update(status=r.status_code, ms=int((time.monotonic() - t0) * 1000))
        try:
            body = r.json() or {}
        except ValueError:
            body = {"texto": (r.text or "")[:_MAX_TEXTO]}
        if not isinstance(body, dict):
            body = {"corpo": body}
        item["ok"] = r.status_code == 200 and not body.get("error")
        if body.get("error"):
            item["erro_shopee"] = f"{body.get('error')}: {body.get('message')}"
        item["amostra"] = _recorta(body)
        chamadas.append(item)
        return item, body

    def resposta(body: dict[str, Any]) -> dict[str, Any]:
        r = body.get("response")
        return r if isinstance(r, dict) else {}

    await chama("loja", "GET", "/api/v2/shop/get_shop_info")

    # 1) carteira = o extrato (POST; se a Shopee reclamar do método, GET)
    janela = {"page_no": 0, "page_size": 100, "create_time_from": t_de, "create_time_to": agora}
    item, body = await chama(
        "carteira", "POST", "/api/v2/payment/get_wallet_transaction_list", json=janela
    )
    if item.get("status") in (404, 405) or "method" in str(item.get("erro_shopee", "")).lower():
        item, body = await chama(
            "carteira", "GET", "/api/v2/payment/get_wallet_transaction_list", params=janela
        )
    carteira: dict[str, Any] = {}
    lista = resposta(body).get("transaction_list")
    if isinstance(lista, list):
        carteira = _resumo_carteira([t for t in lista if isinstance(t, dict)])
        carteira["mais_paginas"] = resposta(body).get("more")

    # 2) liberações (escrow) no período e o detalhe de uma
    item, body = await chama(
        "liberacoes",
        "GET",
        "/api/v2/payment/get_escrow_list",
        params={
            "release_time_from": t_de,
            "release_time_to": agora,
            "page_size": 100,
            "page_no": 1,
        },
    )
    esc = resposta(body).get("escrow_list")
    liberacoes: dict[str, Any] = {}
    primeiro_sn = None
    if isinstance(esc, list):
        itens = [e for e in esc if isinstance(e, dict)]
        liberacoes = {
            "linhas": len(itens),
            "valor": round(sum(float(e.get("payout_amount") or 0) for e in itens), 2),
            "mais_paginas": resposta(body).get("more"),
            "campos": sorted({k for e in itens for k in e}),
        }
        primeiro_sn = itens[0].get("order_sn") if itens else None
    if primeiro_sn:
        await chama(
            "liberacao_detalhe",
            "GET",
            "/api/v2/payment/get_escrow_detail",
            params={"order_sn": primeiro_sn},
        )

    # 3) repasses pro banco (as duas rotas que a Shopee documenta)
    # get_payout_info pede `cursor` ("" na primeira página; depois o next_cursor da resposta)
    rep = {"page_size": 100, "page_no": 0, "payout_time_from": t_de, "payout_time_to": agora}
    await chama(
        "repasses_info",
        "POST",
        "/api/v2/payment/get_payout_info",
        json={"page_size": 100, "cursor": "", "payout_time_from": t_de, "payout_time_to": agora},
    )
    await chama(
        "repasses_detalhe",
        "GET",
        "/api/v2/payment/get_payout_detail",
        params={**rep, "page_no": 1},
    )

    logger.info(
        "conciliacao_sonda_shopee",
        conta=integ.name,
        chamadas=[(c["nome"], c.get("status"), c.get("erro")) for c in chamadas],
    )
    return {
        "conta": integ.name,
        "integration_id": str(integ.id),
        "janela": {
            "de": datetime.fromtimestamp(t_de, tz=_BRT).isoformat(),
            "ate": datetime.fromtimestamp(agora, tz=_BRT).isoformat(),
        },
        "carteira": carteira,
        "liberacoes": liberacoes,
        "chamadas": chamadas,
    }


_CAMPOS_ESCROW = (
    "escrow_amount",
    "escrow_amount_after_adjustment",
    "total_adjustment_amount",
    "buyer_total_amount",
    "cost_of_goods_sold",
    "order_selling_price",
    "commission_fee",
    "net_commission_fee",
    "service_fee",
    "net_service_fee",
    "seller_transaction_fee",
    "campaign_fee",
    "ams_commission_fee",
    "order_ams_commission_fee",
    "actual_shipping_fee",
    "buyer_paid_shipping_fee",
    "final_shipping_fee",
    "estimated_shipping_fee",
    "shopee_shipping_rebate",
    "seller_shipping_discount",
    "shipping_seller_protection_fee_amount",
    "delivery_seller_protection_fee_premium_amount",
    "voucher_from_seller",
    "voucher_from_shopee",
    "seller_coin_cash_back",
    "seller_discount",
    "seller_return_refund",
    "drc_adjustable_refund",
    "reverse_shipping_fee",
    "return_handling_fee",
    "seller_lost_compensation",
    "pix_discount",
    "seller_product_rebate",
)


@router.get("/sonda/shopee-escrow")
async def sonda_shopee_escrow(
    conta: Annotated[str, Query(min_length=1)],
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_PERM)],
    pedidos: Annotated[str | None, Query(description="nºs do Bling separados por vírgula")] = None,
    situacao: str | None = "recebido_a_menos",
    vivo: bool = True,
) -> dict[str, Any]:
    """Por que a carteira pagou diferente do líquido da Margem? Lado a lado: o escrow
    gravado pela Margem, o escrow como a Shopee diz AGORA (1 chamada por pedido) e a
    carteira; e os campos do escrow que valem exatamente a diferença. Só leitura."""
    from app.models import MarketplaceOrderFinancial

    loja = await _loja_ou_404(session, conta)
    q = select(ConciliacaoPedido).where(ConciliacaoPedido.integration_id == loja.integration_id)
    if pedidos:
        q = q.where(ConciliacaoPedido.pedido_bling.in_([x.strip() for x in pedidos.split(",")]))
    elif situacao:
        q = q.where(ConciliacaoPedido.situacao.in_(situacao.split(",")))
    rows = (
        (await session.execute(q.order_by(ConciliacaoPedido.data_pedido.desc()).limit(10)))
        .scalars()
        .all()
    )
    cliente = None
    if vivo:
        integ = await session.get(Integration, loja.integration_id)
        cliente = await cliente_da_integracao(integ) if integ else None

    def recorte(income: dict[str, Any]) -> dict[str, Any]:
        return {k: income.get(k) for k in _CAMPOS_ESCROW if income.get(k) not in (None, 0, 0.0, "")}

    saida = []
    for p in rows:
        fin = (
            await session.execute(
                select(MarketplaceOrderFinancial).where(
                    MarketplaceOrderFinancial.integration_id == loja.integration_id,
                    MarketplaceOrderFinancial.external_order_id == p.numeroloja,
                )
            )
        ).scalar_one_or_none()
        raw = fin.raw if (fin and isinstance(fin.raw, dict)) else {}
        gravado = (
            ((raw.get("escrow") or {}).get("order_income") or {})
            if isinstance(raw.get("escrow"), dict)
            else {}
        )
        agora: dict[str, Any] = {}
        erro_vivo = None
        if cliente and p.numeroloja:
            try:
                r = await cliente._request(
                    "GET", "/api/v2/payment/get_escrow_detail", params={"order_sn": p.numeroloja}
                )
                body = r.json() or {}
                if body.get("error"):
                    erro_vivo = f"{body.get('error')}: {body.get('message')}"
                agora = (
                    ((body.get("response") or {}).get("order_income") or {})
                    if isinstance(body.get("response"), dict)
                    else {}
                )
            except Exception as e:  # noqa: BLE001
                erro_vivo = f"{type(e).__name__}: {str(e)[:200]}"
        carteira = (
            (
                await session.execute(
                    select(ConciliacaoMovimento)
                    .where(
                        ConciliacaoMovimento.integration_id == loja.integration_id,
                        ConciliacaoMovimento.origem == "shopee_carteira",
                        ConciliacaoMovimento.pedido_marketplace == p.numeroloja,
                    )
                    .order_by(ConciliacaoMovimento.data)
                )
            )
            .scalars()
            .all()
        )
        liquido = _num(p.venda_liquido)
        recebido = _num(p.recebido)
        dif = (
            round(liquido - recebido, 2) if (liquido is not None and recebido is not None) else None
        )
        pistas = []
        for origem_nome, income in (("agora", agora), ("gravado", gravado)):
            for k, v in income.items():
                if (
                    isinstance(v, int | float)
                    and dif is not None
                    and abs(abs(v) - abs(dif)) < 0.011
                    and v
                ):
                    pistas.append(f"{origem_nome}.{k} = {v}")
        mudou = (
            {
                k: {"gravado": gravado.get(k), "agora": agora.get(k)}
                for k in _CAMPOS_ESCROW
                if gravado.get(k) != agora.get(k) and (gravado.get(k) or agora.get(k))
            }
            if agora
            else {}
        )
        saida.append(
            {
                "pedido_bling": p.pedido_bling,
                "order_sn": p.numeroloja,
                "situacao": p.situacao,
                "margem": {
                    "valor": _num(p.venda_valor),
                    "tarifa": _num(p.venda_tarifa),
                    "frete": _num(p.venda_frete),
                    "cupom": _num(p.venda_cupom),
                    "liquido": liquido,
                    "lido_em": fin.updated_at.isoformat()
                    if fin and getattr(fin, "updated_at", None)
                    else None,
                },
                "carteira": [
                    {
                        "data": m.data.isoformat(),
                        "tipo": m.tipo,
                        "credito": _num(m.credito),
                        "debito": _num(m.debito),
                    }
                    for m in carteira
                ],
                "recebido": recebido,
                "diferenca": dif,
                "pistas": pistas,
                "escrow_gravado": recorte(gravado),
                "escrow_agora": recorte(agora),
                "o_que_mudou": mudou,
                "erro_vivo": erro_vivo,
            }
        )
    logger.info("conciliacao_sonda_shopee_escrow", conta=conta, pedidos=len(saida))
    return {"conta": conta, "pedidos": saida}


def _epoch_para_iso(v: Any) -> str | None:
    try:
        return datetime.fromtimestamp(int(v), tz=_BRT).isoformat() if v else None
    except (TypeError, ValueError, OSError):
        return None


@router.get("/sonda/tiktok")
async def sonda_tiktok(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_PERM)],
    conta: Annotated[
        str | None, Query(description="nome da loja TikTok; sem valor = a que mais vende")
    ] = None,
    dias: Annotated[int, Query(ge=1, le=90)] = 30,
) -> dict[str, Any]:
    """O que a API financeira da TikTok dá: extratos (statements), repasses (payments)
    e as transações de um extrato (pedido a pedido). Só leitura. Sem `conta`, pega a
    loja TikTok com mais vendas lidas pela Margem nos últimos 30 dias (15/10, Vinicius:
    "pode pegar a que mais vende e sondar")."""
    from app.models import MarketplaceOrderFinancial
    from app.models.integration import IntegrationPlatform

    agora_dt = datetime.now(UTC)
    base_q = select(Integration).where(
        Integration.platform == IntegrationPlatform.TIKTOK,
        Integration.archived_at.is_(None),
        Integration.status == "active",
    )
    integ = None
    if conta:
        candidatas = list(
            (
                await session.execute(
                    base_q.where(func.lower(func.trim(Integration.name)) == conta.strip().lower())
                )
            ).scalars()
        )
        if len(candidatas) > 1:
            # 16/10, revisão: duas integrações ativas com o mesmo nome davam 500
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail={
                    "code": "conta_tiktok_duplicada",
                    "conta": conta,
                    "integration_ids": [str(i.id) for i in candidatas],
                    "mensagem": "há mais de uma integração TikTok ativa com esse nome",
                },
            )
        integ = candidatas[0] if candidatas else None
    else:
        fin = MarketplaceOrderFinancial
        ranking = (
            await session.execute(
                select(fin.integration_id, func.count())
                .where(
                    fin.platform == IntegrationPlatform.TIKTOK,
                    fin.created_at >= agora_dt - timedelta(days=30),
                )
                .group_by(fin.integration_id)
                .order_by(func.count().desc())
            )
        ).all()
        ativas = {i.id: i for i in (await session.execute(base_q)).scalars()}
        for iid, _n in ranking:
            if iid in ativas:
                integ = ativas[iid]
                break
        if integ is None and ativas:
            integ = sorted(ativas.values(), key=lambda i: i.created_at or agora_dt)[0]
    if integ is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail={"code": "conta_tiktok_nao_encontrada", "conta": conta},
        )
    cliente = await cliente_da_integracao(integ)
    agora = int(time.time())
    t_de = agora - dias * 86400
    chamadas: list[dict[str, Any]] = []

    async def chama(nome: str, path: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        t0 = time.monotonic()
        item: dict[str, Any] = {"nome": nome, "url": path, "params": params}
        try:
            body = await cliente._get(path, params)
        except Exception as e:  # noqa: BLE001 — a sondagem registra e segue
            item.update(ok=False, erro=f"{type(e).__name__}: {str(e)[:300]}")
            item["ms"] = int((time.monotonic() - t0) * 1000)
            chamadas.append(item)
            return {}
        item["ms"] = int((time.monotonic() - t0) * 1000)
        body = body if isinstance(body, dict) else {"corpo": body}
        item["code"] = body.get("code")
        item["ok"] = body.get("code") == 0
        if not item["ok"]:
            item["mensagem"] = str(body.get("message") or "")[:300]
        item["amostra"] = _recorta(body.get("data") if "data" in body else body)
        chamadas.append(item)
        return body.get("data") if isinstance(body.get("data"), dict) else {}

    # 1) extratos (statements) do período
    dados = await chama(
        "extratos",
        "/finance/202309/statements",
        {
            "statement_time_ge": str(t_de),
            # a API filtra por dia e exclui o dia do `lt`: amanhã pra ver o de hoje
            "statement_time_lt": str(agora + 86400),
            "page_size": "50",
            "sort_field": "statement_time",
            "sort_order": "DESC",
        },
    )
    statements = [x for x in (dados.get("statements") or []) if isinstance(x, dict)]
    resumo_ext: dict[str, Any] = {}
    if statements:
        status_c: Counter = Counter(str(x.get("payment_status") or "?") for x in statements)
        resumo_ext = {
            "linhas": len(statements),
            "mais_paginas": bool(dados.get("next_page_token")),
            "por_status": dict(status_c),
            "liquidado_total": round(
                sum(float(x.get("settlement_amount") or 0) for x in statements), 2
            ),
            "de": _epoch_para_iso(min(int(x.get("statement_time") or 0) for x in statements)),
            "ate": _epoch_para_iso(max(int(x.get("statement_time") or 0) for x in statements)),
            "campos": sorted({k for x in statements for k in x}),
        }

    # 2) transações do extrato mais recente (pedido a pedido)
    transacoes_resumo: dict[str, Any] = {}
    if statements:
        sid = statements[0].get("id")
        dados_t = await chama(
            "transacoes_do_extrato",
            f"/finance/202309/statements/{sid}/statement_transactions",
            {"page_size": "100", "sort_field": "order_create_time", "sort_order": "DESC"},
        )
        txs = [x for x in (dados_t.get("statement_transactions") or []) if isinstance(x, dict)]
        if txs:
            tipos: Counter = Counter(str(x.get("type") or "?") for x in txs)
            transacoes_resumo = {
                "extrato": sid,
                "linhas": len(txs),
                "mais_paginas": bool(dados_t.get("next_page_token")),
                "por_tipo": dict(tipos),
                "com_pedido": sum(1 for x in txs if x.get("order_id")),
                "liquidado_total": round(
                    sum(float(x.get("settlement_amount") or 0) for x in txs), 2
                ),
                "campos": sorted({k for x in txs for k in x}),
                "cabecalho_do_extrato": {
                    k: v for k, v in dados_t.items() if k != "statement_transactions"
                },
            }
            pedido = next((x.get("order_id") for x in txs if x.get("order_id")), None)
            if pedido:
                await chama(
                    "transacoes_do_pedido",
                    f"/finance/202309/orders/{pedido}/statement_transactions",
                )

    # 3) repasses pro banco (payments)
    dados_p = await chama(
        "repasses",
        "/finance/202309/payments",
        {
            "create_time_ge": str(t_de),
            "create_time_lt": str(agora + 86400),
            "page_size": "50",
            "sort_field": "create_time",
            "sort_order": "DESC",
        },
    )
    payments = [x for x in (dados_p.get("payments") or []) if isinstance(x, dict)]
    resumo_rep: dict[str, Any] = {}
    if payments:
        st: Counter = Counter(str(x.get("status") or "?") for x in payments)

        def _valor(x: dict[str, Any]) -> float:
            a = x.get("amount")
            if isinstance(a, dict):
                return float(a.get("value") or 0)
            return float(a or 0)

        resumo_rep = {
            "linhas": len(payments),
            "mais_paginas": bool(dados_p.get("next_page_token")),
            "por_status": dict(st),
            "total": round(sum(_valor(x) for x in payments), 2),
            "campos": sorted({k for x in payments for k in x}),
        }

    logger.info(
        "conciliacao_sonda_tiktok",
        conta=integ.name,
        chamadas=[(c["nome"], c.get("code"), c.get("erro") or c.get("mensagem")) for c in chamadas],
    )
    return {
        "conta": integ.name,
        "integration_id": str(integ.id),
        "janela": {"de": _epoch_para_iso(t_de), "ate": _epoch_para_iso(agora)},
        "extratos": resumo_ext,
        "transacoes": transacoes_resumo,
        "repasses": resumo_rep,
        "chamadas": chamadas,
    }


@router.get("/sonda/tiktok/espera")
async def sonda_tiktok_espera(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_PERM)],
    conta: Annotated[str, Query(description="loja TikTok ligada no painel")],
    dias: Annotated[int, Query(ge=1, le=180)] = 90,
) -> dict[str, Any]:
    """TikTok "Em espera" (pedidos ainda não liquidados, `orders/unsettled`) × nosso
    "A liberar" (estimativa dos pedidos aguardando desde o início da loja). Só leitura.
    15/10, Vinicius: "aqui mostra em espera 47.634,93, o nosso 48.928 — por que?"."""
    loja = await _loja_ou_404(session, conta)
    integ = await session.get(Integration, loja.integration_id)
    if integ is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail={"code": "integracao_nao_encontrada"})
    cliente = await cliente_da_integracao(integ)
    agora = int(time.time())

    def _d(v: Any) -> Decimal | None:
        if v in (None, ""):
            return None
        try:
            return Decimal(str(v))
        except (InvalidOperation, ValueError):
            return None

    inicio_dt = datetime.combine(loja.inicio, datetime.min.time(), tzinfo=_BRT)

    # 1) o que a TikTok diz que está em espera, pedido a pedido
    tiktok: dict[str, dict[str, Any]] = {}
    ajustes = Decimal("0")
    ajustes_qtd = 0
    paginas = 0
    token: str | None = None
    for _ in range(20):
        body = await cliente.get_unsettled_orders(
            search_time_ge=agora - dias * 86400, search_time_lt=agora + 86400, page_token=token
        )
        paginas += 1
        if not isinstance(body, dict) or body.get("code") not in (0, "0", None):
            raise HTTPException(
                status.HTTP_502_BAD_GATEWAY,
                detail={
                    "code": "tiktok_unsettled",
                    "mensagem": str((body or {}).get("message"))[:300],
                },
            )
        data = body.get("data") if isinstance(body.get("data"), dict) else {}
        for t in data.get("transactions") or []:
            if not isinstance(t, dict):
                continue
            est = _d(t.get("est_settlement_amount"))
            if t.get("adjustment_id") or not t.get("order_id"):
                ajustes += est or Decimal("0")
                ajustes_qtd += 1
                continue
            oid = str(t.get("order_id")).strip()
            slot = tiktok.setdefault(
                oid,
                {
                    "est": Decimal("0"),
                    "criado": _epoch_para_iso(int(t.get("order_create_time") or 0))
                    if t.get("order_create_time")
                    else None,
                    "criado_epoch": int(t.get("order_create_time") or 0),
                    "motivo": t.get("unsettled_reason"),
                },
            )
            slot["est"] += est or Decimal("0")
        token = data.get("next_page_token") or None
        if not token:
            break

    # 2) o que o painel conta como "a liberar" (aguardando/vencido) e o resto dos pedidos
    ped = ConciliacaoPedido
    nossos = {
        p.numeroloja: p
        for p in (
            await session.execute(select(ped).where(ped.integration_id == loja.integration_id))
        ).scalars()
        if p.numeroloja
    }
    a_liberar = {n: p for n, p in nossos.items() if p.situacao in ("aguardando", "vencido")}

    def soma(ids: set[str], de: dict[str, Any], chave: str) -> float:
        total = Decimal("0")
        for i in ids:
            v = de[i][chave] if isinstance(de[i], dict) else getattr(de[i], chave, None)
            total += _d(v) or Decimal("0")
        return _num(total) or 0.0

    ambos = set(tiktok) & set(a_liberar)
    so_tiktok = set(tiktok) - set(a_liberar)
    so_nosso = set(a_liberar) - set(tiktok)
    antes_inicio = {
        i
        for i in so_tiktok
        if tiktok[i]["criado_epoch"] and tiktok[i]["criado_epoch"] < inicio_dt.timestamp()
    }
    so_tiktok_outros = so_tiktok - antes_inicio
    por_situacao: Counter = Counter(
        nossos[i].situacao if i in nossos else "fora_do_painel" for i in so_tiktok_outros
    )
    return {
        "conta": loja.conta,
        "inicio": loja.inicio.isoformat(),
        "paginas": paginas,
        "tiktok_em_espera": {
            "pedidos": len(tiktok),
            "total": soma(set(tiktok), tiktok, "est"),
            "ajustes": _num(ajustes),
            "ajustes_qtd": ajustes_qtd,
        },
        "nosso_a_liberar": {
            "pedidos": len(a_liberar),
            "total": soma(set(a_liberar), a_liberar, "venda_liquido"),
        },
        "nos_dois": {
            "pedidos": len(ambos),
            "tiktok": soma(ambos, tiktok, "est"),
            "nosso": soma(ambos, a_liberar, "venda_liquido"),
        },
        "so_na_tiktok": {
            "antes_do_inicio": {
                "pedidos": len(antes_inicio),
                "total": soma(antes_inicio, tiktok, "est"),
                "exemplos": sorted(antes_inicio)[:10],
            },
            "desde_o_inicio": {
                "pedidos": len(so_tiktok_outros),
                "total": soma(so_tiktok_outros, tiktok, "est"),
                "por_situacao_no_painel": dict(por_situacao),
                "exemplos": [
                    {
                        "pedido": i,
                        "est": _num(tiktok[i]["est"]),
                        "criado": tiktok[i]["criado"],
                        "motivo": tiktok[i]["motivo"],
                        "no_painel": nossos[i].situacao if i in nossos else None,
                        "pedido_bling": nossos[i].pedido_bling if i in nossos else None,
                    }
                    for i in sorted(so_tiktok_outros)[:15]
                ],
            },
        },
        "so_no_painel": {
            "pedidos": len(so_nosso),
            "total": soma(so_nosso, a_liberar, "venda_liquido"),
            "exemplos": [
                {
                    "pedido": i,
                    "pedido_bling": a_liberar[i].pedido_bling,
                    "nosso": _num(a_liberar[i].venda_liquido),
                    "status_bling": a_liberar[i].situacao_bling,
                    "venda_status": a_liberar[i].venda_status,
                }
                for i in sorted(so_nosso)[:15]
            ],
        },
    }


def _soma_quebras(no: Any, acc: dict[str, Decimal], prefixo: str = "") -> None:
    """Soma `breakdownAmount` por `breakdownType` (recursivo) das transações da Amazon."""
    if isinstance(no, dict):
        tipo = no.get("breakdownType")
        amt = (no.get("breakdownAmount") or {}).get("currencyAmount")
        if tipo and amt is not None:
            try:
                acc[f"{prefixo}{tipo}"] += Decimal(str(amt))
            except (InvalidOperation, ValueError):
                pass
        for b in no.get("breakdowns") or []:
            _soma_quebras(b, acc, f"{prefixo}{tipo} › " if tipo else prefixo)
    elif isinstance(no, list):
        for x in no:
            _soma_quebras(x, acc, prefixo)


def _resumo_relatorio_repasse(texto: str) -> dict[str, Any]:
    """Resume o settlement report (TSV V2) sem dados pessoais: cabeçalho da
    liquidação, linhas por tipo e as somas por tipo de valor."""
    linhas = [ln for ln in texto.splitlines() if ln.strip()]
    if not linhas:
        return {"linhas": 0}
    cab = linhas[0].split("\t")
    idx = {c.strip(): i for i, c in enumerate(cab)}

    def col(partes: list[str], nome: str) -> str:
        i = idx.get(nome)
        return partes[i].strip() if (i is not None and i < len(partes)) else ""

    def dec(v: str) -> Decimal:
        try:
            return Decimal(v.replace(",", "."))
        except (InvalidOperation, ValueError, AttributeError):
            return Decimal("0")

    corpo = [ln.split("\t") for ln in linhas[1:]]
    liquidacao = corpo[0] if corpo else []
    tipos: Counter = Counter()
    por_valor: Counter = Counter()
    somas: dict[str, Decimal] = defaultdict(Decimal)
    canais: Counter = Counter()
    pedidos: set[str] = set()
    total_linhas = Decimal("0")
    for partes in corpo[1:]:
        tipo = col(partes, "transaction-type") or "?"
        tipos[tipo] += 1
        chave = f"{tipo} · {col(partes, 'amount-type')} · {col(partes, 'amount-description')}"
        por_valor[chave] += 1
        valor = dec(col(partes, "amount"))
        somas[chave] += valor
        total_linhas += valor
        if col(partes, "fulfillment-id"):
            canais[col(partes, "fulfillment-id")] += 1
        if col(partes, "order-id"):
            pedidos.add(col(partes, "order-id"))
    top = sorted(somas.items(), key=lambda kv: abs(kv[1]), reverse=True)[:25]
    return {
        "colunas": cab,
        "linhas": len(corpo),
        "liquidacao": {
            "settlement_id": col(liquidacao, "settlement-id"),
            "inicio": col(liquidacao, "settlement-start-date"),
            "fim": col(liquidacao, "settlement-end-date"),
            "deposito": col(liquidacao, "deposit-date"),
            "total": col(liquidacao, "total-amount"),
            "moeda": col(liquidacao, "currency"),
        },
        "soma_das_linhas": _num(total_linhas),
        "por_tipo": dict(tipos),
        "canais": dict(canais),
        "pedidos_distintos": len(pedidos),
        "somas": [{"chave": k, "linhas": por_valor[k], "total": _num(v)} for k, v in top],
    }


@router.get("/sonda/amazon")
async def sonda_amazon(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_PERM)],
    conta: Annotated[str, Query(description="nome da conta Amazon (kfa, kia, poofy…)")],
    dias: Annotated[int, Query(ge=1, le=120)] = 60,
    baixar: bool = True,
) -> dict[str, Any]:
    """O que a Amazon dá pra conciliação, por conta — só leitura (15/10, Vinicius:
    "pode rodar"): transações do período e grupos de repasse (Finances), relatórios
    de repasse (settlement, Reports API) com o mais recente baixado e resumido, o que
    a Margem já leu, pedidos por tipo de envio desde 01/10 e o Melhor Envio pelo token."""
    from app.models import Logistica, MarketplaceOrderFinancial
    from app.models.integration import IntegrationPlatform
    from app.services.marketplaces.amazon import _decode_amazon_report
    from app.services.melhor_envio import MelhorEnvioClient

    integ = (
        (
            await session.execute(
                select(Integration).where(
                    Integration.platform == IntegrationPlatform.AMAZON,
                    Integration.archived_at.is_(None),
                    func.lower(func.trim(Integration.name)) == conta.strip().lower(),
                )
            )
        )
        .scalars()
        .first()
    )
    if integ is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail={"code": "conta_amazon_nao_encontrada", "conta": conta},
        )
    cliente = await cliente_da_integracao(integ)
    agora = datetime.now(UTC)
    de = agora - timedelta(days=dias)
    chamadas: list[dict[str, Any]] = []

    async def chama(nome: str, path: str, params: dict[str, Any] | None = None) -> Any:
        t0 = time.monotonic()
        item: dict[str, Any] = {"nome": nome, "url": path, "params": params}
        try:
            r = await cliente._request("GET", path, params=params)
        except Exception as e:  # noqa: BLE001 — a sondagem registra e segue
            item.update(ok=False, erro=f"{type(e).__name__}: {str(e)[:300]}")
            chamadas.append(item)
            return None
        item["ms"] = int((time.monotonic() - t0) * 1000)
        item["status"] = r.status_code
        try:
            body = r.json()
        except ValueError:
            body = {"texto": r.text[:300]}
        item["ok"] = r.status_code == 200
        if not item["ok"]:
            item["mensagem"] = str(body)[:300]
        chamadas.append(item)
        return body if item["ok"] else None

    # 1) transações do período (Finances 2024-06-19) — o que a Margem lê por pedido
    tx_body = await chama(
        "transacoes",
        "/finances/2024-06-19/transactions",
        {"postedAfter": de.isoformat(), "marketplaceId": cliente.marketplace_id},
    )
    transacoes: dict[str, Any] = {}
    if isinstance(tx_body, dict):
        payload = tx_body.get("payload") if isinstance(tx_body.get("payload"), dict) else tx_body
        txs = [t for t in (payload.get("transactions") or []) if isinstance(t, dict)]
        token = payload.get("nextToken")
        for _ in range(4):
            if not token:
                break
            mais = await chama(
                "transacoes_pagina",
                "/finances/2024-06-19/transactions",
                {"postedAfter": de.isoformat(), "nextToken": token},
            )
            if not isinstance(mais, dict):
                break
            pl = mais.get("payload") if isinstance(mais.get("payload"), dict) else mais
            txs.extend(t for t in (pl.get("transactions") or []) if isinstance(t, dict))
            token = pl.get("nextToken")
        tx_body = {"transactions": txs, "nextToken": token}
        tipos: Counter = Counter(str(t.get("transactionType") or "?") for t in txs)
        quebras: Counter = Counter()
        total = Decimal("0")
        for t in txs:
            amt = t.get("totalAmount") or {}
            try:
                total += Decimal(str(amt.get("currencyAmount") or 0))
            except (InvalidOperation, ValueError):
                pass
            for it in t.get("items") or []:
                for b in (it.get("breakdowns") or []) if isinstance(it, dict) else []:
                    if isinstance(b, dict):
                        quebras[str(b.get("breakdownType") or "?")] += 1
                        for b2 in b.get("breakdowns") or []:
                            if isinstance(b2, dict):
                                quebras[
                                    f"{b.get('breakdownType')} › {b2.get('breakdownType')}"
                                ] += 1
        somas_tipo: dict[str, Decimal] = defaultdict(Decimal)
        somas_quebra: dict[str, Decimal] = defaultdict(Decimal)
        repasses_banco: list[dict[str, Any]] = []
        por_status: Counter = Counter()
        for t in txs:
            amt = t.get("totalAmount") or {}
            try:
                v = Decimal(str(amt.get("currencyAmount") or 0))
            except (InvalidOperation, ValueError):
                v = Decimal("0")
            tipo_t = str(t.get("transactionType") or "?")
            somas_tipo[tipo_t] += v
            por_status[str(t.get("transactionStatus") or "?")] += 1
            if tipo_t in ("Transfer", "DebtRecovery"):
                repasses_banco.append(
                    {
                        "tipo": tipo_t,
                        "data": str(t.get("postedDate") or "")[:10],
                        "valor": _num(v),
                        "descricao": str(t.get("description") or "")[:60],
                        "status": t.get("transactionStatus"),
                    }
                )
            for it in t.get("items") or []:
                if isinstance(it, dict):
                    _soma_quebras(it.get("breakdowns"), somas_quebra)
        transacoes = {
            "linhas": len(txs),
            "mais_paginas": bool(tx_body.get("nextToken")),
            "por_tipo": dict(tipos),
            "por_status": dict(por_status),
            "soma_por_tipo": {k: _num(v) for k, v in somas_tipo.items()},
            "soma_por_quebra": {
                k: _num(v)
                for k, v in sorted(somas_quebra.items(), key=lambda kv: abs(kv[1]), reverse=True)[
                    :25
                ]
            },
            "repasses_banco": sorted(repasses_banco, key=lambda x: x["data"])[-12:],
            "total": _num(total),
            "campos": sorted({k for t in txs for k in t}),
            "quebras": dict(quebras.most_common(30)),
            "datas": sorted({str(t.get("postedDate") or "")[:10] for t in txs})[-5:],
        }
    # 1b) o que ainda está preso (DEFERRED) × liberado (RELEASED) — reserva por data de entrega
    por_situacao: dict[str, Any] = {}
    for situ in ("DEFERRED", "RELEASED"):
        b = await chama(
            f"transacoes_{situ.lower()}",
            "/finances/2024-06-19/transactions",
            {
                "postedAfter": de.isoformat(),
                "marketplaceId": cliente.marketplace_id,
                "transactionStatus": situ,
            },
        )
        if isinstance(b, dict):
            pl = b.get("payload") if isinstance(b.get("payload"), dict) else b
            lst = [t for t in (pl.get("transactions") or []) if isinstance(t, dict)]
            soma = Decimal("0")
            tipos_s: Counter = Counter()
            for t in lst:
                tipos_s[str(t.get("transactionType") or "?")] += 1
                try:
                    soma += Decimal(str((t.get("totalAmount") or {}).get("currencyAmount") or 0))
                except (InvalidOperation, ValueError):
                    pass
            por_situacao[situ] = {
                "linhas": len(lst),
                "mais_paginas": bool(pl.get("nextToken")),
                "por_tipo": dict(tipos_s),
                "soma": _num(soma),
            }
    # 2) grupos de repasse (Finances v0): um grupo = um período de repasse pro banco
    g_body = await chama(
        "grupos_repasse",
        "/finances/v0/financialEventGroups",
        {"FinancialEventGroupStartedAfter": de.isoformat(), "MaxResultsPerPage": 100},
    )
    grupos: list[dict[str, Any]] = []
    if isinstance(g_body, dict):
        lista = ((g_body.get("payload") or {}).get("FinancialEventGroupList")) or []
        for g in lista:
            if not isinstance(g, dict):
                continue
            grupos.append(
                {
                    "id": g.get("FinancialEventGroupId"),
                    "status": g.get("ProcessingStatus"),
                    "repasse": g.get("FundTransferStatus"),
                    "inicio": g.get("FinancialEventGroupStart"),
                    "fim": g.get("FinancialEventGroupEnd"),
                    "repassado_em": g.get("FundTransferDate"),
                    "total": (g.get("OriginalTotal") or {}).get("CurrencyAmount"),
                    "saldo_inicial": (g.get("BeginningBalance") or {}).get("CurrencyAmount"),
                }
            )
    # 3) relatórios de repasse (settlement) — a Amazon gera sozinha; só listar/baixar
    r_body = await chama(
        "relatorios_repasse",
        "/reports/2021-06-30/reports",
        {
            "reportTypes": "GET_V2_SETTLEMENT_REPORT_DATA_FLAT_FILE_V2",
            "createdSince": de.isoformat(),
            "pageSize": 100,
        },
    )
    relatorios: list[dict[str, Any]] = []
    if isinstance(r_body, dict):
        for rep in r_body.get("reports") or []:
            if isinstance(rep, dict):
                relatorios.append(
                    {
                        "id": rep.get("reportId"),
                        "criado": rep.get("createdTime"),
                        "inicio": rep.get("dataStartTime"),
                        "fim": rep.get("dataEndTime"),
                        "status": rep.get("processingStatus"),
                        "documento": rep.get("reportDocumentId"),
                    }
                )
    relatorio_baixado: dict[str, Any] = {}
    relatorios_baixados: list[dict[str, Any]] = []
    prontos = [x for x in relatorios if x["status"] == "DONE" and x["documento"]]
    if baixar and prontos:
        ordem = sorted(prontos, key=lambda x: str(x["criado"]), reverse=True)[:12]
        for i, alvo in enumerate(ordem):
            d_body = await chama(
                "documento_repasse", f"/reports/2021-06-30/documents/{alvo['documento']}"
            )
            if not (isinstance(d_body, dict) and d_body.get("url")):
                continue
            try:
                async with httpx.AsyncClient(timeout=60.0) as c:
                    dl = await c.get(d_body["url"])
                bruto = dl.content
                if d_body.get("compressionAlgorithm") == "GZIP":
                    bruto = gzip.decompress(bruto)
                resumo = _resumo_relatorio_repasse(_decode_amazon_report(bruto))
            except Exception as e:  # noqa: BLE001
                relatorios_baixados.append(
                    {"relatorio": alvo["id"], "erro": f"{type(e).__name__}: {str(e)[:200]}"}
                )
                continue
            if i == 0:
                relatorio_baixado = {"relatorio": alvo["id"], "http": dl.status_code, **resumo}
            liq = resumo.get("liquidacao") or {}
            relatorios_baixados.append(
                {
                    "relatorio": alvo["id"],
                    "criado": alvo["criado"],
                    "settlement_id": liq.get("settlement_id"),
                    "periodo": [liq.get("inicio"), liq.get("fim")],
                    "deposito": liq.get("deposito"),
                    "total": liq.get("total"),
                    "soma_das_linhas": resumo.get("soma_das_linhas"),
                    "linhas": resumo.get("linhas"),
                    "pedidos": resumo.get("pedidos_distintos"),
                    "por_tipo": resumo.get("por_tipo"),
                    "canais": resumo.get("canais"),
                    "chaves": [
                        f"{x['chave']} = {x['total']}" for x in (resumo.get("somas") or [])[:8]
                    ],
                }
            )
    # 4) o que a Margem já leu desta conta
    fin = MarketplaceOrderFinancial
    margem = {
        str(st): int(n)
        for st, n in (
            await session.execute(
                select(fin.status, func.count())
                .where(fin.integration_id == integ.id)
                .group_by(fin.status)
            )
        ).all()
    }
    # 5) pedidos desde 01/10 por tipo de envio (DBA × próprio), pela Logística
    lojas_bling = await bling_store_ids_da_loja(session, integ)
    inicio = datetime(2026, 10, 1, tzinfo=_BRT)
    numeros = set(
        (
            await session.execute(
                select(BlingOrder.numero).where(
                    BlingOrder.loja.in_(lojas_bling or {"-"}), BlingOrder.data >= inicio
                )
            )
        ).scalars()
    )
    canais: Counter = Counter()
    servicos: Counter = Counter()
    canal_por_numero: dict[str, str] = {}
    if numeros:
        for numero, canal, servico in (
            await session.execute(
                select(
                    Logistica.pedido_bling, Logistica.amazon_canal, Logistica.servico_envio
                ).where(Logistica.pedido_bling.in_(numeros))
            )
        ).all():
            canais[str(canal or "sem_canal")] += 1
            servicos[str(servico or "?")] += 1
            canal_por_numero[str(numero)] = str(canal or "sem_canal")
    # o que a Margem tem desses pedidos: status, líquido e os nomes das quebras por canal
    numero_por_externo = {
        str(nl): str(n)
        for n, nl in (
            await session.execute(
                select(BlingOrder.numero, BlingOrder.numeroloja).where(
                    BlingOrder.loja.in_(lojas_bling or {"-"}), BlingOrder.data >= inicio
                )
            )
        ).all()
        if nl
    }
    margem_out: dict[str, Any] = {
        "status": Counter(),
        "liquido_posted": Decimal("0"),
        "amostras": {},
    }

    def _quebras(no: Any, acc: dict[str, Decimal], prefixo: str = "") -> None:
        if isinstance(no, dict):
            tipo = no.get("breakdownType")
            amt = (no.get("breakdownAmount") or {}).get("currencyAmount")
            if tipo and amt is not None:
                try:
                    acc[f"{prefixo}{tipo}"] += Decimal(str(amt))
                except (InvalidOperation, ValueError):
                    pass
            for b in no.get("breakdowns") or []:
                _quebras(b, acc, f"{prefixo}{tipo} › " if tipo else prefixo)
        elif isinstance(no, list):
            for x in no:
                _quebras(x, acc, prefixo)

    if numero_por_externo:
        rows = (
            (
                await session.execute(
                    select(fin).where(
                        fin.integration_id == integ.id,
                        fin.external_order_id.in_(set(numero_por_externo)),
                    )
                )
            )
            .scalars()
            .all()
        )
        for f in rows:
            margem_out["status"][str(f.status)] += 1
            if f.status == "posted" and f.net_amount is not None:
                margem_out["liquido_posted"] += Decimal(str(f.net_amount))
            canal = canal_por_numero.get(numero_por_externo.get(str(f.external_order_id), ""), "?")
            if (
                f.status == "posted"
                and canal not in margem_out["amostras"]
                and isinstance(f.raw, dict)
            ):
                acc: dict[str, Decimal] = defaultdict(Decimal)
                corpo = f.raw.get("transactions")
                pl = (
                    corpo.get("payload")
                    if isinstance(corpo, dict) and isinstance(corpo.get("payload"), dict)
                    else corpo
                )
                txl = (pl or {}).get("transactions") if isinstance(pl, dict) else None
                tipos_tx: Counter = Counter()
                for t in txl or []:
                    if isinstance(t, dict):
                        tipos_tx[str(t.get("transactionType"))] += 1
                        for it in t.get("items") or []:
                            if isinstance(it, dict):
                                _quebras(it.get("breakdowns"), acc)
                margem_out["amostras"][canal] = {
                    "pedido": numero_por_externo.get(str(f.external_order_id)),
                    "liquido": _num(Decimal(str(f.net_amount)))
                    if f.net_amount is not None
                    else None,
                    "transacoes": dict(tipos_tx),
                    "quebras": {k: _num(v) for k, v in acc.items()},
                }
    margem_out["status"] = dict(margem_out["status"])
    margem_out["liquido_posted"] = _num(margem_out["liquido_posted"])
    # 6) Melhor Envio pelo token do DaVinci: dá pra ler os envios e o valor pago?
    me: dict[str, Any] = {}
    try:
        cli_me = MelhorEnvioClient()
        if not cli_me.token:
            me = {"ok": False, "erro": "sem token"}
        else:
            headers = {
                "Authorization": f"Bearer {cli_me.token}",
                "Accept": "application/json",
                "User-Agent": "DaVinci Conciliacao (contato@davinci)",
            }
            async with httpx.AsyncClient(timeout=30) as c:
                r1 = await c.get(f"{cli_me.base_url}/api/v2/me", headers=headers)
                r2 = await c.get(
                    f"{cli_me.base_url}/api/v2/me/orders", headers=headers, params={"page": 1}
                )
            me = {"conta_http": r1.status_code, "envios_http": r2.status_code}
            if r1.status_code == 200:
                j1 = r1.json() or {}
                me["conta"] = {k: j1.get(k) for k in ("firstname", "company") if k in j1}
            if r2.status_code == 200:
                j2 = r2.json() or {}
                dados = j2.get("data") if isinstance(j2, dict) else j2
                dados = dados if isinstance(dados, list) else []
                me["envios_na_pagina"] = len(dados)
                me["total"] = j2.get("total") if isinstance(j2, dict) else None
                if dados and isinstance(dados[0], dict):
                    e0 = dados[0]
                    me["campos"] = sorted(e0.keys())
                    me["exemplo"] = {
                        "price": e0.get("price"),
                        "discount": e0.get("discount"),
                        "status": e0.get("status"),
                        "tags": [
                            t.get("tag") for t in (e0.get("tags") or []) if isinstance(t, dict)
                        ],
                        "conciliation": e0.get("conciliation"),
                        "tem_payment": "payment" in e0,
                    }
            else:
                me["mensagem"] = r2.text[:200]
    except Exception as e:  # noqa: BLE001
        me = {"ok": False, "erro": f"{type(e).__name__}: {str(e)[:200]}"}
    logger.info(
        "conciliacao_sonda_amazon",
        conta=integ.name,
        chamadas=[
            (c["nome"], c.get("status"), c.get("erro") or c.get("mensagem")) for c in chamadas
        ],
    )
    return {
        "conta": integ.name,
        "integration_id": str(integ.id),
        "janela": {"de": de.isoformat(), "ate": agora.isoformat()},
        "chamadas": chamadas,
        "transacoes": transacoes,
        "transacoes_por_situacao": por_situacao,
        "grupos_repasse": grupos[:20],
        "relatorios_repasse": relatorios[:20],
        "relatorio_baixado": relatorio_baixado,
        "relatorios_baixados": relatorios_baixados,
        "margem_financeiro": margem,
        "margem_desde_01_10": margem_out,
        "pedidos_desde_01_10": {
            "pedidos": len(numeros),
            "canais": dict(canais),
            "servicos": dict(servicos.most_common(8)),
        },
        "melhor_envio": me,
    }


# ---------------------------------------------------------------------------
# Token do Melhor Envio colado pela operação (15/10, Vinicius: "me mostra onde eu colo")
# ---------------------------------------------------------------------------
def _resumo_token_me(token: str | None, detalhe: dict[str, Any]) -> dict[str, Any]:
    from app.config import get_settings

    tem_painel = bool(token)
    tem_servidor = bool((get_settings().melhor_envio_token or "").strip())
    return {
        "tem_token": tem_painel or tem_servidor,
        "origem": "painel" if tem_painel else ("servidor" if tem_servidor else None),
        "atualizado_em": detalhe.get("atualizado_em"),
        "atualizado_por": detalhe.get("atualizado_por"),
        "conta": detalhe.get("conta"),
        "testado_em": detalhe.get("testado_em"),
        "aviso": (
            None
            if tem_painel
            else (
                "o token do servidor está vencido (401): cole um novo aqui"
                if tem_servidor
                else "sem token: cole o token gerado no Melhor Envio"
            )
        ),
    }


@router.get("/melhor-envio/token")
async def melhor_envio_token_status(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_PERM_PAINEL)],
) -> dict[str, Any]:
    from app.services.melhor_envio import token_do_painel

    token, detalhe = await token_do_painel(session)
    return _resumo_token_me(token, detalhe)


@router.put("/melhor-envio/token")
async def melhor_envio_token_salvar(
    body: Annotated[dict[str, Any], Body()],
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_PERM_PAINEL_EDIT)],
) -> dict[str, Any]:
    """Confere o token no Melhor Envio (GET /me) e guarda cifrado. O token nunca
    volta na resposta nem vai pro log."""
    from app.services.melhor_envio import (
        guardar_token_do_painel,
        ler_conta,
        nome_da_conta,
        token_do_painel,
    )

    token = str(body.get("token") or "").strip()
    if len(token) < 20:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail={"code": "token_vazio", "mensagem": "cole o token inteiro"},
        )
    http, corpo = await ler_conta(token)
    if http != 200:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "token_recusado",
                "mensagem": (
                    f"o Melhor Envio recusou o token (HTTP {http}): "
                    f"{str(corpo.get('message') or corpo)[:120]}"
                ),
            },
        )
    agora = datetime.now(UTC).isoformat()
    await guardar_token_do_painel(
        session,
        token,
        por=nome_do_usuario(user),
        detalhe={"conta": nome_da_conta(corpo), "testado_em": agora},
    )
    await session.commit()
    logger.info("conciliacao_melhor_envio_token_salvo", por=user.email, conta=nome_da_conta(corpo))
    novo, detalhe = await token_do_painel(session)
    return _resumo_token_me(novo, detalhe)


@router.post("/melhor-envio/token/testar")
async def melhor_envio_token_testar(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_PERM_PAINEL)],
) -> dict[str, Any]:
    """Com o token guardado: quem é a conta e quantos envios a lista devolve."""
    from app.services.melhor_envio import ler_conta, ler_envios, nome_da_conta, token_do_painel

    token, _ = await token_do_painel(session)
    if not token:
        from app.config import get_settings

        token = (get_settings().melhor_envio_token or "").strip()
    if not token:
        return {"ok": False, "mensagem": "sem token"}
    http, corpo = await ler_conta(token)
    if http != 200:
        return {"ok": False, "http": http, "mensagem": str(corpo.get("message") or corpo)[:160]}
    http2, envios = await ler_envios(token)
    dados = envios.get("data") if isinstance(envios.get("data"), list) else []
    return {
        "ok": True,
        "conta": nome_da_conta(corpo),
        "envios_http": http2,
        "envios_total": envios.get("total") if http2 == 200 else None,
        "envios_na_pagina": len(dados),
        "campos": sorted(dados[0].keys()) if dados and isinstance(dados[0], dict) else [],
    }


@router.delete("/melhor-envio/token")
async def melhor_envio_token_apagar(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_PERM_PAINEL_EDIT)],
) -> dict[str, Any]:
    from app.services.melhor_envio import apagar_token_do_painel, token_do_painel

    apagou = await apagar_token_do_painel(session)
    await session.commit()
    logger.info("conciliacao_melhor_envio_token_apagado", por=user.email, apagou=apagou)
    token, detalhe = await token_do_painel(session)
    return _resumo_token_me(token, detalhe)


@router.get("/sonda/melhor-envio")
async def sonda_melhor_envio(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_PERM)],
    q: Annotated[
        str | None, Query(description="busca do Melhor Envio (nº do pedido, rastreio…)")
    ] = None,
    page: Annotated[int, Query(ge=1, le=50)] = 1,
    atendimentos: Annotated[
        bool, Query(description="só envios com atendimento (a aba Atendimentos do ME)")
    ] = False,
) -> dict[str, Any]:
    """Como o Melhor Envio devolve um envio (só o que interessa pra conciliação; sem
    nome/endereço do cliente): preço pago, desconto, conferência de peso, etiquetas
    (tags) e campos de referência. Só leitura (15/10). 13/11: `atendimentos=true`
    usa os filtros da aba Atendimentos do ME e mostra os campos de chamado
    (`tickets`, `ticket_opening`)."""
    from app.services.melhor_envio import (
        PARAMS_ATENDIMENTOS,
        ler_envios,
        resumir_lista,
        token_do_painel,
    )

    token, _ = await token_do_painel(session)
    if not token:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail={"code": "sem_token_melhor_envio"})
    http, corpo = await ler_envios(
        token, page=page, q=q, extra=PARAMS_ATENDIMENTOS if atendimentos else None
    )
    dados = corpo.get("data") if isinstance(corpo.get("data"), list) else []

    def compacto(e: dict[str, Any]) -> dict[str, Any]:
        servico = e.get("service") if isinstance(e.get("service"), dict) else {}
        tags = e.get("tags") if isinstance(e.get("tags"), list) else []
        conc = e.get("conciliation")
        return {
            "id": e.get("id"),
            "protocol": e.get("protocol"),
            "status": e.get("status"),
            "servico": servico.get("name"),
            "price": e.get("price"),
            "discount": e.get("discount"),
            "insurance_value": e.get("insurance_value"),
            "billed_weight": e.get("billed_weight"),
            "paid_at": e.get("paid_at"),
            "posted_at": e.get("posted_at"),
            "delivered_at": e.get("delivered_at"),
            "canceled_at": e.get("canceled_at"),
            "tracking": e.get("tracking"),
            "self_tracking": e.get("self_tracking"),
            "tags": tags[:8],
            "additional_info_chaves": sorted(e["additional_info"].keys())
            if isinstance(e.get("additional_info"), dict)
            else e.get("additional_info"),
            "conciliation": conc if not isinstance(conc, list) else conc[:3],
            "freight_arrangements": e.get("freight_arrangements"),
            "can_open_ticket": e.get("can_open_ticket"),
            "ticket_opening": resumir_lista(e.get("ticket_opening")),
            "tickets": resumir_lista(e.get("tickets")),
            "products": [
                {k: p.get(k) for k in ("name", "quantity", "unitary_value") if k in p}
                for p in (e.get("products") or [])[:3]
                if isinstance(p, dict)
            ],
            "campos": sorted(e.keys()),
        }

    return {
        "http": http,
        "q": q,
        "total": corpo.get("total"),
        "pagina": page,
        "envios": [compacto(e) for e in dados[: 20 if atendimentos else 5] if isinstance(e, dict)],
    }


@router.get("/sonda/melhor-envio/atendimento/{ticket_id}")
async def sonda_melhor_envio_atendimento(
    ticket_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_PERM)],
) -> dict[str, Any]:
    """13/11: o token do painel abre a conversa de um atendimento do ME
    (`GET /api/v2/me/tickets/{id}`, o mesmo que a tela usa)? Devolve o HTTP, o
    desenho do JSON e as pontas de cada lista (onde a conversa deve estar). Só
    leitura — não responde nem encerra nada."""
    from app.services.melhor_envio import ler_atendimento, resumo_atendimento, token_do_painel

    token, _ = await token_do_painel(session)
    if not token:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail={"code": "sem_token_melhor_envio"})
    http, corpo = await ler_atendimento(token, ticket_id)
    if http != 200:
        return {"http": http, "mensagem": str(corpo.get("message") or corpo)[:200]}
    return {"http": http, **resumo_atendimento(corpo)}


def _numero_ou_422(body: dict[str, Any], campo: str, padrao: float) -> float:
    """Número ≥ 0 do corpo (vazio ou 0 = padrão, como antes); texto que não é número
    responde 422 em vez de 500 (16/10, revisão)."""
    bruto = body.get(campo)
    if not bruto:
        return padrao
    try:
        valor = float(bruto)
    except (TypeError, ValueError):
        valor = math.nan
    if not math.isfinite(valor) or valor < 0:
        raise HTTPException(
            422,
            detail={
                "code": "parametro_invalido",
                "campo": campo,
                "mensagem": f"{campo} precisa ser um número maior ou igual a zero",
            },
        )
    return valor


@router.post("/carga-inicial")
async def carga_inicial(
    body: Annotated[dict[str, Any], Body()],
    _user: Annotated[User, Depends(_PERM_PAINEL_EDIT)],
) -> dict[str, Any]:
    """Primeira carga das lojas recém-ligadas, em fila (15/10): um job por loja; as
    do ML espaçadas (`intervalo_min`, padrão 12) por causa do limite da fatura; as
    outras quase juntas. `contas` e `plataformas` filtram; `so_sem_carga` (padrão
    true) pega só loja que nunca recalculou."""
    from app.services.conciliacao_jobs import enfileirar_rodadas

    contas = {str(c).strip().lower() for c in (body.get("contas") or []) if str(c).strip()}
    plataformas = tuple(str(p) for p in (body.get("plataformas") or []) if p)
    intervalo_ml = _numero_ou_422(body, "intervalo_min", 12.0)
    intervalo_outras = _numero_ou_422(body, "intervalo_outras_seg", 30.0)
    plano = await enfileirar_rodadas(
        await get_arq_pool(),
        fatura=True,
        extrato=True,
        recalculo=True,
        tag="carga",
        intervalo_ml_min=intervalo_ml,
        intervalo_outras_seg=intervalo_outras,
        so_plataformas=plataformas or None,
        contas=contas or None,
        so_sem_carga=bool(body.get("so_sem_carga", True)),
    )
    return {"lojas": len(plano), "plano": plano}


# --- Rateio de despesa entre pedidos (tarefa 14, 19/11/2026) ------------------------
# Aprovado pelo dono em 19/11 ("pode construir no localhost", lista de 14 pontos). A
# despesa sem pedido (Product Ads do ML pela fatura, Ads da Amazon, ajustes) é dividida
# entre pedidos da MESMA loja: a parte de cada um sai só do Sobrou e da margem, como o
# ICMS DIFAL. Regras puras e robôs em `services/conciliacao_rateio.py`.
#
# Momento (decisão 7): ratear e desfazer valem em dia FECHADO sem reabrir — o rateio não
# muda crédito, débito nem saldo do dia, só o destino de uma linha (carimbo na linha e no
# cabeçalho). Exceção: o desfazer que devolve a linha SEM destino reabre o dia, como o
# robô faz. (Precisa do OK do Vinicius antes de publicar.)

from app.deps.auth import require_permission  # noqa: E402
from app.models import (  # noqa: E402
    ConciliacaoRateio,
    ConciliacaoRateioOrigem,
    ConciliacaoRateioParte,
)
from app.services import conciliacao_rateio as rat  # noqa: E402

# 17/12 (M-1070): nome da plataforma nos textos ("pedido Shopee 2612162AWPSD54")
_NOME_PLATAFORMA = {
    "ml": "Mercado Livre",
    "shopee": "Shopee",
    "tiktok": "TikTok Shop",
    "amazon": "Amazon",
    "temu": "Temu",
    "shein": "Shein",
    "magalu": "Magalu",
    "carrefour": "Carrefour",
}
from app.services.conciliacao_dias import reabrir_dias  # noqa: E402

# Só Conciliação em editar (a tela pede useCan conciliacao edit; o _PERM_PAINEL_EDIT
# também aceita Margem em editar). Admin passa sempre.
_PERM_RATEIO = require_permission("conciliacao", "edit")
_MAX_LINHAS_RATEIO = 5000
_MAX_PEDIDOS_RATEIO = 5000
_ERRO_LINHA_RATEADA = {
    "code": "linha_rateada",
    "mensagem": "Esta linha está rateada entre pedidos: desfaça o rateio primeiro.",
    "message": "Esta linha está rateada entre pedidos: desfaça o rateio primeiro.",
}
_TIPO_LABELS_FATURA = {"fatura_publicidade": "Product Ads (fatura do ML)"}


def _rotulo_tipo(tipo: str | None) -> str | None:
    if tipo is None:
        return None
    return TIPO_LABELS.get(tipo) or _TIPO_LABELS_FATURA.get(tipo, tipo)


def _inicio_do_dia(d: date) -> datetime:
    return datetime.combine(d, datetime.min.time(), tzinfo=_BRT)


def _iso(v: Any) -> str | None:
    return v.isoformat() if v is not None else None


def _erro_rateio(e: rat.RateioInvalido) -> HTTPException:
    return HTTPException(e.status, detail=e.detalhe())


class ParteDigitada(BaseModel):
    pedido_id: UUID
    valor: str | float | int


class RateioBody(BaseModel):
    """O pedido de rateio (prévia e gravação): a loja, as linhas de despesa INTEIRAS, a
    lista FINAL de pedidos (foto) e o critério; `partes` só no digitado."""

    loja: str | None = Field(default=None, max_length=128)
    movimento_ids: list[UUID] = Field(default_factory=list, max_length=_MAX_LINHAS_RATEIO)
    pedido_ids: list[UUID] = Field(default_factory=list, max_length=_MAX_PEDIDOS_RATEIO)
    criterio: str = Field(default=rat.CRITERIO_PADRAO, max_length=20)
    partes: list[ParteDigitada] | None = Field(default=None, max_length=_MAX_PEDIDOS_RATEIO)


class RateioCriar(RateioBody):
    descricao: str | None = Field(default=None, max_length=200)
    periodo_de: date | None = None
    periodo_ate: date | None = None
    filtro: dict[str, Any] | None = None


class RateioDesfazer(BaseModel):
    motivo: str | None = Field(default=None, max_length=2000)


async def _loja_do_rateio(session: AsyncSession, loja: str | None) -> ConciliacaoLoja:
    """`loja` = o integration_id (o contrato da tela nova) ou o nome da conta (como o
    resto da Conciliação)."""
    texto = (loja or "").strip()
    if not texto:
        raise HTTPException(422, detail={"code": "informe_a_loja", "mensagem": "informe a conta"})
    try:
        iid: UUID | None = UUID(texto)
    except ValueError:
        iid = None
    lojas = await lojas_ativas(session)
    achada = next(
        (
            x
            for x in lojas
            if (iid is not None and x.integration_id == iid)
            or x.conta.strip().lower() == texto.lower()
        ),
        None,
    )
    if achada is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail={"code": "loja_nao_ligada", "conta": texto}
        )
    return achada


async def _montar_rateio(
    session: AsyncSession, loja: ConciliacaoLoja, body: RateioBody
) -> tuple[
    list[ConciliacaoMovimento],
    list[ConciliacaoPedido],
    list[tuple[rat.Alvo, Decimal]],
    Decimal,
]:
    """Confere as linhas e os pedidos e calcula as partes (sem gravar). Recusa com
    RateioInvalido (422; 409 na linha já rateada)."""
    if body.criterio not in rat.CRITERIO_LABELS:
        raise rat.RateioInvalido(
            "criterio_invalido",
            "critério inválido: use proporcional, iguais ou digitado",
            criterios=list(rat.CRITERIO_LABELS),
        )
    # 1. As linhas de despesa: inteiras, da loja, sem pedido, débito, depois do início
    if not body.movimento_ids:
        raise rat.RateioInvalido("sem_linhas", "escolha ao menos uma linha de despesa")
    vezes_linha = Counter(body.movimento_ids)
    repetidas = sorted(str(i) for i, n in vezes_linha.items() if n > 1)
    if repetidas:
        raise rat.RateioInvalido(
            "linha_repetida", "a mesma linha veio duas vezes", linhas=repetidas
        )
    movs_por_id = {
        m.id: m
        for m in (
            await session.execute(
                select(ConciliacaoMovimento)
                .where(ConciliacaoMovimento.id.in_(set(body.movimento_ids)))
                .execution_options(populate_existing=True)
            )
        ).scalars()
    }
    recusadas: list[dict[str, Any]] = []
    for i in body.movimento_ids:
        m = movs_por_id.get(i)
        if m is None:
            recusadas.append({"id": str(i), "motivo": "linha não encontrada"})
        elif m.integration_id != loja.integration_id:
            recusadas.append({"id": str(i), "motivo": "é de outra conta"})
    if recusadas:
        raise rat.RateioInvalido(
            "linha_nao_rateavel", "há linha que não pode ser rateada", linhas=recusadas
        )
    movs = [movs_por_id[i] for i in body.movimento_ids]
    ja_rateadas = await rat.origens_ativas(session, [m.id for m in movs])
    if ja_rateadas:
        raise rat.RateioInvalido(
            "linha_rateada",
            _ERRO_LINHA_RATEADA["mensagem"],
            status=status.HTTP_409_CONFLICT,
            linhas=[str(i) for i in ja_rateadas],
            rateios=sorted({str(o.rateio_id) for o in ja_rateadas.values()}),
        )
    # 17/12 (M-1070): a linha já vinculada diz o pedido pelo nº na plataforma ("pedido
    # Shopee 2612162AWPSD54"); sem ele, o nº de hoje sem nome. Uma consulta só.
    numero_da_linha: dict[str, str] = {}
    ligados = {m.pedido_bling for m in movs if m.pedido_bling}
    if ligados:
        nome_plat = _NOME_PLATAFORMA.get(str(loja.platform), "")
        for num, nl in (
            await session.execute(
                select(ConciliacaoPedido.pedido_bling, ConciliacaoPedido.numeroloja).where(
                    ConciliacaoPedido.integration_id == loja.integration_id,
                    ConciliacaoPedido.pedido_bling.in_(ligados),
                )
            )
        ).all():
            if nl:
                numero_da_linha[num] = f"{nome_plat} {nl}".strip()
    for m in movs:
        motivo = rat.motivo_nao_rateavel(
            m, loja.inicio, numero_da_linha.get(m.pedido_bling or "")
        )
        if motivo:
            recusadas.append(
                {
                    "id": str(m.id),
                    "motivo": motivo,
                    "tipo": m.tipo,
                    "descricao": m.descricao,
                    "valor": _num(rat.valor_da_linha(m)),
                }
            )
    if recusadas:
        raise rat.RateioInvalido(
            "linha_nao_rateavel", "há linha que não pode ser rateada", linhas=recusadas
        )
    total = sum((rat.valor_da_linha(m) for m in movs), rat.ZERO)
    # 2. Os pedidos: a lista final (foto), da mesma loja, que podem receber parte
    if not body.pedido_ids:
        raise rat.RateioInvalido(
            "sem_pedidos", "nenhum pedido no período — a despesa continua nas Cobranças"
        )
    peds_por_id = {
        p.id: p
        for p in (
            await session.execute(
                select(ConciliacaoPedido).where(ConciliacaoPedido.id.in_(set(body.pedido_ids)))
            )
        ).scalars()
    }

    def _numero(i: UUID) -> str:
        p = peds_por_id.get(i)
        return p.pedido_bling if p is not None else str(i)

    # 17/12 (M-1070): toda recusa com "pedidos" leva também "pedidos_plataforma" (o nº na
    # plataforma, mesma ordem; a tela mostra este). Id desconhecido segue o str(id).
    na_plataforma = {p.pedido_bling: p.numeroloja or p.pedido_bling for p in peds_por_id.values()}

    def _plataforma(nums: Iterable[str]) -> list[str]:
        return [na_plataforma.get(n, n) for n in nums]

    repetidos = sorted(
        {_numero(i) for i, n in Counter(body.pedido_ids).items() if n > 1},
        key=rat.ordem_do_numero,
    )
    if repetidos:
        raise rat.RateioInvalido(
            "pedido_repetido",
            "o mesmo pedido veio duas vezes",
            pedidos=repetidos,
            pedidos_plataforma=_plataforma(repetidos),
        )
    fora = [
        _numero(i)
        for i in body.pedido_ids
        if i not in peds_por_id or peds_por_id[i].integration_id != loja.integration_id
    ]
    if fora:
        raise rat.RateioInvalido(
            "pedido_nao_encontrado",
            "pedido que não existe na Conciliação ou é de outra conta",
            pedidos=fora,
            pedidos_plataforma=_plataforma(fora),
        )
    pedidos = [peds_por_id[i] for i in body.pedido_ids]
    sem_parte = [
        {
            "pedido_bling": p.pedido_bling,
            "numeroloja": p.numeroloja,
            "situacao": p.situacao,
            "motivo": motivo,
        }
        for p in pedidos
        if (motivo := rat.motivo_do_pedido(p))
    ]
    if sem_parte:
        raise rat.RateioInvalido(
            "pedido_nao_pode_receber",
            "pedido que deixou de ser venda (cancelado, devolvido, estornado ou bateu sem "
            "sobrar dinheiro, saiu da conta ou sem venda lida) não recebe parte",
            pedidos=[x["pedido_bling"] for x in sem_parte],
            pedidos_plataforma=_plataforma(x["pedido_bling"] for x in sem_parte),
            detalhes=sem_parte,
        )
    pedidos.sort(key=lambda p: rat.ordem_do_numero(p.pedido_bling))
    alvos = [rat.Alvo(p.id, p.pedido_bling, p.bling_total) for p in pedidos]
    digitadas: dict[Any, Any] | None = None
    if body.criterio == "digitado" and body.partes:
        digitadas = {}
        for pt in body.partes:
            if pt.pedido_id in digitadas:
                raise rat.RateioInvalido(
                    "parte_repetida",
                    "o mesmo pedido veio duas vezes nas partes",
                    pedidos=[_numero(pt.pedido_id)],
                    pedidos_plataforma=_plataforma([_numero(pt.pedido_id)]),
                )
            digitadas[pt.pedido_id] = pt.valor
    try:
        partes = rat.calcular_partes(total, alvos, body.criterio, digitadas)
    except rat.RateioInvalido as e:
        # base_zero, parte_zerada, parte_invalida ("pedidos") e partes_nao_batem
        # ("faltando"): as mesmas listas pelo nº na plataforma
        if isinstance(e.extra.get("pedidos"), list):
            e.extra["pedidos_plataforma"] = _plataforma(e.extra["pedidos"])
        if isinstance(e.extra.get("faltando"), list):
            e.extra["faltando_plataforma"] = _plataforma(e.extra["faltando"])
        raise
    return movs, pedidos, partes, total


def _parte_out(alvo: rat.Alvo, valor: Decimal) -> dict[str, Any]:
    return {
        "pedido_id": str(alvo.pedido_id),
        "pedido_bling": alvo.pedido_bling,
        "base": _num(alvo.base),
        "valor": _num(valor),
    }


_ERRO_SEM_BLING = (
    "a conta está sem loja do Bling ligada: o Sobrou dos pedidos não pode ser refeito agora"
)


async def _recalcular_no_rateio(session: AsyncSession, loja: ConciliacaoLoja) -> None:
    """Ratear e desfazer só valem junto com o recálculo. Sem loja do Bling ligada a
    rodada volta cedo sem mexer nos pedidos: a despesa sairia das Cobranças sem entrar em
    pedido nenhum (ou, no desfazer, voltaria às Cobranças com a parte ainda descontada).
    Desfaz tudo (a trava sai junto) e responde 409 (revisão de 19/11)."""
    res = await recalcular_loja(session, loja)
    if res.get("erro"):
        await session.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": "sem_bling",
                "mensagem": _ERRO_SEM_BLING,
                "message": _ERRO_SEM_BLING,
            },
        )


async def _acertar_fora_da_loja(
    session: AsyncSession, loja: ConciliacaoLoja, numeros: set[str]
) -> int:
    """Pedido que saiu da loja não é recalculado pela rodada: a coluna rateio, o Sobrou e
    a margem dele mudam aqui, na hora (molde do `_zerar_custo`)."""
    if not numeros:
        return 0
    fora = (
        (
            await session.execute(
                select(ConciliacaoPedido).where(
                    ConciliacaoPedido.integration_id == loja.integration_id,
                    ConciliacaoPedido.pedido_bling.in_(numeros),
                    ConciliacaoPedido.situacao == "fora_da_loja",
                )
            )
        )
        .scalars()
        .all()
    )
    if not fora:
        return 0
    novos = await rat.rateio_por_pedido(
        session, loja.integration_id, [p.pedido_bling for p in fora]
    )
    n = 0
    for p in fora:
        novo = novos.get(p.pedido_bling)
        if (p.rateio or rat.ZERO) == (novo or rat.ZERO):
            continue
        p.sobrou, p.margem = rat.sobrou_com_rateio_novo(p.sobrou, p.custo, p.rateio, novo)
        p.rateio = novo
        n += 1
    if n:
        await session.flush()
    return n


def _pedido_desfeito(p: ConciliacaoPedido | None) -> bool:
    """O pedido deixou de ser venda depois do rateio (cancelado, devolvido, saiu da loja):
    a parte fica nele, mas a tela avisa e oferece "Refazer"."""
    if p is None:
        return True
    # a mesma regra de quem não pode RECEBER parte (decisão 2): o rateio nunca nasce
    # com o aviso
    return rat.motivo_do_pedido(p) is not None


async def _rateios_out(
    session: AsyncSession, rateios: Sequence[ConciliacaoRateio]
) -> list[dict[str, Any]]:
    """O rateio completo: cabeçalho, linhas (com a marca de órfã), partes (com a situação
    de AGORA do pedido) e os avisos."""
    if not rateios:
        return []
    ids = [r.id for r in rateios]
    origens, partes = await rat.partes_por_rateio(session, ids)
    # As linhas e os pedidos vêm pelo JOIN com as origens/partes dos rateios: o nº de
    # parâmetros fica nos ids dos rateios (≤ 500), nunca nos nºs das partes — uma lista
    # de 32.767 nºs num IN derrubava o GET com 500 (revisão de 19/11)
    movs = {
        m.id: m
        for m in (
            await session.execute(
                select(ConciliacaoMovimento)
                .join(
                    ConciliacaoRateioOrigem,
                    ConciliacaoRateioOrigem.movimento_id == ConciliacaoMovimento.id,
                )
                .where(ConciliacaoRateioOrigem.rateio_id.in_(ids))
            )
        ).scalars()
    }
    lojas_ids = {r.integration_id for r in rateios}
    pedidos = {
        (p.integration_id, p.pedido_bling): p
        for p in (
            await session.execute(
                select(ConciliacaoPedido)
                .join(
                    ConciliacaoRateioParte,
                    sa_and(
                        ConciliacaoRateioParte.integration_id == ConciliacaoPedido.integration_id,
                        ConciliacaoRateioParte.pedido_bling == ConciliacaoPedido.pedido_bling,
                    ),
                )
                .where(ConciliacaoRateioParte.rateio_id.in_(ids))
            )
        ).scalars()
    }
    contas = {
        loja.integration_id: loja.conta
        for loja in (
            await session.execute(
                select(ConciliacaoLoja).where(ConciliacaoLoja.integration_id.in_(lojas_ids))
            )
        ).scalars()
    }
    saida = []
    for r in rateios:
        ativo = r.desfeito_em is None
        linhas = []
        orfao = False
        for o in origens.get(r.id, []):
            mov = movs.get(o.movimento_id)
            orfa = ativo and rat.origem_orfa(o, mov)
            orfao = orfao or orfa
            linhas.append(
                {
                    "id": str(o.id),
                    "movimento_id": str(o.movimento_id) if o.movimento_id else None,
                    "origem": o.origem,
                    "id_externo": o.id_externo,
                    "data": _iso(o.data),
                    "tipo": o.tipo,
                    "tipo_label": _rotulo_tipo(o.tipo),
                    "descricao": o.descricao_linha,
                    "valor": _num(o.valor),
                    "classificacao_anterior": o.classificacao_anterior,
                    "vinculado_por_anterior": o.vinculado_por_anterior,
                    "ativa": o.ativa,
                    "orfa": orfa,
                }
            )
        lista_partes = []
        cancelados: list[str] = []
        # 17/12 (M-1070): o nº na plataforma dos mesmos pedidos, na mesma ordem (a tela
        # mostra este; "pedidos_cancelados" segue a chave do Refazer)
        cancelados_plataforma: list[str] = []
        for pt in partes.get(r.id, []):
            ped = pedidos.get((pt.integration_id, pt.pedido_bling))
            desfeito = _pedido_desfeito(ped)
            if desfeito and pt.ativa:
                cancelados.append(pt.pedido_bling)
                cancelados_plataforma.append((ped.numeroloja if ped else None) or pt.pedido_bling)
            lista_partes.append(
                {
                    "id": str(pt.id),
                    "pedido_id": str(pt.pedido_id) if pt.pedido_id else None,
                    "pedido_bling": pt.pedido_bling,
                    "numeroloja": ped.numeroloja if ped else None,
                    "base": _num(pt.base),
                    "valor": _num(pt.valor),
                    "ativa": pt.ativa,
                    "situacao": ped.situacao if ped else None,
                    "situacao_label": rotulo_situacao(ped) if ped else None,
                    "etapa": ped.etapa if ped else None,
                    "sobrou": _num(ped.sobrou) if ped else None,
                    "cancelado": desfeito,
                }
            )
        tem_cancelado = ativo and bool(cancelados)
        saida.append(
            {
                "id": str(r.id),
                "integration_id": str(r.integration_id),
                "loja": contas.get(r.integration_id),
                "valor_total": _num(r.valor_total),
                "criterio": r.criterio,
                "criterio_label": rat.CRITERIO_LABELS.get(r.criterio, r.criterio),
                "periodo_de": _iso(r.periodo_de),
                "periodo_ate": _iso(r.periodo_ate),
                "filtro": r.filtro,
                "descricao": r.descricao,
                "criado_por": r.criado_por,
                "criado_em": _iso(r.criado_em),
                "desfeito_por": r.desfeito_por,
                "desfeito_em": _iso(r.desfeito_em),
                "desfeito_motivo": r.desfeito_motivo,
                "ativo": ativo,
                "n_linhas": len(linhas),
                "n_pedidos": len(lista_partes),
                "origens": linhas,
                "partes": lista_partes,
                "tem_pedido_cancelado": tem_cancelado,
                "orfao": orfao,
                "avisos": {
                    "tem_pedido_cancelado": tem_cancelado,
                    "pedidos_cancelados": cancelados if ativo else [],
                    "pedidos_cancelados_plataforma": cancelados_plataforma if ativo else [],
                    "orfao": orfao,
                },
            }
        )
    return saida


async def _rateio_ou_404(session: AsyncSession, rateio_id: UUID) -> ConciliacaoRateio:
    r = (
        await session.execute(
            select(ConciliacaoRateio)
            .where(ConciliacaoRateio.id == rateio_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if r is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail={"code": "rateio_nao_encontrado", "mensagem": "rateio não encontrado"},
        )
    return r


async def _rateios_do_pedido(session: AsyncSession, p: ConciliacaoPedido) -> list[dict[str, Any]]:
    """Bloco "Rateios recebidos" do Raio-X: os rateios ATIVOS com parte neste pedido."""
    rows = (
        await session.execute(
            select(ConciliacaoRateioParte, ConciliacaoRateio)
            .join(ConciliacaoRateio, ConciliacaoRateio.id == ConciliacaoRateioParte.rateio_id)
            .where(
                ConciliacaoRateioParte.integration_id == p.integration_id,
                ConciliacaoRateioParte.pedido_bling == p.pedido_bling,
                ConciliacaoRateioParte.ativa.is_(True),
            )
            .order_by(ConciliacaoRateio.criado_em)
        )
    ).all()
    if not rows:
        return []
    completos = {x["id"]: x for x in await _rateios_out(session, [r for _, r in rows])}
    saida = []
    for parte, r in rows:
        x = completos[str(r.id)]
        saida.append(
            {
                "rateio_id": x["id"],
                "valor": _num(parte.valor),
                "base": _num(parte.base),
                "valor_total": x["valor_total"],
                "criterio": x["criterio"],
                "criterio_label": x["criterio_label"],
                "descricao": x["descricao"],
                "criado_por": x["criado_por"],
                "criado_em": x["criado_em"],
                "periodo_de": x["periodo_de"],
                "periodo_ate": x["periodo_ate"],
                "n_pedidos": x["n_pedidos"],
                "n_linhas": x["n_linhas"],
                "origens": [
                    {
                        "data": o["data"],
                        "tipo": o["tipo"],
                        "tipo_label": o["tipo_label"],
                        "descricao": o["descricao"],
                        "valor": o["valor"],
                    }
                    for o in x["origens"]
                ],
                "tem_pedido_cancelado": x["tem_pedido_cancelado"],
                "pedidos_cancelados": x["avisos"]["pedidos_cancelados"],
                # 17/12 (M-1070): os mesmos, pelo nº na plataforma (a tela mostra este)
                "pedidos_cancelados_plataforma": x["avisos"]["pedidos_cancelados_plataforma"],
                # este pedido deixou de ser venda: a tela oferece "Refazer"
                "este_cancelado": _pedido_desfeito(p),
                "orfao": x["orfao"],
            }
        )
    return saida


async def _rateio_das_linhas(
    session: AsyncSession, movimento_ids: list[Any]
) -> dict[Any, dict[str, Any]]:
    """Por linha rateada do Extrato: o rateio ativo dela (entre quantos pedidos, quem,
    quando) — a caixa que substitui Vincular/Classificar."""
    if not movimento_ids:
        return {}
    rows = (
        await session.execute(
            select(ConciliacaoRateioOrigem.movimento_id, ConciliacaoRateio)
            .join(ConciliacaoRateio, ConciliacaoRateio.id == ConciliacaoRateioOrigem.rateio_id)
            .where(
                ConciliacaoRateioOrigem.movimento_id.in_(movimento_ids),
                ConciliacaoRateioOrigem.ativa.is_(True),
            )
        )
    ).all()
    if not rows:
        return {}
    n_pedidos = dict(
        (
            await session.execute(
                select(ConciliacaoRateioParte.rateio_id, func.count())
                .where(
                    ConciliacaoRateioParte.rateio_id.in_({r.id for _, r in rows}),
                    ConciliacaoRateioParte.ativa.is_(True),
                )
                .group_by(ConciliacaoRateioParte.rateio_id)
            )
        ).all()
    )
    return {
        mid: {
            "id": str(r.id),
            "valor_total": _num(r.valor_total),
            "criterio": r.criterio,
            "criterio_label": rat.CRITERIO_LABELS.get(r.criterio, r.criterio),
            "descricao": r.descricao,
            "n_pedidos": int(n_pedidos.get(r.id, 0)),
            "criado_por": r.criado_por,
            "criado_em": _iso(r.criado_em),
        }
        for mid, r in rows
    }


@router.get("/despesas-sem-pedido")
async def despesas_sem_pedido(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_PERM_PAINEL)],
    loja: str | None = None,
    de: date | None = None,
    ate: date | None = None,
) -> dict[str, Any]:
    """As linhas que podem ser rateadas (decisão 8): da loja, débito, sem pedido, depois
    do início, sem rateio ativo; do extrato com classificação vazia/publicidade/ajuste/
    outro (fora saque, reservas, pagamento da fatura e segurado), ou o Product Ads da
    fatura do ML. Aviso (não bloqueia): débito de ajuste com crédito do MESMO valor no
    mesmo dia — os "ajustes" da TikTok que se anulam."""
    alvo = await _loja_do_rateio(session, loja)
    mov = ConciliacaoMovimento
    desde = max(de or alvo.inicio, alvo.inicio)
    tem_origem = (
        select(ConciliacaoRateioOrigem.id)
        .where(
            ConciliacaoRateioOrigem.movimento_id == mov.id,
            ConciliacaoRateioOrigem.ativa.is_(True),
        )
        .exists()
    )
    conds: list[Any] = [
        mov.integration_id == alvo.integration_id,
        mov.pedido_bling.is_(None),
        mov.debito - mov.credito > 0,
        mov.data >= _inicio_do_dia(desde),
        or_(
            mov.origem.in_(ORIGENS_EXTRATO),
            sa_and(mov.origem == ORIGEM_FATURA, mov.tipo == rat.TIPO_ADS_DA_FATURA),
        ),
        or_(
            mov.classificacao.is_(None),
            mov.classificacao.in_([c for c in rat.CLASSIFICACOES_RATEAVEIS if c]),
        ),
        mov.tipo.notin_(tuple(rat.TIPOS_NUNCA | set(TIPOS_RESERVA_SET))),
        ~tem_origem,
    ]
    if ate and ate < date.max:
        # 31/12/9999 = sem fim (o dia seguinte não existe: OverflowError → 500)
        conds.append(mov.data < _inicio_do_dia(ate) + timedelta(days=1))
    linhas = [
        m
        for m in (
            await session.execute(
                select(mov).where(*conds).order_by(mov.data, mov.id).limit(_MAX_LINHAS_RATEIO)
            )
        ).scalars()
        if rat.motivo_nao_rateavel(m, alvo.inicio) is None
    ]
    dias_extrato = {rat.dia_da_linha(m) for m in linhas if rat.e_do_extrato(m.origem)}
    fechados = (
        {
            d
            for (d,) in (
                await session.execute(
                    select(ConciliacaoDia.dia).where(
                        ConciliacaoDia.integration_id == alvo.integration_id,
                        ConciliacaoDia.dia.in_(dias_extrato),
                        ConciliacaoDia.fechado_em.isnot(None),
                    )
                )
            ).all()
        }
        if dias_extrato
        else set()
    )
    ajustes = [
        m
        for m in linhas
        if rat.e_do_extrato(m.origem)
        and ((m.tipo or "").startswith("ajuste") or m.classificacao == "ajuste")
    ]
    creditos_iguais: set[tuple[date | None, Decimal]] = set()
    if ajustes:
        dias_aj = {rat.dia_da_linha(m) for m in ajustes}
        ini_aj = _inicio_do_dia(min(d for d in dias_aj if d))
        fim_aj = _inicio_do_dia(max(d for d in dias_aj if d)) + timedelta(days=1)
        for c in (
            await session.execute(
                select(mov).where(
                    mov.integration_id == alvo.integration_id,
                    mov.origem.in_(ORIGENS_EXTRATO),
                    mov.credito > 0,
                    mov.credito.in_({rat.valor_da_linha(m) for m in ajustes}),
                    mov.data >= ini_aj,
                    mov.data < fim_aj,
                )
            )
        ).scalars():
            creditos_iguais.add((rat.dia_da_linha(c), rat.centavos(c.credito)))
    saida = []
    for m in linhas:
        dia = rat.dia_da_linha(m)
        valor = rat.valor_da_linha(m)
        saida.append(
            {
                "id": str(m.id),
                "origem": m.origem,
                "tipo": m.tipo,
                "tipo_label": _rotulo_tipo(m.tipo),
                "data": _iso(m.data),
                "dia": _iso(dia),
                "descricao": m.descricao,
                "valor": _num(valor),
                "classificacao": m.classificacao,
                "classificacao_label": CLASSIFICACAO_LABELS.get(m.classificacao or "")
                if m.classificacao
                else None,
                # linha da fatura do ML não faz parte de dia nenhum
                "dia_fechado": rat.e_do_extrato(m.origem) and dia in fechados,
                "tem_credito_igual": m in ajustes and (dia, valor) in creditos_iguais,
            }
        )
    return {
        "loja": alvo.conta,
        "integration_id": str(alvo.integration_id),
        "inicio": alvo.inicio.isoformat(),
        "de": desde.isoformat(),
        "ate": _iso(ate),
        "linhas": saida,
        "total": len(saida),
        "valor_total": _num(sum((rat.valor_da_linha(m) for m in linhas), rat.ZERO)),
    }


@router.get("/rateios/pedidos-elegiveis")
async def pedidos_elegiveis(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_PERM_PAINEL)],
    loja: str | None = None,
    de: date | None = None,
    ate: date | None = None,
    situacao: str | None = None,
) -> dict[str, Any]:
    """Pedidos que podem receber parte: da loja, vendidos no período (data da venda) e
    que não deixaram de ser venda (cancelado, devolvido, estornado ou "bateu" sem sobrar
    dinheiro, saiu da loja, venda não lida — rat.pode_receber_parte). Aguardando pode (a
    parte aparece na coluna Rateio até liberar). `situacao_bling` vai junto: a tela marca
    quem está em devolução no Bling (metade termina desfeito, metade continua venda)."""
    alvo = await _loja_do_rateio(session, loja)
    ped = ConciliacaoPedido
    conds: list[Any] = [
        ped.integration_id == alvo.integration_id,
        rat.pode_receber_parte(ped),
    ]
    if de:
        conds.append(ped.data_pedido >= _inicio_do_dia(de))
    if ate and ate < date.max:
        # 31/12/9999 = sem fim (o dia seguinte não existe: OverflowError → 500)
        conds.append(ped.data_pedido < _inicio_do_dia(ate) + timedelta(days=1))
    if situacao:
        conds.append(ped.situacao.in_([x.strip() for x in situacao.split(",") if x.strip()]))
    rows = (
        (
            await session.execute(
                select(ped)
                .where(*conds)
                .order_by(ped.data_pedido.nullslast(), ped.pedido_bling)
                .limit(_MAX_PEDIDOS_RATEIO + 1)
            )
        )
        .scalars()
        .all()
    )
    cortado = len(rows) > _MAX_PEDIDOS_RATEIO
    rows = rows[:_MAX_PEDIDOS_RATEIO]
    return {
        "loja": alvo.conta,
        "integration_id": str(alvo.integration_id),
        "pedidos": [
            {
                "id": str(p.id),
                "pedido_bling": p.pedido_bling,
                "numeroloja": p.numeroloja,
                "data_venda": _iso(p.data_pedido),
                "bling_total": _num(p.bling_total),
                "situacao": p.situacao,
                "situacao_label": rotulo_situacao(p),
                "situacao_bling": p.situacao_bling,
                "etapa": p.etapa,
                "etapa_label": ETAPA_LABELS.get(p.etapa, p.etapa),
                "sobrou": _num(p.sobrou),
                "rateio": _num(p.rateio),
            }
            for p in rows
        ],
        "total": len(rows),
        "cortado": cortado,
    }


@router.post("/rateios/previa")
async def previa_do_rateio(
    body: RateioBody,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_PERM_PAINEL)],
) -> dict[str, Any]:
    """A conta das partes, sem gravar nada (a tela mostra "Total rateado = R$ X ✔")."""
    alvo = await _loja_do_rateio(session, body.loja)
    try:
        movs, _pedidos, partes, total = await _montar_rateio(session, alvo, body)
    except rat.RateioInvalido as e:
        raise _erro_rateio(e) from e
    soma = sum((v for _, v in partes), rat.ZERO)
    return {
        "loja": alvo.conta,
        "criterio": body.criterio,
        "linhas": len(movs),
        "valor_total": _num(total),
        "partes": [_parte_out(a, v) for a, v in partes],
        "soma": _num(soma),
        "confere": soma == total,
    }


@router.post("/rateios")
async def criar_rateio(
    body: RateioCriar,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_PERM_RATEIO)],
) -> dict[str, Any]:
    """Grava o rateio: cabeçalho, linhas e partes; cada linha vira "rateado" (quem e
    quando); recalcula a loja na mesma transação e acerta na hora o pedido que saiu da
    loja. Vale em dia fechado (o saldo do dia não muda)."""
    alvo = await _loja_do_rateio(session, body.loja)
    if body.periodo_de and body.periodo_ate and body.periodo_de > body.periodo_ate:
        raise HTTPException(
            422,
            detail={
                "code": "periodo_invalido",
                "mensagem": "o início do período é depois do fim",
                "message": "o início do período é depois do fim",
            },
        )
    await _travar_loja(session, alvo.integration_id)
    # as linhas e os pedidos são lidos DEPOIS da trava (a rodada pode ter mexido)
    try:
        movs, pedidos, partes, total = await _montar_rateio(session, alvo, body)
    except rat.RateioInvalido as e:
        raise _erro_rateio(e) from e
    agora = datetime.now(UTC)
    quem = nome_do_usuario(user)[:120]
    rateio = ConciliacaoRateio(
        integration_id=alvo.integration_id,
        valor_total=total,
        criterio=body.criterio,
        periodo_de=body.periodo_de,
        periodo_ate=body.periodo_ate,
        filtro=body.filtro,
        descricao=(body.descricao or "").strip() or None,
        criado_por=quem,
        criado_em=agora,
    )
    session.add(rateio)
    await session.flush()
    for m in movs:
        session.add(
            ConciliacaoRateioOrigem(
                rateio_id=rateio.id,
                integration_id=alvo.integration_id,
                movimento_id=m.id,
                origem=m.origem,
                id_externo=m.id_externo,
                data=m.data,
                tipo=m.tipo,
                descricao_linha=m.descricao,
                valor=rat.valor_da_linha(m),
                classificacao_anterior=m.classificacao,
                vinculado_por_anterior=m.vinculado_por,
                vinculado_em_anterior=m.vinculado_em,
            )
        )
        m.classificacao = RATEADO
        m.vinculado_por = quem
        m.vinculado_em = agora
    for a, valor in partes:
        session.add(
            ConciliacaoRateioParte(
                rateio_id=rateio.id,
                integration_id=alvo.integration_id,
                pedido_bling=a.pedido_bling,
                pedido_id=a.pedido_id,
                base=a.base,
                valor=valor,
            )
        )
    await session.flush()
    await _recalcular_no_rateio(session, alvo)
    # A situação conferida acima é a da última rodada; este recálculo lê o Bling de
    # agora. Pedido que deixou de ser venda desde então não recebe parte (decisão 2):
    # desfaz tudo (nada foi gravado) e diz qual tirar da lista.
    virou = (
        await session.execute(
            select(
                ConciliacaoPedido.pedido_bling,
                ConciliacaoPedido.numeroloja,
                ConciliacaoPedido.situacao,
                ConciliacaoPedido.custo_regra,
                ConciliacaoPedido.recebido,
                ConciliacaoPedido.venda_liquido,
                ConciliacaoPedido.liberado_em,
            ).where(
                ConciliacaoPedido.integration_id == alvo.integration_id,
                ConciliacaoPedido.id.in_([p.id for p in pedidos]),
                ~rat.pode_receber_parte(ConciliacaoPedido),
            )
        )
    ).all()
    if virou:
        em_ordem = sorted(virou, key=lambda x: rat.ordem_do_numero(x.pedido_bling))
        nums = [v.pedido_bling for v in em_ordem]
        # 17/12 (M-1070): o nº na plataforma junto e "Bling" fora dos textos
        detalhes = [
            {
                "pedido_bling": v.pedido_bling,
                "numeroloja": v.numeroloja,
                "situacao": v.situacao,
                "motivo": f"{rat.motivo_do_pedido(v)} (mudou desde a última rodada)",
            }
            for v in em_ordem
        ]
        await session.rollback()
        raise _erro_rateio(
            rat.RateioInvalido(
                "pedido_nao_pode_receber",
                "pedido mudou desde a última rodada (deixou de ser venda) e não recebe "
                "parte: tire-o da lista",
                pedidos=nums,
                pedidos_plataforma=[v.numeroloja or v.pedido_bling for v in em_ordem],
                detalhes=detalhes,
            )
        )
    await _acertar_fora_da_loja(session, alvo, {p.pedido_bling for p in pedidos})
    await session.commit()
    logger.info(
        "conciliacao_rateio_criado",
        loja=alvo.conta,
        rateio=str(rateio.id),
        valor=str(total),
        linhas=len(movs),
        pedidos=len(partes),
        por=quem,
    )
    return (await _rateios_out(session, [await _rateio_ou_404(session, rateio.id)]))[0]


@router.post("/rateios/{rateio_id}/desfazer")
async def desfazer_rateio(
    rateio_id: UUID,
    body: RateioDesfazer,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_PERM_RATEIO)],
) -> dict[str, Any]:
    """Desfaz com motivo (nada é apagado): as linhas voltam à classificação e ao
    "quem/quando" de antes (só se ainda estão "rateado"), as partes saem dos pedidos e a
    loja é recalculada. A linha que volta SEM destino num dia fechado reabre o dia."""
    motivo = (body.motivo or "").strip()
    r = await _rateio_ou_404(session, rateio_id)
    if len(motivo) < 3:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "motivo_obrigatorio",
                "mensagem": "pra desfazer o rateio, diga o motivo",
                "message": "pra desfazer o rateio, diga o motivo",
            },
        )
    loja = (
        await session.execute(
            select(ConciliacaoLoja).where(ConciliacaoLoja.integration_id == r.integration_id)
        )
    ).scalar_one_or_none()
    if loja is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail={"code": "loja_nao_ligada"})
    await _travar_loja(session, r.integration_id)
    r = await _rateio_ou_404(session, rateio_id)  # relido depois da trava
    if r.desfeito_em is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": "ja_desfeito",
                "mensagem": f"este rateio já foi desfeito por {r.desfeito_por}",
                "message": f"este rateio já foi desfeito por {r.desfeito_por}",
                "por": r.desfeito_por,
                "em": _iso(r.desfeito_em),
            },
        )
    agora = datetime.now(UTC)
    quem = nome_do_usuario(user)[:120]
    origens, partes = await rat.partes_por_rateio(session, [r.id])
    ids_movs = {o.movimento_id for o in origens.get(r.id, []) if o.movimento_id}
    movs = (
        {
            m.id: m
            for m in (
                await session.execute(
                    select(ConciliacaoMovimento)
                    .where(ConciliacaoMovimento.id.in_(ids_movs))
                    .execution_options(populate_existing=True)
                )
            ).scalars()
        }
        if ids_movs
        else {}
    )
    dias_sem_dono: set[date | None] = set()
    for o in origens.get(r.id, []):
        if not o.ativa:
            continue
        o.ativa = False
        m = movs.get(o.movimento_id)
        if m is None or m.classificacao != RATEADO:
            continue
        m.classificacao = o.classificacao_anterior
        m.vinculado_por = o.vinculado_por_anterior
        m.vinculado_em = o.vinculado_em_anterior
        if m.classificacao is None and not m.pedido_bling and rat.e_do_extrato(m.origem):
            dias_sem_dono.add(rat.dia_da_linha(m))
    for pt in partes.get(r.id, []):
        pt.ativa = False
    r.desfeito_por = quem
    r.desfeito_em = agora
    r.desfeito_motivo = motivo
    await session.flush()
    # a linha volta sem dono num dia fechado: o dia reabre, como o robô faz
    dias_reabertos = await reabrir_dias(
        session,
        loja,
        dias_sem_dono,
        motivo=f"rateio desfeito por {quem}: linha de despesa volta sem dono",
    )
    await _recalcular_no_rateio(session, loja)
    await _acertar_fora_da_loja(session, loja, {pt.pedido_bling for pt in partes.get(r.id, [])})
    await session.commit()
    logger.info(
        "conciliacao_rateio_desfeito",
        loja=loja.conta,
        rateio=str(r.id),
        por=quem,
        dias_reabertos=dias_reabertos,
    )
    return {
        "ok": True,
        "dias_reabertos": dias_reabertos,
        "rateio": (await _rateios_out(session, [await _rateio_ou_404(session, r.id)]))[0],
    }


@router.get("/rateios")
async def listar_rateios(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_PERM_PAINEL)],
    loja: str | None = None,
    de: date | None = None,
    ate: date | None = None,
    incluir_desfeitos: bool = False,
    movimento_id: UUID | None = None,
    orfao: bool = False,
) -> dict[str, Any]:
    """Os rateios da loja (sem `loja`: de todas), com linhas, partes e avisos. `de`/`ate`
    pegam o rateio cujo período, data de criação ou alguma linha cai no intervalo;
    `orfao=1` só os que têm linha de despesa sumida (a regra do contador do Resumo).
    Os filtros vão no SQL, ANTES do corte dos 500 mais novos (senão um rateio mais velho
    sumia do filtro e do "Ver rateios" enquanto o contador dizia que ele existe)."""
    if (loja or "").strip():
        ids = [(await _loja_do_rateio(session, loja)).integration_id]
    else:
        ids = [x.integration_id for x in await lojas_ativas(session)]
    conds: list[Any] = [ConciliacaoRateio.integration_id.in_(ids)]
    if not incluir_desfeitos:
        conds.append(ConciliacaoRateio.desfeito_em.is_(None))
    if movimento_id is not None:
        conds.append(
            ConciliacaoRateio.id.in_(
                select(ConciliacaoRateioOrigem.rateio_id).where(
                    ConciliacaoRateioOrigem.movimento_id == movimento_id
                )
            )
        )
    if de or ate:
        conds.append(_rateio_no_intervalo(de, ate))
    if orfao:
        conds.append(rat.rateio_com_origem_orfa())
    rateios = list(
        (
            await session.execute(
                select(ConciliacaoRateio)
                .where(*conds)
                .order_by(ConciliacaoRateio.criado_em.desc())
                .limit(500)
            )
        ).scalars()
    )
    saida = await _rateios_out(session, rateios)
    return {"rateios": saida, "total": len(saida)}


def _rateio_no_intervalo(de: date | None, ate: date | None) -> Any:
    """Rateio criado no intervalo (dia em BRT), OU com o período escolhido cruzando o
    intervalo, OU com alguma linha de despesa com data no intervalo (dia em BRT)."""
    rat_t = ConciliacaoRateio
    origem_t = ConciliacaoRateioOrigem

    def entre(dia: Any) -> list[Any]:
        return ([dia >= de] if de else []) + ([dia <= ate] if ate else [])

    criado = func.date(func.timezone(_FUSO_SQL, rat_t.criado_em))
    periodo = [or_(rat_t.periodo_de.isnot(None), rat_t.periodo_ate.isnot(None))]
    if ate:
        periodo.append(or_(rat_t.periodo_de.is_(None), rat_t.periodo_de <= ate))
    if de:
        periodo.append(or_(rat_t.periodo_ate.is_(None), rat_t.periodo_ate >= de))
    linha = (
        select(origem_t.id)
        .where(
            origem_t.rateio_id == rat_t.id,
            origem_t.data.isnot(None),
            *entre(func.date(func.timezone(_FUSO_SQL, origem_t.data))),
        )
        .exists()
    )
    return or_(sa_and(*entre(criado)), sa_and(*periodo), linha)


@router.get("/rateios/{rateio_id}")
async def ver_rateio(
    rateio_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[User, Depends(_PERM_PAINEL)],
) -> dict[str, Any]:
    return (await _rateios_out(session, [await _rateio_ou_404(session, rateio_id)]))[0]
