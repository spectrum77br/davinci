"""M-310 (02/12/2026): o salvado com .cd ou .us no fim (z….cd, z….us, zABS-NN.cd, zPP-NN.cd).

O que estes testes seguram:

- DEPARTAMENTO (services/departamento.py), no Python e no SQL lado a lado: o Centro de custo
  GRAVADO no produto (pela chave do cadastro) manda; outro centro ("Usado") passa; depois a
  categoria do produto (nunca a Categoria de venda); depois a regra de sempre, com a exceção
  zABS/zPP valendo também com .cd. Os outros códigos (z….mala, z….eletro, z sem tag, b….cd)
  ficam como antes, mesmo com centro gravado. A leitura do centro é UMA consulta para a
  requisição inteira; com erro, vai para a categoria sem quebrar quem chamou.
- TAG do Controle de Estoque (services/sku_tags.py, que NÃO muda): o fim vence — z….cd,
  zABS-07.cd e zPP-05.cd são "cd" (nunca "mala"); z….us é "us"; os 12 da lista sem tag, "mala".
- ATENDIMENTO (só o painel): o .cd salvado mostra "Centro de Distribuição (salvado)"; Salvado
  = a Condição gravada; sem Condição (ou sem conseguir ler), o código .cd.
"""

from __future__ import annotations

import pytest
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as _db
from app.models import (
    CentroCusto,
    Product,
    ProductCategory,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    ProdutoRegraCondicao,
    Segment,
    UserRole,
)
from app.models.produto_cadastro import CHAVE_CONDICAO, CHAVE_TAG_ENVIO
from app.services import departamento as dep_svc
from app.services.atendimento import painel
from app.services.produto_regras import sku_base
from app.services.sku_tags import classify_sku_tag, sql_clause_for_tag

TAGS = (".cd", ".ci", ".pi", ".ra", ".sa", ".sp")


async def _departamentos_pelo_sql(db: AsyncSession, idx) -> dict[str, str]:
    linhas = await db.execute(select(Product.sku, dep_svc.expressao_departamento(idx)))
    return dict(linhas.all())


async def _base(db: AsyncSession) -> dict:
    """A lista de tags de envio, os centros (Celular, Eletro, Mala e um "Usado") e as raízes de
    Segmentos com uma folha cada (o conftest não roda o seed)."""
    tipo = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    db.add(tipo)
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tipo.id, nome=t) for t in TAGS)
    centros = {n: CentroCusto(nome=n) for n in ("Celular", "Eletro", "Mala", "Usado")}
    db.add_all(centros.values())
    folhas: dict[str, Segment] = {}
    for slug, nome in (("celular", "Celular"), ("mala", "Mala"), ("eletro", "Eletro")):
        raiz = Segment(name=nome, slug=slug)
        db.add(raiz)
        await db.flush()
        folha = Segment(name=f"{nome} folha", slug=f"{slug}-folha", parent_id=raiz.id)
        db.add(folha)
        await db.flush()
        folhas[slug] = folha
    await db.flush()
    return {"centros": centros, "folhas": folhas}


# (sku, products.categoria_nome, product_categories.name, centro gravado, segmento, esperado)
CASOS: list[tuple[str, str | None, str | None, str | None, str | None, str]] = [
    # Cada centro gravado.
    ("z2801.cd", None, None, "Mala", None, "mala"),
    ("z2802.cd", None, None, "Eletro", None, "eletro"),
    ("z2803.us", None, None, "Celular", None, "celular"),  # .us fica na chave (não é tag)
    # Outro centro ("Usado") passa: vale a categoria.
    ("z2804.cd", "Mala Usada", None, "Usado", None, "mala"),
    # Só a categoria (a do cadastro).
    ("z2805.cd", None, "Eletro", None, None, "eletro"),
    # Centro e categoria diferentes: o centro vence.
    ("z2806.cd", "Celular", "Eletro", "Mala", None, "mala"),
    # Categoria "Usado" não diz nada: passa para a do cadastro.
    ("z2807.cd", "Usado", "Mala", None, None, "mala"),
    # Nada decide.
    ("z2808.cd", None, None, None, None, "sem"),
    # Sem centro nem categoria: a regra de sempre (o segmento).
    ("z2812.cd", None, None, None, "eletro", "eletro"),
    # No salvado com tag, a categoria do produto vem antes da Categoria de venda.
    ("z2813.cd", "Mala", None, None, "celular", "mala"),
    # O centro gravado vence até o segmento.
    ("z2814.us", None, None, "Celular", "mala", "celular"),
    # Os lotes zABS/zPP: a exceção vale com .cd; fora da lista, como o código sem .cd.
    ("zABS-07.cd", None, None, None, None, "mala"),
    ("zPP-05.cd", None, None, None, None, "mala"),
    ("zABS-08.cd", None, None, None, None, "sem"),
    ("zABS-08", None, None, None, None, "sem"),
    ("zABS-01.cd", None, None, "Eletro", None, "eletro"),  # o centro gravado vence a exceção
    # Maiúscula.
    ("Z2809.CD", None, None, "Eletro", None, "eletro"),
    ("ZPP-04.CD", None, None, None, None, "mala"),
    # Como hoje (o centro gravado NÃO entra): z….mala, z….eletro, zABS-07, z2825, b….cd.
    ("z2810.mala", None, None, "Eletro", None, "mala"),
    ("z2811.eletro", None, None, "Mala", None, "eletro"),
    ("zABS-07", None, None, None, None, "mala"),
    # zPP-03 e zPP-03.cd dividem a chave (zpp-03): o centro só vale para o .cd.
    ("zPP-03", None, None, "Eletro", None, "mala"),
    ("z2825", None, None, "Mala", None, "sem"),
    ("z2826", None, "Eletro", None, "mala", "mala"),  # segmento antes da categoria, como sempre
    ("b001.24.cd", None, None, "Eletro", None, "mala"),
    ("zABS-02.us", None, None, "Eletro", None, "sem"),  # zABS com .us não é salvado com tag
]


async def _cenario(db: AsyncSession, user) -> dict:
    base = await _base(db)
    categorias: dict[str, int] = {}
    for nome in sorted({c[2] for c in CASOS if c[2]}):
        categorias[nome] = 93100 + len(categorias)
        db.add(ProductCategory(bling_category_id=categorias[nome], name=nome))
    await db.flush()
    for i, (sku, cat_nome, cadastro, centro, segmento, _) in enumerate(CASOS):
        db.add(
            Product(
                user_id=user.id,
                sku=sku,
                name=f"Produto {i}",
                stock=0,
                min_stock=0,
                categoria_nome=cat_nome,
                category=str(categorias[cadastro]) if cadastro else None,
                segment_id=base["folhas"][segmento].id if segmento else None,
            )
        )
        if centro:
            db.add(
                ProdutoRegra(
                    sku_base=sku_base(sku, TAGS), centro_custo_id=base["centros"][centro].id
                )
            )
    await db.commit()
    return base


def test_salvado_com_tag_e_centro():
    assert dep_svc.salvado_com_tag("z2817.cd")
    assert dep_svc.salvado_com_tag(" Z2825.US ")
    assert dep_svc.salvado_com_tag("zABS-07.cd")
    assert dep_svc.salvado_com_tag("zpp-05.CD")
    nao = ("z2817.mala", "z2817", "zABS-07", "zABS-07.us", "b001.24.cd", "z2817.cd+a001")
    for sku in (*nao, "z2817.sp", "zr010.us", "", None):
        assert not dep_svc.salvado_com_tag(sku), sku
    assert dep_svc.departamento_do_centro(" MALA ") == "mala"
    assert dep_svc.departamento_do_centro("Elétro") == "eletro"
    assert dep_svc.departamento_do_centro("Usado") is None
    assert dep_svc.departamento_do_centro(None) is None
    # A chave do cadastro → os códigos: z2817 vale para z2817.cd; z2825.us é a própria chave.
    linhas = [
        ("z2817", "Mala"),
        ("z2825.us", "Celular"),
        ("zabs-07", "Eletro"),
        ("z0001", "Usado"),
        ("z2810.mala", "Eletro"),
    ]
    assert dep_svc.centros_por_codigo(linhas, list(TAGS)) == {
        "z2817.cd": "mala",
        "z2825.us": "celular",
        "zabs-07.cd": "eletro",
    }


@pytest.mark.asyncio
async def test_departamento_sql_igual_ao_python(db, make_user):
    """Cada caso no CASE do SQL (lista, filtro, contagem) e na função em Python dá o esperado."""
    user = await make_user()
    base = await _cenario(db, user)
    idx = await dep_svc.indice_departamentos(db)
    assert idx.centros["z2801.cd"] == "mala"
    assert idx.centros["z2803.us"] == "celular"
    assert "z2804.cd" not in idx.centros  # "Usado" não diz departamento

    pelo_sql = await _departamentos_pelo_sql(db, idx)
    assert len(pelo_sql) == len(CASOS)
    for sku, cat_nome, cadastro, _, segmento, esperado in CASOS:
        segment_id = base["folhas"][segmento].id if segmento else None
        pelo_python = dep_svc.departamento_do_produto(segment_id, idx, sku, cat_nome, cadastro)
        assert (sku, pelo_sql[sku], pelo_python) == (sku, esperado, esperado)


@pytest.mark.asyncio
async def test_centro_lido_uma_vez_para_a_lista(db, make_user):
    """A lista inteira: uma leitura de produto_regras (no índice) e o SELECT dos produtos sozinho,
    sem uma consulta por linha."""
    user = await make_user()
    await _cenario(db, user)
    consultas: list[str] = []

    def _antes(_conn, _cursor, sql, *_a, **_kw) -> None:
        consultas.append(sql)

    motor = _db.engine.sync_engine
    event.listen(motor, "before_cursor_execute", _antes)
    try:
        idx = await dep_svc.indice_departamentos(db)
        antes = len(consultas)
        linhas = (
            await db.execute(
                select(Product.sku).where(dep_svc.condicao_produto("mala", idx))
            )
        ).scalars().all()
        depois = consultas[antes:]
    finally:
        event.remove(motor, "before_cursor_execute", _antes)
    assert len(depois) == 1
    assert sum("produto_regras" in q for q in consultas) == 1
    assert {"z2801.cd", "zABS-07.cd", "zPP-05.cd", "ZPP-04.CD", "z2806.cd"} <= set(linhas)
    assert "z2802.cd" not in linhas


@pytest.mark.asyncio
async def test_erro_ao_ler_o_centro_vai_para_a_categoria(db, make_user, monkeypatch):
    """Sem conseguir ler o centro gravado: a categoria decide e a sessão continua servindo."""
    user = await make_user()
    await _cenario(db, user)

    async def _quebra(_session):
        raise RuntimeError("sem banco")

    monkeypatch.setattr(dep_svc, "tags_de_envio", _quebra)
    idx = await dep_svc.indice_departamentos(db)
    assert idx.centros == {}
    pelo_sql = await _departamentos_pelo_sql(db, idx)
    assert pelo_sql["z2806.cd"] == "celular"  # sem o centro (Mala), a categoria
    assert pelo_sql["z2801.cd"] == "sem"
    assert pelo_sql["zABS-07.cd"] == "mala"
    assert dep_svc.departamento_do_produto(None, idx, "z2806.cd", "Celular", "Eletro") == "celular"
    # Um dict comum (sem `centros`) também serve.
    assert dep_svc.departamento_do_produto(None, {}, "z2805.cd", None, "Eletro") == "eletro"


def test_item_vendido_do_salvado_com_tag():
    """Faturamento por departamento: o item vendido segue a mesma regra."""
    idx = dep_svc.Indice({}, {"z2817.cd": "mala"})
    sem_nada = dep_svc.ProdutoDoItem(None)
    assert dep_svc.departamento_do_item("Z2817.CD", "Celular", idx, sem_nada) == "mala"
    assert dep_svc.departamento_do_item("z2818.cd", "Eletro", idx, sem_nada) == "eletro"
    assert dep_svc.departamento_do_item("zabs-07.cd", None, idx, None) == "mala"
    assert dep_svc.departamento_do_item("z2818.cd", None, idx, None) == "sem"
    # Como hoje: z….mala e b….cd.
    assert dep_svc.departamento_do_item("z2817.mala", "Eletro", idx, None) == "eletro"
    assert dep_svc.departamento_do_item("z2817.mala", None, idx, None) == "mala"
    assert dep_svc.departamento_do_item("b001.24.cd", None, idx, None) == "mala"


@pytest.mark.asyncio
async def test_lista_filtro_e_contagem_de_produtos(client, auth_as, db, make_user):
    admin = await make_user(role=UserRole.ADMIN)
    await _cenario(db, admin)
    auth_as(admin)

    async def skus(dep: str) -> set[str]:
        r = await client.get(f"/api/products?departamento={dep}&page_size=200")
        assert r.status_code == 200, r.text
        return {i["sku"] for i in r.json()["items"]}

    esperado: dict[str, set[str]] = {}
    for sku, *_, dep in CASOS:
        esperado.setdefault(dep, set()).add(sku)
    for dep in ("celular", "mala", "eletro", "sem"):
        assert await skus(dep) == esperado.get(dep, set()), dep
    r = await client.get("/api/products/departamentos")
    assert r.status_code == 200, r.text
    assert r.json()["produtos"] == {d: len(esperado.get(d, set())) for d in dep_svc.DEPARTAMENTOS}


# ── Tag do Controle de Estoque (sku_tags.py não muda: o fim vence) ───────────


@pytest.mark.parametrize(
    "sku,tag",
    [
        ("z2817.cd", "cd"),
        ("Z2817.CD", "cd"),
        ("zABS-07.cd", "cd"),
        ("zPP-05.cd", "cd"),
        ("z2825.us", "us"),
        ("z2827.us", "us"),
        *[(f"zABS-0{n}", "mala") for n in range(1, 8)],
        *[(f"zPP-0{n}", "mala") for n in range(1, 6)],
    ],
)
def test_tag_do_controle_de_estoque(sku, tag):
    assert classify_sku_tag(sku) == tag


@pytest.mark.asyncio
async def test_tag_no_sql_do_controle_de_estoque(db, make_user):
    """O filtro do Controle de Estoque (o SQL) concorda: zABS-07.cd é do cd, nunca da mala."""
    user = await make_user()
    skus = ("z2817.cd", "zABS-07.cd", "zPP-05.cd", "z2825.us", "zABS-07", "zPP-05")
    for sku in skus:
        db.add(Product(user_id=user.id, sku=sku, name=sku, stock=0, min_stock=0))
    await db.commit()

    async def da_tag(tag: str) -> set[str]:
        q = select(Product.sku).where(
            Product.sku.in_(skus), sql_clause_for_tag(Product.sku, tag)
        )
        return set((await db.execute(q)).scalars().all())

    assert await da_tag("cd") == {"z2817.cd", "zABS-07.cd", "zPP-05.cd"}
    assert await da_tag("us") == {"z2825.us"}
    assert await da_tag("mala") == {"zABS-07", "zPP-05"}


# ── Atendimento: o rótulo do .cd do salvado (só o painel) ─────────────────────

HOJE_CD = "Centro de Distribuição (ainda não distribuído)"


async def _condicoes(db: AsyncSession) -> dict[str, ProdutoCadastro]:
    tipo_tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    tipo = ProdutoCadastroTipo(nome="Condição", chave=CHAVE_CONDICAO)
    db.add_all([tipo_tag, tipo])
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tipo_tag.id, nome=t) for t in TAGS)
    cond = {n: ProdutoCadastro(tipo_id=tipo.id, nome=n) for n in ("Avulso", "Novo", "Salvado")}
    db.add_all(cond.values())
    await db.flush()
    return cond


async def _rotulos(db, sku: str, **kw) -> dict[str, str | None]:
    s = await painel.saldo_do_item(db, sku, quantidade=1, **kw)
    return {x["lote"]: x["rotulo"] for x in s["lotes"]}


@pytest.mark.asyncio
async def test_atendimento_rotulo_do_cd_salvado(db, make_user):
    dono = await make_user()
    cond = await _condicoes(db)
    for sku in ("z2817.cd", "z2818.cd", "dg053.cd", "dg054.cd", "z2825.us", "zABS-07.cd"):
        db.add(Product(user_id=dono.id, sku=sku, name=f"Nome {sku}", stock=1, min_stock=0))
    db.add(ProdutoRegraCondicao(sku_base="z2818", condicao_id=cond["Avulso"].id))
    db.add(ProdutoRegraCondicao(sku_base="dg053", condicao_id=cond["Salvado"].id))
    await db.commit()

    # z….cd sem Condição: o código diz salvado.
    assert (await _rotulos(db, "z2817.cd", cd_salvado=True))["cd"] == painel.ROTULO_CD_SALVADO
    assert (await _rotulos(db, "zABS-07.cd", cd_salvado=True))["cd"] == painel.ROTULO_CD_SALVADO
    # z….cd com Condição Avulso: o texto de hoje.
    assert (await _rotulos(db, "z2818.cd", cd_salvado=True))["cd"] == HOJE_CD
    # .cd com Condição Salvado gravada.
    assert (await _rotulos(db, "dg053.cd", cd_salvado=True))["cd"] == painel.ROTULO_CD_SALVADO
    # .cd comum.
    assert (await _rotulos(db, "dg054.cd", cd_salvado=True))["cd"] == HOJE_CD
    # z….us: o lote us continua "usado".
    assert (await _rotulos(db, "z2825.us", cd_salvado=True)) == {"us": "usado"}
    # Fora do painel (o carrinho), nada muda.
    assert (await _rotulos(db, "z2817.cd"))["cd"] == HOJE_CD


@pytest.mark.asyncio
async def test_atendimento_condicao_ilegivel_vai_pelo_codigo(db, make_user, monkeypatch):
    from app.services import produto_condicao as pcond

    dono = await make_user()
    cond = await _condicoes(db)
    for sku in ("z2818.cd", "dg053.cd"):
        db.add(Product(user_id=dono.id, sku=sku, name=f"Nome {sku}", stock=1, min_stock=0))
    db.add(ProdutoRegraCondicao(sku_base="dg053", condicao_id=cond["Salvado"].id))
    await db.commit()

    async def _quebra(*_a, **_kw):
        raise RuntimeError("sem banco")

    monkeypatch.setattr(pcond, "carregar_leitor", _quebra)
    assert (await _rotulos(db, "z2818.cd", cd_salvado=True))["cd"] == painel.ROTULO_CD_SALVADO
    assert (await _rotulos(db, "dg053.cd", cd_salvado=True))["cd"] == HOJE_CD
