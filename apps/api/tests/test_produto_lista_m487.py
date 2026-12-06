"""M-487 (05/12/2026): o Excel do Produtos 2 leva todos os campos da ficha; a lista (POST
/api/produto-regras/lista) passa a trazer o que só vinha no GET de um produto.

- `ean_efetivo`, `ncm`, `duimp_padrao`, `duimp_herdada` (o cinza da ficha),
  `produto_modelo_fabricante`, `videos_medidas_url` e as fotos dos quadros Fotos salvado e Fotos
  medidas (`fotos_salvado_count`, `fotos_medidas_count`): os mesmos valores do GET /{sku} e do GET
  /api/produto-midias/{sku}, um a um.
- O cinza da DUIMP igual ao da ficha com as chaves da DUIMP desligadas e ligadas ("Produto
  primeiro", "Kit pelas peças", "Só o produto").
- Número FIXO de consultas (5 e 2.800 códigos), com as chaves desligadas e ligadas: os campos novos
  não pesam a lista (uma leitura de `produto_midias` para a lista inteira).
- Se só a leitura do cinza falhar (chaves ligadas), a lista responde assim mesmo (savepoint).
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
    ProdutoMidia,
    ProdutoRegra,
    Segment,
    UserRole,
)
from app.models.produto_cadastro import CHAVE_TAG_ENVIO
from app.services import nf_emissao_gerar as nf
from tests.conftest import TEST_SCHEMA

REGRAS = "/api/produto-regras"
MIDIAS = "/api/produto-midias"
TAGS = (".cd", ".ci", ".pi", ".ra", ".sa", ".sp")
NOVOS = (
    "ean_efetivo",
    "ncm",
    "duimp_padrao",
    "duimp_herdada",
    "produto_modelo_fabricante",
    "videos_medidas_url",
)
QUADROS = {"fotos_salvado_count": "salvado", "fotos_medidas_count": "medidas"}

_DUIMP_ROBUSTO = "celular importado pela duimp 26BR0003333333-3"
_DUIMP_IMPORT = "produto importado pela duimp 26BR0001398015-8"
_DUIMP_KIT = "kit pela duimp K"


@pytest.fixture
def chaves(monkeypatch):
    """Liga/desliga as três chaves da DUIMP só neste teste (começam desligadas)."""

    def _ligar(so_produto=False, produto_primeiro=False, kit_pelas_pecas=False) -> None:
        for nome, valor in (
            ("nf_duimp_so_produto", so_produto),
            ("nf_duimp_produto_primeiro", produto_primeiro),
            ("nf_duimp_kit_pelas_pecas", kit_pelas_pecas),
        ):
            monkeypatch.setattr(get_settings(), nome, valor)

    _ligar()
    return _ligar


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user):
    """a004 (película) e dg115 (celular) no segmento robusto (com DUIMP padrão); o dg115.ci também
    na Importação. Uma linha da Tabela de Preços do a004 com EAN e garantia. O a004 com NCM, link de
    Vídeos medidas e os dois quadros (Fotos medidas contado; Fotos salvado com pasta e sem contar);
    o kit dg115+a004 com a DUIMP dele, o Produto modelo fabricante e o quadro Fotos salvado; o
    z0218 com o EAN digitado."""
    admin = await make_user(role=UserRole.ADMIN)
    leitor = await make_user(permissions={"tabela_precos_produtos": {"view": True}})
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    db.add(tag)
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tag.id, nome=t) for t in TAGS)
    celular = Segment(name="Celular", slug="celular", sort_order=0)
    db.add(celular)
    await db.flush()
    robusto = Segment(
        name="robusto",
        slug="robusto",
        parent_id=celular.id,
        sort_order=0,
        duimp_padrao=_DUIMP_ROBUSTO,
    )
    db.add(robusto)
    await db.flush()
    db.add_all(
        [
            Product(user_id=admin.id, sku="a004.ci", name="Película", segment_id=robusto.id),
            Product(user_id=admin.id, sku="dg115.ci", name="Uranyx A17", segment_id=robusto.id),
            Product(user_id=admin.id, sku="zabs-07", name="Usado", segment_id=robusto.id),
            ImportProduct(
                categoria="celular", sku="dg115.ci", custo_bling=Decimal("0"), duimp=_DUIMP_IMPORT
            ),
        ]
    )
    linha = PricingProduct(
        user_id=admin.id,
        sku="a004",
        name="Película a004",
        segment_id=robusto.id,
        garantia_meses=3,
        ean="7908855913724",
    )
    db.add(linha)
    db.add_all(
        [
            ProdutoRegra(
                sku_base="a004",
                ncm="85176277",
                videos_medidas_url="https://youtu.be/medidas-a004",
            ),
            ProdutoRegra(
                sku_base="dg115+a004",
                duimp_padrao=_DUIMP_KIT,
                produto_modelo_fabricante="S25 Ultra",
            ),
            ProdutoRegra(sku_base="z0218", ean="7891000315507", ncm="85183000"),
            ProdutoMidia(sku_base="a004", quadro="medidas", pasta_mega="/m/a004", fotos_count=3),
            ProdutoMidia(sku_base="a004", quadro="salvado", pasta_mega="/s/a004"),
            ProdutoMidia(
                sku_base="dg115+a004", quadro="salvado", pasta_mega="/s/kit", fotos_count=2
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
    yield SimpleNamespace(admin=admin, leitor=leitor, linha=linha)
    await db.execute(text(f'DELETE FROM "{TEST_SCHEMA}".pricing_product_variant'))
    await db.commit()


def _itens(cena) -> list[dict]:
    return [
        {"sku": "a004.ci", "linha": str(cena.linha.id)},
        {"sku": "a004.sp", "linha": str(cena.linha.id)},  # o mesmo código em outra tag
        {"sku": "dg115.ci"},  # segmento e Importação
        {"sku": "dg115.ci+a004.ci"},  # kit com a DUIMP dele
        {"sku": "z0218"},  # EAN digitado
        {"sku": "zABS-07"},  # maiúscula: o cinza pelo código em minúsculas
        {"sku": "x900.sp"},  # nada guardado
    ]


async def _lista(client: AsyncClient, itens: list[dict]):
    return await client.post(f"{REGRAS}/lista", json={"produtos": itens})


async def _iguais_ao_cadastro(client: AsyncClient, itens: list[dict], p: dict) -> None:
    for item in itens:
        params = {k: v for k, v in item.items() if k != "sku" and v}
        um = (await client.get(f"{REGRAS}/{item['sku']}", params=params)).json()
        for campo in NOVOS:
            assert p[item["sku"]][campo] == um[campo], (item, campo)
        quadros = (await client.get(f"{MIDIAS}/{item['sku']}")).json()["quadros"]
        for campo, quadro in QUADROS.items():
            assert p[item["sku"]][campo] == quadros[quadro]["fotos_count"], (item, campo)


async def test_lista_traz_os_campos_da_ficha_iguais_ao_cadastro(client, auth_as, cena, chaves):
    auth_as(cena.admin)
    itens = _itens(cena)
    r = await _lista(client, itens)
    assert r.status_code == 200, r.text
    p = r.json()["produtos"]
    assert {s: [p[s][c] for c in NOVOS] for s in ("a004.ci", "dg115.ci+a004.ci", "z0218")} == {
        # EAN da linha da Tabela de Preços; DUIMP em branco = o cinza (o texto do segmento).
        "a004.ci": [
            "7908855913724",
            "85176277",
            None,
            _DUIMP_ROBUSTO,
            None,
            "https://youtu.be/medidas-a004",
        ],
        # A DUIMP do kit e o cinza dele (as peças, pelo segmento), como a ficha mostra.
        "dg115.ci+a004.ci": [None, None, _DUIMP_KIT, _DUIMP_ROBUSTO, "S25 Ultra", None],
        # O EAN digitado; nada no segmento.
        "z0218": ["7891000315507", "85183000", None, None, None, None],
    }
    assert {s: [p[s][c] for c in QUADROS] for s in p} == {
        "a004.ci": [None, 3],  # Fotos salvado com pasta e nunca contada: None
        "a004.sp": [None, 3],  # o mesmo código (sku_base) em outra tag
        "dg115.ci": [None, None],
        "dg115.ci+a004.ci": [2, None],
        "z0218": [None, None],
        "zABS-07": [None, None],
        "x900.sp": [None, None],
    }
    assert p["zABS-07"]["duimp_herdada"] == _DUIMP_ROBUSTO
    assert p["x900.sp"]["ean_efetivo"] is None and p["x900.sp"]["ncm"] is None
    await _iguais_ao_cadastro(client, itens, p)
    # O que a lista já devolvia continua lá.
    assert p["a004.ci"]["garantia_meses"] == 3 and p["a004.ci"]["tem_linha"] is True
    assert p["a004.ci"]["duimp_tem"] is True


@pytest.mark.parametrize(
    "regra",
    [
        {"produto_primeiro": True},
        {"produto_primeiro": True, "kit_pelas_pecas": True},
        {"so_produto": True},
    ],
)
async def test_cinza_da_duimp_igual_a_ficha_com_as_chaves_ligadas(
    client, auth_as, cena, chaves, regra
):
    chaves(**regra)
    auth_as(cena.admin)
    itens = _itens(cena)
    r = await _lista(client, itens)
    assert r.status_code == 200, r.text
    p = r.json()["produtos"]
    await _iguais_ao_cadastro(client, itens, p)
    # Com a "Produto primeiro" o cinza do dg115.ci é a da Importação; com a "Só o produto", não.
    esperado = _DUIMP_ROBUSTO if regra.get("so_produto") else _DUIMP_IMPORT
    assert p["dg115.ci"]["duimp_herdada"] == esperado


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


@pytest.mark.parametrize("regra", [{}, {"produto_primeiro": True, "kit_pelas_pecas": True}])
async def test_lista_faz_as_mesmas_consultas_com_5_e_com_2800_codigos(
    client, auth_as, cena, chaves, regra
):
    chaves(**regra)
    auth_as(cena.admin)

    def produtos(n: int) -> list[dict]:
        out = [{"sku": "a004.ci", "linha": str(cena.linha.id)}]
        for i in range(n - 1):
            out.append({"sku": f"dg{i:04d}.sp" if i % 2 else f"dg{i:04d}.sp+a004.sp"})
        return out

    contagens = []
    for n in (5, 2800):
        with _Contador() as c:
            inicio = time.perf_counter()
            r = await _lista(client, produtos(n))
            gasto = time.perf_counter() - inicio
        assert r.status_code == 200 and len(r.json()["produtos"]) == n
        lidos = r.json()["produtos"]
        assert lidos["a004.ci"]["fotos_medidas_count"] == 3
        assert all(set(NOVOS) | set(QUADROS) <= set(v) for v in lidos.values())
        # Os campos novos são uma parte pequena da resposta (texto curto ou null por código).
        novos = sum(
            len(json.dumps({k: v[k] for k in (*NOVOS, *QUADROS)}, ensure_ascii=False))
            for v in lidos.values()
        )
        assert novos < len(r.content) / 4, (novos, len(r.content))
        contagens.append(c.n)
        print(
            f"M-487 /lista {regra or 'chaves desligadas'} com {n} códigos: {gasto:.3f} s, "
            f"{len(r.content)} bytes ({novos} dos campos novos), {c.n} comandos SQL"
        )
    assert 0 < contagens[0] == contagens[1], contagens


async def test_lista_pede_a_mesma_permissao(client, auth_as, cena, chaves, make_user):
    sem = await make_user(permissions={"cadastro_produtos": {"view": True}})
    auth_as(sem)
    assert (await _lista(client, [{"sku": "a004.ci"}])).status_code == 403
    auth_as(cena.leitor)
    r = await _lista(client, [{"sku": "a004.ci", "linha": str(cena.linha.id)}])
    assert r.status_code == 200, r.text
    um = r.json()["produtos"]["a004.ci"]
    assert (um["ean_efetivo"], um["ncm"], um["fotos_medidas_count"]) == (
        "7908855913724",
        "85176277",
        3,
    )


async def test_falha_no_cinza_da_duimp_nao_derruba_a_lista(
    client, auth_as, cena, chaves, monkeypatch
):
    """A leitura falha DENTRO do banco: sem o savepoint, as leituras seguintes cairiam também."""
    chaves(produto_primeiro=True)
    auth_as(cena.admin)

    async def falha(session, skus):
        await session.execute(text("SELECT 1 FROM tabela_que_nao_existe_m487"))
        raise AssertionError("não chega aqui")

    monkeypatch.setattr(nf, "duimp_herdada_do_cadastro_lista", falha)
    with capture_logs() as logs:
        r = await _lista(client, _itens(cena))
    assert r.status_code == 200, r.text
    p = r.json()["produtos"]
    assert all(v["duimp_herdada"] is None for v in p.values())
    # O resto continua vindo.
    assert p["dg115.ci+a004.ci"]["duimp_padrao"] == _DUIMP_KIT
    assert p["a004.ci"]["ean_efetivo"] == "7908855913724"
    assert p["a004.ci"]["fotos_medidas_count"] == 3
    # M-537 (06/12/2026): a chave da margem herdada continua vindo, sempre vazia.
    assert "margem_min_herdada" in p["a004.ci"] and p["a004.ci"]["margem_min_herdada"] is None
    assert [e for e in logs if e["event"] == "produto_lista_duimp_cadastro_falhou"]
