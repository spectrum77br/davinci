"""Atendimento › Mensagens (M-1059, 17/12/2026): as leituras da lista.

Aprovado pelo dono em 17/12/2026 (Prévia 186): a aba junta as mensagens automáticas
de EVENTO — as 5 da Amazon (e-mail ao comprador) e as do chat da Shopee e da TikTok.
Só o administrador lê (403 `admin_only` antes de tudo, também antes do 404 da chave
desconhecida). Fora o menu, as respostas das opções, o "aguarde" e o ML.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest

from app.config import get_settings
from app.models import (
    AtendimentoAutomacaoRegistro,
    Logistica,
    LogisticaMensagemCliente,
    UserRole,
)
from app.routers import atendimento as rota
from app.routers import atendimento_automacoes as rota_auto
from app.services import logistica_cliente_mensagens as msgs_amazon
from app.services.atendimento import automacoes_catalogo as cat
from tests.test_atendimento_automacoes_motor import _loja, _regra

URL = "/api/atendimento/mensagens"
RELAY = "teste-relay@marketplace.amazon.com.br"


@pytest.fixture(autouse=True)
def _chaves(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "atendimento_leitura_ativa", True)
    monkeypatch.setattr(s, "atendimento_automacoes_ativa", True)
    monkeypatch.setattr(s, "atendimento_automacoes_envio", False)
    monkeypatch.setattr(s, "atendimento_envio_ativo", False)
    monkeypatch.setattr(s, "amazon_mensagens_cliente", False)
    monkeypatch.setattr(s, "shopee_mensagens_comprador", True)
    monkeypatch.setattr(s, "atendimento_automacoes_shopee_auto_reply", False)
    monkeypatch.setattr(rota, "SO_ADMIN", False)
    return s


@pytest.fixture
async def admin(make_user, auth_as):
    u = await make_user(role=UserRole.ADMIN)
    auth_as(u)
    return u


async def _pedido_amazon(db, pedido: str, conta: str = "kia") -> Logistica:
    row = Logistica(
        data=date(2026, 12, 1),
        pedido_marketplace=pedido,
        plataforma="Amazon",
        conta=conta,
    )
    db.add(row)
    await db.flush()
    return row


async def _enviada(db, row: Logistica, evento: str, **campos) -> LogisticaMensagemCliente:
    m = LogisticaMensagemCliente(
        logistica_id=row.id,
        evento=evento,
        destinatario=RELAY,
        assunto="assunto",
        corpo="corpo",
        **campos,
    )
    db.add(m)
    await db.commit()
    return m


def _por_chave(corpo: dict) -> dict[str, dict]:
    return {x["chave"]: x for x in corpo["linhas"]}


# ─────────────── a lista ───────────────


async def test_so_as_de_evento_22_linhas_com_situacao_e_nome_curto(client, admin):
    r = await client.get(URL)
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["envio_amazon_ligado"] is False
    assert "envio_automacoes" in corpo["chaves"]
    linhas = corpo["linhas"]
    por_plat = {
        p: [x for x in linhas if x["plataforma"] == p] for p in ("Amazon", "Shopee", "TikTok")
    }
    assert [len(por_plat[p]) for p in ("Amazon", "Shopee", "TikTok")] == [5, 11, 6]
    assert len(linhas) == 22
    chaves = {x["chave"] for x in linhas}
    # Fora: o menu, as opções, o "aguarde" e o ML.
    for fora in ("shopee_menu", "shopee_opcao_1", "shopee_aguarde", "tiktok_aguarde", "ml_menu"):
        assert fora not in chaves, fora
    assert not [c for c in chaves if "opcao_" in c or c.startswith("ml_")]
    # Toda chave tem a frase da situação (nenhuma com o "—").
    for x in linhas:
        assert x["situacao"] == rota_auto.SITUACAO[x["chave"]], x["chave"]
        assert x["situacao"] != "—"
    assert set(rota_auto.SITUACAO) == chaves
    # O nome sem o trecho entre parênteses, sem o que vem depois de " — " e sem aspas.
    p = _por_chave(corpo)
    assert p["shopee_entregue"]["mensagem"] == "Entregue"
    assert p["shopee_nao_pago_lembrete"]["mensagem"] == "Pedido não pago, lembrete"
    assert p["shopee_duvida_2h"]["mensagem"] == "Ficou alguma dúvida?"
    assert p["shopee_pos_conclusao"]["mensagem"] == "Pós-conclusão"
    assert p["amazon_entregue"]["mensagem"] == msgs_amazon.EVENTO_LABELS_PT["entregue"]
    assert p["amazon_entregue"]["canal"] == "E-mail" and p["shopee_entregue"]["canal"] == "Chat"
    # Por plataforma e depois pela mensagem (A–Z).
    ordem = ["Amazon", "Shopee", "TikTok"]
    chaves_ordem = [(ordem.index(x["plataforma"]), x["mensagem"].casefold()) for x in linhas]
    assert chaves_ordem == sorted(chaves_ordem)
    # Os campos da Amazon sem o nº do pedido no Bling.
    det = p["amazon_rastreio"]["detalhe"]
    assert "pedido_bling" not in det["campos"] and "pedido_amazon" in det["campos"]
    assert det["evento"] == "rastreio" and det["ativo"] is True


async def test_contas_ligadas_texto_e_textos_iguais(db, client, admin):
    barbosa, _ = await _loja(db, admin, "barbosa")
    kfa, _ = await _loja(db, admin, "kfa")
    await _loja(db, admin, "mega")
    await _regra(db, kfa, "shopee_pos_conclusao", modo="enviar")
    await _regra(
        db,
        barbosa,
        "shopee_pos_conclusao",
        modo="simular",
        partes=[{"tipo": "texto", "texto": "Oi, {comprador}, chegou tudo certo?"}],
    )
    r = await client.get(URL)
    assert r.status_code == 200, r.text
    p = _por_chave(r.json())
    pos = p["shopee_pos_conclusao"]
    assert pos["contas_ligadas"] == "1 de 3"
    # O texto é o da 1ª loja em enviar (kfa, o padrão), não o da barbosa.
    padrao = " / ".join(
        x["texto"]
        for x in cat.partes_padrao(cat.CATALOGO["shopee_pos_conclusao"], "kfa")
        if x.get("texto")
    )
    assert pos["texto"] == padrao
    assert pos["detalhe"]["textos_iguais"] is False
    assert [x["loja"] for x in pos["detalhe"]["lojas"]] == sorted(
        x["loja"] for x in pos["detalhe"]["lojas"]
    )
    assert {x["modo"] for x in pos["detalhe"]["lojas"]} == {"enviar", "simular", "desligado"}
    for x in pos["detalhe"]["lojas"]:
        assert {
            "integration_id",
            "partes",
            "pode_enviar",
            "por_que_nao_enviar",
            "pode_trocar",
        } <= set(x)
    # Nenhuma loja em enviar: "Nenhuma".
    assert p["shopee_convite"]["contas_ligadas"] == "Nenhuma"
    # A TikTok sem loja nenhuma: "Nenhuma" e sem texto.
    assert p["tiktok_convite"]["contas_ligadas"] == "Nenhuma"
    assert p["tiktok_convite"]["texto"] == ""
    # A Amazon: "Todas" com o evento ativo; "Nenhuma" desligado.
    assert p["amazon_rastreio"]["contas_ligadas"] == "Todas"
    await msgs_amazon.salvar_template(
        db,
        "rastreio",
        assunto="Pedido {pedido_amazon}",
        corpo="Seu pedido {pedido_amazon} saiu.",
        ativo=False,
    )
    p = _por_chave((await client.get(URL)).json())
    assert p["amazon_rastreio"]["contas_ligadas"] == "Nenhuma"
    assert p["amazon_rastreio"]["texto"] == "Seu pedido {pedido_amazon} saiu."


async def test_avaliacao_junta_resposta_publica_e_texto(db, client, admin):
    loja, _ = await _loja(db, admin, "barbosa")
    await _regra(
        db,
        loja,
        "shopee_avaliacao_boa",
        modo="simular",
        partes=[
            {"tipo": "resposta_publica", "texto": "Obrigado pela avaliação!"},
            {"tipo": "texto", "texto": "Oi, {comprador}, obrigado!"},
        ],
    )
    p = _por_chave((await client.get(URL)).json())
    assert (
        p["shopee_avaliacao_boa"]["texto"]
        == "Obrigado pela avaliação! / Oi, {comprador}, obrigado!"
    )


async def test_enviadas_7d_so_os_ultimos_7_dias(db, client, admin):
    agora = datetime.now(UTC)
    for i, dias in enumerate((1, 6, 8, 30)):
        row = await _pedido_amazon(db, f"701-0000000-000000{i}")
        await _enviada(db, row, "entregue", enviado_em=agora - timedelta(days=dias))
    # Falhou (sem envio) não conta.
    row = await _pedido_amazon(db, "701-0000000-0000009")
    await _enviada(db, row, "entregue", erro="mailjet 500", tentativas=3)
    # O chat: 2 enviadas em 7 dias, 1 antes.
    loja, _ = await _loja(db, admin, "barbosa")
    regra = await _regra(db, loja, "shopee_entregue", modo="enviar")
    for dias in (1, 3, 9):
        db.add(
            AtendimentoAutomacaoRegistro(
                automacao="shopee_entregue",
                regra_id=regra.id,
                regra_versao=1,
                integration_id=loja.id,
                plataforma="shopee",
                alvo="pedido",
                chave=f"pedido:{uuid4().hex}",
                pedido=f"2512{dias:02d}ABC",
                evento_em=agora - timedelta(days=dias, minutes=5),
                visto_em=agora - timedelta(days=dias, minutes=5),
                devido_em=agora - timedelta(days=dias),
                decidido_em=agora - timedelta(days=dias),
                estado="enviado",
                modo="enviar",
                duoke="nao_mandou",
            )
        )
    await db.commit()
    p = _por_chave((await client.get(URL)).json())
    assert p["amazon_entregue"]["enviadas_7d"] == 2
    assert p["amazon_entregue"]["detalhe"]["enviadas_total"] == 4
    assert p["amazon_rastreio"]["enviadas_7d"] == 0
    assert p["shopee_entregue"]["enviadas_7d"] == 2


# ─────────────── o histórico ───────────────


async def test_historico_amazon_sem_destinatario_com_falhou_sem_pendente(db, client, admin):
    agora = datetime.now(UTC)
    a = await _pedido_amazon(db, "701-1111111-1111111", conta="kia")
    b = await _pedido_amazon(db, "701-2222222-2222222", conta="vr")
    c = await _pedido_amazon(db, "701-3333333-3333333")
    await _enviada(db, a, "rastreio", enviado_em=agora - timedelta(hours=5), tentativas=1)
    await _enviada(db, b, "rastreio", erro="mailjet 500", tentativas=3)
    await _enviada(db, c, "rastreio")  # pendente: não entra
    r = await client.get(f"{URL}/amazon_rastreio/historico")
    assert r.status_code == 200, r.text
    linhas = r.json()
    assert [x["pedido"] for x in linhas] == ["701-2222222-2222222", "701-1111111-1111111"]
    assert [x["situacao"] for x in linhas] == ["Falhou", "Enviada"]
    assert linhas[0]["conta"] == "vr" and linhas[0]["tentativas"] == 3
    assert set(linhas[0]) == {"data", "conta", "pedido", "situacao", "tentativas"}
    assert RELAY not in r.text and "mailjet" not in r.text
    r = await client.get(f"{URL}/amazon_rastreio/historico", params={"limite": 1})
    assert len(r.json()) == 1
    r = await client.get(f"{URL}/amazon_rastreio/historico", params={"limite": 101})
    assert r.status_code == 422


async def test_historico_chat_so_enviadas_e_chave_desconhecida_404(db, client, admin):
    agora = datetime.now(UTC)
    loja, _ = await _loja(db, admin, "barbosa")
    regra = await _regra(db, loja, "shopee_entregue", modo="enviar")
    for estado, pedido, horas in (("enviado", "251201AAA", 2), ("simulado", "251201BBB", 1)):
        db.add(
            AtendimentoAutomacaoRegistro(
                automacao="shopee_entregue",
                regra_id=regra.id,
                regra_versao=1,
                integration_id=loja.id,
                plataforma="shopee",
                alvo="pedido",
                chave=f"pedido:{pedido}",
                pedido=pedido,
                evento_em=agora - timedelta(hours=horas, minutes=5),
                visto_em=agora - timedelta(hours=horas, minutes=5),
                devido_em=agora - timedelta(hours=horas),
                decidido_em=agora - timedelta(hours=horas),
                estado=estado,
                modo="enviar" if estado == "enviado" else "simular",
                duoke="nao_mandou",
            )
        )
    await db.commit()
    r = await client.get(f"{URL}/shopee_entregue/historico")
    assert r.status_code == 200, r.text
    [linha] = r.json()
    assert linha["pedido"] == "251201AAA" and linha["situacao"] == "Enviada"
    assert linha["conta"]
    for chave in ("shopee_menu", "ml_menu", "amazon_nada", "qualquer"):
        r = await client.get(f"{URL}/{chave}/historico")
        assert r.status_code == 404, chave
        assert r.json()["detail"]["code"] == "automacao_nao_encontrada"


async def test_so_admin_le_e_o_403_vem_antes_do_404(client, make_user, auth_as):
    u = await make_user(
        permissions={
            "atendimento": {"view": True, "edit": True},
            "atendimento_caixa": {"view": True},
        }
    )
    auth_as(u)
    for caminho in (URL, f"{URL}/amazon_rastreio/historico", f"{URL}/qualquer/historico"):
        r = await client.get(caminho)
        assert r.status_code == 403, caminho
        assert r.json()["detail"]["code"] == "admin_only"


# ─────────────── M-1066: ligar uma conta sem as confirmações do Duoke e do critério ───────────────


@pytest.fixture
def _envio_ligado(_chaves):
    _chaves.atendimento_automacoes_envio = True
    _chaves.atendimento_envio_ativo = True
    return _chaves


@pytest.mark.parametrize(
    "corpo",
    [
        {"modo": "enviar"},
        # Quem ainda mandar os dois campos de antes não leva erro: são ignorados.
        {"modo": "enviar", "desliguei_no_duoke": True, "troca_sem_criterio": True},
        {"modo": "enviar", "desliguei_no_duoke": False, "troca_sem_criterio": False},
    ],
)
async def test_patch_para_enviar_sem_duoke_nem_criterio(db, client, admin, _envio_ligado, corpo):
    loja, _ = await _loja(db, admin, "mini", "tiktok")
    # Uma regra em simular sem caso nenhum: o critério da troca NÃO passou nesta loja.
    await _regra(db, loja, "tiktok_duvida_2h", modo="simular")
    lista = await client.get(
        "/api/atendimento/automacoes", params={"plataforma": "tiktok", "dias": 7}
    )
    duvida = next(a for a in lista.json()["automacoes"] if a["codigo"] == "tiktok_duvida_2h")
    assert duvida["lojas"][0]["pode_trocar"] is False
    r = await client.patch(f"/api/atendimento/automacoes/tiktok_duvida_2h/{loja.id}", json=corpo)
    assert r.status_code == 200, r.text
    assert r.json()["regra"]["modo"] == "enviar" and r.json()["regra"]["enviar_desde"]
    # A lista da aba Mensagens conta a loja ligada.
    p = _por_chave((await client.get(URL)).json())
    assert p["tiktok_duvida_2h"]["contas_ligadas"] == "1 de 1"


async def test_os_bloqueios_reais_continuam(db, client, admin, _chaves):
    loja, canal = await _loja(db, admin, "mini", "tiktok")
    url = f"/api/atendimento/automacoes/tiktok_duvida_2h/{loja.id}"
    # A chave de envio desligada: 409, como antes.
    r = await client.patch(url, json={"modo": "enviar"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "envio_desligado"
    _chaves.atendimento_automacoes_envio = True
    _chaves.atendimento_envio_ativo = True
    # A que só simula: 409 so_simulacao.
    r = await client.patch(
        f"/api/atendimento/automacoes/tiktok_pedido_recebido/{loja.id}", json={"modo": "enviar"}
    )
    assert r.status_code == 409 and r.json()["detail"]["code"] == "so_simulacao"
    # A loja sem acesso: 409 loja_sem_acesso.
    canal.status = "sem_escopo"
    await db.commit()
    r = await client.patch(url, json={"modo": "enviar"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "loja_sem_acesso"
