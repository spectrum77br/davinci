"""M-1003 (Prévia 179 parte A, 17/12/2026) — Pedidos › Devolução, o servidor: cada peça leva a
Equipe (o Nome, no cadastro Venda › Equipe, da equipe da loja do pedido) e o Centro de custo (o do
PRODUTO da peça), e a lista vem cortada pela cerca de centro de custo da pessoa
(services/centro_custo_acesso), junto com a cerca da equipe que já existia.

Só dados FALSOS. O Estoque (o CSV do ERP) é de mentira (as fixtures de test_devolucao_financeiro_m867).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest_asyncio
from sqlalchemy import text, update

from app.models import (
    CentroCusto,
    Equipe,
    Product,
    ProductCategory,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    StoreInfo,
    UserRole,
)
from app.models.produto_cadastro import CHAVE_TAG_ENVIO
from app.services import centro_custo_acesso as cca
from app.services import equipes as equipes_svc
from app.services import pedido_manutencao as pm
from tests.test_devolucao_financeiro_m867 import (  # noqa: F401 (fixtures)
    DEZ,
    ROTA,
    _bid,
    _gravar,
    _pedido,
    _peca,
    admin,
    estoque,
    regra_padrao,
)
from tests.test_estoque_movimentacao import variantes  # noqa: F401 (fixture)

VER = {"devolucoes": {"view": True, "edit": False, "delete": False}}


@pytest_asyncio.fixture
async def centros(db, make_user, variantes):  # noqa: F811
    """Celular (dg053 escolhido no produto), Mala (b030.18 e b030.24 escolhidos; o b777 pela
    categoria do b777.cd) e Eletro (nenhum produto). As tags de envio .sp, .cd e .pi."""
    tipo = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    db.add(tipo)
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tipo.id, nome=t) for t in (".sp", ".cd", ".pi"))
    ccs = {n: CentroCusto(nome=n) for n in ("Celular", "Mala", "Eletro")}
    db.add_all(ccs.values())
    await db.flush()
    dono = await make_user()
    db.add_all(
        [
            ProdutoRegra(sku_base="dg053", centro_custo_id=ccs["Celular"].id),
            ProdutoRegra(sku_base="b030.18", centro_custo_id=ccs["Mala"].id),
            ProdutoRegra(sku_base="b030.24", centro_custo_id=ccs["Mala"].id),
            ProductCategory(bling_category_id=777, name="Mala"),
            Product(
                user_id=dono.id,
                sku="b777.cd",
                name="Mala Falsa pelo número",
                category="777",
                situacao="A",
                updated_at=datetime.now(UTC),
            ),
        ]
    )
    await db.commit()
    return {n: c.id for n, c in ccs.items()}


async def _loja(db, make_user, codigo: int | None, loja: str) -> None:
    dono = await make_user(role=UserRole.USER, permissions={})
    db.add(
        StoreInfo(
            user_id=dono.id,
            platform="shopee",
            account_name=f"loja-{uuid4().hex[:8]}",
            sales_team=codigo,
            bling_store_id=loja,
        )
    )
    await db.commit()


async def _pessoa(db, make_user, auth_as, centros_ids, equipes=None):
    u = await make_user(role=UserRole.USER, permissions=VER)
    u.stock_tags = ["dv"]
    u.sales_teams = equipes
    u.centros_custo = None if centros_ids is None else [str(i) for i in centros_ids]
    await db.commit()
    auth_as(u)
    return u


async def _itens(client) -> list[dict]:
    r = await client.get(ROTA)
    assert r.status_code == 200, r.text
    return r.json()["itens"]


def _por_peca(itens: list[dict], campo: str) -> dict[tuple[str, str], object]:
    return {(i["pedido_bling"], i["codigo"]): i[campo] for i in itens}


# ================================================================ a equipe


async def test_equipe_pelo_storeinfo_da_loja_do_pedido(client, db, admin, make_user):
    """A StoreInfo cujo bling_store_id é a loja do pedido, com o nome de agora do cadastro. Loja com
    duas equipes: A–Z com " · ". Sem StoreInfo, sem equipe ou com o código 201: null."""
    s = uuid4().hex[:6]
    loja = {k: f"{k}-{s}" for k in ("um", "dois", "sem_info", "sem_equipe")}
    await _loja(db, make_user, 101, loja["um"])
    await _loja(db, make_user, 102, loja["dois"])
    await _loja(db, make_user, 101, loja["dois"])
    await _loja(db, make_user, 102, loja["dois"])  # a mesma equipe outra vez: não repete
    await _loja(db, make_user, None, loja["sem_equipe"])
    await _gravar(
        db,
        _pedido("310001", loja=loja["um"]),
        _peca("310001"),
        _pedido("310002", loja=loja["dois"]),
        _peca("310002"),
        _pedido("310003", loja=loja["sem_info"]),
        _peca("310003"),
        _pedido("310004", loja=loja["sem_equipe"]),
        _peca("310004"),
        _pedido("310006"),  # sem loja
        _peca("310006"),
    )

    async def _equipes() -> dict[str, str | None]:
        return {i["pedido_bling"]: i["equipe"] for i in await _itens(client)}

    assert await _equipes() == {
        "310001": "Equipe 1",
        "310002": "Equipe 1 · Equipe 2",
        "310003": None,
        "310004": None,
        "310006": None,
    }
    # Renomeada no cadastro: o nome novo, e a ordem A–Z segue o nome.
    await db.execute(update(Equipe).where(Equipe.id == 101).values(nome="Londres"))
    await db.commit()
    eq = await _equipes()
    assert (eq["310001"], eq["310002"]) == ("Londres", "Equipe 2 · Londres")


async def test_codigo_fora_do_cadastro_fica_sem_equipe(db, make_user):
    """O 201 e o 10001 (códigos que não são de equipe) não têm nome. A chave estrangeira não deixa a
    conta gravar um código fora do cadastro; aqui ela sai só nesta transação, que é desfeita."""
    s = uuid4().hex[:6]
    dono = await make_user(role=UserRole.USER, permissions={})
    try:
        await db.execute(
            text("ALTER TABLE store_info DROP CONSTRAINT fk_store_info_sales_team_equipes")
        )
        db.add_all(
            StoreInfo(
                user_id=dono.id,
                platform="shopee",
                account_name=f"loja-{c}-{s}",
                sales_team=c,
                bling_store_id=loja,
            )
            for c, loja in ((201, f"a{s}"), (10001, f"b{s}"), (201, f"c{s}"), (102, f"c{s}"))
        )
        await db.flush()
        nomes = await equipes_svc.nomes_das_lojas(db, [f"a{s}", f"b{s}", f"c{s}", None, ""])
        assert nomes == {f"c{s}": "Equipe 2"}
    finally:
        await db.rollback()


async def test_a_loja_e_comparada_como_vem(client, db, admin, make_user):
    """A mesma régua da cerca de equipe (BlingOrder.loja IN bling_store_id, sem mexer no texto)."""
    s = uuid4().hex[:6]
    await _loja(db, make_user, 103, f"L{s}")
    await _gravar(db, _pedido("310011", loja=f"L{s}"), _peca("310011"))
    await _gravar(db, _pedido("310012", loja=f"l{s}"), _peca("310012"))
    eq = {i["pedido_bling"]: i["equipe"] for i in await _itens(client)}
    assert eq == {"310011": "Equipe 3", "310012": None}


# ================================================================ o centro de custo


async def test_centro_pelo_produto_da_peca(client, db, admin, centros):
    await _gravar(
        db,
        _pedido("310101"),
        _peca("310101", sku="dg053.sp"),
        _peca("310101", sku=" b030.18 ", created_at=DEZ + timedelta(minutes=1)),
        _peca("310101", sku="b777", created_at=DEZ + timedelta(minutes=2)),  # o número, sem tag
        _peca("310101", sku="zz900.sp", created_at=DEZ + timedelta(minutes=3)),  # sem centro
        _peca("310101", sku=None, created_at=DEZ + timedelta(minutes=4)),  # sem código
    )
    itens = await _itens(client)
    assert [i["centro_custo"] for i in itens] == [None, None, "Mala", "Mala", "Celular"]


# ================================================================ a cerca de centro


async def _cena_mala_e_celular(db):
    await _gravar(
        db,
        # Mala + Celular no mesmo pedido.
        _pedido("310201"),
        _peca("310201", sku="b030.18"),
        _peca("310201", sku="dg053.sp", created_at=DEZ + timedelta(minutes=1)),
        # Só Celular.
        _pedido("310202"),
        _peca("310202", sku="dg053.sp"),
        # Produto sem centro e peça sem código.
        _pedido("310203"),
        _peca("310203", sku="zz900.sp"),
        _peca("310203", sku=None, created_at=DEZ + timedelta(minutes=2)),
        # O número sem tag, de Mala.
        _pedido("310204"),
        _peca("310204", sku="b777"),
    )


async def test_so_mala_ve_so_as_pecas_de_mala(client, db, make_user, auth_as, centros):
    await _cena_mala_e_celular(db)
    await _pessoa(db, make_user, auth_as, [centros["Mala"]])
    itens = await _itens(client)
    assert sorted((i["pedido_bling"], i["codigo"], i["centro_custo"]) for i in itens) == [
        ("310201", "b030.18", "Mala"),  # o pedido Mala+Celular volta só com a Mala
        ("310204", "b777", "Mala"),
    ]


async def test_lista_que_fica_vazia_nao_le_o_estoque(
    client, db, make_user, auth_as, centros, estoque, monkeypatch
):
    await _cena_mala_e_celular(db)
    lidas = {"estoque": 0}
    original = pm.ler_estoque

    async def _ler(*a, **k):
        lidas["estoque"] += 1
        return await original(*a, **k)

    monkeypatch.setattr(pm, "ler_estoque", _ler)
    await _pessoa(db, make_user, auth_as, [centros["Eletro"]])
    r = await client.get(ROTA)
    assert r.status_code == 200, r.text
    assert (r.json()["itens"], r.json()["estoque_lido"], lidas["estoque"]) == ([], True, 0)


async def test_admin_null_e_todos_os_centros_veem_tudo(
    client, db, make_user, auth_as, centros, admin
):
    await _cena_mala_e_celular(db)
    esperado = {
        ("310201", "b030.18"): "Mala",
        ("310201", "dg053"): "Celular",
        ("310202", "dg053"): "Celular",
        ("310203", "zz900"): None,
        ("310203", None): None,
        ("310204", "b777"): "Mala",
    }
    admin.centros_custo = [str(centros["Mala"])]  # o administrador não tem cerca
    await db.commit()
    auth_as(admin)
    assert _por_peca(await _itens(client), "centro_custo") == esperado
    await _pessoa(db, make_user, auth_as, None)  # NULL = todos
    assert _por_peca(await _itens(client), "centro_custo") == esperado
    await _pessoa(db, make_user, auth_as, list(centros.values()))  # todos os que existem
    assert _por_peca(await _itens(client), "centro_custo") == esperado


async def test_cerca_de_equipe_e_de_centro_juntas(client, db, make_user, auth_as, centros):
    s = uuid4().hex[:6]
    l1, l2 = f"91{s}", f"92{s}"
    await _loja(db, make_user, 101, l1)
    await _loja(db, make_user, 102, l2)
    await _gravar(
        db,
        _pedido("310301", loja=l1),
        _peca("310301", sku="b030.24"),  # equipe e centro: fica
        _pedido("310302", loja=l1),
        _peca("310302", sku="dg053.sp"),  # da equipe, de outro centro
        _pedido("310303", loja=l2),
        _peca("310303", sku="b030.18"),  # do centro, de outra equipe
    )
    await _pessoa(db, make_user, auth_as, [centros["Mala"]], equipes=[101])
    itens = await _itens(client)
    assert [(i["pedido_bling"], i["equipe"], i["centro_custo"]) for i in itens] == [
        ("310301", "Equipe 1", "Mala")
    ]


# ================================================================ a leitura do centro falha


async def test_centro_que_nao_le_503_com_cerca_e_lista_inteira_sem(
    client, db, make_user, auth_as, centros, admin, monkeypatch
):
    s = uuid4().hex[:6]
    await _loja(db, make_user, 101, f"93{s}")
    await _cena_mala_e_celular(db)
    await _gravar(db, _pedido("310205", loja=f"93{s}"), _peca("310205", sku="b030.18"))

    async def _cai(*_a, **_k):
        raise RuntimeError("banco fora")

    monkeypatch.setattr(cca, "centros_dos_codigos", _cai)
    # O administrador: a lista inteira, o centro vazio; a sessão segue (a equipe é lida depois).
    itens = await _itens(client)
    assert len(itens) == 7
    assert {i["centro_custo"] for i in itens} == {None}
    assert {i["pedido_bling"]: i["equipe"] for i in itens}["310205"] == "Equipe 1"
    # NULL (todos) também.
    await _pessoa(db, make_user, auth_as, None)
    assert len(await _itens(client)) == 7
    # Com cerca: nunca "tudo".
    await _pessoa(db, make_user, auth_as, [centros["Mala"]])
    r = await client.get(ROTA)
    assert (r.status_code, r.json()["detail"]) == (
        503,
        {"code": "centro_indisponivel", "message": cca.MSG_SEM_LEITURA},
    )


# ================================================================ quanto é lido


async def test_sem_pecas_nao_le_centro_nem_loja(client, db, make_user, auth_as, monkeypatch):
    chamadas: list[str] = []

    async def _centros(*_a, **_k):
        chamadas.append("centro")
        return {}

    original = equipes_svc.equipes_do_cadastro

    async def _cadastro(*a, **k):
        chamadas.append("equipes")
        return await original(*a, **k)

    monkeypatch.setattr(cca, "centros_dos_codigos", _centros)
    monkeypatch.setattr(equipes_svc, "equipes_do_cadastro", _cadastro)
    # A lista vazia.
    await _pessoa(db, make_user, auth_as, None)
    assert await _itens(client) == []
    assert chamadas == []
    # As peças existem, mas a cerca da equipe tira todas (equipe sem loja: nada).
    await _gravar(db, _pedido("310401", loja="loja-de-ninguem"), _peca("310401"))
    await _pessoa(db, make_user, auth_as, None, equipes=[103])
    chamadas.clear()
    assert await _itens(client) == []
    # (a cerca da equipe lê o cadastro pelo routers/estoque, que não passa por aqui)
    assert chamadas == []


async def test_a_leitura_do_centro_vai_em_lotes(client, db, admin, centros, monkeypatch):
    original = cca.centros_dos_codigos
    lotes: list[int] = []

    async def _conta(session, skus):
        skus = list(skus)
        lotes.append(len(skus))
        return await original(session, skus)

    monkeypatch.setattr(cca, "centros_dos_codigos", _conta)
    monkeypatch.setattr(cca, "LOTE_CODIGOS", 2)
    skus = ["dg053.sp", "b030.18", "b030.24", "b777", "zz900.sp", "dg053.sp"]
    await _gravar(
        db,
        _pedido("310501"),
        *(
            _peca("310501", sku=s, created_at=DEZ + timedelta(minutes=i))
            for i, s in enumerate(skus)
        ),
    )
    itens = await _itens(client)
    assert lotes == [2, 2, 1]  # 5 códigos sem repetir
    assert [i["centro_custo"] for i in itens] == [
        "Celular",
        None,
        "Mala",
        "Mala",
        "Mala",
        "Celular",
    ]


async def test_mais_de_5000_codigos_em_lotes_de_5000(db, monkeypatch):
    lotes: list[int] = []

    async def _conta(_session, skus):
        skus = list(skus)
        lotes.append(len(skus))
        return dict.fromkeys(skus)

    monkeypatch.setattr(cca, "centros_dos_codigos", _conta)
    codigos = [f"x{n}.sp" for n in range(10_001)] + [" x1.sp ", "x2.sp", None, "  "]
    centros = await cca.centros_em_lotes(db, codigos)
    assert lotes == [5000, 5000, 1]
    assert len(centros) == 10_001 and "x1.sp" in centros


async def test_o_numero_do_pedido_nao_muda_com_a_cerca(client, db, make_user, auth_as, centros):
    """O pedido de 2 centros sai com o mesmo número e o mesmo bling_id (a tela agrupa por eles)."""
    await _cena_mala_e_celular(db)
    await _pessoa(db, make_user, auth_as, [centros["Celular"]])
    itens = await _itens(client)
    assert sorted({(i["pedido_bling"], i["bling_id"]) for i in itens}) == [
        ("310201", _bid("310201")),
        ("310202", _bid("310202")),
    ]
