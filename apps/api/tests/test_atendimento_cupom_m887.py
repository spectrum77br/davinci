"""A aba Cupom da ficha do pedido na Caixa (M-887, 15/12/2026): `brinde.bloco_cupom` e o
`cupom` do /painel.

O pedido: "aparece na aba Cupom do resumo" o brinde da oferta do pedido não pago, sem a palavra
Bling. O que estes testes seguram:

- a loja: a dada, a da oferta, a do índice, ou só a plataforma, pela loja do pedido;
- a faixa e o brinde são os prometidos na oferta; sem promessa, a mesma conta; a oferta de antes
  da M-881 mostra o brinde da mensagem que o cliente leu;
- a mensagem é a parte de texto (na Shopee a 1ª é o cartão), e a que falhou não saiu;
- fora da Shopee e do TikTok, `sem_oferta`: centro, total e faixa só informam;
- o pago e o "aguardando pagamento"; nada do comprador no bloco;
- nenhum texto do brinde fala em Bling, e o `incerto` gravado com a frase de antes segue voltando.

Dados inventados; só o banco de teste.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text, update

from app.models import (
    AtendimentoAutomacaoRegistro,
    AtendimentoBrinde,
    AtendimentoConversa,
    AtendimentoMensagem,
    AtendimentoPedidoComprador,
    BlingOrder,
    Integration,
    IntegrationPlatform,
    StoreInfo,
)
from app.security.cipher import encrypt_json
from app.services.atendimento import automacoes_catalogo as cat
from app.services.atendimento import brinde, brinde_auto
from tests.test_atendimento_automacoes_simulacao import pessoa  # noqa: F401 — a fixture
from tests.test_atendimento_brinde_faixas_m881 import _contas
from tests.test_atendimento_brinde_oferta import CELULAR, MALA

PEDIDO = "261214FAKE01"
OFERTA = "Oi! Finalizando o pagamento, você ganha 1 Fone bluetooth Uranyx de presente. 🎁"
CHAVES = {
    "plataforma",
    "pago",
    "centro",
    "total",
    "piso",
    "ate",
    "nome",
    "codigo",
    "pedido_criado",
    "mensagem",
    "aguardando_pagamento",
    "situacao",
    "sem_oferta",
}


def _ha(**kw) -> datetime:
    return datetime.now(UTC).replace(microsecond=0) - timedelta(**kw)


class Caso:
    """A fábrica de um pedido: a loja, o índice, a oferta com as mensagens, o espelho."""

    def __init__(self, db, dono):
        self.db, self.dono = db, dono

    async def loja(self, plataforma: str, *contas: tuple[str, ...]) -> Integration:
        integ = Integration(
            user_id=self.dono.id,
            platform=IntegrationPlatform(plataforma),
            name=f"loja-{uuid4().hex[:6]}",
            credentials=encrypt_json({"access_token": "t"}),
        )
        self.db.add(integ)
        await self.db.commit()
        if contas:
            await _contas(self.db, integ, *contas)
        return integ

    async def conversa(self, integ, plataforma: str, pedido: str | None = PEDIDO):
        c = AtendimentoConversa(
            integration_id=integ.id if integ is not None else None,
            plataforma=plataforma,
            canal="chat",
            externo_id=f"conv-{uuid4().hex[:8]}",
            pedido_marketplace=pedido,
        )
        self.db.add(c)
        await self.db.commit()
        return c

    async def indice(self, integ, plataforma: str, **campos) -> None:
        valores = {
            "pedido": PEDIDO,
            "comprador_id": "901",
            "criado_em": _ha(hours=4),
            "total": 2182.95,
            "status": "UNPAID",
            "itens_resumo": CELULAR,
            **campos,
        }
        self.db.add(
            AtendimentoPedidoComprador(integration_id=integ.id, plataforma=plataforma, **valores)
        )
        await self.db.commit()

    async def oferta(self, integ, conversa, plataforma: str, *, promessa=True, partes=None):
        """A oferta enviada: na Shopee, o cartão do pedido e depois o texto."""
        if partes is None:
            partes = [("texto", OFERTA, "enviada", _ha(minutes=50))]
            if plataforma == "shopee":
                partes.insert(0, ("pedido", None, "enviada", _ha(minutes=51)))
        ids = []
        for tipo, texto, status, quando in partes:
            m = AtendimentoMensagem(
                conversa_id=conversa.id,
                autor="loja",
                origem="sistema",
                tipo=tipo,
                texto=texto,
                status=status,
                enviada_em=quando,
            )
            self.db.add(m)
            await self.db.flush()
            ids.append(str(m.id))
        if promessa is True:
            _, promessa = cat.conta_do_brinde({"celular", "eletro"}, CELULAR, 2182.95)
        self.db.add(
            AtendimentoAutomacaoRegistro(
                automacao=f"{plataforma}_nao_pago_brinde",
                integration_id=integ.id,
                plataforma=plataforma,
                alvo="pedido",
                chave=f"pedido:{PEDIDO}",
                pedido=PEDIDO,
                conversa_id=conversa.id,
                devido_em=_ha(hours=1),
                estado="enviado",
                mensagem_ids=ids,
                brinde=promessa or None,
            )
        )
        await self.db.commit()

    async def em_pedidos(
        self, *itens: tuple[str, str], loja: str = "7301", situacao="6", total=2182.95, n="390101"
    ) -> None:
        for i, (sku, nome) in enumerate(itens):
            self.db.add(
                BlingOrder(
                    bling_id=int(n) + 500000,
                    item_index=i,
                    numero=n,
                    numeroloja=PEDIDO,
                    situacao=situacao,
                    loja=loja,
                    total=total,
                    item_codigo=sku,
                    item_descricao=nome,
                    item_quantidade=1,
                    data=datetime.now(UTC),
                )
            )
        await self.db.commit()

    async def cadastro(self, plataforma: str, loja: str = "7301") -> None:
        self.db.add(
            StoreInfo(
                user_id=self.dono.id,
                platform=plataforma,
                account_name="conta inventada",
                bling_store_id=loja,
            )
        )
        await self.db.commit()


@pytest.fixture
async def caso(db, make_user):
    return Caso(db, await make_user())


# ─────────────── a oferta: Shopee e TikTok ───────────────


async def test_shopee_com_promessa_a_foto_3(db, caso):
    integ = await caso.loja("shopee", ("celular",), ("eletro",))
    conversa = await caso.conversa(integ, "shopee")
    await caso.indice(integ, "shopee")
    await caso.oferta(integ, conversa, "shopee")

    b = await brinde.bloco_cupom(db, PEDIDO)

    assert set(b) == CHAVES, "nada do comprador no bloco"
    mensagem = b.pop("mensagem")
    assert b == {
        "plataforma": "shopee",
        "pago": False,
        "centro": "celular",
        "total": 2182.95,
        "piso": 1601,
        "ate": 2200,
        "nome": "Uranyx Fone bluetooth",
        "codigo": "a003",
        "pedido_criado": b["pedido_criado"],
        "aguardando_pagamento": True,
        "situacao": None,
        "sem_oferta": False,
    }
    assert datetime.fromisoformat(b["pedido_criado"]) <= _ha(hours=4)
    # A 2ª parte, o texto: a 1ª é o cartão do pedido.
    assert mensagem["texto"] == OFERTA
    assert datetime.fromisoformat(mensagem["enviada_em"]) <= _ha(minutes=50)
    # Com a loja, e só pela conversa (a que não tem o nº do pedido), o mesmo bloco.
    for args in ((PEDIDO, integ.id), (None, integ.id, conversa.id), ("", None, conversa.id)):
        assert await brinde.bloco_cupom(db, *args) == {**b, "mensagem": mensagem}, args
    # Outra loja não empresta a oferta nem o índice desta.
    outra = await caso.loja("shopee", ("mala",))
    assert await brinde.bloco_cupom(db, PEDIDO, outra.id) is None


async def test_tiktok_com_uma_parte_so(db, caso):
    integ = await caso.loja("tiktok", ("celular",))
    conversa = await caso.conversa(integ, "tiktok")
    await caso.indice(integ, "tiktok", total=2201)
    _, promessa = cat.conta_do_brinde({"celular"}, CELULAR, 2201)
    await caso.oferta(integ, conversa, "tiktok", promessa=promessa)
    b = await brinde.bloco_cupom(db, PEDIDO, integ.id)
    assert (b["plataforma"], b["sem_oferta"], b["nome"], b["codigo"]) == (
        "tiktok",
        False,
        "Uranyx Relógio",
        "a004",
    )
    assert (b["piso"], b["ate"]) == (2201, None), "a última faixa não tem fim"
    assert b["mensagem"]["texto"] == OFERTA


async def test_pago_com_outro_valor_o_total_e_o_de_agora_e_a_faixa_a_prometida(db, caso):
    """O cliente pagou com cupom, 620,00: o brinde é o prometido, e o total é o da venda."""
    integ = await caso.loja("shopee", ("celular",))
    conversa = await caso.conversa(integ, "shopee")
    await caso.indice(integ, "shopee", total=620, status="READY_TO_SHIP")
    await caso.oferta(integ, conversa, "shopee")
    await caso.em_pedidos(("dg057+a001", "Celular inventado"), ("a003", "Fone"), total=620)
    db.add(
        AtendimentoBrinde(integration_id=integ.id, pedido=PEDIDO, estado="adicionado", tipo="fone")
    )
    await db.commit()
    b = await brinde.bloco_cupom(db, PEDIDO, integ.id)
    assert (b["pago"], b["aguardando_pagamento"], b["situacao"]) == (True, False, "adicionado")
    assert (b["total"], b["piso"], b["ate"], b["codigo"]) == (620, 1601, 2200, "a003")


async def test_a_oferta_de_antes_mostra_o_brinde_da_mensagem(db, caso):
    """Sem promessa, quem entra no pagamento é o AirTag que a mensagem prometeu, não o da faixa."""
    integ = await caso.loja("shopee", ("celular",))
    conversa = await caso.conversa(integ, "shopee")
    await caso.indice(integ, "shopee")
    await caso.oferta(integ, conversa, "shopee", promessa=None)
    b = await brinde.bloco_cupom(db, PEDIDO, integ.id)
    assert (b["nome"], b["codigo"]) == ("Uranyx Tag", "a019")
    assert (b["centro"], b["piso"], b["ate"]) == ("celular", 1601, 2200)


async def test_sem_oferta_enviada_faz_a_mesma_conta(db, caso):
    integ = await caso.loja("shopee", ("mala",))
    await caso.indice(integ, "shopee", total=292, itens_resumo=MALA)
    b = await brinde.bloco_cupom(db, PEDIDO)
    assert (b["centro"], b["piso"], b["ate"]) == ("mala", None, 299)
    assert (b["nome"], b["codigo"], b["mensagem"]) == (None, None, None)
    assert b["aguardando_pagamento"] is True, "espera o pagamento, com ou sem mensagem"
    await db.execute(update(AtendimentoPedidoComprador).values(total=501))
    await db.commit()
    b = await brinde.bloco_cupom(db, PEDIDO)
    assert (b["nome"], b["codigo"], b["ate"]) == ("Uranyx Tag", "a019", None)


@pytest.mark.parametrize("plataforma", ["shopee", "tiktok"])
async def test_pagou_sem_receber_a_oferta_nao_tem_brinde(db, caso, plataforma):
    """Nada entra no pedido de quem pagou na hora: a aba não promete. O resto só informa."""
    integ = await caso.loja(plataforma, ("celular",))
    await caso.indice(integ, plataforma, status="READY_TO_SHIP")
    await caso.em_pedidos(("dg057+a001", CELULAR))
    b = await brinde.bloco_cupom(db, PEDIDO, integ.id)
    assert (b["nome"], b["codigo"], b["mensagem"], b["pago"]) == (None, None, None, True)
    assert (b["centro"], b["total"], b["piso"], b["ate"]) == ("celular", 2182.95, 1601, 2200)
    assert b["sem_oferta"] is False
    # Alguém pôs o brinde à mão: a linha dele basta.
    db.add(AtendimentoBrinde(integration_id=integ.id, pedido=PEDIDO, estado="adicionado"))
    await db.commit()
    b = await brinde.bloco_cupom(db, PEDIDO, integ.id)
    assert (b["nome"], b["codigo"], b["situacao"]) == (
        "Uranyx Fone bluetooth",
        "a003",
        "adicionado",
    )


async def test_aguardando_o_pagamento_tem_o_brinde_da_faixa(db, caso):
    integ = await caso.loja("shopee", ("celular",))
    await caso.indice(integ, "shopee")
    b = await brinde.bloco_cupom(db, PEDIDO, integ.id)
    assert (b["nome"], b["codigo"]) == ("Uranyx Fone bluetooth", "a003")
    assert (b["aguardando_pagamento"], b["mensagem"]) == (True, None)
    # Passou do prazo de pagar, ou cancelou: já não vai entrar.
    for campos in ({"status": "CANCELLED"}, {"status": "UNPAID", "criado_em": _ha(days=9)}):
        await db.execute(update(AtendimentoPedidoComprador).values(**campos))
        await db.commit()
        b = await brinde.bloco_cupom(db, PEDIDO, integ.id)
        assert (b["nome"], b["codigo"], b["centro"]) == (None, None, "celular"), campos


async def test_pago_depois_da_oferta_mantem_o_brinde(db, caso):
    integ = await caso.loja("shopee", ("celular",))
    conversa = await caso.conversa(integ, "shopee")
    await caso.indice(integ, "shopee", status="READY_TO_SHIP")
    await caso.oferta(integ, conversa, "shopee")
    await caso.em_pedidos(("dg057+a001", CELULAR))
    b = await brinde.bloco_cupom(db, PEDIDO, integ.id)
    assert (b["nome"], b["codigo"], b["pago"]) == ("Uranyx Fone bluetooth", "a003", True)


async def test_a_parte_que_falhou_nao_e_mensagem(db, caso):
    integ = await caso.loja("shopee", ("celular",))
    conversa = await caso.conversa(integ, "shopee")
    await caso.indice(integ, "shopee")
    await caso.oferta(
        integ,
        conversa,
        "shopee",
        partes=[
            ("pedido", None, "enviada", _ha(minutes=51)),
            ("texto", OFERTA, "falhou", None),
        ],
    )
    b = await brinde.bloco_cupom(db, PEDIDO, integ.id)
    assert b["mensagem"] is None and b["nome"] == "Uranyx Fone bluetooth"


@pytest.mark.parametrize(
    ("status", "criado_h", "em_pedidos", "aguardando", "pago"),
    [
        ("UNPAID", 4, False, True, False),
        ("UNPAID", 24 * 4, False, False, False),  # passou da janela de quem ainda pode pagar
        ("UNPAID", 4, True, False, True),  # já chegou a Pedidos: pago, o índice é que atrasou
        ("READY_TO_SHIP", 4, False, False, True),  # pago, a caminho de Pedidos
        ("CANCELLED", 4, False, False, False),
        (None, 4, False, False, False),
    ],
)
async def test_pago_e_aguardando_pagamento(
    db, caso, status, criado_h, em_pedidos, aguardando, pago
):
    integ = await caso.loja("shopee", ("celular",))
    await caso.indice(integ, "shopee", status=status, criado_em=_ha(hours=criado_h))
    if em_pedidos:
        await caso.em_pedidos(("dg057+a001", "Celular inventado"))
    b = await brinde.bloco_cupom(db, PEDIDO, integ.id)
    assert (b["aguardando_pagamento"], b["pago"]) == (aguardando, pago)


# ─────────────── sem oferta ───────────────


async def test_amazon_a_foto_3(db, caso):
    integ = await caso.loja("amazon", ("mala",))
    await caso.em_pedidos(("mala-p", "Mala de bordo inventada"), total=292)
    b = await brinde.bloco_cupom(db, PEDIDO, integ.id)
    assert b == {
        "plataforma": "amazon",
        "pago": True,
        "centro": "mala",
        "total": 292.0,
        "piso": None,
        "ate": 299,
        "nome": None,
        "codigo": None,
        "pedido_criado": None,
        "mensagem": None,
        "aguardando_pagamento": False,
        "situacao": None,
        "sem_oferta": True,
    }
    # Com o valor da 2ª faixa: a faixa informa, o brinde continua vazio.
    await db.execute(update(BlingOrder).values(total=501))
    await db.commit()
    b = await brinde.bloco_cupom(db, PEDIDO, integ.id)
    assert (b["piso"], b["ate"], b["nome"], b["codigo"]) == (501, None, None, None)


async def test_so_o_numero_a_plataforma_vem_da_loja_do_pedido(db, caso):
    """Sem conta ligada: a plataforma pela loja do pedido, e o centro só pelo item."""
    await caso.cadastro("mercadolivre")
    await caso.em_pedidos(("dg057+a001", CELULAR), ("a019", "Uranyx Tag"), total=1100)
    b = await brinde.bloco_cupom(db, PEDIDO)
    assert (b["plataforma"], b["sem_oferta"], b["pago"]) == ("ml", True, True)
    assert (b["centro"], b["total"], b["piso"], b["ate"]) == ("celular", 1100.0, 650, 1600)
    assert (b["nome"], b["codigo"], b["pedido_criado"]) == (None, None, None)


@pytest.mark.parametrize(
    ("plataforma", "situacao", "pago"),
    [
        # A AliExpress e a Shein entram em Em aberto antes de a loja receber.
        ("aliexpress", "6", False),
        ("shein", "6", False),
        ("aliexpress", "83955", False),
        ("aliexpress", "12", False),
        ("aliexpress", "9", True),
        ("shein", "15", True),
        ("ml", "6", True),
    ],
)
async def test_pago_so_quando_ha_prova(db, caso, plataforma, situacao, pago):
    await caso.cadastro(plataforma)
    await caso.em_pedidos(("dg057+a001", CELULAR), situacao=situacao)
    b = await brinde.bloco_cupom(db, PEDIDO)
    assert (b["plataforma"], b["pago"], b["sem_oferta"]) == (plataforma, pago, True)


async def test_pedido_em_dobro_le_o_vivo_e_o_desconhecido_e_none(db, caso):
    assert await brinde.bloco_cupom(db, PEDIDO) is None
    assert await brinde.bloco_cupom(db, None) is None
    assert await brinde.bloco_cupom(db, " ", None, uuid4()) is None
    await caso.cadastro("amazon")
    await caso.em_pedidos(("mala-p", MALA), total=700, situacao="12", n="390102")
    await caso.em_pedidos(("mala-p", MALA), total=400)
    assert (await brinde.bloco_cupom(db, PEDIDO))["total"] == 400.0


# ─────────────── o /painel ───────────────


async def _painel(client, conversa) -> dict:
    r = await client.get(f"/api/atendimento/conversas/{conversa.id}/painel")
    assert r.status_code == 200, r.text
    return r.json()


async def test_o_painel_traz_o_cupom_tambem_sem_pedido_pago(db, caso, client, pessoa):  # noqa: F811
    caso.dono = pessoa
    integ = await caso.loja("shopee", ("celular",))
    conversa = await caso.conversa(integ, "shopee")
    await caso.indice(integ, "shopee")
    await caso.oferta(integ, conversa, "shopee")
    painel = await _painel(client, conversa)
    assert painel["pedido"] is None and painel["brinde"] is None
    cupom = painel["cupom"]
    assert set(cupom) == CHAVES
    assert (cupom["nome"], cupom["aguardando_pagamento"], cupom["pago"]) == (
        "Uranyx Fone bluetooth",
        True,
        False,
    )
    assert cupom["mensagem"]["texto"] == OFERTA and "901" not in str(cupom)
    # A conversa sem o nº do pedido: o da oferta enviada nela.
    await db.execute(update(AtendimentoConversa).values(pedido_marketplace=None))
    await db.commit()
    assert (await _painel(client, conversa))["cupom"] == cupom
    # Pago e em Pedidos: o cupom e o bloco do brinde, os dois.
    await db.execute(update(AtendimentoConversa).values(pedido_marketplace=PEDIDO))
    await db.commit()
    await caso.em_pedidos(("dg057+a001", "Celular inventado"))
    painel = await _painel(client, conversa)
    assert painel["cupom"]["pago"] is True and painel["cupom"]["aguardando_pagamento"] is False
    assert painel["brinde"]["rotulo"] == "Uranyx Fone bluetooth"


def test_zap_site_e_instagram_sem_cupom():
    from app.routers import atendimento_painel as rota

    for p in (rota._painel_externo("site"), rota._painel_externo("facebook")):
        assert p.cupom is None
    assert rota._painel_do_instagram().cupom is None


async def test_o_cupom_que_quebra_nao_derruba_o_painel(
    db,
    caso,
    client,
    pessoa,  # noqa: F811
    monkeypatch,
):
    caso.dono = pessoa
    integ = await caso.loja("shopee", ("celular",))
    conversa = await caso.conversa(integ, "shopee")
    await caso.em_pedidos(("dg057+a001", "Celular inventado"))

    async def _quebra(session, *_a, **_k):
        await session.execute(text("SELECT 1/0"))

    monkeypatch.setattr(brinde, "bloco_cupom", _quebra)
    painel = await _painel(client, conversa)
    assert painel["cupom"] is None and painel["pedido"]["numero_bling"] == "390101"


# ─────────────── os textos ───────────────


def test_nenhum_texto_do_brinde_fala_em_bling():
    textos = [brinde.NOTA_EXPIROU, brinde.NOTA_EXPIROU_INCERTO, *brinde.TEXTOS.values()]
    antes = {"total": 10, "parcelas": [{"valor": 10}]}
    for aviso in (
        brinde.divergencia_de_valores({"total": 11, "parcelas": [{"valor": 11}]}, antes),
        brinde.divergencia_de_valores({"total": 10, "parcelas": [{"valor": 9}]}, antes),
        brinde.divergencia_de_valores({"total": 11, "parcelas": [{"valor": 10}]}),
    ):
        assert aviso
        textos.append(aviso)
    assert [t for t in textos if "bling" in t.lower()] == []


@pytest.mark.parametrize(
    "erro",
    [
        brinde.TEXTOS["incerto"],
        brinde.TEXTOS["espelho_atrasado"],
        # As frases de antes, como estão gravadas em `atendimento_brindes.erro`: as da M-887
        # ("Pedidos …") e as de antes dela ("O Bling …").
        "Pedidos não respondeu e não sei se o brinde entrou: clique de novo em instantes (ele "
        "confere antes de qualquer coisa).",
        "Pedidos já tem o brinde, mas o DaVinci não atualizou o pedido: clique de novo.",
        "O Bling não respondeu e não sei se o brinde entrou: clique de novo em instantes (ele "
        "confere antes de qualquer coisa).",
        "O Bling já tem o brinde, mas o DaVinci não atualizou o pedido: clique de novo.",
    ],
)
async def test_o_incerto_de_antes_segue_voltando_sozinho(db, caso, erro):
    integ = await caso.loja("shopee", ("celular",))
    conversa = await caso.conversa(integ, "shopee")
    await caso.oferta(integ, conversa, "shopee")
    await caso.em_pedidos(("dg057+a001", "Celular inventado"))
    db.add(AtendimentoBrinde(integration_id=integ.id, pedido=PEDIDO, estado="incerto", erro=erro))
    await db.execute(update(BlingOrder).values(created_at=_ha(hours=1)))
    await db.commit()
    [c] = await brinde_auto.pedidos_da_rodada(db)
    assert c.pedido == PEDIDO
    # O outro `incerto` (o total mudou) continua só da pessoa.
    await db.execute(update(AtendimentoBrinde).values(erro="Atenção: o total em Pedidos mudou"))
    await db.commit()
    assert await brinde_auto.pedidos_da_rodada(db) == []
