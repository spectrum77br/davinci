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
- o item que o Incluir pôs por aqui é trocado na linha dele e não recebe o valor de outro.
"""

# ruff: noqa: F811 — `harry` e `_ambiente` são fixtures importadas do arquivo irmão
from __future__ import annotations

import importlib.util
import uuid
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import select, text

from app.config import get_settings
from app.models import PedidoAjusteLocal, PedidoItemLocal
from app.services import pedido_ajustes_locais as ajustes
from app.services import pedido_alteracoes as svc
from app.services import pedido_itens_locais
from tests.test_pedido_alteracoes_incluir_tirar import (  # noqa: F401 — fixtures do arquivo irmão
    AZUL,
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
