"""M-180 (29/11/2026) — Pedidos 2 › resumo › ALTERAÇÕES e "Alterar" o produto (servidor).

`routers/pedido_alteracoes.py` + `services/pedido_alteracoes.py`. O Bling é FALSO (nada sai
daqui): registra cada chamada e aplica o PUT no pedido dele, como o de verdade. O exemplo é o do
pedido do dono: o 310854 (marquezini, Mercado Livre, Em aberto, 2 kits), "Alterar" no kit
b112.16.20.24 → b111.16.20.24 (Qtd 1 e 639,73 ficam), pela harry potter.

O que estes testes seguram:
- a troca boa: UM PUT (o item novo sem `id`, a mesma quantidade e o mesmo valor, a linha "TROCA"
  nas Observações), nenhuma troca de situação, 1 linha gravada com o login e a hora de Brasília,
  o espelho do item trocado com a situação, a quantidade, o valor e o pino iguais;
- 11/12/2026 (Marco: "em qualquer etapa sem travas"): a troca vale em qualquer situação, com
  nota, na fila ou em emissão (a nota só vira o `aviso_nota` do GET) e com o antigo com estoque;
- erro do Bling (4xx, sem resposta, sem leitura) = nada gravado, frase sem citar o Bling;
- sem permissão = 403 (quem não vê o Pedidos 2; quem não pode a troca do Atendimento);
- a chave da tela (Idempotency-Key) e o lock dos robôs da NF e da prioridade;
- M-190 (30/11/2026): o GET traz o estoque de cada produto (o saldo ao vivo e a falta para ESTE
  pedido: Em aberto pela conta FIFO do robô da NF; 83955/83962 pelo saldo < quantidade) e a troca
  só grava com o novo com saldo ≥ quantidade.
"""

from __future__ import annotations

import copy
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import delete, func, select, text

import app.db as _db
from app.config import get_settings
from app.models import (
    AtendimentoAutomacaoRegistro,
    AtendimentoBrinde,
    AtendimentoPedidoComprador,
    AtendimentoTroca,
    BlingOrder,
    Integration,
    IntegrationPlatform,
    NfCommand,
    NfFaturamento,
    NfNota,
    Product,
    StoreInfo,
    UserRole,
)
from app.models.pedido_situacao import PedidoAlteracao
from app.routers import pedido_alteracoes as rota_alteracoes
from app.schemas.atendimento_painel import CupomOut
from app.services import (
    erp_acesso,
    nf_auto_enfileirar,
    nf_emissao_gerar,
    pedido_nota,
    prioridade_estoque,
    verificar_margem,
)
from app.services import pedido_alteracoes as svc
from app.services.advisory_lock import SYNC_NAMESPACE
from app.services.atendimento import brinde, painel, troca
from tests.test_atendimento_cupom_m887 import CHAVES as CHAVES_DO_CUPOM
from tests.test_atendimento_cupom_m887 import OFERTA as TEXTO_DA_OFERTA
from tests.test_atendimento_cupom_m887 import PEDIDO as PEDIDO_DO_CUPOM
from tests.test_atendimento_cupom_m887 import Caso as CasoDoCupom

NUMERO = "310854"
BLING_ID = 27535295795
NUMEROLOJA = "2000016301250687"
ROSA, AZUL_CLARO, SINAL = "b112.16.20.24", "b111.16.20.24", "b115.16.20.24"
NOME = {
    ROSA: "Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Rosa",
    AZUL_CLARO: "Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Azul Claro",
    SINAL: "Kit Malas sinal P8 tamanho 16.20.24 Polegadas - Azul",
}
PID = {ROSA: 9112, AZUL_CLARO: 9111, SINAL: 9115}
VALOR = {SINAL: 678.88, ROSA: 639.73}
# M-190: o saldo ao vivo (`saldoVirtualTotal`) de cada produto. O Rosa do pedido está em falta (o
# 310854 é o único que segura a peça e o saldo está -1: a conta FIFO diz que falta para ele).
SALDOS = {PID[ROSA]: -1, PID[AZUL_CLARO]: 4, PID[SINAL]: 4}
URL = f"/api/pedidos-venda/{NUMERO}"
TEXTO_DO_PEDIDO = (
    "Produto trocado: Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Rosa (b112.16.20.24) → "
    "Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Azul Claro (b111.16.20.24)"
)
# Chaves de lock só deste arquivo (outro processo no mesmo banco pode estar rodando o sweep de
# verdade): o mecanismo é o mesmo; `test_os_locks_sao_os_dos_robos` confere as de verdade.
CHAVES_DO_TESTE = ((SYNC_NAMESPACE, 0x616C7431), (SYNC_NAMESPACE, 0x616C7432))


def _http(status: int, corpo: str = "{}") -> httpx.HTTPStatusError:
    req = httpx.Request("PUT", f"https://api.bling.com.br/Api/v3/pedidos/vendas/{BLING_ID}")
    return httpx.HTTPStatusError(
        str(status), request=req, response=httpx.Response(status, request=req, text=corpo)
    )


class BlingFalso:
    """O pedido 310854 no Bling. `falha_put`: None | "4xx" | "timeout" (não aplicou) |
    "timeout_aplica" (aplicou e não respondeu). `falha_get` = quantos GETs do pedido falham daqui
    em diante. `antes_do_get` = gancho chamado ANTES de responder o GET."""

    def __init__(self, *, situacao: int = 6, nota: int = 0):
        self.order = {
            "id": BLING_ID,
            "numero": NUMERO,
            "numeroLoja": NUMEROLOJA,
            "situacao": {"id": situacao, "valor": 0},
            "observacoes": "obs antiga do pedido",
            "contato": {"id": 1, "nome": "Cliente"},
            "loja": {"id": 203},
            "notaFiscal": {"id": nota},
            "transporte": {"frete": 0, "contato": {"id": 0}, "volumes": []},
            "desconto": {"valor": 3.0, "unidade": "REAL"},
            "totalProdutos": 1318.61,
            "total": 1315.61,
            "itens": [
                {
                    "id": 500 + n,
                    "codigo": sku,
                    "quantidade": 1,
                    "valor": VALOR[sku],
                    "desconto": 0,
                    "descricao": NOME[sku],
                    "produto": {"id": PID[sku]},
                }
                for n, sku in enumerate((SINAL, ROSA))
            ],
        }
        self.produtos = {
            sku.lower(): {"id": PID[sku], "sku": sku, "name": NOME[sku]}
            for sku in (ROSA, AZUL_CLARO, SINAL)
        }
        self.saldos = dict(SALDOS)
        self.chamadas: list[tuple] = []
        self.falha_get = 0
        self.falha_put: str | None = None
        self.falha_produto = False
        self.falha_saldos = False
        self.antes_do_get = None

    def puts(self):
        return [c[1] for c in self.chamadas if c[0] == "PUT"]

    def ordem(self):
        """As chamadas sem as leituras de saldo (o estoque da M-190 tem teste próprio)."""
        return [c[0] for c in self.chamadas if c[0] != "SALDOS"]

    async def _request(self, method, path, params=None, **kw):
        """`GET /estoques/saldos` (o `routers/nf._saldos_bling`): virtual e físico (o físico = o
        virtual + a peça reservada pelo pedido)."""
        assert (method, path) == ("GET", "/estoques/saldos"), (method, path)
        ids = [int(v) for _k, v in params]
        self.chamadas.append(("SALDOS", tuple(sorted(ids))))
        if self.falha_saldos:
            raise httpx.ReadTimeout("o Bling não respondeu")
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

    async def get_order(self, bling_id):
        self.chamadas.append(("GET", bling_id))
        if self.antes_do_get is not None:
            await self.antes_do_get()
        if self.falha_get:
            self.falha_get -= 1
            raise httpx.ReadTimeout("o Bling não respondeu")
        return copy.deepcopy(self.order)

    async def update_order(self, bling_id, body):
        self.chamadas.append(("PUT", copy.deepcopy(body)))
        if self.falha_put == "4xx":
            raise _http(
                400,
                '{"error":{"type":"VALIDATION_ERROR","fields":[{"code":67,'
                '"msg":"Estoque insuficiente do produto"},{"code":1,'
                '"msg":"Confira no Bling"}]}}',
            )
        if self.falha_put in ("429", "503"):  # não aplicou (depois das tentativas do cliente)
            raise _http(int(self.falha_put))
        if self.falha_put in (None, "timeout_aplica"):
            self.order["itens"] = [
                {**it, "id": it.get("id") or 900 + n} for n, it in enumerate(body["itens"])
            ]
            self.order["observacoes"] = body.get("observacoes")
            self.order["situacao"] = {**self.order["situacao"], **(body.get("situacao") or {})}
            produtos = sum(float(i["valor"]) * float(i["quantidade"]) for i in body["itens"])
            self.order["totalProdutos"] = round(produtos, 2)
            self.order["total"] = round(produtos - float(body["desconto"]["valor"]), 2)
        if self.falha_put in ("timeout", "timeout_aplica"):
            raise httpx.ReadTimeout("sem resposta")
        return {}

    async def update_order_situacao(self, bling_id, situacao_id):  # nunca deve ser chamado
        self.chamadas.append(("PATCH", situacao_id))
        return True

    async def find_active_product_by_sku(self, sku, *, estrito=False):
        self.chamadas.append(("PRODUTO", sku))
        if self.falha_produto:
            raise httpx.ReadTimeout("429")
        p = self.produtos.get(sku.strip().lower())
        return {**p, "stock": self.saldos.get(p["id"])} if p else None


# ─────────────── as chaves e os falsos ───────────────


@pytest.fixture(autouse=True)
def _ambiente(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "atendimento_usuarios", "")
    monkeypatch.setattr(svc, "ESPERAS_CONFERENCIA_S", (0.0, 0.0, 0.0))
    monkeypatch.setattr(svc, "ESPERAS_DOS_ROBOS_S", (0.0,))
    monkeypatch.setattr(svc, "CHAVES_DOS_ROBOS", CHAVES_DO_TESTE)
    # 11/12/2026: o Alterar de fábrica grava só no DaVinci
    # (`test_pedido_alterar_tirar_pelo_davinci.py`). Este arquivo segura o caminho de reserva: o
    # PUT no pedido da conta de origem.
    monkeypatch.setattr(svc, "_incluir_pelo_bling", lambda: True)
    esquecidas: list = []

    async def _esquecer(bling_id):
        esquecidas.append(bling_id)

    monkeypatch.setattr(painel, "invalidar_observacoes", _esquecer)
    return esquecidas


@pytest.fixture(autouse=True)
def _retratos(monkeypatch):
    """O retrato da Margem lê a função pesada do banco: aqui só o pedido dele, gravado."""
    retratos: list = []

    async def _retrato(session, **kw):
        retratos.append(kw)

    monkeypatch.setattr(verificar_margem, "refresh_silent", _retrato)
    return retratos


def _ligar(monkeypatch, bling: BlingFalso | None) -> BlingFalso | None:
    async def _b(session):
        return bling

    monkeypatch.setattr(svc, "_cliente_bling", _b)
    # A conta FIFO do robô da NF (M-190) lê o saldo pelo cliente dela.
    monkeypatch.setattr(nf_emissao_gerar, "_bling_client_opt", _b)
    return bling


@pytest.fixture
async def harry(db, make_user, auth_as, monkeypatch):
    """A harry potter: admin, liberada no ERP (vê o Pedidos 2) e pode a troca do Atendimento."""
    u = await make_user(role=UserRole.ADMIN, email="harry@davinci-test.com")
    u.name = "harry potter"
    await db.commit()
    await db.refresh(u)
    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({u.email}))
    auth_as(u)
    return u


async def _pedido(db, *, situacao="6", status="Aprovado"):
    for n, sku in enumerate((SINAL, ROSA)):
        db.add(
            BlingOrder(
                bling_id=BLING_ID,
                item_index=n,
                numero=NUMERO,
                numeroloja=NUMEROLOJA,
                situacao=situacao,
                loja="203",
                item_id=500 + n,
                item_codigo=sku,
                item_produto_id=PID[sku],
                item_descricao=NOME[sku],
                item_quantidade=1,
                itemvalor=VALOR[sku],
                preco_custo=300.0,
                totalprodutos=1318.61,
                total=1315.61,
                status=status,
                data=datetime.now(UTC) - timedelta(days=2),
            )
        )
    await db.commit()


async def _produtos(db, dono, *, azul_situacao="A"):
    for sku, situacao, custo in (
        (ROSA, "A", "301.5"),
        (AZUL_CLARO, azul_situacao, "312.25"),
        (SINAL, "A", "320"),
    ):
        db.add(
            Product(
                user_id=dono.id,
                sku=sku,
                name=NOME[sku],
                situacao=situacao,
                formato="E",
                bling_cost_price=Decimal(custo),
                bling_product_id=PID[sku],
            )
        )
    await db.commit()


async def _cenario(db, monkeypatch, dono, *, situacao="6", bling_situacao=6, nota=0):
    await _pedido(db, situacao=situacao)
    await _produtos(db, dono)
    return _ligar(monkeypatch, BlingFalso(situacao=bling_situacao, nota=nota))


async def _trocar(client, *, antes=ROSA, depois=AZUL_CLARO, chave=None, numero=NUMERO):
    return await client.post(
        f"/api/pedidos-venda/{numero}/trocar-produto",
        json={"sku_antes": antes, "sku_depois": depois},
        headers={"Idempotency-Key": chave or str(uuid.uuid4())},
    )


async def _linhas(db) -> list[PedidoAlteracao]:
    return list((await db.execute(select(PedidoAlteracao))).scalars().all())


async def _espelho(db) -> list[tuple]:
    return [
        tuple(r)
        for r in (
            await db.execute(
                select(
                    BlingOrder.item_index,
                    BlingOrder.situacao,
                    BlingOrder.item_codigo,
                    BlingOrder.item_quantidade,
                    func.round(BlingOrder.itemvalor, 2),
                    BlingOrder.status,
                ).order_by(BlingOrder.item_index)
            )
        ).all()
    ]


ESPELHO_ANTES = [
    (0, "6", SINAL, 1, Decimal("678.88"), "Aprovado"),
    (1, "6", ROSA, 1, Decimal("639.73"), "Aprovado"),
]


def _sem_bling_no_texto(r) -> None:
    assert "bling" not in r.text.lower()


# ─────────────── a troca boa ───────────────


async def test_troca_ok_grava_uma_linha_e_nao_muda_situacao_quantidade_valor(
    client, db, harry, monkeypatch, _ambiente
):
    bling = await _cenario(db, monkeypatch, harry)
    antes = copy.deepcopy(bling.order)

    r = await _trocar(client)

    assert r.status_code == 201, r.text
    corpo = r.json()
    a = corpo["alteracao"]
    assert a["usuario"] == "harry potter"
    assert a["tipo"] == "produto_trocado"
    assert a["texto"] == TEXTO_DO_PEDIDO
    assert (a["sku_antes"], a["nome_antes"], a["sku_depois"], a["nome_depois"]) == (
        ROSA,
        NOME[ROSA],
        AZUL_CLARO,
        NOME[AZUL_CLARO],
    )
    # Hora de Brasília, pronta para a tela.
    quando = datetime.fromisoformat(a["quando"])
    assert a["quando"].endswith("-03:00")
    assert abs(quando - datetime.now(UTC)) < timedelta(minutes=1)
    assert a["data"] == quando.strftime("%d/%m/%Y") and a["hora"] == quando.strftime("%H:%M")
    assert corpo["alteracoes"] == [a]
    assert corpo["pode_alterar"] is True
    # M-190 item 7: o produto novo com o estoque relido no servidor (sem falta: sem "Alterar").
    assert corpo["estoque"] == {
        SINAL: {"disponivel": 4, "falta": False},
        AZUL_CLARO: {"disponivel": 4, "falta": False},
    }

    # No Bling: o produto (com o saldo do novo), o GET (o último antes do PUT) e UM PUT. Nenhuma
    # troca de situação. Desde 11/12/2026 a troca não lê mais o saldo do produto de antes.
    assert bling.ordem() == ["PRODUTO", "GET", "PUT"]
    tipos = [c[0] for c in bling.chamadas]
    assert tipos[: tipos.index("GET")] == ["PRODUTO"]
    (body,) = bling.puts()
    assert body["situacao"] == {"id": 6}
    assert "total" not in body and "totalProdutos" not in body
    sinal, novo = body["itens"]
    assert sinal == antes["itens"][0]  # o outro kit fica como estava (com o id)
    assert "id" not in novo  # item NOVO: o Bling refaz a composição do kit
    assert (novo["codigo"], novo["produto"], novo["descricao"]) == (
        AZUL_CLARO,
        {"id": PID[AZUL_CLARO]},
        NOME[AZUL_CLARO],
    )
    assert (novo["quantidade"], novo["valor"], novo["desconto"]) == (1, 639.73, 0)
    hoje = datetime.now(svc._BRT).strftime("%d/%m")
    assert body["observacoes"] == (
        f"{hoje} - TROCA {ROSA} -> {AZUL_CLARO} - Pedidos 2/harry potter\nobs antiga do pedido"
    )
    # O pedido no Bling: a mesma situação, quantidade, valor e total.
    assert bling.order["situacao"]["id"] == 6
    assert (bling.order["totalProdutos"], bling.order["total"]) == (1318.61, 1315.61)
    assert [(i["quantidade"], i["valor"]) for i in bling.order["itens"]] == [
        (1, 678.88),
        (1, 639.73),
    ]

    # No banco: 1 linha, com o login e o id da sessão; o espelho com o item novo e o resto igual.
    (linha,) = await _linhas(db)
    assert (linha.numero, linha.bling_id, linha.usuario_id, linha.usuario_nome) == (
        NUMERO,
        BLING_ID,
        harry.id,
        "harry potter",
    )
    assert linha.texto == TEXTO_DO_PEDIDO
    assert linha.dados["quantidade"] == 1 and linha.dados["valor"] == 639.73
    assert linha.dados["situacao"] == "6"
    espelho = await _espelho(db)
    assert espelho == [ESPELHO_ANTES[0], (1, "6", AZUL_CLARO, 1, Decimal("639.73"), "Aprovado")]
    custo, pid, descricao = (
        await db.execute(
            select(
                BlingOrder.preco_custo, BlingOrder.item_produto_id, BlingOrder.item_descricao
            ).where(BlingOrder.item_index == 1)
        )
    ).one()
    assert (custo, pid, descricao) == (312.25, PID[AZUL_CLARO], NOME[AZUL_CLARO])
    # Sem a troca do Atendimento (nem o registro dela).
    assert (await db.scalar(select(func.count()).select_from(AtendimentoTroca))) == 0
    # O painel do Atendimento esquece as Observações guardadas.
    assert _ambiente == [BLING_ID]

    # Reabrir: o GET traz a alteração, ainda pode alterar e (M-190) o estoque de cada produto.
    chamadas = len(bling.chamadas)
    g = await client.get(f"{URL}/alteracoes")
    assert g.status_code == 200
    assert g.json() == {
        "numero": NUMERO,
        "pode_alterar": True,
        "motivo": None,
        "aviso_nota": None,
        "pode_incluir": True,
        "pode_tirar": True,
        "pode_tirar_o_unico": False,
        "incluidos": [],
        "estoque": corpo["estoque"],
        "sem_produto": False,
        "total_sem_produto": None,
        "produtos_sem_produto": None,
        "alteracoes": [a],
    }
    # O GET só lê o saldo (nada de pedido, produto ou PUT).
    assert {c[0] for c in bling.chamadas[chamadas:]} == {"SALDOS"}


async def test_o_alterar_refaz_o_retrato_da_margem_por_inteiro(
    client, db, harry, monkeypatch, _retratos
):
    """M-889: o caminho de reserva (o PUT) também refaz o retrato, e relê a linha decidida; a
    recusa não refaz nada."""
    await _cenario(db, monkeypatch, harry)
    r = await _trocar(client, depois=ROSA)
    assert r.status_code == 409 and _retratos == []
    r = await _trocar(client)
    assert r.status_code == 201, r.text
    assert _retratos == [{"pedido_bling": NUMERO, "forcar": True}]


async def test_segunda_troca_vem_no_alto_e_usa_o_item_do_espelho(client, db, harry, monkeypatch):
    """Depois do Salvar, o produto do pedido é o novo: a próxima troca parte dele e a lista vem
    da mais nova para a mais velha."""
    bling = await _cenario(db, monkeypatch, harry)
    r1 = await _trocar(client)
    assert r1.status_code == 201, r1.text
    # Agora é o Azul Claro que ficou sem peça e o Rosa voltou a ter.
    bling.saldos.update({PID[AZUL_CLARO]: -1, PID[ROSA]: 4})
    r2 = await _trocar(client, antes=AZUL_CLARO, depois=ROSA)
    assert r2.status_code == 201, r2.text
    ids = [x["id"] for x in r2.json()["alteracoes"]]
    assert ids == [r2.json()["alteracao"]["id"], r1.json()["alteracao"]["id"]]
    assert r2.json()["alteracao"]["texto"] == (
        f"Produto trocado: {NOME[AZUL_CLARO]} ({AZUL_CLARO}) → {NOME[ROSA]} ({ROSA})"
    )
    assert await _espelho(db) == ESPELHO_ANTES


@pytest.mark.parametrize("situacao", [83955, 83962])
async def test_aguardando_e_verificar_cancelamento_tambem_trocam_sem_mudar_a_situacao(
    client, db, harry, monkeypatch, situacao
):
    bling = await _cenario(db, monkeypatch, harry, situacao=str(situacao), bling_situacao=situacao)
    r = await _trocar(client)
    assert r.status_code == 201, r.text
    (body,) = bling.puts()
    assert body["situacao"] == {"id": situacao}
    assert bling.order["situacao"]["id"] == situacao
    assert not [c for c in bling.chamadas if c[0] == "PATCH"]
    assert {e[1] for e in await _espelho(db)} == {str(situacao)}


async def test_mesma_chave_devolve_a_mesma_sem_refazer_e_outro_corpo_e_409(
    client, db, harry, monkeypatch
):
    bling = await _cenario(db, monkeypatch, harry)
    chave = str(uuid.uuid4())
    r1 = await _trocar(client, chave=chave)
    assert r1.status_code == 201, r1.text
    chamadas = list(bling.chamadas)

    r2 = await _trocar(client, chave=chave)
    assert r2.status_code == 201
    assert r2.json()["alteracao"] == r1.json()["alteracao"]
    # Nada refeito: só o estoque da resposta é relido.
    assert bling.chamadas[: len(chamadas)] == chamadas
    assert {c[0] for c in bling.chamadas[len(chamadas) :]} == {"SALDOS"}
    assert len(await _linhas(db)) == 1

    chamadas = list(bling.chamadas)
    r3 = await _trocar(client, chave=chave, depois=SINAL)
    assert r3.status_code == 409
    assert r3.json()["detail"]["code"] == "idempotency_conflito"
    assert bling.chamadas == chamadas
    assert len(await _linhas(db)) == 1


async def test_put_sem_resposta_que_aplicou_conta_como_feito(client, db, harry, monkeypatch):
    bling = await _cenario(db, monkeypatch, harry)
    bling.falha_put = "timeout_aplica"
    r = await _trocar(client)
    assert r.status_code == 201, r.text
    assert bling.ordem() == ["PRODUTO", "GET", "PUT", "GET"]  # GET confere
    assert len(bling.puts()) == 1  # nunca repete o PUT
    assert len(await _linhas(db)) == 1


# ─────────────── a situação ───────────────


@pytest.mark.parametrize("situacao", [15, 9, 21, 12])
async def test_em_qualquer_situacao_troca_sem_mudar_a_situacao(
    client, db, harry, monkeypatch, situacao
):
    """11/12/2026 (Marco): "a parte de alterar remover add produto ali do pedido tem que deixar em
    qualquer etapa sem travas". Antes: só em Em aberto, Aguardando e Verificar Cancelamento."""
    bling = await _cenario(db, monkeypatch, harry, situacao=str(situacao), bling_situacao=situacao)
    g = (await client.get(f"{URL}/alteracoes")).json()
    assert (g["pode_alterar"], g["motivo"], g["aviso_nota"]) == (True, None, None)
    # Fora das três que esperam o estoque, o saldo negativo não vira "sem estoque".
    assert g["estoque"][ROSA] == {"disponivel": -1, "falta": False}
    r = await _trocar(client)
    assert r.status_code == 201, r.text
    (body,) = bling.puts()
    assert body["situacao"] == {"id": situacao}
    assert bling.order["situacao"]["id"] == situacao
    assert not [c for c in bling.chamadas if c[0] == "PATCH"]
    assert {e[1] for e in await _espelho(db)} == {str(situacao)}
    assert (await _linhas(db))[0].dados["situacao"] == str(situacao)


async def test_situacao_lida_na_hora_diferente_do_espelho_nao_segura(
    client, db, harry, monkeypatch
):
    """O espelho diz Em aberto, mas o pedido já foi para Em andamento: troca e a situação fica."""
    bling = await _cenario(db, monkeypatch, harry, bling_situacao=15)
    r = await _trocar(client)
    assert r.status_code == 201, r.text
    assert bling.ordem() == ["PRODUTO", "GET", "PUT"]
    assert bling.puts()[0]["situacao"] == {"id": 15}
    assert len(await _linhas(db)) == 1


# ─────────────── nota, fila e emissão ───────────────


async def _com_nota(db):
    db.add(NfNota(chave="3".zfill(44), pedido_bling=NUMERO, numero="4270", xml=b"<nfe/>"))
    await db.commit()


async def _faturamento(db, status):
    db.add(NfFaturamento(pedido_bling=NUMERO, status_faturamento=status))
    await db.commit()


async def _comando(db, *, action="import_avulsa", status="pending"):
    db.add(
        NfCommand(
            action=action,
            numeros=[NUMERO],
            planilha=b"x",
            nome_arquivo="a.xlsx",
            status=status,
            attempts=0,
            source="auto",
        )
    )
    await db.commit()


@pytest.mark.parametrize(
    ("montar", "code"),
    [
        (_com_nota, "tem_nota"),
        (lambda db: _faturamento(db, "ok"), "tem_nota"),
        (lambda db: _faturamento(db, "processando"), "nota_na_fila"),
        (lambda db: _comando(db), "nota_na_fila"),
        (lambda db: _comando(db, status="claimed"), "nota_na_fila"),
        (lambda db: _comando(db, action="emitir_nf_upseller"), "nota_na_fila"),
    ],
    ids=["nf_nota", "faturamento_ok", "em_emissao", "fila_pending", "fila_claimed", "emissao"],
)
async def test_com_nota_ou_na_fila_troca_e_a_tela_so_avisa(
    client, db, harry, monkeypatch, montar, code
):
    """11/12/2026: a nota (emitida, na fila ou em emissão) não segura mais; o GET manda a frase."""
    bling = await _cenario(db, monkeypatch, harry)
    await montar(db)
    g = (await client.get(f"{URL}/alteracoes")).json()
    assert (g["pode_alterar"], g["motivo"]) == (True, None)
    assert g["aviso_nota"] == svc.AVISOS_DA_NOTA[code]
    assert "bling" not in g["aviso_nota"].lower() and "produto de antes" in g["aviso_nota"]
    r = await _trocar(client)
    assert r.status_code == 201, r.text
    assert r.json()["aviso_nota"] == svc.AVISOS_DA_NOTA[code]
    assert len(bling.puts()) == 1 and len(await _linhas(db)) == 1


async def test_marca_de_falta_de_estoque_nao_e_nota(client, db, harry, monkeypatch):
    """`sem_estoque`/`restricao`/`erro` no faturamento não são nota nem fila."""
    await _cenario(db, monkeypatch, harry, situacao="83955", bling_situacao=83955)
    await _faturamento(db, "sem_estoque")
    r = await _trocar(client)
    assert r.status_code == 201, r.text


async def test_nota_no_pedido_ao_vivo_nao_segura(client, db, harry, monkeypatch):
    bling = await _cenario(db, monkeypatch, harry, nota=8812)
    r = await _trocar(client)
    assert r.status_code == 201, r.text
    assert len(bling.puts()) == 1 and len(await _linhas(db)) == 1


async def test_fila_que_aparece_antes_do_put_nao_segura(client, db, harry, monkeypatch):
    """O "Enfileirar" à mão entre a leitura e o PUT: desde 11/12/2026 não recusa."""
    bling = await _cenario(db, monkeypatch, harry)

    async def _enfileirar_a_mao():
        async with _db.SessionLocal() as s2:
            await _comando(s2, status="pending")

    bling.antes_do_get = _enfileirar_a_mao
    r = await _trocar(client)
    assert r.status_code == 201, r.text
    assert len(bling.puts()) == 1 and len(await _linhas(db)) == 1


async def test_troca_do_atendimento_aberta_recusa(client, db, harry, monkeypatch):
    bling = await _cenario(db, monkeypatch, harry)

    async def _aberta(session, numero):
        return {"id": str(uuid.uuid4()), "estado": "incerta"} if numero == NUMERO else None

    monkeypatch.setattr(troca, "troca_aberta_do_pedido", _aberta)
    r = await _trocar(client)
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "troca_em_andamento"
    assert bling.chamadas == []


# ─────────────── erro do Bling = nada gravado ───────────────


async def _sem_nada(db, bling: BlingFalso | None, antes: dict | None) -> None:
    assert await _linhas(db) == []
    assert await _espelho(db) == ESPELHO_ANTES
    if bling is not None:
        assert bling.order["itens"] == antes["itens"]
        assert bling.order["situacao"] == antes["situacao"]


async def test_bling_recusa_o_put_nada_gravado(client, db, harry, monkeypatch):
    bling = await _cenario(db, monkeypatch, harry)
    antes = copy.deepcopy(bling.order)
    bling.falha_put = "4xx"
    r = await _trocar(client)
    assert r.status_code == 409
    assert r.json()["detail"] == {
        "code": "alteracao_recusada",
        "message": "A alteração foi recusada: Estoque insuficiente do produto. "
        "Nada mudou no pedido.",
    }
    _sem_bling_no_texto(r)
    assert len(bling.puts()) == 1
    await _sem_nada(db, bling, antes)


@pytest.mark.parametrize(
    ("estragar", "code", "puts"),
    [
        (lambda b: setattr(b, "falha_put", "timeout"), "indisponivel", 1),
        (lambda b: setattr(b, "falha_put", "429"), "indisponivel", 1),
        (lambda b: setattr(b, "falha_put", "503"), "indisponivel", 1),
        (lambda b: setattr(b, "falha_get", 1), "indisponivel", 0),
        (lambda b: setattr(b, "falha_produto", True), "indisponivel", 0),
    ],
    ids=["put_sem_resposta", "put_429", "put_503", "get_falhou", "produto_sem_leitura"],
)
async def test_bling_sem_resposta_nada_gravado(
    client, db, harry, monkeypatch, estragar, code, puts
):
    bling = await _cenario(db, monkeypatch, harry)
    antes = copy.deepcopy(bling.order)
    estragar(bling)
    r = await _trocar(client)
    assert r.status_code == 409
    assert r.json()["detail"] == {
        "code": code,
        "message": "Não foi possível alterar agora. Tente de novo.",
    }
    assert len(bling.puts()) == puts
    await _sem_nada(db, bling, antes)


async def test_put_sem_resposta_e_sem_leitura_fica_incerto_e_nada_gravado(
    client, db, harry, monkeypatch
):
    bling = await _cenario(db, monkeypatch, harry)
    antes = copy.deepcopy(bling.order)
    bling.falha_put = "timeout"

    async def _depois_do_put():
        if any(c[0] == "PUT" for c in bling.chamadas):
            bling.falha_get = 99

    bling.antes_do_get = _depois_do_put
    r = await _trocar(client)
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "incerto"
    _sem_bling_no_texto(r)
    assert len(bling.puts()) == 1  # nunca repete
    await _sem_nada(db, bling, antes)


async def test_sem_integracao_nada_gravado(client, db, harry, monkeypatch):
    await _cenario(db, monkeypatch, harry)
    _ligar(monkeypatch, None)
    r = await _trocar(client)
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "indisponivel"
    await _sem_nada(db, None, None)


# ─────────────── permissão ───────────────


async def test_quem_nao_ve_o_pedidos_2_leva_403(client, db, make_user, auth_as, monkeypatch):
    bling = _ligar(monkeypatch, BlingFalso())
    await _pedido(db)
    fora = await make_user(role=UserRole.ADMIN, email="fora@davinci-test.com")
    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({"outra@x.com"}))
    auth_as(fora)
    g = await client.get(f"{URL}/alteracoes")
    assert g.status_code == 403
    assert g.json()["detail"] == {"code": "erp_sem_acesso"}
    r = await _trocar(client)
    assert r.status_code == 403
    assert r.json()["detail"] == {"code": "erp_sem_acesso"}
    assert bling.chamadas == []


async def test_a_regua_do_atendimento_nao_segura_mais_a_troca(client, db, harry, monkeypatch):
    """11/12/2026 (Marco: "só admin e as equipes podem alterar ... as 3 de vendas"): quem altera é
    o administrador com o Pedidos inteiro e as três equipes de venda
    (`erp_acesso.altera_produtos_do_pedido`); a régua do Atendimento (`troca.pode_escrever`) saiu
    daqui. As equipes e a cerca estão em test_pedido_alteracoes_incluir_tirar.py."""
    bling = await _cenario(db, monkeypatch, harry)
    monkeypatch.setattr(troca, "pode_escrever", lambda user: False)
    assert erp_acesso.altera_produtos_do_pedido(harry) is True
    g = await client.get(f"{URL}/alteracoes")
    assert g.status_code == 200
    assert (g.json()["pode_alterar"], g.json()["motivo"]) == (True, None)
    r = await _trocar(client)
    assert r.status_code == 201, r.text
    assert len(bling.puts()) == 1


# ─────────────── entrada e cadastro ───────────────


async def test_entrada_invalida(client, db, harry, monkeypatch):
    bling = await _cenario(db, monkeypatch, harry)
    r = await client.get("/api/pedidos-venda/31O854/alteracoes")
    assert r.status_code == 422
    r = await client.post(
        f"{URL}/trocar-produto", json={"sku_antes": ROSA, "sku_depois": AZUL_CLARO}
    )
    assert r.status_code == 422
    assert r.json()["detail"] == {"code": "idempotency_key", "message": "Chave da tela ausente."}
    r = await _trocar(client, depois="   ")
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "campos_vazios"
    r = await _trocar(client, numero="999999")
    assert r.status_code == 404
    assert r.json()["detail"] == {
        "code": "pedido_nao_encontrado",
        "message": "Pedido não encontrado.",
    }
    assert bling.chamadas == []


@pytest.mark.parametrize(
    ("antes", "depois", "code"),
    [
        (ROSA, ROSA.upper(), "produto_invalido"),  # o mesmo produto
        (ROSA, "zz999.99", "produto_invalido"),  # fora do cadastro
        ("b999.16.20.24", AZUL_CLARO, "item_nao_encontrado"),  # não está no pedido
    ],
)
async def test_produto_igual_fora_do_cadastro_ou_item_que_nao_esta_no_pedido(
    client, db, harry, monkeypatch, antes, depois, code
):
    bling = await _cenario(db, monkeypatch, harry)
    r = await _trocar(client, antes=antes, depois=depois)
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == code
    _sem_bling_no_texto(r)
    assert bling.chamadas == []
    assert await _linhas(db) == []


async def test_produto_inativo_no_cadastro_recusa(client, db, harry, monkeypatch):
    await _pedido(db)
    await _produtos(db, harry, azul_situacao="I")
    bling = _ligar(monkeypatch, BlingFalso())
    r = await _trocar(client)
    assert r.status_code == 409
    assert r.json()["detail"] == {
        "code": "produto_invalido",
        "message": "O produto escolhido não está ativo no cadastro.",
    }
    assert bling.chamadas == []


async def test_produto_que_nao_esta_ativo_ao_vivo_recusa(client, db, harry, monkeypatch):
    bling = await _cenario(db, monkeypatch, harry)
    del bling.produtos[AZUL_CLARO]
    r = await _trocar(client)
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "produto_invalido"
    assert [c[0] for c in bling.chamadas] == ["PRODUTO"]
    assert await _linhas(db) == []


async def test_item_que_saiu_do_pedido_ao_vivo_recusa(client, db, harry, monkeypatch):
    bling = await _cenario(db, monkeypatch, harry)
    bling.order["itens"][1]["codigo"] = "b113.16.20.24"
    r = await _trocar(client)
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "item_nao_encontrado"
    assert bling.puts() == []


# ─────────────── os locks ───────────────


def test_os_locks_sao_os_dos_robos():
    assert (svc.CHAVE_ROBO_NF, svc.CHAVE_ROBO_PRIORIDADE) == (
        (SYNC_NAMESPACE, nf_auto_enfileirar._SWEEP_LOCK_KEY),
        (SYNC_NAMESPACE, prioridade_estoque._SWEEP_LOCK_KEY),
    )


@pytest.mark.parametrize("qual", [0, 1], ids=["robo_da_nf", "robo_da_prioridade"])
async def test_com_o_robo_rodando_recusa_sem_chamar_o_bling(client, db, harry, monkeypatch, qual):
    bling = await _cenario(db, monkeypatch, harry)
    ns, chave = CHAVES_DO_TESTE[qual]
    async with _db.SessionLocal() as robo:
        await robo.execute(
            text("SELECT pg_advisory_xact_lock(:ns, :key)"), {"ns": ns, "key": chave}
        )
        r = await _trocar(client)
        assert r.status_code == 409
        assert r.json()["detail"] == {"code": "ocupado", "message": svc.TEXTOS["ocupado"]}
        assert bling.chamadas == []
        await robo.rollback()
    # O robô terminou: agora vai.
    r = await _trocar(client)
    assert r.status_code == 201, r.text


async def test_o_mesmo_envio_ainda_rodando_responde_em_andamento(client, db, harry, monkeypatch):
    """O clique repetido com a MESMA chave enquanto o primeiro roda: 409 `em_andamento` (a tela
    do ERP guarda a chave e repete), sem chamar o Bling; terminado, a repetição recebe a mesma."""
    bling = await _cenario(db, monkeypatch, harry)
    chave = str(uuid.uuid4())
    async with _db.SessionLocal() as primeiro:
        await primeiro.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:k))"),
            {"k": f"pedido_alteracao_idem:{chave}"},
        )
        r = await _trocar(client, chave=chave)
        assert r.status_code == 409
        assert r.json()["detail"] == {
            "code": "em_andamento",
            "message": svc.TEXTOS["em_andamento"],
        }
        assert bling.chamadas == []
        await primeiro.rollback()
    r1 = await _trocar(client, chave=chave)
    r2 = await _trocar(client, chave=chave)
    assert r1.status_code == r2.status_code == 201
    assert r1.json()["alteracao"] == r2.json()["alteracao"]
    assert len(bling.puts()) == 1


async def test_a_troca_segura_os_robos_ate_o_commit(client, db, harry, monkeypatch):
    """Durante o PUT, o robô da NF e o da prioridade não conseguem começar uma volta."""
    bling = await _cenario(db, monkeypatch, harry)
    visto: list[bool] = []

    async def _robo_tenta():
        async with _db.SessionLocal() as robo:
            for ns, chave in CHAVES_DO_TESTE:
                visto.append(
                    bool(
                        await robo.scalar(
                            text("SELECT pg_try_advisory_xact_lock(:ns, :key)"),
                            {"ns": ns, "key": chave},
                        )
                    )
                )
            await robo.rollback()

    bling.antes_do_get = _robo_tenta
    r = await _trocar(client)
    assert r.status_code == 201, r.text
    assert visto == [False, False]
    visto.clear()
    await _robo_tenta()
    assert visto == [True, True]  # soltou no commit


# ─────────────── a lista ───────────────


async def test_lista_mais_nova_primeiro_e_numero_sem_pedido(client, db, harry, monkeypatch):
    _ligar(monkeypatch, BlingFalso())
    agora = datetime.now(UTC)
    for n, quando in enumerate((agora - timedelta(hours=2), agora, agora)):
        db.add(
            PedidoAlteracao(
                numero=NUMERO,
                bling_id=BLING_ID,
                quando=quando,
                usuario_nome="harry potter",
                tipo="produto_trocado",
                texto=f"Produto trocado: {n}",
            )
        )
    await db.commit()
    g = (await client.get(f"{URL}/alteracoes")).json()
    textos = [x["texto"] for x in g["alteracoes"]]
    assert textos == ["Produto trocado: 2", "Produto trocado: 1", "Produto trocado: 0"]
    # Sem pedido no sistema: não pode alterar.
    assert (g["pode_alterar"], g["motivo"]) == (False, "Pedido não encontrado.")
    vazio = (await client.get("/api/pedidos-venda/123/alteracoes")).json()
    assert vazio == {
        "numero": "123",
        "pode_alterar": False,
        "motivo": "Pedido não encontrado.",
        "aviso_nota": None,
        "pode_incluir": False,
        "pode_tirar": False,
        "pode_tirar_o_unico": False,
        "incluidos": [],
        "estoque": None,
        "sem_produto": False,
        "total_sem_produto": None,
        "produtos_sem_produto": None,
        "alteracoes": [],
    }


def test_textos_sem_bling_nem_loja():
    for frase in svc.TEXTOS.values():
        assert "bling" not in frase.lower()
        assert "loja" not in frase.lower()


# ─────────────── M-190: o estoque de cada produto e a troca só do que falta ───────────────


async def test_m190_get_traz_o_estoque_de_cada_produto_lido_ao_vivo(client, db, harry, monkeypatch):
    """Em aberto: o saldo de cada produto (o do kit é o dele) e a falta pela conta FIFO. O 310854
    é o único que segura o Rosa e o saldo está -1: falta para ele; o Sinal (4) não falta."""
    bling = await _cenario(db, monkeypatch, harry)
    g = (await client.get(f"{URL}/alteracoes")).json()
    assert g["estoque"] == {
        SINAL: {"disponivel": 4, "falta": False},
        ROSA: {"disponivel": -1, "falta": True},
    }
    assert (g["pode_alterar"], g["pode_incluir"], g["pode_tirar"]) == (True, True, True)
    # Só a leitura de saldo (a da tela e a da conta FIFO): o pedido nem é lido.
    assert [c[0] for c in bling.chamadas] == ["SALDOS", "SALDOS"]
    assert set(bling.chamadas[0][1]) == {PID[SINAL], PID[ROSA]}


async def test_m190_fifo_a_peca_fica_com_o_pedido_mais_antigo(client, db, harry, monkeypatch):
    """Saldo -1 do Rosa com DOIS pedidos segurando a peça: quem ficou sem é o mais novo (o que
    entrou depois no sistema de pedidos), não o 310854. Desde 11/12/2026 o 310854 troca mesmo
    assim (antes: `ja_tem_estoque`)."""
    bling = await _cenario(db, monkeypatch, harry)
    db.add(
        BlingOrder(
            bling_id=BLING_ID + 1000,
            item_index=0,
            numero="310900",
            situacao="6",
            loja="203",
            item_codigo=ROSA,
            item_produto_id=PID[ROSA],
            item_descricao=NOME[ROSA],
            item_quantidade=1,
            itemvalor=VALOR[ROSA],
            data=datetime.now(UTC) - timedelta(days=1),
        )
    )
    await db.commit()
    g = (await client.get(f"{URL}/alteracoes")).json()
    assert g["estoque"][ROSA] == {"disponivel": -1, "falta": False}
    novo = (await client.get("/api/pedidos-venda/310900/alteracoes")).json()
    assert novo["estoque"] == {ROSA: {"disponivel": -1, "falta": True}}

    r = await _trocar(client)
    assert r.status_code == 201, r.text
    assert len(bling.puts()) == 1 and len(await _linhas(db)) == 1


async def test_m190_troca_mesmo_com_o_antigo_com_estoque(client, db, harry, monkeypatch):
    """11/12/2026: saiu o "só o produto sem estoque para o pedido" (`ja_tem_estoque`)."""
    bling = await _cenario(db, monkeypatch, harry)
    bling.saldos[PID[ROSA]] = 0  # 0 em Em aberto: a reserva do pedido já está no saldo
    g = (await client.get(f"{URL}/alteracoes")).json()
    assert g["estoque"][ROSA] == {"disponivel": 0, "falta": False}
    r = await _trocar(client)
    assert r.status_code == 201, r.text
    assert len(bling.puts()) == 1 and "ja_tem_estoque" not in svc.TEXTOS


async def test_m190_troca_recusa_o_novo_sem_saldo_para_a_quantidade(client, db, harry, monkeypatch):
    bling = await _cenario(db, monkeypatch, harry)
    bling.saldos[PID[AZUL_CLARO]] = 0
    r = await _trocar(client)
    assert r.status_code == 409
    assert r.json()["detail"] == {
        "code": "sem_estoque",
        "message": "Sem estoque disponível de b111.16.20.24 agora.",
    }
    assert bling.ordem() == ["PRODUTO"]  # logo depois de ler o produto novo
    await _sem_nada(db, None, None)


@pytest.mark.parametrize("situacao", [83955, 83962])
async def test_m190_aguardando_e_verificar_nao_guardam_reserva_falta_e_saldo_menor_que_qtd(
    client, db, harry, monkeypatch, situacao
):
    """83955/83962 não seguram a peça: falta = saldo < quantidade (0 já falta; 1 atende)."""
    bling = await _cenario(db, monkeypatch, harry, situacao=str(situacao), bling_situacao=situacao)
    bling.saldos[PID[ROSA]] = 1
    g = (await client.get(f"{URL}/alteracoes")).json()
    assert g["estoque"][ROSA] == {"disponivel": 1, "falta": False}
    assert bling.puts() == []
    bling.saldos[PID[ROSA]] = 0
    g = (await client.get(f"{URL}/alteracoes")).json()
    assert g["estoque"][ROSA] == {"disponivel": 0, "falta": True}
    r = await _trocar(client)
    assert r.status_code == 201, r.text


async def test_m190_sem_leitura_do_saldo_nao_mostra_estoque_e_troca_assim_mesmo(
    client, db, harry, monkeypatch
):
    """Sem leitura do saldo a tela não mostra estoque; a troca não depende mais do saldo do
    produto de antes (11/12/2026), só do novo, que vem na leitura do produto."""
    bling = await _cenario(db, monkeypatch, harry)
    bling.falha_saldos = True
    g = await client.get(f"{URL}/alteracoes")
    assert g.status_code == 200
    assert g.json()["pode_alterar"] is True
    assert g.json()["estoque"] == {
        SINAL: {"disponivel": None, "falta": None},
        ROSA: {"disponivel": None, "falta": None},
    }
    r = await _trocar(client)
    assert r.status_code == 201, r.text
    assert len(bling.puts()) == 1


async def test_m190_sem_poder_alterar_o_get_nao_le_saldo(client, db, harry, monkeypatch):
    bling = await _cenario(db, monkeypatch, harry)

    async def _aberta(session, numero):
        return {"id": str(uuid.uuid4()), "estado": "incerta"}

    monkeypatch.setattr(troca, "troca_aberta_do_pedido", _aberta)
    g = (await client.get(f"{URL}/alteracoes")).json()
    assert g["motivo"] == svc.TEXTOS["troca_em_andamento"] and g["aviso_nota"] is None
    assert (g["pode_alterar"], g["pode_incluir"], g["pode_tirar"], g["estoque"]) == (
        False,
        False,
        False,
        None,
    )
    assert bling.chamadas == []


# ─────────────── a aba Cupom da ficha (M-888, 15/12/2026) ───────────────

CUPOM = {"plataforma": "shopee", "centro": "celular", "total": 2182.95, "sem_oferta": False}


@pytest.fixture
def bloco(monkeypatch):
    """O `bloco_cupom` do Atendimento (M-887): aqui só o que a rota pede e devolve."""
    pedidos: list[tuple] = []
    resposta: dict = {"cupom": CUPOM}

    async def _bloco(session, pedido, integration_id=None, conversa_id=None):
        pedidos.append((pedido, integration_id, conversa_id))
        return resposta["cupom"]

    monkeypatch.setattr(brinde, "bloco_cupom", _bloco)
    resposta["pedidos"] = pedidos
    return resposta


async def test_cupom_le_o_bloco_pelo_numero_da_plataforma(client, db, harry, bloco, monkeypatch):
    bling = _ligar(monkeypatch, BlingFalso())
    await _pedido(db)
    conta = Integration(
        user_id=harry.id,
        platform=IntegrationPlatform.SHOPEE,
        name="conta inventada",
        credentials=b"x",
    )
    db.add(conta)
    await db.commit()
    r = await client.get(f"{URL}/cupom", params={"loja": str(conta.id)})
    assert r.status_code == 200, r.text
    assert r.json() == {"numero": NUMERO, "cupom": CUPOM}
    # Sem a conta, com uma conta que não é do DaVinci ou com outra coisa no lugar: o bloco acha a
    # loja pelo pedido.
    for loja in (None, str(uuid.uuid4()), "pdv:1"):
        r = await client.get(f"{URL}/cupom", params={"loja": loja} if loja else None)
        assert r.status_code == 200, r.text
    assert bloco["pedidos"] == [(NUMEROLOJA, conta.id, None)] + [(NUMEROLOJA, None, None)] * 3
    # Nada para mostrar: null (a tela mostra "—").
    bloco["cupom"] = None
    assert (await client.get(f"{URL}/cupom")).json() == {"numero": NUMERO, "cupom": None}
    assert bling.chamadas == [], "só banco"


async def test_cupom_sem_o_pedido_404_e_sem_o_numero_da_plataforma_vazio(client, db, harry, bloco):
    r = await client.get(f"{URL}/cupom")
    assert r.status_code == 404
    assert r.json()["detail"] == {
        "code": "pedido_nao_encontrado",
        "message": "Pedido não encontrado.",
    }
    assert (await client.get("/api/pedidos-venda/31x/cupom")).status_code == 422
    db.add(BlingOrder(bling_id=BLING_ID, item_index=0, numero=NUMERO, numeroloja=None))
    await db.commit()
    r = await client.get(f"{URL}/cupom")
    assert (r.status_code, r.json()) == (200, {"numero": NUMERO, "cupom": None})
    assert bloco["pedidos"] == []


async def test_cupom_com_o_bloco_de_verdade(client, db, harry):
    """A mesma função da Caixa (M-887), sem dublê: a Shopee paga depois da oferta e a Amazon."""
    caso = CasoDoCupom(db, harry)
    shopee = await caso.loja("shopee", ("celular",))
    await caso.indice(shopee, "shopee", status="READY_TO_SHIP")
    await caso.oferta(shopee, await caso.conversa(shopee, "shopee"), "shopee")
    await caso.em_pedidos(("dg057+a001", "Celular inventado"), ("a003", "Fone inventado"))
    db.add(
        AtendimentoBrinde(
            integration_id=shopee.id, pedido=PEDIDO_DO_CUPOM, estado="adicionado", tipo="fone"
        )
    )
    await db.commit()
    rota = "/api/pedidos-venda/390101/cupom"
    r = await client.get(rota, params={"loja": str(shopee.id)})
    assert r.status_code == 200, r.text
    cupom = r.json()["cupom"]
    assert set(cupom) == CHAVES_DO_CUPOM, "as chaves que a tela lê (pvCupomHtml)"
    assert cupom["mensagem"]["texto"] == TEXTO_DA_OFERTA
    assert [cupom[k] for k in ("centro", "total", "piso", "ate", "nome", "codigo", "situacao")] == [
        "celular",
        2182.95,
        1601,
        2200,
        "Uranyx Fone bluetooth",
        "a003",
        "adicionado",
    ]
    assert (cupom["pago"], cupom["aguardando_pagamento"]) == (True, False)
    # Sem a conta na pergunta, o mesmo bloco: a loja é a da oferta.
    assert (await client.get(rota)).json()["cupom"] == cupom
    # A Amazon não avisa o pedido que espera o pagamento: só informa.
    await db.execute(delete(AtendimentoBrinde))
    await db.execute(delete(AtendimentoAutomacaoRegistro))
    await db.execute(delete(AtendimentoPedidoComprador))
    await db.execute(delete(BlingOrder))
    await db.commit()
    amazon = await caso.loja("amazon", ("mala",))
    await caso.em_pedidos(("mala-p", "Mala de bordo inventada"), total=292)
    cupom = (await client.get(rota, params={"loja": str(amazon.id)})).json()["cupom"]
    assert (cupom["sem_oferta"], cupom["pago"], cupom["centro"]) == (True, True, "mala")
    assert (cupom["total"], cupom["piso"], cupom["ate"], cupom["nome"]) == (292.0, None, 299, None)


@pytest.mark.parametrize("ja_entrou", [False, True])
async def test_cupom_da_oferta_antiga_e_o_brinde_que_o_pagamento_poe(client, db, harry, ja_entrou):
    """A oferta de antes da M-881 não guardou a promessa: a aba mostra o Uranyx Tag que a mensagem
    prometeu e que entra no pagamento, não o da faixa; o mesmo bloco da aba Cupom da Caixa."""
    caso = CasoDoCupom(db, harry)
    loja = await caso.loja("shopee", ("celular",))
    conversa = await caso.conversa(loja, "shopee")
    await caso.indice(loja, "shopee", status="READY_TO_SHIP")
    await caso.oferta(loja, conversa, "shopee", promessa=None)
    itens = [("dg057+a001", "Celular inventado")]
    if ja_entrou:
        itens.append(("a019", "Uranyx Tag"))
        db.add(
            AtendimentoBrinde(
                integration_id=loja.id, pedido=PEDIDO_DO_CUPOM, estado="adicionado", tipo="airtag"
            )
        )
    await caso.em_pedidos(*itens)
    r = await client.get("/api/pedidos-venda/390101/cupom", params={"loja": str(loja.id)})
    assert r.status_code == 200, r.text
    cupom = r.json()["cupom"]
    assert (cupom["nome"], cupom["codigo"]) == ("Uranyx Tag", "a019")
    assert (cupom["centro"], cupom["piso"], cupom["ate"]) == ("celular", 1601, 2200)
    assert cupom["situacao"] == ("adicionado" if ja_entrou else None)
    caixa = await client.get(f"/api/atendimento/conversas/{conversa.id}/painel")
    assert caixa.status_code == 200, caixa.text
    # Pelo formato da Caixa: ela escreve a mesma hora com "Z", e a rota, com "+00:00".
    assert CupomOut(**caixa.json()["cupom"]) == CupomOut(**cupom)


async def test_cupom_com_o_numero_repetido_vale_o_pedido_mais_recente(client, db, harry, bloco):
    """O número se repete entre anos: vale a data do pedido, não a hora em que a linha entrou."""
    agora = datetime(2026, 12, 14, 12, tzinfo=UTC)
    db.add_all(
        [
            BlingOrder(
                bling_id=BLING_ID + n,
                item_index=0,
                numero=NUMERO,
                numeroloja=loja,
                situacao=situacao,
                data=data,
                created_at=agora + timedelta(hours=n),
            )
            for n, (loja, situacao, data) in enumerate(
                [
                    ("2612VALE", "6", agora),
                    ("2412ANTIGO", "9", agora - timedelta(days=730)),
                    ("SEMDATA", "6", None),
                    ("EXCLUIDO", "excluido", agora + timedelta(hours=1)),
                ]
            )
        ]
    )
    await db.commit()
    assert (await client.get(f"{URL}/cupom")).status_code == 200
    assert [p[0] for p in bloco["pedidos"]] == ["2612VALE"]


async def test_cupom_so_para_o_pedidos_inteiro(client, db, make_user, auth_as, bloco, monkeypatch):
    """A equipe de venda abre a ficha e altera os produtos, mas não vê o total: sem o Cupom."""
    _ligar(monkeypatch, BlingFalso())
    await _pedido(db)
    israel = await make_user(permissions={"erp_pedidos": {"view": True}})
    israel.sales_teams, israel.stock_tags = [102], ["mala"]
    db.add(
        StoreInfo(
            user_id=israel.id,
            platform="ml",
            account_name="loja-b",
            bling_store_id="203",
            sales_team=102,
        )
    )
    await db.commit()
    auth_as(israel)
    assert (await client.get(f"{URL}/alteracoes")).status_code == 200
    r = await client.get(f"{URL}/cupom")
    assert r.status_code == 403
    assert r.json()["detail"] == {"code": "erp_sem_acesso"}
    # Um administrador sem a liberação do ERP também não.
    fora = await make_user(role=UserRole.ADMIN, email="fora@davinci-test.com")
    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({"outra@x.com"}))
    auth_as(fora)
    assert (await client.get(f"{URL}/cupom")).status_code == 403
    assert bloco["pedidos"] == []


# ─────────────── a nota do pedido na ficha (M-1012, 17/12/2026) ───────────────


async def test_nota_le_as_linhas_pelo_numero_da_plataforma(client, db, harry, monkeypatch):
    bling = _ligar(monkeypatch, BlingFalso())
    await _pedido(db)
    conta = Integration(
        user_id=harry.id,
        platform=IntegrationPlatform.SHOPEE,
        name="conta inventada",
        credentials=b"x",
    )
    db.add(conta)
    await db.commit()
    # Nasce vazia: [] (a ficha não mostra nada).
    r = await client.get(f"{URL}/nota", params={"loja": str(conta.id)})
    assert (r.status_code, r.json()) == (200, {"numero": NUMERO, "linhas": []})
    dia = datetime(2026, 12, 17).date()
    await pedido_nota.adicionar(db, NUMEROLOJA, "Cliente pediu a nota", "equipe", hoje=dia)
    await pedido_nota.adicionar(
        db, NUMEROLOJA, "Trocado o b115", "troca", integration_id=conta.id, hoje=dia
    )
    await pedido_nota.adicionar(
        db, NUMEROLOJA, "De outra conta", "troca", integration_id=uuid.uuid4(), hoje=dia
    )
    await pedido_nota.adicionar(db, "OUTROPEDIDO", "De outro pedido", "troca", hoje=dia)
    await db.commit()
    r = await client.get(f"{URL}/nota", params={"loja": str(conta.id)})
    assert r.status_code == 200, r.text
    assert r.json() == {
        "numero": NUMERO,
        "linhas": ["17/12 - Trocado o b115", "17/12 - Cliente pediu a nota"],
    }
    # Sem a conta, com uma conta que não é do DaVinci ou outra coisa no lugar: todas do pedido.
    todas = ["17/12 - De outra conta", "17/12 - Trocado o b115", "17/12 - Cliente pediu a nota"]
    for loja in (None, str(uuid.uuid4()), "pdv:1", "206368117"):
        r = await client.get(f"{URL}/nota", params={"loja": loja} if loja else None)
        assert (r.status_code, r.json()["linhas"]) == (200, todas), loja
    assert (await client.get(f"{URL}/nota", params={"loja": "x" * 65})).status_code == 422
    assert bling.chamadas == [], "só banco"


async def test_nota_sem_o_pedido_404_e_sem_o_numero_da_plataforma_vazia(client, db, harry):
    r = await client.get(f"{URL}/nota")
    assert r.status_code == 404
    assert r.json()["detail"] == {
        "code": "pedido_nao_encontrado",
        "message": "Pedido não encontrado.",
    }
    assert (await client.get("/api/pedidos-venda/31x/nota")).status_code == 422
    db.add(BlingOrder(bling_id=BLING_ID, item_index=0, numero=NUMERO, numeroloja="  "))
    await db.commit()
    r = await client.get(f"{URL}/nota")
    assert (r.status_code, r.json()) == (200, {"numero": NUMERO, "linhas": []})


async def test_nota_com_o_numero_repetido_vale_o_pedido_mais_recente(client, db, harry):
    agora = datetime(2026, 12, 14, 12, tzinfo=UTC)
    for n, (loja, data) in enumerate(
        [("2612VALE", agora), ("2412ANTIGO", agora - timedelta(days=730))]
    ):
        db.add(
            BlingOrder(
                bling_id=BLING_ID + n, item_index=0, numero=NUMERO, numeroloja=loja, data=data
            )
        )
        await pedido_nota.adicionar(db, loja, f"nota do {loja}", "equipe", hoje=agora.date())
    await db.commit()
    r = await client.get(f"{URL}/nota")
    assert r.json()["linhas"] == ["14/12 - nota do 2612VALE"]


async def test_nota_sem_o_recado_da_margem_para_quem_nao_ve(client, db, harry, monkeypatch):
    """Hoje só administrador passa na régua do Pedidos inteiro (e vê a Margem); a rota segue a
    regra do Atendimento mesmo assim: quem não vê a Margem não lê o recado do robô dela."""
    await _pedido(db)
    dia = datetime(2026, 12, 17).date()
    recado = "Margem DaVinci: pedido reprovado automaticamente (margem abaixo do mínimo)"
    await pedido_nota.adicionar(db, NUMEROLOJA, recado, "margem", hoje=dia)
    await pedido_nota.adicionar(db, NUMEROLOJA, "Cliente pediu a nota", "equipe", hoje=dia)
    await db.commit()
    r = await client.get(f"{URL}/nota")
    assert r.json()["linhas"] == ["17/12 - Cliente pediu a nota", f"17/12 - {recado}"]
    monkeypatch.setattr(rota_alteracoes, "ve_margem", lambda user: False)
    r = await client.get(f"{URL}/nota")
    assert r.json()["linhas"] == ["17/12 - Cliente pediu a nota"]


async def test_nota_so_para_o_pedidos_inteiro(client, db, make_user, auth_as, monkeypatch):
    await _pedido(db)
    israel = await make_user(permissions={"erp_pedidos": {"view": True}})
    auth_as(israel)
    r = await client.get(f"{URL}/nota")
    assert r.status_code == 403
    assert r.json()["detail"] == {"code": "erp_sem_acesso"}
    fora = await make_user(role=UserRole.ADMIN, email="fora@davinci-test.com")
    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({"outra@x.com"}))
    auth_as(fora)
    assert (await client.get(f"{URL}/nota")).status_code == 403
