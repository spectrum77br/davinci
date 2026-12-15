"""08/12/2026 — Pedidos 2: a hora da etiqueta, a da impressão, o horário de corte da plataforma e
os vídeos do pedido, lidos do que o Controle de Estoque e a Devolução guardam
(`routers/pedido_expedicao.py`). Só leitura, só banco: nada destes testes sai daqui.
"""

from __future__ import annotations

from datetime import UTC, datetime, time

import pytest
from sqlalchemy import delete, func, select

from app.models import (
    BlingOrder,
    DevolucaoRastreio,
    Devolution,
    EstoquePedidoVideo,
    MlPrazoAgenda,
    NfEtiquetaArquivo,
    UserRole,
)
from app.routers import pedido_expedicao
from app.services import devolucao_pecas, erp_acesso

ROTA = "/api/pedidos-venda/expedicao"
MEGA = "https://mega.nz/file/oMV0HRyS#vK2VCD7kON8nv9zplMPFaPfWSzP5jxYrhprVtjQd3V8"
MEGA_VOLTA = "https://mega.nz/file/aBcDeFgH#vK2VCD7kON8nv9zplMPFaPfWSzP5jxYrhprVtjQd3V8"
PRONTA = datetime(2026, 12, 8, 10, 35, tzinfo=UTC)  # 07:35 em Brasília
IMPRESSA = datetime(2026, 12, 8, 10, 41, tzinfo=UTC)
CORTE = datetime(2026, 12, 9, 2, 59, tzinfo=UTC)  # 08/12 23:59 em Brasília
VAZIO = {
    "etiqueta_em": None,
    "impressa_em": None,
    "nf_caixa": False,
    "compartilhado": False,
    "restrita": False,
    "nao_imprime": None,
    "corte": None,
    "corte_agenda": None,
    "a_enviar": False,
    "video_envio": None,
    "video_devolucao": None,
    # M-836: a data da devolução por peça salva (a coluna Devolução); sem peça gravada, null.
    "devolucao_em": None,
}


@pytest.fixture
async def harry(db, make_user, auth_as, monkeypatch):
    """Administrador liberado no ERP: vê o Pedidos 2."""
    u = await make_user(role=UserRole.ADMIN, email="harry@davinci-test.com")
    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({u.email}))
    auth_as(u)
    return u


def _pedido(bling_id, numero, situacao, prazo=None, itens=1, codigos=None):
    return [
        BlingOrder(
            bling_id=bling_id,
            numero=numero,
            item_codigo=codigos[i] if codigos else f"a{i}",
            item_index=i,
            situacao=situacao,
            # Só a primeira linha do pedido traz o prazo (as outras repetem ou vêm vazias).
            marketplace_ship_deadline=prazo if i == 0 else None,
        )
        for i in range(itens)
    ]


def _etiqueta(numero, blob=b"%PDF", impressa_em=None, nf_caixa_pdf=None):
    return NfEtiquetaArquivo(
        pedido_bling=numero,
        filename="e.pdf",
        content_type="application/pdf",
        blob=blob,
        nf_caixa_pdf=nf_caixa_pdf,
        created_at=PRONTA,
        impressa_em=impressa_em,
    )


async def test_a_pagina_recebe_etiqueta_impressao_e_corte_de_cada_pedido(client, db, harry):
    db.add_all(
        [
            # Etiqueta pronta e impressa, dois itens, ainda por sair (Em digitação).
            *_pedido(1, "313138", "21", CORTE, itens=2),
            _etiqueta("313138", impressa_em=IMPRESSA),
            # Em aberto, sem etiqueta: só o horário de corte.
            *_pedido(2, "313141", "6", CORTE),
            # Já saiu (Em andamento): a etiqueta de quando saiu segue lá; o corte não é mais atraso.
            *_pedido(3, "313145", "15", CORTE),
            _etiqueta("313145"),
            # A linha só com a nota (arquivo vazio) não é etiqueta; pedido sem prazo capturado.
            *_pedido(4, "313146", "6"),
            _etiqueta("313146", blob=b""),
        ]
    )
    await db.commit()

    r = await client.post(
        ROTA,
        json={"numeros": ["313138", " 313141 ", "313145", "313146", "999999", "31a3", "313138"]},
    )

    assert r.status_code == 200, r.text
    pedidos = r.json()["pedidos"]
    assert set(pedidos) == {"313138", "313141", "313145"}, "só os que têm algum dado"
    assert pedidos["313138"] == {
        **VAZIO,
        "etiqueta_em": PRONTA.isoformat(),
        "impressa_em": IMPRESSA.isoformat(),
        "corte": CORTE.isoformat(),
        "a_enviar": True,
    }
    assert pedidos["313141"] == {**VAZIO, "corte": CORTE.isoformat(), "a_enviar": True}
    assert pedidos["313145"] == {
        **VAZIO,
        "etiqueta_em": PRONTA.isoformat(),
        "corte": CORTE.isoformat(),
        "a_enviar": False,
    }
    # As horas saem com fuso: a tela mostra as de Brasília em qualquer computador.
    assert datetime.fromisoformat(pedidos["313138"]["etiqueta_em"]) == PRONTA
    # Vazio, número torto e limite.
    # M-836: a resposta diz também `pode_iniciar` (o "Iniciar" da coluna Devolução).
    assert (await client.post(ROTA, json={"numeros": []})).json()["pedidos"] == {}
    assert (await client.post(ROTA, json={"numeros": ["abc", ""]})).json()["pedidos"] == {}
    assert (await client.post(ROTA, json={"numeros": ["1"] * 201})).status_code == 422


async def test_o_corte_da_agenda_da_conta_no_mercado_livre_vai_com_a_dica(client, db, harry):
    prazo = datetime(2026, 12, 8, 16, 0, tzinfo=UTC)  # 13:00 em Brasília
    db.add_all(
        [
            *_pedido(11, "313201", "21", prazo),
            MlPrazoAgenda(
                bling_id=11,
                logistic_type="xd_drop_off",
                referencia=prazo,
                referencia_campo="pronto_para_envio",
                prazo=prazo,
                vendido_ate=time(8, 0),
                envie_ate=time(13, 0),
            ),
            # O prazo do pedido não é o que a agenda deu: sem dica.
            *_pedido(12, "313202", "21", CORTE),
            MlPrazoAgenda(
                bling_id=12,
                logistic_type="xd_drop_off",
                referencia=prazo,
                referencia_campo="pronto_para_envio",
                prazo=prazo,
                vendido_ate=time(8, 0),
                envie_ate=time(13, 0),
            ),
        ]
    )
    await db.commit()

    pedidos = (await client.post(ROTA, json={"numeros": ["313201", "313202"]})).json()["pedidos"]

    assert pedidos["313201"]["corte"] == prazo.isoformat()
    assert pedidos["313201"]["corte_agenda"] == {"vendido_ate": "08:00", "envie_ate": "13:00"}
    assert pedidos["313202"]["corte_agenda"] is None


async def test_os_videos_do_envio_e_da_devolucao(client, db, harry):
    db.add_all(
        [
            # O botão "Vídeo" do Controle de Estoque vale primeiro, mesmo com outros na Devolução.
            EstoquePedidoVideo(pedido_bling="313301", link=MEGA, salvo_por=harry.id),
            DevolucaoRastreio(pedido_bling="313301", video_link="https://mega.nz/file/outro#k"),
            Devolution(
                pedido_bling="313301",
                conta="Shopee Inova",
                link_envio="https://mega.nz/file/colado#k",
                link_abertura=MEGA_VOLTA,
            ),
            # Sem o do Controle de Estoque: a resposta ao pedido de vídeo da Devolução.
            DevolucaoRastreio(pedido_bling="313302", video_link=MEGA, video_enviado_em=IMPRESSA),
            # Sem os dois: o "Link envio" do lançamento; o primeiro lançamento com link fica.
            Devolution(pedido_bling="313303", conta="Shopee Inova", observacao="sem link"),
            Devolution(pedido_bling="313303", conta="Shopee Inova", link_envio=MEGA),
            # O que não é endereço não vira link ("ok", "feito", "javascript:").
            EstoquePedidoVideo(pedido_bling="313304", link="feito"),
            Devolution(
                pedido_bling="313304",
                conta="Shopee Inova",
                link_envio="javascript:alert(1)",
                link_abertura="ok",
            ),
        ]
    )
    await db.commit()

    r = await client.post(ROTA, json={"numeros": ["313301", "313302", "313303", "313304"]})

    assert r.status_code == 200, r.text
    pedidos = r.json()["pedidos"]
    assert set(pedidos) == {"313301", "313302", "313303"}
    envio = pedidos["313301"]["video_envio"]
    assert (envio["link"], envio["origem"], envio["por"]) == (
        MEGA,
        "controle_estoque",
        harry.name or harry.email,
    )
    assert datetime.fromisoformat(envio["em"]).tzinfo is not None
    assert pedidos["313301"]["video_devolucao"] == {"link": MEGA_VOLTA}
    assert pedidos["313302"]["video_envio"] == {
        "link": MEGA,
        "em": IMPRESSA.isoformat(),
        "por": None,
        "origem": "devolucao",
    }
    assert pedidos["313302"]["video_devolucao"] is None
    assert pedidos["313303"]["video_envio"] == {
        "link": MEGA,
        "em": None,
        "por": None,
        "origem": "devolucao",
    }
    # Pedido só com vídeo não ganha etiqueta nem corte.
    assert {k: v for k, v in pedidos["313303"].items() if k != "video_envio"} == {
        k: v for k, v in VAZIO.items() if k != "video_envio"
    }


# ─── 15/12/2026 (M-910): os números de TODOS os pedidos, para o Filtrar dessas colunas ───────

NUMEROS = "/api/pedidos-venda/expedicao/numeros"


@pytest.fixture
async def sem_videos(db):
    """O conftest não esvazia `estoque_pedido_video`, e esta rota lê a tabela inteira."""
    await db.execute(delete(EstoquePedidoVideo))
    await db.commit()


def _peca(numero, **campos):
    """Uma peça gravada pela janela "Devolução do pedido N" (M-834): tem a situação dela."""
    return Devolution(pedido_bling=numero, conta="Shopee Inova", peca_situacao_id=84677, **campos)


async def test_os_numeros_da_lista_inteira_sao_os_das_celulas(client, db, harry, sem_videos):
    assert (await client.post(NUMEROS)).json() == {
        "video_envio": [],
        "video_devolucao": [],
        "devolucao": [],
    }
    db.add_all(
        [
            # O vídeo de envio pelas três fontes, fora de ordem, e um pedido com as três.
            Devolution(pedido_bling="313503", conta="Shopee Inova", link_envio=MEGA),
            DevolucaoRastreio(pedido_bling="313502", video_link=MEGA),
            EstoquePedidoVideo(pedido_bling="313500", link=MEGA),
            EstoquePedidoVideo(pedido_bling="313501", link=MEGA, salvo_por=harry.id),
            DevolucaoRastreio(pedido_bling="313501", video_link=MEGA),
            Devolution(
                pedido_bling="313501",
                conta="Shopee Inova",
                link_envio=MEGA,
                link_abertura=MEGA_VOLTA,
            ),
            # O de devolução em dois lançamentos do mesmo pedido: um número só.
            Devolution(pedido_bling="313504", conta="Shopee Inova", link_abertura=MEGA_VOLTA),
            Devolution(pedido_bling="313504", conta="Shopee Inova", link_abertura=MEGA_VOLTA),
            # O que não é endereço não conta, em nenhuma das quatro colunas.
            EstoquePedidoVideo(pedido_bling="313505", link="feito"),
            DevolucaoRastreio(pedido_bling="313505", video_link="ok"),
            Devolution(
                pedido_bling="313505",
                conta="Shopee Inova",
                link_envio="javascript:alert(1)",
                link_abertura="ok",
            ),
            # Devolução: só com peça gravada pela janela, uma vez por pedido.
            _peca("313507", sku="a003"),
            _peca("313507", sku="a004"),
            _peca("313506"),
            Devolution(pedido_bling="313508", conta="Shopee Inova", sku="a003"),
            # Sem número do sistema não há célula: fica fora das três.
            _peca(None, link_envio=MEGA, link_abertura=MEGA_VOLTA),
            _peca("S/N", link_envio=MEGA, link_abertura=MEGA_VOLTA),
        ]
    )
    await db.commit()

    r = await client.post(NUMEROS)

    assert r.status_code == 200, r.text
    assert r.json() == {
        "video_envio": ["313500", "313501", "313502", "313503"],
        "video_devolucao": ["313501", "313504"],
        "devolucao": ["313506", "313507"],
    }
    # A régua inteira: os mesmos pedidos cujas células têm cada dado, na leitura da página.
    todos = [str(n) for n in range(313500, 313510)]
    celulas = (await client.post(ROTA, json={"numeros": todos})).json()["pedidos"]
    for coluna, campo in (
        ("video_envio", "video_envio"),
        ("video_devolucao", "video_devolucao"),
        ("devolucao", "devolucao_em"),
    ):
        assert r.json()[coluna] == sorted(n for n, c in celulas.items() if c[campo]), coluna
    # A página continua lendo só os pedidos dela, e não as tabelas inteiras.
    envio, devolucao = await pedido_expedicao._videos(db, ["313501"])
    assert (set(envio), set(devolucao)) == ({"313501"}, {"313501"})
    assert set(await devolucao_pecas.devolucao_em_dos_pedidos(db, ["313506"])) == {"313506"}
    assert await devolucao_pecas.devolucao_em_dos_pedidos(db, []) == {}


async def test_os_numeros_da_lista_inteira_nao_vao_a_quem_so_consulta_nem_com_a_coluna_fechada(
    client, db, harry, sem_videos, make_user, auth_as, monkeypatch
):
    db.add_all([_peca("313601", link_envio=MEGA, link_abertura=MEGA_VOLTA)])
    await db.commit()
    tudo = {"video_envio": ["313601"], "video_devolucao": ["313601"], "devolucao": ["313601"]}
    assert (await client.post(NUMEROS, json={})).json() == tudo

    # Quem só consulta lê as células da página (todas as tags), mas não a lista inteira.
    pessoa = await make_user(
        permissions={"erp_pedidos": {"view": True}, "controle_estoque_pedidos_todas_tags": True}
    )
    auth_as(pessoa)
    assert (await client.post(ROTA, json={"numeros": ["313601"]})).json()["pedidos"]
    r = await client.post(NUMEROS)
    assert r.status_code == 403 and r.json()["detail"] == {"code": "erp_sem_acesso"}

    # Com o Pedidos inteiro, cada coluna que o grupo fecha vem vazia, e só ela.
    monkeypatch.setattr(erp_acesso, "liberado", lambda _user: True)
    assert (await client.post(NUMEROS)).json() == tudo
    for coluna in tudo:
        pessoa.colunas_grupo = {"pedidos": {"ocultas": [coluna], "sem_layout": False}}
        await db.commit()
        assert (await client.post(NUMEROS)).json() == {**tudo, coluna: []}


async def test_so_leitura_e_so_para_quem_ve_o_pedidos(client, db, harry, make_user, auth_as):
    db.add_all([*_pedido(21, "313401", "21", CORTE), _etiqueta("313401")])
    db.add(EstoquePedidoVideo(pedido_bling="313401", link=MEGA))
    await db.commit()

    async def retrato():
        return [
            (await db.execute(select(func.count()).select_from(m))).scalar_one()
            for m in (
                BlingOrder,
                NfEtiquetaArquivo,
                EstoquePedidoVideo,
                DevolucaoRastreio,
                Devolution,
            )
        ], (
            await db.execute(
                select(NfEtiquetaArquivo.impressa_em, NfEtiquetaArquivo.updated_at).where(
                    NfEtiquetaArquivo.pedido_bling == "313401"
                )
            )
        ).one()

    antes = await retrato()
    assert (await client.post(ROTA, json={"numeros": ["313401"]})).status_code == 200
    assert await retrato() == antes, "a leitura não carimba impressão nem cria linha"

    # Quem não abre o ERP não lê por fora.
    outro = await make_user(role=UserRole.ADMIN, email="fora@davinci-test.com")
    auth_as(outro)
    r = await client.post(ROTA, json={"numeros": ["313401"]})
    assert r.status_code == 403 and r.json()["detail"] == {"code": "erp_sem_acesso"}


async def test_os_avisos_da_impressao_vem_como_no_controle_de_estoque(client, db, harry):
    """08/12/2026: o Pedidos 2 imprime a etiqueta pelas rotas do Controle de Estoque; daqui saem os
    dois avisos que a tela de lá dá antes: a nota que vai dentro da caixa e o pedido que sai de mais
    de um armazém (itens de tags diferentes, o pedido inteiro)."""
    db.add_all(
        [
            # Mala e eletro no mesmo pedido: dois armazéns. A etiqueta leva a nota da caixa.
            *_pedido(1, "313201", "21", itens=2, codigos=["b115.16", "ucp001"]),
            _etiqueta("313201", nf_caixa_pdf=b"%PDF-caixa"),
            # Duas malas: um armazém só. Etiqueta sem a nota da caixa.
            *_pedido(2, "313202", "21", itens=2, codigos=["b115.16", "b111.20"]),
            _etiqueta("313202"),
            # Dois armazéns, mas sem etiqueta nem prazo: não há o que mostrar.
            *_pedido(3, "313203", "6", itens=2, codigos=["b115.16", "ucp001"]),
        ]
    )
    await db.commit()

    r = await client.post(ROTA, json={"numeros": ["313201", "313202", "313203"]})

    assert r.status_code == 200, r.text
    pedidos = r.json()["pedidos"]
    assert set(pedidos) == {"313201", "313202"}
    assert pedidos["313201"] == {
        **VAZIO,
        "etiqueta_em": PRONTA.isoformat(),
        "nf_caixa": True,
        "compartilhado": True,
    }
    assert pedidos["313202"] == {**VAZIO, "etiqueta_em": PRONTA.isoformat()}
