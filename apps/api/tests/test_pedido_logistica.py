"""01/12/2026 — Pedidos 2: o status na plataforma, o envio e a localização de cada pedido, lidos
da Logística (`routers/pedido_logistica.py`). A Logística não muda: os casos destes testes são
criados pela rota dela e lidos pelas rotas novas. Nada sai daqui (só banco).
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import update

from app.models import Chamado, Logistica, UserRole
from app.services import erp_acesso

TIKTOK = {
    "return_type": "REFUND",
    "order_status": "DELIVERED",
    "return_status": "RETURN_OR_REFUND_REQUEST_PENDING",
}


@pytest.fixture
async def harry(db, make_user, auth_as, monkeypatch):
    """Administrador liberado no ERP: vê o Pedidos 2 e cria os casos pela Logística."""
    u = await make_user(role=UserRole.ADMIN, email="harry@davinci-test.com")
    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({u.email}))
    auth_as(u)
    return u


async def _caso(client, pedido, **campos):
    corpo = {
        "data": "2026-11-28",
        "pedido_bling": pedido,
        "pedido_marketplace": "586055935181358579",
        "plataforma": "TikTok",
        "conta": "mini",
        "meli_status": TIKTOK,
        "status_bling": "Problemas",
        **campos,
    }
    r = await client.post("/api/logistica", json=corpo)
    assert r.status_code == 201, r.text
    return r.json()


async def test_a_coluna_recebe_o_status_de_cada_pedido_da_pagina(client, db, harry):
    await _caso(client, "311431", localizacao="RECIFE/PE — Objeto em transferência")
    await _caso(client, "311432", plataforma="Amazon", meli_status={"order_status": "Shipped"})

    r = await client.post(
        "/api/pedidos-venda/logistica",
        json={"numeros": ["311431", " 311432 ", "999999", "31a431", "311431"]},
    )

    assert r.status_code == 200, r.text
    pedidos = r.json()["pedidos"]
    assert set(pedidos) == {"311431", "311432"}, "só os que têm caso; número torto é ignorado"
    assert pedidos["311431"] == {
        "status": "Reembolso solicitado",
        "localizacao": "RECIFE/PE — Objeto em transferência",
    }
    assert pedidos["311432"]["status"] and pedidos["311432"]["localizacao"] is None
    # Vazio e limite.
    assert (await client.post("/api/pedidos-venda/logistica", json={"numeros": []})).json() == {
        "pedidos": {}
    }
    muitos = [str(n) for n in range(201)]
    assert (
        await client.post("/api/pedidos-venda/logistica", json={"numeros": muitos})
    ).status_code == 422


async def test_o_painel_recebe_o_que_o_raio_x_mostra_sem_dados_do_comprador(client, db, harry):
    r = await client.post(
        "/api/logistica/status",
        json={
            "plataforma": "TikTok",
            "status_plataforma": "Reembolso solicitado",
            "status_atual": "Problemas",
            "monitoramento": True,
        },
    )
    assert r.status_code == 201, r.text
    caso = await _caso(
        client,
        "311431",
        rastreio="AP709438036BR",
        localizacao="RECIFE/RECIFE, PE — Objeto apreendido",
        chamado="498025957",
    )
    await db.execute(
        update(Logistica)
        .where(Logistica.id == caso["id"])
        .values(
            cliente_nome="FULANO DE TAL",
            cliente_email="fulano@exemplo.com",
            localizacao_at=datetime(2026, 11, 27, 15, 2, tzinfo=UTC),
            rastreio_lido_em=datetime(2026, 12, 1, 11, 30, tzinfo=UTC),
            status_lido_em=datetime(2026, 12, 1, 12, 5, tzinfo=UTC),
            status_datas={
                "order_status": {"em": "2026-11-12T13:45:00+00:00", "fonte": "plataforma"},
                "return_status": {"em": "2026-11-19T13:56:00+00:00", "fonte": "aprox"},
            },
        )
    )
    await db.commit()

    r = await client.get("/api/pedidos-venda/311431/logistica")

    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["numero"] == "311431"
    c = corpo["caso"]
    assert (c["plataforma"], c["conta"], c["status"]) == ("TikTok", "mini", "Reembolso solicitado")
    assert c["situacao"] == "Problemas"
    # A mesma leitura do Raio-X: hora de Brasília, do mais antigo para o mais novo.
    datadas = [linha for linha in c["status_linhas"] if linha["quando"]]
    assert [linha["quando"] for linha in datadas] == sorted(
        (linha["quando"] for linha in datadas), key=lambda q: (q[6:10], q[3:5], q[:2], q[11:])
    )
    assert {"quando": "12/11/2026 10:45", "aprox": False} == {
        k: datadas[0][k] for k in ("quando", "aprox")
    }
    assert any(linha["aprox"] and linha["quando"] == "19/11/2026 10:56" for linha in datadas)
    assert all(linha["rotulo"] and linha["valor"] for linha in c["status_linhas"])
    assert c["status_lido_em"] == "01/12/2026 09:05"
    # O envio: rastreio, onde está e quando os Correios disseram.
    assert (c["rastreio"], c["correios"]) == ("AP709438036BR", True)
    assert c["localizacao"] == "RECIFE/RECIFE, PE — Objeto apreendido"
    assert (c["localizacao_em"], c["rastreio_lido_em"]) == ("27/11/2026 12:02", "01/12/2026 08:30")
    assert c["volta"] is None and c["entregue_em"] is None
    # A regra da aba Status e o chamado.
    assert c["regra"]["casou"] is True and c["regra"]["monitorar"] is True
    assert c["chamado"]["protocolo"] == "498025957"
    # Nada do comprador.
    assert "FULANO" not in r.text and "fulano@" not in r.text
    assert not {"cliente_nome", "cliente_email", "mensagens_cliente"} & set(c)


async def test_chamado_da_aba_chamados_e_pedido_sem_caso(client, db, harry):
    await _caso(client, "291365", plataforma="Amazon", meli_status={"order_status": "Shipped"})
    db.add(
        Chamado(
            pedido_bling="291365",
            plataforma="amazon",
            conta="kfa",
            origem="devolucao",
            canal="manual",
            data=datetime(2026, 11, 20, tzinfo=UTC).date(),
        )
    )
    await db.commit()
    c = (await client.get("/api/pedidos-venda/291365/logistica")).json()["caso"]
    assert c["chamado"] == {"protocolo": None, "resolvido": False, "origem": "devolucao"}
    assert c["correios"] is False and c["rastreio"] is None
    assert c["regra"]["casou"] is False and c["regra"]["resumo"] == []
    assert c["regra"]["monitorar"] is False and isinstance(c["regra"]["resolvido"], bool)
    # Pedido que a Logística não tem (cancelado, por exemplo): sem caso, sem erro.
    r = await client.get("/api/pedidos-venda/999999/logistica")
    assert r.status_code == 200 and r.json() == {"numero": "999999", "caso": None}
    assert (await client.get("/api/pedidos-venda/31a/logistica")).status_code == 422


async def test_com_mais_de_um_caso_vale_o_mais_novo(client, db, harry):
    velho = await _caso(client, "311500", localizacao="antes")
    await _caso(client, "311500", localizacao="agora")
    await db.execute(
        update(Logistica)
        .where(Logistica.id == velho["id"])
        .values(created_at=datetime(2026, 11, 1, tzinfo=UTC))
    )
    await db.commit()
    r = await client.post("/api/pedidos-venda/logistica", json={"numeros": ["311500"]})
    assert r.json()["pedidos"]["311500"]["localizacao"] == "agora"
    c = (await client.get("/api/pedidos-venda/311500/logistica")).json()["caso"]
    assert c["localizacao"] == "agora"


async def test_quem_nao_ve_o_pedidos_2_nao_le(client, db, harry, make_user, auth_as):
    await _caso(client, "311431")
    auth_as(await make_user(role=UserRole.ADMIN, email="outro@davinci-test.com"))
    r = await client.post("/api/pedidos-venda/logistica", json={"numeros": ["311431"]})
    g = await client.get("/api/pedidos-venda/311431/logistica")
    for resposta in (r, g):
        assert resposta.status_code == 403
        assert resposta.json()["detail"] == {"code": "erp_sem_acesso"}
