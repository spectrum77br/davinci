"""O gerente de chamados procura problema no DaVinci e cria o chamado (15/12/2026).

Marco: "tem q ver a qstao dele procurar problemas no davinci pra abrir os chamados por ele
mesmo". `achados` só lê; `novo` só o cérebro com a guarda e ligado, com os freios."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.models import (
    AtendimentoAvaliacaoLoja,
    BlingOrder,
    Chamado,
    ChamadoCerebro,
    ChamadoMensagem,
    ChamadoPedido,
    Integration,
    OuvidoriaOcorrencia,
    OuvidoriaRobo,
    Refund,
    StoreInfo,
)
from app.models.integration import IntegrationPlatform
from app.security.cipher import encrypt_json

pytestmark = pytest.mark.asyncio

_GERENTE = "cerebro_gerente_teste"  # noqa: S105
_IA = "cerebro_ia_teste"  # noqa: S105
_G = {"X-Agent-Token": _GERENTE}
TEXTO = "Solicito o reembolso do produto extraviado, entregue à transportadora em 02/12/2026."


def _hash(t: str) -> str:
    return hashlib.sha256(t.encode()).hexdigest()


@pytest.fixture
async def cenario(client, db, make_user):
    dono = await make_user()
    ia = ChamadoCerebro(nome="IA de Chamado", token_hash=_hash(_IA), ligada=True, exclusivo=True)
    gerente = ChamadoCerebro(nome="Gerente de Chamados", token_hash=_hash(_GERENTE))
    db.add_all([ia, gerente])
    db.add_all(
        [
            StoreInfo(
                user_id=dono.id,
                bling_store_id="901",
                platform="Mercado Livre",
                account_name="forpaper",
            ),
            StoreInfo(
                user_id=dono.id, bling_store_id="902", platform="Shopee", account_name="minas"
            ),
        ]
    )
    agora = datetime.now(UTC)
    for numero, loja, numeroloja in (("500100", "901", "2000001"), ("500200", "902", "26SHOPEE1")):
        db.add(
            BlingOrder(
                bling_id=int(numero),
                numero=numero,
                numeroloja=numeroloja,
                loja=loja,
                data=agora - timedelta(days=5),
                item_index=0,
                item_descricao="Mala ABS 24",
                item_codigo="b019.24",
            )
        )
    await db.commit()
    return {"ia": ia, "gerente": gerente, "agora": agora}


async def _passa_a_guarda(db, c) -> None:
    c["ia"].exclusivo = False
    c["ia"].ligada = False
    c["gerente"].exclusivo = True
    c["gerente"].ligada = True
    await db.commit()


async def test_achados_so_le_e_junta_as_tres_fontes(client, db, cenario):
    agora = cenario["agora"]
    db.add_all(
        [
            # entra: prejuízo, ninguém conferiu, pedido sem chamado
            Refund(
                pedido_bling="500200",
                plataforma="Shopee",
                conta="minas",
                tipo="Extraviado",
                prejuizo=310.5,
                data=agora - timedelta(days=3),
                observacao="  não chegou  ",
            ),
            # fora: conferido / sem prejuízo / velho demais / pedido já tem chamado
            Refund(
                pedido_bling="500201",
                conta="minas",
                tipo="Extraviado",
                prejuizo=90,
                conferido=True,
                data=agora - timedelta(days=3),
            ),
            Refund(
                pedido_bling="500202",
                conta="minas",
                tipo="Cliente",
                prejuizo=0,
                data=agora - timedelta(days=3),
            ),
            Refund(
                pedido_bling="500203",
                conta="minas",
                tipo="Extraviado",
                prejuizo=70,
                data=agora - timedelta(days=200),
            ),
            Refund(
                pedido_bling="500100",
                conta="forpaper",
                tipo="Logistica",
                prejuizo=21.6,
                data=agora - timedelta(days=3),
            ),
        ]
    )
    com = Chamado(pedido_bling="500100", origem="margem", canal="robo", plataforma="Mercado Livre")
    parado = Chamado(
        pedido_bling="500300", origem="devolucao", canal="robo", plataforma="Amazon", conta="vortan"
    )
    db.add_all([com, parado])
    await db.flush()
    velha = ChamadoMensagem(
        chamado_id=parado.id,
        direcao="enviada",
        tipo="abertura",
        texto="abrir",
        canal="robo",
        status="falhou",
        erro="formulário não abriu",
    )
    db.add(velha)
    db.add(
        OuvidoriaRobo(chave="vigia_teste", nome="Vigia de teste", area="chamados", modo="ligado")
    )
    db.add(
        OuvidoriaRobo(chave="vigia_fora", nome="Vigia de pedidos", area="pedidos", modo="ligado")
    )
    await db.flush()
    velha.created_at = agora - timedelta(hours=50)
    db.add_all(
        [
            OuvidoriaOcorrencia(
                robo_chave="vigia_teste",
                chave="c1",
                titulo="Leitura parada",
                pedido="500100",
                aberta_em=agora,
                ultima_vista_em=agora,
                precisa_pessoa=True,
            ),
            OuvidoriaOcorrencia(
                robo_chave="vigia_teste",
                chave="c2",
                titulo="Já fechada",
                aberta_em=agora,
                ultima_vista_em=agora,
                fechada_em=agora,
            ),
            OuvidoriaOcorrencia(
                robo_chave="vigia_fora",
                chave="c3",
                titulo="Nota cheia",
                aberta_em=agora,
                ultima_vista_em=agora,
            ),
        ]
    )
    await db.commit()
    antes = (await db.execute(select(Chamado.id))).scalars().all()

    # o gerente desligado e sem a guarda já pode procurar
    r = await client.post("/api/chamados/agent/achados", headers=_G, json={})
    assert r.status_code == 200, r.text
    out = r.json()
    assert [
        (x["pedido_bling"], x["tipo"], x["prejuizo"], x["observacao"]) for x in out["reembolso"]
    ] == [("500200", "Extraviado", 310.5, "não chegou")]
    assert out["reembolso_total"] == 1 and out["reembolso_prejuizo"] == 310.5
    assert [(x["pedido_bling"], x["status"], x["erro"]) for x in out["aberturas_paradas"]] == [
        ("500300", "falhou", "formulário não abriu")
    ]
    assert out["aberturas_paradas"][0]["parada_ha_horas"] >= 49
    assert [(x["robo"], x["titulo"], x["pedido"]) for x in out["ouvidoria"]] == [
        ("Vigia de teste", "Leitura parada", "500100")
    ]
    # só leu: nenhum chamado novo
    assert (await db.execute(select(Chamado.id))).scalars().all() == antes
    # sem senha de cérebro, nada
    r = await client.post("/api/chamados/agent/achados", headers={"X-Agent-Token": "x"}, json={})
    assert r.status_code == 401


async def test_novo_so_com_a_guarda_e_com_os_freios(client, db, cenario):
    corpo = {
        "pedido": "500200",
        "origem": "logistica",
        "motivo": "extravio sem chamado no Reembolso",
        "texto": TEXTO,
    }

    # antes da troca de guarda o gerente não cria nada
    r = await client.post("/api/chamados/agent/novo", headers=_G, json=corpo)
    assert r.status_code == 403 and r.json()["detail"]["code"] == "cerebro_sem_guarda"
    assert (await db.execute(select(Chamado.id))).scalars().all() == []

    await _passa_a_guarda(db, cenario)
    # a IA de Chamado, sem a guarda, também não
    r = await client.post("/api/chamados/agent/novo", headers={"X-Agent-Token": _IA}, json=corpo)
    assert r.status_code == 403

    # pedido que o DaVinci não conhece não vira chamado
    r = await client.post(
        "/api/chamados/agent/novo", headers=_G, json={**corpo, "pedido": "999999"}
    )
    assert r.status_code == 404 and r.json()["detail"]["code"] == "chamado_pedido_nao_encontrado"

    # Shopee: nasce fora de fila, o gerente abre na tela
    r = await client.post(
        "/api/chamados/agent/novo", headers=_G, json={**corpo, "a_pedido_de": "Marco"}
    )
    assert r.status_code == 200, r.text
    novo = r.json()
    assert novo["fila"] == "tela" and novo["conta"] == "minas" and novo["pedido_bling"] == "500200"
    ch = (await db.execute(select(Chamado).where(Chamado.pedido_bling == "500200"))).scalar_one()
    assert ch.canal == "robo" and ch.origem == "logistica" and ch.pedido_marketplace == "26SHOPEE1"
    assert (
        ch.observacao
        == "Aberto pelo Gerente de Chamados (a pedido de Marco): extravio sem chamado no Reembolso"
    )
    msgs = (
        (await db.execute(select(ChamadoMensagem).where(ChamadoMensagem.chamado_id == ch.id)))
        .scalars()
        .all()
    )
    abertura = next(m for m in msgs if m.tipo == "abertura")
    assert (abertura.status, abertura.canal, abertura.autor_nome, abertura.texto) == (
        "registrada",
        "robo",
        "Gerente de Chamados",
        TEXTO,
    )
    assert any(
        m.tipo == "sistema" and "registrado pelo Gerente de Chamados" in m.texto for m in msgs
    )

    # o mesmo pedido e origem não ganha outro
    r = await client.post("/api/chamados/agent/novo", headers=_G, json=corpo)
    assert r.status_code == 409 and r.json()["detail"] == {
        "code": "chamado_ja_existe",
        "chamado_id": str(ch.id),
        "protocolo": None,
    }
    # nem logo depois de fechado
    ch.resolvido = True
    await db.commit()
    r = await client.post("/api/chamados/agent/novo", headers=_G, json=corpo)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "chamado_recente"

    # texto curto demais ou origem que não existe: recusado na entrada
    r = await client.post(
        "/api/chamados/agent/novo", headers=_G, json={**corpo, "pedido": "500100", "texto": "abre"}
    )
    assert r.status_code == 422
    r = await client.post(
        "/api/chamados/agent/novo", headers=_G, json={**corpo, "pedido": "500100", "origem": "x"}
    )
    assert r.status_code == 422


async def test_novo_do_mercado_livre_cai_na_fila_de_abertura(client, db, cenario):
    await _passa_a_guarda(db, cenario)
    cenario["gerente"].abre_ml = True
    linha = Refund(
        pedido_bling="500100",
        plataforma="Mercado Livre",
        conta="forpaper",
        tipo="Logistica",
        prejuizo=21.6,
        data=cenario["agora"] - timedelta(days=2),
    )
    outra = Refund(pedido_bling="500200", conta="minas", tipo="Extraviado", prejuizo=80)
    db.add_all([linha, outra])
    await db.commit()
    corpo = {
        "pedido": "2000001",
        "origem": "margem",
        "motivo": "frete cobrado a mais sem chamado",
        "texto": TEXTO,
    }

    # a linha do Reembolso tem de ser do mesmo pedido
    r = await client.post(
        "/api/chamados/agent/novo", headers=_G, json={**corpo, "refund_id": str(outra.id)}
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "reembolso_de_outro_pedido"

    r = await client.post(
        "/api/chamados/agent/novo", headers=_G, json={**corpo, "refund_id": str(linha.id)}
    )
    assert r.status_code == 200, r.text
    novo = r.json()
    assert novo["fila"] == "ml" and novo["pedido_bling"] == "500100"
    ch = await db.get(Chamado, novo["chamado_id"])
    assert ch.origem_ref == str(linha.id)

    # está na fila que o cérebro do ML já lê
    fila = await client.post("/api/chamados/agent/abrir-ml/fila", headers=_G, json={})
    assert fila.status_code == 200, fila.text
    assert [t["mensagem_id"] for t in fila.json()["tarefas"]] == [novo["mensagem_id"]]

    # e a linha do Reembolso sai dos achados (o pedido agora tem chamado)
    achados = (await client.post("/api/chamados/agent/achados", headers=_G, json={})).json()
    assert [x["pedido_bling"] for x in achados["reembolso"]] == ["500200"]


async def test_venda_que_entrou_no_chamado_de_frete_de_outra(client, db, cenario):
    """18/12/2026: o robô junta num chamado as vendas com a mesma causa
    (services/chamado_frete_ml). A venda não volta como achado nem ganha o dela."""
    await _passa_a_guarda(db, cenario)
    frete = Chamado(pedido_bling="500300", origem="margem", canal="robo", plataforma="ml")
    atraso = Chamado(pedido_bling="500400", origem="logistica", canal="api", plataforma="ml")
    db.add_all([frete, atraso])
    await db.flush()
    db.add_all(
        [
            ChamadoPedido(chamado_id=frete.id, pedido_bling="500100", motivo="frete MLB5001"),
            # lote de atraso não fala da perda: o pedido segue nos achados, como antes
            ChamadoPedido(chamado_id=atraso.id, pedido_bling="500200", motivo="fila"),
        ]
    )
    for numero, conta, tipo in (
        ("500100", "forpaper", "Logistica"),
        ("500200", "minas", "Extraviado"),
    ):
        db.add(
            Refund(
                pedido_bling=numero,
                conta=conta,
                tipo=tipo,
                prejuizo=9.45,
                data=cenario["agora"] - timedelta(days=2),
            )
        )
    await db.commit()

    achados = (await client.post("/api/chamados/agent/achados", headers=_G, json={})).json()
    assert [x["pedido_bling"] for x in achados["reembolso"]] == ["500200"]

    corpo = {"motivo": "frete cobrado a mais", "texto": TEXTO}
    r = await client.post(
        "/api/chamados/agent/novo",
        headers=_G,
        json={**corpo, "pedido": "500100", "origem": "margem"},
    )
    assert r.status_code == 409
    assert r.json()["detail"]["chamado_id"] == str(frete.id)
    r = await client.post(
        "/api/chamados/agent/novo",
        headers=_G,
        json={**corpo, "pedido": "500200", "origem": "logistica"},
    )
    assert r.status_code == 200, r.text


async def test_novo_tem_teto_por_hora(client, db, cenario):
    from app.routers import chamados_gerente

    await _passa_a_guarda(db, cenario)
    for i in range(chamados_gerente._TETO_HORA):
        db.add(
            Chamado(
                pedido_bling=f"6000{i}",
                origem="logistica",
                canal="robo",
                observacao=f"Aberto pelo Gerente de Chamados: teste {i}",
            )
        )
    # o que outro robô criou não entra na conta do gerente
    db.add(Chamado(pedido_bling="60009", origem="margem", canal="robo", observacao="frete a mais"))
    await db.commit()
    r = await client.post(
        "/api/chamados/agent/novo",
        headers=_G,
        json={
            "pedido": "500200",
            "origem": "logistica",
            "motivo": "extravio sem chamado",
            "texto": TEXTO,
        },
    )
    assert r.status_code == 429 and r.json()["detail"]["code"] == "limite_de_criacao_hora"


async def test_achados_traz_a_avaliacao_baixa_sem_chamado(client, db, cenario, make_user):
    """15/12/2026 (Marco): avaliação que não é culpa da loja (falava de um perfume que ela nem
    vende) também é chamado que o gerente abre. A busca entrega as de 1 a 3 estrelas com
    texto, sem o nome do comprador."""
    agora = cenario["agora"]
    loja = Integration(
        user_id=(await make_user()).id,
        platform=IntegrationPlatform("shopee"),
        name="poofy",
        credentials=encrypt_json({"access_token": "t", "shop_id": 111}),
    )
    db.add(loja)
    await db.flush()

    def aval(cid: str, pedido: str, estrelas: int, texto: str | None, dias: int = 1, **kw):
        return AtendimentoAvaliacaoLoja(
            integration_id=loja.id,
            plataforma="shopee",
            comentario_id=cid,
            pedido=pedido,
            comprador_nome_loja="comprador_x",
            estrelas=estrelas,
            texto=texto,
            criado_em=agora - timedelta(days=dias),
            **kw,
        )

    db.add_all(
        [
            aval("c1", "26PERFUME1", 3, "o kit de perfume veio errado", editavel="EDITABLE"),
            aval("c2", "26BOA", 5, "amei a mala"),  # nota boa
            aval("c3", "26SEMTEXTO", 1, None),  # sem texto não há o que contestar
            aval("c4", "26VELHA", 2, "demorou", dias=40),  # passou dos 30 dias
            aval("c5", "26JATEM", 1, "veio outro produto", resposta_loja="Sentimos muito."),
            Chamado(pedido_marketplace="26JATEM", origem="vendas", canal="robo"),
        ]
    )
    await db.commit()

    r = await client.post("/api/chamados/agent/achados", headers=_G, json={})
    assert r.status_code == 200, r.text
    achadas = r.json()["avaliacoes"]
    assert [
        (a["pedido_marketplace"], a["conta"], a["estrelas"], a["editavel"]) for a in achadas
    ] == [("26PERFUME1", "poofy", 3, "EDITABLE")]
    assert (
        achadas[0]["texto"] == "o kit de perfume veio errado" and achadas[0]["respondida"] is False
    )
    assert "comprador_x" not in r.text


async def test_achados_traz_a_cobranca_da_devolucao_por_peca_sem_fala(client, db, cenario):
    """18/12/2026 (Marco: "cheque por que o gerente de chamados ta deixando tantos casos no
    precisa de humano [...] faca ele conseguir oq da"). O chamado que a devolução por peça
    criou para cobrar a plataforma, com a chave de envio desligada, nunca falou com ela e
    nenhuma fila o trazia. Entra na busca com o prazo da loja, o vídeo da abertura de cada
    peça, os anexos e a última decisão; o que já falou, tem protocolo, está decidido ou não
    é da devolução por peça fica de fora."""
    from app.models import ChamadoAnexo, DevolucaoRastreio, Devolution
    from app.services.chamados_cobranca import OBS_ABERTURA

    agora = cenario["agora"]

    def peca(pedido: str, link: str | None) -> Devolution:
        return Devolution(pedido_bling=pedido, conta="minas", sku="dg060", link_abertura=link)

    pecas = {
        n: peca(n, f"https://mega.nz/file/{n}" if n != "600003" else None)
        for n in ("600001", "600002", "600003", "600004", "600005", "600006", "600007")
    }
    extra = peca("600001", "https://mega.nz/file/600001b")
    db.add_all([*pecas.values(), extra])
    await db.flush()

    def cobra(pedido: str, valor: float, *ids, **kw) -> Chamado:
        dados = {
            "pedido_bling": pedido,
            "plataforma": "Shopee",
            "conta": "minas",
            "origem": "devolucao",
            "canal": "manual",
            "observacao": f"{OBS_ABERTURA}R$ {valor:.2f} da plataforma",
            "valor_cobrado": valor,
            "cobranca": [
                {
                    "peca": str(i),
                    "codigo": "dg060",
                    "nome": "Relógio",
                    "situacao": "Perdimento",
                    "valor": f"{valor:.2f}",
                    "pede": "danificado",
                }
                for i in (ids or (pecas[pedido].id,))
            ],
        }
        dados.update(kw)
        return Chamado(**dados)

    vence_hoje = cobra("600001", 170.0, pecas["600001"].id, extra.id)
    vencido = cobra("600002", 650.0)
    sem_prazo = cobra("600003", 90.0)
    ja_falou = cobra("600004", 200.0)
    com_protocolo = cobra("600005", 4.5, chamado="PROT12345")
    decidido = cobra("600006", 81.0, resolvido=True)
    encerrado = cobra("600007", 700.0, status_plataforma="encerrado")
    da_tela_antiga = Chamado(
        pedido_bling="600008",
        plataforma="Shopee",
        conta="minas",
        origem="devolucao",
        canal="robo",
        valor_cobrado=55,
    )
    db.add_all(
        [
            vence_hoje,
            vencido,
            sem_prazo,
            ja_falou,
            com_protocolo,
            decidido,
            encerrado,
            da_tela_antiga,
        ]
    )
    db.add_all(
        [
            DevolucaoRastreio(
                pedido_bling="600001",
                acao_auto="Upload Evidence",
                prazo_acao_auto=agora + timedelta(hours=3),
            ),
            DevolucaoRastreio(
                pedido_bling="600002",
                acao_auto="Responder a devolução",
                prazo_acao_auto=agora - timedelta(hours=5),
            ),
        ]
    )
    await db.flush()
    db.add_all(
        [
            ChamadoMensagem(
                chamado_id=ja_falou.id,
                direcao="enviada",
                tipo="replica",
                texto="Contestamos a devolução com o vídeo.",
                canal="robo",
                status="enviada",
            ),
            ChamadoMensagem(
                chamado_id=vence_hoje.id,
                direcao="sistema",
                tipo="analise",
                texto="Análise do Gerente de Chamados [devolucao]: falta a foto → pedir humano",
                canal="robo",
                status="registrada",
            ),
            ChamadoAnexo(
                chamado_id=sem_prazo.id,
                filename="peca.jpg",
                content_type="image/jpeg",
                size_bytes=3,
                blob=b"abc",
            ),
        ]
    )
    await db.commit()
    antes = (await db.execute(select(Chamado.id))).scalars().all()

    r = await client.post("/api/chamados/agent/achados", headers=_G, json={})
    assert r.status_code == 200, r.text
    out = r.json()
    cob = out["cobrancas"]
    # ordem: o que vence primeiro; depois sem prazo; vencido por último
    assert [(c["pedido_bling"], c["vencido"]) for c in cob] == [
        ("600001", False),
        ("600003", False),
        ("600002", True),
    ]
    assert out["cobrancas_total"] == 3 and out["cobrancas_valor"] == 910.0
    primeiro = cob[0]
    assert primeiro["acao_da_loja"] == "Upload Evidence" and primeiro["prazo"]
    assert primeiro["videos"] == ["https://mega.nz/file/600001", "https://mega.nz/file/600001b"]
    assert primeiro["valor_cobrado"] == 170.0 and primeiro["anexos"] == 0
    assert (
        primeiro["pecas"]
        == [
            {
                "codigo": "dg060",
                "nome": "Relógio",
                "situacao": "Perdimento",
                "valor": "170.00",
                "pede": "danificado",
            }
        ]
        * 2
    )
    assert primeiro["ultima_analise"].endswith("→ pedir humano")
    assert cob[1]["videos"] == [] and cob[1]["anexos"] == 1 and cob[1]["prazo"] is None
    assert cob[2]["acao_da_loja"] == "Responder a devolução"
    # o limite corta depois da ordem
    r = await client.post("/api/chamados/agent/achados", headers=_G, json={"limite": 1})
    assert [c["pedido_bling"] for c in r.json()["cobrancas"]] == ["600001"]
    assert r.json()["cobrancas_total"] == 3
    # só leu: nenhum chamado novo, nada mudou
    assert (await db.execute(select(Chamado.id))).scalars().all() == antes
