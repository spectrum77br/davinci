"""M-158 — vínculo manual por variação (itens 1 a 7 do pedido).

Tudo com dublês: o envio passa pelo `SyncOrchestrator` de verdade, mas o `client_for` dele devolve
lojas falsas que só anotam o que receberiam. Nenhum marketplace é chamado.
"""

# ruff: noqa: S608 — o SQL do teste da migration só monta o nome do schema isolado do próprio teste
from __future__ import annotations

import importlib.util
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as app_db
from app.models import (
    BackgroundJob,
    BackgroundJobType,
    Integration,
    IntegrationPlatform,
    LinkSyncStatus,
    Listing,
    ListingVariation,
    Product,
    ProductLink,
    StoreInfo,
    User,
    UserRole,
    VinculoDesfeito,
)
from app.security.cipher import encrypt_json
from app.services import anuncio_lookup, auto_link, link_reconcile, listings_import
from app.services.marketplaces.base import SyncResult, SyncStatus
from app.services.marketplaces.bling import BlingClient
from app.services.sync_orchestrator import SyncOrchestrator

PERM = {"produtos": {"view": True, "edit": True}}


# --------------------------------------------------------------------------- dublês


class _Loja:
    """Loja falsa: anota cada envio e responde OK com o número pedido."""

    def __init__(self) -> None:
        self.envios: list[dict] = []

    async def update_stock(self, link, qty, *, bling_store_id=None, force=False, **kw):
        self.envios.append(
            {
                "external_id": link.external_id,
                "variation_id": link.variation_id,
                "qty": qty,
                "force": force,
                **kw,
            }
        )
        return SyncResult(status=SyncStatus.OK, qty_before=link.stock, qty_after=qty)


class _Bling(BlingClient):
    def __init__(self, saldo: dict[int, int]):
        super().__init__({"access_token": "t", "refresh_token": "r", "expires_at": 9999999999})
        self.saldo = saldo
        self.lidos: list[int] = []

    async def get_product_stock_smart(self, bling_product_id, sku=None):  # noqa: ANN001
        self.lidos.append(int(bling_product_id))
        return {"stock": self.saldo.get(int(bling_product_id), 0), "raw": {}, "found_via": "id"}


@pytest.fixture
def lojas(monkeypatch):
    """O `client_for` do orquestrador devolve a loja falsa (uma por plataforma) e o Bling falso."""
    loja = _Loja()
    bling = _Bling({})

    def _client_for(platform, creds, on_token_refresh=None, integration_id=None):  # noqa: ANN001
        return bling if platform == IntegrationPlatform.BLING else loja

    monkeypatch.setattr("app.services.sync_orchestrator.client_for", _client_for)
    return loja, bling


# --------------------------------------------------------------------------- semente


async def _conta(db, user, platform, name="conta") -> Integration:
    integ = Integration(
        user_id=user.id,
        platform=platform,
        name=f"{name}-{uuid.uuid4().hex[:6]}",
        credentials=encrypt_json(
            {"access_token": "x", "shop_id": 1, "user_id": 1, "expires_at": 9999999999}
        ),
    )
    db.add(integ)
    await db.commit()
    await db.refresh(integ)
    return integ


async def _produto(db, user, sku, *, situacao="A", stock=0, bling_id=None) -> Product:
    p = Product(
        user_id=user.id, sku=sku, name=f"nome {sku}", situacao=situacao, stock=stock,
        bling_product_id=bling_id,
    )
    db.add(p)
    await db.commit()
    await db.refresh(p)
    return p


async def _vinculo(db, user, integ, product, ext, var=None, *, sku=None, stock=3, **kw):
    link = ProductLink(
        user_id=user.id,
        product_id=product.id,
        integration_id=integ.id,
        platform=integ.platform,
        external_id=ext,
        variation_id=var,
        external_sku=sku if sku is not None else product.sku,
        stock=stock,
        last_sync_status=LinkSyncStatus.OK,
        **kw,
    )
    db.add(link)
    await db.commit()
    await db.refresh(link)
    return link


async def _variacao(db, integ, ext, var=None, **kw) -> ListingVariation:
    lv = ListingVariation(
        integration_id=integ.id, platform=integ.platform, external_id=ext, variation_id=var, **kw
    )
    db.add(lv)
    await db.commit()
    return lv


async def _job(db, user) -> BackgroundJob:
    job = BackgroundJob(type=BackgroundJobType.AUTO_LINK, created_by=user.id)
    db.add(job)
    await db.commit()
    return job


async def _links(db, integ) -> list[ProductLink]:
    # populate_existing: o que a rota gravou (outra sessão) por cima do que esta sessão guardou.
    return list(
        (
            await db.execute(
                select(ProductLink)
                .where(ProductLink.integration_id == integ.id)
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )


async def _desfeitos(db, integ) -> list[VinculoDesfeito]:
    return list(
        (
            await db.execute(
                select(VinculoDesfeito)
                .where(VinculoDesfeito.integration_id == integ.id)
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )


@pytest_asyncio.fixture
async def pessoa(make_user, auth_as) -> User:
    u = await make_user(permissions=PERM)
    auth_as(u)
    return u


def _lista(*itens):
    class _Cliente:
        async def list_listings(self):
            for item in itens:
                yield dict(item)

    return _Cliente()


# --------------------------------------------------------------------------- item 1: migration


def _carregar_0530():
    path = Path(__file__).parents[1] / "alembic/versions/0530_vinculo_manual.py"
    spec = importlib.util.spec_from_file_location("migracao_0530_vinculo_manual", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.asyncio
async def test_migracao_marca_so_a_magalu_de_sku_diferente_sem_mexer_em_mais_nada(
    monkeypatch, capsys
):
    """Item 1: a 0530 marca "manual" só os vínculos da Magalu cujo external_id codificado difere
    do SKU do produto (régua do `_magalu_sku_key`); nenhum vínculo muda de produto, de chave, de
    estoque nem de `updated_at`; os ids vão para o _bak; o downgrade tira tudo e deixa as linhas."""
    mod = _carregar_0530()
    schema = f"m0530_{uuid.uuid4().hex[:10]}"
    velho = datetime(2026, 11, 25, 10, 0, tzinfo=UTC)
    ids = {k: uuid.uuid4() for k in ("a006", "kit", "dg088", "integ", "l1", "l2", "l3", "l4")}

    async with app_db.engine.begin() as conn:
        await conn.execute(text(f'CREATE SCHEMA "{schema}"'))

        def rodar(sync):
            s = schema
            for sql in (
                f"CREATE TYPE \"{s}\".integration_platform AS ENUM ('bling','ml','shopee',"
                "'amazon','tiktok','temu','shein','magalu','carrefour')",
                f'CREATE TABLE "{s}".users (id uuid PRIMARY KEY)',
                f'CREATE TABLE "{s}".products (id uuid PRIMARY KEY, sku text NOT NULL)',
                f'CREATE TABLE "{s}".integrations (id uuid PRIMARY KEY)',
                f'CREATE TABLE "{s}".product_links (id uuid PRIMARY KEY,'
                f' product_id uuid NOT NULL REFERENCES "{s}".products(id),'
                f' integration_id uuid NOT NULL, platform "{s}".integration_platform NOT NULL,'
                " external_id text NOT NULL, variation_id text, stock int,"
                " updated_at timestamptz NOT NULL DEFAULT now())",
                f'CREATE FUNCTION "{s}".set_updated_at() RETURNS trigger AS $$'
                " BEGIN NEW.updated_at = clock_timestamp(); RETURN NEW; END $$ LANGUAGE plpgsql",
                f'CREATE TRIGGER trg_product_links_updated_at BEFORE UPDATE ON "{s}".product_links'
                f' FOR EACH ROW EXECUTE FUNCTION "{s}".set_updated_at()',
            ):
                sync.execute(text(sql))
            sync.execute(
                text(f'INSERT INTO "{s}".products VALUES (:a, \'a006\'), (:k, \'b099.20+a075\'),'
                     " (:d, 'dg088.ci+a001.ci')"),
                {"a": ids["a006"], "k": ids["kit"], "d": ids["dg088"]},
            )
            sync.execute(text(f'INSERT INTO "{s}".integrations VALUES (:i)'), {"i": ids["integ"]})
            linhas = [
                (ids["l1"], ids["a006"], "magalu", "a006-2"),  # SKU diferente → manual
                (ids["l2"], ids["kit"], "magalu", "b099-20-a075"),  # mesmo SKU codificado
                (ids["l3"], ids["dg088"], "magalu", " DG088-CI-A001-CI "),  # idem
                (ids["l4"], ids["a006"], "ml", "MLB1"),  # não é Magalu
            ]
            for lid, pid, plat, ext in linhas:
                sync.execute(
                    text(
                        f'INSERT INTO "{s}".product_links (id, product_id, integration_id,'
                        " platform, external_id, stock, updated_at)"
                        " VALUES (:id, :p, :i, :plat, :ext, 7, :u)"
                    ),
                    {"id": lid, "p": pid, "i": ids["integ"], "plat": plat, "ext": ext, "u": velho},
                )
            antes = sync.execute(
                text(
                    "SELECT id, product_id, external_id, stock, updated_at"
                    f' FROM "{s}".product_links ORDER BY id'
                )
            ).all()

            ops = Operations(MigrationContext.configure(sync))
            monkeypatch.setattr(mod, "op", ops)
            monkeypatch.setattr(mod, "SCHEMA", s)
            mod.upgrade()

            depois = sync.execute(
                text(
                    "SELECT id, product_id, external_id, stock, updated_at"
                    f' FROM "{s}".product_links ORDER BY id'
                )
            ).all()
            assert depois == antes
            origens = dict(
                sync.execute(text(f'SELECT id, origem FROM "{s}".product_links')).all()
            )
            assert origens == {
                ids["l1"]: "manual",
                ids["l2"]: "automatico",
                ids["l3"]: "automatico",
                ids["l4"]: "automatico",
            }
            bak = sync.execute(text(f'SELECT link_id FROM "{s}".vinculo_manual_0530_bak')).all()
            assert [r[0] for r in bak] == [ids["l1"]]
            # O gatilho do updated_at voltou ligado.
            sync.execute(text(f'UPDATE "{s}".product_links SET stock = 8 WHERE id = :i'),
                         {"i": ids["l4"]})
            assert sync.execute(
                text(f'SELECT updated_at FROM "{s}".product_links WHERE id = :i'), {"i": ids["l4"]}
            ).scalar() != velho
            nested = sync.begin_nested()
            with pytest.raises(Exception):  # noqa: B017 — o CHECK da origem
                sync.execute(text(f"UPDATE \"{s}\".product_links SET origem = 'outro'"))
            nested.rollback()
            assert sync.execute(text(f'SELECT to_regclass(\'"{s}".vinculo_desfeito\')')).scalar()

            mod.downgrade()
            colunas = {
                r[0]
                for r in sync.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns"
                        " WHERE table_schema = :s AND table_name = 'product_links'"
                    ),
                    {"s": s},
                ).all()
            }
            assert not colunas & {"origem", "origem_por", "origem_em", "auto_anterior_product_id"}
            assert sync.execute(text(f'SELECT count(*) FROM "{s}".product_links')).scalar() == 4
            sem = sync.execute(text(f'SELECT to_regclass(\'"{s}".vinculo_desfeito\')')).scalar()
            assert sem is None

        try:
            await conn.run_sync(rodar)
        finally:
            await conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
    assert "0530: 1 vínculos da Magalu marcados manual" in capsys.readouterr().out


# --------------------------------------------------------------------------- itens 2, 6, 7


@pytest.mark.asyncio
async def test_exemplo_magalu_vr_nasce_manual_envia_na_hora_e_a_varredura_nao_mexe(
    db: AsyncSession, client, pessoa, lojas
):
    """O exemplo do pedido: Magalu VR, anúncio dg088-ci-a001-ci (SKU na loja dg088.ci.a001.ci,
    BLOCKED), sem vínculo; escolhido dg088.ci+a001.ci, nasce "manual", o envio imediato manda o
    número do produto (512 — o Bling é relido antes, como no sincronizar individual) sem a trava
    da Magalu não publicada, e o Vincular não mexe nele."""
    loja, bling = lojas
    integ = await _conta(db, pessoa, IntegrationPlatform.MAGALU, "magalu vr")
    bling_integ = await _conta(db, pessoa, IntegrationPlatform.BLING, "bling")
    kit = await _produto(db, pessoa, "dg088.ci+a001.ci", stock=500, bling_id=880)
    await _vinculo(db, pessoa, bling_integ, kit, "880", stock=500)
    bling.saldo[880] = 512
    await _variacao(
        db, integ, "dg088-ci-a001-ci", sku_loja="dg088.ci.a001.ci", titulo="Kit dg088",
        estoque_loja=0, status="inactive", status_loja="BLOCKED",
    )

    r = await client.post(
        "/api/vinculos/manual",
        json={"integration_id": str(integ.id), "external_id": "dg088-ci-a001-ci",
              "variation_id": None, "product_id": str(kit.id)},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["acao"] == "criado"
    v = body["vinculo"]
    assert v["origem"] == "manual"
    assert v["origem_por"] == str(pessoa.id)
    assert v["origem_em"] is not None
    assert v["auto_anterior_product_id"] is None
    assert (v["produto_sku"], v["situacao"]) == ("dg088.ci+a001.ci", "Vinculado")
    assert v["external_id"] == "dg088-ci-a001-ci"
    assert v["external_sku"] == "dg088.ci+a001.ci"  # Magalu guarda o SKU do produto
    assert v["stock"] == 512
    assert body["envio"]["status"] == "ok"
    assert body["envio"]["enviado"] == 512
    assert bling.lidos == [880]
    assert loja.envios == [
        {"external_id": "dg088-ci-a001-ci", "variation_id": None, "qty": 512, "force": True}
    ]
    assert "BLOCKED" in body["aviso"]

    # A varredura (Vincular) não mexe nele — nem o SKU guardado.
    job = await _job(db, pessoa)
    stats = await auto_link._link_via_listings(
        db, job.id, integ,
        _lista({"external_id": "dg088-ci-a001-ci", "sku": "dg088.ci.a001.ci",
                "status": "inactive", "raw": {"status": "BLOCKED"}}),
        IntegrationPlatform.MAGALU, repoint=True,
    )
    assert stats["created"] == 0 and stats["repointed"] == 0
    [link] = await _links(db, integ)
    assert (link.product_id, link.origem, link.external_sku) == (
        kit.id, "manual", "dg088.ci+a001.ci"
    )


@pytest.mark.asyncio
async def test_recusas_com_o_motivo(db: AsyncSession, client, make_user, auth_as, lojas):
    """Só produto ativo; anúncio tem de existir; nada de Bling nem de conta fora da equipe;
    Produtos › editar."""
    loja, _ = lojas
    dono = await make_user(permissions=PERM)
    auth_as(dono)
    integ = await _conta(db, dono, IntegrationPlatform.ML)
    await _variacao(db, integ, "MLB10", None, sku_loja="x1")
    inativo = await _produto(db, dono, "dg001.ci", situacao="I")
    excluido = await _produto(db, dono, "dg002.ci", situacao="E")
    ativo = await _produto(db, dono, "dg003.ci")

    def corpo(product, ext="MLB10", integration=integ):
        return {"integration_id": str(integration.id), "external_id": ext,
                "variation_id": None, "product_id": str(product.id)}

    r = await client.post("/api/vinculos/manual", json=corpo(inativo))
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "produto_nao_ativo"
    assert "dg001.ci está inativo (I)" in r.json()["detail"]["message"]
    r = await client.post("/api/vinculos/manual", json=corpo(excluido))
    assert "dg002.ci está excluído (E)" in r.json()["detail"]["message"]

    r = await client.post("/api/vinculos/manual", json=corpo(ativo, ext="MLB999"))
    assert (r.status_code, r.json()["detail"]["code"]) == (404, "anuncio_nao_encontrado")

    bling = await _conta(db, dono, IntegrationPlatform.BLING)
    r = await client.post("/api/vinculos/manual", json=corpo(ativo, integration=bling))
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "conta_bling")

    # Fora da cerca da equipe: 404, como se a conta não existisse.
    db.add(StoreInfo(user_id=dono.id, platform="mercadolivre", account_name="outra",
                     sales_team=101, integration_id=None))
    await db.commit()
    vendedor = await make_user(permissions=PERM)
    vendedor.sales_teams = [101]
    await db.commit()
    auth_as(vendedor)
    r = await client.post("/api/vinculos/manual", json=corpo(ativo))
    assert (r.status_code, r.json()["detail"]["code"]) == (404, "conta_nao_encontrada")

    sem = await make_user(permissions={"produtos": {"view": True}})
    auth_as(sem)
    r = await client.post("/api/vinculos/manual", json=corpo(ativo))
    assert r.status_code == 403
    r = await client.post("/api/vinculos/manual/desfazer", json={
        "integration_id": str(integ.id), "external_id": "MLB10"})
    assert r.status_code == 403

    assert await _links(db, integ) == []
    assert loja.envios == []


# --------------------------------------------------------------------------- itens 2, 3, 4


@pytest.mark.asyncio
async def test_move_o_registro_do_excluido_e_desfazer_volta_a_ele_enviando_zero(
    db: AsyncSession, client, pessoa, lojas
):
    """Item 2: o registro de produto excluído é MOVIDO (mesmo id) para o produto escolhido, que
    recebe o estoque na hora. Item 4: desfeito, volta ao excluído (automático) e envia 0."""
    loja, _ = lojas
    integ = await _conta(db, pessoa, IntegrationPlatform.ML)
    velho = await _produto(db, pessoa, "dg053.sp", situacao="E")
    novo = await _produto(db, pessoa, "dg053.ci", stock=9)
    link = await _vinculo(db, pessoa, integ, velho, "MLB7", "V1", sku="dg053.sp", stock=4)
    await _variacao(db, integ, "MLB7", "V1", sku_loja="dg053.sp", titulo="Celular")

    r = await client.post("/api/vinculos/manual", json={
        "integration_id": str(integ.id), "external_id": "MLB7", "variation_id": "V1",
        "product_id": str(novo.id)})
    assert r.status_code == 200, r.text
    v = r.json()["vinculo"]
    assert r.json()["acao"] == "movido"
    assert v["id"] == str(link.id)
    assert (v["product_id"], v["origem"]) == (str(novo.id), "manual")
    assert v["auto_anterior_product_id"] == str(velho.id)
    assert v["auto_anterior_sku"] == "dg053.sp"
    assert r.json()["envio"]["enviado"] == 9
    # O ML do vínculo manual vai sem a conferência de SKU (não volta `sku_trocado`).
    assert loja.envios[-1] == {"external_id": "MLB7", "variation_id": "V1", "qty": 9,
                               "force": True}

    r = await client.post("/api/vinculos/manual/desfazer", json={
        "integration_id": str(integ.id), "external_id": "MLB7", "variation_id": "V1"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["acao"] == "voltou_ao_excluido"
    assert d["situacao"] == "Sem vínculo"
    assert d["desfeito_a_mao"] is False
    assert d["vinculo"]["id"] == str(link.id)
    assert (d["vinculo"]["product_id"], d["vinculo"]["origem"]) == (str(velho.id), "automatico")
    assert d["envio"]["enviado"] == 0
    assert loja.envios[-1]["qty"] == 0 and loja.envios[-1]["force"] is True
    assert "Flex" in d["aviso"]
    [salvo] = await _links(db, integ)
    assert (salvo.id, salvo.product_id, salvo.auto_anterior_product_id) == (link.id, velho.id, None)
    assert await _desfeitos(db, integ) == []


@pytest.mark.asyncio
async def test_desfazer_manual_sem_automatico_de_antes_apaga(
    db: AsyncSession, client, pessoa, lojas
):
    """Item 4: sem automático de antes, desfazer apaga (sem marca) e o anúncio fica com o último
    número enviado. Shopee sem modelo: a variação vazia vira '0' (P-103). Magalu: a lista não
    recria o vínculo apagado."""
    loja, _ = lojas
    integ = await _conta(db, pessoa, IntegrationPlatform.SHOPEE)
    p = await _produto(db, pessoa, "i234.sa", stock=6)
    await _variacao(db, integ, "58260275591", "0", sku_loja="i234", estoque_loja=2)

    r = await client.post("/api/vinculos/manual", json={
        "integration_id": str(integ.id), "external_id": "58260275591", "product_id": str(p.id)})
    assert r.status_code == 200, r.text
    assert r.json()["vinculo"]["variation_id"] == "0"
    assert r.json()["vinculo"]["origem"] == "manual"
    assert loja.envios[-1] == {"external_id": "58260275591", "variation_id": "0", "qty": 6,
                               "force": True}

    r = await client.post("/api/vinculos/manual/desfazer", json={
        "integration_id": str(integ.id), "external_id": "58260275591", "variation_id": "0"})
    d = r.json()
    assert (d["acao"], d["situacao"], d["desfeito_a_mao"]) == ("apagado", "Sem vínculo", False)
    assert d["estoque_no_anuncio"] == 6
    assert "último estoque enviado (6)" in d["aviso"]
    assert await _links(db, integ) == []
    assert await _desfeitos(db, integ) == []
    assert len(loja.envios) == 1  # desfazer que apaga não envia nada

    # De novo: nada a desfazer.
    r = await client.post("/api/vinculos/manual/desfazer", json={
        "integration_id": str(integ.id), "external_id": "58260275591"})
    assert r.json()["acao"] == "ja_sem_vinculo"

    # Magalu: o `listings.product_id` do vínculo apagado sai (senão a promoção o recriaria).
    mg = await _conta(db, pessoa, IntegrationPlatform.MAGALU)
    a006 = await _produto(db, pessoa, "a006", stock=3)
    await _vinculo(db, pessoa, mg, a006, "a006-2", origem="manual")
    lst = Listing(user_id=pessoa.id, integration_id=mg.id, platform=IntegrationPlatform.MAGALU,
                  external_id="a006-2", sku="a006", title="a006", product_id=a006.id,
                  raw_data={"status": "PUBLISHED"})
    db.add(lst)
    await db.commit()
    r = await client.post("/api/vinculos/manual/desfazer", json={
        "integration_id": str(mg.id), "external_id": "a006-2"})
    assert r.json()["acao"] == "apagado"
    assert await listings_import._create_product_links_for_matched(db) == 0
    await db.commit()
    assert await _links(db, mg) == []
    await db.refresh(lst)
    assert lst.product_id is None


@pytest.mark.asyncio
async def test_desfazer_o_automatico_marca_a_chave_e_nenhum_automatico_a_refaz(
    db: AsyncSession, client, pessoa, lojas
):
    """Item 4 + 5: vínculo automático (ou manual com automático de produto ativo) desfeito → a
    chave fica marcada; Vincular e a promoção da lista não a refazem. Item 3: escolhido de novo o
    produto do automático, a origem volta a "automatico" e a marca sai."""
    integ = await _conta(db, pessoa, IntegrationPlatform.SHOPEE)
    p = await _produto(db, pessoa, "a017.cd", stock=5)
    await _vinculo(db, pessoa, integ, p, "500", "7")

    r = await client.post("/api/vinculos/manual/desfazer", json={
        "integration_id": str(integ.id), "external_id": "500", "variation_id": "7"})
    d = r.json()
    assert (d["acao"], d["desfeito_a_mao"]) == ("desfeito_a_mao", True)
    assert d["aviso"].startswith("Para voltar, marque o produto de novo.")
    [marca] = await _desfeitos(db, integ)
    assert (marca.external_id, marca.variation_id, marca.auto_anterior_product_id) == (
        "500", "7", p.id
    )
    assert marca.desfeito_por == pessoa.id

    job = await _job(db, pessoa)
    stats = await auto_link._link_via_listings(
        db, job.id, integ,
        _lista({"external_id": "500", "variation_id": "7", "sku": "a017.cd", "status": "active"}),
        IntegrationPlatform.SHOPEE, repoint=True,
    )
    assert (stats["created"], stats["desfeito_a_mao"]) == (0, 1)
    db.add(Listing(user_id=pessoa.id, integration_id=integ.id, platform=IntegrationPlatform.SHOPEE,
                   external_id="500_7", sku="a017.cd", title="a017", product_id=p.id,
                   raw_data={}))
    await db.commit()
    assert await listings_import._create_product_links_for_matched(db) == 0
    await db.commit()
    assert await _links(db, integ) == []

    r = await client.post("/api/vinculos/manual", json={
        "integration_id": str(integ.id), "external_id": "500", "variation_id": "7",
        "product_id": str(p.id)})
    assert r.status_code == 200, r.text
    v = r.json()["vinculo"]
    assert (r.json()["acao"], v["origem"], v["auto_anterior_product_id"]) == (
        "criado", "automatico", None
    )
    assert await _desfeitos(db, integ) == []


@pytest.mark.asyncio
async def test_reescolher_o_produto_do_automatico_volta_a_automatico(
    db: AsyncSession, client, pessoa, lojas
):
    """Item 3: automático em P → manual em X guarda P; escolhido P de novo, volta a automático.
    Desfazer o manual cujo automático é ativo apaga e marca a chave."""
    integ = await _conta(db, pessoa, IntegrationPlatform.ML)
    p = await _produto(db, pessoa, "z0215", stock=6)
    x = await _produto(db, pessoa, "dg025.ra", stock=2)
    link = await _vinculo(db, pessoa, integ, p, "MLB46")

    async def escolher(prod):
        r = await client.post("/api/vinculos/manual", json={
            "integration_id": str(integ.id), "external_id": "MLB46", "product_id": str(prod.id)})
        assert r.status_code == 200, r.text
        return r.json()["vinculo"]

    v = await escolher(x)
    assert (v["id"], v["origem"], v["auto_anterior_product_id"]) == (
        str(link.id), "manual", str(p.id)
    )
    v = await escolher(p)
    assert (v["id"], v["origem"], v["auto_anterior_product_id"]) == (
        str(link.id), "automatico", None
    )
    v = await escolher(x)
    r = await client.post("/api/vinculos/manual/desfazer", json={
        "integration_id": str(integ.id), "external_id": "MLB46"})
    assert r.json()["acao"] == "desfeito_a_mao"
    [marca] = await _desfeitos(db, integ)
    assert (marca.auto_anterior_product_id, marca.ultimo_product_id) == (p.id, x.id)


@pytest.mark.asyncio
async def test_shopee_com_variacoes_nao_lidas_recusa_sem_variacao(
    db: AsyncSession, client, pessoa, lojas
):
    integ = await _conta(db, pessoa, IntegrationPlatform.SHOPEE)
    p = await _produto(db, pessoa, "b001.kit5")
    await _variacao(db, integ, "23893944957", None, variacoes_nao_lidas=True)
    r = await client.post("/api/vinculos/manual", json={
        "integration_id": str(integ.id), "external_id": "23893944957", "product_id": str(p.id)})
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "variacoes_nao_lidas")
    assert await _links(db, integ) == []


# --------------------------------------------------------------------------- item 5: guardas


@pytest.mark.asyncio
async def test_vincular_nao_move_manual_nem_cria_desfeito_ml_tiktok_amazon(
    db: AsyncSession, make_user, monkeypatch
):
    """Item 5: o automático (Vincular/10h/Atualizar) não move vínculo manual e não refaz chave
    desfeita à mão — ML, TikTok e Amazon (a Shopee e a Magalu estão nos testes acima). O SKU lido
    continua sendo guardado."""
    from app.services.marketplaces import amazon as amazon_mod
    from app.services.marketplaces import tiktok as tt_mod

    user = await make_user()
    job = await _job(db, user)
    x = await _produto(db, user, "x.manual")
    await _produto(db, user, "y.loja")  # o SKU da loja agora é de outro produto

    ml = await _conta(db, user, IntegrationPlatform.ML)
    await _vinculo(db, user, ml, x, "MLB1", sku="x.manual", origem="manual")
    db.add(VinculoDesfeito(integration_id=ml.id, platform=IntegrationPlatform.ML,
                           external_id="MLB2", variation_id=None))
    await db.commit()
    stats = await auto_link._link_via_listings(
        db, job.id, ml,
        _lista({"external_id": "MLB1", "sku": "y.loja", "status": "active"},
               {"external_id": "MLB2", "sku": "y.loja", "status": "active"}),
        IntegrationPlatform.ML, repoint=True,
    )
    assert (stats["repointed"], stats["manual_mantido"]) == (0, 1)
    assert (stats["created"], stats["desfeito_a_mao"]) == (0, 1)
    [link] = await _links(db, ml)
    assert (link.product_id, link.external_sku, link.origem) == (x.id, "y.loja", "manual")

    tt = await _conta(db, user, IntegrationPlatform.TIKTOK)
    await _vinculo(db, user, tt, x, "TT1", "SK1", origem="manual")
    db.add(VinculoDesfeito(integration_id=tt.id, platform=IntegrationPlatform.TIKTOK,
                           external_id="TT1", variation_id="SK2"))
    await db.commit()

    async def _busca(self, **kw):  # noqa: ANN001
        return ([{"product_id": "TT1", "title": "t", "skus": [
            {"id": "SK1", "seller_sku": "y.loja", "stock": 1},
            {"id": "SK2", "seller_sku": "y.loja", "stock": 1}]}], None)

    monkeypatch.setattr(tt_mod.TikTokClient, "search_products", _busca)
    stats = await auto_link._link_tiktok_integration(db, job.id, tt)
    assert (stats["repointed"], stats["manual_mantido"]) == (0, 1)
    assert (stats["created"], stats["desfeito_a_mao"]) == (0, 1)
    [link] = await _links(db, tt)
    assert link.product_id == x.id

    az = await _conta(db, user, IntegrationPlatform.AMAZON)
    await _vinculo(db, user, az, x, "sku-a", "B0A", origem="manual")
    db.add(VinculoDesfeito(integration_id=az.id, platform=IntegrationPlatform.AMAZON,
                           external_id="sku-b", variation_id="B0B"))
    await db.commit()

    async def _relatorio(self, **kw):  # noqa: ANN001
        for ext, asin in (("sku-a", "B0A"), ("sku-b", "B0B")):
            yield {"external_id": ext, "variation_id": asin, "sku": "y.loja", "status": "active"}

    monkeypatch.setattr(amazon_mod.AmazonClient, "list_listings", _relatorio)
    stats = await auto_link._link_amazon_integration(db, job.id, az)
    assert (stats["repointed"], stats["manual_mantido"]) == (0, 1)
    assert (stats["created"], stats["desfeito_a_mao"]) == (0, 1)
    [link] = await _links(db, az)
    assert link.product_id == x.id


@pytest.mark.asyncio
async def test_envio_do_ml_nao_move_manual(db: AsyncSession, make_user, lojas):
    """Item 5: o envio do ML (`_tratar_sku_trocado`) não muda o produto do vínculo manual; o envio
    normal nem pede a conferência de SKU para ele, e o automático continua pedindo."""
    loja, _ = lojas
    user = await make_user()
    ml = await _conta(db, user, IntegrationPlatform.ML)
    x = await _produto(db, user, "x.manual", stock=4)
    y = await _produto(db, user, "y.loja", stock=8)
    manual = await _vinculo(db, user, ml, x, "MLB1", sku="y.loja", origem="manual")
    auto = await _vinculo(db, user, ml, x, "MLB2", sku="x.manual")

    orch = SyncOrchestrator(db, user_id=user.id, force=True)
    await orch.run([x])
    por_anuncio = {e["external_id"]: e for e in loja.envios}
    assert "sku_esperado" not in por_anuncio["MLB1"]
    assert por_anuncio["MLB2"]["sku_esperado"] == "x.manual"

    trocado = SyncResult(status=SyncStatus.REQUIRES_REVIEW, error_code="sku_trocado",
                         payload={"sku_atual": "y.loja"})
    r = await orch._tratar_sku_trocado(loja, x, manual, 4, trocado, None)
    assert manual.product_id == x.id
    assert loja.envios[-1]["qty"] == 4
    assert r.error_code == "sku_divergente" and "vínculo manual" in r.error_detail
    r = await orch._tratar_sku_trocado(loja, x, auto, 4, trocado, None)
    assert auto.product_id == y.id  # o automático continua mudando (regra de hoje)
    await db.rollback()  # as mudanças de memória do teste direto não vão ao banco


@pytest.mark.asyncio
async def test_recarregar_nao_move_manual(db: AsyncSession, make_user, monkeypatch):
    """Item 5: o Recarregar do produto (`link_reconcile`) pula o vínculo manual — nem lê o
    anúncio."""
    user = await make_user(role=UserRole.ADMIN)
    ml = await _conta(db, user, IntegrationPlatform.ML)
    x = await _produto(db, user, "x.manual")
    y = await _produto(db, user, "y.loja")
    manual = await _vinculo(db, user, ml, x, "MLB1", sku="y.loja", origem="manual")

    def _nao_chama(*a, **k):  # noqa: ANN002, ANN003
        raise AssertionError("o Recarregar não deveria ler o anúncio do vínculo manual")

    monkeypatch.setattr(link_reconcile, "client_for", _nao_chama)
    rep = await link_reconcile.reconcile_product_links(db, user=user, product=y)
    assert (rep.moves, rep.manuais, rep.checked) == ([], 1, 0)
    await db.refresh(manual)
    assert manual.product_id == x.id


@pytest.mark.asyncio
async def test_sincronizar_anuncio_respeita_manual_e_desfeito(
    db: AsyncSession, make_user, monkeypatch
):
    """`Sincronizar anúncio` (anuncio_lookup.vincular_anuncio) também move, cria e apaga vínculo:
    não move nem apaga o manual e não recria chave desfeita à mão."""
    user = await make_user(role=UserRole.ADMIN)
    sp = await _conta(db, user, IntegrationPlatform.SHOPEE)
    x = await _produto(db, user, "x.manual")
    y = await _produto(db, user, "y.loja")
    manual = await _vinculo(db, user, sp, x, "900", "1", sku="y.loja", origem="manual")
    zumbi = await _vinculo(db, user, sp, x, "900", "9", origem="manual")
    db.add(VinculoDesfeito(integration_id=sp.id, platform=IntegrationPlatform.SHOPEE,
                           external_id="900", variation_id="2"))
    await db.commit()

    # M-342: o vincular_anuncio passa `_itens` (o item lido, para a marca de catálogo do ML).
    async def _lookup(session, user, *, external_id, integration_id, _itens=None):  # noqa: ANN001
        return {
            "encontrado": True, "external_id": "900", "integration_id": str(sp.id),
            "titulo": "t", "origem": "marketplace",
            "variacoes": [
                {"estado": "trocado", "product_id": str(y.id), "link_id": str(manual.id),
                 "variation_id": "1", "sku": "y.loja", "sku_anterior": "x.manual"},
                {"estado": "pronto", "product_id": str(y.id), "variation_id": "2",
                 "sku": "y.loja"},
            ],
        }

    monkeypatch.setattr(anuncio_lookup, "lookup_anuncio", _lookup)
    r = await anuncio_lookup.vincular_anuncio(db, user, external_id="900", integration_id=sp.id)
    assert (r["criados"], r["movidos"], r["removidos"]) == (0, 0, 0)
    links = {(lk.variation_id, lk.product_id) for lk in await _links(db, sp)}
    assert links == {("1", x.id), ("9", x.id)}
    assert zumbi.id in {lk.id for lk in await _links(db, sp)}


# --------------------------------------------------------------------------- Carrefour (revisão)


def _carrefour_de_verdade(monkeypatch, bling):
    """O `client_for` do orquestrador devolve o `CarrefourClient` DE VERDADE: o `update_stock`
    dele só grava a fila do Carrefour no banco (`enqueue_offer_write`); quem manda é o worker, que
    o teste não roda. Qualquer HTTP quebra o teste: nenhum marketplace é chamado."""
    import httpx

    from app.services.marketplaces.carrefour import CarrefourClient

    def _client_for(platform, creds, on_token_refresh=None, integration_id=None):  # noqa: ANN001
        if platform == IntegrationPlatform.BLING:
            return bling
        assert platform == IntegrationPlatform.CARREFOUR
        return CarrefourClient(creds, on_token_refresh, integration_id=integration_id)

    enviar = httpx.AsyncClient.send

    async def _sem_http(self, request, **kw):  # noqa: ANN001
        # Só o cliente de teste da própria API (http://test) passa.
        if request.url.host != "test":
            raise AssertionError(f"chamou a loja: {request.url}")
        return await enviar(self, request, **kw)

    monkeypatch.setattr("app.services.sync_orchestrator.client_for", _client_for)
    monkeypatch.setattr(httpx.AsyncClient, "send", _sem_http)


async def _conta_carrefour(db, user) -> Integration:
    from app.services.carrefour_offer_write import STOCK_SCOPE

    integ = Integration(
        user_id=user.id,
        platform=IntegrationPlatform.CARREFOUR,
        name=f"carrefour-{uuid.uuid4().hex[:6]}",
        credentials=encrypt_json({"api_key": "k", "shop_id": 1, STOCK_SCOPE: True}),
    )
    db.add(integ)
    await db.commit()
    await db.refresh(integ)
    return integ


async def _fila_carrefour(db, integ) -> dict[str, tuple]:
    from app.models.carrefour_offer_write import CarrefourOfferWrite

    rows = (
        await db.execute(
            select(CarrefourOfferWrite)
            .where(CarrefourOfferWrite.integration_id == integ.id)
            .execution_options(populate_existing=True)
        )
    ).scalars().all()
    return {r.offer_id: (r.sku, r.requested_stock, r.status, r.link_id) for r in rows}


@pytest.mark.asyncio
async def test_carrefour_manual_de_sku_diferente_recebe_estoque(
    db: AsyncSession, client, pessoa, monkeypatch
):
    """Revisão da M-158: o vínculo manual existe para o SKU diferente, e o envio do Carrefour
    exigia `external_sku == products.sku` (`_source_valid`, `carrefour_sku_mismatch` e o
    recálculo do lote) — todo envio voltava "requires_review" com o motivo do Bling e o estoque
    nunca chegava. Agora o manual entra na fila com o SKU DA OFERTA (o `shop_sku`, pelo qual a
    carga e a OF22 acham a oferta) e o recálculo do lote devolve o número; o automático de SKU
    diferente segue recusado como hoje."""
    from app.services import carrefour_offer_write as fila
    from app.services.carrefour_stock_source import refresh_carrefour_stock_target

    bling = _Bling({880: 37, 881: 9})
    _carrefour_de_verdade(monkeypatch, bling)
    cf = await _conta_carrefour(db, pessoa)
    bling_integ = await _conta(db, pessoa, IntegrationPlatform.BLING, "bling")
    dg088 = await _produto(db, pessoa, "dg088.ci", stock=30, bling_id=880)
    a001 = await _produto(db, pessoa, "a001.ci", stock=9, bling_id=881)
    await _vinculo(db, pessoa, bling_integ, dg088, "880", stock=30)
    await _vinculo(db, pessoa, bling_integ, a001, "881", stock=9)
    # Oferta 555 lida pela rotina das 02h/14h, SKU da loja "dg088-ci", sem produto.
    db.add(Listing(user_id=pessoa.id, integration_id=cf.id, platform=IntegrationPlatform.CARREFOUR,
                   external_id="555", sku="dg088-ci", title="Celular dg088", raw_data={}))
    # Oferta 556 com vínculo AUTOMÁTICO que funciona hoje (SKU da oferta = SKU do produto).
    db.add(Listing(user_id=pessoa.id, integration_id=cf.id, platform=IntegrationPlatform.CARREFOUR,
                   external_id="556", sku="a001.ci", title="Mala a001", raw_data={}))
    auto_556 = await _vinculo(db, pessoa, cf, a001, "556", sku="a001.ci", stock=9)

    # 1) O exemplo da revisão: a pessoa liga a oferta 555 ao dg088.ci.
    r = await client.post("/api/vinculos/manual", json={
        "integration_id": str(cf.id), "external_id": "555", "variation_id": None,
        "product_id": str(dg088.id)})
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["vinculo"]["origem"], body["vinculo"]["external_sku"]) == ("manual", "dg088-ci")
    # Na fila do Carrefour (o worker manda e confere) — não o "precisa de vínculo no Bling".
    assert body["envio"]["error_code"] == "carrefour_write_pending", body["envio"]
    assert bling.lidos == [880]
    link_555 = uuid.UUID(body["vinculo"]["id"])
    assert (await _fila_carrefour(db, cf))["555"] == ("dg088-ci", 37, "queued", link_555)

    # 2) O pior caso da revisão: mover pela rota manual o automático que funcionava (556, SKU da
    # oferta a001.ci) para o dg088.ci — o SKU do vínculo segue o da oferta e o estoque segue indo.
    r = await client.post("/api/vinculos/manual", json={
        "integration_id": str(cf.id), "external_id": "556", "variation_id": None,
        "product_id": str(dg088.id)})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["acao"] == "movido" and body["vinculo"]["id"] == str(auto_556.id)
    assert (body["vinculo"]["origem"], body["vinculo"]["external_sku"]) == ("manual", "a001.ci")
    assert body["envio"]["error_code"] == "carrefour_write_pending", body["envio"]
    assert (await _fila_carrefour(db, cf))["556"][:3] == ("a001.ci", 37, "queued")

    # 3) O recálculo do lote (o worker relê o Bling antes de mandar) também aceita o manual:
    # devolve o número, não None; e a conferência da origem antes da carga passa.
    async def _get_produto(self, ident):  # noqa: ANN001
        assert int(ident) == 880
        return {"id": 880, "codigo": "dg088.ci", "situacao": "A",
                "estoque": {"saldoVirtualTotal": 41}}

    async def _cliente_bling(self, integration):  # noqa: ANN001
        return BlingClient({})

    monkeypatch.setattr(BlingClient, "get_product", _get_produto)
    monkeypatch.setattr(SyncOrchestrator, "_client", _cliente_bling)
    for link_id in (link_555, auto_556.id):
        assert await refresh_carrefour_stock_target(link_id) == 41
        manual = await db.get(ProductLink, link_id, populate_existing=True)
        assert await fila._source_valid(db, manual) is True

    # 4) O automático de SKU diferente do produto segue recusado, como hoje.
    torto = await _vinculo(db, pessoa, cf, dg088, "557", sku="zz.loja")
    res = await fila.enqueue_offer_write(integration_id=cf.id, link=torto, qty=3)
    assert res.error_code == "carrefour_bling_source_required"
    assert await fila._source_valid(db, torto) is False
    assert await refresh_carrefour_stock_target(torto.id) is None
    assert "557" not in await _fila_carrefour(db, cf)


# --------------------------------------------------------- M-616: produto excluído no cadastro


def _cadastro_do_erp(monkeypatch, *excluidos: str, vivos: tuple[str, ...] = ()):
    """O cadastro do ERP que a M-616 lê (o CSV de produtos): estes códigos "deleted"."""
    from app.services import produto_excluido_copia
    from app.services.pricing import linhas_do_cadastro_leitura as leitura

    def _no_erp(sku: str, situacao: str):
        return leitura.ProdutoErp(sku=sku, nome=sku, tipo="simple", situacao=situacao)

    async def _cadastro() -> list:
        return [
            *(_no_erp(s, "deleted") for s in excluidos),
            *(_no_erp(s, "active") for s in vivos),
        ]

    produto_excluido_copia.limpar_cache()
    monkeypatch.setattr(produto_excluido_copia, "_cadastro", _cadastro)


@pytest.fixture
def releituras(monkeypatch):
    """O ERP de mentira que recebe o pedido de releitura da cópia da aba Anúncios."""
    import httpx

    from app.services import vinculo_manual

    pedidos: list[str] = []

    def _erp(request: httpx.Request) -> httpx.Response:
        pedidos.append(f"{request.method} {request.url.path} {request.headers.get('x-erp-actor')}")
        return httpx.Response(202, json={"pedido_id": 1})

    monkeypatch.setattr(vinculo_manual, "_TRANSPORTE_ERP", httpx.MockTransport(_erp))
    return pedidos


@pytest.mark.asyncio
async def test_m616_simular_lista_o_que_aconteceria_e_nao_muda_nada(
    db: AsyncSession, make_user, lojas, releituras
):
    """Itens 1 e 3: a simulação (a janela da lixeira, antes de excluir) lista cada anúncio dos
    códigos EXATOS (outra tag é outro produto; o vínculo do Bling não entra), sem enviar nem
    gravar."""
    from app.services import vinculo_manual

    loja, _ = lojas
    dono = await make_user()
    shopee = await _conta(db, dono, IntegrationPlatform.SHOPEE, "atlas")
    ml = await _conta(db, dono, IntegrationPlatform.ML, "fiore")
    bling = await _conta(db, dono, IntegrationPlatform.BLING, "bling")
    p = await _produto(db, dono, "z2828.pi", stock=1)
    outra_tag = await _produto(db, dono, "z2828.sp", stock=1)
    await _vinculo(db, dono, shopee, p, "700", "1", stock=1)
    await _variacao(
        db, shopee, "700", "1", sku_loja="z2828.pi", estoque_loja=1, status_loja="NORMAL"
    )
    await _vinculo(db, dono, ml, p, "MLB9", None, stock=0)
    await _vinculo(db, dono, bling, p, "111", None, stock=1)
    await _vinculo(db, dono, shopee, outra_tag, "701", "1", stock=4)

    r = await vinculo_manual.desfazer_por_produtos(db, [" Z2828.PI "])
    assert (r["situacao"], r["total"], r["com_estoque"]) == ("simulado", 2, 1)
    por_anuncio = {a["anuncio"]: a for a in r["anuncios"]}
    assert set(por_anuncio) == {"700", "MLB9"}
    a = por_anuncio["700"]
    assert (a["plataforma"], a["conta"], a["variacao"], a["sku_loja"], a["codigo_produto"]) == (
        "shopee", shopee.name, "1", "z2828.pi", "z2828.pi"
    )
    assert (a["situacao_loja"], a["origem"], a["estoque"], a["acao"], a["resultado"]) == (
        "NORMAL", "automatico", 1, "zerar_e_desfazer", "simulado"
    )
    assert por_anuncio["MLB9"]["acao"] == "desfazer"
    assert loja.envios == [] and releituras == []
    assert len(await _links(db, shopee)) == 2 and await _desfeitos(db, shopee) == []


@pytest.mark.asyncio
async def test_m616_gravar_zera_antes_desfaz_marca_e_o_automatico_nao_religa(
    db: AsyncSession, make_user, lojas, releituras, monkeypatch
):
    """Itens 2, 5, 6 e 8: o anúncio com estoque recebe 0 antes; todo vínculo (automático ou manual,
    com estoque ou sem) é apagado e a chave fica marcada; o do Bling fica; a cópia da aba é pedida;
    e o automático (Vincular e a lista) não liga mais nada a esse código."""
    from app.services import vinculo_manual

    loja, _ = lojas
    dono = await make_user()
    shopee = await _conta(db, dono, IntegrationPlatform.SHOPEE, "atlas")
    ml = await _conta(db, dono, IntegrationPlatform.ML, "fiore")
    bling = await _conta(db, dono, IntegrationPlatform.BLING, "bling")
    p = await _produto(db, dono, "z2828.pi", stock=7)  # o DaVinci ainda acha que tem 7
    com_estoque = await _vinculo(db, dono, shopee, p, "700", "1", stock=1)
    await _vinculo(db, dono, shopee, p, "701", "1", stock=0)
    await _vinculo(db, dono, ml, p, "MLB9", None, sku="outro-sku", stock=2, origem="manual")
    await _vinculo(db, dono, bling, p, "111", None, stock=1)
    _cadastro_do_erp(monkeypatch, "z2828.pi")

    r = await vinculo_manual.desfazer_por_produtos(db, ["z2828.pi"], simular=False)
    assert (r["situacao"], r["total"], r["desfeitos"], r["zerados"], r["falharam"]) == (
        "feito", 3, 3, 2, 0
    )
    # Só os dois com estoque receberam envio, e o número foi 0 (não os 7 do produto), sem a
    # conferência de SKU do ML.
    assert sorted((e["external_id"], e["qty"], e["force"]) for e in loja.envios) == [
        ("700", 0, True), ("MLB9", 0, True)
    ]
    assert all("sku_esperado" not in e for e in loja.envios)
    assert await _links(db, shopee) == [] and await _links(db, ml) == []
    assert len(await _links(db, bling)) == 1
    marcas = {(m.external_id, m.variation_id): m for m in await _desfeitos(db, shopee)}
    assert set(marcas) == {("700", "1"), ("701", "1")}
    assert marcas[("700", "1")].auto_anterior_product_id == p.id
    assert marcas[("700", "1")].ultimo_product_id == p.id
    assert marcas[("700", "1")].desfeito_por is None
    [manual] = await _desfeitos(db, ml)  # manual sem automático de antes: marcado também
    assert (manual.external_id, manual.auto_anterior_product_id) == ("MLB9", None)
    assert releituras == ["POST /api/erp-local/anuncios/releitura vinculos"]
    assert com_estoque.id not in {link.id for link in await _links(db, shopee)}

    # Item 6: nem a chave marcada nem um anúncio NOVO com esse SKU são ligados pelo automático.
    job = await _job(db, dono)
    stats = await auto_link._link_via_listings(
        db, job.id, shopee,
        _lista(
            {"external_id": "700", "variation_id": "1", "sku": "z2828.pi", "status": "active"},
            {"external_id": "999", "variation_id": "1", "sku": "z2828.pi", "status": "active"},
        ),
        IntegrationPlatform.SHOPEE, repoint=True,
    )
    assert stats["created"] == 0
    db.add(Listing(user_id=dono.id, integration_id=ml.id, platform=IntegrationPlatform.ML,
                   external_id="MLB77", sku="z2828.pi", title="z", raw_data={}))
    await db.commit()
    assert await listings_import._link_by_sku(db) == 0
    await db.commit()
    assert await _links(db, shopee) == []

    # Rodar de novo não acha o que fazer.
    de_novo = await vinculo_manual.desfazer_por_produtos(db, ["z2828.pi"], simular=False)
    assert (de_novo["situacao"], de_novo["total"]) == ("nada_a_fazer", 0)


@pytest.mark.asyncio
async def test_m616_gravar_so_mexe_em_codigo_excluido_e_para_sem_o_cadastro(
    db: AsyncSession, make_user, lojas, releituras, monkeypatch
):
    """Item 1: gravando, o código que não está "deleted" no cadastro volta como ignorado; sem a
    leitura do cadastro, nada muda ("erp_fora": o vigia manda de novo)."""
    from app.services import produto_excluido_copia, vinculo_manual

    loja, _ = lojas
    dono = await make_user()
    shopee = await _conta(db, dono, IntegrationPlatform.SHOPEE)
    vivo = await _produto(db, dono, "a017.cd", stock=5)
    await _vinculo(db, dono, shopee, vivo, "500", "7", stock=5)
    _cadastro_do_erp(monkeypatch, "z1.pi", vivos=("a017.cd",))

    r = await vinculo_manual.desfazer_por_produtos(db, ["a017.cd"], simular=False)
    assert (r["situacao"], r["ignorados"], r["total"]) == ("nada_a_fazer", ["a017.cd"], 0)

    async def _fora():
        return None

    produto_excluido_copia.limpar_cache()
    monkeypatch.setattr(produto_excluido_copia, "_cadastro", _fora)
    r = await vinculo_manual.desfazer_por_produtos(db, ["a017.cd"], simular=False)
    assert r["situacao"] == "erp_fora"
    assert len(await _links(db, shopee)) == 1 and loja.envios == [] and releituras == []


@pytest.mark.asyncio
async def test_m616_sku_da_loja_de_outro_produto_ativo_vai_para_ele_sem_zero_e_sem_marca(
    db: AsyncSession, make_user, lojas, releituras, monkeypatch
):
    """Item 2, a exceção (hoje Shopee Atlas 23699437869 e mega 58258420898: vinculados ao z2815 com
    SKU z2831): o vínculo vai na hora para o produto do SKU da loja e recebe o estoque DELE."""
    from app.services import vinculo_manual

    loja, _ = lojas
    dono = await make_user()
    shopee = await _conta(db, dono, IntegrationPlatform.SHOPEE, "atlas")
    velho = await _produto(db, dono, "z2815", stock=0)
    novo = await _produto(db, dono, "z2831", stock=2)
    link = await _vinculo(db, dono, shopee, velho, "23699437869", "1", sku="z2831", stock=2)
    _cadastro_do_erp(monkeypatch, "z2815", vivos=("z2831",))

    r = await vinculo_manual.desfazer_por_produtos(db, ["z2815"], simular=False)
    [a] = r["anuncios"]
    assert (a["acao"], a["vai_para"], a["resultado"]) == ("revincular", "z2831", "revinculado")
    assert (r["situacao"], r["revinculados"], r["desfeitos"]) == ("feito", 1, 0)
    [ficou] = await _links(db, shopee)
    assert (ficou.id, ficou.product_id, ficou.origem) == (link.id, novo.id, "automatico")
    assert await _desfeitos(db, shopee) == []
    assert [(e["external_id"], e["qty"]) for e in loja.envios] == [("23699437869", 2)]
    assert len(releituras) == 1


@pytest.mark.asyncio
async def test_m616_loja_que_recusa_o_zero_fica_com_o_vinculo_e_o_motivo(
    db: AsyncSession, make_user, lojas, releituras, monkeypatch
):
    """Item 2: se a loja recusar o 0 (ex.: ML em revisão), o vínculo fica e volta "falhou"; os
    outros seguem. Vínculo de anúncio morto e conta arquivada: desfeitos sem envio."""
    from app.services import vinculo_manual

    loja, _ = lojas
    dono = await make_user()
    ml = await _conta(db, dono, IntegrationPlatform.ML, "atlas")
    arquivada = await _conta(db, dono, IntegrationPlatform.SHOPEE, "parada")
    arquivada.archived_at = datetime.now(UTC)
    await db.commit()
    p = await _produto(db, dono, "b027.10", stock=0)
    recusado = await _vinculo(db, dono, ml, p, "MLB1", None, stock=3)
    await _vinculo(db, dono, ml, p, "MLB2", None, stock=4)
    await _vinculo(db, dono, ml, p, "MLB3", None, stock=5, morto_desde=datetime.now(UTC))
    await _vinculo(db, dono, arquivada, p, "800", "1", stock=6)
    _cadastro_do_erp(monkeypatch, "b027.10")

    certo = loja.update_stock

    async def _update_stock(link, qty, **kw):
        if link.external_id == "MLB1":
            return SyncResult(
                status=SyncStatus.FATAL, error_code="under_review", error_detail="em revisão"
            )
        return await certo(link, qty, **kw)

    monkeypatch.setattr(loja, "update_stock", _update_stock)
    r = await vinculo_manual.desfazer_por_produtos(db, ["b027.10"], simular=False)
    assert (r["situacao"], r["desfeitos"], r["zerados"], r["falharam"]) == ("parcial", 3, 1, 1)
    falhou = next(a for a in r["anuncios"] if a["anuncio"] == "MLB1")
    assert falhou["resultado"] == "falhou" and "under_review" in falhou["motivo"]
    assert [link.id for link in await _links(db, ml)] == [recusado.id]
    assert {m.external_id for m in await _desfeitos(db, ml)} == {"MLB2", "MLB3"}
    assert [e["external_id"] for e in loja.envios] == ["MLB2"]  # morto e arquivada: sem envio
    assert await _links(db, arquivada) == []


@pytest.mark.asyncio
async def test_m616_rota_so_para_quem_exclui_produto_e_vale_para_todas_as_contas(
    db: AsyncSession, client, make_user, auth_as, lojas, releituras, monkeypatch
):
    """Item 4: a rota vê todas as contas (não só a equipe de quem pede) e só aceita quem pode
    excluir produto no Estoque › Produtos (a porta do ERP)."""
    from app.services import erp_acesso

    outro_dono = await make_user()
    shopee = await _conta(db, outro_dono, IntegrationPlatform.SHOPEE, "de-outra-equipe")
    p = await _produto(db, outro_dono, "z9.pi", stock=0)
    await _vinculo(db, outro_dono, shopee, p, "900", "1", stock=1)
    _cadastro_do_erp(monkeypatch, "z9.pi")

    comum = await make_user(permissions=PERM)
    auth_as(comum)
    r = await client.post("/api/vinculos/desfazer-por-produtos", json={"skus": ["z9.pi"]})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "sem_permissao"

    admin = await make_user(role=UserRole.ADMIN)
    monkeypatch.setattr(erp_acesso, "liberado", lambda u: u.id == admin.id)
    auth_as(admin)
    r = await client.post("/api/vinculos/desfazer-por-produtos", json={"skus": ["z9.pi"]})
    assert r.status_code == 200, r.text
    assert (r.json()["situacao"], r.json()["total"]) == ("simulado", 1)
    assert len(await _links(db, shopee)) == 1
    r = await client.post(
        "/api/vinculos/desfazer-por-produtos", json={"skus": ["z9.pi"], "simular": False}
    )
    assert r.status_code == 200, r.text
    assert (r.json()["situacao"], r.json()["desfeitos"]) == ("feito", 1)
    [marca] = await _desfeitos(db, shopee)
    assert marca.desfeito_por == admin.id
    assert await _links(db, shopee) == []


@pytest.mark.asyncio
async def test_m616_rede_de_seguranca_so_com_a_chave_e_a_parte_do_vigia(
    db: AsyncSession, make_user, lojas, releituras, monkeypatch
):
    """Item 7: a rede de segurança (depois da varredura das 10h) só grava com a chave ligada e
    pega todo vínculo que ainda aponta para excluído. Item 3: a parte do vigia (logo depois de
    cada exclusão) devolve o resumo, sem a lista."""
    from app.config import Settings, get_settings
    from app.services import produtos_excluidos, vinculo_manual

    assert Settings.model_fields["vinculos_rede_produto_excluido"].default is False
    dono = await make_user()
    shopee = await _conta(db, dono, IntegrationPlatform.SHOPEE)
    a = await _produto(db, dono, "zabs-01", stock=0)
    b = await _produto(db, dono, "zpp-01", stock=0)
    vivo = await _produto(db, dono, "a017.cd", stock=5)
    await _vinculo(db, dono, shopee, a, "1", "1", stock=2)
    await _vinculo(db, dono, shopee, b, "2", "1", stock=0)
    await _vinculo(db, dono, shopee, vivo, "3", "1", stock=5)
    _cadastro_do_erp(monkeypatch, "zABS-01", "zPP-01", vivos=("a017.cd",))

    assert (await vinculo_manual.rede_produto_excluido())["situacao"] == "desligada"
    simulada = await vinculo_manual.rede_produto_excluido(simular=True)
    assert (simulada["situacao"], simulada["total"], simulada["com_estoque"]) == ("simulado", 2, 1)
    assert len(await _links(db, shopee)) == 3

    r = await produtos_excluidos.vinculos(["zABS-01"])
    assert (r["situacao"], r["desfeitos"], r["falhas"]) == ("feito", 1, [])
    assert "anuncios" not in r

    monkeypatch.setattr(get_settings(), "vinculos_rede_produto_excluido", True)
    rede = await vinculo_manual.rede_produto_excluido()
    assert (rede["situacao"], rede["desfeitos"], rede["chave"]) == ("feito", 1, True)
    [ficou] = await _links(db, shopee)
    assert ficou.product_id == vivo.id


@pytest.mark.asyncio
async def test_m616_uma_gravacao_de_cada_vez_quem_chega_depois_espera_ou_volta_ocupado(
    db: AsyncSession, make_user, lojas, releituras, monkeypatch
):
    """A janela da lixeira e o vigia chegam quase juntos para o mesmo produto: a segunda gravação
    espera a primeira; se ela não termina no prazo, volta "ocupado" (o vigia manda de novo) sem
    mexer em nada. A trava é solta no fim."""
    from app.redis_client import redis
    from app.services import produtos_excluidos, vinculo_manual

    loja, _ = lojas
    dono = await make_user()
    shopee = await _conta(db, dono, IntegrationPlatform.SHOPEE)
    p = await _produto(db, dono, "z7.pi", stock=0)
    await _vinculo(db, dono, shopee, p, "70", "1", stock=1)
    _cadastro_do_erp(monkeypatch, "z7.pi")
    monkeypatch.setattr(vinculo_manual, "_TRAVA_ESPERA_S", 0.0)
    await redis.set(vinculo_manual._TRAVA, "outra-gravacao", ex=60)
    try:
        r = await vinculo_manual.desfazer_por_produtos(db, ["z7.pi"], simular=False)
        assert (r["situacao"], r["desfeitos"]) == ("ocupado", 0)
        assert len(await _links(db, shopee)) == 1 and loja.envios == []
        do_vigia = await produtos_excluidos.vinculos(["z7.pi"])
        assert produtos_excluidos._de_novo(do_vigia["situacao"]), "o lote volta ao vigia"
        # A simulação (a janela aberta) não espera ninguém.
        assert (await vinculo_manual.desfazer_por_produtos(db, ["z7.pi"]))["situacao"] == "simulado"
    finally:
        await redis.delete(vinculo_manual._TRAVA)
    r = await vinculo_manual.desfazer_por_produtos(db, ["z7.pi"], simular=False)
    assert (r["situacao"], r["desfeitos"]) == ("feito", 1)
    assert await redis.get(vinculo_manual._TRAVA) is None, "a trava foi solta"
    # Sem vínculo a desfazer, nem pega a trava.
    await redis.set(vinculo_manual._TRAVA, "outra-gravacao", ex=60)
    try:
        de_novo = await vinculo_manual.desfazer_por_produtos(db, ["z7.pi"], simular=False)
        assert de_novo["situacao"] == "nada_a_fazer"
    finally:
        await redis.delete(vinculo_manual._TRAVA)


@pytest.mark.asyncio
async def test_m619_depois_da_exclusao_faz_na_hora_o_que_o_vigia_faria(
    db: AsyncSession, client, make_user, auth_as, lojas, releituras, monkeypatch
):
    """M-619: logo depois do product.delete a janela da lixeira pede as partes do vigia na hora
    (só dos códigos já excluídos no cadastro) e recebe o que cada uma fez; os códigos ficam como
    vistos, para o vigia não mandar o mesmo lote de novo."""
    from app.redis_client import redis
    from app.services import erp_acesso, produto_excluido_copia, produtos_excluidos

    dono = await make_user()
    shopee = await _conta(db, dono, IntegrationPlatform.SHOPEE)
    p = await _produto(db, dono, "z8.pi", stock=0)
    vivo = await _produto(db, dono, "a017.cd", stock=5)
    await _vinculo(db, dono, shopee, p, "80", "1", stock=1)
    await _vinculo(db, dono, shopee, vivo, "81", "1", stock=5)
    _cadastro_do_erp(monkeypatch, "z8.pi", vivos=("a017.cd",))
    feitas: list[tuple[str, list[str]]] = []

    async def _copia(codigos):
        feitas.append(("copia_products", list(codigos)))
        return {"situacao": "simulado"}

    async def _vendas(codigos):
        feitas.append(("vendas", list(codigos)))
        return {"situacao": "acertado", "feito": {"saem": 1}}

    monkeypatch.setattr(
        produtos_excluidos,
        "PARTES",
        (
            ("copia_products", _copia),
            ("vendas", _vendas),
            ("vinculos", produtos_excluidos.vinculos),
        ),
    )
    corpo = {"skus": ["Z8.PI", "a017.cd", "nao-existe"]}

    comum = await make_user(permissions=PERM)
    auth_as(comum)
    r = await client.post("/api/vinculos/depois-da-exclusao", json=corpo)
    assert r.status_code == 403 and r.json()["detail"]["code"] == "erp_sem_acesso"

    admin = await make_user(role=UserRole.ADMIN)
    monkeypatch.setattr(erp_acesso, "liberado", lambda u: u.id == admin.id)
    auth_as(admin)
    await redis.delete(produtos_excluidos.CHAVE_VISTOS)
    await redis.sadd(produtos_excluidos.CHAVE_VISTOS, produtos_excluidos.MARCA)
    try:
        r = await client.post("/api/vinculos/depois-da-exclusao", json=corpo)
        assert r.status_code == 200, r.text
        d = r.json()
        assert (d["situacao"], d["codigos"]) == ("feito", ["Z8.PI"])
        assert feitas == [("copia_products", ["Z8.PI"]), ("vendas", ["Z8.PI"])]
        assert d["partes"]["vendas"]["situacao"] == "acertado"
        v = d["partes"]["vinculos"]
        assert (v["situacao"], v["desfeitos"], v["zerados"], v["falharam"]) == ("feito", 1, 1, 0)
        [ficou] = await _links(db, shopee)
        assert ficou.product_id == vivo.id, "o produto que não foi excluído fica como está"
        vistos = {m.decode() if isinstance(m, bytes) else m
                  for m in await redis.smembers(produtos_excluidos.CHAVE_VISTOS)}
        assert vistos == {produtos_excluidos.MARCA, "z8.pi"}

        # Nenhum dos códigos está excluído no cadastro: nada roda.
        feitas.clear()
        r = await client.post("/api/vinculos/depois-da-exclusao", json={"skus": ["a017.cd"]})
        assert (r.json()["situacao"], feitas) == ("nada", [])

        # O cadastro do ERP não respondeu: nada foi feito aqui (o vigia faz quando responder).
        async def _fora():
            return None

        produto_excluido_copia.limpar_cache()
        monkeypatch.setattr(produto_excluido_copia, "_cadastro", _fora)
        r = await client.post("/api/vinculos/depois-da-exclusao", json=corpo)
        assert (r.json()["situacao"], feitas) == ("erp_fora", [])
    finally:
        await redis.delete(produtos_excluidos.CHAVE_VISTOS)
