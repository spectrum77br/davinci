"""M-301 (02/12/2026): a regra única da falta de DUIMP ou NCM no produto do pedido, as duas chaves
(NF_EXIGIR_DUIMP e NF_EXIGIR_NCM, nascem "desligado") e a conferência de quantos pedidos parariam.

Itens do pedido: 1 (função única, sem repetir, consultas em lote: 2 e 200 pedidos), 2 (peças:
simples, kit pela composição com e sem "+", "+" sem composição, kit que não abre), 3 (DUIMP só da
peça Novo, só a do PRODUTO — M-308: a da Importação, exata ou antes do 1º ponto, o segmento e só
espaços não contam), 4 (NCM de toda peça; o da Importação não conta; kit com o seu), 5 (sem código
e fora do Estoque não seguram), 6 (Em aberto, sem nota, sem etiqueta, fora da fila), 7 (os três
modos; desligadas = nenhuma consulta), 8 (299 e 300 produtos com NCM), 9 (falha = ninguém segurado
+ sino por hora; a composição vazia; erro num pedido só), 10 (textos), 11 (conferência: resumo,
Excel de duas abas, não grava, 403).
M-308 (no fim): só a DUIMP do produto conta (igual ao segmento, digitada e pela carga, vale;
observação sem número vale), kit com a dele, b002.12.18 abrindo e sem abrir, o mínimo de 300
códigos com DUIMP (0, 299 e 300, com o NCM em ativo), Importação vazia e com erro, a conferência
com a marca "Falta (está na Importação)" e com menos de 300, e nenhuma consulta a mais com a chave
da DUIMP desligada.
Só dados FALSOS; nenhuma rede, nenhuma nota.
"""

from __future__ import annotations

import io
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
import pytest_asyncio
from openpyxl import load_workbook
from sqlalchemy import delete, event, func, insert, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.testing import capture_logs

from app.config import Settings, get_settings
from app.models import (
    Alert,
    BlingKitComponent,
    BlingOrder,
    ImportProduct,
    NfCommand,
    NfEtiquetaArquivo,
    NfFaturamento,
    NfNota,
    Product,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    ProdutoRegraCondicao,
    Segment,
    StoreInfo,
    User,
    UserRole,
    UserStatus,
)
from app.models.produto_cadastro import CHAVE_CONDICAO, CHAVE_TAG_ENVIO
from app.services import nf_falta_duimp_ncm as r
from app.services import nf_falta_duimp_ncm_conferencia as conf_mod
from tests.conftest import TEST_SCHEMA, _test_engine


@pytest.fixture(autouse=True)
def _duimp_com_a_importacao(monkeypatch: pytest.MonkeyPatch) -> None:
    """M-516 (06/12/2026): a "Só o produto" (NF_DUIMP_SO_PRODUTO) passou a nascer ligada. Este
    módulo foi escrito com a regra de antes (a DUIMP da Importação primeiro) e desliga a chave só
    nele (o teste que liga, liga por cima); o padrão novo e a volta estão em
    test_nf_duimp_so_produto_m406."""
    monkeypatch.setattr(get_settings(), "nf_duimp_so_produto", False)


D, N = r.TIPO_DUIMP, r.TIPO_NCM
NCM_OK = "85171300"
_BID = {  # composição (cache bling_kit_components)
    "b002.12.18": 930101,
    "b002.12": 930102,
    "b002.18": 930103,
    "dg115.sp+a003.sp": 930104,
    "c1.sp": 930105,
    "c2.sp": 930106,
}

# (sku, condição, formato, situação)
_PRODUTOS = [
    ("ucm001m1.110", "Novo", None, "A"),
    ("dg1021.ci", "Avulso", None, "A"),  # o pedido vem com dg1021.pi (outra tag)
    ("uco001m1.220", "Novo", None, "A"),
    ("x100.ci", "Novo", None, "A"),  # DUIMP padrão (chave x100)
    ("x200.ci", "Novo", None, "A"),  # só na Importação, código exato (M-308: falta)
    ("x300.ci", "Novo", None, "A"),  # só na Importação, antes do 1º ponto (x300.pi; M-308: falta)
    ("x400.ci", "Novo", None, "A"),  # só o texto do segmento
    ("x500.ci", "Salvado", None, "A"),  # sem DUIMP: não é Novo
    ("x600.ci", None, None, "A"),  # sem condição e sem NCM
    ("x700.ci", "Novo", None, "A"),  # DUIMP padrão só com espaços
    ("x800.ci", "Salvado", None, "A"),  # NCM só na Importação
    ("x901.ci", "Novo", None, "E"),  # excluído: fora do Estoque
    ("b002.12.18", None, "E", "A"),  # kit sem "+" (composição)
    ("b002.12", "Novo", None, "A"),
    ("b002.18", "Novo", None, "A"),
    ("k1.sp", "Novo", None, "A"),
    ("k2.sp", "Novo", None, "A"),
    ("k1.sp+k2.sp", None, "E", "A"),  # kit "+" sem composição
    ("kk.sp", "Novo", None, "A"),
    ("kx.sp", "Novo", None, "A"),
    ("kk.sp+kx.sp", None, "E", "A"),  # kit com DUIMP e NCM dele
    ("b005.12.20", None, "E", "A"),  # kit que não abre em peças
    ("dg115.sp+a003.sp", None, "E", "A"),  # composição (c1, c2) vence o "+"
    ("dg115.sp", None, None, "A"),
    ("a003.sp", None, None, "A"),
    ("c1.sp", "Novo", None, "A"),
    ("c2.sp", "Novo", None, "A"),
]

# chave → (DUIMP padrão, NCM)
_REGRAS = {
    "ucm001m1.110": (None, NCM_OK),
    "x100": ("DUIMP 26BR0000000100-1", NCM_OK),
    "x200": (None, NCM_OK),
    "x300": (None, NCM_OK),
    "x400": (None, NCM_OK),
    "x500": (None, NCM_OK),
    "x700": ("   ", NCM_OK),
    "k1": (None, NCM_OK),
    "k2": ("DUIMP K2", NCM_OK),
    "kk+kx": ("DUIMP DO KIT", NCM_OK),
    "kx+kk": (None, NCM_OK),  # o mesmo par, outro kit: só o NCM digitado nele
    "c1": ("DUIMP C1", NCM_OK),
    "c2": ("DUIMP C2", NCM_OK),
}

# Os pedidos do cenário → as faltas esperadas (as duas chaves).
_PEDIDOS = {
    "900001": ["ucm001m1.110"],
    "900002": ["dg1021.pi"],
    "900003": ["uco001m1.220"],
    "900004": ["x100.ci", "x200.ci", "x300.ci", "x500.ci"],
    "900005": ["x400.ci"],
    "900006": ["x600.ci"],
    "900007": ["x700.ci"],
    "900008": ["x800.ci"],
    "900009": ["b002.12.18"],
    "900010": ["k1.sp+k2.sp"],
    "900011": ["kk.sp+kx.sp"],
    "900012": ["b005.12.20"],
    "900013": ["fora.ci", None, "", "  "],
    "900014": ["k1.sp+zz9.sp"],
    "900015": ["dg115.sp+a003.sp"],
    "900016": ["x901.ci"],
    "900017": ["ucm001m1.110", " UCM001M1.110 ", "k1.sp+k2.sp"],
    "900018": ["kx.sp+kk.sp"],
}
_ESPERADO = {
    "900001": ((D, "ucm001m1.110"),),
    "900002": ((N, "dg1021.pi"),),
    "900003": ((D, "uco001m1.220"), (N, "uco001m1.220")),
    "900004": ((D, "x200.ci"), (D, "x300.ci")),  # M-308: a da Importação não conta
    "900005": ((D, "x400.ci"),),
    "900006": ((N, "x600.ci"),),
    "900007": ((D, "x700.ci"),),
    "900008": ((N, "x800.ci"),),
    "900009": ((D, "b002.12"), (N, "b002.12"), (D, "b002.18"), (N, "b002.18")),
    "900010": ((D, "k1.sp"),),
    "900012": ((N, "b005.12.20"),),
    "900014": ((D, "k1.sp"),),
    "900017": ((D, "k1.sp"), (D, "ucm001m1.110")),
    "900018": ((D, "kk.sp"), (D, "kx.sp")),  # o NCM do kit vale; a DUIMP, não
}


def _tuplas(res: dict) -> dict:
    return {n: tuple((f.tipo, f.sku) for f in fs) for n, fs in res.items()}


@pytest_asyncio.fixture
async def admin(db: AsyncSession) -> User:
    email = f"adm-{uuid.uuid4().hex[:6]}@davinci-test.com"
    u = User(open_id=f"email:{email}", email=email, role=UserRole.ADMIN, status=UserStatus.ACTIVE)
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


async def _encher_duimp(db: AsyncSession, total: int) -> None:
    """M-308: deixa `total` códigos com DUIMP no produto (completa com chaves de enchimento)."""
    await db.execute(delete(ProdutoRegra).where(ProdutoRegra.sku_base.like("zzduimp%")))
    tem = await db.scalar(
        select(func.count())
        .select_from(ProdutoRegra)
        .where(func.btrim(func.coalesce(ProdutoRegra.duimp_padrao, "")) != "")
    )
    falta = total - int(tem or 0)
    assert falta >= 0
    if falta:
        await db.execute(
            insert(ProdutoRegra),
            [{"sku_base": f"zzduimp{i:04d}", "duimp_padrao": "DUIMP ZZ"} for i in range(falta)],
        )
    await db.commit()


async def _encher_ncm(db: AsyncSession, total: int) -> None:
    """Deixa `total` produtos com NCM no banco (completa com chaves de enchimento)."""
    await db.execute(delete(ProdutoRegra).where(ProdutoRegra.sku_base.like("zzncm%")))
    tem = await db.scalar(
        select(func.count()).select_from(ProdutoRegra).where(ProdutoRegra.ncm.is_not(None))
    )
    falta = total - int(tem or 0)
    assert falta >= 0
    if falta:
        await db.execute(
            insert(ProdutoRegra),
            [{"sku_base": f"zzncm{i:04d}", "ncm": NCM_OK} for i in range(falta)],
        )
    await db.commit()


@pytest_asyncio.fixture
async def cena(db: AsyncSession, admin: User):
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    cond = ProdutoCadastroTipo(nome="Condição", chave=CHAVE_CONDICAO)
    db.add_all([tag, cond])
    await db.flush()
    db.add_all(
        ProdutoCadastro(tipo_id=tag.id, nome=t) for t in (".cd", ".ci", ".pi", ".ra", ".sa", ".sp")
    )
    fixas = {n: ProdutoCadastro(tipo_id=cond.id, nome=n) for n in ("Avulso", "Novo", "Salvado")}
    db.add_all(fixas.values())
    seg = Segment(name="Celular", slug="celular", duimp_padrao="texto do segmento celular")
    db.add(seg)
    await db.flush()
    from app.services.produto_regras import sku_base

    tags = [".cd", ".ci", ".pi", ".ra", ".sa", ".sp"]
    marcadas: set[str] = set()
    for sku, condicao, formato, situacao in _PRODUTOS:
        db.add(
            Product(
                user_id=admin.id,
                sku=sku,
                name=f"Produto {sku}",
                formato=formato,
                situacao=situacao,
                segment_id=seg.id,
                bling_product_id=_BID.get(sku),
            )
        )
        base = sku_base(sku, tags)
        if condicao and base not in marcadas:
            marcadas.add(base)
            db.add(ProdutoRegraCondicao(sku_base=base, condicao_id=fixas[condicao].id))
    db.add_all(ProdutoRegra(sku_base=b, duimp_padrao=d, ncm=n) for b, (d, n) in _REGRAS.items())
    db.add_all(
        [
            ImportProduct(
                categoria="celular",
                sku="x200.ci",
                custo_bling=Decimal("0"),
                duimp="DUIMP X200 da Importação",
            ),
            ImportProduct(
                categoria="celular",
                sku="x300.pi",
                custo_bling=Decimal("0"),
                duimp="DUIMP X300 da Importação",
            ),
            ImportProduct(
                categoria="celular", sku="x800.ci", custo_bling=Decimal("0"), ncm="8517.13.00"
            ),
            BlingKitComponent(
                kit_bling_product_id=_BID["b002.12.18"], component_bling_product_id=_BID["b002.12"]
            ),
            BlingKitComponent(
                kit_bling_product_id=_BID["b002.12.18"], component_bling_product_id=_BID["b002.18"]
            ),
            BlingKitComponent(
                kit_bling_product_id=_BID["dg115.sp+a003.sp"],
                component_bling_product_id=_BID["c1.sp"],
            ),
            BlingKitComponent(
                kit_bling_product_id=_BID["dg115.sp+a003.sp"],
                component_bling_product_id=_BID["c2.sp"],
            ),
        ]
    )
    await db.commit()
    yield fixas
    await db.execute(
        delete(BlingKitComponent).where(
            BlingKitComponent.kit_bling_product_id.in_(list(_BID.values()))
        )
    )
    await db.commit()


@pytest.fixture
def chaves(monkeypatch):
    """As duas chaves só neste teste (começam como nascem: desligadas)."""

    def _ligar(duimp: str = "desligado", ncm: str = "desligado") -> None:
        monkeypatch.setattr(get_settings(), "nf_exigir_duimp", duimp)
        monkeypatch.setattr(get_settings(), "nf_exigir_ncm", ncm)

    _ligar()
    return _ligar


def _pedido(
    numero: str,
    skus: list[str | None],
    *,
    situacao: str = "6",
    loja: str = "L301",
    data: datetime | None = None,
) -> list[BlingOrder]:
    return [
        BlingOrder(
            numero=numero,
            data=data or datetime.now(UTC) - timedelta(hours=2),
            loja=loja,
            numeroloja=f"MKT-{numero}",
            situacao=situacao,
            item_index=i,
            item_codigo=sku,
            item_descricao=f"Item {sku}",
            item_quantidade=1,
        )
        for i, sku in enumerate(skus)
    ]


class _Contador:
    """Conta os comandos SQL mandados ao banco de teste."""

    def __init__(self) -> None:
        self.n = 0

    def _conta(self, *_a, **_k) -> None:
        self.n += 1

    def __enter__(self):
        event.listen(_test_engine.sync_engine, "before_cursor_execute", self._conta)
        return self

    def __exit__(self, *_exc) -> None:
        event.remove(_test_engine.sync_engine, "before_cursor_execute", self._conta)


# ── 10. textos (puros) ──────────────────────────────────────────────────────────


def _f(*pares: tuple[str, str]) -> list[r.Falta]:
    return [r.Falta(t, s) for t, s in pares]


def test_textos_um_de_cada():
    assert r.textos(_f((D, "ucm001m1.110"))) == r.Textos(
        "Falta a DUIMP: ucm001m1.110", "falta a DUIMP do produto ucm001m1.110"
    )
    assert r.textos(_f((N, "dg1021.pi"))) == r.Textos(
        "Falta o NCM: dg1021.pi", "falta o NCM do produto dg1021.pi"
    )
    assert r.textos(_f((D, "uco001m1.220"), (N, "uco001m1.220"))) == r.Textos(
        "Faltam a DUIMP e o NCM: uco001m1.220",
        "faltam a DUIMP e o NCM do produto uco001m1.220",
    )
    assert r.textos([]) is None


def test_textos_varios_a_z_ate_3_e_mais_n():
    # A–Z (números em ordem), sem repetir
    t = r.textos(_f((N, "dg1038.pi"), (N, "dg1011.pi"), (N, "dg1021.pi"), (N, "dg1011.pi")))
    assert t == r.Textos(
        "Falta o NCM: dg1011.pi, dg1021.pi e dg1038.pi",
        "falta o NCM dos produtos dg1011.pi, dg1021.pi e dg1038.pi",
    )
    assert r.textos(_f((D, "b2"), (D, "a1"))).longo == "falta a DUIMP dos produtos a1 e b2"
    cinco = r.textos(_f(*[(N, f"z{i}") for i in (5, 3, 1, 4, 2)]))
    assert cinco.curto == "Falta o NCM: z1, z2, z3 e mais 2"
    assert cinco.longo == "falta o NCM dos produtos z1, z2, z3 e mais 2"


def test_textos_um_trecho_por_falta_com_virgula():
    t = r.textos(
        _f(
            (N, "dg1021.pi"),
            (D, "uco001m1.220"),
            (N, "uco001m1.220"),
            (D, "ucm001m1.110"),
        )
    )
    assert t.curto == (
        "Falta a DUIMP: ucm001m1.110, falta o NCM: dg1021.pi, faltam a DUIMP e o NCM: uco001m1.220"
    )
    assert t.longo == (
        "falta a DUIMP do produto ucm001m1.110, falta o NCM do produto dg1021.pi, "
        "faltam a DUIMP e o NCM do produto uco001m1.220"
    )
    assert "bling" not in (t.curto + t.longo).lower()


def test_bloqueio_do_pedido_e_o_campo_do_painel():
    faltas = _f((D, "ucm001m1.110"), (N, "dg1021.pi"))
    # só a DUIMP em ativo: o bloqueio é dela (o texto só traz essa)
    b = r.bloqueio_do_pedido(faltas, r.Modos(duimp=r.ATIVO, ncm=r.OBSERVAR))
    assert (b.modo, b.texto, b.texto_longo, b.skus) == (
        "ativo",
        "Falta a DUIMP: ucm001m1.110",
        "falta a DUIMP do produto ucm001m1.110",
        ["ucm001m1.110"],
    )
    assert b.painel() == {
        "modo": "ativo",
        "texto": "Falta a DUIMP: ucm001m1.110",
        "skus": ["ucm001m1.110"],
    }
    # nada em ativo: só mostra (observar)
    b = r.bloqueio_do_pedido(faltas, r.Modos(duimp=r.DESLIGADO, ncm=r.OBSERVAR))
    assert (b.modo, b.texto) == ("observar", "Falta o NCM: dg1021.pi")
    assert r.bloqueio_do_pedido(faltas, r.Modos()) is None


# ── 7. as chaves ────────────────────────────────────────────────────────────────


def test_chaves_nascem_desligadas_e_valor_errado_e_desligado():
    campos = Settings.model_fields
    assert campos["nf_exigir_duimp"].default == "desligado"
    assert campos["nf_exigir_ncm"].default == "desligado"
    assert r.modo(" ATIVO ") == "ativo"
    assert r.modo("Observar") == "observar"
    for errado in ("", None, "ligado", "true", "sim", "1", "ativado"):
        assert r.modo(errado) == "desligado"


def test_modos_em_vigor_lidos_do_env(chaves):
    assert r.modos_em_vigor() == r.Modos("desligado", "desligado")
    chaves(duimp="observar", ncm="ATIVO")
    assert r.modos_em_vigor() == r.Modos("observar", "ativo")
    chaves(duimp="qualquer", ncm="ativo ")
    assert r.modos_em_vigor() == r.Modos("desligado", "ativo")


def test_texto_do_minimo_de_ncm_e_o_do_pedido_sem_singular():
    """Item 8: "Só N produtos com NCM (mínimo 300)." — o texto exato, também com N = 1 e 0."""
    assert r.texto_minimo_ncm(299) == "Só 299 produtos com NCM (mínimo 300)."
    assert r.texto_minimo_ncm(1) == "Só 1 produtos com NCM (mínimo 300)."
    assert r.texto_minimo_ncm(0) == "Só 0 produtos com NCM (mínimo 300)."


class _SessaoQueNaoPodeConsultar:
    def __getattr__(self, nome):
        raise AssertionError(f"consultou o banco com as chaves desligadas ({nome})")


async def test_desligadas_nenhuma_consulta(chaves):
    for valores in (("desligado", "desligado"), ("errado", ""), ("DESLIGADO", "nao")):
        chaves(*valores)
        res = await r.avaliar(_SessaoQueNaoPodeConsultar(), ["1", "2"])
        assert res.bloqueios == {} and not res.falhou and res.aviso is None
        assert res.modos.desligadas


# ── 1 a 5. a função única ───────────────────────────────────────────────────────


async def test_faltas_por_pedido_cenario_inteiro(db: AsyncSession, cena):
    res = await r.faltas_por_pedido(db, _PEDIDOS)
    assert _tuplas(res) == _ESPERADO


async def test_faltas_so_de_um_tipo(db: AsyncSession, cena):
    so_ncm = _tuplas(await r.faltas_por_pedido(db, _PEDIDOS, tipos=[N]))
    assert so_ncm == {
        n: tuple(f for f in fs if f[0] == N)
        for n, fs in _ESPERADO.items()
        if any(f[0] == N for f in fs)
    }
    so_duimp = _tuplas(await r.faltas_por_pedido(db, _PEDIDOS, tipos=[D]))
    assert so_duimp == {
        n: tuple(f for f in fs if f[0] == D)
        for n, fs in _ESPERADO.items()
        if any(f[0] == D for f in fs)
    }
    assert await r.faltas_por_pedido(db, _PEDIDOS, tipos=[]) == {}


async def test_pecas_e_estoque(db: AsyncSession, cena, admin: User):
    leitura = await r.ler(
        db, ["b002.12.18", "k1.sp+k2.sp", "b005.12.20", "dg115.sp+a003.sp", "x100.ci"]
    )
    assert leitura.abrir("b002.12.18") == (True, ["b002.12", "b002.18"])  # sem "+": composição
    assert leitura.abrir("dg115.sp+a003.sp") == (True, ["c1.sp", "c2.sp"])  # composição vence
    assert leitura.abrir("k1.sp+k2.sp") == (True, ["k1.sp", "k2.sp"])  # sem composição: "+"
    assert leitura.abrir("b005.12.20") == (False, ["b005.12.20"])  # não abre: simples
    assert leitura.abrir("x100.ci") == (False, ["x100.ci"])
    # Estoque em qualquer tag (dg1021.pi pelo dg1021.ci); excluído e sem cadastro: fora
    leitura = await r.ler(db, ["dg1021.pi", "x901.ci", "fora.ci"])
    assert leitura.no_estoque_("dg1021.pi")
    assert not leitura.no_estoque_("x901.ci")
    assert not leitura.no_estoque_("fora.ci")
    # o corte pelo começo do código: "_" e "%" são letras comuns; maiúscula e espaço não contam
    db.add_all([Product(user_id=admin.id, sku=s, name=s) for s in (" AB_C.CI ", "zz1.sp + zz2.ra")])
    await db.commit()
    assert await r._bases_no_estoque(db, {"ab_c", "abxc", "zz1+zz2", "zz1"}) == {
        "ab_c",
        "zz1+zz2",
    }


async def test_duimp_nao_usa_o_segmento_nem_a_obs_do_faturador(db: AsyncSession, cena):
    from app.services import nf_emissao_gerar as g

    # a nota levaria o texto do segmento (_duimp_por_sku), mas ele não conta como DUIMP
    assert (await g._duimp_por_sku(db, {"x400.ci"})) == {"x400.ci": "texto do segmento celular"}
    res = await r.faltas_por_pedido(db, {"p": ["x400.ci"]})
    assert _tuplas(res) == {"p": ((D, "x400.ci"),)}


async def test_consultas_em_lote_2_e_200_pedidos(db: AsyncSession, cena):
    dois = {"1": ["ucm001m1.110"], "2": ["b002.12.18", "k1.sp+k2.sp"]}
    duzentos = {str(i): list(_PEDIDOS[list(_PEDIDOS)[i % len(_PEDIDOS)]]) for i in range(200)}
    with _Contador() as c2:
        r2 = await r.faltas_por_pedido(db, dois)
    with _Contador() as c200:
        r200 = await r.faltas_por_pedido(db, duzentos)
    assert c2.n == c200.n <= 10, (c2.n, c200.n)
    assert len(r2) == 2
    assert len(r200) == sum(1 for i in range(200) if list(_PEDIDOS)[i % len(_PEDIDOS)] in _ESPERADO)


async def test_erro_num_pedido_so_ele_passa(db: AsyncSession, cena, monkeypatch):
    original = r.Leitura.faltas_do_codigo

    def _quebra(self, codigo, tipos):
        if codigo == "uco001m1.220":
            raise ValueError("defeito só neste código")
        return original(self, codigo, tipos)

    monkeypatch.setattr(r.Leitura, "faltas_do_codigo", _quebra)
    res = _tuplas(await r.faltas_por_pedido(db, _PEDIDOS))
    assert "900003" not in res
    assert res == {n: fs for n, fs in _ESPERADO.items() if n != "900003"}


# ── 6. quais pedidos ────────────────────────────────────────────────────────────


async def test_elegiveis_em_aberto_sem_nota_sem_etiqueta_fora_da_fila(db: AsyncSession):
    agora = datetime.now(UTC)
    pedidos = {f"8000{i:02d}": "6" for i in range(1, 13)}
    pedidos["800002"] = "15"
    for numero, sit in pedidos.items():
        db.add_all(_pedido(numero, ["x100.ci"], situacao=sit))
    db.add(NfNota(chave="1" * 44, numero="1", pedido_bling="800003", xml=b"<x/>"))
    db.add_all(
        [
            NfFaturamento(pedido_bling="800004", status_faturamento="ok"),
            NfFaturamento(pedido_bling="800005", status_faturamento="erro"),
            NfFaturamento(pedido_bling="800006", status_etiqueta="processando"),
            NfFaturamento(pedido_bling="800012", status_faturamento="processando"),
        ]
    )
    db.add(
        NfEtiquetaArquivo(
            pedido_bling="800007", filename="e.pdf", content_type="application/pdf", blob=b"%PDF"
        )
    )

    def _cmd(numero: str, **kw) -> NfCommand:
        return NfCommand(numeros=[numero], planilha=b"x", nome_arquivo="p.csv", **kw)

    db.add_all(
        [
            _cmd("800008", status="pending"),
            _cmd("800009", status="failed", attempts=1, completed_at=agora),
            _cmd("800010", status="failed", attempts=3, completed_at=agora),
            _cmd("800011", status="done", completed_at=agora),
        ]
    )
    await db.commit()
    res = await r.elegiveis(db, list(pedidos) + ["inexistente"])
    assert res == {"800001", "800005", "800010", "800011", "800012"}
    assert await r.elegiveis(db, []) == set()
    # os caminhos à mão (planilha nova): o falho que o recuperador ainda devolveria não conta
    # como vivo; o pendente, sim
    res = await r.elegiveis(db, list(pedidos), falho_vivo=False)
    assert res == {"800001", "800005", "800009", "800010", "800011", "800012"}


# ── 7, 8 e 9. avaliar ───────────────────────────────────────────────────────────


async def _pedidos_em_aberto(db: AsyncSession) -> list[str]:
    for numero, skus in _PEDIDOS.items():
        db.add_all(_pedido(numero, skus))
    await db.commit()
    return list(_PEDIDOS)


async def _alertas(db: AsyncSession) -> list[Alert]:
    return list(
        (await db.execute(select(Alert).execution_options(populate_existing=True))).scalars().all()
    )


async def test_avaliar_os_tres_modos(db: AsyncSession, cena, chaves):
    await _encher_ncm(db, 300)
    await _encher_duimp(db, 300)  # M-308: o mínimo da DUIMP
    numeros = await _pedidos_em_aberto(db)
    # observar nas duas: ninguém segurado, todos com o bloqueio "observar"
    chaves(duimp="observar", ncm="observar")
    res = await r.avaliar(db, numeros)
    assert res.bloqueados == set()
    assert {n: b.modo for n, b in res.bloqueios.items()} == dict.fromkeys(_ESPERADO, "observar")
    # DUIMP em ativo, NCM em observar: segura só quem tem falta de DUIMP; o texto só a DUIMP
    chaves(duimp="ativo", ncm="observar")
    res = await r.avaliar(db, numeros)
    com_duimp = {n for n, fs in _ESPERADO.items() if any(f[0] == D for f in fs)}
    assert res.bloqueados == com_duimp
    assert res.bloqueio("900003").texto == "Falta a DUIMP: uco001m1.220"
    assert res.bloqueio("900002").modo == "observar"
    assert res.bloqueio("900002").texto == "Falta o NCM: dg1021.pi"
    # as duas em ativo
    chaves(duimp="ativo", ncm="ativo")
    res = await r.avaliar(db, numeros)
    assert res.bloqueados == set(_ESPERADO)
    assert res.bloqueio("900003").painel() == {
        "modo": "ativo",
        "texto": "Faltam a DUIMP e o NCM: uco001m1.220",
        "skus": ["uco001m1.220"],
    }
    assert res.bloqueio("900009").texto_longo == (
        "faltam a DUIMP e o NCM dos produtos b002.12 e b002.18"
    )
    # só o NCM ligado: a DUIMP não conta
    chaves(duimp="desligado", ncm="ativo")
    res = await r.avaliar(db, numeros)
    assert res.bloqueados == {n for n, fs in _ESPERADO.items() if any(f[0] == N for f in fs)}
    assert not res.falhou and await _alertas(db) == []


async def test_avaliar_so_pedidos_do_item_6(db: AsyncSession, cena, chaves):
    await _encher_ncm(db, 300)
    await _encher_duimp(db, 300)  # M-308: o mínimo da DUIMP
    chaves(duimp="ativo", ncm="ativo")
    db.add_all(_pedido("700001", ["ucm001m1.110"]))
    db.add_all(_pedido("700002", ["ucm001m1.110"], situacao="15"))
    db.add_all(_pedido("700003", ["ucm001m1.110"]))
    db.add(NfFaturamento(pedido_bling="700003", status_faturamento="ok"))
    db.add_all(_pedido("700004", ["ucm001m1.110"]))
    db.add(NfFaturamento(pedido_bling="700004", status_faturamento="erro", erro_faturamento="x"))
    await db.commit()
    res = await r.avaliar(db, ["700001", "700002", "700003", "700004"])
    assert res.bloqueados == {"700001", "700004"}


async def test_minimo_de_ncm_299_e_300(db: AsyncSession, cena, chaves):
    numeros = await _pedidos_em_aberto(db)
    chaves(duimp="desligado", ncm="ativo")
    await _encher_ncm(db, 299)
    with capture_logs() as logs:
        res = await r.avaliar(db, numeros)
    await db.commit()
    assert res.bloqueios == {} and not res.falhou
    assert res.modos.ncm == "desligado"
    assert res.aviso == "Só 299 produtos com NCM (mínimo 300)."
    assert any(
        e["event"] == "nf_exigir_ncm_abaixo_do_minimo" and e["produtos_com_ncm"] == 299
        for e in logs
    )
    alertas = await _alertas(db)
    assert [(a.title, a.escopo) for a in alertas] == [
        ("Só 299 produtos com NCM (mínimo 300).", "adm")
    ]
    # a passada seguinte (2 min depois) não repete o aviso na mesma hora
    await r.avaliar(db, numeros)
    await db.commit()
    assert len(await _alertas(db)) == 1
    # em "observar": não vai ao sino
    await db.execute(delete(Alert))
    await db.commit()
    chaves(duimp="desligado", ncm="observar")
    res = await r.avaliar(db, numeros)
    await db.commit()
    assert res.aviso and res.bloqueios == {}
    assert await _alertas(db) == []
    # com 300: a chave vale
    chaves(duimp="desligado", ncm="ativo")
    await _encher_ncm(db, 300)
    res = await r.avaliar(db, numeros)
    assert res.aviso is None and res.modos.ncm == "ativo"
    assert res.bloqueados == {n for n, fs in _ESPERADO.items() if any(f[0] == N for f in fs)}


async def test_falha_ao_ler_ninguem_segurado_e_sino_por_hora(
    db: AsyncSession, cena, chaves, monkeypatch
):
    await _encher_ncm(db, 300)
    await _encher_duimp(db, 300)  # M-308: o mínimo da DUIMP
    numeros = await _pedidos_em_aberto(db)
    chaves(duimp="ativo", ncm="ativo")

    async def _quebra(*_a, **_k):
        raise RuntimeError("banco fora")

    monkeypatch.setattr(r, "ler", _quebra)
    res = await r.avaliar(db, numeros)
    assert res.falhou and res.bloqueios == {} and res.bloqueados == set()
    # a transação de quem chamou continua de pé (a leitura foi num savepoint)
    assert (await db.execute(text("SELECT 1"))).scalar() == 1
    await db.commit()
    alertas = await _alertas(db)
    assert [(a.title, a.message, a.escopo) for a in alertas] == [
        ("Conferência da DUIMP e do NCM falhou", "Nenhum pedido foi segurado.", "adm")
    ]
    await r.avaliar(db, numeros)
    await db.commit()
    assert len(await _alertas(db)) == 1  # até um por hora
    # o GET do Painel (avisar=False) não grava
    await db.execute(delete(Alert))
    await db.commit()
    res = await r.avaliar(db, numeros, avisar=False)
    await db.commit()
    assert res.falhou and await _alertas(db) == []


async def test_fonte_vazia_ninguem_segurado(db: AsyncSession, cena, chaves):
    """Item 9 com a M-308: a DUIMP saiu de "fonte toda vazia" — com 0 produtos com DUIMP vale o
    mínimo dela (só a DUIMP desliga) e o NCM segue. A composição toda vazia derruba qualquer
    chave."""
    await _encher_ncm(db, 300)
    numeros = await _pedidos_em_aberto(db)
    chaves(duimp="ativo", ncm="ativo")
    await db.execute(text("UPDATE produto_regras SET duimp_padrao = NULL"))
    await db.execute(text("UPDATE import_products SET duimp = NULL"))
    await db.commit()
    res = await r.avaliar(db, numeros)
    await db.commit()
    assert not res.falhou
    assert res.modos == r.Modos(duimp="desligado", ncm="ativo")
    assert res.aviso == "Só 0 produtos com DUIMP (mínimo 300)."
    assert res.bloqueados == {n for n, fs in _ESPERADO.items() if any(f[0] == N for f in fs)}
    assert [a.title for a in await _alertas(db)] == ["Só 0 produtos com DUIMP (mínimo 300)."]
    # com só o NCM ligado, a DUIMP vazia não importa (nem é contada)
    chaves(duimp="desligado", ncm="ativo")
    res = await r.avaliar(db, numeros)
    assert not res.falhou and res.bloqueados and res.aviso is None
    # a composição toda vazia derruba qualquer chave
    await db.execute(delete(BlingKitComponent))
    await db.commit()
    res = await r.avaliar(db, numeros)
    await db.commit()
    assert res.falhou and res.bloqueios == {}
    assert "Conferência da DUIMP e do NCM falhou" in [a.title for a in await _alertas(db)]


# ── 11. a conferência ───────────────────────────────────────────────────────────


async def _cena_conferencia(db: AsyncSession, admin: User) -> None:
    db.add(StoreInfo(user_id=admin.id, platform="ml", account_name="fiore", bling_store_id="L301"))
    await _pedidos_em_aberto(db)
    # fora do item 6, mas nos últimos 7 dias: entra só na conta dos 7 dias
    db.add_all(_pedido("600001", ["dg1021.pi"], situacao="15"))
    # Em aberto antigo (fora dos 7 dias): só na conta dos Em aberto
    db.add_all(_pedido("600002", ["x600.ci"], data=datetime.now(UTC) - timedelta(days=20)))
    # Em aberto com nota "ok": fora do item 6 (mas nos 7 dias)
    db.add_all(_pedido("600003", ["ucm001m1.110"]))
    db.add(NfFaturamento(pedido_bling="600003", status_faturamento="ok"))
    await db.commit()


async def test_conferencia_resumo_e_excel(
    db: AsyncSession, cena, chaves, client, auth_as, admin: User
):
    await _encher_ncm(db, 300)
    await _encher_duimp(db, 300)  # M-308: o mínimo da DUIMP
    await _cena_conferencia(db, admin)
    chaves(duimp="observar", ncm="xyz")
    auth_as(admin)
    resp = await client.get("/api/nf-cadastro/duimp-ncm/conferencia")
    assert resp.status_code == 200, resp.text
    j = resp.json()
    assert j["modos"] == {"duimp": "observar", "ncm": "desligado"}
    assert j["como_se_ativas"] is True
    assert j["produtos_com_ncm"] == 300 and j["aviso_ncm"] is None
    assert j["produtos_com_duimp"] == 300 and j["aviso_duimp"] is None  # M-308
    assert j["modos_que_valem"] == {"duimp": "observar", "ncm": "desligado"}
    assert j["fontes_vazias"] == []
    n_duimp = sum(1 for fs in _ESPERADO.values() if any(f[0] == D for f in fs))
    n_ncm = sum(1 for fs in _ESPERADO.values() if any(f[0] == N for f in fs))
    # Em aberto do item 6: os 17 do cenário + o antigo (600002, sem NCM)
    assert j["em_aberto_todos"] == len(_PEDIDOS) + 2
    assert j["em_aberto"] == {
        "conferidos": len(_PEDIDOS) + 1,
        "duimp": n_duimp,
        "ncm": n_ncm + 1,
        "total": len(_ESPERADO) + 1,
    }
    # 7 dias, qualquer situação: os 17 + o 600001 (NCM) + o 600003 (DUIMP)
    assert j["ultimos_7_dias"] == {
        "conferidos": len(_PEDIDOS) + 2,
        "duimp": n_duimp + 1,
        "ncm": n_ncm + 1,
        "total": len(_ESPERADO) + 2,
    }
    assert j["excel"] == "/api/nf-cadastro/duimp-ncm/conferencia.xlsx"

    resp = await client.get("/api/nf-cadastro/duimp-ncm/conferencia.xlsx")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith(conf_mod.XLSX_MEDIA)
    wb = load_workbook(io.BytesIO(resp.content))
    assert wb.sheetnames == ["Pedidos", "Produtos"]
    ped, prod = wb["Pedidos"], wb["Produtos"]
    assert "Chave da DUIMP: observar · Chave do NCM: desligado" in ped.cell(1, 1).value
    assert [c.value for c in ped[2]] == [
        "Data",
        "Pedido",
        "Pedido Marketplace",
        "Plataforma",
        "Conta",
        "Situação",
        "Falta",
    ]
    linhas = {row[1]: row for row in ped.iter_rows(min_row=3, values_only=True)}
    assert set(linhas) == set(_ESPERADO) | {"600001", "600002", "600003"}
    assert linhas["900003"][2:] == (
        "MKT-900003",
        "Mercado Livre",
        "fiore",
        "6",
        "Faltam a DUIMP e o NCM: uco001m1.220",
    )
    assert isinstance(linhas["900003"][0], datetime)  # a data é data no Excel
    assert [c.value for c in prod[2]] == ["Código", "Descrição", "Condição", "DUIMP", "NCM"]
    produtos = list(prod.iter_rows(min_row=3, values_only=True))
    assert [p[0] for p in produtos] == [
        "a003.sp",
        "b002.12",
        "b002.18",
        "b005.12.20",
        "dg115.sp",
        "dg1021.ci",
        "k1.sp",
        "kk.sp",
        "kx.sp",
        "ucm001m1.110",
        "uco001m1.220",
        "x200.ci",  # M-308: só na Importação
        "x300.ci",  # M-308: só na Importação (x300.pi)
        "x400.ci",
        "x600.ci",
        "x700.ci",
        "x800.ci",
    ]
    por_codigo = {p[0]: p[2:] for p in produtos}
    assert por_codigo["ucm001m1.110"] == ("Novo", "Falta", "Ok")
    assert por_codigo["dg1021.ci"] == ("Avulso", "—", "Falta")
    assert por_codigo["uco001m1.220"] == ("Novo", "Falta", "Falta")
    assert por_codigo["x600.ci"] == ("—", "—", "Falta")
    assert por_codigo["x800.ci"] == ("Salvado", "—", "Falta")
    assert por_codigo["b005.12.20"] == ("—", "—", "Falta")  # o kit que não abriu
    # M-308: a marca da Importação (pelo código sem a tag, como a carga)
    assert por_codigo["x200.ci"] == ("Novo", "Falta (está na Importação)", "Ok")
    assert por_codigo["x300.ci"] == ("Novo", "Falta (está na Importação)", "Ok")
    assert por_codigo["x400.ci"] == ("Novo", "Falta", "Ok")  # só o segmento
    assert por_codigo["x700.ci"] == ("Novo", "Falta", "Ok")  # só espaço
    assert prod.cell(1, 1).value.startswith(
        "17 produtos ativos com falta: 11 Novo sem DUIMP, 11 sem NCM"
    )


async def test_conferencia_avisa_o_minimo_e_a_fonte_vazia(
    db: AsyncSession, cena, chaves, client, auth_as, admin: User
):
    await _encher_ncm(db, 299)
    await _encher_duimp(db, 300)  # M-308: o mínimo da DUIMP (o de menos de 300 está mais abaixo)
    await _cena_conferencia(db, admin)
    await db.execute(delete(BlingKitComponent))
    await db.commit()
    chaves(duimp="ativo", ncm="ativo")
    auth_as(admin)
    j = (await client.get("/api/nf-cadastro/duimp-ncm/conferencia")).json()
    assert j["aviso_ncm"] == "Só 299 produtos com NCM (mínimo 300)."
    assert j["modos"] == {"duimp": "ativo", "ncm": "ativo"}
    assert j["modos_que_valem"] == {"duimp": "ativo", "ncm": "desligado"}
    assert j["fontes_vazias"] == ["composição"]
    resp = await client.get("/api/nf-cadastro/duimp-ncm/conferencia.xlsx")
    wb = load_workbook(io.BytesIO(resp.content))
    assert "Só 299 produtos com NCM (mínimo 300)." in wb["Pedidos"].cell(1, 1).value
    assert "Fonte vazia no banco (composição)" in wb["Produtos"].cell(1, 1).value


async def test_conferencia_nao_grava(db: AsyncSession, cena, chaves, client, auth_as, admin: User):
    await _encher_ncm(db, 299)  # abaixo do mínimo e em ativo: nem assim vai ao sino
    await _cena_conferencia(db, admin)
    chaves(duimp="ativo", ncm="ativo")
    antes = (
        await db.execute(text("SELECT count(*) FROM alerts")),
        await db.execute(text("SELECT count(*) FROM nf_faturamento")),
        await db.execute(text("SELECT count(*), max(updated_at) FROM bling_orders")),
    )
    antes = [x.all() for x in antes]
    auth_as(admin)
    for rota in (
        "/api/nf-cadastro/duimp-ncm/conferencia",
        "/api/nf-cadastro/duimp-ncm/conferencia.xlsx",
    ):
        assert (await client.get(rota)).status_code == 200
    depois = (
        await db.execute(text("SELECT count(*) FROM alerts")),
        await db.execute(text("SELECT count(*) FROM nf_faturamento")),
        await db.execute(text("SELECT count(*), max(updated_at) FROM bling_orders")),
    )
    assert [x.all() for x in depois] == antes


async def test_conferencia_so_leitura_no_banco(
    db: AsyncSession, cena, monkeypatch, client, auth_as, admin: User
):
    """A rota abre a transação somente-leitura: uma escrita no meio seria recusada pelo banco."""
    from sqlalchemy.exc import DBAPIError

    original = conf_mod.conferir

    async def _tenta_gravar(session):
        await session.execute(text("UPDATE bling_orders SET situacao = situacao WHERE false"))
        return await original(session)

    monkeypatch.setattr(conf_mod, "conferir", _tenta_gravar)
    auth_as(admin)
    with pytest.raises(DBAPIError, match="read-only"):
        await client.get("/api/nf-cadastro/duimp-ncm/conferencia")


@pytest.mark.parametrize(
    "rota",
    ["/api/nf-cadastro/duimp-ncm/conferencia", "/api/nf-cadastro/duimp-ncm/conferencia.xlsx"],
)
async def test_conferencia_so_administrador(db: AsyncSession, client, auth_as, make_user, rota):
    quem = await make_user(
        role=UserRole.USER,
        permissions={"nf_faturamento": ["view", "edit"], "nf_faturador": ["view", "edit"]},
    )
    auth_as(quem)
    resp = await client.get(rota)
    assert resp.status_code == 403


# ── M-308: só a DUIMP do produto conta; mínimo de 300 códigos com DUIMP ─────────


class _Comandos:
    """Guarda o texto de cada comando SQL mandado ao banco de teste."""

    def __init__(self) -> None:
        self.sql: list[str] = []

    def _guarda(self, _conn, _cursor, statement, *_a, **_k) -> None:
        self.sql.append(statement.lower())

    def __enter__(self):
        event.listen(_test_engine.sync_engine, "before_cursor_execute", self._guarda)
        return self

    def __exit__(self, *_exc) -> None:
        event.remove(_test_engine.sync_engine, "before_cursor_execute", self._guarda)


def test_m308_texto_do_minimo_de_duimp_e_o_do_pedido_sem_singular():
    assert r.texto_minimo_duimp(299) == "Só 299 produtos com DUIMP (mínimo 300)."
    assert r.texto_minimo_duimp(1) == "Só 1 produtos com DUIMP (mínimo 300)."
    assert r.texto_minimo_duimp(0) == "Só 0 produtos com DUIMP (mínimo 300)."
    assert r.MINIMO_PRODUTOS_COM_DUIMP == r.MINIMO_PRODUTOS_COM_NCM == 300
    # os dois mínimos num texto só (quem não grava mais nada olha `aviso` para gravar o sino)
    av = r.Avaliacao(r.Modos(), avisos=(r.texto_minimo_duimp(5), r.texto_minimo_ncm(7)))
    assert av.aviso == "Só 5 produtos com DUIMP (mínimo 300). Só 7 produtos com NCM (mínimo 300)."
    assert r.Avaliacao(r.Modos()).aviso is None


async def _novo(db: AsyncSession, admin: User, fixas, sku: str, duimp: str | None) -> None:
    """Um produto simples Novo, com NCM e a DUIMP dada no produto (None = sem registro dela)."""
    from app.services.produto_regras import sku_base

    base = sku_base(sku, [".ci", ".pi", ".sp"])
    db.add(Product(user_id=admin.id, sku=sku, name=f"Produto {sku}", situacao="A"))
    db.add(ProdutoRegraCondicao(sku_base=base, condicao_id=fixas["Novo"].id))
    db.add(ProdutoRegra(sku_base=base, duimp_padrao=duimp, ncm=NCM_OK))
    await db.commit()


async def test_m308_so_a_duimp_do_produto_conta(db: AsyncSession, cena, admin: User):
    """Produto com DUIMP: vale. Só na Importação (exata e antes do 1º ponto), só no segmento e só
    espaço: falta. Qualquer texto gravado no produto vale: observação sem número, igual ao do
    segmento, igual ao da Importação."""
    await _novo(db, admin, cena, "obs1.ci", "Importação própria, sem o número")
    await _novo(db, admin, cena, "seg1.ci", "texto do segmento celular")
    await _novo(db, admin, cena, "imp1.ci", "DUIMP IMP1 da Importação")
    db.add(
        ImportProduct(
            categoria="celular",
            sku="imp1.ci",
            custo_bling=Decimal("0"),
            duimp="DUIMP IMP1 da Importação",
        )
    )
    await db.commit()
    pedidos = {
        "a": ["x100.ci"],  # DUIMP no produto
        "b": ["x200.ci"],  # só na Importação (código exato)
        "c": ["x300.ci"],  # só na Importação (x300.pi, antes do 1º ponto)
        "d": ["x400.ci"],  # só no segmento
        "e": ["x700.ci"],  # só espaço
        "f": ["obs1.ci"],  # observação sem número
        "g": ["seg1.ci"],  # igual ao texto do segmento, gravado no produto
        "h": ["imp1.ci"],  # igual ao da Importação, gravado no produto
        "i": ["kk.sp+kx.sp"],  # kit com DUIMP própria
    }
    res = _tuplas(await r.faltas_por_pedido(db, pedidos, tipos=[D]))
    assert res == {
        "b": ((D, "x200.ci"),),
        "c": ((D, "x300.ci"),),
        "d": ((D, "x400.ci"),),
        "e": ((D, "x700.ci"),),
    }


async def test_m308_igual_ao_segmento_digitado_e_pela_carga_grava_e_vale(
    db: AsyncSession, cena, client, auth_as, admin: User
):
    """O texto do segmento GRAVADO no produto vale — digitado no cadastro (PUT da tela) e pela
    carga da M-273 (`gravar_base`, o mesmo comando do GRAVAR). Banco de teste; nada de fora."""
    from app.services import produto_ncm_carga as carga

    antes = _tuplas(await r.faltas_por_pedido(db, {"d": ["x400.ci"], "b": ["x200.ci"]}, tipos=[D]))
    assert antes == {"d": ((D, "x400.ci"),), "b": ((D, "x200.ci"),)}
    # A margem herdada (a resposta do PUT) lê esta tabela; vazia, vale o padrão.
    await db.execute(
        text(
            f'CREATE TABLE IF NOT EXISTS "{TEST_SCHEMA}".pricing_product_variant ('
            " pricing_product_id uuid NOT NULL, segment_id uuid, variant_norm text NOT NULL,"
            " vlen int NOT NULL)"
        )
    )
    await db.execute(text(f'DELETE FROM "{TEST_SCHEMA}".pricing_product_variant'))  # noqa: S608
    await db.commit()
    auth_as(admin)
    resp = await client.put(
        "/api/produto-regras/x400.ci", json={"duimp_padrao": "texto do segmento celular"}
    )
    assert resp.status_code == 200, resp.text
    await carga.gravar_base(db, "x200", None, "texto do segmento celular")
    await db.commit()
    gravadas = (
        await db.execute(
            select(ProdutoRegra.sku_base, ProdutoRegra.duimp_padrao)
            .where(ProdutoRegra.sku_base.in_(["x200", "x400"]))
            .execution_options(populate_existing=True)
        )
    ).all()
    assert dict(gravadas) == {
        "x200": "texto do segmento celular",
        "x400": "texto do segmento celular",
    }
    assert await r.faltas_por_pedido(db, {"d": ["x400.ci"], "b": ["x200.ci"]}, tipos=[D]) == {}


async def test_m308_b002_12_18_abrindo_e_sem_abrir(db: AsyncSession, cena):
    """O kit sem "+" abrindo: as peças, cada uma pelo produto (a Importação do kit, que antes
    cobria as peças pelo código antes do 1º ponto, não conta). Sem abrir: como simples, agora sem
    a reserva da Importação."""
    db.add(ProdutoRegraCondicao(sku_base="b002.12.18", condicao_id=cena["Novo"].id))
    db.add(
        ImportProduct(
            categoria="mala", sku="b002.12.18", custo_bling=Decimal("0"), duimp="DUIMP B002"
        )
    )
    await db.commit()
    abrindo = _tuplas(await r.faltas_por_pedido(db, {"p": ["b002.12.18"]}))
    assert abrindo == {"p": ((D, "b002.12"), (N, "b002.12"), (D, "b002.18"), (N, "b002.18"))}
    # sem abrir (a composição dele some; a dos outros kits fica): o kit como simples, Novo
    await db.execute(
        delete(BlingKitComponent).where(
            BlingKitComponent.kit_bling_product_id == _BID["b002.12.18"]
        )
    )
    await db.commit()
    sem_abrir = _tuplas(await r.faltas_por_pedido(db, {"p": ["b002.12.18"]}))
    assert sem_abrir == {"p": ((D, "b002.12.18"), (N, "b002.12.18"))}
    # com a DUIMP digitada no próprio kit: só o NCM falta
    db.add(ProdutoRegra(sku_base="b002.12.18", duimp_padrao="DUIMP do kit"))
    await db.commit()
    so_ncm = _tuplas(await r.faltas_por_pedido(db, {"p": ["b002.12.18"]}))
    assert so_ncm == {"p": ((N, "b002.12.18"),)}


async def test_m308_minimo_de_duimp_0_299_e_300_com_o_ncm_em_ativo(db: AsyncSession, cena, chaves):
    await _encher_ncm(db, 300)
    numeros = await _pedidos_em_aberto(db)
    so_ncm = {n for n, fs in _ESPERADO.items() if any(f[0] == N for f in fs)}
    chaves(duimp="ativo", ncm="ativo")
    # 299: a chave da DUIMP (só ela) vale "desligado"; o NCM segue em ativo
    await _encher_duimp(db, 299)
    with capture_logs() as logs:
        res = await r.avaliar(db, numeros)
    await db.commit()
    assert not res.falhou
    assert res.modos == r.Modos(duimp="desligado", ncm="ativo")
    assert res.aviso == "Só 299 produtos com DUIMP (mínimo 300)."
    assert res.bloqueados == so_ncm
    assert all(f.tipo == N for b in res.bloqueios.values() for f in b.faltas)
    assert any(
        e["event"] == "nf_exigir_duimp_abaixo_do_minimo"
        and e["produtos_com_duimp"] == 299
        and e["minimo"] == 300
        for e in logs
    )
    alertas = await _alertas(db)
    assert [(a.title, a.message, a.escopo) for a in alertas] == [
        ("Só 299 produtos com DUIMP (mínimo 300).", None, "adm")
    ]
    # a passada seguinte não repete o aviso na mesma hora
    await r.avaliar(db, numeros)
    await db.commit()
    assert len(await _alertas(db)) == 1
    # em "observar": no log e no `aviso`, não no sino
    await db.execute(delete(Alert))
    await db.commit()
    chaves(duimp="observar", ncm="ativo")
    res = await r.avaliar(db, numeros)
    await db.commit()
    assert res.aviso == "Só 299 produtos com DUIMP (mínimo 300)." and res.bloqueados == so_ncm
    assert await _alertas(db) == []
    # 300: a chave da DUIMP vale
    chaves(duimp="ativo", ncm="ativo")
    await _encher_duimp(db, 300)
    res = await r.avaliar(db, numeros)
    await db.commit()
    assert res.aviso is None and res.modos == r.Modos("ativo", "ativo")
    assert res.bloqueados == set(_ESPERADO)
    assert await _alertas(db) == []
    # 0 (nenhuma DUIMP no produto, nem as do cenário): o mínimo, não a falha
    await db.execute(text("UPDATE produto_regras SET duimp_padrao = NULL"))
    await db.commit()
    res = await r.avaliar(db, numeros)
    await db.commit()
    assert not res.falhou and res.modos.duimp == "desligado"
    assert res.aviso == "Só 0 produtos com DUIMP (mínimo 300)." and res.bloqueados == so_ncm
    assert [a.title for a in await _alertas(db)] == ["Só 0 produtos com DUIMP (mínimo 300)."]
    # as duas abaixo do mínimo, em ativo: ninguém é segurado, um aviso de cada no sino
    await db.execute(delete(Alert))
    await _encher_ncm(db, 299)
    res = await r.avaliar(db, numeros)
    await db.commit()
    assert res.modos.desligadas and res.bloqueios == {} and not res.falhou
    assert (
        res.aviso == "Só 0 produtos com DUIMP (mínimo 300). Só 299 produtos com NCM (mínimo 300)."
    )
    assert sorted(a.title for a in await _alertas(db)) == [
        "Só 0 produtos com DUIMP (mínimo 300).",
        "Só 299 produtos com NCM (mínimo 300).",
    ]


async def test_m308_importacao_vazia_nao_muda_a_regra(db: AsyncSession, cena):
    com = _tuplas(await r.faltas_por_pedido(db, _PEDIDOS))
    await db.execute(delete(ImportProduct))
    await db.commit()
    sem = _tuplas(await r.faltas_por_pedido(db, _PEDIDOS))
    assert com == sem == _ESPERADO


async def test_m308_chave_da_duimp_desligada_nenhuma_consulta_a_mais(
    db: AsyncSession, cena, chaves
):
    """Com a chave da DUIMP desligada nada da DUIMP é lido (nem a contagem do mínimo); ligada, a
    regra lê a DUIMP do produto e nunca a Importação."""
    await _encher_ncm(db, 300)
    await _encher_duimp(db, 300)
    numeros = await _pedidos_em_aberto(db)
    chaves(duimp="desligado", ncm="ativo")
    with _Comandos() as c:
        res = await r.avaliar(db, numeros)
    assert res.bloqueados and res.aviso is None
    assert not [q for q in c.sql if "duimp" in q or "import_products" in q or "condicao" in q]
    for modo in ("observar", "ativo"):
        chaves(duimp=modo, ncm="ativo")
        with _Comandos() as c:
            res = await r.avaliar(db, numeros)
        assert res.bloqueados if modo == "ativo" else res.bloqueios
        assert any("duimp_padrao" in q for q in c.sql)
        assert not [q for q in c.sql if "import_products" in q]


async def _cena_conferencia_m308(db: AsyncSession, admin: User, fixas) -> None:
    await _cena_conferencia(db, admin)
    # o kit sem "+" que não abre (a composição dele some), Novo, com a DUIMP na Importação
    db.add(ProdutoRegraCondicao(sku_base="b002.12.18", condicao_id=fixas["Novo"].id))
    db.add(
        ImportProduct(
            categoria="mala", sku="b002.12.18", custo_bling=Decimal("0"), duimp="DUIMP B002"
        )
    )
    await db.execute(
        delete(BlingKitComponent).where(
            BlingKitComponent.kit_bling_product_id == _BID["b002.12.18"]
        )
    )
    await db.commit()


async def test_m308_conferencia_com_a_marca_e_com_menos_de_300(
    db: AsyncSession, cena, chaves, client, auth_as, admin: User
):
    await _encher_ncm(db, 300)
    await _encher_duimp(db, 299)
    await _cena_conferencia_m308(db, admin, cena)
    chaves(duimp="ativo", ncm="ativo")
    auth_as(admin)
    j = (await client.get("/api/nf-cadastro/duimp-ncm/conferencia")).json()
    assert j["produtos_com_duimp"] == 299 and j["minimo_duimp"] == 300
    assert j["aviso_duimp"] == "Só 299 produtos com DUIMP (mínimo 300)."
    assert j["modos"] == {"duimp": "ativo", "ncm": "ativo"}
    assert j["modos_que_valem"] == {"duimp": "desligado", "ncm": "ativo"}
    assert j["fontes_vazias"] == []  # a DUIMP não é mais "fonte vazia"
    # as contagens do alto usam a regra nova mesmo com menos de 300 (900009 agora é o kit inteiro)
    esperado = {**_ESPERADO, "900009": ((D, "b002.12.18"), (N, "b002.12.18"))}
    n_duimp = sum(1 for fs in esperado.values() if any(f[0] == D for f in fs))
    assert j["em_aberto"]["duimp"] == n_duimp
    assert j["em_aberto"]["total"] == len(esperado) + 1
    assert j["produtos"]["sem_duimp_na_importacao"] == 3

    resp = await client.get("/api/nf-cadastro/duimp-ncm/conferencia.xlsx")
    wb = load_workbook(io.BytesIO(resp.content))
    ped, prod = wb["Pedidos"], wb["Produtos"]
    assert "Só 299 produtos com DUIMP (mínimo 300)." in ped.cell(1, 1).value
    assert "Só 299 produtos com DUIMP (mínimo 300)." in prod.cell(1, 1).value
    linhas = {row[1]: row for row in ped.iter_rows(min_row=3, values_only=True)}
    assert linhas["900004"][6] == "Falta a DUIMP: x200.ci e x300.ci"
    assert linhas["900009"][6] == "Faltam a DUIMP e o NCM: b002.12.18"
    por_codigo = {p[0]: p[2:] for p in prod.iter_rows(min_row=3, values_only=True)}
    assert por_codigo["x200.ci"] == ("Novo", "Falta (está na Importação)", "Ok")
    assert por_codigo["x300.ci"] == ("Novo", "Falta (está na Importação)", "Ok")
    assert por_codigo["b002.12.18"] == ("Novo", "Falta (está na Importação)", "Falta")
    assert por_codigo["x400.ci"] == ("Novo", "Falta", "Ok")  # só o segmento: sem marca
    assert por_codigo["ucm001m1.110"] == ("Novo", "Falta", "Ok")
    # Avulso, Salvado e sem condição: "—" na DUIMP
    assert por_codigo["dg1021.ci"] == ("Avulso", "—", "Falta")
    assert por_codigo["x800.ci"] == ("Salvado", "—", "Falta")
    assert por_codigo["x600.ci"] == ("—", "—", "Falta")
    assert "x100.ci" not in por_codigo and "x500.ci" not in por_codigo  # sem falta
    # o resumo não ganha texto novo (a marca fica só na coluna e no JSON)
    assert "na Importação" not in prod.cell(1, 1).value


async def test_m308_conferencia_importacao_vazia_ou_com_erro_so_tira_a_marca(
    db: AsyncSession, cena, chaves, client, auth_as, admin: User, monkeypatch
):
    await _encher_ncm(db, 300)
    await _encher_duimp(db, 300)
    await _cena_conferencia_m308(db, admin, cena)
    auth_as(admin)
    com_marca = (await client.get("/api/nf-cadastro/duimp-ncm/conferencia")).json()
    assert com_marca["produtos"]["sem_duimp_na_importacao"] == 3

    def _sem_marca(j: dict) -> None:
        assert j["produtos"]["sem_duimp_na_importacao"] == 0
        # o resto igual: as faltas e as contagens não dependem da Importação
        for campo in ("em_aberto", "ultimos_7_dias", "fontes_vazias", "aviso_duimp"):
            assert j[campo] == com_marca[campo], campo
        assert j["produtos"]["sem_duimp"] == com_marca["produtos"]["sem_duimp"]
        assert j["produtos"]["com_falta"] == com_marca["produtos"]["com_falta"]

    # com erro (a leitura da Importação quebra): a conferência sai, só sem a marca
    monkeypatch.setattr(conf_mod, "_IMPORTACAO_SQL", text("SELECT sku FROM tabela_que_nao_existe"))
    resp = await client.get("/api/nf-cadastro/duimp-ncm/conferencia")
    assert resp.status_code == 200, resp.text
    _sem_marca(resp.json())
    resp = await client.get("/api/nf-cadastro/duimp-ncm/conferencia.xlsx")
    assert resp.status_code == 200
    duimps = {
        p[3]
        for p in load_workbook(io.BytesIO(resp.content))["Produtos"].iter_rows(
            min_row=3, values_only=True
        )
    }
    assert "Falta (está na Importação)" not in duimps and "Falta" in duimps
    monkeypatch.undo()
    # vazia
    await db.execute(delete(ImportProduct))
    await db.commit()
    _sem_marca((await client.get("/api/nf-cadastro/duimp-ncm/conferencia")).json())
