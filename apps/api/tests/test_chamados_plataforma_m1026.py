"""M-1026 (Prévia 180, parte 1/7, 17/12/2026): o servidor dos Chamados manda o nº do pedido NA
PLATAFORMA, porque o Bling está saindo do sistema e as telas (partes 3 e 4) passam a mostrar o
símbolo da plataforma + esse nº.

- IA de Chamado (GET /api/chamados/ia, `decisoes`) e Gerente › Casos (GET
  /api/chamados/ia/propostas) mandam `pedido_marketplace`; a Casos manda a plataforma pelo CÓDIGO
  (o valor gravado é livre: 'Mercado Livre', 'tiktok shop', 'meli').
- As recusas do excluir em lote dizem "pedido Shopee 2612162AWPSD54 · chamado 2612090DEN4XHYN";
  sem o nº da plataforma, "pedido 314711 · chamado …" como antes.
- Vazios na leitura, sem gravar nada: o chamado antigo sem `pedido_marketplace` mostra o
  `numeroloja` do espelho (vazio ou igual ao nº Bling = nenhum) e a plataforma vazia vem da loja do
  pedido (store_id; sem ele, a loja de mesmo código do Bling).
Só números de pedido de exemplo; nenhum dado de cliente.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import event, select

import app.db as _db
from app.models import (
    BlingOrder,
    Chamado,
    ChamadoCerebro,
    ChamadoMensagem,
    ChamadoProposta,
    Company,
    Marketplace,
    Store,
    StoreStatus,
    UserRole,
)
from app.routers import chamados as rota
from app.services import chamados_lista

pytestmark = pytest.mark.asyncio

T0 = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)


def _ch(**kw) -> Chamado:
    base = {"origem": "devolucao", "canal": "manual", "conta": "oliveira"}
    base.update(kw)
    return Chamado(**base)


def _pedido(numero: str, numeroloja: str | None, *, loja: str | None = None, store_id=None):
    return BlingOrder(
        id=uuid4(),
        numero=numero,
        numeroloja=numeroloja,
        bling_id=int(numero),
        situacao="6",
        loja=loja,
        store_id=store_id,
        data=T0,
        item_index=0,
        item_codigo="a3005",
        item_descricao="item",
        item_quantidade=1,
    )


async def _loja(db, marketplace: Marketplace, *, bling_store_id: int | None = None) -> Store:
    empresa = Company(razao_social="Empresa teste", apelido=f"teste-{uuid4().hex[:6]}")
    db.add(empresa)
    await db.flush()
    loja = Store(
        company_id=empresa.id,
        marketplace=marketplace,
        status=StoreStatus.ACTIVE,
        bling_store_id=bling_store_id,
    )
    db.add(loja)
    await db.flush()
    return loja


async def _admin(make_user, auth_as):
    auth_as(await make_user(role=UserRole.ADMIN))


async def _cenario(db) -> dict[str, Chamado]:
    """Os exemplos da prévia: gravado (Shopee, oliveira), antigo sem o nº (ML, só no espelho),
    espelho com o próprio nº Bling (nenhum), sem pedido, e sem plataforma (pela loja)."""
    shopee = await _loja(db, Marketplace.SHOPEE)
    await _loja(db, Marketplace.TIKTOK, bling_store_id=205000)
    db.add_all(
        [
            _pedido("313720", "2000020120163466"),
            _pedido("312500", "312500"),
            _pedido("308296", "2611100NNSN2HR", store_id=shopee.id),
            _pedido("303842", "586590183815283973", loja="205000"),
        ]
    )
    chs = {
        "gravado": _ch(
            pedido_bling="314711",
            pedido_marketplace="2612162AWPSD54",
            plataforma="shopee",
            chamado="2612090DEN4XHYN",
        ),
        "espelho": _ch(pedido_bling="313720", plataforma="Mercado Livre", conta="forpaper"),
        "igual": _ch(pedido_bling="312500", plataforma="tiktok shop", conta="atv"),
        "sem_pedido": _ch(pedido_marketplace="2000015257260637", plataforma="meli"),
        "sem_plat_store": _ch(pedido_bling="308296", plataforma=None, conta="mega"),
        "sem_plat_loja": _ch(pedido_bling="303842", plataforma="", conta="atv"),
    }
    db.add_all(chs.values())
    await db.commit()
    return chs


# ------------------------------------------------------------------ IA de Chamado


async def test_ia_de_chamado_manda_o_numero_da_plataforma(client, make_user, auth_as, db):
    await _admin(make_user, auth_as)
    ia = ChamadoCerebro(nome="IA de Chamado", token_hash="h-m1026", ligada=True)  # noqa: S106
    db.add(ia)
    chs = await _cenario(db)
    for ch in chs.values():
        db.add(
            ChamadoMensagem(
                chamado_id=ch.id,
                direcao="sistema",
                tipo="analise",
                texto="Esperar a plataforma.",
                canal="manual",
                status="registrada",
                autor_nome="IA de Chamado",
            )
        )
    await db.commit()

    r = await client.get("/api/chamados/ia")
    assert r.status_code == 200, r.text
    por_id = {d["chamado_id"]: d for d in r.json()["decisoes"]}
    assert len(por_id) == len(chs)

    def campos(nome: str) -> tuple:
        d = por_id[str(chs[nome].id)]
        return (d["pedido_bling"], d["pedido_marketplace"], d["plataforma"])

    # o gravado vale; o vazio vem do espelho; igual ao nº Bling = nenhum
    assert campos("gravado") == ("314711", "2612162AWPSD54", "shopee")
    assert campos("espelho") == ("313720", "2000020120163466", "Mercado Livre")
    assert campos("igual") == ("312500", None, "tiktok shop")
    assert campos("sem_pedido") == (None, "2000015257260637", "meli")
    # plataforma vazia: pela loja do pedido (store_id; senão a loja de mesmo código do Bling)
    assert campos("sem_plat_store") == ("308296", "2611100NNSN2HR", "shopee")
    assert campos("sem_plat_loja") == ("303842", "586590183815283973", "tiktok")

    # a avaliação de uma decisão usa a mesma saída
    mid = por_id[str(chs["espelho"].id)]["mensagem_id"]
    r = await client.put(
        f"/api/chamados/ia/decisoes/{mid}/avaliacao", json={"certo": True, "correcao": None}
    )
    assert r.status_code == 200, r.text
    assert r.json()["pedido_marketplace"] == "2000020120163466"

    # nada foi gravado no chamado
    gravados = dict(
        (await db.execute(select(Chamado.pedido_bling, Chamado.pedido_marketplace))).all()
    )
    assert gravados["313720"] is None and gravados["308296"] is None


# ------------------------------------------------------------------ Gerente › Casos


async def test_gerente_casos_manda_o_numero_e_o_codigo_da_plataforma(
    client, make_user, auth_as, db
):
    await _admin(make_user, auth_as)
    chs = await _cenario(db)
    for ch in chs.values():
        db.add(ChamadoProposta(chamado_id=ch.id, cerebro_nome="Gerente de Chamados", faria="olhar"))
    await db.commit()

    r = await client.get("/api/chamados/ia/propostas")
    assert r.status_code == 200, r.text
    por_id = {p["chamado_id"]: p for p in r.json()["propostas"]}

    def campos(nome: str) -> tuple:
        p = por_id[str(chs[nome].id)]
        return (p["pedido_bling"], p["pedido_marketplace"], p["plataforma"])

    assert campos("gravado") == ("314711", "2612162AWPSD54", "shopee")
    # o código, não o texto gravado ('Mercado Livre', 'tiktok shop', 'meli')
    assert campos("espelho") == ("313720", "2000020120163466", "ml")
    assert campos("igual") == ("312500", None, "tiktok")
    assert campos("sem_pedido") == (None, "2000015257260637", "ml")
    assert campos("sem_plat_store") == ("308296", "2611100NNSN2HR", "shopee")
    assert campos("sem_plat_loja") == ("303842", "586590183815283973", "tiktok")


# ------------------------------------------------------------------ excluir em lote, recusas


async def test_nome_do_chamado_nas_recusas_prefere_o_numero_da_plataforma(db):
    a = _ch(
        pedido_bling="314711",
        pedido_marketplace="2612162AWPSD54",
        plataforma="shopee",
        chamado="2612090DEN4XHYN",
    )
    b = _ch(pedido_bling="314711", chamado="2612090DEN4XHYN")
    c = _ch(pedido_marketplace="2000020120163466", plataforma="Mercado Livre")
    d = _ch(pedido_marketplace="X-77", plataforma=None, chamado="9")
    e = _ch()
    db.add_all([a, b, c, d, e])
    await db.commit()
    nomes = await rota._nomes_dos_chamados(db, [str(x.id) for x in (a, b, c, d, e)] + ["nada"])
    assert nomes == {
        str(a.id): "pedido Shopee 2612162AWPSD54 · chamado 2612090DEN4XHYN",
        str(b.id): "pedido 314711 · chamado 2612090DEN4XHYN",
        str(c.id): "pedido ML 2000020120163466 · chamado sem nº",
        str(d.id): "pedido X-77 · chamado 9",
        str(e.id): "sem pedido · chamado sem nº",
    }


# ------------------------------------------------------------------ a lista (vazios na leitura)


async def test_lista_preenche_os_vazios_sem_gravar(client, make_user, auth_as, db):
    await _admin(make_user, auth_as)
    chs = await _cenario(db)
    r = await client.get("/api/chamados", params={"limit": 50})
    assert r.status_code == 200, r.text
    por_id = {i["id"]: i for i in r.json()["items"]}

    def campos(nome: str) -> tuple:
        i = por_id[str(chs[nome].id)]
        return (i["pedido_marketplace"], i["plataforma"])

    assert campos("gravado") == ("2612162AWPSD54", "shopee")
    assert campos("espelho") == ("2000020120163466", "Mercado Livre")
    assert campos("igual") == (None, "tiktok shop")
    assert campos("sem_pedido") == ("2000015257260637", "meli")
    assert campos("sem_plat_store") == ("2611100NNSN2HR", "shopee")
    assert campos("sem_plat_loja") == ("586590183815283973", "tiktok")
    # a busca aceita os dois números: o gravado e o nº Bling...
    r = await client.get("/api/chamados", params={"search": "2612162AWPSD54"})
    assert [i["id"] for i in r.json()["items"]] == [str(chs["gravado"].id)]
    r = await client.get("/api/chamados", params={"search": "314711"})
    assert [i["id"] for i in r.json()["items"]] == [str(chs["gravado"].id)]
    # ...e o nº da plataforma que a lista mostrou vindo do espelho (o link da IA e da
    # Gerente › Casos vai por ele)
    r = await client.get("/api/chamados", params={"search": "2000020120163466"})
    assert [i["id"] for i in r.json()["items"]] == [str(chs["espelho"].id)]
    db.expire_all()
    for ch in (await db.execute(select(Chamado))).scalars():
        assert ch.pedido_marketplace in (None, "2612162AWPSD54", "2000015257260637")
        assert ch.plataforma in ("shopee", "Mercado Livre", "tiktok shop", "meli", None, "")


async def test_vazios_em_lote_sem_consulta_quando_nada_falta(db):
    chs = await _cenario(db)
    cheios = [chs["gravado"]]
    consultas: list[str] = []

    def _conta(conn, cursor, statement, *a, **kw):
        consultas.append(statement)

    engine = _db.engine.sync_engine
    event.listen(engine, "before_cursor_execute", _conta)
    try:
        v = await chamados_lista.vazios_da_leitura(db, cheios)
        assert consultas == []
        v = await chamados_lista.vazios_da_leitura(db, list(chs.values()))
    finally:
        event.remove(engine, "before_cursor_execute", _conta)
    # 1 dos números + 2 das plataformas (pedidos e lojas), para a lista toda
    assert len(consultas) == 3
    assert v.pedido_marketplace(chs["espelho"]) == "2000020120163466"
    assert v.plataforma(chs["sem_plat_loja"]) == "tiktok"
