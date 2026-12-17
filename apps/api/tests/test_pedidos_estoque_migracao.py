"""10/12/2026 — o pessoal do Controle de Estoque passa a trabalhar na tela Pedidos.

Pedido do Eduardo: "o pessoal do controle de estoque onde eles emitem as etiquetas ... vao ser
migrados para a aba nova pedidos ... eles so vao ver os processos deles ... travada em layout";
"controle de estoque vamos tirar, vai ficar so pedidos". O que estes testes provam:

- o operador de estoque (Controle de Estoque "ver" + tag) lê a tela Pedidos sem a permissão
  erp_pedidos, dentro da cerca das tags dele (a de 09/12, erp_local_tests/
  test_pedidos_cerca_tag_envio.py), e o /me manda a tabela travada (sem Layout, só as colunas de
  trabalho), a não ser que o Layout dele esteja liberado (11/12: a caixinha "A pessoa usa o Layout"
  do grupo que lhe abre Pedidos; sem Pedidos, a chave por pessoa — erp_acesso.layout_liberado; o
  caminho inteiro pelo cadastro está em tests/test_layout_caixinha_grupos.py); quem não tem tag
  continua fora; o administrador não muda;
- Status na plataforma/Envio abrem para ele, sempre na cerca; Chamado e Vídeo não (o Eduardo: não
  são usados), e a Manutenção (custo e valor) continua só do Pedidos dos grupos;
- o Imprimir some no pedido dividido (`restrita`) e a etiqueta continua exigindo todos os itens.
"""

# ruff: noqa: F811 - fixtures importadas de tests/test_pedidos_consulta

from __future__ import annotations

from datetime import UTC, date, datetime

import httpx
import pytest
from sqlalchemy import update

from app.erp_local import store_sales_filtros
from app.models import BlingOrder, Chamado, Logistica, NfEtiquetaArquivo, UserRole
from app.routers import pedido_logistica
from app.services import acesso_colunas, erp_acesso, flex_config, logistica_rules
from app.services import pedidos_consulta as svc
from tests.test_pedidos_consulta import (  # noqa: F401
    MALAS,
    PI,
    ROTA,
    V2,
    erp,
    exemplo,
    numeros,
    para_o_erp,
    pessoa_de,
)

ESTOQUE = {"controle_estoque": {"view": True, "edit": True, "delete": True}}
VER = {"erp_pedidos": {"view": True, "edit": False, "delete": False}}
PRONTA = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


@pytest.fixture
async def harry(db, make_user, auth_as, monkeypatch):
    """Administrador liberado no ERP (cria os casos pela Logística)."""
    u = await make_user(role=UserRole.ADMIN, email="harry@davinci-test.com")
    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({u.email}))
    auth_as(u)
    pedido_logistica.esquecer_urgentes()
    return u


def _pedido(bling_id, numero, codigos, situacao="21"):
    return [
        BlingOrder(bling_id=bling_id, numero=numero, item_codigo=c, item_index=i, situacao=situacao)
        for i, c in enumerate(codigos)
    ]


def _etiqueta(numero):
    return NfEtiquetaArquivo(
        pedido_bling=numero,
        filename="e.pdf",
        content_type="application/pdf",
        blob=b"%PDF",
        created_at=PRONTA,
    )


# ── Acesso e Layout ──────────────────────────────────────────────────────────────────────────────


async def test_operador_de_estoque_le_a_tela_pedidos_na_cerca_dele(client, erp, pessoa_de, auth_as):
    paris = await pessoa_de(role=UserRole.USER, permissions=ESTOQUE, stock_tags=["pi"])
    assert erp_acesso.ve_pedidos(paris) and erp_acesso.nivel(paris) == "movimentacao"
    auth_as(paris)
    r = await client.post(ROTA, json={})
    assert numeros(r) == [PI] and r.json()["total"] == 1
    # As colunas fechadas pela trava também saem da resposta (Total e CEP).
    item = r.json()["items"][0]
    assert item["total"] is None and item["cep"] is None and item["buyer"]

    me = (await client.get("/api/auth/me")).json()
    assert me["erp_pedidos"] is True and me["erp_pedidos_estoque"] is True
    travada = me["colunas"]["pedidos"]
    assert travada["sem_layout"] is True
    abertas = [c["chave"] for c in acesso_colunas.para_a_tela() if c["chave"] == "pedidos"]
    assert abertas == ["pedidos"]
    todas = set(acesso_colunas.POR_CHAVE["pedidos"].chaves)
    assert set(travada["ocultas"]) == todas - set(acesso_colunas.COLUNAS_DO_ESTOQUE)
    assert (
        {"status", "envio", "plataforma", "corte", "tag_envio", "imprimir"}
        <= set(acesso_colunas.COLUNAS_DO_ESTOQUE)
        <= todas
    )
    assert {"chamado", "video_envio"} <= set(travada["ocultas"])

    # factor (mala, eletro e cd): os pedidos de mala, nas situações do armazém (11/12: o 310854
    # está Atendido e o V2 ainda não tem pedido no sistema; ver o teste das situações abaixo).
    factor = await pessoa_de(
        role=UserRole.USER, permissions=ESTOQUE, stock_tags=["mala", "eletro", "cd"]
    )
    auth_as(factor)
    assert numeros(await client.post(ROTA, json={})) == []
    exemplo.mirror(erp, MALAS, "310854", "15")
    exemplo.mirror(erp, V2, "311400", "21")
    store_sales_filtros.forget()
    assert numeros(await client.post(ROTA, json={})) == [V2, MALAS]


async def test_sem_tag_nao_entra_e_o_administrador_nao_muda(client, erp, pessoa_de, auth_as):
    jinshi = await pessoa_de(role=UserRole.USER, permissions=ESTOQUE, stock_tags=[])
    assert not erp_acesso.ve_pedidos(jinshi)
    auth_as(jinshi)
    r = await client.post(ROTA, json={})
    assert r.status_code == 403 and r.json()["detail"] == {"code": "erp_sem_acesso"}

    admin = await pessoa_de(role=UserRole.ADMIN, permissions=ESTOQUE, stock_tags=["pi"])
    assert not erp_acesso.ve_pedidos(admin)
    assert acesso_colunas.da_pessoa(admin) == {}


async def test_quem_so_tem_a_permissao_erp_pedidos_segue_com_o_layout_dos_grupos(
    client, erp, pessoa_de, auth_as
):
    marco = await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["pi"])
    assert erp_acesso.ve_pedidos(marco) and not erp_acesso.operador_de_estoque(marco)
    assert acesso_colunas.da_pessoa(marco) == {}
    auth_as(marco)
    assert numeros(await client.post(ROTA, json={})) == [PI]


async def test_o_que_o_grupo_fecha_continua_fechado_para_o_estoque(
    client, db, erp, pessoa_de, auth_as
):
    # Revisão de 10/12: a trava do estoque SOMA com o que os grupos da pessoa fecham — o Cliente e
    # o Código fechados pelo grupo não voltam (nem na tela nem na resposta).
    # 11/12: como o cadastro grava de verdade — a tabela Pedidos só entra no grupo que abre a tela
    # (erp_pedidos "ver"), e a pessoa só fica travada com a caixinha do Layout desmarcada
    # (sem_layout). Com a caixinha marcada ela é liberada, e o fechado continua fechado do mesmo
    # jeito (test_a_caixinha_do_grupo_libera_o_layout_do_operador).
    paris = await pessoa_de(role=UserRole.USER, permissions={**ESTOQUE, **VER}, stock_tags=["pi"])
    paris.colunas_grupo = {"pedidos": {"ocultas": ["cliente", "sku"], "sem_layout": True}}
    await db.commit()
    assert not erp_acesso.layout_liberado(paris)
    travada = acesso_colunas.da_pessoa(paris)["pedidos"]
    assert travada["sem_layout"] is True and travada["situacoes"] == [6, 21, 15]
    assert {"cliente", "sku"} <= set(travada["ocultas"])
    assert set(travada["ocultas"]) >= set(acesso_colunas.POR_CHAVE["pedidos"].chaves) - set(
        acesso_colunas.COLUNAS_DO_ESTOQUE
    )
    assert list(travada["ocultas"]) == [
        c for c in acesso_colunas.POR_CHAVE["pedidos"].chaves if c in set(travada["ocultas"])
    ]
    auth_as(paris)
    r = await client.post(ROTA, json={})
    assert numeros(r) == [PI]
    assert not r.json()["items"][0]["buyer"]


async def test_a_manutencao_segue_so_do_pedidos_dos_grupos(client, db, harry, make_user, auth_as):
    # Revisão de 10/12: a subaba Manutenção mostra o custo do produto e o valor do serviço; o
    # pessoal do estoque não a tinha e continua sem. M-1015 (17/12/2026): ela tem a caixinha dela
    # nos grupos (`pedidos_manutencao`); só a Pedidos já não a dá (a migração 0687 copiou a
    # Pedidos de cada um para a Manutenção, então ninguém perdeu no dia).
    manutencao = {"pedidos_manutencao": {"view": True, "edit": False, "delete": False}}
    estoque = await make_user(role=UserRole.USER, permissions=ESTOQUE)
    so_pedidos = await make_user(role=UserRole.USER, permissions=VER)
    grupos = await make_user(role=UserRole.USER, permissions={**VER, **manutencao})
    os_dois = await make_user(role=UserRole.USER, permissions={**ESTOQUE, **manutencao})
    for u in (estoque, so_pedidos, grupos, os_dois):
        u.stock_tags = ["pi"]
    await db.commit()
    casos = ((estoque, 403), (so_pedidos, 403), (grupos, 200), (os_dois, 200), (harry, 200))
    for quem, esperado in casos:
        auth_as(quem)
        r = await client.get("/api/pedidos-venda/manutencao")
        assert r.status_code == esperado, (quem.email, r.text)


async def test_a_trava_nao_corta_o_controle_de_estoque(pessoa_de):
    paris = await pessoa_de(role=UserRole.USER, permissions=ESTOQUE, stock_tags=["pi"])
    # A trava é da tela Pedidos: o Controle de Estoque e a PedidosEstoque seguem só com os grupos.
    assert acesso_colunas.campos_fechados_na_operacao(paris) == frozenset()
    assert acesso_colunas.sem_layout_dos_grupos(paris, "pedidos") is False
    assert "total" in acesso_colunas.campos_cortados(paris, "pedidos")


# ── Status, Envio e Chamado na cerca ─────────────────────────────────────────────────────────────


async def test_status_e_chamado_so_dos_pedidos_da_cerca(client, db, harry, make_user, auth_as):
    db.add_all([*_pedido(1, "313501", ["dg090.pi"]), *_pedido(2, "313502", ["dg091.sp"])])
    for numero in ("313501", "313502"):
        db.add(
            Chamado(
                pedido_bling=numero,
                plataforma="shopee",
                conta="kfa",
                origem="devolucao",
                canal="manual",
                data=datetime(2026, 12, 9, tzinfo=UTC).date(),
            )
        )
        r = await client.post(
            "/api/logistica",
            json={
                "data": "2026-12-09",
                "pedido_bling": numero,
                "pedido_marketplace": f"MK{numero}",
                "plataforma": "Shopee",
                "conta": "kfa",
                "status_bling": "Em aberto",
            },
        )
        assert r.status_code == 201, r.text
    await db.commit()

    paris = await make_user(role=UserRole.USER, permissions=ESTOQUE)
    paris.stock_tags = ["pi"]
    await db.commit()
    auth_as(paris)
    r = await client.post("/api/pedidos-venda/logistica", json={"numeros": ["313501", "313502"]})
    assert r.status_code == 200, r.text
    assert set(r.json()["pedidos"]) == {"313501"}
    # O Chamado é fechado pela trava do estoque (o Eduardo: não é usado): o servidor não manda nada,
    # nem pedindo pelo número da plataforma de outro pedido.
    for corpo in (
        {"pedidos": [{"numero": "313501", "marketplace": "MK313501"}, {"numero": "313502"}]},
        {"pedidos": [{"numero": "313501", "marketplace": "MK313502"}]},
    ):
        r = await client.post("/api/pedidos-venda/chamados", json=corpo)
        assert r.status_code == 200, r.text
        assert r.json() == {"pedidos": {}}
    # O administrador (Pedidos inteiro) segue com a coluna.
    auth_as(harry)
    r = await client.post(
        "/api/pedidos-venda/chamados",
        json={"pedidos": [{"numero": "313501", "marketplace": "MK313501"}, {"numero": "313502"}]},
    )
    assert r.status_code == 200, r.text
    assert {v["pedido_bling"] for v in r.json()["pedidos"].values()} == {"313501", "313502"}
    # Um grupo que fecha o Status na plataforma e o Envio: o servidor também não manda. 11/12: como
    # o cadastro grava (o grupo abre Pedidos para fechar colunas dela), com a caixinha do Layout
    # desmarcada (travado) e marcada (liberado: aí o Chamado, que só a trava fechava, responde).
    # 16/12/2026: a Localização é coluna própria nos grupos: com o Layout liberado ela segue aberta
    # (só ela vai); na trava do estoque ela é fechada como as outras fora das colunas de trabalho.
    for sem_layout, chamados, pedidos in (
        (True, set(), {}),
        (False, {"313501"}, {"313501": {"localizacao": None}}),
    ):
        paris.permissions = {**ESTOQUE, **VER}
        paris.colunas_grupo = {
            "pedidos": {"ocultas": ["status", "envio"], "sem_layout": sem_layout}
        }
        await db.commit()
        assert erp_acesso.layout_liberado(paris) is not sem_layout
        auth_as(paris)
        r = await client.post("/api/pedidos-venda/logistica", json={"numeros": ["313501"]})
        assert r.status_code == 200 and r.json() == {"envios": {}, "pedidos": pedidos}, sem_layout
        r = await client.post(
            "/api/pedidos-venda/chamados",
            json={"pedidos": [{"numero": "313501"}, {"numero": "313502"}]},
        )
        assert r.status_code == 200, r.text
        vistos = {v["pedido_bling"] for v in r.json()["pedidos"].values()}
        assert vistos == chamados, sem_layout  # o 313502 (.sp) fica fora da cerca nos dois casos
    paris.permissions = dict(ESTOQUE)
    paris.colunas_grupo = None
    await db.commit()
    auth_as(paris)
    # O painel e os urgentes seguem só para o Pedidos inteiro.
    assert (await client.get("/api/pedidos-venda/313501/logistica")).status_code == 403

    # Sem tag: nada. 17/12/2026 (Eduardo: "se marcar que e para ver e para ver", "não pode ter uma
    # trava"): quem só tem a permissão erp_pedidos (os grupos do Marco, 09/12), sem o Controle de
    # Estoque "ver", recebe o Status, a Localização, o Envio e o Chamado como todo mundo que lê os
    # pedidos, só da cerca dele (o 313502 é .sp) e só com a coluna aberta no grupo.
    jinshi = await make_user(role=UserRole.USER, permissions=ESTOQUE)
    marco = await make_user(role=UserRole.USER, permissions=VER)
    marco.stock_tags = ["pi"]
    await db.commit()
    chamados = "/api/pedidos-venda/chamados"
    auth_as(jinshi)
    for rota, corpo in (
        ("/api/pedidos-venda/logistica", {"numeros": ["313501"]}),
        (chamados, {"pedidos": [{"numero": "313501"}]}),
    ):
        r = await client.post(rota, json=corpo)
        assert r.status_code == 403 and r.json()["detail"] == {"code": "erp_sem_acesso"}, rota
    auth_as(marco)
    r = await client.post("/api/pedidos-venda/logistica", json={"numeros": ["313501", "313502"]})
    assert r.status_code == 200, r.text
    assert set(r.json()["pedidos"]) == {"313501"}
    assert set(r.json()["pedidos"]["313501"]) == {"status", "localizacao"}
    corpo = {"pedidos": [{"numero": "313501"}, {"numero": "313502"}]}
    r = await client.post(chamados, json=corpo)
    assert r.status_code == 200, r.text
    assert {v["pedido_bling"] for v in r.json()["pedidos"].values()} == {"313501"}
    marco.colunas_grupo = {
        "pedidos": {"ocultas": ["status", "localizacao", "chamado"], "sem_layout": False}
    }
    await db.commit()
    r = await client.post("/api/pedidos-venda/logistica", json={"numeros": ["313501", "313502"]})
    assert r.status_code == 200 and r.json()["pedidos"] == {}
    assert (await client.post(chamados, json=corpo)).json() == {"pedidos": {}}


async def test_quem_tem_a_linha_do_melhor_envio_recebe_as_colunas_abertas_no_grupo(
    client, db, harry, make_user, auth_as
):
    """14/12/2026 (dono: "precisamos fazer tudo na aba que abre em envio proprio"): sem a subaba, a
    pessoa chega à etiqueta do Melhor Envio pela coluna Envio da lista. Quem tem a linha "Pedidos —
    Envios Melhor Envio" dos grupos sem o Controle de Estoque recebe o Envio dos pedidos da cerca
    dela; o painel do Status continua fechado.
    17/12/2026 (Eduardo: "se marcar que e para ver e para ver", "não pode ter uma trava"): o Status
    e a Localização também, como para todo mundo que lê os pedidos: cada coluna só aberta no grupo,
    com ou sem o Controle de Estoque. E os chamados valem para quem lê os pedidos."""
    db.add_all([*_pedido(21, "313701", ["dg090.pi"]), *_pedido(22, "313702", ["dg091.sp"])])
    await db.commit()
    for numero in ("313701", "313702"):
        r = await client.post(
            "/api/logistica",
            json={
                "data": "2026-12-09",
                "pedido_bling": numero,
                "pedido_marketplace": f"MK{numero}",
                "plataforma": "Amazon",
                "conta": "kia",
                "status_bling": "Em aberto",
            },
        )
        assert r.status_code == 201, r.text
    await db.execute(update(Logistica).values(amazon_canal="proprio"))
    await db.commit()
    corpo = {"numeros": ["313701", "313702"]}
    auth_as(harry)
    do_admin = (await client.post("/api/pedidos-venda/logistica", json=corpo)).json()
    assert {n: e["modo"] for n, e in do_admin["envios"].items()} == {
        "313701": "proprio",
        "313702": "proprio",
    }

    for caixinha in ("view", "edit", "delete"):
        ana = await make_user(
            role=UserRole.USER, permissions={**VER, "melhor_envio": {caixinha: True}}
        )
        ana.stock_tags = ["pi"]
        await db.commit()
        assert erp_acesso.ve_melhor_envio(ana)
        auth_as(ana)
        r = await client.post("/api/pedidos-venda/logistica", json=corpo)
        assert r.status_code == 200, r.text
        assert r.json() == {
            "envios": {"313701": do_admin["envios"]["313701"]},
            "pedidos": {"313701": do_admin["pedidos"]["313701"]},
        }
        # 17/12/2026: o Chamado deixou de ser só do pessoal do estoque (a caixinha do grupo
        # decide); o painel do Status continua fechado.
        r = await client.post(
            "/api/pedidos-venda/chamados", json={"pedidos": [{"numero": "313701"}]}
        )
        assert r.status_code == 200 and r.json() == {"pedidos": {}}
        assert (await client.get("/api/pedidos-venda/313701/logistica")).status_code == 403

    # A coluna que o grupo fechou continua fechada; com o Controle de Estoque, o mesmo.
    ana.colunas_grupo = {"pedidos": {"ocultas": ["envio"], "sem_layout": False}}
    await db.commit()
    auth_as(ana)
    r = await client.post("/api/pedidos-venda/logistica", json=corpo)
    assert r.json() == {"envios": {}, "pedidos": {"313701": do_admin["pedidos"]["313701"]}}
    ana.colunas_grupo = {"pedidos": {"ocultas": ["envio", "status"], "sem_layout": False}}
    await db.commit()
    r = await client.post("/api/pedidos-venda/logistica", json=corpo)
    assert r.json() == {"envios": {}, "pedidos": {"313701": {"localizacao": None}}}
    ana.colunas_grupo = None
    ana.permissions = {**ana.permissions, **ESTOQUE}
    await db.commit()
    auth_as(ana)
    r = await client.post("/api/pedidos-venda/logistica", json=corpo)
    assert set(r.json()["envios"]) == set(r.json()["pedidos"]) == {"313701"}
    # Sem a tela Pedidos (nem a permissão, nem a tag), a linha sozinha não abre nada.
    so = await make_user(role=UserRole.USER, permissions={"melhor_envio": {"view": True}})
    so.stock_tags = ["pi"]
    await db.commit()
    assert not erp_acesso.ve_melhor_envio(so)
    auth_as(so)
    assert (await client.post("/api/pedidos-venda/logistica", json=corpo)).status_code == 403


# ── Imprimir ─────────────────────────────────────────────────────────────────────────────────────


async def test_pedido_dividido_aparece_mas_o_imprimir_some(client, db, harry, make_user, auth_as):
    db.add_all(
        [
            *_pedido(11, "313601", ["dg090.pi", "dg091.sp"]),
            _etiqueta("313601"),
            *_pedido(12, "313602", ["dg092.pi"]),
            _etiqueta("313602"),
        ]
    )
    await db.commit()
    r = await client.post("/api/pedidos-venda/expedicao", json={"numeros": ["313601", "313602"]})
    assert {n: p["restrita"] for n, p in r.json()["pedidos"].items()} == {
        "313601": False,
        "313602": False,
    }, "o administrador imprime tudo"

    paris = await make_user(role=UserRole.USER, permissions=ESTOQUE)
    paris.stock_tags = ["pi"]
    await db.commit()
    auth_as(paris)
    r = await client.post("/api/pedidos-venda/expedicao", json={"numeros": ["313601", "313602"]})
    assert r.status_code == 200, r.text
    pedidos = r.json()["pedidos"]
    assert pedidos["313601"]["restrita"] is True and pedidos["313601"]["compartilhado"] is True
    assert pedidos["313602"]["restrita"] is False
    # A etiqueta do pedido dividido continua recusada (o PDF é do pacote inteiro).
    r = await client.post("/api/estoque/pedidos/etiquetas", json={"pedidos": ["313601"]})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "pedido_de_outra_equipe"


# ── Layout liberado (11/12) ─────────────────────────────────────────────────────────────────────
# Eduardo: "pro pessoal israel, marrocos e londres tem que liberar layout". A chave solta por pessoa
# (erp_acesso.LAYOUT_LIBERADO) tira a trava: a tabela fica como a de quem consulta (o que os grupos
# fecham continua fechado), com o Layout, e a tela começa nas colunas de trabalho (`padrao`).
# À tarde ("tem que valer ali no cadastro"): para quem tem a tela Pedidos (erp_pedidos "ver")
# manda SÓ a caixinha do grupo, nos dois sentidos; a chave fica valendo para quem não tem Pedidos.


async def test_layout_liberado_tira_a_trava_e_comeca_nas_colunas_de_trabalho(
    client, db, erp, pessoa_de, auth_as
):
    israel = await pessoa_de(
        role=UserRole.USER,
        permissions={**ESTOQUE, erp_acesso.LAYOUT_LIBERADO: True},
        stock_tags=["pi"],
    )
    assert erp_acesso.operador_de_estoque(israel) and erp_acesso.layout_liberado(israel)
    auth_as(israel)
    me = (await client.get("/api/auth/me")).json()
    assert me["erp_pedidos"] is True
    livre = me["colunas"]["pedidos"]
    assert livre == {
        "ocultas": [],
        "sem_layout": False,
        "padrao": list(acesso_colunas.COLUNAS_DO_ESTOQUE),
    }
    # A cerca é a mesma (as tags dele), e as colunas que a trava cortava voltam na resposta.
    r = await client.post(ROTA, json={})
    assert numeros(r) == [PI]
    item = r.json()["items"][0]
    assert item["buyer"] and "total" in item and item["total"] is not None

    # Quem não tem a chave (ou a tem diferente de true) continua travado.
    for valor in (None, False, "true", 1):
        perms = dict(ESTOQUE) if valor is None else {**ESTOQUE, erp_acesso.LAYOUT_LIBERADO: valor}
        paris = await pessoa_de(role=UserRole.USER, permissions=perms, stock_tags=["pi"])
        assert acesso_colunas.da_pessoa(paris)["pedidos"]["sem_layout"] is True, valor


async def test_layout_liberado_respeita_o_que_o_grupo_fecha(client, db, erp, pessoa_de, auth_as):
    # marrocos como está em produção: a chave por pessoa E o grupo que lhe abre Pedidos.
    marrocos = await pessoa_de(
        role=UserRole.USER,
        permissions={**ESTOQUE, **VER, erp_acesso.LAYOUT_LIBERADO: True},
        stock_tags=["pi"],
    )
    marrocos.colunas_grupo = {"pedidos": {"ocultas": ["cliente", "total"], "sem_layout": False}}
    await db.commit()
    livre = acesso_colunas.da_pessoa(marrocos)["pedidos"]
    assert livre["ocultas"] == ["cliente", "total"] and livre["sem_layout"] is False
    assert "cliente" not in livre["padrao"]
    assert livre["padrao"] == [c for c in acesso_colunas.COLUNAS_DO_ESTOQUE if c != "cliente"]
    auth_as(marrocos)
    item = (await client.post(ROTA, json={})).json()["items"][0]
    assert not item["buyer"] and item["total"] is None


async def test_com_pedidos_a_caixinha_desmarcada_trava_mesmo_com_a_chave(
    client, db, erp, pessoa_de, auth_as
):
    # 11/12 (revisão do 4a8c00ad): churchill, israel, londres e marrocos têm a chave por pessoa E
    # o grupo que abre Pedidos. Antes a chave vencia sempre: desmarcar a caixinha tirava só o botão
    # (ficavam as 23 colunas e todas as situações). O cadastro manda nos dois sentidos.
    com_chave = {**ESTOQUE, **VER, erp_acesso.LAYOUT_LIBERADO: True}
    churchill = await pessoa_de(
        role=UserRole.USER, permissions=com_chave, stock_tags=["mala", "pi"]
    )
    # A caixinha marcada (nada gravado): liberado, como antes.
    assert erp_acesso.layout_liberado(churchill)
    assert erp_acesso.situacoes_do_armazem(churchill) is None
    assert acesso_colunas.da_pessoa(churchill)["pedidos"] == {
        "ocultas": [],
        "sem_layout": False,
        "padrao": list(acesso_colunas.COLUNAS_DO_ESTOQUE),
    }
    auth_as(churchill)
    assert numeros(await client.post(ROTA, json={})) == [V2, PI, MALAS]

    # A caixinha desmarcada em todos os grupos dele que abrem a tela: a trava inteira, igual à de
    # quem não tem a chave (as colunas de trabalho, sem Layout, as três situações).
    churchill.colunas_grupo = {"pedidos": {"ocultas": [], "sem_layout": True}}
    await db.commit()
    assert not erp_acesso.layout_liberado(churchill)
    assert erp_acesso.situacoes_do_armazem(churchill) == erp_acesso.SITUACOES_DO_ARMAZEM
    sem_chave = await pessoa_de(
        role=UserRole.USER, permissions={**ESTOQUE, **VER}, stock_tags=["mala", "pi"]
    )
    sem_chave.colunas_grupo = {"pedidos": {"ocultas": [], "sem_layout": True}}
    await db.commit()
    travada = acesso_colunas.da_pessoa(churchill)["pedidos"]
    assert travada == acesso_colunas.da_pessoa(sem_chave)["pedidos"]
    todas = set(acesso_colunas.POR_CHAVE["pedidos"].chaves)
    assert set(travada["ocultas"]) == todas - set(acesso_colunas.COLUNAS_DO_ESTOQUE)
    assert travada["sem_layout"] is True and travada["situacoes"] == [6, 21, 15]
    assert "padrao" not in travada
    me = (await client.get("/api/auth/me")).json()
    assert me["colunas"]["pedidos"] == travada
    r = await client.post(ROTA, json={})
    assert numeros(r) == [PI]
    item = r.json()["items"][0]
    assert item["total"] is None and item["cep"] is None
    assert numeros(await client.post(ROTA, json={"q": "310854"})) == []  # o Atendido, pelo número

    # Marcada de novo: liberado de novo. A chave não foi apagada (a soma dos grupos não mexe nela).
    churchill.colunas_grupo = None
    await db.commit()
    assert erp_acesso.layout_liberado(churchill)
    assert churchill.permissions[erp_acesso.LAYOUT_LIBERADO] is True
    assert numeros(await client.post(ROTA, json={})) == [V2, PI, MALAS]


async def test_a_caixinha_do_grupo_libera_o_layout_do_operador(client, db, erp, pessoa_de, auth_as):
    # 11/12 (Eduardo, o grupo do churchill): "tem que valer ali no cadastro ... se eu cliquei ali eu
    # libero para quem eu quiser". O grupo abre Pedidos e deixa o Layout (o padrão: nada gravado).
    churchill = await pessoa_de(
        role=UserRole.USER, permissions={**ESTOQUE, **VER}, stock_tags=["mala", "pi"]
    )
    assert churchill.colunas_grupo is None and erp_acesso.LAYOUT_LIBERADO not in ESTOQUE | VER
    assert erp_acesso.operador_de_estoque(churchill) and erp_acesso.layout_liberado(churchill)
    assert erp_acesso.situacoes_do_armazem(churchill) is None
    auth_as(churchill)
    me = (await client.get("/api/auth/me")).json()
    assert me["colunas"]["pedidos"] == {
        "ocultas": [],
        "sem_layout": False,
        "padrao": list(acesso_colunas.COLUNAS_DO_ESTOQUE),
    }
    # Como israel, londres e marrocos: todas as situações, dentro da tag, com as colunas de volta.
    r = await client.post(ROTA, json={})
    assert numeros(r) == [V2, PI, MALAS]
    item = next(i for i in r.json()["items"] if i["number"] == PI)
    assert item["buyer"] and item["total"] is not None

    # O grupo fecha colunas e deixa o Layout: liberado, sem as colunas fechadas.
    churchill.colunas_grupo = {"pedidos": {"ocultas": ["cliente", "total"], "sem_layout": False}}
    await db.commit()
    livre = acesso_colunas.da_pessoa(churchill)["pedidos"]
    assert livre["ocultas"] == ["cliente", "total"] and livre["sem_layout"] is False
    assert livre["padrao"] == [c for c in acesso_colunas.COLUNAS_DO_ESTOQUE if c != "cliente"]
    assert "situacoes" not in livre

    # A caixinha desmarcada (todos os grupos que abrem a tela tiram o Layout): a trava do estoque
    # inteira, com as colunas de trabalho e as três situações.
    churchill.colunas_grupo = {"pedidos": {"ocultas": ["cliente"], "sem_layout": True}}
    await db.commit()
    assert not erp_acesso.layout_liberado(churchill)
    assert erp_acesso.situacoes_do_armazem(churchill) == erp_acesso.SITUACOES_DO_ARMAZEM
    travada = acesso_colunas.da_pessoa(churchill)["pedidos"]
    assert travada["sem_layout"] is True and travada["situacoes"] == [6, 21, 15]
    assert "padrao" not in travada and {"cliente", "total"} <= set(travada["ocultas"])
    me = (await client.get("/api/auth/me")).json()
    assert me["colunas"]["pedidos"] == travada
    r = await client.post(ROTA, json={})
    assert numeros(r) == [PI] and not r.json()["items"][0]["buyer"]


async def test_sem_o_pedidos_dos_grupos_a_caixinha_nao_existe_e_a_trava_fica(pessoa_de):
    # O pessoal dos armazéns: o grupo só lhes dá o Controle de Estoque. A tabela Pedidos não entra
    # no grupo (services/acesso_colunas.limpar: só as telas que ele abre), então nada a liberar.
    # Permissão em formato torto (lista, texto, true, 1: só por gravação direta no banco) não é
    # Pedidos e não derruba nada: no 4a8c00ad dava AttributeError no /me e na lista.
    tortas = (["view"], "view", True, 1, [], 0, {}, {"view": 1}, {"edit": True})
    for perms in (
        ESTOQUE,
        {**ESTOQUE, "erp_pedidos": {"view": False, "edit": False, "delete": False}},
        {**ESTOQUE, "erp_pedidos": {"view": "true"}},
        {**ESTOQUE, "erp_pedidos": None},
        *({**ESTOQUE, "erp_pedidos": torta} for torta in tortas),
    ):
        paris = await pessoa_de(role=UserRole.USER, permissions=perms, stock_tags=["pi"])
        assert erp_acesso.operador_de_estoque(paris) and not erp_acesso.layout_liberado(paris)
        assert erp_acesso.situacoes_do_armazem(paris) == erp_acesso.SITUACOES_DO_ARMAZEM
        assert acesso_colunas.da_pessoa(paris)["pedidos"]["sem_layout"] is True, perms
        assert "total" in acesso_colunas.campos_cortados(paris, "pedidos"), perms
    # A chave solta por pessoa continua valendo para quem NÃO tem o Pedidos dos grupos (também
    # com a permissão torta, que não é Pedidos)...
    for perms in (ESTOQUE, *({**ESTOQUE, "erp_pedidos": torta} for torta in tortas)):
        israel = await pessoa_de(
            role=UserRole.USER,
            permissions={**perms, erp_acesso.LAYOUT_LIBERADO: True},
            stock_tags=["pi"],
        )
        assert erp_acesso.layout_liberado(israel), perms
        assert erp_acesso.situacoes_do_armazem(israel) is None
        assert acesso_colunas.da_pessoa(israel)["pedidos"]["sem_layout"] is False, perms
    # ... e quem só consulta pelos grupos (sem o Controle de Estoque) não muda: nunca foi travado.
    marco = await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["pi"])
    assert not erp_acesso.operador_de_estoque(marco) and acesso_colunas.da_pessoa(marco) == {}
    assert erp_acesso.situacoes_do_armazem(marco) is None


async def test_a_soma_dos_grupos_nao_apaga_o_layout_liberado():
    from app.services import acesso_grupos

    atual = {**ESTOQUE, erp_acesso.LAYOUT_LIBERADO: True}
    novo = acesso_grupos.calcular(atual, [{"controle_estoque": {"view": True}}])
    assert novo[erp_acesso.LAYOUT_LIBERADO] is True


# ── As situações do armazém (11/12) ─────────────────────────────────────────────────────────────
# Eduardo: "o pessoal dos armazéns vê só em digitação e em andamento hoje, correto?... preciso que
# eles possam ver a situação também em aberto... Sim, travar nas 3". A tela Pedidos entregava
# todas as situações (cancelado, entregue, a venda não paga que nem entrou no sistema).


async def test_o_armazem_le_so_em_aberto_em_digitacao_e_em_andamento(
    client, erp, pessoa_de, auth_as
):
    assert erp_acesso.SITUACOES_DO_ARMAZEM == (6, 21, 15)
    # 311299 (.pi) Em aberto; 310854 (mala) Atendido; V2 (mala) e V3 ainda sem pedido no sistema.
    armazem = await pessoa_de(role=UserRole.USER, permissions=ESTOQUE, stock_tags=["mala", "pi"])
    assert svc.situacoes_da_pessoa(armazem) == ["6", "21", "15"]
    auth_as(armazem)
    # O /me conta à tela, que abre com as três de uma vez (sem o filtro de fábrica em Em aberto).
    me = (await client.get("/api/auth/me")).json()
    assert me["colunas"]["pedidos"]["situacoes"] == [6, 21, 15]
    assert me["colunas"]["pedidos"]["sem_layout"] is True
    r = await client.post(ROTA, json={})
    assert numeros(r) == [PI] and r.json()["total"] == 1
    # O menu Situação só oferece o que ele lê.
    assert [s["nome"] for s in r.json()["opcoes"]["situacoes"]] == ["Em aberto"]
    # A busca pelo número inteiro não fura a trava (nem o número da loja), e o filtro da tela não
    # alarga: o Atendido e a venda sem pedido no sistema não aparecem.
    for busca in ("310854", MALAS, "V2"):
        r = await client.post(ROTA, json={"q": busca})
        assert numeros(r) == [] and r.json()["total"] == 0 and r.json()["fora_do_filtro"] == 0
    assert numeros(await client.post(ROTA, json={"situacoes": [9, "sem"]})) == []
    # A cerca que o navegador mandar não vale: as situações são sempre as da pessoa.
    for falsa in ({"situacoes": None}, {"situacoes": ["9"]}, {"tags": ["mala"]}, None, {}):
        assert numeros(await client.post(ROTA, json={"cerca": falsa})) == [PI]

    # O pedido entra quando chega a uma das três e sai quando passa delas.
    exemplo.mirror(erp, V2, "311400", "21")  # Em digitação: a etiqueta
    exemplo.mirror(erp, MALAS, "310854", "15")  # Em andamento: saiu
    store_sales_filtros.forget()
    assert numeros(await client.post(ROTA, json={})) == [V2, PI, MALAS]
    for fora in ("12", "83953", "9", "83955"):  # Cancelado, Entregue, Atendido, Aguard. cancel.
        exemplo.mirror(erp, MALAS, "310854", fora)
        store_sales_filtros.forget()
        assert numeros(await client.post(ROTA, json={})) == [V2, PI], fora


async def test_o_gerente_de_etiquetas_tambem_fica_nas_tres_situacoes(
    client, erp, pessoa_de, auth_as
):
    # Todas as tags nos pedidos, sem tag de estoque: antes não tinha cerca nenhuma (lia tudo);
    # agora a cerca dele é só a das situações — todas as tags, dentro das três.
    gerente = await pessoa_de(
        role=UserRole.USER,
        permissions={**ESTOQUE, "controle_estoque_pedidos_todas_tags": True},
        stock_tags=[],
    )
    assert erp_acesso.operador_de_estoque(gerente)
    cerca = await svc.cerca(None, gerente)
    assert cerca["tags"] is None and cerca["equipes"] is None
    assert cerca["situacoes"] == ["6", "21", "15"]
    auth_as(gerente)
    r = await client.post(ROTA, json={})
    assert numeros(r) == [PI] and r.json()["total"] == 1  # só o Em aberto do exemplo
    assert numeros(await client.post(ROTA, json={"q": "310854"})) == []  # o Atendido, pelo número
    exemplo.mirror(erp, MALAS, "310854", "15")
    store_sales_filtros.forget()
    assert numeros(await client.post(ROTA, json={})) == [PI, MALAS]


async def test_as_situacoes_do_armazem_nao_valem_para_quem_nao_e_do_armazem(
    client, erp, pessoa_de, auth_as
):
    # Layout liberado (israel, londres, marrocos): todas as situações, dentro da tag.
    vendas = await pessoa_de(
        role=UserRole.USER,
        permissions={**ESTOQUE, erp_acesso.LAYOUT_LIBERADO: True},
        stock_tags=["mala", "pi"],
    )
    assert erp_acesso.operador_de_estoque(vendas) and svc.situacoes_da_pessoa(vendas) is None
    auth_as(vendas)
    me = (await client.get("/api/auth/me")).json()
    assert "situacoes" not in me["colunas"]["pedidos"]
    assert numeros(await client.post(ROTA, json={})) == [V2, PI, MALAS]
    assert numeros(await client.post(ROTA, json={"situacoes": [6], "q": "310854"})) == [MALAS]

    # Quem só consulta pelos grupos (erp_pedidos, sem o Controle de Estoque): como antes.
    consulta = await pessoa_de(
        role=UserRole.USER,
        permissions={"erp_pedidos": {"view": True, "edit": False, "delete": False}},
        stock_tags=["mala"],
    )
    assert not erp_acesso.operador_de_estoque(consulta)
    assert svc.situacoes_da_pessoa(consulta) is None
    auth_as(consulta)
    me = (await client.get("/api/auth/me")).json()
    assert "situacoes" not in (me["colunas"].get("pedidos") or {})
    assert numeros(await client.post(ROTA, json={})) == [V2, MALAS]

    # O administrador: sem cerca nenhuma.
    admin = await pessoa_de(role=UserRole.ADMIN, permissions=ESTOQUE, stock_tags=["pi"])
    assert svc.situacoes_da_pessoa(admin) is None and await svc.cerca(None, admin) is None


async def test_o_armazem_com_dia_do_envio_continua_nas_tres_situacoes(
    client, erp, db, pessoa_de, auth_as
):
    """11/12/2026, Data > "Dia do envio" (o dia que o Controle de Estoque › Pedidos usava): o
    período só estreita o que o armazém já lê. A trava nas três situações continua: o pedido
    enviado no dia que já passou delas (Atendido, Entregue) não aparece, nem pela busca."""

    def carimbado(bling_id, numero, codigos, situacao, dia):
        linhas = _pedido(bling_id, numero, codigos, situacao)
        for linha in linhas:
            linha.em_andamento_data = dia
        return linhas

    def envio(de, ate, **mais):
        return {"data_por": "envio", "data_de": de, "data_ate": ate, **mais}

    d9, d10 = date(2026, 12, 9), date(2026, 12, 10)
    db.add_all(
        [
            *carimbado(71, "311299", ["dg090.pi", "a001.pi"], "6", d10),
            *carimbado(72, "310854", ["b115.16.20.24", "b112.16.20.24"], "9", d10),
            *carimbado(73, "311400", ["b007.20"], "21", d9),
        ]
    )
    await db.commit()
    exemplo.mirror(erp, V2, "311400", "21")  # Em digitação: a etiqueta de 09/12
    store_sales_filtros.forget()
    armazem = await pessoa_de(role=UserRole.USER, permissions=ESTOQUE, stock_tags=["mala", "pi"])
    assert svc.situacoes_da_pessoa(armazem) == ["6", "21", "15"]
    auth_as(armazem)
    assert numeros(await client.post(ROTA, json={})) == [V2, PI]
    # 10/12: o Em aberto dele com o dia do envio; o 310854, Atendido e enviado no mesmo dia, não.
    r = await client.post(ROTA, json=envio("2026-12-10", "2026-12-10"))
    assert numeros(r) == [PI] and r.json()["total"] == 1
    for mais in ({"q": "310854"}, {"q": MALAS}, {"situacoes": [9]}, {"situacoes": [9, 6, 15]}):
        r = await client.post(ROTA, json=envio("2026-12-10", "2026-12-10", **mais))
        assert [n for n in numeros(r) if n != PI] == [], mais
        assert r.json()["fora_do_filtro"] == 0, mais
    # 09/12: a etiqueta do dia (Em digitação). 09 a 10: os dois. Outro período: nenhum.
    assert numeros(await client.post(ROTA, json=envio("2026-12-09", "2026-12-09"))) == [V2]
    assert numeros(await client.post(ROTA, json=envio("2026-12-09", "2026-12-10"))) == [V2, PI]
    assert numeros(await client.post(ROTA, json=envio("2026-12-09", None))) == [V2, PI]
    assert numeros(await client.post(ROTA, json=envio("2026-12-01", "2026-12-08"))) == []
    # O pedido dele fora do período é achado pelo número inteiro, com o aviso de sempre.
    r = await client.post(ROTA, json=envio("2026-12-09", "2026-12-09", q="311299"))
    assert numeros(r) == [PI] and r.json()["fora_do_filtro"] == 1
    # O 310854 sai (Em andamento): entra no dia dele; "Em andamento + dia 10/12" é só ele.
    exemplo.mirror(erp, MALAS, "310854", "15")
    store_sales_filtros.forget()
    assert numeros(await client.post(ROTA, json=envio("2026-12-10", "2026-12-10"))) == [PI, MALAS]
    r = await client.post(ROTA, json=envio("2026-12-10", "2026-12-10", situacoes=[15]))
    assert numeros(r) == [MALAS] and r.json()["total"] == 1
    # Entregue: some de novo, com o mesmo dia do envio (a trava é a das situações).
    exemplo.mirror(erp, MALAS, "310854", "83953")
    store_sales_filtros.forget()
    assert numeros(await client.post(ROTA, json=envio("2026-12-10", "2026-12-10"))) == [PI]
    # Nada do que o navegador mandar alarga: nem `enviados`, nem `cerca`.
    for falso in (
        {"enviados": ["310854"]},
        {"cerca": {"situacoes": ["83953"]}},
        {"cerca": None, "enviados": ["310854", "311400"]},
    ):
        r = await client.post(ROTA, json=envio("2026-12-10", "2026-12-10", **falso))
        assert numeros(r) == [PI], falso


# ── A tela antiga aberta no navegador (11/12) ───────────────────────────────────────────────────
# Eduardo: "para ele está aparecendo Controle de Estoque, era para estar aparecendo Pedidos". A
# página aberta desde antes da publicação não recarrega sozinha; as três listas que só ela pede
# passam a responder o aviso para quem já trabalha na tela Pedidos.

LISTAS_DA_TELA_ANTIGA = ("/api/estoque/pedidos", "/api/estoque/produtos", "/api/estoque/envios")


async def test_a_tela_antiga_avisa_o_operador_para_recarregar(client, erp, pessoa_de, auth_as):
    from app.routers import estoque

    azeroth = await pessoa_de(role=UserRole.USER, permissions=ESTOQUE, stock_tags=["ra"])
    assert erp_acesso.operador_de_estoque(azeroth)
    auth_as(azeroth)
    for rota in LISTAS_DA_TELA_ANTIGA:
        r = await client.get(rota)
        assert r.status_code == 409, rota
        detalhe = r.json()["detail"]
        # A tela antiga mostra o `code` em vermelho (errorText = e.data.detail.code).
        assert detalhe["code"] == estoque.TELA_MUDOU and "F5" in detalhe["code"], rota
        assert detalhe["recarregar"] is True
    # A tela Pedidos continua funcionando para ele (a lista dela e a etiqueta não passam por aqui).
    assert (await client.post(ROTA, json={})).status_code == 200
    # A tela antiga pede as listas com os filtros dela (o dia, a tag): o aviso vem antes de tudo.
    com_filtros = "?data_inicio=2026-12-11&data_fim=2026-12-11&tag=ra"
    for rota in LISTAS_DA_TELA_ANTIGA:
        assert (await client.get(rota + com_filtros)).status_code == 409, rota
    # O gerente de etiquetas (todas as tags nos pedidos, sem tag de estoque: na tela antiga ele só
    # tinha a aba Pedidos) também já trabalha na tela Pedidos.
    gerente = await pessoa_de(
        role=UserRole.USER,
        permissions={**ESTOQUE, "controle_estoque_pedidos_todas_tags": True},
        stock_tags=[],
    )
    assert erp_acesso.operador_de_estoque(gerente)
    auth_as(gerente)
    for rota in LISTAS_DA_TELA_ANTIGA:
        r = await client.get(rota)
        assert r.status_code == 409 and r.json()["detail"]["code"] == estoque.TELA_MUDOU, rota


async def test_a_tela_antiga_continua_para_o_administrador_e_para_quem_nao_migrou(
    client, erp, pessoa_de, auth_as
):
    admin = await pessoa_de(role=UserRole.ADMIN, permissions=ESTOQUE, stock_tags=[])
    auth_as(admin)
    for rota in LISTAS_DA_TELA_ANTIGA:
        assert (await client.get(rota)).status_code == 200, rota
    # Sem tag de estoque a pessoa não foi para a tela Pedidos: segue como era (403 da cerca de
    # tags).
    jinshi = await pessoa_de(role=UserRole.USER, permissions=ESTOQUE, stock_tags=[])
    assert not erp_acesso.operador_de_estoque(jinshi)
    auth_as(jinshi)
    r = await client.get("/api/estoque/pedidos")
    assert r.status_code == 403 and r.json()["detail"]["code"] == "no_stock_tag"


async def test_chamado_pelo_numero_do_marketplace_m835(client, db, harry, make_user, auth_as):
    """M-835 (13/12/2026): o chamado da devolução por peça é pelo nº do marketplace. A consulta
    manda também o pedido só com esse número; com cerca, ele só entra se o espelho do pedido
    provar que está nela (o pedido sem espelho fica de fora)."""
    for bling_id, numero, loja, codigo in (
        (21, "313601", "2612041AAA", "dg090.pi"),
        (22, "313602", "2612041BBB", "dg091.sp"),
    ):
        db.add(
            BlingOrder(
                bling_id=bling_id,
                numero=numero,
                numeroloja=loja,
                item_codigo=codigo,
                item_index=0,
                situacao="21",
            )
        )
    for loja in ("2612041AAA", "2612041BBB", "2612041ZZZ"):
        db.add(
            Chamado(
                pedido_marketplace=loja,
                plataforma="shopee",
                conta="atlas",
                origem="devolucao",
                canal="manual",
                data=datetime(2026, 12, 13, tzinfo=UTC).date(),
            )
        )
    await db.commit()
    corpo = {
        "pedidos": [
            {"numero": None, "marketplace": "2612041AAA"},
            {"marketplace": "2612041BBB"},
            {"numero": "", "marketplace": "2612041ZZZ"},
        ]
    }
    # O administrador vê os três, inclusive o pedido sem espelho.
    r = await client.post("/api/pedidos-venda/chamados", json=corpo)
    assert r.status_code == 200, r.text
    assert set(r.json()["pedidos"]) == {"2612041AAA", "2612041BBB", "2612041ZZZ"}
    assert r.json()["pedidos"]["2612041AAA"]["estado"] == "aberto"
    # Quem tem a cerca .pi (com o Chamado liberado pelo grupo): só o que o espelho prova.
    paris = await make_user(role=UserRole.USER, permissions={**ESTOQUE, **VER})
    paris.stock_tags = ["pi"]
    paris.colunas_grupo = {"pedidos": {"ocultas": ["status", "envio"], "sem_layout": False}}
    await db.commit()
    auth_as(paris)
    r = await client.post("/api/pedidos-venda/chamados", json=corpo)
    assert r.status_code == 200, r.text
    assert set(r.json()["pedidos"]) == {"2612041AAA"}
    # O pedido em dobro (o nº da loja do 313601 num chamado de OUTRO pedido do sistema) segue
    # fora mesmo para o administrador com um pedido só do marketplace na página.
    db.add(
        Chamado(
            pedido_marketplace="2612041CCC",
            pedido_bling="999001",
            plataforma="shopee",
            origem="devolucao",
            canal="manual",
        )
    )
    db.add(
        BlingOrder(
            bling_id=23,
            numero="313603",
            numeroloja="2612041CCC",
            item_codigo="dg092.pi",
            item_index=0,
            situacao="21",
        )
    )
    await db.commit()
    auth_as(harry)
    r = await client.post(
        "/api/pedidos-venda/chamados",
        json={"pedidos": [{"numero": "313603", "marketplace": "2612041CCC"}, *corpo["pedidos"]]},
    )
    assert r.status_code == 200, r.text
    assert set(r.json()["pedidos"]) == {"2612041AAA", "2612041BBB", "2612041ZZZ"}
    auth_as(paris)
    # Lixo no número do marketplace não passa.
    r = await client.post(
        "/api/pedidos-venda/chamados", json={"pedidos": [{"marketplace": "'; drop"}]}
    )
    assert r.status_code == 200 and r.json() == {"pedidos": {}}


# ── 16/12/2026: Localização e Monitorar também nos grupos (Eduardo: "precisa ter todos") ──────


async def _casos_de_problemas(client, db):
    db.add_all([*_pedido(1, "313501", ["dg090.pi"]), *_pedido(2, "313502", ["dg091.sp"])])
    await db.commit()
    for numero, onde in (("313501", "RECIFE/PE — em trânsito"), ("313502", "SP — saiu")):
        r = await client.post(
            "/api/logistica",
            json={
                "data": "2026-12-09",
                "pedido_bling": numero,
                "pedido_marketplace": f"MK{numero}",
                "plataforma": "Shopee",
                "conta": "kfa",
                "status_bling": "Problemas",
                "localizacao": onde,
            },
        )
        assert r.status_code == 201, r.text


def test_localizacao_monitorar_e_nota_estao_no_registro_dos_grupos():
    colunas = {c.chave: c.rotulo for c in acesso_colunas.POR_CHAVE["pedidos"].colunas}
    assert colunas["localizacao"] == "Localização"
    assert colunas["logistica"] == "Monitorar"
    assert colunas["nota"] == "Nota"
    ordem = list(colunas)
    assert ordem.index("status") < ordem.index("localizacao") < ordem.index("previsao_entrega")
    assert ordem.index("previsao_entrega") < ordem.index("logistica") < ordem.index("envio")
    assert ordem.index("impressao") < ordem.index("nota") < ordem.index("video_devolucao")
    # As colunas de trabalho do estoque (a trava) não mudam.
    assert not {"localizacao", "logistica", "nota"} & set(acesso_colunas.COLUNAS_DO_ESTOQUE)


async def test_o_monitorar_vai_a_quem_consulta_so_com_os_pedidos_da_cerca(
    client, db, harry, make_user, auth_as
):
    await _casos_de_problemas(client, db)
    todos = (await client.get("/api/pedidos-venda/logistica/urgentes")).json()
    assert {g["chave"]: g["numeros"] for g in todos["grupos"]}["problemas"] == ["313501", "313502"]

    marco = await make_user(role=UserRole.USER, permissions=VER)
    marco.stock_tags = ["pi"]
    await db.commit()
    assert erp_acesso.ve_pedidos(marco) and not erp_acesso.liberado(marco)
    auth_as(marco)
    r = await client.get("/api/pedidos-venda/logistica/urgentes", params={"status": 1})
    assert r.status_code == 200, r.text
    corpo = r.json()
    # Os grupos e só a cerca dele, sem o Flex e o Status de todos (o Status de quem consulta é posto
    # na rota da lista). 17/12/2026: e o Envio da barra (test_o_envio_vai_a_quem_consulta_…).
    assert set(corpo) == {"grupos", "envio", "lido_em"}
    problemas = {g["chave"]: g for g in corpo["grupos"]}["problemas"]
    assert problemas["numeros"] == ["313501"] and problemas["pedidos"] == 1
    assert [g["chave"] for g in corpo["grupos"]] == [g["chave"] for g in todos["grupos"]]
    assert all(set(g["numeros"]) <= {"313501"} for g in corpo["grupos"])

    # 16/12/2026: o grupo que desliga opções do Filtrar do Monitorar: elas não vêm (nem os pedidos).
    marco.colunas_grupo = {
        "pedidos": {"ocultas": ["logistica:problemas", "logistica:sem_regra"], "sem_layout": False}
    }
    await db.commit()
    corpo = (await client.get("/api/pedidos-venda/logistica/urgentes")).json()
    assert [g["chave"] for g in corpo["grupos"]] == [
        g["chave"] for g in todos["grupos"] if g["chave"] not in ("problemas", "sem_regra")
    ]
    # As que ficam seguem com os pedidos da cerca dele (sem chamado: o 313501 continua ali).
    por = {g["chave"]: g["numeros"] for g in corpo["grupos"]}
    assert por["problemas_sem_chamado"] == ["313501"]

    # O grupo que fecha o Monitorar: nenhum grupo (o Envio, com a coluna dele aberta, continua).
    marco.colunas_grupo = {"pedidos": {"ocultas": ["logistica"], "sem_layout": False}}
    await db.commit()
    fechado = (await client.get("/api/pedidos-venda/logistica/urgentes")).json()
    assert fechado["grupos"] == [] and "envio" in fechado

    # Sem o Pedidos (nem inteiro nem dos grupos): continua 403.
    auth_as(await make_user(role=UserRole.USER, permissions=ESTOQUE))
    r = await client.get("/api/pedidos-venda/logistica/urgentes")
    assert r.status_code == 403 and r.json()["detail"] == {"code": "erp_sem_acesso"}


async def test_o_envio_vai_a_quem_consulta_so_com_os_pedidos_da_cerca_e_das_situacoes(
    client, db, harry, make_user, auth_as, monkeypatch
):
    """17/12/2026 (Eduardo, com o churchill de todas as colunas marcadas: "isso tem que se basear
    na configuração de grupo / porque eu marquei todos e mesmo assim nao apareceu", "se marcar
    que e para ver e para ver", "não pode ter uma trava"): o filtro Envio da barra também para
    quem só consulta, com a coluna Envio aberta no grupo. Cada modo só com os pedidos que a lista
    dela pode mostrar (a cerca e as situações); o Flex só para quem vê o Flex, e para quem não vê
    os pedidos Flex nem vão em `fora`."""
    await _casos_de_problemas(client, db)  # 313501 é .pi (na cerca); 313502 é .sp (fora)
    envio = "/api/pedidos-venda/logistica/urgentes"

    async def modos(tipo, flex):
        await db.execute(update(Logistica).values(envio_tipo=tipo, envio_flex=flex))
        await db.commit()
        pedido_logistica.esquecer_urgentes()

    def opcoes(corpo):
        return {o["chave"]: o.get("numeros") for o in corpo["envio"]["opcoes"]}

    await modos("90006 · Correios", False)
    todos = (await client.get(envio)).json()
    assert opcoes(todos)["correios"] == ["313501", "313502"]

    marco = await make_user(role=UserRole.USER, permissions=VER)
    marco.stock_tags = ["pi"]
    await db.commit()
    auth_as(marco)
    corpo = (await client.get(envio)).json()
    assert set(corpo) == {"grupos", "envio", "lido_em"}
    assert opcoes(corpo) == {"agencia": None, "proprio": [], "correios": ["313501"]}
    assert corpo["envio"]["fora"] == []

    # Os dois pela plataforma Flex: só quem vê o Flex tem a opção, e só com o pedido da cerca.
    await modos("90022 · Entrega Direta", True)
    monkeypatch.setattr(flex_config, "pode_ver", lambda _user: True)
    corpo = (await client.get(envio)).json()
    assert opcoes(corpo)["flex"] == ["313501"] and corpo["envio"]["fora"] == []
    monkeypatch.setattr(flex_config, "pode_ver", lambda _user: False)
    corpo = (await client.get(envio)).json()
    assert "flex" not in opcoes(corpo) and "flex" not in corpo
    # Nem em `fora`: diria quais pedidos dela são Flex (a célula não diz).
    assert corpo["envio"]["fora"] == [] and "313501" not in str(corpo["envio"])

    # A coluna Envio fechada no grupo: sem a chave, e o Monitorar segue; o Monitorar fechado: sem
    # grupos, e o Envio segue.
    marco.colunas_grupo = {"pedidos": {"ocultas": ["envio"], "sem_layout": False}}
    await db.commit()
    corpo = (await client.get(envio)).json()
    assert "envio" not in corpo and {g["chave"]: g["numeros"] for g in corpo["grupos"]}[
        "problemas"
    ] == ["313501"]
    marco.colunas_grupo = {"pedidos": {"ocultas": ["logistica"], "sem_layout": False}}
    await db.commit()
    corpo = (await client.get(envio)).json()
    assert corpo["grupos"] == [] and corpo["envio"]["opcoes"]

    # O operador de armazém travado (Em aberto, Em digitação e Em andamento): só o pedido que a
    # LISTA dele mostra, com a situação do espelho do ERP (17/12/2026, revisão):
    # test_revisao_2_o_armazem_segue_a_situacao_da_lista_do_erp.


# ── 17/12/2026 (revisão): o Monitorar e o Envio de quem consulta ─────────────────────────────────
URGENTES = "/api/pedidos-venda/logistica/urgentes"


def _correios(corpo):
    return {o["chave"]: o.get("numeros") for o in corpo["envio"]["opcoes"]}.get("correios")


async def test_revisao_o_caso_so_com_o_numero_da_plataforma_vale_pelo_pedido_da_cerca(
    client, db, harry, make_user, auth_as
):
    """O caso da Logística sem o número do sistema entra nos urgentes pelo da plataforma (o
    administrador o recebe; a lista do ERP acha a venda pelos dois). Para quem consulta, ele vale
    pelo pedido com esse nº da plataforma (o espelho, `numeroloja`), sem alargar a cerca: só com
    pedido dela e nenhum de fora (o pedido em dobro com um de outra tag fica fora, e o sem
    espelho também). Um pedido do espelho fora das situações do armazém (o 313606, cancelado)
    não tira o nº da plataforma de quem não é do armazém."""

    def pedido(bling_id, numero, codigo, da_plataforma, situacao="21"):
        return BlingOrder(
            bling_id=bling_id,
            numero=numero,
            numeroloja=da_plataforma,
            item_codigo=codigo,
            item_index=0,
            situacao=situacao,
        )

    db.add_all(
        [
            pedido(71, "313601", "dg090.pi", "MK-DENTRO"),
            pedido(72, "313602", "dg091.sp", "MK-FORA"),
            pedido(73, "313603", "dg090.pi", "MK-DOBRO"),
            pedido(74, "313604", "dg091.sp", "MK-DOBRO"),
            pedido(75, "313605", "dg090.pi", "MK-JUNTO"),
            pedido(76, "313606", "dg090.pi", "MK-JUNTO", situacao="12"),
        ]
    )
    todos = ["MK-DENTRO", "MK-DOBRO", "MK-FORA", "MK-JUNTO", "MK-SEM-ESPELHO"]
    for mk in todos:
        db.add(
            Logistica(
                pedido_marketplace=mk,
                plataforma="Shopee",
                conta="kfa",
                status_bling="Problemas",
                envio_tipo="90006 · Correios",
                envio_flex=False,
            )
        )
    await db.commit()
    corpo = (await client.get(URGENTES)).json()
    assert _correios(corpo) == todos and "so_marketplace" not in corpo
    assert {g["chave"]: g["numeros"] for g in corpo["grupos"]}["problemas"] == todos

    marco = await make_user(role=UserRole.USER, permissions=VER)
    marco.stock_tags = ["pi"]
    await db.commit()
    auth_as(marco)
    corpo = (await client.get(URGENTES)).json()
    assert set(corpo) == {"grupos", "envio", "lido_em"}
    assert _correios(corpo) == ["MK-DENTRO", "MK-JUNTO"]
    assert {g["chave"]: g["numeros"] for g in corpo["grupos"]}["problemas"] == [
        "MK-DENTRO",
        "MK-JUNTO",
    ]

    # O armazém (as situações) segue a lista dele no ERP, também pelo nº da plataforma:
    # test_revisao_2_o_armazem_segue_a_situacao_da_lista_do_erp (o V2).


async def test_revisao_2_a_cerca_dos_urgentes_e_do_status_e_lida_na_hora(
    db, make_user, monkeypatch
):
    """17/12/2026 (revisão, 2ª rodada): a cerca de quem consulta é lida na HORA, a cada leitura. O
    pedido que SAI da cerca (o produto trocado por um de outra tag, ou a loja de outra equipe) some
    do Monitorar, do Envio e do Status já na leitura seguinte, com a MESMA conta guardada (o memo
    de um minuto da 1ª rodada o deixava ir ao navegador, com o número e a contagem, até a conta
    virar); o que entra aparece também na hora. Cada leitura passa a história pela cerca numa
    consulta só por lote (routers/estoque._pedidos_na_cerca lê os números com `= ANY`)."""
    from app.routers import estoque

    historia = [str(400000 + i) for i in range(3000)]
    db.add_all(
        [
            BlingOrder(
                bling_id=80000 + i,
                numero=n,
                item_codigo="dg090.pi",
                item_index=0,
                situacao="9",
                loja="L1",
            )
            for i, n in enumerate(historia)
        ]
    )
    db.add(
        BlingOrder(
            bling_id=79999,
            numero="313701",
            item_codigo="dg090.pi",
            item_index=0,
            situacao="6",
            loja="L1",
        )
    )
    await db.commit()
    problemas = {"chave": "problemas", "nome": "Problemas", "dica": "", "grave": False}
    dados = {
        "grupos": [{**problemas, "pedidos": 1, "numeros": ["313701"]}],
        "envio_modos": {"correios": [*historia, "313701"]},
        "status": {"Entregue": historia, "A caminho": ["313701"]},
        "lido_em": "2026-12-17T10:00:00+00:00",
    }

    async def guardada(_session):
        return dados

    monkeypatch.setattr(pedido_logistica, "urgentes_guardados", guardada)
    cercados: list[int] = []
    de_verdade = estoque._pedidos_na_cerca

    async def espia(session, pedidos, tags, *, lojas=None):
        cercados.append(len(pedidos))
        return await de_verdade(session, pedidos, tags, lojas=lojas)

    monkeypatch.setattr(estoque, "_pedidos_na_cerca", espia)
    marco = await make_user(role=UserRole.USER, permissions=VER)
    marco.stock_tags = ["pi"]
    await db.commit()

    leituras: list[list[int]] = []

    async def le():
        cercados.clear()
        saida = await pedido_logistica._para_a_consulta(db, marco, dados)
        status = await svc._status_dos_casos(db, marco)
        leituras.append(list(cercados))
        grupos = {g["chave"]: g for g in saida["grupos"]}
        return grupos["problemas"], _correios(saida), status

    async def troca(**valores):
        await db.execute(update(BlingOrder).where(BlingOrder.numero == "313701").values(**valores))
        await db.commit()

    grupo, correios, status = await le()
    assert grupo["numeros"] == ["313701"] and grupo["pedidos"] == 1
    assert correios == [*historia, "313701"] and status == dados["status"]

    # O produto trocado por um de outra tag: fora já na leitura seguinte, com a mesma conta.
    await troca(item_codigo="dg090.cd")
    grupo, correios, status = await le()
    assert grupo["numeros"] == [] and grupo["pedidos"] == 0
    assert "313701" not in correios and len(correios) == 3000
    assert status == {"Entregue": historia}
    # De volta à tag dela: dentro na hora.
    await troca(item_codigo="dg090.pi")
    grupo, correios, status = await le()
    assert grupo["numeros"] == ["313701"] and "313701" in correios and "A caminho" in status

    # A equipe: só as lojas dela (L1). O pedido que passa a outra loja sai na hora, e volta.
    async def lojas_do_marco(_session, _user):
        return {"L1"}

    monkeypatch.setattr(estoque, "_lojas_da_equipe", lojas_do_marco)
    grupo, correios, _ = await le()
    assert grupo["numeros"] == ["313701"]
    await troca(loja="L2")
    grupo, correios, status = await le()
    assert grupo["numeros"] == [] and "313701" not in correios and "A caminho" not in status
    await troca(loja="L1")
    grupo, _, _ = await le()
    assert grupo["numeros"] == ["313701"]
    # Cada leitura: os urgentes e o Status passam a história pela cerca, uma consulta cada.
    assert leituras == [[3001, 3001]] * 6


async def test_revisao_2_o_armazem_segue_a_situacao_da_lista_do_erp(
    client, db, erp, pessoa_de, auth_as, para_o_erp, monkeypatch
):
    """17/12/2026 (revisão, 2ª rodada): a situação do armazém é a da LISTA dele (o espelho do
    ERP), não a de `bling_orders.situacao` do DaVinci, que pode divergir por um tempo. O 311299
    (.pi) está Em aberto no ERP e Atendido no DaVinci: a lista do paris o mostra, e o Envio e o
    Status dele também (o filtro bate com a célula). O 310854 (mala) está Atendido no ERP e Em
    digitação no DaVinci: a lista não o mostra, e o número dele não vai ao navegador. O caso só
    com o nº da plataforma (V2) vale pela venda da lista e pelo pedido do espelho na cerca. O ERP
    fora do ar: 503, nunca os números sem a cerca; quem não é do armazém não depende do ERP."""
    exemplo.mirror(erp, V2, "311400", "21")
    store_sales_filtros.forget()
    enviado = {"order_status": "SHIPPED"}
    texto = logistica_rules.assinatura_para("Shopee", enviado)
    assert texto

    def pedido(bling_id, numero, codigo, da_plataforma, situacao):
        return BlingOrder(
            bling_id=bling_id,
            numero=numero,
            numeroloja=da_plataforma,
            item_codigo=codigo,
            item_index=0,
            situacao=situacao,
        )

    def caso(numero, da_plataforma):
        return Logistica(
            pedido_bling=numero,
            pedido_marketplace=da_plataforma,
            plataforma="Shopee",
            conta="kfa",
            status_bling="Problemas",
            envio_tipo="90006 · Correios",
            envio_flex=False,
            meli_status=enviado,
        )

    db.add_all(
        [
            pedido(81, "311299", "dg090.pi", PI, "9"),
            pedido(82, "310854", "b112.16.20.24", MALAS, "21"),
            pedido(83, "311400", "b007.20", V2, "9"),
            caso("311299", PI),
            caso("310854", MALAS),
            caso(None, V2),
        ]
    )
    await db.commit()
    pedido_logistica.esquecer_urgentes()

    paris = await pessoa_de(role=UserRole.USER, permissions=ESTOQUE, stock_tags=["pi", "mala"])
    assert erp_acesso.situacoes_do_armazem(paris) == erp_acesso.SITUACOES_DO_ARMAZEM
    auth_as(paris)
    assert numeros(await client.post(ROTA, json={})) == [V2, PI]
    r = await client.get(URGENTES)
    assert r.status_code == 200, r.text
    assert r.json()["grupos"] == []  # a trava fecha o Monitorar
    assert _correios(r.json()) == ["311299", V2]
    perguntas = [c for c in para_o_erp if "numeros_da_cerca" in c]
    assert perguntas and perguntas[-1]["cerca"]["situacoes"] == ["6", "21", "15"]

    # O Status: o caso do 311299 vai ao ERP (a célula dele o mostra) e conta; o do 310854 também
    # vai (está na cerca da célula), mas o ERP só aplica o caso aos pedidos da lista dele.
    r = await client.post(ROTA, json={"status_plataforma": {"casos": {}, "fora": []}})
    assert numeros(r) == [V2, PI]
    assert para_o_erp[-1]["status_plataforma"]["casos"] == {texto: ["310854", "311299"]}
    assert r.json()["contagens"]["status"][texto] == 1
    celula = await client.post("/api/pedidos-venda/logistica", json={"numeros": ["311299"]})
    assert celula.json()["pedidos"]["311299"]["status"] == texto
    r = await client.post(ROTA, json={"status_plataforma": {"casos": {}, "fora": [texto]}})
    assert numeros(r) == [V2], "desmarcar o texto da célula tira a linha"

    # Os espelhos se invertem: o 311299 sai da lista (Atendido no ERP), ainda que o DaVinci o
    # diga Em aberto; o número dele deixa de ir ao navegador.
    exemplo.mirror(erp, PI, "311299", "9")
    store_sales_filtros.forget()
    await db.execute(update(BlingOrder).where(BlingOrder.numero == "311299").values(situacao="6"))
    await db.commit()
    assert numeros(await client.post(ROTA, json={})) == [V2]
    assert _correios((await client.get(URGENTES)).json()) == [V2]

    # O ERP fora do ar: o armazém não recebe os números (503, como a lista); quem não é do
    # armazém não pergunta ao ERP (a cerca dele é a da célula, no DaVinci).
    def fora(_request):
        raise httpx.ConnectError("sem rede")

    monkeypatch.setattr(svc, "_TRANSPORTE_ERP", httpx.MockTransport(fora))
    r = await client.get(URGENTES)
    assert r.status_code == 503 and r.json()["detail"]["code"] == "pedidos_indisponiveis"
    marco = await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["pi", "mala"])
    auth_as(marco)
    r = await client.get(URGENTES)
    assert r.status_code == 200, r.text
    assert _correios(r.json()) == ["310854", "311299", V2]


async def test_a_localizacao_vem_com_o_status_fechado_e_some_fechada(
    client, db, harry, make_user, auth_as
):
    await _casos_de_problemas(client, db)
    paris = await make_user(role=UserRole.USER, permissions={**ESTOQUE, **VER})
    paris.stock_tags = ["pi"]
    paris.colunas_grupo = {"pedidos": {"ocultas": ["status"], "sem_layout": False}}
    await db.commit()
    auth_as(paris)
    corpo = {"numeros": ["313501", "313502"]}
    r = await client.post("/api/pedidos-venda/logistica", json=corpo)
    assert r.status_code == 200, r.text
    assert r.json()["pedidos"] == {"313501": {"localizacao": "RECIFE/PE — em trânsito"}}

    paris.colunas_grupo = {"pedidos": {"ocultas": ["localizacao"], "sem_layout": False}}
    await db.commit()
    so_status = (await client.post("/api/pedidos-venda/logistica", json=corpo)).json()["pedidos"]
    assert set(so_status) == {"313501"} and set(so_status["313501"]) == {"status"}

    paris.colunas_grupo = {"pedidos": {"ocultas": ["status", "localizacao"], "sem_layout": False}}
    await db.commit()
    assert (await client.post("/api/pedidos-venda/logistica", json=corpo)).json()["pedidos"] == {}


def test_as_opcoes_do_monitorar_sao_os_grupos_da_logistica_e_valem_como_colunas():
    """16/12/2026 (Eduardo: "no Monitorar tem filtros hoje, você esqueceu de colocar para mim poder
    marcar"): as opções do Filtrar do Monitorar no registro, iguais aos grupos da rota, gravadas
    nas `ocultas` como "logistica:<grupo>" e somadas entre os grupos como as colunas."""
    t = acesso_colunas.POR_CHAVE["pedidos"]
    monitorar = {c.chave: c for c in t.colunas}["logistica"]
    assert list(monitorar.opcoes) == [(g[0], g[1]) for g in pedido_logistica.GRUPOS]
    assert monitorar.chaves_das_opcoes[0] == "logistica:problemas_sem_chamado"
    # Na ordem da tabela: as opções logo depois do Monitorar.
    i = t.todas.index("logistica")
    assert t.todas[i + 1 : i + 7] == monitorar.chaves_das_opcoes
    assert len(t.chaves) == 30 and len(t.todas) == 36
    na_tela = {
        c["chave"]: c
        for c in {x["chave"]: x for x in acesso_colunas.para_a_tela()}["pedidos"]["colunas"]
    }
    assert [o["rotulo"] for o in na_tela["logistica"]["opcoes"]] == [n for _, n in monitorar.opcoes]
    assert "opcoes" not in na_tela["status"]
    # Gravar: a opção conhecida fica, a desconhecida é recusada.
    abre = {"erp_pedidos": {"view": True}}
    assert acesso_colunas.limpar(
        {"pedidos": {"ocultas": ["logistica:sem_regra", "cep", "logistica:xyz"]}}, abre
    ) == {"pedidos": {"ocultas": ["cep", "logistica:sem_regra"], "sem_layout": False}}
    assert acesso_colunas.desconhecidas({"pedidos": {"ocultas": ["logistica:xyz"]}}) == [
        "pedidos.logistica:xyz"
    ]
    # Vale o mais aberto: a opção só some se todos os grupos que abrem Pedidos a desligam.
    um = {"pedidos": {"ocultas": ["logistica:sem_regra", "logistica:problemas"]}}
    outro = {"pedidos": {"ocultas": ["logistica:sem_regra"]}}
    assert acesso_colunas.resultado([(abre, um), (abre, outro)]) == {
        "pedidos": {"ocultas": ["logistica:sem_regra"], "sem_layout": False}
    }
