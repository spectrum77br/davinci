"""Logística — CRUD dos casos + aba Status + sugestão de Status Bling.

Registro manual no formato da planilha. Gated pelo recurso `logistica`
(view p/ listar/opções/sugestão/status, edit p/ criar/editar/remover). A
sugestão devolve os Status Bling candidatos que a curadoria da planilha já viu
pra a assinatura de status do Meli informada — nunca decide sozinho.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User, UserRole, UserStatus
from app.services import logistica_rules


@pytest_asyncio.fixture
async def admin(db: AsyncSession) -> User:
    email = f"adm-{uuid.uuid4().hex[:6]}@davinci-test.com"
    u = User(open_id=f"email:{email}", email=email, role=UserRole.ADMIN, status=UserStatus.ACTIVE)
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


@pytest_asyncio.fixture
async def viewer(db: AsyncSession) -> User:
    email = f"vw-{uuid.uuid4().hex[:6]}@davinci-test.com"
    u = User(
        open_id=f"email:{email}",
        email=email,
        role=UserRole.USER,
        status=UserStatus.ACTIVE,
        permissions={"logistica": {"view": True}},
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


@pytest_asyncio.fixture
async def outsider(db: AsyncSession) -> User:
    email = f"out-{uuid.uuid4().hex[:6]}@davinci-test.com"
    u = User(open_id=f"email:{email}", email=email, role=UserRole.USER, status=UserStatus.ACTIVE)
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


@pytest.mark.asyncio
async def test_crud_lifecycle(
    client: AsyncClient, admin: User, auth_as: Callable[[User | None], None]
):
    auth_as(admin)

    meli = {"order_status": "cancelled", "ship_status": "delivered", "cancel_group": "mediations"}
    r = await client.post(
        "/api/logistica",
        json={
            "data": "2026-07-10",
            "pedido_bling": "283041",
            "pedido_marketplace": "2000012345",
            "plataforma": "Mercado Livre",
            "conta": "inova",
            "meli_status": meli,
            "rastreio": "BR123456789BR",
            "localizacao": "em trânsito",
            "status_bling": "Aguardando Devolução",
            "chamado": "CH-9981",
            "observacao": "cliente pediu troca",
        },
    )
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    assert r.json()["pedido_bling"] == "283041"
    assert r.json()["meli_status"] == meli
    assert r.json()["rastreio"] == "BR123456789BR"
    assert r.json()["chamado"] == "CH-9981"
    assert r.json()["status_bling"] == "Aguardando Devolução"

    # Lista.
    r = await client.get("/api/logistica")
    assert any(c["id"] == cid for c in r.json())

    # Edita (troca classificação + limpa um campo do meli + rastreio novo).
    r = await client.patch(
        f"/api/logistica/{cid}",
        json={
            "status_bling": "Resolvido",
            "meli_status": {"order_status": "cancelled"},
            "rastreio": "NEW999",
        },
    )
    assert r.status_code == 200
    assert r.json()["status_bling"] == "Resolvido"
    assert r.json()["meli_status"] == {"order_status": "cancelled"}
    assert r.json()["rastreio"] == "NEW999"
    assert r.json()["chamado"] == "CH-9981"  # inalterado

    # Remove.
    r = await client.delete(f"/api/logistica/{cid}")
    assert r.status_code == 204
    r = await client.get("/api/logistica")
    assert not any(c["id"] == cid for c in r.json())


@pytest.mark.asyncio
async def test_editar_o_modal_nao_apaga_o_tipo_do_caso_tiktok(
    client: AsyncClient, admin: User, auth_as: Callable[[User | None], None]
):
    """O modal da Logística só manda os campos de status; o `return_type`
    (devolução × só reembolso) é do sweep do TikTok e não aparece no
    formulário. Salvar o modal não pode apagá-lo — senão "Reembolso
    solicitado" regride pra "Devolução solicitada" e a regra errada casa."""
    auth_as(admin)
    r = await client.post(
        "/api/logistica",
        json={
            "pedido_bling": "294865",
            "plataforma": "TikTok",
            "meli_status": {
                "order_status": "DELIVERED",
                "return_status": "RETURN_OR_REFUND_REQUEST_PENDING",
                "return_type": "REFUND",
            },
        },
    )
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    assert r.json()["meli_status"]["return_type"] == "REFUND"
    assert r.json()["status_plataforma"] == "Reembolso solicitado"

    # O modal reenvia só o que conhece (sem return_type).
    r = await client.patch(
        f"/api/logistica/{cid}",
        json={
            "meli_status": {
                "order_status": "COMPLETED",
                "return_status": "RETURN_OR_REFUND_REQUEST_PENDING",
            },
            "observacao": "cliente diz que o pacote veio vazio",
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["meli_status"]["return_type"] == "REFUND"
    assert r.json()["meli_status"]["order_status"] == "COMPLETED"
    assert r.json()["status_plataforma"] == "Reembolso solicitado"

    await client.delete(f"/api/logistica/{cid}")


@pytest.mark.asyncio
async def test_status_detalhe_traz_a_data_de_cada_campo(
    client: AsyncClient, admin: User, auth_as: Callable[[User | None], None]
):
    """A coluna "Status Plataforma" agora responde "isso é de quando?": cada
    campo da assinatura vem aberto com o carimbo de desde quando está assim."""
    auth_as(admin)
    r = await client.post(
        "/api/logistica",
        json={
            "pedido_bling": "9001",
            "plataforma": "Mercado Livre",
            "meli_status": {"order_status": "paid", "ship_status": "shipped"},
        },
    )
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    det = {d["campo"]: d for d in r.json()["status_detalhe"]}
    assert [d["rotulo"] for d in r.json()["status_detalhe"]] == [
        "Status do pedido", "Status do envio",
    ]
    # Preenchido na mão: quem carimba é o DaVinci, na hora.
    assert det["order_status"]["fonte"] == "davinci"
    criado_em = det["order_status"]["em"]
    assert criado_em

    # Edita só o envio: o pedido NÃO muda de valor → mantém a data original.
    r = await client.patch(
        f"/api/logistica/{cid}",
        json={"meli_status": {"order_status": "paid", "ship_status": "delivered"}},
    )
    assert r.status_code == 200
    det2 = {d["campo"]: d for d in r.json()["status_detalhe"]}
    assert det2["order_status"]["em"] == criado_em  # congelado
    assert det2["ship_status"]["em"] >= criado_em  # recarimbado

    # Campo que sai da assinatura sai também do detalhe.
    r = await client.patch(
        f"/api/logistica/{cid}", json={"meli_status": {"order_status": "paid"}}
    )
    assert [d["campo"] for d in r.json()["status_detalhe"]] == ["order_status"]
    assert r.json()["status_detalhe"][0]["em"] == criado_em

    await client.delete(f"/api/logistica/{cid}")


@pytest.mark.asyncio
async def test_list_filtra_por_plataforma(
    client: AsyncClient, admin: User, auth_as: Callable[[User | None], None]
):
    auth_as(admin)
    r = await client.post(
        "/api/logistica", json={"pedido_bling": "ML1", "plataforma": "Mercado Livre"}
    )
    assert r.status_code == 201
    ml_id = r.json()["id"]
    r = await client.post("/api/logistica", json={"pedido_bling": "SP1", "plataforma": "Shopee"})
    assert r.status_code == 201
    sp_id = r.json()["id"]

    # ?plataforma=ml → só Mercado Livre (chave canônica → rótulo).
    r = await client.get("/api/logistica?plataforma=ml")
    assert r.status_code == 200
    ids = {c["id"] for c in r.json()}
    assert ml_id in ids
    assert sp_id not in ids

    # sem filtro → traz as duas.
    ids = {c["id"] for c in (await client.get("/api/logistica")).json()}
    assert {ml_id, sp_id} <= ids


@pytest.mark.asyncio
async def test_status_crud(
    client: AsyncClient, admin: User, auth_as: Callable[[User | None], None]
):
    auth_as(admin)
    r = await client.post(
        "/api/logistica/status",
        json={
            "plataforma": "Mercado Livre",
            "status_plataforma": "Devolução em trânsito",
            "status_atual": "Em andamento",
            "alterar_status_bling": "Aguardando Devolução",
            "monitoramento": True,
            "abrir_chamado": True,
            "abrir_reembolso": True,
            "mensagem_chamado": "acompanhar devolução",
            "mensagem_bling": "cliente devolveu",
            "mensagem_threema": "avisar equipe",
        },
    )
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    assert r.json()["status_plataforma"] == "Devolução em trânsito"
    assert r.json()["plataforma"] == "Mercado Livre"
    assert r.json()["status_atual"] == "Em andamento"
    assert r.json()["monitoramento"] is True
    assert r.json()["abrir_chamado"] is True
    assert r.json()["abrir_reembolso"] is True
    assert r.json()["mensagem_bling"] == "cliente devolveu"
    assert r.json()["mensagem_threema"] == "avisar equipe"
    assert "anexar_envio" not in r.json()

    r = await client.get("/api/logistica/status")
    assert any(s["id"] == sid for s in r.json())

    r = await client.patch(
        f"/api/logistica/status/{sid}",
        json={
            "abrir_chamado": False,
            "abrir_reembolso": False,
            "alterar_status_bling": "",
            "status_atual": "",
            "mensagem_bling": "",
            "monitoramento": False,
        },
    )
    assert r.status_code == 200
    assert r.json()["abrir_chamado"] is False
    assert r.json()["abrir_reembolso"] is False
    assert r.json()["monitoramento"] is False
    assert r.json()["alterar_status_bling"] is None
    assert r.json()["status_atual"] is None
    assert r.json()["mensagem_bling"] is None

    r = await client.delete(f"/api/logistica/status/{sid}")
    assert r.status_code == 204
    r = await client.get("/api/logistica/status")
    assert not any(s["id"] == sid for s in r.json())


@pytest.mark.asyncio
async def test_status_cria_vazio(
    client: AsyncClient, admin: User, auth_as: Callable[[User | None], None]
):
    # Campos opcionais: dá pra criar uma linha vazia pra preencher à mão depois.
    auth_as(admin)
    r = await client.post("/api/logistica/status", json={})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status_plataforma"] is None
    assert body["plataforma"] is None
    assert body["monitoramento"] is False
    assert body["abrir_chamado"] is False
    assert body["abrir_reembolso"] is False


@pytest.mark.asyncio
async def test_enviar_chamado_404(
    client: AsyncClient, admin: User, auth_as: Callable[[User | None], None]
):
    auth_as(admin)
    r = await client.post(f"/api/logistica/{uuid.uuid4()}/enviar-chamado")
    assert r.status_code == 404
    assert r.json()["detail"]["code"] == "logistica_not_found"


@pytest.mark.asyncio
async def test_enviar_chamado_sem_mensagem(
    client: AsyncClient, admin: User, auth_as: Callable[[User | None], None]
):
    # Sem meli_status → sem assinatura → nenhuma regra da aba Status casa →
    # 422 logistica_sem_mensagem_chamado (nem tenta chamar o ML).
    auth_as(admin)
    r = await client.post(
        "/api/logistica",
        json={"plataforma": "Mercado Livre", "conta": "loja", "pedido_marketplace": "ML1"},
    )
    cid = r.json()["id"]
    r = await client.post(f"/api/logistica/{cid}/enviar-chamado")
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "logistica_sem_mensagem_chamado"


@pytest.mark.asyncio
async def test_caso_novo_so_com_nr_da_plataforma_acha_o_antigo_m1074(
    client: AsyncClient,
    admin: User,
    auth_as: Callable[[User | None], None],
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
):
    """M-1074 (Prévia 185): a janela "Novo caso" manda só o nº da plataforma; o servidor acha o
    nº antigo (um só, mesmo com 2 itens) e puxa a situação, para os botões funcionarem."""
    from app.models import BlingOrder, Logistica
    from app.services import logistica_bling

    chamadas: list[str] = []

    async def _sync(session, row):
        chamadas.append(row.pedido_bling)
        row.status_bling = "Em andamento"
        return "Em andamento"

    monkeypatch.setattr(logistica_bling, "sync_status_bling_row", _sync)
    db.add_all([
        # um pedido com 2 itens = 2 linhas com o mesmo número
        BlingOrder(numero="9107401", numeroloja="MK-M1074-A", loja="l1", item_index=0),
        BlingOrder(numero="9107401", numeroloja="MK-M1074-A", loja="l1", item_index=1),
        # o mesmo nº da plataforma em dois pedidos (pack do ML): não chuta
        BlingOrder(numero="9107402", numeroloja="MK-M1074-B", loja="l1"),
        BlingOrder(numero="9107403", numeroloja="MK-M1074-B", loja="l1"),
    ])
    await db.commit()
    auth_as(admin)

    r = await client.post(
        "/api/logistica",
        json={"pedido_marketplace": "MK-M1074-A", "plataforma": "Shopee", "conta": "oliveira"},
    )
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["pedido_bling"] == "9107401" and out["pedido_marketplace"] == "MK-M1074-A"
    assert out["status_bling"] == "Em andamento"
    assert chamadas == ["9107401"]
    linha = await db.get(Logistica, uuid.UUID(out["id"]))
    await db.refresh(linha)
    assert linha.pedido_bling == "9107401" and linha.status_bling == "Em andamento"

    r = await client.post("/api/logistica", json={"pedido_marketplace": "MK-M1074-B"})
    assert r.status_code == 201 and r.json()["pedido_bling"] is None

    r = await client.post("/api/logistica", json={"pedido_marketplace": "999-nao-existe"})
    assert r.status_code == 201 and r.json()["pedido_bling"] is None
    assert chamadas == ["9107401"]  # sem nº antigo, sem consulta da situação

    # nº antigo explícito (robô, Flex, chamadas antigas): igual a hoje, não troca nem consulta
    r = await client.post(
        "/api/logistica", json={"pedido_bling": "777", "pedido_marketplace": "MK-M1074-A"}
    )
    assert r.status_code == 201 and r.json()["pedido_bling"] == "777"
    assert chamadas == ["9107401"]


@pytest.mark.asyncio
async def test_caso_novo_restringe_pela_loja_da_conta_m1074(
    client: AsyncClient,
    admin: User,
    auth_as: Callable[[User | None], None],
    db: AsyncSession,
):
    """M-1074: o mesmo nº da plataforma em lojas diferentes; com plataforma e conta no corpo, fica
    o pedido da loja dessa conta. A situação que falha ao ler fica só no log."""
    from app.models import BlingOrder, StoreInfo

    db.add_all([
        StoreInfo(
            user_id=admin.id, platform="shopee", account_name="m1074sp", bling_store_id="l-1074-sp"
        ),
        StoreInfo(
            user_id=admin.id, platform="ml", account_name="m1074ml", bling_store_id="l-1074-ml"
        ),
        BlingOrder(numero="9107411", numeroloja="MK-M1074-C", loja="l-1074-sp"),
        BlingOrder(numero="9107412", numeroloja="MK-M1074-C", loja="l-1074-ml"),
    ])
    await db.commit()
    auth_as(admin)
    r = await client.post(
        "/api/logistica",
        json={"pedido_marketplace": "MK-M1074-C", "plataforma": "Shopee", "conta": "m1074sp"},
    )
    assert r.status_code == 201, r.text
    assert r.json()["pedido_bling"] == "9107411"
    # sem a conta não dá para escolher: fica vazio
    r = await client.post("/api/logistica", json={"pedido_marketplace": "MK-M1074-C"})
    assert r.status_code == 201 and r.json()["pedido_bling"] is None


@pytest.mark.asyncio
async def test_viewer_can_list_not_edit(
    client: AsyncClient, admin: User, viewer: User, auth_as: Callable[[User | None], None]
):
    auth_as(admin)
    r = await client.post("/api/logistica", json={"pedido_bling": "999"})
    assert r.status_code == 201

    auth_as(viewer)
    # view-only: lista, opções, sugestão e status OK
    assert (await client.get("/api/logistica")).status_code == 200
    assert (await client.get("/api/logistica/opcoes")).status_code == 200
    assert (await client.get("/api/logistica/status")).status_code == 200
    r = await client.post("/api/logistica/sugestao", json={"meli_status": {"order_status": "paid"}})
    assert r.status_code == 200
    # mas NÃO cria (nem caso nem status)
    assert (await client.post("/api/logistica", json={"pedido_bling": "hack"})).status_code == 403
    assert (
        await client.post("/api/logistica/status", json={"status_plataforma": "x"})
    ).status_code == 403


@pytest.mark.asyncio
async def test_outsider_forbidden(
    client: AsyncClient, outsider: User, auth_as: Callable[[User | None], None]
):
    auth_as(outsider)
    assert (await client.get("/api/logistica")).status_code == 403


@pytest.mark.asyncio
async def test_patch_not_found(
    client: AsyncClient, admin: User, auth_as: Callable[[User | None], None]
):
    auth_as(admin)
    r = await client.patch(f"/api/logistica/{uuid.uuid4()}", json={"status_bling": "z"})
    assert r.status_code == 404
    assert r.json()["detail"]["code"] == "logistica_not_found"

    r = await client.patch(f"/api/logistica/status/{uuid.uuid4()}", json={"abrir_chamado": True})
    assert r.status_code == 404
    assert r.json()["detail"]["code"] == "logistica_status_not_found"


@pytest.mark.asyncio
async def test_atualizar_meli_404(
    client: AsyncClient, admin: User, auth_as: Callable[[User | None], None]
):
    auth_as(admin)
    r = await client.post(f"/api/logistica/{uuid.uuid4()}/atualizar-meli")
    assert r.status_code == 404
    assert r.json()["detail"]["code"] == "logistica_not_found"


@pytest.mark.asyncio
async def test_atualizar_meli_nao_ml(
    client: AsyncClient, admin: User, auth_as: Callable[[User | None], None]
):
    # Linha de outra plataforma: enriquecer não se aplica → 422 logistica_nao_ml.
    auth_as(admin)
    r = await client.post(
        "/api/logistica",
        json={"plataforma": "Shopee", "conta": "loja", "pedido_marketplace": "SP123"},
    )
    cid = r.json()["id"]
    r = await client.post(f"/api/logistica/{cid}/atualizar-meli")
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "logistica_nao_ml"


@pytest.mark.asyncio
async def test_atualizar_meli_sem_pedido(
    client: AsyncClient, admin: User, auth_as: Callable[[User | None], None]
):
    # ML sem pedido de marketplace → 422 logistica_sem_pedido.
    auth_as(admin)
    r = await client.post(
        "/api/logistica", json={"plataforma": "Mercado Livre", "conta": "inova"}
    )
    cid = r.json()["id"]
    r = await client.post(f"/api/logistica/{cid}/atualizar-meli")
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "logistica_sem_pedido"


@pytest.mark.asyncio
async def test_atualizar_meli_sem_integracao(
    client: AsyncClient, admin: User, auth_as: Callable[[User | None], None]
):
    # ML com pedido mas conta sem integração ML cadastrada → 422 logistica_sem_integracao.
    auth_as(admin)
    r = await client.post(
        "/api/logistica",
        json={
            "plataforma": "Mercado Livre",
            "conta": "conta-inexistente-xyz",
            "pedido_marketplace": "2000012345",
        },
    )
    cid = r.json()["id"]
    r = await client.post(f"/api/logistica/{cid}/atualizar-meli")
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "logistica_sem_integracao"


@pytest.mark.asyncio
async def test_sugestao_candidatos_ordenados(
    client: AsyncClient, admin: User, auth_as: Callable[[User | None], None]
):
    auth_as(admin)
    r = await client.post(
        "/api/logistica/sugestao",
        json={"meli_status": {"order_status": "cancelled", "ship_status": "delivered", "cancel_group": "mediations"}},
    )
    assert r.status_code == 200
    cand = r.json()["candidatos"]
    assert len(cand) > 1
    # ordenado por frequência decrescente
    counts = [c["matches"] for c in cand]
    assert counts == sorted(counts, reverse=True)
    labels = {c["status_bling"] for c in cand}
    assert "Aguardando Devolução" in labels


@pytest.mark.asyncio
async def test_opcoes_expostas(
    client: AsyncClient, admin: User, auth_as: Callable[[User | None], None]
):
    auth_as(admin)
    r = await client.get("/api/logistica/opcoes")
    assert r.status_code == 200
    body = r.json()
    assert body["field_order"] == logistica_rules.FIELD_ORDER
    assert "cancelled" in body["field_options"]["order_status"]
    assert "status_bling_options" in body


@pytest.mark.asyncio
async def test_opcoes_status_bling_options(
    client: AsyncClient,
    admin: User,
    auth_as: Callable[[User | None], None],
    db: AsyncSession,
):
    # Os nomes das situações do Bling alimentam o dropdown "Alterar Status Bling".
    from app.models import SituacaoBling

    db.add(SituacaoBling(id=999001, nome="Aguardando Devolução"))
    db.add(SituacaoBling(id=999002, nome="Entregue"))
    await db.commit()

    auth_as(admin)
    r = await client.get("/api/logistica/opcoes")
    assert r.status_code == 200
    opts = r.json()["status_bling_options"]
    assert "Aguardando Devolução" in opts
    assert "Entregue" in opts


def test_sugerir_selecao_vazia_retorna_lista_vazia():
    assert logistica_rules.sugerir({}) == []
    assert logistica_rules.sugerir({"order_status": ""}) == []


# PNG 1x1 válido (assinatura + IHDR + IDAT + IEND).
_PNG_1X1 = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4"
    "890000000d4944415478da6360000002000154a24f60000000004945"
    "4e44ae426082"
)


async def _criar_status(client: AsyncClient) -> str:
    r = await client.post(
        "/api/logistica/status", json={"status_plataforma": "com anexo"}
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


@pytest.mark.asyncio
async def test_anexo_upload_serve_delete(
    client: AsyncClient, admin: User, auth_as: Callable[[User | None], None]
):
    auth_as(admin)
    sid = await _criar_status(client)

    # upload
    r = await client.post(
        f"/api/logistica/status/{sid}/anexos",
        files={"file": ("foto.png", _PNG_1X1, "image/png")},
    )
    assert r.status_code == 201, r.text
    aid = r.json()["id"]
    assert r.json()["filename"] == "foto.png"
    assert r.json()["content_type"] == "image/png"
    assert r.json()["size_bytes"] == len(_PNG_1X1)

    # aparece na listagem do status
    r = await client.get("/api/logistica/status")
    row = next(s for s in r.json() if s["id"] == sid)
    assert any(a["id"] == aid for a in row["anexos"])

    # serve os bytes com o content-type certo
    r = await client.get(f"/api/logistica/anexos/{aid}")
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/png"
    assert r.content == _PNG_1X1

    # delete
    r = await client.delete(f"/api/logistica/anexos/{aid}")
    assert r.status_code == 204
    r = await client.get(f"/api/logistica/anexos/{aid}")
    assert r.status_code == 404
    assert r.json()["detail"]["code"] == "logistica_anexo_not_found"


@pytest.mark.asyncio
async def test_anexo_tipo_invalido(
    client: AsyncClient, admin: User, auth_as: Callable[[User | None], None]
):
    auth_as(admin)
    sid = await _criar_status(client)
    r = await client.post(
        f"/api/logistica/status/{sid}/anexos",
        files={"file": ("doc.txt", b"nao sou imagem", "text/plain")},
    )
    assert r.status_code == 400
    assert r.json()["detail"]["code"] == "logistica_anexo_tipo_invalido"


@pytest.mark.asyncio
async def test_anexo_status_not_found(
    client: AsyncClient, admin: User, auth_as: Callable[[User | None], None]
):
    auth_as(admin)
    r = await client.post(
        f"/api/logistica/status/{uuid.uuid4()}/anexos",
        files={"file": ("foto.png", _PNG_1X1, "image/png")},
    )
    assert r.status_code == 404
    assert r.json()["detail"]["code"] == "logistica_status_not_found"


@pytest.mark.asyncio
async def test_anexo_viewer_serve_mas_nao_edita(
    client: AsyncClient,
    admin: User,
    viewer: User,
    auth_as: Callable[[User | None], None],
):
    auth_as(admin)
    sid = await _criar_status(client)
    r = await client.post(
        f"/api/logistica/status/{sid}/anexos",
        files={"file": ("foto.png", _PNG_1X1, "image/png")},
    )
    aid = r.json()["id"]

    auth_as(viewer)
    # view pode ver a imagem
    r = await client.get(f"/api/logistica/anexos/{aid}")
    assert r.status_code == 200
    # mas não pode subir nem apagar
    r = await client.post(
        f"/api/logistica/status/{sid}/anexos",
        files={"file": ("foto.png", _PNG_1X1, "image/png")},
    )
    assert r.status_code == 403
    r = await client.delete(f"/api/logistica/anexos/{aid}")
    assert r.status_code == 403


@pytest.mark.asyncio
async def test_problemas_no_bling_obedece_o_monitorar_da_aba_status(
    client: AsyncClient, admin: User, auth_as: Callable[[User | None], None]
):
    """Caso real 17/09 (TikTok 296936 e mais 5): pedido em "Problemas" no Bling
    com regra cadastrada pro estado, sem Monitorar e sem ação, aparecia no
    painel só pelo passe-livre de 360 dias. O passe-livre saiu: "Problemas" é
    um estado como outro qualquer — regra vazia esconde, Monitorar mostra."""
    auth_as(admin)
    r = await client.post(
        "/api/logistica/status",
        json={
            "plataforma": "TikTok",
            "status_plataforma": "Reembolso solicitado",
            "status_atual": "Problemas",
        },
    )
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    r = await client.post(
        "/api/logistica",
        json={
            "data": "2026-09-13",
            "pedido_bling": "296936",
            "pedido_marketplace": "586055935181358579",
            "plataforma": "TikTok",
            "conta": "mini",
            "meli_status": {
                "return_type": "REFUND",
                "order_status": "DELIVERED",
                "return_status": "RETURN_OR_REFUND_REQUEST_PENDING",
            },
            "status_bling": "Problemas",
            "chamado": "4042357484883052019",
        },
    )
    assert r.status_code == 201, r.text
    lid = r.json()["id"]

    async def _linha() -> dict:
        r = await client.get("/api/logistica?plataforma=tiktok")
        return next(x for x in r.json() if x["id"] == lid)

    row = await _linha()
    assert row["status_plataforma"] == "Reembolso solicitado"
    assert row["acao_match"] is True
    # Regra do estado sem ação e sem Monitorar → resolvido e não monitorado:
    # o painel esconde (só no "Mostrar tudo"), mesmo estando em "Problemas".
    assert row["acao_resolvido"] is True
    assert row["acao_monitorar"] is False

    # Monitorar na regra DESSE estado → volta pro painel.
    r = await client.patch(f"/api/logistica/status/{sid}", json={"monitoramento": True})
    assert r.status_code == 200, r.text
    row = await _linha()
    assert row["acao_monitorar"] is True


@pytest.mark.asyncio
async def test_lista_traz_o_ticket_da_aba_chamados_sem_protocolo(
    client: AsyncClient, db: AsyncSession, admin: User, auth_as: Callable[[User | None], None]
):
    """Caso real 17/09 (Amazon 291365): o SAFE-T é aberto na mão e a Amazon não
    tem API; a Devoluções cria o ticket na aba Chamados sem protocolo e a
    Logística mostrava "—". Agora a linha traz o ticket (`chamado_aba`): aberto
    sem nº = pendente; com nº = aberto; prefere o aberto ao encerrado; pedido
    sem ticket = None."""
    from datetime import UTC, datetime

    from app.models import Chamado

    auth_as(admin)

    async def _linha(pedido: str, plataforma: str, marketplace: str) -> str:
        r = await client.post(
            "/api/logistica",
            json={
                "data": "2026-08-19",
                "pedido_bling": pedido,
                "pedido_marketplace": marketplace,
                "plataforma": plataforma,
                "conta": "kfa",
                "meli_status": {"order_status": "Shipped"},
                "status_bling": "Problemas",
            },
        )
        assert r.status_code == 201, r.text
        return r.json()["id"]

    pendente = await _linha("291365", "Amazon", "702-9900278-1982616")
    com_numero = await _linha("291366", "Amazon", "702-0000000-0000001")
    sem_ticket = await _linha("291367", "Amazon", "702-0000000-0000002")
    db.add_all([
        # encerrado velho + aberto novo sem nº → vale o aberto
        Chamado(pedido_bling="291365", plataforma="amazon", conta="kfa", origem="logistica",
                canal="manual", chamado="21878808451", resolvido=True,
                created_at=datetime(2026, 8, 1, tzinfo=UTC)),
        Chamado(pedido_bling="291365", plataforma="amazon", conta="kfa", origem="devolucao",
                canal="manual", data=datetime(2026, 9, 9, tzinfo=UTC).date(),
                observacao="Aberto automaticamente pela devolução — motivo: Não recebido"),
        Chamado(pedido_bling="291366", plataforma="amazon", conta="kfa", origem="devolucao",
                canal="manual", chamado="52020-49750-0878840"),
    ])
    await db.commit()

    r = await client.get("/api/logistica?plataforma=amazon")
    assert r.status_code == 200, r.text
    por_id = {x["id"]: x for x in r.json()}

    t = por_id[pendente]["chamado_aba"]
    assert t["chamado"] is None and t["resolvido"] is False
    assert t["origem"] == "devolucao" and t["canal"] == "manual" and t["data"] == "2026-09-09"
    assert por_id[pendente]["chamado"] is None  # a linha continua sem protocolo

    t = por_id[com_numero]["chamado_aba"]
    assert t["chamado"] == "52020-49750-0878840" and t["resolvido"] is False

    assert por_id[sem_ticket]["chamado_aba"] is None

    # Resposta de uma linha só (PATCH) também carrega o ticket.
    r = await client.patch(f"/api/logistica/{pendente}", json={"observacao": "x"})
    assert r.status_code == 200, r.text
    assert r.json()["chamado_aba"]["origem"] == "devolucao"
