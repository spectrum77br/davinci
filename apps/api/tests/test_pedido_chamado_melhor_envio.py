"""M-1097 (18/12/2026): o "Abrir chamado no Melhor Envio" do painel "Envio do pedido" da Pedidos,
pelo número do pedido (`GET/POST /api/pedidos-venda/{numero}/chamado-melhor-envio` e
`GET …/chamado-melhor-envio/consulta`) e o bloco "chamado_me" do painel
(`GET /api/pedidos-venda/{numero}/logistica`). A regra é a da Logística, que fica:
`services/chamados_melhor_envio_abrir`. Nada sai daqui: o Melhor Envio é de mentira (o mesmo
desenho do dublê de test_melhor_envio_abrir.py), e cada chamada a ele fica anotada.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import select

from app.models import (
    BlingOrder,
    Chamado,
    ChamadoMensagem,
    Logistica,
    User,
    UserRole,
    UserStatus,
)
from app.routers import pedido_logistica
from app.services import chamados_melhor_envio as cme
from app.services import erp_acesso, gerente_rotas
from app.services import melhor_envio as me

RASTREIO = "AE144386427BR"
ENVIO_ID = "a3353e9f-08d2-4d64-b238-8d1b4cded00a"
NUM = "308773"
ROTA = f"/api/pedidos-venda/{NUM}/chamado-melhor-envio"
MOTIVOS = [
    {"id": 7, "name": "Alteração de endereço", "slug": "address_change"},
    {"id": 1, "name": "Atraso na entrega", "slug": "delayed_shipping"},
    {"id": 17, "name": "Comprovante de entrega", "slug": "delivery_receipt"},
    {"id": 8, "name": "Entrega não reconhecida", "slug": "confrontation"},
    {"id": 12, "name": "Extravio, Furto ou Roubo", "slug": "loss_theft_robbery"},
    {"id": 4, "name": "Produto avariado", "slug": "damage"},
]
DESCRICAO = "Bom dia, o cliente informa que não recebeu o produto."


def _config(status: str) -> dict:
    return {
        "order_details": [
            {"key": "shipping_company", "title": "Transportadora", "value": "Correios"},
            {"key": "remaining_deadline", "title": "Prazo restante", "value": "25 dias"},
        ],
        "configs_type": {"allows_attachments": True, "current_status": status},
        "ticket_details": {"title": "Entrega confirmada, mas não recebida", "description": "x"},
    }


@pytest.fixture
def fake_me(monkeypatch):
    """O Melhor Envio de mentira. `chamadas` = tudo o que a rota pediu a ele (nada de verdade)."""
    estado: dict = {
        "token": "tok",
        "envios": [
            {
                "id": ENVIO_ID,
                "protocol": "ORD-202611126547000",
                "status": "delivered",
                "tracking": RASTREIO,
                "tags": [{"tag": NUM, "url": "mi:reference_code"}],
                "tickets": [],
                "ticket_opening": {"allowed": True},
            }
        ],
        "config": {"confrontation": _config("confrontation_opening_allowed")},
        "abertos": [],
        "chamadas": [],
        "proximo": 2140001,
    }

    async def _token(session):
        estado["chamadas"].append("token")
        return estado["token"], {}

    async def _envios(token, *, page=1, q=None, extra=None):
        estado["chamadas"].append("envios")
        return 200, {"data": [e for e in estado["envios"] if q in (e["tracking"], e["protocol"])]}

    async def _motivos(token, categoria):
        estado["chamadas"].append("motivos")
        return 200, list(MOTIVOS)

    async def _config_me(token, tipo, envio_id):
        estado["chamadas"].append(f"consulta:{tipo}")
        return 200, estado["config"].get(tipo, {"configs_type": {"current_status": ""}})

    async def _abrir(token, *, envio_id, tipo, descricao=None, recebedor=None, anexos=None):
        estado["chamadas"].append(f"abrir:{tipo}")
        estado["abertos"].append(
            {"tipo": tipo, "descricao": descricao, "recebedor": recebedor, "anexos": anexos or []}
        )
        return 201, {"ticket": {"number": estado["proximo"], "status": "Novo"}}

    async def _ticket(token, numero):
        estado["chamadas"].append("ticket")
        return 200, {"number": int(numero), "status": "Novo", "interactions": {"comments": []}}

    monkeypatch.setattr(me, "token_do_painel", _token)
    monkeypatch.setattr(me, "ler_envios", _envios)
    monkeypatch.setattr(me, "ler_motivos_atendimento", _motivos)
    monkeypatch.setattr(me, "ler_config_atendimento", _config_me)
    monkeypatch.setattr(me, "abrir_atendimento", _abrir)
    monkeypatch.setattr(me, "ler_atendimento", _ticket)
    return estado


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
    """Administrador liberado no ERP: o Pedidos inteiro e a Logística "editar"."""
    u = await _pessoa(db, role=UserRole.ADMIN, nome="Harry")
    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({u.email}))
    auth_as(u)
    pedido_logistica.esquecer_urgentes()
    return u


async def _linha(db, **kw) -> Logistica:
    base = {
        "data": date(2026, 12, 15),
        "pedido_bling": NUM,
        "pedido_marketplace": "701-3959618-7955435",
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


async def _painel(client, numero=NUM) -> dict:
    r = await client.get(f"/api/pedidos-venda/{numero}/logistica")
    assert r.status_code == 200, r.text
    return r.json()["caso"]


async def _abrir(client, numero=NUM, **data):
    return await client.post(
        f"/api/pedidos-venda/{numero}/chamado-melhor-envio",
        data=data or {"tipo": "loss_theft_robbery", "descricao": "Pacote extraviado nos Correios."},
    )


# ---------------------------------------------------------------- o bloco do painel


async def test_painel_pode_so_com_a_linha_do_melhor_envio_e_sem_chamado_nenhum(
    client, db, harry, fake_me
):
    await _linha(db)
    c = await _painel(client)
    assert c["chamado"] is None
    assert c["chamado_me"] == {"pode": True, "motivo": None}

    # Chamado de outra origem na aba Chamados (a devolução): o pedido já tem chamado.
    await _linha(db, pedido_bling="308774")
    db.add(
        Chamado(
            pedido_bling="308774",
            plataforma="amazon",
            conta="kia",
            origem="devolucao",
            canal="manual",
            data=date(2026, 12, 16),
        )
    )
    await db.commit()
    c = await _painel(client, "308774")
    assert c["chamado"]["origem"] == "devolucao"
    assert c["chamado_me"] == {"pode": False, "motivo": None}

    # Só o protocolo no caso, sem chamado na aba Chamados.
    await _linha(db, pedido_bling="308775", chamado="498025957")
    c = await _painel(client, "308775")
    assert c["chamado"] == {"protocolo": "498025957", "resolvido": None, "origem": None}
    assert c["chamado_me"] == {"pode": False, "motivo": None}

    # Sem o rastreio dos Correios e fora do Envio próprio: o motivo do serviço.
    await _linha(db, pedido_bling="308776", rastreio="MLB123")
    c = await _painel(client, "308776")
    assert c["chamado_me"] == {
        "pode": False,
        "motivo": "O pedido ainda não tem o rastreio dos Correios.",
    }
    await _linha(db, pedido_bling="308777", amazon_canal="dba")
    c = await _painel(client, "308777")
    assert c["chamado_me"]["pode"] is False
    assert c["chamado_me"]["motivo"].startswith("Só pedidos da Amazon com Envio próprio")
    # O motivo só sai quando não há chamado: com chamado, a linha do chamado já diz tudo.
    await _linha(db, pedido_bling="308778", rastreio=None, chamado="111")
    c = await _painel(client, "308778")
    assert c["chamado_me"] == {"pode": False, "motivo": None}

    # O bloco só lê o banco: o Melhor Envio não foi chamado por nenhum painel.
    assert fake_me["chamadas"] == []


# ---------------------------------------------------------------- a janela


async def test_preparar_traz_os_motivos_e_o_pedido_sem_o_comprador(client, db, harry, fake_me):
    await _linha(
        db,
        localizacao="SAO PAULO/SP — Objeto entregue ao destinatário",
        entregue_em=datetime(2026, 12, 16, 15, 0, tzinfo=UTC),
        cliente_nome="FULANO DE TAL",
        cliente_email="fulano@exemplo.com",
    )
    db.add_all(
        [
            BlingOrder(
                bling_id=1,
                numero=NUM,
                item_codigo="MALA-P",
                item_descricao="Mala de bordo",
                item_quantidade=1,
                item_index=0,
                loja="204",
            ),
            BlingOrder(
                bling_id=1,
                numero=NUM,
                item_codigo="CAPA-P",
                item_descricao="Capa da mala",
                item_quantidade=2,
                item_index=1,
                loja="204",
            ),
        ]
    )
    await db.commit()

    r = await client.get(ROTA)

    assert r.status_code == 200, r.text
    d = r.json()
    assert d["envio"]["id"] == ENVIO_ID and d["envio"]["rastreio"] == RASTREIO
    # Os motivos na ordem do Melhor Envio, com o jeito de cada um.
    assert [(m["slug"], m["como"]) for m in d["motivos"]] == [
        ("address_change", "site"),
        ("delayed_shipping", "atraso"),
        ("delivery_receipt", "comprovante"),
        ("confrontation", "acareacao"),
        ("loss_theft_robbery", "descricao"),
        ("damage", "site"),
    ]
    assert d["url_site"] == cme.URL_ATENDIMENTOS
    assert d["pedido"] == {
        "conta": "kia",
        "pedido_marketplace": "701-3959618-7955435",
        "rastreio": RASTREIO,
        "localizacao": "SAO PAULO/SP — Objeto entregue ao destinatário",
        "entregue_em": "16/12/2026 12:00",
        "produtos": [
            {"sku": "MALA-P", "nome": "Mala de bordo", "quantidade": 1},
            {"sku": "CAPA-P", "nome": "Capa da mala", "quantidade": 2},
        ],
    }
    assert "FULANO" not in r.text and "fulano@" not in r.text

    r = await client.get(f"{ROTA}/consulta?tipo=confrontation")
    assert r.status_code == 200, r.text
    assert r.json()["liberado"] is True and r.json()["titulo"]
    # O motivo sem consulta não chama o Melhor Envio.
    antes = len(fake_me["chamadas"])
    r = await client.get(f"{ROTA}/consulta?tipo=loss_theft_robbery")
    assert r.status_code == 200 and r.json()["liberado"] is True
    assert len(fake_me["chamadas"]) == antes
    # Tipo torto não passa da porta.
    assert (await client.get(f"{ROTA}/consulta?tipo=Conf-1")).status_code == 422
    assert (await client.get(f"{ROTA}/consulta")).status_code == 422


async def test_abrir_cria_o_chamado_pela_pedidos_e_o_painel_relido(client, db, harry, fake_me):
    await _linha(db)

    r = await client.post(
        ROTA,
        data={"tipo": "confrontation", "recebedor": "Não informado", "descricao": DESCRICAO},
        files=[("files", ("conversa.png", b"\x89PNG-fake", "image/png"))],
    )

    assert r.status_code == 200, r.text
    d = r.json()
    assert (d["numero"], d["chamado"]) == (NUM, "2140001")
    c = d["caso"]
    assert c["chamado"] == {"protocolo": "2140001", "resolvido": False, "origem": cme.ORIGEM}
    assert c["chamado_me"] == {"pode": False, "motivo": None}
    [aberto] = fake_me["abertos"]
    assert (aberto["tipo"], aberto["recebedor"], aberto["descricao"]) == (
        "confrontation",
        "Não informado",
        DESCRICAO,
    )
    assert [(n, t) for n, _, t in aberto["anexos"]] == [("conversa.png", "image/png")]
    ch = (await db.execute(select(Chamado).where(Chamado.origem == cme.ORIGEM))).scalars().one()
    assert (ch.pedido_bling, ch.origem_ref, ch.canal, ch.chamado) == (
        NUM,
        "2140001",
        "manual",
        "2140001",
    )
    textos = [
        m.texto
        for m in (
            await db.execute(select(ChamadoMensagem).where(ChamadoMensagem.chamado_id == ch.id))
        ).scalars()
    ]
    assert any(
        "Atendimento 2140001 aberto no Melhor Envio pela Pedidos por Harry" in t for t in textos
    ), textos
    assert not any("pela Logística" in t for t in textos)
    # O GET do painel diz o mesmo: o botão some.
    assert (await _painel(client))["chamado_me"]["pode"] is False

    # De novo: o pedido já tem o chamado vivo; nada sai para o Melhor Envio.
    r = await _abrir(client)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "chamado_ja_aberto"
    assert "2140001" in r.json()["detail"]["mensagem"]
    r = await client.get(ROTA)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "chamado_ja_aberto"
    assert len(fake_me["abertos"]) == 1
    assert len((await db.execute(select(Chamado))).scalars().all()) == 1


@pytest.mark.parametrize(
    ("data", "code"),
    [
        ({"tipo": "damage", "descricao": "Produto chegou quebrado."}, "motivo_so_no_site"),
        ({"tipo": "address_change", "descricao": "Endereço novo do cliente."}, "motivo_so_no_site"),
        (
            {"tipo": "delayed_shipping", "recebedor": "Fulano de Tal"},
            "campo_so_na_acareacao",
        ),
    ],
)
async def test_a_regra_do_servico_vale_aqui(client, db, harry, fake_me, data, code):
    await _linha(db)
    r = await _abrir(client, **data)
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["code"] == code and r.json()["detail"]["mensagem"]
    assert fake_me["abertos"] == []
    assert (await db.execute(select(Chamado))).scalars().all() == []


async def test_recusas_sem_caso_sem_melhor_envio_e_sem_token(client, db, harry, fake_me):
    # Sem caso na Logística: 404, sem chamar o Melhor Envio.
    for r in (
        await client.get(ROTA),
        await client.get(f"{ROTA}/consulta?tipo=confrontation"),
        await _abrir(client),
    ):
        assert r.status_code == 404 and r.json()["detail"] == {"code": "logistica_not_found"}
    assert fake_me["chamadas"] == []
    # Número torto não passa.
    assert (await client.get("/api/pedidos-venda/30a9/chamado-melhor-envio")).status_code == 422

    # Fora do Envio próprio: 422 com a frase do serviço.
    await _linha(db, amazon_canal="dba")
    for r in (await client.get(ROTA), await _abrir(client)):
        assert r.status_code == 422
        assert r.json()["detail"]["code"] == "logistica_sem_melhor_envio"
        assert r.json()["detail"]["mensagem"].startswith("Só pedidos da Amazon")
    r = await client.get(f"{ROTA}/consulta?tipo=confrontation")
    assert r.status_code == 422 and r.json()["detail"]["code"] == "logistica_sem_melhor_envio"
    assert fake_me["abertos"] == []

    # Sem o acesso ao Melhor Envio: 503, nada criado.
    await db.execute(
        Logistica.__table__.update()
        .where(Logistica.pedido_bling == NUM)
        .values(amazon_canal="proprio")
    )
    await db.commit()
    fake_me["token"] = None
    for r in (await client.get(ROTA), await _abrir(client)):
        assert r.status_code == 503, r.text
        assert r.json()["detail"]["code"] == "melhor_envio_sem_token"
    assert fake_me["abertos"] == []
    assert (await db.execute(select(Chamado))).scalars().all() == []


# ---------------------------------------------------------------- a porta


async def test_so_o_pedidos_inteiro_entra_e_nada_vai_ao_melhor_envio(
    client, db, auth_as, monkeypatch, fake_me
):
    """403 erp_sem_acesso: o não administrador com a Logística "editar" e o administrador fora da
    lista do ERP (como test_pedido_logistica.py: quem não vê o Pedidos 2 não lê)."""
    liberado = await _pessoa(db, role=UserRole.ADMIN, nome="Harry")
    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({liberado.email}))
    await _linha(db)
    edita = {"logistica": {"view": True, "edit": True}}
    for quem in (
        await _pessoa(db, permissions=edita),
        await _pessoa(db, role=UserRole.ADMIN, nome="Outro"),
    ):
        auth_as(quem)
        for r in (
            await client.get(ROTA),
            await client.get(f"{ROTA}/consulta?tipo=confrontation"),
            await _abrir(client),
        ):
            assert r.status_code == 403, r.text
            assert r.json()["detail"] == {"code": "erp_sem_acesso"}
    assert fake_me["chamadas"] == [] and fake_me["abertos"] == []


async def test_defesa_se_a_regua_do_erp_mudar(client, db, auth_as, monkeypatch, fake_me):
    """Se o Pedidos inteiro um dia abrir para quem não é administrador, a Logística "editar" e a
    cerca da equipe continuam valendo (como test_pedido_suspender_entrega.py)."""
    monkeypatch.setattr(erp_acesso, "liberado", lambda user: True)
    await _linha(db)
    # Sem a Logística "editar": 403 nas três e o painel sem o botão.
    for permissoes in ({}, {"logistica": {"view": True}}):
        auth_as(await _pessoa(db, permissions=permissoes))
        for r in (
            await client.get(ROTA),
            await client.get(f"{ROTA}/consulta?tipo=confrontation"),
            await _abrir(client),
        ):
            assert r.status_code == 403, r.text
        assert (await _painel(client))["chamado_me"] == {"pode": False, "motivo": None}
    # Com "editar", mas de uma equipe sem a conta do pedido: 404.
    edita = {"logistica": {"view": True, "edit": True}}
    auth_as(await _pessoa(db, permissions=edita, sales_teams=[987]))
    for r in (
        await client.get(ROTA),
        await client.get(f"{ROTA}/consulta?tipo=confrontation"),
        await _abrir(client),
    ):
        assert r.status_code == 404, r.text
        assert r.json()["detail"] == {"code": "logistica_not_found"}
    assert fake_me["chamadas"] == [] and fake_me["abertos"] == []
    # Sem equipe (vê tudo, como na Logística) e com "editar": o botão e a janela.
    auth_as(await _pessoa(db, permissions=edita))
    assert (await _painel(client))["chamado_me"] == {"pode": True, "motivo": None}
    assert (await client.get(ROTA)).status_code == 200


# ---------------------------------------------------------------- o Gerentão


def test_a_ia_do_gerente_tem_o_aviso_do_post_e_le_os_gets():
    rota = "POST /api/pedidos-venda/{numero}/chamado-melhor-envio"
    tipo, aviso = gerente_rotas.CUIDADOS[rota]
    # O mesmo cuidado da rota antiga da Logística, que fica.
    assert (tipo, aviso) == gerente_rotas.CUIDADOS[
        "POST /api/logistica/{logistica_id}/melhor-envio/abrir"
    ]
    assert tipo == "fora" and "Melhor Envio" in aviso
    assert rota not in gerente_rotas.BLOQUEADAS
    # Os dois GETs só leem: nenhuma tabela.
    for leitura in (
        "GET /api/pedidos-venda/{numero}/chamado-melhor-envio",
        "GET /api/pedidos-venda/{numero}/chamado-melhor-envio/consulta",
    ):
        for tabela in (
            gerente_rotas.BLOQUEADAS,
            gerente_rotas.CUIDADOS,
            gerente_rotas.LEITURAS_QUE_GRAVAM,
        ):
            assert leitura not in tabela
    # Em ordem alfabética, logo antes do .../devolucao.
    chaves = list(gerente_rotas.CUIDADOS)
    assert chaves[chaves.index(rota) + 1] == "POST /api/pedidos-venda/{numero}/devolucao"
