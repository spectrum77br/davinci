# ruff: noqa: S608 — o schema rascunho da migration é o do teste (conftest), não do usuário.
"""M-586 (07/12/2026): a caixinha "Salvado" por conta (Vendas › Contas).

Pedido do dono (Prévia 108 aprovada): "Existem duas condições de produto, novo e salvado. Preciso
que coloque uma flag salvado. Nas contas que tiverem essa flag ativa, vai exigir anúncio, seja
feito na conta, e caso não seja feito, ele vai ficar como uma pendência."

O que o servidor faz (a regra do cartão mora em apps/web/lib/cartaoVermelho.ts):
- `pricing_accounts.exige_anuncio_salvado` (migration 0587, padrão não; carga inicial de 15 contas
  Shopee); PATCH /accounts/{id} grava (no ML, o Clássico e o Premium juntos); quem edita Contas
  grava; a coluna de catálogo sai com a da base; GET /accounts e /grid mandam o campo;
- linha Salvado = todos os códigos com a Condição Salvado (`linha_salvado`);
- /grid: na linha Salvado × conta de Kit marcada (com integração), o bloco `salvado` com os
  anúncios VIVOS que casam com a linha, mesmo sem preço; [] = sem anúncio;
- a proteção ao desativar linha não conta o "sem anúncio" (no_link) da linha Salvado em conta
  desmarcada.
Só dados FALSOS; nenhuma rede.
"""

from __future__ import annotations

import importlib.util
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Base,
    CellStatus,
    FlexAnuncioEstado,
    Integration,
    IntegrationPlatform,
    LinkSyncStatus,
    PricingAccount,
    PricingOverride,
    PricingPlatform,
    PricingProduct,
    Product,
    ProductLink,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegraCondicao,
    Segment,
    User,
    UserRole,
)
from app.models.produto_cadastro import CHAVE_CONDICAO, CHAVE_TAG_ENVIO
from app.security.cipher import encrypt_json
from app.services.pricing import linhas_do_cadastro_leitura as leitura_svc
from app.services.pricing.condicao_linha import codigo_salvado, linha_salvado

_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0587_contas_exige_anuncio_salvado.py"
FLAG = "exige_anuncio_salvado"
EDITA_CONTAS = {
    "tabela_precos": {"view": True, "edit": True, "delete": False},
    "tabela_precos_contas": {"view": True, "edit": True, "delete": False},
}
SO_VE_CONTAS = {
    "tabela_precos": {"view": True, "edit": False, "delete": False},
    "tabela_precos_contas": {"view": True, "edit": False, "delete": False},
}


# ============================================================ 1) a linha Salvado (puro)


def test_codigo_e_linha_salvado():
    assert codigo_salvado(["Salvado"])
    assert codigo_salvado([" SALVADO "]), "maiúscula e espaço"
    assert codigo_salvado(["Salvadó"]), "sem acento"
    assert not codigo_salvado([]), "sem condição = Novo"
    assert not codigo_salvado(["Novo", "Salvado"]), "produto antigo com as duas: não é Salvado"
    assert not codigo_salvado(["Avulso"])
    assert linha_salvado([("z2817.mala", ("Salvado",))])
    assert linha_salvado([("a", ("Salvado",)), ("b", ("salvado",))])
    assert not linha_salvado([("a", ("Salvado",)), ("b", ())]), "algum sem condição"
    assert not linha_salvado([("a", ("Salvado",)), ("b", ("Novo",))]), "algum Novo"
    assert not linha_salvado([])


# ============================================================ cenário


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user):
    """Mala: Shopee inova (marcada, com integração), Shopee kfa (desmarcada, com integração),
    Shein sem integração (desmarcada) e o par ML forpaper (Clássico + Premium, desmarcado) com a
    coluna de catálogo. Linhas: z2817.mala (Salvado, com anúncio vivo na inova), z2818.mala
    (Salvado, sem anúncio), z2819.mala (Salvado, só vínculo morto) e a001.mala (Novo)."""
    admin = await make_user(role=UserRole.ADMIN)
    editor = await make_user(permissions=EDITA_CONTAS)
    leitor = await make_user(permissions=SO_VE_CONTAS)
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    tipo = ProdutoCadastroTipo(nome="Condição", chave=CHAVE_CONDICAO)
    db.add_all([tag, tipo])
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tag.id, nome=t) for t in (".sp", ".ci"))
    cond = {n: ProdutoCadastro(tipo_id=tipo.id, nome=n) for n in ("Novo", "Salvado")}
    db.add_all(cond.values())
    raiz = Segment(name="Mala", slug="mala", sort_order=0)
    db.add(raiz)
    await db.flush()
    folha = Segment(name="12", slug="mala-12", sort_order=0, parent_id=raiz.id)
    db.add(folha)
    await db.flush()

    def integ(nome: str, plat: IntegrationPlatform) -> Integration:
        return Integration(
            user_id=admin.id,
            platform=plat,
            name=nome,
            credentials=encrypt_json({"access_token": "tok-teste"}),
        )

    i_inova, i_kfa, i_ml = (
        integ("inova", IntegrationPlatform.SHOPEE),
        integ("kfa", IntegrationPlatform.SHOPEE),
        integ("forpaper", IntegrationPlatform.ML),
    )
    db.add_all([i_inova, i_kfa, i_ml])
    await db.flush()

    def conta(nome: str, plat: PricingPlatform, **campos) -> PricingAccount:
        padrao = {"commission": Decimal("0.10"), "margin1": Decimal("0.20")}
        return PricingAccount(
            user_id=admin.id, name=nome, platform=plat, segment_id=raiz.id, **{**padrao, **campos}
        )

    inova = conta("inova", PricingPlatform.SHOPEE, integration_id=i_inova.id, **{FLAG: True})
    kfa = conta("kfa", PricingPlatform.SHOPEE, integration_id=i_kfa.id)
    shein = conta("kfa shein", PricingPlatform.SHEIN)
    par = uuid.uuid4()
    fp_c = conta(
        "forpaper",
        PricingPlatform.ML,
        integration_id=i_ml.id,
        listing_type="ml classico",
        par_id=par,
    )
    fp_p = conta(
        "forpaper",
        PricingPlatform.ML,
        integration_id=i_ml.id,
        listing_type="ml premium",
        par_id=par,
    )
    db.add_all([inova, kfa, shein, fp_c, fp_p])
    await db.flush()
    fp_cat = PricingAccount(
        user_id=admin.id,
        name="forpaper",
        platform=PricingPlatform.ML,
        segment_id=raiz.id,
        listing_type="ml classico",
        canal="catalogo",
        conta_base_id=fp_c.id,
    )
    db.add(fp_cat)

    def linha(sku: str) -> PricingProduct:
        return PricingProduct(
            user_id=admin.id, sku=sku, name=sku, segment_id=folha.id, cost_kit1=Decimal("100")
        )

    linhas = {s: linha(s) for s in ("z2817.mala", "z2818.mala", "z2819.mala", "a001.mala")}
    db.add_all(linhas.values())
    erp = {s: Product(user_id=admin.id, sku=s, name=s) for s in linhas}
    db.add_all(erp.values())
    await db.flush()
    db.add_all(
        [
            ProdutoRegraCondicao(sku_base="z2817.mala", condicao_id=cond["Salvado"].id),
            ProdutoRegraCondicao(sku_base="z2818.mala", condicao_id=cond["Salvado"].id),
            ProdutoRegraCondicao(sku_base="z2819.mala", condicao_id=cond["Salvado"].id),
            ProdutoRegraCondicao(sku_base="a001.mala", condicao_id=cond["Novo"].id),
        ]
    )

    def vinculo(i: Integration, sku: str, ext: str, **campos) -> ProductLink:
        return ProductLink(
            user_id=admin.id,
            product_id=erp[sku].id,
            integration_id=i.id,
            platform=i.platform,
            external_id=ext,
            external_sku=sku,
            last_sync_status=LinkSyncStatus.OK,
            **campos,
        )

    db.add_all(
        [
            vinculo(i_inova, "z2817.mala", "SH-17"),
            vinculo(
                i_inova,
                "z2819.mala",
                "SH-19",
                morto_desde=datetime(2026, 12, 1, tzinfo=UTC),
                morto_motivo="excluído no marketplace",
            ),
            vinculo(i_inova, "a001.mala", "SH-01"),
            vinculo(i_kfa, "z2817.mala", "KF-17"),
            # Anúncio Clássico (gold_special): o canal Kit do ML só casa o tipo da conta.
            vinculo(
                i_ml, "z2817.mala", "MLB17", anuncio_status="paused", listing_type="gold_special"
            ),
        ]
    )
    await db.commit()
    return SimpleNamespace(
        admin=admin,
        editor=editor,
        leitor=leitor,
        contas=SimpleNamespace(
            inova=inova, kfa=kfa, shein=shein, fp_c=fp_c, fp_p=fp_p, fp_cat=fp_cat
        ),
        linhas=linhas,
    )


# ============================================================ 2) gravar a caixinha


async def _flags(db: AsyncSession, *contas: PricingAccount) -> list[bool]:
    # Só colunas: vem do banco (sem expire_all, que venceria também o usuário do auth_as).
    ids = [c.id for c in contas]
    por_id = dict(
        (
            await db.execute(
                select(PricingAccount.id, PricingAccount.exige_anuncio_salvado).where(
                    PricingAccount.id.in_(ids)
                )
            )
        ).all()
    )
    return [por_id[i] for i in ids]


async def test_patch_grava_no_par_e_a_coluna_de_catalogo_segue_a_base(
    client: AsyncClient, auth_as: Callable[[User | None], None], db: AsyncSession, cena
):
    c = cena.contas
    auth_as(cena.editor)  # quem edita Contas grava (não precisa ser ADM)
    r = await client.patch(f"/api/pricing/accounts/{c.fp_c.id}", json={FLAG: True})
    assert r.status_code == 200, r.text
    assert r.json()[FLAG] is True
    assert await _flags(db, c.fp_c, c.fp_p, c.fp_cat) == [True, True, False], (
        "o Clássico e o Premium juntos; a filha não guarda a dela"
    )
    r = await client.get("/api/pricing/accounts")
    assert r.status_code == 200, r.text
    por_id = {a["id"]: a for a in r.json()}
    assert por_id[str(c.fp_c.id)][FLAG] is True
    assert por_id[str(c.inova.id)][FLAG] is True
    assert por_id[str(c.kfa.id)][FLAG] is False
    # Na grade, a coluna de catálogo sai com a caixinha da base.
    r = await client.get("/api/pricing/grid", params={"department": "mala"})
    assert r.status_code == 200, r.text
    contas = {a["id"]: a for a in r.json()["accounts"]}
    assert contas[str(c.fp_cat.id)][FLAG] is True
    assert contas[str(c.shein.id)][FLAG] is False
    # Desmarcar pelo Premium desmarca o par.
    r = await client.patch(f"/api/pricing/accounts/{c.fp_p.id}", json={FLAG: False})
    assert r.status_code == 200, r.text
    assert await _flags(db, c.fp_c, c.fp_p) == [False, False]
    # null não vale (a coluna é sim/não); na filha, 409 como os outros campos.
    r = await client.patch(f"/api/pricing/accounts/{c.kfa.id}", json={FLAG: None})
    assert r.status_code == 422, r.text
    r = await client.patch(f"/api/pricing/accounts/{c.fp_cat.id}", json={FLAG: True})
    assert r.status_code == 409, r.text
    assert await _flags(db, c.kfa, c.fp_cat) == [False, False]


async def test_sem_editar_contas_nao_grava(
    client: AsyncClient, auth_as: Callable[[User | None], None], db: AsyncSession, cena
):
    auth_as(cena.leitor)
    r = await client.patch(f"/api/pricing/accounts/{cena.contas.kfa.id}", json={FLAG: True})
    assert r.status_code == 403, r.text
    assert await _flags(db, cena.contas.kfa) == [False]


# ============================================================ 3) o bloco `salvado` do /grid


async def test_grade_manda_os_anuncios_vivos_da_linha_salvado_na_conta_marcada(
    client: AsyncClient, auth_as: Callable[[User | None], None], db: AsyncSession, cena
):
    c = cena.contas
    auth_as(cena.admin)
    r = await client.get("/api/pricing/grid", params={"department": "mala"})
    assert r.status_code == 200, r.text
    grade = r.json()
    nome = {str(a.id): n for n, a in vars(c).items()}
    sku = {p["id"]: p["sku"] for p in grade["products"]}
    blocos = {
        (sku[x["pricing_product_id"]], nome[x["pricing_account_id"]]): x["salvado"]
        for x in grade["cells"]
        if x.get("salvado") is not None
    }
    assert blocos == {
        # Só as linhas Salvado na inova (marcada), com preço ou sem.
        ("z2817.mala", "inova"): {
            "anuncios": [
                {
                    "external_id": "SH-17",
                    "variation_id": None,
                    "status": None,
                    "estoque_produto": None,
                }
            ]
        },
        ("z2818.mala", "inova"): {"anuncios": []},
        ("z2819.mala", "inova"): {"anuncios": []},  # o vínculo morto não conta
    }
    # A condição de cada código continua indo (a tela decide a linha Salvado por ela).
    por_sku = {p["sku"]: p for p in grade["products"]}
    assert por_sku["z2817.mala"]["condicao_codigos"] == [
        {"codigo": "z2817.mala", "nomes": ["Salvado"]}
    ]

    # ML marcado: o pausado leva o status (e o estoque do produto: null sem estoque gravado).
    c.fp_c.exige_anuncio_salvado = True
    c.fp_p.exige_anuncio_salvado = True
    await db.commit()
    r = await client.get("/api/pricing/grid", params={"department": "mala"})
    grade = r.json()
    ml = [
        x["salvado"]
        for x in grade["cells"]
        if x["pricing_account_id"] == str(c.fp_c.id)
        and sku[x["pricing_product_id"]] == "z2817.mala"
    ]
    assert [a["external_id"] for a in ml[0]["anuncios"]] == ["MLB17"]
    assert ml[0]["anuncios"][0]["status"] == "paused"
    # O Premium não conta o anúncio Clássico (a mesma régua da Conferência e do envio).
    premium = [
        x["salvado"]
        for x in grade["cells"]
        if x["pricing_account_id"] == str(c.fp_p.id)
        and sku[x["pricing_product_id"]] == "z2817.mala"
    ]
    assert premium == [{"anuncios": []}]
    cat = [
        x
        for x in grade["cells"]
        if x["pricing_account_id"] == str(c.fp_cat.id)
        and sku[x["pricing_product_id"]] == "z2817.mala"
    ]
    assert cat[0]["salvado"] is None, "a coluna de catálogo tem o bloco `catalogo`, não este"


async def test_shopee_sem_status_no_vinculo_usa_a_leitura_do_flex(
    client: AsyncClient, auth_as: Callable[[User | None], None], db: AsyncSession, cena
):
    """A Shopee não grava a situação no vínculo: o bloco usa a última leitura do Flex da MESMA
    conta + anúncio (o "lote pausado" da poofy, 22194447669, sem preço). Sem leitura: null."""
    c = cena.contas
    c.kfa.exige_anuncio_salvado = True
    db.add_all(
        [
            FlexAnuncioEstado(
                integration_id=c.inova.integration_id,
                external_id="SH-17",
                plataforma="shopee",
                desejado="inelegivel",
                status_anuncio="paused",
            ),
            # O mesmo número em OUTRA conta não vale para a kfa.
            FlexAnuncioEstado(
                integration_id=c.inova.integration_id,
                external_id="KF-17",
                plataforma="shopee",
                desejado="inelegivel",
                status_anuncio="closed",
            ),
        ]
    )
    await db.commit()
    auth_as(cena.admin)
    r = await client.get("/api/pricing/grid", params={"department": "mala"})
    assert r.status_code == 200, r.text
    grade = r.json()
    sku = {p["id"]: p["sku"] for p in grade["products"]}
    z17 = {
        x["pricing_account_id"]: x["salvado"]["anuncios"]
        for x in grade["cells"]
        if sku[x["pricing_product_id"]] == "z2817.mala" and x.get("salvado") is not None
    }
    assert z17[str(c.inova.id)] == [
        {"external_id": "SH-17", "variation_id": None, "status": "paused", "estoque_produto": None}
    ], "pausado pela leitura do Flex; Shopee não leva o estoque (só o ML, M-329)"
    assert z17[str(c.kfa.id)] == [
        {"external_id": "KF-17", "variation_id": None, "status": None, "estoque_produto": None}
    ], "sem leitura do Flex na conta dela: null, como antes"


async def test_grade_sem_conta_marcada_nao_le_vinculos(
    client: AsyncClient, auth_as: Callable[[User | None], None], db: AsyncSession, cena
):
    cena.contas.inova.exige_anuncio_salvado = False
    await db.commit()
    auth_as(cena.admin)
    r = await client.get("/api/pricing/grid", params={"department": "mala"})
    assert r.status_code == 200, r.text
    assert all(x.get("salvado") is None for x in r.json()["cells"])


# ============================================================ 4) a proteção ao desativar linha


async def test_protecao_nao_conta_sem_anuncio_da_linha_salvado_em_conta_desmarcada(
    db: AsyncSession, cena
):
    c, ln = cena.contas, cena.linhas
    # no_link (o envio gravou "sem anúncio") e error nas linhas Salvado e Novo.
    marcas = [
        (ln["z2818.mala"], c.kfa, "no_link"),  # Salvado, desmarcada: não conta
        (ln["z2818.mala"], c.fp_cat, "no_link"),  # Salvado, catálogo da base desmarcada: não
        (ln["z2818.mala"], c.inova, "no_link"),  # Salvado, marcada: conta
        (ln["z2817.mala"], c.kfa, "error"),  # erro no envio: conta sempre
        (ln["a001.mala"], c.kfa, "no_link"),  # Novo: conta
    ]
    for linha, conta, status in marcas:
        db.add(
            PricingOverride(
                user_id=cena.admin.id,
                pricing_product_id=linha.id,
                pricing_account_id=conta.id,
                cell_status=CellStatus(status),
            )
        )
    await db.commit()
    lt = await leitura_svc.ler_tudo(db)
    motivos = await leitura_svc.ler_protecoes(db, lt, {})
    vermelho = {
        lid: m for lid, ms in motivos.items() for m in ms if m.startswith("cartão da Conferência")
    }
    assert vermelho == {
        ln["z2818.mala"].id: "cartão da Conferência (1 cartões vermelhos)",
        ln["z2817.mala"].id: "cartão da Conferência (1 cartões vermelhos)",
        ln["a001.mala"].id: "cartão da Conferência (1 cartões vermelhos)",
    }
    # Marcando a kfa, o "sem anúncio" dela volta a contar.
    c.kfa.exige_anuncio_salvado = True
    await db.commit()
    lt = await leitura_svc.ler_tudo(db)
    motivos = await leitura_svc.ler_protecoes(db, lt, {})
    assert "cartão da Conferência (2 cartões vermelhos)" in motivos[ln["z2818.mala"].id]


# ============================================================ 5) migration 0587


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0587", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_0587_depois_da_0584_e_uma_ponta_so():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    mod = _carregar()
    assert (mod.revision, mod.down_revision) == (
        "0587_contas_exige_anuncio_salvado",
        "0584_segmento_sem_condicao_especial",
    )
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    (ponta,) = script.get_heads()
    assert mod.revision in {r.revision for r in script.iterate_revisions(ponta, "base")}


async def _passo(db: AsyncSession, mod, nome: str) -> None:
    def _rodar(conn) -> None:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            getattr(mod, nome)()

    conn = await db.connection()
    await conn.run_sync(_rodar)
    await db.commit()


@pytest.mark.asyncio
async def test_migration_0587_carga_vai_e_volta(db: AsyncSession):
    mod = _carregar()
    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0587"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    for t in ("segments", "pricing_accounts"):
        await db.execute(text(f'CREATE TABLE "{rascunho}".{t} (LIKE "{modelo}".{t} INCLUDING ALL)'))
    # A tabela como estava na 0584.
    await db.execute(text(f'ALTER TABLE "{rascunho}".pricing_accounts DROP COLUMN {FLAG}'))
    raizes: dict[str, str] = {}
    for slug in ("celular", "eletro", "mala"):
        raizes[slug] = (
            await db.execute(
                text(
                    f'INSERT INTO "{rascunho}".segments (id, name, slug, sort_order, active,'
                    " created_at, updated_at) VALUES (gen_random_uuid(), :n, :s, 0, true, now(),"
                    " now()) RETURNING id"
                ),
                {"n": slug.title(), "s": slug},
            )
        ).scalar_one()
    folha = (
        await db.execute(
            text(
                f'INSERT INTO "{rascunho}".segments (id, parent_id, name, slug, sort_order, active,'
                " created_at, updated_at) VALUES (gen_random_uuid(), :p, 'inova', 'mala-x', 0,"
                " true, now(), now()) RETURNING id"
            ),
            {"p": raizes["mala"]},
        )
    ).scalar_one()
    contas = {
        # marcadas: nome exato (maiúscula e espaço nas pontas não importam), Kit, Shopee, raiz certa
        "mala-inova": ("mala", "shopee", " Inova ", "kit"),
        "mala-poofy": ("mala", "shopee", "poofy", "kit"),
        "cel-vr": ("celular", "shopee", "VR", "kit"),
        "cel-lucas": ("celular", "shopee", "lucas mei", "kit"),
        # ficam desmarcadas
        "ele-aguiar": ("eletro", "shopee", "aguiar", "kit"),  # Eletro: nenhuma
        "cel-inova": ("celular", "shopee", "inova", "kit"),  # inova é só da Mala
        "mala-aguiar": ("mala", "shopee", "aguiar", "kit"),  # aguiar é só do Celular
        "cel-ml-vita": ("celular", "mercadolivre", "vita", "kit"),  # outra plataforma
        "cel-lucas2": ("celular", "shopee", "lucas", "kit"),  # nome parecido
        "mala-folha": ("folha", "shopee", "inova", "kit"),  # segmento que não é a raiz
    }
    ids: dict[str, str] = {}
    for chave, (dept, plat, nome, canal) in contas.items():
        ids[chave] = (
            await db.execute(
                text(
                    f'INSERT INTO "{rascunho}".pricing_accounts (id, user_id, name, platform,'
                    " segment_id, canal, created_at, updated_at) VALUES (gen_random_uuid(),"
                    " gen_random_uuid(), :n, :p, :s, :c, now(), now()) RETURNING id"
                ),
                {
                    "n": nome,
                    "p": plat,
                    "s": folha if dept == "folha" else raizes[dept],
                    "c": canal,
                },
            )
        ).scalar_one()
    await db.commit()

    async def flags() -> dict[str, bool]:
        por_id = {
            str(i): v
            for i, v in (
                await db.execute(text(f'SELECT id, {FLAG} FROM "{rascunho}".pricing_accounts'))
            ).all()
        }
        return {k: por_id[str(i)] for k, i in ids.items()}

    mod.SCHEMA = rascunho
    try:
        await _passo(db, mod, "upgrade")
        marcadas = {"mala-inova", "mala-poofy", "cel-vr", "cel-lucas"}
        assert await flags() == {k: k in marcadas for k in contas}
        coluna = (
            await db.execute(
                text(
                    "SELECT data_type, is_nullable, column_default FROM information_schema.columns"
                    " WHERE table_schema = :s AND table_name = 'pricing_accounts'"
                    " AND column_name = :c"
                ),
                {"s": rascunho, "c": FLAG},
            )
        ).one()
        assert tuple(coluna) == ("boolean", "NO", "false")
        # Conta nova nasce desmarcada.
        nova = (
            await db.execute(
                text(
                    f'INSERT INTO "{rascunho}".pricing_accounts (id, user_id, name, platform,'
                    " segment_id, canal, created_at, updated_at) VALUES (gen_random_uuid(),"
                    " gen_random_uuid(), 'nova', 'shopee', :s, 'kit', now(), now())"
                    f" RETURNING {FLAG}"
                ),
                {"s": raizes["mala"]},
            )
        ).scalar_one()
        assert nova is False
        await db.commit()
        await _passo(db, mod, "downgrade")
        sobrou = (
            await db.execute(
                text(
                    "SELECT count(*) FROM information_schema.columns WHERE table_schema = :s"
                    " AND table_name = 'pricing_accounts' AND column_name = :c"
                ),
                {"s": rascunho, "c": FLAG},
            )
        ).scalar_one()
        assert sobrou == 0
    finally:
        mod.SCHEMA = "davinci"
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()
