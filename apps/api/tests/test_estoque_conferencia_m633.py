"""M-633 (07/12/2026): Estoque › aba Conferência, o servidor (GET /api/estoque/conferencia).

Os pedidos conferidos por dia em cada armazém (tag de envio). O ERP é o de verdade, como em
test_estoque_movimentacao.py (as mesmas `erp`, `cena` e `variantes`). Nada chama o Bling.
"""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy import select

from app.models import CentroCusto, Product, ProdutoCadastro, ProdutoRegra, UserRole
from app.services import estoque_movimentacao as svc
from tests.test_estoque_movimentacao import DIA, DIA2, VER, _usuario, brasilia, marcar, vender
from tests.test_estoque_movimentacao import cena, erp, variantes  # noqa: F401 (fixtures)

DIA3 = "2026-12-03"
TAGS = [".cd", ".ci", ".pi", ".ra", ".sa", ".sp"]


async def _pegar(client, **params):
    return await client.get("/api/estoque/conferencia", params=params)


def _vazio() -> dict[str, list[str]]:
    return {t: [] for t in TAGS}


def _dia(data: str, pedidos: dict[str, list[str]]) -> dict:
    """Um dia da resposta sem nada pago (M-870: os campos do Financeiro vêm vazios)."""
    return {
        "data": data,
        "pedidos": pedidos,
        "financeiro": {},
        # nada pago: todos os pedidos do dia, por armazém
        "a_pagar": {t: len(ns) for t, ns in sorted(pedidos.items()) if ns},
        "lancado": None,
        "lancados": [],
    }


async def _cena_m633(db, erp, cena) -> None:
    """Saídas com pedido nos dias 1 e 2 e as marcas do administrador no próprio dia."""
    # 350100: a001.ci e a001.pi no dia 1 — dois armazéns: conta em cada um.
    vender(erp, "a001.ci", "350100", brasilia(DIA, 10))
    vender(erp, "a001.pi", "350100", brasilia(DIA, 10))
    # 350101: a001.pi nos dias 1 e 2, os dois conferidos: só no 1º dia.
    vender(erp, "a001.pi", "350101", brasilia(DIA, 11))
    vender(erp, "a001.pi", "350101", brasilia(DIA2, 11))
    # 350102: a001.pi e a002.pi no dia 2 — o mesmo armazém: uma vez só.
    vender(erp, "a001.pi", "350102", brasilia(DIA2, 12))
    vender(erp, "a002.pi", "350102", brasilia(DIA2, 12))
    # 350103: z2825 (celular sem tag), conferido: em coluna nenhuma.
    vender(erp, "z2825", "350103", brasilia(DIA, 10))
    # 350104: a001.ci no dia 2, sem marca no dia 2: não conferido.
    vender(erp, "a001.ci", "350104", brasilia(DIA2, 10))
    marcar(db, cena.admin, "a001.ci", DIA, brasilia(DIA, 18))
    marcar(db, cena.admin, "a001.pi", DIA, brasilia(DIA, 18))
    marcar(db, cena.admin, "a001.pi", DIA2, brasilia(DIA2, 18))
    marcar(db, cena.admin, "a002.pi", DIA2, brasilia(DIA2, 18))
    marcar(db, cena.admin, "z2825", DIA, brasilia(DIA, 18))
    await db.commit()


@pytest.mark.asyncio
async def test_m633_pedidos_conferidos_por_dia_e_armazem(db, client, auth_as, erp, cena):
    await _cena_m633(db, erp, cena)
    auth_as(cena.admin)
    r = await _pegar(client, de=DIA, ate=DIA3)
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert set(corpo) == {"de", "ate", "tags", "centros", "dias", "financeiro_ativo"}
    assert corpo["financeiro_ativo"] is True
    assert (corpo["de"], corpo["ate"]) == (DIA, DIA3)
    # Administrador: todas as tags de Cadastros › Tag de envio, A–Z, mesmo zeradas.
    assert corpo["tags"] == TAGS
    assert isinstance(corpo["centros"], list)
    assert corpo["centros"] == sorted(set(corpo["centros"]), key=svc.ordem_nome)
    # Todos os dias do período, mesmo sem pedido; cada pedido uma vez por armazém.
    assert corpo["dias"] == [
        _dia(DIA, {**_vazio(), ".ci": ["350100"], ".pi": ["350100", "350101"]}),
        _dia(DIA2, {**_vazio(), ".pi": ["350102"]}),
        _dia(DIA3, _vazio()),
    ]
    # Só o dia 2: o 350101 conta no dia 2 (o 1º dia do período em que valeu).
    r = await _pegar(client, de=DIA2, ate=DIA2)
    assert r.json()["dias"] == [
        _dia(DIA2, {**_vazio(), ".pi": ["350101", "350102"]}),
    ]
    # Rodar 2x: o mesmo.
    assert (await _pegar(client, de=DIA, ate=DIA3)).json() == corpo


@pytest.mark.asyncio
async def test_conferencia_tolerancia_de_05_a_13_12(db, client, auth_as, erp, cena, monkeypatch):
    """Dono, 12/12/2026: na semana de 05/12 a 13/12 a marca feita depois conta na aba Conferência
    (o .pi marcou o 07/12 só em 08/12); a partir de 14/12, só a do próprio dia."""
    vender(erp, "a001.pi", "370107", brasilia("2026-12-07", 10))
    vender(erp, "a001.ci", "370107", brasilia("2026-12-07", 10))
    vender(erp, "a001.pi", "370114", brasilia("2026-12-14", 10))
    marcar(db, cena.admin, "a001.pi", "2026-12-07", brasilia("2026-12-08", 11))
    marcar(db, cena.admin, "a001.pi", "2026-12-14", brasilia("2026-12-15", 11))
    await db.commit()
    auth_as(cena.admin)

    async def por_dia():
        r = await _pegar(client, de="2026-12-07", ate="2026-12-14")
        assert r.status_code == 200, r.text
        return {d["data"]: d["pedidos"] for d in r.json()["dias"] if any(d["pedidos"].values())}

    # Só a .pi foi marcada: a .ci do mesmo pedido continua fora; o 14/12 marcado em 15/12 não conta.
    assert await por_dia() == {"2026-12-07": {**_vazio(), ".pi": ["370107"]}}
    monkeypatch.setattr(svc, "TOLERANCIA_M381", None)
    assert await por_dia() == {}


@pytest.mark.asyncio
async def test_m633_os_mesmos_pedidos_conferidos_da_movimentacao(db, client, auth_as, erp, cena):
    """Os pedidos de cada armazém, somados todos os dias, são os "pedidos_conferidos" dos códigos
    daquele armazém na Movimentação; o total da coluna (soma dos dias) não repete pedido."""
    await _cena_m633(db, erp, cena)
    auth_as(cena.admin)
    conf = (await _pegar(client, de=DIA, ate=DIA3)).json()
    mov = await client.get("/api/estoque/movimentacao", params={"de": DIA, "ate": DIA3})
    assert mov.status_code == 200, mov.text
    da_movimentacao: dict[str, set[str]] = {}
    for x in mov.json()["data"]:
        if x["tag_envio"] and x["pedidos_conferidos"]:
            da_movimentacao.setdefault(x["tag_envio"], set()).update(x["pedidos_conferidos"])
    da_conferencia: dict[str, set[str]] = {}
    for tag in conf["tags"]:
        numeros = [n for d in conf["dias"] for n in d["pedidos"][tag]]
        assert len(numeros) == len(set(numeros)), tag  # o Total não repete
        if numeros:
            da_conferencia[tag] = set(numeros)
    assert da_conferencia == da_movimentacao == {
        ".ci": {"350100"},
        ".pi": {"350100", "350101", "350102"},
    }


@pytest.mark.asyncio
async def test_m633_filtro_por_centro_de_custo(db, client, auth_as, erp, cena, variantes):
    mala = CentroCusto(nome="Mala")
    db.add(mala)
    await db.flush()
    cd = await db.scalar(select(ProdutoCadastro.id).where(ProdutoCadastro.nome == ".cd"))
    # Malas sem tag no código, com a Tag de envio .cd no cadastro (M-463); só a 14 com o centro.
    db.add_all(
        [
            ProdutoRegra(sku_base="b633.14", centro_custo_id=mala.id, tag_envio_id=cd),
            ProdutoRegra(sku_base="b633.16", tag_envio_id=cd),
        ]
    )
    for sku in ("b633.14", "b633.16"):
        erp.command("criar-" + sku, "product.create", {"sku": sku, "name": "Mala " + sku})
        db.add(
            Product(
                user_id=cena.admin.id,
                sku=sku,
                name="Mala " + sku,
                stock=1,
                reserved_stock=0,
                min_stock=0,
                situacao="A",
                formato="S",
            )
        )
    await db.commit()
    vender(erp, "b633.14", "350200", brasilia(DIA, 10))
    vender(erp, "b633.16", "350201", brasilia(DIA, 10))
    vender(erp, "a001.ci", "350202", brasilia(DIA, 10))
    for sku in ("b633.14", "b633.16", "a001.ci"):
        marcar(db, cena.admin, sku, DIA, brasilia(DIA, 18))
    await db.commit()
    auth_as(cena.admin)

    todos = (await _pegar(client, de=DIA, ate=DIA)).json()
    assert todos["dias"] == [
        _dia(DIA, {**_vazio(), ".cd": ["350200", "350201"], ".ci": ["350202"]})
    ]
    assert "Mala" in todos["centros"]
    for centro in (["Mala"], [" mala "], ["Mala", "Eletro"]):
        r = await client.get(
            "/api/estoque/conferencia", params={"de": DIA, "ate": DIA, "centro": centro}
        )
        assert r.status_code == 200, r.text
        corpo = r.json()
        assert corpo["dias"] == [_dia(DIA, {**_vazio(), ".cd": ["350200"]})], centro
        # As colunas e o menu de centros não encolhem com o filtro.
        assert (corpo["tags"], corpo["centros"]) == (todos["tags"], todos["centros"])
    r = await client.get(
        "/api/estoque/conferencia", params={"de": DIA, "ate": DIA, "centro": "Eletro"}
    )
    assert r.json()["dias"] == [_dia(DIA, _vazio())]


@pytest.mark.asyncio
async def test_conferencia_so_do_administrador_e_a_movimentacao_segue_por_tag(
    db, client, auth_as, erp, cena, monkeypatch
):
    """11/12/2026 (dono: "a aba Conferência é só do administrador"): quem entra por tag lê a
    Movimentação (a cerca por tag intacta) e recebe 403 admin_only na Conferência; o
    administrador lê as duas como antes."""
    monkeypatch.setattr(svc, "SO_ADMINISTRADOR", False)
    await _cena_m633(db, erp, cena)
    pi = await _usuario(db, "operador pi", UserRole.USER, tags=["pi"])
    gerente = await _usuario(
        db, "gerente", UserRole.USER, tags=["pi"], perms={**VER, "controle_estoque_see_all": True}
    )
    sem_tag = await _usuario(db, "sem tag", UserRole.USER, tags=[])
    marcar(db, pi, "a001.pi", DIA, brasilia(DIA, 19))
    await db.commit()

    # Operador com tag, também o que vê as marcas de todos, e o sem tag: 403 admin_only, com
    # qualquer período (a recusa vem antes da conta do período e da cerca por tag).
    for pessoa in (pi, gerente, sem_tag):
        auth_as(pessoa)
        for params in ({"de": DIA, "ate": DIA2}, {"de": DIA, "ate": DIA, "centro": "Mala"}, {}):
            r = await client.get("/api/estoque/conferencia", params=params)
            assert (r.status_code, r.json()["detail"]) == (403, {"code": "admin_only"}), (
                pessoa.name,
                params,
            )

    # A Movimentação continua de quem entra por tag, com a cerca: só os códigos da .pi, e as
    # rotas de entradas e saídas recusam o código de outra tag.
    auth_as(pi)
    mov = await client.get("/api/estoque/movimentacao", params={"de": DIA, "ate": DIA2})
    assert mov.status_code == 200, mov.text
    skus = [x["sku"] for x in mov.json()["data"]]
    assert skus and all(s.endswith(".pi") for s in skus), skus
    assert {"a001.pi", "a002.pi"} <= set(skus)
    a001 = next(x for x in mov.json()["data"] if x["sku"] == "a001.pi")
    assert sorted(a001["pedidos_conferidos"]) == ["350100", "350101"]
    r = await client.get(
        "/api/estoque/movimentacao/saidas", params={"sku": "a001.pi", "de": DIA, "ate": DIA2}
    )
    assert r.status_code == 200, r.text
    r = await client.get(
        "/api/estoque/movimentacao/saidas", params={"sku": "a001.ci", "de": DIA, "ate": DIA2}
    )
    assert (r.status_code, r.json()["detail"]) == (403, {"code": "tag_not_allowed"})
    auth_as(sem_tag)
    r = await client.get("/api/estoque/movimentacao", params={"de": DIA, "ate": DIA2})
    assert (r.status_code, r.json()["detail"]) == (403, {"code": "no_stock_tag"})

    # O administrador: a Conferência igual a antes (todas as tags, as marcas dele e as de todos).
    auth_as(cena.admin)
    r = await _pegar(client, de=DIA, ate=DIA2)
    assert r.status_code == 200, r.text
    assert r.json()["tags"] == TAGS
    assert r.json()["dias"] == [
        _dia(DIA, {**_vazio(), ".ci": ["350100"], ".pi": ["350100", "350101"]}),
        _dia(DIA2, {**_vazio(), ".pi": ["350102"]}),
    ]
    assert (
        await client.get("/api/estoque/movimentacao", params={"de": DIA, "ate": DIA2})
    ).status_code == 200


@pytest.mark.asyncio
async def test_conferencia_de_outro_administrador_sem_tag_continua_200(
    db, client, auth_as, erp, cena
):
    """O papel é que decide (services/estoque_movimentacao.admin): outro administrador, sem tag
    nenhuma, lê a Conferência inteira."""
    await _cena_m633(db, erp, cena)
    outro = await _usuario(db, "outro administrador", UserRole.ADMIN, tags=[])
    auth_as(outro)
    r = await _pegar(client, de=DIA, ate=DIA)
    assert r.status_code == 200, r.text
    assert r.json()["tags"] == TAGS


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "de,ate", [("", DIA), (DIA, ""), (None, None), ("2026-02-30", DIA), (DIA2, DIA)]
)
async def test_m633_periodo_invalido(client, auth_as, erp, cena, de, ate):
    auth_as(cena.admin)
    params = {k: v for k, v in (("de", de), ("ate", ate)) if v is not None}
    r = await client.get("/api/estoque/conferencia", params=params)
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == {"code": "periodo", "message": "Período inválido."}


@pytest.mark.asyncio
async def test_m633_erp_fora_e_503_nunca_zero(client, auth_as, erp, cena, monkeypatch):
    auth_as(cena.admin)
    original = svc._TRANSPORTE_ERP

    def fora(_request):
        raise httpx.ConnectError("fora")

    class SoOsPedidosFora(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            if request.url.path == svc.ROTA_PEDIDOS:
                raise httpx.ReadTimeout("tempo")
            return await original.handle_async_request(request)

    for transporte in (
        httpx.MockTransport(fora),
        httpx.MockTransport(lambda _r: httpx.Response(500, json={"code": "x"})),
        SoOsPedidosFora(),
    ):
        monkeypatch.setattr(svc, "_TRANSPORTE_ERP", transporte)
        r = await _pegar(client, de=DIA, ate=DIA)
        assert r.status_code == 503, r.text
        assert r.json()["detail"] == {
            "code": "movimentacao_indisponivel",
            "message": "Não foi possível ler a movimentação.",
        }
    monkeypatch.setattr(svc, "_TRANSPORTE_ERP", original)
    assert (await _pegar(client, de=DIA, ate=DIA)).status_code == 200
