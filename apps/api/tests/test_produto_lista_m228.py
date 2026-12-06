"""M-228 (02/12/2026): a lista do Produtos 2 (POST /api/produto-regras/lista) traz a Garantia, a
DUIMP padrão e as medidas do Anúncio de todos os produtos; o state do ERP local traz as medidas
Real.

- `garantia_meses`: a da linha da Tabela de Preços que a tela manda (12, 0 continua 0, sem prazo e
  sem linha = None).
- `duimp_tem`: igual ao cadastro (GET /{sku}: `duimp_padrao` ou `duimp_herdada` com texto). A
  própria (`duimp_padrao`); a herdada (a da categoria de venda, `_texto_segmento_por_sku`, numa
  chamada só);
  no kit, basta uma peça ter a herdada, e a própria da peça não vale; a da Importação nunca conta;
  código com maiúscula (zABS-07) acha o mesmo.
- As medidas do Anúncio, cheias, em parte e vazias (None), como o GET.
- Número FIXO de consultas (5 e 2.800 códigos), a mesma permissão (403 sem ela).
- Se só a leitura da DUIMP herdada falhar, a lista responde assim mesmo (savepoint): `duimp_tem` =
  None em quem não tem a própria, e o erro vai para o registro.
- O state do ERP local: `length_cm`, `width_cm`, `height_cm` e `gross_weight_kg` no produto leve,
  com o mesmo valor e formato do /full.
Só dados FALSOS; nenhuma rede.
"""

# ruff: noqa: S608
from __future__ import annotations

import json
import time
from decimal import Decimal
from types import SimpleNamespace

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.testing import capture_logs

import app.db as _db
from app.config import get_settings
from app.models import (
    ImportProduct,
    PricingProduct,
    Product,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    Segment,
    UserRole,
)
from app.models.produto_cadastro import CHAVE_TAG_ENVIO
from app.models.produto_regras import MEDIDAS_ANUNCIO
from app.services import nf_emissao_gerar as nf
from tests.conftest import TEST_SCHEMA


@pytest.fixture(autouse=True)
def _duimp_com_a_importacao(monkeypatch: pytest.MonkeyPatch) -> None:
    """M-516 (06/12/2026): a "Só o produto" (NF_DUIMP_SO_PRODUTO) passou a nascer ligada. Este
    módulo foi escrito com a regra de antes (a DUIMP da Importação primeiro) e desliga a chave só
    nele (o teste que liga, liga por cima); o padrão novo e a volta estão em
    test_nf_duimp_so_produto_m406."""
    monkeypatch.setattr(get_settings(), "nf_duimp_so_produto", False)


REGRAS = "/api/produto-regras"
TAGS = (".cd", ".ci", ".pi", ".ra", ".sa", ".sp")
MEDIDAS = tuple(MEDIDAS_ANUNCIO)

_DUIMP_REGULAR = "celular importado pela duimp 26BR0003333333-3"
_DUIMP_ACESS = "acessorio importado pela duimp 26BR0004444444-4"
_DUIMP_IMPORT = "produto importado pela duimp 26BR0001398015-8"


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user):
    """Celular (sem texto) com Regular e Acessórios (com DUIMP padrão) e Mala (sem texto); dg004,
    dg019 e zabs-07 no Regular, a020 nos Acessórios; x555…x701 sem segmento (nada herdado). Três
    linhas da Tabela de Preços: garantia 12, 0 e sem prazo."""
    admin = await make_user(role=UserRole.ADMIN)
    leitor = await make_user(permissions={"tabela_precos_produtos": {"view": True}})
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    db.add(tag)
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tag.id, nome=t) for t in TAGS)
    celular = Segment(name="Celular", slug="celular", sort_order=0)
    mala = Segment(name="Mala", slug="mala", sort_order=1)
    db.add_all([celular, mala])
    await db.flush()
    regular = Segment(
        name="Regular",
        slug="regular",
        parent_id=celular.id,
        sort_order=2,
        duimp_padrao=_DUIMP_REGULAR,
    )
    acess = Segment(
        name="Acessórios",
        slug="acessorios",
        parent_id=celular.id,
        sort_order=0,
        duimp_padrao=_DUIMP_ACESS,
    )
    db.add_all([regular, acess])
    await db.flush()
    db.add_all(
        [
            Product(user_id=admin.id, sku="dg004.sp", name="Uranyx", segment_id=regular.id),
            Product(user_id=admin.id, sku="dg019.sp", name="Uranyx", segment_id=regular.id),
            Product(user_id=admin.id, sku="zabs-07", name="Usado", segment_id=regular.id),
            Product(user_id=admin.id, sku="a020.sp", name="Fone", segment_id=acess.id),
        ]
    )

    def _linha(sku: str, meses: int | None) -> PricingProduct:
        return PricingProduct(
            user_id=admin.id,
            sku=sku,
            name=f"Linha {sku}",
            segment_id=regular.id,
            garantia_meses=meses,
        )

    l12, l0, lsem = _linha("dg004", 12), _linha("dg019", 0), _linha("dg020", None)
    db.add_all([l12, l0, lsem])
    db.add_all(
        [
            # Anúncio cheio no kit (20 × 15 × 8 cm, 0,5 kg) e em parte no outro.
            ProdutoRegra(
                sku_base="dg004+a020",
                comprimento_anuncio_cm=Decimal("20"),
                largura_anuncio_cm=Decimal("15"),
                altura_anuncio_cm=Decimal("8"),
                peso_anuncio_kg=Decimal("0.5"),
            ),
            ProdutoRegra(sku_base="dg004+x555", comprimento_anuncio_cm=Decimal("30")),
            # A própria da peça (vale vendida sozinha, não no kit) e a própria de um kit.
            ProdutoRegra(sku_base="x555", duimp_padrao="peca pela duimp P"),
            ProdutoRegra(sku_base="x557+x558", duimp_padrao="kit pela duimp K"),
            # Só a da Importação: não conta.
            ImportProduct(
                categoria="celular", sku="x701.sp", custo_bling=Decimal("0"), duimp=_DUIMP_IMPORT
            ),
        ]
    )
    await db.commit()
    # A margem herdada (margens_herdadas) lê esta tabela; vazia, todos ficam com o padrão.
    await db.execute(
        text(
            f'CREATE TABLE IF NOT EXISTS "{TEST_SCHEMA}".pricing_product_variant ('
            " pricing_product_id uuid NOT NULL, segment_id uuid, variant_norm text NOT NULL,"
            " vlen int NOT NULL)"
        )
    )
    await db.execute(text(f'DELETE FROM "{TEST_SCHEMA}".pricing_product_variant'))
    await db.commit()
    yield SimpleNamespace(admin=admin, leitor=leitor, l12=l12, l0=l0, lsem=lsem)
    await db.execute(text(f'DELETE FROM "{TEST_SCHEMA}".pricing_product_variant'))
    await db.commit()


def _itens(cena) -> list[dict]:
    return [
        {"sku": "dg004.sp+a020.sp", "linha": str(cena.l12.id)},  # kit, herdada nas duas peças
        {"sku": "dg004.sp+x555.sp", "linha": str(cena.l0.id)},  # kit, herdada numa peça
        {"sku": "dg019.sp", "linha": str(cena.lsem.id)},  # só a herdada; linha sem prazo
        {"sku": "x555.sp+x556.sp"},  # kit sem herdada; a própria da peça não vale
        {"sku": "x557.sp+x558.sp"},  # kit com a própria dele
        {"sku": "x555.sp"},  # a própria
        {"sku": "x701.sp"},  # só a da Importação
        {"sku": "zABS-07"},  # maiúscula: herdada pelo código em minúsculas
        {"sku": "z2824"},  # avulso sem linha: nada
    ]


async def _lista(client: AsyncClient, itens: list[dict]):
    return await client.post(f"{REGRAS}/lista", json={"produtos": itens})


async def test_lista_traz_garantia_duimp_e_anuncio_iguais_ao_cadastro(client, auth_as, cena):
    auth_as(cena.admin)
    itens = _itens(cena)
    r = await _lista(client, itens)
    assert r.status_code == 200, r.text
    p = r.json()["produtos"]
    assert {s: p[s]["garantia_meses"] for s in p} == {
        "dg004.sp+a020.sp": 12,
        "dg004.sp+x555.sp": 0,  # 0 continua 0
        "dg019.sp": None,  # linha sem prazo
        "x555.sp+x556.sp": None,  # sem linha
        "x557.sp+x558.sp": None,
        "x555.sp": None,
        "x701.sp": None,
        "zABS-07": None,
        "z2824": None,
    }
    assert {s: p[s]["duimp_tem"] for s in p} == {
        "dg004.sp+a020.sp": True,
        "dg004.sp+x555.sp": True,
        "dg019.sp": True,
        "x555.sp+x556.sp": False,
        "x557.sp+x558.sp": True,
        "x555.sp": True,
        "x701.sp": False,
        "zABS-07": True,
        "z2824": False,
    }
    assert {c: p["dg004.sp+a020.sp"][c] for c in MEDIDAS} == {
        "comprimento_anuncio_cm": 20.0,
        "largura_anuncio_cm": 15.0,
        "altura_anuncio_cm": 8.0,
        "peso_anuncio_kg": 0.5,
    }
    assert {c: p["dg004.sp+x555.sp"][c] for c in MEDIDAS} == {
        "comprimento_anuncio_cm": 30.0,
        "largura_anuncio_cm": None,
        "altura_anuncio_cm": None,
        "peso_anuncio_kg": None,
    }
    assert all(p["z2824"][c] is None for c in MEDIDAS)
    # Igual ao GET de um produto (o cadastro), um a um.
    for item in itens:
        um = (
            await client.get(
                f"{REGRAS}/{item['sku']}",
                params={k: v for k, v in item.items() if k != "sku" and v},
            )
        ).json()
        da_lista = p[item["sku"]]
        assert da_lista["duimp_tem"] == bool(um["duimp_padrao"] or um["duimp_herdada"]), item
        assert da_lista["garantia_meses"] == (um["linha"] or {}).get("garantia_meses"), item
        for c in MEDIDAS:
            assert da_lista[c] == um[c], (item, c)
    # O que a lista já devolvia continua lá.
    assert p["dg004.sp+a020.sp"]["sku_base"] == "dg004+a020"
    assert p["dg004.sp+a020.sp"]["tem_linha"] is True


class _Contador:
    """Conta os comandos SQL mandados ao banco durante o bloco."""

    def __init__(self) -> None:
        self.n = 0

    def __enter__(self):
        event.listen(_db.engine.sync_engine, "before_cursor_execute", self._conta)
        return self

    def __exit__(self, *exc):
        event.remove(_db.engine.sync_engine, "before_cursor_execute", self._conta)

    def _conta(self, *args, **kwargs) -> None:
        self.n += 1


async def test_lista_faz_as_mesmas_consultas_com_5_e_com_2800_codigos(client, auth_as, cena):
    auth_as(cena.admin)

    def produtos(n: int) -> list[dict]:
        out = [{"sku": "dg004.sp+a020.sp", "linha": str(cena.l12.id)}]
        for i in range(n - 1):
            sku = f"dg{i:04d}.sp" if i % 2 else f"dg{i:04d}.sp+a020.sp"
            out.append({"sku": sku})
        return out

    contagens = []
    for n in (5, 2800):
        with _Contador() as c:
            inicio = time.perf_counter()
            r = await _lista(client, produtos(n))
            gasto = time.perf_counter() - inicio
        assert r.status_code == 200 and len(r.json()["produtos"]) == n
        lidos = r.json()["produtos"]
        # O kit com o a020 herda dos Acessórios; o dgXXXX avulso (sem segmento) não tem DUIMP.
        assert all(v["duimp_tem"] is ("+" in s) for s, v in lidos.items()), n
        contagens.append(c.n)
        print(
            f"M-228 /lista com {n} códigos: {gasto:.3f} s, {len(r.content)} bytes, "
            f"{c.n} comandos SQL"
        )
    assert 0 < contagens[0] == contagens[1], contagens


async def test_lista_pede_a_mesma_permissao(client, auth_as, cena, make_user):
    sem = await make_user(permissions={"cadastro_produtos": {"view": True}})
    auth_as(sem)
    assert (await _lista(client, [{"sku": "dg019.sp"}])).status_code == 403
    auth_as(cena.leitor)
    r = await _lista(client, [{"sku": "dg019.sp", "linha": str(cena.l0.id)}])
    assert r.status_code == 200, r.text
    um = r.json()["produtos"]["dg019.sp"]
    assert (um["garantia_meses"], um["duimp_tem"]) == (0, True)


async def test_falha_na_duimp_herdada_nao_derruba_a_lista(client, auth_as, cena, monkeypatch):
    """A leitura falha DENTRO do banco (tabela que não existe): sem o savepoint, as leituras
    seguintes da lista (a margem herdada…) cairiam também."""
    auth_as(cena.admin)

    async def falha(session, skus):
        await session.execute(text("SELECT 1 FROM tabela_que_nao_existe_m228"))
        raise AssertionError("não chega aqui")

    monkeypatch.setattr(nf, "_texto_segmento_por_sku", falha)
    with capture_logs() as logs:
        r = await _lista(client, _itens(cena))
    assert r.status_code == 200, r.text
    p = r.json()["produtos"]
    assert {s: p[s]["duimp_tem"] for s in p} == {
        "dg004.sp+a020.sp": None,
        "dg004.sp+x555.sp": None,
        "dg019.sp": None,
        "x555.sp+x556.sp": None,
        "x557.sp+x558.sp": True,  # a própria do kit
        "x555.sp": True,  # a própria
        "x701.sp": None,
        "zABS-07": None,
        "z2824": None,
    }
    # O resto continua vindo.
    assert p["dg004.sp+a020.sp"]["garantia_meses"] == 12
    assert p["dg004.sp+a020.sp"]["comprimento_anuncio_cm"] == 20.0
    # M-537 (06/12/2026): a chave da margem herdada continua vindo, sempre vazia.
    assert "margem_min_herdada" in p["z2824"] and p["z2824"]["margem_min_herdada"] is None
    assert p["z2824"]["sku_base"] == "z2824"
    assert [e for e in logs if e["event"] == "produto_lista_duimp_herdada_falhou"]


def test_state_do_erp_local_traz_as_medidas_real_como_o_full(tmp_path):
    from app.erp_local.api import light_product
    from app.erp_local.core import LocalERP

    erp = LocalERP(tmp_path / "m228.sqlite3")
    erp.command("seed", "demo.seed", {})
    erp.command(
        "m228-medidas",
        "product.update",
        {
            "sku": "demo.aparelho",
            "version": 0,
            "data": {
                "length_cm": "20.000",
                "width_cm": "15.000",
                "height_cm": "8.000",
                "gross_weight_kg": "0.500",
                "stock_min": "2",
            },
        },
    )
    leve = light_product(
        next(p for p in erp.snapshot()["products"] if p["sku"] == "demo.aparelho")
    )
    cheio = erp.snapshot(skus=["demo.aparelho"])["products"][0]
    medidas = ("length_cm", "width_cm", "height_cm", "gross_weight_kg")
    assert {k: leve["details"][k] for k in medidas} == {k: cheio["details"][k] for k in medidas}
    assert {k: leve["details"][k] for k in medidas} == {
        "length_cm": "20.000",
        "width_cm": "15.000",
        "height_cm": "8.000",
        "gross_weight_kg": "0.500",
    }
    # M-488: o stock_min (e os outros 22) saiu do cadastro; o que veio no salvar é ignorado e não
    # volta. O que não é da lista não entra; o vazio não vai.
    assert "stock_min" not in leve["details"] and "stock_min" not in cheio["details"]
    assert "net_weight_kg" not in leve["details"] and "description" not in leve["details"]
    fone = light_product(next(p for p in erp.snapshot()["products"] if p["sku"] == "demo.fone"))
    assert not any(k in fone["details"] for k in medidas)
    # Os detalhes do produto leve vão em JSON como estão (texto).
    assert json.loads(json.dumps(leve["details"])) == leve["details"]
