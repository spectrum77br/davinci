"""M-819 (12/12/2026) — lista de Chamados: origens novas, filtro `origens=`, busca pelo
cliente, Cliente / Msgs da conversa / quem agiu / Conta do cadastro (em lote) e o robô da
Logística que não é barrado pelas origens novas. Mais a M-821 item 6 (quem/na_conversa
em cada mensagem, com a MESMA regra da coluna Msgs)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import event

import app.db as _db
from app.models import BlingOrder, Chamado, ChamadoMensagem, StoreInfo
from app.services import chamados as svc
from app.services import chamados_lista
from app.services import logistica_chamados_robo as robo

pytestmark = pytest.mark.asyncio

_TOKEN = "tok-chamados-lista"  # noqa: S105
T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def _perms() -> dict:
    return {"chamados": {"view": True, "edit": True, "delete": True}}


async def _admin(make_user, auth_as):
    u = await make_user(permissions=_perms())
    auth_as(u)
    return u


def _ch(**kw) -> Chamado:
    base = dict(origem="logistica", canal="manual", plataforma="ml", conta="aguiar")
    base.update(kw)
    return Chamado(**base)


def _msg(ch: Chamado, minutos: int, **kw) -> ChamadoMensagem:
    base = dict(
        chamado_id=ch.id,
        direcao="enviada",
        tipo="replica",
        texto=f"fala {minutos}",
        canal=ch.canal,
        status="enviada",
    )
    base.update(kw)
    m = ChamadoMensagem(**base)
    m.created_at = m.updated_at = T0 + timedelta(minutes=minutos)
    return m


def _pedido(numero: str, *, itens: int = 1, cliente: str = "Maria da Silva", loja: str = "55"):
    return [
        BlingOrder(
            id=uuid4(),
            numero=numero,
            numeroloja=f"2000{numero}",
            bling_id=int(numero),
            situacao="83960",
            loja=loja,
            data=T0,
            item_index=i,
            item_codigo=f"sku{i}",
            item_descricao=f"item {i}",
            item_quantidade=1,
            nome_destinatario=cliente,
        )
        for i in range(itens)
    ]


# ------------------------------------------------------------------ 1) origens


async def test_filtro_origens_e_melhor_envio(client, make_user, auth_as, db):
    await _admin(make_user, auth_as)
    for o in ("logistica", "devolucao", "margem", "melhor_envio", "estoque"):
        db.add(_ch(origem=o, pedido_marketplace=f"p-{o}"))
    await db.commit()

    r = await client.get("/api/chamados", params={"origens": "logistica,devolucao"})
    assert r.status_code == 200, r.text
    assert sorted(i["origem"] for i in r.json()["items"]) == ["devolucao", "logistica"]
    # valor fora de ORIGENS é ignorado
    r = await client.get("/api/chamados", params={"origens": "estoque,nada"})
    assert [i["origem"] for i in r.json()["items"]] == ["estoque"]
    # nenhum válido = lista vazia
    r = await client.get("/api/chamados", params={"origens": "nada,outra"})
    assert r.json()["total"] == 0 and r.json()["items"] == []
    # origem=melhor_envio agora filtra (antes era ignorado)
    r = await client.get("/api/chamados", params={"origem": "melhor_envio"})
    assert [i["origem"] for i in r.json()["items"]] == ["melhor_envio"]
    # origem= continua; sem filtro, todas
    r = await client.get("/api/chamados", params={"origem": "margem"})
    assert [i["origem"] for i in r.json()["items"]] == ["margem"]
    assert (await client.get("/api/chamados")).json()["total"] == 5


async def test_post_origem_nova_e_agent_registrar_recusa(client, make_user, auth_as, db, monkeypatch):
    from app.config import get_settings

    await _admin(make_user, auth_as)
    r = await client.post("/api/chamados", json={"origem": "estoque", "pedido_marketplace": "X1"})
    assert r.status_code == 201, r.text
    assert r.json()["origem"] == "estoque"
    for o in ("atendimento", "conciliacao", "contas", "marketing", "juridico"):
        r = await client.post("/api/chamados", json={"origem": o, "pedido_marketplace": f"X-{o}"})
        assert r.status_code == 201, (o, r.text)
    # melhor_envio só a sincronização grava
    r = await client.post("/api/chamados", json={"origem": "melhor_envio", "pedido_marketplace": "X2"})
    assert r.status_code == 422
    cid = (await client.get("/api/chamados", params={"origem": "estoque"})).json()["items"][0]["id"]
    assert (await client.patch(f"/api/chamados/{cid}", json={"origem": "melhor_envio"})).status_code == 422
    r = await client.patch(f"/api/chamados/{cid}", json={"origem": "juridico"})
    assert r.status_code == 200 and r.json()["origem"] == "juridico"

    # o robô (AgentRegistrarIn) segue com as origens de hoje
    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    r = await client.post(
        "/api/chamados/agent/registrar",
        headers={"X-Agent-Token": _TOKEN},
        json={"pedido_bling": "1", "origem": "estoque", "mensagem": "x"},
    )
    assert r.status_code == 422


# ------------------------------------------------------------------ 2) cliente


async def test_busca_pelo_cliente_e_um_cliente_por_pedido(client, make_user, auth_as, db):
    await _admin(make_user, auth_as)
    db.add_all(_pedido("700001", itens=3, cliente="Joana Prado"))
    db.add_all(_pedido("700002", cliente="Carlos Lima"))
    db.add(_ch(pedido_bling="700001"))
    db.add(_ch(pedido_bling=" 700002 "))  # o espaço gravado não atrapalha
    db.add(_ch(pedido_marketplace="sem-pedido", pedido_bling=None))
    await db.commit()

    body = (await client.get("/api/chamados")).json()
    assert body["total"] == 3
    clientes = sorted((i["pedido_bling"] or "", i["cliente"]) for i in body["items"])
    assert clientes == [("", None), (" 700002 ", "Carlos Lima"), ("700001", "Joana Prado")]

    r = await client.get("/api/chamados", params={"search": "joana"})
    assert [i["pedido_bling"] for i in r.json()["items"]] == ["700001"]
    r = await client.get("/api/chamados", params={"search": "LIMA"})
    assert [i["pedido_bling"] for i in r.json()["items"]] == [" 700002 "]
    # a busca antiga continua
    r = await client.get("/api/chamados", params={"search": "sem-ped"})
    assert r.json()["total"] == 1


# ------------------------------------------------------------------ 3) Msgs da conversa


async def test_mensagens_conversa_e_painel_contam_igual(client, make_user, auth_as, db):
    await _admin(make_user, auth_as)
    ch = _ch(canal="api", pedido_marketplace="M1")
    db.add(ch)
    await db.flush()
    db.add_all(
        [
            _msg(ch, 1, direcao="recebida", tipo="resposta", status="registrada"),  # conta
            _msg(ch, 2),  # nossa enviada: conta
            _msg(ch, 3, status="registrada"),  # registrada: conta
            _msg(ch, 4, status="falhou"),
            _msg(ch, 5, status="pendente"),
            _msg(ch, 6, status="cancelada"),
            _msg(ch, 7, status="enviando"),
            _msg(ch, 8, status="segurada"),
            _msg(ch, 9, excluida_at=T0),  # escondida pela lixeira
            _msg(ch, 10, direcao="sistema", tipo="analise", status="registrada"),
            _msg(ch, 11, direcao="sistema", tipo="sistema", status="registrada"),
            _msg(ch, 12, direcao="sistema", tipo="instrucao", status="registrada", autor_nome="Ana"),
            _msg(ch, 13, status="registrada", erro="plataforma_sem_api"),
            # a fala da loja copiada do Atendimento (M-822) conta nos DOIS
            _msg(ch, 14, tipo="historico", status="registrada", autor_nome="Atendimento"),
            # o histórico de sistema (página inteira do caso) não é fala
            _msg(ch, 15, direcao="sistema", tipo="historico", status="registrada"),
        ]
    )
    await db.commit()

    item = (await client.get("/api/chamados")).json()["items"][0]
    assert item["mensagens_conversa"] == 4
    # mensagens_total fica igual a hoje (sem os `historico`)
    assert item["mensagens_total"] == 13

    msgs = (await client.get(f"/api/chamados/{ch.id}/mensagens")).json()
    assert sum(m["na_conversa"] for m in msgs) == item["mensagens_conversa"]
    por_texto = {m["texto"]: m for m in msgs}
    assert por_texto["fala 14"]["na_conversa"] is True
    assert por_texto["fala 13"]["na_conversa"] is False
    assert por_texto["fala 10"]["na_conversa"] is False


async def test_mensagens_conversa_do_caso_com_linhas_irmas(client, make_user, auth_as, db):
    """A conversa é do CASO (linhas com o mesmo protocolo na conta): a coluna e o painel
    tiram a fala repetida nas duas linhas do mesmo jeito."""
    await _admin(make_user, auth_as)
    a = _ch(canal="api", chamado="5123456789", pedido_marketplace="A")
    b = _ch(canal="api", chamado="5123456789", pedido_marketplace="B")
    db.add_all([a, b])
    await db.flush()
    db.add_all(
        [
            _msg(a, 1, direcao="recebida", tipo="resposta", status="registrada", texto="oi"),
            _msg(b, 1, direcao="recebida", tipo="resposta", status="registrada", texto="oi"),
            _msg(b, 5, texto="resposta nossa"),
            _msg(a, 6, tipo="historico", status="registrada", texto="loja disse"),
        ]
    )
    await db.commit()
    itens = (await client.get("/api/chamados")).json()["items"]
    assert {i["mensagens_conversa"] for i in itens} == {3}
    for ch in (a, b):
        msgs = (await client.get(f"/api/chamados/{ch.id}/mensagens")).json()
        assert sum(m["na_conversa"] for m in msgs) == 3


# ------------------------------------------------------------------ 4) quem agiu


async def test_quem_agiu_na_lista_e_na_conversa(client, make_user, auth_as, db):
    user = await _admin(make_user, auth_as)
    casos = {}
    for nome, kw in {
        "pessoa": dict(autor_nome="Ana", autor_id=user.id),
        "cerebro": dict(autor_nome="cérebro"),
        "recebida": dict(direcao="recebida", tipo="resposta", status="registrada"),
        "instrucao": dict(
            direcao="sistema", tipo="instrucao", status="registrada", autor_nome="Ana", autor_id=user.id
        ),
    }.items():
        ch = _ch(pedido_marketplace=nome)
        db.add(ch)
        await db.flush()
        db.add(_msg(ch, 1, **kw))
        casos[nome] = ch
    ia = _ch(pedido_marketplace="ia")
    db.add(ia)
    await db.flush()
    db.add(
        _msg(
            ia,
            1,
            direcao="sistema",
            tipo="analise",
            status="registrada",
            autor_nome="Hermes",
            texto="Análise da Hermes [x]: Feito na tela: respondi o comprador → aguardar a plataforma",
        )
    )
    await db.commit()

    itens = {i["pedido_marketplace"]: i for i in (await client.get("/api/chamados")).json()["items"]}
    assert itens["pessoa"]["ultima_acao_quem"] == "humano"
    assert itens["cerebro"]["ultima_acao_quem"] == "robo"
    assert itens["recebida"]["ultima_acao_quem"] == "plataforma"
    assert itens["instrucao"]["ultima_acao_quem"] == "humano"
    assert itens["ia"]["ultima_acao_quem"] == "robo"

    def quem(ch):
        return [m["quem"] for m in casos_msgs[ch]]

    casos_msgs = {}
    for nome, ch in casos.items():
        casos_msgs[nome] = (await client.get(f"/api/chamados/{ch.id}/mensagens")).json()
    assert quem("pessoa") == ["humano"]
    assert quem("cerebro") == ["robo"]
    assert quem("recebida") == ["plataforma"]
    assert quem("instrucao") == ["humano"]
    # evento do sistema: ninguém
    sistema = SimpleNamespace(
        direcao="sistema", tipo="sistema", autor_id=None, autor_nome="sistema"
    )
    assert chamados_lista.quem_da_mensagem(sistema) is None
    lembrete = SimpleNamespace(
        direcao="sistema", tipo="instrucao", autor_id=None, autor_nome="sistema"
    )
    assert chamados_lista.quem_da_mensagem(lembrete) is None


def _ultima_acao_de_antes(msgs):
    """Cópia do `svc.ultima_acao` de 12/12 (antes da M-819), para provar que é igual."""
    melhor = None
    for m in msgs:
        quando = None
        if m.direcao in ("enviada", "recebida"):
            if m.status in ("pendente", "enviando", "falhou", "cancelada", "segurada"):
                continue
            if m.status == "registrada" and (m.erro or "").strip():
                continue
            quando = m.enviada_at or m.created_at
            item = (quando, "plataforma" if m.direcao == "recebida" else "nos", m.autor_nome, None)
        elif m.tipo == "analise" and svc.ia_fez_algo(m.texto):
            quando = m.created_at
            item = (quando, "ia", m.autor_nome, svc.corpo_da_analise(m.texto)[:200])
        elif (
            m.tipo == "instrucao"
            and m.direcao == "sistema"
            and (m.autor_nome or "").strip().lower() not in ("", "sistema")
        ):
            quando = m.created_at
            item = (quando, "instrucao", m.autor_nome, (m.texto or "").strip()[:200])
        else:
            continue
        if quando is not None and (melhor is None or quando >= melhor[0]):
            melhor = item
    return melhor


async def test_ultima_acao_igual_a_antes():
    ch = _ch()
    ch.id = uuid4()
    variantes = [
        _msg(ch, 1, direcao="recebida", tipo="resposta", status="registrada"),
        _msg(ch, 2, status="falhou"),
        _msg(ch, 3, status="registrada", erro="plataforma_sem_api"),
        _msg(ch, 4, direcao="sistema", tipo="analise", status="registrada",
             texto="Análise da IA de Chamado [x]: Feito: abri o recurso → aguardar a plataforma"),
        _msg(ch, 5, direcao="sistema", tipo="analise", status="registrada",
             texto="Análise da IA de Chamado [x]: Nada novo → aguardar a plataforma"),
        _msg(ch, 6, direcao="sistema", tipo="instrucao", status="registrada", autor_nome="sistema"),
        _msg(ch, 7, direcao="sistema", tipo="instrucao", status="registrada", autor_nome="Bia"),
        _msg(ch, 8, enviada_at=T0 + timedelta(minutes=3)),
        _msg(ch, 9, status="pendente"),
    ]
    for corte in range(len(variantes) + 1):
        msgs = variantes[:corte]
        assert svc.ultima_acao(msgs) == _ultima_acao_de_antes(msgs)
        for ordem in (msgs, list(reversed(msgs))):
            assert svc.ultima_acao(ordem) == _ultima_acao_de_antes(ordem)


# ------------------------------------------------------------------ 5) conta do cadastro


async def test_conta_do_cadastro(client, make_user, auth_as, db):
    user = await _admin(make_user, auth_as)
    agora = datetime.now(UTC)
    db.add_all(
        [
            # pela loja do pedido
            StoreInfo(user_id=user.id, platform="Mercado Livre", account_name="ML Aguiar", bling_store_id="55"),
            # pelo prefixo: "ML Marquezini" = marquezini de ml
            StoreInfo(user_id=user.id, platform="ml", account_name="ML Marquezini", bling_store_id="56"),
            # só arquivada
            StoreInfo(
                user_id=user.id, platform="shopee", account_name="Shopee Velha",
                bling_store_id="57", archived_at=agora,
            ),
            # ativa vence arquivada
            StoreInfo(user_id=user.id, platform="tiktok", account_name="TikTok Nova", archived_at=None),
            StoreInfo(user_id=user.id, platform="tiktok", account_name="tiktok  nova", archived_at=agora),
            # duas de nomes diferentes respondendo pela mesma chave
            StoreInfo(user_id=user.id, platform="amazon", account_name="Amazon Kia"),
            StoreInfo(user_id=user.id, platform="amazon", account_name="kia"),
            # ativa vence arquivada achada por outra chave do nome (revisão 13/12)
            StoreInfo(user_id=user.id, platform="ml", account_name="ML Hero", archived_at=agora),
            StoreInfo(user_id=user.id, platform="ml", account_name="Hero"),
        ]
    )
    db.add_all(_pedido("800001", loja="55"))
    db.add_all(
        [
            _ch(pedido_bling="800001", conta="aguiar", pedido_marketplace="loja"),
            _ch(conta="marquezini", pedido_marketplace="prefixo"),
            _ch(plataforma="shopee", conta="shopee velha", pedido_marketplace="arquivada"),
            _ch(plataforma="tiktok", conta="TikTok Nova", pedido_marketplace="ativa"),
            _ch(plataforma="amazon", conta="kia", pedido_marketplace="ambigua"),
            _ch(conta="Conta Sumiu", pedido_marketplace="inexistente"),
            _ch(conta=None, pedido_marketplace="vazia"),
            _ch(origem="melhor_envio", plataforma="melhor envio", conta="ME", pedido_marketplace="me"),
            _ch(conta="ML Hero", pedido_marketplace="renomeada"),
            # sem plataforma não dá para procurar: a gravada, sem "arquivada"
            _ch(plataforma=None, conta="aguiar", pedido_marketplace="sem_plataforma"),
        ]
    )
    await db.commit()

    itens = {i["pedido_marketplace"]: i for i in (await client.get("/api/chamados")).json()["items"]}

    def conta(k):
        return itens[k]["conta_nome"], itens[k]["conta_arquivada"]

    assert conta("loja") == ("ML Aguiar", False)
    assert conta("prefixo") == ("ML Marquezini", False)
    assert conta("arquivada") == ("Shopee Velha", True)
    assert conta("ativa") == ("TikTok Nova", False)
    assert conta("ambigua") == ("kia", False)
    assert conta("inexistente") == ("Conta Sumiu", True)
    assert conta("vazia") == (None, False)
    assert conta("me") == ("ME", False)
    assert conta("renomeada") == ("Hero", False)
    assert conta("sem_plataforma") == ("aguiar", False)
    # a conta gravada não muda
    assert itens["loja"]["conta"] == "aguiar"


# ------------------------------------------------------------------ 6) Logística


async def test_logistica_nao_barrada_pelas_origens_novas(db):
    for o in ("estoque", "atendimento", "melhor_envio", "logistica"):
        db.add(_ch(origem=o, pedido_bling="900001"))
    await db.commit()
    row = SimpleNamespace(pedido_bling="900001")
    assert await robo._chamado_de_outra_origem(db, row) is None
    db.add(_ch(origem="devolucao", pedido_bling="900001"))
    await db.commit()
    achado = await robo._chamado_de_outra_origem(db, row)
    assert achado is not None and achado.origem == "devolucao"


async def test_logistica_barrada_pelo_chamado_do_robo_de_reclamacoes(db):
    """M-822 (revisão 13/12): o chamado que o robô de reclamações abriu fala com a
    plataforma — a Logística não abre um segundo no Seller Center. O de origem
    Atendimento aberto à mão continua não barrando."""
    db.add(_ch(origem="atendimento", pedido_bling="900002"))
    await db.commit()
    row = SimpleNamespace(pedido_bling="900002")
    assert await robo._chamado_de_outra_origem(db, row) is None
    db.add(_ch(origem="atendimento", origem_ref=f"atendimento:{uuid4()}", pedido_bling="900002"))
    await db.commit()
    achado = await robo._chamado_de_outra_origem(db, row)
    assert achado is not None and achado.origem_ref.startswith("atendimento:")


# ------------------------------------------------------------------ 7) lote


class _Contador:
    def __init__(self) -> None:
        self.sqls: list[str] = []

    def __enter__(self):
        event.listen(_db.engine.sync_engine, "before_cursor_execute", self._conta)
        return self

    def __exit__(self, *exc):
        event.remove(_db.engine.sync_engine, "before_cursor_execute", self._conta)

    def _conta(self, _conn, _cur, sql, *args, **kwargs) -> None:
        self.sqls.append(sql)


async def test_lista_sem_consulta_por_linha(client, make_user, auth_as, db):
    user = await _admin(make_user, auth_as)
    db.add(StoreInfo(user_id=user.id, platform="ml", account_name="aguiar", bling_store_id="55"))

    async def semear(n: int, base: int) -> None:
        for k in range(n):
            numero = str(base + k)
            db.add_all(_pedido(numero, itens=2))
            ch = _ch(pedido_bling=numero, pedido_marketplace=f"pm{numero}")
            db.add(ch)
            await db.flush()
            db.add(_msg(ch, k, direcao="recebida", tipo="resposta", status="registrada"))
            db.add(_msg(ch, k + 1, tipo="historico", status="registrada"))
        await db.commit()

    await semear(2, 610000)
    with _Contador() as poucos:
        assert (await client.get("/api/chamados")).json()["total"] == 2
    await semear(6, 620000)
    with _Contador() as muitos:
        body = (await client.get("/api/chamados")).json()
    assert body["total"] == 8
    assert all(i["mensagens_conversa"] == 2 and i["cliente"] for i in body["items"])
    assert len(muitos.sqls) == len(poucos.sqls)
