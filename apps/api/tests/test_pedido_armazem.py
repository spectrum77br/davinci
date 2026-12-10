"""O item que chega sem o armazém no código vale pelo armazém que a reserva do Estoque escolheu
(10/12/2026, Marco): a cópia das escolhas, o código de saída e a cerca por equipe."""

from datetime import UTC, date, datetime

import httpx
import pytest
from sqlalchemy import select

from app.models import BlingOrder, PedidoItemArmazem, PedidoItemArmazemLeitura, StoreInfo
from app.routers import pedidos_operacao
from app.services import pedido_armazem
from app.services.nf_auto_enfileirar import _filtra_estoques_do_sabado

URL = "/api/estoque/pedidos/operacao"
PERIODO = {"data_inicio": "2026-12-10", "data_fim": "2026-12-10"}
DIA = date(2026, 12, 10)


@pytest.mark.parametrize(
    ("codigo", "armazem", "esperado"),
    [
        ("dg019+a001", ".sp", "dg019.sp+a001.sp"),
        ("dg072", ".PI", "dg072.pi"),
        (" dg019 + a001 ", ".ra", "dg019.ra+a001.ra"),
        ("dg019.ra+a001.ra", ".sp", "dg019.ra+a001.ra"),  # já traz o armazém
        ("z2840.us", ".sp", "z2840.us"),
        ("b011.24", ".sp", "b011.24.sp"),
        ("dg019+a001", None, "dg019+a001"),
        ("dg019+a001", "sp", "dg019+a001"),  # armazém sem o ponto não é da lista
        ("", ".sp", ""),
        (None, ".sp", None),
    ],
)
def test_codigo_com_armazem(codigo, armazem, esperado):
    assert pedido_armazem.codigo_com_armazem(codigo, armazem) == esperado


def _erp(monkeypatch, respostas):
    pedidas = []

    def responder(request):
        pedidas.append(dict(request.url.params))
        corpo = respostas.pop(0)
        if isinstance(corpo, int):
            return httpx.Response(corpo, json={})
        return httpx.Response(200, json=corpo)

    monkeypatch.setattr(pedido_armazem, "_TRANSPORTE_ERP", httpx.MockTransport(responder))
    return pedidas


async def _guardado(db):
    rows = await db.execute(
        select(PedidoItemArmazem.bling_id, PedidoItemArmazem.item_codigo, PedidoItemArmazem.armazem)
    )
    return sorted(tuple(r) for r in rows)


async def test_copia_a_carga_inteira_e_depois_so_o_que_mudou(db, monkeypatch):
    um = {"bling_id": 1, "itens": [{"codigo": "DG019+A001", "armazem": ".sp"}]}
    dois = {"bling_id": 2, "itens": [{"codigo": "dg072", "armazem": ".pi"}]}
    pedidas = _erp(
        monkeypatch,
        [
            {"ate": "t1", "pedidos": [um, dois]},
            # o 1 mudou de armazém, o 2 deixou de ter item sem armazém, o 3 é novo
            {
                "ate": "t2",
                "pedidos": [
                    {"bling_id": 1, "itens": [{"codigo": "dg019+a001", "armazem": ".ra"}]},
                    {"bling_id": 2, "itens": []},
                    {"bling_id": 3, "itens": [{"codigo": "a001", "armazem": ".ci"}]},
                ],
            },
            503,
            {"ate": "t2", "pedidos": "estranho"},
        ],
    )
    r = await pedido_armazem.sincronizar(db)
    assert r == {"ok": True, "pedidos": 2, "itens": 2, "carga_inteira": True}
    assert await _guardado(db) == [(1, "dg019+a001", ".sp"), (2, "dg072", ".pi")]
    r = await pedido_armazem.sincronizar(db)
    assert r == {"ok": True, "pedidos": 3, "itens": 2, "carga_inteira": False}
    assert await _guardado(db) == [(1, "dg019+a001", ".ra"), (3, "a001", ".ci")]
    # ERP fora ou resposta estranha: nada muda, nem o ponto da leitura
    assert (await pedido_armazem.sincronizar(db))["ok"] is False
    assert (await pedido_armazem.sincronizar(db))["ok"] is False
    assert await _guardado(db) == [(1, "dg019+a001", ".ra"), (3, "a001", ".ci")]
    assert (await db.get(PedidoItemArmazemLeitura, 1)).ate == "t2"
    assert pedidas == [{}, {"depois": "t1"}, {"depois": "t2"}, {"depois": "t2"}]


def _pedido(numero, indice, sku, loja="981"):
    return BlingOrder(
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
        data=datetime(2026, 12, 10, 12, tzinfo=UTC),
        nome_destinatario="Comprador",
    )


@pytest.fixture
async def equipe(db, make_user, auth_as, monkeypatch):
    pessoa = await make_user(permissions={"controle_estoque": {"view": True}})
    pessoa.stock_tags = ["pi"]
    db.add(
        StoreInfo(user_id=pessoa.id, platform="shopee", account_name="loja", bling_store_id="981")
    )
    db.add_all(
        [
            _pedido("971001", 0, "dg072"),  # sem armazém: a reserva pôs no .pi
            _pedido("971002", 0, "dg019+a001"),  # sem armazém: a reserva pôs no .sp
            _pedido("971003", 0, "dg090"),  # sem armazém e sem escolha ainda
            _pedido("971004", 0, "dg054.pi"),  # com armazém, como sempre
            _pedido("971005", 0, "DG072 "),  # outra grafia do mesmo código
        ]
    )
    db.add_all(
        [
            PedidoItemArmazem(bling_id=971001, item_codigo="dg072", armazem=".pi"),
            PedidoItemArmazem(bling_id=971002, item_codigo="dg019+a001", armazem=".sp"),
            PedidoItemArmazem(bling_id=971005, item_codigo="dg072", armazem=".pi"),
        ]
    )
    await db.commit()

    async def catalogo(skus):
        return {s: {"sku": s, "nome": s, "disponivel": 7} for s in skus}

    monkeypatch.setattr(pedidos_operacao.pedidos_estoque_catalogo, "por_sku", catalogo)
    auth_as(pessoa)
    return pessoa


async def test_a_equipe_do_armazem_escolhido_ve_o_pedido_sem_armazem_no_codigo(client, equipe):
    r = await client.get(URL, params=PERIODO)
    assert r.status_code == 200, r.text
    linhas = {i["pedido_bling"]: i for i in r.json()["data"]}
    # do .pi: o que a reserva pôs lá (nas duas grafias) e o que já trazia o armazém
    assert set(linhas) == {"971001", "971004", "971005"}
    assert (linhas["971001"]["sku"], linhas["971001"]["tag"]) == ("dg072", "pi")
    # o saldo é o do registro do armazém escolhido
    assert linhas["971001"]["disponivel"] == 7


async def test_a_etiqueta_so_sai_para_a_equipe_do_armazem_escolhido(db, equipe):
    from fastapi import HTTPException

    from app.routers import estoque

    await estoque._exigir_pacotes_visiveis(db, equipe, ["971001", "971004", "971005"])
    for numero in ("971002", "971003"):
        with pytest.raises(HTTPException) as erro:
            await estoque._exigir_pacotes_visiveis(db, equipe, [numero])
        assert erro.value.detail == {"code": "pedido_de_outra_equipe", "pedidos": [numero]}


async def test_a_nf_de_sabado_conta_o_armazem_escolhido(db, equipe):
    numeros = ["971001", "971002", "971003", "971004"]
    sabado = dict.fromkeys(numeros, {"pi"})
    assert await _filtra_estoques_do_sabado(db, numeros, sabado) == ["971001", "971004"]
    sabado = dict.fromkeys(numeros, {"sp"})
    assert await _filtra_estoques_do_sabado(db, numeros, sabado) == ["971002"]


async def test_o_destino_do_lote_conhece_os_armazens_de_cadastros(db, monkeypatch):
    from app.routers import importacao
    from app.services import sku_tag_envio

    async def lista(_session):
        return [".cd", ".ci", ".dv", ".pi", ".ra", ".sp", ".zz", "solta"]

    monkeypatch.setattr(sku_tag_envio, "tags_de_envio", lista)
    sufixos = (await importacao._sufixos_de_tag(db)).split("|")
    # os de sempre (com o .sa e o .us), o .dv e o armazém novo; nome sem ponto não entra
    assert sufixos == ["cd", "ci", "dv", "pi", "ra", "sa", "sp", "us", "zz"]


async def test_o_filtro_por_tag_desliga_o_jit_so_na_transacao_da_leitura(equipe):
    """Auditoria de 10/12: a coluna com o armazém escolhido, repetida para cada tag, fazia o
    Postgres compilar (JIT) a consulta a cada leitura (8,4 s). O filtro desliga o JIT só nesta
    transação; a configuração do banco não muda. O conftest fixa jit=off na conexão de teste,
    então aqui a conexão volta ao padrão da produção (jit=on) e é a mesma do começo ao fim."""
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import AsyncSession

    import app.db as _db
    from app.routers import estoque

    async with _db.engine.connect() as conn:
        await conn.execute(text("SET jit = on"))
        await conn.commit()
        pid = (await conn.execute(text("SELECT pg_backend_pid()"))).scalar_one()
        await conn.rollback()
        sessao = AsyncSession(bind=conn)
        filtro = await estoque._filtro_itens_de_pedido(
            sessao, pedido_armazem.codigo_de_saida_sql(), ["pi"], []
        )
        assert (await sessao.execute(text("SHOW jit"))).scalar_one() == "off"
        numeros = set(
            await sessao.scalars(
                select(BlingOrder.numero).where(filtro, BlingOrder.numero.like("9710%"))
            )
        )
        assert numeros == {"971001", "971004", "971005"}
        await sessao.rollback()
        # mesma conexão, transação nova: o JIT voltou ao padrão
        assert (await conn.execute(text("SELECT pg_backend_pid()"))).scalar_one() == pid
        assert (await conn.execute(text("SHOW jit"))).scalar_one() == "on"
