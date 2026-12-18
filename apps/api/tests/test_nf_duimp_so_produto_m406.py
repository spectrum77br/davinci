"""M-406 (03/12/2026): a nota, a etiqueta e o cinza do cadastro podem ler a DUIMP só do produto do
Estoque (NF_DUIMP_SO_PRODUTO), sem a Importação. A chave nasceu DESLIGADA; desde a M-516
(06/12/2026) nasce LIGADA (as duas da M-277 seguem desligadas) e desligar volta à regra de antes.

- Desligada: texto e consultas ao banco iguais aos de antes.
- Ligada: simples, kit com e sem a própria, kit sem "+", kit sem peças; o segmento é a última
  reserva; a "Kit pelas peças" decide só o separador; etiqueta = nota.
- Falha ao ler a DUIMP ou a composição, ou nenhum produto com DUIMP no banco: o pedido que depende
  dela não é emitido nesta passada, sem marca nenhuma e sem tomar a vaga dos outros, e volta na
  seguinte; a etiqueta falha. O kit sem "+" que ainda não foi lido do Bling espera do mesmo jeito.
- Não mudam: o "tem DUIMP" da lista do Estoque, a conferência e a trava da troca de código.
Só dados FALSOS; nenhuma rede.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import delete, event, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.testing import capture_logs

from app.config import Settings, get_settings
from app.models import (
    BlingKitComponent,
    BlingOrder,
    ImportProduct,
    NfCommand,
    NfEtiqueta,
    NfFaturador,
    NfFaturamento,
    ProdutoRegra,
    StoreInfo,
)
from app.routers import nf as nf_router
from app.security.cipher import encrypt
from app.services import importacao_estoque as est
from app.services import nf_auto_enfileirar
from app.services import nf_duimp_conferencia as conferencia
from app.services import nf_emissao_gerar as g
from app.services import produto_ncm_carga as carga
from app.services.nf_auto_enfileirar import run_auto_enfileirar_nf
from app.services.nf_recuperar import run_recuperar_nf
from tests import test_nf_auto_enfileirar as robo_nf
from tests import test_produto_ncm_carga as teste_carga
from tests.conftest import _test_engine
from tests.test_nf_duimp_segmento import (
    _DE_ANTES,
    _IMP_DG115,
    _IMP_MALA,
    _KIT_K,
    _KIT_PELAS_PECAS,
    _MSG_ACESS,
    _MSG_CEL,
    _MSG_MALA,
    _PROD_A004,
    _PROD_B002_12,
    _PROD_DG053,
    _PROD_DG115,
    _PRODUTO_PRIMEIRO,
    _SKUS_M277,
    _SO_PROD,
    _faturador_e_loja,
    _observacao,
    _pedido,
    _produto,
    admin,
    cena_m277,
)
from tests.test_produto_ncm_carga import cena, cena_seg

__all__ = ["admin", "cena", "cena_m277", "cena_seg"]  # fixtures

_KIT = "dg115.sp+a003.sp+a004.sp"
_TOKEN = "nf-agent-test-token-m406"  # noqa: S105

# O que a nota leva de cada SKU da cena da M-277 com a "Só o produto" (texto, de onde vem).
_SO_O_PRODUTO = {
    "x100.ci": (_SO_PROD, "Produto"),
    "x200.ci": (_MSG_CEL, "Segmento"),  # só a Importação: não é lida
    "x300.ci": (_MSG_CEL, "Segmento"),  # idem, pelo código antes do ponto
    "dg053.ci": (_PROD_DG053, "Produto"),  # tem as duas
    "x400.ci": (_MSG_CEL, "Segmento"),
    # "fake.fake" não tem nada: fica de fora
    "dg053.ci+a003.ci": (_KIT_K, "Kit"),
    # a003 só tem o texto do segmento, que não entra no kit
    _KIT: (f"{_PROD_DG115} | {_PROD_A004}", "Peças"),
    "b104.20+b104.24": (_IMP_MALA, "Peças"),  # só a b104.20 tem no produto
    "b002.12.18": (_PROD_B002_12, "Peças"),  # sem "+": as peças da composição
    "b005.12.20": (_MSG_MALA, "Segmento"),  # kit que não abre em peças, como o simples
}


@pytest.fixture
def ligar(monkeypatch):
    """Liga/desliga as três chaves só neste teste (começam desligadas aqui; o padrão, desde a
    M-516, é a "Só o produto" ligada)."""

    def _ligar(so_produto=False, produto_primeiro=False, kit_pelas_pecas=False) -> None:
        for nome, valor in (
            ("nf_duimp_so_produto", so_produto),
            ("nf_duimp_produto_primeiro", produto_primeiro),
            ("nf_duimp_kit_pelas_pecas", kit_pelas_pecas),
        ):
            monkeypatch.setattr(get_settings(), nome, valor)

    _ligar()
    return _ligar


class _Comandos(list):
    """Os comandos SQL mandados ao banco de teste."""

    def _anota(self, _conn, _cursor, comando, *_a) -> None:
        self.append(" ".join(comando.split()).lower())

    def __enter__(self):
        event.listen(_test_engine.sync_engine, "before_cursor_execute", self._anota)
        return self

    def __exit__(self, *_exc) -> None:
        event.remove(_test_engine.sync_engine, "before_cursor_execute", self._anota)

    def da_importacao(self) -> list[str]:
        return [c for c in self if "import_products" in c and "duimp" in c]


async def _marcas(db: AsyncSession, numero: str) -> tuple | None:
    """(faturamento, erro, etiqueta) do pedido em nf_faturamento; sem linha, None."""
    r = (
        await db.execute(
            select(
                NfFaturamento.status_faturamento,
                NfFaturamento.erro_faturamento,
                NfFaturamento.status_etiqueta,
            ).where(NfFaturamento.pedido_bling == numero)
        )
    ).one_or_none()
    return None if r is None else tuple(r)


async def _comandos_nf(db: AsyncSession, acao: str = "import_avulsa") -> list[NfCommand]:
    db.expire_all()
    q = select(NfCommand).where(NfCommand.action == acao).order_by(NfCommand.created_at)
    return list((await db.execute(q)).scalars())


# ── a chave ───────────────────────────────────────────────────────────────────


_CHAVES_DUIMP = ("nf_duimp_so_produto", "nf_duimp_produto_primeiro", "nf_duimp_kit_pelas_pecas")


def test_nasce_ligada_e_vem_da_configuracao(ligar, monkeypatch):
    """M-516 (06/12/2026): a "Só o produto" nasce LIGADA e as duas da M-277 desligadas. A api e os
    workers leem o mesmo app.config (sem nada no .env nem no compose, vale o padrão); para voltar,
    NF_DUIMP_SO_PRODUTO=false no .env."""
    padrao = {nome: Settings.model_fields[nome].default for nome in _CHAVES_DUIMP}
    assert padrao == {
        "nf_duimp_so_produto": True,
        "nf_duimp_produto_primeiro": False,
        "nf_duimp_kit_pelas_pecas": False,
    }
    for nome in _CHAVES_DUIMP:
        monkeypatch.delenv(nome.upper(), raising=False)
    novas = Settings(_env_file=None, database_url="postgresql+asyncpg://u@localhost/x")
    monkeypatch.setattr(g, "get_settings", lambda: novas)
    assert g.regra_duimp_em_vigor() == g.RegraDuimp(so_produto=True)
    # a volta: a variável de ambiente (o .env da api e dos workers) vence o padrão
    monkeypatch.setenv("NF_DUIMP_SO_PRODUTO", "false")
    novas = Settings(_env_file=None, database_url="postgresql+asyncpg://u@localhost/x")
    assert g.regra_duimp_em_vigor() == g.REGRA_DE_ANTES
    # a configuração é lida a cada chamada (o `ligar` mexe na que está em uso)
    monkeypatch.undo()
    ligar()
    assert g.regra_duimp_em_vigor() == g.REGRA_DE_ANTES
    ligar(so_produto=True)
    assert g.regra_duimp_em_vigor() == g.RegraDuimp(so_produto=True)


async def test_padrao_ligado_nota_e_etiqueta(
    db: AsyncSession, admin, cena_m277, monkeypatch, client, auth_as
):
    """M-516 (06/12/2026): com as chaves no padrão (sem ligar nada), a nota (a planilha do
    faturador, a mesma do robô) e a etiqueta (a api) já leem a DUIMP só do produto, sem a
    Importação: simples, kit e produto só com o segmento. Desligar a chave volta ao de hoje na
    hora, nas duas e no cinza do cadastro."""
    await _faturador_e_loja(db, admin, loja="950516")
    pedidos = {"85516": ["dg053.ci"], "85517": [_KIT], "85518": ["x400.ci"], "85519": ["x200.ci"]}
    for numero, skus in pedidos.items():
        db.add_all(_pedido(numero, "950516", skus))
    await db.commit()
    auth_as(admin)

    async def ler() -> tuple[dict[str, str], dict[str, str], dict]:
        nota = {n: await _observacao(db, n) for n in pedidos}
        etiqueta = {n: await nf_router._duimp_do_pedido(db, n) or "" for n in pedidos}
        r = await client.get(f"/api/produto-regras/{_KIT}")
        assert r.status_code == 200, r.text
        return nota, etiqueta, r.json()

    # a regra de hoje (com a Importação), para comparar com a volta
    for nome in _CHAVES_DUIMP:
        monkeypatch.setattr(get_settings(), nome, False)
    de_hoje = {
        "85516": _DE_ANTES["dg053.ci"][0],
        "85517": _DE_ANTES[_KIT][0],
        "85518": _DE_ANTES["x400.ci"][0],
        "85519": _DE_ANTES["x200.ci"][0],
    }
    antes = await ler()
    assert antes[0] == antes[1] == de_hoje

    for nome in _CHAVES_DUIMP:  # o padrão, sem ligar nada
        monkeypatch.setattr(get_settings(), nome, Settings.model_fields[nome].default)
    so_o_produto = {
        "85516": _PROD_DG053,  # simples: o do produto, não o da Importação (_IMP_DG053)
        "85517": f"{_PROD_DG115} | {_PROD_A004}",  # kit: as peças, com " | " (M-277 desligadas)
        "85518": _MSG_CEL,  # só o segmento
        "85519": _MSG_CEL,  # só a Importação: não é lida, fica o segmento
    }
    with _Comandos() as c:
        nota, etiqueta, cadastro = await ler()
    assert nota == etiqueta == so_o_produto
    assert cadastro["duimp_herdada"] == so_o_produto["85517"]
    assert c.da_importacao() == []

    # desligar volta ao de hoje na hora: nota, etiqueta e cadastro
    monkeypatch.setattr(get_settings(), "nf_duimp_so_produto", False)
    with _Comandos() as c:
        assert await ler() == antes
    assert c.da_importacao()


@pytest.mark.parametrize(
    ("so_produto", "produto_primeiro", "kit_pelas_pecas", "com_virgula"),
    [
        (False, False, False, False),
        (False, False, True, False),  # a 2ª chave da M-277 só vale com a 1ª
        (False, True, False, False),
        (False, True, True, True),
        (True, False, False, False),
        (True, True, False, False),
        (True, False, True, True),  # com a nova, só a "Kit pelas peças" decide
        (True, True, True, True),
    ],
)
def test_quem_decide_o_separador(so_produto, produto_primeiro, kit_pelas_pecas, com_virgula):
    regra = g.RegraDuimp(produto_primeiro, kit_pelas_pecas, so_produto)
    assert regra.com_virgula is com_virgula
    assert g.juntar_itens(["um", "dois"], regra) == "um | dois"


# ── desligada: nada muda ──────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("chaves", "esperado", "da_nota", "do_cadastro"),
    [
        # M-499 (05/12/2026): sem a Condição Especial do segmento, carregar um Segment não lê
        # mais segment_special_dates (o selectin saiu com o modelo) — na nota, 1, 1 e 2 consultas
        # a menos que o medido antes da M-406 (9, 10 e 17); no cadastro, 1 a menos (6, 7 e 8).
        # O resto das consultas e os textos são os mesmos.
        ({}, _DE_ANTES, 8, 5),
        ({"produto_primeiro": True}, _PRODUTO_PRIMEIRO, 9, 6),
        ({"produto_primeiro": True, "kit_pelas_pecas": True}, _KIT_PELAS_PECAS, 15, 7),
    ],
)
async def test_desligada_mesmo_texto_e_mesmas_consultas(
    db: AsyncSession, admin, cena_m277, ligar, client, auth_as, monkeypatch,
    chaves, esperado, da_nota, do_cadastro,
):  # fmt: skip
    """Nas três combinações da M-277: o texto de antes e o número de consultas da leitura da DUIMP
    medido no main antes da M-406 (d4c11307); nota, etiqueta, importação da etiqueta e GET do
    cadastro não passam por nada da regra nova (nem SAVEPOINT)."""

    async def _proibida(*_a, **_k):
        raise AssertionError("a M-406 entrou com a chave desligada")

    for nome in (
        "_duimp_so_produto", "_dependem_da_duimp", "algum_produto_com_duimp", "_kits_nao_lidos",
    ):  # fmt: skip
        monkeypatch.setattr(g, nome, _proibida)
    ligar(**chaves)
    await _faturador_e_loja(db, admin, loja="950406")
    db.add_all(_pedido("85406", "950406", ["dg053.ci", _KIT]))
    await db.commit()
    auth_as(admin)

    with _Comandos() as c:
        textos = await g._duimp_por_sku(db, _SKUS_M277)
    assert textos == {s: t for s, (t, _) in esperado.items()}
    assert len(c) == da_nota
    with _Comandos() as c:
        await g.duimp_do_cadastro(db, _KIT)
    assert len(c) == do_cadastro
    with _Comandos() as c:  # a conferência das vagas dos robôs
        assert await g.esperam_a_duimp(db, ["85406"]) == {}
    assert c == []

    with _Comandos() as c:
        nota = await _observacao(db, "85406")
        assert await nf_router._duimp_do_pedido(db, "85406") == nota
        await g.gerar_etiqueta_upseller(db, ["85406"])
        assert (await client.get(f"/api/produto-regras/{_KIT}")).status_code == 200
    assert nota == f"{esperado['dg053.ci'][0]} | {esperado[_KIT][0]}"
    assert c.da_importacao()
    assert not [x for x in c if "savepoint" in x]


# ── ligada: a regra ───────────────────────────────────────────────────────────


async def test_ligada_a_regra_sku_a_sku(db: AsyncSession, cena_m277, ligar):
    ligar(so_produto=True)
    with _Comandos() as c:
        mapa = await g.duimp_com_origem(db, _SKUS_M277, g.regra_duimp_em_vigor())
    assert mapa == _SO_O_PRODUTO
    assert c.da_importacao() == []
    # "Produto primeiro" não é consultada
    for pp in (False, True):
        ligar(so_produto=True, produto_primeiro=pp)
        assert await g._duimp_por_sku(db, _SKUS_M277) == {
            s: t for s, (t, _) in _SO_O_PRODUTO.items()
        }
    # a "Kit pelas peças" só troca o separador das peças
    ligar(so_produto=True, kit_pelas_pecas=True)
    assert await g.duimp_com_origem(db, _SKUS_M277, g.regra_duimp_em_vigor()) == {
        **_SO_O_PRODUTO,
        _KIT: (f"{_PROD_DG115}, {_PROD_A004}", "Peças"),
    }


async def test_ligada_kits(db: AsyncSession, admin, cena_m277, ligar):
    """Peças iguais, nenhuma peça com DUIMP, kit sem peças com a própria, kit sem "+" com a própria
    e sem nenhuma, e a peça que só tem a Importação."""
    db.add_all([
        _produto(admin, "x200.ci+x400.ci", cena_m277["cel_regular"], formato="E"),
        _produto(admin, "x200.ci+a003.ci", cena_m277["cel_regular"], formato="E"),
        ProdutoRegra(sku_base="b104.24", duimp_padrao=f"  {_IMP_MALA} "),
        ProdutoRegra(sku_base="x400", duimp_padrao="   "),  # só espaço não conta
        ProdutoRegra(sku_base="b005.12.20", duimp_padrao="b005 pela duimp propria"),
    ])
    await db.commit()
    ligar(so_produto=True)
    regra = g.regra_duimp_em_vigor()
    skus = {
        "b104.20+b104.24", "x200.ci+x400.ci", "x200.ci+a003.ci", "b005.12.20", "a004.sp+dg115.sp",
        "b002.12.18",
    }  # fmt: skip
    mapa = await g.duimp_com_origem(db, skus, regra)
    assert mapa == {
        "b104.20+b104.24": (_IMP_MALA, "Peças"),  # iguais: uma vez só
        # nenhuma peça com DUIMP: o texto do segmento do kit, como hoje
        "x200.ci+x400.ci": (_MSG_CEL, "Segmento"),
        "x200.ci+a003.ci": (f"{_MSG_CEL} | {_MSG_ACESS}", "Segmento"),
        "b005.12.20": ("b005 pela duimp propria", "Produto"),
        "a004.sp+dg115.sp": (f"{_PROD_A004} | {_PROD_DG115}", "Peças"),  # na ordem do kit
        "b002.12.18": (_PROD_B002_12, "Peças"),
    }
    sem_duimp = {"x200.ci+x400.ci", "x200.ci+a003.ci"}
    assert {s: mapa[s][0] for s in sem_duimp} == await g._texto_segmento_por_sku(db, sem_duimp)

    db.add(ProdutoRegra(sku_base="b002.12.18", duimp_padrao="kit 12 e 18 pela duimp propria"))
    await db.commit()
    assert await g.duimp_com_origem(db, {"b002.12.18"}, regra) == {
        "b002.12.18": ("kit 12 e 18 pela duimp propria", "Kit")
    }
    await db.execute(
        delete(ProdutoRegra).where(ProdutoRegra.sku_base.in_(["b002.12.18", "b002.12"]))
    )
    await db.commit()
    assert await g.duimp_com_origem(db, {"b002.12.18"}, regra) == {
        "b002.12.18": (_MSG_MALA, "Segmento")
    }


async def test_exemplo_do_pedido(db: AsyncSession, admin, cena_m277, ligar, client, auth_as):
    """O kit do pedido: o mesmo texto na nota, na etiqueta e no cadastro, ligada ou não."""
    d_dg115 = "produto importado duimp 26BR0001329175-1 e 26BR0001193241-5"
    d_a003 = "produto importado duimp 26BR0001252270-9"
    await db.execute(delete(ProdutoRegra))
    await db.execute(delete(ImportProduct))
    for base, duimp in (("dg115", d_dg115), ("a003", d_a003), ("a004", d_a003)):
        db.add(ProdutoRegra(sku_base=base, duimp_padrao=duimp))
        db.add(ImportProduct(
            categoria="celular", sku=f"{base}.sp", custo_bling=Decimal("0"), duimp=duimp
        ))  # fmt: skip
    await _faturador_e_loja(db, admin, loja="950407")
    db.add_all(_pedido("85407", "950407", [_KIT]))
    await db.commit()
    auth_as(admin)
    for ligada in (False, True):
        ligar(so_produto=ligada)
        assert await _observacao(db, "85407") == f"{d_dg115} | {d_a003}"
        assert await nf_router._duimp_do_pedido(db, "85407") == f"{d_dg115} | {d_a003}"
    um = (await client.get(f"/api/produto-regras/{_KIT}")).json()
    assert um["duimp_herdada"] == f"{d_dg115} | {d_a003}"


async def test_ligada_etiqueta_igual_a_nota(db: AsyncSession, admin, cena_m277, ligar):
    await _faturador_e_loja(db, admin, loja="950408")
    pedidos = {
        "85408": ["dg053.ci", _KIT],
        "85409": ["x200.ci", "b002.12.18", "fake.fake"],
        "85410": ["fake.fake"],
        "85411": ["x100.ci", "x100.ci"],
    }
    for numero, skus in pedidos.items():
        db.add_all(_pedido(numero, "950408", skus))
    await db.commit()
    ligar(so_produto=True)
    assert nf_router._duimp_quebra_na_virgula() is False
    with _Comandos() as c:
        for numero, esperado in {
            "85408": f"{_PROD_DG053} | {_PROD_DG115} | {_PROD_A004}",
            "85409": f"{_MSG_CEL} | {_PROD_B002_12}",
            "85410": "",
            "85411": _SO_PROD,
        }.items():
            assert await _observacao(db, numero) == esperado
            assert (await nf_router._duimp_do_pedido(db, numero) or "") == esperado
    assert c.da_importacao() == []
    ligar(so_produto=True, kit_pelas_pecas=True)
    assert nf_router._duimp_quebra_na_virgula() is True
    com_virgula = f"{_PROD_DG053} | {_PROD_DG115}, {_PROD_A004}"
    assert await _observacao(db, "85408") == com_virgula
    assert await nf_router._duimp_do_pedido(db, "85408") == com_virgula


async def test_ligada_get_do_cadastro(
    db: AsyncSession, admin, cena_m277, ligar, client, auth_as
):
    """Nenhum campo novo; a da Importação sai null; o cinza e a origem são o texto da nota com o
    campo em branco (Peças, Segmento ou null)."""
    auth_as(admin)

    async def ler(sku: str) -> dict:
        r = await client.get(f"/api/produto-regras/{sku}")
        assert r.status_code == 200, r.text
        return r.json()

    antes = {s: await ler(s) for s in _SKUS_M277}
    ligar(so_produto=True)
    campos = ("duimp_herdada", "duimp_herdada_origem", "duimp_importacao")
    esperado = {
        "x100.ci": (_MSG_CEL, "Segmento", None),
        "x200.ci": (_MSG_CEL, "Segmento", None),
        "dg053.ci": (_MSG_CEL, "Segmento", None),
        "fake.fake": (None, None, None),
        "dg053.ci+a003.ci": (_PROD_DG053, "Peças", None),
        _KIT: (f"{_PROD_DG115} | {_PROD_A004}", "Peças", None),
        "b002.12.18": (_PROD_B002_12, "Peças", None),
        "b005.12.20": (_MSG_MALA, "Segmento", None),
    }
    with _Comandos() as c:
        for sku in _SKUS_M277:
            um = await ler(sku)
            assert {k: v for k, v in um.items() if k not in campos} == {
                k: v for k, v in antes[sku].items() if k not in campos
            }, sku
            assert set(um) == set(antes[sku])
            if sku in esperado:
                assert tuple(um[k] for k in campos) == esperado[sku], sku
            # sem a própria, o cinza é o texto da nota
            if _SO_O_PRODUTO.get(sku, ("", ""))[1] not in ("Produto", "Kit"):
                assert um["duimp_herdada"] == _SO_O_PRODUTO.get(sku, (None,))[0], sku
    assert c.da_importacao() == []
    ligar()  # desligar volta ao de antes na hora
    assert {s: await ler(s) for s in _SKUS_M277} == antes


# ── ligada: falha ao ler não é "sem DUIMP" (item 5) ───────────────────────────


@pytest_asyncio.fixture
async def duas_lojas(db: AsyncSession, admin, cena_m277):
    """Um pedido de faturador com a DUIMP na observação (95501) e um sem (95502), em aberto, numa
    loja ML que importa a etiqueta pelo Upseller."""
    etiqueta = NfEtiqueta(plataforma="ml", modo="upseller", ads_power="58")
    db.add(etiqueta)
    await db.flush()
    for i, (loja, duimp) in enumerate((("955001", True), ("955002", False))):
        fat = NfFaturador(
            nome=f"faturador {loja}", modo="bling", nf_cheia=True, sku_fonte="principal",
            nome_fonte="produto", ncm="8517.13.00", observacao_duimp=duimp, ads_power="perfil-A",
            usuario="user-a", senha_enc=encrypt("segredoA"),
        )  # fmt: skip
        db.add(fat)
        await db.flush()
        db.add(StoreInfo(
            user_id=admin.id, platform="shopee", account_name=f"loja {loja}", bling_store_id=loja,
            nf_faturador_id=fat.id, nf_etiqueta_id=etiqueta.id,
        ))  # fmt: skip
        await robo_nf._seed_pedido(
            db, numero=f"9550{i + 1}", loja=loja, sku=_KIT, bling_id=955000 + i
        )
    await db.commit()


@pytest.fixture
def sem_bling(monkeypatch):
    """Robô sem Bling, sem Redis de verdade e sem espera do tipo de envio."""
    monkeypatch.setattr(get_settings(), "flex_espera_envio_min", 0)
    monkeypatch.setattr(nf_auto_enfileirar, "redis", robo_nf._FakeRedis())
    monkeypatch.setattr(g, "_bling_client_opt", lambda _s: robo_nf._async_return(None))


_FALHAS = ("duimp_padrao_dos_produtos", "_pecas_da_composicao", "zero")


async def _quebrar(db: AsyncSession, mp: pytest.MonkeyPatch, falha: str) -> None:
    """A leitura da DUIMP do produto (ou da composição) com erro de verdade do banco; "zero" =
    nenhum produto com DUIMP no banco inteiro."""
    if falha == "zero":
        await db.execute(update(ProdutoRegra).values(duimp_padrao=" "))
        await db.commit()
        return

    async def _erro(session, *_a, **_k):
        await session.execute(text("SELECT 1 / 0"))

    mp.setattr(g, falha, _erro)


@pytest.mark.parametrize("falha", _FALHAS)
async def test_falha_o_erro_sobe_e_nada_e_emitido(
    db: AsyncSession, duas_lojas, ligar, monkeypatch, falha
):
    """O gerador levanta o erro com quem depende da leitura; a transação segue boa e nada é marcado.
    O pedido do faturador sem DUIMP não depende dela e sai."""
    with monkeypatch.context() as mp:
        await _quebrar(db, mp, falha)
        # desligada, a falha da leitura nova não existe ("zero": a Importação cobre, como hoje)
        if falha == "zero":
            assert await _observacao(db, "95501") == f"{_IMP_DG115} | {_MSG_ACESS}"
        ligar(so_produto=True)
        with _Comandos() as c:
            for gerar in (g.gerar_planilha, g.gerar_por_faturador, g.gerar_etiqueta_upseller):
                with pytest.raises(g.DuimpNaoLidaError) as e:
                    await gerar(db, ["95501", "95502"])
                assert e.value.numeros == frozenset({"95501"})
                assert e.value.__cause__ is not None
        assert c.da_importacao() == []
        assert await db.scalar(text("SELECT 1")) == 1  # a transação segue boa
        res = await g.gerar_por_faturador(db, ["95502"])
        assert [b.numeros for b in res.blocos] == [["95502"]]
        assert await _marcas(db, "95501") is None
        # a etiqueta falha, sem cair no segmento, na Importação nem no vazio
        with pytest.raises(Exception, match="DUIMP|division by zero"):
            await nf_router._duimp_do_pedido(db, "95501")
        await db.rollback()


@pytest.mark.parametrize("falha", _FALHAS)
async def test_falha_o_robo_espera_a_passada_seguinte(
    db: AsyncSession, duas_lojas, sem_bling, ligar, monkeypatch, falha
):
    ligar(so_produto=True)
    original = {
        r.sku_base: r.duimp_padrao for r in (await db.execute(select(ProdutoRegra))).scalars()
    }
    with monkeypatch.context() as mp:
        await _quebrar(db, mp, falha)
        for _ in range(2):  # duas passadas com falha: nada se acumula
            with capture_logs() as logs:
                resumo = await run_auto_enfileirar_nf()
            assert resumo["duimp_nao_lida"] == 1 and resumo["pulados"] == 0
            aviso = [x for x in logs if x["event"] == "nf_duimp_nao_lida"]
            assert [x["pedidos"] for x in aviso] == [["95501"]] and aviso[0]["exc_info"]
            # quem não depende da DUIMP saiu; o outro segue sem marca nenhuma
            assert [c.numeros for c in await _comandos_nf(db)] == [["95502"]]
            assert (await _marcas(db, "95502"))[0] == "processando"
            assert await _marcas(db, "95501") is None
    for r in (await db.execute(select(ProdutoRegra))).scalars():
        r.duimp_padrao = original[r.sku_base]
    await db.commit()

    resumo = await run_auto_enfileirar_nf()
    assert resumo["enfileirados"] == 1 and "duimp_nao_lida" not in resumo
    assert (await _marcas(db, "95501"))[0] == "processando"
    novo = (await _comandos_nf(db))[-1]
    assert (novo.numeros, novo.attempts) == (["95501"], 0)
    assert f"{_PROD_DG115} | {_PROD_A004}" in novo.planilha.decode("utf-8-sig")


async def test_falha_o_comando_pendente_fica_como_esta(
    db: AsyncSession, admin, duas_lojas, sem_bling, ligar, monkeypatch
):
    """O robô funde o pedido novo no comando pendente do mesmo faturador. Com a DUIMP não lida, o
    pendente que depende dela fica com a planilha que já tem, e o novo espera."""
    ligar(so_produto=True)
    await run_auto_enfileirar_nf()
    antes = {c.id: (c.numeros, c.planilha) for c in await _comandos_nf(db)}
    assert sorted(n for ns, _ in antes.values() for n in ns) == ["95501", "95502"]
    await robo_nf._seed_pedido(db, numero="95503", loja="955001", sku="x100.ci", bling_id=955003)
    await db.commit()
    with monkeypatch.context() as mp:
        await _quebrar(db, mp, "duimp_padrao_dos_produtos")
        assert (await run_auto_enfileirar_nf())["duimp_nao_lida"] == 1
        # a leitura que só falha na hora da planilha, já com o pendente na união
        mp.setattr(g, "esperam_a_duimp", lambda *_a, **_k: robo_nf._async_return({}))
        assert (await run_auto_enfileirar_nf())["duimp_nao_lida"] == 2
    assert {c.id: (c.numeros, c.planilha) for c in await _comandos_nf(db)} == antes
    assert await _marcas(db, "95503") is None
    assert (await _marcas(db, "95501"))[:2] == ("processando", None)

    await run_auto_enfileirar_nf()
    assert sorted(sorted(c.numeros) for c in await _comandos_nf(db)) == [
        ["95501", "95503"], ["95502"],
    ]  # fmt: skip


async def test_falha_o_recuperador_espera_a_passada_seguinte(
    db: AsyncSession, duas_lojas, sem_bling, ligar, monkeypatch
):
    ligar(so_produto=True)
    db.add_all(
        NfFaturamento(pedido_bling=n, status_faturamento="processando") for n in ("95501", "95502")
    )
    await db.commit()
    with monkeypatch.context() as mp:
        await _quebrar(db, mp, "_pecas_da_composicao")
        assert (await run_recuperar_nf())["orfaos_faturamento"] == 1
    assert [c.numeros for c in await _comandos_nf(db)] == [["95502"]]
    assert await _marcas(db, "95501") == ("processando", None, None)
    assert (await run_recuperar_nf())["orfaos_faturamento"] == 1
    assert [c.numeros for c in await _comandos_nf(db)] == [["95502"], ["95501"]]


async def test_falha_no_result_do_agente_nao_perde_o_resultado(
    db: AsyncSession, admin, duas_lojas, sem_bling, ligar, client, monkeypatch
):
    """A nota já foi importada (o /result do agente) e a importação da etiqueta não conseguiu ler a
    DUIMP: o resultado fica gravado (senão o agente importaria a nota de novo) e a etiqueta espera
    em "processando", que o recuperador refaz."""
    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    ligar(so_produto=True)
    fats = dict(
        (await db.execute(select(StoreInfo.bling_store_id, StoreInfo.nf_faturador_id))).all()
    )
    cmds = [
        NfCommand(
            id=uuid4(), faturador_id=fats[loja], action="import_avulsa", numeros=[numero],
            planilha=b"csv", nome_arquivo="a.csv", status="claimed", attempts=1, source="auto",
            claimed_at=datetime.now(UTC) - timedelta(minutes=1),
        )
        for numero, loja in (("95501", "955001"), ("95502", "955002"))
    ]  # fmt: skip
    ids = [c.id for c in cmds]
    db.add_all(cmds)
    db.add_all(
        NfFaturamento(pedido_bling=n, status_faturamento="processando") for n in ("95501", "95502")
    )
    await db.commit()
    with monkeypatch.context() as mp:
        await _quebrar(db, mp, "duimp_padrao_dos_produtos")
        for i in ids:
            r = await client.post(
                f"/api/nf-cadastro/agent/commands/{i}/result", json={"status": "done"},
                headers={"X-Agent-Token": _TOKEN},
            )  # fmt: skip
            assert r.status_code == 200, r.text
    assert {c.status for c in await _comandos_nf(db)} == {"done"}
    assert [c.numeros for c in await _comandos_nf(db, "import_etiqueta")] == [["95502"]]
    assert sorted(c.numeros for c in await _comandos_nf(db, "emitir_nf_bling")) == [
        ["95501"], ["95502"],
    ]  # fmt: skip
    assert await _marcas(db, "95501") == ("processando", None, "processando")

    await run_recuperar_nf()
    assert sorted(c.numeros for c in await _comandos_nf(db, "import_etiqueta")) == [
        ["95501"], ["95502"],
    ]  # fmt: skip


async def test_falha_na_subida_da_etiqueta(
    db: AsyncSession, admin, duas_lojas, ligar, client, monkeypatch
):
    """A etiqueta falha com o erro de hoje: nada é gravado sem a DUIMP."""
    from app.models import NfEtiquetaArquivo
    from tests.declaracao_sintetica import etiqueta_shopee

    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    ligar(so_produto=True)

    async def subir():
        return await client.post(
            "/api/nf-cadastro/agent/etiqueta", data={"pedido_bling": "95501"},
            files={"file": ("etq.pdf", etiqueta_shopee(), "application/pdf")},
            headers={"X-Agent-Token": _TOKEN},
        )  # fmt: skip

    with monkeypatch.context() as mp:
        await _quebrar(db, mp, "duimp_padrao_dos_produtos")
        with pytest.raises(Exception, match="division by zero"):
            await subir()
    q = select(NfEtiquetaArquivo.pedido_bling).where(NfEtiquetaArquivo.pedido_bling == "95501")
    assert (await db.execute(q)).all() == []
    r = await subir()
    assert r.status_code == 200, r.text


async def test_sem_duimp_no_banco_o_cadastro_abre(
    db: AsyncSession, admin, duas_lojas, ligar, client, auth_as, monkeypatch
):
    """Com nenhum produto com DUIMP a nota espera, mas o cadastro, onde ela é digitada, abre."""
    ligar(so_produto=True)
    auth_as(admin)
    await _quebrar(db, monkeypatch, "zero")
    um = (await client.get(f"/api/produto-regras/{_KIT}")).json()
    assert (um["duimp_herdada_origem"], um["duimp_importacao"]) == ("Segmento", None)


# ── quem não é nota, etiqueta nem cadastro não muda (item 3) ──────────────────


async def test_lista_do_estoque_e_conferencia_nao_mudam(
    db: AsyncSession, admin, cena_m277, ligar, client, auth_as
):
    auth_as(admin)
    itens = [{"sku": s} for s in sorted(_SKUS_M277)]

    async def ler() -> tuple:
        r = await client.post("/api/produto-regras/lista", json={"produtos": itens})
        assert r.status_code == 200, r.text
        abas = [repr(a) for a in await conferencia.conferir(db)]
        # M-487: o `duimp_herdada` da lista é o cinza do cadastro (para o Excel), que segue a "Só
        # o produto" como o GET; o resto da lista (o "tem DUIMP" incluído) não muda.
        lista = r.json()
        for v in lista["produtos"].values():
            v.pop("duimp_herdada")
        return lista, await g.duimp_herdada_da_lista(db, _SKUS_M277), abas

    for m277 in (
        {}, {"produto_primeiro": True}, {"produto_primeiro": True, "kit_pelas_pecas": True},
    ):  # fmt: skip
        ligar(**m277)
        antes = await ler()
        ligar(so_produto=True, **m277)
        assert await ler() == antes, m277


def test_trava_da_troca_de_codigo_compara_com_a_importacao(ligar):
    """Nos dois modos, a troca que mudaria a DUIMP da Importação segue travada."""

    def linha(sku: str, duimp: str | None) -> est.LinhaGravada:
        return est.LinhaGravada(
            id=uuid4(), categoria="celular", sku=sku, duimp=duimp, updated_at=datetime.now(UTC)
        )

    linhas = [linha("dg087.pi", "A"), linha("dg087.ci", "B"), linha("dg088.sa", None)]
    for ligada in (False, True):
        ligar(so_produto=ligada)
        assert not est.duimp_igual(linhas, linhas[0], "dg087.sa")
        assert est.duimp_igual(linhas, linhas[2], "dg088.ci")


async def test_carga_com_a_chave_deixa_a_duimp_de_fora(
    db: AsyncSession, cena_seg, ligar, tmp_path
):
    """Ligada, a DUIMP nova mudaria a nota: fica de fora, com o motivo no relatório, e o NCM segue.
    Desligada, a carga é a de antes."""
    ligar(so_produto=True)
    antes = await teste_carga._regras(db)
    for gravar in (False, True):
        saida = tmp_path / f"{gravar}.xlsx"
        plano = await teste_carga._rodar_seg(cena_seg, db, saida, gravar=gravar)
        assert plano.duimp == {} and plano.segmento == {} and plano.ncm["dg053"] == "85171300"
        _, linhas, _ = teste_carga._planilha(saida)
        verbo = "NCM carregado" if gravar else "NCM a carregar"
        partes = teste_carga._situacao(linhas, "dg053.ci").split(" · ")
        assert partes[0] == verbo and partes[-1] == "DUIMP mudaria a nota"
        assert not {"DUIMP carregada", "DUIMP a carregar"} & set(partes)
        segmento = teste_carga._aba_segmento(saida)
        assert {row[3] for row in segmento} == {"DUIMP mudaria a nota"}
    depois = await teste_carga._regras(db)
    assert depois["dg053"][:2] == ("85171300", None)
    assert {b: r[1] for b, r in depois.items() if r[1]} == {
        b: r[1] for b, r in antes.items() if r[1]
    }

    ligar()
    plano = await teste_carga._rodar_seg(cena_seg, db, tmp_path / "d.xlsx", gravar=True)
    assert plano.duimp["dg053"] == teste_carga.DUIMP_DG053
    assert set(plano.segmento) == set(carga.CODIGOS_SEGMENTO)


# ── revisão de 03/12: quem espera não atrapalha os outros ─────────────────────


async def _mais_pedidos(db: AsyncSession, *, com_duimp: tuple, sem_duimp: tuple) -> None:
    for i, (numero, loja) in enumerate(
        [*((n, "955001") for n in com_duimp), *((n, "955002") for n in sem_duimp)]
    ):
        await robo_nf._seed_pedido(db, numero=numero, loja=loja, sku=_KIT, bling_id=955100 + i)
    await db.commit()


async def test_falha_quem_espera_nao_ocupa_as_vagas_do_robo(
    db: AsyncSession, duas_lojas, sem_bling, ligar, monkeypatch
):
    """Mais pedidos à espera da DUIMP do que vagas: os outros saem na mesma passada, e os que
    esperam nem chegam à prioridade e ao estoque. Sem marca: voltam na passada seguinte."""
    ligar(so_produto=True)
    monkeypatch.setattr(nf_auto_enfileirar, "_MAX_POR_TICK", 2)
    await _mais_pedidos(db, com_duimp=("95503", "95504"), sem_duimp=("95590",))
    conferidos: list[str] = []
    prioridade = nf_auto_enfileirar.aplicar_prioridade_estoque

    async def _anota(session, numeros):
        conferidos.extend(numeros)
        return await prioridade(session, numeros)

    monkeypatch.setattr(nf_auto_enfileirar, "aplicar_prioridade_estoque", _anota)
    with monkeypatch.context() as mp:
        await _quebrar(db, mp, "duimp_padrao_dos_produtos")
        resumo = await run_auto_enfileirar_nf()
        assert (resumo["duimp_nao_lida"], resumo["candidatos"]) == (3, 2)
    assert conferidos == ["95502", "95590"]
    assert [c.numeros for c in await _comandos_nf(db)] == [["95502", "95590"]]
    for n in ("95501", "95503", "95504"):
        assert await _marcas(db, n) is None
    resumo = await run_auto_enfileirar_nf()
    assert (resumo["enfileirados"], "duimp_nao_lida" in resumo) == (2, False)


@pytest.mark.parametrize("etapa", ["faturamento", "etiqueta"])
async def test_falha_quem_espera_nao_ocupa_as_vagas_do_recuperador(
    db: AsyncSession, duas_lojas, sem_bling, ligar, monkeypatch, etapa
):
    from app.services import nf_recuperar

    ligar(so_produto=True)
    monkeypatch.setattr(nf_recuperar, "_MAX_POR_TICK", 2)
    await _mais_pedidos(db, com_duimp=("95503", "95504"), sem_duimp=())
    for n in ("95501", "95503", "95504", "95502"):
        db.add(NfFaturamento(
            pedido_bling=n,
            status_faturamento="processando" if etapa == "faturamento" else "ok",
            status_etiqueta=None if etapa == "faturamento" else "processando",
        ))  # fmt: skip
        await db.commit()
    acao = "import_avulsa" if etapa == "faturamento" else "import_etiqueta"
    with monkeypatch.context() as mp:
        await _quebrar(db, mp, "duimp_padrao_dos_produtos")
        assert (await run_recuperar_nf())[f"orfaos_{etapa}"] == 1
    assert [c.numeros for c in await _comandos_nf(db, acao)] == [["95502"]]
    assert (await _marcas(db, "95501"))[0 if etapa == "faturamento" else 2] == "processando"
    for saem in (2, 1):  # o corte das vagas segue valendo
        assert (await run_recuperar_nf())[f"orfaos_{etapa}"] == saem


async def test_falha_so_depois_da_conferencia_das_vagas(
    db: AsyncSession, duas_lojas, sem_bling, ligar, monkeypatch
):
    """A leitura que falha entre a conferência das vagas e a planilha também só segura quem depende
    dela; e se a 2ª tentativa falhar de novo, a passada não cai."""
    ligar(so_produto=True)

    async def _ninguem(*_a, **_k):
        return {}

    monkeypatch.setattr(g, "esperam_a_duimp", _ninguem)
    with monkeypatch.context() as mp:
        await _quebrar(db, mp, "duimp_padrao_dos_produtos")
        assert (await run_auto_enfileirar_nf())["duimp_nao_lida"] == 1
    assert [c.numeros for c in await _comandos_nf(db)] == [["95502"]]

    vez: list[list[str]] = []

    async def _gerar(_session, numeros):
        vez.append(numeros)
        if len(vez) < 3:
            raise g.DuimpNaoLidaError("falhou", frozenset({f"{len(vez)}"}))
        return "ok"

    assert await g.gerar_os_que_podem(_gerar, db, [" 1", "2", "3"]) == (
        "ok", {"1": "falhou", "2": "falhou"},
    )  # fmt: skip
    assert vez == [["1", "2", "3"], ["2", "3"], ["3"]]


_ESPERE = "a DUIMP do produto não pôde ser lida — tente de novo em alguns minutos"


async def test_falha_enfileirar_e_planilha_pulam_so_quem_depende(
    db: AsyncSession, admin, duas_lojas, sem_bling, ligar, client, auth_as, monkeypatch
):
    """À mão: quem não depende da DUIMP sai, o outro vai para os pulados com o motivo, sem marca. A
    troca pela prioridade de estoque, já feita no Bling, fica gravada mesmo com todos à espera."""
    import base64
    import json

    auth_as(admin)
    ligar(so_produto=True)
    rota = "/api/nf-cadastro/faturamento/"
    pulado = {"numero": "95501", "motivo": _ESPERE}

    async def _troca(session, numeros):
        await session.execute(
            update(BlingOrder).where(BlingOrder.numero.in_(numeros)).values(item_codigo="x100.ci")
        )
        return {}

    monkeypatch.setattr(nf_router, "aplicar_prioridade_estoque", _troca)
    with monkeypatch.context() as mp:
        await _quebrar(db, mp, "duimp_padrao_dos_produtos")
        r = await client.post(f"{rota}gerar-planilha", json={"numeros": ["95501", "95502"]})
        assert (r.status_code, r.headers["X-Pedidos-Ok"]) == (200, "1")
        assert json.loads(base64.b64decode(r.headers["X-Pedidos-Pulados-Detalhe"])) == [pulado]

        r = await client.post(f"{rota}enfileirar", json={"numeros": ["95501"]})
        assert (r.status_code, r.json()["detail"]["pulados"]) == (422, [pulado])
        await db.rollback()
        await db.refresh(admin)
        q = select(BlingOrder.item_codigo).where(BlingOrder.numero == "95501")
        assert (await db.execute(q)).scalar_one() == "x100.ci"

        r = await client.post(f"{rota}enfileirar", json={"numeros": ["95501", "95502"]})
        assert r.status_code == 200, r.text
        assert (r.json()["pedidos_ok"], r.json()["pulados"]) == (1, [pulado])
    assert [c.numeros for c in await _comandos_nf(db)] == [["95502"]]
    assert await _marcas(db, "95501") is None


async def test_falha_no_lote_de_etiquetas_so_a_dela(
    db: AsyncSession, admin, duas_lojas, sem_bling, ligar, client, monkeypatch
):
    """A etiqueta que espera a DUIMP vai para as falhas; as outras do lote ficam gravadas."""
    from app.models import NfEtiquetaArquivo
    from tests.test_nf_command import _lote_pdf

    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    for n in ("95501", "95502"):
        await db.execute(
            update(BlingOrder).where(BlingOrder.numero == n).values(numeroloja=f"260808LOTE{n}")
        )
    await db.commit()
    vazias = [""] * 15
    pdf = _lote_pdf([
        ["DESTINATÁRIO", "Cleso Menezes", f"Pedido: 260808LOTE{n}", *vazias, "REMETENTE", "Loja"]
        for n in ("95501", "95502")
    ])

    async def subir() -> dict:
        r = await client.post(
            "/api/nf-cadastro/agent/etiqueta-lote",
            files={"file": ("lote.pdf", pdf, "application/pdf")},
            headers={"X-Agent-Token": _TOKEN},
        )
        assert r.status_code == 200, r.text
        return r.json()

    gravadas = select(NfEtiquetaArquivo.pedido_bling).order_by(NfEtiquetaArquivo.pedido_bling)
    ligar(so_produto=True)
    with monkeypatch.context() as mp:
        await _quebrar(db, mp, "duimp_padrao_dos_produtos")
        um = await subir()
    assert (um["casadas"], um["falhas"]) == (["95502"], [{"numero": "95501", "erro": _ESPERE}])
    assert (await db.execute(gravadas)).scalars().all() == ["95502"]
    assert (await subir())["casadas"] == ["95501", "95502"]


async def test_desligada_o_lote_de_etiquetas_e_o_de_antes(
    db: AsyncSession, admin, duas_lojas, sem_bling, ligar, client, monkeypatch
):
    """Desligada: o erro de banco ao ler a DUIMP derruba o lote, como antes, e não há SAVEPOINT."""
    from tests.test_nf_command import _lote_pdf

    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    await db.execute(
        update(BlingOrder).where(BlingOrder.numero == "95501").values(numeroloja="260808LOTE1")
    )
    await db.commit()
    pdf = _lote_pdf([["DESTINATÁRIO", "Cleso Menezes", "Pedido: 260808LOTE1"]])

    async def subir():
        return await client.post(
            "/api/nf-cadastro/agent/etiqueta-lote",
            files={"file": ("lote.pdf", pdf, "application/pdf")},
            headers={"X-Agent-Token": _TOKEN},
        )

    with monkeypatch.context() as mp:
        await _quebrar(db, mp, "duimp_padrao_dos_produtos")
        with pytest.raises(Exception, match="division by zero"):
            await subir()
    with _Comandos() as c:
        r = await subir()
    assert r.json()["casadas"] == ["95501"]
    # os dois SAVEPOINTs (e os RELEASEs) que o lote já fazia antes da M-406, mais o da leitura do
    # nº da plataforma para o nome do arquivo (M-1072, nf_etiqueta_nome): nenhum da M-406
    assert len([x for x in c if "savepoint" in x]) == 6


# ── revisão de 03/12: o kit sem "+" com a composição ainda não lida ───────────

_NOVO = "b077.12.18"
_B077 = {"b077.12.18": 977001, "b077.12": 977002, "b077.18": 977003}
_DUIMP_077 = "b077 pela duimp 26BR0007770000-7"


@pytest_asyncio.fixture
async def kit_novo(db: AsyncSession, admin, duas_lojas, cena_m277):
    """Um kit que entrou depois do robô de domingo: sem nenhuma linha no cache da composição. As
    peças têm a DUIMP no produto e na Importação."""
    for sku, bid in _B077.items():
        db.add(_produto(
            admin, sku, cena_m277["mala_24"], formato="E" if sku == _NOVO else "S",
            bling_product_id=bid,
        ))  # fmt: skip
    for peca in ("b077.12", "b077.18"):
        db.add(ProdutoRegra(sku_base=peca, duimp_padrao=_DUIMP_077))
        db.add(ImportProduct(
            categoria="mala", sku=peca, custo_bling=Decimal("0"), duimp=_DUIMP_077
        ))  # fmt: skip
    for i, (numero, loja) in enumerate((("95511", "955001"), ("95512", "955002"))):
        await robo_nf._seed_pedido(db, numero=numero, loja=loja, sku=_NOVO, bling_id=955200 + i)
    await db.commit()
    yield
    await db.execute(
        delete(BlingKitComponent).where(BlingKitComponent.kit_bling_product_id == _B077[_NOVO])
    )
    await db.commit()


async def _ler_composicao(db: AsyncSession) -> None:
    db.add_all(
        BlingKitComponent(
            kit_bling_product_id=_B077[_NOVO], component_bling_product_id=_B077[peca]
        )
        for peca in ("b077.12", "b077.18")
    )
    await db.commit()


async def test_kit_ainda_nao_lido_espera_so_o_pedido_dele(
    db: AsyncSession, admin, kit_novo, sem_bling, ligar, client, auth_as
):
    """A composição que ainda não veio do Bling não é "kit sem peças": o pedido espera (os outros
    saem), a etiqueta falha, e os dois saem com a DUIMP das peças quando ela entra."""
    auth_as(admin)
    assert await _observacao(db, "95511") == _DUIMP_077  # desligada, como sempre
    ligar(so_produto=True)
    with capture_logs() as logs:
        resumo = await run_auto_enfileirar_nf()
    assert (resumo["duimp_nao_lida"], resumo["pulados"]) == (1, 0)
    avisos = [x for x in logs if x["event"] == "nf_duimp_nao_lida"]
    assert [(x["pedidos"], _NOVO in x["motivo"]) for x in avisos] == [(["95511"], True)]
    # o outro com DUIMP (95501) e o do mesmo kit num faturador sem DUIMP (95512) saíram
    saiu = sorted(n for c in await _comandos_nf(db) for n in c.numeros)
    assert saiu == ["95501", "95502", "95512"]
    assert await _marcas(db, "95511") is None
    await db.refresh(admin)
    r = await client.post("/api/nf-cadastro/faturamento/enfileirar", json={"numeros": ["95511"]})
    assert r.status_code == 422 and _NOVO in r.json()["detail"]["pulados"][0]["motivo"]
    with pytest.raises(g.DuimpNaoLidaError, match=_NOVO):
        await nf_router._duimp_do_pedido(db, "95511")
    um = (await client.get(f"/api/produto-regras/{_NOVO}")).json()
    assert (um["duimp_herdada"], um["duimp_herdada_origem"]) == (None, None)

    await _ler_composicao(db)
    await run_auto_enfileirar_nf()
    assert (await _marcas(db, "95511"))[0] == "processando"
    assert await _observacao(db, "95511") == _DUIMP_077
    assert await nf_router._duimp_do_pedido(db, "95511") == _DUIMP_077


async def test_kit_ainda_nao_lido_com_a_propria_sai(db: AsyncSession, kit_novo, ligar):
    """A DUIMP digitada no kit basta. Kit que o Bling não tem (nada a ler) é como o simples."""
    ligar(so_produto=True)
    db.add(ProdutoRegra(sku_base=_NOVO, duimp_padrao="kit pela duimp propria"))
    await db.commit()
    assert await _observacao(db, "95511") == "kit pela duimp propria"
    assert await g._duimp_por_sku(db, {"b005.12.20"}) == {"b005.12.20": _MSG_MALA}


async def test_kit_ainda_nao_lido_na_conferencia(db: AsyncSession, kit_novo, ligar):
    """Antes de ligar, ele aparece na aba "Só o produto" sem texto nenhum, e não na "Segmento"."""
    abas = {a.titulo: a for a in await conferencia.conferir(db)}
    linha = next(x for x in abas["Só o produto"].linhas if x[0] == _NOVO)
    assert linha[2:] == (_DUIMP_077, "Importação", "—", "—", "Some")
    assert _NOVO not in {x[0] for x in abas["Segmento"].linhas}


async def test_kit_ainda_nao_lido_nao_para_a_carga(db: AsyncSession, kit_novo, ligar):
    ligar(so_produto=True)
    assert _NOVO in await carga.duimp_da_nota(db, {_NOVO, "x100.ci"})
