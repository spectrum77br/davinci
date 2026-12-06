"""DUIMP padrão do segmento (migration 0488, Eduardo 16/11/2026).

"quando um produto não tiver duimp, ir a mensagem ou duimp que colocarmos,
deixar por segmento" — usado, avulso e produto fora da tela Importação. Regras
(decisões do dono no mesmo dia):
  - a DUIMP da Importação vence (SKU exato e código-base — o usado b001.20us
    continua com a DUIMP do novo b001);
  - o SKU que sobra leva o texto do segmento (subsegmento vazio → raiz);
  - mesmo portão de hoje: só faturador com `observacao_duimp` (nota cheia).
"""

from __future__ import annotations

import csv
import io
import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import (
    BlingOrder,
    ImportProduct,
    NfFaturador,
    PricingProduct,
    Product,
    Segment,
    StoreInfo,
    User,
    UserRole,
    UserStatus,
)
from app.services import nf_emissao_gerar as g
from app.services import nf_ncm


@pytest.fixture(autouse=True)
def _duimp_com_a_importacao(monkeypatch: pytest.MonkeyPatch) -> None:
    """M-516 (06/12/2026): a "Só o produto" (NF_DUIMP_SO_PRODUTO) passou a nascer ligada. Este
    módulo foi escrito com a regra de antes (a DUIMP da Importação primeiro) e desliga a chave só
    nele (o teste que liga, liga por cima); o padrão novo e a volta estão em
    test_nf_duimp_so_produto_m406."""
    monkeypatch.setattr(get_settings(), "nf_duimp_so_produto", False)


_DUIMP_MALA = "produto importado pela duimp 26BR0001398015-8"
_MSG_MALA = "produto importado pela duimp 26BR0009999999-1"
_MSG_24 = "mala 24 importada pela duimp 26BR0002222222-2"
_MSG_CEL = "celular importado pela duimp 26BR0003333333-3"
_MSG_ACESS = "acessorio importado pela duimp 26BR0004444444-4"


@pytest_asyncio.fixture
async def admin(db: AsyncSession) -> User:
    email = f"adm-{uuid.uuid4().hex[:6]}@davinci-test.com"
    u = User(open_id=f"email:{email}", email=email, role=UserRole.ADMIN, status=UserStatus.ACTIVE)
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


async def _arvore(db: AsyncSession, **textos: str | None) -> dict[str, Segment]:
    """Árvore igual à de produção (slugs das raízes = os do departamento)."""
    raizes = {
        "celular": Segment(name="Celular", slug="celular", duimp_padrao=textos.get("celular")),
        "mala": Segment(name="Mala", slug="mala", duimp_padrao=textos.get("mala")),
        "eletro": Segment(name="Eletro", slug="eletro", duimp_padrao=textos.get("eletro")),
        "catalogo": Segment(name="Catálogo", slug="catalogo",
                            duimp_padrao=textos.get("catalogo")),
    }
    db.add_all(raizes.values())
    await db.flush()
    filhos = {
        "cel_regular": Segment(name="Regular", slug="regular",
                               parent_id=raizes["celular"].id,
                               duimp_padrao=textos.get("cel_regular")),
        "cel_acess": Segment(name="Acessórios", slug="acessorios",
                             parent_id=raizes["celular"].id,
                             duimp_padrao=textos.get("cel_acess")),
        "mala_acess": Segment(name="Acessórios", slug="acessorios",
                              parent_id=raizes["mala"].id,
                              duimp_padrao=textos.get("mala_acess")),
        "mala_24": Segment(name='24" acima', slug="24-acima",
                           parent_id=raizes["mala"].id,
                           duimp_padrao=textos.get("mala_24")),
        "queima": Segment(name="Queima de estoque", slug="queima-de-estoque",
                          parent_id=raizes["mala"].id, active=False,
                          duimp_padrao=textos.get("queima")),
        "cat_acess": Segment(name="Acessórios", slug="acessorios",
                             parent_id=raizes["catalogo"].id,
                             duimp_padrao=textos.get("cat_acess")),
    }
    db.add_all(filhos.values())
    await db.flush()
    return {**raizes, **filhos}


def _produto(admin: User, sku: str, seg: Segment | None = None, **kw) -> Product:
    return Product(user_id=admin.id, sku=sku, name=f"Produto {sku}",
                   segment_id=seg.id if seg else None, **kw)


async def _faturador_e_loja(
    db: AsyncSession, admin: User, *, loja: str, duimp: bool = True
) -> NfFaturador:
    fat = NfFaturador(nome="bling 100%", modo="bling", nf_cheia=True,
                      sku_fonte="principal", nome_fonte="produto",
                      observacao_duimp=duimp)
    db.add(fat)
    await db.flush()
    db.add(StoreInfo(user_id=admin.id, platform="amazon", account_name="am1",
                     bling_store_id=loja, nf_faturador_id=fat.id))
    await db.flush()
    return fat


def _pedido(numero: str, loja: str, skus: list[str]) -> list[BlingOrder]:
    return [
        BlingOrder(
            numero=numero, data=datetime(2026, 11, 16, tzinfo=UTC), loja=loja,
            situacao="15", item_index=i, item_codigo=sku, item_descricao=f"Item {sku}",
            item_quantidade=1, itemvalor=100, nome_destinatario="Cliente Teste",
            cep_destino="30570050", endereco_destino="Rua A", numero_destino="1",
            bairro_destino="Centro", cidade_destino="Belo Horizonte", uf_destino="MG",
        )
        for i, sku in enumerate(skus)
    ]


async def _observacao(db: AsyncSession, numero: str) -> str:
    res = await g.gerar_por_faturador(db, [numero])
    linhas = list(csv.reader(
        io.StringIO(res.blocos[0].planilha.decode("utf-8-sig")), delimiter=";"
    ))
    i = linhas[0].index("Observações")
    return linhas[1][i]


# ── junção (pura) ─────────────────────────────────────────────────────────────


def test_juntar_duimps_sem_repetir_e_parte_a_parte():
    assert g._juntar_duimps(["A", None, "", "B", "A"]) == "A | B"
    # kit com peças de segmentos diferentes já vem com " | ": entra parte a parte
    assert g._juntar_duimps(["A | B", "B", "C"]) == "A | B | C"
    assert g._juntar_duimps([None, "  "]) is None


def test_pecas_e_lote():
    assert g._pecas_do_sku("DG053.sp + a001.sp") == ["dg053.sp", "a001.sp"]
    assert g._candidatos_da_peca("dg053.us") == ["dg053.us", "dg053"]
    # número não é lote (tamanho/voltagem)
    assert g._candidatos_da_peca("b027.24") == ["b027.24"]


# ── resolução do texto ────────────────────────────────────────────────────────


async def test_ninguem_preencheu_nao_devolve_nada(db: AsyncSession, admin: User):
    seg = await _arvore(db)
    db.add(_produto(admin, "b027.24", seg["mala_24"]))
    await db.commit()
    assert await g._texto_segmento_por_sku(db, {"b027.24"}) == {}


async def test_texto_do_subsegmento_e_heranca_da_raiz(db: AsyncSession, admin: User):
    seg = await _arvore(db, mala=_MSG_MALA, mala_24=_MSG_24)
    db.add_all([
        _produto(admin, "b027.24", seg["mala_24"]),     # subsegmento com texto
        _produto(admin, "a006", seg["mala_acess"]),     # subsegmento vazio → raiz
    ])
    await db.commit()
    assert await g._texto_segmento_por_sku(db, {"b027.24", "a006"}) == {
        "b027.24": _MSG_24,
        "a006": _MSG_MALA,
    }


async def test_segmento_desativado_vale(db: AsyncSession, admin: User):
    """A "Queima de estoque" está desativada e é onde estão os usados de mala."""
    seg = await _arvore(db, mala=_MSG_MALA, queima="mala usada - sem DUIMP")
    db.add(_produto(admin, "z0331.mala", seg["queima"]))
    await db.commit()
    assert await g._texto_segmento_por_sku(db, {"z0331.mala"}) == {
        "z0331.mala": "mala usada - sem DUIMP",
    }


async def test_tabela_de_precos_pela_variante_exata(db: AsyncSession, admin: User):
    """Produto sem segmento: vale a Tabela de Preços pela variante EXATA, com
    Celular/Mala/Eletro antes de Catálogo; código-base não conta."""
    seg = await _arvore(db, mala_24=_MSG_24, cel_acess=_MSG_ACESS, cat_acess="CATALOGO")
    db.add_all([
        _produto(admin, "b028.24"),  # sem segmento no cadastro
        PricingProduct(user_id=admin.id, sku="b028.12, b028.24", name="Chanfrada M3",
                       segment_id=seg["mala_24"].id),
        PricingProduct(user_id=admin.id, sku="a082", name="Capa (catálogo)",
                       segment_id=seg["cat_acess"].id),
        PricingProduct(user_id=admin.id, sku="a082", name="Capa",
                       segment_id=seg["cel_acess"].id),
    ])
    await db.commit()
    out = await g._texto_segmento_por_sku(db, {"b028.24", "a082", "b028"})
    assert out == {"b028.24": _MSG_24, "a082": _MSG_ACESS}


async def test_sem_segmento_cai_na_raiz_do_departamento(db: AsyncSession, admin: User):
    """z0217 (Fone AVULSO): sem segmento e fora da Tabela — a categoria do Bling
    ("Acessórios Celular") manda para a raiz Celular."""
    await _arvore(db, celular=_MSG_CEL)
    db.add(_produto(admin, "z0217", categoria_nome="Acessórios Celular"))
    await db.commit()
    assert await g._texto_segmento_por_sku(db, {"z0217", "fake.fake"}) == {
        "z0217": _MSG_CEL,
    }


async def test_kit_peca_importada_leva_a_duimp_e_nao_depende_da_ordem(
    db: AsyncSession, admin: User
):
    """Revisão de 16/11: no kit, cada peça segue a mesma ordem do SKU simples —
    a peça com DUIMP na Importação leva a DUIMP dela, só a peça sem DUIMP leva o
    texto do segmento, e trocar a ordem das peças só troca a ordem das linhas."""
    seg = await _arvore(db, cel_regular=_MSG_CEL, cel_acess=_MSG_ACESS, mala=_MSG_MALA)
    db.add_all([
        ImportProduct(categoria="celular", sku="a001.cd", custo_bling=Decimal("0"),
                      duimp=_DUIMP_MALA),           # código-base a001 tem DUIMP
        ImportProduct(categoria="mala", sku="b104.20", custo_bling=Decimal("0"),
                      duimp=_DUIMP_MALA),
        ImportProduct(categoria="mala", sku="a075", custo_bling=Decimal("0")),  # sem DUIMP
        _produto(admin, "dg1022.pi", seg["cel_regular"]),
        _produto(admin, "a001.pi", seg["cel_acess"]),
        _produto(admin, "a075", seg["mala_acess"]),
    ])
    await db.commit()
    out = await g._duimp_por_sku(
        db, {"dg1022.pi+a001.pi", "a001.pi+dg1022.pi", "b104.20+a075", "a001.pi"}
    )
    assert out == {
        "dg1022.pi+a001.pi": f"{_MSG_CEL} | {_DUIMP_MALA}",
        "a001.pi+dg1022.pi": f"{_DUIMP_MALA} | {_MSG_CEL}",
        # 1ª peça com DUIMP: a outra peça (sem DUIMP) ainda leva o texto (raiz Mala)
        "b104.20+a075": f"{_DUIMP_MALA} | {_MSG_MALA}",
        "a001.pi": _DUIMP_MALA,
    }


async def test_kit_sem_texto_em_segmento_nenhum_so_leva_duimps(
    db: AsyncSession, admin: User
):
    """Sem texto nos segmentos (logo depois de publicar), o kit leva só as
    DUIMPs da Importação das peças."""
    await _arvore(db)
    db.add_all([
        ImportProduct(categoria="mala", sku="b104.20", custo_bling=Decimal("0"),
                      duimp=_DUIMP_MALA),
        ImportProduct(categoria="mala", sku="a075", custo_bling=Decimal("0")),
    ])
    await db.commit()
    assert await g._duimp_por_sku(db, {"b104.20+a075+bp003"}) == {
        "b104.20+a075+bp003": _DUIMP_MALA,
    }


async def test_kit_peca_a_peca_e_lote(db: AsyncSession, admin: User):
    seg = await _arvore(db, cel_regular=_MSG_CEL, cel_acess=_MSG_ACESS)
    db.add_all([
        _produto(admin, "dg053", seg["cel_regular"]),   # só o SKU sem o lote
        _produto(admin, "a001", seg["cel_acess"]),
    ])
    await db.commit()
    out = await g._texto_segmento_por_sku(db, {"dg053.sp+a001.sp"})
    assert out == {"dg053.sp+a001.sp": f"{_MSG_CEL} | {_MSG_ACESS}"}


# ── ponta a ponta: nota e etiqueta ────────────────────────────────────────────


async def test_nota_leva_duimp_e_texto_do_segmento(db: AsyncSession, admin: User):
    seg = await _arvore(db, mala=_MSG_MALA, mala_24=_MSG_24)
    fat = await _faturador_e_loja(db, admin, loja="950001")
    db.add_all([
        ImportProduct(categoria="mala", sku="b001.20", custo_bling=Decimal("0"),
                      duimp=_DUIMP_MALA),
        _produto(admin, "b001.20", seg["mala_24"]),
        _produto(admin, "b027.24", seg["mala_24"]),
        _produto(admin, "b036.24", seg["mala_24"]),
        _produto(admin, "a006", seg["mala_acess"]),
        *_pedido("85001", "950001", ["b001.20", "b027.24", "b036.24", "a006"]),
    ])
    await db.commit()
    assert fat.observacao_duimp
    # Importação primeiro; o texto do segmento sem repetir; a006 herda da raiz.
    assert await _observacao(db, "85001") == f"{_DUIMP_MALA} | {_MSG_24} | {_MSG_MALA}"


async def test_usado_continua_com_a_duimp_do_novo(db: AsyncSession, admin: User):
    """Decisão do dono: b001.20us acha a DUIMP do b001 pelo código-base — o
    texto do segmento (Queima) não passa por cima."""
    seg = await _arvore(db, queima="mala usada")
    await _faturador_e_loja(db, admin, loja="950002")
    db.add_all([
        ImportProduct(categoria="mala", sku="b001.20", custo_bling=Decimal("0"),
                      duimp=_DUIMP_MALA),
        _produto(admin, "b001.20us", seg["queima"]),
        *_pedido("85002", "950002", ["b001.20us"]),
    ])
    await db.commit()
    assert await _observacao(db, "85002") == _DUIMP_MALA


async def test_faturador_sem_duimp_nao_leva_texto_do_segmento(
    db: AsyncSession, admin: User
):
    """Mesmo portão de 15/09: nota a 1%/2% (sem observacao_duimp) sai sem nada."""
    seg = await _arvore(db, mala=_MSG_MALA)
    await _faturador_e_loja(db, admin, loja="950003", duimp=False)
    db.add_all([
        _produto(admin, "b027.24", seg["mala_24"]),
        *_pedido("85003", "950003", ["b027.24"]),
    ])
    await db.commit()
    assert await _observacao(db, "85003") == ""


async def test_etiqueta_leva_o_texto_do_segmento(db: AsyncSession, admin: User):
    """A etiqueta (/agent/etiqueta) usa a mesma busca: a linha DUIMP sai com o
    texto do segmento; faturador sem observacao_duimp → sem linha."""
    from app.routers import nf as nf_router

    seg = await _arvore(db, mala=_MSG_MALA, mala_24=_MSG_24)
    await _faturador_e_loja(db, admin, loja="950004")
    await _faturador_e_loja(db, admin, loja="950005", duimp=False)
    db.add_all([
        ImportProduct(categoria="mala", sku="b001.20", custo_bling=Decimal("0"),
                      duimp=_DUIMP_MALA),
        _produto(admin, "b027.24", seg["mala_24"]),
        *_pedido("85004", "950004", ["b027.24", "b001.20", "b027.24"]),
        *_pedido("85005", "950005", ["b027.24"]),
    ])
    await db.commit()
    assert await nf_router._duimp_do_pedido(db, "85004") == f"{_MSG_24} | {_DUIMP_MALA}"
    assert await nf_router._duimp_do_pedido(db, "85005") is None


# ══ M-277 (02/12/2026): DUIMP do produto primeiro — duas chaves do servidor ═══
# "Produto primeiro" (NF_DUIMP_PRODUTO_PRIMEIRO) e "Kit pelas peças"
# (NF_DUIMP_KIT_PELAS_PECAS), DESLIGADAS ao publicar. Desligadas, nota,
# etiqueta, cinza do cadastro e "tem DUIMP" da lista ficam como antes; ligadas,
# a mesma regra nos quatro, e a conferência "hoje × depois" lista o que muda.

_IMP_DG053 = "produto importado duimp 26BR0001329175-1 e 26BR0001193241-5"
_PROD_DG053 = "dg053 pela duimp 26BR0007777777-7"
_SO_PROD = "x100 pela duimp 26BR0001000000-1"
_IMP_X200 = "x200 importado pela duimp 26BR0002000000-2"
_IMP_X300 = "x300 importado pela duimp 26BR0003000000-3"
_KIT_K = "kit dg053+a003 pela duimp 26BR0005000000-5"
_IMP_DG115 = "dg115 importado pela duimp 26BR0001150000-5"
_PROD_DG115 = "dg115 pela duimp 26BR0001151111-1"
_PROD_A004 = "a004 pela duimp 26BR0000040000-4"
_IMP_MALA = "mala importada pela duimp 26BR0001398015-8"
_PROD_B002_12 = "mala 12 pela duimp 26BR0001200000-2"
_IMP_B005 = "b005 importada pela duimp 26BR0000500000-5"

# composição (cache bling_kit_components) do kit SEM "+": b002.12.18 = b002.12 + b002.18
_BID_KIT, _BID_12, _BID_18 = 927701, 927702, 927703

_SKUS_M277 = {
    "x100.ci",  # só a DUIMP padrão do produto
    "x200.ci",  # só a Importação, código exato
    "x300.ci",  # só a Importação, pelo código antes do ponto (x300.pi)
    "dg053.ci",  # as duas: Importação e produto
    "x400.ci",  # só o segmento
    "fake.fake",  # nada
    "dg053.ci+a003.ci",  # kit com a própria
    "dg115.sp+a003.sp+a004.sp",  # kit sem a própria, peças diferentes
    "b104.20+b104.24",  # kit sem a própria, peças iguais
    "b002.12.18",  # kit sem "+" (abre pela composição)
    "b005.12.20",  # kit sem "+" que não abre em peças
}


async def _semear_tags_m277(db: AsyncSession) -> None:
    """A lista "Tag de envio" de Cadastros › Produtos (a da 0508), para a chave
    do produto sem a tag (dg053.ci → dg053)."""
    from sqlalchemy import select as _select

    from app.models import ProdutoCadastro, ProdutoCadastroTipo
    from app.models.produto_cadastro import CHAVE_TAG_ENVIO

    tipo = (
        await db.execute(
            _select(ProdutoCadastroTipo).where(ProdutoCadastroTipo.chave == CHAVE_TAG_ENVIO)
        )
    ).scalar_one_or_none()
    if tipo is None:
        tipo = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
        db.add(tipo)
        await db.flush()
    await db.execute(
        ProdutoCadastro.__table__.delete().where(ProdutoCadastro.tipo_id == tipo.id)
    )
    db.add_all(
        ProdutoCadastro(tipo_id=tipo.id, nome=t)
        for t in (".cd", ".ci", ".pi", ".ra", ".sa", ".sp")
    )
    await db.commit()


@pytest_asyncio.fixture
async def chaves(monkeypatch):
    """Liga/desliga as duas chaves da M-277 só neste teste."""
    from app.config import get_settings

    def _ligar(produto_primeiro: bool = False, kit_pelas_pecas: bool = False) -> None:
        monkeypatch.setattr(get_settings(), "nf_duimp_produto_primeiro", produto_primeiro)
        monkeypatch.setattr(get_settings(), "nf_duimp_kit_pelas_pecas", kit_pelas_pecas)

    _ligar()
    return _ligar


@pytest_asyncio.fixture
async def cena_m277(db: AsyncSession, admin: User):
    from sqlalchemy import delete, text

    from app.models import BlingKitComponent, ProdutoRegra
    from tests.conftest import TEST_SCHEMA

    await _semear_tags_m277(db)
    seg = await _arvore(db, cel_regular=_MSG_CEL, cel_acess=_MSG_ACESS, mala=_MSG_MALA)
    imp = lambda sku, duimp=None, cat="celular": ImportProduct(  # noqa: E731
        categoria=cat, sku=sku, custo_bling=Decimal("0"), duimp=duimp
    )
    db.add_all([
        _produto(admin, "x100.ci", seg["cel_regular"]),
        _produto(admin, "x200.ci", seg["cel_regular"]),
        _produto(admin, "x300.ci", seg["cel_regular"]),
        _produto(admin, "dg053.ci", seg["cel_regular"]),
        _produto(admin, "x400.ci", seg["cel_regular"]),
        _produto(admin, "dg053.ci+a003.ci", seg["cel_regular"], formato="E"),
        _produto(admin, "a003.ci", seg["cel_acess"]),
        _produto(admin, "a003.sp", seg["cel_acess"]),
        _produto(admin, "a004.sp", seg["cel_acess"]),
        _produto(admin, "dg115.sp", seg["cel_regular"]),
        _produto(admin, "dg115.sp+a003.sp+a004.sp", seg["cel_regular"], formato="E"),
        _produto(admin, "b104.20", seg["mala_24"]),
        _produto(admin, "b104.24", seg["mala_24"]),
        _produto(admin, "b104.20+b104.24", seg["mala_24"], formato="E"),
        _produto(admin, "b002.12.18", seg["mala_24"], formato="E", bling_product_id=_BID_KIT),
        _produto(admin, "b002.12", seg["mala_24"], bling_product_id=_BID_12),
        _produto(admin, "b002.18", seg["mala_24"], bling_product_id=_BID_18),
        _produto(admin, "b005.12.20", seg["mala_24"], formato="E"),
        # inativo e excluído: fora da conferência (só os ativos e os da Importação)
        _produto(admin, "x900.ci", seg["cel_regular"], situacao="I"),
        _produto(admin, "x901.ci", seg["cel_regular"], situacao="E"),
        imp("x200.ci", _IMP_X200),
        imp("x300.pi", _IMP_X300),
        imp("dg053.ci", _IMP_DG053),
        imp("dg115.pi", _IMP_DG115),
        imp("b104.20", _IMP_MALA, "mala"),
        imp("b104.24", _IMP_MALA, "mala"),
        imp("b002.12", _IMP_MALA, "mala"),
        imp("b002.18", _IMP_MALA, "mala"),
        imp("b005.12", _IMP_B005, "mala"),
        ProdutoRegra(sku_base="x100", duimp_padrao=_SO_PROD),
        ProdutoRegra(sku_base="dg053", duimp_padrao=_PROD_DG053),
        ProdutoRegra(sku_base="dg053+a003", duimp_padrao=_KIT_K),
        ProdutoRegra(sku_base="dg115", duimp_padrao=_PROD_DG115),
        ProdutoRegra(sku_base="a004", duimp_padrao=_PROD_A004),
        ProdutoRegra(sku_base="b104.20", duimp_padrao=_IMP_MALA),  # igual à da Importação
        ProdutoRegra(sku_base="b002.12", duimp_padrao=_PROD_B002_12),
        BlingKitComponent(kit_bling_product_id=_BID_KIT, component_bling_product_id=_BID_12),
        BlingKitComponent(kit_bling_product_id=_BID_KIT, component_bling_product_id=_BID_18),
    ])
    await db.commit()
    # A margem herdada do cadastro e da lista (margens_herdadas) lê esta tabela (vem de uma
    # migration, fora do create_all); vazia, todos ficam com o padrão (como no
    # test_produto_lista_m228).
    await db.execute(
        text(
            f'CREATE TABLE IF NOT EXISTS "{TEST_SCHEMA}".pricing_product_variant ('
            " pricing_product_id uuid NOT NULL, segment_id uuid, variant_norm text NOT NULL,"
            " vlen int NOT NULL)"
        )
    )
    await db.execute(text(f'DELETE FROM "{TEST_SCHEMA}".pricing_product_variant'))  # noqa: S608
    await db.commit()
    yield seg
    await db.execute(
        delete(BlingKitComponent).where(BlingKitComponent.kit_bling_product_id == _BID_KIT)
    )
    await db.commit()


# O que a nota leva de cada SKU em cada regra (texto, de onde vem).
_DE_ANTES = {
    "x100.ci": (_SO_PROD, "Produto"),
    "x200.ci": (_IMP_X200, "Importação"),
    "x300.ci": (_IMP_X300, "Importação"),
    "dg053.ci": (_IMP_DG053, "Importação"),
    "x400.ci": (_MSG_CEL, "Segmento"),
    # a peça da Importação leva a dela; a outra, a do kit (M-74)
    "dg053.ci+a003.ci": (f"{_IMP_DG053} | {_KIT_K}", "Peças"),
    # a DUIMP padrão da peça (dg115, a004) não vale no kit
    "dg115.sp+a003.sp+a004.sp": (f"{_IMP_DG115} | {_MSG_ACESS}", "Peças"),
    "b104.20+b104.24": (_IMP_MALA, "Importação"),
    "b002.12.18": (_IMP_MALA, "Importação"),  # pelo código antes do ponto (b002)
    "b005.12.20": (_IMP_B005, "Importação"),
}
_PRODUTO_PRIMEIRO = {
    **_DE_ANTES,
    "dg053.ci": (_PROD_DG053, "Produto"),  # o produto vence a Importação
    "dg053.ci+a003.ci": (_KIT_K, "Kit"),  # a própria do kit, inteira
}
_KIT_PELAS_PECAS = {
    **_PRODUTO_PRIMEIRO,
    # cada peça pela regra do simples: dg115 e a004 pela própria, a003 pelo segmento; M-284:
    # num texto só, as diferentes com ", "
    "dg115.sp+a003.sp+a004.sp": (f"{_PROD_DG115}, {_MSG_ACESS}, {_PROD_A004}", "Peças"),
    # peças iguais (b104.20 pela própria, b104.24 pela Importação): um texto só
    "b104.20+b104.24": (_IMP_MALA, "Peças"),
    # sem "+": as peças da composição
    "b002.12.18": (f"{_PROD_B002_12}, {_IMP_MALA}", "Peças"),
}


async def test_m277_regras_lado_a_lado(db: AsyncSession, cena_m277):
    assert await g.duimp_com_origem(db, _SKUS_M277, g.REGRA_DE_ANTES) == _DE_ANTES
    assert await g.duimp_com_origem(db, _SKUS_M277, g.REGRA_PRODUTO_PRIMEIRO) == (
        _PRODUTO_PRIMEIRO
    )
    assert await g.duimp_com_origem(db, _SKUS_M277, g.REGRA_KIT_PELAS_PECAS) == (
        _KIT_PELAS_PECAS
    )
    # a 2ª chave sozinha não vale
    assert await g.duimp_com_origem(
        db, _SKUS_M277, g.RegraDuimp(kit_pelas_pecas=True)
    ) == _DE_ANTES


async def test_m277_kit_com_peca_sem_nada(db: AsyncSession, admin: User, cena_m277):
    """Peça sem DUIMP nenhuma (nem própria, nem Importação, nem segmento): o kit leva só a das
    outras; kit com todas as peças sem nada fica de fora, nas três regras."""
    from app.models import ProdutoRegra

    db.add_all([
        _produto(admin, "x555.sp"),  # sem segmento, fora da Tabela e família desconhecida
        _produto(admin, "x556.sp"),
        ProdutoRegra(sku_base="x555", duimp_padrao="peca pela duimp P"),
    ])
    await db.commit()
    skus = {"x555.sp+x556.sp", "x556.sp+x557.sp", "x556.sp"}
    assert await g.duimp_com_origem(db, skus, g.REGRA_DE_ANTES) == {}
    assert await g.duimp_com_origem(db, skus, g.REGRA_PRODUTO_PRIMEIRO) == {}
    assert await g.duimp_com_origem(db, skus, g.REGRA_KIT_PELAS_PECAS) == {
        "x555.sp+x556.sp": ("peca pela duimp P", "Peças"),
    }


async def test_m277_composicao_so_do_kit_de_hoje(
    db: AsyncSession, admin: User, cena_m277, chaves
):
    """O cache da composição guarda as linhas de quem deixou de ser kit e de cadastros
    excluídos (o robô de domingo só regrava os kits ativos). Só o cadastro que é kit hoje
    (formato 'E', ativo ou sem situação) abre em peças: o simples que reaproveita o código de
    um kit antigo, o kit excluído e o inativo seguem a regra do produto, sem as peças velhas."""
    from sqlalchemy import delete

    from app.models import BlingKitComponent

    velhos = {
        # o mesmo código em 2 cadastros: o kit antigo, excluído, e o simples de hoje
        "b011.20": 927711,
        # deixou de ser kit (formato 'S'), as linhas antigas ficaram
        "b012.20": 927712,
        # kit inativo: o robô não regrava
        "b013.20": 927713,
        # kit ativo sem situação (desconhecida): abre
        "b014.20": 927714,
    }
    db.add_all([
        _produto(admin, "b011.20", cena_m277["mala_24"], formato="E", situacao="E",
                 bling_product_id=velhos["b011.20"]),
        _produto(admin, "b011.20", cena_m277["mala_24"], formato="S", situacao="A",
                 bling_product_id=927790),
        _produto(admin, "b012.20", cena_m277["mala_24"], formato="S", situacao="A",
                 bling_product_id=velhos["b012.20"]),
        _produto(admin, "b013.20", cena_m277["mala_24"], formato="E", situacao="I",
                 bling_product_id=velhos["b013.20"]),
        _produto(admin, "b014.20", cena_m277["mala_24"], formato="E",
                 bling_product_id=velhos["b014.20"]),
        *(
            BlingKitComponent(kit_bling_product_id=bid, component_bling_product_id=peca)
            for bid in velhos.values()
            for peca in (_BID_12, _BID_18)
        ),
    ])
    await db.commit()
    try:
        skus = set(velhos) | {"b002.12.18"}
        assert await g._pecas_da_composicao(db, skus) == {
            "b002.12.18": ["b002.12", "b002.18"],
            "b014.20": ["b002.12", "b002.18"],
        }
        pelas_pecas = (f"{_PROD_B002_12}, {_IMP_MALA}", "Peças")
        assert await g.duimp_com_origem(db, skus, g.REGRA_KIT_PELAS_PECAS) == {
            "b011.20": (_MSG_MALA, "Segmento"),
            "b012.20": (_MSG_MALA, "Segmento"),
            "b013.20": (_MSG_MALA, "Segmento"),
            "b014.20": pelas_pecas,
            "b002.12.18": pelas_pecas,
        }
        # o "tem DUIMP" da lista lê a mesma composição
        chaves(produto_primeiro=True, kit_pelas_pecas=True)
        herdada = await g.duimp_herdada_da_lista(db, set(velhos))
        assert herdada == {
            "b011.20": _MSG_MALA,
            "b012.20": _MSG_MALA,
            "b013.20": _MSG_MALA,
            "b014.20": f"{_PROD_B002_12}, {_MSG_MALA}",
        }
    finally:
        await db.rollback()
        await db.execute(
            delete(BlingKitComponent).where(
                BlingKitComponent.kit_bling_product_id.in_(list(velhos.values()))
            )
        )
        await db.commit()


async def test_m277_chaves_desligadas_nada_muda(db: AsyncSession, cena_m277, chaves):
    """Como nascem: a nota, a etiqueta, o cinza do cadastro e o "tem DUIMP" da
    lista ficam letra por letra como antes."""
    assert g.regra_duimp_em_vigor() == g.REGRA_DE_ANTES
    assert await g._duimp_por_sku(db, _SKUS_M277) == {s: t for s, (t, _) in _DE_ANTES.items()}
    chaves(kit_pelas_pecas=True)  # sem a 1ª, a 2ª não muda nada
    assert await g._duimp_por_sku(db, _SKUS_M277) == {s: t for s, (t, _) in _DE_ANTES.items()}
    # cinza do cadastro: o texto do segmento e a da Importação à parte, como antes
    assert await g.duimp_do_cadastro(db, "DG053.ci ") == g.DuimpCadastro(_MSG_CEL, _IMP_DG053)
    assert await g.duimp_do_cadastro(db, "dg115.sp+a003.sp+a004.sp") == g.DuimpCadastro(
        f"{_MSG_CEL} | {_MSG_ACESS}", _IMP_DG115
    )
    # desligadas, o cinza é sempre o do segmento (a dica diz "a da categoria de venda")
    assert (await g.duimp_do_cadastro(db, "dg053.ci")).origem == "Segmento"
    assert (await g.duimp_do_cadastro(db, "dg053.ci+a003.ci")).origem == "Segmento"
    assert (await g.duimp_do_cadastro(db, "fake.fake")).origem is None
    # "tem DUIMP" da lista: o texto do segmento, como antes
    assert await g.duimp_herdada_da_lista(db, _SKUS_M277) == await g._texto_segmento_por_sku(
        db, _SKUS_M277
    )


async def test_m277_cadastro_desligado_igual_ao_get_de_hoje(
    db: AsyncSession, cena_m277, client, auth_as, admin: User
):
    """O GET do cadastro (routers/produto_regras._saida) monta o cinza e a da
    Importação na mão; `duimp_do_cadastro` dá o mesmo com as chaves desligadas."""
    auth_as(admin)
    for sku in sorted(_SKUS_M277):
        r = await client.get(f"/api/produto-regras/{sku}")
        assert r.status_code == 200, r.text
        um = r.json()
        got = await g.duimp_do_cadastro(db, sku)
        assert (got.herdada, got.importacao) == (um["duimp_herdada"], um["duimp_importacao"]), sku


async def test_m277_nota_e_etiqueta_com_a_chave(
    db: AsyncSession, admin: User, cena_m277, chaves
):
    from app.routers import nf as nf_router

    await _faturador_e_loja(db, admin, loja="950277")
    db.add_all(_pedido("85277", "950277", ["dg053.ci", "dg115.sp+a003.sp+a004.sp"]))
    await db.commit()
    antes = f"{_IMP_DG053} | {_IMP_DG115} | {_MSG_ACESS}"
    assert await _observacao(db, "85277") == antes
    assert await nf_router._duimp_do_pedido(db, "85277") == antes

    chaves(produto_primeiro=True)
    depois_1 = f"{_PROD_DG053} | {_IMP_DG115} | {_MSG_ACESS}"
    assert await _observacao(db, "85277") == depois_1
    assert await nf_router._duimp_do_pedido(db, "85277") == depois_1

    chaves(produto_primeiro=True, kit_pelas_pecas=True)
    # M-284: o kit com as DUIMPs das peças separadas por ", "; os itens com " | "
    depois_2 = f"{_PROD_DG053} | {_PROD_DG115}, {_MSG_ACESS}, {_PROD_A004}"
    assert await _observacao(db, "85277") == depois_2
    assert await nf_router._duimp_do_pedido(db, "85277") == depois_2

    chaves()  # desligar volta ao de antes na hora
    assert await _observacao(db, "85277") == antes


async def test_m277_faturador_sem_duimp_continua_sem(
    db: AsyncSession, admin: User, cena_m277, chaves
):
    from app.routers import nf as nf_router

    chaves(produto_primeiro=True, kit_pelas_pecas=True)
    await _faturador_e_loja(db, admin, loja="950278", duimp=False)
    db.add_all(_pedido("85278", "950278", ["dg053.ci"]))
    await db.commit()
    assert await _observacao(db, "85278") == ""
    assert await nf_router._duimp_do_pedido(db, "85278") is None


async def test_m277_cinza_do_cadastro_e_o_texto_da_nota(db: AsyncSession, cena_m277, chaves):
    """Com a chave, o cinza é o que a nota leva com o campo em branco, e a da
    Importação vem vazia (ela não passa mais por cima da DUIMP padrão)."""
    chaves(produto_primeiro=True)
    assert await g.duimp_do_cadastro(db, "dg053.ci") == g.DuimpCadastro(_IMP_DG053, None)
    assert await g.duimp_do_cadastro(db, "x100.ci") == g.DuimpCadastro(_MSG_CEL, None)
    assert await g.duimp_do_cadastro(db, "x400.ci") == g.DuimpCadastro(_MSG_CEL, None)
    assert await g.duimp_do_cadastro(db, "fake.fake") == g.DuimpCadastro(None, None)
    # kit com a própria: em branco, peça a peça como antes (sem a do kit)
    assert await g.duimp_do_cadastro(db, "dg053.ci+a003.ci") == g.DuimpCadastro(
        f"{_IMP_DG053} | {_MSG_ACESS}", None
    )
    assert await g.duimp_do_cadastro(db, "dg115.sp+a003.sp+a004.sp") == g.DuimpCadastro(
        f"{_IMP_DG115} | {_MSG_ACESS}", None
    )
    chaves(produto_primeiro=True, kit_pelas_pecas=True)
    assert await g.duimp_do_cadastro(db, "dg053.ci+a003.ci") == g.DuimpCadastro(
        f"{_PROD_DG053}, {_MSG_ACESS}", None
    )
    assert await g.duimp_do_cadastro(db, "dg115.sp+a003.sp+a004.sp") == g.DuimpCadastro(
        f"{_PROD_DG115}, {_MSG_ACESS}, {_PROD_A004}", None
    )
    assert await g.duimp_do_cadastro(db, "b002.12.18") == g.DuimpCadastro(
        f"{_PROD_B002_12}, {_IMP_MALA}", None
    )
    # o cinza de cada SKU sem a própria é o texto da nota
    nota = await g._duimp_por_sku(db, _SKUS_M277)
    for sku in ("x200.ci", "x300.ci", "x400.ci", "b104.20+b104.24", "b005.12.20"):
        assert (await g.duimp_do_cadastro(db, sku)).herdada == nota.get(sku), sku
    # de onde vem o cinza: a dica só diz "a da categoria de venda" quando é do Segmento
    origens = {
        sku: (await g.duimp_do_cadastro(db, sku)).origem
        for sku in ("dg053.ci", "x400.ci", "b002.12.18", "dg115.sp+a003.sp+a004.sp", "fake.fake")
    }
    assert origens == {
        "dg053.ci": "Importação",
        "x400.ci": "Segmento",
        "b002.12.18": "Peças",
        "dg115.sp+a003.sp+a004.sp": "Peças",
        "fake.fake": None,
    }


async def test_m277_tem_duimp_da_lista(db: AsyncSession, cena_m277, chaves, client, auth_as,
                                       admin: User):
    """A da Importação continua sem contar; com a "Kit pelas peças", o kit sem a
    própria herda a DUIMP padrão das peças."""
    from app.models import ProdutoRegra

    db.add_all([
        _produto(admin, "x555.sp"),
        _produto(admin, "x556.sp"),
        ProdutoRegra(sku_base="x555", duimp_padrao="peca pela duimp P"),
        ImportProduct(categoria="celular", sku="x701.sp", custo_bling=Decimal("0"),
                      duimp=_IMP_X200),
    ])
    await db.commit()
    auth_as(admin)
    itens = [{"sku": s} for s in ("x555.sp+x556.sp", "x701.sp", "x400.ci", "fake.fake")]

    async def tem() -> dict:
        r = await client.post("/api/produto-regras/lista", json={"produtos": itens})
        assert r.status_code == 200, r.text
        return {s: v["duimp_tem"] for s, v in r.json()["produtos"].items()}

    antes = {"x555.sp+x556.sp": False, "x701.sp": False, "x400.ci": True, "fake.fake": False}
    assert await tem() == antes
    chaves(produto_primeiro=True)
    assert await tem() == antes
    chaves(produto_primeiro=True, kit_pelas_pecas=True)
    assert await tem() == {**antes, "x555.sp+x556.sp": True}
    herdada = await g.duimp_herdada_da_lista(db, {"x555.sp+x556.sp", "b002.12.18", "x701.sp"})
    assert herdada == {
        "x555.sp+x556.sp": "peca pela duimp P",
        # b002.18 sem a própria: o segmento (24" acima, vazio → a raiz Mala)
        "b002.12.18": f"{_PROD_B002_12}, {_MSG_MALA}",
    }


# ── conferência "hoje × depois" ───────────────────────────────────────────────


async def test_m277_conferencia_so_diferentes_e_totais(db: AsyncSession, cena_m277, chaves):
    from app.services import nf_duimp_conferencia as conf

    abas = (await conf.conferir(db))[:2]  # as da M-407: test_nf_duimp_conferencia_m407.py
    assert [a.titulo for a in abas] == ["Produto primeiro", "Kit pelas peças"]
    # ativos (os 18 da cena menos o inativo e o excluído) + os da Importação fora do
    # Estoque (x300.pi, dg115.pi, b005.12)
    conferidos = 18 + 3
    um, dois = abas
    assert (um.conferidos, um.iguais, len(um.diferentes)) == (conferidos, conferidos - 5, 5)
    assert um.resumo == "21 produtos conferidos · 16 iguais · 5 diferentes"
    # b104.20: a própria é igual à da Importação → igual (a origem sozinha não conta)
    assert [lin.valores() for lin in um.diferentes] == [
        ("b002.12", "Produto b002.12", _IMP_MALA, "Importação", _PROD_B002_12, "Produto"),
        ("dg053.ci", "Produto dg053.ci", _IMP_DG053, "Importação", _PROD_DG053, "Produto"),
        (
            "dg053.ci+a003.ci",
            "Produto dg053.ci+a003.ci",
            f"{_IMP_DG053} | {_KIT_K}",
            "Peças",
            _KIT_K,
            "Kit",
        ),
        # só na Importação, sem modelo: descrição "—"
        ("dg115.pi", "—", _IMP_DG115, "Importação", _PROD_DG115, "Produto"),
        ("dg115.sp", "Produto dg115.sp", _IMP_DG115, "Importação", _PROD_DG115, "Produto"),
    ]
    # A–Z pelo código (números em ordem); a origem sozinha não conta (b104.20+b104.24)
    assert [lin.codigo for lin in dois.diferentes] == [
        "b002.12",
        "b002.12.18",
        "dg053.ci",
        "dg053.ci+a003.ci",
        "dg115.pi",
        "dg115.sp",
        "dg115.sp+a003.sp+a004.sp",
    ]
    # M-284: a aba já sai com a vírgula e diz quantos kits mudam só pelo separador (aqui, nenhum)
    assert dois.resumo == (
        '21 produtos conferidos · 14 iguais · 7 diferentes · 0 kits mudam só por trocar " | "'
        ' por ", "'
    )
    linha = {lin.codigo: lin for lin in dois.diferentes}
    assert linha["b002.12.18"].valores()[2:] == (
        _IMP_MALA, "Importação", f"{_PROD_B002_12}, {_IMP_MALA}", "Peças"
    )
    assert linha["dg115.sp+a003.sp+a004.sp"].valores()[2:] == (
        f"{_IMP_DG115} | {_MSG_ACESS}",
        "Peças",
        f"{_PROD_DG115}, {_MSG_ACESS}, {_PROD_A004}",
        "Peças",
    )

    # M-407: "hoje" é sempre a regra com as chaves desligadas: ligar não muda o resultado
    chaves(produto_primeiro=True)
    assert (await conf.conferir(db))[:2] == abas


async def test_m277_conferencia_rota_excel_e_so_leitura(
    db: AsyncSession, cena_m277, client, auth_as, admin: User
):
    from openpyxl import load_workbook
    from sqlalchemy import func, select

    from app.models import ProdutoRegra

    async def contagem() -> tuple[int, int]:
        await db.rollback()
        return (
            (await db.execute(select(func.count()).select_from(ProdutoRegra))).scalar_one(),
            (await db.execute(select(func.count()).select_from(ImportProduct))).scalar_one(),
        )

    antes = await contagem()
    auth_as(admin)
    r = await client.get("/api/nf-cadastro/duimp/conferencia.xlsx")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert 'filename="duimp_conferencia_' in r.headers["content-disposition"]
    wb = load_workbook(io.BytesIO(r.content))
    assert wb.sheetnames[:2] == ["Produto primeiro", "Kit pelas peças"]
    ws = wb["Produto primeiro"]  # M-407: a regra em vigor na 1ª linha
    assert ws.cell(2, 1).value == "21 produtos conferidos · 16 iguais · 5 diferentes"
    assert [c.value for c in ws[3]] == [
        "Código", "Descrição", "DUIMP de hoje", "De onde vem hoje", "DUIMP depois",
        "De onde vem depois",
    ]
    assert [c.value for c in ws[5]] == [
        "dg053.ci", "Produto dg053.ci", _IMP_DG053, "Importação", _PROD_DG053, "Produto",
    ]
    assert ws.max_row == 3 + 5
    assert wb["Kit pelas peças"].max_row == 2 + 7
    assert await contagem() == antes  # nada gravado


async def test_m277_conferencia_so_administrador(
    db: AsyncSession, cena_m277, client, auth_as, make_user
):
    from app.models import UserRole as _Role

    quem = await make_user(
        role=_Role.USER,
        permissions={
            "nf_faturador": {"view": True, "edit": True, "delete": True},
            "nf_faturamento": {"view": True, "edit": True, "delete": True},
        },
    )
    auth_as(quem)
    r = await client.get("/api/nf-cadastro/duimp/conferencia.xlsx")
    assert r.status_code == 403


# O GET do cadastro (routers/produto_regras._saida, arquivo da M-273) segue a regra das chaves pela
# `duimp_do_cadastro` (o patch de 2 trechos aplicado DEPOIS da M-273, no mesmo deploy, antes de
# ligar qualquer chave): `duimp = await nf.duimp_do_cadastro(session, sku)` no lugar da montagem na
# mão e, na resposta, `"duimp_herdada": duimp.herdada`, `"duimp_importacao": duimp.importacao` e
# o campo novo `"duimp_herdada_origem": duimp.origem` (a dica da DUIMP padrão só diz "a da
# categoria de venda" quando o cinza vem do Segmento: product-details.js).
async def test_m277_get_do_cadastro_segue_a_chave(
    db: AsyncSession, cena_m277, client, auth_as, admin: User, chaves
):
    auth_as(admin)
    for ligar in ({}, {"produto_primeiro": True},
                  {"produto_primeiro": True, "kit_pelas_pecas": True}):
        chaves(**ligar)
        for sku in sorted(_SKUS_M277):
            um = (await client.get(f"/api/produto-regras/{sku}")).json()
            got = await g.duimp_do_cadastro(db, sku)
            assert (
                um["duimp_herdada"], um["duimp_importacao"], um.get("duimp_herdada_origem")
            ) == (got.herdada, got.importacao, got.origem), (ligar, sku)
    # dg053.ci com a 1ª chave: o cinza é o da Importação (o que a nota usa com o campo em branco)
    chaves(produto_primeiro=True)
    um = (await client.get("/api/produto-regras/dg053.ci")).json()
    assert (
        um["duimp_padrao"], um["duimp_herdada"], um["duimp_importacao"],
        um["duimp_herdada_origem"],
    ) == (_PROD_DG053, _IMP_DG053, None, "Importação")


async def test_m277_comando_da_conferencia(cena_m277, tmp_path, capsys):
    """O comando que a equipe roda no container (scripts/nf_duimp_conferencia): conexão
    somente-leitura, o resumo das abas na saída e o mesmo Excel da rota."""
    from openpyxl import load_workbook

    from scripts import nf_duimp_conferencia as comando

    saida = tmp_path / "conferencia.xlsx"
    args = comando.argparse.Namespace(saida=str(saida), resumo=False)
    assert await comando._rodar(args) == 0
    texto = capsys.readouterr().out
    assert "Regra em vigor: com a Importação" in texto
    assert "Produto primeiro: 21 produtos conferidos · 16 iguais · 5 diferentes" in texto
    assert "Kit pelas peças: 21 produtos conferidos · 14 iguais · 7 diferentes" in texto
    assert "dg053.ci\tProduto dg053.ci\t" in texto
    wb = load_workbook(saida)
    assert wb.sheetnames[:2] == ["Produto primeiro", "Kit pelas peças"]
    assert wb["Kit pelas peças"].max_row == 2 + 7


# ── M-284: o kit com as DUIMPs de todas as peças, a igual uma vez, as diferentes com ", " ─────
# Dono (02/12/2026): "se o produto for composto envie a duimp de todos os produtos, se a do
# [DUIMP] for a mesma, você não repete, mas se for diferente, você vai colocando vírgula e
# citando quais são." Só com as duas chaves da M-277 ligadas; desligadas, nada muda.

# As DUIMPs reais da Importação em 02/12 (o exemplo do pedido).
_D_DG115 = "produto importado duimp 26BR0001329175-1 e 26BR0001193241-5"
_D_A003 = "produto importado duimp 26BR0001252270-9"  # a003 e a004
_D_A019 = "produto importado Duimp 26BR0001731042-4"
_D_A020 = "produto importado duimp 26BR0001726130-0"
_D_MALA = "produto importado duimp 26BR0001398015-8"  # as malas do b002.12.18
# a mesma do a003, com maiúscula, espaço dobrado e espaço nas pontas
_D_A003_MAIUSC = "Produto Importado DUIMP 26BR0001252270-9"
_D_A003_ESPACO = "produto  importado duimp   26BR0001252270-9"
_D_A003_PROPRIA = "  PRODUTO importado duimp 26BR0001252270-9 "
_D_KIT_PROPRIO = "kit dg115+a019 pela duimp 26BR0002840000-1"
_D_X600 = "kit x601+x602 importado pela duimp 26BR0002846000-6"  # o kit inteiro na Importação
_D_K700 = "k700 importado pela duimp 26BR0002847000-7"  # pelo código antes do ponto
_D_B005 = "b005 importada pela duimp 26BR0000500000-5"

_BID_M284 = {
    "b002.12.18": 928401,
    "b002.12": 928402,
    "b002.18": 928403,
    "k700.1.2": 928404,
    "x503.sp": 928405,
    "x504.sp": 928406,
}

_KIT_DG115 = "dg115.sp+a003.sp+a004.sp"
_SKUS_M284 = {
    "a003.sp+a004.sp",  # duas peças iguais
    "dg115.sp+a003.sp",  # duas diferentes
    _KIT_DG115,  # três, duas iguais (o exemplo do pedido)
    "a019.sp+a020.sp",  # o kit com a019 e a020
    "a003.sp+a022.sp+a023.sp+a024.sp",  # maiúscula e espaço (Importação e a própria)
    "a022.sp+a003.sp",  # a escrita da 1ª peça
    "x501.sp+dg115.sp+a003.sp",  # peça sem DUIMP no começo
    "dg115.sp+x501.sp+a003.sp",  # no meio
    "dg115.sp+a003.sp+x501.sp",  # no fim
    "x501.sp+x502.sp",  # nenhuma peça com DUIMP
    "x601+x602",  # nenhuma peça com DUIMP, o kit inteiro na Importação
    "k700.1.2",  # sem "+", peças sem DUIMP: o kit pelo código antes do ponto
    "dg115.sp+a019.sp",  # DUIMP própria do kit
    "b005.12.20",  # kit que não abre em peças
    "b002.12.18",  # kit de malas: todas iguais
}


@pytest_asyncio.fixture
async def cena_m284(db: AsyncSession, admin: User):
    from sqlalchemy import delete

    from app.models import BlingKitComponent, ProdutoRegra

    await _semear_tags_m277(db)
    await _arvore(db)  # nenhum segmento com texto: a peça x5.. não tem DUIMP nenhuma
    imp = lambda sku, duimp, cat="celular": ImportProduct(  # noqa: E731
        categoria=cat, sku=sku, custo_bling=Decimal("0"), duimp=duimp
    )
    kit = lambda sku, **kw: _produto(admin, sku, formato="E", **kw)  # noqa: E731
    bid = _BID_M284
    db.add_all([
        *(
            _produto(admin, s)
            for s in (
                "dg115.sp", "a003.sp", "a004.sp", "a019.sp", "a020.sp", "a022.sp", "a023.sp",
                "a024.sp", "x501.sp", "x502.sp",
            )
        ),
        *(_produto(admin, s, bling_product_id=bid[s]) for s in ("b002.12", "b002.18")),
        *(_produto(admin, s, bling_product_id=bid[s]) for s in ("x503.sp", "x504.sp")),
        kit(_KIT_DG115),
        kit("a019.sp+a020.sp"),
        kit("a003.sp+a022.sp"),
        kit("dg115.sp+a019.sp"),
        kit("b002.12.18", bling_product_id=bid["b002.12.18"]),
        kit("k700.1.2", bling_product_id=bid["k700.1.2"]),
        kit("b005.12.20"),
        imp("dg115.sp", _D_DG115),
        imp("a003.sp", _D_A003),
        imp("a004.sp", _D_A003),
        imp("a019.sp", _D_A019),
        imp("a020.sp", _D_A020),
        imp("a022.sp", _D_A003_MAIUSC),
        imp("a023.sp", _D_A003_ESPACO),
        imp("b002.12", _D_MALA, "mala"),
        imp("b002.18", _D_MALA, "mala"),
        imp("x601+x602", _D_X600),
        imp("k700.9", _D_K700),
        imp("b005.12", _D_B005, "mala"),
        ProdutoRegra(sku_base="a024", duimp_padrao=_D_A003_PROPRIA),
        ProdutoRegra(sku_base="dg115+a019", duimp_padrao=_D_KIT_PROPRIO),
        *(
            BlingKitComponent(kit_bling_product_id=bid[k], component_bling_product_id=bid[p])
            for k, p in (
                ("b002.12.18", "b002.12"), ("b002.12.18", "b002.18"),
                ("k700.1.2", "x503.sp"), ("k700.1.2", "x504.sp"),
            )
        ),
    ])
    await db.commit()
    yield
    await db.rollback()
    await db.execute(
        delete(BlingKitComponent).where(
            BlingKitComponent.kit_bling_product_id.in_(list(_BID_M284.values()))
        )
    )
    await db.commit()


def test_m284_juntar_pecas_e_itens():
    """A junção, sem banco: igual (maiúscula e espaço) uma vez, escrita como na 1ª;
    diferentes com ", "; vazio não deixa vírgula; os itens do pedido com " | " e
    nenhuma DUIMP duas vezes. Sem a "Kit pelas peças", a junção de antes."""
    assert g._chave_duimp(" Produto  importado DUIMP 26BR1-2 ") == "produto importado duimp 26br1-2"
    assert g._juntar_pecas(["A", None, "", " a ", "B", "  b", "A"]) == "A, B"
    pecas = g._juntar_pecas(["", "A", None, "B"])
    assert isinstance(pecas, g.DuimpDasPecas) and pecas.partes == ("A", "B")
    assert pecas == "A, B" and str(pecas) == "A, B" and type(str(pecas)) is str
    assert g._juntar_pecas([None, " ", ""]) is None
    # cada uma inteira, como está guardada (só sem os espaços das pontas)
    assert g._juntar_pecas([" x  y 1 ", "X Y 1", "z, w 2"]) == "x  y 1, z, w 2"

    kit_ab, kit_bc = g.DuimpDasPecas(["A", "B"]), g.DuimpDasPecas(["b", "C"])
    pelas = g.REGRA_KIT_PELAS_PECAS
    assert g.juntar_itens([kit_ab, "A"], pelas) == "A, B"
    assert g.juntar_itens(["a", kit_ab], pelas) == "a | B"
    assert g.juntar_itens([kit_ab, kit_bc, None, "C"], pelas) == "A, B | C"
    assert g.juntar_itens(["A | B", "b", "C"], pelas) == "A | B | C"
    assert g.juntar_itens([None, ""], pelas) is None
    # sem a "Kit pelas peças": _juntar_duimps, letra por letra
    for regra in (g.REGRA_DE_ANTES, g.REGRA_PRODUTO_PRIMEIRO, g.RegraDuimp(kit_pelas_pecas=True)):
        assert g.juntar_itens(["A | B", "a", "B", "C"], regra) == "A | B | a | C"
        assert g.juntar_itens([kit_ab, "A"], regra) == "A, B | A"


# O que a nota leva de cada kit (texto, de onde vem): hoje e com as duas chaves.
_M284_HOJE = {
    "a003.sp+a004.sp": (_D_A003, "Importação"),
    "dg115.sp+a003.sp": (f"{_D_DG115} | {_D_A003}", "Importação"),
    _KIT_DG115: (f"{_D_DG115} | {_D_A003}", "Importação"),
    "a019.sp+a020.sp": (f"{_D_A019} | {_D_A020}", "Importação"),
    # hoje a igual só não repete letra por letra; a a024 (sem Importação) não leva a própria
    "a003.sp+a022.sp+a023.sp+a024.sp": (
        f"{_D_A003} | {_D_A003_MAIUSC} | {_D_A003_ESPACO}", "Importação"
    ),
    "a022.sp+a003.sp": (f"{_D_A003_MAIUSC} | {_D_A003}", "Importação"),
    "x501.sp+dg115.sp+a003.sp": (f"{_D_DG115} | {_D_A003}", "Importação"),
    "dg115.sp+x501.sp+a003.sp": (f"{_D_DG115} | {_D_A003}", "Importação"),
    "dg115.sp+a003.sp+x501.sp": (f"{_D_DG115} | {_D_A003}", "Importação"),
    "x601+x602": (_D_X600, "Importação"),
    "k700.1.2": (_D_K700, "Importação"),
    "dg115.sp+a019.sp": (f"{_D_DG115} | {_D_A019}", "Importação"),
    "b005.12.20": (_D_B005, "Importação"),
    "b002.12.18": (_D_MALA, "Importação"),
}
_M284_PELAS_PECAS = {
    **_M284_HOJE,
    "dg115.sp+a003.sp": (f"{_D_DG115}, {_D_A003}", "Importação"),
    # o exemplo do pedido: a do a003 e a004 uma vez só
    _KIT_DG115: (f"{_D_DG115}, {_D_A003}", "Importação"),
    "a019.sp+a020.sp": (f"{_D_A019}, {_D_A020}", "Importação"),
    # maiúscula e espaço não contam: uma vez, escrita como na 1ª peça (a a024, pela própria)
    "a003.sp+a022.sp+a023.sp+a024.sp": (_D_A003, "Peças"),
    "a022.sp+a003.sp": (_D_A003_MAIUSC, "Importação"),
    # peça sem DUIMP no começo, no meio e no fim: sem vírgula sobrando
    "x501.sp+dg115.sp+a003.sp": (f"{_D_DG115}, {_D_A003}", "Importação"),
    "dg115.sp+x501.sp+a003.sp": (f"{_D_DG115}, {_D_A003}", "Importação"),
    "dg115.sp+a003.sp+x501.sp": (f"{_D_DG115}, {_D_A003}", "Importação"),
    # a DUIMP própria do kit continua valendo a dele
    "dg115.sp+a019.sp": (_D_KIT_PROPRIO, "Kit"),
}


async def test_m284_kit_pelas_pecas_com_virgula(db: AsyncSession, cena_m284, chaves):
    hoje = await g.duimp_com_origem(db, _SKUS_M284, g.REGRA_DE_ANTES)
    assert hoje == _M284_HOJE
    # nenhuma peça com DUIMP e sem nada no kit: fica de fora, hoje e depois
    assert "x501.sp+x502.sp" not in hoje
    depois = await g.duimp_com_origem(db, _SKUS_M284, g.REGRA_KIT_PELAS_PECAS)
    assert depois == _M284_PELAS_PECAS
    # o kit montado pelas peças guarda as DUIMPs delas (para o pedido não repetir)
    assert depois[_KIT_DG115][0].partes == (_D_DG115, _D_A003)
    assert ", ," not in str(depois) and " | " not in depois[_KIT_DG115][0]
    # só a 1ª chave: o kit como hoje (" | "), menos o que tem a própria
    assert await g.duimp_com_origem(db, _SKUS_M284, g.REGRA_PRODUTO_PRIMEIRO) == {
        **_M284_HOJE,
        "dg115.sp+a019.sp": (_D_KIT_PROPRIO, "Kit"),
    }
    # as chaves desligadas (como nascem) e a 2ª sozinha: letra por letra como hoje
    para_nota = {s: t for s, (t, _o) in _M284_HOJE.items()}
    assert await g._duimp_por_sku(db, _SKUS_M284) == para_nota
    chaves(kit_pelas_pecas=True)
    assert await g._duimp_por_sku(db, _SKUS_M284) == para_nota
    chaves(produto_primeiro=True, kit_pelas_pecas=True)
    assert await g._duimp_por_sku(db, _SKUS_M284) == {
        s: t for s, (t, _o) in _M284_PELAS_PECAS.items()
    }


async def test_m284_cinza_do_cadastro_e_o_texto_da_nota(db: AsyncSession, cena_m284, chaves):
    """O cinza do cadastro mostra o mesmo texto que a nota usa com a caixa em branco; nada é
    gravado no produto nem na Importação."""
    from sqlalchemy import func, select

    from app.models import ProdutoRegra

    async def contagem() -> tuple:
        return tuple([
            (await db.execute(select(func.count()).select_from(t))).scalar_one()
            for t in (ProdutoRegra, ImportProduct)
        ])

    antes = await contagem()
    chaves(produto_primeiro=True, kit_pelas_pecas=True)
    nota = await g._duimp_por_sku(db, _SKUS_M284)
    for sku in sorted(_SKUS_M284 - {"dg115.sp+a019.sp"}):
        cad = await g.duimp_do_cadastro(db, sku)
        assert (cad.herdada, cad.importacao) == (nota.get(sku), None), sku
        assert cad.herdada is None or type(cad.herdada) is str
    # o kit com a própria: o cinza é o das peças (o que vale com a caixa em branco)
    assert await g.duimp_do_cadastro(db, "dg115.sp+a019.sp") == g.DuimpCadastro(
        f"{_D_DG115}, {_D_A019}", None
    )
    assert (await g.duimp_do_cadastro(db, _KIT_DG115)).origem == "Importação"
    assert await contagem() == antes


async def test_m284_pedido_com_dois_itens_nota_e_etiqueta(
    db: AsyncSession, admin: User, cena_m284, chaves
):
    """Um item = um texto; os itens com " | " como antes, e nenhuma DUIMP sai duas vezes. A
    etiqueta leva o mesmo texto da nota. Desligadas (e só com a 1ª): letra por letra como hoje."""
    from app.routers import nf as nf_router

    await _faturador_e_loja(db, admin, loja="950284")
    pedidos = {
        "85284": [_KIT_DG115, "a003.sp"],
        "85285": ["a019.sp", "dg115.sp+a019.sp+a020.sp"],
        "85286": ["a003.sp", "a022.sp"],
        "85287": ["b002.12.18", "b002.12.18"],
    }
    for numero, skus in pedidos.items():
        db.add_all(_pedido(numero, "950284", skus))
    await db.commit()
    hoje = {
        "85284": f"{_D_DG115} | {_D_A003}",
        "85285": f"{_D_A019} | {_D_DG115} | {_D_A020}",
        "85286": f"{_D_A003} | {_D_A003_MAIUSC}",
        "85287": _D_MALA,
    }
    pelas_pecas = {
        "85284": f"{_D_DG115}, {_D_A003}",
        # a do a019 já saiu no 1º item: o kit leva só as dele que faltam
        "85285": f"{_D_A019} | {_D_DG115}, {_D_A020}",
        "85286": _D_A003,
        "85287": _D_MALA,
    }

    async def conferir(esperado: dict) -> None:
        for numero, texto in esperado.items():
            assert await _observacao(db, numero) == texto, numero
            assert await nf_router._duimp_do_pedido(db, numero) == texto, numero

    await conferir(hoje)
    chaves(produto_primeiro=True)
    await conferir(hoje)
    chaves(produto_primeiro=True, kit_pelas_pecas=True)
    await conferir(pelas_pecas)
    chaves()  # desligar volta ao de hoje na hora
    await conferir(hoje)


async def test_m284_limite_da_observacao_nunca_corta_numero(
    db: AsyncSession, admin: User, cena_m284, chaves, monkeypatch
):
    """Passou do limite da observação no destino: saem só as DUIMPs inteiras que cabem (a
    última primeiro), o pedido sai e a emissão avisa. O "Pedido" do ML conta. Desligadas: a
    observação inteira, como hoje, sem aviso."""
    fat = await _faturador_e_loja(db, admin, loja="950288")
    db.add(StoreInfo(user_id=admin.id, platform="ml", account_name="ml284",
                     bling_store_id="950289", nf_faturador_id=fat.id))
    db.add_all(_pedido("85288", "950288", ["dg115.sp+a003.sp", "a019.sp"]))
    ml = _pedido("85289", "950289", ["dg115.sp+a003.sp"])
    for linha in ml:
        linha.numeroloja = "2000012345678901"
    db.add_all(ml)
    await db.commit()
    inteira = f"{_D_DG115}, {_D_A003} | {_D_A019}"

    async def gerar(numero: str) -> tuple[str, list]:
        res = await g.gerar_por_faturador(db, [numero])
        linhas = list(csv.reader(
            io.StringIO(res.blocos[0].planilha.decode("utf-8-sig")), delimiter=";"
        ))
        return linhas[1][linhas[0].index("Observações")], res.avisos

    # o limite de verdade: 5.000 letras do destino menos 500 para o texto do Bling
    assert (g.LIMITE_OBSERVACAO_DESTINO, g.LIMITE_OBSERVACAO) == (5000, 4500)
    chaves(produto_primeiro=True, kit_pelas_pecas=True)
    assert await gerar("85288") == (inteira, [])

    monkeypatch.setattr(g, "LIMITE_OBSERVACAO", len(inteira) - 1)
    assert await gerar("85288") == (
        f"{_D_DG115}, {_D_A003}",
        [g.PedidoPulado(
            "85288",
            f"a DUIMP não coube inteira na observação da nota (até {len(inteira) - 1} letras):"
            " 1 DUIMP(s) ficaram de fora, sem cortar número",
        )],
    )
    monkeypatch.setattr(g, "LIMITE_OBSERVACAO", len(_D_DG115) + 1)
    obs, avisos = await gerar("85288")
    assert obs == _D_DG115 and [a.numero for a in avisos] == ["85288"]
    assert "2 DUIMP(s) ficaram de fora" in avisos[0].motivo
    # nenhuma cabe: a nota sai sem a DUIMP (nunca um pedaço dela)
    monkeypatch.setattr(g, "LIMITE_OBSERVACAO", 10)
    obs, avisos = await gerar("85288")
    assert obs == "" and "3 DUIMP(s)" in avisos[0].motivo
    # ML: o "Pedido <número>" vai na frente e conta no limite
    com_pedido = f"Pedido 2000012345678901 {_D_DG115}, {_D_A003}"
    monkeypatch.setattr(g, "LIMITE_OBSERVACAO", len(com_pedido))
    assert await gerar("85289") == (com_pedido, [])
    monkeypatch.setattr(g, "LIMITE_OBSERVACAO", len(com_pedido) - 1)
    obs, avisos = await gerar("85289")
    assert obs == f"Pedido 2000012345678901 {_D_DG115}" and len(avisos) == 1
    # desligadas: inteira, como hoje, mesmo passando do limite
    chaves()
    assert await gerar("85288") == (f"{_D_DG115} | {_D_A003} | {_D_A019}", [])

    # Um campo só para os avisos (M-278 junto): o mesmo faturador com "NCM do produto" e os
    # itens sem NCM no produto — os avisos do NCM (na ordem dos itens) e depois o da DUIMP, todos
    # com o número do pedido, no formato dos pulados; o pedido sai.
    fat.ncm_fonte = "produto"
    fat.ncm = "4202.12.10"
    await db.commit()
    chaves(produto_primeiro=True, kit_pelas_pecas=True)
    monkeypatch.setattr(g, "LIMITE_OBSERVACAO", len(inteira) - 1)
    assert await gerar("85288") == (
        f"{_D_DG115}, {_D_A003}",
        [
            g.PedidoPulado("85288", nf_ncm.aviso("dg115.sp+a003.sp", "4202.12.10")),
            g.PedidoPulado("85288", nf_ncm.aviso("a019.sp", "4202.12.10")),
            g.PedidoPulado(
                "85288",
                f"a DUIMP não coube inteira na observação da nota (até {len(inteira) - 1} "
                "letras): 1 DUIMP(s) ficaram de fora, sem cortar número",
            ),
        ],
    )


async def test_m284_conferencia_virgula_so_separador_e_limite(
    db: AsyncSession, cena_m284, chaves, monkeypatch
):
    from openpyxl import load_workbook

    from app.services import nf_duimp_conferencia as conf
    from scripts import nf_duimp_conferencia as comando

    # 21 produtos ativos + os da Importação fora do Estoque (x601+x602, k700.9, b005.12)
    um, dois, *_ = await conf.conferir(db)
    assert um.resumo == "24 produtos conferidos · 23 iguais · 1 diferentes"
    assert [lin.codigo for lin in um.diferentes] == ["dg115.sp+a019.sp"]
    assert [lin.valores() for lin in dois.diferentes] == [
        (
            "a003.sp+a022.sp", "Produto a003.sp+a022.sp",
            f"{_D_A003} | {_D_A003_MAIUSC}", "Importação", _D_A003, "Importação",
        ),
        (
            "a019.sp+a020.sp", "Produto a019.sp+a020.sp",
            f"{_D_A019} | {_D_A020}", "Importação", f"{_D_A019}, {_D_A020}", "Importação",
        ),
        (
            "dg115.sp+a003.sp+a004.sp", "Produto dg115.sp+a003.sp+a004.sp",
            f"{_D_DG115} | {_D_A003}", "Importação", f"{_D_DG115}, {_D_A003}", "Importação",
        ),
        (
            "dg115.sp+a019.sp", "Produto dg115.sp+a019.sp",
            f"{_D_DG115} | {_D_A019}", "Importação", _D_KIT_PROPRIO, "Kit",
        ),
    ]
    # no alto, quantos kits mudam só por trocar " | " por ", " (a019+a020 e o dg115)
    assert dois.so_separador == 2 and um.so_separador is None
    assert dois.resumo == (
        '24 produtos conferidos · 20 iguais · 4 diferentes · 2 kits mudam só por trocar " | "'
        ' por ", "'
    )
    assert not any(lin.passa_do_limite for lin in dois.diferentes)

    # o texto "depois" que não cabe na observação da nota: a linha marcada (em vermelho)
    monkeypatch.setattr(g, "LIMITE_OBSERVACAO", len(f"{_D_A019}, {_D_A020}") - 1)
    um, dois, *_ = await conf.conferir(db)
    marcadas = [lin.codigo for lin in dois.diferentes if lin.passa_do_limite]
    assert marcadas == ["a019.sp+a020.sp", "dg115.sp+a003.sp+a004.sp"]
    limite = g.LIMITE_OBSERVACAO
    assert dois.resumo.endswith(
        f' · 2 kits mudam só por trocar " | " por ", " · 2 não cabem na observação da nota'
        f" ({limite} letras), em vermelho"
    )
    wb = load_workbook(io.BytesIO(conf.planilha([um, dois]).getvalue()))
    ws = wb["Kit pelas peças"]
    assert ws.cell(1, 1).value == dois.resumo
    vermelhas = [
        ws.cell(r, 1).value for r in range(3, ws.max_row + 1)
        if ws.cell(r, 5).fill.fgColor.rgb in ("FFC7CE", "00FFC7CE")
    ]
    assert vermelhas == marcadas
    saida: list[str] = []
    comando.imprimir([um, dois], saida.append)
    assert sum("(não cabe na observação da nota)" in s for s in saida) == 2
    # M-407: com as duas já ligadas, "hoje" segue a regra com as chaves desligadas
    chaves(produto_primeiro=True, kit_pelas_pecas=True)
    assert (await conf.conferir(db))[:2] == [um, dois]


def test_m284_duimp_das_pecas_sobrevive_a_copia_e_ao_pickle():
    """`DuimpDasPecas` é uma str com as partes: copy, deepcopy (dataclasses.asdict) e pickle
    recriam pelas partes, sem embaralhar o texto."""
    import copy
    import dataclasses
    import pickle

    d = g._juntar_pecas(["A 1", "b 2", "a  1"])
    assert d == "A 1, b 2" and d.partes == ("A 1", "b 2")
    copias = [copy.copy(d), copy.deepcopy(d)] + [
        pickle.loads(pickle.dumps(d, protocolo))  # noqa: S301 — o próprio objeto, no teste
        for protocolo in range(pickle.HIGHEST_PROTOCOL + 1)
    ]
    for c in copias:
        assert type(c) is g.DuimpDasPecas and c == "A 1, b 2" and c.partes == ("A 1", "b 2")
        assert g.juntar_itens([c, "B 2"], g.REGRA_KIT_PELAS_PECAS) == "A 1, b 2"
    assert dataclasses.asdict(g.DuimpCadastro(d, None)) == {
        "herdada": "A 1, b 2", "importacao": None, "origem": None
    }


async def test_m284_lista_kit_sem_texto_nas_pecas_fica_com_o_segmento_dele(
    db: AsyncSession, admin: User, chaves, client, auth_as
):
    """Kit sem "+" (abre pela composição) em que nenhuma peça tem DUIMP, mas o segmento do próprio
    kit tem texto: a nota, o cinza e o "tem DUIMP" da lista ficam com o segmento do kit, com as
    chaves desligadas e ligadas (M-284 item 4, "nenhuma peça com DUIMP: como hoje"; M-277 item 4,
    a mesma regra nos quatro)."""
    from sqlalchemy import delete, text

    from app.models import BlingKitComponent
    from tests.conftest import TEST_SCHEMA

    # a lista lê esta tabela (vem de uma migration, fora do create_all): vazia, como na cena_m277
    await db.execute(
        text(
            f'CREATE TABLE IF NOT EXISTS "{TEST_SCHEMA}".pricing_product_variant ('
            " pricing_product_id uuid NOT NULL, segment_id uuid, variant_norm text NOT NULL,"
            " vlen int NOT NULL)"
        )
    )
    await db.execute(text(f'DELETE FROM "{TEST_SCHEMA}".pricing_product_variant'))  # noqa: S608
    seg = await _arvore(db, mala_24=_MSG_24)  # celular sem texto: as peças não têm nada
    bid = {"k984.1.2": 928491, "p984.1": 928492, "p984.2": 928493}
    kit = "k984.1.2"
    db.add_all([
        _produto(admin, kit, seg["mala_24"], formato="E", bling_product_id=bid[kit]),
        *(
            _produto(admin, p, seg["cel_regular"], bling_product_id=bid[p])
            for p in ("p984.1", "p984.2")
        ),
        *(
            BlingKitComponent(kit_bling_product_id=bid[kit], component_bling_product_id=bid[p])
            for p in ("p984.1", "p984.2")
        ),
    ])
    await db.commit()
    auth_as(admin)

    async def tem() -> bool:
        r = await client.post("/api/produto-regras/lista", json={"produtos": [{"sku": kit}]})
        assert r.status_code == 200, r.text
        return r.json()["produtos"][kit]["duimp_tem"]

    try:
        for ligadas in ({}, {"produto_primeiro": True},
                        {"produto_primeiro": True, "kit_pelas_pecas": True}):
            chaves(**ligadas)
            assert await g._duimp_por_sku(db, {kit}) == {kit: _MSG_24}, ligadas
            assert await g.duimp_herdada_da_lista(db, {kit}) == {kit: _MSG_24}, ligadas
            assert (await g.duimp_do_cadastro(db, kit)).herdada == _MSG_24, ligadas
            assert await tem() is True, ligadas
        assert (await g.duimp_do_cadastro(db, kit)).origem == "Segmento"
    finally:
        await db.rollback()
        await db.execute(
            delete(BlingKitComponent).where(
                BlingKitComponent.kit_bling_product_id.in_(list(bid.values()))
            )
        )
        await db.commit()


_TOKEN_M284 = "nf-agent-test-token-m284"  # noqa: S105


async def test_m284_etiqueta_de_verdade_quebra_o_kit_na_virgula(
    db: AsyncSession, admin: User, cena_m284, chaves, client, monkeypatch
):
    """A subida da etiqueta (/agent/etiqueta): com as duas chaves, o kit que não cabe numa linha
    sai em linhas "DUIMP: …" inteiras, dentro da etiqueta, com o mesmo texto da nota; o rodapé
    de picking continua. Desligadas: as linhas de hoje (uma por " | ")."""
    import fitz
    from sqlalchemy import select

    from app.config import get_settings
    from app.models import NfEtiquetaArquivo
    from app.services.nf_etiqueta_picking import ler_picking
    from tests.declaracao_sintetica import etiqueta_shopee

    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN_M284)
    await _faturador_e_loja(db, admin, loja="950290")
    pedidos = {"85290": [_KIT_DG115], "85291": ["a019.sp", "dg115.sp+a019.sp+a020.sp"]}
    for numero, skus in pedidos.items():
        db.add_all(_pedido(numero, "950290", skus))
    await db.commit()

    async def linhas(numero: str) -> list[str]:
        r = await client.post(
            "/api/nf-cadastro/agent/etiqueta",
            data={"pedido_bling": numero},
            files={"file": ("etq.pdf", etiqueta_shopee(), "application/pdf")},
            headers={"X-Agent-Token": _TOKEN_M284},
        )
        assert r.status_code == 200, r.text
        db.expire_all()
        blob = (
            await db.execute(
                select(NfEtiquetaArquivo.blob).where(NfEtiquetaArquivo.pedido_bling == numero)
            )
        ).scalar_one()
        assert ler_picking(blob) is not None, numero  # o rodapé de picking continua
        page = fitz.open(stream=blob, filetype="pdf")[0]
        spans = sorted(
            (
                s
                for b in page.get_text("dict")["blocks"]
                for ln in b.get("lines", [])
                for s in ln["spans"]
                if s["text"].startswith("DUIMP")
            ),
            key=lambda s: s["origin"][1],
        )
        assert all(s["bbox"][2] <= page.rect.width - 5 for s in spans), numero
        return [s["text"] for s in spans]

    hoje = {
        "85290": [f"DUIMP: {_D_DG115}", f"DUIMP: {_D_A003}"],
        "85291": [f"DUIMP: {_D_A019}", f"DUIMP: {_D_DG115}", f"DUIMP: {_D_A020}"],
    }
    for numero, esperado in hoje.items():
        assert await linhas(numero) == esperado, numero
    chaves(produto_primeiro=True, kit_pelas_pecas=True)
    # a nota leva o texto com ", " (85290: "dg115…, a003…"); a etiqueta, as mesmas DUIMPs
    # inteiras, uma por linha (o kit não cabe numa linha só)
    assert await nf_router_duimp(db, "85290") == f"{_D_DG115}, {_D_A003}"
    assert await nf_router_duimp(db, "85291") == f"{_D_A019} | {_D_DG115}, {_D_A020}"
    for numero, esperado in hoje.items():
        assert await linhas(numero) == esperado, numero


async def nf_router_duimp(db: AsyncSession, numero: str) -> str | None:
    from app.routers import nf as nf_router

    texto = await nf_router._duimp_do_pedido(db, numero)
    assert texto == await _observacao(db, numero)  # etiqueta igual à nota
    return texto


async def test_m284_aviso_chega_na_planilha_avulsa_e_no_enfileirar(
    db: AsyncSession, admin: User, cena_m284, chaves, client, auth_as, monkeypatch
):
    """M-284, item 8: o aviso da DUIMP que não coube vai por onde já vão os pulados — os
    cabeçalhos da planilha avulsa e a resposta do Enfileirar. Sem aviso (as chaves desligadas,
    como nascem), os cabeçalhos são os de antes e `avisos` vem vazio."""
    import base64
    import json

    from app.routers import nf as nf_router

    await _faturador_e_loja(db, admin, loja="950292")
    db.add_all(_pedido("85292", "950292", ["dg115.sp+a003.sp", "a019.sp"]))
    db.add_all(_pedido("85293", "950292", ["dg115.sp+a003.sp", "a019.sp"]))
    await db.commit()
    auth_as(admin)
    expostos = (
        "Content-Disposition, X-Pedidos-Ok, X-Pedidos-Pulados, X-Pedidos-Pulados-Detalhe"
    )

    async def planilha():
        r = await client.post(
            "/api/nf-cadastro/faturamento/gerar-planilha", json={"numeros": ["85292"]}
        )
        assert r.status_code == 200, r.text
        return r.headers

    h = await planilha()
    assert "X-Pedidos-Avisos" not in h and h["Access-Control-Expose-Headers"] == expostos
    chaves(produto_primeiro=True, kit_pelas_pecas=True)
    inteira = f"{_D_DG115}, {_D_A003} | {_D_A019}"
    monkeypatch.setattr(g, "LIMITE_OBSERVACAO", len(inteira) - 1)
    motivo = (
        f"a DUIMP não coube inteira na observação da nota (até {len(inteira) - 1} letras):"
        " 1 DUIMP(s) ficaram de fora, sem cortar número"
    )
    h = await planilha()
    assert h["X-Pedidos-Ok"] == "1" and h["X-Pedidos-Avisos"] == "1"
    assert json.loads(base64.b64decode(h["X-Pedidos-Avisos-Detalhe"])) == [
        {"numero": "85292", "motivo": motivo}
    ]
    assert h["Access-Control-Expose-Headers"] == (
        f"{expostos}, X-Pedidos-Avisos, X-Pedidos-Avisos-Detalhe"
    )

    # Enfileirar: sem a prioridade e a conferência de estoque (falam com o Bling)
    async def _sem_prioridade(_session, _numeros):
        return {}

    async def _sem_conferencia(_session, _numeros, **_kw):
        return nf_router._nada()

    monkeypatch.setattr(nf_router, "aplicar_prioridade_estoque", _sem_prioridade)
    monkeypatch.setattr(nf_router, "_sem_estoque_fifo", _sem_conferencia)
    r = await client.post("/api/nf-cadastro/faturamento/enfileirar", json={"numeros": ["85293"]})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["pedidos_ok"] == 1 and corpo["pulados"] == []
    assert corpo["avisos"] == [{"numero": "85293", "motivo": motivo}]
    chaves()
    monkeypatch.setattr(g, "LIMITE_OBSERVACAO", 4500)
    r = await client.post("/api/nf-cadastro/faturamento/enfileirar", json={"numeros": ["85292"]})
    assert r.status_code == 200, r.text
    assert r.json()["avisos"] == []
