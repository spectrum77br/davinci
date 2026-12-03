"""M-331 (03/12/2026): preço por variação no anúncio com kits diferentes da linha.

Pedido do dono (Prévia 82): "tem o sku do kit8 e kit 1 no anuncio. [...] faça uma projeçao de valor
do anuncio que nao tem o valor previsto". O módulo `services/pricing/preco_variacao.py` diz, por
conta, linha e anúncio (Shopee/TikTok, kit 1 a 8, Celular), se o anúncio é comum, misto ou trava e,
por variação, o kit, o preço (inteiro ou null) e o motivo. O GET /api/pricing/conferencia e o POST
…/celula devolvem isso em cópia, com os custos de agora — nada é gravado.

- Regras puras: kits 1 a 8 (ordem, tag, repetidas, tag fora da lista), cada dúvida (xx1 e vazio),
  comum/misto/trava, o T8 (1780 → 1177) e cada motivo de "Sem preço projetado".
- Pelo banco: o T8 e o Flat 3C reais, 8+1, sozinho e +a001, 1+2 em conta kit 8, pausado, 8 morto
  + 1 vivo, as travas; administrador × equipe; comum, ML, Amazon, Eletro, Mala e banco iguais;
  1 e 50 células com o mesmo número de consultas; erro e tags vazias → como hoje; POST.
Só dados FALSOS; nenhuma rede (o leitor da Shopee do POST é falso).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.testing import capture_logs

from app.config import get_settings
from app.models import (
    CellStatus,
    CentroCusto,
    Integration,
    IntegrationPlatform,
    ListingVariation,
    PricingAccount,
    PricingConferencia,
    PricingOverride,
    PricingPlatform,
    PricingProduct,
    Product,
    ProductLink,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    Segment,
    StoreInfo,
    User,
    UserRole,
)
from app.models.produto_cadastro import CHAVE_COMPOSICAO, CHAVE_TAG_ENVIO
from app.security.cipher import encrypt_json
from app.services.pricing import conferencia
from app.services.pricing import preco_variacao as pv
from app.services.pricing.calc import calculate
from app.services.pricing.conferencia_leitores import LeituraAnuncio
from app.services.pricing.push import payload_para

TAGS = (".cd", ".ci", ".pi", ".ra", ".sa", ".sp")
PERM_VER = {"tabela_precos": {"view": True, "edit": False, "delete": False}}
SH = IntegrationPlatform.SHOPEE
TT = IntegrationPlatform.TIKTOK
KIT8 = "dg101.pi+a003.pi+a019.pi+a020.pi"
CHAVES_DE_SEMPRE = {"anuncio", "variacao", "preco", "preco_promocional", "ativo", "motivo"}
CHAVES_NOVAS = {"preco_esperado", "sem_projecao", "variacao_nome"}
# Nunca na resposta (M-10 e o pedido): custo, comissão, margem ou frete.
PROIBIDAS = ("cust", "cost", "comiss", "commission", "marg", "frete", "shipping", "inputs")


# =========================================================== regras puras


def _regra(sku: str = "dg101", outras: tuple[str, ...] = ()) -> pv.RegraDaLinha:
    return pv.RegraDaLinha.de(sku, TAGS, outras)


def test_kits_de_1_a_8_em_qualquer_ordem_com_tag():
    r = _regra()
    kits = {
        "dg101.pi": 1,
        "dg101": 1,
        "dg101.pi+a001.pi": 1,
        "dg101.pi+a003.pi": 2,
        "dg101.pi+a004.pi": 3,
        "dg101.pi+a003.pi+a004.pi": 4,
        "dg101.pi+a004.pi+a019.pi": 5,
        "dg101.pi+a003.pi+a019.pi": 6,
        "dg101.pi+a020.pi": 7,
        KIT8: 8,
        # Em qualquer ordem.
        "dg101.pi+a020.pi+a019.pi+a003.pi": 8,
        "dg101.pi+a019.pi+a004.pi": 5,
        "dg101.pi+a004+a003.sp": 4,
        # Tag de qualquer peça (ou nenhuma), maiúsculas e espaços.
        "DG101.RA + A003.RA + A019 + a020.sp": 8,
        "dg101+a003": 2,
        " dg101.cd ": 1,
    }
    for sku, kit in kits.items():
        assert r.kit(sku) == pv.KitLido(kit, None, "dg101", r.kit(sku).resto), sku
    # O resto das peças sai em ordem, com as repetidas (o kit 1 sozinho = vazio).
    assert r.kit("dg101.pi").resto == ()
    assert r.kit("dg101.pi+a020.pi+a003.pi").resto == ("a003", "a020")
    nao_reconhecidos = {
        "dg101.pi+a003.pi+a003.pi": ("dg101", ("a003", "a003")),  # repetida não junta
        "dg101.xx+a003.xx": ("dg101.xx", ("a003.xx",)),  # tag fora da lista
        "dg101.pi+a003.xx": ("dg101", ("a003.xx",)),  # tag fora da lista no acessório
        "dg101.pi+a999.pi": ("dg101", ("a999",)),  # fora do mapa
        "dg102.pi+a001.pi": ("dg102", ("a001",)),  # outra 1ª peça
        "dg101.us": ("dg101.us", ()),  # outra 1ª peça (".us" não é tag)
        "dg101.pi+": ("dg101", ("",)),  # peça vazia
        "dg101.pi++a001.pi": ("dg101", ("", "a001")),
        "+a001.pi": ("", ("a001",)),
    }
    for sku, (primeira, resto) in nao_reconhecidos.items():
        assert r.kit(sku) == pv.KitLido(None, pv.MOTIVO_ACESSORIOS, primeira, resto), sku
    # Sem SKU.
    assert r.kit(None) == r.kit("  ") == pv.KitLido(None, pv.MOTIVO_ACESSORIOS)
    # Linha com vários códigos: a 1ª peça é qualquer um deles.
    flat = _regra("dg094, dg095 ,dg096")
    assert flat.kit("dg095.ra+a003.ra+a019.ra+a020.ra").kit == 8
    assert flat.kit("dg096.ra").kit == 1
    assert flat.kit("dg097.ra").kit is None


def _v(var: Any, sku: str | None, *, ext: str = "111", plataforma=SH, **campos):
    return pv.VinculoDoAnuncio(pv.chave(plataforma, ext, var), sku, **campos)


def _lj(var: Any, sku_loja: str | None, nome: str | None = None, *, ext: str = "111"):
    return pv.VariacaoDaLoja(pv.chave(SH, ext, var), sku_loja, nome)


def _variacoes(vinculos, loja=(), regra=None) -> dict[tuple[str, str], pv.Variacao]:
    return {v.chave: v for v in pv.variacoes_do_anuncio(vinculos, loja, regra or _regra())}


def _kit_motivo(v: pv.Variacao) -> tuple[int | None, str | None]:
    return v.kit, v.motivo


def test_cada_duvida_do_vinculo():
    duvida = (None, pv.MOTIVO_DUVIDA)
    # Variação vazia ou "0" (a Shopee sem modelo grava "0"; o TikTok sem SKU fica vazio).
    assert [_kit_motivo(v) for v in _variacoes([_v("0", "dg101.pi")]).values()] == [duvida]
    assert [_kit_motivo(v) for v in _variacoes([_v(None, "dg101.pi")]).values()] == [duvida]
    tiktok = _variacoes([_v("", "dg101.pi", plataforma=TT)])
    assert list(tiktok) == [("111", "")] and _kit_motivo(tiktok[("111", "")]) == duvida
    # Dois vínculos de kits diferentes na mesma variação — também pelo apelido "item_model"
    # da Shopee, que é a mesma chave.
    dois = _variacoes([_v("5", "dg101.pi"), _v(None, KIT8, ext="111_5")])
    assert list(dois) == [("111", "5")]
    assert _kit_motivo(dois[("111", "5")]) == duvida
    assert dois[("111", "5")].restos == {(), ("a003", "a019", "a020")}
    # Repetido do MESMO kit não é dúvida.
    assert _kit_motivo(_variacoes([_v("5", "dg101.pi"), _v("5", "dg101.sp")])[("111", "5")]) == (
        1,
        None,
    )
    # SKU da loja (listing_variations) de outra linha, de outro kit e o curinga "xx1".
    for sku_loja in ("dg102.pi", "dg101.pi", " XX1 "):
        (v,) = _variacoes([_v("5", KIT8)], [_lj("5", sku_loja)]).values()
        assert _kit_motivo(v) == duvida, sku_loja
    # Vazio não conta; o mesmo kit com outra tag é o mesmo.
    for sku_loja in ("", None, "dg101.ra+a020.ra+a003.ra+a019.ra"):
        (v,) = _variacoes([_v("5", KIT8)], [_lj("5", sku_loja)]).values()
        assert _kit_motivo(v) == (8, None), sku_loja
    # Sem a linha da listing_variations (TikTok), vale o external_sku.
    (v,) = _variacoes([_v("5", KIT8, external_sku="dg101.pi")]).values()
    assert _kit_motivo(v) == duvida
    (v,) = _variacoes([_v("5", KIT8, external_sku=" ")]).values()
    assert _kit_motivo(v) == (8, None)
    # Com a linha da loja, a coluna dela vale (mesmo vazia) e o external_sku velho não.
    (v,) = _variacoes([_v("5", KIT8, external_sku="dg102.pi")], [_lj("5", None)]).values()
    assert _kit_motivo(v) == (8, None)
    # Acessórios não reconhecidos vêm do SKU do vínculo.
    (v,) = _variacoes([_v("5", "dg101.pi+a999.pi")], [_lj("5", "dg102")]).values()
    assert _kit_motivo(v) == (None, pv.MOTIVO_ACESSORIOS)


def test_variacao_sem_vinculo_e_de_outra_linha():
    vinculos = [
        _v("1", "dg101.pi"),
        # Ligada a um produto de OUTRA linha: nem conta, nem é "sem vínculo".
        _v("12", "dg102.pi"),
    ]
    loja = [
        _lj("1", "dg101.pi", "Preto"),
        _lj("9", "dg101.pi+a003.pi", "Kit 2 Azul"),
        _lj("10", "xx1", "Avulso"),  # D1: sem vínculo com xx1 não casa
        _lj("11", "dg102.pi"),  # outra linha
        _lj("12", "dg101.pi"),
        _lj("13", "dg101.pi+a003.pi+a019.pi+a020.pi"),
    ]
    vs = _variacoes(vinculos, loja)
    assert set(vs) == {("111", "1"), ("111", "9"), ("111", "13")}
    assert (vs[("111", "1")].com_vinculo, vs[("111", "1")].nome) == (True, "Preto")
    sem = vs[("111", "9")]
    assert (sem.com_vinculo, sem.kit, sem.motivo, sem.nome, sem.morta) == (
        False,
        2,
        pv.MOTIVO_DUVIDA,
        "Kit 2 Azul",
        False,
    )
    # Sem o nome da loja: o SKU.
    assert vs[("111", "13")].nome == "dg101.pi+a003.pi+a019.pi+a020.pi"
    # Sem listing_variations: o SKU do vínculo; o vínculo de outra linha do Celular (pelo SKU
    # inteiro) fica de fora como no resolvedor.
    so_vinculo = _variacoes(
        [_v("1", "dg101.pi"), _v("2", "dg101.us+a001")], (), _regra("dg101", outras=("dg101.us",))
    )
    assert list(so_vinculo) == [("111", "1")]
    assert so_vinculo[("111", "1")].nome == "dg101.pi"


def _situacao(*variacoes: tuple[str, str, bool] | tuple[str, str]) -> str:
    vinculos = [
        _v(str(i), sku, morto=bool(resto and resto[0]))
        for i, (sku, *resto) in enumerate(variacoes, start=1)
    ]
    return pv.situacao_do_anuncio(pv.variacoes_do_anuncio(vinculos, (), _regra()))


def test_comum_misto_e_trava():
    assert _situacao(("dg101.pi",), (KIT8,)) == pv.MISTO  # 8+1
    assert _situacao(("dg101.pi",), ("dg101.pi+a003.pi",)) == pv.MISTO  # 1+2
    assert _situacao((KIT8, True), ("dg101.pi",)) == pv.MISTO  # 8 morto + 1 vivo
    assert _situacao(("dg101.pi",), ("dg101.sp+a001.sp",)) == pv.COMUM  # sozinho e +a001
    assert _situacao((KIT8,), ("dg101.sp+a003+a019+a020",)) == pv.COMUM  # 8 e 8
    assert (
        _situacao(
            (KIT8,),
        )
        == pv.COMUM
    )
    # Trava: não misto, 2+ variações, alguma não morta null e restos diferentes.
    assert _situacao((KIT8,), ("dg101.pi+a999.pi",)) == pv.TRAVA  # 8+null
    assert _situacao(("dg101.pi",), ("dg101.pi+a999.pi",)) == pv.TRAVA  # 1+null
    assert _situacao(("dg101.pi+a998.pi",), ("dg101.pi+a999.pi",)) == pv.TRAVA  # null+null
    # A null morta não trava; null sozinha também não; mesmo resto também não.
    assert _situacao((KIT8,), ("dg101.pi+a999.pi", True)) == pv.COMUM
    assert (
        _situacao(
            ("dg101.pi+a999.pi",),
        )
        == pv.COMUM
    )
    assert _situacao(("dg101.pi+a999.pi",), ("dg101.sp+a999.sp",)) == pv.COMUM
    # O resto do SKU da loja também conta (variação "0" com o SKU do kit 8 na loja).
    vs = pv.variacoes_do_anuncio(
        [_v("0", KIT8), _v("2", KIT8)], [_lj("0", "dg101.pi+a003.pi")], _regra()
    )
    assert pv.situacao_do_anuncio(vs) == pv.TRAVA
    # D2: o curinga "xx1" na loja deixa a variação em dúvida (D1), mas não entra nos restos —
    # senão viraria o resto () do kit 1 e duas variações do kit 8 travariam a célula.
    for curinga in ("xx1", " XX1 "):
        vs = pv.variacoes_do_anuncio(
            [_v("1", KIT8), _v("2", KIT8)], [_lj("1", curinga), _lj("2", KIT8)], _regra()
        )
        um, dois = vs
        assert (_kit_motivo(um), _kit_motivo(dois)) == ((None, pv.MOTIVO_DUVIDA), (8, None))
        assert um.restos == dois.restos == {("a003", "a019", "a020")}, curinga
        assert pv.situacao_do_anuncio(vs) == pv.COMUM, curinga


def _conta(**campos) -> PricingAccount:
    padrao = {
        "name": "lucas mei",
        "platform": PricingPlatform.SHOPEE,
        "kit_number": 8,
        "canal": "kit",
        "commission": Decimal("0.14"),
        "margin1": Decimal("0.357"),
        "shipping1": Decimal("35"),
    }
    return PricingAccount(**{**padrao, **campos})


def _t8(**custos) -> PricingProduct:
    padrao = {"cost_kit1": Decimal("720"), "cost_kit8": Decimal("1102")}
    return PricingProduct(sku="dg101", name="T8", **{**padrao, **custos})


def test_t8_projeta_1177_e_nao_muda_a_conta():
    conta, linha = _conta(), _t8()
    assert calculate(conta, linha, None, 1).price == Decimal("1780")
    assert pv.preco_do_kit(conta, linha, None, 1, 1) == pv.PrecoDoKit(1177)
    # O kit da conta: o preço da célula (null).
    assert pv.preco_do_kit(conta, linha, None, 1, 8) == pv.PrecoDoKit()
    assert conta.kit_number == 8
    copia = pv.copia_da_conta(conta, 1)
    assert (copia.kit_number, copia.canal, copia.commission) == (1, "kit", Decimal("0.14"))
    assert (copia.margin1, copia.shipping1, copia.margin10) == (
        Decimal("0.357"),
        Decimal("35"),
        None,
    )


def test_cada_motivo_de_sem_preco_projetado(monkeypatch):
    sem = pv.PrecoDoKit(None, pv.MOTIVO_SEM_PROJECAO)
    conta = _conta()
    # cost_kit8 110,2 (≤ cost_kit1): o kit 1 não projeta; o kit 8 (da conta) segue a célula.
    linha = _t8(cost_kit8=Decimal("110.2"))
    assert pv.preco_do_kit(conta, linha, None, 1, 1) == sem
    assert pv.preco_do_kit(conta, linha, None, 1, 8) == pv.PrecoDoKit()
    # cost_kit1 72: 154 é menos da metade de 1780.
    assert pv.preco_do_kit(conta, _t8(cost_kit1=Decimal("72")), None, 1, 1) == sem
    # Custo vazio ou ≤ 0 no kit da variação (o calculate usaria o do kit 1)...
    assert pv.preco_do_kit(conta, _t8(), None, 1, 2) == sem
    assert pv.preco_do_kit(conta, _t8(cost_kit2=Decimal("0")), None, 1, 2) == sem
    # ... ou no da conta: nem o kit da conta, nem o outro.
    vazio = _t8(cost_kit8=None)
    assert pv.preco_do_kit(conta, vazio, None, 1, 8) == sem
    assert pv.preco_do_kit(conta, vazio, None, 1, 1) == sem
    # Composição "Kit N" do Celular com outras peças: só o kit dela.
    assert pv.preco_do_kit(conta, _t8(), None, 1, 8, fora_do_mapa={8}) == sem
    assert pv.preco_do_kit(conta, _t8(), None, 1, 1, fora_do_mapa={8}) == pv.PrecoDoKit(1177)
    assert pv.preco_do_kit(conta, _t8(), None, 1, 1, fora_do_mapa={1}) == sem
    # Custo do kit 2 a 8 da variação ≤ cost_kit1 (conta kit 1).
    conta1 = _conta(kit_number=1)
    assert pv.preco_do_kit(conta1, _t8(cost_kit2=Decimal("700")), None, 1, 2) == sem
    # Célula com override, travada ou desligada (o calculate não diz "computed").
    for ajuste in (
        PricingOverride(price_override=Decimal("1500"), cell_status=CellStatus.MANUAL),
        PricingOverride(price_override=Decimal("1500"), cell_status=CellStatus.LOCKED),
        PricingOverride(cell_status=CellStatus.DISABLED),
    ):
        assert pv.preco_do_kit(conta, _t8(), ajuste, 1, 1) == sem, ajuste.cell_status
    # Célula sem preço (sem comissão) e linha sem tipo.
    assert pv.preco_do_kit(_conta(commission=None), _t8(), None, 1, 1) == sem
    assert pv.preco_do_kit(conta, _t8(), None, None, 1) == sem
    # Projetado mais do dobro e igual ao da célula (conta kit 1, célula 1177).
    assert pv.preco_do_kit(conta1, _t8(cost_kit8=Decimal("1800")), None, 1, 8) == sem
    assert pv.preco_do_kit(conta1, _t8(cost_kit8=Decimal("720.01")), None, 1, 8) == sem
    assert pv.preco_do_kit(conta1, _t8(), None, 1, 8) == pv.PrecoDoKit(1780)
    # has_override e cell_status sozinhos (cor, erro, sem vínculo, NA/SV) projetam.
    for status in (CellStatus.AUTO, CellStatus.ERROR, CellStatus.NO_LINK, CellStatus.SV):
        ajuste = PricingOverride(cell_status=status, cell_color="#ff0000")
        assert pv.preco_do_kit(conta, _t8(), ajuste, 1, 1) == pv.PrecoDoKit(1177), status

    # A cópia com o kit da conta não dá o preço da célula.
    real = pv.copia_da_conta

    def _sem_frete(c, kit):
        return SimpleNamespace(**{**vars(real(c, kit)), "shipping1": 0})

    monkeypatch.setattr(pv, "copia_da_conta", _sem_frete)
    assert pv.preco_do_kit(conta, _t8(), None, 1, 1) == sem

    # Projetado vazio (a cópia do outro kit sem margem).
    def _sem_margem_no_outro(c, kit):
        copia = real(c, kit)
        if kit != c.kit_number:
            copia.margin1 = None
        return copia

    monkeypatch.setattr(pv, "copia_da_conta", _sem_margem_no_outro)
    assert pv.preco_do_kit(conta, _t8(), None, 1, 1) == sem


def test_composicao_kit_n_contra_o_mapa():
    iguais = [
        ("Kit 1", "+a001"),
        ("kit 2", "+A003.pi"),
        ("KIT 03", " + a004 "),
        ("Kit 4", "+a004+a003"),
        ("Kit 5", "+a019.ra+a004.ra"),
        ("Kit 6", "+a003+a019"),
        ("Kit  7", "+a020"),
        ("KIT 08", "+a020+a003+a019"),
        ("Kit 8", "+a003.pi+a019.pi+a020.pi"),
        # Não é "Kit N" do mapa: não conta.
        ("Kit 9", "+x"),
        ("Kit 0", "+x"),
        ("Avulso", "+a001"),
        (None, None),
    ]
    assert pv.kits_fora_do_mapa(iguais, TAGS) == frozenset()
    diferentes = [
        ("KIT 08", "+a003+a019"),  # outra peça
        ("Kit 8", "+a003+a019+a020"),  # um igual não salva o diferente
        ("Kit 2", "+a003+a003"),  # repetida
        ("Kit 1", None),  # estrutura vazia
        ("Kit 7", "+a020.xx"),  # tag fora da lista
    ]
    assert pv.kits_fora_do_mapa(diferentes, TAGS) == {8, 2, 1, 7}


# =========================================================== pelo banco


def _integracao(dono: User, nome: str, plataforma: IntegrationPlatform) -> Integration:
    return Integration(
        user_id=dono.id,
        platform=plataforma,
        name=nome,
        credentials=encrypt_json({"access_token": "tok-teste"}),
    )


@pytest_asyncio.fixture
async def admin(make_user) -> User:
    return await make_user(role=UserRole.ADMIN)


@pytest_asyncio.fixture
async def cena(db: AsyncSession, admin: User) -> SimpleNamespace:
    """Celular (tipo 1 = "regular"), Eletro e Mala; as tags de envio e as composições Kit 1 a 8
    do Celular iguais ao mapa (o Kit 8 como "KIT 08"). Contas do Celular, todas kit 8 com
    comissão 14%, margem 35,7% e frete 35 (a "lucas mei" do exemplo): Shopee, TikTok, ML e
    Amazon; mais uma Shopee kit 8 no Eletro e na Mala. Linhas: T8 (dg101: kit 1 720, kit 2 800,
    kit 8 1102 → 1780) e Flat 3C (dg094,dg095,dg096: kit 1 500, kit 8 880)."""
    raizes = {
        slug: Segment(name=slug.title(), slug=slug, sort_order=i)
        for i, slug in enumerate(("celular", "eletro", "mala"))
    }
    db.add_all(raizes.values())
    await db.flush()
    folhas = {
        slug: Segment(name=f"{slug} regular", slug=f"{slug}-1", sort_order=0, parent_id=r.id)
        for slug, r in raizes.items()
    }
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    composicao = ProdutoCadastroTipo(nome="Composição", chave=CHAVE_COMPOSICAO)
    centro = CentroCusto(nome="Celular", segment_id=raizes["celular"].id, fixo=True)
    db.add_all([*folhas.values(), tag, composicao, centro])
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tag.id, nome=t) for t in TAGS)
    estruturas = {
        "Kit 1": "+a001",
        "Kit 2": "+a003",
        "Kit 3": "+a004",
        "Kit 4": "+a003+a004",
        "Kit 5": "+a004+a019",
        "Kit 6": "+a003+a019",
        "Kit 7": "+a020",
        "KIT 08": "+a003+a019+a020",
    }
    db.add_all(
        ProdutoCadastro(tipo_id=composicao.id, nome=n, centro_custo_id=centro.id, estrutura=e)
        for n, e in estruturas.items()
    )
    integ = {
        "sh": _integracao(admin, "lucas mei", SH),
        "tt": _integracao(admin, "tiktok mei", TT),
        "ml": _integracao(admin, "ml mei", IntegrationPlatform.ML),
        "amz": _integracao(admin, "amazon mei", IntegrationPlatform.AMAZON),
        "sh_el": _integracao(admin, "shopee eletro", SH),
    }
    db.add_all(integ.values())
    await db.flush()

    def conta(nome, plataforma, integracao, raiz="celular", **campos) -> PricingAccount:
        return PricingAccount(
            user_id=admin.id,
            name=nome,
            platform=plataforma,
            segment_id=raizes[raiz].id,
            integration_id=integracao.id,
            kit_number=8,
            commission=Decimal("0.14"),
            margin1=Decimal("0.357"),
            shipping1=Decimal("35"),
            **campos,
        )

    contas = SimpleNamespace(
        sh=conta("lucas mei", PricingPlatform.SHOPEE, integ["sh"]),
        tt=conta("tiktok mei", PricingPlatform.TIKTOK, integ["tt"]),
        ml=conta("ml mei", PricingPlatform.ML, integ["ml"], listing_type="ml classico"),
        amz=conta("amazon mei", PricingPlatform.AMAZON, integ["amz"]),
        eletro=conta("shopee eletro", PricingPlatform.SHOPEE, integ["sh_el"], raiz="eletro"),
        mala=conta("shopee mala", PricingPlatform.SHOPEE, integ["sh_el"], raiz="mala"),
    )
    db.add_all(vars(contas).values())

    def linha(raiz: str, sku: str, **custos) -> PricingProduct:
        return PricingProduct(
            user_id=admin.id, sku=sku, name=f"Linha {sku}", segment_id=folhas[raiz].id, **custos
        )

    linhas = SimpleNamespace(
        t8=linha(
            "celular",
            "dg101",
            cost_kit1=Decimal("720"),
            cost_kit2=Decimal("800"),
            cost_kit8=Decimal("1102"),
        ),
        flat=linha(
            "celular", "dg094,dg095,dg096", cost_kit1=Decimal("500"), cost_kit8=Decimal("880")
        ),
        eletro=linha("eletro", "dg101", cost_kit1=Decimal("720"), cost_kit8=Decimal("1102")),
        mala=linha("mala", "dg101", cost_kit1=Decimal("720"), cost_kit8=Decimal("1102")),
    )
    db.add_all(vars(linhas).values())
    await db.commit()
    return SimpleNamespace(
        admin=admin, raizes=raizes, integ=integ, contas=contas, linhas=linhas, produtos={}
    )


async def _vincular(
    db: AsyncSession, cena, integ: str, ext: str, pares: list[tuple[Any, str]], **campos
) -> list[ProductLink]:
    """Os vínculos (variação → SKU do produto) do anúncio `ext` na integração `integ`."""
    integracao = cena.integ[integ]
    links = []
    for var, sku in pares:
        produto = cena.produtos.get(sku)
        if produto is None:
            produto = cena.produtos[sku] = Product(user_id=cena.admin.id, sku=sku, name=sku)
            db.add(produto)
            await db.flush()
        links.append(
            ProductLink(
                user_id=cena.admin.id,
                product_id=produto.id,
                integration_id=integracao.id,
                platform=integracao.platform,
                external_id=ext,
                variation_id=var,
                **campos,
            )
        )
    db.add_all(links)
    await db.flush()
    return links


def _loja(cena, integ: str, ext: str, linhas: list[tuple[Any, str | None, str | None]], **campos):
    integracao = cena.integ[integ]
    return [
        ListingVariation(
            integration_id=integracao.id,
            platform=integracao.platform,
            external_id=ext,
            variation_id=var,
            sku_loja=sku_loja,
            variacao_nome=nome,
            **campos,
        )
        for var, sku_loja, nome in linhas
    ]


def _item(ext: str, var: Any, preco: float = 1780.0, **campos) -> dict[str, Any]:
    return {
        "anuncio": ext,
        "variacao": var,
        "preco": preco,
        "preco_promocional": None,
        "ativo": True,
        "motivo": None,
        **campos,
    }


async def _gravar(db: AsyncSession, conta, linha, itens, department: str = "celular"):
    db.add(
        PricingConferencia(
            pricing_account_id=conta.id,
            pricing_product_id=linha.id,
            department=department,
            preco_tabela=Decimal("1780"),
            situacao="conferida",
            anuncios=itens,
        )
    )
    await db.flush()


class _ContaConsultas:
    """A sessão de verdade, contando as consultas (e falhando, se pedido)."""

    def __init__(self, sessao: AsyncSession) -> None:
        self.sessao = sessao
        self.consultas = 0
        self.falhar = False

    async def execute(self, *args, **kwargs):
        self.consultas += 1
        if self.falhar:
            raise RuntimeError("banco fora do ar")
        return await self.sessao.execute(*args, **kwargs)

    def begin_nested(self):
        return self.sessao.begin_nested()


async def _t8_real(db: AsyncSession, cena) -> list[dict[str, Any]]:
    """O T8 da lucas mei (03/12): 58270127108 com o kit 1 e o kit 8; 58270127117 só com o kit 1
    e umas 20 variações "xx1" sem vínculo. Devolve os itens gravados da célula."""
    await _vincular(db, cena, "sh", "58270127108", [("228816745976", "dg101.pi")])
    await _vincular(db, cena, "sh", "58270127108", [("239451860101", KIT8)])
    await _vincular(db, cena, "sh", "58270127117", [("300", "dg101.pi")])
    db.add_all(
        _loja(
            cena,
            "sh",
            "58270127108",
            [("228816745976", "dg101.pi", "Só o aparelho"), ("239451860101", KIT8, "Kit 8")],
        )
    )
    db.add_all(_loja(cena, "sh", "58270127117", [("300", "dg101.pi", "Preto")]))
    db.add_all(_loja(cena, "sh", "58270127117", [(str(400 + i), "xx1", None) for i in range(20)]))
    itens = [
        _item("58270127108", "228816745976"),
        _item("58270127108", "239451860101"),
        _item("58270127117", "300"),
    ]
    await _gravar(db, cena.contas.sh, cena.linhas.t8, itens)
    await db.commit()
    return itens


def _celulas(corpo: dict) -> dict[tuple[str, str], dict]:
    return {(c["pricing_account_id"], c["pricing_product_id"]): c for c in corpo["celulas"]}


def _sem_nada_proibido(valor: Any) -> None:
    if isinstance(valor, dict):
        for k, v in valor.items():
            assert not any(p in k.lower() for p in PROIBIDAS), k
            _sem_nada_proibido(v)
    elif isinstance(valor, list):
        for v in valor:
            _sem_nada_proibido(v)


async def test_t8_no_get_para_o_administrador_e_para_a_equipe(
    db: AsyncSession, client: AsyncClient, make_user, cena, auth_as: Callable
):
    c = cena
    gravados = await _t8_real(db, c)
    auth_as(c.admin)
    r = await client.get("/api/pricing/conferencia", params={"department": "celular"})
    assert r.status_code == 200, r.text
    _sem_nada_proibido(r.json()["celulas"])
    cel = _celulas(r.json())[(str(c.contas.sh.id), str(c.linhas.t8.id))]
    assert cel["envio_por_variacao"] is False
    assert cel["variacoes_sem_vinculo"] == []  # as "xx1" sem vínculo nem entram
    kit1, kit8, comum = cel["anuncios"]
    assert {k: kit1[k] for k in (*CHAVES_NOVAS, "kit")} == {
        "preco_esperado": 1177,
        "sem_projecao": None,
        "variacao_nome": "Só o aparelho",
        "kit": 1,
    }
    assert isinstance(kit1["preco_esperado"], int)
    assert {k: kit8[k] for k in (*CHAVES_NOVAS, "kit")} == {
        "preco_esperado": None,
        "sem_projecao": None,
        "variacao_nome": "Kit 8",
        "kit": 8,
    }
    # 58270127117 (só o dg101.pi) é comum: a célula como hoje, só com os campos vazios.
    assert comum == {
        **gravados[2],
        "preco_esperado": None,
        "sem_projecao": None,
        "variacao_nome": "Preto",
    }
    # Os campos de hoje do item não mudam.
    for antes, depois in zip(gravados, cel["anuncios"], strict=True):
        assert {k: depois[k] for k in CHAVES_DE_SEMPRE} == antes
    assert (cel["preco_tabela"], cel["situacao"]) == (1780.0, "conferida")

    # Equipe (M-10): o mesmo preço, sem o kit.
    loja = StoreInfo(
        user_id=c.admin.id,
        platform="shopee",
        account_name="lucas mei",
        sales_team=101,
        integration_id=c.integ["sh"].id,
    )
    db.add(loja)
    vendedor = await make_user(role=UserRole.USER, permissions=PERM_VER)
    vendedor.sales_teams = [101]
    await db.commit()
    auth_as(vendedor)
    r = await client.get("/api/pricing/conferencia", params={"department": "celular"})
    assert r.status_code == 200, r.text
    _sem_nada_proibido(r.json()["celulas"])
    (cel,) = r.json()["celulas"]
    assert cel["pricing_account_id"] == str(c.contas.sh.id)
    assert cel["envio_por_variacao"] is False
    assert [a["preco_esperado"] for a in cel["anuncios"]] == [1177, None, None]
    assert all("kit" not in a for a in cel["anuncios"])
    assert set(cel["anuncios"][0]) == CHAVES_DE_SEMPRE | CHAVES_NOVAS
    # A régua do M-10 (`push.payload_para`): o que é só do administrador sai para ele.
    assert payload_para(vendedor, {"inputs": 1}) == {}
    assert payload_para(c.admin, {"inputs": 1}) == {"inputs": 1}

    # Nada foi gravado: o item, a conta (kit_number) e o resto do banco.
    (gravada,) = (
        (await db.execute(select(PricingConferencia).execution_options(populate_existing=True)))
        .scalars()
        .all()
    )
    assert gravada.anuncios == gravados
    assert (
        await db.execute(
            select(PricingAccount.kit_number).where(PricingAccount.id == c.contas.sh.id)
        )
    ).scalar_one() == 8


async def test_flat_3c_tres_kit_1_com_vinculo_e_tres_kit_8_sem(db: AsyncSession, cena):
    """58270123196 (Flat 3C, linha dg094/95/96, conta kit 8): o kit 1 das três cores com
    vínculo leva 830; as três do kit 8 sem vínculo contam (misto), mas sem preço."""
    c = cena
    await _vincular(
        db,
        c,
        "sh",
        "58270123196",
        [("1", "dg094.ra"), ("2", "dg095.ra"), ("3", "dg096.ra")],
    )
    db.add_all(
        _loja(
            c,
            "sh",
            "58270123196",
            [
                ("1", "dg094.ra", "Preto"),
                ("2", "dg095.ra", "Azul"),
                ("3", "dg096.ra", "Verde"),
                ("4", "dg094.ra+a003.ra+a019.ra+a020.ra", "Preto Kit 8"),
                ("5", "dg095.ra+a003.ra+a019.ra+a020.ra", "Azul Kit 8"),
                ("6", "dg096.ra+a003.ra+a019.ra+a020.ra", None),
            ],
        )
    )
    # Sumida da loja e a linha "variações não lidas": não contam.
    db.add_all(
        _loja(c, "sh", "58270123196", [("7", "dg094.ra+a001.ra", None)], sumiu_em=datetime.now(UTC))
    )
    db.add_all(
        _loja(c, "sh", "58270123196", [(None, "dg094.ra+a003.ra", None)], variacoes_nao_lidas=True)
    )
    await db.commit()
    itens = [_item("58270123196", v, 1429.0) for v in ("1", "2", "3")]
    (acr,) = await pv.acrescimos_da_conferencia(
        db, "celular", [(c.contas.sh.id, c.linhas.flat.id, itens)], admin=True
    )
    assert [(a["preco_esperado"], a["sem_projecao"], a["kit"]) for a in acr.anuncios] == [
        (830, None, 1)
    ] * 3
    assert [a["variacao_nome"] for a in acr.anuncios] == ["Preto", "Azul", "Verde"]
    assert acr.variacoes_sem_vinculo == [
        {
            "anuncio": "58270123196",
            "variacao": var,
            "preco": None,
            "preco_promocional": None,
            "ativo": None,
            "motivo": None,
            "preco_esperado": None,
            "sem_projecao": pv.MOTIVO_DUVIDA,
            "variacao_nome": nome,
            "kit": 8,
        }
        for var, nome in (
            ("4", "Preto Kit 8"),
            ("5", "Azul Kit 8"),
            ("6", "dg096.ra+a003.ra+a019.ra+a020.ra"),
        )
    ]
    # Os itens recebidos não mudam.
    assert itens == [_item("58270123196", v, 1429.0) for v in ("1", "2", "3")]


async def test_item_gravado_de_vinculo_desfeito_sai_uma_vez_so(db: AsyncSession, cena):
    """A conferência das 10h gravou o item da variação 4 do Flat 3C, então ligada ao kit 8; às
    10h30 o vínculo é desfeito (a linha sai de product_links e a de listing_variations fica).
    Até a próxima conferência, o GET mostra o item gravado com "Vínculo em dúvida" na lista
    `anuncios` — e a variação 4 não sai de novo em `variacoes_sem_vinculo`."""
    c = cena
    await _vincular(
        db, c, "sh", "58270123196", [("1", "dg094.ra"), ("2", "dg095.ra"), ("3", "dg096.ra")]
    )
    (desfeito,) = await _vincular(
        db, c, "sh", "58270123196", [("4", "dg094.ra+a003.ra+a019.ra+a020.ra")]
    )
    db.add_all(
        _loja(
            c,
            "sh",
            "58270123196",
            [
                ("1", "dg094.ra", "Preto"),
                ("2", "dg095.ra", "Azul"),
                ("3", "dg096.ra", "Verde"),
                ("4", "dg094.ra+a003.ra+a019.ra+a020.ra", "Preto Kit 8"),
                ("5", "dg095.ra+a003.ra+a019.ra+a020.ra", "Azul Kit 8"),
            ],
        )
    )
    await db.commit()
    itens = [_item("58270123196", v, 1429.0) for v in ("1", "2", "3", "4")]
    celula = [(c.contas.sh.id, c.linhas.flat.id, itens)]
    # Às 10h, com o vínculo: o 4 é o kit da conta (o preço da célula).
    (acr,) = await pv.acrescimos_da_conferencia(db, "celular", celula, admin=True)
    quatro = acr.anuncios[3]
    assert [quatro[k] for k in ("variacao", "preco_esperado", "sem_projecao", "kit")] == [
        "4",
        None,
        None,
        8,
    ]
    assert [a["variacao"] for a in acr.variacoes_sem_vinculo] == ["5"]

    await db.delete(desfeito)
    await db.commit()
    for admin in (True, False):
        (acr,) = await pv.acrescimos_da_conferencia(db, "celular", celula, admin=admin)
        assert [
            (a["variacao"], a["preco_esperado"], a["sem_projecao"], a["variacao_nome"])
            for a in acr.anuncios
        ] == [
            ("1", 830, None, "Preto"),
            ("2", 830, None, "Azul"),
            ("3", 830, None, "Verde"),
            ("4", None, pv.MOTIVO_DUVIDA, "Preto Kit 8"),
        ]
        assert [a.get("kit") for a in acr.anuncios] == ([1, 1, 1, 8] if admin else [None] * 4)
        # Só a 5 (nunca gravada) fica de fora da lista; a 4 não sai duas vezes.
        assert [(a["variacao"], a["sem_projecao"]) for a in acr.variacoes_sem_vinculo] == [
            ("5", pv.MOTIVO_DUVIDA)
        ]
        chaves = [(a["anuncio"], a["variacao"]) for a in acr.anuncios + acr.variacoes_sem_vinculo]
        assert len(chaves) == len(set(chaves))


def _por_anuncio(acr: pv.Acrescimo) -> dict[str, list[tuple]]:
    out: dict[str, list[tuple]] = {}
    for a in acr.anuncios:
        out.setdefault(a["anuncio"], []).append(
            (a["preco_esperado"], a["sem_projecao"], a.get("kit", "sem kit"))
        )
    return out


async def test_mistos_e_travas_pelo_banco(db: AsyncSession, cena):
    """Conta Shopee e TikTok kit 8, linha T8 (1780): 8+1, sozinho e +a001, 1+2, pausado,
    8 morto + 1 vivo e as travas 8+null, 1+null e null+null."""
    c = cena
    sem = pv.MOTIVO_SEM_PROJECAO
    anuncios = {
        "A801": [("1", "dg101.pi"), ("2", KIT8)],
        "A802": [("1", "dg101.pi"), ("2", "dg101.pi+a001.pi")],
        "A803": [("1", "dg101.pi"), ("2", "dg101.pi+a003.pi")],
        "A806": [("1", KIT8), ("2", "dg101.pi+a999.pi")],
        "A807": [("1", "dg101.pi"), ("2", "dg101.pi+a999.pi")],
        "A808": [("1", "dg101.pi+a998.pi"), ("2", "dg101.pi+a999.pi")],
    }
    for ext, pares in anuncios.items():
        await _vincular(db, c, "sh", ext, pares)
    # Pausado (fora da venda) também conta.
    await _vincular(db, c, "sh", "A804", [("1", KIT8)], anuncio_status="paused")
    await _vincular(db, c, "sh", "A804", [("2", "dg101.pi")])
    # 8 morto + 1 vivo.
    await _vincular(db, c, "sh", "A805", [("1", KIT8)], morto_desde=datetime.now(UTC))
    await _vincular(db, c, "sh", "A805", [("2", "dg101.pi")])
    # null por dúvida (xx1 na loja) + null: trava.
    await _vincular(db, c, "sh", "A809", [("1", "dg101.pi"), ("2", "dg101.pi+a999.pi")])
    db.add_all(_loja(c, "sh", "A809", [("1", "xx1", None)]))
    # TikTok: 8+1 e a variação vazia (sem SKU do TikTok) em dúvida.
    await _vincular(db, c, "tt", "T801", [("s1", "dg101.pi"), ("s8", KIT8), ("", "dg101.pi")])
    await db.commit()
    itens_sh = [
        _item(ext, var, ativo=ext != "A804" or var != "1")
        for ext in ("A801", "A802", "A803", "A804", "A805", "A806", "A807", "A808", "A809")
        for var in ("1", "2")
    ]
    itens_tt = [_item("T801", v) for v in ("s1", "s8", None)]
    sh, tt = await pv.acrescimos_da_conferencia(
        db,
        "celular",
        [(c.contas.sh.id, c.linhas.t8.id, itens_sh), (c.contas.tt.id, c.linhas.t8.id, itens_tt)],
        admin=True,
    )
    ac, du = pv.MOTIVO_ACESSORIOS, pv.MOTIVO_DUVIDA
    assert _por_anuncio(sh) == {
        "A801": [(1177, None, 1), (None, None, 8)],  # 8+1
        "A802": [(None, None, "sem kit")] * 2,  # sozinho e +a001: comum
        "A803": [(1177, None, 1), (1303, None, 2)],  # 1+2 em conta kit 8
        "A804": [(None, None, 8), (1177, None, 1)],  # pausado
        "A805": [(None, None, 8), (1177, None, 1)],  # 8 morto + 1 vivo
        "A806": [(None, None, "sem kit"), (None, ac, "sem kit")],  # trava 8+null
        "A807": [(None, sem, "sem kit"), (None, ac, "sem kit")],  # trava 1+null
        "A808": [(None, ac, "sem kit"), (None, ac, "sem kit")],  # trava null+null
        "A809": [(None, du, "sem kit"), (None, ac, "sem kit")],  # trava dúvida+null
    }
    assert sh.variacoes_sem_vinculo == []
    assert _por_anuncio(tt) == {"T801": [(1177, None, 1), (None, None, 8), (None, du, None)]}
    # Administrador não: o mesmo, sem o kit.
    sh_equipe, _ = await pv.acrescimos_da_conferencia(
        db,
        "celular",
        [(c.contas.sh.id, c.linhas.t8.id, itens_sh), (c.contas.tt.id, c.linhas.t8.id, itens_tt)],
        admin=False,
    )
    assert [a["preco_esperado"] for a in sh_equipe.anuncios] == [
        a["preco_esperado"] for a in sh.anuncios
    ]
    assert all("kit" not in a for a in sh_equipe.anuncios)


async def test_comum_ml_amazon_eletro_mala_e_banco_iguais(
    db: AsyncSession, client: AsyncClient, cena, auth_as: Callable
):
    """Os mesmos SKUs do misto, mas a célula é comum, ML, Amazon, Eletro ou Mala: a resposta é a
    de hoje (sem as chaves novas) e nada no banco muda."""
    c = cena
    await _vincular(db, c, "sh", "C001", [("1", "dg101.pi")])  # comum
    await _vincular(db, c, "ml", "MLB801", [(None, "dg101.pi+a001.pi")])
    await _vincular(db, c, "ml", "MLB802", [(None, KIT8)])
    await _vincular(db, c, "amz", "B0801", [(None, "dg101.pi")])
    await _vincular(db, c, "amz", "B0801", [("x", KIT8)])
    await _vincular(db, c, "sh_el", "E801", [("1", "dg101.pi"), ("2", KIT8)])
    itens = {
        "comum": [_item("C001", "1")],
        "ml": [_item("MLB801", None), _item("MLB802", None)],
        "amz": [_item("B0801", None), _item("B0801", "x")],
        "eletro": [_item("E801", "1"), _item("E801", "2")],
        "mala": [_item("E801", "1"), _item("E801", "2")],
    }
    await _gravar(db, c.contas.sh, c.linhas.t8, itens["comum"])
    await _gravar(db, c.contas.ml, c.linhas.t8, itens["ml"])
    await _gravar(db, c.contas.amz, c.linhas.t8, itens["amz"])
    await _gravar(db, c.contas.eletro, c.linhas.eletro, itens["eletro"], "eletro")
    await _gravar(db, c.contas.mala, c.linhas.mala, itens["mala"], "mala")
    await db.commit()

    async def _foto() -> dict[str, Any]:
        def _linhas(tabela: str, colunas: str) -> Any:
            return text(f"SELECT {colunas} FROM {tabela} ORDER BY 1")  # noqa: S608

        return {
            tabela: [tuple(r) for r in (await db.execute(_linhas(tabela, colunas))).all()]
            for tabela, colunas in (
                ("pricing_conferencia", "pricing_account_id::text, anuncios::text, conferido_em"),
                ("pricing_accounts", "id::text, kit_number, updated_at"),
                ("pricing_products", "id::text, cost_kit1, cost_kit8, updated_at"),
                ("pricing_overrides", "id::text"),
                ("product_links", "id::text, updated_at"),
                ("listing_variations", "id::text"),
            )
        }

    antes = await _foto()
    auth_as(c.admin)
    for department, contas in (
        ("celular", (c.contas.sh, c.contas.ml, c.contas.amz)),
        ("eletro", (c.contas.eletro,)),
        ("mala", (c.contas.mala,)),
    ):
        r = await client.get("/api/pricing/conferencia", params={"department": department})
        assert r.status_code == 200, r.text
        celulas = r.json()["celulas"]
        assert {x["pricing_account_id"] for x in celulas} == {str(x.id) for x in contas}
        for cel in celulas:
            assert "envio_por_variacao" not in cel and "variacoes_sem_vinculo" not in cel
            for item in cel["anuncios"]:
                assert set(item) == CHAVES_DE_SEMPRE, department
    # O serviço: Eletro e Mala nem consultam; só ML/Amazon param depois das contas.
    sessao = _ContaConsultas(db)
    for department, conta, linha in (
        ("eletro", c.contas.eletro, c.linhas.eletro),
        ("mala", c.contas.mala, c.linhas.mala),
    ):
        assert await pv.acrescimos_da_conferencia(
            sessao, department, [(conta.id, linha.id, itens[department])], admin=True
        ) == [None]
    assert sessao.consultas == 0
    assert await pv.acrescimos_da_conferencia(
        sessao,
        "celular",
        [(c.contas.ml.id, c.linhas.t8.id, itens["ml"]), (c.contas.amz.id, c.linhas.t8.id, [])],
        admin=True,
    ) == [None, None]
    assert sessao.consultas == 2
    assert await _foto() == antes


async def test_mesmo_numero_de_consultas_com_1_e_50_celulas(db: AsyncSession, cena):
    c = cena
    itens = await _t8_real(db, c)
    await _vincular(db, c, "tt", "T801", [("s1", "dg101.pi"), ("s8", KIT8)])
    await db.commit()
    itens_tt = [_item("T801", "s1"), _item("T801", "s8")]
    um = _ContaConsultas(db)
    (acr,) = await pv.acrescimos_da_conferencia(
        um, "celular", [(c.contas.sh.id, c.linhas.t8.id, itens)], admin=True
    )
    assert acr.anuncios[0]["preco_esperado"] == 1177
    cinquenta = _ContaConsultas(db)
    celulas = [(c.contas.sh.id, c.linhas.t8.id, itens)] * 25 + [
        (c.contas.tt.id, c.linhas.t8.id, itens_tt)
    ] * 25
    saida = await pv.acrescimos_da_conferencia(cinquenta, "celular", celulas, admin=True)
    assert len(saida) == 50
    assert {a.anuncios[0]["preco_esperado"] for a in saida} == {1177}
    assert um.consultas == cinquenta.consultas == 8
    # Sem item com anúncio: nenhuma consulta.
    nada = _ContaConsultas(db)
    assert await pv.acrescimos_da_conferencia(
        nada, "celular", [(c.contas.sh.id, c.linhas.t8.id, [])], admin=True
    ) == [None]
    assert nada.consultas == 0


async def test_erro_e_tags_vazias_deixam_a_celula_como_hoje(
    db: AsyncSession, client: AsyncClient, cena, auth_as: Callable, monkeypatch
):
    c = cena
    itens = await _t8_real(db, c)
    celula = [(c.contas.sh.id, c.linhas.t8.id, itens)]
    # Erro no banco: como hoje, com o registro; a sessão segue boa (savepoint).
    sessao = _ContaConsultas(db)
    sessao.falhar = True
    with capture_logs() as logs:
        assert await pv.acrescimos_da_conferencia(sessao, "celular", celula, admin=True) == [None]
    assert [x["event"] for x in logs] == ["preco_variacao_falhou"]
    assert "banco fora do ar" in logs[0]["erro"]
    assert (await db.execute(select(func.count()).select_from(PricingConferencia))).scalar_one()

    # Erro no meio da rota: o GET responde a célula de hoje.
    async def _quebra(_session):
        raise RuntimeError("tags indisponíveis")

    monkeypatch.setattr(pv, "tags_de_envio", _quebra)
    auth_as(c.admin)
    with capture_logs() as logs:
        r = await client.get("/api/pricing/conferencia", params={"department": "celular"})
    assert r.status_code == 200, r.text
    (cel,) = r.json()["celulas"]
    assert "envio_por_variacao" not in cel and "variacoes_sem_vinculo" not in cel
    assert cel["anuncios"] == itens
    assert "preco_variacao_falhou" in [x["event"] for x in logs]
    monkeypatch.undo()

    # Lista "Tag de envio" vazia: como hoje, com o registro.
    tipo = (
        await db.execute(
            select(ProdutoCadastroTipo.id).where(ProdutoCadastroTipo.chave == CHAVE_TAG_ENVIO)
        )
    ).scalar_one()
    await db.execute(delete(ProdutoCadastro).where(ProdutoCadastro.tipo_id == tipo))
    await db.commit()
    with capture_logs() as logs:
        assert await pv.acrescimos_da_conferencia(db, "celular", celula, admin=True) == [None]
    assert [x["event"] for x in logs] == ["preco_variacao_sem_tags"]


async def test_composicao_diferente_no_banco_tira_o_preco_daquele_kit(db: AsyncSession, cena):
    c = cena
    itens = await _t8_real(db, c)
    await db.execute(
        text("UPDATE produto_cadastros SET estrutura = '+a003+a019' WHERE nome = 'KIT 08'")
    )
    # "Kit 8" e "KIT 08" juntos: basta um diferente.
    centro = (await db.execute(select(CentroCusto))).scalar_one()
    tipo = (
        await db.execute(
            select(ProdutoCadastroTipo.id).where(ProdutoCadastroTipo.chave == CHAVE_COMPOSICAO)
        )
    ).scalar_one()
    db.add(
        ProdutoCadastro(
            tipo_id=tipo, nome="Kit 8", centro_custo_id=centro.id, estrutura="+a003+a019+a020"
        )
    )
    await db.commit()
    (acr,) = await pv.acrescimos_da_conferencia(
        db, "celular", [(c.contas.sh.id, c.linhas.t8.id, itens)], admin=True
    )
    assert [(a["preco_esperado"], a["sem_projecao"]) for a in acr.anuncios] == [
        (1177, None),
        (None, pv.MOTIVO_SEM_PROJECAO),
        (None, None),
    ]


# =========================================================== POST …/celula


class _LeitorShopee:
    """O preço lido de cada vínculo: {(anúncio, variação): preço}."""

    def __init__(self, precos: dict[tuple[str, str], str]) -> None:
        self.precos = precos

    async def __call__(self, cliente, vinculos):
        return {
            lk.id: LeituraAnuncio(
                preco=Decimal(self.precos[(lk.external_id, lk.variation_id)]), ativo=True
            )
            for lk in vinculos
        }


async def test_post_da_celula_devolve_a_projecao_sem_gravar(
    db: AsyncSession, client: AsyncClient, make_user, cena, auth_as: Callable, monkeypatch
):
    c = cena
    await _t8_real(db, c)
    monkeypatch.setattr(get_settings(), "env", "production")

    async def _cliente(integ):
        return SimpleNamespace(nome=integ.name)

    leitor = _LeitorShopee(
        {
            ("58270127108", "228816745976"): "1780",
            ("58270127108", "239451860101"): "1780",
            ("58270127117", "300"): "1177",
        }
    )
    monkeypatch.setattr(conferencia, "cliente_da_integracao", _cliente)
    monkeypatch.setattr(conferencia, "carregar_leitores", lambda: {"shopee": leitor})
    corpo = {"pricing_account_id": str(c.contas.sh.id), "pricing_product_id": str(c.linhas.t8.id)}
    auth_as(c.admin)
    r = await client.post("/api/pricing/conferencia/celula", json=corpo)
    assert r.status_code == 200, r.text
    _sem_nada_proibido(r.json()["celula"])
    cel = r.json()["celula"]
    assert (cel["situacao"], cel["envio_por_variacao"], cel["variacoes_sem_vinculo"]) == (
        "conferida",
        False,
        [],
    )
    por_variacao = {
        a["variacao"]: (a["preco"], a["preco_esperado"], a.get("kit")) for a in cel["anuncios"]
    }
    assert por_variacao == {
        "228816745976": (1780.0, 1177, 1),
        "239451860101": (1780.0, None, 8),
        "300": (1177.0, None, None),
    }
    # O gravado é o de sempre (nada das chaves novas).
    (gravada,) = (
        (await db.execute(select(PricingConferencia).execution_options(populate_existing=True)))
        .scalars()
        .all()
    )
    assert all(set(a) == CHAVES_DE_SEMPRE for a in gravada.anuncios)
    # Quem não é administrador: sem o kit.
    vendedor = await make_user(role=UserRole.USER, permissions=PERM_VER)
    auth_as(vendedor)
    r = await client.post("/api/pricing/conferencia/celula", json=corpo)
    assert r.status_code == 200, r.text
    cel = r.json()["celula"]
    assert cel["envio_por_variacao"] is False
    assert sorted(
        (a["variacao"], a["preco_esperado"]) for a in cel["anuncios"] if "kit" not in a
    ) == [("228816745976", 1177), ("239451860101", None), ("300", None)]
    # O vazio de sempre continua vazio (a chave nova não vaza no ConferirCelulaOut).
    await db.execute(
        text("UPDATE pricing_accounts SET commission = NULL WHERE id = :id"),
        {"id": c.contas.sh.id},
    )
    await db.commit()
    r = await client.post("/api/pricing/conferencia/celula", json=corpo)
    assert r.json() == {"celula": None, "erro": None, "tem_vinculo": False}
