"""M-822 (13/12/2026) — a reclamação do cliente que o Atendimento lê vira chamado na tela
Chamados (origem Atendimento, status Robô), com a chave CHAMADOS_ATENDIMENTO_ATIVA (nasce
DESLIGADA: desligada, nada nasce e a IA trata tudo como hoje)."""

from __future__ import annotations

import importlib.util
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import func, select, text

from app.config import get_settings
from app.models import (
    AtendimentoCanal,
    AtendimentoReclamacao,
    Base,
    BlingOrder,
    Chamado,
    ChamadoMensagem,
    Integration,
    IntegrationPlatform,
    StoreInfo,
)
from app.routers import chamados as rt
from app.security.cipher import encrypt_json
from app.services import chamados as svc
from app.services import chamados_atendimento as ca
from app.services import chamados_devolucao, chamados_devolucao_sync, chamados_leitura
from app.services.atendimento import (
    enviar,
    gravar,
    reclamacoes,
    reclamacoes_devolucoes,
    validador,
)
from app.services.atendimento.constantes import CANAL_RECLAMACAO
from app.services.atendimento.enviar import EnvioRecusado

pytestmark = pytest.mark.asyncio

AGORA = datetime.now(UTC).replace(microsecond=0)
_TOKEN = "tok-chamados-atendimento"  # noqa: S105
HDR = {"X-Agent-Token": _TOKEN}

_PLAT = {
    "ml": IntegrationPlatform.ML,
    "shopee": IntegrationPlatform.SHOPEE,
    "tiktok": IntegrationPlatform.TIKTOK,
    "amazon": IntegrationPlatform.AMAZON,
}


@pytest.fixture
def chave(monkeypatch):
    """Liga/desliga a chave nova; começa como está na config (desligada na M-822)."""
    s = get_settings()

    def _f(valor: bool) -> None:
        monkeypatch.setattr(s, "chamados_atendimento_ativa", valor)

    return _f


async def _loja(db, make_user, plataforma="ml", *, nome="kfa", modo="humano") -> Integration:
    user = await make_user()
    integ = Integration(
        user_id=user.id,
        platform=_PLAT[plataforma],
        name=nome,
        credentials=encrypt_json({"access_token": "t"}),
    )
    db.add(integ)
    await db.flush()
    db.add(
        AtendimentoCanal(
            integration_id=integ.id,
            plataforma=plataforma,
            canal="pos_venda" if plataforma == "ml" else "chat",
            modo=modo,
            status="ok",
        )
    )
    await db.flush()
    return integ


def _pedido_bling(numero: str, numeroloja: str, **kw) -> BlingOrder:
    base = dict(
        id=uuid4(),
        numero=numero,
        numeroloja=numeroloja,
        bling_id=int(numero),
        situacao="83960",
        data=AGORA - timedelta(days=5),
        item_index=0,
        item_quantidade=1,
    )
    base.update(kw)
    return BlingOrder(**base)


def _linha(
    integ: Integration | None,
    plataforma: str = "ml",
    *,
    externo: str | None = None,
    pedido: str | None = None,
    prazo_h: float | None = 24,
    **kw,
) -> AtendimentoReclamacao:
    base = dict(
        integration_id=integ.id if integ is not None else None,
        plataforma=plataforma,
        externo_id=externo or f"{uuid4().int % 10**10:010d}",
        tipo="reclamacao",
        status="opened",
        pedido_marketplace=pedido or f"2000{uuid4().int % 10**12:012d}",
        prazo_em=AGORA + timedelta(hours=prazo_h) if prazo_h is not None else None,
        aberta_em=AGORA - timedelta(days=2),
        dados={},
    )
    base.update(kw)
    return AtendimentoReclamacao(**base)


async def _rodar(db, **kw) -> dict | None:
    return await ca.rodada(db, agora=AGORA, **kw)


async def _do_robo(db) -> list[Chamado]:
    return list(
        (
            await db.execute(
                select(Chamado)
                .where(svc.do_robo_de_reclamacoes_sql())
                .order_by(Chamado.created_at, Chamado.id)
            )
        )
        .scalars()
        .all()
    )


async def _msgs(db, ch: Chamado) -> list[ChamadoMensagem]:
    return list(
        (
            await db.execute(
                select(ChamadoMensagem)
                .where(ChamadoMensagem.chamado_id == ch.id)
                .order_by(ChamadoMensagem.created_at, ChamadoMensagem.id)
            )
        )
        .scalars()
        .all()
    )


# ---------------------------------------------------------------- a chave


async def test_chave_nasce_desligada_e_desligada_nao_faz_nada(db, make_user, chave):
    assert get_settings().chamados_atendimento_ativa is False
    integ = await _loja(db, make_user)
    rec = _linha(integ)
    db.add(rec)
    await db.commit()
    assert await _rodar(db) is None
    assert await _do_robo(db) == []
    await db.refresh(rec)
    assert rec.chamado_aberto_em is None
    chave(True)
    assert (await _rodar(db))["criados"] == 1


async def test_a_rodada_das_reclamacoes_so_chama_com_a_chave(db, make_user, chave, monkeypatch):
    """O serviço roda dentro da rodada das reclamações, depois das devoluções, com sessão
    própria; desligado, o resumo nem ganha a chave `chamados`."""
    s = get_settings()
    monkeypatch.setattr(s, "atendimento_leitura_ativa", True)
    monkeypatch.setattr(s, "atendimento_reclamacoes_ativa", True)

    async def _trava():
        return True, "tok"

    async def _solta(token):
        return None

    async def _ml(**kw):
        return {"lidas": 0}

    async def _devolucoes(session, **kw):
        return {"ligadas": 0}

    async def _retratos(session, retratos, **kw):
        return 0

    monkeypatch.setattr(reclamacoes, "_pegar_trava", _trava)
    monkeypatch.setattr(reclamacoes, "_soltar_trava", _solta)
    monkeypatch.setattr(reclamacoes, "sincronizar_todas_ml", _ml)
    monkeypatch.setattr(reclamacoes_devolucoes, "ligar_devolucoes", _devolucoes)
    monkeypatch.setattr(reclamacoes_devolucoes, "renovar_retratos", _retratos)
    integ = await _loja(db, make_user)
    db.add(_linha(integ))
    await db.commit()

    resumo = await reclamacoes.atendimento_reclamacoes()
    assert "chamados" not in resumo
    assert await _do_robo(db) == []

    chave(True)
    resumo = await reclamacoes.atendimento_reclamacoes()
    assert resumo["chamados"]["criados"] == 1
    assert len(await _do_robo(db)) == 1


# ---------------------------------------------------------------- criar


async def test_um_chamado_por_linha_e_o_excluido_nao_volta(db, make_user, chave):
    chave(True)
    ml = await _loja(db, make_user, "ml", nome="kfa")
    sp = await _loja(db, make_user, "shopee", nome="mega shopee")
    r_ml = _linha(ml, "ml", externo="5601757827", pedido="2000019150957778")
    r_sp = _linha(sp, "shopee", externo="2512RET01", pedido="251210ABCDEF", tipo="devolucao")
    db.add_all([r_ml, r_sp])
    await db.commit()

    assert (await _rodar(db))["criados"] == 2
    chamados = {c.plataforma: c for c in await _do_robo(db)}
    c_ml, c_sp = chamados["ml"], chamados["shopee"]
    assert (c_ml.origem, c_ml.origem_ref) == ("atendimento", f"atendimento:{r_ml.id}")
    assert (c_ml.chamado, c_ml.canal, c_ml.conta) == ("5601757827", "api", "kfa")
    assert c_ml.pedido_marketplace == "2000019150957778"
    assert (c_sp.chamado, c_sp.canal, c_sp.conta) == ("2512RET01", "robo", "mega shopee")
    assert c_ml.resolvido is False and c_ml.auto_ligada is False
    for r in (r_ml, r_sp):
        await db.refresh(r)
        assert r.chamado_aberto_em == AGORA
    # evento de abertura
    assert any(
        m.texto.startswith("Chamado aberto pelo robô de reclamações do Atendimento: Reclamação")
        for m in await _msgs(db, c_ml)
    )

    # de novo: nada
    assert (await _rodar(db))["criados"] == 0
    # excluído não volta
    await db.delete(c_ml)
    await db.commit()
    assert (await _rodar(db))["criados"] == 0
    assert [c.plataforma for c in await _do_robo(db)] == ["shopee"]


async def test_no_maximo_20_por_rodada_prazo_mais_curto_primeiro(db, make_user, chave):
    chave(True)
    integ = await _loja(db, make_user)
    linhas = [_linha(integ, prazo_h=h) for h in range(1, 23)] + [_linha(integ, prazo_h=None)]
    db.add_all(linhas)
    await db.commit()

    r1 = await _rodar(db)
    assert (r1["criados"], r1["na_fila"]) == (20, 3)
    criados = {c.origem_ref for c in await _do_robo(db)}
    assert criados == {f"atendimento:{r.id}" for r in linhas[:20]}
    r2 = await _rodar(db)
    assert r2["criados"] == 3
    assert len(await _do_robo(db)) == 23


async def test_pedido_que_ja_tem_chamado_aberto_espera(db, make_user, chave):
    """Mesmo pedido + plataforma (pelo pedido do marketplace OU pelo nº do Bling): não
    cria nesta rodada. Outra plataforma ou chamado já fechado: cria."""
    chave(True)
    integ = await _loja(db, make_user)
    sp = await _loja(db, make_user, "shopee", nome="mega")
    pelo_pm = _linha(integ, pedido="2000000000000001")
    pelo_bling = _linha(integ, pedido="2000000000000002")
    outra_plat = _linha(sp, "shopee", pedido="2000000000000003")
    fechado = _linha(integ, pedido="2000000000000004")
    db.add_all([pelo_pm, pelo_bling, outra_plat, fechado])
    db.add(_pedido_bling("777002", "2000000000000002"))
    db.add_all(
        [
            Chamado(origem="logistica", plataforma="Mercado Livre",
                    pedido_marketplace="2000000000000001"),
            Chamado(origem="margem", plataforma="ml", pedido_bling="777002"),
            Chamado(origem="margem", plataforma="ml", pedido_marketplace="2000000000000003"),
            Chamado(origem="margem", plataforma="ml", pedido_marketplace="2000000000000004",
                    resolvido=True),
        ]
    )
    await db.commit()

    r = await _rodar(db)
    assert (r["criados"], r["esperando"]) == (2, 2)
    assert {c.pedido_marketplace for c in await _do_robo(db)} == {
        "2000000000000003",
        "2000000000000004",
    }
    for rec in (pelo_pm, pelo_bling):
        await db.refresh(rec)
        assert rec.chamado_aberto_em is None


async def test_numero_ja_tratado_em_chamado_fechado_nao_ganha_outro(db, make_user, chave):
    """Revisão 13/12: o claim que já é o nº de um chamado (aberto ou FECHADO — ex.: o
    da Devolução que uma pessoa concluiu) não vira um segundo chamado."""
    chave(True)
    integ = await _loja(db, make_user)
    rec = _linha(integ, externo="5601757830", pedido="2000000000000660")
    db.add(rec)
    db.add(
        Chamado(origem="devolucao", plataforma="ml", chamado=" 5601757830 ", resolvido=True,
                pedido_marketplace="2000000000000661")
    )
    await db.commit()
    r = await _rodar(db)
    assert (r["criados"], r["ja_tratados"]) == (0, 1)
    await db.refresh(rec)
    assert rec.chamado_aberto_em is None


async def test_amazon_nao_cria_e_linha_encerrada_tambem_nao(db, make_user, chave):
    chave(True)
    az = await _loja(db, make_user, "amazon", nome="loja az")
    ml = await _loja(db, make_user)
    db.add_all(
        [
            _linha(az, "amazon", externo="atoz:701-1"),
            _linha(ml, encerrada_em=AGORA - timedelta(hours=1), status="closed"),
        ]
    )
    await db.commit()
    assert (await _rodar(db))["criados"] == 0
    assert await _do_robo(db) == []


async def test_conta_vem_da_loja_da_reclamacao_e_o_pedido_completa(db, make_user, chave):
    chave(True)
    integ = await _loja(db, make_user, nome="kfa")
    dono = await make_user()
    db.add(
        StoreInfo(
            user_id=dono.id, bling_store_id="555", account_name="outra conta", platform="ml"
        )
    )
    db.add(
        _pedido_bling(
            "888001", "2000000000000888", loja="555", item_codigo="SKU-1", item_descricao="Cadeira"
        )
    )
    sem_loja = _linha(None, pedido="2000000000000888")
    com_loja = _linha(integ, pedido="2000000000000999")
    db.add_all([sem_loja, com_loja])
    await db.commit()
    await _rodar(db)
    por_ref = {c.origem_ref: c for c in await _do_robo(db)}
    c_sem = por_ref[f"atendimento:{sem_loja.id}"]
    c_com = por_ref[f"atendimento:{com_loja.id}"]
    # sem a loja na linha, o espelho do pedido é a reserva
    assert (c_sem.conta, c_sem.pedido_bling, c_sem.sku, c_sem.produto) == (
        "outra conta",
        "888001",
        "SKU-1",
        "Cadeira",
    )
    assert c_sem.plataforma == "ml"  # a da linha vence o espelho
    assert c_com.conta == "kfa"


async def test_conta_vem_da_integracao_mesmo_com_o_pedido_de_outra_loja(db, make_user, chave):
    chave(True)
    integ = await _loja(db, make_user, nome="kfa")
    dono = await make_user()
    db.add(
        StoreInfo(
            user_id=dono.id, bling_store_id="556", account_name="outra conta", platform="ml"
        )
    )
    db.add(_pedido_bling("888002", "2000000000000777", loja="556"))
    db.add(_linha(integ, pedido="2000000000000777"))
    await db.commit()
    await _rodar(db)
    (c,) = await _do_robo(db)
    assert (c.conta, c.pedido_bling) == ("kfa", "888002")


# ---------------------------------------------------------------- mensagens


async def _conversa_ml(db, integ, rec):
    conversa, _ = await gravar.upsert_conversa(
        db,
        canal=None,
        integration=integ,
        plataforma="ml",
        canal_nome=CANAL_RECLAMACAO,
        externo_id=rec.externo_id,
        comprador_id="111",
        pedido_marketplace=rec.pedido_marketplace,
        dados={"claim_id": rec.externo_id, "destinos": ["mediador"]},
    )
    rec.conversa_id = conversa.id
    return conversa


async def test_ml_copia_so_as_falas_da_loja_e_a_varredura_nao_duplica(
    db, make_user, chave, monkeypatch, client
):
    chave(True)
    integ = await _loja(db, make_user)
    rec = _linha(integ, externo="5601757828")
    db.add(rec)
    await db.flush()
    conversa = await _conversa_ml(db, integ, rec)
    t0 = AGORA - timedelta(days=1)
    falas = [
        ("c-1", "cliente", "O produto veio quebrado.", t0),
        ("l-1", "loja", "Lamentamos! Pode mandar uma foto?", t0 + timedelta(hours=1)),
        ("m-1", "mediador", "Vamos analisar o caso.", t0 + timedelta(hours=2)),
    ]
    for ext, autor, texto, quando in falas:
        await gravar.gravar_mensagem(
            db, conversa, externo_id=ext, autor=autor, texto=texto, enviada_em=quando
        )
    falhou, _ = await gravar.gravar_mensagem(
        db, conversa, externo_id=None, autor="loja", texto="não saiu", enviada_em=t0
    )
    falhou.status = "falhou"
    await db.commit()

    await _rodar(db)
    (ch,) = await _do_robo(db)
    copiadas = [m for m in await _msgs(db, ch) if m.direcao == "enviada"]
    assert [(m.texto, m.tipo, m.status, m.created_at, m.enviada_at) for m in copiadas] == [
        (
            "Lamentamos! Pode mandar uma foto?",
            "historico",
            "registrada",
            t0 + timedelta(hours=1),
            t0 + timedelta(hours=1),
        )
    ]
    assert not [m for m in await _msgs(db, ch) if m.direcao == "recebida"]

    # A varredura das :25 lê o claim: o comprador/mediador entram, a nossa não repete.
    class _ML:
        async def get_claim(self, claim_id):
            return {"id": int(claim_id), "status": "opened", "stage": "claim"}

        async def get_claim_messages(self, claim_id):
            return [
                {"sender_role": "complainant", "message": "O produto veio quebrado.",
                 "date_created": "2026-12-12T10:00:00.000-03:00"},
                {"sender_role": "respondent", "message": "Lamentamos! Pode mandar uma foto?"},
            ]

    async def _cliente(session, ch, dev):
        return _ML()

    monkeypatch.setattr(chamados_devolucao, "_ml_client_para", _cliente)
    await chamados_devolucao_sync._sync_ml(db, ch, None)
    await db.commit()
    todas = await _msgs(db, ch)
    assert sum("Lamentamos!" in m.texto for m in todas) == 1
    assert [m.texto for m in todas if m.direcao == "recebida"] == [
        "Comprador 12/12 10:00: O produto veio quebrado."
    ]

    # Revisão 13/12: a página inteira do caso (historico de sistema) não sobrescreve a
    # fala copiada, que também é `historico` — nem pelo leitor nem pelo /agent/historico.
    assert await chamados_leitura.gravar_historico(db, ch, "Página inteira do caso v1")
    await db.commit()
    assert await chamados_leitura.gravar_historico(db, ch, "Página inteira do caso v2")
    await db.commit()
    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    r = await client.post(
        "/api/chamados/agent/historico",
        headers=HDR,
        json={"chamado_id": str(ch.id), "texto": "Página inteira do caso v3"},
    )
    assert r.status_code == 200, r.text
    historico = [m for m in await _msgs(db, ch) if m.tipo == "historico"]
    assert sorted((m.direcao, m.texto) for m in historico) == [
        ("enviada", "Lamentamos! Pode mandar uma foto?"),
        ("sistema", "Página inteira do caso v3"),
    ]


async def test_shopee_ganha_a_abertura_na_hora_da_plataforma(db, make_user, chave):
    chave(True)
    sp = await _loja(db, make_user, "shopee", nome="mega")
    aberta = AGORA - timedelta(days=3, hours=4)
    rec = _linha(
        sp,
        "shopee",
        externo="2512RET02",
        tipo="reclamacao",
        motivo="NOT_RECEIPT",
        aberta_em=aberta,
        prazo_em=datetime(2026, 12, 15, 21, 0, tzinfo=UTC),
        dados={"solucao": "Reembolso"},
    )
    db.add(rec)
    await db.commit()
    await _rodar(db)
    (ch,) = await _do_robo(db)
    (abertura,) = [m for m in await _msgs(db, ch) if m.direcao == "recebida"]
    assert (abertura.tipo, abertura.status) == ("resposta", "registrada")
    assert abertura.created_at == aberta
    assert abertura.texto.startswith("Disputa aberta na Shopee: ")
    assert "Pede: Reembolso." in abertura.texto
    assert abertura.texto.endswith("Prazo da loja: 15/12/2026 18:00.")
    assert ch.canal == "robo"


async def test_devolucao_sem_id_ganha_o_numero_quando_ele_vem(db, make_user, chave):
    chave(True)
    tk = await _loja(db, make_user, "tiktok", nome="tk")
    rec = _linha(tk, "tiktok", externo=f"{reclamacoes.PREFIXO_SEM_ID}251210XYZ", tipo="devolucao")
    db.add(rec)
    await db.commit()
    await _rodar(db)
    (ch,) = await _do_robo(db)
    assert ch.chamado is None
    rec.externo_id = "577000000000000001"
    await db.commit()
    assert (await _rodar(db))["numeros"] == 1
    await db.refresh(ch)
    assert ch.chamado == "577000000000000001"
    assert (await _rodar(db))["numeros"] == 0


# ---------------------------------------------------------------- acompanhar


async def test_chamado_da_devolucao_depois_encerra_e_no_ml_vira_manual(db, make_user, chave):
    chave(True)
    integ = await _loja(db, make_user)
    rec = _linha(integ, pedido="2000000000000555")
    db.add(rec)
    await db.commit()
    await _rodar(db)
    (ch,) = await _do_robo(db)
    presa = svc.nova_mensagem(
        ch, texto="réplica na fila", tipo="replica", status="pendente", autor_nome="cérebro"
    )
    db.add(presa)
    dev = Chamado(
        origem="devolucao", plataforma="Mercado Livre", pedido_marketplace="2000000000000555"
    )
    db.add(dev)
    await db.commit()
    antes = len(await _msgs(db, ch))

    r = await _rodar(db)
    assert r["devolucao"] == 1
    await db.refresh(ch)
    assert (ch.status_plataforma, ch.canal, ch.resolvido) == ("encerrado", "manual", False)
    msgs = await _msgs(db, ch)
    assert [m.texto for m in msgs if m.direcao == "sistema"][-1] == (
        "Encerrado: chamado da Devolução — a contestação segue lá"
    )
    assert len(msgs) == antes + 1  # só o evento: nada copiado
    await db.refresh(presa)
    assert presa.status == "registrada"
    # o motivo aparece como "quem encerrou" na coluna Status
    assert svc.encerrado_por_pessoa(msgs) == "chamado da Devolução"
    # uma vez só
    assert (await _rodar(db))["devolucao"] == 0
    assert len(await _msgs(db, ch)) == antes + 1


async def test_devolucao_de_antes_nao_encerra(db, make_user, chave):
    """O chamado da Devolução já fechado ANTES do daqui nascer não encerra nada."""
    chave(True)
    integ = await _loja(db, make_user)
    dev = Chamado(origem="devolucao", plataforma="ml", pedido_marketplace="2000000000000556",
                  resolvido=True)
    dev.created_at = AGORA - timedelta(days=5)
    db.add(dev)
    db.add(_linha(integ, pedido="2000000000000556"))
    await db.commit()
    await _rodar(db)
    (ch,) = await _do_robo(db)
    assert (await _rodar(db))["devolucao"] == 0
    await db.refresh(ch)
    assert ch.status_plataforma is None and ch.canal == "api"


async def test_shopee_encerrada_na_plataforma_vai_para_encerrado_uma_vez(db, make_user, chave):
    chave(True)
    sp = await _loja(db, make_user, "shopee", nome="mega")
    rec = _linha(sp, "shopee", externo="2512RET03", tipo="devolucao")
    db.add(rec)
    await db.commit()
    await _rodar(db)
    (ch,) = await _do_robo(db)
    fim = AGORA - timedelta(hours=3)
    rec.encerrada_em = fim
    rec.status = "CLOSED"
    await db.commit()
    assert (await _rodar(db))["encerrados"] == 1
    await db.refresh(ch)
    assert (ch.status_plataforma, ch.status_plataforma_at) == ("encerrado", fim)
    textos = [m.texto for m in await _msgs(db, ch) if m.direcao == "sistema"]
    assert textos.count("Devolução encerrada na Shopee — aguardando fechamento") == 1
    # uma pessoa tira do Encerrado: não volta sozinho
    db.add(svc.sair_de_encerrado(ch, "teste"))
    await db.commit()
    assert (await _rodar(db))["encerrados"] == 0


async def test_decisao_final_nao_vira_encerrado(db, make_user, chave):
    chave(True)
    sp = await _loja(db, make_user, "shopee", nome="mega")
    rec = _linha(sp, "shopee", externo="2512RET04")
    db.add(rec)
    await db.commit()
    await _rodar(db)
    (ch,) = await _do_robo(db)
    ch.status_plataforma = svc.STATUS_GANHAMOS
    rec.encerrada_em = AGORA
    await db.commit()
    assert (await _rodar(db))["encerrados"] == 0
    await db.refresh(ch)
    assert ch.status_plataforma == "ganhamos"


# ---------------------------------------------------------------- a IA


async def _robo_criado(db, make_user, chave, plataforma="ml", *, modo="humano"):
    chave(True)
    integ = await _loja(db, make_user, plataforma, nome=f"loja {plataforma}", modo=modo)
    rec = _linha(integ, plataforma)
    db.add(rec)
    await db.commit()
    await _rodar(db)
    (ch,) = await _do_robo(db)
    return ch, rec


async def test_robo_no_ml_e_na_shopee_so_com_a_chave(db, make_user, chave):
    ch_ml, _ = await _robo_criado(db, make_user, chave, "ml")
    sp = await _loja(db, make_user, "shopee", nome="mega")
    db.add(_linha(sp, "shopee"))
    await db.commit()
    await _rodar(db)
    ch_sp = next(c for c in await _do_robo(db) if c.plataforma == "shopee")
    assert svc._robo_atende(ch_ml) and svc._robo_atende(ch_sp)
    chave(False)
    # desligada depois de ligada: vai para gente, mesmo no canal robô (a IA não pega)
    assert not svc._robo_atende(ch_ml)
    assert ch_sp.canal == "robo" and not svc._robo_atende(ch_sp)


async def test_aberto_a_mao_com_origem_atendimento_segue_como_hoje(db, make_user, chave):
    """O chamado de origem Atendimento criado por pessoa (sem o ref do robô) não ganha
    nenhuma regra nova, com a chave desligada OU ligada."""
    for ligada in (False, True):
        chave(ligada)
        api = Chamado(origem="atendimento", canal="api", plataforma="ml", chamado="5600000001")
        manual_shopee = Chamado(origem="atendimento", canal="manual", plataforma="shopee")
        robo = Chamado(origem="atendimento", canal="robo", plataforma="ml")
        assert not svc.do_robo_de_reclamacoes(api)
        assert not svc._robo_atende(api)
        assert not svc._robo_atende(manual_shopee)
        assert svc._robo_atende(robo)  # canal robô: como sempre


async def _recebida(db, ch: Chamado, texto: str) -> None:
    m = svc.nova_mensagem(ch, texto=texto, tipo="resposta", direcao="recebida")
    m.canal = ch.canal
    db.add(m)
    await db.commit()


async def _trabalho(db, plataforma="ml", canais=("robo",)) -> set:
    q = rt._trabalho_do_cerebro(plataforma, list(canais))
    return {c.id for c in (await db.execute(q)).scalars().all()}


async def test_lista_da_ia_com_canais_robo_pega_o_ml_api_so_com_a_chave(db, make_user, chave):
    ch, _ = await _robo_criado(db, make_user, chave, "ml")
    manual_api = Chamado(origem="atendimento", canal="api", plataforma="ml", chamado="5600000002")
    manual_robo = Chamado(origem="atendimento", canal="robo", plataforma="ml")
    db.add_all([manual_api, manual_robo])
    await db.flush()
    for c in (ch, manual_api, manual_robo):
        await _recebida(db, c, f"Comprador: quero o reembolso {c.id}")

    assert await _trabalho(db) == {ch.id, manual_robo.id}
    chave(False)
    # desligada: o do robô sai da lista; os abertos à mão ficam como hoje
    assert await _trabalho(db) == {manual_robo.id}
    assert await _trabalho(db, canais=("api",)) == {manual_api.id}


async def _analise(client, ch: Chamado, **kw):
    body = {
        "chamado_id": str(ch.id),
        "classe": "pede_reembolso",
        "resumo": "Comprador pede reembolso",
        "acao": "responder",
        "texto_replica": "Olá! Vamos resolver: pode nos mandar uma foto?",
    }
    body.update(kw)
    return await client.post("/api/chamados/agent/analise", headers=HDR, json=body)


@pytest.fixture
def agente(monkeypatch, client):
    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    enviados: list[tuple[str, str]] = []

    async def _api(session, ch, texto):
        enviados.append((ch.chamado, texto))

    monkeypatch.setattr(svc, "_enviar_api_ml", _api)
    return enviados


async def test_ia_responde_pela_mediacao_do_ml_sem_instrucao(db, make_user, chave, client, agente):
    ch, _ = await _robo_criado(db, make_user, chave, "ml")
    await _recebida(db, ch, "Comprador: quero o reembolso")
    r = await _analise(client, ch)
    assert r.status_code == 200, r.text
    assert agente == [(ch.chamado, "Olá! Vamos resolver: pode nos mandar uma foto?")]
    replica = await db.get(ChamadoMensagem, r.json()["replica_id"])
    assert replica.status == "enviada" and replica.canal == "api"


async def test_ia_nao_responde_com_a_chave_desligada(db, make_user, chave, client, agente):
    ch, _ = await _robo_criado(db, make_user, chave, "ml")
    chave(False)
    r = await _analise(client, ch)
    assert r.status_code == 200, r.text
    assert r.json()["replica_id"] is None and agente == []
    textos = [m.texto for m in await _msgs(db, ch)]
    assert f"A IA de Chamado não respondeu: {ca.MOTIVO_DESLIGADA}" in textos
    # a análise fica gravada como "precisa de humano" (a IA não acorda de novo)
    (analise,) = [t for t in textos if t.startswith("Análise")]
    assert analise.endswith("→ precisa de humano")


async def test_ia_nao_responde_em_loja_em_observar(db, make_user, chave, client, agente):
    for plat in ("ml", "shopee"):
        ch, _ = await _robo_criado(db, make_user, chave, plat, modo="observar")
        r = await _analise(client, ch)
        assert r.status_code == 200, r.text
        assert r.json()["replica_id"] is None
        assert not [m for m in await _msgs(db, ch) if m.direcao == "enviada"]
        assert f"A IA de Chamado não respondeu: {ca.MOTIVO_OBSERVAR}" in [
            m.texto for m in await _msgs(db, ch)
        ]
        await db.delete(ch)
        await db.commit()
    assert agente == []


async def test_shopee_com_a_loja_ligada_vai_para_a_fila_do_robo(
    db, make_user, chave, client, agente
):
    ch, _ = await _robo_criado(db, make_user, chave, "shopee")
    r = await _analise(client, ch)
    assert r.status_code == 200, r.text
    replica = await db.get(ChamadoMensagem, r.json()["replica_id"])
    assert (replica.status, replica.canal, replica.tipo) == ("pendente", "robo", "replica")
    assert agente == []


async def test_aberto_a_mao_no_ml_api_sem_instrucao_segue_como_hoje(
    db, make_user, chave, client, agente
):
    """Sem instrução, `responder` num canal api sem bloqueio é recusado hoje (422): o de
    origem Atendimento criado por pessoa continua assim, com a chave desligada ou ligada."""
    for ligada in (False, True):
        chave(ligada)
        ch = Chamado(origem="atendimento", canal="api", plataforma="ml", chamado="5600000003")
        db.add(ch)
        await db.commit()
        r = await _analise(client, ch)
        assert r.status_code == 422, r.text
        assert r.json()["detail"]["code"] == "canal_sem_robo"
        await db.delete(ch)
        await db.commit()
    assert agente == []


# ---------------------------------------------------------------- o Atendimento


async def test_atendimento_recusa_a_reclamacao_que_tem_chamado_aberto(
    db, make_user, chave, monkeypatch
):
    s = get_settings()
    monkeypatch.setattr(s, "atendimento_envio_ativo", True)
    monkeypatch.setattr(s, "atendimento_simulador", False)
    monkeypatch.setattr(s, "atendimento_usuarios", "")
    monkeypatch.setattr(validador, "normalizar", lambda texto, **k: " ".join(texto.split()))
    monkeypatch.setattr(validador, "validar", lambda texto, **k: [])
    chave(True)
    integ = await _loja(db, make_user)
    rec = _linha(integ, externo="5601757829")
    db.add(rec)
    await db.flush()
    conversa = await _conversa_ml(db, integ, rec)
    await db.commit()
    user = await make_user()
    await _rodar(db)
    (ch,) = await _do_robo(db)
    recusa = await enviar.motivo_para_nao_enviar(db, conversa, para="mediador")
    assert recusa is not None
    assert recusa.code == enviar.RECUSA_CONVERSA_BLOQUEADA
    assert recusa.detail == ca.RECUSA_NO_ATENDIMENTO
    with pytest.raises(EnvioRecusado) as e:
        await enviar.enviar_resposta(db, conversa, "Oi", user=user, para="mediador")
    assert e.value.detail == ca.RECUSA_NO_ATENDIMENTO

    # chave desligada: a trava nova some (vale o de sempre)
    chave(False)
    recusa = await enviar.motivo_para_nao_enviar(db, conversa, para="mediador")
    assert recusa is None or recusa.detail != ca.RECUSA_NO_ATENDIMENTO
    # chamado fechado: o Atendimento volta a responder
    chave(True)
    ch.resolvido = True
    await db.commit()
    recusa = await enviar.motivo_para_nao_enviar(db, conversa, para="mediador")
    assert recusa is None or recusa.detail != ca.RECUSA_NO_ATENDIMENTO


async def test_contagem_de_chamados_do_robo_nao_conta_linha_sem_ref(db):
    """O `coalesce` do SQL: origem Atendimento sem ref não é do robô (nem NULL)."""
    db.add(Chamado(origem="atendimento", canal="api", plataforma="ml"))
    await db.commit()
    n = (
        await db.execute(
            select(func.count()).select_from(Chamado).where(~svc.do_robo_de_reclamacoes_sql())
        )
    ).scalar_one()
    assert n == 1


# ---------------------------------------------------------------- migration 0631

_VERSOES = Path(__file__).resolve().parent.parent / "alembic" / "versions"


def _migracao():
    spec = importlib.util.spec_from_file_location(
        "migration_0631", _VERSOES / "0631_atendimento_reclamacoes_chamado.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _coluna(db, schema: str) -> list[tuple]:
    return [
        tuple(r)
        for r in (
            await db.execute(
                text(
                    "SELECT column_name, data_type, is_nullable, column_default"
                    " FROM information_schema.columns WHERE table_schema = :s"
                    " AND table_name = 'atendimento_reclamacoes'"
                    " AND column_name = 'chamado_aberto_em'"
                ),
                {"s": schema},
            )
        ).all()
    ]


async def _passo(db, mod, nome: str) -> None:
    def _rodar(conn) -> None:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            getattr(mod, nome)()

    conn = await db.connection()
    await conn.run_sync(_rodar)
    await db.commit()


async def test_migration_0631_sobe_igual_ao_modelo_e_desce(db):
    mod = _migracao()
    assert mod.revision == "0631_atendimento_reclamacoes_chamado"
    modelo = Base.metadata.schema
    r = f"{modelo}_m0631"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{r}"'))
    await db.execute(
        text(f'CREATE TABLE "{r}".atendimento_reclamacoes (id int PRIMARY KEY, status text)')
    )
    await db.execute(text(f"INSERT INTO \"{r}\".atendimento_reclamacoes VALUES (1, 'opened')"))
    await db.commit()
    mod.SCHEMA = r
    try:
        await _passo(db, mod, "upgrade")
        esperado = [("chamado_aberto_em", "timestamp with time zone", "YES", None)]
        assert await _coluna(db, r) == await _coluna(db, modelo) == esperado
        # nada retroativo
        linha = (
            await db.execute(text(f'SELECT chamado_aberto_em FROM "{r}".atendimento_reclamacoes'))
        ).one()
        assert tuple(linha) == (None,)
        await _passo(db, mod, "downgrade")
        assert await _coluna(db, r) == []
        await _passo(db, mod, "upgrade")
        assert len(await _coluna(db, r)) == 1
    finally:
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
        await db.commit()
