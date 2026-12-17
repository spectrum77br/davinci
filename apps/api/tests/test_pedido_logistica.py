"""01/12/2026 — Pedidos 2: o status na plataforma, o envio e a localização de cada pedido, lidos
da Logística (`routers/pedido_logistica.py`). A Logística não muda: os casos destes testes são
criados pela rota dela e lidos pelas rotas novas. Nada sai daqui (só banco).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import update

from app.models import BlingOrder, Chamado, Logistica, NfImpressao, StoreInfo, UserRole
from app.routers import pedido_logistica
from app.services import envio_modo, erp_acesso, flex_config, pedidos_consulta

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
    pedido_logistica.esquecer_urgentes()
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
        "envios": {},
        "pedidos": {},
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


# ── Os atalhos "Urgentes" ────────────────────────────────────────────────────────────────────


def _pela_tela_da_logistica(linhas: list[dict], agora: datetime) -> dict[str, set[str]]:
    """Os grupos pelos critérios da tela da Logística (`noCartao` e `escondido` do
    logistica.vue), sobre o que a rota DELA devolve: é o que a rota nova tem de repetir."""

    def aberto(c):
        aba = c["chamado_aba"]
        return (not aba["resolvido"]) if aba else bool((c["chamado"] or "").strip())

    def problemas(c):
        return (c["status_bling"] or "").strip().lower() == "problemas"

    def sem_chamado(c):
        return problemas(c) and not aberto(c)

    def escondido(c):
        return c["acao_resolvido"] and not c["acao_monitorar"] and not sem_chamado(c)

    def parado(c):
        r = (c["rastreio"] or "").strip().upper()
        if not (len(r) >= 4 and r.endswith("BR")) or c["entregue_em"] or not c["localizacao_at"]:
            return False
        lido = datetime.fromisoformat(c["localizacao_at"].replace("Z", "+00:00"))
        return agora - lido > timedelta(days=3)

    regras = {
        "problemas_sem_chamado": sem_chamado,
        "problemas": problemas,
        "sem_regra": lambda c: (
            bool(c["status_plataforma"]) and not c["acao_match"] and not c["acao_resolvido"]
        ),
        "divergencia": lambda c: bool(c["divergencia"]) and not escondido(c),
        "correios_parado": lambda c: parado(c) and not escondido(c),
        "monitorar": lambda c: c["acao_monitorar"],
    }
    return {
        chave: {c["pedido_bling"] or c["pedido_marketplace"] for c in linhas if regra(c)}
        for chave, regra in regras.items()
    }


async def test_os_urgentes_sao_os_mesmos_dos_cartoes_da_logistica(client, db, harry):
    velho = datetime.now(UTC) - timedelta(days=10)
    # Problemas, TikTok, com a regra que pede monitorar: um sem chamado, um com chamado aberto.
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
    await _caso(client, "311431", pedido_marketplace="TT-1")
    await _caso(client, "311432", pedido_marketplace="TT-2", chamado="498025957")
    # O mesmo pedido da plataforma em dois números do sistema: dois números, um pedido.
    await _caso(client, "311433", pedido_marketplace="TT-1")
    # Amazon sem regra nenhuma (combinação nova), com divergência e Correios parado há 10 dias.
    amazon = {"plataforma": "Amazon", "conta": "kfa", "meli_status": {"order_status": "Shipped"}}
    sem_regra = await _caso(
        client,
        "311440",
        pedido_marketplace="AMZ-1",
        status_bling="Em andamento",
        rastreio="AA123456789BR",
        **amazon,
    )
    # Shopee com regra sem ação (chave conhecida: a Logística esconde), mesmo com divergência e
    # Correios parado; e um caso só com o número da plataforma.
    shopee = {"plataforma": "Shopee", "conta": "vortan", "meli_status": {"order_status": "SHIPPED"}}
    escondido = await _caso(
        client,
        "311450",
        pedido_marketplace="SP-1",
        status_bling="Em andamento",
        rastreio="BB123456789BR",
        **shopee,
    )
    r = await client.post(
        "/api/logistica/status",
        json={
            "plataforma": "Shopee",
            "status_plataforma": escondido["status_plataforma"],
            "status_atual": "Em andamento",
        },
    )
    assert r.status_code == 201, r.text
    so_plataforma = await _caso(
        client, None, pedido_marketplace="AMZ-2", status_bling="Em andamento", **amazon
    )
    for caso in (sem_regra, escondido):
        await db.execute(
            update(Logistica)
            .where(Logistica.id == caso["id"])
            .values(divergencia="Plataforma diz enviado e o rastreio não", localizacao_at=velho)
        )
    await db.commit()

    r = await client.get("/api/pedidos-venda/logistica/urgentes")

    assert r.status_code == 200, r.text
    corpo = r.json()
    grupos = {g["chave"]: g for g in corpo["grupos"]}
    assert [g["chave"] for g in corpo["grupos"]] == [
        "problemas_sem_chamado",
        "problemas",
        "sem_regra",
        "divergencia",
        "correios_parado",
        "monitorar",
    ]
    assert grupos["problemas_sem_chamado"]["grave"] is True
    assert all(g["nome"] and g["dica"] and "Bling" not in g["dica"] for g in corpo["grupos"])
    # O que a tela da Logística mostraria com as linhas da rota dela.
    linhas = (await client.get("/api/logistica")).json()
    assert len(linhas) == 6 and so_plataforma["pedido_bling"] is None
    esperado = _pela_tela_da_logistica(linhas, datetime.now(UTC))
    assert {chave: set(g["numeros"]) for chave, g in grupos.items()} == esperado
    # E por extenso, para o teste não passar com as duas contas erradas do mesmo jeito.
    assert grupos["problemas"]["numeros"] == ["311431", "311432", "311433"]
    assert grupos["problemas"]["pedidos"] == 2, "TT-1 tem dois números do sistema"
    assert grupos["problemas_sem_chamado"]["numeros"] == ["311431", "311433"]
    assert grupos["monitorar"]["numeros"] == ["311431", "311432", "311433"]
    assert grupos["sem_regra"]["numeros"] == ["311440", "AMZ-2"]
    assert grupos["divergencia"]["numeros"] == ["311440"], "o escondido (311450) fica de fora"
    assert grupos["correios_parado"]["numeros"] == ["311440"]
    assert "311450" not in r.text
    # Nada do comprador nem do caso além dos números.
    # (02/12/2026: mais os números dos pedidos Flex, para o filtro "Envio"; aqui não há nenhum.)
    assert set(corpo) == {"grupos", "flex", "envio", "lido_em"}
    assert corpo["flex"] == {"pedidos": 0, "numeros": []}
    # Sem pedido nenhum, o filtro "Envio" já traz as quatro opções (Coleta e Full só com pedido).
    assert [(o["chave"], o.get("numeros"), o.get("resto")) for o in corpo["envio"]["opcoes"]] == [
        ("flex", [], None),
        ("agencia", None, True),
        ("proprio", [], None),
        ("correios", [], None),
    ]
    assert corpo["envio"]["fora"] == []
    assert set(corpo["grupos"][0]) == {"chave", "nome", "dica", "grave", "pedidos", "numeros"}


async def test_os_urgentes_ficam_guardados_por_um_minuto_e_so_para_quem_ve_o_pedidos_2(
    client, db, harry, make_user, auth_as, monkeypatch
):
    vazio = (await client.get("/api/pedidos-venda/logistica/urgentes")).json()
    assert [g["pedidos"] for g in vazio["grupos"]] == [0, 0, 0, 0, 0, 0]
    assert all(g["numeros"] == [] for g in vazio["grupos"])
    await _caso(client, "311431")
    # Dentro do minuto: a conta guardada (todos os casos não são relidos a cada pedido da tela).
    assert (await client.get("/api/pedidos-venda/logistica/urgentes")).json() == vazio
    monkeypatch.setattr(pedido_logistica, "URGENTES_TTL", 0.0)
    agora = (await client.get("/api/pedidos-venda/logistica/urgentes")).json()
    assert {g["chave"]: g["numeros"] for g in agora["grupos"]}["problemas"] == ["311431"]
    auth_as(await make_user(role=UserRole.ADMIN, email="outro@davinci-test.com"))
    r = await client.get("/api/pedidos-venda/logistica/urgentes")
    assert r.status_code == 403 and r.json()["detail"] == {"code": "erp_sem_acesso"}


# ─── 15/12/2026 (M-910): o status de TODOS os pedidos, para o Filtrar da coluna ─────────────

URGENTES = "/api/pedidos-venda/logistica/urgentes"
AMAZON = {"plataforma": "Amazon", "conta": "kfa", "meli_status": {"order_status": "Shipped"}}


async def _muda(db, caso, **valores):
    await db.execute(update(Logistica).where(Logistica.id == caso["id"]).values(**valores))


async def test_o_status_de_todos_os_pedidos_e_o_mesmo_da_celula(client, db, harry):
    await _caso(client, "311432", **AMAZON)
    await _caso(client, "311431")
    await _caso(client, "311430")
    # Dois casos no mesmo pedido, o mais velho gravado DEPOIS: vale o texto do mais novo.
    novo = await _caso(client, "311433", **AMAZON)
    velho = await _caso(client, "311433")
    await _muda(db, novo, created_at=datetime(2026, 12, 2, tzinfo=UTC))
    await _muda(db, velho, created_at=datetime(2026, 11, 1, tzinfo=UTC))
    # O mais novo sem status: a célula mostra o da conta, e não o do caso velho.
    velho = await _caso(client, "311434")
    await _muda(db, velho, created_at=datetime(2026, 11, 1, tzinfo=UTC))
    await _caso(client, "311434", meli_status={})
    # Sem status nenhum; só com o número da plataforma; com um número que não é do sistema.
    await _caso(client, "311435", meli_status={})
    await _caso(client, None, pedido_marketplace="SO-PLATAFORMA")
    torto = await _caso(client, "311436")
    await _muda(db, torto, pedido_bling="S/N 311436")
    await db.commit()

    r = await client.get(URGENTES, params={"status": 1})

    assert r.status_code == 200, r.text
    status = r.json()["status"]
    celulas = (
        await client.post(
            "/api/pedidos-venda/logistica",
            json={"numeros": [str(n) for n in range(311430, 311437)]},
        )
    ).json()["pedidos"]
    assert celulas["311434"]["status"] == celulas["311435"]["status"] == ""
    da_amazon = celulas["311432"]["status"]
    assert da_amazon and da_amazon != "Reembolso solicitado"
    assert status == {
        "Reembolso solicitado": ["311430", "311431"],
        da_amazon: ["311432", "311433"],
    }
    # A régua inteira: cada número com o texto da célula dele, e nenhuma célula com texto de fora.
    assert {n: texto for texto, numeros in status.items() for n in numeros} == {
        n: c["status"] for n, c in celulas.items() if c["status"]
    }


async def test_sem_o_pedido_do_status_a_resposta_dos_urgentes_e_a_de_antes(client, db, harry):
    await _caso(client, "311431")
    sem = (await client.get(URGENTES)).json()
    assert set(sem) == {"grupos", "flex", "envio", "lido_em"}
    assert (await client.get(URGENTES, params={"status": 0})).json() == sem
    # A mesma conta guardada serve aos dois: ligar o filtro não relê todos os casos.
    await _caso(client, "311432", **AMAZON)
    com = (await client.get(URGENTES, params={"status": 1})).json()
    assert com.pop("status") == {"Reembolso solicitado": ["311431"]}
    assert com == sem
    assert (await client.get(URGENTES)).json() == sem


async def test_o_status_de_todos_respeita_a_coluna_fechada_e_nao_vai_a_quem_so_consulta(
    client, db, harry, make_user, auth_as, monkeypatch
):
    await _caso(client, "311431")
    consulta = {"erp_pedidos": {"view": True}, "controle_estoque_pedidos_todas_tags": True}
    # Quem lê todos os pedidos só para consultar: sem e com o Controle de Estoque. 16/12/2026:
    # recebe o Monitorar (os grupos, na cerca dele), mas nunca o Status de todos nem o Flex.
    # 17/12/2026 (Eduardo: "não pode ter uma trava"): e o Envio da barra, com ou sem o Controle de
    # Estoque (só a coluna do grupo decide: test_pedidos_estoque_migracao).
    for permissoes in ({**consulta, "controle_estoque": {"view": True}}, consulta):
        pessoa = await make_user(permissions=permissoes)
        assert erp_acesso.ve_pedidos(pessoa)
        auth_as(pessoa)
        r = await client.get(URGENTES, params={"status": 1})
        assert r.status_code == 200, r.text
        assert set(r.json()) == {"grupos", "envio", "lido_em"}

    # Com o Pedidos inteiro, a coluna que o grupo fecha não vem nem quando a tela pede.
    monkeypatch.setattr(erp_acesso, "liberado", lambda _user: True)
    assert "status" in (await client.get(URGENTES, params={"status": 1})).json()
    pessoa.colunas_grupo = {"pedidos": {"ocultas": ["status"], "sem_layout": False}}
    await db.commit()
    fechada = (await client.get(URGENTES, params={"status": 1})).json()
    assert "status" not in fechada and fechada["grupos"]
    assert fechada == (await client.get(URGENTES)).json()


async def test_os_casos_do_status_de_quem_consulta_sao_os_da_conta_guardada(client, db, harry):
    """17/12/2026 (Eduardo: "se marcar que e para ver e para ver"): o Filtrar do Status na
    plataforma de quem consulta usa os casos daqui, postos pelo servidor na rota da lista dela
    (services/pedidos_consulta.lista): a mesma conta guardada do ?status=1, sem reler todos os
    casos a cada pedido da tela."""
    await _caso(client, "311431")
    await _caso(client, "311432", **AMAZON)
    com = (await client.get(URGENTES, params={"status": 1})).json()["status"]
    assert len(com) == 2 and com["Reembolso solicitado"] == ["311431"]
    guardada = await pedido_logistica.urgentes_guardados(db)
    assert guardada is await pedido_logistica.urgentes_guardados(db)
    assert guardada["status"] == com
    assert await pedidos_consulta._status_dos_casos(db, harry) == com
    # Dentro do minuto, a conta guardada; esquecida, o caso novo entra.
    await _caso(client, "311433")
    assert await pedidos_consulta._status_dos_casos(db, harry) == com
    pedido_logistica.esquecer_urgentes()
    assert (await pedidos_consulta._status_dos_casos(db, harry))["Reembolso solicitado"] == [
        "311431",
        "311433",
    ]


# ─── 02/12/2026: a coluna "Envio" (Flex, Agência, Correios, Envio próprio) e o filtro Flex ───


def test_o_modo_de_envio_que_cada_plataforma_diz():
    m = envio_modo.modo_da_plataforma
    ml, shopee = "Mercado Livre", "Shopee"
    assert m(ml, envio_tipo="self_service", envio_flex=True) == ("flex", "self_service")
    assert m(ml, envio_tipo="xd_drop_off", envio_flex=False) == ("agencia", "xd_drop_off")
    assert m(ml, envio_tipo="drop_off", envio_flex=False) == ("correios", "drop_off")
    # Os que a operação não usa hoje são ditos como são, não forçados num dos quatro.
    assert m(ml, envio_tipo="cross_docking", envio_flex=False) == ("coleta", "cross_docking")
    assert m(ml, envio_tipo="fulfillment", envio_flex=False) == ("full", "fulfillment")
    # "Não sei" nunca vira um modo.
    assert m(ml) == (None, None)
    assert m(ml, envio_tipo="tipo_que_nao_existia", envio_flex=False) == (None, None)
    flex = "90022 · Entrega Direta"
    assert m(shopee, envio_tipo=flex, envio_flex=True) == ("flex", flex)
    assert m(shopee, envio_tipo="91003 · Shopee Xpress", envio_flex=False)[0] == "agencia"
    assert m(shopee, envio_tipo="90024 · Retirada pelo Comprador", envio_flex=False)[0] == "agencia"
    assert m(shopee, envio_tipo="91006 · Expresso Aéreo", envio_flex=False)[0] == "agencia"
    assert m(shopee, envio_tipo="90006 · Correios", envio_flex=False) == (
        "correios",
        "90006 · Correios",
    )
    assert m(shopee) == (None, None)
    assert m("Amazon", amazon_canal="proprio", servico_envio="SEDEX") == ("proprio", "SEDEX")
    assert m("Amazon", amazon_canal="dba", servico_envio="Logistica Amazon Dba") == (
        "agencia",
        "Logistica Amazon Dba",
    )
    # Sem o canal gravado, o que a assinatura da Amazon já diz.
    assert m("Amazon", meli_status={"easyship_status": "PendingPickUp"}) == ("agencia", None)
    assert m("Amazon", meli_status={"fulfillment_channel": "MFN"}) == ("proprio", None)
    assert m("Amazon") == (None, None)
    assert m("TikTok", envio_tipo="qualquer") == (None, None)
    assert envio_modo.modo_do_cadastro(" Agencia ") == "agencia"
    assert envio_modo.modo_do_cadastro("proprio") == "proprio"
    assert (
        envio_modo.modo_do_cadastro("outro") is None and envio_modo.modo_do_cadastro(None) is None
    )
    assert set(envio_modo.ROTULOS) >= envio_modo.DO_CADASTRO | {"flex"}


async def _pedidos_de_cada_envio(client, db, harry):
    """Um pedido por modo que a plataforma diz, um que só o cadastro diz (com e sem caso) e um
    que ninguém diz."""
    await _caso(client, "311431", plataforma="Mercado Livre", pedido_marketplace="ML-1")
    await _caso(client, "311432", plataforma="Mercado Livre", pedido_marketplace="ML-2")
    await _caso(client, "311433", plataforma="Shopee", pedido_marketplace="SH-1")
    await _caso(client, "311434", plataforma="Amazon", pedido_marketplace="AM-1")
    await _caso(client, "311435", pedido_marketplace="TT-1")  # TikTok: a plataforma não diz
    for numero, campos in {
        "311431": {"envio_tipo": "self_service", "envio_flex": True},
        "311432": {"envio_tipo": "xd_drop_off", "envio_flex": False},
        "311433": {"envio_tipo": "90006 · Correios", "envio_flex": False},
        "311434": {"amazon_canal": "proprio", "servico_envio": "SEDEX"},
    }.items():
        await db.execute(update(Logistica).where(Logistica.pedido_bling == numero).values(**campos))
    correios = NfImpressao(tipo="correios", usa_etiqueta=True, usa_nota=True)
    agencia = NfImpressao(tipo="agencia", usa_etiqueta=True, usa_declaracao=True)
    db.add_all([correios, agencia])
    await db.flush()
    db.add_all(
        [
            # A mesma loja arquivada com outra Impressão: vale a conta ativa.
            StoreInfo(
                user_id=harry.id,
                platform="tiktok",
                account_name="mini velha",
                bling_store_id="204",
                nf_impressao_id=agencia.id,
                archived_at=datetime.now(UTC),
            ),
            StoreInfo(
                user_id=harry.id,
                platform="tiktok",
                account_name="mini",
                bling_store_id="204",
                nf_impressao_id=correios.id,
            ),
            StoreInfo(user_id=harry.id, platform="temu", account_name="sem", bling_store_id="205"),
            BlingOrder(bling_id=1, numero="311435", item_codigo="a", item_index=0, loja="204"),
            BlingOrder(bling_id=1, numero="311435", item_codigo="b", item_index=1, loja="204"),
            BlingOrder(bling_id=2, numero="311436", item_codigo="a", item_index=0, loja="204"),
            BlingOrder(bling_id=3, numero="311437", item_codigo="a", item_index=0, loja="205"),
        ]
    )
    await db.commit()
    return ["311431", "311432", "311433", "311434", "311435", "311436", "311437", "311438"]


async def test_a_coluna_envio_diz_o_modo_da_plataforma_ou_o_do_cadastro(
    client, db, harry, monkeypatch
):
    numeros = await _pedidos_de_cada_envio(client, db, harry)

    r = await client.post("/api/pedidos-venda/logistica", json={"numeros": numeros})

    assert r.status_code == 200, r.text
    da_plataforma = {
        "311431": ("flex", "Flex", "self_service"),
        "311432": ("agencia", "Agência", "xd_drop_off"),
        "311433": ("correios", "Correios", "90006 · Correios"),
        "311434": ("proprio", "Envio próprio", "SEDEX"),
    }
    esperado = {
        n: {"modo": modo, "nome": nome, "detalhe": detalhe, "fonte": "plataforma"}
        for n, (modo, nome, detalhe) in da_plataforma.items()
    }
    # TikTok não diz: a Impressão da conta ATIVA do pedido, com caso (311435) ou sem (311436).
    do_cadastro = {"modo": "correios", "nome": "Correios", "detalhe": None, "fonte": "cadastro"}
    esperado |= {"311435": do_cadastro, "311436": do_cadastro}
    # Conta sem Impressão (311437) e pedido que não existe (311438): sem modo, nada inventado.
    assert r.json()["envios"] == esperado
    # A coluna Status segue como era: só os pedidos com caso.
    assert set(r.json()["pedidos"]) == {"311431", "311432", "311433", "311434", "311435"}

    # O filtro "Envio › Flex": os pedidos Flex, os mesmos da lista "Pedidos Flex".
    urgentes = (await client.get("/api/pedidos-venda/logistica/urgentes")).json()
    assert urgentes["flex"] == {"pedidos": 1, "numeros": ["311431"]}
    # O filtro "Envio" inteiro: os números de cada modo que a PLATAFORMA disse; a Agência é o
    # resto (sem números: a tela pede "todos menos os dos outros").
    assert [(o["chave"], o["nome"], o.get("numeros")) for o in urgentes["envio"]["opcoes"]] == [
        ("flex", "Flex", ["311431"]),
        ("agencia", "Agência", None),
        ("proprio", "Envio próprio", ["311434"]),
        ("correios", "Correios", ["311433"]),
    ]
    assert urgentes["envio"]["opcoes"][1]["resto"] is True and urgentes["envio"]["fora"] == []
    assert all(o["dica"] for o in urgentes["envio"]["opcoes"])

    # Quem não vê o Flex não recebe "Flex" (nem na coluna nem no filtro); o resto continua.
    monkeypatch.setattr(flex_config, "pode_ver", lambda _user: False)
    sem = (await client.post("/api/pedidos-venda/logistica", json={"numeros": numeros})).json()
    assert "311431" not in sem["envios"] and sem["envios"]["311432"]["modo"] == "agencia"
    urgentes = (await client.get("/api/pedidos-venda/logistica/urgentes")).json()
    assert "flex" not in urgentes and urgentes["grupos"]
    # No filtro, o Flex deixa de ser opção e os números dele vão em `fora` (fora da Agência).
    assert [o["chave"] for o in urgentes["envio"]["opcoes"]] == ["agencia", "proprio", "correios"]
    assert urgentes["envio"]["fora"] == ["311431"]
