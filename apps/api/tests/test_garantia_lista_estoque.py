"""A lista da aba Garantia do Atendimento com o produto do Estoque (M-897, Prévia 162 E).

GET /api/garantias/sac/formularios devolve, em cada caso com venda, o que o cadastro do Estoque ›
Produtos tem do APARELHO vendido: código, Descrição, Produto modelo, Cor, Condição e Custo (este
só para quem vê o Custo lá). O cadastro do ERP e o da Tabela de Preços são inventados; nenhuma
rede.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import select, text

import app.routers.garantias as rotas
from app.deps.team_scope import TeamScope
from app.models import (
    CentroCusto,
    Garantia,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    ProdutoRegraCondicao,
    UserRole,
)
from app.models.garantia import GarantiaSac
from app.models.produto_cadastro import CHAVE_CONDICAO, CHAVE_COR, CHAVE_MODELO, CHAVE_TAG_ENVIO
from app.services import custo_do_estoque, estoque_movimentacao
from app.services import garantia as svc
from app.services.pricing import linhas_do_cadastro_leitura as leitura
from tests.test_garantia_auto import COMPRA, CPF, HOJE
from tests.test_garantia_sac import _formulario, _protocolo

# M-959: a Caixa do Atendimento pelo grupo.
CAIXA = {"atendimento_caixa": {"view": True}}

ROTA = "/api/garantias/sac/formularios"
CAMPOS = (
    "estoque_codigo",
    "estoque_descricao",
    "estoque_produto_modelo",
    "estoque_cor",
    "estoque_condicao",
    "estoque_custo",
)
VAZIO = dict.fromkeys(CAMPOS)
DG089 = {
    "estoque_codigo": "dg089",
    "estoque_descricao": "Celular Inventado A99 8.256 - Verde",
    "estoque_produto_modelo": "A99 Inventado",
    "estoque_cor": "Verde",
    "estoque_condicao": "Novo, Vitrine",
    "estoque_custo": 712.5,
}


@pytest.fixture(autouse=True)
def _hoje(monkeypatch):
    monkeypatch.setattr(svc, "hoje", lambda: HOJE)


def _do_estoque(item: dict) -> dict:
    return {c: item[c] for c in CAMPOS}


def _erp(*linhas: tuple[str, str, str, str | None]) -> list[leitura.ProdutoErp]:
    """O cadastro do ERP como o CSV chega: (código, nome, tipo, custo)."""
    return [
        leitura.ProdutoErp(
            sku=sku,
            nome=nome,
            tipo=tipo,
            situacao="active",
            custo=Decimal(custo) if custo is not None else None,
        )
        for sku, nome, tipo, custo in linhas
    ]


APARELHO = ("dg089", "Celular Inventado A99 8.256 - Verde", "simple", "712.50")
KIT = ("dg089+a001", "Celular Inventado A99 8.256 - Verde + Fone", "kit", "730.00")
MALA = ("a009.kit10", "Mala Inventada Kit 10", "simple", "95")


@pytest.fixture
def erp(monkeypatch):
    """O cadastro do Estoque que o ERP manda (`produtos`) e as perguntas feitas a ele: os códigos
    de cada chamada de nomes, custos e cadastros."""
    c = SimpleNamespace(produtos=_erp(APARELHO, KIT, MALA), nomes=[], custos=[], cadastros=[])

    async def _ler():
        return c.produtos

    monkeypatch.setattr(custo_do_estoque, "_ler_cadastro", _ler)
    custo_do_estoque.limpar_cache()

    def espia(mod, nome, onde):
        real = getattr(mod, nome)

        async def f(session, skus):
            onde.append(sorted(skus))
            return await real(session, skus)

        monkeypatch.setattr(mod, nome, f)

    espia(custo_do_estoque, "nomes_dos_codigos", c.nomes)
    espia(custo_do_estoque, "custos_dos_codigos", c.custos)
    espia(estoque_movimentacao, "cadastros_dos_codigos", c.cadastros)
    return c


@pytest.fixture
async def cadastros(db) -> None:
    """As tags de envio e, no cadastro, o dg089 com Cor, Produto modelo e duas Condições; o kit
    dele só com outra Cor."""
    tipos = {
        c: ProdutoCadastroTipo(nome=n, chave=c)
        for c, n in (
            (CHAVE_TAG_ENVIO, "Tag de envio"),
            (CHAVE_COR, "Cor"),
            (CHAVE_CONDICAO, "Condição"),
            (CHAVE_MODELO, "Produto modelo"),
        )
    }
    centro = CentroCusto(nome="Celular M897")
    db.add_all([*tipos.values(), centro])
    await db.flush()

    def cad(chave, nome, **kw):
        c = ProdutoCadastro(tipo_id=tipos[chave].id, nome=nome, **kw)
        db.add(c)
        return c

    for tag in (".ci", ".sp", ".cd"):
        cad(CHAVE_TAG_ENVIO, tag)
    verde, preto = cad(CHAVE_COR, "Verde"), cad(CHAVE_COR, "Preto")
    vitrine, novo = cad(CHAVE_CONDICAO, "Vitrine"), cad(CHAVE_CONDICAO, "Novo")
    modelo = cad(CHAVE_MODELO, "A99 Inventado", centro_custo_id=centro.id)
    await db.flush()
    db.add(ProdutoRegra(sku_base="dg089", cor_id=verde.id, produto_modelo_id=modelo.id))
    db.add(ProdutoRegra(sku_base="dg089+a001", cor_id=preto.id))
    db.add_all(ProdutoRegraCondicao(sku_base="dg089", condicao_id=c.id) for c in (vitrine, novo))
    await db.commit()


async def _caso(db, n: int, itens: list[dict] | None, *, loja: str | None = "L1") -> GarantiaSac:
    """Um caso do SAC já lido pelo robô: com a venda de `itens`, ou sem venda (None)."""
    protocolo = f"US-26-{n:04d}"
    cid = await _protocolo(db, _formulario(protocolo=protocolo), numero=protocolo)
    g = None
    if itens is not None:
        g = Garantia(
            pedido_bling=f"39{n:04d}",
            loja=loja,
            nf_numero=str(5000 + n),
            cliente_nome="Cliente Inventado",
            cpf=CPF,
            itens=itens,
            origem="robo",
        )
        db.add(g)
        await db.flush()
    caso = GarantiaSac(
        conversa_id=cid,
        protocolo=protocolo,
        recebido_em=COMPRA + timedelta(days=n),
        campos={"nome": "Cliente Inventado", "modelo": "A99"},
        garantia_id=g.id if g else None,
        vinculo="pedido" if g else None,
    )
    db.add(caso)
    await db.commit()
    return caso


def _item(sku: str | None, descricao: str = "O nome que veio no pedido") -> dict:
    return {"sku": sku, "descricao": descricao, "quantidade": 1, "uranyx": True}


async def _lista(client) -> dict[str, dict]:
    r = await client.get(ROTA)
    assert r.status_code == 200, r.text
    return {i["protocolo"]: i for i in r.json()["itens"]}


def _escopo(monkeypatch, **kw) -> None:
    """As lojas que a pessoa vê no Atendimento."""

    async def _dela(_s, _u):
        return TeamScope(**kw)

    monkeypatch.setattr(rotas, "escopo_do_atendimento", _dela)


@pytest.fixture
async def admin(make_user, auth_as):
    u = await make_user(role=UserRole.ADMIN)
    auth_as(u)
    return u


# ── O que sai ────────────────────────────────────────────────────────────────


async def test_sai_o_cadastro_do_aparelho(client, db, admin, erp, cadastros, monkeypatch):
    """dg089.ci+a001.ci com a peça e o kit no Estoque: vale o dg089, com a Descrição, o Produto
    modelo, a Cor, a Condição e o Custo dele. O `produto_modelo` de antes segue o do certificado,
    e o `custo` segue o do conserto."""

    async def _modelo_do_certificado(_s, garantias):
        return {g.id: ("Nome da tela Vendas", "USM003", "Celular") for g in garantias}

    monkeypatch.setattr(rotas, "_produtos_das_vendas", _modelo_do_certificado)
    caso = await _caso(db, 1, [_item("a001.ci"), _item("dg089.ci+a001.ci")])
    caso.custo = Decimal("40.00")
    await db.commit()
    a = (await _lista(client))["US-26-0001"]
    assert _do_estoque(a) == DG089
    assert (a["produto_descricao"], a["produto_modelo"], a["centro_custo"], a["custo"]) == (
        "Nome da tela Vendas",
        "USM003",
        "Celular",
        40.0,
    )


async def test_peca_fora_do_estoque_cai_no_kit(client, db, admin, erp, cadastros):
    erp.produtos = _erp(KIT, MALA)
    await _caso(db, 1, [_item("DG089.CI+A001.CI")])
    a = (await _lista(client))["US-26-0001"]
    assert _do_estoque(a) == {
        **VAZIO,
        "estoque_codigo": "dg089+a001",
        "estoque_descricao": KIT[1],
        "estoque_cor": "Preto",
        "estoque_custo": 730.0,
    }


async def test_codigo_sem_mais_perde_so_a_tag(client, db, admin, erp, cadastros):
    """a009.kit10.cd → a009.kit10, ele mesmo. Sem Cor, Produto modelo e Condição no cadastro:
    None."""
    await _caso(db, 1, [_item("a009.kit10.cd")])
    a = (await _lista(client))["US-26-0001"]
    assert _do_estoque(a) == {
        **VAZIO,
        "estoque_codigo": "a009.kit10",
        "estoque_descricao": "Mala Inventada Kit 10",
        "estoque_custo": 95.0,
    }


async def test_sem_produto_modelo_nunca_vem_o_do_certificado(
    client, db, admin, erp, cadastros, monkeypatch
):
    async def _modelo_do_certificado(_s, garantias):
        return {g.id: ("Nome da tela Vendas", "USM003", "Celular") for g in garantias}

    monkeypatch.setattr(rotas, "_produtos_das_vendas", _modelo_do_certificado)
    await db.execute(
        text("UPDATE produto_regras SET produto_modelo_id = NULL WHERE sku_base = 'dg089'")
    )
    await db.commit()
    await _caso(db, 1, [_item("dg089.ci")])
    a = (await _lista(client))["US-26-0001"]
    assert (a["estoque_produto_modelo"], a["produto_modelo"]) == (None, "USM003")
    assert a["estoque_cor"] == "Verde"


async def test_o_que_o_estoque_nao_tem_fica_so_com_o_numero(client, db, admin, erp, cadastros):
    """Nem a peça nem o kit no Estoque: o número da peça, o resto None (mesmo com cadastro)."""
    erp.produtos = _erp(MALA)
    await _caso(db, 1, [_item("dg089.ci+a001.ci")])
    a = (await _lista(client))["US-26-0001"]
    assert _do_estoque(a) == {**VAZIO, "estoque_codigo": "dg089"}


async def test_sem_venda_ou_sem_codigo_tudo_vazio(client, db, admin, erp, cadastros):
    await _caso(db, 1, None)
    await _caso(db, 2, [_item(None)])
    await _caso(db, 3, [_item("  ")])
    await _caso(db, 4, [])
    linhas = await _lista(client)
    assert len(linhas) == 4
    assert all(_do_estoque(a) == VAZIO for a in linhas.values())
    assert linhas["US-26-0002"]["produto_descricao"] == "O nome que veio no pedido"
    # Nada para procurar: o Estoque não é lido.
    assert (erp.nomes, erp.custos, erp.cadastros) == ([], [], [])


# ── O custo ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("papel", "permissoes", "tags", "custo"),
    [
        (UserRole.USER, {}, [], None),
        (UserRole.USER, {}, ["ci"], None),
        (UserRole.USER, {"estoque_produtos": {"view": True}}, [], None),
        (UserRole.USER, {"estoque_produtos": {"view": False, "edit": True}}, ["ci"], None),
        (UserRole.USER, {"estoque_produtos": {"view": True}}, ["ci"], 712.5),
        (UserRole.ADMIN, {}, [], 712.5),
    ],
    ids=["so_atendimento", "so_a_tag", "ver_sem_tag", "editar_sem_ver", "ver_e_tag", "admin"],
)
async def test_custo_so_para_quem_ve_no_estoque(
    client, db, make_user, auth_as, erp, cadastros, monkeypatch, papel, permissoes, tags, custo
):
    _escopo(monkeypatch, unrestricted=True)
    pessoa = await make_user(
        role=papel, permissions={"atendimento": {"view": True}, **CAIXA, **permissoes}
    )
    pessoa.stock_tags = tags
    await db.commit()
    auth_as(pessoa)
    await _caso(db, 1, [_item("dg089.ci+a001.ci")])
    a = (await _lista(client))["US-26-0001"]
    assert _do_estoque(a) == {**DG089, "estoque_custo": custo}
    # Quem não vê: o custo nem é procurado.
    assert erp.custos == ([["dg089"]] if custo is not None else [])


async def test_sem_ve_custo_a_funcao_nao_traz_o_custo(db, erp, cadastros):
    """O laudo e o PDF chamam com ve_custo=False: o custo não sai. A chave é a garantia, e toda
    venda pedida volta, com todos os campos."""
    com = await _caso(db, 1, [_item("dg089.ci")])
    sem = await _caso(db, 2, [])
    vendas = (await db.execute(select(Garantia).order_by(Garantia.id))).scalars().all()
    saida = await rotas._estoque_das_vendas(db, (g for g in vendas), ve_custo=False)
    assert saida == {
        com.garantia_id: {**DG089, "estoque_custo": None},
        sem.garantia_id: VAZIO,
    }
    assert erp.custos == []
    assert await rotas._estoque_das_vendas(db, [], ve_custo=True) == {}


# ── Uma leitura só ───────────────────────────────────────────────────────────


async def test_le_o_estoque_uma_vez_para_todos(client, db, admin, erp, cadastros):
    await _caso(db, 1, [_item("dg089.ci+a001.ci")])
    await _caso(db, 2, [_item("dg089.sp")])
    await _caso(db, 3, [_item("a009.kit10.cd")])
    await _caso(db, 4, None)
    linhas = await _lista(client)
    assert [linhas[f"US-26-000{n}"]["estoque_codigo"] for n in (1, 2, 3, 4)] == [
        "dg089",
        "dg089",
        "a009.kit10",
        None,
    ]
    assert erp.nomes == [["a009.kit10", "dg089", "dg089+a001"]]
    assert erp.custos == erp.cadastros == [["a009.kit10", "dg089"]]


async def test_sem_caso_visivel_com_venda_nao_le_o_estoque(
    client, db, make_user, auth_as, erp, cadastros, monkeypatch
):
    """Quem não tem a loja da venda não vê o caso, e o Estoque não é lido; a venda da loja dela
    aparece, e só o código dela é procurado."""
    _escopo(monkeypatch, unrestricted=False, bling_store_ids={"L2"})
    await _caso(db, 1, [_item("dg089.ci")], loja="L1")
    await _caso(db, 3, None)
    auth_as(await make_user(permissions={"atendimento": {"view": True}, **CAIXA}))
    assert await _lista(client) == {}
    assert (erp.nomes, erp.custos, erp.cadastros) == ([], [], [])
    await _caso(db, 2, [_item("a009.kit10.cd")], loja="L2")
    assert set(await _lista(client)) == {"US-26-0002"}
    assert erp.nomes == [["a009.kit10"]]


# ── Estoque fora ou com erro: a lista abre ───────────────────────────────────


async def test_estoque_fora(client, db, admin, erp, cadastros):
    erp.produtos = None  # o ERP não respondeu
    await _caso(db, 1, [_item("dg089.ci+a001.ci")])
    a = (await _lista(client))["US-26-0001"]
    assert _do_estoque(a) == {**VAZIO, "estoque_codigo": "dg089"}
    assert (a["nota_fiscal"], a["reconhecida"]) == ("5001", True)


async def _sql_com_erro(session, *_a, **_k):
    """Um erro do BANCO: sem savepoint, a transação da lista fica perdida."""
    await session.execute(text("SELECT 1 FROM tabela_que_nao_existe_897"))


async def test_erro_no_cadastro_so_esvazia_os_campos_dele(
    client, db, admin, erp, cadastros, monkeypatch
):
    monkeypatch.setattr(estoque_movimentacao, "_cadastros", _sql_com_erro)
    await _caso(db, 1, [_item("dg089.ci+a001.ci")])
    await _caso(db, 2, None)
    linhas = await _lista(client)
    assert len(linhas) == 2
    a = linhas["US-26-0001"]
    assert _do_estoque(a) == {
        **DG089,
        "estoque_produto_modelo": None,
        "estoque_cor": None,
        "estoque_condicao": None,
    }
    # O resto da linha, lido depois do erro (os anexos da conversa, por exemplo), está certo.
    assert (a["nota_fiscal"], a["nome"], a["reconhecida"]) == ("5001", "Cliente Inventado", True)
    assert a["fotos"] == [] and a["video"] is None


@pytest.mark.parametrize("onde", ["tags", "nomes", "custos"])
async def test_erro_no_estoque_esvazia_tudo_e_a_lista_abre(
    client, db, admin, erp, cadastros, monkeypatch, onde
):
    """O erro do banco na leitura das tags, dos nomes ou dos custos: campos None, 200."""
    from app.services import produto_regras

    alvo = {
        "tags": (produto_regras, "tags_de_envio"),
        "nomes": (custo_do_estoque, "nomes_dos_codigos"),
        "custos": (custo_do_estoque, "custos_dos_codigos"),
    }[onde]
    monkeypatch.setattr(*alvo, _sql_com_erro)
    await _caso(db, 1, [_item("dg089.ci+a001.ci")])
    a = (await _lista(client))["US-26-0001"]
    assert _do_estoque(a) == VAZIO
    assert (a["nota_fiscal"], a["nome"]) == ("5001", "Cliente Inventado")


@pytest.mark.parametrize(
    ("qual", "esperado"),
    [
        ("nomes_dos_codigos", {**VAZIO, "estoque_codigo": "dg089"}),
        ("custos_dos_codigos", {**DG089, "estoque_custo": None}),
    ],
)
async def test_erro_guardado_la_dentro_nao_perde_a_transacao(
    client, db, admin, erp, cadastros, monkeypatch, qual, esperado
):
    """As duas leituras do Estoque guardam o erro do banco para si e devolvem {}: a transação
    fica perdida sem ninguém avisar, e a lista tem de seguir com o que já se sabe."""

    async def _guarda(session, _skus):
        try:
            await _sql_com_erro(session)
        except Exception:  # noqa: BLE001 — como a função de verdade faz
            return {}

    monkeypatch.setattr(custo_do_estoque, qual, _guarda)
    await _caso(db, 1, [_item("dg089.ci+a001.ci")])
    a = (await _lista(client))["US-26-0001"]
    assert _do_estoque(a) == esperado
    assert (a["nota_fiscal"], a["nome"]) == ("5001", "Cliente Inventado")


async def test_o_aviso_do_erro_nao_leva_valores(client, db, admin, erp, cadastros, monkeypatch):
    avisos = []
    monkeypatch.setattr(rotas.logger, "warning", lambda *a, **k: avisos.append((a, k)))

    async def _com_valores(*_a, **_k):
        raise RuntimeError("custo 712.50 do dg089")

    monkeypatch.setattr(estoque_movimentacao, "_cadastros", _com_valores)
    await _caso(db, 1, [_item("dg089.ci")])
    await _lista(client)
    assert avisos == [(("garantia.estoque_cadastro_falhou",), {"erro": "RuntimeError"})]


# ── cadastros_dos_codigos ────────────────────────────────────────────────────


async def test_cadastros_dos_codigos_so_le_os_textos(db, cadastros, monkeypatch):
    """Cor, Produto modelo e Condições, sem ler a China nem os centros; _cadastros, para quem já
    chamava, continua trazendo os dois."""
    lidas = []

    async def _china(*_a, **_k):
        lidas.append("china")
        return SimpleNamespace(do_produto=lambda _sku: SimpleNamespace(out=lambda: {"c": 1}))

    async def _centros(_s, skus):
        lidas.append("centros")
        return dict.fromkeys(skus, "Celular")

    monkeypatch.setattr(estoque_movimentacao.pmm, "carregar_china", _china)
    monkeypatch.setattr(estoque_movimentacao, "_centros", _centros)
    achados = await estoque_movimentacao.cadastros_dos_codigos(
        db, iter(["dg089.ci", "dg089.ci", "z0897", "", None])
    )
    assert lidas == [] and set(achados) == {"dg089.ci", "z0897"}
    c = achados["dg089.ci"]
    assert (c.cor, c.produto_modelo, c.condicoes) == ("Verde", "A99 Inventado", ["Novo", "Vitrine"])
    assert (c.china, c.centro) == (None, None)
    z = achados["z0897"]
    assert (z.cor, z.produto_modelo, z.condicoes) == (None, None, [])
    assert await estoque_movimentacao.cadastros_dos_codigos(db, []) == {}
    inteiro, tags = await estoque_movimentacao._cadastros(db, ["dg089.ci"])
    assert lidas == ["china", "centros"] and ".ci" in tags
    assert (inteiro["dg089.ci"].china, inteiro["dg089.ci"].centro) == ({"c": 1}, "Celular")
    assert inteiro["dg089.ci"].cor == "Verde"
