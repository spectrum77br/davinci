"""Pedidos 2 › Status do pedido na plataforma, com o envio e a localização (01/12/2026).

Pedido do dono: "na parte que temos em logística, mostrarmos em pedidos também um campo status e,
ao clicar, abre as infos do pedido ali como em logística, bota a localização lá dentro: a ideia é
tirar essas infos de logística e botar dentro do pedido". E, no mesmo dia: "por enquanto deixe
mostrando nas duas". A Logística segue como está; o Pedidos 2 só LÊ o que ela já guarda (a tabela
`logistica`: um caso para praticamente todo pedido não cancelado, 4.148 de 4.686 em 30 dias).

  POST /api/pedidos-venda/logistica   {"numeros": ["311431", …]}   (até 200)
       a coluna Status de uma página da lista → 200 {"pedidos": {numero: {"status",
       "localizacao"}}} só com os números que têm caso. `status` é a mesma chave da coluna
       "Status Plataforma" da Logística (`logistica_rules.assinatura_para`).
  GET  /api/pedidos-venda/{numero}/logistica
       o painel "Status do pedido" → 200 {"numero", "caso": {…} | null}: o que o Raio-X da
       Logística mostra, montado pelo MESMO código dela (`routers/logistica._to_out`, a regra da
       aba Status, o chamado, o pacote de volta), sem o nome nem o e-mail do comprador.

Quem pode: quem vê o Pedidos 2 (`deps.erp.require_erp_pedidos`). SÓ LEITURA, SÓ BANCO: nenhuma
chamada de fora. Atualizar status, atualizar localização, editar o caso e as ações da regra
continuam na Logística. O número é o do pedido no sistema (`bling_orders.numero`, só dígitos).
"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Annotated, Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Path
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.erp import require_erp_pedidos
from app.models import Logistica, LogisticaStatus, User
from app.routers import logistica as tela
from app.schemas.logistica import LogisticaOut
from app.services import logistica_match, logistica_rules

router = APIRouter(prefix="/api/pedidos-venda", tags=["pedidos"])

Sessao = Annotated[AsyncSession, Depends(get_session)]
Quem = Annotated[User, Depends(require_erp_pedidos)]
Numero = Annotated[str, Path(pattern=r"^[0-9]{1,20}$")]
MAX_NUMEROS = 200
_NUMERO = re.compile(r"[0-9]{1,20}")
_BRT = ZoneInfo("America/Sao_Paulo")
# Campo extra do Mercado Livre que a Logística mostra com outro nome (a tela dela faz o mesmo).
_ROTULOS = {"return_destino": "Destino da devolução"}
_VALORES = {"return_destino": {"seller_address": "endereço da conta", "warehouse": "galpão do ML"}}


class StatusIn(BaseModel):
    numeros: list[str] = Field(..., max_length=MAX_NUMEROS)


def _hora(valor: datetime | str | None) -> str | None:
    """dd/mm/aaaa HH:MM de Brasília, ou None."""
    if not valor:
        return None
    if isinstance(valor, str):
        try:
            valor = datetime.fromisoformat(valor.replace("Z", "+00:00"))
        except ValueError:
            return None
    if valor.tzinfo is None:
        valor = valor.replace(tzinfo=ZoneInfo("UTC"))
    return valor.astimezone(_BRT).strftime("%d/%m/%Y %H:%M")


def _dia(valor: date | None) -> str | None:
    return valor.strftime("%d/%m/%Y") if valor else None


def eh_correios(rastreio: str | None) -> bool:
    """O mesmo teste da tela da Logística: código que termina em BR."""
    r = (rastreio or "").strip().upper()
    return len(r) >= 4 and r.endswith("BR")


def status_linhas(out: LogisticaOut) -> list[dict[str, Any]]:
    """O status aberto campo a campo, do mais antigo para o mais novo (sem data vai para o fim),
    como no Raio-X. `aprox` = a plataforma não informa a hora exata daquele campo."""
    linhas = sorted(
        enumerate(out.status_detalhe), key=lambda p: (p[1].em is None, p[1].em or "", p[0])
    )
    return [
        {
            "quando": _hora(linha.em),
            "aprox": bool(linha.em and linha.fonte and linha.fonte != "plataforma"),
            "rotulo": _ROTULOS.get(linha.campo, linha.rotulo),
            "valor": _VALORES.get(linha.campo, {}).get(linha.valor, linha.valor),
        }
        for _, linha in linhas
    ]


def caso_out(out: LogisticaOut) -> dict[str, Any]:
    """O que o painel mostra. Nada do comprador (nome, e-mail, mensagens) sai daqui."""
    aba = out.chamado_aba
    protocolo = (out.chamado or "").strip() or ((aba.chamado or "").strip() if aba else "")
    volta = None
    if out.volta_rastreio or out.volta_localizacao:
        volta = {
            "rastreio": out.volta_rastreio,
            "localizacao": out.volta_localizacao,
            "em": _hora(out.volta_localizacao_em),
            "grave": bool(out.volta_grave),
        }
    return {
        "plataforma": out.plataforma,
        "conta": out.conta,
        "status": out.status_plataforma,
        "status_linhas": status_linhas(out),
        "status_lido_em": _hora(out.status_lido_em),
        "rastreio": (out.rastreio or "").strip() or None,
        "localizacao": (out.localizacao or "").strip() or None,
        # Só quando a localização veio dos Correios: sem isto ela é o que a plataforma diz.
        "correios": eh_correios(out.rastreio),
        "localizacao_em": _hora(out.localizacao_at),
        "rastreio_lido_em": _hora(out.rastreio_lido_em or out.localizacao_at),
        "servico_envio": out.servico_envio,
        "postagem": _dia(out.postagem_data),
        "previsao_transportadora": _dia(out.previsao_correios),
        "entregar_ate": _dia(out.prazo_entrega_amazon),
        "entregue_em": _hora(out.entregue_em),
        "problema": (out.problema_correios or "").strip() or None,
        "volta": volta,
        "situacao": out.status_bling,
        "divergencia": out.divergencia,
        "regra": {
            "casou": bool(out.acao_match),
            "resumo": list(out.acao_resumo),
            "monitorar": bool(out.acao_monitorar),
            # Fim da cadeia de status (nada a fazer): sem regra casada, não é "combinação nova".
            "resolvido": bool(out.acao_resolvido),
        },
        "chamado": (
            {
                "protocolo": protocolo or None,
                "resolvido": bool(aba.resolvido) if aba else None,
                "origem": aba.origem if aba else None,
            }
            if protocolo or aba
            else None
        ),
    }


async def _casos(session: AsyncSession, numeros: list[str]) -> dict[str, Logistica]:
    """O caso de cada pedido (o mais novo, se houver mais de um)."""
    if not numeros:
        return {}
    linhas = (
        (
            await session.execute(
                select(Logistica)
                .where(Logistica.pedido_bling.in_(numeros))
                .order_by(Logistica.created_at)
            )
        )
        .scalars()
        .all()
    )
    return {(c.pedido_bling or "").strip(): c for c in linhas}


@router.post("/logistica")
async def status_dos_pedidos(body: StatusIn, session: Sessao, _user: Quem) -> dict[str, Any]:
    numeros = sorted({n.strip() for n in body.numeros if _NUMERO.fullmatch(n.strip())})
    casos = await _casos(session, numeros)
    return {
        "pedidos": {
            numero: {
                "status": logistica_rules.assinatura_para(c.plataforma, c.meli_status or {}),
                "localizacao": (c.localizacao or "").strip() or None,
            }
            for numero, c in casos.items()
        }
    }


@router.get("/{numero}/logistica")
async def logistica_do_pedido(numero: Numero, session: Sessao, _user: Quem) -> dict[str, Any]:
    caso = (await _casos(session, [numero])).get(numero)
    if caso is None:
        return {"numero": numero, "caso": None}
    regras = list((await session.execute(select(LogisticaStatus))).scalars().all())
    candidatas = logistica_match.find_matching_rules(
        regras,
        assinatura=logistica_rules.assinatura_para(caso.plataforma, caso.meli_status or {}),
        plataforma=logistica_match.plataforma_regra_da_linha(caso),
        localizacao=logistica_match.localizacao_da_linha(caso),
    )
    out = tela._to_out(
        caso,
        candidatas,
        chamado_aba=(await tela._chamados_aba_map(session, {numero})).get(numero),
        volta=(await tela._voltas_map(session, {numero})).get(numero),
    )
    return {"numero": numero, "caso": caso_out(out)}
