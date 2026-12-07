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


async def test_lancamentos_por_produto_a_regua_da_coluna_condicao() -> None:
    f = contas.lancamentos_por_produto

    def lanc(*skus: str) -> list[tuple[str, int]]:
        return [(s, 1) for s in skus]

    # Pedido de um produto só: leva todos (o kit que virou peças no lançamento).
    assert f([("kit6", [])], lanc("a", "b", "c")) == {"kit6": [0, 1, 2]}
    # O mesmo SKU em duas linhas do pedido é um produto só.
    assert f([("b009.18", ["b009.18"]), ("B009.18", ["b009.18"])], lanc("b009.18")) == {
        "b009.18": [0]
    }
    # Dois produtos: só os do mesmo SKU; o outro produto nunca vai junto.
    dois = [("b009.18", ["b009.18"]), ("b009.24", ["b009.24"])]
    assert f(dois, lanc("b009.18", "b009.24")) == {"b009.18": [0], "b009.24": [1]}
    # Kit "a+b" numa linha: cada peça.
    assert f([("a+b", ["a", "b"]), ("z", ["z"])], lanc("a", "b", "z")) == {"a+b": [0, 1], "z": [2]}
    # Mala de vários tamanhos (a janela abre b079.14.20.24 em b079.14/.20/.24): cada
    # peça com o SEU produto (revisão de 07/12: antes tudo ia para o menor SKU).
    malas = [
        ("b079.14.20.24", ["b079.14", "b079.20", "b079.24"]),
        ("b097.16.20.24", ["b097.16", "b097.20", "b097.24"]),
    ]
    pecas = lanc("b079.14", "b097.16", "b079.20", "b097.20", "b079.24", "b097.24")
    assert f(malas, pecas) == {"b079.14.20.24": [0, 2, 4], "b097.16.20.24": [1, 3, 5]}
    # Produto simples + mala de vários tamanhos (pedido 307642).
    assert f(
        [("b014.18", ["b014.18"]), ("b017.12.18", ["b017.12", "b017.18"])],
        lanc("b017.12", "b014.18", "b017.18"),
    ) == {"b014.18": [1], "b017.12.18": [0, 2]}
    # A peça que dois produtos têm (o fone de dois kits de celular): uma para cada,
    # na ordem do SKU — nenhum leva o fone do outro.
    fones = [
        ("dg054.sp+a001.sp", ["dg054.sp", "a001.sp"]),
        ("dg053.sp+a001.sp", ["dg053.sp", "a001.sp"]),
    ]
    assert f(fones, lanc("a001.sp", "dg053.sp", "a001.sp", "dg054.sp")) == {
        "dg053.sp+a001.sp": [0, 1],
        "dg054.sp+a001.sp": [2, 3],
    }
    # O fone vai com o celular lançado: o do kit dg054 não muda de linha quando o
    # kit dg053 sai.
    assert f(fones, lanc("a001.sp", "dg054.sp")) == {
        "dg053.sp+a001.sp": [],
        "dg054.sp+a001.sp": [0, 1],
    }
    # A b056.24 avulsa e a do kit b056.18.24 (302146): quantidade conta; passou das
    # unidades, fica com o primeiro.
    b056 = [("b056.24", ["b056.24", "b056.24"]), ("b056.18.24", ["b056.18", "b056.24"])]
    assert f(b056, lanc("b056.24", "b056.24", "b056.24", "b056.24")) == {
        "b056.18.24": [0, 3],
        "b056.24": [1, 2],
    }
    assert f(b056, [("b056.24", 2), ("b056.24", 1)]) == {"b056.18.24": [0], "b056.24": [1]}
    # O SKU da venda inteiro também casa (lançamento sem abrir).
    assert f(malas, lanc("b097.16.20.24")) == {"b079.14.20.24": [], "b097.16.20.24": [0]}
    # Peça solta (troca de SKU, não casa com produto nenhum): vai com o 1º produto.
    assert f([("b002", ["b002"]), ("a001", ["a001"])], lanc("a001", "x999")) == {
        "a001": [0, 1],
        "b002": [],
    }
    # Linha sem lançamento do seu produto: nada.
    assert f([("a001", ["a001"]), ("c003", ["c003"])], lanc("a001"))["c003"] == []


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


# ── Revisão de 07/12: o produto aberto como a janela abre ────────────────
# A régua só abria o kit "a+b": a mala de vários tamanhos (b079.14.20.24 → b079.14,
# .20, .24) e a composição do kit do Bling ficavam "soltas" e iam TODAS para a linha
# de menor SKU — marcar um produto tirava (e estornava) os lançamentos do outro.


async def _painel_do_pedido(client, numero: str) -> dict[str, dict]:
    painel = (await client.get("/api/devolucoes-painel")).json()["items"]
    return {i["sku"]: i for i in painel if i["pedido_bling"] == numero}


async def test_mala_de_varios_tamanhos_marcar_um_produto_tira_so_as_pecas_dele(
    client, db, make_user, auth_as, bling
):
    """b079.14.20.24 + b097.16.20.24 lançados peça por peça (6 lançamentos): marcar
    só a b079 tira as 3 peças dela (3 estornos); a b097 fica, com a lixeira dela."""
    auth_as(await make_user(permissions=PERM))
    await _pedido(db, "566020", ["b079.14.20.24", "b097.16.20.24"])
    b079, b097 = [], []
    for k, t in enumerate((14, 20, 24)):
        b079.append(await _lancar(db, "566020", f"b079.{t}", pid=600 + k))
    for k, t in enumerate((16, 20, 24)):
        b097.append(await _lancar(db, "566020", f"b097.{t}", pid=700 + k))
    l79, l97 = "566020|b079.14.20.24", "566020|b097.16.20.24"

    conf = await _conferir(client, [l79, l97])
    assert conf["recusados"] == []
    assert [p["id"] for p in conf["detalhes"][l79]["pecas"]] == [str(x.id) for x in b079]
    assert [p["id"] for p in conf["detalhes"][l97]["pecas"]] == [str(x.id) for x in b097]
    assert conf["detalhes"][l79]["texto"].startswith("3 peças — b079.14 (Usado)")
    assert "b097" not in conf["detalhes"][l79]["texto"]
    # A coluna Condição de cada linha mostra o que a lixeira dela tira.
    linhas = await _painel_do_pedido(client, "566020")
    assert linhas["b079.14.20.24"]["lancamentos_da_linha"] == [str(x.id) for x in b079]
    assert linhas["b097.16.20.24"]["lancamentos_da_linha"] == [str(x.id) for x in b097]

    det = (await _conferir(client, [l79]))["detalhes"]
    out = await _remover(client, [l79], det)
    assert out["removidos"] == [l79] and out["recusados"] == []
    assert sorted(m["pid"] for m in bling.estoque) == [600, 601, 602]
    assert [await _existe(db, x.id) for x in b079] == [False] * 3
    assert [await _existe(db, x.id) for x in b097] == [True] * 3
    linhas = await _painel_do_pedido(client, "566020")
    assert linhas["b079.14.20.24"]["lancamentos_da_linha"] == []
    assert linhas["b097.16.20.24"]["lancamentos_da_linha"] == [str(x.id) for x in b097]

    # A linha da b097 tem a lixeira dela (antes: "Sem lançamento.").
    det = (await _conferir(client, [l97]))["detalhes"]
    out = await _remover(client, [l97], det)
    assert out["removidos"] == [l97]
    assert sorted(m["pid"] for m in bling.estoque) == [600, 601, 602, 700, 701, 702]
    assert [await _existe(db, x.id) for x in b097] == [False] * 3


async def test_produto_simples_e_mala_de_varios_tamanhos_no_mesmo_pedido(
    client, db, make_user, auth_as, bling
):
    """O formato do 307642 (b014.18 + b017.12.18): a linha b014.18 tira só a b014.18;
    as b017.12 e b017.18 são da outra linha."""
    auth_as(await make_user(permissions=PERM))
    await _pedido(db, "566021", ["b014.18", "b017.12.18"])
    l12 = await _lancar(db, "566021", "b017.12", pid=801)
    l14 = await _lancar(db, "566021", "b014.18", pid=800)
    l18 = await _lancar(db, "566021", "b017.18", pid=802)
    simples, kit = "566021|b014.18", "566021|b017.12.18"
    conf = await _conferir(client, [simples, kit])
    assert [p["id"] for p in conf["detalhes"][simples]["pecas"]] == [str(l14.id)]
    assert [p["id"] for p in conf["detalhes"][kit]["pecas"]] == [str(l12.id), str(l18.id)]

    out = await _remover(client, [simples], {simples: conf["detalhes"][simples]})
    assert out["removidos"] == [simples]
    assert bling.estoque == [{"pid": 800, "qty": 1, "op": "S"}]
    assert not await _existe(db, l14.id)
    assert await _existe(db, l12.id) and await _existe(db, l18.id)


async def test_kit_do_bling_e_fone_de_dois_kits_a_coluna_e_a_lixeira_batem(
    client, db, make_user, auth_as, bling
):
    """A composição do kit do Bling (k566 → b566.10 + a566) abre como na janela; o
    fone a001 que dois kits de celular têm vai um para cada. O painel (coluna
    Condição) e a lixeira dizem as MESMAS peças em cada linha, e marcar uma linha
    não leva peça da outra."""
    from app.models import BlingKitComponent, Product

    dono = await make_user(permissions=PERM)
    auth_as(dono)
    kit, b566, a566 = 756600001, 756600002, 756600003
    db.add_all(
        [
            Product(
                user_id=dono.id,
                sku="k566",
                name="Kit 566",
                bling_product_id=kit,
                formato="E",
                situacao="A",
            ),
            Product(
                user_id=dono.id,
                sku="b566.10",
                name="Mala 566",
                bling_product_id=b566,
                formato="S",
                situacao="A",
            ),
            Product(
                user_id=dono.id,
                sku="a566",
                name="Alça 566",
                bling_product_id=a566,
                formato="S",
                situacao="A",
            ),
            BlingKitComponent(
                kit_bling_product_id=kit, component_bling_product_id=b566, quantidade=1
            ),
            BlingKitComponent(
                kit_bling_product_id=kit, component_bling_product_id=a566, quantidade=1
            ),
        ]
    )
    await db.commit()
    try:
        await _pedido(db, "566022", ["k566", "b009.18"])
        alca = await _lancar(db, "566022", "a566", estoque=False)
        mala = await _lancar(db, "566022", "b009.18", estoque=False)
        corpo = await _lancar(db, "566022", "b566.10", estoque=False)
        await _pedido(db, "566023", ["dg053.sp+a001.sp", "dg054.sp+a001.sp"])
        f1 = await _lancar(db, "566023", "a001.sp", estoque=False)
        c53 = await _lancar(db, "566023", "dg053.sp", estoque=False)
        f2 = await _lancar(db, "566023", "a001.sp", estoque=False)
        c54 = await _lancar(db, "566023", "dg054.sp", estoque=False)

        ids = [
            "566022|k566",
            "566022|b009.18",
            "566023|dg053.sp+a001.sp",
            "566023|dg054.sp+a001.sp",
        ]
        conf = await _conferir(client, ids)
        assert conf["recusados"] == []
        pecas = {i: [p["id"] for p in conf["detalhes"][i]["pecas"]] for i in ids}
        assert pecas == {
            "566022|k566": [str(alca.id), str(corpo.id)],
            "566022|b009.18": [str(mala.id)],
            "566023|dg053.sp+a001.sp": [str(f1.id), str(c53.id)],
            "566023|dg054.sp+a001.sp": [str(f2.id), str(c54.id)],
        }
        for numero in ("566022", "566023"):
            for sku, linha in (await _painel_do_pedido(client, numero)).items():
                assert linha["lancamentos_da_linha"] == pecas[f"{numero}|{sku}"], sku

        marcado = "566023|dg053.sp+a001.sp"
        out = await _remover(client, [marcado], {marcado: conf["detalhes"][marcado]})
        assert out["removidos"] == [marcado]
        assert [await _existe(db, x.id) for x in (f1, c53, f2, c54)] == [False, False, True, True]
        linhas = await _painel_do_pedido(client, "566023")
        assert linhas["dg054.sp+a001.sp"]["lancamentos_da_linha"] == [str(f2.id), str(c54.id)]
    finally:
        from sqlalchemy import delete

        await db.execute(
            delete(BlingKitComponent).where(BlingKitComponent.kit_bling_product_id == kit)
        )
        await db.commit()
