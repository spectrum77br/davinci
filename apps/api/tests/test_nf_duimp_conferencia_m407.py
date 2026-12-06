"""M-407 (03/12/2026): a conferência da DUIMP mostra o que a chave "Só o produto"
(NF_DUIMP_SO_PRODUTO, M-406) mudaria na nota: as abas "Só o produto", "Pedidos" e "Segmento" e, no
alto da 1ª aba, a regra em vigor. As duas abas da M-277 (test_nf_duimp_segmento.py) comparam sempre
com as três chaves desligadas. Só leitura, só dados FALSOS, nenhuma rede.
"""

from __future__ import annotations

import io
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
import pytest_asyncio
from openpyxl import load_workbook
from sqlalchemy import text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import (
    BlingOrder,
    ImportProduct,
    NfCommand,
    NfFaturador,
    ProdutoRegra,
    StoreInfo,
    UserRole,
)
from app.services import nf_duimp_conferencia as conf
from app.services import nf_emissao_gerar as g
from scripts import nf_duimp_conferencia as comando
from tests.test_nf_duimp_segmento import (
    _IMP_B005,
    _IMP_DG053,
    _IMP_DG115,
    _IMP_MALA,
    _IMP_X200,
    _IMP_X300,
    _KIT_K,
    _MSG_ACESS,
    _MSG_CEL,
    _MSG_MALA,
    _PROD_A004,
    _PROD_B002_12,
    _PROD_DG053,
    _PROD_DG115,
    _observacao,
    _pedido,
    _produto,
    admin,
    cena_m277,
)
from tests.test_nf_duimp_so_produto_m406 import _Comandos, ligar


@pytest.fixture(autouse=True)
def _duimp_com_a_importacao(monkeypatch: pytest.MonkeyPatch) -> None:
    """M-516 (06/12/2026): a "Só o produto" (NF_DUIMP_SO_PRODUTO) passou a nascer ligada. Este
    módulo foi escrito com a regra de antes (a DUIMP da Importação primeiro) e desliga a chave só
    nele (o teste que liga, liga por cima); o padrão novo e a volta estão em
    test_nf_duimp_so_produto_m406."""
    monkeypatch.setattr(get_settings(), "nf_duimp_so_produto", False)


__all__ = ["admin", "cena_m277", "ligar"]  # fixtures

_ROTA = "/api/nf-cadastro/duimp/conferencia.xlsx"
_KIT = "dg115.sp+a003.sp+a004.sp"
_CHAVES = [
    {"so_produto": so, "produto_primeiro": pp, "kit_pelas_pecas": kit}
    for so in (False, True)
    for pp in (False, True)
    for kit in (False, True)
]


async def _abas(db: AsyncSession) -> dict[str, conf.AbaConferencia | conf.AbaSoProduto]:
    return {a.titulo: a for a in await conf.conferir(db)}


async def _linhas(db: AsyncSession, aba: str = "Só o produto") -> dict[str, tuple[str, ...]]:
    """Código (ou pedido) → o resto da linha."""
    return {lin[0]: lin[1:] for lin in (await _abas(db))[aba].linhas}


def _importacao(sku: str, duimp: str) -> ImportProduct:
    return ImportProduct(categoria="eletro", sku=sku, custo_bling=Decimal("0"), duimp=duimp)


@pytest_asyncio.fixture
async def lojas(db: AsyncSession, admin, cena_m277) -> None:
    """Uma loja do Mercado Livre de faturador com a DUIMP na observação (940701) e uma sem
    (940702)."""
    for loja, duimp in (("940701", True), ("940702", False)):
        fat = NfFaturador(
            nome=f"faturador {loja}", modo="bling", nf_cheia=True, sku_fonte="principal",
            nome_fonte="produto", observacao_duimp=duimp,
        )  # fmt: skip
        db.add(fat)
        await db.flush()
        db.add(StoreInfo(
            user_id=admin.id, platform="ml", account_name=f"conta {loja}", bling_store_id=loja,
            nf_faturador_id=fat.id,
        ))  # fmt: skip
    await db.commit()


def _em_aberto(numero: str, skus: list[str], loja: str = "940701", **campos) -> list[BlingOrder]:
    itens = _pedido(numero, loja, skus)
    for item in itens:
        item.numeroloja = f"2000{numero}"
        for campo, valor in {"situacao": "6", **campos}.items():
            setattr(item, campo, valor)
    return itens


# ── a regra em vigor e as abas da M-277 ───────────────────────────────────────


@pytest.mark.parametrize(
    ("chaves", "frase"),
    [
        ({}, "Regra em vigor: com a Importação"),
        ({"kit_pelas_pecas": True}, "Regra em vigor: com a Importação"),
        ({"produto_primeiro": True}, "Regra em vigor: produto primeiro"),
        ({"so_produto": True}, "Regra em vigor: só o produto"),
        ({"so_produto": True, "produto_primeiro": True}, "Regra em vigor: só o produto"),
    ],
)
async def test_regra_em_vigor_no_alto_da_primeira_aba(
    db: AsyncSession, admin, cena_m277, ligar, client, auth_as, chaves, frase
):
    ligar(**chaves)
    auth_as(admin)
    wb = load_workbook(io.BytesIO((await client.get(_ROTA)).content))
    assert wb.sheetnames == [
        "Produto primeiro", "Kit pelas peças", "Só o produto", "Pedidos", "Segmento",
    ]  # fmt: skip
    assert [ws.cell(1, 1).value for ws in wb if "Regra" in ws.cell(1, 1).value] == [frase]
    assert wb.worksheets[0].cell(1, 1).value == frase


async def test_ligar_nao_muda_as_abas(db: AsyncSession, lojas, ligar):
    """As da M-277 são as mesmas nas oito combinações. As da M-407 são as mesmas com a chave nova
    ligada ou não; as da M-277 só mudam o lado de "hoje" e o separador das peças."""
    db.add_all(_em_aberto("84071", ["dg053.ci", _KIT]))
    await db.commit()
    abas = []
    for chaves in _CHAVES:
        ligar(**chaves)
        abas.append(await conf.conferir(db))
    assert all(a[:2] == abas[0][:2] for a in abas)
    assert abas[:4] == abas[4:]
    assert abas[0][2:] != abas[2][2:]  # "hoje" é a regra em vigor sem a chave nova


# ── aba "Só o produto" ────────────────────────────────────────────────────────


async def test_so_o_produto_linha_a_linha(db: AsyncSession, cena_m277, ligar):
    """Simples, kit com a própria, kit pelas peças e kit sem "+" (b002.12.18), A–Z pelo código."""
    aba = (await _abas(db))["Só o produto"]
    assert aba.colunas == (
        "Código", "Descrição", "DUIMP hoje", "De onde vem hoje", "DUIMP só do produto",
        "De onde vem depois", "O que muda",
    )  # fmt: skip
    outro = "Outro texto"
    assert [lin[:1] + lin[2:] for lin in aba.linhas] == [
        ("b002.12", _IMP_MALA, "Importação", _PROD_B002_12, "Produto", outro),
        ("b002.12.18", _IMP_MALA, "Importação", _PROD_B002_12, "Peças", outro),
        ("b002.18", _IMP_MALA, "Importação", _MSG_MALA, "Segmento", outro),
        ("b005.12", _IMP_B005, "Importação", _MSG_MALA, "Segmento", outro),
        ("b005.12.20", _IMP_B005, "Importação", _MSG_MALA, "Segmento", outro),
        ("b104.24", _IMP_MALA, "Importação", _MSG_MALA, "Segmento", outro),
        ("dg053.ci", _IMP_DG053, "Importação", _PROD_DG053, "Produto", outro),
        ("dg053.ci+a003.ci", f"{_IMP_DG053} | {_KIT_K}", "Peças", _KIT_K, "Kit", outro),
        ("dg115.pi", _IMP_DG115, "Importação", _PROD_DG115, "Produto", outro),
        ("dg115.sp", _IMP_DG115, "Importação", _PROD_DG115, "Produto", outro),
        (_KIT, f"{_IMP_DG115} | {_MSG_ACESS}", "Peças", f"{_PROD_DG115} | {_PROD_A004}", "Peças",
         outro),
        ("x200.ci", _IMP_X200, "Importação", _MSG_CEL, "Segmento", outro),
        ("x300.ci", _IMP_X300, "Importação", _MSG_CEL, "Segmento", outro),
        ("x300.pi", _IMP_X300, "Importação", "—", "—", "Some"),
    ]  # fmt: skip
    assert aba.resumo == ("21 conferidos · 7 iguais · 14 diferentes · 9 com o texto do segmento")
    # o texto é o da nota: o do código sozinho num pedido
    ligar(so_produto=True)
    mapa = await g._duimp_por_sku(db, {lin[0] for lin in aba.linhas})
    assert {lin[0]: lin[4] for lin in aba.linhas} == {
        lin[0]: mapa.get(lin[0], "—") for lin in aba.linhas
    }


async def test_igual_e_letra_por_letra(db: AsyncSession, admin, cena_m277):
    """O texto final da nota: maiúscula, espaço e ordem contam; o que a nota já junta (a parte
    repetida entre " | ", o espaço das pontas) não. E a DUIMP colada duas vezes (o dg111)."""
    duimp = "produto importado duimp 26BR0001329175-1 e 26BR0001193241-5"
    casos = {  # código → (na Importação, no produto, o que muda)
        "u1": (duimp, duimp, None),
        "u2": (f" {duimp} ", duimp, None),
        "u3": (f"{duimp} | {duimp}", duimp, None),
        "u4": (duimp.replace("duimp", "Duimp"), duimp, "Outro texto"),
        "u5": (duimp.replace(" duimp", "  duimp"), duimp, "Outro texto"),
        "u6": ("duimp A e B", "duimp B e A", "Outro texto"),
        "u7": (duimp + duimp, duimp, "Outro texto"),
        "u8": (duimp, None, "Some"),
    }
    for sku, (importacao, produto, _) in casos.items():
        db.add(_produto(admin, sku, cena_m277["eletro"]))  # segmento sem texto
        db.add(_importacao(sku, importacao))
        if produto:
            db.add(ProdutoRegra(sku_base=sku, duimp_padrao=produto))
    # no kit, hoje, a DUIMP padrão da peça não vale: aparece
    db.add(_produto(admin, "u9.1+u9.2", cena_m277["eletro"], formato="E"))
    db.add(ProdutoRegra(sku_base="u9.2", duimp_padrao=duimp))
    await db.commit()

    linhas = await _linhas(db)
    assert {s: linhas[s][-1] if s in linhas else None for s in casos} == {
        s: muda for s, (*_, muda) in casos.items()
    }
    assert linhas["u7"] == (
        "Produto u7", duimp + duimp, "Importação", duimp, "Produto", "Outro texto"
    )  # fmt: skip
    assert linhas["u8"] == ("Produto u8", duimp, "Importação", "—", "—", "Some")
    assert linhas["u9.1+u9.2"] == ("Produto u9.1+u9.2", "—", "—", duimp, "Peças", "Aparece")


async def test_vendidos_nos_ultimos_60_dias_e_pedidos_em_aberto(db: AsyncSession, cena_m277):
    """Entra o inativo vendido há 59 dias, não o de 61; e o código do pedido em aberto, de qualquer
    data, e o de produto que não existe mais no Estoque."""
    assert not {"x900.ci", "x901.ci"} & set(await _linhas(db, "Segmento"))

    def venda(numero: str, sku: str, dias: int, situacao: str = "9") -> list[BlingOrder]:
        data = datetime.now(UTC) - timedelta(days=dias)
        return _em_aberto(numero, [sku], situacao=situacao, data=data)

    db.add_all([
        *venda("84072", " X900.CI ", 59),
        *venda("84073", "x901.ci", 61),
        *venda("84074", "x902.ci", 400, situacao="6"),
        *venda("84075", "x903.ci", 1),
        *venda("84076", "x904.ci", 1, situacao="excluido"),
        _importacao("x900.ci", "x900 pela duimp da Importação"),
        _importacao("x903.ci", "x903 pela duimp da Importação"),
        ProdutoRegra(sku_base="x902", duimp_padrao="x902 pela duimp do produto"),
    ])  # fmt: skip
    await db.commit()
    aba = (await _abas(db))["Só o produto"]
    # 21 de antes + o x900.ci e o x903.ci (na Importação já contariam) + o x902.ci
    assert aba.resumo.startswith("24 conferidos · ")
    linhas = {lin[0]: lin[1:] for lin in aba.linhas}
    assert linhas["x900.ci"][0] == "Produto x900.ci"
    segmento = await _linhas(db, "Segmento")
    assert segmento["x900.ci"] == ("Produto x900.ci", _MSG_CEL)
    assert "x901.ci" not in {**linhas, **segmento}


# ── aba "Pedidos" ─────────────────────────────────────────────────────────────


async def test_pedidos_em_aberto_e_na_fila(db: AsyncSession, lojas, ligar):
    """Todos os itens juntos, como na nota; só o faturador com a DUIMP na observação; nada do
    comprador."""
    db.add_all([
        *_em_aberto("84080", ["dg053.ci", _KIT]),  # 2 itens
        *_em_aberto("84081", ["x100.ci", "x400.ci"]),  # igual
        *_em_aberto("84082", ["dg053.ci"], loja="940702"),  # faturador sem a DUIMP
        *_em_aberto("84083", ["dg053.ci"], situacao="15"),  # nem em aberto nem na fila
        *_em_aberto("84084", ["dg053.ci"], situacao="15"),  # na fila
        *_em_aberto("84085", ["x300.pi"]),
        NfCommand(numeros=["84084"], planilha=b"x", nome_arquivo="a.csv", status="pending"),
    ])  # fmt: skip
    await db.commit()
    aba = (await _abas(db))["Pedidos"]
    assert aba.resumo == "4 pedidos conferidos · 1 iguais · 3 diferentes"
    assert aba.colunas == (
        "Pedido", "Plataforma", "Conta", "DUIMP hoje", "DUIMP só do produto", "O que muda",
    )  # fmt: skip
    loja = ("Mercado Livre", "conta 940701")
    hoje = f"{_IMP_DG053} | {_IMP_DG115} | {_MSG_ACESS}"
    depois = f"{_PROD_DG053} | {_PROD_DG115} | {_PROD_A004}"
    assert aba.linhas == (
        ("84080", *loja, hoje, depois, "Outro texto"),
        ("84084", *loja, _IMP_DG053, _PROD_DG053, "Outro texto"),
        ("84085", *loja, _IMP_X300, "—", "Some"),
    )
    # o mesmo texto que a nota leva em cada modo, depois do número do pedido do Mercado Livre
    assert await _observacao(db, "84080") == f"Pedido 200084080 {hoje}"
    ligar(so_produto=True)
    assert await _observacao(db, "84080") == f"Pedido 200084080 {depois}"


@pytest.mark.parametrize("kit_pelas_pecas", [False, True])
async def test_pedido_que_passa_do_limite(
    db: AsyncSession, lojas, ligar, monkeypatch, kit_pelas_pecas
):
    """Passa do limite da M-284 com a regra nova: sai na lista mesmo sem mudar o texto. Com a "Kit
    pelas peças", a nota só levaria as DUIMPs inteiras que cabem (e aí muda)."""
    ligar(kit_pelas_pecas=kit_pelas_pecas)
    db.add_all(_em_aberto("84090", ["x100.ci", "x400.ci"]) + _em_aberto("84091", ["x400.ci"]))
    await db.commit()
    assert (await _abas(db))["Pedidos"].linhas == ()
    inteira = len(await _observacao(db, "84090"))
    monkeypatch.setattr(g, "LIMITE_OBSERVACAO", inteira)
    assert (await _abas(db))["Pedidos"].linhas == ()
    monkeypatch.setattr(g, "LIMITE_OBSERVACAO", inteira - 1)
    aba = (await _abas(db))["Pedidos"]
    mudam = int(kit_pelas_pecas)
    assert aba.resumo == f"2 pedidos conferidos · {2 - mudam} iguais · {mudam} diferentes"
    (linha,) = aba.linhas
    assert (linha[0], linha[-1], linha[3] != linha[4]) == (
        "84090", "Passa do limite", kit_pelas_pecas
    )  # fmt: skip
    ligar(so_produto=True, kit_pelas_pecas=kit_pelas_pecas)
    assert await _observacao(db, "84090") == f"Pedido 200084090 {linha[4]}"


# ── aba "Segmento" ────────────────────────────────────────────────────────────


async def test_segmento_lista_quem_depende_dele(db: AsyncSession, cena_m277):
    """Mudem ou não: o a003.ci e o x400.ci já levam o texto do segmento."""
    aba = (await _abas(db))["Segmento"]
    assert aba.colunas == ("Código", "Descrição", "Texto do segmento")
    assert aba.resumo == "9 com o texto do segmento"
    assert [(lin[0], lin[2]) for lin in aba.linhas] == [
        ("a003.ci", _MSG_ACESS), ("a003.sp", _MSG_ACESS), ("b002.18", _MSG_MALA),
        ("b005.12", _MSG_MALA), ("b005.12.20", _MSG_MALA), ("b104.24", _MSG_MALA),
        ("x200.ci", _MSG_CEL), ("x300.ci", _MSG_CEL), ("x400.ci", _MSG_CEL),
    ]  # fmt: skip
    assert aba.linhas[0][1] == "Produto a003.ci"


# ── o Excel, a rota e o comando ───────────────────────────────────────────────


async def test_excel(db: AsyncSession, admin, lojas, client, auth_as):
    """Aba sem linha: só o alto e o cabeçalho. Nada do comprador. Texto que começa com "=" ou tem
    caractere que o Excel recusa não derruba a conferência."""
    db.add(_produto(admin, "u7"))
    db.add(_importacao("u7", "=1+1\x0bduimp"))
    await db.commit()
    auth_as(admin)
    wb = load_workbook(io.BytesIO((await client.get(_ROTA)).content))
    assert [c.value for linha in wb["Pedidos"].iter_rows() for c in linha if c.value] == [
        "0 pedidos conferidos · 0 iguais · 0 diferentes", *conf.COLUNAS_PEDIDOS,
    ]  # fmt: skip
    so_produto = {r[0]: r for r in wb["Só o produto"].iter_rows(min_row=3, values_only=True)}
    assert so_produto["u7"][2:] == ("=1+1\ufffdduimp", "Importação", "—", "—", "Some")

    db.add_all(_em_aberto("84095", ["dg053.ci"]))
    await db.commit()
    wb = load_workbook(io.BytesIO((await client.get(_ROTA)).content))
    assert wb["Pedidos"].cell(3, 1).value == "84095"
    celulas = [str(c.value) for ws in wb for linha in ws.iter_rows() for c in linha]
    for dado in ("Cliente Teste", "30570050", "Rua A", "Belo Horizonte", "200084095"):
        assert not [c for c in celulas if dado in c]


_FONTES = (
    (conf, "_produtos"),
    (conf, "_pedidos"),
    (conf, "_itens_com_duimp"),
    (conf, "_vendidos"),
    (g, "duimp_padrao_dos_produtos"),
    (g, "_pecas_da_composicao"),
    (g, "_duimp_da_importacao"),
    (g, "_texto_segmento_por_sku"),
)


@pytest.mark.parametrize("fonte", [*_FONTES, None], ids=lambda f: f[1] if f else "sem DUIMP")
async def test_erro_ao_ler_qualquer_fonte_a_rota_da_erro(
    db: AsyncSession, admin, lojas, client, auth_as, monkeypatch, fonte
):
    auth_as(admin)
    if fonte is None:  # nenhum produto com DUIMP no banco inteiro: o mesmo erro da nota (M-406)
        await db.execute(update(ProdutoRegra).values(duimp_padrao=None))
        await db.commit()
    else:

        async def _erro(session, *_a, **_k):
            await session.execute(text("SELECT 1 / 0"))

        monkeypatch.setattr(*fonte, _erro)
    with pytest.raises(Exception, match="division by zero|nenhum produto do Estoque tem DUIMP"):
        await client.get(_ROTA)


async def test_so_le_e_em_lote(db: AsyncSession, admin, lojas, client, auth_as):
    """Só SELECT, em transação somente-leitura; o número de consultas não cresce com a lista."""
    auth_as(admin)

    async def comandos() -> list[str]:
        with _Comandos() as c:
            assert (await client.get(_ROTA)).status_code == 200
        return list(c)

    antes = await comandos()
    assert "set transaction read only" in antes
    assert not [c for c in antes if not c.startswith(("select", "set transaction read only"))]
    for i in range(30):
        db.add(_produto(admin, f"v{i}.ci", None))
        db.add_all(_em_aberto(f"8410{i:02}", [f"v{i}.ci", f"v{i}.ci+a003.ci"]))
    await db.commit()
    assert len(await comandos()) == len(antes)


async def test_so_administrador(cena_m277, client, auth_as, make_user):
    ver_e_editar = {"view": True, "edit": True, "delete": True}
    auth_as(await make_user(
        role=UserRole.USER,
        permissions={"nf_faturador": ver_e_editar, "nf_faturamento": ver_e_editar},
    ))  # fmt: skip
    assert (await client.get(_ROTA)).status_code == 403


async def test_comando_so_com_os_numeros(cena_m277, capsys):
    args = comando.argparse.Namespace(saida=None, resumo=True)
    assert await comando._rodar(args) == 0
    linhas = [x for x in capsys.readouterr().out.splitlines() if x]
    assert linhas[0] == "Regra em vigor: com a Importação"
    assert linhas[3:6] == [
        "Só o produto: 21 conferidos · 7 iguais · 14 diferentes · 9 com o texto do segmento",
        "Pedidos: 0 pedidos conferidos · 0 iguais · 0 diferentes",
        "Segmento: 9 com o texto do segmento",
    ]
    assert linhas[6].startswith("Tempo da conta: ") and len(linhas) == 7
