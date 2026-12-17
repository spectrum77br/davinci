"""M-188/M-189/M-190 (30/11/2026) — Pedidos 2 › resumo › "Incluir", lixeira e a busca com saldo.

`routers/pedido_alteracoes.py` + `services/pedido_alteracoes.py`. O sistema de pedidos é FALSO
(nada sai daqui): registra cada chamada e aplica o PUT no pedido dele, recalculando o total como
o de verdade (produtos − desconto + frete). O exemplo é o do pedido do dono: o 311290 (Mercado
Livre, marquezini, Em aberto; b007.20 248,00 + b017.24 298,00; Produtos 546,00, Desconto 3,00,
Total 543,00):

- incluir a003.sp (Uranyx Fone Bluetooth Branco UFB10, disponível 107) → Produtos 546,01,
  Desconto 3,01, Total 543,00;
- tirar b017.24 → b007.20 fica com 546,00; Produtos 546,00, Desconto 3,00, Total 543,00.

O que estes testes seguram: o corpo EXATO de cada PUT (só o que o pedido manda muda), a divisão em
centavos com Qtd > 1, as recusas (sem nada gravado), a chave da tela, o erro do sistema de pedidos
= nada gravado, a trava de administrador (`INCLUIR_TIRAR_PARA_TODOS`) e a busca com saldo.
"""

from __future__ import annotations

import copy
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import func, select, text, update

from app.config import get_settings
from app.models import (
    BlingOrder,
    NfCommand,
    NfFaturamento,
    NfNota,
    Product,
    StoreInfo,
    UserRole,
    UserStatus,
)
from app.models.margem_audit import MargemAudit
from app.models.pedido_situacao import PedidoAlteracao
from app.services import erp_acesso, nf_emissao_gerar, prioridade_estoque, verificar_margem
from app.services import pedido_alteracoes as svc
from app.services.advisory_lock import SYNC_NAMESPACE
from app.services.atendimento import painel, troca

NUMERO = "311290"
BLING_ID = 27551080101
NUMEROLOJA = "2000016341675349"
LOJA = 204782511
AZUL, ROSA, FONE = "b007.20", "b017.24", "a003.sp"
NOME = {
    AZUL: "Mala Listrada M1 tamanho 20 - Azul Claro (DT - DTLG056 - DT27)",
    ROSA: "Mala Listrada M1 tamanho 24 - Rosa (DT - DTLG056 - DT35)",
    FONE: "Uranyx Fone Bluetooth Branco UFB10",
}
PID = {AZUL: 16319522167, ROSA: 16351433722, FONE: 16473084589}
ITEM_ID = {AZUL: 20261908637, ROSA: 20261908638}
# O saldo ao vivo (o mesmo `products.stock` de 30/11).
SALDOS = {PID[AZUL]: 98, PID[ROSA]: 130, PID[FONE]: 107}
URL = f"/api/pedidos-venda/{NUMERO}"
CHAVES_DO_TESTE = ((SYNC_NAMESPACE, 0x616C7433), (SYNC_NAMESPACE, 0x616C7434))
PARCELAS = [{"id": 1, "dataVencimento": "2026-11-30", "valor": 543.0, "observacoes": ""}]


def _http(status: int, corpo: str = "{}") -> httpx.HTTPStatusError:
    req = httpx.Request("PUT", f"https://api.bling.com.br/Api/v3/pedidos/vendas/{BLING_ID}")
    return httpx.HTTPStatusError(
        str(status), request=req, response=httpx.Response(status, request=req, text=corpo)
    )


class PedidoFalso:
    """O 311290 no sistema de pedidos. `itens` = [(sku, quantidade, valor)]. `falha_put`: None |
    "4xx" | "timeout" (não aplicou) | "timeout_aplica" (aplicou e não respondeu)."""

    def __init__(
        self,
        *,
        itens=((AZUL, 1, 248.0), (ROSA, 1, 298.0)),
        situacao: int = 6,
        nota: int = 0,
        desconto=None,
    ):
        produtos = round(sum(q * v for _s, q, v in itens), 2)
        self.order = {
            "id": BLING_ID,
            "numero": NUMERO,
            "numeroLoja": NUMEROLOJA,
            "situacao": {"id": situacao, "valor": 0},
            "observacoes": "obs do pedido",
            "contato": {"id": 77, "nome": "Cliente"},
            "loja": {"id": LOJA},
            "notaFiscal": {"id": nota},
            "transporte": {"frete": 0, "contato": {"id": 0}, "volumes": []},
            "desconto": desconto or {"valor": 3.0, "unidade": "REAL"},
            "parcelas": copy.deepcopy(PARCELAS),
            "totalProdutos": produtos,
            "total": round(produtos - 3.0, 2),
            "itens": [
                {
                    "id": ITEM_ID.get(sku, 600 + n),
                    "codigo": sku,
                    "quantidade": q,
                    "valor": v,
                    "desconto": 0,
                    "descricao": NOME[sku],
                    "produto": {"id": PID[sku]},
                }
                for n, (sku, q, v) in enumerate(itens)
            ],
        }
        self.saldos = dict(SALDOS)
        self.chamadas: list[tuple] = []
        self.falha_put: str | None = None
        self.falha_get = 0

    def puts(self):
        return [c[1] for c in self.chamadas if c[0] == "PUT"]

    def ordem(self):
        return [c[0] for c in self.chamadas if c[0] != "SALDOS"]

    async def get_order(self, bling_id):
        self.chamadas.append(("GET", bling_id))
        if self.falha_get:
            self.falha_get -= 1
            raise httpx.ReadTimeout("sem resposta")
        return copy.deepcopy(self.order)

    async def update_order(self, bling_id, body):
        self.chamadas.append(("PUT", copy.deepcopy(body)))
        if self.falha_put == "4xx":
            raise _http(
                400,
                '{"error":{"fields":[{"code":67,"msg":"Estoque insuficiente do produto"}]}}',
            )
        if self.falha_put in (None, "timeout_aplica"):
            self.order["itens"] = [
                {**it, "id": it.get("id") or 900 + n} for n, it in enumerate(body["itens"])
            ]
            self.order["desconto"] = body["desconto"]
            produtos = sum(
                Decimal(str(i["valor"])) * Decimal(str(i["quantidade"])) for i in body["itens"]
            )
            self.order["totalProdutos"] = float(produtos)
            self.order["total"] = float(
                produtos
                - Decimal(str(body["desconto"]["valor"]))
                + Decimal(str(body["transporte"]["frete"]))
            )
        if self.falha_put in ("timeout", "timeout_aplica"):
            raise httpx.ReadTimeout("sem resposta")
        return {}

    async def find_active_product_by_sku(self, sku, *, estrito=False):
        self.chamadas.append(("PRODUTO", sku))
        chave = sku.strip().lower()
        if chave not in PID:
            return None
        return {
            "id": PID[chave],
            "sku": chave,
            "name": NOME[chave],
            "stock": self.saldos.get(PID[chave]),
            "raw": {"unidade": "UN"},
        }

    async def _request(self, method, path, params=None, **kw):
        assert (method, path) == ("GET", "/estoques/saldos")
        ids = [int(v) for _k, v in params]
        self.chamadas.append(("SALDOS", tuple(sorted(ids))))
        req = httpx.Request("GET", "https://api.bling.com.br/Api/v3/estoques/saldos")
        dados = [
            {
                "produto": {"id": pid},
                "saldoVirtualTotal": self.saldos[pid],
                "saldoFisicoTotal": self.saldos[pid] + 1,
            }
            for pid in ids
            if pid in self.saldos
        ]
        return httpx.Response(200, json={"data": dados}, request=req)


@pytest.fixture(autouse=True)
async def _chave_do_upsert(db):
    """A UNIQUE (bling_id, item_index) da migration 0111 (o `create_all` não a cria): o espelho
    sai do `bling_orders.upsert_order` do pedido lido depois do PUT, como o aviso do pedido."""
    await db.execute(
        text(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_bling_orders_teste_incluir_tirar"
            " ON bling_orders (bling_id, item_index)"
        )
    )
    await db.commit()
    yield
    await db.execute(text("DROP INDEX IF EXISTS uq_bling_orders_teste_incluir_tirar"))
    await db.commit()


@pytest.fixture(autouse=True)
def _ambiente(monkeypatch):
    monkeypatch.setattr(get_settings(), "atendimento_usuarios", "")
    monkeypatch.setattr(svc, "ESPERAS_CONFERENCIA_S", (0.0, 0.0, 0.0))
    monkeypatch.setattr(svc, "ESPERAS_DOS_ROBOS_S", (0.0,))
    monkeypatch.setattr(svc, "CHAVES_DOS_ROBOS", CHAVES_DO_TESTE)
    # 11/12/2026: o Incluir de fábrica entra pelo DaVinci (`test_pedido_incluir_pelo_davinci.py`).
    # Este arquivo segura o caminho de reserva: o PUT no pedido da conta de origem.
    monkeypatch.setattr(svc, "_incluir_pelo_bling", lambda: True)
    retratos: list = []

    async def _retrato(session, **kw):
        retratos.append(kw)

    async def _nada(bling_id):
        return None

    monkeypatch.setattr(verificar_margem, "refresh_silent", _retrato)
    monkeypatch.setattr(painel, "invalidar_observacoes", _nada)
    return retratos


def _ligar(monkeypatch, pedido: PedidoFalso | None) -> PedidoFalso | None:
    async def _b(session):
        return pedido

    monkeypatch.setattr(svc, "_cliente_bling", _b)
    monkeypatch.setattr(nf_emissao_gerar, "_bling_client_opt", _b)
    return pedido


@pytest.fixture
async def harry(db, make_user, auth_as, monkeypatch):
    """A harry potter: administradora, liberada no ERP e pode a troca do Atendimento."""
    u = await make_user(role=UserRole.ADMIN, email="harry@davinci-test.com")
    u.name = "harry potter"
    await db.commit()
    await db.refresh(u)
    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({u.email}))
    auth_as(u)
    return u


async def _espelho_do_pedido(db, itens=((AZUL, 1, 248.0), (ROSA, 1, 298.0)), situacao="6"):
    produtos = round(sum(q * v for _s, q, v in itens), 2)
    for n, (sku, q, v) in enumerate(itens):
        db.add(
            BlingOrder(
                bling_id=BLING_ID,
                item_index=n,
                numero=NUMERO,
                numeroloja=NUMEROLOJA,
                situacao=situacao,
                loja=str(LOJA),
                item_id=ITEM_ID.get(sku, 600 + n),
                item_codigo=sku,
                item_produto_id=PID[sku],
                item_descricao=NOME[sku],
                item_quantidade=q,
                itemvalor=v,
                item_desconto=0,
                preco_custo=100.0,
                totalprodutos=produtos,
                total=round(produtos - 3.0, 2),
                data=datetime.now(UTC) - timedelta(days=1),
            )
        )
    await db.commit()


async def _cadastro(db, dono):
    """Os produtos do cadastro: os do exemplo e os da busca (12 Uranyx com estoque, 1 sem, 1
    inativo, 1 com acento)."""
    linhas = [
        (AZUL, NOME[AZUL], 98, "A"),
        (ROSA, NOME[ROSA], 130, "A"),
        (FONE, NOME[FONE], 107, "A"),
        ("a003.ra", "Uranyx Fone Bluetooth Branco UFB10", 0, "A"),
        ("a004.sp", "Uranyx Fone Bluetooth Preto UFB10", 5, "A"),
        ("a005.sp", "Uranyx Fone Bluetooth Rosa UFB10", 9, "I"),
        ("a090.sp", "Câmera Uranyx Wi-Fi", 3, "A"),
        *[(f"r{n:03d}.sp", f"Uranyx Relógio R{n}", 2000 + n, "A") for n in range(10)],
    ]
    for sku, nome, stock, situacao in linhas:
        db.add(
            Product(
                user_id=dono.id,
                sku=sku,
                name=nome,
                stock=stock,
                situacao=situacao,
                formato="S",
                bling_cost_price=Decimal("22.5") if sku == FONE else Decimal("100"),
                bling_product_id=PID.get(sku),
            )
        )
    await db.commit()


async def _cenario(db, monkeypatch, dono, **kw) -> PedidoFalso:
    itens = kw.pop("itens", ((AZUL, 1, 248.0), (ROSA, 1, 298.0)))
    situacao = kw.pop("situacao", "6")
    await _espelho_do_pedido(db, itens, situacao=situacao)
    await _cadastro(db, dono)
    return _ligar(monkeypatch, PedidoFalso(itens=itens, **kw))


async def _incluir(client, sku=FONE, *, chave=None, numero=NUMERO):
    return await client.post(
        f"/api/pedidos-venda/{numero}/incluir-produto",
        json={"sku": sku},
        headers={"Idempotency-Key": chave or str(uuid.uuid4())},
    )


async def _tirar(client, sku=ROSA, recebe=AZUL, *, chave=None):
    return await client.post(
        f"{URL}/tirar-produto",
        json={"sku": sku, "sku_recebe": recebe},
        headers={"Idempotency-Key": chave or str(uuid.uuid4())},
    )


async def _linhas(db) -> list[PedidoAlteracao]:
    # Em ordem: sem ela, o banco às vezes devolve a linha mais nova primeiro.
    linhas = await db.execute(select(PedidoAlteracao).order_by(PedidoAlteracao.id))
    return list(linhas.scalars().all())


async def _espelho(db) -> list[tuple]:
    return [
        tuple(r)
        for r in (
            await db.execute(
                select(
                    BlingOrder.item_index,
                    BlingOrder.item_id,
                    BlingOrder.item_codigo,
                    BlingOrder.item_quantidade,
                    func.round(BlingOrder.itemvalor, 2),
                    func.round(BlingOrder.totalprodutos, 2),
                    func.round(BlingOrder.total, 2),
                    BlingOrder.status,
                )
                .where(BlingOrder.numero == NUMERO)
                .order_by(BlingOrder.item_index)
            )
        ).all()
    ]


ESPELHO_ANTES = [
    (0, ITEM_ID[AZUL], AZUL, 1, Decimal("248.00"), Decimal("546.00"), Decimal("543.00"), None),
    (1, ITEM_ID[ROSA], ROSA, 1, Decimal("298.00"), Decimal("546.00"), Decimal("543.00"), None),
]


def _item(sku, valor, quantidade=1):
    return {
        "id": ITEM_ID[sku],
        "codigo": sku,
        "quantidade": quantidade,
        "valor": valor,
        "desconto": 0,
        "descricao": NOME[sku],
        "produto": {"id": PID[sku]},
    }


def _corpo(itens, desconto):
    """O corpo do PUT como sai do GET do pedido: sem os totais, o contato/loja/situação por id, sem
    a nota zerada e sem o contato do transporte zerado; as Observações e as parcelas iguais."""
    return {
        "id": BLING_ID,
        "numero": NUMERO,
        "numeroLoja": NUMEROLOJA,
        "situacao": {"id": 6},
        "observacoes": "obs do pedido",
        "contato": {"id": 77},
        "loja": {"id": LOJA},
        "transporte": {"frete": 0, "volumes": []},
        "desconto": desconto,
        "parcelas": PARCELAS,
        "itens": itens,
    }


async def _nada_gravado(db, pedido: PedidoFalso | None, antes: dict | None) -> None:
    assert await _linhas(db) == []
    assert await _espelho(db) == ESPELHO_ANTES
    if pedido is not None and antes is not None:
        assert pedido.order == antes


# ─────────────── M-188: incluir ───────────────


async def test_incluir_o_exemplo_311290_corpo_exato_total_igual(
    client, db, harry, monkeypatch, _ambiente
):
    pedido = await _cenario(db, monkeypatch, harry)
    r = await _incluir(client)
    assert r.status_code == 201, r.text
    corpo = r.json()

    # UM PUT: a linha a mais sem id (Qtd 1, 0,01) no fim e o desconto +0,01; nada mais muda.
    (body,) = pedido.puts()
    assert body == _corpo(
        [
            _item(AZUL, 248.0),
            _item(ROSA, 298.0),
            {
                "codigo": FONE,
                "descricao": NOME[FONE],
                "unidade": "UN",
                "quantidade": 1,
                "valor": 0.01,
                "produto": {"id": PID[FONE]},
            },
        ],
        {"valor": 3.01, "unidade": "REAL"},
    )
    # O GET depois do PUT: o espelho e a conferência do total saem do pedido como ficou.
    assert pedido.ordem() == ["PRODUTO", "GET", "PUT", "GET"]
    # O pedido depois: Produtos 546,01, Desconto 3,01, Total 543,00 e as parcelas iguais.
    assert (pedido.order["totalProdutos"], pedido.order["desconto"]["valor"]) == (546.01, 3.01)
    assert pedido.order["total"] == 543.0
    assert pedido.order["parcelas"] == PARCELAS

    # A alteração gravada (texto exato, quem e quando) e o que a tela usa para refazer a lista.
    a = corpo["alteracao"]
    assert a["tipo"] == "produto_incluido"
    assert (
        a["texto"]
        == "Produto incluído: Uranyx Fone Bluetooth Branco UFB10 (a003.sp) · Qtd 1 · 0,01"
    )
    assert (a["usuario"], a["sku_depois"], a["nome_depois"]) == ("harry potter", FONE, NOME[FONE])
    assert (a["sku_antes"], a["quantidade"], a["valor"], a["sku_recebe"]) == (None, 1, 0.01, None)
    assert corpo["alteracoes"] == [a]
    assert corpo["aviso"] is None
    assert (corpo["pode_alterar"], corpo["pode_incluir"], corpo["pode_tirar"]) == (True, True, True)
    assert corpo["estoque"][FONE] == {"disponivel": 107, "falta": False}

    # O espelho = o pedido lido depois (a linha nova no fim, com o id que o pedido deu), com o pino
    # Aprovado SÓ nela (no nome de quem clicou); totalprodutos 546,01 e o total 543,00.
    assert await _espelho(db) == [
        (0, ITEM_ID[AZUL], AZUL, 1, Decimal("248.00"), Decimal("546.01"), Decimal("543.00"), None),
        (1, ITEM_ID[ROSA], ROSA, 1, Decimal("298.00"), Decimal("546.01"), Decimal("543.00"), None),
        (2, 902, FONE, 1, Decimal("0.01"), Decimal("546.01"), Decimal("543.00"), "Aprovado"),
    ]
    nova = (await db.execute(select(BlingOrder).where(BlingOrder.item_codigo == FONE))).scalar_one()
    assert (nova.aprovado_por, nova.verificado, nova.preco_custo) == (harry.id, True, 22.5)
    assert (nova.item_produto_id, nova.item_descricao, nova.loja) == (
        PID[FONE],
        NOME[FONE],
        str(LOJA),
    )
    trilha = (await db.execute(select(MargemAudit))).scalar_one()
    assert (trilha.acao, trilha.sku, trilha.valor_novo, trilha.origem, trilha.mudado_por) == (
        "status",
        FONE,
        "Aprovado",
        "pedidos2_incluir",
        harry.id,
    )
    (linha,) = await _linhas(db)
    assert (linha.usuario_id, linha.dados["desconto_antes"], linha.dados["desconto_depois"]) == (
        harry.id,
        3.0,
        3.01,
    )
    # O retrato da Margem é refeito depois do commit (como o Brinde).
    assert _ambiente == [{"pedido_bling": NUMERO, "forcar": True}]

    # Reabrir: a alteração e o estoque dos 3.
    g = (await client.get(f"{URL}/alteracoes")).json()
    assert g["alteracoes"] == [a]
    assert set(g["estoque"]) == {AZUL, ROSA, FONE}


async def test_incluir_recusa_o_que_ja_esta_no_pedido(client, db, harry, monkeypatch):
    pedido = await _cenario(db, monkeypatch, harry)
    r = await _incluir(client, AZUL.upper())
    assert r.status_code == 409
    assert r.json()["detail"] == {
        "code": "ja_no_pedido",
        "message": "b007.20 já está neste pedido.",
    }
    assert pedido.chamadas == []
    await _nada_gravado(db, pedido, None)


async def test_incluir_recusa_sem_estoque_agora(client, db, harry, monkeypatch):
    pedido = await _cenario(db, monkeypatch, harry)
    pedido.saldos[PID[FONE]] = 0
    antes = copy.deepcopy(pedido.order)
    r = await _incluir(client)
    assert r.status_code == 409
    assert r.json()["detail"] == {
        "code": "sem_estoque",
        "message": "Sem estoque disponível de a003.sp agora.",
    }
    # O GET vem antes da recusa: o produto pode já estar no pedido (o PUT de um `incerto` valeu e
    # levou a última unidade) — aí o clique registra, sem PUT.
    assert pedido.ordem() == ["PRODUTO", "GET"]
    await _nada_gravado(db, pedido, antes)


async def test_incluir_recusa_produto_fora_ou_inativo_no_cadastro(client, db, harry, monkeypatch):
    pedido = await _cenario(db, monkeypatch, harry)
    for sku in ("a005.sp", "zz999"):
        r = await _incluir(client, sku)
        assert r.status_code == 409
        assert r.json()["detail"]["code"] == "produto_invalido"
    assert pedido.chamadas == []


async def test_incluir_recusa_desconto_em_percentual(client, db, harry, monkeypatch):
    pedido = await _cenario(
        db, monkeypatch, harry, desconto={"valor": 1.0, "unidade": "PERCENTUAL"}
    )
    r = await _incluir(client)
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "desconto_percentual"
    assert pedido.puts() == []
    assert await _linhas(db) == []


# ─────────────── M-189: tirar ───────────────


async def test_tirar_o_exemplo_311290_valor_passa_e_total_igual(client, db, harry, monkeypatch):
    pedido = await _cenario(db, monkeypatch, harry)
    r = await _tirar(client)
    assert r.status_code == 201, r.text
    corpo = r.json()

    # UM PUT: sem a linha do b017.24 e o b007.20 (com o id) a 546,00; desconto e o resto iguais.
    (body,) = pedido.puts()
    assert body == _corpo([_item(AZUL, 546.0)], {"valor": 3.0, "unidade": "REAL"})
    assert (pedido.order["totalProdutos"], pedido.order["total"]) == (546.0, 543.0)
    assert pedido.order["parcelas"] == PARCELAS

    a = corpo["alteracao"]
    assert a["tipo"] == "produto_removido"
    assert a["texto"] == (
        "Produto tirado: Mala Listrada M1 tamanho 24 - Rosa (DT - DTLG056 - DT35) (b017.24) · "
        "Qtd 1 · 298,00; o valor passou para b007.20"
    )
    assert (a["sku_antes"], a["nome_antes"], a["sku_depois"]) == (ROSA, NOME[ROSA], None)
    assert (a["quantidade"], a["valor"], a["sku_recebe"]) == (1, 298.0, AZUL)
    # Com 1 produto, a lixeira some.
    assert (corpo["pode_alterar"], corpo["pode_incluir"], corpo["pode_tirar"]) == (
        True,
        True,
        False,
    )
    assert set(corpo["estoque"]) == {AZUL}

    # O espelho = o pedido lido depois: só o b007.20, a 546,00, no índice 0, com o mesmo id; os
    # totais iguais.
    assert await _espelho(db) == [
        (0, ITEM_ID[AZUL], AZUL, 1, Decimal("546.00"), Decimal("546.00"), Decimal("543.00"), None)
    ]


async def test_tirar_o_primeiro_reindexa_o_que_fica(client, db, harry, monkeypatch):
    pedido = await _cenario(db, monkeypatch, harry)
    r = await _tirar(client, AZUL, ROSA)
    assert r.status_code == 201, r.text
    (body,) = pedido.puts()
    assert body["itens"] == [_item(ROSA, 546.0)]
    assert await _espelho(db) == [
        (0, ITEM_ID[ROSA], ROSA, 1, Decimal("546.00"), Decimal("546.00"), Decimal("543.00"), None)
    ]


async def test_tirar_com_qtd_maior_que_1_divide_em_centavos_sem_mudar_total(
    client, db, harry, monkeypatch
):
    """b007.20 Qtd 3 a 100,00 recebendo 100,01: 400,01 ÷ 3 não fecha. A linha com o id fica com 1
    a 133,33 e uma linha nova do mesmo produto (sem id, no fim) leva 2 a 133,34 = 400,01."""
    itens = ((AZUL, 3, 100.0), (ROSA, 1, 100.01))
    pedido = await _cenario(db, monkeypatch, harry, itens=itens)
    r = await _tirar(client)
    assert r.status_code == 201, r.text
    (body,) = pedido.puts()
    extra = {k: v for k, v in _item(AZUL, 133.34, 2).items() if k != "id"}
    assert body["itens"] == [_item(AZUL, 133.33, 1), extra]
    assert body["desconto"] == {"valor": 3.0, "unidade": "REAL"}
    assert (pedido.order["totalProdutos"], pedido.order["total"]) == (400.01, 397.01)
    a = r.json()["alteracao"]
    assert a["texto"].endswith("· Qtd 1 · 100,01; o valor passou para b007.20")
    espelho = await _espelho(db)
    assert [(e[0], e[1], e[2], e[3], e[4]) for e in espelho] == [
        (0, ITEM_ID[AZUL], AZUL, 1, Decimal("133.33")),
        (1, 901, AZUL, 2, Decimal("133.34")),
    ]


def test_divisao_em_centavos_pura():
    order = PedidoFalso(itens=((AZUL, 7, 10.0), (ROSA, 2, 0.05))).order
    body, r = svc.corpo_para_tirar(order, sku=ROSA, sku_recebe=AZUL)
    # 70,00 + 0,10 = 70,10 → 7 unidades: 10,01 × 7 = 70,07; sobram 3 centavos.
    assert [(i.get("id"), i["quantidade"], i["valor"]) for i in body["itens"]] == [
        (ITEM_ID[AZUL], 4, 10.01),
        (None, 3, 10.02),
    ]
    assert (r.quantidade, r.valor, r.unitario, r.quantidade_extra) == (
        2,
        Decimal("0.10"),
        Decimal("10.01"),
        3,
    )
    assert svc.corpo_so_tira(order, body, ROSA, AZUL)
    # Exato: sem linha nova.
    order = PedidoFalso(itens=((AZUL, 2, 10.0), (ROSA, 1, 4.0))).order
    body, r = svc.corpo_para_tirar(order, sku=ROSA, sku_recebe=AZUL)
    assert [(i.get("id"), i["quantidade"], i["valor"]) for i in body["itens"]] == [
        (ITEM_ID[AZUL], 2, 12.0)
    ]
    assert r.quantidade_extra == 0


def test_as_conferencias_do_corpo_pegam_qualquer_outra_mudanca():
    order = PedidoFalso().order
    produto = {"id": PID[FONE], "name": NOME[FONE], "raw": {"unidade": "UN"}}
    bom = svc.corpo_para_incluir(order, sku=FONE, produto=produto, nome=NOME[FONE])
    assert svc.corpo_so_inclui(order, bom, FONE)
    estragos = [
        lambda b: b["itens"][0].update(valor=247.0),
        lambda b: b["itens"][-1].update(valor=0.02),
        lambda b: b["itens"][-1].update(id=5),
        lambda b: b["desconto"].update(valor=3.02),
        lambda b: b.update(observacoes="outra"),
        lambda b: b["parcelas"][0].update(valor=543.01),
        lambda b: b["transporte"].update(frete=1),
        lambda b: b.update(situacao={"id": 83955}),
        lambda b: b["itens"].append(dict(b["itens"][-1])),
    ]
    for estragar in estragos:
        b = copy.deepcopy(bom)
        estragar(b)
        assert not svc.corpo_so_inclui(order, b, FONE)

    tira, _r = svc.corpo_para_tirar(order, sku=ROSA, sku_recebe=AZUL)
    assert svc.corpo_so_tira(order, tira, ROSA, AZUL)
    estragos = [
        lambda b: b["itens"][0].update(valor=545.99),
        lambda b: b["itens"][0].update(quantidade=2),
        lambda b: b["itens"][0].pop("id"),
        lambda b: b["desconto"].update(valor=3.01),
        lambda b: b["parcelas"][0].update(valor=1),
        lambda b: b["itens"].append({**_item(ROSA, 298.0)}),
    ]
    for estragar in estragos:
        b = copy.deepcopy(tira)
        estragar(b)
        assert not svc.corpo_so_tira(order, b, ROSA, AZUL)


@pytest.mark.parametrize(
    ("sku", "recebe", "code", "mensagem"),
    [
        (
            ROSA,
            FONE,
            "recebe_fora",
            "a003.sp não está neste pedido: o valor tem de ir para um produto que fica.",
        ),
        (ROSA, ROSA, "recebe_igual", "O valor tem de ir para outro produto, que fica no pedido."),
        (
            FONE,
            AZUL,
            "item_nao_encontrado",
            "Este produto não está mais no pedido. Abra o resumo de novo.",
        ),
    ],
)
async def test_tirar_recusa_recebe_fora_igual_ou_produto_que_nao_esta(
    client, db, harry, monkeypatch, sku, recebe, code, mensagem
):
    pedido = await _cenario(db, monkeypatch, harry)
    r = await _tirar(client, sku, recebe)
    assert r.status_code == 409
    assert r.json()["detail"] == {"code": code, "message": mensagem}
    assert pedido.chamadas == []
    await _nada_gravado(db, pedido, None)


async def test_tirar_recusa_quando_sobraria_zero_produto(client, db, harry, monkeypatch):
    # 1 produto no pedido: a lixeira nem aparece (pode_tirar False) e a rota recusa sem chamar nada.
    pedido = await _cenario(db, monkeypatch, harry, itens=((AZUL, 1, 546.0),))
    g = (await client.get(f"{URL}/alteracoes")).json()
    assert (g["pode_incluir"], g["pode_tirar"]) == (True, False)
    r = await _tirar(client, AZUL, ROSA)
    assert r.status_code == 409
    assert r.json()["detail"] == {
        "code": "sobraria_zero",
        "message": "O pedido não pode ficar sem produto: só dá para tirar com 2 ou mais produtos.",
    }
    assert [c for c in pedido.chamadas if c[0] != "SALDOS"] == []
    assert await _linhas(db) == []


async def test_tirar_recusa_quando_o_pedido_de_agora_so_tem_aquele(client, db, harry, monkeypatch):
    """O espelho atrasado ainda mostra 2, mas o pedido lido na hora só tem o b017.24: recusa sem
    PUT (troca._itens_vivos)."""
    pedido = await _cenario(db, monkeypatch, harry)
    pedido.order["itens"] = [pedido.order["itens"][1]]
    r = await _tirar(client)
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "sobraria_zero"
    assert pedido.puts() == []
    assert await _linhas(db) == []


async def test_tirar_recusa_desconto_na_linha(client, db, harry, monkeypatch):
    pedido = await _cenario(db, monkeypatch, harry)
    pedido.order["itens"][1]["desconto"] = 5
    r = await _tirar(client)
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "desconto_no_item"
    assert pedido.puts() == []


# ─────────────── as travas de sempre (situação, nota, fila) ───────────────


async def _com_nota(db):
    db.add(NfNota(chave="4".zfill(44), pedido_bling=NUMERO, numero="5001", xml=b"<nfe/>"))
    await db.commit()


async def _faturamento(db, status):
    db.add(NfFaturamento(pedido_bling=NUMERO, status_faturamento=status))
    await db.commit()


async def _fila(db):
    db.add(
        NfCommand(
            action="import_avulsa",
            numeros=[NUMERO],
            planilha=b"x",
            nome_arquivo="a.xlsx",
            status="pending",
            attempts=0,
            source="auto",
        )
    )
    await db.commit()


@pytest.mark.parametrize("acao", ["incluir", "tirar"])
@pytest.mark.parametrize(
    ("montar", "situacao", "aviso"),
    [
        (None, "15", None),
        (_com_nota, "6", "tem_nota"),
        (lambda db: _faturamento(db, "processando"), "6", "nota_na_fila"),
        (_fila, "6", "nota_na_fila"),
    ],
    ids=["situacao", "nota", "emissao", "fila"],
)
async def test_situacao_nota_e_fila_nao_seguram_mais(
    client, db, harry, monkeypatch, acao, montar, situacao, aviso
):
    """11/12/2026 (Marco): incluir e tirar "em qualquer etapa sem travas"; a nota só avisa."""
    await _cenario(db, monkeypatch, harry, situacao=situacao)
    if montar is not None:
        await montar(db)
    g = (await client.get(f"{URL}/alteracoes")).json()
    assert (g["pode_alterar"], g["pode_incluir"], g["motivo"]) == (True, True, None)
    assert g["aviso_nota"] == svc.AVISOS_DA_NOTA.get(aviso)
    r = await (_incluir(client) if acao == "incluir" else _tirar(client))
    assert r.status_code == 201, r.text
    assert "bling" not in r.text.lower()
    assert len(await _linhas(db)) == 1


@pytest.mark.parametrize("acao", ["incluir", "tirar"])
async def test_situacao_lida_na_hora_e_nota_no_pedido_nao_seguram(
    client, db, harry, monkeypatch, acao
):
    pedido = await _cenario(db, monkeypatch, harry, situacao="6")
    pedido.order["situacao"]["id"] = 15
    pedido.order["notaFiscal"]["id"] = 8812
    r = await (_incluir(client) if acao == "incluir" else _tirar(client))
    assert r.status_code == 201, r.text
    assert pedido.order["situacao"]["id"] == 15  # a situação fica como estava
    assert len(pedido.puts()) == 1 and len(await _linhas(db)) == 1


# ─────────────── quem altera: o administrador e as três equipes de venda ───────────────
# 11/12/2026 (Marco: "só admin e as equipes podem alterar, fazer essas coisas que botamos tudo em
# Produtos ... as 3 de vendas"). Saem o "só administrador" do Incluir/Tirar e a régua do
# Atendimento (`troca.pode_escrever`).

VER_PEDIDOS = {"erp_pedidos": {"view": True, "edit": False, "delete": False}}


async def _da_equipe(
    db, make_user, dono, *, nome="israel", equipes=(102,), tags=("mala",), loja=102
):
    """Uma pessoa de equipe de venda que lê os pedidos, e a loja do pedido na equipe `loja`."""
    ja_tem = await db.scalar(
        select(func.count()).select_from(StoreInfo).where(StoreInfo.bling_store_id == str(LOJA))
    )
    if not ja_tem:
        db.add(
            StoreInfo(
                user_id=dono.id,
                platform="ml",
                account_name="loja-israel",
                bling_store_id=str(LOJA),
                sales_team=loja,
            )
        )
    u = await make_user(
        role=UserRole.USER, email=f"{nome}@davinci-test.com", permissions=VER_PEDIDOS
    )
    u.name, u.sales_teams, u.stock_tags = nome, list(equipes), list(tags)
    await db.commit()
    await db.refresh(u)
    return u


async def test_a_equipe_de_venda_altera_inclui_e_tira_no_pedido_da_loja_dela(
    client, db, harry, make_user, auth_as, monkeypatch
):
    pedido = await _cenario(db, monkeypatch, harry)
    israel = await _da_equipe(db, make_user, harry)
    assert erp_acesso.altera_produtos_do_pedido(israel) is True
    assert svc.libera_incluir_tirar(israel) is True
    auth_as(israel)
    assert (await client.get("/api/auth/me")).json()["erp_pedido_produtos"] is True
    g = (await client.get(f"{URL}/alteracoes")).json()
    assert (g["pode_alterar"], g["pode_incluir"], g["pode_tirar"]) == (True, True, True)
    assert set(g["estoque"]) == {AZUL, ROSA}
    r = await client.get(f"{URL}/produtos-com-estoque", params={"q": "uranyx"})
    assert r.status_code == 200
    r = await _incluir(client)
    assert r.status_code == 201, r.text
    assert r.json()["alteracao"]["usuario"] == "israel"
    assert (r.json()["pode_incluir"], r.json()["pode_tirar"]) == (True, True)
    assert len(pedido.puts()) == 1


async def test_a_equipe_nova_do_cadastro_altera_como_as_de_antes(
    client, db, harry, make_user, auth_as, monkeypatch, equipe_4
):
    """M-925: "de equipe" é quem tem o código de uma equipe do cadastro. A 104 acabou de ser
    incluída e ninguém leu o cadastro ainda: o /me, a trava da rota e o botão da ficha do
    Atendimento leem antes de conferir."""
    from app.services import equipes as equipes_svc
    from app.services.atendimento import ficha_pedido

    pedido = await _cenario(db, monkeypatch, harry)
    nova = await _da_equipe(db, make_user, harry, nome="quarta", equipes=(equipe_4,), loja=equipe_4)
    solta = await _da_equipe(db, make_user, harry, nome="cairo", equipes=(201, 10001))

    def esquece():  # cada porta é conferida sozinha, sem a leitura da anterior
        equipes_svc._ultima = None
        equipes_svc._atualizar_mapas(equipes_svc.RESERVA_EQUIPES)

    esquece()
    auth_as(nova)
    assert (await client.get("/api/auth/me")).json()["erp_pedido_produtos"] is True
    esquece()
    g = await client.get(f"{URL}/alteracoes")
    assert g.status_code == 200, g.text
    assert (g.json()["pode_alterar"], g.json()["pode_incluir"], g.json()["pode_tirar"]) == (
        True,
        True,
        True,
    )
    esquece()
    assert await ficha_pedido._pode_nos_produtos(db, nova, str(NUMERO)) is True
    esquece()
    r = await _incluir(client)
    assert r.status_code == 201, r.text
    assert r.json()["alteracao"]["usuario"] == "quarta"
    assert len(pedido.puts()) == 1
    # 201 e 10001 são códigos soltos de acesso: seguem fora, com o cadastro lido.
    assert erp_acesso.das_equipes_de_venda(nova) is True
    assert erp_acesso.das_equipes_de_venda(solta) is False
    auth_as(solta)
    assert (await client.get("/api/auth/me")).json()["erp_pedido_produtos"] is False
    assert await ficha_pedido._pode_nos_produtos(db, solta, str(NUMERO)) is False
    assert (await client.get(f"{URL}/alteracoes")).status_code == 403
    # E a equipe que saiu do cadastro deixa de valer na leitura seguinte (antes, a loja dela passa
    # para outra: o banco não apaga equipe com conta, M-921).
    await db.execute(text("UPDATE store_info SET sales_team = 102 WHERE sales_team = 104"))
    await db.execute(text("DELETE FROM equipes WHERE id = 104"))
    await db.commit()
    auth_as(nova)
    assert (await client.get("/api/auth/me")).json()["erp_pedido_produtos"] is False


async def test_a_equipe_nao_alcanca_pedido_de_outra_loja_nem_de_outra_tag(
    client, db, harry, make_user, auth_as, monkeypatch
):
    pedido = await _cenario(db, monkeypatch, harry)
    await _da_equipe(db, make_user, harry)
    fora = {"code": "pedido_nao_encontrado", "message": "Pedido não encontrado."}
    # Londres (101): a loja do pedido é da equipe 102. Israel sem a tag dos produtos: também não.
    londres = await _da_equipe(db, make_user, harry, nome="londres", equipes=(101,))
    sem_tag = await _da_equipe(db, make_user, harry, nome="israel2", tags=("pi",))
    for pessoa in (londres, sem_tag):
        assert erp_acesso.altera_produtos_do_pedido(pessoa) is True
        auth_as(pessoa)
        for r in (
            await client.get(f"{URL}/alteracoes"),
            await client.get(f"{URL}/produtos-com-estoque?q=uranyx"),
            await _incluir(client),
            await _tirar(client),
            await client.post(
                f"{URL}/trocar-produto",
                json={"sku_antes": AZUL, "sku_depois": FONE},
                headers={"Idempotency-Key": str(uuid.uuid4())},
            ),
        ):
            assert r.status_code == 404, r.text
            assert r.json()["detail"] == fora
    assert pedido.chamadas == []
    await _nada_gravado(db, pedido, None)


async def test_quem_nao_e_administrador_nem_de_equipe_de_venda_nao_altera(
    client, db, harry, make_user, auth_as, monkeypatch
):
    pedido = await _cenario(db, monkeypatch, harry)
    await _da_equipe(db, make_user, harry)
    estoque = {"controle_estoque": {"view": True, "edit": True, "delete": False}}
    # O pessoal do estoque (lê os pedidos, sem equipe), o código de equipe que não é das três
    # (o cairo tem 201 e 10001), a equipe sem o Pedidos e a pessoa inativa.
    do_estoque = await make_user(
        role=UserRole.USER, email="azeroth@davinci-test.com", permissions=estoque
    )
    do_estoque.stock_tags = ["mala"]
    outro_codigo = await _da_equipe(db, make_user, harry, nome="cairo", equipes=(201, 10001))
    sem_pedidos = await _da_equipe(db, make_user, harry, nome="semtela")
    sem_pedidos.permissions = {}
    inativa = await _da_equipe(db, make_user, harry, nome="inativa")
    inativa.status = UserStatus.PENDING
    await db.commit()
    for pessoa in (do_estoque, outro_codigo, sem_pedidos):
        await db.refresh(pessoa)
        assert erp_acesso.altera_produtos_do_pedido(pessoa) is False
        auth_as(pessoa)
        assert (await client.get("/api/auth/me")).json()["erp_pedido_produtos"] is False
        for r in (
            await client.get(f"{URL}/alteracoes"),
            await client.get(f"{URL}/produtos-com-estoque?q=uranyx"),
            await _incluir(client),
            await _tirar(client),
        ):
            assert r.status_code == 403, r.text
            assert r.json()["detail"] == {"code": "erp_sem_acesso"}
    await db.refresh(inativa)
    assert erp_acesso.altera_produtos_do_pedido(inativa) is False
    assert erp_acesso.altera_produtos_do_pedido(None) is False
    assert pedido.chamadas == []
    await _nada_gravado(db, pedido, None)


async def test_a_regua_do_atendimento_nao_segura_mais_o_administrador(
    client, db, harry, monkeypatch
):
    pedido = await _cenario(db, monkeypatch, harry)
    monkeypatch.setattr(troca, "pode_escrever", lambda user: False)
    assert svc.INCLUIR_TIRAR_PARA_TODOS is True
    g = (await client.get(f"{URL}/alteracoes")).json()
    assert (g["pode_alterar"], g["pode_incluir"], g["pode_tirar"]) == (True, True, True)
    r = await _incluir(client)
    assert r.status_code == 201, r.text
    assert len(pedido.puts()) == 1


async def test_quem_nao_ve_o_pedidos_2_leva_403(client, db, make_user, auth_as, monkeypatch):
    pedido = _ligar(monkeypatch, PedidoFalso())
    await _espelho_do_pedido(db)
    fora = await make_user(role=UserRole.ADMIN, email="fora@davinci-test.com")
    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({"outra@x.com"}))
    auth_as(fora)
    for r in (
        await _incluir(client),
        await _tirar(client),
        await client.get(f"{URL}/produtos-com-estoque?q=uranyx"),
    ):
        assert r.status_code == 403
        assert r.json()["detail"] == {"code": "erp_sem_acesso"}
    assert pedido.chamadas == []


# ─────────────── a chave da tela e o erro do sistema de pedidos ───────────────


async def test_mesmo_clique_nao_grava_duas_vezes(client, db, harry, monkeypatch):
    pedido = await _cenario(db, monkeypatch, harry)
    chave = str(uuid.uuid4())
    r1 = await _incluir(client, chave=chave)
    r2 = await _incluir(client, chave=chave)
    assert r1.status_code == r2.status_code == 201
    assert r1.json()["alteracao"] == r2.json()["alteracao"]
    assert len(pedido.puts()) == 1
    assert len(await _linhas(db)) == 1
    # A mesma chave com outro corpo (ou outra ação): 409, nada refeito.
    for r in (await _incluir(client, "a004.sp", chave=chave), await _tirar(client, chave=chave)):
        assert r.status_code == 409
        assert r.json()["detail"]["code"] == "idempotency_conflito"
    assert len(pedido.puts()) == 1

    chave = str(uuid.uuid4())
    t1 = await _tirar(client, chave=chave)
    t2 = await _tirar(client, chave=chave)
    assert t1.status_code == t2.status_code == 201
    assert t1.json()["alteracao"] == t2.json()["alteracao"]
    assert len(pedido.puts()) == 2
    assert len(await _linhas(db)) == 2


@pytest.mark.parametrize("acao", ["incluir", "tirar"])
@pytest.mark.parametrize(
    ("falha", "code", "puts"),
    [("4xx", "alteracao_recusada", 1), ("timeout", "indisponivel", 1), ("get", "indisponivel", 0)],
)
async def test_erro_do_sistema_de_pedidos_nada_gravado(
    client, db, harry, monkeypatch, acao, falha, code, puts
):
    pedido = await _cenario(db, monkeypatch, harry)
    antes = copy.deepcopy(pedido.order)
    if falha == "get":
        pedido.falha_get = 1
    else:
        pedido.falha_put = falha
    r = await (_incluir(client) if acao == "incluir" else _tirar(client))
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == code
    if code == "alteracao_recusada":
        assert r.json()["detail"]["message"] == (
            "A alteração foi recusada: Estoque insuficiente do produto. Nada mudou no pedido."
        )
    assert "bling" not in r.text.lower()
    assert len(pedido.puts()) == puts
    await _nada_gravado(db, pedido, antes)


@pytest.mark.parametrize("acao", ["incluir", "tirar"])
async def test_put_sem_resposta_que_aplicou_conta_como_feito(client, db, harry, monkeypatch, acao):
    pedido = await _cenario(db, monkeypatch, harry)
    pedido.falha_put = "timeout_aplica"
    r = await (_incluir(client) if acao == "incluir" else _tirar(client))
    assert r.status_code == 201, r.text
    assert pedido.ordem()[-2:] == ["PUT", "GET"]  # o GET conferiu; o PUT não se repete
    assert len(pedido.puts()) == 1
    assert len(await _linhas(db)) == 1


# ─────────────── M-190: a busca com saldo ───────────────


async def test_busca_com_saldo_ativos_az_ate_8_e_o_total(client, db, harry, monkeypatch):
    pedido = await _cenario(db, monkeypatch, harry)
    r = await client.get(f"{URL}/produtos-com-estoque", params={"q": "uranyx"})
    assert r.status_code == 200
    d = r.json()
    # 15 Uranyx: 1 sem estoque e 1 inativo ficam de fora; 13 achados, 8 na lista, A–Z pelo nome.
    assert d["total"] == 13
    assert [x["nome"] for x in d["itens"]] == [
        "Câmera Uranyx Wi-Fi",
        "Uranyx Fone Bluetooth Branco UFB10",
        "Uranyx Fone Bluetooth Preto UFB10",
        "Uranyx Relógio R0",
        "Uranyx Relógio R1",
        "Uranyx Relógio R2",
        "Uranyx Relógio R3",
        "Uranyx Relógio R4",
    ]
    assert d["itens"][1] == {"sku": FONE, "nome": NOME[FONE], "disponivel": 107}
    # "Incluir": 1, sem os do pedido; "Trocar por": a quantidade do item, sem o atual.
    d = (
        await client.get(
            f"{URL}/produtos-com-estoque",
            params=[("q", "FONE"), ("quantidade", "6"), ("sem", "A003.SP")],
        )
    ).json()
    assert d == {"itens": [], "total": 0}
    d = (
        await client.get(f"{URL}/produtos-com-estoque", params=[("q", "fone"), ("sem", FONE)])
    ).json()
    assert [x["sku"] for x in d["itens"]] == ["a004.sp"]
    # Sem acento e pelo código.
    d = (await client.get(f"{URL}/produtos-com-estoque", params={"q": "camera"})).json()
    assert [x["sku"] for x in d["itens"]] == ["a090.sp"]
    d = (await client.get(f"{URL}/produtos-com-estoque", params={"q": "R00"})).json()
    assert [x["sku"] for x in d["itens"]] == [f"r00{n}.sp" for n in range(10)][:8]
    assert d["total"] == 10
    assert (await client.get(f"{URL}/produtos-com-estoque", params={"q": " "})).json() == {
        "itens": [],
        "total": 0,
    }
    # Não chama nada de fora.
    assert pedido.chamadas == []


def test_textos_novos_sem_bling_nem_loja():
    for code in (
        "so_administrador",
        "sem_estoque",
        "ja_no_pedido",
        "sobraria_zero",
        "recebe_fora",
        "recebe_igual",
        "desconto_percentual",
        "desconto_no_item",
        "valor_quebrado",
    ):
        frase = svc.TEXTOS[code]
        assert "bling" not in frase.lower() and "loja" not in frase.lower()


# ─────────────── revisão (30/11): espelho, total depois do PUT e o `incerto` ───────────────


async def _aviso_do_pedido(order) -> None:
    """O que o worker do aviso do pedido (`run_ingest_bling_order`) faz, numa sessão própria e sem
    os locks daqui: `upsert_order` do pedido lido e commit."""
    import app.db as _db
    from app.services import bling_orders as bling_orders_svc

    async with _db.SessionLocal() as s:
        await bling_orders_svc.upsert_order(s, copy.deepcopy(order))
        await s.commit()


class PedidoComAvisoNoMeio(PedidoFalso):
    """O aviso do pedido alterado chega e é gravado ANTES do 1º GET depois do PUT (com ou sem
    resposta do PUT)."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.avisou = False

    async def get_order(self, bling_id):
        if self.puts() and not self.avisou:
            self.avisou = True
            await _aviso_do_pedido(self.order)
        return await super().get_order(bling_id)


class PedidoQueNaoBaixaODesconto(PedidoFalso):
    """Aceita o PUT do Incluir, põe a linha e NÃO aplica o desconto novo: o total sobe 0,01."""

    async def update_order(self, bling_id, body):
        return await super().update_order(
            bling_id, {**body, "desconto": copy.deepcopy(self.order["desconto"])}
        )


class PedidoQueSomeNaConferencia(PedidoFalso):
    """O PUT vale e não responde; os 3 GETs da conferência falham (o sistema lento)."""

    async def update_order(self, bling_id, body):
        try:
            return await super().update_order(bling_id, body)
        finally:
            self.falha_get = 3


async def _resumo_do_espelho(db) -> list[tuple]:
    """(índice, código, quantidade, valor no centavo, status) de cada linha do espelho."""
    return [
        (i, c, q, Decimal(str(v)).quantize(Decimal("0.01")), st)
        for i, _id, c, q, v, _tp, _t, st in await _espelho(db)
    ]


@pytest.mark.parametrize("falha_put", [None, "timeout_aplica"], ids=["respondeu", "sem_resposta"])
async def test_incluir_com_o_aviso_do_pedido_antes_nao_duplica_a_linha_nem_perde_o_pino(
    client, db, harry, monkeypatch, falha_put
):
    """O aviso do pedido alterado (o worker não usa os locks) grava o pedido novo antes do espelho
    daqui: a linha do fone fica UMA vez, com o pino, e o totalprodutos é o do pedido (546,01),
    nunca somado duas vezes. O aviso seguinte não tira o pino."""
    await _espelho_do_pedido(db)
    await _cadastro(db, harry)
    pedido = _ligar(monkeypatch, PedidoComAvisoNoMeio())
    pedido.falha_put = falha_put
    r = await _incluir(client)
    assert r.status_code == 201, r.text
    assert pedido.avisou
    esperado = [
        (0, AZUL, 1, Decimal("248.00"), None),
        (1, ROSA, 1, Decimal("298.00"), None),
        (2, FONE, 1, Decimal("0.01"), "Aprovado"),
    ]
    assert await _resumo_do_espelho(db) == esperado
    assert {e[5] for e in await _espelho(db)} == {Decimal("546.01")}
    await _aviso_do_pedido(pedido.order)
    assert await _resumo_do_espelho(db) == esperado
    assert len(await _linhas(db)) == 1


async def test_tirar_na_divisao_em_centavos_com_o_aviso_antes_nao_duplica_a_linha_extra(
    client, db, harry, monkeypatch
):
    """b007.20 Qtd 3 a 100,00 recebendo 100,01 (1 × 133,33 + 2 × 133,34) com o aviso no meio: o
    espelho fica igual ao pedido (3 unidades, 400,01), não 5 unidades."""
    itens = ((AZUL, 3, 100.0), (ROSA, 1, 100.01))
    await _espelho_do_pedido(db, itens)
    await _cadastro(db, harry)
    pedido = _ligar(monkeypatch, PedidoComAvisoNoMeio(itens=itens))
    pedido.falha_put = "timeout_aplica"
    r = await _tirar(client)
    assert r.status_code == 201, r.text
    assert pedido.avisou
    assert await _resumo_do_espelho(db) == [
        (0, AZUL, 1, Decimal("133.33"), None),
        (1, AZUL, 2, Decimal("133.34"), None),
    ]
    assert {e[5] for e in await _espelho(db)} == {Decimal("400.01")}


async def test_incluir_com_o_total_mudado_depois_do_put_avisa_e_segura_a_nota(
    client, db, harry, monkeypatch
):
    """O sistema aceita o PUT e não aplica o desconto novo (543,00 → 543,01). O produto ESTÁ no
    pedido: a alteração fica (quem e quando), o espelho e o pino também, mas a tela recebe o aviso
    no lugar do "feito" e a nota não sai sozinha (a marca `erro` do robô da NF, com o motivo)."""
    await _espelho_do_pedido(db)
    await _cadastro(db, harry)
    pedido = _ligar(monkeypatch, PedidoQueNaoBaixaODesconto())
    chave = str(uuid.uuid4())
    r = await _incluir(client, chave=chave)
    assert r.status_code == 201, r.text
    assert pedido.order["total"] == 543.01
    aviso = (
        "Produto incluído, mas o total da venda mudou de 543,00 para 543,01. A nota não sai "
        "sozinha: confira o pedido antes de emitir a nota."
    )
    assert r.json()["aviso"] == aviso
    assert "bling" not in r.text.lower()
    (linha,) = await _linhas(db)
    assert (linha.usuario_id, linha.dados["aviso"]) == (harry.id, aviso)
    assert (linha.dados["desconto_antes"], linha.dados["desconto_depois"]) == (3.0, 3.0)
    assert [e[-1] for e in await _espelho(db)] == [None, None, "Aprovado"]
    assert {e[6] for e in await _espelho(db)} == {Decimal("543.01")}
    fat = (await db.execute(select(NfFaturamento))).scalar_one()
    assert (fat.pedido_bling, fat.status_faturamento) == (NUMERO, "erro")
    assert fat.erro_faturamento == (
        "Pedidos (Incluir a003.sp): o total da venda mudou de 543,00 para 543,01. Confira o "
        "pedido antes de emitir a nota."
    )
    # A mesma chave devolve a mesma alteração, com o mesmo aviso (sem outro PUT).
    r2 = await _incluir(client, chave=chave)
    assert (r2.status_code, r2.json()["aviso"]) == (201, aviso)
    assert len(pedido.puts()) == 1
    # A marca `erro` não trava o Pedidos 2 (só `ok`/`processando` travam).
    assert await svc.conferir_nota(db, NUMERO) is None


async def test_tirar_com_o_total_mudado_depois_do_put_avisa_e_segura_a_nota(
    client, db, harry, monkeypatch
):
    class PedidoQueRecalculaOTotal(PedidoFalso):
        async def update_order(self, bling_id, body):
            saida = await super().update_order(bling_id, body)
            self.order["total"] = 245.0
            return saida

    await _espelho_do_pedido(db)
    await _cadastro(db, harry)
    pedido = _ligar(monkeypatch, PedidoQueRecalculaOTotal())
    r = await _tirar(client)
    assert r.status_code == 201, r.text
    assert r.json()["aviso"] == (
        "Produto tirado, mas o total da venda mudou de 543,00 para 245,00. A nota não sai "
        "sozinha: confira o pedido antes de emitir a nota."
    )
    assert len(pedido.puts()) == 1
    assert len(await _linhas(db)) == 1
    fat = (await db.execute(select(NfFaturamento))).scalar_one()
    assert fat.status_faturamento == "erro" and "Tirar b017.24" in fat.erro_faturamento


async def test_a_nota_segura_nunca_por_cima_de_nota_emitida_ou_na_fila(db):
    db.add(NfFaturamento(pedido_bling=NUMERO, status_faturamento="processando"))
    await db.commit()
    await svc._segurar_a_nota(db, NUMERO, "x")
    await db.commit()
    fat = (await db.execute(select(NfFaturamento))).scalar_one()
    assert (fat.status_faturamento, fat.erro_faturamento) == ("processando", None)


def test_valores_mudaram_puro():
    antes = PedidoFalso().order
    assert svc.valores_mudaram(copy.deepcopy(antes), antes) is None
    depois = copy.deepcopy(antes)
    depois["total"] = 543.0000000001  # ruído do float: o centavo é o mesmo
    assert svc.valores_mudaram(depois, antes) is None
    depois["parcelas"][0]["valor"] = 542.0
    assert svc.valores_mudaram(depois, antes) == "as parcelas do pedido mudaram"
    # Sem o `antes` (o clique seguinte): as parcelas somam o total?
    assert svc.valores_mudaram(antes) is None
    assert svc.valores_mudaram(depois) == "as parcelas (542,00) não somam o total da venda (543,00)"


@pytest.mark.parametrize("como", ["mesma_chave", "outra_chave", "aviso_antes", "put_respondeu"])
async def test_incluir_incerto_e_o_clique_seguinte_registra_sem_put(
    client, db, harry, monkeypatch, como
):
    """1º clique: o PUT vale, não responde (ou responde) e os 3 GETs falham → `incerto`, nada
    gravado. O clique seguinte (a mesma chave, outra chave, ou depois de o aviso do pedido trazer
    a linha ao espelho) vê a linha de 0,01 no pedido e registra SEM PUT: o espelho, o pino da
    Margem só nela e a alteração no nome de quem clicou. Depois disso, "já está neste pedido"."""
    await _espelho_do_pedido(db)
    await _cadastro(db, harry)
    pedido = _ligar(monkeypatch, PedidoQueSomeNaConferencia())
    pedido.falha_put = None if como == "put_respondeu" else "timeout_aplica"
    chave = str(uuid.uuid4())
    r1 = await _incluir(client, chave=chave)
    assert r1.status_code == 409 and r1.json()["detail"] == {
        "code": "incerto",
        "message": "Não deu para confirmar se o produto foi incluído. Abra o pedido de novo "
        "antes de tentar outra vez.",
    }
    assert await _linhas(db) == []
    pedido.falha_put = None
    if como == "aviso_antes":
        await _aviso_do_pedido(pedido.order)
        assert [e[-1] for e in await _espelho(db)] == [None, None, None]
    r2 = await _incluir(client, chave=None if como == "outra_chave" else chave)
    assert r2.status_code == 201, r2.text
    a = r2.json()["alteracao"]
    assert a["texto"] == (
        "Produto incluído: Uranyx Fone Bluetooth Branco UFB10 (a003.sp) · Qtd 1 · 0,01"
    )
    assert (a["usuario"], a["sku_depois"]) == ("harry potter", FONE)
    assert r2.json()["aviso"] is None
    assert len(pedido.puts()) == 1  # o clique seguinte não repete o PUT
    (linha,) = await _linhas(db)
    assert (linha.usuario_id, linha.dados["sem_put"]) == (harry.id, True)
    assert (linha.dados["desconto_antes"], linha.dados["desconto_depois"]) == (3.0, 3.01)
    assert await _resumo_do_espelho(db) == [
        (0, AZUL, 1, Decimal("248.00"), None),
        (1, ROSA, 1, Decimal("298.00"), None),
        (2, FONE, 1, Decimal("0.01"), "Aprovado"),
    ]
    # O aviso seguinte não tira o pino; outro clique = "já está neste pedido".
    await _aviso_do_pedido(pedido.order)
    assert [e[-1] for e in await _espelho(db)] == [None, None, "Aprovado"]
    r3 = await _incluir(client)
    assert r3.status_code == 409 and r3.json()["detail"]["code"] == "ja_no_pedido"
    assert len(await _linhas(db)) == 1 and len(pedido.puts()) == 1


async def test_incluir_nao_registra_o_que_nao_e_a_linha_do_incluir(client, db, harry, monkeypatch):
    """O código no pedido a preço cheio, ou a linha de 0,01 do brinde do Atendimento (a linha
    "BRINDE …" nas Observações): "já está neste pedido", sem PUT e sem registro."""
    pedido = await _cenario(db, monkeypatch, harry)
    pedido.order["itens"].append(
        {"id": 950, "codigo": FONE, "quantidade": 1, "valor": 49.9, "desconto": 0}
    )
    r = await _incluir(client)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "ja_no_pedido"
    pedido.order["itens"][-1]["valor"] = 0.01
    pedido.order["observacoes"] = (
        "30/11 - BRINDE a003.sp (oferta do não pago, por rony)\nobs do pedido"
    )
    r = await _incluir(client)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "ja_no_pedido"
    assert pedido.puts() == []
    assert await _linhas(db) == []


@pytest.mark.parametrize("como", ["mesma_chave", "outra_chave", "aviso_antes"])
async def test_tirar_incerto_e_o_clique_seguinte_registra_sem_put(
    client, db, harry, monkeypatch, como
):
    """1º clique: o PUT vale, não responde e os 3 GETs falham → `incerto` ("tirado", não
    "trocado"). O clique seguinte (a mesma chave, outra chave, ou depois de o aviso do pedido
    gravar o pedido novo no espelho, que fica com 1 produto e sem o código) vê o Tirar feito e
    registra SEM PUT, no nome de quem clicou. Antes, com o aviso antes, "não está mais no pedido"
    para sempre: sem quem e quando, e sem a lixeira (o espelho com 1 produto)."""
    await _espelho_do_pedido(db)
    await _cadastro(db, harry)
    pedido = _ligar(monkeypatch, PedidoQueSomeNaConferencia())
    pedido.falha_put = "timeout_aplica"
    chave = str(uuid.uuid4())
    r1 = await _tirar(client, chave=chave)
    assert r1.status_code == 409 and r1.json()["detail"] == {
        "code": "incerto",
        "message": "Não deu para confirmar se o produto foi tirado. Abra o pedido de novo "
        "antes de tentar outra vez.",
    }
    assert [i["codigo"] for i in pedido.order["itens"]] == [AZUL]
    pedido.falha_put = None
    if como == "aviso_antes":
        await _aviso_do_pedido(pedido.order)
        assert await _resumo_do_espelho(db) == [(0, AZUL, 1, Decimal("546.00"), None)]
    # O GET: nada nas ALTERAÇÕES (o pendente não é alteração feita) e a lixeira continua.
    g = (await client.get(f"{URL}/alteracoes")).json()
    assert (g["alteracoes"], g["pode_tirar"]) == ([], True)
    r2 = await _tirar(client, chave=None if como == "outra_chave" else chave)
    assert r2.status_code == 201, r2.text
    a = r2.json()["alteracao"]
    assert a["texto"] == (
        "Produto tirado: Mala Listrada M1 tamanho 24 - Rosa (DT - DTLG056 - DT35) (b017.24) · "
        "Qtd 1 · 298,00; o valor passou para b007.20"
    )
    assert (a["usuario"], a["quantidade"], a["valor"], a["sku_recebe"]) == (
        "harry potter",
        1,
        298.0,
        AZUL,
    )
    assert len(pedido.puts()) == 1
    (linha,) = await _linhas(db)
    assert linha.dados["sem_put"] is True
    assert await _resumo_do_espelho(db) == [(0, AZUL, 1, Decimal("546.00"), None)]
    r3 = await _tirar(client)
    assert r3.status_code == 409 and r3.json()["detail"]["code"] == "item_nao_encontrado"


async def test_tirar_nao_registra_o_produto_que_saiu_sem_o_valor_passar(
    client, db, harry, monkeypatch
):
    """O código saiu do pedido, mas o valor dele NÃO foi para o que fica (tirado à mão, o total
    caiu): não é o Tirar feito — "não está mais no pedido", sem PUT e sem registro."""
    pedido = await _cenario(db, monkeypatch, harry)
    pedido.order["itens"] = [pedido.order["itens"][0]]
    r = await _tirar(client)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "item_nao_encontrado"
    assert pedido.puts() == []
    assert await _linhas(db) == []


# ─────────────── M-189: desconto do pedido em percentual ───────────────


class PedidoComDescontoPercentual(PedidoFalso):
    """Desconto de 1% do pedido: o total = produtos × 0,99 (+ frete)."""

    def __init__(self, **kw):
        super().__init__(desconto={"valor": 1.0, "unidade": "PERCENTUAL"}, **kw)
        self.order["total"] = 540.54
        self.order["parcelas"][0]["valor"] = 540.54

    async def update_order(self, bling_id, body):
        saida = await super().update_order(bling_id, body)
        produtos = Decimal(str(self.order["totalProdutos"]))
        self.order["total"] = float((produtos * Decimal("0.99")).quantize(Decimal("0.01")))
        return saida


async def test_tirar_com_desconto_em_percentual_passa_o_valor_e_o_total_fica(
    client, db, harry, monkeypatch
):
    """Tirar só passa o valor de uma linha para outra: a soma dos itens não muda, então o
    desconto em percentual e o total também não. Antes: "Não foi possível alterar agora. Tente de
    novo." para sempre."""
    order = PedidoComDescontoPercentual().order
    body, r = svc.corpo_para_tirar(order, sku=ROSA, sku_recebe=AZUL)
    assert svc.corpo_so_tira(order, body, r.codigo, r.codigo_recebe)
    estragado = copy.deepcopy(body)
    estragado["desconto"] = {"valor": 1.0, "unidade": "REAL"}
    assert not svc.corpo_so_tira(order, estragado, r.codigo, r.codigo_recebe)

    await _espelho_do_pedido(db)
    await _cadastro(db, harry)
    pedido = _ligar(monkeypatch, PedidoComDescontoPercentual())
    resp = await _tirar(client)
    assert resp.status_code == 201, resp.text
    assert resp.json()["aviso"] is None
    (put,) = pedido.puts()
    assert put["desconto"] == {"valor": 1.0, "unidade": "PERCENTUAL"}
    assert put["itens"] == [_item(AZUL, 546.0)]
    assert pedido.order["total"] == 540.54


# ─────────────── revisão 2 (30/11): a decisão da Margem de cada linha no Tirar ───────────────


async def _decisoes(db) -> list[tuple]:
    """(código, status, aprovado_por, verificado) de cada linha do espelho, na ordem."""
    return [
        tuple(r)
        for r in (
            await db.execute(
                select(
                    BlingOrder.item_codigo,
                    BlingOrder.status,
                    BlingOrder.aprovado_por,
                    BlingOrder.verificado,
                )
                .where(BlingOrder.numero == NUMERO)
                .order_by(BlingOrder.item_index)
            )
        ).all()
    ]


async def test_tirar_a_primeira_linha_nao_passa_o_pino_dela_para_a_que_ficou(
    client, db, harry, monkeypatch
):
    """O espelho grava por POSIÇÃO: a rosa sobe para a posição da azul e fica com a SUA decisão
    (nenhuma), não com o "Aprovado" da azul; e a linha é a mesma (o id fica: o retrato da Margem
    aponta para ele). Antes, a rosa herdava o "Aprovado" e ganhava o id da azul."""
    await _cenario(db, monkeypatch, harry)
    await db.execute(
        update(BlingOrder).where(BlingOrder.item_codigo == AZUL).values(status="Aprovado")
    )
    await db.commit()
    rosa_id = await db.scalar(select(BlingOrder.id).where(BlingOrder.item_codigo == ROSA))

    r = await _tirar(client, AZUL, ROSA)

    assert r.status_code == 201, r.text
    assert await _espelho(db) == [
        (0, ITEM_ID[ROSA], ROSA, 1, Decimal("546.00"), Decimal("546.00"), Decimal("543.00"), None)
    ]
    assert await db.scalar(select(BlingOrder.id).where(BlingOrder.item_codigo == ROSA)) == rosa_id


@pytest.mark.parametrize(
    "falha_put", [None, "timeout_aplica", "aviso_antes"], ids=["respondeu", "sem_resposta", "aviso"]
)
async def test_incluir_e_tirar_a_primeira_a_linha_incluida_continua_aprovada(
    client, db, harry, monkeypatch, falha_put
):
    """Incluir o fone (o pino "Aprovado" só nele) e tirar a 1ª linha (a azul, o valor para a rosa):
    o fone sobe de posição e continua "Aprovado" no nome de quem incluiu — sem o pino, a linha de
    0,01 entra no robô da Margem e o pedido vai para Aguardando Cancelamento. Também quando o aviso
    do pedido grava o pedido novo por posição ANTES do espelho daqui (o worker não usa os locks)."""
    pedido = await _cenario(db, monkeypatch, harry)
    assert (await _incluir(client)).status_code == 201
    assert await _decisoes(db) == [
        (AZUL, None, None, False),
        (ROSA, None, None, False),
        (FONE, "Aprovado", harry.id, True),
    ]
    if falha_put == "aviso_antes":
        novo = PedidoComAvisoNoMeio()
        novo.order = copy.deepcopy(pedido.order)
        pedido = _ligar(monkeypatch, novo)
    else:
        pedido.falha_put = falha_put

    r = await _tirar(client, AZUL, ROSA)

    assert r.status_code == 201, r.text
    if falha_put == "aviso_antes":
        assert pedido.avisou
    assert await _decisoes(db) == [(ROSA, None, None, False), (FONE, "Aprovado", harry.id, True)]
    assert [(e[2], e[4]) for e in await _espelho(db)] == [
        (ROSA, Decimal("546.00")),
        (FONE, Decimal("0.01")),
    ]
    # O aviso seguinte não muda nada.
    await _aviso_do_pedido(pedido.order)
    assert await _decisoes(db) == [(ROSA, None, None, False), (FONE, "Aprovado", harry.id, True)]


async def test_com_o_aviso_antes_a_decisao_da_linha_que_saiu_nao_passa_para_a_que_ficou(
    client, db, harry, monkeypatch
):
    """A azul "Aprovado" e a rosa "Reprovado" com observação; o aviso do pedido grava o pedido
    novo por posição antes do espelho daqui: a rosa volta a ter a SUA decisão."""
    await _espelho_do_pedido(db)
    await _cadastro(db, harry)
    await db.execute(
        update(BlingOrder).where(BlingOrder.item_codigo == AZUL).values(status="Aprovado")
    )
    await db.execute(
        update(BlingOrder)
        .where(BlingOrder.item_codigo == ROSA)
        .values(status="Reprovado", observacao="margem baixa", verificado=True)
    )
    await db.commit()
    pedido = _ligar(monkeypatch, PedidoComAvisoNoMeio())
    r = await _tirar(client, AZUL, ROSA)
    assert r.status_code == 201, r.text
    assert pedido.avisou
    linha = (await db.execute(select(BlingOrder).where(BlingOrder.numero == NUMERO))).scalar_one()
    assert (linha.item_codigo, linha.status, linha.observacao, linha.verificado) == (
        ROSA,
        "Reprovado",
        "margem baixa",
        True,
    )


async def test_a_decisao_tomada_depois_do_aviso_nao_e_desfeita(db):
    """`_devolver_as_decisoes` só acerta a decisão HERDADA da posição: se alguém decidiu a linha
    depois de o aviso gravar o pedido novo, a decisão dele fica."""
    await _espelho_do_pedido(db, ((AZUL, 1, 248.0), (ROSA, 1, 298.0), (FONE, 1, 0.01)))
    await db.execute(
        update(BlingOrder).where(BlingOrder.item_codigo == FONE).values(status="Aprovado")
    )
    await db.commit()
    p = await svc.pedido_no_sistema(db, NUMERO)
    antes = await svc._decisoes_do_espelho(db, p)
    # O aviso grava [rosa, fone] por posição: a rosa herda a decisão da azul (nenhuma) e o fone a
    # da rosa (nenhuma); depois, alguém reprova o fone na Margem.
    order = PedidoFalso(itens=((ROSA, 1, 546.0), (FONE, 1, 0.01))).order
    order["itens"][1]["id"] = 602  # o id da linha do fone no pedido não muda
    await _aviso_do_pedido(order)
    await db.execute(
        update(BlingOrder).where(BlingOrder.item_codigo == FONE).values(status="Reprovado")
    )
    await db.commit()
    assert await svc._devolver_as_decisoes(db, p, antes) == 0
    await db.commit()
    assert [(c, st) for c, st, _a, _v in await _decisoes(db)] == [(ROSA, None), (FONE, "Reprovado")]
    # Sem a decisão de alguém, a herdada volta à do item.
    await db.execute(update(BlingOrder).where(BlingOrder.item_codigo == FONE).values(status=None))
    await db.commit()
    assert await svc._devolver_as_decisoes(db, p, antes) == 1
    await db.commit()
    assert [(c, st) for c, st, _a, _v in await _decisoes(db)] == [(ROSA, None), (FONE, "Aprovado")]


async def test_tirar_refaz_o_retrato_da_margem(client, db, harry, monkeypatch, _ambiente):
    """Como o Incluir: depois do Tirar, o retrato da Margem é refeito (sem a linha do produto
    tirado e com o valor novo no que ficou). Antes, ficava o retrato velho até o próximo aviso."""
    await _cenario(db, monkeypatch, harry)
    r = await _tirar(client)
    assert r.status_code == 201, r.text
    assert _ambiente == [{"pedido_bling": NUMERO, "forcar": True}]


# ─────────────── revisão 2 (30/11): o Tirar `incerto` com o aviso antes do clique seguinte ──────


async def test_tirar_incerto_com_o_total_mudado_e_o_aviso_antes_registra_e_segura_a_nota(
    client, db, harry, monkeypatch
):
    """O PUT vale, MAS o total muda (543,00 → 553,00), os GETs falham e o aviso do pedido grava o
    pedido novo antes do clique seguinte. O clique seguinte registra (quem e quando), com o aviso
    do total comparado ao pedido de ANTES do PUT (guardado no pendente), e a nota fica segura.
    Antes: "não está mais no pedido", nada registrado e a nota livre para sair pelo espelho."""

    class TotalMudaESome(PedidoQueSomeNaConferencia):
        async def update_order(self, bling_id, body):
            try:
                return await super().update_order(bling_id, body)
            finally:
                self.order["total"] = round(self.order["total"] + 10.0, 2)

    await _espelho_do_pedido(db)
    await _cadastro(db, harry)
    pedido = _ligar(monkeypatch, TotalMudaESome())
    pedido.falha_put = "timeout_aplica"
    r1 = await _tirar(client)
    assert r1.status_code == 409 and r1.json()["detail"]["code"] == "incerto"
    pedido.falha_put = None
    await _aviso_do_pedido(pedido.order)

    r2 = await _tirar(client)

    assert r2.status_code == 201, r2.text
    assert r2.json()["aviso"] == (
        "Produto tirado, mas o total da venda mudou de 543,00 para 553,00. A nota não sai "
        "sozinha: confira o pedido antes de emitir a nota."
    )
    (linha,) = await _linhas(db)
    assert (linha.tipo, linha.usuario_id, linha.dados["sem_put"]) == (
        "produto_removido",
        harry.id,
        True,
    )
    assert linha.dados["primeiro_clique"]["usuario"] == "harry potter"
    fat = (await db.execute(select(NfFaturamento))).scalar_one()
    assert fat.status_faturamento == "erro" and "Tirar b017.24" in fat.erro_faturamento
    assert len(pedido.puts()) == 1


async def test_o_pendente_nao_aparece_e_sai_quando_o_tirar_nao_valeu(
    client, db, harry, monkeypatch
):
    """O pendente (guardado antes do PUT) nunca vai às ALTERAÇÕES e sai quando o PUT é recusado
    ou não aplicou; o `incerto` o deixa. O clique seguinte que acha o pedido com o código (o PUT
    não valeu) refaz o Tirar com um PUT só e o pendente sai junto com o registro."""
    pedido = await _cenario(db, monkeypatch, harry)
    pedido.falha_put = "4xx"
    assert (await _tirar(client)).json()["detail"]["code"] == "alteracao_recusada"
    assert await _linhas(db) == []
    pedido.falha_put = "timeout"
    assert (await _tirar(client)).json()["detail"]["code"] == "indisponivel"
    assert await _linhas(db) == []

    lento = PedidoQueSomeNaConferencia()  # o PUT não aplica e os 3 GETs falham
    lento.order = copy.deepcopy(pedido.order)
    pedido = _ligar(monkeypatch, lento)
    pedido.falha_put = "timeout"
    r = await _tirar(client)
    assert r.json()["detail"]["code"] == "incerto"
    (pendente,) = await _linhas(db)
    assert pendente.tipo == "produto_removido_pendente" and pendente.idem_key is None
    assert [i["codigo"] for i in pendente.dados["linhas"]] == [AZUL, ROSA]
    assert (await client.get(f"{URL}/alteracoes")).json()["alteracoes"] == []

    normal = PedidoFalso()
    normal.order = copy.deepcopy(lento.order)
    pedido = _ligar(monkeypatch, normal)
    r = await _tirar(client)
    assert r.status_code == 201, r.text
    (linha,) = await _linhas(db)
    assert linha.tipo == "produto_removido" and "sem_put" not in linha.dados
    assert len(pedido.puts()) == 1


# ─────────────── M-295: a linha do robô da prioridade no meio ───────────────

# O fone no lote RA (o cadastro já o tem, com o mesmo nome do .sp).
RA = "a003.ra"


@pytest.fixture
def _com_o_ra(monkeypatch):
    monkeypatch.setitem(PID, RA, 16473084590)
    monkeypatch.setitem(NOME, RA, NOME[FONE])


def _rastro_do_robo(antes: str, depois: str, quando: datetime) -> MargemAudit:
    """O rastro que o robô da prioridade deixa em TODA troca, com ou sem linha em ALTERAÇÕES: o
    margem_audit de sempre (`acao` "sku", origem "prioridade_estoque", sem pessoa), com a hora do
    começo da rodada (o `now()` da transação, antes do PUT)."""
    return MargemAudit(
        acao="sku",
        pedido_bling=NUMERO,
        bling_id=str(BLING_ID),
        sku=antes,
        valor_antigo=antes,
        valor_novo=depois,
        origem="prioridade_estoque",
        mudado_por=None,
        created_at=quando,
    )


async def _linha_do_robo(db, antes: str, depois: str, *, minutos_atras: int = 0) -> None:
    """M-295 (02/12/2026): a linha que o robô da prioridade grava quando troca o item (o próprio
    `prioridade_estoque._registrar_alteracao`, "Prioridade .x: antes → depois · Trocado pelo
    sistema", usuário "Sistema") e, como na rodada de verdade, o rastro dela no margem_audit (02/12,
    M295-R1: com a hora do começo da rodada, um pouco antes da linha)."""
    quando = datetime.now(UTC) - timedelta(minutes=minutos_atras)
    db.add(_rastro_do_robo(antes, depois, quando - timedelta(seconds=30)))
    await prioridade_estoque._registrar_alteracao(
        db,
        numero=NUMERO,
        bling_id=BLING_ID,
        troca={"antigo": antes, "alvo": depois, "alvo_nome": None, "qtd": 1},
        tag=depois.rsplit(".", 1)[1],
        quando=quando,
        order={"itens": [{"codigo": antes, "quantidade": 1}]},
    )
    await db.commit()


async def _troca_sem_linha_do_robo(db, antes: str, depois: str, *, minutos_atras: int) -> None:
    """M295-R1 (02/12/2026): uma troca do robô que NÃO grava linha (o lote irmão com saldo, o
    pedido num estoque só levado a outro estoque — item 5 da M-295): só o rastro no margem_audit."""
    db.add(_rastro_do_robo(antes, depois, datetime.now(UTC) - timedelta(minutes=minutos_atras)))
    await db.commit()


async def _incluido_pela_harry(db, harry, sku: str, *, minutos_atras: int) -> None:
    db.add(
        PedidoAlteracao(
            numero=NUMERO,
            bling_id=BLING_ID,
            quando=datetime.now(UTC) - timedelta(minutes=minutos_atras),
            usuario_id=harry.id,
            usuario_nome="harry potter",
            tipo="produto_incluido",
            texto=svc.texto_produto_incluido(NOME[FONE], sku),
            sku_depois=sku,
            nome_depois=NOME[FONE],
            dados={"pedido": {"tipo": "incluir", "sku": sku}, "quantidade": 1, "valor": 0.01},
        )
    )
    await db.commit()


async def test_incluir_nao_toma_a_linha_que_o_robo_trocou(
    client, db, harry, monkeypatch, _com_o_ra
):
    """M-295: a harry incluiu o a003.ra (0,01) e o robô da prioridade o trocou para o a003.sp. A
    linha de 0,01 do a003.sp no pedido é a da troca do robô, não um Incluir sem registro: "já
    está neste pedido", sem chamar nada e sem linha nova (sem isto, o clique registrava um
    Incluir do a003.sp, SEM PUT, no nome de quem clicou)."""
    itens = ((AZUL, 1, 248.0), (ROSA, 1, 298.0), (FONE, 1, 0.01))
    pedido = await _cenario(db, monkeypatch, harry, itens=itens)
    await _incluido_pela_harry(db, harry, RA, minutos_atras=30)
    await _linha_do_robo(db, RA, FONE, minutos_atras=10)

    r = await _incluir(client)
    assert r.status_code == 409
    assert r.json()["detail"] == {
        "code": "ja_no_pedido",
        "message": "a003.sp já está neste pedido.",
    }
    assert pedido.chamadas == []
    assert [(a.tipo, a.usuario_nome) for a in await _linhas(db)] == [
        ("produto_incluido", "harry potter"),
        ("produto_trocado", "Sistema"),
    ]
    # O GET: a troca do robô no alto, o Incluir da harry embaixo.
    g = (await client.get(f"{URL}/alteracoes")).json()
    assert [(a["usuario"], a["texto"]) for a in g["alteracoes"]] == [
        ("Sistema", "Prioridade .sp: a003.ra → a003.sp · Trocado pelo sistema"),
        ("harry potter", svc.texto_produto_incluido(NOME[FONE], RA)),
    ]


async def test_incluir_incerto_do_codigo_que_o_robo_tirou_ainda_registra(
    client, db, harry, monkeypatch, _com_o_ra
):
    """M-295: a harry incluiu o a003.sp, o robô o trocou para o a003.ra e a harry inclui o a003.sp
    de novo — o PUT vale e não responde (`incerto`). A última linha do a003.sp é a troca do robô,
    que o TIROU do pedido: o Incluir de agora não está gravado, e o clique seguinte o registra sem
    PUT (o Incluir antigo, de antes da troca, não o segura)."""
    itens = ((AZUL, 1, 248.0), (ROSA, 1, 298.0), (RA, 1, 0.01))
    await _espelho_do_pedido(db, itens)
    await _cadastro(db, harry)
    pedido = _ligar(monkeypatch, PedidoQueSomeNaConferencia(itens=itens))
    await _incluido_pela_harry(db, harry, FONE, minutos_atras=30)
    await _linha_do_robo(db, FONE, RA, minutos_atras=10)

    pedido.falha_put = "timeout_aplica"
    chave = str(uuid.uuid4())
    r1 = await _incluir(client, chave=chave)
    assert r1.status_code == 409 and r1.json()["detail"]["code"] == "incerto"
    pedido.falha_put = None
    r2 = await _incluir(client, chave=chave)
    assert r2.status_code == 201, r2.text
    assert len(pedido.puts()) == 1
    linhas = await _linhas(db)
    assert [(a.tipo, a.usuario_nome, a.sku_antes, a.sku_depois) for a in linhas] == [
        ("produto_incluido", "harry potter", None, FONE),
        ("produto_trocado", "Sistema", FONE, RA),
        ("produto_incluido", "harry potter", None, FONE),
    ]
    assert linhas[-1].dados["sem_put"] is True


async def test_incluir_nao_toma_o_codigo_que_o_robo_devolveu_sem_linha(
    client, db, harry, monkeypatch, _com_o_ra
):
    """M295-R1 (02/12/2026): a harry incluiu o a003.sp (gravado), o robô o trocou pelo a003.ra
    pela prioridade (com linha) e depois o devolveu ao a003.sp numa troca SEM linha (o lote irmão
    com saldo). A linha de 0,01 do a003.sp é a do Incluir que já está gravado: "já está neste
    pedido", sem chamar nada e sem linha nova, como antes da M-295 (sem isto, o clique registrava
    um 2º Incluir do a003.sp, SEM PUT, no nome de quem clicou, e TOTAIS somava 0,01 de novo)."""
    itens = ((AZUL, 1, 248.0), (ROSA, 1, 298.0), (FONE, 1, 0.01))
    pedido = await _cenario(db, monkeypatch, harry, itens=itens)
    await _incluido_pela_harry(db, harry, FONE, minutos_atras=30)
    await _linha_do_robo(db, FONE, RA, minutos_atras=10)
    await _troca_sem_linha_do_robo(db, RA, FONE, minutos_atras=5)

    r = await _incluir(client)
    assert r.status_code == 409
    assert r.json()["detail"] == {
        "code": "ja_no_pedido",
        "message": "a003.sp já está neste pedido.",
    }
    assert pedido.chamadas == []
    assert [(a.tipo, a.usuario_nome, a.sku_antes, a.sku_depois) for a in await _linhas(db)] == [
        ("produto_incluido", "harry potter", None, FONE),
        ("produto_trocado", "Sistema", FONE, RA),
    ]


async def test_incluir_incerto_registra_quando_o_robo_tirou_o_codigo_de_novo(
    client, db, harry, monkeypatch, _com_o_ra
):
    """M295-R1 (02/12/2026): o robô devolveu o a003.sp sem linha e o TIROU de novo (a003.sp →
    a003.ra, também sem linha) antes de a harry incluí-lo outra vez — o PUT vale e não responde.
    A troca mais nova do robô com o a003.sp o tirou do pedido: a linha de 0,01 de agora não é
    dele, é o Incluir que ainda não foi gravado, e o clique seguinte o registra sem PUT."""
    itens = ((AZUL, 1, 248.0), (ROSA, 1, 298.0), (RA, 1, 0.01))
    await _espelho_do_pedido(db, itens)
    await _cadastro(db, harry)
    pedido = _ligar(monkeypatch, PedidoQueSomeNaConferencia(itens=itens))
    await _incluido_pela_harry(db, harry, FONE, minutos_atras=30)
    await _linha_do_robo(db, FONE, RA, minutos_atras=10)
    await _troca_sem_linha_do_robo(db, RA, FONE, minutos_atras=7)
    await _troca_sem_linha_do_robo(db, FONE, RA, minutos_atras=5)

    pedido.falha_put = "timeout_aplica"
    chave = str(uuid.uuid4())
    r1 = await _incluir(client, chave=chave)
    assert r1.status_code == 409 and r1.json()["detail"]["code"] == "incerto"
    pedido.falha_put = None
    r2 = await _incluir(client, chave=chave)
    assert r2.status_code == 201, r2.text
    assert len(pedido.puts()) == 1
    linhas = await _linhas(db)
    assert [(a.tipo, a.usuario_nome, a.sku_depois) for a in linhas] == [
        ("produto_incluido", "harry potter", FONE),
        ("produto_trocado", "Sistema", RA),
        ("produto_incluido", "harry potter", FONE),
    ]
    assert linhas[-1].dados["sem_put"] is True


async def test_tirar_nao_toma_a_troca_do_robo_por_um_tirar(
    client, db, harry, monkeypatch, _com_o_ra
):
    """M-295: o Tirar do a003.sp fica `incerto` sem ter valido (o pendente fica) e, antes do
    clique seguinte, o robô troca o a003.sp pelo a003.ra. O código sumiu do pedido pela TROCA,
    não pelo Tirar (o valor não passou para o b007.20): "não está mais no pedido", sem PUT, sem
    registro, e o pendente sai."""
    itens = ((AZUL, 1, 248.0), (ROSA, 1, 298.0), (FONE, 1, 49.9))
    await _espelho_do_pedido(db, itens)
    await _cadastro(db, harry)
    pedido = _ligar(monkeypatch, PedidoQueSomeNaConferencia(itens=itens))
    pedido.falha_put = "timeout"  # o PUT não aplica e os 3 GETs falham
    chave = str(uuid.uuid4())
    r1 = await _tirar(client, FONE, AZUL, chave=chave)
    assert r1.status_code == 409 and r1.json()["detail"]["code"] == "incerto"
    assert [a.tipo for a in await _linhas(db)] == ["produto_removido_pendente"]

    # O robô troca o fone pelo do lote RA: no pedido, na cópia dele e a linha dele.
    pedido.falha_put = None
    linha_do_fone = pedido.order["itens"][2]
    linha_do_fone.update({"codigo": RA, "produto": {"id": PID[RA]}})
    await db.execute(
        update(BlingOrder)
        .where(BlingOrder.numero == NUMERO, BlingOrder.item_codigo == FONE)
        .values(item_codigo=RA, item_produto_id=PID[RA])
    )
    await db.commit()
    await _linha_do_robo(db, FONE, RA)

    r2 = await _tirar(client, FONE, AZUL, chave=chave)
    assert r2.status_code == 409 and r2.json()["detail"]["code"] == "item_nao_encontrado"
    assert len(pedido.puts()) == 1
    assert [(a.tipo, a.usuario_nome) for a in await _linhas(db)] == [("produto_trocado", "Sistema")]


async def test_tirar_incerto_com_a_linha_do_robo_no_meio_registra(
    client, db, harry, monkeypatch, _com_o_ra
):
    """M-295: o a003.sp chegou ao pedido pela troca do robô (a003.ra → a003.sp) e a harry o tira:
    o PUT vale e não responde. A troca do robô (a última linha do código) não é um Tirar: o
    clique seguinte vê o Tirar feito e o registra sem PUT, no nome de quem clicou."""
    itens = ((AZUL, 1, 248.0), (ROSA, 1, 298.0), (FONE, 1, 49.9))
    await _espelho_do_pedido(db, itens)
    await _cadastro(db, harry)
    pedido = _ligar(monkeypatch, PedidoQueSomeNaConferencia(itens=itens))
    await _linha_do_robo(db, RA, FONE, minutos_atras=10)

    pedido.falha_put = "timeout_aplica"
    chave = str(uuid.uuid4())
    r1 = await _tirar(client, FONE, AZUL, chave=chave)
    assert r1.status_code == 409 and r1.json()["detail"]["code"] == "incerto"
    pedido.falha_put = None
    r2 = await _tirar(client, FONE, AZUL, chave=chave)
    assert r2.status_code == 201, r2.text
    assert len(pedido.puts()) == 1
    linhas = await _linhas(db)
    assert [(a.tipo, a.usuario_nome, a.sku_antes) for a in linhas] == [
        ("produto_trocado", "Sistema", RA),
        ("produto_removido", "harry potter", FONE),
    ]
    assert linhas[-1].dados["sem_put"] is True


# ── O pedido fake: tirar o ÚNICO produto, só com os pedidos no ERP próprio (07/12/2026) ──
#
# Este arquivo segura a chave de reserva (o PUT na conta, `_incluir_pelo_bling`). De fábrica a
# lixeira do único grava só no DaVinci (17/12/2026): test_pedido_alterar_tirar_pelo_davinci.py.


@pytest.fixture
def no_erp(monkeypatch):
    """O dia da troca: o cliente de pedidos fala com o ERP próprio (`bling_e_o_erp`)."""
    monkeypatch.setattr(svc, "bling_e_o_erp", lambda: True)


async def test_tirar_o_unico_com_o_sistema_de_antes_segue_recusado(client, db, harry, monkeypatch):
    """Lá o pedido não fica sem item (o fake leva o fake.fake): sem quem receba o valor, 422 sem
    chamar nada; e a lixeira não aparece no pedido de 1 produto."""
    pedido = await _cenario(db, monkeypatch, harry, itens=((AZUL, 1, 546.0),))
    g = (await client.get(f"{URL}/alteracoes")).json()
    assert (g["pode_tirar"], g["pode_tirar_o_unico"]) == (False, False)
    r = await _tirar(client, AZUL, "")
    assert r.status_code == 422 and r.json()["detail"]["code"] == "campos_vazios_tirar"
    assert [c for c in pedido.chamadas if c[0] != "SALDOS"] == []
    assert await _linhas(db) == []


async def test_tirar_o_unico_no_erp_deixa_o_pedido_sem_produto(
    client, db, harry, monkeypatch, no_erp, _ambiente
):
    pedido = await _cenario(db, monkeypatch, harry, itens=((AZUL, 1, 546.0),))
    g = (await client.get(f"{URL}/alteracoes")).json()
    assert (g["pode_tirar"], g["pode_tirar_o_unico"]) == (False, True)
    r = await _tirar(client, AZUL, "")
    assert r.status_code == 201, r.text
    saida = r.json()
    # O corpo: sem item nenhum e com o desconto zerado; o resto como veio.
    (body,) = pedido.puts()
    assert body["itens"] == [] and body["desconto"] == {"valor": 0, "unidade": "REAL"}
    assert body["observacoes"] == "obs do pedido" and body["situacao"] == {"id": 6}
    assert body["parcelas"] == PARCELAS
    # A alteração e o aviso: o pedido ficou sem produto, não há nota a emitir (17/12/2026: no
    # lugar do "confira o pedido antes de emitir a nota").
    alteracao = saida["alteracao"]
    assert alteracao["texto"] == (
        f"Produto tirado: {NOME[AZUL]} ({AZUL}) · Qtd 1 · 546,00; o pedido ficou sem produto"
    )
    assert (alteracao["sku_antes"], alteracao["sku_recebe"]) == (AZUL, None)
    assert saida["aviso"] == (
        "Produto tirado: o pedido ficou sem produto (o total da venda mudou de 543,00 para "
        "0,00). Não há nota a emitir."
    )
    assert (saida["pode_tirar"], saida["pode_tirar_o_unico"]) == (False, False)
    # A tela: sem a lista da venda na loja e com os totais do espelho (a retirada pelo PUT na conta
    # não fica em `pedido_ajuste_local`; vale o espelho sem item depois de um produto tirado).
    sem = (saida["sem_produto"], saida["produtos_sem_produto"], saida["total_sem_produto"])
    assert sem == (True, 0.0, 0.0)
    fat = (await db.execute(select(NfFaturamento))).scalar_one()
    assert fat.status_faturamento == "erro" and f"Tirar {AZUL}" in fat.erro_faturamento
    assert "Não há nota a emitir" in fat.erro_faturamento
    # O espelho: a linha do pedido fica, sem item, com o total novo e `Aprovado` na Margem.
    assert await _espelho(db) == [
        (0, None, None, None, None, Decimal("0.00"), Decimal("0.00"), "Aprovado")
    ]
    assert [k["pedido_bling"] for k in _ambiente] == [NUMERO]  # o retrato da Margem refeito
    # O mesmo clique de novo não manda outro PUT; outro clique já não acha o produto.
    assert len(await _linhas(db)) == 1
    r2 = await _tirar(client, AZUL, "")
    assert r2.status_code == 409 and r2.json()["detail"]["code"] == "item_nao_encontrado"
    assert len(pedido.puts()) == 1


async def test_tirar_o_unico_no_erp_so_quando_e_o_unico(client, db, harry, monkeypatch, no_erp):
    """Com 2 produtos, sem quem receba o valor é 422; e o pedido lido na hora com outro produto
    além do tirado também recusa, sem PUT."""
    pedido = await _cenario(db, monkeypatch, harry)
    g = (await client.get(f"{URL}/alteracoes")).json()
    assert (g["pode_tirar"], g["pode_tirar_o_unico"]) == (True, False)
    r = await _tirar(client, ROSA, "")
    assert r.status_code == 422 and r.json()["detail"]["code"] == "campos_vazios_tirar"
    assert pedido.puts() == [] and await _linhas(db) == []
    # O caminho de sempre continua: com quem recebe, o valor passa.
    assert (await _tirar(client)).status_code == 201


async def test_tirar_o_unico_espelho_atrasado_e_pedido_com_dois_recusa(
    client, db, harry, monkeypatch, no_erp
):
    await _espelho_do_pedido(db, ((AZUL, 1, 546.0),))
    await _cadastro(db, harry)
    pedido = _ligar(monkeypatch, PedidoFalso())  # ao vivo o pedido tem os dois
    r = await _tirar(client, AZUL, "")
    assert r.status_code == 422 and r.json()["detail"]["code"] == "campos_vazios_tirar"
    assert pedido.puts() == [] and await _linhas(db) == []


@pytest.mark.parametrize("como", ["outra_chave", "aviso_antes"])
async def test_tirar_o_unico_incerto_e_o_clique_seguinte_registra_sem_put(
    client, db, harry, monkeypatch, no_erp, como
):
    """O PUT vale e não responde, os GETs da conferência falham → `incerto`. O clique seguinte
    (mesmo depois de o aviso do pedido gravar o pedido sem produto no espelho) vê o Tirar feito
    e registra SEM PUT."""
    itens = ((AZUL, 2, 273.0),)
    await _espelho_do_pedido(db, itens)
    await _cadastro(db, harry)
    pedido = _ligar(monkeypatch, PedidoQueSomeNaConferencia(itens=itens))
    pedido.falha_put = "timeout_aplica"
    r = await _tirar(client, AZUL, "")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "incerto"
    assert [a.tipo for a in await _linhas(db)] == [svc.TIPO_PRODUTO_REMOVIDO_PENDENTE]
    assert pedido.order["itens"] == []
    pedido.falha_put = None
    if como == "aviso_antes":
        await _aviso_do_pedido(pedido.order)
        assert [linha[:4] for linha in await _espelho(db)] == [(0, None, None, None)]
    r = await _tirar(client, AZUL, "")
    assert r.status_code == 201, r.text
    assert len(pedido.puts()) == 1  # o do primeiro clique: o segundo só registrou
    (alteracao,) = await _linhas(db)
    assert alteracao.tipo == svc.TIPO_PRODUTO_REMOVIDO and alteracao.dados["sem_put"] is True
    assert alteracao.texto.endswith("· Qtd 2 · 546,00; o pedido ficou sem produto")


def test_o_corpo_e_as_conferencias_do_unico_produto_puros():
    order = PedidoFalso(itens=((AZUL, 2, 273.0),)).order
    body, r = svc.corpo_para_tirar_o_unico(order, sku=AZUL.upper())
    assert (r.codigo, r.quantidade, r.valor, r.codigo_recebe) == (AZUL, 2, Decimal("546.00"), "")
    assert svc.corpo_so_tira_o_unico(order, body, AZUL)
    # Qualquer outra mudança no corpo é pega.
    assert not svc.corpo_so_tira_o_unico(order, {**body, "observacoes": "outra"}, AZUL)
    assert not svc.corpo_so_tira_o_unico(order, {**body, "desconto": {"valor": 3.0}}, AZUL)
    assert not svc.corpo_so_tira_o_unico(order, {**body, "itens": order["itens"]}, AZUL)
    dois = PedidoFalso().order
    assert not svc.corpo_so_tira_o_unico(dois, svc._corpo_base(dois) | {"itens": []}, AZUL)
    with pytest.raises(svc.AlteracaoRecusada) as recusa:
        svc.corpo_para_tirar_o_unico(dois, sku=AZUL)
    assert recusa.value.code == "campos_vazios_tirar"
    # O clique seguinte: bate só com o pedido sem produto e o de antes só com aquele código.
    antes = svc._linhas_do_pedido(order)
    assert svc.retirada_do_unico_feita(antes, {**order, "itens": []}, sku=AZUL).valor == Decimal(
        "546.00"
    )
    assert svc.retirada_do_unico_feita(antes, order, sku=AZUL) is None
    assert svc.retirada_do_unico_feita(svc._linhas_do_pedido(dois), {"itens": []}, sku=AZUL) is None
    assert svc.tirar_o_unico_liberado() is False
