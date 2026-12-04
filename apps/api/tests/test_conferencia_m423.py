"""Conferência — M-423 (04/12/2026): a venda do ML, da Amazon e do TikTok = o valor do pedido,
igual ao Faturamento, e a lista só com as contas que têm tabela na aba Contas.

O que fica travado:
  • vendas_por_centro: conta de um centro leva o pedido inteiro; pedido misto se divide pelo preço
    dos itens e soma o total ao centavo; cancelado e situação fora do Faturamento não contam; a soma
    é a da tela do Faturamento, conta a conta; desmarcada fora da soma; centro sem pedido = 0, sem
    conta = fora; Shopee = erro;
  • a lista: só conta de Contas com tabela (a sem tabela continua no banco); sem cadastro vem com id
    null e entra pelo POST, uma vez só; TikTok só para ver (409); 403 sem editar;
  • a coleta: ML e Amazon só com tabela; Shopee, a lista inteira, como sempre.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.config import get_settings
from app.models import (
    BlingOrder,
    CentroCusto,
    ConferenciaShopeeConta,
    Integration,
    IntegrationPlatform,
    StoreInfo,
    UserRole,
)
from app.routers import marketing_conferencia as mc
from app.services.conferencia_shopee import calculo, coletores, fila, servidor, vendas
from app.services.conferencia_shopee.coletores import vendas_bling
from app.services.conferencia_shopee.contas_tabela import contas_com_tabela
from tests.test_conferencia_plataformas import numeros
from tests.test_conferencia_shopee_fila import AGORA, coletas_de, em_contas, semear_contas

pytestmark = pytest.mark.asyncio

API = "/api/marketing/conferencia-shopee"
DE, ATE = date(2026, 11, 22), date(2026, 11, 28)


@pytest.fixture(scope="module", autouse=True)
def _monta_router():
    from app.main import app

    if not any(getattr(r, "path", "").startswith(API) for r in app.routes):
        app.include_router(mc.router)


@pytest.fixture
async def admin(make_user, auth_as, monkeypatch):
    monkeypatch.setattr(mc, "_agora", lambda: AGORA)
    monkeypatch.setattr(get_settings(), "conferencia_shopee_threema", False)
    u = await make_user(role=UserRole.ADMIN)
    auth_as(u)
    return u


async def _loja(
    db,
    dono,
    plataforma: str,
    nome: str,
    *centros: str,
    bling: str | None = None,
    cadastro: bool = True,
    ativo: bool = True,
    ligada: bool = True,
    **campos,
) -> StoreInfo:
    """Uma loja com tabela em Contas (sem `centros` = sem tabela) e o cadastro dela aqui."""
    integ = None
    if plataforma != "tiktok" and bling:
        integ = Integration(
            user_id=dono.id, platform=IntegrationPlatform(plataforma), name=nome, credentials=b"x"
        )
        db.add(integ)
        await db.flush()
    integ_id = integ.id if integ else None
    loja = StoreInfo(
        user_id=dono.id,
        platform=plataforma,
        account_name=nome.lower(),
        bling_store_id=bling,
        integration_id=integ_id,
        **campos,
    )
    db.add(loja)
    await db.flush()
    if centros:
        await em_contas(
            db, dono, plataforma, nome, *centros, store_info_id=loja.id, integration_id=integ_id
        )
    if cadastro:
        db.add(
            ConferenciaShopeeConta(
                plataforma=plataforma,
                nome=nome,
                conta_key=nome.lower(),
                ativo=ativo,
                grupo="mala" if centros == ("Mala",) else "celular",
                integration_id=integ_id if ligada and plataforma != "shopee" else None,
                bling_loja_id=bling if ligada and plataforma != "shopee" else None,
            )
        )
    await db.commit()
    return loja


async def _pedido(
    db, bling_id: int, loja: str, total: str, *itens: tuple, situacao="6", dia=date(2026, 11, 24)
) -> None:
    """(SKU, preço de tabela, quantidade[, nome]) por item; o total se repete em cada linha."""
    for i, (sku, preco, qtd, *nome) in enumerate(itens):
        db.add(
            BlingOrder(
                bling_id=bling_id,
                item_index=i,
                numero=str(bling_id),
                loja=loja,
                data=datetime(dia.year, dia.month, dia.day, 3, tzinfo=UTC),
                situacao=situacao,
                total=Decimal(total),
                item_codigo=sku,
                item_descricao=nome[0] if nome else sku,
                itemvalor=Decimal(preco),
                item_quantidade=qtd,
            )
        )
    await db.commit()


async def _vendas(db, plataforma: str, de=DE, ate=ATE) -> dict[str, Decimal]:
    """{centro de custo: venda}."""
    contas = await contas_com_tabela(db, plataforma)
    por_centro = await vendas.vendas_por_centro(db, plataforma, contas, de, ate)
    nomes = dict((await db.execute(select(CentroCusto.segment_id, CentroCusto.nome))).all())
    return {nomes[centro]: valor for centro, valor in por_centro.items()}


# ───────────────────────────────────────────────────────────── a venda


async def test_partes_do_pedido_somam_o_total_ao_centavo():
    def partes(total, *precos):
        return [
            str(p) for p in vendas.partes_do_pedido(Decimal(total), [Decimal(p) for p in precos])
        ]

    assert partes("749.75", "1901.00") == ["749.75"]
    # A sobra do arredondamento vai no maior item (o primeiro, no empate).
    assert partes("100.00", "10", "10", "10") == ["33.34", "33.33", "33.33"]
    assert partes("99.99", "50", "100", "50") == ["25.00", "49.99", "25.00"]
    # Itens sem preço nenhum: em partes iguais. Pedido sem valor: zero.
    assert partes("10.01", "0", "0") == ["5.00", "5.01"]
    assert partes("0", "30", "70") == ["0.00", "0.00"]


async def test_um_centro_leva_o_pedido_inteiro_e_o_misto_se_divide(db, admin):
    await _loja(db, admin, "ml", "Kia", "Celular", "Eletro", bling="11")
    await _loja(db, admin, "ml", "KFA", "Mala", bling="12")
    # Misto: 1/3 eletro (SKU u…), 2/3 celular, de R$ 100,00 pagos.
    await _pedido(db, 1, "11", "100.00", ("uaf001", "50.00", 1), ("dg053.sp", "50.00", 2))
    # Só eletro: inteiro no Eletro, pelo valor pago (não o de tabela).
    await _pedido(db, 2, "11", "89.90", ("uaf001", "150.00", 1))
    # A KFA só tem Mala: o item de celular também fica nela.
    await _pedido(db, 3, "12", "300.01", ("b001.ci", "200.00", 1), ("dg053.sp", "99.00", 1))
    v = await _vendas(db, "ml")
    assert v == {
        "Eletro": Decimal("123.23"),
        "Celular": Decimal("66.67"),
        "Mala": Decimal("300.01"),
    }
    assert sum(v.values()) == Decimal("489.91")


async def test_item_sem_sku_cai_no_mesmo_centro_do_relatorio(db, admin):
    """Sem SKU vale o título do produto, como no relatório semanal — não a regra do nome do anúncio
    de Ads (M-422), que olha só como o nome começa."""
    await _loja(db, admin, "ml", "Kia", "Celular", "Eletro", bling="11")
    await _pedido(db, 1, "11", "30.00", (None, "30.00", 1, "Eletroportátil Uranyx"))
    await _pedido(db, 2, "11", "70.00", (None, "70.00", 1, "Celular Doogee + Cafeteira"), dia=ATE)
    conta = (await db.execute(select(ConferenciaShopeeConta))).scalar_one()
    coleta = coletores.Semana(DE, ATE)
    semana = (await vendas_bling.vendas_por_semana(db, conta.bling_loja_id, [coleta]))[coleta]
    classificador = calculo._Classificador({"semanas": [semana]}, {})
    eletro = sum(
        i["valor"] for i in semana["vendas_itens"] if classificador.eletro(i["item_id"], i["nome"])
    )
    v = await _vendas(db, "ml")
    assert v == {"Celular": Decimal("30.00"), "Eletro": Decimal("70.00")}
    assert eletro == float(v["Eletro"])


async def test_venda_igual_ao_faturamento(client, db, admin):
    """Conta a conta: cancelado, "Em digitação" e fora do período ficam de fora nos dois."""
    kia = await _loja(db, admin, "amazon", "Kia", "Celular", "Eletro", bling="21")
    kfa = await _loja(db, admin, "amazon", "KFA", "Mala", bling="22")
    await _pedido(db, 1, "21", "17187.97", ("uaf001", "9000.00", 1), ("dg053.sp", "9083.00", 1))
    await _pedido(db, 2, "21", "10.00", ("dg053.sp", "10.00", 1), situacao="15", dia=DE)
    await _pedido(db, 3, "21", "20.00", ("dg053.sp", "20.00", 1), situacao="83953", dia=ATE)
    await _pedido(db, 4, "21", "500.00", ("dg053.sp", "500.00", 1), situacao="12")
    await _pedido(db, 5, "21", "500.00", ("dg053.sp", "500.00", 1), situacao="21")
    await _pedido(db, 6, "21", "500.00", ("dg053.sp", "500.00", 1), dia=date(2026, 11, 21))
    await _pedido(db, 7, "21", "500.00", ("dg053.sp", "500.00", 1), dia=date(2026, 11, 29))
    await _pedido(db, 8, "22", "300.00", ("b001.ci", "350.00", 1))
    r = await client.get(
        "/api/faturamento",
        params={"start": "2026-11-22T00:00:00-03:00", "end": "2026-11-29T00:00:00-03:00"},
    )
    assert r.status_code == 200, r.text
    tela = {i["store_id"]: i["faturamento"] for i in r.json()["itens"]}
    assert tela[str(kia.id)] == 17217.97 and tela[str(kfa.id)] == 300.0
    v = await _vendas(db, "amazon")
    assert float(v["Celular"] + v["Eletro"]) == tela[str(kia.id)]
    assert float(v["Mala"]) == tela[str(kfa.id)]


async def test_desmarcada_fora_da_soma_e_centro_sem_pedido_e_zero(db, admin):
    await _loja(db, admin, "ml", "Kia", "Celular", "Eletro", bling="11")
    await _loja(db, admin, "ml", "KFA", "Mala", bling="12", ativo=False)
    await _pedido(db, 1, "11", "50.00", ("dg053.sp", "50.00", 1))
    await _pedido(db, 2, "12", "300.00", ("b001.ci", "300.00", 1))
    # Eletro tem conta e não vendeu: 0. Mala não tem conta marcada: fora (a tela mostra "—").
    assert await _vendas(db, "ml") == {"Celular": Decimal("50.00"), "Eletro": Decimal(0)}


async def test_tiktok_soma_o_valor_pago_e_shopee_e_erro(db, admin):
    await _loja(db, admin, "tiktok", "Mini", "Celular", bling="31", cadastro=False)
    await _pedido(db, 1, "31", "749.75", ("dg053.sp", "1901.00", 1))
    assert await _vendas(db, "tiktok") == {"Celular": Decimal("749.75")}
    with pytest.raises(ValueError, match="a venda da Shopee vem do robô do Mac"):
        await vendas.vendas_por_centro(db, "shopee", [], DE, ATE)


# ───────────────────────────────────────────────────────────── a lista


async def test_lista_so_com_tabela_em_contas_e_nada_sai_do_banco(client, db, admin):
    await _loja(db, admin, "ml", "Kia", "Eletro", "Celular", bling="11")
    await _loja(db, admin, "ml", "Velasco", bling="13")  # sem tabela
    await _loja(db, admin, "ml", "Mega", "Celular", bling="14", archived_at=datetime.now(UTC))
    # Centro de custo sem a caixinha "Tabela de Preços" não conta.
    await _loja(db, admin, "ml", "Vita", "Usado", bling="15")
    usado = (await db.execute(select(CentroCusto).where(CentroCusto.nome == "Usado"))).scalar_one()
    usado.fixo = usado.tabela_precos = False
    # Sem loja ligada: vale o nome, sem maiúsculas e espaços.
    db.add(ConferenciaShopeeConta(plataforma="ml", nome="For Paper", grupo="mala", ativo=False))
    await em_contas(db, admin, "ml", "forpaper", "Mala")
    lista = (await client.get(f"{API}/contas?plataforma=ml")).json()
    assert [(c["nome"], c["centros_custo"], c["ativo"], c["sem_cadastro"]) for c in lista] == [
        ("For Paper", ["Mala"], False, False),
        ("Kia", ["Celular", "Eletro"], True, False),
    ]
    no_banco = await db.scalar(select(func.count()).select_from(ConferenciaShopeeConta))
    assert no_banco == 5


async def test_shopee_que_nao_casou_continua_na_lista(client, db, admin):
    await semear_contas(
        db, (("k-ana", "Ana", "mala", True, 0), ("k-bia", "Bia", "celular", True, 1))
    )
    await _loja(db, admin, "shopee", "Ana", "Mala", cadastro=False)
    lista = (await client.get(f"{API}/contas")).json()
    assert [(c["nome"], c["centros_custo"]) for c in lista] == [("Ana", ["Mala"]), ("Bia", [])]


async def test_conta_sem_cadastro_entra_pelo_post_uma_vez_so(client, db, admin):
    atlas = await _loja(db, admin, "amazon", "Atlas", "Celular", "Eletro", cadastro=False)
    vr = await _loja(db, admin, "amazon", "VR", "Mala", bling="26", cadastro=False)
    # A tela de hoje não pede as contas sem cadastro: ela guarda cada linha pelo id.
    assert (await client.get(f"{API}/contas?plataforma=amazon")).json() == []
    lista = (await client.get(f"{API}/contas?plataforma=amazon&sem_cadastro=true")).json()
    assert [(c["id"], c["nome"], c["grupo"], c["ativo"], c["sem_cadastro"]) for c in lista] == [
        (None, "Atlas", "celular", False, True),
        (None, "VR", "mala", False, True),
    ]
    corpo = {"plataforma": "amazon", "store_info_id": lista[1]["store_info_id"]}
    assert corpo["store_info_id"] == str(vr.id)
    r = await client.post(f"{API}/contas", json=corpo)
    assert r.status_code == 200, r.text
    conta = r.json()
    assert (conta["nome"], conta["conta_key"], conta["grupo"], conta["ativo"]) == (
        "VR",
        "vr",
        "mala",
        True,
    )
    assert (conta["adspower_user_id"], conta["bling_loja_id"], conta["integracao_nome"]) == (
        None,
        "26",
        "VR",
    )
    # De novo (ou depois de desmarcar): a mesma linha, marcada.
    await client.put(f"{API}/contas/{conta['id']}", json={"ativo": False})
    r = await client.post(f"{API}/contas", json=corpo)
    assert (r.json()["id"], r.json()["ativo"]) == (conta["id"], True)
    # Nem Contas tem a loja e a integração da Atlas: entra assim mesmo, e marca e desmarca.
    r = await client.post(f"{API}/contas", json={**corpo, "store_info_id": str(atlas.id)})
    assert r.status_code == 200, r.text
    for ativo in (False, True):
        r2 = await client.put(f"{API}/contas/{r.json()['id']}", json={"ativo": ativo})
        assert (r2.status_code, r2.json()["ativo"]) == (200, ativo)
    assert await db.scalar(select(func.count()).select_from(ConferenciaShopeeConta)) == 2
    r = await client.post(f"{API}/contas", json={**corpo, "plataforma": "ml"})
    assert (r.status_code, r.json()["detail"]["code"]) == (404, "conta_nao_encontrada")


async def test_tiktok_so_para_ver(client, db, admin):
    loja = await _loja(db, admin, "tiktok", "Mini", "Celular", bling="31", cadastro=False)
    (conta,) = (await client.get(f"{API}/contas?plataforma=tiktok")).json()
    assert (conta["id"], conta["nome"], conta["ativo"], conta["centros_custo"]) == (
        None,
        "Mini",
        True,
        ["Celular"],
    )
    r = await client.post(
        f"{API}/contas", json={"plataforma": "tiktok", "store_info_id": str(loja.id)}
    )
    # Texto puro: a tela mostra o `detail` como vier.
    assert (r.status_code, r.json()["detail"]) == (
        409,
        "O TikTok ainda não está liberado na Conferência",
    )
    assert (await client.get(f"{API}/execucoes?plataforma=tiktok")).status_code == 422


async def test_sem_permissao_de_editar_403(client, db, admin, make_user, auth_as):
    loja = await _loja(db, admin, "amazon", "Atlas", "Celular", cadastro=False)
    auth_as(await make_user(role=UserRole.USER, permissions={"marketing": {"view": True}}))
    assert (await client.get(f"{API}/contas?plataforma=amazon")).status_code == 200
    r = await client.post(
        f"{API}/contas", json={"plataforma": "amazon", "store_info_id": str(loja.id)}
    )
    assert r.status_code == 403
    auth_as(await make_user(role=UserRole.USER, permissions={}))
    assert (await client.get(f"{API}/contas?plataforma=tiktok")).status_code == 403


# ───────────────────────────────────────────────────────────── a coleta


async def test_ml_com_a_atlas_marcada_rodada_ok(client, db, admin):
    """A Atlas do ML, sem integração nem loja no cadastro: marcar busca as duas em Contas e a
    próxima rodada coleta; a conta sem tabela fica de fora."""
    await _loja(
        db, admin, "ml", "Atlas", "Celular", "Eletro", bling="16", ativo=False, ligada=False
    )
    await _loja(db, admin, "ml", "Velasco", bling="13")  # marcada, sem tabela em Contas
    (atlas,) = (await client.get(f"{API}/contas?plataforma=ml")).json()
    r = await client.put(f"{API}/contas/{atlas['id']}", json={"ativo": True})
    assert r.status_code == 200, r.text
    assert (r.json()["bling_loja_id"], r.json()["integracao_nome"]) == ("16", "Atlas")

    async def collect(conta, semanas, *, session):
        return numeros([s.chave() for s in semanas])

    coletores.registrar("ml", collect)
    try:
        ml = await fila.criar_execucao(db, "semanal", "agenda", None, AGORA, plataforma="ml")
        await db.commit()
        await servidor.coletar_execucao(ml.id, relogio=lambda: AGORA)
    finally:
        coletores.registrar("ml", None)
    assert [(c.nome, c.status) for c in await coletas_de(db, ml.id)] == [("Atlas", "ok")]
    await db.refresh(ml)
    assert ml.status == "pronto"


async def test_coleta_da_shopee_segue_a_lista_inteira(db, admin):
    """Nenhuma conta da Shopee com tabela em Contas: as ativas coletam do mesmo jeito."""
    await semear_contas(db)
    ex = await fila.criar_execucao(db, "semanal", "agenda", None, AGORA)
    await db.commit()
    assert [c.nome for c in await coletas_de(db, ex.id)] == ["Caio", "Ana", "Bia"]


async def test_ml_sem_nenhuma_conta_com_tabela_nao_abre_rodada(db, admin):
    await _loja(db, admin, "ml", "Velasco", bling="13")
    with pytest.raises(fila.FilaError, match="conferencia_sem_contas"):
        await fila.criar_execucao(db, "semanal", "agenda", None, AGORA, plataforma="ml")
