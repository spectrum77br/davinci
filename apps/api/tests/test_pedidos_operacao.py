"""Pedidos do estoque: autorização aplicada a cada item antes de consultar seu saldo."""

from datetime import UTC, date, datetime
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from app.models import BlingOrder, DevolucaoRastreio, StockCheck, StoreInfo, UserRole
from app.routers import pedidos_operacao
from app.services import pedidos_estoque_catalogo
from app.services.estoque_movimentacao import ErpForaError

# As listas do Controle de Estoque pedidas como o operador: ver conftest.tela_antiga_aberta.
pytestmark = pytest.mark.usefixtures("tela_antiga_aberta")

URL = "/api/estoque/pedidos/operacao"
PERIODO = {"data_inicio": "2026-11-18", "data_fim": "2026-11-18"}
PERMISSAO = {"controle_estoque": {"view": True}}
DIA = date(2026, 11, 18)


@pytest.fixture
async def equipe(db, make_user, auth_as):
    pessoa = await make_user(permissions=PERMISSAO)
    pessoa.stock_tags = ["pi"]
    pessoa.sales_teams = [101]
    db.add_all(
        [
            StoreInfo(
                user_id=pessoa.id,
                platform="ml",
                account_name=nome,
                bling_store_id=loja,
                sales_team=numero,
            )
            for nome, loja, numero in (("loja-a", "981", 101), ("loja-b", "982", 102))
        ]
    )
    for numero, loja, indice, sku in [
        ("961001", "981", 0, "item.pi"),
        ("961001", "981", 1, "segredo.ci"),
        ("961002", "982", 0, "secreto.pi"),
        ("961003", "981", 0, "historico.pi"),
        ("961004", "981", 0, "kit.pi+brinde.ci"),
        ("961005", "981", 0, "fora.ci+brinde.pi"),
    ]:
        db.add(
            BlingOrder(
                bling_id=int(numero),
                numero=numero,
                numeroloja="MK" + numero,
                loja=loja,
                item_index=indice,
                item_codigo=sku,
                item_descricao="Vendido " + sku,
                item_quantidade=1,
                situacao="83953",
                em_andamento_data=DIA,
                data=datetime(2026, 11, 18, 12, tzinfo=UTC),
                nome_destinatario="Comprador da equipe"
                if loja == "981"
                else "Cliente de outra equipe",
            )
        )
    await db.commit()
    auth_as(pessoa)
    return pessoa


async def test_cerca_antes_de_catalogo_e_projecao_da_resposta(client, equipe, monkeypatch):
    catalogo = AsyncMock(
        return_value={
            "item.pi": {
                "sku": "ITEM.PI",
                "nome": "Nome do novo Estoque",
                "disponivel": 0,
                "custo": 999,
                "centro_custo": "Centro secreto",
            },
            "kit.pi+brinde.ci": {
                "sku": "kit.pi+brinde.ci",
                "nome": "Kit do estoque",
                "disponivel": 3,
            },
        }
    )
    monkeypatch.setattr(pedidos_estoque_catalogo, "por_sku", catalogo)
    resp = await client.get(URL, params=PERIODO)
    assert resp.status_code == 200, resp.text
    assert resp.headers["cache-control"] == "private, no-store"
    data = resp.json()
    linhas = {r["sku"]: r for r in data["data"]}
    assert set(linhas) == {"item.pi", "historico.pi", "kit.pi+brinde.ci"}
    catalogo.assert_awaited_once_with(set(linhas))
    assert (linhas["item.pi"]["produto"], linhas["item.pi"]["disponivel"]) == (
        "Vendido item.pi",
        0,
    )
    assert linhas["historico.pi"]["disponivel"] is None
    assert linhas["kit.pi+brinde.ci"]["disponivel"] == 3
    # A tela de operação do estoque exibe a data de envio. A data de criação da
    # venda, usada apenas na ordenação do legado, também fica fora do Layout/Excel.
    assert "data" not in data["colunas"] and all("data" not in row for row in linhas.values())
    assert linhas["item.pi"]["data_envio"] == DIA.isoformat()
    assert linhas["item.pi"]["pedido_marketplace"] == "MK961001"
    assert linhas["item.pi"]["etiqueta_restrita"] is True
    assert linhas["historico.pi"]["etiqueta_restrita"] is False
    assert all(
        set(r) == {*pedidos_operacao.METADADOS, *pedidos_operacao.COLUNAS} for r in linhas.values()
    )
    assert "Cliente de outra equipe" not in resp.text and "Centro secreto" not in resp.text
    assert not (
        {"categoria_venda", "centro_custo", "custo", "total", "margem", "cpf", "endereco"}
        & set(data["colunas"])
    )


@pytest.mark.parametrize(
    ("equipe_vendas", "tags", "pedidos", "linhas"),
    [
        (101, ["pi"], 3, 3),
        (101, ["ci"], 2, 2),
        (101, ["ci", "pi"], 4, 5),
        (102, ["pi"], 1, 1),
        (102, ["ci"], 0, 0),
    ],
)
async def test_paridade_dos_itens_e_agregados_por_equipe(
    client, db, equipe, monkeypatch, equipe_vendas, tags, pedidos, linhas
):
    equipe.sales_teams = [equipe_vendas]
    equipe.stock_tags = tags
    item = await db.scalar(select(BlingOrder).where(BlingOrder.item_codigo == "item.pi"))
    item.item_quantidade = 3
    item.situacao = "21"
    db.add(StockCheck(
        user_id=equipe.id, section="pedido", reference_id=str(item.id),
        reference_date=DIA, conferido=True, observacao="Separado",
    ))
    await db.commit()

    async def saldos_atuais(codigos):
        return {
            codigo: {"sku": codigo.upper(), "nome": "Nome atual", "disponivel": 4.5}
            for codigo in codigos
        }

    monkeypatch.setattr(pedidos_estoque_catalogo, "por_sku", saldos_atuais)
    controle = await client.get("/api/estoque/pedidos", params=PERIODO)
    resposta = await client.get(URL, params=PERIODO)
    assert controle.status_code == resposta.status_code == 200
    referencia, atual = controle.json(), resposta.json()
    assert atual["periodo"] == referencia["periodo"]
    original = {r["id"]: r for r in referencia["data"]}
    assert len(atual["data"]) == len(original) == linhas
    assert len({r["pedido_bling"] for r in atual["data"]}) == pedidos
    assert {r["id"] for r in atual["data"]} == original.keys()
    for r in atual["data"]:
        assert r["disponivel"] == 4.5 and r["tag"] in tags
        for campo, valor in r.items():
            if campo not in {"tag", "disponivel"}:
                assert valor == original[r["id"]].get(campo), campo
        if r["sku"] == "item.pi":
            assert (r["quantidade"], r["observacao"]) == (3, "Separado")


async def test_gerente_ve_pedidos_mas_saldo_so_das_tags(client, db, equipe, monkeypatch):
    equipe.permissions = {**PERMISSAO, "controle_estoque_pedidos_todas_tags": True}
    await db.commit()
    catalogo = AsyncMock(return_value={})
    monkeypatch.setattr(pedidos_estoque_catalogo, "por_sku", catalogo)
    resp = await client.get(URL, params=PERIODO)
    assert resp.status_code == 200
    linhas = {r["sku"]: r for r in resp.json()["data"]}
    assert "secreto.pi" not in linhas  # outra equipe
    assert linhas["segredo.ci"]["disponivel"] is None
    recebidos = catalogo.await_args.args[0]
    assert recebidos == {"item.pi", "historico.pi", "kit.pi+brinde.ci"}


async def test_consulta_e_estoque_juntos_usam_apenas_a_operacao_com_as_colunas_do_grupo(
    client, db, equipe, monkeypatch
):
    equipe.permissions = {**PERMISSAO, "erp_pedidos": {"view": True}}
    equipe.colunas_grupo = {
        # M-786 (11/12/2026): "numero" não é mais coluna do grupo (a coluna Número saiu da tela
        # Pedidos): guardado de antes, é ignorado e o número do pedido segue na separação.
        "pedidos": {"ocultas": ["cliente", "sku", "corte", "numero"], "sem_layout": True}
    }
    await db.commit()
    catalogo = AsyncMock(return_value={})
    monkeypatch.setattr(pedidos_estoque_catalogo, "por_sku", catalogo)
    me = (await client.get("/api/auth/me")).json()
    # 10/12/2026 (migração Controle de Estoque → Pedidos): o pessoal de estoque também tem o
    # Pedidos de consulta; os dados do ERP continuam fechados.
    assert me["erp_pedidos_estoque"] and me["erp_pedidos"]
    assert me["sales_teams"] == [101] and me["stock_tags"] == ["pi"]
    assert me["colunas"]["pedidos"]["sem_layout"] is True
    assert (await client.get("/api/erp-gate/authorize")).status_code == 403
    resposta = await client.get(URL, params=PERIODO)
    assert resposta.status_code == 200, resposta.text
    operacao = resposta.json()
    assert operacao["sem_layout"]
    assert catalogo.await_args.args[0] == {"item.pi", "historico.pi", "kit.pi+brinde.ci"}
    fechadas = set(me["colunas"]["pedidos"]["ocultas"])
    assert {"cliente", "sku", "corte"} <= fechadas and "numero" not in fechadas
    campos = {"sku", "cliente", "ship_deadline", "ship_deadline_agenda"}
    assert not campos.intersection(operacao["colunas"])
    antiga = await client.get("/api/estoque/pedidos", params=PERIODO)
    assert antiga.status_code == 200, antiga.text
    for lista in (operacao["data"], antiga.json()["data"]):
        assert len(lista) == 3 and all(not campos.intersection(linha) for linha in lista)
    equipe.permissions = {"erp_pedidos": {"view": True}}
    await db.commit()
    me = (await client.get("/api/auth/me")).json()
    assert me["erp_pedidos"] and not me["erp_pedidos_estoque"]
    assert (await client.get(URL, params=PERIODO)).status_code == 403


async def test_grupo_e_troca_de_tags_valem_na_sessao_ja_aberta(
    client, equipe, make_user, auth_as, monkeypatch, db
):
    from app.config import get_settings
    from app.models import ProdutoCadastro, ProdutoCadastroTipo
    from app.security.jwt import issue_session_token

    # A tag da pessoa vem do cadastro Tag de envio (M-949).
    tipo = ProdutoCadastroTipo(nome="Tag de envio", chave="tag_envio")
    db.add(tipo)
    await db.flush()
    db.add_all([ProdutoCadastro(tipo_id=tipo.id, nome=nome) for nome in (".ci", ".pi")])
    await db.commit()
    admin = await make_user(role=UserRole.ADMIN)
    auth_as(None)
    cookie = get_settings().cookie_name

    def sessao(pessoa):
        token, _, _ = issue_session_token(sub=pessoa.open_id, role=pessoa.role.value)
        return {"Cookie": f"{cookie}={token}"}

    operador = sessao(equipe)
    gestor = sessao(admin)
    grupo = await client.post(
        "/api/acesso/grupos",
        json={"nome": f"Conferência {equipe.id}", "permissoes": PERMISSAO},
        headers=gestor,
    )
    assert grupo.status_code == 201, grupo.text
    url_pessoa = f"/api/users/{equipe.id}"
    vinculo = await client.put(
        f"{url_pessoa}/grupos", json={"grupo_ids": [grupo.json()["id"]]}, headers=gestor
    )
    assert vinculo.status_code == 200, vinculo.text
    ler = AsyncMock(return_value={})
    monkeypatch.setattr(pedidos_estoque_catalogo, "por_sku", ler)

    async def itens():
        resposta = await client.get(URL, params=PERIODO, headers=operador)
        assert resposta.status_code == 200, resposta.text
        return {r["sku"] for r in resposta.json()["data"]}

    assert await itens() == {"item.pi", "historico.pi", "kit.pi+brinde.ci"}
    alterada = await client.patch(url_pessoa, json={"stock_tags": ["ci"]}, headers=gestor)
    assert alterada.status_code == 200, alterada.text
    assert await itens() == {"segredo.ci", "fora.ci+brinde.pi"}
    assert ler.await_args.args[0] == {"segredo.ci", "fora.ci+brinde.pi"}
    alterada = await client.patch(
        url_pessoa, json={"stock_tags": ["pi"], "sales_teams": [102]}, headers=gestor
    )
    assert alterada.status_code == 200, alterada.text
    assert await itens() == {"secreto.pi"}
    removido = await client.put(f"{url_pessoa}/grupos", json={"grupo_ids": []}, headers=gestor)
    assert removido.status_code == 200, removido.text
    ler.reset_mock()
    for caminho in (URL, "/api/estoque/pedidos/catalogo"):
        assert (await client.get(caminho, headers=operador)).status_code == 403
    ler.assert_not_awaited()


async def test_nem_layout_nem_rotas_brutas_abrem_campos(client, equipe):
    assert (await client.get("/api/auth/me")).json()["erp_pedidos_estoque"] is True
    assert (await client.get("/api/erp-gate/authorize")).status_code == 403
    assert (await client.get("/api/pedidos-venda/961001/frete")).status_code == 403
    for chave in ("colunas", "centro_custo", "categoria_venda", "tag", "equipes"):
        assert (await client.get(URL, params={chave: "x"})).status_code == 422
    assert (
        await client.get(URL, params={"data_inicio": "2027-01-02", "data_fim": "2027-01-01"})
    ).status_code == 422


async def test_perm_tag_e_estado_do_catalogo(client, make_user, equipe, db, auth_as, monkeypatch):
    auth_as(await make_user())
    assert (await client.get(URL)).status_code == 403
    equipe.stock_tags = []
    await db.commit()
    auth_as(equipe)
    assert not (await client.get("/api/auth/me")).json()["erp_pedidos_estoque"]
    assert (await client.get(URL)).status_code == 403
    equipe.stock_tags = ["pi"]
    await db.commit()
    monkeypatch.setattr(pedidos_estoque_catalogo, "por_sku", AsyncMock(side_effect=ErpForaError))
    falha = await client.get(URL, params=PERIODO)
    assert falha.status_code == 503
    assert falha.json()["detail"]["code"] == "catalogo_estoque_indisponivel"
    # Um admin sem a liberação nominal do ERP não ganha acesso aos Pedidos por esta rota.
    auth_as(await make_user(role=UserRole.ADMIN))
    assert (await client.get(URL)).status_code == 403


async def test_trava_de_video_antes_da_projecao(client, equipe, db, monkeypatch):
    equipe.stock_tags = ["pi", "ci"]
    equipe.permissions = {"controle_estoque": {"view": True, "edit": True}}
    equipe.video_trava_tags = ["pi"]
    db.add(DevolucaoRastreio(pedido_bling="961003", video_solicitado_em=datetime.now(UTC)))
    await db.commit()
    catalogo = AsyncMock()
    monkeypatch.setattr(pedidos_estoque_catalogo, "por_sku", catalogo)
    resp = await client.get(URL, params=PERIODO)
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "video_pendente"
    catalogo.assert_not_awaited()
    # O filtro visual e o período da lista antiga não dispensam a resposta pendente.
    antiga = "/api/estoque/pedidos"
    bloqueada = await client.get(antiga, params={**PERIODO, "tag": "ci"})
    assert bloqueada.status_code == 409
    assert bloqueada.json()["detail"]["code"] == "video_pendente"
    pendentes = await client.get("/api/estoque/videos-pendentes")
    assert pendentes.status_code == 200 and pendentes.json()["total_trava"] == 1
    resposta = await client.post(
        "/api/estoque/videos-pendentes/961003",
        json={
            "sem_video_motivo": "Não houve gravação disponível no teste",
        },
    )
    assert resposta.status_code == 200, resposta.text
    assert (await client.get(antiga, params=PERIODO)).status_code == 200
    catalogo.return_value = {}
    assert (await client.get(URL, params=PERIODO)).status_code == 200


async def test_etiqueta_individual_e_lote_validam_tags_antes_de_imprimir(client, equipe):
    # O kit da loja 981 pertence à .ci apesar de o último componente terminar em .pi.
    # O outro lote tem um pedido visível e outro da equipe de vendas 102.
    for numero in ("961005", "961002", "961001"):
        assert (await client.get(f"/api/estoque/pedidos/{numero}/etiqueta")).status_code == 403
        resp = await client.post(
            "/api/estoque/pedidos/etiquetas", json={"pedidos": ["961003", numero]}
        )
        assert resp.status_code == 403
        assert resp.json()["detail"]["pedidos"] == [numero]
    # Pedido integralmente da .pi continua acessível mesmo enquanto a etiqueta não chega.
    assert (await client.get("/api/estoque/pedidos/961003/etiqueta")).status_code == 404


async def test_z_sem_sufixo_respeita_centro_cadastrado(client, equipe, db, monkeypatch):
    from app.models import CentroCusto, ProdutoRegra

    centro = CentroCusto(nome="Mala")
    db.add(centro)
    await db.flush()
    db.add(ProdutoRegra(sku_base="z9701", centro_custo_id=centro.id))
    db.add(
        BlingOrder(
            bling_id=961010,
            numero="961010",
            loja="981",
            item_codigo="z9701",
            item_quantidade=1,
            situacao="83953",
            em_andamento_data=DIA,
        )
    )
    equipe.stock_tags = ["us"]
    await db.commit()
    catalogo = AsyncMock(return_value={"z9701": {"sku": "z9701", "nome": "Mala", "disponivel": 1}})
    monkeypatch.setattr(pedidos_estoque_catalogo, "por_sku", catalogo)
    assert (await client.get(URL, params=PERIODO)).json()["data"] == []
    catalogo.assert_not_awaited()
    equipe.stock_tags = ["mala"]
    await db.commit()
    linhas = (await client.get(URL, params=PERIODO)).json()["data"]
    assert [(p["sku"], p["tag"], p["disponivel"]) for p in linhas] == [("z9701", "mala", 1)]


async def test_mutacoes_exigem_o_item_ou_pedido_da_equipe(client, db, equipe):
    from sqlalchemy import select

    from app.models import StockCheck

    equipe.permissions = {"controle_estoque": {"view": True, "edit": True}}
    await db.commit()
    codigos = dict((await db.execute(select(BlingOrder.item_codigo, BlingOrder.id))).all())
    check = {
        "section": "pedido",
        "reference_date": "2026-11-18",
        "conferido": "false",
        "observacao": "Separado",
    }
    for sku in ("segredo.ci", "secreto.pi", "fora.ci+brinde.pi"):
        pedido = await client.post(
            "/api/estoque/check", params={**check, "reference_id": str(codigos[sku])}
        )
        assert pedido.status_code == 403
    positivo = await client.post(
        "/api/estoque/check", params={**check, "reference_id": str(codigos["item.pi"])}
    )
    assert positivo.status_code == 200, positivo.text
    assert (await db.scalars(select(StockCheck.reference_id))).all() == [str(codigos["item.pi"])]
    for numero in ("961002", "961005"):
        url_video = f"/api/estoque/pedidos/{numero}/video"
        resposta_video = await client.put(
            url_video, json={"link": "https://mega.nz/file/equipe001#chave-do-arquivo-de-teste"}
        )
        assert resposta_video.status_code == 403
        assert (await client.delete(url_video)).status_code == 403
    carimbo = await client.post(
        "/api/estoque/pedidos/previsoes/impressas", json={"pedidos": ["961001", "961002", "961005"]}
    )
    assert carimbo.json() == {"marcados": 1}


async def test_relatorio_de_conferencia_inclui_so_itens_visiveis(db, equipe):
    from app.routers.estoque import _linhas_relatorio

    linhas = await _linhas_relatorio(db, ["961001", "961002"], equipe)
    assert [linha["sku"] for linha in linhas] == ["item.pi"]


async def test_pdf_misto_recusado_sem_carimbo_e_gerente_respeita_lojas(
    client, db, equipe, monkeypatch
):
    from app.models.nf import NfEtiquetaArquivo
    from tests.test_estoque_etiqueta import _impressa_em, _pdf

    monkeypatch.setattr(pedidos_estoque_catalogo, "por_sku", AsyncMock(return_value={}))
    for n in ("961001", "961002", "961003"):
        pdf = _pdf("ETIQUETA " + n)
        db.add(
            NfEtiquetaArquivo(
                pedido_bling=n,
                filename=n + ".pdf",
                content_type="application/pdf",
                size_bytes=len(pdf),
                blob=pdf,
            )
        )
    await db.commit()
    lote = "/api/estoque/pedidos/etiquetas"
    for url in (URL, "/api/estoque/pedidos"):
        resp = await client.get(url, params=PERIODO)
        rows = {r["pedido_bling"]: r for r in resp.json()["data"]}
        assert rows["961003"]["etiqueta_disponivel"] and not rows["961003"]["etiqueta_restrita"]
        assert not rows["961001"]["etiqueta_disponivel"] and rows["961001"]["etiqueta_restrita"]
    for consulta in ("", "?carimbar=false"):
        assert (
            await client.get("/api/estoque/pedidos/961001/etiqueta" + consulta)
        ).status_code == 403
    for relatorio in (False, True):
        r = await client.post(
            lote, json={"pedidos": ["961003", "961001"], "incluir_relatorio": relatorio}
        )
        assert r.status_code == 403 and r.json()["detail"]["pedidos"] == ["961001"]
    assert await _impressa_em(db, "961001") is None
    assert await _impressa_em(db, "961003") is None
    assert (await client.get("/api/estoque/pedidos/961003/etiqueta")).status_code == 200
    equipe.permissions = {**PERMISSAO, "controle_estoque_pedidos_todas_tags": "false"}
    await db.commit()
    assert (await client.get("/api/estoque/pedidos/961001/etiqueta")).status_code == 403

    equipe.permissions = {**PERMISSAO, "controle_estoque_pedidos_todas_tags": True}
    await db.commit()
    assert (await client.get("/api/estoque/pedidos/961001/etiqueta")).status_code == 200
    assert (await client.get("/api/estoque/pedidos/961002/etiqueta")).status_code == 403
    assert await _impressa_em(db, "961001") is not None
    assert await _impressa_em(db, "961002") is None


async def test_agregados_e_previa_respeitam_as_tags_nos_kits(client, db, equipe):
    from sqlalchemy import select

    from app.models import BlingEnvioEvento

    pedidos = (
        await db.scalars(select(BlingOrder).where(BlingOrder.numero.in_(["961004", "961005"])))
    ).all()
    for o in pedidos:
        o.situacao = "21"
        o.item_quantidade = 2
        db.add(
            BlingEnvioEvento(
                bling_id=o.bling_id,
                item_index=0,
                item_codigo=o.item_codigo,
                numero=o.numero,
                occurred_at=o.data,
                shipping_day=DIA,
            )
        )
    equipe.permissions = {**PERMISSAO, "chamados": {"edit": True, "view": True}}
    await db.commit()
    lista = await client.get("/api/estoque/pedidos", params=PERIODO)
    assert lista.json()["atrasados"] == [{"date": DIA.isoformat(), "count": 1}]
    envios = await client.get("/api/estoque/envios", params=PERIODO)
    dia = next(i for i in envios.json()["data"] if i["data"] == DIA.isoformat())
    assert dia["envios"] == 1
    assert dia["videos"]["pendentes"] == ["961004"]
    previa = await client.post(
        "/api/estoque/pedidos/chamados-atraso/preview", json={"pedidos": ["961005"]}
    )
    assert previa.status_code == 200 and "MK961005" not in previa.text


async def test_ausencia_de_tag_bloqueia_pacote_e_mudancas(client, db, equipe):
    equipe.permissions = {"controle_estoque": {"view": True, "edit": True}}
    equipe.stock_tags = []
    await db.commit()
    base = "/api/estoque/pedidos/"
    assert (await client.get(base + "961001/etiqueta?carimbar=false")).status_code == 403
    assert (await client.post(base + "etiquetas", json={"pedidos": ["961001"]})).status_code == 403
    assert (await client.delete(base + "961001/video")).status_code == 403


async def test_auditoria_fiscal_sem_atribuicao_de_galpao_so_pode_consultar(client, db, equipe):
    from app.models.nf import NfEtiquetaArquivo
    from tests.test_estoque_etiqueta import _impressa_em, _pdf

    equipe.stock_tags = []
    equipe.permissions = {**PERMISSAO, "notas_fiscais": {"view": True}}
    pdf = _pdf("Conferência fiscal")
    db.add(
        NfEtiquetaArquivo(
            pedido_bling="961001",
            filename="etiqueta.pdf",
            content_type="application/pdf",
            size_bytes=len(pdf),
            blob=pdf,
        )
    )
    await db.commit()
    path = "/api/estoque/pedidos/961001/etiqueta"
    assert (await client.get(path + "?carimbar=false")).status_code == 200
    assert (await client.get(path)).status_code == 403
    assert await _impressa_em(db, "961001") is None
    assert (
        await client.get("/api/estoque/pedidos/961002/etiqueta?carimbar=false")
    ).status_code == 403
    # O operador que também tenha acesso fiscal mantém a cerca do galpão.
    equipe.stock_tags = ["pi"]
    await db.commit()
    assert (await client.get(path + "?carimbar=false")).status_code == 403


async def test_observacao_estoque_limita_tag_mesmo_com_permissao_de_etiquetas(client, db, equipe):
    from app.models import StockMovement

    equipe.permissions = {
        "controle_estoque": {"view": True, "edit": True},
        "controle_estoque_pedidos_todas_tags": True,
    }
    movimentos = []
    for indice, sku in enumerate(("produto.pi", "item.ci+brinde.pi")):
        m = StockMovement(
            bling_product_id=8800 + indice,
            sku=sku,
            tipo="E",
            quantidade=1,
            observacao="original",
            date=datetime(2026, 11, 18, 12, tzinfo=UTC),
        )
        db.add(m)
        movimentos.append(m)
    await db.commit()
    for m, status in zip(movimentos, [200, 403], strict=True):
        params = {"sku": m.sku, "observacao": "anotada", "reference_date": DIA.isoformat()}
        r = await client.post("/api/estoque/sku-obs", params=params)
        assert r.status_code == status, r.text
        r = await client.patch(
            f"/api/estoque/movement/{m.id}/obs", params={"observacao": "revisada"}
        )
        assert r.status_code == status, r.text
        await db.refresh(m)
        assert m.observacao == ("revisada" if status == 200 else "original")
