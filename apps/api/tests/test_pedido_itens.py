"""30/11/2026 — Pedidos 2: INCLUIR e TIRAR produto e MUDAR A SITUAÇÃO pela tela (servidor).

`services/pedido_itens.py`, `services/pedido_situacao_manual.py` e as rotas novas de
`routers/pedido_alteracoes.py` e `routers/pedido_situacoes.py`. O Bling é FALSO (o mesmo do
"Alterar", `tests/test_pedido_alteracoes.py`): nada sai daqui. O pedido é o 310854 (Em aberto,
2 kits: sinal e rosa); o produto que entra é o azul claro.

O que estes testes seguram:
- incluir: UM PUT com o item novo sem `id`, a R$ 0,01 por unidade, e o desconto do pedido subindo
  o mesmo tanto (o total fica); só com estoque para a quantidade; o pino `Aprovado` só na linha
  nova; recusa com o produto já no pedido, com a Margem em análise e com desconto em percentual;
- tirar: UM PUT sem a linha; nunca o último produto; o espelho sem a linha e cada linha que
  ficou com o SEU pino; o aviso quando as parcelas deixam de somar o total;
- as travas do "Alterar" valem nos dois (situação, nota, erro do Bling, a chave da tela);
- situação: só os destinos ATIVOS do quadro, sem Aguardando Cancelamento; a situação lida na
  hora; UM PATCH; a linha do histórico com o login e a observação; o espelho acompanha.
"""

# ruff: noqa: F811 — `harry` e `_ambiente` são fixtures importadas do teste do "Alterar"
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import delete, select, text, update

from app.models import BlingOrder, NfFaturamento, SituacaoBling, UserRole
from app.models.pedido_situacao import (
    SITUACOES_DA_CARGA,
    TRANSICOES_INICIAIS,
    PedidoSituacaoHistorico,
    PedidoTransicao,
)
from app.services import pedido_alteracoes as svc
from app.services import pedido_itens
from app.services import pedido_situacao_historico as psh
from app.services import pedido_situacao_manual as manual
from tests.test_pedido_alteracoes import (  # noqa: F401 — `harry` e `_ambiente` são fixtures
    AZUL_CLARO,
    BLING_ID,
    ESPELHO_ANTES,
    NOME,
    NUMERO,
    PID,
    ROSA,
    SINAL,
    URL,
    BlingFalso,
    _ambiente,
    _espelho,
    _http,
    _ligar,
    _linhas,
    _pedido,
    _produtos,
    _sem_bling_no_texto,
    _trocar,
    harry,
)


class Bling(BlingFalso):
    """O falso do "Alterar" mais a troca de situação: `falha_patch` None | "4xx" | "timeout"
    (não aplicou) | "timeout_aplica". A troca aceita grava o histórico, como o cliente real."""

    falha_patch: str | None = None

    async def update_order_situacao(self, bling_id, situacao_id, *, robo=None, observacao=None):
        self.chamadas.append(("PATCH", situacao_id))
        if self.falha_patch == "4xx":
            raise _http(
                400,
                '{"error":{"type":"VALIDATION_ERROR","fields":[{"code":3,'
                '"msg":"Estoque insuficiente para lançar"}]}}',
            )
        if self.falha_patch == "timeout":
            raise httpx.ReadTimeout("sem resposta")
        self.order["situacao"] = {**self.order["situacao"], "id": int(situacao_id)}
        await psh.registrar_troca_davinci(
            int(bling_id), int(situacao_id), robo=robo, observacao=observacao
        )
        if self.falha_patch == "timeout_aplica":
            raise httpx.ReadTimeout("sem resposta")
        return True


@pytest_asyncio.fixture(autouse=True)
async def _limpo(db):
    psh.limpar_memoria()
    await db.execute(
        text(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_bling_orders_bling_id_item_index "
            "ON bling_orders (bling_id, item_index)"
        )
    )
    await db.commit()
    yield
    psh.limpar_memoria()
    await db.rollback()
    await db.execute(delete(BlingOrder).where(BlingOrder.bling_id == BLING_ID))
    await db.commit()


@pytest_asyncio.fixture
async def quadro(db):
    """As situações e as transições da carga (o conftest não tem a carga)."""
    for sid, nome in SITUACOES_DA_CARGA.items():
        await db.merge(SituacaoBling(id=sid, nome=nome, ativo=True))
    await db.commit()
    for o, d, ec, ee, le, at in TRANSICOES_INICIAIS:
        db.add(
            PedidoTransicao(
                origem_situacao_id=o,
                destino_situacao_id=d,
                estornar_contas=ec,
                estornar_estoque=ee,
                lancar_estoque=le,
                ativa=at,
            )
        )
    await db.commit()


async def _cenario(db, monkeypatch, dono, *, situacao="6", bling_situacao=6, nota=0) -> Bling:
    await _pedido(db, situacao=situacao)
    await _produtos(db, dono)
    return _ligar(monkeypatch, Bling(situacao=bling_situacao, nota=nota))


async def _incluir(client, *, sku=AZUL_CLARO, quantidade=1, chave=None):
    return await client.post(
        f"{URL}/incluir-produto",
        json={"sku": sku, "quantidade": quantidade},
        headers={"Idempotency-Key": chave or str(uuid.uuid4())},
    )


async def _tirar(client, *, sku=ROSA, chave=None):
    return await client.post(
        f"{URL}/remover-produto",
        json={"sku": sku},
        headers={"Idempotency-Key": chave or str(uuid.uuid4())},
    )


async def _mudar(client, *, de=6, para=15, observacao=None):
    return await client.post(
        f"{URL}/situacao", json={"de": de, "para": para, "observacao": observacao}
    )


# ─────────────── incluir ───────────────


async def test_incluir_ok_entra_a_um_centavo_e_o_total_fica(
    client, db, harry, monkeypatch, _ambiente
):
    bling = await _cenario(db, monkeypatch, harry)
    total_antes = bling.order["total"]

    r = await _incluir(client, quantidade=2)

    assert r.status_code == 201, r.text
    corpo = r.json()
    a = corpo["alteracao"]
    assert a["usuario"] == "harry potter"
    assert a["tipo"] == "produto_incluido"
    assert a["texto"] == f"Produto incluído: {NOME[AZUL_CLARO]} ({AZUL_CLARO}) × 2"
    assert (a["sku_antes"], a["sku_depois"], a["nome_depois"]) == (
        None,
        AZUL_CLARO,
        NOME[AZUL_CLARO],
    )
    assert corpo["aviso"] is None
    assert corpo["alteracoes"] == [a] and corpo["pode_alterar"] is True

    # No Bling: o produto (o estoque), o pedido, UM PUT e a releitura. Nenhuma troca de situação.
    assert [c[0] for c in bling.chamadas] == ["PRODUTO", "GET", "PUT", "GET"]
    (body,) = bling.puts()
    assert [i["codigo"] for i in body["itens"]] == [SINAL, ROSA, AZUL_CLARO]
    assert [i.get("id") for i in body["itens"]] == [500, 501, None]  # os de antes ficam como são
    novo = body["itens"][2]
    assert (novo["quantidade"], novo["valor"], novo["produto"]) == (
        2,
        0.01,
        {"id": PID[AZUL_CLARO]},
    )
    assert body["desconto"] == {"valor": 3.02, "unidade": "REAL"}
    assert f"INCLUIDO {AZUL_CLARO} - Pedidos 2/harry potter" in body["observacoes"]
    assert body["observacoes"].endswith("obs antiga do pedido")
    assert bling.order["total"] == total_antes

    # O espelho: a linha nova com o pino Aprovado; as outras como estavam.
    assert await _espelho(db) == [
        *ESPELHO_ANTES,
        (2, "6", AZUL_CLARO, 2, Decimal("0.01"), "Aprovado"),
    ]
    por = await db.scalar(
        select(BlingOrder.aprovado_por).where(BlingOrder.item_codigo == AZUL_CLARO)
    )
    assert por == harry.id
    (linha,) = await _linhas(db)
    assert linha.dados["quantidade"] == 2 and linha.dados["aviso"] is None
    assert _ambiente == [BLING_ID]

    g = (await client.get(f"{URL}/alteracoes")).json()
    assert g["acoes"] == ["trocar", "incluir", "remover"]
    assert g["alteracoes"] == [a]


async def test_incluir_sem_estoque_para_a_quantidade_recusa_sem_put(client, db, harry, monkeypatch):
    bling = await _cenario(db, monkeypatch, harry)
    bling.produtos[AZUL_CLARO]["stock"] = 1

    r = await _incluir(client, quantidade=2)

    assert r.status_code == 409
    assert r.json()["detail"] == {"code": "sem_estoque", "message": svc.TEXTOS["sem_estoque"]}
    assert [c[0] for c in bling.chamadas] == ["PRODUTO"]
    assert await _linhas(db) == [] and await _espelho(db) == ESPELHO_ANTES
    # Com 1 unidade passa.
    assert (await _incluir(client, quantidade=1)).status_code == 201


async def test_incluir_sem_leitura_do_estoque_recusa(client, db, harry, monkeypatch):
    bling = await _cenario(db, monkeypatch, harry)
    bling.produtos[AZUL_CLARO]["stock"] = None
    r = await _incluir(client)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "estoque_sem_leitura"
    assert bling.puts() == []


@pytest.mark.parametrize(
    ("arruma", "code"),
    [
        ("ja_no_pedido", "ja_no_pedido"),
        ("pino", "margem_em_analise"),
        ("inativo", "produto_invalido"),
    ],
)
async def test_incluir_recusa_no_banco_sem_chamar_o_bling(
    client, db, harry, monkeypatch, arruma, code
):
    bling = await _cenario(db, monkeypatch, harry)
    sku = AZUL_CLARO
    if arruma == "ja_no_pedido":
        sku = ROSA
    elif arruma == "pino":
        await db.execute(
            update(BlingOrder).where(BlingOrder.item_codigo == SINAL).values(status="Pendente")
        )
        await db.commit()
    else:
        sku = "nao.existe.24"

    r = await _incluir(client, sku=sku)

    assert r.status_code == 409 and r.json()["detail"]["code"] == code
    _sem_bling_no_texto(r)
    assert bling.chamadas == []
    assert await _linhas(db) == []


async def test_incluir_com_desconto_em_percentual_recusa_sem_put(client, db, harry, monkeypatch):
    bling = await _cenario(db, monkeypatch, harry)
    bling.order["desconto"] = {"valor": 5, "unidade": "PERCENTUAL"}
    r = await _incluir(client)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "desconto_percentual"
    assert bling.puts() == []
    assert await _linhas(db) == [] and await _espelho(db) == ESPELHO_ANTES


@pytest.mark.parametrize(
    ("bling_situacao", "nota", "code"),
    [(15, 0, "situacao_nao_permite"), (6, 777, "tem_nota")],
)
async def test_incluir_e_tirar_respeitam_a_situacao_e_a_nota_lidas_na_hora(
    client, db, harry, monkeypatch, bling_situacao, nota, code
):
    bling = await _cenario(db, monkeypatch, harry, bling_situacao=bling_situacao, nota=nota)
    for r in (await _incluir(client), await _tirar(client)):
        assert r.status_code == 409 and r.json()["detail"]["code"] == code
        _sem_bling_no_texto(r)
    assert bling.puts() == []
    assert await _linhas(db) == [] and await _espelho(db) == ESPELHO_ANTES


async def test_situacao_do_espelho_que_nao_permite_nem_chama_o_bling(
    client, db, harry, monkeypatch
):
    bling = await _cenario(db, monkeypatch, harry, situacao="15", bling_situacao=15)
    for r in (await _incluir(client), await _tirar(client)):
        assert r.status_code == 409 and r.json()["detail"]["code"] == "situacao_nao_permite"
    assert bling.chamadas == []


async def test_nota_em_emissao_recusa_incluir_e_tirar(client, db, harry, monkeypatch):
    bling = await _cenario(db, monkeypatch, harry)
    db.add(NfFaturamento(pedido_bling=NUMERO, status_faturamento="processando"))
    await db.commit()
    for r in (await _incluir(client), await _tirar(client)):
        assert r.status_code == 409 and r.json()["detail"]["code"] == "nota_na_fila"
    assert bling.chamadas == []


async def test_put_recusado_nao_grava_nada_e_diz_o_motivo(client, db, harry, monkeypatch):
    bling = await _cenario(db, monkeypatch, harry)
    bling.falha_put = "4xx"
    for r in (await _incluir(client), await _tirar(client)):
        assert r.status_code == 409
        d = r.json()["detail"]
        assert d["code"] == "alteracao_recusada"
        assert "Estoque insuficiente do produto" in d["message"]
        assert d["message"].endswith("Nada mudou no pedido.")
        _sem_bling_no_texto(r)
    assert len(bling.puts()) == 2  # um por clique, nunca repetido
    assert await _linhas(db) == [] and await _espelho(db) == ESPELHO_ANTES


async def test_put_sem_resposta_os_gets_decidem(client, db, harry, monkeypatch):
    bling = await _cenario(db, monkeypatch, harry)
    bling.falha_put = "timeout"  # não aplicou
    r = await _incluir(client)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "indisponivel"
    assert await _linhas(db) == []

    bling.falha_put = "timeout_aplica"  # aplicou e não respondeu: o GET vê o produto lá
    r = await _incluir(client)
    assert r.status_code == 201, r.text
    assert len(bling.puts()) == 2
    assert [x[2] for x in await _espelho(db)] == [SINAL, ROSA, AZUL_CLARO]

    bling.falha_put = "timeout_aplica"
    r = await _tirar(client, sku=AZUL_CLARO)
    assert r.status_code == 201, r.text
    assert [x[2] for x in await _espelho(db)] == [SINAL, ROSA]


async def test_put_sem_resposta_e_sem_leitura_fica_incerto(client, db, harry, monkeypatch):
    bling = await _cenario(db, monkeypatch, harry)
    bling.falha_put = "timeout_aplica"

    async def _depois_do_put():
        if bling.puts():
            raise httpx.ReadTimeout("sem leitura")

    bling.antes_do_get = _depois_do_put
    r = await _tirar(client)
    assert r.status_code == 409
    assert r.json()["detail"] == {"code": "incerto", "message": pedido_itens.TEXTOS["incerto"]}
    assert await _linhas(db) == []


async def test_a_mesma_chave_devolve_a_mesma_alteracao(client, db, harry, monkeypatch):
    bling = await _cenario(db, monkeypatch, harry)
    chave = str(uuid.uuid4())
    r1 = await _incluir(client, chave=chave)
    r2 = await _incluir(client, chave=chave)
    assert r1.status_code == r2.status_code == 201
    assert r1.json()["alteracao"]["id"] == r2.json()["alteracao"]["id"]
    assert len(bling.puts()) == 1
    # A mesma chave com outro corpo, ou em outra ação: recusa.
    r3 = await _incluir(client, chave=chave, quantidade=3)
    r4 = await _tirar(client, sku=AZUL_CLARO, chave=chave)
    for r in (r3, r4):
        assert r.status_code == 409 and r.json()["detail"]["code"] == "idempotency_conflito"
    assert len(bling.puts()) == 1


async def test_sem_chave_da_tela_e_quantidade_fora_dao_422(client, db, harry, monkeypatch):
    bling = await _cenario(db, monkeypatch, harry)
    r = await client.post(f"{URL}/incluir-produto", json={"sku": AZUL_CLARO, "quantidade": 1})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "idempotency_key"
    r = await client.post(f"{URL}/remover-produto", json={"sku": ROSA})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "idempotency_key"
    for quantidade in (0, 100):
        assert (await _incluir(client, quantidade=quantidade)).status_code == 422
    assert bling.chamadas == []


# ─────────────── a troca (M-180) também só com estoque ───────────────


@pytest.mark.parametrize(
    ("saldo", "code"),
    [(0, "sem_estoque"), (None, "estoque_sem_leitura"), ("x", "estoque_sem_leitura")],
)
async def test_trocar_so_com_estoque_do_produto_novo(client, db, harry, monkeypatch, saldo, code):
    """30/11/2026 (P-185): o "Trocar por" da tela já escondia quem não tem estoque; o servidor
    confere de novo, com o saldo lido na hora, antes de qualquer PUT."""
    bling = await _cenario(db, monkeypatch, harry)
    bling.produtos[AZUL_CLARO]["stock"] = saldo

    r = await _trocar(client)

    assert r.status_code == 409
    assert r.json()["detail"] == {"code": code, "message": svc.TEXTOS[code]}
    _sem_bling_no_texto(r)
    assert bling.puts() == []
    assert await _linhas(db) == [] and await _espelho(db) == ESPELHO_ANTES
    # Com 1 no estoque (a quantidade da linha) a troca passa.
    bling.produtos[AZUL_CLARO]["stock"] = 1
    assert (await _trocar(client)).status_code == 201


# ─────────────── tirar ───────────────


async def test_tirar_ok_sai_a_linha_e_o_total_cai(client, db, harry, monkeypatch, _ambiente):
    bling = await _cenario(db, monkeypatch, harry)

    r = await _tirar(client)

    assert r.status_code == 201, r.text
    corpo = r.json()
    a = corpo["alteracao"]
    assert a["tipo"] == "produto_removido"
    assert a["texto"] == f"Produto retirado: {NOME[ROSA]} ({ROSA})"
    assert (a["sku_antes"], a["nome_antes"], a["sku_depois"]) == (ROSA, NOME[ROSA], None)
    assert corpo["aviso"] is None  # este pedido não tem parcelas

    assert [c[0] for c in bling.chamadas] == ["GET", "PUT", "GET"]
    (body,) = bling.puts()
    assert [(i["codigo"], i["id"]) for i in body["itens"]] == [(SINAL, 500)]
    assert body["desconto"] == {"valor": 3.0, "unidade": "REAL"}
    assert f"RETIRADO {ROSA} - Pedidos 2/harry potter" in body["observacoes"]
    assert bling.order["total"] == 675.88

    assert await _espelho(db) == [ESPELHO_ANTES[0]]
    (linha,) = await _linhas(db)
    assert linha.dados["total_antes"] == "1315.61" and linha.dados["total_depois"] == "675.88"
    assert linha.dados["valor"] == 639.73 and linha.dados["quantidade"] == 1
    assert _ambiente == [BLING_ID]


async def test_tirar_a_primeira_linha_nao_passa_o_pino_dela_para_a_que_ficou(
    client, db, harry, monkeypatch
):
    """A releitura grava por posição: a rosa sobe para a posição do sinal e fica com o SEU pino."""
    await _cenario(db, monkeypatch, harry)
    await db.execute(update(BlingOrder).where(BlingOrder.item_codigo == ROSA).values(status=None))
    await db.commit()
    rosa_id = await db.scalar(select(BlingOrder.id).where(BlingOrder.item_codigo == ROSA))

    r = await _tirar(client, sku=SINAL)

    assert r.status_code == 201, r.text
    assert await _espelho(db) == [(0, "6", ROSA, 1, Decimal("639.73"), None)]
    # A linha é a mesma (o id fica: o retrato da Margem aponta para ele).
    assert await db.scalar(select(BlingOrder.id).where(BlingOrder.item_codigo == ROSA)) == rosa_id


async def test_tirar_avisa_quando_as_parcelas_nao_somam_o_total(client, db, harry, monkeypatch):
    bling = await _cenario(db, monkeypatch, harry)
    bling.order["parcelas"] = [{"id": 1, "valor": 1315.61, "dataVencimento": "2026-12-30"}]

    r = await _tirar(client)

    assert r.status_code == 201, r.text
    aviso = r.json()["aviso"]
    assert "1315.61" in aviso and "675.88" in aviso and "parcelas" in aviso
    (body,) = bling.puts()
    assert body["parcelas"] == bling.order["parcelas"]  # as parcelas vão como estavam
    (linha,) = await _linhas(db)
    assert linha.dados["aviso"] == aviso


async def test_incluir_nao_avisa_com_as_parcelas_somando_o_total(client, db, harry, monkeypatch):
    bling = await _cenario(db, monkeypatch, harry)
    bling.order["parcelas"] = [{"id": 1, "valor": 1315.61, "dataVencimento": "2026-12-30"}]
    r = await _incluir(client)
    assert r.status_code == 201 and r.json()["aviso"] is None


async def test_nunca_tira_o_ultimo_produto(client, db, harry, monkeypatch):
    bling = await _cenario(db, monkeypatch, harry)
    assert (await _tirar(client, sku=ROSA)).status_code == 201
    chamadas = len(bling.chamadas)

    r = await _tirar(client, sku=SINAL)

    assert r.status_code == 409
    assert r.json()["detail"] == {
        "code": "ultimo_produto",
        "message": "O pedido não pode ficar sem produto.",
    }
    assert len(bling.chamadas) == chamadas  # nem chama
    assert [x[2] for x in await _espelho(db)] == [SINAL]


async def test_o_ultimo_produto_tambem_vale_no_pedido_lido_na_hora(client, db, harry, monkeypatch):
    """O espelho ainda tem 2 linhas, mas o pedido já só tem 1: recusa sem PUT."""
    bling = await _cenario(db, monkeypatch, harry)
    bling.order["itens"] = [bling.order["itens"][1]]
    r = await _tirar(client, sku=ROSA)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "ultimo_produto"
    assert bling.puts() == []


async def test_tirar_produto_que_nao_esta_no_pedido(client, db, harry, monkeypatch):
    bling = await _cenario(db, monkeypatch, harry)
    r = await _tirar(client, sku=AZUL_CLARO)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "item_nao_encontrado"
    assert bling.chamadas == []


async def test_quem_nao_ve_o_pedidos_2_nao_inclui_nem_tira(
    client, db, harry, make_user, auth_as, monkeypatch
):
    bling = await _cenario(db, monkeypatch, harry)
    auth_as(await make_user(role=UserRole.ADMIN, email="outro@davinci-test.com"))
    for r in (await _incluir(client), await _tirar(client), await _mudar(client)):
        assert r.status_code == 403 and r.json()["detail"] == {"code": "erp_sem_acesso"}
    assert bling.chamadas == []


# ─────────────── as peças puras ───────────────


def test_compensar_desconto():
    body = {"desconto": {"valor": 3.0, "unidade": "REAL"}}
    pedido_itens.compensar_desconto(body, Decimal("0.03"))
    assert body["desconto"] == {"valor": 3.03, "unidade": "REAL"}
    sem = {}
    pedido_itens.compensar_desconto(sem, Decimal("0.01"))
    assert sem["desconto"] == {"valor": 0.01, "unidade": "REAL"}
    zerado = {"desconto": {"valor": 0, "unidade": "PERCENTUAL"}}
    pedido_itens.compensar_desconto(zerado, Decimal("0.01"))
    assert zerado["desconto"] == {"valor": 0.01, "unidade": "REAL"}
    with pytest.raises(svc.AlteracaoRecusada) as e:
        pedido_itens.compensar_desconto(
            {"desconto": {"valor": 5, "unidade": "PERCENTUAL"}}, Decimal("0.01")
        )
    assert e.value.code == "desconto_percentual"


def test_aviso_de_valores():
    antes = {"total": 100.0}
    assert pedido_itens.aviso_de_valores({"total": 100.0}, antes, total_fica=True) is None
    assert "mudou" in pedido_itens.aviso_de_valores({"total": 100.01}, antes, total_fica=True)
    assert pedido_itens.aviso_de_valores({"total": 60.0}, antes, total_fica=False) is None
    com = {"total": 60.0, "parcelas": [{"valor": 50.0}, {"valor": 50.0}]}
    assert "parcelas" in pedido_itens.aviso_de_valores(com, antes, total_fica=False)
    assert "reler" in pedido_itens.aviso_de_valores(None, antes, total_fica=False)


# ─────────────── mudar a situação ───────────────


async def test_o_get_diz_para_onde_o_pedido_pode_ir(client, db, harry, monkeypatch, quadro):
    bling = await _cenario(db, monkeypatch, harry)

    g = (await client.get(f"{URL}/situacoes")).json()

    assert g["situacao"] == {"id": 6, "nome": "Em aberto"}
    assert g["pode_mudar"] is True and g["motivo"] is None
    ids = [d["id"] for d in g["destinos"]]
    # Do quadro: só as ATIVAS a partir de Em aberto (6 → 9 está desligada), sem Aguardando
    # Cancelamento (só o dono), A–Z.
    assert set(ids) == {12, 15, 21, 83953, 83962}
    assert [d["nome"] for d in g["destinos"]] == sorted(d["nome"] for d in g["destinos"])
    assert bling.chamadas == []  # só banco


async def test_mudar_ok_um_patch_o_historico_e_o_espelho(client, db, harry, monkeypatch, quadro):
    bling = await _cenario(db, monkeypatch, harry)

    r = await _mudar(client, para=83962, observacao="  cliente pediu para esperar  ")

    assert r.status_code == 200, r.text
    assert [c for c in bling.chamadas if c[0] != "GET"] == [("PATCH", 83962)]
    corpo = r.json()
    assert corpo["situacao"] == {"id": 83962, "nome": "Verificar Cancelamento"}
    assert [d["id"] for d in corpo["destinos"]] == [12]  # 83962 → Cancelado
    (t,) = corpo["trocas"]
    assert (t["de"]["id"], t["para"]["id"]) == (6, 83962)
    assert t["usuario"] == "harry potter"
    assert t["observacao"] == "cliente pediu para esperar"
    assert {x[1] for x in await _espelho(db)} == {"83962"}
    (h,) = (await db.execute(select(PedidoSituacaoHistorico))).scalars().all()
    assert h.usuario_id == harry.id and h.origem == "davinci" and h.fora_da_tabela is False


@pytest.mark.parametrize("para", [9, 83955, 6, 545902])
async def test_destino_fora_do_quadro_recusa_sem_patch(
    client, db, harry, monkeypatch, quadro, para
):
    """6 → 9 está desligada; 83955 é só do dono; 6 → 6 não é troca; 6 → 545902 não existe."""
    bling = await _cenario(db, monkeypatch, harry)
    r = await _mudar(client, para=para)
    assert r.status_code == 409
    assert r.json()["detail"] == {
        "code": "destino_invalido",
        "message": manual.TEXTOS["destino_invalido"],
    }
    assert bling.chamadas == []
    assert await _espelho(db) == ESPELHO_ANTES


async def test_situacao_que_mudou_desde_que_a_tela_abriu_recusa(
    client, db, harry, monkeypatch, quadro
):
    """A tela mostrava Em aberto; o pedido já está em Em digitação: recusa e o espelho acompanha."""
    bling = await _cenario(db, monkeypatch, harry, bling_situacao=21)
    r = await _mudar(client, de=6, para=15)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "situacao_mudou"
    assert [c[0] for c in bling.chamadas] == ["GET"]
    assert {x[1] for x in await _espelho(db)} == {"21"}


async def test_recusa_do_patch_diz_o_motivo_e_nada_muda(client, db, harry, monkeypatch, quadro):
    bling = await _cenario(db, monkeypatch, harry)
    bling.falha_patch = "4xx"
    r = await _mudar(client, para=15)
    assert r.status_code == 409
    d = r.json()["detail"]
    assert d["code"] == "recusada" and "Estoque insuficiente para lançar" in d["message"]
    _sem_bling_no_texto(r)
    assert await _espelho(db) == ESPELHO_ANTES
    assert (await db.execute(select(PedidoSituacaoHistorico))).scalars().all() == []


async def test_patch_sem_resposta_um_get_decide(client, db, harry, monkeypatch, quadro):
    bling = await _cenario(db, monkeypatch, harry)
    bling.falha_patch = "timeout"
    r = await _mudar(client, para=15)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "indisponivel"
    assert await _espelho(db) == ESPELHO_ANTES

    bling.falha_patch = "timeout_aplica"
    r = await _mudar(client, para=15)
    assert r.status_code == 200, r.text
    assert [c for c in bling.chamadas if c[0] == "PATCH"] == [("PATCH", 15), ("PATCH", 15)]
    assert {x[1] for x in await _espelho(db)} == {"15"}


async def test_nota_em_emissao_nao_muda_a_situacao(client, db, harry, monkeypatch, quadro):
    bling = await _cenario(db, monkeypatch, harry)
    db.add(NfFaturamento(pedido_bling=NUMERO, status_faturamento="processando"))
    await db.commit()
    g = (await client.get(f"{URL}/situacoes")).json()
    assert g["pode_mudar"] is False and g["destinos"] == []
    assert g["motivo"] == manual.TEXTOS["nota_em_emissao"]
    r = await _mudar(client, para=15)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "nota_em_emissao"
    assert bling.chamadas == []


async def test_nota_parada_em_processando_ha_horas_nao_segura_a_situacao(
    client, db, harry, monkeypatch, quadro
):
    """Linha esquecida em "processando" (5 em produção em 30/11/2026, de pedidos entregues há mais
    de 40 dias) não é emissão: depois de 30 min parada, a troca passa."""
    bling = await _cenario(db, monkeypatch, harry)
    db.add(NfFaturamento(pedido_bling=NUMERO, status_faturamento="processando"))
    await db.commit()
    await db.execute(
        update(NfFaturamento)
        .where(NfFaturamento.pedido_bling == NUMERO)
        .values(updated_at=datetime.now(UTC) - timedelta(minutes=31))
    )
    await db.commit()
    g = (await client.get(f"{URL}/situacoes")).json()
    assert g["pode_mudar"] is True and g["motivo"] is None
    r = await _mudar(client, para=83962)
    assert r.status_code == 200, r.text
    assert [c for c in bling.chamadas if c[0] == "PATCH"] == [("PATCH", 83962)]


async def test_sem_destino_no_quadro_a_tela_nao_oferece(client, db, harry, monkeypatch):
    """Sem o quadro (nenhuma transição): nada a oferecer, com a frase."""
    await _cenario(db, monkeypatch, harry)
    g = (await client.get(f"{URL}/situacoes")).json()
    assert g["pode_mudar"] is False and g["destinos"] == []
    assert g["motivo"] == manual.TEXTOS["sem_destino"]


async def test_observacao_longa_da_422(client, db, harry, monkeypatch, quadro):
    bling = await _cenario(db, monkeypatch, harry)
    r = await _mudar(client, para=15, observacao="x" * 501)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "observacao_longa"
    assert bling.chamadas == []
