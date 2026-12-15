"""Casos parecidos que já fecharam com valor (Marco, 15/12/2026).

"Pegar o que já foi resolvido no nosso banco e deu certo como contexto": o Gerente de Chamados
pede, para um caso, os chamados FECHADOS COM VALOR da mesma plataforma e origem, ganhos e perdas
separados, com a jogada de cada um (o que mandamos, o que a plataforma respondeu, o que a equipe
mandou fazer). Só leitura; vale para o cérebro desligado."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.models import Chamado, ChamadoCerebro, ChamadoMensagem

pytestmark = pytest.mark.asyncio

_LEGADO = "tok-nf-legado"  # noqa: S105
_GERENTE = "cerebro_gerente_parecidos"  # noqa: S105
_H = {"X-Agent-Token": _GERENTE}
_URL = "/api/chamados/agent/parecidos"
_AGORA = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)


def _fala(ch, direcao, tipo, texto, *, status="enviada", h=0, autor=None):
    return ChamadoMensagem(
        chamado_id=ch.id,
        direcao=direcao,
        tipo=tipo,
        texto=texto,
        canal="manual",
        status=status,
        autor_nome=autor,
        created_at=ch.created_at + timedelta(hours=h),
    )


@pytest.fixture
async def cenario(db, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "nf_agent_token", _LEGADO)
    db.add(
        ChamadoCerebro(
            nome="Gerente de Chamados",
            token_hash=hashlib.sha256(_GERENTE.encode()).hexdigest(),
            ligada=False,
        )
    )

    def caso(pedido, plataforma, origem, *, valor=None, dias=0, resolvido=True, **mais):
        ch = Chamado(
            pedido_bling=pedido,
            plataforma=plataforma,
            origem=origem,
            conta="atv",
            resolvido=resolvido,
            valor_recuperado=None if valor is None else Decimal(valor),
            resolvido_at=_AGORA - timedelta(days=dias) if resolvido else None,
            created_at=_AGORA - timedelta(days=dias + 5),
            **mais,
        )
        db.add(ch)
        return ch

    aberto = caso("900100", "Shopee", "devolucao", resolvido=False)
    g_novo = caso("900101", "shopee", "devolucao", valor="1055.02", dias=1)
    g_velho = caso("900102", "Shopee", "devolucao", valor="80.00", dias=9, produto="Estojo azul")
    perda = caso("900103", "shopee", "devolucao", valor="-238.50", dias=2)
    caso("900104", "shopee", "logistica", valor="50.00", dias=1)  # outra origem
    caso("900105", "tiktok", "devolucao", valor="929.24", dias=1)  # outra plataforma
    caso("900106", "shopee", "devolucao", valor="0", dias=1)  # fechado sem valor
    caso("900107", "shopee", "devolucao", dias=1)  # fechado sem valor gravado
    caso("900108", "Mercado Livre", "devolucao", valor="300.00", dias=3)
    caso("900109", "ml", "devolucao", valor="-40.00", dias=4)
    await db.flush()
    reg = "registrada"
    longa = "2ª disputa: etiqueta de devolução anexada. " + "x" * 800
    db.add_all(
        [
            _fala(g_novo, "enviada", "abertura", "Abrimos com 3 fotos do estojo vazio.", h=0),
            _fala(g_novo, "sistema", "analise", "classe: golpe; ação: replicar", status=reg, h=1),
            _fala(g_novo, "recebida", "resposta", "Recusado na 1ª análise.", status=reg, h=2),
            _fala(g_novo, "sistema", "instrucao", "Abre a 2ª disputa.", status=reg, h=3,
                  autor="cairo"),
            _fala(g_novo, "sistema", "instrucao", "Lembrete automático: 2 dias sem novidade.",
                  status=reg, h=3, autor="sistema"),
            _fala(g_novo, "enviada", "replica", "Falhou no envio.", status="falhou", h=4),
            _fala(g_novo, "enviada", "replica", longa, h=5),
            _fala(g_novo, "recebida", "resposta", "Compensação aprovada.", status=reg, h=6),
            _fala(perda, "enviada", "abertura", "Pedimos a compensação pelo extravio.", h=0),
        ]
        + [_fala(g_velho, "enviada", "replica", f"Cobrança {i}", h=2 * i) for i in range(15)]
        + [_fala(g_velho, "recebida", "resposta", f"Em análise {i}", status=reg, h=2 * i + 1)
           for i in range(15)]
    )
    await db.commit()
    return {"aberto": str(aberto.id)}


async def test_parecidos_do_caso_ganhos_e_perdas_com_a_jogada(client, db, cenario):
    antes = (await db.execute(select(func.count()).select_from(ChamadoMensagem))).scalar_one()
    r = await client.post(_URL, headers=_H, json={"pedido_bling": "900100"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert (out["plataforma"], out["origem"]) == ("shopee", "devolucao")
    # só a mesma plataforma e origem, fechados com valor; o próprio caso fica de fora
    assert [c["pedido_bling"] for c in out["ganhos"]] == ["900101", "900102"]  # mais novo primeiro
    assert [c["pedido_bling"] for c in out["perdas"]] == ["900103"]
    assert out["placar"] == {
        "ganhos": 2,
        "valor_ganho": "1135.02",
        "perdas": 1,
        "valor_perdido": "238.50",
    }
    g = out["ganhos"][0]
    assert (g["valor"], g["nossas"], g["recebidas"], g["cortada"]) == ("1055.02", 2, 2, False)
    # a jogada: o que saiu de verdade, a resposta e a instrução de uma PESSOA; sem análise,
    # sem envio que falhou e sem lembrete automático
    assert [(f["de"], f["tipo"]) for f in g["conversa"]] == [
        ("nos", "abertura"),
        ("plataforma", "resposta"),
        ("equipe", "instrucao"),
        ("nos", "replica"),
        ("plataforma", "resposta"),
    ]
    longa = g["conversa"][3]["texto"]
    assert longa.endswith("[…]") and len(longa) < 470
    # conversa comprida: as 2 primeiras falas nossas e as 4 últimas, cada uma com a resposta
    # que veio logo depois, e as 2 últimas respostas da plataforma
    v = out["ganhos"][1]
    assert (v["nossas"], v["recebidas"], v["cortada"]) == (15, 15, True)
    assert [f["texto"] for f in v["conversa"]] == [
        "Cobrança 0", "Em análise 0", "Cobrança 1", "Em análise 1",
        "Cobrança 11", "Em análise 11", "Cobrança 12", "Em análise 12",
        "Cobrança 13", "Em análise 13", "Cobrança 14", "Em análise 14",
    ]
    assert out["perdas"][0]["valor"] == "-238.50"
    # só leitura
    depois = (await db.execute(select(func.count()).select_from(ChamadoMensagem))).scalar_one()
    assert depois == antes


async def test_parecidos_por_plataforma_termo_e_limite(client, cenario):
    # Mercado Livre junta as grafias (ml, mercado livre); sem origem vêm todas as origens
    r = await client.post(_URL, headers=_H, json={"plataforma": "ML"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert [c["pedido_bling"] for c in out["ganhos"]] == ["900108"]
    assert [c["pedido_bling"] for c in out["perdas"]] == ["900109"]
    assert out["origem"] is None

    r = await client.post(_URL, headers=_H, json={"plataforma": "shopee"})
    assert [c["pedido_bling"] for c in r.json()["ganhos"]] == ["900101", "900104", "900102"]

    # termo: na conversa, no produto ou na observação; % e _ valem como letra
    r = await client.post(_URL, headers=_H, json={"pedido_bling": "900100", "termo": "estojo"})
    out = r.json()
    assert [c["pedido_bling"] for c in out["ganhos"]] == ["900101", "900102"]
    assert out["placar"]["perdas"] == 0 and out["perdas"] == []
    r = await client.post(_URL, headers=_H, json={"pedido_bling": "900100", "termo": "extravio"})
    assert [c["pedido_bling"] for c in r.json()["perdas"]] == ["900103"]
    assert r.json()["ganhos"] == []
    r = await client.post(_URL, headers=_H, json={"pedido_bling": "900100", "termo": "%"})
    assert r.json()["placar"]["ganhos"] == 0
    # a análise da IA não conta como conversa do caso
    r = await client.post(_URL, headers=_H, json={"pedido_bling": "900100", "termo": "golpe"})
    assert r.json()["placar"]["ganhos"] == 0

    r = await client.post(_URL, headers=_H, json={"pedido_bling": "900100", "limite": 1})
    out = r.json()
    assert [c["pedido_bling"] for c in out["ganhos"]] == ["900101"]
    assert out["placar"]["ganhos"] == 2  # o placar é do grupo inteiro, não da página


async def test_parecidos_recusa_o_que_nao_vale(client, cenario):
    corpo = {"pedido_bling": "900100"}
    assert (await client.post(_URL, headers={"X-Agent-Token": "x"}, json=corpo)).status_code == 401
    legado = await client.post(_URL, headers={"X-Agent-Token": _LEGADO}, json=corpo)
    assert legado.status_code == 403, legado.text
    assert (await client.post(_URL, headers=_H, json={})).status_code == 422
    assert (await client.post(_URL, headers=_H, json={"pedido_bling": "000"})).status_code == 404
    muito = await client.post(_URL, headers=_H, json={**corpo, "limite": 13})
    assert muito.status_code == 422
