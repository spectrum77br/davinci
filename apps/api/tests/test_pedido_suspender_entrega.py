"""M-1035 (17/12/2026): o botão "Suspender entrega" (Melhor Envio) no painel "Envio do pedido" da
Pedidos (`POST /api/pedidos-venda/{numero}/suspender-entrega`) e a linha Suspensão do painel
(`GET /api/pedidos-venda/{numero}/logistica`, bloco "suspensao"). A regra é a da Logística, que
fica: `logistica_robo.pode_suspender` e `logistica_suspensao_me.suspender`. Nada sai daqui: o
Melhor Envio é de mentira (o mesmo dublê de test_logistica_suspensao_me.py).
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import select

from app.models import Logistica, LogisticaRoboComando, User, UserRole, UserStatus
from app.routers import pedido_logistica
from app.services import erp_acesso
from app.services import melhor_envio as me

RASTREIO = "AE310579636BR"
ENVIO_ID = "b44d156e-6d19-49ad-9706-e47a2685fd24"
NUM = "309777"
ROTA = f"/api/pedidos-venda/{NUM}"


def _fake_me(monkeypatch, *, token="tok", http=200, resposta=None):  # noqa: S107 — token de teste
    pedidos: list[dict] = []

    async def _token(session):
        return token, {}

    async def _envios(tok, *, page=1, q=None, extra=None):
        dados = [{"id": ENVIO_ID, "tracking": RASTREIO, "status": "posted", "tickets": []}]
        return 200, {"data": [e for e in dados if e.get("tracking") == q]}

    async def _suspender(tok, envio_id, *, motivo, descricao=""):
        pedidos.append({"envio": envio_id, "motivo": motivo})
        corpo = resposta if resposta is not None else {"suspended_at": "2026-12-17 11:30:00"}
        return http, corpo

    monkeypatch.setattr(me, "token_do_painel", _token)
    monkeypatch.setattr(me, "ler_envios", _envios)
    monkeypatch.setattr(me, "suspender_envio", _suspender)
    return pedidos


async def _pessoa(db, *, role=UserRole.USER, permissions=None, sales_teams=None, nome=None):
    email = f"u-{uuid.uuid4().hex[:8]}@davinci-test.com"
    u = User(
        open_id=f"email:{email}",
        email=email,
        name=nome or f"Pessoa {email[2:10]}",
        role=role,
        status=UserStatus.ACTIVE,
        permissions=permissions or {},
        sales_teams=sales_teams or [],
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


@pytest.fixture
async def harry(db, auth_as, monkeypatch):
    """Administrador liberado no ERP: abre o painel e tem a Logística "editar"."""
    u = await _pessoa(db, role=UserRole.ADMIN, nome="Harry")
    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({u.email}))
    auth_as(u)
    pedido_logistica.esquecer_urgentes()
    return u


async def _linha(db, **kw) -> Logistica:
    base = {
        "data": date(2026, 12, 15),
        "pedido_bling": NUM,
        "pedido_marketplace": "702-1550178-4351412",
        "plataforma": "Amazon",
        "conta": "kia",
        "amazon_canal": "proprio",
        "rastreio": RASTREIO,
    }
    base.update(kw)
    row = Logistica(**base)
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return row


async def test_painel_traz_a_suspensao_e_o_botao(client, db, harry, monkeypatch):
    await _linha(db)
    c = (await client.get(f"{ROTA}/logistica")).json()["caso"]
    assert c["suspensao"] == {"status": None, "em": None, "por": None, "motivo": None, "pode": True}
    # Entregue não suspende: a linha fica sem o botão.
    await db.execute(
        Logistica.__table__.update()
        .where(Logistica.pedido_bling == NUM)
        .values(entregue_em=datetime(2026, 12, 16, 15, 0, tzinfo=UTC))
    )
    await db.commit()
    c = (await client.get(f"{ROTA}/logistica")).json()["caso"]
    assert c["suspensao"]["pode"] is False


async def test_suspende_pela_api_e_o_painel_mostra_solicitada(client, db, harry, monkeypatch):
    pedidos = _fake_me(monkeypatch)
    await _linha(db)
    r = await client.post(f"{ROTA}/suspender-entrega")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["numero"] == NUM
    s = d["caso"]["suspensao"]
    assert (s["status"], s["por"], s["motivo"], s["pode"]) == ("solicitada", "Harry", None, False)
    assert s["em"] and len(s["em"]) == 16  # dd/mm/aaaa hh:mm
    assert pedidos == [{"envio": ENVIO_ID, "motivo": "customer_withdrew_purchase"}]
    assert (await db.execute(select(LogisticaRoboComando))).scalars().all() == []
    row = (await db.execute(select(Logistica).where(Logistica.pedido_bling == NUM))).scalar_one()
    detalhe = json.loads(row.suspensao_detalhe)
    assert detalhe["via"] == "api" and detalhe["por"] == "Harry"
    # Já pedida: 422, e o Melhor Envio não é chamado de novo.
    r = await client.post(f"{ROTA}/suspender-entrega")
    assert r.status_code == 422 and r.json()["detail"]["code"] == "logistica_suspensao_ja_pedida"
    assert len(pedidos) == 1
    # O GET mostra o mesmo.
    c = (await client.get(f"{ROTA}/logistica")).json()["caso"]
    assert c["suspensao"]["status"] == "solicitada" and c["suspensao"]["por"] == "Harry"


async def test_recusa_do_melhor_envio_fica_falhou_com_o_motivo_e_pode_tentar_de_novo(
    client, db, harry, monkeypatch
):
    _fake_me(monkeypatch, http=422, resposta={"message": "Envio já entregue."})
    await _linha(db)
    r = await client.post(f"{ROTA}/suspender-entrega")
    assert r.status_code == 200, r.text
    s = r.json()["caso"]["suspensao"]
    assert s["status"] == "falhou" and "Envio já entregue." in s["motivo"]
    assert s["pode"] is True  # "Tentar de novo"


async def test_falhou_sem_reason_mostra_o_texto_gravado(client, db, harry, monkeypatch):
    """Revisão: o robô pode gravar o resultado sem "reason" nem "detail"; o motivo é o texto
    gravado, como a Logística mostrava."""
    await _linha(db, suspensao_status="falhou", suspensao_detalhe='{"via": "robo", "erro": "tela"}')
    s = (await client.get(f"{ROTA}/logistica")).json()["caso"]["suspensao"]
    assert s["status"] == "falhou" and s["motivo"] == '{"via": "robo", "erro": "tela"}'
    assert s["pode"] is True


async def test_sem_token_vai_para_o_robo(client, db, harry, monkeypatch):
    pedidos = _fake_me(monkeypatch, token=None)
    await _linha(db)
    r = await client.post(f"{ROTA}/suspender-entrega")
    assert r.status_code == 200, r.text
    s = r.json()["caso"]["suspensao"]
    assert (s["status"], s["pode"], s["motivo"]) == ("pendente", False, None)
    assert pedidos == []
    [cmd] = (await db.execute(select(LogisticaRoboComando))).scalars().all()
    assert cmd.payload["rastreio"] == RASTREIO


@pytest.mark.parametrize(
    ("campos", "code"),
    [
        ({"amazon_canal": "dba"}, "logistica_nao_envio_proprio"),
        ({"entregue_em": datetime(2026, 12, 16, 15, 0, tzinfo=UTC)}, "logistica_ja_entregue"),
        ({"suspensao_status": "pendente"}, "logistica_suspensao_ja_pedida"),
        ({"rastreio": "MLB123"}, "logistica_sem_rastreio_correios"),
    ],
)
async def test_a_regra_da_logistica_vale_aqui(client, db, harry, monkeypatch, campos, code):
    pedidos = _fake_me(monkeypatch)
    await _linha(db, **campos)
    r = await client.post(f"{ROTA}/suspender-entrega")
    assert r.status_code == 422 and r.json()["detail"]["code"] == code
    assert pedidos == []


async def test_sem_caso_e_numero_torto(client, db, harry, monkeypatch):
    _fake_me(monkeypatch)
    assert (await client.post(f"{ROTA}/suspender-entrega")).status_code == 404
    r = await client.post("/api/pedidos-venda/30a9/suspender-entrega")
    assert r.status_code in (404, 422)


async def test_sem_logistica_editar_e_403_e_nada_e_pedido(client, db, auth_as, monkeypatch):
    pedidos = _fake_me(monkeypatch)
    await _linha(db)
    for permissoes in ({}, {"logistica": {"view": True}}):
        auth_as(await _pessoa(db, permissions=permissoes))
        r = await client.post(f"{ROTA}/suspender-entrega")
        assert r.status_code == 403, r.text
    assert pedidos == []


async def test_cerca_da_equipe(client, db, auth_as, monkeypatch):
    """Quem não é administrador só suspende nas lojas da própria equipe: o caso de outra é 404."""
    pedidos = _fake_me(monkeypatch)
    await _linha(db)
    edita = {"logistica": {"view": True, "edit": True}}
    auth_as(await _pessoa(db, permissions=edita, sales_teams=[987]))  # equipe sem a conta kia
    r = await client.post(f"{ROTA}/suspender-entrega")
    assert r.status_code == 404, r.text
    assert pedidos == []
    # Sem equipe (vê tudo, como na Logística) e com a Logística "editar": suspende.
    auth_as(await _pessoa(db, permissions=edita))
    r = await client.post(f"{ROTA}/suspender-entrega")
    assert r.status_code == 200, r.text
    assert r.json()["caso"]["suspensao"]["status"] == "solicitada"
    assert len(pedidos) == 1
