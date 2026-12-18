"""Reembolso ao cliente pela conversa do Atendimento (Novos procedimentos 3/6, 17/11/2026).

As decisões do dono de 17/11/2026, rota a rota (`routers/atendimento_reembolso.py`):

- o bloco da aba Pedido (GET) traz o pedido da PRÓPRIA conversa — a conta no
  formato da tela Reembolso ("Shopee ATV"), o valor pago —, os reembolsos que o
  pedido já tem (qualquer tipo, com a situação) e se a pessoa lança;
- quem lança: quem responde a conversa (loja no escopo dela) E é ADM ou tem
  `reembolso.edit`; fora das lojas dela, 404;
- o limite do ADM: > R$ 100, > 25% do pago ou o valor inteiro → "Aguardando
  ADM", que não pode ser Finalizado (nem pela tela Reembolso); ADM que lança já
  aprova; só ADM aprova;
- a plataforma já reembolsou (a fonte da aba: a devolução com reembolso pago) →
  só ADM lança;
- os dados do Pix vão cifrados, só ADM vê (aqui e na tela Reembolso), nunca no
  export; "outro" pede o detalhe; Pix pede os dados;
- a margem continua como hoje: o lançado nasce em aberto e só o Finalizado vai
  para `bling_orders.reembolso`.

Com a trava da fase de observação LIGADA (`SO_ADMIN`, como em produção) e o
admin dos testes FORA da lista de quem mexe na caixa (o ADM que paga não está
nela).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.routing import APIRoute
from sqlalchemy import select, text

from app.config import get_settings
from app.historico import nomes as historico_nomes
from app.main import app
from app.models import (
    AtendimentoCanal,
    AtendimentoConversa,
    AtendimentoReclamacao,
    BlingOrder,
    Company,
    Integration,
    IntegrationPlatform,
    Marketplace,
    Refund,
    Store,
    StoreInfo,
    User,
    UserRole,
)
from app.routers import atendimento as rota
from app.security.cipher import encrypt_json
from app.services import reembolso_cliente as regras
from app.services.atendimento import gravar
from app.services.atendimento import reembolso_conversa as conversa_svc
from tests.lojas_da_pessoa import dar_lojas

# M-959: a Caixa do Atendimento pelo grupo.
CAIXA = {"atendimento_caixa": {"view": True}}

URL = "/api/atendimento"
DONO = "dono-da-caixa@davinci-test.com"
PEDIDO_MKT = "251101REEMB01"
PEDIDO_BLING = "300001"
LOJA_BLING = "204455"
PIX = "Chave 11999990000 - Banco Teste - Maria Compradora"
REEMBOLSO_EDIT = {"reembolso": {"view": True, "edit": True}, **CAIXA}


@pytest.fixture(autouse=True)
def _fase_de_observacao(monkeypatch):
    """Como em produção: trava ligada; nada de leitura nem IA de verdade."""
    monkeypatch.setattr(rota, "SO_ADMIN", True)
    s = get_settings()
    monkeypatch.setattr(s, "atendimento_usuarios", DONO)
    for nome in (
        "atendimento_leitura_ativa",
        "atendimento_ia_ativa",
        "atendimento_envio_ativo",
        "atendimento_auto_ativo",
        "atendimento_simulador",
        "atendimento_alerta_prazos",
    ):
        monkeypatch.setattr(s, nome, False)
    return s


# ─────────────── fábrica ───────────────


async def _loja(
    db, dono: User, *, plataforma: str = "shopee"
) -> tuple[Integration, AtendimentoCanal]:
    integ = Integration(
        user_id=dono.id,
        platform=IntegrationPlatform(plataforma),
        name=f"loja-{uuid4().hex[:6]}",
        credentials=encrypt_json({"access_token": "t"}),
    )
    db.add(integ)
    await db.flush()
    canal = AtendimentoCanal(
        integration_id=integ.id, plataforma=plataforma, canal="chat", modo="observar", status="ok"
    )
    db.add(canal)
    await db.commit()
    return integ, canal


async def _conversa(
    db,
    integ: Integration,
    canal: AtendimentoCanal,
    *,
    plataforma: str = "shopee",
    pedido: str | None = PEDIDO_MKT,
    retrato: dict | None = None,
):
    conversa, _ = await gravar.upsert_conversa(
        db,
        canal=canal,
        integration=integ,
        plataforma=plataforma,
        canal_nome="chat",
        externo_id=f"chat-{uuid4().hex[:8]}",
        pedido_marketplace=pedido,
        comprador_nome="Comprador",
    )
    if retrato is not None:
        conversa.dados = {**(conversa.dados or {}), "pedido_mkt": retrato}
    await db.commit()
    return conversa


def _retrato(valor_pago: float | None = 200.0, *, status: str = "COMPLETED") -> dict:
    return {
        "fonte": "shopee",
        "pedido": PEDIDO_MKT,
        "status": status,
        "status_texto": "Concluído" if status == "COMPLETED" else "Cancelado",
        "pago_em": "2026-11-10T10:00:00+00:00",
        "total": valor_pago,
        "valor_pago": valor_pago,
        "itens": [],
    }


async def _pedido_no_bling(
    db, dono: User, *, total: float = 200.0, numero: str = PEDIDO_BLING, loja: str = LOJA_BLING
) -> None:
    """O pedido no espelho do Bling e a loja dele: `stores` ("Shopee ATV") e a ficha."""
    db.add(
        BlingOrder(
            numero=numero,
            numeroloja=PEDIDO_MKT,
            bling_id=777001,
            data=datetime(2026, 11, 10, 12, 0, tzinfo=UTC),
            total=total,
            situacao="9",
            loja=loja,
            item_index=0,
            item_codigo="SKU-1",
        )
    )
    empresa = Company(razao_social="Empresa Reembolso LTDA", apelido="Empresa Reembolso")
    db.add(empresa)
    await db.flush()
    db.add(
        Store(
            company_id=empresa.id,
            marketplace=Marketplace.SHOPEE,
            apelido_override="Shopee ATV",
            bling_store_id=int(loja),
        )
    )
    db.add(StoreInfo(user_id=dono.id, platform="shopee", account_name="atv", bling_store_id=loja))
    await db.commit()


@pytest.fixture
async def cenario(db, make_user):
    """Loja Shopee, a conversa do pedido (pago R$ 200) e o pedido no Bling."""
    dono = await make_user(email=DONO, role=UserRole.ADMIN)
    integ, canal = await _loja(db, dono)
    conversa = await _conversa(db, integ, canal, retrato=_retrato())
    await _pedido_no_bling(db, dono)
    return {"dono": dono, "integ": integ, "canal": canal, "conversa": conversa}


@pytest.fixture
async def adm(make_user) -> User:
    """Admin FORA da lista de quem mexe na caixa (como quem paga)."""
    return await make_user(role=UserRole.ADMIN)


@pytest.fixture
async def equipe(db, make_user, cenario) -> User:
    """Da equipe do atendimento: a loja da conversa e `reembolso.edit`."""
    u = await make_user(permissions=REEMBOLSO_EDIT)
    u.name = "Atendente Teste"
    await db.commit()
    await dar_lojas(db, u, cenario["integ"])
    return u


async def _reembolso_no_bling(db) -> float:
    """`bling_orders.reembolso` do pedido (a margem do Bling: só os finalizados)."""
    valor = await db.scalar(
        select(BlingOrder.reembolso)
        .where(BlingOrder.numero == PEDIDO_BLING)
        .execution_options(populate_existing=True)
    )
    return float(valor or 0.0)


def _url(conversa) -> str:
    return f"{URL}/conversas/{conversa.id}/reembolsos"


def _corpo(valor: float = 30.0, **extra) -> dict:
    return {"valor": valor, "motivo": "defeito_avaria", "forma": "cupom", **extra}


async def _refunds(db) -> list[Refund]:
    """As linhas como estão no banco agora (a API grava em outra sessão)."""
    return list(
        (
            await db.execute(
                select(Refund).order_by(Refund.created_at).execution_options(populate_existing=True)
            )
        ).scalars()
    )


# ─────────────── as regras puras ───────────────


@pytest.mark.parametrize(
    ("valor", "pago", "precisa"),
    [
        (30.00, 200.00, False),  # 15% e abaixo de R$ 100
        (50.00, 200.00, False),  # exatamente 25%: não passa de 25%
        (50.01, 200.00, True),  # passa de 25%
        (100.00, 1000.00, False),  # exatamente R$ 100: não passa de R$ 100
        (100.01, 1000.00, True),  # passa de R$ 100
        (20.00, 20.00, True),  # o valor inteiro
        (10.00, None, True),  # sem o valor pago: o ADM confere
        (10.00, 0.0, True),  # pago zerado: idem
    ],
)
def test_limite_do_adm(valor, pago, precisa):
    pago_c = regras.centavos(pago) if pago is not None else None
    assert regras.requer_aprovacao(regras.centavos(valor), pago_c) is precisa


def test_situacao_e_centavos():
    class R:
        def __init__(self, conferido, requer, aprovado_em):
            self.conferido, self.requer_aprovacao, self.aprovado_em = conferido, requer, aprovado_em

    agora = datetime.now(UTC)
    assert regras.situacao(R(False, True, None)) == "aguardando_adm"
    assert regras.situacao(R(False, True, agora)) == "em_aberto"
    assert regras.situacao(R(False, False, None)) == "em_aberto"
    assert regras.situacao(R(True, False, None)) == "finalizado"
    # As linhas antigas (sem a coluna preenchida no objeto novo) são "em aberto".
    assert regras.situacao(R(False, None, None)) == "em_aberto"
    assert regras.centavos(10.005) == 1001
    assert regras.centavos("12,5") is None
    assert regras.centavos(None) is None


def test_pix_cifrado_e_legivel_so_com_a_chave():
    cifra = regras.proteger_dados_pagamento(f"  {PIX}  ")
    assert cifra and PIX not in cifra
    assert regras.ler_dados_pagamento(cifra) == PIX
    assert regras.proteger_dados_pagamento("   ") is None
    # A cifra que não abre volta None (e o log só leva o id).
    assert regras.ler_dados_pagamento("não-é-cifra") is None


def _reclamacao(plataforma: str, status: str | None, **kw) -> AtendimentoReclamacao:
    return AtendimentoReclamacao(
        plataforma=plataforma,
        externo_id=uuid4().hex,
        tipo=kw.pop("tipo", "devolucao"),
        status=status,
        pedido_marketplace=kw.pop("pedido", PEDIDO_MKT),
        dados=kw.pop("dados", {}),
        encerrada_em=kw.pop("encerrada_em", None),
        **kw,
    )


def test_quando_a_plataforma_ja_reembolsou():
    sim = conversa_svc.reembolso_da_reclamacao
    assert sim(_reclamacao("shopee", "REFUND_PAID"))
    assert sim(_reclamacao("shopee", "ACCEPTED"))
    assert sim(_reclamacao("shopee", "PROCESSING")) is None
    assert sim(_reclamacao("shopee", "CANCELLED")) is None
    assert sim(_reclamacao("tiktok", "RETURN_OR_REFUND_REQUEST_COMPLETE"))
    assert sim(_reclamacao("tiktok", "BUYER_SHIPPED_ITEM")) is None
    # ML: a devolução com o dinheiro devolvido, ou encerrada a favor do comprador.
    assert sim(_reclamacao("ml", "closed", dados={"devolucao": {"status_dinheiro": "refunded"}}))
    encerrada = datetime.now(UTC)
    assert sim(
        _reclamacao(
            "ml",
            "closed",
            tipo="mediacao",
            encerrada_em=encerrada,
            dados={"resolucao": {"motivo": "coverage_decision", "beneficiado": ["complainant"]}},
        )
    )
    assert (
        sim(
            _reclamacao(
                "ml",
                "closed",
                tipo="mediacao",
                encerrada_em=encerrada,
                dados={"resolucao": {"motivo": "no_bpp", "beneficiado": ["respondent"]}},
            )
        )
        is None
    )
    assert (
        sim(_reclamacao("ml", "opened", dados={"devolucao": {"status_dinheiro": "retained"}}))
        is None
    )
    # O pedido cancelado na plataforma DEPOIS de pago (o status do retrato da aba).
    assert conversa_svc.reembolso_do_retrato("shopee", _retrato(status="CANCELLED"))
    assert conversa_svc.reembolso_do_retrato("shopee", _retrato()) is None
    assert (
        conversa_svc.reembolso_do_retrato(
            "shopee", {**_retrato(status="CANCELLED"), "pago_em": None, "valor_pago": None}
        )
        is None
    )
    assert conversa_svc.reembolso_do_retrato("ml", {"status": "cancelled", "valor_pago": 50})


# ─────────────── a trava da caixa ───────────────


def test_rotas_novas_na_trava_e_na_lista_de_quem_responde():
    novas = [
        r
        for r in app.routes
        if isinstance(r, APIRoute) and "reembolso" in r.path and r.path.startswith(URL + "/")
    ]
    moldes = {(m, r.path) for r in novas for m in r.methods}
    assert moldes == {
        ("GET", f"{URL}/conversas/{{conversa_id}}/reembolsos"),
        ("POST", f"{URL}/conversas/{{conversa_id}}/reembolsos"),
        ("POST", f"{URL}/reembolsos/{{refund_id}}/aprovar"),
    }
    for r in novas:
        assert rota._so_admin in [d.call for d in r.dependant.dependencies], r.path
    assert ("POST", f"{URL}/conversas/{{conversa_id}}/reembolsos") in rota.ROTAS_DE_QUEM_RESPONDE
    assert ("POST", f"{URL}/reembolsos/{{refund_id}}/aprovar") in rota.ROTAS_DE_QUEM_RESPONDE
    # O corpo do POST (os dados do Pix) nunca vai para o Histórico.
    assert historico_nomes.SEM_CORPO.search(f"{URL}/conversas/{uuid4()}/reembolsos")


@pytest.mark.parametrize("quem", ["comum_sem_permissao", "admin_fora_da_lista"])
async def test_quem_so_le_passa_da_trava_e_cai_na_rota(client, make_user, auth_as, quem):
    u = await make_user(
        role=UserRole.ADMIN if quem == "admin_fora_da_lista" else UserRole.USER, permissions=CAIXA
    )
    auth_as(u)
    falsa = uuid4()
    for metodo, caminho in (
        ("GET", f"{URL}/conversas/{falsa}/reembolsos"),
        ("POST", f"{URL}/conversas/{falsa}/reembolsos"),
        ("POST", f"{URL}/reembolsos/{falsa}/aprovar"),
    ):
        r = await client.request(metodo, caminho)
        assert r.status_code not in (401, 403), (metodo, caminho, r.status_code, r.text)
    # O Direct do Instagram não tem pedido: o bloco vazio, sem 404.
    r = await client.get(f"{URL}/conversas/ig:{uuid4()}/reembolsos")
    assert r.status_code == 200
    assert r.json()["pedido"] is None and r.json()["pode_lancar"] is False


# ─────────────── o bloco (GET) ───────────────


async def test_bloco_traz_o_pedido_da_conversa(client, auth_as, cenario, equipe):
    auth_as(equipe)
    r = await client.get(_url(cenario["conversa"]))
    assert r.status_code == 200, r.text
    assert r.json() == {
        "pedido": {
            "bling": PEDIDO_BLING,
            "marketplace": PEDIDO_MKT,
            "plataforma": "shopee",
            "conta": "Shopee ATV",
            "valor_pago": 200.0,
        },
        "plataforma_reembolsou": False,
        "plataforma_detalhe": None,
        "limite": {"valor": 100, "pct": 25},
        "pode_lancar": True,
        "motivo_bloqueio": None,
        "pode_aprovar": False,
        "itens": [],
    }


async def test_conversa_de_outra_loja_e_404(client, db, make_user, auth_as, cenario):
    de_fora = await make_user(permissions=REEMBOLSO_EDIT)
    outra_integ, _ = await _loja(db, cenario["dono"])
    await dar_lojas(db, de_fora, outra_integ)
    auth_as(de_fora)
    assert (await client.get(_url(cenario["conversa"]))).status_code == 404
    r = await client.post(_url(cenario["conversa"]), json=_corpo())
    assert r.status_code == 404
    assert await _refunds(db) == []


async def test_sem_reembolso_edit_nao_lanca(client, db, make_user, auth_as, cenario):
    so_ve = await make_user(permissions={"reembolso": {"view": True}, **CAIXA})
    await dar_lojas(db, so_ve, cenario["integ"])
    auth_as(so_ve)
    bloco = (await client.get(_url(cenario["conversa"]))).json()
    assert bloco["pode_lancar"] is False
    assert bloco["motivo_bloqueio"] == conversa_svc.SEM_PERMISSAO
    r = await client.post(_url(cenario["conversa"]), json=_corpo())
    assert r.status_code == 403
    assert r.json()["detail"]["code"] == "sem_permissao"
    assert await _refunds(db) == []


async def test_conversa_sem_pedido_e_sem_bling(client, db, auth_as, cenario, equipe):
    auth_as(equipe)
    sem = await _conversa(db, cenario["integ"], cenario["canal"], pedido=None)
    bloco = (await client.get(_url(sem))).json()
    assert bloco["pedido"] is None
    assert bloco["pode_lancar"] is False
    assert bloco["motivo_bloqueio"] == "A conversa não tem pedido ligado"
    r = await client.post(_url(sem), json=_corpo())
    assert r.status_code == 409 and r.json()["detail"]["code"] == "sem_pedido"
    # Com o nº na plataforma, mas o pedido ainda fora do Bling: o número, sem lançar.
    fora = await _conversa(db, cenario["integ"], cenario["canal"], pedido="251101NAOBLING")
    bloco = (await client.get(_url(fora))).json()
    assert bloco["pedido"]["bling"] is None
    assert bloco["pedido"]["marketplace"] == "251101NAOBLING"
    assert bloco["pode_lancar"] is False
    assert bloco["motivo_bloqueio"] == conversa_svc.SEM_BLING
    r = await client.post(_url(fora), json=_corpo())
    assert r.status_code == 409 and r.json()["detail"]["code"] == "sem_pedido"
    assert await _refunds(db) == []


async def test_sem_retrato_o_valor_pago_vem_do_bling(client, db, auth_as, cenario, equipe):
    """TikTok/Amazon/Magalu (sem o retrato da plataforma): o total do pedido no Bling."""
    auth_as(equipe)
    sem_retrato = await _conversa(db, cenario["integ"], cenario["canal"], retrato=None)
    bloco = (await client.get(_url(sem_retrato))).json()
    assert bloco["pedido"]["valor_pago"] == 200.0
    assert bloco["pedido"]["conta"] == "Shopee ATV"


# ─────────────── lançar (POST) ───────────────


async def test_lanca_abaixo_do_limite_em_aberto(client, db, auth_as, cenario, equipe):
    auth_as(equipe)
    r = await client.post(_url(cenario["conversa"]), json=_corpo(30.0))
    assert r.status_code == 201, r.text
    item = r.json()["item"]
    assert item["tipo"] == "Cliente"
    assert item["valor"] == 30.0
    assert item["motivo"] == "defeito_avaria"
    assert item["forma"] == "cupom"
    assert item["situacao"] == "em_aberto"
    assert item["criado_por"] == "Atendente Teste"
    assert item["aprovado_por"] is None and item["aprovado_em"] is None
    assert item["dados_pagamento"] is None
    assert item["conta"] == "Shopee ATV" and item["origem"] == "atendimento"
    (row,) = await _refunds(db)
    # Na mesma tabela da tela Reembolso, como os 75 lançados à mão.
    assert row.tipo == "Cliente"
    assert row.reembolso == -30.0 and row.prejuizo == 0.0
    assert row.conferido is False and row.requer_aprovacao is False
    assert row.pedido_bling == PEDIDO_BLING and row.pedido_marketplace == PEDIDO_MKT
    assert row.conta == "Shopee ATV" and row.plataforma == "shopee"
    assert row.data == datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
    assert row.created_by == equipe.id
    assert row.origem == "atendimento" and row.conversa_id == str(cenario["conversa"].id)
    assert row.reembolso_at is not None
    assert row.dados_pagamento is None
    # A margem como hoje: o em aberto não entra em bling_orders.reembolso.
    assert await _reembolso_no_bling(db) == 0.0
    # O bloco agora lista o reembolso.
    bloco = (await client.get(_url(cenario["conversa"]))).json()
    assert [i["id"] for i in bloco["itens"]] == [item["id"]]


async def test_margem_que_falha_nao_vira_erro_depois_de_gravar(
    client, db, cenario, equipe, monkeypatch
):
    """15/12/2026: a releitura da Margem falhava, o rollback dela expirava o usuário do login e a
    pessoa via erro com o reembolso já gravado (e lançava outro). Com o login de verdade, porque
    o `auth_as` usa um usuário de fora da sessão da rota."""
    from app.security.jwt import issue_session_token
    from app.services import verificar_margem

    async def recusa(sessao, *_a, **_k):
        await sessao.execute(text("SELECT 1/0"))  # erro do banco: é ele que faz o rollback valer

    monkeypatch.setattr(verificar_margem, "refresh_for_pedido", recusa)
    token, _exp, _jti = issue_session_token(sub=equipe.open_id, role=equipe.role.value)
    r = await client.post(
        _url(cenario["conversa"]), json=_corpo(30.0), cookies={get_settings().cookie_name: token}
    )
    assert r.status_code == 201, r.text
    assert r.json()["item"]["valor"] == 30.0
    assert len(await _refunds(db)) == 1


async def test_a_conta_digitada_e_ignorada(client, db, auth_as, cenario, equipe):
    auth_as(equipe)
    # O `pedido_bling` (17/11/2026) é o que o diálogo mostrou: só confere.
    r = await client.post(
        _url(cenario["conversa"]),
        json=_corpo(conta="Shopee Outra", pedido_bling=f" {PEDIDO_BLING} ", plataforma="ml"),
    )
    assert r.status_code == 201, r.text
    (row,) = await _refunds(db)
    assert (row.conta, row.pedido_bling, row.plataforma) == ("Shopee ATV", PEDIDO_BLING, "shopee")


async def test_pedido_que_mudou_com_o_dialogo_aberto_nao_grava(
    client, db, auth_as, cenario, equipe
):
    """17/11/2026: o diálogo mostrou o pedido A e o comprador citou a compra B
    (o sync grava B na conversa) antes do clique: 409, nada gravado."""
    db.add(
        BlingOrder(
            numero="300002",
            numeroloja="251101REEMB02",
            bling_id=777002,
            data=datetime(2026, 11, 11, 12, 0, tzinfo=UTC),
            total=40.0,
            situacao="9",
            loja=LOJA_BLING,
            item_index=0,
            item_codigo="SKU-2",
        )
    )
    await db.commit()
    conversa = cenario["conversa"]
    auth_as(equipe)
    assert (await client.get(_url(conversa))).json()["pedido"]["bling"] == PEDIDO_BLING
    # O sync grava o pedido citado (o mesmo chat da Shopee).
    conversa.pedido_marketplace = "251101REEMB02"
    await db.commit()
    r = await client.post(_url(conversa), json=_corpo(10.0, pedido_bling=PEDIDO_BLING))
    assert r.status_code == 409, r.text
    assert r.json()["detail"] == {
        "code": "pedido_mudou",
        "detail": "O pedido da conversa mudou. Confira e lance de novo.",
    }
    # A conversa sem pedido nenhum também é "mudou" para quem viu um.
    sem = await _conversa(db, cenario["integ"], cenario["canal"], pedido=None)
    r = await client.post(_url(sem), json=_corpo(10.0, pedido_bling=PEDIDO_BLING))
    assert r.status_code == 409 and r.json()["detail"]["code"] == "pedido_mudou"
    assert await _refunds(db) == []
    # Com o pedido que o bloco mostra agora (ou sem o campo, como antes), grava em B.
    r = await client.post(_url(conversa), json=_corpo(10.0, pedido_bling="300002"))
    assert r.status_code == 201, r.text
    r = await client.post(_url(conversa), json=_corpo(11.0))
    assert r.status_code == 201, r.text
    assert [x.pedido_bling for x in await _refunds(db)] == ["300002", "300002"]


async def test_validacoes_do_corpo(client, db, auth_as, cenario, equipe):
    auth_as(equipe)
    url = _url(cenario["conversa"])
    r = await client.post(url, json=_corpo(motivo="outro"))
    assert r.status_code == 422 and r.json()["detail"]["code"] == "detalhe_obrigatorio"
    r = await client.post(url, json=_corpo(motivo="outro", motivo_detalhe="   "))
    assert r.status_code == 422 and r.json()["detail"]["code"] == "detalhe_obrigatorio"
    r = await client.post(url, json=_corpo(forma="pix"))
    assert r.status_code == 422 and r.json()["detail"]["code"] == "pix_sem_dados"
    r = await client.post(url, json=_corpo(forma="pix", dados_pagamento="  "))
    assert r.status_code == 422 and r.json()["detail"]["code"] == "pix_sem_dados"
    # Nunca acima do valor pago pelo comprador (R$ 200).
    r = await client.post(url, json=_corpo(200.01))
    assert r.status_code == 422 and r.json()["detail"]["code"] == "valor_acima_do_pago"
    # Valor zero/negativo e motivo/forma fora da lista: a validação do corpo.
    for ruim in (_corpo(0), _corpo(-5), _corpo(motivo="brinde"), _corpo(forma="boleto")):
        assert (await client.post(url, json=ruim)).status_code == 422, ruim
    assert await _refunds(db) == []
    r = await client.post(url, json=_corpo(motivo="outro", motivo_detalhe="Atraso na entrega"))
    assert r.status_code == 201, r.text
    assert r.json()["item"]["motivo_detalhe"] == "Atraso na entrega"


async def test_cupom_nao_guarda_pix(client, db, auth_as, cenario, equipe):
    auth_as(equipe)
    r = await client.post(_url(cenario["conversa"]), json=_corpo(dados_pagamento=PIX))
    assert r.status_code == 201
    (row,) = await _refunds(db)
    assert row.forma_pagamento == "cupom" and row.dados_pagamento is None


async def test_pix_cifrado_e_so_adm_ve(client, db, auth_as, cenario, equipe, adm):
    auth_as(equipe)
    r = await client.post(
        _url(cenario["conversa"]), json=_corpo(forma="pix", dados_pagamento=f" {PIX} ")
    )
    assert r.status_code == 201, r.text
    assert r.json()["item"]["dados_pagamento"] is None
    (row,) = await _refunds(db)
    # Gravado cifrado: o texto não está na coluna (nem no Histórico, que copia a linha).
    assert row.dados_pagamento and PIX not in row.dados_pagamento
    assert regras.ler_dados_pagamento(row.dados_pagamento) == PIX
    # A equipe não vê na conversa.
    assert (await client.get(_url(cenario["conversa"]))).json()["itens"][0][
        "dados_pagamento"
    ] is None
    # O ADM vê.
    auth_as(adm)
    bloco = (await client.get(_url(cenario["conversa"]))).json()
    assert bloco["pode_aprovar"] is True
    assert bloco["itens"][0]["dados_pagamento"] == PIX


async def test_acima_do_limite_aguarda_o_adm(client, db, auth_as, cenario, equipe, adm):
    auth_as(equipe)
    # R$ 60 de R$ 200 = 30%: passa dos 25%.
    r = await client.post(_url(cenario["conversa"]), json=_corpo(60.0))
    assert r.status_code == 201
    item = r.json()["item"]
    assert item["situacao"] == "aguardando_adm"
    (row,) = await _refunds(db)
    assert row.requer_aprovacao is True and row.aprovado_em is None
    # Só o ADM aprova.
    auth_as(equipe)
    r = await client.post(f"{URL}/reembolsos/{item['id']}/aprovar")
    assert r.status_code == 403 and r.json()["detail"]["code"] == "sem_permissao"
    auth_as(adm)
    r = await client.post(f"{URL}/reembolsos/{item['id']}/aprovar")
    assert r.status_code == 200, r.text
    aprovado = r.json()["item"]
    assert aprovado["situacao"] == "em_aberto"
    assert aprovado["aprovado_por"] == "—" and aprovado["aprovado_em"]
    r = await client.post(f"{URL}/reembolsos/{item['id']}/aprovar")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "ja_aprovado"


async def test_valor_inteiro_e_acima_de_cem_aguardam(client, db, auth_as, cenario, equipe):
    auth_as(equipe)
    # O valor inteiro (R$ 200 de R$ 200) e acima de R$ 100: os dois pedem o ADM.
    r = await client.post(_url(cenario["conversa"]), json=_corpo(200.0))
    assert r.status_code == 201 and r.json()["item"]["situacao"] == "aguardando_adm"
    r = await client.post(_url(cenario["conversa"]), json=_corpo(45.0))
    assert r.status_code == 201 and r.json()["item"]["situacao"] == "em_aberto"


async def test_sem_valor_pago_vai_para_o_adm(client, db, auth_as, cenario, equipe):
    """Sem retrato e com o total do Bling zerado não há os 25% a conferir: o ADM confere."""
    db.add(
        BlingOrder(
            numero="300002",
            numeroloja="251101SEMPAGO",
            bling_id=777002,
            data=datetime(2026, 11, 11, 12, 0, tzinfo=UTC),
            total=0,
            situacao="9",
            loja=LOJA_BLING,
            item_index=0,
            item_codigo="SKU-2",
        )
    )
    await db.commit()
    conversa = await _conversa(db, cenario["integ"], cenario["canal"], pedido="251101SEMPAGO")
    auth_as(equipe)
    bloco = (await client.get(_url(conversa))).json()
    assert bloco["pedido"]["bling"] == "300002" and bloco["pedido"]["valor_pago"] is None
    assert bloco["pode_lancar"] is True
    r = await client.post(_url(conversa), json=_corpo(10.0))
    assert r.status_code == 201, r.text
    assert r.json()["item"]["situacao"] == "aguardando_adm"


async def test_adm_que_lanca_ja_aprova(client, db, auth_as, cenario, adm):
    auth_as(adm)  # sem permissão nenhuma nem loja: ADM sempre
    r = await client.post(_url(cenario["conversa"]), json=_corpo(150.0))
    assert r.status_code == 201, r.text
    item = r.json()["item"]
    assert item["situacao"] == "em_aberto"
    assert item["aprovado_por"] == "—" and item["aprovado_em"]
    (row,) = await _refunds(db)
    assert row.requer_aprovacao is True and row.aprovado_por == adm.id
    r = await client.post(f"{URL}/reembolsos/{item['id']}/aprovar")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "ja_aprovado"


async def test_aprovar_o_que_nao_existe_ou_nao_precisa(client, db, auth_as, cenario, equipe, adm):
    auth_as(adm)
    r = await client.post(f"{URL}/reembolsos/{uuid4()}/aprovar")
    assert r.status_code == 404 and r.json()["detail"]["code"] == "reembolso_nao_encontrado"
    auth_as(equipe)
    pequeno = (await client.post(_url(cenario["conversa"]), json=_corpo(10.0))).json()["item"]
    auth_as(adm)
    r = await client.post(f"{URL}/reembolsos/{pequeno['id']}/aprovar")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "ja_aprovado"


async def test_plataforma_ja_reembolsou_so_adm_lanca(client, db, auth_as, cenario, equipe, adm):
    conversa = cenario["conversa"]
    # A devolução de OUTRA compra no mesmo chat não conta.
    db.add(
        AtendimentoReclamacao(
            integration_id=cenario["integ"].id,
            conversa_id=conversa.id,
            plataforma="shopee",
            externo_id="RET-OUTRO",
            tipo="devolucao",
            status="REFUND_PAID",
            pedido_marketplace="251101OUTRACOMPRA",
            dados={},
        )
    )
    await db.commit()
    auth_as(equipe)
    bloco = (await client.get(_url(conversa))).json()
    assert bloco["plataforma_reembolsou"] is False and bloco["pode_lancar"] is True
    # A deste pedido, com o reembolso pago pela Shopee.
    db.add(
        AtendimentoReclamacao(
            integration_id=cenario["integ"].id,
            conversa_id=None,
            plataforma="shopee",
            externo_id="RET-ESTE",
            tipo="devolucao",
            status="REFUND_PAID",
            pedido_marketplace=PEDIDO_MKT,
            encerrada_em=datetime.now(UTC) - timedelta(days=1),
            dados={"valor_reembolso": 200.0},
        )
    )
    await db.commit()
    bloco = (await client.get(_url(conversa))).json()
    assert bloco["plataforma_reembolsou"] is True
    assert bloco["pode_lancar"] is False
    assert "só o ADM" in bloco["motivo_bloqueio"]
    assert "Shopee" in bloco["plataforma_detalhe"]
    r = await client.post(_url(conversa), json=_corpo())
    assert r.status_code == 403 and r.json()["detail"]["code"] == "so_adm_plataforma_reembolsou"
    assert await _refunds(db) == []
    # O ADM lança (com o aviso).
    auth_as(adm)
    bloco = (await client.get(_url(conversa))).json()
    assert bloco["plataforma_reembolsou"] is True and bloco["pode_lancar"] is True
    r = await client.post(_url(conversa), json=_corpo())
    assert r.status_code == 201, r.text


async def test_avisa_dos_outros_reembolsos_sem_bloquear(client, db, auth_as, cenario, equipe):
    # Um reembolso de outro tipo, lançado antes pela tela Reembolso (finalizado).
    db.add(
        Refund(
            pedido_bling=PEDIDO_BLING,
            conta="Shopee ATV",
            tipo="Manutenção",
            prejuizo=35.0,
            reembolso=-35.0,
            conferido=True,
        )
    )
    # E um de outro pedido, que não aparece.
    db.add(Refund(pedido_bling="999999", conta="Shopee ATV", tipo="Cliente", reembolso=-10.0))
    await db.commit()
    auth_as(equipe)
    bloco = (await client.get(_url(cenario["conversa"]))).json()
    assert [(i["tipo"], i["valor"], i["situacao"]) for i in bloco["itens"]] == [
        ("Manutenção", 35.0, "finalizado")
    ]
    assert bloco["pode_lancar"] is True
    r = await client.post(_url(cenario["conversa"]), json=_corpo())
    assert r.status_code == 201
    bloco = (await client.get(_url(cenario["conversa"]))).json()
    assert [i["tipo"] for i in bloco["itens"]] == ["Cliente", "Manutenção"]


async def test_duplo_clique_grava_uma_vez(client, db, auth_as, cenario, equipe):
    auth_as(equipe)
    a = await client.post(_url(cenario["conversa"]), json=_corpo(25.0))
    b = await client.post(_url(cenario["conversa"]), json=_corpo(25.0))
    assert a.status_code == b.status_code == 201
    assert a.json()["item"]["id"] == b.json()["item"]["id"]
    assert len(await _refunds(db)) == 1
    # Outro valor é outro lançamento.
    c = await client.post(_url(cenario["conversa"]), json=_corpo(26.0))
    assert c.status_code == 201 and c.json()["item"]["id"] != a.json()["item"]["id"]
    assert len(await _refunds(db)) == 2


# ─────────────── revisão de 17/11/2026 ───────────────


def test_retrato_so_do_mesmo_pedido_e_o_cancelado_no_bling():
    mesmo = conversa_svc.retrato_do_mesmo_pedido
    chat = AtendimentoConversa(plataforma="shopee", pedido_marketplace="251101B", dados={})
    assert mesmo({"pedido": "251101B", "valor_pago": 10}, chat) is not None
    # O chat foi para o B e o retrato ainda é o da compra A: não vale.
    assert mesmo({"pedido": "251101A", "valor_pago": 10}, chat) is None
    # Sem o número no retrato não dá para conferir.
    assert mesmo({"valor_pago": 10}, chat) is None
    assert mesmo(None, chat) is None and mesmo({}, chat) is None
    # ML: a conversa é do pack; o retrato de um pedido só vale com o order à vista
    # (o nº na loja do Bling ou o `order_id`) ou pelo carimbo da leitura (o pack).
    ml = AtendimentoConversa(
        plataforma="ml", pedido_marketplace="PACK1", dados={"pack_id": "PACK1"}
    )
    retrato = {"pedido": "ORD1", "pedidos": ["ORD1"], "valor_pago": 50}
    assert mesmo(retrato, ml) is None
    assert mesmo(retrato, ml, numeroloja="ORD1") is retrato
    ml.dados = {"pack_id": "PACK1", "enriquecimento": {"pedido_mkt": {"id": "PACK1"}}}
    assert mesmo(retrato, ml) is retrato
    # O carrinho com vários pedidos: o retrato é o do próprio pack.
    carrinho = AtendimentoConversa(plataforma="ml", pedido_marketplace="PACK2", dados={})
    assert mesmo({"pedido": "PACK2", "pedidos": ["O1", "O2"]}, carrinho) is not None
    # O pedido Cancelado no Bling (12), em qualquer plataforma.
    assert conversa_svc.reembolso_do_bling("12") == "Bling: pedido cancelado"
    assert conversa_svc.reembolso_do_bling(12) == "Bling: pedido cancelado"
    assert conversa_svc.reembolso_do_bling("9") is None
    assert conversa_svc.reembolso_do_bling(None) is None


async def test_retrato_de_outro_pedido_no_chat_nao_conta(client, db, auth_as, cenario, equipe):
    """O chat da Shopee foi para o pedido B (o cartão de outra compra, o foco da
    devolução) e o retrato ainda é o de A (R$ 600, cancelado depois de pago). O
    valor pago é o total de B no Bling (R$ 80) e o status de A não diz nada de B."""
    db.add(
        BlingOrder(
            numero="300009",
            numeroloja="251101REEMB09",
            bling_id=777009,
            data=datetime(2026, 11, 12, 12, 0, tzinfo=UTC),
            total=80.0,
            situacao="9",
            loja=LOJA_BLING,
            item_index=0,
            item_codigo="SKU-9",
        )
    )
    await db.commit()
    chat = await _conversa(
        db,
        cenario["integ"],
        cenario["canal"],
        pedido="251101REEMB09",
        retrato=_retrato(600.0, status="CANCELLED"),
    )
    auth_as(equipe)
    bloco = (await client.get(_url(chat))).json()
    assert bloco["pedido"]["bling"] == "300009"
    assert bloco["pedido"]["valor_pago"] == 80.0
    assert bloco["plataforma_reembolsou"] is False and bloco["pode_lancar"] is True
    # O teto e o limite do ADM são os de B.
    r = await client.post(_url(chat), json=_corpo(95.0))
    assert r.status_code == 422 and r.json()["detail"]["code"] == "valor_acima_do_pago"
    r = await client.post(_url(chat), json=_corpo(70.0))
    assert r.status_code == 201 and r.json()["item"]["situacao"] == "aguardando_adm"
    # O retrato DE B, quando chega, volta a valer.
    chat.dados = {**chat.dados, "pedido_mkt": {**_retrato(75.0), "pedido": "251101REEMB09"}}
    await db.commit()
    assert (await client.get(_url(chat))).json()["pedido"]["valor_pago"] == 75.0


async def test_pedido_cancelado_no_bling_so_adm_lanca(client, db, auth_as, cenario, equipe, adm):
    """TikTok (sem retrato) com o pedido Cancelado no Bling: a plataforma devolveu
    sozinha. Só o ADM lança (decisão 5), como na devolução com o reembolso pago."""
    integ, canal = await _loja(db, cenario["dono"], plataforma="tiktok")
    await dar_lojas(db, equipe, integ)
    db.add(
        BlingOrder(
            numero="300012",
            numeroloja="577012345678901",
            bling_id=777012,
            data=datetime(2026, 11, 12, 12, 0, tzinfo=UTC),
            total=400.0,
            situacao="12",
            loja=LOJA_BLING,
            item_index=0,
            item_codigo="SKU-12",
        )
    )
    await db.commit()
    conversa = await _conversa(db, integ, canal, plataforma="tiktok", pedido="577012345678901")
    auth_as(equipe)
    bloco = (await client.get(_url(conversa))).json()
    assert bloco["pedido"]["bling"] == "300012"
    assert bloco["plataforma_reembolsou"] is True
    assert bloco["plataforma_detalhe"] == "Bling: pedido cancelado"
    assert bloco["pode_lancar"] is False and "só o ADM" in bloco["motivo_bloqueio"]
    r = await client.post(_url(conversa), json=_corpo(80.0, forma="pix", dados_pagamento=PIX))
    assert r.status_code == 403 and r.json()["detail"]["code"] == "so_adm_plataforma_reembolsou"
    # A Shopee com o retrato velho ("a enviar") e o Bling já Cancelado: idem.
    velho = await _conversa(
        db, cenario["integ"], cenario["canal"], retrato=_retrato(status="READY_TO_SHIP")
    )
    await db.execute(
        BlingOrder.__table__.update().where(BlingOrder.numero == PEDIDO_BLING).values(situacao="12")
    )
    await db.commit()
    bloco = (await client.get(_url(velho))).json()
    assert bloco["plataforma_detalhe"] == "Bling: pedido cancelado"
    assert bloco["pode_lancar"] is False
    assert await _refunds(db) == []
    # O ADM lança (com o aviso).
    auth_as(adm)
    bloco = (await client.get(_url(conversa))).json()
    assert bloco["plataforma_reembolsou"] is True and bloco["pode_lancar"] is True
    r = await client.post(_url(conversa), json=_corpo(80.0))
    assert r.status_code == 201, r.text


def test_sentry_mascara_os_dados_do_pix(monkeypatch):
    """Com o Sentry ligado, um 500 no POST mandaria o corpo (o Pix) em claro: o
    EventScrubber só mascara as chaves da lista (decisão 7)."""
    import sentry_sdk

    from app.services import sentry as sentry_svc

    capturado: dict = {}
    monkeypatch.setattr(sentry_svc, "_initialized", False)
    monkeypatch.setattr(get_settings(), "sentry_dsn", "https://chave@sentry.invalid/1")
    monkeypatch.setattr(sentry_sdk, "init", lambda **kw: capturado.update(kw))
    monkeypatch.setattr(sentry_sdk, "set_tag", lambda *a, **kw: None)
    assert sentry_svc.init_sentry(component="teste") is True
    evento = {"request": {"data": {"dados_pagamento": PIX, "valor": 30.0}}}
    capturado["event_scrubber"].scrub_event(evento)
    dados = evento["request"]["data"]
    assert getattr(dados["dados_pagamento"], "value", dados["dados_pagamento"]) == "[Filtered]"
    assert dados["valor"] == 30.0
