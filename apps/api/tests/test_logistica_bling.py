"""Executor da Mensagem Bling — anexa a `mensagem_bling` da regra da aba Status
nas Observações do pedido de venda no Bling.

Cobre o sanitizador puro (`build_observacoes_put_body`), a composição da linha
datada (`compose_observacoes`), o casador da mensagem (`mensagem_bling_para`) e
os endpoints preview (dry-run, sem escrita) + aplicar (PUT mockado).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import date

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    BlingOrder,
    Logistica,
    LogisticaStatus,
    SituacaoBling,
    User,
    UserRole,
    UserStatus,
)
from app.services import logistica_bling, logistica_rules


@pytest_asyncio.fixture
async def admin(db: AsyncSession) -> User:
    email = f"adm-{uuid.uuid4().hex[:6]}@davinci-test.com"
    u = User(open_id=f"email:{email}", email=email, role=UserRole.ADMIN, status=UserStatus.ACTIVE)
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


# ---- compose_observacoes (puro) ----


def test_compose_prepend_linha_datada():
    out = logistica_bling.compose_observacoes(
        "linha antiga", "cliente recebeu", hoje=date(2026, 7, 16)
    )
    assert out == "16/07 - cliente recebeu\nlinha antiga"


def test_compose_sem_observacao_previa():
    out = logistica_bling.compose_observacoes(None, "oi", hoje=date(2026, 7, 16))
    assert out == "16/07 - oi"


def test_compose_idempotente_mesma_linha_no_topo():
    ja = "16/07 - oi\nlinha antiga"
    out = logistica_bling.compose_observacoes(ja, "oi", hoje=date(2026, 7, 16))
    assert out == ja  # não duplica


# ---- build_observacoes_put_body (puro) ----


def _order() -> dict:
    return {
        "id": 123,
        "numero": 282380,
        "total": 2372,
        "totalProdutos": 2372,
        "taxas": {"taxaComissao": 308.36},
        "tributacao": {"totalICMS": 0},
        "observacoes": "antiga",
        "contato": {"id": 999, "nome": "Fulano", "numeroDocumento": "1"},
        "loja": {"id": 205, "unidadeNegocio": {"id": 2}},
        "situacao": {"id": 83962, "valor": 0},
        "categoria": {"id": 0},
        "vendedor": {"id": 0},
        "notaFiscal": {"id": 0},
        "itens": [
            {
                "id": 1,
                "codigo": "sku1",
                "quantidade": 1,
                "valor": 2372,
                "produto": {"id": 16},
                "comissao": {"base": 0, "aliquota": 0, "valor": 0},
                "naturezaOperacao": {"id": 0},
            }
        ],
        "parcelas": [{"id": 9, "valor": 2372, "formaPagamento": {"id": 3}}],
        "transporte": {"frete": 0, "contato": {"id": 0, "nome": ""}, "volumes": [{"id": 5}]},
    }


def test_body_troca_observacoes_e_remove_calculados():
    body = logistica_bling.build_observacoes_put_body(_order(), "NOVA")
    assert body["observacoes"] == "NOVA"
    for k in ("total", "totalProdutos", "taxas", "tributacao"):
        assert k not in body


def test_body_remove_objetos_id_zero_e_reduz_referencias():
    body = logistica_bling.build_observacoes_put_body(_order(), "NOVA")
    # id=0 removidos
    for k in ("categoria", "vendedor", "notaFiscal"):
        assert k not in body
    # contato/loja/situacao viram referência por id
    assert body["contato"] == {"id": 999}
    assert body["loja"] == {"id": 205}
    assert body["situacao"] == {"id": 83962}
    # item: produto vira referência; comissao zerada + naturezaOperacao id=0 saem
    it = body["itens"][0]
    assert it["produto"] == {"id": 16}
    assert "comissao" not in it
    assert "naturezaOperacao" not in it
    # transporte.contato id=0 sai; volumes preservados
    assert "contato" not in body["transporte"]
    assert body["transporte"]["volumes"] == [{"id": 5}]


def test_body_preserva_itens_e_parcelas():
    body = logistica_bling.build_observacoes_put_body(_order(), "NOVA")
    assert body["itens"][0]["codigo"] == "sku1"
    assert body["itens"][0]["quantidade"] == 1
    assert body["parcelas"] == [{"id": 9, "valor": 2372, "formaPagamento": {"id": 3}}]


def test_body_nao_muta_original():
    o = _order()
    logistica_bling.build_observacoes_put_body(o, "NOVA")
    assert o["observacoes"] == "antiga"
    assert "total" in o


# ---- mensagem_bling_para (puro) ----


def test_mensagem_casa_regra():
    meli = {"order_status": "paid", "ship_status": "delivered"}
    chave = logistica_rules.assinatura_pt(meli)
    rule = LogisticaStatus(status_plataforma=chave, mensagem_bling="colar no Bling")
    row = Logistica(plataforma="Mercado Livre", meli_status=meli)
    assert logistica_bling.mensagem_bling_para([rule], row) == "colar no Bling"


def test_mensagem_none_sem_regra_ou_vazia():
    meli = {"order_status": "paid", "ship_status": "delivered"}
    chave = logistica_rules.assinatura_pt(meli)
    row = Logistica(plataforma="Mercado Livre", meli_status=meli)
    assert logistica_bling.mensagem_bling_para([], row) is None
    vazia = LogisticaStatus(status_plataforma=chave, mensagem_bling="  ")
    assert logistica_bling.mensagem_bling_para([vazia], row) is None


def test_mensagem_so_de_regra_aplicavel_ao_estado():
    # Regra de OUTRO estado não empresta mensagem (bug 19/08: cruzamento de
    # combinações). Só a exata do estado atual (ou curinga) vale.
    meli = {"order_status": "paid", "ship_status": "delivered"}
    chave = logistica_rules.assinatura_pt(meli)
    outra = LogisticaStatus(
        status_plataforma=chave, status_atual="Em andamento", mensagem_bling="de outro estado"
    )
    row = Logistica(plataforma="Mercado Livre", meli_status=meli, status_bling="Problemas")
    assert logistica_bling.mensagem_bling_para([outra], row) is None
    exata = LogisticaStatus(
        status_plataforma=chave, status_atual="Problemas", mensagem_bling="desta"
    )
    assert logistica_bling.mensagem_bling_para([outra, exata], row) == "desta"


# ---- endpoints preview + aplicar ----


class _FakeBling:
    def __init__(self, order: dict):
        self._order = order
        self.put_body: dict | None = None
        self.situacao_set: int | None = None

    async def get_order(self, bling_id: int) -> dict:
        return self._order

    async def update_order(self, bling_id: int, body: dict) -> dict:
        self.put_body = body
        return body

    async def update_order_situacao(self, bling_id: int, situacao_id: int) -> None:
        self.situacao_set = situacao_id


@pytest.mark.asyncio
async def test_preview_e_aplicar(
    client: AsyncClient,
    admin: User,
    db: AsyncSession,
    auth_as: Callable[[User | None], None],
    monkeypatch,
):
    auth_as(admin)
    meli = {"order_status": "paid", "ship_status": "delivered"}
    chave = logistica_rules.assinatura_pt(meli)

    # Regra da aba Status com Mensagem Bling.
    rs = await client.post(
        "/api/logistica/status",
        json={"status_plataforma": chave, "mensagem_bling": "produto voltou ao trânsito"},
    )
    assert rs.status_code == 201, rs.text

    # Pedido no Bling (numero casa com pedido_bling da linha da Logística).
    db.add(
        BlingOrder(bling_id=555, numero="99001", item_codigo="sku1", item_index=0, situacao="6")
    )
    await db.commit()

    # Linha da Logística ML.
    rc = await client.post(
        "/api/logistica",
        json={"plataforma": "Mercado Livre", "pedido_bling": "99001", "meli_status": meli},
    )
    assert rc.status_code == 201, rc.text
    lid = rc.json()["id"]

    fake = _FakeBling({"id": 555, "numero": 99001, "observacoes": "linha antiga", "total": 10})

    async def _fake_client(session):
        return fake

    monkeypatch.setattr(logistica_bling, "_bling_client", _fake_client)

    # Preview: NÃO escreve.
    rp = await client.post(f"/api/logistica/{lid}/mensagem-bling/preview")
    assert rp.status_code == 200, rp.text
    body = rp.json()
    assert body["bling_order_id"] == 555
    assert body["mensagem"] == "produto voltou ao trânsito"
    assert body["observacoes_novo"].endswith("linha antiga")
    assert "produto voltou ao trânsito" in body["observacoes_novo"]
    assert body["put_body"]["observacoes"] == body["observacoes_novo"]
    assert "total" not in body["put_body"]  # sanitizado
    assert fake.put_body is None  # preview não chamou update_order

    # Aplicar: escreve via PUT mockado.
    ra = await client.post(f"/api/logistica/{lid}/mensagem-bling")
    assert ra.status_code == 200, ra.text
    assert fake.put_body is not None
    assert fake.put_body["observacoes"] == ra.json()["observacoes_novo"]
    assert "produto voltou ao trânsito" in fake.put_body["observacoes"]
    # O botão carimba a regra na linha: o motor não escreve de novo.
    row = await db.get(Logistica, uuid.UUID(lid))
    await db.refresh(row)
    assert row.mensagem_bling_regra_id == uuid.UUID(rs.json()["id"])


@pytest.mark.asyncio
async def test_preview_sem_regra_422(
    client: AsyncClient, admin: User, auth_as: Callable[[User | None], None]
):
    auth_as(admin)
    meli = {"order_status": "paid", "ship_status": "shipped"}
    rc = await client.post(
        "/api/logistica",
        json={"plataforma": "Mercado Livre", "pedido_bling": "77001", "meli_status": meli},
    )
    assert rc.status_code == 201, rc.text
    lid = rc.json()["id"]
    r = await client.post(f"/api/logistica/{lid}/mensagem-bling/preview")
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "logistica_sem_mensagem_bling"


@pytest.mark.asyncio
async def test_aplicar_404(
    client: AsyncClient, admin: User, auth_as: Callable[[User | None], None]
):
    auth_as(admin)
    r = await client.post(f"/api/logistica/{uuid.uuid4()}/mensagem-bling")
    assert r.status_code == 404
    assert r.json()["detail"]["code"] == "logistica_not_found"


# ---- alterar_status_bling_para (puro) ----


def test_status_casa_regra():
    meli = {"order_status": "paid", "ship_status": "delivered"}
    chave = logistica_rules.assinatura_pt(meli)
    rule = LogisticaStatus(status_plataforma=chave, alterar_status_bling="Entregue")
    row = Logistica(plataforma="Mercado Livre", meli_status=meli)
    assert logistica_bling.alterar_status_bling_para([rule], row) == "Entregue"


def test_status_none_sem_regra_ou_vazio():
    meli = {"order_status": "paid", "ship_status": "delivered"}
    chave = logistica_rules.assinatura_pt(meli)
    row = Logistica(plataforma="Mercado Livre", meli_status=meli)
    assert logistica_bling.alterar_status_bling_para([], row) is None
    vazia = LogisticaStatus(status_plataforma=chave, alterar_status_bling="  ")
    assert logistica_bling.alterar_status_bling_para([vazia], row) is None


# ---- endpoints alterar-status-bling ----


@pytest.mark.asyncio
async def test_status_preview_e_aplicar(
    client: AsyncClient,
    admin: User,
    db: AsyncSession,
    auth_as: Callable[[User | None], None],
    monkeypatch,
):
    auth_as(admin)
    meli = {"order_status": "paid", "ship_status": "delivered"}
    chave = logistica_rules.assinatura_pt(meli)

    # Catálogo de situações do Bling (nome -> id).
    db.add_all(
        [SituacaoBling(id=6, nome="Em aberto"), SituacaoBling(id=83953, nome="Entregue")]
    )
    # Regra da aba Status: transição "Em aberto" -> "Entregue".
    rs = await client.post(
        "/api/logistica/status",
        json={
            "status_plataforma": chave,
            "status_atual": "Em aberto",
            "alterar_status_bling": "Entregue",
        },
    )
    assert rs.status_code == 201, rs.text
    db.add(
        BlingOrder(bling_id=555, numero="99001", item_codigo="sku1", item_index=0, situacao="6")
    )
    await db.commit()

    rc = await client.post(
        "/api/logistica",
        json={"plataforma": "Mercado Livre", "pedido_bling": "99001", "meli_status": meli},
    )
    assert rc.status_code == 201, rc.text
    lid = rc.json()["id"]

    # Pedido no Bling está na situação 6 (Em aberto); alvo é 83953 (Entregue).
    fake = _FakeBling({"id": 555, "numero": 99001, "situacao": {"id": 6, "valor": 0}})

    async def _fake_client(session):
        return fake

    monkeypatch.setattr(logistica_bling, "_bling_client", _fake_client)

    # Preview: NÃO muda.
    rp = await client.post(f"/api/logistica/{lid}/alterar-status-bling/preview")
    assert rp.status_code == 200, rp.text
    body = rp.json()
    assert body["bling_order_id"] == 555
    assert body["situacao_de"] == "Em aberto"
    assert body["situacao_de_id"] == 6
    assert body["situacao_alvo"] == "Entregue"
    assert body["situacao_alvo_id"] == 83953
    assert body["situacao_atual_id"] == 6
    assert body["situacao_atual_nome"] == "Em aberto"
    assert body["ja_no_alvo"] is False
    # Pedido está no "de" da regra (Em aberto) → a mudança se aplica.
    assert body["aplicavel"] is True
    assert fake.situacao_set is None  # preview não mexeu

    # Aplicar: PATCH da situação + sincroniza status_bling local.
    ra = await client.post(f"/api/logistica/{lid}/alterar-status-bling")
    assert ra.status_code == 200, ra.text
    assert ra.json()["situacao_alvo_id"] == 83953
    assert fake.situacao_set == 83953
    # A linha da Logística passou a refletir a situação alvo.
    rl = await client.get(f"/api/logistica?plataforma=ml")
    linha = next(x for x in rl.json() if x["id"] == lid)
    assert linha["status_bling"] == "Entregue"


@pytest.mark.asyncio
async def test_status_override_humano_nao_reaplica(
    client: AsyncClient,
    admin: User,
    db: AsyncSession,
    auth_as: Callable[[User | None], None],
    monkeypatch,
):
    """09/09 (292291): o robô levou o pedido ao alvo; alguém tirou dali (mesma
    assinatura da plataforma) → o robô NÃO reaplica; só volta a agir quando a
    assinatura da plataforma mudar."""
    auth_as(admin)
    meli = {"order_status": "paid", "ship_status": "delivered"}
    chave = logistica_rules.assinatura_pt(meli)
    db.add_all(
        [
            SituacaoBling(id=6, nome="Em aberto"),
            SituacaoBling(id=83957, nome="Aguardando Devolução"),
        ]
    )
    rs = await client.post(
        "/api/logistica/status",
        json={"status_plataforma": chave, "status_atual": "Em aberto",
              "alterar_status_bling": "Aguardando Devolução"},
    )
    assert rs.status_code == 201, rs.text
    db.add(BlingOrder(bling_id=777, numero="99007", item_codigo="sku1", item_index=0, situacao="6"))
    await db.commit()
    rc = await client.post(
        "/api/logistica",
        json={"plataforma": "Mercado Livre", "pedido_bling": "99007", "meli_status": meli},
    )
    assert rc.status_code == 201, rc.text
    lid = rc.json()["id"]
    fake = _FakeBling({"id": 777, "numero": 99007, "situacao": {"id": 6, "valor": 0}})

    async def _fake_client(session):
        return fake

    monkeypatch.setattr(logistica_bling, "_bling_client", _fake_client)
    # 1ª vez: aplica e memoriza
    ra = await client.post(f"/api/logistica/{lid}/alterar-status-bling")
    assert ra.status_code == 200, ra.text
    assert fake.situacao_set == 83957
    row = await db.get(Logistica, uuid.UUID(lid))
    await db.refresh(row)
    assert row.auto_status["alvo_id"] == 83957 and row.auto_status["assinatura"] == chave
    # humano volta o pedido pra "Em aberto" no Bling (o GET vivo mostra 6 de novo)
    fake.situacao_set = None
    rp = await client.post(f"/api/logistica/{lid}/alterar-status-bling/preview")
    assert rp.status_code == 200, rp.text
    assert rp.json()["override_humano"] is True and rp.json()["aplicavel"] is False
    ra2 = await client.post(f"/api/logistica/{lid}/alterar-status-bling")
    assert ra2.status_code == 422
    assert ra2.json()["detail"]["code"] == "logistica_status_override_humano"
    assert fake.situacao_set is None  # não mexeu
    # o robô (lote) também não reaplica
    lote = await logistica_bling.aplicar_status_em_lote(db, [uuid.UUID(lid)])
    assert lote["pulados"] == 1 and lote["aplicados"] == 0
    assert fake.situacao_set is None
    # 01/10 (TikTok 296856): quem aperta o botão de propósito e confirma passa a trava
    raf = await client.post(
        f"/api/logistica/{lid}/alterar-status-bling", params={"forcar": "true"}
    )
    assert raf.status_code == 200, raf.text
    assert fake.situacao_set == 83957
    fake.situacao_set = None
    # a plataforma MUDOU (assinatura nova que também casa uma regra) → volta a aplicar
    meli2 = {"order_status": "cancelled", "ship_status": "delivered"}
    rs2 = await client.post(
        "/api/logistica/status",
        json={
            "status_plataforma": logistica_rules.assinatura_pt(meli2),
            "status_atual": "Em aberto",
            "alterar_status_bling": "Aguardando Devolução",
        },
    )
    assert rs2.status_code == 201, rs2.text
    row.meli_status = meli2
    await db.commit()
    ra3 = await client.post(f"/api/logistica/{lid}/alterar-status-bling")
    assert ra3.status_code == 200, ra3.text
    assert fake.situacao_set == 83957


@pytest.mark.asyncio
async def test_status_ja_no_alvo(
    client: AsyncClient,
    admin: User,
    db: AsyncSession,
    auth_as: Callable[[User | None], None],
    monkeypatch,
):
    auth_as(admin)
    meli = {"order_status": "paid", "ship_status": "delivered"}
    chave = logistica_rules.assinatura_pt(meli)
    db.add(SituacaoBling(id=83953, nome="Entregue"))
    rs = await client.post(
        "/api/logistica/status",
        json={"status_plataforma": chave, "alterar_status_bling": "Entregue"},
    )
    assert rs.status_code == 201, rs.text
    db.add(
        BlingOrder(bling_id=556, numero="99002", item_codigo="sku1", item_index=0, situacao="83953")
    )
    await db.commit()
    # Painel com status_bling STALE ("Em andamento") — o Bling vivo diz Entregue.
    rc = await client.post(
        "/api/logistica",
        json={
            "plataforma": "Mercado Livre",
            "pedido_bling": "99002",
            "meli_status": meli,
            "status_bling": "Em andamento",
        },
    )
    lid = rc.json()["id"]
    # Pedido já está em 83953 (Entregue).
    fake = _FakeBling({"id": 556, "numero": 99002, "situacao": {"id": 83953, "valor": 0}})

    async def _fake_client(session):
        return fake

    monkeypatch.setattr(logistica_bling, "_bling_client", _fake_client)
    rp = await client.post(f"/api/logistica/{lid}/alterar-status-bling/preview")
    assert rp.status_code == 200, rp.text
    assert rp.json()["ja_no_alvo"] is True
    assert rp.json()["situacao_atual_nome"] == "Entregue"
    # O preview sincronizou o status_bling STALE do painel com a situação viva.
    rl = await client.get("/api/logistica?plataforma=ml")
    linha = next(x for x in rl.json() if x["id"] == lid)
    assert linha["status_bling"] == "Entregue"


@pytest.mark.asyncio
async def test_status_atual_divergente(
    client: AsyncClient,
    admin: User,
    db: AsyncSession,
    auth_as: Callable[[User | None], None],
    monkeypatch,
):
    """Regra é 'Em andamento -> Entregue', mas o pedido está em 'Em aberto' (fora
    do 'de'): preview marca aplicavel=False e aplicar levanta divergente — nunca
    regride nem pula etapa."""
    auth_as(admin)
    meli = {"order_status": "paid", "ship_status": "delivered"}
    chave = logistica_rules.assinatura_pt(meli)
    db.add_all(
        [
            SituacaoBling(id=6, nome="Em aberto"),
            SituacaoBling(id=15, nome="Em andamento"),
            SituacaoBling(id=83953, nome="Entregue"),
        ]
    )
    rs = await client.post(
        "/api/logistica/status",
        json={
            "status_plataforma": chave,
            "status_atual": "Em andamento",
            "alterar_status_bling": "Entregue",
        },
    )
    assert rs.status_code == 201, rs.text
    db.add(
        BlingOrder(bling_id=558, numero="99004", item_codigo="sku1", item_index=0, situacao="6")
    )
    await db.commit()
    rc = await client.post(
        "/api/logistica",
        json={"plataforma": "Mercado Livre", "pedido_bling": "99004", "meli_status": meli},
    )
    lid = rc.json()["id"]
    # Pedido está em 6 (Em aberto), mas a regra exige "de" = 15 (Em andamento).
    fake = _FakeBling({"id": 558, "numero": 99004, "situacao": {"id": 6, "valor": 0}})

    async def _fake_client(session):
        return fake

    monkeypatch.setattr(logistica_bling, "_bling_client", _fake_client)

    # Preview: transição da regra visível, mas NÃO aplicável (pedido fora do "de").
    rp = await client.post(f"/api/logistica/{lid}/alterar-status-bling/preview")
    assert rp.status_code == 200, rp.text
    body = rp.json()
    assert body["situacao_de"] == "Em andamento"
    assert body["situacao_de_id"] == 15
    assert body["situacao_alvo"] == "Entregue"
    assert body["situacao_atual_id"] == 6
    assert body["ja_no_alvo"] is False
    assert body["aplicavel"] is False

    # Aplicar: recusa e não escreve no Bling.
    ra = await client.post(f"/api/logistica/{lid}/alterar-status-bling")
    assert ra.status_code == 422
    assert ra.json()["detail"]["code"] == "logistica_status_atual_divergente"
    assert fake.situacao_set is None


@pytest.mark.asyncio
async def test_status_regra_com_varios_status_atual(
    client: AsyncClient,
    admin: User,
    db: AsyncSession,
    auth_as: Callable[[User | None], None],
    monkeypatch,
):
    """Uma regra só com dois "Status Atual" (Em aberto e Em andamento): o pedido
    em qualquer um deles segue pro alvo, e o "de" mostrado é o estado real dele.
    Fora dos dois, a explicação cita os dois."""
    auth_as(admin)
    meli = {"order_status": "paid", "ship_status": "delivered"}
    chave = logistica_rules.assinatura_pt(meli)
    db.add_all(
        [
            SituacaoBling(id=6, nome="Em aberto"),
            SituacaoBling(id=15, nome="Em andamento"),
            SituacaoBling(id=83953, nome="Entregue"),
            SituacaoBling(id=12, nome="Cancelado"),
        ]
    )
    rs = await client.post(
        "/api/logistica/status",
        json={
            "status_plataforma": chave,
            "status_atual": ["Em aberto", "Em andamento", "em aberto"],
            "alterar_status_bling": "Entregue",
        },
    )
    assert rs.status_code == 201, rs.text
    assert rs.json()["status_atual"] == "Em aberto; Em andamento"
    db.add(
        BlingOrder(bling_id=561, numero="99006", item_codigo="sku1", item_index=0, situacao="15")
    )
    await db.commit()
    rc = await client.post(
        "/api/logistica",
        json={"plataforma": "Mercado Livre", "pedido_bling": "99006", "meli_status": meli},
    )
    lid = rc.json()["id"]
    fake = _FakeBling({"id": 561, "numero": 99006, "situacao": {"id": 15, "valor": 0}})

    async def _fake_client(session):
        return fake

    monkeypatch.setattr(logistica_bling, "_bling_client", _fake_client)

    # Em andamento (o 2º marcado) → aplica, "de" = Em andamento.
    rp = await client.post(f"/api/logistica/{lid}/alterar-status-bling/preview")
    assert rp.status_code == 200, rp.text
    body = rp.json()
    assert body["aplicavel"] is True
    assert body["situacao_de"] == "Em andamento"
    assert body["situacao_de_id"] == 15

    # Em aberto (o 1º) → também aplica.
    fake._order["situacao"]["id"] = 6
    body = (await client.post(f"/api/logistica/{lid}/alterar-status-bling/preview")).json()
    assert body["aplicavel"] is True
    assert body["situacao_de"] == "Em aberto"

    # Cancelado → fora do fluxo; a explicação cita os dois estados da regra.
    fake._order["situacao"]["id"] = 12
    body = (await client.post(f"/api/logistica/{lid}/alterar-status-bling/preview")).json()
    assert body["aplicavel"] is False
    assert body["ja_no_alvo"] is False
    assert body["situacao_de"] == "Em aberto ou Em andamento"

    # PATCH com lista vazia = curinga (vale de qualquer estado).
    sid = rs.json()["id"]
    rpatch = await client.patch(f"/api/logistica/status/{sid}", json={"status_atual": []})
    assert rpatch.status_code == 200, rpatch.text
    assert rpatch.json()["status_atual"] is None


@pytest.mark.asyncio
async def test_juntar_status_repetidas(
    client: AsyncClient,
    admin: User,
    db: AsyncSession,
    auth_as: Callable[[User | None], None],
):
    """M-793 (o botão "Juntar repetidas" saiu): incluir uma regra igual a outra
    (mesma chave e mesmas ações) junta na hora — fica a mais antiga, com as
    Situações das duas; o que faz outra coisa fica de fora; editar a caixinha
    que iguala duas também junta."""
    auth_as(admin)
    chave = "Pago | Pronto p/ envio | Aguardando NF"

    async def cria(**kw) -> dict:
        rs = await client.post("/api/logistica/status", json={"status_plataforma": chave, **kw})
        assert rs.status_code == 201, rs.text
        return rs.json()

    a = (await cria(plataforma="Mercado Livre", status_atual="Em aberto", monitoramento=True))["id"]
    rb = await cria(plataforma="Mercado Livre", status_atual="Em andamento", monitoramento=True)
    assert rb["id"] == a  # a resposta é a regra que ficou (a mais antiga)
    assert rb["status_atual"] == "Em aberto; Em andamento"
    assert len(rb["removidas"]) == 1 and rb["removidas"][0] != a
    assert rb["avisos"] == [
        "Situação Em andamento acrescentada na regra existente "
        f"(Mercado Livre · {chave})"
    ]
    # Faz outra coisa (troca status + chamado), em outra Situação: fica de fora.
    c = (await cria(plataforma="Mercado Livre", status_atual="Entregue",
                    alterar_status_bling="Aguardando Devolução", abrir_chamado=True))["id"]
    # Outra chave: d e e diferem só no Monitorar.
    d = (await cria(plataforma="Shopee", status_plataforma="X", status_atual="Em aberto"))["id"]
    re_ = await cria(plataforma="Shopee", status_plataforma="X", status_atual="Cancelado",
                     monitoramento=True)
    e = re_["id"]
    assert re_["removidas"] == [] and re_["avisos"] == []
    assert len((await client.get("/api/logistica/status")).json()) == 4

    # Tirar o Monitorar de "e" a deixa igual a "d": juntam (fica "d", a mais antiga).
    rp = await client.patch(f"/api/logistica/status/{e}", json={"monitoramento": False})
    assert rp.status_code == 200, rp.text
    assert rp.json()["id"] == d
    assert rp.json()["status_atual"] == "Em aberto; Cancelado"
    assert rp.json()["removidas"] == [e]

    rows = {r["id"]: r for r in (await client.get("/api/logistica/status")).json()}
    assert set(rows) == {a, c, d}
    assert rows[a]["status_atual"] == "Em aberto; Em andamento"
    assert rows[a]["monitoramento"] is True
    assert rows[c]["status_atual"] == "Entregue"
    # As rotas do botão saíram.
    assert (await client.get("/api/logistica/status/repetidas")).status_code in (404, 405, 422)
    assert (await client.post("/api/logistica/status/juntar", json={"grupos": []})).status_code in (
        404, 405, 422,
    )


@pytest.mark.asyncio
async def test_status_maquina_de_estados(
    client: AsyncClient,
    admin: User,
    db: AsyncSession,
    auth_as: Callable[[User | None], None],
    monkeypatch,
):
    """Duas regras pra MESMA chave (máquina de estados): a transição escolhida
    depende da situação atual do pedido no Bling. Pedido em 'Em andamento' segue
    a regra 'Em andamento -> Entregue'; já em 'Entregue' não faz nada."""
    auth_as(admin)
    meli = {"order_status": "paid", "ship_status": "delivered"}
    chave = logistica_rules.assinatura_pt(meli)
    db.add_all(
        [
            # 21 = Em digitação (canônico desde 03/09/2026); 83965 = Enviado
            # Etiqueta (legado) — apelidos do mesmo estado "etiqueta enviada".
            SituacaoBling(id=21, nome="Em digitação"),
            SituacaoBling(id=83965, nome="Enviado Etiqueta"),
            SituacaoBling(id=15, nome="Em andamento"),
            SituacaoBling(id=83953, nome="Entregue"),
        ]
    )
    # Regra A: Em digitação (21) -> Em andamento. Regra B: Em andamento -> Entregue.
    for de, alvo in [("Em digitação", "Em andamento"), ("Em andamento", "Entregue")]:
        rs = await client.post(
            "/api/logistica/status",
            json={"status_plataforma": chave, "status_atual": de, "alterar_status_bling": alvo},
        )
        assert rs.status_code == 201, rs.text
    db.add(
        BlingOrder(bling_id=560, numero="99005", item_codigo="sku1", item_index=0, situacao="15")
    )
    await db.commit()
    rc = await client.post(
        "/api/logistica",
        json={"plataforma": "Mercado Livre", "pedido_bling": "99005", "meli_status": meli},
    )
    lid = rc.json()["id"]

    # Pedido em 15 (Em andamento): escolhe a regra B (Em andamento -> Entregue).
    fake = _FakeBling({"id": 560, "numero": 99005, "situacao": {"id": 15, "valor": 0}})

    async def _fake_client(session):
        return fake

    monkeypatch.setattr(logistica_bling, "_bling_client", _fake_client)
    rp = await client.post(f"/api/logistica/{lid}/alterar-status-bling/preview")
    assert rp.status_code == 200, rp.text
    body = rp.json()
    assert body["situacao_de"] == "Em andamento"
    assert body["situacao_alvo"] == "Entregue"
    assert body["aplicavel"] is True
    assert body["ja_no_alvo"] is False

    ra = await client.post(f"/api/logistica/{lid}/alterar-status-bling")
    assert ra.status_code == 200, ra.text
    assert fake.situacao_set == 83953

    # Agora o pedido está em 83953 (Entregue): nenhuma regra parte daí, mas é o
    # alvo da regra B -> ja_no_alvo, nada a fazer.
    fake.situacao_set = None
    fake._order["situacao"]["id"] = 83953
    rp2 = await client.post(f"/api/logistica/{lid}/alterar-status-bling/preview")
    assert rp2.status_code == 200, rp2.text
    assert rp2.json()["ja_no_alvo"] is True
    assert rp2.json()["aplicavel"] is False


@pytest.mark.asyncio
async def test_status_condicao_localizacao_so_nos_estados_que_lista(
    client: AsyncClient,
    admin: User,
    db: AsyncSession,
    auth_as: Callable[[User | None], None],
    monkeypatch,
):
    """Vinicius 16/10: regra com "Localização contém" decide só nos estados do
    Bling que ela lista; nos outros, a regra sem condição da chave vale. E no
    estado que ela lista, mesmo "não faz nada", a troca da normal não vale."""
    auth_as(admin)
    meli = {"order_status": "paid", "ship_status": "shipped"}
    chave = logistica_rules.assinatura_pt(meli)
    db.add_all(
        [
            SituacaoBling(id=15, nome="Em andamento"),
            SituacaoBling(id=83953, nome="Entregue"),
            SituacaoBling(id=83954, nome="Problemas"),
            SituacaoBling(id=12, nome="Cancelado"),
        ]
    )
    regras = [
        # Com condição: Em andamento → Problemas; em Problemas, só monitora.
        {"status_atual": "Em andamento", "alterar_status_bling": "Problemas",
         "localizacao_contem": "apreendido"},
        {"status_atual": "Problemas", "localizacao_contem": "apreendido", "monitoramento": True},
        # Normais: Em andamento → Entregue; Problemas → Cancelado.
        {"status_atual": "Em andamento", "alterar_status_bling": "Entregue"},
        {"status_atual": "Problemas", "alterar_status_bling": "Cancelado"},
    ]
    for regra in regras:
        rs = await client.post(
            "/api/logistica/status", json={"status_plataforma": chave, **regra}
        )
        assert rs.status_code == 201, rs.text
    db.add(
        BlingOrder(bling_id=561, numero="99006", item_codigo="sku1", item_index=0, situacao="15")
    )
    await db.commit()
    rc = await client.post(
        "/api/logistica",
        json={"plataforma": "Mercado Livre", "pedido_bling": "99006", "meli_status": meli,
              "localizacao": "Objeto apreendido por órgão de fiscalização"},
    )
    lid = rc.json()["id"]
    fake = _FakeBling({"id": 561, "numero": 99006, "situacao": {"id": 15, "valor": 0}})

    async def _fake_client(session):
        return fake

    monkeypatch.setattr(logistica_bling, "_bling_client", _fake_client)

    # Em andamento: a com condição manda → Problemas (não Entregue).
    rp = await client.post(f"/api/logistica/{lid}/alterar-status-bling/preview")
    assert rp.status_code == 200, rp.text
    assert rp.json()["situacao_alvo"] == "Problemas"
    assert rp.json()["aplicavel"] is True

    # Problemas: a com condição cobre (só monitora) → a troca pra Cancelado da
    # normal não vale.
    fake._order["situacao"]["id"] = 83954
    rp = await client.post(f"/api/logistica/{lid}/alterar-status-bling/preview")
    assert rp.status_code == 200, rp.text
    assert rp.json()["aplicavel"] is False

    # Sem a regra com condição pra Problemas, a normal volta a decidir → Cancelado.
    rs = await client.get("/api/logistica/status")
    so_monitora = next(
        x for x in rs.json()
        if x["status_atual"] == "Problemas" and x["localizacao_contem"]
    )
    rd = await client.delete(f"/api/logistica/status/{so_monitora['id']}")
    assert rd.status_code in (200, 204), rd.text
    rp = await client.post(f"/api/logistica/{lid}/alterar-status-bling/preview")
    assert rp.status_code == 200, rp.text
    assert rp.json()["situacao_alvo"] == "Cancelado"
    assert rp.json()["aplicavel"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("nome_regra", "situacao_pedido"),
    [("Em digitação", 83965), ("Enviado Etiqueta", 21)],
    ids=["regra-nova-pedido-legado", "regra-legada-pedido-canonico"],
)
async def test_status_apelidos_em_digitacao_e_enviado_etiqueta(
    client: AsyncClient,
    admin: User,
    db: AsyncSession,
    auth_as: Callable[[User | None], None],
    monkeypatch,
    nome_regra: str,
    situacao_pedido: int,
):
    """21 = Em digitação (canônico desde 03/09/2026) e 83965 = Enviado Etiqueta
    (legado) são o MESMO estado "etiqueta enviada": regra escrita com um nome
    casa pedido que está no outro, nos dois sentidos — os pedidos legados
    seguem a regra nova até drenarem."""
    auth_as(admin)
    meli = {"order_status": "paid", "ship_status": "delivered"}
    chave = logistica_rules.assinatura_pt(meli)
    db.add_all(
        [
            SituacaoBling(id=21, nome="Em digitação"),
            SituacaoBling(id=83965, nome="Enviado Etiqueta"),
            SituacaoBling(id=15, nome="Em andamento"),
        ]
    )
    rs = await client.post(
        "/api/logistica/status",
        json={
            "status_plataforma": chave,
            "status_atual": nome_regra,
            "alterar_status_bling": "Em andamento",
        },
    )
    assert rs.status_code == 201, rs.text
    db.add(
        BlingOrder(
            bling_id=561, numero="99006", item_codigo="sku1", item_index=0,
            situacao=str(situacao_pedido),
        )
    )
    await db.commit()
    rc = await client.post(
        "/api/logistica",
        json={"plataforma": "Mercado Livre", "pedido_bling": "99006", "meli_status": meli},
    )
    lid = rc.json()["id"]
    fake = _FakeBling(
        {"id": 561, "numero": 99006, "situacao": {"id": situacao_pedido, "valor": 0}}
    )

    async def _fake_client(session):
        return fake

    monkeypatch.setattr(logistica_bling, "_bling_client", _fake_client)
    rp = await client.post(f"/api/logistica/{lid}/alterar-status-bling/preview")
    assert rp.status_code == 200, rp.text
    body = rp.json()
    assert body["situacao_de"] == nome_regra
    assert body["situacao_alvo"] == "Em andamento"
    assert body["aplicavel"] is True
    assert body["ja_no_alvo"] is False

    ra = await client.post(f"/api/logistica/{lid}/alterar-status-bling")
    assert ra.status_code == 200, ra.text
    assert fake.situacao_set == 15


@pytest.mark.asyncio
@pytest.mark.parametrize("alvo", ["Em digitação", "Enviado Etiqueta"])
async def test_status_alvo_etiqueta_sempre_move_pra_21(
    client: AsyncClient,
    admin: User,
    db: AsyncSession,
    auth_as: Callable[[User | None], None],
    monkeypatch,
    alvo: str,
):
    """Quem MOVE o pedido manda sempre pra canônica 21 — mesmo a regra escrita
    com o apelido legado "Enviado Etiqueta"; o espelho local diz "Em digitação"."""
    auth_as(admin)
    meli = {"order_status": "paid", "ship_status": "delivered"}
    chave = logistica_rules.assinatura_pt(meli)
    db.add_all(
        [
            SituacaoBling(id=6, nome="Em aberto"),
            SituacaoBling(id=21, nome="Em digitação"),
            SituacaoBling(id=83965, nome="Enviado Etiqueta"),
        ]
    )
    rs = await client.post(
        "/api/logistica/status",
        json={
            "status_plataforma": chave,
            "status_atual": "Em aberto",
            "alterar_status_bling": alvo,
        },
    )
    assert rs.status_code == 201, rs.text
    db.add(
        BlingOrder(bling_id=562, numero="99007", item_codigo="sku1", item_index=0, situacao="6")
    )
    await db.commit()
    rc = await client.post(
        "/api/logistica",
        json={"plataforma": "Mercado Livre", "pedido_bling": "99007", "meli_status": meli},
    )
    lid = rc.json()["id"]
    fake = _FakeBling({"id": 562, "numero": 99007, "situacao": {"id": 6, "valor": 0}})

    async def _fake_client(session):
        return fake

    monkeypatch.setattr(logistica_bling, "_bling_client", _fake_client)
    ra = await client.post(f"/api/logistica/{lid}/alterar-status-bling")
    assert ra.status_code == 200, ra.text
    assert fake.situacao_set == 21  # nunca 83965
    rl = await client.get("/api/logistica?plataforma=ml")
    linha = next(x for x in rl.json() if x["id"] == lid)
    assert linha["status_bling"] == "Em digitação"


@pytest.mark.asyncio
async def test_status_preview_sem_regra_422(
    client: AsyncClient, admin: User, auth_as: Callable[[User | None], None]
):
    auth_as(admin)
    meli = {"order_status": "paid", "ship_status": "shipped"}
    rc = await client.post(
        "/api/logistica",
        json={"plataforma": "Mercado Livre", "pedido_bling": "77002", "meli_status": meli},
    )
    lid = rc.json()["id"]
    r = await client.post(f"/api/logistica/{lid}/alterar-status-bling/preview")
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "logistica_sem_status_bling"


@pytest.mark.asyncio
async def test_status_desconhecido_422(
    client: AsyncClient,
    admin: User,
    db: AsyncSession,
    auth_as: Callable[[User | None], None],
):
    auth_as(admin)
    meli = {"order_status": "paid", "ship_status": "delivered"}
    chave = logistica_rules.assinatura_pt(meli)
    # Regra pede um status que NÃO existe no catálogo situacao_bling.
    rs = await client.post(
        "/api/logistica/status",
        json={"status_plataforma": chave, "alterar_status_bling": "Status Inexistente"},
    )
    assert rs.status_code == 201, rs.text
    db.add(
        BlingOrder(bling_id=557, numero="99003", item_codigo="sku1", item_index=0, situacao="6")
    )
    await db.commit()
    rc = await client.post(
        "/api/logistica",
        json={"plataforma": "Mercado Livre", "pedido_bling": "99003", "meli_status": meli},
    )
    lid = rc.json()["id"]
    r = await client.post(f"/api/logistica/{lid}/alterar-status-bling/preview")
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "logistica_status_bling_desconhecido"


@pytest.mark.asyncio
async def test_status_aplicar_404(
    client: AsyncClient, admin: User, auth_as: Callable[[User | None], None]
):
    auth_as(admin)
    r = await client.post(f"/api/logistica/{uuid.uuid4()}/alterar-status-bling")
    assert r.status_code == 404
    assert r.json()["detail"]["code"] == "logistica_not_found"


class _MultiFakeBling:
    """Fake do Bling que resolve get_order/update por bling_id (pro lote)."""

    def __init__(self, orders: dict[int, dict]):
        self._orders = orders
        self.situacao_sets: list[tuple[int, int]] = []

    async def get_order(self, bling_id: int) -> dict:
        return self._orders[bling_id]

    async def update_order_situacao(self, bling_id: int, situacao_id: int) -> None:
        self.situacao_sets.append((bling_id, situacao_id))
        self._orders[bling_id]["situacao"]["id"] = situacao_id


@pytest.mark.asyncio
async def test_aplicar_status_em_lote(
    client: AsyncClient,
    admin: User,
    db: AsyncSession,
    auth_as: Callable[[User | None], None],
    monkeypatch,
):
    """O lote aplica a mudança de situação das linhas ML que casam uma regra:
    conta aplicados (mudou), pulados (já no alvo / fora do fluxo) e ignora as sem
    regra. Sincroniza o status_bling local de quem casa."""
    auth_as(admin)
    meli = {"order_status": "paid", "ship_status": "delivered"}
    chave = logistica_rules.assinatura_pt(meli)
    db.add_all(
        [
            SituacaoBling(id=15, nome="Em andamento"),
            SituacaoBling(id=83953, nome="Entregue"),
        ]
    )
    # Regra curinga (sem status_atual): de qualquer estado -> Entregue.
    rs = await client.post(
        "/api/logistica/status",
        json={"status_plataforma": chave, "alterar_status_bling": "Entregue"},
    )
    assert rs.status_code == 201, rs.text
    db.add_all(
        [
            BlingOrder(bling_id=561, numero="99010", item_codigo="s1", item_index=0, situacao="15"),
            BlingOrder(bling_id=562, numero="99011", item_codigo="s2", item_index=0, situacao="83953"),
        ]
    )
    await db.commit()
    # row1: casa, pedido em Em andamento -> aplica. row2: casa, já Entregue ->
    # pulado. row3: sem regra (outra assinatura) -> ignorado.
    ids = []
    for num, m in [
        ("99010", meli),
        ("99011", meli),
        ("99012", {"order_status": "paid", "ship_status": "shipped"}),
    ]:
        rc = await client.post(
            "/api/logistica",
            json={"plataforma": "Mercado Livre", "pedido_bling": num, "meli_status": m},
        )
        ids.append(rc.json()["id"])

    fake = _MultiFakeBling(
        {
            561: {"id": 561, "numero": 99010, "situacao": {"id": 15, "valor": 0}},
            562: {"id": 562, "numero": 99011, "situacao": {"id": 83953, "valor": 0}},
        }
    )

    async def _fake_client(session):
        return fake

    monkeypatch.setattr(logistica_bling, "_bling_client", _fake_client)

    out = await logistica_bling.aplicar_status_em_lote(db)
    assert out == {"aplicados": 1, "pulados": 1, "falhas": 0}
    assert fake.situacao_sets == [(561, 83953)]  # só a row1 mudou

    # A row1 teve o status_bling local sincronizado pro alvo aplicado.
    row1 = (
        await db.execute(select(Logistica).where(Logistica.pedido_bling == "99010"))
    ).scalar_one()
    assert row1.status_bling == "Entregue"


@pytest.mark.asyncio
async def test_aplicar_status_em_lote_inclui_shopee(
    client: AsyncClient,
    admin: User,
    db: AsyncSession,
    auth_as: Callable[[User | None], None],
    monkeypatch,
):
    """O lote também processa linhas Shopee: a chave usa a assinatura própria da
    Shopee (assinatura_para) e a transição no Bling se aplica igual ao ML."""
    auth_as(admin)
    meli = {"order_status": "COMPLETED"}
    chave = logistica_rules.assinatura_para("Shopee", meli)  # "Concluído"
    assert chave == "Concluído"
    db.add_all(
        [
            SituacaoBling(id=15, nome="Em andamento"),
            SituacaoBling(id=83953, nome="Entregue"),
        ]
    )
    rs = await client.post(
        "/api/logistica/status",
        json={
            "status_plataforma": chave,
            "plataforma": "Shopee",
            "alterar_status_bling": "Entregue",
        },
    )
    assert rs.status_code == 201, rs.text
    db.add(
        BlingOrder(bling_id=571, numero="98010", item_codigo="s1", item_index=0, situacao="15")
    )
    await db.commit()
    rc = await client.post(
        "/api/logistica",
        json={"plataforma": "Shopee", "pedido_bling": "98010", "meli_status": meli},
    )
    assert rc.status_code == 201, rc.text

    fake = _MultiFakeBling(
        {571: {"id": 571, "numero": 98010, "situacao": {"id": 15, "valor": 0}}}
    )

    async def _fake_client(session):
        return fake

    monkeypatch.setattr(logistica_bling, "_bling_client", _fake_client)

    out = await logistica_bling.aplicar_status_em_lote(db)
    assert out == {"aplicados": 1, "pulados": 0, "falhas": 0}
    assert fake.situacao_sets == [(571, 83953)]
    row = (
        await db.execute(select(Logistica).where(Logistica.pedido_bling == "98010"))
    ).scalar_one()
    assert row.status_bling == "Entregue"


class _FalhaFakeBling(_MultiFakeBling):
    """Como o _MultiFakeBling, mas o PATCH de situação de alguns pedidos
    devolve erro (o 400 real do Bling quando a transição é proibida)."""

    def __init__(self, orders: dict[int, dict], falham: set[int]):
        super().__init__(orders)
        self._falham = falham

    async def update_order_situacao(self, bling_id: int, situacao_id: int) -> None:
        if bling_id in self._falham:
            raise RuntimeError("400 Bad Request: transicao de situacao invalida")
        await super().update_order_situacao(bling_id, situacao_id)


@pytest.mark.asyncio
async def test_aplicar_status_em_lote_sobrevive_a_falha_de_uma_linha(
    client: AsyncClient,
    admin: User,
    db: AsyncSession,
    auth_as: Callable[[User | None], None],
    monkeypatch,
):
    """Regressão do incidente de 01-02/set: um 400 do Bling numa linha fazia o
    rollback expirar as instâncias ORM e o lote INTEIRO morria com
    MissingGreenlet — o cron de 5min nunca mais aplicava nada. Agora a falha é
    contada, logada e as demais linhas seguem sendo aplicadas."""
    auth_as(admin)
    meli = {"order_status": "paid", "ship_status": "delivered"}
    chave = logistica_rules.assinatura_pt(meli)
    db.add_all(
        [
            SituacaoBling(id=15, nome="Em andamento"),
            SituacaoBling(id=83953, nome="Entregue"),
        ]
    )
    rs = await client.post(
        "/api/logistica/status",
        json={"status_plataforma": chave, "alterar_status_bling": "Entregue"},
    )
    assert rs.status_code == 201, rs.text
    db.add_all(
        [
            BlingOrder(bling_id=581, numero="99020", item_codigo="s1", item_index=0, situacao="15"),
            BlingOrder(bling_id=582, numero="99021", item_codigo="s2", item_index=0, situacao="15"),
        ]
    )
    await db.commit()
    for num in ("99020", "99021"):
        rc = await client.post(
            "/api/logistica",
            json={"plataforma": "Mercado Livre", "pedido_bling": num, "meli_status": meli},
        )
        assert rc.status_code == 201, rc.text

    # As duas linhas casam a regra e precisam mudar 15 -> 83953, mas o Bling
    # recusa a transição do pedido 581.
    fake = _FalhaFakeBling(
        {
            581: {"id": 581, "numero": 99020, "situacao": {"id": 15, "valor": 0}},
            582: {"id": 582, "numero": 99021, "situacao": {"id": 15, "valor": 0}},
        },
        falham={581},
    )

    async def _fake_client(session):
        return fake

    monkeypatch.setattr(logistica_bling, "_bling_client", _fake_client)

    out = await logistica_bling.aplicar_status_em_lote(db)

    # Independente da ordem de processamento: a 581 falha, a 582 é aplicada.
    assert out == {"aplicados": 1, "pulados": 0, "falhas": 1}
    assert fake.situacao_sets == [(582, 83953)]
    row_ok = (
        await db.execute(select(Logistica).where(Logistica.pedido_bling == "99021"))
    ).scalar_one()
    assert row_ok.status_bling == "Entregue"


@pytest.mark.asyncio
async def test_recarregar_enfileira_job(
    client: AsyncClient, admin: User, auth_as: Callable[[User | None], None], monkeypatch
):
    """O endpoint só ENFILEIRA o job em background (não roda inline)."""
    auth_as(admin)
    calls: list[str] = []

    class _FakePool:
        async def enqueue_job(self, name: str, *a, **k) -> None:
            calls.append(name)

    async def _fake_pool():
        return _FakePool()

    import app.routers.logistica as lr

    # O motor vive na fila de marketplace desde 15/09 (não disputa com os syncs).
    monkeypatch.setattr(lr, "get_arq_marketplace_pool", _fake_pool)
    r = await client.post("/api/logistica/recarregar")
    assert r.status_code == 200, r.text
    assert r.json()["enqueued"] is True
    assert calls == ["logistica_recarregar"]


@pytest.mark.asyncio
async def test_sync_status_bling_row_espelha_bling_vivo(
    client: AsyncClient,
    admin: User,
    db: AsyncSession,
    auth_as: Callable[[User | None], None],
    monkeypatch,
):
    """O helper lê a situação VIVA do Bling e corrige o status_bling STALE do
    painel — independe de haver regra com Alterar Status Bling."""
    auth_as(admin)
    db.add(SituacaoBling(id=15, nome="Em andamento"))
    db.add(
        BlingOrder(bling_id=700, numero="88800", item_codigo="s1", item_index=0, situacao="83960")
    )
    await db.commit()
    rc = await client.post(
        "/api/logistica",
        json={"plataforma": "Mercado Livre", "pedido_bling": "88800", "status_bling": "Em aberto"},
    )
    assert rc.status_code == 201, rc.text

    fake = _MultiFakeBling({700: {"id": 700, "numero": 88800, "situacao": {"id": 15}}})

    async def _fake_client(session):
        return fake

    monkeypatch.setattr(logistica_bling, "_bling_client", _fake_client)

    row = (
        await db.execute(select(Logistica).where(Logistica.pedido_bling == "88800"))
    ).scalar_one()
    nome = await logistica_bling.sync_status_bling_row(db, row)
    await db.commit()
    assert nome == "Em andamento"
    assert row.status_bling == "Em andamento"


@pytest.mark.asyncio
async def test_sync_status_bling_row_best_effort_sem_pedido(
    db: AsyncSession, monkeypatch
):
    """Sem pedido_bling (ou sem integração) engole o BlingObsError e devolve
    None, sem tocar no status_bling."""
    row = Logistica(plataforma="Mercado Livre", status_bling="Em aberto")
    nome = await logistica_bling.sync_status_bling_row(db, row)
    assert nome is None
    assert row.status_bling == "Em aberto"


# ── motor rápido × sweeps (15/09) ─────────────────────────────────────────
#
# Eduardo: "não está atualizando 100% automático, tem que ficar atualizando
# na mão". Causa: o motor de 5 min fazia os 4 sweeps de pós-venda (todas as
# linhas de 45 dias) ANTES das pendentes — dezenas de minutos por rodada,
# morria em deploy e ficava na fila do worker default. Agora `recarregar_ml`
# é só o rápido e `sweeps_pos_venda` é o job irmão.


@pytest.mark.asyncio
async def test_recarregar_ml_nao_faz_sweeps(db: AsyncSession, monkeypatch):
    from app.services import (
        logistica_amazon,
        logistica_ingest,
        logistica_meli,
        logistica_shopee,
        logistica_tiktok,
    )

    async def _boom(session):  # sweep chamado = falha do teste
        raise AssertionError("sweep não pode rodar no motor rápido")

    for mod in (logistica_shopee, logistica_tiktok, logistica_meli, logistica_amazon):
        monkeypatch.setattr(mod, "sweep_pos_venda", _boom)

    chamadas: dict[str, list] = {"enrich": [], "aplicar": []}

    async def _enrich(session, *, ids, only_empty=False):
        chamadas["enrich"].append(list(ids))
        return {"seen": len(ids), "updated": 0, "skipped": 0, "failed": 0}

    async def _aplicar(session, ids):
        chamadas["aplicar"].append(list(ids))
        return {"aplicados": 0, "pulados": 0, "falhas": 0}

    async def _vazio(session, ids):
        return {}

    async def _nada(session):
        return {}

    for mod in (logistica_meli, logistica_shopee, logistica_tiktok, logistica_amazon):
        monkeypatch.setattr(mod, "enrich_recent", _enrich)
    monkeypatch.setattr(logistica_meli, "abrir_chamados_em_lote", _vazio)
    monkeypatch.setattr(logistica_bling, "enviar_threema_em_lote", _vazio)
    monkeypatch.setattr(logistica_bling, "aplicar_status_em_lote", _aplicar)
    monkeypatch.setattr(logistica_ingest, "_amazon_bling_best_effort", _nada)

    async def _sem_mudanca(session):  # SQL cru com schema fixo — fora do banco de teste
        return []

    async def _zero(session):
        return 0

    monkeypatch.setattr(logistica_ingest, "refresh_status_bling", _sem_mudanca)
    monkeypatch.setattr(logistica_ingest, "cleanup_finalizados", _zero)

    out = await logistica_ingest.recarregar_ml(db)
    assert "status_refresh" in out and "cleanup" in out
    assert len(chamadas["enrich"]) == 4 and len(chamadas["aplicar"]) == 1


@pytest.mark.asyncio
async def test_sweeps_pos_venda_so_enriquece_quem_mudou(db: AsyncSession, monkeypatch):
    from uuid import uuid4

    from app.services import (
        logistica_amazon,
        logistica_ingest,
        logistica_meli,
        logistica_shopee,
        logistica_tiktok,
    )

    mudou_shopee, mudou_ml = uuid4(), uuid4()

    def _sweep(ids):
        async def _f(session):
            return {"ids": list(ids), "visto": 1}
        return _f

    monkeypatch.setattr(logistica_shopee, "sweep_pos_venda", _sweep([mudou_shopee]))
    monkeypatch.setattr(logistica_tiktok, "sweep_pos_venda", _sweep([]))
    monkeypatch.setattr(logistica_meli, "sweep_pos_venda", _sweep([mudou_ml]))
    monkeypatch.setattr(logistica_amazon, "sweep_pos_venda", _sweep([]))

    visto: dict[str, list] = {}

    def _enrich_de(nome):
        async def _f(session, *, ids, only_empty=False):
            visto[nome] = list(ids)
            return {"seen": len(ids), "updated": len(ids), "skipped": 0, "failed": 0}
        return _f

    for nome, mod in (("ml", logistica_meli), ("shopee", logistica_shopee),
                      ("tiktok", logistica_tiktok), ("amazon", logistica_amazon)):
        monkeypatch.setattr(mod, "enrich_recent", _enrich_de(nome))
    aplicados: list = []

    async def _aplicar(session, ids):
        aplicados.extend(ids)
        return {"aplicados": 0, "pulados": 0, "falhas": 0}

    async def _vazio(session, ids):
        return {}

    async def _nada(session):
        return {}

    monkeypatch.setattr(logistica_meli, "abrir_chamados_em_lote", _vazio)
    monkeypatch.setattr(logistica_bling, "enviar_threema_em_lote", _vazio)
    monkeypatch.setattr(logistica_bling, "aplicar_status_em_lote", _aplicar)
    monkeypatch.setattr(logistica_ingest, "_amazon_bling_best_effort", _nada)

    out = await logistica_ingest.sweeps_pos_venda(db)
    assert out["sweep_shopee"] == 1 and out["sweep_ml"] == 1 and out["sweep_tiktok"] == 0
    assert visto == {"ml": [mudou_ml], "shopee": [mudou_shopee], "tiktok": [], "amazon": []}
    assert sorted(aplicados, key=str) == sorted([mudou_shopee, mudou_ml], key=str)

    # Nada mudou em nenhum sweep → não chama enrich nem executores.
    for mod in (logistica_shopee, logistica_tiktok, logistica_meli, logistica_amazon):
        monkeypatch.setattr(mod, "sweep_pos_venda", _sweep([]))
    visto.clear()
    out = await logistica_ingest.sweeps_pos_venda(db)
    assert visto == {} and "enrich_seen" not in out


# ── automação sempre de pé (Eduardo, 15/09) ───────────────────────────────


@pytest.mark.asyncio
async def test_sweeps_apenas_uma_plataforma(db: AsyncSession, monkeypatch):
    """Cada varredura roda sozinha (um cron por plataforma): as outras três
    não são nem consultadas."""
    from uuid import uuid4

    from app.services import (
        logistica_amazon,
        logistica_ingest,
        logistica_meli,
        logistica_shopee,
        logistica_tiktok,
    )

    chamadas: list[str] = []
    alvo_shopee = uuid4()

    def _sweep(nome, ids):
        async def _f(session):
            chamadas.append(nome)
            return {"ids": list(ids)}
        return _f

    monkeypatch.setattr(logistica_shopee, "sweep_pos_venda", _sweep("shopee", [alvo_shopee]))
    monkeypatch.setattr(logistica_tiktok, "sweep_pos_venda", _sweep("tiktok", []))
    monkeypatch.setattr(logistica_meli, "sweep_pos_venda", _sweep("ml", []))
    monkeypatch.setattr(logistica_amazon, "sweep_pos_venda", _sweep("amazon", []))

    vistos: dict[str, list] = {}

    def _enrich(nome):
        async def _f(session, *, ids, only_empty=False):
            vistos[nome] = list(ids)
            return {"seen": len(ids), "updated": 0, "skipped": 0, "failed": 0}
        return _f

    for nome, mod in (("ml", logistica_meli), ("shopee", logistica_shopee),
                      ("tiktok", logistica_tiktok), ("amazon", logistica_amazon)):
        monkeypatch.setattr(mod, "enrich_recent", _enrich(nome))

    async def _vazio(session, ids):
        return {}

    async def _aplicar(session, ids):
        return {"aplicados": 0, "pulados": 0, "falhas": 0}

    async def _nada(session):
        return {}

    monkeypatch.setattr(logistica_meli, "abrir_chamados_em_lote", _vazio)
    monkeypatch.setattr(logistica_bling, "enviar_threema_em_lote", _vazio)
    monkeypatch.setattr(logistica_bling, "aplicar_status_em_lote", _aplicar)
    monkeypatch.setattr(logistica_ingest, "_amazon_bling_best_effort", _nada)

    out = await logistica_ingest.sweeps_pos_venda(db, apenas="shopee")
    assert chamadas == ["shopee"]
    assert out["sweep_shopee"] == 1 and out["sweep_ml"] == 0
    assert vistos["shopee"] == [alvo_shopee] and vistos["ml"] == []

    with pytest.raises(ValueError):
        await logistica_ingest.sweeps_pos_venda(db, apenas="magalu")


@pytest.mark.asyncio
async def test_trava_com_heartbeat_solta_no_fim_e_barra_concorrente():
    """A trava vive pouco (TTL curto) mas se renova enquanto o job roda — worker
    morto em deploy não deixa a trava órfã barrando as rodadas seguintes."""
    from app import worker as w

    class _FakeRedis:
        def __init__(self):
            self.keys: dict[str, int] = {}
            self.expires: list[tuple[str, int]] = []

        async def set(self, key, val, *, nx=False, ex=None):
            if nx and key in self.keys:
                return None
            self.keys[key] = ex
            return True

        async def expire(self, key, ttl):
            self.expires.append((key, ttl))
            return True

        async def delete(self, key):
            self.keys.pop(key, None)
            return 1

    redis = _FakeRedis()
    async with w._trava_com_heartbeat(redis, "k", nome="t") as livre:
        assert livre is True
        assert redis.keys["k"] == w._LOCK_TTL_S
        # Segundo job no mesmo instante não entra.
        async with w._trava_com_heartbeat(redis, "k", nome="t2") as livre2:
            assert livre2 is False
    assert "k" not in redis.keys  # soltou no fim

    # Sem redis (testes/local) roda sem trava.
    async with w._trava_com_heartbeat(None, "k", nome="t") as livre:
        assert livre is True


@pytest.mark.asyncio
async def test_vigia_avisa_so_quando_passa_do_limite(db: AsyncSession, make_user, monkeypatch):
    """O vigia compara o carimbo do último sucesso com o limite; carimbo
    ausente ganha carência (marca a hora e não alerta). O sino vai pros
    admins num alerta ADM só (o Threema já saiu antes)."""
    from datetime import UTC, datetime, timedelta

    from app import worker as w
    from app.models import UserRole

    await make_user(role=UserRole.ADMIN, email="vigia-admin@davinci-test.com")

    agora = datetime.now(UTC)
    carimbos: dict[str, str] = {}
    vistos: dict[str, str] = {}

    class _FakeRedis:
        def _tabela(self, key):
            from app import worker as _w

            return carimbos if key == _w._LOGISTICA_OK_KEY else vistos

        async def hget(self, key, job):
            return self._tabela(key).get(job)

        async def hset(self, key, job, val):
            self._tabela(key)[job] = val
            return 1

    enviados: list[str] = []

    class _Th:
        def __init__(self, *args, **kwargs) -> None:
            """Aceita `contexto=` como o cliente de verdade (conversas separadas)."""

        async def send_to_all(self, texto, destinos):
            enviados.append(texto)
            return {"sent": destinos, "failed": []}

    alertas: list[dict] = []

    async def _emit(session, **kw):
        alertas.append(kw)
        return None

    # O aviso sai pelo núcleo do Cadastro (tarefa 16, F1); sem semente no banco
    # de teste vale a configuração antiga (o .env).
    from app.config import get_settings
    from app.services import threema, threema_envios

    threema_envios.limpar_cache()
    monkeypatch.setattr(threema, "ThreemaClient", _Th)
    monkeypatch.setattr(get_settings(), "nf_sem_estoque_threema_recipients", "ABCDEFGH")
    monkeypatch.setattr(w, "emit_alert", _emit)

    ctx = {"redis": _FakeRedis()}
    # 1ª passada: nenhum job rodou ainda → só marca a carência (NÃO finge
    # sucesso: carimbo de sucesso continua vazio).
    out = await w.logistica_vigia(ctx)
    assert out == {"ok": len(w._LOGISTICA_VIGIA_LIMITES_MIN)} and not enviados
    assert carimbos == {} and set(vistos) == set(w._LOGISTICA_VIGIA_LIMITES_MIN)

    # 2ª passada logo em seguida: ainda dentro da carência → nada.
    out = await w.logistica_vigia(ctx)
    assert out["ok"] and not enviados

    # Job que NUNCA concluiu, visto há mais tempo que o limite → avisa.
    vistos["recarregar"] = str(int((agora - timedelta(minutes=45)).timestamp()))
    out = await w.logistica_vigia(ctx)
    assert out["atrasados"] == 1 and "NUNCA concluiu" in enviados[-1]
    enviados.clear()
    alertas.clear()

    # Depois que roda, passa a valer o carimbo de sucesso.
    carimbos["recarregar"] = str(int(agora.timestamp()))
    out = await w.logistica_vigia(ctx)
    assert out["ok"] and not enviados

    # Motor parado há 40 min (limite 20) → avisa uma vez.
    carimbos["recarregar"] = str(int((agora - timedelta(minutes=40)).timestamp()))
    out = await w.logistica_vigia(ctx)
    assert out["atrasados"] == 1
    assert enviados and "recarregar" in enviados[0] and "Logística" in enviados[0]
    assert alertas and alertas[0]["dedupe_key"].startswith("logistica_vigia:")
    # M-19 (23/11/2026): UM alerta ADM, que todo administrador vê.
    assert [(a["escopo"], a.get("user_id")) for a in alertas] == [("adm", None)]


@pytest.mark.asyncio
async def test_sweep_ml_nao_marca_pedido_em_transito(db: AsyncSession, make_user, monkeypatch):
    """A tag `not_delivered` do ML existe em TODO pedido ainda não entregue —
    inclusive em trânsito. Antes, comparar com ship_status != not_delivered
    marcava esses pedidos como "mudou" a cada rodada, para sempre (343 de
    2.037 por passada). Agora ela só conta quando contradiz o local
    ("entregue" que voltou a não-entregue)."""
    from datetime import UTC, datetime

    from app.models import Integration, IntegrationPlatform
    from app.security.cipher import encrypt_json
    from app.services import logistica_meli as meli_svc

    dono = await make_user(email="sweep-ml@davinci-test.com")
    integ = Integration(
        platform=IntegrationPlatform.ML, name="conta-teste", status="active",
        credentials=encrypt_json({"access_token": "x", "user_id": "1"}),
        user_id=dono.id,
    )
    db.add(integ)

    def _linha(numero: str, ship: str) -> Logistica:
        return Logistica(
            pedido_bling=numero, pedido_marketplace=f"MLB{numero}", plataforma="Mercado Livre",
            conta="conta-teste", data=datetime.now(UTC).date(),
            meli_status={"order_status": "paid", "ship_status": ship},
        )

    # 3 em trânsito (não podem ser marcados) + 1 entregue de verdade (deve ser)
    # + 1 reversão (estava entregue e o ML diz não-entregue → deve ser).
    em_transito = [_linha("9001", "shipped"), _linha("9002", "ready_to_ship"),
                   _linha("9003", "pending")]
    entrega_tardia = _linha("9004", "shipped")
    reversao = _linha("9005", "delivered")
    for linha in [*em_transito, entrega_tardia, reversao]:
        db.add(linha)
    await db.commit()

    async def _integ(session, conta):
        return integ

    class _FakeClient:
        async def search_orders_updated(self, *, seller_id, date_from, date_to, limit, offset):
            if offset:
                return {"results": [], "paging": {"total": 5}}
            return {"results": [
                # em trânsito: a tag not_delivered vem em TODOS, como o ML faz
                {"id": "MLB9001", "status": "paid", "tags": ["not_delivered", "paid"]},
                {"id": "MLB9002", "status": "paid", "tags": ["not_delivered", "paid"]},
                {"id": "MLB9003", "status": "paid", "tags": ["not_delivered", "paid"]},
                {"id": "MLB9004", "status": "paid", "tags": ["delivered", "paid"]},
                {"id": "MLB9005", "status": "paid", "tags": ["not_delivered", "paid"]},
            ], "paging": {"total": 5}}

        async def buscar_reclamacoes(self, *, status, offset, limit, sort=None):
            return {"data": [], "paging": {"total": 0}}

    monkeypatch.setattr(meli_svc, "_ml_integration_for_conta", _integ)
    monkeypatch.setattr(meli_svc, "_build_ml_client", lambda session, integ: _FakeClient())
    monkeypatch.setattr(
        meli_svc, "decrypt_json", lambda _c: {"access_token": "x", "user_id": "1"}
    )

    out = await meli_svc.sweep_pos_venda(db)
    marcados = {str(i) for i in out["ids"]}
    assert str(entrega_tardia.id) in marcados, "entrega tardia tem que ser pega"
    assert str(reversao.id) in marcados, "reversão (entregue → não entregue) tem que ser pega"
    for linha in em_transito:
        assert str(linha.id) not in marcados, "pedido em trânsito NÃO pode ser marcado"
    assert out["hits"] == 2


@pytest.mark.asyncio
async def test_sweep_ml_marca_reclamacao_que_mexeu_depois_da_leitura(
    db: AsyncSession, make_user, monkeypatch
):
    """08/10, 294515: "Pago | Entregue" escondido, lido em 17/09; o comprador
    devolveu e a mediação abriu em 06/10 — o pedido segue "pago" com a tag
    "delivered", então a busca de pedidos não via nada e só o ⟳ trazia o
    status certo. A varredura agora lê as reclamações e marca a linha cuja
    reclamação mexeu DEPOIS da última leitura — inclusive a de pack (a
    reclamação vem pelo order; a linha guarda o pack)."""
    from datetime import UTC, datetime, timedelta

    from app.models import Integration, IntegrationPlatform
    from app.security.cipher import encrypt_json
    from app.services import logistica_meli as meli_svc

    dono = await make_user(email="sweep-ml-claim@davinci-test.com")
    integ = Integration(
        platform=IntegrationPlatform.ML, name="conta-claim", status="active",
        credentials=encrypt_json({"access_token": "x", "user_id": "1"}),
        user_id=dono.id,
    )
    db.add(integ)

    agora = datetime.now(UTC)
    lido = agora - timedelta(days=20)

    def _linha(numero: str, pedido: str, lido_em: datetime | None) -> Logistica:
        return Logistica(
            pedido_bling=numero, pedido_marketplace=pedido, plataforma="Mercado Livre",
            conta="conta-claim", data=agora.date() - timedelta(days=30),
            meli_status={"order_status": "paid", "ship_status": "delivered"},
            status_lido_em=lido_em,
        )

    mediacao_nova = _linha("9101", "2001", lido)  # mexeu depois da leitura
    ja_lida = _linha("9102", "2002", agora)  # lida depois da última mexida
    encerrada = _linha("9103", "2003", lido)  # mediação fechada a nosso favor
    de_pack = _linha("9104", "PACK9", lido)  # pack: reclamação vem pelo order
    pack_fora_search = _linha("9105", "PACK8", lido)  # pack só via GET do pedido
    sem_reclamacao = _linha("9106", "2006", lido)
    for linha in [mediacao_nova, ja_lida, encerrada, de_pack, pack_fora_search, sem_reclamacao]:
        db.add(linha)
    await db.commit()

    def _iso(d: datetime) -> str:
        return d.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000-00:00")

    dois_dias = _iso(agora - timedelta(days=2))
    pedidos_lidos: list[str] = []

    class _FakeClient:
        async def search_orders_updated(self, *, seller_id, date_from, date_to, limit, offset):
            # Pedido com reclamação continua "pago" + "delivered": sem sinal aqui.
            return {"results": [
                {"id": "2001", "status": "paid", "tags": ["delivered"]},
                {"id": "3004", "pack_id": "PACK9", "status": "paid", "tags": ["delivered"]},
            ], "paging": {"total": 2}}

        async def buscar_reclamacoes(self, *, status, offset, limit, sort=None):
            if offset:
                return {"data": [], "paging": {"total": 0}}
            if status == "opened":
                return {"data": [
                    {"id": 1, "resource": "order", "resource_id": 2001,
                     "date_created": dois_dias, "last_updated": dois_dias},
                    {"id": 2, "resource": "order", "resource_id": "2002",
                     "date_created": dois_dias, "last_updated": dois_dias},
                    {"id": 4, "resource": "order", "resource_id": "3004",
                     "date_created": dois_dias, "last_updated": dois_dias},
                    {"id": 5, "resource": "order", "resource_id": "3005",
                     "date_created": dois_dias, "last_updated": dois_dias},
                    # pedido de outra conta/fora da janela: nunca vira linha
                    {"id": 7, "resource": "order", "resource_id": "7777",
                     "date_created": _iso(agora - timedelta(days=90)),
                     "last_updated": dois_dias},
                ]}
            return {"data": [
                {"id": 3, "resource": "order", "resource_id": "2003",
                 "date_created": dois_dias, "last_updated": dois_dias},
                # encerrada há mais de 15 dias: fora da janela, para a paginação
                {"id": 6, "resource": "order", "resource_id": "2006",
                 "date_created": _iso(agora - timedelta(days=40)),
                 "last_updated": _iso(agora - timedelta(days=16))},
            ]}

        async def get_order(self, order_id):
            pedidos_lidos.append(order_id)
            return {"id": order_id, "pack_id": "PACK8" if order_id == "3005" else None}

    async def _integ(session, conta):
        return integ

    monkeypatch.setattr(meli_svc, "_ml_integration_for_conta", _integ)
    monkeypatch.setattr(meli_svc, "_build_ml_client", lambda session, integ: _FakeClient())
    monkeypatch.setattr(
        meli_svc, "decrypt_json", lambda _c: {"access_token": "x", "user_id": "1"}
    )
    monkeypatch.setattr(meli_svc, "_PACK_DO_PEDIDO", {})

    out = await meli_svc.sweep_pos_venda(db)
    marcados = {str(i) for i in out["ids"]}
    assert str(mediacao_nova.id) in marcados, "mediação aberta depois da leitura"
    assert str(encerrada.id) in marcados, "mediação encerrada depois da leitura"
    assert str(de_pack.id) in marcados, "pack casado pelo search de pedidos"
    assert str(pack_fora_search.id) in marcados, "pack casado pelo GET do pedido"
    assert str(ja_lida.id) not in marcados, "lida depois da mexida: nada a fazer"
    assert str(sem_reclamacao.id) not in marcados
    assert out["reclamacoes"] == 4
    # Só o pedido que não casou e cuja reclamação é da janela foi lido no ML.
    assert pedidos_lidos == ["3005"]

    # Segunda rodada: o pack já está no cache — não lê o pedido de novo.
    await meli_svc.sweep_pos_venda(db)
    assert pedidos_lidos == ["3005"]


# ── 07/10: Correios do painel fora da varredura + varredura que o deploy matou ──
#
# Vinicius: "teve dois casos hoje que eu precisei apertar no recarregar, o
# status da plataforma e a localização estavam errados".


@pytest.mark.asyncio
async def test_motor_le_correios_do_painel_fora_da_varredura(db: AsyncSession, monkeypatch):
    """Pacote dos Correios no painel que a varredura do 17track não cobre (ML
    cancelado/apreendido) é lido pelo motor; o que a varredura já cobre, o lido
    há pouco e o que não é Correios ficam de fora."""
    from datetime import UTC, datetime, timedelta

    from app.services import logistica_ingest, logistica_track_sync

    agora = datetime.now(UTC)
    apreendido = Logistica(
        plataforma="Mercado Livre", pedido_bling="291963", rastreio="AD830343173BR",
        status_bling="Cancelado", rastreio_lido_em=agora - timedelta(days=5),
    )
    em_andamento = Logistica(
        plataforma="Mercado Livre", pedido_bling="300001", rastreio="AD000000001BR",
        status_bling="Em andamento",
    )
    lido_agora = Logistica(
        plataforma="Mercado Livre", pedido_bling="291809", rastreio="AD828496989BR",
        status_bling="Cancelado", rastreio_lido_em=agora - timedelta(minutes=10),
    )
    spx = Logistica(plataforma="Shopee", pedido_bling="296423", rastreio="BR2661950281729")
    db.add_all([apreendido, em_andamento, lido_agora, spx])
    await db.commit()

    pedidos_lidos: list[list[str]] = []

    async def _run(session, *, pedidos=None, puxar=True):
        pedidos_lidos.append(list(pedidos or []))
        return {}

    monkeypatch.setattr(logistica_track_sync, "run", _run)

    ids = [apreendido.id, em_andamento.id, lido_agora.id, spx.id]
    assert await logistica_ingest.ler_correios_do_painel(db, ids) == 1
    assert pedidos_lidos == [["291963"]]

    # Nada no painel → nem consulta.
    assert await logistica_ingest.ler_correios_do_painel(db, []) == 0
    assert len(pedidos_lidos) == 1


@pytest.mark.asyncio
async def test_sweeps_em_dia_repoe_so_a_atrasada(monkeypatch):
    """No startup do worker, a varredura cujo último sucesso passou do limite
    (morta pelo deploy) roda de novo; a que está em dia não."""
    from datetime import UTC, datetime, timedelta

    from app import worker as w

    agora = datetime.now(UTC)
    carimbos = {
        "sweep:shopee": str(int((agora - timedelta(minutes=120)).timestamp())),  # morta no deploy
        "sweep:tiktok": str(int((agora - timedelta(minutes=10)).timestamp())),
        "sweep:ml": str(int((agora - timedelta(minutes=20)).timestamp())),
        # amazon sem carimbo (redis novo) → roda
    }

    class _FakeRedis:
        async def hget(self, key, job):
            assert key == w._LOGISTICA_OK_KEY
            return carimbos.get(job)

    rodou: list[str] = []

    async def _sweep(ctx, plataforma):
        rodou.append(plataforma)
        return {}

    monkeypatch.setattr(w, "_sweep_de", _sweep)
    out = await w.logistica_sweeps_em_dia({"redis": _FakeRedis()})
    assert rodou == ["shopee", "amazon"]
    assert out == {"shopee": 1, "amazon": 1}
