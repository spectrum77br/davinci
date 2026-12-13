"""M-157 (29/11/2026): todas as variações de todas as contas em
`listing_variations`, gravadas por um coletor PASSIVO que ouve as leituras
que já existem.

O que estes testes garantem (pedido M-157, itens 1–4 e 6, e as regras de
segurança da leva):
- extração por plataforma (ML com e sem SKU, Shopee com modelo/sem modelo/em
  revisão, TikTok rascunho e falha, Temu por SKU, Magalu sem estoque,
  Carrefour, Amazon com ASIN);
- "sumiu da loja" só numa leitura inteira; voltar tira a marca; leitura com
  erro, cortada no tempo ou incompleta não marca nada; pausado/em revisão/
  banido vêm na leitura e nunca "somem"; válvula do sumiço grande (segura
  uma leitura; a inteira seguinte confirma — nunca trava a conta);
- o coletor não muda o que quem lê recebe, nem vínculo, nem `listings`, nem
  os stats do Vincular — com ou sem coletor, e com o coletor quebrado.

Nenhum marketplace é chamado: leitores falsos ou `_request` falso.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    BackgroundJob,
    BackgroundJobStatus,
    BackgroundJobType,
    Integration,
    IntegrationPlatform,
    Listing,
    Product,
    ProductLink,
    User,
    UserRole,
    UserStatus,
)
from app.security.cipher import encrypt_json
from app.services import anuncios_variacoes as av
from app.services import auto_link as al
from app.services.anuncios_variacoes import (
    coletor_de_leitura,
    linha_do_item,
    linhas_do_corpo_ml,
    linhas_do_produto_tiktok,
)
from app.services.job_details import _as_dict

P = IntegrationPlatform


@pytest_asyncio.fixture
async def user(db: AsyncSession) -> User:
    u = User(
        open_id=f"email:av-{uuid.uuid4().hex[:6]}@davinci-test.com",
        email=f"av-{uuid.uuid4().hex[:6]}@davinci-test.com",
        role=UserRole.USER,
        status=UserStatus.ACTIVE,
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


_CREDS = {
    P.SHOPEE: {"access_token": "x", "shop_id": 1, "expires_at": 9999999999},
    P.ML: {"access_token": "x", "user_id": 1, "expires_at": 9999999999},
    P.AMAZON: {"refresh_token": "r", "lwa_client_id": "c", "lwa_client_secret": "s"},
    P.TIKTOK: {"app_key": "k", "app_secret": "s", "access_token": "t", "shop_cipher": "c"},
    P.MAGALU: {"access_token": "x", "expires_at": 9999999999},
    P.TEMU: {"app_key": "k", "app_secret": "s", "access_token": "t"},
    P.CARREFOUR: {"api_key": "k"},
}


async def _integ(db: AsyncSession, user: User, platform: IntegrationPlatform) -> Integration:
    integ = Integration(
        user_id=user.id,
        platform=platform,
        name=f"{platform.value}-{uuid.uuid4().hex[:4]}",
        credentials=encrypt_json(_CREDS.get(platform, {})),
    )
    db.add(integ)
    await db.commit()
    await db.refresh(integ)
    return integ


async def _job(db: AsyncSession, user: User, trigger: str | None = None) -> BackgroundJob:
    job = BackgroundJob(
        type=BackgroundJobType.AUTO_LINK,
        status=BackgroundJobStatus.PENDING,
        created_by=user.id,
        payload={"trigger": trigger} if trigger else {},
    )
    db.add(job)
    await db.commit()
    await db.refresh(job)
    return job


async def _variacoes(db: AsyncSession, integ_id) -> dict[tuple[str, str], dict]:
    rows = (
        await db.execute(
            text(
                "SELECT external_id, COALESCE(variation_id, '') AS v, sku_loja, titulo,"
                " variacao_nome, estoque_loja, status, status_loja, status_detalhe,"
                " listing_type, asin, asin_pai, variacoes_nao_lidas, sumiu_em, visto_em,"
                " primeira_vez_em, leitura_id"
                " FROM listing_variations WHERE integration_id = :i"
            ),
            {"i": integ_id},
        )
    ).mappings().all()
    return {(r["external_id"], r["v"]): dict(r) for r in rows}


async def _leituras(db: AsyncSession, integ_id) -> list[dict]:
    rows = (
        await db.execute(
            text(
                "SELECT origem, resultado, motivo, lidas, novas, voltaram, sumiram,"
                " terminou_em, job_id FROM listing_leituras WHERE integration_id = :i"
                " ORDER BY iniciou_em"
            ),
            {"i": integ_id},
        )
    ).mappings().all()
    return [dict(r) for r in rows]


def _item(ext: str, var: str | None = None, *, sku: str | None = None, **extra) -> dict:
    return {
        "external_id": ext,
        "variation_id": var,
        "sku": sku if sku is not None else f"sku-{ext}-{var or ''}",
        "title": f"anúncio {ext}",
        "stock": 3,
        "status": "active",
        "raw": {},
        **extra,
    }


class _Leitor:
    """Leitor falso: entrega `itens` e, no fim, diz se leu inteiro. Como o
    ShopeeClient, entrega `revisao` só ao `ao_ler_em_revisao` (o coletor)."""

    def __init__(
        self,
        itens: list[dict],
        *,
        inteira: bool = True,
        erro_no: int | None = None,
        revisao: list[dict] | None = None,
        revisao_falha: bool = False,
        travar_no: int | None = None,
    ) -> None:
        self.itens = itens
        self.inteira = inteira
        self.erro_no = erro_no
        self.revisao = revisao or []
        self.revisao_falha = revisao_falha
        self.travar_no = travar_no
        self.chamadas: list[dict] = []
        self.leitura_inteira = False
        self.revisao_lida = False

    async def list_listings(self, **kw):
        self.chamadas.append(kw)
        self.leitura_inteira = False
        self.revisao_lida = False
        ao_ler = kw.get("ao_ler_em_revisao")
        if ao_ler is not None and not self.revisao_falha:
            for it in self.revisao:
                await ao_ler(it)
            self.revisao_lida = True
        for n, it in enumerate(self.itens):
            if self.erro_no is not None and n == self.erro_no:
                raise RuntimeError("a loja caiu no meio")
            if self.travar_no is not None and n == self.travar_no:
                await asyncio.sleep(30)
            yield it
        self.leitura_inteira = self.inteira


async def _ler(integ: Integration, leitor: Any, *, origem: str = "vincular") -> list[dict]:
    """Uma leitura pelo coletor, como os caminhos de verdade fazem."""
    recebidos: list[dict] = []
    async with coletor_de_leitura(integ.id, integ.platform, origem=origem) as col:
        lendo = col.espelhar(leitor)
        async for norm in lendo.list_listings():
            recebidos.append(norm)
        col.terminar(completa=av.leitura_inteira(lendo))
    return recebidos


# ------------------------------------------------------------------ extração


def test_ml_corpo_guarda_variacao_sem_sku_e_item_todo_sem_sku():
    from app.services.marketplaces.ml import _iter_ml_variants

    body = {
        "id": "MLB1",
        "title": "Mala",
        "status": "paused",
        "sub_status": ["out_of_stock"],
        "listing_type_id": "gold_pro",
        "variations": [
            {
                "id": 11,
                "attributes": [{"id": "SELLER_SKU", "value_name": "dg088.ci"}],
                "available_quantity": 5,
                "attribute_combinations": [{"value_name": "Azul"}, {"value_name": "P"}],
            },
            {"id": 12, "attributes": [], "available_quantity": 2},
        ],
    }
    linhas = {(x["external_id"], x["variation_id"]): x for x in linhas_do_corpo_ml(body)}
    assert set(linhas) == {("MLB1", "11"), ("MLB1", "12")}
    assert linhas[("MLB1", "11")]["sku_loja"] == "dg088.ci"
    assert linhas[("MLB1", "11")]["variacao_nome"] == "Azul / P"
    assert linhas[("MLB1", "12")]["sku_loja"] is None
    assert linhas[("MLB1", "12")]["estoque_loja"] == 2
    assert linhas[("MLB1", "11")]["status"] == "paused"
    assert linhas[("MLB1", "11")]["status_detalhe"] == "out_of_stock"
    # O leitor de hoje continua pulando a sem SKU (o que ele entrega não muda).
    assert [v["variation_id"] for v in _iter_ml_variants(body)] == ["11"]

    todo_sem = {
        "id": "MLB2",
        "title": "Sem SKU",
        "status": "active",
        "variations": [{"id": 21, "attributes": []}, {"id": 22, "attributes": []}],
    }
    assert [x["variation_id"] for x in linhas_do_corpo_ml(todo_sem)] == ["21", "22"]
    assert list(_iter_ml_variants(todo_sem)) == []

    sem_variacao = {
        "id": "MLB3",
        "title": "Simples",
        "status": "under_review",
        "seller_custom_field": "a001.ci",
        "available_quantity": 7,
    }
    [linha] = linhas_do_corpo_ml(sem_variacao)
    assert linha["variation_id"] is None  # vazia, como no product_links
    assert linha["sku_loja"] == "a001.ci" and linha["estoque_loja"] == 7
    assert linha["status"] == "under_review"


def test_shopee_modelo_sem_modelo_e_em_revisao():
    from app.services.marketplaces.shopee import _normalize_shopee_item, _normalize_shopee_model

    it = {"item_id": 22499563693, "item_name": "Celular", "item_status": "NORMAL"}
    model = {"model_id": 219623382064, "model_sku": "dg088.ci", "model_name": "Preto"}
    linha = linha_do_item(P.SHOPEE, _normalize_shopee_model(it, model, "NORMAL"))
    assert (linha["external_id"], linha["variation_id"]) == ("22499563693", "219623382064")
    assert linha["sku_loja"] == "dg088.ci"
    assert linha["titulo"] == "Celular" and linha["variacao_nome"] == "Preto"
    assert linha["status"] == "active" and linha["status_loja"] == "NORMAL"

    simples = {"item_id": 7, "item_name": "Capa", "item_status": "UNLIST", "item_sku": "c1"}
    linha = linha_do_item(P.SHOPEE, _normalize_shopee_item(simples, "UNLIST"))
    assert linha["variation_id"] == "0"  # P-103: "0" na Shopee sem modelo
    assert linha["status"] == "paused" and linha["status_loja"] == "UNLIST"

    revisao = {"item_id": 8, "item_name": "Fone", "item_status": "REVIEWING", "item_sku": "f1"}
    linha = linha_do_item(P.SHOPEE, _normalize_shopee_item(revisao, "REVIEWING"))
    assert linha["status"] == "under_review" and linha["status_loja"] == "REVIEWING"

    sem = av.linha_sem_modelos_shopee({"item_id": 9, "item_name": "X", "item_status": "NORMAL"})
    assert sem["variation_id"] is None and sem["variacoes_nao_lidas"] is True


def test_tiktok_rascunho_e_falha_ficam_com_o_status():
    linhas = linhas_do_produto_tiktok(
        {
            "product_id": "P1",
            "title": "Relógio",
            "status": "DRAFT",
            "skus": [{"id": "S1", "seller_sku": "r1", "stock": 0}, {"id": "S2", "seller_sku": ""}],
        }
    ) + linhas_do_produto_tiktok(
        {"product_id": "P2", "title": "Falhou", "status": "FAILED", "skus": [{"id": "S3"}]}
    )
    assert [(x["external_id"], x["variation_id"], x["status_loja"]) for x in linhas] == [
        ("P1", "S1", "DRAFT"),
        ("P1", "S2", "DRAFT"),
        ("P2", "S3", "FAILED"),
    ]
    assert linhas[1]["sku_loja"] is None


def test_temu_magalu_carrefour_amazon():
    from app.services.marketplaces.amazon import _parse_amazon_listings_tsv
    from app.services.marketplaces.carrefour import _normalize_offer
    from app.services.marketplaces.magalu import _normalize_magalu_sku
    from app.services.marketplaces.temu import _sku_normalizado

    temu = _sku_normalizado(
        {
            "goodsId": 601,
            "skuId": 9001,
            "goodsName": "Mala",
            "specName": "Azul",
            "outSkuSn": "m1.ci",
            "stock": 4,
            "skuStatus": "InActive",
        },
        "INACTIVE",
    )
    linha = linha_do_item(P.TEMU, temu)
    assert (linha["external_id"], linha["variation_id"], linha["sku_loja"]) == (
        "601", "9001", "m1.ci",
    )
    assert linha["titulo"] == "Mala" and linha["variacao_nome"] == "Azul"
    assert linha["status_loja"] == "InActive" and linha["estoque_loja"] == 4

    # Magalu VR (pedido): o anúncio dg088-ci-a001-ci, SKU na loja dg088.ci.a001.ci,
    # BLOCKED; o portfólio não traz estoque (NULL, não 0).
    magalu = _normalize_magalu_sku(
        {"sku": "dg088-ci-a001-ci", "title": "Kit", "status": "BLOCKED"}
    )
    linha = linha_do_item(P.MAGALU, {**magalu, "stock": 5})
    assert linha["external_id"] == "dg088-ci-a001-ci" and linha["variation_id"] is None
    assert linha["sku_loja"] == "dg088.ci.a001.ci"
    assert linha["estoque_loja"] is None and linha["status_loja"] == "BLOCKED"

    oferta = _normalize_offer(
        {"offer_id": 55, "shop_sku": "a1.ci", "product_title": "Fone", "quantity": 2,
         "active": False}
    )
    linha = linha_do_item(P.CARREFOUR, oferta)
    assert (linha["external_id"], linha["variation_id"], linha["status_loja"]) == (
        "55", None, "inactive",
    )

    tsv = (
        "seller-sku\titem-name\tasin1\tquantity\tstatus\tprice\n"
        "a015\tFone\tB0FW5VDY42\t1641\tActive\t99.9\n"
        "a016\tCapa\tB0FW5VDY43\t0\tIncomplete\t9.9\n"
    )
    rows = _parse_amazon_listings_tsv(tsv)
    # O que o Vincular lê não muda (só ganhou as chaves que o coletor usa).
    assert rows[0]["external_id"] == "a015" and rows[0]["variation_id"] == "B0FW5VDY42"
    assert rows[1]["status"] == "inactive"
    linha = linha_do_item(P.AMAZON, rows[1])
    assert linha["asin"] == "B0FW5VDY43" and linha["status_loja"] == "Incomplete"
    assert linha["asin_pai"] is None and linha["sku_loja"] == "a016"


def test_flex_nao_le_a_tabela_nova():
    """P-119: variação sem vínculo deixa o anúncio inelegível ao Flex — o robô
    do Flex não pode passar a ler `listing_variations`."""
    import inspect

    from app.services import flex_motor

    fonte = inspect.getsource(flex_motor)
    assert "listing_variations" not in fonte and "ListingVariation" not in fonte


# ------------------------------------------------------------ gravação / sumiu


@pytest.mark.asyncio
async def test_le_grava_e_quem_le_recebe_igual(db: AsyncSession, user: User):
    integ = await _integ(db, user, P.SHOPEE)
    itens = [_item("100", "1"), _item("100", "2"), _item("200", "0")]
    leitor = _Leitor(itens, revisao=[_item("300", "0", status="inactive",
                                           raw={"item_status": "REVIEWING"})])
    recebidos = await _ler(integ, leitor, origem="atualizar")
    # Quem lê recebe exatamente o que o leitor entregou (a passada "em
    # revisão" é só do coletor).
    assert recebidos == itens
    # UMA chamada ao leitor; a passada "em revisão" vai na mesma, só ao coletor.
    assert [sorted(c) for c in leitor.chamadas] == [["ao_ler_em_revisao"]]

    lv = await _variacoes(db, integ.id)
    assert set(lv) == {("100", "1"), ("100", "2"), ("200", "0"), ("300", "0")}
    assert lv[("300", "0")]["status"] == "under_review"
    assert all(r["sumiu_em"] is None for r in lv.values())
    [leitura] = await _leituras(db, integ.id)
    assert leitura["origem"] == "atualizar" and leitura["resultado"] == "lida_inteira"
    assert leitura["lidas"] == 4 and leitura["novas"] == 4 and leitura["sumiram"] == 0
    assert leitura["terminou_em"] is not None


@pytest.mark.asyncio
async def test_sumiu_na_leitura_inteira_e_voltou(db: AsyncSession, user: User):
    integ = await _integ(db, user, P.SHOPEE)
    todos = [_item("100", "1"), _item("100", "2"), _item("200", "0")]
    await _ler(integ, _Leitor(todos))
    await _ler(integ, _Leitor(todos[:2]))
    lv = await _variacoes(db, integ.id)
    assert lv[("200", "0")]["sumiu_em"] is not None  # nada é apagado: fica com a data
    assert lv[("100", "1")]["sumiu_em"] is None
    assert (await _leituras(db, integ.id))[-1]["sumiram"] == 1

    await _ler(integ, _Leitor(todos))
    lv = await _variacoes(db, integ.id)
    assert lv[("200", "0")]["sumiu_em"] is None  # voltou: a marca sai
    ultima = (await _leituras(db, integ.id))[-1]
    assert ultima["voltaram"] == 1 and ultima["novas"] == 0 and ultima["sumiram"] == 0


@pytest.mark.asyncio
async def test_pausado_em_revisao_e_banido_nunca_somem(db: AsyncSession, user: User):
    """Pausado (UNLIST), banido e em revisão vêm na leitura com o status."""
    integ = await _integ(db, user, P.SHOPEE)
    itens = [
        _item("1", "0", status="active", raw={"item_status": "NORMAL"}),
        _item("2", "0", status="paused", raw={"item_status": "UNLIST"}),
        _item("3", "0", status="under_review", raw={"item_status": "BANNED"}),
    ]
    revisao = [_item("4", "0", status="inactive", raw={"item_status": "REVIEWING"})]
    for _ in range(2):
        await _ler(integ, _Leitor(itens, revisao=revisao))
    lv = await _variacoes(db, integ.id)
    assert {k: (r["status_loja"], r["sumiu_em"]) for k, r in lv.items()} == {
        ("1", "0"): ("NORMAL", None),
        ("2", "0"): ("UNLIST", None),
        ("3", "0"): ("BANNED", None),
        ("4", "0"): ("REVIEWING", None),
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("como", ["incompleta", "erro", "tempo", "revisao_falhou", "status"])
async def test_leitura_que_nao_foi_inteira_nao_marca_sumiu(
    db: AsyncSession, user: User, como: str
):
    integ = await _integ(db, user, P.SHOPEE)
    todos = [_item(str(n), "0") for n in range(5)]
    await _ler(integ, _Leitor(todos))

    if como == "incompleta":
        await _ler(integ, _Leitor(todos[:2], inteira=False))
    elif como == "erro":
        with pytest.raises(RuntimeError, match="a loja caiu no meio"):
            await _ler(integ, _Leitor(todos, erro_no=2))
    elif como == "tempo":
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(_ler(integ, _Leitor(todos, travar_no=2)), timeout=0.5)
    elif como == "revisao_falhou":
        await _ler(integ, _Leitor(todos[:2], revisao_falha=True))
    else:  # quem lê escolheu os status: não leu a conta inteira
        async with coletor_de_leitura(integ.id, integ.platform, origem="vincular") as col:
            lendo = col.espelhar(_Leitor(todos[:2]))
            async for _ in lendo.list_listings(item_status=("NORMAL",)):
                pass
            col.terminar(completa=av.leitura_inteira(lendo))

    lv = await _variacoes(db, integ.id)
    assert all(r["sumiu_em"] is None for r in lv.values()), como
    ultima = (await _leituras(db, integ.id))[-1]
    esperado = {"erro": "erro"}.get(como, "incompleta")
    assert ultima["resultado"] == esperado, (como, ultima)
    assert ultima["sumiram"] == 0
    if como == "tempo":
        assert ultima["motivo"] == "cortada no limite de tempo"


async def _faltou(db: AsyncSession, integ_id) -> dict[tuple[str, str], Any]:
    rows = (
        await db.execute(
            text(
                "SELECT external_id, COALESCE(variation_id, '') AS v, faltou_em"
                " FROM listing_variations WHERE integration_id = :i"
            ),
            {"i": integ_id},
        )
    ).all()
    return {(r[0], r[1]): r[2] for r in rows}


@pytest.mark.asyncio
async def test_valvula_segura_uma_leitura_e_a_seguinte_confirma(db: AsyncSession, user: User):
    """Revisão da M-157 (item 3): conta Shopee com 100 variações, o vendedor
    apaga 60 (60 > max(50, 30)). A válvula segura SÓ a leitura em que o sumiço
    apareceu; a leitura inteira seguinte marca "sumiu da loja", com a data em
    que faltaram pela 1ª vez, e a conta volta a fechar "lida_inteira"."""
    integ = await _integ(db, user, P.SHOPEE)
    todos = [_item(str(n), "0") for n in range(100)]
    ficaram = todos[:40]
    await _ler(integ, _Leitor(todos))

    await _ler(integ, _Leitor(ficaram))
    lv = await _variacoes(db, integ.id)
    assert all(r["sumiu_em"] is None for r in lv.values())  # nada marcado nesta leitura
    faltou = await _faltou(db, integ.id)
    apagados = {(str(n), "0") for n in range(40, 100)}
    assert {k for k, v in faltou.items() if v is not None} == apagados
    ultima = (await _leituras(db, integ.id))[-1]
    assert ultima["resultado"] == "incompleta" and ultima["sumiram"] == 0
    assert ultima["motivo"].startswith("sumiço grande demais")
    assert "60 de 100" in ultima["motivo"] and "próxima leitura inteira" in ultima["motivo"]

    # A leitura inteira seguinte confirma: os 60 ficam "sumiu da loja".
    await _ler(integ, _Leitor(ficaram))
    lv = await _variacoes(db, integ.id)
    assert {k for k, r in lv.items() if r["sumiu_em"] is not None} == apagados
    assert all(lv[k]["sumiu_em"] == faltou[k] for k in apagados)  # a data em que faltaram
    assert all(v is None for v in (await _faltou(db, integ.id)).values())
    ultima = (await _leituras(db, integ.id))[-1]
    assert (ultima["resultado"], ultima["motivo"], ultima["sumiram"]) == ("lida_inteira", None, 60)

    # E dali em diante a conta fecha inteira, sem marcar de novo.
    await _ler(integ, _Leitor(ficaram))
    ultima = (await _leituras(db, integ.id))[-1]
    assert (ultima["resultado"], ultima["sumiram"]) == ("lida_inteira", 0)
    # Se voltarem, a marca sai (como qualquer sumiço).
    await _ler(integ, _Leitor(todos))
    assert all(r["sumiu_em"] is None for r in (await _variacoes(db, integ.id)).values())


@pytest.mark.asyncio
async def test_valvula_o_que_aparece_no_meio_nao_e_confirmado(db: AsyncSession, user: User):
    """A linha que faltou e apareceu em qualquer leitura depois (mesmo uma
    cortada) perde o `faltou_em`: só confirma o que faltou em DUAS leituras
    inteiras seguidas sem aparecer entre elas."""
    integ = await _integ(db, user, P.SHOPEE)
    todos = [_item(str(n), "0") for n in range(100)]
    await _ler(integ, _Leitor(todos))
    await _ler(integ, _Leitor(todos[:40]))  # segura 60
    # Uma leitura cortada (não inteira) que trouxe 59 de volta e o anúncio 99
    # sem os modelos (a Shopee não deu a lista): o anúncio veio, vale como visto.
    leitor = _Leitor(todos[40:99], inteira=False)
    leitor.itens_sem_modelos = [{"item_id": 99, "item_name": "x", "item_status": "NORMAL"}]
    await _ler(integ, leitor)
    assert all(v is None for v in (await _faltou(db, integ.id)).values())
    # A próxima inteira sem eles é um sumiço grande NOVO: segura de novo.
    await _ler(integ, _Leitor(todos[:40]))
    assert all(r["sumiu_em"] is None for r in (await _variacoes(db, integ.id)).values())
    ultima = (await _leituras(db, integ.id))[-1]
    assert ultima["resultado"] == "incompleta" and ultima["sumiram"] == 0


@pytest.mark.asyncio
async def test_valvula_leitura_vazia_e_sumico_pequeno(db: AsyncSession, user: User):
    integ = await _integ(db, user, P.SHOPEE)
    todos = [_item(str(n), "0") for n in range(60)]
    await _ler(integ, _Leitor(todos))
    # Sumiço pequeno marca na hora.
    await _ler(integ, _Leitor(todos[:58]))
    lv = await _variacoes(db, integ.id)
    assert sorted(k for k, r in lv.items() if r["sumiu_em"] is not None) == [
        ("58", "0"), ("59", "0"),
    ]
    assert (await _leituras(db, integ.id))[-1]["resultado"] == "lida_inteira"
    # Leitura "inteira" que não trouxe nada (relatório vazio): não marca nesta.
    await _ler(integ, _Leitor([]))
    lv = await _variacoes(db, integ.id)
    assert sorted(k for k, r in lv.items() if r["sumiu_em"] is not None) == [
        ("58", "0"), ("59", "0"),
    ]
    ultima = (await _leituras(db, integ.id))[-1]
    assert ultima["resultado"] == "incompleta" and "nenhum anúncio" in ultima["motivo"]
    # Vazia de novo (a loja apagou tudo): a segunda confirma.
    await _ler(integ, _Leitor([]))
    assert all(r["sumiu_em"] is not None for r in (await _variacoes(db, integ.id)).values())
    ultima = (await _leituras(db, integ.id))[-1]
    assert (ultima["resultado"], ultima["sumiram"]) == ("lida_inteira", 58)


@pytest.mark.asyncio
async def test_ml_grava_mas_nao_marca_sumiu_ate_a_conferencia(db: AsyncSession, user: User):
    """O ML fica fora de PLATAFORMAS_MARCA_SUMIU até conferir os 960 vínculos
    com envio pulado (plano §4.4)."""
    assert P.ML in av.PLATAFORMAS_COLETA and P.ML not in av.PLATAFORMAS_MARCA_SUMIU
    integ = await _integ(db, user, P.ML)
    todos = [_item("MLB1"), _item("MLB2")]
    await _ler(integ, _Leitor(todos))
    await _ler(integ, _Leitor(todos[:1]))
    lv = await _variacoes(db, integ.id)
    assert set(lv) == {("MLB1", ""), ("MLB2", "")}
    assert all(r["sumiu_em"] is None for r in lv.values())


@pytest.mark.asyncio
async def test_plataforma_fora_da_etapa_nao_grava_nem_embrulha(db: AsyncSession, user: User):
    """Item 6 (por etapas): fora de PLATAFORMAS_COLETA o coletor não grava
    variação e o cliente sai do `espelhar` como entrou. M-815 (13/12/2026): a
    leitura dela ganha só a linha da `listing_leituras` (a hora e o resultado),
    com os números em 0."""
    assert P.TIKTOK not in av.PLATAFORMAS_COLETA
    integ = await _integ(db, user, P.TIKTOK)
    leitor = _Leitor([_item("P1", "S1")])
    async with coletor_de_leitura(integ.id, integ.platform, origem="vincular") as col:
        assert col.espelhar(leitor) is leitor
        col.terminar(completa=True)
    assert col.resumo()["leitura_id"] is None
    assert await _variacoes(db, integ.id) == {}
    leituras = await _leituras(db, integ.id)
    assert len(leituras) == 1
    assert leituras[0]["origem"] == "vincular"
    assert leituras[0]["resultado"] == "lida_inteira"
    assert leituras[0]["lidas"] == 0


@pytest.mark.asyncio
async def test_shopee_modelos_que_nao_vieram(db: AsyncSession, user: User, monkeypatch):
    """Leitor de verdade (ShopeeClient) com o `_request` falso: o
    `get_model_list` falhou num anúncio — quem lê recebe o mesmo de hoje (nada
    daquele anúncio), o coletor guarda a linha do anúncio com "variações não
    lidas", a leitura fica incompleta e os modelos antigos não "somem"."""
    from app.services.marketplaces import shopee as shopee_mod

    integ = await _integ(db, user, P.SHOPEE)
    falhar = {"modelos": False}

    detalhe = {
        10: {"item_id": 10, "item_name": "Mala", "item_status": "NORMAL",
             "has_model": True, "item_sku": "m"},
        20: {"item_id": 20, "item_name": "Capa", "item_status": "NORMAL",
             "has_model": False, "item_sku": "c", "stock_info_v2": {}},
        30: {"item_id": 30, "item_name": "Fone", "item_status": "REVIEWING",
             "has_model": False, "item_sku": "f"},
    }
    por_status = {"NORMAL": [10, 20], "REVIEWING": [30]}

    async def _req(self, method, path, *, params=None, json=None):
        if path.endswith("get_item_list"):
            itens = [{"item_id": i} for i in por_status.get(params["item_status"], [])]
            return httpx.Response(
                200, json={"error": "", "response": {"item": itens, "has_next_page": False}}
            )
        if path.endswith("get_item_base_info"):
            ids = [int(x) for x in params["item_id_list"].split(",")]
            return httpx.Response(200, json={"error": "", "response": {
                "item_list": [detalhe[i] for i in ids]
            }})
        if path.endswith("get_model_list"):
            if falhar["modelos"]:
                return httpx.Response(500, text="erro")
            return httpx.Response(200, json={"error": "", "response": {"model": [
                {"model_id": 101, "model_sku": "m.az", "model_name": "Azul"},
                {"model_id": 102, "model_sku": "m.vd", "model_name": "Verde"},
            ]}})
        raise AssertionError(path)

    real_sleep = asyncio.sleep

    async def _sem_espera(_s, *a, **k):
        await real_sleep(0)

    monkeypatch.setattr(shopee_mod.ShopeeClient, "_request", _req)
    monkeypatch.setattr(asyncio, "sleep", _sem_espera)

    cli = shopee_mod.ShopeeClient(_CREDS[P.SHOPEE])
    recebidos = await _ler(integ, cli)
    # Quem lê recebe o de hoje (NORMAL/UNLIST/BANNED); o "em revisão" (30) só
    # o coletor recebe.
    assert {(r["external_id"], r["variation_id"]) for r in recebidos} == {
        ("10", "101"), ("10", "102"), ("20", "0"),
    }
    assert cli.revisao_lida is True and cli.leitura_inteira is True
    lv = await _variacoes(db, integ.id)
    assert lv[("30", "0")]["status"] == "under_review"
    assert lv[("30", "0")]["status_loja"] == "REVIEWING"
    assert (await _leituras(db, integ.id))[-1]["resultado"] == "lida_inteira"

    # Sem o coletor, o leitor não faz a passada "em revisão" (como hoje).
    pedidos: list[str] = []
    orig = _req

    async def _conta(self, method, path, *, params=None, json=None):
        pedidos.append((params or {}).get("item_status", ""))
        return await orig(self, method, path, params=params, json=json)

    monkeypatch.setattr(shopee_mod.ShopeeClient, "_request", _conta)
    hoje = [x async for x in shopee_mod.ShopeeClient(_CREDS[P.SHOPEE]).list_listings()]
    assert {(r["external_id"], r["variation_id"]) for r in hoje} == {
        ("10", "101"), ("10", "102"), ("20", "0"),
    }
    assert "REVIEWING" not in pedidos
    monkeypatch.setattr(shopee_mod.ShopeeClient, "_request", _req)

    falhar["modelos"] = True
    cli = shopee_mod.ShopeeClient(_CREDS[P.SHOPEE])
    recebidos = await _ler(integ, cli)
    # O que o leitor entrega a quem lê é o de hoje: o anúncio sem modelos não sai.
    assert {(r["external_id"], r["variation_id"]) for r in recebidos} == {("20", "0")}
    assert cli.leitura_inteira is False and [i["item_id"] for i in cli.itens_sem_modelos] == [10]
    lv = await _variacoes(db, integ.id)
    assert lv[("10", "")]["variacoes_nao_lidas"] is True
    assert lv[("10", "101")]["sumiu_em"] is None and lv[("10", "102")]["sumiu_em"] is None
    assert (await _leituras(db, integ.id))[-1]["resultado"] == "incompleta"

    # Os modelos voltam a vir: a linha "variações não lidas" sai.
    falhar["modelos"] = False
    await _ler(integ, shopee_mod.ShopeeClient(_CREDS[P.SHOPEE]))
    lv = await _variacoes(db, integ.id)
    assert ("10", "") not in lv
    assert set(lv) == {("10", "101"), ("10", "102"), ("20", "0"), ("30", "0")}


@pytest.mark.asyncio
async def test_ml_leitor_de_verdade_guarda_a_sem_sku(db: AsyncSession, user: User, monkeypatch):
    from app.services.marketplaces import ml as ml_mod

    integ = await _integ(db, user, P.ML)
    corpo = {
        "id": "MLB9",
        "title": "Mala",
        "status": "active",
        "variations": [
            {"id": 1, "attributes": [{"id": "SELLER_SKU", "value_name": "a.ci"}]},
            {"id": 2, "attributes": []},
        ],
    }

    async def _req(self, method, path, *, params=None, json=None):
        if path.endswith("/items/search"):
            ids = [] if params.get("scroll_id") else ["MLB9"]
            return httpx.Response(200, json={"results": ids, "scroll_id": "s1"})
        if path == "/items":
            return httpx.Response(200, json=[{"code": 200, "body": corpo}])
        raise AssertionError(path)

    real_sleep = asyncio.sleep

    async def _sem_espera(_s, *a, **k):
        await real_sleep(0)

    monkeypatch.setattr(ml_mod.MercadoLivreClient, "_request", _req)
    monkeypatch.setattr(asyncio, "sleep", _sem_espera)
    cli = ml_mod.MercadoLivreClient(_CREDS[P.ML])
    recebidos = await _ler(integ, cli)
    assert [(r["external_id"], r["variation_id"]) for r in recebidos] == [("MLB9", "1")]
    lv = await _variacoes(db, integ.id)
    assert set(lv) == {("MLB9", "1"), ("MLB9", "2")}
    assert lv[("MLB9", "2")]["sku_loja"] is None
    assert (await _leituras(db, integ.id))[-1]["resultado"] == "lida_inteira"


@pytest.mark.asyncio
async def test_coletor_quebrado_nao_muda_a_leitura(db: AsyncSession, user: User, monkeypatch):
    """Erro ao gravar a tabela nova: quem lê recebe tudo igual, a leitura
    fecha como erro e nada é marcado."""
    integ = await _integ(db, user, P.SHOPEE)
    todos = [_item(str(n), "0") for n in range(3)]
    await _ler(integ, _Leitor(todos))

    # O INSERT da tabela nova falha de verdade (coluna que não existe).
    monkeypatch.setattr(av, "_COLUNAS", (*av._COLUNAS, ("coluna_que_nao_existe", "text")))
    recebidos = await _ler(integ, _Leitor(todos[:1]))
    assert recebidos == todos[:1]
    monkeypatch.undo()
    ultima = (await _leituras(db, integ.id))[-1]
    assert ultima["resultado"] == "erro" and "erro ao gravar" in ultima["motivo"]
    assert all(r["sumiu_em"] is None for r in (await _variacoes(db, integ.id)).values())


@pytest.mark.asyncio
async def test_leitura_orfa_fecha_como_erro(db: AsyncSession, user: User):
    integ = await _integ(db, user, P.SHOPEE)
    await db.execute(
        text(
            "INSERT INTO listing_leituras (integration_id, platform, origem, iniciou_em)"
            " VALUES (:i, 'shopee', 'vincular', now() - interval '4 hours')"
        ),
        {"i": integ.id},
    )
    await db.commit()
    await _ler(integ, _Leitor([_item("1", "0")]))
    leituras = await _leituras(db, integ.id)
    assert leituras[0]["resultado"] == "erro" and leituras[0]["motivo"].startswith("interrompida")
    assert leituras[1]["resultado"] == "lida_inteira"


# --------------------------------------------- caminhos de leitura de verdade


@pytest.mark.asyncio
async def test_importar_anuncios_conta_grava_igual_com_e_sem_coletor(
    db: AsyncSession, user: User, monkeypatch
):
    """A `listings` e o resumo de `importar_anuncios_conta` são os mesmos com
    e sem o coletor; o vínculo não muda."""
    from app.services.listings_import import importar_anuncios_conta
    from app.services.marketplaces import shopee as shopee_mod

    db.add(Product(user_id=user.id, sku="sku-1", name="W", stock=0, min_stock=0))
    await db.commit()

    async def _lista(self, **kw):
        for ext, var in (("1001", "1"), ("1001", "2"), ("1002", "0")):
            yield {"external_id": ext, "variation_id": var, "sku": "sku-1",
                   "title": ext, "status": "active", "raw": {}}
        self.leitura_inteira = self.revisao_lida = True

    monkeypatch.setattr(shopee_mod.ShopeeClient, "list_listings", _lista)

    async def _foto(integ_id):
        rows = (
            await db.execute(select(Listing).where(Listing.integration_id == integ_id))
        ).scalars().all()
        return sorted(
            (r.external_id, r.sku, r.title, r.stock, r.status, r.product_id) for r in rows
        )

    com = await _integ(db, user, P.SHOPEE)
    leitura: dict = {}
    r_com = await importar_anuncios_conta(db, com, origem="shopee_1h30", leitura=leitura)
    monkeypatch.setattr(av, "PLATAFORMAS_COLETA", frozenset())
    sem = await _integ(db, user, P.SHOPEE)
    r_sem = await importar_anuncios_conta(db, sem)

    assert r_com == r_sem == {"created": 2, "updated": 0, "skipped": 0}
    assert await _foto(com.id) == await _foto(sem.id)
    assert set(await _variacoes(db, com.id)) == {("1001", "1"), ("1001", "2"), ("1002", "0")}
    assert await _variacoes(db, sem.id) == {}
    assert leitura["resultado"] == "lida_inteira" and leitura["lidas"] == 3
    [l1] = await _leituras(db, com.id)
    assert l1["origem"] == "shopee_1h30"
    assert (await db.execute(select(ProductLink))).scalars().all() == []


@pytest.mark.asyncio
async def test_vincular_mesmos_vinculos_e_stats_com_e_sem_coletor(
    db: AsyncSession, user: User, monkeypatch
):
    """O adaptador do Vincular cria/move os mesmos vínculos e devolve os
    mesmos stats com e sem o coletor (e os detalhes do job não ganham chave)."""
    from app.services.marketplaces import shopee as shopee_mod

    a = Product(user_id=user.id, sku="a.ci", name="A", stock=0, min_stock=0)
    b = Product(user_id=user.id, sku="b.ci", name="B", stock=0, min_stock=0)
    db.add_all([a, b])
    await db.commit()

    async def _lista(self, **kw):
        yield {"external_id": "10", "variation_id": "1", "sku": "a.ci", "title": "t",
               "stock": 4, "status": "active", "raw": {}}
        yield {"external_id": "10", "variation_id": "2", "sku": "b.ci", "title": "t",
               "stock": 2, "status": "active", "raw": {}}
        yield {"external_id": "20", "variation_id": "0", "sku": "zz", "title": "t",
               "stock": 1, "status": "paused", "raw": {}}
        self.leitura_inteira = self.revisao_lida = True

    monkeypatch.setattr(shopee_mod.ShopeeClient, "list_listings", _lista)

    async def _rodar(integ):
        # Um vínculo existente no produto errado: o Vincular move (repoint).
        db.add(ProductLink(
            user_id=user.id, product_id=a.id, integration_id=integ.id,
            platform=P.SHOPEE, external_id="10", variation_id="2", external_sku="a.ci",
            stock=9,
        ))
        await db.commit()
        job = await _job(db, user, trigger="varredura_diaria")
        await al.run_auto_link(db, job_id=job.id, integration_ids=[integ.id])
        await db.refresh(job)
        links = (
            await db.execute(select(ProductLink).where(ProductLink.integration_id == integ.id))
        ).scalars().all()
        detalhes = [
            _as_dict(x)
            for x in (
                await db.execute(
                    text("SELECT entry FROM background_job_details WHERE job_id = :j"),
                    {"j": job.id},
                )
            ).scalars().all()
        ]
        return job, sorted(
            (x.external_id, x.variation_id, x.product_id, x.stock) for x in links
        ), detalhes

    com = await _integ(db, user, P.SHOPEE)
    job_com, links_com, det_com = await _rodar(com)
    monkeypatch.setattr(av, "PLATAFORMAS_COLETA", frozenset())
    sem = await _integ(db, user, P.SHOPEE)
    job_sem, links_sem, det_sem = await _rodar(sem)

    assert job_com.status == job_sem.status == BackgroundJobStatus.SUCCEEDED

    def _sem_conta(resultado: dict) -> dict:
        # As amostras levam o nome da conta (cada teste tem a sua).
        return {
            **resultado,
            "mudancas": [{**m, "conta": None} for m in resultado.get("mudancas") or []],
        }

    assert _sem_conta(job_com.result) == _sem_conta(job_sem.result)
    assert job_com.result["created"] == 1 and job_com.result["repointed"] == 1
    assert links_com == links_sem
    assert det_com and all(al.CHAVE_LEITURA not in d for d in det_com)
    # Os detalhes da conta têm as mesmas chaves com e sem coletor.
    assert [sorted(d) for d in det_com] == [sorted(d) for d in det_sem]
    assert set(await _variacoes(db, com.id)) == {("10", "1"), ("10", "2"), ("20", "0")}
    [leitura] = await _leituras(db, com.id)
    assert leitura["origem"] == "varredura_10h" and leitura["resultado"] == "lida_inteira"
    assert leitura["job_id"] == job_com.id


@pytest.mark.asyncio
async def test_vincular_conta_que_falha_cada_tentativa_e_uma_leitura(
    db: AsyncSession, user: User, monkeypatch
):
    from app.services.marketplaces import shopee as shopee_mod

    monkeypatch.setattr(al, "AUTOLINK_BACKOFF_SECONDS", [0.0, 0.0])

    async def _quebra(self, **kw):
        raise RuntimeError("shopee_list_failed status=500")
        yield  # pragma: no cover

    monkeypatch.setattr(shopee_mod.ShopeeClient, "list_listings", _quebra)
    integ = await _integ(db, user, P.SHOPEE)
    job = await _job(db, user)
    por_conta: dict = {}
    await al.vincular_contas(job.id, [integ.id], al.novo_resumo_vincular(), por_conta=por_conta)
    leituras = await _leituras(db, integ.id)
    assert len(leituras) == al.AUTOLINK_MAX_TRIES
    assert {x["resultado"] for x in leituras} == {"erro"}
    assert por_conta[integ.id]["result"] == "pending"
    assert por_conta[integ.id]["leitura"]["resultado"] == "erro"


@pytest.mark.asyncio
async def test_amazon_relatorio_com_asin(db: AsyncSession, user: User, monkeypatch):
    """Amazon (item 2): o relatório que o Vincular já lê — ASIN e seller-SKU."""
    from app.services.marketplaces import amazon as amazon_mod

    async def _relatorio(self, **kw):
        self.leitura_inteira = False
        for row in amazon_mod._parse_amazon_listings_tsv(
            "seller-sku\titem-name\tasin1\tquantity\tstatus\n"
            "a015\tFone\tB0FW5VDY42\t1641\tActive\n"
            "a016\tCapa\tB0FW5VDY43\t0\tInactive\n"
        ):
            yield row
        self.leitura_inteira = True

    monkeypatch.setattr(amazon_mod.AmazonClient, "list_listings", _relatorio)
    db.add(Product(user_id=user.id, sku="a015", name="Fone", stock=0, min_stock=0))
    await db.commit()
    integ = await _integ(db, user, P.AMAZON)
    job = await _job(db, user)
    await al.run_auto_link(db, job_id=job.id, integration_ids=[integ.id])
    lv = await _variacoes(db, integ.id)
    assert set(lv) == {("a015", "B0FW5VDY42"), ("a016", "B0FW5VDY43")}
    assert lv[("a016", "B0FW5VDY43")]["asin"] == "B0FW5VDY43"
    assert lv[("a016", "B0FW5VDY43")]["status_loja"] == "Inactive"
    assert lv[("a015", "B0FW5VDY42")]["estoque_loja"] == 1641
    [leitura] = await _leituras(db, integ.id)
    assert leitura["resultado"] == "lida_inteira"
    # O vínculo é o de hoje (só o SKU igual).
    links = (
        await db.execute(select(ProductLink).where(ProductLink.integration_id == integ.id))
    ).scalars().all()
    assert [(x.external_id, x.variation_id) for x in links] == [("a015", "B0FW5VDY42")]


@pytest.mark.asyncio
async def test_tiktok_e_temu_quando_liberados(db: AsyncSession, user: User, monkeypatch):
    """Próximas etapas (TikTok, Temu): a extração já funciona pelo mesmo
    coletor — TikTok pela busca do Vincular (rascunho/falha com o status) e
    Temu por SKU mesmo pela lista que grava por produto."""
    from app.services.marketplaces import temu as temu_mod
    from app.services.marketplaces import tiktok as tt_mod

    monkeypatch.setattr(
        av, "PLATAFORMAS_COLETA", av.PLATAFORMAS_COLETA | {P.TIKTOK, P.TEMU}
    )
    produtos = [
        {"product_id": "P1", "title": "Relógio", "status": "DRAFT",
         "skus": [{"id": "S1", "seller_sku": "r1", "stock": 0}]},
        {"product_id": "P2", "title": "Fone", "status": "ACTIVATE",
         "skus": [{"id": "S2", "seller_sku": "f1", "stock": 5},
                  {"id": "S3", "seller_sku": "f2", "stock": 1}]},
    ]

    async def _busca(self, page_size: int = 20, page_token: str | None = None):
        return list(produtos), None

    monkeypatch.setattr(tt_mod.TikTokClient, "search_products", _busca)
    tt = await _integ(db, user, P.TIKTOK)
    job = await _job(db, user)
    await al.run_auto_link(db, job_id=job.id, integration_ids=[tt.id])
    lv = await _variacoes(db, tt.id)
    assert {k: r["status_loja"] for k, r in lv.items()} == {
        ("P1", "S1"): "DRAFT", ("P2", "S2"): "ACTIVATE", ("P2", "S3"): "ACTIVATE",
    }
    assert (await _leituras(db, tt.id))[-1]["resultado"] == "lida_inteira"

    temu = await _integ(db, user, P.TEMU)

    class _Skus:
        leitura_inteira = False

        async def list_listings(self, **kw):
            for s in ({"goodsId": 1, "skuId": 11, "outSkuSn": "x", "skuStatus": "Active"},
                      {"goodsId": 1, "skuId": 12, "outSkuSn": "y", "skuStatus": "Active"}):
                yield temu_mod._sku_normalizado(s, "ACTIVE")
            self.leitura_inteira = True

    por_produto = temu_mod.TemuListaPorProduto(_Skus())
    recebidos = await _ler(temu, por_produto)
    assert [r["external_id"] for r in recebidos] == ["1"]  # a lista segue por produto
    assert set(await _variacoes(db, temu.id)) == {("1", "11"), ("1", "12")}
    assert (await _leituras(db, temu.id))[-1]["resultado"] == "lida_inteira"
