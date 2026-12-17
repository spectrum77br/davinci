"""M-982, correção (16/12/2026; achado da revisão da cerca): o código que chega como NÚMERO.

A busca do Alterar/Incluir da Pedidos (pedido_alteracoes.buscar_pelo_numero) devolve o NÚMERO do
produto, sem a tag de envio (b777, não b777.cd), e é ele que a tela grava no incluir-produto e no
trocar-produto; o Filtrar dos Anúncios com por_numero=1 também. O número não está em `products`:
antes, a categoria (M-203) não era achada, o produto sem linha na Vendas ficava sem centro e quem
tem cerca o perdia (sumia da busca e gravar dava 403 centro_nao_permitido).

Agora (services/centro_custo_acesso._categorias_pelo_numero): sem o código exato, vale a categoria
dos códigos com tag do mesmo número, na mesma ordem da regra (o escolhido e a linha da Vendas
continuam vencendo). Os códigos do número com centros diferentes: o número fica sem centro (só
quem não tem cerca o vê). O código com tag, a pessoa sem centro marcado (NULL) e o administrador:
como antes. Só dados de teste; nenhuma rede.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio

from app.main import app
from app.models import (
    Product,
    ProductCategory,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
)
from app.models.produto_cadastro import CHAVE_CATEGORIA
from app.routers import pedido_alteracoes as rotas_alteracoes
from app.services import centro_custo_acesso as cca
from app.services import estoque_anuncios, importacao_estoque
from app.services import pedido_alteracoes as alteracoes
from tests.test_centros_custo_usuario_m982 import (  # noqa: F401 (fixture `cena`)
    FORA,
    _ids,
    _pessoa,
    _respostas,
    cena,
)
from tests.test_estoque_movimentacao import variantes  # noqa: F401 (fixture)

pytestmark = pytest.mark.asyncio

ROTA = "/api/pedidos-venda/123"
CAB = {"Idempotency-Key": "chave-de-teste-numero-982"}


@pytest_asyncio.fixture
async def numeros(db, make_user, cena):  # noqa: F811
    """Os produtos (com a tag de envio) de cada número da busca:
    a001 — a001.pi e a001.sp de Acessórios (o centro gravado na categoria é Celular), sem linha;
    b777 — b777.cd de Mala e b777.sp sem categoria (não decide nem impede), sem linha;
    m100 — m100.cd de Mala e m100.pi de Acessórios (Celular): centros diferentes;
    e200 — o código exato existe, sem categoria (e200.cd é de Mala);
    x500 — só x500.cd de Mala, excluído;
    b778 — b778.cd de Mala, com Eletro escolhido no produto (o escolhido vence);
    b005 — b005.cd de Acessórios (Celular), mas a linha da Vendas é de Mala (a linha vence);
    c300 — c300.cd em dois donos: Acessórios (antigo) e Mala (o mais recente vale);
    a001+b777 — o kit a001.pi+b777.cd de Mala."""
    tipo = ProdutoCadastroTipo(nome="Categoria", chave=CHAVE_CATEGORIA)
    db.add(tipo)
    await db.flush()
    db.add_all(
        [
            ProdutoCadastro(
                tipo_id=tipo.id, nome="Acessórios", centro_custo_id=cena.centro["celular"].id
            ),
            ProductCategory(bling_category_id=601, name="Acessórios"),
            ProductCategory(bling_category_id=777, name="Mala"),
            ProdutoRegra(sku_base="b778", centro_custo_id=cena.centro["eletro"].id),
        ]
    )
    outro = await make_user()
    agora = datetime.now(UTC)

    def produto(sku, categoria, situacao="A", dono=None, quando=agora):
        return Product(
            user_id=(dono or cena.admin).id,
            sku=sku,
            name=f"Produto {sku}",
            category=categoria,
            situacao=situacao,
            updated_at=quando,
        )

    db.add_all(
        [
            produto("a001.pi", "601"),
            produto("a001.sp", "601"),
            produto("b777.cd", "777"),
            produto("b777.sp", None),
            produto("m100.cd", "777"),
            produto("m100.pi", "601"),
            produto("e200", None),
            produto("e200.cd", "777"),
            produto("x500.cd", "777", situacao="E"),
            produto("b778.cd", "777"),
            produto("b005.cd", "601"),
            produto("c300.cd", "601", quando=agora - timedelta(days=3)),
            produto("c300.cd", "777", dono=outro),
            produto("a001.pi+b777.cd", "777"),
        ]
    )
    await db.commit()
    return cena


def _nomes(centros: dict) -> dict:
    return {c: (v.nome if v is not None else None) for c, v in centros.items()}


# ─────────────────────────────────────────────── a regra (services/centro_custo_acesso)


async def test_numero_acha_o_centro_pelos_codigos_com_tag(db, numeros, variantes):  # noqa: F811
    numeros_da_busca = ["a001", "b777", "m100", "e200", "x500", "b778", "b005", "c300",
                        "a001+b777", "B777 ", "b777.ci", "z999"]  # fmt: skip
    assert _nomes(await cca.centros_dos_codigos(db, numeros_da_busca)) == {
        "a001": "Celular",  # pela categoria dos códigos com tag (Acessórios → Celular)
        "b777": "Mala",  # o b777.sp sem categoria não impede
        "m100": None,  # Mala e Celular: nenhum (só quem não tem cerca vê)
        "e200": None,  # o código exato existe, sem categoria: como antes
        "x500": None,  # o único código com tag está excluído
        "b778": "Eletro",  # o escolhido no produto vence a categoria
        "b005": "Mala",  # a linha da Vendas vence a categoria
        "c300": "Mala",  # o mesmo código em dois donos: o mais recente
        "a001+b777": "Mala",  # o kit
        "B777": "Mala",  # sem espaços em volta, sem olhar maiúscula
        "b777.ci": "Mala",  # código com outra tag, que não existe: pelo número
        "z999": None,  # número sem produto nenhum
    }


async def test_codigo_com_tag_continua_igual(db, numeros, variantes):  # noqa: F811
    """O código que existe em `products` não muda: o mesmo centro da coluna Centro de custo do
    Produtos 2 (importacao_estoque.centros_de_custo), código a código."""
    codigos = ["a001.pi", "a001.sp", "b777.cd", "b777.sp", "m100.cd", "m100.pi", "e200",
               "e200.cd", "b778.cd", "b005.cd", "c300.cd", "a001.pi+b777.cd",
               "dg900.pi"]  # fmt: skip
    pela_funcao = _nomes(await cca.centros_dos_codigos(db, codigos))
    assert pela_funcao == await importacao_estoque.centros_de_custo(db, codigos)
    assert pela_funcao == {
        "a001.pi": "Celular",
        "a001.sp": "Celular",
        "b777.cd": "Mala",
        "b777.sp": None,  # sem categoria: só o administrador vê (como antes)
        "m100.cd": "Mala",
        "m100.pi": "Celular",
        "e200": None,
        "e200.cd": "Mala",
        "b778.cd": "Eletro",
        "b005.cd": "Mala",
        "c300.cd": "Mala",
        "a001.pi+b777.cd": "Mala",
        "dg900.pi": "Celular",
    }


async def test_permitidos_por_pessoa(db, make_user, numeros):
    busca = ["a001", "b777", "m100", "e200", "b778", "b005", "dg900", "a001+b777"]
    celular = await cca.da_pessoa(db, await _pessoa(db, make_user, _ids(numeros, "celular")))
    assert await cca.codigos_permitidos(db, celular, busca) == {"a001", "dg900"}
    mala = await cca.da_pessoa(db, await _pessoa(db, make_user, _ids(numeros, "mala")))
    assert await cca.codigos_permitidos(db, mala, busca) == {"b777", "b005", "a001+b777"}
    dois = await cca.da_pessoa(db, await _pessoa(db, make_user, _ids(numeros, "mala", "celular")))
    # O m100 (Mala e Celular) continua de fora até para quem tem os dois: o número não tem centro.
    assert await cca.codigos_permitidos(db, dois, busca) == {
        "a001", "b777", "b005", "dg900", "a001+b777"
    }  # fmt: skip
    # Sem cerca (NULL e administrador): todos, sem ler nada.
    assert await cca.da_pessoa(db, await _pessoa(db, make_user, None)) is None
    assert await cca.da_pessoa(db, numeros.admin) is None
    assert await cca.codigos_permitidos(db, None, busca) == set(busca)


async def test_muitos_numeros_de_uma_vez(db, make_user, numeros):
    """A busca inteira do Incluir (até milhares de números): sem o corte do LIKE, o mesmo
    resultado."""
    sobra = [f"n{i:04d}" for i in range(cca._PREFIXOS_MAX + 5)]
    centros = _nomes(await cca.centros_dos_codigos(db, ["a001", "b777", "m100", *sobra]))
    assert (centros["a001"], centros["b777"], centros["m100"]) == ("Celular", "Mala", None)
    assert {centros[s] for s in sobra} == {None}


# ─────────────────────────────────────────────── Pedidos: Alterar e Incluir produto


async def test_pedidos_numero_sem_tag_na_busca_e_na_gravacao(
    db, client, make_user, monkeypatch, numeros
):
    achados = [
        {"sku": "a001", "nome": "A Capinha", "disponivel": 4},
        {"sku": "b777", "nome": "B Mala", "disponivel": 2},
        {"sku": "dg900", "nome": "C Celular", "disponivel": 3},
        {"sku": "m100", "nome": "D Mista", "disponivel": 1},
    ]

    async def buscar(session, termo, *, quantidade=1, sem=(), maximo=alteracoes.BUSCA_MAXIMO):
        return {"itens": achados[:maximo], "total": len(achados)}

    chamados: list[str] = []

    async def servico(session, **k):
        chamados.append(k.get("sku") or k.get("sku_depois"))
        raise alteracoes.AlteracaoRecusada("teste")  # chegou ao serviço (nada gravado aqui)

    monkeypatch.setattr(alteracoes, "_incluir_pelo_bling", lambda: False)
    monkeypatch.setattr(alteracoes, "buscar_pelo_numero", buscar)
    monkeypatch.setattr(alteracoes, "incluir_produto", servico)
    monkeypatch.setattr(alteracoes, "trocar_produto", servico)

    def como(u):
        monkeypatch.setitem(app.dependency_overrides, rotas_alteracoes._quem_altera, lambda: u)

    async def busca():
        r = await client.get(f"{ROTA}/produtos-com-estoque", params={"q": "a"})
        assert r.status_code == 200, r.text
        return [i["sku"] for i in r.json()["itens"]], r.json()["total"]

    async def incluir(sku):
        return await client.post(f"{ROTA}/incluir-produto", json={"sku": sku}, headers=CAB)

    async def trocar(depois):
        return await client.post(
            f"{ROTA}/trocar-produto", json={"sku_antes": "dg900", "sku_depois": depois}, headers=CAB
        )

    # Só Celular: o a001 (pela categoria, sem linha na Vendas) aparece e passa.
    como(await _pessoa(db, make_user, _ids(numeros, "celular")))
    assert await busca() == (["a001", "dg900"], 2)
    r = await incluir("a001")
    assert r.status_code == 409 and chamados[-1] == "a001", r.text
    r = await trocar("a001")
    assert r.status_code == 409 and chamados[-1] == "a001", r.text
    # O número de outro centro e o dos dois centros: cortados e 403, nada chamado.
    antes = len(chamados)
    for sku in ("b777", "m100"):
        assert ((r := await incluir(sku)).status_code, r.json()) == (403, FORA), sku
        assert ((r := await trocar(sku)).status_code, r.json()) == (403, FORA), sku
    assert len(chamados) == antes
    # O código com tag continua igual.
    assert (await incluir("a001.pi")).status_code == 409
    assert ((r := await incluir("b777.cd")).status_code, r.json()) == (403, FORA)

    # Só Mala: o b777 (o b777.sp sem categoria não impede) aparece e passa.
    como(await _pessoa(db, make_user, _ids(numeros, "mala")))
    assert await busca() == (["b777"], 1)
    assert (await incluir("b777")).status_code == 409 and chamados[-1] == "b777"
    assert ((r := await incluir("a001")).status_code, r.json()) == (403, FORA)

    # Sem centro marcado (NULL) e administrador: a busca de sempre e tudo segue para o serviço.
    for u in (await _pessoa(db, make_user, None), numeros.admin):
        como(u)
        assert await busca() == (["a001", "b777", "dg900", "m100"], 4)
        for sku in ("a001", "b777", "m100", "z999"):
            assert (await incluir(sku)).status_code == 409 and chamados[-1] == sku


# ─────────────────────────────────────────────── Estoque › Anúncios (Filtrar por número)


async def test_anuncios_filtrar_por_numero(db, client, make_user, auth_as, monkeypatch, numeros):
    _respostas(
        monkeypatch,
        {
            estoque_anuncios.LEITURAS["codigos"]: {
                "itens": ["a001", "b777", "m100", "zz-anuncio"],
                "total": 4,
                "em_branco": 0,
            },
        },
    )
    auth_as(await _pessoa(db, make_user, _ids(numeros, "celular"), {"produtos": {"view": True}}))
    filtro = {"coluna": "produto", "por_numero": 1}
    r = await client.get("/api/estoque-anuncios/codigos", params=filtro)
    assert r.status_code == 200, r.text
    assert r.json()["itens"] == ["a001"]
    # Código do anúncio: sai o que é com certeza de outro centro (b777, de Mala); o m100 (dos dois)
    # e o desconhecido ficam, como antes.
    r = await client.get("/api/estoque-anuncios/codigos", params={"coluna": "anuncio"})
    assert r.json()["itens"] == ["a001", "m100", "zz-anuncio"]
    # Administrador: como veio.
    auth_as(numeros.admin)
    r = await client.get("/api/estoque-anuncios/codigos", params=filtro)
    assert r.json()["itens"] == ["a001", "b777", "m100", "zz-anuncio"]
