"""11/12/2026: o "Alterar" e a lixeira dos produtos VENDIDOS gravam só no DaVinci.

O Marco: "sobe o alterar e a lixeira". Os dois gravavam o pedido inteiro na conta de origem; desde
10/12 o código do item chega sem o armazém, a conta não tem esse produto e recusa. O Incluir já
entrava pelo DaVinci (`test_pedido_incluir_pelo_davinci.py`).

O que estes testes seguram (`services/pedido_alteracoes._trocar_pelo_davinci` e
`_tirar_pelo_davinci`, `services/pedido_ajustes_locais`, `bling_orders.upsert_order`):

- nada é escrito na conta de origem (o `update_order` aqui é um erro) e o saldo não vem dela;
- a mudança fica em `pedido_ajuste_local` e o espelho a mostra: o produto novo com o NÚMERO dele
  (dg1016+a001, sem o armazém) na mesma linha, ou a linha fora com o valor no que fica;
- o aviso do pedido (que reescreve o espelho pelo que a conta devolve) não desfaz a mudança;
- o Alterar só entra com saldo no Estoque do DaVinci para a quantidade do item; sem saldo,
  produto fora, igual ou já no pedido = recusa, com nada gravado;
- a busca do Alterar traz um resultado por produto, com o código sem o armazém;
- o item que o Incluir pôs por aqui é trocado na linha dele e não recebe o valor de outro;
- 17/12/2026, o pedido fake: o ÚNICO produto (o pedido como o DaVinci o vê, com o que já saiu
  por aqui) sai pela lixeira, sem PUT; o pedido fica sem produto, os Produtos 0, o total da
  venda cai para o frete (é ele que o Faturamento soma) mesmo depois do aviso do pedido, e a nota
  fica segura dizendo que não há nota a emitir. A revisão: a linha do pedido sem produto nasce
  `Aprovado` na Margem (sem isso o robô o seguraria na conta como "sem categoria"), a base da
  comissão sai (a Rentabilidade não conta o produto que voltou) e, depois de um Incluir no pedido
  vazio, a tela segue os totais do espelho.
"""

# ruff: noqa: F811 — `harry` e `_ambiente` são fixtures importadas do arquivo irmão
from __future__ import annotations

import importlib.util
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import func, select, text

from app.config import get_settings
from app.models import BlingOrder, NfFaturamento, PedidoAjusteLocal, PedidoItemLocal
from app.services import faturamento_pedidos, pedido_itens_locais
from app.services import pedido_ajustes_locais as ajustes
from app.services import pedido_alteracoes as svc
from tests.test_pedido_alteracoes_incluir_tirar import (  # noqa: F401 — fixtures do arquivo irmão
    AZUL,
    BLING_ID,
    ESPELHO_ANTES,
    FONE,
    ITEM_ID,
    NOME,
    NUMERO,
    ROSA,
    URL,
    _ambiente,
    _aviso_do_pedido,
    _cenario,
    _chave_do_upsert,
    _espelho,
    _incluir,
    _item,
    _linhas,
    _tirar,
    harry,
)
from tests.test_pedido_incluir_pelo_davinci import (
    KIT,
    KIT_PI,
    NOME_KIT,
    SALDOS,
    ContaSoLeitura,
    _estoque,
    _kits,
    _leitura,
)

MIGRATION = Path(__file__).resolve().parents[1] / "alembic/versions/0616_pedido_ajuste_local.py"
D = Decimal


@pytest.fixture(autouse=True)
def _pelo_davinci(monkeypatch, _ambiente):
    monkeypatch.setattr(svc, "_incluir_pelo_bling", lambda: False)
    _estoque(monkeypatch, _leitura())


async def _montar(db, monkeypatch, dono, **kw) -> ContaSoLeitura:
    pedido = await _cenario(db, monkeypatch, dono, **kw)
    await _kits(db, dono)
    conta = ContaSoLeitura()
    conta.order = pedido.order

    async def _b(session):
        return conta

    monkeypatch.setattr(svc, "_cliente_bling", _b)
    return conta


async def _trocar(client, antes=ROSA, depois=KIT, *, chave=None):
    return await client.post(
        f"{URL}/trocar-produto",
        json={"sku_antes": antes, "sku_depois": depois},
        headers={"Idempotency-Key": chave or str(uuid.uuid4())},
    )


async def _ajustes(db) -> list[PedidoAjusteLocal]:
    return list(
        (await db.execute(select(PedidoAjusteLocal).order_by(PedidoAjusteLocal.id))).scalars().all()
    )


def _linha(posicao, sku, valor, *, item=None, quantidade=1, status=None, produtos="546.00"):
    return (posicao, item, sku, quantidade, D(valor), D(produtos), D("543.00"), status)


TROCADO = [
    _linha(0, AZUL, "248.00", item=ITEM_ID[AZUL]),
    _linha(1, KIT, "298.00", item=ITEM_ID[ROSA]),
]
SO_O_AZUL = [_linha(0, AZUL, "546.00", item=ITEM_ID[AZUL])]


# ── o Alterar ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize("pedido_na_tela", [KIT, KIT_PI, "DG1016+A001"])
async def test_alterar_grava_so_no_davinci_com_o_numero_do_produto(
    client, db, harry, monkeypatch, _ambiente, pedido_na_tela
):
    conta = await _montar(db, monkeypatch, harry)

    r = await _trocar(client, ROSA, pedido_na_tela)
    assert r.status_code == 201, r.text
    a = r.json()["alteracao"]
    assert a["tipo"] == "produto_trocado"
    assert a["texto"] == f"Produto trocado: {NOME[ROSA]} ({ROSA}) → {NOME_KIT} ({KIT})"

    # Nada escrito na conta; a troca guardada aqui, com o número do produto.
    assert conta.puts() == []
    (ajuste,) = await _ajustes(db)
    assert (ajuste.tipo, ajuste.codigo, ajuste.codigo_novo) == ("trocar", ROSA, KIT)
    assert ajuste.descricao_nova == NOME_KIT and ajuste.criado_por == harry.id
    # O espelho: a mesma linha do pedido (o id do item fica), com o código novo e o mesmo valor.
    assert await _espelho(db) == TROCADO
    (linha,) = await _linhas(db)
    assert (linha.sku_antes, linha.sku_depois) == (ROSA, KIT)
    assert linha.dados["pelo_davinci"] is True
    # O retrato da Margem foi refeito, por inteiro (M-889).
    assert _ambiente == [{"pedido_bling": NUMERO, "forcar": True}]
    # O aviso do pedido traz o pedido como a conta o tem (com a Rosa): a troca continua.
    await _aviso_do_pedido(conta.order)
    assert await _espelho(db) == TROCADO


async def test_o_mesmo_clique_nao_troca_duas_vezes(client, db, harry, monkeypatch):
    await _montar(db, monkeypatch, harry)
    chave = str(uuid.uuid4())
    primeira = await _trocar(client, chave=chave)
    segunda = await _trocar(client, chave=chave)
    assert primeira.status_code == 201 and segunda.status_code in (200, 201)
    assert segunda.json()["alteracao"]["id"] == primeira.json()["alteracao"]["id"]
    assert len(await _ajustes(db)) == 1 and len(await _linhas(db)) == 1


@pytest.mark.parametrize(
    ("depois", "saldos", "codigo"),
    [
        (KIT, {**SALDOS, KIT_PI: 0}, "sem_estoque"),
        ("zz999", None, "produto_invalido"),
        (ROSA, None, "produto_invalido"),
        (AZUL, None, "ja_no_pedido"),
    ],
)
async def test_alterar_recusa_e_nada_e_gravado(
    client, db, harry, monkeypatch, depois, saldos, codigo
):
    conta = await _montar(db, monkeypatch, harry)
    if saldos is not None:
        _estoque(monkeypatch, _leitura(saldos))

    r = await _trocar(client, ROSA, depois)
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["code"] == codigo
    assert conta.puts() == [] and await _ajustes(db) == [] and await _linhas(db) == []
    assert await _espelho(db) == ESPELHO_ANTES


async def test_alterar_pede_saldo_para_a_quantidade_do_item(client, db, harry, monkeypatch):
    await _montar(db, monkeypatch, harry, itens=((AZUL, 1, 248.0), (ROSA, 3, 100.0)))
    _estoque(monkeypatch, _leitura({**SALDOS, KIT_PI: 2}))
    r = await _trocar(client)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "sem_estoque"
    _estoque(monkeypatch, _leitura({**SALDOS, KIT_PI: 3}))
    assert (await _trocar(client)).status_code == 201


async def test_estoque_sem_leitura_e_indisponivel(client, db, harry, monkeypatch):
    await _montar(db, monkeypatch, harry)
    _estoque(monkeypatch, _leitura(completa=False))
    r = await _trocar(client)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "indisponivel"
    assert await _ajustes(db) == []


async def test_alterar_de_volta_e_o_pedido_fica_como_era(client, db, harry, monkeypatch):
    conta = await _montar(db, monkeypatch, harry)
    assert (await _trocar(client, ROSA, KIT)).status_code == 201
    assert (await _trocar(client, KIT, ROSA)).status_code == 201
    assert [(x.codigo, x.codigo_novo) for x in await _ajustes(db)] == [(ROSA, KIT), (KIT, ROSA)]
    assert await _espelho(db) == ESPELHO_ANTES
    await _aviso_do_pedido(conta.order)
    assert await _espelho(db) == ESPELHO_ANTES


async def test_a_busca_do_alterar_traz_o_numero_sem_o_armazem(client, db, harry, monkeypatch):
    await _montar(db, monkeypatch, harry)
    r = await client.get(
        f"{URL}/produtos-com-estoque", params={"q": "roxo", "quantidade": 1, "sem": ROSA}
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"itens": [{"sku": KIT, "nome": NOME_KIT, "disponivel": 20}], "total": 1}


async def test_alterar_o_incluido_troca_a_linha_dele(client, db, harry, monkeypatch):
    conta = await _montar(db, monkeypatch, harry)
    _estoque(monkeypatch, _leitura({**SALDOS, FONE: 5}))
    assert (await _incluir(client, KIT)).status_code == 201

    r = await _trocar(client, KIT, "a003")
    assert r.status_code == 201, r.text
    assert r.json()["incluidos"] == ["a003"]
    assert await _ajustes(db) == []  # o item daqui muda na tabela dele
    (local,) = (await db.execute(select(PedidoItemLocal))).scalars().all()
    assert (local.item_codigo, local.descricao) == ("a003", NOME[FONE])
    depois = [
        _linha(0, AZUL, "248.00", item=ITEM_ID[AZUL], produtos="546.01"),
        _linha(1, ROSA, "298.00", item=ITEM_ID[ROSA], produtos="546.01"),
        _linha(2, "a003", "0.01", status="Aprovado", produtos="546.01"),
    ]
    assert await _espelho(db) == depois
    await _aviso_do_pedido(conta.order)
    assert await _espelho(db) == depois
    assert conta.puts() == []


async def test_o_produto_trocado_pode_voltar_pelo_incluir(client, db, harry, monkeypatch):
    """A Rosa saiu pelo Alterar (a conta ainda a tem): o Incluir a aceita de novo, e a troca não
    mexe na Rosa que entrou por aqui."""
    conta = await _montar(db, monkeypatch, harry)
    assert (await _trocar(client, ROSA, KIT)).status_code == 201
    r = await _incluir(client, ROSA)
    assert r.status_code == 201, r.text
    depois = [
        _linha(0, AZUL, "248.00", item=ITEM_ID[AZUL], produtos="546.01"),
        _linha(1, KIT, "298.00", item=ITEM_ID[ROSA], produtos="546.01"),
        _linha(2, ROSA, "0.01", status="Aprovado", produtos="546.01"),
    ]
    assert await _espelho(db) == depois
    await _aviso_do_pedido(conta.order)
    assert await _espelho(db) == depois


# ── a lixeira ─────────────────────────────────────────────────────────────


async def test_a_lixeira_do_vendido_grava_so_no_davinci(client, db, harry, monkeypatch):
    conta = await _montar(db, monkeypatch, harry)

    r = await _tirar(client, ROSA, AZUL)
    assert r.status_code == 201, r.text
    a = r.json()["alteracao"]
    assert a["tipo"] == "produto_removido"
    assert a["texto"] == svc.texto_produto_removido(NOME[ROSA], ROSA, 1, D("298.00"), AZUL)

    assert conta.puts() == []
    (ajuste,) = await _ajustes(db)
    assert (ajuste.tipo, ajuste.codigo, ajuste.codigo_recebe) == ("tirar", ROSA, AZUL)
    # A Rosa saiu e o valor dela foi para a Azul: o total da venda é o mesmo.
    assert await _espelho(db) == SO_O_AZUL
    (linha,) = await _linhas(db)
    assert linha.dados["pelo_davinci"] is True and linha.dados["sku_recebe"] == AZUL
    assert linha.dados.get("aviso") is None
    await _aviso_do_pedido(conta.order)
    assert await _espelho(db) == SO_O_AZUL


async def test_a_lixeira_divide_o_valor_sem_perder_centavo(client, db, harry, monkeypatch):
    conta = await _montar(db, monkeypatch, harry, itens=((AZUL, 3, 100.0), (ROSA, 1, 100.01)))
    assert (await _tirar(client, ROSA, AZUL)).status_code == 201
    linhas = [(r[2], r[3], r[4]) for r in await _espelho(db)]
    assert linhas == [(AZUL, 1, D("133.33")), (AZUL, 2, D("133.34"))]
    await _aviso_do_pedido(conta.order)
    assert [(r[2], r[3], r[4]) for r in await _espelho(db)] == linhas


async def test_o_incluido_nao_recebe_o_valor_do_vendido(client, db, harry, monkeypatch):
    conta = await _montar(db, monkeypatch, harry)
    assert (await _incluir(client, KIT)).status_code == 201
    r = await _tirar(client, AZUL, KIT)
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["code"] == "recebe_incluido"
    assert "use o Alterar" in r.json()["detail"]["message"]
    assert conta.puts() == [] and await _ajustes(db) == []


async def test_alterar_e_depois_tirar_o_produto_novo(client, db, harry, monkeypatch):
    conta = await _montar(db, monkeypatch, harry)
    assert (await _trocar(client, ROSA, KIT)).status_code == 201
    assert (await _tirar(client, KIT, AZUL)).status_code == 201
    assert [x.tipo for x in await _ajustes(db)] == ["trocar", "tirar"]
    assert await _espelho(db) == SO_O_AZUL
    await _aviso_do_pedido(conta.order)
    assert await _espelho(db) == SO_O_AZUL


# ── o pedido fake: a lixeira do ÚNICO produto, pelo DaVinci (17/12/2026) ──
#
# O Eduardo: "quando fosse pedido fake, a gente deixava o codigo de dentro do pedido sem nada,
# quando clicamos em excluir, ele sai e fica zerado no pedido porque e fake e volta para o estoque
# normal". A lixeira do último produto só aparecia com BLING_API_BASE (vazio em produção) e mandava
# o pedido sem item à conta de origem, que recusa.

# O aviso da tela e o motivo da nota segura: no lugar do "confira o pedido antes de emitir a nota"
# (o faturador que conferisse emitiria pela conta, que ainda tem o produto), "não há nota".
AVISO_FAKE = (
    "Produto tirado: o pedido ficou sem produto (o total da venda mudou de {antes} para "
    "{depois}). Não há nota a emitir."
)
NOTA_FAKE = (
    "Pedidos (Tirar {sku}): o pedido ficou sem produto (o total da venda mudou de {antes} para "
    "{depois}). Não há nota a emitir: não enfileire a nota deste pedido."
)
# A conta da plataforma: a base da comissão (o valor da venda), a comissão e o frete cobrados.
TAXAS = {"valorBase": 546.0, "taxaComissao": 65.52, "custoFrete": 21.9}


def _sem_produto(total="0.00"):
    """O espelho do pedido sem produto: a linha do pedido, sem item, Produtos 0, o total novo e
    `Aprovado` na Margem (sem produto não há o que a Margem decidir)."""
    return [(0, None, None, None, None, D("0.00"), D(total), "Aprovado")]


async def _taxas(db) -> list[tuple]:
    """A base, a comissão e o frete do espelho (a Margem e a Rentabilidade leem daqui)."""
    return [
        tuple(r)
        for r in (
            await db.execute(
                select(
                    func.round(BlingOrder.valorbase, 2),
                    func.round(BlingOrder.taxacomissao, 2),
                    func.round(BlingOrder.custofrete, 2),
                ).where(BlingOrder.numero == NUMERO)
            )
        ).all()
    ]


async def _decisao(db) -> list[tuple]:
    """A decisão da Margem nas linhas do pedido."""
    return [
        tuple(r)
        for r in (
            await db.execute(
                select(BlingOrder.status, BlingOrder.aprovado_por, BlingOrder.verificado)
                .where(BlingOrder.numero == NUMERO)
                .order_by(BlingOrder.item_index)
            )
        ).all()
    ]


async def _get(client):
    r = await client.get(f"{URL}/alteracoes")
    assert r.status_code == 200, r.text
    return r.json()


def _ontem() -> str:
    """A `data` do pedido como a conta manda (o espelho a guarda; o Faturamento filtra por ela)."""
    return (datetime.now(UTC) - timedelta(days=1)).date().isoformat()


async def _faturado(db) -> D:
    """O que o pedido soma no Faturamento: o `total` uma vez por pedido, nas situações dele."""
    agora = datetime.now(UTC)
    filtros = faturamento_pedidos.filtros_faturaveis(agora - timedelta(days=30), agora)
    por_pedido = (
        select(func.max(BlingOrder.total).label("total"))
        .where(*filtros, BlingOrder.numero == NUMERO)
        .group_by(BlingOrder.bling_id)
        .subquery()
    )
    return D(str(await db.scalar(select(func.coalesce(func.sum(por_pedido.c.total), 0)))))


def test_a_lixeira_do_unico_vale_pelo_davinci():
    """De fábrica a lixeira grava só no DaVinci: o pedido pode ficar sem produto. Com a chave de
    reserva (o PUT na conta), só com os pedidos no ERP próprio."""
    assert svc.tirar_o_unico_liberado() is True


async def test_tirar_o_unico_pelo_davinci_deixa_o_pedido_sem_produto(
    client, db, harry, monkeypatch, _ambiente
):
    conta = await _montar(db, monkeypatch, harry, itens=((AZUL, 1, 546.0),))
    conta.order["data"] = _ontem()
    conta.order["taxas"] = dict(TAXAS)
    g = await _get(client)
    assert (g["pode_tirar"], g["pode_tirar_o_unico"], g["sem_produto"]) == (False, True, False)

    r = await _tirar(client, AZUL, "")
    assert r.status_code == 201, r.text
    saida = r.json()
    # Nada escrito na conta; a retirada guardada aqui, sem quem receba o valor.
    assert conta.puts() == []
    (ajuste,) = await _ajustes(db)
    assert (ajuste.tipo, ajuste.codigo, ajuste.codigo_recebe) == ("tirar", AZUL, "")
    a = saida["alteracao"]
    assert a["texto"] == (
        f"Produto tirado: {NOME[AZUL]} ({AZUL}) · Qtd 1 · 546,00; o pedido ficou sem produto"
    )
    assert (a["sku_antes"], a["sku_recebe"], a["valor"]) == (AZUL, None, 546.0)
    assert saida["aviso"] == AVISO_FAKE.format(antes="543,00", depois="0,00")
    # A resposta já diz que o pedido ficou sem produto (a tela some com a lista e zera os totais).
    assert (saida["pode_tirar"], saida["pode_tirar_o_unico"]) == (False, False)
    assert (saida["sem_produto"], saida["total_sem_produto"]) == (True, 0.0)
    (linha,) = await _linhas(db)
    assert linha.dados["pelo_davinci"] is True and linha.dados["sku_recebe"] is None
    # O espelho: a linha do pedido fica, sem item (o Estoque devolve a reserva e a baixa por
    # ele), Produtos 0 e o total da venda 0; o Faturamento não conta mais a venda.
    assert await _espelho(db) == _sem_produto()
    assert await _faturado(db) == D("0")
    # A nota fica segura: o robô da NF pula o pedido, e o faturador lê que não há nota a emitir
    # (não o "confira o pedido", que o levaria a emitir pela conta, ainda com o produto).
    fat = (await db.execute(select(NfFaturamento))).scalar_one()
    assert fat.status_faturamento == "erro"
    assert fat.erro_faturamento == NOTA_FAKE.format(sku=AZUL, antes="543,00", depois="0,00")
    # A Margem: a linha do pedido, sem código, nasce `Aprovado` no nome de quem usou a lixeira (sem
    # isso o robô a tomaria por "sem categoria" e seguraria o pedido na conta) e a trilha diz.
    assert await _decisao(db) == [("Aprovado", harry.id, True)]
    trilha = (
        await db.execute(text("SELECT acao, valor_novo, origem, mudado_por FROM margem_audit"))
    ).all()
    assert [tuple(t) for t in trilha] == [("status", "Aprovado", "pedidos2_sem_produto", harry.id)]
    # A base da venda sai (a Rentabilidade e a Margem não contam o produto que voltou): cai para o
    # total que ficou; a comissão e o frete cobrados pela plataforma ficam (custo do fake).
    assert await _taxas(db) == [(D("0.00"), D("65.52"), D("21.90"))]
    # O retrato da Margem foi refeito.
    assert _ambiente == [{"pedido_bling": NUMERO, "forcar": True}]
    # O aviso do pedido traz a venda como a conta a tem (com o produto e o total de antes): o
    # pedido segue sem produto, com o total novo, a base zerada e a decisão.
    await _aviso_do_pedido(conta.order)
    assert await _espelho(db) == _sem_produto()
    assert await _faturado(db) == D("0")
    assert await _taxas(db) == [(D("0.00"), D("65.52"), D("21.90"))]
    assert len((await db.execute(text("SELECT 1 FROM margem_audit"))).all()) == 1
    # O GET de depois: sem lixeira e o pedido sem produto.
    g = await _get(client)
    assert (g["pode_tirar"], g["pode_tirar_o_unico"]) == (False, False)
    assert (g["sem_produto"], g["total_sem_produto"]) == (True, 0.0)
    # Outro clique já não acha o produto; nada mais é gravado.
    r2 = await _tirar(client, AZUL, "")
    assert r2.status_code == 409 and r2.json()["detail"]["code"] == "item_nao_encontrado"
    assert len(await _ajustes(db)) == 1 and len(await _linhas(db)) == 1


async def test_tirar_o_ultimo_que_ficou_pelo_davinci_com_3_na_conta(client, db, harry, monkeypatch):
    """O pedido real: 3 produtos na conta, 2 tirados pelo DaVinci (o valor deles no que ficou).
    A lixeira do último olha o pedido como o DaVinci o vê (1 produto), não o da conta (3): antes
    o corpo saía da conta e dava 422 `campos_vazios_tirar`. O total cai para o frete."""
    tres = ((AZUL, 1, 248.0), (ROSA, 1, 298.0), (FONE, 1, 100.0))
    conta = await _montar(db, monkeypatch, harry, itens=tres)
    conta.order["transporte"]["frete"] = 20.0
    conta.order["total"] = 663.0  # 646 − 3 de desconto + 20 de frete
    conta.order["data"] = _ontem()
    assert (await _tirar(client, ROSA, AZUL)).status_code == 201
    assert (await _tirar(client, FONE, AZUL)).status_code == 201
    assert [r[2:5] for r in await _espelho(db)] == [(AZUL, 1, D("646.00"))]
    assert await _faturado(db) == D("663.00")
    g = await _get(client)
    assert (g["pode_tirar"], g["pode_tirar_o_unico"]) == (False, True)

    r = await _tirar(client, AZUL, "")
    assert r.status_code == 201, r.text
    assert r.json()["aviso"] == AVISO_FAKE.format(antes="663,00", depois="20,00")
    assert r.json()["alteracao"]["valor"] == 646.0  # o valor que o Azul tinha recebido
    assert conta.puts() == []
    assert [(x.codigo, x.codigo_recebe) for x in await _ajustes(db)] == [
        (ROSA, AZUL),
        (FONE, AZUL),
        (AZUL, ""),
    ]
    assert await _espelho(db) == _sem_produto("20.00")
    assert await _faturado(db) == D("20.00")
    # A conta segue com os 3 e o total de antes: o aviso do pedido não desfaz nada.
    await _aviso_do_pedido(conta.order)
    assert await _espelho(db) == _sem_produto("20.00")
    assert (await _get(client))["total_sem_produto"] == 20.0


async def test_tirar_o_unico_pelo_davinci_so_quando_e_o_unico(client, db, harry, monkeypatch):
    """Com 2 produtos, sem quem receba o valor é 422; com quem recebe, o caminho de sempre."""
    conta = await _montar(db, monkeypatch, harry)
    g = await _get(client)
    assert (g["pode_tirar"], g["pode_tirar_o_unico"]) == (True, False)
    r = await _tirar(client, ROSA, "")
    assert r.status_code == 422 and r.json()["detail"]["code"] == "campos_vazios_tirar"
    assert await _ajustes(db) == [] and await _linhas(db) == []
    assert await _espelho(db) == ESPELHO_ANTES
    assert (await _tirar(client, ROSA, AZUL)).status_code == 201
    assert conta.puts() == []


async def test_tirar_o_unico_com_outro_produto_na_conta_recusa(client, db, harry, monkeypatch):
    """O espelho atrasado diz 1 produto, mas a conta (sem mudança daqui que o explique) tem 2: o
    pedido como o DaVinci o vê tem 2, e nada é gravado."""
    conta = await _montar(db, monkeypatch, harry)
    await db.execute(BlingOrder.__table__.delete().where(BlingOrder.item_codigo == ROSA))
    await db.commit()
    r = await _tirar(client, AZUL, "")
    assert r.status_code == 422 and r.json()["detail"]["code"] == "campos_vazios_tirar"
    assert conta.puts() == [] and await _ajustes(db) == [] and await _linhas(db) == []


async def test_o_mesmo_clique_nao_tira_o_unico_duas_vezes(client, db, harry, monkeypatch):
    """Sem PUT não há `incerto`: a mesma chave da tela devolve a mesma alteração."""
    await _montar(db, monkeypatch, harry, itens=((AZUL, 2, 273.0),))
    chave = str(uuid.uuid4())
    primeira = await _tirar(client, AZUL, "", chave=chave)
    segunda = await _tirar(client, AZUL, "", chave=chave)
    assert primeira.status_code == 201, primeira.text
    assert segunda.status_code in (200, 201)
    assert segunda.json()["alteracao"]["id"] == primeira.json()["alteracao"]["id"]
    assert primeira.json()["alteracao"]["texto"].endswith(
        "· Qtd 2 · 546,00; o pedido ficou sem produto"
    )
    assert len(await _ajustes(db)) == 1 and len(await _linhas(db)) == 1
    assert await _espelho(db) == _sem_produto()


async def test_o_pedido_sem_produto_pode_receber_produto_de_novo(client, db, harry, monkeypatch):
    """Tirado o único, o Incluir põe outro produto (a 0,01): o total da venda fica no frete. A
    venda continua sem produto DELA: a tela segue com os totais do espelho (Produtos e Desconto
    0,01, total 0,00), nunca mais os da venda na loja (546,01 / 3,01 / 543,00)."""
    conta = await _montar(db, monkeypatch, harry, itens=((AZUL, 1, 546.0),))
    assert (await _tirar(client, AZUL, "")).status_code == 201
    r = await _incluir(client, KIT)
    assert r.status_code == 201, r.text
    assert [(x[2], x[4], x[5], x[6]) for x in await _espelho(db)] == [
        (KIT, D("0.01"), D("0.01"), D("0.00"))
    ]
    g = await _get(client)
    assert (g["sem_produto"], g["pode_tirar_o_unico"]) == (True, True)
    assert (g["produtos_sem_produto"], g["total_sem_produto"]) == (0.01, 0.0)
    await _aviso_do_pedido(conta.order)
    assert [(x[2], x[6]) for x in await _espelho(db)] == [(KIT, D("0.00"))]
    # Tirado também o incluído, o pedido volta a ficar vazio, com os Produtos 0.
    assert (await _tirar(client, KIT, "")).status_code == 201
    g = await _get(client)
    assert (g["sem_produto"], g["produtos_sem_produto"], g["total_sem_produto"]) == (True, 0.0, 0.0)


async def test_o_pino_da_margem_no_pedido_sem_produto(client, db, harry, monkeypatch):
    """A linha do pedido sem produto nasce `Aprovado` também quando o aviso do pedido a grava de
    novo (a linha refeita, sem decisão); a decisão de alguém na linha fica como está."""
    conta = await _montar(db, monkeypatch, harry, itens=((AZUL, 1, 546.0),))
    assert (await _tirar(client, AZUL, "")).status_code == 201
    assert await _decisao(db) == [("Aprovado", harry.id, True)]
    # A linha sumiu do espelho (outra gravação por cima): o aviso do pedido a refaz com o pino.
    await db.execute(BlingOrder.__table__.delete().where(BlingOrder.numero == NUMERO))
    await db.commit()
    await _aviso_do_pedido(conta.order)
    assert await _decisao(db) == [("Aprovado", harry.id, True)]
    # Alguém reprovou na Margem: o aviso seguinte não põe o pino por cima.
    await db.execute(
        BlingOrder.__table__.update()
        .where(BlingOrder.numero == NUMERO)
        .values(status="Reprovado", verificado=False)
    )
    await db.commit()
    await _aviso_do_pedido(conta.order)
    assert await _decisao(db) == [("Reprovado", harry.id, False)]


async def test_a_decisao_de_alguem_fica_quando_o_pedido_fica_sem_produto(
    client, db, harry, monkeypatch
):
    """A linha que vira a do pedido sem produto já tinha a decisão de alguém (Reprovado na
    Margem): a lixeira não a troca pelo pino."""
    await _montar(db, monkeypatch, harry, itens=((AZUL, 1, 546.0),))
    await db.execute(
        BlingOrder.__table__.update()
        .where(BlingOrder.numero == NUMERO)
        .values(status="Reprovado", aprovado_por=harry.id)
    )
    await db.commit()
    assert (await _tirar(client, AZUL, "")).status_code == 201
    assert [d[0] for d in await _decisao(db)] == ["Reprovado"]
    assert (await db.execute(text("SELECT 1 FROM margem_audit"))).all() == []


@pytest.mark.parametrize("como", ["a conta ganhou outro produto", "o código mudou na conta"])
async def test_o_pino_do_pedido_sem_produto_nao_passa_para_o_produto_que_volta(
    client, db, harry, monkeypatch, como
):
    """O pino `Aprovado` é do pedido SEM produto. A conta de origem ganha outro produto depois da
    lixeira (ou o código do item muda nela): o produto entra na mesma linha (a 0) e não leva o
    pino, nem fica no nome de quem usou a lixeira. Sem decisão, a Margem e o robô o olham como
    qualquer produto; o retrato da Margem do pedido vazio (decidido, que não é relido) sai, para a
    leitura seguinte trazer os números do produto. A trilha diz que o pino saiu."""
    conta = await _montar(db, monkeypatch, harry, itens=((AZUL, 1, 546.0),))
    assert (await _tirar(client, AZUL, "")).status_code == 201
    assert await _decisao(db) == [("Aprovado", harry.id, True)]
    linha = await db.scalar(select(BlingOrder.id).where(BlingOrder.numero == NUMERO))
    await db.execute(
        text(
            "INSERT INTO verificar_margem (bling_order_item_id, pedido_bling, bling_id, "
            "situacao, bling_status_margem, aprovado_por) "
            "VALUES (:id, :p, :b, '6', 'Aprovado', :por)"
        ),
        {"id": str(linha), "p": NUMERO, "b": BLING_ID, "por": str(harry.id)},
    )
    await db.commit()

    if como == "a conta ganhou outro produto":
        conta.order["itens"].append(_item(ROSA, 298.0))
    else:
        conta.order["itens"][0] = _item(ROSA, 546.0)
    await _aviso_do_pedido(conta.order)

    assert [(r[0], r[2], r[7]) for r in await _espelho(db)] == [(0, ROSA, None)]
    assert await _decisao(db) == [(None, None, False)]
    assert await db.scalar(select(BlingOrder.id).where(BlingOrder.numero == NUMERO)) == linha
    retrato = await db.execute(
        text("SELECT 1 FROM verificar_margem WHERE bling_order_item_id = :id"), {"id": str(linha)}
    )
    assert retrato.all() == []
    trilha = await db.execute(
        text(
            "SELECT valor_antigo, valor_novo, origem, mudado_por FROM margem_audit "
            "ORDER BY created_at, valor_antigo NULLS FIRST"
        )
    )
    assert [tuple(t) for t in trilha] == [
        (None, "Aprovado", "pedidos2_sem_produto", harry.id),
        ("Aprovado", None, "pedidos2_sem_produto", None),
    ]
    # O aviso seguinte, com o mesmo produto: nada muda (o pino não volta, a trilha não cresce).
    await _aviso_do_pedido(conta.order)
    assert await _decisao(db) == [(None, None, False)]
    assert len((await db.execute(text("SELECT 1 FROM margem_audit"))).all()) == 2


# ── a conta das mudanças (PURA) ───────────────────────────────────────────


def _ajuste(n, tipo, codigo, *, novo=None, recebe=None, descricao=None):
    return SimpleNamespace(
        id=n,
        tipo=tipo,
        codigo=codigo,
        codigo_novo=novo,
        codigo_recebe=recebe,
        descricao_nova=descricao,
    )


def _pedido(*itens):
    return {
        "id": 1,
        "total": 10.0,
        "itens": [
            {"id": 100 + n, "codigo": c, "quantidade": q, "valor": v, "produto": {"id": 9}}
            for n, (c, q, v) in enumerate(itens)
        ],
    }


def _resumo(order):
    return [(i["codigo"], i["quantidade"], i["valor"]) for i in order["itens"]]


def test_aplicar_troca_o_codigo_e_tira_o_id_do_produto_antigo():
    order = _pedido(("a", 1, 10.0), ("b", 2, 5.0))
    saida = ajustes.aplicar(order, [_ajuste(1, "trocar", "A", novo="C", descricao="Produto C")])
    assert _resumo(saida) == [("c", 1, 10.0), ("b", 2, 5.0)]
    trocado = saida["itens"][0]
    assert trocado["id"] == 100 and "produto" not in trocado and trocado["descricao"] == "Produto C"
    assert order["itens"][0]["codigo"] == "a"  # o pedido lido não muda


def test_aplicar_nao_faz_duas_vezes_e_faz_so_a_mudanca_nova():
    order = _pedido(("a", 1, 10.0), ("c", 1, 5.0))
    um = _ajuste(1, "trocar", "a", novo="b")
    dois = _ajuste(2, "trocar", "c", novo="a")
    pronto = ajustes.aplicar(order, [um, dois])
    assert _resumo(pronto) == [("b", 1, 10.0), ("a", 1, 5.0)]
    # De novo sobre o pedido já mudado: o "a" de agora não vira "b".
    assert _resumo(ajustes.aplicar(pronto, [um, dois])) == _resumo(pronto)
    tres = _ajuste(3, "tirar", "a", recebe="b")
    assert _resumo(ajustes.aplicar(pronto, [um, dois, tres])) == [("b", 1, 15.0)]
    assert _resumo(ajustes.aplicar(order, [um, dois, tres])) == [("b", 1, 15.0)]


def test_aplicar_nao_toca_no_item_que_o_davinci_pos():
    order = _pedido(("a", 1, 10.0), ("b", 1, 5.0))
    order["itens"].append(
        {"codigo": "a", "quantidade": 1, "valor": 0.01, pedido_itens_locais.MARCA: "x"}
    )
    saida = ajustes.aplicar(order, [_ajuste(1, "tirar", "a", recebe="b")])
    assert _resumo(saida) == [("b", 1, 15.0), ("a", 1, 0.01)]


@pytest.mark.parametrize(
    "itens",
    [
        (("a", 1, 248.0), ("b", 1, 298.0)),
        (("a", 3, 100.0), ("b", 1, 100.01)),
        (("a", 2, 50.0), ("b", 2, 10.0), ("c", 1, 1.0)),
    ],
)
def test_aplicar_tira_com_a_mesma_conta_do_corpo_para_tirar(itens):
    order = _pedido(*itens)
    corpo, _r = svc.corpo_para_tirar(order, sku="b", sku_recebe="a")
    saida = ajustes.aplicar(order, [_ajuste(1, "tirar", "b", recebe="a")])
    assert _resumo(saida) == _resumo(corpo)
    total = sum(D(str(v)) * q for _c, q, v in itens)
    assert sum(D(str(v)) * q for _c, q, v in _resumo(saida)) == total


def test_aplicar_sem_o_item_ou_com_erro_nao_derruba():
    order = _pedido(("a", 1, 10.0))
    assert _resumo(ajustes.aplicar(order, [_ajuste(1, "trocar", "zz", novo="b")])) == _resumo(order)
    assert _resumo(ajustes.aplicar(order, [_ajuste(2, "tirar", "a", recebe="b")])) == _resumo(order)
    quebrado = SimpleNamespace(id=3, tipo="trocar")  # sem os campos: a mudança fica de fora
    assert _resumo(ajustes.aplicar(order, [quebrado])) == _resumo(order)


def _vendido(*itens, frete=0.0, desconto=3.0, outras=None):
    order = _pedido(*itens)
    produtos = sum(D(str(v)) * q for _c, q, v in itens)
    order["totalProdutos"] = float(produtos)
    order["desconto"] = {"valor": desconto, "unidade": "REAL"}
    order["transporte"] = {"frete": frete}
    if outras is not None:
        order["outrasDespesas"] = outras
    order["total"] = float(produtos - D(str(desconto)) + D(str(frete)) + D(str(outras or 0)))
    return order


def test_aplicar_tira_o_unico_e_o_total_cai_para_o_frete():
    order = _vendido(("a", 2, 50.0), frete=12.5, outras=1.5)
    order["taxas"] = {"valorBase": 100.0, "taxaComissao": 12.0, "custoFrete": 9.0}
    unico = _ajuste(1, "tirar", "A", recebe="")
    saida = ajustes.aplicar(order, [unico])
    assert saida["itens"] == []
    assert (saida["totalProdutos"], saida["total"]) == (0.0, 14.0)
    assert saida["desconto"] == {"valor": 0, "unidade": "REAL"}
    # A base da comissão sai (o espelho cai para o total); a comissão e o frete ficam.
    assert saida["taxas"] == {"valorBase": 0, "taxaComissao": 12.0, "custoFrete": 9.0}
    assert order["total"] == 111.0 and len(order["itens"]) == 1  # o pedido lido não muda
    # De novo sobre o pedido já mudado: nada muda; e sobre o pedido da conta, o mesmo resultado.
    assert ajustes.aplicar(saida, [unico]) == saida
    assert ajustes.aplicar(order, [unico]) == saida


def test_aplicar_tira_dois_com_valor_e_o_ultimo_sem_ninguem():
    order = _vendido(("a", 1, 248.0), ("b", 1, 298.0), ("c", 1, 100.0), frete=20.0)
    mudancas = [
        _ajuste(1, "tirar", "b", recebe="a"),
        _ajuste(2, "tirar", "c", recebe="a"),
        _ajuste(3, "tirar", "a", recebe=None),
    ]
    saida = ajustes.aplicar(order, mudancas)
    assert (saida["itens"], saida["totalProdutos"], saida["total"]) == ([], 0.0, 20.0)
    # Só os dois primeiros: o total da venda não muda (o valor passou para o "a").
    meio = ajustes.aplicar(order, mudancas[:2])
    assert _resumo(meio) == [("a", 1, 646.0)] and meio["total"] == order["total"]
    assert ajustes.aplicar(meio, mudancas) == saida


def test_aplicar_sem_ninguem_com_outro_produto_da_conta_tira_so_o_valor_dele():
    """A conta ganhou outro produto depois da lixeira do único: só o valor que saiu deixa os
    Produtos e o total."""
    order = _vendido(("a", 1, 100.0), ("d", 1, 40.0), frete=10.0)
    saida = ajustes.aplicar(order, [_ajuste(1, "tirar", "a", recebe="")])
    assert _resumo(saida) == [("d", 1, 40.0)]
    assert (saida["totalProdutos"], saida["total"]) == (40.0, 47.0)
    assert saida["desconto"] == {"valor": 3.0, "unidade": "REAL"}


def test_aplicar_sem_ninguem_deixa_o_item_que_o_davinci_pos():
    order = _vendido(("a", 1, 100.0), frete=5.0)
    local = {"codigo": "z", "quantidade": 1, "valor": 0.01, pedido_itens_locais.MARCA: "x"}
    order["itens"].append(local)
    saida = ajustes.aplicar(order, [_ajuste(1, "tirar", "a", recebe="")])
    assert _resumo(saida) == [("z", 1, 0.01)]
    assert (saida["totalProdutos"], saida["total"]) == (0.01, 5.0)
    # No caminho do espelho, o item local entra depois e soma aos Produtos; o total fica no frete.
    so_da_conta = _vendido(("a", 1, 100.0), frete=5.0)
    pronto = pedido_itens_locais.com_os_itens(
        ajustes.aplicar(so_da_conta, [_ajuste(1, "tirar", "a", recebe="")]), [local]
    )
    assert (pronto["totalProdutos"], pronto["total"]) == (0.01, 5.0)


# ── a migration ───────────────────────────────────────────────────────────


async def test_migration_sobe_e_desce(db):
    spec = importlib.util.spec_from_file_location("migration_0616", MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.revision == "0616_pedido_ajuste_local"
    assert mod.down_revision == "0615_reembolsos"
    schema = get_settings().database_schema
    mod.SCHEMA = schema

    async def existe() -> bool:
        return bool(
            await db.scalar(
                text(
                    "SELECT 1 FROM information_schema.tables"
                    " WHERE table_schema = :s AND table_name = 'pedido_ajuste_local'"
                ),
                {"s": schema},
            )
        )

    def _rodar(conn, funcao):
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            funcao()

    conn = await db.connection()
    assert await existe()
    await conn.run_sync(_rodar, mod.downgrade)
    assert not await existe()
    await conn.run_sync(_rodar, mod.upgrade)
    assert await existe()
    await db.commit()
    await db.execute(
        text(
            "INSERT INTO pedido_ajuste_local (bling_id, tipo, codigo, codigo_novo)"
            " VALUES (1, 'trocar', 'a', 'b'), (1, 'tirar', 'b', NULL)"
        )
    )
    ids = (await db.execute(text("SELECT id FROM pedido_ajuste_local ORDER BY id"))).scalars().all()
    assert len(ids) == 2 and ids[0] < ids[1]
    await db.execute(text("DELETE FROM pedido_ajuste_local"))
    await db.commit()
