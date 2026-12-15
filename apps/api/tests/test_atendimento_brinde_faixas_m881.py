"""O brinde do pedido não pago por FAIXA de valor e centro de custo (M-881, 14/12/2026).

O pedido: não pago há mais de 3 h ganha "um brinde pelo valor do pedido e pelo centro de custo";
"se o cliente comprar depois da mensagem, o brinde entra no pedido"; sem brinde abaixo de R$ 300
(mala) e R$ 650 (celular e eletro). O que estes testes seguram:

- as bordas de cada faixa, o centro da conta (a raiz dos segmentos, pela categoria e pelas 10
  posições) e o fim da frase, com o texto inteiro que o cliente lê;
- a promessa fica guardada na linha da oferta ANTES de a mensagem sair, sem nada do comprador;
- o pagamento usa a promessa, mesmo com o total, os itens ou as contas mudados; a oferta de
  antes, sem promessa, segue a regra de antes;
- Shopee e TikTok iguais.

Dados inventados; Shopee, TikTok e Bling falsos: nada sai.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select, text, update

from app.config import get_settings
from app.models import (
    AtendimentoAutomacaoRegistro,
    AtendimentoPedidoComprador,
    PricingAccount,
    PricingPlatform,
    Segment,
)
from app.models.pedido_situacao import TIPO_PRODUTO_INCLUIDO, PedidoAlteracao
from app.services.atendimento import automacoes_catalogo as cat
from app.services.atendimento import brinde, brinde_centro, enviar, painel
from app.services.atendimento.constantes import BRINDE_ROTULOS, BRINDE_SKU
from tests import test_atendimento_brinde_tiktok as tk
from tests.test_atendimento_automacoes_motor import _conversa, _dono, _linhas, _loja, _rodada
from tests.test_atendimento_automacoes_simulacao import (  # noqa: F401 — as fixtures
    _chaves,
    _redis,
    _sem_financeiro,
    pessoa,
    sem_plataforma,
    tudo_ligado,
)
from tests.test_atendimento_brinde import (  # noqa: F401 — a fixture _chave_do_upsert
    PEDIDO,
    _cenario,
    _chave_do_upsert,
    _ligar,
    _linha,
    _nop,
)
from tests.test_atendimento_brinde_davinci import (
    BlingSoLeitura,
    _espelho,
    _estoque,
    _leitura,
    _sem_armazem,
)
from tests.test_atendimento_brinde_oferta import (
    BRINDE,
    CELULAR,
    MALA,
    _cliente_ao_vivo,
    _em_enviar,
    _nao_pago,
    _regra,
)
from tests.test_atendimento_brinde_tiktok import tiktok  # noqa: F401 — a fixture

AIR_FRYER = "AirFryer Fritadeira Digital Uranyx 4L 1500w de Vidro Tela Touch 110-220v"
ANTES = "Oi! Vimos que seu pedido ainda está aguardando pagamento. Finalizando o pagamento, "
CHAVES_DA_PROMESSA = {"centro", "total", "piso", "ate", "codigo", "nome", "fim"}


def _mensagem(oferta: str) -> str:
    return f"{ANTES}você ganha {oferta} 🎁"


async def _contas(db, integ, *contas: tuple[str, ...]) -> None:
    """As contas da Tabela de Preços da loja: em cada uma, a 1ª categoria é a principal e as
    outras vão nas posições do fim (10, 9…). A categoria é FILHA da raiz, como em produção."""
    raizes: dict[str, Segment] = {}
    for conta in contas:
        folhas = []
        for centro in conta:
            if centro not in raizes:
                achada = await db.scalar(select(Segment).where(Segment.slug == centro))
                if achada is None:
                    # O nome é o da tela; quem manda é o slug.
                    achada = Segment(slug=centro, name=centro.title(), sort_order=0)
                    db.add(achada)
                    await db.flush()
                raizes[centro] = achada
            folha = Segment(
                slug=f"cat-{uuid4().hex[:8]}", name="categoria", parent_id=raizes[centro].id
            )
            db.add(folha)
            await db.flush()
            folhas.append(folha.id)
        db.add(
            PricingAccount(
                user_id=integ.user_id,
                name=f"conta {uuid4().hex[:6]}",
                platform=PricingPlatform.SHOPEE,
                segment_id=folhas[0],
                integration_id=integ.id,
                **{f"slot{10 - i}_segment_id": f for i, f in enumerate(folhas[1:])},
            )
        )
    await db.commit()


# ─────────────── as faixas ───────────────


@pytest.mark.parametrize(
    ("centro", "total", "brinde_", "piso", "ate"),
    [
        ("mala", 0, None, None, 299),
        ("mala", 299.99, None, None, 299),
        ("mala", 300, "chaveiro", 300, 500),
        ("mala", 500.99, "chaveiro", 300, 500),
        ("mala", 501, "airtag", 501, None),
        ("mala", 2201, "airtag", 501, None),
        *(
            (centro, total, brinde_, piso, ate)
            for centro in ("celular", "eletro")
            for total, brinde_, piso, ate in (
                (300, None, None, 649),
                (649.99, None, None, 649),
                (650, "airtag", 650, 1600),
                (1000.99, "airtag", 650, 1600),
                (1001, "airtag", 650, 1600),
                (1600.99, "airtag", 650, 1600),
                (1601, "fone", 1601, 2200),
                (2182.95, "fone", 1601, 2200),
                (2200.99, "fone", 1601, 2200),
                (2201, "relogio", 2201, None),
                (9000, "relogio", 2201, None),
            )
        ),
    ],
)
def test_as_bordas_de_cada_faixa(centro, total, brinde_, piso, ate):
    tipo, conta = cat.conta_do_brinde({centro}, None, total)
    assert (tipo, conta["piso"], conta["ate"]) == (brinde_, piso, ate)
    assert conta["centro"] == centro and conta["total"] == float(total)
    assert conta["codigo"] == (BRINDE_SKU[brinde_] if brinde_ else None)
    assert conta["nome"] == (BRINDE_ROTULOS[brinde_] if brinde_ else None)


def test_os_codigos_e_os_nomes():
    assert {BRINDE_ROTULOS[t]: sku for t, sku in BRINDE_SKU.items()} == {
        "Uranyx Tag": "a019",
        "Chaveiro charlots": "a075",
        "Uranyx Case": "a018",
        "Uranyx Fone bluetooth": "a003",
        "Uranyx Relógio": "a004",
    }
    assert brinde.ROTULOS is BRINDE_ROTULOS
    assert set(cat.BRINDE_OFERTA) == set(BRINDE_SKU), "todo brinde tem o começo da frase"
    # Cada código volta para a própria chave; capa de iPhone (`.us`) nunca é brinde.
    for tipo, sku in BRINDE_SKU.items():
        assert brinde.familia_do_sku(sku) == brinde.familia_do_sku(f"{sku}.sp") == tipo
        assert brinde.familia_do_sku(f"{sku}.us") is None


def test_nenhuma_faixa_promete_o_case():
    """ "Trocar pelo Tag" (o dono, 15/12/2026): o Case só existe no .cd e o celular não sai de lá.

    O código dele continua: uma oferta que já prometeu o Case segue valendo.
    """
    dados = {brinde_ for faixas in cat.BRINDE_FAIXAS.values() for _, brinde_ in faixas}
    assert dados == {"chaveiro", "airtag", "fone", "relogio"}
    assert "Case" not in cat.PLACEHOLDERS_EXTRA["brinde_oferta"]
    assert BRINDE_SKU["case"] == "a018"


def test_sem_o_total_nao_ha_brinde():
    tipo, conta = cat.conta_do_brinde({"celular"}, CELULAR, None)
    assert tipo is None and conta["centro"] == "celular"
    assert (conta["total"], conta["piso"], conta["ate"]) == (None, None, None)


# ─────────────── o centro ───────────────


@pytest.mark.parametrize(
    ("centros", "resumo", "esperado"),
    [
        # A conta só de mala é mala, seja qual for o item.
        ({"mala"}, "chaveiro", "mala"),
        ({"mala"}, "airtag", "mala"),
        ({"mala"}, None, "mala"),
        # Mala e outro: mala só com o item de mala.
        ({"mala", "celular", "eletro"}, "chaveiro", "mala"),
        ({"mala", "celular", "eletro"}, "airtag", "celular"),
        ({"mala", "celular", "eletro"}, None, "eletro"),
        ({"mala", "celular"}, None, "celular"),
        # Sem mala: celular pelo item, ou porque a conta não tem eletro.
        ({"celular", "eletro"}, "airtag", "celular"),
        ({"celular", "eletro"}, None, "eletro"),
        ({"celular"}, None, "celular"),
        ({"eletro"}, None, "eletro"),
        ({"eletro"}, "airtag", "celular"),
        # Sem conta ligada, só o item decide.
        (set(), "chaveiro", "mala"),
        (set(), "airtag", "celular"),
        (set(), None, None),
    ],
)
def test_o_centro_do_pedido(centros, resumo, esperado):
    assert cat.centro_do_brinde(centros, resumo) == esperado


async def test_os_centros_vem_da_raiz_pela_categoria_e_pelas_posicoes(db):
    dono = await _dono(db)
    mista, _ = await _loja(db, dono, "barbosa")
    duas, _ = await _loja(db, dono, "atv")
    so_mala, _ = await _loja(db, dono, "inova")
    sem_conta, _ = await _loja(db, dono, "vita")
    # A categoria principal é celular; eletro e mala só nas posições 10 e 9.
    await _contas(db, mista, ("celular", "eletro", "mala"))
    # Duas contas na mesma loja, uma de cada centro (como em produção).
    await _contas(db, duas, ("celular",), ("eletro",))
    await _contas(db, so_mala, ("mala", "mala"))
    achados = await brinde_centro.centros_das_contas(
        db, [mista.id, duas.id, so_mala.id, sem_conta.id]
    )
    assert achados == {
        mista.id: {"celular", "eletro", "mala"},
        duas.id: {"celular", "eletro"},
        so_mala.id: {"mala"},
    }
    assert await brinde_centro.centros_das_contas(db, []) == {}


# ─────────────── o texto ───────────────


@pytest.mark.parametrize(
    ("centros", "itens", "total", "oferta", "codigo"),
    [
        # Os exemplos do pedido.
        (
            {"celular", "eletro"},
            CELULAR,
            2182.95,
            "1 Fone bluetooth Uranyx de presente, enviado junto com o seu celular.",
            "a003",
        ),
        (
            {"celular", "eletro"},
            AIR_FRYER,
            650,
            "1 AirTag Uranyx de presente, enviado junto com o seu pedido.",
            "a019",
        ),
        # Os dois de antes, iguais.
        (
            {"celular", "eletro"},
            CELULAR,
            1200,
            "1 AirTag Uranyx de presente, enviado junto com o seu celular.",
            "a019",
        ),
        (
            {"mala"},
            MALA,
            300,
            "1 chaveiro exclusivo de presente, enviado junto com a sua mala.",
            "a075",
        ),
        # Os outros.
        (
            {"mala"},
            MALA,
            501,
            "1 AirTag Uranyx de presente, enviado junto com a sua mala.",
            "a019",
        ),
        (
            {"mala"},
            "Balança Digital de Mão 50kg Gancho para Pesar Mala de Viagem",
            300,
            "1 chaveiro exclusivo de presente, enviado junto com o seu pedido.",
            "a075",
        ),
        (
            {"celular"},
            CELULAR,
            2201,
            "1 Relógio Uranyx de presente, enviado junto com o seu celular.",
            "a004",
        ),
        (
            {"celular"},
            CELULAR,
            650,
            "1 AirTag Uranyx de presente, enviado junto com o seu celular.",
            "a019",
        ),
    ],
)
def test_o_texto_inteiro_que_o_cliente_le(centros, itens, total, oferta, codigo):
    tipo, promessa = cat.conta_do_brinde(centros, itens, total)
    assert promessa["codigo"] == codigo
    for automacao, nome in ((BRINDE, "barbosa"), (tk.BRINDE, "mini")):
        aut = cat.CATALOGO[automacao]
        partes, motivos = cat.renderizar(
            cat.partes_da_regra(aut, None, nome),
            comprador="maria",
            plataforma=aut.plataforma,
            canal="chat",
            valores={"brinde_oferta": cat.texto_da_oferta(tipo, promessa["fim"])},
            semente="pedido:1",
        )
        assert motivos == []
        assert [p["texto"] for p in partes if p["tipo"] == "texto"] == [_mensagem(oferta)]


def test_o_catalogo_explica_a_faixa():
    """Os nomes, as descrições, o motivo e a lacuna que a tela das automações mostra."""
    for codigo in (BRINDE, tk.BRINDE):
        aut = cat.CATALOGO[codigo]
        assert aut.nome == "Pedido não pago, com brinde por faixa"
        assert "AirTag" not in aut.descricao and "Bling" not in aut.descricao
        assert "única mensagem" in aut.descricao and "sozinho" in aut.descricao
        assert "R$ 300" in aut.descricao and "R$ 650" in aut.descricao
        assert cat.valores_de_exemplo(aut)["brinde_oferta"] == (
            "1 AirTag Uranyx de presente, enviado junto com o seu celular."
        )
    assert cat.MOTIVOS["sem_brinde"] == "Abaixo da 1ª faixa, sem valor ou sem centro"
    assert "faixa do total" in cat.PLACEHOLDERS_EXTRA["brinde_oferta"]


@pytest.mark.parametrize("tipo", sorted(BRINDE_SKU))
def test_decidir_aceita_todo_brinde(tipo):
    fatos = {"status_pedido": "UNPAID", "brinde": tipo}
    assert cat.decidir(cat.CATALOGO[BRINDE], fatos) is None


# ─────────────── o motor ───────────────


async def test_simula_pela_faixa_e_pelo_centro_de_cada_loja(
    db,
    sem_plataforma,  # noqa: F811
    client,
    pessoa,  # noqa: F811
):
    barbosa, _ = await _loja(db, pessoa, "barbosa")
    inova, _ = await _loja(db, pessoa, "inova")
    await _contas(db, barbosa, ("celular",), ("eletro",))
    await _contas(db, inova, ("mala",))
    await _regra(db, barbosa, BRINDE)
    await _regra(db, inova, BRINDE)
    await _nao_pago(db, barbosa, "AFONE", comprador="901", total=2182.95)
    await _nao_pago(db, barbosa, "BTAG", comprador="902", itens=AIR_FRYER, total=650)
    await _nao_pago(db, barbosa, "CBAIXO", comprador="903", total=649.99)
    await _nao_pago(db, barbosa, "DSEMTOTAL", comprador="904", total=None)
    await _nao_pago(db, inova, "EMALA", comprador="905", itens=MALA, total=292)
    await _nao_pago(db, inova, "FTAG", comprador="906", itens=MALA, total=501)
    await _rodada()
    por = {x.pedido: x for x in await _linhas(db, automacao=BRINDE)}
    for pedido in ("AFONE", "BTAG", "FTAG"):
        assert (por[pedido].estado, por[pedido].motivo) == ("simulado", None), pedido
    for pedido in ("CBAIXO", "DSEMTOTAL", "EMALA"):
        assert (por[pedido].estado, por[pedido].motivo) == ("pulado", "sem_brinde"), pedido
    assert sem_plataforma == []
    # A promessa é de quem recebeu a mensagem: na simulação, nada fica guardado.
    assert all(x.brinde is None for x in por.values())
    # A prévia faz a mesma conta.
    for pedido, oferta in (
        ("AFONE", "1 Fone bluetooth Uranyx de presente, enviado junto com o seu celular."),
        ("BTAG", "1 AirTag Uranyx de presente, enviado junto com o seu pedido."),
        ("FTAG", "1 AirTag Uranyx de presente, enviado junto com a sua mala."),
    ):
        r = await client.get(f"/api/atendimento/automacoes/registro/{por[pedido].id}/previa")
        assert r.status_code == 200, r.text
        assert _mensagem(oferta) in r.text


async def test_a_previa_usa_a_promessa_gravada(db, client, pessoa):  # noqa: F811
    """Prometeu o fone; depois o total do pedido mudou: a prévia mostra o que foi prometido."""
    integ, _ = await _loja(db, pessoa, "barbosa")
    await _contas(db, integ, ("celular",), ("eletro",))
    await _regra(db, integ, BRINDE)
    await _nao_pago(db, integ, "AFONE", total=2182.95)
    await _rodada()
    [x] = await _linhas(db, automacao=BRINDE)
    _, promessa = cat.conta_do_brinde({"celular"}, CELULAR, 2182.95)
    x.brinde = promessa
    await db.execute(update(AtendimentoPedidoComprador).values(total=700))
    await db.commit()
    r = await client.get(f"/api/atendimento/automacoes/registro/{x.id}/previa")
    assert "1 Fone bluetooth Uranyx de presente" in r.text, r.text


async def test_shopee_guarda_a_promessa_antes_de_mandar(db, tudo_ligado, monkeypatch):  # noqa: F811
    integ, canal = await _em_enviar(db)
    await _contas(db, integ, ("celular",), ("eletro",))
    await _conversa(db, integ, canal, comprador="901", pedido="AFONE")
    await _nao_pago(db, integ, "AFONE", total=2182.95)
    _cliente_ao_vivo(monkeypatch)
    # O que o banco já tinha (COMMITADO) na hora em que a 1ª parte foi sair.
    na_hora: list[tuple[str, dict | None]] = []
    de_verdade = enviar.enviar_automatica

    async def _espia(session, conversa, **kw):
        import app.db as banco

        async with banco.SessionLocal() as outra:
            r = AtendimentoAutomacaoRegistro
            na_hora.append(tuple((await outra.execute(select(r.estado, r.brinde))).one()))
        return await de_verdade(session, conversa, **kw)

    monkeypatch.setattr(enviar, "enviar_automatica", _espia)

    await _rodada()

    [x] = await _linhas(db, automacao=BRINDE)
    assert (x.estado, x.motivo) == ("enviado", None)
    assert tudo_ligado.auto_replies == [
        _mensagem("1 Fone bluetooth Uranyx de presente, enviado junto com o seu celular.")
    ]
    promessa = {
        "centro": "celular",
        "total": 2182.95,
        "piso": 1601,
        "ate": 2200,
        "codigo": "a003",
        "nome": "Uranyx Fone bluetooth",
        "fim": "o seu celular.",
    }
    assert x.brinde == promessa and set(promessa) == CHAVES_DA_PROMESSA
    assert na_hora and na_hora[0] == ("enviando", promessa)
    # Nada do comprador (nem o nº do pedido) na promessa.
    assert "901" not in json.dumps(x.brinde) and "AFONE" not in json.dumps(x.brinde)


async def test_recusa_temporaria_nao_deixa_promessa(db, tudo_ligado, monkeypatch):  # noqa: F811
    """Nada saiu e a linha volta para a fila: ela fica sem promessa, e a rodada seguinte refaz a
    conta com o valor de agora — o texto e a promessa são sempre a mesma conta."""
    integ, canal = await _em_enviar(db)
    await _contas(db, integ, ("celular",), ("eletro",))
    await _conversa(db, integ, canal, comprador="901", pedido="AFONE")
    await _nao_pago(db, integ, "AFONE", total=2182.95)
    _cliente_ao_vivo(monkeypatch)
    de_verdade = enviar.enviar_automatica
    codigo = sorted(enviar.RECUSAS_TEMPORARIAS)[0]

    async def _recusa(session, conversa, **kw):
        raise enviar.EnvioRecusado(codigo, "agora não")

    monkeypatch.setattr(enviar, "enviar_automatica", _recusa)
    await _rodada()
    [x] = await _linhas(db, automacao=BRINDE)
    assert (x.estado, x.brinde, tudo_ligado.auto_replies) == ("agendado", None, [])

    monkeypatch.setattr(enviar, "enviar_automatica", de_verdade)
    await db.execute(update(AtendimentoPedidoComprador).values(total=1200))
    await db.commit()
    await _rodada()
    db.expire_all()
    [x] = await _linhas(db, automacao=BRINDE)
    assert x.estado == "enviado" and x.brinde["codigo"] == "a019"
    assert tudo_ligado.auto_replies == [
        _mensagem("1 AirTag Uranyx de presente, enviado junto com o seu celular.")
    ]


async def test_a_promessa_e_so_do_brinde(db, tudo_ligado, monkeypatch):  # noqa: F811
    """O lembrete (sem brinde) passa pelo mesmo envio e fica com a coluna NULL de verdade."""
    from datetime import timedelta

    from tests.test_atendimento_automacoes_motor import T

    dono = await _dono(db)
    integ, canal = await _loja(db, dono, "barbosa")
    await _regra(
        db, integ, "shopee_nao_pago_lembrete", modo="enviar", enviar_desde=T - timedelta(hours=1)
    )
    await _conversa(db, integ, canal, comprador="901", pedido="ACEL")
    await _nao_pago(db, integ, "ACEL", total=2182.95)
    _cliente_ao_vivo(monkeypatch)
    await _rodada()
    [x] = await _linhas(db, automacao="shopee_nao_pago_lembrete")
    assert x.estado == "enviado" and x.brinde is None
    nulos = await db.scalar(
        text("SELECT count(*) FROM atendimento_automacao_registros WHERE brinde IS NULL")
    )
    assert nulos == 1


async def test_tiktok_igual_a_shopee(db, tiktok):  # noqa: F811
    integ, canal = await tk._em_enviar(db)
    await _contas(db, integ, ("celular",), ("eletro",))
    conversa = await _conversa(db, integ, canal, comprador="901")
    p = await tk._nao_pago(db, integ)
    p.total = 2201
    await db.commit()
    await _rodada()
    [x] = await _linhas(db, automacao=tk.BRINDE)
    assert x.estado == "enviado"
    oferta = "1 Relógio Uranyx de presente, enviado junto com o seu celular."
    assert tiktok.textos == [(conversa.externo_id, _mensagem(oferta))]
    assert (x.brinde["codigo"], x.brinde["piso"], x.brinde["ate"]) == ("a004", 2201, None)


# ─────────────── o pagamento ───────────────


@pytest.fixture
def _pelo_davinci(monkeypatch):
    monkeypatch.setattr(painel, "invalidar_observacoes", _nop)
    monkeypatch.setattr(brinde.verificar_margem, "refresh_silent", _nop)
    monkeypatch.setattr(get_settings(), "atendimento_usuarios", "")
    assert brinde._pelo_bling() is False


async def _prometer(db, integ, total: float = 2182.95, itens: str = CELULAR) -> dict:
    _, promessa = cat.conta_do_brinde({"celular", "eletro"}, itens, total)
    await db.execute(
        update(AtendimentoAutomacaoRegistro)
        .where(AtendimentoAutomacaoRegistro.integration_id == integ.id)
        .values(brinde=promessa)
    )
    await db.commit()
    return promessa


async def test_pago_com_o_total_mudado_entra_o_prometido(
    db,
    make_user,
    monkeypatch,
    _pelo_davinci,
):
    """Prometeu o fone (2.182,95). O cliente pagou com cupom, 620,00 — abaixo da 1ª faixa —, e o
    índice leu outro item: entra o fone, a R$ 0,01, só com o número, e aparece em Alterações."""
    _, integ, _ = await _cenario(db, make_user, resumo="1x Uranyx A17", itens=(("dg057+a001", 1),))
    integ_id = integ.id
    await _prometer(db, integ)
    await db.execute(update(AtendimentoPedidoComprador).values(total=620, itens_resumo=MALA))
    await db.commit()
    bling = BlingSoLeitura(_sem_armazem())
    _ligar(monkeypatch, bling)
    _estoque(monkeypatch, _leitura({"a003.cd": 3948}))

    r = await brinde.adicionar(db, integ_id, PEDIDO, None)

    assert r["ok"] is True and r["sku"] == "a003"
    linhas = await _espelho(db)
    assert [x.item_codigo for x in linhas] == ["dg057+a001", "a003"]
    assert float(linhas[1].itemvalor) == 0.01 and linhas[1].status == "Aprovado"
    assert linhas[0].status is None, "o celular segue sendo julgado"
    alteracao = (
        (await db.execute(select(PedidoAlteracao).where(PedidoAlteracao.numero.is_not(None))))
        .scalars()
        .all()
    )
    assert [a.tipo for a in alteracao] == [TIPO_PRODUTO_INCLUIDO]
    assert (
        alteracao[0].texto
        == "Brinde incluído (oferta do não pago): Uranyx Fone bluetooth (a003) · Qtd 1 · 0,01"
    )
    gravada = await _linha(db, await db.get(type(integ), integ_id))
    assert (gravada.estado, gravada.tipo, gravada.sku) == ("adicionado", "fone", "a003")


@pytest.mark.parametrize(
    ("resumo", "total", "esperado"),
    [
        ("1x Uranyx A17", 2182.95, "airtag"),  # a regra de antes: pelo item, sem olhar o valor
        ("1x Uranyx A17", 200, "airtag"),
        (MALA, 2182.95, "chaveiro"),
        (AIR_FRYER, 2182.95, None),
    ],
)
async def test_a_oferta_antiga_segue_a_regra_de_antes(db, make_user, resumo, total, esperado):
    _, integ, _ = await _cenario(db, make_user, resumo=resumo)
    await _contas(db, integ, ("celular",), ("eletro",))
    await db.execute(update(AtendimentoPedidoComprador).values(total=total))
    await db.commit()
    assert await brinde._tipo_do_pedido(db, integ.id, PEDIDO, []) == esperado


async def test_sem_saldo_do_prometido_fica_na_lista_de_pessoa(
    db, client, make_user, auth_as, monkeypatch, _pelo_davinci
):
    """A oferta não olha o estoque: sem saldo na hora de pagar, recusa e a lista mostra o fone."""
    dono, integ, _ = await _cenario(
        db, make_user, resumo="1x Uranyx A17", itens=(("dg057+a001", 1),)
    )
    integ_id = integ.id
    await _prometer(db, integ)
    _ligar(monkeypatch, BlingSoLeitura(_sem_armazem()))
    _estoque(monkeypatch, _leitura({"a003.cd": 0}))
    with pytest.raises(brinde.BrindeRecusado) as recusa:
        await brinde.adicionar(db, integ_id, PEDIDO, None)
    assert recusa.value.code == "sem_saldo"
    await db.rollback()
    await db.refresh(dono)
    auth_as(dono)
    r = await client.get("/api/atendimento/brindes/pendentes")
    assert r.status_code == 200, r.text
    [item] = r.json()["pendentes"]
    assert (item["tipo"], item["rotulo"], item["sku_sugerido"]) == (
        "fone",
        "Uranyx Fone bluetooth",
        "a003",
    )
    bloco = await brinde.bloco_do_painel(db, integration_id=integ_id, pedido=PEDIDO, user=dono)
    assert (bloco["tipo"], bloco["rotulo"], bloco["sku_sugerido"]) == (
        "fone",
        "Uranyx Fone bluetooth",
        "a003",
    )


async def test_o_fone_comprado_nao_e_o_brinde(db, make_user, monkeypatch, _pelo_davinci):
    """O cliente comprou um a003 a preço cheio no mesmo pedido: o prometido entra do mesmo jeito."""
    _, integ, _ = await _cenario(
        db, make_user, resumo="1x Uranyx A17", itens=(("dg057+a001", 1), ("a003", 1))
    )
    await _prometer(db, integ)
    itens = [
        *_sem_armazem(),
        {
            "id": 12,
            "codigo": "a003",
            "descricao": "Fone",
            "quantidade": 1,
            "valor": 159.0,
            "produto": {"id": 0},
        },
    ]
    _ligar(monkeypatch, BlingSoLeitura(itens))
    _estoque(monkeypatch, _leitura({"a003.cd": 10}))
    r = await brinde.adicionar(db, integ.id, PEDIDO, None)
    assert r["ok"] is True and r["ja_estava"] is False
    linhas = await _espelho(db)
    assert [(x.item_codigo, float(x.itemvalor)) for x in linhas][1:] == [
        ("a003", 159.0),
        ("a003", 0.01),
    ]


async def test_expirado_guarda_o_prometido(db, make_user):
    _, integ, _ = await _cenario(db, make_user, entrou_ha_h=13)
    await _prometer(db, integ)
    assert await brinde.expirar_vencidos(db) == 1
    await db.commit()
    gravada = await _linha(db, integ)
    assert (gravada.estado, gravada.tipo) == ("expirado", "fone")
    assert gravada.em <= datetime.now(UTC)
