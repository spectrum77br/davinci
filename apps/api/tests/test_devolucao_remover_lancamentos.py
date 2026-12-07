"""Devoluções › lixeira da lista (M-566, 06/12/2026; pedido do dono, regra 18).

Sem a lixeira por peça na janela: caixinha em cada linha (PRODUTO) do painel e a
lixeira da barra remove o LANÇAMENTO das marcadas, pela rota de lote
POST /api/devolutions/remover-lancamentos (contrato da peça: services/excluir_varios).

Cobre: a régua "linha → lançamentos" (a da coluna Condição); o detalhe da janela
(só lê, nada sai: o "só conferir" usa a MESMA rota); cada linha pelas MESMAS travas
do remover de hoje (estoque conferindo, estorno não confirmado, equipe, permissão
de excluir); só sai o lançamento da linha marcada (o outro produto do pedido fica)
com o estorno de hoje; linha sem lançamento recusada e as outras seguem; 1.001
recusadas sem tentar nenhuma; a confirmação de hoje = a janela mostrou ESTE texto
(contrato da peça: `confirmados` + `vistos`); a linha continua no painel.

Bling FALSO (monkeypatch), sem rede. Só linhas criadas pelo próprio teste.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models import BlingOrder, Devolution, SituacaoBling, User, UserRole, UserStatus
from app.routers import devolutions as devolutions_router
from app.services import chamados_devolucao, logistica_bling
from app.services import devolucao_painel as contas
from app.services import devolution_stock_return as dsr
from app.services.excluir_varios import MOTIVO_LIMITE

pytestmark = pytest.mark.asyncio

URL = "/api/devolutions/remover-lancamentos"
AGUARDANDO = 83957
PERM = {"devolucoes": {"view": True, "edit": True, "delete": True}}
PERM_SEM_EXCLUIR = {"devolucoes": {"view": True, "edit": True, "delete": False}}


class _FakeBling:
    def __init__(self) -> None:
        self.estoque: list[dict] = []
        self.situacoes: list[tuple[int, int]] = []

    async def update_stock_by_id(self, pid, *, qty, operation, observacao="", **_kw):
        self.estoque.append({"pid": pid, "qty": qty, "op": operation})
        return {}

    async def update_order_situacao(self, bling_order_id: int, situacao_id: int) -> bool:
        self.situacoes.append((int(bling_order_id), int(situacao_id)))
        return True


@pytest.fixture
def bling(monkeypatch) -> _FakeBling:
    fake = _FakeBling()

    async def _client(_session):
        return fake

    async def _sem_disparo(_session, _ch, _dev):
        return None

    monkeypatch.setattr(dsr, "_get_bling_client", _client)
    monkeypatch.setattr(devolutions_router, "_get_bling_client", _client)
    monkeypatch.setattr(logistica_bling, "_bling_client", _client)
    monkeypatch.setattr(chamados_devolucao, "agendar_disparo", _sem_disparo)
    return fake


async def _pedido(db, numero: str, skus: list[str], *, loja: str = "77") -> None:
    if (await db.get(SituacaoBling, AGUARDANDO)) is None:
        db.add(SituacaoBling(id=AGUARDANDO, nome="Aguardando Devolução"))
    agora = datetime.now(UTC)
    for i, sku in enumerate(skus):
        db.add(
            BlingOrder(
                bling_id=int(numero) * 10 + i,
                numero=numero,
                numeroloja=f"MK{numero}",
                loja=loja,
                situacao=str(AGUARDANDO),
                item_index=i,
                item_codigo=sku,
                item_descricao=f"Produto {sku}",
                item_quantidade=1,
                data=agora - timedelta(days=6),
                aguardando_devolucao_data=(agora - timedelta(days=3)).date(),
            )
        )
    await db.commit()


async def _lancar(
    db, numero: str, sku: str, *, estoque: bool = True, pid: int = 555, **extra
) -> Devolution:
    row = Devolution(
        pedido_bling=numero,
        conta="Shopee Teste",
        sku=sku,
        produtos=f"Produto {sku}",
        condicao_produto="Usado",
        quantidade=1,
        devolver_estoque=estoque,
        data_devolvido_estoque=datetime.now(UTC) if estoque else None,
        estoque_mov_sku=f"{sku}.us" if estoque else None,
        estoque_mov_bling_id=pid if estoque else None,
        estoque_mov_action="entrada_existente" if estoque else None,
        estoque_mov_qty=1 if estoque else None,
        estoque_status="ok" if estoque else None,
        **extra,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return row


async def _existe(db, dev_id) -> bool:
    return (
        await db.execute(select(Devolution.id).where(Devolution.id == dev_id))
    ).scalar_one_or_none() is not None


async def _user(db, nome: str, *, perms: dict, equipes: list[int] | None = None) -> User:
    email = f"{nome}-{uuid4().hex[:6]}@davinci-test.com"
    u = User(
        open_id=f"email:{email}",
        email=email,
        name=nome,
        role=UserRole.USER,
        status=UserStatus.ACTIVE,
        permissions=perms,
        sales_teams=equipes,
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


async def _conferir(client, ids: list[str]) -> dict:
    r = await client.post(URL, json={"ids": ids, "so_conferir": True})
    assert r.status_code == 200, r.text
    return r.json()


def _corpo(ids: list[str], detalhes: dict) -> dict:
    """O que a tela manda (rotaDeLote da peça): as linhas, as que a janela mostrou
    (`confirmados`) e o texto que ela mostrou de cada uma (`vistos`). A recusada no
    "só conferir" não confirma."""
    vistos = {k: v["texto"] for k, v in detalhes.items() if isinstance(v, dict)}
    return {"ids": ids, "confirmados": [i for i in ids if i in vistos], "vistos": vistos}


async def _remover(client, ids: list[str], detalhes: dict) -> dict:
    r = await client.post(URL, json=_corpo(ids, detalhes))
    assert r.status_code == 200, r.text
    return r.json()


# ── A régua: os lançamentos de cada linha (pura) ─────────────────────────


async def test_lancamentos_do_produto_a_regua_da_coluna_condicao() -> None:
    f = contas.lancamentos_do_produto
    # Pedido de um produto só: leva todos (o kit que virou peças no lançamento).
    assert f("kit6", ["a", "b", "c"], ["kit6"]) == [0, 1, 2]
    # Dois produtos: só os do mesmo SKU; o outro produto nunca vai junto.
    assert f("b009.18", ["b009.18", "b009.24"], ["b009.18", "b009.24"]) == [0]
    assert f("B009.24", ["b009.18", "b009.24"], ["b009.18", "b009.24"]) == [1]
    # Kit "a+b" numa linha: cada peça.
    assert f("a+b", ["a", "b", "z"], ["a+b", "z"]) == [0, 1]
    # Peça solta (troca de SKU, não casa com produto nenhum): vai com o 1º produto.
    assert f("a001", ["a001", "x999"], ["b002", "a001"]) == [0, 1]
    assert f("b002", ["a001", "x999"], ["b002", "a001"]) == []
    # Linha sem lançamento do seu SKU: nada.
    assert f("c003", ["a001"], ["a001", "c003"]) == []


# ── A rota ───────────────────────────────────────────────────────────────


async def test_conferir_mostra_as_pecas_e_nao_remove_nada(client, db, make_user, auth_as, bling):
    auth_as(await make_user(permissions=PERM))
    await _pedido(db, "566001", ["b009.18", "b009.24"])
    lanc = await _lancar(db, "566001", "b009.18")

    out = await _conferir(client, ["566001|b009.18", "566001|b009.24"])
    d = out["detalhes"]["566001|b009.18"]
    assert [p["id"] for p in d["pecas"]] == [str(lanc.id)]
    assert d["pecas"][0]["condicao_produto"] == "Usado"
    # O texto da janela: a peça e o que acontece com o estoque (a nota de hoje).
    assert d["texto"] == "b009.18 (Usado): o estoque devolvido sai (1 un. de b009.18.us)"
    assert d["situacao_bling_nome"] == "Aguardando Devolução"
    assert d["outras_decidem"] is False and d["tem_chamado"] is False
    # A linha sem lançamento: o detalhe já diz que vai ser recusada.
    assert out["recusados"] == [
        {"id": "566001|b009.24", "nome": "566001|b009.24", "motivo": "Sem lançamento."}
    ]
    assert await _existe(db, lanc.id) and bling.estoque == []


async def test_marcar_um_produto_remove_so_o_lancamento_dele(client, db, make_user, auth_as, bling):
    """(c) Os 2 produtos lançados; marca 1: sai só aquele lançamento, com o estorno
    de hoje; o outro fica. A linha continua no painel, na etapa da régua."""
    auth_as(await make_user(permissions=PERM))
    await _pedido(db, "566002", ["b009.18", "b009.24"])
    um = await _lancar(db, "566002", "b009.18")
    outro = await _lancar(db, "566002", "b009.24")

    ids = ["566002|b009.18"]
    det = (await _conferir(client, ids))["detalhes"]
    # O outro produto lançado decide a situação: o aviso de hoje ("recalculada").
    assert det["566002|b009.18"]["outras_decidem"] is True
    out = await _remover(client, ids, det)
    assert out["removidos"] == ids and out["recusados"] == []
    assert not await _existe(db, um.id)
    assert await _existe(db, outro.id)
    # A BAIXA de hoje (saída da mesma quantidade no mesmo produto).
    assert bling.estoque == [{"pid": 555, "qty": 1, "op": "S"}]
    assert out["notas"] and "estornad" in out["notas"][0]["motivo"].lower()

    painel = (await client.get("/api/devolucoes-painel")).json()["items"]
    linhas = {i["sku"]: i for i in painel if i["pedido_bling"] == "566002"}
    # A devolução e a linha NÃO são apagadas.
    assert set(linhas) == {"b009.18", "b009.24"}
    assert [x["id"] for x in linhas["b009.18"]["lancamentos"]] == [str(outro.id)]
    # Outro produto do pedido segue lançado (Usado): a etapa é Chegou (régua de sempre).
    assert linhas["b009.18"]["etapa"] == "chegou"


async def test_uma_lancada_e_uma_sem_lancamento(client, db, make_user, auth_as, bling):
    """(d) A 1ª sai; a 2ª é recusada com o motivo (a tela a mantém marcada)."""
    auth_as(await make_user(permissions=PERM))
    await _pedido(db, "566003", ["b009.18"])
    await _pedido(db, "566004", ["c001.ci"])
    lanc = await _lancar(db, "566003", "b009.18", estoque=False)

    ids = ["566003|b009.18", "566004|c001.ci"]
    det = (await _conferir(client, ids))["detalhes"]
    out = await _remover(client, ids, det)
    assert out["removidos"] == ["566003|b009.18"]
    assert out["recusados"] == [
        {"id": "566004|c001.ci", "nome": "566004|c001.ci", "motivo": "Sem lançamento."}
    ]
    assert not await _existe(db, lanc.id)
    # Sem movimento de estoque registrado: nada a estornar (como hoje).
    assert bling.estoque == []
    painel = (await client.get("/api/devolucoes-painel")).json()["items"]
    linha = next(i for i in painel if i["pedido_bling"] == "566003")
    assert linha["lancamentos"] == [] and linha["etapa"] == "aguardando"


async def test_estoque_conferindo_recusado_e_continua_lancado(
    client, db, make_user, auth_as, bling
):
    """A trava de hoje: com a entrada ainda conferindo, o remover espera."""
    auth_as(await make_user(permissions=PERM))
    await _pedido(db, "566005", ["b009.18"])
    await _pedido(db, "566006", ["b009.20"])
    preso = await _lancar(db, "566005", "b009.18")
    preso.estoque_status = dsr.ESTOQUE_CONFERINDO
    await db.commit()
    livre = await _lancar(db, "566006", "b009.20", estoque=False)

    ids = ["566005|b009.18", "566006|b009.20"]
    conf = await _conferir(client, ids)
    assert [r["id"] for r in conf["recusados"]] == ["566005|b009.18"]
    assert "conferindo" in conf["recusados"][0]["motivo"]
    # A tela manda as peças que a janela mostrou; a recusada vai sem peça.
    out = await _remover(client, ids, conf["detalhes"])
    assert out["removidos"] == ["566006|b009.20"]
    assert [r["id"] for r in out["recusados"]] == ["566005|b009.18"]
    assert "conferindo" in out["recusados"][0]["motivo"]
    assert await _existe(db, preso.id) and not await _existe(db, livre.id)
    assert bling.estoque == []


async def test_estorno_nao_confirmado_recusado(client, db, make_user, auth_as, bling):
    auth_as(await make_user(permissions=PERM))
    await _pedido(db, "566007", ["b009.18"])
    row = await _lancar(db, "566007", "b009.18")
    row.estoque_status = dsr.ESTOQUE_SEM_CONFIRMACAO
    row.estoque_erro = "O estorno pode ter saído: confira o extrato."
    await db.commit()

    ids = ["566007|b009.18"]
    r = await client.post(URL, json={"ids": ids, "confirmados": ids, "vistos": {ids[0]: "x"}})
    assert r.json()["recusados"][0]["motivo"] == "O estorno pode ter saído: confira o extrato."
    conf = await _conferir(client, ids)
    assert conf["detalhes"] == {}
    assert conf["recusados"][0]["motivo"] == "O estorno pode ter saído: confira o extrato."
    assert await _existe(db, row.id) and bling.estoque == []


async def test_sem_permissao_de_excluir_recusado(client, db, make_user, auth_as, bling):
    """(g) Quem hoje não remove lançamento: a rota recusa (403), nada sai."""
    auth_as(await make_user(permissions=PERM_SEM_EXCLUIR))
    await _pedido(db, "566008", ["b009.18"])
    row = await _lancar(db, "566008", "b009.18")
    ids = ["566008|b009.18"]
    texto = "b009.18 (Usado): o estoque devolvido sai (1 un. de b009.18.us)"
    corpo_ok = {"ids": ids, "confirmados": ids, "vistos": {ids[0]: texto}}
    for corpo in ({"ids": ids, "so_conferir": True}, corpo_ok):
        r = await client.post(URL, json=corpo)
        assert r.status_code == 403
        assert r.json()["detail"]["code"] == "forbidden"
    assert await _existe(db, row.id) and bling.estoque == []
    # O administrador passa (como na lixeira de hoje).
    auth_as(await make_user(role=UserRole.ADMIN))
    out = await client.post(URL, json=corpo_ok)
    assert out.json()["removidos"] == ids, out.text


async def test_mil_e_um_recusados_sem_tentar_nenhum(client, db, make_user, auth_as, bling):
    auth_as(await make_user(permissions=PERM))
    await _pedido(db, "566009", ["b009.18"])
    row = await _lancar(db, "566009", "b009.18")
    ids = ["566009|b009.18"] + [f"9{n:05d}|x" for n in range(1000)]
    det = (await _conferir(client, ids[:1]))["detalhes"]
    r = await client.post(URL, json=_corpo(ids, det))
    body = r.json()
    assert body["removidos"] == [] and len(body["recusados"]) == 1001
    assert {x["motivo"] for x in body["recusados"]} == {MOTIVO_LIMITE}
    assert await _existe(db, row.id) and bling.estoque == []
    # O "só conferir" com 1.001 também recusa tudo, sem conferir nenhuma.
    conf = await _conferir(client, ids)
    assert conf["detalhes"] == {} and len(conf["recusados"]) == 1001


async def test_sem_as_pecas_da_janela_ou_com_outra_peca_nao_remove(
    client, db, make_user, auth_as, bling
):
    """Só sai o que a janela mostrou: sem a janela (não confirmada), ou com peça
    lançada depois que a janela abriu (o texto mudou), a linha é recusada e nada
    sai."""
    auth_as(await make_user(permissions=PERM))
    await _pedido(db, "566010", ["kit2"])
    a = await _lancar(db, "566010", "a", estoque=False)
    ids = ["566010|kit2"]

    # Sem a janela: nem `confirmados`, nem o texto visto.
    for corpo in (
        {"ids": ids},
        {"ids": ids, "confirmados": ids},
        {"ids": ids, "vistos": {ids[0]: "x"}},
    ):
        r = (await client.post(URL, json=corpo)).json()
        assert r["recusados"][0]["motivo"] == "Confira na janela antes de remover.", corpo
    det = (await _conferir(client, ids))["detalhes"]
    b = await _lancar(db, "566010", "b", estoque=False)  # lançada com a janela aberta
    r = await _remover(client, ids, det)
    assert r["recusados"][0]["motivo"].startswith("O lançamento desta linha mudou")
    assert await _existe(db, a.id) and await _existe(db, b.id)

    # Kit lançado peça por peça num pedido de um produto: a linha leva as duas.
    det = (await _conferir(client, ids))["detalhes"]
    assert {p["sku"] for p in det[ids[0]]["pecas"]} == {"a", "b"}
    r = await _remover(client, ids, det)
    assert r["removidos"] == ids
    assert not await _existe(db, a.id) and not await _existe(db, b.id)


async def test_estoque_mudou_depois_da_janela_recusado(client, db, make_user, auth_as, bling):
    """A janela disse "o estoque devolvido sai"; o estorno saiu por outro caminho
    antes do clique: o texto de agora é outro, a linha é recusada e nada sai."""
    auth_as(await make_user(permissions=PERM))
    await _pedido(db, "566013", ["b009.18"])
    row = await _lancar(db, "566013", "b009.18")
    ids = ["566013|b009.18"]
    det = (await _conferir(client, ids))["detalhes"]
    row.estoque_mov_revertido_at = datetime.now(UTC)
    await db.commit()
    out = await _remover(client, ids, det)
    assert out["removidos"] == []
    assert out["recusados"][0]["motivo"].startswith("O lançamento desta linha mudou")
    assert await _existe(db, row.id) and bling.estoque == []
    # Abrindo de novo, a janela mostra o estado de agora e a linha sai.
    det2 = (await _conferir(client, ids))["detalhes"]
    assert "NÃO sai" in det2[ids[0]]["texto"]
    out = await _remover(client, ids, det2)
    assert out["removidos"] == ids and bling.estoque == []
    assert not await _existe(db, row.id)


async def test_dois_produtos_do_mesmo_pedido_marcados_saem_os_dois(
    client, db, make_user, auth_as, bling
):
    """As duas linhas do pedido marcadas: o texto de cada uma é só das peças dela,
    então a 2ª não muda quando a 1ª sai — cada uma pelo remover de hoje, com o
    estorno de cada peça."""
    auth_as(await make_user(permissions=PERM))
    await _pedido(db, "566014", ["b009.18", "b009.24"])
    um = await _lancar(db, "566014", "b009.18")
    outro = await _lancar(db, "566014", "b009.24", pid=556)
    ids = ["566014|b009.18", "566014|b009.24"]
    det = (await _conferir(client, ids))["detalhes"]
    out = await _remover(client, ids, det)
    assert out["removidos"] == ids and out["recusados"] == []
    assert not await _existe(db, um.id) and not await _existe(db, outro.id)
    assert sorted(m["pid"] for m in bling.estoque) == [555, 556]
    painel = (await client.get("/api/devolucoes-painel")).json()["items"]
    linhas = [i for i in painel if i["pedido_bling"] == "566014"]
    # As linhas continuam no painel, sem lançamento: voltam a Aguardando.
    assert len(linhas) == 2
    assert all(i["lancamentos"] == [] and i["etapa"] == "aguardando" for i in linhas)


async def test_pedido_de_outra_equipe_recusado(client, db, make_user, auth_as, bling):
    """A cerca de hoje: quem é de uma equipe não remove o que é de loja de outra."""
    await _pedido(db, "566011", ["b009.18"], loja="9109")
    row = await _lancar(db, "566011", "b009.18")
    auth_as(await _user(db, "equipe", perms=PERM, equipes=[104]))
    ids = ["566011|b009.18"]
    conf = await _conferir(client, ids)
    assert conf["detalhes"] == {}
    assert "outra equipe" in conf["recusados"][0]["motivo"]
    r = await client.post(URL, json={"ids": ids, "confirmados": ids, "vistos": {ids[0]: "x"}})
    assert "outra equipe" in r.json()["recusados"][0]["motivo"]
    assert await _existe(db, row.id) and bling.estoque == []


async def test_delete_de_hoje_continua_igual(client, db, make_user, auth_as, bling):
    """O DELETE /{id} (a lixeira do chamado e quem chama direto) segue o mesmo."""
    auth_as(await make_user(permissions=PERM))
    await _pedido(db, "566012", ["b009.18"])
    row = await _lancar(db, "566012", "b009.18")
    r = await client.delete(f"/api/devolutions/{row.id}")
    assert r.status_code == 200, r.text
    assert r.json()["estoque_estornado"] is True
    assert bling.estoque == [{"pid": 555, "qty": 1, "op": "S"}]
    assert not await _existe(db, row.id)
    assert (await client.delete(f"/api/devolutions/{row.id}")).status_code == 404
