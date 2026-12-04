"""M-465: anúncios inativos saem da base e não voltam na leitura enquanto a loja disser inativo.

Cobre o que sai, cada motivo de ficar, as leituras (Atualizar, importação antiga, coletor das
variações, Vincular e promoção da lista), a volta do anúncio, a rodada das 10h com a chave ligada e
desligada, a prévia e a migration 0568. Nenhum marketplace é chamado: leitores falsos.
"""

# ruff: noqa: S608
from __future__ import annotations

import base64
import importlib.util
import uuid
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path

import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from openpyxl import load_workbook
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import session_scope
from app.models import (
    AnuncioExcluido,
    BackgroundJob,
    BackgroundJobType,
    Base,
    BlingOrder,
    FlexAnuncioEstado,
    Integration,
    IntegrationPlatform,
    LinkSyncStatus,
    Listing,
    ListingStatus,
    ListingVariation,
    Product,
    ProductLink,
    StoreInfo,
    SyncLog,
    User,
)
from app.models.enums import SyncLogAction
from app.services import anuncios_inativos as ai
from app.services import auto_link as al
from app.services import listings_import as li
from tests.test_anuncios_variacoes import (
    _integ,
    _item,
    _job,
    _Leitor,
    _ler,
    _variacoes,
)

pytestmark = pytest.mark.asyncio

P = IntegrationPlatform
AGORA = datetime.now(UTC)
ANTES = AGORA - timedelta(days=20)
_MIGRATION = (
    Path(__file__).resolve().parent.parent / "alembic" / "versions" / "0568_anuncios_excluidos.py"
)


@pytest_asyncio.fixture
async def user(make_user) -> User:
    return await make_user()


async def _anuncio(
    db: AsyncSession,
    integ: Integration,
    ext: str = "100",
    *,
    sku: str | None = None,
    status: ListingStatus = ListingStatus.INACTIVE,
) -> Listing:
    x = Listing(
        user_id=integ.user_id,
        integration_id=integ.id,
        platform=integ.platform,
        external_id=ext,
        sku=sku or f"sku-{ext}",
        title=f"anúncio {ext}",
        status=status,
        raw_data={"a": 1},
        imported_at=ANTES,
    )
    db.add(x)
    await db.commit()
    return x


async def _vinculo(
    db: AsyncSession, integ: Integration, ext: str = "100", *, estoque: int = 0, **campos
) -> ProductLink:
    """Vínculo de produto excluído no Bling (o de produto ativo não sai: `situacao="A"`)."""
    sku = campos.pop("sku", None) or f"p-{uuid.uuid4().hex[:8]}"
    produto = Product(user_id=integ.user_id, sku=sku, name=sku, stock=estoque, min_stock=0)
    produto.situacao = campos.pop("situacao", "E")
    db.add(produto)
    await db.flush()
    link = ProductLink(
        user_id=integ.user_id,
        product_id=produto.id,
        integration_id=integ.id,
        platform=integ.platform,
        external_id=ext,
        **{"external_sku": sku, **campos},
    )
    db.add(link)
    await db.commit()
    return link


async def _variacao(db: AsyncSession, integ: Integration, ext: str = "100", **campos) -> None:
    db.add(
        ListingVariation(
            integration_id=integ.id,
            platform=integ.platform,
            external_id=ext,
            **{"status": "inactive", "visto_em": AGORA, **campos},
        )
    )
    await db.commit()


async def _motivos() -> dict[str, str | None]:
    async with session_scope() as s:
        return {a.listing.external_id: a.motivo for a in await ai.avaliar(s)}


async def _contar(db: AsyncSession, modelo, integ: Integration) -> int:
    return len(
        (await db.execute(select(modelo.id).where(modelo.integration_id == integ.id))).all()
    )


async def _excluidos(db: AsyncSession, integ: Integration) -> dict[str, AnuncioExcluido]:
    rows = await db.execute(
        select(AnuncioExcluido)
        .where(AnuncioExcluido.integration_id == integ.id)
        .execution_options(populate_existing=True)
    )
    return {x.external_id: x for x in rows.scalars()}


def _lista_shopee(monkeypatch, *itens: dict) -> None:
    from app.services.marketplaces.shopee import ShopeeClient

    async def _ler_tudo(self, **kw):
        for it in itens:
            yield it
        self.leitura_inteira = self.revisao_lida = True

    monkeypatch.setattr(ShopeeClient, "list_listings", _ler_tudo)


# --------------------------------------------------------------------------- o que sai


async def test_apaga_com_variacoes_e_vinculos_e_guarda_a_copia(db: AsyncSession, user: User):
    integ = await _integ(db, user, P.SHOPEE)
    await _anuncio(db, integ)
    await _variacao(db, integ, variation_id="1")
    link = await _vinculo(
        db, integ, variation_id="1", estoque_virtual_ligado=True, estoque_virtual=7
    )
    log = SyncLog(
        user_id=user.id,
        product_link_id=link.id,
        platform=P.SHOPEE,
        action=SyncLogAction.UPDATE_STOCK,
        status=LinkSyncStatus.FATAL,
    )
    db.add(log)
    for n, status in enumerate(("active", "paused", "under_review")):
        await _anuncio(db, integ, f"20{n}", status=ListingStatus(status))
        await _vinculo(db, integ, f"20{n}")
    await _anuncio(db, integ, "300", status=ListingStatus.CLOSED)

    resumo = await ai.apagar(pausa=0)

    conta = {"loja": "shopee", "conta": integ.name, "apagados": 2, "ficaram": 0}
    assert resumo == {"apagados": 2, "ficaram": 0, "por_conta": [conta], "por_motivo": {}}
    restam = (await db.execute(select(Listing.external_id).order_by(Listing.external_id))).scalars()
    assert list(restam) == ["200", "201", "202"]
    assert await _contar(db, ProductLink, integ) == 3
    assert await _contar(db, ListingVariation, integ) == 0
    assert (await db.execute(select(SyncLog.product_link_id))).scalar_one() == link.id

    excluidos = await _excluidos(db, integ)
    assert set(excluidos) == {"100", "300"}
    dados = excluidos["100"].dados
    assert [d["tabela"] for d in dados] == ["listings", "listing_variations", "product_links"]
    # A cópia devolve o vínculo como era.
    await db.execute(
        text(
            "INSERT INTO product_links SELECT (jsonb_populate_record(NULL::product_links,"
            " d -> 'linha')).* FROM anuncios_excluidos, jsonb_array_elements(dados) d"
            " WHERE d ->> 'tabela' = 'product_links'"
        )
    )
    await db.commit()
    devolvido = await db.get(ProductLink, link.id, populate_existing=True)
    assert (devolvido.product_id, devolvido.estoque_virtual) == (link.product_id, 7)

    # O histórico (tela Sincronizações) guarda o mesmo resumo.
    job = (
        await db.execute(select(BackgroundJob).where(BackgroundJob.created_by == user.id))
    ).scalar_one()
    assert job.type == BackgroundJobType.AUTO_LINK
    assert job.payload == {"trigger": "anuncios_inativos"}
    assert job.result == resumo


async def test_apagado_de_novo_junta_a_copia(db: AsyncSession, user: User):
    integ = await _integ(db, user, P.SHOPEE)
    for _ in range(2):
        await _anuncio(db, integ)
        assert (await ai.apagar(pausa=0))["apagados"] == 1
        excluido = (await _excluidos(db, integ))["100"]
        assert excluido.voltou_em is None
        excluido.voltou_em = AGORA
        await db.commit()
    assert len(excluido.dados) == 2


async def test_vinculo_em_uso_fica_para_a_proxima(db: AsyncSession, user: User):
    integ = await _integ(db, user, P.SHOPEE)
    await _anuncio(db, integ)
    link = await _vinculo(db, integ)
    async with session_scope() as outra:
        await outra.execute(
            select(ProductLink.id).where(ProductLink.id == link.id).with_for_update()
        )
        assert (await ai.apagar(pausa=0))["por_motivo"] == {ai.FICA_EM_USO: 1}
    assert await _contar(db, Listing, integ) == await _contar(db, ProductLink, integ) == 1
    assert (await ai.apagar(pausa=0))["apagados"] == 1


async def test_vinculo_mudado_depois_de_avaliado_fica(db: AsyncSession, user: User, monkeypatch):
    integ = await _integ(db, user, P.SHOPEE)
    await _anuncio(db, integ)
    link = await _vinculo(db, integ)
    de_verdade = ai.avaliar

    async def _envio_no_meio(s, listings=None):
        avaliados = await de_verdade(s, listings)
        async with session_scope() as outra:
            (await outra.get(ProductLink, link.id)).stock = 10
        return avaliados

    monkeypatch.setattr(ai, "avaliar", _envio_no_meio)
    assert (await ai.apagar(pausa=0))["por_motivo"] == {ai.FICA_EM_USO: 1}
    assert await _contar(db, ProductLink, integ) == 1


async def test_erro_num_lote_nao_segura_os_outros(db: AsyncSession, user: User, monkeypatch):
    integ = await _integ(db, user, P.SHOPEE)
    for n in range(3):
        await _anuncio(db, integ, f"10{n}")
    monkeypatch.setattr(ai, "LOTE_APAGAR", 1)
    de_verdade = ai._apagar_avaliados
    vezes = []

    async def _falha_no_segundo(s, avaliados):
        vezes.append(1)
        await de_verdade(s, avaliados)
        if len(vezes) == 2:
            raise RuntimeError("caiu")

    monkeypatch.setattr(ai, "_apagar_avaliados", _falha_no_segundo)
    resumo = await ai.apagar(pausa=0)
    assert (resumo["apagados"], resumo["falhas"]) == (2, 1)
    assert await _contar(db, Listing, integ) == 1
    assert len(await _excluidos(db, integ)) == 2


# --------------------------------------------------------------------------- o que fica


async def _pedido(db: AsyncSession, **campos) -> None:
    db.add(
        BlingOrder(
            bling_id=uuid.uuid4().int % 10**9,
            numero="1",
            **{"situacao": "6", "data": AGORA, "item_index": 0, **campos},
        )
    )
    await db.commit()


async def test_fica_com_pedido_em_aberto_da_conta(db: AsyncSession, user: User):
    integ = await _integ(db, user, P.TIKTOK)
    db.add(StoreInfo(user_id=user.id, platform="tiktok", account_name=integ.name,
                     integration_id=integ.id, bling_store_id="555"))
    # Os dois primeiros: o robô trocou o lote do item; o SKU é o do produto do vínculo.
    for ext, sku in (("1", "dg053.ci"), ("3", "b01"), ("4", "b02"), ("5", "b03"), ("6", "b04")):
        await _anuncio(db, integ, ext, sku=sku)
    await _anuncio(db, integ, "2", sku="antigo")
    await _vinculo(db, integ, "2", sku="b09")
    await _pedido(db, loja="555", item_codigo="dg053.sp", situacao="21")
    await _pedido(db, loja="555", item_codigo="B09")
    await _pedido(db, loja="777", item_codigo="b01")  # outra conta
    await _pedido(db, loja="555", item_codigo="b02", situacao="83953")  # entregue
    await _pedido(db, loja="555", item_codigo="b03", data=AGORA - timedelta(days=90))  # fantasma
    motivos = await _motivos()
    assert {k for k, v in motivos.items() if v == ai.FICA_PEDIDO} == {"1", "2"}
    assert {k for k, v in motivos.items() if v is None} == {"3", "4", "5", "6"}


async def test_fica_com_pedido_que_a_prioridade_levou_ao_dv(db: AsyncSession, user: User):
    integ = await _integ(db, user, P.MAGALU)
    for ext, sku in (("1", "dg053.ci"), ("2", "dg054.dv"), ("3", "dg055.ci")):
        await _anuncio(db, integ, ext, sku=sku)
    await _pedido(db, loja="777", item_codigo="dg053.dv")
    await _pedido(db, loja="777", item_codigo="DG054.dv")
    assert await _motivos() == {"1": ai.FICA_PEDIDO, "2": ai.FICA_PEDIDO, "3": None}


async def test_conta_sem_loja_do_bling_olha_todos_os_pedidos(db: AsyncSession, user: User):
    await _anuncio(db, await _integ(db, user, P.MAGALU), "1", sku="b01")
    await _pedido(db, loja="777", item_codigo="b01")
    assert await _motivos() == {"1": ai.FICA_PEDIDO}


async def test_fica_com_flex_ligado_e_saldo(db: AsyncSession, user: User):
    integ = await _integ(db, user, P.ML)
    for ext, observado, saldo in (("1", "ligado", 3), ("2", "ligado", 0), ("3", "desligado", 3)):
        await _anuncio(db, integ, ext)
        db.add(
            FlexAnuncioEstado(
                integration_id=integ.id,
                external_id=ext,
                plataforma="ml",
                desejado="ligado",
                observado=observado,
                saldo_sp=saldo,
            )
        )
    await db.commit()
    assert await _motivos() == {"1": ai.FICA_FLEX, "2": None, "3": None}


async def test_fica_se_leitura_mais_nova_diz_vivo(db: AsyncSession, user: User):
    integ = await _integ(db, user, P.ML)
    for ext in "12345678":
        await _anuncio(db, integ, ext)
    await _variacao(db, integ, "1", status="paused")
    await _variacao(db, integ, "2", status="under_review", variation_id="a")
    await _variacao(db, integ, "2", variation_id="b")
    await _variacao(db, integ, "3")  # segue inativo
    await _variacao(db, integ, "4", status="active", sumiu_em=AGORA)  # não existe mais
    await _variacao(db, integ, "5", status="active", visto_em=ANTES - timedelta(days=1))  # velha
    await _vinculo(db, integ, "6", anuncio_status="active")
    await _vinculo(db, integ, "7", anuncio_status="active", catalogo_lido_em=AGORA)
    await _vinculo(
        db, integ, "8", anuncio_status="active", catalogo_lido_em=ANTES - timedelta(days=1)
    )
    motivos = await _motivos()
    assert {k for k, v in motivos.items() if v == ai.FICA_VIVO} == {"1", "2", "6", "7"}
    assert {k for k, v in motivos.items() if v is None} == {"3", "4", "5", "8"}


async def test_fica_com_vinculo_vivo_de_produto_com_estoque_ou_envio_certo(
    db: AsyncSession,
    user: User,
):
    integ = await _integ(db, user, P.CARREFOUR)
    for ext in "12345678":
        await _anuncio(db, integ, ext)
    # Excluído no Bling publica 0, mas o saldo do produto ainda segura o anúncio.
    await _vinculo(db, integ, "1", estoque=4)
    # A lista é velha: o último envio deixou estoque na loja.
    await _vinculo(db, integ, "8", stock=39)
    await _vinculo(db, integ, "2", estoque=4, morto_desde=AGORA)
    envio = {"last_sync_status": LinkSyncStatus.OK}
    await _vinculo(db, integ, "3", **envio, last_sync_at=AGORA - timedelta(days=2))
    await _vinculo(db, integ, "4", **envio, last_sync_at=AGORA - timedelta(days=9))
    for ext, dias, status in (
        ("5", 2, LinkSyncStatus.OK),
        ("6", 9, LinkSyncStatus.OK),
        ("7", 2, LinkSyncStatus.SKIPPED),
    ):
        # O último envio foi recusado; o que vale é o certo da semana.
        link = await _vinculo(db, integ, ext, last_sync_status=LinkSyncStatus.REQUIRES_REVIEW)
        db.add(
            SyncLog(
                user_id=user.id,
                product_link_id=link.id,
                action=SyncLogAction.UPDATE_STOCK,
                status=status,
                created_at=AGORA - timedelta(days=dias),
            )
        )
    await db.commit()
    assert await _motivos() == {
        "1": ai.FICA_ESTOQUE,
        "2": None,
        "3": ai.FICA_ENVIO,
        "4": None,
        "5": ai.FICA_ENVIO,
        "6": None,
        "7": None,
        "8": ai.FICA_ESTOQUE,
    }


async def test_fica_de_produto_ativo_ou_ligado_a_mao(db: AsyncSession, user: User):
    """Zerado, sem envio certo na semana e "inativo" na loja: é o vínculo que o reativa."""
    carrefour = await _integ(db, user, P.CARREFOUR)
    for ext in ("1", "2", "3", "4"):
        await _anuncio(db, carrefour, ext)
    await _vinculo(
        db, carrefour, "1", situacao="A", last_sync_status=LinkSyncStatus.REQUIRES_REVIEW
    )
    await _vinculo(db, carrefour, "2", situacao="I")
    await _vinculo(db, carrefour, "3", origem="manual")
    await _vinculo(db, carrefour, "4", origem="manual", morto_desde=AGORA)
    # Sem vínculo: na Amazon o SKU basta; na Magalu, inativo não é falta de estoque.
    db.add(Product(user_id=user.id, sku="b017", name="p", stock=0, min_stock=0, situacao="A"))
    await _anuncio(db, await _integ(db, user, P.AMAZON), "B0X", sku="B017")
    await _anuncio(db, await _integ(db, user, P.MAGALU), "5", sku="b017")
    assert await _motivos() == {
        "1": ai.FICA_ATIVO,
        "2": None,
        "3": ai.FICA_MANUAL,
        "4": ai.FICA_MANUAL,
        "B0X": ai.FICA_ATIVO,
        "5": None,
    }


async def test_amazon_vale_o_sku_da_loja(db: AsyncSession, user: User):
    """A `listings` guarda o ASIN; o vínculo, as variações e as leituras, o SKU da loja."""
    integ = await _integ(db, user, P.AMAZON)
    await _anuncio(db, integ, "B0VELHO", sku="b01")
    await _variacao(db, integ, "b01", variation_id="B0NOVO", status="active")
    await _anuncio(db, integ, "B0X", sku="b02")
    await _anuncio(db, integ, "B0Y", sku="b02")
    await _variacao(db, integ, "b02", variation_id="B0X")
    await _vinculo(db, integ, "b02", variation_id="B0X")
    assert await _motivos() == {"B0VELHO": ai.FICA_VIVO, "B0X": None, "B0Y": None}
    assert (await ai.apagar(pausa=0))["apagados"] == 2
    assert await _contar(db, ProductLink, integ) == 0
    excluidos = await _excluidos(db, integ)
    assert set(excluidos) == {"b02"} and len(excluidos["b02"].dados) == 4

    inativo = _item("b02", "B0X", sku="b02", status="inactive")
    await _ler(integ, _Leitor([inativo]))
    assert {ext for ext, _ in await _variacoes(db, integ.id)} == {"b01"}


# --------------------------------------------------------------------------- não volta


async def test_nao_volta_enquanto_inativo_e_volta_vivo(db: AsyncSession, user: User, monkeypatch):
    """Atualizar, importação antiga, coletor, Vincular e promoção da lista."""
    integ = await _integ(db, user, P.SHOPEE)
    await _anuncio(db, integ, "100", sku="s-100")
    db.add(Product(user_id=user.id, sku="s-100", name="p", stock=0, min_stock=0))
    await db.commit()
    assert (await ai.apagar(pausa=0))["apagados"] == 1

    async def _ler_tudo() -> tuple:
        await li.importar_anuncios_conta(db, integ)
        job = await _job(db, user)
        await li.run_import_listings(db, job_id=job.id, user_id=user.id, integration_id=integ.id)
        job = await _job(db, user)
        await al.run_auto_link(db, job_id=job.id, integration_ids=[integ.id])
        contas = [await _contar(db, m, integ) for m in (Listing, ListingVariation, ProductLink)]
        return tuple(contas)

    for status in ("inactive", "closed", None, "status novo"):
        _lista_shopee(monkeypatch, _item("100", "0", sku="s-100", status=status))
        assert await _ler_tudo() == (0, 0, 0), status
    assert (await _excluidos(db, integ))["100"].voltou_em is None

    _lista_shopee(monkeypatch, _item("100", "0", sku="s-100", status="paused"))
    assert await _ler_tudo() == (1, 1, 1)
    assert (await _excluidos(db, integ))["100"].voltou_em is not None
    # Fora da lista, volta a valer a regra de sempre para o inativo.
    _lista_shopee(monkeypatch, _item("100", "0", sku="s-100", status="inactive"))
    assert await _ler_tudo() == (1, 1, 1)


@pytest.mark.parametrize("plataforma", [P.AMAZON, P.CARREFOUR])
async def test_inativo_volta_se_o_sku_voltar_a_ser_de_produto_ativo(
    db: AsyncSession,
    user: User,
    monkeypatch,
    plataforma: IntegrationPlatform,
):
    """Sem estoque estas lojas dizem inativo: sem o vínculo, o anúncio nunca voltaria."""
    from app.services.marketplaces.amazon import AmazonClient
    from app.services.marketplaces.carrefour import CarrefourClient

    integ = await _integ(db, user, plataforma)
    produto = Product(user_id=user.id, sku="b017", name="p", stock=0, min_stock=0, situacao="E")
    db.add(produto)
    await _anuncio(db, integ, "b017", sku="b017")
    assert (await ai.apagar(pausa=0))["apagados"] == 1

    async def _ler_tudo(self, **kw):
        yield _item("b017", sku="b017", status="inactive")

    for cliente in (AmazonClient, CarrefourClient):
        monkeypatch.setattr(cliente, "list_listings", _ler_tudo)

    async def _vincular() -> int:
        if plataforma == P.CARREFOUR:
            await li.importar_anuncios_conta(db, integ)
            await li.run_auto_import_link(db)
        else:
            job = await _job(db, user)
            await al.run_auto_link(db, job_id=job.id, integration_ids=[integ.id])
        return await _contar(db, ProductLink, integ)

    assert await _vincular() == 0
    produto.situacao = "A"
    await db.commit()
    assert await _vincular() == 1
    assert (await _excluidos(db, integ))["b017"].voltou_em is not None


async def test_uma_variacao_viva_traz_o_anuncio_inteiro(db: AsyncSession, user: User):
    integ = await _integ(db, user, P.AMAZON)
    db.add(AnuncioExcluido(integration_id=integ.id, external_id="b1", platform=P.AMAZON))
    await db.commit()
    parada = _item("b1", "B0A", status="inactive")
    await _ler(integ, _Leitor([parada, _item("b1", "B0B"), _item("b2", "B0C", status="inactive")]))
    assert set(await _variacoes(db, integ.id)) == {("b1", "B0A"), ("b1", "B0B"), ("b2", "B0C")}


async def test_vincular_do_tiktok_pula_o_rascunho_apagado(
    db: AsyncSession,
    user: User,
    monkeypatch,
):
    from app.services.marketplaces.tiktok import TikTokClient

    integ = await _integ(db, user, P.TIKTOK)
    db.add(Product(user_id=user.id, sku="t-1", name="p", stock=0, min_stock=0))
    db.add(AnuncioExcluido(integration_id=integ.id, external_id="9", platform=P.TIKTOK))
    await db.commit()
    for status, vinculos in (("DRAFT", 0), ("DELETED", 0), ("PENDING", 1)):

        async def _busca(self, *, _status=status, **kw):
            skus = [{"id": "91", "seller_sku": "t-1", "stock": 0}]
            return [{"product_id": "9", "title": "t", "status": _status, "skus": skus}], None

        monkeypatch.setattr(TikTokClient, "search_products", _busca)
        job = await _job(db, user)
        await al.run_auto_link(db, job_id=job.id, integration_ids=[integ.id])
        assert await _contar(db, ProductLink, integ) == vinculos, status


async def test_promocao_da_lista_nao_vincula_o_apagado(db: AsyncSession, user: User):
    integ = await _integ(db, user, P.CARREFOUR)
    produto = Product(user_id=user.id, sku="c-1", name="p", stock=0, min_stock=0)
    db.add(produto)
    x = await _anuncio(db, integ, "7", sku="c-1")
    x.product_id, x.imported_at = produto.id, AGORA
    excluido = AnuncioExcluido(integration_id=integ.id, external_id="7", platform=P.CARREFOUR)
    db.add(excluido)
    await db.commit()
    assert (await li.run_auto_import_link(db))["product_links"] == 0
    excluido.voltou_em = AGORA
    await db.commit()
    assert (await li.run_auto_import_link(db))["product_links"] == 1


async def test_sem_a_migration_ou_com_a_lista_vazia_tudo_segue_igual(
    db: AsyncSession,
    user: User,
    monkeypatch,
    capsys,
):
    from scripts import anuncios_inativos as script

    db.add(Product(user_id=user.id, sku="s-100", name="p", stock=0, min_stock=0))
    await db.commit()
    _lista_shopee(
        monkeypatch,
        _item("100", "0", sku="s-100", status="inactive"),
        _item("200", "0", sku="s-100", status="closed"),
    )

    async def _ler_tudo() -> tuple:
        integ = await _integ(db, user, P.SHOPEE)
        resumo = await li.importar_anuncios_conta(db, integ)
        job = await _job(db, user)
        await al.run_auto_link(db, job_id=job.id, integration_ids=[integ.id])
        await li.run_auto_import_link(db)
        contas = [await _contar(db, m, integ) for m in (Listing, ListingVariation, ProductLink)]
        return resumo, contas

    vazia = await _ler_tudo()
    assert vazia == ({"created": 1, "updated": 0, "skipped": 1}, [1, 2, 1])
    await db.execute(text("ALTER TABLE anuncios_excluidos RENAME TO fora"))
    await db.commit()
    try:
        assert await _ler_tudo() == vazia
        await script.rodar([])
        assert "2 anúncios inativos" in capsys.readouterr().out
        with pytest.raises(RuntimeError, match="0568"):
            await ai.apagar(pausa=0)
    finally:
        await db.rollback()
        await db.execute(text("ALTER TABLE fora RENAME TO anuncios_excluidos"))
        await db.commit()


# --------------------------------------------------------------------------- rodada e prévia


async def test_rodada_das_10h_so_apaga_com_a_chave_ligada(
    db: AsyncSession,
    user: User,
    monkeypatch,
):
    from app import worker

    integ = await _integ(db, user, P.SHOPEE)
    db.add(Product(user_id=user.id, sku="v-1", name="v", stock=1, min_stock=0))
    await _anuncio(db, integ)

    async def _auto(ctx, job_id, ids):
        job = await db.get(BackgroundJob, uuid.UUID(job_id))
        await db.delete(job)
        await db.commit()

    monkeypatch.setattr(worker, "auto_link_run", _auto)
    assert worker._settings.anuncios_inativos_apagar is False
    await worker.varredura_vinculos({})
    assert await _contar(db, Listing, integ) == 1

    monkeypatch.setattr(worker._settings, "anuncios_inativos_apagar", True)
    de_verdade = ai.apagar

    async def _quebra():
        raise RuntimeError("caiu")

    monkeypatch.setattr(ai, "apagar", _quebra)
    await worker.varredura_vinculos({})  # o erro não derruba a varredura
    assert await _contar(db, Listing, integ) == 1
    monkeypatch.setattr(ai, "apagar", de_verdade)
    await worker.varredura_vinculos({})
    assert await _contar(db, Listing, integ) == 0


async def test_previa_nao_apaga_e_traz_a_planilha(db: AsyncSession, user: User, tmp_path, capsys):
    from scripts import anuncios_inativos as script

    integ = await _integ(db, user, P.MAGALU)
    await _anuncio(db, integ, "1", sku="a.b")
    await _anuncio(db, integ, "2")
    await _vinculo(db, integ, "2", estoque=5)
    await _variacao(db, integ, "99")  # só na lista de variações

    await script.rodar(["--planilha", "-"])
    saida = capsys.readouterr().out
    assert "2 anúncios inativos: 1 sairiam, 1 ficam" in saida
    assert f"1  {ai.FICA_ESTOQUE}" in saida and "1 inativos que só existem" in saida
    livro = load_workbook(BytesIO(base64.b64decode(saida.strip().splitlines()[-1])))
    sairiam = [c.value for c in livro["Sairiam"][2]]
    assert sairiam[:4] == ["magalu", integ.name, "1", "a.b"]
    assert [c.value for c in livro["Ficam"][2]][2::7] == ["2", ai.FICA_ESTOQUE]
    assert await _contar(db, Listing, integ) == 2

    arquivo = tmp_path / "inativos.xlsx"
    await script.rodar(["--planilha", str(arquivo)])
    assert load_workbook(arquivo).sheetnames == ["Sairiam", "Ficam"]
    await script.rodar(["--apagar"])
    assert "1 apagados, 1 ficam" in capsys.readouterr().out
    assert await _contar(db, Listing, integ) == 1


# --------------------------------------------------------------------------- migration


async def test_migration_0568_igual_ao_modelo(db: AsyncSession, user: User):
    spec = importlib.util.spec_from_file_location("m0568", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.SCHEMA = modelo = Base.metadata.schema

    async def _passo(nome: str) -> None:
        def _rodar(conn) -> None:
            with Operations.context(MigrationContext.configure(conn)):
                getattr(mod, nome)()

        await (await db.connection()).run_sync(_rodar)

    async def _estrutura() -> tuple:
        colunas = await db.execute(
            text(
                "SELECT column_name, udt_name, is_nullable, column_default"
                " FROM information_schema.columns WHERE table_schema = :s"
                " AND table_name = 'anuncios_excluidos' ORDER BY 1"
            ),
            {"s": modelo},
        )
        travas = await db.execute(
            text(
                "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint WHERE contype <> 'n'"
                " AND conrelid = CAST('anuncios_excluidos' AS regclass) ORDER BY 1"
            )
        )
        return colunas.all(), travas.all()

    do_modelo = await _estrutura()
    integ = await _integ(db, user, P.SHOPEE)
    db.add(AnuncioExcluido(integration_id=integ.id, external_id="1", platform=P.SHOPEE))
    await db.flush()
    with pytest.raises(RuntimeError, match="A 0568 não desce: há 1 anúncio"):
        await _passo("downgrade")
    await db.rollback()
    await _passo("downgrade")
    await _passo("upgrade")
    assert await _estrutura() == do_modelo
    await db.commit()
