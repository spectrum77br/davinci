"""M-864 (14/12/2026, Prévia 153 parte C): a linha SUCATA da tela Vendas.

Linha SUCATA = Condição Salvado E Categoria de venda Avulso E nome terminando em " SUCATA"
(services/pricing/linha_sucata). Ela aparece na Vendas com o estoque e o custo, mas:
- no /grid todas as células saem sem preço (fonte "sucata", status "auto"), mesmo com preço gravado
  à mão, NA ou erro de envio de antes;
- nenhum envio manda preço: o clique (POST /push), o lote (worker), a Auditoria — nem a resposta
  guardada de antes; o status da célula não muda;
- fica fora da conferência (inteira e de uma célula), da Auditoria e da disputa do catálogo;
- faltando UMA das três condições, a linha é como outra qualquer.
E preço vazio, zero ou negativo não vai para loja nenhuma, de linha nenhuma. (A queima de estoque
da linha SUCATA: test_vendas_queima_sucata_m864.)
Só dados FALSOS; nenhuma rede (o despacho à loja é de mentira).
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from types import SimpleNamespace

import pytest
import pytest_asyncio
from httpx import AsyncClient
from openpyxl import Workbook
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    BackgroundJob,
    BackgroundJobStatus,
    BackgroundJobType,
    CellStatus,
    Integration,
    IntegrationPlatform,
    LinkSyncStatus,
    Listing,
    ListingStatus,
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
    UserRole,
)
from app.models.audit import AuditFinding, AuditRun, AuditUpload
from app.models.enums import AuditFindingStatus, AuditRunStatus
from app.models.produto_cadastro import CHAVE_CONDICAO, CHAVE_TAG_ENVIO
from app.security.cipher import encrypt_json
from app.services.audit import runner as auditoria
from app.services.marketplaces.base import SyncResult, SyncStatus
from app.services.pricing import batch, conferencia, preco_variacao, push
from app.services.pricing.calc import calculate
from app.services.pricing.linha_sucata import (
    TEXTO_SUCATA,
    categoria_avulso,
    linha_sucata,
    linhas_sucata,
    nome_sucata,
)
from app.services.pricing.preco_variacao import MOTIVO_NAO_CALCULADO

# ================================================================ a regra (pura)


def test_nome_termina_em_sucata():
    assert nome_sucata("Uranyx S7 32.256 SUCATA")
    assert nome_sucata("  Uranyx   S7 32.256  Sucata ")
    assert not nome_sucata("SUCATA"), "sem o aparelho antes"
    assert not nome_sucata("SUCATA APARELHO"), "SUCATA no começo não é"
    assert not nome_sucata("SUCATA APARELHOS - LOTE 5")
    assert not nome_sucata("Uranyx S7 32.256")
    assert not nome_sucata("Uranyx S7 SUCATAS") and not nome_sucata("Uranyx S7-SUCATA")
    assert not nome_sucata("") and not nome_sucata(None)


def test_as_tres_condicoes_juntas():
    salvado, novo = [("z2845", ("Salvado",))], [("z2845", ("Novo",))]
    nome = "Uranyx S7 32.256 SUCATA"
    assert linha_sucata(nome, avulso=True, codigos=salvado)
    assert not linha_sucata(nome, avulso=False, codigos=salvado), "Salvado que não é Avulso"
    assert not linha_sucata(nome, avulso=True, codigos=novo), "Avulso Novo"
    assert not linha_sucata("Uranyx S7 32.256", avulso=True, codigos=salvado), "sem SUCATA no nome"
    assert not linha_sucata(nome, avulso=True, codigos=[*salvado, ("z2846", ("Novo",))]), (
        "algum Novo"
    )
    assert not linha_sucata(nome, avulso=True, codigos=[]), "sem código"
    assert categoria_avulso("Avulso", "x") and categoria_avulso("Outro", "avulso")
    assert not categoria_avulso("salvado", "salvado") and not categoria_avulso(None, None)


def test_calculate_sem_preco_com_qualquer_ajuste():
    conta = SimpleNamespace(canal="kit", kit_number=1, commission=Decimal("0.1"), margin1=1)
    linha = SimpleNamespace(cost_kit1=Decimal("860"), cost_kit2=None)
    for status in ("auto", "manual", "locked", "disabled", "error"):
        ajuste = SimpleNamespace(cell_status=status, price_override=Decimal("500"))
        r = calculate(conta, linha, ajuste, 1, sucata=True)
        assert (r.price, r.source) == (None, "sucata"), status


async def test_sem_linha_com_o_nome_nenhuma_consulta():
    """A grade, o envio e a conferência de hoje não ganham consulta nenhuma (session=None)."""
    linhas = [SimpleNamespace(id=uuid.uuid4(), name=n, sku="a") for n in ("Uranyx S7", None)]
    assert await linhas_sucata(None, linhas) == set()  # type: ignore[arg-type]


# ================================================================ o cenário

SUCATA = "z2845"
PRECOS_FIXADOS = {"inova": "500", "kfa": "480.50"}


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user, monkeypatch):
    """Celular: Shopee inova (caixinha Salvado) e kfa, ML forpaper (kit + a coluna de catálogo),
    Amazon, TikTok e Shein sem integração. Linhas: a Uranyx S7 32.256 (Novo), a SUCATA dela
    (z2845, Salvado + avulso), o Salvado normal, o avulso Salvado sem SUCATA no nome e o avulso
    Novo com SUCATA no nome. A SUCATA tem preço gravado à mão, erro e "sem anúncio" de antes.
    `enviados` = o que chegaria às lojas (o despacho é de mentira)."""
    admin = await make_user(role=UserRole.ADMIN)
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    tipo = ProdutoCadastroTipo(nome="Condição", chave=CHAVE_CONDICAO)
    db.add_all([tag, tipo])
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tag.id, nome=t) for t in (".sp", ".ci"))
    cond = {n: ProdutoCadastro(tipo_id=tipo.id, nome=n) for n in ("Novo", "Salvado")}
    db.add_all(cond.values())
    raiz = Segment(name="Celular", slug="celular", sort_order=0)
    db.add(raiz)
    await db.flush()
    folha = {
        n: Segment(name=n, slug=n, sort_order=i, parent_id=raiz.id)
        for i, n in enumerate(("regular", "salvado", "avulso"))
    }
    db.add_all(folha.values())
    integ = {
        nome: Integration(
            user_id=admin.id,
            platform=plat,
            name=nome,
            credentials=encrypt_json({"access_token": "tok-teste"}),
        )
        for nome, plat in (
            ("inova", IntegrationPlatform.SHOPEE),
            ("kfa", IntegrationPlatform.SHOPEE),
            ("forpaper", IntegrationPlatform.ML),
            ("amazon", IntegrationPlatform.AMAZON),
            ("tiktok", IntegrationPlatform.TIKTOK),
        )
    }
    db.add_all(integ.values())
    await db.flush()

    def conta(nome: str, plat: PricingPlatform, **campos) -> PricingAccount:
        numeros = {"commission": Decimal("0.10"), "shipping1": 10, "shipping2": 10, "shipping3": 10}
        numeros |= {"margin1": Decimal("0.2"), "margin2": Decimal("0.2"), "margin3": Decimal("0.2")}
        return PricingAccount(
            user_id=admin.id, name=nome, platform=plat, segment_id=raiz.id, **numeros, **campos
        )

    contas = {
        "inova": conta(
            "inova",
            PricingPlatform.SHOPEE,
            integration_id=integ["inova"].id,
            exige_anuncio_salvado=True,
        ),
        "kfa": conta("kfa", PricingPlatform.SHOPEE, integration_id=integ["kfa"].id),
        "ml": conta(
            "forpaper",
            PricingPlatform.ML,
            integration_id=integ["forpaper"].id,
            listing_type="ml classico",
        ),
        "amazon": conta("amazon", PricingPlatform.AMAZON, integration_id=integ["amazon"].id),
        "tiktok": conta("tiktok", PricingPlatform.TIKTOK, integration_id=integ["tiktok"].id),
        "shein": conta("shein", PricingPlatform.SHEIN),
    }
    db.add_all(contas.values())
    await db.flush()
    contas["catalogo"] = conta(
        "forpaper",
        PricingPlatform.ML,
        listing_type="ml classico",
        canal="catalogo",
        conta_base_id=contas["ml"].id,
    )
    db.add(contas["catalogo"])

    linhas: dict[str, PricingProduct] = {}
    for chave, sku, nome, seg, condicao in (
        ("novo", "dg009", "Uranyx S7 32.256", "regular", "Novo"),
        ("sucata", SUCATA, "Uranyx S7 32.256 SUCATA", "avulso", "Salvado"),
        ("salvado", "z2701", "Uranyx S7 32.256 SALVADO", "salvado", "Salvado"),
        ("avulso_salvado", "z2828", "Uranyx C68 Plus 16.128", "avulso", "Salvado"),
        ("avulso_novo", "z2844", "Uranyx C3 16.128 SUCATA", "avulso", "Novo"),
    ):
        linhas[chave] = PricingProduct(
            user_id=admin.id, sku=sku, name=nome, segment_id=folha[seg].id, cost_kit1=Decimal("860")
        )
        produto = Product(user_id=admin.id, sku=sku, name=nome)
        db.add_all([linhas[chave], produto])
        db.add(ProdutoRegraCondicao(sku_base=sku, condicao_id=cond[condicao].id))
        await db.flush()
        for i, x in integ.items():
            ml = {"listing_type": "gold_special", "anuncio_status": "active"}
            db.add(
                ProductLink(
                    user_id=admin.id,
                    product_id=produto.id,
                    integration_id=x.id,
                    platform=x.platform,
                    external_id=f"{i}-{sku}",
                    external_sku=sku,
                    last_sync_status=LinkSyncStatus.OK,
                    **(ml if i == "forpaper" else {}),
                )
            )
        db.add(
            ProductLink(
                user_id=admin.id,
                product_id=produto.id,
                integration_id=integ["forpaper"].id,
                platform=IntegrationPlatform.ML,
                external_id=f"catalogo-{sku}",
                external_sku=sku,
                last_sync_status=LinkSyncStatus.OK,
                listing_type="gold_special",
                anuncio_status="active",
                catalog_listing=True,
            )
        )

    def ajuste(conta_: str, status: CellStatus, preco: str | None = None) -> PricingOverride:
        return PricingOverride(
            user_id=admin.id,
            pricing_product_id=linhas["sucata"].id,
            pricing_account_id=contas[conta_].id,
            cell_status=status,
            price_override=preco,
        )

    db.add_all(
        [
            ajuste("inova", CellStatus.LOCKED, PRECOS_FIXADOS["inova"]),
            ajuste("kfa", CellStatus.MANUAL, PRECOS_FIXADOS["kfa"]),
            ajuste("amazon", CellStatus.ERROR),
            ajuste("ml", CellStatus.NO_LINK),
        ]
    )
    await db.commit()

    enviados: list[tuple[str, str, float]] = []

    async def _despacho(_client, platform, link, price, **_kw):
        enviados.append((platform.value, link.external_id, price))
        return SyncResult(status=SyncStatus.OK)

    monkeypatch.setattr(push, "_dispatch_price_update_link", _despacho)
    monkeypatch.setattr(push, "client_for", lambda *a, **k: object())
    return SimpleNamespace(
        admin=admin, contas=contas, linhas=linhas, folha=folha, cond=cond, enviados=enviados
    )


async def _status(db: AsyncSession, linha: PricingProduct) -> dict:
    """Os ajustes gravados da linha: conta → (status, preço)."""
    rows = await db.execute(
        select(
            PricingOverride.pricing_account_id,
            PricingOverride.cell_status,
            PricingOverride.price_override,
        ).where(PricingOverride.pricing_product_id == linha.id)
    )
    return {conta: (status.value, preco) for conta, status, preco in rows.all()}


async def _grade(client: AsyncClient) -> tuple[dict[str, dict], dict[tuple[str, str], dict]]:
    r = await client.get("/api/pricing/grid", params={"department": "celular"})
    assert r.status_code == 200, r.text
    g = r.json()
    produtos = {p["id"]: p for p in g["products"]}
    return (
        {p["sku"]: p for p in g["products"]},
        {
            (produtos[c["pricing_product_id"]]["sku"], c["pricing_account_id"]): c
            for c in g["cells"]
        },
    )


# ================================================================ a grade


async def test_grade_a_linha_aparece_e_nenhuma_conta_tem_preco(client, auth_as, db, cena):
    auth_as(cena.admin)
    produtos, celulas = await _grade(client)
    linha = produtos[SUCATA]
    assert linha["name"] == "Uranyx S7 32.256 SUCATA"
    assert (linha["condicao_nomes"], linha["categoria_venda"]) == (["Salvado"], "avulso")
    assert Decimal(linha["cost_kit1"]) == 860, "o custo continua na linha"
    dela = {a: c for (sku, a), c in celulas.items() if sku == SUCATA}
    assert len(dela) == len(cena.contas)
    # O status também não: o travado, o preço manual, o erro de envio e o "sem anúncio" gravados de
    # antes não saem na célula (continuam no banco, se a linha deixar de ser SUCATA).
    assert {(c["price"], c["source"], c["cell_status"]) for c in dela.values()} == {
        (None, "sucata", "auto")
    }
    assert len(await _status(db, cena.linhas["sucata"])) == 4
    # As outras linhas têm preço em todas as contas.
    outras = [c for (sku, _a), c in celulas.items() if sku != SUCATA]
    assert len(outras) == 4 * len(cena.contas)
    assert all(c["price"] is not None and c["source"] == "computed" for c in outras)
    # O cartão segue o Salvado: a conta com a caixinha diz os anúncios da linha, sem preço.
    bloco = dela[str(cena.contas["inova"].id)]["salvado"]
    assert [a["external_id"] for a in bloco["anuncios"]] == [f"inova-{SUCATA}"]
    assert dela[str(cena.contas["kfa"].id)]["salvado"] is None
    # A dica do catálogo: o anúncio aparece, mas nunca como "Envia para …" (só a SUCATA muda).
    dica = {
        sku: c["catalogo"]
        for (sku, a), c in celulas.items()
        if a == str(cena.contas["catalogo"].id)
    }
    assert (dica[SUCATA]["texto"], dica[SUCATA]["bloqueio"]) == (TEXTO_SUCATA, None)
    assert [a["external_id"] for a in dica[SUCATA]["anuncios"]] == [f"catalogo-{SUCATA}"]
    for sku in ("dg009", "z2701", "z2828", "z2844"):
        assert dica[sku]["texto"] == f"Envia para catalogo-{sku}"


async def test_dica_do_kit_do_ml_que_so_tem_anuncio_de_catalogo(client, auth_as, db, cena):
    """Sem o anúncio comum, a célula de kit do ML diz "o preço vai pela coluna Catálogo": na SUCATA
    não vai por coluna nenhuma. O bloqueio é o mesmo (o cartão não muda)."""
    await db.execute(delete(ProductLink).where(ProductLink.external_id.like("forpaper-%")))
    await db.commit()
    auth_as(cena.admin)
    _, celulas = await _grade(client)
    kit = {sku: c["catalogo"] for (sku, a), c in celulas.items() if a == str(cena.contas["ml"].id)}
    assert (kit[SUCATA]["bloqueio"], kit[SUCATA]["texto"]) == ("so_catalogo", TEXTO_SUCATA)
    assert "vai pela coluna Catálogo" in kit["dg009"]["texto"]
    assert kit["dg009"]["bloqueio"] == "so_catalogo"


@pytest.mark.parametrize("falta", ["nome", "categoria", "condicao"])
async def test_faltando_uma_condicao_a_linha_volta_a_ter_preco(client, auth_as, db, cena, falta):
    linha = cena.linhas["sucata"]
    if falta == "nome":
        linha.name = "Uranyx S7 32.256"
    elif falta == "categoria":
        linha.segment_id = cena.folha["salvado"].id
    else:
        await db.execute(
            update(ProdutoRegraCondicao)
            .where(ProdutoRegraCondicao.sku_base == SUCATA)
            .values(condicao_id=cena.cond["Novo"].id)
        )
    await db.commit()
    auth_as(cena.admin)
    _produtos, celulas = await _grade(client)
    dela = [c for (sku, _a), c in celulas.items() if sku == SUCATA]
    assert all(c["price"] is not None and c["source"] != "sucata" for c in dela)


# ================================================================ o envio


def _itens(cena, linha: str) -> list[dict]:
    return [
        {"pricing_account_id": str(a.id), "pricing_product_id": str(cena.linhas[linha].id)}
        for a in cena.contas.values()
    ]


async def test_envio_manual_nao_manda_nada_e_nao_mexe_na_celula(client, auth_as, db, cena):
    auth_as(cena.admin)
    antes = await _status(db, cena.linhas["sucata"])
    r = await client.post("/api/pricing/push", json={"items": _itens(cena, "sucata")})
    assert r.status_code == 200, r.text
    assert len(r.json()["results"]) == len(cena.contas)
    for x in r.json()["results"]:
        assert (x["ok"], x["code"], x["detail"]) == (False, "bloqueado", TEXTO_SUCATA)
        assert x["price"] is None and x["payload"]["bloqueio"] == "sucata"
        assert "bling" not in x["detail"].lower()
    assert cena.enviados == []
    assert await _status(db, cena.linhas["sucata"]) == antes, "nem erro, nem sem anúncio"
    # A linha normal continua indo a todas as lojas com integração.
    r = await client.post("/api/pricing/push", json={"items": _itens(cena, "novo")})
    assert {x[1] for x in cena.enviados} == {
        f"{i}-dg009" for i in ("inova", "kfa", "forpaper", "amazon", "tiktok", "catalogo")
    }
    assert all(preco > 0 for _p, _l, preco in cena.enviados)


async def test_resposta_guardada_de_antes_nao_volta(client, auth_as, db, cena):
    """A linha teve preço enviado com uma chave e depois virou SUCATA: repetir a mesma chave não
    devolve o "ok" guardado nem envia."""
    linha, conta = cena.linhas["sucata"], cena.contas["amazon"]
    linha.name = "Uranyx S7 32.256"
    await db.commit()
    auth_as(cena.admin)
    corpo = {"items": [{"pricing_account_id": str(conta.id), "pricing_product_id": str(linha.id)}]}
    chave = {"Idempotency-Key": "m864-chave-1"}
    r = await client.post("/api/pricing/push", json=corpo, headers=chave)
    assert r.json()["results"][0]["ok"] is True and len(cena.enviados) == 1
    linha.name = "Uranyx S7 32.256 SUCATA"
    await db.commit()
    r = await client.post("/api/pricing/push", json=corpo, headers=chave)
    assert r.json()["results"][0]["code"] == "bloqueado"
    assert len(cena.enviados) == 1


async def test_lote_do_worker_pula_a_sucata_sem_erro(db, cena, monkeypatch):
    avisos: list = []

    async def _aviso(*a, **k):
        avisos.append((a, k))

    monkeypatch.setattr(batch, "avisar_administradores", _aviso)
    itens = [*_itens(cena, "sucata"), *_itens(cena, "novo")[:1]]
    job = BackgroundJob(
        type=BackgroundJobType.PUSH_PRICES_BATCH,
        status=BackgroundJobStatus.PENDING,
        created_by=cena.admin.id,
        payload={},
        total=len(itens),
    )
    db.add(job)
    await db.commit()
    await batch.run_push_prices_batch(
        db, job_id=job.id, user_id=cena.admin.id, items=itens, idempotency_prefix="m864"
    )
    assert [x[1] for x in cena.enviados] == ["inova-dg009"], "só a linha normal"
    texto = str(avisos)
    assert "Enviados: 1" in texto and "Erros: 0" in texto
    assert f"Pulados (encerrados): {len(cena.contas)}" in texto


async def test_sucata_nao_disputa_o_anuncio_de_catalogo(client, auth_as, db, cena):
    """Duas linhas que casam com o mesmo anúncio de catálogo travam as duas. A SUCATA não manda
    preço: não trava a outra — na tela e no envio."""
    db.add(
        PricingProduct(
            user_id=cena.admin.id,
            sku=f"{SUCATA},dg777",
            name="Uranyx S7 outra linha",
            segment_id=cena.folha["regular"].id,
            cost_kit1=Decimal("860"),
        )
    )
    await db.commit()
    outra = (
        await db.execute(select(PricingProduct).where(PricingProduct.sku == f"{SUCATA},dg777"))
    ).scalar_one()
    auth_as(cena.admin)
    _p, celulas = await _grade(client)
    catalogo = str(cena.contas["catalogo"].id)
    assert celulas[(outra.sku, catalogo)]["catalogo"]["bloqueio"] is None
    r = await client.post(
        "/api/pricing/push",
        json={"items": [{"pricing_account_id": catalogo, "pricing_product_id": str(outra.id)}]},
    )
    assert r.json()["results"][0]["ok"] is True, r.text
    assert [x[1] for x in cena.enviados] == [f"catalogo-{SUCATA}"]


# ================================================================ preço zero ou vazio nunca sai


# 0,50 vira zero na loja que recebe real inteiro (ML, Shopee, Amazon).
@pytest.mark.parametrize("preco", [None, 0, 0.0, -5, 0.5])
@pytest.mark.parametrize("com_mapa", [False, True])
async def test_preco_vazio_zero_ou_negativo_nao_chega_a_loja(cena, preco, com_mapa):
    links = [SimpleNamespace(id=uuid.uuid4(), product_id=None, external_id="1", variation_id=None)]
    mapa = {"precos_por_link": {links[0].id: preco}} if com_mapa else {}
    r = await push.enviar_preco_para_links(
        object(),
        IntegrationPlatform.SHOPEE,
        links,
        100.0 if com_mapa else preco,
        sku_by_product={},
        **mapa,
    )
    assert cena.enviados == []
    assert r[links[0].id].status == SyncStatus.SKIPPED
    assert r[links[0].id].error_code == MOTIVO_NAO_CALCULADO


@pytest.mark.parametrize("gravado", ["0", "0.50"])
@pytest.mark.parametrize("status", [CellStatus.LOCKED, CellStatus.MANUAL, CellStatus.AUTO])
async def test_preco_zero_gravado_na_linha_normal_nao_sai(
    client, auth_as, db, cena, status, gravado
):
    linha, conta = cena.linhas["novo"], cena.contas["amazon"]
    db.add(
        PricingOverride(
            user_id=cena.admin.id,
            pricing_product_id=linha.id,
            pricing_account_id=conta.id,
            cell_status=status,
            price_override=Decimal(gravado),
        )
    )
    await db.commit()
    auth_as(cena.admin)
    r = await client.post(
        "/api/pricing/push",
        json={
            "items": [{"pricing_account_id": str(conta.id), "pricing_product_id": str(linha.id)}]
        },
    )
    x = r.json()["results"][0]
    assert (x["ok"], x["code"]) == (False, "missing_inputs"), r.text
    assert cena.enviados == []


# ================================================================ a conferência


async def test_fora_da_conferencia_inteira_e_de_uma_celula(db, cena):
    celulas = await conferencia.montar_celulas(db, "celular", {"ml", "shopee", "amazon", "tiktok"})
    assert {c.produto.sku for c in celulas} == {"dg009", "z2701", "z2828", "z2844"}
    assert len(celulas) == 4 * len(cena.contas)
    for conta in cena.contas.values():
        uma = await conferencia.montar_celulas(
            db, "celular", {"ml"}, so_celula=(conta.id, cena.linhas["sucata"].id)
        )
        assert uma == []
    # O preço da Tabela "de agora" (o que tira o erro vencido) também não existe para ela.
    ajuste = (
        await db.execute(
            select(PricingOverride).where(
                PricingOverride.pricing_account_id == cena.contas["inova"].id
            )
        )
    ).scalar_one()
    assert await conferencia._tabela_agora(db, ajuste) is None


async def test_sem_preco_projetado_por_variacao(db, cena, monkeypatch):
    """O item gravado pela conferência de antes de a linha virar SUCATA não ganha preço."""
    monkeypatch.setattr(
        preco_variacao, "_acrescimo", lambda _alvo, linha_id, _lido, *, admin: ("tem", linha_id)
    )
    conta = cena.contas["inova"].id
    sucata, novo = cena.linhas["sucata"].id, cena.linhas["novo"].id
    item = [{"anuncio": "123", "variacao": "1"}]
    r = await preco_variacao.acrescimos_da_conferencia(
        db, "celular", [(conta, sucata, item), (conta, novo, item)], admin=True
    )
    assert r == [None, ("tem", novo)]


# ================================================================ a Auditoria


async def _auditar(db, cena, tmp_path) -> AuditRun:
    """Uma planilha com o preço da SUCATA e o da linha normal, lida pela Auditoria de verdade."""
    wb = Workbook()
    wb.active.title = "precos"
    for linha in (["SKU", "amazon"], [SUCATA, 100], ["dg009", 100]):
        wb.active.append(linha)
    arquivo = tmp_path / "precos.xlsx"
    wb.save(arquivo)
    conta = cena.contas["amazon"]
    for sku in (SUCATA, "dg009"):
        db.add(
            Listing(
                user_id=cena.admin.id,
                platform=IntegrationPlatform.AMAZON,
                integration_id=conta.integration_id,
                external_id=f"L-{sku}",
                sku=sku,
                title=sku,
                status=ListingStatus.ACTIVE,
            )
        )
    upload = AuditUpload(user_id=cena.admin.id, filename="precos.xlsx", file_path=str(arquivo))
    job = BackgroundJob(
        type=next(iter(BackgroundJobType)),
        status=BackgroundJobStatus.PENDING,
        created_by=cena.admin.id,
        payload={},
    )
    db.add_all([upload, job])
    await db.flush()
    run = AuditRun(
        user_id=cena.admin.id,
        upload_id=upload.id,
        job_id=job.id,
        sheet_name="precos",
        account_map={"amazon": str(conta.id)},
        status=AuditRunStatus.PENDING,
    )
    db.add(run)
    await db.commit()
    await auditoria.run_audit(db, job_id=job.id, run_id=run.id, user_id=cena.admin.id)
    return run


async def test_auditoria_nao_acusa_a_sucata_e_o_corrigir_nao_envia(
    client, auth_as, db, cena, tmp_path
):
    run = await _auditar(db, cena, tmp_path)
    assert run.status == AuditRunStatus.SUCCEEDED, run.summary
    achados = (await db.execute(select(AuditFinding))).scalars().all()
    assert [(a.sku, a.status) for a in achados] == [("dg009", AuditFindingStatus.PRICE_MISMATCH)]
    # Um achado de antes de a linha virar SUCATA: o "corrigir" não envia.
    await db.execute(delete(AuditFinding))
    db.add(
        AuditFinding(
            run_id=run.id,
            user_id=cena.admin.id,
            sku=SUCATA,
            pricing_product_id=cena.linhas["sucata"].id,
            pricing_account_id=cena.contas["amazon"].id,
            status=AuditFindingStatus.PRICE_MISMATCH,
        )
    )
    await db.commit()
    from app.routers.audit import _fix_findings

    achados = list((await db.execute(select(AuditFinding))).scalars().all())
    r = await _fix_findings(db, user=cena.admin, findings=achados)
    assert (r.fixed, r.failed) == (0, 1) and r.details[0]["code"] == "bloqueado"
    assert cena.enviados == []
